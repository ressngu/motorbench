"""Drag with the phases shorted (decision 021).

With the motor's drive off, the absorber turns the motor at a set of
speeds, both ways, while the cradle reads its torque: first with the
phases open, then, once the operator has shorted them, again. With the
phases shorted, the back-EMF drives a current through the winding's
resistance and inductance, and that current brakes the rotor. The
shorted reading less the open one, both halved between the two
directions, is that braking drag alone (decision 016):

    drag = 1.5 p psi^2 w_e R / (R^2 + (w_e L)^2)

With psi = Kt / (1.5 p), at low speed this is Kt^2 w / (1.5 R): the
motor constant squared times the speed. So the fit gives Km again,
from the cradle alone, and the electrical time constant L/R from how
the drag bends. Every reading is sent out as events, so the run folder
keeps them (decision 005).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import optimize

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState, ShortPhases, TorqueSeries
from motorbench.intervals import t95
from motorbench.motors import BOTWHEEL, MotorValues
from motorbench.params import (
    FromMotor,
    check_params,
    for_motor,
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
from motorbench.safety import SafetyLimits
from motorbench.winding import COPPER_COEFF_PER_K, REFERENCE_C

STATE_PERIOD_S = 0.01
"""Time between speed commands and readings of both drives."""

MIN_WINDING_C = 5.0
"""Lower end of the idle temperature check (decision 021, F100)."""

ABSORBER_SPEED_MARGIN = 1.10
"""Reserve 10% above the command for ramp overshoot (audit F100)."""


def shorted_drag_speed_cap(
    motor: MotorValues, continuous_current_a: float | None = None
) -> float:
    """Return the conservative R-only speed cap for shorted phases.

    Neglect phase inductance (Lee et al. 2023,
    App. D Eqs. 103 and 105; audit F55): peak shorted phase current is
    bounded by ``(ke_ll / sqrt(3)) * w / R <= I_cont``. Use cold R
    and reserve room for speed overshoot (audit F100).
    """
    current_a = (
        motor.continuous_current_a
        if continuous_current_a is None
        else min(motor.continuous_current_a, continuous_current_a)
    )
    bound = (
        math.sqrt(3.0)
        * current_a
        * motor.phase_resistance_ohm
        * (1 + COPPER_COEFF_PER_K * (MIN_WINDING_C - REFERENCE_C))
        / motor.ke_v_s_rad
        / ABSORBER_SPEED_MARGIN
    )

    # Decision 021 keeps the BotWheel trip at the last whole rpm
    # of command speed. A different winding uses its own bound.
    bot = BOTWHEEL.values
    if (
        motor.phase_resistance_ohm == bot.phase_resistance_ohm
        and motor.ke_v_s_rad == bot.ke_v_s_rad
        and current_a == bot.continuous_current_a
    ):
        return rpm(math.floor(bound / rpm(1)))
    return bound


SPEED_CAP_RAD_S = ABSORBER_SPEED_MARGIN * shorted_drag_speed_cap(
    BOTWHEEL.values
)
"""Default absorber trip for callers without a motor file."""


@dataclass(frozen=True)
class ShortedDragSettings:
    """Test settings. The defaults follow decision 021.

    Attributes:
        low_speed_rpm: The lowest speed, held both ways.
        high_speed_rpm: The highest speed, with cold current headroom.
        speed_step_rpm: Between speeds.
        settle_s: Time at each speed before recording.
        record_s: Time averaged at each speed.
        rest_s: Time at rest after each shorted point, so the
            absorber's I²t and the winding recover.
        pole_pairs: The motor's, to turn speed into electrical speed.
    """

    low_speed_rpm: float = param(
        5.0, label="Lowest speed", unit="rpm", low=1.0, high=60.0
    )
    high_speed_rpm: float = param(
        50.0, label="Highest speed", unit="rpm", low=5.0, high=60.0
    )
    speed_step_rpm: float = param(
        5.0, label="Speed step", unit="rpm", low=1.0, high=30.0
    )
    settle_s: float = param(
        1.0, label="Settling time", unit="s", low=0.2, high=10.0
    )
    record_s: float = param(
        1.0, label="Recording time", unit="s", low=0.2, high=10.0
    )
    rest_s: float = param(
        6.0, label="Rest after each point", unit="s", low=0.0, high=60.0
    )
    # The motor file's (decision 030).
    pole_pairs: int = param(
        15,
        label="Pole pairs",
        low=1,
        high=50,
        motor=FromMotor("pole_pairs"),
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                highest speed is below the lowest.
        """
        check_params(self)
        if self.high_speed_rpm < self.low_speed_rpm:
            raise ValueError("The highest speed must not be below the lowest.")
        if len(self.speeds_rad_s()) < 3:
            raise ValueError("Choose at least three different speeds.")

    def speeds_rad_s(self) -> list[float]:
        """Return the speeds, lowest first; each is held both ways."""
        span = self.high_speed_rpm - self.low_speed_rpm
        count = math.floor(span / self.speed_step_rpm + 1e-9) + 1
        return [
            rpm(self.low_speed_rpm + k * self.speed_step_rpm)
            for k in range(count)
        ]


