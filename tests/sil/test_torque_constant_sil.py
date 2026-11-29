"""Software-in-the-loop tests: the full torque-constant procedure.

Runs Lee et al. (2019)'s protocol once on the simulated BotWheel, with
sensor noise and a run folder, then checks both the result and the
saved files.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
from pathlib import Path

import pytest

from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.torque_constant import (
    TorqueConstantResult,
    TorqueConstantTest,
)

type Run = tuple[SimBench, TorqueConstantResult, Path]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Run the full test once; every test in this file shares it."""
    bench = SimBench(seed=1)
    result, folder = record_run(
        TorqueConstantTest(),
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,  # also checks there are no false stops
    )
    return bench, result, folder


def count_rows(path: Path) -> int:
    with path.open(encoding="utf-8") as file:
        return sum(1 for _ in file) - 1  # minus the header


def test_recovers_the_botwheel_torque_constant(run: Run) -> None:
    bench, result, _ = run
    true_kt = BOTWHEEL.kt_nm_a
    assert result.kt_nm_a == pytest.approx(true_kt, rel=0.02)
    assert abs(result.kt_nm_a - true_kt) < result.kt_ci95_nm_a
    assert result.r_squared > 0.999
    # 1 s to tare, then 55 trials of 9 s, as in the paper
    assert bench.clock.now_s() == pytest.approx(1.0 + 55 * 9.0)


def test_run_folder_keeps_every_sample(run: Run) -> None:
    _, result, folder = run
    assert count_rows(folder / "torque_samples.csv") == 55 * 9000
    assert count_rows(folder / "drive_states.csv") == 55 * 90
    assert count_rows(folder / "trials.csv") == 55
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["kt_nm_a"] == result.kt_nm_a


def test_trials_warm_the_winding_only_a_little(run: Run) -> None:
    # +-5 A is within the 5 A continuous rating (decision 001), so the
    # winding stays far below decision 006's 100 °C limit.
    _, _, folder = run
    path = folder / "drive_states.csv"
    with path.open(encoding="utf-8", newline="") as file:
        temps_c = [float(row["temp_c"]) for row in csv.DictReader(file)]
    assert 25.0 < max(temps_c) < 40.0


def test_trial_rows_have_the_live_plot_columns(run: Run) -> None:
    plot = TorqueConstantTest.live_plot
    assert plot is not None
    _, _, folder = run
    with (folder / "trials.csv").open(encoding="utf-8", newline="") as file:
        header = next(csv.reader(file))
    assert {plot.x, plot.y} <= set(header)
