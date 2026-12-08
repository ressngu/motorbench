"""Software-in-the-loop test: the efficiency map and envelope.

The absorber holds each speed while the simulated BotWheel's drive
steps its current, at the test's defaults (decision 020). The test
sees only the cradle's samples and the drive's readings, so this
checks the whole chain against closed forms written here, apart from
the simulator (Lecture 17, slides 16 to 18).

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from pathlib import Path

import pytest
from scipy.optimize import brentq

from motorbench.datasheet import BOTWHEEL_PUBLISHED, write_datasheet
from motorbench.driven import rpm
from motorbench.efficiency_map import (
    EfficiencyMapResult,
    EfficiencyMapTest,
    MapPoint,
)
from motorbench.procedure import Configuration
from motorbench.run_folder import record_run
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import (
    BOTWHEEL,
    COPPER_COEFF_PER_K,
    RESISTANCE_REF_C,
    SimBench,
)

V_MAX = 0.78 * 36.0 / math.sqrt(3.0)
"""The S1's 78% modulation depth on a 36 V bus, as a phase amplitude."""


def resistance_ohm(temp_c: float) -> float:
    """The BotWheel's phase resistance at a winding temperature."""
    return BOTWHEEL.phase_resistance_ohm * (
        1.0 + COPPER_COEFF_PER_K * (temp_c - RESISTANCE_REF_C)
    )


def most_current_a(speed_rad_s: float, temp_c: float) -> float:
    """The driving current whose voltage reaches V_MAX at this speed.

    With i_d = 0: (R i + Kt w / 1.5)^2 + (p w L i)^2 = V_MAX^2.
    """
    r = resistance_ohm(temp_c)
    e = BOTWHEEL.kt_nm_a * speed_rad_s / 1.5
    x = BOTWHEEL.pole_pairs * speed_rad_s * BOTWHEEL.phase_inductance_h
    a, b, c = r * r + x * x, 2.0 * r * e, e * e - V_MAX * V_MAX
    return (-b + math.sqrt(b * b - 4.0 * a * c)) / (2.0 * a)


def friction_nm(speed_rad_s: float) -> float:
    """The BotWheel's friction while turning forward."""
    return (
        BOTWHEEL.coulomb_friction_nm
        + BOTWHEEL.viscous_friction_nm_s_rad * speed_rad_s
    )


def efficiency(p: MapPoint) -> float:
    """Shaft power over the drive's bus power, which loses nothing.

    (Kt i - friction) w over Kt i w plus the copper loss, 1.5 i^2 R.
    """
    out = (BOTWHEEL.kt_nm_a * p.iq_a - friction_nm(p.speed_rad_s)) * (
        p.speed_rad_s
    )
    copper = 1.5 * p.iq_a**2 * resistance_ohm(p.temp_c)
    return out / (BOTWHEEL.kt_nm_a * p.iq_a * p.speed_rad_s + copper)


@pytest.fixture(scope="module")
def mapped(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[EfficiencyMapResult, Path]:
    """The default map, recorded with the safety layer, and its root."""
    root = tmp_path_factory.mktemp("runs")
    bench = SimBench(configuration=Configuration.LOADED, seed=1)
    result, _ = record_run(
        EfficiencyMapTest(),
        bench.rig(),
        root,
        rig_info=bench.describe(),
        limits=BOTWHEEL_LIMITS,
        absorber_limits=ABSORBER_LIMITS,
    )
    return result, root


def test_every_points_efficiency_is_the_closed_forms(
    mapped: tuple[EfficiencyMapResult, Path],
) -> None:
    # Within 1%: cogging and noise ripple the speed and the torque.
    result, _ = mapped
    assert len(result.points) == 72
    for p in result.points:
        assert p.efficiency == pytest.approx(efficiency(p), rel=0.01)


def test_the_envelope_is_the_voltage_limit(
    mapped: tuple[EfficiencyMapResult, Path],
) -> None:
    # Up to 160 rpm the drive reaches the top 6 A; above, the voltage
    # holds it down, within 1% of the closed form (the drive sets its
    # limit from the speed a step before).
    result, _ = mapped
    held = [p for p in result.envelope if p.saturated]
    assert [round(p.command_rad_s / rpm(1.0)) for p in held] == [
        180,
        200,
        220,
        240,
    ]
    for p in held:
        expected = most_current_a(p.speed_rad_s, p.temp_c)
        assert p.iq_a == pytest.approx(expected, rel=0.01)


def test_the_nominal_point_is_where_5_a_meets_the_voltage_limit(
    mapped: tuple[EfficiencyMapResult, Path],
) -> None:
    # About 181 rpm at the run's last temperature; the line between
    # the envelope's speeds finds it within 0.5%.
    result, _ = mapped
    temp_c = result.points[-1].temp_c
    nominal = brentq(
        lambda w: most_current_a(w, temp_c) - 5.0, rpm(100.0), 25.0
    )
    assert result.nominal_speed_rad_s == pytest.approx(nominal, rel=0.005)
    torque = 5.0 * BOTWHEEL.kt_nm_a - friction_nm(nominal)
    assert result.nominal_torque_nm == pytest.approx(torque, rel=0.005)


def test_the_map_reaches_the_datasheet(
    mapped: tuple[EfficiencyMapResult, Path],
) -> None:
    _, root = mapped
    sheet = write_datasheet(root, BOTWHEEL_PUBLISHED).read_text("utf-8")
    # Decision 028: every row names the bus the map held for.
    assert "| Bus voltage over the efficiency map, mean | 36" in sheet
    assert (
        "| Nominal speed at 36.0 V (continuous current at the voltage limit) |"
    ) in sheet
    assert "| Peak efficiency, motor and drive at 36.0 V (" in sheet
