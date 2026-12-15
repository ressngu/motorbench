"""Unit tests for the loop tests: bandwidth, margins, steps, protocol.

The analysis is checked against systems whose answers are known in
closed form; the protocol, on a short run of the simulator.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from matplotlib.figure import Figure
from scipy import optimize

from motorbench import loop_response, sweep
from motorbench.driven import ABSORBER_KT_NM_A
from motorbench.events import DriveStates, ListSink, Progress, TrialRow
from motorbench.interfaces import DriveState
from motorbench.loop_response import (
    LoadedPositionLoopSettings,
    LoadedPositionLoopTest,
    LoadedSpeedLoopSettings,
    LoadedSpeedLoopTest,
    LoopResult,
    LoopTrial,
    Margins,
    PositionLoopSettings,
    PositionLoopTest,
    SpeedLoopSettings,
    SpeedLoopTest,
    StepResponse,
    analyze_loop,
    bandwidth_hz,
    load_response,
    margins,
    plot_loop,
    step_response,
)
from motorbench.procedure import Configuration
from motorbench.sim import SimBench
from motorbench.sweep import REST_S, Record

F_HZ = np.geomspace(0.01, 10.0, 400)
"""A fine grid, so interpolating between points costs little."""


# Bandwidth and margins


def test_the_bandwidth_is_where_the_gain_reaches_minus_3_db() -> None:
    # First order, 1 / (1 + jf/fb): -3.0 dB at 0.99764 fb.
    gain_db = -10.0 * np.log10(1.0 + (F_HZ / 2.0) ** 2)
    assert bandwidth_hz(F_HZ, gain_db) == pytest.approx(
        2.0 * math.sqrt(10.0**0.3 - 1.0), rel=1e-4
    )


def test_the_bandwidth_holds_on_the_tests_coarse_grid() -> None:
    # The loop tests' 20 frequencies from 0.5 to 100 Hz are 32% apart.
    # Straight lines in dB against log f read this first-order loop 1%
    # low; the spline reads it within 0.01% (audit F13).
    coarse = np.geomspace(0.5, 100.0, 20)
    gain_db = -10.0 * np.log10(1.0 + (coarse / 12.6) ** 2)
    assert bandwidth_hz(coarse, gain_db) == pytest.approx(
        12.6 * math.sqrt(10.0**0.3 - 1.0), rel=1e-4
    )


def test_a_delay_outside_the_loop_lowers_the_phase_margin() -> None:
    # Audit F11: a delay between command and reading lags T's phase but
    # not its gain, and L = T / (1 - T) then has a smaller phase margin
    # than the loop's own.
    frequencies = np.geomspace(0.5, 100.0, 20)
    s = 2j * math.pi * frequencies
    closed = closed_loop(2.0 * math.pi * 10.0 / s)  # 90° margin
    delayed = closed * np.exp(-s * 0.002)
    lagged, own = margins(frequencies, delayed), margins(frequencies, closed)
    assert lagged.phase_margin_deg is not None
    assert own.phase_margin_deg is not None
    assert lagged.phase_margin_deg < own.phase_margin_deg - 3.0
    gain_db = [20 * np.log10(np.abs(t)) for t in (delayed, closed)]
    assert bandwidth_hz(frequencies, gain_db[0]) == pytest.approx(
        bandwidth_hz(frequencies, gain_db[1])
    )


def test_no_bandwidth_if_the_gain_never_crosses() -> None:
    assert bandwidth_hz(F_HZ, np.zeros(F_HZ.size)) is None
    assert bandwidth_hz(F_HZ, np.full(F_HZ.size, -5.0)) is None


def closed_loop(open_loop: np.ndarray) -> np.ndarray:
    """Return T = L / (1 + L)."""
    return open_loop / (1.0 + open_loop)


def test_the_margins_of_a_known_loop() -> None:
    # L = 2 / (s + 1)^3. Its phase is -180 deg at w = sqrt(3), where
    # |L| = 1/4: a 12.04 dB gain margin. |L| = 1 at w^2 = 2^(2/3) - 1.
    s = 2j * math.pi * F_HZ
    m = margins(F_HZ, closed_loop(2.0 / (s + 1.0) ** 3))
    w_c = math.sqrt(2.0 ** (2.0 / 3.0) - 1.0)
    assert m.crossover_hz == pytest.approx(w_c / (2 * math.pi), rel=1e-3)
    assert m.phase_margin_deg == pytest.approx(
        180.0 - 3.0 * math.degrees(math.atan(w_c)), abs=0.05
    )
    assert m.phase_crossover_hz == pytest.approx(
        math.sqrt(3.0) / (2 * math.pi), rel=1e-3
    )
    assert m.gain_margin_db == pytest.approx(20 * math.log10(4.0), abs=0.01)


def test_margins_not_reached_are_none() -> None:
    # L = 5 / s never reaches -180 deg; L = 0.5 / (s + 1) never has
    # a gain of 1.
    s = 2j * math.pi * F_HZ
    m = margins(F_HZ, closed_loop(5.0 / s))
    assert m.phase_margin_deg == pytest.approx(90.0, abs=0.01)
    assert (m.phase_crossover_hz, m.gain_margin_db) == (None, None)
    assert margins(F_HZ, closed_loop(0.5 / (s + 1.0))) == Margins(
        None, None, None, None
    )


# The step


ZETA, WN = 0.5, 2.0 * math.pi * 5.0
"""A second-order step with a known overshoot: 16.3%."""


def second_order(t_s: np.ndarray) -> np.ndarray:
    """Return the step response of wn^2 / (s^2 + 2 zeta wn s + wn^2)."""
    wd = WN * math.sqrt(1.0 - ZETA**2)
    phi = math.acos(ZETA)
    decay = np.exp(-ZETA * WN * t_s) / math.sqrt(1.0 - ZETA**2)
    return np.where(t_s > 0.0, 1.0 - decay * np.sin(wd * t_s + phi), 0.0)


def record(t_s: np.ndarray, command: float, value: np.ndarray) -> Record:
    """A record that held one command, read 1 ms after each."""
    readings = tuple(
        DriveState(float(t) + 0.001, 0.0, float(v), 0.0, 36.0, 25.0, 0.0)
        for t, v in zip(t_s, value, strict=True)
    )
    return Record(t_s, np.full(t_s.size, command), readings)


def step_trial(final: float = 1.0, ripple: float = 0.0) -> LoopTrial:
    """A step of 10 from 2, held 2 s, with a 1 ms reading period."""
    rest_s = np.arange(0.0, 1.0, 0.001)
    step_s = np.arange(1.0, 3.0, 0.001)
    after_s = step_s + 0.001 - 1.0
    value = 2.0 + 10.0 * final * second_order(after_s)
    value += ripple * np.sin(2.0 * math.pi * 50.0 * after_s)
    return LoopTrial(
        rest=record(rest_s, 2.0, np.full(rest_s.size, 2.0)),
        step=record(step_s, 12.0, value),
        sines=(),
    )


def test_the_step_metrics_of_a_known_response() -> None:
    step = step_response(step_trial(), "speed_rad_s")

    peak_s = math.pi / (WN * math.sqrt(1.0 - ZETA**2))

    def crosses(level: float) -> float:
        # The response rises steadily until its peak.
        return float(
            optimize.brentq(
                lambda t: second_order(np.array([t]))[0] - level, 1e-6, peak_s
            )
        )

    assert step.rise_s == pytest.approx(crosses(0.9) - crosses(0.1), abs=2e-5)
    overshoot = 100.0 * math.exp(-math.pi * ZETA / math.sqrt(1 - ZETA**2))
    assert step.overshoot_pct == pytest.approx(overshoot, abs=0.05)
    # The last time the response is 2% from its final value.
    fine = np.arange(0.0, 1.0, 1e-6)
    late = fine[np.abs(second_order(fine) - 1.0) > 0.02][-1]
    assert step.settling_s == pytest.approx(late, abs=0.0011)
    assert step.steady_error_pct == pytest.approx(0.0, abs=1e-6)
    assert step.dss_pct == pytest.approx(0.0, abs=1e-6)
    assert step.size == 10.0
    assert step.value[-1] == pytest.approx(10.0)  # from the start, 2


def test_a_step_that_ends_on_its_target_has_no_overshoot() -> None:
    # Three encoder counts: the mean of 400 equal readings of this angle
    # rounds just under it, so its share of the step is 1 + 4e-16.
    target = 3 * (2.0 * math.pi / 3200)  # as the encoder gives it
    rest_s = np.arange(0.0, 1.0, 0.001)
    step_s = np.arange(1.0, 3.0, 0.001)
    value = np.minimum(target, target * (step_s - 1.0) / 0.05)
    trial = LoopTrial(
        rest=record(rest_s, 0.0, np.zeros(rest_s.size)),
        step=record(step_s, target, value),
        sines=(),
    )
    assert step_response(trial, "speed_rad_s").overshoot_pct == 0.0


def test_a_short_step_and_a_ripple_count_as_error_and_dss() -> None:
    # Final 1% short of the command; a ripple of +-0.05 is 1% of 10
    # peak to peak (Torres et al., Eq. 6).
    step = step_response(step_trial(final=0.99, ripple=0.05), "speed_rad_s")
    assert step.steady_error_pct == pytest.approx(1.0, abs=0.01)
    assert step.dss_pct == pytest.approx(1.0, abs=0.01)


def test_a_response_still_swinging_at_the_end_has_no_settling_time() -> None:
    # A 2.5 Hz swing of 10%: one whole period in the final 0.4 s, and
    # at its lowest at the last reading, 3 s.
    trial = step_trial()
    read_s = trial.step.t_s + 0.001
    swing = 0.1 * np.cos(2.0 * math.pi * 2.5 * read_s)
    wobbly = record(trial.step.t_s, 12.0, 2.0 + 10.0 * (1.0 + swing))
    step = step_response(LoopTrial(trial.rest, wobbly, ()), "speed_rad_s")
    assert math.isnan(step.settling_s)


def test_a_shaft_that_does_not_move_has_no_step_times() -> None:
    trial = step_trial()
    still = record(trial.step.t_s, 12.0, np.full(trial.step.t_s.size, 2.0))
    step = step_response(LoopTrial(trial.rest, still, ()), "speed_rad_s")
    assert math.isnan(step.rise_s)
    assert math.isnan(step.overshoot_pct)
    assert math.isnan(step.settling_s)
    assert step.steady_error_pct == pytest.approx(100.0)


# The summary


def fake_result(gain_margin: float | None) -> LoopResult:
    """Two trials with known values, for the summary and datasheet."""
    f = np.array([1.0, 10.0])
    step = StepResponse(
        np.zeros(2), np.zeros(2), 1.0, 0.02, 5.0, 0.1, 0.0, 0.1
    )
    m = Margins(5.0, 60.0, 50.0 if gain_margin else None, gain_margin)
    return LoopResult(
        frequencies_hz=f,
        response=np.ones((2, 2), dtype=complex),
        fit_r2=np.full((2, 2), 0.99),
        kept=np.array([True, True]),
        bandwidths_hz=(8.0, 8.2),
        margins=(m, m),
        steps=(step, step),
    )


def test_the_summary_leaves_out_margins_not_reached() -> None:
    test = SpeedLoopTest()
    summary = test.summary(fake_result(None))
    assert summary["bandwidth_hz"] == pytest.approx(8.1)
    assert summary["phase_margin_deg"] == 60.0
    assert "gain_margin_db" not in summary
    assert summary["frequencies_used"] == 2.0
    summary = test.summary(fake_result(12.0))
    assert summary["gain_margin_db"] == 12.0


def test_its_datasheet_lines_carry_the_tests_name() -> None:
    summary = SpeedLoopTest().summary(fake_result(12.0))
    rows = {r.key: r for r in SpeedLoopTest.datasheet_rows(summary)}
    assert list(rows) == [
        "speed_loop_bandwidth_hz",
        "speed_loop_phase_margin_deg",
        "speed_loop_gain_margin_db",
        "speed_loop_rise_time_s",
        "speed_loop_overshoot_pct",
    ]
    # Each row names the sine or step it holds for (F18).
    assert rows["speed_loop_bandwidth_hz"].label == (
        "Speed loop bandwidth (-3 dB), ±50 rpm sines"
    )
    assert rows["speed_loop_rise_time_s"].label == (
        "Speed loop step rise time (10% to 90%), 100 rpm step"
    )
    # Two trials, 8.0 and 8.2 Hz: t(1) x sd / sqrt(2) = 12.706 x 0.1.
    assert rows["speed_loop_bandwidth_hz"].u95 == pytest.approx(
        1.2706, rel=1e-3
    )
    summary = PositionLoopTest().summary(fake_result(None))
    rows = {r.key: r for r in PositionLoopTest.datasheet_rows(summary)}
    assert "position_loop_gain_margin_db" not in rows
    assert rows["position_loop_phase_margin_deg"].label == (
        "Position loop phase margin, ±5° sines"
    )
    assert rows["position_loop_overshoot_pct"].label == (
        "Position loop step overshoot, 180° step"
    )
    # Runs from before F18 have no conditions to name.
    old = {k: v for k, v in summary.items() if k != "sine_amplitude"}
    (first, *_) = PositionLoopTest.datasheet_rows(old)
    assert first.label == "Position loop bandwidth (-3 dB)"


def test_the_headline() -> None:
    text = SpeedLoopTest().headline(fake_result(None))
    assert text == (
        "Bandwidth 8.1 ± 1.3 Hz (95%); phase margin 60°;"
        " step rise time 20 ms, overshoot 5%"
    )
    no_band = replace(fake_result(None), bandwidths_hz=(None, 8.0))
    assert re.match(
        r"Bandwidth above 10 Hz; phase margin",
        SpeedLoopTest().headline(no_band),
    )
    no_fit = replace(
        no_band,
        kept=np.array([False, False]),
        bandwidths_hz=(None, None),
        margins=(Margins(None, None, None, None),) * 2,
        steps=(replace(no_band.steps[0], rise_s=math.nan),) * 2,
    )
    assert SpeedLoopTest().headline(no_fit) == (
        "No frequency fitted with R² of 0.85 or more"
    )


# The settings


def test_settings_follow_decision_12() -> None:
    names = [row.name for row in SpeedLoopTest.params()]
    assert names == [
        "step_rpm",
        "hold_s",
        "centre_rpm",
        "amplitude_rpm",
        "low_hz",
        "high_hz",
        "points",
        "trials",
        "outside_delay_ms",
    ]
    names = [row.name for row in PositionLoopTest.params()]
    assert names == [
        "step_deg",
        "hold_s",
        "amplitude_deg",
        "low_hz",
        "high_hz",
        "points",
        "trials",
        "outside_delay_ms",
    ]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"centre_rpm": 50.0, "amplitude_rpm": 45.0}, "above 10 rpm"),
        ({"centre_rpm": 150.0, "amplitude_rpm": 50.0}, "190 rpm"),
        ({"low_hz": 5.0, "high_hz": 5.0}, "below the highest"),
    ],
)
def test_the_speed_sine_stays_where_the_loop_is_linear(
    changes: dict[str, float], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        SpeedLoopTest.from_params(changes)


def test_the_position_sine_stays_under_the_speed_limit() -> None:
    # 5 deg at 30 Hz needs 16.4 rad/s; 10 deg needs 32.9 rad/s.
    PositionLoopTest.from_params({"amplitude_deg": 5.0})
    with pytest.raises(ValueError, match="20 rad/s"):
        PositionLoopTest.from_params({"amplitude_deg": 10.0})


# The protocol


SHORT = {"hold_s": 1.0, "points": 5, "trials": 2}


def short_run(test: SpeedLoopTest | PositionLoopTest) -> ListSink:
    """Run a short test on the simulator's free shaft."""
    events = ListSink()
    test.execute(SimBench(configuration=Configuration.FREE).rig(), events)
    return events


