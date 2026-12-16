"""Rig checks: commissioning before the first real test (decision 025).

Every test assumes the same things of the rig: that each device stamps
its readings with the run's clock, that a positive current command
makes positive torque on the cradle, that both drives and the shaft
encoder agree on which way the shaft turns, and that the voltage
probe's ratio is the one set. A rig that breaks one of these still
runs every test, and gives wrong numbers. These checks run first, on
the rig as built, and say which assumption fails: a hardware-in-the-
loop smoke test (Lecture 17, slides 16 to 18) for the rig plan's
commissioning step.

Two checks cover the rig's wiring: the locked rig (drive, cradle) and
the driven rig (both drives, shaft encoder, voltage probe). Each
measurement is compared with what the tests assume and a band around
it; a check outside its band fails, and the headline names it.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity, GPT-6.3
Astra in Codex and GPT-6 in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    AngleSamples,
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    VoltageSamples,
)
from motorbench.events import (
    Check as Check,
)
from motorbench.interfaces import (
    AngleSeries,
    DriveState,
    TorqueSeries,
    VoltageSeries,
)
from motorbench.motors import MotorValues
from motorbench.params import (
    FromMotor,
    check_params,
    param,
)
from motorbench.procedure import (
    Configuration,
    Rig,
    TestWithSettings,
)
from motorbench.safety import SafetyLimits

WAIT_S = 0.5
"""The wait the clock is timed over."""

CLOCK_SLACK_S = 0.05
"""How much longer than asked a wait may take, or how far a device's
newest reading may trail the clock: half a drive reading period."""

STATE_PERIOD_S = 0.1
"""Time between readings of the drives."""

MIN_RATE_HZ = 900.0
"""Slowest sample rate allowed: the 1 kHz the tests assume, less 10%."""

FOLLOW_BAND = 0.05
"""How far a reading may be from what it should follow, as a share."""

SPEED_CAP_RAD_S = 7.0
"""The absorber's speed limit in the driven check: 67 rpm."""

MIN_IDLE_TEMP_C = 5.0
"""Lowest plausible idle winding temperature in °C (catches disabled CAN
temperature frames returning 0 °C; audit F86)."""

MAX_IDLE_TEMP_C = 50.0
"""Highest plausible idle winding temperature in °C before testing
(audit F86)."""


@dataclass(frozen=True)
class RigCheckResult:
    """Every check, in the order it ran."""

    checks: tuple[Check, ...]

    @property
    def failed(self) -> tuple[Check, ...]:
        """The checks outside their bands."""
        return tuple(c for c in self.checks if not c.passed)


def within(
    key: str,
    label: str,
    measured: float,
    expected: float,
    share: float,
    unit: str,
) -> Check:
    """Return a check that a value is within a share of ``expected``.

    A negative ``expected`` keeps its sign, so a reversed reading fails.
    """
    ends = (expected * (1.0 - share), expected * (1.0 + share))
    return Check(key, label, measured, min(ends), max(ends), unit)


def clock_check(waited_s: float) -> Check:
    """Check that a wait of ``WAIT_S`` took that long on the clock."""
    return Check(
        "clock_wait_s",
        f"The clock over a {WAIT_S:g} s wait",
        waited_s,
        0.99 * WAIT_S,
        WAIT_S + CLOCK_SLACK_S,
        "s",
    )


def timing_checks(
    name: str,
    key: str,
    t_s: np.ndarray,
    duration_s: float,
    now_s: float,
    min_rate_hz: float = MIN_RATE_HZ,
) -> list[Check]:
    """Check a block's sample rate and that it ends at the clock's now.

    Args:
        name: The device, as the operator knows it.
        key: Its short name, for the summary.
        t_s: The block's sample times.
        duration_s: How much the block was asked for.
        now_s: The clock immediately after it was read.
        min_rate_hz: Slowest acceptable sample rate for this block.
            The default is ``MIN_RATE_HZ`` (decision 025).
    """
    span_s = float(t_s[-1] - t_s[0]) if t_s.size > 1 else 0.0
    ordered = t_s.size > 1 and bool(np.all(np.diff(t_s) > 0.0))
    rate_hz = (t_s.size - 1) / span_s if ordered and span_s > 0 else 0.0
    lag_s = now_s - float(t_s[-1]) if t_s.size else math.inf
    return timing_rows(
        name, key, rate_hz, lag_s, span_s, duration_s, min_rate_hz
    )


