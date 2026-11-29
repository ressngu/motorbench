"""Simulated test bench: a BotWheel motor, its drive and torque sensor.

Lets every test procedure run without hardware (software-in-the-loop,
Lecture 17). The classes implement the interfaces from decision 001,
so a procedure can't tell the simulator from the real rig.

Model:
    - Drive: a first-order current loop, with a PI speed loop on top
      for velocity commands.
    - Shaft: either locked (torque-constant test) or free. When free,
      J * dw/dt = Kt * i + cogging - friction, as in Lee et al. (2019),
      eq. (1), with Coulomb and viscous friction (Armstrong-Helouvry
      et al., 1994) and sinusoidal cogging.
    - Heat: the two-node model of Lee et al. (2019), Sec. II-C. Copper
      loss heats the winding, the winding heats the housing, and the
      housing cools to the air (decision 006).
    - Sensors: the drive reports current with noise, an encoder angle
      in whole counts and the winding temperature; the torque sensor
      samples once per step (1 kHz by default) into a fixed-length
      buffer, like the hub.

AI usage: drafted with Claude (Anthropic); reviewed and edited by me.
"""

import math
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from motorbench.interfaces import (
    Clock,
    DriveState,
    MotorDrive,
    RunStoppedError,
    TorqueSensor,
    TorqueSeries,
)
from motorbench.procedure import Rig


@dataclass(frozen=True)
class MotorParams:
    """Physical parameters of a motor. Units are in the names.

    Currents use ODrive's convention: phase amplitude (peak). The phase
    resistance applies at RESISTANCE_REF_C.
    """

    kt_nm_a: float
    phase_resistance_ohm: float
    phase_inductance_h: float
    pole_pairs: int
    continuous_current_a: float
    peak_current_a: float
    encoder_cpr: int
    inertia_kg_m2: float
    coulomb_friction_nm: float
    viscous_friction_nm_s_rad: float
    cogging_amplitude_nm: float
    cogging_order: int
    current_bandwidth_rad_s: float
    winding_capacity_j_k: float
    housing_capacity_j_k: float
    winding_to_housing_k_w: float
    housing_to_ambient_k_w: float


BOTWHEEL = MotorParams(
    # Published by ODrive Robotics ("ODrive Motors" specifications).
    kt_nm_a=0.951,
    phase_resistance_ohm=0.8,
    phase_inductance_h=1.7e-3,
    pole_pairs=15,
    continuous_current_a=5.0,
    peak_current_a=15.0,
    encoder_cpr=3200,
    # Assumed until measured on the rig.
    inertia_kg_m2=0.004,
    coulomb_friction_nm=0.060,
    viscous_friction_nm_s_rad=0.0025,
    cogging_amplitude_nm=0.025,
    cogging_order=270,
    current_bandwidth_rad_s=1000.0,
    # Thermal, assumed until the rig's thermal test measures them
    # (decision 006). With these, 4.5 A settles at 100 °C.
    winding_capacity_j_k=120.0,
    housing_capacity_j_k=900.0,
    winding_to_housing_k_w=0.45,
    housing_to_ambient_k_w=1.9,
)
"""ODrive BotWheel: published values, plus labelled assumptions."""

COPPER_COEFF_PER_K = 0.0039
"""Rise in copper's resistance per kelvin.

0.00393 /K at 20 °C (NBS Handbook 100); 0.0039 /K is used because the
published resistance is taken at 25 °C.
"""

RESISTANCE_REF_C = 25.0
"""Temperature at which a published phase resistance applies."""


@dataclass(frozen=True)
class MeasurementParams:
    """Noise, offset and buffer settings of the simulated sensors."""

    current_noise_a: float = 0.02
    torque_noise_nm: float = 0.005
    torque_offset_nm: float = 0.05
    buffer_s: float = 60.0
    tare_window_s: float = 0.5


DEFAULT_MEASUREMENT = MeasurementParams()
"""Sensor settings used unless a test passes its own."""


PACE_S = 0.02
"""Simulated time between checks against the wall clock, when paced.

Short enough for smooth live plots: the window redraws every 50 ms.
"""


