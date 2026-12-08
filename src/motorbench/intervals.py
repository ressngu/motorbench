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


def combined_u95(terms: Sequence[tuple[float, float]]) -> float:
    """Return the 95% half-width of a sum of independent contributions.

    Each term is a contribution's standard uncertainty, already times
    its sensitivity, and its degrees of freedom: math.inf for one known
    from its bounds (Type B; GUM, Sec. G.4.3). The coverage factor is
    Student's t at the Welch-Satterthwaite effective degrees of
    freedom, truncated to a whole number (GUM, Sec. G.4.1).
    """
    variance = sum(u * u for u, _ in terms)
    spread = sum(u**4 / dof for u, dof in terms if math.isfinite(dof))
    if spread == 0.0:
        return float(stats.norm.ppf(0.975)) * math.sqrt(variance)
    # Rounding can land a whole number just under itself, such as
    # 17.999999999999996 for 18, and truncating that would drop a degree
    # of freedom. Which side it lands on depends on the platform's
    # linear algebra.
    dof = math.floor(variance**2 / spread * (1.0 + 1e-9))
    return t95(dof) * math.sqrt(variance)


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
