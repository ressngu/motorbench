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
from scipy import stats

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TrialRow,
    VoltageSamples,
)
from motorbench.interfaces import DriveState, VoltageSeries
from motorbench.intervals import t95
from motorbench.motors import MotorValues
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

SPEED_CAP_RAD_S = 23.0
"""Fastest the shaft may turn in this test (decision 007).

At 23 rad/s the BotWheel's back-EMF peak is 25 V, below the lowest bus
voltage the safety layer allows (32 V), so the open phases never push
current through the drive's diodes.
"""

BACK_EMF_BUS_SHARE = 0.8
"""Share of the minimum bus voltage allowed for line-to-line peak
back-EMF (matches the BotWheel's 25.25 / 32 V margin; audit F55).
"""

BACK_EMF_SPEED_HEADROOM = 1.1
"""Headroom factor between the motor-scaled top test speed and the
back-EMF speed cap, matching the BotWheel's 200 rpm vs 23 rad/s cap
(audit F55).
"""


def back_emf_speed_cap(
    motor: MotorValues, min_bus_v: float | None = None
) -> float:
    """Return speed where peak line-to-line back-EMF hits 80% of bus.

    Bounds the open-circuit voltage below the minimum bus voltage so
    body diodes never conduct while the motor drive is off (audit F55).
    """
    bus_v = motor.min_bus_v if min_bus_v is None else min_bus_v
    return BACK_EMF_BUS_SHARE * bus_v / motor.ke_v_s_rad


MAX_HARMONIC = 40
"""Highest harmonic counted in the THD, if the sample rate allows.

Only harmonics below the Nyquist frequency, half the sample rate, can
be counted (Lecture 20, slide 14): with 1 kHz samples at 200 rpm (a
50 Hz fundamental), that is the 9th. Each trial says how far it got.
"""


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
    # The motor file's (decision 030; audit F2).
    pole_pairs: int = param(
        15,
        label="Pole pairs",
        low=1,
        high=50,
        motor=FromMotor("pole_pairs"),
    )
    state_period_s: float = 0.1
    seed: int = param(0, label="Trial order seed", low=0, high=999_999)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, there are
                fewer than three speeds, a speed is over the cap, or
                the recording cannot hold one electrical period at the
                slowest speed.
        """
        check_params(self)
        if len(set(self.speeds_rad_s)) < 3:
            raise ValueError("Choose at least three different speeds.")
        if min(self.speeds_rad_s) <= 0.0:
            raise ValueError("Give positive speeds: each is run both ways.")
        if max(self.speeds_rad_s) > SPEED_CAP_RAD_S:
            cap_rpm = SPEED_CAP_RAD_S / rpm(1.0)
            raise ValueError(
                f"Keep every speed at or below {cap_rpm:.0f} rpm, so the"
                " motor's voltage stays below the bus's."
            )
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
        top_harmonic: Highest harmonic the THD counts: the 40th, or
            the last below the Nyquist frequency.
    """

    commanded_rad_s: float
    speed_rad_s: float
    amplitude_v: float
    thd: float
    periods: int
    top_harmonic: int = MAX_HARMONIC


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
        thd: Mean THD of the trials that count to ``top_harmonic``.
            Faster trials count fewer harmonics, so only the fastest
            are averaged: each counts the same harmonics, and they
            have the most signal.
        top_harmonic: Highest harmonic every trial's THD counts.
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
    top_harmonic: int
    speed_rad_s: NDArray[np.float64]
    amplitude_v: NDArray[np.float64]
    trials: tuple[Trial, ...]


