"""Software-in-the-loop test: the cradle's resonance.

The simulated cradle is given a mode the test doesn't know (decision
022). The test sees only the drive's current and the cradle's samples,
so finding the mode checks the whole chain, the drive's current loop
and noise included (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from pathlib import Path

import pytest

from motorbench.cradle_resonance import (
    CradleResonanceResult,
    CradleResonanceTest,
    flat_ratio,
)
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, MeasurementParams, SimBench

KT_AT_ZERO = BOTWHEEL.kt_nm_a * (
    1.0 + BOTWHEEL.emf_7th_fraction - BOTWHEEL.emf_5th_fraction
)
"""Kt where the simulated rotor locks, at angle 0: 2% under Kt, from
the torque ripple (decision 027)."""


def resonance(
    natural_hz: float, damping: float, root: Path
) -> CradleResonanceResult:
    """Run the test at its defaults on a cradle with this mode."""
    measurement = MeasurementParams(
        cradle_natural_hz=natural_hz, cradle_damping_ratio=damping
    )
    bench = SimBench(measurement=measurement, seed=1)
    result, _ = record_run(
        CradleResonanceTest(),
        bench.rig(),
        root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    return result


@pytest.mark.parametrize(
    ("natural_hz", "damping"), [(40.0, 0.05), (25.0, 0.3)]
)
def test_the_cradles_mode_is_found(
    natural_hz: float, damping: float, tmp_path: Path
) -> None:
    # The lightly damped mode is narrow, 4 Hz at half power against
    # 0.5 Hz between frequencies, so its damping reads about 1% high.
    result = resonance(natural_hz, damping, tmp_path)
    assert result.natural_hz == pytest.approx(natural_hz, rel=2e-3)
    assert result.damping_ratio == pytest.approx(damping, rel=0.02)
    flat = flat_ratio(damping) * natural_hz
    assert result.flat_hz == pytest.approx(flat, rel=0.01)
    assert result.gain_nm_a == pytest.approx(KT_AT_ZERO, rel=5e-3)


def test_a_rigid_cradle_is_flat_and_reads_kt(tmp_path: Path) -> None:
    result = resonance(0.0, 0.05, tmp_path)
    assert math.isnan(result.natural_hz)
    assert result.flat_is_lower_bound
    assert result.flat_hz > 199.0
    assert result.gain_nm_a == pytest.approx(KT_AT_ZERO, rel=1e-3)
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert "| Cradle flat within 5% up to at least |" in sheet
    assert (
        "| Cradle's gain at low frequency, torque per amp (Kt at one rotor"
        " angle) |"
    ) in sheet
