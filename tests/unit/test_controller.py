"""Unit tests for the run controller (decision 004).

The controller has no Qt, so these run without a display: the window's
50 ms timer is played by ``wait_for_end()``.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import json
import math
import queue
import threading
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motorbench.back_emf import BackEmfSettings, BackEmfTest
from motorbench.calibration import CalibrationSettings, CalibrationTest
from motorbench.cogging import CoggingSettings, CoggingTest
from motorbench.controller import (
    TEST_GROUPS,
    TEST_SETUPS,
    TESTS,
    AskOperator,
    Finished,
    Message,
    RunController,
    Stopped,
    _PromptingOperator,
    angle_name,
    progress_text,
    reading_for,
    readout,
)
from motorbench.cradle_resonance import CradleResonanceTest
from motorbench.current_step import CurrentStepTest
from motorbench.disturbance import DisturbanceTest
from motorbench.driven import rpm
from motorbench.efficiency_map import EfficiencyMapTest
from motorbench.events import EventSink, Progress, TrialRow
from motorbench.inertia_friction import InertiaFrictionTest
from motorbench.interfaces import (
    DriveState,
    HangMasses,
    InterlockState,
    MotorDrive,
    Operator,
    OperatorStep,
    PhaseMeasurement,
    RelockRotor,
    RunStoppedError,
    ShortPhases,
    TorqueSensor,
    TorqueSeries,
    turn_and_angle,
)
from motorbench.loop_response import (
    LoadedPositionLoopTest,
    LoadedSpeedLoopTest,
    PositionLoopTest,
    SpeedLoopTest,
)
from motorbench.phase import PhaseTest
from motorbench.procedure import Configuration, Rig, TestProcedure
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.shorted_drag import ShortedDragTest
from motorbench.sim import DEFAULT_MEASUREMENT, SimBench
from motorbench.thermal import ThermalTest
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
    Trial,
)
from motorbench.wall_clock import WallClock

QUICK = TorqueConstantSettings(
    levels_a=(-1.0, 0.0, 1.0),
    trials=1,
    settle_s=0.1,
    record_s=0.2,
    drop_s=0.1,
    lock_angles=1,
)


class Unplugged(TorqueConstantTest):
    def execute(self, rig: Rig, events: EventSink) -> list[Trial]:
        raise RuntimeError("sensor unplugged")


@pytest.fixture
def controller(tmp_path: Path) -> Iterator[RunController]:
    controller = RunController(tmp_path, BOTWHEEL_LIMITS)
    yield controller
    assert controller.close()  # no worker left behind


def wait_for_end(
    controller: RunController,
) -> tuple[list[Message], Finished | Stopped]:
    """Poll like the window's timer until the run says how it ended."""
    messages: list[Message] = []
    deadline_s = time.monotonic() + 10.0
    while time.monotonic() < deadline_s:
        messages += controller.poll()
        if messages and isinstance(end := messages[-1], Finished | Stopped):
            return messages, end
        time.sleep(0.01)
    raise AssertionError("the run didn't end")


def outcome(folder: Path | None) -> str:
    assert folder is not None
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    text: str = run["outcome"]
    return text


def test_a_run_reports_its_data_then_its_result(
    controller: RunController,
) -> None:
    controller.start(TorqueConstantTest(QUICK), SimBench())
    messages, end = wait_for_end(controller)
    assert sum(isinstance(m, TrialRow) for m in messages) == 3
    assert sum(isinstance(m, Progress) for m in messages) == 3
    assert isinstance(end, Finished)
    assert end.headline.startswith("Kt = ")
    assert end.passed  # a measurement has no pass or fail
    assert outcome(end.folder) == "completed"
    assert end.folder is not None
    assert end.folder.parent == controller.root  # where the datasheet looks


def test_each_run_traces_what_its_devices_were_sent(
    controller: RunController,
) -> None:
    # Decision 033: the Signals view reads this log.
    assert controller.signals is None  # before the first run
    controller.start(LockedRigCheck(), SimBench())
    _, end = wait_for_end(controller)
    assert isinstance(end, Finished)
    log = controller.signals
    assert log is not None
    assert log.bench_type == "simulator"
    drive = {row.device.key: row for row in log.snapshot()}["drive"]
    assert drive.sent_count > 0
    assert drive.received_count > 0


