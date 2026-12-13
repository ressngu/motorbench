"""Cogging test: torque against angle at very low speed (decision 008).

The absorber turns the motor slowly while the motor's drive stays off,
so the cradle reads only what the stator does to the rotor without
current: cogging, plus bearing friction and iron hysteresis (drag).
Each pass records whole revolutions in one direction, and each trial
is a forward pass then a reverse pass.

Cogging depends on the angle but not on the direction, while drag
reverses with the direction. So the average of the two directions is
the cogging, and half their difference is the drag (Leitner et al.,
2020; Piccoli & Yim, 2016). The torque is averaged in narrow angle
bins, using the shaft encoder that the hub reads with the cradle; that
also averages the noise over every revolution and trial. An FFT over
one revolution gives the order spectrum, whose strongest order should
be the least common multiple of the slots and poles (Zhu & Howe,
2000). Orders the cradle cannot follow at the test speed are dropped
before the peak-to-peak value is taken, IEEE Std 1812's measure of
cogging.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    AngleSamples,
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import AngleSeries, ShaftEncoder, TorqueSeries
from motorbench.intervals import mean_ci
from motorbench.motors import MotorValues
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
from motorbench.rounding import with_interval
from motorbench.safety import SafetyLimits

ANGLE_BINS = 8192
"""Angle bins per revolution.

At order 270 a bin spans a thirtieth of a cogging period, so averaging
within it loses under 0.2% of the amplitude. Every bin needs samples
from every pass: the encoder needs at least this many counts per
revolution and, at 1 kHz, the speed must stay under about 5 rpm.
"""

BIN_SLACK = 1e-6
"""Slack when placing an angle in its bin, in bins.

An encoder reads whole counts, which can fall exactly on a bin's
edge, and rounding can then put a count in the bin below. A millionth
of a bin of slack stops that without moving any other sample.
"""

SPEED_CAP_RAD_S = 1.0
"""Fastest the shaft may turn in this test.

About twice the fastest setting (5 rpm), so a wrong command trips the
absorber's limit at once.
"""

CHUNK_S = 1.0
"""Time between reads of the sensors' buffers while a pass records."""

READ_MARGIN_S = 0.1
"""Extra time read from each buffer, so no sample falls between reads.

Samples that were already read are dropped by their timestamps.
"""

TIMEOUT_FACTOR = 2.0
"""How many times its expected length a pass may take.

Beyond that the shaft is not keeping up with the absorber, which points
to a slipping coupling.
"""


