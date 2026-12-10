"""The guide: why motorbench exists, how a rig day runs, and each test.

The window's "?" opens it at the chosen test (decision 033). Its pages
are one Markdown file, ``guide.md``, packaged with the code, so the
window shows it without the repository and GitHub shows it as written.

A page is a ``## `` section of the file, named by its heading: the
general pages first, then each setup in ``TEST_GROUPS``, each followed
by its tests' pages, named by their titles. A test's page has the parts
in ``TEST_PAGE_PARTS`` as ``### `` headings, in that order.
``tests/unit/test_guide.py`` checks all of this, and that every source a
page cites is in ``docs/references.md``.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import re
from dataclasses import dataclass
from importlib.resources import files

GUIDE_FILE = "guide.md"
"""The guide's file, in the package beside this module."""

GENERAL_PAGES = ("Why motorbench", "Rig-day workflow", "Signals")
"""The pages before the setups and tests, in order."""

TEST_PAGE_PARTS = (
    "What it tells you about the motor",
    "How it runs",
    "On the rig",
    "On the simulator",
    "Sources",
)
"""The parts of every test's page, in order."""

PAGE_HEADING = re.compile(r"^## (.+)$", re.MULTILINE)
"""A page's heading line; its text names the page."""


@dataclass(frozen=True)
class GuidePage:
    """One page of the guide.

    Attributes:
        title: The page's heading, such as ``"Torque constant"``.
        markdown: The page, its heading first.
    """

    title: str
    markdown: str

    def parts(self) -> tuple[str, ...]:
        """Return the page's ``### `` headings, in order."""
        return tuple(re.findall(r"^### (.+)$", self.markdown, re.MULTILINE))


def guide_text() -> str:
    """Return the guide's Markdown, from the package."""
    return files("motorbench").joinpath(GUIDE_FILE).read_text(encoding="utf-8")


def load_guide(text: str | None = None) -> dict[str, GuidePage]:
    """Return the guide's pages by title, in the file's order.

    Args:
        text: The guide's Markdown; the packaged guide if not given.

    Raises:
        ValueError: If two pages have the same title.
    """
    text = guide_text() if text is None else text
    headings = list(PAGE_HEADING.finditer(text))
    pages: dict[str, GuidePage] = {}
    for found, following in zip(headings, [*headings[1:], None], strict=True):
        title = found.group(1).strip()
        end = len(text) if following is None else following.start()
        if title in pages:
            raise ValueError(f"the guide has two pages called {title!r}")
        pages[title] = GuidePage(title, text[found.start() : end].strip())
    return pages