def test_a_failed_check_finishes_as_failed(
    controller: RunController,
) -> None:
    # Audit item GUI-3: a rig check that fails completes, and says so.
    measurement = replace(DEFAULT_MEASUREMENT, torque_gain=-1.0)
    controller.start(LockedRigCheck(), SimBench(measurement=measurement))
    _, end = wait_for_end(controller)
    assert isinstance(end, Finished)
    assert end.headline.startswith("2 of 11 rig checks failed")
    assert not end.passed


def test_stop_ends_a_running_test_at_once(controller: RunController) -> None:
    controller.start(TorqueConstantTest(), SimBench(speed=10.0))
    deadline_s = time.monotonic() + 5.0
    while controller.latest_reading() is None:  # the drive is enabled
        assert time.monotonic() < deadline_s
        time.sleep(0.01)
    controller.stop()
    _, end = wait_for_end(controller)
    assert end == Stopped("STOP pressed", end.folder)
    assert outcome(end.folder) == "stopped: STOP pressed"


@pytest.mark.parametrize("test_type", TESTS, ids=lambda t: t.name)
def test_stop_disables_the_drives_and_ends_every_test(
    tmp_path: Path, test_type: type[TestProcedure[Any, Any]]
) -> None:
    # Decision 006, audit F88: STOP disables every drive before the test
    # hears of it, whichever test runs, and the run folder says it was
    # stopped. Every drive-using test waits until a drive is actually
    # enabled before STOP fires, so pre-enable tares cannot pass
    # vacuously.
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    bench = SimBench(configuration=test_type.configuration, speed=2.0)
    controller.start(test_type(), bench)
    drives = [bench.drive, bench.absorber_drive]
    if test_type is CalibrationTest:
        time.sleep(0.1)
    else:
        deadline_s = time.monotonic() + 5.0
        while not any(d is not None and d.enabled for d in drives):
            assert controller.running, "the test ended before enabling a drive"
            assert time.monotonic() < deadline_s, "no drive enabled in time"
            time.sleep(0.005)
    assert controller.running, "the test ended before it could be stopped"
    if test_type is not CalibrationTest:
        assert any(d is not None and d.enabled for d in drives)
    controller.stop()
    assert not any(d is not None and d.enabled for d in drives)
    _, end = wait_for_end(controller)
    assert end == Stopped("STOP pressed", end.folder)
    assert outcome(end.folder) == "stopped: STOP pressed"
    assert controller.close()


def test_only_one_test_runs_at_a_time(controller: RunController) -> None:
    controller.start(TorqueConstantTest(), SimBench(speed=1.0))
    with pytest.raises(RuntimeError, match="already running"):
        controller.start(TorqueConstantTest(), SimBench())


def test_a_safety_stop_gives_its_reason(controller: RunController) -> None:
    controller.start(TorqueConstantTest(QUICK), SimBench(lock_holds=False))
    _, end = wait_for_end(controller)
    assert isinstance(end, Stopped)
    assert end.reason.startswith("speed")


def test_an_error_in_a_test_is_reported(controller: RunController) -> None:
    controller.start(Unplugged(QUICK), SimBench())
    _, end = wait_for_end(controller)
    assert isinstance(end, Stopped)
    assert end.reason == "error: RuntimeError('sensor unplugged')"


TINY_CALIBRATION = CalibrationSettings(
    steps=2, preloads=0, settle_s=1.0, record_s=1.0, top_mass_kg=1.0
)
"""Ten readings and eight steps for the operator."""


def answer_until_end(
    controller: RunController,
) -> tuple[list[AskOperator], Finished | Stopped]:
    """Press Continue for each step asked, until the run ends."""
    asked: list[AskOperator] = []
    deadline_s = time.monotonic() + 20.0
    while time.monotonic() < deadline_s:
        for message in controller.poll():
            if isinstance(message, AskOperator):
                asked.append(message)
                controller.continue_step()
            elif isinstance(message, Finished | Stopped):
                return asked, message
        time.sleep(0.005)
    raise AssertionError("the run didn't end")


