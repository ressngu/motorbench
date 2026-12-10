"""Copy each test's plot from a set of runs into the guide's figures.

Usage: uv run python scripts/guide_figures.py RUNS [--into FOLDER]

The guide shows each test's plot from a simulated run (decision 034).
Make the runs with ``scripts/run_every_test.py``, at seed 1 and the
defaults, then run this script on their folder. For each test, the
newest run's ``plot.png`` is copied unchanged to
``src/motorbench/guide_figures/<test name>.png``. The rig checks are
left out: their plot is a list of checks, which the guide gives as a
table. A test without a run is listed, and the script then ends with
status 1.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import argparse
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from motorbench.controller import TESTS
from motorbench.guide import TESTS_WITHOUT_FIGURES

FIGURES = Path(__file__).parents[1] / "src" / "motorbench" / "guide_figures"
"""Where the guide's figures are kept."""


def newest_plot(runs: Path, name: str) -> Path | None:
    """Return the plot of a test's newest run, or None if it has none.

    A run folder is named by its start time and the test's name, such
    as ``2026-12-09_233036_torque_constant``, so the names sort in time.
    """
    folders = sorted(
        folder
        for folder in runs.iterdir()
        if folder.is_dir() and folder.name.split("_", 2)[-1] == name
    )
    for folder in reversed(folders):
        plot = folder / "plot.png"
        if plot.is_file():
            return plot
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Copy the plots, and report any test without a run."""
    parser = argparse.ArgumentParser(
        description="Copy each test's plot into the guide's figures."
    )
    parser.add_argument("runs", type=Path, help="the folder of run folders")
    parser.add_argument(
        "--into",
        type=Path,
        default=FIGURES,
        help="where the figures go (default: the package's guide_figures)",
    )
    args = parser.parse_args(argv)
    args.into.mkdir(parents=True, exist_ok=True)
    missing = []
    for test_type in TESTS:
        if test_type.name in TESTS_WITHOUT_FIGURES:
            continue
        plot = newest_plot(args.runs, test_type.name)
        if plot is None:
            missing.append(test_type.name)
            continue
        shutil.copyfile(plot, args.into / f"{test_type.name}.png")
        print(f"{test_type.title}: {plot.parent.name}")
    if missing:
        print(f"No run with a plot for: {', '.join(missing)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
