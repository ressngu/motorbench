"""Unit tests for what the driven tests share: ramps and readings.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.driven import RAMP_RAD_S2, AbsorberSpeed, rpm
from motorbench.events import AbsorberStates, ListSink
from motorbench.interfaces import MotorDrive, TorqueSensor
from motorbench.procedure import Rig
from motorbench.sim import SimClock


def mocked() -> tuple[Mock, Mock, AbsorberSpeed, ListSink]:
    """An absorber and a motor drive on a simulated clock."""
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    absorber, motor = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    rig = Rig(drive=motor, torque=Mock(spec=TorqueSensor), clock=clock)
    events = ListSink()
    speed = AbsorberSpeed(absorber, rig, period_s=0.1, events=events)
    return absorber, motor, speed, events


def test_rpm_converts_to_rad_s() -> None:
    assert rpm(60.0) == pytest.approx(2.0 * math.pi)


def test_ramp_changes_the_command_at_20_rad_s2_and_stops_exactly() -> None:
    absorber, _, speed, _ = mocked()
    speed.ramp_to(rpm(200.0))
    commands = [call.args[0] for call in absorber.set_velocity.call_args_list]
    steps = np.diff([0.0, *commands])
    assert np.all(np.abs(steps) <= RAMP_RAD_S2 * 0.1 + 1e-12)
    assert commands[-1] == rpm(200.0)
    assert absorber.read_state.call_count == len(commands)  # watched


def test_hold_reads_both_drives_every_period() -> None:
    # Decision 006: the safety layer needs a reading at least every
    # 0.5 s while a drive is enabled.
    absorber, motor, speed, _ = mocked()
    states = speed.hold(0.5)
    assert absorber.read_state.call_count == 5
    assert motor.read_state.call_count == 5
    assert len(states) == 5  # the motor's


def test_the_absorbers_readings_are_sent_out() -> None:
    # Decision 005: the run folder keeps every reading of both drives.
    absorber, _, speed, events = mocked()
    motor_states = speed.ramp_to(rpm(20.0)) + speed.hold(0.3)
    sent = [e for e in events.events if isinstance(e, AbsorberStates)]
    assert len(sent) == 2  # one for the ramp, one for the hold
    readings = [state for event in sent for state in event.states]
    assert len(readings) == len(motor_states) == absorber.read_state.call_count
    assert readings[0] is absorber.read_state.return_value
    assert speed.ramp_to(rpm(20.0)) == []  # already there
    assert len(events.events) == 2  # so nothing more is sent


def test_the_motors_current_ramps_while_the_absorber_holds() -> None:
    # Decision 020: the efficiency map ramps the current at 10 A/s.
    absorber, motor, speed, events = mocked()
    states = speed.ramp_motor_current(2.0, rate_a_s=10.0)
    commands = [call.args[0] for call in motor.set_current.call_args_list]
    assert commands == pytest.approx([1.0, 2.0])  # 1 A each 0.1 s
    assert len(states) == motor.read_state.call_count == 2
    absorber.set_velocity.assert_not_called()  # its speed stays
    assert len(events.events) == 1  # the absorber's readings
    speed.ramp_motor_current(0.0, rate_a_s=40.0)
    assert motor.set_current.call_args_list[-1].args[0] == 0.0
    assert speed.ramp_motor_current(0.0, rate_a_s=40.0) == []
