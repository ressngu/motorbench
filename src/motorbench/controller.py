"""Runs tests for the window, one at a time, without Qt.

Decision 004: the window calls ``start()``, ``stop()`` and ``poll()``.
A worker thread runs the test and only writes to a queue, which the
window empties with ``poll()`` every 50 ms, so the window never blocks
(Lecture 19, slides 22-23). Nothing here imports Qt, so all of it can
be tested without a display (Lecture 19, slide 16).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from motorbench.back_emf import BackEmfTest
from motorbench.calibration import CalibrationTest
from motorbench.cogging import CoggingTest
from motorbench.cradle_resonance import CradleResonanceTest
from motorbench.current_step import CurrentStepTest
from motorbench.disturbance import DisturbanceTest
from motorbench.efficiency_map import EfficiencyMapTest
from motorbench.events import Event, EventSink
from motorbench.inertia_friction import InertiaFrictionTest
from motorbench.interfaces import (
    DriveState,
    Operator,
    OperatorStep,
    RunStoppedError,
    turn_and_angle,
)
from motorbench.loop_response import (
    LoadedPositionLoopTest,
    LoadedSpeedLoopTest,
    PositionLoopTest,
    SpeedLoopTest,
)
from motorbench.motors import MotorFile
from motorbench.phase import PhaseTest
from motorbench.procedure import Rig, TestProcedure
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.rigs import RigFile
from motorbench.rounding import with_unit
from motorbench.run_folder import Run
from motorbench.safety import SafetyLimits
from motorbench.shorted_drag import ShortedDragTest
from motorbench.signals import SignalLog
from motorbench.thermal import ThermalTest
from motorbench.torque_constant import TorqueConstantTest

TESTS: tuple[type[TestProcedure[Any, Any]], ...] = (
    TorqueConstantTest,
    PhaseTest,
    BackEmfTest,
    CoggingTest,
    ShortedDragTest,
    ThermalTest,
    SpeedLoopTest,
    PositionLoopTest,
    InertiaFrictionTest,
    LoadedSpeedLoopTest,
    LoadedPositionLoopTest,
    DisturbanceTest,
    EfficiencyMapTest,
    CalibrationTest,
    CradleResonanceTest,
    CurrentStepTest,
    LockedRigCheck,
    DrivenRigCheck,
)
"""Every test, in the datasheet's order: the motor's constants first.

Adding a test is one line here, as adding a robot is one line in
Lecture 19, slide 18, and one in ``TEST_GROUPS``; a unit test fails
if the two disagree.
"""

TEST_GROUPS: tuple[
    tuple[str, tuple[type[TestProcedure[Any, Any]], ...]], ...
] = (
    (
        "Check and calibrate",
        (LockedRigCheck, CalibrationTest, CradleResonanceTest),
    ),
    (
        "Rotor locked",
        (TorqueConstantTest, PhaseTest, CurrentStepTest, ThermalTest),
    ),
    ("Shaft free", (SpeedLoopTest, PositionLoopTest, InertiaFrictionTest)),
    (
        "Absorber turning the motor",
        (DrivenRigCheck, BackEmfTest, CoggingTest, ShortedDragTest),
    ),
    (
        "Absorber loading the motor",
        (
            LoadedSpeedLoopTest,
            LoadedPositionLoopTest,
            DisturbanceTest,
            EfficiencyMapTest,
        ),
    ),
)
"""The window's tests, grouped in the order a new rig is commissioned.

First the locked rig check and the cradle's calibration (decision
025), then the cradle's resonance, which uses the calibration
(decision 019). Then one group per setup, so the operator changes the
rig as little as possible (decision 026). The thermal test ends its
group because it leaves the motor hot.
"""

TEST_SETUPS: dict[str, str] = {
    "Check and calibrate": (
        "The rotor is locked for the rig check and the resonance test."
        " For the calibration, the shaft is free and both drives are off."
    ),
    "Rotor locked": (
        "The rotor is pinned to the frame so that the cradle reads the"
        " motor's torque. The absorber is uncoupled."
    ),
    "Shaft free": (
        "The motor's shaft carries no load, and the absorber is uncoupled."
    ),
    "Absorber turning the motor": (
        "The absorber is coupled to the shaft, and the motor's drive is off."
    ),
    "Absorber loading the motor": (
        "The absorber is coupled to the shaft, and both drives are on."
    ),
}
"""How to set the rig up for each group of ``TEST_GROUPS``.

