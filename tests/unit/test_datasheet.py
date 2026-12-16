"""Unit tests for the datasheet: which runs, which rows, what it says.

The run folders are written by hand, with made-up summaries, so each
check knows the answer.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity,
GPT-6.3 Astra and GPT-6 in Codex; reviewed and edited by me.
"""

import json
import math
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from motorbench.back_emf import BackEmfTest
from motorbench.cogging import CoggingTest
from motorbench.datasheet import (
    BOTWHEEL_PUBLISHED,
    DATASHEET_NAME,
    build_datasheet,
    en_number,
    latest_runs,
    main,
    with_cradle,
    write_datasheet,
)
from motorbench.rounding import with_interval
from motorbench.run_folder import latest_run, saved_runs
from motorbench.torque_constant import TorqueConstantTest

MADE = datetime(2026, 12, 1, 15, 30)
BOTWHEEL = {"kt_nm_a": 0.951, "pole_pairs": 15}
"""How the simulator describes the motor, shortened."""

KT = {
    "kt_nm_a": 0.9509,
    "kt_ci95_nm_a": 0.0027,
    "intercept_nm": 0.0,
    "r_squared": 0.99999,
}
BACK_EMF = {
    "ke_ll_v_s_rad": 1.098,
    "ke_ci95_v_s_rad": 0.0011,
    "intercept_v": 0.0,
    "r_squared": 0.99999,
    "ke_forward_v_s_rad": 1.098,
    "ke_reverse_v_s_rad": 1.098,
    "kv_rpm_v": 8.697,
    "ke_vrms_krpm": 81.30,
    "kt_nm_a": 0.9509,
    "kt_ci95_nm_a": 0.00095,
    "thd": 0.0448,
}
COGGING = {
    "peak_to_peak_nm": 0.05126,
    "dominant_order": 270.0,
    "dominant_amplitude_nm": 0.02478,
    "dominant_ci95_nm": 0.00004,
    "drag_nm": 0.06039,
    "offset_nm": 0.05,
    "max_order": 600.0,
    "above_band_order": 1760.0,
    "above_band_nm": 0.00005,
    "speed_rpm": 1.00002,
}


def save_run(
    root: Path,
    test: str,
    summary: dict[str, float] | None,
    *,
    minute: int,
    outcome: str = "completed",
    motor: object = BOTWHEEL,
    bench: str = "simulator",
    cradle: dict[str, object] | None = None,
    settings: dict[str, object] | None = None,
    positive: str | None = None,
) -> Path:
    """Write a run folder as ``record_run()`` would, minus the data."""
    started = datetime(2026, 12, 1, 14, minute).astimezone()
    folder = root / f"{started:%Y-%m-%d_%H%M%S}_{test}"
    folder.mkdir(parents=True)
    info = {
        "test": test,
        "rig": {"type": bench, "motor": motor},
        "current_convention": "ODrive: q-axis current equals the peak"
        " phase current",
        "motorbench_version": "0.2.0",
        "git_commit": "347e99f0123456789",
        "started": started.isoformat(timespec="seconds"),
        "outcome": outcome,
    }
    if cradle is not None:
        info["cradle_calibration"] = cradle
    if settings is not None:
        info["settings"] = settings
    if positive is not None:
        info["rig_file"] = {"name": "Rig", "positive": positive}
    (folder / "run.json").write_text(json.dumps(info), encoding="utf-8")
    if summary is not None:
        (folder / "summary.json").write_text(
            json.dumps(summary), encoding="utf-8"
        )
    return folder


def all_three(root: Path) -> list[Path]:
    return [
        save_run(root, "torque_constant", KT, minute=1),
        save_run(root, "back_emf", BACK_EMF, minute=2),
        save_run(root, "cogging", COGGING, minute=3),
    ]


def made_from(root: Path) -> str:
    return build_datasheet(latest_runs(root), BOTWHEEL_PUBLISHED, MADE)


# Which runs


def test_the_latest_completed_run_of_each_test_is_used(tmp_path: Path) -> None:
    save_run(tmp_path, "torque_constant", KT, minute=1)
    newer_kt = save_run(tmp_path, "torque_constant", KT, minute=4)
    emf = save_run(tmp_path, "back_emf", BACK_EMF, minute=2)
    stopped = "stopped: STOP pressed"
    save_run(tmp_path, "back_emf", BACK_EMF, minute=5, outcome=stopped)
    save_run(tmp_path, "cogging", None, minute=6)  # crashed before summary
    assert [run.folder for run in latest_runs(tmp_path)] == [newer_kt, emf]


def test_runs_on_another_motor_are_left_out(tmp_path: Path) -> None:
    # The datasheet follows the motor tested last.
    save_run(tmp_path, "torque_constant", KT, minute=1)
    other = save_run(tmp_path, "back_emf", BACK_EMF, minute=2, motor="U5")
    assert [run.folder for run in latest_runs(tmp_path)] == [other]


def test_runs_come_in_the_windows_order(tmp_path: Path) -> None:
    folders = all_three(tmp_path)
    save_run(tmp_path, "frequency_response", {"bandwidth_hz": 9.0}, minute=0)
    assert [run.folder for run in latest_runs(tmp_path)] == folders


