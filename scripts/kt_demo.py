"""Run the torque-constant test on the simulated BotWheel and save it.

Usage: uv run python scripts/kt_demo.py [FOLDER]

Creates a run folder in FOLDER, ``runs/`` by default, with all raw data
(decision 005). It runs as the window and ``run_every_test.py`` do:
with the BotWheel's motor file and the simulated rig's file, so the run
records both, the cradle's guard and the rig's interlocks apply, and
the latest cradle calibration in the folder corrects it (decisions 024,
031 and 032; audit F94).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from motorbench.motors import BOTWHEEL
from motorbench.rigs import SIMULATED_RIG
from motorbench.run_folder import record_run
from motorbench.sim import BOTWHEEL as SIM_BOTWHEEL
from motorbench.sim import SimBench
from motorbench.torque_constant import TorqueConstantTest


def main(argv: Sequence[str] | None = None) -> int:
    """Run the test, print the result and say where it was saved."""
    parser = argparse.ArgumentParser(
        description="Run the torque-constant test on the simulator."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        default=Path("runs"),
        help="where the run folder goes (default: runs)",
    )
    args = parser.parse_args(argv)
    test = TorqueConstantTest()
    bench = SimBench(configuration=test.configuration, seed=1)
    result, folder = record_run(
        test,
        bench.rig(),
        args.folder,
        rig_info=bench.describe(),
        limits=BOTWHEEL.limits,
        motor=BOTWHEEL,
        rig_file=SIMULATED_RIG,
    )
    error_pct = 100 * (result.kt_nm_a / SIM_BOTWHEEL.kt_nm_a - 1)
    print(test.headline(result))
    print(f"True Kt = {SIM_BOTWHEEL.kt_nm_a} N·m/A, error {error_pct:+.2f}%")
    print(f"Saved to {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
