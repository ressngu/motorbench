"""Rounding a result with its interval, for headlines and the datasheet.

Every test's headline and the datasheet round the same way, as NIST
advises (decision 009, note of 2026-12-07).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math

MAX_DIGITS = 6
"""Most significant digits a value keeps (decision 012, note)."""


def with_interval(value: float, u95: float | None) -> str:
    """Write a value with its 95% interval, rounded as NIST advises.

    The interval keeps two significant digits and the value is rounded
    to the same decimal place (NIST GLP 9), but to no more than six
    significant digits. An interval narrower than the value's last
    digit, as between noiseless simulated trials, is written as less
    than half of that digit, such as ``3.76006 ± < 0.000005``. A value
    without an interval keeps four significant digits.
    """
    if u95 is None or math.isnan(u95) or not math.isfinite(value):
        return f"{value:.4g}"
    if math.isinf(u95):
        return f"{value:.4g} ± inf"
    if value == 0.0 and u95 <= 0.0:
        return "0"
    limits = []
    if value != 0.0:
        limits.append(MAX_DIGITS - 1 - math.floor(math.log10(abs(value))))
    if u95 > 0.0:
        exponent = math.floor(math.log10(u95))
        if round(u95, 1 - exponent) >= 10.0 ** (exponent + 1):
            exponent += 1  # 0.0996 rounds up to 0.10
        limits.append(1 - exponent)
    places = min(limits)
    digits = max(places, 0)
    shown = round(u95, places)
    if shown > 0.0:
        return f"{round(value, places):.{digits}f} ± {shown:.{digits}f}"
    half = 0.5 * 10.0**-places
    return (
        f"{round(value, places):.{digits}f} ± < {half:.{max(places + 1, 0)}f}"
    )


def with_unit(number: str, unit: str) -> str:
    """Write a number, already formatted, and its unit.

    A space separates them, except for the degree of angle (SI
    Brochure, 9th ed., Sec. 5.4.3).
    """
    return f"{number}{'' if unit == '°' else ' '}{unit}"
