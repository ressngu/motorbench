"""The computer's own clock, for runs on the rig (decision 029).

The simulator's clock moves only when a test waits. On the rig, time
moves by itself, and the test's loops must wake on time: every tick of
a ``Ticker`` is an absolute time, so a slow pass never stretches the
period (Lecture 21, slides 5 and 8), and each tick's lateness is
recorded, so every run says how well it kept time (slide 16).

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and
edited by me.
"""

import time

from motorbench.interfaces import Clock, RunStoppedError

STOP_CHECK_S = 0.01
"""Longest sleep between checks for a stop request.

STOP disables the drives at once through the safety latch (decision
006); this only bounds how long the test's thread takes to notice.
"""


class WallClock(Clock):
    """Monotonic time from when the clock was made.

    ``time.perf_counter()`` is monotonic and has the highest resolution
    Python offers. ``time.sleep()`` uses a high-resolution waitable
    timer on Windows 10 and later, and ``clock_nanosleep()`` on Linux,
    since Python 3.11. Neither operating system promises when a thread
    wakes, which is why each tick's lateness is measured.
    """

    def __init__(self) -> None:
        """Start the clock at zero."""
        super().__init__()
        self._start_s = time.perf_counter()

    def now_s(self) -> float:
        """Return seconds since the clock was made."""
        return time.perf_counter() - self._start_s

    def wait(self, duration_s: float) -> None:
        """Sleep for ``duration_s`` seconds.

        Raises:
            ValueError: If ``duration_s`` is negative.
            RunStoppedError: If a stop is requested before or while
                waiting.
        """
        if duration_s < 0.0:
            raise ValueError("duration_s cannot be negative")
        self.wait_until(self.now_s() + duration_s)

    def wait_until(self, t_s: float) -> None:
        """Sleep until ``t_s``, waking at least every ``STOP_CHECK_S``.

        Raises:
            RunStoppedError: If a stop is requested before or while
                waiting.
        """
        while True:
            if self.stop_requested:
                raise RunStoppedError
            if self.monitor is not None:
                self.monitor(self.now_s())
            remaining_s = t_s - self.now_s()
            if remaining_s <= 0.0:
                return
            time.sleep(min(remaining_s, STOP_CHECK_S))
