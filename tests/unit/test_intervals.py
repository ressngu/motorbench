"""Unit tests for the shared Student's t intervals.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math

import numpy as np
import pytest

from motorbench.intervals import mean_ci, mean_half_widths, t95


def test_t_is_students_for_a_two_sided_95_percent_interval() -> None:
    # Tabulated values of t(0.975): 12.706 for 1 degree of freedom,
    # 2.776 for 4, 1.960 in the limit.
    assert t95(1) == pytest.approx(12.706, abs=1e-3)
    assert t95(4) == pytest.approx(2.776, abs=1e-3)
    assert t95(100_000) == pytest.approx(1.960, abs=1e-3)


def test_the_mean_and_interval_use_students_t() -> None:
    mean, half = mean_ci([1.0, 2.0, 3.0]) or (0.0, 0.0)
    assert mean == 2.0
    assert half == pytest.approx(4.303 * 1.0 / math.sqrt(3), rel=1e-3)
    assert mean_ci([1.0, None]) is None
    assert mean_ci([1.0, math.nan]) is None


def test_error_bars_are_each_columns_interval() -> None:
    trials = np.array([[1.0, 10.0], [2.0, 10.0], [3.0, 10.0]])
    half = mean_half_widths(trials)
    first = mean_ci([1.0, 2.0, 3.0])
    assert first is not None
    assert half[0] == pytest.approx(first[1])
    assert half[1] == 0.0
