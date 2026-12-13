"""Unit tests for the cogging test's settings, profile and analysis.

The passes are made up from a known cogging waveform, so each check
compares the analysis with the answer it should find.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest
from numpy.typing import NDArray

from motorbench.cogging import (
    ANGLE_BINS,
    DEFAULT_SETTINGS,
    SPEED_CAP_RAD_S,
    CoggingResult,
    CoggingSettings,
    CoggingTest,
    Pass,
    analyze_cogging,
    angle_profile,
    order_amplitudes,
    plot_cogging,
    speed_profile,
)
from motorbench.cradle import CalibratedTorqueSensor, CradleCalibration
from motorbench.driven import rpm
from motorbench.events import NULL_SINK
from motorbench.interfaces import (
    AngleSeries,
    Clock,
    MotorDrive,
    ShaftEncoder,
    TorqueSensor,
    TorqueSeries,
)
from motorbench.intervals import t95
from motorbench.params import ParamField
from motorbench.procedure import Configuration, Rig
from motorbench.safety import ABSORBER_LIMITS
from motorbench.sim import DEFAULT_MEASUREMENT, SimBench, SimClock

ORDER = 270  # the BotWheel's expected cogging order (decision 008)
AMPLITUDE_NM = 0.025

type Wave = tuple[tuple[int, float, float], ...]
"""Cogging as (order, amplitude, phase) terms."""

BOTWHEEL_LIKE: Wave = ((ORDER, AMPLITUDE_NM, 0.0),)


def make_pass(
    direction: int = 1,
    trial: int = 1,
    *,
    cogging: Wave = BOTWHEEL_LIKE,
    speed_rpm: float = 1.0,
    revolutions: float = 1.0,
    drag_nm: float = 0.0,
    offset_nm: float = 0.0,
    noise_nm: float = 0.0,
    ripple: float = 0.0,
    counts: int = 2**14,
    seed: int = 0,
) -> Pass:
    """A pass sampled at 1 kHz, with the encoder in whole counts.

    ``ripple`` makes the speed swing by that fraction at 4.5 Hz, as
    cogging makes it on the rig; the angle still comes from the
    encoder.
    """
    speed_rad_s = rpm(speed_rpm)
    duration_s = revolutions * 60.0 / speed_rpm + 0.01
    t_s = np.arange(round(duration_s * 1000)) / 1000.0
    swing_rad_s = 2.0 * math.pi * 4.5
    travel_rad = speed_rad_s * t_s + (
        ripple * speed_rad_s / swing_rad_s * np.sin(swing_rad_s * t_s)
    )
    angle_rad = 0.3 + direction * travel_rad
    torque_nm = np.full(t_s.size, offset_nm - direction * drag_nm)
    for order, amplitude, phase in cogging:
        torque_nm -= amplitude * np.sin(order * angle_rad + phase)
    noise = np.random.default_rng(seed).normal(0.0, noise_nm, t_s.size)
    count_rad = 2.0 * math.pi / counts
    return Pass(
        trial=trial,
        direction=direction,
        torque=TorqueSeries(t_s=t_s + 10.0, torque_nm=torque_nm + noise),
        angle=AngleSeries(
            t_s=t_s + 10.0,
            angle_rad=np.round(angle_rad / count_rad) * count_rad,
        ),
    )


def dragged_pass(
    direction: int, trial: int, viscous_nm_s_rad: float, swing: float = 0.6
) -> Pass:
    """A pass whose speed ripples with the angle, read with its drag.

    As cogging ripples the speed on the rig, the speed swings at the
    cogging order the same way in both directions: 1 rpm times the
    direction, plus ``swing``, 60% by default, of 1 rpm times cos(270
    angle + 1). The angle at
    each time comes from integrating dt = d(angle) / speed. The cradle
    reads the cogging less the viscous drag on the speed.
    """
    mean_rad_s = rpm(1.0)

    def speed_at(angle_rad: NDArray[np.float64]) -> NDArray[np.float64]:
        return mean_rad_s * (
            direction + swing * np.cos(ORDER * angle_rad + 1.0)
        )

    path_rad = 0.3 + direction * np.linspace(0.0, 2.0 * math.pi + 0.01, 2**21)
    step_s = np.abs(np.diff(path_rad)) / np.abs(speed_at(path_rad[:-1]))
    path_s = np.concatenate([[0.0], np.cumsum(step_s)])
    t_s = np.arange(int(path_s[-1] * 1000)) / 1000.0
    angle_rad = np.interp(t_s, path_s, path_rad)
    torque_nm = -AMPLITUDE_NM * np.sin(ORDER * angle_rad)
    torque_nm -= viscous_nm_s_rad * speed_at(angle_rad)
    count_rad = 2.0 * math.pi / 2**14
    return Pass(
        trial=trial,
        direction=direction,
        torque=TorqueSeries(t_s=t_s + 10.0, torque_nm=torque_nm),
        angle=AngleSeries(
            t_s=t_s + 10.0,
            angle_rad=np.round(angle_rad / count_rad) * count_rad,
        ),
    )


def both_ways(trials: int = 3, **kwargs: Any) -> list[Pass]:
    """A forward then a reverse pass for each trial."""
    return [
        make_pass(direction, trial, seed=2 * trial + direction, **kwargs)
        for trial in range(1, trials + 1)
        for direction in (1, -1)
    ]


def amplitude_at(profile: NDArray[np.float64], order: int) -> float:
    return float(order_amplitudes(profile)[order])


def rms_difference(a: NDArray[np.float64], b: NDArray[np.float64]) -> float:
    return float(np.sqrt(np.mean((a - b) ** 2)))


# Settings


def test_window_starts_from_decision_008s_protocol() -> None:
    values = {row.name: row.value for row in CoggingTest.params()}
    assert values == {
        "speed_rpm": 1.0,
        "revolutions": 1,
        "trials": 3,
        "settle_s": 2.0,
        "band_hz": 10.0,
    }
    assert CoggingTest.from_params(values).settings == DEFAULT_SETTINGS


@pytest.mark.parametrize("row", CoggingTest.params(), ids=lambda row: row.name)
def test_form_limits_are_exactly_what_the_settings_accept(
    row: ParamField,
) -> None:
    # Lecture 19, slide 20: limits are defined once, in the model.
    p = row.param
    for value in (p.low, p.high):
        CoggingTest.from_params({row.name: value})
    step = 1 if row.whole else 1e-9
    for value in (p.low - step, p.high + step):
        with pytest.raises(ValueError, match=p.label):
            CoggingTest.from_params({row.name: value})


@pytest.mark.parametrize(
    ("speed_rpm", "band_hz", "max_order"),
    [
        (1.0, 10.0, 600),  # keeps order 540, twice the cogging order
        (2.0, 10.0, 300),
        (0.5, 100.0, ANGLE_BINS // 2 - 1),  # no finer than the bins
    ],
)
def test_orders_kept_are_the_cradles_band_at_the_test_speed(
    speed_rpm: float, band_hz: float, max_order: int
) -> None:
    settings = CoggingSettings(speed_rpm=speed_rpm, band_hz=band_hz)
    assert settings.max_order == max_order


def test_run_record_has_the_cutoff_and_the_bins() -> None:
    record = CoggingTest().settings_dict()
    assert record["max_order"] == 600
    assert record["angle_bins"] == ANGLE_BINS


def test_the_absorber_is_capped_near_the_test_speed() -> None:
    limits = CoggingTest().absorber_safety_limits(ABSORBER_LIMITS)
    assert limits.max_speed_rad_s == SPEED_CAP_RAD_S
    assert rpm(5.0) < SPEED_CAP_RAD_S < 2.0 * rpm(5.0) + 0.01
    assert limits.peak_current_a == ABSORBER_LIMITS.peak_current_a


# The angle profile


def test_profile_is_the_torque_at_each_angle() -> None:
    profile = angle_profile(make_pass(), revolutions=1)
    assert profile.size == ANGLE_BINS
    # A bin averages over its width, which loses sinc(270 / 8192),
    # under 0.2%.
    expected_nm = AMPLITUDE_NM * np.sinc(ORDER / ANGLE_BINS)
    assert amplitude_at(profile, ORDER) == pytest.approx(expected_nm, rel=1e-3)


def test_uneven_speed_does_not_move_the_profile() -> None:
    # Decision 008: cogging makes the speed swing, so the angle must be
    # measured. Taking it from time, as if the speed were steady,
    # smears the cogging away.
    steady = angle_profile(make_pass(), revolutions=1)
    uneven = make_pass(ripple=0.8)
    measured = angle_profile(uneven, revolutions=1)
    assert rms_difference(measured, steady) < 0.01 * AMPLITUDE_NM
    t_s = uneven.torque.t_s - uneven.torque.t_s[0]
    from_time = replace(
        uneven,
        angle=AngleSeries(
            t_s=uneven.angle.t_s, angle_rad=0.3 + rpm(1.0) * t_s
        ),
    )
    smeared = angle_profile(from_time, revolutions=1)
    assert amplitude_at(smeared, ORDER) < 0.9 * AMPLITUDE_NM


def test_the_speed_profile_holds_the_encoders_speed_by_angle() -> None:
    # 10% at 4.5 Hz is 10% at order 270 of the angle at 1 rpm; one
    # count a sample or less, but the bins and the order average it.
    record = dragged_pass(1, 1, 0.0)
    speed = speed_profile(record, revolutions=1)
    assert speed.mean() == pytest.approx(rpm(1.0), rel=0.01)
    assert amplitude_at(speed, ORDER) == pytest.approx(
        0.6 * rpm(1.0), rel=0.02
    )


def test_the_drag_on_the_speed_ripple_is_recorded_to_take_out() -> None:
    # Audit F12: the cradle reads the cogging less b times the speed,
    # and averaging the directions leaves b times the ripple. Adding it
    # back, as phasors, gives what the same passes read without drag.
    b = 0.0025

    def analyzed(viscous_nm_s_rad: float) -> CoggingResult:
        passes = [
            dragged_pass(direction, trial, viscous_nm_s_rad)
            for trial in (1, 2)
            for direction in (1, -1)
        ]
        return analyze_cogging(passes, DEFAULT_SETTINGS)

    without, result = analyzed(0.0), analyzed(b)
    assert result.dominant_amplitude_nm < 0.995 * without.dominant_amplitude_nm
    ripple = complex(
        result.speed_ripple_rad_s, result.speed_ripple_quadrature_rad_s
    )
    assert abs(ripple) == pytest.approx(0.6 * rpm(1.0), rel=0.02)
    corrected = abs(result.dominant_amplitude_nm + b * ripple)
    assert corrected == pytest.approx(without.dominant_amplitude_nm, rel=1e-4)
    summary = CoggingTest().summary(result)
    assert summary["speed_ripple_rad_s"] == result.speed_ripple_rad_s
    assert summary["speed_ripple_ci95_rad_s"] >= 0.0


def test_only_whole_revolutions_count() -> None:
    # A second after the first revolution, the torque jumps: none of
    # it counts.
    record = make_pass(revolutions=1.3)
    extra = record.torque.t_s > record.torque.t_s[0] + 61.0
    jumped = record.torque.torque_nm + np.where(extra, 1.0, 0.0)
    profile = angle_profile(
        replace(
            record,
            torque=TorqueSeries(t_s=record.torque.t_s, torque_nm=jumped),
        ),
        revolutions=1,
    )
    assert np.abs(profile).max() < 1.01 * AMPLITUDE_NM


def test_reverse_passes_give_the_same_profile() -> None:
    forward = angle_profile(make_pass(1), revolutions=1)
    reverse = angle_profile(make_pass(-1), revolutions=1)
    assert rms_difference(forward, reverse) < 0.01 * AMPLITUDE_NM


@pytest.mark.parametrize(
    ("revolutions", "counts"),
    [(0.9, 2**14), (1.0, 2**12)],
    ids=["short pass", "coarse encoder"],
)
def test_a_bin_without_samples_is_refused(
    revolutions: float, counts: int
) -> None:
    record = make_pass(revolutions=revolutions, counts=counts)
    with pytest.raises(ValueError, match="no samples"):
        angle_profile(record, revolutions=1)


def test_counts_on_a_bins_edge_land_in_their_own_bin() -> None:
    # At 5 rpm the 14-bit encoder moves one or two counts a sample,
    # and every other count sits exactly on a bin's edge.
    angle_profile(make_pass(speed_rpm=5.0), revolutions=1)


# The analysis


def test_the_average_is_cogging_and_half_the_difference_is_drag() -> None:
    # Leitner et al. (2020): cogging doesn't change with direction,
    # drag does, and cogging averages to zero over a revolution.
    result = analyze_cogging(
        both_ways(drag_nm=0.06, offset_nm=0.05), DEFAULT_SETTINGS
    )
    assert result.dominant_order == ORDER
    assert result.dominant_amplitude_nm == pytest.approx(
        AMPLITUDE_NM, rel=3e-3
    )
    assert result.drag_nm == pytest.approx(0.06)
    assert result.offset_nm == pytest.approx(0.05, abs=1e-5)
    assert result.cogging_nm.mean() == pytest.approx(0.0, abs=1e-12)


def test_peak_to_peak_is_over_the_whole_revolution() -> None:
    # IEEE Std 1812: largest minus smallest over one revolution.
    wave: Wave = ((ORDER, 0.02, 0.0), (2 * ORDER, 0.01, 0.7), (3, 0.004, 0.0))
    result = analyze_cogging(both_ways(cogging=wave), DEFAULT_SETTINGS)
    angle_rad = np.linspace(0.0, 2.0 * math.pi, 2_000_000)
    truth_nm = np.zeros_like(angle_rad)
    for order, amplitude, phase in wave:
        truth_nm -= amplitude * np.sin(order * angle_rad + phase)
    assert result.peak_to_peak_nm == pytest.approx(np.ptp(truth_nm), rel=5e-3)
    assert result.amplitude_nm[2] == pytest.approx(0.004, rel=1e-3)  # order 3


def test_orders_above_the_cradles_band_are_dropped() -> None:
    # Order 900 at 1 rpm is 15 Hz, past the cradle's 10 Hz.
    wave: Wave = ((ORDER, 0.02, 0.0), (900, 0.01, 0.0))
    result = analyze_cogging(both_ways(cogging=wave), DEFAULT_SETTINGS)
    assert result.orders[-1] == 600
    assert result.peak_to_peak_nm == pytest.approx(0.04, rel=5e-3)
    assert result.above_band_order == 900
    expected_nm = 0.01 * np.sinc(900 / ANGLE_BINS)  # the bin's width
    assert result.above_band_nm == pytest.approx(expected_nm, rel=1e-3)


def test_noise_averages_down_and_the_interval_covers_the_trials() -> None:
    # 5 mN·m of noise per sample, as in the simulator.
    passes = both_ways(noise_nm=0.005)
    result = analyze_cogging(passes, DEFAULT_SETTINGS)
    assert result.dominant_amplitude_nm == pytest.approx(
        AMPLITUDE_NM, rel=0.01
    )
    assert 0.0 < result.dominant_ci95_nm < 0.01 * AMPLITUDE_NM
    assert result.peak_to_peak_nm == pytest.approx(2 * AMPLITUDE_NM, rel=0.05)


def test_headline_gives_cogging_its_order_and_drag() -> None:
    result = analyze_cogging(both_ways(drag_nm=0.06), DEFAULT_SETTINGS)
    headline = CoggingTest().headline(result)
    assert headline.startswith("Cogging = 0.0499 N·m peak to peak")
    # Noiseless trials agree past the sixth digit (decision 009 note).
    assert "(order 270: 0.0249557 ± < 0.00000005 N·m, 95%)" in headline
    assert headline.endswith("drag = 0.0600 N·m")


def test_headline_says_when_cogging_is_above_the_band() -> None:
    # 5 rpm puts order 270 at 22.5 Hz: the test should run slower.
    settings = CoggingSettings(speed_rpm=5.0)
    result = analyze_cogging(both_ways(speed_rpm=5.0), settings)
    assert result.above_band_order == ORDER
    assert "Order 270 is larger but above" in CoggingTest().headline(result)


def test_plot_saves_a_file(tmp_path: Path) -> None:
    path = tmp_path / "plot.png"
    plot_cogging(analyze_cogging(both_ways(), DEFAULT_SETTINGS), path)
    assert path.stat().st_size > 0


# Running


def test_execute_needs_the_absorber_and_the_encoder() -> None:
    clock = SimClock(lambda dt_s: None, dt_s=0.01)
    rig = Rig(
        drive=Mock(spec=MotorDrive),
        torque=Mock(spec=TorqueSensor),
        clock=clock,
    )
    with pytest.raises(ValueError, match="absorber and the encoder"):
        CoggingTest().execute(rig, NULL_SINK)


class StuckEncoder(ShaftEncoder):
    """An encoder whose shaft never turns: the coupling has slipped."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def read_block(self, duration_s: float) -> AngleSeries:
        n = round(duration_s * 1000)
        t_s = self._clock.now_s() - np.arange(n)[::-1] / 1000.0
        return AngleSeries(t_s=t_s, angle_rad=np.zeros(n))


