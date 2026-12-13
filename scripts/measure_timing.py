"""Measure how late a 1 ms loop wakes on this computer (decision 029).

Usage: uv run python scripts/measure_timing.py [--seconds S] [--write W]

A loop ticks on the computer's own clock, as a test's loops will on
the rig. Every --block-s seconds it hands a block of drive readings to
a run folder, as the loaded speed loop does with its 60,000 readings,
so the writing competes with the loop as it will in a run. It prints
what Lecture 21 (slide 16) asks for: the median, the 99.9th and
99.99th percentiles and the maximum of the lateness, a histogram, and
the longest time between two ticks. Run it for ten minutes on the
rig's computer, with the window open, for the audit's item RT-5.

--write thread is how runs write; --write inline writes in the loop's
own thread, as runs did before decision 029; --write none writes
nothing. --switch-ms sets Python's thread switch interval, 0.1 ms in a
run. --gc-off turns Python's garbage collector off, to measure whether
it matters (RT-4).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import argparse
import csv
import gc
import platform
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

import numpy as np

from motorbench.events import DriveStates
from motorbench.interfaces import DriveState, state_values
from motorbench.run_folder import SWITCH_INTERVAL_S, RunFolder
from motorbench.wall_clock import WallClock

BINS_MS = (0.1, 0.5, 1.0, 2.0, 5.0, 10.0)
"""Upper edges of the histogram's bins, in ms; the last bin is open."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the loop, then print its lateness."""
    parser = argparse.ArgumentParser(
        description="Measure a periodic loop's lateness on this computer."
    )
    parser.add_argument(
        "--seconds", type=float, default=60.0, help="how long (default 60)"
    )
    parser.add_argument(
        "--period-ms", type=float, default=1.0, help="period (default 1)"
    )
    parser.add_argument(
        "--write",
        choices=("thread", "inline", "none"),
        default="thread",
        help="how the blocks are written (default thread)",
    )
    parser.add_argument(
        "--rows", type=int, default=60_000, help="readings in each block"
    )
    parser.add_argument(
        "--block-s", type=float, default=10.0, help="time between blocks"
    )
    parser.add_argument(
        "--switch-ms",
        type=float,
        default=1e3 * SWITCH_INTERVAL_S,
        help="Python's thread switch interval (default as in a run)",
    )
    parser.add_argument(
        "--gc-off", action="store_true", help="turn garbage collection off"
    )
    args = parser.parse_args(argv)
    if not args.seconds > 0.0:
        parser.error("--seconds must be more than 0 (audit F80).")

    period_s = args.period_ms / 1000.0
    block = DriveStates(
        tuple(
            DriveState(i * period_s, 1.0, 10.0, 0.5, 36.0, 25.0, 0.2)
            for i in range(args.rows)
        )
    )
    clock = WallClock()
    with tempfile.TemporaryDirectory() as root:
        folder = RunFolder(Path(root) / "run")
        with (Path(root) / "inline.csv").open("w", newline="") as inline:
            switch_s = sys.getswitchinterval()
            sys.setswitchinterval(args.switch_ms / 1000.0)
            gc_was_on = gc.isenabled()
            if args.gc_off:
                gc.collect()
                gc.disable()
            try:
                gaps_s = tick(
                    clock,
                    round(args.seconds / period_s),
                    period_s,
                    max(1, round(args.block_s / period_s)),
                    args.write,
                    block,
                    folder,
                    inline,
                )
            finally:
                # As it was, so a caller that turned it off keeps it off
                # (audit F80).
                if gc_was_on:
                    gc.enable()
                sys.setswitchinterval(switch_s)
                folder.close()
    report(clock, gaps_s, args)
    return 0


def tick(
    clock: WallClock,
    ticks: int,
    period_s: float,
    every: int,
    write: str,
    block: DriveStates,
    folder: RunFolder,
    inline: TextIO,
) -> list[float]:
    """Tick, writing a block every ``every`` ticks; return the gaps."""
    ticker = clock.ticker(period_s)
    woke_s = clock.now_s()
    gaps_s = []
    for k in range(1, ticks + 1):
        ticker.wait()
        now_s = clock.now_s()
        gaps_s.append(now_s - woke_s)
        woke_s = now_s
        if k % every == 0:
            if write == "thread":
                folder.emit(block)
            elif write == "inline":
                csv.writer(inline).writerows(map(state_values, block.states))
                inline.flush()
    return gaps_s


def report(
    clock: WallClock, gaps_s: list[float], args: argparse.Namespace
) -> None:
    """Print the lateness summary and its histogram."""
    late_ms = 1e3 * clock.lateness.late_s()
    summary = clock.lateness.summary()
    print(
        f"Python {platform.python_version()} on {platform.platform()}:"
        f" {summary['ticks']} ticks of {args.period_ms:g} ms,"
        f" writing {args.write}, switch interval {args.switch_ms:g} ms"
        + (", garbage collection off" if args.gc_off else "")
    )
    print(
        f"Lateness: median {np.median(late_ms):.3f} ms,"
        f" 99.9% {np.percentile(late_ms, 99.9, method='higher'):.3f} ms,"
        f" 99.99% {summary['late_p9999_ms']:.3f} ms,"
        f" max {summary['late_max_ms']:.3f} ms;"
        f" {summary['late_over_period']} ticks later than a period"
    )
    edges = (0.0, *BINS_MS, np.inf)
    counts, _ = np.histogram(late_ms, bins=edges)
    labels = [f"< {b:g} ms" for b in BINS_MS] + [f">= {BINS_MS[-1]:g} ms"]
    print(
        "Histogram: "
        + ", ".join(
            f"{label}: {count}"
            for label, count in zip(labels, counts, strict=True)
        )
    )
    print(f"Longest time between ticks: {1e3 * max(gaps_s):.3f} ms")


if __name__ == "__main__":
    sys.exit(main())
