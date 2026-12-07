"""The cradle's resonance and flat bandwidth (decision 022).

With the rotor locked, the drive follows a random current, white noise
filtered to a band, and the cradle reads the torque it makes. Lee et
al. (2019, Sec. II-B-2) estimate a frequency response from a random
input the same way. The response is the cross-spectrum of current and
torque over the current's spectrum (H1), kept where their coherence is
at least 0.85, as Lee et al. require (Bendat and Piersol, 2010,
Ch. 6). Its magnitude is fitted with the cradle as a mass on a spring:
a gain, which is Kt at low frequency, and a natural frequency and
damping ratio. The cradle is flat while its gain stays within 5% of
the low-frequency gain, the way sensors state their frequency range.
Every reading is sent out as events, so the run folder keeps them
(decision 005).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Self

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import optimize, signal, stats

from motorbench.events import EventSink, Progress, TorqueSamples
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
    Rig,
    TestProcedure,
)
from motorbench.rounding import with_interval
from motorbench.safety import SafetyLimits
from motorbench.sweep import PERIOD_S, Record, drive
from motorbench.torque_constant import LOCKED_SPEED_RAD_S, TARE_WAIT_S

MIN_COHERENCE = 0.85
"""Lee et al.'s (2019, Sec. II-B-2) threshold for a kept frequency."""

SEGMENT = 2048
"""Samples in each spectral segment: about 0.5 Hz apart at 1 kHz.

A lightly damped mode is narrow: at 40 Hz with a damping ratio of
0.05, its half-power band is 4 Hz. Segments of 1024 samples, 1 Hz
apart, smear it and read the damping 3% high on the simulator; 2048
read it 1% high, and 60 s still gives 57 averages.
"""

FLAT_SHARE = 0.05
"""How far the gain may stray from its low-frequency value and still
count as flat.

For a lightly damped cradle, 5% ends the flat band at about a fifth of
the natural frequency, the rig plan's rule (decision 008).
"""

FIT_SPAN = 2.0
"""The mode is fitted up to this many times its natural frequency.

Above that, other things shape the response: on the simulator, the
1 ms steps, which pull a fit over the whole band 2% low in gain; on the
rig, the cradle's higher modes.
"""

SETTLE_S = 1.0
"""Time the random current runs before the recording starts."""

CHUNK_S = 1.0
"""The recording is driven in pieces this long, for the progress bar."""


@dataclass(frozen=True)
class CradleResonanceSettings:
    """Test settings. The defaults follow decision 022.

    Attributes:
        rms_current_a: The random current's RMS value.
        band_hz: The band the white noise is filtered to.
        record_s: Time recorded.
        seed: Seed for the random current.
    """

    rms_current_a: float = param(
        1.0, label="RMS current", unit="A", low=0.1, high=3.0
    )
    band_hz: float = param(
        200.0, label="Band", unit="Hz", low=10.0, high=450.0
    )
    record_s: float = param(
        60.0, label="Recording time", unit="s", low=10.0, high=600.0
    )
    seed: int = param(0, label="Random seed", low=0, high=999_999)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)

    def current_a(self) -> NDArray[np.float64]:
        """Return the random current, one value each 1 ms.

        Gaussian white noise through a fourth-order Butterworth
        low-pass at the band, scaled to the RMS value, for the settling
        time and the recording.
        """
        count = round((SETTLE_S + self.record_s) / PERIOD_S)
        rng = np.random.default_rng(self.seed)
        sos = signal.butter(4, self.band_hz, fs=1.0 / PERIOD_S, output="sos")
        noise = signal.sosfilt(sos, rng.standard_normal(count))
        scaled: NDArray[np.float64] = (
            noise * self.rms_current_a / float(np.std(noise))
        )
        return scaled


DEFAULT_SETTINGS = CradleResonanceSettings()
"""The protocol of decision 022."""


@dataclass(frozen=True, eq=False)
class CradleResonanceRun:
    """Everything the test recorded.

    Attributes:
        record: The current commands and the drive's readings.
        torque_t_s: The times of the cradle's samples.
        torque_nm: The cradle's samples over the recording.
        band_hz: The current's band.
    """

    record: Record
    torque_t_s: NDArray[np.float64]
    torque_nm: NDArray[np.float64]
    band_hz: float


