"""Current-loop step, Torres et al.'s LR-1 (decision 023).

With the rotor locked, the drive steps its current from zero to each of
a set of levels and holds it, as Torres et al. (2026, Sec. 4.2) step
the torque to the peak, with steps between. The drive reports its
current only every few milliseconds, so a probe on a phase lead,
sampled far faster, times the rise. Rise time, overshoot and settling
time are as Åström and Murray (2008, Sec. 5.3) define them. A first-
order loop, as ODrive tunes its current loop, has a bandwidth of 0.35
over its rise time. The cradle's torque over the drive's current
checks the torque, as LR-1 compares the torque made with the torque
estimated. Every reading is sent out as events, so the run folder
keeps them (decision 005).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import ndimage

from motorbench.events import (
    CurrentSamples,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import CurrentSeries, DriveState, TorqueSeries
from motorbench.intervals import mean_ci
from motorbench.params import (
    FromMotor,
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
from motorbench.sweep import drive

STATE_PERIOD_S = 0.01
"""Time between the drive's readings during rests and holds."""

BEFORE_S = 0.005
"""Probe samples kept from before each step, for its starting value."""

PROBE_MARGIN_S = 0.05
"""Wider pre-step margin requested if latency clips BEFORE_S (F61)."""

FINAL_SHARE = 0.2
"""Last share of each hold taken as steady, as the loop tests do."""

SETTLED_SHARE = 0.02
"""A step has settled once it stays within 2% of its size."""

MIN_PROJECTION = 0.3
"""The least share of the current the probe's phase must carry.

Locked, a phase carries the q-axis current times the cosine of the
electrical angle, so at some angles it carries almost none.
"""

SMOOTH_S = 0.25e-3
"""Window of the moving mean the overshoot and settling are read from.

The probe's noise would otherwise read as overshoot: at 5 A, 0.02 A of
noise peaks about 1.5% above the final value over a 0.25 s hold.
"""

NOISE_SIGMAS = 5.0
"""A peak this many of the smoothed noise's deviations past the final
value is overshoot; less is noise."""

MAX_RAW_NOISE_SHARE = 0.02
"""Largest steady-state raw probe noise share (SNR >= 50) for unsmoothed
10-90% rise time and bandwidth (decision 023, note of 2026-12-12; F61).
"""

FIRST_ORDER = 0.35
"""Bandwidth times 10-90% rise time for a first-order loop: ln 9 / 2π.
"""


@dataclass(frozen=True)
class CurrentStepSettings:
    """Test settings. The defaults follow decision 023.

    Attributes:
        top_current_a: The largest step: ODrive's 15 A peak for the
            BotWheel, Torres et al.'s peak torque.
        steps: Levels in equal parts up to the top: Torres et al.'s
            intermediate steps.
        hold_s: Time each level is held: Torres et al.'s 0.25 s.
        rest_s: Time at zero current before each step.
        trials: Times each level is stepped.
    """

    top_current_a: float = param(
        15.0,
        label="Top current",
        unit="A",
        low=0.2,
        high=200.0,
        motor=FromMotor("peak_current_a"),
    )
    steps: int = param(3, label="Steps", low=1, high=5)
    hold_s: float = param(0.25, label="Hold", unit="s", low=0.05, high=1.0)
    rest_s: float = param(2.0, label="Rest", unit="s", low=0.5, high=10.0)
    trials: int = param(5, label="Trials", low=2, high=20)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)

    def levels_a(self) -> list[float]:
        """Return the step levels, smallest first."""
        return [
            self.top_current_a * k / self.steps
            for k in range(1, self.steps + 1)
        ]


DEFAULT_SETTINGS = CurrentStepSettings()
"""The protocol of decision 023."""


@dataclass(frozen=True, eq=False)
class StepRecord:
    """One step, as recorded.

    Attributes:
        level_a: The current commanded.
        trial: Which trial it was in, from 1.
        command_s: When the step was commanded.
        probe: The phase current from BEFORE_S before the step to the
            end of the hold.
        torque: The cradle's samples over the hold.
        states: The drive's readings over the hold.
    """

    level_a: float
    trial: int
    command_s: float
    probe: CurrentSeries
    torque: TorqueSeries
    states: tuple[DriveState, ...]


