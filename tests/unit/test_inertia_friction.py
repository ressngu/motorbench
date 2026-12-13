"""Unit tests for the inertia and friction test.

The friction fit and the inertia are checked against readings made
from known values; the protocol, on a short run of the simulator.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity;
reviewed and edited by me.
"""

import math
from collections import Counter

import numpy as np
import pytest

from motorbench.driven import rpm
from motorbench.events import DriveStates, ListSink, Progress, TrialRow
from motorbench.inertia_friction import (
    POINTS,
    SPEEDS_RPM,
    InertiaFrictionRun,
    InertiaFrictionSettings,
    InertiaFrictionTest,
    analyze_inertia_friction,
    fit_friction,
    inertia_at,
    steady_point,
)
from motorbench.interfaces import DriveState
from motorbench.intervals import t95
from motorbench.procedure import Configuration
from motorbench.sim import SimBench
from motorbench.sweep import PERIODS, SETTLE_PERIODS, Record

KT = 0.9
J, B, TC = 0.004, 0.0025, 0.06
"""Known torque constant, inertia, viscous and Coulomb friction."""


def record(t_s: np.ndarray, speed: np.ndarray, current: np.ndarray) -> Record:
    """A record whose readings have these speeds and currents."""
    states = tuple(
        DriveState(float(t), float(i), float(w), 0.0, 36.0, 25.0, 0.0)
        for t, w, i in zip(t_s, speed, current, strict=True)
    )
    return Record(t_s, speed, states)


def steady(speed: float, rng: np.random.Generator) -> Record:
    """Five seconds at one speed, with friction's current plus noise."""
    t_s = np.arange(0.0, 5.0, 0.01)
    current = (TC * math.copysign(1.0, speed) + B * speed) / KT
    return record(
        t_s,
        np.full(t_s.size, speed),
        current + rng.normal(0.0, 0.01, t_s.size),
    )


def sweep_record(
    frequency_hz: float, noise_a: float = 0.0, seed: int = 0
) -> Record:
    """A speed sine about 10 rad/s, and the current the rotor needs.

    Torque = J dw/dt + b w + Tc, so the current leads the speed's sine
    by the inertia's share. Each seed draws its own noise.
    """
    w = 2.0 * math.pi * frequency_hz
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / frequency_hz, 0.001)
    speed = 10.0 + 5.0 * np.sin(w * t_s)
    torque = J * 5.0 * w * np.cos(w * t_s) + B * speed + TC
    noise = np.random.default_rng(seed).normal(0.0, noise_a, t_s.size)
    return record(t_s, speed, torque / KT + noise)


# Friction


def test_the_steady_point_averages_the_recorded_time() -> None:
    speed, torque = steady_point(steady(5.0, np.random.default_rng(0)), KT)
    assert speed == 5.0
    assert torque == pytest.approx(TC + B * 5.0, abs=0.002)


def test_the_fit_recovers_known_friction() -> None:
    rng = np.random.default_rng(1)
    speeds = np.array([rpm(v) * s for v in SPEEDS_RPM for s in (1, -1)])
    torque = TC * np.sign(speeds) + B * speeds + rng.normal(0, 0.002, 16)
    coulomb, coulomb_ci, viscous, viscous_ci, r2 = fit_friction(speeds, torque)
    assert coulomb == pytest.approx(TC, abs=coulomb_ci)
    assert viscous == pytest.approx(B, abs=viscous_ci)
    assert 0.0 < coulomb_ci < 0.005
    assert r2 > 0.99


def test_the_intervals_are_the_right_size() -> None:
    # Over 200 noise draws, about 95% of the intervals hold the truth.
    rng = np.random.default_rng(2)
    speeds = np.array([rpm(v) * s for v in SPEEDS_RPM for s in (1, -1)])
    held = 0
    for _ in range(200):
        noise = rng.normal(0.0, 0.002, speeds.size)
        coulomb, coulomb_ci, *_ = fit_friction(
            speeds, TC * np.sign(speeds) + B * speeds + noise
        )
        held += abs(coulomb - TC) <= coulomb_ci
    assert 0.9 <= held / 200 <= 0.99


# Inertia


@pytest.mark.parametrize("frequency_hz", [1.0, 5.0, 20.0])
def test_the_inertia_is_torque_over_speed_leading_by_90_degrees(
    frequency_hz: float,
) -> None:
    # Coulomb and viscous friction add only in phase with the speed.
    assert inertia_at(sweep_record(frequency_hz), frequency_hz, KT) == (
        pytest.approx(J, rel=1e-6)
    )


def test_a_poor_fit_gives_no_inertia() -> None:
    assert math.isnan(inertia_at(sweep_record(5.0, noise_a=1.0), 5.0, KT))


