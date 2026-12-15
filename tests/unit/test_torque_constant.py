"""Unit tests for the torque-constant test's settings, plan and fit.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import warnings
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy.stats import t

from motorbench.events import NULL_SINK, DriveStates, ListSink
from motorbench.interfaces import (
    Clock,
    MotorDrive,
    Operator,
    OperatorStep,
    RelockRotor,
    TorqueSensor,
)
from motorbench.motors import BOTWHEEL as BOTWHEEL_MOTOR
from motorbench.params import ParamField
from motorbench.procedure import Rig
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench
from motorbench.torque_constant import (
    DEFAULT_SETTINGS,
    AngleFit,
    TorqueConstantSettings,
    TorqueConstantTest,
    Trial,
    fit_torque_constant,
    in_window,
    plot_angles,
    plot_torque_constant,
    without_ripple,
)


def line_trials(
    kt_nm_a: float, offset_nm: float, angle: int = 1, electrical_deg: float = 0
) -> list[Trial]:
    """Two trials per current, scattered evenly about a known line."""
    trials = []
    for level_a in (-2.0, -1.0, 0.0, 1.0, 2.0):
        for scatter_nm in (-0.01, 0.01):
            torque_nm = kt_nm_a * level_a + offset_nm + scatter_nm
            trials.append(
                Trial(level_a, level_a, torque_nm, angle, electrical_deg)
            )
    return trials


def rippled_trials(angles_deg: list[float]) -> list[Trial]:
    """Lines at angles where Kt = 0.9 (1 + 3% cos 6e + 4% sin 6e)."""
    trials = []
    for n, e_deg in enumerate(angles_deg, start=1):
        six_e = math.radians(6.0 * e_deg)
        kt = 0.9 * (1.0 + 0.03 * math.cos(six_e) + 0.04 * math.sin(six_e))
        trials += line_trials(kt, 0.01 * n, n, e_deg)
    return trials


def fit(angle: int, electrical_deg: float, kt: float, ci: float) -> AngleFit:
    """One angle's line through 11 currents, with what the fit reads."""
    return AngleFit(angle, electrical_deg, kt, ci, 0.0, 1.0, 9)


def test_settings_reject_currents_over_the_limit() -> None:
    with pytest.raises(ValueError, match="at or below the current limit, 5 A"):
        TorqueConstantSettings(levels_a=(-6.0, 0.0, 6.0))


def test_settings_need_three_currents() -> None:
    with pytest.raises(ValueError, match="three"):
        TorqueConstantSettings(levels_a=(-1.0, 1.0, 1.0))


def test_window_starts_from_lee_et_al_protocol() -> None:
    # Lee et al. (2019), Sec. II-B-1: five 9 s trials at each current,
    # averaging the middle 7 s; at three lock angles (decision 027).
    values = {row.name: row.value for row in TorqueConstantTest.params()}
    assert values == {
        "trials": 5,
        "settle_s": 1.0,
        "record_s": 7.0,
        "drop_s": 1.0,
        "seed": 0,
        "lock_angles": 3,
        "pole_pairs": 15,
        "angle_resolution_deg": 0.1125,
    }
    assert TorqueConstantTest.from_params(values).settings == DEFAULT_SETTINGS


@pytest.mark.parametrize(
    "row", TorqueConstantTest.params(), ids=lambda row: row.name
)
def test_form_limits_are_exactly_what_the_settings_accept(
    row: ParamField,
) -> None:
    # Lecture 19, slide 20: limits are defined once, in the model.
    p = row.param
    for value in (p.low, p.high):
        TorqueConstantTest.from_params({row.name: value})
    step = 1 if row.whole else 1e-9
    for value in (p.low - step, p.high + step):
        with pytest.raises(ValueError, match=p.label):
            TorqueConstantTest.from_params({row.name: value})


def test_plan_runs_every_current_five_times_in_a_seeded_order() -> None:
    plan = TorqueConstantTest().plan()
    levels = [float(i) for i in range(-5, 6)]
    assert sorted(plan) == sorted(levels * 5)
    assert plan != sorted(plan)  # shuffled
    assert plan == TorqueConstantTest().plan()  # same seed, same order


