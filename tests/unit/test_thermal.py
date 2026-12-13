"""Unit tests for the thermal test: the model, the fit and the protocol.

The model is checked against its steady state and a step-by-step
integration; the fit, against readings made from a known model.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
import re
from dataclasses import asdict
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import linalg

from motorbench.events import DriveStates, ListSink, Progress, TrialRow
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import BOTWHEEL, SimBench
from motorbench.thermal import (
    HeatRun,
    ThermalModel,
    ThermalSettings,
    ThermalTest,
    current_steps,
    fit_thermal,
)
from motorbench.winding import COPPER_COEFF_PER_K

BOTWHEEL_MODEL = ThermalModel(
    c_w_j_k=BOTWHEEL.winding_capacity_j_k,
    c_h_j_k=BOTWHEEL.housing_capacity_j_k,
    r_wh_k_w=BOTWHEEL.winding_to_housing_k_w,
    r_ha_k_w=BOTWHEEL.housing_to_ambient_k_w,
    air_c=25.0,
    resistance_ohm=BOTWHEEL.phase_resistance_ohm,
)
"""The simulator's BotWheel, as a thermal model."""

HEAT = [(0.0, 0.0), (30.0, 3.5), (1830.0, 0.0)]
"""30 s with no current, 30 min at 3.5 A, then cooling."""


def euler(model: ThermalModel, t_end_s: float, dt_s: float) -> list[float]:
    """Integrate the model in small steps, as the simulator does.

    Returns the winding temperature every second.
    """
    winding, housing = model.air_c, model.air_c
    out = []
    steps = round(t_end_s / dt_s)
    every = round(1.0 / dt_s)
    for k in range(1, steps + 1):
        t_s = k * dt_s
        current = [i for start, i in HEAT if start < t_s][-1]
        loss = (
            1.5
            * current**2
            * model.resistance_ohm
            * (1.0 + COPPER_COEFF_PER_K * (winding - 25.0))
        )
        to_housing = (winding - housing) / model.r_wh_k_w
        to_air = (housing - model.air_c) / model.r_ha_k_w
        winding += dt_s * (loss - to_housing) / model.c_w_j_k
        housing += dt_s * (to_housing - to_air) / model.c_h_j_k
        if k % every == 0:
            out.append(winding)
    return out


# The model


def test_the_exact_solution_matches_step_by_step_integration() -> None:
    t_s = np.arange(1.0, 2401.0)
    exact = BOTWHEEL_MODEL.winding_c(t_s, HEAT)
    stepped = euler(BOTWHEEL_MODEL, 2400.0, 0.01)
    assert exact == pytest.approx(stepped, abs=0.01)


def test_a_steady_current_settles_where_heat_in_equals_heat_out() -> None:
    final_c = BOTWHEEL_MODEL.winding_c(np.array([1e6]), [(0.0, 3.0)])[0]
    loss_w = 1.5 * 3.0**2 * 0.8 * (1 + COPPER_COEFF_PER_K * (final_c - 25))
    assert final_c - 25.0 == pytest.approx(loss_w * (0.45 + 1.9))


def test_the_botwheel_model_has_decision_6s_time_constants() -> None:
    # Decision 006: about 47 s and 32 min.
    fast_s, slow_s = BOTWHEEL_MODEL.time_constants_s()
    assert fast_s == pytest.approx(47.5, abs=0.1)
    assert slow_s / 60.0 == pytest.approx(32.4, abs=0.1)


def test_the_continuous_current_holds_the_rated_temperature() -> None:
    current_a = BOTWHEEL_MODEL.continuous_current_a(100.0)
    final_c = BOTWHEEL_MODEL.winding_c(np.array([1e6]), [(0.0, current_a)])
    assert final_c[0] == pytest.approx(100.0)
    assert current_a == pytest.approx(4.54, abs=0.01)  # "4.5 A, 100 °C"


