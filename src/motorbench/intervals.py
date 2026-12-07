"""Student's t intervals, computed one way for every test.

Each test reports half of a 95% interval (decision 009). Over repeated
trials, that is Student's t for n - 1 degrees of freedom times the
standard error of the mean. For a fitted line or curve, the degrees of
freedom are the points less the parameters fitted, and each test
passes its own. Every interval in motorbench comes from here, so a
change of method is made once.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray
from scipy import stats


def t95(dof: int) -> float:
    """Return Student's t for a two-sided 95% interval."""
    return float(stats.t.ppf(0.975, dof))


def mean_ci(values: Sequence[float | None]) -> tuple[float, float] | None:
    """Return the mean and 95% half-width, or None if one is missing.

    A value is missing if it is None or not finite, as when a trial
    found no crossing.
    """
    if any(v is None or not math.isfinite(v) for v in values):
        return None
    data = np.array(values, dtype=float)
    n = data.size
    return float(data.mean()), t95(n - 1) * float(data.std(ddof=1)) / (
        math.sqrt(n)
    )


def mean_half_widths(
    data: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Return the 95% half-width of each column's mean, for error bars.

    Each row is a trial, each column a point such as a frequency.
    """
    n = data.shape[0]
    half: NDArray[np.float64] = (
        t95(n - 1) * data.std(axis=0, ddof=1) / math.sqrt(n)
    )
    return half
