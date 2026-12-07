"""Unit tests for the cradle's resonance (decision 022).

The analysis is checked against a random current put through a known
mode; the protocol, on a short run of the simulator.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math

import numpy as np
import pytest
from scipy import signal

from motorbench.cradle_resonance import (
    CradleResonanceRun,
    CradleResonanceSettings,
    CradleResonanceTest,
    analyze_resonance,
    flat_ratio,
    mode_gain,
)
from motorbench.events import DriveStates, ListSink, Progress, TorqueSamples
from motorbench.interfaces import DriveState
from motorbench.procedure import Configuration
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench, cradle_mode
from motorbench.sweep import Record

KT = 0.95
"""Torque per amp of the made-up motor."""


def through_mode(natural_hz: float, damping: float) -> CradleResonanceRun:
    """60 s of the default random current, read through a cradle mode.

    A natural frequency of 0 leaves the cradle rigid.
    """
    current = CradleResonanceSettings(record_s=60.0).current_a()
    torque = KT * current
    if natural_hz > 0.0:
        a, b = cradle_mode(natural_hz, damping, 1e-3)
        state, read = np.zeros(2), []
        for u in torque:
            state = a @ state + b * u
            read.append(state[0])
        torque = np.array(read, dtype=np.float64)
    t_s = np.arange(current.size, dtype=np.float64) * 1e-3
    states = tuple(
        DriveState(t, i, 0.0, 0.0, 36.0, 25.0, 0.0)
        for t, i in zip(t_s, current, strict=True)
    )
    record = Record(t_s, current, states)
    return CradleResonanceRun(record, t_s, torque, 200.0)


def test_the_random_current_has_its_rms_and_band() -> None:
    settings = CradleResonanceSettings(rms_current_a=1.5, record_s=20.0)
    current = settings.current_a()
    assert current.size == 21_000  # 1 s to settle, then the recording
    assert np.std(current) == pytest.approx(1.5)
    assert np.array_equal(current, settings.current_a())  # seeded
    f, power = signal.welch(current, 1000.0, nperseg=1024)
    assert power[f > 400.0].max() < 1e-3 * power[f < 100.0].mean()


def test_the_mode_is_one_at_low_frequency_and_peaks_at_resonance() -> None:
    f = np.array([1e-3, 40.0])
    gains = mode_gain(f, 2.0, 40.0, 0.05)
    assert gains == pytest.approx([2.0, 2.0 / (2 * 0.05)], rel=1e-6)


def test_the_flat_band_ends_where_the_gain_strays_by_5_percent() -> None:
    # Lightly damped, the gain rises to 1.05: (1 - r^2)^2 + (2 zeta r)^2
    # = 1 / 1.05^2, at about a fifth of the natural frequency. Damped as
    # Butterworth's 1 / sqrt(1 + r^4), it falls to 0.95 at
    # r^4 = 1 / 0.95^2 - 1.
    zeta = 0.05
    c = 1.0 - 1.0 / 1.05**2
    b = 4 * zeta**2 - 2.0
    u = (-b - math.sqrt(b * b - 4 * c)) / 2.0
    assert flat_ratio(zeta) == pytest.approx(math.sqrt(u), abs=1e-4)
    assert math.sqrt(u) == pytest.approx(0.2, abs=0.02)  # a fifth
    butterworth = (1.0 / 0.95**2 - 1.0) ** 0.25
    assert flat_ratio(1 / math.sqrt(2)) == pytest.approx(butterworth, abs=1e-4)


@pytest.mark.parametrize(
    ("natural_hz", "damping"), [(40.0, 0.05), (25.0, 0.3)]
)
def test_a_known_mode_comes_back(natural_hz: float, damping: float) -> None:
    result = analyze_resonance(through_mode(natural_hz, damping))
    assert result.natural_hz == pytest.approx(natural_hz, rel=2e-3)
    assert result.damping_ratio == pytest.approx(damping, rel=0.03)
    assert result.gain_nm_a == pytest.approx(KT, rel=5e-3)
    expected = flat_ratio(damping) * natural_hz
    assert result.flat_hz == pytest.approx(expected, rel=0.01)
    assert not result.flat_is_lower_bound
    assert result.kept.all()  # no noise: every frequency is coherent


def test_a_rigid_cradle_is_flat_to_the_band_at_least() -> None:
    result = analyze_resonance(through_mode(0.0, 0.0))
    assert math.isnan(result.natural_hz)
    assert result.flat_is_lower_bound
    assert result.flat_hz == pytest.approx(200.0, abs=0.5)
    assert result.gain_nm_a == pytest.approx(KT, rel=1e-3)
    test = CradleResonanceTest()
    summary = test.summary(result)
    assert "natural_hz" not in summary
    labels = [row.label for row in test.datasheet_rows(summary)]
    assert labels[-1] == "Cradle flat within 5% up to at least"
    assert test.headline(result).startswith("No resonance below 200 Hz")


def test_its_datasheet_lines_with_a_mode() -> None:
    rows = CradleResonanceTest.datasheet_rows(
        {
            "gain_nm_a": 0.95,
            "gain_ci95_nm_a": 0.001,
            "flat_hz": 12.1,
            "flat_is_lower_bound": 0.0,
            "natural_hz": 40.0,
            "natural_ci95_hz": 0.01,
            "damping_ratio": 0.05,
            "damping_ci95": 0.0002,
        }
    )
    assert [(r.key, r.from_cradle) for r in rows] == [
        ("cradle_gain_nm_a", True),
        ("cradle_natural_hz", False),
        ("cradle_damping_ratio", False),
        ("cradle_flat_hz", False),
    ]
    assert rows[-1].label == "Cradle flat within 5% up to"


def test_a_short_run_drives_the_current_and_reads_the_cradle() -> None:
    test = CradleResonanceTest(CradleResonanceSettings(record_s=10.0))
    bench = SimBench()
    events = ListSink()
    run = test.execute(bench.rig(), events)
    assert len(run.record.states) == 10_000
    assert run.torque_nm.size == 10_000
    blocks = [e for e in events.events if isinstance(e, TorqueSamples)]
    assert len(blocks) == 10  # one for each second
    sent = [e for e in events.events if isinstance(e, DriveStates)]
    assert sum(len(e.states) for e in sent) == 11_000  # with settling
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.unit for p in progress] == ["s"] * 10
    assert progress[-1].done == progress[-1].total == 10
    iq = np.array([s.iq_a for s in run.record.states])
    assert np.std(iq) == pytest.approx(1.0, rel=0.2)  # the drive's lag


def test_it_runs_locked_with_the_speed_held_down() -> None:
    assert CradleResonanceTest.configuration is Configuration.LOCKED
    assert CradleResonanceTest.calibrated_cradle
    limits = CradleResonanceTest().safety_limits(BOTWHEEL_LIMITS)
    assert limits.max_speed_rad_s == 2.0
