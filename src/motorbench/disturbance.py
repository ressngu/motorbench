"""Disturbance rejection test, following Torres et al. (2026), DL-4.

The motor's drive holds its shaft at one angle while the absorber adds
a sine torque at each test frequency in turn. The range of the angle
error over the whole sweep is Torres et al.'s Vibration Rejection
Index (Eq. 9). The fitted sines of the torque and the speed also give
the loop's dynamic stiffness at each frequency: the torque over the
angle it causes. Its lowest value is where a disturbance moves the
shaft most (decision 015). Every reading of both drives is sent out
as events, so the run folder keeps them (decision 005).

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

from motorbench.driven import ABSORBER_KT_NM_A
from motorbench.events import EventSink, Progress, TrialRow
from motorbench.loop_response import MAX_LOAD_NM, REST_S, mean_ci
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
    constant,
    drive,
    fitted_periods,
    log_frequencies,
    sine,
    sine_fit,
)


@dataclass(frozen=True)
class DisturbanceSettings:
    """Test settings. The defaults follow decision 015.

    Attributes:
        amplitude_nm: Amplitude of the absorber's sine torque.
        low_hz: Lowest test frequency.
        high_hz: Highest test frequency.
        points: Number of test frequencies, spaced on a log scale.
        trials: Number of trials.
    """

    # Torres et al.: 10% of the nominal torque, which is about
    # 4.76 N*m for the BotWheel (decision 014).
    amplitude_nm: float = param(
        0.5,
        label="Disturbance amplitude",
        unit="N·m",
        low=0.05,
        high=MAX_LOAD_NM,
    )
    low_hz: float = param(
        1.0, label="Lowest frequency", unit="Hz", low=0.1, high=10.0
    )
    # Torres et al. go to 400 Hz; 1 ms readings allow 100 Hz.
    high_hz: float = param(
        100.0, label="Highest frequency", unit="Hz", low=1.0, high=100.0
    )
    points: int = param(20, label="Frequencies", low=5, high=50)
    trials: int = param(3, label="Trials", low=2, high=10)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                lowest frequency isn't below the highest.
        """
        check_params(self)
        if not self.low_hz < self.high_hz:
            raise ValueError(
                "The lowest frequency must be below the highest frequency."
            )


DEFAULT_SETTINGS = DisturbanceSettings()
"""The protocol of decision 015."""


@dataclass(frozen=True)
class DisturbanceRun:
    """Everything the test recorded.

    Attributes:
        origins_rad: The angle each trial held.
        sweeps: Each trial's records, one for each frequency.
        frequencies_hz: The test frequencies.
    """

    origins_rad: tuple[float, ...]
    sweeps: tuple[tuple[Record, ...], ...]
    frequencies_hz: tuple[float, ...]


@dataclass(frozen=True, eq=False)
class DisturbanceResult:
    """The dynamic stiffness and the angle error, trial by trial.

    Attributes:
        frequencies_hz: The test frequencies.
        stiffness: Disturbance torque over angle at each frequency, one
            row per trial, complex, in N*m/rad.
        fit_r2: The poorer R² of each frequency's two sine fits.
        kept: The frequencies whose fits all reach MIN_FIT_R2.
        vri_rad: Each trial's Vibration Rejection Index: the range of
            the angle error over its sweep.
        error_t_s: Time of each reading of the first trial's sweep.
        error_rad: The first trial's angle error at those times.
    """

    frequencies_hz: NDArray[np.float64]
    stiffness: NDArray[np.complex128]
    fit_r2: NDArray[np.float64]
    kept: NDArray[np.bool_]
    vri_rad: tuple[float, ...]
    error_t_s: NDArray[np.float64]
    error_rad: NDArray[np.float64]

    def lowest(self) -> tuple[list[float], list[float]]:
        """Return each trial's lowest stiffness and its frequency.

        Both are NaN if no frequency's fits reach MIN_FIT_R2.
        """
        if not self.kept.any():
            nan = [math.nan] * len(self.vri_rad)
            return nan, nan
        f = self.frequencies_hz[self.kept]
        magnitude = np.abs(self.stiffness[:, self.kept])
        at = magnitude.argmin(axis=1)
        return (
            [float(row[i]) for row, i in zip(magnitude, at, strict=True)],
            [float(f[i]) for i in at],
        )


