"""Unit tests for the cradle calibration.

The analysis is checked against readings made from a known cradle; the
protocol, on a short run of the simulator with an operator that keeps
a list of what it was asked.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from dataclasses import replace

import pytest

from motorbench.calibration import (
    CalibrationSettings,
    CalibrationTest,
    Series,
    Side,
    analyze_side,
)
from motorbench.events import ListSink, Progress, TorqueSamples, TrialRow
from motorbench.interfaces import HangMasses, Operator
from motorbench.procedure import Configuration
from motorbench.sim import SimBench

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

    def carry_out(self, step: HangMasses) -> None:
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