def test_no_completed_run_is_explained(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no completed runs"):
        build_datasheet([], None, MADE)
    with pytest.raises(ValueError, match="no completed runs"):
        latest_runs(tmp_path)
    with pytest.raises(ValueError, match="no runs folder"):
        latest_runs(tmp_path / "missing")


# Numbers


@pytest.mark.parametrize(
    ("value", "u95", "text"),
    [
        (0.950903, 0.00027, "0.95090 ± 0.00027"),
        (8.696192, 0.000951, "8.69619 ± 0.00095"),
        (1.2345, 0.0996, "1.23 ± 0.10"),  # rounds up a decade
        (1234.5, 123.0, "1230 ± 120"),
        (0.0512574, None, "0.05126"),
        (12.67378, 0.00016, "12.6738 ± 0.0002"),  # six digits at most
        # Narrower than the last digit, as between noiseless trials
        (4.013459392221, 2.3e-13, "4.01346 ± < 0.000005"),
        (2.0, 0.0, "2.00000 ± < 0.000005"),
        (1234567.0, 0.0, "1234570 ± < 5"),
        (0.0, 0.0, "0"),
        (0.0, 0.0123, "0.000 ± 0.012"),
        (1.5, math.inf, "1.5 ± inf"),
        (math.nan, 0.1, "nan"),
    ],
)
def test_intervals_keep_two_significant_digits(
    value: float, u95: float | None, text: str
) -> None:
    # NIST GLP 9: two significant digits in the uncertainty, and the
    # value rounded to the same decimal place.
    assert with_interval(value, u95) == text


@pytest.mark.parametrize(
    ("value", "u95", "text"),
    [
        (123456.0, 0.5, "123456 ± 1"),  # exactly half is not less
        (-0.0001, 0.01, "0.000 ± 0.010"),  # zero has no sign
        (0.9999996, 1e-7, "1.00000 ± < 0.000005"),  # six digits after 1
    ],
)
def test_rounding_keeps_its_digits_and_sign_at_the_edges(
    value: float, u95: float, text: str
) -> None:
    # Audit F73: these wrote "± < 0.5", "-0.000" and seven digits.
    assert with_interval(value, u95) == text


def test_a_negative_interval_is_refused() -> None:
    # Audit F73: it was written as if it were narrower than a digit.
    with pytest.raises(ValueError, match="negative"):
        with_interval(1.0, -0.01)


def test_en_is_the_difference_over_the_combined_intervals() -> None:
    # ISO 13528: |E_n| <= 1 means agreement within the intervals.
    assert en_number(1.05, 0.03, 1.0, 0.04) == pytest.approx(1.0)
    assert en_number(1.0, 0.03, 1.0, 0.04) == 0.0
    # An input in both (here 0.02 of each) comes off the difference's
    # interval: sqrt(0.03² + 0.04² - 2 x 0.02 x 0.02) = 0.041.
    assert en_number(1.05, 0.03, 1.0, 0.04, shared=0.02 * 0.02) == (
        pytest.approx(0.05 / math.sqrt(0.0017))
    )
    assert en_number(1.0, 0.02, 1.0, 0.02, shared=0.02 * 0.02) == 0.0
    assert en_number(1.1, 0.02, 1.0, 0.02, shared=0.02 * 0.02) == math.inf


def test_kv_and_ke_carry_ke_lls_relative_interval() -> None:
    rows = {row.key: row for row in BackEmfTest.datasheet_rows(BACK_EMF)}
    relative = 0.0011 / 1.098
    assert rows["kv_rpm_v"].u95 == pytest.approx(8.697 * relative)
    assert rows["ke_vrms_krpm"].u95 == pytest.approx(81.30 * relative)
    assert rows["back_emf_thd"].value == pytest.approx(4.48)
    assert rows["back_emf_thd"].u95 is None


def test_each_test_puts_its_own_results_on_the_datasheet() -> None:
    # Decision 009: a hook on each test, like its form (Lecture 18).
    kt = TorqueConstantTest.datasheet_rows(KT)
    assert [(r.key, r.value, r.u95) for r in kt] == [
        ("kt_nm_a", 0.9509, 0.0027)
    ]
    cogging = {r.key: r for r in CoggingTest.datasheet_rows(COGGING)}
    assert cogging["cogging_order"].value == 270
    assert cogging["drag_nm"].label == "Drag torque at 1 rpm"


# The datasheet


def test_measured_rows_sit_beside_the_published_values(
    tmp_path: Path,
) -> None:
    all_three(tmp_path)
    text = made_from(tmp_path)
    assert text.startswith("# Datasheet: ODrive BotWheel\n")
    assert (
        "| Torque constant, Kt | 0.9509 ± 0.0027 | N·m/A | 0.951 | -0.011%"
        " | Torque constant |"
    ) in text
    assert "| Speed constant, Kv | 8.6970 ± 0.0087 | rpm/V | 8.7 |" in text
    assert "| Main cogging order | 270 | per revolution |  |  |" in text


def test_two_measurements_of_kt_are_checked_against_each_other(
    tmp_path: Path,
) -> None:
    all_three(tmp_path / "agree")
    assert (
        "| Torque constant | Torque constant and Back-EMF constant | +0%"
        " | 0.00 | yes |"
    ) in made_from(tmp_path / "agree")
    save_run(tmp_path / "differ", "torque_constant", KT, minute=1)
    low_kt = {**BACK_EMF, "kt_nm_a": 0.9400}
    save_run(tmp_path / "differ", "back_emf", low_kt, minute=2)
    en = (0.9509 - 0.9400) / math.hypot(0.0027, 0.00095)
    assert f"| {en:.2f} | no: check both calibrations |" in made_from(
        tmp_path / "differ"
    )


CRADLE = {
    "run": "2026-12-01_140000_calibration",
    "sensitivity_pos": 1.0192,
    "sensitivity_neg": 1.019,
    "uncertainty_pct": 1.0,
    "low_nm": 1.4715,
    "high_nm": 7.3575,
}


def test_a_calibrated_cradle_widens_its_results_intervals(
    tmp_path: Path,
) -> None:
    # Kt's 0.0027 and 1% of 0.9509 add in quadrature to 0.0099.
    save_run(tmp_path, "torque_constant", KT, minute=1, cradle=CRADLE)
    save_run(tmp_path, "back_emf", BACK_EMF, minute=2)
    save_run(tmp_path, "cogging", COGGING, minute=3)
    sheet = made_from(tmp_path)
    assert "| Torque constant, Kt | 0.9509 ± 0.0099 | N·m/A |" in sheet
    # The back-EMF test's Kt doesn't come from the cradle.
    assert "back-EMF, (√3/2)·ke_ll | 0.95090 ± 0.00095 |" in sheet
    # The cogging run has no calibration, so its interval stays.
    assert (
        "| Cogging amplitude at that order, as read | 0.024780 ± 0.000040 |"
    ) in sheet
    table = sheet.split("## Cradle correction")[1].split("\n## ")[0]
    assert (
        "| Torque constant | 2026-12-01_140000_calibration | 1.0192 | 1.0190"
        " | 1.00% | 1.47 to 7.36 N·m |"
    ) in table
    assert "| Cogging torque | none: torque uncorrected" in table
    assert "Back-EMF" not in table


def test_with_no_cradle_test_there_is_no_cradle_section(
    tmp_path: Path,
) -> None:
    save_run(tmp_path, "back_emf", BACK_EMF, minute=1)
    assert "## Cradle correction" not in made_from(tmp_path)


def test_the_position_step_under_load_is_compared_with_the_free_one(
    tmp_path: Path,
) -> None:
    # Torres et al.'s LRI (Eq. 8): (0.15 - 0.12) / 0.12 = +0.25 and
    # 7.5 - 2.5 = +5 percentage points.
    def step(rise_s: float, overshoot_pct: float) -> dict[str, float]:
        return {
            "rise_time_s": rise_s,
            "rise_time_ci95_s": 0.001,
            "overshoot_pct": overshoot_pct,
            "overshoot_ci95_pct": 0.1,
        }

    save_run(tmp_path, "position_loop", step(0.12, 2.5), minute=1)
    assert "Load robustness" not in made_from(tmp_path)  # one run only
    save_run(tmp_path, "position_loop_load", step(0.15, 7.5), minute=2)
    sheet = made_from(tmp_path)
    assert (
        "| LRI_RT, change in rise time over the free rise time | +0.250 |"
        in sheet
    )
    assert "| LRI_OS, change in overshoot | +5.00 percentage points |" in sheet
    # Audit F64: a step of another size rises in another time, so two
    # runs with different steps are not compared.
    other = step(0.15, 7.5) | {"step_size": 45.0}
    save_run(tmp_path, "position_loop_load", other, minute=3)
    free = step(0.12, 2.5) | {"step_size": 90.0}
    save_run(tmp_path, "position_loop", free, minute=4)
    assert "Load robustness" not in made_from(tmp_path)


def test_the_motor_constant_comes_from_kt_and_the_resistance(
    tmp_path: Path,
) -> None:
    # Km = 0.9509 / sqrt(1.5 * 0.8) = 0.8680 N*m/sqrt(W); its interval
    # adds Kt's 0.28% and half of R's 1%.
    save_run(tmp_path, "torque_constant", KT, minute=1)
    assert "Motor constant" not in made_from(tmp_path)  # Kt alone
    phase = {
        "phase_resistance_ohm": 0.8,
        "phase_resistance_ci95_ohm": 0.008,
        "phase_inductance_mh": 1.7,
        "phase_inductance_ci95_mh": 0.02,
        "lowest_temp_c": 25.2,
        "highest_temp_c": 25.8,
        "calibration_current_a": 2.5,
    }
    save_run(tmp_path, "phase", phase, minute=2)
    sheet = made_from(tmp_path)
    assert "| Motor constant Km | 0.8680 ± 0.0050 | N·m/√W |" in sheet
    assert "| Phase resistance (phase to neutral, 25 °C) |" in sheet
    published_only = sheet.split("## Published, not measured yet")[1]
    assert "Phase resistance" not in published_only.split("## Methods")[0]


def test_the_shorted_drag_gives_km_again_and_is_checked_against_it(
    tmp_path: Path,
) -> None:
    # Km = sqrt(0.7536) = 0.86810, with half the damping's relative
    # interval; Kt and R give 0.8680 +- 0.0050 (the test above).
    drag = {
        "damping_nm_s_rad": 0.7536,
        "damping_ci95_nm_s_rad": 0.0008,
        "time_constant_ms": 2.12,
        "time_constant_ci95_ms": 0.01,
    }
    save_run(tmp_path, "shorted_drag", drag, minute=1)
    sheet = made_from(tmp_path)
    km, u = math.sqrt(0.7536), 0.5 * 0.0008 / 0.7536 * math.sqrt(0.7536)
    assert (
        f"| Motor constant Km, from the shorted drag | {km:.5f} ± {u:.5f}"
        " | N·m/√W |"
    ) in sheet
    assert "E_n" not in sheet.split("## Motor constant")[1].split("##")[0]
    save_run(tmp_path, "torque_constant", KT, minute=2)
    phase = {
        "phase_resistance_ohm": 0.8,
        "phase_resistance_ci95_ohm": 0.008,
        "phase_inductance_mh": 1.7,
        "phase_inductance_ci95_mh": 0.02,
    }
    save_run(tmp_path, "phase", phase, minute=3)
    kt_km = 0.9509 / math.sqrt(1.2)
    kt_u = kt_km * math.hypot(0.0027 / 0.9509, 0.5 * 0.01)
    en = (kt_km - km) / math.hypot(kt_u, u)
    assert f"The two agree within their intervals: E_n = {en:.2f}." in (
        made_from(tmp_path)
    )


PHASE = {
    "phase_resistance_ohm": 0.8,
    "phase_resistance_ci95_ohm": 0.008,
    "phase_inductance_mh": 1.7,
    "phase_inductance_ci95_mh": 0.02,
}
DRAG = {
    "damping_nm_s_rad": 0.7536,
    "damping_ci95_nm_s_rad": 0.0008,
    "time_constant_ms": 2.12,
    "time_constant_ci95_ms": 0.01,
}


def test_a_reversed_kt_keeps_a_positive_km_interval_and_its_en(
    tmp_path: Path,
) -> None:
    # Audit F73: a cradle wired backwards gives Kt < 0. Its Km took a
    # negative interval, written "± < 0.0000005", and E_n was left out,
    # hiding the disagreement with the shorted drag's Km.
    save_run(tmp_path, "torque_constant", KT | {"kt_nm_a": -0.9509}, minute=1)
    save_run(tmp_path, "phase", PHASE, minute=2)
    save_run(tmp_path, "shorted_drag", DRAG, minute=3)
    sheet = made_from(tmp_path)
    assert "| Motor constant Km | -0.8680 ± 0.0050 | N·m/√W |" in sheet
    assert "The two do not agree within their intervals" in sheet


@pytest.mark.parametrize(
    ("kt", "resistance"), [(0.0, 0.8), (0.9509, 0.0), (math.nan, 0.8)]
)
def test_km_is_left_out_when_kt_or_r_cannot_give_it(
    tmp_path: Path, kt: float, resistance: float
) -> None:
    # Audit F73: a zero Kt or R divided by zero.
    save_run(tmp_path, "torque_constant", KT | {"kt_nm_a": kt}, minute=1)
    phase = PHASE | {"phase_resistance_ohm": resistance}
    save_run(tmp_path, "phase", phase, minute=2)
    assert "| Motor constant Km |" not in made_from(tmp_path)


def test_one_cradle_calibration_under_both_kms_is_taken_out_of_en(
    tmp_path: Path,
) -> None:
    # Audit UNC-3: the same calibration moves Kt's Km by W and the
    # drag's by W / 2, so the difference carries only W / 2 of it, not
    # both in quadrature (GUM, Sec. 5.2.2). Here that turns E_n = 0.72,
    # agreement, into 1.17.
    drag = {
        "damping_nm_s_rad": 0.74,
        "damping_ci95_nm_s_rad": 0.0008,
        "time_constant_ms": 2.12,
        "time_constant_ci95_ms": 0.01,
    }
    phase = {
        "phase_resistance_ohm": 0.8,
        "phase_resistance_ci95_ohm": 0.008,
        "phase_inductance_mh": 1.7,
        "phase_inductance_ci95_mh": 0.02,
    }
    w = 0.01  # CRADLE's 1%
    km = math.sqrt(0.74)
    u = 0.5 * math.hypot(0.0008, w * 0.74) / 0.74 * km
    kt_km = 0.9509 / math.sqrt(1.2)
    kt_u = kt_km * math.hypot(
        math.hypot(0.0027, w * 0.9509) / 0.9509, 0.5 * 0.01
    )
    shared = (w * kt_km) * (0.5 * w * km)
    same = (kt_km - km) / math.sqrt(kt_u**2 + u**2 - 2.0 * shared)
    apart = (kt_km - km) / math.hypot(kt_u, u)
    assert (round(apart, 2), round(same, 2)) == (0.72, 1.17)
    for folder, other in (("same", CRADLE), ("apart", None)):
        root = tmp_path / folder
        save_run(root, "torque_constant", KT, minute=1, cradle=CRADLE)
        save_run(root, "phase", phase, minute=2)
        if other is None:
            other = {**CRADLE, "run": "2026-12-01_141500_calibration"}
        save_run(root, "shorted_drag", drag, minute=3, cradle=other)
        verdict = {"same": "do not agree", "apart": "agree"}[folder]
        en = {"same": 1.17, "apart": 0.72}[folder]
        assert f"{verdict} within their intervals: E_n = {en:.2f}" in (
            made_from(root)
        )


def test_cogging_gets_back_the_drag_on_its_speed_ripple(
    tmp_path: Path,
) -> None:
    # Audit F12: 0.02478 + 0.0025 x 0.0871 = 0.0249978 N*m, with an
    # interval of sqrt(4.0e-5² + (0.0871 x 1e-4)² + (0.0025 x 5e-4)²).
    ripple = {
        "speed_ripple_rad_s": 0.0871,
        "speed_ripple_ci95_rad_s": 0.0005,
        "speed_ripple_quadrature_rad_s": 0.0,
    }
    friction = {
        "viscous_friction_nm_s_rad": 0.0025,
        "viscous_friction_ci95_nm_s_rad": 0.0001,
        "coulomb_friction_nm": 0.06,
        "coulomb_friction_ci95_nm": 0.001,
        "inertia_kg_m2": 0.004,
        "inertia_ci95_kg_m2": 0.000005,
    }
    save_run(tmp_path, "cogging", COGGING, minute=1)
    save_run(tmp_path, "inertia_friction", friction, minute=2)
    title = "## Cogging less the drag on its speed ripple"
    assert title not in made_from(tmp_path)  # a run from before F12
    save_run(tmp_path, "cogging", COGGING | ripple, minute=3)
    sheet = made_from(tmp_path)
    assert title in sheet
    assert (
        "| Cogging amplitude at order 270, as read | 0.024780 ± 0.000040"
        " | N·m |"
    ) in sheet
    assert (
        "| Speed ripple at that order, in phase with the cogging |"
        " 0.08710 ± 0.00050 | rad/s |"
    ) in sheet
    assert (
        "| Cogging amplitude, less the drag on the ripple |"
        " 0.024998 ± 0.000041 | N·m |"
    ) in sheet


def test_each_loops_bandwidth_is_set_against_torres_ideal(
    tmp_path: Path,
) -> None:
    friction = {
        "inertia_kg_m2": 0.004,
        "inertia_ci95_kg_m2": 0.000005,
        "coulomb_friction_nm": 0.06,
        "coulomb_friction_ci95_nm": 0.001,
        "viscous_friction_nm_s_rad": 0.0025,
        "viscous_friction_ci95_nm_s_rad": 0.0001,
    }
    loop = {"bandwidth_hz": 12.67, "bandwidth_ci95_hz": 0.05}
    save_run(tmp_path, "torque_constant", KT, minute=1)
    save_run(tmp_path, "inertia_friction", friction, minute=2)
    save_run(tmp_path, "speed_loop", loop, minute=3)
    position = {"bandwidth_hz": 4.0, "bandwidth_ci95_hz": 0.01}
    save_run(tmp_path, "position_loop_load", position, minute=4)
    assert "## Bandwidth against the ideal" not in made_from(tmp_path)
    nominal = {"points": 72.0, "nominal_speed_rpm": 180.0}
    nominal["nominal_torque_nm"] = 4.65
    save_run(tmp_path, "efficiency_map", nominal, minute=5)
    # Torres et al. (2026), Eqs. 2-5, 7 and 11, with Kt times 15 A.
    w = 180.0 * 2.0 * math.pi / 60.0
    t = 0.004 * w / (0.9509 * 15.0 - 0.06 - 0.0025 * w)
    speed_ideal = 0.35 / (0.8 * t)
    position_ideal = 0.35 * w / (0.8 * math.pi)
    sheet = made_from(tmp_path)
    assert (
        f"| Speed | {speed_ideal:.1f} Hz | 12.7 Hz"
        f" | {100 * 12.67 / speed_ideal:.0f}% |  |  |"
    ) in sheet
    assert (
        f"| Position | {position_ideal:.2f} Hz |  |  | 4.00 Hz"
        f" | {100 * 4.0 / position_ideal:.0f}% |"
    ) in sheet
    assert "UBUL" in sheet
    assert "| Loop | Ideal | Free |" in sheet  # a map with no bus voltage
    # Decision 028: a map that recorded its bus names it here too.
    save_run(tmp_path, "efficiency_map", nominal | {"bus_v": 36.04}, minute=6)
    sheet = made_from(tmp_path)
    assert "| Loop | Ideal at 36.0 V | Free |" in sheet
    assert "ω_N from the efficiency map on its 36.0 V bus, and" in sheet


FRICTION = {
    "inertia_kg_m2": 0.004,
    "inertia_ci95_kg_m2": 0.000005,
    "coulomb_friction_nm": 0.06,
    "coulomb_friction_ci95_nm": 0.001,
    "viscous_friction_nm_s_rad": 0.0025,
    "viscous_friction_ci95_nm_s_rad": 0.0001,
}
"""An inertia and friction run's summary, shortened."""


@pytest.mark.parametrize(
    ("test", "change"),
    [
        ("inertia_friction", {"inertia_kg_m2": 0.0}),
        ("inertia_friction", {"inertia_kg_m2": -0.004}),
        ("efficiency_map", {"nominal_speed_rpm": 0.0}),
        ("speed_loop", {"bandwidth_hz": math.nan}),
        ("position_loop", {"bandwidth_hz": 0.0}),
    ],
)
def test_the_ideal_bandwidth_skips_values_it_cannot_divide_by(
    tmp_path: Path, test: str, change: dict[str, float]
) -> None:
    # Audit F73: a zero or negative J or nominal speed, or a NaN
    # bandwidth, stopped the whole datasheet with an error.
    summaries = {
        "torque_constant": KT,
        "inertia_friction": FRICTION,
        "efficiency_map": {
            "points": 72.0,
            "nominal_speed_rpm": 180.0,
            "nominal_torque_nm": 4.65,
        },
        "speed_loop": {"bandwidth_hz": 12.67, "bandwidth_ci95_hz": 0.05},
        "position_loop": {"bandwidth_hz": 4.0, "bandwidth_ci95_hz": 0.01},
    }
    summaries[test] = summaries[test] | change
    for minute, (name, summary) in enumerate(summaries.items()):
        save_run(tmp_path, name, summary, minute=minute)
    sheet = made_from(tmp_path)
    table = sheet.split("## Bandwidth against the ideal")
    if test in ("speed_loop", "position_loop"):
        loop = "Speed" if test == "speed_loop" else "Position"
        assert f"| {loop} | " not in table[1].split("##")[0]
    else:
        assert len(table) == 1


def test_bwpi_and_ubul_carry_the_intervals_of_their_inputs(
    tmp_path: Path,
) -> None:
    # Audit F24: J, τ_k, b, Kt, the nominal speed and the bandwidth
    # carry their intervals through Torres et al.'s Eqs. 2 to 5, 7 and
    # 11, taken as independent (GUM Sec. 5.1.2), checked here against
    # the partial derivatives written out.
    nominal = {
        "points": 72.0,
        "nominal_speed_rpm": 180.0,
        "nominal_speed_ci95_rpm": 0.5,
        "nominal_torque_nm": 4.65,
    }
    save_run(tmp_path, "torque_constant", KT, minute=1)
    save_run(tmp_path, "inertia_friction", FRICTION, minute=2)
    loop = {"bandwidth_hz": 12.67, "bandwidth_ci95_hz": 0.05}
    save_run(tmp_path, "speed_loop", loop, minute=3)
    save_run(tmp_path, "efficiency_map", nominal, minute=4)
    sheet = made_from(tmp_path)
    w, u_w = (180.0 * 2.0 * math.pi / 60.0, 0.5 * 2.0 * math.pi / 60.0)
    spare = 0.9509 * 15.0 - 0.06 - 0.0025 * w
    bwpi = 100.0 * 12.67 * 0.8 * 0.004 * w / (0.35 * spare)
    relative = math.sqrt(
        (0.05 / 12.67) ** 2
        + (0.000005 / 0.004) ** 2
        + ((1.0 / w + 0.0025 / spare) * u_w) ** 2
        + (15.0 * 0.0027 / spare) ** 2
        + (0.001 / spare) ** 2
        + (w * 0.0001 / spare) ** 2
    )
    row = next(
        line for line in sheet.splitlines() if line.startswith("| Speed |")
    )
    shown = row.split(" | ")[3].removesuffix("%").split(" ± ")
    assert float(shown[0]) == pytest.approx(bwpi, abs=0.01)
    assert float(shown[1]) == pytest.approx(bwpi * relative, rel=0.01)
    assert "± " in row.split(" | ")[1]  # the ideal has one too


def test_published_values_not_measured_are_listed(tmp_path: Path) -> None:
    all_three(tmp_path)
    text = made_from(tmp_path)
    unmeasured = text.split("## Published, not measured yet")[1]
    unmeasured = unmeasured.split("## Methods")[0]
    assert "| Phase resistance | 0.8 | Ω | phase to neutral |" in unmeasured
    assert "Torque constant" not in unmeasured


def test_simulated_runs_are_labelled_as_such(tmp_path: Path) -> None:
    save_run(tmp_path / "sim", "torque_constant", KT, minute=1)
    save_run(tmp_path / "rig", "torque_constant", KT, minute=1, bench="rig")
    assert "Simulated bench" in made_from(tmp_path / "sim")
    assert "Simulated bench" not in made_from(tmp_path / "rig")


def test_the_rig_files_direction_gives_positive_a_meaning(
    tmp_path: Path,
) -> None:
    # Audit F19: a sign means a turn only the rig file states.
    stated = tmp_path / "stated"
    save_run(
        stated,
        "torque_constant",
        KT,
        minute=1,
        bench="rig",
        positive="counterclockwise",
    )
    assert (
        "Positive torque and speed turn the shaft counterclockwise, seen"
        " from its end" in made_from(stated)
    )
    missing = tmp_path / "missing"
    save_run(missing, "torque_constant", KT, minute=1, bench="rig")
    assert "The positive direction of rotation is not recorded" in made_from(
        missing
    )
    mixed = tmp_path / "mixed"
    save_run(
        mixed,
        "torque_constant",
        KT,
        minute=1,
        bench="rig",
        positive="counterclockwise",
    )
    save_run(
        mixed,
        "back_emf",
        BACK_EMF,
        minute=2,
        bench="rig",
        positive="clockwise",
    )
    assert "give positive as clockwise and counterclockwise" in made_from(
        mixed
    )
    simulated = tmp_path / "simulated"
    save_run(simulated, "torque_constant", KT, minute=1)
    assert "positive turn" not in made_from(simulated)
    assert "Positive torque" not in made_from(simulated)


def test_a_motor_without_published_values_still_gets_a_datasheet(
    tmp_path: Path,
) -> None:
    all_three(tmp_path)
    text = build_datasheet(latest_runs(tmp_path), None, MADE)
    assert text.startswith("# Datasheet: motor under test\n")
    assert "Published values:" not in text
    assert "not measured yet" not in text
    assert "| yes |" in text  # the cross-check needs no published value


def test_every_number_points_to_its_run(tmp_path: Path) -> None:
    folders = all_three(tmp_path)
    text = made_from(tmp_path)
    name = folders[2].name
    assert f"![Cogging torque]({name}/plot.png)" in text
    assert f"| Cogging torque | {name} |" in text
    assert "| simulator | 0.2.0 | 347e99f01234 |" in text
    assert "Sec. II-B-1" in text  # each test's method and paper


def test_the_datasheet_is_saved_in_the_runs_folder(tmp_path: Path) -> None:
    all_three(tmp_path)
    path = write_datasheet(tmp_path, BOTWHEEL_PUBLISHED)
    assert path == tmp_path / DATASHEET_NAME
    assert path.read_text(encoding="utf-8").startswith("# Datasheet")
    assert len(latest_runs(tmp_path)) == 3  # not mistaken for a run


def test_the_command_writes_it_or_says_why_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path)]) == 1
    assert "no completed runs" in capsys.readouterr().err
    all_three(tmp_path)
    assert main([str(tmp_path)]) == 0
    assert DATASHEET_NAME in capsys.readouterr().out


