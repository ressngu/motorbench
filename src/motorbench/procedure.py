"""Base class for every test procedure, and the rig it runs on.

Each test subclasses ``TestProcedure`` and fills in its steps:
``execute()`` drives the rig and collects data, and ``analyze()``
turns that data into a result. ``run()`` calls them in order and
always disables the drive afterwards, even if something goes wrong.
That is the template method pattern from Lecture 18.

Each test also describes itself for the window: a title, a one-line
method, its parameters and a live plot, so the window builds itself
from the tests (decision 004; Lecture 19, slide 17). It also says how
the rig must be set up, which ``run()`` checks before anything moves
(decision 007), and which of its results go on the datasheet (decision
009).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Self

from motorbench.events import NULL_SINK, EventSink
from motorbench.interfaces import (
    Clock,
    CurrentProbe,
    Interlocks,
    InterlockState,
    MotorDrive,
    Operator,
    ShaftEncoder,
    TorqueSensor,
    VoltageSensor,
)
from motorbench.motors import MotorValues
from motorbench.params import (
    ParamField,
    check_motor_limits,
    for_motor,
    param_fields,
    with_params,
)
from motorbench.safety import SafetyLimits

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


class Configuration(StrEnum):
    """How the rig is set up: the rig plan's configurations.

    A ``StrEnum``, so an unknown name is refused when it is made, and
    each value is saved in ``run.json`` as plain text.
    """

    LOCKED = "locked"
    """The motor's shaft is pinned, as in the torque-constant test."""

    DRIVEN = "driven"
    """The absorber spins the motor, whose phases are open."""

    LOADED = "loaded"
    """The absorber is coupled and loads the motor, whose drive is on.

    Set up as driven; only the drives' roles differ (decision 014).
    """

    FREE = "free"
    """Nothing is attached to the motor's shaft."""


COUPLED = frozenset({Configuration.DRIVEN, Configuration.LOADED})
"""The configurations with the absorber coupled to the motor."""

LOCKED_SPEED_RAD_S = 2.0
"""Fastest a locked rotor may turn before the lock counts as slipping.

Far above lock wind-up and encoder noise, and far below what a free
wheel reaches within one reading (decision 006). Every locked test is
held to it.
"""

TARE_WAIT_S = 1.0
"""Time to collect torque samples before taring."""


@dataclass(frozen=True)
class Rig:
    """The devices a procedure uses, and how they are set up.

    Attributes:
        drive: The motor under test's drive.
        torque: The torque sensor (on the rig, the cradle).
        clock: The run's clock.
        configuration: How the rig is set up (decision 007).
        absorber: The absorber's drive, when it is coupled to the
            motor; only in the driven and loaded configurations.
        voltage: The motor's line-to-line voltage, if measured.
        encoder: The rig's shaft encoder, if fitted (decision 008).
        operator: The person at the rig, for steps such as hanging
            masses (decision 018).
        current_probe: A fast probe on a phase lead, if fitted
            (decision 023).
        interlocks: The hub's E-stop, guard and shaft-lock switches,
            if the rig has them (decision 032).
        cradle_resolution_nm: The cradle indicator's digital
            quantization step in N·m from the rig file, 0.0 when
            unquantized (audit F65).
        absorber_kt_nm_a: The absorber's torque constant for peak phase
            current from the rig file, or None to use the default
            simulated absorber's value (audit F85).
        absorber_max_load_nm: The absorber's rated continuous load
            torque from the rig file, or None to use the default
            simulated absorber's value (audit F85).
    """

    drive: MotorDrive
    torque: TorqueSensor
    clock: Clock
    configuration: Configuration = Configuration.LOCKED
    absorber: MotorDrive | None = None
    voltage: VoltageSensor | None = None
    encoder: ShaftEncoder | None = None
    operator: Operator | None = None
    current_probe: CurrentProbe | None = None
    interlocks: Interlocks | None = None
    cradle_resolution_nm: float = 0.0
    absorber_kt_nm_a: float | None = None
    absorber_max_load_nm: float | None = None

    def __post_init__(self) -> None:
        """Check that the absorber matches the configuration.

        Raises:
            ValueError: If a driven or loaded rig has no absorber, or
                another configuration has one, or absorber parameters
                are not positive finite numbers.
        """
        coupled = self.configuration in COUPLED
        if coupled and self.absorber is None:
            raise ValueError(f"A {self.configuration} rig needs an absorber.")
        if not coupled and self.absorber is not None:
            raise ValueError(
                "Only a driven or loaded rig has the absorber coupled;"
                f" this one is {self.configuration}."
            )
        if self.absorber_kt_nm_a is not None and not (
            math.isfinite(self.absorber_kt_nm_a)
            and self.absorber_kt_nm_a > 0.0
        ):
            raise ValueError(
                "The absorber's torque constant must be positive and finite."
            )
        if self.absorber_max_load_nm is not None and not (
            math.isfinite(self.absorber_max_load_nm)
            and self.absorber_max_load_nm > 0.0
        ):
            raise ValueError(
                "The absorber's maximum load must be positive and finite."
            )

    def tare(self) -> None:
        """Zero the torque sensor, once it has a second of samples.

        Call at the start of a test, with the drives off and nothing
        hung on the cradle.
        """
        self.clock.wait(TARE_WAIT_S)
        self.torque.tare()


