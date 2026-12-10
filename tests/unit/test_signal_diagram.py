"""Unit tests for the Signals view's diagram (decision 034).

The diagram must group the devices by board with one link each, mark
the arrows that carry traffic, set apart what the chosen test does not
use, and stay valid SVG whatever text a reading holds.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import xml.etree.ElementTree as ET

import pytest

from motorbench.signal_diagram import (
    ACTIVE_S,
    NOT_USED,
    ActivityTracker,
    Colours,
    Traffic,
    boards,
    diagram_size,
    diagram_svg,
    shortened,
)
from motorbench.signals import DEVICES, NOTHING_YET, Device, DeviceSignals

COLOURS = Colours("#101010", "#808080", "#1060d0", "#ffffff", "Inter")
SVG = "{http://www.w3.org/2000/svg}"


def rows(*in_use: str, sent: str = NOTHING_YET) -> list[DeviceSignals]:
    """One row per device, the named ones in use."""
    return [
        DeviceSignals(
            device,
            device.key in in_use,
            sent if device.key in in_use else NOTHING_YET,
            NOTHING_YET,
            0,
            0,
        )
        for device in DEVICES
    ]


def texts(svg: str) -> list[str]:
    return [node.text or "" for node in ET.fromstring(svg).iter(f"{SVG}text")]


def test_the_devices_are_grouped_by_board_with_one_link_each() -> None:
    found = boards()
    assert [board.name for board in found] == [
        "ODrive S1",
        "Absorber's servo drive",
        "Hub (STM32)",
        "Analog Discovery 3",
        "Operator at the rig",
    ]
    hub = found[2]
    assert [device.key for device in hub.devices] == [
        "torque",
        "encoder",
        "interlocks",
    ]
    assert sum(len(board.devices) for board in found) == len(DEVICES)


def test_a_board_with_two_links_is_refused() -> None:
    devices = [
        Device("a", "A", "Board", "CAN"),
        Device("b", "B", "Board", "USB"),
    ]
    with pytest.raises(ValueError, match="Board"):
        boards(devices)


def test_the_diagram_names_every_board_device_and_link() -> None:
    svg = diagram_svg(rows("drive"), {}, COLOURS, "Simulator")
    root = ET.fromstring(svg)
    assert (root.get("width"), root.get("height")) == tuple(
        str(n) for n in diagram_size()
    )
    shown = texts(svg)
    for board in boards():
        assert board.name in shown
        assert board.link in shown
    for device in DEVICES:
        assert device.name in shown
    assert "Simulator" in shown


def test_a_device_the_test_does_not_use_is_marked_so() -> None:
    shown = texts(diagram_svg(rows("drive"), {}, COLOURS, "Simulator"))
    # Every row but the drive's, and the legend.
    assert shown.count(NOT_USED) == len(DEVICES)


def test_only_the_arrows_with_recent_traffic_are_highlighted() -> None:
    quiet = diagram_svg(rows("drive"), {}, COLOURS, "Simulator")
    busy = diagram_svg(
        rows("drive"), {"drive": Traffic(True, False)}, COLOURS, "Simulator"
    )
    accent = f'stroke="{COLOURS.accent}"'
    # The legend shows one highlighted arrow; the busy drive adds one.
    assert quiet.count(accent) == 1
    assert busy.count(accent) == 2


def test_reading_text_is_escaped_and_long_text_shortened() -> None:
    long = "Hang 3 kg in all on the positive arm, 150 mm from the axis, then"
    svg = diagram_svg(rows("operator", sent=long + " <&>"), {}, COLOURS, "X")
    ET.fromstring(svg)  # still valid XML
    assert any(text.startswith("→ Hang 3 kg") for text in texts(svg))
    assert shortened("abcdef", 4) == "abc…"
    assert shortened("abc", 4) == "abc"


def test_traffic_stays_active_for_its_hold_time() -> None:
    tracker = ActivityTracker()
    device = DEVICES[0]
    quiet = DeviceSignals(device, True, NOTHING_YET, NOTHING_YET, 0, 0)
    sent = DeviceSignals(device, True, "Enable", NOTHING_YET, 1, 0)
    assert tracker.update([quiet], 0.0)["drive"] == Traffic(False, False)
    assert tracker.update([sent], 1.0)["drive"] == Traffic(True, False)
    later = 1.0 + ACTIVE_S
    assert tracker.update([sent], later)["drive"] == Traffic(True, False)
    assert tracker.update([sent], later + 0.1)["drive"] == Traffic(
        False, False
    )