def test_another_motors_runs_need_its_motor_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Decision 024: a rig that names its motor must name the motor
    # file's, so one motor's runs aren't compared with another's values.
    save_run(tmp_path, "torque_constant", KT, minute=1, motor="Example motor")
    with pytest.raises(ValueError, match="are of the Example motor"):
        write_datasheet(tmp_path, BOTWHEEL_PUBLISHED)
    assert main([str(tmp_path)]) == 1
    assert "Give its motor file" in capsys.readouterr().err
    motor_file = tmp_path / "example.toml"
    published = "".join(
        f'[[published]]\nkey = "{key}"\nlabel = "{key}"\nvalue = {value}\n'
        + (f'convention = "{convention}"\n' if convention else "")
        for key, value, convention in (
            ("kt_nm_a", 0.1, "per peak amp"),
            ("kv_rpm_v", 100.0, "line-to-line peak"),
            ("phase_resistance_ohm", 0.1, "phase to neutral"),
            ("pole_pairs", 7, ""),
        )
    )
    motor_file.write_text(
        'name = "Example motor"\nsource = "Example datasheet"\n'
        + published
        + "[motor]\nencoder_counts = 4096\ngear_ratio = 1\nthermistor = true\n"
        "[limits]\npeak_current_a = 20.0\ncontinuous_current_a = 8.0\n"
        "peak_time_s = 2.0\nmax_temp_c = 90.0\nmax_speed_rad_s = 300.0\n"
        "min_bus_v = 44.0\nmax_bus_v = 49.0\nmax_call_gap_s = 0.5\n",
        encoding="utf-8",
    )
    assert main([str(tmp_path), "--motor", str(motor_file)]) == 0
    sheet = (tmp_path / DATASHEET_NAME).read_text(encoding="utf-8")
    assert sheet.startswith("# Datasheet: Example motor")