def test_a_step_waits_for_continue(controller: RunController) -> None:
    # Decision 018: the worker waits; the simulated operator hangs the
    # masses only once Continue is pressed.
    controller.start(
        CalibrationTest(TINY_CALIBRATION),
        SimBench(configuration=Configuration.FREE),
    )
    asked, end = answer_until_end(controller)
    assert isinstance(end, Finished), end
    assert end.headline.startswith("Sensitivity")
    masses = [a.step.mass_kg for a in asked if isinstance(a.step, HangMasses)]
    assert masses == [0.5, 1.0, 0.5, 0.0] * 4
    assert len(masses) == len(asked)


def test_stop_ends_a_test_waiting_for_the_operator(
    controller: RunController,
) -> None:
    controller.start(
        CalibrationTest(TINY_CALIBRATION),
        SimBench(configuration=Configuration.FREE),
    )
    deadline_s = time.monotonic() + 5.0
    while not any(isinstance(m, AskOperator) for m in controller.poll()):
        assert time.monotonic() < deadline_s
        time.sleep(0.005)
    controller.stop()
    _, end = wait_for_end(controller)
    assert end == Stopped("STOP pressed", end.folder)


def test_continue_with_nothing_asked_does_nothing(
    controller: RunController,
) -> None:
    controller.continue_step()  # no run yet
    controller.start(TorqueConstantTest(QUICK), SimBench())
    controller.continue_step()  # a test that asks nothing
    _, end = wait_for_end(controller)
    assert isinstance(end, Finished)


def test_latest_reading_is_what_the_safety_layer_saw(
    controller: RunController,
) -> None:
    assert controller.latest_reading() is None
    bench = SimBench()
    controller.start(TorqueConstantTest(QUICK), bench)
    wait_for_end(controller)
    reading = controller.latest_reading()
    assert reading is not None
    assert reading.t_s == pytest.approx(bench.clock.now_s())


def test_closing_stops_a_running_test(controller: RunController) -> None:
    controller.start(TorqueConstantTest(), SimBench(speed=1.0))
    assert controller.close()
    _, end = wait_for_end(controller)
    assert end == Stopped("window closed", end.folder)


def test_close_joins_worker_even_when_drive_disable_fails(
    tmp_path: Path,
) -> None:
    # Audit F75: RunController.close() must still join the worker thread
    # when stopping a drive raises an OSError.
    controller = RunController(tmp_path, BOTWHEEL_LIMITS)
    bench = SimBench(speed=1.0)
    controller.start(TorqueConstantTest(), bench)

    def failing_disable() -> None:
        raise OSError("CAN TX timeout")

    bench.drive.disable = failing_disable  # type: ignore[method-assign]
    assert controller.close()
    _, end = wait_for_end(controller)
    assert isinstance(end, Stopped)


def test_stop_and_close_are_safe_before_any_run(
    controller: RunController,
) -> None:
    controller.stop()  # STOP pressed with nothing running
    assert controller.close()
    assert controller.poll() == []


def test_readout_shows_display_units() -> None:
    state = DriveState(
        t_s=0.0,
        iq_a=4.999,
        speed_rad_s=2.0 * math.pi,
        angle_rad=0.0,
        vbus_v=36.04,
        temp_c=33.46,
        ibus_a=0.5,
    )
    assert readout(state) == {
        "Current": "5.00 A",
        "Speed": "60 rpm",
        "Bus": "36.0 V",
        "Temperature": "33.5 °C",
        "Angle": "0.00°",  # no space before a degree of angle
    }


def test_the_angle_is_shown_within_its_turn_with_the_turn() -> None:
    def state(angle_deg: float) -> DriveState:
        return DriveState(
            t_s=0.0,
            iq_a=0.0,
            speed_rad_s=0.0,
            angle_rad=math.radians(angle_deg),
            vbus_v=36.0,
            temp_c=25.0,
            ibus_a=0.0,
        )

    assert readout(state(400.0))["Angle"] == "40.00°"
    assert angle_name(state(400.0)) == "Angle, turn 1"
    assert readout(state(-1.0))["Angle"] == "359.00°"
    assert angle_name(state(-1.0)) == "Angle, turn -1"
    assert angle_name(state(1.33)) == "Angle, turn 0"
    assert angle_name(state(360.0 * 1523 + 12.5)) == "Angle, turn 1,523"


