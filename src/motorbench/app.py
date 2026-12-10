"""The window: choose a test, set it up, run it, watch it, stop it.

Decision 004: PySide6, with pyqtgraph for live plots. The window only
draws: the controller runs the test in a worker thread, and a 50 ms
timer asks it what happened, so the window never blocks (Lecture 19,
slides 22-23). Each test describes its own form and live plot, so
nothing here is specific to one test (Lecture 19, slide 17).

Layout (decision 004, "Window layout" and "Grid and time plot"): every
region is a titled box in one grid, the status bar runs along the
bottom (Lecture 19, slide 12), and only STOP and the readings' values
stand out (slide 26, principles 5-6).

Run it with ``uv run motorbench``.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from numpy.typing import NDArray
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QPalette,
    QShortcut,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from motorbench.controller import (
    DEFAULT_TEST,
    READINGS,
    TEST_GROUPS,
    AskOperator,
    Bench,
    Finished,
    RunController,
    Stopped,
    display_value,
    progress_text,
    reading_for,
    readout,
)
from motorbench.datasheet import write_datasheet
from motorbench.events import DriveStates, Progress, TrialRow
from motorbench.interfaces import DriveState
from motorbench.motors import BOTWHEEL, MotorFile, MotorValues, load_motor
from motorbench.params import ParamField
from motorbench.procedure import Configuration, TestProcedure
from motorbench.rigs import SIMULATED_RIG, load_rig
from motorbench.run_folder import with_measured_kt
from motorbench.sim import SimBench

POLL_MS = 50
"""How often the window asks the controller what happened."""

SPEEDS: tuple[tuple[str, float | None], ...] = (
    ("1x (real time)", 1.0),
    ("10x", 10.0),
    ("As fast as possible", None),
)
"""Simulation speeds offered (decision 004)."""

READOUT_NAMES = tuple(reading.name for reading in READINGS)
"""The live readings shown along the top, such as ``"Current"``."""

LEFT_WIDTH = 340
"""Width of the left column: the test, its settings and the Run box."""

NO_READING = "—"
"""Shown in place of a reading before the first run."""

PROGRESS_WIDTH = 320
"""Width of the progress bar, with room for "about 9 min left"."""

RED = "#c62828"
"""STOP and error messages."""

LARGE_TEXT = "font-size: 20px;"
"""The window's one larger text size: STOP and the readings' values."""

DATA_COLOUR = "#1f77b4"
"""Measured data: 4.8:1 contrast on white, 3.5:1 on dark grey."""

STOP_STYLE = (
    f"QPushButton {{ background-color: {RED}; color: white; {LARGE_TEXT}"
    " font-weight: bold; padding: 12px; }"
)
"""STOP: white on red, large and bold, so it is found at once."""

ERROR_STYLE = f"color: {RED};"
"""A status line that reports a failure or a refusal."""

type BenchFactory = Callable[[float | None, Configuration], Bench]
"""Makes a fresh bench for each run.

Given the simulation speed and the configuration the test needs
(decision 007).
"""


class TracePoints:
    """The time plot's points: the run's record, then a preview.

    The record holds every reading the test sent out, and the preview
    the latest readings newer than it (decision 004). Both live in one
    pair of arrays that grow by doubling, so a draw hands the plot a
    view instead of copying every point: a loaded speed-loop run
    records over 600,000 readings, and copying them into new lists
    took most of a 50 ms tick (decision 004, note of 2026-12-07).
    """

    def __init__(self) -> None:
        """Start empty."""
        self._t_s: NDArray[np.float64] = np.empty(1024)
        self._values: NDArray[np.float64] = np.empty(1024)
        self._recorded = 0
        self._preview: list[tuple[float, float]] = []

    def add_record(
        self, times_s: NDArray[np.float64], values: NDArray[np.float64]
    ) -> None:
        """Add recorded readings, dropping the preview they replace."""
        if not len(times_s):
            return
        end = self._recorded + len(times_s)
        self._reserve(end)
        self._t_s[self._recorded : end] = times_s
        self._values[self._recorded : end] = values
        self._recorded = end
        last_s = times_s[-1]
        self._preview = [p for p in self._preview if p[0] > last_s]

    def add_preview(self, t_s: float, value: float) -> bool:
        """Add the latest reading if it's newer than every point.

        Returns whether it was added.
        """
        if self._preview:
            last_s = self._preview[-1][0]
        elif self._recorded:
            last_s = float(self._t_s[self._recorded - 1])
        else:
            last_s = -np.inf
        if t_s <= last_s:
            return False
        self._preview.append((t_s, value))
        return True

    def arrays(self) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return the record and then the preview, as views."""
        end = self._recorded + len(self._preview)
        self._reserve(end)
        for index, (t_s, value) in enumerate(self._preview, self._recorded):
            self._t_s[index] = t_s
            self._values[index] = value
        return self._t_s[:end], self._values[:end]

    def _reserve(self, size: int) -> None:
        """Make room for ``size`` points, keeping the record."""
        if size <= len(self._t_s):
            return
        capacity = max(size, 2 * len(self._t_s))
        kept = self._recorded
        t_s, values = np.empty(capacity), np.empty(capacity)
        t_s[:kept] = self._t_s[:kept]
        values[:kept] = self._values[:kept]
        self._t_s, self._values = t_s, values


