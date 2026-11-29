"""Unit tests for the torque-constant test's settings, plan and fit.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.torque_constant import (
    DEFAULT_SETTINGS,
    TorqueConstantSettings,
    TorqueConstantTest,
    Trial,
    fit_torque_constant,
    in_window,
    plot_torque_constant,
)


def line_trials(kt_nm_a: float, offset_nm: float) -> list[Trial]:
    """Two trials per current, scattered evenly about a known line."""
    trials = []
    for level_a in (-2.0, -1.0, 0.0, 1.0, 2.0):
        for scatter_nm in (-0.01, 0.01):
            torque_nm = kt_nm_a * level_a + offset_nm + scatter_nm
            trials.append(Trial(level_a, level_a, torque_nm))
    return trials


def test_settings_reject_currents_over_the_limit() -> None:
    with pytest.raises(ValueError, match="over current_limit_a"):
        TorqueConstantSettings(levels_a=(-6.0, 0.0, 6.0))


def test_settings_need_three_currents() -> None:
    with pytest.raises(ValueError, match="three"):
        TorqueConstantSettings(levels_a=(-1.0, 1.0, 1.0))


def test_settings_need_a_trial() -> None:
    with pytest.raises(ValueError, match="trials"):
        TorqueConstantSettings(trials=0)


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
    assert headline == "Kt = 0.9000 ± 0.0000 N·m/A (95%), R² = 1.00000"


def test_fit_recovers_a_known_line() -> None:
    result = fit_torque_constant(line_trials(0.9, 0.02))
    assert result.kt_nm_a == pytest.approx(0.9)
    assert result.intercept_nm == pytest.approx(0.02)
    # Exactly zero in theory; scipy computes it via sqrt(1 - R^2), which
    # turns ~1e-16 of rounding into ~1e-8, so allow a little.
    assert result.kt_ci95_nm_a == pytest.approx(0.0, abs=1e-6)
    assert result.r_squared == pytest.approx(1.0)
    assert result.current_a.tolist() == [-2.0, -1.0, 0.0, 1.0, 2.0]


def test_plot_saves_a_file(tmp_path: Path) -> None:
    path = tmp_path / "kt.png"
    plot_torque_constant(fit_torque_constant(line_trials(0.9, 0.0)), path)
    assert path.stat().st_size > 0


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