def test_the_peak_current_reaches_the_rated_temperature_in_20_s() -> None:
    # Lee et al.'s Table I: from 25 °C to the limit in 20 s.
    current_a = BOTWHEEL_MODEL.peak_current_a(100.0)
    at_20_s = BOTWHEEL_MODEL.winding_c(np.array([20.0]), [(0.0, current_a)])
    assert at_20_s[0] == pytest.approx(100.0)
    assert current_a == pytest.approx(19.67, abs=0.01)
    # Decision 006: 15 A reaches 100 °C in about 40 s.
    assert BOTWHEEL_MODEL.peak_current_a(100.0, 40.0) == pytest.approx(
        15.0, abs=0.1
    )


# The fit


def synthetic_run(seed: int, noise_c: float = 0.1) -> HeatRun:
    """Readings every 0.25 s from the BotWheel model, with noise."""
    rng = np.random.default_rng(seed)
    t_s = np.arange(0.25, 3600.0 + 1e-9, 0.25)
    current_a = np.where((t_s > 30.0) & (t_s <= 1830.0), 3.5, 0.0)
    temp_c = BOTWHEEL_MODEL.winding_c(t_s, HEAT)
    return HeatRun(
        t_s=t_s,
        current_a=current_a + rng.normal(0.0, 0.02, t_s.size),
        temp_c=temp_c + rng.normal(0.0, noise_c, t_s.size),
        heat_on_s=30.0,
        heat_off_s=1830.0,
    )


def test_the_fit_recovers_a_known_model() -> None:
    result = fit_thermal(synthetic_run(seed=3), 0.8, 100.0)
    m = result.model
    assert m.r_wh_k_w == pytest.approx(0.45, rel=0.02)
    assert m.r_ha_k_w == pytest.approx(1.9, rel=0.01)
    assert m.c_w_j_k == pytest.approx(120.0, rel=0.03)
    assert m.c_h_j_k == pytest.approx(900.0, rel=0.02)
    assert m.air_c == pytest.approx(25.0, abs=0.01)
    assert result.continuous_current_a == pytest.approx(4.536, rel=0.005)
    assert result.rms_error_k == pytest.approx(0.1, rel=0.05)


def test_the_intervals_are_the_right_size() -> None:
    # Over eight noise draws, the errors divided by the standard errors
    # should average 0 with a spread of 1.
    truth = asdict(BOTWHEEL_MODEL)
    z = []
    for seed in range(8):
        result = fit_thermal(synthetic_run(seed), 0.8, 100.0)
        fitted = asdict(result.model)
        z += [
            (fitted[name] - truth[name]) / (half / 1.96)
            for name, half in result.ci95.items()
        ]
        peak_a = BOTWHEEL_MODEL.peak_current_a(100.0)
        z.append(
            (result.peak_current_a - peak_a) / (result.peak_ci95_a / 1.96)
        )
    assert abs(np.mean(z)) < 0.3
    assert 0.7 < np.std(z) < 1.4


def test_the_continuous_current_does_not_depend_on_the_resistance() -> None:
    # The readings fix R x (R_wh + R_ha), so a wrong resistance scales
    # the thermal resistances but leaves the current as it is.
    run = synthetic_run(seed=4)
    right = fit_thermal(run, 0.8, 100.0)
    wrong = fit_thermal(run, 1.0, 100.0)
    assert wrong.continuous_current_a == pytest.approx(
        right.continuous_current_a, rel=1e-4
    )
    assert wrong.peak_current_a == pytest.approx(
        right.peak_current_a, rel=1e-4
    )
    assert wrong.model.r_ha_k_w == pytest.approx(
        right.model.r_ha_k_w * 0.8, rel=1e-3
    )


def test_the_model_uses_the_current_that_flowed() -> None:
    run = synthetic_run(seed=5)
    steps = current_steps(run)
    assert [start for start, _ in steps] == [0.0, 30.0, 1830.0]
    assert steps[1][1] == pytest.approx(3.5, abs=0.002)


def test_a_fit_that_does_not_converge_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed = SimpleNamespace(success=False, cost=0.0)
    monkeypatch.setattr(
        "motorbench.thermal.optimize.least_squares",
        lambda *args, **kwargs: failed,
    )
    with pytest.raises(RuntimeError, match="did not fit"):
        fit_thermal(synthetic_run(seed=0), 0.8, 100.0)


# The protocol


