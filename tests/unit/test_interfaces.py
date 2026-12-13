"""Unit tests for the hardware interfaces.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import dataclasses

import numpy as np
import pytest

from motorbench.interfaces import (
    STATE_FIELDS,
    AngleSeries,
    Clock,
    CurrentSeries,
    DriveState,
    MotorDrive,
    RelockRotor,
    RunStoppedError,
    TorqueSeries,
    VoltageSeries,
    state_values,
    turn_and_angle,
)


class StepClock(Clock):
    """Minimal clock for tests: time only moves when waited on."""

    def __init__(self) -> None:
        super().__init__()
        self._t_s = 0.0

    def now_s(self) -> float:
        return self._t_s

    def wait(self, duration_s: float) -> None:
        if self.stop_requested:
            raise RunStoppedError
        self._t_s += duration_s


def test_incomplete_drive_cannot_be_created() -> None:
    class HalfDrive(MotorDrive):
        def enable(self) -> None:
            pass

    with pytest.raises(TypeError, match="abstract"):
        HalfDrive()  # type: ignore[abstract]


def test_drive_state_is_read_only() -> None:
    state = DriveState(0.0, 1.0, 0.0, 0.0, 36.0, 25.0, 0.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.iq_a = 2.0  # type: ignore[misc]


def test_torque_series_keeps_matching_arrays() -> None:
    series = TorqueSeries(t_s=np.arange(3.0), torque_nm=np.ones(3))
    assert series.torque_nm.mean() == pytest.approx(1.0)


def test_torque_series_rejects_mismatched_arrays() -> None:
    with pytest.raises(ValueError, match="same shape"):
        TorqueSeries(t_s=np.zeros(3), torque_nm=np.zeros(4))


def test_wait_moves_time_until_stop_requested() -> None:
    clock = StepClock()
    clock.wait(1.5)
    assert clock.now_s() == pytest.approx(1.5)

    clock.request_stop()
    assert clock.stop_requested
    with pytest.raises(RunStoppedError):
        clock.wait(1.0)


def test_voltage_series_keeps_matching_arrays() -> None:
    series = VoltageSeries(t_s=np.arange(3.0), voltage_v=np.full(3, 2.0))
    assert series.voltage_v.mean() == pytest.approx(2.0)


def test_voltage_series_rejects_mismatched_arrays() -> None:
    with pytest.raises(ValueError, match="same shape"):
        VoltageSeries(t_s=np.zeros(3), voltage_v=np.zeros(4))


def test_angle_series_keeps_matching_arrays() -> None:
    series = AngleSeries(t_s=np.arange(3.0), angle_rad=np.arange(3.0) * 7.0)
    assert series.angle_rad[-1] == pytest.approx(14.0)  # no wrapping


def test_angle_series_rejects_mismatched_arrays() -> None:
    with pytest.raises(ValueError, match="same shape"):
        AngleSeries(t_s=np.zeros(3), angle_rad=np.zeros(4))


def test_state_values_are_the_fields_in_order() -> None:
    # The run folder's columns and the safety check's NaN test rely
    # on this, in place of the much slower dataclasses.astuple.
    state = DriveState(0.1, 2.0, 3.0, 4.0, 36.0, 25.0, 0.5)
    assert state_values(state) == dataclasses.astuple(state)
    assert STATE_FIELDS == tuple(
        f.name for f in dataclasses.fields(DriveState)
    )


def test_an_angle_splits_into_whole_turns_and_the_rest() -> None:
    assert turn_and_angle(0.0) == (0, 0.0)
    turn, within = turn_and_angle(725.5)
    assert turn == 2
    assert within == pytest.approx(5.5)
    turn, within = turn_and_angle(-1.0)
    assert turn == -1
    assert within == pytest.approx(359.0)
    # Shown to two places, 359.999° would read 360.00°: the next turn.
    assert turn_and_angle(359.999) == (1, 0.0)


def test_a_relock_names_the_angle_as_the_reading_shows_it() -> None:
    first = RelockRotor(turn_deg=1.33, angle_deg=1.33)
    assert "to 1.33° on the Angle reading" in first.instruction
    later = RelockRotor(turn_deg=1.33, angle_deg=361.33)
    assert "to 1.33° (turn 1) on the Angle reading" in later.instruction


def test_a_current_block_needs_a_time_for_every_sample() -> None:
    # Audit F90: as the torque, angle and voltage blocks do.
    with pytest.raises(ValueError, match="same shape"):
        CurrentSeries(np.array([0.0, 0.001]), np.array([1.0]))
