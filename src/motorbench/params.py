"""Test parameters: what the window's form shows, declared by the model.

A test's settings declare each parameter once with ``param()``: its
label, unit and limits. The window builds its form from them and the
settings check them, so the limits live in one place (decision 004;
Lecture 19, slides 17 and 20). A setting that belongs to the motor,
such as its pole pairs, also names the motor value its default comes
from, with ``FromMotor`` (decision 030).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and
GPT-6.3 Astra in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

    from motorbench.motors import MotorValues


@dataclass(frozen=True)
class FromMotor:
    """Where a setting's default comes from in the motor file.

    The default is ``scale`` times the motor value ``name``, plus
    ``offset``: the phase test's current, for one, is half the
    continuous current (decision 030).

    Attributes:
        name: A field of ``MotorValues``, such as ``"pole_pairs"``.
        scale: Multiplies the motor value.
        offset: Is added after.
    """

    name: str
    scale: float = 1.0
    offset: float = 0.0

    def value(self, motor: MotorValues) -> float:
        """Return the default for this motor."""
        return self.scale * float(getattr(motor, self.name)) + self.offset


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
    motor: FromMotor | None = None,
) -> T:
    """Declare a settings field as a parameter the window shows.

    Use it in place of a plain default in a frozen dataclass, and call
    ``check_params()`` from the dataclass's ``__post_init__``. The
    default is the BotWheel's; with ``motor``, ``for_motor()`` takes it
    from another motor's file.
    """
    metadata: dict[str, Any] = {
        "param": Param(label, unit, low, high, decimals)
    }
    if motor is not None:
        metadata["motor"] = motor
    return field(default=default, metadata=metadata)


def from_motor[T](default: T, motor: FromMotor, *, label: str) -> T:
    """Declare a field the window does not show, but the motor sets.

    The label names it in a message, such as a setting above the
    motor's limit.
    """
    return field(default=default, metadata={"motor": motor, "label": label})


def floor_decimals(value: float, decimals: int) -> float:
    """Round ``value`` downward toward zero at ``decimals`` places.

    Used for safety-bounded motor defaults so widget rounding never
    pushes a default above ``SafetyLimits`` (audit F83). A small
    relative tolerance preserves exact decimal values represented
    slightly below in binary floating point.
    """
    scale = 10.0**decimals
    scaled = value * scale
    tol = 1e-12 * max(1.0, abs(scaled))
    floored = (
        math.floor(scaled + tol) if scaled >= 0.0 else math.ceil(scaled - tol)
    )
    return round(floored / scale, decimals)


def for_motor[S: DataclassInstance](settings: S, motor: MotorValues) -> S:
    """Return ``settings`` with each motor's value taken from ``motor``.

    A parameter's value is rounded to its box's decimals, as the
    window would; values sourced from ``MOTOR_LIMITS`` are floored
    toward zero so defaults never exceed ``SafetyLimits`` (audit F83).
    A whole number stays whole.

    Raises:
        ValueError: If a value falls outside its parameter's limits:
            the motor needs another protocol, set in the form.
    """
    changes: dict[str, object] = {}
    for f in fields(settings):
        source = f.metadata.get("motor")
        if source is None:
            continue
        value = source.value(motor)
        bounded = source.name in MOTOR_LIMITS
        if isinstance(f.default, int):
            changes[f.name] = (
                int(floor_decimals(value, 0)) if bounded else round(value)
            )
        elif "param" in f.metadata:
            decimals = f.metadata["param"].decimals
            changes[f.name] = (
                floor_decimals(value, decimals)
                if bounded
                else round(value, decimals)
            )
        else:
            changes[f.name] = value
    return replace(settings, **changes)


@dataclass(frozen=True)
class ParamField:
    """One row of the form: a parameter and its value.

    Attributes:
        name: The settings field's name.
        param: Its label, unit and limits.
        value: Its value in the settings the form starts from.
        inherited: Whether the motor file supplies the default.
        whole: Whether it takes whole numbers only, such as a count.
    """

    name: str
    param: Param
    value: float
    whole: bool
    inherited: bool = False


def param_fields(settings: DataclassInstance) -> list[ParamField]:
    """Return the parameters a settings object declares, in order."""
    return [
        ParamField(
            name=f.name,
            param=f.metadata["param"],
            value=getattr(settings, f.name),
            inherited="motor" in f.metadata,
            whole=isinstance(f.default, int),
        )
        for f in fields(settings)
        if "param" in f.metadata
    ]


MOTOR_LIMITS = {
    "continuous_current_a": ("continuous current", "A"),
    "peak_current_a": ("peak current", "A"),
    "max_temp_c": ("temperature limit", "°C"),
}
"""Motor values that are also safety limits: what each is, and its unit.

A setting taken from one of them may be set lower, but never above
the limit itself (decision 030).
"""


def check_motor_limits(settings: DataclassInstance, limits: object) -> None:
    """Check each setting taken from a safety limit against that limit.

    Args:
        settings: A test's settings.
        limits: The run's safety limits, with the names in
            ``MOTOR_LIMITS``.

    Raises:
        ValueError: If a setting is above its limit, naming both, so a
            run is refused before anything moves.
    """
    for f in fields(settings):
        source = f.metadata.get("motor")
        if source is None or source.name not in MOTOR_LIMITS:
            continue
        value = float(getattr(settings, f.name))
        limit = float(getattr(limits, source.name))
        if value > limit:
            p = f.metadata.get("param")
            label = p.label if p else f.metadata["label"]
            what, unit = MOTOR_LIMITS[source.name]
            raise ValueError(
                f"{label} must be at most {limit:g} {unit}, the motor's"
                f" {what}."
            )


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
        ValueError: If a name is not a parameter, or a value is refused.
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
