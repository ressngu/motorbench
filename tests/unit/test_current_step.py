"""Unit tests for the current-loop step (decision 023).

The analysis is checked against steps made from known responses; the
protocol, on a short run of the simulator.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.current_step import (
    CurrentStepResult,
    CurrentStepSettings,
    CurrentStepTest,
    StepRecord,
    crossing_s,
    measure_step,
    plot_steps,
)
from motorbench.events import (
    CurrentSamples,
    ListSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import (
    CurrentProbe,
    CurrentSeries,
    DriveState,
    TorqueSeries,
)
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


def test_missing_pre_step_samples_raise_instead_of_bypassing_guards() -> None:
    # Audit F61: a probe block starting after command_s must raise
    # ValueError rather than letting NaN bypass MIN_PROJECTION.
    base = record_of(first_order(times()))
    late = base.probe.t_s >= base.command_s + 0.001
    clipped = replace(
        base,
        probe=CurrentSeries(base.probe.t_s[late], base.probe.current_a[late]),
    )
    with pytest.raises(ValueError, match="before the step command"):
        measure_step(clipped)


def test_measure_step_slices_states_and_torque_against_their_own_ends() -> (
    None
):
    # Audit F61: when the probe extends past the drive states and
    # cradle samples on a 50 ms hold, each stream uses its own end.
    t_s = 0.1 + np.arange(-100, 1260) / 20_000.0  # ends at +63 ms
    shape = first_order(t_s - 0.1)
    probe = CurrentSeries(t_s, 5.0 * shape)
    torque_t = 0.1 + np.arange(1, 51) / 1000.0  # ends at +50 ms
    torque = TorqueSeries(torque_t, np.full(50, 0.95 * 5.0))
    states = tuple(
        DriveState(0.1 + k / 100.0, 5.0, 0.0, 0.0, 36.0, 25.0, 0.0)
        for k in range(1, 6)  # ends at +50 ms
    )
    step = measure_step(StepRecord(5.0, 1, 0.1, probe, torque, states))
    assert math.isfinite(step.current_a)
    assert step.current_a == pytest.approx(5.0)
    assert step.projection == pytest.approx(1.0, rel=1e-2)
    assert step.torque_per_amp_nm_a == pytest.approx(0.95)


def test_plot_steps_handles_nan_rise_times(tmp_path: Path) -> None:
    # Audit F61: plot_steps must not crash with NaN axis limits when
    # rise_s is NaN.
    rec = record_of(first_order(times()))
    step = replace(measure_step(rec), rise_s=math.nan)
    out = tmp_path / "steps.png"
    plot_steps(CurrentStepResult((step, replace(step, trial=2)), (rec,)), out)
    assert out.stat().st_size > 0


def test_settling_is_nan_when_noise_fills_the_settling_band() -> None:
    # Audit F61, decision 023 (note of 2026-12-12): when 5*sigma of the
    # smoothed steady-state noise reaches the 2% band (such as 5 A at
    # projection = 0.31 with 0.02 A probe noise), settling_s is NaN.
    rng = np.random.default_rng(7)
    t = times()
    raw = 5.0 * 0.31 * first_order(t) + rng.normal(0.0, 0.02, t.size)
    base = record_of(first_order(t), level=5.0, share=0.31)
    noisy = replace(base, probe=CurrentSeries(base.probe.t_s, raw))
    step = measure_step(noisy)
    assert math.isnan(step.settling_s)
    assert math.isfinite(step.rise_s)


def test_low_snr_step_omits_bandwidth_instead_of_reporting_noise_bias() -> (
    None
):
    # Audit F61, decision 023 (note of 2026-12-12): when raw probe
    # noise exceeds 2% (SNR < 50), rise time and bandwidth are omitted
    # instead of reporting noise-biased values.
    rng = np.random.default_rng(1)
    t = times()
    steps = []
    for trial in (1, 2):
        raw = 0.2 * first_order(t) + rng.normal(0.0, 0.02, t.size)
        base = record_of(first_order(t), level=0.2, share=1.0)
        rec = replace(
            base, trial=trial, probe=CurrentSeries(base.probe.t_s, raw)
        )
        steps.append(measure_step(rec))
    assert all(math.isnan(s.rise_s) for s in steps)
    assert all(math.isnan(s.bandwidth_hz) for s in steps)
    test = CurrentStepTest(CurrentStepSettings(top_current_a=1.0, steps=5))
    result = CurrentStepResult(tuple(steps), ())
    summary = test.summary(result)
    assert "bandwidth_hz" not in summary
    assert "bandwidth_ci95_hz" not in summary
    keys = [row.key for row in CurrentStepTest.datasheet_rows(summary)]
    assert "current_loop_bandwidth_hz" not in keys
    assert "step_torque_per_amp_nm_a" in keys
    assert "omitted" in test.headline(result)


def test_execute_widens_probe_read_when_latency_clips_pre_step_window() -> (
    None
):
    # Audit F61: if readback latency pushes a 5 ms pre-step read past
    # command_s, execute() re-reads with the wider margin and succeeds.
    bench = SimBench()
    rig = bench.rig()
    inner = rig.current_probe
    assert inner is not None
    calls: list[float] = []

    class DelayedProbe(CurrentProbe):
        def __init__(self, probe: CurrentProbe) -> None:
            self._probe = probe

        def read_block(self, duration_s: float) -> CurrentSeries:
            calls.append(duration_s)
            series = self._probe.read_block(duration_s)
            if len(calls) == 1:
                # Simulate 10 ms readback latency clipping pre-step.
                keep = series.t_s >= series.t_s[0] + 0.01
                return CurrentSeries(series.t_s[keep], series.current_a[keep])
            return series

    wrapped = replace(rig, current_probe=DelayedProbe(inner))
    test = CurrentStepTest(
        CurrentStepSettings(top_current_a=5.0, steps=1, trials=2)
    )
    records = test.execute(wrapped, ListSink())
    assert len(records) == 2
    assert calls[1] > calls[0]


def test_step_ends_before_slow_sensor_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Audit F103. Read latency must not extend the commanded hold.
    bench = SimBench()
    rig = bench.rig()
    assert rig.current_probe is not None
    probe = rig.current_probe.read_block
    torque = rig.torque.read_block
    send = rig.drive.set_current
    edges: list[float] = []
    active = False

    def command(value: float) -> None:
        nonlocal active
        if bool(value) != active:
            edges.append(rig.clock.now_s())
            active = bool(value)
        send(value)

    def slow_probe(duration_s: float) -> CurrentSeries:
        rig.clock.wait(0.01)
        return probe(duration_s)

    def slow_torque(duration_s: float) -> TorqueSeries:
        rig.clock.wait(0.01)
        return torque(duration_s)

    monkeypatch.setattr(rig.drive, "set_current", command)
    monkeypatch.setattr(rig.current_probe, "read_block", slow_probe)
    monkeypatch.setattr(rig.torque, "read_block", slow_torque)
    settings = CurrentStepSettings(top_current_a=5.0, steps=1, trials=2)
    records = CurrentStepTest(settings).execute(rig, ListSink())
    for i, record in enumerate(records):
        end = edges[2 * i + 1]
        assert end - edges[2 * i] == pytest.approx(settings.hold_s, abs=0.001)
        assert record.probe.t_s[-1] == pytest.approx(end)
        assert record.torque.t_s[-1] == pytest.approx(end)
        assert record.torque.t_s.size == 250