class SimClock(Clock):
    """Simulated time that moves only when a procedure waits.

    Time is kept as a whole number of steps, so it never drifts the
    way repeatedly adding 0.001 does. By default it runs as fast as
    the computer can; with a speed, it keeps pace with real time.
    """

    def __init__(
        self,
        step: Callable[[float], None],
        dt_s: float = 1e-3,
        speed: float | None = None,
    ) -> None:
        """Create the clock.

        Args:
            step: Called once per step to advance the physics by
                ``dt_s`` seconds.
            dt_s: Length of one step.
            speed: Simulated seconds per real second, such as 1 for a
                demo that looks like the real rig. None runs as fast as
                possible, for tests.

        Raises:
            ValueError: If ``dt_s`` or ``speed`` isn't positive.
        """
        super().__init__()
        if dt_s <= 0.0:
            raise ValueError("dt_s must be positive")
        if speed is not None and speed <= 0.0:
            raise ValueError("speed must be positive")
        self._step = step
        self._dt_s = dt_s
        self._steps = 0
        self._speed = speed
        self._pace_steps = max(1, round(PACE_S / dt_s))
        self._wall_start_s: float | None = None

    def now_s(self) -> float:
        """Return seconds since the run started."""
        return self._steps * self._dt_s

    def wait(self, duration_s: float) -> None:
        """Step the physics forward by ``duration_s``.

        The duration is rounded to the nearest whole step.

        Raises:
            ValueError: If ``duration_s`` is negative.
            RunStoppedError: If a stop is requested before or while
                waiting. Time stops at the step where it was seen.
        """
        if duration_s < 0.0:
            raise ValueError("duration_s can't be negative")
        if self.stop_requested:
            raise RunStoppedError
        for _ in range(round(duration_s / self._dt_s)):
            self._steps += 1
            self._step(self._dt_s)
            if self.stop_requested:
                raise RunStoppedError
            if self._speed and self._steps % self._pace_steps == 0:
                self._keep_pace(self._speed)

    def _keep_pace(self, speed: float) -> None:
        """Sleep until real time catches up with simulated time.

        The sleep ends early if a stop is requested, so STOP still
        acts at once.

        Raises:
            RunStoppedError: If a stop is requested while sleeping.
        """
        wall_s = time.perf_counter()
        if self._wall_start_s is None:
            self._wall_start_s = wall_s - self.now_s() / speed
        ahead_s = self._wall_start_s + self.now_s() / speed - wall_s
        if ahead_s > 0.0 and self._stop.wait(ahead_s):
            raise RunStoppedError


