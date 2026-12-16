"""Motor files: published values and safety limits (decision 024).

The rig plan's DUT file. Each motor the bench tests has one TOML file
that keeps what its maker publishes, to compare measurements with, and
the limits the safety layer holds it to. The BotWheel's file ships in
the package; another motor's can be given on the command line, with
no change to the code.

Decision 030 adds what the tests start from: each published value
states its convention, and is converted to motorbench's when read; a
``[motor]`` table gives the drive's encoder counts, the gear ratio and
the thermistor; and ``MotorValues`` collects the values the tests'
settings take their defaults from.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and
GPT-6.3 Astra in Codex; reviewed and edited by me.
"""

import hashlib
import math
import tomllib
from dataclasses import dataclass, fields, replace
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

MOTOR_FILE_KEYS = frozenset({"name", "source", "published", "motor", "limits"})
"""The top-level keys a motor file may have (audit F87)."""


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

    def __post_init__(self) -> None:
        """Check that current and bus voltage limits are consistent.

        Raises:
            ValueError: If the continuous current exceeds the peak
                current or the bus voltage window is empty or negative
                (audit F79).
        """
        if not (
            math.isfinite(self.continuous_current_a)
            and math.isfinite(self.peak_current_a)
            and self.continuous_current_a <= self.peak_current_a
        ):
            raise ValueError(
                "The continuous current cannot exceed the peak current"
                f" ({self.continuous_current_a:g} A >"
                f" {self.peak_current_a:g} A)."
            )
        if not (
            math.isfinite(self.min_bus_v)
            and math.isfinite(self.max_bus_v)
            and 0.0 <= self.min_bus_v < self.max_bus_v
        ):
            raise ValueError(
                "The bus voltage window is empty or invalid:"
                f" {self.min_bus_v:g} to {self.max_bus_v:g} V"
                " (requires 0 <= min_bus_v < max_bus_v)."
            )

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
    convention: str = ""
    as_published: float | None = None


CONVENTIONS: dict[str, dict[str, float]] = {
    "kt_nm_a": {"per peak amp": 1.0, "per rms amp": 1.0 / math.sqrt(2.0)},
    "kv_rpm_v": {
        "line-to-line peak": 1.0,
        "line-to-line rms": 1.0 / math.sqrt(2.0),
    },
    "phase_resistance_ohm": {"phase to neutral": 1.0, "line to line": 0.5},
    "phase_inductance_mh": {"phase to neutral": 1.0, "line to line": 0.5},
}
"""Each convention a published value may state, and its factor to ours.

motorbench uses ODrive's conventions (decision 006, ``conventions.md``):
Kt per amp of peak phase current, Kv against the line-to-line peak
voltage, R and L phase to neutral. Torque is Kt_rms I_rms, and
I_rms = I_peak / sqrt 2, so Kt per peak amp is Kt per rms amp over
sqrt 2; likewise Kv. Measured line to line, a star winding's R and L
are twice its phase's, and a delta winding's equivalent star gives the
same factor.
"""

REQUIRED_PUBLISHED = (
    "kt_nm_a",
    "kv_rpm_v",
    "phase_resistance_ohm",
    "pole_pairs",
)
"""Published values every motor file needs: the tests start from them.

A maker that does not publish one leaves the operator to estimate it,
and the file says so in its note.
"""


@dataclass(frozen=True)
class MotorValues:
    """The values the tests' settings start from (decision 030).

    In motorbench's conventions. Currents and the temperature are the
    safety limits', since every test must stay inside them.

    Attributes:
        pole_pairs: Pole pairs.
        kt_nm_a: Torque constant, per amp of peak phase current.
        ke_v_s_rad: Back-EMF constant, line-to-line peak volts per
            rad/s: 60 / (2 pi Kv).
        phase_resistance_ohm: Phase resistance, phase to neutral.
        encoder_counts: Counts a turn of the drive's encoder.
        angle_resolution_deg: One count of it, in degrees.
        continuous_current_a: The continuous current limit.
        peak_current_a: The peak current limit.
        max_temp_c: The winding's temperature limit.
        min_bus_v: The lowest allowed bus voltage, used to cap
            open-circuit back-EMF speed (audit F55).
    """

    pole_pairs: int
    kt_nm_a: float
    ke_v_s_rad: float
    phase_resistance_ohm: float
    encoder_counts: int
    angle_resolution_deg: float
    continuous_current_a: float
    peak_current_a: float
    max_temp_c: float
    min_bus_v: float = 32.0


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
        values: What the tests' settings start from.
        source_text: The UTF-8 text read at load time.
        sha256: The file's SHA-256, so a run can name the exact file.
    """

    name: str
    published: PublishedSpec
    limits: SafetyLimits
    values: MotorValues
    sha256: str = ""
    source_text: str = ""


BOTWHEEL_FILE: Traversable = (
    files("motorbench") / "motor_files" / "botwheel.toml"
)
"""The BotWheel's motor file, which ships with motorbench."""

