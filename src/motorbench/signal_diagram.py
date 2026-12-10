"""The Signals view's diagram: the rig's boards, links and traffic.

The Signals view (decision 034) draws the computer on the left and each
board of the rig on the right, joined by the link that reaches it. Each
board lists its devices with the last command sent to each and the last
reading it returned. Two arrows on each link show the direction of the
traffic: commands to the board above, readings from it below. An arrow
is drawn in the highlight colour while messages pass in its direction,
and a board that the chosen test does not use is drawn dashed and pale.

The diagram is built here as SVG text, so its layout is tested without
Qt, and the window shows it with Qt's SVG widget. It uses only the
elements and attributes of SVG Tiny 1.2, which Qt renders: rectangles,
lines, polygons and text, with no markers or style sheets.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

from motorbench.signals import DEVICES, NOTHING_YET, Device, DeviceSignals

ACTIVE_S = 1.0
"""How long an arrow stays highlighted after its last message (s)."""

WIDTH = 1100
"""The diagram's width, in its own units."""

MARGIN = 16
"""Space around the diagram and between its columns' edges."""

PC_WIDTH = 150
"""Width of the computer's box."""

BOARD_X = 400
"""Left edge of the boards' boxes; the links run up to it."""

BOARD_HEADER = 28
"""Height of a board's title line."""

ROW_HEIGHT = 42
"""Height of one device's row inside a board."""

BOARD_GAP = 14
"""Space between two boards."""

LEGEND_HEIGHT = 40
"""Height of the legend under the boards."""

VALUE_X = 230
"""Where a row's command and reading start, from the board's edge."""

VALUE_CHARS = 48
"""Longest command or reading shown before it is shortened with "…"."""

ARROW_OFFSET = 7
"""Distance of each arrow above or below a link's centre line."""

ARROW_HEAD = 8
"""Length of an arrowhead."""

ACTIVE_WIDTH = 3.0
"""Stroke width of an arrow while messages pass along it."""

IDLE_WIDTH = 1.5
"""Stroke width of an arrow without traffic."""

UNUSED_DASH = "6 4"
"""Dash pattern of a board or link that the chosen test does not use."""

NOT_USED = "Not used in this setup"
"""Shown in a device's row when the chosen test's rig lacks it."""


@dataclass(frozen=True)
class Colours:
    """The colours and font of the diagram, from the window's palette.

    Attributes:
        text: Text and the outlines of boards in use.
        muted: Secondary text, idle details and unused boards.
        accent: Arrows and markers while messages pass.
        surface: The fill of the boxes.
        font: The font family of all text.
    """

    text: str
    muted: str
    accent: str
    surface: str
    font: str


@dataclass(frozen=True)
class Traffic:
    """Whether messages passed recently in each direction of a device.

    Attributes:
        sent: A command reached the device within ``ACTIVE_S``.
        received: The device returned a reading within ``ACTIVE_S``.
    """

    sent: bool
    received: bool


@dataclass(frozen=True)
class Board:
    """A board of the rig with the devices it serves.

    Attributes:
        name: The board's name, such as ``"ODrive S1"``.
        link: The link between the computer and the board.
        devices: Its devices, in ``DEVICES`` order.
    """

    name: str
    link: str
    devices: tuple[Device, ...]


def boards(devices: Sequence[Device] = DEVICES) -> tuple[Board, ...]:
    """Group the devices by board, in the order the boards first appear.

    Raises:
        ValueError: If one board is given two different links.
    """
    grouped: dict[str, list[Device]] = {}
    for device in devices:
        grouped.setdefault(device.board, []).append(device)
    result = []
    for name, members in grouped.items():
        links = {device.link for device in members}
        if len(links) != 1:
            raise ValueError(f"the board {name!r} has links {sorted(links)}")
        result.append(Board(name, links.pop(), tuple(members)))
    return tuple(result)


class ActivityTracker:
    """Finds the devices that exchanged messages within ``ACTIVE_S``.

    The window passes it every snapshot of a run's log. A count that has
    grown since the previous snapshot marks that direction as active
    until ``hold_s`` has passed without further growth.
    """

    def __init__(self, hold_s: float = ACTIVE_S) -> None:
        """Start with no traffic seen.

        Args:
            hold_s: How long a direction stays active after a message.
        """
        self.hold_s = hold_s
        self._counts: dict[str, tuple[int, int]] = {}
        self._last_sent: dict[str, float] = {}
        self._last_received: dict[str, float] = {}

    def update(
        self, rows: Sequence[DeviceSignals], now: float
    ) -> dict[str, Traffic]:
        """Return each device's traffic, given a new snapshot.

        Args:
            rows: The log's snapshot, one row per device.
            now: The time of the snapshot, in seconds on any clock that
                only moves forward.
        """
        traffic = {}
        for row in rows:
            key = row.device.key
            sent_before, received_before = self._counts.get(key, (0, 0))
            if row.sent_count > sent_before:
                self._last_sent[key] = now
            if row.received_count > received_before:
                self._last_received[key] = now
            self._counts[key] = (row.sent_count, row.received_count)
            traffic[key] = Traffic(
                sent=self._recent(self._last_sent.get(key), now),
                received=self._recent(self._last_received.get(key), now),
            )
        return traffic

    def _recent(self, last: float | None, now: float) -> bool:
        return last is not None and now - last <= self.hold_s