def test_each_trial_rests_steps_then_sweeps() -> None:
    test = SpeedLoopTest.from_params({**SHORT, "low_hz": 2.0, "high_hz": 20.0})
    events = short_run(test)
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert [r["trial"] for r in rows] == [1] * 5 + [2] * 5
    assert [r["frequency_hz"] for r in rows[:5]] == pytest.approx(
        [2.0, 3.557, 6.325, 11.25, 20.0], rel=1e-3
    )
    assert min(r["fit_r2"] for r in rows) > 0.99
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.done for p in progress] == list(range(1, 13))
    assert {(p.total, p.unit) for p in progress} == {(12, "points")}
    assert progress[0].message == "Trial 1: step"
    readings = sum(
        len(e.states) for e in events.events if isinstance(e, DriveStates)
    )
    per_sine = sum(round(7.0 / f / 0.001) for f in test.plan().frequencies_hz)
    # Rest, step and settling each take 1 s; then a last rest.
    assert readings == 2 * (3000 + per_sine) + 1000


def test_the_speed_loop_returns_to_rest() -> None:
    test = SpeedLoopTest.from_params({**SHORT, "low_hz": 5.0})
    events = short_run(test)
    last = [e for e in events.events if isinstance(e, DriveStates)][-1]
    assert abs(last.states[-1].speed_rad_s) < 0.05