class SimMotor:
    """The motor: its shaft (locked or free) and its temperatures."""

    def __init__(
        self,
        params: MotorParams,
        *,
        locked: bool,
        lock_angle_rad: float,
        ambient_c: float = 25.0,
        start_temp_c: float | None = None,
    ) -> None:
        """Create the motor at rest.

        Args:
            params: Motor parameters.
            locked: Whether the shaft is held still by the torque
                sensor (as in the torque-constant test).
            lock_angle_rad: Shaft angle at the start, and where it is
                held if locked.
            ambient_c: Air temperature around the motor.
            start_temp_c: Winding and housing temperature at the start,
                such as after an earlier run. Defaults to ambient.
        """
        self.params = params
        self.locked = locked
        self.angle_rad = lock_angle_rad
        self.speed_rad_s = 0.0
        self.ambient_c = ambient_c
        start_c = ambient_c if start_temp_c is None else start_temp_c
        self.winding_c = start_c
        self.housing_c = start_c

    def cogging_nm(self) -> float:
        """Return the cogging torque at the current angle."""
        p = self.params
        return -p.cogging_amplitude_nm * math.sin(
            p.cogging_order * self.angle_rad
        )

    def shaft_torque_nm(self, iq_a: float) -> float:
        """Return the torque the shaft passes to the torque sensor.

        When locked, the sensor holds the rotor against the motor's
        torque and the cogging torque. When free, nothing is attached.
        """
        if not self.locked:
            return 0.0
        return self.params.kt_nm_a * iq_a + self.cogging_nm()

    def update(self, iq_a: float, dt_s: float) -> None:
        """Advance the shaft by one step, given the motor current.

        Uses semi-implicit Euler: the new speed is used to move the
        angle. Static friction holds the rotor until the driving
        torque exceeds it, and friction can stop the rotor but never
        reverse it.
        """
        if self.locked:
            return
        p = self.params
        driving_nm = p.kt_nm_a * iq_a + self.cogging_nm()
        speed = self.speed_rad_s
        if speed == 0.0 and abs(driving_nm) <= p.coulomb_friction_nm:
            return
        direction = math.copysign(1.0, speed if speed != 0.0 else driving_nm)
        friction_nm = (
            direction * p.coulomb_friction_nm
            + p.viscous_friction_nm_s_rad * speed
        )
        new_speed = speed + dt_s * (driving_nm - friction_nm) / (
            p.inertia_kg_m2
        )
        if speed != 0.0 and new_speed * speed < 0.0:
            new_speed = 0.0
        self.speed_rad_s = new_speed
        self.angle_rad += dt_s * new_speed

    def heat(self, iq_a: float, dt_s: float) -> None:
        """Advance the winding and housing temperatures by one step.

        Lee et al. (2019), Sec. II-C, without their winding-to-air path,
        which is negligible (decision 006):

            C_w * dT_w/dt = P - (T_w - T_h) / R_wh
            C_h * dT_h/dt = (T_w - T_h) / R_wh - (T_h - T_a) / R_ha

        P is the copper loss. With i the peak phase current, each of the
        three phases carries i / sqrt(2) RMS, so P = 1.5 * i^2 * R(T_w).
        Forward Euler is accurate because the step is far shorter than
        the time constants (for the BotWheel, about 47 s and 32 min).
        """
        p = self.params
        winding_c, housing_c = self.winding_c, self.housing_c
        resistance_ohm = p.phase_resistance_ohm * (
            1.0 + COPPER_COEFF_PER_K * (winding_c - RESISTANCE_REF_C)
        )
        loss_w = 1.5 * iq_a**2 * resistance_ohm
        to_housing_w = (winding_c - housing_c) / p.winding_to_housing_k_w
        to_air_w = (housing_c - self.ambient_c) / p.housing_to_ambient_k_w
        net_winding_w = loss_w - to_housing_w
        net_housing_w = to_housing_w - to_air_w
        self.winding_c += dt_s * net_winding_w / p.winding_capacity_j_k
        self.housing_c += dt_s * net_housing_w / p.housing_capacity_j_k


