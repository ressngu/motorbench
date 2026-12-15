"""Torque-constant test, following Lee et al. (2019), section II-B-1.

With the rotor locked to the torque sensor, hold each current for 9 s
and average the middle 7 s of torque and measured current. Average
the five trials at each current, then fit a straight line through the
averages: the slope is the torque constant Kt. All 9 s of every trial
are read and sent out as events, so the run folder keeps them
(decision 005).

Three additions to the paper: the trials run in a random order, so slow
drift cannot look like a trend; Kt comes with a 95% confidence
interval; and the protocol runs at three lock angles, 20° electrical
apart, so the torque ripple at one angle cannot bias Kt (decision 027).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
from matplotlib.axes import Axes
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
from motorbench.interfaces import RelockRotor
from motorbench.intervals import combined_u95, t95
from motorbench.motors import MotorValues
from motorbench.params import (
    FromMotor,
    check_params,
    for_motor,
    from_motor,
    param,
)
from motorbench.procedure import (
    Configuration,
    DatasheetRow,
    LivePlot,
    Rig,
    TestWithSettings,
)
from motorbench.rounding import with_interval

EDGE_SLACK_S = 1e-6
"""Slack when comparing timestamps to the averaging window's edges.

Sample times like 2.000 can come out as 1.9999999999999998, which
would move a boundary sample in or out of the window. 1 us of slack
stops that without changing which samples count.
"""


@dataclass(frozen=True)
class TorqueConstantSettings:
    """Test settings. The defaults follow Lee et al. (2019).

    The window shows the fields declared with ``param()``; the
    currents and the period between readings stay as the protocol
    sets them.

    Attributes:
        levels_a: Currents to test: 11, evenly from minus to plus the
            continuous current; -5 A to +5 A in 1 A steps for the
            BotWheel, as Lee et al.'s protocol.
        trials: Trials at each current.
        settle_s: Time discarded at the start of each trial.
        record_s: Time averaged in each trial.
        drop_s: Time discarded at the end of each trial.
        state_period_s: Time between drive-state readings.
        current_limit_a: Largest current allowed. The default is the
            BotWheel's continuous rating.
        seed: Seed for the random trial order.
        lock_angles: Lock angles, 60° electrical over their number
            apart. One is Lee et al.'s protocol (decision 027).
        pole_pairs: The motor's pole pairs, which turn electrical
            degrees into the shaft's.
        angle_resolution_deg: One count of the drive's angle reading.
    """

    levels_a: tuple[float, ...] = tuple(float(i) for i in range(-5, 6))
    # Lee et al. use 5 trials; up to 20 for a quieter average.
    trials: int = param(5, label="Trials at each current", low=1, high=20)
    # Lee et al. discard 1 s at each end; up to 5 s for a slower
    # sensor.
    settle_s: float = param(
        1.0, label="Settling time", unit="s", low=0.0, high=5.0
    )
    # At least one drive reading (0.1 s apart) must land in the window.
    # At least two of the drive's 10 Hz readings, so timing jitter
    # cannot leave the window empty (audit F57).
    record_s: float = param(
        7.0, label="Recording time", unit="s", low=0.2, high=60.0
    )
    # Same limits as the settling time.
    drop_s: float = param(
        1.0, label="Discarded time at the end", unit="s", low=0.0, high=5.0
    )
    state_period_s: float = 0.1
    # The motor's continuous current (decision 030).
    current_limit_a: float = from_motor(
        5.0, FromMotor("continuous_current_a"), label="Largest current"
    )
    seed: int = param(0, label="Trial order seed", low=0, high=999_999)
    # Three cancel the ripple's 6th and 12th harmonics; up to six for
    # a finer look at it.
    lock_angles: int = param(3, label="Lock angles", low=1, high=6)
    # The motor file's (decision 030); the same limits as the
    # shorted-drag test's.
    pole_pairs: int = param(
        15,
        label="Pole pairs",
        low=1,
        high=50,
        motor=FromMotor("pole_pairs"),
    )
    # 360° over the drive encoder's counts a revolution, 3200 on the
    # BotWheel (decision 015); 0 leaves the angles' uncertainty out.
    angle_resolution_deg: float = param(
        0.1125,
        label="Angle resolution",
        unit="deg",
        low=0.0,
        high=2.0,
        decimals=4,
        motor=FromMotor("angle_resolution_deg"),
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, there are
                fewer than three currents, or a current is over the
                limit.
        """
        check_params(self)
        if len(set(self.levels_a)) < 3:
            raise ValueError("Choose at least three different currents.")
        if max(abs(i) for i in self.levels_a) > self.current_limit_a:
            raise ValueError(
                "Keep every current at or below the current limit,"
                f" {self.current_limit_a:g} A."
            )

    @property
    def spacing_deg(self) -> float:
        """Return the shaft angle between lock angles."""
        return 60.0 / self.lock_angles / self.pole_pairs

    @property
    def angle_u_deg(self) -> float:
        """Return the standard uncertainty of an electrical angle.

        A reading of whole counts puts the true angle anywhere within
        half a count of it: a rectangular distribution, whose standard
        uncertainty is its half-width over sqrt(3) (GUM, Sec. 4.3.7).
        """
        half_deg = self.pole_pairs * self.angle_resolution_deg / 2.0
        return half_deg / math.sqrt(3.0)


