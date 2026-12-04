"""Software-in-the-loop test: the loop tests on the simulator.

Apart from friction and cogging, the simulator's loops are linear, so
their exact response is known: one 1 ms step of the drive's loops and
the shaft is a linear map. The tests only see the drive's readings, so
matching that model checks the whole chain: protocol, sine fits,
margins and records (decision 012; Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from motorbench.events import ListSink
from motorbench.loop_response import (
    LoopResult,
    PositionLoopSettings,
    PositionLoopTest,
    SpeedLoopSettings,
    SpeedLoopTest,
)
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, MotorParams, SimBench, SimMotorDrive

DT_S = 0.001
P = BOTWHEEL
J, KT, B = P.inertia_kg_m2, P.kt_nm_a, P.viscous_friction_nm_s_rad
BANDWIDTH = 2.0 * math.pi * SimMotorDrive.SPEED_BANDWIDTH_HZ
KP = BANDWIDTH * J / KT
KI = KP * BANDWIDTH / 5.0
"""The simulator's speed-loop gains, tuned for a 10 Hz crossover."""

FRICTIONLESS = replace(
    BOTWHEEL, coulomb_friction_nm=0.0, cogging_amplitude_nm=0.0
)
"""The BotWheel without the simulator's two nonlinear parts."""


def loop_step(
    x: NDArray[np.float64], command: float, position: bool
) -> NDArray[np.float64]:
    """Advance (angle, speed, current, integral) by one step.

    The same order as the simulator: the drive's loops, then the shaft,
    whose new speed moves the angle. Coulomb friction is left out: it
    is constant while the speed keeps its sign.
    """
    angle, speed, current, integral = x
    alpha = 1.0 - math.exp(-P.current_bandwidth_rad_s * DT_S)
    if position:
        command = SimMotorDrive.POSITION_GAIN_1_S * (command - angle)
    error = command - speed
    integral += error * DT_S
    current += alpha * (KP * error + KI * integral - current)
    speed += DT_S * (KT * current - B * speed) / J
    return np.array([angle + DT_S * speed, speed, current, integral])


def model_response(
    frequencies_hz: NDArray[np.float64], position: bool
) -> NDArray[np.complex128]:
    """Return the linear loop's response, C (zI - A)^-1 B at e^(jwT)."""
    a = np.column_stack([loop_step(e, 0.0, position) for e in np.eye(4)])
    b = loop_step(np.zeros(4), 1.0, position)
    c = np.eye(4)[0 if position else 1]
    z = np.exp(2j * math.pi * np.asarray(frequencies_hz) * DT_S)
    return np.array([c @ np.linalg.solve(k * np.eye(4) - a, b) for k in z])


def model_step(position: bool, size: float) -> NDArray[np.float64]:
    """Return the linear loop's step response for 3 s."""
    x = np.zeros(4)
    out = []
    for _ in range(3000):
        x = loop_step(x, size, position)
        out.append(x[0] if position else x[1])
    return np.array(out)


def model_bandwidth_hz(position: bool) -> float:
    """Return the linear loop's -3 dB point, from a fine grid."""
    fine = np.geomspace(0.5, 100.0, 20_000)
    gain_db = 20.0 * np.log10(np.abs(model_response(fine, position)))
    return float(fine[np.flatnonzero(gain_db < -3.0)[0]])


def gap(result: LoopResult, position: bool) -> tuple[float, float]:
    """Return the widest gain (dB) and phase (deg) gaps to the model."""
    ratio = result.response.mean(axis=0) / model_response(
        result.frequencies_hz, position
    )
    return (
        float(np.abs(20.0 * np.log10(np.abs(ratio))).max()),
        float(np.abs(np.degrees(np.angle(ratio))).max()),
    )


def run_on(
    test: SpeedLoopTest | PositionLoopTest, params: MotorParams = BOTWHEEL
) -> LoopResult:
    """Run a test on the simulated free shaft, without a run folder."""
    bench = SimBench(params, configuration=Configuration.FREE, seed=1)
    return test.analyze(test.execute(bench.rig(), ListSink()))


type SpeedRun = tuple[SpeedLoopTest, LoopResult, Path]


