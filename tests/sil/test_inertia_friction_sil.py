"""Software-in-the-loop test: the inertia and friction test.

The simulator's free shaft has the BotWheel's assumed inertia and
friction (decision 006). The test only sees the drive's speed and
current, so recovering them checks the whole chain: protocol, records,
friction fit and inertia (decision 013; Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
from pathlib import Path

import pytest

from motorbench.inertia_friction import (
    InertiaFrictionResult,
    InertiaFrictionTest,
)
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench

type Run = tuple[InertiaFrictionTest, InertiaFrictionResult, Path]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """The test at its defaults on the simulated BotWheel."""
    test = InertiaFrictionTest()
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    result, folder = record_run(
        test,
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    return test, result, folder


def test_it_recovers_the_simulated_friction(run: Run) -> None:
    _, result, _ = run
    assert result.coulomb_nm == pytest.approx(
        BOTWHEEL.coulomb_friction_nm, rel=0.02
    )
    assert result.viscous_nm_s_rad == pytest.approx(
        BOTWHEEL.viscous_friction_nm_s_rad, rel=0.03
    )
    assert result.friction_r2 > 0.999


def test_it_recovers_the_simulated_inertia(run: Run) -> None:
    # 0.15% low: the simulator's 1 ms steps make Im(torque / speed) / w
    # equal J (1 - (wT)^2 / 6) - bT, not J (decision 013).
    _, result, _ = run
    assert result.inertia_kg_m2 == pytest.approx(
        BOTWHEEL.inertia_kg_m2, rel=0.003
    )


def test_the_run_folder_keeps_every_point(run: Run) -> None:
    test, result, folder = run
    with (folder / "trials.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 48  # 16 speeds, 3 trials
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    assert summary["inertia_kg_m2"] == result.inertia_kg_m2
    assert (folder / "plot.png").stat().st_size > 0
    assert test.headline(result).startswith("J = 0.00399")
