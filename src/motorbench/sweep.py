"""Held and sine commands, and the frequency response they give.

Torres et al. (2026, Sec. 4.1) excite each test frequency for five
periods. Here two more periods come first and are left out, so the
loop has settled. The command and the readings are then each fitted
with a sine at the test frequency by least squares, which leaves out
noise and harmonics at other frequencies: the stepped-sine method
(Pintelon and Schoukens, 2012, Sec. 5.2.2). The ratio of the two fitted
sines is the frequency response at that frequency (decision 012).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity;
reviewed and edited by me.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from motorbench.events import AbsorberStates, DriveStates, EventSink
from motorbench.interfaces import DriveState
from motorbench.procedure import Rig

PERIODS = 5
"""Periods fitted at each frequency (Torres et al., 2026)."""

SETTLE_PERIODS = 2
"""Periods left out first, while the loop settles."""

REST_S = 1.0
"""Time held at rest at the start of a trial, and at its end."""

PERIOD_S = 0.001
"""Time between commands and between readings for a sine.

On the rig, both go over CAN at 1 ms, with the drive's encoder
messages set faster than their 10 ms default. Ten readings a period
then allow sines up to 100 Hz.
"""

MIN_FIT_R2 = 0.85
"""Smallest R² of a sine fit for its frequency to be used.

By analogy with the coherence above 0.85 that Lee et al. (2019, Sec.
II-B-2) required.
"""

ZERO_SIGNAL_REL_TOL = 1e-12
"""Relative standard-deviation floor below which a reading is constant.

Signals whose centered standard deviation is at or below this share of
max(1, |mean|) carry only floating-point rounding dust and return
(0j, 0.0) instead of a false R² = 1.0 fit (audit F58).
"""


@dataclass(frozen=True)
class Record:
    """Commands sent and readings taken while driving one input.

    Attributes:
        t_s: Clock time of each command. Its reading is taken one
            period later and keeps its own time.
        command: The command sent at each time.
        states: The drive's reading after each command.
        absorber: The absorber's reading after each command, when it
            loaded the motor; empty otherwise.
    """

    t_s: NDArray[np.float64]
    command: NDArray[np.float64]
    states: tuple[DriveState, ...]
    absorber: tuple[DriveState, ...] = ()

    def reading(
        self, field: str
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return the reading times and one field of the readings."""
        t_s = np.array([state.t_s for state in self.states])
        values = np.array([getattr(state, field) for state in self.states])
        return t_s, values


def log_frequencies(low_hz: float, high_hz: float, count: int) -> list[float]:
    """Return count frequencies spaced evenly on a log scale."""
    return [float(f) for f in np.geomspace(low_hz, high_hz, count)]


def drive(
    rig: Rig,
    events: EventSink,
    send: Callable[[float], None],
    command: Callable[[float], float],
    duration_s: float,
    period_s: float,
    load: Callable[[float], float] | None = None,
) -> Record:
    """Send command(t) every period, reading the drive after each.

    Every reading of both drives is sent out (decision 005).

    Args:
        rig: The rig; its drive and clock are used.
        events: Where the readings go.
        send: The drive command to use, such as set_velocity.
        command: The command at each time from the start.
        duration_s: How long to drive.
        period_s: Time between commands, and between readings.
        load: The absorber's current at each time from the start, in
            the loaded configuration (decision 014). It is sent every
            period, so the absorber is never left unchecked, and its
            readings go in the record.

    Raises:
        ValueError: If a load is given but the rig has no absorber.
    """
    absorber = rig.absorber
    if load is not None and absorber is None:
        raise ValueError("Only a rig with an absorber can load the motor.")
    start_s = rig.clock.now_s()
    ticker = rig.clock.ticker(period_s)
    times, commands, states, loads = [], [], [], []
    for _ in range(round(duration_s / period_s)):
        now_s = rig.clock.now_s()
        value = command(now_s - start_s)
        send(value)
        if load is not None and absorber is not None:
            absorber.set_current(load(now_s - start_s))
        times.append(now_s)
        commands.append(value)
        ticker.wait()
        states.append(rig.drive.read_state())
        if load is not None and absorber is not None:
            loads.append(absorber.read_state())
    events.emit(DriveStates(tuple(states)))
    if loads:
        events.emit(AbsorberStates(tuple(loads)))
    return Record(
        np.array(times), np.array(commands), tuple(states), tuple(loads)
    )


def constant(value: float) -> Callable[[float], float]:
    """Return a command that holds one value."""
    return lambda _: value


def sine(
    centre: float, amplitude: float, frequency_hz: float
) -> Callable[[float], float]:
    """Return a sine command, by the time from its start."""
    w = 2.0 * math.pi * frequency_hz
    return lambda t: centre + amplitude * math.sin(w * t)


def ramp(start: float, target: float, rate: float) -> Callable[[float], float]:
    """Return a command that ramps from start to target, then holds."""
    span = target - start
    return lambda t: start + math.copysign(min(rate * t, abs(span)), span)


def sine_fit(
    t_s: NDArray[np.float64], values: NDArray[np.float64], frequency_hz: float
) -> tuple[complex, float]:
    """Fit values with an offset plus a sine at frequency_hz.

    Returns the sine's phasor X, so that values ≈ c + Re(X e^(jωt)),
    and the share of the values' variance the fit explains (R²). A
    constant or zero-motion signal returns (0j, 0.0) (audit F58).
    """
    if values.size == 0:
        return 0j, 0.0
    mean = float(values.mean())
    centered = values - mean
    scale = max(1.0, abs(mean))
    if (
        float(np.ptp(values)) == 0.0
        or float(np.var(centered)) <= (ZERO_SIGNAL_REL_TOL * scale) ** 2
    ):
        return 0j, 0.0
    w = 2.0 * math.pi * frequency_hz * t_s
    basis = np.column_stack([np.ones_like(w), np.cos(w), np.sin(w)])
    coef, *_ = np.linalg.lstsq(basis, values, rcond=None)
    spread = float(np.var(values))
    residual = float(np.var(values - basis @ coef))
    r_squared = 1.0 - residual / spread if spread > 0.0 else 0.0
    return complex(coef[1], -coef[2]), r_squared


def fitted_periods(
    t_s: NDArray[np.float64], frequency_hz: float, start_s: float
) -> NDArray[np.bool_]:
    """Select the PERIODS whole periods after the settling periods."""
    period_s = 1.0 / frequency_hz
    begin_s = start_s + SETTLE_PERIODS * period_s - 1e-9
    return (t_s >= begin_s) & (t_s < begin_s + PERIODS * period_s)


def response(
    record: Record, frequency_hz: float, field: str
) -> tuple[complex, float]:
    """Return the frequency response from a sine record, and its R².

    The response is the reading's fitted sine over the command's, both
    on the same clock, so it includes every delay between them. R² is
    the reading fit's: a low value means noise or distortion.
    """
    start_s = float(record.t_s[0])
    keep = fitted_periods(record.t_s, frequency_hz, start_s)
    command, _ = sine_fit(record.t_s[keep], record.command[keep], frequency_hz)
    t_s, values = record.reading(field)
    keep = fitted_periods(t_s, frequency_hz, start_s)
    output, r_squared = sine_fit(t_s[keep], values[keep], frequency_hz)
    if command == 0j:
        return 0j, 0.0
    return output / command, r_squared
