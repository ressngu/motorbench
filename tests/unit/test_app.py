"""Smoke tests for the window, with pytest-qt (decision 004).

The controller's own tests cover running and stopping; these check
that the window is wired to it. Each opens the real window on the
simulated bench.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import csv
import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QLabel,
)
from pytestqt.qtbot import QtBot

from motorbench import app
from motorbench.app import (
    ERROR_STYLE,
    LIGHT_RED,
    MIN_CONTRAST,
    NO_READING,
    NO_RUN,
    RED,
    SPEEDS,
    MainWindow,
    TracePoints,
    blended,
    contrast,
    error_style,
)
from motorbench.back_emf import BackEmfTest
from motorbench.calibration import CalibrationTest
from motorbench.cogging import CoggingTest
from motorbench.controller import (
    DEFAULT_TEST,
    TEST_GROUPS,
    TEST_SETUPS,
    TESTS,
    Bench,
    RunController,
)
from motorbench.cradle_resonance import CradleResonanceTest
from motorbench.datasheet import DATASHEET_NAME
from motorbench.guide import GENERAL_PAGES
from motorbench.inertia_friction import InertiaFrictionTest
from motorbench.interfaces import DriveState
from motorbench.loop_response import LoadedSpeedLoopTest, SpeedLoopTest
from motorbench.motors import BOTWHEEL, BOTWHEEL_FILE, load_motor
from motorbench.phase import PhaseTest
from motorbench.procedure import Configuration
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.rigs import SIMULATED_FILE, SIMULATED_RIG
from motorbench.run_folder import RUN_FORMAT, record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.signal_diagram import ACTIVE_S, NOT_USED
from motorbench.signals import DEVICES
from motorbench.sim import DEFAULT_MEASUREMENT, SimBench
from motorbench.torque_constant import TorqueConstantTest

REAL_TIME = 0
FASTEST = len(SPEEDS) - 1


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Decision 036. Even app.main uses a private session in tests.
    monkeypatch.setattr(
        app, "SESSION_FILE", tmp_path / "session.ini", raising=False
    )


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    window = MainWindow(
        controller,
        lambda speed, configuration: SimBench(
            configuration=configuration, speed=speed
        ),
        BOTWHEEL,
    )
    qtbot.addWidget(window)  # closed after the test, which stops a run
    window.show()
    return window


def box_at(window: MainWindow, row: int, column: int) -> QGroupBox:
    """Return the box in one cell of the window's grid."""
    item = window.grid.itemAtPosition(row, column)
    assert item is not None
    box = item.widget()
    assert isinstance(box, QGroupBox)
    return box


def test_the_window_is_three_rows_of_two_boxes(window: MainWindow) -> None:
    # Decision 004: one grid, so boxes side by side share their top and
    # bottom edges, and only the middle row takes extra height.
    titles = [
        [box_at(window, r, c).title() for c in (0, 1)] for r in (0, 1, 2)
    ]
    assert titles == [
        ["Test", "Live readings"],
        ["Settings", "Rig checks"],
        ["Run", "Drive current"],
    ]
    assert [window.grid.rowStretch(row) for row in (0, 1, 2)] == [0, 1, 0]
    assert [window.grid.columnStretch(col) for col in (0, 1)] == [0, 1]


def test_stop_stays_put_whatever_the_test(
    qtbot: QtBot, window: MainWindow
) -> None:
    # Decision 004: the Run box stays at the bottom, whichever test is
    # chosen and however long its description.
    def stop_at() -> QPoint:
        qtbot.wait(50)  # lets the layout settle
        return window.stop_button.mapTo(window, QPoint(0, 0))

    first = stop_at()
    for test_type in TESTS:
        window.select_test(test_type)
        assert stop_at() == first
    test_group = box_at(window, 0, 0)
    height = test_group.height()
    longer = [TESTS[-1].method, "A second line.", "A third line."]
    window.method_label.setText("\n".join(longer))
    assert stop_at() == first
    assert test_group.height() > height  # the top row grew instead


def test_the_window_polls_on_a_precise_timer(window: MainWindow) -> None:
    # A coarse timer arrives on Windows as WM_TIMER, which comes only
    # when no other message is waiting (Microsoft, WM_TIMER), so a busy
    # window can stop polling; a precise one is a posted event (Qt,
    # qeventdispatcher_win.cpp). Decision 004, note of 2026-12-06.
    assert window.poll_timer.timerType() == Qt.TimerType.PreciseTimer


def test_the_time_plot_keeps_the_record_then_newer_readings() -> None:
    trace = TracePoints()
    assert trace.add_preview(0.5, 5.0)
    # The record replaces the preview it covers.
    trace.add_record(np.array([0.1, 0.2, 0.6]), np.array([1.0, 2.0, 6.0]))
    assert not trace.add_preview(0.6, 0.0)  # not newer than the record
    assert trace.add_preview(0.7, 7.0)
    times_s, values = trace.arrays()
    assert times_s.tolist() == [0.1, 0.2, 0.6, 0.7]
    assert values.tolist() == [1.0, 2.0, 6.0, 7.0]
    # Past its first 1,024 points it grows and keeps everything.
    more = np.arange(1.0, 5001.0)
    trace.add_record(more, 2.0 * more)
    times_s, values = trace.arrays()
    assert times_s.tolist() == [0.1, 0.2, 0.6, *more.tolist()]
    assert values[3:].tolist() == (2.0 * more).tolist()


def test_the_time_plot_ignores_nothing_new() -> None:
    trace = TracePoints()
    trace.add_record(np.array([]), np.array([]))  # an empty block
    assert trace.arrays()[0].size == 0
    assert trace.add_preview(0.5, 5.0)
    assert trace.add_preview(0.6, 6.0)
    assert not trace.add_preview(0.55, 0.0)  # older than the last one
    assert trace.arrays()[0].tolist() == [0.5, 0.6]


def test_a_refused_setting_is_explained_and_nothing_runs(
    window: MainWindow,
) -> None:
    # Lecture 19, slide 20: the model decides, the window explains.
    window.select_test(SpeedLoopTest)
    low, high = window.param_boxes["low_hz"], window.param_boxes["high_hz"]
    assert isinstance(low, QDoubleSpinBox)
    assert isinstance(high, QDoubleSpinBox)
    low.setValue(10.0)
    high.setValue(5.0)
    window.start_button.click()
    assert window.status.text() == (
        "The lowest frequency must be below the highest frequency."
    )
    assert not window.controller.running


def test_a_failed_rig_check_shows_as_an_error(
    qtbot: QtBot, tmp_path: Path
) -> None:
    # Audit item GUI-3: the run completes, but the status bar shows the
    # failed checks in red, as it shows a stopped run.
    reversed_cradle = replace(DEFAULT_MEASUREMENT, torque_gain=-1.0)
    window = MainWindow(
        RunController(tmp_path, BOTWHEEL_LIMITS),
        lambda speed, configuration: SimBench(
            configuration=configuration,
            speed=speed,
            measurement=reversed_cradle,
        ),
        BOTWHEEL,
    )
    qtbot.addWidget(window)
    window.select_test(LockedRigCheck)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: "rig checks failed" in window.status.text(), timeout=15_000
    )
    assert window.status.styleSheet() == ERROR_STYLE
    # Decision 038. The two reversed holds also fail in the table.
    assert any(cell(window, i, 3) == "Fail" for i in range(11))