def test_the_inertia_runs_kt_setting_is_named_beside_the_measured_kt(
    tmp_path: Path,
) -> None:
    # Audit F29: J and both frictions scale with the Kt the inertia
    # and friction run used, so the datasheet says which it was.
    friction = {
        "viscous_friction_nm_s_rad": 0.0025,
        "viscous_friction_ci95_nm_s_rad": 0.0001,
        "coulomb_friction_nm": 0.06,
        "coulomb_friction_ci95_nm": 0.001,
        "inertia_kg_m2": 0.004,
        "inertia_ci95_kg_m2": 0.000005,
    }
    bare = tmp_path / "bare"
    save_run(bare, "inertia_friction", friction, minute=1, settings={})
    assert "Kt setting" not in made_from(bare)  # a run that didn't say
    save_run(
        tmp_path,
        "inertia_friction",
        friction,
        minute=2,
        settings={"kt_nm_a": 0.951, "trials": 3, "seed": 0},
    )
    sheet = made_from(tmp_path)
    assert "current times its Kt setting, 0.951 N·m/A, so they scale" in sheet
    assert "measured" not in sheet.split("Kt setting")[1].split("\n")[0]
    save_run(tmp_path, "torque_constant", KT, minute=3)
    sheet = made_from(tmp_path)
    # (0.951 - 0.9509) / 0.9509 = +0.0105%
    assert (
        "The torque-constant test measured 0.9509 ± 0.0027 N·m/A, so the"
        " setting is +0.011% from it."
    ) in sheet


