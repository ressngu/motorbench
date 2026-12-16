"""Unit tests for run folders (decision 005).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import csv
import json
import math
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import NoReturn
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.back_emf import BackEmfTest
from motorbench.calibration import CalibrationTest
from motorbench.events import (
    AbsorberStates,
    AngleSamples,
    CurrentSamples,
    DriveStates,
    Event,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
    VoltageSamples,
)
from motorbench.interfaces import (
    AngleSeries,
    Clock,
    CurrentSeries,
    DriveState,
    Lateness,
    MotorDrive,
    Operator,
    RunStoppedError,
    TorqueSensor,
    TorqueSeries,
    VoltageSeries,
)
from motorbench.loop_response import LoadedSpeedLoopTest, SpeedLoopTest
from motorbench.motors import BOTWHEEL as BOTWHEEL_FILE
from motorbench.motors import MotorValues
from motorbench.phase import PhaseTest
from motorbench.procedure import Configuration, Rig, TestProcedure
from motorbench.rig_check import LockedRigCheck
from motorbench.rigs import SIMULATED_RIG, RigFile
from motorbench.run_folder import (
    PACKAGES,
    ROWS_PER_WRITE,
    RUN_FORMAT,
    SWITCH_INTERVAL_S,
    Run,
    RunFolder,
    completed_runs,
    git_commit,
    latest_calibration,
    record_run,
    with_measured_kt,
)
from motorbench.safety import BOTWHEEL_LIMITS, SafetyLimits, SafetyStopError
from motorbench.shorted_drag import (
    SPEED_CAP_RAD_S as SHORTED_SPEED_CAP_RAD_S,
)
from motorbench.shorted_drag import ShortedDragSettings, ShortedDragTest
from motorbench.sim import BOTWHEEL, SimBench, SimClock
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
)

QUICK = TorqueConstantSettings(
    levels_a=(-1.0, 0.0, 1.0),
    trials=1,
    settle_s=0.1,
    record_s=0.2,
    drop_s=0.1,
    lock_angles=1,
)
"""Three short trials of 0.4 s each, so the test runs fast."""


def read_csv(path: Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.reader(file))


def read_json(path: Path) -> dict[str, object]:
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return data


def test_events_are_saved_as_csv_rows(tmp_path: Path) -> None:
    folder = RunFolder(tmp_path / "run")
    series = TorqueSeries(np.array([0.001, 0.002]), np.array([0.1 + 0.2, 1.5]))
    folder.emit(TorqueSamples(series))
    folder.emit(
        DriveStates((DriveState(0.1, 2.0, 0.0, 0.0, 36.0, 25.0, 0.0),))
    )
    folder.emit(TrialRow({"commanded_a": 1.0, "torque_nm": 0.95}))
    folder.emit(Progress(1, 1, "done"))
    folder.close()

    path = tmp_path / "run"
    torque = read_csv(path / "torque_samples.csv")
    assert torque[0] == ["t_s", "torque_nm"]
    assert float(torque[1][1]) == 0.1 + 0.2  # 0.30000000000000004, exactly
    assert read_csv(path / "drive_states.csv")[0][:2] == ["t_s", "iq_a"]
    assert read_csv(path / "trials.csv") == [
        ["commanded_a", "torque_nm"],
        ["1.0", "0.95"],
    ]
    assert len(list(path.iterdir())) == 3  # Progress isn't saved


def test_the_absorbers_readings_are_saved_beside_the_motors(
    tmp_path: Path,
) -> None:
    folder = RunFolder(tmp_path / "run")
    folder.emit(
        DriveStates((DriveState(0.1, 2.0, 3.0, 0.5, 36.0, 25.0, 0.2),))
    )
    folder.emit(
        AbsorberStates((DriveState(0.1, -4.0, 3.0, 0.0, 48.0, 30.0, -0.1),))
    )
    folder.close()
    motor = read_csv(tmp_path / "run" / "drive_states.csv")
    absorber = read_csv(tmp_path / "run" / "absorber_states.csv")
    assert absorber[0] == motor[0]  # the same columns
    assert absorber[1] == ["0.1", "-4.0", "3.0", "0.0", "48.0", "30.0", "-0.1"]
    assert motor[1][1] == "2.0"


def test_voltage_samples_are_saved_as_csv_rows(tmp_path: Path) -> None:
    folder = RunFolder(tmp_path / "run")
    series = VoltageSeries(np.array([0.0, 0.0001]), np.array([1.5, -2.0]))
    folder.emit(VoltageSamples(series))
    folder.close()
    assert read_csv(tmp_path / "run" / "voltage_samples.csv") == [
        ["t_s", "voltage_v"],
        ["0.0", "1.5"],
        ["0.0001", "-2.0"],
    ]


def test_current_samples_are_saved_as_csv_rows(tmp_path: Path) -> None:
    folder = RunFolder(tmp_path / "run")
    series = CurrentSeries(np.array([0.0, 5e-5]), np.array([0.1, 2.5]))
    folder.emit(CurrentSamples(series))
    folder.close()
    assert read_csv(tmp_path / "run" / "current_samples.csv") == [
        ["t_s", "current_a"],
        ["0.0", "0.1"],
        ["5e-05", "2.5"],
    ]


def test_angle_samples_are_saved_as_csv_rows(tmp_path: Path) -> None:
    folder = RunFolder(tmp_path / "run")
    series = AngleSeries(np.array([0.0, 0.001]), np.array([6.25, 6.5]))
    folder.emit(AngleSamples(series))
    folder.close()
    assert read_csv(tmp_path / "run" / "angle_samples.csv") == [
        ["t_s", "angle_rad"],
        ["0.0", "6.25"],
        ["0.001", "6.5"],
    ]


def test_trial_rows_must_keep_the_same_columns(tmp_path: Path) -> None:
    folder = RunFolder(tmp_path / "run")
    folder.emit(TrialRow({"a": 1.0}))
    with pytest.raises(ValueError, match="columns"):
        folder.emit(TrialRow({"b": 1.0}))
    folder.close()
    folder.close()


def test_an_existing_folder_is_never_overwritten(tmp_path: Path) -> None:
    RunFolder(tmp_path / "run").close()
    with pytest.raises(FileExistsError):
        RunFolder(tmp_path / "run")


def test_record_run_saves_conditions_data_and_results(tmp_path: Path) -> None:
    bench = SimBench(seed=1)
    result, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    assert path.name.endswith("_torque_constant")
    run = read_json(path / "run.json")
    assert run["outcome"] == "completed"
    assert run["settings"] == {**vars(QUICK), "levels_a": [-1.0, 0.0, 1.0]}
    assert run["rig"] == bench.describe()
    assert read_json(path / "summary.json")["kt_nm_a"] == result.kt_nm_a
    assert len(read_csv(path / "trials.csv")) == 1 + 3
    assert len(read_csv(path / "torque_samples.csv")) == 1 + 3 * 400
    assert len(read_csv(path / "drive_states.csv")) == 1 + 3 * 4
    assert (path / "plot.png").stat().st_size > 0
    # Decision 029: one tick per reading, none late on the simulator.
    assert run["timing"] == {
        "ticks": 3 * 4,
        "late_max_ms": 0.0,
        "late_p9999_ms": 0.0,
        "late_over_period": 0,
    }


class SwitchInterval(EventSink):
    """Notes Python's thread switch interval while events arrive."""

    def __init__(self) -> None:
        self.seen: set[float] = set()

    def emit(self, event: Event) -> None:
        self.seen.add(sys.getswitchinterval())


