"""Unit tests for motor files (decisions 024 and 030).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import hashlib
import math
from dataclasses import replace
from pathlib import Path

import pytest

from motorbench.app import simulated_motor
from motorbench.motors import (
    BOTWHEEL,
    BOTWHEEL_FILE,
    MotorFileError,
    MotorValues,
    SafetyLimits,
    SpecValue,
    load_motor,
)
from motorbench.rigs import RigFileError, load_rig

OTHER = """
name = "Example motor"
source = "Example maker, example datasheet"

[[published]]
key = "kt_nm_a"
label = "Torque constant"
value = 0.1
unit = "N·m/A"
convention = "per rms amp"

[[published]]
key = "kv_rpm_v"
label = "Speed constant"
value = 100.0
unit = "rpm/V"
convention = "line-to-line rms"

[[published]]
key = "phase_resistance_ohm"
label = "Phase resistance"
value = 0.2
unit = "Ω"
convention = "line to line"
note = "measured at 20 °C"

[[published]]
key = "pole_pairs"
label = "Pole pairs"
value = 7
unit = ""

[motor]
encoder_counts = 16384
gear_ratio = 1.0
thermistor = true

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
            "kt_nm_a",
            "Torque constant",
            0.951,
            "N·m/A",
            convention="per peak amp",
        ),
        SpecValue(
            "kv_rpm_v",
            "Speed constant",
            8.7,
            "rpm/V",
            convention="line-to-line peak",
        ),
        SpecValue(
            "phase_resistance_ohm",
            "Phase resistance",
            0.8,
            "Ω",
            convention="phase to neutral",
        ),
        SpecValue(
            "phase_inductance_mh",
            "Phase inductance",
            1.7,
            "mH",
            convention="phase to neutral",
        ),
        SpecValue("pole_pairs", "Pole pairs", 15, ""),
        SpecValue(
            "continuous_current_a", "Continuous current", 5.0, "A", "free air"
        ),
        SpecValue("peak_current_a", "Peak current", 15.0, "A", "for 3 s"),
    )
    assert BOTWHEEL.published.source.startswith("ODrive Robotics")
    assert BOTWHEEL_FILE.name == "botwheel.toml"


def test_the_botwheels_values_are_what_its_tests_start_from() -> None:
    # Decision 030: ODrive's table, in motorbench's conventions already.
    assert BOTWHEEL.values == MotorValues(
        pole_pairs=15,
        kt_nm_a=0.951,
        ke_v_s_rad=60.0 / (2.0 * math.pi * 8.7),
        phase_resistance_ohm=0.8,
        encoder_counts=3200,
        angle_resolution_deg=0.1125,
        continuous_current_a=5.0,
        peak_current_a=15.0,
        max_temp_c=100.0,
    )
    text = BOTWHEEL_FILE.read_text(encoding="utf-8").encode("utf-8")
    assert BOTWHEEL.sha256 == hashlib.sha256(text).hexdigest()


def test_another_motor_needs_only_its_file(tmp_path: Path) -> None:
    motor = load_motor(write(tmp_path, OTHER))
    assert motor.name == "Example motor"
    assert motor.published.motor == "Example motor"
    assert motor.limits.min_bus_v == 44.0
    assert isinstance(motor.limits.peak_time_s, float)