def test_each_test_plots_the_reading_that_moves() -> None:
    # A locked test commands current; in a driven test the motor's
    # drive is off, and its speed is what changes. The thermal test
    # holds one current, so its temperature is what changes. The loop
    # tests move the shaft. The efficiency map steps the current while
    # the absorber holds the speed.
    traces = {test: reading_for(test.trace).title for test in TESTS}
    assert traces == {
        TorqueConstantTest: "Drive current",
        PhaseTest: "Motor temperature",
        BackEmfTest: "Shaft speed",
        CoggingTest: "Shaft speed",
        ShortedDragTest: "Shaft speed",
        ThermalTest: "Motor temperature",
        SpeedLoopTest: "Shaft speed",
        PositionLoopTest: "Shaft speed",
        InertiaFrictionTest: "Shaft speed",
        LoadedSpeedLoopTest: "Shaft speed",
        LoadedPositionLoopTest: "Shaft speed",
        DisturbanceTest: "Shaft speed",
        EfficiencyMapTest: "Drive current",
        CalibrationTest: "Motor temperature",
        CradleResonanceTest: "Drive current",
        CurrentStepTest: "Drive current",
        LockedRigCheck: "Drive current",
        DrivenRigCheck: "Shaft speed",
    }
    with pytest.raises(ValueError, match="no reading called 'torque_nm'"):
        reading_for("torque_nm")


def test_the_window_offers_the_torque_constant_test() -> None:
    assert TorqueConstantTest in TESTS


GROUPED = [test for _, tests in TEST_GROUPS for test in tests]


def test_the_window_groups_every_test_once() -> None:
    # Adding a test to TESTS without a group, or twice, fails here.
    assert sorted(t.name for t in GROUPED) == sorted(t.name for t in TESTS)


def test_each_group_says_how_to_set_the_rig_up() -> None:
    # Decision 033: the window shows it under the setup's name.
    assert list(TEST_SETUPS) == [heading for heading, _ in TEST_GROUPS]
    assert all(TEST_SETUPS.values())


def test_after_the_first_group_each_group_is_one_setup() -> None:
    # Decision 026: the operator sets the rig up once per group.
    setups = [{t.configuration for t in tests} for _, tests in TEST_GROUPS]
    assert all(len(s) == 1 for s in setups[1:])
    assert len(set().union(*setups[1:])) == len(setups) - 1  # all differ


def test_the_groups_follow_rig_day() -> None:
    # Decision 025: the locked check, then the cradle's calibration,
    # then the driven check before the other driven tests; and every
    # test that uses the calibration comes after it (decision 019).
    order = GROUPED.index
    assert order(LockedRigCheck) < order(CalibrationTest)
    for test in GROUPED:
        if test.calibrated_cradle:
            assert order(CalibrationTest) < order(test), test.name
        if test.configuration is Configuration.DRIVEN:
            assert order(DrivenRigCheck) <= order(test), test.name


@pytest.mark.parametrize("test_type", TESTS, ids=lambda t: t.name)
def test_every_listed_test_describes_itself_for_the_window(
    test_type: type[TestProcedure[Any, Any]],
) -> None:
    # The window builds itself from these (Lecture 19, slide 17).
    assert test_type.title
    assert test_type.method
    defaults = {row.name: row.value for row in test_type.params()}
    assert isinstance(test_type.from_params(defaults), test_type)


@pytest.mark.parametrize(
    ("done", "total", "elapsed_s", "text"),
    [
        (0, 55, 0.0, "0 of 55 trials"),
        (1, 55, 10.0, "1 of 55 trials, about 9 min left"),
        (54, 55, 540.0, "54 of 55 trials, about 10 s left"),
        (55, 55, 550.0, "55 of 55 trials"),
    ],
)
def test_progress_gives_the_trial_and_the_time_left(
    done: int, total: int, elapsed_s: float, text: str
) -> None:
    # Decision 004: progress shows the trial and the time left.
    assert progress_text(done, total, elapsed_s) == text