@pytest.mark.parametrize("speed", [None, 100.0])
def test_a_real_time_run_shortens_the_switch_interval_for_its_length(
    tmp_path: Path, speed: float | None
) -> None:
    # Decision 029: at Python's default 5 ms the writer could keep the
    # test's thread waiting that long. A simulated run as fast as it
    # can be keeps the default, since its ticks can't be late.
    before = sys.getswitchinterval()
    sink = SwitchInterval()
    bench = SimBench(seed=1, speed=speed)
    record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        sinks=(sink,),
    )
    [during] = sink.seen  # Python keeps it in whole microseconds
    expected = before if speed is None else SWITCH_INTERVAL_S
    assert during == pytest.approx(expected)
    assert sys.getswitchinterval() == before


def test_the_writer_reports_a_failure_at_the_next_event_and_at_close(
    tmp_path: Path,
) -> None:
    folder = RunFolder(tmp_path / "run")
    folder.emit(DriveStates(("not a reading",)))  # type: ignore[arg-type]
    error = folder.close()
    assert isinstance(error, AttributeError)
    with pytest.raises(OSError, match="Writing the run folder"):
        folder.emit(TrialRow({"a": 1.0}))
    assert folder.close() is error  # still safe to call again


def test_a_long_block_is_written_whole_and_in_order(tmp_path: Path) -> None:
    # The writer writes ROWS_PER_WRITE rows at a time, so a block spans
    # many writes; the file must still hold every row, in order.
    folder = RunFolder(tmp_path / "run")
    states = tuple(
        DriveState(0.001 * i, 1.0, 0.0, 0.0, 36.0, 25.0, 0.0)
        for i in range(3 * ROWS_PER_WRITE + 7)
    )
    folder.emit(DriveStates(states[:100]))
    folder.emit(DriveStates(states[100:]))
    assert folder.close() is None
    rows = read_csv(tmp_path / "run" / "drive_states.csv")[1:]
    assert [float(row[0]) for row in rows] == [s.t_s for s in states]


