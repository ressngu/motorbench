"""Tests that runs saved by v0.25.0 can still be read (audit DAT-2).

``tests/data/runs-0.25.0`` holds the 18 runs that
``scripts/run_every_test.py`` saved at v0.25.0: each ``run.json`` and
``summary.json``, and each CSV file's header. A renamed key that the
datasheet or a lookup reads would break every run saved before it;
these tests catch that.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from conftest import RunFolderContract

from motorbench.controller import TESTS
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.motors import BOTWHEEL
from motorbench.rigs import SIMULATED_RIG
from motorbench.run_folder import (
    completed_runs,
    latest_calibration,
    with_measured_kt,
)

SAVED = Path(__file__).resolve().parents[1] / "data" / "runs-0.25.0"


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    """A copy of the saved runs, so a test may write beside them."""
    return Path(shutil.copytree(SAVED, tmp_path / "runs"))


def info_of(root: Path, test: str) -> dict[str, object]:
    """Return the ``run.json`` of the saved run of ``test``."""
    folder = next(root.glob(f"*_{test}"))
    info: dict[str, object] = json.loads(
        (folder / "run.json").read_text("utf-8")
    )
    return info


def test_the_page_lists_every_test(
    run_folder_contract: RunFolderContract,
) -> None:
    assert set(run_folder_contract.tests) == {test.name for test in TESTS}


def test_there_is_a_saved_run_of_every_test() -> None:
    names = {run.test for run in completed_runs(SAVED)}
    assert names == {test.name for test in TESTS}


@pytest.mark.parametrize(
    "folder", sorted(SAVED.iterdir()), ids=lambda path: path.name[18:]
)
def test_runs_saved_by_v0_25_0_keep_to_the_page(
    folder: Path, run_folder_contract: RunFolderContract
) -> None:
    assert run_folder_contract.folder_problems(folder) == []


def test_the_page_catches_a_renamed_key(
    run_folder_contract: RunFolderContract,
) -> None:
    keys = ["kt_nm_a", "kt_ci95_nm_a", "intercept_nm", "r_squared"]
    keys += ["lock_angles", "kt_ripple_pct", "kt_ripple_ci95_pct"]
    renamed = [*keys[1:], "kt_n_m_a"]
    assert run_folder_contract.problems("torque_constant", keys, {}) == []
    assert run_folder_contract.problems("torque_constant", renamed, {}) == [
        "torque_constant: kt_nm_a missing",
        "torque_constant: kt_n_m_a not on the page",
    ]


def test_older_runs_may_lack_only_the_columns_added_later(
    run_folder_contract: RunFolderContract,
) -> None:
    # Audit F24 added each map point's interval to trials.csv; runs
    # saved before it lack that column, and only that one.
    listed = run_folder_contract.tests["efficiency_map"]
    assert listed.trials is not None
    assert listed.added == {"efficiency_ci95_pct"}
    older = [c for c in listed.trials if c != "efficiency_ci95_pct"]
    keys = sorted(listed.always)
    for columns in (listed.trials, older):
        headers = {"trials.csv": columns}
        assert (
            run_folder_contract.problems("efficiency_map", keys, headers) == []
        )
    short = {"trials.csv": [c for c in older if c != "saturated"]}
    assert run_folder_contract.problems("efficiency_map", keys, short)


def test_the_datasheet_reads_runs_saved_by_v0_25_0(saved: Path) -> None:
    sheet = write_datasheet(
        saved, BOTWHEEL_PUBLISHED, made=datetime(2026, 12, 9, 12, 0)
    ).read_text("utf-8")
    for folder in SAVED.iterdir():
        assert folder.name in sheet
    assert "| 0.95109 ± 0.00080 | N·m/A | 0.951 | +0.0099% |" in sheet
    assert "| 1.09810 ± 0.00012 | V·s/rad |" in sheet
    assert "| Cogging amplitude, less the drag on the ripple" in sheet
    assert "| 84.7 | % |" in sheet


def test_the_measured_kt_lookup_reads_runs_saved_by_v0_25_0() -> None:
    rig = info_of(SAVED, "torque_constant")["rig"]
    assert isinstance(rig, dict)
    values = with_measured_kt(BOTWHEEL.values, SAVED, rig)
    assert values.kt_nm_a == pytest.approx(0.95109, abs=5e-6)


def test_the_calibration_lookup_reads_runs_saved_by_v0_25_0() -> None:
    info = info_of(SAVED, "calibration")
    rig = info["rig"]
    assert isinstance(rig, dict)
    made = datetime.fromisoformat(str(info["started"]))
    cradle = SIMULATED_RIG.cradle
    calibration = latest_calibration(
        SAVED, rig, cradle, now=made + timedelta(days=1)
    )
    assert calibration is not None
    assert calibration.sensitivity_pos == pytest.approx(
        json.loads(
            (next(SAVED.glob("*_calibration")) / "summary.json").read_text(
                "utf-8"
            )
        )["sensitivity_pos"]
    )
    days = cradle.recalibrate_days + 1
    assert (
        latest_calibration(SAVED, rig, cradle, now=made + timedelta(days=days))
        is None
    )