def test_locked_rotor_tightens_only_the_speed_limit() -> None:
    # Decision 006: a locked rotor shouldn't move, so speed means the
    # lock is slipping.
    limits = TorqueConstantTest().safety_limits(BOTWHEEL_LIMITS)
    assert limits == replace(BOTWHEEL_LIMITS, max_speed_rad_s=2.0)


def test_headline_gives_kt_with_its_interval() -> None:
    result = fit_torque_constant(line_trials(0.9, 0.02))
    headline = TorqueConstantTest().headline(result)
    assert headline == (
        "Kt = 0.900000 ± < 0.0000005 N·m/A (95%), R² = 1.00000"
    )


def test_fit_recovers_a_known_line() -> None:
    result = fit_torque_constant(line_trials(0.9, 0.02))
    assert result.kt_nm_a == pytest.approx(0.9)
    assert result.intercept_nm == pytest.approx(0.02)
    # Exactly zero in theory; scipy computes it via sqrt(1 - R^2), which
    # turns ~1e-16 of rounding into ~1e-8, so allow a little.
    assert result.kt_ci95_nm_a == pytest.approx(0.0, abs=1e-6)
    assert result.r_squared == pytest.approx(1.0)
    assert result.current_a.tolist() == [-2.0, -1.0, 0.0, 1.0, 2.0]


@pytest.mark.parametrize("angles_deg", [[0.0], [0.0, 30.0]])
def test_plot_saves_a_file(tmp_path: Path, angles_deg: list[float]) -> None:
    # One angle, as Lee et al.; two add a panel of each angle's Kt, with
    # no ripple to name.
    path = tmp_path / "kt.png"
    plot_torque_constant(fit_torque_constant(rippled_trials(angles_deg)), path)
    assert path.stat().st_size > 0


def test_the_angle_panel_draws_only_the_measurements() -> None:
    # Three terms pass through any three slopes, so a curve through them
    # would show the model, not a test of it (decision 027, 2026-12-10).
    result = fit_torque_constant(rippled_trials([0.0, 20.0, 40.0]))
    ax = Figure().subplots()
    plot_angles(result, ax)
    assert max(np.size(line.get_xdata()) for line in ax.get_lines()) <= 3


@pytest.mark.parametrize("angles_deg", [[0.0, 20.0, 40.0], [3.0, 21.0, 44.0]])
def test_three_angles_take_out_the_ripple(angles_deg: list[float]) -> None:
    # Decision 027: Kt(e) = Kt + a cos 6e + b sin 6e through three
    # angles, which needn't be exactly 20° apart, gives Kt and the
    # ripple sqrt(a² + b²) / Kt = 5%.
    result = fit_torque_constant(rippled_trials(angles_deg))
    assert result.kt_nm_a == pytest.approx(0.9)
    assert result.ripple_pct == pytest.approx(5.0)
    assert [f.electrical_deg for f in result.angles] == angles_deg
    assert result.intercept_nm == pytest.approx(0.02)  # the angles' mean
    assert result.current_a.tolist() == [-2.0, -1.0, 0.0, 1.0, 2.0]


def test_the_ripples_interval_carries_each_angles() -> None:
    # Audit F101. Differentiate the ratio independently at three angles.
    slopes = np.array([1.15, 0.81, 0.83])
    widths = np.array([0.006, 0.003, 0.002])
    fits = [fit(i + 1, 20.0 * i, slopes[i], widths[i]) for i in range(3)]
    kt, kt_ci, ripple, ripple_ci = without_ripple(fits)

    def quantities(values: NDArray[np.float64]) -> NDArray[np.float64]:
        mean = values.mean()
        amplitude = math.sqrt(2 * float(np.mean((values - mean) ** 2)))
        return np.array([mean, 100 * amplitude / mean])

    h = 1e-6
    gradients = np.array(
        [
            (quantities(slopes + h * d) - quantities(slopes - h * d)) / (2 * h)
            for d in np.eye(3)
        ]
    )
    terms = gradients * widths[:, None] / t.ppf(0.975, 9)
    variance = (terms**2).sum(axis=0)
    dof = 9 * variance**2 / (terms**4).sum(axis=0)
    assert [kt, ripple] == pytest.approx(quantities(slopes))
    assert [kt_ci, ripple_ci] == pytest.approx(
        np.sqrt(variance) * t.ppf(0.975, np.floor(dof))
    )