The window shows it under the setup's name (decision 033), and the
user manual's table of the tests says the same.
"""

DEFAULT_TEST: type[TestProcedure[Any, Any]] = TorqueConstantTest
"""The test the window opens on."""


class Bench(Protocol):
    """Where a run's devices come from: the simulator now, a rig later.

    ``SimBench`` already has both methods.
    """

    def rig(self) -> Rig:
        """Return the devices."""
        ...

    def describe(self) -> dict[str, object]:
        """Return how to rebuild them, for ``run.json``."""
        ...


@dataclass(frozen=True)
class Finished:
    """The test completed.

    Attributes:
        headline: The result in one line.
        folder: The run folder.
        passed: False if the test is a check and it failed, such as a
            rig check; the window then shows the headline as an error.
    """

    headline: str
    folder: Path
    passed: bool = True


@dataclass(frozen=True)
class Stopped:
    """The test stopped early: STOP, a safety limit, or an error.

    Attributes:
        reason: Why, in words for the operator.
        folder: The run folder, or None if it stopped before the
            folder was made.
    """

    reason: str
    folder: Path | None


@dataclass(frozen=True)
class AskOperator:
    """The test waits for the operator to carry out a step."""

    step: OperatorStep


type Message = Event | Finished | Stopped | AskOperator
"""What ``poll()`` returns: the test's events and requests, then how
it ended."""


class _PromptingOperator(Operator):
    """Asks through the window, then has the step done (decision 018).

    The worker puts the step in the window's queue and waits for
    Continue, checking for STOP as it waits. Then the bench's own
    operator carries the step out: on the simulator, the simulated
    operator hangs the masses; on the rig, the person already has.
    """

    POLL_S = 0.05
    """How often the waiting worker checks for STOP."""

    def __init__(
        self,
        bench_operator: Operator,
        messages: queue.SimpleQueue[Message],
        stopped: Callable[[], bool],
    ) -> None:
        """Stand between the test and the bench's operator.

        Args:
            bench_operator: Carries out each step once it's confirmed.
            messages: The window's queue.
            stopped: Whether the run has been stopped.
        """
        self._bench_operator = bench_operator
        self._messages = messages
        self._stopped = stopped
        self._done = threading.Event()

    def carry_out(self, step: OperatorStep) -> None:
        """Ask the window, wait for Continue, then do the step.

        Raises:
            RunStoppedError: If the run is stopped while waiting.
        """
        self._done.clear()
        self._messages.put(AskOperator(step))
        while not self._done.wait(self.POLL_S):
            if self._stopped():
                raise RunStoppedError
        self._bench_operator.carry_out(step)

    def answer(self) -> None:
        """The operator pressed Continue."""
        self._done.set()


class _QueueSink(EventSink):
    """Puts each event in the controller's thread-safe queue."""

    def __init__(self, messages: queue.SimpleQueue[Message]) -> None:
        self._messages = messages

    def emit(self, event: Event) -> None:
        """Queue the event for the window."""
        self._messages.put(event)


class RunController:
    """Starts, stops and reports on one test at a time."""

    def __init__(
        self,
        root: Path,
        limits: SafetyLimits,
        absorber_limits: SafetyLimits | None = None,
        motor: MotorFile | None = None,
        rig_file: RigFile | None = None,
    ) -> None:
        """Create the controller, with no test running.

        Args:
            root: Folder for run folders, such as ``runs``.
            limits: The motor's safety limits (decision 006).
            absorber_limits: The absorber's, for tests that use it
                (decision 007).
            motor: The motor file the limits came from, which each
                run names (audit item DAT-4).
            rig_file: How the bench is set up, which each run applies
                and names (decision 031).
        """
        self._root = root
        self._limits = limits
        self._absorber_limits = absorber_limits
        self._motor = motor
        self._rig_file = rig_file
        self._messages: queue.SimpleQueue[Message] = queue.SimpleQueue()
        self._run: Run[Any, Any] | None = None
        self._thread: threading.Thread | None = None
        self._operator: _PromptingOperator | None = None
        self._signals: SignalLog | None = None

    @property
    def root(self) -> Path:
        """The folder the run folders go in."""
        return self._root

    @property
    def signals(self) -> SignalLog | None:
        """The current run's signals, or None before the first run."""
        return self._signals

    @property
    def running(self) -> bool:
        """Whether a test is running."""
        return self._thread is not None and self._thread.is_alive()

    def start(self, procedure: TestProcedure[Any, Any], bench: Bench) -> None:
        """Start a test in a worker thread and return at once.

        Raises:
            RuntimeError: If a test is already running.
            ValueError: If the bench isn't set up for the test. Nothing
                has started.
        """
        if self.running:
            raise RuntimeError("a test is already running")
        rig = bench.rig()
        self._operator = None
        if rig.operator is not None:
            self._operator = _PromptingOperator(
                rig.operator, self._messages, self._stopped
            )
            rig = replace(rig, operator=self._operator)
        # Traced below the safety layer the run adds, so the log holds
        # what reaches each device (decision 033).
        rig_info = bench.describe()
        signals = SignalLog(str(rig_info.get("type", "")))
        run = Run(
            procedure,
            signals.traced(rig),
            self._root,
            rig_info=rig_info,
            limits=self._limits,
            absorber_limits=self._absorber_limits,
            sinks=(_QueueSink(self._messages),),
            motor=self._motor,
            rig_file=self._rig_file,
        )
        self._run = run
        self._signals = signals
        self._thread = threading.Thread(
            target=self._work, args=(run,), name="test worker", daemon=True
        )
        self._thread.start()

    def stop(self, reason: str = "STOP pressed") -> None:
        """Stop the test at once: the drive first, then the worker."""
        if self._run is not None:
            self._run.stop(reason)

    def continue_step(self) -> None:
        """Tell the test the operator has done the step it asked for."""
        if self._operator is not None:
            self._operator.answer()

    def _stopped(self) -> bool:
        """Whether the current run has been stopped."""
        return self._run is not None and self._run.latch.reason is not None

    def poll(self) -> list[Message]:
        """Return every message queued since the last poll."""
        messages = []
        while True:
            try:
                messages.append(self._messages.get_nowait())
            except queue.Empty:
                return messages

    def latest_reading(self) -> DriveState | None:
        """Return the drive's latest reading, or None before a run."""
        return None if self._run is None else self._run.drive.last_reading

    def close(self, timeout_s: float = 5.0) -> bool:
        """Stop any test and wait for its worker, as the window closes.

        Guards against exceptions from ``stop()`` (such as a drive whose
        ``disable()`` fails) so the worker thread is still joined during
        shutdown (audit F75).

        Returns:
            True if no worker is still running.
        """
        try:
            if self.running:
                self.stop("window closed")
        except Exception:
            pass
        finally:
            if self._thread is not None:
                self._thread.join(timeout_s)
        return not self.running

    def _work(self, run: Run[Any, Any]) -> None:
        """Run the test in the worker thread, then say how it ended."""
        try:
            result, folder = run.execute()
        except Exception as error:
            reason = run.drive.stop_reason or f"error: {error!r}"
            self._messages.put(Stopped(reason, run.folder))
        else:
            headline = run.procedure.headline(result)
            passed = run.procedure.passed(result)
            self._messages.put(Finished(headline, folder, passed))


