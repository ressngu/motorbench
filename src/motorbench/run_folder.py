"""Run folders: everything a run produced, saved as it happens.

Implements decision 005. A ``Run`` (or ``record_run()``) creates a
folder named ``<date>_<time>_<test>``, writes the test conditions to
``run.json``, saves every event as it arrives, then adds
``summary.json`` and ``plot.png``. If the run crashes or is stopped,
everything up to that point is already on disk, and ``run.json`` says
how it ended. Every recorded run goes through ``SafeDrive`` (decision
006).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
import platform
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, astuple, fields, replace
from datetime import datetime
from pathlib import Path
from typing import TextIO

from motorbench import __version__
from motorbench.events import (
    AbsorberStates,
    AngleSamples,
    DriveStates,
    Event,
    EventSink,
    FanOut,
    Progress,
    TorqueSamples,
    TrialRow,
    VoltageSamples,
)
from motorbench.interfaces import DriveState
from motorbench.procedure import Rig, TestProcedure
from motorbench.safety import SafeDrive, SafetyLatch, SafetyLimits

CURRENT_CONVENTION = "ODrive: q-axis current equals the peak phase current"
"""Recorded in every run, since Kt depends on the current convention."""

STATE_COLUMNS = tuple(field.name for field in fields(DriveState))


class RunFolder(EventSink):
    """Saves each event to a CSV file in one run's folder."""

    def __init__(self, path: Path) -> None:
        """Create the folder.

        Raises:
            FileExistsError: If the folder already exists, so an
                earlier run is never overwritten.
        """
        path.mkdir(parents=True)
        self.path = path
        self._files: dict[str, TextIO] = {}
        self._columns: dict[str, tuple[str, ...]] = {}

    def emit(self, event: Event) -> None:
        """Append the event's data to the matching CSV file."""
        match event:
            case TorqueSamples(series):
                self._append(
                    "torque_samples.csv",
                    ("t_s", "torque_nm"),
                    zip(
                        series.t_s.tolist(),
                        series.torque_nm.tolist(),
                        strict=True,
                    ),
                )
            case VoltageSamples(series):
                self._append(
                    "voltage_samples.csv",
                    ("t_s", "voltage_v"),
                    zip(
                        series.t_s.tolist(),
                        series.voltage_v.tolist(),
                        strict=True,
                    ),
                )
            case AngleSamples(series):
                self._append(
                    "angle_samples.csv",
                    ("t_s", "angle_rad"),
                    zip(
                        series.t_s.tolist(),
                        series.angle_rad.tolist(),
                        strict=True,
                    ),
                )
            case DriveStates(states):
                self._append(
                    "drive_states.csv",
                    STATE_COLUMNS,
                    (astuple(state) for state in states),
                )
            case AbsorberStates(states):
                self._append(
                    "absorber_states.csv",
                    STATE_COLUMNS,
                    (astuple(state) for state in states),
                )
            case TrialRow(values):
                self._append("trials.csv", tuple(values), [values.values()])
            case Progress():
                pass  # only the GUI needs progress

    def write_json(self, name: str, data: Mapping[str, object]) -> None:
        """Write ``data`` to a JSON file in the folder."""
        with (self.path / name).open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
            file.write("\n")

    def close(self) -> None:
        """Close every CSV file. Safe to call more than once."""
        for file in self._files.values():
            file.close()
        self._files.clear()

    def _append(
        self,
        name: str,
        columns: tuple[str, ...],
        rows: Iterable[Iterable[float]],
    ) -> None:
        """Write rows to a CSV file, adding the header on first use.

        Raises:
            ValueError: If the columns differ from the file's header.
        """
        file = self._files.get(name)
        if file is None:
            file = (self.path / name).open("w", newline="", encoding="utf-8")
            self._files[name] = file
            self._columns[name] = columns
            csv.writer(file).writerow(columns)
        elif columns != self._columns[name]:
            raise ValueError(f"{name} has columns {self._columns[name]}")
        csv.writer(file).writerows(rows)
        file.flush()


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
    ) -> None:
        """Prepare the run. Nothing moves until ``execute()``.

        Args:
            procedure: The test to run.
            rig: The devices to run it on.
            root: Folder to create the run folder in, such as ``runs``.
            rig_info: Description of the rig, for ``run.json``.
            limits: The motor's safety limits. The test may tighten
                them (decision 006).
            absorber_limits: The absorber's safety limits, needed if
                the rig has one. The test may tighten them too.
            sinks: Extra listeners, such as the GUI.

        Raises:
            ValueError: If the rig isn't set up for the test, or has an
                absorber but no limits for it. No folder is made.
        """
        procedure.check_rig(rig)
        self.procedure = procedure
        self.limits = limits.strictest(procedure.safety_limits(limits))
        self.latch = SafetyLatch()
        self.drive = SafeDrive(
            rig.drive, rig.clock, self.limits, latch=self.latch
        )
        self.absorber_limits: SafetyLimits | None = None
        absorber: SafeDrive | None = None
        if rig.absorber is not None:
            if absorber_limits is None:
                raise ValueError(
                    "The rig has an absorber but no limits for it."
                )
            self.absorber_limits = absorber_limits.strictest(
                procedure.absorber_safety_limits(absorber_limits)
            )
            absorber = SafeDrive(
                rig.absorber,
                rig.clock,
                self.absorber_limits,
                latch=self.latch,
                name="absorber",
            )
        self.folder: Path | None = None
        self._rig = replace(rig, drive=self.drive, absorber=absorber)
        self._root = root
        self._rig_info = dict(rig_info)
        self._sinks = tuple(sinks)

    def execute(self) -> tuple[ResultT, Path]:
        """Run the test, saving everything to a new run folder.

        Returns:
            The result, and the run folder's path.
        """
        procedure = self.procedure
        started = datetime.now().astimezone()
        name = f"{started:%Y-%m-%d_%H%M%S}_{procedure.name}"
        folder = RunFolder(self._root / name)
        self.folder = folder.path
        info: dict[str, object] = {
            "test": procedure.name,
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
            "started": started.isoformat(timespec="seconds"),
        }
        folder.write_json("run.json", info)
        outcome = "interrupted"
        try:
            result = procedure.run(self._rig, FanOut(folder, *self._sinks))
            outcome = "completed"
        except Exception as error:
            # Why, in words: STOP, a safety limit, or else the error.
            reason = self.latch.reason or repr(error)
            outcome = f"stopped: {reason}"
            raise
        finally:
            finished = datetime.now().astimezone()
            info["finished"] = finished.isoformat(timespec="seconds")
            info["outcome"] = outcome
            folder.write_json("run.json", info)
            folder.close()
        folder.write_json("summary.json", procedure.summary(result))
        procedure.plot(result, folder.path / "plot.png")
        return result, folder.path

    def stop(self, reason: str) -> None:
        """Stop the run now. Safe to call from another thread.

        Disables every drive and latches first, then ends the test's
        current wait, so the test finishes within milliseconds.
        """
        self.latch.trip(reason)
        self._rig.clock.request_stop()


def record_run[DataT, ResultT](
    procedure: TestProcedure[DataT, ResultT],
    rig: Rig,
    root: Path,
    *,
    rig_info: Mapping[str, object],
    limits: SafetyLimits,
    absorber_limits: SafetyLimits | None = None,
    sinks: Sequence[EventSink] = (),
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
    )
    return run.execute()


def git_commit() -> str:
    """Return the code's git commit, plus "+dirty" if files changed.

    Returns "unknown" if git or the repository isn't available, for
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
    except OSError:  # git isn't installed
        return None
    return done.stdout if done.returncode == 0 else None