@pytest.mark.parametrize("record_s", [57.9, 58.0, 58.1])
def test_trial_fits_cradle_history_before_enable(record_s: float) -> None:
    # Audit F104. Settling and discarded time each occupy one second.
    bench = SimBench()
    test = TorqueConstantTest(replace(DEFAULT_SETTINGS, record_s=record_s))
    if record_s > 58.0:
        with pytest.raises(ValueError, match=r"Shorten.*recording"):
            test.check_rig(bench.rig())
    else:
        test.check_rig(bench.rig())
    assert not bench.drive.enabled
    assert bench.clock.now_s() == 0.0


def test_the_angles_resolution_widens_kts_interval() -> None:
    # Kt(e) = 0.9 + 0.045 cos 6e, read exactly: only the angles are
    # uncertain. Their errors act through the gradient, -6 x 0.045 sin
    # 6e per radian: 0 at the first angle, -/+0.2338 at the others.
    fits = [
        fit(n, e, 0.9 + 0.045 * math.cos(math.radians(6 * e)), 0.0)
        for n, e in ((1, 0.0), (2, 20.0), (3, 40.0))
    ]
    u_deg = 0.5
    kt, kt_ci, _, _ = without_ripple(fits, u_deg)
    gradient = 6 * 0.045 * math.sin(math.radians(120))
    u_kt = math.sqrt(2) / 3 * gradient * math.radians(u_deg)
    assert kt == pytest.approx(0.9)
    assert kt_ci == pytest.approx(1.95996 * u_kt, rel=1e-5)  # Type B only


def test_each_angles_term_is_how_far_its_error_moves_kt() -> None:
    # A ripple with both a cosine and a sine part, at uneven angles, so
    # each angle's weight and gradient differ. Each angle's term must be
    # how far an error in that angle moves Kt, found here by moving the
    # angle the slope was read at (audit TST-3: a sign flipped in the
    # gradient changed the interval and no test failed).
    def kt_at(e_deg: float) -> float:
        six_e = math.radians(6 * e_deg)
        return 0.9 + 0.03 * math.cos(six_e) + 0.04 * math.sin(six_e)

    angles = (0.0, 15.0, 40.0)
    u_deg, h_deg = 0.5, 1e-3

    def kt_read(moved: int, by_deg: float) -> float:
        fits = [
            fit(n, e, kt_at(e + (by_deg if n == moved else 0.0)), 0.0)
            for n, e in enumerate(angles, start=1)
        ]
        return without_ripple(fits)[0]

    sensitivities = [
        (kt_read(n, h_deg) - kt_read(n, -h_deg)) / (2 * h_deg)
        for n in range(1, len(angles) + 1)
    ]
    exact = [fit(n, e, kt_at(e), 0.0) for n, e in enumerate(angles, start=1)]
    kt, kt_ci, _, _ = without_ripple(exact, u_deg)
    u_kt = math.hypot(*(s * u_deg for s in sensitivities))
    assert kt == pytest.approx(0.9)
    assert kt_ci == pytest.approx(1.95996 * u_kt, rel=1e-5)  # Type B only


def test_the_angles_uncertainty_is_half_a_count_either_way() -> None:
    # 15 pole pairs x 0.1125° = 1.6875° electrical a count, so the true
    # angle is within 0.84375° of the reading: u = 0.84375 / sqrt(3).
    assert DEFAULT_SETTINGS.angle_u_deg == pytest.approx(0.487139, rel=1e-5)


@pytest.mark.parametrize("count", [1, 2])
def test_fewer_than_three_angles_give_their_mean(count: int) -> None:
    fits = [fit(1, 0.0, 0.95, 0.004), fit(2, 30.0, 0.91, 0.004)][:count]
    kt, kt_ci, ripple, ripple_ci = without_ripple(fits, 0.5)
    assert kt == pytest.approx(np.mean([f.kt_nm_a for f in fits]))
    # one angle keeps its own interval; two have 18 degrees of freedom
    factor = {1: 1.0, 2: 2.1009 / 2.2622 / math.sqrt(2)}[count]
    assert kt_ci == pytest.approx(0.004 * factor, rel=1e-4)
    assert math.isnan(ripple)
    assert math.isnan(ripple_ci)


