"""Unit tests for the back-EMF test's settings, estimator, plan and fit.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from motorbench.back_emf import (
    DEFAULT_SETTINGS,
    SPEED_CAP_RAD_S,
    BackEmfSettings,
    BackEmfTest,
    Trial,
    fit_back_emf,
    fundamental,
    measure_trial,
    plot_back_emf,
)
from motorbench.driven import rpm
from motorbench.events import NULL_SINK
from motorbench.interfaces import (
    DriveState,
    MotorDrive,
    TorqueSensor,
    VoltageSeries,
)
from motorbench.intervals import t95
from motorbench.motors import BOTWHEEL as BOTWHEEL_MOTOR
from motorbench.params import ParamField
from motorbench.procedure import Rig
from motorbench.safety import ABSORBER_LIMITS, BOTWHEEL_LIMITS
from motorbench.sim import SimClock

POLE_PAIRS = 15
KE = 2.0 * 0.951 / math.sqrt(3.0)  # the BotWheel's, decision 007


def waveform(
    speed_rad_s: float,
    *,
    duration_s: float = 3.0,
    rate_hz: int = 1000,
    fifth: float = 0.04,
    seventh: float = 0.02,
    noise_v: float = 0.0,
) -> VoltageSeries:
    """V_AB at a steady speed, sampled at the requested rate."""
    t_s = np.arange(round(duration_s * rate_hz)) / rate_hz + 10.0
    e = POLE_PAIRS * speed_rad_s * t_s + 0.3  # any phase
    voltage_v = (
        KE
        * speed_rad_s
        * (np.sin(e) + fifth * np.sin(5 * e) + seventh * np.sin(7 * e))
    )
    noise = np.random.default_rng(0).normal(0.0, noise_v, t_s.size)
    return VoltageSeries(t_s=t_s, voltage_v=voltage_v + noise)


# Settings


def test_window_starts_from_decision_007s_protocol() -> None:
    values = {row.name: row.value for row in BackEmfTest.params()}
    assert values == {
        "trials": 3,
        "settle_s": 2.0,
        "record_s": 3.0,
        "pole_pairs": 15,  # shown since decision 030 (audit F2)
        "seed": 0,
    }
    assert BackEmfTest.from_params(values).settings == DEFAULT_SETTINGS
    speeds_rpm = [
        round(v * 60 / (2 * math.pi)) for v in DEFAULT_SETTINGS.speeds_rad_s
    ]
    assert speeds_rpm == list(range(25, 201, 25))  # the rig plan's B3


@pytest.mark.parametrize("row", BackEmfTest.params(), ids=lambda row: row.name)
def test_form_limits_are_exactly_what_the_settings_accept(
    row: ParamField,
) -> None:
    # Lecture 19, slide 20: limits are defined once, in the model.
    p = row.param
    for value in (p.low, p.high):
        BackEmfTest.from_params({row.name: value})
    step = 1 if row.whole else 1e-9
    for value in (p.low - step, p.high + step):
        with pytest.raises(ValueError, match=p.label):
            BackEmfTest.from_params({row.name: value})


@pytest.mark.parametrize(
    ("speeds_rad_s", "message"),
    [
        ((5.0, 10.0, 24.0), "at or below 220 rpm"),
        ((5.0, 10.0, 10.0), "three"),
        ((0.0, 5.0, 10.0), "positive"),
        ((0.1, 5.0, 10.0), "one electrical period"),
    ],
)
def test_settings_refuse_speeds_the_test_cant_use(
    speeds_rad_s: tuple[float, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        BackEmfSettings(speeds_rad_s=speeds_rad_s)


def test_plan_runs_every_speed_both_ways_in_a_seeded_order() -> None:
    plan = BackEmfTest().plan()
    speeds = DEFAULT_SETTINGS.speeds_rad_s
    assert sorted(plan) == sorted([*speeds, *(-v for v in speeds)] * 3)
    assert plan == BackEmfTest().plan()
    other = BackEmfTest(BackEmfSettings(seed=1)).plan()
    assert other != plan


def test_the_absorber_is_capped_and_nothing_else_changes() -> None:
    limits = BackEmfTest().absorber_safety_limits(ABSORBER_LIMITS)
    assert limits.max_speed_rad_s == SPEED_CAP_RAD_S
    assert limits.peak_current_a == ABSORBER_LIMITS.peak_current_a


# The estimator (decision 007's first three tests)


def test_fft_recovers_a_known_amplitude_with_harmonics_and_noise() -> None:
    speed_rad_s = rpm(137.0)  # not a whole number of samples per period
    voltage = waveform(speed_rad_s, noise_v=0.05)
    amplitude_v, thd, _, _ = fundamental(voltage, speed_rad_s, POLE_PAIRS)
    assert amplitude_v == pytest.approx(KE * speed_rad_s, rel=1e-3)
    assert thd == pytest.approx(math.hypot(0.04, 0.02), abs=2e-3)


def test_rms_reads_high_where_the_fundamental_does_not() -> None:
    # Bojoi & Armando: the result must be the fundamental. RMS * sqrt 2
    # reads high by sqrt(1 + THD²): 2.9% for this waveform.
    speed_rad_s = rpm(100.0)
    voltage = waveform(speed_rad_s, fifth=0.20, seventh=0.14)
    true_v = KE * speed_rad_s
    thd = math.hypot(0.20, 0.14)
    rms_peak_v = math.sqrt(2.0) * float(np.sqrt(np.mean(voltage.voltage_v**2)))
    assert rms_peak_v / true_v == pytest.approx(
        math.sqrt(1 + thd**2), rel=1e-3
    )
    amplitude_v, _, _, _ = fundamental(voltage, speed_rad_s, POLE_PAIRS)
    assert amplitude_v == pytest.approx(true_v, rel=1e-3)


@pytest.mark.parametrize(
    ("speed_rpm", "duration_s", "periods"),
    [
        (25.0, 3.0, 15),  # one revolution of 2.4 s fits: 15 periods
        (200.0, 3.0, 150),  # ten revolutions fit
        (20.0, 2.5, 12),  # no whole revolution: whole periods only
    ],
)
def test_record_is_trimmed_to_whole_periods(
    speed_rpm: float, duration_s: float, periods: int
) -> None:
    speed_rad_s = rpm(speed_rpm)
    voltage = waveform(speed_rad_s, duration_s=duration_s)
    amplitude_v, _, used, _ = fundamental(voltage, speed_rad_s, POLE_PAIRS)
    assert used == periods
    assert amplitude_v == pytest.approx(KE * speed_rad_s, rel=1e-3)


@pytest.mark.parametrize(
    ("speed_rpm", "rate_hz", "top"),
    [
        (20.0, 1000, 40),
        (100.0, 1000, 19),
        (200.0, 1000, 9),
        (200.0, 3600, 35),
        (200.0, 4000, 39),
        (200.0, 5000, 40),
    ],
)
def test_the_thd_counts_only_harmonics_below_nyquist(
    speed_rpm: float, rate_hz: int, top: int
) -> None:
    # Decision 007 and Lecture 20, slide 14: at 200 rpm, the 40th
    # harmonic is 2 kHz. At 4 kHz it lies exactly at Nyquist.
    speed_rad_s = rpm(speed_rpm)
    _, thd, _, counted = fundamental(
        waveform(speed_rad_s, rate_hz=rate_hz), speed_rad_s, POLE_PAIRS
    )
    assert counted == top
    assert thd == pytest.approx(math.hypot(0.04, 0.02), abs=1e-3)


@pytest.mark.parametrize("rate_hz", [100, 200])
def test_a_record_too_slow_for_the_second_harmonic_is_refused(
    rate_hz: int,
) -> None:
    # Decision 007: the second harmonic at 100 Hz needs over 200 Hz.
    speed_rad_s = rpm(200.0)
    with pytest.raises(ValueError, match=r"second harmonic.*more than four"):
        fundamental(
            waveform(speed_rad_s, rate_hz=rate_hz), speed_rad_s, POLE_PAIRS
        )


def test_record_shorter_than_one_period_is_refused() -> None:
    voltage = waveform(rpm(25.0), duration_s=0.1)  # a period is 0.16 s
    with pytest.raises(ValueError, match="one electrical period"):
        fundamental(voltage, rpm(25.0), POLE_PAIRS)


def test_speed_is_the_encoders_travel_over_the_recording() -> None:
    states = [
        DriveState(t_s, 0.0, 99.0, 5.0 + 2.0 * t_s, 36.0, 25.0, 0.0)
        for t_s in (0.1, 0.2, 3.0)
    ]
    trial = measure_trial(2.0, states, waveform(2.0), POLE_PAIRS)
    assert trial.speed_rad_s == pytest.approx(2.0)  # not the 99 estimate


# The fit


def line_trials(ke_forward: float, ke_reverse: float) -> list[Trial]:
    """Two trials per speed and direction, scattered about lines."""
    trials = []
    for speed_rad_s in (5.0, 10.0, 15.0, 20.0):
        for sign, ke in ((1.0, ke_forward), (-1.0, ke_reverse)):
            for scatter_v in (-0.01, 0.01):
                trials.append(
                    Trial(
                        commanded_rad_s=sign * speed_rad_s,
                        speed_rad_s=sign * speed_rad_s,
                        amplitude_v=ke * speed_rad_s + scatter_v,
                        thd=0.05,
                        periods=15,
                    )
                )
    return trials


def test_fit_recovers_ke_and_what_follows_from_it() -> None:
    result = fit_back_emf(line_trials(KE, KE))
    assert result.ke_ll_v_s_rad == pytest.approx(KE)
    assert result.intercept_v == pytest.approx(0.0, abs=1e-9)
    # Decision 007: Kt = (sqrt 3 / 2) ke_ll, and the BotWheel's
    # published Kt and Kv come back.
    assert result.kt_nm_a == pytest.approx(0.951)
    assert result.kv_rpm_v == pytest.approx(8.70, abs=0.01)
    assert result.ke_vrms_krpm == pytest.approx(81.3, abs=0.05)
    assert result.thd == pytest.approx(0.05)


def test_the_thd_averages_trials_that_count_the_same_harmonics() -> None:
    # A fast trial counts to the 9th and reads 0.04; slow ones count to
    # the 40th and read more. Averaging both would name neither.
    trials = [
        replace(t, thd=0.04, top_harmonic=9)
        if abs(t.commanded_rad_s) == 20.0
        else replace(t, thd=0.06)
        for t in line_trials(KE, KE)
    ]
    result = fit_back_emf(trials)
    assert result.top_harmonic == 9
    assert result.thd == pytest.approx(0.04)
    row = BackEmfTest.datasheet_rows(BackEmfTest().summary(result))[-1]
    assert row.label == "Back-EMF distortion (THD to harmonic 9)"


def test_fit_gives_each_direction_its_own_slope() -> None:
    result = fit_back_emf(line_trials(1.10, 1.09))
    assert result.ke_forward_v_s_rad == pytest.approx(1.10)
    assert result.ke_reverse_v_s_rad == pytest.approx(1.09)
    assert result.ke_ll_v_s_rad == pytest.approx(1.095)
    assert result.kt_ci95_nm_a == pytest.approx(
        math.sqrt(3.0) / 2.0 * result.ke_ci95_v_s_rad
    )


def test_headline_gives_ke_with_its_interval_then_kt() -> None:
    result = fit_back_emf(line_trials(KE, KE))
    headline = BackEmfTest().headline(result)
    assert headline.startswith("ke = 1.09812 ± ")
    assert "Kt = 0.9510 N·m/A" in headline


def test_plot_saves_a_file(tmp_path: Path) -> None:
    path = tmp_path / "plot.png"
    plot_back_emf(fit_back_emf(line_trials(KE, KE)), path)
    assert path.stat().st_size > 0


# Running


def test_execute_needs_the_absorber_and_the_voltage() -> None:
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    rig = Rig(
        drive=Mock(spec=MotorDrive),
        torque=Mock(spec=TorqueSensor),
        clock=clock,
    )
    with pytest.raises(ValueError, match="absorber and the voltage"):
        BackEmfTest().execute(rig, NULL_SINK)


def test_motor_specific_speed_cap_protects_higher_kt_motor() -> None:
    # Audit F55 (decision 3.11 Option 1): BackEmfTest bounds speeds so
    # ke_ll * w <= 0.8 * min_bus_v, refuses unsafe speeds in
    # check_limits(), and never raises a slower absorber's speed limit.
    motor = replace(
        BOTWHEEL_MOTOR.values,
        ke_v_s_rad=1.732,
        phase_resistance_ohm=0.15,
        continuous_current_a=5.0,
        peak_current_a=15.0,
    )
    cap_rad_s = 0.8 * BOTWHEEL_LIMITS.min_bus_v / motor.ke_v_s_rad
    scaled = BackEmfTest.for_motor(motor)
    assert max(scaled.speeds_rad_s) <= cap_rad_s
    BackEmfTest(scaled).check_limits(BOTWHEEL_LIMITS, motor)

    # BotWheel's 200 rpm default hits 36.3 V > 32 V on this motor.
    with pytest.raises(ValueError, match="back-EMF"):
        BackEmfTest().check_limits(BOTWHEEL_LIMITS, motor)

    absorber = BackEmfTest(scaled).absorber_safety_limits(
        ABSORBER_LIMITS, motor
    )
    assert absorber.max_speed_rad_s == pytest.approx(cap_rad_s)
    assert absorber.max_speed_rad_s < SPEED_CAP_RAD_S
    # A slower absorber's own limit is never raised.
    slow_absorber = replace(ABSORBER_LIMITS, max_speed_rad_s=10.0)
    capped_slow = BackEmfTest().absorber_safety_limits(slow_absorber)
    assert capped_slow.max_speed_rad_s == 10.0


def test_the_interval_is_students_t_on_the_slopes_standard_error() -> None:
    # Audit F89 (M04): the slope's standard error written out (any
    # regression text, such as Montgomery and Runger, Sec. 11-4), with
    # Student's t for the 8 averages less 2. The forward slope is 1.10
    # and the reverse 1.09, so the averages scatter about one line.
    result = fit_back_emf(line_trials(1.10, 1.09))
    x = np.array([5.0, 10.0, 15.0, 20.0] * 2)
    y = np.concatenate([1.10 * x[:4], 1.09 * x[:4]])
    sxx = float(np.sum((x - x.mean()) ** 2))
    slope = float(np.sum((x - x.mean()) * (y - y.mean())) / sxx)
    residual = y - y.mean() - slope * (x - x.mean())
    standard_error = math.sqrt(float(residual @ residual) / 6.0 / sxx)
    assert result.ke_ci95_v_s_rad == pytest.approx(t95(6) * standard_error)
    assert result.kt_ci95_nm_a == pytest.approx(
        math.sqrt(3.0) / 2.0 * t95(6) * standard_error
    )
