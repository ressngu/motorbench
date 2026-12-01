"""Unit tests for what the driven tests share: ramps and readings.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.driven import RAMP_RAD_S2, AbsorberSpeed, rpm
from motorbench.interfaces import MotorDrive, TorqueSensor
from motorbench.procedure import Rig
from motorbench.sim import SimClock


def mocked() -> tuple[Mock, Mock, AbsorberSpeed]:
    """An absorber and a motor drive on a simulated clock."""
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    absorber, motor = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    rig = Rig(drive=motor, torque=Mock(spec=TorqueSensor), clock=clock)
    return absorber, motor, AbsorberSpeed(absorber, rig, period_s=0.1)


def test_rpm_converts_to_rad_s() -> None:
    assert rpm(60.0) == pytest.approx(2.0 * math.pi)


def test_ramp_changes_the_command_at_20_rad_s2_and_stops_exactly() -> None:
    absorber, _, speed = mocked()
    speed.ramp_to(rpm(200.0))
    commands = [call.args[0] for call in absorber.set_velocity.call_args_list]
    steps = np.diff([0.0, *commands])
    assert np.all(np.abs(steps) <= RAMP_RAD_S2 * 0.1 + 1e-12)
    assert commands[-1] == rpm(200.0)
    assert absorber.read_state.call_count == len(commands)  # watched


def test_hold_reads_both_drives_every_period() -> None:
    # Decision 006: the safety layer needs a reading at least every
    # 0.5 s while a drive is enabled.
    absorber, motor, speed = mocked()
    states = speed.hold(0.5)
    assert absorber.read_state.call_count == 5
    assert motor.read_state.call_count == 5
    assert len(states) == 5  # the motor's
