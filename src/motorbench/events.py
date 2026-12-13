"""Progress events, and the sinks that receive them (decision 005).

A procedure calls ``events.emit(...)`` whenever it has new data. It
does not know who is listening: the run folder, the GUI, a test, or
nobody. That is the observer pattern.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from motorbench.interfaces import (
    AngleSeries,
    CurrentSeries,
    DriveState,
    TorqueSeries,
    VoltageSeries,
)


@dataclass(frozen=True)
class TorqueSamples:
    """Raw torque samples, exactly as read from the sensor."""

    series: TorqueSeries


@dataclass(frozen=True)
class CurrentSamples:
    """Raw phase-current samples, exactly as read from the probe."""

    series: CurrentSeries


@dataclass(frozen=True)
class VoltageSamples:
    """Raw voltage samples, exactly as read from the sensor."""

    series: VoltageSeries


@dataclass(frozen=True)
class AngleSamples:
    """Raw shaft angles, exactly as read from the encoder."""

    series: AngleSeries


@dataclass(frozen=True)
class DriveStates:
    """Readings of the motor's drive, in the order they were read."""

    states: tuple[DriveState, ...]


@dataclass(frozen=True)
class AbsorberStates:
    """Readings of the absorber's drive, in the order they were read.

    Kept apart from the motor's, so that a sink that plots the motor's
    readings never mixes in the absorber's.
    """

    states: tuple[DriveState, ...]


@dataclass(frozen=True)
class TrialRow:
    """One row of per-trial results, keyed by column name with units."""

    values: dict[str, float]


@dataclass(frozen=True)
class Progress:
    """How far through the test a procedure is.

    Attributes:
        done: Steps finished.
        total: Steps in the run.
        message: What just finished.
        unit: What a step is, for the window: trials, or minutes for a
            test that runs by the clock.
    """

    done: int
    total: int
    message: str
    unit: str = "trials"


type Event = (
    TorqueSamples
    | VoltageSamples
    | CurrentSamples
    | AngleSamples
    | DriveStates
    | AbsorberStates
    | TrialRow
    | Progress
)


class EventSink(ABC):
    """Anything that receives events from a running procedure."""

    @abstractmethod
    def emit(self, event: Event) -> None:
        """Receive one event."""


class NullSink(EventSink):
    """Ignores every event: the default when nobody is listening."""

    def emit(self, event: Event) -> None:
        """Do nothing."""


class ListSink(EventSink):
    """Keeps every event in a list, for tests."""

    def __init__(self) -> None:
        """Start with no events."""
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        """Add the event to the list."""
        self.events.append(event)


class FanOut(EventSink):
    """Passes each event on to several sinks, in order."""

    def __init__(self, *sinks: EventSink) -> None:
        """Create a fan-out to ``sinks``."""
        self._sinks = sinks

    def emit(self, event: Event) -> None:
        """Pass the event to every sink."""
        for sink in self._sinks:
            sink.emit(event)


NULL_SINK = NullSink()
"""Shared do-nothing sink, used when a caller doesn't pass one."""