def short_run(**changes: float) -> tuple[ThermalTest, ListSink]:
    """Run a short test on the simulator, without a run folder."""
    test = ThermalTest(ThermalSettings(heat_min=5, cool_min=2, **changes))
    events = ListSink()
    test.execute(SimBench().rig(), events)
    return test, events


def test_it_reads_a_baseline_then_heats_then_cools() -> None:
    _, events = short_run()
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert [round(r["time_min"], 2) for r in rows] == [
        1.5,
        2.5,
        3.5,
        4.5,
        5.5,
        6.5,
        7.5,
    ]
    assert [r["current_a"] > 1.0 for r in rows] == [True] * 5 + [False] * 2
    readings = sum(
        len(e.states) for e in events.events if isinstance(e, DriveStates)
    )
    assert readings == (30 + 7 * 60) * 4  # every 0.25 s


def test_progress_counts_minutes() -> None:
    _, events = short_run()
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.done for p in progress] == [1, 2, 3, 4, 5, 6, 7]
    assert {p.total for p in progress} == {7}
    assert {p.unit for p in progress} == {"min"}


def test_heating_stops_at_the_ceiling() -> None:
    _, events = short_run(ceiling_c=40.0)
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    heated = [r for r in rows if r["current_a"] > 1.0]
    assert len(heated) == 5  # 35 °C after 5 min: never reached
    _, events = short_run(current_a=5.0, ceiling_c=40.0)
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    heated = [r for r in rows if r["current_a"] > 1.0]
    assert len(heated) < 5  # stopped early
    assert 40.0 <= heated[-1]["temp_c"] < 40.5
    # Audit F71: the minutes count on from the last heated one, cooling
    # still runs its 2 minutes in full, and the total shrinks to match.
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [e.done for e in progress] == list(range(1, len(progress) + 1))
    assert progress[-1].total == len(progress) == len(heated) + 2
    assert [e.message.split(",")[0] for e in progress[-2:]] == ["Cooling"] * 2


def test_settings_follow_decision_11() -> None:
    names = [row.name for row in ThermalTest.params()]
    assert names == [
        "current_a",
        "heat_min",
        "cool_min",
        "ceiling_c",
        "resistance_ohm",
        "rated_c",
    ]
    over = ThermalTest(ThermalSettings(current_a=6.0))  # over the rating
    with pytest.raises(ValueError, match="Heating current must be at most"):
        over.check_limits(BOTWHEEL_LIMITS)
    hot = ThermalTest(ThermalSettings(ceiling_c=105.0, rated_c=110.0))
    with pytest.raises(ValueError, match="at most 100 °C, the motor's temp"):
        hot.check_limits(BOTWHEEL_LIMITS)


def test_its_datasheet_lines_and_headline() -> None:
    result = fit_thermal(synthetic_run(1), 0.8, 100.0)
    summary = ThermalTest().summary(result)
    rows = {row.key: row for row in ThermalTest.datasheet_rows(summary)}
    assert rows["continuous_current_a"].label == (
        "Continuous current (100 °C winding, 25 °C air)"
    )
    assert rows["tau_motor_s"].value == pytest.approx(1944, rel=0.01)
    assert rows["peak_current_20s_a"].label == (
        "Peak current for 20 s (100 °C winding, 25 °C air)"
    )
    assert rows["peak_current_20s_a"].value == pytest.approx(19.67, rel=0.01)
    assert rows["tau_motor_s"].u95 is None
    assert re.fullmatch(
        r"Continuous current 4\.53\d\d ± 0\.00\d\d A \(95%\) at 100 °C;"
        r" time constants 4\d s and 3\d\.\d min",
        ThermalTest().headline(result),
    )