DEFAULT_SETTINGS = ShortedDragSettings()
"""The protocol of decision 021."""


@dataclass(frozen=True)
class DragPoint:
    """One held speed, averaged over its recording.

    Attributes:
        shorted: Whether the phases were shorted.
        command_rad_s: The speed the absorber held, signed.
        speed_rad_s: The mean speed the motor's drive read.
        torque_nm: The cradle's mean torque.
        temp_c: The winding's mean temperature: the drag follows R.
    """

    shorted: bool
    command_rad_s: float
    speed_rad_s: float
    torque_nm: float
    temp_c: float


def measure_point(
    shorted: bool,
    command_rad_s: float,
    states: Sequence[DriveState],
    torque: TorqueSeries,
) -> DragPoint:
    """Average one held speed's readings."""
    return DragPoint(
        shorted=shorted,
        command_rad_s=command_rad_s,
        speed_rad_s=float(np.mean([s.speed_rad_s for s in states])),
        torque_nm=float(np.mean(torque.torque_nm)),
        temp_c=float(np.mean([s.temp_c for s in states])),
    )


@dataclass(frozen=True)
class ShortedDragRun:
    """Everything the test recorded.

    Attributes:
        points: Each point, open then shorted, in the order run.
        pole_pairs: The motor's pole pairs.
    """

    points: tuple[DragPoint, ...]
    pole_pairs: int


@dataclass(frozen=True, eq=False)
class ShortedDragResult:
    """The shorted drag at each speed, and the model fitted to it.

    Attributes:
        speed_rad_s: Each speed: the mean of the two shorted points'.
        drag_nm: The shorted drag there, the open drag taken out.
        open_drag_nm: The drag with the phases open: friction.
        temp_c: The winding's mean temperature at the shorted points.
        damping_nm_s_rad: The drag per speed at low speed, at 25 °C.
        damping_ci95_nm_s_rad: Its 95% half-width.
        time_constant_s: L/R at 25 °C, from how the drag bends.
        time_constant_ci95_s: Its 95% half-width.
        fit_r2: Share of the drag's variance the model explains.
        pole_pairs: The motor's pole pairs.
    """

    speed_rad_s: NDArray[np.float64]
    drag_nm: NDArray[np.float64]
    open_drag_nm: NDArray[np.float64]
    temp_c: NDArray[np.float64]
    damping_nm_s_rad: float
    damping_ci95_nm_s_rad: float
    time_constant_s: float
    time_constant_ci95_s: float
    fit_r2: float
    pole_pairs: int

    @property
    def km_nm_sqrt_w(self) -> float:
        """The motor constant: the square root of the damping."""
        if not (
            math.isfinite(self.damping_nm_s_rad)
            and self.damping_nm_s_rad > 0.0
        ):
            return math.nan
        return math.sqrt(self.damping_nm_s_rad)

    @property
    def km_ci95_nm_sqrt_w(self) -> float:
        """Its 95% half-width: half the damping's, relative."""
        if not (
            math.isfinite(self.damping_nm_s_rad)
            and self.damping_nm_s_rad > 0.0
            and math.isfinite(self.damping_ci95_nm_s_rad)
        ):
            return math.nan
        relative = self.damping_ci95_nm_s_rad / self.damping_nm_s_rad
        return 0.5 * relative * self.km_nm_sqrt_w

    @property
    def peak_speed_rad_s(self) -> float:
        """Where the model's drag peaks, at 25 °C: w_e = R/L."""
        if not (
            math.isfinite(self.time_constant_s) and self.time_constant_s > 0.0
        ):
            return math.nan
        return 1.0 / (self.pole_pairs * self.time_constant_s)

    @property
    def peak_drag_nm(self) -> float:
        """The model's peak drag at 25 °C, extrapolated."""
        if not math.isfinite(self.peak_speed_rad_s):
            return math.nan
        return 0.5 * self.damping_nm_s_rad * self.peak_speed_rad_s


