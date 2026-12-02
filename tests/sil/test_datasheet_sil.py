"""Software-in-the-loop test: a datasheet from three simulated runs.

Runs the torque-constant, back-EMF and cogging tests on the simulated
BotWheel, with shortened settings, then makes the datasheet from their
run folders, as the window's button does (decision 009).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path
from typing import Any

import pytest

from motorbench.back_emf import BackEmfSettings, BackEmfTest
from motorbench.cogging import CoggingSettings, CoggingTest
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.procedure import Configuration, TestProcedure
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import SimBench
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
)


@pytest.fixture(scope="module")
def datasheet(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Run the three tests, then make the datasheet from their runs."""
    root = tmp_path_factory.mktemp("runs")
    tests: list[tuple[TestProcedure[Any, Any], Configuration]] = [
        (
            TorqueConstantTest(TorqueConstantSettings(trials=2)),
            Configuration.LOCKED,
        ),
        (BackEmfTest(BackEmfSettings(trials=1)), Configuration.DRIVEN),
        (CoggingTest(CoggingSettings(trials=2)), Configuration.DRIVEN),
    ]
    for seed, (test, configuration) in enumerate(tests):
        bench = SimBench(configuration=configuration, seed=seed)
        record_run(
            test,
            bench.rig(),
            root,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
    path = write_datasheet(root, BOTWHEEL_PUBLISHED)
    return path.read_text(encoding="utf-8")


def row(text: str, label: str) -> list[str]:
    """Return a table row's cells, found by its first cell."""
    line = next(
        ln for ln in text.splitlines() if ln.startswith(f"| {label} |")
    )
    return [cell.strip() for cell in line.strip("|").split("|")]


def test_both_kts_agree_with_each_other(datasheet: str) -> None:
    # Two sensors, one constant: the cradle and the voltage probe.
    cells = row(datasheet, "Torque constant")
    assert cells[1] == "Torque constant and Back-EMF constant"
    assert abs(float(cells[3])) <= 1.0  # E_n
    assert cells[4] == "yes"


def test_kv_matches_the_published_value(datasheet: str) -> None:
    cells = row(datasheet, "Speed constant, Kv")
    measured = float(cells[1].split(" ± ")[0])
    assert measured == pytest.approx(8.7, rel=0.01)
    assert cells[3] == "8.7"


def test_cogging_and_drag_are_on_it(datasheet: str) -> None:
    assert row(datasheet, "Main cogging order")[1] == "270"
    assert float(row(datasheet, "Drag torque at 1 rpm")[1]) == (
        pytest.approx(0.060, rel=0.02)
    )


def test_it_shows_every_runs_plot(datasheet: str) -> None:
    plots = [ln for ln in datasheet.splitlines() if ln.startswith("![")]
    assert len(plots) == 3
    assert all(
        Path(ln.split("(")[1].rstrip(")")).name == "plot.png" for ln in plots
    )
