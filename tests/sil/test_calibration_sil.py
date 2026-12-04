"""Software-in-the-loop test: the cradle calibration (decision 018).

The simulated operator hangs the masses on a simulated cradle whose
gain and hysteresis the test doesn't know. The test only sees the
cradle's samples, so this checks the whole chain against the cradle
it was given (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path

import pytest

from motorbench.calibration import (
    CalibrationResult,
    CalibrationSettings,
    CalibrationTest,
)
from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.events import ListSink
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import GRAVITY_M_S2, MeasurementParams, SimBench

GAIN = 1.02
HYSTERESIS_NM = 0.002


def calibrate(measurement: MeasurementParams) -> CalibrationResult:
    """Calibrate a simulated cradle at the default settings."""
    test = CalibrationTest()
    bench = SimBench(
        measurement=measurement, configuration=Configuration.FREE, seed=1
    )
    return test.analyze(test.execute(bench.rig(), ListSink()))


def test_a_cradles_gain_and_hysteresis_are_found() -> None:
    # Rising, the cradle reads twice the hysteresis below falling, so at
    # the first step (1 kg at 150 mm) the reversibility is
    # 2h / (M - 2h). That offset also tilts the fit a little.
    result = calibrate(
        MeasurementParams(torque_gain=GAIN, cradle_hysteresis_nm=HYSTERESIS_NM)
    )
    first_nm = 1.0 * GRAVITY_M_S2 * 0.15
    for side in result.sides:
        assert side.sensitivity == pytest.approx(GAIN, rel=1e-3)
        expected = 2.0 * HYSTERESIS_NM / (first_nm - 2.0 * HYSTERESIS_NM)
        assert side.reversibility[0] == pytest.approx(expected, rel=0.05)
    assert result.uncertainty > 2.0 * expected / (2.0 * 3.0**0.5)


def test_a_perfect_cradle_leaves_the_references_uncertainty() -> None:
    result = calibrate(MeasurementParams())
    reference = 2.0 * CalibrationSettings().reference_rel_u
    for side in result.sides:
        assert side.sensitivity == pytest.approx(1.0, abs=1e-4)
    assert reference <= result.uncertainty < 1.2 * reference


def test_a_calibration_reaches_the_datasheet(tmp_path: Path) -> None:
    settings = CalibrationSettings(steps=2, preloads=0, settle_s=1.0)
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    record_run(
        CalibrationTest(settings),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert "| Cradle sensitivity, positive torque |" in sheet
    assert "| Cradle calibration uncertainty (k = 2) |" in sheet