def test_values_converted_from_the_makers_conventions_are_listed(
    tmp_path: Path,
) -> None:
    rms = BOTWHEEL_PUBLISHED.values[0]
    converted = replace(
        rms,
        value=0.951 / math.sqrt(2.0),
        convention="per rms amp",
        as_published=0.951,
    )
    published = replace(
        BOTWHEEL_PUBLISHED,
        values=(converted, *BOTWHEEL_PUBLISHED.values[1:]),
    )
    save_run(tmp_path, "back_emf", BACK_EMF, minute=1)
    sheet = build_datasheet(latest_runs(tmp_path), published, MADE)
    assert (
        "Converted to these conventions from the maker's (decision 030):"
        " Torque constant from 0.951 N·m/A per rms amp."
    ) in sheet
    assert "Converted" not in made_from(tmp_path)  # the BotWheel's file


def test_cradle_quantization_step_widens_cogging_amplitude_interval(
    tmp_path: Path,
) -> None:
    # Audit F30 (decision 019, note of 2026-12-12; GUM Sec. 4.3.7):
    # only the rig file's quantization step delta adds delta / sqrt(3)
    # (k = 2 expanded half-width of u_q = delta / (2*sqrt(3))) in
    # quadrature to cogging_amplitude_nm, and flows into
    # cogging_less_drag. Older runs lacking resolution_nm default to 0.
    quantized = {**CRADLE, "uncertainty_pct": 0.1, "resolution_nm": 0.002}
    save_run(tmp_path, "cogging", COGGING, minute=1, cradle=quantized)
    save_run(tmp_path, "torque_constant", KT, minute=2, cradle=quantized)
    runs = {run.test: run for run in latest_runs(tmp_path)}
    cog_row = next(
        r
        for r in CoggingTest.datasheet_rows(COGGING)
        if r.key == "cogging_amplitude_nm"
    )
    widened = with_cradle(runs["cogging"], cog_row)
    assert widened.u95 == pytest.approx(
        math.hypot(
            COGGING["dominant_ci95_nm"],
            0.001 * COGGING["dominant_amplitude_nm"],
            0.002 / math.sqrt(3.0),
        )
    )
    # Torque constant gets only relative W, not cogging's additive step.
    kt_row = TorqueConstantTest.datasheet_rows(KT)[0]
    widened_kt = with_cradle(runs["torque_constant"], kt_row)
    assert widened_kt.u95 == pytest.approx(
        math.hypot(KT["kt_ci95_nm_a"], 0.001 * KT["kt_nm_a"])
    )
    # Older run.json without resolution_nm defaults to 0.0.
    legacy_dir = tmp_path / "legacy"
    save_run(legacy_dir, "cogging", COGGING, minute=1, cradle=CRADLE)
    legacy_run = latest_runs(legacy_dir)[0]
    legacy_widened = with_cradle(legacy_run, cog_row)
    assert legacy_widened.u95 == pytest.approx(
        math.hypot(
            COGGING["dominant_ci95_nm"],
            0.01 * COGGING["dominant_amplitude_nm"],
        )
    )