LIMIT_NAMES = tuple(f.name for f in fields(SafetyLimits))
"""The limits a motor file must give, all of them and no others."""

MOTOR_ENTRIES = ("encoder_counts", "gear_ratio", "thermistor")
"""The ``[motor]`` table's entries, all of them and no others."""


def load_motor(path: Path | Traversable) -> MotorFile:
    """Read and check a motor file.

    Raises:
        MotorFileError: If the file cannot be read, is not UTF-8 TOML,
            misses a value, has one it should not, or holds limits that
            cannot all hold. The message names the file and the value.
    """
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise MotorFileError(f"{path.name}: not UTF-8 text") from None
    except OSError as error:
        raise MotorFileError(
            f"{path.name}: cannot be read ({error.strerror})"
        ) from None
    return parse_motor(content, path.name)


def parse_motor(content: str, name: str) -> MotorFile:
    """Validate an unsaved motor with the same rules as a file."""
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as error:
        raise MotorFileError(f"{name}: not valid TOML: {error}") from None
    try:
        motor = _motor_from(data)
    except MotorFileError as error:
        raise MotorFileError(f"{name}: {error}") from None
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return replace(motor, sha256=digest, source_text=content)


def _motor_from(data: dict[str, Any]) -> MotorFile:
    """Build a motor from a parsed file, checking every value."""
    name = text(data, "name")
    source = text(data, "source")
    rows = data.get("published", [])
    if not isinstance(rows, list):
        raise MotorFileError("'published' must be a list of [[published]]")
    values = tuple(_spec_value(row, index) for index, row in enumerate(rows))
    keys = [value.key for value in values]
    for key in keys:
        if keys.count(key) > 1:
            raise MotorFileError(f"published value '{key}' is given twice")
    for key in REQUIRED_PUBLISHED:
        if key not in keys:
            raise MotorFileError(
                f"published value '{key}' is needed: the tests start from"
                " it (decision 030); estimate it if the maker does not give"
                " it, and say so in its note"
            )
    table = data.get("limits")
    if not isinstance(table, dict):
        raise MotorFileError("it has no [limits] table")
    limits = limits_from(table)
    published = PublishedSpec(motor=name, source=source, values=values)
    motor = MotorFile(
        name=name,
        published=published,
        limits=limits,
        values=_values(published, limits, data.get("motor")),
    )
    unknown = sorted(set(data) - MOTOR_FILE_KEYS)
    if unknown:
        # A misspelt table would otherwise be ignored (audit F87).
        raise MotorFileError(f"unknown key '{unknown[0]}' at the top level")
    return motor


def text(table: dict[str, Any], key: str, where: str = "") -> str:
    """Return a string that must be there and not be empty."""
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MotorFileError(f"{where}'{key}' must be some text")
    return value


def number(value: object, what: str) -> float:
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
    known = {"key", "label", "value", "unit", "note", "convention"}
    unknown = set(row) - known
    if unknown:
        raise MotorFileError(f"{where}unknown entries {sorted(unknown)}")
    unit = row.get("unit", "")
    note = row.get("note", "")
    convention = row.get("convention", "")
    if not all(isinstance(item, str) for item in (unit, note, convention)):
        raise MotorFileError(
            f"{where}'unit', 'note' and 'convention' must be text"
        )
    key = text(row, "key", where)
    value = number(row.get("value"), f"{where}'value'")
    factors = CONVENTIONS.get(key)
    if factors is None:
        if convention:
            raise MotorFileError(f"{where}'{key}' takes no convention")
        return SpecValue(key, text(row, "label", where), value, unit, note)
    if convention not in factors:
        raise MotorFileError(
            f"{where}'{key}' needs its convention, one of"
            f" {', '.join(repr(name) for name in factors)}"
        )
    factor = factors[convention]
    return SpecValue(
        key=key,
        label=text(row, "label", where),
        value=value * factor,
        unit=unit,
        note=note,
        convention=convention,
        as_published=None if factor == 1.0 else value,
    )


