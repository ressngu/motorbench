"""Software-in-the-loop tests: the full torque-constant procedure.

Runs Lee et al. (2019)'s protocol on the simulated BotWheel at three
lock angles, with sensor noise and a run folder, then checks both the
result and the saved files. One more run, at one angle, shows the bias
the three angles take out (decision 027).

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
    TorqueConstantSettings,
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


RIPPLE = BOTWHEEL.emf_5th_fraction - BOTWHEEL.emf_7th_fraction
"""The simulated BotWheel's torque ripple: 2% of Kt, peak."""


def test_recovers_the_botwheel_torque_constant(run: Run) -> None:
    bench, result, _ = run
    true_kt = BOTWHEEL.kt_nm_a
    assert result.kt_nm_a == pytest.approx(true_kt, rel=0.02)
    assert abs(result.kt_nm_a - true_kt) < result.kt_ci95_nm_a
    assert result.r_squared > 0.999
    # At each angle, 1 s to tare, then 55 trials of 9 s, as in the paper
    assert bench.clock.now_s() == pytest.approx(3 * (1.0 + 55 * 9.0))


def test_measures_the_torque_ripple(run: Run) -> None:
    _, result, _ = run
    assert [round(fit.electrical_deg, 2) for fit in result.angles] == [
        0.0,
        20.25,  # the drive's encoder counts 0.1125° of shaft angle
        40.5,
    ]
    assert abs(result.ripple_pct - 100 * RIPPLE) < result.ripple_ci95_pct


def test_one_lock_angle_is_off_by_the_ripple_there() -> None:
    # Locked at 0, cos 6e = 1, so the slope is Kt (1 - 2%): the bias
    # Lee et al.'s one angle can't see, and the three angles take out.
    bench = SimBench(seed=1)
    result = TorqueConstantTest(TorqueConstantSettings(lock_angles=1)).run(
        bench.rig()
    )
    at_zero = BOTWHEEL.kt_nm_a * (1.0 - RIPPLE)
    assert abs(result.kt_nm_a - at_zero) < result.kt_ci95_nm_a
    assert result.kt_nm_a < BOTWHEEL.kt_nm_a - result.kt_ci95_nm_a


def test_run_folder_keeps_every_sample(run: Run) -> None:
    _, result, folder = run
    assert count_rows(folder / "torque_samples.csv") == 3 * 55 * 9000
    # 90 readings a trial, and one after each of the two relocks
    assert count_rows(folder / "drive_states.csv") == 3 * 55 * 90 + 2
    assert count_rows(folder / "trials.csv") == 3 * 55
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["kt_nm_a"] == result.kt_nm_a
    assert summary["lock_angles"] == 3


def test_trials_warm_the_winding_only_a_little(run: Run) -> None:
    # +-5 A is within the 5 A continuous rating (decision 001), so over
    # the three angles' 25 minutes the winding warms to about 45 °C,
    # far below decision 006's 100 °C limit.
    _, _, folder = run
    path = folder / "drive_states.csv"
    with path.open(encoding="utf-8", newline="") as file:
        temps_c = [float(row["temp_c"]) for row in csv.DictReader(file)]
    assert 25.0 < max(temps_c) < 50.0


def test_trial_rows_have_the_live_plot_columns(run: Run) -> None:
    plot = TorqueConstantTest.live_plot
    assert plot is not None
    _, _, folder = run
    with (folder / "trials.csv").open(encoding="utf-8", newline="") as file:
        header = next(csv.reader(file))
    assert {plot.x, plot.y} <= set(header)
