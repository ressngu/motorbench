"""Unit tests for events and sinks.

AI usage: drafted with Claude; reviewed and edited by me.
"""

from motorbench.events import FanOut, ListSink, Progress


def test_fan_out_passes_every_event_to_every_sink_in_order() -> None:
    first, second = ListSink(), ListSink()
    fan_out = FanOut(first, second)
    events = [Progress(1, 2, "first"), Progress(2, 2, "second")]
    for event in events:
        fan_out.emit(event)
    assert first.events == events
    assert second.events == events
