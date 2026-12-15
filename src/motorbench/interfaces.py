"""Hardware interfaces that every test procedure talks to.

Decision record 001 explains the choices. Each device (the simulator,
an ODrive, the sensor hub) implements one of these abstract base
classes, so a procedure runs unchanged on any of them.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import threading
from abc import ABC, abstractmethod
from array import array
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, fields
from operator import attrgetter

import numpy as np
from numpy.typing import NDArray


class RunStoppedError(Exception):
    """Raised inside a procedure when someone asks the run to stop."""


@dataclass(frozen=True)
class DriveState:
    """Snapshot of a motor drive's measurements at one instant.

    Attributes:
        t_s: Time of the snapshot, from the run's clock.
        iq_a: Measured q-axis current. ODrive convention: equal to
            the peak phase current.
        speed_rad_s: Shaft speed.
        angle_rad: Shaft angle.
        vbus_v: DC bus voltage.
        temp_c: Motor temperature.
        ibus_a: DC bus current: positive while the drive draws power
            from the supply, negative while it returns power (ODrive's
            ibus; decision 016).
    """

    t_s: float
    iq_a: float
    speed_rad_s: float
    angle_rad: float
    vbus_v: float
    temp_c: float
    ibus_a: float


STATE_FIELDS = tuple(f.name for f in fields(DriveState))
"""A reading's fields, in order: the columns of ``drive_states.csv``."""

_state_values = attrgetter(*STATE_FIELDS)


def state_values(state: DriveState) -> tuple[float, ...]:
    """Return a reading's values, in the order of ``STATE_FIELDS``.

    Every reading of every run goes through this, twice: the safety
    check and the run folder. ``dataclasses.astuple`` copies each value
    as it goes, and took a third of a loaded test's time.
    """
    values: tuple[float, ...] = _state_values(state)
    return values


@dataclass(frozen=True)
class PhaseMeasurement:
    """What a drive measured of its motor's phases (decision 017).

    Attributes:
        resistance_ohm: Phase-to-neutral resistance, at the winding's
            temperature during the measurement.
        inductance_h: Phase-to-neutral inductance.
    """

    resistance_ohm: float
    inductance_h: float


@dataclass(frozen=True, eq=False)
class TorqueSeries:
    """Raw torque samples from the torque sensor.

    Attributes:
        t_s: Sample times, from the run's clock.
        torque_nm: Torque at each sample time.
    """

    t_s: NDArray[np.float64]
    torque_nm: NDArray[np.float64]

    def __post_init__(self) -> None:
        """Check that every sample has a time.

        Raises:
            ValueError: If the two arrays have different shapes.
        """
        if self.t_s.shape != self.torque_nm.shape:
            raise ValueError("t_s and torque_nm must have the same shape")


@dataclass(frozen=True, eq=False)
class CurrentSeries:
    """Fast samples of one phase's current from a probe (decision 023).

    Attributes:
        t_s: Sample times, from the run's clock.
        current_a: The phase's current at each sample time.
    """

    t_s: NDArray[np.float64]
    current_a: NDArray[np.float64]

    def __post_init__(self) -> None:
        """Check that every sample has a time.

        Raises:
            ValueError: If the two arrays have different shapes.
        """
        if self.t_s.shape != self.current_a.shape:
            raise ValueError("t_s and current_a must have the same shape")


@dataclass(frozen=True, eq=False)
class VoltageSeries:
    """Raw voltage samples from a voltage sensor (decision 007).

    Attributes:
        t_s: Sample times, from the run's clock.
        voltage_v: Voltage at each sample time.
    """

    t_s: NDArray[np.float64]
    voltage_v: NDArray[np.float64]

    def __post_init__(self) -> None:
        """Check that every sample has a time.

        Raises:
            ValueError: If the two arrays have different shapes.
        """
        if self.t_s.shape != self.voltage_v.shape:
            raise ValueError("t_s and voltage_v must have the same shape")


@dataclass(frozen=True, eq=False)
class AngleSeries:
    """Raw shaft angles from the shaft encoder (decision 008).

    Attributes:
        t_s: Sample times, from the run's clock.
        angle_rad: Shaft angle at each sample time. It counts whole
            turns rather than wrapping at 2 pi.
    """

    t_s: NDArray[np.float64]
    angle_rad: NDArray[np.float64]

    def __post_init__(self) -> None:
        """Check that every sample has a time.

        Raises:
            ValueError: If the two arrays have different shapes.
        """
        if self.t_s.shape != self.angle_rad.shape:
            raise ValueError("t_s and angle_rad must have the same shape")


