"""Run folders: everything a run produced, saved as it happens.

Implements decision 005. A ``Run`` (or ``record_run()``) creates a
folder named ``<date>_<time>_<test>``, writes the test conditions to
``run.json``, saves every event as it arrives, then adds
``summary.json`` and ``plot.png``. If the run crashes or is stopped,
everything up to that point is already on disk, and ``run.json`` says
how it ended. Every recorded run goes through ``SafeDrive`` (decision
006). ``completed_runs()`` reads the folders back.

A writer thread saves the events, so the test's loops never wait for
the disk, and ``run.json`` records how late the loops' ticks woke
(decision 029).

A test whose cradle readings come corrected reads them through the
latest cradle calibration on the same cradle setup, and ``run.json``
says which (decisions 019 and 031).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import csv
import itertools
import json
import math
import os
import platform
import queue
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from importlib import metadata
from itertools import islice
from pathlib import Path
from typing import Any, TextIO, cast

from motorbench import __version__
from motorbench.cradle import (
    CalibratedTorqueSensor,
    CradleCalibration,
    GuardedTorqueSensor,
)
from motorbench.events import (
    AbsorberStates,
    AngleSamples,
    CurrentSamples,
    DriveStates,
    Event,
    EventSink,
    FanOut,
    TorqueSamples,
    TrialRow,
    VoltageSamples,
)
from motorbench.interfaces import STATE_FIELDS, state_values
from motorbench.motors import MotorFile, MotorValues
from motorbench.procedure import Rig, TestProcedure
from motorbench.rigs import CradleSetup, RigFile
from motorbench.safety import SafeDrive, SafetyLatch, SafetyLimits

RUN_FORMAT = 2
"""The format of ``run.json`` this version writes (audit item DAT-1).

1: every folder from before the key, v0.1.0 to v0.23.0; they read as
before. 2: adds ``format`` itself, with the rig file (decision 031).
A reader refuses a format newer than its own rather than misread it.
"""

CURRENT_CONVENTION = "ODrive: q-axis current equals the peak phase current"
"""Recorded in every run, since Kt depends on the current convention."""

STATE_COLUMNS = STATE_FIELDS
"""The columns of ``drive_states.csv``: a drive reading's fields."""


WRITE_QUEUE_EVENTS = 256
"""Events waiting for the writer before ``emit()`` waits for it.

Bounded, as Lecture 21 (slide 13) bounds a logger's ring buffer, so a
slow disk slows the test rather than filling the memory.
"""

ROWS_PER_WRITE = 50
"""Rows the writer formats between chances for the test to run.

Python runs one thread at a time. A 60,000-row block written at once
held the test's thread for 0.13 to 0.3 s; in pieces of 50 rows, with
``SWITCH_INTERVAL_S``, the writer runs between the test's 1 ms ticks
without making them later (decision 029).
"""

SWITCH_INTERVAL_S = 1e-4
"""Python's thread switch interval during a real-time run, in seconds.

Python's default, 5 ms, lets the writer keep a waking test waiting
that long: 1 ms ticks then woke up to 54 ms late. At 0.1 ms they woke
no later than with nothing written (decision 029). A simulated run
going as fast as it can keeps the default: its ticks cannot be late,
and the extra switching would slow it.
"""

_CLOSE = object()
"""Put on the queue to end the writer."""

type _Job = tuple[str, tuple[str, ...], Callable[[], Iterable[Iterable[Any]]]]
"""A CSV file's name, its columns, and how to make the rows to add."""