def test_units_do_not_share_a_sheet_or_kt(tmp_path: Path) -> None:
    # Decision 035. A later run on another unit must stay out.
    from motorbench.motors import BOTWHEEL as MOTOR_FILE

    motor = MOTOR_FILE
    from motorbench.run_folder import with_measured_kt

    first, second, third = all_three(tmp_path)
    for folder, unit in [(first, "BW-01"), (second, "BW-02")]:
        source = folder / "run.json"
        info = json.loads(source.read_text(encoding="utf-8"))
        info["unit"] = {"id": unit, "label": "Front"}
        info["motor_file"] = {"name": motor.name, "sha256": motor.sha256}
        source.write_text(json.dumps(info), encoding="utf-8")
    assert main([str(tmp_path), "--unit", "BW-01"]) == 0
    sheet = (tmp_path / "datasheet-BW-01.md").read_text(encoding="utf-8")
    assert "BW-01" in sheet
    assert first.name in sheet
    assert f"{second.name}: different unit" in sheet
    assert [r.folder for r in latest_runs(tmp_path)] == [third]
    rig = {"type": "simulator", "motor": BOTWHEEL}
    assert (
        with_measured_kt(
            motor.values, tmp_path, rig, "BW-01", motor.sha256
        ).kt_nm_a
        == KT["kt_nm_a"]
    )
    assert (
        with_measured_kt(motor.values, tmp_path, rig, "BW-02", motor.sha256)
        == motor.values
    )
    assert (
        with_measured_kt(motor.values, tmp_path, rig, "BW-01", "changed")
        == motor.values
    )


