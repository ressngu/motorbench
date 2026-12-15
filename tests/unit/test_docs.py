"""Tests that keep the documents matched to the code (decision 010).

The class diagrams, the user manual's settings and limits, and the
links between documents are checked against the code, so a change that
makes a document wrong fails in its own pull request. The source is
read with ``ast``, so nothing here imports Qt.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity;
reviewed and edited by me.
"""

import ast
import json
import math
import re
from pathlib import Path
from typing import Any

import pytest

from motorbench.controller import TESTS
from motorbench.procedure import LOCKED_SPEED_RAD_S, TestProcedure
from motorbench.rounding import with_interval
from motorbench.safety import BOTWHEEL_LIMITS

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "src" / "motorbench"
ARCHITECTURE = ROOT / "docs" / "architecture.md"
AUDIT = ROOT / "docs" / "audit.md"
GUIDE = SOURCE / "guide.md"
MANUAL = ROOT / "docs" / "user-manual.md"
DOCUMENTS = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
OFF_SCOPE_TERM = re.compile(r"\bstart[u]ps?\b", re.IGNORECASE)
"""Off-scope venture wording excluded by AGENTS.md Rule 7 (F92)."""

INTERFACES = (
    "MotorDrive",
    "TorqueSensor",
    "VoltageSensor",
    "ShaftEncoder",
    "Clock",
    "EventSink",
    "TestProcedure",
    "Operator",
    "CurrentProbe",
    "Interlocks",
)
"""Every class that implements one of these must be in a diagram."""

ARROW = re.compile(
    r'^(\w+)\s+(?:"[^"]*"\s+)?(?:<\|--|\*--|o--|-->|\.\.>|\.\.\|>)'
    r'\s+(?:"[^"]*"\s+)?(\w+)'
)
"""A relationship line in a class diagram, such as ``A <|-- B``."""


class SourceClass:
    """A class in ``src/motorbench``: its bases and its own members."""

    def __init__(self, node: ast.ClassDef) -> None:
        self.bases = [base_name(base) for base in node.bases]
        self.members: set[str] = set()
        for item in node.body:
            if isinstance(item, ast.FunctionDef):
                self.members.add(item.name)
            elif isinstance(item, ast.AnnAssign) and isinstance(
                item.target, ast.Name
            ):
                self.members.add(item.target.id)
            elif isinstance(item, ast.Assign):
                self.members.update(
                    t.id for t in item.targets if isinstance(t, ast.Name)
                )
        for found in ast.walk(node):  # self.name = ... in any method
            if (
                isinstance(found, ast.Attribute)
                and isinstance(found.ctx, ast.Store)
                and isinstance(found.value, ast.Name)
                and found.value.id == "self"
            ):
                self.members.add(found.attr)


def base_name(base: ast.expr) -> str:
    """Return a base class's name, without its type arguments."""
    if isinstance(base, ast.Subscript):
        base = base.value
    return base.id if isinstance(base, ast.Name) else ast.unparse(base)


def source_classes() -> dict[str, SourceClass]:
    """Return every class defined at the top of a module, by name."""
    classes = {}
    for path in sorted(SOURCE.glob("*.py")):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef):
                classes[node.name] = SourceClass(node)
    return classes


CLASSES = source_classes()


def ancestors(name: str) -> set[str]:
    """Return a class's bases, their bases, and so on."""
    found: set[str] = set()
    for base in CLASSES[name].bases:
        found.add(base)
        if base in CLASSES:
            found |= ancestors(base)
    return found


def members(name: str) -> set[str]:
    """Return a class's members, with those it inherits here."""
    own = set(CLASSES[name].members)
    for base in ancestors(name):
        if base in CLASSES:
            own |= CLASSES[base].members
    return own