class RunFolder(EventSink):
    """Saves each event to a CSV file in one run's folder.

    The test's thread only queues each event; a writer thread formats
    and writes it, so the disk's delays and the formatting stay out of
    the test's loops (Lecture 21, slides 11 and 13; decision 029).
    Files are written in the order the events came, and flushed after
    each, so a crash still leaves what came before on disk.
    """

    def __init__(self, path: Path) -> None:
        """Create the folder and start its writer.

        Raises:
            FileExistsError: If the folder already exists, so an
                earlier run is never overwritten.
        """
        path.mkdir(parents=True)
        self.path = path
        self._files: dict[str, TextIO] = {}
        self._columns: dict[str, tuple[str, ...]] = {}
        self._queue: queue.Queue[_Job | object] = queue.Queue(
            maxsize=WRITE_QUEUE_EVENTS
        )
        self._error: BaseException | None = None
        self._writer = threading.Thread(
            target=self._write_all, name=f"writer {path.name}", daemon=True
        )
        self._writer.start()

    def emit(self, event: Event) -> None:
        """Queue the event's data for its CSV file.

        Raises:
            ValueError: If the columns differ from the file's header.
            OSError: If the writer failed on an earlier event, such as
                with the disk full.
        """
        self._raise_if_failed()
        job = self._job(event)
        if job is None:
            return
        name, columns, _ = job
        known = self._columns.setdefault(name, columns)
        if columns != known:
            raise ValueError(f"{name} has columns {known}")
        self._queue.put(job)

    def write_json(self, name: str, data: Mapping[str, object]) -> None:
        """Write ``data`` atomically to a JSON file (audit F78)."""
        target = self.path / name
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path,
                prefix=f".{name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                tmp_path = Path(file.name)
                json.dump(data, file, indent=2)
                file.write("\n")
                file.flush()
            os.replace(tmp_path, target)
            tmp_path = None
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def close(self) -> BaseException | None:
        """Write what is queued, then close every CSV file.

        Safe to call more than once. Every open handle is closed even if
        closing one raises ``OSError``; the first error is stored and
        returned rather than raised (audit F78).

        Returns:
            The writer's error, if writing or closing failed, else None.
            It is returned rather than raised, so that a run already
            ending with an error keeps that one.
        """
        if self._writer.is_alive():
            self._queue.put(_CLOSE)
            self._writer.join()
        for file in list(self._files.values()):
            try:
                file.close()
            except OSError as error:
                if self._error is None:
                    self._error = error
        self._files.clear()
        return self._error

    @staticmethod
    def _job(event: Event) -> _Job | None:
        """Return what to write for an event, or None for none."""
        match event:
            case TorqueSamples(series):
                return (
                    "torque_samples.csv",
                    ("t_s", "torque_nm"),
                    lambda: zip(
                        series.t_s.tolist(),
                        series.torque_nm.tolist(),
                        strict=True,
                    ),
                )
            case CurrentSamples(series):
                return (
                    "current_samples.csv",
                    ("t_s", "current_a"),
                    lambda: zip(
                        series.t_s.tolist(),
                        series.current_a.tolist(),
                        strict=True,
                    ),
                )
            case VoltageSamples(series):
                return (
                    "voltage_samples.csv",
                    ("t_s", "voltage_v"),
                    lambda: zip(
                        series.t_s.tolist(),
                        series.voltage_v.tolist(),
                        strict=True,
                    ),
                )
            case AngleSamples(series):
                return (
                    "angle_samples.csv",
                    ("t_s", "angle_rad"),
                    lambda: zip(
                        series.t_s.tolist(),
                        series.angle_rad.tolist(),
                        strict=True,
                    ),
                )
            case DriveStates(states):
                return (
                    "drive_states.csv",
                    STATE_COLUMNS,
                    lambda: map(state_values, states),
                )
            case AbsorberStates(states):
                return (
                    "absorber_states.csv",
                    STATE_COLUMNS,
                    lambda: map(state_values, states),
                )
            case TrialRow(values):
                return ("trials.csv", tuple(values), lambda: [values.values()])
        return None  # Progress: only the GUI needs it

    def _raise_if_failed(self) -> None:
        """Raise the writer's error, if it has failed."""
        if self._error is not None:
            raise OSError(
                f"Writing the run folder {self.path} failed: {self._error}"
            ) from self._error

    def _write_all(self) -> None:
        """Write each queued job in turn, until told to stop.

        After a failure the rest are taken off the queue unwritten, so
        the test never waits on a writer that has stopped.
        """
        while (job := self._queue.get()) is not _CLOSE:
            if self._error is None:
                try:
                    self._write(*cast(_Job, job))
                except Exception as error:  # reported by emit and close
                    self._error = error

    def _write(
        self,
        name: str,
        columns: tuple[str, ...],
        rows: Callable[[], Iterable[Iterable[Any]]],
    ) -> None:
        """Add rows to a CSV file, the header first on first use."""
        file = self._files.get(name)
        if file is None:
            file = (self.path / name).open("w", newline="", encoding="utf-8")
            self._files[name] = file
            csv.writer(file).writerow(columns)
        writer = csv.writer(file)
        made = iter(rows())
        while batch := list(islice(made, ROWS_PER_WRITE)):
            writer.writerows(batch)
        file.flush()