def test_open_folder_shows_the_last_run(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[QUrl] = []
    monkeypatch.setattr(
        app, "QDesktopServices", SimpleNamespace(openUrl=opened.append)
    )
    window.speed_box.setCurrentIndex(FASTEST)
    window.select_test(TorqueConstantTest)
    window.param_boxes["trials"].setValue(1)
    window.param_boxes["lock_angles"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    window.folder_button.click()
    folder = window.controller.root
    assert len(opened) == 1
    shown = Path(opened[0].toLocalFile())
    assert shown.parent == folder.resolve()
    assert shown.name.endswith("_torque_constant")


def test_form_is_built_from_the_tests_parameters(window: MainWindow) -> None:
    # Lecture 19, slide 17: the GUI adapts to what the model declares.
    window.select_test(TorqueConstantTest)
    for row in TorqueConstantTest.params():
        box = window.param_boxes[row.name]
        assert box.minimum() == row.param.low
        assert box.maximum() == row.param.high
        assert box.value() == row.value


def test_every_form_shows_its_defaults_unrounded(window: MainWindow) -> None:
    # A QDoubleSpinBox rounds what it holds to its decimals (Qt,
    # QDoubleSpinBox), so with two for every box the form had turned a
    # torque constant of 0.951 into 0.95 before the test saw it.
    for test_type in TESTS:
        window.select_test(test_type)
        for row in test_type.params():
            box = window.param_boxes[row.name]
            assert box.value() == row.value, (test_type.name, row.name)
            assert box.minimum() == row.param.low, (test_type.name, row.name)
            assert box.maximum() <= row.param.high, (test_type.name, row.name)
            if box.maximum() < row.param.high:
                assert box.toolTip()


def test_start_runs_a_test_and_shows_its_result(
    qtbot: QtBot, window: MainWindow
) -> None:
    window.speed_box.setCurrentIndex(FASTEST)
    window.select_test(TorqueConstantTest)
    window.param_boxes["trials"].setValue(1)
    window.param_boxes["lock_angles"].setValue(1)
    assert window.readout_values["Current"].text() == NO_READING
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    assert len(window.live_points[0]) == 11  # one trial at each current
    assert window.progress.format() == "11 of 11 trials"
    assert window.readout_values["Bus"].text().endswith(" V")
    assert window.start_button.isEnabled()
    assert window.folder_button.isEnabled()


def test_the_time_plot_is_the_runs_record(
    qtbot: QtBot, window: MainWindow, tmp_path: Path
) -> None:
    # At any simulation speed, the plot has every reading the run saved,
    # not only those the window happened to poll (decision 004).
    window.speed_box.setCurrentIndex(FASTEST)
    window.select_test(TorqueConstantTest)
    window.param_boxes["trials"].setValue(1)
    window.param_boxes["lock_angles"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    times_s, currents_a = window.trace_item.getData()
    (folder,) = tmp_path.glob("*_torque_constant")
    with (folder / "drive_states.csv").open(encoding="utf-8") as file:
        saved = list(csv.DictReader(file))
    np.testing.assert_array_equal(times_s, [float(r["t_s"]) for r in saved])
    np.testing.assert_array_equal(
        currents_a, [float(r["iq_a"]) for r in saved]
    )


def test_stop_button_stops_a_running_test(
    qtbot: QtBot, window: MainWindow
) -> None:
    window.speed_box.setCurrentIndex(REAL_TIME)
    window.start_button.click()
    assert not window.start_button.isEnabled()
    qtbot.waitUntil(lambda: window.controller.latest_reading() is not None)
    window.stop_button.click()
    qtbot.waitUntil(lambda: window.status.text() == "Stopped: STOP pressed")
    assert window.start_button.isEnabled()


def test_escape_is_wired_to_stop(qtbot: QtBot, window: MainWindow) -> None:
    assert window.stop_shortcut.key().toString() == "Esc"
    window.speed_box.setCurrentIndex(REAL_TIME)
    window.start_button.click()
    window.stop_shortcut.activated.emit()
    qtbot.waitUntil(lambda: window.status.text() == "Stopped: STOP pressed")


def test_closing_the_window_stops_the_test(window: MainWindow) -> None:
    window.speed_box.setCurrentIndex(REAL_TIME)
    window.start_button.click()
    # Decision 038. An accidental close leaves the run in progress.
    assert not window.close()
    assert window.exit_prompt.isVisible()
    window.exit_prompt.reject()
    assert window.controller.running
    assert not window.close()
    window.exit_prompt.accept()
    assert not window.isVisible()
    assert not window.controller.running


def test_each_test_is_offered_under_its_setup(window: MainWindow) -> None:
    # Decisions 026 and 033: first the setup, numbered in rig-day
    # order, with how to set the rig up; then that setup's tests. The
    # window opens on the torque constant.
    setups = [
        window.setup_box.itemText(i) for i in range(window.setup_box.count())
    ]
    assert setups == [
        f"{number}. {heading} (0/{len(tests)})"
        for number, (heading, tests) in enumerate(TEST_GROUPS, start=1)
    ]
    for group, (heading, tests) in enumerate(TEST_GROUPS):
        window.setup_box.setCurrentIndex(group)
        offered = [
            window.test_box.itemText(i) for i in range(window.test_box.count())
        ]
        assert offered == [f"○\u2003{test.title}" for test in tests]
        assert window.chosen_test() is tests[0]  # the setup's first
        assert window.setup_note.text() == TEST_SETUPS[heading]
        assert window.method_label.text() == tests[0].method


def test_the_window_opens_on_the_locked_check(window: MainWindow) -> None:
    # Audit F109. Start in commissioning order.
    assert window.chosen_test() is DEFAULT_TEST is LockedRigCheck
    assert window.setup_box.currentText() == "1. Check and calibrate (0/3)"
    window.select_test(BackEmfTest)
    assert window.chosen_test() is BackEmfTest
    assert window.setup_box.currentIndex() == 3  # absorber turning it
    assert set(window.param_boxes) == {r.name for r in BackEmfTest.params()}
    window.test_box.setCurrentIndex(2)  # the operator picks another
    assert window.chosen_test() is CoggingTest
    assert set(window.param_boxes) == {r.name for r in CoggingTest.params()}


def test_a_test_without_trials_greys_its_plot(window: MainWindow) -> None:
    # Decision 038. Rig checks have a table. Resonance still has
    # neither a table nor trials.
    for test_type in TESTS:
        window.select_test(test_type)
        has_trials = test_type.live_plot is not None
        table = test_type in (DrivenRigCheck, LockedRigCheck)
        assert window.trial_group.isEnabled() is (has_trials or table)
        assert window.check_table.isHidden() is not table
        assert window.live_plot.isHidden() is not has_trials
        assert window.no_trials.isHidden() is (has_trials or table)
    without = {t for t in TESTS if t.live_plot is None}
    assert without == {LockedRigCheck, DrivenRigCheck, CradleResonanceTest}


def test_the_question_mark_opens_the_guide_at_the_test(
    window: MainWindow,
) -> None:
    guide = window.guide_window
    assert not guide.isVisible()
    window.select_test(CoggingTest)
    window.guide_button.click()
    assert guide.isVisible()
    assert guide.shown == "Cogging torque"
    assert "Leitner" in guide.text.toPlainText()
    # The page is HTML with its subscripts, links and figure.
    page = guide.text.toHtml()
    assert "https://doi.org/10.1109/TIA.2020.2990876" in page
    assert "cogging.png" in page
    window.select_test(PhaseTest)
    window.guide_button.click()  # already open: it turns the page
    assert guide.shown == "Phase resistance and inductance"


def test_the_guide_lists_each_setup_with_its_tests(window: MainWindow) -> None:
    tree = window.guide_window.tree
    tops = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    names = [item.text(0) for item in tops if item is not None]
    assert names == [
        *GENERAL_PAGES,
        *(f"{n}. {h}" for n, (h, _) in enumerate(TEST_GROUPS, start=1)),
    ]
    for item, (_, tests) in zip(
        tops[len(GENERAL_PAGES) :], TEST_GROUPS, strict=True
    ):
        assert item is not None
        children = [item.child(i) for i in range(item.childCount())]
        assert [c.text(0) for c in children if c] == [t.title for t in tests]
    # Choosing a page in the list shows it.
    workflow = tops[1]
    assert workflow is not None
    tree.setCurrentItem(workflow)
    assert window.guide_window.shown == "Rig-day workflow"


def test_signals_draws_the_rig_then_what_a_run_sent(
    qtbot: QtBot, window: MainWindow
) -> None:
    signals = window.signals_window
    window.signals_button.click()
    assert signals.isVisible()
    assert signals.bench.text() == NO_RUN
    for device in DEVICES:
        assert device.name in signals.svg
    window.select_test(PhaseTest)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(lambda: not window.controller.running, timeout=15000)
    qtbot.waitUntil(lambda: "→ Disable" in signals.svg)  # refreshed
    assert signals.bench.text().startswith("The simulated BotWheel served")
    # A locked rig has no absorber, so its row says so.
    assert NOT_USED in signals.svg
    # Shown afresh, the run's traffic highlights the drive's arrows;
    # a while later only the legend's arrow is highlighted.
    log = window.controller.signals
    accent = signals.palette().color(QPalette.ColorRole.Highlight).name()
    highlighted = f'stroke="{accent}"'
    signals.show_log(None)
    signals.show_log(log, now=0.0)
    assert signals.svg.count(highlighted) >= 3  # the drive both ways, legend
    signals.show_log(log, now=ACTIVE_S + 1.0)
    assert signals.svg.count(highlighted) == 1


def test_a_translucent_colour_is_blended_with_what_is_under_it() -> None:
    half_black = QColor(0, 0, 0, 128)
    assert blended(half_black, QColor(255, 255, 255)) == "#7f7f7f"
    assert blended(QColor(16, 96, 208), QColor(0, 0, 0)) == "#1060d0"


def test_back_emf_runs_on_a_bench_built_for_it(
    qtbot: QtBot, window: MainWindow
) -> None:
    # The window builds the bench in the configuration the test needs
    # (decision 007): driven, with the absorber.
    window.select_test(BackEmfTest)
    window.speed_box.setCurrentIndex(FASTEST)
    window.param_boxes["trials"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("ke = "), timeout=30_000
    )
    assert len(window.live_points[0]) == 16  # 8 speeds, both ways
    assert window.readout_values["Speed"].text() != NO_READING
    # The motor's drive is off, so the time plot shows its speed, and
    # both plots show rpm, as the readings do (Lecture 19, slide 19).
    assert box_at(window, 2, 1).title() == "Shaft speed"
    assert max(window.live_points[0]) == pytest.approx(200.0, rel=0.01)
    speeds_rpm = np.asarray(window.trace_item.getData()[1])
    assert np.abs(speeds_rpm).max() == pytest.approx(200.0, rel=0.02)
    assert abs(speeds_rpm[-1]) < 1.0  # the ramp to rest is recorded


def test_a_loop_test_plots_gain_against_log_frequency(
    qtbot: QtBot, window: MainWindow
) -> None:
    # Decision 012: one point per frequency, on a log axis, and the
    # shaft's speed against time, on a free shaft.
    window.select_test(SpeedLoopTest)
    assert window.live_plot.getAxis("bottom").logMode
    window.speed_box.setCurrentIndex(FASTEST)
    short = {
        "hold_s": 1,
        "low_hz": 10,
        "high_hz": 50,
        "points": 5,
        "trials": 2,
    }
    for name, value in short.items():
        window.param_boxes[name].setValue(value)
    window.start_button.click()
    qtbot.waitUntil(lambda: not window.controller.running, timeout=60_000)

    # Then the window. On Windows CI it once sat at 6 of 12 for 30 s
    # after the run had ended, while its timer was a coarse one, which
    # Qt runs on WM_TIMER messages (decision 004, note of 2026-12-06).
    # Should it never catch up, say how far it got.
    def caught_up() -> None:
        drawn = window.trace_item.getData()[0]
        assert window.status.text() != "Running", (
            "Still running after the run ended: progress"
            f" {window.progress.value()} of {window.progress.maximum()},"
            f" {len(window.live_points[0])} points,"
            f" {0 if drawn is None else len(drawn)} readings drawn"
        )

    qtbot.waitUntil(caught_up, timeout=30_000)
    assert window.status.text().startswith("Bandwidth"), window.status.text()
    frequencies, gains = window.live_points
    assert len(frequencies) == 10  # 5 frequencies, 2 trials
    assert max(gains) < 2.0  # dB
    assert box_at(window, 2, 1).title() == "Shaft speed"
    window.select_test(TorqueConstantTest)
    assert not window.live_plot.getAxis("bottom").logMode


def test_a_test_that_needs_the_operator_waits_for_continue(
    qtbot: QtBot, window: MainWindow
) -> None:
    # Decisions 018 and 038. The panel gives the mass. The test goes
    # on only when Continue is pressed.
    window.select_test(CalibrationTest)
    window.speed_box.setCurrentIndex(FASTEST)
    short = {
        "steps": 2,
        "preloads": 0,
        "settle_s": 1,
        "record_s": 1,
        "top_mass_kg": 1,
    }
    for name, value in short.items():
        window.param_boxes[name].setValue(value)
    assert not window.continue_button.isEnabled()
    window.start_button.click()

    def asked_or_done() -> bool:
        return window.continue_button.isEnabled() or not (
            window.controller.running or window.status.text() == "Running"
        )

    asked = 0
    while asked < 50:
        qtbot.waitUntil(asked_or_done, timeout=10_000)
        if not window.continue_button.isEnabled():
            break
        assert window.operator_panel.isVisible()
        assert "Paused" in window.progress.format()
        assert window.instruction.text().startswith(("Hang", "Take"))
        assert f"{asked + 1} of 16" in window.operator_panel.title()
        assert window.status.text() == "Waiting for operator."
        if not asked:
            start = window._started_s
            qtbot.wait(120)
        window.continue_button.click()
        if not asked:
            assert window._started_s >= start + 0.1
        asked += 1
    assert asked == 16  # 2 sides, 2 series, up 2, down 1, off
    qtbot.waitUntil(lambda: window.status.text().startswith("Sensitivity"))
    assert not window.continue_button.isEnabled()


def test_the_kt_test_asks_for_each_new_lock_angle(
    qtbot: QtBot, window: MainWindow
) -> None:
    # Decisions 027 and 038. The panel gives the next angle of
    # the rotor, and the Angle reading shows where it locked.
    window.speed_box.setCurrentIndex(FASTEST)
    window.select_test(TorqueConstantTest)
    window.param_boxes["trials"].setValue(1)
    short = {"settle_s": 0.0, "record_s": 0.5, "drop_s": 0.0}
    for name, value in short.items():
        box = window.param_boxes[name]
        assert isinstance(box, QDoubleSpinBox)
        box.setValue(value)
    window.start_button.click()
    asked: list[str] = []
    for _ in range(2):
        qtbot.waitUntil(window.continue_button.isEnabled, timeout=15_000)
        assert f"angle {len(asked) + 2} of 3" in window.operator_panel.title()
        asked.append(window.instruction.text())
        window.continue_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    # 20° electrical over 15 pole pairs is 1.33° of shaft angle. The
    # drive reads in counts of 0.1125°, so the first relock reads 1.35°
    # and the second turn is a little shorter.
    assert asked == [
        "Unlock the rotor, turn it +1.33° to 1.33° on the Angle reading,"
        " lock it again, then press Continue.",
        "Unlock the rotor, turn it +1.32° to 2.67° on the Angle reading,"
        " lock it again, then press Continue.",
    ]
    assert window.readout_values["Angle"].text() == "2.70°"
    assert window.readout_names["Angle"].text() == "Angle, turn 0"
    assert "over 3 rotor angles" in window.status.text()
    assert window.progress.format() == "33 of 33 trials"


def test_a_bench_that_isnt_set_up_is_explained(
    qtbot: QtBot, tmp_path: Path
) -> None:
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    locked_only = MainWindow(controller, lambda speed, _: SimBench())
    qtbot.addWidget(locked_only)
    locked_only.select_test(BackEmfTest)
    locked_only.start_button.click()
    assert "needs the rig driven" in locked_only.status.text()
    assert locked_only.start_button.isEnabled()


def test_make_datasheet_writes_it_and_opens_it(
    qtbot: QtBot,
    window: MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Decision 009: the datasheet comes from the saved runs.
    opened: list[QUrl] = []
    monkeypatch.setattr(
        app, "QDesktopServices", SimpleNamespace(openUrl=opened.append)
    )
    window.datasheet_button.click()
    assert "no completed runs" in window.status.text()
    assert opened == []
    window.speed_box.setCurrentIndex(FASTEST)
    window.select_test(TorqueConstantTest)
    window.param_boxes["trials"].setValue(1)
    window.param_boxes["lock_angles"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    window.datasheet_button.click()
    path = tmp_path / DATASHEET_NAME
    # Decision 038. A one-test report has one labelled figure.
    report = path.with_suffix(".html")
    assert window.status.text() == f"Datasheet written to {report}"
    assert opened == [QUrl.fromLocalFile(str(report.resolve()))]
    html = report.read_text(encoding="utf-8")
    assert html.count("<figure>") == 1
    assert "Figure 1" in html
    assert "Torque constant" in html
    assert "plot.png" in html
    assert "Speed loop" not in html
    assert "Published, not measured" not in html
    assert "lock_angles" in html
    assert "@media print" in html
    text = path.read_text(encoding="utf-8")
    assert "| Torque constant, Kt |" in text
    assert "Published, not measured" not in text
    # Decision 038. Do not describe an unperformed second method.
    window.select_test(PhaseTest)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    window.datasheet_button.click()
    combined = report.read_text(encoding="utf-8")
    assert "Figure 2" in combined
    assert "Motor constant Km" in combined
    assert "shorted-drag test" not in combined


def test_the_inertia_test_starts_from_the_measured_kt(
    window: MainWindow,
) -> None:
    # Decision 030, audit F29: once a torque-constant run has completed
    # on this bench and motor, the tests that turn current into torque
    # start from its Kt, as the box can hold it.
    window.select_test(InertiaFrictionTest)
    # Decision 038. Default sources stay beside the form.
    assert "motor file" in window.source_note.text()
    assert window.param_boxes["kt_nm_a"].value() == 0.951  # published
    bench = SimBench()
    settings = replace(TorqueConstantTest.defaults(), trials=1, lock_angles=1)
    result, _ = record_run(
        TorqueConstantTest(settings),
        bench.rig(),
        window.controller.root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    window.select_test(TorqueConstantTest)  # the form is built anew
    window.select_test(InertiaFrictionTest)
    measured = round(result.kt_nm_a, 4)  # Kt at one lock angle: 0.9319
    assert measured != 0.951
    assert window.param_boxes["kt_nm_a"].value() == measured
    folder = next(window.controller.root.glob("*_torque_constant"))
    assert folder.name in window.source_note.text()


@pytest.mark.parametrize("bad_kt", [-0.951, 50.0])
def test_bad_saved_kt_does_not_crash_selecting_a_test(
    window: MainWindow, bad_kt: float
) -> None:
    # Audit F79: a reversed or out-of-range saved torque_constant Kt
    # falls back to the motor file's published Kt rather than crashing
    # test selection.
    bench = SimBench()
    settings = replace(TorqueConstantTest.defaults(), trials=1, lock_angles=1)
    _, folder = record_run(
        TorqueConstantTest(settings),
        bench.rig(),
        window.controller.root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
    )
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    summary["kt_nm_a"] = bad_kt
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    for test_type in (InertiaFrictionTest, LockedRigCheck):
        window.select_test(test_type)
        assert window.param_boxes["kt_nm_a"].value() == 0.951


def test_stop_button_reports_when_disable_fails(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F75: MainWindow._stop() catches a failing drive.disable()
    # and reports the failure in the status bar.
    def failing_stop(reason: str = "STOP pressed") -> None:
        raise OSError("CAN TX timeout")

    monkeypatch.setattr(window.controller, "stop", failing_stop)
    window.stop_button.click()
    assert "CAN TX timeout" in window.status.text()
    assert window.status.styleSheet() == ERROR_STYLE


@pytest.mark.parametrize("bad_angle", [math.nan, math.inf, -math.inf])
def test_non_finite_angle_reading_does_not_freeze_window_controls(
    qtbot: QtBot, tmp_path: Path, bad_angle: float
) -> None:
    # Audit F82: a NaN or ±inf angle_rad in DriveState must not crash
    # MainWindow._tick() or leave controls disabled once the run ends.
    def make_bad_bench(
        speed: float | None, configuration: Configuration
    ) -> Bench:
        bench = SimBench(configuration=configuration, speed=speed)
        orig = bench.drive.read_state

        def bad_read() -> DriveState:
            return replace(orig(), angle_rad=bad_angle)

        bench.drive.read_state = bad_read  # type: ignore[method-assign]
        return bench

    win = MainWindow(
        RunController(tmp_path, BOTWHEEL_LIMITS),
        make_bad_bench,
        BOTWHEEL,
        rig_info=SimBench().describe(),
    )
    qtbot.addWidget(win)
    win.select_test(LockedRigCheck)
    win.speed_box.setCurrentIndex(FASTEST)
    win.start_button.click()
    qtbot.waitUntil(lambda: not win.controller.running, timeout=15_000)
    win._tick()
    assert win.start_button.isEnabled()
    assert win.test_box.isEnabled()
    assert win.readout_names["Angle"].text() == "Angle"


def test_newer_format_run_folder_does_not_crash_window_launch(
    qtbot: QtBot, tmp_path: Path
) -> None:
    # Audit F83: a format=3 run folder in runs/ must not crash
    # MainWindow.__init__(); the window opens with a populated form and
    # shows the error in the status bar.
    future = tmp_path / "2026-12-12_100000_torque_constant"
    future.mkdir()
    (future / "run.json").write_text(
        json.dumps(
            {
                "format": RUN_FORMAT + 1,
                "test": "torque_constant",
                "started": "2026-12-12T10:00:00+00:00",
                "outcome": "completed",
            }
        ),
        encoding="utf-8",
    )
    (future / "summary.json").write_text("{}", encoding="utf-8")
    win = MainWindow(
        RunController(tmp_path, BOTWHEEL_LIMITS),
        lambda speed, configuration: SimBench(
            configuration=configuration, speed=speed
        ),
        BOTWHEEL,
        rig_info=SimBench().describe(),
    )
    qtbot.addWidget(win)
    assert win.form.rowCount() > 0
    assert f"format {RUN_FORMAT + 1}" in win.status.text()
    assert win.status.styleSheet() == ERROR_STYLE


def test_out_of_range_motor_values_fall_back_without_blanking_form(
    qtbot: QtBot, tmp_path: Path
) -> None:
    # Audit F83: if a motor file's value falls outside a test's Param
    # bounds, _show_test() falls back cleanly instead of leaving an
    # empty form.
    huge_poles = replace(
        BOTWHEEL, values=replace(BOTWHEEL.values, pole_pairs=99)
    )
    win = MainWindow(
        RunController(tmp_path, BOTWHEEL_LIMITS),
        lambda speed, configuration: SimBench(
            configuration=configuration, speed=speed
        ),
        huge_poles,
        rig_info=SimBench().describe(),
    )
    win.select_test(TorqueConstantTest)
    qtbot.addWidget(win)
    assert win.form.rowCount() > 0
    assert win.status.styleSheet() == ERROR_STYLE


def test_controls_stay_locked_until_finished_and_idle_tick_keeps_plot_empty(
    qtbot: QtBot, window: MainWindow
) -> None:
    # Audit F84: (1) controls remain locked until Finished/Stopped is
    # processed so switching tests cannot crash _add_point() with
    # KeyError on unread TrialRows; (2) idle _tick() after switching
    # tests does not append stale latest_reading() to the cleared trace.
    window.poll_timer.stop()
    window.select_test(LockedRigCheck)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(lambda: not window.controller.running, timeout=15_000)
    # Worker exited, but _tick() has NOT polled Finished yet.
    window._update_controls()
    assert not window.test_box.isEnabled()
    assert not window.start_button.isEnabled()

    # Now poll Finished cleanly; controls unlock.
    window._tick()
    assert window.test_box.isEnabled()
    assert window.start_button.isEnabled()

    # Switch to BackEmfTest (clears _trace); an idle _tick() must not
    # plot LockedRigCheck's final reading onto BackEmfTest's empty plot.
    window.select_test(BackEmfTest)
    assert window._trace.arrays()[0].size == 0
    window._tick()
    assert window._trace.arrays()[0].size == 0


def test_select_test_does_not_build_a_bench_and_hardware_hides_speed(
    qtbot: QtBot, tmp_path: Path
) -> None:
    # Audit F85: selecting tests must not call make_bench(), and a
    # non-simulator bench hides the Simulation speed row.
    calls: list[Configuration] = []

    def counting_bench(
        speed: float | None, configuration: Configuration
    ) -> Bench:
        calls.append(configuration)
        return SimBench(configuration=configuration, speed=speed)

    win = MainWindow(
        RunController(tmp_path, BOTWHEEL_LIMITS),
        counting_bench,
        BOTWHEEL,
        rig_info={"type": "rig", "motor": "test"},
    )
    qtbot.addWidget(win)
    win.select_test(BackEmfTest)
    win.select_test(InertiaFrictionTest)
    win.select_test(LockedRigCheck)
    assert calls == []
    assert win.speed_box.isHidden()
    assert win.speed_label.isHidden()


def test_main_accepts_non_botwheel_motor_for_non_simulator_bench_factory(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F85: app.main() accepts non-BotWheel --motor files when a
    # non-simulator bench_factory is supplied, and hides speed_box.
    other_motor_text = BOTWHEEL_FILE.read_text(encoding="utf-8").replace(
        'name = "ODrive BotWheel"', 'name = "Custom Actuator"', 1
    )
    motor_path = tmp_path / "custom.toml"
    motor_path.write_text(other_motor_text, encoding="utf-8")
    rig_path = tmp_path / "rig.toml"
    rig_path.write_text(
        SIMULATED_FILE.read_text(encoding="utf-8"), encoding="utf-8"
    )

    shown: list[MainWindow] = []
    orig_show = MainWindow.show

    def capture_show(self: MainWindow) -> None:
        shown.append(self)
        orig_show(self)

    monkeypatch.setattr(MainWindow, "show", capture_show)
    qt_app = QApplication.instance()
    assert qt_app is not None
    monkeypatch.setattr(qt_app, "exec", lambda: 0)

    def hw_factory(
        rig_file: Any, motor: Any
    ) -> tuple[app.BenchFactory, dict[str, object]]:
        return (
            lambda speed, configuration: SimBench(
                configuration=configuration, speed=speed
            ),
            {"type": "rig", "motor": motor.name},
        )

    code = app.main(
        ["--motor", str(motor_path), "--rig", str(rig_path)],
        bench_factory=hw_factory,
    )
    assert code == 0
    assert len(shown) == 1
    win = shown[0]
    qtbot.addWidget(win)
    assert win._motor.name == "Custom Actuator"
    assert win.speed_box.isHidden()


def test_main_opens_the_simulator_by_default(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F90: without --motor or --rig, the window runs the simulated
    # BotWheel on the simulated rig, each run on its own SimBench.
    shown: list[MainWindow] = []
    monkeypatch.setattr(MainWindow, "show", lambda self: shown.append(self))
    qt_app = QApplication.instance()
    assert qt_app is not None
    monkeypatch.setattr(qt_app, "exec", lambda: 0)
    assert app.main([]) == 0
    (win,) = shown
    qtbot.addWidget(win)
    assert win._motor.name == "ODrive BotWheel"
    bench = win._make_bench(2.0, Configuration.FREE)
    assert isinstance(bench, SimBench)
    assert not win.speed_box.isHidden()


@pytest.mark.parametrize("option", ["--rig", "--motor"])
def test_main_explains_a_file_it_cannot_use_and_exits_with_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    option: str,
) -> None:
    # Audit F90: a broken rig file, or a motor the simulator does not
    # model, is refused before any window opens.
    monkeypatch.setattr(
        MainWindow, "show", lambda self: pytest.fail("no window expected")
    )
    if option == "--rig":
        path = tmp_path / "rig.toml"
        path.write_text("[cradle\n", encoding="utf-8")
    else:
        path = tmp_path / "custom.toml"
        path.write_text(
            BOTWHEEL_FILE.read_text(encoding="utf-8").replace(
                'name = "ODrive BotWheel"', 'name = "Custom Actuator"', 1
            ),
            encoding="utf-8",
        )
    assert app.main([option, str(path)]) == 1
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize(
    "window", ["#ffffff", "#f0f0f0", "#2b2b2b", "#1e1e1e"]
)
def test_error_text_keeps_its_contrast_on_light_and_dark_windows(
    window: str,
) -> None:
    # Audit F36: WCAG 2.2, 1.4.3 asks 4.5:1. The red has 2.5:1 on a
    # dark grey window, so a dark window gets a light red instead.
    assert contrast("#ffffff", "#000000") == pytest.approx(21.0)
    style = error_style(window)
    colour = style.removeprefix("color: ").removesuffix(";")
    assert contrast(colour, window) >= MIN_CONTRAST
    assert colour == (RED if window in ("#ffffff", "#f0f0f0") else LIGHT_RED)


def test_last_readings_and_reset_on_selection(
    window: MainWindow, qtbot: QtBot
) -> None:
    # Audit F105. Keep the last folder and distinguish idle readings.
    window.select_test(LockedRigCheck)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(lambda: window.start_button.isEnabled(), timeout=15000)
    assert box_at(window, 0, 1).title() == "Last readings"
    assert window.folder_button.text() == "Open last run"
    window.select_test(PhaseTest)
    assert window.status.text() == ""
    assert window.progress.value() < window.progress.minimum()
    assert window.folder_button.isEnabled()
    window.speed_box.setCurrentIndex(REAL_TIME)
    window.start_button.click()
    assert box_at(window, 0, 1).title() == "Live readings"
    assert all(v.text() == NO_READING for v in window.readout_values.values())
    window.stop_button.click()


def test_dialogs_clear_the_run_controls(
    window: MainWindow, qtbot: QtBot
) -> None:
    # Audit F106. Exercise the smaller placement on a full-width window.
    window.showMaximized()
    qtbot.wait(100)
    for button, dialog in (
        (window.guide_button, window.guide_window),
        (window.signals_button, window.signals_window),
    ):
        dialog.move(window.start_button.mapToGlobal(QPoint(0, 0)))
        button.click()
        qtbot.wait(100)
        for control in (
            window.start_button,
            window.continue_button,
            window.stop_button,
        ):
            rect = control.rect()
            rect.moveTopLeft(control.mapToGlobal(QPoint(0, 0)))
            assert not dialog.frameGeometry().intersects(rect)
        dialog.close()


def test_frequency_plot_restarts_with_the_band(window: MainWindow) -> None:
    # Audit F107. A linear range must not become exponents.
    window.select_test(TorqueConstantTest)
    window.live_plot.setXRange(-220, 170, padding=0)
    window.select_test(SpeedLoopTest)
    bounds = window.live_plot.viewRange()[0]
    assert bounds == pytest.approx(
        [
            math.log10(window.param_boxes[key].value())
            for key in ("low_hz", "high_hz")
        ]
    )
    axis = window.live_plot.getAxis("bottom")
    labels = axis.tickStrings([math.log10(v) for v in range(1, 11)], 1, 0.1)
    assert [i + 1 for i, label in enumerate(labels) if label] == [1, 2, 5, 10]
    window.select_test(TorqueConstantTest)
    assert window.live_plot.viewRange()[0] == pytest.approx([0, 1])


def test_form_applies_motor_and_absorber_limits(window: MainWindow) -> None:
    # Audit F108. Both the box and its label must show the active bound.
    for test, field, cap, reason in (
        (PhaseTest, "current_a", 5.0, "continuous"),
        (LoadedSpeedLoopTest, "load_nm", 2.39, "absorber"),
    ):
        window.select_test(test)
        box = window.param_boxes[field]
        assert box.maximum() == cap
        assert reason in box.toolTip().lower()
        label = window.form.labelForField(box)
        assert isinstance(label, QLabel)
        assert f"to {cap:g}" in label.text()


def test_unit_selection_follows_the_run(
    window: MainWindow, qtbot: QtBot
) -> None:
    # Decision 035. The unit stays visible and fixed through the run.
    window.select_unit("BW-01", "Left")
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    assert not window.motor_button.isEnabled()
    assert not window.unit_box.isEnabled()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    info = json.loads(
        next(window.controller.root.glob("*/run.json")).read_text(
            encoding="utf-8"
        )
    )
    assert info["unit"] == {"id": "BW-01", "label": "Left"}
    assert info["motor_file"]["sha256"] == BOTWHEEL.sha256
    assert "Left" in window.unit_box.currentText()
    with pytest.raises(ValueError, match="unit ID"):
        window.select_unit("../out", "")
    with pytest.raises(ValueError, match="existing unit ID BW-01"):
        window.select_unit("bw-01")
    assert window.controller.unit == "BW-01"
    window.select_unit("BW-02")
    window._tick()
    assert not window.folder_button.isEnabled()
    assert window.controller.signals is None
    assert all(v.text() == NO_READING for v in window.readout_values.values())


def test_conflicting_unit_archives_remain_reviewable(
    qtbot: QtBot, tmp_path: Path
) -> None:
    # Decision 035. A stale session must never choose between aliases.
    paths = []
    for i, name in enumerate(("BW-01", "bw-01")):
        folder = tmp_path / str(i)
        folder.mkdir()
        info = {
            "started": "2026-12-15T10:00:00+00:00",
            "test": "phase",
            "unit": {"id": name},
            "settings": PhaseTest().settings_dict(),
            "outcome": "stopped",
        }
        (folder / "run.json").write_text(json.dumps(info), encoding="utf-8")
        paths.append(folder)
    settings = app.session_settings(tmp_path / "test.ini")
    settings.setValue("unit", "BW-01")
    window = MainWindow(
        RunController(tmp_path, BOTWHEEL.limits),
        lambda speed, config: SimBench(configuration=config, speed=speed),
        session=settings,
    )
    qtbot.addWidget(window)
    assert window.controller.unit == "unassigned"
    assert window.unit_box.count() == 1
    assert "Separate the archives" in window.status.text()
    for folder in paths:
        window.open_run(folder)
        assert window.folder_button.isEnabled()
        assert "Separate the archives" in window.readiness.text()
        assert not window.start_button.isEnabled()
        assert not window.datasheet_button.isEnabled()
    window.select_unit("BW-02")
    assert window.start_button.isEnabled()
    assert window.datasheet_button.isEnabled()


def test_change_motor_file_while_idle(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 035. A new file clears the previous unit.
    file = tmp_path / "other.toml"
    file.write_text(
        BOTWHEEL_FILE.read_text(encoding="utf-8") + "\n# change\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_: (str(file), "")
    )
    window.select_unit("BW-02")
    window.motor_button.click()
    assert window.controller.unit == "unassigned"
    assert window._motor.sha256 != BOTWHEEL.sha256


def test_review_and_repeat(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    # Decision 036. Review must never energize a drive.
    bench = SimBench(seed=17)
    _, folder = record_run(
        LockedRigCheck(),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL.limits,
        motor=BOTWHEEL,
        rig_file=SIMULATED_RIG,
    )
    assert (folder / "motor.toml").read_text(
        encoding="utf-8"
    ) == BOTWHEEL_FILE.read_text(encoding="utf-8")
    rig = folder / "rig.toml"
    assert rig.read_text(encoding="utf-8") == SIMULATED_FILE.read_text(
        encoding="utf-8"
    )
    rig.write_text("# changed", encoding="utf-8")
    window.open_run(folder)
    assert window.chosen_test() is LockedRigCheck
    assert window.start_button.text() == "Run again"
    assert "rig.toml" in window.saved_note.text()
    assert folder.name in window.saved_note.text()
    assert not window.controller.running
    assert all(v.text() == NO_READING for v in window.readout_values.values())
    assert not window.saved_plot.pixmap().isNull()
    # Decision 038. Open the original plot without starting a run.
    window.enlarge_button.click()
    assert window.plot_window.isVisible()
    assert not window.controller.running
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    assert len(list(tmp_path.glob("*/run.json"))) == 2
    # Decision 036. A previous live run must stay out of review.
    assert window.readout_values["Current"].text() != NO_READING
    window.open_run(folder)
    window._tick()
    assert window.readings.title() == "Saved run"
    assert all(v.text() == NO_READING for v in window.readout_values.values())
    assert window.readout_names["Angle"].text() == "Angle"
    window.show_signals()
    assert window.signals_window.bench.text() == NO_RUN


def test_repeat_uses_archive_but_session_keeps_only_edits(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 036. A repeat uses the archived seed and settings.
    # Only operator edits may override defaults after a restart.
    monkeypatch.chdir(tmp_path)
    shown: list[MainWindow] = []
    monkeypatch.setattr(MainWindow, "show", lambda self: shown.append(self))
    qt_app = QApplication.instance()
    assert qt_app is not None
    monkeypatch.setattr(qt_app, "exec", lambda: 0)
    bench = SimBench(seed=17)
    _, folder = record_run(
        LockedRigCheck(replace(LockedRigCheck.defaults(), kt_nm_a=0.82)),
        bench.rig(),
        tmp_path / "runs",
        rig_info=bench.describe(),
        limits=BOTWHEEL.limits,
        motor=BOTWHEEL,
        rig_file=SIMULATED_RIG,
    )
    assert app.main([]) == 0
    window = shown[-1]
    qtbot.addWidget(window)
    assert isinstance(window.param_boxes["current_a"], QDoubleSpinBox)
    window.param_boxes["current_a"].setValue(0.8)
    window.open_run(folder)
    assert window.param_boxes["current_a"].value() == 1.0
    assert window.param_boxes["kt_nm_a"].value() == 0.82
    assert isinstance(window.param_boxes["record_s"], QDoubleSpinBox)
    window.param_boxes["record_s"].setValue(0.9)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    repeat = next(
        p for p in tmp_path.glob("runs/*/run.json") if p.parent != folder
    )
    info = json.loads(repeat.read_text(encoding="utf-8"))
    assert info["rig"]["seed"] == 17
    assert info["settings"]["kt_nm_a"] == 0.82
    assert info["settings"]["current_a"] == 1.0
    window.close()
    assert app.main([]) == 0
    restored = shown[-1]
    qtbot.addWidget(restored)
    assert restored.param_boxes["current_a"].value() == 0.8
    assert restored.param_boxes["record_s"].value() == 0.9
    assert restored.param_boxes["kt_nm_a"].value() == BOTWHEEL.values.kt_nm_a


def test_session_and_reset(qtbot: QtBot, tmp_path: Path) -> None:
    # Decision 036. Restore explicit edits, never a running state.
    def make() -> MainWindow:
        w = MainWindow(
            RunController(tmp_path, BOTWHEEL.limits),
            lambda speed, config: SimBench(configuration=config, speed=speed),
            session=app.session_settings(tmp_path / "test.ini"),
        )
        qtbot.addWidget(w)
        w.show()
        return w

    w = make()
    w.select_unit("BW-01", "Left")
    w.select_test(TorqueConstantTest)
    w.param_boxes["trials"].setValue(2)
    w.select_test(LockedRigCheck)
    assert isinstance(w.param_boxes["current_a"], QDoubleSpinBox)
    w.param_boxes["current_a"].setValue(0.8)
    w.close()
    restored = make()
    assert restored.controller.unit == "BW-01"
    assert restored.param_boxes["current_a"].value() == 0.8
    restored.select_test(TorqueConstantTest)
    assert restored.param_boxes["trials"].value() == 2
    restored.reset_button.click()
    assert restored.param_boxes["trials"].value() == 5
    restored.close()


def test_fresh_bypasses_settings(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 036. A fresh launch leaves even a broken INI untouched.
    path = tmp_path / "session.ini"
    path.write_bytes(b"[General]\nunit=old\n")
    shown: list[MainWindow] = []
    monkeypatch.setattr(MainWindow, "show", lambda self: shown.append(self))
    qt_app = QApplication.instance()
    assert qt_app is not None
    monkeypatch.setattr(qt_app, "exec", lambda: 0)
    assert app.main(["--fresh"]) == 0
    qtbot.addWidget(shown[0])
    assert shown[0].session is None
    assert shown[0].controller.unit == "unassigned"
    shown[0].close()
    assert path.read_bytes() == b"[General]\nunit=old\n"


def test_legacy_folder_can_be_reviewed(window: MainWindow) -> None:
    # Decision 036. The old folders have no TOML archive.
    root = Path(__file__).parents[1] / "data" / "runs-0.25.0"
    folder = next(root.glob("*_torque_constant"))
    window.open_run(folder)
    assert window.chosen_test() is TorqueConstantTest
    assert "unavailable" in window.saved_note.text()
    assert "kt_nm_a" in window.saved_result.toPlainText()
    # Decision 038. Read the estimate and unit before raw field names.
    assert "N·m/A" in window.saved_result.toPlainText().split("kt_nm_a")[0]
    assert window.controller.unit == "unassigned"
    window.reset_button.click()
    assert window.start_button.text() == "Start"
    assert not window.saved_note.isVisible()


def test_restored_limits_and_explicit_files(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 036. Explicit paths win and values never clamp silently.
    ini = tmp_path / "local.ini"
    settings = app.session_settings(ini)
    settings.setValue("motor", "missing.toml")
    settings.setValue("rig", "missing.toml")
    settings.setValue(
        "edits", json.dumps({"rig_check_locked": {"current_a": 1000}})
    )
    settings.sync()
    shown: list[MainWindow] = []
    monkeypatch.setattr(MainWindow, "show", lambda self: shown.append(self))
    qt_app = QApplication.instance()
    assert qt_app is not None
    monkeypatch.setattr(qt_app, "exec", lambda: 0)
    motor = tmp_path / "test.toml"
    motor.write_text(
        BOTWHEEL_FILE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert (
        app.main(
            ["--motor", str(motor), "--rig", str(SIMULATED_FILE)],
            session_path=ini,
        )
        == 0
    )
    w = shown[0]
    qtbot.addWidget(w)
    assert w.motor_path == motor
    assert w.param_boxes["current_a"].value() == 1
    assert "current_a" in w.status.text()


def test_status_tracks_attempts_and_unit(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    # Decision 037. Count only successful checks on this unit.
    assert "0/3" in window.setup_box.currentText()
    assert "Not run" in window.test_box.currentData(
        Qt.ItemDataRole.ToolTipRole
    )
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    assert "1/3" in window.setup_box.currentText()
    folder = next(tmp_path.glob("*_rig_check_locked"))
    tooltip = window.test_box.currentData(Qt.ItemDataRole.ToolTipRole)
    assert "Complete" in tooltip
    assert folder.name in tooltip
    # Decision 037. An unreadable archive must clear the previous ID.
    path = folder / "run.json"
    original = path.read_bytes()
    path.write_text(json.dumps({"format": RUN_FORMAT + 1}), encoding="utf-8")
    window.select_unit("BW-01")
    assert "?/3" in window.setup_box.currentText()
    assert window.test_box.toolTip() == "Unavailable"
    assert "Readiness unavailable" in window.readiness.text()
    path.write_bytes(original)
    window.select_test(LockedRigCheck)
    assert not window.readiness.toolTip()
    assert "0/3" in window.setup_box.currentText()
    summary = folder / "summary.json"
    summary.write_text('{"failed": 1}', encoding="utf-8")
    window.open_run(folder)
    assert "Failed" in window.test_box.currentData(Qt.ItemDataRole.ToolTipRole)
    assert "0/3" in window.setup_box.currentText()
    window.reset_button.click()
    window.speed_box.setCurrentIndex(REAL_TIME)
    window.start_button.click()
    window.stop_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    assert "Stopped" in window.test_box.currentData(
        Qt.ItemDataRole.ToolTipRole
    )
    # Decision 037. Only readable results can establish completion.
    window.select_test(PhaseTest)
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    assert window.test_box.toolTip().startswith("Complete")
    result = next(tmp_path.glob("*_phase/summary.json"))
    for bad in (
        '{"phase_resistance_ohm": 0.8}',
        '{"phase_inductance_mh": null}',
    ):
        result.write_text(bad, encoding="utf-8")
        window.open_run(result.parent)
        assert window.test_box.toolTip().startswith("Needs review")
    result.write_text("null", encoding="utf-8")
    window.select_test(PhaseTest)
    assert window.test_box.toolTip() == "Not run"


@pytest.mark.parametrize(
    ("field", "value", "state"),
    [
        ("clock_wait_s", None, "Needs review"),
        ("clock_wait_s", 0.01, "Needs review"),
        ("failed", 1, "Failed"),
    ],
)
def test_unreliable_rig_verdicts_show_original_record(
    window: MainWindow,
    qtbot: QtBot,
    field: str,
    value: float | None,
    state: str,
) -> None:
    # Decision 038. Never substitute new bands for historical evidence.
    window.speed_box.setCurrentIndex(FASTEST)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    path = next(window.controller.root.glob("*/summary.json"))
    data = json.loads(path.read_text(encoding="utf-8"))
    data[field] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    window.open_run(path.parent)
    assert window.test_box.toolTip().startswith(state)
    assert "0/3" in window.setup_box.currentText()
    assert not window.check_table.isVisible()
    assert window.saved_result.isVisible()
    assert f"{field} = {value}" in window.saved_result.toPlainText()
    assert "recorded fields" in window.saved_note.text()


def test_missing_correction_warns_and_marks_review(
    window: MainWindow, tmp_path: Path
) -> None:
    # Decision 037. Readiness warns and leaves Start available.
    window.select_test(TorqueConstantTest)
    assert "uncorrected" in window.readiness.text()
    assert "Locked" in window.readiness.text()
    assert window.start_button.isEnabled()
    bench = SimBench()
    settings = replace(TorqueConstantTest.defaults(), trials=1, lock_angles=1)
    _, folder = record_run(
        TorqueConstantTest(settings),
        bench.rig(),
        tmp_path,
        rig_info=bench.describe(),
        limits=BOTWHEEL.limits,
        motor=BOTWHEEL,
    )
    window.open_run(folder)
    assert "Needs review" in window.test_box.currentData(
        Qt.ItemDataRole.ToolTipRole
    )
    window.select_test(InertiaFrictionTest)
    assert "Measured" in window.readiness.text()
    window.select_unit("BW-02")
    assert "motor file" in window.readiness.text()
    window.select_test(CoggingTest)
    assert "Driven" in window.readiness.text()
    assert "uncorrected" in window.readiness.text()


def test_readiness_uses_current_calibration_and_rig(
    window: MainWindow, tmp_path: Path
) -> None:
    # Decision 037. Changing rig invalidates the check. Calibration
    # belongs to the cradle and may come from a different unit.
    import shutil

    root = Path(__file__).parents[1] / "data" / "runs-0.25.0"
    for test in ("calibration", "rig_check_locked"):
        old = next(root.glob(f"*_{test}"))
        folder = shutil.copytree(old, tmp_path / old.name)
        path = folder / "run.json"
        info = json.loads(path.read_text(encoding="utf-8"))
        info["rig"] = SimBench().describe()
        if test == "calibration":
            info.pop("rig_file", None)
            info["unit"] = {"id": "Other", "label": ""}
        path.write_text(json.dumps(info), encoding="utf-8")
    window.select_test(TorqueConstantTest)
    assert "correction available" in window.readiness.text()
    assert "needs review" in window.readiness.text()


def test_check_table_is_live_and_reopens(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    # Decision 038. Clock and cradle rows arrive before both holds.
    window.start_button.click()
    table = window.check_table
    qtbot.waitUntil(lambda: table.rowCount() >= 1, timeout=8000)
    assert window.controller.running
    window.stop_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    window.speed_box.setCurrentIndex(FASTEST)
    for test in (DrivenRigCheck, LockedRigCheck):
        count = 13 if test is DrivenRigCheck else 11
        window.select_test(test)
        window.start_button.click()
        qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
        assert table.rowCount() == count
        rows = [[cell(window, i, j) for j in range(4)] for i in range(count)]
        assert all(row[1] and row[2] and row[3] == "Pass" for row in rows)
        folder = next(
            p.parent for p in tmp_path.glob(f"*_{test.name}*/summary.json")
        )
        window.open_run(folder)
        assert rows == [
            [cell(window, i, j) for j in range(4)] for i in range(count)
        ]


def test_form_fits_at_default_width(window: MainWindow, qtbot: QtBot) -> None:
    # Decision 038. The whole form is accessible by vertical scroll.
    for test in TESTS:
        window.select_test(test)
        qtbot.wait(25)
        assert window.settings_scroll.horizontalScrollBar().maximum() == 0
        for box in window.param_boxes.values():
            assert box.width() >= box.minimumSizeHint().width()


def test_keyboard_and_contrast_in_the_refined_window(
    window: MainWindow, qtbot: QtBot
) -> None:
    # Decision 038. A keyboard path connects the form to the actions.
    assert contrast("#075e68", "#ffffff") >= MIN_CONTRAST
    assert contrast("#8ddcdc", "#2b2b2b") >= MIN_CONTRAST
    assert contrast("#374955", "#f3f3f3") >= MIN_CONTRAST
    assert contrast("#d7dfe6", "#303437") >= MIN_CONTRAST
    assert contrast("#374955", "#e8eef2") >= MIN_CONTRAST
    window.resize(1024, 700)
    assert window.width() == 1024
    assert window.motor_button.width() >= 140
    assert window.unit_box.width() < window.motor_button.width()
    assert window.method_label.contentsMargins().top() >= 8
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    # Decision 038. Launch at the test, with room before its notes.
    assert window.test_box.hasFocus()
    assert not window.motor_button.hasFocus()
    assert window.settings_divider.isVisible()
    assert window.settings_divider.y() >= (
        window.settings_scroll.geometry().bottom() + 7
    )
    QTest.keyClick(window.test_box, Qt.Key.Key_Tab)
    assert window.guide_button.hasFocus()
    QTest.keyClick(window.guide_button, Qt.Key.Key_Tab)
    first = next(iter(window.param_boxes.values()))
    assert first.hasFocus()
    assert first.accessibleName()
    assert window.stop_button.isVisible()


def test_legacy_checks_have_verdicts(window: MainWindow) -> None:
    # Decision 038. Reconstruct the bands without an archive.
    root = Path(__file__).parents[1] / "data" / "runs-0.25.0"
    for test in (LockedRigCheck, DrivenRigCheck):
        count = 10 if test is LockedRigCheck else 13
        window.open_run(next(root.glob(f"*_{test.name}")))
        assert window.check_table.rowCount() == count


def cell(window: MainWindow, row: int, column: int) -> str:
    """Return a populated rig-check cell."""
    item = window.check_table.item(row, column)
    assert item is not None
    return item.text()


def test_guide_navigation_and_signals_detail(window: MainWindow) -> None:
    # Decision 038. Search the page and read unabridged signals.
    window.guide_button.click()
    guide = window.guide_window
    guide.search.setText("cradle")
    assert guide.shown == "Rig check, locked"
    assert guide.match_count.text().startswith("1 of ")
    start = guide.text.textCursor().position()
    QTest.keyClick(guide.search, Qt.Key.Key_Return)
    assert guide.text.textCursor().position() > start
    guide.previous_match.click()
    assert guide.text.textCursor().position() == start
    guide.search.setText("absent phrase")
    assert guide.match_count.text() == "No matches"
    assert not guide.next_match.isEnabled()
    window.guide_button.click()
    assert not guide.search.text()
    assert guide.shown == window.chosen_test().title
    window.signals_button.click()
    signals = window.signals_window
    assert signals.details.rowCount() == len(DEVICES)
    assert "Operator panel" in signals.svg
    device = signals.details.item(0, 0)
    assert device
    assert device.text() == DEVICES[0].name


def test_prepare_a_motor_file_without_changing_the_simulation(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 038. Never inherit a BotWheel limit or overwrite a file.
    out = tmp_path / "sample.toml"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_: (str(out), "")
    )
    window.new_motor.trigger()
    form = window.motor_editor
    assert all(not entry.text() for entry in form.fields.values())
    form.save.click()
    assert not out.exists()
    assert form.error.text()
    for key, entry in form.fields.items():
        entry.setText(
            {
                "name": "Another model",
                "source": 'Lab "A"',
                "continuous_current_a": "2",
                "peak_current_a": "6",
                "min_bus_v": "30",
                "max_bus_v": "40",
                "max_temp_c": "80",
                "encoder_counts": "256",
            }.get(key, "1")
        )
    form.direct.setChecked(True)
    form.save.click()
    assert load_motor(out).name == "Another model"
    assert window._motor == BOTWHEEL
    assert "simulator" in window.status.text()
    assert window.isVisible()


def test_report_requires_the_selected_rig(
    window: MainWindow,
    tmp_path: Path,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Decision 038. A different rig file cannot supply a result.
    monkeypatch.setattr(
        app, "QDesktopServices", SimpleNamespace(openUrl=lambda *_: None)
    )
    window.controller._rig_file = SIMULATED_RIG
    window.select_test(TorqueConstantTest)
    window.speed_box.setCurrentIndex(FASTEST)
    window.param_boxes["lock_angles"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(window.start_button.isEnabled, timeout=15000)
    file = next(tmp_path.glob("*/run.json"))
    meta = json.loads(file.read_text(encoding="utf-8"))
    meta["rig_file"]["sha256"] = "different"
    file.write_text(json.dumps(meta), encoding="utf-8")
    window.datasheet_button.click()
    assert "no completed runs" in window.status.text()
    assert not (tmp_path / DATASHEET_NAME).exists()