def class_diagrams() -> list[str]:
    """Return the text of each Mermaid class diagram."""
    text = ARCHITECTURE.read_text(encoding="utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.DOTALL)
    return [block for block in blocks if block.startswith("classDiagram")]


def drawn() -> dict[str, set[str]]:
    """Return each class the diagrams declare, with its members."""
    classes: dict[str, set[str]] = {}
    for block in class_diagrams():
        current = None
        for line in block.splitlines():
            line = line.strip()
            if found := re.match(r"class (\w+)", line):
                current = found.group(1) if line.endswith("{") else None
                classes.setdefault(found.group(1), set())
            elif line == "}":
                current = None
            elif current and line and not line.startswith("<<"):
                member = line.lstrip("+-#~")
                name = re.split(r"[(\s:]", member, maxsplit=1)[0]
                classes[current].add(name)
    return classes


# The class diagrams


def test_the_diagrams_name_only_classes_that_exist() -> None:
    missing = set(drawn()) - set(CLASSES)
    assert not missing, f"drawn but not in src/motorbench: {missing}"


def test_the_diagrams_list_only_members_that_exist() -> None:
    wrong = {
        (name, member)
        for name, listed in drawn().items()
        for member in listed
        if member not in members(name)
    }
    assert not wrong, f"members not in the code: {wrong}"


def test_every_device_sink_and_test_is_drawn() -> None:
    # A new implementation must be added to the diagram (decision 010).
    needed = {
        name
        for name in CLASSES
        if name in INTERFACES or ancestors(name) & set(INTERFACES)
    }
    left_out = needed - set(drawn())
    assert not left_out, f"add to docs/architecture.md: {left_out}"


def test_relationships_join_declared_classes() -> None:
    # Mermaid draws an undeclared name as a new class, so a typo in a
    # relationship would add a class that doesn't exist.
    declared = set(drawn())
    for block in class_diagrams():
        for line in block.splitlines():
            if found := ARROW.match(line.strip()):
                assert set(found.groups()) <= declared, line


# The user manual


def manual_section(title: str) -> str:
    """Return the user manual's section about one test."""
    text = MANUAL.read_text(encoding="utf-8")
    assert f"\n### {title}\n" in text, f"no section for {title}"
    return text.split(f"\n### {title}\n")[1].split("\n#")[0]


def with_unit(value: float, unit: str) -> str:
    return f"{value:g} {unit}" if unit else f"{value:g}"


@pytest.mark.parametrize("test_type", TESTS, ids=lambda t: t.name)
def test_the_manual_gives_every_setting_its_range_and_default(
    test_type: type[TestProcedure[Any, Any]],
) -> None:
    # The operator reads the limits the code enforces (Lecture 19,
    # slide 20).
    section = manual_section(test_type.title)
    for row in test_type.params():
        p = row.param
        expected = (
            f"| {p.label} | {p.low:g} to {with_unit(p.high, p.unit)}"
            f" | {with_unit(row.value, p.unit)} |"
        )
        assert expected in section


def test_the_manual_gives_the_limits_in_force() -> None:
    lim = BOTWHEEL_LIMITS
    speed_rpm = round(lim.max_speed_rad_s * 60.0 / (2.0 * math.pi))
    rows = [
        f"| Current command | {lim.peak_current_a:g} A |",
        f"| Current above {lim.continuous_current_a:g} A"
        f" | {lim.i2t_budget_a2s:.0f} A²s of I²t, which allows"
        f" {lim.peak_current_a:g} A for {lim.peak_time_s:g} s |",
        f"| Motor temperature | {lim.max_temp_c:g} °C |",
        f"| Speed | {lim.max_speed_rad_s:g} rad/s ({speed_rpm} rpm) |",
        f"| Bus voltage | {lim.min_bus_v:g} to {lim.max_bus_v:g} V |",
        f"| Time between drive calls | {lim.max_call_gap_s:g} s |",
        f"caps the speed at {LOCKED_SPEED_RAD_S:g} rad/s",
    ]
    text = MANUAL.read_text(encoding="utf-8")
    for row in rows:
        assert row in text


# Links


@pytest.mark.parametrize(
    "document", DOCUMENTS, ids=lambda p: str(p.relative_to(ROOT))
)
def test_links_between_documents_resolve(document: Path) -> None:
    text = document.read_text(encoding="utf-8")
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        path = target.split("#")[0]
        if path and not re.match(r"[a-z]+:", path):  # not https: etc.
            assert (document.parent / path).exists(), target


def test_the_decisions_index_lists_every_record() -> None:
    decisions = ROOT / "docs" / "decisions"
    index = (decisions / "README.md").read_text(encoding="utf-8")
    for path in sorted(decisions.glob("0*.md")):
        assert f"]({path.name})" in index, f"add {path.name} to the index"


DATED_NOTE = re.compile(
    r"[(_](?:added|corrected|changed|designed|closed) \d{4}-\d{2}-\d{2}",
    re.IGNORECASE,
)
"""A dated note, such as "(Added 2026-12-07: ..." or "_Corrected"."""


def test_the_decisions_index_counts_each_records_dated_notes() -> None:
    # Audit item DOC-1: the index had fallen behind three records.
    decisions = ROOT / "docs" / "decisions"
    index = (decisions / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| \[\d{3}\]\((\S+)\) \|.*\| (\d*) ?\|$", index, re.M)
    assert len(rows) == len(list(decisions.glob("0*.md")))
    for name, shown in rows:
        notes = DATED_NOTE.findall((decisions / name).read_text("utf-8"))
        assert int(shown or 0) == len(notes), name


def test_the_failure_modes_name_tests_that_exist() -> None:
    # docs/failure-modes.md names the test that shows each reaction
    # (audit item SAF-1); a renamed or deleted test fails here.
    text = (ROOT / "docs" / "failure-modes.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`(test_\w+)`", text))
    defined = {
        node.name
        for path in (ROOT / "tests").rglob("test_*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef)
    }
    assert named
    assert named <= defined, f"no such test: {sorted(named - defined)}"


def tracked_markdown_documents() -> list[Path]:
    """Return every tracked Markdown document in the repository."""
    docs = [*DOCUMENTS, GUIDE, ROOT / "AGENTS.md"]
    agents_dir = ROOT / ".agents"
    if agents_dir.exists():
        docs.extend(
            sorted(
                path
                for path in agents_dir.rglob("*.md")
                if "private" not in path.relative_to(agents_dir).parts
            )
        )
    return [path for path in docs if path.exists()]


def test_the_audit_com2_d1_distinguishes_built_lr1_from_deferred_lr2() -> None:
    # Audit finding F92 and decision 023: LR-1 (current step) is built,
    # while LR-2 (1 to 1500 Hz sweep) waits for hardware.
    text = AUDIT.read_text(encoding="utf-8")
    match = re.search(r"^\| D1,.*\|$", text, re.M)
    assert match is not None, "D1 row missing from COM-2 in docs/audit.md"
    row = match.group(0)
    assert "LR-1" in row
    assert "LR-2" in row
    assert re.search(r"LR-2[^|]*waits for hardware", row)


def test_markdown_documents_keep_course_project_scope() -> None:
    # Audit finding F92 and AGENTS.md Rule 7: repository documents stay
    # scoped to the course project and continued development after
    # graduation.
    hits = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in tracked_markdown_documents()
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        )
        if OFF_SCOPE_TERM.search(line)
    ]
    assert not hits, f"off-scope wording in: {hits}"
    audit_text = AUDIT.read_text(encoding="utf-8")
    doc3 = audit_text.split("### DOC-3 and DOC-5:")[1].split("\n### ")[0]
    assert "continued development after graduation" in doc3


