"""Software-in-the-loop test: the drive's voltage and bus current.

The absorber holds the shared shaft at a speed while the motor's drive
asks for a current (decision 016). Turning, the back-EMF leaves the
drive less voltage for a current that drives the shaft than for one
that brakes it, and the bus carries the motor's power. The checks are
closed forms written here, apart from the simulator, read through the
drives' readings only (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math

import pytest

from motorbench.interfaces import DriveState
from motorbench.procedure import Configuration
from motorbench.sim import (
    BOTWHEEL,
    COPPER_COEFF_PER_K,
    RESISTANCE_REF_C,
    MeasurementParams,
    SimBench,
)

QUIET = MeasurementParams(
    current_noise_a=0.0,
    torque_noise_nm=0.0,
    voltage_noise_v=0.0,
    temp_noise_c=0.0,
)
SPEED_RAD_S = 22.0
"""Within the safety limit and above where 15 A fits at 36 V."""

V_MAX = 0.78 * 36.0 / math.sqrt(3.0)
"""The S1's 78% modulation depth on a 36 V bus, as a phase amplitude."""


def resistance_ohm(temp_c: float) -> float:
    """The BotWheel's phase resistance at a winding temperature."""
    return BOTWHEEL.phase_resistance_ohm * (
        1.0 + COPPER_COEFF_PER_K * (temp_c - RESISTANCE_REF_C)
    )


def most_current_a(state: DriveState) -> float:
    """The driving current whose voltage reaches V_MAX at this speed.

    With i_d = 0: (R i + Kt w / 1.5)^2 + (p w L i)^2 = V_MAX^2.
    """
    r = resistance_ohm(state.temp_c)
    e = BOTWHEEL.kt_nm_a * state.speed_rad_s / 1.5
    x = BOTWHEEL.pole_pairs * state.speed_rad_s * BOTWHEEL.phase_inductance_h
    a, b, c = r * r + x * x, 2.0 * r * e, e * e - V_MAX * V_MAX
    return (-b + math.sqrt(b * b - 4.0 * a * c)) / (2.0 * a)


def held_at_speed(current_a: float) -> DriveState:
    """The motor's reading once it has pushed with a current a while."""
    bench = SimBench(
        measurement=QUIET, configuration=Configuration.LOADED, seed=1
    )
    absorber = bench.absorber_drive
    assert absorber is not None
    absorber.enable()
    absorber.set_velocity(SPEED_RAD_S)
    bench.clock.wait(1.0)
    bench.drive.enable()
    bench.drive.set_current(current_a)
    bench.clock.wait(1.0)
    return bench.drive.read_state()


def test_the_voltage_holds_a_driving_current_below_the_command() -> None:
    # Within 1%: the drive sets its limit from the speed a step before
    # the reading, and cogging ripples the speed.
    state = held_at_speed(15.0)
    assert state.speed_rad_s == pytest.approx(SPEED_RAD_S, rel=0.01)
    assert state.iq_a == pytest.approx(most_current_a(state), rel=0.01)
    assert 2.0 < state.iq_a < 4.0  # far below the 15 A asked for


def test_a_braking_current_is_not_held_back() -> None:
    # The back-EMF helps a braking current: 5 A brakes, though less than
    # 4 A could drive.
    state = held_at_speed(-5.0)
    assert state.iq_a == pytest.approx(-5.0, rel=1e-3)
    assert most_current_a(state) < 5.0


@pytest.mark.parametrize("current_a", [15.0, -5.0])
def test_the_bus_carries_the_shaft_power_and_the_copper_loss(
    current_a: float,
) -> None:
    # Driving, the bus supplies both; braking, the shaft's power exceeds
    # the loss, and the bus current turns negative (ODrive's ibus).
    state = held_at_speed(current_a)
    shaft_w = BOTWHEEL.kt_nm_a * state.iq_a * state.speed_rad_s
    copper_w = 1.5 * state.iq_a**2 * resistance_ohm(state.temp_c)
    assert state.vbus_v * state.ibus_a == pytest.approx(shaft_w + copper_w)
    assert (state.ibus_a > 0.0) == (current_a > 0.0)