def test_each_position_trial_starts_where_the_last_ended() -> None:
    test = PositionLoopTest.from_params(
        {**SHORT, "low_hz": 2.0, "high_hz": 20.0}
    )
    bench = SimBench(configuration=Configuration.FREE)
    run = test.execute(bench.rig(), ListSink())
    first, second = run.trials
    assert first.rest.command[0] == 0.0
    assert first.step.command[0] == pytest.approx(math.pi)
    assert second.rest.command[0] == pytest.approx(math.pi, abs=0.02)
    assert second.step.command[0] == pytest.approx(
        second.rest.command[0] + math.pi
    )
    result = test.analyze(run)
    assert result.steps[1].value[-1] == pytest.approx(math.pi, abs=0.005)


def test_the_live_plot_is_gain_against_log_frequency() -> None:
    for test in (SpeedLoopTest, PositionLoopTest):
        plot = test.live_plot
        assert plot is not None
        assert (plot.x, plot.y, plot.x_log) == (
            "frequency_hz",
            "gain_db",
            True,
        )
        assert test.configuration is Configuration.FREE


def test_the_settings_are_recorded_as_set() -> None:
    assert SpeedLoopTest().settings_dict()["step_rpm"] == 100.0
    assert PositionLoopTest().settings_dict()["step_deg"] == 180.0


