"""Cradle calibration with hanging masses (decision 018).

The operator hangs masses on an arm fixed to the cradle, in steps up
to a top mass and back down, on each side, as EURAMET cg-14 calibrates
a torque transducer: three preloads to the top, then two series, each
rising and falling. The sensitivity is the slope of the cradle's
zeroed readings against the masses' torque, fitted with no constant
term. Zero error, repeatability, reversibility, fit error and
resolution then give the calibration's expanded uncertainty, as DIN
51309 combines them. Every torque sample and drive reading is sent out
as events, so the run folder keeps them (decision 005).

Later runs apply the result (decision 019): ``CradleCalibration`` is
what a saved calibration found, and ``CalibratedTorqueSensor`` divides
the cradle's readings by the sensitivity of their sign.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Self

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import stats

from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import HangMasses, TorqueSensor, TorqueSeries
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

SERIES = 2
"""Series on each side: two, for the repeatability (cg-14, 4.4.2)."""

DIRECTIONS = (1, -1)
"""The positive side, then the negative: the cradle reads both."""

GRAVITY_REL_U = 1e-4 / math.sqrt(3.0)
"""Local gravity's relative standard uncertainty.

A value known to 0.01%, such as from a gravity formula for the rig's
latitude, taken as rectangular.
"""


@dataclass(frozen=True)
class CalibrationSettings:
    """Test settings. The defaults follow decision 018.

    Attributes:
        arm_mm: Lever arm from the motor's axis to the hanger.
        top_mass_kg: The largest mass, hung in equal steps.
        steps: Steps from zero to the top mass; cg-14 asks for 5 or
            more, from 20% to 100%.
        preloads: Times the top mass is hung and taken off first.
        settle_s: Time after each change before reading.
        record_s: Time averaged for each reading.
        gravity_m_s2: Local gravity.
        mass_tolerance_pct: The masses' tolerance, such as OIML class
            M1's 0.005%.
        arm_tolerance_mm: How far the arm's length may be off.
    """

    arm_mm: float = param(
        150.0, label="Arm length", unit="mm", low=50.0, high=500.0
    )
    top_mass_kg: float = param(
        5.0, label="Top mass", unit="kg", low=0.1, high=20.0
    )
    steps: int = param(5, label="Steps", low=2, high=10)
    preloads: int = param(3, label="Preloads", low=0, high=5)
    settle_s: float = param(
        10.0, label="Settling time", unit="s", low=1.0, high=60.0
    )
    record_s: float = param(
        5.0, label="Recording time", unit="s", low=1.0, high=30.0
    )
    gravity_m_s2: float = param(
        9.81,
        label="Local gravity",
        unit="m/s²",
        low=9.7,
        high=9.9,
        decimals=4,
    )
    mass_tolerance_pct: float = param(
        0.005,
        label="Mass tolerance",
        unit="%",
        low=0.0,
        high=1.0,
        decimals=5,
    )
    arm_tolerance_mm: float = param(
        0.1, label="Arm tolerance", unit="mm", low=0.0, high=5.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)

    @property
    def reference_rel_u(self) -> float:
        """The masses' torque's relative standard uncertainty.

        Mass, arm and gravity, each rectangular within its tolerance,
        added in quadrature (GUM, Sec. 5.1.6).
        """
        return math.hypot(
            self.mass_tolerance_pct / 100.0 / math.sqrt(3.0),
            self.arm_tolerance_mm / self.arm_mm / math.sqrt(3.0),
            GRAVITY_REL_U,
        )


DEFAULT_SETTINGS = CalibrationSettings()
"""The protocol of decision 018."""


@dataclass(frozen=True)
class Series:
    """One series' readings: zero, rising, falling, zero again.

    Attributes:
        zero_nm: The reading before the series, with nothing hung.
        rising_nm: The readings at each step, from the lowest.
        falling_nm: The readings on the way down, at each step below
            the top, from the lowest.
        zero_after_nm: The reading at the end, with nothing hung.
    """

    zero_nm: float
    rising_nm: tuple[float, ...]
    falling_nm: tuple[float, ...]
    zero_after_nm: float


@dataclass(frozen=True)
class Side:
    """Both series on one side of the arm.

    Attributes:
        direction: +1 or -1: the sign of the masses' torque.
        reference_nm: The masses' torque at each step.
        series: The series, in the order run.
    """

    direction: int
    reference_nm: tuple[float, ...]
    series: tuple[Series, ...]


@dataclass(frozen=True)
class CalibrationRun:
    """Everything the calibration read, for the analysis.

    Attributes:
        sides: The positive side, then the negative.
        reference_rel_u: The masses' torque's relative uncertainty.
        temps_c: The motor's temperature at each reading.
    """

    sides: tuple[Side, ...]
    reference_rel_u: float
    temps_c: tuple[float, ...]


@dataclass(frozen=True)
class SideResult:
    """One side's calibration, relative values as fractions.

    Attributes:
        direction: +1 or -1.
        sensitivity: Reading per newton-metre of reference torque.
        sensitivity_ci95: Its 95% half-width.
        reference_nm: The steps' reference torques.
        mean_nm: The rising readings' mean at each step, zeroed.
        falling_nm: Series 1's falling readings, zeroed, below the top.
        repeatability: b' at each step: the rising series' difference.
        reversibility: h at each step below the top, rising against
            falling; zero at the top.
        fit_error: f_a at each step: the mean's deviation from the fit.
        zero_error_nm: f_0: the largest change of zero over a series.
        resolution_nm: r: half the span of the zero readings.
        uncertainty: W at each step, with k = 2.
    """

    direction: int
    sensitivity: float
    sensitivity_ci95: float
    reference_nm: tuple[float, ...]
    mean_nm: tuple[float, ...]
    falling_nm: tuple[float, ...]
    repeatability: tuple[float, ...]
    reversibility: tuple[float, ...]
    fit_error: tuple[float, ...]
    zero_error_nm: float
    resolution_nm: float
    uncertainty: tuple[float, ...]


@dataclass(frozen=True)
class CalibrationResult:
    """Both sides, and the motor's temperature range.

    Attributes:
        sides: The positive side's result, then the negative's.
        temp_range_c: Highest less lowest temperature read.
    """

    sides: tuple[SideResult, ...]
    temp_range_c: float

    @property
    def uncertainty(self) -> float:
        """The largest W of either side, as a fraction."""
        return max(max(side.uncertainty) for side in self.sides)

    @property
    def reversibility(self) -> float:
        """The largest relative reversibility of either side."""
        return max(max(side.reversibility) for side in self.sides)


class CalibrationTest(TestProcedure[CalibrationRun, CalibrationResult]):
    """Calibrate the cradle with masses the operator hangs."""

    name = "calibration"
    title = "Cradle calibration"
    method = (
        "Free shaft, drives off: masses hung on an arm on the cradle,"
        " three preloads, then two rising and falling series on each"
        " side; sensitivity, repeatability, reversibility, fit error"
        " and expanded uncertainty (EURAMET cg-14; DIN 51309)"
    )
    live_plot = LivePlot(
        x="reference_nm",
        y="reading_nm",
        x_label="Masses' torque (N·m)",
        y_label="Cradle reading, zeroed (N·m)",
    )
    configuration = Configuration.FREE
    needs_operator = True
    trace = "temp_c"

    def __init__(
        self, settings: CalibrationSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 018's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 018's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def readings(self) -> int:
        """Return how many readings the test takes."""
        per_series = 1 + self.settings.steps + self.settings.steps
        return len(DIRECTIONS) * SERIES * per_series

    def execute(self, rig: Rig, events: EventSink) -> CalibrationRun:
        """Preload, then run both series on each side.

        Raises:
            ValueError: If the rig has no operator; ``check_rig``
                refuses that first.
        """
        operator = rig.operator
        if operator is None:  # check_rig makes this unreachable
            raise ValueError("The calibration needs an operator.")
        s = self.settings
        arm_m = s.arm_mm / 1000.0
        masses = [s.top_mass_kg * j / s.steps for j in range(1, s.steps + 1)]
        temps: list[float] = []
        done = 0
        total = self.readings()

        def hang(mass_kg: float, side_arm_m: float) -> None:
            operator.carry_out(HangMasses(mass_kg, side_arm_m))
            rig.clock.wait(s.settle_s)

        def read(
            direction: int, number: int, mass_kg: float, rising: bool
        ) -> float:
            nonlocal done
            rig.clock.wait(s.record_s)
            block = rig.torque.read_block(s.record_s)
            events.emit(TorqueSamples(block))
            state = rig.drive.read_state()
            events.emit(DriveStates((state,)))
            temps.append(state.temp_c)
            reading = float(np.mean(block.torque_nm))
            reference = direction * mass_kg * s.gravity_m_s2 * arm_m
            events.emit(
                TrialRow(
                    {
                        "direction": direction,
                        "series": number,
                        "rising": int(rising),
                        "mass_kg": mass_kg,
                        "reference_nm": reference,
                        "reading_nm": reading,
                        "temp_c": state.temp_c,
                    }
                )
            )
            done += 1
            events.emit(Progress(done, total, "Reading"))
            return reading

        sides = []
        for direction in DIRECTIONS:
            side_arm_m = direction * arm_m
            for _ in range(s.preloads):
                hang(s.top_mass_kg, side_arm_m)
                hang(0.0, side_arm_m)
            series = []
            for number in range(1, SERIES + 1):
                rig.clock.wait(s.settle_s)
                zero = read(direction, number, 0.0, True)
                rising = []
                for mass in masses:
                    hang(mass, side_arm_m)
                    rising.append(read(direction, number, mass, True))
                falling = []
                for mass in reversed(masses[:-1]):
                    hang(mass, side_arm_m)
                    falling.append(read(direction, number, mass, False))
                hang(0.0, side_arm_m)
                zero_after = read(direction, number, 0.0, False)
                series.append(
                    Series(
                        zero,
                        tuple(rising),
                        tuple(reversed(falling)),
                        zero_after,
                    )
                )
            sides.append(
                Side(
                    direction,
                    tuple(
                        direction * m * s.gravity_m_s2 * arm_m for m in masses
                    ),
                    tuple(series),
                )
            )
        return CalibrationRun(tuple(sides), s.reference_rel_u, tuple(temps))

    def analyze(self, data: CalibrationRun) -> CalibrationResult:
        """Find each side's sensitivity and uncertainty."""
        return analyze_calibration(data)

    def summary(self, result: CalibrationResult) -> dict[str, float]:
        """Return each side's sensitivity, and the worst of the rest."""
        pos, neg = result.sides
        return {
            "sensitivity_pos": pos.sensitivity,
            "sensitivity_ci95_pos": pos.sensitivity_ci95,
            "sensitivity_neg": neg.sensitivity,
            "sensitivity_ci95_neg": neg.sensitivity_ci95,
            "uncertainty_pct": 100.0 * result.uncertainty,
            "reversibility_pct": 100.0 * result.reversibility,
            "repeatability_pct": 100.0
            * max(max(side.repeatability) for side in result.sides),
            "fit_error_pct": 100.0
            * max(max(side.fit_error) for side in result.sides),
            "zero_error_nm": max(side.zero_error_nm for side in result.sides),
            "resolution_nm": max(side.resolution_nm for side in result.sides),
            "temp_range_c": result.temp_range_c,
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the cradle's sensitivities and uncertainty."""
        return [
            DatasheetRow(
                "cradle_sensitivity_pos",
                "Cradle sensitivity, positive torque",
                summary["sensitivity_pos"],
                "",
                summary["sensitivity_ci95_pos"],
            ),
            DatasheetRow(
                "cradle_sensitivity_neg",
                "Cradle sensitivity, negative torque",
                summary["sensitivity_neg"],
                "",
                summary["sensitivity_ci95_neg"],
            ),
            DatasheetRow(
                "cradle_uncertainty_pct",
                "Cradle calibration uncertainty (k = 2)",
                summary["uncertainty_pct"],
                "%",
                None,
            ),
            DatasheetRow(
                "cradle_reversibility_pct",
                "Cradle reversibility",
                summary["reversibility_pct"],
                "%",
                None,
            ),
        ]

    def headline(self, result: CalibrationResult) -> str:
        """Return both sensitivities and the expanded uncertainty."""
        pos, neg = result.sides
        return (
            f"Sensitivity {pos.sensitivity:.4f} (positive),"
            f" {neg.sensitivity:.4f} (negative);"
            f" W = {100.0 * result.uncertainty:.2f}% (k = 2);"
            f" reversibility {100.0 * result.reversibility:.2f}%"
        )

    def plot(self, result: CalibrationResult, path: Path) -> None:
        """Save the deviations from the fit, and W at each step."""
        plot_calibration(result, path)


def analyze_side(side: Side, reference_rel_u: float) -> SideResult:
    """Calibrate one side, as DIN 51309 and EURAMET cg-14 do.

    Each reading is zeroed by its series' zero. The sensitivity S is
    the least-squares slope of the rising readings against the
    reference, with no constant term (cg-14, 4.4.6.7). Relative to each
    step's mean reading X: repeatability b' = |X1 - X2|, reversibility
    h = the series' mean |falling - rising|, fit error f_a = X - S M;
    the zero error f_0 is relative to the top step, and the resolution
    r to each step. W = 2 sqrt(b'^2 + 2 r^2 + f_0^2 + f_a^2 + (h /
    (2 sqrt 3))^2 + w_ref^2), DIN 51309's combination (Weidinger et al.
    2023, Eq. 26) with the reversibility added as a rectangular
    half-width, since the motor tests step torque both ways.
    """
    reference = np.array(side.reference_nm)
    rising = np.array([np.array(s.rising_nm) - s.zero_nm for s in side.series])
    falling = np.array(
        [np.array(s.falling_nm) - s.zero_nm for s in side.series]
    )
    m = np.tile(reference, len(side.series))
    x = rising.ravel()
    sensitivity = float(np.sum(x * m) / np.sum(m * m))
    residual = x - sensitivity * m
    dof = x.size - 1
    se = math.sqrt(float(np.sum(residual**2)) / dof / float(np.sum(m * m)))
    ci95 = float(stats.t.ppf(0.975, dof)) * se
    mean = rising.mean(axis=0)
    size = np.abs(mean)
    repeatability = np.abs(rising[0] - rising[1]) / size
    below_top = np.abs(falling - rising[:, :-1]).mean(axis=0) / size[:-1]
    reversibility = np.append(below_top, 0.0)
    fit_error = np.abs(mean - sensitivity * reference) / size
    zeros = [z for s in side.series for z in (s.zero_nm, s.zero_after_nm)]
    zero_error_nm = max(abs(s.zero_after_nm - s.zero_nm) for s in side.series)
    resolution_nm = (max(zeros) - min(zeros)) / 2.0
    uncertainty = 2.0 * np.sqrt(
        repeatability**2
        + 2.0 * (resolution_nm / size) ** 2
        + (zero_error_nm / size[-1]) ** 2
        + fit_error**2
        + (reversibility / (2.0 * math.sqrt(3.0))) ** 2
        + reference_rel_u**2
    )
    return SideResult(
        direction=side.direction,
        sensitivity=sensitivity,
        sensitivity_ci95=ci95,
        reference_nm=side.reference_nm,
        mean_nm=tuple(float(v) for v in mean),
        falling_nm=tuple(float(v) for v in falling[0]),
        repeatability=tuple(float(v) for v in repeatability),
        reversibility=tuple(float(v) for v in reversibility),
        fit_error=tuple(float(v) for v in fit_error),
        zero_error_nm=zero_error_nm,
        resolution_nm=resolution_nm,
        uncertainty=tuple(float(v) for v in uncertainty),
    )


def analyze_calibration(run: CalibrationRun) -> CalibrationResult:
    """Calibrate both sides, and note the temperature range."""
    sides = tuple(analyze_side(s, run.reference_rel_u) for s in run.sides)
    temps = run.temps_c
    return CalibrationResult(sides, max(temps) - min(temps))


def plot_calibration(result: CalibrationResult, path: Path) -> None:
    """Save the deviations from the fit, and W at each step."""
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    for side, colour in zip(result.sides, ("C0", "C1"), strict=True):
        reference = np.array(side.reference_nm)
        fitted = side.sensitivity * reference
        label = "positive" if side.direction > 0 else "negative"
        top.plot(
            reference,
            100.0 * (np.array(side.mean_nm) - fitted) / np.abs(fitted),
            "o-",
            color=colour,
            label=f"Rising, {label}",
        )
        top.plot(
            reference[:-1],
            100.0
            * (np.array(side.falling_nm) - fitted[:-1])
            / np.abs(fitted[:-1]),
            "s--",
            color=colour,
            mfc="none",
            label=f"Falling, {label}",
        )
        bottom.plot(
            reference,
            100.0 * np.array(side.uncertainty),
            "o-",
            color=colour,
            label=label.capitalize(),
        )
    top.axhline(0.0, color="0.5", lw=0.8)
    top.set_xlabel("Masses' torque [N·m]")
    top.set_ylabel("Deviation from the fit [%]")
    pos, neg = result.sides
    top.set_title(
        f"Sensitivity {pos.sensitivity:.4f} (positive),"
        f" {neg.sensitivity:.4f} (negative)"
    )
    top.legend(fontsize="small")
    top.grid(alpha=0.3)
    bottom.set_xlabel("Masses' torque [N·m]")
    bottom.set_ylabel("Expanded uncertainty W, k = 2 [%]")
    bottom.set_title(f"Largest W {100.0 * result.uncertainty:.2f}%")
    bottom.legend()
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)