def check_unit(
    unit: str, label: str = "", *, existing: Iterable[str] = ()
) -> None:
    """Keep IDs distinct on case-insensitive drives (decision 035)."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", unit):
        raise ValueError(
            "The unit ID must start with a letter or digit. Use up to"
            " 40 ASCII letters, digits, hyphens or underscores."
        )
    if label and (not label.isprintable() or len(label) > 60):
        raise ValueError("Use at most 60 printable characters for the label.")
    matches = {name for name in existing if name.lower() == unit.lower()}
    if len(matches) > 1:
        raise ValueError(
            f"Separate the archives for {', '.join(sorted(matches))}."
            " Their unit IDs differ only in case."
        )
    if matches and unit not in matches:
        raise ValueError(
            f"Use the existing unit ID {matches.pop()} or a distinct ID."
            " IDs that differ only in case share a datasheet filename."
        )


def check_archive_unit(root: Path, unit: str, label: str = "") -> None:
    """Reject aliases before the test starts or writes any data."""
    check_unit(unit, label, existing=("unassigned",))
    if unit != "unassigned" and root.is_dir():
        check_unit(unit, existing=(r.unit for r in saved_runs(root)))


class Run[DataT, ResultT]:
    """One protected, recorded run of a procedure.

    Made in one thread and executed in another (the window's worker,
    decision 004), so that ``stop()`` can act while the test runs.

    Attributes:
        procedure: The test.
        limits: The limits in force: the motor's, tightened by the test.
        absorber_limits: The absorber's limits in force, or None if
            the rig has no absorber.
        drive: The motor's protected drive. The window shows its last
            reading.
        latch: Shared by the run's drives: a trip in one, or STOP,
            disables them all (decision 007).
        calibration: The cradle calibration its readings are corrected
            by, or None: the test reads the cradle raw, or the cradle
            has no calibration on this rig and motor (decision 019).
        folder: The run folder, once ``execute()`` has made it.
    """

    def __init__(
        self,
        procedure: TestProcedure[DataT, ResultT],
        rig: Rig,
        root: Path,
        *,
        rig_info: Mapping[str, object],
        limits: SafetyLimits,
        absorber_limits: SafetyLimits | None = None,
        sinks: Sequence[EventSink] = (),
        motor: MotorFile | None = None,
        rig_file: RigFile | None = None,
        unit: str = "unassigned",
        unit_label: str = "",
    ) -> None:
        """Prepare the run. Nothing moves until ``execute()``.

        Args:
            unit: Identifier of the motor unit.
            unit_label: Optional description of the unit.
            procedure: The test to run.
            rig: The devices to run it on.
            root: Folder to create the run folder in, such as ``runs``.
            rig_info: Description of the rig, for ``run.json``.
            limits: The motor's safety limits. The test may tighten
                them (decision 006).
            absorber_limits: The absorber's safety limits, needed if
                the rig has one. The test may tighten them too.
            sinks: Extra listeners, such as the GUI.
            motor: The motor file the limits came from, named in
                ``run.json`` with its hash (audit item DAT-4).
            rig_file: How the bench is set up (decision 031): its supply
                narrows the motor's bus window, its cradle decides which
                calibration applies and when the cradle overloads, and
                ``run.json`` names it.

        Raises:
            ValueError: If the rig is not set up for the test, has an
                absorber but no limits for it, or a setting is above the
                motor's limits. No folder is made.
        """
        check_archive_unit(root, unit, unit_label)
        self._unit = {"id": unit, "label": unit_label}
        if rig_file is not None:
            rig = replace(
                rig,
                absorber_kt_nm_a=(
                    rig.absorber_kt_nm_a
                    if rig_file.absorber_kt_nm_a is None
                    else rig_file.absorber_kt_nm_a
                ),
                absorber_max_load_nm=(
                    rig.absorber_max_load_nm
                    if rig_file.absorber_max_load_nm is None
                    else rig_file.absorber_max_load_nm
                ),
            )
        procedure.check_rig(rig)
        self.procedure = procedure
        if rig_file is not None:
            limits = rig_file.motor_limits(limits)
            if absorber_limits is None:
                absorber_limits = rig_file.absorber_limits
        self.limits = limits.strictest(procedure.safety_limits(limits))
        motor_values = motor.values if motor else procedure.fallback_motor
        if motor_values is not None:
            motor_values = replace(
                motor_values,
                min_bus_v=self.limits.min_bus_v,
                continuous_current_a=min(
                    motor_values.continuous_current_a,
                    self.limits.continuous_current_a,
                ),
            )
        procedure.check_limits(self.limits, motor_values)
        timeout_s = (
            math.inf if rig_file is None else rig_file.reading_timeout_s
        )
        if rig_file is not None and rig_file.interlocks:
            if rig.interlocks is None:
                raise ValueError(
                    f"The rig file {rig_file.name!r} says the bench has"
                    " interlocks, but the rig gives none: connect the hub."
                )
        self.latch = SafetyLatch()
        self.drive = SafeDrive(
            rig.drive,
            rig.clock,
            self.limits,
            latch=self.latch,
            reading_timeout_s=timeout_s,
        )
        self.absorber_limits: SafetyLimits | None = None
        absorber: SafeDrive | None = None
        if rig.absorber is not None:
            if absorber_limits is None:
                raise ValueError(
                    "The rig has an absorber but no limits for it: give"
                    " them in the rig file's [absorber.limits] table."
                )
            self.absorber_limits = absorber_limits.strictest(
                procedure.absorber_safety_limits(absorber_limits, motor_values)
            )
            absorber = SafeDrive(
                rig.absorber,
                rig.clock,
                self.absorber_limits,
                latch=self.latch,
                name="absorber",
                reading_timeout_s=timeout_s,
            )
        cradle = None if rig_file is None else rig_file.cradle
        self.calibration: CradleCalibration | None = None
        if procedure.calibrated_cradle:
            self.calibration = latest_calibration(
                root,
                rig_info,
                cradle,
                datetime.now().astimezone(),
                positive=None if rig_file is None else rig_file.positive,
            )
        self._guard: GuardedTorqueSensor | None = None
        torque = rig.torque
        if cradle is not None:
            torque = GuardedTorqueSensor(
                torque,
                cradle.full_scale_nm,
                self.latch.trip,
                rig.clock,
                timeout_s,
            )
            self._guard = torque
        if self.calibration is not None:
            torque = CalibratedTorqueSensor(torque, self.calibration)
        self.folder: Path | None = None
        self._rig = replace(
            rig,
            drive=self.drive,
            absorber=absorber,
            torque=torque,
            cradle_resolution_nm=(
                rig.cradle_resolution_nm
                if cradle is None
                else cradle.resolution_nm
            ),
        )
        self._root = root
        self._rig_info = dict(rig_info)
        self._sinks = tuple(sinks)
        self._motor = motor
        self._rig_file = rig_file

    def execute(self) -> tuple[ResultT, Path]:
        """Run the test, saving everything to a new run folder.

        Returns:
            The result, and the run folder's path.
        """
        procedure = self.procedure
        started = datetime.now().astimezone()
        name = f"{started:%Y-%m-%d_%H%M%S}_{procedure.name}"
        folder = _make_folder(self._root, name)
        self.folder = folder.path
        info: dict[str, object] = {
            "format": RUN_FORMAT,
            "test": procedure.name,
            "unit": self._unit,
            "settings": procedure.settings_dict(),
            "rig": self._rig_info,
            "configuration": self._rig.configuration,
            "limits": asdict(self.limits),
            "absorber_limits": (
                None
                if self.absorber_limits is None
                else asdict(self.absorber_limits)
            ),
            "current_convention": CURRENT_CONVENTION,
            "motorbench_version": __version__,
            "git_commit": git_commit(),
            "python_version": platform.python_version(),
            "packages": package_versions(),
            "started": started.isoformat(timespec="seconds"),
        }
        if self._rig_file is not None:
            info["rig_file"] = self._rig_file.record()
        if self._motor is not None:
            info["motor_file"] = {
                "name": self._motor.name,
                "sha256": self._motor.sha256,
            }
        if procedure.calibrated_cradle:
            info["cradle_calibration"] = (
                None if self.calibration is None else asdict(self.calibration)
            )
        folder.write_json("run.json", info)
        outcome = "interrupted"
        clock = self._rig.clock
        first_tick = len(clock.lateness)
        switch_s = sys.getswitchinterval()
        if clock.real_time:
            sys.setswitchinterval(SWITCH_INTERVAL_S)
        failed = False
        try:
            try:
                # Archive the same text the loaders hashed, even if
                # the original file changed after selection.
                for name, source in (
                    ("motor.toml", self._motor),
                    ("rig.toml", self._rig_file),
                ):
                    if source and source.source_text:
                        (folder.path / name).write_text(
                            source.source_text, encoding="utf-8", newline="\n"
                        )
                if self._guard is not None:
                    clock.monitor = self._guard.monitor
                result = procedure.run(self._rig, FanOut(folder, *self._sinks))
            finally:
                clock.monitor = None
                write_error = folder.close()  # everything queued, on disk
            if write_error is not None:
                raise OSError(
                    f"Writing the run folder {folder.path} failed:"
                    f" {write_error}"
                ) from write_error
            # Write plot.png and summary.json before marking the run
            # completed so a failed plot or summary never publishes an
            # incomplete run (audit F78).
            procedure.plot(result, folder.path / "plot.png")
            folder.write_json("summary.json", procedure.summary(result))
            outcome = "completed"
        except BaseException as error:
            failed = True
            if isinstance(error, Exception):
                # Why: STOP, a safety limit, or else the error.
                reason = self.latch.reason or repr(error)
                outcome = f"stopped: {reason}"
            raise
        finally:
            sys.setswitchinterval(switch_s)
            finished = datetime.now().astimezone()
            info["finished"] = finished.isoformat(timespec="seconds")
            info["outcome"] = outcome
            info["timing"] = clock.lateness.summary(first_tick)
            try:
                folder.write_json("run.json", info)
            except OSError:
                if not failed:
                    raise
        return result, folder.path

    def stop(self, reason: str) -> None:
        """Stop the run now. Safe to call from another thread.

        Disables every drive and latches first, then ends the test's
        current wait, so the test finishes within milliseconds. The
        clock stop is requested in ``finally`` so the worker still
        exits even if disabling a drive raises (audit F75).
        """
        try:
            self.latch.trip(reason)
        finally:
            self._rig.clock.request_stop()


def _make_folder(root: Path, base_name: str) -> RunFolder:
    """Create a unique run folder, adding ``_2``, ``_3`` on collision.

    Fast tests or immediate safety trips can start twice within the same
    wall-clock second; appending a numeric suffix avoids crashing with
    ``FileExistsError`` while never overwriting an earlier folder
    (audit F78).
    """
    for suffix in itertools.count(1):
        name = base_name if suffix == 1 else f"{base_name}_{suffix}"
        try:
            return RunFolder(root / name)
        except FileExistsError:
            continue
    raise AssertionError("unreachable")  # pragma: no cover


def record_run[DataT, ResultT](
    procedure: TestProcedure[DataT, ResultT],
    rig: Rig,
    root: Path,
    *,
    rig_info: Mapping[str, object],
    limits: SafetyLimits,
    absorber_limits: SafetyLimits | None = None,
    sinks: Sequence[EventSink] = (),
    motor: MotorFile | None = None,
    rig_file: RigFile | None = None,
    unit: str = "unassigned",
    unit_label: str = "",
) -> tuple[ResultT, Path]:
    """Run a procedure safely and save everything to a new run folder.

    Short for ``Run(...).execute()``; see ``Run`` for the arguments.

    Returns:
        The result, and the run folder's path.
    """
    run = Run(
        procedure,
        rig,
        root,
        rig_info=rig_info,
        limits=limits,
        absorber_limits=absorber_limits,
        sinks=sinks,
        motor=motor,
        rig_file=rig_file,
        unit=unit,
        unit_label=unit_label,
    )
    return run.execute()


PACKAGES = ("numpy", "scipy", "matplotlib", "pyside6-essentials", "pyqtgraph")
"""The packages motorbench runs on, whose versions each run records."""


def package_versions() -> dict[str, str]:
    """Return the installed version of each package in ``PACKAGES``."""
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def git_commit() -> str:
    """Return the code's git commit, plus "+dirty" if files changed.

    Returns "unknown" if git or the repository is not available, for
    example when motorbench is installed from a package.
    """
    here = Path(__file__).parent
    commit = _git(here, "rev-parse", "HEAD")
    changed = _git(here, "status", "--porcelain", "--untracked-files=no")
    if commit is None or changed is None:
        return "unknown"
    return commit.strip() + ("+dirty" if changed else "")


def _git(cwd: Path, *args: str) -> str | None:
    """Run a git command and return its output, or None if it failed."""
    try:
        done = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True
        )
    except OSError:  # git is not installed
        return None
    return done.stdout if done.returncode == 0 else None


@dataclass(frozen=True, eq=False)
class SavedRun:
    """A saved run, as its folder records it.

    Attributes:
        folder: The run folder.
        info: Its ``run.json``.
        summary: Its ``summary.json``.
    """

    folder: Path
    info: dict[str, Any]
    summary: dict[str, float]

    @property
    def test(self) -> str:
        """The test's short name, such as ``"cogging"``."""
        return str(self.info["test"])

    @property
    def started(self) -> datetime:
        """When the run started."""
        return datetime.fromisoformat(self.info["started"])

    @property
    def short_commit(self) -> str:
        """Preserve the dirty marker when abbreviating a commit."""
        commit = str(self.info.get("git_commit", ""))
        revision, dirty, _ = commit.partition("+dirty")
        return revision[:12] + dirty

    @property
    def order(self) -> tuple[float, int]:
        """Order same-second attempts by the writer's numeric suffix."""
        suffix = self.folder.name.rsplit("_", 1)[-1]
        number = int(suffix) if suffix.isdecimal() else 1
        return self.started.timestamp(), number

    @property
    def motor(self) -> object:
        """How the rig describes the motor, to tell motors apart."""
        rig = self.info.get("rig")
        return rig.get("motor") if isinstance(rig, dict) else None

    @property
    def unit(self) -> str:
        """Return the recorded identifier, including legacy runs."""
        return str(self.info.get("unit", {}).get("id", "unassigned"))

    @property
    def label(self) -> str:
        """Return the label as it was when the run started."""
        return str(self.info.get("unit", {}).get("label", ""))

    @property
    def digest(self) -> str:
        """Return the motor digest, empty for a run without a file."""
        return str(self.info.get("motor_file", {}).get("sha256", ""))

    @property
    def bench(self) -> object:
        """Return the bench type."""
        rig = self.info.get("rig")
        return rig.get("type") if isinstance(rig, dict) else None

    def matches(
        self, unit: str, digest: str, rig: Mapping[str, object]
    ) -> bool:
        """Check a unit and bench, converting tuples as JSON does."""
        return (
            self.unit == unit
            and self.digest == digest
            and self.bench == rig.get("type")
            and self.motor == json.loads(json.dumps(rig.get("motor")))
        )