class SimMotorDrive(MotorDrive):
    """Simulated drive with a current loop and a PI speed loop."""

    VBUS_V = 36.0
    """Bus voltage reported in every state (no bus model yet)."""

    SPEED_BANDWIDTH_HZ = 10.0
    """Target bandwidth for tuning the speed loop."""

    def __init__(
        self,
        motor: SimMotor,
        now_s: Callable[[], float],
        rng: np.random.Generator,
        measurement: MeasurementParams,
        dt_s: float,
    ) -> None:
        """Create a disabled drive.

        Args:
            motor: The motor this drive powers.
            now_s: Returns the current time, for timestamps.
            rng: Random generator for measurement noise.
            measurement: Noise settings.
            dt_s: Simulation step, used to discretize the loops.
        """
        self._motor = motor
        self._now_s = now_s
        self._rng = rng
        self._measurement = measurement
        p = motor.params
        self._limit_a = p.peak_current_a
        # Exact discretization of a first-order lag: stable for any
        # step, unlike forward Euler.
        self._alpha = 1.0 - math.exp(-p.current_bandwidth_rad_s * dt_s)
        # Speed loop gains: with J * dw/dt = Kt * i, proportional
        # control gives bandwidth Kt * kp / J. The integral corner
        # sits a factor of 5 below, so it removes steady-state error
        # (from friction) without much overshoot.
        bandwidth_rad_s = 2.0 * math.pi * self.SPEED_BANDWIDTH_HZ
        self._kp = bandwidth_rad_s * p.inertia_kg_m2 / p.kt_nm_a
        self._ki = self._kp * bandwidth_rad_s / 5.0
        self._mode: Literal["off", "current", "velocity"] = "off"
        self._iq_cmd_a = 0.0
        self._speed_cmd_rad_s = 0.0
        self._integral_rad = 0.0
        self.iq_a = 0.0
        """Actual q-axis current flowing in the motor."""

    def enable(self) -> None:
        """Energize the motor, starting from zero current."""
        self._mode = "current"
        self._iq_cmd_a = 0.0

    def disable(self) -> None:
        """De-energize the motor. Safe to call more than once.

        The phases float, so the current decays to zero. (Above about
        Kv x Vbus a real drive's diodes would brake the motor; that
        isn't modelled.)
        """
        self._mode = "off"

    def set_current(self, iq_a: float) -> None:
        """Command a current, clamped to the motor's peak current.

        Raises:
            RuntimeError: If the drive isn't enabled.
        """
        self._require_enabled()
        self._mode = "current"
        self._iq_cmd_a = max(-self._limit_a, min(self._limit_a, iq_a))

    def set_velocity(self, speed_rad_s: float) -> None:
        """Command a shaft speed, held by the PI speed loop.

        Raises:
            RuntimeError: If the drive isn't enabled.
        """
        self._require_enabled()
        if self._mode != "velocity":
            self._integral_rad = 0.0  # start the loop fresh
        self._mode = "velocity"
        self._speed_cmd_rad_s = speed_rad_s

    def read_state(self) -> DriveState:
        """Return a snapshot, with current noise and encoder counts.

        The temperature is the winding's, as read by a thermistor in
        the winding: the hottest part of the model.
        """
        count_rad = 2.0 * math.pi / self._motor.params.encoder_cpr
        counts = round(self._motor.angle_rad / count_rad)
        noise_a = self._rng.normal(0.0, self._measurement.current_noise_a)
        return DriveState(
            t_s=self._now_s(),
            iq_a=self.iq_a + noise_a,
            speed_rad_s=self._motor.speed_rad_s,
            angle_rad=counts * count_rad,
            vbus_v=self.VBUS_V,
            temp_c=self._motor.winding_c,
        )

    def update(self, dt_s: float) -> None:
        """Advance the current and speed loops by one step."""
        if self._mode == "off":
            target_a = 0.0
        elif self._mode == "current":
            target_a = self._iq_cmd_a
        else:
            target_a = self._speed_loop_a(dt_s)
        self.iq_a += self._alpha * (target_a - self.iq_a)

    def _speed_loop_a(self, dt_s: float) -> float:
        """Return the current command from the PI speed loop.

        The integral only grows while the output isn't at the current
        limit, so it can't wind up (Lecture 17's integrator windup).
        """
        error = self._speed_cmd_rad_s - self._motor.speed_rad_s
        integral = self._integral_rad + error * dt_s
        command_a = self._kp * error + self._ki * integral
        if abs(command_a) <= self._limit_a:
            self._integral_rad = integral
            return command_a
        held_a = self._kp * error + self._ki * self._integral_rad
        return max(-self._limit_a, min(self._limit_a, held_a))

    def _require_enabled(self) -> None:
        if self._mode == "off":
            raise RuntimeError("enable() the drive before commanding it")


