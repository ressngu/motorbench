"""Phase resistance and inductance test (decision 017).

The drive measures the motor's phases itself, as ODrive's motor
calibration does: a DC current for the resistance, then a square wave
for the inductance. The winding warms a little each time, so its
temperature is read straight after, and the resistance is corrected to
25 °C with copper's temperature coefficient, as the thermal test
(decision 011) does. Lee et al. (2019) list the terminal resistance and
inductance in Table I; every reading of the drive is sent out, so the
run folder keeps them (decision 005).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Self

import numpy as np
from matplotlib.figure import Figure

from motorbench.events import DriveStates, EventSink, Progress, TrialRow
from motorbench.loop_response import mean_ci
from motorbench.params import (
    ParamField,
    check_params,
    param,
    param_fields,
    with_params,
)
from motorbench.procedure import (
    Configuration,
    DatasheetRow,
    LivePlot,
    Rig,
    TestProcedure,
)
from motorbench.rounding import with_interval
from motorbench.safety import SafetyLimits
from motorbench.thermal import COPPER_COEFF_PER_K
from motorbench.torque_constant import LOCKED_SPEED_RAD_S

REFERENCE_C = 25.0
"""Temperature the resistance is given at."""


@dataclass(frozen=True)
class PhaseSettings:
    """Test settings. The defaults follow decision 017.

    Attributes:
        current_a: The drive's calibration current: about half the
            motor's continuous current, as ODrive advises.
        trials: Number of measurements.
    """

    current_a: float = param(
        2.5, label="Calibration current", unit="A", low=0.5, high=5.0
    )
    trials: int = param(5, label="Trials", low=2, high=20)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)


DEFAULT_SETTINGS = PhaseSettings()
"""The protocol of decision 017."""


@dataclass(frozen=True)
class PhaseTrial:
    """One measurement, as the drive gave it.

    Attributes:
        resistance_ohm: Phase-to-neutral resistance, at temp_c.
        inductance_h: Phase-to-neutral inductance.
        temp_c: The winding's temperature straight after.
    """

    resistance_ohm: float
    inductance_h: float
    temp_c: float

    @property
    def resistance_25c_ohm(self) -> float:
        """The resistance at REFERENCE_C, by copper's coefficient."""
        return self.resistance_ohm / (
            1.0 + COPPER_COEFF_PER_K * (self.temp_c - REFERENCE_C)
        )


@dataclass(frozen=True)
class PhaseResult:
    """The resistance at 25 °C and the inductance, with intervals.

    Attributes:
        trials: Every measurement.
        resistance_ohm: Mean phase resistance at 25 °C.
        resistance_ci95_ohm: Its 95% half-width.
        inductance_h: Mean phase inductance.
        inductance_ci95_h: Its 95% half-width.
    """

    trials: tuple[PhaseTrial, ...]
    resistance_ohm: float
    resistance_ci95_ohm: float
    inductance_h: float
    inductance_ci95_h: float