class MotorDrive(ABC):
    """A motor drive: the motor under test's, or the absorber's."""

    @abstractmethod
    def enable(self) -> None:
        """Energize the motor so it follows commands.

        On ODrive S1 CANSimple, an adapter must select the controller
        mode via ``Set_Controller_Mode`` and clear any stale setpoint
        before entering closed-loop control so the rotor does not jump
        on enable (audit F85).
        """

    @abstractmethod
    def disable(self) -> None:
        """De-energize the motor and leave its phases floating.

        Must be safe to call more than once and thread-safe to call
        from another thread while ``measure_phase()`` is running, so
        STOP can disable the drive without waiting for calibration to
        finish (decision 017, note of 2026-12-12; audit F77).
        """

    @abstractmethod
    def set_current(self, iq_a: float) -> None:
        """Command a q-axis current (torque control).

        ODrive S1 CANSimple has no ``Set_Input_Current`` command; it
        takes ``Set_Input_Torque`` (``0x00E``) in N·m and divides by
        ``<axis>.config.motor.torque_constant`` internally. The adapter
        must scale ``iq_a`` by the drive's configured torque constant
        (or configure ``torque_constant = 1.0``) and set torque-control
        mode before commanding (audit F85).
        """

    @abstractmethod
    def set_velocity(self, speed_rad_s: float) -> None:
        """Command a shaft speed (velocity control)."""

    @abstractmethod
    def set_position(self, angle_rad: float) -> None:
        """Command a shaft angle (position control, decision 012)."""

    @abstractmethod
    def read_state(self) -> DriveState:
        """Return a snapshot of the drive's measurements.

        On ODrive S1 CANSimple, ``DriveState`` combines 1 ms cyclic
        frames (``Get_Encoder_Estimates`` ``0x009`` and ``Get_Iq``
        ``0x014``) with 10 ms cyclic frames (``Get_Bus_Voltage_Current``
        ``0x017`` and ``Get_Temperature`` ``0x015``). The adapter must
        stamp ``DriveState.t_s`` from the 1 ms stream so periodic loops
        see distinct 1 ms timestamps, while enforcing internal staleness
        timeouts on the 10 ms bus and temperature streams so silent or
        unconfigured frames cannot go unnoticed (audit F85).
        """

    @abstractmethod
    def measure_phase(
        self,
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        """Measure the motor's phases with the drive's own calibration.

        Call with the drive disabled; it is disabled again after.
        Blocks until the measurement ends. On the ODrive S1 over
        CANSimple, the adapter writes ``calibration_current`` and reads
        ``phase_resistance`` and ``phase_inductance`` through ``RxSdo``
        (``0x004``) and ``TxSdo`` (``0x005``) using the firmware's
        ``flat_endpoints.json`` endpoint IDs around the axis's
        ``MOTOR_CALIBRATION`` state (decision 017; audit F85).
        Enter ``start_guard`` just for the start command, through
        submission to the bus. If entry fails, do not start. Forward
        the guard through decorators. Wait outside it (audit F97) so
        another thread may call ``disable()`` concurrently on STOP; an
        adapter must serialize bus access safely and leave the drive
        disabled (audit F77).
        """


class TorqueSensor(ABC):
    """A torque sensor that buffers timestamped samples."""

    @property
    def history_s(self) -> float:
        """Available history in seconds, unlimited unless specified."""
        return math.inf

    @abstractmethod
    def tare(self) -> None:
        """Zero the sensor. Call with no load on the shaft."""

    @abstractmethod
    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Does not wait: only ``Clock.wait()`` lets time pass.
        """


class CurrentProbe(ABC):
    """A fast probe on one of the motor's phase leads (decision 023).

    On the rig, the ACS724 current sensor read by the Analog Discovery
    3, far faster than the drive reports its current over CAN. Because
    the AD3 hardware FIFO holds 32,768 samples per channel, an adapter
    supporting continuous captures must stream via ``acqmodeRecord``
    over USB into a host ring buffer (audit F85).
    """

    @abstractmethod
    def read_block(self, duration_s: float) -> CurrentSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Does not wait: only ``Clock.wait()`` lets time pass.
        """


class VoltageSensor(ABC):
    """A voltage sensor that buffers timestamped samples.

    On the rig, the Analog Discovery 3 measuring the motor's
    line-to-line voltage through a probe (decision 007). Because
    ``BackEmfSettings.record_s`` allows up to 30 s (120,000 samples at
    4 kHz, 300,000 at 10 kHz), far above the AD3's 32,768-sample
    hardware FIFO, the AD3 adapter must stream continuously in
    ``acqmodeRecord`` over USB into a host ring buffer and slice the
    last ``duration_s`` on ``read_block()`` (audit F85).
    """

    @abstractmethod
    def read_block(self, duration_s: float) -> VoltageSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Does not wait: only ``Clock.wait()`` lets time pass.
        """


class ShaftEncoder(ABC):
    """The rig's own encoder, which buffers timestamped angles.

    On the rig, an encoder on the shaft between the motor and the
    absorber, read by the sensor hub at the same instants as the load
    cells (decision 008).
    """

    @abstractmethod
    def read_block(self, duration_s: float) -> AngleSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Does not wait: only ``Clock.wait()`` lets time pass.
        """


ON_TIME_S = 1e-9
"""Lateness below this is rounding in the tick's time, not lateness.

A nanosecond is far under what matters for a loop of 1 ms or more,
and over the simulated clock's rounding, about 1e-16 s.
"""


class Lateness:
    """How late each tick of a periodic loop woke, for ``run.json``.

    Lecture 21 (slide 16) judges a real-time loop by its worst case:
    the maximum and the 99.99th percentile of its lateness, not the
    mean (decision 029).
    """

    def __init__(self) -> None:
        """Start with no ticks."""
        self._late_s = array("d")
        self._periods_s = array("d")

    def __len__(self) -> int:
        """Return how many ticks have been recorded."""
        return len(self._late_s)

    def add(self, late_s: float, period_s: float) -> None:
        """Record one tick: how late it woke, and its loop's period.

        Less than ``ON_TIME_S`` late counts as on time.
        """
        self._late_s.append(late_s if late_s > ON_TIME_S else 0.0)
        self._periods_s.append(period_s)

    def late_s(self, since: int = 0) -> NDArray[np.float64]:
        """Return each tick's lateness from tick ``since`` on."""
        return np.array(self._late_s[since:], dtype=np.float64)

    def summary(self, since: int = 0) -> dict[str, float]:
        """Return the ticks from ``since`` on, summed up.

        Keys: ``ticks``; ``late_max_ms`` and ``late_p9999_ms``, the
        99.99th percentile, taken as the next observed value up; and
        ``late_over_period``, the ticks later than their own period,
        which a loop sends late or together.
        """
        late = self.late_s(since)
        period = np.array(self._periods_s[since:], dtype=np.float64)
        if late.size == 0:
            return {"ticks": 0}
        return {
            "ticks": int(late.size),
            "late_max_ms": 1e3 * float(late.max()),
            "late_p9999_ms": 1e3
            * float(np.percentile(late, 99.99, method="higher")),
            "late_over_period": int(np.count_nonzero(late > period)),
        }


class Ticker:
    """Wakes at fixed times: its start, plus a whole number of periods.

    A loop that waits a period after its work stretches each period by
    the work's own time, and drifts; one that waits until the next
    tick keeps its period (Lecture 21, slides 5 and 8; decision 029).
    Each tick's lateness goes to the clock's record.
    """

    def __init__(self, clock: Clock, period_s: float) -> None:
        """Start the ticks from the clock's present time.

        Raises:
            ValueError: If the period is not positive.
        """
        if not (math.isfinite(period_s) and period_s > 0.0):
            raise ValueError("A ticker's period must be positive and finite.")
        self._clock = clock
        self._period_s = period_s
        self._start_s = clock.now_s()
        self._ticks = 0

    def wait(self) -> None:
        """Wait until the next tick, and record how late it woke.

        Raises:
            RunStoppedError: If a stop was requested before or while
                waiting.
        """
        self._ticks += 1
        tick_s = self._start_s + self._ticks * self._period_s
        self._clock.wait_until(tick_s)
        self._clock.lateness.add(self._clock.now_s() - tick_s, self._period_s)


class Clock(ABC):
    """The run's sense of time, real or simulated."""

    def __init__(self) -> None:
        """Start with no stop requested and no ticks."""
        self.monitor: Callable[[float], None] | None = None
        self._stop = threading.Event()
        self.lateness = Lateness()
        """Every tick of this clock's tickers (decision 029)."""

    def request_stop(self) -> None:
        """Ask the running procedure to stop at its next wait.

        Safe to call from another thread, such as the GUI's.
        """
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        """Whether a stop has been requested."""
        return self._stop.is_set()

    @property
    def real_time(self) -> bool:
        """Whether time passes by itself, so ticks can be late.

        False for a simulated clock running as fast as it can, whose
        time moves only when a test waits.
        """
        return True

    @abstractmethod
    def now_s(self) -> float:
        """Return seconds since the run started."""

    @abstractmethod
    def wait(self, duration_s: float) -> None:
        """Let ``duration_s`` seconds pass.

        During waits call the run's monitor with the current time
        at least every 10 ms when installed (audit F99).

        Raises:
            RunStoppedError: If a stop was requested before or while
                waiting.
        """

    def wait_until(self, t_s: float) -> None:
        """Let time pass until ``t_s``, in seconds since the start.

        Returns at once if that time has passed.

        Raises:
            RunStoppedError: If a stop was requested before or while
                waiting.
        """
        self.wait(max(0.0, t_s - self.now_s()))

    def ticker(self, period_s: float) -> Ticker:
        """Return a ticker that wakes every ``period_s`` from now."""
        return Ticker(self, period_s)


@dataclass(frozen=True)
class HangMasses:
    """Hang masses on the cradle's calibration arm (decision 018).

    Attributes:
        mass_kg: The total mass to leave hanging; 0 takes all of it off.
        arm_m: The lever arm from the motor's axis to the hanger.
            Positive on the arm that turns the cradle the way positive
            torque does, negative on the other.
    """

    mass_kg: float
    arm_m: float

    @property
    def instruction(self) -> str:
        """The step in the operator's words."""
        if self.mass_kg == 0.0:
            return "Take every mass off the arm, then press Continue."
        side = "positive" if self.arm_m > 0.0 else "negative"
        return (
            f"Hang {self.mass_kg:g} kg in all on the {side} arm,"
            f" {abs(self.arm_m) * 1e3:g} mm from the axis, then press"
            " Continue."
        )


@dataclass(frozen=True)
class ShortPhases:
    """Short the motor's phases together, or undo it (decision 021).

    Attributes:
        shorted: True to short them, with the leads off the drive;
            False to separate them and connect the drive again.
    """

    shorted: bool

    @property
    def instruction(self) -> str:
        """The step in the operator's words."""
        if self.shorted:
            return (
                "Disconnect the motor's three phase leads from its drive"
                " and join them together, then press Continue."
            )
        return (
            "Separate the motor's phase leads and connect them to its"
            " drive again, then press Continue."
        )


DEGREES_PER_TURN = 360.0
"""One turn of the shaft, in degrees."""


def turn_and_angle(angle_deg: float, decimals: int = 2) -> tuple[int, float]:
    """Split a shaft angle into whole turns and the angle within one.

    A drive counts its position across turns: ODrive's ``pos_estimate``
    is in turns from where the drive started. A multi-turn encoder gives
    the same position as a count of revolutions and an angle within one,
    and the window shows the shaft's angle that way (decision 004).
    Turns are counted down from zero, so -1° is 359° of turn -1, and an
    angle that would show as 360 at ``decimals`` places is 0° of the
    next turn.

    Args:
        angle_deg: The angle, counted across turns.
        decimals: The places the angle is shown to.

    Raises:
        ValueError: If ``angle_deg`` is not finite (audit F82).
    """
    if not math.isfinite(angle_deg):
        raise ValueError(f"Angle must be finite, not {angle_deg}.")
    turn = math.floor(angle_deg / DEGREES_PER_TURN)
    within = angle_deg - DEGREES_PER_TURN * turn
    if round(within, decimals) >= DEGREES_PER_TURN:
        return turn + 1, 0.0
    return turn, within


@dataclass(frozen=True)
class RelockRotor:
    """Unlock the rotor, turn it to an angle and lock it (decision 027).

    Attributes:
        turn_deg: How far to turn the shaft from where it is locked.
        angle_deg: The shaft angle that turn reaches, as the drive
            reads it.
    """

    turn_deg: float
    angle_deg: float

    @property
    def instruction(self) -> str:
        """The step in the operator's words.

        The angle is given as the Angle reading shows it: within its
        turn, with the turn named when it is not the first.
        """
        turn, within = turn_and_angle(self.angle_deg)
        where = f"{within:.2f}°" + (f" (turn {turn})" if turn else "")
        return (
            f"Unlock the rotor, turn it {self.turn_deg:+.2f}° to {where} on"
            " the Angle reading, lock it again, then press Continue."
        )


type OperatorStep = HangMasses | ShortPhases | RelockRotor
"""Every step a test can ask the operator for."""


@dataclass(frozen=True)
class InterlockState:
    """The hub's safety switches at one instant (decision 032).

    Attributes:
        e_stop_released: The E-stop is out, so the drives may be
            powered.
        guard_closed: The guard over the shaft and coupling is closed.
        shaft_locked: The shaft lock is in, so the rotor cannot turn.
    """

    e_stop_released: bool
    guard_closed: bool
    shaft_locked: bool


class Interlocks(ABC):
    """The rig's interlock switches, read through the hub.

    The hub drops the drives' enables itself when the E-stop is
    pressed or the heartbeat stops; software only refuses to start a
    test the switches do not allow (decision 032).
    """

    @abstractmethod
    def read(self) -> InterlockState:
        """Return the switches' present state."""


class Operator(ABC):
    """The person at the rig, for steps only a person can do.

    On the rig, the window shows the step and waits for Continue; in
    the simulator, a simulated operator carries it out (decision 018).
    """

    @abstractmethod
    def carry_out(self, step: OperatorStep) -> None:
        """Have the step done, and return once it is.

        Raises:
            RunStoppedError: If the run is stopped first.
        """
