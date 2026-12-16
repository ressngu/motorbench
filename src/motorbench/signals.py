"""The commands a run sends to each device and the readings it returns.

The window's Signals view (decisions 033 and 034) draws every device of
the rig, the board that serves it and the link that reaches that board,
together with the last command sent to each device, the last reading it
returned and the number of each. The view shows why the program was
built before the rig. The tests communicate only through the device
interfaces (decision 001); the simulator serves those calls today, and
on the rig an adapter for each device carries the same calls over the
link shown (``docs/hardware-phase.md``).

The controller wraps each of the bench's devices in a traced device
before the run adds its safety layer, so the log records what reaches
each device. A traced device passes every call on unchanged and records
it, and a run's results are identical with and without tracing
(``tests/unit/test_signals.py``).

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and
edited by me.
"""

import math
import threading
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from numpy.typing import NDArray

from motorbench.interfaces import (
    AngleSeries,
    CurrentProbe,
    CurrentSeries,
    DriveState,
    HangMasses,
    Interlocks,
    InterlockState,
    MotorDrive,
    Operator,
    OperatorStep,
    PhaseMeasurement,
    RelockRotor,
    ShaftEncoder,
    ShortPhases,
    TorqueSensor,
    TorqueSeries,
    VoltageSensor,
    VoltageSeries,
)
from motorbench.procedure import Configuration, Rig, TestProcedure

RPM_PER_RAD_S = 60.0 / (2.0 * math.pi)
"""Converts rad/s to rpm, the unit the live readings use."""

NOTHING_YET = "—"
"""Shown before a device has received a command or given a reading."""


@dataclass(frozen=True)
class Device:
    """A device of the rig, and the board and link that serve it.

    Attributes:
        key: The ``Rig`` field that holds it, such as ``"drive"``.
        name: The device's name in the window.
        board: The board that serves the device on the real rig.
        link: The link between the computer and that board.
    """

    key: str
    name: str
    board: str
    link: str


HUB = "Hub (STM32)"
"""The board that reads the load cells, encoder and interlocks."""

HUB_LINK = "USB serial, 1 kHz"
"""The hub's link: one frame of samples every millisecond."""

AD3 = "Analog Discovery 3"
"""The instrument that samples the voltage and current probes."""

DEVICES: tuple[Device, ...] = (
    Device("drive", "Motor's drive", "ODrive S1", "CAN, 1 Mbit/s"),
    Device(
        "absorber",
        "Absorber's drive",
        "Absorber's servo drive",
        "To be chosen (F34)",
    ),
    Device("torque", "Cradle load cells", HUB, HUB_LINK),
    Device("encoder", "Shaft encoder", HUB, HUB_LINK),
    Device("interlocks", "Interlocks", HUB, HUB_LINK),
    Device("voltage", "Voltage probe, 10:1", AD3, "USB"),
    Device("current_probe", "Current probe, ACS724", AD3, "USB"),
    Device(
        "operator",
        "Operator",
        "Operator at the rig",
        "Operator panel, Continue",
    ),
)
"""Every device of the rig, grouped by board, in the window's order.

The boards and links are those of the hardware phase's adapters
(``docs/hardware-phase.md``, "Write the adapters").
"""


@dataclass(frozen=True)
class DeviceSignals:
    """One device's signals so far in a run.

    Attributes:
        device: The device.
        in_use: Whether the run's rig has it.
        sent: The last command sent to it, as text.
        received: The last reading it returned, as text.
        sent_count: Commands sent since the run started.
        received_count: Readings returned since the run started.
    """

    device: Device
    in_use: bool
    sent: str
    received: str
    sent_count: int
    received_count: int


type Reading = (
    DriveState
    | TorqueSeries
    | AngleSeries
    | VoltageSeries
    | CurrentSeries
    | PhaseMeasurement
    | InterlockState
    | None
)
"""What a device can return; None for a completed operator step."""