def board_height(board: Board) -> int:
    """Return a board's height in the diagram."""
    return BOARD_HEADER + ROW_HEIGHT * len(board.devices) + 6


def diagram_size(devices: Sequence[Device] = DEVICES) -> tuple[int, int]:
    """Return the diagram's width and height, in its own units."""
    found = boards(devices)
    height = MARGIN + sum(board_height(board) for board in found)
    height += BOARD_GAP * (len(found) - 1) + LEGEND_HEIGHT + MARGIN
    return WIDTH, height


def shortened(text: str, limit: int = VALUE_CHARS) -> str:
    """Return the text, cut to ``limit`` characters with "…" if long."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def diagram_svg(
    rows: Sequence[DeviceSignals],
    traffic: Mapping[str, Traffic],
    colours: Colours,
    bench: str,
) -> str:
    """Draw the rig's boards, links and the latest signals as SVG.

    Args:
        rows: One row per device of ``DEVICES``, from a log's snapshot.
        traffic: Each device's recent traffic, by key; a missing key
            means none.
        colours: The palette's colours and the window's font.
        bench: What serves the calls, such as ``"Simulator"``; shown in
            the computer's box.
    """
    by_key = {row.device.key: row for row in rows}
    width, height = diagram_size([row.device for row in rows])
    found = boards([row.device for row in rows])
    tops = []
    y = MARGIN
    for board in found:
        tops.append(y)
        y += board_height(board) + BOARD_GAP
    bottom = y - BOARD_GAP
    pc_right = MARGIN + PC_WIDTH
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}"'
        f' height="{height}" viewBox="0 0 {width} {height}">',
        f'<g font-family="{escape(colours.font)}" fill="{colours.text}">',
        _box(MARGIN, MARGIN, PC_WIDTH, bottom - MARGIN, colours, True),
        _text(
            MARGIN + PC_WIDTH / 2,
            (MARGIN + bottom) / 2 - 6,
            "motorbench",
            colours.text,
            size=16,
            bold=True,
            anchor="middle",
        ),
        _text(
            MARGIN + PC_WIDTH / 2,
            (MARGIN + bottom) / 2 + 16,
            bench,
            colours.muted,
            size=13,
            anchor="middle",
        ),
    ]
    for board, top in zip(found, tops, strict=True):
        members = [by_key[device.key] for device in board.devices]
        in_use = any(row.in_use for row in members)
        flows = [traffic.get(row.device.key) for row in members]
        sent = any(flow is not None and flow.sent for flow in flows)
        received = any(flow is not None and flow.received for flow in flows)
        middle = top + board_height(board) / 2
        parts += _link(
            pc_right, middle, board.link, in_use, sent, received, colours
        )
        parts.append(
            _box(
                BOARD_X,
                top,
                WIDTH - MARGIN - BOARD_X,
                board_height(board),
                colours,
                in_use,
            )
        )
        parts.append(
            _text(
                BOARD_X + 14,
                top + 19,
                board.name,
                colours.text if in_use else colours.muted,
                size=15,
                bold=True,
            )
        )
        for index, row in enumerate(members):
            row_top = top + BOARD_HEADER + index * ROW_HEIGHT
            parts += _row(row, traffic.get(row.device.key), row_top, colours)
    parts += _legend(bottom + MARGIN, colours)
    parts.append("</g></svg>")
    return "\n".join(parts)


def _row(
    row: DeviceSignals, flow: Traffic | None, top: float, colours: Colours
) -> list[str]:
    """Draw one device's row: its marker, name, values and counts."""
    active = flow is not None and (flow.sent or flow.received)
    x = BOARD_X
    right = WIDTH - MARGIN - 14
    centre = top + ROW_HEIGHT / 2
    if not row.in_use:
        marker = (
            f'<circle cx="{x + 22}" cy="{centre}" r="6" fill="none"'
            f' stroke="{colours.muted}" stroke-width="1.5"/>'
        )
    else:
        fill = colours.accent if active else colours.muted
        marker = f'<circle cx="{x + 22}" cy="{centre}" r="6" fill="{fill}"/>'
    parts = [
        f'<line x1="{x + 10}" y1="{top}" x2="{right + 4}" y2="{top}"'
        f' stroke="{colours.muted}" stroke-width="0.5"/>',
        marker,
        _text(
            x + 38,
            centre + 5,
            row.device.name,
            colours.text if row.in_use else colours.muted,
            size=14,
            bold=True,
        ),
    ]
    if not row.in_use:
        parts.append(_text(x + VALUE_X, centre + 5, NOT_USED, colours.muted))
        return parts
    parts += [
        _text(
            x + VALUE_X,
            top + 17,
            f"→ {shortened(row.sent)}",
            colours.text if row.sent != NOTHING_YET else colours.muted,
        ),
        _text(
            x + VALUE_X,
            top + 35,
            f"← {shortened(row.received)}",
            colours.text if row.received != NOTHING_YET else colours.muted,
        ),
        _text(
            right,
            top + 17,
            f"{row.sent_count:,} sent",
            colours.muted,
            size=12,
            anchor="end",
        ),
        _text(
            right,
            top + 35,
            f"{row.received_count:,} returned",
            colours.muted,
            size=12,
            anchor="end",
        ),
    ]
    return parts


