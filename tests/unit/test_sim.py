"""Unit tests for the simulated test bench.

Most tests turn the noise off, so the expected values are exact.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import dataclasses
import math
import threading
import time

import numpy as np
import pytest
from numpy.typing import NDArray

from motorbench.interfaces import (
    HangMasses,
    RelockRotor,
    RunStoppedError,
    ShortPhases,
)
from motorbench.procedure import Configuration
from motorbench.sim import (
    ABSORBER,
    BOTWHEEL,
    COPPER_COEFF_PER_K,
    GRAVITY_M_S2,
    MeasurementParams,
    MotorParams,
    SimBench,
    SimClock,
    SimMotor,
    SimMotorDrive,
    SimShaft,
    cradle_mode,
)

NO_NOISE = MeasurementParams(
    current_noise_a=0.0,
    torque_noise_nm=0.0,
    voltage_noise_v=0.0,
    temp_noise_c=0.0,
    current_probe_noise_a=0.0,
)
KT = BOTWHEEL.kt_nm_a
LOCKED, DRIVEN, LOADED, FREE = Configuration


def make_bench(
    configuration: Configuration = LOCKED, *, lock_angle_rad: float = 0.0
) -> SimBench:
    return SimBench(
        measurement=NO_NOISE,
        configuration=configuration,
        lock_angle_rad=lock_angle_rad,
    )


# Clock


def test_clock_counts_whole_steps() -> None:
    steps: list[float] = []
    clock = SimClock(steps.append, dt_s=0.001)
    clock.wait(0.25)
    assert len(steps) == 250
    assert clock.now_s() == pytest.approx(0.25)


def test_clock_time_does_not_drift() -> None:
    clock = SimClock(lambda dt_s: None, dt_s=0.001)
    for _ in range(10_000):
        clock.wait(0.001)
    assert clock.now_s() == 10.0  # adding 0.001 10,000 times gives 9.9999...


def test_clock_rejects_bad_durations() -> None:
    with pytest.raises(ValueError, match="positive"):
        SimClock(lambda dt_s: None, dt_s=0.0)
    with pytest.raises(ValueError, match="negative"):
        SimClock(lambda dt_s: None).wait(-1.0)
    with pytest.raises(ValueError, match="speed must be positive"):
        SimClock(lambda dt_s: None, speed=0.0)


def test_speed_keeps_pace_with_real_time() -> None:
    clock = SimClock(lambda dt_s: None, speed=20.0)
    start_s = time.perf_counter()
    clock.wait(1.0)
    # 1 s at 20x is 50 ms, less the first 20 ms step, which sets the
    # reference.
    assert time.perf_counter() - start_s >= 0.98 / 20.0
    assert clock.now_s() == pytest.approx(1.0)


def test_stop_ends_a_paced_wait_at_once() -> None:
    # Slow motion, so each pacing sleep is 2 s: STOP must cut it short.
    clock = SimClock(lambda dt_s: None, speed=0.01)
    threading.Timer(0.05, clock.request_stop).start()
    start_s = time.perf_counter()
    with pytest.raises(RunStoppedError):
        clock.wait(10.0)
    assert time.perf_counter() - start_s < 1.0  # not the full 10 s


def test_clock_stops_at_the_step_where_stop_was_requested() -> None:
    def step(dt_s: float) -> None:
        if clock.now_s() >= 0.005:
            clock.request_stop()

    clock = SimClock(step, dt_s=0.001)
    with pytest.raises(RunStoppedError):
        clock.wait(1.0)
    assert clock.now_s() == pytest.approx(0.005)
    with pytest.raises(RunStoppedError):
        clock.wait(0.0)


# Drive


def test_drive_refuses_commands_until_enabled() -> None:
    drive = make_bench().drive
    with pytest.raises(RuntimeError, match="enable"):
        drive.set_current(1.0)
    with pytest.raises(RuntimeError, match="enable"):
        drive.set_velocity(1.0)
    with pytest.raises(RuntimeError, match="enable"):
        drive.set_position(1.0)


def test_current_settles_to_command() -> None:
    bench = make_bench()
    bench.drive.enable()
    bench.drive.set_current(3.0)
    bench.clock.wait(0.02)  # 20 current-loop time constants
    assert bench.drive.read_state().iq_a == pytest.approx(3.0)


def test_current_is_clamped_to_peak() -> None:
    bench = make_bench()
    bench.drive.enable()
    bench.drive.set_current(-50.0)
    bench.clock.wait(0.02)
    assert bench.drive.read_state().iq_a == pytest.approx(-15.0)


def test_disable_is_safe_twice_and_current_decays() -> None:
    bench = make_bench()
    bench.drive.enable()
    bench.drive.set_current(2.0)
    bench.clock.wait(0.02)
    bench.drive.disable()
    bench.drive.disable()
    bench.clock.wait(0.02)
    assert bench.drive.read_state().iq_a == pytest.approx(0.0, abs=1e-6)


def test_state_has_time_and_encoder_counts() -> None:
    bench = make_bench(lock_angle_rad=0.1)
    bench.clock.wait(0.5)
    state = bench.drive.read_state()
    count_rad = 2 * math.pi / BOTWHEEL.encoder_cpr
    assert state.t_s == pytest.approx(0.5)
    assert state.angle_rad / count_rad == pytest.approx(51.0)  # 50.93
    assert state.vbus_v > 0.0


# Locked shaft and torque sensor


def ripple_at(angle_rad: float) -> float:
    """Return Kt's share at a shaft angle: 1 + (h7 - h5) cos 6e."""
    p = BOTWHEEL
    harmonics = p.emf_7th_fraction - p.emf_5th_fraction
    return 1.0 + harmonics * math.cos(6.0 * p.pole_pairs * angle_rad)


