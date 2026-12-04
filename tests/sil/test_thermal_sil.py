"""Software-in-the-loop test: the thermal test on the simulator.

The simulator heats its winding and housing with the two-node model
and the BotWheel's assumed thermal values (decision 006), and reads
the winding through a noisy thermistor. The test only sees the drive's
readings, so recovering those values checks the whole chain: protocol,
records and fit (decision 011; Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
from pathlib import Path

import pytest

from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.thermal import ThermalResult, ThermalSettings, ThermalTest

type Run = tuple[ThermalTest, ThermalResult, Path]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Heat for 40 min and cool for 20, shorter than the default."""
    test = ThermalTest(ThermalSettings(heat_min=40, cool_min=20))
    bench = SimBench(seed=2)
    result, folder = record_run(
        test,
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    return test, result, folder


def test_it_recovers_the_simulated_thermal_values(run: Run) -> None:
    _, result, _ = run
    m = result.model
    assert m.r_wh_k_w == pytest.approx(
        BOTWHEEL.winding_to_housing_k_w, rel=0.03
    )
    assert m.r_ha_k_w == pytest.approx(
        BOTWHEEL.housing_to_ambient_k_w, rel=0.02
    )
    assert m.c_w_j_k == pytest.approx(BOTWHEEL.winding_capacity_j_k, rel=0.05)
    assert m.c_h_j_k == pytest.approx(BOTWHEEL.housing_capacity_j_k, rel=0.03)
    assert m.air_c == pytest.approx(25.0, abs=0.05)


def test_the_continuous_current_matches_the_model(run: Run) -> None:
    # 4.54 A holds the simulated winding at 100 °C (decision 006 says
    # "4.5 A settles at 100 °C"), below ODrive's published 5 A.
    _, result, _ = run
    assert result.continuous_current_a == pytest.approx(4.536, rel=0.01)


def test_the_20_s_peak_current_matches_the_model(run: Run) -> None:
    # At 19.67 A the simulated winding goes from 25 to 100 °C in 20 s.
    _, result, _ = run
    assert result.peak_current_a == pytest.approx(19.67, rel=0.01)


def test_the_run_folder_keeps_every_reading(run: Run) -> None:
    test, result, folder = run
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == len(result.run.t_s) == (30 + 60 * 60) * 4
    with (folder / "trials.csv").open(encoding="utf-8") as file:
        assert len(list(csv.DictReader(file))) == 60  # one a minute
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    assert summary["continuous_current_a"] == result.continuous_current_a
    assert (folder / "plot.png").stat().st_size > 0
    assert test.headline(result).startswith("Continuous current 4.5")


def test_the_winding_stays_well_under_the_limit(run: Run) -> None:
    # 3.5 A for 40 min: far from the 90 °C ceiling and 100 °C limit.
    _, result, _ = run
    assert 50.0 < result.run.temp_c.max() < 60.0
