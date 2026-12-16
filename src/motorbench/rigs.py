"""Rig files: how the bench is set up (decision 031).

The rig plan's counterpart to the motor file. One TOML file says what
the bench is: the cradle's arm and load cells, which decide whether a
calibration still applies and when the cradle overloads; the supply's
bus window; the absorber with its safety limits; and which way positive
turns. A run records the file's name, its SHA-256, the cradle's setup
and the direction, so a run folder says which setup made it. The
simulated bench's file ships in the package.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and
GPT-6.3 Astra in Codex; reviewed and edited by me.
"""

import hashlib
import math
import tomllib
from dataclasses import dataclass, replace
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from motorbench.motors import (
    MotorFileError,
    SafetyLimits,
    limits_from,
    number,
    text,
)


class RigFileError(MotorFileError):
    """A rig file is missing something or holds a wrong value."""


@dataclass(frozen=True)
class CradleSetup:
    """The cradle as it is set up and calibrated.

    Attributes:
        arm_mm: The load cells' distance from the motor's axis.
        load_cells: The pair's model and serial numbers.
        full_scale_nm: The cells' full scale as a torque at that arm.
        recalibrate_days: How old a calibration may be and still apply.
        resolution_nm: The cradle indicator's digital quantization step
            in N·m, 0.0 when negligible or unquantized (audit F65, F30).
    """

    arm_mm: float
    load_cells: str
    full_scale_nm: float
    recalibrate_days: float
    resolution_nm: float = 0.0

    def __post_init__(self) -> None:
        """Check that the quantization step is finite and non-negative.

        Raises:
            ValueError: If ``resolution_nm`` is negative or non-finite.
        """
        if not (
            math.isfinite(self.resolution_nm) and self.resolution_nm >= 0.0
        ):
            raise ValueError(
                "A cradle's quantization step must be finite and"
                f" non-negative, not {self.resolution_nm}."
            )

    def identity(self) -> dict[str, object]:
        """Return what a calibration must share to apply."""
        return {"arm_mm": self.arm_mm, "load_cells": self.load_cells}


@dataclass(frozen=True)
class RigFile:
    """What a rig file holds.

    Attributes:
        name: The bench's name.
        cradle: The cradle's setup.
        min_bus_v: The supply's lowest bus voltage.
        max_bus_v: Its highest.
        absorber: The absorber's name, or None without one.
        absorber_limits: What the safety layer holds the absorber to.
        absorber_kt_nm_a: The absorber's torque constant for peak phase
            current, in N·m/A, or None without an absorber (audit F85).
        absorber_max_load_nm: The absorber's rated continuous load
            torque, in N·m, or None without an absorber (audit F85).
        interlocks: Whether the bench has the hub's E-stop, guard and
            shaft-lock switches, which every run must then read
            (decision 032).
        reading_timeout_s: How old a drive's newest reading, or the
            cradle's newest sample, may be before the run stops.
        positive: Which way positive torque and speed turn the shaft,
            seen from its end: ``"counterclockwise"`` or
            ``"clockwise"``. None if the file does not say, as for the
            simulator, which has no shaft to see (audit F19).
        source_text: The UTF-8 text read at load time.
        sha256: The file's SHA-256.
    """

    name: str
    cradle: CradleSetup
    min_bus_v: float
    max_bus_v: float
    absorber: str | None
    absorber_limits: SafetyLimits | None
    interlocks: bool = True
    reading_timeout_s: float = 0.1
    positive: str | None = None
    sha256: str = ""
    source_text: str = ""
    absorber_kt_nm_a: float | None = None
    absorber_max_load_nm: float | None = None

    def motor_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Return a motor's limits within this rig's bus window.

        The motor file gives the bus the motor may run from; the rig's
        supply gives the bus it does run from. The run holds the motor
        to both (decision 028).
        """
        supply = replace(
            limits, min_bus_v=self.min_bus_v, max_bus_v=self.max_bus_v
        )
        return limits.strictest(supply)

    def record(self) -> dict[str, object]:
        """Return what a run records about the rig file."""
        record: dict[str, object] = {
            "name": self.name,
            "sha256": self.sha256,
            "cradle": self.cradle.identity(),
        }
        if self.positive is not None:
            record["positive"] = self.positive
        return record


SIMULATED_FILE: Traversable = (
    files("motorbench") / "rig_files" / "simulated.toml"
)
"""The simulated bench's rig file, which ships with motorbench."""

CRADLE_ENTRIES = ("arm_mm", "load_cells", "full_scale_nm", "recalibrate_days")
"""The ``[cradle]`` table's required entries."""

CRADLE_OPTIONAL = ("resolution_nm",)
"""Optional ``[cradle]`` entries (audit F65 and F30)."""

DIRECTIONS = ("counterclockwise", "clockwise")
"""What ``positive`` may say: the turn seen from the shaft's end."""