def test_datasheet_separates_files_and_bench_types(tmp_path: Path) -> None:
    # Decision 035. A later simulator run cannot supply a rig row.
    first, second, third = all_three(tmp_path)
    for folder in (first, second, third):
        path = folder / "run.json"
        info = json.loads(path.read_text(encoding="utf-8"))
        info["motor_file"] = {"sha256": "new" if folder == second else "old"}
        if folder == first:
            info["rig"]["type"] = "rig"
        path.write_text(json.dumps(info), encoding="utf-8")
    assert [r.folder for r in latest_runs(tmp_path)] == [third]
    selected = latest_runs(
        tmp_path, digest="old", rig={"type": "rig", "motor": BOTWHEEL}
    )
    assert [r.folder for r in selected] == [first]


def test_pasted_unit_aliases_cannot_replace_either_sheet(
    tmp_path: Path,
) -> None:
    # F114, decision 035. Copied archives may already use both IDs.
    for minute, unit in enumerate(("BW-01", "bw-01")):
        folder = save_run(tmp_path, "torque_constant", KT, minute=minute)
        path = folder / "run.json"
        info = json.loads(path.read_text(encoding="utf-8"))
        info["unit"] = {"id": unit, "label": ""}
        path.write_text(json.dumps(info), encoding="utf-8")
        if not minute:
            html = write_datasheet(tmp_path, unit=unit, printable=True)
            md = html.with_suffix(".md")
            old_html, old_md = html.read_bytes(), md.read_bytes()
    for unit in ("BW-01", "bw-01"):
        with pytest.raises(ValueError, match="Separate the archives"):
            write_datasheet(tmp_path, unit=unit, printable=True)
    assert html.read_bytes() == old_html
    assert md.read_bytes() == old_md
    # An older sheet can remain after moving the original run folders.
    other = tmp_path / "copies"
    folder = save_run(other, "torque_constant", KT, minute=2)
    (folder / "run.json").write_text(json.dumps(info), encoding="utf-8")
    kept = other / html.name
    kept.write_bytes(old_html)
    with pytest.raises(ValueError, match="conflicts"):
        write_datasheet(other, unit="bw-01", printable=True)
    assert kept.read_bytes() == old_html


