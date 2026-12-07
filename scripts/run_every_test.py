"""Run every test at its defaults on the simulated BotWheel.

Usage: uv run python scripts/run_every_test.py [FOLDER] [--only NAME]

Each test runs as fast as the computer allows, on a bench set up the
way it needs, and saves a run folder (decision 005). The datasheet is
then written from the folders (decision 009). The audit's baseline was
made this way (docs/audit.md), so anyone can make it again.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from motorbench.controller import TESTS
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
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
    args = parser.parse_args(argv)
    for test_type in TESTS:
        if args.only and test_type.name not in args.only:
            continue
        test = test_type()
        bench = SimBench(configuration=test.configuration, seed=1)
        start_s = time.perf_counter()
        result, _ = record_run(
            test,
            bench.rig(),
            args.folder,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
            absorber_limits=ABSORBER_LIMITS,
        )
        took_s = time.perf_counter() - start_s
        print(f"{test.title}, {took_s:.1f} s: {test.headline(result)}")
    print(f"Datasheet: {write_datasheet(args.folder, BOTWHEEL_PUBLISHED)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