@dataclass(frozen=True)
class Reading:
    """A drive reading as the window shows it.

    Attributes:
        field: The ``DriveState`` field it comes from, in SI units.
        name: Short name, over its value in the live readings.
        title: Longer name, over its plot against time.
        unit: The unit shown.
        scale: Converts the SI value to the unit shown.
        decimals: Decimal places shown.
    """

    field: str
    name: str
    title: str
    unit: str
    scale: float = 1.0
    decimals: int = 1


READINGS = (
    Reading("iq_a", "Current", "Drive current", "A", decimals=2),
    Reading(
        "speed_rad_s", "Speed", "Shaft speed", "rpm", 60.0 / (2.0 * math.pi), 0
    ),
    Reading("vbus_v", "Bus", "Bus voltage", "V"),
    Reading("temp_c", "Temperature", "Motor temperature", "°C"),
    # For relocking the rotor at an angle (decision 027); shown within
    # its turn, with the turn in its name (decision 004).
    Reading(
        "angle_rad", "Angle", "Shaft angle", "°", 180.0 / math.pi, decimals=2
    ),
)
"""The live readings, in the order the window shows them.

Units are converted here, at the boundary: the model stays in SI, and
people read rpm (Lecture 19, slide 19).
"""


ANGLE_FIELD = "angle_rad"
"""The reading shown within its turn, with the turn in its name."""


def reading_for(field: str) -> Reading:
    """Return the reading shown for a ``DriveState`` field.

    Raises:
        ValueError: If the window shows no such reading.
    """
    for reading in READINGS:
        if reading.field == field:
            return reading
    raise ValueError(f"the window shows no reading called {field!r}")


def display_value(state: DriveState, reading: Reading) -> float:
    """Return a reading's value in the unit shown."""
    return float(getattr(state, reading.field)) * reading.scale


def readout(state: DriveState) -> dict[str, str]:
    """Format every reading for the window, with its unit.

    The shaft's angle is given within its turn; ``angle_name`` gives
    the turn (decision 004).
    """
    shown = {}
    for reading in READINGS:
        value = display_value(state, reading)
        if reading.field == ANGLE_FIELD:
            _, value = turn_and_angle(value, reading.decimals)
        shown[reading.name] = with_unit(
            f"{value:.{reading.decimals}f}", reading.unit
        )
    return shown


def angle_name(state: DriveState) -> str:
    """Return the angle's name over its value, with its turn."""
    reading = reading_for(ANGLE_FIELD)
    turn, _ = turn_and_angle(display_value(state, reading), reading.decimals)
    return f"{reading.name}, turn {turn:,}"


def progress_text(
    done: int, total: int, elapsed_s: float, unit: str = "trials"
) -> str:
    """Describe progress, with the time left at the pace so far.

    Decision 004 asks for the trial and the time left. The estimate
    assumes the remaining steps take as long as the finished ones did
    on average.

    Args:
        done: Steps finished.
        total: Steps in the run.
        elapsed_s: Real time since the run started.
        unit: What a step is, such as trials.
    """
    text = f"{done} of {total} {unit}"
    if not 0 < done < total:
        return text
    left_s = elapsed_s / done * (total - done)
    if left_s >= 60.0:
        return f"{text}, about {round(left_s / 60.0)} min left"
    return f"{text}, about {round(left_s)} s left"
