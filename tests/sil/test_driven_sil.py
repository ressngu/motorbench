"""Software-in-the-loop test of the driven configuration (decision 007).

A short run spins the simulated BotWheel with the absorber, through
the safety layer and a run folder, as the back-EMF test will.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import csv
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.events import EventSink, VoltageSamples
from motorbench.interfaces import VoltageSeries
from motorbench.motors import MotorValues
from motorbench.procedure import Configuration, Rig, TestProcedure
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS, SafetyLimits
from motorbench.sim import BOTWHEEL, SimBench

SPEED_RAD_S = 2.0 * math.pi * 200.0 / 60.0
"""200 rpm: the back-EMF test's top speed, 50 Hz electrical."""


class SpinAndListen(TestProcedure[VoltageSeries, float]):
    """Ramps the absorber to 200 rpm and records the motor's voltage."""

    name = "spin_and_listen"
    title = "Spin and listen"
    method = "Absorber at 200 rpm, phases open"
    configuration = Configuration.DRIVEN
    needs_voltage = True

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        return replace(limits, max_speed_rad_s=23.0)  # decision 007

    def settings_dict(self) -> dict[str, object]:
        return {"speed_rad_s": SPEED_RAD_S}

    def execute(self, rig: Rig, events: EventSink) -> VoltageSeries:
        assert rig.absorber is not None
        assert rig.voltage is not None
        rig.absorber.enable()
        target_rad_s = 0.0
        while target_rad_s < SPEED_RAD_S:  # ramp at 20 rad/s^2
            target_rad_s = min(SPEED_RAD_S, target_rad_s + 2.0)
            rig.absorber.set_velocity(target_rad_s)
            rig.clock.wait(0.1)
            rig.absorber.read_state()
        for _ in range(20):  # hold for 2 s
            rig.clock.wait(0.1)
            rig.absorber.read_state()
        series = rig.voltage.read_block(1.0)
        events.emit(VoltageSamples(series))
        return series

    def analyze(self, data: VoltageSeries) -> float:
        """Return ke_ll: the fundamental's amplitude per rad/s."""
        voltage_v = data.voltage_v
        amplitude_v = 2.0 * np.abs(np.fft.rfft(voltage_v)) / voltage_v.size
        return float(amplitude_v[50]) / SPEED_RAD_S  # 50 Hz, 1 s

    def summary(self, result: float) -> dict[str, float]:
        return {"ke_ll_v_s_rad": result}

    def plot(self, result: float, path: Path) -> None:
        path.write_bytes(b"")


def test_a_driven_run_completes_with_every_limit_active(
    tmp_path: Path,
) -> None:
    # No false trips: both drives guarded, the motor's drive off, the
    # shaft at 200 rpm under the 23 rad/s cap.
    bench = SimBench(configuration=Configuration.DRIVEN, seed=5)
    ke_ll, path = record_run(
        SpinAndListen(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    assert ke_ll == pytest.approx(BOTWHEEL.ke_ll_v_s_rad, rel=0.005)
    run = json.loads((path / "run.json").read_text(encoding="utf-8"))
    assert run["outcome"] == "completed"
    assert run["configuration"] == "driven"
    assert run["absorber_limits"]["max_speed_rad_s"] == 23.0
    with (path / "voltage_samples.csv").open(encoding="utf-8") as file:
        assert len(list(csv.reader(file))) == 1 + 1000