def _link(
    x: float,
    middle: float,
    label: str,
    in_use: bool,
    sent: bool,
    received: bool,
    colours: Colours,
) -> list[str]:
    """Draw a link: its label, and an arrow each way."""
    upper = middle - ARROW_OFFSET
    lower = middle + ARROW_OFFSET
    return [
        _text(
            (x + BOARD_X) / 2,
            upper - 8,
            label,
            colours.text if in_use else colours.muted,
            size=12,
            anchor="middle",
        ),
        *_arrow(x, BOARD_X, upper, in_use, sent, colours),
        *_arrow(BOARD_X, x, lower, in_use, received, colours),
    ]


def _arrow(
    start: float,
    end: float,
    y: float,
    in_use: bool,
    active: bool,
    colours: Colours,
) -> list[str]:
    """Draw a horizontal arrow from ``start`` to ``end``."""
    if not in_use:
        colour, width, dash = colours.muted, IDLE_WIDTH, UNUSED_DASH
    elif active:
        colour, width, dash = colours.accent, ACTIVE_WIDTH, ""
    else:
        colour, width, dash = colours.text, IDLE_WIDTH, ""
    direction = 1 if end > start else -1
    base = end - direction * ARROW_HEAD
    dashes = f' stroke-dasharray="{dash}"' if dash else ""
    half = ARROW_HEAD / 2
    return [
        f'<line x1="{start}" y1="{y}" x2="{base}" y2="{y}"'
        f' stroke="{colour}" stroke-width="{width}"{dashes}/>',
        f'<polygon points="{end},{y} {base},{y - half} {base},{y + half}"'
        f' fill="{colour}"/>',
    ]


def _legend(top: float, colours: Colours) -> list[str]:
    """Draw the legend: the arrows' meaning and their colours."""
    y = top + 12
    items = (
        ("Command to the board", 1, True, False),
        ("Reading from the board", -1, True, False),
        ("Messages within the last second", 1, True, True),
        ("Not used in this setup", 1, False, False),
    )
    parts = []
    x = float(MARGIN)
    for label, direction, in_use, active in items:
        start, end = (x, x + 36) if direction > 0 else (x + 36, x)
        parts += _arrow(start, end, y, in_use, active, colours)
        parts.append(_text(x + 46, y + 5, label, colours.text, size=13))
        x += 270
    return parts


def _box(
    x: float,
    y: float,
    width: float,
    height: float,
    colours: Colours,
    in_use: bool,
) -> str:
    """Draw a box with rounded corners, dashed when not in use."""
    stroke = colours.text if in_use else colours.muted
    dash = "" if in_use else f' stroke-dasharray="{UNUSED_DASH}"'
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="8"'
        f' fill="{colours.surface}" stroke="{stroke}" stroke-width="1.5"'
        f"{dash}/>"
    )


def _text(
    x: float,
    y: float,
    text: str,
    colour: str,
    *,
    size: int = 13,
    bold: bool = False,
    anchor: str = "start",
) -> str:
    """Draw one line of text, escaped for XML."""
    weight = ' font-weight="bold"' if bold else ""
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{colour}"'
        f' text-anchor="{anchor}"{weight}>{escape(text)}</text>'
    )