@dataclass(frozen=True)
class CoggingSettings:
    """Test settings. The defaults follow decision 008.

    Attributes:
        speed_rpm: Shaft speed, the same both ways.
        revolutions: Whole revolutions recorded in each pass.
        trials: Trials, each a forward then a reverse pass.
        settle_s: Time to wait at speed before recording.
        band_hz: Highest frequency the cradle follows faithfully: a
            fifth of its natural frequency, from its resonance test
            (A2). Orders above it at the test speed are dropped.
        state_period_s: Time between drive readings, and between speed
            commands while ramping.
    """

    # 1 rpm keeps order 540, twice the BotWheel's expected cogging
    # order, under the cradle's 10 Hz (decision 008).
    speed_rpm: float = param(1.0, label="Speed", unit="rpm", low=0.5, high=5.0)
    # IEEE Std 1812 measures cogging over one revolution.
    revolutions: int = param(1, label="Revolutions each way", low=1, high=5)
    # Two or more, for a confidence interval.
    trials: int = param(3, label="Trials", low=2, high=10)
    settle_s: float = param(
        2.0, label="Settling time", unit="s", low=0.5, high=10.0
    )
    # The rig plan's estimate, until the resonance test measures it.
    band_hz: float = param(
        10.0, label="Cradle bandwidth", unit="Hz", low=1.0, high=100.0
    )
    state_period_s: float = 0.1

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)

    @property
    def max_order(self) -> int:
        """Highest order kept: the cradle's band at this speed.

        No higher than the angle bins can resolve.
        """
        order = math.floor(self.band_hz * 60.0 / self.speed_rpm)
        return min(order, ANGLE_BINS // 2 - 1)


DEFAULT_SETTINGS = CoggingSettings()
"""Decision 008's protocol."""


@dataclass(frozen=True, eq=False)
class Pass:
    """One pass: whole revolutions in one direction.

    Attributes:
        trial: Which trial, counting from 1.
        direction: 1 forward, -1 reverse.
        torque: The cradle's samples.
        angle: The shaft encoder's samples, taken at the same instants
            by the hub.
    """

    trial: int
    direction: int
    torque: TorqueSeries
    angle: AngleSeries


@dataclass(frozen=True, eq=False)
class CoggingResult:
    """The cogging profile and its orders, and the drag.

    Attributes:
        angle_deg: Centre of each angle bin.
        cogging_nm: Cogging at each angle: the average of the two
            directions, without its offset, up to ``max_order``.
        forward_nm: Torque turning forward, averaged over the trials,
            up to ``max_order``.
        reverse_nm: The same, turning in reverse.
        orders: Orders 1 to ``max_order``.
        amplitude_nm: Cogging amplitude (peak) at each order.
        peak_to_peak_nm: Largest minus smallest cogging over the
            revolution (IEEE Std 1812).
        dominant_order: The order with the largest amplitude.
        dominant_amplitude_nm: Its amplitude.
        dominant_ci95_nm: Half-width of the 95% confidence interval on
            that amplitude, from the trials.
        drag_nm: Half the reverse torque minus the forward torque,
            averaged over the revolution: bearing friction and iron
            hysteresis at the test speed. Positive when it opposes the
            motion.
        offset_nm: Mean of the two directions. Cogging averages to
            zero over a revolution, so this is the reading's offset.
        max_order: Highest order kept.
        above_band_order: The largest order above ``max_order``.
        above_band_nm: Its amplitude. If it beats the dominant order,
            the cogging lies above the cradle's band at this speed,
            and the test should run slower.
        speed_rpm: Mean speed of the passes, from the encoder.
        speed_ripple_rad_s: The shaft speed's ripple at the dominant
            order, averaged over the two directions like the torque:
            its part in phase with the cogging. Viscous drag on it
            reads as cogging less b times it (audit F12).
        speed_ripple_ci95_rad_s: Half-width of its 95% interval, from
            the trials.
        speed_ripple_quadrature_rad_s: Its part a quarter period out
            of phase.
    """

    angle_deg: NDArray[np.float64]
    cogging_nm: NDArray[np.float64]
    forward_nm: NDArray[np.float64]
    reverse_nm: NDArray[np.float64]
    orders: NDArray[np.int64]
    amplitude_nm: NDArray[np.float64]
    peak_to_peak_nm: float
    dominant_order: int
    dominant_amplitude_nm: float
    dominant_ci95_nm: float
    drag_nm: float
    offset_nm: float
    max_order: int
    above_band_order: int
    above_band_nm: float
    speed_rpm: float
    speed_ripple_rad_s: float
    speed_ripple_ci95_rad_s: float
    speed_ripple_quadrature_rad_s: float


class CoggingTest(
    TestWithSettings[list[Pass], CoggingResult, CoggingSettings]
):
    """Measure cogging and drag as the absorber turns the motor."""

    name = "cogging"
    needs_torque = True
    title = "Cogging torque"
    method = (
        "Absorber turns the motor at 1 rpm with its phases open, one"
        " revolution each way; the average is cogging, half the"
        " difference is drag (Leitner et al.; IEEE 1812)"
    )
    live_plot = LivePlot(
        x="pass",
        y="ripple_nm",
        x_label="Pass",
        y_label="Torque ripple, peak to peak (N·m)",
    )
    configuration = Configuration.DRIVEN
    needs_encoder = True
    calibrated_cradle = True
    trace = "speed_rad_s"  # the motor's drive is off

    @classmethod
    def defaults(cls) -> CoggingSettings:
        """Return the settings of decision 008's protocol."""
        return DEFAULT_SETTINGS

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        """Cap the shaft's speed near the test's.

        The motor's drive stays off, so its readings are not checked:
        the absorber's guard the shaft (decision 007). Never raises a
        slower absorber's own speed limit (audit F55).
        """
        return replace(
            limits,
            max_speed_rad_s=min(limits.max_speed_rad_s, SPEED_CAP_RAD_S),
        )

    def settings_dict(self) -> dict[str, object]:
        """Return the settings and what follows from them."""
        return {
            **super().settings_dict(),
            "max_order": self.settings.max_order,
            "angle_bins": ANGLE_BINS,
        }

    def execute(self, rig: Rig, events: EventSink) -> list[Pass]:
        """Run every pass, then ramp back to a stop.

        The cradle is tared with both drives off before enabling the
        absorber so calibrated readings obey the tared contract
        (decision 019; audit F53). The motor's drive is never enabled.
        Both drives are read every ``state_period_s`` throughout, so
        the safety layer always has fresh readings, and every reading
        is sent out (decision 005).
        """
        if rig.absorber is None or rig.encoder is None:
            raise ValueError("Cogging needs the absorber and the encoder.")
        s = self.settings
        rig.tare()
        absorber = AbsorberSpeed(rig.absorber, rig, s.state_period_s, events)
        absorber.drive.enable()
        passes: list[Pass] = []
        total = 2 * s.trials
        for trial in range(1, s.trials + 1):
            for direction in (1, -1):
                states = absorber.ramp_to(direction * rpm(s.speed_rpm))
                states += absorber.hold(s.settle_s)
                events.emit(DriveStates(tuple(states)))
                start_s = rig.clock.now_s()
                record = self._record_pass(
                    rig, rig.encoder, absorber, events, trial, direction
                )
                passes.append(record)
                row = pass_row(record, s)
                events.emit(
                    TrialRow({"start_s": start_s, "pass": len(passes), **row})
                )
                way = "forward" if direction > 0 else "reverse"
                events.emit(
                    Progress(len(passes), total, f"Trial {trial} {way} done")
                )
        events.emit(DriveStates(tuple(absorber.ramp_to(0.0))))
        return passes

    def _record_pass(
        self,
        rig: Rig,
        encoder: ShaftEncoder,
        absorber: AbsorberSpeed,
        events: EventSink,
        trial: int,
        direction: int,
    ) -> Pass:
        """Record until the encoder has seen the pass's revolutions.

        The buffers are read every ``CHUNK_S``, keeping only samples
        newer than the last ones read, so a pass longer than the
        buffers still loses nothing.

        Raises:
            RuntimeError: If the shaft falls behind the absorber.
        """
        s = self.settings
        target_rad = s.revolutions * 2.0 * math.pi
        limit_s = TIMEOUT_FACTOR * s.revolutions * 60.0 / s.speed_rpm
        start_s = rig.clock.now_s()
        torque_since_s = angle_since_s = start_s
        torques: list[TorqueSeries] = []
        angles: list[AngleSeries] = []
        first_rad: float | None = None
        travel_rad = 0.0
        while travel_rad < target_rad:
            elapsed_s = rig.clock.now_s() - start_s
            if elapsed_s > limit_s:
                turns = travel_rad / (2.0 * math.pi)
                raise RuntimeError(
                    f"The shaft turned {turns:.2f} times in"
                    f" {elapsed_s:.0f} s, not {s.revolutions}; check the"
                    " coupling."
                )
            states = absorber.hold(CHUNK_S)
            now_s = rig.clock.now_s()
            torque = newer_torque(
                rig.torque.read_block(now_s - torque_since_s + READ_MARGIN_S),
                torque_since_s,
            )
            angle = newer_angle(
                encoder.read_block(now_s - angle_since_s + READ_MARGIN_S),
                angle_since_s,
            )
            events.emit(TorqueSamples(torque))
            events.emit(AngleSamples(angle))
            events.emit(DriveStates(tuple(states)))
            torques.append(torque)
            angles.append(angle)
            if torque.t_s.size:
                torque_since_s = float(torque.t_s[-1])
            if angle.t_s.size:
                angle_since_s = float(angle.t_s[-1])
                if first_rad is None:
                    first_rad = float(angle.angle_rad[0])
                travel_rad = abs(float(angle.angle_rad[-1]) - first_rad)
        return Pass(
            trial=trial,
            direction=direction,
            torque=TorqueSeries(
                t_s=np.concatenate([t.t_s for t in torques]),
                torque_nm=np.concatenate([t.torque_nm for t in torques]),
            ),
            angle=AngleSeries(
                t_s=np.concatenate([a.t_s for a in angles]),
                angle_rad=np.concatenate([a.angle_rad for a in angles]),
            ),
        )

    def analyze(self, data: list[Pass]) -> CoggingResult:
        """Average the passes by angle, then split cogging from drag."""
        return analyze_cogging(data, self.settings)

    def summary(self, result: CoggingResult) -> dict[str, float]:
        """Return the cogging, its main order and the drag."""
        return {
            "peak_to_peak_nm": result.peak_to_peak_nm,
            "dominant_order": float(result.dominant_order),
            "dominant_amplitude_nm": result.dominant_amplitude_nm,
            "dominant_ci95_nm": result.dominant_ci95_nm,
            "drag_nm": result.drag_nm,
            "offset_nm": result.offset_nm,
            "max_order": float(result.max_order),
            "above_band_order": float(result.above_band_order),
            "above_band_nm": result.above_band_nm,
            "speed_rpm": result.speed_rpm,
            "speed_ripple_rad_s": result.speed_ripple_rad_s,
            "speed_ripple_ci95_rad_s": result.speed_ripple_ci95_rad_s,
            "speed_ripple_quadrature_rad_s": (
                result.speed_ripple_quadrature_rad_s
            ),
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the cogging, its main order and the drag."""
        speed = summary["speed_rpm"]
        return [
            DatasheetRow(
                "cogging_pp_nm",
                "Cogging torque, peak to peak",
                summary["peak_to_peak_nm"],
                "N·m",
                from_cradle=True,
            ),
            DatasheetRow(
                "cogging_order",
                "Main cogging order",
                summary["dominant_order"],
                "per revolution",
            ),
            DatasheetRow(
                "cogging_amplitude_nm",
                "Cogging amplitude at that order, as read",
                summary["dominant_amplitude_nm"],
                "N·m",
                summary["dominant_ci95_nm"],
                from_cradle=True,
            ),
            DatasheetRow(
                "drag_nm",
                f"Drag torque at {speed:.2g} rpm",
                summary["drag_nm"],
                "N·m",
                from_cradle=True,
            ),
        ]

    def headline(self, result: CoggingResult) -> str:
        """Return the cogging, its main order and the drag.

        Says so if a larger order lies above the cradle's band.
        """
        amplitude = with_interval(
            result.dominant_amplitude_nm, result.dominant_ci95_nm
        )
        text = (
            f"Cogging = {result.peak_to_peak_nm:.4f} N·m peak to peak"
            f" (order {result.dominant_order}: {amplitude} N·m, 95%),"
            f" drag = {result.drag_nm:.4f} N·m"
        )
        if result.above_band_nm > result.dominant_amplitude_nm:
            text += (
                f". Order {result.above_band_order} is larger but above"
                " the cradle's band: run slower."
            )
        return text

    def plot(self, result: CoggingResult, path: Path) -> None:
        """Save the profile, a close-up and the order spectrum."""
        plot_cogging(result, path)


def newer_torque(series: TorqueSeries, since_s: float) -> TorqueSeries:
    """Return the samples taken after ``since_s``."""
    keep = series.t_s > since_s
    return TorqueSeries(t_s=series.t_s[keep], torque_nm=series.torque_nm[keep])


def newer_angle(series: AngleSeries, since_s: float) -> AngleSeries:
    """Return the samples taken after ``since_s``."""
    keep = series.t_s > since_s
    return AngleSeries(t_s=series.t_s[keep], angle_rad=series.angle_rad[keep])


def angle_profile(record: Pass, revolutions: int) -> NDArray[np.float64]:
    """Return a pass's mean torque in each angle bin.

    Each torque sample gets the encoder's angle at its timestamp, so
    an uneven speed does not matter. Only the first ``revolutions``
    whole turns count, so every angle counts the same number of times.

    Raises:
        ValueError: If an angle bin has no samples: the pass is short
            of whole revolutions, or the encoder is too coarse.
    """
    return binned(record, revolutions, record.torque.torque_nm)


def speed_profile(record: Pass, revolutions: int) -> NDArray[np.float64]:
    """Return a pass's mean shaft speed in each angle bin.

    The speed is the encoder's angle differentiated over its own
    samples, then taken at the torque's timestamps and binned as the
    torque is. One count per sample or less makes each sample coarse,
    but the bins average it, and the cogging order averages the bins.
    """
    t_s, angle_rad = record.angle.t_s, record.angle.angle_rad
    speed_rad_s = np.gradient(angle_rad, t_s)
    at_torque = np.interp(record.torque.t_s, t_s, speed_rad_s)
    return binned(record, revolutions, at_torque)


def binned(
    record: Pass, revolutions: int, values: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Return the mean by angle bin of values at the torque's times.

    Raises:
        ValueError: If an angle bin has no samples.
    """
    angle_rad = np.interp(
        record.torque.t_s, record.angle.t_s, record.angle.angle_rad
    )
    travel_rad = record.direction * (angle_rad - angle_rad[0])
    keep = travel_rad < revolutions * 2.0 * math.pi
    turn = np.mod(angle_rad[keep], 2.0 * math.pi) / (2.0 * math.pi)
    index = (turn * ANGLE_BINS + BIN_SLACK).astype(np.int64) % ANGLE_BINS
    counts = np.bincount(index, minlength=ANGLE_BINS)
    if counts.min() == 0:
        raise ValueError(
            "An angle bin has no samples: record whole revolutions, with"
            f" an encoder of at least {ANGLE_BINS} counts."
        )
    sums = np.bincount(index, weights=values[keep], minlength=ANGLE_BINS)
    return sums / counts


def band_limited(
    profile: NDArray[np.float64], max_order: int
) -> NDArray[np.float64]:
    """Return the profile without the orders above ``max_order``."""
    spectrum = np.fft.rfft(profile)
    spectrum[max_order + 1 :] = 0.0
    return np.fft.irfft(spectrum, n=profile.size)


def order_amplitudes(profile: NDArray[np.float64]) -> NDArray[np.float64]:
    """Return each order's amplitude (peak); index 0 is the mean.

    The mean and, for an even number of bins, the order at the Nyquist
    frequency each have one bin of the spectrum, not two, so neither is
    doubled (audit F57).
    """
    amplitude = 2.0 * np.abs(np.fft.rfft(profile)) / profile.size
    amplitude[0] /= 2.0
    if profile.size % 2 == 0:
        amplitude[-1] /= 2.0
    return amplitude


def order_phasor(profile: NDArray[np.float64], order: int) -> complex:
    """Return one order's amplitude (peak) and phase, as a phasor."""
    return complex(2.0 * np.fft.rfft(profile)[order] / profile.size)


def pass_speed_rpm(record: Pass) -> float:
    """Return a pass's mean speed from the encoder's travel."""
    t_s, angle_rad = record.angle.t_s, record.angle.angle_rad
    speed_rad_s = (angle_rad[-1] - angle_rad[0]) / (t_s[-1] - t_s[0])
    return float(speed_rad_s) * 60.0 / (2.0 * math.pi)


def pass_row(record: Pass, settings: CoggingSettings) -> dict[str, float]:
    """Return one pass's numbers, for the run folder and the window.

    The ripple is the pass's own peak-to-peak torque, drag included:
    passes that agree point to a steady measurement.
    """
    profile = angle_profile(record, settings.revolutions)
    ripple = band_limited(profile, settings.max_order)
    return {
        "trial": record.trial,
        "direction": record.direction,
        "speed_rpm": pass_speed_rpm(record),
        "mean_nm": float(profile.mean()),
        "ripple_nm": float(np.ptp(ripple)),
    }


def analyze_cogging(
    passes: Sequence[Pass], settings: CoggingSettings
) -> CoggingResult:
    """Average the passes by angle, then split cogging from drag.

    The dominant order's interval uses each trial's average of its two
    passes, with Student's t on n - 1 degrees of freedom; so does the
    speed ripple's, each trial's ripple projected on the cogging's
    phase over all trials (audit F12).
    """
    max_order = settings.max_order
    profiles = [angle_profile(p, settings.revolutions) for p in passes]
    speeds = [speed_profile(p, settings.revolutions) for p in passes]

    def mean_profile(
        direction: int,
        trial: int | None = None,
        of: Sequence[NDArray[np.float64]] = profiles,
    ) -> NDArray[np.float64]:
        """Average the profiles of one direction (and trial)."""
        chosen = [
            profile
            for p, profile in zip(passes, of, strict=True)
            if p.direction == direction and (trial is None or p.trial == trial)
        ]
        return np.mean(chosen, axis=0)

    def both_ways(
        trial: int | None, of: Sequence[NDArray[np.float64]]
    ) -> NDArray[np.float64]:
        """Average the two directions, as the cogging is."""
        return (mean_profile(1, trial, of) + mean_profile(-1, trial, of)) / 2.0

    forward = mean_profile(1)
    reverse = mean_profile(-1)
    average = (forward + reverse) / 2.0
    offset_nm = float(average.mean())
    all_orders = order_amplitudes(average)
    above = all_orders[max_order + 1 :]
    cogging = band_limited(average - offset_nm, max_order)
    amplitude = all_orders[1 : max_order + 1]
    orders = np.arange(1, max_order + 1)
    dominant = int(orders[np.argmax(amplitude)])
    trials = sorted({p.trial for p in passes})
    per_trial = np.array(
        [
            order_amplitudes((mean_profile(1, t) + mean_profile(-1, t)) / 2.0)[
                dominant
            ]
            for t in trials
        ]
    )
    _, ci95 = mean_ci(per_trial.tolist()) or (math.nan, math.nan)
    # The speed ripple at the dominant order, on the cogging's phase.
    unit = order_phasor(average, dominant)
    unit /= abs(unit)
    ripple = order_phasor(both_ways(None, speeds), dominant) / unit
    per_trial_ripple = [
        (order_phasor(both_ways(t, speeds), dominant) / unit).real
        for t in trials
    ]
    _, ripple_ci95 = mean_ci(per_trial_ripple) or (math.nan, math.nan)
    return CoggingResult(
        angle_deg=(np.arange(ANGLE_BINS) + 0.5) * 360.0 / ANGLE_BINS,
        cogging_nm=cogging,
        forward_nm=band_limited(forward, max_order),
        reverse_nm=band_limited(reverse, max_order),
        orders=orders,
        amplitude_nm=amplitude,
        peak_to_peak_nm=float(np.ptp(cogging)),
        dominant_order=dominant,
        dominant_amplitude_nm=float(amplitude[dominant - 1]),
        dominant_ci95_nm=ci95,
        drag_nm=float((reverse - forward).mean() / 2.0),
        offset_nm=offset_nm,
        max_order=max_order,
        above_band_order=max_order + 1 + int(np.argmax(above)),
        above_band_nm=float(above.max()),
        speed_rpm=float(np.mean([abs(pass_speed_rpm(p)) for p in passes])),
        speed_ripple_rad_s=ripple.real,
        speed_ripple_ci95_rad_s=ripple_ci95,
        speed_ripple_quadrature_rad_s=ripple.imag,
    )


def plot_cogging(result: CoggingResult, path: Path) -> None:
    """Save the revolution, a close-up of both ways, and the orders."""
    fig = Figure(figsize=(6.4, 8.4), layout="constrained")
    whole, close, spectrum = fig.subplots(3, 1)
    whole.plot(result.angle_deg, result.cogging_nm, color="C0", lw=0.6)
    whole.set_xlim(0.0, 360.0)
    whole.set_xlabel("Shaft angle [°]")
    whole.set_ylabel("Cogging torque [N·m]")
    whole.set_title(
        f"One revolution: {result.peak_to_peak_nm:.4f} N·m peak to peak"
    )
    span_deg = min(360.0, 3.0 * 360.0 / result.dominant_order)
    shown = result.angle_deg <= span_deg
    angle_deg = result.angle_deg[shown]
    for profile, style, label in (
        (result.forward_nm, "-", "Forward"),
        (result.reverse_nm, "--", "Reverse"),
    ):
        close.plot(
            angle_deg,
            profile[shown] - result.offset_nm,
            color="0.55",
            ls=style,
            label=label,
        )
    close.plot(
        angle_deg,
        result.cogging_nm[shown],
        color="C0",
        lw=1.8,
        label="Average: cogging",
    )
    close.set_xlim(0.0, span_deg)
    close.set_xlabel("Shaft angle [°]")
    close.set_ylabel("Torque, offset removed [N·m]")
    close.set_title(
        f"Close-up: each direction is {result.drag_nm:.4f} N·m of drag away"
    )
    close.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.22),
        ncols=3,
        frameon=False,
    )
    spectrum.vlines(result.orders, 0.0, result.amplitude_nm, color="C0")
    spectrum.annotate(
        f"order {result.dominant_order}",
        (result.dominant_order, result.dominant_amplitude_nm),
        xytext=(6, -4),
        textcoords="offset points",
    )
    spectrum.set_xlim(0.0, result.max_order)
    spectrum.set_ylim(bottom=0.0)
    spectrum.set_xlabel("Order [cycles per revolution]")
    spectrum.set_ylabel("Amplitude [N·m]")
    spectrum.set_title(f"Order spectrum, up to order {result.max_order}")
    for ax in (whole, close, spectrum):
        ax.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
