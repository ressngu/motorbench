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
    significant digits, counted after rounding, so a value that rounds
    up to the next power of ten keeps six too. An interval narrower than
    half of the value's last digit, as between noiseless simulated
    trials, is written as less than that half, such as ``3.76006 ± <
    0.000005``; one of exactly that half is written as the whole digit.
    A value without an interval keeps four significant digits, and zero
    is never written with a minus sign (audit F73).

    Raises:
        ValueError: If the interval is negative.
    """
    if u95 is not None and u95 < 0.0:
        raise ValueError(f"A 95% half-width cannot be negative: {u95}.")
    if u95 is None or math.isnan(u95) or not math.isfinite(value):
        return f"{value:.4g}"
    if math.isinf(u95):
        return f"{value:.4g} ± inf"
    if value == 0.0 and u95 == 0.0:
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
    rounded = round(value, places)
    if rounded != 0.0 and value != 0.0:
        # 0.9999996 rounds to 1.000000: count the digits again.
        places = min(
            places, MAX_DIGITS - 1 - math.floor(math.log10(abs(rounded)))
        )
        rounded = round(value, places)
    rounded += 0.0  # -0.0 is written as 0
    digits = max(places, 0)
    half = 0.5 * 10.0**-places
    if u95 < half:
        return f"{rounded:.{digits}f} ± < {half:.{max(places + 1, 0)}f}"
    # round() takes an exact half to the even digit, which can be zero.
    shown = max(round(u95, places), 10.0**-places)
    return f"{rounded:.{digits}f} ± {shown:.{digits}f}"


def with_unit(number: str, unit: str) -> str:
    """Write a number, already formatted, and its unit.

    A space separates them, except for the degree of angle (SI
    Brochure, 9th ed., Sec. 5.4.3).
    """
    return f"{number}{'' if unit == '°' else ' '}{unit}"
