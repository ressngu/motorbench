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

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Self

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import optimize, stats

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState, ShortPhases, TorqueSeries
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

STATE_PERIOD_S = 0.01
"""Time between speed commands and readings of both drives."""

TARE_WAIT_S = 1.0
"""Time to collect torque samples, both drives off, before taring."""

SPEED_CAP_RAD_S = 7.0
"""The absorber's speed limit: 67 rpm, just above the highest speed.

At 60 rpm the shorted current reaches the BotWheel's continuous 5 A,
which the winding carries indefinitely. The motor's drive is off, and
its current flows in the short, not the drive, so the safety layer
can't see it; capping the speed caps it (decision 021).
"""


@dataclass(frozen=True)
class ShortedDragSettings:
    """Test settings. The defaults follow decision 021.

    Attributes:
        low_speed_rpm: The lowest speed, held both ways.
        high_speed_rpm: The highest. At 60 rpm the BotWheel's shorted
            current reaches its continuous 5 A.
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
        60.0, label="Highest speed", unit="rpm", low=5.0, high=60.0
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
    # ODrive's published BotWheel value (decision 009).
    pole_pairs: int = param(15, label="Pole pairs", low=1, high=50)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                highest speed is below the lowest.
        """
        check_params(self)
        if self.high_speed_rpm < self.low_speed_rpm:
            raise ValueError("The highest speed must not be below the lowest.")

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
        return math.sqrt(self.damping_nm_s_rad)

    @property
    def km_ci95_nm_sqrt_w(self) -> float:
        """Its 95% half-width: half the damping's, relative."""
        relative = self.damping_ci95_nm_s_rad / self.damping_nm_s_rad
        return 0.5 * relative * self.km_nm_sqrt_w

    @property
    def peak_speed_rad_s(self) -> float:
        """Where the model's drag peaks, at 25 °C: w_e = R/L."""
        return 1.0 / (self.pole_pairs * self.time_constant_s)

    @property
    def peak_drag_nm(self) -> float:
        """The model's peak drag at 25 °C, extrapolated."""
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


class ShortedDragTest(TestProcedure[ShortedDragRun, ShortedDragResult]):
    """Measure the drag of shorted phases, and Km and L/R from it."""

    name = "shorted_drag"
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

    def __init__(
        self, settings: ShortedDragSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 021's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 021's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def absorber_safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Cap the shaft's speed, which caps the shorted current.

        The motor's drive stays off, so its readings aren't checked:
        the absorber's guard the shaft (decision 007).
        """
        return replace(limits, max_speed_rad_s=SPEED_CAP_RAD_S)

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
        rig.clock.wait(TARE_WAIT_S)
        rig.torque.tare()
        absorber = AbsorberSpeed(rig.absorber, rig, STATE_PERIOD_S, events)
        points: list[DragPoint] = []
        for shorted in (False, True):
            if shorted:
                operator.carry_out(ShortPhases(shorted=True))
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
        """Return the damping, Km, L/R, the fit and the largest drag."""
        r = result
        largest = int(np.argmax(r.drag_nm))
        return {
            "damping_nm_s_rad": r.damping_nm_s_rad,
            "damping_ci95_nm_s_rad": r.damping_ci95_nm_s_rad,
            "km_nm_sqrt_w": r.km_nm_sqrt_w,
            "km_ci95_nm_sqrt_w": r.km_ci95_nm_sqrt_w,
            "time_constant_ms": 1e3 * r.time_constant_s,
            "time_constant_ci95_ms": 1e3 * r.time_constant_ci95_s,
            "fit_r2": r.fit_r2,
            "largest_drag_nm": float(r.drag_nm[largest]),
            "largest_drag_speed_rpm": float(r.speed_rad_s[largest]) / rpm(1.0),
            "peak_drag_nm": r.peak_drag_nm,
            "peak_drag_speed_rpm": r.peak_speed_rad_s / rpm(1.0),
            "temp_range_c": float(r.temp_c.max() - r.temp_c.min()),
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the shorted damping and L/R; Km goes with Kt's."""
        return [
            DatasheetRow(
                "shorted_damping_nm_s_rad",
                "Drag per speed with the phases shorted (low speed, 25 °C)",
                summary["damping_nm_s_rad"],
                "N·m·s/rad",
                summary["damping_ci95_nm_s_rad"],
                from_cradle=True,
            ),
            DatasheetRow(
                "electrical_time_constant_ms",
                "Electrical time constant L/R (from the shorted drag, 25 °C)",
                summary["time_constant_ms"],
                "ms",
                summary["time_constant_ci95_ms"],
            ),
        ]

    def headline(self, result: ShortedDragResult) -> str:
        """Return the damping, Km and L/R."""
        r = result
        damping = with_interval(r.damping_nm_s_rad, r.damping_ci95_nm_s_rad)
        tau = with_interval(
            1e3 * r.time_constant_s, 1e3 * r.time_constant_ci95_s
        )
        return (
            f"Shorted damping {damping} N·m·s/rad, so Km"
            f" {r.km_nm_sqrt_w:.4f} N·m/√W; L/R {tau} ms (25 °C, 95%)"
        )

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
        ValueError: If a speed isn't held both ways in both conditions.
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
    ratio = 1.0 + COPPER_COEFF_PER_K * (t - 25.0)
    p = run.pole_pairs

    def model(_: object, damping: float, tau: float) -> NDArray[np.float64]:
        return drag_model(w, ratio, damping, tau, p)

    guess = (float(np.sum(d * w * ratio) / np.sum((w * ratio) ** 2)), 2e-3)
    params, cov = optimize.curve_fit(model, w, d, p0=guess)
    damping, tau = float(params[0]), abs(float(params[1]))
    residual = d - drag_model(w, ratio, damping, tau, p)
    spread = d - d.mean()
    t_95 = float(stats.t.ppf(0.975, w.size - 2))
    sd = np.sqrt(np.diag(cov))
    return ShortedDragResult(
        speed_rad_s=w,
        drag_nm=d,
        open_drag_nm=np.array(open_drag),
        temp_c=t,
        damping_nm_s_rad=damping,
        damping_ci95_nm_s_rad=t_95 * float(sd[0]),
        time_constant_s=tau,
        time_constant_ci95_s=t_95 * float(sd[1]),
        fit_r2=1.0 - float(residual @ residual) / float(spread @ spread),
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
