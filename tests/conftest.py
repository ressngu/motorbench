"""What every run folder must hold, as docs/run-folders.md lists it.

The page is the run folder's format: older runs are read by these keys,
so a key renamed in the code but not on the page, or the reverse, must
fail a test (audit item DAT-2). The software-in-the-loop tests check
every run they complete (``sil_runs_keep_to_the_page`` below); the unit
tests check the runs saved by v0.25.0 (``test_run_folders.py``).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import csv
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from motorbench import run_folder

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "run-folders.md"

NUMBER = r"[0-9]+(?:\.[0-9]+)?"
"""What ``{n}`` stands for in a key: a count or a level in amps."""


@dataclass
class Listed:
    """One test's keys and trial columns, as the page lists them.

    Attributes:
        always: Keys every completed run must have.
        allowed: Every listed key, ``{n}`` made a pattern.
        trials: The columns of ``trials.csv``, or None if it has none.
        added: Columns of ``trials.csv`` that runs saved before they
            were added lack, marked "(added in" on the page.
    """

    always: set[str] = field(default_factory=set)
    allowed: list[re.Pattern[str]] = field(default_factory=list)
    trials: list[str] | None = None
    added: set[str] = field(default_factory=set)


@dataclass
class RunFolderContract:
    """The page, read: each test's keys and each reading's columns."""

    tests: dict[str, Listed]
    readings: dict[str, list[str]]

    def problems(
        self, test: str, keys: Iterable[str], headers: dict[str, list[str]]
    ) -> list[str]:
        """Return what a completed run of ``test`` breaks, if anything.

        Args:
            test: The test's short name.
            keys: The keys of its ``summary.json``.
            headers: Each CSV file's name and its columns.
        """
        listed = self.tests.get(test)
        if listed is None:
            return [f"{test} isn't on the page"]
        keys = set(keys)
        found = [f"{test}: {k} missing" for k in sorted(listed.always - keys)]
        found += [
            f"{test}: {k} not on the page"
            for k in sorted(keys)
            if not any(p.fullmatch(k) for p in listed.allowed)
        ]
        for name, columns in sorted(headers.items()):
            wanted = (
                listed.trials
                if name == "trials.csv"
                else self.readings.get(name)
            )
            older = (
                None
                if wanted is None or name != "trials.csv"
                else [c for c in wanted if c not in listed.added]
            )
            if columns not in (wanted, older):
                found.append(f"{test}: {name} has {columns}, page {wanted}")
        return found

    def folder_problems(self, folder: Path) -> list[str]:
        """Return what a run folder breaks; nothing if it didn't finish.

        A run of a procedure that isn't one of motorbench's tests, such
        as a test's own stand-in, isn't checked.
        """
        info = json.loads((folder / "run.json").read_text("utf-8"))
        if (
            info.get("outcome") != "completed"
            or info["test"] not in self.tests
        ):
            return []
        summary = json.loads((folder / "summary.json").read_text("utf-8"))
        headers = {}
        for path in sorted(folder.glob("*.csv")):
            with path.open(newline="", encoding="utf-8") as file:
                headers[path.name] = next(csv.reader(file), [])
        return self.problems(info["test"], summary, headers)


def _pattern(key: str) -> re.Pattern[str]:
    return re.compile(re.escape(key).replace(r"\{n\}", NUMBER))


def read_page(text: str) -> RunFolderContract:
    """Read the page's reading files and each test's keys."""
    readings: dict[str, list[str]] = {}
    section = text.split("## Readings", 1)[1].split("\n## ", 1)[0]
    for files, columns in re.findall(
        r"^\| (`.+?) \| (`.+?) \|$", section, re.M
    ):
        for name in re.findall(r"`([\w.]+\.csv)`", files):
            readings[name] = re.findall(r"`(\w+)`", columns)
    tests: dict[str, Listed] = {}
    sections = re.findall(
        r"^### ([^\n]+)\n(.*?)(?=^### |^AI usage|\Z)", text, re.M | re.S
    )
    for heading, body in sections:
        listed = Listed()
        for label, rest in re.findall(r"^- (.+?): (.+)$", body, re.M):
            keys = re.findall(r"`([\w{}]+)`", rest)
            if label == "`trials.csv`":
                listed.trials = keys
                listed.added = set(re.findall(r"`(\w+)` \(added in", rest))
                continue
            if label == "Always":
                listed.always |= set(keys)
            listed.allowed += [_pattern(key) for key in keys]
        for name in re.findall(r"`(\w+)`", heading):
            tests[name] = listed
    return RunFolderContract(tests, readings)


@pytest.fixture(scope="session")
def run_folder_contract() -> RunFolderContract:
    """The run folder's names, as docs/run-folders.md lists them."""
    return read_page(PAGE.read_text("utf-8"))


@pytest.fixture(scope="module", autouse=True)
def sil_runs_keep_to_the_page(
    request: pytest.FixtureRequest, run_folder_contract: RunFolderContract
) -> Iterator[None]:
    """Check each run a software-in-the-loop module completes.

    Module-scoped and automatic, so it is in place before a module's own
    fixtures run their tests. A renamed key or column then fails where
    the run is made, before it breaks reading the runs saved earlier.
    """
    if "sil" not in request.path.parts:
        yield
        return
    execute = run_folder.Run.execute

    def checked(
        self: run_folder.Run[object, object],
    ) -> tuple[object, Path]:
        result, folder = execute(self)
        problems = run_folder_contract.folder_problems(folder)
        assert not problems, "\n".join(problems)
        return result, folder

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_folder.Run, "execute", checked)
        yield