def test_locked_torque_is_kt_times_current_plus_cogging() -> None:
    angle = math.pi / (2 * BOTWHEEL.cogging_order)  # where sin(N*angle) = 1
    bench = make_bench(lock_angle_rad=angle)
    bench.drive.enable()
    bench.drive.set_current(2.0)
    bench.clock.wait(1.0)
    torque = bench.torque_sensor.read_block(0.5).torque_nm
    expected = KT * 2.0 * ripple_at(angle) - BOTWHEEL.cogging_amplitude_nm
    # No tare yet, so the sensor's offset is still in the reading.
    assert torque.mean() == pytest.approx(expected + NO_NOISE.torque_offset_nm)


def test_tare_removes_offset_and_holding_torque() -> None:
    angle = math.pi / (2 * BOTWHEEL.cogging_order)
    bench = make_bench(lock_angle_rad=angle)
    bench.clock.wait(1.0)
    bench.torque_sensor.tare()
    bench.drive.enable()
    bench.drive.set_current(2.0)
    bench.clock.wait(1.0)
    assert bench.torque_sensor.read_block(0.5).torque_nm.mean() == (
        pytest.approx(KT * 2.0 * ripple_at(angle))
    )


@pytest.mark.parametrize(
    ("electrical_deg", "share"), [(0.0, 0.98), (15.0, 1.0), (30.0, 1.02)]
)
def test_locked_torque_ripples_at_six_times_the_electrical_angle(
    electrical_deg: float, share: float
) -> None:
    # Decision 027: the BotWheel's 4% 5th and 2% 7th back-EMF harmonics
    # make Kt vary by (2% - 4%) cos 6e with the electrical angle e.
    angle = math.radians(electrical_deg) / BOTWHEEL.pole_pairs
    bench = make_bench(lock_angle_rad=angle)
    bench.clock.wait(1.0)
    bench.torque_sensor.tare()  # takes the cogging out
    bench.drive.enable()
    bench.drive.set_current(2.0)
    bench.clock.wait(1.0)
    torque = bench.torque_sensor.read_block(0.5).torque_nm.mean()
    assert torque / (KT * 2.0) == pytest.approx(share)


def test_the_operator_moves_the_lock_only_with_the_drive_off() -> None:
    bench = make_bench()
    operator = bench.rig().operator
    assert operator is not None
    bench.drive.enable()
    with pytest.raises(RuntimeError, match="drive off"):
        operator.carry_out(RelockRotor(1.0, 1.0))
    bench.drive.disable()
    operator.carry_out(RelockRotor(1.0, 1.0))
    bench.clock.wait(0.1)
    assert bench.motor.angle_rad == math.radians(1.0)
    assert bench.drive.read_state().speed_rad_s == 0.0  # still held


def test_a_shaft_with_no_lock_cant_be_relocked() -> None:
    operator = make_bench(DRIVEN).rig().operator
    assert operator is not None
    with pytest.raises(RuntimeError, match="no lock"):
        operator.carry_out(RelockRotor(1.0, 1.0))


def test_tare_needs_enough_samples() -> None:
    bench = make_bench()
    bench.clock.wait(0.1)
    with pytest.raises(RuntimeError, match="tare"):
        bench.torque_sensor.tare()


def test_read_block_returns_the_newest_samples_in_order() -> None:
    bench = make_bench()
    bench.clock.wait(2.5)
    t_s = bench.torque_sensor.read_block(1.0).t_s
    assert t_s.size == 1000
    assert t_s[-1] == pytest.approx(2.5)
    assert np.all(np.diff(t_s) > 0.0)


def test_read_block_wraps_around_the_buffer() -> None:
    small = MeasurementParams(current_noise_a=0.0, buffer_s=0.5)
    bench = SimBench(measurement=small)
    bench.clock.wait(1.2)
    t_s = bench.torque_sensor.read_block(0.5).t_s
    assert t_s[0] == pytest.approx(0.701)
    assert t_s[-1] == pytest.approx(1.2)
    assert np.all(np.diff(t_s) > 0.0)


