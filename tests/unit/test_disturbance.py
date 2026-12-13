"""Unit tests for the disturbance rejection test.

The stiffness and the VRI are checked against readings made from known
sines; the protocol, on a short run of the simulator.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity;
reviewed and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.disturbance import (
    DisturbanceResult,
    DisturbanceRun,
    DisturbanceSettings,
    DisturbanceTest,
    analyze_disturbance,
    plot_disturbance,
    stiffness_at,
)
from motorbench.driven import ABSORBER_KT_NM_A
from motorbench.events import ListSink, Progress, TrialRow
from motorbench.interfaces import DriveState
from motorbench.procedure import Configuration
from motorbench.sim import SimBench
from motorbench.sweep import PERIODS, SETTLE_PERIODS, Record


def sweep_record(
    frequency_hz: float, stiffness: complex, origin: float = 1.0
) -> Record:
    """Readings of a shaft with a known stiffness under a sine torque.

    The torque is 0.5 sin(wt); the angle is the torque over the
    stiffness, and the speed its derivative.
    """
    w = 2.0 * math.pi * frequency_hz
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / frequency_hz, 0.001)
    torque = 0.5 * np.exp(1j * w * t_s)
    angle = torque / stiffness
    speed = (1j * w * angle).imag
    motor = tuple(
        DriveState(float(t), 0.0, float(s), origin + float(a), 36.0, 25.0, 0.0)
        for t, s, a in zip(t_s, speed, angle.imag, strict=True)
    )
    absorber = tuple(
        DriveState(
            float(t), float(q) / ABSORBER_KT_NM_A, 0.0, 0.0, 36.0, 25.0, 0.0
        )
        for t, q in zip(t_s, torque.imag, strict=True)
    )
    return Record(t_s, np.zeros(t_s.size), motor, absorber)


@pytest.mark.parametrize("frequency_hz", [1.0, 10.0, 50.0])
def test_the_stiffness_is_torque_over_the_angle_it_causes(
    frequency_hz: float,
) -> None:
    stiffness = 8.0 * np.exp(-0.6j)
    found, r_squared = stiffness_at(
        sweep_record(frequency_hz, stiffness), frequency_hz
    )
    assert found == pytest.approx(stiffness, rel=1e-6)
    assert r_squared == pytest.approx(1.0)


def test_the_vri_is_the_range_of_the_angle_error() -> None:
    # 0.5 N*m over 5 N*m/rad swings the angle 0.1 rad each way; over
    # 8 N*m/rad, less.
    frequencies = (2.0, 4.0)
    sweep = (sweep_record(2.0, 8.0), sweep_record(4.0, 5.0))
    result = analyze_disturbance(
        DisturbanceRun((1.0, 1.0), (sweep, sweep), frequencies)
    )
    assert result.vri_rad == pytest.approx((0.2, 0.2), rel=1e-3)
    assert result.kept.all()
    lowest, at_hz = result.lowest()
    assert lowest == pytest.approx([5.0, 5.0])
    assert at_hz == [4.0, 4.0]
    assert result.error_rad.max() == pytest.approx(0.1, rel=1e-3)


def fake_result(kept: bool) -> DisturbanceResult:
    """Two trials with known stiffnesses: symmetric minimum at 3 Hz."""
    f = np.array([1.0, 3.0, 9.0])
    stiffness = np.array([[9.0, 6.0, 9.0], [9.0, 6.2, 9.0]], dtype=complex)
    return DisturbanceResult(
        frequencies_hz=f,
        stiffness=stiffness,
        fit_r2=np.full((2, 3), 0.99),
        kept=np.full(3, kept),
        vri_rad=(0.1, 0.1),
        error_t_s=np.zeros(1),
        error_rad=np.zeros(1),
    )


def test_its_summary_datasheet_lines_and_headline() -> None:
    test = DisturbanceTest()
    summary = test.summary(fake_result(kept=True))
    assert summary["min_stiffness_nm_rad"] == pytest.approx(6.1)
    assert summary["min_stiffness_freq_hz"] == 3.0
    rows = {r.key: r for r in test.datasheet_rows(summary)}
    assert list(rows) == [
        "vri_rad",
        "min_stiffness_nm_rad",
        "min_stiffness_freq_hz",
    ]
    assert test.headline(fake_result(kept=True)) == (
        "Lowest dynamic stiffness 6.1 ± 1.3 N·m/rad (95%) at 3.00 Hz;"
        " VRI 5.73°"
    )


def test_no_good_fit_leaves_out_the_stiffness() -> None:
    test = DisturbanceTest()
    summary = test.summary(fake_result(kept=False))
    assert "min_stiffness_nm_rad" not in summary
    assert [r.key for r in test.datasheet_rows(summary)] == ["vri_rad"]
    assert test.headline(fake_result(kept=False)).startswith(
        "No frequency fitted"
    )


def test_settings_follow_decision_15() -> None:
    names = [row.name for row in DisturbanceTest.params()]
    assert names == ["amplitude_nm", "low_hz", "high_hz", "points", "trials"]
    with pytest.raises(ValueError, match="below the highest"):
        DisturbanceSettings(low_hz=5.0, high_hz=5.0)


def test_a_short_run_holds_the_angle_against_each_sine() -> None:
    test = DisturbanceTest(
        DisturbanceSettings(low_hz=5.0, high_hz=20.0, points=5, trials=2)
    )
    bench = SimBench(configuration=Configuration.LOADED)
    events = ListSink()
    run = test.execute(bench.rig(), events)
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert [r["trial"] for r in rows] == [1] * 5 + [2] * 5
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.done for p in progress] == list(range(1, 11))
    # The absorber's current swings 0.5 / Kt each way, then stops.
    current = [s.iq_a for s in run.sweeps[0][0].absorber]
    assert max(current) == pytest.approx(0.5 / ABSORBER_KT_NM_A, rel=0.05)
    assert bench.absorber_drive is not None
    assert abs(bench.absorber_drive.iq_a) < 0.01
    # The second trial holds where the first one ended.
    assert run.origins_rad[1] == pytest.approx(run.origins_rad[0], abs=0.01)
    result = test.analyze(run)
    assert result.kept.all()
    assert all(v > 0.0 for v in result.vri_rad)


def test_it_needs_the_loaded_rig() -> None:
    assert DisturbanceTest.configuration is Configuration.LOADED
    with pytest.raises(ValueError, match="loaded"):
        DisturbanceTest().run(SimBench(configuration=Configuration.FREE).rig())


def test_the_settings_are_recorded_as_set() -> None:
    test = DisturbanceTest(replace(DisturbanceSettings(), trials=4))
    assert test.settings_dict()["trials"] == 4


def test_zero_motion_stiffness_returns_zero_without_crashing() -> None:
    # Audit F58: a stuck shaft returns (0j, 0.0) without
    # ZeroDivisionError, and a small disturbance below friction runs.
    frequency_hz = 10.0
    w = 2.0 * math.pi * frequency_hz
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / frequency_hz, 0.001)
    motor = tuple(
        DriveState(float(t), 0.0, 0.0, 0.0, 36.0, 25.0, 0.0) for t in t_s
    )
    absorber = tuple(
        DriveState(
            float(t),
            0.5 * math.sin(w * float(t)) / ABSORBER_KT_NM_A,
            0.0,
            0.0,
            36.0,
            25.0,
            0.0,
        )
        for t in t_s
    )
    stuck = Record(t_s, np.zeros(t_s.size), motor, absorber)
    assert stiffness_at(stuck, frequency_hz) == (0j, 0.0)

    test = DisturbanceTest(
        DisturbanceSettings(amplitude_nm=0.05, points=5, trials=2)
    )
    bench = SimBench(configuration=Configuration.LOADED, seed=1)
    run = test.execute(bench.rig(), ListSink())
    result = test.analyze(run)
    assert not result.kept.all()


def test_stiffness_uses_absorbers_own_timestamps() -> None:
    # Audit F62: absorber current must be fitted against record.absorber
    # timestamps, not motor timestamps, under constant offset or jitter.
    frequency_hz = 50.0
    stiffness = 50.0 + 0j
    w = 2.0 * math.pi * frequency_hz
    motor_t = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / frequency_hz, 0.001)
    torque_m = 0.5 * np.exp(1j * w * motor_t)
    angle_m = torque_m / stiffness
    speed_m = (1j * w * angle_m).imag
    motor = tuple(
        DriveState(float(t), 0.0, float(s), float(a), 36.0, 25.0, 0.0)
        for t, s, a in zip(motor_t, speed_m, angle_m.imag, strict=True)
    )

    rng = np.random.default_rng(0)
    for abs_t in (
        motor_t + 0.002,
        motor_t + rng.uniform(0.0, 0.004, motor_t.size),
    ):
        torque_a = 0.5 * np.sin(w * abs_t)
        absorber = tuple(
            DriveState(
                float(t),
                float(q) / ABSORBER_KT_NM_A,
                0.0,
                0.0,
                36.0,
                25.0,
                0.0,
            )
            for t, q in zip(abs_t, torque_a, strict=True)
        )
        rec = Record(motor_t, np.zeros(motor_t.size), motor, absorber)
        found, r_squared = stiffness_at(rec, frequency_hz)
        assert found == pytest.approx(stiffness, rel=1e-6)
        assert r_squared == pytest.approx(1.0)


def test_plot_disturbance_handles_zero_kept_frequencies(
    tmp_path: Path,
) -> None:
    # Audit F62: plotting with zero kept frequencies must not crash.
    out = tmp_path / "disturbance.png"
    plot_disturbance(fake_result(kept=False), out)
    assert out.stat().st_size > 0


def test_lowest_interpolates_interior_minimum_in_log_space() -> None:
    # Audit F63, decision 015 (note of 2026-12-12): a local 3-point
    # quadratic fit in (log f, log |K|) recovers an off-grid minimum
    # of Ellis and Lorenz's (1999, Eq. 9) dynamic stiffness.
    j, b, kp, ki = 0.004, 0.35, 7.0, 60.0
    fine = np.geomspace(1.0, 100.0, 20_000)

    def analytic(freq: np.ndarray) -> np.ndarray:
        s = 2j * math.pi * freq
        return j * s**2 + b * s + kp + ki / s

    true_k = np.abs(analytic(fine))
    true_idx = int(np.argmin(true_k))
    true_f = float(fine[true_idx])
    true_min = float(true_k[true_idx])

    grid = np.geomspace(1.0, 100.0, 20)
    k_grid = analytic(grid)
    result = DisturbanceResult(
        frequencies_hz=grid,
        stiffness=np.vstack([k_grid, k_grid]),
        fit_r2=np.full((2, grid.size), 0.99),
        kept=np.ones(grid.size, dtype=bool),
        vri_rad=(0.1, 0.1),
        error_t_s=np.zeros(1),
        error_rad=np.zeros(1),
    )
    lowest_k, at_hz = result.lowest()
    assert at_hz[0] == pytest.approx(true_f, rel=0.005)
    assert lowest_k[0] == pytest.approx(true_min, rel=0.005)


def test_endpoint_minimum_omits_frequency_interval_on_datasheet() -> None:
    # Audit F63: when the lowest stiffness lies at a grid endpoint,
    # no quadratic interpolation occurs and u95 is omitted (None).
    f = np.array([1.0, 3.0, 10.0])
    stiffness = np.array([[5.0, 8.0, 20.0], [5.1, 8.2, 20.0]], dtype=complex)
    result = DisturbanceResult(
        frequencies_hz=f,
        stiffness=stiffness,
        fit_r2=np.full((2, 3), 0.99),
        kept=np.array([True, True, True]),
        vri_rad=(0.1, 0.1),
        error_t_s=np.zeros(1),
        error_rad=np.zeros(1),
    )
    test = DisturbanceTest()
    summary = test.summary(result)
    assert summary["min_stiffness_freq_hz"] == 1.0
    assert "min_stiffness_freq_ci95_hz" not in summary
    rows = {r.key: r for r in test.datasheet_rows(summary)}
    assert rows["min_stiffness_freq_hz"].u95 is None
