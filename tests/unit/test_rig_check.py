"""Unit tests for the rig checks (decision 025).

Each check passes on the simulated bench. Each kind of fault the checks
are for is built here as a device, a clock or a cradle that gets one
thing wrong, and every one of the 24 checks has a fault of its own: the
check that should catch it fails, and only that check (audit item
TST-4).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import fields, replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.interfaces import (
    AngleSeries,
    Clock,
    DriveState,
    MotorDrive,
    PhaseMeasurement,
    ShaftEncoder,
    TorqueSensor,
    TorqueSeries,
    VoltageSensor,
    VoltageSeries,
)
from motorbench.procedure import Configuration, Rig
from motorbench.rig_check import (
    Check,
    DrivenCheckSettings,
    DrivenRigCheck,
    LockedRigCheck,
    RigCheckResult,
    timing_checks,
)
from motorbench.safety import ABSORBER_LIMITS
from motorbench.sim import DEFAULT_MEASUREMENT, SimBench


def late[S: (TorqueSeries, AngleSeries, VoltageSeries)](block: S) -> S:
    """The block stamped by a clock 0.2 s behind the run's."""
    return replace(block, t_s=block.t_s - 0.2)


def every_second[S: (TorqueSeries, AngleSeries, VoltageSeries)](
    block: S,
) -> S:
    """Every second sample: 500 Hz where the tests assume 1 kHz."""
    return replace(
        block, **{f.name: getattr(block, f.name)[::2] for f in fields(block)}
    )


def last_half[S: (TorqueSeries, AngleSeries, VoltageSeries)](block: S) -> S:
    """Half the block asked for, as from a buffer too short."""
    half = block.t_s.size // 2
    return replace(
        block, **{f.name: getattr(block, f.name)[half:] for f in fields(block)}
    )


def reversed_angle(block: AngleSeries) -> AngleSeries:
    """An encoder counting the other way."""
    return replace(block, angle_rad=-block.angle_rad)


def tenth_of_the_voltage(block: VoltageSeries) -> VoltageSeries:
    """A probe set to 1:1 where it is 10:1."""
    return replace(block, voltage_v=block.voltage_v / 10.0)


class AlteredCradle(TorqueSensor):
    """A cradle whose blocks are altered on their way to the check."""

    def __init__(
        self,
        inner: TorqueSensor,
        alter: Callable[[TorqueSeries], TorqueSeries] = lambda b: b,
    ) -> None:
        self.inner = inner
        self.alter = alter

    def tare(self) -> None:
        self.inner.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        return self.alter(self.inner.read_block(duration_s))


class UntaredCradle(AlteredCradle):
    """A cradle whose taring does nothing, 0.1 N·m off at rest."""

    def tare(self) -> None:
        pass

    def read_block(self, duration_s: float) -> TorqueSeries:
        block = self.inner.read_block(duration_s)
        return replace(block, torque_nm=block.torque_nm + 0.1)


class AlteredEncoder(ShaftEncoder):
    """A shaft encoder whose blocks are altered on their way."""

    def __init__(
        self, inner: ShaftEncoder, alter: Callable[[AngleSeries], AngleSeries]
    ) -> None:
        self.inner = inner
        self.alter = alter

    def read_block(self, duration_s: float) -> AngleSeries:
        return self.alter(self.inner.read_block(duration_s))


class AlteredProbe(VoltageSensor):
    """A voltage probe whose blocks are altered on their way."""

    def __init__(
        self,
        inner: VoltageSensor,
        alter: Callable[[VoltageSeries], VoltageSeries],
    ) -> None:
        self.inner = inner
        self.alter = alter

    def read_block(self, duration_s: float) -> VoltageSeries:
        return self.alter(self.inner.read_block(duration_s))


class PassedOnDrive(MotorDrive):
    """A drive that passes everything on to another."""

    def __init__(self, inner: MotorDrive) -> None:
        self.inner = inner

    def enable(self) -> None:
        self.inner.enable()

    def disable(self) -> None:
        self.inner.disable()

    def set_current(self, iq_a: float) -> None:
        self.inner.set_current(iq_a)

    def set_velocity(self, speed_rad_s: float) -> None:
        self.inner.set_velocity(speed_rad_s)

    def set_position(self, angle_rad: float) -> None:
        self.inner.set_position(angle_rad)

    def read_state(self) -> DriveState:
        return self.inner.read_state()

    def measure_phase(
        self,
        current_a: float,
        *,
        start_guard: AbstractContextManager[None] | None = None,
    ) -> PhaseMeasurement:
        return self.inner.measure_phase(current_a, start_guard=start_guard)