def test_a_slipping_coupling_stops_the_test() -> None:
    # The absorber turns but the shaft between the motors doesn't.
    bench = SimBench(configuration=Configuration.DRIVEN)
    rig = replace(bench.rig(), encoder=StuckEncoder(bench.clock))
    settings = CoggingSettings(speed_rpm=5.0, trials=2, settle_s=0.5)
    with pytest.raises(RuntimeError, match="check the coupling"):
        CoggingTest(settings).run(rig)
    assert bench.absorber_drive is not None
    assert not bench.absorber_drive.enabled  # run() turned it off


def test_cogging_tares_the_cradle_before_enabling_the_absorber() -> None:
    # Audit F53 (decision 019): CoggingTest must tare the cradle before
    # enabling the absorber so readings obey the tared contract.
    bench = SimBench(configuration=Configuration.DRIVEN, seed=1)
    rig = bench.rig()
    order: list[str] = []
    real_tare = rig.torque.tare
    absorber = bench.absorber_drive
    assert absorber is not None
    real_enable = absorber.enable

    def spy_tare() -> None:
        order.append("tare")
        real_tare()

    def spy_enable() -> None:
        order.append("enable")
        real_enable()

    rig.torque.tare = spy_tare  # type: ignore[method-assign]
    absorber.enable = spy_enable  # type: ignore[method-assign]
    settings = CoggingSettings(speed_rpm=5.0, trials=2, settle_s=0.5)
    CoggingTest(settings).execute(rig, NULL_SINK)
    assert order == ["tare", "enable"]


