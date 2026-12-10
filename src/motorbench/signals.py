"""What a run sends to each device, and what each device sends back.

The window's Signals view (decision 033) lists every device a test can
talk to, where it sits on the rig and over which link, and, while a test
runs, the last command sent to it and the last reading it returned,
with counts. It shows why the program was built before the rig: the
tests talk only to the device interfaces (decision 001), the simulator
answers them today, and on the rig an adapter for each device carries
the same calls over the link shown (``docs/hardware-phase.md``).

The controller wraps each of the bench's devices in a traced one
before the run puts its safety layer on top, so what is logged is what
reaches the device. The traced devices only pass each call on and note
it: a run's results are the same with them as without
(``tests/unit/test_signals.py``).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import threading
from dataclasses import dataclass, replace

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
from motorbench.procedure import Rig

RPM_PER_RAD_S = 60.0 / (2.0 * math.pi)
"""Converts rad/s to rpm, the unit the live readings use."""

NOTHING_YET = "—"
"""Shown before a device has sent or received anything."""


@dataclass(frozen=True)
class Device:
    """A device a test can talk to, and where it is on the rig.

    Attributes:
        key: The ``Rig`` field that holds it, such as ``"drive"``.
        name: What the window calls it.
        on_the_rig: The part that will answer on the real rig.
        link: How that part is reached from the computer.
    """

    key: str
    name: str
    on_the_rig: str
    link: str


DEVICES: tuple[Device, ...] = (
    Device(
        "drive",
        "Motor's drive",
        "ODrive S1 driving the motor under test",
        "CAN at 1 Mbit/s (python-can)",
    ),
    Device(
        "absorber",
        "Absorber's drive",
        "Servo drive of the absorber motor",
        "Chosen before the rig (audit finding F34)",
    ),
    Device(
        "torque",
        "Cradle",
        "Load cells under the cradle's arm, read by the hub (STM32)",
        "USB serial, 1 kHz frames",
    ),
    Device(
        "encoder",
        "Shaft encoder",
        "Encoder on the test shaft, read by the hub",
        "USB serial, 1 kHz frames",
    ),
    Device(
        "voltage",
        "Voltage probe",
        "Analog Discovery 3, line to line through a 10:1 probe",
        "USB (pydwf)",
    ),
    Device(
        "current_probe",
        "Current probe",
        "ACS724 on a phase lead, read by the Analog Discovery 3",
        "USB (pydwf)",
    ),
    Device(
        "interlocks",
        "Interlocks",
        "E-stop, guard and shaft-lock switches, read by the hub",
        "USB serial",
    ),
    Device(
        "operator",
        "Operator",
        "You, at the rig",
        "The status bar and Continue",
    ),
)
"""Every device a test can talk to, in the order the window lists them.

The parts and links are the hardware phase's adapters
(``docs/hardware-phase.md``, "Write the adapters").
"""


@dataclass(frozen=True)
class DeviceSignals:
    """One device's signals so far in a run.

    Attributes:
        device: The device.
        in_use: Whether the run's rig has it.
        sent: The last command sent to it, in words.
        received: The last reading it returned, in words.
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
"""What a device can return; None for an operator's step done."""


class SignalLog:
    """Notes each command and reading of one run, for the window.

    The run's worker thread writes, and the window reads a snapshot
    every 50 ms, so both go through one lock. A command is kept as its
    name and value and put in words only when the window asks.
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

    def traced(self, rig: Rig) -> Rig:
        """Return the rig with its devices traced in this log."""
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
            self._in_use = {
                device.key
                for device in DEVICES
                if getattr(rig, device.key) is not None
            }
        return traced

    def note_sent(
        self, key: str, command: str, value: float | OperatorStep | None
    ) -> None:
        """Note a command sent to a device."""
        with self._lock:
            self._sent[key] = (command, value)
            self._sent_counts[key] = self._sent_counts.get(key, 0) + 1

    def note_received(self, key: str, reading: Reading) -> None:
        """Note a reading a device returned."""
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
    """Put a command in words, in the live readings' units."""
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
    """Put a reading in words, in the live readings' units."""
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
            return "Done"


def series_text(
    values: NDArray[np.float64], unit: str, scale: float = 1.0
) -> str:
    """Describe a block of samples by its size and its last value."""
    if values.size == 0:
        return "No samples"
    space = "" if unit == "°" else " "
    last = float(values[-1]) * scale
    return f"{values.size} samples, last {last:.4f}{space}{unit}"


class TracedDrive(MotorDrive):
    """A drive that notes each command and reading, and passes it on."""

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

    def measure_phase(self, current_a: float) -> PhaseMeasurement:
        """Note the command, then return the measurement, noted."""
        self._log.note_sent(self._key, "measure_phase", current_a)
        measured = self._inner.measure_phase(current_a)
        self._log.note_received(self._key, measured)
        return measured


class TracedTorqueSensor(TorqueSensor):
    """A cradle that notes each tare and block, and passes it on."""

    def __init__(self, inner: TorqueSensor, log: SignalLog, key: str) -> None:
        """Trace a torque sensor in a log, under its ``DEVICES`` key."""
        self._inner = inner
        self._log = log
        self._key = key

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
    """A shaft encoder that notes each block, and passes it on."""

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
    """A voltage probe that notes each block, and passes it on."""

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
    """A current probe that notes each block, and passes it on."""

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
    """An operator that notes each step asked and when it is done."""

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
