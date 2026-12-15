"""Speed-loop and position-loop tests: a step, then a stepped sine.

With the shaft free, each trial commands a step and holds it, then
drives a sine at each test frequency in turn (Torres et al., 2026,
Sec. 4.1, NL-1 to NL-4; Lee et al., 2019, Sec. II-D). The step gives
the rise time, overshoot, settling time, steady-state error and
Torres et al.'s Dynamic Stability Score. The sines give the loop's
frequency response T: its Bode plot and -3 dB bandwidth, and, from
the open loop L = T / (1 - T), its Nyquist plot and stability margins
(decision 012). Every reading is sent out as events, so the run
folder keeps them (decision 005).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from abc import abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

from motorbench.driven import (
    ABSORBER_KT_NM_A,
    absorber_kt,
    absorber_max_load,
    rpm,
)
from motorbench.events import EventSink, Progress, TrialRow
from motorbench.intervals import mean_ci, mean_half_widths
from motorbench.params import (
    check_params,
    param,
)
from motorbench.procedure import (
    Configuration,
    DatasheetRow,
    LivePlot,
    Rig,
    TestWithSettings,
)
from motorbench.rounding import with_interval, with_unit
from motorbench.sweep import (
    MIN_FIT_R2,
    PERIOD_S,
    PERIODS,
    REST_S,
    SETTLE_PERIODS,
    Record,
    constant,
    drive,
    log_frequencies,
    response,
    sine,
)

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

SETTLE_S = 1.0
"""Time held at the sine's centre before the first frequency."""

BAND_DB = -3.0
"""Gain that defines the bandwidth (Lee et al., 2019, Sec. II-D)."""

FINAL_SHARE = 0.2
"""Last share of the step's hold taken as steady (Torres et al.)."""

RECOVERED_SHARE = 0.05
"""Band around the command that counts as recovered from a load step.

5% of the command, as Torres et al. (2026, Sec. 5.1.6) use.
"""

SETTLED_SHARE = 0.02
"""Band around the final value that counts as settled.

2% of the change, as Åström and Murray (2008, Sec. 5.3) use.
"""

ROUNDING_SHARE = 1e-9
"""Share of the step past the final value that is only rounding.

A mean of identical readings can differ from them in the last bit, so
a step that ends exactly on its target would show an overshoot of
about 1e-14%.
"""


@dataclass(frozen=True)
class LoopPlan:
    """A loop test's protocol, in SI units.

    Attributes:
        step: Size of the step, from where the trial starts.
        centre: The sine's centre, or None to centre it where the step
            ends.
        amplitude: The sine's amplitude.
        frequencies_hz: The test frequencies, in order.
        trials: Number of trials.
        outside_delay_ms: Delay between the command and the reading
            that lies outside the loop, taken out before the margins.
        hold_s: How long the step is held.
        load_nm: Torque the absorber holds against the step, or 0 for
            none (decision 014).
        load_on_s: When the load comes on, from the start of each
            trial; it stays on until the trial ends.
        load_hold_s: How long the step is held again once the load is
            on, to see the loop recover; 0 for no such hold.
        rest_s: How long each trial holds its start before the step.
        outside_delay_s: Delay outside the loop, taken out of the
            response before the margins (audit F11).
    """

    step: float
    centre: float | None
    amplitude: float
    frequencies_hz: tuple[float, ...]
    trials: int
    hold_s: float
    load_nm: float = 0.0
    load_on_s: float = math.inf
    load_hold_s: float = 0.0
    rest_s: float = REST_S
    outside_delay_s: float = 0.0


