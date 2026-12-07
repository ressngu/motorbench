"""Software-in-the-loop test: the drag with the phases shorted.

The simulated operator shorts the simulated BotWheel's phases, whose
current the simulator works out from the back-EMF, the resistance and
the inductance (decision 021). The test sees only the cradle and the
drives' readings, so finding the built-in Km and L/R checks the whole
chain (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import re
from pathlib import Path
from typing import Any

import pytest

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.phase import PhaseTest
from motorbench.procedure import TestProcedure
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.shorted_drag import ShortedDragResult, ShortedDragTest
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.torque_constant import (
    TorqueConstantSettings,
    TorqueConstantTest,
)


def record[ResultT](test: TestProcedure[Any, ResultT], root: Path) -> ResultT:
    """Record a test at seed 1 in the runs folder."""
    bench = SimBench(configuration=test.configuration, seed=1)
    result, _ = record_run(
        test,
        bench.rig(),
        root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    return result


@pytest.fixture(scope="module")
def runs(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[ShortedDragResult, Path]:
    """The default drag run, with phase and Kt runs beside it."""
    root = tmp_path_factory.mktemp("runs")
    quick = TorqueConstantSettings(
        levels_a=(-2.0, 0.0, 2.0), trials=2, settle_s=0.5, record_s=1.0
    )
    record(PhaseTest(), root)
    record(TorqueConstantTest(quick), root)
    return record(ShortedDragTest(), root), root


def test_the_built_in_km_and_l_over_r_come_back(
    runs: tuple[ShortedDragResult, Path],
) -> None:
    # Kt^2 / (1.5 R) and L / R of the simulated BotWheel, built from
    # ODrive's 0.951 N*m/A, 0.8 ohm and 1.7 mH.
    result, _ = runs
    p = BOTWHEEL
    damping = p.kt_nm_a**2 / (1.5 * p.phase_resistance_ohm)
    assert result.damping_nm_s_rad == pytest.approx(damping, rel=1e-3)
    tau = p.phase_inductance_h / p.phase_resistance_ohm
    assert result.time_constant_s == pytest.approx(tau, rel=0.01)
    # Extrapolated, the drag would peak near 300 rpm at 11.8 N*m
    # (decision 016), past what the absorber can hold.
    assert result.peak_drag_nm == pytest.approx(11.8, rel=0.02)


def test_both_kms_reach_the_datasheet_and_agree(
    runs: tuple[ShortedDragResult, Path],
) -> None:
    _, root = runs
    sheet = write_datasheet(root, BOTWHEEL_PUBLISHED).read_text("utf-8")
    found = re.search(
        r"\| Motor constant Km, from the shorted drag \| ([0-9.]+) ±", sheet
    )
    assert found is not None
    p = BOTWHEEL
    expected = p.kt_nm_a / math.sqrt(1.5 * p.phase_resistance_ohm)
    assert float(found.group(1)) == pytest.approx(expected, rel=1e-3)
    assert "The two agree within their intervals" in sheet
    assert "| Electrical time constant L/R (from the shorted drag" in sheet
