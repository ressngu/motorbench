"""The software safety layer: limits, and a drive that enforces them.

``SafeDrive`` wraps the rig's drive (decision 006). It checks every
command before sending it and monitors readings while either drive
is enabled. If a limit is crossed it disables the drive,
raises ``SafetyStopError``
and latches, like an E-stop: only ``disable()`` and reads go through
until a new run starts. When the rig has two drives, the motor's and
the absorber's, they share one ``SafetyLatch``: a trip in either, or
STOP, disables both (decision 007).

This layer catches mistakes and records why a run stopped. It is not
a certified safety function: the E-stop and the drive's firmware are
the real protection.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext

from motorbench.interfaces import (
    Clock,
    DriveState,
    MotorDrive,
    PhaseMeasurement,
    state_values,
)
from motorbench.motors import BOTWHEEL
from motorbench.motors import SafetyLimits as SafetyLimits
from motorbench.rigs import SIMULATED_RIG


class SafetyStopError(Exception):
    """A limit was crossed or STOP was pressed; the drive is now off."""


BOTWHEEL_LIMITS = BOTWHEEL.limits
"""BotWheel on a 36 V bus, from its motor file (decision 024).

Decision 006 gives the evidence for each limit.
"""

assert SIMULATED_RIG.absorber_limits is not None  # its file has them
ABSORBER_LIMITS: SafetyLimits = SIMULATED_RIG.absorber_limits
"""The simulated rig's absorber, from its rig file (decisions 007, 031).