class DisturbanceTest(TestProcedure[DisturbanceRun, DisturbanceResult]):
    """Hold an angle against a sine torque at each frequency."""

    name = "disturbance"
    title = "Disturbance rejection"
    method = (
        "Absorber coupled: the motor holds an angle while the absorber"
        " adds a sine torque at each frequency; vibration rejection index"
        " (Torres et al. 2026, DL-4 and Eq. 9) and dynamic stiffness"
        " (Ellis and Lorenz 1999, Sec. V-F)"
    )
    live_plot = LivePlot(
        x="frequency_hz",
        y="stiffness_db",
        x_label="Frequency (Hz)",
        y_label="Stiffness (dB re 1 N·m/rad)",
        x_log=True,
    )
    configuration = Configuration.LOADED
    trace = "speed_rad_s"

    def __init__(
        self, settings: DisturbanceSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; decision 015's protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at decision 015's values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def frequencies(self) -> list[float]:
        """Return the test frequencies, in order."""
        s = self.settings
        return log_frequencies(s.low_hz, s.high_hz, s.points)

    def execute(self, rig: Rig, events: EventSink) -> DisturbanceRun:
        """Hold the angle, then add a sine torque at each frequency.

        Each frequency's stiffness is sent out as it is measured, for
        the live plot, and every reading goes out too.
        """
        if rig.absorber is None:  # check_rig makes this unreachable
            raise ValueError("The disturbance needs the absorber.")
        s = self.settings
        frequencies = self.frequencies()
        total = s.trials * len(frequencies)
        rig.drive.enable()
        rig.absorber.enable()
        send = rig.drive.set_position
        quiet = constant(0.0)
        amplitude_a = s.amplitude_nm / ABSORBER_KT_NM_A
        origins, sweeps = [], []
        for number in range(1, s.trials + 1):
            origin = rig.drive.read_state().angle_rad
            hold = constant(origin)
            drive(rig, events, send, hold, REST_S, PERIOD_S, quiet)
            records = []
            for k, frequency_hz in enumerate(frequencies, start=1):
                record = drive(
                    rig,
                    events,
                    send,
                    hold,
                    (SETTLE_PERIODS + PERIODS) / frequency_hz,
                    PERIOD_S,
                    sine(0.0, amplitude_a, frequency_hz),
                )
                records.append(record)
                stiffness, r_squared = stiffness_at(record, frequency_hz)
                events.emit(
                    TrialRow(
                        {
                            "trial": number,
                            "frequency_hz": frequency_hz,
                            "stiffness_db": 20.0 * math.log10(abs(stiffness)),
                            "fit_r2": r_squared,
                        }
                    )
                )
                done = (number - 1) * len(frequencies) + k
                message = f"Trial {number}: {frequency_hz:.3g} Hz"
                events.emit(Progress(done, total, message, "points"))
            origins.append(origin)
            sweeps.append(tuple(records))
        drive(
            rig,
            events,
            send,
            constant(rig.drive.read_state().angle_rad),
            REST_S,
            PERIOD_S,
            quiet,
        )
        return DisturbanceRun(
            tuple(origins), tuple(sweeps), tuple(frequencies)
        )

    def analyze(self, data: DisturbanceRun) -> DisturbanceResult:
        """Find the stiffness at each frequency and each trial's VRI."""
        return analyze_disturbance(data)

    def summary(self, result: DisturbanceResult) -> dict[str, float]:
        """Return the VRI and the lowest stiffness, with intervals.

        A value is left out if any trial lacks it.
        """
        out: dict[str, float] = {}
        lowest, at_hz = result.lowest()
        for name, unit, values in (
            ("vri", "rad", list(result.vri_rad)),
            ("min_stiffness", "nm_rad", lowest),
            ("min_stiffness_freq", "hz", at_hz),
        ):
            stat = mean_ci(list(values))
            if stat is not None:
                out[f"{name}_{unit}"] = stat[0]
                out[f"{name}_ci95_{unit}"] = stat[1]
        out["frequencies_used"] = float(result.kept.sum())
        out["min_fit_r2"] = float(result.fit_r2.min())
        return out

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the VRI and the lowest dynamic stiffness."""
        rows = [
            ("vri", "rad", "Vibration rejection index (angle range)", "rad"),
            ("min_stiffness", "nm_rad", "Lowest dynamic stiffness", "N·m/rad"),
            (
                "min_stiffness_freq",
                "hz",
                "Frequency of the lowest dynamic stiffness",
                "Hz",
            ),
        ]
        return [
            DatasheetRow(
                f"{name}_{suffix}",
                label,
                summary[f"{name}_{suffix}"],
                unit,
                summary[f"{name}_ci95_{suffix}"],
            )
            for name, suffix, label, unit in rows
            if f"{name}_{suffix}" in summary
        ]

    def headline(self, result: DisturbanceResult) -> str:
        """Return the lowest stiffness, where it is, and the VRI."""
        s = self.summary(result)
        vri = f"VRI {math.degrees(s['vri_rad']):.2f}°"
        if "min_stiffness_nm_rad" not in s:
            return (
                f"No frequency fitted with R² of {MIN_FIT_R2} or more; {vri}"
            )
        lowest = with_interval(
            s["min_stiffness_nm_rad"], s["min_stiffness_ci95_nm_rad"]
        )
        return (
            f"Lowest dynamic stiffness {lowest} N·m/rad (95%) at"
            f" {s['min_stiffness_freq_hz']:.2f} Hz; {vri}"
        )

    def plot(self, result: DisturbanceResult, path: Path) -> None:
        """Save the stiffness against frequency and the angle error."""
        plot_disturbance(result, path)


def stiffness_at(record: Record, frequency_hz: float) -> tuple[complex, float]:
    """Return the dynamic stiffness from one sine, and the poorer R².

    The torque is the absorber's current times its Kt. The angle's
    sine is the speed's over jω: the speed resolves far smaller
    motions than the encoder's counts.
    """
    start_s = float(record.t_s[0])
    t_s, speed = record.reading("speed_rad_s")
    current = np.array([state.iq_a for state in record.absorber])
    keep = fitted_periods(t_s, frequency_hz, start_s)
    speed_x, speed_r2 = sine_fit(t_s[keep], speed[keep], frequency_hz)
    current_x, current_r2 = sine_fit(t_s[keep], current[keep], frequency_hz)
    w = 2.0 * math.pi * frequency_hz
    angle_x = speed_x / complex(0.0, w)
    return ABSORBER_KT_NM_A * current_x / angle_x, min(speed_r2, current_r2)


def analyze_disturbance(run: DisturbanceRun) -> DisturbanceResult:
    """Find the stiffness at each frequency and each trial's VRI.

    The VRI is the range of the angle error over the trial's whole
    sweep, the readings from the drive's encoder (Torres et al., 2026,
    Eq. 9).
    """
    frequencies = np.array(run.frequencies_hz)
    fits = [
        [
            stiffness_at(record, f)
            for f, record in zip(frequencies, sweep, strict=True)
        ]
        for sweep in run.sweeps
    ]
    stiffness = np.array([[k for k, _ in row] for row in fits])
    r2 = np.array([[fit for _, fit in row] for row in fits])
    vri, first_t, first_error = [], np.array([]), np.array([])
    for origin, sweep in zip(run.origins_rad, run.sweeps, strict=True):
        t_s = np.concatenate(
            [record.reading("angle_rad")[0] for record in sweep]
        )
        error = (
            np.concatenate(
                [record.reading("angle_rad")[1] for record in sweep]
            )
            - origin
        )
        vri.append(float(np.ptp(error)))
        if not first_t.size:
            first_t, first_error = t_s - t_s[0], error
    return DisturbanceResult(
        frequencies_hz=frequencies,
        stiffness=stiffness,
        fit_r2=r2,
        kept=(r2 >= MIN_FIT_R2).all(axis=0),
        vri_rad=tuple(vri),
        error_t_s=first_t,
        error_rad=first_error,
    )


def plot_disturbance(result: DisturbanceResult, path: Path) -> None:
    """Save the stiffness against frequency and the angle error."""
    f = result.frequencies_hz[result.kept]
    magnitude = np.abs(result.stiffness[:, result.kept])
    n = magnitude.shape[0]
    t_95 = float(stats.t.ppf(0.975, n - 1))
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    top.errorbar(
        f,
        magnitude.mean(axis=0),
        yerr=t_95 * magnitude.std(axis=0, ddof=1) / math.sqrt(n),
        color="C0",
        marker="o",
        ms=3,
        lw=1.2,
        capsize=2,
    )
    top.set_xscale("log")
    top.set_yscale("log")
    top.set_xlabel("Frequency [Hz]")
    top.set_ylabel("Dynamic stiffness [N·m/rad]")
    top.set_title("Torque over the angle it causes (mean, 95% bars)")
    top.grid(alpha=0.3, which="both")
    bottom.plot(
        result.error_t_s, np.degrees(result.error_rad), color="C0", lw=0.8
    )
    vri = np.degrees(result.vri_rad[0])
    bottom.set_xlabel("Time into the first sweep [s]")
    bottom.set_ylabel("Angle error [°]")
    bottom.set_title(f"Angle error, first trial: VRI {vri:.2f}°")
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
