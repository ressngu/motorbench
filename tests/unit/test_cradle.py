"""Unit tests for the cradle guard (decisions 031 and 032).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.cradle import GuardedTorqueSensor
from motorbench.interfaces import TorqueSensor, TorqueSeries
from motorbench.safety import SafetyStopError
from motorbench.sim import SimClock


def cradle(peak_nm: float, newest_s: float) -> Mock:
    """A cradle whose block peaks at peak_nm and ends at newest_s."""
    sensor = Mock(spec=TorqueSensor)
    t_s = np.linspace(newest_s - 0.009, newest_s, 10)
    torque = np.full(10, 0.1)
    torque[3] = peak_nm
    sensor.read_block.return_value = TorqueSeries(t_s, torque)
    return sensor


def test_a_block_within_90_percent_of_full_scale_passes() -> None:
    trip = Mock()
    guard = GuardedTorqueSensor(cradle(-8.99, 0.0), 10.0, trip)
    assert guard.read_block(0.01).torque_nm[3] == -8.99
    trip.assert_not_called()


def test_a_sample_past_90_percent_trips_the_run_and_raises() -> None:
    # Decision 031, audit item SAF-2: the rig plan's 90% of full scale,
    # either way.
    trip = Mock()
    guard = GuardedTorqueSensor(cradle(-9.01, 0.0), 10.0, trip)
    with pytest.raises(SafetyStopError, match=r"9\.01 N·m is above 9 N·m"):
        guard.read_block(0.01)
    trip.assert_called_once()
    assert "90% of its 10 N·m full scale" in trip.call_args.args[0]


def test_a_silent_cradle_trips_the_run() -> None:
    # Decision 032, audit item SAF-4: the hub has stopped sending.
    clock = SimClock(lambda _: None)
    clock.wait(1.0)
    trip = Mock()
    fresh = GuardedTorqueSensor(cradle(0.1, 0.95), 10.0, trip, clock, 0.1)
    fresh.read_block(0.01)  # 50 ms old: allowed
    stale = GuardedTorqueSensor(cradle(0.1, 0.85), 10.0, trip, clock, 0.1)
    with pytest.raises(SafetyStopError, match=r"silent: .* 0\.150 s old"):
        stale.read_block(0.01)
    trip.assert_called_once()


def test_tare_goes_to_the_cradle() -> None:
    sensor = cradle(0.0, 0.0)
    GuardedTorqueSensor(sensor, 10.0, Mock()).tare()
    sensor.tare.assert_called_once()
