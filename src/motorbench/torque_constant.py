"""Torque-constant test, following Lee et al. (2019), section II-B-1.

With the rotor locked to the torque sensor, hold each current for 9 s
and average the middle 7 s of torque and measured current. Average
the five trials at each current, then fit a straight line through the
averages: the slope is the torque constant Kt. All 9 s of every trial
are read and sent out as events, so the run folder keeps them
(decision 005).

Two additions to the paper: the trials run in a random order, so slow
drift can't look like a trend, and Kt comes with a 95% confidence
interval.

AI usage: drafted with Claude; reviewed and edited by me.
"""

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
    TorqueSamples,
    TrialRow,
)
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

TARE_WAIT_S = 1.0
"""Time to collect torque samples before taring."""

EDGE_SLACK_S = 1e-6
"""Slack when comparing timestamps to the averaging window's edges.

Sample times like 2.000 can come out as 1.9999999999999998, which
would move a boundary sample in or out of the window. 1 us of slack
stops that without changing which samples count.
"""

LOCKED_SPEED_RAD_S = 2.0
"""Fastest a locked rotor may turn before the lock counts as slipping.

Far above lock wind-up and encoder noise, and far below what a free
wheel reaches within one reading (decision 006).
"""


@dataclass(frozen=True)
class TorqueConstantSettings:
    """Test settings. The defaults follow Lee et al. (2019).

    The window shows the fields declared with ``param()``; the
    currents and the period between readings stay as the protocol
    sets them.

    Attributes:
        levels_a: Currents to test: -5 A to +5 A in 1 A steps.
        trials: Trials at each current.
        settle_s: Time discarded at the start of each trial.
        record_s: Time averaged in each trial.
        drop_s: Time discarded at the end of each trial.
        state_period_s: Time between drive-state readings.
        current_limit_a: Largest current allowed. The default is the
            BotWheel's continuous rating.
        seed: Seed for the random trial order.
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
    record_s: float = param(
        7.0, label="Recording time", unit="s", low=0.1, high=60.0
    )
    # Same limits as the settling time.
    drop_s: float = param(
        1.0, label="Discarded time at the end", unit="s", low=0.0, high=5.0
    )
    state_period_s: float = 0.1
    current_limit_a: float = 5.0
    seed: int = param(0, label="Trial order seed", low=0, high=999_999)

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, there are
                fewer than three currents, or a current is over the
                limit.
        """
        check_params(self)
        if len(set(self.levels_a)) < 3:
            raise ValueError("need at least three different currents")
        if max(abs(i) for i in self.levels_a) > self.current_limit_a:
            raise ValueError("a current is over current_limit_a")


DEFAULT_SETTINGS = TorqueConstantSettings()
"""Lee et al. (2019)'s protocol."""


@dataclass(frozen=True)
class Trial:
    """Averages from one trial."""

    commanded_a: float
    current_a: float
    torque_nm: float


@dataclass(frozen=True, eq=False)
class TorqueConstantResult:
    """The fitted torque constant, and the data behind it.

    Attributes:
        kt_nm_a: Torque constant: the slope of the fitted line.
        kt_ci95_nm_a: Half-width of its 95% confidence interval.
        intercept_nm: Torque at zero current: leftover sensor offset
            plus the cogging torque at the locked angle.
        r_squared: How well the line fits, from 0 to 1.
        current_a: Average measured current at each level.
        torque_nm: Average torque at each level.
        trials: Every trial, in the order they ran.
    """

    kt_nm_a: float
    kt_ci95_nm_a: float
    intercept_nm: float
    r_squared: float
    current_a: NDArray[np.float64]
    torque_nm: NDArray[np.float64]
    trials: tuple[Trial, ...]


