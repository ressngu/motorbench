"""Test parameters: what the window's form shows, declared by the model.

A test's settings declare each parameter once with ``param()``: its
label, unit and limits. The window builds its form from them and the
settings check them, so the limits live in one place (decision 004;
Lecture 19, slides 17 and 20).

AI usage: drafted with Claude; reviewed and edited by me.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


@dataclass(frozen=True)
class Param:
    """How a settings field appears in the form, and its limits.

    Attributes:
        label: Name shown to the operator.
        unit: Unit shown after the value; empty for a count.
        low: Smallest allowed value.
        high: Largest allowed value.
        decimals: Decimals the window's box shows. The box rounds what
            it holds to them, so the default and limits must need no
            more.
    """

    label: str
    unit: str
    low: float
    high: float
    decimals: int = 2


def param[T](
    default: T,
    *,
    label: str,
    unit: str = "",
    low: float,
    high: float,
    decimals: int = 2,
) -> T:
    """Declare a settings field as a parameter the window shows.

    Use it in place of a plain default in a frozen dataclass, and call
    ``check_params()`` from the dataclass's ``__post_init__``.
    """
    return field(
        default=default,
        metadata={"param": Param(label, unit, low, high, decimals)},
    )


@dataclass(frozen=True)
class ParamField:
    """One row of the form: a parameter and its value.

    Attributes:
        name: The settings field's name.
        param: Its label, unit and limits.
        value: Its value in the settings the form starts from.
        whole: Whether it takes whole numbers only, such as a count.
    """

    name: str
    param: Param
    value: float
    whole: bool


def param_fields(settings: DataclassInstance) -> list[ParamField]:
    """Return the parameters a settings object declares, in order."""
    return [
        ParamField(
            name=f.name,
            param=f.metadata["param"],
            value=getattr(settings, f.name),
            whole=isinstance(f.default, int),
        )
        for f in fields(settings)
        if "param" in f.metadata
    ]


def check_params(settings: DataclassInstance) -> None:
    """Check every parameter against its limits.

    Raises:
        ValueError: If one is outside its limits or, for a whole
            number, has a fraction. The message names the parameter in
            the operator's terms, so the window can show it as it is.
    """
    for row in param_fields(settings):
        p = row.param
        if not p.low <= row.value <= p.high:  # also catches NaN
            unit = f" {p.unit}" if p.unit else ""
            raise ValueError(
                f"{p.label} must be from {p.low:g} to {p.high:g}{unit}."
            )
        if row.whole and not float(row.value).is_integer():
            raise ValueError(f"{p.label} must be a whole number.")


def with_params[S: DataclassInstance](
    settings: S, values: Mapping[str, float]
) -> S:
    """Return a copy of ``settings`` with new parameter values.

    Whole numbers are stored as ``int``. The copy runs the settings'
    own checks, which reject values outside the limits.

    Raises:
        ValueError: If a name isn't a parameter, or a value is refused.
    """
    rows = {row.name: row for row in param_fields(settings)}
    changes: dict[str, float] = {}
    for name, value in values.items():
        if name not in rows:
            raise ValueError(f"{name!r} is not a parameter")
        row = rows[name]
        if row.whole and float(value).is_integer():
            changes[name] = int(value)
        else:
            changes[name] = value
    return replace(settings, **changes)