def test_read_block_rejects_bad_durations() -> None:
    bench = make_bench()
    bench.clock.wait(1.0)
    with pytest.raises(ValueError, match="one sample"):
        bench.torque_sensor.read_block(0.0)
    with pytest.raises(ValueError, match="buffered"):
        bench.torque_sensor.read_block(2.0)


# Free shaft


def test_static_friction_holds_a_small_current() -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_current(0.03)  # 0.029 N*m, under 0.06 N*m friction
    bench.clock.wait(1.0)
    assert bench.drive.read_state().speed_rad_s == 0.0


def test_cradle_on_a_free_shaft_reads_what_accelerates_the_rotor() -> None:
    # The cradle holds the stator, which takes the reaction to the
    # torque turning the rotor: J * dw/dt (Newton's second law).
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_current(1.0)
    bench.clock.wait(0.1)
    start_rad_s = bench.drive.read_state().speed_rad_s
    bench.clock.wait(0.5)
    end_rad_s = bench.drive.read_state().speed_rad_s
    torque = bench.torque_sensor.read_block(0.5).torque_nm
    j_alpha_nm = BOTWHEEL.inertia_kg_m2 * (end_rad_s - start_rad_s) / 0.5
    reaction_nm = torque.mean() - NO_NOISE.torque_offset_nm
    assert reaction_nm == pytest.approx(j_alpha_nm, rel=0.01)


@pytest.mark.parametrize("speed_rad_s", [10.0, -10.0])
def test_speed_loop_holds_the_set_speed(speed_rad_s: float) -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(speed_rad_s)
    bench.clock.wait(2.0)
    speed = bench.drive.read_state().speed_rad_s
    assert speed == pytest.approx(speed_rad_s, rel=0.01)


def test_the_speed_loop_leaves_voltage_saturation_when_asked_lower() -> None:
    # Audit F72: 26.2 rad/s is above what a 36 V bus reaches, 25.40
    # rad/s. The held integral kept the loop at its limit after the set
    # speed came down to 23.0 rad/s; an error back inside the limit now
    # integrates (conditional integration, Lecture 20, slide 28).
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(26.2)
    bench.clock.wait(2.0)
    assert bench.drive.read_state().speed_rad_s < 25.5
    bench.drive.set_velocity(23.0)
    bench.clock.wait(2.0)
    assert bench.drive.read_state().speed_rad_s == pytest.approx(23.0, abs=0.2)


def test_the_absorbers_inductance_is_its_phases() -> None:
    # Audit F74: the datasheet's 0.43 mH is line to line, so a phase of
    # the wye winding has half, as its resistance does.
    assert ABSORBER.phase_inductance_h == pytest.approx(0.43e-3 / 2.0)
    assert ABSORBER.phase_resistance_ohm == pytest.approx(0.11 / 2.0)


def test_speed_loop_follows_a_new_set_speed() -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(5.0)
    bench.clock.wait(1.0)
    bench.drive.set_velocity(10.0)
    bench.clock.wait(2.0)
    assert bench.drive.read_state().speed_rad_s == pytest.approx(
        10.0, rel=0.01
    )


def test_speed_loop_output_is_limited() -> None:
    # Locked, so no back-EMF takes the voltage first.
    bench = make_bench(LOCKED)
    bench.drive.enable()
    bench.drive.set_velocity(1000.0)
    bench.clock.wait(0.1)
    assert bench.drive.read_state().iq_a == pytest.approx(15.0)


def test_a_free_shaft_tops_out_near_the_no_load_speed() -> None:
    # Decision 006: the S1's 78% modulation depth gives the BotWheel
    # 8.7 rpm/V x 36 V x 0.78 = 244 rpm. Friction takes a little more.
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(1000.0)
    bench.clock.wait(1.0)
    no_load_rad_s = (
        SimMotorDrive.MAX_PHASE_V * 1.5 / BOTWHEEL.kt_nm_a
    )  # back-EMF = the voltage
    assert no_load_rad_s * 60.0 / (2.0 * math.pi) == pytest.approx(
        244.0, rel=0.01
    )
    speed = bench.drive.read_state().speed_rad_s
    assert 0.98 * no_load_rad_s < speed < no_load_rad_s


def test_the_current_range_is_the_voltage_over_the_impedance_at_rest() -> None:
    motor = make_bench(LOCKED).motor
    low_a, high_a = motor.current_range_a(10.0)
    impedance = BOTWHEEL.phase_resistance_ohm  # no speed, no w*L
    assert (low_a, high_a) == pytest.approx(
        (-10.0 / impedance, 10.0 / impedance)
    )


def test_turning_leaves_less_voltage_to_drive_than_to_brake() -> None:
    bench = make_bench(FREE)
    bench.shaft.speed_rad_s = 20.0
    low_a, high_a = bench.motor.current_range_a(SimMotorDrive.MAX_PHASE_V)
    assert 0.0 < high_a < -low_a
    for current in (low_a, high_a):  # both need exactly the limit
        assert bench.motor.phase_voltage_v(current) == pytest.approx(
            SimMotorDrive.MAX_PHASE_V
        )
    bench.shaft.speed_rad_s = 200.0  # past where any current fits
    low_a, high_a = bench.motor.current_range_a(SimMotorDrive.MAX_PHASE_V)
    assert low_a == high_a < 0.0


