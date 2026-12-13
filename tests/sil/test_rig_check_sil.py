"""Software-in-the-loop test: the two rig checks (decision 025).

Each check runs through ``record_run()`` on the simulated bench, with
the BotWheel's motor file and the simulated rig's file, as the window
and ``run_every_test.py`` run it. The simulator is built to its
specification, so every check must pass, the run folder must keep to
``docs/run-folders.md`` and the datasheet must still be made with the
rig checks among its runs (audit F90; Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import json
from pathlib import Path

import pytest

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.motors import BOTWHEEL
from motorbench.procedure import TestProcedure
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.rigs import SIMULATED_RIG
from motorbench.run_folder import record_run
from motorbench.sim import SimBench


@pytest.mark.parametrize(
    ("check", "count"), [(LockedRigCheck, 11), (DrivenRigCheck, 13)]
)
def test_each_rig_check_passes_on_the_simulator_through_a_run(
    tmp_path: Path, check: type[TestProcedure[object, object]], count: int
) -> None:
    # Decision 025 and audit F86: 11 locked and 13 driven checks. Until
    # audit F90 the driven check never ran through a run folder, so its
    # passed() and its folder's names were untested.
    test = check()
    bench = SimBench(configuration=test.configuration, seed=1)
    result, folder = record_run(
        test,
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL.limits,
        motor=BOTWHEEL,
        rig_file=SIMULATED_RIG,
    )
    assert test.passed(result)
    assert test.headline(result) == f"All {count} rig checks passed"
    info = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert info["outcome"] == "completed"
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    assert len(summary) >= count
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert folder.name in sheet