def test_winding_c_is_accurate_at_the_thermal_runaway_singularity() -> None:
    # Audit F70: at the thermal runaway threshold det(A) == 0, inverting
    # A suffers catastrophic cancellation to 0 °C; compare against the
    # exact augmented 3x3 matrix exponential.
    r_sum = BOTWHEEL_MODEL.r_wh_k_w + BOTWHEEL_MODEL.r_ha_k_w
    i_run = math.sqrt(
        1.0
        / (1.5 * BOTWHEEL_MODEL.resistance_ohm * COPPER_COEFF_PER_K * r_sum)
    )
    a, b = BOTWHEEL_MODEL.system(i_run)
    augmented = np.zeros((3, 3))
    augmented[:2, :2] = a
    augmented[:2, 2] = b
    x0 = np.array([BOTWHEEL_MODEL.air_c, BOTWHEEL_MODEL.air_c, 1.0])
    truth_c = float((linalg.expm(augmented * 20.0) @ x0)[0])

    for current_a in (i_run, i_run + 1e-15, i_run + 1e-12):
        computed_c = float(
            BOTWHEEL_MODEL.winding_c(np.array([20.0]), [(0.0, current_a)])[0]
        )
        assert computed_c == pytest.approx(truth_c, abs=1e-6)


def test_winding_c_returns_air_temperature_before_zero() -> None:
    # Audit F70: negative timestamps from read skew must return air_c,
    # never uninitialized array memory.
    values = BOTWHEEL_MODEL.winding_c(
        np.array([-0.05, 0.0, 1.0]), [(0.0, 3.5)]
    )
    assert values[0] == pytest.approx(BOTWHEEL_MODEL.air_c)
    assert values[1] == pytest.approx(BOTWHEEL_MODEL.air_c)
    assert values[2] > BOTWHEEL_MODEL.air_c


def test_fit_thermal_converges_on_high_current_and_fast_heating_motors() -> (
    None
):
    # Audit F70: unconstrained LM raised ZeroDivisionError or
    # LinAlgError on valid 15 A BotWheel runs and faster-heating
    # motors; LM-first with bounded TRF fallback converges cleanly.
    bench = SimBench(seed=1)
    high_settings = ThermalSettings(
        current_a=15.0, heat_min=60, cool_min=30, ceiling_c=90.0
    )
    high_result = ThermalTest(high_settings).run(bench.rig())
    assert high_result.continuous_current_a == pytest.approx(4.54, rel=0.05)

    fast_model = ThermalModel(
        c_w_j_k=20.0,
        c_h_j_k=150.0,
        r_wh_k_w=0.6,
        r_ha_k_w=1.5,
        air_c=25.0,
        resistance_ohm=1.5,
    )
    for current_a in (5.6, 8.0):
        rng = np.random.default_rng(1)
        t_s = np.arange(0.25, 1830.0 + 1e-9, 0.25)
        steps = [(0.0, 0.0), (30.0, current_a), (90.0, 0.0)]
        raw_temp = fast_model.winding_c(t_s, steps)
        # Truncate heating when ceiling is crossed, matching execute().
        heat_mask = (t_s > 30.0) & (t_s <= 90.0)
        hot = np.flatnonzero(heat_mask & (raw_temp >= 90.0))
        off_s = float(t_s[hot[0]]) if hot.size else 90.0
        steps = [(0.0, 0.0), (30.0, current_a), (off_s, 0.0)]
        temp_c = fast_model.winding_c(t_s, steps) + rng.normal(
            0.0, 0.05, t_s.size
        )
        iq_a = np.where((t_s > 30.0) & (t_s <= off_s), current_a, 0.0)
        run = HeatRun(
            t_s=t_s,
            current_a=iq_a,
            temp_c=temp_c,
            heat_on_s=30.0,
            heat_off_s=off_s,
        )
        result = fit_thermal(run, fast_model.resistance_ohm, 100.0)
        assert result.continuous_current_a == pytest.approx(
            fast_model.continuous_current_a(100.0), rel=0.05
        )


def test_the_continuous_currents_interval_is_the_right_size() -> None:
    # Audit F89 (M08): the current goes as the inverse square root of
    # R_wh + R_ha, so its relative interval is half theirs (delta
    # method). Over the same eight noise draws, the errors over the
    # standard errors spread by 1.29; an interval twice as wide would
    # give 0.64.
    truth = BOTWHEEL_MODEL.continuous_current_a(100.0)
    z = []
    for seed in range(8):
        result = fit_thermal(synthetic_run(seed), 0.8, 100.0)
        error = result.continuous_current_a - truth
        z.append(error / (result.continuous_ci95_a / 1.96))
    assert abs(np.mean(z)) < 0.5
    assert 0.8 < np.std(z) < 1.6
