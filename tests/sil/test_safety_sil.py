"""Software-in-the-loop tests: the safety layer on the simulated bench.

Each runs the torque-constant test with a fault we would never set up
on the real rig, and checks that the run stops and says why
(decision 006).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import json
from pathlib import Path

import pytest

from motorbench.procedure import TARE_WAIT_S
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS, SafetyStopError
from motorbench.sim import SimBench
from motorbench.torque_constant import TorqueConstantTest


def outcome_of_stopped_run(bench: SimBench, root: Path) -> str:
    """Run the test, expect a safety stop, return run.json's outcome."""
    with pytest.raises(SafetyStopError):
        record_run(
            TorqueConstantTest(),
            bench.rig(),
            root,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
    [folder] = root.iterdir()
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    outcome: str = run["outcome"]
    return outcome


def test_unlocked_rotor_stops_at_the_first_reading(tmp_path: Path) -> None:
    # Decision 001: the shaft must be locked. The rig is set up locked,
    # but the lock is missing (an injected fault).
    bench = SimBench(lock_holds=False)
    outcome = outcome_of_stopped_run(bench, tmp_path)
    assert outcome.startswith("stopped: speed")
    assert bench.clock.now_s() == pytest.approx(TARE_WAIT_S + 0.1)


def test_motor_that_starts_hot_stops_on_temperature(tmp_path: Path) -> None:
    # Back-to-back runs: the motor is still at 99 °C from the last one.
    bench = SimBench(start_temp_c=99.0)
    outcome = outcome_of_stopped_run(bench, tmp_path)
    assert outcome.startswith("stopped: temperature")
    assert bench.motor.winding_c == pytest.approx(100.0, abs=0.5)
