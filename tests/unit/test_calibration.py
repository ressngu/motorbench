"""Unit tests for the cradle calibration.

The analysis is checked against readings made from a known cradle; the
protocol, on a short run of the simulator with an operator that keeps
a list of what it was asked; the correction, on known readings.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from motorbench.calibration import (
    CalibrationSettings,
    CalibrationTest,
    Series,
    Side,
    analyze_side,
)
from motorbench.cogging import CoggingTest
from motorbench.cradle import CalibratedTorqueSensor, CradleCalibration
from motorbench.events import ListSink, Progress, TorqueSamples, TrialRow
from motorbench.interfaces import (
    HangMasses,
    Operator,
    OperatorStep,
    TorqueSensor,
    TorqueSeries,
)
from motorbench.procedure import Configuration
from motorbench.sim import SimBench
from motorbench.torque_constant import TorqueConstantTest

REFERENCE = (1.0, 2.0, 3.0, 4.0, 5.0)
"""Five steps of reference torque, N*m."""


def side_of(
    gain: float, backlash_nm: float = 0.0, spread_nm: float = 0.0
) -> Side:
    """Readings of a cradle with this gain, backlash and series spread.

    Rising, the reading lags by the backlash; falling, it leads by it,
    so the two differ by twice the backlash. The second series reads
    spread_nm higher at every step.
    """
    series = []
    for number in range(2):
        shift = number * spread_nm
        rising = tuple(gain * (m - backlash_nm) + shift for m in REFERENCE)
        falling = tuple(
            gain * (m + backlash_nm) + shift for m in REFERENCE[:-1]
        )
        series.append(Series(0.0, rising, falling, 0.0))
    return Side(1, REFERENCE, tuple(series))


def test_a_perfect_cradle_has_only_the_references_uncertainty() -> None:
    result = analyze_side(side_of(1.02), reference_rel_u=0.0004)
    assert result.sensitivity == pytest.approx(1.02)
    assert result.sensitivity_ci95 == pytest.approx(0.0, abs=1e-12)
    assert max(result.reversibility) == pytest.approx(0.0, abs=1e-12)
    assert result.uncertainty == pytest.approx((0.0008,) * 5)  # 2 w_ref


def test_backlash_shows_as_reversibility() -> None:
    # Falling reads 2 * 0.01 N*m above rising: 0.02 / 1.0 at the first
    # step, 0.02 / 4.0 at the fourth, nothing at the top.
    result = analyze_side(side_of(1.0, backlash_nm=0.01), reference_rel_u=0.0)
    expected = [0.02 / (m - 0.01) for m in REFERENCE[:-1]] + [0.0]
    assert result.reversibility == pytest.approx(expected)


def test_series_that_differ_show_as_repeatability() -> None:
    result = analyze_side(side_of(1.0, spread_nm=0.005), reference_rel_u=0.0)
    mean = [m + 0.0025 for m in REFERENCE]
    assert result.repeatability == pytest.approx([0.005 / x for x in mean])


def test_the_reference_uncertainty_adds_mass_arm_and_gravity() -> None:
    s = CalibrationSettings(mass_tolerance_pct=0.01, arm_tolerance_mm=0.15)
    expected = math.hypot(1e-4, 1e-3, 1e-4) / math.sqrt(3.0)
    assert s.reference_rel_u == pytest.approx(expected)


def test_the_operator_is_told_what_to_hang() -> None:
    assert HangMasses(2.0, 0.15).instruction == (
        "Hang 2 kg in all on the positive arm, 150 mm from the axis, then"
        " press Continue."
    )
    assert "negative arm" in HangMasses(1.0, -0.15).instruction
    assert HangMasses(0.0, 0.15).instruction.startswith("Take every mass")


class Recorder(Operator):
    """Carries out each step on the bench, and keeps a list of them."""

    def __init__(self, inner: Operator) -> None:
        self.inner = inner
        self.steps: list[HangMasses] = []

    def carry_out(self, step: OperatorStep) -> None:
        assert isinstance(step, HangMasses)  # the calibration's only step
        self.steps.append(step)
        self.inner.carry_out(step)


def test_a_short_run_preloads_then_steps_up_and_down_on_each_side() -> None:
    settings = CalibrationSettings(
        steps=2, preloads=1, settle_s=1.0, record_s=1.0, top_mass_kg=2.0
    )
    test = CalibrationTest(settings)
    bench = SimBench(configuration=Configuration.FREE)
    operator = bench.rig().operator
    assert operator is not None
    recorder = Recorder(operator)
    events = ListSink()
    test.execute(replace(bench.rig(), operator=recorder), events)
    masses = [step.mass_kg for step in recorder.steps]
    one_side = [2.0, 0.0] + [1.0, 2.0, 1.0, 0.0] * 2  # preload, 2 series
    assert masses == one_side * 2
    arms = {step.arm_m for step in recorder.steps}
    assert arms == {0.15, -0.15}
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert len(rows) == test.readings() == 2 * 2 * 5
    assert rows[2]["reference_nm"] == pytest.approx(2.0 * 9.81 * 0.15)
    blocks = [e for e in events.events if isinstance(e, TorqueSamples)]
    assert len(blocks) == len(rows)  # every reading's samples are kept
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert progress[-1].done == progress[-1].total == len(rows)


def test_it_needs_an_operator_and_the_free_shaft() -> None:
    assert CalibrationTest.needs_operator
    assert CalibrationTest.configuration is Configuration.FREE
    rig = replace(
        SimBench(configuration=Configuration.FREE).rig(), operator=None
    )
    with pytest.raises(ValueError, match="operator"):
        CalibrationTest().check_rig(rig)


def test_settings_follow_decision_18() -> None:
    names = [row.name for row in CalibrationTest.params()]
    assert names[:4] == ["arm_mm", "top_mass_kg", "steps", "preloads"]
    defaults = CalibrationTest().settings_dict()
    assert defaults["steps"] == 5  # cg-14: five steps or more
    assert defaults["preloads"] == 3


def test_its_datasheet_lines_and_headline() -> None:
    test = CalibrationTest()
    rows = test.datasheet_rows(
        {
            "sensitivity_pos": 1.02,
            "sensitivity_ci95_pos": 0.001,
            "sensitivity_neg": 1.019,
            "sensitivity_ci95_neg": 0.001,
            "uncertainty_pct": 0.4,
            "reversibility_pct": 0.27,
        }
    )
    assert [row.key for row in rows] == [
        "cradle_sensitivity_pos",
        "cradle_sensitivity_neg",
        "cradle_uncertainty_pct",
        "cradle_reversibility_pct",
    ]


# Applying it (decision 019)

CRADLE = CradleCalibration(
    "2026-12-04_090000_calibration", 1.02, 0.98, 0.44, 1.4715, 7.3575
)
"""A cradle 2% high on the positive side, 2% low on the negative."""


def test_readings_are_divided_by_their_signs_sensitivity() -> None:
    corrected = CRADLE.correct(np.array([1.02, 0.0, -0.98]))
    assert list(corrected) == pytest.approx([1.0, 0.0, -1.0])


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan])
def test_a_sensitivity_that_isnt_positive_is_refused(bad: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        replace(CRADLE, sensitivity_neg=bad)


def test_a_saved_calibration_gives_its_range() -> None:
    summary = {
        "sensitivity_pos": 1.02,
        "sensitivity_neg": 0.98,
        "uncertainty_pct": 0.44,
    }
    settings = CalibrationTest().settings_dict()
    calibration = CradleCalibration.from_run("a run", settings, summary)
    top_nm = 5.0 * 9.81 * 0.15  # 5 kg at 150 mm, in five steps
    assert calibration.low_nm == pytest.approx(top_nm / 5.0)
    assert calibration.high_nm == pytest.approx(top_nm)
    assert calibration == replace(
        CRADLE,
        run="a run",
        low_nm=calibration.low_nm,
        high_nm=calibration.high_nm,
    )


class Fixed(TorqueSensor):
    """Reads the same two samples each time, and counts its tares."""

    def __init__(self) -> None:
        self.tares = 0

    def tare(self) -> None:
        self.tares += 1

    def read_block(self, duration_s: float) -> TorqueSeries:
        return TorqueSeries(np.array([0.0, 0.001]), np.array([2.04, -1.96]))


def test_the_calibrated_cradle_tares_then_corrects_what_it_reads() -> None:
    raw = Fixed()
    cradle = CalibratedTorqueSensor(raw, CRADLE)
    cradle.tare()
    block = cradle.read_block(0.002)
    assert raw.tares == 1
    assert list(block.torque_nm) == pytest.approx([2.0, -2.0])
    assert list(block.t_s) == [0.0, 0.001]


def test_only_the_tests_that_measure_with_the_cradle_are_corrected() -> None:
    assert TorqueConstantTest.calibrated_cradle
    assert CoggingTest.calibrated_cradle
    assert not CalibrationTest.calibrated_cradle  # it reads them raw


def test_analyze_side_applies_euramet_cg14_and_gum_divisors() -> None:
    # Audit F65 (decision 018, note of 2026-12-12): EURAMET cg-14 v2.0
    # Sec. 5.4 Table 2 (b'/sqrt(2), r/(2*sqrt(3)) entered twice,
    # f_a/sqrt(6)) and GUM Sec. 4.3.7 (f_0/sqrt(3) per DIN 51309 /
    # Weidinger et al. 2023 Eq. 26, h/(2*sqrt(3))).
    s1 = Series(
        zero_nm=0.0,
        rising_nm=(1.01, 2.00, 3.00, 4.00, 5.00),
        falling_nm=(1.03, 2.02, 3.02, 4.02),
        zero_after_nm=0.005,
        zero_fluctuation_nm=0.001,
    )
    s2 = Series(
        zero_nm=0.005,
        rising_nm=(1.025, 2.015, 3.015, 4.015, 5.015),
        falling_nm=(1.045, 2.035, 3.035, 4.035),
        zero_after_nm=0.010,
        zero_fluctuation_nm=0.001,
    )
    side = Side(1, REFERENCE, (s1, s2))
    ref_u = 0.0004
    result = analyze_side(side, reference_rel_u=ref_u)
    assert result.zero_error_nm == pytest.approx(0.005)
    assert result.resolution_nm == pytest.approx(0.001)
    size = [abs(v) for v in result.mean_nm]
    expected = [
        2.0
        * math.sqrt(
            (b_p / math.sqrt(2.0)) ** 2
            + 2.0 * (result.resolution_nm / s / (2.0 * math.sqrt(3.0))) ** 2
            + (result.zero_error_nm / size[-1] / math.sqrt(3.0)) ** 2
            + (f_a / math.sqrt(6.0)) ** 2
            + (h / (2.0 * math.sqrt(3.0))) ** 2
            + ref_u**2
        )
        for s, b_p, h, f_a in zip(
            size,
            result.repeatability,
            result.reversibility,
            result.fit_error,
            strict=True,
        )
    ]
    assert result.uncertainty == pytest.approx(expected, rel=1e-12)


def test_zero_drift_does_not_inflate_resolution_or_double_count_in_w() -> None:
    # Audit F65: monotonic 0.01 N*m/series drift gives f_0 = 0.01
    # without inflating resolution r (which comes from unloaded
    # sub-window fluctuation inside each zero block).
    s1 = Series(
        zero_nm=0.0,
        rising_nm=REFERENCE,
        falling_nm=REFERENCE[:-1],
        zero_after_nm=0.01,
    )
    s2 = Series(
        zero_nm=0.01,
        rising_nm=tuple(m + 0.01 for m in REFERENCE),
        falling_nm=tuple(m + 0.01 for m in REFERENCE[:-1]),
        zero_after_nm=0.02,
    )
    result = analyze_side(Side(1, REFERENCE, (s1, s2)), reference_rel_u=0.0)
    assert result.zero_error_nm == pytest.approx(0.01)
    assert result.resolution_nm == 0.0
    expected_w = 2.0 * (0.01 / REFERENCE[-1]) / math.sqrt(3.0)
    assert result.uncertainty == pytest.approx((expected_w,) * 5)


def test_quantization_step_floors_calibration_resolution() -> None:
    # Audit F65 (decision 3.2): the rig file's quantization step floors
    # resolution_nm even on a noise-free cradle.
    result = analyze_side(
        side_of(1.0), reference_rel_u=0.0, quantization_nm=0.002
    )
    assert result.resolution_nm == pytest.approx(0.002)
    expected = [
        2.0 * math.sqrt(2.0) * (0.002 / m / (2.0 * math.sqrt(3.0)))
        for m in REFERENCE
    ]
    assert result.uncertainty == pytest.approx(expected, rel=1e-12)
    settings = CalibrationSettings(
        steps=2, preloads=0, settle_s=1.0, record_s=1.0, top_mass_kg=2.0
    )
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    rig = replace(bench.rig(), cradle_resolution_nm=0.005)
    test = CalibrationTest(settings)
    run_result = test.analyze(test.execute(rig, ListSink()))
    assert test.summary(run_result)["resolution_nm"] == pytest.approx(0.005)
