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

Later runs apply the result (decision 019), through ``cradle.py``:
``CradleCalibration`` is what a saved calibration found, and
``CalibratedTorqueSensor`` divides the cradle's readings by the
sensitivity of their sign.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray

from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import HangMasses
from motorbench.intervals import t95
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

SERIES = 2
"""Series on each side: two, for the repeatability (cg-14, 4.4.2)."""

DIRECTIONS = (1, -1)
"""The positive side, then the negative: the cradle reads both."""

GRAVITY_REL_U = 1e-4 / math.sqrt(3.0)
"""Local gravity's relative standard uncertainty.

A value known to 0.01%, such as from a gravity formula for the rig's
latitude, taken as rectangular.
"""

RESOLUTION_WINDOWS = 5
"""Sub-windows per unloaded zero block for measuring indication
fluctuation without load cycles between readings (five 1 s means over
the default 5 s block; Weidinger and Foyer, 2019; audit F65)."""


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
        zero_fluctuation_nm: Largest unloaded indication fluctuation
            (half-span of sub-window means inside an unloaded zero
            block, with no load cycle between them; audit F65).
    """

    zero_nm: float
    rising_nm: tuple[float, ...]
    falling_nm: tuple[float, ...]
    zero_after_nm: float
    zero_fluctuation_nm: float = 0.0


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
        quantization_nm: The cradle indicator's digital quantization
            step from the rig file, 0.0 when unquantized (audit F65).
    """

    sides: tuple[Side, ...]
    reference_rel_u: float
    temps_c: tuple[float, ...]
    quantization_nm: float = 0.0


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
        resolution_nm: r: unloaded sub-window indication fluctuation,
            floored by the indicator's quantization step.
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


class CalibrationTest(
    TestWithSettings[CalibrationRun, CalibrationResult, CalibrationSettings]
):
    """Calibrate the cradle with masses the operator hangs."""

    name = "calibration"
    needs_torque = True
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
    turns_shaft = False  # the drives stay off; the masses go on by hand
    trace = "temp_c"

    @classmethod
    def defaults(cls) -> CalibrationSettings:
        """Return the settings of decision 018's protocol."""
        return DEFAULT_SETTINGS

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
        ) -> tuple[float, float]:
            nonlocal done
            rig.clock.wait(s.record_s)
            block = rig.torque.read_block(s.record_s)
            events.emit(TorqueSamples(block))
            state = rig.drive.read_state()
            events.emit(DriveStates((state,)))
            temps.append(state.temp_c)
            reading = float(np.mean(block.torque_nm))
            fluctuation = unloaded_fluctuation_nm(block.torque_nm)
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
            return reading, fluctuation

        sides = []
        for direction in DIRECTIONS:
            side_arm_m = direction * arm_m
            for _ in range(s.preloads):
                hang(s.top_mass_kg, side_arm_m)
                hang(0.0, side_arm_m)
            series = []
            for number in range(1, SERIES + 1):
                rig.clock.wait(s.settle_s)
                zero, zero_fluct = read(direction, number, 0.0, True)
                rising = []
                for mass in masses:
                    hang(mass, side_arm_m)
                    rising.append(read(direction, number, mass, True)[0])
                falling = []
                for mass in reversed(masses[:-1]):
                    hang(mass, side_arm_m)
                    falling.append(read(direction, number, mass, False)[0])
                hang(0.0, side_arm_m)
                zero_after, after_fluct = read(direction, number, 0.0, False)
                series.append(
                    Series(
                        zero,
                        tuple(rising),
                        tuple(reversed(falling)),
                        zero_after,
                        max(zero_fluct, after_fluct),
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
        return CalibrationRun(
            tuple(sides),
            s.reference_rel_u,
            tuple(temps),
            rig.cradle_resolution_nm,
        )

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


def unloaded_fluctuation_nm(torque_nm: NDArray[np.float64]) -> float:
    """Return half the span of sub-window means inside one zero block.

    Splitting an unloaded block into ``RESOLUTION_WINDOWS`` equal
    sub-windows measures indication fluctuation with no load cycle
    between readings, so zero drift f_0 is not counted again as
    resolution (Weidinger and Foyer, 2019; audit F65).
    """
    if torque_nm.size < RESOLUTION_WINDOWS:
        return 0.0
    means = [
        float(np.mean(part))
        for part in np.array_split(torque_nm, RESOLUTION_WINDOWS)
    ]
    return (max(means) - min(means)) / 2.0


def analyze_side(
    side: Side, reference_rel_u: float, quantization_nm: float = 0.0
) -> SideResult:
    """Calibrate one side, as EURAMET cg-14 and DIN 51309 do.

    Each reading is zeroed by its series' zero. The sensitivity S is
    the least-squares slope of the rising readings against the
    reference, with no constant term (cg-14, 4.4.6.7). Relative to each
    step's mean reading X: repeatability b' = |X1 - X2|, reversibility
    h = the series' mean |falling - rising|, fit error f_a = |X - S M|;
    the zero error f_0 is relative to the top step, and the resolution
    r (unloaded sub-window fluctuation floored by ``quantization_nm``)
    to each step. Standard uncertainties follow EURAMET cg-14 v2.0
    Sec. 5.4 Table 2 and GUM Sec. 4.3.7: w_b' = b'/sqrt(2),
    w_r = r/(2 sqrt 3) entered twice for loaded minus zero,
    w_0 = f_0/sqrt(3) (DIN 51309 / Weidinger et al. 2023, Eq. 26),
    w_fa = f_a/sqrt(6), w_h = h/(2 sqrt 3), and w_ref; expanded with
    k = 2 (decision 018, note of 2026-12-12; audit F65).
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
    ci95 = t95(dof) * se
    mean = rising.mean(axis=0)
    size = np.abs(mean)
    repeatability = np.abs(rising[0] - rising[1]) / size
    below_top = np.abs(falling - rising[:, :-1]).mean(axis=0) / size[:-1]
    reversibility = np.append(below_top, 0.0)
    fit_error = np.abs(mean - sensitivity * reference) / size
    zero_error_nm = max(abs(s.zero_after_nm - s.zero_nm) for s in side.series)
    resolution_nm = max(
        quantization_nm,
        *(s.zero_fluctuation_nm for s in side.series),
    )
    w_repeatability = repeatability / math.sqrt(2.0)
    w_resolution = resolution_nm / size / (2.0 * math.sqrt(3.0))
    w_zero = zero_error_nm / size[-1] / math.sqrt(3.0)
    w_fit = fit_error / math.sqrt(6.0)
    w_reversibility = reversibility / (2.0 * math.sqrt(3.0))
    uncertainty = 2.0 * np.sqrt(
        w_repeatability**2
        + 2.0 * w_resolution**2
        + w_zero**2
        + w_fit**2
        + w_reversibility**2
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
    sides = tuple(
        analyze_side(s, run.reference_rel_u, run.quantization_nm)
        for s in run.sides
    )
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
    top.legend()
    top.grid(alpha=0.3)
    bottom.set_xlabel("Masses' torque [N·m]")
    bottom.set_ylabel("Expanded uncertainty W, k = 2 [%]")
    bottom.set_title(f"Largest W {100.0 * result.uncertainty:.2f}%")
    bottom.legend()
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