class LateDrive(PassedOnDrive):
    """A drive stamping its readings with a clock 0.2 s behind."""

    def read_state(self) -> DriveState:
        state = self.inner.read_state()
        return replace(state, t_s=state.t_s - 0.2)


class HalfCurrentDrive(PassedOnDrive):
    """A drive holding half the current it is asked for."""

    def set_current(self, iq_a: float) -> None:
        self.inner.set_current(iq_a / 2.0)


class TurnsDrive(PassedOnDrive):
    """A drive reporting its speed in turns a second, not rad/s."""

    def read_state(self) -> DriveState:
        state = self.inner.read_state()
        return replace(state, speed_rad_s=state.speed_rad_s / (2.0 * np.pi))


class SlowAbsorber(PassedOnDrive):
    """An absorber turning at 80% of the speed it is asked for."""

    def set_velocity(self, speed_rad_s: float) -> None:
        self.inner.set_velocity(0.8 * speed_rad_s)


class ZeroTempDrive(PassedOnDrive):
    """A drive reporting 0 °C, as when CAN Get_Temperature is off."""

    def read_state(self) -> DriveState:
        return replace(self.inner.read_state(), temp_c=0.0)


class OversleepingClock(Clock):
    """A clock whose waits run 20% long, as a busy computer's can."""

    def __init__(self, inner: Clock) -> None:
        super().__init__()
        self.inner = inner

    @property
    def real_time(self) -> bool:
        return self.inner.real_time

    def now_s(self) -> float:
        return self.inner.now_s()

    def wait(self, duration_s: float) -> None:
        self.inner.wait(1.2 * duration_s)


type Fault = Callable[[Rig], Rig]


def cradle(alter: Callable[[TorqueSeries], TorqueSeries]) -> Fault:
    """Return a fault that alters the cradle's blocks."""
    return lambda rig: replace(rig, torque=AlteredCradle(rig.torque, alter))


def encoder(alter: Callable[[AngleSeries], AngleSeries]) -> Fault:
    """Return a fault that alters the shaft encoder's blocks."""

    def fault(rig: Rig) -> Rig:
        assert rig.encoder is not None
        return replace(rig, encoder=AlteredEncoder(rig.encoder, alter))

    return fault


def probe(alter: Callable[[VoltageSeries], VoltageSeries]) -> Fault:
    """Return a fault that alters the voltage probe's blocks."""

    def fault(rig: Rig) -> Rig:
        assert rig.voltage is not None
        return replace(rig, voltage=AlteredProbe(rig.voltage, alter))

    return fault


def motor_drive(drive_type: type[PassedOnDrive]) -> Fault:
    """Return a fault that puts a faulty drive in the motor's place."""
    return lambda rig: replace(rig, drive=drive_type(rig.drive))


def absorber(drive_type: type[PassedOnDrive]) -> Fault:
    """Return a fault that puts a faulty drive in the absorber's."""

    def fault(rig: Rig) -> Rig:
        assert rig.absorber is not None
        return replace(rig, absorber=drive_type(rig.absorber))

    return fault


def oversleeping(rig: Rig) -> Rig:
    """Put a clock whose waits run long in the rig's."""
    return replace(rig, clock=OversleepingClock(rig.clock))


def locked_rig(torque_gain: float = 1.0) -> Rig:
    measurement = replace(DEFAULT_MEASUREMENT, torque_gain=torque_gain)
    return SimBench(seed=1, measurement=measurement).rig()


def driven_rig() -> Rig:
    return SimBench(configuration=Configuration.DRIVEN, seed=1).rig()


TORQUE_PER_AMP = {"torque_per_amp_pos_nm_a", "torque_per_amp_neg_nm_a"}

LOCKED_FAULTS: dict[str, tuple[Fault, set[str]]] = {
    "a clock whose waits run long": (oversleeping, {"clock_wait_s"}),
    "a drive on another clock": (motor_drive(LateDrive), {"drive_lag_s"}),
    "a drive with temperature off": (
        motor_drive(ZeroTempDrive),
        {"drive_temp_c"},
    ),
    "a cradle on another clock": (cradle(late), {"cradle_lag_s"}),
    "a cradle at 500 Hz": (cradle(every_second), {"cradle_rate_hz"}),
    "a cradle giving half its block": (
        cradle(last_half),
        {"cradle_span_s"},
    ),
    "a cradle never tared": (
        lambda rig: replace(rig, torque=UntaredCradle(rig.torque)),
        {"cradle_zero_nm"},
    ),
    "a drive holding half the current": (
        motor_drive(HalfCurrentDrive),
        {"drive_current_pos_a", "drive_current_neg_a"},
    ),
    # Load cells wired the other way, and the 150 mm arm entered as
    # 50 mm, which reads three times the torque.
    "a reversed cradle": (lambda _: locked_rig(-1.0), TORQUE_PER_AMP),
    "a cradle with the wrong arm": (lambda _: locked_rig(3.0), TORQUE_PER_AMP),
}
"""Each fault the locked check is for, and the checks it should fail."""

