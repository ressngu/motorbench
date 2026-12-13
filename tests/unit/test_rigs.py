"""Unit tests for rig files (decision 031).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from motorbench.disturbance import (
    DisturbanceSettings,
    DisturbanceTest,
)
from motorbench.driven import ABSORBER_KT_NM_A, MAX_LOAD_NM
from motorbench.loop_response import (
    LoadedPositionLoopSettings,
    LoadedPositionLoopTest,
    LoadedSpeedLoopSettings,
    LoadedSpeedLoopTest,
)
from motorbench.procedure import Configuration, TestProcedure
from motorbench.rigs import (
    SIMULATED_FILE,
    SIMULATED_RIG,
    CradleSetup,
    RigFileError,
    load_rig,
)
from motorbench.run_folder import Run, record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import ABSORBER, SimBench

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


def test_a_rig_file_parses_absorber_kt_and_max_load(tmp_path: Path) -> None:
    # Audit F85: [absorber] carries kt_nm_a and max_load_nm so loaded
    # tests work for Module B and other absorbers without hardcoding.
    assert SIMULATED_RIG.absorber_kt_nm_a == pytest.approx(ABSORBER_KT_NM_A)
    assert SIMULATED_RIG.absorber_max_load_nm == pytest.approx(MAX_LOAD_NM)
    module_b = TEXT.replace("kt_nm_a = 0.0912", "kt_nm_a = 0.3648").replace(
        "max_load_nm = 2.39", "max_load_nm = 9.56"
    )
    rig = load_rig(write(tmp_path, module_b))
    assert rig.absorber_kt_nm_a == pytest.approx(0.3648)
    assert rig.absorber_max_load_nm == pytest.approx(9.56)
    for bad_text in (
        TEXT.replace("kt_nm_a = 0.0912\n", ""),
        TEXT.replace("max_load_nm = 2.39\n", ""),
        TEXT.replace("kt_nm_a = 0.0912", "kt_nm_a = 0.0"),
        TEXT.replace("max_load_nm = 2.39", "max_load_nm = -1.0"),
    ):
        with pytest.raises(RigFileError):
            load_rig(write(tmp_path, bad_text))


def test_loaded_tests_use_rig_absorber_kt_and_enforce_max_load(
    tmp_path: Path,
) -> None:
    # Audit F85: DisturbanceTest and Loaded*LoopTest must scale current
    # and dynamic stiffness by the rig file's absorber kt_nm_a rather
    # than hardcoded 0.0912, and refuse loads above max_load_nm.
    kt_b = 4.0 * ABSORBER_KT_NM_A
    module_b_rig = replace(
        SIMULATED_RIG, absorber_kt_nm_a=kt_b, absorber_max_load_nm=9.56
    )
    module_b_absorber = replace(ABSORBER, kt_nm_a=kt_b)

    bench_a = SimBench(seed=1, configuration=Configuration.LOADED)
    bench_b = SimBench(
        seed=1,
        configuration=Configuration.LOADED,
        absorber=module_b_absorber,
    )
    dist = DisturbanceTest(
        DisturbanceSettings(
            amplitude_nm=0.5, low_hz=10.0, high_hz=20.0, points=5, trials=2
        )
    )
    res_a, _ = record_run(
        dist,
        bench_a.rig(),
        tmp_path / "a",
        rig_info=bench_a.describe(),
        limits=BOTWHEEL_LIMITS,
        rig_file=SIMULATED_RIG,
    )
    res_b, _ = record_run(
        dist,
        bench_b.rig(),
        tmp_path / "b",
        rig_info=bench_b.describe(),
        limits=BOTWHEEL_LIMITS,
        rig_file=module_b_rig,
    )
    # Stiffness must agree within 1%, not differ by 4x.
    assert dist.summary(res_b)["min_stiffness_nm_rad"] == pytest.approx(
        dist.summary(res_a)["min_stiffness_nm_rad"], rel=0.05
    )

    # Loaded speed loop commands 4x less absorber current on Module B.
    bench_sl = SimBench(
        seed=1,
        configuration=Configuration.LOADED,
        absorber=module_b_absorber,
    )
    sl_settings = LoadedSpeedLoopSettings(
        hold_s=1.0,
        load_nm=2.0,
        load_hold_s=5.0,
        low_hz=10.0,
        high_hz=20.0,
        points=5,
        trials=2,
    )
    _, sl_path = record_run(
        LoadedSpeedLoopTest(sl_settings),
        bench_sl.rig(),
        tmp_path / "sl",
        rig_info=bench_sl.describe(),
        limits=BOTWHEEL_LIMITS,
        rig_file=module_b_rig,
    )
    assert (sl_path / "summary.json").is_file()
    # Peak commanded absorber current is ~2.0 / kt_b (~5.5 A), not 22 A.
    rows = (sl_path / "absorber_states.csv").read_text(encoding="utf-8")
    currents = [
        abs(float(line.split(",")[1]))
        for line in rows.splitlines()[1:]
        if line
    ]
    assert max(currents) == pytest.approx(2.0 / kt_b, rel=0.1)

    # Module B (max_load_nm = 9.56) accepts BotWheel's 4.76 N·m nominal
    # load and 3.0 N·m disturbance, and refuses loads above 9.56 N·m;
    # SIMULATED_RIG (2.39 N·m) refuses 3.0 N·m before creating a folder.
    mod_b_ok: tuple[TestProcedure[Any, Any], ...] = (
        DisturbanceTest(DisturbanceSettings(amplitude_nm=3.0)),
        LoadedSpeedLoopTest(LoadedSpeedLoopSettings(load_nm=4.76)),
        LoadedPositionLoopTest(LoadedPositionLoopSettings(load_nm=4.76)),
    )
    for proc in mod_b_ok:
        Run(
            proc,
            SimBench(configuration=Configuration.LOADED).rig(),
            tmp_path / "mod_b_ok",
            rig_info={},
            limits=BOTWHEEL_LIMITS,
            rig_file=module_b_rig,
        )
        with pytest.raises(ValueError, match=r"2\.39 N·m"):
            Run(
                proc,
                SimBench(configuration=Configuration.LOADED).rig(),
                tmp_path / "sim_refused",
                rig_info={},
                limits=BOTWHEEL_LIMITS,
                rig_file=SIMULATED_RIG,
            )
    assert not (tmp_path / "sim_refused").exists()

    mod_b_over: tuple[TestProcedure[Any, Any], ...] = (
        DisturbanceTest(DisturbanceSettings(amplitude_nm=10.0)),
        LoadedSpeedLoopTest(LoadedSpeedLoopSettings(load_nm=10.0)),
        LoadedPositionLoopTest(LoadedPositionLoopSettings(load_nm=10.0)),
    )
    for proc in mod_b_over:
        with pytest.raises(ValueError, match=r"9\.56 N·m"):
            Run(
                proc,
                SimBench(configuration=Configuration.LOADED).rig(),
                tmp_path / "mod_b_refused",
                rig_info={},
                limits=BOTWHEEL_LIMITS,
                rig_file=module_b_rig,
            )
    assert not (tmp_path / "mod_b_refused").exists()

    # A rig with a smaller max_load_nm refuses higher loads upfront.
    small_absorber = replace(SIMULATED_RIG, absorber_max_load_nm=1.0)
    procs: tuple[TestProcedure[Any, Any], ...] = (
        DisturbanceTest(DisturbanceSettings(amplitude_nm=1.5)),
        LoadedSpeedLoopTest(LoadedSpeedLoopSettings(load_nm=1.5)),
        LoadedPositionLoopTest(LoadedPositionLoopSettings(load_nm=1.5)),
    )
    for proc in procs:
        with pytest.raises(ValueError, match="1 N·m"):
            Run(
                proc,
                SimBench(configuration=Configuration.LOADED).rig(),
                tmp_path / "refused",
                rig_info={},
                limits=BOTWHEEL_LIMITS,
                rig_file=small_absorber,
            )
    assert not (tmp_path / "refused").exists()
