"""Unit tests for the guide the window's "?" opens (decision 033).

The guide must have a page for everything the window lists, in its
order, each test's page must have the same parts, and every source a
page cites must be in ``docs/references.md``, so a test added without a
page, or a page citing an unchecked source, fails here.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import re
from pathlib import Path

import pytest

from motorbench.controller import TEST_GROUPS, TEST_SETUPS
from motorbench.guide import (
    GENERAL_PAGES,
    TEST_PAGE_PARTS,
    guide_text,
    load_guide,
)

ROOT = Path(__file__).parents[2]
REFERENCES = ROOT / "docs" / "references.md"
DECISIONS = ROOT / "docs" / "decisions"

CITATION = re.compile(
    r"(?P<name>[^\W\d_][\w-]*)(?: et al\.| and [^\W\d_][\w-]*)?"
    r" \((?P<year>\d{4})[),]"
)
"""A citation by author and year, such as ``Lee et al. (2019)``."""

DECISION = re.compile(r"[Dd]ecisions? (\d{3})(?: and (\d{3}))?")
"""A citation of one or two decisions, such as ``decision 027``."""


def test_the_guide_is_packaged_with_the_code() -> None:
    assert guide_text().startswith("# motorbench guide\n")


def test_there_is_a_page_for_everything_the_window_lists() -> None:
    expected = list(GENERAL_PAGES)
    for heading, tests in TEST_GROUPS:
        expected += [heading, *(test.title for test in tests)]
    assert list(load_guide()) == expected


def test_each_test_page_has_the_same_parts_in_order() -> None:
    pages = load_guide()
    for _, tests in TEST_GROUPS:
        for test in tests:
            assert pages[test.title].parts() == TEST_PAGE_PARTS, test.title


def test_each_setup_page_says_how_to_set_the_rig_up() -> None:
    pages = load_guide()
    for heading, _ in TEST_GROUPS:
        assert "**Setup:**" in pages[heading].markdown
        assert heading in TEST_SETUPS


def test_every_author_cited_is_in_the_references() -> None:
    rows = [
        line
        for line in REFERENCES.read_text(encoding="utf-8").splitlines()
        if line.startswith("| ")
    ]
    cited = CITATION.findall(guide_text())
    assert len(cited) > 30  # the pattern finds the citations
    missing = {
        (name, year)
        for name, year in cited
        if not any(name in row and f"({year})" in row for row in rows)
    }
    assert not missing


def test_every_decision_cited_exists() -> None:
    numbers = {
        number
        for found in DECISION.findall(guide_text())
        for number in found
        if number
    }
    assert {"001", "027", "033"} <= numbers
    for number in numbers:
        assert list(DECISIONS.glob(f"{number}-*.md")), number


def test_two_pages_with_one_title_are_refused() -> None:
    with pytest.raises(ValueError, match="two pages called 'A'"):
        load_guide("# Guide\n\n## A\n\nOne.\n\n## A\n\nTwo.\n")


def test_a_page_runs_from_its_heading_to_the_next() -> None:
    pages = load_guide("# Guide\n\nIntro.\n\n## A\n\nOne.\n\n## B\n\nTwo.\n")
    assert list(pages) == ["A", "B"]
    assert pages["A"].markdown == "## A\n\nOne."
    assert pages["B"].markdown == "## B\n\nTwo."