def completed_runs(root: Path) -> list[SavedRun]:
    """Return completed runs with summaries, oldest first."""
    return [
        run
        for run in saved_runs(root)
        if run.info.get("outcome") == "completed"
    ]


def saved_runs(root: Path) -> list[SavedRun]:
    """Return every readable attempt in ``root``, oldest first.

    Completed runs require a readable summary. A stopped attempt
    has only its run record.

    Raises:
        ValueError: If ``root`` is not a folder, or a run is in a newer
            format than this version reads.
    """
    if not root.is_dir():
        raise ValueError(
            f"There is no runs folder at {root}: complete a run first, or"
            " give the folder the runs are in."
        )
    runs = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        run = read_saved_run(folder)
        if run:
            runs.append(run)
    return sorted(runs, key=lambda run: run.order)


def read_saved_run(folder: Path) -> SavedRun | None:
    """Read one attempt without examining unrelated folders."""
    run_json = folder / "run.json"
    summary_json = folder / "summary.json"
    if not run_json.is_file():
        return None
    try:
        info = json.loads(run_json.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, json.JSONDecodeError:
        return None
    if not isinstance(info, dict):
        return None
    if not isinstance(info.get("format", 1), int):
        return None
    if info.get("format", 1) > RUN_FORMAT:
        raise ValueError(
            f"The run {folder.name} is in format {info['format']}, newer"
            f" than this motorbench's {RUN_FORMAT}: update motorbench to"
            " read it."
        )
    if not all(
        isinstance(info.get(k, {}), dict) for k in ("unit", "motor_file")
    ):
        return None
    unit = info.get("unit")
    if unit is not None and (
        not isinstance(unit.get("id"), str)
        or not isinstance(unit.get("label", ""), str)
    ):
        return None
    if not isinstance(info.get("test"), str) or not isinstance(
        info.get("started"), str
    ):
        return None
    try:
        # Some local dates parse but cannot be ordered on Windows.
        datetime.fromisoformat(info["started"]).timestamp()
        summary = (
            json.loads(summary_json.read_text(encoding="utf-8"))
            if info.get("outcome") == "completed"
            else {}
        )
    except OSError, OverflowError, ValueError:
        return None
    if not isinstance(summary, dict):
        return None
    run = SavedRun(folder, info, summary)
    try:
        check_unit(run.unit, run.label)
    except ValueError:
        return None
    return run


SAME_RIG = ("type", "motor")
"""What a run's rig must share with another's for its results to apply.

The same kind of bench, simulated or real, with the same motor, as the
datasheet groups runs by motor.
"""


def latest_calibration(
    root: Path,
    rig_info: Mapping[str, object],
    cradle: CradleSetup | None = None,
    now: datetime | None = None,
    positive: str | None = None,
) -> CradleCalibration | None:
    """Return the newest completed cradle calibration for this cradle.

    A calibration belongs to the cradle's setup, its arm and load
    cells, whatever motor is in it; and it stops applying when it is
    older than the rig file allows (decision 031; audit F1).

    Args:
        root: The runs folder.
        rig_info: The rig's description, as a run records it; only its
            kind of bench, simulated or real, must match.
        cradle: The cradle's setup; None for a run without a rig file,
            which matches calibrations made without one.
        now: When the run starts, to judge the calibration's age.
        positive: Which way the rig file says positive turns, if it
            says; a calibration recorded with the other way does not
            apply, and one recorded without it does (audit F87).

    Returns:
        The calibration, or None if no completed one in ``root`` fits,
        or the newest that fits is too old.
    """
    if not root.is_dir():
        return None
    wanted = None if cradle is None else cradle.identity()
    for run in reversed(completed_runs(root)):
        rig = run.info.get("rig")
        rig_file = run.info.get("rig_file")
        recorded = (
            rig_file.get("cradle") if isinstance(rig_file, dict) else None
        )
        if (
            run.test == "calibration"
            and isinstance(rig, dict)
            and rig.get("type") == rig_info.get("type")
            and recorded == wanted
            and (
                positive is None
                or not isinstance(rig_file, dict)
                or rig_file.get("positive") in (None, positive)
            )
        ):
            try:
                if cradle is not None and now is not None:
                    life = timedelta(days=cradle.recalibrate_days)
                    if now - run.started > life:
                        return None
                return CradleCalibration.from_run(
                    run.folder.name,
                    run.info["settings"],
                    run.summary,
                    resolution_nm=cradle.resolution_nm if cradle else 0.0,
                )
            except (KeyError, TypeError, ArithmeticError, ValueError) as error:
                raise ValueError(
                    f"Check the calibration in {run.folder.name}. "
                    f"A required value is missing or invalid ({error})."
                ) from error
    return None


def with_measured_kt(
    motor: MotorValues,
    root: Path,
    rig_info: Mapping[str, object],
    unit: str = "unassigned",
    digest: str | None = None,
) -> MotorValues:
    """Return the motor's values with its latest measured Kt, if any.

    The tests that turn current into torque, such as the inertia and
    friction test, then start from the torque-constant test's Kt on
    this rig and motor rather than the published one (decision 030;
    audit F29). Non-finite or non-positive values are ignored so a
    faulted run cannot break test selection (audit F79).
    """
    run = latest_run(root, rig_info, "torque_constant", unit, digest)
    return values_with_kt(motor, run)


def values_with_kt(motor: MotorValues, run: SavedRun | None) -> MotorValues:
    """Apply a valid torque measurement, preserving its provenance."""
    if run is None or "kt_nm_a" not in run.summary:
        return motor
    try:
        kt_nm_a = float(run.summary["kt_nm_a"])
    except TypeError, ValueError, OverflowError:
        return motor
    if not (math.isfinite(kt_nm_a) and kt_nm_a > 0.0):
        return motor
    return replace(motor, kt_nm_a=kt_nm_a)


def archive_digest(
    runs: Sequence[SavedRun], unit: str, digest: str | None
) -> str | None:
    """Match older runs only if the unit has no motor file hashes.

    Even a stopped attempt can identify the motor file (decision 035).
    """
    if (
        digest
        and unit == "unassigned"
        and not any(r.digest for r in runs if r.unit == unit)
    ):
        return ""
    return digest


def latest_run(
    root: Path,
    rig_info: Mapping[str, object],
    test: str,
    unit: str = "unassigned",
    digest: str | None = None,
) -> SavedRun | None:
    """Return the newest completed run of a test on this rig and motor.

    Args:
        root: The runs folder.
        rig_info: The rig's description, as a run records it.
        unit: The unit ID.
        digest: The motor file hash, if known.
        test: The test's short name, such as ``"torque_constant"``.

    Returns:
        The run, or None if no completed one in ``root`` was made on
        the same kind of bench with the same motor.
    """
    if not root.is_dir():
        return None
    runs = saved_runs(root)
    digest = archive_digest(runs, unit, digest)
    # Through JSON, as run.json saved them, so that tuples are lists.
    wanted = json.loads(json.dumps({k: rig_info.get(k) for k in SAME_RIG}))
    for run in reversed(runs):
        rig = run.info.get("rig")
        if (
            run.test == test
            and run.info.get("outcome") == "completed"
            and run.unit == unit
            and (digest is None or run.digest == digest)
            and isinstance(rig, dict)
            and all(rig.get(k) == wanted[k] for k in SAME_RIG)
        ):
            return run
    return None