class SignalLog:
    """Records each command and reading of one run, for the window.

    The run's worker thread writes and the window reads a snapshot every
    50 ms, so both go through one lock. A command is kept as its name
    and value and converted to text only when the window asks.
    """

    def __init__(self, bench_type: str = "") -> None:
        """Start an empty log.

        Args:
            bench_type: The bench's ``type`` from its description, such
                as ``"simulator"``.
        """
        self.bench_type = bench_type
        self._lock = threading.Lock()
        self._in_use: set[str] = set()
        self._sent: dict[str, tuple[str, float | OperatorStep | None]] = {}
        self._received: dict[str, Reading] = {}
        self._sent_counts: dict[str, int] = {}
        self._received_counts: dict[str, int] = {}

    def traced(
        self, rig: Rig, procedure: TestProcedure[Any, Any] | None = None
    ) -> Rig:
        """Return the rig with its devices traced in this log.

        A device is in use if the rig has it and, when the procedure is
        given, the procedure uses it, so the Signals view draws a board
        the test leaves alone dashed (audit F87).
        """
        traced = replace(
            rig,
            drive=TracedDrive(rig.drive, self, "drive"),
            torque=TracedTorqueSensor(rig.torque, self, "torque"),
        )
        if rig.absorber is not None:
            traced = replace(
                traced, absorber=TracedDrive(rig.absorber, self, "absorber")
            )
        if rig.encoder is not None:
            traced = replace(
                traced, encoder=TracedEncoder(rig.encoder, self, "encoder")
            )
        if rig.voltage is not None:
            traced = replace(
                traced,
                voltage=TracedVoltageSensor(rig.voltage, self, "voltage"),
            )
        if rig.current_probe is not None:
            traced = replace(
                traced,
                current_probe=TracedCurrentProbe(
                    rig.current_probe, self, "current_probe"
                ),
            )
        if rig.interlocks is not None:
            traced = replace(
                traced,
                interlocks=TracedInterlocks(
                    rig.interlocks, self, "interlocks"
                ),
            )
        if rig.operator is not None:
            traced = replace(
                traced,
                operator=TracedOperator(rig.operator, self, "operator"),
            )
        with self._lock:
            used = None if procedure is None else devices_used(procedure)
            self._in_use = {
                device.key
                for device in DEVICES
                if getattr(rig, device.key) is not None
                and (used is None or device.key in used)
            }
        return traced

    def note_sent(
        self, key: str, command: str, value: float | OperatorStep | None
    ) -> None:
        """Record a command sent to a device."""
        with self._lock:
            self._sent[key] = (command, value)
            self._sent_counts[key] = self._sent_counts.get(key, 0) + 1

    def note_received(self, key: str, reading: Reading) -> None:
        """Record a reading a device returned."""
        with self._lock:
            self._received[key] = reading
            self._received_counts[key] = self._received_counts.get(key, 0) + 1

    def snapshot(self) -> tuple[DeviceSignals, ...]:
        """Return each device's signals so far, in ``DEVICES`` order."""
        with self._lock:
            in_use = set(self._in_use)
            sent = dict(self._sent)
            received = dict(self._received)
            sent_counts = dict(self._sent_counts)
            received_counts = dict(self._received_counts)
        rows = []
        for device in DEVICES:
            key = device.key
            rows.append(
                DeviceSignals(
                    device=device,
                    in_use=key in in_use,
                    sent=(
                        command_text(*sent[key])
                        if key in sent
                        else NOTHING_YET
                    ),
                    received=(
                        reading_text(received[key])
                        if key in received
                        else NOTHING_YET
                    ),
                    sent_count=sent_counts.get(key, 0),
                    received_count=received_counts.get(key, 0),
                )
            )
        return tuple(rows)


def command_text(command: str, value: float | OperatorStep | None) -> str:
    """Return a command as text, in the live readings' units."""
    if isinstance(value, HangMasses | ShortPhases | RelockRotor):
        return value.instruction
    if value is None:
        return command.replace("_", " ").capitalize()
    match command:
        case "set_current":
            return f"Hold {value:.3f} A"
        case "set_velocity":
            return f"Hold {value * RPM_PER_RAD_S:.1f} rpm"
        case "set_position":
            return f"Go to {math.degrees(value):.2f}°"
        case "measure_phase":
            return f"Measure R and L at {value:.2f} A"
        case _:
            return f"{command.replace('_', ' ').capitalize()} {value:g}"


def reading_text(reading: Reading) -> str:
    """Return a reading as text, in the live readings' units."""
    match reading:
        case DriveState():
            return (
                f"{reading.iq_a:.3f} A, "
                f"{reading.speed_rad_s * RPM_PER_RAD_S:.1f} rpm, "
                f"{reading.vbus_v:.1f} V, {reading.temp_c:.1f} °C"
            )
        case TorqueSeries():
            return series_text(reading.torque_nm, "N·m")
        case AngleSeries():
            return series_text(reading.angle_rad, "°", 180.0 / math.pi)
        case VoltageSeries():
            return series_text(reading.voltage_v, "V")
        case CurrentSeries():
            return series_text(reading.current_a, "A")
        case PhaseMeasurement():
            return (
                f"R {reading.resistance_ohm:.4f} Ω,"
                f" L {reading.inductance_h * 1e3:.3f} mH"
            )
        case InterlockState():
            return ", ".join(
                (
                    "E-stop out" if reading.e_stop_released else "E-stop in",
                    "guard closed" if reading.guard_closed else "guard open",
                    "lock in" if reading.shaft_locked else "lock out",
                )
            )
        case None:
            return "Continue pressed"


def series_text(
    values: NDArray[np.float64], unit: str, scale: float = 1.0
) -> str:
    """Describe a block of samples by its size and its last value."""
    if values.size == 0:
        return "No samples"
    space = "" if unit == "°" else " "
    last = float(values[-1]) * scale
    return f"{values.size:,} samples, last {last:.4f}{space}{unit}"