def test_a_failed_write_stops_the_run_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(*_: object) -> NoReturn:
        raise OSError("disk full")

    monkeypatch.setattr(RunFolder, "_write", disk_full)
    bench = SimBench(seed=1)
    with pytest.raises(OSError, match="disk full"):
        record_run(
            TorqueConstantTest(QUICK),
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
    [path] = tmp_path.iterdir()
    outcome = read_json(path / "run.json")["outcome"]
    assert isinstance(outcome, str)
    assert outcome.startswith("stopped: OSError('Writing the run folder")
    assert not (path / "summary.json").exists()


def test_record_run_notes_how_a_failed_run_ended(tmp_path: Path) -> None:
    torque = Mock(spec=TorqueSensor)
    torque.history_s = 60.0
    torque.tare.side_effect = RuntimeError("sensor unplugged")
    clock = Mock(spec=Clock)
    clock.lateness = Lateness()
    rig = Rig(
        drive=Mock(spec=MotorDrive),
        torque=torque,
        clock=clock,
        operator=Mock(spec=Operator),
    )
    with pytest.raises(RuntimeError, match="unplugged"):
        record_run(
            TorqueConstantTest(QUICK),
            rig,
            tmp_path,
            rig_info={},
            limits=BOTWHEEL_LIMITS,
        )
    [path] = tmp_path.iterdir()
    outcome = read_json(path / "run.json")["outcome"]
    assert outcome == "stopped: RuntimeError('sensor unplugged')"
    assert not (path / "summary.json").exists()


class Loosening(TorqueConstantTest):
    """A buggy test that tries to loosen the motor's limits."""

    def safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        return replace(limits, max_temp_c=150.0, max_speed_rad_s=2.0)


def test_record_run_saves_limits_that_a_test_can_only_tighten(
    tmp_path: Path,
) -> None:
    bench = SimBench()
    _, path = record_run(
        Loosening(QUICK),
        bench.rig(),
        tmp_path,
        rig_info={},
        limits=BOTWHEEL_LIMITS,
    )
    limits = read_json(path / "run.json")["limits"]
    assert limits == asdict(replace(BOTWHEEL_LIMITS, max_speed_rad_s=2.0))


def no_git(*args: object, **kwargs: object) -> NoReturn:
    raise FileNotFoundError("git")


def not_a_repository(
    *args: object, **kwargs: object
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["git"], returncode=128, stdout="")


@pytest.mark.parametrize("fake_run", [no_git, not_a_repository])
def test_git_commit_is_unknown_when_git_fails(
    monkeypatch: pytest.MonkeyPatch, fake_run: object
) -> None:
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert git_commit() == "unknown"


def test_stop_disables_the_drive_and_ends_the_run(tmp_path: Path) -> None:
    bench = SimBench()
    run = Run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info={},
        limits=BOTWHEEL_LIMITS,
    )
    run.stop("STOP pressed")  # as if pressed before the first wait
    with pytest.raises(RunStoppedError):
        run.execute()
    assert run.drive.stop_reason == "STOP pressed"
    assert run.folder is not None
    run_json = read_json(run.folder / "run.json")
    assert run_json["outcome"] == "stopped: STOP pressed"


# A driven rig: two drives (decision 007)

ABSORBER_LIMITS = replace(BOTWHEEL_LIMITS, peak_current_a=40.0)
"""Limits for a made-up absorber, different from the motor's."""


class SpinsAtSpeed(TestProcedure[float, float]):
    """Spins the motor with the absorber, as the back-EMF test will."""

    name = "spins"
    title = "Spins"
    method = "Absorber at 10 rad/s"
    configuration = Configuration.DRIVEN

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        return replace(limits, max_speed_rad_s=23.0)

    def settings_dict(self) -> dict[str, object]:
        return {}

    def execute(self, rig: Rig, events: EventSink) -> float:
        assert rig.absorber is not None
        rig.absorber.enable()
        rig.absorber.set_velocity(10.0)
        rig.clock.wait(0.1)
        return rig.absorber.read_state().speed_rad_s

    def analyze(self, data: float) -> float:
        return data

    def summary(self, result: float) -> dict[str, float]:
        return {"speed_rad_s": result}

    def plot(self, result: float, path: Path) -> None:
        path.write_bytes(b"")


def driven_rig(speed_rad_s: float) -> tuple[Rig, Mock, Mock]:
    """A driven rig of mocks; both drives report this shaft speed."""
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    motor, absorber = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    for drive in (motor, absorber):
        drive.read_state.side_effect = lambda: DriveState(
            clock.now_s(), 0.0, speed_rad_s, 0.0, 36.0, 25.0, 0.0
        )
    rig = Rig(
        drive=motor,
        torque=Mock(spec=TorqueSensor),
        clock=clock,
        configuration=Configuration.DRIVEN,
        absorber=absorber,
    )
    return rig, motor, absorber


