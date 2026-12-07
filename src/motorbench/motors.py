"""Motor files: published values and safety limits (decision 024).

The rig plan's DUT file. Each motor the bench tests has one TOML file
that keeps what its maker publishes, to compare measurements with, and
the limits the safety layer holds it to. The BotWheel's file ships in
the package; another motor's can be given on the command line, with
no change to the code.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import tomllib
from dataclasses import dataclass, fields
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any


class MotorFileError(ValueError):
    """A motor file is missing something or holds a wrong value."""


@dataclass(frozen=True)
class SafetyLimits:
    """Limits that ``SafeDrive`` enforces. Units are in the names.

    Currents use ODrive's convention: phase amplitude (peak).
    """

    peak_current_a: float
    continuous_current_a: float
    peak_time_s: float
    max_temp_c: float
    max_speed_rad_s: float
    min_bus_v: float
    max_bus_v: float
    max_call_gap_s: float

    @property
    def i2t_budget_a2s(self) -> float:
        """Heat allowed above the continuous current, in A^2 * s.

        Copley Controls' I^2*t method: the peak current may flow for
        the peak time, so (peak^2 - continuous^2) * peak time.
        """
        return (
            self.peak_current_a**2 - self.continuous_current_a**2
        ) * self.peak_time_s

    def strictest(self, other: SafetyLimits) -> SafetyLimits:
        """Return the stricter of each limit in ``self`` and ``other``.

        A smaller continuous current is stricter for I^2*t too: heat
        counts from a lower current, so every current between the
        two ratings is allowed for less time.
        """
        return SafetyLimits(
            peak_current_a=min(self.peak_current_a, other.peak_current_a),
            continuous_current_a=min(
                self.continuous_current_a, other.continuous_current_a
            ),
            peak_time_s=min(self.peak_time_s, other.peak_time_s),
            max_temp_c=min(self.max_temp_c, other.max_temp_c),
            max_speed_rad_s=min(self.max_speed_rad_s, other.max_speed_rad_s),
            min_bus_v=max(self.min_bus_v, other.min_bus_v),
            max_bus_v=min(self.max_bus_v, other.max_bus_v),
            max_call_gap_s=min(self.max_call_gap_s, other.max_call_gap_s),
        )


@dataclass(frozen=True)
class SpecValue:
    """One value a manufacturer publishes.

    Attributes:
        key: The datasheet row it is compared with, such as
            ``"kt_nm_a"``.
        label: Name shown, such as ``"Torque constant"``.
        value: The published value.
        unit: Its unit.
        note: How it is defined, such as ``"phase to neutral"``.
    """

    key: str
    label: str
    value: float
    unit: str
    note: str = ""


@dataclass(frozen=True)
class PublishedSpec:
    """A motor's published values, to compare measurements with.

    Attributes:
        motor: The motor's name.
        source: Where the values come from.
        values: The values, in the order to list them.
    """

    motor: str
    source: str
    values: tuple[SpecValue, ...]

    def get(self, key: str) -> SpecValue | None:
        """Return the published value with this key, if there is one."""
        return next((v for v in self.values if v.key == key), None)


@dataclass(frozen=True)
class MotorFile:
    """What a motor file holds.

    Attributes:
        name: The motor's name, as the rig's description gives it.
        published: What its maker publishes.
        limits: What the safety layer holds it to.
    """

    name: str
    published: PublishedSpec
    limits: SafetyLimits


BOTWHEEL_FILE: Traversable = (
    files("motorbench") / "motor_files" / "botwheel.toml"
)
"""The BotWheel's motor file, which ships with motorbench."""

LIMIT_NAMES = tuple(f.name for f in fields(SafetyLimits))
"""The limits a motor file must give, all of them and no others."""


def load_motor(path: Path | Traversable) -> MotorFile:
    """Read and check a motor file.

    Raises:
        MotorFileError: If the file can't be read or isn't TOML, misses
            a value, has one it shouldn't, or holds limits that can't
            all hold. The message names the file and the value.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise MotorFileError(
            f"{path.name}: can't be read ({error.strerror})"
        ) from None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise MotorFileError(f"{path.name}: not valid TOML: {error}") from None
    try:
        return _motor_from(data)
    except MotorFileError as error:
        raise MotorFileError(f"{path.name}: {error}") from None


def _motor_from(data: dict[str, Any]) -> MotorFile:
    """Build a motor from a parsed file, checking every value."""
    name = _text(data, "name")
    source = _text(data, "source")
    rows = data.get("published", [])
    if not isinstance(rows, list):
        raise MotorFileError("'published' must be a list of [[published]]")
    values = tuple(_spec_value(row, index) for index, row in enumerate(rows))
    keys = [value.key for value in values]
    for key in keys:
        if keys.count(key) > 1:
            raise MotorFileError(f"published value '{key}' is given twice")
    table = data.get("limits")
    if not isinstance(table, dict):
        raise MotorFileError("it has no [limits] table")
    return MotorFile(
        name=name,
        published=PublishedSpec(motor=name, source=source, values=values),
        limits=_limits(table),
    )


def _text(table: dict[str, Any], key: str, where: str = "") -> str:
    """Return a string that must be there and not be empty."""
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MotorFileError(f"{where}'{key}' must be some text")
    return value


def _number(value: object, what: str) -> float:
    """Return a finite number, keeping a whole number whole."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise MotorFileError(f"{what} must be a number")
    if not math.isfinite(value):
        raise MotorFileError(f"{what} must be finite")
    return value


def _spec_value(row: object, index: int) -> SpecValue:
    """Return one [[published]] entry as a ``SpecValue``."""
    where = f"published value {index + 1}: "
    if not isinstance(row, dict):
        raise MotorFileError(f"{where}must be a [[published]] table")
    unknown = set(row) - {"key", "label", "value", "unit", "note"}
    if unknown:
        raise MotorFileError(f"{where}unknown entries {sorted(unknown)}")
    unit = row.get("unit", "")
    note = row.get("note", "")
    if not isinstance(unit, str) or not isinstance(note, str):
        raise MotorFileError(f"{where}'unit' and 'note' must be text")
    return SpecValue(
        key=_text(row, "key", where),
        label=_text(row, "label", where),
        value=_number(row.get("value"), f"{where}'value'"),
        unit=unit,
        note=note,
    )


def _limits(table: dict[str, Any]) -> SafetyLimits:
    """Return the [limits] table as ``SafetyLimits``, after checks."""
    missing = [name for name in LIMIT_NAMES if name not in table]
    if missing:
        raise MotorFileError(f"[limits] misses {', '.join(missing)}")
    unknown = sorted(set(table) - set(LIMIT_NAMES))
    if unknown:
        raise MotorFileError(f"[limits] has unknown {', '.join(unknown)}")
    values = {
        name: float(_number(table[name], f"limit '{name}'"))
        for name in LIMIT_NAMES
    }
    for name, value in values.items():
        if name != "min_bus_v" and value <= 0.0:
            raise MotorFileError(f"limit '{name}' must be above zero")
    limits = SafetyLimits(**values)
    if limits.continuous_current_a > limits.peak_current_a:
        raise MotorFileError(
            "the continuous current can't be above the peak current"
        )
    if not 0.0 <= limits.min_bus_v < limits.max_bus_v:
        raise MotorFileError("the bus window needs 0 <= min_bus_v < max_bus_v")
    return limits


BOTWHEEL = load_motor(BOTWHEEL_FILE)
"""The BotWheel on the rig's 36 V bus, from its motor file."""