def drag_model(
    speed_rad_s: NDArray[np.float64],
    resistance_ratio: NDArray[np.float64],
    damping: float,
    time_constant_s: float,
    pole_pairs: int,
) -> NDArray[np.float64]:
    """The shorted drag, with the resistance at r times its 25 °C value.

    1.5 p psi^2 w_e R / (R^2 + (w_e L)^2), with psi = Kt / (1.5 p),
    is a w r / (r^2 + (p w tau)^2), where a = Kt^2 / (1.5 R_25) is the
    low-speed damping and tau = L / R_25.
    """
    w, r = speed_rad_s, resistance_ratio
    bend = (pole_pairs * w * time_constant_s) ** 2
    result: NDArray[np.float64] = damping * w * r / (r * r + bend)
    return result


class ShortedDragTest(
    TestWithSettings[ShortedDragRun, ShortedDragResult, ShortedDragSettings]
):
    """Measure the drag of shorted phases, and Km and L/R from it."""

    name = "shorted_drag"
    fallback_motor = BOTWHEEL.values
    needs_torque = True
    title = "Drag with the phases shorted"
    method = (
        "Driven, drive off: the absorber holds speeds both ways with the"
        " phases open, then shorted; the shorted drag less the open drag"
        " is fitted with the short-circuit current's torque, for Km and"
        " L/R (decision 016; Lee et al. 2023, Sec. II-D)"
    )
    live_plot = LivePlot(
        x="speed_rad_s",
        y="torque_nm",
        x_label="Speed (rpm)",
        y_label="Cradle torque (N·m)",
        x_scale=1.0 / rpm(1.0),
    )
    configuration = Configuration.DRIVEN
    needs_operator = True
    calibrated_cradle = True
    trace = "speed_rad_s"  # the motor's drive is off

    @classmethod
    def defaults(cls) -> ShortedDragSettings:
        """Return the settings of decision 021's protocol."""
        return DEFAULT_SETTINGS

    @classmethod
    def for_motor(cls, motor: MotorValues | None) -> ShortedDragSettings:
        """Return the protocol for a motor (decision 030; audit F55).

        Scales the speed range down when the conservative R-only
        shorted-current bound ``sqrt(3) * I_cont * R / ke_ll`` is below
        the default 50 rpm top speed.
        """
        if motor is None:
            return DEFAULT_SETTINGS
        settings = for_motor(DEFAULT_SETTINGS, motor)
        cap_rpm = shorted_drag_speed_cap(motor) / rpm(1.0)
        if cap_rpm >= settings.high_speed_rpm:
            return settings
        high_rpm = math.floor(cap_rpm * 100.0) / 100.0
        low_rpm = max(1.0, math.floor((high_rpm / 12.0) * 100.0) / 100.0)
        span = high_rpm - low_rpm
        step_rpm = max(
            1.0,
            math.floor(min(span / 2.0, high_rpm / 12.0) * 100.0) / 100.0,
        )
        return replace(
            settings,
            low_speed_rpm=low_rpm,
            high_speed_rpm=high_rpm,
            speed_step_rpm=step_rpm,
        )

    def check_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> None:
        """Refuse speeds above motor speed or shorted-current bounds."""
        super().check_limits(limits, motor)
        max_speed = max(self.settings.speeds_rad_s())
        if max_speed > limits.max_speed_rad_s:
            raise ValueError(
                f"Shorted-drag top speed ({max_speed / rpm(1.0):.1f} rpm)"
                f" must be at most {limits.max_speed_rad_s / rpm(1.0):.1f}"
                " rpm, the motor's speed limit."
            )
        winding = motor or self.fallback_motor
        current = min(
            winding.continuous_current_a, limits.continuous_current_a
        )
        cap_rad_s = shorted_drag_speed_cap(winding, current)
        if max_speed > cap_rad_s:
            raise ValueError(
                f"Shorted-drag top speed ({max_speed / rpm(1.0):.1f} rpm)"
                f" must be at most {cap_rad_s / rpm(1.0):.1f} rpm so the"
                " shorted phase current stays within the motor's"
                f" {current:g} A continuous limit."
            )

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        """Cap the shaft's speed, which caps the shorted current.

        The motor drive cannot measure current in the short. The
        absorber guards shaft speed (decision 007). Never raises a
        slower absorber's own limit, and tightens to the motor's
        shorted-current bound when motor values are given (audit F55).
        """
        cap_rad_s = min(
            limits.max_speed_rad_s,
            ABSORBER_SPEED_MARGIN
            * shorted_drag_speed_cap(motor or self.fallback_motor),
        )
        return replace(limits, max_speed_rad_s=cap_rad_s)

    def execute(self, rig: Rig, events: EventSink) -> ShortedDragRun:
        """Hold each speed both ways, phases open, then shorted.

        The motor's drive is never enabled. The absorber stops and is
        turned off while the operator shorts the phases and while they
        are separated again, so nothing turns while their hands are at
        the leads. Each shorted point ends at rest, so the shorted
        current flows only while a point is held.

        Raises:
            ValueError: If the rig has no absorber or operator;
                ``check_rig`` refuses that first.
        """
        operator = rig.operator
        if rig.absorber is None or operator is None:  # see check_rig
            raise ValueError("The drag test needs the absorber and operator.")
        s = self.settings
        plan = [(v, sign) for v in s.speeds_rad_s() for sign in (1.0, -1.0)]
        total = 2 * len(plan)
        rig.tare()
        absorber = AbsorberSpeed(rig.absorber, rig, STATE_PERIOD_S, events)
        points: list[DragPoint] = []
        for shorted in (False, True):
            if shorted:
                operator.carry_out(ShortPhases(shorted=True))
                if rig.interlocks is not None:
                    self.check_interlocks(rig.interlocks.read())
                if not rig.drive.read_state().temp_c >= MIN_WINDING_C:
                    raise ValueError(
                        "Shorted drag requires at least 5 degrees C."
                    )
            absorber.drive.enable()
            for speed, sign in plan:
                command = sign * speed
                states = absorber.ramp_to(command) + absorber.hold(s.settle_s)
                recorded = absorber.hold(s.record_s)
                torque = rig.torque.read_block(s.record_s)
                events.emit(TorqueSamples(torque))
                after: list[DriveState] = []
                if shorted:
                    after = absorber.ramp_to(0.0) + absorber.hold(s.rest_s)
                events.emit(DriveStates((*states, *recorded, *after)))
                point = measure_point(shorted, command, recorded, torque)
                points.append(point)
                events.emit(
                    TrialRow({**asdict(point), "shorted": float(shorted)})
                )
                where = "shorted" if shorted else "open"
                message = f"{command / rpm(1.0):+.0f} rpm, phases {where}"
                events.emit(Progress(len(points), total, message, "points"))
            events.emit(DriveStates(tuple(absorber.ramp_to(0.0))))
            absorber.drive.disable()
        operator.carry_out(ShortPhases(shorted=False))
        return ShortedDragRun(tuple(points), s.pole_pairs)

    def analyze(self, data: ShortedDragRun) -> ShortedDragResult:
        """Take out the open drag, then fit the shorted drag's model."""
        return analyze_drag(data)

    def summary(self, result: ShortedDragResult) -> dict[str, float]:
        """Return the damping, Km, L/R, the fit and the largest drag.

        Omits L/R and extrapolated peak keys when the drag curvature
        does not resolve a positive time constant (audit F54).
        """
        r = result
        largest = int(np.argmax(r.drag_nm))
        has_tau = math.isfinite(r.time_constant_s) and math.isfinite(
            r.time_constant_ci95_s
        )
        summary: dict[str, float] = {
            "damping_nm_s_rad": r.damping_nm_s_rad,
            "damping_ci95_nm_s_rad": r.damping_ci95_nm_s_rad,
            "km_nm_sqrt_w": r.km_nm_sqrt_w,
            "km_ci95_nm_sqrt_w": r.km_ci95_nm_sqrt_w,
        }
        if has_tau:
            summary["time_constant_ms"] = 1e3 * r.time_constant_s
            summary["time_constant_ci95_ms"] = 1e3 * r.time_constant_ci95_s
        summary["fit_r2"] = r.fit_r2
        summary["largest_drag_nm"] = float(r.drag_nm[largest])
        summary["largest_drag_speed_rpm"] = float(r.speed_rad_s[largest]) / (
            rpm(1.0)
        )
        if has_tau:
            summary["peak_drag_nm"] = r.peak_drag_nm
            summary["peak_drag_speed_rpm"] = r.peak_speed_rad_s / rpm(1.0)
        summary["temp_range_c"] = float(r.temp_c.max() - r.temp_c.min())
        return summary

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the shorted damping and L/R; Km goes with Kt's."""
        rows = [
            DatasheetRow(
                "shorted_damping_nm_s_rad",
                "Drag per speed with the phases shorted (low speed, 25 °C)",
                summary["damping_nm_s_rad"],
                "N·m·s/rad",
                summary["damping_ci95_nm_s_rad"],
                from_cradle=True,
            ),
        ]
        tau_ms = summary.get("time_constant_ms", math.nan)
        tau_ci = summary.get("time_constant_ci95_ms", math.nan)
        if math.isfinite(tau_ms):
            rows.append(
                DatasheetRow(
                    "electrical_time_constant_ms",
                    "Electrical time constant L/R (from the shorted drag,"
                    " 25 °C)",
                    tau_ms,
                    "ms",
                    tau_ci if math.isfinite(tau_ci) else None,
                )
            )
        return rows

    def headline(self, result: ShortedDragResult) -> str:
        """Return the damping, Km and L/R."""
        r = result
        damping = with_interval(r.damping_nm_s_rad, r.damping_ci95_nm_s_rad)
        base = (
            f"Shorted damping {damping} N·m·s/rad, so Km"
            f" {r.km_nm_sqrt_w:.4f} N·m/√W"
        )
        if math.isfinite(r.time_constant_s) and math.isfinite(
            r.time_constant_ci95_s
        ):
            tau = with_interval(
                1e3 * r.time_constant_s, 1e3 * r.time_constant_ci95_s
            )
            return f"{base}; L/R {tau} ms (25 °C, 95%)"
        return f"{base}; L/R not resolved (25 °C, 95%)"

    def plot(self, result: ShortedDragResult, path: Path) -> None:
        """Save the shorted drag with its fit, and the open drag."""
        plot_drag(result, path)


