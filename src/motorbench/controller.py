"""Runs tests for the window, one at a time, without Qt.

Decision 004: the window calls ``start()``, ``stop()`` and ``poll()``.
A worker thread runs the test and only writes to a queue, which the
window empties with ``poll()`` every 50 ms, so the window never blocks
(Lecture 19, slides 22-23). Nothing here imports Qt, so all of it can
be tested without a display (Lecture 19, slide 16).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from motorbench.back_emf import BackEmfTest
from motorbench.calibration import DIRECTIONS, SERIES, CalibrationTest
from motorbench.cogging import CoggingTest
from motorbench.cradle_resonance import CradleResonanceTest
from motorbench.current_step import CurrentStepTest
from motorbench.disturbance import DisturbanceTest
from motorbench.driven import MAX_LOAD_NM, rpm
from motorbench.efficiency_map import EfficiencyMapTest
from motorbench.events import Check, Event, EventSink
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
from motorbench.motors import MotorFile, MotorValues
from motorbench.params import ParamField, floor_decimals
from motorbench.phase import PhaseTest
from motorbench.procedure import COUPLED, Rig, TestProcedure
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.rigs import RigFile
from motorbench.rounding import with_unit
from motorbench.run_folder import Run, SavedRun
from motorbench.safety import SafetyLimits
from motorbench.shorted_drag import (
    ABSORBER_SPEED_MARGIN,
    ShortedDragTest,
    shorted_drag_speed_cap,
)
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

DEFAULT_TEST: type[TestProcedure[Any, Any]] = LockedRigCheck
"""The test the window opens on."""


class Bench(Protocol):
    """Where a run's devices come from: the simulator now, a rig later.

    ``SimBench`` implements all three methods. On a physical rig,
    ``close()`` releases exclusive hardware handles (such as CAN,
    serial and USB devices) and stops background reader threads
    (audit F85).
    """

    def rig(self) -> Rig:
        """Return the devices."""
        ...

    def describe(self) -> dict[str, object]:
        """Return how to rebuild them, for ``run.json``."""
        ...

    def close(self) -> None:
        """Release any device handles owned by this bench."""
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
    Continue, checking for STOP as it waits. On a non-simulator bench,
    it also polls ``SafeDrive.read_state()`` at about 10 Hz so the live
    Angle tile follows manual rotor relocks (audit F27). Then the
    bench's own operator carries the step out: on the simulator, the
    simulated operator hangs the masses; on the rig, the person already
    has.
    """

    POLL_S = 0.05
    """How often the waiting worker checks for STOP."""

    READ_EVERY = 2
    """Poll the drive every second tick (~10 Hz) on hardware (F27)."""

    def __init__(
        self,
        bench_operator: Operator,
        messages: queue.SimpleQueue[Message],
        stopped: Callable[[], bool],
        poll_reading: Callable[[], object] | None = None,
    ) -> None:
        """Stand between the test and the bench's operator.

        Args:
            bench_operator: Carries out each step once it is confirmed.
            messages: The window's queue.
            stopped: Whether the run has been stopped.
            poll_reading: Optional callback polling
                ``SafeDrive.read_state`` while waiting on non-simulator
                benches (audit F27).
        """
        self._bench_operator = bench_operator
        self._messages = messages
        self._stopped = stopped
        self._poll_reading = poll_reading
        self._done = threading.Event()

    def set_reader(self, poll_reading: Callable[[], object] | None) -> None:
        """Attach the live-reading callback once ``Run`` builds it."""
        self._poll_reading = poll_reading

    def carry_out(self, step: OperatorStep) -> None:
        """Ask the window, wait for Continue, then do the step.

        Checks ``stopped`` both before queuing the prompt and after
        waiting so STOP never races with Continue (audit F84).

        Raises:
            RunStoppedError: If the run is stopped before or while
                waiting.
        """
        if self._stopped():
            raise RunStoppedError
        self._done.clear()
        self._messages.put(AskOperator(step))
        ticks = 0
        while not self._done.wait(self.POLL_S):
            if self._stopped():
                raise RunStoppedError
            ticks += 1
            if self._poll_reading is not None and ticks % self.READ_EVERY == 0:
                try:
                    self._poll_reading()
                except Exception:
                    if self._stopped():
                        raise RunStoppedError from None
                    raise
        if self._stopped():
            raise RunStoppedError
        self._bench_operator.carry_out(step)

    def answer(self) -> None:
        """The operator pressed Continue."""
        self._done.set()

    def wake(self) -> None:
        """Wake a waiting operator prompt on STOP (audit F84)."""
        self._done.set()


class _QueueSink(EventSink):
    """Puts each event in the controller's thread-safe queue."""

    def __init__(self, messages: queue.SimpleQueue[Message]) -> None:
        self._messages = messages

    def emit(self, event: Event) -> None:
        """Queue the event for the window."""
        self._messages.put(event)


