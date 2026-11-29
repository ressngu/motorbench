"""Base class for every test procedure, and the rig it runs on.

Each test subclasses ``TestProcedure`` and fills in its steps:
``execute()`` drives the rig and collects data, and ``analyze()``
turns that data into a result. ``run()`` calls them in order and
always disables the drive afterwards, even if something goes wrong.
That's the template method pattern from Lecture 18.

Each test also describes itself for the window: a title, a one-line
method, its parameters and a live plot, so the window builds itself
from the tests (decision 004; Lecture 19, slide 17).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Self

from motorbench.events import NULL_SINK, EventSink
from motorbench.interfaces import Clock, MotorDrive, TorqueSensor
from motorbench.params import ParamField
from motorbench.safety import SafetyLimits


@dataclass(frozen=True)
class Rig:
    """The devices a procedure uses."""

    drive: MotorDrive
    torque: TorqueSensor
    clock: Clock


@dataclass(frozen=True)
class LivePlot:
    """What the window plots as trials finish: two ``TrialRow`` columns.

    Attributes:
        x: Column for the horizontal axis, such as ``"current_a"``.
        y: Column for the vertical axis.
        x_label: Horizontal axis label, with its unit.
        y_label: Vertical axis label, with its unit.
    """

    x: str
    y: str
    x_label: str
    y_label: str


class TestProcedure[DataT, ResultT](ABC):
    """A test: collect data on a rig, then analyze it.

    ``DataT`` is what ``execute()`` collects and ``ResultT`` is what
    ``analyze()`` returns, so each test keeps its own precise types.
    """

    __test__ = False  # tells pytest this isn't a test class

    name: ClassVar[str]
    """Short name for run folders, such as ``"torque_constant"``."""

    title: ClassVar[str]
    """Name shown in the window, such as ``"Torque constant"``."""

    method: ClassVar[str]
    """One line on how the test works and the paper it comes from."""

    live_plot: ClassVar[LivePlot | None] = None
    """What the window plots as trials finish; None plots nothing."""

    @classmethod
    def params(cls) -> list[ParamField]:
        """Return the parameters the window shows, at their defaults.

        A hook with a default: no parameters.
        """
        return []

    @classmethod
    def from_params(cls, values: Mapping[str, float]) -> Self:
        """Make the test from the window's parameter values.

        A hook with a default, for a test without parameters.

        Args:
            values: Parameter values by name, from ``params()``.

        Raises:
            ValueError: If a value is refused. The message says why in
                the operator's terms, for the window to show.
        """
        if values:
            name = next(iter(values))
            raise ValueError(f"{name!r} is not a parameter")
        return cls()

    def run(self, rig: Rig, events: EventSink = NULL_SINK) -> ResultT:
        """Run the test and return its result.

        The drive is disabled afterwards, whether the test finished,
        failed or was stopped.

        Args:
            rig: The devices to test with.
            events: Receives data as the test runs (decision 005).
        """
        try:
            data = self.execute(rig, events)
        finally:
            rig.drive.disable()
        return self.analyze(data)

    def safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Return this test's safety limits: the motor's, or stricter.

        A hook with a default: most tests keep the motor's limits.
        ``record_run()`` keeps the stricter of each, so a test can
        tighten limits but never loosen them (decision 006).

        Args:
            limits: The motor's limits.
        """
        return limits

    @abstractmethod
    def settings_dict(self) -> dict[str, object]:
        """Return the test's settings, for the run's record."""

    @abstractmethod
    def execute(self, rig: Rig, events: EventSink) -> DataT:
        """Drive the rig, emit raw data as it's read, and return it."""

    @abstractmethod
    def analyze(self, data: DataT) -> ResultT:
        """Turn raw data into a result, without touching the rig."""

    @abstractmethod
    def summary(self, result: ResultT) -> dict[str, float]:
        """Return the headline numbers of a result."""

    def headline(self, result: ResultT) -> str:
        """Return the result in one line, for the window.

        A hook with a default: the summary's values.

        Args:
            result: Output of ``analyze()``.
        """
        values = self.summary(result).items()
        return ", ".join(f"{name} = {value:.6g}" for name, value in values)

    @abstractmethod
    def plot(self, result: ResultT, path: Path) -> None:
        """Save a plot of a result to ``path``."""