DEFAULT_SETTINGS = TorqueConstantSettings()
"""Lee et al. (2019)'s protocol, at three lock angles (decision 027)."""


@dataclass(frozen=True)
class Trial:
    """Averages from one trial.

    Attributes:
        commanded_a: The current commanded.
        current_a: The drive's mean current over the window.
        torque_nm: The cradle's mean torque over the window.
        angle: Which lock angle, counting from 1.
        electrical_deg: The rotor's electrical angle during the trial:
            the drive's mean shaft angle times the pole pairs.
    """

    commanded_a: float
    current_a: float
    torque_nm: float
    angle: int = 1
    electrical_deg: float = 0.0


@dataclass(frozen=True)
class AngleFit:
    """The line through one lock angle's trials.

    Attributes:
        angle: Which lock angle, counting from 1.
        electrical_deg: Its electrical angle, the trials' mean.
        kt_nm_a: The line's slope.
        kt_ci95_nm_a: Half-width of its 95% confidence interval.
        intercept_nm: Torque at zero current.
        r_squared: How well the line fits.
        dof: The interval's degrees of freedom: the currents less two.
    """

    angle: int
    electrical_deg: float
    kt_nm_a: float
    kt_ci95_nm_a: float
    intercept_nm: float
    r_squared: float
    dof: int


@dataclass(frozen=True, eq=False)
class TorqueConstantResult:
    """The fitted torque constant, and the data behind it.

    Attributes:
        kt_nm_a: Torque constant. With one lock angle, the slope of the
            fitted line; with more, the angles' mean once the torque
            ripple is fitted out (decision 027).
        kt_ci95_nm_a: Half-width of its 95% confidence interval.
        intercept_nm: Torque at zero current, the angles' mean: the
            sensor offset left after each angle's tare.
        r_squared: How well the lines fit, from 0 to 1: the poorest
            angle's.
        current_a: Average measured current at each level, all angles.
        torque_nm: Average torque at each level, all angles.
        trials: Every trial, in the order they ran.
        angles: The line through each lock angle's trials.
        ripple_pct: Peak of Kt's 6th harmonic against the electrical
            angle, as a percentage of Kt. NaN with fewer than three
            angles.
        ripple_ci95_pct: Half-width of its 95% interval, to first
            order.
    """

    kt_nm_a: float
    kt_ci95_nm_a: float
    intercept_nm: float
    r_squared: float
    current_a: NDArray[np.float64]
    torque_nm: NDArray[np.float64]
    trials: tuple[Trial, ...]
    angles: tuple[AngleFit, ...] = ()
    ripple_pct: float = math.nan
    ripple_ci95_pct: float = math.nan