@dataclass(frozen=True)
class StepResult:
    """What one step showed.

    Attributes:
        level_a: The current commanded.
        trial: Its trial.
        rise_s: The 10% to 90% rise time.
        overshoot_pct: How far past its final value it went.
        settling_s: From the command until it stays within 2%.
        projection: The share of the drive's current the probe's phase
            carried.
        current_a: The drive's mean current over the steady part.
        torque_per_amp_nm_a: The cradle's torque over that current.
    """

    level_a: float
    trial: int
    rise_s: float
    overshoot_pct: float
    settling_s: float
    projection: float
    current_a: float
    torque_per_amp_nm_a: float

    @property
    def bandwidth_hz(self) -> float:
        """The first-order loop's bandwidth: 0.35 over the rise time."""
        if not math.isfinite(self.rise_s) or self.rise_s <= 0.0:
            return math.nan
        return FIRST_ORDER / self.rise_s


@dataclass(frozen=True, eq=False)
class CurrentStepResult:
    """Each step, and their means with 95% intervals.

    Attributes:
        steps: Every step, in the order run.
        records: Every step's recording, for the plot.
    """

    steps: tuple[StepResult, ...]
    records: tuple[StepRecord, ...]

    def at(self, level_a: float) -> list[StepResult]:
        """Return the steps to one level."""
        return [s for s in self.steps if s.level_a == level_a]

    @property
    def levels_a(self) -> list[float]:
        """Return the levels, smallest first."""
        return sorted({s.level_a for s in self.steps})


def crossing_s(
    t_s: NDArray[np.float64], share: NDArray[np.float64], level: float
) -> float:
    """Return when share first reaches level, interpolated, or NaN."""
    above = np.flatnonzero(share >= level)
    if above.size == 0:
        return math.nan
    i = int(above[0])
    if i == 0:
        return float(t_s[0])
    part = (level - share[i - 1]) / (share[i] - share[i - 1])
    return float(t_s[i - 1] + part * (t_s[i] - t_s[i - 1]))


