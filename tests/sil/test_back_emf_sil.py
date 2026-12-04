"""Software-in-the-loop tests: the full back-EMF procedure.

Runs decision 007's protocol once on the simulated BotWheel, driven by
the simulated absorber, with sensor noise, both drives' safety limits
and a run folder, then checks the result and the saved files.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
import math
from pathlib import Path

import pytest

from motorbench.back_emf import SPEED_CAP_RAD_S, BackEmfResult, BackEmfTest
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench

type Run = tuple[SimBench, BackEmfResult, Path]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Run the full test once; every test in this file shares it."""
    bench = SimBench(configuration=Configuration.DRIVEN, seed=1)
    result, folder = record_run(
        BackEmfTest(),
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,  # also checks there are no false stops
        absorber_limits=ABSORBER_LIMITS,
    )
    return bench, result, folder


def test_recovers_the_botwheel_back_emf_constant(run: Run) -> None:
    _, result, _ = run
    true_ke = BOTWHEEL.ke_ll_v_s_rad
    assert result.ke_ll_v_s_rad == pytest.approx(true_ke, rel=0.01)
    assert abs(result.ke_ll_v_s_rad - true_ke) < result.ke_ci95_v_s_rad
    assert result.r_squared > 0.999
    assert abs(result.intercept_v) < 0.05  # no offset to explain


def test_kt_from_back_emf_matches_the_torque_constant(run: Run) -> None:
    # Decision 007: within 2%, as the torque-constant test must be.
    _, result, _ = run
    assert result.kt_nm_a == pytest.approx(BOTWHEEL.kt_nm_a, rel=0.02)
    assert result.kv_rpm_v == pytest.approx(8.7, rel=0.01)  # ODrive's


def test_forward_and_reverse_agree(run: Run) -> None:
    _, result, _ = run
    difference = result.ke_forward_v_s_rad - result.ke_reverse_v_s_rad
    assert abs(difference) < 0.005 * result.ke_ll_v_s_rad


def test_thd_describes_the_waveform(run: Run) -> None:
    _, result, _ = run
    built_in = math.hypot(BOTWHEEL.emf_5th_fraction, BOTWHEEL.emf_7th_fraction)
    assert result.thd == pytest.approx(built_in, abs=0.003)


def test_ramping_keeps_the_shaft_well_under_the_cap(run: Run) -> None:
    # A step to 200 rpm overshoots 10%, past the cap, unseen between
    # readings. Ramping at 20 rad/s² overshoots 0.93% (measured), so
    # every reading, ramps included, stays within 2%.
    _, _, folder = run
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        speeds = [
            abs(float(row["speed_rad_s"])) for row in csv.DictReader(file)
        ]
    top_rad_s = 200.0 * 2.0 * math.pi / 60.0
    assert max(speeds) < 1.02 * top_rad_s < SPEED_CAP_RAD_S


def test_the_record_runs_until_the_shaft_is_at_rest(run: Run) -> None:
    # Decision 005: a procedure sends out everything it reads, so the
    # last ramp, back to rest, is kept too.
    _, _, folder = run
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        speeds = [float(row["speed_rad_s"]) for row in csv.DictReader(file)]
    assert abs(speeds[-1]) < 0.01 * SPEED_CAP_RAD_S


def test_run_folder_keeps_both_drives_readings(run: Run) -> None:
    # Decision 005: each period reads both drives, which turn one
    # shaft, so the two files have the same times and speeds.
    _, _, folder = run

    def column(name: str, field: str) -> list[float]:
        with (folder / name).open(encoding="utf-8") as file:
            return [float(row[field]) for row in csv.DictReader(file)]

    for field in ("t_s", "speed_rad_s"):
        assert column("absorber_states.csv", field) == column(
            "drive_states.csv", field
        )
    assert max(column("absorber_states.csv", "iq_a")) > 0.0  # it drove


def test_run_folder_keeps_the_voltage_and_the_record(run: Run) -> None:
    _, result, folder = run
    run_json = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert run_json["outcome"] == "completed"
    assert run_json["configuration"] == "driven"
    assert run_json["absorber_limits"]["max_speed_rad_s"] == SPEED_CAP_RAD_S
    with (folder / "voltage_samples.csv").open(encoding="utf-8") as file:
        rows = sum(1 for _ in file) - 1  # minus the header
    assert rows == 48 * 3000  # 48 trials of 3 s at 1 kHz
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["kt_nm_a"] == result.kt_nm_a