def test_a_stuck_shaft_gives_no_inertia() -> None:
    # Audit F58: zero speed returns NaN instead of ZeroDivisionError.
    frequency_hz = 5.0
    t_s = np.arange(0.0, (SETTLE_PERIODS + PERIODS) / frequency_hz, 0.001)
    current = np.sin(2.0 * math.pi * frequency_hz * t_s)
    stuck = record(t_s, np.zeros(t_s.size), current)
    assert math.isnan(inertia_at(stuck, frequency_hz, KT))


def run_of(noise_a: float) -> InertiaFrictionRun:
    """Steady speeds both ways and two sweeps, from known values.

    The sweeps draw different noise, so they are two trials, not one
    twice (audit F89).
    """
    rng = np.random.default_rng(3)
    speeds = [rpm(v) * s for v in SPEEDS_RPM for s in (1, -1)]
    frequencies = (2.0, 8.0)
    sweeps = tuple(
        tuple(sweep_record(f, noise_a, seed) for f in frequencies)
        for seed in (0, 1)
    )
    return InertiaFrictionRun(
        steady=tuple(steady(v, rng) for v in speeds),
        sweeps=sweeps,
        frequencies_hz=frequencies,
        kt_nm_a=KT,
    )


def test_the_analysis_recovers_the_values() -> None:
    result = analyze_inertia_friction(run_of(0.0))
    assert result.inertia_kg_m2 == pytest.approx(J, rel=1e-6)
    assert result.coulomb_nm == pytest.approx(TC, abs=0.001)
    assert result.viscous_nm_s_rad == pytest.approx(B, rel=0.02)


def test_no_good_fit_at_all_is_an_error() -> None:
    with pytest.raises(ValueError, match="No frequency fitted"):
        analyze_inertia_friction(run_of(1.0))


# The test


def test_the_speeds_run_in_a_seeded_random_order() -> None:
    order = InertiaFrictionTest().plan()
    assert len(order) == 2 * len(SPEEDS_RPM) * 3
    assert set(Counter(order).values()) == {3}  # each speed 3 times
    assert order != sorted(order)
    assert order == InertiaFrictionTest().plan()  # the same seed
    other = InertiaFrictionTest(InertiaFrictionSettings(seed=1)).plan()
    assert order != other


def test_settings_follow_decision_13() -> None:
    names = [row.name for row in InertiaFrictionTest.params()]
    assert names == ["kt_nm_a", "trials", "seed"]
    assert InertiaFrictionTest().settings_dict()["kt_nm_a"] == 0.951
    with pytest.raises(ValueError, match="Trials"):
        InertiaFrictionTest.from_params({"trials": 1})


def test_a_short_run_holds_each_speed_then_sweeps() -> None:
    test = InertiaFrictionTest(InertiaFrictionSettings(trials=2))
    events = ListSink()
    run = test.execute(
        SimBench(configuration=Configuration.FREE).rig(), events
    )
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert len(rows) == 32  # 16 speeds, twice
    assert [r["command_rad_s"] for r in rows] == test.plan()
    for row in rows:
        assert row["speed_rad_s"] == pytest.approx(
            row["command_rad_s"], rel=0.01
        )
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.done for p in progress] == list(range(1, 32 + 2 * POINTS + 1))
    assert {p.unit for p in progress} == {"points"}
    assert len(run.sweeps) == 2
    last = [e for e in events.events if isinstance(e, DriveStates)][-1]
    assert abs(last.states[-1].speed_rad_s) < 0.05  # back at rest


def test_its_datasheet_lines_and_headline() -> None:
    test = InertiaFrictionTest()
    result = analyze_inertia_friction(run_of(0.0))
    summary = test.summary(result)
    rows = {row.key: row for row in test.datasheet_rows(summary)}
    assert list(rows) == [
        "inertia_kg_m2",
        "coulomb_friction_nm",
        "viscous_friction_nm_s_rad",
    ]
    assert rows["inertia_kg_m2"].unit == "kg·m²"
    assert summary["frequencies_used"] == 2.0
    assert test.headline(result).startswith(
        "J = 0.00400000 ± < 0.000000005 kg·m² (95%); Coulomb friction"
        " 0.06044 ± 0.00047 N·m"
    )


def test_the_inertias_interval_is_students_t_over_the_sweeps() -> None:
    # Audit F89: two sweeps with their own noise give two inertias, each
    # the mean over the frequencies, and the interval is Student's t for
    # 1 degree of freedom times their standard error.
    run = run_of(0.02)
    result = analyze_inertia_friction(run)
    each = [
        float(
            np.mean(
                [
                    inertia_at(record, f, KT)
                    for f, record in zip(
                        run.frequencies_hz, sweep, strict=True
                    )
                ]
            )
        )
        for sweep in run.sweeps
    ]
    assert each[0] != each[1]
    half = t95(1) * float(np.std(each, ddof=1)) / math.sqrt(2.0)
    assert result.inertia_kg_m2 == pytest.approx(np.mean(each))
    assert result.inertia_ci95_kg_m2 == pytest.approx(half)