def limits_from(
    table: dict[str, Any], where: str = "[limits]"
) -> SafetyLimits:
    """Return a limits table as ``SafetyLimits``, after checks.

    Shared with rig files, whose absorber has its own limits.
    """
    missing = [name for name in LIMIT_NAMES if name not in table]
    if missing:
        raise MotorFileError(f"{where} misses {', '.join(missing)}")
    unknown = sorted(set(table) - set(LIMIT_NAMES))
    if unknown:
        raise MotorFileError(f"{where} has unknown {', '.join(unknown)}")
    values = {
        name: float(number(table[name], f"limit '{name}'"))
        for name in LIMIT_NAMES
    }
    for name, value in values.items():
        if name != "min_bus_v" and value <= 0.0:
            raise MotorFileError(f"limit '{name}' must be above zero")
    if values["continuous_current_a"] > values["peak_current_a"]:
        raise MotorFileError(
            "the continuous current cannot exceed the peak current"
        )
    if not 0.0 <= values["min_bus_v"] < values["max_bus_v"]:
        raise MotorFileError("the bus window needs 0 <= min_bus_v < max_bus_v")
    return SafetyLimits(**values)


def _values(
    published: PublishedSpec, limits: SafetyLimits, table: object
) -> MotorValues:
    """Return what the tests start from, after checking ``[motor]``."""
    if not isinstance(table, dict):
        raise MotorFileError("it has no [motor] table")
    missing = [name for name in MOTOR_ENTRIES if name not in table]
    if missing:
        raise MotorFileError(f"[motor] misses {', '.join(missing)}")
    unknown = sorted(set(table) - set(MOTOR_ENTRIES))
    if unknown:
        raise MotorFileError(f"[motor] has unknown {', '.join(unknown)}")
    counts = table["encoder_counts"]
    if isinstance(counts, bool) or not isinstance(counts, int) or counts < 1:
        raise MotorFileError("'encoder_counts' must be a whole number above 0")
    if number(table["gear_ratio"], "'gear_ratio'") != 1:
        raise MotorFileError(
            "'gear_ratio' must be 1: the tests assume the motor drives the"
            " shaft directly (decision 030)"
        )
    if table["thermistor"] is not True:
        raise MotorFileError(
            "'thermistor' must be true: the safety layer stops a run"
            " without the winding's temperature (decision 006)"
        )

    def value(key: str) -> float:
        spec = published.get(key)
        assert spec is not None  # REQUIRED_PUBLISHED checked it
        return spec.value

    pole_pairs = value("pole_pairs")
    if pole_pairs != int(pole_pairs) or pole_pairs < 1:
        raise MotorFileError("'pole_pairs' must be a whole number above 0")
    for key in ("kt_nm_a", "kv_rpm_v", "phase_resistance_ohm"):
        if value(key) <= 0.0:
            raise MotorFileError(f"published value '{key}' must be above 0")
    return MotorValues(
        pole_pairs=int(pole_pairs),
        kt_nm_a=value("kt_nm_a"),
        ke_v_s_rad=60.0 / (2.0 * math.pi * value("kv_rpm_v")),
        phase_resistance_ohm=value("phase_resistance_ohm"),
        encoder_counts=counts,
        angle_resolution_deg=360.0 / counts,
        continuous_current_a=limits.continuous_current_a,
        peak_current_a=limits.peak_current_a,
        max_temp_c=limits.max_temp_c,
        min_bus_v=limits.min_bus_v,
    )


BOTWHEEL = load_motor(BOTWHEEL_FILE)
"""The BotWheel on the rig's 36 V bus, from its motor file."""