def analyze_drag(run: ShortedDragRun) -> ShortedDragResult:
    """Find the shorted drag at each speed, and fit its model.

    At each speed, each condition's drag is half the difference between
    the two directions' readings, which takes out the cradle's offset;
    the open drag is then taken from the shorted. Each speed's
    resistance is set from the winding's temperature with copper's
    coefficient, and the model is fitted by least squares, with
    intervals from the covariance and Student's t.

    Raises:
        ValueError: If a speed is not held both ways in both conditions.
    """
    by_key = {(p.shorted, p.command_rad_s): p for p in run.points}
    speeds = sorted({abs(p.command_rad_s) for p in run.points})
    speed, drag, open_drag, temp = [], [], [], []
    for v in speeds:
        try:
            o_fwd, o_rev = by_key[(False, v)], by_key[(False, -v)]
            s_fwd, s_rev = by_key[(True, v)], by_key[(True, -v)]
        except KeyError as error:
            raise ValueError(
                f"{v / rpm(1.0):g} rpm must be held both ways, open and"
                " shorted."
            ) from error
        opened = 0.5 * (o_rev.torque_nm - o_fwd.torque_nm)
        shorted = 0.5 * (s_rev.torque_nm - s_fwd.torque_nm)
        speed.append(0.5 * (s_fwd.speed_rad_s - s_rev.speed_rad_s))
        drag.append(shorted - opened)
        open_drag.append(opened)
        temp.append(0.5 * (s_fwd.temp_c + s_rev.temp_c))
    w, d, t = np.array(speed), np.array(drag), np.array(temp)
    if w.size < 3:
        raise ValueError("Choose at least three different speeds.")
    ratio = 1.0 + COPPER_COEFF_PER_K * (t - REFERENCE_C)
    p = run.pole_pairs
    spread = d - d.mean()
    total_ss = float(spread @ spread)

    # Reparameterize in tau_sq = tau^2 first so the Jacobian stays
    # non-singular at tau = 0 (audit F54). When tau_sq <= 0 or the
    # covariance is non-finite, fall back to a 1-parameter linear fit.
    def model_tau_sq(
        _: object, damping: float, tau_sq: float
    ) -> NDArray[np.float64]:
        denom = ratio * ratio + (p * w) ** 2 * tau_sq
        result: NDArray[np.float64] = damping * w * ratio / denom
        return result

    def model(_: object, damping: float, tau: float) -> NDArray[np.float64]:
        return drag_model(w, ratio, damping, tau, p)

    # Starting points only: the damping of a line through the drag
    # against speed, as at low speed, and a time constant of 2 ms, the
    # BotWheel's L/R in round numbers. The fit moves from both.
    damping_guess = float(np.sum(d * w * ratio) / np.sum((w * ratio) ** 2))
    tau_sq_ok = False
    tau_sq_val = math.nan
    damping_sq = math.nan
    cov_sq: NDArray[np.float64] | None = None
    try:
        params_sq, cov_sq = optimize.curve_fit(
            model_tau_sq, w, d, p0=(damping_guess, 2e-3**2)
        )
        damping_sq = float(params_sq[0])
        tau_sq_val = float(params_sq[1])
        tau_sq_ok = (
            damping_sq > 0.0
            and tau_sq_val > 0.0
            and bool(np.isfinite(cov_sq).all())
            and float(cov_sq[0, 0]) >= 0.0
            and float(cov_sq[1, 1]) >= 0.0
        )
    except RuntimeError, ValueError:
        tau_sq_ok = False

    if tau_sq_ok:
        fitted = False
        try:
            params, cov = optimize.curve_fit(
                model, w, d, p0=(damping_guess, 2e-3)
            )
            damping, tau = float(params[0]), abs(float(params[1]))
            if (
                damping > 0.0
                and tau > 0.0
                and np.isfinite(cov).all()
                and float(cov[0, 0]) >= 0.0
                and float(cov[1, 1]) >= 0.0
            ):
                t_95 = t95(w.size - 2)
                sd = np.sqrt(np.diag(cov))
                damping_ci95 = t_95 * float(sd[0])
                tau_ci95 = t_95 * float(sd[1])
                residual = d - drag_model(w, ratio, damping, tau, p)
                fitted = True
        except RuntimeError, ValueError:
            fitted = False
        if not fitted:
            assert cov_sq is not None
            damping = damping_sq
            tau = math.sqrt(tau_sq_val)
            t_95 = t95(w.size - 2)
            damping_ci95 = t_95 * math.sqrt(float(cov_sq[0, 0]))
            tau_ci95 = t_95 * math.sqrt(float(cov_sq[1, 1])) / (2.0 * tau)
            residual = d - drag_model(w, ratio, damping, tau, p)
    else:
        # 1-parameter linear fallback: drag = damping * w / ratio.
        x = w / ratio
        damping = float((x @ d) / (x @ x))
        residual = d - damping * x
        dof = w.size - 1
        variance = float(residual @ residual) / dof
        damping_ci95 = t95(dof) * math.sqrt(variance / float(x @ x))
        tau = math.nan
        tau_ci95 = math.nan

    fit_r2 = (
        1.0 - float(residual @ residual) / total_ss
        if total_ss > 0.0
        else math.nan
    )
    return ShortedDragResult(
        speed_rad_s=w,
        drag_nm=d,
        open_drag_nm=np.array(open_drag),
        temp_c=t,
        damping_nm_s_rad=damping,
        damping_ci95_nm_s_rad=damping_ci95,
        time_constant_s=tau,
        time_constant_ci95_s=tau_ci95,
        fit_r2=fit_r2,
        pole_pairs=p,
    )


