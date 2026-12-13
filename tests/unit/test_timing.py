"""Unit tests for the loops' timing: tickers, lateness, the wall clock.

Decision 029: every periodic loop wakes at absolute times, and each
tick's lateness is recorded for run.json.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import threading
import time

import pytest

from motorbench.interfaces import Lateness, RunStoppedError
from motorbench.sim import SimClock
from motorbench.wall_clock import WallClock


def sim_clock() -> SimClock:
    return SimClock(lambda _: None)


def test_ticks_fall_on_whole_periods_whatever_the_work_takes() -> None:
    # Lecture 21: a loop that waits a period after 3 ms of work drifts
    # 3 ms a pass; one that waits for the next tick doesn't.
    clock = sim_clock()
    ticker = clock.ticker(0.01)
    woke = []
    for _ in range(5):
        clock.wait(0.003)  # the pass's own work
        ticker.wait()
        woke.append(clock.now_s())
    assert woke == pytest.approx([0.01, 0.02, 0.03, 0.04, 0.05])
    assert clock.lateness.summary() == {
        "ticks": 5,
        "late_max_ms": 0.0,
        "late_p9999_ms": 0.0,
        "late_over_period": 0,
    }


def test_a_pass_longer_than_its_period_makes_the_next_tick_late() -> None:
    clock = sim_clock()
    ticker = clock.ticker(0.01)
    clock.wait(0.025)  # misses the first two ticks
    ticker.wait()  # the first tick, due at 0.01, at once
    ticker.wait()  # the second, due at 0.02, at once
    ticker.wait()  # the third, due at 0.03, on time
    assert clock.now_s() == pytest.approx(0.03)
    late = clock.lateness.late_s()
    assert late == pytest.approx([0.015, 0.005, 0.0])
    summary = clock.lateness.summary()
    assert summary["late_max_ms"] == pytest.approx(15.0)
    assert summary["late_over_period"] == 1  # only 15 ms > 10 ms


def test_lateness_is_summed_up_from_a_given_tick() -> None:
    # A run reports only its own ticks, even on a clock used before.
    lateness = Lateness()
    for late_s in (0.004, 0.0, 0.001):
        lateness.add(late_s, 0.001)
    assert lateness.summary(since=1) == {
        "ticks": 2,
        "late_max_ms": pytest.approx(1.0),
        "late_p9999_ms": pytest.approx(1.0),
        "late_over_period": 0,
    }
    assert lateness.summary(since=3) == {"ticks": 0}


def test_the_9999th_percentile_is_an_observed_lateness() -> None:
    # Of 10,000 ticks, one late by 5 ms: the worst 0.01% is that tick.
    lateness = Lateness()
    for _ in range(9_999):
        lateness.add(0.0001, 0.001)
    lateness.add(0.005, 0.001)
    summary = lateness.summary()
    assert summary["late_p9999_ms"] == pytest.approx(5.0)
    assert summary["late_over_period"] == 1


def test_rounding_in_the_ticks_time_counts_as_on_time() -> None:
    lateness = Lateness()
    lateness.add(-1e-16, 0.001)  # early, by the simulated clock's rounding
    lateness.add(2e-16, 0.001)  # late, by the same
    lateness.add(2e-9, 0.001)  # late by 2 ns: counted
    assert lateness.late_s().tolist() == [0.0, 0.0, 2e-9]


def test_only_a_paced_simulated_clock_keeps_real_time() -> None:
    assert not sim_clock().real_time
    assert SimClock(lambda _: None, speed=1.0).real_time
    assert WallClock().real_time


@pytest.mark.parametrize("period_s", [0.0, math.nan, math.inf])
def test_a_ticker_needs_a_positive_finite_period(period_s: float) -> None:
    # Audit F80: NaN and infinity passed the old check.
    with pytest.raises(ValueError, match="positive and finite"):
        sim_clock().ticker(period_s)


def test_the_wall_clock_wakes_on_its_ticks_and_records_how_late() -> None:
    # The 50th tick of 2 ms is due 100 ms after the start, however
    # late the ones before it woke; its recorded lateness is the rest.
    # Loose bounds: a CI machine may pause a thread for a long time.
    clock = WallClock()
    ticker = clock.ticker(0.002)
    start_s = clock.now_s()
    for _ in range(50):
        ticker.wait()
    elapsed_s = clock.now_s() - start_s
    assert 0.1 <= elapsed_s < 1.0
    late_s = clock.lateness.late_s()
    assert late_s.size == 50
    assert elapsed_s == pytest.approx(0.1 + late_s[-1], abs=1e-3)


def test_the_wall_clock_waits_at_least_as_long_as_asked() -> None:
    clock = WallClock()
    before_s = time.perf_counter()
    clock.wait(0.02)
    assert time.perf_counter() - before_s >= 0.02
    clock.wait_until(0.0)  # long past: returns at once
    with pytest.raises(ValueError, match="negative"):
        clock.wait(-1.0)


def test_the_wall_clock_notices_stop_within_its_check_period() -> None:
    clock = WallClock()
    stopper = threading.Timer(0.05, clock.request_stop)
    stopper.start()
    before_s = time.perf_counter()
    with pytest.raises(RunStoppedError):
        clock.wait(10.0)
    assert time.perf_counter() - before_s < 1.0  # far under the 10 s
    stopper.join()
