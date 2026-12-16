"""Unit tests for the drag with the phases shorted (decision 021).

The analysis is checked against points made from the model; the
protocol, on a short run of the simulator with an operator that keeps
a list of what it was asked.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy import optimize

from motorbench.driven import rpm
from motorbench.events import ListSink, Progress, TrialRow
from motorbench.interfaces import Operator, OperatorStep, ShortPhases
from motorbench.intervals import t95
from motorbench.motors import BOTWHEEL as BOTWHEEL_MOTOR
from motorbench.procedure import Configuration
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.shorted_drag import (
    SPEED_CAP_RAD_S,
    DragPoint,
    ShortedDragRun,
    ShortedDragSettings,
    ShortedDragTest,
    analyze_drag,
    drag_model,
    plot_drag,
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
        [rpm(v) for v in range(5, 51, 5)]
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
        high_speed_rpm=60.0,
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
        (False, 60),
        (False, -60),
        (True, 20),
        (True, -20),
        (True, 40),
        (True, -40),
        (True, 60),
        (True, -60),
    ]
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert len(rows) == 12
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert progress[-1].done == progress[-1].total == 12
    assert not bench.drive.enabled  # never turned on
    assert not bench.motor.phases_shorted  # and undone
    # Shorted, the cradle reads the braking: more against the motion.
    open_fwd, shorted_fwd = run.points[0], run.points[6]
    assert shorted_fwd.torque_nm < open_fwd.torque_nm - 1.0


def test_it_needs_an_operator_the_driven_rig_and_a_capped_speed() -> None:
    assert ShortedDragTest.needs_operator
    assert ShortedDragTest.configuration is Configuration.DRIVEN
    assert ShortedDragTest.calibrated_cradle
    capped = ShortedDragTest().absorber_safety_limits(ABSORBER_LIMITS)
    assert capped.max_speed_rad_s == SPEED_CAP_RAD_S
    assert SPEED_CAP_RAD_S > rpm(50.0)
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
        high_speed_rpm=60.0,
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


@pytest.mark.parametrize("high_rpm", [10.0, 15.0])
def test_settings_and_analysis_require_at_least_three_speeds(
    high_rpm: float,
) -> None:
    # Audit F54: fitting two parameters with 95% intervals requires at
    # least three distinct speeds.
    with pytest.raises(ValueError, match="three"):
        ShortedDragSettings(
            low_speed_rpm=10.0, high_speed_rpm=high_rpm, speed_step_rpm=5.0
        )
    with pytest.raises(ValueError, match="three"):
        analyze_drag(ShortedDragRun(points_of([10.0, 15.0]), POLES))


def test_upward_curved_drag_falls_back_to_linear_fit_with_finite_intervals(
    tmp_path: Path,
) -> None:
    # Audit F54: upward-curved drag drives tau -> 0 with a singular
    # Jacobian in the unconstrained fit; fall back to a 1-parameter
    # linear fit with finite damping/Km intervals and NaN L/R (no Inf).
    speeds = [float(v) for v in range(5, 61, 5)]
    points: list[DragPoint] = []
    for shorted in (False, True):
        for v_rpm in speeds:
            for sign in (1.0, -1.0):
                w = rpm(v_rpm)
                drag = DAMPING * w + (0.01 if v_rpm == 60.0 else 0.0)
                torque = -sign * (0.06 + shorted * drag)
                points.append(
                    DragPoint(shorted, sign * w, sign * w, torque, 25.0)
                )
    result = analyze_drag(ShortedDragRun(tuple(points), POLES))
    assert math.isfinite(result.damping_ci95_nm_s_rad)
    assert result.damping_ci95_nm_s_rad > 0.0
    assert math.isfinite(result.km_ci95_nm_sqrt_w)
    assert result.km_ci95_nm_sqrt_w > 0.0
    assert math.isnan(result.time_constant_s)
    assert math.isnan(result.time_constant_ci95_s)
    assert math.isnan(result.peak_speed_rad_s)
    assert math.isnan(result.peak_drag_nm)

    test = ShortedDragTest()
    summary = test.summary(result)
    assert all(math.isfinite(v) for v in summary.values())
    assert "time_constant_ms" not in summary
    assert "peak_drag_nm" not in summary
    rows = test.datasheet_rows(summary)
    assert [row.key for row in rows] == ["shorted_damping_nm_s_rad"]
    assert "L/R not resolved" in test.headline(result)
    path = tmp_path / "drag.png"
    plot_drag(result, path)
    assert path.stat().st_size > 0


@pytest.mark.parametrize("temp_c", [5.0, 7.0, 25.0])
def test_motor_specific_speed_cap_protects_higher_kt_or_lower_r_motor(
    temp_c: float,
) -> None:
    # Audit F100. Include a 10% speed overshoot at each temperature.
    # Audit F55 (decision 3.11 Option 1): conservative R-only shorted
    # current bound sqrt(3) * I_cont * R / ke_ll protects non-BotWheel
    # motors while the motor drive stays off.
    motor = replace(
        BOTWHEEL_MOTOR.values,
        ke_v_s_rad=1.732,
        phase_resistance_ohm=0.15,
        continuous_current_a=5.0,
        peak_current_a=15.0,
    )
    cap_rad_s = (
        math.sqrt(3.0)
        * motor.continuous_current_a
        * motor.phase_resistance_ohm
        / motor.ke_v_s_rad
    )
    scaled = ShortedDragTest.for_motor(motor)
    cold_factor = 1 + 0.0039 * (temp_c - 25)
    assert 1.1 * max(scaled.speeds_rad_s()) <= cap_rad_s * cold_factor
    ShortedDragTest(scaled).check_limits(BOTWHEEL_LIMITS, motor)

    # BotWheel's 50 rpm default would exceed 8x continuous current here.
    with pytest.raises(ValueError, match="shorted"):
        ShortedDragTest().check_limits(BOTWHEEL_LIMITS, motor)

    absorber = ShortedDragTest(scaled).absorber_safety_limits(
        ABSORBER_LIMITS, motor
    )
    assert absorber.max_speed_rad_s < SPEED_CAP_RAD_S
    # The absorber trips at or below the cold winding current bound.
    botwheel_absorber = ShortedDragTest().absorber_safety_limits(
        ABSORBER_LIMITS, BOTWHEEL_MOTOR.values
    )
    bot = BOTWHEEL_MOTOR.values
    bound = math.sqrt(3) * bot.continuous_current_a * bot.phase_resistance_ohm
    assert (
        botwheel_absorber.max_speed_rad_s
        <= bound * cold_factor / bot.ke_v_s_rad
    )
    assert 1.1 * max(ShortedDragSettings().speeds_rad_s()) <= (
        bound * cold_factor / bot.ke_v_s_rad
    )
    # A slower absorber's own speed limit is never raised.
    slow_absorber = replace(ABSORBER_LIMITS, max_speed_rad_s=4.0)
    capped_slow = ShortedDragTest().absorber_safety_limits(slow_absorber)
    assert capped_slow.max_speed_rad_s == 4.0


def test_the_intervals_are_students_t_on_the_fits_covariance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Audit F89 (M05): each half-width is Student's t for the speeds
    # less the two parameters, times the square root of the
    # covariance's diagonal. The fit's covariance is replaced by a
    # known one.
    real = optimize.curve_fit
    known = np.diag([4e-6, 9e-10])

    def with_known_covariance(*args: Any, **kwargs: Any) -> Any:
        params, _ = real(*args, **kwargs)
        return params, known

    monkeypatch.setattr(optimize, "curve_fit", with_known_covariance)
    result = analyze_drag(
        ShortedDragRun(points_of([5, 10, 20, 40, 60]), POLES)
    )
    assert result.damping_ci95_nm_s_rad == pytest.approx(t95(3) * 2e-3)
    assert result.time_constant_ci95_s == pytest.approx(t95(3) * 3e-5)


def test_faster_motor_has_its_own_sweep_and_trip(tmp_path: Path) -> None:
    # Audit F112. Double R doubles the cold current bound.
    from motorbench.controller import RunController
    from motorbench.shorted_drag import shorted_drag_speed_cap

    motor = replace(BOTWHEEL_MOTOR.values, phase_resistance_ohm=1.6)
    cap = shorted_drag_speed_cap(motor)
    assert cap > rpm(60)
    sweep = ShortedDragTest(ShortedDragSettings(high_speed_rpm=60))
    sweep.check_limits(BOTWHEEL_LIMITS, motor)
    trip = sweep.absorber_safety_limits(ABSORBER_LIMITS, motor)
    assert trip.max_speed_rad_s == pytest.approx(1.1 * cap)
    controller = RunController(tmp_path, BOTWHEEL_LIMITS)
    row = next(r for r in sweep.params(motor) if r.name == "high_speed_rpm")
    assert (
        controller.effective_range(ShortedDragTest, row, motor)[0].param.high
        == 60
    )
    with pytest.raises(ValueError, match="shorted"):
        sweep.check_limits(BOTWHEEL_LIMITS)
    assert SPEED_CAP_RAD_S == pytest.approx(rpm(55))


def test_no_file_uses_the_stricter_current_for_both_caps(
    tmp_path: Path,
) -> None:
    # Decision 021, F113. The fallback winding still has a rating.
    from motorbench.run_folder import Run

    bench = SimBench(configuration=Configuration.DRIVEN)
    tight = replace(BOTWHEEL_LIMITS, continuous_current_a=2.5)
    run = Run(
        ShortedDragTest(ShortedDragSettings(high_speed_rpm=25)),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=tight,
        absorber_limits=ABSORBER_LIMITS,
    )
    assert run.absorber_limits is not None
    assert run.absorber_limits.max_speed_rad_s == pytest.approx(
        rpm(27.7869), rel=1e-5
    )
    loose = replace(BOTWHEEL_LIMITS, continuous_current_a=10)
    sweep = ShortedDragTest(ShortedDragSettings(high_speed_rpm=60))
    with pytest.raises(ValueError, match="5 A continuous"):
        sweep.check_limits(loose)