class TorqueConstantTest(
    TestWithSettings[list[Trial], TorqueConstantResult, TorqueConstantSettings]
):
    """Measure Kt with the rotor locked (Lee et al., 2019)."""

    name = "torque_constant"
    needs_torque = True
    title = "Torque constant"
    method = (
        "Locked rotor at three angles 20° electrical apart, -5 to +5 A in"
        " 1 A steps, torque against current (Lee et al. 2019, Sec. II-B-1;"
        " decision 027)"
    )
    live_plot = LivePlot(
        x="current_a",
        y="torque_nm",
        x_label="Current (A)",
        y_label="Torque (N·m)",
    )
    configuration = Configuration.LOCKED
    calibrated_cradle = True
    needs_operator = True  # to move the lock between angles

    @classmethod
    def defaults(cls) -> TorqueConstantSettings:
        """Return the settings of Lee et al.'s protocol."""
        return DEFAULT_SETTINGS

    @classmethod
    def for_motor(cls, motor: MotorValues | None) -> TorqueConstantSettings:
        """Return the protocol for a motor (decision 030).

        Its 11 currents span the motor's continuous current, as Lee et
        al.'s 1 A steps span the BotWheel's 5 A, and its pole pairs and
        angle resolution are the motor file's.
        """
        if motor is None:
            return DEFAULT_SETTINGS
        limit_a = motor.continuous_current_a
        levels = tuple(limit_a * i / 5.0 for i in range(-5, 6))
        settings = replace(
            DEFAULT_SETTINGS, levels_a=levels, current_limit_a=limit_a
        )
        return for_motor(settings, motor)

    def check_rig(self, rig: Rig) -> None:
        """Check the trial length before enabling (audit F104)."""
        super().check_rig(rig)
        s = self.settings
        duration = s.settle_s + s.record_s + s.drop_s
        if duration > rig.torque.history_s:
            raise ValueError(
                f"The trial takes {duration:g} s but the cradle keeps"
                f" {rig.torque.history_s:g} s. Shorten the recording time,"
                " settling time or discarded time."
            )

    def plan(self) -> list[float]:
        """Return every trial's current, in a seeded random order."""
        s = self.settings
        rng = np.random.default_rng(s.seed)
        order = rng.permutation(np.repeat(s.levels_a, s.trials))
        return [float(i) for i in order]

    def execute(self, rig: Rig, events: EventSink) -> list[Trial]:
        """Run every trial at each lock angle.

        The shaft must already be locked to the torque sensor. Between
        angles the drive is turned off while the operator moves the
        lock, by the spacing from where the first angle held, and is
        asked again if the drive then reads the rotor more than a third
        of a spacing away (audit F52). Each angle starts with a tare at
        no current (decision 027). Each trial reads its whole 9 s, emits
        it, and averages the middle 7 s, picked out by timestamp.

        Raises:
            ValueError: If the rig has no operator (see check_rig).
        """
        s = self.settings
        operator = rig.operator
        if operator is None:  # see check_rig
            raise ValueError("The torque-constant test needs an operator.")
        plan = self.plan()
        total = s.lock_angles * len(plan)
        trials: list[Trial] = []
        for angle in range(1, s.lock_angles + 1):
            if angle > 1:
                rig.drive.disable()
                first_deg = trials[0].electrical_deg / s.pole_pairs
                held_deg = trials[-1].electrical_deg / s.pole_pairs
                target_deg = first_deg + (angle - 1) * s.spacing_deg
                # Ask again until the rotor is within a third of a
                # spacing of the target angle (keeping consecutive lock
                # angles separated by at least a third of a spacing,
                # audit F52) and the shaft lock is in, so no angle's
                # trials are wasted on an unlocked or adjacent rotor
                # (decisions 027 and 032; audit F81). STOP ends the
                # asking.
                while abs(held_deg - target_deg) > s.spacing_deg / 3.0 or (
                    rig.interlocks is not None
                    and not rig.interlocks.read().shaft_locked
                ):
                    operator.carry_out(
                        RelockRotor(target_deg - held_deg, target_deg)
                    )
                    state = rig.drive.read_state()
                    events.emit(DriveStates((state,)))
                    held_deg = math.degrees(state.angle_rad)
                if rig.interlocks is not None:
                    self.check_interlocks(rig.interlocks.read())
            rig.tare()
            rig.drive.enable()
            for level_a in plan:
                trials.append(self.run_trial(rig, events, level_a, angle))
                events.emit(
                    Progress(
                        len(trials),
                        total,
                        f"Angle {angle}: trial at {level_a:+.1f} A done",
                    )
                )
        return trials

    def run_trial(
        self, rig: Rig, events: EventSink, level_a: float, angle: int
    ) -> Trial:
        """Hold one current, emit its readings, and average them."""
        s = self.settings
        trial_s = s.settle_s + s.record_s + s.drop_s
        rig.drive.set_current(level_a)
        start_s = rig.clock.now_s()
        ticker = rig.clock.ticker(s.state_period_s)
        states = []
        for _ in range(round(trial_s / s.state_period_s)):
            ticker.wait()
            states.append(rig.drive.read_state())
        samples = rig.torque.read_block(trial_s)
        events.emit(TorqueSamples(samples))
        events.emit(DriveStates(tuple(states)))

        # Average the middle 7 s, timed from the trial's start.
        state_s = np.array([state.t_s for state in states]) - start_s
        state_a = np.array([state.iq_a for state in states])
        shaft_rad = float(np.mean([state.angle_rad for state in states]))
        torque_s = samples.t_s - start_s
        torque_nm = samples.torque_nm
        trial = Trial(
            commanded_a=level_a,
            current_a=float(state_a[in_window(state_s, s)].mean()),
            torque_nm=float(torque_nm[in_window(torque_s, s)].mean()),
            angle=angle,
            electrical_deg=math.degrees(s.pole_pairs * shaft_rad),
        )
        events.emit(TrialRow({"start_s": start_s, **asdict(trial)}))
        return trial

    def analyze(self, data: list[Trial]) -> TorqueConstantResult:
        """Fit Kt to the trials."""
        return fit_torque_constant(data, self.settings.angle_u_deg)

    def summary(self, result: TorqueConstantResult) -> dict[str, float]:
        """Return Kt, the intercept, R², and each angle's Kt."""
        summary = {
            "kt_nm_a": result.kt_nm_a,
            "kt_ci95_nm_a": result.kt_ci95_nm_a,
            "intercept_nm": result.intercept_nm,
            "r_squared": result.r_squared,
            "lock_angles": float(len(result.angles)),
            "kt_ripple_pct": result.ripple_pct,
            "kt_ripple_ci95_pct": result.ripple_ci95_pct,
        }
        for fit in result.angles:
            n = fit.angle
            summary[f"electrical_angle_{n}_deg"] = fit.electrical_deg
            summary[f"kt_angle_{n}_nm_a"] = fit.kt_nm_a
            summary[f"kt_angle_{n}_ci95_nm_a"] = fit.kt_ci95_nm_a
        return summary

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return Kt, from the locked-rotor fits, and its ripple."""
        angles = round(summary.get("lock_angles", 1.0))
        label = "Torque constant, Kt"
        if angles > 1:
            label += f", mean over {angles} rotor angles"
        rows = [
            DatasheetRow(
                "kt_nm_a",
                label,
                summary["kt_nm_a"],
                "N·m/A",
                summary["kt_ci95_nm_a"],
                from_cradle=True,
            )
        ]
        ripple = summary.get("kt_ripple_pct", math.nan)
        if math.isfinite(ripple):
            # A ratio of cradle readings, so the cradle scale cancels.
            rows.append(
                DatasheetRow(
                    "kt_ripple_pct",
                    "Torque ripple of Kt, 6th harmonic, peak",
                    ripple,
                    "% of Kt",
                    summary["kt_ripple_ci95_pct"],
                )
            )
        return rows

    def headline(self, result: TorqueConstantResult) -> str:
        """Return Kt with its 95% interval, R², and any ripple."""
        headline = (
            f"Kt = {with_interval(result.kt_nm_a, result.kt_ci95_nm_a)}"
            f" N·m/A (95%), R² = {result.r_squared:.5f}"
        )
        if math.isfinite(result.ripple_pct):
            ripple = with_interval(result.ripple_pct, result.ripple_ci95_pct)
            headline += (
                f"; over {len(result.angles)} rotor angles,"
                f" ripple {ripple}% of Kt"
            )
        return headline

    def plot(self, result: TorqueConstantResult, path: Path) -> None:
        """Save torque against current, with the fitted line."""
        plot_torque_constant(result, path)


def in_window(
    rel_s: NDArray[np.float64], settings: TorqueConstantSettings
) -> NDArray[np.bool_]:
    """Mark the samples in the averaged part of a trial.

    Args:
        rel_s: Sample times, measured from the trial's start.
        settings: Supplies the settle and record times.

    Returns:
        True for samples after the settle time and up to the end of
        the record time.
    """
    first_s = settings.settle_s + EDGE_SLACK_S
    return (rel_s > first_s) & (rel_s <= first_s + settings.record_s)


def level_means(
    trials: Sequence[Trial],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Return the mean current and torque at each commanded current."""
    levels_a = sorted({t.commanded_a for t in trials})
    current_a = np.array(
        [
            np.mean([t.current_a for t in trials if t.commanded_a == level])
            for level in levels_a
        ]
    )
    torque_nm = np.array(
        [
            np.mean([t.torque_nm for t in trials if t.commanded_a == level])
            for level in levels_a
        ]
    )
    return current_a, torque_nm