def devices_used(procedure: TestProcedure[Any, Any]) -> set[str]:
    """Return the keys of the devices a test uses, as it declares them.

    Every test uses the motor's drive and reads the interlocks before
    it starts; the absorber turns or loads the motor in the driven and
    loaded setups; the rest each test names (audit F87).
    """
    used = {"drive", "interlocks"}
    if procedure.configuration in (Configuration.DRIVEN, Configuration.LOADED):
        used.add("absorber")
    for key, needed in (
        ("torque", procedure.needs_torque),
        ("encoder", procedure.needs_encoder),
        ("voltage", procedure.needs_voltage),
        ("current_probe", procedure.needs_current_probe),
        ("operator", procedure.needs_operator),
    ):
        if needed:
            used.add(key)
    return used


class TracedDrive(MotorDrive):
    """A drive that records each call and passes it on."""

    def __init__(self, inner: MotorDrive, log: SignalLog, key: str) -> None:
        """Trace a drive in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    def enable(self) -> None:
        """Note the command, then enable the drive."""
        self._log.note_sent(self._key, "enable", None)
        self._inner.enable()

    def disable(self) -> None:
        """Note the command, then disable the drive."""
        self._log.note_sent(self._key, "disable", None)
        self._inner.disable()

    def set_current(self, iq_a: float) -> None:
        """Note the command, then pass it on."""
        self._log.note_sent(self._key, "set_current", iq_a)
        self._inner.set_current(iq_a)

    def set_velocity(self, speed_rad_s: float) -> None:
        """Note the command, then pass it on."""
        self._log.note_sent(self._key, "set_velocity", speed_rad_s)
        self._inner.set_velocity(speed_rad_s)

    def set_position(self, angle_rad: float) -> None:
        """Note the command, then pass it on."""
        self._log.note_sent(self._key, "set_position", angle_rad)
        self._inner.set_position(angle_rad)

    def read_state(self) -> DriveState:
        """Return the drive's reading, noted."""
        state = self._inner.read_state()
        self._log.note_received(self._key, state)
        return state

    def measure_phase(
        self,
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        """Note the command, then return the measurement, noted."""
        self._log.note_sent(self._key, "measure_phase", current_a)
        measured = self._inner.measure_phase(
            current_a, start_guard=start_guard
        )
        self._log.note_received(self._key, measured)
        return measured


class TracedTorqueSensor(TorqueSensor):
    """A cradle that records each tare and block and passes it on."""

    def __init__(self, inner: TorqueSensor, log: SignalLog, key: str) -> None:
        """Trace a torque sensor in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    @property
    def history_s(self) -> float:
        """History held by the underlying cradle."""
        return self._inner.history_s

    def tare(self) -> None:
        """Note the command, then tare the sensor."""
        self._log.note_sent(self._key, "tare", None)
        self._inner.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the sensor's samples, noted."""
        block = self._inner.read_block(duration_s)
        self._log.note_received(self._key, block)
        return block


class TracedEncoder(ShaftEncoder):
    """A shaft encoder that records each block and passes it on."""

    def __init__(self, inner: ShaftEncoder, log: SignalLog, key: str) -> None:
        """Trace an encoder in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    def read_block(self, duration_s: float) -> AngleSeries:
        """Return the encoder's samples, noted."""
        block = self._inner.read_block(duration_s)
        self._log.note_received(self._key, block)
        return block


class TracedVoltageSensor(VoltageSensor):
    """A voltage probe that records each block and passes it on."""

    def __init__(self, inner: VoltageSensor, log: SignalLog, key: str) -> None:
        """Trace a voltage probe in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    def read_block(self, duration_s: float) -> VoltageSeries:
        """Return the probe's samples, noted."""
        block = self._inner.read_block(duration_s)
        self._log.note_received(self._key, block)
        return block


class TracedCurrentProbe(CurrentProbe):
    """A current probe that records each block and passes it on."""

    def __init__(self, inner: CurrentProbe, log: SignalLog, key: str) -> None:
        """Trace a current probe in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    def read_block(self, duration_s: float) -> CurrentSeries:
        """Return the probe's samples, noted."""
        block = self._inner.read_block(duration_s)
        self._log.note_received(self._key, block)
        return block


class TracedInterlocks(Interlocks):
    """Interlocks that note each reading of the switches."""

    def __init__(self, inner: Interlocks, log: SignalLog, key: str) -> None:
        """Trace the interlocks in a log, under their key."""
        self._inner = inner
        self._log = log
        self._key = key

    def read(self) -> InterlockState:
        """Return the switches' state, noted."""
        state = self._inner.read()
        self._log.note_received(self._key, state)
        return state


class TracedOperator(Operator):
    """An operator that records each step and its completion."""

    def __init__(self, inner: Operator, log: SignalLog, key: str) -> None:
        """Trace the operator in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

    def carry_out(self, step: OperatorStep) -> None:
        """Note the step, have it done, then note that it is done."""
        self._log.note_sent(self._key, "carry_out", step)
        self._inner.carry_out(step)
        self._log.note_received(self._key, None)