@dataclass(frozen=True)
class LivePlot:
    """What the window plots as trials finish: two ``TrialRow`` columns.

    Attributes:
        x: Column for the horizontal axis, such as ``"current_a"``.
        y: Column for the vertical axis.
        x_label: Horizontal axis label, with its unit.
        y_label: Vertical axis label, with its unit.
        x_scale: Converts the x column, in SI units, to the unit in
            ``x_label``. The window converts at the boundary, so the
            model stays in SI (Lecture 19, slide 19).
        x_log: Whether the horizontal axis is logarithmic, as for
            frequency.
    """

    x: str
    y: str
    x_label: str
    y_label: str
    x_scale: float = 1.0
    x_log: bool = False


@dataclass(frozen=True)
class DatasheetRow:
    """One line of the datasheet, from a test's saved summary.

    Attributes:
        key: What is measured, such as ``"kt_nm_a"``. A published
            value with the same key is shown beside it, and rows from
            two tests with the same key are compared.
        label: Name shown, such as ``"Torque constant, Kt"``.
        value: The measured value.
        unit: Its unit, such as ``"N·m/A"``.
        u95: Half-width of its 95% interval, or None if the test
            gives none.
        from_cradle: Whether the value is proportional to the cradle's
            readings, so the cradle's calibration uncertainty applies
            to it, relative to the value (decision 019).
    """

    key: str
    label: str
    value: float
    unit: str
    u95: float | None = None
    from_cradle: bool = False