def test_the_delay_outside_the_loop_comes_out_before_the_margins() -> None:
    # The simulator has no delay outside its loop, so taking out 2 ms
    # raises the phase margin and leaves the bandwidth: the setting
    # reaches the analysis, and only its margins.
    def analyzed(delay_ms: float) -> LoopResult:
        band = {"low_hz": 2.0, "high_hz": 20.0}
        test = SpeedLoopTest.from_params(
            {**SHORT, **band, "outside_delay_ms": delay_ms}
        )
        bench = SimBench(configuration=Configuration.FREE)
        return test.analyze(test.execute(bench.rig(), ListSink()))

    own, shifted = analyzed(0.0), analyzed(2.0)
    assert shifted.bandwidths_hz == own.bandwidths_hz
    for a, b in zip(own.margins, shifted.margins, strict=True):
        assert a.phase_margin_deg is not None
        assert b.phase_margin_deg is not None
        assert b.phase_margin_deg > a.phase_margin_deg + 3.0
    summary = SpeedLoopTest.from_params({"outside_delay_ms": 2.0}).summary(
        shifted
    )
    assert summary["outside_delay_ms"] == 2.0
    rows = {r.key: r for r in SpeedLoopTest.datasheet_rows(summary)}
    assert rows["speed_loop_phase_margin_deg"].label.endswith(
        ", 2 ms outside the loop taken out"
    )