def test_published_values_are_converted_to_motorbenchs_conventions(
    tmp_path: Path,
) -> None:
    # Torque is Kt_rms I_rms and I_rms = I_peak / sqrt 2, so Kt per
    # peak amp is Kt per rms amp over sqrt 2; Kv the same; R measured
    # line to line is twice the phase's.
    motor = load_motor(write(tmp_path, OTHER))
    kt = motor.published.get("kt_nm_a")
    assert kt == SpecValue(
        "kt_nm_a",
        "Torque constant",
        pytest.approx(0.1 / math.sqrt(2.0)),  # type: ignore[arg-type]
        "N·m/A",
        convention="per rms amp",
        as_published=0.1,
    )
    r = motor.published.get("phase_resistance_ohm")
    assert r is not None
    assert (r.value, r.note, r.as_published) == (0.1, "measured at 20 °C", 0.2)
    kv_peak = 100.0 / math.sqrt(2.0)
    assert motor.values == MotorValues(
        pole_pairs=7,
        kt_nm_a=pytest.approx(0.1 / math.sqrt(2.0)),  # type: ignore[arg-type]
        ke_v_s_rad=pytest.approx(60.0 / (2.0 * math.pi * kv_peak)),  # type: ignore[arg-type]
        phase_resistance_ohm=0.1,
        encoder_counts=16384,
        angle_resolution_deg=360.0 / 16384,
        continuous_current_a=8.0,
        peak_current_a=20.0,
        max_temp_c=90.0,
        min_bus_v=44.0,
    )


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
        ('unit = "N·m/A"', "unit = 1", "must be text"),
        ('"per rms amp"', '"per amp"', "'kt_nm_a' needs its convention, one"),
        ('convention = "per rms amp"\n', "", "'kt_nm_a' needs its convention"),
        ('value = 7\nunit = ""', 'value = 7\nconvention = "rms"', "takes no"),
        ('key = "pole_pairs"', 'key = "poles"', "'pole_pairs' is needed"),
        ("value = 7\n", "value = 7.5\n", "'pole_pairs' must be a whole"),
        ("value = 0.2\n", "value = -0.2\n", "'phase_resistance_ohm' must be"),
        ("[motor]", "[motr]", "no [motor] table"),
        ("encoder_counts = 16384\n", "", "[motor] misses encoder_counts"),
        ("thermistor = true", "thermistor = true\nrpm = 1", "[motor] has unk"),
        ("encoder_counts = 16384", "encoder_counts = 0", "whole number above"),
        ("gear_ratio = 1.0", "gear_ratio = 6.0", "'gear_ratio' must be 1"),
        ("thermistor = true", "thermistor = false", "'thermistor' must be"),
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


@pytest.mark.parametrize(
    ("published", "message"),
    [("published = 1", "must be a list"), ("published = [1]", r"be a \[\[")],
)
def test_published_values_must_be_tables(
    tmp_path: Path, published: str, message: str
) -> None:
    text = 'name = "Example motor"\nsource = "Example"\n' + published + "\n"
    with pytest.raises(MotorFileError, match=message):
        load_motor(write(tmp_path, text))


def test_a_published_key_given_twice_is_refused(tmp_path: Path) -> None:
    again = (
        '[[published]]\nkey = "kt_nm_a"\nlabel = "Again"\nvalue = 0.2\n'
        'convention = "per peak amp"\n\n'
    )
    twice = OTHER.replace("[limits]", again + "[limits]")
    with pytest.raises(MotorFileError, match="'kt_nm_a' is given twice"):
        load_motor(write(tmp_path, twice))


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(MotorFileError, match="cannot be read"):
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


def test_safety_limits_reject_inconsistent_current_or_bus_window() -> None:
    # Audit F79: SafetyLimits validates its own invariants, including
    # when strictest() combines disjoint bus windows.
    with pytest.raises(ValueError, match="continuous current"):
        replace(BOTWHEEL.limits, peak_current_a=3.0)
    with pytest.raises(ValueError, match="bus voltage window"):
        replace(BOTWHEEL.limits, min_bus_v=42.0, max_bus_v=40.0)
    with pytest.raises(ValueError, match="bus voltage window"):
        replace(BOTWHEEL.limits, min_bus_v=-1.0)
    bus_48 = replace(BOTWHEEL.limits, min_bus_v=42.0, max_bus_v=56.0)
    with pytest.raises(ValueError, match="bus voltage window"):
        bus_48.strictest(BOTWHEEL.limits)


def test_a_line_to_line_inductance_is_halved(tmp_path: Path) -> None:
    # Audit F90 (M01): a wye winding's phase-to-neutral inductance is
    # half the line-to-line one, as its resistance is (decision 030).
    text = OTHER.replace(
        "[motor]",
        """[[published]]
key = "phase_inductance_mh"
label = "Phase inductance"
value = 0.4
unit = "mH"
convention = "line to line"

[motor]""",
        1,
    )
    inductance = load_motor(write(tmp_path, text)).published.get(
        "phase_inductance_mh"
    )
    assert inductance is not None
    assert (inductance.value, inductance.as_published) == (0.2, 0.4)


def test_a_misspelt_table_or_non_utf8_file_is_refused(tmp_path: Path) -> None:
    # Audit F87: an unknown top-level key was ignored, and a file that
    # is not UTF-8 raised a bare UnicodeDecodeError.
    misspelt = OTHER.replace('name = "', 'nickname = "Ex"\nname = "', 1)
    with pytest.raises(MotorFileError, match="unknown key 'nickname'"):
        load_motor(write(tmp_path, misspelt))
    latin = tmp_path / "latin.toml"
    latin.write_bytes(OTHER.replace("Ω", "ohm").encode() + b"# caf\xe9\n")
    with pytest.raises(MotorFileError, match="not UTF-8 text"):
        load_motor(latin)
    with pytest.raises(RigFileError, match="not UTF-8 text"):
        load_rig(latin)