class TorqueConstantTest(TestProcedure[list[Trial], TorqueConstantResult]):
    """Measure Kt with the rotor locked (Lee et al., 2019)."""

    name = "torque_constant"
    title = "Torque constant"
    method = (
        "Locked rotor, -5 to +5 A in 1 A steps, torque against current"
        " (Lee et al. 2019, Sec. II-B-1)"
    )
    live_plot = LivePlot(
        x="current_a",
        y="torque_nm",
        x_label="Current (A)",
        y_label="Torque (N·m)",
    )
    configuration = Configuration.LOCKED
    calibrated_cradle = True

    def __init__(
        self, settings: TorqueConstantSettings = DEFAULT_SETTINGS
    ) -> None:
        """Create the test.

        Args:
            settings: Test settings; Lee et al.'s protocol by default.
        """
        self.settings = settings

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the window's settings, at Lee et al.'s values."""
        return param_fields(DEFAULT_SETTINGS)

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's values; the rest as Lee's."""
        return cls(with_params(DEFAULT_SETTINGS, values))

    def plan(self) -> list[float]:
        """Return every trial's current, in a seeded random order."""
        s = self.settings
        rng = np.random.default_rng(s.seed)
        order = rng.permutation(np.repeat(s.levels_a, s.trials))
        return [float(i) for i in order]

    def safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Tighten the speed limit: the rotor must stay locked."""
        return replace(limits, max_speed_rad_s=LOCKED_SPEED_RAD_S)

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def execute(self, rig: Rig, events: EventSink) -> list[Trial]:
        """Tare with no current, then run every trial.

        The shaft must already be locked to the torque sensor. Each
        trial reads its whole 9 s, emits it, and averages the middle
        7 s, picked out by timestamp.
        """
        s = self.settings
        trial_s = s.settle_s + s.record_s + s.drop_s
        rig.clock.wait(TARE_WAIT_S)
        rig.torque.tare()
        rig.drive.enable()
        plan = self.plan()
        trials = []
        for number, level_a in enumerate(plan, start=1):
            rig.drive.set_current(level_a)
            start_s = rig.clock.now_s()
            states = []
            for _ in range(round(trial_s / s.state_period_s)):
                rig.clock.wait(s.state_period_s)
                states.append(rig.drive.read_state())
            samples = rig.torque.read_block(trial_s)
            events.emit(TorqueSamples(samples))
            events.emit(DriveStates(tuple(states)))

            # Average the middle 7 s, timed from the trial's start.
            state_s = np.array([state.t_s for state in states]) - start_s
            state_a = np.array([state.iq_a for state in states])
            torque_s = samples.t_s - start_s
            torque_nm = samples.torque_nm
            trial = Trial(
                commanded_a=level_a,
                current_a=float(state_a[in_window(state_s, s)].mean()),
                torque_nm=float(torque_nm[in_window(torque_s, s)].mean()),
            )
            trials.append(trial)
            events.emit(TrialRow({"start_s": start_s, **asdict(trial)}))
            events.emit(
                Progress(number, len(plan), f"Trial at {level_a:+.1f} A done")
            )
        return trials

    def analyze(self, data: list[Trial]) -> TorqueConstantResult:
        """Fit Kt to the trials."""
        return fit_torque_constant(data)

    def summary(self, result: TorqueConstantResult) -> dict[str, float]:
        """Return Kt, its 95% interval, the intercept and R²."""
        return {
            "kt_nm_a": result.kt_nm_a,
            "kt_ci95_nm_a": result.kt_ci95_nm_a,
            "intercept_nm": result.intercept_nm,
            "r_squared": result.r_squared,
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return Kt, from the locked-rotor fit."""
        return [
            DatasheetRow(
                "kt_nm_a",
                "Torque constant, Kt",
                summary["kt_nm_a"],
                "N·m/A",
                summary["kt_ci95_nm_a"],
                from_cradle=True,
            )
        ]

    def headline(self, result: TorqueConstantResult) -> str:
        """Return Kt with its 95% interval, and R²."""
        return (
            f"Kt = {with_interval(result.kt_nm_a, result.kt_ci95_nm_a)}"
            f" N·m/A (95%), R² = {result.r_squared:.5f}"
        )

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


def fit_torque_constant(trials: Sequence[Trial]) -> TorqueConstantResult:
    """Average the trials at each current, then fit a straight line.

    The 95% interval uses Student's t with n - 2 degrees of freedom,
    where n is the number of current levels.
    """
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
    fit = stats.linregress(current_a, torque_nm)
    t_95 = float(stats.t.ppf(0.975, len(levels_a) - 2))
    return TorqueConstantResult(
        kt_nm_a=float(fit.slope),
        kt_ci95_nm_a=t_95 * float(fit.stderr),
        intercept_nm=float(fit.intercept),
        r_squared=float(fit.rvalue) ** 2,
        current_a=current_a,
        torque_nm=torque_nm,
        trials=tuple(trials),
    )


def plot_torque_constant(result: TorqueConstantResult, path: Path) -> None:
    """Save a plot of torque against current, with the fitted line."""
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
