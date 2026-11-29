"""Run folders: everything a run produced, saved as it happens.

Implements decision 005. ``record_run()`` creates a folder named
``<date>_<time>_<test>``, writes the test conditions to ``run.json``,
saves every event as it arrives, then adds ``summary.json`` and
``plot.png``. If the run crashes or is stopped, everything up to that
point is already on disk, and ``run.json`` says how it ended. Every
recorded run goes through ``SafeDrive`` (decision 006).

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
    DriveStates,
    Event,
    EventSink,
    FanOut,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState
from motorbench.procedure import Rig, TestProcedure
from motorbench.safety import SafeDrive, SafetyLimits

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
            case DriveStates(states):
                self._append(
                    "drive_states.csv",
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


def record_run[DataT, ResultT](
    procedure: TestProcedure[DataT, ResultT],
    rig: Rig,
    root: Path,
    *,
    rig_info: Mapping[str, object],
    limits: SafetyLimits,
    sinks: Sequence[EventSink] = (),
) -> tuple[ResultT, Path]:
    """Run a procedure safely and save everything to a new run folder.

    Args:
        procedure: The test to run.
        rig: The devices to run it on.
        root: Folder to create the run folder in, such as ``runs``.
        rig_info: Description of the rig, for ``run.json``.
        limits: The motor's safety limits. The test may tighten them.
        sinks: Extra listeners, such as the GUI.

    Returns:
        The result, and the run folder's path.
    """
    limits = limits.strictest(procedure.safety_limits(limits))
    safe_rig = replace(rig, drive=SafeDrive(rig.drive, rig.clock, limits))
    started = datetime.now().astimezone()
    folder = RunFolder(root / f"{started:%Y-%m-%d_%H%M%S}_{procedure.name}")
    info: dict[str, object] = {
        "test": procedure.name,
        "settings": procedure.settings_dict(),
        "rig": dict(rig_info),
        "limits": asdict(limits),
        "current_convention": CURRENT_CONVENTION,
        "motorbench_version": __version__,
        "git_commit": git_commit(),
        "python_version": platform.python_version(),
        "started": started.isoformat(timespec="seconds"),
    }
    folder.write_json("run.json", info)
    outcome = "interrupted"
    try:
        result = procedure.run(safe_rig, FanOut(folder, *sinks))
        outcome = "completed"
    except Exception as error:
        outcome = f"stopped: {error!r}"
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