def measure_step(record: StepRecord) -> StepResult:
    """Time one step from the probe, and check its torque.

    The start is the probe's mean before the command (over the last
    BEFORE_S before command_s) and the final value its mean over the
    last FINAL_SHARE of the hold. Drive states and cradle torque are
    sliced against their own end times (audit F61). Times are from the
    command. The rise is read from the samples when raw steady-state
    normalized probe noise is at most MAX_RAW_NOISE_SHARE (SNR >= 50);
    otherwise rise_s is NaN. Overshoot and settling come from the
    moving mean over SMOOTH_S, with overshoot gated at NOISE_SIGMAS
    and settling_s set to NaN when NOISE_SIGMAS * noise reaches
    SETTLED_SHARE (decision 023, note of 2026-12-12).

    Raises:
        ValueError: If pre-step or steady samples are missing, the
            drive's steady current is zero or non-finite, or the
            probe's phase carries less than MIN_PROJECTION of the
            drive's current.
    """
    t_s = record.probe.t_s - record.command_s
    value = record.probe.current_a
    if t_s.size == 0:
        raise ValueError(
            "The probe returned no samples for this step: check the"
            " current probe connection."
        )
    before = (t_s >= -BEFORE_S - 1e-9) & (t_s < 0.0)
    if not before.any():
        before = t_s < 0.0
    if not before.any():
        raise ValueError(
            "The probe block holds no samples before the step command:"
            " check the probe timing and clock alignment."
        )
    hold_s = float(t_s[-1])
    initial = float(value[before].mean())
    final_mask = t_s > (1.0 - FINAL_SHARE) * hold_s
    if not final_mask.any():
        raise ValueError(
            "The probe block holds no steady-state samples at the end"
            " of the hold."
        )
    final = float(value[final_mask].mean())
    states_t = np.array([s.t_s for s in record.states]) - record.command_s
    iq = np.array([s.iq_a for s in record.states])
    if states_t.size == 0:
        raise ValueError("No drive readings were recorded during the hold.")
    states_hold_s = float(states_t[-1])
    states_steady = states_t > (1.0 - FINAL_SHARE) * states_hold_s
    current = (
        float(iq[states_steady].mean()) if states_steady.any() else math.nan
    )
    if not math.isfinite(current) or current == 0.0:
        raise ValueError(
            "The drive's steady current is zero or missing: check the"
            " motor leads and drive telemetry."
        )
    projection = (final - initial) / current
    if not math.isfinite(projection):
        raise ValueError(
            "The probe's step share is not finite: check the current"
            " probe readings and timing."
        )
    if abs(projection) < MIN_PROJECTION:
        raise ValueError(
            f"The probe's phase carries only {abs(projection):.0%} of the"
            " current at this rotor angle: turn the rotor a few degrees"
            " and lock it again."
        )
    after = t_s >= 0.0
    t_s, share = t_s[after], (value[after] - initial) / (final - initial)
    rate_hz = 1.0 / float(np.median(np.diff(t_s)))
    width = max(1, round(SMOOTH_S * rate_hz))
    smooth = ndimage.uniform_filter1d(share, width, mode="nearest")
    steady = t_s > (1.0 - FINAL_SHARE) * hold_s
    raw_noise = float(np.std(share[steady]))
    noise = float(np.std(smooth[steady]))
    if not math.isfinite(noise) or SETTLED_SHARE <= NOISE_SIGMAS * noise:
        settled = math.nan
    else:
        outside = np.flatnonzero(~(np.abs(smooth - 1.0) <= SETTLED_SHARE))
        if outside.size == 0:
            settled = 0.0
        elif outside[-1] + 1 < t_s.size:
            settled = float(t_s[outside[-1] + 1])
        else:
            settled = math.nan  # still outside at the end of the hold
    if not math.isfinite(raw_noise) or raw_noise > MAX_RAW_NOISE_SHARE:
        rise_s = math.nan
    else:
        rise_s = crossing_s(t_s, share, 0.9) - crossing_s(t_s, share, 0.1)
    excess = float(smooth.max()) - 1.0
    overshoot_pct = (
        100.0 * excess
        if math.isfinite(excess)
        and math.isfinite(noise)
        and excess > NOISE_SIGMAS * noise
        else 0.0
    )
    torque_t = record.torque.t_s - record.command_s
    if torque_t.size == 0:
        raise ValueError(
            "No cradle torque readings were recorded during the hold."
        )
    torque_hold_s = float(torque_t[-1])
    torque_steady = torque_t > (1.0 - FINAL_SHARE) * torque_hold_s
    torque = (
        float(record.torque.torque_nm[torque_steady].mean())
        if torque_steady.any()
        else math.nan
    )
    return StepResult(
        level_a=record.level_a,
        trial=record.trial,
        rise_s=rise_s,
        overshoot_pct=overshoot_pct,
        settling_s=settled,
        projection=projection,
        current_a=current,
        torque_per_amp_nm_a=torque / current,
    )


def constant(value: float) -> Callable[[float], float]:
    """Return a command that holds one value whatever the time."""
    return lambda _: value


def mean_or_nan(values: list[float]) -> tuple[float, float]:
    """Return the mean and 95% half-width, or NaNs if one is missing."""
    return mean_ci(values) or (math.nan, math.nan)