def test_cogging_with_asymmetric_cradle_calibration_matches_zero_offset() -> (
    None
):
    # Audit F53 (decision 019): with S+ != S- and a 0.50 N·m raw cradle
    # offset, taring removes the asymmetric-sensitivity bias.
    cal = CradleCalibration(
        run="cal",
        sensitivity_pos=1.02,
        sensitivity_neg=0.98,
        uncertainty_pct=0.1,
        low_nm=1.0,
        high_nm=7.0,
    )
    settings = CoggingSettings(speed_rpm=2.0, trials=2, settle_s=0.5)

    def run_with_offset(offset_nm: float) -> CoggingResult:
        measurement = replace(
            DEFAULT_MEASUREMENT,
            torque_offset_nm=offset_nm,
            torque_noise_nm=0.0,
        )
        bench = SimBench(
            configuration=Configuration.DRIVEN,
            measurement=measurement,
            seed=1,
        )
        rig = bench.rig()
        calibrated = replace(
            rig, torque=CalibratedTorqueSensor(rig.torque, cal)
        )
        return CoggingTest(settings).run(calibrated)

    reference = run_with_offset(0.0)
    with_offset = run_with_offset(0.50)
    assert with_offset.dominant_amplitude_nm == pytest.approx(
        reference.dominant_amplitude_nm, rel=5e-3
    )
    assert with_offset.drag_nm == pytest.approx(reference.drag_nm, rel=5e-3)
    assert abs(with_offset.offset_nm) < 0.002