def test_the_bus_current_carries_the_motors_power() -> None:
    # Locked: no shaft power, so the bus carries the copper loss only;
    # off, nothing.
    bench = make_bench(LOCKED)
    assert bench.drive.read_state().ibus_a == 0.0
    bench.drive.enable()
    bench.drive.set_current(5.0)
    bench.clock.wait(0.05)
    state = bench.drive.read_state()
    loss_w = 1.5 * state.iq_a**2 * bench.motor.resistance_ohm()
    assert state.ibus_a == pytest.approx(loss_w / state.vbus_v)
    assert state.ibus_a > 0.0


def test_position_loop_reaches_the_set_angle() -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_position(1.0)
    bench.clock.wait(2.0)
    state = bench.drive.read_state()
    count_rad = 2.0 * math.pi / BOTWHEEL.encoder_cpr
    assert state.angle_rad == pytest.approx(1.0, abs=count_rad)
    assert abs(state.speed_rad_s) < 0.01


def test_position_loop_asks_for_no_more_than_its_speed_limit() -> None:
    # Two turns away: the loop asks for its limit, like ODrive's
    # vel_limit, so the shaft cruises there once the step settles.
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_position(4.0 * math.pi)
    bench.clock.wait(0.4)
    limit = SimMotorDrive.POSITION_SPEED_LIMIT_RAD_S
    assert bench.drive.read_state().speed_rad_s == pytest.approx(
        limit, rel=0.01
    )


def test_switching_from_speed_to_position_holds_the_angle() -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(10.0)
    bench.clock.wait(1.0)
    angle_rad = bench.motor.angle_rad
    bench.drive.set_position(angle_rad)
    bench.clock.wait(2.0)
    # It brakes, then comes back to where it was told to hold.
    state = bench.drive.read_state()
    assert state.angle_rad == pytest.approx(angle_rad, abs=0.01)
    assert abs(state.speed_rad_s) < 0.01


@pytest.mark.parametrize(
    ("driving_nm", "reverses"),
    [(-0.05, False), (-1.0, True)],
)
def test_only_a_torque_beyond_friction_reverses_the_shaft(
    driving_nm: float, reverses: bool
) -> None:
    # Turning slowly forward, a backward torque under the 0.06 N*m of
    # friction stops the shaft; a larger one turns it back within the
    # step, as a drive holding an angle against a sine does every
    # half period.
    shaft = SimShaft(held=False, angle_rad=0.0)
    shaft.attach(BOTWHEEL)
    shaft.speed_rad_s = 0.01
    shaft.update(driving_nm, 0.001)
    if reverses:
        assert shaft.speed_rad_s < 0.0
    else:
        assert shaft.speed_rad_s == 0.0


def test_friction_stops_the_shaft_after_disable() -> None:
    bench = make_bench(FREE)
    bench.drive.enable()
    bench.drive.set_velocity(10.0)
    bench.clock.wait(2.0)
    bench.drive.disable()
    bench.clock.wait(3.0)
    assert bench.drive.read_state().speed_rad_s == 0.0


# Measuring the phases (decision 017)


def test_measuring_finds_the_resistance_at_the_windings_temperature() -> None:
    bench = make_bench(LOCKED)
    start_s = bench.clock.now_s()
    measured = bench.drive.measure_phase(2.5)
    assert bench.clock.now_s() - start_s == SimMotorDrive.MEASURE_S
    assert bench.motor.winding_c > 25.0  # 2.5 A for 3 s warms it
    assert measured.resistance_ohm == pytest.approx(
        bench.motor.resistance_ohm(), rel=4 * SimMotorDrive.RESISTANCE_SCATTER
    )
    assert measured.inductance_h == pytest.approx(
        BOTWHEEL.phase_inductance_h, rel=4 * SimMotorDrive.INDUCTANCE_SCATTER
    )
    assert not bench.drive.enabled


def test_the_measuring_current_heats_but_makes_no_torque() -> None:
    # On the d axis: a free shaft doesn't turn, but the winding warms.
    bench = make_bench(FREE)
    bench.drive.measure_phase(2.5)
    assert bench.drive.read_state().speed_rad_s == 0.0
    assert bench.motor.winding_c > 25.0


def test_an_enabled_drive_refuses_to_measure() -> None:
    bench = make_bench(LOCKED)
    bench.drive.enable()
    with pytest.raises(RuntimeError, match="disable"):
        bench.drive.measure_phase(2.5)


# The cradle's calibration (decision 018)


def cradle_mean_nm(bench: SimBench) -> float:
    """The cradle's mean reading over the last 0.5 s."""
    bench.clock.wait(0.5)
    return float(bench.torque_sensor.read_block(0.5).torque_nm.mean())


