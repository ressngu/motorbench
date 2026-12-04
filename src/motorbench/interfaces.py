"""Hardware interfaces that every test procedure talks to.

Decision record 001 explains the choices. Each device (the simulator,
an ODrive, the sensor hub) implements one of these abstract base
classes, so a procedure runs unchanged on any of them.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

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
        """Energize the motor so it follows commands."""

    @abstractmethod
    def disable(self) -> None:
        """De-energize the motor and leave its phases floating.

        Must be safe to call more than once.
        """

    @abstractmethod
    def set_current(self, iq_a: float) -> None:
        """Command a q-axis current (torque control)."""

    @abstractmethod
    def set_velocity(self, speed_rad_s: float) -> None:
        """Command a shaft speed (velocity control)."""

    @abstractmethod
    def set_position(self, angle_rad: float) -> None:
        """Command a shaft angle (position control, decision 012)."""

    @abstractmethod
    def read_state(self) -> DriveState:
        """Return a snapshot of the drive's measurements."""

    @abstractmethod
    def measure_phase(self, current_a: float) -> PhaseMeasurement:
        """Measure the motor's phases with the drive's own calibration.

        Call with the drive disabled; it is disabled again after.
        Blocks until the measurement ends. On the ODrive, the axis's
        MOTOR_CALIBRATION state with ``calibration_current`` set to
        ``current_a``; the results are ``phase_resistance`` and
        ``phase_inductance`` (decision 017).
        """


class TorqueSensor(ABC):
    """A torque sensor that buffers timestamped samples."""

    @abstractmethod
    def tare(self) -> None:
        """Zero the sensor. Call with no load on the shaft."""

    @abstractmethod
    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Doesn't wait: only ``Clock.wait()`` lets time pass.
        """


class VoltageSensor(ABC):
    """A voltage sensor that buffers timestamped samples.

    On the rig, the Analog Discovery 3 measuring the motor's
    line-to-line voltage through a probe (decision 007).
    """

    @abstractmethod
    def read_block(self, duration_s: float) -> VoltageSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Doesn't wait: only ``Clock.wait()`` lets time pass.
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

        Doesn't wait: only ``Clock.wait()`` lets time pass.
        """


class Clock(ABC):
    """The run's sense of time, real or simulated."""

    def __init__(self) -> None:
        """Start with no stop requested."""
        self._stop = threading.Event()

    def request_stop(self) -> None:
        """Ask the running procedure to stop at its next wait.

        Safe to call from another thread, such as the GUI's.
        """
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        """Whether a stop has been requested."""
        return self._stop.is_set()

    @abstractmethod
    def now_s(self) -> float:
        """Return seconds since the run started."""

    @abstractmethod
    def wait(self, duration_s: float) -> None:
        """Let ``duration_s`` seconds pass.

        Raises:
            RunStoppedError: If a stop was requested before or while
                waiting.
        """