def test_the_angles_spread_over_a_ripple_period() -> None:
    # 60° electrical, the ripple's period, shared between the angles
    assert DEFAULT_SETTINGS.spacing_deg == pytest.approx(20.0 / 15.0)
    six = replace(DEFAULT_SETTINGS, lock_angles=6, pole_pairs=7)
    assert six.spacing_deg == pytest.approx(10.0 / 7.0)


def test_several_angles_add_the_ripple_to_the_results(tmp_path: Path) -> None:
    test = TorqueConstantTest()
    result = fit_torque_constant(rippled_trials([0.0, 20.0, 40.0]))
    summary = test.summary(result)
    assert summary["lock_angles"] == 3
    assert summary["kt_angle_2_nm_a"] == result.angles[1].kt_nm_a
    assert summary["electrical_angle_3_deg"] == 40.0
    rows = test.datasheet_rows(summary)
    assert [row.label for row in rows] == [
        "Torque constant, Kt, mean over 3 rotor angles",
        "Torque ripple of Kt, 6th harmonic, peak",
    ]
    assert rows[1].value == summary["kt_ripple_pct"]
    assert not rows[1].from_cradle  # a ratio: the cradle's scale cancels
    assert test.headline(result).endswith(
        "; over 3 rotor angles, ripple 5.00000 ± < 0.000005% of Kt"
    )
    path = tmp_path / "kt.png"
    plot_torque_constant(result, path)
    assert path.stat().st_size > 0


def test_a_run_from_before_the_angles_keeps_its_row() -> None:
    # Summaries saved before decision 027 have no lock angles.
    summary = {"kt_nm_a": 0.95, "kt_ci95_nm_a": 0.001}
    (row,) = TorqueConstantTest.datasheet_rows(summary)
    assert row.label == "Torque constant, Kt"


def test_the_relock_step_says_how_far_and_to_where() -> None:
    assert RelockRotor(1.333, 2.667).instruction == (
        "Unlock the rotor, turn it +1.33° to 2.67° on the Angle reading,"
        " lock it again, then press Continue."
    )


QUICK = TorqueConstantSettings(
    levels_a=(-1.0, 0.0, 1.0), trials=1, settle_s=0.1, record_s=0.2, drop_s=0.1
)
"""Three short trials at each of three angles."""


class MissesOnce(Operator):
    """Presses Continue the first time without turning the rotor."""

    def __init__(self, bench: SimBench) -> None:
        self.asked: list[RelockRotor] = []
        self._operator = bench.rig().operator

    def carry_out(self, step: OperatorStep) -> None:
        assert isinstance(step, RelockRotor)
        self.asked.append(step)
        if len(self.asked) > 1:
            assert self._operator is not None
            self._operator.carry_out(step)


def test_a_rotor_left_where_it_was_is_asked_for_again() -> None:
    bench = SimBench(seed=1)
    operator = MissesOnce(bench)
    rig = replace(bench.rig(), operator=operator)
    events = ListSink()
    result = TorqueConstantTest(QUICK).run(rig, events)
    first, again, third = operator.asked
    assert again == first  # the same turn to the same angle
    assert third.angle_deg == pytest.approx(2 * DEFAULT_SETTINGS.spacing_deg)
    assert [round(f.electrical_deg, 2) for f in result.angles] == [
        0.0,
        20.25,  # whole counts of 0.1125°, times 15
        40.5,
    ]
    # each relock is read once, and the reading kept (decision 005)
    readings = [e for e in events.events if isinstance(e, DriveStates)]
    assert sum(len(e.states) == 1 for e in readings) == 3


def test_moving_the_lock_needs_an_operator() -> None:
    rig = Rig(
        drive=Mock(spec=MotorDrive),
        torque=Mock(spec=TorqueSensor),
        clock=Mock(spec=Clock),
    )
    with pytest.raises(ValueError, match="operator"):
        TorqueConstantTest().execute(rig, NULL_SINK)