def plot_drag(result: ShortedDragResult, path: Path) -> None:
    """Save the shorted drag with its fit, and the open drag."""
    r = result
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    speed_rpm = r.speed_rad_s / rpm(1.0)
    line = np.linspace(0.0, float(r.speed_rad_s.max()), 100)
    top.plot(speed_rpm, r.drag_nm, "o", color="C0", ms=5, label="Measured")
    if math.isfinite(r.time_constant_s):
        top.plot(
            line / rpm(1.0),
            drag_model(
                line,
                np.ones_like(line),
                r.damping_nm_s_rad,
                r.time_constant_s,
                r.pole_pairs,
            ),
            color="C1",
            lw=1.2,
            label=(
                f"Fit at 25 °C: {r.damping_nm_s_rad:.4f} N·m·s/rad,"
                f" L/R {1e3 * r.time_constant_s:.2f} ms"
            ),
        )
    top.plot(
        line / rpm(1.0),
        r.damping_nm_s_rad * line,
        color="0.5",
        lw=1.0,
        ls="--",
        label=f"Low-speed line: Km² ω, Km {r.km_nm_sqrt_w:.4f} N·m/√W",
    )
    top.set_xlabel("Speed [rpm]")
    top.set_ylabel("Drag, phases shorted [N·m]")
    top.set_title("Shorted-phase drag, open drag taken out")
    top.legend(loc="upper left")
    top.grid(alpha=0.3)

    bottom.plot(speed_rpm, r.open_drag_nm, "o-", color="C0", ms=4)
    bottom.set_xlabel("Speed [rpm]")
    bottom.set_ylabel("Drag, phases open [N·m]")
    bottom.set_title("Open-phase drag: friction and iron loss")
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