def test_status(
    test: type[TestProcedure[Any, Any]],
    run: SavedRun | None,
    rig: RigFile | None,
) -> str:
    """Classify the latest attempt independently of future readiness."""
    if run is None:
        return "Not run"
    if run.info.get("outcome") != "completed":
        return "Stopped"
    if test in (LockedRigCheck, DrivenRigCheck):
        failed = run.summary.get("failed", 0)
        if type(failed) in (int, float) and failed > 0:
            return "Failed"
        if not saved_checks(run):
            return "Needs review"
    else:
        if not run.summary or any(
            type(v) not in (int, float) for v in run.summary.values()
        ):
            return "Needs review"
        try:
            test.datasheet_rows(run.summary)
        except KeyError, TypeError, ValueError, ArithmeticError:
            return "Needs review"
    record = run.info.get("rig_file", {})
    if not isinstance(record, dict) or record.get("sha256") != (
        rig.sha256 if rig else None
    ):
        return "Needs review"
    if test.calibrated_cradle and not run.info.get("cradle_calibration"):
        return "Needs review"
    return "Complete"


def operator_steps(procedure: TestProcedure[Any, Any]) -> tuple[int, int]:
    """Return the initial position and total for operator prompts."""
    if isinstance(procedure, CalibrationTest):
        s = procedure.settings
        return 0, len(DIRECTIONS) * 2 * (s.preloads + SERIES * s.steps)
    if isinstance(procedure, TorqueConstantTest):
        return 1, procedure.settings.lock_angles
    return 0, 2  # Short the phases and reconnect them (decision 021).


def saved_checks(run: SavedRun) -> list[Check]:
    """Show rows only if they reproduce the recorded failure count."""
    # Decision 038. Older bands can differ, and a copied record
    # can be incomplete. Retain the raw evidence in either case.
    for test in (LockedRigCheck, DrivenRigCheck):
        if test.name != run.test or not run.summary:
            continue
        settings = run.info.get("settings")
        if not isinstance(settings, dict) or not all(
            type(v) in (int, float)
            for v in (*settings.values(), *run.summary.values())
        ):
            return []
        # The original driven check used a fixed minimum rate.
        required = {p.name for p in test.params()} - {"min_voltage_rate_hz"}
        if not required.issubset(settings):
            return []
        try:
            checks = test.from_params(settings).saved_checks(run.summary)
            if sum(not c.passed for c in checks) == run.summary["failed"]:
                return checks
        except KeyError, TypeError, ValueError, OverflowError:
            return []
    return []