def test_hung_masses_load_the_cradle() -> None:
    bench = make_bench(FREE)
    operator = bench.rig().operator
    assert operator is not None
    zero_nm = cradle_mean_nm(bench)
    operator.carry_out(HangMasses(2.0, -0.15))
    loaded_nm = cradle_mean_nm(bench)
    assert loaded_nm - zero_nm == pytest.approx(2.0 * GRAVITY_M_S2 * -0.15)
    assert bench.drive.read_state().speed_rad_s == 0.0  # the shaft is free


def test_the_cradle_can_read_with_a_gain_and_hysteresis() -> None:
    # Backlash: rising reads the hysteresis low, falling as high.
    measurement = dataclasses.replace(
        NO_NOISE, torque_gain=1.02, cradle_hysteresis_nm=0.01
    )
    bench = SimBench(measurement=measurement, configuration=FREE)
    operator = bench.rig().operator
    assert operator is not None
    zero_nm = cradle_mean_nm(bench)  # from rest, nothing held
    operator.carry_out(HangMasses(1.0, 0.15))
    rising_nm = cradle_mean_nm(bench) - zero_nm
    operator.carry_out(HangMasses(2.0, 0.15))
    cradle_mean_nm(bench)  # let the cradle see it
    operator.carry_out(HangMasses(1.0, 0.15))
    falling_nm = cradle_mean_nm(bench) - zero_nm
    torque_nm = GRAVITY_M_S2 * 0.15
    assert rising_nm == pytest.approx(1.02 * (torque_nm - 0.01))
    assert falling_nm == pytest.approx(1.02 * (torque_nm + 0.01))


def shorted_at(speed_rad_s: float, params: MotorParams = BOTWHEEL) -> SimBench:
    """A driven bench, its motor's phases shorted, held at a speed."""
    bench = SimBench(params, measurement=NO_NOISE, configuration=DRIVEN)
    operator = bench.rig().operator
    absorber = bench.absorber_drive
    assert operator is not None
    assert absorber is not None
    operator.carry_out(ShortPhases(shorted=True))
    absorber.enable()
    absorber.set_velocity(speed_rad_s)
    bench.clock.wait(1.0)
    return bench


def test_shorted_phases_carry_the_back_emfs_current() -> None:
    # Decision 021: i_q = -w_e psi R / (R^2 + (w_e L)^2), and its
    # torque, Kt i_q, brakes the rotor. A sinusoidal back-EMF keeps the
    # speed steady: torque ripple (decision 027) would shake it, and
    # the current lags the shaking.
    sine = dataclasses.replace(
        BOTWHEEL, emf_5th_fraction=0.0, emf_7th_fraction=0.0
    )
    bench = shorted_at(5.0, sine)
    motor, p = bench.motor, sine
    w_e = p.pole_pairs * motor.speed_rad_s
    r, x = motor.resistance_ohm(), w_e * p.phase_inductance_h
    psi = p.kt_nm_a / (1.5 * p.pole_pairs)
    assert motor.short_iq_a == pytest.approx(
        -w_e * psi * r / (r * r + x * x), rel=1e-3
    )
    assert motor.short_id_a == pytest.approx(
        -w_e * psi * x / (r * r + x * x), rel=1e-3
    )
    assert motor.line_voltage_v() == 0.0  # across a short
    assert motor.driving_nm(0.0) - motor.cogging_nm() == pytest.approx(
        p.kt_nm_a * motor.short_iq_a * motor.ripple()
    )


def test_shorted_phases_heat_the_winding_and_open_ones_dont() -> None:
    bench = shorted_at(5.0)
    assert bench.motor.winding_c > 25.0
    operator = bench.rig().operator
    assert operator is not None
    operator.carry_out(ShortPhases(shorted=False))
    bench.clock.wait(0.01)
    assert bench.motor.short_current_a == 0.0


def test_the_drive_stays_off_while_the_phases_are_shorted() -> None:
    bench = shorted_at(0.0)
    with pytest.raises(RuntimeError, match="shorted"):
        bench.drive.enable()
    other = SimBench(configuration=DRIVEN)
    other.drive.enable()
    operator = other.rig().operator
    assert operator is not None
    with pytest.raises(RuntimeError, match="drive off"):
        operator.carry_out(ShortPhases(shorted=True))


# Heat (decision 006)


def make_motor(start_temp_c: float = 25.0) -> SimMotor:
    shaft = SimShaft(held=True, angle_rad=0.0)
    return SimMotor(BOTWHEEL, shaft, start_temp_c=start_temp_c)


def copper_loss_w(iq_a: float, winding_c: float) -> float:
    """Decision 006: P = 1.5 * i^2 * R(T)."""
    resistance_ohm = BOTWHEEL.phase_resistance_ohm * (
        1.0 + COPPER_COEFF_PER_K * (winding_c - 25.0)
    )
    return 1.5 * iq_a**2 * resistance_ohm


