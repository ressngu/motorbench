"""Unit tests for test parameters (decision 004).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import re
from dataclasses import dataclass

import pytest

from motorbench.controller import TESTS
from motorbench.params import (
    Param,
    ParamField,
    check_params,
    param,
    param_fields,
    with_params,
)


@dataclass(frozen=True)
class Example:
    count: int = param(3, label="Count", low=1, high=10)
    time_s: float = param(2.0, label="Time", unit="s", low=0.0, high=5.0)
    fixed: float = 1.0

    def __post_init__(self) -> None:
        check_params(self)


def test_fields_declared_with_param_become_form_rows() -> None:
    # Lecture 19, slide 17: the form is built from the model.
    assert param_fields(Example()) == [
        ParamField("count", Param("Count", "", 1, 10), 3, whole=True),
        ParamField("time_s", Param("Time", "s", 0.0, 5.0), 2.0, whole=False),
    ]


def test_new_values_are_applied_and_counts_stay_whole() -> None:
    settings = with_params(Example(), {"count": 4.0, "time_s": 5})
    assert settings == Example(count=4, time_s=5.0)
    assert isinstance(settings.count, int)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"count": 11}, "Count must be from 1 to 10."),
        ({"time_s": -0.1}, "Time must be from 0 to 5 s."),
        ({"time_s": math.nan}, "Time must be from 0 to 5 s."),
        ({"count": 2.5}, "Count must be a whole number."),
        ({"fixed": 2.0}, "'fixed' is not a parameter"),
    ],
)
def test_bad_values_are_refused_in_the_operators_terms(
    values: dict[str, float], message: str
) -> None:
    # Lecture 19, slide 20: the model decides, the GUI explains.
    with pytest.raises(ValueError, match=re.escape(message)):
        with_params(Example(), values)


def test_every_setting_fits_its_box() -> None:
    # The window's box rounds what it holds to the setting's decimals
    # (decision 004, note of 2026-12-07), so a default or limit that
    # needed more would change before the test saw it.
    for test_type in TESTS:
        for row in test_type.params():
            p = row.param
            if row.whole:
                continue
            for value in (row.value, p.low, p.high):
                assert round(value, p.decimals) == value, (
                    test_type.name,
                    row.name,
                )