def test_a_test_that_runs_by_the_clock_counts_minutes() -> None:
    text = progress_text(30, 90, 1800.0, "min")
    assert text == "30 of 90 min, about 60 min left"


QUICK_BACK_EMF = BackEmfSettings(
    speeds_rad_s=(rpm(50.0), rpm(100.0), rpm(150.0)),
    trials=1,
    settle_s=0.5,
    record_s=1.0,
)


def test_a_driven_test_runs_within_the_absorbers_limits(
    tmp_path: Path,
) -> None:
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    driven = SimBench(configuration=Configuration.DRIVEN)
    controller.start(BackEmfTest(QUICK_BACK_EMF), driven)
    _, end = wait_for_end(controller)
    assert controller.close()
    assert isinstance(end, Finished)
    assert end.headline.startswith("ke = ")
    assert outcome(end.folder) == "completed"


def test_a_driven_test_needs_the_absorbers_limits(
    controller: RunController,
) -> None:
    driven = SimBench(configuration=Configuration.DRIVEN)
    with pytest.raises(ValueError, match="no limits"):
        controller.start(BackEmfTest(QUICK_BACK_EMF), driven)
    assert not controller.running


def test_a_bench_set_up_for_another_test_is_refused(
    controller: RunController,
) -> None:
    with pytest.raises(ValueError, match="needs the rig driven"):
        controller.start(BackEmfTest(QUICK_BACK_EMF), SimBench())
    assert not controller.running


QUICK_COGGING = CoggingSettings(speed_rpm=5.0, trials=2, settle_s=0.5)


def test_the_cogging_test_runs_on_a_driven_bench(tmp_path: Path) -> None:
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    driven = SimBench(configuration=Configuration.DRIVEN)
    controller.start(CoggingTest(QUICK_COGGING), driven)
    _, end = wait_for_end(controller)
    assert controller.close()
    assert isinstance(end, Finished)
    assert end.headline.startswith("Cogging = ")
    assert outcome(end.folder) == "completed"


@pytest.mark.parametrize(
    ("angle_rad", "expected"),
    [(math.nan, "NaN"), (math.inf, "inf"), (-math.inf, "-inf")],
)
def test_readout_and_angle_name_handle_non_finite_angles(
    angle_rad: float, expected: str
) -> None:
    # Audit F82: NaN or ±inf angle readings must not raise in
    # readout() or angle_name(), and turn_and_angle() raises ValueError.
    state = DriveState(0.0, 0.0, 0.0, angle_rad, 36.0, 25.0, 0.0)
    assert readout(state)["Angle"] == expected
    assert angle_name(state) == "Angle"
    with pytest.raises(ValueError, match="finite"):
        turn_and_angle(math.degrees(angle_rad))


