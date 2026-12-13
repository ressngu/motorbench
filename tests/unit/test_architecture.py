"""Checks on how the modules depend on each other, and their constants.

Each test's module builds on the shared modules (the procedure, the
devices, the intervals, the sweeps) and never on another test's, so a
test can change or go without touching the rest. What two tests share
lives in a shared module (docs/architecture.md, "Modules"). Each
module's constants say what they are or where they come from (audit
item DES-5).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import ast
import inspect
from pathlib import Path

from motorbench.controller import TESTS

TEST_MODULES = {test.__module__.removeprefix("motorbench.") for test in TESTS}
"""The modules that hold the tests the window offers."""

PACKAGE = Path(inspect.getfile(TESTS[0])).parent
MODULES = {path.stem for path in PACKAGE.glob("*.py")} - {"__init__"}
"""Every module in the package."""


def imports(name: str) -> set[str]:
    """Return every module a module imports, by full name."""
    source = (PACKAGE / f"{name}.py").read_text(encoding="utf-8")
    return modules_in(source)


def modules_in(source: str) -> set[str]:
    """Return every module some source imports, by full name.

    A relative import, such as ``from . import sim`` or ``from .sim
    import SimBench``, is resolved within the package (audit F91).
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            if node.module:
                found.add(f"motorbench.{node.module}")
            else:
                found.update(f"motorbench.{a.name}" for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def unexplained_constants(name: str) -> list[str]:
    """Return a module's constants with no docstring and no comment.

    A constant is a module-level name in capitals. Its docstring is the
    string just after it, and its comment the line just before it.
    """
    source = (PACKAGE / f"{name}.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    body = ast.parse(source).body
    found = []
    for node, after in zip(body, [*body[1:], None], strict=True):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        names = [
            target.id
            for target in targets
            if isinstance(target, ast.Name) and target.id.isupper()
        ]
        documented = (
            isinstance(after, ast.Expr)
            and isinstance(after.value, ast.Constant)
            and isinstance(after.value.value, str)
        )
        commented = (
            node.lineno > 1 and lines[node.lineno - 2].lstrip()[:1] == "#"
        )
        if not (documented or commented):
            found.extend(names)
    return found


def imported_modules(name: str) -> set[str]:
    """Return the motorbench modules a module imports, by short name."""
    return {
        module.removeprefix("motorbench.")
        for module in imports(name)
        if module.startswith("motorbench.")
    }


def test_there_are_test_modules_to_check() -> None:
    assert {"torque_constant", "loop_response", "current_step"} <= (
        TEST_MODULES
    )


def test_no_test_module_imports_another() -> None:
    for name in sorted(TEST_MODULES):
        others = imported_modules(name) & (TEST_MODULES - {name})
        assert not others, f"{name} imports {sorted(others)}"


def test_only_the_window_imports_qt() -> None:
    # Lecture 19, slide 16: the model never knows its view, so the
    # tests run, and their results are made, without a window.
    for name in sorted(MODULES - {"app"}):
        qt = {
            m
            for m in imports(name)
            if m.split(".")[0] in {"PySide6", "pyqtgraph"}
        }
        assert not qt, f"{name} imports {sorted(qt)}"


def test_only_the_window_chooses_the_simulator() -> None:
    # The simulator stands in for the rig. Only the window, which
    # builds the bench, may pick it, so every test and analysis runs
    # unchanged on the rig (decision 016).
    for name in sorted(MODULES - {"app", "sim"}):
        assert "sim" not in imported_modules(name), name


def test_the_simulator_builds_only_on_the_device_contracts() -> None:
    # If the simulator shared code with an analysis, the two could
    # agree by construction and the software-in-the-loop tests would
    # prove nothing (Lecture 17, slides 16 to 18).
    assert imported_modules("sim") <= {"interfaces", "procedure"}


def test_shared_modules_dont_import_a_test_module() -> None:
    # The controller lists the tests. The cradle's calibration, which
    # the run folder applies, lives in its own module since the audit's
    # finding F23.
    allowed = {"controller"}
    for name in sorted(MODULES - TEST_MODULES - allowed):
        found = imported_modules(name) & TEST_MODULES
        assert not found, f"{name} imports {sorted(found)}"


def test_every_constant_says_what_it_is_or_where_it_comes_from() -> None:
    for name in sorted(MODULES):
        found = unexplained_constants(name)
        assert not found, f"{name}: {found}"


def test_relative_imports_are_resolved_within_the_package() -> None:
    # Audit F91: a test reaching the simulator by a relative import
    # escaped the dependency rule.
    assert modules_in("from . import sim") == {"motorbench.sim"}
    assert modules_in("from .sim import SimBench") == {"motorbench.sim"}
    assert modules_in("import numpy") == {"numpy"}