DRIVEN_FAULTS: dict[str, tuple[Fault, set[str]]] = {
    "a clock whose waits run long": (oversleeping, {"clock_wait_s"}),
    "a motor's drive on another clock": (
        motor_drive(LateDrive),
        {"drive_lag_s"},
    ),
    "an absorber on another clock": (
        absorber(LateDrive),
        {"absorber_lag_s"},
    ),
    "an absorber slower than asked": (
        absorber(SlowAbsorber),
        {"absorber_speed_rad_s"},
    ),
    "a motor's drive reading turns": (
        motor_drive(TurnsDrive),
        {"motor_speed_rad_s"},
    ),
    "a reversed encoder": (
        encoder(reversed_angle),
        {"encoder_speed_rad_s"},
    ),
    "an encoder on another clock": (encoder(late), {"encoder_lag_s"}),
    "an encoder at 500 Hz": (encoder(every_second), {"encoder_rate_hz"}),
    "an encoder giving half its block": (
        encoder(last_half),
        {"encoder_span_s"},
    ),
    "a probe ratio set wrong": (
        probe(tenth_of_the_voltage),
        {"voltage_amplitude_v"},
    ),
    "a probe on another clock": (probe(late), {"voltage_lag_s"}),
    "a probe at 500 Hz": (probe(every_second), {"voltage_rate_hz"}),
    "a probe giving half its block": (
        probe(last_half),
        {"voltage_span_s"},
    ),
}
"""Each fault the driven check is for, and the checks it should fail."""


def failed_keys(result: RigCheckResult) -> set[str]:
    return {check.key for check in result.failed}


def test_a_check_passes_only_within_its_band() -> None:
    check = Check("x", "Thing", 1.0, 0.9, 1.1, "A")
    assert check.passed
    assert check.describe() == "Thing: 1 A, expected 0.9 to 1.1 A"
    assert not replace(check, measured=1.2).passed
    assert not replace(check, measured=math.nan).passed
    open_band = Check("y", "Rate", 1000.0, 900.0, math.inf, "Hz")
    assert open_band.describe() == "Rate: 1000 Hz, expected at least 900 Hz"


def test_the_simulated_rig_passes_every_check() -> None:
    locked = LockedRigCheck()
    result = locked.run(locked_rig())
    assert result.failed == ()
    assert locked.headline(result) == "All 11 rig checks passed"
    assert locked.summary(result)["failed"] == 0.0
    assert locked.passed(result)
    driven = DrivenRigCheck()
    result = driven.run(driven_rig())
    assert result.failed == ()
    assert driven.headline(result) == "All 13 rig checks passed"


def test_a_reversed_cradle_fails_the_torque_sign() -> None:
    result = LockedRigCheck().run(locked_rig(torque_gain=-1.0))
    assert failed_keys(result) == {
        "torque_per_amp_pos_nm_a",
        "torque_per_amp_neg_nm_a",
    }
    headline = LockedRigCheck().headline(result)
    assert headline.startswith("2 of 11 rig checks failed: Cradle's torque")
    assert not LockedRigCheck().passed(result)  # the window shows it red


@pytest.mark.parametrize(
    ("fault", "fails"), LOCKED_FAULTS.values(), ids=list(LOCKED_FAULTS)
)
def test_each_fault_fails_its_locked_check(
    fault: Fault, fails: set[str]
) -> None:
    assert failed_keys(LockedRigCheck().run(fault(locked_rig()))) == fails


@pytest.mark.parametrize(
    ("fault", "fails"), DRIVEN_FAULTS.values(), ids=list(DRIVEN_FAULTS)
)
def test_each_fault_fails_its_driven_check(
    fault: Fault, fails: set[str]
) -> None:
    assert failed_keys(DrivenRigCheck().run(fault(driven_rig()))) == fails


def test_every_check_has_a_fault_of_its_own() -> None:
    for test, rig, faults in (
        (LockedRigCheck(), locked_rig(), LOCKED_FAULTS),
        (DrivenRigCheck(), driven_rig(), DRIVEN_FAULTS),
    ):
        checks = {check.key for check in test.run(rig).checks}
        caught = set().union(*(fails for _, fails in faults.values()))
        assert caught == checks