def load_rig(path: Path | Traversable) -> RigFile:
    """Read and check a rig file.

    Raises:
        RigFileError: If the file cannot be read, is not UTF-8 TOML,
            misses a value, has one it should not, or holds values that
            cannot hold. The message names the file and the value.
    """
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise RigFileError(f"{path.name}: not UTF-8 text") from None
    except OSError as error:
        raise RigFileError(
            f"{path.name}: cannot be read ({error.strerror})"
        ) from None
    try:
        data = tomllib.loads(content)
        rig = _rig_from(data)
    except tomllib.TOMLDecodeError as error:
        raise RigFileError(f"{path.name}: not valid TOML: {error}") from None
    except MotorFileError as error:
        raise RigFileError(f"{path.name}: {error}") from None
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return replace(rig, sha256=digest, source_text=content)


def _rig_from(data: dict[str, Any]) -> RigFile:
    """Build a rig from a parsed file, checking every value."""
    known = {"name", "positive", "cradle", "supply", "safety", "absorber"}
    unknown = sorted(set(data) - known)
    if unknown:
        raise RigFileError(f"unknown entries {unknown}")
    name = text(data, "name")
    positive = text(data, "positive") if "positive" in data else None
    if positive is not None and positive not in DIRECTIONS:
        raise RigFileError(
            '\'positive\' must be "counterclockwise" or "clockwise",'
            " the way positive speed turns the shaft seen from its end"
        )
    cradle = _table(data, "cradle", CRADLE_ENTRIES, CRADLE_OPTIONAL)
    resolution_nm = (
        float(number(cradle["resolution_nm"], "'resolution_nm'"))
        if "resolution_nm" in cradle
        else 0.0
    )
    if not (math.isfinite(resolution_nm) and resolution_nm >= 0.0):
        raise RigFileError("'resolution_nm' must be finite and zero or above")
    setup = CradleSetup(
        arm_mm=float(number(cradle["arm_mm"], "'arm_mm'")),
        load_cells=text(cradle, "load_cells"),
        full_scale_nm=float(
            number(cradle["full_scale_nm"], "'full_scale_nm'")
        ),
        recalibrate_days=float(
            number(cradle["recalibrate_days"], "'recalibrate_days'")
        ),
        resolution_nm=resolution_nm,
    )
    for key in ("arm_mm", "full_scale_nm", "recalibrate_days"):
        if getattr(setup, key) <= 0.0:
            raise RigFileError(f"'{key}' must be above zero")
    supply = _table(data, "supply", ("min_bus_v", "max_bus_v"))
    low = float(number(supply["min_bus_v"], "'min_bus_v'"))
    high = float(number(supply["max_bus_v"], "'max_bus_v'"))
    if not 0.0 <= low < high:
        raise RigFileError("the bus window needs 0 <= min_bus_v < max_bus_v")
    safety = _table(data, "safety", ("interlocks", "reading_timeout_s"))
    if not isinstance(safety["interlocks"], bool):
        raise RigFileError("'interlocks' must be true or false")
    timeout_s = float(
        number(safety["reading_timeout_s"], "'reading_timeout_s'")
    )
    if timeout_s <= 0.0:
        raise RigFileError("'reading_timeout_s' must be above zero")
    absorber: str | None = None
    limits: SafetyLimits | None = None
    absorber_kt: float | None = None
    absorber_max_load: float | None = None
    if "absorber" in data:
        table = _table(
            data,
            "absorber",
            ("name", "kt_nm_a", "max_load_nm", "limits"),
        )
        absorber = text(table, "name")
        absorber_kt = float(number(table["kt_nm_a"], "'kt_nm_a'"))
        if not (math.isfinite(absorber_kt) and absorber_kt > 0.0):
            raise RigFileError("'kt_nm_a' must be finite and above zero")
        absorber_max_load = float(
            number(table["max_load_nm"], "'max_load_nm'")
        )
        if not (math.isfinite(absorber_max_load) and absorber_max_load > 0.0):
            raise RigFileError("'max_load_nm' must be finite and above zero")
        if not isinstance(table["limits"], dict):
            raise RigFileError("[absorber.limits] must be a table")
        limits = limits_from(table["limits"], "[absorber.limits]")
    return RigFile(
        name,
        setup,
        low,
        high,
        absorber,
        limits,
        interlocks=safety["interlocks"],
        reading_timeout_s=timeout_s,
        positive=positive,
        absorber_kt_nm_a=absorber_kt,
        absorber_max_load_nm=absorber_max_load,
    )


def _table(
    data: dict[str, Any],
    key: str,
    entries: tuple[str, ...],
    optional: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Return a table holding ``entries`` and any of ``optional``."""
    table = data.get(key)
    if not isinstance(table, dict):
        raise RigFileError(f"it has no [{key}] table")
    missing = [name for name in entries if name not in table]
    if missing:
        raise RigFileError(f"[{key}] misses {', '.join(missing)}")
    extra = sorted(set(table) - set(entries) - set(optional))
    if extra:
        raise RigFileError(f"[{key}] has unknown {', '.join(extra)}")
    return table


SIMULATED_RIG = load_rig(SIMULATED_FILE)
"""The simulated bench, from its rig file."""
