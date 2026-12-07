"""Inertia and friction test, following Lee et al. (2019), Sec. II-B-2.

With the shaft free, the drive's speed loop holds a set of speeds both
ways. At a steady speed the motor's torque, Kt times its current, is
all friction, so a line through those torques gives the Coulomb and
viscous friction, as Lee et al. fit the no-load current against speed
(Sec. III-B-2). Then the speed loop drives a sine at each of a set of
frequencies. There the torque also accelerates the rotor, and the
part of torque over speed that leads by 90° is the inertia's: ωJ
(decision 013). Every reading is sent out as events, so the run
folder keeps them (decision 005).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Self

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import stats

from motorbench.driven import RAMP_RAD_S2, rpm
from motorbench.events import EventSink, Progress, TrialRow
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
from motorbench.sweep import (
    MIN_FIT_R2,
    PERIOD_S,
    PERIODS,
    SETTLE_PERIODS,
    Record,
    drive,
    fitted_periods,
    log_frequencies,
    ramp,
    sine,
    sine_fit,
)

SPEEDS_RPM = (25, 50, 75, 100, 125, 150, 175, 200)
"""Steady speeds, each held both ways: the back-EMF test's speeds."""

SETTLE_S = 2.0
"""Time at each speed before recording, as in the back-EMF test."""

RECORD_S = 3.0
"""Time averaged at each speed, as in the back-EMF test."""

STEADY_PERIOD_S = 0.01
"""Time between commands and readings at the steady speeds."""

SINE_CENTRE_RPM = 100.0
"""Centre of the speed sines: above zero, so friction stays constant."""

SINE_AMPLITUDE_RPM = 50.0
"""Amplitude of the speed sines, as in the speed-loop test."""

LOW_HZ, HIGH_HZ, POINTS = 1.0, 20.0, 10
"""The sine frequencies, spaced evenly on a log scale."""


@dataclass(frozen=True)
class InertiaFrictionSettings:
    """Test settings. The defaults follow decision 013.

    Attributes:
        kt_nm_a: The torque constant that turns current into torque:
            the published value, or the torque-constant test's.
        trials: How many times each speed is held, and how many times
            the sines are swept.
        seed: Seed for the random order of the speeds.
    """

    # ODrive's published BotWheel value (decision 009).
    kt_nm_a: float = param(
        0.951,
        label="Torque constant",
        unit="N·m/A",
        low=0.01,
        high=10.0,
        decimals=4,
    )
    trials: int = param(3, label="Trials", low=2, high=10)
    seed: int = param(0, label="Trial order seed", low=0, high=999_999)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)


DEFAULT_SETTINGS = InertiaFrictionSettings()
"""The protocol of decision 013."""


@dataclass(frozen=True)
class InertiaFrictionRun:
    """Everything the test recorded.

    Attributes:
        steady: Each held speed's record, in the order run.
        sweeps: Each sweep's records, one for each frequency.
        frequencies_hz: The sine frequencies.
        kt_nm_a: The torque constant used.
    """

    steady: tuple[Record, ...]
    sweeps: tuple[tuple[Record, ...], ...]
    frequencies_hz: tuple[float, ...]
    kt_nm_a: float


@dataclass(frozen=True, eq=False)
class InertiaFrictionResult:
    """The friction line and the inertia, with the data behind them.

    Attributes:
        speed_rad_s: Mean speed at each steady point.
        torque_nm: Mean torque at each steady point, Kt times current.
        coulomb_nm: Coulomb friction: the line's step at zero speed.
        coulomb_ci95_nm: Half-width of its 95% interval.
        viscous_nm_s_rad: Viscous friction: the line's slope.
        viscous_ci95_nm_s_rad: Half-width of its 95% interval.
        friction_r2: Share of the torques' variance the line explains.
        frequencies_hz: The sine frequencies.
        inertia_each_kg_m2: The inertia at each frequency, one row per
            sweep; NaN where a fit fell short of MIN_FIT_R2.
        inertias_kg_m2: Each sweep's inertia.
        inertia_kg_m2: Their mean.
        inertia_ci95_kg_m2: Half-width of its 95% interval.
    """

    speed_rad_s: NDArray[np.float64]
    torque_nm: NDArray[np.float64]
    coulomb_nm: float
    coulomb_ci95_nm: float
    viscous_nm_s_rad: float
    viscous_ci95_nm_s_rad: float
    friction_r2: float
    frequencies_hz: NDArray[np.float64]
    inertia_each_kg_m2: NDArray[np.float64]
    inertias_kg_m2: tuple[float, ...]
    inertia_kg_m2: float
    inertia_ci95_kg_m2: float