def test_interval_matches_a_hand_calculation() -> None:
    # Points (-1, -1), (0, 0.1), (1, 1): slope 1, residuals -1/30, 2/30,
    # -1/30, so stderr = sqrt((6/900) / 1 / 2) = 0.05774 and
    # t(0.975, 1 dof) = 12.706, giving 0.7336.
    result = fit_torque_constant(
        [Trial(-1.0, -1.0, -1.0), Trial(0.0, 0.0, 0.1), Trial(1.0, 1.0, 1.0)]
    )
    assert result.kt_nm_a == pytest.approx(1.0)
    assert result.kt_ci95_nm_a == pytest.approx(0.7336, abs=1e-4)


def test_window_keeps_the_middle_7_s_of_a_trial() -> None:
    # 9 s of sample times at 1 kHz, measured from the trial's start
    rel_s = np.arange(1, 9001, dtype=np.float64) * 0.001
    kept_s = rel_s[in_window(rel_s, DEFAULT_SETTINGS)]
    assert kept_s.size == 7000
    assert kept_s[0] == pytest.approx(1.001)
    assert kept_s[-1] == pytest.approx(8.0)
    # Rounding can nudge the edge samples; they still land correctly.
    edges_s = np.array([1.0 + 1e-15, 8.0 + 1e-15])
    assert in_window(edges_s, DEFAULT_SETTINGS).tolist() == [False, True]


def test_shortest_allowed_window_still_holds_a_drive_reading() -> None:
    # With none, the trial's current would be the mean of nothing.
    [record] = [r for r in TorqueConstantTest.params() if r.name == "record_s"]
    settings = replace(DEFAULT_SETTINGS, record_s=record.param.low)
    period_s = settings.state_period_s
    trial_s = settings.settle_s + settings.record_s + settings.drop_s
    count = round(trial_s / period_s)
    reading_s = np.arange(1, count + 1, dtype=np.float64) * period_s
    assert in_window(reading_s, settings).sum() >= 1


def test_another_motors_currents_span_its_continuous_current() -> None:
    # Decision 030: 11 currents from minus to plus the continuous
    # current, as Lee et al.'s 1 A steps span the BotWheel's 5 A.
    motor = replace(
        BOTWHEEL_MOTOR.values,
        continuous_current_a=8.0,
        pole_pairs=7,
        angle_resolution_deg=360.0 / 16384,
    )
    settings = TorqueConstantTest.for_motor(motor)
    assert settings.levels_a == pytest.approx(
        [-8.0, -6.4, -4.8, -3.2, -1.6, 0.0, 1.6, 3.2, 4.8, 6.4, 8.0]
    )
    assert settings.current_limit_a == 8.0
    assert settings.pole_pairs == 7
    assert settings.angle_resolution_deg == 0.022  # the box's 4 decimals


class ForgetsLockPinOnce(Operator):
    """Moves the rotor to the target angle without locking once."""

    def __init__(self, bench: SimBench) -> None:
        self.asked: list[RelockRotor] = []
        self.enabled_while_unlocked = False
        self._bench = bench
        self._operator = bench.rig().operator

    def carry_out(self, step: OperatorStep) -> None:
        assert isinstance(step, RelockRotor)
        self.asked.append(step)
        assert self._operator is not None
        if len(self.asked) == 1:
            self._operator.carry_out(step)
            self._bench.shaft.held = False
            self._bench.interlocks.state = replace(
                self._bench.interlocks.state, shaft_locked=False
            )
            return
        self._bench.shaft.held = True
        self._bench.interlocks.state = replace(
            self._bench.interlocks.state, shaft_locked=True
        )
        self._operator.carry_out(step)


