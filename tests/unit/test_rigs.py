"""Unit tests for rig files (decision 031).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from motorbench.rigs import (
    SIMULATED_FILE,
    SIMULATED_RIG,
    CradleSetup,
    RigFileError,
    load_rig,
)
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS

TEXT = SIMULATED_FILE.read_text(encoding="utf-8")


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "rig.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_simulated_rig_holds_what_the_code_held() -> None:
    # The absorber's limits and the 36 V bus of decisions 006 and 007.
    assert SIMULATED_RIG.name == "Simulated bench"
    assert SIMULATED_RIG.cradle == CradleSetup(
        arm_mm=150.0,
        load_cells="200 N pair (simulated)",
        full_scale_nm=30.0,
        recalibrate_days=30.0,
    )
    assert (SIMULATED_RIG.min_bus_v, SIMULATED_RIG.max_bus_v) == (32.0, 40.0)
    assert SIMULATED_RIG.absorber_limits == ABSORBER_LIMITS
    # Decision 032: the hub's switches, and the rig plan's 100 ms.
    assert SIMULATED_RIG.interlocks
    assert SIMULATED_RIG.reading_timeout_s == 0.1
    digest = hashlib.sha256(TEXT.encode("utf-8")).hexdigest()
    assert SIMULATED_RIG.sha256 == digest


def test_the_supply_narrows_a_motors_bus_window() -> None:
    assert SIMULATED_RIG.motor_limits(BOTWHEEL_LIMITS) == BOTWHEEL_LIMITS
    narrow = replace(SIMULATED_RIG, min_bus_v=34.0, max_bus_v=38.0)
    limits = narrow.motor_limits(BOTWHEEL_LIMITS)  # motor: 32 to 40 V
    assert (limits.min_bus_v, limits.max_bus_v) == (34.0, 38.0)
    assert limits.peak_current_a == BOTWHEEL_LIMITS.peak_current_a
    # Audit F79: a disjoint supply and motor window is refused at once.
    supply_48 = replace(SIMULATED_RIG, min_bus_v=44.0, max_bus_v=49.0)
    with pytest.raises(ValueError, match="bus voltage window"):
        supply_48.motor_limits(BOTWHEEL_LIMITS)


def test_a_run_records_the_file_and_the_cradles_setup() -> None:
    assert SIMULATED_RIG.record() == {
        "name": "Simulated bench",
        "sha256": SIMULATED_RIG.sha256,
        "cradle": {"arm_mm": 150.0, "load_cells": "200 N pair (simulated)"},
    }


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('name = "Simulated bench"', "", "'name' must be some text"),
        ("arm_mm = 150.0", "arm_mm = -150.0", "'arm_mm' must be above zero"),
        ("arm_mm = 150.0", "", "[cradle] misses arm_mm"),
        ("arm_mm = 150.0", "arm_mm = 150.0\nside = 1", "[cradle] has unknown"),
        ("[cradle]", "[cradel]", "unknown entries ['cradel']"),
        ("min_bus_v = 32.0", "min_bus_v = 45.0", "bus window"),
        ("full_scale_nm = 30.0", 'full_scale_nm = "30"', "must be a number"),
        ("max_call_gap_s = 0.5", "", "[absorber.limits] misses max_call_gap"),
        ("interlocks = true", "interlocks = 1", "must be true or false"),
        ("reading_timeout_s = 0.1", "reading_timeout_s = 0", "above zero"),
        ("interlocks = true\n", "", "[safety] misses interlocks"),
        ("[supply]", "[suply]", "unknown entries ['suply']"),
        (
            'name = "Simulated bench"',
            'name = "Simulated bench"\npositive = "cw"',
            '\'positive\' must be "counterclockwise" or "clockwise"',
        ),
    ],
)
def test_a_wrong_rig_file_is_refused_saying_where(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    assert old in TEXT
    path = write(tmp_path, TEXT.replace(old, new, 1))
    with pytest.raises(RigFileError, match=r"^rig\.toml: ") as error:
        load_rig(path)
    assert message in str(error.value)


def test_a_rig_file_says_which_way_positive_turns(tmp_path: Path) -> None:
    # Audit F19: the simulator has no shaft to see; a real rig says.
    assert SIMULATED_RIG.positive is None
    assert "positive" not in SIMULATED_RIG.record()
    stated = TEXT.replace(
        'name = "Simulated bench"',
        'name = "Simulated bench"\npositive = "counterclockwise"',
        1,
    )
    rig = load_rig(write(tmp_path, stated))
    assert rig.positive == "counterclockwise"
    assert rig.record()["positive"] == "counterclockwise"


def test_a_rig_without_an_absorber_has_no_absorber_limits(
    tmp_path: Path,
) -> None:
    locked_only = TEXT.split("[absorber]")[0]
    rig = load_rig(write(tmp_path, locked_only))
    assert rig.absorber is None
    assert rig.absorber_limits is None


def test_a_rig_needs_its_supply(tmp_path: Path) -> None:
    start, end = TEXT.index("# The bus the drives"), TEXT.index("[absorber]")
    with pytest.raises(RigFileError, match="no \\[supply\\] table"):
        load_rig(write(tmp_path, TEXT[:start] + TEXT[end:]))


def test_a_missing_or_broken_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RigFileError, match="cannot be read"):
        load_rig(tmp_path / "none.toml")
    with pytest.raises(RigFileError, match="not valid TOML"):
        load_rig(write(tmp_path, "name = "))


def test_a_rig_file_accepts_optional_cradle_resolution_and_refuses_bad_values(
    tmp_path: Path,
) -> None:
    # Audit F65 and F30 (decisions 3.2 and 3.6): optional indicator
    # quantization step in [cradle], defaulting to 0.0 without changing
    # CradleSetup.identity().
    assert SIMULATED_RIG.cradle.resolution_nm == 0.0
    stated = TEXT.replace(
        "recalibrate_days = 30.0",
        "recalibrate_days = 30.0\nresolution_nm = 0.002",
        1,
    )
    rig = load_rig(write(tmp_path, stated))
    assert rig.cradle.resolution_nm == pytest.approx(0.002)
    assert rig.cradle.identity() == SIMULATED_RIG.cradle.identity()
    bad_neg = TEXT.replace(
        "recalibrate_days = 30.0",
        "recalibrate_days = 30.0\nresolution_nm = -0.001",
        1,
    )
    with pytest.raises(RigFileError, match="resolution_nm"):
        load_rig(write(tmp_path, bad_neg))
    for bad in (-0.001, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="quantization"):
            replace(SIMULATED_RIG.cradle, resolution_nm=bad)
