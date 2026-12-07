"""Unit tests for the procedure base class.

The rig is made of mocks (Lecture 17's test doubles), so these tests
check what ``run()`` does without any physics.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from dataclasses import dataclass, replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from motorbench.events import EventSink, ListSink, Progress
from motorbench.interfaces import (
    Clock,
    MotorDrive,
    ShaftEncoder,
    TorqueSensor,
    VoltageSensor,
)
from motorbench.params import check_params, param
from motorbench.procedure import (
    LOCKED_SPEED_RAD_S,
    TARE_WAIT_S,
    Configuration,
    Rig,
    TestProcedure,
    TestWithSettings,
)
from motorbench.safety import BOTWHEEL_LIMITS


class Passing(TestProcedure[int, str]):
    name = "passing"
    title = "Passing"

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


class SpinsTheMotor(Passing):
    """Set up like the back-EMF test: driven, reading the voltage."""

    name = "spins"
    title = "Back-EMF"
    configuration = Configuration.DRIVEN
    needs_voltage = True


class TurnsTheMotorSlowly(Passing):
    """Set up like the cogging test: driven, reading the shaft angle."""

    name = "turns"
    title = "Cogging"
    configuration = Configuration.DRIVEN
    needs_encoder = True


def make_rig(drive: Mock) -> Rig:
    return Rig(
        drive=drive, torque=Mock(spec=TorqueSensor), clock=Mock(spec=Clock)
    )


def driven_rig(
    drive: Mock,
    absorber: Mock,
    *,
    voltage: bool = True,
    encoder: bool = True,
) -> Rig:
    return Rig(
        drive=drive,
        torque=Mock(spec=TorqueSensor),
        clock=Mock(spec=Clock),
        configuration=Configuration.DRIVEN,
        absorber=absorber,
        voltage=Mock(spec=VoltageSensor) if voltage else None,
        encoder=Mock(spec=ShaftEncoder) if encoder else None,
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
    assert SpinsTheMotor().safety_limits(BOTWHEEL_LIMITS) == BOTWHEEL_LIMITS


def test_a_locked_test_stops_if_the_lock_slips() -> None:
    # Every locked test gets the lock-slip limit, without asking for it
    # (decision 006); the rest of the motor's limits stay.
    assert Passing.configuration is Configuration.LOCKED
    assert Passing().safety_limits(BOTWHEEL_LIMITS) == replace(
        BOTWHEEL_LIMITS, max_speed_rad_s=LOCKED_SPEED_RAD_S
    )
    slow = replace(BOTWHEEL_LIMITS, max_speed_rad_s=1.0)
    assert Passing().safety_limits(slow) == slow  # never loosened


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
    assert Passing.datasheet_rows({"kt_nm_a": 0.951}) == []
    with pytest.raises(ValueError, match="'trials' is not a parameter"):
        Passing.from_params({"trials": 5})


# The rig's configuration (decision 007)


def test_run_disables_both_drives_even_if_one_fails() -> None:
    drive, absorber = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    drive.disable.side_effect = RuntimeError("no answer from the drive")
    with pytest.raises(RuntimeError, match="no answer"):
        SpinsTheMotor().run(driven_rig(drive, absorber))
    absorber.disable.assert_called_once()


@pytest.mark.parametrize(
    "configuration", [Configuration.DRIVEN, Configuration.LOADED]
)
def test_a_coupled_rig_needs_its_absorber(
    configuration: Configuration,
) -> None:
    with pytest.raises(ValueError, match=f"A {configuration} rig needs"):
        Rig(
            drive=Mock(spec=MotorDrive),
            torque=Mock(spec=TorqueSensor),
            clock=Mock(spec=Clock),
            configuration=configuration,
        )


def test_only_a_driven_rig_has_the_absorber_coupled() -> None:
    with pytest.raises(ValueError, match="this one is locked"):
        Rig(
            drive=Mock(spec=MotorDrive),
            torque=Mock(spec=TorqueSensor),
            clock=Mock(spec=Clock),
            absorber=Mock(spec=MotorDrive),
        )


def test_an_unknown_configuration_is_refused() -> None:
    with pytest.raises(ValueError, match="sideways"):
        Configuration("sideways")


def test_run_refuses_a_rig_set_up_for_another_test() -> None:
    # Lecture 18, slide 21: validate inputs in one place, before
    # anything moves.
    drive, absorber = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    with pytest.raises(
        ValueError, match="Passing needs the rig locked, but it is driven"
    ):
        Passing().run(driven_rig(drive, absorber))
    assert drive.mock_calls == []
    assert absorber.mock_calls == []


def test_run_refuses_a_rig_without_the_voltage_it_needs() -> None:
    rig = driven_rig(
        Mock(spec=MotorDrive), Mock(spec=MotorDrive), voltage=False
    )
    with pytest.raises(ValueError, match="no voltage sensor"):
        SpinsTheMotor().run(rig)


def test_run_refuses_a_rig_without_the_encoder_it_needs() -> None:
    rig = driven_rig(
        Mock(spec=MotorDrive), Mock(spec=MotorDrive), encoder=False
    )
    with pytest.raises(ValueError, match="no shaft encoder"):
        TurnsTheMotorSlowly().run(rig)


def test_tests_keep_the_absorbers_limits_by_default() -> None:
    limits = Passing().absorber_safety_limits(BOTWHEEL_LIMITS)
    assert limits == BOTWHEEL_LIMITS


def test_the_rig_tares_after_a_second_of_samples() -> None:
    calls: list[str] = []
    clock = Mock()
    clock.wait.side_effect = lambda s: calls.append(f"wait {s:g} s")
    torque = Mock()
    torque.tare.side_effect = lambda: calls.append("tare")
    Rig(drive=Mock(), torque=torque, clock=clock).tare()
    assert calls == [f"wait {TARE_WAIT_S:g} s", "tare"]


# Tests with settings (audit item DES-3)


@dataclass(frozen=True)
class CountSettings:
    trials: int = param(3, label="Trials", low=1, high=9)
    seed: int = 1  # not in the window

    def __post_init__(self) -> None:
        check_params(self)  # as every test's settings do


class Counting(TestWithSettings[int, str, CountSettings]):
    name = "counting"
    title = "Counting"

    @classmethod
    def defaults(cls) -> CountSettings:
        return CountSettings()

    def execute(self, rig: Rig, events: EventSink) -> int:
        return self.settings.trials

    def analyze(self, data: int) -> str:
        return str(data)

    def summary(self, result: str) -> dict[str, float]:
        return {}

    def plot(self, result: str, path: Path) -> None:
        pass


def test_a_test_with_settings_starts_from_its_protocol() -> None:
    assert Counting().settings == CountSettings()
    assert Counting(CountSettings(trials=5)).settings.trials == 5


def test_its_form_record_and_construction_follow_from_its_settings() -> None:
    # Declared once, in defaults(): the window's form shows the param()
    # fields, the run records every field, and the form's values make
    # the test, the rest at their defaults.
    assert [row.name for row in Counting.params()] == ["trials"]
    assert Counting().settings_dict() == {"trials": 3, "seed": 1}
    made = Counting.from_params({"trials": 7})
    assert made.settings == CountSettings(trials=7, seed=1)
    with pytest.raises(ValueError, match="Trials must be from 1 to 9"):
        Counting.from_params({"trials": 12})