class SimTorqueSensor(TorqueSensor):
    """Simulated torque sensor that buffers samples, like the hub."""

    def __init__(
        self,
        rng: np.random.Generator,
        measurement: MeasurementParams,
        dt_s: float,
    ) -> None:
        """Create an empty sensor.

        Args:
            rng: Random generator for measurement noise.
            measurement: Noise, offset and buffer settings.
            dt_s: Time between samples.
        """
        self._rng = rng
        self._measurement = measurement
        self._dt_s = dt_s
        size = round(measurement.buffer_s / dt_s)
        self._t_s = np.zeros(size)
        self._raw_nm = np.zeros(size)
        self._next = 0
        self._count = 0
        self._zero_nm = 0.0

    def record(self, t_s: float, torque_nm: float) -> None:
        """Take one sample of the true shaft torque.

        Adds the sensor's offset and noise, then stores the reading,
        overwriting the oldest one once the buffer is full.
        """
        m = self._measurement
        noise_nm = self._rng.normal(0.0, m.torque_noise_nm)
        self._t_s[self._next] = t_s
        self._raw_nm[self._next] = torque_nm + m.torque_offset_nm + noise_nm
        self._next = (self._next + 1) % self._t_s.size
        self._count = min(self._count + 1, self._t_s.size)

    def tare(self) -> None:
        """Zero the sensor using the last ``tare_window_s`` of samples.

        Raises:
            RuntimeError: If less than ``tare_window_s`` is buffered.
        """
        n = self._samples_in(self._measurement.tare_window_s)
        if n > self._count:
            raise RuntimeError("not enough samples to tare: wait first")
        self._zero_nm = float(np.mean(self._raw_nm[self._latest(n)]))

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Raises:
            ValueError: If the duration is under one sample, or longer
                than what has been buffered.
        """
        n = self._samples_in(duration_s)
        if n < 1:
            raise ValueError("duration_s is shorter than one sample")
        if n > self._count:
            buffered_s = self._count * self._dt_s
            raise ValueError(f"only {buffered_s:.3f} s is buffered")
        index = self._latest(n)
        return TorqueSeries(
            t_s=self._t_s[index],
            torque_nm=self._raw_nm[index] - self._zero_nm,
        )

    def _samples_in(self, duration_s: float) -> int:
        return round(duration_s / self._dt_s)

    def _latest(self, n: int) -> NDArray[np.intp]:
        """Return where the newest ``n`` samples are, oldest first."""
        return (self._next - n + np.arange(n)) % self._t_s.size


class SimBench:
    """A simulated test bench: motor, drive, torque sensor and clock.

    Built by composition (Lecture 18): the bench has a motor, a drive,
    a sensor and a clock, and each step advances them in order.
    """

    def __init__(
        self,
        params: MotorParams = BOTWHEEL,
        measurement: MeasurementParams = DEFAULT_MEASUREMENT,
        *,
        locked: bool = True,
        lock_angle_rad: float = 0.0,
        ambient_c: float = 25.0,
        start_temp_c: float | None = None,
        seed: int = 0,
        dt_s: float = 1e-3,
        speed: float | None = None,
    ) -> None:
        """Create the bench at rest, with the drive disabled.

        Args:
            params: Motor parameters.
            measurement: Sensor settings.
            locked: Whether the shaft is locked to the torque sensor.
            lock_angle_rad: Starting (or locked) shaft angle.
            ambient_c: Air temperature around the motor.
            start_temp_c: Motor temperature at the start, such as after
                an earlier run. Defaults to ambient.
            seed: Seed for all measurement noise, so a run can be
                repeated exactly.
            dt_s: Simulation step, which is also the sample period.
            speed: Simulated seconds per real second; None runs as fast
                as possible. It changes how long a run takes, not its
                data.
        """
        self.motor = SimMotor(
            params,
            locked=locked,
            lock_angle_rad=lock_angle_rad,
            ambient_c=ambient_c,
            start_temp_c=start_temp_c,
        )
        self._description: dict[str, object] = {
            "type": "simulator",
            "seed": seed,
            "dt_s": dt_s,
            "locked": locked,
            "lock_angle_rad": lock_angle_rad,
            "ambient_c": ambient_c,
            "start_temp_c": self.motor.winding_c,
            "motor": asdict(params),
            "measurement": asdict(measurement),
        }
        drive_rng, sensor_rng = np.random.default_rng(seed).spawn(2)
        self.clock = SimClock(self._step, dt_s, speed)
        self.drive = SimMotorDrive(
            self.motor, self.clock.now_s, drive_rng, measurement, dt_s
        )
        self.torque_sensor = SimTorqueSensor(sensor_rng, measurement, dt_s)

    def rig(self) -> Rig:
        """Return the bench's devices, ready to hand to a procedure."""
        return Rig(
            drive=self.drive, torque=self.torque_sensor, clock=self.clock
        )

    def describe(self) -> dict[str, object]:
        """Return every setting needed to rebuild this bench."""
        return dict(self._description)

    def _step(self, dt_s: float) -> None:
        """Advance everything by one step, then take a sample."""
        self.drive.update(dt_s)
        self.motor.update(self.drive.iq_a, dt_s)
        self.motor.heat(self.drive.iq_a, dt_s)
        self.torque_sensor.record(
            self.clock.now_s(), self.motor.shaft_torque_nm(self.drive.iq_a)
        )
