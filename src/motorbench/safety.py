"""The software safety layer: limits, and a drive that enforces them.

``SafeDrive`` wraps the rig's drive (decision 006). It checks every
command before sending it and every reading after receiving it. If a
limit is crossed it disables the drive, raises ``SafetyStopError``
and latches, like an E-stop: only ``disable()`` and reads go through
until a new run starts. When the rig has two drives, the motor's and
the absorber's, they share one ``SafetyLatch``: a trip in either, or
STOP, disables both (decision 007).

This layer catches mistakes and records why a run stopped. It is not
a certified safety function: the E-stop and the drive's firmware are
the real protection.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import threading
from dataclasses import dataclass

from motorbench.interfaces import (
    Clock,
    DriveState,
    MotorDrive,
    PhaseMeasurement,
    state_values,
)


class SafetyStopError(Exception):
    """A limit was crossed or STOP was pressed; the drive is now off."""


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


BOTWHEEL_LIMITS = SafetyLimits(
    # ODrive Motors page: 15 A peak for 3 s, 5 A continuous.
    peak_current_a=15.0,
    continuous_current_a=5.0,
    peak_time_s=3.0,
    # 25 K under the 125 °C winding limit Lee et al. (2019) assume.
    max_temp_c=100.0,
    # Above the S1's no-load speed at 36 V (244 rpm), below the speed
    # where the back-EMF reaches the bus voltage (313 rpm).
    max_speed_rad_s=30.0,
    # 36 V supply; the brake resistor works from 38 V to 42 V.
    min_bus_v=32.0,
    max_bus_v=40.0,
    # Procedures read every 0.1 s; like the ODrive's watchdog.
    max_call_gap_s=0.5,
)
"""BotWheel on a 36 V bus. Decision 006 gives the evidence for each."""

ABSORBER_LIMITS = SafetyLimits(
    # The 750 W servo's datasheet (DSY80-750L2B2M17S): 18.5 A rms
    # rated and 7.17 N*m peak at 0.129 N*m/A rms, as peak phase
    # current. Assumed: 3 s at peak, as for the motor.
    peak_current_a=78.6,
    continuous_current_a=26.2,
    peak_time_s=3.0,
    # Class F insulation allows 155 °C; the motor's margin is kept.
    max_temp_c=100.0,
    # The shaft's limit: the absorber turns the motor under test.
    max_speed_rad_s=30.0,
    # The same 36 V bus as the motor.
    min_bus_v=32.0,
    max_bus_v=40.0,
    max_call_gap_s=0.5,
)
"""The rig's absorber, coupled to the BotWheel (decision 007)."""


class SafetyLatch:
    """One run's latch, shared by all of its drives (decision 007).

    A trip in any drive, or STOP, disables every drive and latches
    them all, keeping the first reason. All the drives use this one
    lock. With a lock each, a trip in the test's thread and STOP from
    the window could each hold one lock while waiting for the other:
    a circular wait, one of the four conditions for deadlock (Coffman
    et al., 1971).
    """

    def __init__(self) -> None:
        """Start with no drives and no stop."""
        self.lock = threading.RLock()  # reentrant: a trip disables all
        self._reason: str | None = None
        self._drives: list[SafeDrive] = []

    def add(self, drive: SafeDrive) -> None:
        """Make ``drive`` one of the drives a trip disables."""
        with self.lock:
            self._drives.append(drive)

    def trip(self, reason: str) -> None:
        """Disable every drive and latch. Safe from any thread.

        The first reason is kept; later trips disable again, which is
        always safe.
        """
        with self.lock:
            if self._reason is None:
                self._reason = reason
            for drive in self._drives:
                drive.disable()

    @property
    def reason(self) -> str | None:
        """Why the drives were stopped, or None if they weren't."""
        return self._reason


