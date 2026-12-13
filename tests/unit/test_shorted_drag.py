"""Unit tests for the drag with the phases shorted (decision 021).

The analysis is checked against points made from the model; the
protocol, on a short run of the simulator with an operator that keeps
a list of what it was asked.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from motorbench.driven import rpm
from motorbench.events import ListSink, Progress, TrialRow
from motorbench.interfaces import Operator, OperatorStep, ShortPhases
from motorbench.procedure import Configuration
from motorbench.safety import ABSORBER_LIMITS
from motorbench.shorted_drag import (
    SPEED_CAP_RAD_S,
    DragPoint,
    ShortedDragRun,
    ShortedDragSettings,
    ShortedDragTest,
    analyze_drag,
    drag_model,
)
from motorbench.sim import SimBench

DAMPING, TAU, POLES = 0.75, 2e-3, 15
"""A motor's low-speed damping, L/R and pole pairs, for made-up data."""


def points_of(
    speeds_rpm: list[float], friction_nm: float = 0.06, offset: float = 0.01
) -> tuple[DragPoint, ...]:
    """Each speed both ways, open then shorted, from the model.

    The cradle reads an offset, friction against the motion, and when
    shorted the model's drag too; the winding warms 1 K per speed.
    """
    points = []
    for shorted in (False, True):
        for k, v_rpm in enumerate(speeds_rpm):
            for sign in (1.0, -1.0):
                w = rpm(v_rpm)
                temp_c = 25.0 + k
                ratio = np.array([1.0 + 0.0039 * k])
                drag = float(
                    drag_model(np.array([w]), ratio, DAMPING, TAU, POLES)[0]
                )
                torque = offset - sign * (friction_nm + shorted * drag)
                points.append(
                    DragPoint(shorted, sign * w, sign * w, torque, temp_c)
                )
    return tuple(points)


def test_the_speeds_follow_the_settings() -> None:
    settings = ShortedDragSettings()
    assert settings.speeds_rad_s() == pytest.approx(
        [rpm(v) for v in range(5, 61, 5)]
    )
    with pytest.raises(ValueError, match="highest speed"):
        ShortedDragSettings(low_speed_rpm=30.0, high_speed_rpm=10.0)
    with pytest.raises(ValueError, match="Highest speed must be from 5 to 60"):
        ShortedDragSettings(high_speed_rpm=100.0)


def test_the_model_is_km_squared_at_low_speed_and_peaks_at_r_over_l() -> None:
    w = np.array([1e-3])
    one = np.ones(1)
    assert drag_model(w, one, DAMPING, TAU, POLES)[0] == pytest.approx(
        DAMPING * 1e-3, rel=1e-6
    )
    peak = 1.0 / (POLES * TAU)  # w_e = R / L
    at_peak = drag_model(np.array([peak]), one, DAMPING, TAU, POLES)[0]
    assert at_peak == pytest.approx(0.5 * DAMPING * peak)
    hot = drag_model(w, 1.1 * one, DAMPING, TAU, POLES)[0]
    assert hot == pytest.approx(DAMPING * 1e-3 / 1.1, rel=1e-5)


def test_the_fit_finds_the_damping_and_l_over_r() -> None:
    # The offset cancels between directions, and the open drag
    # between conditions, so the model comes back exactly.
    run = ShortedDragRun(points_of([5, 10, 20, 40, 60]), POLES)
    result = analyze_drag(run)
    assert result.damping_nm_s_rad == pytest.approx(DAMPING, rel=1e-6)
    assert result.time_constant_s == pytest.approx(TAU, rel=1e-4)
    assert result.open_drag_nm == pytest.approx([0.06] * 5)
    assert result.km_nm_sqrt_w == pytest.approx(math.sqrt(DAMPING))
    assert result.peak_speed_rad_s == pytest.approx(1.0 / (POLES * TAU))
    assert result.fit_r2 == pytest.approx(1.0)


def test_a_speed_held_one_way_only_is_an_error() -> None:
    points = points_of([5, 10])[:-1]  # the last shorted reverse is gone
    with pytest.raises(ValueError, match="10 rpm must be held both ways"):
        analyze_drag(ShortedDragRun(points, POLES))


class Watcher(Operator):
    """Carries out each step, noting whether the absorber was on."""

    def __init__(self, bench: SimBench) -> None:
        operator = bench.rig().operator
        assert operator is not None
        self.inner = operator
        self.bench = bench
        self.steps: list[tuple[OperatorStep, bool]] = []

    def carry_out(self, step: OperatorStep) -> None:
        absorber = self.bench.absorber_drive
        assert absorber is not None
        self.steps.append((step, absorber.enabled))
        self.inner.carry_out(step)