@dataclass(frozen=True, eq=False)
class CradleResonanceResult:
    """The cradle's response, and the mass-on-a-spring fitted to it.

    Attributes:
        frequencies_hz: Each frequency up to the band.
        response: H1, torque over current, complex, in N·m/A.
        coherence: The coherence at each frequency.
        kept: Where the coherence reaches MIN_COHERENCE.
        gain_nm_a: The low-frequency gain: Kt.
        gain_ci95_nm_a: Its 95% half-width.
        natural_hz: The natural frequency, or NaN if it lies past the
            kept frequencies.
        natural_ci95_hz: Its 95% half-width.
        damping_ratio: The damping ratio, or NaN likewise.
        damping_ci95: Its 95% half-width.
        flat_hz: Up to where the gain stays within FLAT_SHARE.
        flat_is_lower_bound: Whether it stayed flat to the last kept
            frequency, so the cradle is flat at least that far.
        rms_current_a: The current's RMS, as read.
    """

    frequencies_hz: NDArray[np.float64]
    response: NDArray[np.complex128]
    coherence: NDArray[np.float64]
    kept: NDArray[np.bool_]
    gain_nm_a: float
    gain_ci95_nm_a: float
    natural_hz: float
    natural_ci95_hz: float
    damping_ratio: float
    damping_ci95: float
    flat_hz: float
    flat_is_lower_bound: bool
    rms_current_a: float


def mode_gain(
    frequency_hz: NDArray[np.float64],
    gain: float,
    natural_hz: float,
    damping_ratio: float,
) -> NDArray[np.float64]:
    """The magnitude of a mass on a spring's response to a torque.

    g / sqrt((1 - r^2)^2 + (2 zeta r)^2), with r the frequency over
    the natural frequency.
    """
    r = frequency_hz / natural_hz
    result: NDArray[np.float64] = gain / np.sqrt(
        (1.0 - r * r) ** 2 + (2.0 * damping_ratio * r) ** 2
    )
    return result


def flat_ratio(damping_ratio: float) -> float:
    """Return the frequency ratio where the gain first strays by 5%.

    A lightly damped mode rises above 1.05 times its low-frequency gain;
    a heavily damped one falls below 0.95 instead.
    """
    r = np.linspace(0.0, 2.0, 200_001)
    shape = mode_gain(r, 1.0, 1.0, damping_ratio)
    strays = np.abs(shape - 1.0) > FLAT_SHARE
    return float(r[np.argmax(strays)])


