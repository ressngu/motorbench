"""Unit tests for the shared Student's t intervals.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import warnings
from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest

from motorbench.intervals import (
    combined_u95,
    mean_ci,
    mean_half_widths,
    propagated_u95,
    t95,
)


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


def test_a_combined_interval_counts_its_terms_degrees_of_freedom() -> None:
    # GUM G.4.1: two equal terms of 4 degrees of freedom give
    # (2 u²)² / (2 u⁴ / 4) = 8, so t(0.975, 8) = 2.306 times sqrt(2) u.
    assert combined_u95([(1.0, 4), (1.0, 4)]) == pytest.approx(
        2.306 * math.sqrt(2), abs=1e-3
    )
    # A term known from its bounds has infinite degrees of freedom:
    # (2 u²)² / (u⁴ / 4) = 16 here, and with no Type A term, k = 1.96.
    assert combined_u95([(1.0, 4), (1.0, math.inf)]) == pytest.approx(
        2.120 * math.sqrt(2), abs=1e-3
    )
    assert combined_u95([(3.0, math.inf), (4.0, math.inf)]) == pytest.approx(
        1.959964 * 5.0
    )
    assert combined_u95([(0.0, 9)]) == 0.0


def test_a_whole_number_of_degrees_of_freedom_survives_rounding() -> None:
    # Two equal terms of 9 give 18 exactly, but these values compute it
    # as 17.999999999999996. Truncated as it stands, it would be 17, and
    # the interval 0.4% wider; on Windows that failed a test that passed
    # on Linux.
    u = 0.0005
    assert (2 * u * u) ** 2 / (2 * u**4 / 9) < 18
    assert combined_u95([(u, 9), (u, 9)]) == pytest.approx(
        t95(18) * math.sqrt(2) * u
    )


def test_fewer_than_two_values_have_no_interval() -> None:
    # Audit F73: no values divided by zero, and one value gave NaN with
    # a warning; neither has a spread to give an interval.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert mean_ci([]) is None
        assert mean_ci([5.0]) is None


def speed_bwpi(x: Any) -> Any:
    """The speed loop's BWPI, in percent, with a 15 A peak current.

    Torres et al. (2026), Eqs. 2 to 4 and 7; the inputs are J, τ_k, b,
    Kt, the nominal speed in rpm and the bandwidth.
    """
    j, tau_k, b, kt, nominal_rpm, bandwidth = x
    w = nominal_rpm * 2.0 * math.pi / 60.0
    return (
        100.0 * bandwidth * 0.8 * j * w / (0.35 * (15.0 * kt - tau_k - b * w))
    )


def test_a_propagated_interval_agrees_with_a_monte_carlo() -> None:
    # GUM Sec. 5.1.3, Note 2, against GUM Supplement 1's Monte Carlo
    # (JCGM 101:2008) for the simulated BotWheel's speed-loop BWPI, each
    # input normal with its 95% half-width (audit F24).
    values = [0.0039942, 0.05989, 0.002511, 0.9511, 180.381, 12.7538]
    u95s = [0.0000045, 0.00079, 0.000060, 0.0011, 0.024, 0.0002]
    rng = np.random.default_rng(1)
    draws = rng.normal(values, np.array(u95s) / 1.96, size=(400_000, 6))
    spread = 1.96 * float(np.std(speed_bwpi(draws.T)))
    assert propagated_u95(speed_bwpi, values, u95s) == pytest.approx(
        spread, rel=0.01
    )


def test_a_propagated_interval_is_nan_where_its_model_is_not() -> None:
    # A moved input that leaves no spare torque gives no interval.
    def inverse(x: Sequence[float]) -> float:
        return math.nan if x[0] <= 0.0 else 1.0 / x[0]

    assert math.isnan(propagated_u95(inverse, [0.5], [1.0]))
    assert propagated_u95(inverse, [2.0], [0.1]) == pytest.approx(
        0.5 * (1.0 / 1.9 - 1.0 / 2.1)
    )
