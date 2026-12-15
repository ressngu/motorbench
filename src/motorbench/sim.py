"""Simulated test bench: a BotWheel motor, its drive and its sensors.

Lets every test procedure run without hardware (software-in-the-loop,
Lecture 17). The classes implement the interfaces from decision 001,
so a procedure cannot tell the simulator from the real rig.

Model:
    - Configuration (decision 007): locked (torque-constant test),
      free, or driven, where the absorber is coupled to the motor's
      shaft and spins it with the motor's phases open. Loaded is set
      up as driven, with both drives on (decision 014).
    - Drive: a first-order current loop, with a PI speed loop on top
      for velocity commands. The absorber has the same kind of drive.
    - Shaft: one rigid body carrying every coupled rotor. Unless it is
      locked, J * dw/dt = Kt * i + cogging - friction, as in Lee et al.
      (2019), eq. (1), with Coulomb and viscous friction (Armstrong-
      Helouvry et al., 1994) and sinusoidal cogging.
    - Cradle: the torque sensor measures the motor's stator, as on the
      rig: the reaction to the motor's torque, cogging and friction.
    - Back-EMF: with the phases open, the line-to-line voltage is
      ke_ll * w, with small 5th and 7th harmonics (decision 007).
    - Heat: the two-node model of Lee et al. (2019), Sec. II-C. Copper
      loss heats the winding, the winding heats the housing, and the
      housing cools to the air (decision 006).
    - Sensors: the drives report current with noise, an encoder angle
      in whole counts and the winding temperature; the torque and
      voltage sensors and the shaft encoder sample once per step (1 kHz
      by default) into fixed-length buffers, like the hub and the AD3.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy import linalg

from motorbench.interfaces import (
    AngleSeries,
    Clock,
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
    RunStoppedError,
    ShaftEncoder,
    ShortPhases,
    TorqueSensor,
    TorqueSeries,
    VoltageSensor,
    VoltageSeries,
)
from motorbench.procedure import COUPLED, Configuration, Rig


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
    emf_5th_fraction: float = 0.0
    """Back-EMF's 5th harmonic, as a fraction of the fundamental."""

    emf_7th_fraction: float = 0.0
    """Back-EMF's 7th harmonic, as a fraction of the fundamental."""

    @property
    def ke_ll_v_s_rad(self) -> float:
        """Line-to-line back-EMF peak per mechanical rad/s.

        Kt = (sqrt(3) / 2) * ke_ll in ODrive's current convention
        (decision 007), so ke_ll follows from Kt.
        """
        return 2.0 * self.kt_nm_a / math.sqrt(3.0)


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
    # Thermal, assumed (decision 006) until the thermal test measures
    # them on the rig (decision 011). With these, 4.5 A settles at
    # 100 °C.
    winding_capacity_j_k=120.0,
    housing_capacity_j_k=900.0,
    winding_to_housing_k_w=0.45,
    housing_to_ambient_k_w=1.9,
    # Assumed until the back-EMF test measures them. Line-to-line, so
    # no triplen harmonics; concentrated windings leave a noticeable
    # 5th and 7th (Chen & Nilssen).
    emf_5th_fraction=0.04,
    emf_7th_fraction=0.02,
)
"""ODrive BotWheel: published values, plus labelled assumptions."""

ABSORBER = MotorParams(
    # The rig plan's absorber module A, a 48 V, 750 W servo, modelled
    # on StepperOnline's DSY80-750L2B2M17S datasheet: 2.39 N*m rated
    # and 7.17 N*m peak at 0.129 N*m/A rms, 18.5 A rms rated. Converted
    # to peak phase current, ODrive's convention: Kt / sqrt(2) and
    # currents * sqrt(2).
    kt_nm_a=0.0912,
    # Listed as 0.11 ohm, taken as line-to-line: half per phase (wye).
    phase_resistance_ohm=0.055,
    phase_inductance_h=0.215e-3,  # half the 0.43 mH line to line
    pole_pairs=5,
    continuous_current_a=26.2,
    peak_current_a=78.6,
    encoder_cpr=2**17,
    inertia_kg_m2=1.62e-4,
    # Assumed: a sealed shaft, no cogging worth modelling, a faster
    # current loop than the S1's, and heat for a 2.95 kg servo whose
    # winding settles at 120 °C at its rated current, inside class F
    # insulation's 155 °C (resistance rising with temperature).
    coulomb_friction_nm=0.03,
    viscous_friction_nm_s_rad=0.0002,
    cogging_amplitude_nm=0.0,
    cogging_order=1,
    current_bandwidth_rad_s=3000.0,
    winding_capacity_j_k=150.0,
    housing_capacity_j_k=1300.0,
    winding_to_housing_k_w=0.35,
    housing_to_ambient_k_w=0.87,
)
"""The absorber: a datasheet servo, plus labelled assumptions."""

COPPER_COEFF_PER_K = 0.0039
"""Rise in copper's resistance per kelvin.

0.00393 /K at 20 °C (NBS Handbook 100); 0.0039 /K is used because the
published resistance is taken at 25 °C.
"""

RESISTANCE_REF_C = 25.0
"""Temperature at which a published phase resistance applies."""


