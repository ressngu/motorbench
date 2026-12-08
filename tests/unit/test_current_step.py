"""Unit tests for the current-loop step (decision 023).

The analysis is checked against steps made from known responses; the
protocol, on a short run of the simulator.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from motorbench.current_step import (
    CurrentStepResult,
    CurrentStepSettings,
    CurrentStepTest,
    StepRecord,
    crossing_s,
    measure_step,
)
from motorbench.events import (
    CurrentSamples,
    ListSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import CurrentSeries, DriveState, TorqueSeries
from motorbench.procedure import Configuration
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench

TAU_S = 1e-3
"""Time constant of the made-up first-order loop: 159 Hz."""


def record_of(
    shape: np.ndarray, *, level: float = 5.0, share: float = 1.0
) -> StepRecord:
    """A step to level, its probe reading share of the shape given.

    The probe samples at 20 kHz from 5 ms before the command, at 0.1 s,
    to the end of a 0.25 s hold; the drive reads the level every 10 ms,
    and the cradle 0.95 N*m per amp.
    """
    t_s = 0.1 + np.arange(-100, 5000) / 20_000.0
    probe = CurrentSeries(t_s, share * level * shape)
    torque_t = 0.1 + np.arange(1, 251) / 1000.0
    torque = TorqueSeries(torque_t, np.full(250, 0.95 * level))
    states = tuple(
        DriveState(0.1 + k / 100.0, level, 0.0, 0.0, 36.0, 25.0, 0.0)
        for k in range(1, 26)
    )
    return StepRecord(level, 1, 0.1, probe, torque, states)


def first_order(t_s: np.ndarray) -> np.ndarray:
    """1 - exp(-t / tau) after the command, 0 before it."""
    after = np.clip(t_s, 0.0, None)
    return np.where(t_s > 0.0, 1.0 - np.exp(-after / TAU_S), 0.0)


def times() -> np.ndarray:
    return np.arange(-100, 5000) / 20_000.0


def test_a_first_order_steps_rise_settling_and_bandwidth() -> None:
    # 10-90% takes tau ln 9; within 2% after tau ln 50; no overshoot.
    step = measure_step(record_of(first_order(times())))
    assert step.rise_s == pytest.approx(TAU_S * math.log(9.0), rel=1e-3)
    assert step.settling_s == pytest.approx(TAU_S * math.log(50.0), abs=2e-4)
    assert step.overshoot_pct == 0.0
    assert step.bandwidth_hz == pytest.approx(
        1 / (2 * math.pi * TAU_S), rel=1e-3
    )
    assert step.torque_per_amp_nm_a == pytest.approx(0.95)


def test_a_second_order_steps_overshoot_is_found() -> None:
    # Damping ratio 0.6 overshoots by exp(-pi zeta / sqrt(1 - zeta^2)).
    zeta, w_n = 0.6, 2000.0
    t = np.clip(times(), 0.0, None)
    w_d = w_n * math.sqrt(1 - zeta**2)
    shape = 1 - np.exp(-zeta * w_n * t) * (
        np.cos(w_d * t) + zeta / math.sqrt(1 - zeta**2) * np.sin(w_d * t)
    )
    step = measure_step(record_of(shape))
    expected = 100 * math.exp(-math.pi * zeta / math.sqrt(1 - zeta**2))
    assert step.overshoot_pct == pytest.approx(expected, rel=0.02)


def test_noise_isnt_overshoot() -> None:
    rng = np.random.default_rng(1)
    shape = first_order(times()) + rng.normal(0.0, 0.004, times().size)
    assert measure_step(record_of(shape)).overshoot_pct == 0.0


def test_a_phase_that_carries_too_little_stops_the_test() -> None:
    measure_step(record_of(first_order(times()), share=-0.5))  # fine
    with pytest.raises(ValueError, match="carries only 20%"):
        measure_step(record_of(first_order(times()), share=0.2))


def test_each_level_gives_its_torque_per_amp_and_ratio() -> None:
    # Decision 027: each level's mean, and its ratio to the smallest's,
    # whose interval adds the two relative half-widths in quadrature.
    small = measure_step(record_of(first_order(times())))
    steps = [
        replace(small, trial=n, level_a=level, torque_per_amp_nm_a=value)
        for level, values in ((5.0, (0.94, 0.96)), (15.0, (0.90, 0.92)))
        for n, value in enumerate(values, start=1)
    ]
    summary = CurrentStepTest().summary(CurrentStepResult(tuple(steps), ()))
    half = 12.706 * 0.01  # t(0.975, 1) times the standard error, 0.01
    assert summary["torque_per_amp_nm_a_5a"] == pytest.approx(0.95)
    assert summary["torque_per_amp_ci95_nm_a_15a"] == pytest.approx(
        half, rel=1e-4
    )
    ratio = 0.91 / 0.95
    assert summary["torque_per_amp_ratio_15a"] == pytest.approx(ratio)
    assert summary["torque_per_amp_ratio_ci95_15a"] == pytest.approx(
        ratio * math.hypot(half / 0.91, half / 0.95), rel=1e-4
    )
    assert "torque_per_amp_ratio_5a" not in summary
    rows = {r.key: r for r in CurrentStepTest.datasheet_rows(summary)}
    assert rows["step_torque_per_amp_ratio_15a"].label == (
        "Torque per amp at 15 A over 5 A (below 1: saturation)"
    )


def test_a_run_from_before_the_ratios_keeps_its_rows() -> None:
    small = measure_step(record_of(first_order(times())))
    result = CurrentStepResult((small, replace(small, trial=2)), ())
    summary = CurrentStepTest().summary(result)
    old = {k: v for k, v in summary.items() if "torque_per_amp_ratio" not in k}
    keys = [row.key for row in CurrentStepTest.datasheet_rows(old)]
    assert keys[-1] == "step_torque_per_amp_nm_a"


def test_the_levels_follow_the_settings() -> None:
    assert CurrentStepSettings().levels_a() == [5.0, 10.0, 15.0]
    assert CurrentStepSettings(top_current_a=8.0, steps=2).levels_a() == [
        4.0,
        8.0,
    ]


def test_the_summary_takes_the_bandwidth_from_the_smallest_step() -> None:
    small = measure_step(record_of(first_order(times())))
    big = replace(small, level_a=15.0, rise_s=2 * small.rise_s)
    result = CurrentStepResult(
        (small, replace(small, trial=2), big, replace(big, trial=2)), ()
    )
    summary = CurrentStepTest().summary(result)
    assert summary["bandwidth_hz"] == pytest.approx(small.bandwidth_hz)
    assert summary["rise_time_ms_15a"] == pytest.approx(2e3 * small.rise_s)
    keys = [row.key for row in CurrentStepTest.datasheet_rows(summary)]
    assert keys == [
        "current_loop_bandwidth_hz",
        "current_rise_time_ms_5a",
        "current_rise_time_ms_15a",
        "step_torque_per_amp_nm_a",
        "step_torque_per_amp_ratio_15a",
    ]


def test_a_short_run_steps_each_level_and_keeps_the_probes_samples() -> None:
    settings = CurrentStepSettings(top_current_a=6.0, steps=2, trials=2)
    test = CurrentStepTest(settings)
    bench = SimBench()
    events = ListSink()
    records = test.execute(bench.rig(), events)
    assert [(r.trial, r.level_a) for r in records] == [
        (1, 3.0),
        (1, 6.0),
        (2, 3.0),
        (2, 6.0),
    ]
    probes = [e for e in events.events if isinstance(e, CurrentSamples)]
    assert [len(p.series.t_s) for p in probes] == [5100] * 4
    assert len([e for e in events.events if isinstance(e, TorqueSamples)]) == 4
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert rows[1]["rise_time_ms"] == pytest.approx(2.197, rel=0.02)
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert progress[-1].done == progress[-1].total == 4


def test_it_runs_locked_with_a_probe_and_the_speed_held_down() -> None:
    assert CurrentStepTest.configuration is Configuration.LOCKED
    assert CurrentStepTest.needs_current_probe
    assert CurrentStepTest.calibrated_cradle
    limits = CurrentStepTest().safety_limits(BOTWHEEL_LIMITS)
    assert limits.max_speed_rad_s == 2.0
    rig = replace(SimBench().rig(), current_probe=None)
    with pytest.raises(ValueError, match="fast current probe"):
        CurrentStepTest().check_rig(rig)


def test_a_crossing_is_interpolated_or_reported_missing() -> None:
    t_s = np.array([0.0, 1.0, 2.0])
    share = np.array([0.0, 0.5, 1.0])
    assert crossing_s(t_s, share, 0.25) == pytest.approx(0.5)
    assert crossing_s(t_s, np.array([0.95, 1.0, 1.0]), 0.9) == 0.0
    assert math.isnan(crossing_s(t_s, share, 1.5))  # never reached


def test_a_step_that_settles_at_once_or_never_says_so() -> None:
    at_once = measure_step(record_of(np.where(times() >= 0.0, 1.0, 0.0)))
    assert at_once.settling_s == 0.0
    assert at_once.rise_s == 0.0
    # Still climbing at the end of the hold: 10% above the final value,
    # the mean of its last fifth, so it never settles within 2%.
    creeping = measure_step(record_of(np.clip(times() / 0.25, 0.0, None)))
    assert math.isnan(creeping.settling_s)


def test_the_headline_gives_the_bandwidth_rises_and_torque_per_amp() -> None:
    small = measure_step(record_of(first_order(times())))
    big = replace(small, level_a=15.0)
    steps = (small, replace(small, trial=2), big, replace(big, trial=2))
    headline = CurrentStepTest().headline(CurrentStepResult(steps, ()))
    assert headline.startswith("Current loop ")
    assert " ms at 5 A, " in headline
    assert " ms at 15 A; " in headline
    assert headline.endswith(" 0.9500 N·m/A")
