"""Unit tests for the efficiency map and envelope (decision 020).

The analysis is checked against points made from known values; the
protocol, on a short run of the simulator.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import matplotlib.figure as mpl_figure
import numpy as np
import pytest
from scipy import stats

from motorbench.driven import rpm
from motorbench.efficiency_map import (
    BLOCKS,
    EfficiencyMapRun,
    EfficiencyMapSettings,
    EfficiencyMapTest,
    MapBlock,
    MapPoint,
    analyze_map,
    map_grid,
    measure_point,
    nominal_point,
    plot_efficiency_map,
)
from motorbench.events import (
    DriveStates,
    ListSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState, TorqueSeries
from motorbench.intervals import t95
from motorbench.motors import BOTWHEEL as BOTWHEEL_MOTOR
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
    # At 160 rpm the drive reaches the top 6 A (unsaturated); at 200
    # and 220 rpm the voltage limit holds it to 4 and 3 A, crossing 5 A
    # at 180 rpm with 0.9 N*m per amp (decision 020, 2026-12-12).
    points = (
        point(160.0, 3.0, 3.0),
        point(160.0, 6.0, 6.0),
        point(200.0, 3.0, 3.0),
        point(200.0, 6.0, 4.0),
        point(220.0, 3.0, 3.0),
        point(220.0, 6.0, 3.0),
    )
    result = analyze_map(EfficiencyMapRun(points, 5.0))
    assert [p.iq_a for p in result.envelope] == [6.0, 4.0, 3.0]
    assert result.nominal_speed_rad_s == pytest.approx(rpm(180.0))
    assert result.nominal_torque_nm == pytest.approx(4.5)
    assert result.peak == points[1]  # 5.4 N*m at 160 rpm: the most out
    summary = EfficiencyMapTest().summary(result)
    assert summary["nominal_speed_rpm"] == pytest.approx(180.0)
    assert summary["envelope_points"] == 2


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
    # from 36.2 to 35.8 V over these two voltage-saturated points.
    points = (
        point(160.0, 7.0, 6.0, 36.2),
        point(200.0, 7.0, 4.0, 35.8),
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


def test_its_datasheet_lines_carry_their_saved_intervals() -> None:
    # Audit F24; a run from before it has none to carry.
    old = {
        "nominal_speed_rpm": 180.3,
        "nominal_torque_nm": 4.65,
        "peak_efficiency_pct": 84.7,
        "peak_efficiency_speed_rpm": 220.5,
        "peak_efficiency_torque_nm": 1.684,
    }
    new = old | {
        "nominal_speed_ci95_rpm": 0.024,
        "nominal_torque_ci95_nm": 0.0013,
        "peak_efficiency_ci95_pct": 0.23,
    }
    assert [r.u95 for r in EfficiencyMapTest.datasheet_rows(new)] == [
        0.024,
        0.0013,
        0.23,
    ]
    assert [r.u95 for r in EfficiencyMapTest.datasheet_rows(old)] == [
        None,
        None,
        None,
    ]


def test_each_points_efficiency_interval_comes_from_its_sub_windows() -> None:
    # Audit F24: readings within a hold are correlated in time, so the
    # interval comes from 5 contiguous sub-windows' means (GUM 4.2.7;
    # Flyvbjerg and Petersen 1989), with Student's t for 4 degrees of
    # freedom.
    ibus = [2.5, 2.5, 2.6, 2.6, 2.5, 2.5, 2.4, 2.4, 2.5, 2.5]
    states = [state(4.0, 5.0, i) for i in ibus]
    samples = np.array([4.0, 4.0, 4.1, 4.1, 3.9, 3.9, 4.0, 4.0, 4.05, 4.05])
    torque = TorqueSeries(np.linspace(0.0, 0.009, 10), samples)
    p = measure_point(5.0, 5.0, states, torque)
    assert len(p.blocks) == BLOCKS
    each = [
        t * 5.0 / (36.0 * i)
        for t, i in zip(samples[::2], ibus[::2], strict=True)
    ]
    half = t95(4) * float(np.std(each, ddof=1)) / math.sqrt(5)
    assert p.efficiency_ci95 == pytest.approx(half)
    assert p.row()["efficiency_ci95_pct"] == pytest.approx(100.0 * half)
    assert "blocks" not in p.row()
    # Too few readings to split give no interval.
    short = measure_point(5.0, 5.0, states[:2], torque)
    assert short.blocks == ()
    assert math.isnan(short.row()["efficiency_ci95_pct"])


def with_blocks(p: MapPoint, currents: list[float]) -> MapPoint:
    """The point with a sub-window at each current, 0.9 N*m per amp."""
    blocks = tuple(
        MapBlock(p.speed_rad_s, i, 0.9 * i, p.input_w) for i in currents
    )
    return replace(p, blocks=blocks)


def test_the_nominal_point_carries_its_sub_windows_spread() -> None:
    # Audit F24: the crossing is found again from each sub-window's
    # means. The 200 rpm point's current moves 0.01 A a sub-window; at
    # 180, 200 and 220 rpm the means lie on a line, so the straight
    # interpolation adds nothing and only the spread counts, with
    # Student's t for 4 degrees of freedom.
    moved = [4.48, 4.49, 4.5, 4.51, 4.52]
    edge = (
        with_blocks(point(160.0, 6.0, 6.0), [6.0] * 5),
        with_blocks(point(180.0, 6.0, 5.5), [5.5] * 5),
        with_blocks(point(200.0, 6.0, 4.5), moved),
        with_blocks(point(220.0, 6.0, 3.5), [3.5] * 5),
    )
    result = analyze_map(EfficiencyMapRun(edge, 5.0))
    assert result.nominal_speed_rad_s == pytest.approx(rpm(190.0))
    speeds = [rpm(180.0 + 20.0 * 0.5 / (5.5 - i)) for i in moved]
    torques = [0.9 * (5.5 + 0.5 / (5.5 - i) * (i - 5.5)) for i in moved]
    for found, each in (
        (result.nominal_speed_ci95_rad_s, speeds),
        (result.nominal_torque_ci95_nm, torques),
    ):
        spread = float(np.std(each, ddof=1)) / math.sqrt(5)
        assert found == pytest.approx(t95(4) * spread)
    summary = EfficiencyMapTest().summary(result)
    assert summary["nominal_speed_ci95_rpm"] == pytest.approx(
        result.nominal_speed_ci95_rad_s / rpm(1.0)
    )
    assert summary["nominal_torque_ci95_nm"] == pytest.approx(
        result.nominal_torque_ci95_nm
    )
    assert "peak_efficiency_ci95_pct" in summary


def test_a_curved_envelope_adds_its_interpolation_error() -> None:
    # Audit F24: with no spread, the interval is the gap between the
    # straight line's crossing and the parabola's through three
    # saturated points, the half-width of a rectangular distribution
    # (GUM 4.3.7) at k = 1.96.
    edge = tuple(
        with_blocks(point(speed, 6.0, iq), [iq] * 5)
        for speed, iq in ((180.0, 5.5), (200.0, 4.5), (220.0, 3.7))
    )
    result = analyze_map(EfficiencyMapRun(edge, 5.0))
    speeds = [p.speed_rad_s for p in edge]
    parabola = np.polyval(np.polyfit([5.5, 4.5, 3.7], speeds, 2), 5.0)
    gap = abs(float(parabola) - rpm(190.0))
    assert gap > 0.0
    assert result.nominal_speed_ci95_rad_s == pytest.approx(
        float(stats.norm.ppf(0.975)) * gap / math.sqrt(3.0)
    )
    # Without sub-windows there is no interval at all.
    bare = tuple(replace(p, blocks=()) for p in edge)
    assert math.isnan(
        analyze_map(EfficiencyMapRun(bare, 5.0)).nominal_speed_ci95_rad_s
    )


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


def test_nominal_speed_ignores_unsaturated_noise_at_equal_top() -> None:
    # Audit F69 (decision 020, 2026-12-12): when top_current_a equals
    # continuous_current_a, tiny noise around 5 A on unsaturated points
    # must not trigger a false low-speed crossing.
    noisy_unsat = (
        point(40.0, 5.0, 5.002),
        point(60.0, 5.0, 4.999),
        point(160.0, 5.0, 5.001),
        point(180.0, 5.0, 4.85),  # saturated (< 0.98 * 5 = 4.9)
        point(200.0, 5.0, 3.35),  # saturated
    )
    speed, torque = nominal_point(noisy_unsat, 5.0)
    assert speed / rpm(1.0) == pytest.approx(178.0, abs=0.1)
    assert torque == pytest.approx(0.9 * 5.0, abs=1e-6)

    # End-to-end on the simulator at top_current_a == continuous.
    settings = EfficiencyMapSettings(
        low_speed_rpm=40.0,
        high_speed_rpm=220.0,
        speed_step_rpm=20.0,
        current_step_a=5.0,
        top_current_a=5.0,
        continuous_current_a=5.0,
        settle_s=0.1,
        record_s=0.2,
        rest_s=0.0,
    )
    bench = SimBench(configuration=Configuration.LOADED, seed=1)
    result = EfficiencyMapTest(settings).run(bench.rig())
    assert result.nominal_speed_rad_s / rpm(1.0) == pytest.approx(
        180.0, abs=5.0
    )


def test_nominal_speed_has_no_command_clamping_bias_on_coarse_speed_grid() -> (
    None
):
    # Audit F69 (decision 020, 2026-12-12): an unsaturated
    # command-clamped point at 140 rpm (6 A) must not pull the nominal
    # crossing below the saturated line through 180-220 rpm.
    envelope = (
        point(140.0, 6.0, 6.0),  # unsaturated
        point(200.0, 6.0, 3.5),  # saturated
        # slope -1.5 A / 20 rpm -> 5 A at 180 rpm
        point(220.0, 6.0, 2.0),
    )
    speed, torque = nominal_point(envelope, 5.0)
    assert speed / rpm(1.0) == pytest.approx(180.0, rel=1e-6)
    assert torque == pytest.approx(4.5, rel=1e-6)


def test_nominal_speed_is_nan_when_extrapolation_is_invalid() -> None:
    # Audit F69 safeguard: backward extrapolation requires a strictly
    # falling saturated tail whose extrapolated speed lies between the
    # last unsaturated speed (if any) and sat[0].speed_rad_s.
    rising_tail = (
        point(160.0, 6.0, 6.0),
        point(180.0, 6.0, 4.0),
        point(200.0, 6.0, 4.2),
    )
    speed, torque = nominal_point(rising_tail, 5.0)
    assert math.isnan(speed)
    assert math.isnan(torque)

    past_unsat = (
        point(160.0, 6.0, 6.0),
        point(180.0, 6.0, 3.0),
        point(200.0, 6.0, 2.0),  # extrapolates to 140 rpm < 160 rpm
    )
    speed, torque = nominal_point(past_unsat, 5.0)
    assert math.isnan(speed)
    assert math.isnan(torque)


def test_nominal_torque_interpolates_linearly_without_low_current_pole() -> (
    None
):
    # Audit F69: linear torque interpolation removes the 1 / b.iq_a pole
    # near zero current (which biased torque by -48% here).
    a = MapPoint(
        rpm(160.0), 6.0, rpm(160.0), 5.5, 5.1, 100.0, 85.0, 30.0, 36.0
    )
    b = MapPoint(
        rpm(240.0), 6.0, rpm(240.0), 0.02, -0.08, 10.0, -2.0, 30.0, 36.0
    )
    _, torque = nominal_point((a, b), 5.0)
    share = (5.5 - 5.0) / (5.5 - 0.02)
    assert torque == pytest.approx(5.1 + share * (-0.08 - 5.1), rel=1e-6)


def test_plot_efficiency_map_keeps_contours_with_nan_efficiency_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F69: a high-speed column with input_w < MIN_INPUT_W (NaN
    # efficiency) must keep finite speed/torque values in map_grid()
    # so contourf still draws all valid cells.
    braking = MapPoint(
        rpm(260.0), 6.0, rpm(260.0), 0.1, -0.1, -20.0, -2.7, 30.0, 36.0
    )
    braking_low = MapPoint(
        rpm(260.0), 3.0, rpm(260.0), 0.1, -0.1, -20.0, -2.7, 30.0, 36.0
    )
    points = (
        point(160.0, 3.0, 3.0),
        point(160.0, 6.0, 6.0),
        point(200.0, 3.0, 3.0),
        point(200.0, 6.0, 4.0),
        point(220.0, 3.0, 2.5),
        point(220.0, 6.0, 2.5),
        braking_low,
        braking,
    )
    result = analyze_map(EfficiencyMapRun(points, 5.0))
    grid_rpm, grid_nm, grid_pct = map_grid(result)
    assert np.isfinite(grid_rpm).all()
    assert np.isfinite(grid_nm).all()
    assert np.isnan(grid_pct[:, -1]).all()
    assert np.isfinite(grid_pct[:, :-1]).all()

    contour_calls = 0

    class RecordingFigure(mpl_figure.Figure):
        def subplots(self, *args: Any, **kwargs: Any) -> Any:
            axes = super().subplots(*args, **kwargs)
            top = axes[0]
            real_contourf = top.contourf

            def spy_contourf(*cargs: Any, **ckwargs: Any) -> Any:
                nonlocal contour_calls
                contour_calls += 1
                return real_contourf(*cargs, **ckwargs)

            top.contourf = spy_contourf
            return axes

    monkeypatch.setattr("motorbench.efficiency_map.Figure", RecordingFigure)
    path = tmp_path / "map.png"
    plot_efficiency_map(result, path)
    assert contour_calls == 1
    assert path.stat().st_size > 0


def test_for_motor_scales_top_current_and_caps_at_peak_current() -> None:
    # Audit F69: for_motor() scales top_current_a to 1.2x continuous
    # current, capped by peak_current_a, keeping top == continuous.
    six_amp = replace(
        BOTWHEEL_MOTOR.values, continuous_current_a=6.0, peak_current_a=15.0
    )
    settings = EfficiencyMapTest.for_motor(six_amp)
    assert settings.continuous_current_a == 6.0
    assert settings.top_current_a == pytest.approx(7.2)

    capped = replace(
        BOTWHEEL_MOTOR.values, continuous_current_a=6.0, peak_current_a=6.0
    )
    capped_settings = EfficiencyMapTest.for_motor(capped)
    assert capped_settings.top_current_a == 6.0
    assert capped_settings.continuous_current_a == 6.0


def test_the_nominal_speed_interpolates_an_off_centre_crossing() -> None:
    # Audit F90 (M13): 5 A lies three quarters of the way from 5.75 A at
    # 180 rpm to 4.75 A at 200 rpm, so the crossing is at 195 rpm, not
    # at the midpoint.
    edge = (
        point(180.0, 6.0, 5.75),
        point(200.0, 6.0, 4.75),
        point(220.0, 6.0, 3.75),
    )
    result = analyze_map(EfficiencyMapRun(edge, 5.0))
    assert result.nominal_speed_rad_s == pytest.approx(rpm(195.0))
    assert result.nominal_torque_nm == pytest.approx(0.9 * 5.0)


def test_a_map_drawing_too_little_power_has_no_peak() -> None:
    # Audit F90: below 1 W in, no point or sub-window has an efficiency,
    # so neither the summary nor the headline names a peak.
    edge = tuple(
        with_blocks(replace(point(speed, 6.0, iq), input_w=0.5), [iq] * 5)
        for speed, iq in ((180.0, 5.5), (200.0, 4.5), (220.0, 3.5))
    )
    edge = tuple(
        replace(p, blocks=tuple(replace(b, input_w=0.5) for b in p.blocks))
        for p in edge
    )
    result = analyze_map(EfficiencyMapRun(edge, 5.0))
    assert result.peak is None
    assert math.isnan(edge[0].efficiency_ci95)
    summary = EfficiencyMapTest().summary(result)
    assert "peak_efficiency_pct" not in summary
    assert "peak efficiency" not in EfficiencyMapTest().headline(result)


def test_a_sub_window_without_a_crossing_leaves_no_interval() -> None:
    # Audit F90: if one sub-window's currents never fall to 5 A, the
    # crossing cannot be found again from it, so no interval is given.
    edge = tuple(
        with_blocks(point(speed, 6.0, iq), [iq] * 4 + [5.9])
        for speed, iq in ((180.0, 5.5), (200.0, 4.5), (220.0, 3.5))
    )
    result = analyze_map(EfficiencyMapRun(edge, 5.0))
    assert result.nominal_speed_rad_s == pytest.approx(rpm(190.0))
    assert math.isnan(result.nominal_speed_ci95_rad_s)
    assert "nominal_speed_ci95_rpm" not in EfficiencyMapTest().summary(result)