def test_motor_starts_at_ambient_unless_told_otherwise() -> None:
    bench = make_bench()
    bench.clock.wait(1.0)
    assert bench.drive.read_state().temp_c == 25.0
    warm = SimBench(measurement=NO_NOISE, ambient_c=20.0, start_temp_c=60.0)
    assert warm.drive.read_state().temp_c == 60.0
    warm.clock.wait(60.0)  # no current, so it cools toward the air
    assert 20.0 < warm.drive.read_state().temp_c < 60.0


def test_drive_reports_the_winding_temperature() -> None:
    bench = make_bench()
    bench.drive.enable()
    bench.drive.set_current(10.0)
    bench.clock.wait(10.0)
    state = bench.drive.read_state()
    assert state.temp_c == bench.motor.winding_c
    assert state.temp_c > bench.motor.housing_c > 25.0  # heat flows out


def test_the_thermistor_noise_has_its_own_stream() -> None:
    # Decision 011: adding it leaves every other test's noise as it was.
    quiet = MeasurementParams(temp_noise_c=0.0)
    benches = [SimBench(seed=3), SimBench(seed=3, measurement=quiet)]
    readings = []
    for bench in benches:
        states = []
        for _ in range(400):
            bench.clock.wait(0.25)
            states.append(bench.drive.read_state())
        readings.append(states)
    noisy, exact = readings
    assert [s.iq_a for s in noisy] == [s.iq_a for s in exact]
    assert {s.temp_c for s in exact} == {25.0}
    temps = np.array([s.temp_c for s in noisy])
    assert np.std(temps) == pytest.approx(0.1, rel=0.15)


def test_winding_starts_heating_at_loss_over_capacity() -> None:
    motor = make_motor()
    motor.heat(15.0, 1e-3)
    rate_k_s = (motor.winding_c - 25.0) / 1e-3
    expected = copper_loss_w(15.0, 25.0) / BOTWHEEL.winding_capacity_j_k
    assert rate_k_s == pytest.approx(expected)  # 2.25 K/s
    assert motor.housing_c == 25.0  # no heat has reached it yet


def test_hot_winding_heats_faster_at_the_same_current() -> None:
    # Copper's resistance rises with temperature (Lee et al., II-C).
    cold, hot = make_motor(25.0), make_motor(80.0)
    cold.heat(10.0, 1e-3)
    hot.heat(10.0, 1e-3)
    ratio = (hot.winding_c - 80.0) / (cold.winding_c - 25.0)
    assert ratio == pytest.approx(1.0 + COPPER_COEFF_PER_K * 55.0)


def test_steady_state_is_heat_times_thermal_resistance() -> None:
    # Lee et al. (2019), Sec. II-C. The loss grows with the rise, so
    # solve rise = P25 * (1 + a * rise) * R_total for the rise.
    motor = make_motor()
    for _ in range(40_000):
        motor.heat(4.0, 1.0)  # Euler's end point doesn't depend on the step
    p = BOTWHEEL
    r_total_k_w = p.winding_to_housing_k_w + p.housing_to_ambient_k_w
    p25_w = copper_loss_w(4.0, 25.0)
    rise_k = (
        p25_w * r_total_k_w / (1.0 - COPPER_COEFF_PER_K * p25_w * r_total_k_w)
    )
    assert motor.winding_c == pytest.approx(25.0 + rise_k)
    assert motor.housing_c == pytest.approx(
        25.0 + rise_k * p.housing_to_ambient_k_w / r_total_k_w
    )


def test_1_ms_steps_are_accurate() -> None:
    def winding_after_10_s(dt_s: float) -> float:
        motor = make_motor()
        for _ in range(round(10.0 / dt_s)):
            motor.heat(15.0, dt_s)
        return motor.winding_c

    assert winding_after_10_s(1e-3) == pytest.approx(
        winding_after_10_s(1e-4), abs=1e-3
    )


def test_15_a_reaches_100_c_in_about_40_s() -> None:
    # The figure in decision 006; update both if the parameters change.
    bench = make_bench()
    bench.drive.enable()
    bench.drive.set_current(15.0)
    for _ in range(600):  # at most 60 s
        bench.clock.wait(0.1)
        if bench.drive.read_state().temp_c >= 100.0:
            break
    assert bench.clock.now_s() == pytest.approx(40.0, abs=0.5)


# Noise


def test_same_seed_gives_the_same_run() -> None:
    def run(seed: int) -> NDArray[np.float64]:
        bench = SimBench(seed=seed)
        bench.clock.wait(1.0)
        return bench.torque_sensor.read_block(1.0).torque_nm

    assert np.array_equal(run(1), run(1))
    assert not np.array_equal(run(1), run(2))


# Run records


def test_rig_hands_over_the_bench_devices() -> None:
    bench = make_bench()
    rig = bench.rig()
    assert rig.drive is bench.drive
    assert rig.torque is bench.torque_sensor
    assert rig.clock is bench.clock


