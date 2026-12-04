"""Software-in-the-loop test: the phase resistance and inductance.

The simulated drive measures the BotWheel's phases as ODrive's motor
calibration does (decision 017). The test sees only the drive's
answers and readings, so this checks the whole chain, the correction
to 25 °C included (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import re
from pathlib import Path
from typing import Any

import pytest

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.events import ListSink
from motorbench.phase import PhaseResult, PhaseTest
from motorbench.procedure import TestProcedure
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
)


def run_from(start_temp_c: float) -> PhaseResult:
    """Run the test, at its defaults, on a motor this warm."""
    test = PhaseTest()
    bench = SimBench(seed=1, start_temp_c=start_temp_c)
    return test.analyze(test.execute(bench.rig(), ListSink()))


@pytest.mark.parametrize("start_temp_c", [25.0, 60.0])
def test_the_published_phase_is_found_at_25_c(start_temp_c: float) -> None:
    # The simulated BotWheel is built from ODrive's 0.8 ohm and 1.7 mH.
    # Started hot, it reads about 14% more, which the correction takes
    # back out.
    result = run_from(start_temp_c)
    assert result.resistance_ohm == pytest.approx(
        BOTWHEEL.phase_resistance_ohm, rel=0.01
    )
    assert result.inductance_h == pytest.approx(
        BOTWHEEL.phase_inductance_h, rel=0.02
    )
    hot = start_temp_c > 50.0
    raw_ohm = result.trials[0].resistance_ohm
    assert (raw_ohm > 1.1 * BOTWHEEL.phase_resistance_ohm) == hot


def test_the_phase_and_kt_runs_give_the_motor_constant(tmp_path: Path) -> None:
    quick = TorqueConstantSettings(
        levels_a=(-2.0, 0.0, 2.0), trials=2, settle_s=0.5, record_s=1.0
    )
    tests: list[TestProcedure[Any, Any]] = [
        PhaseTest(),
        TorqueConstantTest(quick),
    ]
    for test in tests:
        bench = SimBench(seed=1)
        record_run(
            test,
            bench.rig(),
            tmp_path,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert "| Phase resistance (phase to neutral, 25 °C) |" in sheet
    assert "| Phase inductance (phase to neutral) |" in sheet
    found = re.search(r"\| Motor constant Km \| ([0-9.]+) ±", sheet)
    assert found is not None
    expected = BOTWHEEL.kt_nm_a / math.sqrt(
        1.5 * BOTWHEEL.phase_resistance_ohm
    )
    assert float(found.group(1)) == pytest.approx(expected, rel=0.02)