class SafeDrive(MotorDrive):
    """A drive that enforces safety limits on the drive it wraps.

    It is a ``MotorDrive`` and has a ``MotorDrive``: the decorator
    pattern, built from inheritance and composition (Lecture 18).
    """

    def __init__(
        self,
        drive: MotorDrive,
        clock: Clock,
        limits: SafetyLimits,
        *,
        latch: SafetyLatch | None = None,
        name: str = "",
    ) -> None:
        """Wrap a drive. The drive should be disabled.

        Args:
            drive: The drive to protect.
            clock: The run's clock, for the time between calls.
            limits: The limits to enforce.
            latch: The latch this drive shares with the run's other
                drives; by default, one of its own.
            name: Put before the reason when this drive trips, such as
                ``"absorber"``; empty for the motor under test.
        """
        self._drive = drive
        self._clock = clock
        self.limits = limits
        self.name = name
        self._latch = SafetyLatch() if latch is None else latch
        self._lock = self._latch.lock  # stop() may come from the GUI
        self._latch.add(self)
        self._enabled = False
        self._last_call_s: float | None = None
        # I^2*t: each reading's current counts until the next reading.
        self._i2t_a2s = 0.0
        self._held_iq_a = 0.0
        self._held_since_s: float | None = None
        self._last_reading: DriveState | None = None

    def enable(self) -> None:
        """Enable the drive, unless a reading is already out of limits.

        Raises:
            SafetyStopError: If a limit is crossed, for example because
                the motor is still hot from an earlier run.
        """
        with self._lock:
            self._check_not_stopped()
            self._check_reading(self._take_reading())
            self._drive.enable()
            self._enabled = True
            self._last_call_s = self._clock.now_s()

    def disable(self) -> None:
        """Disable the drive. Always allowed, even after a stop."""
        with self._lock:
            self._disable()

    def set_current(self, iq_a: float) -> None:
        """Send a current command if it is within the peak current.

        Raises:
            SafetyStopError: If the command or the time since the last
                call is out of limits. The command is not sent.
        """
        with self._lock:
            self._check_not_stopped()
            self._check_gap()
            peak_a = self.limits.peak_current_a
            if not abs(iq_a) <= peak_a:  # also catches NaN
                self._trip(f"current command {iq_a:g} A is above {peak_a:g} A")
            self._drive.set_current(iq_a)

    def set_velocity(self, speed_rad_s: float) -> None:
        """Send a speed command if it is within the speed limit.

        Raises:
            SafetyStopError: If the command or the time since the last
                call is out of limits. The command is not sent.
        """
        with self._lock:
            self._check_not_stopped()
            self._check_gap()
            limit = self.limits.max_speed_rad_s
            if not abs(speed_rad_s) <= limit:  # also catches NaN
                self._trip(
                    f"speed command {speed_rad_s:g} rad/s"
                    f" is above {limit:g} rad/s"
                )
            self._drive.set_velocity(speed_rad_s)

    def set_position(self, angle_rad: float) -> None:
        """Send a position command if it is a number.

        The speed limit still applies, to every reading.

        Raises:
            SafetyStopError: If the command isn't finite or the time
                since the last call is too long. It is not sent.
        """
        with self._lock:
            self._check_not_stopped()
            self._check_gap()
            if not math.isfinite(angle_rad):
                self._trip(f"position command {angle_rad} rad is not a number")
            self._drive.set_position(angle_rad)

    def read_state(self) -> DriveState:
        """Return a reading, after checking it against the limits.

        Readings always go through. They are only checked while the
        drive is enabled; once it's off, there is nothing to stop.

        Raises:
            SafetyStopError: If the reading or the time since the last
                call is out of limits.
        """
        with self._lock:
            if self._latch.reason is not None or not self._enabled:
                return self._take_reading()
            self._check_gap()
            state = self._take_reading()
            self._check_reading(state)
            return state

    def measure_phase(self, current_a: float) -> PhaseMeasurement:
        """Let the drive measure its phases, within the limits.

        The current must be positive and at most the continuous
        current, so the I^2*t budget, which counts only current above
        it, isn't needed while the drive measures. The readings before
        and after are checked, like an enabled drive's. The lock is
        released during the measurement, so the window's readings and
        STOP aren't held up by it (decision 017).

        Raises:
            RuntimeError: If the drive is enabled.
            SafetyStopError: If the current or a reading is out of
                limits.
        """
        with self._lock:
            self._check_not_stopped()
            if self._enabled:
                raise RuntimeError("disable the drive before measuring")
            continuous_a = self.limits.continuous_current_a
            if not 0.0 < current_a <= continuous_a:  # also catches NaN
                self._trip(
                    f"measuring current {current_a:g} A is outside 0 to"
                    f" {continuous_a:g} A"
                )
            self._check_reading(self._take_reading())
        result = self._drive.measure_phase(current_a)
        with self._lock:
            self._check_not_stopped()
            self._check_reading(self._take_reading())
        return result

    def stop(self, reason: str) -> None:
        """Disable every drive on the latch and latch, without raising.

        For STOP in the GUI, which may call it from another thread.
        The test's next drive command then raises ``SafetyStopError``.
        """
        self._latch.trip(reason)

    @property
    def last_reading(self) -> DriveState | None:
        """The latest reading, or None before the first.

        Safe to read from another thread: the window shows it, so the
        operator sees the same numbers the limits are checked against.
        """
        with self._lock:
            return self._last_reading

    @property
    def stop_reason(self) -> str | None:
        """Why the drives were stopped, or None if they are running."""
        return self._latch.reason

    def _trip(self, reason: str) -> None:
        """Stop and latch every drive, then raise."""
        if self.name:
            reason = f"{self.name}: {reason}"
        self.stop(reason)
        raise SafetyStopError(reason)

    def _disable(self) -> None:
        """Disable the drive; from now on, no current flows."""
        self._enabled = False
        self._add_i2t(self._clock.now_s())
        self._held_iq_a = 0.0
        self._drive.disable()

    def _check_not_stopped(self) -> None:
        """Refuse commands once stopped: the latch."""
        if self._latch.reason is not None:
            raise SafetyStopError(f"stopped earlier: {self._latch.reason}")

    def _check_gap(self) -> None:
        """Trip if an enabled drive went unchecked for too long."""
        now_s = self._clock.now_s()
        last_s, self._last_call_s = self._last_call_s, now_s
        limit_s = self.limits.max_call_gap_s
        if self._enabled and last_s is not None and now_s - last_s > limit_s:
            self._trip(
                f"no drive call for {now_s - last_s:.2f} s"
                f" (limit {limit_s:g} s)"
            )

    def _take_reading(self) -> DriveState:
        """Read the drive and update the I^2*t total."""
        state = self._drive.read_state()
        self._add_i2t(state.t_s)
        self._held_iq_a = state.iq_a
        self._last_reading = state
        return state

    def _add_i2t(self, now_s: float) -> None:
        """Add the held current's heat above continuous, up to now.

        Below the continuous current the total drains; it never goes
        below zero.
        """
        if self._held_since_s is not None:
            continuous_a = self.limits.continuous_current_a
            excess_a2 = self._held_iq_a**2 - continuous_a**2
            elapsed_s = now_s - self._held_since_s
            self._i2t_a2s = max(0.0, self._i2t_a2s + excess_a2 * elapsed_s)
        self._held_since_s = now_s

    def _check_reading(self, state: DriveState) -> None:
        """Trip if a reading is missing or out of limits."""
        lim = self.limits
        if any(map(math.isnan, state_values(state))):
            self._trip(f"missing reading (NaN) in {state}")
        if state.temp_c > lim.max_temp_c:
            self._trip(
                f"temperature {state.temp_c:.2f} °C"
                f" is above {lim.max_temp_c:g} °C"
            )
        if abs(state.speed_rad_s) > lim.max_speed_rad_s:
            self._trip(
                f"speed {state.speed_rad_s:.2f} rad/s"
                f" is above {lim.max_speed_rad_s:g} rad/s"
            )
        if not lim.min_bus_v <= state.vbus_v <= lim.max_bus_v:
            self._trip(
                f"bus voltage {state.vbus_v:.2f} V is outside"
                f" {lim.min_bus_v:g} to {lim.max_bus_v:g} V"
            )
        if self._i2t_a2s > lim.i2t_budget_a2s:
            self._trip(
                f"current above {lim.continuous_current_a:g} A for too"
                f" long: I^2*t {self._i2t_a2s:.0f} of"
                f" {lim.i2t_budget_a2s:.0f} A^2*s"
            )
