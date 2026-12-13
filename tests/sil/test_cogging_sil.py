"""Software-in-the-loop tests: the full cogging procedure.

Runs decision 008's protocol once on the simulated BotWheel, turned by
the simulated absorber, with sensor noise, both drives' safety limits
and a run folder, then checks the result and the saved files.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from motorbench.cogging import SPEED_CAP_RAD_S, CoggingResult, CoggingTest
from motorbench.driven import rpm
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench

type Run = tuple[SimBench, CoggingResult, Path]


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Run the full test once; every test in this file shares it."""
    bench = SimBench(configuration=Configuration.DRIVEN, seed=1)
    result, folder = record_run(
        CoggingTest(),
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,  # also checks there are no false stops
        absorber_limits=ABSORBER_LIMITS,
    )
    return bench, result, folder


def column(folder: Path, name: str, key: str) -> list[float]:
    with (folder / name).open(encoding="utf-8") as file:
        return [float(row[key]) for row in csv.DictReader(file)]


def test_recovers_the_botwheels_cogging(run: Run) -> None:
    _, result, _ = run
    assert result.dominant_order == BOTWHEEL.cogging_order
    true_nm = BOTWHEEL.cogging_amplitude_nm
    assert result.dominant_amplitude_nm == pytest.approx(true_nm, rel=0.02)
    assert result.peak_to_peak_nm == pytest.approx(2 * true_nm, rel=0.05)
    assert result.above_band_nm < 0.01 * true_nm  # nothing past the band


def test_the_drag_on_the_speed_ripple_is_all_that_reads_low(run: Run) -> None:
    # Audit F12: the reading is 0.9% low, nearly all from viscous drag
    # on the speed ripple the cogging makes; adding b times that ripple
    # back, as phasors, leaves only the <0.1% bin-width and noise
    # residual inside the 95% interval (audit F53 shifts seed=1 RNG by
    # 1 s via rig.tare()).
    _, result, _ = run
    true_nm = BOTWHEEL.cogging_amplitude_nm
    assert result.dominant_amplitude_nm < 0.995 * true_nm
    ripple = complex(
        result.speed_ripple_rad_s, result.speed_ripple_quadrature_rad_s
    )
    b = BOTWHEEL.viscous_friction_nm_s_rad
    corrected = abs(result.dominant_amplitude_nm + b * ripple)
    assert corrected == pytest.approx(true_nm, rel=1e-3)
    assert abs(corrected - true_nm) < result.dominant_ci95_nm


def test_drag_is_the_botwheels_friction_at_1_rpm(run: Run) -> None:
    _, result, _ = run
    friction_nm = BOTWHEEL.coulomb_friction_nm + (
        BOTWHEEL.viscous_friction_nm_s_rad * rpm(1.0)
    )
    assert result.drag_nm == pytest.approx(friction_nm, rel=0.02)
    # Audit F53: the cradle is tared before enabling the absorber, so
    # the residual offset is near zero rather than the untared offset.
    assert abs(result.offset_nm) < 0.002


def test_the_speed_swings_but_the_profile_holds(run: Run) -> None:
    # Decision 008: at 1 rpm cogging swings the shaft's speed by more
    # than half, so the angle comes from the encoder, not the clock.
    _, result, folder = run
    speeds = np.array(column(folder, "drive_states.csv", "speed_rad_s"))
    turning = np.abs(speeds) > 0.5 * rpm(1.0)
    swing = np.ptp(np.abs(speeds[turning])) / 2.0
    assert swing > 0.5 * rpm(1.0)
    assert result.speed_rpm == pytest.approx(1.0, rel=1e-3)


def test_the_record_runs_until_the_shaft_is_at_rest(run: Run) -> None:
    # Decision 005: the last ramp, back to rest, is kept too.
    _, _, folder = run
    speeds = column(folder, "drive_states.csv", "speed_rad_s")
    assert abs(speeds[-1]) < 0.1 * rpm(1.0)


def test_the_shaft_stays_far_under_the_cap(run: Run) -> None:
    _, _, folder = run
    speeds = column(folder, "drive_states.csv", "speed_rad_s")
    assert max(abs(s) for s in speeds) < 0.5 * SPEED_CAP_RAD_S


def test_run_folder_keeps_the_angle_and_the_record(run: Run) -> None:
    _, result, folder = run
    run_json = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert run_json["outcome"] == "completed"
    assert run_json["configuration"] == "driven"
    assert run_json["settings"]["max_order"] == 600
    assert run_json["absorber_limits"]["max_speed_rad_s"] == SPEED_CAP_RAD_S
    angle_t = column(folder, "angle_samples.csv", "t_s")
    torque_t = column(folder, "torque_samples.csv", "t_s")
    assert angle_t == torque_t  # the hub's instants
    assert len(angle_t) >= 6 * 60_000  # six passes of 60 s at 1 kHz
    with (folder / "trials.csv").open(encoding="utf-8") as file:
        assert sum(1 for _ in file) - 1 == 6
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["drag_nm"] == result.drag_nm