class CradleResonanceTest(
    TestProcedure[CradleResonanceRun, CradleResonanceResult]
):
    """Find the cradle's resonance from a random current."""

    name = "cradle_resonance"
    title = "Cradle resonance"
    method = (
        "Locked rotor: a random current, and the cradle's response to it"
        " from the cross-spectrum where the coherence is at least 0.85,"
        " fitted as a mass on a spring (Lee et al. 2019, Sec. II-B-2;"
        " Bendat and Piersol 2010, Ch. 6)"
    )
    configuration = Configuration.LOCKED
    calibrated_cradle = True

    def __init__(
        self, settings: CradleResonanceSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 022's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 022's values."""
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

    def execute(self, rig: Rig, events: EventSink) -> CradleResonanceRun:
        """Tare, then drive the random current and record the cradle.

        The current is sent and the drive read every 1 ms, in 1 s
        pieces, so the progress bar moves; the cradle's samples are
        read after each piece, so no buffer need hold the whole
        recording.
        """
        s = self.settings
        current = s.current_a()
        rig.clock.wait(TARE_WAIT_S)
        rig.torque.tare()
        rig.drive.enable()
        send = rig.drive.set_current

        def piece(start: int) -> Record:
            def command(t_s: float) -> float:
                index = min(start + round(t_s / PERIOD_S), current.size - 1)
                return float(current[index])

            return drive(rig, events, send, command, CHUNK_S, PERIOD_S)

        settle = round(SETTLE_S / PERIOD_S)
        drive(
            rig,
            events,
            send,
            lambda t_s: float(current[min(round(t_s / PERIOD_S), settle)]),
            SETTLE_S,
            PERIOD_S,
        )
        pieces, blocks = [], []
        total = math.ceil(s.record_s / CHUNK_S)
        for done in range(total):
            pieces.append(piece(settle + round(done * CHUNK_S / PERIOD_S)))
            blocks.append(rig.torque.read_block(CHUNK_S))
            events.emit(TorqueSamples(blocks[-1]))
            events.emit(Progress(done + 1, total, "Recording", "s"))
        send(0.0)
        record = Record(
            np.concatenate([p.t_s for p in pieces]),
            np.concatenate([p.command for p in pieces]),
            tuple(state for p in pieces for state in p.states),
        )
        return CradleResonanceRun(
            record,
            np.concatenate([b.t_s for b in blocks]),
            np.concatenate([b.torque_nm for b in blocks]),
            s.band_hz,
        )

    def analyze(self, data: CradleResonanceRun) -> CradleResonanceResult:
        """Estimate the response, then fit the cradle's mode."""
        return analyze_resonance(data)

    def summary(self, result: CradleResonanceResult) -> dict[str, float]:
        """Return the gain, the mode if seen, and the flat bandwidth."""
        r = result
        summary = {
            "gain_nm_a": r.gain_nm_a,
            "gain_ci95_nm_a": r.gain_ci95_nm_a,
            "flat_hz": r.flat_hz,
            "flat_is_lower_bound": float(r.flat_is_lower_bound),
            "coherent_frequencies": float(r.kept.sum()),
            "rms_current_a": r.rms_current_a,
        }
        if math.isfinite(r.natural_hz):
            summary["natural_hz"] = r.natural_hz
            summary["natural_ci95_hz"] = r.natural_ci95_hz
            summary["damping_ratio"] = r.damping_ratio
            summary["damping_ci95"] = r.damping_ci95
        return summary

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the gain, the mode if seen, and the flat bandwidth."""
        rows = [
            DatasheetRow(
                "cradle_gain_nm_a",
                "Cradle's gain at low frequency, torque per amp (Kt)",
                summary["gain_nm_a"],
                "N·m/A",
                summary["gain_ci95_nm_a"],
                from_cradle=True,
            )
        ]
        if "natural_hz" in summary:
            rows += [
                DatasheetRow(
                    "cradle_natural_hz",
                    "Cradle's natural frequency",
                    summary["natural_hz"],
                    "Hz",
                    summary["natural_ci95_hz"],
                ),
                DatasheetRow(
                    "cradle_damping_ratio",
                    "Cradle's damping ratio",
                    summary["damping_ratio"],
                    "",
                    summary["damping_ci95"],
                ),
            ]
        bound = " at least" if summary["flat_is_lower_bound"] else ""
        rows.append(
            DatasheetRow(
                "cradle_flat_hz",
                f"Cradle flat within 5% up to{bound}",
                summary["flat_hz"],
                "Hz",
            )
        )
        return rows

    def headline(self, result: CradleResonanceResult) -> str:
        """Return the mode, the flat bandwidth and the gain."""
        r = result
        gain = f"gain {r.gain_nm_a:.4f} N·m/A"
        if r.flat_is_lower_bound:
            return (
                f"No resonance below {r.flat_hz:.0f} Hz: flat within 5%"
                f" to at least {r.flat_hz:.0f} Hz; {gain}"
            )
        mode = ""
        if math.isfinite(r.natural_hz):
            mode = (
                "Resonance"
                f" {with_interval(r.natural_hz, r.natural_ci95_hz)} Hz,"
                " damping ratio"
                f" {with_interval(r.damping_ratio, r.damping_ci95)}; "
            )
        return f"{mode}flat within 5% to {r.flat_hz:.1f} Hz; {gain}"

    def plot(self, result: CradleResonanceResult, path: Path) -> None:
        """Save the gain with its fit, the phase and the coherence."""
        plot_resonance(result, path)


def fit_mode(
    frequencies_hz: NDArray[np.float64],
    gains: NDArray[np.float64],
    guess: NDArray[np.float64],
    bounds: tuple[list[float], list[float]],
) -> tuple[NDArray[np.float64], NDArray[np.float64], int]:
    """Fit the mode's magnitude on a log scale by least squares.

    Args:
        frequencies_hz: The frequencies to fit.
        gains: The measured gain at each.
        guess: Log of the gain, natural frequency and damping ratio.
        bounds: Their lower and upper bounds.

    Returns:
        The parameters, their covariance and the degrees of freedom.
    """

    def residuals(p: NDArray[np.float64]) -> NDArray[np.float64]:
        model = mode_gain(frequencies_hz, math.exp(p[0]), p[1], p[2])
        result: NDArray[np.float64] = np.log(model) - np.log(gains)
        return result

    fit = optimize.least_squares(residuals, guess, bounds=bounds)
    dof = frequencies_hz.size - 3
    variance = float(fit.fun @ fit.fun) / dof
    jac = np.asarray(fit.jac, dtype=float)  # dense: no sparsity given
    cov = np.linalg.pinv(jac.T @ jac) * variance
    return np.asarray(fit.x, dtype=float), cov, dof


def analyze_resonance(run: CradleResonanceRun) -> CradleResonanceResult:
    """Estimate H1 and the coherence, then fit the cradle's mode.

    The cradle's samples are interpolated to the drive's reading times,
    and both lose their means. Welch's method, with Hann windows of
    SEGMENT samples overlapping by half, gives the spectra. The
    magnitude is fitted on a log scale by least squares, with
    intervals from the covariance and Student's t. If the mode lies
    within the kept frequencies, it is fitted again up to FIT_SPAN
    times its natural frequency.
    """
    t_s = np.array([state.t_s for state in run.record.states])
    current = np.array([state.iq_a for state in run.record.states])
    torque = np.interp(t_s, run.torque_t_s, run.torque_nm)
    current = current - current.mean()
    torque = torque - torque.mean()
    fs = 1.0 / PERIOD_S
    f, pxx = signal.welch(current, fs, nperseg=SEGMENT)
    _, pyy = signal.welch(torque, fs, nperseg=SEGMENT)
    _, pxy = signal.csd(current, torque, fs, nperseg=SEGMENT)
    in_band = (f > 0.0) & (f <= run.band_hz)
    f, pxx, pyy, pxy = f[in_band], pxx[in_band], pyy[in_band], pxy[in_band]
    response = pxy / pxx
    coherence = np.abs(pxy) ** 2 / (pxx * pyy)
    kept = coherence >= MIN_COHERENCE
    fk, hk = f[kept], np.abs(response[kept])

    low = hk[: max(3, fk.size // 20)]
    guess = np.array(
        [math.log(float(np.median(low))), float(fk[np.argmax(hk)]), 0.1]
    )
    guess[1] = max(guess[1], 1.5 * float(fk[0]))
    bounds = ([-np.inf, float(fk[0]), 1e-3], [np.inf, 5.0 * run.band_hz, 2.0])
    params, cov, dof = fit_mode(fk, hk, guess, bounds)
    seen = params[1] < float(fk[-1])
    if seen:
        # Again, up to FIT_SPAN times the natural frequency only.
        near = fk <= FIT_SPAN * params[1]
        params, cov, dof = fit_mode(fk[near], hk[near], params, bounds)
    t_95 = float(stats.t.ppf(0.975, dof))
    gain = math.exp(float(params[0]))
    natural, damping = float(params[1]), float(params[2])
    if seen:
        flat = flat_ratio(damping) * natural
        bound = False
    else:
        within = np.abs(hk / gain - 1.0) <= FLAT_SHARE
        flat = float(fk[-1] if within.all() else fk[np.argmin(within)])
        bound = bool(within.all())
    rms = float(np.sqrt(np.mean(current**2)))
    return CradleResonanceResult(
        frequencies_hz=f,
        response=response,
        coherence=coherence,
        kept=kept,
        gain_nm_a=gain,
        gain_ci95_nm_a=t_95 * gain * math.sqrt(cov[0, 0]),
        natural_hz=natural if seen else math.nan,
        natural_ci95_hz=t_95 * math.sqrt(cov[1, 1]) if seen else math.nan,
        damping_ratio=damping if seen else math.nan,
        damping_ci95=t_95 * math.sqrt(cov[2, 2]) if seen else math.nan,
        flat_hz=flat,
        flat_is_lower_bound=bound,
        rms_current_a=rms,
    )


def plot_resonance(result: CradleResonanceResult, path: Path) -> None:
    """Save the gain with its fit, the phase and the coherence."""
    r = result
    fig = Figure(figsize=(6.4, 8.4), layout="constrained")
    gain_ax, phase_ax, coherence_ax = fig.subplots(3, 1, sharex=True)
    f, k = r.frequencies_hz, r.kept
    shape = np.abs(r.response) / r.gain_nm_a
    gain_ax.semilogx(f[~k], 20 * np.log10(shape[~k]), ".", color="0.7")
    gain_ax.semilogx(
        f[k], 20 * np.log10(shape[k]), ".", color="C0", label="Measured"
    )
    if math.isfinite(r.natural_hz):
        model = mode_gain(f, 1.0, r.natural_hz, r.damping_ratio)
        gain_ax.semilogx(
            f,
            20 * np.log10(model),
            color="C1",
            lw=1.2,
            label=(
                f"Fit: {r.natural_hz:.1f} Hz, damping ratio"
                f" {r.damping_ratio:.3f}"
            ),
        )
    for share in (1.0 - FLAT_SHARE, 1.0 + FLAT_SHARE):
        gain_ax.axhline(20 * math.log10(share), color="0.5", lw=0.8, ls=":")
    gain_ax.axvline(
        r.flat_hz,
        color="C3",
        lw=1.0,
        ls="--",
        label=f"Flat to {r.flat_hz:.1f} Hz",
    )
    gain_ax.set_ylabel("Gain over low-frequency gain [dB]")
    gain_ax.set_title(
        f"Cradle's response (low-frequency gain {r.gain_nm_a:.4f} N·m/A)"
    )
    gain_ax.legend(loc="lower left")
    gain_ax.grid(alpha=0.3, which="both")

    phase = np.degrees(np.angle(r.response))
    phase_ax.semilogx(f[k], phase[k], ".", color="C0")
    phase_ax.set_ylabel("Phase [°]")
    phase_ax.grid(alpha=0.3, which="both")

    coherence_ax.semilogx(f, r.coherence, color="C0", lw=1.0)
    coherence_ax.axhline(MIN_COHERENCE, color="C1", lw=1.0, ls="--")
    coherence_ax.set_ylim(0.0, 1.05)
    coherence_ax.set_xlabel("Frequency [Hz]")
    coherence_ax.set_ylabel("Coherence")
    coherence_ax.grid(alpha=0.3, which="both")
    fig.savefig(path, dpi=150)
