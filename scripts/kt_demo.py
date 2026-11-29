"""Run the torque-constant test on the simulated BotWheel and save it.

Usage: uv run python scripts/kt_demo.py

Creates a run folder in ``runs/`` with all raw data (decision 005).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path

from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.torque_constant import TorqueConstantTest


def main() -> None:
    """Run the test, print the result and say where it was saved."""
    bench = SimBench(seed=1)
    result, folder = record_run(
        TorqueConstantTest(),
        bench.rig(),
        Path("runs"),
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    error_pct = 100 * (result.kt_nm_a / BOTWHEEL.kt_nm_a - 1)
    print(
        f"Kt = {result.kt_nm_a:.4f} ± {result.kt_ci95_nm_a:.4f} N·m/A (95%),"
        f" R² = {result.r_squared:.5f}"
    )
    print(f"True Kt = {BOTWHEEL.kt_nm_a} N·m/A, error {error_pct:+.2f}%")
    print(f"Saved to {folder}")


if __name__ == "__main__":
    main()
