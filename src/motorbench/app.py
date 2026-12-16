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

Decision 033: the tests are chosen by setup, then test; "?" opens the
guide at the chosen test, and "Signals..." shows what each device was
sent and sent back. Both open beside the window, so STOP stays in reach.

Run it with ``uv run motorbench``.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import argparse
import itertools
import json
import math
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from functools import partial
from html import escape
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from numpy.typing import NDArray
from PySide6.QtCore import QByteArray, QPoint, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QDesktopServices,
    QKeySequence,
    QPalette,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QTextCursor,
)
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from motorbench.controller import (
    ANGLE_FIELD,
    DEFAULT_TEST,
    READINGS,
    TEST_GROUPS,
    TEST_SETUPS,
    TESTS,
    AskOperator,
    Bench,
    Finished,
    RunController,
    Stopped,
    angle_name,
    display_value,
    operator_steps,
    preceding_check,
    progress_text,
    reading_for,
    readout,
    saved_checks,
    test_status,
)
from motorbench.datasheet import with_cradle, write_datasheet
from motorbench.events import Check, DriveStates, Progress, TrialRow
from motorbench.guide import (
    GENERAL_PAGES,
    GuidePage,
    load_guide,
    package_dir,
    page_html,
)
from motorbench.interfaces import DriveState, RelockRotor
from motorbench.motors import (
    BOTWHEEL,
    CONVENTIONS,
    MotorFile,
    MotorValues,
    load_motor,
    parse_motor,
)
from motorbench.params import ParamField
from motorbench.procedure import Configuration, TestProcedure
from motorbench.rigs import SIMULATED_RIG, RigFile, load_rig
from motorbench.rounding import with_interval
from motorbench.run_folder import (
    SavedRun,
    check_unit,
    latest_calibration,
    latest_run,
    read_saved_run,
    saved_runs,
    values_with_kt,
)
from motorbench.signal_diagram import (
    ActivityTracker,
    Colours,
    diagram_size,
    diagram_svg,
)
from motorbench.signals import (
    DEVICES,
    NOTHING_YET,
    DeviceSignals,
    SignalLog,
)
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

LEFT_WIDTH = 420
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
"""A status line reporting a failure or a refusal, on light windows."""

LIGHT_RED = "#ff8a80"
"""Error text on a dark window: 6.2:1 on #2b2b2b (audit F36)."""

MIN_CONTRAST = 4.5
"""WCAG 2.2, Success Criterion 1.4.3: text's least contrast ratio."""