def per_amp_by_level(result: CurrentStepResult) -> dict[str, float]:
    """Return the torque per amp at each level, and its saturation.

    Each level's mean comes with its 95% half-width; each level above
    the smallest also gets its ratio to the smallest's. The ratio's
    interval adds the two relative half-widths in quadrature, as the
    levels' steps are independent (GUM 5.1.6). At one rotor angle the
    torque ripple scales every level alike, so it cancels in the ratio,
    and a ratio below one shows the iron saturating (decision 027).
    """
    summary: dict[str, float] = {}
    means = {
        level: mean_or_nan([s.torque_per_amp_nm_a for s in result.at(level)])
        for level in result.levels_a
    }
    base, base_ci = means[result.levels_a[0]]
    for level, (mean, ci) in means.items():
        summary[f"torque_per_amp_nm_a_{level:g}a"] = mean
        summary[f"torque_per_amp_ci95_nm_a_{level:g}a"] = ci
        if level == result.levels_a[0]:
            continue
        ratio = mean / base
        summary[f"torque_per_amp_ratio_{level:g}a"] = ratio
        summary[f"torque_per_amp_ratio_ci95_{level:g}a"] = abs(
            ratio
        ) * math.hypot(ci / mean, base_ci / base)
    return summary


class CurrentStepTest(
    TestWithSettings[
        tuple[StepRecord, ...], CurrentStepResult, CurrentStepSettings
    ]
):
    """Time the current loop's steps with a fast probe."""

    name = "current_step"
    needs_torque = True
    title = "Current-loop step"
    method = (
        "Locked rotor: the drive steps its current to each level, as"
        " Torres et al.'s LR-1 steps the torque, and a fast probe on a"
        " phase lead times the rise; the cradle checks the torque"
        " (Torres et al. 2026, Sec. 4.2; Åström and Murray 2008, Sec. 5.3)"
    )
    live_plot = LivePlot(
        x="level_a",
        y="rise_time_ms",
        x_label="Current step (A)",
        y_label="Rise time 10-90% (ms)",
    )
    configuration = Configuration.LOCKED
    needs_current_probe = True
    calibrated_cradle = True

    @classmethod
    def defaults(cls) -> CurrentStepSettings:
        """Return the settings of decision 023's protocol."""
        return DEFAULT_SETTINGS

    def execute(self, rig: Rig, events: EventSink) -> tuple[StepRecord, ...]:
        """Tare, then step each level in each trial, resting between.

        The drive is read every 10 ms. Each hold ends with a zero
        current command before readback. The probe record includes
        the baseline just before the step. The first step is measured
        at once, so a probe
        on a phase that carries too little stops the test early.

        Raises:
            ValueError: If the rig has no probe (``check_rig`` refuses
                that first), or its phase carries too little current.
        """
        probe = rig.current_probe
        if probe is None:  # check_rig makes this unreachable
            raise ValueError("The current step needs a current probe.")
        s = self.settings
        levels = s.levels_a()
        total = s.trials * len(levels)
        rig.tare()
        rig.drive.enable()
        send = rig.drive.set_current
        records: list[StepRecord] = []
        for trial in range(1, s.trials + 1):
            for level in levels:
                drive(
                    rig, events, send, constant(0.0), s.rest_s, STATE_PERIOD_S
                )
                command_s = rig.clock.now_s()
                held = drive(
                    rig,
                    events,
                    send,
                    constant(level),
                    s.hold_s,
                    STATE_PERIOD_S,
                )
                send(0.0)
                end_s = rig.clock.now_s()
                elapsed_s = max(s.hold_s, end_s - command_s)
                current = probe.read_block(elapsed_s + BEFORE_S)
                if (
                    current.t_s.size == 0
                    or float(current.t_s[0]) > command_s - BEFORE_S + 1e-3
                ):
                    retry_elapsed_s = max(
                        s.hold_s, rig.clock.now_s() - command_s
                    )
                    current = probe.read_block(
                        retry_elapsed_s + PROBE_MARGIN_S
                    )
                # Audit F103. Reads may finish after the step ends.
                keep = (current.t_s > command_s - BEFORE_S + 1e-10) & (
                    current.t_s <= end_s + 1e-10
                )
                current = CurrentSeries(
                    current.t_s[keep], current.current_a[keep]
                )
                torque = rig.torque.read_block(
                    rig.clock.now_s() - command_s + PROBE_MARGIN_S
                )
                keep = (torque.t_s > command_s + 1e-10) & (
                    torque.t_s <= end_s + 1e-10
                )
                torque = TorqueSeries(torque.t_s[keep], torque.torque_nm[keep])
                events.emit(CurrentSamples(current))
                events.emit(TorqueSamples(torque))
                record = StepRecord(
                    level, trial, command_s, current, torque, held.states
                )
                step = measure_step(record)  # stops early on a bad probe
                records.append(record)
                events.emit(
                    TrialRow(
                        {
                            "trial": trial,
                            "level_a": level,
                            "command_s": command_s,
                            "rise_time_ms": 1e3 * step.rise_s,
                            "overshoot_pct": step.overshoot_pct,
                            "settling_ms": 1e3 * step.settling_s,
                            "bandwidth_hz": step.bandwidth_hz,
                            "projection": step.projection,
                            "current_a": step.current_a,
                            "torque_per_amp_nm_a": step.torque_per_amp_nm_a,
                        }
                    )
                )
                events.emit(
                    Progress(
                        len(records), total, f"Trial {trial}, {level:g} A"
                    )
                )
        return tuple(records)

    def analyze(self, data: tuple[StepRecord, ...]) -> CurrentStepResult:
        """Measure every step."""
        return CurrentStepResult(
            tuple(measure_step(r) for r in data), tuple(data)
        )

    def summary(self, result: CurrentStepResult) -> dict[str, float]:
        """Return each level's rise time, and the smallest step's loop.

        The smallest step is the least likely to meet the drive's
        voltage limit, so its bandwidth is the loop's own.
        """
        r = result
        summary: dict[str, float] = {}
        for level in r.levels_a:
            steps = r.at(level)
            rise_stat = mean_ci([1e3 * s.rise_s for s in steps])
            if rise_stat is not None:
                summary[f"rise_time_ms_{level:g}a"] = rise_stat[0]
                summary[f"rise_time_ci95_ms_{level:g}a"] = rise_stat[1]
            summary[f"overshoot_pct_{level:g}a"] = float(
                np.mean([s.overshoot_pct for s in steps])
            )
            summary[f"settling_ms_{level:g}a"] = float(
                np.mean([1e3 * s.settling_s for s in steps])
            )
        smallest = r.at(r.levels_a[0])
        bandwidth_stat = mean_ci([s.bandwidth_hz for s in smallest])
        summary |= per_amp_by_level(r)
        per_amp, per_amp_ci = mean_or_nan(
            [s.torque_per_amp_nm_a for s in r.steps]
        )
        summary["smallest_step_a"] = r.levels_a[0]
        if bandwidth_stat is not None:
            summary["bandwidth_hz"] = bandwidth_stat[0]
            summary["bandwidth_ci95_hz"] = bandwidth_stat[1]
        summary |= {
            "torque_per_amp_nm_a": per_amp,
            "torque_per_amp_ci95_nm_a": per_amp_ci,
            "largest_overshoot_pct": max(s.overshoot_pct for s in r.steps),
            "smallest_projection": min(abs(s.projection) for s in r.steps),
        }
        return summary

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the bandwidth, each rise time and the torque."""
        smallest = summary["smallest_step_a"]
        rows: list[DatasheetRow] = []
        if "bandwidth_hz" in summary and math.isfinite(
            summary["bandwidth_hz"]
        ):
            rows.append(
                DatasheetRow(
                    "current_loop_bandwidth_hz",
                    f"Current-loop bandwidth (0.35 over the {smallest:g} A"
                    " step's rise)",
                    summary["bandwidth_hz"],
                    "Hz",
                    summary["bandwidth_ci95_hz"],
                )
            )
        levels = sorted(
            {
                float(key.removeprefix("rise_time_ms_").removesuffix("a"))
                for key in summary
                if key.startswith("rise_time_ms_")
            }
            | {
                float(
                    key.removeprefix("torque_per_amp_nm_a_").removesuffix("a")
                )
                for key in summary
                if key.startswith("torque_per_amp_nm_a_")
            }
        )
        for level in levels:
            rise_key = f"rise_time_ms_{level:g}a"
            if rise_key in summary and math.isfinite(summary[rise_key]):
                rows.append(
                    DatasheetRow(
                        f"current_{rise_key}",
                        f"Current rise time 10-90%, {level:g} A step",
                        summary[rise_key],
                        "ms",
                        summary[f"rise_time_ci95_ms_{level:g}a"],
                    )
                )
        rows.append(
            DatasheetRow(
                "step_torque_per_amp_nm_a",
                "Torque per amp in the current steps, at one rotor angle",
                summary["torque_per_amp_nm_a"],
                "N·m/A",
                summary["torque_per_amp_ci95_nm_a"],
                from_cradle=True,
            )
        )
        for level in levels:
            key = f"torque_per_amp_ratio_{level:g}a"
            if key in summary:  # runs before decision 027 have none
                rows.append(
                    DatasheetRow(
                        f"step_{key}",
                        f"Torque per amp at {level:g} A over"
                        f" {smallest:g} A (below 1: saturation)",
                        summary[key],
                        "",
                        summary[f"torque_per_amp_ratio_ci95_{level:g}a"],
                    )
                )
        return rows

    def headline(self, result: CurrentStepResult) -> str:
        """Return the bandwidth, rise times and torque per amp."""
        s = self.summary(result)
        rises = ", ".join(
            f"{s[f'rise_time_ms_{level:g}a']:.3f} ms at {level:g} A"
            for level in result.levels_a
            if f"rise_time_ms_{level:g}a" in s
        )
        if "bandwidth_hz" in s:
            parts = [
                "Current loop"
                f" {with_interval(s['bandwidth_hz'], s['bandwidth_ci95_hz'])}"
                " Hz"
            ]
        else:
            parts = ["Current loop bandwidth omitted (probe noise above 2%)"]
        if rises:
            parts.append(f"rise {rises}")
        parts.append(f"{s['torque_per_amp_nm_a']:.4f} N·m/A")
        return "; ".join(parts)

    def plot(self, result: CurrentStepResult, path: Path) -> None:
        """Save each level's steps in amperes, and the rise times."""
        plot_steps(result, path)