def timing_rows(
    name: str,
    key: str,
    rate_hz: float,
    lag_s: float,
    span_s: float,
    duration_s: float,
    min_rate_hz: float,
) -> list[Check]:
    """Use the same timing bands for live and saved measurements."""
    return [
        Check(
            f"{key}_rate_hz",
            f"{name}'s sample rate, times in order",
            rate_hz,
            min_rate_hz,
            math.inf,
            "Hz",
        ),
        Check(
            f"{key}_lag_s",
            f"{name}'s newest sample before the clock's now",
            lag_s,
            0.0,
            CLOCK_SLACK_S,
            "s",
        ),
        Check(
            f"{key}_span_s",
            f"{name}'s block for {duration_s:g} s",
            span_s,
            duration_s * 0.95,
            duration_s * 1.05,
            "s",
        ),
    ]


def reading_lag_check(
    name: str, key: str, state: DriveState, now_s: float
) -> Check:
    """Check that a drive's reading carries the run's clock."""
    return lag_row(name, key, now_s - state.t_s)


def lag_row(name: str, key: str, lag_s: float) -> Check:
    """Compare the measured lag to the clock slack."""
    return Check(
        f"{key}_lag_s",
        f"{name}'s reading before the clock's now",
        lag_s,
        0.0,
        CLOCK_SLACK_S,
        "s",
    )


def saved_timing(
    name: str,
    key: str,
    values: dict[str, float],
    duration_s: float,
    min_rate_hz: float = MIN_RATE_HZ,
) -> list[Check]:
    """Recover the recorded sample rate, lag and span."""
    return timing_rows(
        name,
        key,
        values[key + "_rate_hz"],
        values[key + "_lag_s"],
        values[key + "_span_s"],
        duration_s,
        min_rate_hz,
    )


def mean_of(states: Sequence[DriveState], field: str) -> float:
    """Return the mean of one field of the readings."""
    return float(np.mean([getattr(s, field) for s in states]))


def ratio(top: float, bottom: float) -> float:
    """Return ``top / bottom``, or NaN, which fails a check, if zero."""
    return top / bottom if bottom else math.nan


def plot_checks(result: RigCheckResult, path: Path, title: str) -> None:
    """Save each check as a line of text, passed or failed."""
    lines = [
        ("PASS  " if c.passed else "FAIL  ") + c.describe()
        for c in result.checks
    ]
    fig = Figure(figsize=(9.6, 0.4 * len(lines) + 1.0), layout="constrained")
    ax = fig.subplots()
    ax.axis("off")
    ax.set_title(title)
    for row, (line, check) in enumerate(
        zip(lines, result.checks, strict=True)
    ):
        ax.text(
            0.0,
            1.0 - (row + 0.5) / len(lines),
            line,
            family="monospace",
            fontsize=8,
            color="C2" if check.passed else "C3",
            transform=ax.transAxes,
            va="center",
        )
    fig.savefig(path, dpi=150)


def headline_of(result: RigCheckResult) -> str:
    """Say whether every check passed, and name any that failed."""
    total = len(result.checks)
    failed = result.failed
    if not failed:
        return f"All {total} rig checks passed"
    named = "; ".join(c.describe() for c in failed)
    return f"{len(failed)} of {total} rig checks failed: {named}"


def summary_of(result: RigCheckResult) -> dict[str, float]:
    """Return every measurement, and how many checks failed."""
    values = {c.key: c.measured for c in result.checks}
    values["failed"] = float(len(result.failed))
    return values


# The locked rig


@dataclass(frozen=True)
class LockedCheckSettings:
    """Locked rig check settings. The defaults follow decision 025.

    Attributes:
        current_a: Current held each way: a fifth of the BotWheel's
            continuous current.
        kt_nm_a: The torque per amp the cradle should read: the motor's
            published torque constant.
        tolerance_pct: How far the cradle may read from it, which
            catches a reversed cradle, a wrong arm and a current read as
            rms instead of peak (41%).
        settle_s: Time after each command before recording.
        record_s: Recording time for each block.
    """

    current_a: float = param(
        1.0, label="Current each way", unit="A", low=0.2, high=5.0
    )
    kt_nm_a: float = param(
        0.951,
        label="Expected torque constant",
        unit="N·m/A",
        low=0.001,
        high=10.0,
        decimals=4,
        motor=FromMotor("kt_nm_a"),
    )
    tolerance_pct: float = param(
        30.0, label="Torque tolerance", unit="%", low=5.0, high=40.0
    )
    settle_s: float = param(
        1.0, label="Settling time", unit="s", low=0.2, high=10.0
    )
    record_s: float = param(
        1.0, label="Recording time", unit="s", low=0.2, high=10.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)