def test_headline_error_emits_stopped_instead_of_dying_silently(
    controller: RunController, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F84: an exception in headline() or passed() must emit
    # Stopped rather than leaving the window stuck on "Running".
    def boom(self: object, result: object) -> str:
        raise ValueError("headline boom")

    monkeypatch.setattr(LockedRigCheck, "headline", boom)
    controller.start(LockedRigCheck(), SimBench())
    _, end = wait_for_end(controller)
    assert isinstance(end, Stopped)
    assert "headline boom" in end.reason


def test_prompting_operator_honors_stop_even_when_continue_fires() -> None:
    # Audit F84: _PromptingOperator must check stopped both before and
    # after waiting so a STOP/Continue race never runs the bench step.
    ran: list[OperatorStep] = []

    class RecordingOp(Operator):
        def carry_out(self, step: OperatorStep) -> None:
            ran.append(step)

    messages: queue.SimpleQueue[Message] = queue.SimpleQueue()
    stopped = True
    op = _PromptingOperator(RecordingOp(), messages, lambda: stopped)
    with pytest.raises(RunStoppedError):
        op.carry_out(ShortPhases(shorted=True))
    assert ran == []
    assert messages.empty()

    # Stop arrives after AskOperator is queued, and answer() fires too.
    stopped = False
    op2 = _PromptingOperator(RecordingOp(), messages, lambda: stopped)

    def stop_and_answer() -> None:
        nonlocal stopped
        time.sleep(0.005)
        stopped = True
        op2.answer()

    t = threading.Thread(target=stop_and_answer)
    t.start()
    with pytest.raises(RunStoppedError):
        op2.carry_out(ShortPhases(shorted=True))
    t.join()
    assert ran == []


def test_start_isolates_new_run_queue_from_unread_prior_messages(
    controller: RunController,
) -> None:
    # Audit F84: starting Run 2 before draining Run 1's unread messages
    # must not leak Run 1's Finished into Run 2's poll().
    controller.start(LockedRigCheck(), SimBench())
    deadline_s = time.monotonic() + 10.0
    while controller.running:
        assert time.monotonic() < deadline_s
        time.sleep(0.01)
    # Do not poll() Run 1's messages before starting Run 2.
    controller.start(TorqueConstantTest(QUICK), SimBench())
    deadline_s = time.monotonic() + 10.0
    while controller.running:
        assert time.monotonic() < deadline_s
        time.sleep(0.01)
    messages = controller.poll()
    finished = [m for m in messages if isinstance(m, Finished)]
    assert len(finished) == 1
    assert finished[0].headline.startswith("Kt = ")


def test_relock_polls_live_angle_on_hardware_bench_and_not_simulator(
    tmp_path: Path,
) -> None:
    # Audit F27: while waiting on Continue during RelockRotor, a
    # non-simulator bench polls SafeDrive.read_state() at ~10 Hz so
    # latest_reading().angle_rad updates live, while SimBench(speed=1.0)
    # makes zero extra read_state() calls.
    class MovingAngleDrive(MotorDrive):
        def __init__(self, clock: WallClock) -> None:
            self._clock = clock
            self.angle_rad = 0.0
            self.enabled = False
            self.iq_a = 0.0

        def enable(self) -> None:
            self.enabled = True

        def disable(self) -> None:
            self.enabled = False
            self.iq_a = 0.0

        def set_current(self, iq_a: float) -> None:
            self.iq_a = iq_a

        def set_velocity(self, speed_rad_s: float) -> None:
            pass

        def set_position(self, angle_rad: float) -> None:
            pass

        def read_state(self) -> DriveState:
            return DriveState(
                self._clock.now_s(),
                self.iq_a,
                0.0,
                self.angle_rad,
                36.0,
                25.0,
                0.0,
            )

        def measure_phase(
            self,
            current_a: float,
            *,
            start_guard: AbstractContextManager[None] | None = None,
        ) -> PhaseMeasurement:
            return PhaseMeasurement(0.8, 1.7e-3)

    class StaticTorque(TorqueSensor):
        def __init__(self, clock: WallClock) -> None:
            self._clock = clock

        def tare(self) -> None:
            pass

        def read_block(self, duration_s: float) -> TorqueSeries:
            now = self._clock.now_s()
            t = np.linspace(max(0.0, now - duration_s), now, 10)
            return TorqueSeries(t, np.zeros_like(t))

    class StubInterlocks:
        def read(self) -> InterlockState:
            return InterlockState(True, True, True)

    class NoopOp(Operator):
        def carry_out(self, step: OperatorStep) -> None:
            pass

    class StubRigBench:
        def __init__(self) -> None:
            self.clock = WallClock()
            self.drive = MovingAngleDrive(self.clock)
            self.closed = False

        def rig(self) -> Rig:
            return Rig(
                drive=self.drive,
                torque=StaticTorque(self.clock),
                clock=self.clock,
                configuration=Configuration.LOCKED,
                operator=NoopOp(),
            )

        def describe(self) -> dict[str, object]:
            return {"type": "rig", "motor": "test"}

        def close(self) -> None:
            self.closed = True

    fast_relock = replace(
        QUICK,
        levels_a=(-1.0, 0.0, 1.0),
        settle_s=0.0,
        record_s=0.25,
        drop_s=0.0,
        lock_angles=2,
    )
    ctrl = RunController(tmp_path / "hw", BOTWHEEL_LIMITS)
    bench = StubRigBench()
    # TorqueConstantTest calls rig.tare() (1.0 s), so allow enough
    # time for the first lock angle to finish.
    ctrl.start(TorqueConstantTest(fast_relock), bench)
    deadline_s = time.monotonic() + 10.0
    relock_step: RelockRotor | None = None
    while relock_step is None:
        assert time.monotonic() < deadline_s
        for msg in ctrl.poll():
            if isinstance(msg, AskOperator) and isinstance(
                msg.step, RelockRotor
            ):
                relock_step = msg.step
                break
        time.sleep(0.01)
    target_rad = math.radians(relock_step.angle_deg)
    bench.drive.angle_rad = target_rad
    # Without pressing Continue, latest_reading().angle_rad must update.
    deadline_s = time.monotonic() + 2.0
    while True:
        latest = ctrl.latest_reading()
        if latest is not None and math.isclose(
            latest.angle_rad, target_rad, abs_tol=1e-6
        ):
            break
        assert time.monotonic() < deadline_s, (
            f"latest_reading stayed at {latest}"
        )
        time.sleep(0.01)
    ctrl.stop()
    wait_for_end(ctrl)
    assert ctrl.close()

    # Companion check: on SimBench(speed=1.0), zero extra read_state()
    # calls occur during the RelockRotor wait.
    sim_ctrl = RunController(tmp_path / "sim", BOTWHEEL_LIMITS)
    sim_bench = SimBench(speed=1.0)
    calls = 0
    orig_read = sim_bench.drive.read_state

    def counting_read() -> DriveState:
        nonlocal calls
        calls += 1
        return orig_read()

    sim_bench.drive.read_state = counting_read  # type: ignore[method-assign]
    sim_ctrl.start(TorqueConstantTest(fast_relock), sim_bench)
    deadline_s = time.monotonic() + 10.0
    while True:
        if any(isinstance(m, AskOperator) for m in sim_ctrl.poll()):
            break
        assert time.monotonic() < deadline_s
        time.sleep(0.01)
    before = calls
    time.sleep(0.25)
    assert calls == before
    sim_ctrl.stop()
    wait_for_end(sim_ctrl)
    assert sim_ctrl.close()


def test_controller_closes_bench_on_finish_safety_stop_and_check_rig_error(
    tmp_path: Path,
) -> None:
    # Audit F85: Bench.close() runs on completion, SafetyStopError,
    # and check_rig() refusal in RunController.start().
    class ClosingBench(SimBench):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.closed = 0

        def close(self) -> None:
            self.closed += 1
            super().close()

    ctrl = RunController(tmp_path, BOTWHEEL_LIMITS)
    # 1. Normal completion.
    ok_bench = ClosingBench()
    ctrl.start(LockedRigCheck(), ok_bench)
    _, end = wait_for_end(ctrl)
    assert isinstance(end, Finished)
    assert ok_bench.closed == 1

    # 2. SafetyStopError.
    unsafe_bench = ClosingBench(lock_holds=False)
    ctrl.start(TorqueConstantTest(QUICK), unsafe_bench)
    _, end = wait_for_end(ctrl)
    assert isinstance(end, Stopped)
    assert unsafe_bench.closed == 1

    # 3. check_rig() failure inside start().
    wrong_bench = ClosingBench(configuration=Configuration.LOCKED)
    with pytest.raises(ValueError, match="needs the rig driven"):
        ctrl.start(BackEmfTest(QUICK_BACK_EMF), wrong_bench)
    assert wrong_bench.closed == 1
    assert ctrl.close()


def test_progress_rounds_before_choosing_minutes_or_seconds() -> None:
    # Audit F87: 9 trials at 6.62 s each leave 59.58 s, which read as
    # "about 60 s left" instead of a minute.
    assert progress_text(1, 10, 6.62) == "1 of 10 trials, about 1 min left"