def test_the_absorber_runs_within_its_own_limits_tightened_by_the_test(
    tmp_path: Path,
) -> None:
    rig, motor, absorber = driven_rig(10.0)
    result, path = record_run(
        SpinsAtSpeed(),
        rig,
        tmp_path,
        rig_info={},
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    assert result == 10.0
    run_json = read_json(path / "run.json")
    assert run_json["configuration"] == "driven"
    assert run_json["absorber_limits"] == asdict(
        replace(ABSORBER_LIMITS, max_speed_rad_s=23.0)
    )
    absorber.set_velocity.assert_called_once_with(10.0)
    motor.disable.assert_called()
    absorber.disable.assert_called()


def test_an_absorber_above_the_tests_speed_stops_both_drives(
    tmp_path: Path,
) -> None:
    # The motor's drive is off, so its readings aren't checked: the
    # absorber's limits guard the shaft (decision 007).
    rig, motor, _ = driven_rig(24.0)
    with pytest.raises(SafetyStopError, match=r"absorber: speed 24\.00"):
        record_run(
            SpinsAtSpeed(),
            rig,
            tmp_path,
            rig_info={},
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
    motor.disable.assert_called()
    [path] = tmp_path.iterdir()
    outcome = read_json(path / "run.json")["outcome"]
    assert outcome == "stopped: absorber: speed 24.00 rad/s is above 23 rad/s"


def test_a_run_needs_limits_for_the_absorber(tmp_path: Path) -> None:
    rig, _, _ = driven_rig(10.0)
    with pytest.raises(ValueError, match="no limits"):
        Run(SpinsAtSpeed(), rig, tmp_path, rig_info={}, limits=BOTWHEEL_LIMITS)
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_rig_is_refused_before_a_folder_is_made(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="needs the rig driven, but it is"):
        Run(
            SpinsAtSpeed(),
            SimBench().rig(),
            tmp_path,
            rig_info={},
            limits=BOTWHEEL_LIMITS,
        )
    assert list(tmp_path.iterdir()) == []


def test_stop_disables_both_drives(tmp_path: Path) -> None:
    rig, motor, absorber = driven_rig(10.0)
    run = Run(
        SpinsAtSpeed(),
        rig,
        tmp_path,
        rig_info={},
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    run.stop("STOP pressed")
    motor.disable.assert_called_once()
    absorber.disable.assert_called_once()
    with pytest.raises(SafetyStopError, match="stopped earlier: STOP"):
        run.execute()
    assert run.folder is not None
    outcome = read_json(run.folder / "run.json")["outcome"]
    assert outcome == "stopped: STOP pressed"


# The cradle's calibration (decision 019)


def save_calibration(
    root: Path,
    rig_info: Mapping[str, object],
    *,
    minute: int,
    sensitivity: float = 2.0,
    outcome: str = "completed",
    rig_file: RigFile | None = None,
    day: int = 4,
) -> Path:
    """Write a calibration's run folder, minus the data."""
    started = datetime(2026, 12, day, 9, minute).astimezone()
    folder = root / f"{started:%Y-%m-%d_%H%M%S}_calibration"
    folder.mkdir(parents=True)
    info: dict[str, object] = {
        "test": "calibration",
        "settings": CalibrationTest().settings_dict(),
        "rig": rig_info,
        "started": started.isoformat(timespec="seconds"),
        "outcome": outcome,
    }
    if rig_file is not None:
        info["rig_file"] = rig_file.record()
    summary = {
        "sensitivity_pos": sensitivity,
        "sensitivity_neg": sensitivity,
        "uncertainty_pct": 0.5,
    }
    (folder / "run.json").write_text(json.dumps(info), encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps(summary), "utf-8")
    return folder


def test_the_newest_calibration_on_this_cradle_applies_to_any_motor(
    tmp_path: Path,
) -> None:
    # Audit F1, decision 031: a calibration belongs to the cradle's arm
    # and load cells, whatever motor is in it.
    rig_info = SimBench().describe()
    cradle = SIMULATED_RIG.cradle
    now = datetime(2026, 12, 4, 10, 0).astimezone()
    assert latest_calibration(tmp_path / "none yet", rig_info, cradle) is None
    save_calibration(tmp_path, rig_info, minute=1, rig_file=SIMULATED_RIG)
    newer = save_calibration(
        tmp_path, {**rig_info, "motor": "U5"}, minute=2, rig_file=SIMULATED_RIG
    )
    save_calibration(
        tmp_path,
        rig_info,
        minute=3,
        outcome="stopped: STOP",
        rig_file=SIMULATED_RIG,
    )
    save_calibration(  # on another arm
        tmp_path,
        rig_info,
        minute=4,
        rig_file=replace(SIMULATED_RIG, cradle=replace(cradle, arm_mm=300.0)),
    )
    save_calibration(  # on the rig, not the simulator
        tmp_path,
        {**rig_info, "type": "odrive"},
        minute=5,
        rig_file=SIMULATED_RIG,
    )
    save_calibration(tmp_path, rig_info, minute=6)  # with no rig file
    found = latest_calibration(tmp_path, rig_info, cradle, now)
    assert found is not None
    assert found.run == newer.name
    # The bench's other settings, such as its seed, don't matter.
    assert (
        latest_calibration(tmp_path, {**rig_info, "seed": 7}, cradle) == found
    )
    # Moving the arm asks for a new calibration.
    moved = replace(cradle, arm_mm=50.0)
    assert latest_calibration(tmp_path, rig_info, moved, now) is None
    # Audit F87: a calibration recorded with positive the other way does
    # not apply, and one recorded without a direction still does.
    turned = replace(SIMULATED_RIG, positive="clockwise")
    save_calibration(tmp_path, rig_info, minute=7, rig_file=turned)
    assert (
        latest_calibration(
            tmp_path, rig_info, cradle, now, positive="counterclockwise"
        )
        == found
    )
    clockwise = latest_calibration(
        tmp_path, rig_info, cradle, now, positive="clockwise"
    )
    assert clockwise is not None
    assert clockwise.run.endswith("090700_calibration")
    # A run with no rig file finds only calibrations made without one.
    plain = latest_calibration(tmp_path, rig_info)
    assert plain is not None
    assert plain.run.endswith("090600_calibration")


def test_a_calibration_older_than_the_rig_allows_doesnt_apply(
    tmp_path: Path,
) -> None:
    rig_info = SimBench().describe()
    save_calibration(
        tmp_path, rig_info, minute=1, day=1, rig_file=SIMULATED_RIG
    )
    cradle = SIMULATED_RIG.cradle  # 30 days
    on_time = datetime(2026, 12, 31, 9, 0).astimezone()
    late = datetime(2026, 12, 31, 9, 2).astimezone()
    assert latest_calibration(tmp_path, rig_info, cradle, on_time) is not None
    assert latest_calibration(tmp_path, rig_info, cradle, late) is None


def test_the_rig_file_narrows_the_bus_guards_the_cradle_and_is_named(
    tmp_path: Path,
) -> None:
    # Decision 031: the supply's window, the cradle's overload at 90% of
    # full scale (audit SAF-2), and run.json names the rig file.
    small = replace(
        SIMULATED_RIG,
        min_bus_v=34.0,
        cradle=replace(SIMULATED_RIG.cradle, full_scale_nm=1.0),
    )
    bench = SimBench(seed=1)
    run = Run(
        TorqueConstantTest(QUICK),  # 1 A: about 0.95 N·m, over 0.9 N·m
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        rig_file=small,
    )
    assert run.limits.min_bus_v == 34.0
    assert run.limits.max_bus_v == BOTWHEEL_LIMITS.max_bus_v
    with pytest.raises(SafetyStopError, match="90% of its 1 N·m full scale"):
        run.execute()
    assert run.folder is not None
    info = read_json(run.folder / "run.json")
    assert info["rig_file"] == small.record()
    outcome = info["outcome"]
    assert isinstance(outcome, str)
    assert outcome.startswith("stopped: cradle ")
    assert not bench.drive.enabled


def test_a_cradle_test_reads_through_the_calibration_and_records_it(
    tmp_path: Path,
) -> None:
    bench = SimBench(seed=1)
    calibration = save_calibration(tmp_path, bench.describe(), minute=1)
    result, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    # The cradle reads true, so dividing by 2 halves Kt: here at one
    # lock angle, 0, where the torque ripple takes 2% off it (decision
    # 027).
    at_zero = 0.98 * BOTWHEEL.kt_nm_a
    assert result.kt_nm_a == pytest.approx(at_zero / 2.0, rel=0.01)
    saved = read_json(path / "run.json")["cradle_calibration"]
    assert isinstance(saved, dict)
    assert saved["run"] == calibration.name
    assert saved["sensitivity_pos"] == 2.0


def test_a_cradle_test_with_no_calibration_says_so(tmp_path: Path) -> None:
    bench = SimBench(seed=1)
    _, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    assert read_json(path / "run.json")["cradle_calibration"] is None


def test_a_test_that_doesnt_measure_with_the_cradle_is_left_alone(
    tmp_path: Path,
) -> None:
    bench = SimBench(seed=1)
    save_calibration(tmp_path, bench.describe(), minute=1)
    run = Run(
        PhaseTest(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    assert run.calibration is None


def test_a_run_names_its_motor_file_and_package_versions(
    tmp_path: Path,
) -> None:
    # Audit item DAT-4: enough to know exactly what made the run.
    bench = SimBench(seed=1)
    _, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        motor=BOTWHEEL_FILE,
    )
    run = read_json(path / "run.json")
    assert run["motor_file"] == {
        "name": "ODrive BotWheel",
        "sha256": BOTWHEEL_FILE.sha256,
    }
    packages = run["packages"]
    assert isinstance(packages, dict)
    assert set(packages) == set(PACKAGES)
    assert packages["numpy"] == np.__version__


def test_a_setting_above_the_motors_limit_is_refused_before_a_folder(
    tmp_path: Path,
) -> None:
    hot = TorqueConstantTest(
        replace(QUICK, levels_a=(-6.0, 0.0, 6.0), current_limit_a=6.0)
    )
    bench = SimBench(seed=1)
    with pytest.raises(ValueError, match="at most 5 A"):
        record_run(
            hot,
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
    assert not list(tmp_path.iterdir())


def test_the_latest_measured_kt_replaces_the_published_one(
    tmp_path: Path,
) -> None:
    # Decision 030, audit F29: the tests that turn current into torque
    # start from the torque-constant test's Kt on this rig and motor.
    bench = SimBench(seed=1)
    info = bench.describe()
    assert with_measured_kt(BOTWHEEL_FILE.values, tmp_path, info) == (
        BOTWHEEL_FILE.values
    )
    result, _ = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=info,
        limits=BOTWHEEL_LIMITS,
    )
    measured = with_measured_kt(BOTWHEEL_FILE.values, tmp_path, info)
    assert measured.kt_nm_a == result.kt_nm_a != BOTWHEEL_FILE.values.kt_nm_a
    other = {**info, "motor": "another motor"}
    assert with_measured_kt(BOTWHEEL_FILE.values, tmp_path, other) == (
        BOTWHEEL_FILE.values
    )


def test_a_run_says_its_format_and_a_newer_one_is_refused(
    tmp_path: Path,
) -> None:
    # Audit item DAT-1: old folders read as before; a folder from a
    # newer motorbench is refused, not misread.
    bench = SimBench(seed=1)
    _, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    info = read_json(path / "run.json")
    assert info["format"] == RUN_FORMAT
    del info["format"]  # as every run before the key
    (path / "run.json").write_text(json.dumps(info), encoding="utf-8")
    assert [run.folder for run in completed_runs(tmp_path)] == [path]
    info["format"] = RUN_FORMAT + 1
    (path / "run.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(ValueError, match="newer than this motorbench's"):
        completed_runs(tmp_path)


@pytest.mark.parametrize(
    ("test", "switches", "message"),
    [
        (
            TorqueConstantTest(QUICK),
            {"e_stop_released": False},
            "Release the E-stop before",
        ),
        (
            TorqueConstantTest(QUICK),
            {"shaft_locked": False},
            "requires the shaft lock",
        ),
        (SpeedLoopTest(), {"shaft_locked": True}, "Remove the shaft lock"),
        (SpeedLoopTest(), {"guard_closed": False}, "Close the guard"),
        (BackEmfTest(), {"guard_closed": False}, "Close the guard"),
        (LoadedSpeedLoopTest(), {"guard_closed": False}, "Close the guard"),
        # Audit F80: the calibration keeps the shaft still, but free.
        (
            CalibrationTest(),
            {"shaft_locked": True},
            "Cradle calibration needs it free. Remove the shaft lock.",
        ),
    ],
    ids=[
        "e-stop",
        "lock out",
        "lock in",
        "guard open (free)",
        "guard open (driven)",
        "guard open (loaded)",
        "lock in (calibration)",
    ],
)
def test_a_start_the_switches_dont_allow_is_refused(
    tmp_path: Path,
    test: TestProcedure[object, object],
    switches: dict[str, bool],
    message: str,
) -> None:
    # Decision 032, audit item SAF-3 and F88: checked before a folder
    # is made.
    bench = SimBench(seed=1, configuration=test.configuration)
    bench.interlocks.state = replace(bench.interlocks.state, **switches)
    with pytest.raises(ValueError, match=message):
        Run(
            test,
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
    assert not list(tmp_path.iterdir())


def test_the_calibration_runs_with_the_guard_open(tmp_path: Path) -> None:
    # Its drives stay off and the masses go on by hand.
    bench = SimBench(seed=1, configuration=CalibrationTest.configuration)
    bench.interlocks.state = replace(
        bench.interlocks.state, guard_closed=False
    )
    Run(
        CalibrationTest(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )


def test_a_rig_file_with_interlocks_needs_a_rig_that_reads_them(
    tmp_path: Path,
) -> None:
    bench = SimBench(seed=1)
    without = replace(bench.rig(), interlocks=None)
    with pytest.raises(ValueError, match="gives none: connect the hub"):
        Run(
            TorqueConstantTest(QUICK),
            without,
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            rig_file=SIMULATED_RIG,
        )


def test_run_stop_requests_clock_stop_even_when_disable_fails(
    tmp_path: Path,
) -> None:
    # Audit F75: Run.stop() must still disable the absorber and signal
    # clock.request_stop() when motor.disable() raises.
    bench = SimBench(seed=1, configuration=Configuration.DRIVEN)
    run = Run(
        BackEmfTest(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    absorber = bench.absorber_drive
    assert absorber is not None
    absorber.enable()

    def failing_disable() -> None:
        raise OSError("CAN TX timeout")

    bench.drive.disable = failing_disable  # type: ignore[method-assign]
    with pytest.raises(OSError, match="CAN TX timeout"):
        run.stop("STOP pressed")
    assert not absorber.enabled
    assert bench.clock.stop_requested


def test_disjoint_bus_window_is_refused_before_a_folder(
    tmp_path: Path,
) -> None:
    # Audit F79: pairing a 48 V motor with a 32 to 40 V rig fails in
    # Run.__init__() before creating any run folder.
    bench = SimBench(seed=1)
    bus_48 = replace(BOTWHEEL_LIMITS, min_bus_v=42.0, max_bus_v=56.0)
    with pytest.raises(ValueError, match="bus voltage window"):
        Run(
            TorqueConstantTest(QUICK),
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=bus_48,
            rig_file=SIMULATED_RIG,
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bad_kt", [-0.951, 0.0, math.nan, math.inf])
def test_with_measured_kt_ignores_invalid_values(
    tmp_path: Path, bad_kt: float
) -> None:
    # Audit F79: non-positive or non-finite saved Kt falls back to the
    # motor file's published Kt.
    bench = SimBench(seed=1)
    info = bench.describe()
    _, path = record_run(
        TorqueConstantTest(QUICK),
        bench.rig(),
        tmp_path,
        rig_info=info,
        limits=BOTWHEEL_LIMITS,
    )
    summary = read_json(path / "summary.json")
    summary["kt_nm_a"] = bad_kt
    (path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    assert with_measured_kt(BOTWHEEL_FILE.values, tmp_path, info) == (
        BOTWHEEL_FILE.values
    )


def test_latest_calibration_uses_rig_quantization_step_not_fluctuation(
    tmp_path: Path,
) -> None:
    # Audit F30 (decision 3.6): CradleCalibration.resolution_nm comes
    # from the rig file's quantization step, not calibration's
    # fluctuation-based summary["resolution_nm"].
    rig_info = SimBench().describe()
    cal_dir = save_calibration(
        tmp_path, rig_info, minute=1, rig_file=SIMULATED_RIG
    )
    summary = read_json(cal_dir / "summary.json")
    summary["resolution_nm"] = 0.00018
    (cal_dir / "summary.json").write_text(
        json.dumps(summary), encoding="utf-8"
    )
    sim_cal = latest_calibration(tmp_path, rig_info, SIMULATED_RIG.cradle)
    assert sim_cal is not None
    assert sim_cal.resolution_nm == 0.0
    quantized_cradle = replace(SIMULATED_RIG.cradle, resolution_nm=0.002)
    hw_cal = latest_calibration(tmp_path, rig_info, quantized_cradle)
    assert hw_cal is not None
    assert hw_cal.resolution_nm == pytest.approx(0.002)


def test_run_propagates_tightened_continuous_current_to_absorber_cap(
    tmp_path: Path,
) -> None:
    # Audit F55: Run.__init__() passes active continuous_current_a into
    # motor_values so ShortedDragTest.absorber_safety_limits() matches
    # check_limits().
    bench = SimBench(seed=1, configuration=Configuration.DRIVEN)
    tight = replace(BOTWHEEL_LIMITS, continuous_current_a=2.0)
    settings = ShortedDragSettings(
        low_speed_rpm=5.0, high_speed_rpm=15.0, speed_step_rpm=5.0
    )
    run = Run(
        ShortedDragTest(settings),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=tight,
        absorber_limits=ABSORBER_LIMITS,
        motor=BOTWHEEL_FILE,
    )
    assert run.absorber_limits is not None
    assert run.absorber_limits.max_speed_rad_s < SHORTED_SPEED_CAP_RAD_S


def test_a_failing_plot_is_not_published_as_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F78: plot.png and summary.json must finish before run.json
    # records outcome == "completed".
    def boom(*_args: object, **_kwargs: object) -> NoReturn:
        raise RuntimeError("plot boom")

    monkeypatch.setattr(LockedRigCheck, "plot", boom)
    bench = SimBench(seed=1)
    with pytest.raises(RuntimeError, match="plot boom"):
        record_run(
            LockedRigCheck(),
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
    [path] = tmp_path.iterdir()
    info = read_json(path / "run.json")
    assert info["outcome"] == "stopped: RuntimeError('plot boom')"
    assert not (path / "plot.png").exists()
    assert not (path / "summary.json").exists()
    assert completed_runs(tmp_path) == []


def test_a_failing_write_json_leaves_the_previous_file_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F78: write_json() writes atomically through a temp file and
    # os.replace() so a mid-write OSError never truncates run.json.
    folder = RunFolder(tmp_path / "run")
    original = {"test": "locked", "outcome": "interrupted"}
    folder.write_json("run.json", original)
    before = (folder.path / "run.json").read_text(encoding="utf-8")

    def partial_fail(
        _obj: object, fp: object, *_args: object, **_kwargs: object
    ) -> NoReturn:
        assert hasattr(fp, "write")
        fp.write('{"partial": ')
        raise OSError("ENOSPC")

    monkeypatch.setattr(json, "dump", partial_fail)
    with pytest.raises(OSError, match="ENOSPC"):
        folder.write_json(
            "run.json", {"test": "locked", "outcome": "completed"}
        )
    folder.close()
    assert (folder.path / "run.json").read_text(encoding="utf-8") == before
    assert list(folder.path.glob("*.tmp")) == []


def test_run_folder_close_closes_every_handle_when_one_raises(
    tmp_path: Path,
) -> None:
    # Audit F78: a close() OSError on one CSV handle must still close
    # every remaining handle and be returned rather than raised.
    folder = RunFolder(tmp_path / "run")
    folder.close()
    first = (folder.path / "first.csv").open("w", encoding="utf-8")
    second = (folder.path / "second.csv").open("w", encoding="utf-8")

    class FailingClose:
        def __init__(self, inner: object) -> None:
            self._inner = inner

        def close(self) -> None:
            assert hasattr(self._inner, "close")
            self._inner.close()
            raise OSError("ENOSPC on close")

    folder._files["first.csv"] = FailingClose(first)  # type: ignore[assignment]
    folder._files["second.csv"] = second
    err = folder.close()
    assert isinstance(err, OSError)
    assert "ENOSPC on close" in str(err)
    assert second.closed
    assert folder._files == {}


def test_same_second_runs_disambiguate_folder_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F78: two fast runs starting within the same wall-clock
    # second must both succeed into distinct folders (... and ..._2).
    fixed = datetime(2026, 12, 12, 10, 0, 0).astimezone()

    class FrozenDatetime:
        @staticmethod
        def now(tz: object = None) -> datetime:
            return fixed

        @staticmethod
        def fromisoformat(value: str) -> datetime:
            return datetime.fromisoformat(value)

    import motorbench.run_folder as rf

    monkeypatch.setattr(rf, "datetime", FrozenDatetime)
    _, first = record_run(
        LockedRigCheck(),
        SimBench(seed=1).rig(),
        tmp_path,
        rig_info=SimBench(seed=1).describe(),
        limits=BOTWHEEL_LIMITS,
    )
    _, second = record_run(
        LockedRigCheck(),
        SimBench(seed=1).rig(),
        tmp_path,
        rig_info=SimBench(seed=1).describe(),
        limits=BOTWHEEL_LIMITS,
    )
    assert first.name == "2026-12-12_100000_rig_check_locked"
    assert second.name == "2026-12-12_100000_rig_check_locked_2"
    assert len(completed_runs(tmp_path)) == 2


def test_completed_runs_skips_corrupt_json_folders(tmp_path: Path) -> None:
    # Audit F78: a truncated or corrupt run.json or summary.json must
    # not brick completed_runs() for healthy runs in the same root.
    bench = SimBench(seed=1)
    _, good = record_run(
        LockedRigCheck(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    corrupt_summary = tmp_path / "2026-12-12_090000_rig_check_locked"
    corrupt_summary.mkdir()
    (corrupt_summary / "run.json").write_text(
        (good / "run.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (corrupt_summary / "summary.json").write_text(
        "{truncated", encoding="utf-8"
    )
    corrupt_run = tmp_path / "2026-12-12_080000_rig_check_locked"
    corrupt_run.mkdir()
    (corrupt_run / "run.json").write_text("", encoding="utf-8")
    (corrupt_run / "summary.json").write_text("{}", encoding="utf-8")
    found = completed_runs(tmp_path)
    assert [run.folder for run in found] == [good]


def test_invalid_unit_records_cannot_become_legacy_evidence(
    tmp_path: Path,
) -> None:
    # F117, decision 035. Only an absent unit field means unassigned.
    rig = SimBench().describe()
    good = save_calibration(tmp_path, rig, minute=1)
    invalid = [{}, {"id": None}, {"id": 42}, {"id": "BW-01", "label": 5}]
    for minute, unit in enumerate(invalid, start=2):
        path = save_calibration(tmp_path, rig, minute=minute) / "run.json"
        info = read_json(path)
        info["unit"] = unit
        path.write_text(json.dumps(info), encoding="utf-8")
    assert [run.folder for run in completed_runs(tmp_path)] == [good]


@pytest.mark.parametrize("bad", [None, math.nan, math.inf])
def test_incomplete_calibration_reports_the_folder(
    tmp_path: Path, bad: float | None
) -> None:
    # F117, decision 031. Validate the newest correction before use.
    rig = SimBench().describe()
    folder = save_calibration(tmp_path, rig, minute=1)
    summary = {}
    if bad is not None:
        summary = read_json(folder / "summary.json")
        summary["sensitivity_pos"] = bad
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(ValueError, match=folder.name):
        latest_calibration(tmp_path, rig)


@pytest.mark.parametrize("silent", [False, True])
def test_cradle_fault_during_settling_stops_within_two_ticks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, silent: bool
) -> None:
    # Audit F99. A brief overload or lost stream begins during settling.
    bench = SimBench(seed=1)
    rig = bench.rig()
    read = rig.torque.read_block
    fault_s = 1.15

    def fault(duration_s: float) -> TorqueSeries:
        block = read(duration_s)
        if silent:
            keep = block.t_s < fault_s
            return TorqueSeries(block.t_s[keep], block.torque_nm[keep])
        block.torque_nm[np.abs(block.t_s - fault_s) < 0.002] = 1000.0
        return block

    monkeypatch.setattr(rig.torque, "read_block", fault)
    run = Run(
        TorqueConstantTest(replace(QUICK, settle_s=0.5)),
        rig,
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        rig_file=SIMULATED_RIG,
    )
    with pytest.raises(SafetyStopError, match="silent" if silent else "90%"):
        run.execute()
    assert fault_s <= bench.clock.now_s() <= fault_s + 0.2
    assert not bench.drive.enabled
