"""Unit tests for the phase resistance and inductance test.

The correction and the averages are checked against known values; the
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

from motorbench.datasheet import BOTWHEEL_PUBLISHED
from motorbench.events import DriveStates, ListSink, Progress, TrialRow
from motorbench.motors import BOTWHEEL as BOTWHEEL_MOTOR
from motorbench.phase import (
    PhaseSettings,
    PhaseTest,
    PhaseTrial,
    analyze_phase,
    plot_phase,
)
from motorbench.procedure import LOCKED_SPEED_RAD_S, Configuration
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench


def test_the_resistance_is_corrected_to_25_c() -> None:
    # Copper's 0.0039 /K: 20 K warmer reads 7.8% more.
    trial = PhaseTrial(0.8 * 1.078, 1.7e-3, 45.0)
    assert trial.resistance_25c_ohm == pytest.approx(0.8)


def test_the_analysis_averages_the_trials() -> None:
    trials = tuple(
        PhaseTrial(r, h, 25.0)
        for r, h in [(0.79, 1.68e-3), (0.80, 1.70e-3), (0.81, 1.72e-3)]
    )
    result = analyze_phase(trials)
    assert result.resistance_ohm == pytest.approx(0.80)
    assert result.inductance_h == pytest.approx(1.70e-3)
    # Student's t with 2 degrees of freedom: 4.303 * 0.01 / sqrt(3).
    assert result.resistance_ci95_ohm == pytest.approx(0.02484, rel=1e-3)


def test_a_measurement_that_isnt_positive_is_an_error() -> None:
    with pytest.raises(ValueError, match="positive"):
        analyze_phase(
            (PhaseTrial(0.0, 1e-3, 25.0), PhaseTrial(0.8, 1e-3, 25.0))
        )


def test_its_datasheet_lines_meet_the_published_values() -> None:
    test = PhaseTest()
    trials = (PhaseTrial(0.8, 1.7e-3, 25.0), PhaseTrial(0.81, 1.72e-3, 26.0))
    summary = test.summary(analyze_phase(trials))
    rows = test.datasheet_rows(summary)
    for row in rows:  # same key and unit as ODrive's table
        spec = BOTWHEEL_PUBLISHED.get(row.key)
        assert spec is not None
        assert row.unit == spec.unit
    assert summary["phase_inductance_mh"] == pytest.approx(1.71)
    assert summary["highest_temp_c"] == 26.0
    assert test.headline(analyze_phase(trials)).startswith("R = 0.80")


def test_settings_follow_decision_17() -> None:
    names = [row.name for row in PhaseTest.params()]
    assert names == ["current_a", "trials"]
    assert PhaseTest().settings_dict()["current_a"] == 2.5
    # Decision 030: the motor's continuous current, not the form,
    # bounds it, and a run above it is refused before anything moves.
    with pytest.raises(ValueError, match="at most 5 A, the motor's cont"):
        PhaseTest(PhaseSettings(current_a=6.0)).check_limits(BOTWHEEL_LIMITS)
    PhaseTest(PhaseSettings(current_a=5.0)).check_limits(BOTWHEEL_LIMITS)


def test_the_rotor_must_stay_locked() -> None:
    assert PhaseTest.configuration is Configuration.LOCKED
    limits = PhaseTest().safety_limits(BOTWHEEL_LIMITS)
    assert limits.max_speed_rad_s == LOCKED_SPEED_RAD_S


def test_a_short_run_measures_each_trial_with_the_drive_off() -> None:
    test = PhaseTest(PhaseSettings(trials=3))
    bench = SimBench()
    events = ListSink()
    trials = test.execute(bench.rig(), events)
    assert len(trials) == 3
    rows = [e.values for e in events.events if isinstance(e, TrialRow)]
    assert [r["trial"] for r in rows] == [1, 2, 3]
    states = [e for e in events.events if isinstance(e, DriveStates)]
    assert len(states) == 3  # one reading after each measurement
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.done for p in progress] == [1, 2, 3]
    temps = [t.temp_c for t in trials]
    assert temps[0] < temps[-1]  # each measurement warms the winding
    assert not bench.drive.enabled
    assert bench.drive.read_state().iq_a == pytest.approx(0.0, abs=0.05)


def test_for_motor_accepts_sub_one_amp_motors() -> None:
    # Audit F55 (decision 3.11 Option 1): lowering current_a minimum
    # to 0.1 A allows motors rated below 1 A continuous.
    small = replace(
        BOTWHEEL_MOTOR.values, continuous_current_a=0.8, peak_current_a=2.0
    )
    settings = PhaseTest.for_motor(small)
    assert settings.current_a == pytest.approx(0.4)


def test_plot_phase_spans_cold_start_temperatures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit F56: plot_phase() must span from cold-start temperatures
    # through 25 °C while keeping [25, 26] °C for default warm trials.
    spans: list[tuple[float, float]] = []

    class RecordingFigure(mpl_figure.Figure):
        def savefig(self, *args: Any, **kwargs: Any) -> None:
            top = self.axes[0]
            curve = top.get_lines()[0]
            xdata = np.asarray(curve.get_xdata(), dtype=float)
            spans.append((float(xdata.min()), float(xdata.max())))
            super().savefig(*args, **kwargs)

    monkeypatch.setattr("motorbench.phase.Figure", RecordingFigure)

    cold = analyze_phase(
        tuple(
            PhaseTrial(0.8 * (1.0 + 0.0039 * (t - 25.0)), 1.7e-3, t)
            for t in (19.5, 19.65, 19.8, 19.95, 20.1)
        )
    )
    plot_phase(cold, tmp_path / "cold.png")
    assert spans[-1][0] <= 19.5
    assert spans[-1][1] >= 25.0

    warm = analyze_phase(
        tuple(
            PhaseTrial(0.8 * (1.0 + 0.0039 * (t - 25.0)), 1.7e-3, t)
            for t in (25.1, 25.3, 25.6)
        )
    )
    plot_phase(warm, tmp_path / "warm.png")
    assert spans[-1] == pytest.approx((25.0, 26.0))


def test_an_infinite_measurement_is_refused_as_not_a_number() -> None:
    # Audit F91: infinity passes the check for a positive value, so it
    # must fail the one for a finite mean.
    with pytest.raises(ValueError, match="not a number"):
        analyze_phase(
            (PhaseTrial(math.inf, 1e-3, 25.0), PhaseTrial(0.8, 1e-3, 25.0))
        )
