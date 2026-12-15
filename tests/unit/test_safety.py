"""Unit tests for the safety layer (decision 006).

The wrapped drive is a mock that reports injected readings: faults we
would never create on the real machine (Lecture 17, slides 9-10).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import threading
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from unittest.mock import ANY, Mock

import pytest

from motorbench.interfaces import DriveState, MotorDrive, PhaseMeasurement
from motorbench.safety import (
    BOTWHEEL_LIMITS,
    SafeDrive,
    SafetyLatch,
    SafetyLimits,
    SafetyStopError,
)
from motorbench.sim import SimClock

READ_EVERY_S = 0.1
"""How often the procedures read the drive."""

NORMAL = {
    "iq_a": 0.0,
    "speed_rad_s": 0.0,
    "angle_rad": 0.0,
    "vbus_v": 36.0,
    "temp_c": 25.0,
    "ibus_a": 0.0,
}

type Setup = tuple[SafeDrive, Mock, SimClock]


def report(drive: Mock, clock: SimClock, **values: float) -> None:
    """Make the mock drive report these values, with the time."""
    fields = NORMAL | values
    drive.read_state.side_effect = lambda: DriveState(
        t_s=clock.now_s(), **fields
    )


def setup(**values: float) -> Setup:
    """Wrap a mock drive that reports normal values, except these."""
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    drive = Mock(spec=MotorDrive)
    report(drive, clock, **values)
    return SafeDrive(drive, clock, BOTWHEEL_LIMITS), drive, clock


def hold(setup: Setup, iq_a: float, duration_s: float) -> None:
    """Report a current for a while, reading as often as a test does."""
    safe, drive, clock = setup
    report(drive, clock, iq_a=iq_a)
    for _ in range(round(duration_s / READ_EVERY_S)):
        clock.wait(READ_EVERY_S)
        safe.read_state()


def seconds_until_stop(setup: Setup, iq_a: float) -> float:
    """Hold a current until I^2*t stops the drive; return how long."""
    clock = setup[2]
    start_s = clock.now_s()
    with pytest.raises(SafetyStopError, match="too long"):
        hold(setup, iq_a, 60.0)
    return clock.now_s() - start_s


# Commands


@pytest.mark.parametrize("iq_a", [15.1, -15.1, math.nan])
def test_current_command_above_peak_is_never_sent(iq_a: float) -> None:
    # Lecture 18, slide 16: a rejected command leaves the arm unchanged.
    safe, drive, _ = setup()
    safe.enable()
    with pytest.raises(SafetyStopError, match="current command"):
        safe.set_current(iq_a)
    drive.set_current.assert_not_called()
    drive.disable.assert_called_once()


@pytest.mark.parametrize("speed_rad_s", [-30.1, math.nan])
def test_speed_command_above_limit_is_never_sent(speed_rad_s: float) -> None:
    safe, drive, _ = setup()
    safe.enable()
    with pytest.raises(SafetyStopError, match="speed command"):
        safe.set_velocity(speed_rad_s)
    drive.set_velocity.assert_not_called()


@pytest.mark.parametrize("angle_rad", [math.inf, math.nan])
def test_position_command_must_be_a_number(angle_rad: float) -> None:
    safe, drive, _ = setup()
    safe.enable()
    safe.set_position(1000.0)  # any angle; the speed limit still holds
    drive.set_position.assert_called_once_with(1000.0)
    with pytest.raises(SafetyStopError, match="position command"):
        safe.set_position(angle_rad)
    assert drive.set_position.call_count == 1


# Readings


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ({"temp_c": 100.1}, "temperature"),
        ({"speed_rad_s": -30.1}, "speed"),
        ({"vbus_v": 31.9}, "bus voltage"),
        ({"vbus_v": 40.1}, "bus voltage"),
        ({"temp_c": math.nan}, "NaN"),  # a dead thermistor
        ({"iq_a": math.nan}, "NaN"),
    ],
)
def test_reading_out_of_limits_stops_the_drive(
    fault: dict[str, float], message: str
) -> None:
    safe, drive, clock = setup()
    safe.enable()
    report(drive, clock, **fault)
    with pytest.raises(SafetyStopError, match=message):
        safe.read_state()
    drive.disable.assert_called_once()


def test_values_at_the_limits_are_allowed() -> None:
    safe, drive, clock = setup(temp_c=100.0, speed_rad_s=30.0, vbus_v=40.0)
    safe.enable()
    safe.set_current(-15.0)
    safe.set_velocity(30.0)
    safe.read_state()
    report(drive, clock, vbus_v=32.0)
    safe.read_state()
    assert safe.stop_reason is None


def test_hot_motor_is_not_enabled() -> None:
    # Back-to-back runs: still hot from the last one.
    safe, drive, _ = setup(temp_c=100.1)
    with pytest.raises(SafetyStopError, match="temperature"):
        safe.enable()
    drive.enable.assert_not_called()


# Current over time (I^2*t)


@pytest.mark.parametrize(
    ("iq_a", "allowed_s"), [(15.0, 3.0), (-10.0, 8.0), (7.0, 25.0)]
)
def test_i2t_allows_the_rated_time_above_continuous(
    iq_a: float, allowed_s: float
) -> None:
    # Copley's method with ODrive's ratings: (15^2 - 5^2) * 3 s.
    rig = setup(iq_a=iq_a)
    rig[0].enable()
    stopped_s = seconds_until_stop(rig, iq_a)
    # Never early, and at most one reading late.
    assert allowed_s - 1e-9 < stopped_s < allowed_s + READ_EVERY_S + 1e-9


def test_i2t_never_stops_the_continuous_current() -> None:
    rig = setup(iq_a=5.0)
    rig[0].enable()
    hold(rig, 5.0, 600.0)
    assert rig[0].stop_reason is None


def test_i2t_drains_below_the_continuous_current() -> None:
    rig = setup(iq_a=15.0)
    rig[0].enable()
    hold(rig, 15.0, 2.5)  # 500 of 600 A^2*s
    hold(rig, 0.0, 20.0)  # drains 25 A^2 each second
    hold(rig, 15.0, 2.5)  # would stop if nothing had drained
    assert rig[0].stop_reason is None


def test_i2t_does_not_bank_time_below_zero() -> None:
    rig = setup()
    rig[0].enable()
    hold(rig, 0.0, 60.0)
    # 3 s, plus one reading to see the new current, plus one late
    assert seconds_until_stop(rig, 15.0) < 3.0 + 2 * READ_EVERY_S + 1e-9


def test_no_current_counts_while_disabled() -> None:
    rig = setup(iq_a=10.0)
    safe, drive, clock = rig
    safe.enable()
    hold(rig, 10.0, 5.0)  # 375 of 600 A^2*s
    safe.disable()
    clock.wait(60.0)  # cooling, with no readings
    report(drive, clock, iq_a=0.0)
    safe.enable()
    assert safe.stop_reason is None


def test_lower_continuous_current_is_stricter() -> None:
    # Why strictest() takes the smaller continuous current.
    def allowed_s(limits: SafetyLimits, iq_a: float) -> float:
        excess_a2 = iq_a**2 - limits.continuous_current_a**2
        return limits.i2t_budget_a2s / excess_a2

    lower = replace(BOTWHEEL_LIMITS, continuous_current_a=4.0)
    for iq_a in (6.0, 10.0, 14.9):
        assert allowed_s(lower, iq_a) < allowed_s(BOTWHEEL_LIMITS, iq_a)


# Time between calls


def test_long_gap_between_calls_stops_an_enabled_drive() -> None:
    safe, _, clock = setup()
    clock.wait(10.0)  # gaps don't matter while disabled
    safe.enable()
    clock.wait(0.4)
    safe.read_state()
    clock.wait(0.6)
    with pytest.raises(SafetyStopError, match=r"no drive call for 0\.60 s"):
        safe.read_state()


def test_a_silent_drive_stops_the_run() -> None:
    # Decision 032, audit item SAF-4: a drive whose newest reading is
    # older than the rig file's timeout has gone quiet, on CAN or in
    # its firmware, and nothing it reports can be trusted.
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    drive = Mock(spec=MotorDrive)
    safe = SafeDrive(drive, clock, BOTWHEEL_LIMITS, reading_timeout_s=0.1)
    report(drive, clock)
    safe.enable()
    clock.wait(0.2)
    safe.read_state()  # fresh: timestamped now
    stuck_s = clock.now_s()
    drive.read_state.side_effect = lambda: DriveState(t_s=stuck_s, **NORMAL)
    clock.wait(0.1)
    safe.read_state()  # 0.1 s old: at the limit, still allowed
    clock.wait(0.02)
    with pytest.raises(SafetyStopError, match=r"silent: .* 0\.120 s old"):
        safe.read_state()
    drive.disable.assert_called()


# The latch


def test_after_a_stop_only_disable_and_reads_go_through() -> None:
    # Like an E-stop: stopped operations can't restart until reset
    # (ISO 13850, 4.1.1). Here, reset means starting a new run.
    safe, drive, _ = setup(temp_c=101.0)
    with pytest.raises(SafetyStopError):
        safe.enable()
    with pytest.raises(SafetyStopError, match="stopped earlier"):
        safe.enable()
    with pytest.raises(SafetyStopError, match="stopped earlier"):
        safe.set_current(1.0)
    with pytest.raises(SafetyStopError, match="stopped earlier"):
        safe.set_velocity(1.0)
    with pytest.raises(SafetyStopError, match="stopped earlier"):
        safe.set_position(1.0)
    safe.disable()
    safe.read_state()
    drive.enable.assert_not_called()
    drive.set_current.assert_not_called()
    drive.set_velocity.assert_not_called()
    drive.set_position.assert_not_called()


# Measuring the phases (decision 017)

MEASURED = PhaseMeasurement(0.8, 1.7e-3)


def test_the_phases_are_measured_with_the_drive_off() -> None:
    safe, drive, _ = setup()
    drive.measure_phase.return_value = MEASURED
    assert safe.measure_phase(2.5) is MEASURED
    drive.measure_phase.assert_called_once_with(2.5, start_guard=ANY)
    safe.enable()
    with pytest.raises(RuntimeError, match="disable"):
        safe.measure_phase(2.5)


@pytest.mark.parametrize("current_a", [5.1, 0.0, math.nan])
def test_a_measuring_current_above_continuous_is_never_used(
    current_a: float,
) -> None:
    # Within the continuous current, the I^2*t budget isn't needed.
    safe, drive, _ = setup()
    with pytest.raises(SafetyStopError, match="measuring current"):
        safe.measure_phase(current_a)
    drive.measure_phase.assert_not_called()


def test_a_winding_too_hot_after_measuring_stops_the_run() -> None:
    safe, drive, clock = setup()

    def warm(
        current_a: float, *, start_guard: AbstractContextManager[None]
    ) -> PhaseMeasurement:
        report(drive, clock, temp_c=BOTWHEEL_LIMITS.max_temp_c + 1.0)
        return MEASURED

    drive.measure_phase.side_effect = warm
    with pytest.raises(SafetyStopError, match="temperature"):
        safe.measure_phase(2.5)


def test_readings_go_through_while_the_drive_measures() -> None:
    # The lock is free during the measurement, so the window's readings
    # and STOP aren't held up for its seconds.
    safe, drive, _ = setup()
    safe.read_state()
    read: list[DriveState | None] = []

    def measure(
        current_a: float, *, start_guard: AbstractContextManager[None]
    ) -> PhaseMeasurement:
        window = threading.Thread(
            target=lambda: read.append(safe.last_reading)
        )
        window.start()
        window.join(timeout=1.0)
        return MEASURED

    drive.measure_phase.side_effect = measure
    safe.measure_phase(2.5)
    assert len(read) == 1


def test_stop_from_another_thread_latches() -> None:
    # The GUI's STOP will call stop() from its own thread.
    safe, drive, _ = setup()
    safe.enable()
    gui = threading.Thread(target=safe.stop, args=("STOP pressed",))
    gui.start()
    gui.join()
    drive.disable.assert_called_once()
    with pytest.raises(SafetyStopError, match="STOP pressed"):
        safe.set_current(1.0)
    safe.stop("pressed again")
    assert safe.stop_reason == "STOP pressed"  # the first reason is kept


# Two drives on one latch (decision 007)

type TwoDrives = tuple[SafeDrive, Mock, SafeDrive, Mock, SimClock]


def two_drives() -> TwoDrives:
    """The motor's drive and the absorber's, sharing one latch."""
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    latch = SafetyLatch()
    motor, absorber = Mock(spec=MotorDrive), Mock(spec=MotorDrive)
    report(motor, clock)
    report(absorber, clock)
    return (
        SafeDrive(motor, clock, BOTWHEEL_LIMITS, latch=latch),
        motor,
        SafeDrive(
            absorber, clock, BOTWHEEL_LIMITS, latch=latch, name="absorber"
        ),
        absorber,
        clock,
    )


def test_a_trip_in_the_absorber_stops_both_drives() -> None:
    # Decision 006: once there is an absorber, a trip disables both.
    safe_motor, motor, safe_absorber, absorber, clock = two_drives()
    safe_absorber.enable()
    report(absorber, clock, speed_rad_s=31.0)
    with pytest.raises(SafetyStopError, match=r"^absorber: speed 31\.00"):
        safe_absorber.read_state()
    motor.disable.assert_called_once()
    absorber.disable.assert_called_once()
    with pytest.raises(SafetyStopError, match="stopped earlier: absorber"):
        safe_motor.set_current(1.0)
    motor.set_current.assert_not_called()


def test_a_trip_in_the_motor_stops_the_absorber_too() -> None:
    safe_motor, motor, safe_absorber, absorber, clock = two_drives()
    safe_absorber.enable()
    safe_motor.enable()
    report(motor, clock, temp_c=101.0)
    with pytest.raises(SafetyStopError, match=r"^temperature"):
        safe_motor.read_state()
    absorber.disable.assert_called_once()
    with pytest.raises(SafetyStopError, match="stopped earlier: temperature"):
        safe_absorber.set_velocity(5.0)
    absorber.set_velocity.assert_not_called()


def test_stop_from_another_thread_stops_both_drives() -> None:
    safe_motor, motor, safe_absorber, absorber, _ = two_drives()
    safe_absorber.enable()
    gui = threading.Thread(target=safe_motor.stop, args=("STOP pressed",))
    gui.start()
    gui.join()
    motor.disable.assert_called_once()
    absorber.disable.assert_called_once()
    assert safe_absorber.stop_reason == "STOP pressed"


# Combining limits


def test_strictest_keeps_the_stricter_of_each_limit() -> None:
    looser = replace(BOTWHEEL_LIMITS, max_temp_c=150.0, min_bus_v=20.0)
    tighter = replace(BOTWHEEL_LIMITS, max_speed_rad_s=2.0, max_bus_v=38.0)
    assert BOTWHEEL_LIMITS.strictest(looser) == BOTWHEEL_LIMITS
    assert BOTWHEEL_LIMITS.strictest(tighter) == tighter


# What the window shows


def test_last_reading_is_the_one_checked() -> None:
    safe, _, clock = setup(temp_c=30.0)
    assert safe.last_reading is None
    safe.enable()
    clock.wait(0.1)
    reading = safe.read_state()
    assert safe.last_reading is reading


@pytest.mark.parametrize(
    "field",
    ["t_s", "iq_a", "speed_rad_s", "angle_rad", "vbus_v", "temp_c", "ibus_a"],
)
@pytest.mark.parametrize("bad", [math.inf, -math.inf])
def test_infinite_drive_readings_stop_the_drive(
    field: str, bad: float
) -> None:
    # Audit F76: every DriveState field must be finite, not just NaN.
    safe, drive, clock = setup()
    safe.enable()
    if field == "t_s":
        drive.read_state.side_effect = lambda: DriveState(t_s=bad, **NORMAL)
    else:
        report(drive, clock, **{field: bad})
    with pytest.raises(SafetyStopError, match="non-finite"):
        safe.read_state()
    drive.disable.assert_called()


def test_i2t_survives_disabled_nan_readings_and_clock_skew() -> None:
    # Audit F76: disabled NaN readings and timestamp/clock offsets must
    # neither wipe accumulated I^2*t heat nor inject bogus heat.
    rig = setup(iq_a=15.0)
    safe, drive, clock = rig
    safe.enable()
    hold(rig, 15.0, 2.5)  # 500 of 600 A^2*s
    safe.disable()
    report(drive, clock, iq_a=math.nan)
    safe.read_state()  # disabled NaN reading must not wipe _i2t_a2s
    report(drive, clock, iq_a=15.0)
    safe.enable()
    # Only 100 A^2*s remains, so 15 A (200 A^2/s) trips within ~0.6 s.
    assert seconds_until_stop(rig, 15.0) < 0.7

    # Clock/timestamp offset (+10 s ahead) does not wipe or inflate
    # I^2*t across disable/enable.
    rig2 = setup(iq_a=15.0)
    safe2, drive2, clock2 = rig2
    drive2.read_state.side_effect = lambda: DriveState(
        t_s=clock2.now_s() + 10.0, **(NORMAL | {"iq_a": 15.0})
    )
    safe2.enable()

    def step_reads(count: int) -> None:
        for _ in range(count):
            clock2.wait(READ_EVERY_S)
            safe2.read_state()

    step_reads(25)  # 500 of 600 A^2*s
    safe2.disable()
    safe2.enable()
    start_s = clock2.now_s()
    with pytest.raises(SafetyStopError, match="too long"):
        step_reads(60)
    assert clock2.now_s() - start_s < 0.7


def test_a_future_drive_timestamp_stops_the_run() -> None:
    # Audit F76, decision 032: a future timestamp past the timeout must
    # not bypass the silence check.
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    drive = Mock(spec=MotorDrive)
    safe = SafeDrive(drive, clock, BOTWHEEL_LIMITS, reading_timeout_s=0.1)
    report(drive, clock)
    safe.enable()
    clock.wait(0.2)
    drive.read_state.side_effect = lambda: DriveState(t_s=10.0, **NORMAL)
    with pytest.raises(SafetyStopError, match="ahead of the clock"):
        safe.read_state()
    drive.disable.assert_called()


def test_a_failing_disable_still_stops_other_drives_and_keeps_limits() -> None:
    # Audit F75: a failing motor.disable() must not abort disabling the
    # absorber or clear _enabled so later readings go unchecked.
    safe_motor, motor, safe_absorber, absorber, clock = two_drives()
    safe_motor.enable()
    safe_absorber.enable()
    motor.disable.side_effect = OSError("CAN TX timeout")
    with pytest.raises(OSError, match="CAN TX timeout"):
        safe_motor.stop("STOP pressed")
    absorber.disable.assert_called_once()
    assert safe_absorber.stop_reason == "STOP pressed"
    # motor.disable() failed, so SafeDrive must keep checking limits.
    report(motor, clock, temp_c=150.0)
    with pytest.raises(SafetyStopError, match="temperature"):
        safe_motor.read_state()


def test_stop_during_measure_phase_reissues_disable_and_raises() -> None:
    # Audit F77, decision 017 (note of 2026-12-12): STOP during
    # measure_phase() disables concurrently and SafeDrive re-issues
    # disable() in finally before raising SafetyStopError.
    safe, drive, _ = setup()
    entered = threading.Event()
    proceed = threading.Event()
    enable_error: list[Exception] = []

    def slow_measure(
        current_a: float, *, start_guard: AbstractContextManager[None]
    ) -> PhaseMeasurement:
        with start_guard:
            entered.set()
        proceed.wait(timeout=2.0)
        return MEASURED

    drive.measure_phase.side_effect = slow_measure
    outcome: list[BaseException] = []

    def worker() -> None:
        try:
            safe.measure_phase(2.5)
        except BaseException as error:
            outcome.append(error)

    thread = threading.Thread(target=worker)
    thread.start()
    assert entered.wait(timeout=2.0)
    try:
        safe.enable()
    except RuntimeError as error:
        enable_error.append(error)
    safe.stop("STOP pressed")
    assert drive.disable.call_count == 1
    proceed.set()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert len(enable_error) == 1
    assert drive.disable.call_count == 2
    assert len(outcome) == 1
    assert isinstance(outcome[0], SafetyStopError)
    assert "STOP pressed" in str(outcome[0])


def test_stop_before_phase_start_blocks_energizing() -> None:
    # Audit F97. STOP returns between preflight and the start command.
    safe, drive, _ = setup()
    starts: list[float] = []

    def measure(
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        stop = threading.Thread(target=safe.stop, args=("STOP pressed",))
        stop.start()
        stop.join(timeout=2.0)
        assert not stop.is_alive()
        with start_guard if start_guard is not None else nullcontext():
            starts.append(current_a)
        return MEASURED

    drive.measure_phase.side_effect = measure
    with pytest.raises(SafetyStopError, match="STOP pressed"):
        safe.measure_phase(2.5)
    assert starts == []


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("t_s", -1.0, "silent"),
        ("angle_rad", math.nan, "non-finite"),
        ("speed_rad_s", -1000.0, "speed"),
        ("vbus_v", 0.0, "bus voltage"),
    ],
)
def test_passive_motor_limits_apply_only_while_absorber_runs(
    field: str, value: float, reason: str
) -> None:
    # Audit F98. The same reading is harmless at idle.
    _, raw, clock = setup()
    latch = SafetyLatch()
    absorber = SafeDrive(
        raw, clock, BOTWHEEL_LIMITS, latch=latch, name="absorber"
    )
    drive = Mock(spec=MotorDrive)
    motor = SafeDrive(
        drive, clock, BOTWHEEL_LIMITS, latch=latch, reading_timeout_s=0.2
    )
    state = DriveState(t_s=0.0, **NORMAL)
    drive.read_state.return_value = replace(state, **{field: value})
    motor.read_state()
    absorber.enable()
    with pytest.raises(SafetyStopError, match=reason):
        motor.read_state()
    raw.disable.assert_called_once()
    assert absorber.stop_reason == motor.stop_reason