@dataclass(frozen=True)
class MeasurementParams:
    """Noise, offset and buffer settings of the simulated sensors.

    Each noise is the standard deviation of a sample's Gaussian noise.
    The noises and the cradle's offset are assumed, not taken from the
    planned parts' data sheets (audit SIM-3): they give the intervals
    scatter to cover. The voltage's 0.05 V, for one, is about 15 of the
    AD3's 3.36 mV steps on its ±25 V range. On the rig, each sensor's
    noise is whatever it reads.
    """

    current_noise_a: float = 0.02
    torque_noise_nm: float = 0.005
    torque_offset_nm: float = 0.05
    voltage_noise_v: float = 0.05
    # Assumed for the drive's thermistor reading; decision 011.
    temp_noise_c: float = 0.1
    # 14 bits: two counts in each of the cogging test's angle bins
    # (decision 008).
    shaft_encoder_cpr: int = 2**14
    buffer_s: float = 60.0
    tare_window_s: float = 0.5
    # The cradle's calibration errors (decision 018): none by default,
    # so the other tests' results do not change.
    torque_gain: float = 1.0
    cradle_hysteresis_nm: float = 0.0
    # The cradle's own mode (decision 022): a second-order low-pass at
    # this natural frequency and damping ratio. 0 Hz leaves the cradle
    # rigid, so the other tests' results do not change.
    cradle_natural_hz: float = 0.0
    cradle_damping_ratio: float = 0.05
    # The fast probe on phase A (decision 023): the ACS724 read by the
    # AD3 on the rig, which samples far faster than this.
    current_probe_rate_hz: float = 20_000.0
    current_probe_noise_a: float = 0.02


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
            ValueError: If ``dt_s`` or ``speed`` is not positive.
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

    @property
    def real_time(self) -> bool:
        """Whether the clock keeps pace with real time: with a speed."""
        return self._speed is not None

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
            raise ValueError("duration_s cannot be negative")
        if self.stop_requested:
            raise RunStoppedError
        for _ in range(round(duration_s / self._dt_s)):
            self._steps += 1
            self._step(self._dt_s)
            if self.monitor is not None:
                self.monitor(self.now_s())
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


class SimShaft:
    """The motor's shaft: one rigid body carrying every coupled rotor.

    The motor's rotor, plus the absorber's when it is coupled. The
    coupling is assumed stiff. On the rig it must be: the BotWheel has
    about 25 times the servo's inertia, which a servo controls well
    only through a stiff coupling (Kollmorgen, inertia mismatch). Each
    motor on the shaft adds its inertia and friction.
    """

    def __init__(self, *, held: bool, angle_rad: float) -> None:
        """Create the shaft at rest, with no motors yet.

        Args:
            held: Whether a lock holds the shaft still.
            angle_rad: Starting angle, where it stays if held.
        """
        self.held = held
        self.angle_rad = angle_rad
        self.speed_rad_s = 0.0
        self.inertia_kg_m2 = 0.0
        self._coulomb_nm = 0.0
        self._viscous_nm_s_rad = 0.0

    def attach(self, params: MotorParams) -> None:
        """Add a motor's rotor: its inertia and its friction."""
        self.inertia_kg_m2 += params.inertia_kg_m2
        self._coulomb_nm += params.coulomb_friction_nm
        self._viscous_nm_s_rad += params.viscous_friction_nm_s_rad

    def update(self, driving_nm: float, dt_s: float) -> None:
        """Advance the shaft by one step, given the motors' torque.

        Uses semi-implicit Euler: the new speed is used to move the
        angle. Static friction holds the shaft until the driving
        torque exceeds it, and friction can stop the shaft but never
        reverse it: a step that would reverse the shaft stops it only
        if the driving torque cannot overcome static friction.

        Args:
            driving_nm: Every motor's electromagnetic plus cogging
                torque.
            dt_s: Length of the step.
        """
        if self.held:
            return
        speed = self.speed_rad_s
        if speed == 0.0 and abs(driving_nm) <= self._coulomb_nm:
            return
        direction = math.copysign(1.0, speed if speed != 0.0 else driving_nm)
        friction_nm = (
            direction * self._coulomb_nm + self._viscous_nm_s_rad * speed
        )
        new_speed = speed + dt_s * (driving_nm - friction_nm) / (
            self.inertia_kg_m2
        )
        if (
            speed != 0.0
            and new_speed * speed < 0.0
            and abs(driving_nm) <= self._coulomb_nm
        ):
            new_speed = 0.0
        self.speed_rad_s = new_speed
        self.angle_rad += dt_s * new_speed


