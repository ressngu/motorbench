"""Unit tests for the guide the window's "?" opens (decisions 033, 034).

The guide must have a page for everything the window lists, in its
order, and each test's page must have the same parts and a figure.
Every source a page cites must be in ``docs/references.md``, every link
must lead to a document or source that exists, and the text must keep
a formal register. A test added without a page, or a page citing an
unchecked source, fails here.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import json
import re
from pathlib import Path

import pytest

from motorbench.controller import TEST_GROUPS, TEST_SETUPS
from motorbench.guide import (
    FIGURE_SCALE,
    FIGURES_DIR,
    GENERAL_PAGES,
    REPO_URL,
    TEST_PAGE_PARTS,
    TESTS_WITHOUT_FIGURES,
    GuidePage,
    guide_text,
    load_guide,
    package_dir,
    page_html,
    png_size,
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

LINK = re.compile(r"\]\((?P<href>[^)\s]+)\)")
"""The target of a Markdown link or figure."""

GUIDE_DIR = ROOT / "src" / "motorbench"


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
        assert "**Rig configuration.**" in pages[heading].markdown
        assert heading in TEST_SETUPS


def test_each_test_page_shows_its_own_figure_or_table() -> None:
    pages = load_guide()
    for _, tests in TEST_GROUPS:
        for test in tests:
            markdown = pages[test.title].markdown
            figure = f"]({FIGURES_DIR}/{test.name}.png)"
            if test.name in TESTS_WITHOUT_FIGURES:
                assert figure not in markdown, test.title
                assert "| Check |" in markdown, test.title
                continue
            assert figure in markdown, test.title
            assert (GUIDE_DIR / FIGURES_DIR / f"{test.name}.png").is_file()


def test_every_figure_file_is_shown_on_a_page() -> None:
    text = guide_text()
    for path in (GUIDE_DIR / FIGURES_DIR).iterdir():
        assert f"]({FIGURES_DIR}/{path.name})" in text, path.name


def test_figures_share_one_scale() -> None:
    # Every plot is saved at 150 dpi, so one scale gives every figure
    # the same text size; the widest still fits the text area.
    page = load_guide()["Torque constant"]
    made = page_html(page, package_dir())
    size = png_size(GUIDE_DIR / FIGURES_DIR / "torque_constant.png")
    assert size is not None
    assert f'width="{round(size[0] * FIGURE_SCALE)}"' in made
    assert round(size[0] * FIGURE_SCALE) <= 720


def test_every_link_leads_to_a_document_or_a_listed_source() -> None:
    references = REFERENCES.read_text(encoding="utf-8")
    targets = LINK.findall(guide_text())
    assert len(targets) > 80  # the pattern finds the links
    for href in targets:
        if href.startswith("https://"):
            assert href in references, href
        else:
            assert (GUIDE_DIR / href.partition("#")[0]).resolve().is_file()


INFORMAL = re.compile(
    r"\b(?:\w+n't|it's|that's|there's|what's|here's|let's|who's"
    r"|\w+'(?:ve|ll|re|d)|I'm|you|your|yours|yourself)\b",
    re.IGNORECASE,
)
"""Contractions and the second person (audit F91)."""


def test_the_guide_keeps_a_formal_register() -> None:
    # Audit F91: "it's", "they're" and "yours" passed the old check,
    # which looked only for "you", "your" and "n't".
    for informal in ("it's", "they're", "yours", "we'll", "don't"):
        assert INFORMAL.search(informal)
    assert not INFORMAL.findall(guide_text())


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


def test_a_page_becomes_html_with_its_markup(tmp_path: Path) -> None:
    page = GuidePage(
        "A",
        "## A\n\nK<sub>t</sub> is **bold**, *slanted* and `code`; <b>x</b>."
        "\n\n- [Decision 001](../../docs/decisions/001-interfaces.md)"
        "\n- [Source](https://doi.org/10.1/x)\n\n1. One\n2. Two\n\n"
        "![A plot](guide_figures/a.png)\n",
    )
    made = page_html(page, tmp_path)  # absolute on every system
    assert "<h2>A</h2>" in made
    assert "K<sub>t</sub> is <b>bold</b>, <i>slanted</i>" in made
    assert "<code>code</code>" in made
    assert "&lt;b&gt;x&lt;/b&gt;" in made  # other tags are escaped
    decision = f"{REPO_URL}/blob/main/docs/decisions/001-interfaces.md"
    assert f'<ul><li><a href="{decision}">Decision 001</a></li>' in made
    assert '<a href="https://doi.org/10.1/x">Source</a>' in made
    assert "<ol><li>One</li><li>Two</li></ol>" in made
    image = (tmp_path / "guide_figures" / "a.png").as_uri()
    assert f'<img src="{image}" alt="A plot">' in made  # no file, no size


def test_every_page_converts_and_its_figures_exist() -> None:
    for page in load_guide().values():
        made = page_html(page, package_dir())
        assert "**" not in made, page.title  # every bold converted
        for found in re.finditer(r'<img src="file://[^"]+"', made):
            assert found.group(0).endswith('.png"'), page.title


def test_a_caption_is_centred_under_its_figure(tmp_path: Path) -> None:
    page = GuidePage(
        "A", "## A\n\n![P](p.png)\n\n*The caption.*\n\n*Not a caption.*\n"
    )
    made = page_html(page, tmp_path)
    assert '<p align="center"><i>The caption.</i></p>' in made
    assert "<p><i>Not a caption.</i></p>" in made


def test_a_table_becomes_html_with_its_header(tmp_path: Path) -> None:
    page = GuidePage(
        "A",
        "## A\n\n| Check | Value |\n| --- | --- |\n| K<sub>t</sub> | 1 |\n",
    )
    made = page_html(page, tmp_path)
    assert "<tr><th>Check</th><th>Value</th></tr>" in made
    assert "<tr><td>K<sub>t</sub></td><td>1</td></tr>" in made
    assert "---" not in made


def test_the_size_of_a_png_is_read_from_its_header(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    assert png_size(path) is None  # missing
    path.write_bytes(b"not a png at all, but long enough to read")
    assert png_size(path) is None
    header = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
    path.write_bytes(
        header + (960).to_bytes(4, "big") + (630).to_bytes(4, "big")
    )
    assert png_size(path) == (960, 630)


def test_the_locked_rig_checks_values_are_those_a_run_gives() -> None:
    # Audit F50: four values came from calling the check directly,
    # without the safety layer, and matched no saved run.
    (path,) = (ROOT / "tests" / "data" / "runs-0.25.0").glob(
        "*_rig_check_locked/summary.json"
    )
    summary = json.loads(path.read_text(encoding="utf-8"))
    minus = "\N{MINUS SIGN}"
    for sign, key, label, unit in (
        ("+", "drive_current_pos_a", "Drive's current", "A"),
        ("+", "torque_per_amp_pos_nm_a", "Cradle's torque per amp", "N·m/A"),
        (minus, "drive_current_neg_a", "Drive's current", "A"),
        (minus, "torque_per_amp_neg_nm_a", "Cradle's torque per amp", "N·m/A"),
    ):
        shown = f"{summary[key]:.4g}".replace("-", minus)
        row = f"| {label} at {sign}1 A | {shown} {unit} |"
        assert row in guide_text()
