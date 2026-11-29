"""The window: choose a test, set it up, run it, watch it, stop it.

Decision 004: PySide6, with pyqtgraph for live plots. The window only
draws: the controller runs the test in a worker thread, and a 50 ms
timer asks it what happened, so the window never blocks (Lecture 19,
slides 22-23). Each test describes its own form and live plot, so
nothing here is specific to one test (Lecture 19, slide 17).

Run it with ``uv run motorbench``.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import sys
import time
from collections.abc import Callable
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from motorbench.controller import (
    TESTS,
    Bench,
    Finished,
    RunController,
    Stopped,
    progress_text,
    readout,
)
from motorbench.events import Progress, TrialRow
from motorbench.interfaces import DriveState
from motorbench.params import ParamField
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench

POLL_MS = 50
"""How often the window asks the controller what happened."""

SPEEDS: tuple[tuple[str, float | None], ...] = (
    ("1x (real time)", 1.0),
    ("10x", 10.0),
    ("As fast as possible", None),
)
"""Simulation speeds offered (decision 004)."""

READOUT_NAMES = tuple(readout(DriveState(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)))
"""The live readings shown along the top, such as ``"Current"``."""

ERROR_STYLE = "color: #b00020;"
STOP_STYLE = (
    "QPushButton { background-color: #c62828; color: white;"
    " font-size: 20px; font-weight: bold; padding: 12px; }"
)

type BenchFactory = Callable[[float | None], Bench]
"""Makes a fresh bench for each run, given the simulation speed."""


class MainWindow(QMainWindow):
    """The motorbench window.

    Attributes:
        controller: Runs the tests.
        live_points: The live plot's x and y values, one per trial.
    """

    def __init__(
        self, controller: RunController, make_bench: BenchFactory
    ) -> None:
        """Build the window.

        Args:
            controller: Runs the tests.
            make_bench: Makes the bench for each run; the simulator
                for now.
        """
        super().__init__()
        self.controller = controller
        self._make_bench = make_bench
        self._folder: Path | None = None
        self._started_s = 0.0
        self.live_points: tuple[list[float], list[float]] = ([], [])
        self._trace: tuple[list[float], list[float]] = ([], [])
        self.setWindowTitle("motorbench")
        self.resize(1200, 750)

        # Left: choose and set up a test, then start or stop it.
        self.test_box = QComboBox()
        for test_type in TESTS:
            self.test_box.addItem(test_type.title)
        self.method_label = QLabel()
        self.method_label.setWordWrap(True)
        self.form = QFormLayout()
        settings_group = QGroupBox("Settings")
        settings_group.setLayout(self.form)
        self.param_boxes: dict[str, QSpinBox | QDoubleSpinBox] = {}
        self.speed_box = QComboBox()
        for text, _ in SPEEDS:
            self.speed_box.addItem(text)
        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self._start)
        # Lecture 19, slide 26: STOP is large, red, always enabled and
        # on a key.
        self.stop_button = QPushButton("STOP (Esc)")
        self.stop_button.setStyleSheet(STOP_STYLE)
        self.stop_button.clicked.connect(self._stop)
        self.stop_shortcut = QShortcut(QKeySequence("Esc"), self)
        self.stop_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.stop_shortcut.activated.connect(self._stop)
        self.folder_button = QPushButton("Open results folder")
        self.folder_button.setEnabled(False)
        self.folder_button.clicked.connect(self._open_folder)

        left = QVBoxLayout()
        left.addWidget(QLabel("Test"))
        left.addWidget(self.test_box)
        left.addWidget(self.method_label)
        left.addWidget(settings_group)
        left.addWidget(QLabel("Simulation speed"))
        left.addWidget(self.speed_box)
        left.addWidget(self.start_button)
        left.addWidget(self.stop_button)
        left.addWidget(self.folder_button)
        left.addStretch()

        # Right: live readings, progress, and the plots.
        self.readout_labels = {name: QLabel(name) for name in READOUT_NAMES}
        strip = QHBoxLayout()
        for label in self.readout_labels.values():
            label.setStyleSheet("font-size: 16px;")
            strip.addWidget(label)
        self.progress = QProgressBar()
        self.status = QLabel("Ready")
        self.status.setWordWrap(True)
        pg.setConfigOptions(antialias=True)
        self.live_plot = pg.PlotWidget()
        self.live_plot.showGrid(x=True, y=True, alpha=0.3)
        self.points_item = self.live_plot.plot(
            [], [], pen=None, symbol="o", symbolSize=8
        )
        self.trace_plot = pg.PlotWidget()
        self.trace_plot.showGrid(x=True, y=True, alpha=0.3)
        self.trace_plot.setLabel("bottom", "Time (s)")
        self.trace_plot.setLabel("left", "Drive current (A)")
        self.trace_item = self.trace_plot.plot([], [], pen=pg.mkPen(width=2))

        right = QVBoxLayout()
        right.addLayout(strip)
        right.addWidget(self.progress)
        right.addWidget(self.status)
        right.addWidget(self.live_plot, stretch=2)
        right.addWidget(self.trace_plot, stretch=1)

        panel = QWidget()
        panel.setFixedWidth(340)
        panel.setLayout(left)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(panel)
        layout.addLayout(right, stretch=1)
        self.setCentralWidget(central)

        self.test_box.currentIndexChanged.connect(self._show_test)
        self._show_test(0)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(POLL_MS)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Stop any running test before the window closes.

        Qt calls this, so it keeps Qt's name.
        """
        self._timer.stop()
        self.controller.close()
        event.accept()

    def _show_test(self, index: int) -> None:
        """Rebuild the form and the live plot for the chosen test."""
        test_type = TESTS[index]
        self.method_label.setText(test_type.method)
        while self.form.rowCount():
            self.form.removeRow(0)
        self.param_boxes = {}
        for row in test_type.params():
            box = make_box(row)
            self.form.addRow(row_label(row), box)
            self.param_boxes[row.name] = box
        plot = test_type.live_plot
        self.live_plot.setLabel("bottom", plot.x_label if plot else "")
        self.live_plot.setLabel("left", plot.y_label if plot else "")
        self._clear_plots()

    def _start(self) -> None:
        """Start the chosen test with the form's values."""
        test_type = TESTS[self.test_box.currentIndex()]
        values = {name: box.value() for name, box in self.param_boxes.items()}
        try:
            procedure = test_type.from_params(values)
        except ValueError as error:
            # Lecture 19, slide 20: the model decides, the GUI explains.
            self._show_status(str(error), error=True)
            return
        _, speed = SPEEDS[self.speed_box.currentIndex()]
        self._clear_plots()
        self._folder = None
        self.progress.reset()
        self._started_s = time.monotonic()
        self._show_status("Running")
        self.controller.start(procedure, self._make_bench(speed))
        self._update_controls()

    def _stop(self) -> None:
        """STOP: the drive is disabled at once, then the test ends."""
        self.controller.stop()

    def _open_folder(self) -> None:
        """Open the last run's folder in the file browser."""
        if self._folder is not None:
            url = QUrl.fromLocalFile(str(self._folder.resolve()))
            QDesktopServices.openUrl(url)

    def _tick(self) -> None:
        """Every 50 ms: draw what happened, then show the readings."""
        for message in self.controller.poll():
            match message:
                case TrialRow(values):
                    self._add_point(values)
                case Progress(done, total, _):
                    elapsed_s = time.monotonic() - self._started_s
                    self.progress.setRange(0, total)
                    self.progress.setValue(done)
                    self.progress.setFormat(
                        progress_text(done, total, elapsed_s)
                    )
                case Finished(headline, folder):
                    self._show_status(headline)
                    self._folder = folder
                case Stopped(reason, folder):
                    self._show_status(f"Stopped: {reason}", error=True)
                    self._folder = folder
        self._show_reading()
        self._update_controls()

    def _add_point(self, values: dict[str, float]) -> None:
        """Add a finished trial to the live plot."""
        plot = TESTS[self.test_box.currentIndex()].live_plot
        if plot is None:
            return
        xs, ys = self.live_points
        xs.append(values[plot.x])
        ys.append(values[plot.y])
        self.points_item.setData(xs, ys)

    def _show_reading(self) -> None:
        """Show the latest reading, and add it to the time plot."""
        reading = self.controller.latest_reading()
        if reading is None:
            return
        for name, text in readout(reading).items():
            self.readout_labels[name].setText(f"{name}: {text}")
        times_s, currents_a = self._trace
        if not times_s or reading.t_s > times_s[-1]:
            times_s.append(reading.t_s)
            currents_a.append(reading.iq_a)
            self.trace_item.setData(times_s, currents_a)

    def _update_controls(self) -> None:
        """Allow changes only while no test is running."""
        idle = not self.controller.running
        self.start_button.setEnabled(idle)
        self.test_box.setEnabled(idle)
        self.speed_box.setEnabled(idle)
        for box in self.param_boxes.values():
            box.setEnabled(idle)
        self.folder_button.setEnabled(idle and self._folder is not None)

    def _clear_plots(self) -> None:
        self.live_points = ([], [])
        self._trace = ([], [])
        self.points_item.setData([], [])
        self.trace_item.setData([], [])

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(ERROR_STYLE if error else "")


def make_box(row: ParamField) -> QSpinBox | QDoubleSpinBox:
    """Make a number box with the parameter's limits and unit."""
    p = row.param
    box: QSpinBox | QDoubleSpinBox
    if row.whole:
        box = QSpinBox()
        box.setRange(int(p.low), int(p.high))
        box.setValue(int(row.value))
    else:
        box = QDoubleSpinBox()
        box.setDecimals(2)
        box.setSingleStep(0.1)
        box.setRange(p.low, p.high)
        box.setValue(row.value)
    if p.unit:
        box.setSuffix(f" {p.unit}")
    return box


def row_label(row: ParamField) -> str:
    """Label a form row with its limits (Lecture 19, slide 26)."""
    p = row.param
    unit = f" {p.unit}" if p.unit else ""
    return f"{p.label} ({p.low:g} to {p.high:g}{unit})"


def main() -> int:
    """Open the window on the simulated bench."""
    app = QApplication(sys.argv)
    controller = RunController(Path("runs"), BOTWHEEL_LIMITS)
    window = MainWindow(controller, lambda speed: SimBench(speed=speed))
    window.show()
    return app.exec()
