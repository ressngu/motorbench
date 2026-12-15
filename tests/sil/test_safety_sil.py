"""Software-in-the-loop tests: the safety layer on the simulated bench.

Each runs a test with a fault we would never set up
on the real rig, and checks that the run stops and says why
(decision 006).

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and
edited by me.
"""

import json
from pathlib import Path

import pytest

from motorbench.procedure import TARE_WAIT_S
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS, SafetyStopError
from motorbench.shorted_drag import ShortedDragTest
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


def test_hot_shorted_motor_stops_the_absorber(tmp_path: Path) -> None:
    # Audit F98. The shorted winding heats with its drive disabled.
    test = ShortedDragTest()
    bench = SimBench(
        configuration=test.configuration, start_temp_c=115.0, seed=1
    )
    with pytest.raises(SafetyStopError, match="temperature"):
        record_run(
            test,
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
    assert bench.absorber_drive is not None
    assert not bench.absorber_drive.enabled
    [folder] = tmp_path.iterdir()
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert run["outcome"].startswith("stopped: temperature")
