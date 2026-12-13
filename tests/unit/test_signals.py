"""Unit tests for the signal log and the traced devices (decision 033).

A traced device must pass every call on unchanged, so a run's results
are the same with the Signals view as without it, and the log must give
as text what each device was sent and what it returned.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
import re
from dataclasses import fields

import numpy as np

from motorbench.interfaces import (
    AngleSeries,
    CurrentProbe,
    CurrentSeries,
    DriveState,
    HangMasses,
    InterlockState,
    Operator,
    OperatorStep,
    PhaseMeasurement,
    TorqueSeries,
)
from motorbench.loop_response import SpeedLoopTest
from motorbench.procedure import Configuration, Rig
from motorbench.rig_check import DrivenRigCheck, LockedRigCheck
from motorbench.signals import (
    DEVICES,
    NOTHING_YET,
    SignalLog,
    TracedCurrentProbe,
    TracedOperator,
    command_text,
    reading_text,
)
from motorbench.sim import SimBench


def test_every_device_is_a_device_field_of_the_rig() -> None:
    devices = {f.name for f in fields(Rig)} - {
        "clock",
        "configuration",
        "cradle_resolution_nm",
        "absorber_kt_nm_a",
        "absorber_max_load_nm",
    }
    assert [d.key for d in DEVICES] == [
        "drive",
        "absorber",
        "torque",
        "encoder",
        "interlocks",
        "voltage",
        "current_probe",
        "operator",
    ]
    assert {d.key for d in DEVICES} == devices


def test_a_traced_rig_gives_the_same_results() -> None:
    # The wrappers only record each call, so a rig check measures
    # exactly the same through them, locked and driven.
    for check, configuration in (
        (LockedRigCheck(), Configuration.LOCKED),
        (DrivenRigCheck(), Configuration.DRIVEN),
    ):
        plain = check.run(SimBench(configuration=configuration, seed=1).rig())
        log = SignalLog("simulator")
        traced = check.run(
            log.traced(SimBench(configuration=configuration, seed=1).rig())
        )
        assert [c.measured for c in traced.checks] == [
            c.measured for c in plain.checks
        ]


def test_the_log_counts_what_each_device_was_sent_and_sent_back() -> None:
    log = SignalLog("simulator")
    LockedRigCheck().run(log.traced(SimBench().rig()))
    rows = log.snapshot()
    assert [row.device for row in rows] == list(DEVICES)
    signals = {row.device.key: row for row in rows}
    drive, cradle = signals["drive"], signals["torque"]
    assert drive.in_use
    assert drive.sent_count > 0
    assert drive.received_count > 0
    assert drive.sent == "Disable"  # the test ends by disabling it
    assert drive.received.endswith("°C")
    assert cradle.sent == "Tare"
    assert re.fullmatch(
        r"[\d,]+ samples, last -?\d+\.\d{4} N·m", cradle.received
    )
    # A locked rig has no absorber, so nothing reaches it.
    absorber = signals["absorber"]
    assert not absorber.in_use
    assert (absorber.sent, absorber.received) == (NOTHING_YET, NOTHING_YET)
    assert absorber.sent_count == absorber.received_count == 0


def test_a_driven_rig_traces_the_absorber_encoder_and_probe() -> None:
    log = SignalLog("simulator")
    DrivenRigCheck().run(
        log.traced(SimBench(configuration=Configuration.DRIVEN).rig())
    )
    signals = {row.device.key: row for row in log.snapshot()}
    assert signals["absorber"].sent == "Disable"
    assert signals["absorber"].sent_count > 2  # enable, speeds, disable
    for key in ("encoder", "voltage"):
        assert signals[key].in_use
        assert signals[key].received_count > 0
        assert signals[key].sent == NOTHING_YET  # only read


def test_commands_are_given_in_the_live_readings_units() -> None:
    assert command_text("set_current", 1.5) == "Hold 1.500 A"
    assert command_text("set_velocity", 2.0 * math.pi) == "Hold 60.0 rpm"
    assert command_text("set_position", math.pi) == "Go to 180.00°"
    assert command_text("measure_phase", 2.5) == "Measure R and L at 2.50 A"
    assert command_text("enable", None) == "Enable"
    step = HangMasses(mass_kg=2.0, arm_m=0.15)
    assert command_text("carry_out", step) == step.instruction


def test_readings_are_given_as_text() -> None:
    state = DriveState(
        t_s=1.0,
        iq_a=1.25,
        speed_rad_s=2.0 * math.pi,
        angle_rad=0.0,
        vbus_v=36.0,
        temp_c=31.2,
        ibus_a=0.5,
    )
    assert reading_text(state) == "1.250 A, 60.0 rpm, 36.0 V, 31.2 °C"
    empty = TorqueSeries(np.array([]), np.array([]))
    assert reading_text(empty) == "No samples"
    angles = AngleSeries(np.array([0.0, 0.001]), np.array([0.0, math.pi]))
    assert reading_text(angles) == "2 samples, last 180.0000°"
    measured = PhaseMeasurement(resistance_ohm=0.8, inductance_h=0.0017)
    assert reading_text(measured) == "R 0.8000 Ω, L 1.700 mH"
    switches = InterlockState(
        e_stop_released=True, guard_closed=False, shaft_locked=True
    )
    assert reading_text(switches) == "E-stop out, guard open, lock in"
    assert reading_text(None) == "Continue pressed"
    many = TorqueSeries(np.zeros(1500), np.full(1500, 0.25))
    assert reading_text(many) == "1,500 samples, last 0.2500 N·m"


class Hands(Operator):
    def __init__(self) -> None:
        self.steps: list[OperatorStep] = []

    def carry_out(self, step: OperatorStep) -> None:
        self.steps.append(step)


def test_an_operator_step_is_recorded_when_asked_and_completed() -> None:
    log = SignalLog()
    hands = Hands()
    operator = TracedOperator(hands, log, "operator")
    step = HangMasses(mass_kg=1.0, arm_m=-0.15)
    operator.carry_out(step)
    assert hands.steps == [step]  # passed on
    row = {r.device.key: r for r in log.snapshot()}["operator"]
    assert row.sent == step.instruction
    assert row.received == "Continue pressed"
    assert (row.sent_count, row.received_count) == (1, 1)


def test_the_log_starts_empty_for_every_device() -> None:
    rows = SignalLog().snapshot()
    assert all(not row.in_use for row in rows)
    assert all(row.sent == row.received == NOTHING_YET for row in rows)


class OneBlockProbe(CurrentProbe):
    """A current probe that gives the same two samples every time."""

    def read_block(self, duration_s: float) -> CurrentSeries:
        """Return 0.5 A then 1.25 A."""
        return CurrentSeries(np.array([0.0, 0.001]), np.array([0.5, 1.25]))


def test_a_traced_current_probe_passes_its_block_on_and_notes_it() -> None:
    # Audit F90: the current step's probe is traced like every other
    # device, and its block is described by its size and last value.
    log = SignalLog("simulator")
    probe = TracedCurrentProbe(OneBlockProbe(), log, "current_probe")
    block = probe.read_block(0.002)
    assert block.current_a.tolist() == [0.5, 1.25]
    row = {r.device.key: r for r in log.snapshot()}["current_probe"]
    assert row.received == "2 samples, last 1.2500 A"
    assert row.received_count == 1
    assert reading_text(block) == "2 samples, last 1.2500 A"


def test_a_device_the_test_does_not_use_is_not_in_use() -> None:
    # Audit F87: the simulated bench has every device, so without the
    # procedure every board was drawn in use; the speed loop uses only
    # the drive and the interlocks.
    log = SignalLog("simulator")
    log.traced(
        SimBench(configuration=Configuration.FREE).rig(), SpeedLoopTest()
    )
    in_use = {row.device.key for row in log.snapshot() if row.in_use}
    assert in_use == {"drive", "interlocks"}
    log.traced(
        SimBench(configuration=Configuration.DRIVEN).rig(), DrivenRigCheck()
    )
    in_use = {row.device.key for row in log.snapshot() if row.in_use}
    assert in_use == {"drive", "absorber", "encoder", "voltage", "interlocks"}