class BackEmfTest(
    TestWithSettings[list[Trial], BackEmfResult, BackEmfSettings]
):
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
        x_label="Speed (rpm)",
        y_label="Back-EMF peak, line to line (V)",
        x_scale=60.0 / (2.0 * math.pi),  # rad/s to rpm
    )
    configuration = Configuration.DRIVEN
    needs_voltage = True
    trace = "speed_rad_s"  # the motor's drive is off

    @classmethod
    def defaults(cls) -> BackEmfSettings:
        """Return the settings of decision 007's protocol."""
        return DEFAULT_SETTINGS

    @classmethod
    def for_motor(
        cls, motor: MotorValues | None, min_bus_v: float | None = None
    ) -> BackEmfSettings:
        """Return the protocol for a motor (decision 030; audit F55).

        Scales the eight test speeds down when ``0.8 * min_bus_v / ke``
        is below the default 200 rpm top speed so the open-circuit
        back-EMF never reaches the minimum bus voltage.
        """
        if motor is None:
            return DEFAULT_SETTINGS
        settings = for_motor(DEFAULT_SETTINGS, motor)
        cap_rad_s = min(SPEED_CAP_RAD_S, back_emf_speed_cap(motor, min_bus_v))
        if max(settings.speeds_rad_s) <= cap_rad_s:
            return settings
        top_rad_s = cap_rad_s / BACK_EMF_SPEED_HEADROOM
        min_period_rad_s = (
            1.05 * 2.0 * math.pi / (settings.pole_pairs * settings.record_s)
        )
        low_rad_s = max(top_rad_s / 8.0, min_period_rad_s)
        if low_rad_s < top_rad_s:
            speeds = tuple(
                low_rad_s + (top_rad_s - low_rad_s) * k / 7.0 for k in range(8)
            )
        else:
            speeds = tuple(top_rad_s * k / 8.0 for k in range(1, 9))
        return replace(settings, speeds_rad_s=speeds)

    def check_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> None:
        """Refuse speeds above motor speed or back-EMF bus bounds."""
        super().check_limits(limits, motor)
        max_speed = max(self.settings.speeds_rad_s)
        if max_speed > limits.max_speed_rad_s:
            raise ValueError(
                f"Back-EMF top speed ({max_speed / rpm(1.0):.0f} rpm) must be"
                f" at most {limits.max_speed_rad_s / rpm(1.0):.0f} rpm, the"
                " motor's speed limit."
            )
        if motor is not None:
            cap_rad_s = back_emf_speed_cap(motor, limits.min_bus_v)
            if max_speed > cap_rad_s:
                raise ValueError(
                    f"Back-EMF top speed ({max_speed / rpm(1.0):.0f} rpm)"
                    f" must be at most {cap_rad_s / rpm(1.0):.0f} rpm so the"
                    " line-to-line back-EMF stays within 80% of the"
                    f" {limits.min_bus_v:g} V minimum bus voltage."
                )

    def plan(self) -> list[float]:
        """Return every trial's speed, in a seeded random order."""
        s = self.settings
        speeds = [*s.speeds_rad_s, *(-v for v in s.speeds_rad_s)]
        rng = np.random.default_rng(s.seed)
        order = rng.permutation(np.repeat(speeds, s.trials))
        return [float(v) for v in order]

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        """Cap the shaft's speed (decision 007).

        The motor's drive stays off, so its readings are not checked:
        the absorber's guard the shaft. Never raises a slower
        absorber's own limit, and tightens to the motor's back-EMF
        voltage bound when motor values are given (audit F55).
        """
        cap_rad_s = min(limits.max_speed_rad_s, SPEED_CAP_RAD_S)
        if motor is not None:
            cap_rad_s = min(cap_rad_s, back_emf_speed_cap(motor))
        return replace(limits, max_speed_rad_s=cap_rad_s)

    def execute(self, rig: Rig, events: EventSink) -> list[Trial]:
        """Run every trial, then ramp back to a stop.

        The motor's drive is never enabled. Both drives are read every
        ``state_period_s``: the absorber's readings are what the safety
        layer checks, and the motor's encoder gives the speed. Every
        reading is sent out, ramps and settling included, so the run
        folder keeps them (decision 005).
        """
        if rig.absorber is None or rig.voltage is None:
            raise ValueError("Back-EMF needs the absorber and the voltage.")
        s = self.settings
        absorber = AbsorberSpeed(rig.absorber, rig, s.state_period_s, events)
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
        events.emit(DriveStates(tuple(absorber.ramp_to(0.0))))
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
            "thd_top_harmonic": float(result.top_harmonic),
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return Kt, Kv and the back-EMF constants, and the THD.

        Kv and Ke are proportional to ke_ll or its inverse, so they
        carry its relative interval.
        """
        ke = summary["ke_ll_v_s_rad"]
        relative = summary["ke_ci95_v_s_rad"] / ke
        return [
            DatasheetRow(
                "kt_nm_a",
                "Torque constant from back-EMF, (√3/2)·ke_ll",
                summary["kt_nm_a"],
                "N·m/A",
                summary["kt_ci95_nm_a"],
            ),
            DatasheetRow(
                "kv_rpm_v",
                "Speed constant, Kv",
                summary["kv_rpm_v"],
                "rpm/V",
                summary["kv_rpm_v"] * relative,
            ),
            DatasheetRow(
                "ke_ll_v_s_rad",
                "Back-EMF constant, line to line, ke_ll",
                ke,
                "V·s/rad",
                summary["ke_ci95_v_s_rad"],
            ),
            DatasheetRow(
                "ke_vrms_krpm",
                "Back-EMF constant, Ke",
                summary["ke_vrms_krpm"],
                "V rms/krpm",
                summary["ke_vrms_krpm"] * relative,
            ),
            DatasheetRow(
                "back_emf_thd",
                thd_label(summary.get("thd_top_harmonic")),
                100.0 * summary["thd"],
                "%",
            ),
        ]

    def headline(self, result: BackEmfResult) -> str:
        """Return ke_ll with its 95% interval, and Kt and Kv from it."""
        ke = with_interval(result.ke_ll_v_s_rad, result.ke_ci95_v_s_rad)
        return (
            f"ke = {ke} V·s/rad (95%), so Kt = {result.kt_nm_a:.4f} N·m/A,"
            f" Kv = {result.kv_rpm_v:.2f} rpm/V"
        )

    def plot(self, result: BackEmfResult, path: Path) -> None:
        """Save amplitude against speed, with the fitted line."""
        plot_back_emf(result, path)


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
    amplitude_v, thd, periods, top = fundamental(
        voltage, speed_rad_s, pole_pairs
    )
    return Trial(
        commanded_rad_s=commanded_rad_s,
        speed_rad_s=speed_rad_s,
        amplitude_v=amplitude_v,
        thd=thd,
        periods=periods,
        top_harmonic=top,
    )


def thd_label(top_harmonic: float | None) -> str:
    """Name the THD row, with how far it counted if the run says."""
    if top_harmonic is None:
        return "Back-EMF distortion (THD)"
    return f"Back-EMF distortion (THD to harmonic {top_harmonic:.0f})"


def fundamental(
    voltage: VoltageSeries, speed_rad_s: float, pole_pairs: int
) -> tuple[float, float, int, int]:
    """Return the fundamental's peak, THD, periods and top harmonic.

    Power analyzers lock their FFT to the fundamental so that it holds
    whole cycles (Yokogawa). Here the encoder's speed gives the
    electrical frequency, and the record is trimmed to the latest
    whole number of periods: whole mechanical revolutions when it
    holds at least one, so every pole pair counts equally. The
    fundamental then falls exactly on an FFT bin, and each harmonic on
    a multiple of it. The THD counts harmonics up to the 40th, but
    only those below the Nyquist frequency: above it, a harmonic's bin
    does not exist, and at it, the bin depends on the samples' phase.

    Raises:
        ValueError: If the record is shorter than one period, or too
            slowly sampled to hold its second harmonic.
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
    # Harmonic h is below Nyquist if 2 * h * periods < samples.
    top = min(MAX_HARMONIC, (samples - 1) // (2 * periods))
    if top < 2:
        raise ValueError(
            "The voltage is sampled too slowly for its second harmonic."
            " Sample at more than four times the electrical frequency"
            " or reduce the speed."
        )
    spectrum = np.abs(np.fft.rfft(voltage.voltage_v[-samples:]))
    harmonics = spectrum[2 * periods : (top + 1) * periods : periods]
    amplitude_v = 2.0 * float(spectrum[periods]) / samples
    thd = float(np.sqrt(np.sum(harmonics**2))) / float(spectrum[periods])
    return amplitude_v, thd, periods, top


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
    t_95 = t95(len(commands) - 2)
    top = min(t.top_harmonic for t in trials)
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
        thd=float(np.mean([t.thd for t in trials if t.top_harmonic == top])),
        top_harmonic=top,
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
    ke = with_interval(result.ke_ll_v_s_rad, result.ke_ci95_v_s_rad)
    ax.plot(
        ends,
        result.ke_ll_v_s_rad * ends + result.intercept_v,
        color="C1",
        label=f"ke = {ke} V·s/rad (95%), R² = {result.r_squared:.5f}",
    )
    ax.set_xlabel("Speed [rad/s]")
    ax.set_ylabel("Back-EMF peak, line to line [V]")
    ax.set_title("Back-EMF constant (no-load test)")
    ax.grid(alpha=0.3)
    # Below the line, clear of it and of the points (audit F57).
    ax.legend(loc="lower right", fontsize="small")
    fig.savefig(path, dpi=150)
