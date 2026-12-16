"""Run every test at its defaults on the simulated BotWheel.

Usage: uv run python scripts/run_every_test.py [FOLDER] [--only NAME]

Each test runs as fast as the computer allows, on a bench set up the
way it needs, with the BotWheel's motor file and the simulated rig's
file, as the window runs it, and saves a run folder (decision 005). The
tests run in the order a new rig is commissioned (``TEST_GROUPS``,
decisions 026 and 031): the cradle's calibration comes before every
test that uses it, so all six are corrected by it on an empty folder,
and running again into the same folder gives the same calibration
status (decision 019; audit F49). The datasheet is then written from
the folders (decision 009). The audit's baseline and the report's
numbers are made this way (docs/audit.md), so anyone can make them
again.

AI usage: drafted with Claude, GPT-6.3 Astra and GPT-6 in Codex;
reviewed and edited by me.
"""

import argparse
import io
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from motorbench.controller import TEST_GROUPS, TESTS
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.motors import BOTWHEEL
from motorbench.rigs import SIMULATED_RIG
from motorbench.run_folder import record_run
from motorbench.sim import SimBench


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tests, print their times and results, write the sheet."""
    parser = argparse.ArgumentParser(
        description="Run every test on the simulator, then the datasheet."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        default=Path("runs"),
        help="where the run folders go (default: runs)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="NAME",
        choices=[test.name for test in TESTS],
        help="run only these tests, by name, such as torque_constant",
    )
    parser.add_argument("--unit", default="unassigned")
    args = parser.parse_args(argv)
    try:
        return run_tests(args.folder, args.unit, args.only)
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


def run_tests(folder: Path, unit: str, only: Sequence[str] | None) -> int:
    """Run each selected test and write one sheet for this unit."""
    for test_type in (t for _, group in TEST_GROUPS for t in group):
        if only and test_type.name not in only:
            continue
        test = test_type()
        bench = SimBench(configuration=test.configuration, seed=1)
        start_s = time.perf_counter()
        result, _ = record_run(
            test,
            bench.rig(),
            folder,
            rig_info=bench.describe(),
            limits=BOTWHEEL.limits,
            motor=BOTWHEEL,
            unit=unit,
            rig_file=SIMULATED_RIG,
        )
        took_s = time.perf_counter() - start_s
        print(f"{test.title}, {took_s:.1f} s: {test.headline(result)}")
    sheet = write_datasheet(
        folder,
        BOTWHEEL_PUBLISHED,
        unit=unit,
        digest=BOTWHEEL.sha256,
        rig=SimBench().describe(),
    )
    print(f"Datasheet: {sheet}")
    return 0


if __name__ == "__main__":
    # A Windows pipe may default to a code page without Ω or √.
    if isinstance(sys.stdout, io.TextIOWrapper) and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