class TestProcedure[DataT, ResultT](ABC):
    """A test: collect data on a rig, then analyze it.

    ``DataT`` is what ``execute()`` collects and ``ResultT`` is what
    ``analyze()`` returns, so each test keeps its own precise types.
    """

    __test__ = False  # tells pytest this is not a test class

    name: ClassVar[str]
    """Short name for run folders, such as ``"torque_constant"``."""

    title: ClassVar[str]
    """Name shown in the window, such as ``"Torque constant"``."""

    method: ClassVar[str]
    """One line on how the test works and the paper it comes from."""

    live_plot: ClassVar[LivePlot | None] = None
    """What the window plots as trials finish; None plots nothing."""

    configuration: ClassVar[Configuration] = Configuration.LOCKED
    """How the rig must be set up for this test."""

    fallback_motor: ClassVar[MotorValues | None] = None
    """Winding used for checks without a file (decision 021)."""

    needs_voltage: ClassVar[bool] = False
    """Whether the test reads the motor's voltage."""

    needs_encoder: ClassVar[bool] = False
    """Whether the test reads the rig's shaft encoder."""

    needs_operator: ClassVar[bool] = False
    """Whether the test asks the operator to act (decision 018)."""

    turns_shaft: ClassVar[bool] = True
    """Whether the shaft turns when the rig is not locked, so the guard
    must be closed (decision 032); False for a test whose drives stay
    off, such as the cradle calibration."""

    needs_current_probe: ClassVar[bool] = False
    """Whether the test reads a phase's current fast (decision 023)."""

    needs_torque: ClassVar[bool] = False
    """Whether the test reads the cradle, so the Signals view draws it
    in use (audit F87)."""

    calibrated_cradle: ClassVar[bool] = False
    """Whether the cradle's readings reach the test corrected.

    If so, a run corrects them by the latest calibration of the same
    cradle setup (decisions 019 and 031). The calibration itself reads
    them raw.
    """

    trace: ClassVar[str] = "iq_a"
    """The motor's reading the window plots against time.

    A ``DriveState`` field: the drive current by default, since that
    is what a locked test commands.
    """

    def check_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> None:
        """Refuse settings the motor's limits do not allow.

        A hook with a default, for a test without settings: nothing to
        check.

        Args:
            limits: The motor's active safety limits.
            motor: The motor's values, when known, for motor-specific
                speed bounds (audit F55).
        """
        return

    @classmethod
    def params(cls, motor: MotorValues | None = None) -> list[ParamField]:
        """Return the parameters the window shows, at their defaults.

        A hook with a default: no parameters.

        Args:
            motor: The motor the defaults are for; None for the
                BotWheel's (decision 030).
        """
        return []

    @classmethod
    def from_params(
        cls, values: Mapping[str, float], motor: MotorValues | None = None
    ) -> Self:
        """Make the test from the window's parameter values.

        A hook with a default, for a test without parameters.

        Args:
            values: Parameter values by name, from ``params()``.
            motor: The motor the other settings' defaults are for.

        Raises:
            ValueError: If a value is refused. The message says why in
                the operator's terms, for the window to show.
        """
        if values:
            name = next(iter(values))
            raise ValueError(f"{name!r} is not a parameter")
        return cls()

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the datasheet's lines from a saved summary.

        A hook with a default: nothing on the datasheet. It reads the
        run folder's ``summary.json`` rather than a live result, so the
        datasheet can be made from saved runs (decision 009).

        Args:
            summary: What ``summary()`` returned, as saved.
        """
        return []

    def run(self, rig: Rig, events: EventSink = NULL_SINK) -> ResultT:
        """Run the test and return its result.

        The rig is checked first. The drives are disabled afterwards,
        whether the test finished, failed or was stopped.

        Args:
            rig: The devices to test with.
            events: Receives data as the test runs (decision 005).

        Raises:
            ValueError: If the rig is not set up for this test. Nothing
                has moved.
        """
        self.check_rig(rig)
        try:
            data = self.execute(rig, events)
        finally:
            try:
                rig.drive.disable()
            finally:  # even if the motor's drive fails to answer
                if rig.absorber is not None:
                    rig.absorber.disable()
        return self.analyze(data)

    def check_rig(self, rig: Rig) -> None:
        """Check that the rig is set up for this test.

        The one place this is checked (Lecture 18, slide 21: "Validate
        inputs in one place"). ``Run`` calls it too, so a wrong rig is
        refused before a run folder is made.

        Raises:
            ValueError: If the rig is in another configuration, or
                lacks a device the test needs. The message is in the
                operator's terms, for the window to show.
        """
        if rig.configuration is not self.configuration:
            raise ValueError(
                f"{self.title} needs the rig {self.configuration},"
                f" but it is {rig.configuration}."
            )
        if self.needs_voltage and rig.voltage is None:
            raise ValueError(
                f"{self.title} needs the motor's voltage, but the rig"
                " has no voltage sensor."
            )
        if self.needs_encoder and rig.encoder is None:
            raise ValueError(
                f"{self.title} needs the shaft angle, but the rig has no"
                " shaft encoder."
            )
        if self.needs_current_probe and rig.current_probe is None:
            raise ValueError(
                f"{self.title} needs a fast current probe on a phase lead,"
                " but the rig has none."
            )
        if self.needs_operator and rig.operator is None:
            raise ValueError(
                f"{self.title} needs an operator at the rig, but there is"
                " none to ask."
            )
        if rig.interlocks is not None:
            self.check_interlocks(rig.interlocks.read())

    def check_interlocks(self, switches: InterlockState) -> None:
        """Refuse to start unless the switches allow this test.

        The E-stop must be out. A locked test needs the shaft lock in;
        a test that turns the shaft needs the lock out and the guard
        closed (decision 032; audit item SAF-3).

        Raises:
            ValueError: If a switch is wrong, saying which.
        """
        if not switches.e_stop_released:
            raise ValueError(f"Release the E-stop before {self.title}.")
        if self.configuration is Configuration.LOCKED:
            if not switches.shaft_locked:
                raise ValueError(
                    f"{self.title} requires the shaft lock. Insert the"
                    " shaft lock."
                )
            return
        if switches.shaft_locked:
            # The cradle calibration keeps the shaft still but free
            # (audit F80).
            needs = "turns the shaft" if self.turns_shaft else "needs it free"
            raise ValueError(f"{self.title} {needs}. Remove the shaft lock.")
        if self.turns_shaft and not switches.guard_closed:
            raise ValueError(f"{self.title} turns the shaft. Close the guard.")

    def safety_limits(self, limits: SafetyLimits) -> SafetyLimits:
        """Return this test's safety limits: the motor's, or stricter.

        A hook with a default: the motor's limits, with the speed held
        to ``LOCKED_SPEED_RAD_S`` in a locked test, so a slipping lock
        stops the run (decision 006). ``record_run()`` keeps the
        stricter of each, so a test can tighten limits but never loosen
        them; an override in a locked test should start from
        ``super().safety_limits(limits)``.

        Args:
            limits: The motor's limits.
        """
        if self.configuration is Configuration.LOCKED:
            return replace(
                limits,
                max_speed_rad_s=min(
                    limits.max_speed_rad_s, LOCKED_SPEED_RAD_S
                ),
            )
        return limits

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        """Return this test's absorber limits: its own, or stricter.

        A hook with a default, like ``safety_limits()``. A test that
        spins the motor with the absorber tightens the speed here: the
        motor's own drive is disabled, and a disabled drive's readings
        are not checked (decision 006), so the absorber's are what
        guard the shaft.

        Args:
            limits: The absorber's limits.
            motor: The motor's values, when known, so driven tests can
                cap the absorber speed for non-BotWheel motors
                (audit F55).
        """
        return limits

    @abstractmethod
    def settings_dict(self) -> dict[str, object]:
        """Return the test's settings, for the run's record."""

    @abstractmethod
    def execute(self, rig: Rig, events: EventSink) -> DataT:
        """Drive the rig, emit raw data as it's read, and return it."""

    @abstractmethod
    def analyze(self, data: DataT) -> ResultT:
        """Turn raw data into a result, without touching the rig."""

    @abstractmethod
    def summary(self, result: ResultT) -> dict[str, float]:
        """Return the headline numbers of a result."""

    def headline(self, result: ResultT) -> str:
        """Return the result in one line, for the window.

        A hook with a default: the summary's values.

        Args:
            result: Output of ``analyze()``.
        """
        values = self.summary(result).items()
        return ", ".join(f"{name} = {value:.6g}" for name, value in values)

    def passed(self, result: ResultT) -> bool:
        """Return whether the result is a pass, for the window.

        A hook with a default: a measurement has no pass or fail, so it
        passes. A check, such as a rig check, overrides it, and the
        window shows a failed one as an error (audit item GUI-3).

        Args:
            result: Output of ``analyze()``.
        """
        return True

    @abstractmethod
    def plot(self, result: ResultT, path: Path) -> None:
        """Save a plot of a result to ``path``."""


class TestWithSettings[DataT, ResultT, SettingsT: DataclassInstance](
    TestProcedure[DataT, ResultT]
):
    """A test whose settings are one dataclass of ``param()`` fields.

    Every test in the window is one. It declares its settings once, in
    ``defaults()``; the window's form, the run's record and the test's
    construction all follow from them (audit item DES-3).
    """

    def __init__(self, settings: SettingsT | None = None) -> None:
        """Create the test.

        Args:
            settings: Test settings; its protocol's, ``defaults()``,
                if not given.
        """
        self.settings: SettingsT = (
            self.defaults() if settings is None else settings
        )

    @classmethod
    @abstractmethod
    def defaults(cls) -> SettingsT:
        """Return the protocol's settings for the BotWheel."""

    @classmethod
    def for_motor(cls, motor: MotorValues | None) -> SettingsT:
        """Return the protocol's settings for a motor (decision 030).

        Each setting declared with ``FromMotor`` takes the motor's
        value; with no motor, the BotWheel's defaults stand.

        Raises:
            ValueError: If a motor's value falls outside a setting's
                limits.
        """
        defaults = cls.defaults()
        return defaults if motor is None else for_motor(defaults, motor)

    @classmethod
    def params(cls, motor: MotorValues | None = None) -> list[ParamField]:
        """Return the window's settings, at the protocol's values."""
        return param_fields(cls.for_motor(motor))

    @classmethod
    def from_params(
        cls, values: Mapping[str, float], motor: MotorValues | None = None
    ) -> Self:
        """Make the test from the window's values; the rest default.

        Raises:
            ValueError: If a value is refused, saying why.
        """
        return cls(with_params(cls.for_motor(motor), values))

    def settings_dict(self) -> dict[str, object]:
        """Return the settings, for the run's record."""
        return asdict(self.settings)

    def check_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> None:
        """Refuse settings above the motor's limits (decision 030).

        Raises:
            ValueError: If a current or temperature taken from a safety
                limit is set above it.
        """
        check_motor_limits(self.settings, limits)
