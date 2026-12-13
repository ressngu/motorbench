"""What tests in the driven configuration share (decision 007).

In the driven configuration the absorber spins the motor, whose drive
stays off. The back-EMF and cogging tests both change the absorber's
speed in ramps and keep reading both drives while they wait, so the
safety layer sees fresh readings (decision 006). The absorber's
readings are sent out as they are read, so the run folder keeps them
(decision 005). The efficiency map also holds the absorber's speed in
the loaded configuration while it ramps the motor's current (decision
020).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math

from motorbench.events import AbsorberStates, EventSink
from motorbench.interfaces import DriveState, MotorDrive, Ticker
from motorbench.procedure import Rig

RAMP_RAD_S2 = 20.0
"""How fast speed commands change.

A step to 200 rpm overshoots by 10% in the simulator, past the
back-EMF test's speed cap, for only 15 ms: readings every 0.1 s miss
it. Ramping at 20 rad/s² keeps the overshoot under 1%.
"""


ABSORBER_KT_NM_A = 0.0912
"""The absorber's torque constant, for peak phase current.

From its datasheet's 0.129 N*m/A rms (decision 007). The loaded tests
turn a load torque into its current with it (decision 014); on the rig
it should be checked against the cradle.
"""


MAX_LOAD_NM = 2.39
"""The absorber's rated torque, the most it holds for long.

Torres et al. load the actuator with its nominal torque; the
BotWheel's is about 4.76 N*m (5 A), so the absorber caps the load near
half of that (decisions 007 and 014).
"""


def rpm(speed_rpm: float) -> float:
    """Convert rpm to rad/s."""
    return speed_rpm * 2.0 * math.pi / 60.0


def absorber_kt(rig: Rig) -> float:
    """Return the rig's absorber Kt, or the default (audit F85)."""
    return (
        ABSORBER_KT_NM_A
        if rig.absorber_kt_nm_a is None
        else rig.absorber_kt_nm_a
    )


def absorber_max_load(rig: Rig) -> float:
    """Return the rig's absorber max load, or the default (F85)."""
    return (
        MAX_LOAD_NM
        if rig.absorber_max_load_nm is None
        else rig.absorber_max_load_nm
    )


class AbsorberSpeed:
    """The absorber's speed, changed in ramps and read on a period.

    While it holds a speed, it can also ramp the motor's current.
    """

    def __init__(
        self,
        drive: MotorDrive,
        rig: Rig,
        period_s: float,
        events: EventSink,
    ) -> None:
        """Take charge of the absorber's drive.

        Args:
            drive: The absorber's drive.
            rig: The rig, for its clock and the motor's drive.
            period_s: Time between commands and readings.
            events: Where the absorber's readings go.
        """
        self.drive = drive
        self._rig = rig
        self._period_s = period_s
        self._events = events
        self._command_rad_s = 0.0
        self._current_a = 0.0

    def ramp_to(self, speed_rad_s: float) -> list[DriveState]:
        """Ramp the command to a speed; return the motor's readings.

        The absorber's readings are sent out as one event.
        """
        step = RAMP_RAD_S2 * self._period_s
        ticker = self._rig.clock.ticker(self._period_s)
        motor: list[DriveState] = []
        absorber: list[DriveState] = []
        while self._command_rad_s != speed_rad_s:
            change = speed_rad_s - self._command_rad_s
            if abs(change) <= step:
                self._command_rad_s = speed_rad_s  # exactly, to stop
            else:
                self._command_rad_s += math.copysign(step, change)
            self.drive.set_velocity(self._command_rad_s)
            more_motor, more_absorber = self._read(1, ticker)
            motor += more_motor
            absorber += more_absorber
        self._send(absorber)
        return motor

    def ramp_motor_current(
        self, current_a: float, rate_a_s: float
    ) -> list[DriveState]:
        """Ramp the motor's current command; return its readings.

        The absorber keeps its speed command meanwhile, and its
        readings are sent out as one event.
        """
        step = rate_a_s * self._period_s
        ticker = self._rig.clock.ticker(self._period_s)
        motor: list[DriveState] = []
        absorber: list[DriveState] = []
        while self._current_a != current_a:
            change = current_a - self._current_a
            if abs(change) <= step:
                self._current_a = current_a  # exactly, to stop
            else:
                self._current_a += math.copysign(step, change)
            self._rig.drive.set_current(self._current_a)
            more_motor, more_absorber = self._read(1, ticker)
            motor += more_motor
            absorber += more_absorber
        self._send(absorber)
        return motor

    def hold(self, duration_s: float) -> list[DriveState]:
        """Wait, reading both drives each period; return the motor's.

        The absorber's readings are sent out as one event.
        """
        return self.hold_both(duration_s)[0]

    def hold_both(
        self, duration_s: float
    ) -> tuple[list[DriveState], list[DriveState]]:
        """Like ``hold()``, but return the absorber's readings too."""
        ticks = round(duration_s / self._period_s)
        motor, absorber = self._read(
            ticks, self._rig.clock.ticker(self._period_s)
        )
        self._send(absorber)
        return motor, absorber

    def _read(
        self, ticks: int, ticker: Ticker
    ) -> tuple[list[DriveState], list[DriveState]]:
        """Read both drives at each of the next ticks; return both."""
        motor, absorber = [], []
        for _ in range(ticks):
            ticker.wait()
            absorber.append(self.drive.read_state())
            motor.append(self._rig.drive.read_state())
        return motor, absorber

    def _send(self, states: list[DriveState]) -> None:
        """Send out the absorber's readings, if there are any."""
        if states:
            self._events.emit(AbsorberStates(tuple(states)))
