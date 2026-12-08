"""Unit tests for the efficiency map and envelope (decision 020).

The analysis is checked against points made from known values; the
protocol, on a short run of the simulator.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from motorbench.driven import rpm
from motorbench.efficiency_map import (
    EfficiencyMapRun,
    EfficiencyMapSettings,
    EfficiencyMapTest,
    MapPoint,
    analyze_map,
    measure_point,
)
from motorbench.events import (
    DriveStates,
    ListSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState, TorqueSeries
from motorbench.procedure import Configuration
from motorbench.sim import SimBench


def state(iq_a: float, speed_rad_s: float, ibus_a: float) -> DriveState:
    """A reading on a 36 V bus at 30 °C."""
    return DriveState(0.0, iq_a, speed_rad_s, 0.0, 36.0, 30.0, ibus_a)


def point(
    speed_rpm: float, command_a: float, iq_a: float, bus_v: float = 36.0
) -> MapPoint:
    """A point whose torque is 0.9 N*m per amp and input 100 W."""
    speed = rpm(speed_rpm)
    torque = 0.9 * iq_a
    return MapPoint(
        speed,
        command_a,
        speed,
        iq_a,
        torque,
        100.0,
        torque * speed,
        30.0,
        bus_v,
    )


def test_the_speeds_and_currents_follow_the_settings() -> None:
    settings = EfficiencyMapSettings()
    assert settings.speeds_rad_s() == pytest.approx(
        [rpm(v) for v in range(20, 241, 20)]
    )
    assert settings.currents_a() == pytest.approx([1, 2, 3, 4, 5, 6])
    odd = EfficiencyMapSettings(current_step_a=1.0, top_current_a=2.5)
    assert odd.currents_a() == pytest.approx([1.0, 2.0, 2.5])
    with pytest.raises(ValueError, match="highest speed"):
        EfficiencyMapSettings(low_speed_rpm=100.0, high_speed_rpm=50.0)


def test_a_point_is_output_over_input() -> None:
    # Hsieh et al. (2023), Eqs. 2 and 3: 36 V x 2.5 A in, 4 N*m x 5
    # rad/s out.
    states = [state(4.0, 4.9, 2.5), state(4.4, 5.1, 2.5)]
    torque = TorqueSeries(np.array([0.0, 0.001]), np.array([3.9, 4.1]))
    p = measure_point(5.0, 5.0, states, torque)
    assert (p.speed_rad_s, p.iq_a, p.torque_nm) == pytest.approx(
        (5.0, 4.2, 4.0)
    )
    assert p.input_w == pytest.approx(90.0)
    assert p.output_w == pytest.approx(20.0)
    assert p.efficiency == pytest.approx(20.0 / 90.0)
    assert p.saturated  # 4.2 A of the 5 A asked for
    assert p.row()["efficiency_pct"] == pytest.approx(2000.0 / 90.0)
    assert p.bus_v == 36.0  # the map holds for it (decision 028)
    assert math.isnan(replace(p, input_w=0.5).efficiency)  # too little


def test_the_nominal_speed_is_where_the_envelope_crosses_continuous() -> None:
    # At 160 rpm the drive reaches the top 6 A; at 200 rpm only 4 A, so
    # 5 A is halfway, at 180 rpm, with 0.9 N*m per amp.
    points = (
        point(160.0, 3.0, 3.0),
        point(160.0, 6.0, 6.0),
        point(200.0, 3.0, 3.0),
        point(200.0, 6.0, 4.0),
    )
    result = analyze_map(EfficiencyMapRun(points, 5.0))
    assert [p.iq_a for p in result.envelope] == [6.0, 4.0]
    assert result.nominal_speed_rad_s == pytest.approx(rpm(180.0))
    assert result.nominal_torque_nm == pytest.approx(4.5)
    assert result.peak == points[1]  # 5.4 N*m at 160 rpm: the most out
    summary = EfficiencyMapTest().summary(result)
    assert summary["nominal_speed_rpm"] == pytest.approx(180.0)
    assert summary["envelope_points"] == 1


def test_a_map_that_never_reaches_continuous_has_no_nominal_point() -> None:
    points = (point(100.0, 3.0, 3.0), point(200.0, 3.0, 2.0))
    result = analyze_map(EfficiencyMapRun(points, 5.0))
    assert math.isnan(result.nominal_speed_rad_s)
    test = EfficiencyMapTest()
    summary = test.summary(result)
    assert "nominal_speed_rpm" not in summary
    keys = [row.key for row in test.datasheet_rows(summary)]
    assert keys == ["map_bus_v", "peak_efficiency_pct"]
    assert test.headline(result).startswith(
        "On a 36.0 V bus, no nominal speed"
    )


def test_the_map_names_the_bus_it_holds_for() -> None:
    # Decision 028: the voltage is part of the result. The bus sagged
    # from 36.2 to 35.8 V over these points.
    points = (
        point(160.0, 6.0, 6.0, 36.2),
        point(200.0, 6.0, 4.0, 35.8),
    )
    test = EfficiencyMapTest()
    result = analyze_map(EfficiencyMapRun(points, 5.0))
    summary = test.summary(result)
    assert summary["bus_v"] == pytest.approx(36.0)
    assert summary["bus_range_v"] == pytest.approx(0.4)
    labels = {row.key: row.label for row in test.datasheet_rows(summary)}
    assert labels == {
        "map_bus_v": "Bus voltage over the efficiency map, mean",
        "nominal_speed_rpm": (
            "Nominal speed at 36.0 V (continuous current at the voltage limit)"
        ),
        "nominal_torque_nm": "Torque at the nominal speed at 36.0 V",
        "peak_efficiency_pct": (
            "Peak efficiency, motor and drive at 36.0 V (160 rpm, 5.40 N·m)"
        ),
    }
    assert test.headline(result).startswith(
        "On a 36.0 V bus, nominal speed 180 rpm at 4.50 N·m;"
    )


def test_its_datasheet_lines_carry_the_cradles_calibration() -> None:
    rows = EfficiencyMapTest.datasheet_rows(
        {
            "nominal_speed_rpm": 180.3,
            "nominal_torque_nm": 4.65,
            "peak_efficiency_pct": 84.7,
            "peak_efficiency_speed_rpm": 220.5,
            "peak_efficiency_torque_nm": 1.684,
        }
    )
    assert [(r.key, r.from_cradle) for r in rows] == [
        ("nominal_speed_rpm", False),
        ("nominal_torque_nm", True),
        ("peak_efficiency_pct", True),
    ]
    assert rows[2].label.endswith("(220 rpm, 1.68 N·m)")
    # A run from before decision 028 has no bus voltage to name.
    assert rows[0].label == (
        "Nominal speed (continuous current at the voltage limit)"
    )
    assert EfficiencyMapTest.calibrated_cradle


def test_a_short_run_ramps_each_current_at_each_speed() -> None:
    settings = EfficiencyMapSettings(
        low_speed_rpm=100.0,
        high_speed_rpm=120.0,
        current_step_a=3.0,
        top_current_a=6.0,
        settle_s=0.2,
        record_s=0.2,
        rest_s=0.0,
    )
    test = EfficiencyMapTest(settings)
    bench = SimBench(configuration=Configuration.LOADED)
    events = ListSink()
    run = test.execute(bench.rig(), events)
    assert [(p.command_rad_s, p.command_a) for p in run.points] == [
        (rpm(100.0), 3.0),
        (rpm(100.0), 6.0),
        (rpm(120.0), 3.0),
        (rpm(120.0), 6.0),
    ]
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert len(rows) == 4
    assert rows[1]["iq_a"] == pytest.approx(6.0, rel=0.01)
    blocks = [e for e in events.events if isinstance(e, TorqueSamples)]
    assert [len(b.series.t_s) for b in blocks] == [200] * 4
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert progress[-1].done == progress[-1].total == 4
    states = [
        s
        for e in events.events
        if isinstance(e, DriveStates)
        for s in e.states
    ]
    times = np.array([s.t_s for s in states])
    assert np.diff(times).max() == pytest.approx(0.01)  # read throughout
    iq = np.array([s.iq_a for s in states])
    assert np.abs(np.diff(iq)).max() < 0.2  # ramped, never stepped
    assert abs(states[-1].speed_rad_s) < 0.5  # back at rest


def test_it_needs_the_loaded_configuration() -> None:
    assert EfficiencyMapTest.configuration is Configuration.LOADED
    with pytest.raises(ValueError, match="needs the rig loaded"):
        EfficiencyMapTest().check_rig(SimBench().rig())
