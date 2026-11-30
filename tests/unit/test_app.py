"""Smoke tests for the window, with pytest-qt (decision 004).

The controller's own tests cover running and stopping; these check
that the window is wired to it. Each opens the real window on the
simulated bench.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from motorbench.app import NO_READING, SPEEDS, MainWindow
from motorbench.controller import RunController
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench
from motorbench.torque_constant import TorqueConstantTest

REAL_TIME = 0
FASTEST = len(SPEEDS) - 1


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    controller = RunController(tmp_path, BOTWHEEL_LIMITS)
    window = MainWindow(controller, lambda speed: SimBench(speed=speed))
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
