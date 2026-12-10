"""The scripts in scripts/ run as the README says.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import runpy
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


def test_run_every_test_saves_each_run_and_the_datasheet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main = main_of("run_every_test")
    assert main([str(tmp_path), "--only", "rig_check_locked", "phase"]) == 0
    folders = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
    assert [name.split("_", 2)[2] for name in folders] == [
        "phase",
        "rig_check_locked",
    ]
    assert (tmp_path / "datasheet.md").is_file()
    printed = capsys.readouterr().out
    assert "Phase resistance and inductance, " in printed
    assert "Datasheet: " in printed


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