DEFAULT_LOCKED = LockedCheckSettings()
"""The locked check of decision 025."""


@dataclass(frozen=True)
class CurrentHold:
    """The readings while the drive held one current.

    Attributes:
        command_a: The current commanded.
        states: The drive's readings over the recording.
        torque: The cradle's samples over the recording.
    """

    command_a: float
    states: tuple[DriveState, ...]
    torque: TorqueSeries


@dataclass(frozen=True)
class LockedCheckData:
    """What the locked check read.

    Attributes:
        waited_s: How long the timed wait took on the clock.
        rest: The cradle's samples after taring, drive off.
        rest_now_s: The clock immediately after the cradle block.
        idle: The drive's reading with it off.
        idle_now_s: The clock immediately after ``idle`` was read.
        holds: One hold each way.
    """

    waited_s: float
    rest: TorqueSeries
    rest_now_s: float
    idle: DriveState
    idle_now_s: float
    holds: tuple[CurrentHold, ...]


class LockedRigCheck(
    TestWithSettings[LockedCheckData, RigCheckResult, LockedCheckSettings]
):
    """Check the locked rig's drive and cradle before testing."""

    name = "rig_check_locked"
    needs_torque = True
    title = "Rig check, locked"
    method = (
        "Locked shaft: times the clock, checks every device's timestamps"
        " and sample rate, then holds a current each way and checks the"
        " drive follows it and the cradle reads Kt per amp with the right"
        " sign (decision 025)"
    )
    configuration = Configuration.LOCKED

    @classmethod
    def defaults(cls) -> LockedCheckSettings:
        """Return the settings of decision 025's checks."""
        return DEFAULT_LOCKED

    def execute(self, rig: Rig, events: EventSink) -> LockedCheckData:
        """Time the clock, read at rest, then hold current each way."""
        s = self.settings
        clock = rig.clock
        start_s = clock.now_s()
        clock.wait(WAIT_S)
        waited_s = clock.now_s() - start_s
        rig.tare()
        clock.wait(s.record_s)
        rest = rig.torque.read_block(s.record_s)
        rest_now_s = clock.now_s()
        idle = rig.drive.read_state()
        idle_now_s = clock.now_s()
        events.emit(TorqueSamples(rest))
        events.emit(DriveStates((idle,)))
        initial = LockedCheckData(
            waited_s, rest, rest_now_s, idle, idle_now_s, ()
        )
        for check in self.analyze(initial).checks:
            events.emit(check)
        events.emit(Progress(1, 3, "Clock and cradle at rest read"))
        rig.drive.enable()
        holds = []
        for done, command_a in enumerate((s.current_a, -s.current_a), 2):
            rig.drive.set_current(command_a)
            self._hold(rig, events, s.settle_s)
            states = self._hold(rig, events, s.record_s)
            torque = rig.torque.read_block(s.record_s)
            events.emit(TorqueSamples(torque))
            holds.append(CurrentHold(command_a, tuple(states), torque))
            for check in self._hold_checks(holds[-1]):
                events.emit(check)
            events.emit(Progress(done, 3, f"{command_a:+g} A held"))
        rig.drive.set_current(0.0)
        return LockedCheckData(
            waited_s,
            rest,
            rest_now_s,
            idle,
            idle_now_s,
            tuple(holds),
        )

    @staticmethod
    def _hold(
        rig: Rig, events: EventSink, duration_s: float
    ) -> list[DriveState]:
        """Wait, reading the drive every ``STATE_PERIOD_S``."""
        ticker = rig.clock.ticker(STATE_PERIOD_S)
        states = []
        for _ in range(round(duration_s / STATE_PERIOD_S)):
            ticker.wait()
            states.append(rig.drive.read_state())
        events.emit(DriveStates(tuple(states)))
        return states

    def analyze(self, data: LockedCheckData) -> RigCheckResult:
        """Compare each measurement with what the tests assume."""
        checks = self._at_rest(
            clock_check(data.waited_s),
            reading_lag_check("Drive", "drive", data.idle, data.idle_now_s),
            data.idle.temp_c,
            timing_checks(
                "Cradle",
                "cradle",
                data.rest.t_s,
                self.settings.record_s,
                data.rest_now_s,
            ),
            float(np.mean(data.rest.torque_nm)),
        )
        for hold in data.holds:
            checks.extend(self._hold_checks(hold))
        return RigCheckResult(tuple(checks))

    def _at_rest(
        self,
        clock: Check,
        drive: Check,
        temp: float,
        timing: list[Check],
        zero: float,
    ) -> list[Check]:
        s = self.settings
        return [
            clock,
            drive,
            Check(
                "drive_temp_c",
                "Motor's drive's temperature at rest",
                temp,
                MIN_IDLE_TEMP_C,
                MAX_IDLE_TEMP_C,
                "°C",
            ),
            *timing,
            Check(
                "cradle_zero_nm",
                "Cradle at rest after taring",
                zero,
                -0.05 * s.kt_nm_a * s.current_a,
                0.05 * s.kt_nm_a * s.current_a,
                "N·m",
            ),
        ]

    def _hold_checks(self, hold: CurrentHold) -> list[Check]:
        iq_a = mean_of(hold.states, "iq_a")
        return self._current_rows(
            hold.command_a,
            iq_a,
            ratio(float(np.mean(hold.torque.torque_nm)), iq_a),
        )

    def _current_rows(
        self, command_a: float, iq_a: float, torque_per_amp: float
    ) -> list[Check]:
        command = f"{command_a:+g} A"
        sign = "pos" if command_a > 0 else "neg"
        return [
            within(
                f"drive_current_{sign}_a",
                f"Drive's current at {command}",
                iq_a,
                command_a,
                FOLLOW_BAND,
                "A",
            ),
            within(
                f"torque_per_amp_{sign}_nm_a",
                f"Cradle's torque per amp at {command}",
                torque_per_amp,
                self.settings.kt_nm_a,
                self.settings.tolerance_pct / 100,
                "N·m/A",
            ),
        ]

    def saved_checks(self, values: dict[str, float]) -> list[Check]:
        """Restore bands from recorded settings and results."""
        checks = self._at_rest(
            clock_check(values["clock_wait_s"]),
            lag_row("Drive", "drive", values["drive_lag_s"]),
            values.get("drive_temp_c", math.nan),
            saved_timing("Cradle", "cradle", values, self.settings.record_s),
            values["cradle_zero_nm"],
        )
        # The earliest checks did not record idle temperature.
        checks = [c for c in checks if c.key in values]
        for sign, command in (
            ("pos", self.settings.current_a),
            ("neg", -self.settings.current_a),
        ):
            checks.extend(
                self._current_rows(
                    command,
                    values[f"drive_current_{sign}_a"],
                    values[f"torque_per_amp_{sign}_nm_a"],
                )
            )
        return checks

    def summary(self, result: RigCheckResult) -> dict[str, float]:
        """Return every measurement, and how many checks failed."""
        return summary_of(result)

    def headline(self, result: RigCheckResult) -> str:
        """Say whether every check passed, and name any that failed."""
        return headline_of(result)

    def passed(self, result: RigCheckResult) -> bool:
        """Return whether every check passed."""
        return not result.failed

    def plot(self, result: RigCheckResult, path: Path) -> None:
        """Save the checks, passed and failed."""
        plot_checks(result, path, self.title)


