"""Back-EMF test: the conventional no-load test (decision 007).

The absorber spins the motor at constant speed while the motor's
drive stays off, so its phases are open and their voltage is the
back-EMF alone (Bojoi & Armando). Each trial ramps to a speed, waits
for it to settle, then records the line-to-line voltage V_AB and the
encoder. The fundamental's amplitude comes from an FFT over a whole
number of electrical periods, as power analyzers measure it, and a
straight-line fit of amplitude against speed gives ke_ll. Kt follows
as (sqrt(3) / 2) * ke_ll, a check on the torque-constant test that
shares none of its sensors.

As in the torque-constant test, the trials run in a random order and
the fit comes with a 95% confidence interval.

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
from scipy import stats

from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TrialRow,
    VoltageSamples,
)
from motorbench.interfaces import DriveState, MotorDrive, VoltageSeries
from motorbench.params import (
    ParamField,
    check_params,
    param,
    param_fields,
    with_params,
)
from motorbench.procedure import Configuration, LivePlot, Rig, TestProcedure
from motorbench.safety import SafetyLimits

SPEED_CAP_RAD_S = 23.0
"""Fastest the shaft may turn in this test (decision 007).

At 23 rad/s the BotWheel's back-EMF peak is 25 V, below the lowest bus
voltage the safety layer allows (32 V), so the open phases never push
current through the drive's diodes.
"""

RAMP_RAD_S2 = 20.0
"""How fast speed commands change.