def fit_angle(trials: Sequence[Trial]) -> AngleFit:
    """Average one angle's trials at each current, then fit a line.

    The 95% interval uses Student's t with n - 2 degrees of freedom,
    where n is the number of current levels.
    """
    current_a, torque_nm = level_means(trials)
    fit = stats.linregress(current_a, torque_nm)
    return AngleFit(
        angle=trials[0].angle,
        electrical_deg=float(np.mean([t.electrical_deg for t in trials])),
        kt_nm_a=float(fit.slope),
        kt_ci95_nm_a=t95(current_a.size - 2) * float(fit.stderr),
        intercept_nm=float(fit.intercept),
        r_squared=float(fit.rvalue) ** 2,
        dof=current_a.size - 2,
    )


def without_ripple(
    fits: Sequence[AngleFit], angle_u_deg: float = 0.0
) -> tuple[float, float, float, float]:
    """Return Kt with the ripple taken out, and the ripple.

    With three angles or more, Kt(e) = Kt + a cos 6e + b sin 6e is
    fitted through the angles' slopes by least squares, exactly with
    three (decision 027). Kt, a and b are weighted sums of the slopes,
    which are independent, so each slope's uncertainty carries through
    its weight (GUM, Sec. 5.1.2). So does each angle's: an error in an
    angle acts as an error in its slope of Kt(e)'s gradient there
    times the error. The ripple is sqrt(a² + b²) / Kt, whose weights
    follow to first order, which holds while the ripple is well above
    its interval. Each interval's coverage factor comes from the
    effective degrees of freedom (GUM, Sec. G.4.1).

    With two angles, Kt is their mean, which cancels the 6th harmonic
    if they are 30° electrical apart; with one, its slope. Without the
    ripple's shape, the angles' uncertainty cannot be carried, so their
    intervals are the slopes' alone.

    Args:
        fits: Each lock angle's line.
        angle_u_deg: Standard uncertainty of each electrical angle.

    Returns:
        Kt and its 95% half-width, then the ripple and its 95%
        half-width, both in percent of Kt; the ripple is NaN with fewer
        than three angles.
    """
    kts = np.array([f.kt_nm_a for f in fits])
    slope_u = [(f.kt_ci95_nm_a / t95(f.dof), f.dof) for f in fits]
    if len(fits) < 3:
        mean = np.full(len(fits), 1.0 / len(fits))
        terms = [
            (w * u, dof) for w, (u, dof) in zip(mean, slope_u, strict=True)
        ]
        return float(mean @ kts), combined_u95(terms), math.nan, math.nan
    six_e = np.radians([6.0 * f.electrical_deg for f in fits])
    design = np.column_stack(
        [np.ones_like(six_e), np.cos(six_e), np.sin(six_e)]
    )
    if np.linalg.matrix_rank(design) < 3 or np.linalg.cond(design) > 1e3:
        raise ValueError(
            "The lock angles are too close modulo 60° electrical to"
            " separate Kt from the 6th-harmonic ripple."
        )
    weights = np.linalg.pinv(design)
    kt, a, b = (float(x) for x in weights @ kts)
    gradient = 6.0 * (b * np.cos(six_e) - a * np.sin(six_e))  # per radian
    angle_u = np.abs(gradient) * math.radians(angle_u_deg)

    def u95(of: NDArray[np.float64]) -> float:
        """Return the 95% half-width of a weighted sum of the slopes."""
        terms = [
            term
            for w, (u, dof), u_angle in zip(of, slope_u, angle_u, strict=True)
            for term in ((w * u, dof), (w * u_angle, math.inf))
        ]
        return combined_u95(terms)

    amplitude = math.hypot(a, b)
    if amplitude <= 1e-12 * abs(kt):
        return kt, u95(weights[0]), 0.0, math.nan
    amplitude_weights = (a * weights[1] + b * weights[2]) / amplitude
    return (
        kt,
        u95(weights[0]),
        100.0 * amplitude / kt,
        u95(
            (100.0 / kt) * (amplitude_weights - (amplitude / kt) * weights[0])
        ),
    )