# The driven rig


@dataclass(frozen=True)
class DrivenCheckSettings:
    """Driven rig check settings. The defaults follow decision 025.

    Attributes:
        speed_rpm: Speed the absorber turns the motor at.
        ke_v_s_rad: The line-to-line back-EMF constant the voltage
            should give: the BotWheel's published 8.7 rpm/V.
        tolerance_pct: How far the voltage may be from it, which
            catches a probe ratio set wrong by 2 or more.
        settle_s: Time at speed before recording.
        record_s: Recording time.
        min_voltage_rate_hz: Minimum rate of the commissioning stream.
            The default is 900 Hz on the 1 kHz simulator. The BotWheel's
            40th harmonic at 200 rpm needs a rate above 4 kHz in the
            back-EMF run itself (decisions 007 and 025).
    """

    speed_rpm: float = param(
        30.0, label="Speed", unit="rpm", low=5.0, high=60.0
    )
    # 60 / (2 pi Kv), from the motor file's Kv (decision 030).
    ke_v_s_rad: float = param(
        1.0976,
        label="Expected back-EMF constant",
        unit="V·s/rad",
        low=0.001,
        high=10.0,
        decimals=4,
        motor=FromMotor("ke_v_s_rad"),
    )
    tolerance_pct: float = param(
        30.0, label="Voltage tolerance", unit="%", low=5.0, high=40.0
    )
    settle_s: float = param(
        2.0, label="Settling time", unit="s", low=0.5, high=10.0
    )
    record_s: float = param(
        2.0, label="Recording time", unit="s", low=0.5, high=10.0
    )
    min_voltage_rate_hz: float = param(
        MIN_RATE_HZ,
        label="Minimum voltage sample rate",
        unit="Hz",
        low=500.0,
        high=50_000.0,
        decimals=0,
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)


