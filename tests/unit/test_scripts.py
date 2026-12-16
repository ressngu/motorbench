"""The scripts in scripts/ run as the README says.

AI usage: drafted with Claude, GPT-6.3 Astra and GPT-6 in Codex;
reviewed and edited by me.
"""

import gc
import json
import os
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[2] / "scripts"


def main_of(name: str) -> Callable[[list[str]], int]:
    """Return a script's ``main``, without running it."""
    found: Callable[[list[str]], int] = runpy.run_path(
        str(SCRIPTS / f"{name}.py")
    )["main"]
    return found


def run_info(root: Path, test: str) -> dict[str, object]:
    """Return the ``run.json`` of the one run of a test under root."""
    (path,) = root.glob(f"*_{test}/run.json")
    info: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return info


def test_run_every_test_saves_each_run_and_the_datasheet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main = main_of("run_every_test")
    assert main([str(tmp_path), "--only", "phase", "rig_check_locked"]) == 0
    folders = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
    assert sorted(name.split("_", 2)[2] for name in folders) == [
        "phase",
        "rig_check_locked",
    ]
    assert (tmp_path / "datasheet.md").is_file()
    printed = capsys.readouterr().out
    # Commissioning order: the locked rig check comes first (audit F49).
    assert (
        0
        <= printed.index("Rig check, locked, ")
        < printed.index("Phase resistance and inductance, ")
    )
    assert "Datasheet: " in printed


def test_run_every_test_calibrates_the_cradle_before_the_tests_using_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Audit F49: in the window's datasheet order the torque constant ran
    # before the calibration, so an empty folder gave it none, and a
    # second run into the same folder gave it one.
    main = main_of("run_every_test")
    assert (
        main([str(tmp_path), "--only", "torque_constant", "calibration"]) == 0
    )
    calibration = run_info(tmp_path, "calibration")
    corrected = run_info(tmp_path, "torque_constant")["cradle_calibration"]
    assert isinstance(corrected, dict)
    (folder,) = tmp_path.glob("*_calibration")
    assert corrected["run"] == folder.name
    assert calibration["outcome"] == "completed"
    printed = capsys.readouterr().out
    assert printed.index("Cradle calibration, ") < printed.index(
        "Torque constant, "
    )


def test_kt_demo_records_its_files_and_the_cradles_calibration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Audit F94: the demonstration left out the motor and rig files, so
    # its run had no provenance and ignored the folder's calibration.
    assert (
        main_of("run_every_test")([str(tmp_path), "--only", "calibration"])
        == 0
    )
    assert main_of("kt_demo")([str(tmp_path)]) == 0
    info = run_info(tmp_path, "torque_constant")
    assert isinstance(info["motor_file"], dict)
    assert isinstance(info["rig_file"], dict)
    assert isinstance(info["cradle_calibration"], dict)
    printed = capsys.readouterr().out
    assert "True Kt = " in printed
    assert "Saved to " in printed


def test_guide_figures_copies_each_tests_newest_plot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = tmp_path / "runs"
    assert main_of("run_every_test")([str(runs), "--only", "phase"]) == 0
    figures = tmp_path / "figures"
    # Only one test has a run, so the others are listed as missing.
    assert main_of("guide_figures")([str(runs), "--into", str(figures)]) == 1
    (folder,) = (p for p in runs.iterdir() if p.is_dir())
    copied = figures / "phase.png"
    assert copied.read_bytes() == (folder / "plot.png").read_bytes()
    assert [p.name for p in figures.iterdir()] == ["phase.png"]
    printed = capsys.readouterr().out
    assert "No run with a plot for: torque_constant, " in printed


def test_run_every_test_refuses_an_unknown_test(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main_of("run_every_test")([str(tmp_path), "--only", "no_such_test"])


def test_measure_timing_prints_the_lateness_and_its_histogram(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = main_of("measure_timing")
    args = ["--seconds", "0.05", "--rows", "200", "--block-s", "0.02"]
    assert main(args) == 0
    printed = capsys.readouterr().out
    assert (
        "50 ticks of 1 ms, writing thread, switch interval 0.1 ms" in printed
    )
    assert "Lateness: median " in printed
    assert "Histogram: < 0.1 ms: " in printed
    assert "Longest time between ticks: " in printed


def test_measure_timing_needs_time_and_leaves_gc_as_it_was(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Audit F80: --seconds 0 divided by zero, and --gc-off turned the
    # collector back on even for a caller that had it off.
    main = main_of("measure_timing")
    with pytest.raises(SystemExit):
        main(["--seconds", "0"])
    assert "--seconds must be more than 0" in capsys.readouterr().err
    gc.disable()
    try:
        assert main(["--seconds", "0.02", "--rows", "10", "--gc-off"]) == 0
        assert not gc.isenabled()
    finally:
        gc.enable()


def test_run_every_test_accepts_a_unit(tmp_path: Path) -> None:
    # Decision 035. The script scopes the sheet and the run together.
    assert (
        main_of("run_every_test")(
            [str(tmp_path), "--unit", "BW-02", "--only", "rig_check_locked"]
        )
        == 0
    )
    assert (tmp_path / "datasheet-BW-02.md").is_file()
    assert run_info(tmp_path, "rig_check_locked")["unit"] == {
        "id": "BW-02",
        "label": "",
    }


def test_redirected_results_keep_their_units_and_datasheet(
    tmp_path: Path,
) -> None:
    # F119, decision 009. Redirecting Ω through a Windows pipe stopped
    # default script before it wrote the sheet.
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "run_every_test.py"),
            str(tmp_path),
            "--only",
            "phase",
        ],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=True,
    )
    assert "Ω" in result.stdout.decode("utf-8")
    assert (tmp_path / "datasheet.md").is_file()


def test_a_unit_alias_is_refused_before_a_second_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # F114, decision 035. Windows maps both IDs to the same file.
    main = main_of("run_every_test")
    args = [str(tmp_path), "--only", "rig_check_locked", "--unit"]
    assert main([*args, "BW-01"]) == 0
    sheet = tmp_path / "datasheet-BW-01.md"
    first = sheet.read_bytes()
    assert main([*args, "bw-01"]) == 1
    assert "existing unit ID BW-01" in capsys.readouterr().err
    assert main([*args, "UNASSIGNED"]) == 1
    assert "existing unit ID unassigned" in capsys.readouterr().err
    assert sheet.read_bytes() == first
    assert len(list(tmp_path.glob("*/run.json"))) == 1
