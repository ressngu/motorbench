"""Unit tests for the disturbance rejection test.

The stiffness and the VRI are checked against readings made from known
sines; the protocol, on a short run of the simulator.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from motorbench.disturbance import (
    DisturbanceResult,
    DisturbanceRun,
    DisturbanceSettings,
    DisturbanceTest,
    analyze_disturbance,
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
    """Two trials with known stiffnesses: lowest 6 at 3 Hz."""
    f = np.array([1.0, 3.0, 10.0])
    stiffness = np.array([[9.0, 6.0, 20.0], [9.0, 6.2, 20.0]], dtype=complex)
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