def test_settings_reach_the_plan() -> None:
    plan = SpeedLoopTest(SpeedLoopSettings(step_rpm=60.0)).plan()
    assert plan.step == pytest.approx(2.0 * math.pi)
    assert plan.centre == pytest.approx(100.0 * 2.0 * math.pi / 60.0)
    plan = PositionLoopTest(PositionLoopSettings(amplitude_deg=2.0)).plan()
    assert plan.centre is None
    assert plan.amplitude == pytest.approx(math.radians(2.0))


# Under load (decision 014)


def test_the_loaded_speed_plan_loads_after_the_steps_hold() -> None:
    plan = LoadedSpeedLoopTest().plan()
    assert plan.load_on_s == REST_S + 5.0  # Torres et al., DL-1
    assert (plan.load_nm, plan.load_hold_s) == (2.0, 60.0)
    # The same sines as the speed-loop test, so the two compare.
    free = SpeedLoopTest().plan()
    assert (plan.centre, plan.amplitude) == (free.centre, free.amplitude)


def test_the_loaded_position_plan_loads_during_the_rest() -> None:
    plan = LoadedPositionLoopTest().plan()
    assert (plan.rest_s, plan.load_on_s, plan.hold_s) == (2.0, 0.5, 2.0)
    assert plan.load_hold_s == 0.0  # no separate load step


def test_loaded_settings_follow_decision_14() -> None:
    names = [row.name for row in LoadedSpeedLoopTest.params()]
    assert names == [
        "step_rpm",
        "hold_s",
        "load_nm",
        "load_hold_s",
        "low_hz",
        "high_hz",
        "points",
        "trials",
        "outside_delay_ms",
    ]
    names = [row.name for row in LoadedPositionLoopTest.params()]
    assert names == [
        "step_deg",
        "hold_s",
        "load_nm",
        "amplitude_deg",
        "low_hz",
        "high_hz",
        "points",
        "trials",
        "outside_delay_ms",
    ]
    # Broad form sanity cap, plus the absorber's rated torque in
    # check_rig() (audit F85).
    with pytest.raises(ValueError, match="Load torque"):
        LoadedSpeedLoopSettings(load_nm=51.0)
    with pytest.raises(ValueError, match=r"2\.39 N·m"):
        LoadedSpeedLoopTest(LoadedSpeedLoopSettings(load_nm=3.0)).check_rig(
            SimBench(configuration=Configuration.LOADED).rig()
        )
    with pytest.raises(ValueError, match="20 rad/s"):
        LoadedPositionLoopSettings(amplitude_deg=10.0)


def load_trial(value: np.ndarray, target: float = 10.0) -> LoopTrial:
    """A trial whose load record holds target, read as value."""
    t_s = np.arange(0.0, 2.0, 0.001) + 5.0
    rest = record(t_s - 5.0, 0.0, np.zeros(t_s.size))
    return LoopTrial(
        rest=rest, step=rest, sines=(), load=record(t_s, target, value)
    )


