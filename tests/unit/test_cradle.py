"""Unit tests for the cradle guard (decisions 031 and 032).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.cradle import CradleCalibration, GuardedTorqueSensor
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


def test_an_empty_block_trips_the_run() -> None:
    # Audit F67, decision 032: an empty block when samples were asked
    # for means the hub stream returned nothing.
    sensor = Mock(spec=TorqueSensor)
    sensor.read_block.return_value = TorqueSeries(
        np.array([], dtype=np.float64), np.array([], dtype=np.float64)
    )
    trip = Mock()
    clock = SimClock(lambda _: None)
    guard = GuardedTorqueSensor(sensor, 10.0, trip, clock, 0.1)
    with pytest.raises(SafetyStopError, match="silent"):
        guard.read_block(0.01)
    trip.assert_called_once()


@pytest.mark.parametrize(
    ("t_s", "torque_nm", "message"),
    [
        ([0.99, 1.0], [0.1, math.nan], "non-finite"),
        ([0.99, 1.0], [0.1, math.inf], "non-finite"),
        ([0.99, math.nan], [0.1, 0.1], "non-finite"),
        ([0.99, math.inf], [0.1, 0.1], "non-finite"),
        ([0.99, -math.inf], [0.1, 0.1], "non-finite"),
    ],
    ids=["nan-torque", "inf-torque", "nan-time", "+inf-time", "-inf-time"],
)
def test_non_finite_cradle_samples_or_timestamps_trip_the_run(
    t_s: list[float], torque_nm: list[float], message: str
) -> None:
    # Audit F67: non-finite values bypass plain numeric comparisons.
    sensor = Mock(spec=TorqueSensor)
    sensor.read_block.return_value = TorqueSeries(
        np.array(t_s, dtype=np.float64), np.array(torque_nm, dtype=np.float64)
    )
    clock = SimClock(lambda _: None)
    clock.wait(1.0)
    trip = Mock()
    guard = GuardedTorqueSensor(sensor, 10.0, trip, clock, 0.5)
    with pytest.raises(SafetyStopError, match=message):
        guard.read_block(0.01)
    trip.assert_called_once()


def test_a_future_cradle_timestamp_trips_the_run() -> None:
    # Audit F76, decision 032: a frozen future timestamp must not look
    # fresh forever.
    clock = SimClock(lambda _: None)
    clock.wait(5.0)
    trip = Mock()
    ahead = GuardedTorqueSensor(cradle(0.1, 10.0), 10.0, trip, clock, 0.1)
    with pytest.raises(SafetyStopError, match=r"ahead of the clock"):
        ahead.read_block(0.01)
    trip.assert_called_once()


@pytest.mark.parametrize("bad_u", [math.nan, -1.0, math.inf])
def test_cradle_calibration_rejects_invalid_uncertainty(bad_u: float) -> None:
    # Audit F67: uncertainty_pct must be finite and non-negative.
    with pytest.raises(ValueError, match="uncertainty"):
        CradleCalibration("r", 1.0, 1.0, bad_u, 1.0, 10.0)


@pytest.mark.parametrize("bad_r", [math.nan, -0.001, math.inf])
def test_cradle_calibration_rejects_invalid_resolution(bad_r: float) -> None:
    # Audit F30: quantization step resolution_nm must be finite and
    # non-negative.
    with pytest.raises(ValueError, match="resolution"):
        CradleCalibration("r", 1.0, 1.0, 0.1, 1.0, 10.0, resolution_nm=bad_r)


def test_from_run_uses_quantization_step_not_fluctuation() -> None:
    # Audit F30 (decision 3.6): from_run() takes the rig file's
    # quantization step (default 0.0), not calibration's fluctuation r.
    settings = {
        "top_mass_kg": 5.0,
        "gravity_m_s2": 9.81,
        "arm_mm": 150.0,
        "steps": 5,
    }
    summary = {
        "sensitivity_pos": 1.01,
        "sensitivity_neg": 0.99,
        "uncertainty_pct": 0.2,
        "resolution_nm": 0.00018,
    }
    default = CradleCalibration.from_run("run_a", settings, summary)
    assert default.resolution_nm == 0.0
    quantized = CradleCalibration.from_run(
        "run_a", settings, summary, resolution_nm=0.002
    )
    assert quantized.resolution_nm == pytest.approx(0.002)