class InertiaFrictionTest(
    TestProcedure[InertiaFrictionRun, InertiaFrictionResult]
):
    """Measure friction against speed, then the rotor's inertia."""

    name = "inertia_friction"
    title = "Inertia and friction"
    method = (
        "Free shaft, steady speeds both ways for friction, then speed"
        " sines for the inertia (Lee et al. 2019, Sec. II-B-2)"
    )
    live_plot = LivePlot(
        x="speed_rad_s",
        y="torque_nm",
        x_label="Speed (rpm)",
        y_label="Friction torque (N·m)",
        x_scale=1.0 / rpm(1.0),
    )
    configuration = Configuration.FREE
    trace = "speed_rad_s"

    def __init__(
        self, settings: InertiaFrictionSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 013's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 013's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def plan(self) -> list[float]:
        """Return every steady speed, in a seeded random order."""
        speeds = [rpm(v) for v in SPEEDS_RPM]
        rng = np.random.default_rng(self.settings.seed)
        order = rng.permutation(
            np.repeat([*speeds, *(-v for v in speeds)], self.settings.trials)
        )
        return [float(v) for v in order]

    def execute(self, rig: Rig, events: EventSink) -> InertiaFrictionRun:
        """Hold each speed, sweep the sines, then ramp to a stop.

        Speed commands ramp at the driven tests' rate, so no change
        steps the current.
        """
        s = self.settings
        plan = self.plan()
        frequencies = log_frequencies(LOW_HZ, HIGH_HZ, POINTS)
        total = len(plan) + s.trials * len(frequencies)
        rig.drive.enable()
        send = rig.drive.set_velocity
        command = 0.0
        steady = []
        for done, speed in enumerate(plan, start=1):
            record = self._ramp_and_hold(rig, events, command, speed)
            command = speed
            steady.append(record)
            speed_rad_s, torque_nm = steady_point(record, s.kt_nm_a)
            events.emit(
                TrialRow(
                    {
                        "command_rad_s": speed,
                        "speed_rad_s": speed_rad_s,
                        "torque_nm": torque_nm,
                    }
                )
            )
            message = f"{speed / rpm(1.0):+.0f} rpm"
            events.emit(Progress(done, total, message, "points"))
        centre = rpm(SINE_CENTRE_RPM)
        self._ramp_and_hold(rig, events, command, centre)
        sweeps = []
        done = len(plan)
        for number in range(1, s.trials + 1):
            records = []
            for frequency_hz in frequencies:
                records.append(
                    drive(
                        rig,
                        events,
                        send,
                        sine(centre, rpm(SINE_AMPLITUDE_RPM), frequency_hz),
                        (SETTLE_PERIODS + PERIODS) / frequency_hz,
                        PERIOD_S,
                    )
                )
                done += 1
                message = f"Sweep {number}: {frequency_hz:.3g} Hz"
                events.emit(Progress(done, total, message, "points"))
            sweeps.append(tuple(records))
        self._ramp_and_hold(rig, events, centre, 0.0)
        return InertiaFrictionRun(
            tuple(steady), tuple(sweeps), tuple(frequencies), s.kt_nm_a
        )

    @staticmethod
    def _ramp_and_hold(
        rig: Rig, events: EventSink, start: float, target: float
    ) -> Record:
        """Ramp the speed command, then hold it to settle and record."""
        ramp_s = abs(target - start) / RAMP_RAD_S2
        return drive(
            rig,
            events,
            rig.drive.set_velocity,
            ramp(start, target, RAMP_RAD_S2),
            ramp_s + SETTLE_S + RECORD_S,
            STEADY_PERIOD_S,
        )

    def analyze(self, data: InertiaFrictionRun) -> InertiaFrictionResult:
        """Fit the friction line and find the inertia."""
        return analyze_inertia_friction(data)

    def summary(self, result: InertiaFrictionResult) -> dict[str, float]:
        """Return the friction, the inertia and the fits."""
        return {
            "inertia_kg_m2": result.inertia_kg_m2,
            "inertia_ci95_kg_m2": result.inertia_ci95_kg_m2,
            "coulomb_friction_nm": result.coulomb_nm,
            "coulomb_friction_ci95_nm": result.coulomb_ci95_nm,
            "viscous_friction_nm_s_rad": result.viscous_nm_s_rad,
            "viscous_friction_ci95_nm_s_rad": result.viscous_ci95_nm_s_rad,
            "friction_r2": result.friction_r2,
            "frequencies_used": float(
                np.isfinite(result.inertia_each_kg_m2).all(axis=0).sum()
            ),
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the inertia and the two friction terms."""
        return [
            DatasheetRow(
                "inertia_kg_m2",
                "Rotor inertia (free shaft)",
                summary["inertia_kg_m2"],
                "kg·m²",
                summary["inertia_ci95_kg_m2"],
            ),
            DatasheetRow(
                "coulomb_friction_nm",
                "Coulomb friction",
                summary["coulomb_friction_nm"],
                "N·m",
                summary["coulomb_friction_ci95_nm"],
            ),
            DatasheetRow(
                "viscous_friction_nm_s_rad",
                "Viscous friction",
                summary["viscous_friction_nm_s_rad"],
                "N·m·s/rad",
                summary["viscous_friction_ci95_nm_s_rad"],
            ),
        ]

    def headline(self, result: InertiaFrictionResult) -> str:
        """Return the inertia and the friction line."""
        r = result
        return (
            f"J = {with_interval(r.inertia_kg_m2, r.inertia_ci95_kg_m2)}"
            " kg·m² (95%); Coulomb friction"
            f" {with_interval(r.coulomb_nm, r.coulomb_ci95_nm)} N·m;"
            " viscous friction"
            f" {with_interval(r.viscous_nm_s_rad, r.viscous_ci95_nm_s_rad)}"
            " N·m·s/rad"
        )

    def plot(self, result: InertiaFrictionResult, path: Path) -> None:
        """Save the friction line and the inertia at each frequency."""
        plot_inertia_friction(result, path)


def steady_point(record: Record, kt_nm_a: float) -> tuple[float, float]:
    """Return the mean speed and torque over the recorded time."""
    t_s, speed = record.reading("speed_rad_s")
    _, current = record.reading("iq_a")
    recorded = t_s > t_s[-1] - RECORD_S
    return (
        float(speed[recorded].mean()),
        kt_nm_a * float(current[recorded].mean()),
    )


def fit_friction(
    speed_rad_s: NDArray[np.float64], torque_nm: NDArray[np.float64]
) -> tuple[float, float, float, float, float]:
    """Fit torque = Tc sign(speed) + b speed by least squares.

    Returns Tc, its 95% half-width, b, its 95% half-width and R², the
    half-widths from the fit's covariance with Student's t.
    """
    basis = np.column_stack([np.sign(speed_rad_s), speed_rad_s])
    coef, *_ = np.linalg.lstsq(basis, torque_nm, rcond=None)
    residual = torque_nm - basis @ coef
    n = speed_rad_s.size
    variance = float(residual @ residual) / (n - 2)
    cov = np.linalg.inv(basis.T @ basis) * variance
    t_95 = float(stats.t.ppf(0.975, n - 2))
    r_squared = 1.0 - float(residual @ residual) / float(
        ((torque_nm - torque_nm.mean()) ** 2).sum()
    )
    return (
        float(coef[0]),
        t_95 * math.sqrt(cov[0, 0]),
        float(coef[1]),
        t_95 * math.sqrt(cov[1, 1]),
        r_squared,
    )


def inertia_at(record: Record, frequency_hz: float, kt_nm_a: float) -> float:
    """Return Im(torque / speed) / ω from one sine, or NaN.

    For a rotor 1 / (Js + b), torque over speed is b + jωJ: the inertia
    is its imaginary part over ω. NaN if either fit's R² is under
    MIN_FIT_R2.
    """
    start_s = float(record.t_s[0])
    t_s, speed = record.reading("speed_rad_s")
    _, current = record.reading("iq_a")
    keep = fitted_periods(t_s, frequency_hz, start_s)
    speed_x, speed_r2 = sine_fit(t_s[keep], speed[keep], frequency_hz)
    current_x, current_r2 = sine_fit(t_s[keep], current[keep], frequency_hz)
    if min(speed_r2, current_r2) < MIN_FIT_R2:
        return math.nan
    impedance = kt_nm_a * current_x / speed_x
    return impedance.imag / (2.0 * math.pi * frequency_hz)


def analyze_inertia_friction(
    run: InertiaFrictionRun,
) -> InertiaFrictionResult:
    """Fit the friction line and average the inertia over the sweeps.

    Each sweep's inertia is the mean over its frequencies; the interval
    is Student's t over the sweeps, as in the other tests.

    Raises:
        ValueError: If no frequency gave a good fit in every sweep.
    """
    points = np.array([steady_point(r, run.kt_nm_a) for r in run.steady])
    speed, torque = points[:, 0], points[:, 1]
    coulomb, coulomb_ci, viscous, viscous_ci, r2 = fit_friction(speed, torque)
    each = np.array(
        [
            [
                inertia_at(record, f, run.kt_nm_a)
                for f, record in zip(run.frequencies_hz, sweep, strict=True)
            ]
            for sweep in run.sweeps
        ]
    )
    kept = np.isfinite(each).all(axis=0)
    if not kept.any():
        raise ValueError(
            f"No frequency fitted with R² of {MIN_FIT_R2} or more."
        )
    inertias = tuple(float(row[kept].mean()) for row in each)
    mean, half = mean_ci(list(inertias)) or (math.nan, math.nan)
    return InertiaFrictionResult(
        speed_rad_s=speed,
        torque_nm=torque,
        coulomb_nm=coulomb,
        coulomb_ci95_nm=coulomb_ci,
        viscous_nm_s_rad=viscous,
        viscous_ci95_nm_s_rad=viscous_ci,
        friction_r2=r2,
        frequencies_hz=np.array(run.frequencies_hz),
        inertia_each_kg_m2=each,
        inertias_kg_m2=inertias,
        inertia_kg_m2=mean,
        inertia_ci95_kg_m2=half,
    )


def plot_inertia_friction(result: InertiaFrictionResult, path: Path) -> None:
    """Save the friction against speed and the inertia by frequency."""
    r = result
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    speed_rpm = r.speed_rad_s / rpm(1.0)
    top.plot(speed_rpm, r.torque_nm, "o", color="C0", ms=4, label="Measured")
    for sign in (-1.0, 1.0):
        line = np.linspace(0.0, sign * np.abs(r.speed_rad_s).max(), 50)
        top.plot(
            line / rpm(1.0),
            sign * r.coulomb_nm + r.viscous_nm_s_rad * line,
            color="C1",
            lw=1.2,
            label=(
                f"Coulomb {r.coulomb_nm:.4f} N·m,"
                f" viscous {r.viscous_nm_s_rad:.5f} N·m·s/rad"
                if sign > 0
                else None
            ),
        )
    top.axhline(0.0, color="0.6", lw=0.8)
    top.set_xlabel("Speed [rpm]")
    top.set_ylabel("Kt times current [N·m]")
    top.set_title("Friction (Lee et al. 2019 method)")
    top.legend(loc="upper left")
    top.grid(alpha=0.3)

    for k, row in enumerate(r.inertia_each_kg_m2):
        bottom.plot(
            r.frequencies_hz,
            row,
            "o-",
            color="C0",
            ms=4,
            lw=0.8,
            alpha=0.7,
            label="Each sweep" if k == 0 else None,
        )
    bottom.axhline(
        r.inertia_kg_m2,
        color="C1",
        lw=1.2,
        label=f"J = {r.inertia_kg_m2:.6f} kg·m²",
    )
    # At least +-10% of J, so the scatter shows at its true size.
    each = r.inertia_each_kg_m2[np.isfinite(r.inertia_each_kg_m2)]
    bottom.set_ylim(
        min(0.9 * r.inertia_kg_m2, float(each.min())),
        max(1.1 * r.inertia_kg_m2, float(each.max())),
    )
    bottom.set_xscale("log")
    bottom.set_xlabel("Frequency [Hz]")
    bottom.set_ylabel("Im(torque / speed) / ω [kg·m²]")
    bottom.set_title("Inertia at each frequency")
    bottom.legend(loc="lower right")
    bottom.grid(alpha=0.3, which="both")
    fig.savefig(path, dpi=150)