class SimMotor:
    """A motor on the shaft: its torques, back-EMF and temperatures."""

    def __init__(
        self,
        params: MotorParams,
        shaft: SimShaft,
        *,
        ambient_c: float = 25.0,
        start_temp_c: float | None = None,
    ) -> None:
        """Mount the motor on the shaft.

        Args:
            params: Motor parameters.
            shaft: The shaft its rotor is on.
            ambient_c: Air temperature around the motor.
            start_temp_c: Winding and housing temperature at the start,
                such as after an earlier run. Defaults to ambient.
        """
        self.params = params
        self.shaft = shaft
        shaft.attach(params)
        self.ambient_c = ambient_c
        start_c = ambient_c if start_temp_c is None else start_temp_c
        self.winding_c = start_c
        self.housing_c = start_c
        self.phases_shorted = False
        self.short_id_a = 0.0
        self.short_iq_a = 0.0

    @property
    def angle_rad(self) -> float:
        """The shaft's angle."""
        return self.shaft.angle_rad

    @property
    def speed_rad_s(self) -> float:
        """The shaft's speed."""
        return self.shaft.speed_rad_s

    def cogging_nm(self) -> float:
        """Return the cogging torque at the current angle."""
        p = self.params
        return -p.cogging_amplitude_nm * math.sin(
            p.cogging_order * self.angle_rad
        )

    def ripple(self) -> float:
        """Return the torque per amp's share of Kt at this angle.

        Sinusoidal currents against a back-EMF with 5th and 7th
        harmonics make torque ripple at six times the electrical angle
        e. Summing e * i over the phases, with this module's
        line-to-line shape sin e + h5 sin 5e + h7 sin 7e, gives
        1 + (h7 - h5) cos 6e (decision 027).
        """
        p = self.params
        harmonics = p.emf_7th_fraction - p.emf_5th_fraction
        return 1.0 + harmonics * math.cos(6.0 * p.pole_pairs * self.angle_rad)

    def driving_nm(self, iq_a: float) -> float:
        """Return the torque this motor puts on the shaft.

        The drive's current, and any current in shorted phases, with
        the ripple at this angle.
        """
        p = self.params
        torque_nm = p.kt_nm_a * (iq_a + self.short_iq_a) * self.ripple()
        return torque_nm + self.cogging_nm()

    @property
    def short_current_a(self) -> float:
        """The amplitude of the current in shorted phases."""
        return math.hypot(self.short_id_a, self.short_iq_a)

    def update_short(self, dt_s: float) -> None:
        """Advance the current in shorted phases by one step.

        With the phases shorted, no voltage is applied, so in the
        rotor's frame, with the flux linkage psi = Kt / (1.5 p):

            L di_d/dt = -R i_d + w_e L i_q
            L di_q/dt = -R i_q - w_e L i_d - w_e psi

        At a steady speed this settles to i_q = -w_e psi R / (R^2 +
        (w_e L)^2), whose torque is the drag of decision 016. Over one
        step the speed is constant, so the solution is exact: the
        currents spiral into that point, decaying at R / L and turning
        at w_e.
        """
        if not self.phases_shorted:
            self.short_id_a = self.short_iq_a = 0.0
            return
        p = self.params
        r = self.resistance_ohm()
        x = p.pole_pairs * self.speed_rad_s * p.phase_inductance_h
        psi = p.kt_nm_a / (1.5 * p.pole_pairs)
        e = p.pole_pairs * self.speed_rad_s * psi
        z2 = r * r + x * x
        id_ss, iq_ss = -e * x / z2, -e * r / z2
        w_dt = p.pole_pairs * self.speed_rad_s * dt_s
        decay = math.exp(-r / p.phase_inductance_h * dt_s)
        c, s = decay * math.cos(w_dt), decay * math.sin(w_dt)
        d0, q0 = self.short_id_a - id_ss, self.short_iq_a - iq_ss
        self.short_id_a = id_ss + c * d0 + s * q0
        self.short_iq_a = iq_ss - s * d0 + c * q0

    def cradle_torque_nm(self, iq_a: float) -> float:
        """Return the torque on the stator, which the cradle measures.

        The stator takes the reaction to all it does to the rotor: the
        motor's torque, cogging, and bearing friction while turning.
        Locked, that is Kt * i + cogging (the torque-constant test);
        driven with the phases open, cogging and friction (the cogging
        test). At standstill, static friction is not split between the
        motor's bearings and the absorber's, so it is left out.
        """
        p = self.params
        speed = self.speed_rad_s
        friction_nm = 0.0
        if speed != 0.0:
            friction_nm = (
                math.copysign(p.coulomb_friction_nm, speed)
                + p.viscous_friction_nm_s_rad * speed
            )
        return self.driving_nm(iq_a) - friction_nm

    def resistance_ohm(self) -> float:
        """Return the phase resistance at the winding's temperature."""
        return self.params.phase_resistance_ohm * (
            1.0 + COPPER_COEFF_PER_K * (self.winding_c - RESISTANCE_REF_C)
        )

    def phase_voltage_v(self, iq_a: float) -> float:
        """Return the amplitude of the phase voltage a current needs.

        With i_d held at zero (decision 016), v_q = R i + e, where
        e = Kt w / 1.5 is the phase back-EMF's amplitude, and
        v_d = -w_e L i, with w_e the electrical speed. The voltage the
        inductance takes while the current changes, L di/dt, is left
        out: the steady-state need.
        """
        p = self.params
        speed = self.speed_rad_s
        v_q = self.resistance_ohm() * iq_a + p.kt_nm_a * speed / 1.5
        v_d = -p.pole_pairs * speed * p.phase_inductance_h * iq_a
        return math.hypot(v_q, v_d)

    def current_range_a(self, max_phase_v: float) -> tuple[float, float]:
        """Return the lowest and highest current a voltage can hold.

        The roots of (R i + e)^2 + (w_e L i)^2 = V^2 (phase_voltage_v).
        At standstill they are -V/Z and V/Z, with Z the phase impedance.
        Turning, the back-EMF leaves less voltage for a current that
        drives the shaft than for one that brakes it. Above the speed
        where no current fits, the current that needs least voltage is
        given for both: the drive can no longer choose.
        """
        p = self.params
        speed = self.speed_rad_s
        r = p.phase_resistance_ohm * (
            1.0 + COPPER_COEFF_PER_K * (self.winding_c - RESISTANCE_REF_C)
        )
        if speed == 0.0:  # locked or at rest: no back-EMF, no w*L
            return -max_phase_v / r, max_phase_v / r
        e = p.kt_nm_a * speed / 1.5
        x = p.pole_pairs * speed * p.phase_inductance_h
        a = r * r + x * x
        b = 2.0 * r * e
        c = e * e - max_phase_v * max_phase_v
        disc = b * b - 4.0 * a * c
        if disc < 0.0:
            least = -b / (2.0 * a)
            return least, least
        root = math.sqrt(disc)
        return (-b - root) / (2.0 * a), (-b + root) / (2.0 * a)

    def line_voltage_v(self) -> float:
        """Return the line-to-line voltage V_AB with the phases open.

        The back-EMF, ke_ll * w * (sin e + h5 sin 5e + h7 sin 7e), where
        e is the electrical angle: pole pairs times the shaft angle.
        Only valid while the drive is off. Shorted, it is zero.
        """
        if self.phases_shorted:
            return 0.0
        p = self.params
        e = p.pole_pairs * self.angle_rad
        shape = (
            math.sin(e)
            + p.emf_5th_fraction * math.sin(5.0 * e)
            + p.emf_7th_fraction * math.sin(7.0 * e)
        )
        return p.ke_ll_v_s_rad * self.speed_rad_s * shape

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
        loss_w = 1.5 * iq_a**2 * self.resistance_ohm()
        to_housing_w = (winding_c - housing_c) / p.winding_to_housing_k_w
        to_air_w = (housing_c - self.ambient_c) / p.housing_to_ambient_k_w
        net_winding_w = loss_w - to_housing_w
        net_housing_w = to_housing_w - to_air_w
        self.winding_c += dt_s * net_winding_w / p.winding_capacity_j_k
        self.housing_c += dt_s * net_housing_w / p.housing_capacity_j_k