def test_describe_records_how_to_rebuild_the_bench() -> None:
    info = SimBench(seed=7, configuration=FREE).describe()
    assert info["seed"] == 7
    assert info["configuration"] == "free"
    assert info["lock_holds"] is True
    assert info["absorber"] is None
    assert info["ambient_c"] == 25.0
    assert info["start_temp_c"] == 25.0  # the default, written out
    assert info["motor"] == dataclasses.asdict(BOTWHEEL)


# Configurations (decision 007)


@pytest.mark.parametrize("configuration", list(Configuration))
def test_rig_reports_its_configuration_and_devices(
    configuration: Configuration,
) -> None:
    rig = make_bench(configuration).rig()
    coupled = configuration in (DRIVEN, LOADED)
    assert rig.configuration is configuration
    assert (rig.absorber is not None) == coupled
    assert (rig.voltage is not None) == coupled
    assert (rig.encoder is not None) == coupled


def test_a_lock_that_fails_leaves_the_shaft_free() -> None:
    # A fault to inject: set up locked, but the shaft can turn.
    bench = SimBench(measurement=NO_NOISE, lock_holds=False)
    assert bench.rig().configuration is LOCKED
    bench.drive.enable()
    bench.drive.set_current(1.0)
    bench.clock.wait(0.2)
    assert bench.drive.read_state().speed_rad_s > 0.0


def test_back_emf_constant_follows_from_kt() -> None:
    # Decision 007: Kt = (sqrt(3) / 2) * ke_ll. ODrive's published
    # 8.7 rpm/V for the BotWheel should come back out.
    ke_ll = BOTWHEEL.ke_ll_v_s_rad
    assert ke_ll == pytest.approx(1.098, abs=0.001)
    assert 60.0 / (2.0 * math.pi * ke_ll) == pytest.approx(8.7, abs=0.01)


def driven_at(speed_rad_s: float, *, seed: int = 0) -> SimBench:
    """A driven bench, tared at rest, then held at a speed for 2 s."""
    bench = SimBench(measurement=NO_NOISE, configuration=DRIVEN, seed=seed)
    bench.clock.wait(0.6)
    bench.torque_sensor.tare()
    absorber = bench.absorber_drive
    assert absorber is not None
    absorber.enable()
    absorber.set_velocity(speed_rad_s)
    bench.clock.wait(2.0)
    return bench


def test_absorber_holds_its_speed_with_the_motor_coupled() -> None:
    bench = driven_at(10.0)
    assert bench.absorber_drive is not None
    absorber_rad_s = bench.absorber_drive.read_state().speed_rad_s
    motor_rad_s = bench.drive.read_state().speed_rad_s  # drive off
    assert absorber_rad_s == pytest.approx(10.0, rel=0.01)
    assert motor_rad_s == absorber_rad_s  # one shaft


def test_absorber_drive_is_tuned_for_the_whole_shaft() -> None:
    bench = make_bench(DRIVEN)
    shaft_kg_m2 = BOTWHEEL.inertia_kg_m2 + ABSORBER.inertia_kg_m2
    assert bench.shaft.inertia_kg_m2 == pytest.approx(shaft_kg_m2)


def test_open_circuit_voltage_is_ke_times_speed() -> None:
    # 200 rpm: 50 Hz electrical, so 1 s is 50 whole periods and each
    # harmonic falls exactly on an FFT bin.
    speed_rad_s = 2.0 * math.pi * 200.0 / 60.0
    bench = driven_at(speed_rad_s)
    assert bench.voltage_sensor is not None
    voltage_v = bench.voltage_sensor.read_block(1.0).voltage_v
    amplitude_v = 2.0 * np.abs(np.fft.rfft(voltage_v)) / voltage_v.size
    fundamental_v = amplitude_v[50]
    expected_v = BOTWHEEL.ke_ll_v_s_rad * speed_rad_s
    assert fundamental_v == pytest.approx(expected_v, rel=1e-3)
    assert amplitude_v[250] / fundamental_v == pytest.approx(0.04, abs=1e-3)
    assert amplitude_v[350] / fundamental_v == pytest.approx(0.02, abs=1e-3)
    assert amplitude_v[150] / fundamental_v < 1e-3  # no 3rd: line-to-line


def test_voltage_is_not_modelled_while_the_motors_drive_is_on() -> None:
    bench = make_bench(DRIVEN)
    bench.drive.enable()
    bench.clock.wait(0.1)
    assert bench.voltage_sensor is not None
    voltage_v = bench.voltage_sensor.read_block(0.1).voltage_v
    assert np.isnan(voltage_v).all()