def test_the_load_step_gives_the_dip_and_the_recovery_time() -> None:
    # 4 rad/s down, recovering with a 0.1 s time constant: back within
    # 5% of 10 rad/s after 0.1 ln(4 / 0.5) = 0.208 s.
    t_s = np.arange(0.0, 2.0, 0.001) + 0.001
    load = load_response(
        load_trial(10.0 - 4.0 * np.exp(-t_s / 0.1)), "speed_rad_s"
    )
    assert load.dip == pytest.approx(4.0 * math.exp(-0.01), rel=1e-6)
    assert load.recovery_s == pytest.approx(0.1 * math.log(8.0), abs=0.0011)
    assert load.value[-1] == pytest.approx(10.0)


def test_a_loop_that_never_recovers_has_no_recovery_time() -> None:
    load = load_response(load_trial(np.full(2000, 9.0)), "speed_rad_s")
    assert load.dip == pytest.approx(1.0)
    assert math.isnan(load.recovery_s)
    with pytest.raises(ValueError, match="no load step"):
        load_response(replace(load_trial(np.zeros(2000)), load=None), "x")


def test_a_loaded_run_loads_the_motor_against_its_step() -> None:
    test = LoadedSpeedLoopTest(
        LoadedSpeedLoopSettings(
            hold_s=1.0, load_hold_s=5.0, low_hz=10.0, points=5, trials=2
        )
    )
    bench = SimBench(configuration=Configuration.LOADED)
    run = test.execute(bench.rig(), ListSink())
    first = run.trials[0]
    current_a = -2.0 / ABSORBER_KT_NM_A
    # No load at rest or during the step; the load from then on.
    assert all(abs(s.iq_a) < 0.5 for s in first.rest.absorber)
    assert all(abs(s.iq_a) < 0.5 for s in first.step.absorber)
    assert first.load is not None
    assert first.load.absorber[-1].iq_a == pytest.approx(current_a, rel=0.02)
    assert first.sines[-1][1].absorber[-1].iq_a == pytest.approx(
        current_a, rel=0.02
    )
    # It ends at rest with the load off.
    assert bench.absorber_drive is not None
    assert abs(bench.absorber_drive.iq_a) < 0.01
    summary = test.summary(test.analyze(run))
    assert summary["load_dip_rad_s"] > 1.0
    assert 0.0 < summary["load_recovery_s"] < 1.0
    rows = {r.key: r for r in test.datasheet_rows(summary)}
    dip = rows["speed_loop_load_load_dip_rad_s"]
    assert (dip.label, dip.unit) == (
        "Speed loop under load dip as a 2 N·m load comes on",
        "rad/s",
    )
    assert rows["speed_loop_load_load_recovery_s"].label == (
        "Speed loop under load recovery from the 2 N·m load (5%)"
    )


def test_the_loaded_tests_need_the_loaded_rig() -> None:
    for test in (LoadedSpeedLoopTest, LoadedPositionLoopTest):
        assert test.configuration is Configuration.LOADED
    with pytest.raises(ValueError, match="loaded"):
        LoadedPositionLoopTest().run(
            SimBench(configuration=Configuration.FREE).rig()
        )


def test_small_amplitude_dead_frequencies_are_rejected_not_fabricated() -> (
    None
):
    # Audit F58: zero-motion frequencies at small amplitude get R² = 0,
    # leaving gain_margin_db absent and bandwidth uncorrupted.
    test = PositionLoopTest(
        PositionLoopSettings(
            amplitude_deg=0.5, high_hz=30.0, points=10, trials=2
        )
    )
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    result = test.analyze(test.execute(bench.rig(), ListSink()))
    summary = test.summary(result)
    assert not result.kept[result.frequencies_hz > 2.0].any()
    assert "gain_margin_db" not in summary
    assert summary["bandwidth_hz"] == pytest.approx(0.84, abs=0.05)