class SimMotorDrive(MotorDrive):
    """Simulated drive with a current loop and a PI speed loop.

    The current loop is ODrive's with its back-EMF and R-wL
    feedforwards on, which makes it a first-order lag at its bandwidth
    (decision 016). The current is also held within what the bus
    voltage can drive at the shaft's speed, and the drive reports the
    bus current that power takes.
    """

    VBUS_V = 36.0
    """Bus voltage reported in every state (no bus model yet)."""

    MODULATION_DEPTH = 0.78
    """Share of the bus voltage the S1 can apply (ODrive Robotics).

    ODrive's staff give the S1 a 78% modulation depth limit; decision
    006 used it for the S1's no-load speed, 244 rpm at 36 V.
    """

    MAX_PHASE_V = MODULATION_DEPTH * VBUS_V / math.sqrt(3.0)
    """Largest phase voltage amplitude the drive can apply.

    Space-vector modulation reaches V_bus / sqrt(3) (Microchip AN2590,
    Sec. 1.7), ODrive's mod_magn_max of sqrt(3)/2 for an ideal
    inverter; the S1 reaches MODULATION_DEPTH of that.
    """

    SPEED_BANDWIDTH_HZ = 10.0
    """Target bandwidth for tuning the speed loop."""

    POSITION_GAIN_1_S = 2.0 * math.pi * 3.0
    """Position loop's proportional gain, (rad/s) per rad.

    Assumed (decision 012): about three times slower than the speed
    loop, so the inner loop settles first, as in a cascade.
    """

    POSITION_SPEED_LIMIT_RAD_S = 20.0
    """Fastest speed the position loop asks for (ODrive's vel_limit)."""

    MEASURE_S = 3.0
    """How long the simulated motor calibration takes (assumed)."""

    RESISTANCE_SCATTER = 0.005
    """Relative scatter of each resistance measurement (assumed).

    ODrive publishes no repeatability for its motor calibration.
    """

    INDUCTANCE_SCATTER = 0.01
    """Relative scatter of each inductance measurement (assumed)."""

    def __init__(
        self,
        motor: SimMotor,
        now_s: Callable[[], float],
        rng: np.random.Generator,
        measurement: MeasurementParams,
        dt_s: float,
        temp_rng: np.random.Generator | None = None,
        wait: Callable[[float], None] | None = None,
    ) -> None:
        """Create a disabled drive.

        Args:
            motor: The motor this drive powers.
            now_s: Returns the current time, for timestamps.
            rng: Random generator for measurement noise.
            measurement: Noise settings.
            dt_s: Simulation step, used to discretize the loops.
            temp_rng: Random generator for the thermistor's noise; None
                reads the winding exactly.
            wait: Lets simulated time pass, for the motor calibration;
                None leaves the drive unable to measure its phases.
        """
        self._motor = motor
        self._now_s = now_s
        self._wait = wait
        self._rng = rng
        self._temp_rng = temp_rng
        self._measurement = measurement
        p = motor.params
        self._limit_a = p.peak_current_a
        # Exact discretization of a first-order lag: stable for any
        # step, unlike forward Euler.
        self._alpha = 1.0 - math.exp(-p.current_bandwidth_rad_s * dt_s)
        # Speed loop gains: with J * dw/dt = Kt * i, proportional
        # control gives bandwidth Kt * kp / J. The integral corner
        # sits a factor of 5 below, so it removes steady-state error
        # (from friction) without much overshoot. J is the whole
        # shaft's, as a servo drive is tuned for its load's inertia.
        bandwidth_rad_s = 2.0 * math.pi * self.SPEED_BANDWIDTH_HZ
        inertia_kg_m2 = motor.shaft.inertia_kg_m2
        self._kp = bandwidth_rad_s * inertia_kg_m2 / p.kt_nm_a
        self._ki = self._kp * bandwidth_rad_s / 5.0
        self._mode: Literal[
            "off", "current", "velocity", "position", "measuring"
        ] = "off"
        self._iq_cmd_a = 0.0
        self._id_cmd_a = 0.0
        self._speed_cmd_rad_s = 0.0
        self._angle_cmd_rad = 0.0
        self._integral_rad = 0.0
        self.iq_a = 0.0
        """Actual q-axis current flowing in the motor."""
        self.iq_target_a = 0.0
        """What the current loop drove the current toward last step."""
        self.id_a = 0.0
        """Actual d-axis current: only while measuring the phases."""

    @property
    def heating_current_a(self) -> float:
        """The current's whole amplitude, which heats the winding."""
        return math.hypot(self.iq_a, self.id_a)

    @property
    def enabled(self) -> bool:
        """Whether the drive is energizing the motor."""
        return self._mode != "off"

    def enable(self) -> None:
        """Energize the motor, starting from zero current.

        Raises:
            RuntimeError: If the motor's phases are shorted: its leads
                are off the drive (decision 021).
        """
        if self._motor.phases_shorted:
            raise RuntimeError("the motor's phases are shorted")
        self._mode = "current"
        self._iq_cmd_a = 0.0

    def disable(self) -> None:
        """De-energize the motor. Safe to call more than once.

        The phases float, so the current decays to zero. (Above about
        Kv x Vbus a real drive's diodes would brake the motor; that
        is not modelled.)
        """
        self._mode = "off"

    def set_current(self, iq_a: float) -> None:
        """Command a current, clamped to the motor's peak current.

        Raises:
            RuntimeError: If the drive is not enabled.
        """
        self._require_enabled()
        self._mode = "current"
        self._iq_cmd_a = max(-self._limit_a, min(self._limit_a, iq_a))

    def set_velocity(self, speed_rad_s: float) -> None:
        """Command a shaft speed, held by the PI speed loop.

        Raises:
            RuntimeError: If the drive is not enabled.
        """
        self._require_enabled()
        if self._mode != "velocity":
            self._integral_rad = 0.0  # start the loop fresh
        self._mode = "velocity"
        self._speed_cmd_rad_s = speed_rad_s

    def set_position(self, angle_rad: float) -> None:
        """Command a shaft angle, held by a P loop on the speed loop.

        The cascade is ODrive's: the position error times a gain gives
        the speed command, limited to POSITION_SPEED_LIMIT_RAD_S.

        Raises:
            RuntimeError: If the drive is not enabled.
        """
        self._require_enabled()
        if self._mode != "position":
            self._integral_rad = 0.0
        self._mode = "position"
        self._angle_cmd_rad = angle_rad

    def read_state(self) -> DriveState:
        """Return a snapshot, with current noise and encoder counts.

        The temperature is the winding's, as read by a thermistor in
        the winding: the hottest part of the model.
        """
        count_rad = 2.0 * math.pi / self._motor.params.encoder_cpr
        counts = round(self._motor.angle_rad / count_rad)
        noise_a = self._rng.normal(0.0, self._measurement.current_noise_a)
        noise_c = (
            0.0
            if self._temp_rng is None
            else self._temp_rng.normal(0.0, self._measurement.temp_noise_c)
        )
        return DriveState(
            t_s=self._now_s(),
            iq_a=self.iq_a + noise_a,
            speed_rad_s=self._motor.speed_rad_s,
            angle_rad=counts * count_rad,
            vbus_v=self.VBUS_V,
            temp_c=self._motor.winding_c + noise_c,
            ibus_a=self.bus_current_a(),
        )

    def bus_current_a(self) -> float:
        """Return the current the drive draws from the bus.

        The power into the motor, over the bus voltage: the shaft's
        electromagnetic power, Kt * i_q * w, plus the copper loss,
        1.5 * i^2 * R, with i the whole current (decision 006). The
        simulated drive itself loses nothing. Negative while the motor
        brakes and returns power; zero with the drive off and the
        phases open.
        """
        if self._mode == "off":
            return 0.0
        motor = self._motor
        power_w = (
            motor.params.kt_nm_a * self.iq_a * motor.speed_rad_s
            + 1.5 * self.heating_current_a**2 * motor.resistance_ohm()
        )
        return power_w / self.VBUS_V

    def update(self, dt_s: float) -> None:
        """Advance the current and speed loops by one step."""
        d_target_a = 0.0
        if self._mode == "off":
            target_a = 0.0
        elif self._mode == "measuring":
            target_a = 0.0
            d_target_a = self._id_cmd_a
        else:
            low_a, high_a = self.current_range_a()
            if self._mode == "current":
                target_a = max(low_a, min(high_a, self._iq_cmd_a))
            else:
                if self._mode == "position":
                    error_rad = self._angle_cmd_rad - self._motor.angle_rad
                    limit = self.POSITION_SPEED_LIMIT_RAD_S
                    self._speed_cmd_rad_s = max(
                        -limit, min(limit, self.POSITION_GAIN_1_S * error_rad)
                    )
                target_a = self._speed_loop_a(dt_s, low_a, high_a)
        self.iq_target_a = target_a
        self.iq_a += self._alpha * (target_a - self.iq_a)
        self.id_a += self._alpha * (d_target_a - self.id_a)

    def measure_phase(
        self,
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        """Measure the phases, as ODrive's motor calibration does.

        For MEASURE_S the drive holds the current on the d axis, which
        heats the winding but makes no torque, and the bus supplies the
        loss. The resistance found is the winding's at the end; both
        values carry their random scatter (decision 017).

        Raises:
            RuntimeError: If the drive is enabled, or has no clock.
        """
        if self._mode != "off":
            raise RuntimeError("disable the drive before measuring")
        if self._wait is None:
            raise RuntimeError("the drive has no clock to measure with")
        with start_guard if start_guard is not None else nullcontext():
            self._mode = "measuring"
            self._id_cmd_a = current_a
        try:
            self._wait(self.MEASURE_S)
        finally:
            self._mode = "off"
            self._id_cmd_a = 0.0
        r_error, l_error = self._rng.normal(
            0.0, (self.RESISTANCE_SCATTER, self.INDUCTANCE_SCATTER)
        )
        inductance_h = self._motor.params.phase_inductance_h
        return PhaseMeasurement(
            resistance_ohm=float(
                self._motor.resistance_ohm() * (1.0 + r_error)
            ),
            inductance_h=float(inductance_h * (1.0 + l_error)),
        )

    def current_range_a(self) -> tuple[float, float]:
        """Return the current the drive can hold now.

        Within the motor's peak current and within what MAX_PHASE_V can
        drive at the shaft's speed (decision 016).
        """
        low_a, high_a = self._motor.current_range_a(self.MAX_PHASE_V)
        limit = self._limit_a
        return max(-limit, min(limit, low_a)), max(-limit, min(limit, high_a))

    def _speed_loop_a(self, dt_s: float, low_a: float, high_a: float) -> float:
        """Return the current command from the PI speed loop.

        The integral is backward Euler, and only grows while the output
        is within the current the drive can hold, so it cannot wind up.
        Lecture 20 (slide 28) stops windup in a PI written as increments
        by storing the saturated output; holding the integral is the
        same idea for a PI written with its integral. While the output
        is held at a limit, an error that pulls it back inside still
        integrates (conditional integration), so the loop leaves the
        limit when the command comes back within reach instead of
        staying latched there (audit F72).
        """
        error = self._speed_cmd_rad_s - self._motor.speed_rad_s
        integral = self._integral_rad + error * dt_s
        command_a = self._kp * error + self._ki * integral
        if low_a <= command_a <= high_a:
            self._integral_rad = integral
            return command_a
        if (command_a > high_a and error < 0.0) or (
            command_a < low_a and error > 0.0
        ):
            self._integral_rad = integral
        held_a = self._kp * error + self._ki * self._integral_rad
        return max(low_a, min(high_a, held_a))

    def _require_enabled(self) -> None:
        if self._mode == "off":
            raise RuntimeError("enable() the drive before commanding it")


class SampleBuffer:
    """Timestamped samples in a fixed-length ring buffer.

    Like the hub's and the AD3's buffers: once full, each new sample
    overwrites the oldest.
    """

    def __init__(self, buffer_s: float, dt_s: float) -> None:
        """Create an empty buffer.

        Args:
            buffer_s: How much time the buffer holds.
            dt_s: Time between samples.
        """
        self._dt_s = dt_s
        size = round(buffer_s / dt_s)
        self._t_s = np.zeros(size)
        self._values = np.zeros(size)
        self._next = 0
        self.count = 0
        """How many samples are buffered."""

    def add(self, t_s: float, value: float) -> None:
        """Store one sample, overwriting the oldest once full."""
        self._t_s[self._next] = t_s
        self._values[self._next] = value
        self._next = (self._next + 1) % self._t_s.size
        self.count = min(self.count + 1, self._t_s.size)

    def samples_in(self, duration_s: float) -> int:
        """Return how many samples ``duration_s`` holds."""
        return round(duration_s / self._dt_s)

    def latest(
        self, duration_s: float
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return the times and values of the last ``duration_s``.

        Raises:
            ValueError: If the duration is under one sample, or longer
                than what has been buffered.
        """
        n = self.samples_in(duration_s)
        if n < 1:
            raise ValueError("duration_s is shorter than one sample")
        if n > self.count:
            buffered_s = self.count * self._dt_s
            raise ValueError(f"only {buffered_s:.3f} s is buffered")
        index = (self._next - n + np.arange(n)) % self._t_s.size
        return self._t_s[index], self._values[index]


def cradle_mode(
    natural_hz: float, damping_ratio: float, dt_s: float
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Return the cradle mode's exact step, for a torque held over it.

    The reading y follows the torque u as y'' + 2 zeta w_n y' + w_n^2 y
    = w_n^2 u: a mass on a spring. With the state (y, y'), one step of
    dt_s with u held is x <- A x + B u, the zero-order hold's exact
    solution, taken from the exponential of the augmented matrix.

    Returns:
        A and B.
    """
    w_n = 2.0 * math.pi * natural_hz
    augmented = np.zeros((3, 3))
    augmented[0, 1] = 1.0
    augmented[1, 0] = -(w_n**2)
    augmented[1, 1] = -2.0 * damping_ratio * w_n
    augmented[1, 2] = w_n**2
    exact = linalg.expm(augmented * dt_s)
    return exact[:2, :2], exact[:2, 2]


class SimCurrentProbe(CurrentProbe):
    """Simulated probe on phase A, sampling faster than the steps.

    The simulated drive's current loop is a first-order lag (decision
    016), so within each step the current follows an exponential
    toward the step's target, which the drive's 1 ms update lands on
    exactly. The probe keeps only where that path changes, as segments
    of start time, start current, target and projection, and samples
    the path at its own rate when read. Phase A carries the q-axis
    current times cos(theta_e), with the electrical angle theta_e
    counted from where the q axis lines up with phase A (decision 023).
    """

    def __init__(
        self,
        rng: np.random.Generator,
        measurement: MeasurementParams,
        bandwidth_rad_s: float,
    ) -> None:
        """Create a probe with the drive off.

        Args:
            rng: Random generator for the probe's noise.
            measurement: Its rate, noise and buffer settings.
            bandwidth_rad_s: The drive's current-loop bandwidth.
        """
        self._rng = rng
        self._measurement = measurement
        self._bandwidth_rad_s = bandwidth_rad_s
        self._segments: list[tuple[float, float, float, float]] = [
            (0.0, 0.0, 0.0, 1.0)
        ]
        self._now_s = 0.0

    def track(
        self,
        now_s: float,
        dt_s: float,
        start_a: float,
        target_a: float,
        projection: float,
    ) -> None:
        """Note one step of the drive's current.

        Args:
            now_s: The step's end.
            dt_s: Its length.
            start_a: The q-axis current at its start.
            target_a: What the current loop drove it toward.
            projection: The share of it phase A carries.
        """
        self._now_s = now_s
        _, _, last_target_a, last_projection = self._segments[-1]
        if target_a != last_target_a or projection != last_projection:
            self._segments.append(
                (now_s - dt_s, start_a, target_a, projection)
            )
            oldest_s = now_s - self._measurement.buffer_s
            if len(self._segments) > 2 and self._segments[1][0] < oldest_s:
                self._segments.pop(0)

    def read_block(self, duration_s: float) -> CurrentSeries:
        """Return phase A's current over the last ``duration_s``.

        Raises:
            ValueError: If the duration is under one sample, or reaches
                back past what is kept.
        """
        m = self._measurement
        count = round(duration_s * m.current_probe_rate_hz)
        if count < 1:
            raise ValueError("duration_s is under one sample")
        t_s = self._now_s - (count - 1 - np.arange(count)) / (
            m.current_probe_rate_hz
        )
        starts = np.array([s[0] for s in self._segments])
        if t_s[0] < starts[0] or duration_s > m.buffer_s:
            raise ValueError("duration_s reaches back past the buffer")
        index = np.searchsorted(starts, t_s, side="right") - 1
        segments = np.array(self._segments)[index]
        start_s, start_a, target_a, projection = segments.T
        decay = np.exp(-self._bandwidth_rad_s * (t_s - start_s))
        iq_a = target_a + (start_a - target_a) * decay
        noise_a = self._rng.normal(0.0, m.current_probe_noise_a, count)
        return CurrentSeries(t_s=t_s, current_a=iq_a * projection + noise_a)


class SimTorqueSensor(TorqueSensor):
    """Simulated cradle: buffers torque samples, like the hub."""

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
        self._history_s = measurement.buffer_s
        self._buffer = SampleBuffer(measurement.buffer_s, dt_s)
        self._zero_nm = 0.0
        self._held_nm = 0.0
        self._mode: tuple[NDArray[np.float64], NDArray[np.float64]] | None
        self._mode = None
        if measurement.cradle_natural_hz > 0.0:
            self._mode = cradle_mode(
                measurement.cradle_natural_hz,
                measurement.cradle_damping_ratio,
                dt_s,
            )
        self._mode_state = np.zeros(2)

    def record(self, t_s: float, torque_nm: float) -> None:
        """Take one sample of the true torque, as the cradle reads it.

        A cradle with a mode first rings: its reading follows the
        torque through the mode's second-order low-pass. The cradle's
        friction then holds its reading within the hysteresis of the
        torque, as backlash does, so a rising torque reads low and a
        falling one high. Then the gain, the offset and the noise.
        """
        m = self._measurement
        if self._mode is not None:
            step, gain = self._mode
            self._mode_state = step @ self._mode_state + gain * torque_nm
            torque_nm = float(self._mode_state[0])
        band_nm = m.cradle_hysteresis_nm
        self._held_nm = min(
            max(self._held_nm, torque_nm - band_nm), torque_nm + band_nm
        )
        noise_nm = self._rng.normal(0.0, m.torque_noise_nm)
        self._buffer.add(
            t_s,
            m.torque_gain * self._held_nm + m.torque_offset_nm + noise_nm,
        )

    @property
    def history_s(self) -> float:
        """Length of the simulated cradle buffer."""
        return self._history_s

    def tare(self) -> None:
        """Zero the sensor using the last ``tare_window_s`` of samples.

        Raises:
            RuntimeError: If less than ``tare_window_s`` is buffered.
        """
        window_s = self._measurement.tare_window_s
        if self._buffer.samples_in(window_s) > self._buffer.count:
            raise RuntimeError("not enough samples to tare: wait first")
        _, raw_nm = self._buffer.latest(window_s)
        self._zero_nm = float(np.mean(raw_nm))

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Raises:
            ValueError: If the duration is under one sample, or longer
                than what has been buffered.
        """
        t_s, raw_nm = self._buffer.latest(duration_s)
        return TorqueSeries(t_s=t_s, torque_nm=raw_nm - self._zero_nm)


class SimVoltageSensor(VoltageSensor):
    """Simulated AD3 on the line-to-line voltage, in record mode.

    The noise is about two counts: 14 bits over the AD3's 50 V range,
    through a 10:1 probe, is 0.03 V per count at the motor.
    """

    def __init__(
        self,
        rng: np.random.Generator,
        measurement: MeasurementParams,
        dt_s: float,
    ) -> None:
        """Create an empty sensor.

        Args:
            rng: Random generator for measurement noise.
            measurement: Noise and buffer settings.
            dt_s: Time between samples.
        """
        self._rng = rng
        self._noise_v = measurement.voltage_noise_v
        self._buffer = SampleBuffer(measurement.buffer_s, dt_s)

    def record(self, t_s: float, voltage_v: float) -> None:
        """Take one sample. NaN (not modelled) stays NaN."""
        noise_v = self._rng.normal(0.0, self._noise_v)
        self._buffer.add(t_s, voltage_v + noise_v)

    def read_block(self, duration_s: float) -> VoltageSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Raises:
            ValueError: If the duration is under one sample, or longer
                than what has been buffered.
        """
        t_s, voltage_v = self._buffer.latest(duration_s)
        return VoltageSeries(t_s=t_s, voltage_v=voltage_v)


class SimShaftEncoder(ShaftEncoder):
    """Simulated shaft encoder: buffers angles in whole counts.

    Read by the hub at the same instants as the cradle, like the rig's
    (decision 008). An encoder's error is its resolution, so there is
    no noise.
    """

    def __init__(self, measurement: MeasurementParams, dt_s: float) -> None:
        """Create an empty encoder.

        Args:
            measurement: Resolution and buffer settings.
            dt_s: Time between samples.
        """
        self._count_rad = 2.0 * math.pi / measurement.shaft_encoder_cpr
        self._buffer = SampleBuffer(measurement.buffer_s, dt_s)

    def record(self, t_s: float, angle_rad: float) -> None:
        """Take one sample of the shaft angle, in whole counts."""
        counts = round(angle_rad / self._count_rad)
        self._buffer.add(t_s, counts * self._count_rad)

    def read_block(self, duration_s: float) -> AngleSeries:
        """Return the samples from the last ``duration_s`` seconds.

        Raises:
            ValueError: If the duration is under one sample, or longer
                than what has been buffered.
        """
        t_s, angle_rad = self._buffer.latest(duration_s)
        return AngleSeries(t_s=t_s, angle_rad=angle_rad)


class SimBench:
    """A simulated test bench in one of the rig's configurations.

    Built by composition (Lecture 18): the bench has a shaft, a motor,
    a drive, a cradle and a clock, plus, when driven, the absorber, the
    voltage measurement and the shaft encoder. Each step advances them
    in order.
    """

    def __init__(
        self,
        params: MotorParams = BOTWHEEL,
        measurement: MeasurementParams = DEFAULT_MEASUREMENT,
        *,
        configuration: Configuration = Configuration.LOCKED,
        lock_holds: bool = True,
        lock_angle_rad: float = 0.0,
        absorber: MotorParams = ABSORBER,
        ambient_c: float = 25.0,
        start_temp_c: float | None = None,
        seed: int = 0,
        dt_s: float = 1e-3,
        speed: float | None = None,
    ) -> None:
        """Create the bench at rest, with the drives disabled.

        Args:
            params: The motor under test.
            measurement: Sensor settings.
            configuration: How the rig is set up (decision 007).
            lock_holds: False to inject a fault: the rig is set up
                locked, but the lock is missing or slips, so the shaft
                is free.
            lock_angle_rad: Starting shaft angle; where it stays if
                locked.
            absorber: The absorber, used when driven or loaded.
            ambient_c: Air temperature around the motors.
            start_temp_c: Motor temperature at the start, such as after
                an earlier run. Defaults to ambient.
            seed: Seed for all measurement noise, so a run can be
                repeated exactly.
            dt_s: Simulation step, which is also the sample period.
            speed: Simulated seconds per real second; None runs as fast
                as possible. It changes how long a run takes, not its
                data.
        """
        driven = configuration in COUPLED
        self.shaft = SimShaft(
            held=configuration is Configuration.LOCKED and lock_holds,
            angle_rad=lock_angle_rad,
        )
        self.motor = SimMotor(
            params, self.shaft, ambient_c=ambient_c, start_temp_c=start_temp_c
        )
        absorber_motor = (
            SimMotor(absorber, self.shaft, ambient_c=ambient_c)
            if driven
            else None
        )
        self._configuration = configuration
        self._description: dict[str, object] = {
            "type": "simulator",
            "seed": seed,
            "dt_s": dt_s,
            "configuration": configuration,
            "lock_holds": lock_holds,
            "lock_angle_rad": lock_angle_rad,
            "ambient_c": ambient_c,
            "start_temp_c": self.motor.winding_c,
            "motor": asdict(params),
            "absorber": asdict(absorber) if driven else None,
            "measurement": asdict(measurement),
        }
        # Spawning more streams leaves the first ones as they were, so
        # earlier tests' noise, and their results, do not change.
        streams = np.random.default_rng(seed).spawn(6)
        drive_rng, sensor_rng, absorber_rng, voltage_rng, temp_rng, *_ = (
            streams
        )
        probe_rng = streams[5]
        self.clock = SimClock(self._step, dt_s, speed)
        self.drive = SimMotorDrive(
            self.motor,
            self.clock.now_s,
            drive_rng,
            measurement,
            dt_s,
            temp_rng,
            wait=self.clock.wait,
        )
        self.torque_sensor = SimTorqueSensor(sensor_rng, measurement, dt_s)
        self.hung_torque_nm = 0.0
        """Torque from masses on the cradle's calibration arm."""
        self._machines = [(self.motor, self.drive)]
        self.absorber_drive: SimMotorDrive | None = None
        self.voltage_sensor: SimVoltageSensor | None = None
        self.shaft_encoder: SimShaftEncoder | None = None
        # Only the locked rotor gets the probe: its current changes only
        # when a command does, so it keeps few segments.
        self.interlocks = SimInterlocks(configuration)
        self.current_probe: SimCurrentProbe | None = None
        if configuration is Configuration.LOCKED:
            self.current_probe = SimCurrentProbe(
                probe_rng, measurement, params.current_bandwidth_rad_s
            )
        if absorber_motor is not None:
            self.absorber_drive = SimMotorDrive(
                absorber_motor,
                self.clock.now_s,
                absorber_rng,
                measurement,
                dt_s,
                wait=self.clock.wait,
            )
            self.voltage_sensor = SimVoltageSensor(
                voltage_rng, measurement, dt_s
            )
            self.shaft_encoder = SimShaftEncoder(measurement, dt_s)
            self._machines.append((absorber_motor, self.absorber_drive))

    def rig(self) -> Rig:
        """Return the bench's devices, ready to hand to a procedure."""
        return Rig(
            drive=self.drive,
            torque=self.torque_sensor,
            clock=self.clock,
            configuration=self._configuration,
            absorber=self.absorber_drive,
            voltage=self.voltage_sensor,
            encoder=self.shaft_encoder,
            operator=SimOperator(self),
            current_probe=self.current_probe,
            interlocks=self.interlocks,
        )

    def describe(self) -> dict[str, object]:
        """Return every setting needed to rebuild this bench."""
        return dict(self._description)

    def close(self) -> None:
        """Release bench resources; no-op for the simulator (F85)."""

    def _step(self, dt_s: float) -> None:
        """Advance everything by one step, then take the samples."""
        driving_nm = 0.0
        iq_before_a = self.drive.iq_a
        for motor, drive in self._machines:
            drive.update(dt_s)
            motor.update_short(dt_s)
            driving_nm += motor.driving_nm(drive.iq_a)
        if self.current_probe is not None:
            electrical_rad = (
                self.motor.params.pole_pairs * self.motor.angle_rad
            )
            self.current_probe.track(
                self.clock.now_s(),
                dt_s,
                iq_before_a,
                self.drive.iq_target_a,
                math.cos(electrical_rad),
            )
        self.shaft.update(driving_nm, dt_s)
        for motor, drive in self._machines:
            heating_a = math.hypot(
                drive.heating_current_a, motor.short_current_a
            )
            motor.heat(heating_a, dt_s)
        now_s = self.clock.now_s()
        self.torque_sensor.record(
            now_s,
            self.motor.cradle_torque_nm(self.drive.iq_a) + self.hung_torque_nm,
        )
        if self.voltage_sensor is not None:
            # With the drive on, the phases carry its switching voltage,
            # which is not modelled: NaN, rather than a wrong number.
            voltage_v = (
                math.nan if self.drive.enabled else self.motor.line_voltage_v()
            )
            self.voltage_sensor.record(now_s, voltage_v)
        if self.shaft_encoder is not None:
            self.shaft_encoder.record(now_s, self.shaft.angle_rad)


GRAVITY_M_S2 = 9.81
"""Local gravity at the simulated rig, in Vancouver (decision 018)."""


class SimInterlocks(Interlocks):
    """The simulated hub's switches, set as the configuration needs.

    The E-stop is out and the guard closed; the shaft lock is in only
    on a locked bench (decision 032). A test can change any of them to
    see a start refused.
    """

    def __init__(self, configuration: Configuration) -> None:
        """Set the switches for a bench's configuration."""
        self.state = InterlockState(
            e_stop_released=True,
            guard_closed=True,
            shaft_locked=configuration is Configuration.LOCKED,
        )

    def read(self) -> InterlockState:
        """Return the switches' state."""
        return self.state


class SimOperator(Operator):
    """The simulated person at the rig: does each step at once."""

    def __init__(self, bench: SimBench) -> None:
        """Stand at a simulated bench.

        Args:
            bench: The bench whose cradle the masses hang from.
        """
        self._bench = bench

    def carry_out(self, step: OperatorStep) -> None:
        """Do the step on the simulated bench.

        Hung masses load the cradle by weight times arm; shorted phases
        carry the current their back-EMF drives (decision 021); a moved
        lock holds the shaft at its new angle (decision 027).

        Raises:
            RuntimeError: If the phases are to be shorted, or the lock
                moved, while the motor's drive is on, or there is no
                lock to move.
        """
        match step:
            case HangMasses(mass_kg, arm_m):
                self._bench.hung_torque_nm = mass_kg * GRAVITY_M_S2 * arm_m
            case ShortPhases(shorted):
                if shorted and self._bench.drive.enabled:
                    raise RuntimeError("turn the motor's drive off first")
                self._bench.motor.phases_shorted = shorted
            case RelockRotor(_, angle_deg):
                shaft = self._bench.shaft
                if not shaft.held:
                    raise RuntimeError("there is no lock to move")
                if self._bench.drive.enabled:
                    raise RuntimeError("turn the motor's drive off first")
                shaft.angle_rad = math.radians(angle_deg)