def test_cradle_reads_friction_and_cogging_when_driven() -> None:
    # The cogging test's method (B5): turning both ways and averaging
    # cancels friction, which the difference keeps.
    turn_s = 2.0 * math.pi / 10.0
    readings = []
    for speed_rad_s in (10.0, -10.0):
        bench = driven_at(speed_rad_s)
        readings.append(bench.torque_sensor.read_block(turn_s).torque_nm)
    forward, reverse = (torque.mean() for torque in readings)
    friction_nm = BOTWHEEL.coulomb_friction_nm + (
        BOTWHEEL.viscous_friction_nm_s_rad * 10.0
    )
    assert (forward - reverse) / 2.0 == pytest.approx(-friction_nm, rel=0.01)
    assert (forward + reverse) / 2.0 == pytest.approx(0.0, abs=0.001)
    ripple_nm = readings[0].std() * math.sqrt(2.0)  # sine: peak = rms * sqrt 2
    assert ripple_nm == pytest.approx(BOTWHEEL.cogging_amplitude_nm, rel=0.05)


def test_shaft_encoder_reads_the_shaft_in_whole_counts() -> None:
    # Decision 008: the hub reads the shaft encoder with the cradle.
    bench = driven_at(1.0)
    assert bench.shaft_encoder is not None
    angles = bench.shaft_encoder.read_block(0.5)
    torque = bench.torque_sensor.read_block(0.5)
    count_rad = 2.0 * math.pi / NO_NOISE.shaft_encoder_cpr
    counts = angles.angle_rad / count_rad
    assert np.allclose(counts, np.round(counts))
    assert np.array_equal(angles.t_s, torque.t_s)  # the same instants
    assert abs(angles.angle_rad[-1] - bench.shaft.angle_rad) <= count_rad / 2


def test_describe_records_the_absorber_when_driven() -> None:
    info = make_bench(DRIVEN).describe()
    assert info["configuration"] == "driven"
    assert info["absorber"] == dataclasses.asdict(ABSORBER)


def test_a_loaded_bench_is_built_as_driven() -> None:
    # Decision 014: the same rig, with both drives on.
    bench = make_bench(LOADED)
    assert bench.absorber_drive is not None
    assert bench.shaft_encoder is not None
    assert bench.describe()["configuration"] == "loaded"
    assert bench.shaft.inertia_kg_m2 == pytest.approx(
        BOTWHEEL.inertia_kg_m2 + ABSORBER.inertia_kg_m2
    )


# The cradle's mode (decision 022)


def test_a_cradle_with_a_mode_settles_on_the_torque_and_rings() -> None:
    a, b = cradle_mode(40.0, 0.05, 1e-3)
    state = np.zeros(2)
    for _ in range(3000):
        state = a @ state + b * 1.0
    assert state[0] == pytest.approx(1.0, abs=1e-6)  # unit gain at rest
    measurement = dataclasses.replace(
        NO_NOISE, cradle_natural_hz=40.0, cradle_damping_ratio=0.05
    )
    bench = SimBench(measurement=measurement)
    bench.drive.enable()
    bench.drive.set_current(2.0)
    bench.clock.wait(0.02)  # a quarter of a period at 40 Hz
    reading = bench.torque_sensor.read_block(0.02).torque_nm
    rigid = 2.0 * BOTWHEEL.kt_nm_a
    assert reading.max() > 1.5 * rigid  # it overshoots, as a spring does


# The fast current probe (decision 023)


def test_the_probe_samples_the_current_loops_path_between_steps() -> None:
    # The drive's first-order loop reaches 1 - exp(-w t) of a step; the
    # probe sees that path every 50 us, not only at the 1 ms steps.
    bench = SimBench(measurement=NO_NOISE)
    probe = bench.rig().current_probe
    assert probe is not None
    bench.clock.wait(0.01)
    bench.drive.enable()
    bench.drive.set_current(4.0)
    bench.clock.wait(0.005)
    block = probe.read_block(0.005)
    assert block.t_s[1] - block.t_s[0] == pytest.approx(5e-5)
    t_s = block.t_s - 0.01
    w = BOTWHEEL.current_bandwidth_rad_s
    expected = 4.0 * (1.0 - np.exp(-w * t_s))
    assert block.current_a == pytest.approx(expected, abs=1e-9)
    assert bench.drive.read_state().iq_a == pytest.approx(
        expected[-1], abs=1e-9
    )


def test_the_probes_phase_carries_iq_times_cos_theta_e() -> None:
    # Locked at a sixtieth of a turn, theta_e = 15 * 2 pi / 60 = 90°.
    for angle_rad, share in ((0.0, 1.0), (2.0 * math.pi / 60.0, 0.0)):
        bench = SimBench(measurement=NO_NOISE, lock_angle_rad=angle_rad)
        probe = bench.rig().current_probe
        assert probe is not None
        bench.drive.enable()
        bench.drive.set_current(3.0)
        bench.clock.wait(0.05)
        current = probe.read_block(0.001).current_a
        assert current == pytest.approx(3.0 * share, abs=1e-6)


def test_only_the_locked_rotor_has_the_probe() -> None:
    assert SimBench(configuration=FREE).rig().current_probe is None
    assert SimBench(configuration=DRIVEN).rig().current_probe is None
    probe = SimBench().rig().current_probe
    assert probe is not None
    with pytest.raises(ValueError, match="past the buffer"):
        probe.read_block(0.01)  # nothing has run yet
