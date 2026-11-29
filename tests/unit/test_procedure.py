"""Unit tests for the procedure base class.

The rig is made of mocks (Lecture 17's test doubles), so these tests
check what ``run()`` does without any physics.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest

from motorbench.events import EventSink, ListSink, Progress
from motorbench.interfaces import Clock, MotorDrive, TorqueSensor
from motorbench.procedure import Rig, TestProcedure
from motorbench.safety import BOTWHEEL_LIMITS


class Passing(TestProcedure[int, str]):
    name = "passing"

    def settings_dict(self) -> dict[str, object]:
        return {}

    def execute(self, rig: Rig, events: EventSink) -> int:
        events.emit(Progress(1, 1, "done"))
        return 42

    def analyze(self, data: int) -> str:
        return f"answer {data}"

    def summary(self, result: str) -> dict[str, float]:
        return {}

    def plot(self, result: str, path: Path) -> None:
        pass


class Failing(Passing):
    name = "failing"

    def execute(self, rig: Rig, events: EventSink) -> int:
        raise RuntimeError("sensor unplugged")


def make_rig(drive: Mock) -> Rig:
    return Rig(
        drive=drive, torque=Mock(spec=TorqueSensor), clock=Mock(spec=Clock)
    )


def test_run_executes_then_analyzes_then_disables() -> None:
    drive = Mock(spec=MotorDrive)
    sink = ListSink()
    assert Passing().run(make_rig(drive), sink) == "answer 42"
    assert sink.events == [Progress(1, 1, "done")]
    drive.disable.assert_called_once()


def test_run_works_with_no_sink() -> None:
    assert Passing().run(make_rig(Mock(spec=MotorDrive))) == "answer 42"


def test_run_disables_the_drive_when_the_test_fails() -> None:
    drive = Mock(spec=MotorDrive)
    with pytest.raises(RuntimeError, match="unplugged"):
        Failing().run(make_rig(drive))
    drive.disable.assert_called_once()


def test_tests_keep_the_motors_limits_by_default() -> None:
    assert Passing().safety_limits(BOTWHEEL_LIMITS) == BOTWHEEL_LIMITS


def test_headline_lists_the_summary_by_default() -> None:
    class Summarized(Passing):
        def summary(self, result: str) -> dict[str, float]:
            return {"kt_nm_a": 0.951234, "r_squared": 0.99999}

    assert (
        Summarized().headline("") == "kt_nm_a = 0.951234, r_squared = 0.99999"
    )


def test_tests_have_no_parameters_or_live_plot_by_default() -> None:
    assert Passing.params() == []
    assert isinstance(Passing.from_params({}), Passing)
    assert Passing.live_plot is None
    with pytest.raises(ValueError, match="'trials' is not a parameter"):
        Passing.from_params({"trials": 5})