def test_the_user_manual_matches_cradle_supply_csv_and_reference_scope() -> (
    None
):
    # Audit F93: user-manual.md must name all six calibrated_cradle
    # tests, state that [supply] governs only the motor drive, list the
    # driven rig check on voltage and angle CSVs, and match
    # docs/references.md for Lee et al. (2023) and Taran et al. (2019).
    text = MANUAL.read_text(encoding="utf-8")
    assert "the torque-constant and cogging tests" not in text
    assert "torque-constant and cogging run" not in text
    calibration = manual_section("Cradle calibration")
    for label in (
        "torque-constant",
        "cogging",
        "shorted-drag",
        "efficiency-map",
        "cradle-resonance",
        "current-step",
    ):
        assert label in calibration, f"missing {label} in Cradle calibration"
    results = text.split("\n## Results\n")[1].split("\n## ")[0]
    assert "voltage_samples.csv" in results
    voltage_row = next(
        line
        for line in results.splitlines()
        if "`voltage_samples.csv`" in line
    )
    angle_row = next(
        line for line in results.splitlines() if "`angle_samples.csv`" in line
    )
    assert "driven rig check" in voltage_row
    assert "driven rig check" in angle_row
    rig_file = text.split("\n## The rig file\n")[1].split("\n## ")[0]
    supply_row = next(
        line for line in rig_file.splitlines() if "`[supply]" in line
    )
    assert "each drive" not in supply_row
    assert "motor drive" in supply_row
    assert "[absorber.limits]" in supply_row
    refs = text.split("\n## References\n")[1]
    assert (
        "Lee, U. H., Shepherd, T., Kim, S., De, A., Su, H., Gregg, R.,"
        " Mooney, L., & Rouse, E. (2023)." in refs
    )
    assert "55(2), 1360\u20131371." in refs


INFORMAL = re.compile(
    r"\b(?:\w+n't|it's|that's|there's|what's|here's|let's|who's"
    r"|\w+'(?:ve|ll|re|d)|I'm|you|your|yours)\b",
    re.IGNORECASE,
)
"""Contractions and the second person, as ``scan_register.py`` finds."""

QUOTED = re.compile(r'"[^"\n]*"|`[^`\n]*`|https?://\S+|\]\([^)]*\)')
"""Quotations, code and addresses, which keep their own words."""


def informal_words(path: Path) -> list[str]:
    """Return a document's contractions and second person, by line.

    Quotations, code, addresses and the References section keep their
    own words.
    """
    text = path.read_text(encoding="utf-8").split("\n## References")[0]
    return [
        f"{path.name}:{number}: {match}"
        for number, line in enumerate(text.splitlines(), start=1)
        for match in INFORMAL.findall(QUOTED.sub("", line))
    ]