@pytest.fixture(scope="module")
def speed(tmp_path_factory: pytest.TempPathFactory) -> SpeedRun:
    """The speed-loop test at its defaults, with two trials."""
    test = SpeedLoopTest(SpeedLoopSettings(trials=2))
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    result, folder = record_run(
        test,
        bench.rig(),
        tmp_path_factory.mktemp("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    return test, result, folder


# The speed loop


def test_the_speed_loop_matches_the_simulators_loop(speed: SpeedRun) -> None:
    # Friction stays constant: the sine keeps the speed above zero.
    _, result, _ = speed
    gain_db, phase_deg = gap(result, position=False)
    assert gain_db < 0.1
    assert phase_deg < 0.5
    assert result.fit_r2.min() > 0.99


def test_its_bandwidth_and_margins_match(speed: SpeedRun) -> None:
    test, result, _ = speed
    s = test.summary(result)
    assert s["bandwidth_hz"] == pytest.approx(
        model_bandwidth_hz(position=False), rel=0.01
    )
    # The gains were tuned for a 10 Hz crossover; the current loop and
    # the 1 ms steps move it a little.
    assert s["crossover_hz"] == pytest.approx(10.0, rel=0.03)
    assert s["phase_margin_deg"] == pytest.approx(75.6, abs=0.5)
    assert "gain_margin_db" not in s  # the phase stays above -180 deg


def test_the_designed_loop_agrees_below_20_hz(speed: SpeedRun) -> None:
    # The continuous loop the gains come from:
    # L = (kp + ki/s) wc / (s + wc) Kt / (J s + b), T = L / (1 + L).
    _, result, _ = speed
    low = result.frequencies_hz <= 20.0
    s = 2j * math.pi * result.frequencies_hz[low]
    wc = P.current_bandwidth_rad_s
    loop = (KP + KI / s) * wc / (s + wc) * KT / (J * s + B)
    ratio = result.response.mean(axis=0)[low] / (loop / (1.0 + loop))
    assert np.abs(20.0 * np.log10(np.abs(ratio))).max() < 0.2
    assert np.abs(np.degrees(np.angle(ratio))).max() < 0.6


def test_the_speed_step_matches_without_friction(speed: SpeedRun) -> None:
    test = SpeedLoopTest(SpeedLoopSettings(trials=2, points=5, low_hz=5.0))
    step = run_on(test, FRICTIONLESS).steps[0]
    size = test.plan().step
    model = model_step(position=False, size=size) / size
    assert step.overshoot_pct == pytest.approx(
        (model.max() - 1.0) * 100.0, abs=0.3
    )
    rise_s = (
        np.flatnonzero(model >= 0.9)[0] - np.flatnonzero(model >= 0.1)[0]
    ) * DT_S
    assert step.rise_s == pytest.approx(rise_s, abs=0.0015)
    # With friction, the step overshoots less.
    _, result, _ = speed
    assert test.summary(result)["overshoot_pct"] < step.overshoot_pct


def test_the_run_folder_keeps_every_reading(speed: SpeedRun) -> None:
    test, result, folder = speed
    with (folder / "trials.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2 * 20
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        readings = sum(1 for _ in file) - 1
    sines = sum(round(7.0 / f / DT_S) for f in test.plan().frequencies_hz)
    assert readings == 2 * (5000 + sines) + 1000
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    assert summary["bandwidth_hz"] == test.summary(result)["bandwidth_hz"]
    assert (folder / "plot.png").stat().st_size > 0
    assert test.headline(result).startswith("Bandwidth 12.")


# The position loop


def test_the_position_loop_matches_without_friction() -> None:
    test = PositionLoopTest(PositionLoopSettings(trials=2, points=12))
    result = run_on(test, FRICTIONLESS)
    gain_db, phase_deg = gap(result, position=True)
    # The encoder's 3200 counts leave the most error where the response
    # is smallest.
    assert gain_db < 0.6
    assert phase_deg < 1.5
    assert test.summary(result)["bandwidth_hz"] == pytest.approx(
        model_bandwidth_hz(position=True), rel=0.03
    )


def test_friction_lowers_the_bandwidth_less_at_larger_amplitudes() -> None:
    # Coulomb friction flips at each reversal, and matters less as the
    # motion grows (Lee et al. saw responses change with amplitude).
    def bandwidth(amplitude_deg: float, high_hz: float) -> float:
        test = PositionLoopTest(
            PositionLoopSettings(
                trials=2,
                points=12,
                amplitude_deg=amplitude_deg,
                high_hz=high_hz,
            )
        )
        return test.summary(run_on(test))["bandwidth_hz"]

    small, large = bandwidth(5.0, 30.0), bandwidth(20.0, 7.5)
    assert small < large < model_bandwidth_hz(position=True)
    assert small > 0.7 * model_bandwidth_hz(position=True)


def test_a_large_position_step_is_limited_by_speed() -> None:
    # 180 deg at the loop's 20 rad/s limit: Torres et al.'s ideal rise
    # time, 0.8 x angle / speed (Eq. 5).
    test = PositionLoopTest(
        PositionLoopSettings(trials=2, points=5, low_hz=5.0)
    )
    s = test.summary(run_on(test))
    limit = SimMotorDrive.POSITION_SPEED_LIMIT_RAD_S
    assert s["rise_time_s"] == pytest.approx(0.8 * math.pi / limit, rel=0.03)
    assert abs(s["steady_error_pct"]) < 0.1
