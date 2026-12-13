"""Unit tests for test parameters (decisions 004 and 030).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
import re
from dataclasses import dataclass, replace
from typing import Any

import pytest

from motorbench.controller import TESTS
from motorbench.current_step import CurrentStepTest
from motorbench.efficiency_map import EfficiencyMapTest
from motorbench.inertia_friction import InertiaFrictionTest
from motorbench.motors import BOTWHEEL
from motorbench.params import (
    FromMotor,
    Param,
    ParamField,
    check_motor_limits,
    check_params,
    for_motor,
    from_motor,
    param,
    param_fields,
    with_params,
)
from motorbench.phase import PhaseTest
from motorbench.procedure import TestWithSettings
from motorbench.rig_check import LockedRigCheck
from motorbench.thermal import ThermalTest


@dataclass(frozen=True)
class Example:
    count: int = param(3, label="Count", low=1, high=10)
    time_s: float = param(2.0, label="Time", unit="s", low=0.0, high=5.0)
    fixed: float = 1.0

    def __post_init__(self) -> None:
        check_params(self)


def test_fields_declared_with_param_become_form_rows() -> None:
    # Lecture 19, slide 17: the form is built from the model.
    assert param_fields(Example()) == [
        ParamField("count", Param("Count", "", 1, 10), 3, whole=True),
        ParamField("time_s", Param("Time", "s", 0.0, 5.0), 2.0, whole=False),
    ]


def test_new_values_are_applied_and_counts_stay_whole() -> None:
    settings = with_params(Example(), {"count": 4.0, "time_s": 5})
    assert settings == Example(count=4, time_s=5.0)
    assert isinstance(settings.count, int)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"count": 11}, "Count must be from 1 to 10."),
        ({"time_s": -0.1}, "Time must be from 0 to 5 s."),
        ({"time_s": math.nan}, "Time must be from 0 to 5 s."),
        ({"count": 2.5}, "Count must be a whole number."),
        ({"fixed": 2.0}, "'fixed' is not a parameter"),
    ],
)
def test_bad_values_are_refused_in_the_operators_terms(
    values: dict[str, float], message: str
) -> None:
    # Lecture 19, slide 20: the model decides, the GUI explains.
    with pytest.raises(ValueError, match=re.escape(message)):
        with_params(Example(), values)


def test_every_setting_fits_its_box() -> None:
    # The window's box rounds what it holds to the setting's decimals
    # (decision 004, note of 2026-12-07), so a default or limit that
    # needed more would change before the test saw it.
    for test_type in TESTS:
        for row in test_type.params():
            p = row.param
            if row.whole:
                continue
            for value in (row.value, p.low, p.high):
                assert round(value, p.decimals) == value, (
                    test_type.name,
                    row.name,
                )


# Settings from the motor file (decision 030)

LARGER = replace(
    BOTWHEEL.values,
    pole_pairs=7,
    kt_nm_a=0.0707,
    ke_v_s_rad=0.1351,
    phase_resistance_ohm=0.1,
    encoder_counts=16384,
    angle_resolution_deg=360.0 / 16384,
    continuous_current_a=8.0,
    peak_current_a=20.0,
    max_temp_c=90.0,
)
"""A motor unlike the BotWheel in every value the settings take."""


@dataclass(frozen=True)
class FromAMotor:
    poles: int = param(
        15, label="Poles", low=1, high=50, motor=FromMotor("pole_pairs")
    )
    current_a: float = param(
        2.5,
        label="Current",
        unit="A",
        low=0.5,
        high=50.0,
        motor=FromMotor("continuous_current_a", scale=0.33),
    )
    ceiling_c: float = param(
        90.0,
        label="Ceiling",
        unit="°C",
        low=40.0,
        high=145.0,
        decimals=0,
        motor=FromMotor("max_temp_c", offset=-10.0),
    )
    limit_a: float = from_motor(
        5.0, FromMotor("continuous_current_a"), label="Limit"
    )
    other: float = 1.0

    def __post_init__(self) -> None:
        check_params(self)


def test_a_motor_sets_each_value_that_names_it() -> None:
    # 0.33 x 8 A = 2.64 A, as the box shows it; whole numbers stay
    # whole; a hidden field takes the motor's value unrounded.
    settings = for_motor(FromAMotor(), LARGER)
    assert settings == FromAMotor(
        poles=7, current_a=2.64, ceiling_c=80.0, limit_a=8.0
    )
    assert isinstance(settings.poles, int)


def test_a_setting_above_its_motor_limit_is_refused_by_name() -> None:
    limits = BOTWHEEL.limits  # 5 A continuous, 100 °C
    check_motor_limits(FromAMotor(current_a=5.0, ceiling_c=100.0), limits)
    with pytest.raises(ValueError, match=r"^Current must be at most 5 A,"):
        check_motor_limits(FromAMotor(current_a=5.5), limits)
    with pytest.raises(ValueError, match="the motor's temperature limit"):
        check_motor_limits(FromAMotor(ceiling_c=101.0), limits)


@pytest.mark.parametrize("test", TESTS, ids=lambda test: test.name)
def test_the_botwheels_file_gives_each_tests_own_defaults(
    test: type[TestWithSettings[Any, Any, Any]],
) -> None:
    # So the defaults in the code are the BotWheel's motor values, and
    # nothing changes for it (decision 030).
    assert test.for_motor(BOTWHEEL.values) == test.defaults()
    # Another motor's values fit every box and its own limits.
    larger_limits = replace(
        BOTWHEEL.limits,
        continuous_current_a=8.0,
        peak_current_a=20.0,
        max_temp_c=90.0,
    )
    test(test.for_motor(LARGER)).check_limits(larger_limits)


def test_for_motor_floors_safety_bounded_defaults_below_limits() -> None:
    # Audit F83: rounding a safety-bounded default up at the widget's
    # decimals must never push it past SafetyLimits.
    for cont_a in (3.336, 4.996):
        motor = replace(BOTWHEEL.values, continuous_current_a=cont_a)
        limits = replace(BOTWHEEL.limits, continuous_current_a=cont_a)
        settings = EfficiencyMapTest.for_motor(motor)
        assert settings.continuous_current_a <= cont_a
        EfficiencyMapTest(settings).check_limits(limits)

    peak_a = 12.346
    motor_peak = replace(BOTWHEEL.values, peak_current_a=peak_a)
    limits_peak = replace(BOTWHEEL.limits, peak_current_a=peak_a)
    step_settings = CurrentStepTest.for_motor(motor_peak)
    assert step_settings.top_current_a <= peak_a
    CurrentStepTest(step_settings).check_limits(limits_peak)

    max_c = 95.6
    motor_temp = replace(BOTWHEEL.values, max_temp_c=max_c)
    limits_temp = replace(BOTWHEEL.limits, max_temp_c=max_c)
    thermal_settings = ThermalTest.for_motor(motor_temp)
    assert thermal_settings.rated_c <= max_c
    assert thermal_settings.ceiling_c <= max_c
    ThermalTest(thermal_settings).check_limits(limits_temp)


def test_param_bounds_accept_valid_non_botwheel_motor_files() -> None:
    # Audit F83: valid small and large motors accepted by motors.py
    # must not fail for_motor() on overly narrow Param sanity bounds.
    small = replace(
        BOTWHEEL.values,
        continuous_current_a=0.8,
        peak_current_a=1.5,
        max_temp_c=55.0,
        kt_nm_a=0.005,
    )
    large = replace(
        BOTWHEEL.values,
        continuous_current_a=60.0,
        peak_current_a=120.0,
        max_temp_c=130.0,
    )
    assert PhaseTest.for_motor(small).current_a == pytest.approx(0.4)
    assert ThermalTest.for_motor(small).rated_c == 55.0
    assert ThermalTest.for_motor(small).ceiling_c == 45.0
    assert InertiaFrictionTest.for_motor(small).kt_nm_a == 0.005
    assert LockedRigCheck.for_motor(small).kt_nm_a == 0.005
    assert EfficiencyMapTest.for_motor(large).continuous_current_a == 60.0
    assert CurrentStepTest.for_motor(large).top_current_a == 120.0
    assert PhaseTest.for_motor(large).current_a == 30.0