class MainWindow(QMainWindow):
    """The motorbench window.

    Attributes:
        controller: Runs the tests.
        live_points: The live plot's x and y values, one per trial.
        grid: The window's layout: three rows of two boxes.
    """

    def __init__(
        self,
        controller: RunController,
        make_bench: BenchFactory,
        motor: MotorFile = BOTWHEEL,
    ) -> None:
        """Build the window.

        Args:
            controller: Runs the tests.
            make_bench: Makes the bench for each run; the simulator
                for now.
            motor: The motor file: its published values go on the
                datasheet (decision 009), and the tests' settings start
                from its values (decision 030).
        """
        super().__init__()
        self.controller = controller
        self._make_bench = make_bench
        self._motor = motor
        self._folder: Path | None = None
        self._started_s = 0.0
        self.live_points: tuple[list[float], list[float]] = ([], [])
        # The time plot: the run's recorded readings, then the latest
        # readings that are newer than the record.
        self._trace = TracePoints()
        self._trace_reading = READINGS[0]  # set for each test
        self.setWindowTitle("motorbench")
        self.resize(1200, 750)

        # Left: the test, its settings, and the Run box.
        # The tests under a heading for each setup (decision 026). A
        # heading is an item the operator can't choose. The box gets a
        # model of its own rather than relying on the one Qt makes.
        items = QStandardItemModel(self)
        self._tests_at: dict[int, type[TestProcedure[Any, Any]]] = {}
        for heading, tests in TEST_GROUPS:
            item = QStandardItem(heading)
            item.setEnabled(False)
            items.appendRow(item)
            for test_type in tests:
                self._tests_at[items.rowCount()] = test_type
                items.appendRow(QStandardItem(test_type.title))
        self.test_box = QComboBox()
        self.test_box.setModel(items)
        self.method_label = QLabel()
        self.method_label.setWordWrap(True)
        self.method_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.form = QFormLayout()
        self.form.setContentsMargins(0, 0, 0, 0)  # the box has its own
        # The settings scroll when a test has more than fit, so their
        # box never pushes the Run box down: STOP stays put whatever
        # the test (decision 004).
        form_widget = QWidget()
        form_widget.setLayout(self.form)
        settings_scroll = QScrollArea()
        settings_scroll.setWidget(form_widget)
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        settings_group = titled("Settings", settings_scroll)
        self.param_boxes: dict[str, QSpinBox | QDoubleSpinBox] = {}
        self.speed_box = QComboBox()
        for text, _ in SPEEDS:
            self.speed_box.addItem(text)
        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self._start)
        # A test that needs the operator, such as hanging masses, waits
        # here; the status bar says what to do (decision 018).
        self.continue_button = QPushButton("Continue")
        self.continue_button.setEnabled(False)
        self.continue_button.clicked.connect(self._continue)
        self._asking = False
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
        self.datasheet_button = QPushButton("Make datasheet")
        self.datasheet_button.clicked.connect(self._make_datasheet)
        run_form = QFormLayout()
        run_form.addRow("Simulation speed", self.speed_box)
        run_form.addRow(self.start_button)
        run_form.addRow(self.continue_button)
        run_form.addRow(self.stop_button)
        run_form.addRow(self.folder_button)
        run_form.addRow(self.datasheet_button)
        run_group = QGroupBox("Run")
        run_group.setLayout(run_form)

        # Right: live readings, then the plots.
        readings = QGroupBox("Live readings")
        tiles = QGridLayout(readings)
        self.readout_values: dict[str, QLabel] = {}
        for column, name in enumerate(READOUT_NAMES):
            value = QLabel(NO_READING)
            value.setStyleSheet(LARGE_TEXT)
            tiles.addWidget(QLabel(name), 0, column)
            tiles.addWidget(value, 1, column)
            tiles.setColumnStretch(column, 1)  # equal widths
            self.readout_values[name] = value
        tiles.setRowStretch(2, 1)  # names and values stay together
        # The plots take the window's colours, so it has one style.
        surface = self.palette().color(QPalette.ColorRole.Base)
        ink = self.palette().color(QPalette.ColorRole.Text)
        pg.setConfigOptions(antialias=True, background=surface, foreground=ink)
        self.live_plot = pg.PlotWidget()
        self.live_plot.showGrid(x=True, y=True, alpha=0.15)
        # A ring in the background colour keeps overlapping points
        # apart.
        self.points_item = self.live_plot.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=10,
            symbolBrush=DATA_COLOUR,
            symbolPen=pg.mkPen(surface, width=2),
        )
        self.trace_plot = pg.PlotWidget()
        self.trace_plot.showGrid(x=True, y=True, alpha=0.15)
        self.trace_plot.setLabel("bottom", "Time (s)")
        # The loop tests read every 1 ms, so a run has about 300,000
        # readings: draw each pixel's highest and lowest only.
        self.trace_plot.setDownsampling(auto=True, mode="peak")
        self.trace_plot.setClipToView(True)
        # Without antialiasing, pyqtgraph draws a line wider than 1 px
        # as separate segments, much faster than as one path, which
        # matters for long records (PlotDataItem docs, "Notes").
        self.trace_item = self.trace_plot.plot(
            [], [], pen=pg.mkPen(DATA_COLOUR, width=2), antialias=False
        )
        self.trace_group = titled("", self.trace_plot)  # named by the test
        # A plot asks for the size it already has, so its box ignores
        # that, and the Run box alone sets the bottom row's height.
        self.trace_group.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored
        )

        # One grid, so boxes side by side share their top and bottom
        # edges. The left column is in the order the operator works:
        # choose a test, set it up, run it (Lecture 19, slide 12).
        central = QWidget()
        self.grid = QGridLayout(central)
        rows = (
            (titled("Test", self.test_box, self.method_label), readings),
            (settings_group, titled("Each trial", self.live_plot)),
            (run_group, self.trace_group),
        )
        for row, (left, right) in enumerate(rows):
            left.setFixedWidth(LEFT_WIDTH)
            self.grid.addWidget(left, row, 0)
            self.grid.addWidget(right, row, 1)
        self.grid.setColumnStretch(1, 1)  # the plots take the extra width
        # Only the middle row takes extra height, so the Run box stays
        # at the bottom and STOP never moves, whatever the test.
        self.grid.setRowStretch(1, 1)
        self.setCentralWidget(central)

        # Bottom: the status bar (Lecture 19, slide 12).
        self.status = QLabel("Ready")
        # Ignored: a long message is cut off instead of widening the
        # window; the tooltip shows all of it.
        self.status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        # Indented to line up with the boxes above it.
        indent = self.grid.contentsMargins().left()
        self.status.setContentsMargins(indent, 0, 0, 0)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(PROGRESS_WIDTH)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.progress)

        self.test_box.setCurrentIndex(self.row_of(DEFAULT_TEST))
        self.test_box.currentIndexChanged.connect(self._show_test)
        self._show_test(self.test_box.currentIndex())
        self.poll_timer = QTimer(self)
        # Precise: on Windows Qt runs a coarse timer on WM_TIMER
        # messages, which come only when no other message is waiting,
        # and a precise one as a posted event (decision 004, note of
        # 2026-12-06).
        self.poll_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.poll_timer.timeout.connect(self._tick)
        self.poll_timer.start(POLL_MS)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Stop any running test before the window closes.

        Qt calls this, so it keeps Qt's name.
        """
        self.poll_timer.stop()
        self.controller.close()
        event.accept()

    def row_of(self, test_type: type[TestProcedure[Any, Any]]) -> int:
        """Return the drop-down's row that holds a test."""
        return next(r for r, t in self._tests_at.items() if t is test_type)

    def select_test(self, test_type: type[TestProcedure[Any, Any]]) -> None:
        """Choose a test in the drop-down, as the operator would."""
        self.test_box.setCurrentIndex(self.row_of(test_type))

    def chosen_test(self) -> type[TestProcedure[Any, Any]]:
        """Return the test chosen in the drop-down."""
        return self._tests_at[self.test_box.currentIndex()]

    def _show_test(self, index: int) -> None:
        """Rebuild the form and the plots for the chosen test.

        A heading can't be chosen with the mouse or the keys; if code
        chooses one, the test under it is chosen instead.
        """
        if index not in self._tests_at:
            self.test_box.setCurrentIndex(index + 1)
            return
        test_type = self._tests_at[index]
        self.method_label.setText(test_type.method)
        while self.form.rowCount():
            self.form.removeRow(0)  # deletes its widgets (slide 27)
        self.param_boxes = {}
        for row in test_type.params(self.motor_values(test_type)):
            box = make_box(row)
            label = QLabel(row_label(row))
            label.setWordWrap(True)  # a long label takes two lines
            self.form.addRow(label, box)
            self.param_boxes[row.name] = box
        plot = test_type.live_plot
        self.live_plot.setLabel("bottom", plot.x_label if plot else "")
        self.live_plot.setLabel("left", plot.y_label if plot else "")
        self.live_plot.setLogMode(x=bool(plot and plot.x_log), y=False)
        reading = reading_for(test_type.trace)
        self._trace_reading = reading
        self.trace_group.setTitle(reading.title)
        self.trace_plot.setLabel("left", f"{reading.name} ({reading.unit})")
        self._clear_plots()

    def motor_values(
        self, test_type: type[TestProcedure[Any, Any]]
    ) -> MotorValues:
        """Return what a test's settings start from, for this motor.

        The motor file's values, with Kt from the latest torque-constant
        run on this bench and motor when there is one (decision 030).
        """
        rig_info = self._make_bench(None, test_type.configuration).describe()
        return with_measured_kt(
            self._motor.values, self.controller.root, rig_info
        )

    def _start(self) -> None:
        """Start the chosen test with the form's values."""
        test_type = self.chosen_test()
        values = {name: box.value() for name, box in self.param_boxes.items()}
        try:
            procedure = test_type.from_params(
                values, self.motor_values(test_type)
            )
        except ValueError as error:
            # Lecture 19, slide 20: the model decides, the GUI explains.
            self._show_status(str(error), error=True)
            return
        _, speed = SPEEDS[self.speed_box.currentIndex()]
        bench = self._make_bench(speed, test_type.configuration)
        try:
            self.controller.start(procedure, bench)
        except ValueError as error:  # the rig isn't set up for it
            self._show_status(str(error), error=True)
            return
        self._clear_plots()
        self._folder = None
        self._asking = False
        self.progress.reset()
        self._started_s = time.monotonic()
        self._show_status("Running")
        self._update_controls()

    def _stop(self) -> None:
        """STOP: the drive is disabled at once, then the test ends."""
        self.controller.stop()

    def _continue(self) -> None:
        """The operator has done what the status bar asked."""
        self._asking = False
        self.controller.continue_step()
        self._show_status("Running")
        self._update_controls()

    def _open_folder(self) -> None:
        """Open the last run's folder in the file browser."""
        if self._folder is not None:
            url = QUrl.fromLocalFile(str(self._folder.resolve()))
            QDesktopServices.openUrl(url)

    def _make_datasheet(self) -> None:
        """Write the datasheet from the saved runs, then open it."""
        try:
            path = write_datasheet(self.controller.root, self._motor.published)
        except ValueError as error:  # no completed runs yet
            self._show_status(str(error), error=True)
            return
        self._show_status(f"Datasheet written to {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _tick(self) -> None:
        """Every 50 ms: draw what happened, then show the readings."""
        recorded = False
        for message in self.controller.poll():
            match message:
                case DriveStates(states) if states:
                    self._add_record(states)
                    recorded = True
                case TrialRow(values):
                    self._add_point(values)
                case Progress(done, total, _, unit):
                    elapsed_s = time.monotonic() - self._started_s
                    self.progress.setRange(0, total)
                    self.progress.setValue(done)
                    self.progress.setFormat(
                        progress_text(done, total, elapsed_s, unit)
                    )
                case AskOperator(step):
                    self._asking = True
                    self._show_status(step.instruction)
                case Finished(headline, folder, passed):
                    self._asking = False
                    self._show_status(headline, error=not passed)
                    self._folder = folder
                case Stopped(reason, folder):
                    self._asking = False
                    self._show_status(f"Stopped: {reason}", error=True)
                    self._folder = folder
        previewed = self._show_reading()
        if recorded or previewed:
            self._draw_trace()  # once a tick, however many blocks came
        self._update_controls()

    def _add_point(self, values: dict[str, float]) -> None:
        """Add a finished trial to the live plot."""
        plot = self.chosen_test().live_plot
        if plot is None:
            return
        xs, ys = self.live_points
        xs.append(values[plot.x] * plot.x_scale)
        ys.append(values[plot.y])
        self.points_item.setData(xs, ys)

    def _add_record(self, states: tuple[DriveState, ...]) -> None:
        """Add recorded readings to the time plot; the tick draws them.

        The record has every reading the test took, so the plot keeps
        them all, at any simulation speed. The latest readings it
        replaces were only a preview.
        """
        reading = self._trace_reading
        self._trace.add_record(
            np.fromiter((s.t_s for s in states), float, len(states)),
            np.fromiter(
                (display_value(s, reading) for s in states), float, len(states)
            ),
        )

    def _show_reading(self) -> bool:
        """Show the latest reading, and add it to the plot's preview.

        A test sends its record out in blocks, such as one per trial,
        so the latest reading shows what happens in between. Returns
        whether the preview gained a reading for the tick to draw.
        """
        state = self.controller.latest_reading()
        if state is None:
            return False
        for name, text in readout(state).items():
            self.readout_values[name].setText(text)
        return self._trace.add_preview(
            state.t_s, display_value(state, self._trace_reading)
        )

    def _draw_trace(self) -> None:
        """Draw the record, then the preview after it."""
        self.trace_item.setData(*self._trace.arrays())

    def _update_controls(self) -> None:
        """Allow changes only while no test is running."""
        idle = not self.controller.running
        self.start_button.setEnabled(idle)
        self.continue_button.setEnabled(self._asking and not idle)
        self.test_box.setEnabled(idle)
        self.speed_box.setEnabled(idle)
        for box in self.param_boxes.values():
            box.setEnabled(idle)
        self.folder_button.setEnabled(idle and self._folder is not None)
        self.datasheet_button.setEnabled(idle)

    def _clear_plots(self) -> None:
        self.live_points = ([], [])
        self._trace = TracePoints()
        self.points_item.setData([], [])
        self.trace_item.setData([], [])

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setToolTip(text)
        self.status.setStyleSheet(ERROR_STYLE if error else "")


def titled(title: str, *widgets: QWidget) -> QGroupBox:
    """Put widgets in a titled box, one under another."""
    box = QGroupBox(title)
    layout = QVBoxLayout(box)
    for widget in widgets:
        layout.addWidget(widget)
    return box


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
        box.setDecimals(p.decimals)  # the box rounds to these
        box.setSingleStep(10.0 ** -max(p.decimals - 1, 0))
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


def simulated_motor(path: Path | None) -> MotorFile:
    """Return the motor file to run the simulator with.

    The BotWheel's unless a file is given. The simulator models the
    BotWheel only, so a file for another motor is refused; a BotWheel
    file with other limits is fine (decision 024).

    Raises:
        ValueError: If the file can't be used, saying why.
    """
    motor = BOTWHEEL if path is None else load_motor(path)
    if motor.name != BOTWHEEL.name:
        raise ValueError(
            f"The simulator models the {BOTWHEEL.name} only, so it can't"
            f" stand in for the {motor.name}."
        )
    return motor


def main(argv: Sequence[str] | None = None) -> int:
    """Open the window on the simulated bench.

    ``--motor`` gives a motor file for the published values and the
    limits (decision 024), and ``--rig`` a rig file for the bench's
    setup (decision 031). Options this doesn't know go to Qt.
    """
    parser = argparse.ArgumentParser(
        prog="motorbench", description="Open the motorbench window."
    )
    parser.add_argument(
        "--motor", type=Path, help="motor file (default: the BotWheel's)"
    )
    parser.add_argument(
        "--rig",
        type=Path,
        help="rig file (default: the simulated bench's)",
    )
    args, qt_args = parser.parse_known_args(argv)
    try:
        motor = simulated_motor(args.motor)
        rig_file = SIMULATED_RIG if args.rig is None else load_rig(args.rig)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    app = QApplication([sys.argv[0], *qt_args])
    controller = RunController(
        Path("runs"), motor.limits, motor=motor, rig_file=rig_file
    )
    window = MainWindow(
        controller,
        lambda speed, configuration: SimBench(
            configuration=configuration, speed=speed
        ),
        motor,
    )
    window.show()
    return app.exec()