DEFAULT_DRIVEN = DrivenCheckSettings()
"""The driven check of decision 025."""


@dataclass(frozen=True)
class DrivenCheckData:
    """What the driven check read.

    Attributes:
        waited_s: How long the timed wait took on the clock.
        command_rad_s: The absorber's speed command.
        motor: The motor's drive's readings over the recording.
        absorber: The absorber's readings over the recording.
        angle: The shaft encoder's block.
        voltage: The voltage probe's block.
        drives_now_s: The clock immediately after the drive readings.
        angle_now_s: The clock immediately after the encoder block.
        voltage_now_s: The clock immediately after the voltage block.
    """

    waited_s: float
    command_rad_s: float
    motor: tuple[DriveState, ...]
    absorber: tuple[DriveState, ...]
    angle: AngleSeries
    voltage: VoltageSeries
    drives_now_s: float
    angle_now_s: float
    voltage_now_s: float


class DrivenRigCheck(
    TestWithSettings[DrivenCheckData, RigCheckResult, DrivenCheckSettings]
):
    """Check the driven rig's drives, encoder and voltage probe."""

    name = "rig_check_driven"
    title = "Rig check, driven"
    method = (
        "Absorber coupled, motor's drive off: times the clock, turns the"
        " shaft slowly forward and checks both drives and the shaft"
        " encoder agree on its speed and sign, and the voltage probe"
        " reads ke times speed (decision 025)"
    )
    configuration = Configuration.DRIVEN
    needs_voltage = True
    needs_encoder = True
    trace = "speed_rad_s"

    @classmethod
    def defaults(cls) -> DrivenCheckSettings:
        """Return the settings of decision 025's checks."""
        return DEFAULT_DRIVEN

    def absorber_safety_limits(
        self, limits: SafetyLimits, motor: MotorValues | None = None
    ) -> SafetyLimits:
        """Cap the shaft's speed: the motor's drive is off."""
        return replace(
            limits,
            max_speed_rad_s=min(limits.max_speed_rad_s, SPEED_CAP_RAD_S),
        )

    def execute(self, rig: Rig, events: EventSink) -> DrivenCheckData:
        """Time the clock, then turn the shaft forward and read it."""
        if rig.absorber is None or rig.encoder is None or rig.voltage is None:
            raise ValueError("The driven check needs every driven device.")
        s = self.settings
        clock = rig.clock
        start_s = clock.now_s()
        clock.wait(WAIT_S)
        waited_s = clock.now_s() - start_s
        events.emit(clock_check(waited_s))
        absorber = AbsorberSpeed(rig.absorber, rig, STATE_PERIOD_S, events)
        absorber.drive.enable()
        command = rpm(s.speed_rpm)
        settling = absorber.ramp_to(command) + absorber.hold(s.settle_s)
        events.emit(Progress(1, 2, "At speed"))
        motor, absorbed = absorber.hold_both(s.record_s)
        drives_now_s = clock.now_s()
        angle = rig.encoder.read_block(s.record_s)
        angle_now_s = clock.now_s()
        voltage = rig.voltage.read_block(s.record_s)
        voltage_now_s = clock.now_s()
        events.emit(AngleSamples(angle))
        events.emit(VoltageSamples(voltage))
        events.emit(DriveStates((*settling, *motor)))
        events.emit(DriveStates(tuple(absorber.ramp_to(0.0))))
        events.emit(Progress(2, 2, "Stopped"))
        data = DrivenCheckData(
            waited_s,
            command,
            tuple(motor),
            tuple(absorbed),
            angle,
            voltage,
            drives_now_s,
            angle_now_s,
            voltage_now_s,
        )

        for check in self.analyze(data).checks[1:]:
            events.emit(check)
        return data

    def analyze(self, data: DrivenCheckData) -> RigCheckResult:
        """Compare each measurement with what the tests assume."""
        s = self.settings
        speed = mean_of(data.absorber, "speed_rad_s")
        t_s, angle_rad = data.angle.t_s, data.angle.angle_rad
        encoder_rad_s = (
            ratio(float(angle_rad[-1] - angle_rad[0]), float(t_s[-1] - t_s[0]))
            if t_s.size > 1
            else math.nan
        )
        volts = data.voltage.voltage_v - np.mean(data.voltage.voltage_v)
        amplitude_v = math.sqrt(2.0) * float(np.sqrt(np.mean(volts**2)))
        checks = self._rows(
            clock_check(data.waited_s),
            reading_lag_check(
                "Motor's drive", "drive", data.motor[-1], data.drives_now_s
            ),
            reading_lag_check(
                "Absorber's drive",
                "absorber",
                data.absorber[-1],
                data.drives_now_s,
            ),
            speed,
            data.command_rad_s,
            mean_of(data.motor, "speed_rad_s"),
            encoder_rad_s,
            amplitude_v,
            timing_checks(
                "Shaft encoder", "encoder", t_s, s.record_s, data.angle_now_s
            ),
            timing_checks(
                "Voltage probe",
                "voltage",
                data.voltage.t_s,
                s.record_s,
                data.voltage_now_s,
                s.min_voltage_rate_hz,
            ),
        )
        return RigCheckResult(tuple(checks))

    def saved_checks(self, values: dict[str, float]) -> list[Check]:
        """Restore the measured rows using the saved speed and bands."""
        s = self.settings
        return self._rows(
            clock_check(values["clock_wait_s"]),
            lag_row("Motor's drive", "drive", values["drive_lag_s"]),
            lag_row("Absorber's drive", "absorber", values["absorber_lag_s"]),
            values["absorber_speed_rad_s"],
            rpm(s.speed_rpm),
            values["motor_speed_rad_s"],
            values["encoder_speed_rad_s"],
            values["voltage_amplitude_v"],
            saved_timing("Shaft encoder", "encoder", values, s.record_s),
            saved_timing(
                "Voltage probe",
                "voltage",
                values,
                s.record_s,
                s.min_voltage_rate_hz,
            ),
        )

    def _rows(
        self,
        clock: Check,
        drive: Check,
        absorber: Check,
        speed: float,
        command: float,
        motor_speed: float,
        encoder_rad_s: float,
        amplitude_v: float,
        encoder_timing: list[Check],
        voltage_timing: list[Check],
    ) -> list[Check]:
        s = self.settings
        return [
            clock,
            drive,
            absorber,
            within(
                "absorber_speed_rad_s",
                "Absorber's speed against its command",
                speed,
                command,
                FOLLOW_BAND,
                "rad/s",
            ),
            within(
                "motor_speed_rad_s",
                "Motor's drive's speed against the absorber's",
                motor_speed,
                speed,
                FOLLOW_BAND,
                "rad/s",
            ),
            within(
                "encoder_speed_rad_s",
                "Shaft encoder's speed against the absorber's",
                encoder_rad_s,
                speed,
                FOLLOW_BAND,
                "rad/s",
            ),
            *encoder_timing,
            within(
                "voltage_amplitude_v",
                "Voltage's amplitude against ke times speed",
                amplitude_v,
                s.ke_v_s_rad * abs(speed),
                s.tolerance_pct / 100.0,
                "V",
            ),
            *voltage_timing,
        ]

    def summary(self, result: RigCheckResult) -> dict[str, float]:
        """Return every measurement, and how many checks failed."""
        return summary_of(result)

    def headline(self, result: RigCheckResult) -> str:
        """Say whether every check passed, and name any that failed."""
        return headline_of(result)

    def passed(self, result: RigCheckResult) -> bool:
        """Return whether every check passed."""
        return not result.failed

    def plot(self, result: RigCheckResult, path: Path) -> None:
        """Save the checks, passed and failed."""
        plot_checks(result, path, self.title)