def test_step_response_uses_actual_hold_duration_under_first_tick_jitter() -> (
    None
):
    # Audit F59: Windows WallClock tick-0 jitter (> 1.25 ms) must not
    # inflate hold_s past t_s[-1] and empty final_part.
    rest_s = np.arange(0.0, 0.2, 0.001)
    step_s = np.empty(200)
    step_s[0] = 1.0
    step_s[1] = 1.0016  # 1.6 ms first tick (would estimate hold_s = 0.32 s)
    step_s[2:] = np.linspace(1.0026, 1.199, 198)
    read_s = step_s + 0.001
    value = 10.0 * (1.0 - np.exp(-(read_s - 1.0) / 0.02))
    readings = tuple(
        DriveState(float(t), 0.0, float(v), 0.0, 36.0, 25.0, 0.0)
        for t, v in zip(read_s, value, strict=True)
    )
    trial = LoopTrial(
        rest=record(rest_s, 0.0, np.zeros(rest_s.size)),
        step=Record(step_s, np.full(step_s.size, 10.0), readings),
        sines=(),
    )
    step = step_response(trial, "speed_rad_s")
    assert math.isfinite(step.steady_error_pct)
    assert math.isfinite(step.dss_pct)
    assert abs(step.steady_error_pct) < 0.1


def test_margins_handle_unit_closed_loop_low_f_noise_and_type_two_loops() -> (
    None
):
    # Audit F60, Åström and Murray (2008, Sec. 9.3): T == 1, noisy T
    # near 1 at low frequency, and Type-2 loops starting below -180°
    # must not yield NaN or +360°-shifted phase margins.
    s = 2j * math.pi * F_HZ
    clean = closed_loop(2.0 / (s + 1.0) ** 3)
    with_one = clean.copy()
    with_one[0] = 1.0 + 0j
    m1 = margins(F_HZ, with_one)
    assert m1.phase_margin_deg == pytest.approx(67.8, abs=0.5)
    assert m1.gain_margin_db == pytest.approx(12.04, abs=0.1)

    freq = np.geomspace(0.5, 100.0, 20)
    s2 = 2j * math.pi * freq
    loop_50 = closed_loop(2.0 * math.pi * 50.0 / (s2 * (1.0 + s2 / 1000.0)))
    noisy_50 = loop_50.copy()
    noisy_50[0] = 1.003 + 0.002j
    m_clean = margins(freq, loop_50)
    m_noisy = margins(freq, noisy_50)
    assert m_clean.phase_margin_deg is not None
    assert m_noisy.phase_margin_deg == pytest.approx(
        m_clean.phase_margin_deg, abs=0.1
    )

    # Type-2 loop whose phase at f[0] is below -180° (wraps near +177°).
    freq_t2 = np.geomspace(0.1, 100.0, 200)
    s3 = 2j * math.pi * freq_t2
    type2_open = (
        200.0 * (s3 + 10.0) / (s3**2 * (s3 + 40.0)) * np.exp(-0.005 * s3)
    )
    m_t2 = margins(freq_t2, closed_loop(type2_open))
    assert m_t2.phase_margin_deg is not None
    assert -180.0 < m_t2.phase_margin_deg < 180.0


def test_phase_deg_unwraps_only_kept_frequencies() -> None:
    # Audit F60: a rejected frequency must not inject a 360° phase jump
    # into subsequent kept frequencies.
    angles = np.radians([-10.0, -50.0, 130.0, -100.0, -140.0])
    resp = np.vstack([np.exp(1j * angles), np.exp(1j * angles)])
    kept = np.array([True, True, False, True, True])
    step = StepResponse(
        np.zeros(2), np.zeros(2), 1.0, 0.02, 5.0, 0.1, 0.0, 0.1
    )
    result = LoopResult(
        frequencies_hz=np.geomspace(1.0, 16.0, 5),
        response=resp,
        fit_r2=np.where(kept, 0.99, 0.1) * np.ones((2, 5)),
        kept=kept,
        bandwidths_hz=(None, None),
        margins=(Margins(None, None, None, None),) * 2,
        steps=(step, step),
    )
    assert result.phase_deg[0, kept] == pytest.approx(
        [-10.0, -50.0, -100.0, -140.0]
    )


def test_analyze_and_plot_loop_remove_outside_delay_on_nyquist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F60 and F11: LoopResult stores outside_delay_s and
    # plot_loop() removes it from the Nyquist curve to match the title.
    test = SpeedLoopTest.from_params(
        {**SHORT, "low_hz": 2.0, "high_hz": 20.0, "outside_delay_ms": 2.0}
    )
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    result = test.analyze(test.execute(bench.rig(), ListSink()))
    assert result.outside_delay_s == pytest.approx(0.002)

    captured: list[tuple[np.ndarray, np.ndarray, str]] = []
    real_savefig = Figure.savefig

    def spy_savefig(self: Figure, *args: object, **kwargs: object) -> None:
        nyq = self.axes[1]
        line = nyq.lines[1]
        captured.append(
            (
                np.asarray(line.get_xdata(), dtype=float),
                np.asarray(line.get_ydata(), dtype=float),
                nyq.get_title(),
            )
        )
        real_savefig(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Figure, "savefig", spy_savefig)
    out = tmp_path / "loop.png"
    plot_loop(result, out, test)
    assert out.stat().st_size > 0
    x, y, title = captured[0]
    expected_closed = result.response[:, result.kept].mean(axis=0) * np.exp(
        2j * math.pi * result.frequencies_hz[result.kept] * 0.002
    )
    expected_open = expected_closed / (1.0 - expected_closed)
    assert x == pytest.approx(expected_open.real)
    assert y == pytest.approx(expected_open.imag)
    assert "2 ms" in title