def test_relock_reasks_until_the_shaft_lock_is_in() -> None:
    # Audit F81, decisions 027 and 032 (notes of 2026-12-12): forgetting
    # the lock pin during RelockRotor re-prompts instead of enabling the
    # drive on an unlocked rotor.
    bench = SimBench(seed=1)
    operator = ForgetsLockPinOnce(bench)
    original_enable = bench.drive.enable

    def guarded_enable() -> None:
        if not bench.interlocks.read().shaft_locked:
            operator.enabled_while_unlocked = True
        original_enable()

    bench.drive.enable = guarded_enable  # type: ignore[method-assign]
    rig = replace(bench.rig(), operator=operator)
    result = TorqueConstantTest(QUICK).run(rig, NULL_SINK)
    assert not operator.enabled_while_unlocked
    assert len(operator.asked) == 3  # angle 2 asked twice, angle 3 once
    assert len(result.angles) == 3


class OvershootsRelockOnce(Operator):
    """Overshoots angle 2 by 0.45 spacings once, then locks cleanly."""

    def __init__(self, bench: SimBench, spacing_deg: float) -> None:
        self.asked: list[RelockRotor] = []
        self._bench = bench
        self._spacing_deg = spacing_deg
        self._operator = bench.rig().operator

    def carry_out(self, step: OperatorStep) -> None:
        assert isinstance(step, RelockRotor)
        self.asked.append(step)
        assert self._operator is not None
        if len(self.asked) == 1:
            # 0.45 spacings past target: inside the old 0.5 limit,
            # outside the tightened 1/3 limit (audit F52).
            bad = RelockRotor(
                step.turn_deg + 0.45 * self._spacing_deg,
                step.angle_deg + 0.45 * self._spacing_deg,
            )
            self._operator.carry_out(bad)
            return
        self._operator.carry_out(step)


def test_relock_reasks_when_rotor_is_past_a_third_of_the_spacing() -> None:
    # Audit F52: tightening the relock window from spacing/2 to
    # spacing/3 keeps adjacent lock angles at least spacing/3 apart.
    bench = SimBench(seed=1)
    operator = OvershootsRelockOnce(bench, QUICK.spacing_deg)
    rig = replace(bench.rig(), operator=operator)
    result = TorqueConstantTest(QUICK).run(rig, NULL_SINK)
    assert len(operator.asked) == 3  # angle 2 asked twice, angle 3 once
    assert len(result.angles) == 3


@pytest.mark.parametrize(
    "angles_deg",
    [(0.0, 30.0, 30.0), (0.0, 20.0, 20.0), (0.0, 20.0, 20.001)],
)
def test_without_ripple_rejects_duplicate_or_collinear_lock_angles(
    angles_deg: tuple[float, float, float],
) -> None:
    # Audit F52: collinear or near-duplicate lock angles make the 6th
    # harmonic design matrix singular or ill-conditioned.
    fits = [
        fit(n, angle, 0.95, 0.001)
        for n, angle in enumerate(angles_deg, start=1)
    ]
    with pytest.raises(ValueError, match="lock angles"):
        without_ripple(fits, angle_u_deg=0.4871)


@pytest.mark.parametrize("angles_deg", [(0.0, 15.0, 30.0), (0.0, 20.0, 40.0)])
def test_without_ripple_guards_zero_ripple_without_runtime_warning(
    angles_deg: tuple[float, float, float],
) -> None:
    # Audit F52: equal slopes yield zero (or ~1e-16 residual) ripple
    # amplitude; return 0.0% with NaN CI95 and no RuntimeWarning.
    fits = [
        fit(n, angle, 0.95, 0.001)
        for n, angle in enumerate(angles_deg, start=1)
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        kt, kt_ci, ripple_pct, ripple_ci95_pct = without_ripple(fits, 0.4871)
    assert kt == pytest.approx(0.95)
    assert math.isfinite(kt_ci)
    assert kt_ci > 0.0
    assert ripple_pct == 0.0
    assert math.isnan(ripple_ci95_pct)


def test_the_shortest_recording_keeps_a_reading_despite_jitter() -> None:
    # Audit F57: 0.1 s held only the reading at its very end, and 5 us
    # of lateness left the window empty; the shortest is now 0.2 s.
    with pytest.raises(ValueError, match="Recording time"):
        TorqueConstantSettings(settle_s=0.0, record_s=0.1)
    settings = TorqueConstantSettings(settle_s=0.0, record_s=0.2)
    late = np.array([0.1, 0.2]) + 5e-6
    assert in_window(late, settings).any()