def contrast(a: str, b: str) -> float:
    """Return the WCAG 2.2 contrast ratio of two colours, as #rrggbb.

    Each colour's relative luminance weighs its linearized sRGB
    channels 0.2126, 0.7152 and 0.0722, and the ratio is the lighter's
    plus 0.05 over the darker's plus 0.05.
    """

    def luminance(colour: str) -> float:
        channels = [int(colour[k : k + 2], 16) / 255.0 for k in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def error_style(window: str) -> str:
    """Return the error text's style for a window of this colour.

    Red on a light window, as before; a light red on a dark one, where
    the red would fall below WCAG's 4.5:1 (audit F36).
    """
    if contrast(RED, window) >= MIN_CONTRAST:
        return ERROR_STYLE
    return f"color: {LIGHT_RED};"


NO_TRIALS = (
    "This test has no trials to plot during the run. Its result appears"
    " in the status bar when the run ends, and its plot is saved as"
    " plot.png in the run folder."
)
"""Shown, greyed, for a test with no per-trial plot."""

GUIDE_TREE_WIDTH = 280
"""Width of the guide's list of pages."""

SIGNALS_CAPTION = (
    "Arrows show commands and responses. Highlighted links carried"
    " traffic in the last second. The Latest values tab lists full messages"
    " and counts since Start."
)
"""The Signals view's explanation of what the diagram shows."""

NO_RUN = "No test has been run in this session."
"""The Signals view's heading before the first run."""

DIAGRAM_SCALE = 0.9
"""Size of the Signals diagram on screen, against its own units."""

type BenchFactory = Callable[[float | None, Configuration], Bench]
"""Makes a fresh bench for each run.

Given the simulation speed and the configuration the test needs
(decision 007).
"""

type RigBenchFactory = Callable[
    [RigFile, MotorFile], tuple[BenchFactory, Mapping[str, object]]
]
"""Builds a bench factory and rig metadata for a rig file (F85)."""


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
        """Add the latest reading if finite and newer than every point.

        Returns whether it was added.
        """
        if not (math.isfinite(t_s) and math.isfinite(value)):
            return False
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


class TrialAxis(pg.AxisItem):  # type: ignore[misc]
    """Label only 1, 2 and 5 in each frequency decade (audit F107)."""

    def tickStrings(  # noqa: N802
        self, values: list[float], scale: float, spacing: float
    ) -> list[str]:
        """Keep the ordinary labels on linear plots."""
        if not self.logMode:
            return list(super().tickStrings(values, scale, spacing))
        labels = []
        for exponent in values:
            mantissa = 10 ** (exponent % 1)
            visible = any(math.isclose(mantissa, n) for n in (1, 2, 5, 10))
            labels.append(f"{10.0**exponent:g}" if visible else "")
        return labels


SESSION_FILE = Path.home() / ".motorbench" / "session.ini"
"""Window preferences, kept out of run folders (decision 036)."""


def session_settings(path: Path) -> QSettings:
    """Open an explicit INI file, isolated from system preferences."""
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings


def test_named(name: object) -> type[TestProcedure[Any, Any]]:
    """Look up a saved test in the same registry as the selectors."""
    for test in TESTS:
        if name == test.name:
            return test
    raise ValueError(f"Unknown test {name}. Select a supported test.")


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
        *,
        rig_info: Mapping[str, object] | None = None,
        bench_factory: RigBenchFactory | None = None,
        motor_path: Path | None = None,
        rig_path: Path | None = None,
        session: QSettings | None = None,
    ) -> None:
        """Build the window.

        Args:
            bench_factory: Reconfigure a physical bench between runs.
            session: Optional preferences. None bypasses persistence.
            rig_path: Selected rig file, if supplied.
            motor_path: Selected motor file, if supplied.
            controller: Runs the tests.
            make_bench: Makes the bench for each run; the simulator
                for now.
            motor: The motor file: its published values go on the
                datasheet (decision 009), and the tests' settings start
                from its values (decision 030).
            rig_info: Static rig description (including ``"type"`` and
                ``"motor"``) used for measured-Kt lookups and simulator
                detection without constructing a live bench on every
                test selection (audit F85).
        """
        super().__init__()
        self.session = session
        self._rig_path = rig_path
        self._edits: dict[str, dict[str, float]] = {}
        self._saved: SavedRun | None = None
        self.controller = controller
        self._make_bench = make_bench
        self._motor = motor
        self.motor_path = motor_path
        self._bench_factory = bench_factory
        controller.choose_motor(motor, initial=True)
        if rig_info is None:
            probe = make_bench(None, DEFAULT_TEST.configuration)
            try:
                self._rig_info: dict[str, object] = dict(probe.describe())
            finally:
                probe.close()
        else:
            self._rig_info = dict(rig_info)
        self._is_simulator = self._rig_info.get("type") == "simulator"
        self._active_run = False
        self._confirmed = False
        self.exit_prompt = QDialog(self)
        self.exit_prompt.setWindowTitle("Close motorbench?")
        prompt = QVBoxLayout(self.exit_prompt)
        prompt.addWidget(
            QLabel("A test is running. Stop the test and close motorbench?")
        )
        actions = QHBoxLayout()
        prompt.addLayout(actions)
        stay = QPushButton("Keep running")
        stay.setDefault(True)
        stay.clicked.connect(self.exit_prompt.reject)
        leave = QPushButton("Stop and close")
        leave.clicked.connect(self.exit_prompt.accept)
        actions.addWidget(stay)
        actions.addWidget(leave)
        self.exit_prompt.accepted.connect(self._confirm_exit)
        self._folder: Path | None = None
        self._started_s = 0.0
        self.live_points: tuple[list[float], list[float]] = ([], [])
        # The time plot: the run's recorded readings, then the latest
        # readings that are newer than the record.
        self._trace = TracePoints()
        self._trace_reading = READINGS[0]  # set for each test
        self.setWindowTitle("motorbench")
        self.resize(1200, 750)
        # Decision 038. Retain native editors and palette contrast.
        dark = self.palette().window().color().lightness() < 128
        accent = "#8ddcdc" if dark else "#075e68"
        edge = "#515b65" if dark else "#ced8df"
        locked_ink = "#d7dfe6" if dark else "#374955"
        self.setStyleSheet(
            f"QGroupBox {{ border: 1px solid {edge}; border-radius: 6px;"
            " margin-top: 10px; padding: 9px 4px 3px; }"
            f"QGroupBox::title {{ color: {accent}; subcontrol-origin: margin;"
            " left: 9px; padding: 0 4px; }"
            "QPushButton, QToolButton, QComboBox { min-height: 24px; }"
            "QComboBox:disabled, QAbstractSpinBox:disabled"
            f" {{color: {locked_ink};}}"
            "QPushButton:focus,QToolButton:focus {"
            f" border: 2px solid {accent};"
            " border-radius: 4px; }"
        )

        # Left: the test, its settings, and the Run box.
        # First the rig's setup, numbered in the order a new rig is
        # commissioned, with a line on how to set it up; then that
        # setup's tests (decisions 026 and 033).
        self.setup_box = QComboBox()
        for number, (heading, _) in enumerate(TEST_GROUPS, start=1):
            self.setup_box.addItem(f"{number}. {heading}")
        self.setup_note = QLabel()
        self.setup_note.setWordWrap(True)
        self.test_box = QComboBox()
        self.test_box.setAccessibleName("Test")
        self.setup_box.setAccessibleName("Setup")
        self.guide_button = QToolButton()
        self.guide_button.setText("?")
        self.guide_button.setAccessibleName("Test guide")
        self.guide_button.setMinimumWidth(30)
        self.guide_button.setToolTip(
            "Open the guide to this test: its purpose, procedure, rig"
            " signals and references"
        )
        self.guide_button.clicked.connect(self.show_guide)
        test_row = QWidget()
        test_row_layout = QHBoxLayout(test_row)
        test_row_layout.setContentsMargins(0, 0, 0, 0)
        test_row_layout.addWidget(self.test_box, 1)
        test_row_layout.addWidget(self.guide_button)
        choose = QFormLayout()
        choose.setContentsMargins(0, 0, 0, 0)  # the box has its own
        choose.addRow("Setup", self.setup_box)
        choose.addRow(self.setup_note)
        choose.addRow("Test", test_row)
        choose_widget = QWidget()
        choose_widget.setLayout(choose)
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
        self.settings_scroll = settings_scroll = QScrollArea()
        self.form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        self.form.setVerticalSpacing(5)
        settings_scroll.setWidget(form_widget)
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.settings_divider = QFrame()
        self.settings_divider.setFixedHeight(1)
        self.settings_divider.setStyleSheet(f"background-color:{edge};")
        self.readiness = QLabel()
        self.readiness.setWordWrap(True)
        self.readiness.setTextFormat(Qt.TextFormat.PlainText)
        self.readiness.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.source_note = QLabel()
        self.source_note.setWordWrap(True)
        self.source_note.setTextFormat(Qt.TextFormat.PlainText)
        self.source_note.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.reset_button = QPushButton("Reset to defaults")
        self.reset_button.clicked.connect(self._reset_test)
        footer = QWidget()
        row_layout = QHBoxLayout(footer)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(self.readiness, 1)
        row_layout.addWidget(self.reset_button)
        settings_group = titled(
            "Settings",
            settings_scroll,
            self.settings_divider,
            self.source_note,
            footer,
        )
        # Let the form scroll before a second warning displaces STOP.
        settings_scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored
        )
        settings_scroll.setMinimumHeight(66)
        layout = settings_group.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.setSpacing(8)
        layout.setStretch(0, 1)
        self.param_boxes: dict[str, QSpinBox | QDoubleSpinBox] = {}
        self.speed_box = QComboBox()
        for text, _ in SPEEDS:
            self.speed_box.addItem(text)
        self.start_button = QPushButton("Start")
        self.start_button.clicked.connect(self._start)
        # A test that needs the operator, such as hanging masses, waits
        # here. The operator panel shows the action (decision 038).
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
        self.folder_button = QPushButton("Open last run")
        self.folder_button.setEnabled(False)
        self.folder_button.clicked.connect(self._open_folder)
        self.datasheet_button = QPushButton("Make datasheet")
        self.datasheet_button.clicked.connect(self._make_datasheet)
        self.speed_label = QLabel("Simulation speed")
        self.run_stack = QStackedWidget()
        ready = QWidget()
        controls = QFormLayout(ready)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addRow(self.speed_label, self.speed_box)
        if not self._is_simulator:
            self.speed_label.hide()
            self.speed_box.hide()
        controls.addRow(self.start_button)
        self.run_stack.addWidget(ready)
        self.instruction = QLabel()
        self.instruction.setWordWrap(True)
        self.operator_panel = titled("Operator", self.instruction)
        self.run_stack.addWidget(self.operator_panel)
        self.run_stack.setFixedHeight(self.fontMetrics().height() * 3 + 44)
        panel_layout = self.operator_panel.layout()
        assert panel_layout is not None
        panel_layout.setContentsMargins(6, 4, 6, 2)
        self.continue_button.setStyleSheet(
            "QPushButton:enabled {background: #075e68; color: white;"
            "font-weight: bold; border-radius: 4px; padding: 2px;}"
            "QPushButton:focus {border: 2px solid white;}"
        )
        controls.setVerticalSpacing(10)
        self.start_button.setMinimumHeight(38)
        self._step = 0
        self._steps = 0
        self._waiting_since = 0.0
        self._prior_progress = ""
        self.start_button.setStyleSheet(
            "QPushButton {background: #075e68; color: white;"
            "font-weight: bold; border-radius: 4px; padding: 5px;}"
            "QPushButton:focus {border: 2px solid white;}"
            "QPushButton:disabled {background: #52616b;}"
        )
        run_group = titled(
            "Run", self.run_stack, self.continue_button, self.stop_button
        )

        # Right: live readings, then the plots.
        self.readings = QGroupBox("Live readings")
        tiles = QGridLayout(self.readings)
        self.readout_values: dict[str, QLabel] = {}
        self.readout_names: dict[str, QLabel] = {}
        for column, name in enumerate(READOUT_NAMES):
            value = QLabel(NO_READING)
            value.setStyleSheet(LARGE_TEXT)
            self.readout_names[name] = QLabel(name)
            tiles.addWidget(self.readout_names[name], 0, column)
            tiles.addWidget(value, 1, column)
            tiles.setColumnStretch(column, 1)  # equal widths
            self.readout_values[name] = value
        self.motor_button = QToolButton()
        self.motor_button.setText(motor.name)
        self.motor_button.setMinimumWidth(142)
        self.motor_button.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        self.motor_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.MenuButtonPopup
        )
        menu = QMenu(self.motor_button)
        menu.addAction("Open motor file…", self._choose_motor)
        self.new_motor = menu.addAction("New motor file…")
        self.new_motor.triggered.connect(self._new_motor)
        self.motor_button.setMenu(menu)
        self.motor_button.clicked.connect(self._choose_motor)
        self.unit_box = QComboBox()
        self.unit_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.unit_box.setMinimumContentsLength(7)
        self.unit_box.setMinimumWidth(110)
        self.unit_box.setMaximumWidth(200)
        self.unit_box.addItem("unassigned", "unassigned")
        self._unit_ids = {"unassigned"}
        conflict = ""
        if controller.root.is_dir():
            try:
                units = {r.unit: r.label for r in saved_runs(controller.root)}
                self._unit_ids.update(units)
                for unit, label in units.items():
                    warning = self._unit_conflict(unit)
                    if warning:
                        conflict = warning
                    else:
                        self._remember_unit(unit, label)
            except ValueError as error:
                # A newer format is also reported on test selection.
                self.unit_box.setToolTip(str(error))
        self._unit_warning = self._unit_conflict(controller.unit)
        self.unit_box.currentIndexChanged.connect(self._unit_changed)
        self.add_button = QPushButton("Add unit…")
        self.add_button.clicked.connect(self._add_unit)
        bar = QWidget()
        self.setMenuWidget(bar)
        identity = QHBoxLayout(bar)
        identity.setContentsMargins(12, 8, 12, 0)
        brand = QLabel("motorbench")
        brand.setStyleSheet(
            f"color: {accent}; font-size:18px; font-weight:bold;"
        )
        brand.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        brand.setContentsMargins(0, 0, 0, 2)
        identity.setSpacing(8)
        identity.addWidget(brand)
        identity.addSpacing(10)
        identity.addWidget(
            QLabel(bench_name(str(self._rig_info.get("type", "Rig"))))
        )
        identity.addSpacing(14)
        self.unit_box.setAccessibleName("Motor unit")
        locked_surface = "#303437" if dark else "#e8eef2"
        self.motor_button.setStyleSheet(
            f"QToolButton:disabled {{color:{locked_ink};"
            f"background:{locked_surface}; border:1px solid {edge};"
            "border-radius:4px; padding:2px 8px;}"
        )
        self.motor_button.setAccessibleName("Select motor file")
        self.motor_button.setToolTip(
            f"{motor_path or motor.name}\n"
            "Open a file or use the arrow to create one."
        )
        identity.addWidget(QLabel("Motor"))
        identity.addWidget(self.motor_button, 3)
        identity.addWidget(QLabel("Unit"))
        identity.addWidget(self.unit_box, 2)
        identity.addWidget(self.add_button)
        self.open_button = QPushButton("Open run…")
        self.open_button.clicked.connect(self._open_run)
        identity.addWidget(self.open_button)
        identity.addWidget(self.folder_button)
        identity.addWidget(self.datasheet_button)
        self.method_label.setContentsMargins(0, 10, 0, 0)
        tiles.addWidget(self.method_label, 2, 0, 1, len(READOUT_NAMES) + 1)
        tiles.setRowStretch(2, 1)
        self.signals_button = QPushButton("Signals…")
        self.signals_button.setToolTip(
            "Show the commands sent to each device of the rig and the"
            " readings it returns"
        )
        self.signals_button.clicked.connect(self.show_signals)
        tiles.addWidget(self.signals_button, 0, len(READOUT_NAMES), 2, 1)
        # The plots take the window's colours, so it has one style.
        surface = self.palette().color(QPalette.ColorRole.Base)
        ink = self.palette().color(QPalette.ColorRole.Text)
        pg.setConfigOptions(antialias=True, background=surface, foreground=ink)
        self.live_plot = pg.PlotWidget(
            axisItems={"bottom": TrialAxis("bottom")}
        )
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
        self.no_trials = QLabel(NO_TRIALS)
        self.no_trials.setWordWrap(True)
        self.no_trials.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_trials.hide()
        self.saved_note = QLabel()
        self.saved_note.setTextFormat(Qt.TextFormat.PlainText)
        self.saved_note.setWordWrap(True)
        self.saved_note.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.check_table = QTableWidget(0, 4)
        self.check_table.setHorizontalHeaderLabels(
            ["Check", "Measured", "Band", "Result"]
        )
        self.check_table.setAlternatingRowColors(True)
        self.check_table.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.check_table.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.check_table.setAccessibleName("Rig check results")
        self.check_hint = QLabel(
            "Measurements appear here as each check finishes.",
            self.check_table.viewport(),
        )
        self.check_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout = QVBoxLayout(self.check_table.viewport())
        empty_layout.addWidget(self.check_hint)
        self.check_table.verticalHeader().hide()
        self.check_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.check_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        header = self.check_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.check_table.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.saved_result = QTextBrowser()
        self.saved_result.setAccessibleName("Saved measurements")
        self.enlarge_button = QPushButton("Full-size plot…")
        self.plot_window = QDialog(self)
        self.plot_window.resize(960, 700)
        self.original_plot = QLabel()
        scroll = QScrollArea()
        scroll.setWidget(self.original_plot)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        QVBoxLayout(self.plot_window).addWidget(scroll)
        self.enlarge_button.clicked.connect(
            lambda: self._show_beside(self.plot_window)
        )
        saved_header = QWidget()
        saved_row = QHBoxLayout(saved_header)
        saved_row.setContentsMargins(0, 0, 0, 0)
        saved_row.addWidget(self.saved_note, 1)
        saved_row.addWidget(self.enlarge_button)
        self.saved_header = saved_header
        self.trial_group = titled(
            "Each trial",
            self.live_plot,
            self.no_trials,
            self.saved_header,
            self.saved_result,
            self.check_table,
        )
        table_layout = self.trial_group.layout()
        assert isinstance(table_layout, QVBoxLayout)
        table_layout.setStretchFactor(self.check_table, 1)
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
        self.saved_plot = QLabel()
        self.saved_plot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.saved_plot.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self.trace_group = titled(
            "", self.trace_plot, self.saved_plot
        )  # named by the test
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
            (titled("Test", choose_widget), self.readings),
            (settings_group, self.trial_group),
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

        # Beside the window, not over it, so STOP stays in reach.
        self.guide_window = GuideWindow(load_guide(), self)
        self.signals_window = SignalsWindow(self)

        self.setup_box.currentIndexChanged.connect(self._show_setup)
        self.test_box.currentIndexChanged.connect(self._test_changed)
        self.select_test(DEFAULT_TEST)
        self.poll_timer = QTimer(self)
        # Precise: on Windows Qt runs a coarse timer on WM_TIMER
        # messages, which come only when no other message is waiting,
        # and a precise one as a posted event (decision 004, note of
        # 2026-12-06).
        self.poll_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.poll_timer.timeout.connect(self._tick)
        self.poll_timer.start(POLL_MS)
        if session is not None:
            self._restore(session)
        if conflict and not self.status.text():
            self._show_status(conflict, error=True)
        self.test_box.setFocus(Qt.FocusReason.OtherFocusReason)

    def _restore(self, settings: QSettings) -> None:
        geometry = settings.value("geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        try:
            speed = int(str(settings.value("speed", 0)))
            if 0 <= speed < len(SPEEDS):
                self.speed_box.setCurrentIndex(speed)
            self.select_unit(
                str(settings.value("unit", "unassigned")),
                str(settings.value("label", "")),
            )
            changes = json.loads(str(settings.value("edits", "{}")))
            if isinstance(changes, dict):
                self._edits = {
                    k: v for k, v in changes.items() if isinstance(v, dict)
                }
            self.select_test(
                test_named(settings.value("test", DEFAULT_TEST.name))
            )
            rig = self.controller.rig_file
            if settings.value(
                "motorHash", self._motor.sha256
            ) != self._motor.sha256 or (
                rig and settings.value("rigHash", rig.sha256) != rig.sha256
            ):
                self._show_status(
                    (
                        "Equipment files changed. Review settings. "
                        + self.status.text()
                    ).strip(),
                    error=True,
                )
        except (ValueError, TypeError, OverflowError) as error:
            self._show_status(f"Session incomplete. {error}", error=True)

    def _save(self, settings: QSettings) -> None:
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("speed", self.speed_box.currentIndex())
        settings.setValue("test", self.chosen_test().name)
        settings.setValue("unit", self.controller.unit)
        settings.setValue("label", self.controller.unit_label)
        settings.setValue(
            "motor", str(self.motor_path.resolve()) if self.motor_path else ""
        )
        settings.setValue(
            "rig", str(self._rig_path.resolve()) if self._rig_path else ""
        )
        settings.setValue("motorHash", self._motor.sha256)
        if self.controller.rig_file:
            settings.setValue("rigHash", self.controller.rig_file.sha256)
        settings.setValue("edits", json.dumps(self._edits))
        settings.sync()

    def _edit(self, test: str, key: str, value: float) -> None:
        self._edits.setdefault(test, {})[key] = value

    def _reset_test(self) -> None:
        self._edits.pop(self.chosen_test().name, None)
        self._show_test()

    def _apply(self, values: Mapping[str, object]) -> list[str]:
        """Reject out-of-range values before Qt clamps them."""
        skipped: list[str] = []
        for key, box in self.param_boxes.items():
            if key not in values:
                continue
            v = values[key]
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not box.minimum() <= v <= box.maximum()
                or (isinstance(box, QSpinBox) and not float(v).is_integer())
            ):
                skipped.append(key)
                continue
            if (
                isinstance(box, QDoubleSpinBox)
                and round(v, box.decimals()) != v
            ):
                skipped.append(key)
                continue
            if isinstance(box, QSpinBox):
                box.setValue(int(v))
            else:
                box.setValue(v)
            if box.value() != v:
                skipped.append(key)
        return skipped

    def _confirm_exit(self) -> None:
        self._confirmed = True
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Stop any running test before the window closes.

        Qt calls this, so it keeps Qt's name.
        """
        if self.controller.running and not self._confirmed:
            event.ignore()
            self.exit_prompt.adjustSize()
            self._show_beside(self.exit_prompt)
            return
        self._confirmed = False
        if not self.controller.close():
            event.ignore()
            self._show_status("Waiting for the test to stop.", error=True)
            return
        self.poll_timer.stop()
        if self.session is not None:
            self._save(self.session)
        event.accept()

    def select_test(
        self,
        test_type: type[TestProcedure[Any, Any]],
        *,
        archived: Mapping[str, object] | None = None,
    ) -> list[str]:
        """Choose a test and return any skipped saved settings."""
        group, place = place_of(test_type)
        self.setup_box.blockSignals(True)
        self.setup_box.setCurrentIndex(group)
        self.setup_box.blockSignals(False)
        self._offer_tests(group)
        self.test_box.blockSignals(True)
        self.test_box.setCurrentIndex(place)
        self.test_box.blockSignals(False)
        return self._show_test(archived)

    def chosen_test(self) -> type[TestProcedure[Any, Any]]:
        """Return the test chosen in the drop-downs."""
        _, tests = TEST_GROUPS[self.setup_box.currentIndex()]
        return tests[self.test_box.currentIndex()]

    def _show_beside(self, dialog: QDialog) -> None:
        """Keep the Run column clear of dialogs (F106)."""
        screen = self.screen().availableGeometry()
        frame = self.frameGeometry()
        gap = 12
        right = frame.right() + gap
        left = frame.left() - gap - dialog.width()
        if right + dialog.width() <= screen.right():
            x = right
        elif left >= screen.left():
            x = left
        else:
            controls = self.stop_button.parentWidget()
            assert controls is not None
            edge = controls.mapToGlobal(QPoint(controls.width(), 0)).x()
            x = max(edge + gap, screen.left())
        dialog.resize(
            min(dialog.width(), screen.right() - x - gap),
            min(dialog.height(), screen.height() - 60),
        )
        y = max(
            screen.top(),
            min(frame.top(), screen.bottom() - dialog.height() - 50),
        )
        dialog.move(x, y)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def show_guide(self) -> None:
        """Open the guide beside the window, at the chosen test."""
        self.guide_window.show_page(self.chosen_test().title)
        self._show_beside(self.guide_window)

    def show_signals(self) -> None:
        """Open the Signals view beside the window."""
        self.signals_window.show_log(self.controller.signals)
        self._show_beside(self.signals_window)

    def _offer_tests(self, group: int) -> None:
        """Fill the test drop-down with one setup's tests."""
        heading, tests = TEST_GROUPS[group]
        self.setup_note.setText(TEST_SETUPS[heading])
        self.test_box.blockSignals(True)
        self.test_box.clear()
        for test_type in tests:
            self.test_box.addItem(test_type.title)
        self.test_box.setCurrentIndex(0)
        self.test_box.blockSignals(False)

    def _unit_conflict(self, unit: str) -> str:
        try:
            check_unit(unit, existing=self._unit_ids)
        except ValueError as error:
            return str(error)
        return ""

    def _remember_unit(self, unit: str, label: str) -> int:
        check_unit(unit, label)
        self._unit_ids.add(unit)
        index = self.unit_box.findData(unit)
        if index < 0:
            index = self.unit_box.count()
            self.unit_box.addItem(unit, unit)
        self.unit_box.setItemText(index, f"{unit}  {label}".rstrip())
        self.unit_box.setItemData(index, label, Qt.ItemDataRole.ToolTipRole)
        return index

    def _clear_readings(self) -> None:
        for label in self.readout_values.values():
            label.setText(NO_READING)
        angle = reading_for(ANGLE_FIELD).name
        self.readout_names[angle].setText(angle)

    def _forget_run(self) -> None:
        self.controller.forget_run()
        self._folder = None
        self.readings.setTitle("Live readings")
        self._clear_readings()
        self.signals_window.show_log(None)

    def _unit_changed(self, index: int) -> None:
        if self.controller.unit != self.unit_box.itemData(index):
            self._forget_run()
            self._edits.clear()
        self.controller.unit = self.unit_box.itemData(index)
        self._unit_warning = self._unit_conflict(self.controller.unit)
        self.controller.unit_label = (
            self.unit_box.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""
        )
        self.unit_box.setToolTip(self.unit_box.currentText())
        self._show_test()

    def select_unit(self, unit: str, label: str = "") -> None:
        """Select an existing unit or add it before the first run."""
        if self._active_run or self.controller.running:
            return
        check_unit(unit, label, existing=self._unit_ids)
        self._activate_unit(unit, label)

    def _activate_unit(self, unit: str, label: str) -> None:
        index = self._remember_unit(unit, label)
        if index == self.unit_box.currentIndex():
            self._unit_changed(index)
        else:
            self.unit_box.setCurrentIndex(index)

    def _add_unit(self) -> None:
        unit, ok = QInputDialog.getText(self, "Add unit", "Unit ID")
        if not ok:
            return
        try:
            check_unit(unit)
            label, ok = QInputDialog.getText(
                self, "Add unit", "Label (optional)"
            )
            if ok:
                self.select_unit(unit, label)
        except ValueError as error:
            self._show_status(str(error), error=True)

    def _new_motor(self) -> None:
        if self.controller.running or self._active_run:
            return
        self.motor_editor = MotorEditor(self)
        self.motor_editor.open()

    def _choose_motor(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Motor file", "", "Motor files (*.toml)"
        )
        if not name:
            return
        self._load_motor(Path(name))

    def _load_motor(self, path: Path, *, created: bool = False) -> None:
        try:
            if self._bench_factory and self.controller.rig_file:
                motor = load_motor(path)
                factory, info = self._bench_factory(
                    self.controller.rig_file, motor
                )
                self._make_bench = factory
                self._rig_info = dict(info)
            else:
                motor = simulated_motor(path)
        except ValueError as error:
            prefix = f"Saved {path.name}. " if created else ""
            self._show_status(prefix + str(error), error=True)
            return
        self._forget_run()
        self._edits.clear()
        self.controller.choose_motor(motor)
        self._motor = motor
        self.motor_path = path
        self.motor_button.setText(motor.name)
        self.motor_button.setToolTip(
            f"{path}\nUse the arrow to create a motor file."
        )
        self._activate_unit("unassigned", "")

    def _show_setup(self, group: int) -> None:
        """The operator chose a setup: show its first test."""
        self._offer_tests(group)
        self._show_test()

    def _test_changed(self, _index: int) -> None:
        """The operator chose a test from the setup's."""
        self._show_test()

    def _show_test(
        self, archived: Mapping[str, object] | None = None
    ) -> list[str]:
        """Rebuild the form and the plots for the chosen test."""
        test_type = self.chosen_test()
        self._leave_review()
        self.settings_scroll.verticalScrollBar().setValue(0)
        self.progress.reset()
        self.progress.resetFormat()
        self._show_status("")
        self.method_label.setText(test_type.method)
        try:
            motor = self.motor_values(test_type)
            rows = test_type.params(motor)
        except ValueError as error:
            self._show_status(str(error), error=True)
            motor = self._motor.values
            rows = test_type.params()
        while self.form.rowCount():
            self.form.removeRow(0)  # deletes its widgets (slide 27)
        self.param_boxes = {}
        self._range_error = False
        for row in rows:
            try:
                row, reason = self.controller.effective_range(
                    test_type, row, motor
                )
            except ValueError as error:
                self._show_status(str(error), error=True)
                reason = str(error)
                self._range_error = True
            box = make_box(row)
            if row.inherited:
                source = self._source(row.name)
                reason = (reason + " " + source).strip()
            box.setToolTip(reason)
            box.setAccessibleName(row.param.label)
            box.setMinimumWidth(max(128, box.minimumSizeHint().width()))
            label = QLabel(row_label(row))
            label.setToolTip(reason)
            label.setBuddy(box)
            label.setMinimumWidth(220)
            label.setWordWrap(True)  # a long label takes two lines
            self.form.addRow(label, box)
            self.param_boxes[row.name] = box
        sources = [self._source(row.name) for row in rows if row.inherited]
        self.source_note.setVisible(
            bool(sources)
            and (
                "kt_nm_a" not in self.param_boxes
                or self._kt_source is not None
            )
        )
        self.source_note.setText(" ".join(dict.fromkeys(sources)))
        sequence = [
            self.motor_button,
            self.unit_box,
            self.add_button,
            self.open_button,
            self.folder_button,
            self.datasheet_button,
            self.setup_box,
            self.test_box,
            self.guide_button,
            *self.param_boxes.values(),
            self.reset_button,
            self.speed_box,
            self.start_button,
            self.continue_button,
            self.stop_button,
            self.signals_button,
        ]
        for before, after in itertools.pairwise(sequence):
            QWidget.setTabOrder(before, after)
        edits = self._edits.get(test_type.name, {})
        skipped = []
        if archived is not None:
            # Decision 036. Apply the archive to current defaults
            # before connecting the signals that record manual edits.
            skipped = self._apply(archived)
            skipped.extend(sorted(self.param_boxes.keys() - archived.keys()))
        elif edits:
            skipped = self._apply(edits)
            for key in skipped:
                edits.pop(key, None)
            try:
                test_type.from_params(
                    {k: b.value() for k, b in self.param_boxes.items()}, motor
                )
            except ValueError:
                skipped.extend(edits)
                edits.clear()
                for row in rows:
                    editor = self.param_boxes[row.name]
                    if isinstance(editor, QSpinBox):
                        editor.setValue(int(row.value))
                    else:
                        editor.setValue(row.value)
            if skipped:
                self._show_status(
                    "Defaults restored for " + ", ".join(skipped) + ".",
                    error=True,
                )
            elif not self.status.text():
                self._show_status("Restored settings. Review before Start.")
        for key, editor in self.param_boxes.items():
            editor.valueChanged.connect(
                partial(self._edit, test_type.name, key)
            )
        plot = test_type.live_plot
        self.live_plot.setLabel("bottom", plot.x_label if plot else "")
        self.live_plot.setLabel("left", plot.y_label if plot else "")
        self._clear_plots()
        self.live_plot.setLogMode(x=bool(plot and plot.x_log), y=False)
        if plot and plot.x_log:
            for key in ("low_hz", "high_hz"):
                self.param_boxes[key].valueChanged.connect(self._reset_ranges)
        reading = reading_for(test_type.trace)
        self._trace_reading = reading
        self.trace_group.setTitle(reading.title)
        self.trace_plot.setLabel("left", f"{reading.name} ({reading.unit})")
        self._reset_ranges()
        self._refresh_status()
        self._update_controls()
        return skipped

    def _source(self, key: str) -> str:
        if key == "kt_nm_a" and self._kt_source:
            run = self._kt_source
            return (
                f"Kt default from {run.folder.name} ({run.started:%d %b %Y})."
            )
        return "Equipment defaults from the motor file."

    def _refresh_status(self) -> None:
        """Count complete tests and show prerequisites."""
        try:
            root = self.controller.root
            runs = saved_runs(root) if root.is_dir() else []
            if (
                self._saved
                and self._saved.folder.resolve().parent != root.resolve()
            ):
                runs.append(self._saved)
                runs.sort(key=lambda r: r.order)
            latest = {
                r.test: r
                for r in runs
                if r.matches(
                    self.controller.unit, self._motor.sha256, self._rig_info
                )
            }
            states = {
                test.name: test_status(
                    test, latest.get(test.name), self.controller.rig_file
                )
                for test in TESTS
            }
            self.readiness.setText(self._prerequisites(states))
            self.readiness.setToolTip("")
        except (ValueError, KeyError, TypeError, OSError) as error:
            latest = {}
            states = {}
            self.readiness.setText("Readiness unavailable. Check saved runs.")
            self.readiness.setToolTip(str(error))
        for group, (heading, tests) in enumerate(TEST_GROUPS):
            count = (
                sum(states[t.name] == "Complete" for t in tests)
                if states
                else "?"
            )
            self.setup_box.setItemText(
                group, f"{group + 1}. {heading} ({count}/{len(tests)})"
            )
            if group == self.setup_box.currentIndex():
                for index, test in enumerate(tests):
                    self._mark(
                        index,
                        test.title,
                        states.get(test.name, "Unavailable"),
                        latest.get(test.name),
                    )

    def _mark(
        self, index: int, title: str, state: str, run: SavedRun | None
    ) -> None:
        marks = {
            "Complete": ("✓", "#14623a", "#87eaba"),
            "Not run": ("○", "#495362", "#cdd6e2"),
            "Unavailable": ("?", "#495362", "#cdd6e2"),
            "Needs review": ("△", "#854a00", "#ffcd85"),
            "Stopped": ("■", "#654794", "#d4baff"),
            "Failed": ("✕", "#ad1a24", "#ff9198"),
        }
        symbol, dark, light = marks[state]
        background = self.palette().color(QPalette.ColorRole.Base).name()
        colour = max((dark, light), key=lambda c: contrast(c, background))
        note = state
        if run:
            note += f" · {run.started:%Y-%m-%d %H:%M} · {run.folder.name}"
        self.test_box.setItemText(index, f"{symbol}\u2003{title}")
        self.test_box.setItemData(
            index, QColor(colour), Qt.ItemDataRole.ForegroundRole
        )
        self.test_box.setItemData(index, note, Qt.ItemDataRole.ToolTipRole)
        if index == self.test_box.currentIndex():
            self.test_box.setToolTip(note)

    def _prerequisites(self, states: dict[str, str]) -> str:
        """Use the same cradle identity and age test as Start."""
        if self._unit_warning:
            return self._unit_warning
        test = self.chosen_test()
        check = preceding_check(test)
        lines = []
        if check:
            name = (
                "Driven"
                if check.configuration == Configuration.DRIVEN
                else "Locked"
            )
            state = states[check.name]
            lines.append(
                f"{name} check passed."
                if state == "Complete"
                else f"{name} check {state.lower()}. Setup unverified."
            )
        if test.calibrated_cradle:
            rig = self.controller.rig_file
            calibration = latest_calibration(
                self.controller.root,
                self._rig_info,
                rig.cradle if rig else None,
                datetime.now().astimezone(),
                rig.positive if rig else None,
            )
            lines.append(
                "Cradle correction available."
                if calibration
                else "Calibration missing. Torque uncorrected."
            )
        if "kt_nm_a" in self.param_boxes:
            lines.append(
                "Measured Kt available."
                if self._kt_source
                else "No usable Kt. Default from motor file."
            )
        return "\n".join(lines) or "No prior check required."

    def _reset_ranges(self) -> None:
        """Discard the previous quantity's ranges before drawing."""
        for widget in (self.trace_plot, self.live_plot):
            widget.setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
            widget.enableAutoRange()
        plot = self.chosen_test().live_plot
        if plot and plot.x_log:
            low = self.param_boxes["low_hz"].value()
            high = self.param_boxes["high_hz"].value()
            if 0 < low < high:
                self.live_plot.setXRange(
                    math.log10(low), math.log10(high), padding=0
                )

    def motor_values(
        self, test_type: type[TestProcedure[Any, Any]]
    ) -> MotorValues:
        """Return what a test's settings start from, for this motor.

        The motor file's values, with Kt from the latest torque-constant
        run on this bench and motor when there is one (decision 030). If
        reading past runs fails (such as a newer run format) or a saved
        Kt falls outside the test form's bounds, the motor file's
        published value stands and the status bar reports the reason
        (audit F79, F83 and F85).
        """
        self._kt_source: SavedRun | None = None
        try:
            source = latest_run(
                self.controller.root,
                self._rig_info,
                "torque_constant",
                self.controller.unit,
                self._motor.sha256,
            )
        except ValueError as error:
            self._show_status(str(error), error=True)
            return self._motor.values
        values = values_with_kt(self._motor.values, source)
        if values is not self._motor.values:
            try:
                test_type.params(values)
            except ValueError as error:
                self._show_status(str(error), error=True)
                return self._motor.values
            self._kt_source = source
        return values

    def _leave_review(self) -> None:
        if self._saved:
            self._folder = None
            self.readings.setTitle("Live readings")
        self._saved = None
        self.start_button.setText("Start")
        self.saved_header.hide()
        self.plot_window.hide()
        self.saved_result.hide()
        self.saved_plot.hide()
        self.trace_plot.show()
        check = self.chosen_test().name in (
            "rig_check_locked",
            "rig_check_driven",
        )
        self.check_table.setRowCount(0)
        self.check_table.setVisible(check)
        self.check_hint.setVisible(check)
        self.trial_group.setTitle("Rig checks" if check else "Each trial")
        plot = self.chosen_test().live_plot
        self.trial_group.setEnabled(check or plot is not None)
        self.live_plot.setVisible(plot is not None)
        self.no_trials.setVisible(plot is None and not check)
        self.trace_group.setTitle(reading_for(self.chosen_test().trace).title)

    def _open_run(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Open run", str(self.controller.root)
        )
        if folder:
            try:
                self.open_run(Path(folder))
            except (OSError, ValueError) as error:
                self._show_status(str(error), error=True)

    def open_run(self, folder: Path) -> None:
        """Review a folder without applying its equipment or limits."""
        if self._active_run or self.controller.running:
            return
        run = read_saved_run(folder)
        if not run or not isinstance(run.info.get("settings"), dict):
            raise ValueError("Choose a run folder with readable settings.")
        test = test_named(run.test)
        values = run.info["settings"]
        warnings = []
        for name, source in (
            ("motor", self._motor),
            ("rig", self.controller.rig_file),
        ):
            file = folder / f"{name}.toml"
            record = run.info.get(name + "_file", {})
            if (
                isinstance(record, dict)
                and source
                and record.get("sha256") not in (None, source.sha256)
            ):
                warnings.append(f"The {name} hash differs.")
            if not file.is_file():
                warnings.append(f"{file.name} is unavailable.")
            elif (
                not source
                or file.read_text(encoding="utf-8", errors="replace")
                != source.source_text
            ):
                warnings.append(f"{file.name} differs from the current file.")
        if run.bench != self._rig_info.get("type"):
            warnings.append("The bench type has changed.")
        self._forget_run()
        self._activate_unit(run.unit, run.label)
        skipped = self.select_test(test, archived=values)
        if skipped:
            warnings.append(
                "Check adjusted settings: " + ", ".join(skipped) + "."
            )
        try:
            procedure = test.from_params(
                {k: b.value() for k, b in self.param_boxes.items()},
                self.motor_values(test),
            )
            fixed = json.loads(json.dumps(procedure.settings_dict()))
            if values.keys() - fixed.keys() or any(
                values.get(k) != v
                for k, v in fixed.items()
                if k not in self.param_boxes
            ):
                warnings.append("Fixed settings differ. Current values apply.")
        except ValueError as error:
            warnings.append(str(error))
        self._saved = run
        self._refresh_status()
        self._folder = folder
        self.readings.setTitle("Saved run")
        checks = saved_checks(run)
        if (
            test.name in ("rig_check_locked", "rig_check_driven")
            and run.info.get("outcome") == "completed"
            and not checks
        ):
            warnings.append(
                "The check verdicts cannot be reconstructed reliably. "
                "Refer to the recorded fields and original plot."
            )
        self.live_plot.hide()
        self.no_trials.hide()
        self.trace_plot.hide()
        self.trace_group.setTitle("Saved plot")
        self.trial_group.setEnabled(True)
        self.trial_group.setTitle("Saved result")
        self.saved_note.setText(
            f"{run.started:%Y-%m-%d %H:%M}  {folder.name}"
            + ("\n" + " ".join(warnings) if warnings else "")
        )
        if self.source_note.text():
            self.source_note.setText("Settings loaded from the saved run.")
            self.source_note.show()
        self.saved_note.setToolTip(str(folder.resolve()))
        self.saved_note.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.saved_header.show()
        self.saved_result.setHtml(saved_measurements(run))
        self.check_table.setVisible(bool(checks))
        self.saved_result.setVisible(not checks)
        for check in checks:
            self._add_check(check)
        image = QPixmap(str(folder / "plot.png"))
        self.enlarge_button.setVisible(not image.isNull())
        self.original_plot.setPixmap(image)
        self.original_plot.adjustSize()
        self.plot_window.setWindowTitle(f"{test.title} · {folder.name}")
        if image.isNull():
            self.saved_plot.setText("No saved plot is available.")
        else:
            self.saved_plot.setPixmap(
                image.scaled(
                    max(1, self.trace_group.width() - 28),
                    max(1, self.trace_group.height() - 40),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self.saved_plot.show()
        self.start_button.setText("Run again")
        self._show_status(
            " ".join(warnings) or "Saved run. Run again uses current limits.",
            error=bool(warnings),
        )
        self._update_controls()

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
        speed = (
            SPEEDS[self.speed_box.currentIndex()][1]
            if self._is_simulator
            else None
        )
        bench = self._make_bench(speed, test_type.configuration)
        try:
            self.controller.start(procedure, bench)
        except ValueError as error:  # the rig is not set up for it
            self._show_status(str(error), error=True)
            return
        self._leave_review()
        self._step, self._steps = operator_steps(procedure)
        self._active_run = True
        self.readings.setTitle("Live readings")
        self._clear_readings()
        self._clear_plots()
        self._reset_ranges()
        self._folder = None
        self._asking = False
        self.progress.reset()
        self._started_s = time.monotonic()
        self._show_status("Running")
        self._update_controls()

    def _stop(self) -> None:
        """STOP: the drive is disabled at once, then the test ends."""
        try:
            self.controller.stop()
        except Exception as error:
            self._show_status(
                f"STOP could not disable a drive: {error}", error=True
            )

    def _continue(self) -> None:
        """Exclude the complete wait from the next time estimate."""
        self._started_s += time.monotonic() - self._waiting_since
        self.progress.setFormat(self._prior_progress)
        self.run_stack.setCurrentIndex(0)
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
            path = write_datasheet(
                self.controller.root,
                self._motor.published,
                unit=self.controller.unit,
                digest=self._motor.sha256,
                rig=self._rig_info,
                rig_digest=(
                    self.controller.rig_file.sha256
                    if self.controller.rig_file
                    else None
                ),
                printable=True,
            )
        except (OSError, ValueError) as error:
            self._show_status(str(error), error=True)
            return
        self._show_status(f"Datasheet written to {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _tick(self) -> None:
        """Every 50 ms: draw what happened, then show the readings."""
        try:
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
                        self._waiting_since = time.monotonic()
                        self._prior_progress = self.progress.format()
                        self.progress.setFormat("Paused for operator")
                        self._step += 1
                        name = (
                            "Lock angle"
                            if isinstance(step, RelockRotor)
                            else "Step"
                        )
                        self.operator_panel.setTitle(
                            f"{name} {self._step} of {self._steps}"
                        )
                        self.instruction.setText(step.instruction)
                        self.run_stack.setCurrentIndex(1)
                        self._show_status("Waiting for operator.")
                    case Check():
                        self._add_check(message)
                    case Finished(headline, folder, passed):
                        self._asking = False
                        self._active_run = False
                        self.readings.setTitle("Last readings")
                        self._show_status(headline, error=not passed)
                        self._folder = folder
                    case Stopped(reason, folder):
                        self._asking = False
                        self._active_run = False
                        self.readings.setTitle("Last readings")
                        self._show_status(f"Stopped: {reason}", error=True)
                        self._folder = folder
                if isinstance(message, (Finished, Stopped)):
                    if self.progress.format() == "Paused for operator":
                        self.progress.resetFormat()
                    self.run_stack.setCurrentIndex(0)
                    self._refresh_status()
            previewed = self._show_reading()
            if recorded or previewed:
                self._draw_trace()  # once a tick, however many blocks came
            if self.signals_window.isVisible():
                self.signals_window.show_log(self.controller.signals)
        finally:
            self._update_controls()

    def _add_check(self, check: Check) -> None:
        table = self.check_table
        self.check_hint.hide()
        row = table.rowCount()
        table.insertRow(row)
        unit = f" {check.unit}" if check.unit else ""
        band = (
            f"≥ {check.low:.4g}"
            if math.isinf(check.high)
            else f"{check.low:.4g} to {check.high:.4g}"
        )
        for column, text in enumerate(
            (
                check.label,
                f"{check.measured:.4g}{unit}",
                band + unit,
                "Pass" if check.passed else "Fail",
            )
        ):
            item = QTableWidgetItem(text)
            item.setToolTip(check.describe())
            if column in (1, 2):
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            if column == 3:
                dark = self.palette().base().color().lightness() < 128
                colour = (
                    ("#88e7be" if dark else "#14623a")
                    if check.passed
                    else (LIGHT_RED if dark else RED)
                )
                item.setForeground(QColor(colour))
            table.setItem(row, column, item)
        table.resizeRowToContents(row)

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
        so the latest reading shows what happens in between. Preview
        points are added only while a run is active and the reading is
        finite (audit F82 and F84). Returns whether the preview gained
        a reading for the tick to draw.
        """
        state = self.controller.latest_reading()
        if state is None:
            return False
        for name, text in readout(state).items():
            self.readout_values[name].setText(text)
        angle = reading_for(ANGLE_FIELD).name
        self.readout_names[angle].setText(angle_name(state))
        if not self._active_run:
            return False
        value = display_value(state, self._trace_reading)
        if not (math.isfinite(state.t_s) and math.isfinite(value)):
            return False
        return self._trace.add_preview(state.t_s, value)

    def _draw_trace(self) -> None:
        """Draw the record, then the preview after it."""
        self.trace_item.setData(*self._trace.arrays())

    def _update_controls(self) -> None:
        """Allow changes only while no test is running or draining."""
        idle = not (self._active_run or self.controller.running)
        if idle and self.exit_prompt.isVisible():
            self.exit_prompt.reject()
        self.start_button.setEnabled(
            idle and not self._range_error and not self._unit_warning
        )
        waiting = self._asking and not idle
        if waiting and not self.continue_button.isEnabled():
            self.continue_button.setEnabled(True)
            self.continue_button.setFocus()
        self.continue_button.setEnabled(waiting)
        self.open_button.setEnabled(idle)
        self.reset_button.setEnabled(idle)
        self.unit_box.setEnabled(idle)
        self.add_button.setEnabled(idle)
        self.motor_button.setEnabled(idle)
        self.new_motor.setEnabled(idle)
        self.setup_box.setEnabled(idle)
        self.test_box.setEnabled(idle)
        self.speed_box.setEnabled(idle)
        for box in self.param_boxes.values():
            box.setEnabled(idle)
        self.folder_button.setEnabled(idle and self._folder is not None)
        self.datasheet_button.setEnabled(idle and not self._unit_warning)

    def _clear_plots(self) -> None:
        self.live_points = ([], [])
        self._trace = TracePoints()
        self.points_item.setData([], [])
        self.trace_item.setData([], [])

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setToolTip(text)
        window = self.palette().color(QPalette.ColorRole.Window).name()
        self.status.setStyleSheet(error_style(window) if error else "")


def saved_measurements(run: SavedRun) -> str:
    """Show the reported quantities first, then the source fields."""
    outcome = escape(str(run.info.get("outcome", "interrupted")))
    parts = [f"<b>{outcome.capitalize()}</b>"]
    if run.summary:
        parts.append('<table cellpadding="5" width="100%">')
        try:
            for row in test_named(run.test).datasheet_rows(run.summary):
                result = with_cradle(run, row)
                value = escape(with_interval(result.value, result.u95))
                parts.append(
                    f"<tr><td>{escape(result.label)}</td>"
                    f'<td align="right"><b>{value}</b> '
                    f"{escape(result.unit)}</td></tr>"
                )
        except KeyError, ValueError, TypeError, ArithmeticError:
            parts.append("<tr><td>Only raw fields are available.</td></tr>")
        parts.append("</table><p><b>Recorded fields</b></p>")
        parts.extend(
            f"{escape(k)} = {escape(str(v))}<br>"
            for k, v in run.summary.items()
        )
    return "".join(parts)


class MotorEditor(QDialog):
    """Collect a new direct-drive motor file without assumed ratings."""

    def __init__(self, window: MainWindow) -> None:
        """Offer the required values and conventions of decision 030."""
        super().__init__(window)
        self.owner = window
        self.setWindowTitle("New motor file")
        self.resize(570, 650)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "For another unit of the same model, use Add unit. "
            "A new model needs its own ratings and limits. "
            "Only the ODrive BotWheel can run on the simulator."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        form = QFormLayout(panel)
        form.setVerticalSpacing(8)
        self.fields: dict[str, QLineEdit] = {}
        self.conventions: dict[str, QComboBox] = {}

        def entry(key: str, label: str) -> None:
            box = QLineEdit()
            box.setAccessibleName(label)
            self.fields[key] = box
            row = QHBoxLayout()
            row.addWidget(box)
            if key in CONVENTIONS:
                choice = QComboBox()
                choice.setAccessibleName(label + " convention")
                choice.addItems(list(CONVENTIONS[key]))
                self.conventions[key] = choice
                row.addWidget(choice)
            form.addRow(label, row)

        entry("name", "Model")
        entry("source", "Source and assumptions")
        entry("encoder_counts", "Counts per revolution")
        self.ratings = {
            "kt_nm_a": ("Torque constant", "N·m/A"),
            "kv_rpm_v": ("Speed constant", "rpm/V"),
            "phase_resistance_ohm": ("Phase resistance", "Ω"),
            "pole_pairs": ("Pole pairs", ""),
        }
        for key, (label, unit) in self.ratings.items():
            entry(key, f"{label} ({unit})" if unit else label)
        form.addRow(QLabel("<b>Operating limits</b>"))
        self.limits = {
            "continuous_current_a": "Continuous phase peak (A)",
            "peak_current_a": "Maximum phase peak (A)",
            "peak_time_s": "Time at maximum (s)",
            "max_temp_c": "Winding temperature (°C)",
            "max_speed_rad_s": "Maximum speed (rad/s)",
            "min_bus_v": "Minimum bus voltage (V)",
            "max_bus_v": "Maximum bus voltage (V)",
            "max_call_gap_s": "Maximum call gap (s)",
        }
        for key, label in self.limits.items():
            entry(key, label)
        self.direct = QCheckBox("Direct drive with a winding thermistor")
        layout.addWidget(self.direct)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet(
            error_style(self.palette().window().color().name())
        )
        layout.addWidget(self.error)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton("Save new file…")
        self.save.clicked.connect(self._save)
        buttons.addWidget(self.save)

    def _content(self) -> str:
        values = {key: box.text().strip() for key, box in self.fields.items()}
        for key, box in self.fields.items():
            try:
                if values[key] and key in ("name", "source"):
                    continue
                if key == "encoder_counts":
                    values[key] = str(int(values[key]))
                else:
                    values[key] = str(float(values[key]))
            except ValueError:
                box.setFocus()
                raise ValueError(
                    f"Check the entry for {box.accessibleName()}."
                ) from None
        if not self.direct.isChecked():
            raise ValueError(
                "Direct drive and a winding thermistor are required."
            )
        lines = [
            f"name = {json.dumps(values['name'], ensure_ascii=False)}",
            f"source = {json.dumps(values['source'], ensure_ascii=False)}",
        ]
        for key, (label, unit) in self.ratings.items():
            lines.extend(
                [
                    "",
                    "[[published]]",
                    f'key = "{key}"',
                    f'label = "{label}"',
                    f'unit = "{unit}"',
                    f"value = {values[key]}",
                ]
            )
            if key in self.conventions:
                name = self.conventions[key].currentText()
                lines.append(f'convention = "{name}"')
        lines.extend(
            [
                "",
                "[motor]",
                f"encoder_counts = {values['encoder_counts']}",
                "gear_ratio = 1",
                "thermistor = true",
                "",
                "[limits]",
            ]
        )
        lines.extend(f"{key} = {values[key]}" for key in self.limits)
        return "\n".join(lines) + "\n"

    def _save(self) -> None:
        try:
            content = self._content()
            parse_motor(content, "New motor")
            path, _ = QFileDialog.getSaveFileName(
                self, "New motor file", "", "Motor files (*.toml)"
            )
            if not path:
                return
            file = Path(path)
            if file.suffix.lower() != ".toml":
                file = Path(path + ".toml")
            with file.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
        except FileExistsError:
            self.error.setText("That file exists. Choose a new file name.")
            return
        except (ValueError, OSError) as error:
            self.error.setText(str(error))
            return
        self.accept()
        self.owner._load_motor(file, created=True)


class GuideWindow(QDialog):
    """The guide beside the window: motorbench, the rig day, each test.

    Its pages come from ``guide.md`` and are shown as HTML, with their
    figures, subscripts and links (decisions 033 and 034). The list on
    the left holds the general pages, then each setup with its tests
    under it, in the window's order. Links open in the web browser.

    Attributes:
        tree: The list of pages.
        text: The page shown.
        shown: The title of the page shown.
    """

    def __init__(
        self, pages: Mapping[str, GuidePage], parent: QWidget | None = None
    ) -> None:
        """Build the guide on its first page.

        Args:
            pages: The guide's pages, by title.
            parent: The window it opens beside.
        """
        super().__init__(parent)
        self.setWindowTitle("motorbench guide")
        self.resize(1060, 760)
        self._pages = dict(pages)
        self._base = package_dir()
        self._items: dict[str, QTreeWidgetItem] = {}
        self.shown = ""
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setMinimumWidth(145)
        self.tree.setAccessibleName("Guide pages")
        self.tree.setStyleSheet("QTreeWidget::item {padding: 4px 1px;}")
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Find on this page (Ctrl+F)")
        self.search.setAccessibleName("Find on this page")
        self.search.setMinimumHeight(28)
        self.match_count = QLabel()
        self.previous_match = QPushButton("↑")
        self.next_match = QPushButton("↓")
        self._matches: list[QTextCursor] = []
        self._match_index = 0
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        bar.addWidget(self.match_count)
        for button, direction, label in (
            (self.previous_match, -1, "Previous match (Shift+F3)"),
            (self.next_match, 1, "Next match (F3)"),
        ):
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setFixedWidth(36)
            button.setAutoDefault(False)
            button.setEnabled(False)
            button.clicked.connect(partial(self._move_match, direction))
            bar.addWidget(button)
        self.search.textChanged.connect(self._find)
        self.search.returnPressed.connect(partial(self._move_match, 1))
        for key, action in (
            ("Ctrl+F", self._focus_search),
            ("F3", partial(self._move_match, 1)),
            ("Shift+F3", partial(self._move_match, -1)),
        ):
            QShortcut(QKeySequence(key), self).activated.connect(action)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setAccessibleName("Guide content")
        self.text.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        )
        self.text.document().setDocumentMargin(18)
        dark = self.palette().base().color().lightness() < 128
        accent = "#8ddcdc" if dark else "#075e68"
        rule = "#536673" if dark else "#b5c7ce"
        self.text.document().setDefaultStyleSheet(
            "h2 {font-size: 21px; margin: 0 0 12px;}"
            f"h3 {{font-size: 16px; color: {accent}; margin: 18px 0 5px;}}"
            "p, li {line-height: 135%; margin: 4px 0 9px;}"
            'p[align="center"] {line-height: 100%;}'
            f"th, td {{border: 1px solid {rule}; padding: 6px;}}"
            f"a {{color: {accent};}}"
        )
        for title in GENERAL_PAGES:
            self._add(None, title, title)
        for number, (heading, tests) in enumerate(TEST_GROUPS, start=1):
            group = self._add(None, f"{number}. {heading}", heading)
            for test_type in tests:
                self._add(group, test_type.title, test_type.title)
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(self._item_chosen)
        column = QWidget()
        index = QVBoxLayout(column)
        index.setContentsMargins(0, 0, 0, 0)
        index.addLayout(bar)
        index.addWidget(self.text)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.setHandleWidth(9)
        split.addWidget(self.tree)
        split.addWidget(column)
        split.setSizes([GUIDE_TREE_WIDTH, 760])
        split.setStretchFactor(1, 1)
        layout = QHBoxLayout(self)
        layout.addWidget(split)
        split.splitterMoved.connect(self._fit)
        self._resize = QTimer(self)
        self._resize.setSingleShot(True)
        self._resize.timeout.connect(self._fit)
        self.show_page(GENERAL_PAGES[0])

    def show_page(self, title: str) -> None:
        """Show a page, and mark it in the list."""
        self.search.clear()
        self.tree.setCurrentItem(self._items[title])
        self.tree.scrollToItem(self._items[title])
        self._show_text(title)

    def _add(
        self, group: QTreeWidgetItem | None, label: str, title: str
    ) -> QTreeWidgetItem:
        """Add a page to the list, at the top or under a setup."""
        item = QTreeWidgetItem([label])
        item.setData(0, Qt.ItemDataRole.UserRole, title)
        if group is None:
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            self.tree.addTopLevelItem(item)
        else:
            group.addChild(item)
        self._items[title] = item
        return item

    def _item_chosen(
        self, item: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        """The operator chose a page in the list."""
        if item is not None:
            self._show_text(str(item.data(0, Qt.ItemDataRole.UserRole)))

    def _show_text(self, title: str) -> None:
        if title != self.shown:
            self.search.clear()
            self.shown = title
            self._fit()
            self.text.verticalScrollBar().setValue(0)

    def _focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _find(self, query: str) -> None:
        self._matches.clear()
        self._match_index = 0
        document = self.text.document()
        cursor = QTextCursor(document)
        while query.strip():
            cursor = document.find(query, cursor)
            if cursor.isNull():
                break
            self._matches.append(cursor)
        self.previous_match.setEnabled(len(self._matches) > 1)
        self.next_match.setEnabled(len(self._matches) > 1)
        if self._matches:
            self._move_match(0)
        else:
            self.text.setExtraSelections([])
            self.match_count.setText("No matches" if query.strip() else "")

    def _move_match(self, step: int) -> None:
        if not self._matches:
            return
        count = len(self._matches)
        self._match_index = (self._match_index + step) % count
        self.match_count.setText(f"{self._match_index + 1} of {count}")
        match = QTextEdit.ExtraSelection()
        match.cursor = self._matches[self._match_index]
        match.format.setBackground(QColor("#ffe087"))
        match.format.setForeground(QColor("#162d39"))
        self.text.setExtraSelections([match])
        cursor = QTextCursor(match.cursor)
        cursor.clearSelection()
        self.text.setTextCursor(cursor)
        self.text.ensureCursorVisible()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        """Fit the illustration after the page width settles."""
        super().resizeEvent(event)
        self._resize.start(40)

    def _fit(self) -> None:
        bar = self.text.verticalScrollBar()
        fraction = bar.value() / max(1, bar.maximum())
        width = max(80, self.text.viewport().width() - 42)
        page = page_html(self._pages[self.shown], self._base)
        self.text.setHtml(
            re.sub(
                r'width="(\d+)"',
                lambda m: f'width="{min(width, int(m[1]))}"',
                page,
            )
        )
        bar.setValue(round(fraction * bar.maximum()))
        if self.search.text():
            previous = self._match_index
            self._find(self.search.text())
            self._move_match(previous)


class SignalsWindow(QDialog):
    """A diagram of the rig's boards and links, with the latest signals.

    The window refreshes it every 50 ms while it is open (decision 034).
    An arrow is highlighted while messages pass along it, and a board
    that the last test did not use is drawn dashed.

    Attributes:
        bench: Which bench served the last run, or that none has run.
        diagram: The diagram, drawn from SVG.
        svg: The SVG last drawn.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Build the view, before any run."""
        super().__init__(parent)
        self.setWindowTitle("motorbench signals")
        caption = QLabel(SIGNALS_CAPTION)
        caption.setWordWrap(True)
        self.bench = QLabel()
        self.diagram = QSvgWidget()
        width, height = diagram_size()
        self.diagram.setFixedSize(
            round(width * DIAGRAM_SCALE), round(height * DIAGRAM_SCALE)
        )
        self.svg = ""
        self._log: SignalLog | None = None
        self._tracker = ActivityTracker()
        layout = QVBoxLayout(self)
        self.bench.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.bench.setWordWrap(True)
        layout.addWidget(self.bench)
        layout.addWidget(caption)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        scroll = QScrollArea()
        scroll.setWidget(self.diagram)
        self.resize(self.diagram.width() + 50, self.diagram.height() + 130)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tabs.addTab(scroll, "Connections")
        self.details = QTableWidget(len(DEVICES), 5)
        self.details.setAccessibleName("Latest device signals")
        self.details.setHorizontalHeaderLabels(
            ["Device", "Last command", "Sent", "Last response", "Returned"]
        )
        self.details.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.details.setAlternatingRowColors(True)
        self.details.verticalHeader().hide()
        self.details.verticalHeader().setMinimumSectionSize(38)
        head = self.details.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 3):
            head.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        head.setMinimumSectionSize(74)
        head.sectionResized.connect(self.details.resizeRowsToContents)
        self._snapshot: tuple[DeviceSignals, ...] = ()
        tabs.addTab(self.details, "Latest values")
        self.show_log(None)

    def show_log(
        self, log: SignalLog | None, now: float | None = None
    ) -> None:
        """Draw a run's signals, or the rig alone before any run.

        Args:
            log: The last run's log, or None before the first run.
            now: The time of the snapshot (s); the monotonic clock if
                not given.
        """
        if log is not self._log:
            self._log = log
            self._tracker = ActivityTracker()
        if log is None:
            self.bench.setText(NO_RUN)
            rows: tuple[DeviceSignals, ...] = tuple(
                DeviceSignals(device, True, NOTHING_YET, NOTHING_YET, 0, 0)
                for device in DEVICES
            )
            bench = "No run yet"
        else:
            self.bench.setText(bench_text(log.bench_type))
            rows = log.snapshot()
            bench = bench_name(log.bench_type)
        if self._snapshot != rows:
            self._snapshot = rows
            for index, row in enumerate(rows):
                cells = (
                    row.device.name,
                    row.sent if row.in_use else "Unused",
                    f"{row.sent_count:,}",
                    row.received if row.in_use else "Unused",
                    f"{row.received_count:,}",
                )
                for column, value in enumerate(cells):
                    item = self.details.item(index, column)
                    if item is None:
                        item = QTableWidgetItem()
                        self.details.setItem(index, column, item)
                    if item.text() != value:
                        item.setText(value)
                        item.setToolTip(value)
            self.details.resizeRowsToContents()
        moment = time.monotonic() if now is None else now
        traffic = self._tracker.update(rows, moment)
        svg = diagram_svg(rows, traffic, self._colours(), bench)
        if svg != self.svg:
            self.svg = svg
            self.diagram.load(QByteArray(svg.encode("utf-8")))

    def _colours(self) -> Colours:
        """Take the diagram's colours from the window's palette."""
        palette = self.palette()
        role = QPalette.ColorRole
        return Colours(
            text=palette.color(role.WindowText).name(),
            muted=(
                "#536473"
                if palette.base().color().lightness() > 128
                else "#bdcad5"
            ),
            accent=palette.color(role.Highlight).name(),
            surface=palette.color(role.Base).name(),
            font=self.font().family(),
        )


def blended(colour: QColor, under: QColor) -> str:
    """Return a colour as drawn over another, by its alpha, as #rrggbb.

    The palette's placeholder text is often black at half opacity, which
    SVG would draw as black without the blend.
    """
    alpha = colour.alphaF()
    pairs = (
        (colour.redF(), under.redF()),
        (colour.greenF(), under.greenF()),
        (colour.blueF(), under.blueF()),
    )
    channels = [round(255 * (alpha * a + (1 - alpha) * b)) for a, b in pairs]
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def bench_name(bench_type: str) -> str:
    """Return the name of the bench that served a run's calls."""
    return "Simulator" if bench_type == "simulator" else bench_type.title()


def bench_text(bench_type: str) -> str:
    """Describe the bench that served the last run's calls."""
    if bench_type == "simulator":
        return "The simulated BotWheel served the latest test."
    return f"The bench of type {bench_type!r} served the latest test."


def place_of(test_type: type[TestProcedure[Any, Any]]) -> tuple[int, int]:
    """Return a test's setup and its place among that setup's tests."""
    for group, (_, tests) in enumerate(TEST_GROUPS):
        if test_type in tests:
            return group, tests.index(test_type)
    raise ValueError(f"{test_type.title} is in no setup of TEST_GROUPS")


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
        ValueError: If the file cannot be used, saying why.
    """
    motor = BOTWHEEL if path is None else load_motor(path)
    if motor.name != BOTWHEEL.name:
        raise ValueError(
            f"The simulator models the {BOTWHEEL.name} only and cannot"
            f" stand in for the {motor.name}."
        )
    return motor


def main(
    argv: Sequence[str] | None = None,
    *,
    bench_factory: RigBenchFactory | None = None,
    session_path: Path | None = None,
) -> int:
    """Open the window on the simulated bench or a configured rig bench.

    ``--motor`` gives a motor file for the published values and the
    limits (decision 024), and ``--rig`` a rig file for the bench's
    setup (decision 031). When ``bench_factory`` is supplied for a
    non-simulator bench, any valid motor file is accepted (audit F85).
    Options this does not know go to Qt.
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
    parser.add_argument(
        "--fresh", action="store_true", help="Bypass saved preferences."
    )
    args, qt_args = parser.parse_known_args(argv)
    session = (
        None if args.fresh else session_settings(session_path or SESSION_FILE)
    )
    warnings = []

    def load_file[T](
        key: str, path: Path | None, loader: Callable[[Path], T], default: T
    ) -> tuple[T, Path | None]:
        if path is not None:
            return loader(path), path
        saved = session.value(key) if session else None
        if saved:
            try:
                return loader(Path(str(saved))), Path(str(saved))
            except ValueError:
                warnings.append(
                    f"Saved {key} file unavailable. Using the default."
                )
        return default, None

    try:
        rig_file, rig_path = load_file(
            "rig", args.rig, load_rig, SIMULATED_RIG
        )
        make_bench: BenchFactory
        if bench_factory is None:
            motor, motor_path = load_file(
                "motor", args.motor, simulated_motor, BOTWHEEL
            )

            def sim_bench(
                speed: float | None, configuration: Configuration
            ) -> Bench:
                seed = 0
                if window._saved:
                    rig = window._saved.info.get("rig")
                    if isinstance(rig, dict):
                        value = rig.get("seed")
                        if isinstance(value, int) and value >= 0:
                            seed = value
                return SimBench(
                    configuration=configuration, speed=speed, seed=seed
                )

            make_bench = sim_bench
            rig_info: Mapping[str, object] = SimBench().describe()
        else:
            motor, motor_path = load_file(
                "motor", args.motor, load_motor, BOTWHEEL
            )
            make_bench, rig_info = bench_factory(rig_file, motor)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    existing = QApplication.instance()
    qt_app = (
        existing
        if isinstance(existing, QApplication)
        else QApplication([sys.argv[0], *qt_args])
    )
    controller = RunController(
        Path("runs"), motor.limits, motor=motor, rig_file=rig_file
    )
    window = MainWindow(
        controller,
        make_bench,
        motor,
        rig_info=rig_info,
        bench_factory=bench_factory,
        motor_path=motor_path,
        rig_path=rig_path,
        session=session,
    )
    if warnings:
        window._show_status(" ".join(warnings), error=True)
    window.show()
    return qt_app.exec()