def test_headline_distinguishes_below_band_from_above_band() -> None:
    # Audit F60: when gain starts below -3 dB across the whole band,
    # headline() reports "Bandwidth below", not "Bandwidth above".
    low_gain = 10.0 ** (-6.0 / 20.0)
    below = replace(
        fake_result(None),
        frequencies_hz=np.array([0.5, 100.0]),
        response=np.full((2, 2), low_gain, dtype=complex),
        bandwidths_hz=(None, None),
    )
    text = SpeedLoopTest().headline(below)
    assert "Bandwidth below 0.5 Hz" in text
    assert "above" not in text


def test_a_known_outside_delay_comes_out_exactly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Audit F90 (M10): T read 2 ms late is T exp(-j 2 pi f 2 ms). With
    # "Delay outside the loop" at 2 ms, the margins are T's own, to
    # rounding; taking out twice the delay would raise the phase margin
    # by about 7 degrees instead.
    test = SpeedLoopTest.from_params({**SHORT, "low_hz": 2.0, "high_hz": 20.0})
    bench = SimBench(configuration=Configuration.FREE, seed=1)
    run = test.execute(bench.rig(), ListSink())
    own = analyze_loop(run)
    real = sweep.response
    delay_s = 0.002

    def late(record: Record, f: float, field: str) -> tuple[complex, float]:
        value, fit = real(record, f, field)
        return value * np.exp(-2j * math.pi * f * delay_s), fit

    monkeypatch.setattr(loop_response, "response", late)
    taken_out = analyze_loop(replace(run, outside_delay_s=delay_s))
    for a, b in zip(own.margins, taken_out.margins, strict=True):
        assert a.phase_margin_deg is not None
        assert b.phase_margin_deg == pytest.approx(
            a.phase_margin_deg, abs=1e-6
        )
        assert b.crossover_hz == pytest.approx(a.crossover_hz)


@pytest.mark.parametrize("gain", [0.5, 10.0])
def test_phase_crossing_without_an_earlier_gain_crossing(gain: float) -> None:
    # Audit F102. At sqrt(3) rad/s the open loop equals -gain/8.
    s = 2j * math.pi * F_HZ
    m = margins(F_HZ, closed_loop(gain / (s + 1.0) ** 3))
    assert m.phase_crossover_hz == pytest.approx(
        math.sqrt(3) / (2 * math.pi), rel=1e-3
    )
    assert m.gain_margin_db == pytest.approx(
        20 * math.log10(8 / gain), abs=0.01
    )
    if gain < 1.0:
        assert m.crossover_hz is None
    else:
        assert m.crossover_hz is not None
        assert m.phase_crossover_hz is not None
        assert m.crossover_hz > m.phase_crossover_hz


def test_noise_near_t_equal_to_one_does_not_set_the_gain_margin() -> None:
    # Audit F102. A PI speed loop on an inertia with little friction is
    # Type 2 at low frequency, so its phase starts just above -180° and
    # 1% noise in T, multiplied by |1 + L| in L, wraps it there. Its
    # real phase crossing is at 83.8 Hz, with a 12.39 dB gain margin.
    f = np.geomspace(0.05, 100.0, 300)
    s = 2j * math.pi * f
    pi_gain = 0.6 * (1.0 + 2.0 * math.pi * 3.0 / s)
    motor = 0.951 / (0.004 * s + 1e-5)
    lag = np.exp(-0.002 * s) / (1.0 + s / (2.0 * math.pi * 160.0))
    closed = closed_loop(pi_gain * motor * lag)
    clean = margins(f, closed)
    assert clean.phase_crossover_hz == pytest.approx(83.77, abs=0.05)
    assert clean.gain_margin_db == pytest.approx(12.39, abs=0.01)
    rng = np.random.default_rng(1)
    for _ in range(20):
        noise = rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size)
        noisy = np.asarray(closed * (1.0 + 0.01 * noise), dtype=np.complex128)
        m = margins(f, noisy)
        assert m.phase_crossover_hz == pytest.approx(83.77, rel=0.02)
        assert m.gain_margin_db == pytest.approx(12.39, abs=0.5)
