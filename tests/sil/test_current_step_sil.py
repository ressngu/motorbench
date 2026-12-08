"""Software-in-the-loop test: the current-loop step, Torres et al. LR-1.

The simulated drive's current loop is a first-order lag at 1000 rad/s,
as ODrive tunes its loop to a bandwidth it is given, and the simulated
probe samples its path at 20 kHz (decision 023). The test sees only
the probe, the drive's readings and the cradle, so finding that loop
checks the whole chain (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from pathlib import Path

import pytest

from motorbench.current_step import CurrentStepResult, CurrentStepTest
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench


def stepped(root: Path, lock_angle_rad: float = 0.0) -> CurrentStepResult:
    """Run the test at its defaults on the locked BotWheel."""
    bench = SimBench(seed=1, lock_angle_rad=lock_angle_rad)
    result, _ = record_run(
        CurrentStepTest(),
        bench.rig(),
        root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    return result


def test_the_first_order_loop_is_found_at_every_level(tmp_path: Path) -> None:
    # Rise tau ln 9 = 2.197 ms, bandwidth 1000 / 2 pi = 159.2 Hz,
    # settling tau ln 50 = 3.91 ms, no overshoot. Near the 2% band the
    # current changes slowly, so the probe's noise moves the settling
    # time by up to 0.15 ms. The simulated drive leaves out L di/dt, so
    # the rise doesn't depend on the level.
    result = stepped(tmp_path)
    tau = 1.0 / BOTWHEEL.current_bandwidth_rad_s
    for step in result.steps:
        assert step.rise_s == pytest.approx(tau * math.log(9.0), rel=0.02)
        assert step.settling_s == pytest.approx(tau * math.log(50.0), abs=2e-4)
        assert step.overshoot_pct == 0.0
    summary = CurrentStepTest().summary(result)
    assert summary["bandwidth_hz"] == pytest.approx(
        BOTWHEEL.current_bandwidth_rad_s / (2 * math.pi), rel=0.01
    )
    # Locked at angle 0, where the torque ripple takes 2% off Kt
    # (decision 027). The simulated iron doesn't saturate, so every
    # level's torque per amp is the same.
    ripple = BOTWHEEL.emf_7th_fraction - BOTWHEEL.emf_5th_fraction
    assert summary["torque_per_amp_nm_a"] == pytest.approx(
        BOTWHEEL.kt_nm_a * (1.0 + ripple), rel=2e-3
    )
    for level in ("10", "15"):
        ratio = summary[f"torque_per_amp_ratio_{level}a"]
        half = summary[f"torque_per_amp_ratio_ci95_{level}a"]
        assert abs(ratio - 1.0) < max(half, 1e-3)
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert "| Current-loop bandwidth (0.35 over the 5 A step's rise) |" in (
        sheet
    )


def test_a_probe_on_a_phase_that_carries_nothing_stops_it(
    tmp_path: Path,
) -> None:
    # Locked a sixtieth of a turn on, theta_e is 90°: phase A carries
    # none of the q-axis current.
    with pytest.raises(ValueError, match="turn the rotor a few degrees"):
        stepped(tmp_path, lock_angle_rad=2.0 * math.pi / 60.0)