def preceding_check(
    test: type[TestProcedure[Any, Any]],
) -> type[TestProcedure[Any, Any]] | None:
    """Return the commissioning check of decisions 025 and 026."""
    if test in (LockedRigCheck, DrivenRigCheck):
        return None
    return DrivenRigCheck if test.configuration in COUPLED else LockedRigCheck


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
        self.unit = "unassigned"
        self.unit_label = ""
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
    def rig_file(self) -> RigFile | None:
        """Return the configuration used for new runs."""
        return self._rig_file

    def choose_motor(self, motor: MotorFile, *, initial: bool = False) -> None:
        """Apply the selected file between runs."""
        if self.running:
            raise RuntimeError("A run is in progress.")
        self._motor = motor
        if not initial:
            self._limits = motor.limits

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

    def forget_run(self) -> None:
        """Release the previous readings when their context changes."""
        if self.running:
            raise RuntimeError("A run is in progress.")
        self._run = None
        self._signals = None
        self._operator = None

    def effective_range(
        self,
        test: type[TestProcedure[Any, Any]],
        row: ParamField,
        motor: MotorValues,
    ) -> tuple[ParamField, str]:
        """Apply static equipment limits to the setting (F108)."""
        limits = self._limits
        rig = self._rig_file
        absorber = self._absorber_limits or (
            rig.absorber_limits if rig else None
        )
        p = row.param
        candidates = [(p.high, "")]
        if row.name in ("load_nm", "amplitude_nm"):
            load = rig.absorber_max_load_nm if rig else None
            candidates.append(
                (
                    load or MAX_LOAD_NM,
                    "The absorber's continuous torque limits the load.",
                )
            )
        if row.name in ("current_a", "continuous_current_a"):
            candidates.append(
                (
                    min(
                        limits.continuous_current_a, motor.continuous_current_a
                    ),
                    "The motor's continuous current limits this setting.",
                )
            )
        if row.name in ("top_current_a", "current_step_a", "rms_current_a"):
            candidates.append(
                (
                    min(limits.peak_current_a, motor.peak_current_a),
                    "The motor's peak current limits this setting.",
                )
            )
        if row.name in ("ceiling_c", "rated_c"):
            candidates.append(
                (
                    min(limits.max_temp_c, motor.max_temp_c),
                    "The motor's temperature limit applies.",
                )
            )
        if p.unit == "rpm":
            candidates.append(
                (
                    limits.max_speed_rad_s / rpm(1),
                    "The motor's speed limit applies.",
                )
            )
            if absorber and test.configuration in COUPLED:
                factor = (
                    ABSORBER_SPEED_MARGIN if test is ShortedDragTest else 1.0
                )
                candidates.append(
                    (
                        absorber.max_speed_rad_s / rpm(1) / factor,
                        "The absorber's speed limit applies.",
                    )
                )
            if test is ShortedDragTest:
                cap = shorted_drag_speed_cap(
                    motor, limits.continuous_current_a
                )
                candidates.append(
                    (
                        cap / rpm(1),
                        "Cold shorted current and overshoot limit speed.",
                    )
                )
        high, reason = min(candidates, key=lambda pair: pair[0])
        high = floor_decimals(high, 0 if row.whole else p.decimals)
        if high < p.low:
            raise ValueError(f"{p.label} has no permitted range. {reason}")
        return replace(row, param=replace(p, high=high)), reason

    def start(self, procedure: TestProcedure[Any, Any], bench: Bench) -> None:
        """Start a test in a worker thread and return at once.

        Raises:
            RuntimeError: If a test is already running.
            ValueError: If the bench is not set up for the test. Nothing
                has started.
        """
        if self.running:
            raise RuntimeError("a test is already running")
        try:
            rig = bench.rig()
            rig_info = bench.describe()
            messages: queue.SimpleQueue[Message] = queue.SimpleQueue()
            operator: _PromptingOperator | None = None
            if rig.operator is not None:
                operator = _PromptingOperator(
                    rig.operator, messages, self._stopped
                )
                rig = replace(rig, operator=operator)
            # Traced below the safety layer, so the log holds what
            # reaches each device (decision 033).
            signals = SignalLog(str(rig_info.get("type", "")))
            run = Run(
                procedure,
                signals.traced(rig, procedure),
                self._root,
                rig_info=rig_info,
                limits=self._limits,
                absorber_limits=self._absorber_limits,
                sinks=(_QueueSink(messages),),
                motor=self._motor,
                unit=self.unit,
                unit_label=self.unit_label,
                rig_file=self._rig_file,
            )
        except BaseException:
            try:
                bench.close()
            except Exception:
                pass
            raise
        if operator is not None and rig_info.get("type") != "simulator":
            operator.set_reader(run.drive.read_state)
        self._messages = messages
        self._operator = operator
        self._run = run
        self._signals = signals
        self._thread = threading.Thread(
            target=self._work,
            args=(run, messages, bench),
            name="test worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self, reason: str = "STOP pressed") -> None:
        """Stop the test at once: the drive first, then the worker."""
        try:
            if self._run is not None:
                self._run.stop(reason)
        finally:
            if self._operator is not None:
                self._operator.wake()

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

    def _work(
        self,
        run: Run[Any, Any],
        messages: queue.SimpleQueue[Message],
        bench: Bench,
    ) -> None:
        """Run the test in the worker thread, then say how it ended."""
        terminal: Finished | Stopped | None = None
        try:
            result, folder = run.execute()
            headline = run.procedure.headline(result)
            passed = run.procedure.passed(result)
            terminal = Finished(headline, folder, passed)
        except Exception as error:
            reason = run.drive.stop_reason or f"error: {error!r}"
            terminal = Stopped(reason, run.folder)
        finally:
            try:
                bench.close()
            except Exception:
                pass
            if terminal is not None:
                messages.put(terminal)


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


def _non_finite_text(value: float) -> str:
    """Format a non-finite reading plainly for the tiles (audit F82)."""
    if math.isnan(value):
        return "NaN"
    return "inf" if value > 0.0 else "-inf"


def readout(state: DriveState) -> dict[str, str]:
    """Format every reading for the window, with its unit.

    The shaft's angle is given within its turn; ``angle_name`` gives
    the turn (decision 004). Non-finite values display plainly without
    calling ``turn_and_angle()`` (audit F82).
    """
    shown = {}
    for reading in READINGS:
        value = display_value(state, reading)
        if not math.isfinite(value):
            shown[reading.name] = _non_finite_text(value)
            continue
        if reading.field == ANGLE_FIELD:
            _, value = turn_and_angle(value, reading.decimals)
        shown[reading.name] = with_unit(
            f"{value:.{reading.decimals}f}", reading.unit
        )
    return shown


def angle_name(state: DriveState) -> str:
    """Return the angle's name over its value, with its turn.

    Returns the plain tile name without a turn number when the angle is
    not finite (audit F82).
    """
    reading = reading_for(ANGLE_FIELD)
    value = display_value(state, reading)
    if not math.isfinite(value):
        return reading.name
    turn, _ = turn_and_angle(value, reading.decimals)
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
    # Rounded first, so 59.6 s reads as about 1 min (audit F87).
    if round(left_s) >= 60:
        return f"{text}, about {round(left_s / 60.0)} min left"
    return f"{text}, about {round(left_s)} s left"
