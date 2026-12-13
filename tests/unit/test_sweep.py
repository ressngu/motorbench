"""Unit tests for the held and sine commands and the sine fit.

The fit is checked against sines of known amplitude and phase, and the
response against a known gain and delay.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity;
reviewed and edited by me.
"""

import math

import numpy as np
import pytest

from motorbench.events import AbsorberStates, DriveStates, ListSink
from motorbench.interfaces import DriveState
from motorbench.procedure import Configuration
from motorbench.sim import SimBench
from motorbench.sweep import (
    PERIODS,
    SETTLE_PERIODS,
    Record,
    drive,
    fitted_periods,
    log_frequencies,
    ramp,
    response,
    sine,
    sine_fit,
)

T_S = np.arange(0.0, 1.0, 0.001)
"""One second of times, every 1 ms."""


def test_the_fit_recovers_amplitude_and_phase() -> None:
    # values = c + A cos(wt + phi), so the phasor is A e^(j phi).
    w = 2.0 * math.pi * 5.0
    values = 3.0 + 2.0 * np.cos(w * T_S - 0.7)
    phasor, r_squared = sine_fit(T_S, values, 5.0)
    assert abs(phasor) == pytest.approx(2.0)
    assert np.angle(phasor) == pytest.approx(-0.7)
    assert r_squared == pytest.approx(1.0)


def test_the_fit_leaves_out_harmonics_and_reports_them() -> None:
    # Over whole periods, a third harmonic is orthogonal to the
    # fundamental: it lowers R² but not the phasor.
    w = 2.0 * math.pi * 5.0
    values = np.sin(w * T_S) + 0.5 * np.sin(3.0 * w * T_S)
    phasor, r_squared = sine_fit(T_S, values, 5.0)
    assert phasor == pytest.approx(complex(0.0, -1.0), abs=1e-9)
    assert r_squared == pytest.approx(1.0 / 1.25)  # power 0.5 of 0.625


@pytest.mark.parametrize("level", [0.0, math.pi, 4.0, 100.0])
def test_a_constant_fits_with_no_sine(level: float) -> None:
    # Audit F58: a constant or zero-motion signal has no sine component
    # and must report R² = 0.0 rather than 1.0 or cancellation noise.
    phasor, r_squared = sine_fit(T_S, np.full(T_S.size, level), 5.0)
    assert phasor == 0j
    assert r_squared == 0.0


def test_response_on_a_constant_reading_has_zero_r_squared() -> None:
    # Audit F58: zero shaft motion yields zero phasor and R² = 0.0.
    f = 10.0
    w = 2.0 * math.pi * f
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / f, 0.001)
    command = np.sin(w * t_s)
    record = Record(t_s, command, states(t_s + 0.001, np.full(t_s.size, 3.0)))
    t, r_squared = response(record, f, "speed_rad_s")
    assert t == 0j
    assert r_squared == 0.0


def test_the_fitted_periods_follow_the_settling_periods() -> None:
    keep = fitted_periods(T_S + 2.0, 10.0, 2.0)
    assert keep.sum() == PERIODS * 100  # 100 readings a period
    assert T_S[keep][0] == pytest.approx(SETTLE_PERIODS / 10.0)


def test_frequencies_are_spaced_evenly_on_a_log_scale() -> None:
    f = log_frequencies(0.5, 100.0, 20)
    assert (f[0], f[-1]) == pytest.approx((0.5, 100.0))
    ratios = np.array(f[1:]) / np.array(f[:-1])
    assert ratios == pytest.approx(np.full(19, 200.0 ** (1 / 19)))


def test_a_ramp_moves_at_its_rate_then_holds() -> None:
    down = ramp(10.0, 4.0, 2.0)
    assert [down(t) for t in (0.0, 1.0, 3.0, 9.0)] == [10.0, 8.0, 4.0, 4.0]
    assert ramp(3.0, 3.0, 2.0)(1.0) == 3.0


def test_a_sine_command_starts_at_its_centre() -> None:
    command = sine(10.0, 2.0, 5.0)
    assert command(0.0) == 10.0
    assert command(0.05) == pytest.approx(12.0)  # a quarter period


def test_a_load_needs_the_absorber() -> None:
    rig = SimBench(configuration=Configuration.FREE).rig()
    with pytest.raises(ValueError, match="absorber"):
        drive(
            rig,
            ListSink(),
            rig.drive.set_velocity,
            sine(0, 0, 1),
            0.01,
            0.001,
            sine(0, 0, 1),
        )


def states(t_s: np.ndarray, speed: np.ndarray) -> tuple[DriveState, ...]:
    """Make readings with the given times and speeds."""
    return tuple(
        DriveState(float(t), 0.0, float(s), 0.0, 36.0, 25.0, 0.0)
        for t, s in zip(t_s, speed, strict=True)
    )


def test_the_response_has_the_gain_and_delay_between_them() -> None:
    # Half the command's size, 10 ms late: T = 0.5 e^(-jw 0.01).
    f = 4.0
    w = 2.0 * math.pi * f
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / f, 0.001) + 7.0
    command = 10.0 + np.sin(w * (t_s - 7.0))
    read_s = t_s + 0.001
    speed = 10.0 + 0.5 * np.sin(w * (read_s - 7.0 - 0.01))
    record = Record(t_s, command, states(read_s, speed))
    t, r_squared = response(record, f, "speed_rad_s")
    assert abs(t) == pytest.approx(0.5)
    assert np.angle(t) == pytest.approx(-w * 0.01)
    assert r_squared == pytest.approx(1.0)


def test_drive_sends_each_command_and_reads_after_it() -> None:
    bench = SimBench(configuration=Configuration.FREE)
    rig = bench.rig()
    rig.drive.enable()
    events = ListSink()
    sent: list[float] = []
    record = drive(rig, events, sent.append, lambda t: 2.0 * t, 0.05, 0.001)
    assert len(record.t_s) == len(record.states) == 50
    assert sent == pytest.approx(list(2.0 * (record.t_s - record.t_s[0])))
    read_s, _ = record.reading("speed_rad_s")
    assert read_s - record.t_s == pytest.approx(np.full(50, 0.001))
    (event,) = events.events
    assert isinstance(event, DriveStates)
    assert event.states == record.states


def test_drive_sends_out_the_absorbers_readings_under_a_load() -> None:
    rig = SimBench(configuration=Configuration.LOADED).rig()
    assert rig.absorber is not None
    rig.drive.enable()
    rig.absorber.enable()
    events = ListSink()
    record = drive(
        rig,
        events,
        rig.drive.set_velocity,
        sine(0, 0, 1),
        0.05,
        0.001,
        sine(0.0, 2.0, 10.0),
    )
    motor, absorber = events.events
    assert isinstance(motor, DriveStates)
    assert isinstance(absorber, AbsorberStates)
    assert absorber.states == record.absorber
    assert len(absorber.states) == len(motor.states) == 50