def test_the_documents_keep_a_formal_register() -> None:
    # Audit F95: the top-level documents and the README had 34
    # contractions; decision 034 asks the program's text to be formal.
    found = []
    for path in [*sorted((ROOT / "docs").glob("*.md")), ROOT / "README.md"]:
        found += informal_words(path)
    assert not found


def test_the_decision_records_keep_a_formal_register() -> None:
    # Audit F48, Option A: every record's wording is formal, the older
    # ones made so under a dated note, with their quotations, code and
    # published titles, which sit in the References, left as they are
    # (decision 034). A new record is held to it too.
    found = []
    for path in sorted((ROOT / "docs" / "decisions").glob("0*.md")):
        text = path.read_text(encoding="utf-8").split("\n## References")[0]
        for number, line in enumerate(text.splitlines(), start=1):
            for match in INFORMAL.findall(QUOTED.sub("", line)):
                found.append(f"{path.name}:{number}: {match}")
    assert not found


def test_the_manuals_example_headline_is_a_saved_runs() -> None:
    # Audit F51: the manual quoted Kt from before decision 027, which
    # no run since gives.
    (path,) = (ROOT / "tests" / "data" / "runs-0.25.0").glob(
        "*_torque_constant/summary.json"
    )
    summary = json.loads(path.read_text(encoding="utf-8"))
    kt = with_interval(summary["kt_nm_a"], summary["kt_ci95_nm_a"])
    manual = (ROOT / "docs" / "user-manual.md").read_text(encoding="utf-8")
    assert f"`Kt = {kt} N·m/A (95%), R² = 1.00000;" in manual


def test_the_audit_counts_the_references_rows() -> None:
    # Audit F95: RES-1 said 40 rows when references.md held 42.
    text = (ROOT / "docs" / "references.md").read_text(encoding="utf-8")
    rows = 0
    for section in text.split("\n## ")[1:]:
        if section.startswith(("Course material", "Citation form")):
            continue
        rows += sum(
            1
            for line in section.splitlines()
            if line.startswith("| ")
            and not line.startswith(("| Source", "| ---"))
        )
    audit = (ROOT / "docs" / "audit.md").read_text(encoding="utf-8")
    assert f"It now holds {rows} rows outside the course lectures" in audit


def test_the_audit_counts_the_failure_modes() -> None:
    # Audit F96: SAF-1 still counted 24 failure modes after PR 22 had
    # added two rows to failure-modes.md (F75 and F81).
    text = (ROOT / "docs" / "failure-modes.md").read_text(encoding="utf-8")
    covered = text.split("\n## Not covered yet")[0]
    rows = sum(
        1
        for line in covered.splitlines()
        if line.startswith("| ")
        and not line.startswith(("| Failure", "| ---"))
    )
    audit = (ROOT / "docs" / "audit.md").read_text(encoding="utf-8")
    saf1 = audit.split("### SAF-1")[1].split("\n### ")[0]
    assert f"making {rows}." in saf1


TEST_FUNCTION = re.compile(r"^\s*(?:async\s+)?def test_\w+", re.MULTILINE)
"""A test function or method, as TST-1 counts them."""

OWN_FILE_LEVELS = {
    "Window": "test_app.py",
    "Documents": "test_docs.py",
    "Architecture": "test_architecture.py",
    "Scripts": "test_scripts.py",
}
"""TST-1's levels that are one file in ``tests/unit``."""


def count_tests(paths: list[Path]) -> int:
    """Return the number of test functions in the files."""
    return sum(
        len(TEST_FUNCTION.findall(path.read_text(encoding="utf-8")))
        for path in paths
    )


def test_the_audit_counts_the_tests_by_level() -> None:
    # Audit F110: TST-1 kept 641 unit tests after PR 37 added one, while
    # its total said 791. Each row and the total are held to the files.
    unit = ROOT / "tests" / "unit"
    own = set(OWN_FILE_LEVELS.values())
    files = {
        "Unit": [
            p for p in sorted(unit.glob("test_*.py")) if p.name not in own
        ],
        "Software in the loop": sorted(
            (ROOT / "tests" / "sil").glob("test_*.py")
        ),
    }
    for level, name in OWN_FILE_LEVELS.items():
        files[level] = [unit / name]
    audit = AUDIT.read_text(encoding="utf-8")
    tst1 = audit.split("### TST-1: tests by level")[1].split("\n### ")[0]
    rows = {
        level: (int(count), int(n) if n else None)
        for level, count, n in re.findall(
            r"^\| ([A-Z][a-z ]+?) \| (\d+) in (?:(\d+) files|`)",
            tst1,
            re.MULTILINE,
        )
    }
    expected = {
        level: (count_tests(paths), len(paths) if len(paths) > 1 else None)
        for level, paths in files.items()
    }
    assert rows == expected
    total = sum(count for count, _ in expected.values())
    assert re.search(rf": {total} test functions;", tst1)
