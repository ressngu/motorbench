"""Software-in-the-loop test: disturbance rejection (decision 015).

The simulated absorber adds a sine torque while the motor's drive
holds an angle. Without Coulomb friction and cogging, the simulator's
coupled shaft is linear, so a model of it, one 1 ms step at a time,
predicts the dynamic stiffness at every frequency. The test only sees
the drives' readings, so this checks the whole chain (Lecture 17,
slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.disturbance import (
    DisturbanceResult,
    DisturbanceSettings,
    DisturbanceTest,
)
from motorbench.driven import ABSORBER_KT_NM_A
from motorbench.events import ListSink
from motorbench.loop_response import (
    LoadedPositionLoopSettings,
    LoadedPositionLoopTest,
    PositionLoopSettings,
    PositionLoopTest,
)
from motorbench.procedure import TestProcedure
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import ABSORBER, BOTWHEEL, SimBench, SimMotorDrive

DT_S = 0.001
LINEAR_MOTOR = replace(
    BOTWHEEL,
    coulomb_friction_nm=0.0,
    cogging_amplitude_nm=0.0,
    emf_5th_fraction=0.0,
    emf_7th_fraction=0.0,
)
"""The BotWheel without the simulator's nonlinear parts: Coulomb
friction, cogging, and the torque ripple of decision 027."""

LINEAR_ABSORBER = replace(ABSORBER, coulomb_friction_nm=0.0)
"""The absorber without Coulomb friction; it has no cogging."""


def held_step(x: NDArray[np.float64], load_a: float) -> NDArray[np.float64]:
    """Advance (speed, angle, current, integral) by one step.

    Deviations from the held angle, in the simulator's order: the
    position and speed loops, the current loop, then the shaft, whose
    new speed moves the angle. The absorber's current is the input, as
    the test reads it. The drive is tuned for the whole shaft's
    inertia, as in the simulator.
    """
    speed, angle, current, integral = x
    j = BOTWHEEL.inertia_kg_m2 + ABSORBER.inertia_kg_m2
    b = BOTWHEEL.viscous_friction_nm_s_rad + ABSORBER.viscous_friction_nm_s_rad
    bandwidth = 2.0 * math.pi * SimMotorDrive.SPEED_BANDWIDTH_HZ
    kp = bandwidth * j / BOTWHEEL.kt_nm_a
    ki = kp * bandwidth / 5.0
    alpha = 1.0 - math.exp(-BOTWHEEL.current_bandwidth_rad_s * DT_S)
    error = -SimMotorDrive.POSITION_GAIN_1_S * angle - speed
    integral += error * DT_S
    current += alpha * (kp * error + ki * integral - current)
    torque = BOTWHEEL.kt_nm_a * current + ABSORBER_KT_NM_A * load_a
    speed += DT_S * (torque - b * speed) / j
    return np.array([speed, angle + DT_S * speed, current, integral])


def model_stiffness(frequency_hz: float) -> complex:
    """Return the model's torque over angle at one frequency.

    The step is linear, x' = A x + B u, so the speed's response to the
    absorber's current is the first state of (I - A/z)^-1 B at
    z = exp(jwT). The angle is the speed over jw, as the test takes it.
    """
    a = np.column_stack([held_step(row, 0.0) for row in np.eye(4)])
    b = held_step(np.zeros(4), 1.0)
    w = 2.0 * math.pi * frequency_hz
    z = np.exp(1j * w * DT_S)
    speed = np.linalg.solve(np.eye(4) - a / z, b)[0]
    return complex(ABSORBER_KT_NM_A * 1j * w / speed)


def run_linear() -> DisturbanceResult:
    """Run the test, two trials, on the linear simulator."""
    test = DisturbanceTest(DisturbanceSettings(trials=2))
    bench = SimBench(
        params=LINEAR_MOTOR,
        absorber=LINEAR_ABSORBER,
        configuration=test.configuration,
        seed=1,
    )
    return test.analyze(test.execute(bench.rig(), ListSink()))


def test_the_stiffness_matches_the_coupled_shafts_model() -> None:
    result = run_linear()
    assert result.kept.all()
    model = np.array([model_stiffness(f) for f in result.frequencies_hz])
    ratio = result.stiffness.mean(axis=0) / model
    assert np.abs(np.abs(ratio) - 1.0).max() < 0.01
    assert np.abs(np.degrees(np.angle(ratio))).max() < 1.0


def test_the_vri_is_the_sine_over_the_lowest_stiffness() -> None:
    # The angle swings most where the stiffness is lowest: A / |K| each
    # way. The start of each sine and the encoder's counts add a bit.
    result = run_linear()
    fine = np.geomspace(1.0, 100.0, 2000)
    lowest = min(abs(model_stiffness(f)) for f in fine)
    expected_rad = 2.0 * DisturbanceSettings().amplitude_nm / lowest
    for vri in result.vri_rad:
        assert vri == pytest.approx(expected_rad, rel=0.05)
    found, at_hz = result.lowest()
    assert found == pytest.approx([lowest] * 2, rel=0.01)
    assert all(abs(f - 3.44) < 0.5 for f in at_hz)  # the model's 3.44 Hz


def test_the_runs_reach_the_datasheet(tmp_path: Path) -> None:
    tests: list[TestProcedure[Any, Any]] = [
        DisturbanceTest(DisturbanceSettings(points=5, trials=2)),
        PositionLoopTest(PositionLoopSettings(points=5, low_hz=5.0, trials=2)),
        LoadedPositionLoopTest(
            LoadedPositionLoopSettings(points=5, low_hz=5.0, trials=2)
        ),
    ]
    for test in tests:
        bench = SimBench(configuration=test.configuration, seed=1)
        record_run(
            test,
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
    # The torque the stiffness comes from is saved with the run.
    (folder,) = tmp_path.glob("*_disturbance")
    with (folder / "absorber_states.csv").open(encoding="utf-8") as file:
        current = [float(row["iq_a"]) for row in csv.DictReader(file)]
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        assert len(current) == sum(1 for _ in file) - 1  # one each period
    amplitude_a = DisturbanceSettings().amplitude_nm / ABSORBER_KT_NM_A
    assert max(current) == pytest.approx(amplitude_a, rel=0.05)
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert "| Lowest dynamic stiffness |" in sheet
    assert "## Load robustness" in sheet
    assert "LRI_RT" in sheet