def fit_torque_constant(
    trials: Sequence[Trial], angle_u_deg: float = 0.0
) -> TorqueConstantResult:
    """Fit a line at each lock angle, then take the ripple out.

    Args:
        trials: Every trial.
        angle_u_deg: Standard uncertainty of each electrical angle.
    """
    fits = tuple(
        fit_angle([t for t in trials if t.angle == angle])
        for angle in sorted({t.angle for t in trials})
    )
    kt, kt_ci, ripple, ripple_ci = without_ripple(fits, angle_u_deg)
    current_a, torque_nm = level_means(trials)
    return TorqueConstantResult(
        kt_nm_a=kt,
        kt_ci95_nm_a=kt_ci,
        intercept_nm=float(np.mean([f.intercept_nm for f in fits])),
        r_squared=min(f.r_squared for f in fits),
        current_a=current_a,
        torque_nm=torque_nm,
        trials=tuple(trials),
        angles=fits,
        ripple_pct=ripple,
        ripple_ci95_pct=ripple_ci,
    )


def plot_torque_constant(result: TorqueConstantResult, path: Path) -> None:
    """Save a plot of torque against current, with the fitted line.

    With more than one lock angle, a second panel shows each angle's Kt
    against its electrical angle, beside the Kt reported.
    """
    if len(result.angles) > 1:
        fig = Figure(figsize=(10.4, 4.2), layout="constrained")
        ax, by_angle = fig.subplots(1, 2, width_ratios=(3, 2))
        plot_angles(result, by_angle)
    else:
        fig = Figure(figsize=(6.4, 4.2), layout="constrained")
        ax = fig.subplots()
    ax.plot(
        [t.current_a for t in result.trials],
        [t.torque_nm for t in result.trials],
        "o",
        color="0.65",
        ms=3,
        label="Each trial",
    )
    ax.plot(
        result.current_a,
        result.torque_nm,
        "o",
        color="C0",
        label="Average at each current",
    )
    ends_a = np.array([result.current_a.min(), result.current_a.max()])
    ax.plot(
        ends_a,
        result.kt_nm_a * ends_a + result.intercept_nm,
        color="C1",
        label=(
            f"Kt = {with_interval(result.kt_nm_a, result.kt_ci95_nm_a)}"
            f" N·m/A (95%), R² = {result.r_squared:.5f}"
        ),
    )
    ax.set_xlabel("Measured current [A]")
    ax.set_ylabel("Torque [N·m]")
    ax.set_title("Torque constant (Lee et al. 2019 method)")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.savefig(path, dpi=150)


def plot_angles(result: TorqueConstantResult, ax: Axes) -> None:
    """Plot each lock angle's Kt, with the Kt reported as a band."""
    kt = result.kt_nm_a
    ax.axhspan(
        kt - result.kt_ci95_nm_a,
        kt + result.kt_ci95_nm_a,
        color="C1",
        alpha=0.2,
        label="Kt reported, 95%",
    )
    ax.axhline(kt, color="C1")
    ax.errorbar(
        [fit.electrical_deg for fit in result.angles],
        [fit.kt_nm_a for fit in result.angles],
        yerr=[fit.kt_ci95_nm_a for fit in result.angles],
        fmt="o",
        color="C0",
        capsize=3,
        label="Each lock angle, 95%",
    )
    ax.set_xlabel("Electrical angle [°]")
    ax.set_ylabel("Kt [N·m/A]")
    title = f"Kt at {len(result.angles)} rotor angles"
    if math.isfinite(result.ripple_pct):
        ripple = with_interval(result.ripple_pct, result.ripple_ci95_pct)
        title += f": ripple {ripple}%"
    ax.set_title(title)
    ax.grid(alpha=0.3)
    ax.legend()