A step to 200 rpm overshoots by 10% in the simulator, past the speed
cap, for only 15 ms: readings every 0.1 s miss it. Ramping at 20 rad/s²
keeps the overshoot under 1%.
"""

MAX_HARMONIC = 40
"""Highest harmonic counted in the THD."""


def rpm(speed_rpm: float) -> float:
    """Convert rpm to rad/s."""
    return speed_rpm * 2.0 * math.pi / 60.0


@dataclass(frozen=True)
class BackEmfSettings:
    """Test settings. The defaults follow decision 007.

    The window shows the fields declared with ``param()``; the speeds,
    the motor's pole pairs and the period between readings stay as the
    protocol sets them.

    Attributes:
        speeds_rad_s: Speeds to test, each in both directions: 25 to
            200 rpm in 25 rpm steps (the rig plan's test B3).
        trials: Trials at each speed and direction.
        settle_s: Time to wait at each speed before recording.
        record_s: Time recorded at each speed.
        pole_pairs: The motor's pole pairs, for the electrical
            frequency. The default is the BotWheel's.
        state_period_s: Time between drive readings, and between speed
            commands while ramping.
        seed: Seed for the random trial order.
    """

    speeds_rad_s: tuple[float, ...] = tuple(
        rpm(float(s)) for s in range(25, 201, 25)
    )
    # Decision 007 uses 3; more give a quieter average.
    trials: int = param(3, label="Trials at each speed", low=1, high=10)
    # Decision 007 waits 2 s after each ramp.
    settle_s: float = param(
        2.0, label="Settling time", unit="s", low=0.5, high=10.0
    )
    # 3 s holds one whole revolution at 25 rpm (2.4 s), so every pole
    # pair counts equally.
    record_s: float = param(
        3.0, label="Recording time", unit="s", low=0.5, high=30.0
    )
    pole_pairs: int = 15
    state_period_s: float = 0.1
    seed: int = param(0, label="Trial order seed", low=0, high=999_999)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, there are
                fewer than three speeds, a speed is over the cap, or
                the recording can't hold one electrical period at the
                slowest speed.
        """
        check_params(self)
        if len(set(self.speeds_rad_s)) < 3:
            raise ValueError("need at least three different speeds")
        if min(self.speeds_rad_s) <= 0.0:
            raise ValueError("speeds must be positive; both ways are run")
        if max(self.speeds_rad_s) > SPEED_CAP_RAD_S:
            raise ValueError(f"a speed is over {SPEED_CAP_RAD_S:g} rad/s")
        slowest_hz = self.pole_pairs * min(self.speeds_rad_s) / (2 * math.pi)
        if self.record_s * slowest_hz < 1.0:
            raise ValueError(
                "Recording time must hold one electrical period at the"
                " slowest speed."
            )


DEFAULT_SETTINGS = BackEmfSettings()
"""Decision 007's protocol."""


@dataclass(frozen=True)
class Trial:
    """Results from one trial.

    Attributes:
        commanded_rad_s: The speed asked for; negative is reverse.
        speed_rad_s: Mean speed over the recording, from the encoder.
        amplitude_v: Peak of V_AB's fundamental.
        thd: Total harmonic distortion: the harmonics' RMS over the
            fundamental's.
        periods: Electrical periods in the analysed window.
    """

    commanded_rad_s: float
    speed_rad_s: float
    amplitude_v: float
    thd: float
    periods: int


@dataclass(frozen=True, eq=False)
class BackEmfResult:
    """The fitted back-EMF constant, what follows from it, and its data.

    Attributes:
        ke_ll_v_s_rad: Line-to-line back-EMF peak per mechanical rad/s:
            the slope of the fitted line.
        ke_ci95_v_s_rad: Half-width of its 95% confidence interval.
        intercept_v: Amplitude at zero speed. Near zero; a large one
            points to a probe offset or gain error.
        r_squared: How well the line fits, from 0 to 1.
        ke_forward_v_s_rad: Slope from the forward speeds alone.
        ke_reverse_v_s_rad: Slope from the reverse speeds alone.
        kv_rpm_v: Speed per volt: 60 / (2 pi ke_ll).
        ke_vrms_krpm: Line-to-line RMS volts per 1000 rpm, as on
            datasheets.
        kt_nm_a: Torque constant, (sqrt(3) / 2) * ke_ll (decision 007).
        kt_ci95_nm_a: Half-width of its 95% confidence interval.
        thd: Mean THD over the trials.
        speed_rad_s: Mean speed at each speed and direction.
        amplitude_v: Mean amplitude at each speed and direction.
        trials: Every trial, in the order they ran.
    """

    ke_ll_v_s_rad: float
    ke_ci95_v_s_rad: float
    intercept_v: float
    r_squared: float
    ke_forward_v_s_rad: float
    ke_reverse_v_s_rad: float
    kv_rpm_v: float
    ke_vrms_krpm: float
    kt_nm_a: float
    kt_ci95_nm_a: float
    thd: float
    speed_rad_s: NDArray[np.float64]
    amplitude_v: NDArray[np.float64]
    trials: tuple[Trial, ...]


class BackEmfTest(TestProcedure[list[Trial], BackEmfResult]):
    """Measure ke_ll as the absorber spins the motor (decision 007)."""

    name = "back_emf"
    title = "Back-EMF constant"
    method = (
        "Absorber spins the motor with its phases open, 25 to 200 rpm both"
        " ways; V_AB fundamental against speed (no-load test, Bojoi &"
        " Armando)"
    )
    live_plot = LivePlot(
        x="speed_rad_s",
        y="amplitude_v",
        x_label="Speed (rad/s)",
        y_label="Back-EMF peak, line to line (V)",
    )
    configuration = Configuration.DRIVEN
    needs_voltage = True

    def __init__(self, settings: BackEmfSettings = DEFAULT_SETTINGS) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 007's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 007's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values; the rest default."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def plan(self) -> list[float]:
        """Return every trial's speed, in a seeded random order."""
        s = self.settings
        speeds = [*s.speeds_rad_s, *(-v for v in s.speeds_rad_s)]
        rng = np.random.default_rng(s.seed)
        order = rng.permutation(np.repeat(speeds, s.trials))
        return [float(v) for v in order]

    def absorber_safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Cap the shaft's speed (decision 007).

        The motor's drive stays off, so its readings aren't checked:
        the absorber's guard the shaft.
        """
        return replace(limits, max_speed_rad_s=SPEED_CAP_RAD_S)

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def execute(self, rig: Rig, events: EventSink) -> list[Trial]:
        """Run every trial, then ramp back to a stop.

        The motor's drive is never enabled. Both drives are read every
        ``state_period_s``: the absorber's readings are what the safety
        layer checks, and the motor's encoder gives the speed. Every
        reading of a trial is sent out, ramp and settling included, so
        the run folder keeps them (decision 005).
        """
        if rig.absorber is None or rig.voltage is None:
            raise ValueError("Back-EMF needs the absorber and the voltage.")
        s = self.settings
        absorber = AbsorberSpeed(rig.absorber, rig, s.state_period_s)
        absorber.drive.enable()
        plan = self.plan()
        trials = []
        for number, speed_rad_s in enumerate(plan, start=1):
            states = absorber.ramp_to(speed_rad_s)
            states += absorber.hold(s.settle_s)
            start_s = rig.clock.now_s()
            recorded = absorber.hold(s.record_s)
            voltage = rig.voltage.read_block(s.record_s)
            events.emit(VoltageSamples(voltage))
            events.emit(DriveStates((*states, *recorded)))
            trial = measure_trial(speed_rad_s, recorded, voltage, s.pole_pairs)
            trials.append(trial)
            events.emit(TrialRow({"start_s": start_s, **asdict(trial)}))
            events.emit(
                Progress(
                    number,
                    len(plan),
                    f"Trial at {speed_rad_s * 60 / (2 * math.pi):+.0f} rpm"
                    " done",
                )
            )
        absorber.ramp_to(0.0)
        return trials

    def analyze(self, data: list[Trial]) -> BackEmfResult:
        """Fit ke_ll to the trials."""
        return fit_back_emf(data)

    def summary(self, result: BackEmfResult) -> dict[str, float]:
        """Return ke_ll and what follows from it."""
        return {
            "ke_ll_v_s_rad": result.ke_ll_v_s_rad,
            "ke_ci95_v_s_rad": result.ke_ci95_v_s_rad,
            "intercept_v": result.intercept_v,
            "r_squared": result.r_squared,
            "ke_forward_v_s_rad": result.ke_forward_v_s_rad,
            "ke_reverse_v_s_rad": result.ke_reverse_v_s_rad,
            "kv_rpm_v": result.kv_rpm_v,
            "ke_vrms_krpm": result.ke_vrms_krpm,
            "kt_nm_a": result.kt_nm_a,
            "kt_ci95_nm_a": result.kt_ci95_nm_a,
            "thd": result.thd,
        }

    def headline(self, result: BackEmfResult) -> str:
        """Return ke_ll with its 95% interval, and Kt and Kv from it."""
        return (
            f"ke = {result.ke_ll_v_s_rad:.4f} ± {result.ke_ci95_v_s_rad:.4f}"
            f" V·s/rad (95%), so Kt = {result.kt_nm_a:.4f} N·m/A,"
            f" Kv = {result.kv_rpm_v:.2f} rpm/V"
        )

    def plot(self, result: BackEmfResult, path: Path) -> None:
        """Save amplitude against speed, with the fitted line."""
        plot_back_emf(result, path)


class AbsorberSpeed:
    """The absorber's speed, changed in ramps and read on a period."""

    def __init__(self, drive: MotorDrive, rig: Rig, period_s: float) -> None:
        """Take charge of the absorber's drive.

        Args:
            drive: The absorber's drive.
            rig: The rig, for its clock and the motor's drive.
            period_s: Time between commands and readings.
        """
        self.drive = drive
        self._rig = rig
        self._period_s = period_s
        self._command_rad_s = 0.0

    def ramp_to(self, speed_rad_s: float) -> list[DriveState]:
        """Ramp the command to a speed; return the motor's readings."""
        step = RAMP_RAD_S2 * self._period_s
        states = []
        while self._command_rad_s != speed_rad_s:
            change = speed_rad_s - self._command_rad_s
            if abs(change) <= step:
                self._command_rad_s = speed_rad_s  # exactly, to stop
            else:
                self._command_rad_s += math.copysign(step, change)
            self.drive.set_velocity(self._command_rad_s)
            states += self.hold(self._period_s)
        return states

    def hold(self, duration_s: float) -> list[DriveState]:
        """Wait, reading both drives each period; return the motor's."""
        states = []
        for _ in range(round(duration_s / self._period_s)):
            self._rig.clock.wait(self._period_s)
            self.drive.read_state()
            states.append(self._rig.drive.read_state())
        return states


def measure_trial(
    commanded_rad_s: float,
    states: Sequence[DriveState],
    voltage: VoltageSeries,
    pole_pairs: int,
) -> Trial:
    """Turn one trial's readings into its speed and amplitude.

    The speed is the encoder's travel over the recording, more precise
    than averaging speed estimates. That speed sets the electrical
    frequency for the FFT.
    """
    first, last = states[0], states[-1]
    speed_rad_s = (last.angle_rad - first.angle_rad) / (last.t_s - first.t_s)
    amplitude_v, thd, periods = fundamental(voltage, speed_rad_s, pole_pairs)
    return Trial(
        commanded_rad_s=commanded_rad_s,
        speed_rad_s=speed_rad_s,
        amplitude_v=amplitude_v,
        thd=thd,
        periods=periods,
    )


def fundamental(
    voltage: VoltageSeries, speed_rad_s: float, pole_pairs: int
) -> tuple[float, float, int]:
    """Return the fundamental's peak, the THD and the periods used.

    Power analyzers lock their FFT to the fundamental so that it holds
    whole cycles (Yokogawa). Here the encoder's speed gives the
    electrical frequency, and the record is trimmed to the latest
    whole number of periods: whole mechanical revolutions when it
    holds at least one, so every pole pair counts equally. The
    fundamental then falls exactly on an FFT bin, and each harmonic on
    a multiple of it.

    Raises:
        ValueError: If the record is shorter than one period.
    """
    t_s = voltage.t_s
    dt_s = float(t_s[-1] - t_s[0]) / (t_s.size - 1)
    duration_s = t_s.size * dt_s
    turns_per_s = abs(speed_rad_s) / (2.0 * math.pi)
    revolutions = math.floor(duration_s * turns_per_s)
    if revolutions >= 1:
        periods = revolutions * pole_pairs
    else:
        periods = math.floor(duration_s * turns_per_s * pole_pairs)
    if periods < 1:
        raise ValueError("the record is shorter than one electrical period")
    samples = round(periods / (turns_per_s * pole_pairs * dt_s))
    spectrum = np.abs(np.fft.rfft(voltage.voltage_v[-samples:]))
    harmonics = spectrum[2 * periods : (MAX_HARMONIC + 1) * periods : periods]
    amplitude_v = 2.0 * float(spectrum[periods]) / samples
    thd = float(np.sqrt(np.sum(harmonics**2))) / float(spectrum[periods])
    return amplitude_v, thd, periods


def fit_back_emf(trials: Sequence[Trial]) -> BackEmfResult:
    """Average the trials at each speed and direction, then fit lines.

    One line through every average gives ke_ll; one through each
    direction's checks they agree. The 95% interval uses Student's t
    with n - 2 degrees of freedom, where n is the number of averages.
    """
    commands = sorted({t.commanded_rad_s for t in trials})
    speed_rad_s = np.array(
        [
            np.mean(
                [abs(t.speed_rad_s) for t in trials if t.commanded_rad_s == c]
            )
            for c in commands
        ]
    )
    amplitude_v = np.array(
        [
            np.mean([t.amplitude_v for t in trials if t.commanded_rad_s == c])
            for c in commands
        ]
    )
    fit = stats.linregress(speed_rad_s, amplitude_v)
    t_95 = float(stats.t.ppf(0.975, len(commands) - 2))
    forward = np.array(commands) > 0.0
    ke = float(fit.slope)
    ke_ci95 = t_95 * float(fit.stderr)
    return BackEmfResult(
        ke_ll_v_s_rad=ke,
        ke_ci95_v_s_rad=ke_ci95,
        intercept_v=float(fit.intercept),
        r_squared=float(fit.rvalue) ** 2,
        ke_forward_v_s_rad=float(
            stats.linregress(speed_rad_s[forward], amplitude_v[forward]).slope
        ),
        ke_reverse_v_s_rad=float(
            stats.linregress(
                speed_rad_s[~forward], amplitude_v[~forward]
            ).slope
        ),
        kv_rpm_v=60.0 / (2.0 * math.pi * ke),
        ke_vrms_krpm=ke * rpm(1000.0) / math.sqrt(2.0),
        kt_nm_a=math.sqrt(3.0) / 2.0 * ke,
        kt_ci95_nm_a=math.sqrt(3.0) / 2.0 * ke_ci95,
        thd=float(np.mean([t.thd for t in trials])),
        speed_rad_s=speed_rad_s,
        amplitude_v=amplitude_v,
        trials=tuple(trials),
    )


def plot_back_emf(result: BackEmfResult, path: Path) -> None:
    """Save a plot of amplitude against speed, with the fitted line."""
    fig = Figure(figsize=(6.4, 4.2), layout="constrained")
    ax = fig.subplots()
    ax.plot(
        [abs(t.speed_rad_s) for t in result.trials],
        [t.amplitude_v for t in result.trials],
        "o",
        color="0.65",
        ms=3,
        label="Each trial",
    )
    commands = sorted({t.commanded_rad_s for t in result.trials})
    forward = np.array(commands) > 0.0
    for mask, marker, label in (
        (forward, "o", "Forward average"),
        (~forward, "^", "Reverse average"),
    ):
        ax.plot(
            result.speed_rad_s[mask],
            result.amplitude_v[mask],
            marker,
            color="C0",
            mfc="none" if marker == "^" else "C0",
            label=label,
        )
    ends = np.array([0.0, result.speed_rad_s.max()])
    ax.plot(
        ends,
        result.ke_ll_v_s_rad * ends + result.intercept_v,
        color="C1",
        label=(
            f"ke = {result.ke_ll_v_s_rad:.4f} ±"
            f" {result.ke_ci95_v_s_rad:.4f} V·s/rad (95%),"
            f" R² = {result.r_squared:.5f}"
        ),
    )
    ax.set_xlabel("Speed [rad/s]")
    ax.set_ylabel("Back-EMF peak, line to line [V]")
    ax.set_title("Back-EMF constant (no-load test)")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.savefig(path, dpi=150)