def test_a_short_run_holds_each_speed_open_then_shorted() -> None:
    settings = ShortedDragSettings(
        low_speed_rpm=20.0,
        high_speed_rpm=40.0,
        speed_step_rpm=20.0,
        settle_s=0.2,
        record_s=0.2,
        rest_s=0.1,
    )
    test = ShortedDragTest(settings)
    bench = SimBench(configuration=Configuration.DRIVEN)
    watcher = Watcher(bench)
    events = ListSink()
    run = test.execute(replace(bench.rig(), operator=watcher), events)
    assert watcher.steps == [
        (ShortPhases(shorted=True), False),
        (ShortPhases(shorted=False), False),
    ]  # the absorber is off while hands are at the leads
    assert [
        (p.shorted, round(p.command_rad_s / rpm(1.0))) for p in run.points
    ] == [
        (False, 20),
        (False, -20),
        (False, 40),
        (False, -40),
        (True, 20),
        (True, -20),
        (True, 40),
        (True, -40),
    ]
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert len(rows) == 8
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert progress[-1].done == progress[-1].total == 8
    assert not bench.drive.enabled  # never turned on
    assert not bench.motor.phases_shorted  # and undone
    # Shorted, the cradle reads the braking: more against the motion.
    open_fwd, shorted_fwd = run.points[0], run.points[4]
    assert shorted_fwd.torque_nm < open_fwd.torque_nm - 1.0


def test_it_needs_an_operator_the_driven_rig_and_a_capped_speed() -> None:
    assert ShortedDragTest.needs_operator
    assert ShortedDragTest.configuration is Configuration.DRIVEN
    assert ShortedDragTest.calibrated_cradle
    capped = ShortedDragTest().absorber_safety_limits(ABSORBER_LIMITS)
    assert capped.max_speed_rad_s == SPEED_CAP_RAD_S
    assert SPEED_CAP_RAD_S > rpm(60.0)
    rig = replace(
        SimBench(configuration=Configuration.DRIVEN).rig(), operator=None
    )
    with pytest.raises(ValueError, match="operator"):
        ShortedDragTest().check_rig(rig)


def test_its_datasheet_lines() -> None:
    rows = ShortedDragTest.datasheet_rows(
        {
            "damping_nm_s_rad": 0.7535,
            "damping_ci95_nm_s_rad": 0.0001,
            "time_constant_ms": 2.124,
            "time_constant_ci95_ms": 0.005,
        }
    )
    assert [(r.key, r.unit, r.from_cradle) for r in rows] == [
        ("shorted_damping_nm_s_rad", "N·m·s/rad", True),
        ("electrical_time_constant_ms", "ms", False),
    ]


def test_the_instructions_name_the_leads() -> None:
    assert "join them together" in ShortPhases(shorted=True).instruction
    assert (
        "connect them to its drive" in ShortPhases(shorted=False).instruction
    )


class LeavesGuardOpen(Operator):
    """Shorts the phases and leaves the safety guard open."""

    def __init__(self, bench: SimBench) -> None:
        operator = bench.rig().operator
        assert operator is not None
        self._inner = operator
        self._bench = bench

    def carry_out(self, step: OperatorStep) -> None:
        self._inner.carry_out(step)
        if step == ShortPhases(shorted=True):
            self._bench.interlocks.state = replace(
                self._bench.interlocks.state, guard_closed=False
            )


def test_shorted_drag_refuses_to_restart_with_guard_open() -> None:
    # Audit F81, decision 032 (note of 2026-12-12): leaving the guard
    # open after shorting the phases stops the run before re-enabling
    # the absorber.
    settings = ShortedDragSettings(
        low_speed_rpm=20.0,
        high_speed_rpm=40.0,
        speed_step_rpm=20.0,
        settle_s=0.2,
        record_s=0.2,
        rest_s=0.1,
    )
    bench = SimBench(configuration=Configuration.DRIVEN)
    absorber = bench.absorber_drive
    assert absorber is not None
    enables_after_open_guard = 0
    original_enable = absorber.enable

    def spy_enable() -> None:
        nonlocal enables_after_open_guard
        if not bench.interlocks.read().guard_closed:
            enables_after_open_guard += 1
        original_enable()

    absorber.enable = spy_enable  # type: ignore[method-assign]
    rig = replace(bench.rig(), operator=LeavesGuardOpen(bench))
    with pytest.raises(ValueError, match="Close the guard"):
        ShortedDragTest(settings).run(rig, ListSink())
    assert enables_after_open_guard == 0
    assert not absorber.enabled
