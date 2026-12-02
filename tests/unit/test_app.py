"""Smoke tests for the window, with pytest-qt (decision 004).

The controller's own tests cover running and stopping; these check
that the window is wired to it. Each opens the real window on the
simulated bench.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QUrl
from pytestqt.qtbot import QtBot

from motorbench import app
from motorbench.app import NO_READING, SPEEDS, MainWindow
from motorbench.back_emf import BackEmfTest
from motorbench.controller import TESTS, RunController
from motorbench.datasheet import BOTWHEEL_PUBLISHED, DATASHEET_NAME
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import SimBench
from motorbench.torque_constant import TorqueConstantTest

REAL_TIME = 0
FASTEST = len(SPEEDS) - 1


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
        BOTWHEEL_PUBLISHED,
    )
    qtbot.addWidget(window)  # closed after the test, which stops a run
    window.show()
    return window


def test_form_is_built_from_the_tests_parameters(window: MainWindow) -> None:
    # Lecture 19, slide 17: the GUI adapts to what the model declares.
    for row in TorqueConstantTest.params():
        box = window.param_boxes[row.name]
        assert box.minimum() == row.param.low
        assert box.maximum() == row.param.high
        assert box.value() == row.value


def test_start_runs_a_test_and_shows_its_result(
    qtbot: QtBot, window: MainWindow
) -> None:
    window.speed_box.setCurrentIndex(FASTEST)
    window.param_boxes["trials"].setValue(1)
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
    window.close()
    assert not window.controller.running


def test_each_test_is_offered_with_its_own_form(window: MainWindow) -> None:
    # Lecture 19, slide 18: adding a test is one line in TESTS.
    box = window.test_box
    titles = [box.itemText(i) for i in range(box.count())]
    assert titles == [test.title for test in TESTS]
    box.setCurrentIndex(TESTS.index(BackEmfTest))
    assert set(window.param_boxes) == {r.name for r in BackEmfTest.params()}


def test_back_emf_runs_on_a_bench_built_for_it(
    qtbot: QtBot, window: MainWindow
) -> None:
    # The window builds the bench in the configuration the test needs
    # (decision 007): driven, with the absorber.
    window.test_box.setCurrentIndex(TESTS.index(BackEmfTest))
    window.speed_box.setCurrentIndex(FASTEST)
    window.param_boxes["trials"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("ke = "), timeout=30_000
    )
    assert len(window.live_points[0]) == 16  # 8 speeds, both ways
    assert window.readout_values["Speed"].text() != NO_READING


def test_a_bench_that_isnt_set_up_is_explained(
    qtbot: QtBot, tmp_path: Path
) -> None:
    controller = RunController(
        tmp_path, BOTWHEEL_LIMITS, absorber_limits=ABSORBER_LIMITS
    )
    locked_only = MainWindow(controller, lambda speed, _: SimBench())
    qtbot.addWidget(locked_only)
    locked_only.test_box.setCurrentIndex(TESTS.index(BackEmfTest))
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
    window.param_boxes["trials"].setValue(1)
    window.start_button.click()
    qtbot.waitUntil(
        lambda: window.status.text().startswith("Kt = "), timeout=15_000
    )
    window.datasheet_button.click()
    path = tmp_path / DATASHEET_NAME
    assert window.status.text() == f"Datasheet written to {path}"
    assert opened == [QUrl.fromLocalFile(str(path.resolve()))]
    text = path.read_text(encoding="utf-8")
    assert "| Torque constant, Kt |" in text