class PhaseTest(TestProcedure[tuple[PhaseTrial, ...], PhaseResult]):
    """Measure the phases with the drive's own calibration."""

    name = "phase"
    title = "Phase resistance and inductance"
    method = (
        "Locked shaft: the drive's own motor calibration, a DC current"
        " for the resistance and a square wave for the inductance"
        " (ODrive); resistance corrected to 25 °C (Lee et al. 2019,"
        " Table I)"
    )
    live_plot = LivePlot(
        x="trial",
        y="resistance_25c_ohm",
        x_label="Trial",
        y_label="Resistance at 25 °C (Ω)",
    )
    configuration = Configuration.LOCKED
    trace = "temp_c"

    def __init__(self, settings: PhaseSettings = DEFAULT_SETTINGS) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 017's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 017's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Tighten the speed limit: the rotor must stay locked."""
        return replace(limits, max_speed_rad_s=LOCKED_SPEED_RAD_S)

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def execute(self, rig: Rig, events: EventSink) -> tuple[PhaseTrial, ...]:
        """Let the drive measure its phases, once for each trial.

        The drive stays disabled between measurements; each one is
        followed by a reading, for the winding's temperature.
        """
        s = self.settings
        trials = []
        for number in range(1, s.trials + 1):
            measured = rig.drive.measure_phase(s.current_a)
            state = rig.drive.read_state()
            events.emit(DriveStates((state,)))
            trial = PhaseTrial(
                measured.resistance_ohm, measured.inductance_h, state.temp_c
            )
            trials.append(trial)
            events.emit(
                TrialRow(
                    {
                        "trial": number,
                        "resistance_ohm": trial.resistance_ohm,
                        "inductance_h": trial.inductance_h,
                        "temp_c": trial.temp_c,
                        "resistance_25c_ohm": trial.resistance_25c_ohm,
                    }
                )
            )
            events.emit(Progress(number, s.trials, f"Trial {number}"))
        return tuple(trials)

    def analyze(self, data: tuple[PhaseTrial, ...]) -> PhaseResult:
        """Average the trials, with 95% intervals."""
        return analyze_phase(data)

    def summary(self, result: PhaseResult) -> dict[str, float]:
        """Return the resistance at 25 °C and the inductance in mH."""
        temps = [t.temp_c for t in result.trials]
        return {
            "phase_resistance_ohm": result.resistance_ohm,
            "phase_resistance_ci95_ohm": result.resistance_ci95_ohm,
            "phase_inductance_mh": result.inductance_h * 1e3,
            "phase_inductance_ci95_mh": result.inductance_ci95_h * 1e3,
            "lowest_temp_c": min(temps),
            "highest_temp_c": max(temps),
            "calibration_current_a": self.settings.current_a,
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the resistance at 25 °C and the inductance.

        Their keys are the published values', so the datasheet sets
        them side by side.
        """
        return [
            DatasheetRow(
                "phase_resistance_ohm",
                "Phase resistance (phase to neutral, 25 °C)",
                summary["phase_resistance_ohm"],
                "Ω",
                summary["phase_resistance_ci95_ohm"],
            ),
            DatasheetRow(
                "phase_inductance_mh",
                "Phase inductance (phase to neutral)",
                summary["phase_inductance_mh"],
                "mH",
                summary["phase_inductance_ci95_mh"],
            ),
        ]

    def headline(self, result: PhaseResult) -> str:
        """Return both values with their intervals."""
        return (
            f"R = {resistance_text(result)} Ω at 25 °C;"
            f" L = {inductance_text(result)} mH (95%)"
        )

    def plot(self, result: PhaseResult, path: Path) -> None:
        """Save the resistance against temperature, and L."""
        plot_phase(result, path)


def analyze_phase(trials: tuple[PhaseTrial, ...]) -> PhaseResult:
    """Average the trials' resistance at 25 °C and inductance.

    Raises:
        ValueError: If a measurement isn't a positive number.
    """
    values = [(t.resistance_25c_ohm, t.inductance_h) for t in trials]
    if not all(r > 0.0 and h > 0.0 for r, h in values):
        raise ValueError(
            "The drive returned a measurement that isn't positive."
        )
    resistance = mean_ci([r for r, _ in values])
    inductance = mean_ci([h for _, h in values])
    if resistance is None or inductance is None:  # positive, so finite
        raise ValueError(
            "The drive returned a measurement that isn't a number."
        )
    return PhaseResult(
        trials=trials,
        resistance_ohm=resistance[0],
        resistance_ci95_ohm=resistance[1],
        inductance_h=inductance[0],
        inductance_ci95_h=inductance[1],
    )


def resistance_text(result: PhaseResult) -> str:
    """Write R at 25 °C with its interval, in ohms."""
    return with_interval(result.resistance_ohm, result.resistance_ci95_ohm)


def inductance_text(result: PhaseResult) -> str:
    """Write L with its interval, in millihenries."""
    return with_interval(
        1e3 * result.inductance_h, 1e3 * result.inductance_ci95_h
    )


def plot_phase(result: PhaseResult, path: Path) -> None:
    """Save the resistance against temperature, and the inductance."""
    temps = np.array([t.temp_c for t in result.trials])
    measured = np.array([t.resistance_ohm for t in result.trials])
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    top.plot(temps, measured, "o", color="C0", label="Measured")
    span = np.linspace(REFERENCE_C, max(temps.max(), REFERENCE_C + 1.0), 50)
    top.plot(
        span,
        result.resistance_ohm
        * (1.0 + COPPER_COEFF_PER_K * (span - REFERENCE_C)),
        color="C1",
        lw=1.2,
        label="Copper's coefficient, from the 25 °C mean",
    )
    top.set_xlabel("Winding temperature [°C]")
    top.set_ylabel("Phase resistance [Ω]")
    top.set_title(f"R = {resistance_text(result)} Ω at 25 °C (95%)")
    top.legend()
    top.grid(alpha=0.3)
    numbers = np.arange(1, len(result.trials) + 1)
    bottom.plot(
        numbers,
        [t.inductance_h * 1e3 for t in result.trials],
        "o",
        color="C0",
    )
    bottom.axhline(result.inductance_h * 1e3, color="C1", lw=1.2)
    bottom.set_xlabel("Trial")
    bottom.set_ylabel("Phase inductance [mH]")
    bottom.set_xticks(numbers)
    bottom.set_title(f"L = {inductance_text(result)} mH (95%)")
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