def test_a_stopped_attempt_identifies_the_file_for_both_lookups(
    tmp_path: Path,
) -> None:
    # F115, decision 035. Kt and the sheet share the legacy fallback.
    old = save_run(tmp_path, "torque_constant", KT, minute=1)
    rig = {"type": "simulator", "motor": BOTWHEEL}
    assert latest_run(tmp_path, rig, "torque_constant", digest="new")
    assert latest_runs(tmp_path, digest="new")[0].folder == old
    stopped = save_run(
        tmp_path, "torque_constant", None, minute=2, outcome="stopped"
    )
    path = stopped / "run.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["motor_file"] = {"sha256": "new"}
    path.write_text(json.dumps(info), encoding="utf-8")
    assert latest_run(tmp_path, rig, "torque_constant", digest="new") is None
    with pytest.raises(ValueError, match="no completed runs"):
        latest_runs(tmp_path, digest="new")


def test_provenance_preserves_dirty_state_and_latest_unit_label(
    tmp_path: Path,
) -> None:
    # F116 and F118. Test order differs from date order (decision 035).
    for minute, (test, values, label) in enumerate(
        [("torque_constant", KT, "Old"), ("back_emf", BACK_EMF, "New")]
    ):
        path = save_run(tmp_path, test, values, minute=minute) / "run.json"
        info = json.loads(path.read_text(encoding="utf-8"))
        info["git_commit"] = "a" * 40 + "+dirty"
        info["unit"] = {"id": "BW-01", "label": label}
        path.write_text(json.dumps(info), encoding="utf-8")
    html = write_datasheet(tmp_path, unit="BW-01", printable=True)
    for path in (html, html.with_suffix(".md")):
        text = path.read_text(encoding="utf-8")
        assert "BW-01" in text
        assert "New" in text
        assert "Old" not in text
        assert text.count("aaaaaaaaaaaa+dirty") == 2


def test_incomplete_result_does_not_replace_a_previous_sheet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # F117, decision 009. Identify the incomplete result by its name.
    save_run(tmp_path, "torque_constant", KT, minute=1)
    path = write_datasheet(tmp_path)
    first = path.read_bytes()
    bad = save_run(tmp_path, "torque_constant", {}, minute=2)
    assert main([str(tmp_path)]) == 1
    assert bad.name in capsys.readouterr().err
    with pytest.raises(ValueError, match="kt_nm_a"):
        write_datasheet(tmp_path, printable=True)
    assert path.read_bytes() == first


def test_same_second_attempts_sort_by_numeric_suffix(tmp_path: Path) -> None:
    # F116, decision 037. A stopped tenth attempt follows the ninth.
    first = save_run(tmp_path, "torque_constant", KT, minute=1)
    info = json.loads((first / "run.json").read_text(encoding="utf-8"))
    for suffix in (2, 9, 10):
        folder = tmp_path / f"{first.name}_{suffix}"
        folder.mkdir()
        info["outcome"] = "stopped" if suffix == 10 else "completed"
        (folder / "run.json").write_text(json.dumps(info), encoding="utf-8")
        (folder / "summary.json").write_text(json.dumps(KT), encoding="utf-8")
    assert saved_runs(tmp_path)[-1].folder.name.endswith("_10")
    assert latest_runs(tmp_path)[0].folder.name.endswith("_9")