The rig file gives the evidence for each limit.
"""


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

    def any_enabled(self) -> bool:
        """Whether either drive can still turn the shared shaft."""
        with self.lock:
            return any(drive.enabled for drive in self._drives)

    def trip(self, reason: str) -> None:
        """Disable every drive and latch. Safe from any thread.

        The first reason is kept; later trips disable again, which is
        always safe. Each drive's ``disable()`` is isolated so a
        failing drive never prevents disabling the others (audit F75);
        the first exception is re-raised after every drive has been
        attempted.
        """
        with self.lock:
            if self._reason is None:
                self._reason = reason
            first_error: Exception | None = None
            for drive in self._drives:
                try:
                    drive.disable()
                except Exception as error:
                    if first_error is None:
                        first_error = error
            if first_error is not None:
                raise first_error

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
        reading_timeout_s: float = math.inf,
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
            reading_timeout_s: How old a reading may be, by the run's
                clock, before the drive counts as silent (decision
                032); no limit by default.
        """
        self._drive = drive
        self._clock = clock
        self.limits = limits
        self.name = name
        self._reading_timeout_s = reading_timeout_s
        self._latch = SafetyLatch() if latch is None else latch
        self._lock = self._latch.lock  # stop() may come from the GUI
        self._enabled = False
        self._latch.add(self)
        self._measuring = False
        self._last_call_s: float | None = None
        # I^2*t: each reading's current counts until the next reading.
        self._i2t_a2s = 0.0
        self._held_iq_a = 0.0
        self._held_since_s: float | None = None
        self._reading_lock = threading.Lock()
        self._last_reading: DriveState | None = None

    @property
    def enabled(self) -> bool:
        """Whether the drive was enabled and has yet to disable."""
        return self._enabled

    def enable(self) -> None:
        """Enable the drive, unless a reading is already out of limits.

        Raises:
            RuntimeError: If a phase measurement is in progress.
            SafetyStopError: If a limit is crossed, for example because
                the motor is still hot from an earlier run.
        """
        with self._lock:
            self._check_not_stopped()
            if self._measuring:
                raise RuntimeError(
                    "cannot enable the drive while measuring phases"
                )
            state = self._take_reading()
            self._check_reading(state)
            self._drive.enable()
            self._enabled = True
            self._held_iq_a = state.iq_a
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
            SafetyStopError: If the command is not finite or the time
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

        While the absorber runs, a passive motor still needs fresh,
        finite readings within its physical limits (audit F98). If
        ``disable()`` failed during a trip, ``_enabled`` stays True so
        limit monitoring remains active (audit F75).

        Raises:
            SafetyStopError: If the reading or the time since the last
                call is out of limits.
        """
        with self._lock:
            if not self._enabled:
                state = self._take_reading()
                if self._latch.any_enabled():
                    self._check_physical_limits(state)
                return state
            self._check_gap()
            state = self._take_reading()
            self._check_reading(state)
            return state

    @contextmanager
    def _phase_start(
        self, outer: AbstractContextManager[None] | None
    ) -> Iterator[None]:
        """Order the start and STOP under one lock (audit F97)."""
        with outer if outer is not None else nullcontext(), self._lock:
            self._check_not_stopped()
            yield

    def measure_phase(
        self,
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        """Let the drive measure its phases, within the limits.

        The current must be positive and at most the continuous
        current, so the I^2*t budget, which counts only current above
        it, is not needed while the drive measures. The readings before
        and after are checked, like an enabled drive's. The lock is
        released during the measurement, so the window's readings and
        STOP are not held up by it (decision 017); if latched during
        the measurement, ``disable()`` is re-issued before raising
        (audit F77).

        Raises:
            RuntimeError: If the drive is enabled or already measuring.
            SafetyStopError: If the current or a reading is out of
                limits.
        """
        with self._lock:
            self._check_not_stopped()
            if self._enabled or self._measuring:
                raise RuntimeError("disable the drive before measuring")
            continuous_a = self.limits.continuous_current_a
            if not 0.0 < current_a <= continuous_a:  # also catches NaN
                self._trip(
                    f"measuring current {current_a:g} A is outside 0 to"
                    f" {continuous_a:g} A"
                )
            self._check_reading(self._take_reading())
            self._measuring = True
        try:
            result = self._drive.measure_phase(
                current_a, start_guard=self._phase_start(start_guard)
            )
        finally:
            with self._lock:
                self._measuring = False
                if self._latch.reason is not None:
                    self._disable()
        with self._lock:
            self._check_not_stopped()
            self._check_reading(self._take_reading())
        return result

    def stop(self, reason: str) -> None:
        """Disable every drive on the latch and latch.

        For STOP in the GUI, which may call it from another thread.
        Does not raise ``SafetyStopError``; the test's next drive
        command then raises ``SafetyStopError``. If a drive's
        ``disable()`` raises, every remaining drive is still disabled
        before the first error is re-raised (audit F75).
        """
        self._latch.trip(reason)

    @property
    def last_reading(self) -> DriveState | None:
        """The latest reading, or None before the first.

        Safe to read from another thread: the window shows it, so the
        operator sees the same numbers the limits are checked against.
        """
        with self._reading_lock:
            return self._last_reading

    @property
    def stop_reason(self) -> str | None:
        """Why the drives were stopped, or None if they are running."""
        return self._latch.reason

    def _trip(self, reason: str) -> None:
        """Stop and latch every drive, then raise."""
        if self.name:
            reason = f"{self.name}: {reason}"
        try:
            self.stop(reason)
        except Exception as error:
            raise SafetyStopError(
                f"{reason} (disable failed: {error})"
            ) from error
        raise SafetyStopError(reason)

    def _disable(self) -> None:
        """Disable the drive; from now on, no current flows."""
        self._drive.disable()
        self._enabled = False
        if self._held_since_s is not None:
            self._add_i2t(self._clock.now_s())
        self._held_iq_a = 0.0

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
        self._add_i2t(self._clock.now_s())
        if self._enabled and math.isfinite(state.iq_a):
            self._held_iq_a = state.iq_a
        with self._reading_lock:
            self._last_reading = state
        return state

    def _add_i2t(self, now_s: float) -> None:
        """Add the held current's heat above continuous, up to now.

        Below the continuous current the total drains; it never goes
        below zero. Uses the run's clock domain consistently and ignores
        non-positive elapsed intervals so clock skew cannot wipe the
        total (audit F76).
        """
        if not math.isfinite(now_s):
            return
        if self._held_since_s is None:
            self._held_since_s = now_s
            return
        elapsed_s = now_s - self._held_since_s
        if elapsed_s <= 0.0:
            return
        continuous_a = self.limits.continuous_current_a
        excess_a2 = self._held_iq_a**2 - continuous_a**2
        self._i2t_a2s = max(0.0, self._i2t_a2s + excess_a2 * elapsed_s)
        self._held_since_s = now_s

    def _check_reading(self, state: DriveState) -> None:
        """Trip if a reading is missing, non-finite or out of limits."""
        self._check_physical_limits(state)
        lim = self.limits
        if self._i2t_a2s > lim.i2t_budget_a2s:
            self._trip(
                f"current above {lim.continuous_current_a:g} A for too"
                f" long: I^2*t {self._i2t_a2s:.0f} of"
                f" {lim.i2t_budget_a2s:.0f} A^2*s"
            )

    def _check_physical_limits(self, state: DriveState) -> None:
        """Check the reading even when another drive turns the shaft."""
        lim = self.limits
        if not all(map(math.isfinite, state_values(state))):
            self._trip(f"non-finite reading (NaN or inf) in {state}")
        age_s = self._clock.now_s() - state.t_s
        if not age_s <= self._reading_timeout_s:
            self._trip(
                f"drive silent: its newest reading is {age_s:.3f} s old"
                f" (limit {self._reading_timeout_s:g} s)"
            )
        if not -self._reading_timeout_s <= age_s:
            ahead_s = -age_s
            self._trip(
                f"drive timestamp is {ahead_s:.3f} s ahead of the clock"
                f" (limit {self._reading_timeout_s:g} s)"
            )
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
