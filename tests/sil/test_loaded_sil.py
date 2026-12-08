"""Software-in-the-loop test: the loop tests under load.

The simulated absorber holds a load torque on the shared shaft while
the motor's drive keeps its loops (decision 014). The load is constant
and the simulated loops never saturate, so a linear model of the
coupled shaft predicts the load step exactly, and the loops' responses
shouldn't change. The tests only see the drives' readings, so this
checks the whole chain (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from pathlib import Path

import numpy as np
import pytest

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.driven import ABSORBER_KT_NM_A
from motorbench.events import ListSink
from motorbench.loop_response import (
    LoadedPositionLoopSettings,
    LoadedPositionLoopTest,
    LoadedSpeedLoopSettings,
    LoadedSpeedLoopTest,
    LoopResult,
    PositionLoopSettings,
    PositionLoopTest,
    SpeedLoopSettings,
    SpeedLoopTest,
)
from motorbench.run_folder import completed_runs, record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import ABSORBER, BOTWHEEL, SimBench, SimMotorDrive

DT_S = 0.001
SHORT = {"trials": 2, "points": 8}


def run_on(
    test: SpeedLoopTest
    | PositionLoopTest
    | LoadedSpeedLoopTest
    | LoadedPositionLoopTest,
) -> LoopResult:
    """Run a test on the simulator in its configuration."""
    bench = SimBench(configuration=test.configuration, seed=1)
    return test.analyze(test.execute(bench.rig(), ListSink()))


def model_load_step(
    load_nm: float, target_rad_s: float
) -> tuple[float, float]:
    """Return the dip and recovery time of the coupled shaft's model.

    Deviations from the steady speed, one 1 ms step at a time, in the
    simulator's order: both drives' current loops, then the shaft. The
    drive is tuned for the whole shaft's inertia, as in the simulator.
    """
    j = BOTWHEEL.inertia_kg_m2 + ABSORBER.inertia_kg_m2
    b = BOTWHEEL.viscous_friction_nm_s_rad + ABSORBER.viscous_friction_nm_s_rad
    bandwidth = 2.0 * math.pi * SimMotorDrive.SPEED_BANDWIDTH_HZ
    kp = bandwidth * j / BOTWHEEL.kt_nm_a
    ki = kp * bandwidth / 5.0
    alpha = 1.0 - math.exp(-BOTWHEEL.current_bandwidth_rad_s * DT_S)
    alpha_load = 1.0 - math.exp(-ABSORBER.current_bandwidth_rad_s * DT_S)
    load_a = -load_nm / ABSORBER_KT_NM_A
    speed = current = integral = absorber_a = 0.0
    errors = []
    for _ in range(2000):
        error = -speed
        integral += error * DT_S
        current += alpha * (kp * error + ki * integral - current)
        absorber_a += alpha_load * (load_a - absorber_a)
        torque = BOTWHEEL.kt_nm_a * current + ABSORBER_KT_NM_A * absorber_a
        speed += DT_S * (torque - b * speed) / j
        errors.append(abs(speed))
    deviation = np.array(errors)
    outside = np.flatnonzero(deviation > 0.05 * target_rad_s)
    return float(deviation.max()), (outside[-1] + 2) * DT_S


def test_the_load_step_matches_the_coupled_shafts_model() -> None:
    test = LoadedSpeedLoopTest(
        LoadedSpeedLoopSettings(load_hold_s=5.0, low_hz=5.0, **SHORT)
    )
    result = run_on(test)
    dip, recovery_s = model_load_step(2.0, test.plan().step)
    summary = test.summary(result)
    assert summary["load_dip_rad_s"] == pytest.approx(dip, rel=0.02)
    assert summary["load_recovery_s"] == pytest.approx(recovery_s, abs=0.005)


def test_a_constant_load_leaves_the_speed_loop_as_it_was() -> None:
    # The drive is tuned for the shaft it turns, and the loop stays
    # linear, so its response is the free loop's (Torres et al. saw
    # real actuators slow under load; the simulator has no such cause).
    loaded = run_on(LoadedSpeedLoopTest(LoadedSpeedLoopSettings(**SHORT)))
    free = run_on(SpeedLoopTest(SpeedLoopSettings(**SHORT)))
    ratio = loaded.response.mean(axis=0) / free.response.mean(axis=0)
    assert np.abs(20.0 * np.log10(np.abs(ratio))).max() < 0.3
    assert np.abs(np.degrees(np.angle(ratio))).max() < 2.0


def test_the_position_loop_holds_its_step_under_load() -> None:
    # The speed loop's integral takes up the load, so the step ends
    # where it was sent, as fast as without the load.
    loaded = LoadedPositionLoopTest(
        LoadedPositionLoopSettings(points=5, low_hz=5.0, trials=2)
    )
    free = PositionLoopTest(
        PositionLoopSettings(points=5, low_hz=5.0, trials=2)
    )
    with_load = loaded.summary(run_on(loaded))
    without = free.summary(run_on(free))
    assert abs(with_load["steady_error_pct"]) < 0.1
    assert with_load["rise_time_s"] == pytest.approx(
        without["rise_time_s"], rel=0.03
    )


def test_a_loaded_run_reaches_the_datasheet(tmp_path: Path) -> None:
    test = LoadedSpeedLoopTest(
        LoadedSpeedLoopSettings(load_hold_s=5.0, low_hz=5.0, **SHORT)
    )
    bench = SimBench(configuration=test.configuration, seed=1)
    _, folder = record_run(
        test,
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    assert (folder / "plot.png").stat().st_size > 0
    (run,) = completed_runs(tmp_path)
    assert run.info["rig"]["configuration"] == "loaded"
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    # Each row names the load it holds for (F18).
    assert "Speed loop under load dip as a 2 N·m load comes on" in sheet