def plot_steps(result: CurrentStepResult, path: Path) -> None:
    """Save each level's steps in amperes, and the rise times."""
    fig = Figure(figsize=(6.4, 7.2), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    for k, level in enumerate(result.levels_a):
        colour = f"C{k}"
        for n, record in enumerate(
            r for r in result.records if r.level_a == level
        ):
            t_ms = 1e3 * (record.probe.t_s - record.command_s)
            shown = t_ms < 15.0
            top.plot(
                t_ms[shown],
                record.probe.current_a[shown],
                color=colour,
                lw=0.8,
                alpha=0.6,
                label=f"{level:g} A" if n == 0 else None,
            )
    top.set_xlabel("Time from the command [ms]")
    top.set_ylabel("Phase current at the probe [A]")
    top.set_title("Current steps (Torres et al. LR-1)")
    # Below rising steps, clear of them; anywhere clear of falling ones
    # (audit F64).
    top.legend(loc="lower right" if min(result.levels_a) >= 0.0 else "best")
    top.grid(alpha=0.3)

    for k, level in enumerate(result.levels_a):
        rises = [1e3 * s.rise_s for s in result.at(level)]
        bottom.plot([level] * len(rises), rises, "o", color=f"C{k}", ms=5)
    # From zero, so that equal rise times look equal.
    finite_rises = [
        1e3 * s.rise_s for s in result.steps if math.isfinite(s.rise_s)
    ]
    if finite_rises:
        longest = max(finite_rises)
        if longest > 0.0:
            bottom.set_ylim(0.0, 1.2 * longest)
    bottom.set_xlabel("Current step [A]")
    bottom.set_ylabel("Rise time 10-90% [ms]")
    bottom.set_title("Rise time at each level")
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