def test_the_intervals_are_students_t_over_the_trials() -> None:
    # Audit F89 (M07): the amplitude's and the speed ripple's
    # half-widths are Student's t for 3 trials less 1 times the standard
    # error of the trials' values. Here each trial's cogging differs by
    # 1% and its speed ripple by 10%, without noise, so the spread is
    # known.
    scale = (0.99, 1.0, 1.01)
    passes = [
        make_pass(
            direction,
            trial,
            cogging=((ORDER, AMPLITUDE_NM * scale[trial - 1], 0.0),),
        )
        for trial in (1, 2, 3)
        for direction in (1, -1)
    ]
    result = analyze_cogging(passes, DEFAULT_SETTINGS)
    amplitude_ci = t95(2) * float(np.std(scale, ddof=1)) / math.sqrt(3.0)
    assert result.dominant_ci95_nm == pytest.approx(
        amplitude_ci * result.dominant_amplitude_nm, rel=0.02
    )
    swings = (0.54, 0.6, 0.66)
    rippled = [
        dragged_pass(direction, trial, 0.0, swings[trial - 1])
        for trial in (1, 2, 3)
        for direction in (1, -1)
    ]
    result = analyze_cogging(rippled, DEFAULT_SETTINGS)
    # Within 5%: a swing this large ripples the speed by a little more
    # than its share.
    ripple_ci = t95(2) * float(np.std(swings, ddof=1)) / math.sqrt(3.0)
    assert result.speed_ripple_ci95_rad_s == pytest.approx(
        ripple_ci / 0.6 * abs(result.speed_ripple_rad_s), rel=0.05
    )


def test_the_nyquist_order_is_not_doubled() -> None:
    # Audit F57: with an even number of bins, the order at the Nyquist
    # frequency has one bin of the spectrum, as the mean does, so a
    # unit cosine there has amplitude 1, not 2.
    alternating = np.cos(math.pi * np.arange(8192))
    assert order_amplitudes(alternating)[-1] == pytest.approx(1.0)
    assert order_amplitudes(np.full(8192, 0.5))[0] == pytest.approx(0.5)
