"""Unit tests for the rig checks (decision 025).

Each check passes on the simulated bench, and each kind of fault the
checks are for is built here as a device that gets one thing wrong:
the check that should catch it fails, and the headline names it.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from motorbench.interfaces import (
    AngleSeries,
    ShaftEncoder,
    TorqueSensor,
    TorqueSeries,
    VoltageSensor,
    VoltageSeries,
)
from motorbench.procedure import Configuration, Rig
from motorbench.rig_check import (
    Check,
    DrivenRigCheck,
    LockedRigCheck,
    RigCheckResult,
)
from motorbench.safety import ABSORBER_LIMITS
from motorbench.sim import DEFAULT_MEASUREMENT, SimBench


class LateCradle(TorqueSensor):
    """A cradle stamping its samples with a clock 0.2 s behind."""

    def __init__(self, inner: TorqueSensor) -> None:
        self.inner = inner

    def tare(self) -> None:
        self.inner.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        block = self.inner.read_block(duration_s)
        return TorqueSeries(block.t_s - 0.2, block.torque_nm)


class SlowCradle(LateCradle):
    """A cradle that keeps every second sample: 500 Hz."""

    def read_block(self, duration_s: float) -> TorqueSeries:
        block = self.inner.read_block(duration_s)
        return TorqueSeries(block.t_s[::2], block.torque_nm[::2])


class ReversedEncoder(ShaftEncoder):
    """A shaft encoder counting the other way."""

    def __init__(self, inner: ShaftEncoder) -> None:
        self.inner = inner

    def read_block(self, duration_s: float) -> AngleSeries:
        block = self.inner.read_block(duration_s)
        return AngleSeries(block.t_s, -block.angle_rad)


class TenTimesProbe(VoltageSensor):
    """A voltage probe set to 1:1 where it is 10:1."""

    def __init__(self, inner: VoltageSensor) -> None:
        self.inner = inner

    def read_block(self, duration_s: float) -> VoltageSeries:
        block = self.inner.read_block(duration_s)
        return VoltageSeries(block.t_s, block.voltage_v / 10.0)


def locked_rig(torque_gain: float = 1.0) -> Rig:
    measurement = replace(DEFAULT_MEASUREMENT, torque_gain=torque_gain)
    return SimBench(seed=1, measurement=measurement).rig()


def driven_rig() -> Rig:
    return SimBench(configuration=Configuration.DRIVEN, seed=1).rig()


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
    assert locked.headline(result) == "All 10 rig checks passed"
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
    assert headline.startswith("2 of 10 rig checks failed: Cradle's torque")
    assert not LockedRigCheck().passed(result)  # the window shows it red


def test_a_cradle_off_by_a_wrong_arm_fails_its_scale() -> None:
    # The 150 mm arm entered as 50 mm reads three times the torque.
    result = LockedRigCheck().run(locked_rig(torque_gain=3.0))
    assert failed_keys(result) == {
        "torque_per_amp_pos_nm_a",
        "torque_per_amp_neg_nm_a",
    }


def test_a_cradle_on_another_clock_or_too_slow_is_caught() -> None:
    rig = locked_rig()
    late = LockedRigCheck().run(replace(rig, torque=LateCradle(rig.torque)))
    assert failed_keys(late) == {"cradle_lag_s"}
    rig = locked_rig()
    slow = LockedRigCheck().run(replace(rig, torque=SlowCradle(rig.torque)))
    assert failed_keys(slow) == {"cradle_rate_hz"}


def test_a_reversed_encoder_fails_the_speed_sign() -> None:
    rig = driven_rig()
    assert rig.encoder is not None
    result = DrivenRigCheck().run(
        replace(rig, encoder=ReversedEncoder(rig.encoder))
    )
    assert failed_keys(result) == {"encoder_speed_rad_s"}


def test_a_probe_ratio_set_wrong_fails_the_voltage() -> None:
    rig = driven_rig()
    assert rig.voltage is not None
    result = DrivenRigCheck().run(
        replace(rig, voltage=TenTimesProbe(rig.voltage))
    )
    assert failed_keys(result) == {"voltage_amplitude_v"}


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
