"""The guide: the purpose of motorbench, the rig day, and each test.

The window's "?" opens it at the chosen test (decisions 033 and 034).
Its pages are one Markdown file, ``guide.md``, packaged with the code
together with its figures in ``guide_figures``, so the window shows it
without the repository and GitHub shows it as written.

A page is a ``## `` section of the file, named by its heading: the
general pages first, then each setup in ``TEST_GROUPS``, each followed
by its tests' pages, named by their titles. A test's page has the parts
in ``TEST_PAGE_PARTS`` as ``### `` headings, in that order.

The window shows a page as HTML made by ``page_html``. It converts only
the Markdown the guide uses: headings, paragraphs, lists, bold, italics,
code, links and figures. It keeps the ``<sub>`` and ``<sup>`` tags, so
that a constant such as K<sub>t</sub> appears with its subscript, and
escapes every other tag. A link to one of the repository's documents
opens it on GitHub, and a figure is loaded from the package.
``tests/unit/test_guide.py`` checks all of this, and that every source
and document a page links to exists.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import html
import posixpath
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

GUIDE_FILE = "guide.md"
"""The guide's file, in the package beside this module."""

FIGURES_DIR = "guide_figures"
"""The guide's figures, in the package beside this module."""

GENERAL_PAGES = ("About motorbench", "Rig-day workflow", "Signals view")
"""The pages before the setups and tests, in order."""

TEST_PAGE_PARTS = (
    "Purpose",
    "Procedure",
    "Rig setup and signals",
    "Simulated result",
    "References",
)
"""The parts of every test's page, in order."""

PAGE_HEADING = re.compile(r"^## (.+)$", re.MULTILINE)
"""A page's heading line; its text names the page."""

REPO_URL = "https://github.com/ressngu/motorbench"
"""The repository, where the guide's links to its documents point."""

GUIDE_DIR = "src/motorbench"
"""The guide's folder in the repository, for its relative links."""

FIGURE_WIDTH = 640
"""Width of a figure in the guide's window, in pixels."""

HEADING = re.compile(r"^(#{1,6}) (.+)$")
"""A Markdown heading."""

LIST_ITEM = re.compile(r"^(?:(?P<bullet>[-*])|\d+\.) (?P<text>.+)$")
"""A bulleted or numbered list item."""

FIGURE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)$")
"""A figure: a Markdown image alone on its line."""

LINK = re.compile(r"\[(?P<text>[^\]]+)\]\((?P<href>[^)\s]+)\)")
"""An inline link."""

BOLD = re.compile(r"\*\*(?P<text>.+?)\*\*")
"""Bold text."""

ITALIC = re.compile(r"(?<![*\w])\*(?P<text>[^*\s](?:[^*]*[^*\s])?)\*(?!\*)")
"""Italic text, between single asterisks."""

KEPT_TAGS = re.compile(r"&lt;(/?)(sub|sup)&gt;")
"""The HTML tags the guide may use in its text, once escaped."""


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


def package_dir() -> Path:
    """Return the folder that holds the guide and its figures."""
    return Path(str(files("motorbench")))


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


def link_target(href: str) -> str:
    """Return where a link opens.

    A web address opens as given. A path relative to the guide names one
    of the repository's documents, which opens on GitHub.
    """
    if re.match(r"^[a-z]+://", href):
        return href
    path, _, anchor = href.partition("#")
    repo_path = posixpath.normpath(posixpath.join(GUIDE_DIR, path))
    target = f"{REPO_URL}/blob/main/{repo_path}"
    return f"{target}#{anchor}" if anchor else target


def link_html(found: re.Match[str]) -> str:
    """Return an escaped Markdown link as an HTML link."""
    target = link_target(html.unescape(found["href"]))
    return f'<a href="{html.escape(target)}">{found["text"]}</a>'


def inline_html(text: str) -> str:
    """Convert a line's inline Markdown to HTML, escaping other tags."""
    pieces = text.split("`")
    converted = []
    for index, piece in enumerate(pieces):
        escaped = html.escape(piece, quote=False)
        if index % 2:  # between backticks
            converted.append(f"<code>{escaped}</code>")
            continue
        escaped = KEPT_TAGS.sub(r"<\1\2>", escaped)
        escaped = LINK.sub(link_html, escaped)
        escaped = BOLD.sub(r"<b>\g<text></b>", escaped)
        converted.append(ITALIC.sub(r"<i>\g<text></i>", escaped))
    return "".join(converted)


def page_html(page: GuidePage, base: Path) -> str:
    """Return a page as HTML for the guide's window.

    Args:
        page: The page.
        base: The folder that a figure's path is relative to, the
            package's own (``package_dir()``) in the window.
    """
    blocks: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    list_tag = ""

    def end_paragraph() -> None:
        if paragraph:
            blocks.append(f"<p>{inline_html(' '.join(paragraph))}</p>")
            paragraph.clear()

    def end_list() -> None:
        if items:
            listed = "".join(f"<li>{inline_html(item)}</li>" for item in items)
            blocks.append(f"<{list_tag}>{listed}</{list_tag}>")
            items.clear()

    for line in page.markdown.splitlines():
        stripped = line.strip()
        heading = HEADING.match(stripped)
        figure = FIGURE.match(stripped)
        item = LIST_ITEM.match(stripped)
        if not stripped or heading or figure:
            end_paragraph()
            end_list()
        if heading:
            level = len(heading.group(1))
            text = inline_html(heading.group(2))
            blocks.append(f"<h{level}>{text}</h{level}>")
        elif figure:
            source = (base / figure["src"]).as_uri()
            alt = html.escape(figure["alt"])
            blocks.append(
                f'<p align="center"><img src="{source}" alt="{alt}"'
                f' width="{FIGURE_WIDTH}"></p>'
            )
        elif item:
            end_paragraph()
            tag = "ul" if item["bullet"] else "ol"
            if items and tag != list_tag:
                end_list()
            list_tag = tag
            items.append(item["text"])
        elif stripped and items and line.startswith(" "):
            items[-1] += f" {stripped}"  # an item's next line
        elif stripped:
            end_list()
            paragraph.append(stripped)
    end_paragraph()
    end_list()
    return "\n".join(blocks)