def test_the_driven_check_keeps_the_shaft_slow() -> None:
    limits = DrivenRigCheck().absorber_safety_limits(
        replace(ABSORBER_LIMITS, max_speed_rad_s=30.0)
    )
    assert limits.max_speed_rad_s == pytest.approx(7.0)
    # At 60 rpm, the fastest allowed setting, the shaft is under it.
    assert 60.0 * 2.0 * np.pi / 60.0 < limits.max_speed_rad_s


@pytest.mark.parametrize("check_type", [LockedRigCheck, DrivenRigCheck])
def test_each_check_is_plotted_and_summed_up(
    tmp_path: Path, check_type: type[LockedRigCheck | DrivenRigCheck]
) -> None:
    result = RigCheckResult(
        (
            Check("rate_hz", "Rate", 1000.0, 900.0, 1100.0, "Hz"),
            Check("lag_s", "Lag", 0.2, 0.0, 0.05, "s"),
        )
    )
    test = check_type()
    test.plot(result, tmp_path / "plot.png")
    assert (tmp_path / "plot.png").stat().st_size > 0
    summary = test.summary(result)
    assert summary["rate_hz"] == 1000.0
    assert "Lag" in test.headline(result)


class AdvancingDrive(PassedOnDrive):
    """Advances the clock inside read_state() for read latency."""

    def __init__(
        self, inner: MotorDrive, clock: Clock, latency_s: float
    ) -> None:
        super().__init__(inner)
        self.clock = clock
        self.latency_s = latency_s

    def read_state(self) -> DriveState:
        self.clock.wait(self.latency_s)
        return self.inner.read_state()


class AdvancingEncoder(ShaftEncoder):
    """Advances the clock inside read_block() for read latency."""

    def __init__(
        self, inner: ShaftEncoder, clock: Clock, latency_s: float
    ) -> None:
        self.inner = inner
        self.clock = clock
        self.latency_s = latency_s

    def read_block(self, duration_s: float) -> AngleSeries:
        self.clock.wait(self.latency_s)
        return self.inner.read_block(duration_s)


class AdvancingProbe(VoltageSensor):
    """Advances the clock inside read_block() for read latency."""

    def __init__(
        self, inner: VoltageSensor, clock: Clock, latency_s: float
    ) -> None:
        self.inner = inner
        self.clock = clock
        self.latency_s = latency_s

    def read_block(self, duration_s: float) -> VoltageSeries:
        self.clock.wait(self.latency_s)
        return self.inner.read_block(duration_s)


def test_device_read_latency_does_not_produce_negative_lags() -> None:
    # Audit F66: capture clock.now_s() after each device read so
    # real read latency never yields negative lag failures.
    l_rig = locked_rig()
    slow_locked = replace(
        l_rig, drive=AdvancingDrive(l_rig.drive, l_rig.clock, 0.002)
    )
    assert LockedRigCheck().run(slow_locked).failed == ()

    d_rig = driven_rig()
    assert d_rig.encoder is not None
    assert d_rig.voltage is not None
    slow_driven = replace(
        d_rig,
        encoder=AdvancingEncoder(d_rig.encoder, d_rig.clock, 0.002),
        voltage=AdvancingProbe(d_rig.voltage, d_rig.clock, 0.005),
    )
    assert DrivenRigCheck().run(slow_driven).failed == ()


def test_block_span_allows_five_percent_upper_slack() -> None:
    # Audit F66: 1,001 samples at 999.9 Hz span 1.0001 s for a 1.0 s
    # request and must pass within 0.95 to 1.05 s, while 1.06 s fails.
    t_s = np.arange(1001, dtype=np.float64) / 999.9
    checks = timing_checks("Cradle", "cradle", t_s, 1.0, float(t_s[-1]))
    assert all(c.passed for c in checks)
    too_long = np.linspace(0.0, 1.06, 1061)
    bad = timing_checks("Cradle", "cradle", too_long, 1.0, float(too_long[-1]))
    assert {c.key for c in bad if not c.passed} == {"cradle_span_s"}


def test_driven_check_enforces_configured_min_voltage_rate_hz() -> None:
    # Audit F86 (decision 025, note of 2026-12-12): hardware runs
    # enforce F3's 4 kHz voltage rate via min_voltage_rate_hz=3600.
    test = DrivenRigCheck(DrivenCheckSettings(min_voltage_rate_hz=3600.0))
    assert failed_keys(test.run(driven_rig())) == {"voltage_rate_hz"}