@dataclass(frozen=True)
class CradleCalibration:
    """What a saved calibration found, as later runs apply it.

    Attributes:
        run: The calibration's run folder name.
        sensitivity_pos: Reading per newton-metre, positive torque.
        sensitivity_neg: Reading per newton-metre, negative torque.
        uncertainty_pct: Its expanded uncertainty W (k = 2), the
            largest of either side, relative to the reading.
        low_nm: The smallest torque it was calibrated at.
        high_nm: The largest.
    """

    run: str
    sensitivity_pos: float
    sensitivity_neg: float
    uncertainty_pct: float
    low_nm: float
    high_nm: float

    def __post_init__(self) -> None:
        """Check that the sensitivities can divide a reading.

        Raises:
            ValueError: If either isn't positive and finite.
        """
        for sensitivity in (self.sensitivity_pos, self.sensitivity_neg):
            if not (math.isfinite(sensitivity) and sensitivity > 0.0):
                raise ValueError(
                    f"A cradle sensitivity must be positive, not"
                    f" {sensitivity}."
                )

    @classmethod
    def from_run(
        cls,
        run: str,
        settings: Mapping[str, Any],
        summary: Mapping[str, float],
    ) -> Self:
        """Read it from a calibration's saved settings and summary.

        Args:
            run: The run folder's name.
            settings: The ``settings`` of its ``run.json``.
            summary: Its ``summary.json``.
        """
        top_nm = (
            settings["top_mass_kg"]
            * settings["gravity_m_s2"]
            * settings["arm_mm"]
            / 1000.0
        )
        return cls(
            run=run,
            sensitivity_pos=summary["sensitivity_pos"],
            sensitivity_neg=summary["sensitivity_neg"],
            uncertainty_pct=summary["uncertainty_pct"],
            low_nm=top_nm / settings["steps"],
            high_nm=top_nm,
        )

    def correct(self, torque_nm: NDArray[np.float64]) -> NDArray[np.float64]:
        """Return tared readings divided by their sign's sensitivity."""
        return np.where(
            torque_nm >= 0.0,
            torque_nm / self.sensitivity_pos,
            torque_nm / self.sensitivity_neg,
        )


class CalibratedTorqueSensor(TorqueSensor):
    """A cradle whose readings come corrected by its calibration.

    A decorator, as ``SafeDrive`` is for drives: the test reads it as
    any torque sensor (decision 019).
    """

    def __init__(
        self, sensor: TorqueSensor, calibration: CradleCalibration
    ) -> None:
        """Wrap a cradle.

        Args:
            sensor: The cradle, read raw.
            calibration: Its calibration.
        """
        self.sensor = sensor
        self.calibration = calibration

    def tare(self) -> None:
        """Zero the cradle, which the correction then starts from."""
        self.sensor.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the cradle's samples, corrected."""
        block = self.sensor.read_block(duration_s)
        corrected = self.calibration.correct(block.torque_nm)
        return TorqueSeries(block.t_s, corrected)