@dataclass(frozen=True)
class SpeedLoopSettings:
    """Speed-loop test settings. The defaults follow decision 012.

    Attributes:
        step_rpm: Size of the speed step, from rest.
        hold_s: How long the step is held.
        centre_rpm: Speed the sine is centred on.
        amplitude_rpm: The sine's amplitude.
        low_hz: Lowest test frequency.
        high_hz: Highest test frequency.
        points: Number of test frequencies, spaced on a log scale.
        trials: Number of trials.
        outside_delay_ms: Delay between the command and the reading
            that lies outside the loop, taken out before the margins.
    """

    # About 40% of the BotWheel's no-load speed at 36 V, so the current
    # stays well within its rating.
    step_rpm: float = param(
        100.0, label="Step", unit="rpm", low=10.0, high=190.0
    )
    # Lee et al. record 3 s; Torres et al. hold 10 s.
    hold_s: float = param(3.0, label="Step hold", unit="s", low=1.0, high=20.0)
    centre_rpm: float = param(
        100.0, label="Sine centre", unit="rpm", low=20.0, high=180.0
    )
    amplitude_rpm: float = param(
        50.0, label="Sine amplitude", unit="rpm", low=5.0, high=90.0
    )
    low_hz: float = param(
        0.5, label="Lowest frequency", unit="Hz", low=0.1, high=10.0
    )
    # Ten readings a period at 1 ms.
    high_hz: float = param(
        100.0, label="Highest frequency", unit="Hz", low=1.0, high=100.0
    )
    points: int = param(20, label="Frequencies", low=5, high=50)
    # Lee et al. repeat each test five times.
    trials: int = param(5, label="Trials", low=2, high=10)
    # The simulator has none; on the rig, the command's CAN latency and
    # the drive's speed filter (audit F11, decision 012's note).
    outside_delay_ms: float = param(
        0.0, label="Delay outside the loop", unit="ms", low=0.0, high=20.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                sine would reach zero speed or 190 rpm.
        """
        check_params(self)
        _check_band(self.low_hz, self.high_hz)
        # Above zero, so friction keeps one sign and the loop is linear
        # about the centre; under 190 rpm (20 rad/s), well below the
        # BotWheel's 30 rad/s safety limit.
        if not 10.0 <= self.centre_rpm - self.amplitude_rpm:
            raise ValueError(
                "The sine must stay above 10 rpm: make the amplitude"
                " smaller than the centre."
            )
        if not self.centre_rpm + self.amplitude_rpm <= 190.0:
            raise ValueError(
                "The sine must stay at or below 190 rpm: the centre plus"
                " the amplitude is too large."
            )


@dataclass(frozen=True)
class PositionLoopSettings:
    """Position-loop test settings. The defaults follow decision 012.

    Attributes:
        step_deg: Size of the position step.
        hold_s: How long the step is held.
        amplitude_deg: The sine's amplitude, about where the step ends.
        low_hz: Lowest test frequency.
        high_hz: Highest test frequency.
        points: Number of test frequencies, spaced on a log scale.
        trials: Number of trials.
        outside_delay_ms: Delay between the command and the reading
            that lies outside the loop, taken out before the margins.
    """

    # Torres et al. step π rad; Lee et al. step 180°, 360° and 720°.
    step_deg: float = param(
        180.0, label="Step", unit="deg", low=1.0, high=720.0
    )
    hold_s: float = param(3.0, label="Step hold", unit="s", low=1.0, high=20.0)
    amplitude_deg: float = param(
        5.0, label="Sine amplitude", unit="deg", low=0.5, high=45.0
    )
    low_hz: float = param(
        0.5, label="Lowest frequency", unit="Hz", low=0.1, high=10.0
    )
    # Torres et al. go to 50 Hz.
    high_hz: float = param(
        30.0, label="Highest frequency", unit="Hz", low=1.0, high=100.0
    )
    points: int = param(20, label="Frequencies", low=5, high=50)
    trials: int = param(5, label="Trials", low=2, high=10)
    # The simulator has none; on the rig, the command's CAN latency and
    # the drive's speed filter (audit F11, decision 012's note).
    outside_delay_ms: float = param(
        0.0, label="Delay outside the loop", unit="ms", low=0.0, high=20.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                shaft could not follow the sine at its highest frequency
                within 20 rad/s.
        """
        check_params(self)
        _check_band(self.low_hz, self.high_hz)
        _check_position_sine(self.amplitude_deg, self.high_hz)


def _check_position_sine(amplitude_deg: float, high_hz: float) -> None:
    """Check that the shaft could follow the sine within 20 rad/s.

    Raises:
        ValueError: If it could not at the highest frequency.
    """
    if not math.radians(amplitude_deg) * 2.0 * math.pi * high_hz <= 20.0:
        raise ValueError(
            "Following the sine at the highest frequency would take"
            " more than 20 rad/s (191 rpm): make the amplitude or the"
            " highest frequency smaller."
        )


def _check_band(low_hz: float, high_hz: float) -> None:
    """Check that the lowest frequency is below the highest.

    Raises:
        ValueError: If it is not.
    """
    if not low_hz < high_hz:
        raise ValueError(
            "The lowest frequency must be below the highest frequency."
        )


DEFAULT_SPEED = SpeedLoopSettings()
"""The speed-loop protocol of decision 012."""

DEFAULT_POSITION = PositionLoopSettings()
"""The position-loop protocol of decision 012."""


@dataclass(frozen=True)
class LoadedSpeedLoopSettings:
    """Loaded speed-loop settings. The defaults follow decision 014.

    The sines are the speed-loop test's, 100 ± 50 rpm, so the two
    tests compare.

    Attributes:
        step_rpm: Size of the speed step, from rest.
        hold_s: How long the step is held before the load comes on.
        load_nm: Torque the absorber holds against the motor.
        load_hold_s: How long the step is held with the load on.
        low_hz: Lowest test frequency.
        high_hz: Highest test frequency.
        points: Number of test frequencies, spaced on a log scale.
        trials: Number of trials.
        outside_delay_ms: Delay between the command and the reading
            that lies outside the loop, taken out before the margins.
    """

    step_rpm: float = param(
        100.0, label="Step", unit="rpm", low=10.0, high=190.0
    )
    # Torres et al. (DL-1): 5 s, then the load for 1 min.
    hold_s: float = param(5.0, label="Step hold", unit="s", low=1.0, high=20.0)
    # Broad form sanity cap; check_rig() enforces the rig file's
    # [absorber] max_load_nm (audit F85).
    load_nm: float = param(
        2.0, label="Load torque", unit="N·m", low=0.1, high=50.0
    )
    load_hold_s: float = param(
        60.0, label="Load hold", unit="s", low=5.0, high=120.0
    )
    low_hz: float = param(
        0.5, label="Lowest frequency", unit="Hz", low=0.1, high=10.0
    )
    # Torres et al. (DL-2) go to 100 Hz.
    high_hz: float = param(
        100.0, label="Highest frequency", unit="Hz", low=1.0, high=100.0
    )
    points: int = param(20, label="Frequencies", low=5, high=50)
    trials: int = param(5, label="Trials", low=2, high=10)
    # The simulator has none; on the rig, the command's CAN latency and
    # the drive's speed filter (audit F11, decision 012's note).
    outside_delay_ms: float = param(
        0.0, label="Delay outside the loop", unit="ms", low=0.0, high=20.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                lowest frequency is not below the highest.
        """
        check_params(self)
        _check_band(self.low_hz, self.high_hz)


@dataclass(frozen=True)
class LoadedPositionLoopSettings:
    """Loaded position-loop settings. The defaults follow decision 014.

    Attributes:
        step_deg: Size of the position step.
        hold_s: How long the step is held.
        load_nm: Torque the absorber holds against the step.
        amplitude_deg: The sine's amplitude, about where the step ends.
        low_hz: Lowest test frequency.
        high_hz: Highest test frequency.
        points: Number of test frequencies, spaced on a log scale.
        trials: Number of trials.
        outside_delay_ms: Delay between the command and the reading
            that lies outside the loop, taken out before the margins.
    """

    step_deg: float = param(
        180.0, label="Step", unit="deg", low=1.0, high=720.0
    )
    # Torres et al. (DL-5): 2 s at the start, then 2 s at the step.
    hold_s: float = param(2.0, label="Step hold", unit="s", low=1.0, high=20.0)
    # Broad form sanity cap; check_rig() enforces the rig file's
    # [absorber] max_load_nm (audit F85).
    load_nm: float = param(
        2.0, label="Load torque", unit="N·m", low=0.1, high=50.0
    )
    amplitude_deg: float = param(
        5.0, label="Sine amplitude", unit="deg", low=0.5, high=45.0
    )
    low_hz: float = param(
        0.5, label="Lowest frequency", unit="Hz", low=0.1, high=10.0
    )
    high_hz: float = param(
        30.0, label="Highest frequency", unit="Hz", low=1.0, high=100.0
    )
    points: int = param(20, label="Frequencies", low=5, high=50)
    trials: int = param(5, label="Trials", low=2, high=10)
    # The simulator has none; on the rig, the command's CAN latency and
    # the drive's speed filter (audit F11, decision 012's note).
    outside_delay_ms: float = param(
        0.0, label="Delay outside the loop", unit="ms", low=0.0, high=20.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: As for the position-loop test's settings.
        """
        check_params(self)
        _check_band(self.low_hz, self.high_hz)
        _check_position_sine(self.amplitude_deg, self.high_hz)


DEFAULT_LOADED_SPEED = LoadedSpeedLoopSettings()
"""The loaded speed-loop protocol of decision 014."""

DEFAULT_LOADED_POSITION = LoadedPositionLoopSettings()
"""The loaded position-loop protocol of decision 014."""

POSITION_LOAD_ON_S = 0.5
"""When the load comes on in a loaded position trial (Torres, DL-5)."""

POSITION_REST_S = 2.0
"""How long a loaded position trial holds its start (Torres, DL-5)."""


@dataclass(frozen=True)
class LoopTrial:
    """One trial's records.

    Attributes:
        rest: Holding the start, before the step.
        step: Holding the step.
        sines: Each test frequency with its record, in order.
        load: Holding the step again as the load came on, if the
            protocol has that.
    """

    rest: Record
    step: Record
    sines: tuple[tuple[float, Record], ...]
    load: Record | None = None


@dataclass(frozen=True)
class LoopRun:
    """Everything a loop test recorded.

    Attributes:
        trials: The trials, in order.
        field: The ``DriveState`` field the loop controls.
        outside_delay_s: Delay outside the loop, to take out before
            the margins.
    """

    trials: tuple[LoopTrial, ...]
    field: str
    outside_delay_s: float = 0.0


@dataclass(frozen=True, eq=False)
class StepResponse:
    """One trial's step, and what it shows.

    Attributes:
        t_s: Time of each reading after the step was commanded.
        value: Each reading, from where the trial started.
        size: The step commanded.
        rise_s: Time from 10% to 90% of the way to the final value.
        overshoot_pct: How far the response passed the final value,
            as a share of the change.
        settling_s: Time after the step until the response stays
            within 2% of the change from its final value.
        steady_error_pct: Command less the final value, as a share of
            the step.
        dss_pct: Peak to peak of the final 20% as a share of the step:
            Torres et al.'s Dynamic Stability Score (Eq. 6).
    """

    t_s: NDArray[np.float64]
    value: NDArray[np.float64]
    size: float
    rise_s: float
    overshoot_pct: float
    settling_s: float
    steady_error_pct: float
    dss_pct: float


@dataclass(frozen=True, eq=False)
class LoadStep:
    """How the loop held its command as the load came on.

    Torres et al.'s Dynamic Robustness (2026, Eq. 10).

    Attributes:
        t_s: Time of each reading after the load came on.
        value: Each reading, from where the trial started.
        dip: Largest departure from the command, in SI units: DR_A.
        recovery_s: Time after the load came on until the reading
            stays within 5% of the command: DR_Tr. NaN if it never
            does.
    """

    t_s: NDArray[np.float64]
    value: NDArray[np.float64]
    dip: float
    recovery_s: float


@dataclass(frozen=True)
class Margins:
    """Stability margins of an open loop, or None if not reached.

    Attributes:
        crossover_hz: Frequency where the open loop's gain is 1.
        phase_margin_deg: 180° plus its phase there.
        phase_crossover_hz: Frequency where its phase is -180°.
        gain_margin_db: Minus its gain there.
    """

    crossover_hz: float | None
    phase_margin_deg: float | None
    phase_crossover_hz: float | None
    gain_margin_db: float | None


@dataclass(frozen=True, eq=False)
class LoopResult:
    """The loop's frequency response and steps, trial by trial.

    Attributes:
        frequencies_hz: The test frequencies.
        response: T at each frequency, one row per trial.
        fit_r2: R² of each reading's sine fit, as ``response``.
        kept: The frequencies whose fits all reach MIN_FIT_R2.
        bandwidths_hz: Each trial's -3 dB bandwidth, or None if its
            gain stays above -3 dB.
        margins: Each trial's stability margins.
        steps: Each trial's step.
        loads: Each trial's response to the load coming on, if the
            protocol has that.
        outside_delay_s: Delay outside the loop, taken out of the
            response before computing the margins and Nyquist curve
            (audit F11, F60).
    """

    frequencies_hz: NDArray[np.float64]
    response: NDArray[np.complex128]
    fit_r2: NDArray[np.float64]
    kept: NDArray[np.bool_]
    bandwidths_hz: tuple[float | None, ...]
    margins: tuple[Margins, ...]
    steps: tuple[StepResponse, ...]
    loads: tuple[LoadStep, ...] = ()
    outside_delay_s: float = 0.0

    @property
    def gain_db(self) -> NDArray[np.float64]:
        """Return the gain of T, in dB, as ``response``."""
        return _gain_db(self.response)

    @property
    def phase_deg(self) -> NDArray[np.float64]:
        """Return the phase of T, unwrapped along kept frequencies."""
        raw = np.angle(self.response)
        out: NDArray[np.float64] = np.degrees(raw)
        if self.kept.any():
            out[:, self.kept] = np.degrees(
                np.unwrap(raw[:, self.kept], axis=1)
            )
        return out


class LoopResponseTest[SettingsT: DataclassInstance](
    TestWithSettings[LoopRun, LoopResult, SettingsT]
):
    """A loop's step and frequency response (decision 012).

    The speed and position tests differ only in the command they send,
    the reading they fit, where each trial starts and their units.
    """

    configuration = Configuration.FREE
    trace = "speed_rad_s"
    live_plot = LivePlot(
        x="frequency_hz",
        y="gain_db",
        x_label="Frequency (Hz)",
        y_label="Gain (dB)",
        x_log=True,
    )
    field: ClassVar[str]
    """The ``DriveState`` field the loop controls."""
    quantity: ClassVar[str]
    """What the loop controls, for the plots."""
    unit: ClassVar[str]
    """Unit the plots show it in."""
    scale: ClassVar[float]
    """Converts the SI value to ``unit``."""
    si_unit: ClassVar[str]
    """The SI unit, as summary keys spell it, such as ``rad_s``."""

    @abstractmethod
    def plan(self) -> LoopPlan:
        """Return the protocol, in SI units."""

    @abstractmethod
    def sender(self, rig: Rig) -> Callable[[float], None]:
        """Return the drive command this loop follows."""

    @abstractmethod
    def origin(self, rig: Rig) -> float:
        """Return where a trial starts: its rest command."""

    def execute(self, rig: Rig, events: EventSink) -> LoopRun:
        """Run each trial, then hold the start again with no load.

        Each frequency's response is sent out as it is measured, for
        the live Bode plot, and every reading goes out too.
        """
        plan = self.plan()
        send = self.sender(rig)
        rig.drive.enable()
        unloaded = None
        if plan.load_nm > 0.0:
            if rig.absorber is None:  # check_rig makes this unreachable
                raise ValueError("A load needs the absorber.")
            rig.absorber.enable()
            unloaded = constant(0.0)
        trials = tuple(
            self._trial(rig, events, send, plan, number)
            for number in range(1, plan.trials + 1)
        )
        drive(
            rig,
            events,
            send,
            constant(self.origin(rig)),
            REST_S,
            PERIOD_S,
            unloaded,
        )
        return LoopRun(trials, self.field, plan.outside_delay_s)

    def check_rig(self, rig: Rig) -> None:
        """Check the rig setup and absorber load limit (audit F85)."""
        super().check_rig(rig)
        load_nm = self.plan().load_nm
        if load_nm > 0.0:
            max_load = absorber_max_load(rig)
            if load_nm > max_load:
                raise ValueError(
                    f"Load torque {load_nm:g} N·m is above the absorber's"
                    f" {max_load:g} N·m limit."
                )

    def _trial(
        self,
        rig: Rig,
        events: EventSink,
        send: Callable[[float], None],
        plan: LoopPlan,
        number: int,
    ) -> LoopTrial:
        """Rest, step, then drive a sine at each frequency.

        With a load, the absorber holds it from plan.load_on_s into the
        trial, and the step may be held again as it comes on.
        """
        per_trial = 1 + len(plan.frequencies_hz)
        total = plan.trials * per_trial
        done = (number - 1) * per_trial
        elapsed_s = 0.0
        kt = absorber_kt(rig)

        def part(
            command: Callable[[float], float], duration_s: float
        ) -> Record:
            nonlocal elapsed_s
            record = drive(
                rig,
                events,
                send,
                command,
                duration_s,
                PERIOD_S,
                _load(plan, elapsed_s, kt),
            )
            elapsed_s += duration_s
            return record

        start = self.origin(rig)
        target = start + plan.step
        rest = part(constant(start), plan.rest_s)
        step = part(constant(target), plan.hold_s)
        message = f"Trial {number}: step"
        events.emit(Progress(done + 1, total, message, "points"))
        load = None
        if plan.load_hold_s > 0.0:
            load = part(constant(target), plan.load_hold_s)
        centre = target if plan.centre is None else plan.centre
        part(constant(centre), SETTLE_S)
        sines = []
        for k, frequency_hz in enumerate(plan.frequencies_hz, start=2):
            record = part(
                sine(centre, plan.amplitude, frequency_hz),
                (SETTLE_PERIODS + PERIODS) / frequency_hz,
            )
            sines.append((frequency_hz, record))
            t, r_squared = response(record, frequency_hz, self.field)
            gain_mag = abs(t)
            events.emit(
                TrialRow(
                    {
                        "trial": number,
                        "frequency_hz": frequency_hz,
                        "gain_db": (
                            20.0 * math.log10(gain_mag)
                            if gain_mag > 0.0
                            else math.nan
                        ),
                        "phase_deg": math.degrees(np.angle(t)),
                        "fit_r2": r_squared,
                    }
                )
            )
            message = f"Trial {number}: {frequency_hz:.3g} Hz"
            events.emit(Progress(done + k, total, message, "points"))
        return LoopTrial(rest, step, tuple(sines), load)

    def analyze(self, data: LoopRun) -> LoopResult:
        """Find each trial's frequency response, margins and step."""
        return analyze_loop(data)

    def summary(self, result: LoopResult) -> dict[str, float]:
        """Return the means and 95% intervals over the trials.

        A value is left out if any trial lacks it, such as a gain
        margin when the phase never reaches -180°.
        """
        out: dict[str, float] = {}

        def add(name: str, unit: str, values: list[float | None]) -> None:
            stat = mean_ci(values)
            if stat is not None:
                out[f"{name}_{unit}"] = stat[0]
                out[f"{name}_ci95_{unit}"] = stat[1]

        add("bandwidth", "hz", list(result.bandwidths_hz))
        m = result.margins
        add("crossover", "hz", [x.crossover_hz for x in m])
        add("phase_margin", "deg", [x.phase_margin_deg for x in m])
        add("phase_crossover", "hz", [x.phase_crossover_hz for x in m])
        add("gain_margin", "db", [x.gain_margin_db for x in m])
        s = result.steps
        add("rise_time", "s", [x.rise_s for x in s])
        add("overshoot", "pct", [x.overshoot_pct for x in s])
        add("settling_time", "s", [x.settling_s for x in s])
        add("steady_error", "pct", [x.steady_error_pct for x in s])
        add("dss", "pct", [x.dss_pct for x in s])
        if result.loads:
            add("load_dip", self.si_unit, [x.dip for x in result.loads])
            add("load_recovery", "s", [x.recovery_s for x in result.loads])
        out["frequencies_used"] = float(result.kept.sum())
        out["min_fit_r2"] = float(result.fit_r2.min())
        # The conditions the results hold for, in display units (F18).
        plan = self.plan()
        out["sine_amplitude"] = plan.amplitude * self.scale
        out["step_size"] = plan.step * self.scale
        out["outside_delay_ms"] = plan.outside_delay_s * 1000.0
        if plan.load_nm > 0.0:
            out["load_nm"] = plan.load_nm
        return out

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the bandwidth, margins, step and any load step.

        Each row names the sine, step or load it holds for, since with
        friction they change the results (F18); runs from before that
        keep their labels.
        """
        sines = steps = removed = ""
        dip, recovery = "dip as the load comes on", "recovery from the load"
        if "sine_amplitude" in summary:
            amplitude = f"{summary['sine_amplitude']:g}"
            step = f"{summary['step_size']:g}"
            sines = f", ±{with_unit(amplitude, cls.unit)} sines"
            steps = f", {with_unit(step, cls.unit)} step"
        if summary.get("outside_delay_ms", 0.0) > 0.0:
            removed = (
                f", {summary['outside_delay_ms']:g} ms outside the loop"
                " taken out"
            )
        if "load_nm" in summary:
            load = f"{summary['load_nm']:g} N·m load"
            dip = f"dip as a {load} comes on"
            recovery = f"recovery from the {load}"
        rows = [
            ("bandwidth", "hz", f"bandwidth (-3 dB){sines}", "Hz"),
            ("phase_margin", "deg", f"phase margin{sines}{removed}", "°"),
            ("gain_margin", "db", f"gain margin{sines}{removed}", "dB"),
            ("rise_time", "s", f"step rise time (10% to 90%){steps}", "s"),
            ("overshoot", "pct", f"step overshoot{steps}", "%"),
            ("load_dip", cls.si_unit, dip, ""),
            ("load_recovery", "s", f"{recovery} (5%)", "s"),
        ]
        out = []
        for name, suffix, label, unit in rows:
            if f"{name}_{suffix}" in summary:
                out.append(
                    DatasheetRow(
                        f"{cls.name}_{name}_{suffix}",
                        f"{cls.title} {label}",
                        summary[f"{name}_{suffix}"],
                        unit or cls.si_unit.replace("_", "/"),
                        summary[f"{name}_ci95_{suffix}"],
                    )
                )
        return out

    def headline(self, result: LoopResult) -> str:
        """Return the bandwidth, phase margin and the step's speed.

        Says so when a result is missing, such as when no frequency's
        fit reaches MIN_FIT_R2.
        """
        s = self.summary(result)
        if "bandwidth_hz" in s:
            parts = [
                "Bandwidth"
                f" {with_interval(s['bandwidth_hz'], s['bandwidth_ci95_hz'])}"
                " Hz (95%)"
            ]
        elif result.kept.any():
            kept_f = result.frequencies_hz[result.kept]
            first_gain = result.gain_db[:, result.kept][:, 0]
            if (first_gain < BAND_DB).any():
                parts = [f"Bandwidth below {kept_f.min():.3g} Hz"]
            else:
                parts = [f"Bandwidth above {kept_f.max():.3g} Hz"]
        else:
            parts = [f"No frequency fitted with R² of {MIN_FIT_R2} or more"]
        if "phase_margin_deg" in s:
            parts.append(f"phase margin {s['phase_margin_deg']:.0f}°")
        if "rise_time_s" in s and "overshoot_pct" in s:
            parts.append(
                f"step rise time {s['rise_time_s'] * 1000.0:.0f} ms,"
                f" overshoot {s['overshoot_pct']:.0f}%"
            )
        return "; ".join(parts)

    def plot(self, result: LoopResult, path: Path) -> None:
        """Save the Bode, Nyquist and step plots."""
        plot_loop(result, path, self)


class SpeedLoopTest(LoopResponseTest[SpeedLoopSettings]):
    """The speed loop's step and frequency response."""

    name = "speed_loop"
    title = "Speed loop"
    method = (
        "Free shaft, speed step then stepped sines, Bode and Nyquist"
        " plots with margins (Torres et al. 2026, NL-1 and NL-2;"
        " Lee et al. 2019, Sec. II-D)"
    )
    field = "speed_rad_s"
    quantity = "Speed"
    unit = "rpm"
    scale = 1.0 / rpm(1.0)
    si_unit = "rad_s"

    @classmethod
    def defaults(cls) -> SpeedLoopSettings:
        """Return the settings of decision 012's protocol."""
        return DEFAULT_SPEED

    def plan(self) -> LoopPlan:
        """Return the protocol, in rad/s."""
        s = self.settings
        return LoopPlan(
            step=rpm(s.step_rpm),
            centre=rpm(s.centre_rpm),
            amplitude=rpm(s.amplitude_rpm),
            frequencies_hz=tuple(
                log_frequencies(s.low_hz, s.high_hz, s.points)
            ),
            trials=s.trials,
            outside_delay_s=s.outside_delay_ms / 1000.0,
            hold_s=s.hold_s,
        )

    def sender(self, rig: Rig) -> Callable[[float], None]:
        """Return the speed command."""
        return rig.drive.set_velocity

    def origin(self, rig: Rig) -> float:
        """Return rest: each trial starts from standstill."""
        return 0.0


class PositionLoopTest(LoopResponseTest[PositionLoopSettings]):
    """The position loop's step and frequency response."""

    name = "position_loop"
    title = "Position loop"
    method = (
        "Free shaft, position step then stepped sines, Bode and Nyquist"
        " plots with margins (Torres et al. 2026, NL-3 and NL-4;"
        " Lee et al. 2019, Sec. II-D)"
    )
    field = "angle_rad"
    quantity = "Angle"
    unit = "°"
    scale = 180.0 / math.pi
    si_unit = "rad"

    @classmethod
    def defaults(cls) -> PositionLoopSettings:
        """Return the settings of decision 012's protocol."""
        return DEFAULT_POSITION

    def plan(self) -> LoopPlan:
        """Return the protocol, in radians."""
        s = self.settings
        return LoopPlan(
            step=math.radians(s.step_deg),
            centre=None,
            amplitude=math.radians(s.amplitude_deg),
            frequencies_hz=tuple(
                log_frequencies(s.low_hz, s.high_hz, s.points)
            ),
            trials=s.trials,
            outside_delay_s=s.outside_delay_ms / 1000.0,
            hold_s=s.hold_s,
        )

    def sender(self, rig: Rig) -> Callable[[float], None]:
        """Return the position command."""
        return rig.drive.set_position

    def origin(self, rig: Rig) -> float:
        """Return the shaft's angle now: each trial starts there."""
        return rig.drive.read_state().angle_rad


class LoadedSpeedLoopTest(LoopResponseTest[LoadedSpeedLoopSettings]):
    """The speed loop's step, load step and response under load."""

    name = "speed_loop_load"
    title = "Speed loop under load"
    method = (
        "Absorber coupled: speed step, then a load step, then stepped"
        " sines under the load (Torres et al. 2026, DL-1 and DL-2)"
    )
    configuration = Configuration.LOADED
    field = "speed_rad_s"
    quantity = "Speed"
    unit = "rpm"
    scale = 1.0 / rpm(1.0)
    si_unit = "rad_s"

    @classmethod
    def defaults(cls) -> LoadedSpeedLoopSettings:
        """Return the settings of decision 014's protocol."""
        return DEFAULT_LOADED_SPEED

    def plan(self) -> LoopPlan:
        """Return the protocol, in rad/s.

        The load comes on after the step's hold and stays on through
        the sines.
        """
        s = self.settings
        return LoopPlan(
            step=rpm(s.step_rpm),
            centre=rpm(DEFAULT_SPEED.centre_rpm),
            amplitude=rpm(DEFAULT_SPEED.amplitude_rpm),
            frequencies_hz=tuple(
                log_frequencies(s.low_hz, s.high_hz, s.points)
            ),
            trials=s.trials,
            outside_delay_s=s.outside_delay_ms / 1000.0,
            hold_s=s.hold_s,
            load_nm=s.load_nm,
            load_on_s=REST_S + s.hold_s,
            load_hold_s=s.load_hold_s,
        )

    def sender(self, rig: Rig) -> Callable[[float], None]:
        """Return the speed command."""
        return rig.drive.set_velocity

    def origin(self, rig: Rig) -> float:
        """Return rest: each trial starts from standstill."""
        return 0.0


class LoadedPositionLoopTest(LoopResponseTest[LoadedPositionLoopSettings]):
    """The position loop's step and response under load."""

    name = "position_loop_load"
    title = "Position loop under load"
    method = (
        "Absorber coupled: position step under a load, then stepped"
        " sines under it (Torres et al. 2026, DL-5 and DL-3)"
    )
    configuration = Configuration.LOADED
    field = "angle_rad"
    quantity = "Angle"
    unit = "°"
    scale = 180.0 / math.pi
    si_unit = "rad"

    @classmethod
    def defaults(cls) -> LoadedPositionLoopSettings:
        """Return the settings of decision 014's protocol."""
        return DEFAULT_LOADED_POSITION

    def plan(self) -> LoopPlan:
        """Return the protocol, in radians.

        The load comes on 0.5 s into the 2 s rest and stays on through
        the step and the sines.
        """
        s = self.settings
        return LoopPlan(
            step=math.radians(s.step_deg),
            centre=None,
            amplitude=math.radians(s.amplitude_deg),
            frequencies_hz=tuple(
                log_frequencies(s.low_hz, s.high_hz, s.points)
            ),
            trials=s.trials,
            outside_delay_s=s.outside_delay_ms / 1000.0,
            hold_s=s.hold_s,
            load_nm=s.load_nm,
            load_on_s=POSITION_LOAD_ON_S,
            rest_s=POSITION_REST_S,
        )

    def sender(self, rig: Rig) -> Callable[[float], None]:
        """Return the position command."""
        return rig.drive.set_position

    def origin(self, rig: Rig) -> float:
        """Return the shaft's angle now: each trial starts there."""
        return rig.drive.read_state().angle_rad


def _load(
    plan: LoopPlan,
    elapsed_s: float,
    absorber_kt_nm_a: float = ABSORBER_KT_NM_A,
) -> Callable[[float], float] | None:
    """Return the absorber's current for a part of a trial, or None.

    The part starts elapsed_s into the trial; the load opposes the
    step, from plan.load_on_s on.
    """
    if plan.load_nm <= 0.0:
        return None
    current_a = -math.copysign(plan.load_nm, plan.step) / absorber_kt_nm_a
    on_s = plan.load_on_s - elapsed_s - 1e-9
    return lambda t: current_a if t >= on_s else 0.0


def _gain_db(values: NDArray[np.complex128]) -> NDArray[np.float64]:
    """Return 20 log10(|values|), with NaN where |values| is zero."""
    mag = np.abs(values)
    with np.errstate(divide="ignore"):
        db: NDArray[np.float64] = np.where(
            mag > 0.0, 20.0 * np.log10(mag), math.nan
        )
    return db


def analyze_loop(run: LoopRun) -> LoopResult:
    """Find each trial's frequency response, margins and step.

    A delay outside the loop, between the command and the reading,
    lags T's phase without changing its gain. It leaves the bandwidth
    alone but would bias L = T / (1 - T): on the simulated speed loop,
    2 ms takes the phase margin from 75.5° to 70.1° and makes up a
    20 dB gain margin. So it is taken out of T before the margins
    (audit F11).
    """
    frequencies = np.array([f for f, _ in run.trials[0].sines])
    fits = [
        [response(record, f, run.field) for f, record in trial.sines]
        for trial in run.trials
    ]
    t = np.array([[value for value, _ in row] for row in fits])
    r2 = np.array([[fit for _, fit in row] for row in fits])
    kept = (r2 >= MIN_FIT_R2).all(axis=0)
    f_kept = frequencies[kept]
    undelayed = t * np.exp(2j * math.pi * frequencies * run.outside_delay_s)
    return LoopResult(
        frequencies_hz=frequencies,
        response=t,
        fit_r2=r2,
        kept=kept,
        bandwidths_hz=tuple(
            bandwidth_hz(f_kept, _gain_db(row[kept])) for row in t
        ),
        margins=tuple(margins(f_kept, row[kept]) for row in undelayed),
        steps=tuple(step_response(trial, run.field) for trial in run.trials),
        loads=tuple(
            load_response(trial, run.field)
            for trial in run.trials
            if trial.load is not None
        ),
        outside_delay_s=run.outside_delay_s,
    )


def bandwidth_hz(
    frequencies_hz: NDArray[np.float64], gain_db: NDArray[np.float64]
) -> float | None:
    """Return where the gain first falls below -3 dB, or None.

    Found on a cubic spline through the gain in dB against log
    frequency, between the last point above -3 dB and the first below.
    On the 20 test frequencies, straight lines between the points read
    the simulated loops' bandwidths 0.6% (speed) and 1.3% (position)
    low against a fine grid; the spline reads both within 0.02% (audit
    F13). The margins keep straight lines, which read them within
    0.04% and 0.07°.
    """
    below = np.flatnonzero(gain_db < BAND_DB)
    if below.size == 0 or below[0] == 0:
        return None
    i = below[0]
    log_f = np.log(frequencies_hz)
    curve = CubicSpline(log_f, gain_db)
    crossing = brentq(
        lambda x: float(curve(x)) - BAND_DB, log_f[i - 1], log_f[i]
    )
    return math.exp(crossing)


def margins(
    frequencies_hz: NDArray[np.float64], closed: NDArray[np.complex128]
) -> Margins:
    """Return the stability margins of the open loop L = T / (1 - T).

    With unity feedback, T = L / (1 + L), so L follows from T. The
    phase margin is read where the gain of L first falls through 1
    (Åström and Murray, 2008, Sec. 9.3). Points where T == 1 are
    omitted, and phase unwrapping starts at the gain crossover in
    (-360°, 0°] so low-frequency noise near T = 1 or Type-2 start
    phases cannot shift margins by 360° (audit F60).

    The gain margin is read where the phase falls through -180°,
    whether or not the gain crosses 1 (audit F102). Of several such
    crossings, it is read at the one whose gain is nearest 1: the
    smallest change in gain that brings L to -1. Noise in T near 1
    is multiplied by |1 + L| in L, so the crossings it makes at low
    frequency come where |L| is large and are never the nearest.
    """
    valid = np.isfinite(closed) & (closed != 1.0)
    frequencies_hz = frequencies_hz[valid]
    closed = closed[valid]
    if frequencies_hz.size < 2:
        return Margins(None, None, None, None)
    open_loop = closed / (1.0 - closed)
    gain_db = _gain_db(open_loop)
    crossover = phase_margin = phase_crossover = gain_margin = None
    down = np.flatnonzero((gain_db[:-1] >= 0.0) & (gain_db[1:] < 0.0))
    if down.size:
        k = int(down[0])
        i = slice(k, k + 2)
        phase_deg = np.degrees(np.unwrap(np.angle(open_loop[k:])))
        if phase_deg[0] > 0.0:
            phase_deg = phase_deg - 360.0
        crossover = _crossing(frequencies_hz[i], gain_db[i], 0.0)
        phase_margin = 180.0 + _at(crossover, frequencies_hz[i], phase_deg[:2])
    # Audit F102. At a downward phase crossing, the principal angle
    # wraps from -180 to +180 degrees independently of unity gain.
    phase = np.angle(open_loop)
    for m in np.flatnonzero(np.diff(phase) > math.pi):
        j = slice(int(m), int(m) + 2)
        local = np.degrees(np.unwrap(phase[j]))
        at_hz = _crossing(frequencies_hz[j], local, -180.0)
        margin = -_at(at_hz, frequencies_hz[j], gain_db[j])
        if gain_margin is None or abs(margin) < abs(gain_margin):
            phase_crossover, gain_margin = at_hz, margin
    return Margins(crossover, phase_margin, phase_crossover, gain_margin)


def _crossing(
    frequencies_hz: NDArray[np.float64],
    values: NDArray[np.float64],
    level: float,
) -> float:
    """Return where two points' values pass level, in log frequency."""
    log_f = np.log(frequencies_hz)
    share = (level - values[0]) / (values[1] - values[0])
    return float(np.exp(log_f[0] + share * (log_f[1] - log_f[0])))


def _at(
    frequency_hz: float,
    frequencies_hz: NDArray[np.float64],
    values: NDArray[np.float64],
) -> float:
    """Return the value at a frequency between two points, in log f."""
    log_f = np.log(frequencies_hz)
    share = (math.log(frequency_hz) - log_f[0]) / (log_f[1] - log_f[0])
    return float(values[0] + share * (values[1] - values[0]))


def step_response(trial: LoopTrial, field: str) -> StepResponse:
    """Measure one trial's step.

    Rise time, overshoot and settling time are as Åström and Murray
    (2008, Sec. 5.3) define them, and the Dynamic Stability Score as
    Torres et al. (2026, Eq. 6) do. The start is the mean of the last
    half of the rest, and the final value the mean of the last 20% of
    the hold. A response that covers less than a tenth of the step,
    such as from a drive that is not following, has no times. A peak
    less than ROUNDING_SHARE past the final value is the rounding of
    the final value's mean, not overshoot.
    """
    start = float(trial.rest.command[0])
    size = float(trial.step.command[0]) - start
    step_s = float(trial.step.t_s[0])
    _, rest = trial.rest.reading(field)
    initial = float(rest[rest.size // 2 :].mean())
    t_s, value = trial.step.reading(field)
    t_s = t_s - step_s
    hold_s = float(t_s[-1])
    final_part = value[t_s > (1.0 - FINAL_SHARE) * hold_s]
    final = float(final_part.mean())
    if abs(final - initial) < 0.1 * abs(size):
        share = np.full(value.size, math.nan)
    else:
        share = (value - initial) / (final - initial)  # 0 to 1
    outside = np.flatnonzero(~(np.abs(share - 1.0) <= SETTLED_SHARE))
    settled = outside[-1] + 1 if outside.size else 0
    peak = float(share.max())
    excess = peak - 1.0 if peak - 1.0 > ROUNDING_SHARE else 0.0
    return StepResponse(
        t_s=t_s,
        value=value - start,
        size=size,
        rise_s=_first_time(t_s, share, 0.9) - _first_time(t_s, share, 0.1),
        overshoot_pct=excess * 100.0 if math.isfinite(peak) else math.nan,
        settling_s=float(t_s[settled]) if settled < t_s.size else math.nan,
        steady_error_pct=(start + size - final) / size * 100.0,
        dss_pct=float(np.ptp(final_part)) / abs(size) * 100.0,
    )


def load_response(trial: LoopTrial, field: str) -> LoadStep:
    """Measure how the loop held its step as the load came on.

    The load comes on as the trial's load record starts (Torres et al.,
    2026, Sec. 5.1.6).

    Raises:
        ValueError: If the trial has no load record.
    """
    record = trial.load
    if record is None:
        raise ValueError("This trial has no load step.")
    target = float(record.command[0])
    t_s, values = record.reading(field)
    t_s = t_s - float(record.t_s[0])
    error = np.abs(values - target)
    outside = np.flatnonzero(error > RECOVERED_SHARE * abs(target))
    recovered = outside[-1] + 1 if outside.size else 0
    return LoadStep(
        t_s=t_s,
        value=values - float(trial.rest.command[0]),
        dip=float(error.max()),
        recovery_s=(
            float(t_s[recovered]) if recovered < t_s.size else math.nan
        ),
    )


def _first_time(
    t_s: NDArray[np.float64], share: NDArray[np.float64], level: float
) -> float:
    """Return when share first reaches level, interpolated, or NaN."""
    above = np.flatnonzero(share >= level)
    if above.size == 0:
        return math.nan
    i = above[0]
    if i == 0:
        return float(t_s[0])
    part = (level - share[i - 1]) / (share[i] - share[i - 1])
    return float(t_s[i - 1] + part * (t_s[i] - t_s[i - 1]))


def plot_loop(
    result: LoopResult, path: Path, test: LoopResponseTest[Any]
) -> None:
    """Save the Bode plot, the Nyquist plot and the step responses."""
    f = result.frequencies_hz[result.kept]
    gain = result.gain_db[:, result.kept]
    phase = result.phase_deg[:, result.kept]
    fig = Figure(figsize=(9.6, 7.2), layout="constrained")
    (mag, nyq), (ph, step) = fig.subplots(2, 2)
    for ax, values, label in (
        (mag, gain, "Gain [dB]"),
        (ph, phase, "Phase [°]"),
    ):
        if f.size:
            ax.errorbar(
                f,
                values.mean(axis=0),
                yerr=mean_half_widths(values),
                color="C0",
                marker="o",
                ms=3,
                lw=1.2,
                capsize=2,
            )
            ax.set_xscale("log")
        ax.set_ylabel(label)
        ax.grid(alpha=0.3, which="both")
    mag.axhline(BAND_DB, color="0.5", ls="--", lw=0.8, label="-3 dB")
    bandwidth = mean_ci(list(result.bandwidths_hz))
    if bandwidth is not None:
        mag.axvline(
            bandwidth[0],
            color="C1",
            lw=0.8,
            label=f"Bandwidth {bandwidth[0]:.2f} Hz",
        )
    mag.legend(loc="lower left")
    mag.set_title(f"{test.title}: closed loop T (mean, 95% bars)")
    ph.set_xlabel("Frequency [Hz]")

    closed = result.response[:, result.kept].mean(axis=0)
    if result.outside_delay_s != 0.0:
        closed = closed * np.exp(2j * math.pi * f * result.outside_delay_s)
    valid = np.isfinite(closed) & (closed != 1.0)
    open_loop = closed[valid] / (1.0 - closed[valid])
    circle = np.linspace(0.0, 2.0 * math.pi, 200)
    nyq.plot(np.cos(circle), np.sin(circle), color="0.7", lw=0.8)
    nyq.plot(open_loop.real, open_loop.imag, color="C0", marker="o", ms=3)
    nyq.plot([-1.0], [0.0], "x", color="C3", ms=8, label="-1")
    nyq.set_xlim(-3.0, 1.5)
    nyq.set_ylim(-3.0, 1.5)
    nyq.set_aspect("equal", adjustable="datalim")
    nyq.grid(alpha=0.3)
    nyq.set_xlabel("Re L")
    nyq.set_ylabel("Im L")
    margin = mean_ci([m.phase_margin_deg for m in result.margins])
    delay_note = (
        f" ({result.outside_delay_s * 1000.0:g} ms delay removed)"
        if result.outside_delay_s > 0.0
        else ""
    )
    nyq.set_title(
        f"Open loop L = T / (1 - T){delay_note}"
        + (f": phase margin {margin[0]:.1f}°" if margin else "")
    )
    nyq.legend(loc="lower right")

    for k, trial in enumerate(result.steps):
        step.plot(
            trial.t_s,
            trial.value * test.scale,
            lw=1,
            color="C0",
            alpha=0.7,
            label="Each trial" if k == 0 else None,
        )
    for k, load in enumerate(result.loads):
        step.plot(
            load.t_s,
            load.value * test.scale,
            lw=1,
            color="C1",
            alpha=0.7,
            label="After the load comes on" if k == 0 else None,
        )
    first = result.steps[0]
    step.axhline(
        first.size * test.scale, color="0.5", ls="--", lw=0.8, label="Command"
    )
    step.set_xlim(0.0, min(float(first.t_s[-1]), 1.0))
    step.set_xlabel(
        "Time after the step or the load [s]"
        if result.loads
        else "Time after the step [s]"
    )
    step.set_ylabel(f"{test.quantity} change [{test.unit}]")
    step.set_title("Step, then the load" if result.loads else "Step response")
    step.grid(alpha=0.3)
    step.legend(loc="lower right")
    fig.savefig(path, dpi=150)
