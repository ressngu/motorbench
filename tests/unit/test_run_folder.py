"""Unit tests for run folders (decision 005).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
import subprocess
from dataclasses import asdict, replace
from pathlib import Path
from typing import NoReturn
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.events import DriveStates, Progress, TorqueSamples, TrialRow
from motorbench.interfaces import (
    Clock,
    DriveState,
    MotorDrive,
    RunStoppedError,
    TorqueSensor,
    TorqueSeries,
)
from motorbench.procedure import Rig
from motorbench.run_folder import Run, RunFolder, git_commit, record_run
from motorbench.safety import BOTWHEEL_LIMITS, SafetyLimits
from motorbench.sim import SimBench
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
)

QUICK = TorqueConstantSettings(
    levels_a=(-1.0, 0.0, 1.0), trials=1, settle_s=0.1, record_s=0.2, drop_s=0.1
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
    folder.emit(DriveStates((DriveState(0.1, 2.0, 0.0, 0.0, 36.0, 25.0),)))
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


def test_record_run_notes_how_a_failed_run_ended(tmp_path: Path) -> None:
    torque = Mock(spec=TorqueSensor)
    torque.tare.side_effect = RuntimeError("sensor unplugged")
    rig = Rig(
        drive=Mock(spec=MotorDrive), torque=torque, clock=Mock(spec=Clock)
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
    assert run_json["outcome"] == "stopped: RunStoppedError()"
