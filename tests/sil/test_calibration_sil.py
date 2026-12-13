"""Software-in-the-loop test: the cradle calibration (decision 018).

The simulated operator hangs the masses on a simulated cradle whose
gain and hysteresis the test doesn't know. The test only sees the
cradle's samples, so this checks the whole chain against the cradle
it was given (Lecture 17, slides 16 to 18). Then a torque-constant run
on the same cradle reads through the calibration (decision 019).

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
from motorbench.sim import BOTWHEEL, GRAVITY_M_S2, MeasurementParams, SimBench
from motorbench.torque_constant import (
    TorqueConstantResult,
    TorqueConstantSettings,
    TorqueConstantTest,
)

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
    # Audit F89: and below 1.2 times the reversibility. The divisors of
    # EURAMET cg-14 Table 2 give about 0.89 here; without them, as
    # before F65, W was at least twice the reversibility.
    assert result.uncertainty < 1.2 * expected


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


def test_a_calibration_corrects_the_torque_constant(tmp_path: Path) -> None:
    measurement = MeasurementParams(
        torque_gain=GAIN, cradle_hysteresis_nm=HYSTERESIS_NM
    )
    quick = TorqueConstantSettings(
        levels_a=(-2.0, 0.0, 2.0), trials=2, settle_s=0.5, record_s=1.0
    )

    def torque_constant(root: Path) -> TorqueConstantResult:
        bench = SimBench(measurement=measurement, seed=1)
        result, _ = record_run(
            TorqueConstantTest(quick),
            bench.rig(),
            root,
            rig_info=bench.describe(),
            limits=BOTWHEEL_LIMITS,
        )
        return result

    # Uncalibrated, Kt reads as high as the cradle. Each run of a test
    # within one second would want the same folder, so this one has its
    # own.
    before = torque_constant(tmp_path / "before")
    assert before.kt_nm_a == pytest.approx(GAIN * BOTWHEEL.kt_nm_a, rel=2e-3)
    settings = CalibrationSettings(preloads=1, settle_s=2.0, record_s=2.0)
    bench = SimBench(
        measurement=measurement, configuration=Configuration.FREE, seed=1
    )
    _, calibration = record_run(
        CalibrationTest(settings),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    after = torque_constant(tmp_path)
    assert after.kt_nm_a == pytest.approx(BOTWHEEL.kt_nm_a, rel=2e-3)
    sheet = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED).read_text("utf-8")
    assert f"| Torque constant | {calibration.name} |" in sheet
