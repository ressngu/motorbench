"""Checks on how the modules depend on each other.

Each test's module builds on the shared modules (the procedure, the
devices, the intervals, the sweeps) and never on another test's, so a
test can change or go without touching the rest. What two tests share
lives in a shared module (docs/architecture.md, "Modules").

AI usage: drafted with Claude; reviewed and edited by me.
"""

import ast
import inspect
from pathlib import Path

from motorbench.controller import TESTS

TEST_MODULES = {test.__module__.removeprefix("motorbench.") for test in TESTS}
"""The modules that hold the tests the window offers."""


def imported_modules(name: str) -> set[str]:
    """Return the motorbench modules a module imports, by short name."""
    path = Path(inspect.getfile(TESTS[0])).parent / f"{name}.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return {
        module.removeprefix("motorbench.")
        for module in found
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
