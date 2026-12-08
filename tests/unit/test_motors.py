"""Unit tests for motor files (decision 024).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path

import pytest

from motorbench.app import simulated_motor
from motorbench.motors import (
    BOTWHEEL,
    BOTWHEEL_FILE,
    MotorFileError,
    SafetyLimits,
    SpecValue,
    load_motor,
)

OTHER = """
name = "Example motor"
source = "Example maker, example datasheet"

[[published]]
key = "kt_nm_a"
label = "Torque constant"
value = 0.1
unit = "N·m/A"

[limits]
peak_current_a = 20.0
continuous_current_a = 8.0
peak_time_s = 2.0
max_temp_c = 90.0
max_speed_rad_s = 300.0
min_bus_v = 44.0
max_bus_v = 49.0
max_call_gap_s = 0.5
"""
"""A whole, valid motor file for a motor the simulator doesn't model."""


def write(tmp_path: Path, text: str, name: str = "motor.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_botwheel_file_holds_what_the_code_held() -> None:
    # The values decisions 006 and 009 gave, before they moved here.
    assert BOTWHEEL.name == "ODrive BotWheel"
    assert BOTWHEEL.limits == SafetyLimits(
        peak_current_a=15.0,
        continuous_current_a=5.0,
        peak_time_s=3.0,
        max_temp_c=100.0,
        max_speed_rad_s=30.0,
        min_bus_v=32.0,
        max_bus_v=40.0,
        max_call_gap_s=0.5,
    )
    assert BOTWHEEL.published.values == (
        SpecValue(
            "kt_nm_a", "Torque constant", 0.951, "N·m/A", "phase amplitude"
        ),
        SpecValue(
            "kv_rpm_v",
            "Speed constant",
            8.7,
            "rpm/V",
            "line-to-line amplitude",
        ),
        SpecValue(
            "phase_resistance_ohm",
            "Phase resistance",
            0.8,
            "Ω",
            "phase to neutral",
        ),
        SpecValue(
            "phase_inductance_mh",
            "Phase inductance",
            1.7,
            "mH",
            "phase to neutral",
        ),
        SpecValue("pole_pairs", "Pole pairs", 15, ""),
        SpecValue(
            "continuous_current_a", "Continuous current", 5.0, "A", "free air"
        ),
        SpecValue("peak_current_a", "Peak current", 15.0, "A", "for 3 s"),
    )
    assert BOTWHEEL.published.source.startswith("ODrive Robotics")
    assert BOTWHEEL_FILE.name == "botwheel.toml"


def test_another_motor_needs_only_its_file(tmp_path: Path) -> None:
    motor = load_motor(write(tmp_path, OTHER))
    assert motor.name == "Example motor"
    assert motor.published.motor == "Example motor"
    assert motor.published.get("kt_nm_a") == SpecValue(
        "kt_nm_a", "Torque constant", 0.1, "N·m/A"
    )
    assert motor.limits.min_bus_v == 44.0
    assert isinstance(motor.limits.peak_time_s, float)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('name = "Example motor"', "", "'name' must be some text"),
        ("value = 0.1", 'value = "0.1"', "published value 1: 'value' must"),
        ('unit = "N·m/A"', 'unit = "N·m/A"\nsign = 1', "unknown entries"),
        ("max_call_gap_s = 0.5", "", "[limits] misses max_call_gap_s"),
        ("max_temp_c", "max_tmp_c", "[limits] misses max_temp_c"),
        ("max_call_gap_s = 0.5", "max_call_gap_s = 0.5\nmax_g = 2", "unknown"),
        ("continuous_current_a = 8.0", "continuous_current_a = 25.0", "peak"),
        ("min_bus_v = 44.0", "min_bus_v = 50.0", "bus window"),
        ("peak_time_s = 2.0", "peak_time_s = -2.0", "'peak_time_s' must be"),
        ("max_speed_rad_s = 300.0", "max_speed_rad_s = inf", "finite"),
        ("[limits]", "[limitz]", "no [limits] table"),
        ("name = ", "name ", "not valid TOML"),
        ("[[published]]", "published = 1\n[[other]]", "must be a list"),
        ("[[published]]", "published = [1]\n[[other]]", "must be a [[pub"),
        ('unit = "N·m/A"', "unit = 1", "'unit' and 'note' must be text"),
    ],
)
def test_a_wrong_file_is_refused_saying_where(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    assert old in OTHER
    path = write(tmp_path, OTHER.replace(old, new, 1))
    with pytest.raises(MotorFileError, match=r"^motor\.toml: ") as error:
        load_motor(path)
    assert message in str(error.value)


def test_a_published_key_given_twice_is_refused(tmp_path: Path) -> None:
    again = '[[published]]\nkey = "kt_nm_a"\nlabel = "Again"\nvalue = 0.2\n\n'
    twice = OTHER.replace("[limits]", again + "[limits]")
    with pytest.raises(MotorFileError, match="'kt_nm_a' is given twice"):
        load_motor(write(tmp_path, twice))


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(MotorFileError, match="can't be read"):
        load_motor(tmp_path / "none.toml")


def test_the_simulator_takes_only_the_botwheel(tmp_path: Path) -> None:
    assert simulated_motor(None) is BOTWHEEL
    with pytest.raises(ValueError, match="models the ODrive BotWheel only"):
        simulated_motor(write(tmp_path, OTHER))
    # A BotWheel file with its own limits, such as for a 48 V bus, is
    # the BotWheel still.
    text = BOTWHEEL_FILE.read_text(encoding="utf-8")
    bus_48 = text.replace("max_bus_v = 40.0", "max_bus_v = 49.0")
    assert simulated_motor(write(tmp_path, bus_48)).limits.max_bus_v == 49.0
