"""Unit tests for the cradle's resonance (decision 022).

The analysis is checked against a random current put through a known
mode; the protocol, on a short run of the simulator.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
from scipy import signal

from motorbench import cradle_resonance
from motorbench.cradle_resonance import (
    CradleResonanceRun,
    CradleResonanceSettings,
    CradleResonanceTest,
    analyze_resonance,
    flat_ratio,
    mode_gain,
)
from motorbench.events import DriveStates, ListSink, Progress, TorqueSamples
from motorbench.interfaces import (
    Clock,
    DriveState,
    Ticker,
    TorqueSensor,
    TorqueSeries,
)
from motorbench.intervals import t95
from motorbench.procedure import Configuration
from motorbench.safety import BOTWHEEL_LIMITS
from motorbench.sim import SimBench, cradle_mode
from motorbench.sweep import Record

KT = 0.95
"""Torque per amp of the made-up motor."""


def through_mode(natural_hz: float, damping: float) -> CradleResonanceRun:
    """60 s of the default random current, read through a cradle mode.

    A natural frequency of 0 leaves the cradle rigid.
    """
    current = CradleResonanceSettings(record_s=60.0).current_a()
    torque = KT * current
    if natural_hz > 0.0:
        a, b = cradle_mode(natural_hz, damping, 1e-3)
        state, read = np.zeros(2), []
        for u in torque:
            state = a @ state + b * u
            read.append(state[0])
        torque = np.array(read, dtype=np.float64)
    t_s = np.arange(current.size, dtype=np.float64) * 1e-3
    states = tuple(
        DriveState(t, i, 0.0, 0.0, 36.0, 25.0, 0.0)
        for t, i in zip(t_s, current, strict=True)
    )
    record = Record(t_s, current, states)
    return CradleResonanceRun(record, t_s, torque, 200.0)


def test_the_random_current_has_its_rms_and_band() -> None:
    settings = CradleResonanceSettings(rms_current_a=1.5, record_s=20.0)
    current = settings.current_a()
    assert current.size == 21_000  # 1 s to settle, then the recording
    assert np.std(current) == pytest.approx(1.5)
    assert np.array_equal(current, settings.current_a())  # seeded
    f, power = signal.welch(current, 1000.0, nperseg=1024)
    assert power[f > 400.0].max() < 1e-3 * power[f < 100.0].mean()


def test_the_mode_is_one_at_low_frequency_and_peaks_at_resonance() -> None:
    f = np.array([1e-3, 40.0])
    gains = mode_gain(f, 2.0, 40.0, 0.05)
    assert gains == pytest.approx([2.0, 2.0 / (2 * 0.05)], rel=1e-6)


def test_the_flat_band_ends_where_the_gain_strays_by_5_percent() -> None:
    # Lightly damped, the gain rises to 1.05: (1 - r^2)^2 + (2 zeta r)^2
    # = 1 / 1.05^2, at about a fifth of the natural frequency. Damped as
    # Butterworth's 1 / sqrt(1 + r^4), it falls to 0.95 at
    # r^4 = 1 / 0.95^2 - 1.
    zeta = 0.05
    c = 1.0 - 1.0 / 1.05**2
    b = 4 * zeta**2 - 2.0
    u = (-b - math.sqrt(b * b - 4 * c)) / 2.0
    assert flat_ratio(zeta) == pytest.approx(math.sqrt(u), abs=1e-4)
    assert math.sqrt(u) == pytest.approx(0.2, abs=0.02)  # a fifth
    butterworth = (1.0 / 0.95**2 - 1.0) ** 0.25
    assert flat_ratio(1 / math.sqrt(2)) == pytest.approx(butterworth, abs=1e-4)


@pytest.mark.parametrize(
    ("natural_hz", "damping"), [(40.0, 0.05), (25.0, 0.3)]
)
def test_a_known_mode_comes_back(natural_hz: float, damping: float) -> None:
    result = analyze_resonance(through_mode(natural_hz, damping))
    assert result.natural_hz == pytest.approx(natural_hz, rel=2e-3)
    assert result.damping_ratio == pytest.approx(damping, rel=0.03)
    assert result.gain_nm_a == pytest.approx(KT, rel=5e-3)
    expected = flat_ratio(damping) * natural_hz
    assert result.flat_hz == pytest.approx(expected, rel=0.01)
    assert not result.flat_is_lower_bound
    assert result.kept.all()  # no noise: every frequency is coherent


def test_a_rigid_cradle_is_flat_to_the_band_at_least() -> None:
    result = analyze_resonance(through_mode(0.0, 0.0))
    assert math.isnan(result.natural_hz)
    assert result.flat_is_lower_bound
    assert result.flat_hz == pytest.approx(200.0, abs=0.5)
    assert result.gain_nm_a == pytest.approx(KT, rel=1e-3)
    test = CradleResonanceTest()
    summary = test.summary(result)
    assert "natural_hz" not in summary
    labels = [row.label for row in test.datasheet_rows(summary)]
    assert labels[-1] == "Cradle flat within 5% up to at least"
    assert test.headline(result).startswith("No resonance below 200 Hz")


def test_its_datasheet_lines_with_a_mode() -> None:
    rows = CradleResonanceTest.datasheet_rows(
        {
            "gain_nm_a": 0.95,
            "gain_ci95_nm_a": 0.001,
            "flat_hz": 12.1,
            "flat_is_lower_bound": 0.0,
            "natural_hz": 40.0,
            "natural_ci95_hz": 0.01,
            "damping_ratio": 0.05,
            "damping_ci95": 0.0002,
        }
    )
    assert [(r.key, r.from_cradle) for r in rows] == [
        ("cradle_gain_nm_a", True),
        ("cradle_natural_hz", False),
        ("cradle_damping_ratio", False),
        ("cradle_flat_hz", False),
    ]
    assert rows[-1].label == "Cradle flat within 5% up to"


def test_a_short_run_drives_the_current_and_reads_the_cradle() -> None:
    test = CradleResonanceTest(CradleResonanceSettings(record_s=10.0))
    bench = SimBench()
    events = ListSink()
    run = test.execute(bench.rig(), events)
    assert len(run.record.states) == 10_000
    assert run.torque_nm.size == 10_000
    blocks = [e for e in events.events if isinstance(e, TorqueSamples)]
    assert len(blocks) == 10  # one for each second
    sent = [e for e in events.events if isinstance(e, DriveStates)]
    assert sum(len(e.states) for e in sent) == 11_000  # with settling
    progress = [e for e in events.events if isinstance(e, Progress)]
    assert [p.unit for p in progress] == ["s"] * 10
    assert progress[-1].done == progress[-1].total == 10
    iq = np.array([s.iq_a for s in run.record.states])
    assert np.std(iq) == pytest.approx(1.0, rel=0.2)  # the drive's lag


def test_it_runs_locked_with_the_speed_held_down() -> None:
    assert CradleResonanceTest.configuration is Configuration.LOCKED
    assert CradleResonanceTest.calibrated_cradle
    limits = CradleResonanceTest().safety_limits(BOTWHEEL_LIMITS)
    assert limits.max_speed_rad_s == 2.0


class CountingClock(Clock):
    """Forwards every call and counts how many tickers are created."""

    def __init__(self, inner: Clock) -> None:
        super().__init__()
        self.inner = inner
        self.tickers = 0

    @property
    def real_time(self) -> bool:
        return self.inner.real_time

    def now_s(self) -> float:
        return self.inner.now_s()

    def wait(self, duration_s: float) -> None:
        self.inner.wait(duration_s)

    def ticker(self, period_s: float) -> Ticker:
        self.tickers += 1
        return self.inner.ticker(period_s)


class OverlappingTorque(TorqueSensor):
    """Returns older samples on each read to test deduplication."""

    def __init__(self, inner: TorqueSensor) -> None:
        self.inner = inner

    def tare(self) -> None:
        self.inner.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        return self.inner.read_block(duration_s + 0.05)


def test_execute_uses_one_continuous_ticker_and_deduplicates_torque() -> None:
    # Audit F68: one continuous Ticker across settling and recording
    # avoids per-chunk phase resets, and overlapping torque blocks are
    # deduplicated so torque_t_s stays strictly monotonic.
    test = CradleResonanceTest(CradleResonanceSettings(record_s=10.0))
    bench = SimBench(seed=1)
    clock = CountingClock(bench.clock)
    rig = replace(
        bench.rig(), clock=clock, torque=OverlappingTorque(bench.torque_sensor)
    )
    run = test.execute(rig, ListSink())
    assert clock.tickers == 1
    assert np.all(np.diff(run.torque_t_s) > 0.0)
    assert run.torque_nm.size == 10_000


def test_analyze_resonance_resamples_across_seams_and_duplicate_times() -> (
    None
):
    # Audit F68: periodic 4 ms seams in drive timestamps and duplicate
    # torque timestamps are deduplicated and resampled onto a uniform
    # 1 ms grid before Welch, preserving coherence and damping accuracy.
    clean = through_mode(40.0, 0.05)
    t_full = clean.record.t_s
    # Drop 4 samples at every 1 s chunk boundary to simulate 4 ms USB
    # read_block stalls while torque keeps continuous (plus duplicated)
    # timestamps.
    keep = (np.arange(t_full.size) % 1000) < 996
    states = tuple(
        s for s, k in zip(clean.record.states, keep, strict=True) if k
    )
    gapped_record = Record(t_full[keep], clean.record.command[keep], states)
    dup_t = np.concatenate([clean.torque_t_s[:10], clean.torque_t_s])
    dup_y = np.concatenate([clean.torque_nm[:10], clean.torque_nm])
    gapped = CradleResonanceRun(gapped_record, dup_t, dup_y, clean.band_hz)
    result = analyze_resonance(gapped)
    assert result.kept.mean() > 0.95
    assert result.natural_hz == pytest.approx(40.0, rel=3e-3)
    assert result.damping_ratio == pytest.approx(0.05, rel=0.05)


def test_fewer_than_four_coherent_frequencies_raise_runtime_error() -> None:
    # Audit F68: zero torque (0 coherent bins) or 3 coherent bins must
    # raise a clear RuntimeError instead of argmax ValueError or
    # ZeroDivisionError.
    clean = through_mode(0.0, 0.0)
    zero_torque = replace(clean, torque_nm=np.zeros_like(clean.torque_nm))
    with pytest.raises(RuntimeError, match="coherence"):
        analyze_resonance(zero_torque)

    # Band of 1.5 Hz leaves exactly 3 bins (0.488, 0.977, 1.465 Hz),
    # below the 4 needed for 3 parameters plus 1 degree of freedom.
    three_bins = replace(clean, band_hz=1.5)
    with pytest.raises(RuntimeError, match="coherence"):
        analyze_resonance(three_bins)


def test_failed_fit_or_refit_falls_back_to_flat_gain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Audit F68: check fit.success and re-evaluate seen after refit so a
    # non-converged fit or out-of-band refit never reports a bogus mode.
    import motorbench.cradle_resonance as module

    clean = through_mode(40.0, 0.05)
    real_fit = module.fit_mode

    def failed_fit(
        frequencies_hz: np.ndarray,
        gains: np.ndarray,
        guess: np.ndarray,
        bounds: tuple[list[float], list[float]],
    ) -> tuple[np.ndarray, np.ndarray, int, bool]:
        params, cov, dof, _ = real_fit(frequencies_hz, gains, guess, bounds)
        return params, cov, dof, False

    monkeypatch.setattr(module, "fit_mode", failed_fit)
    failed = analyze_resonance(clean)
    assert math.isnan(failed.natural_hz)

    calls = 0

    def out_of_band_refit(
        frequencies_hz: np.ndarray,
        gains: np.ndarray,
        guess: np.ndarray,
        bounds: tuple[list[float], list[float]],
    ) -> tuple[np.ndarray, np.ndarray, int, bool]:
        nonlocal calls
        calls += 1
        params, cov, dof, ok = real_fit(frequencies_hz, gains, guess, bounds)
        if calls == 2:
            params = params.copy()
            params[1] = 250.0  # above fk[-1]
        return params, cov, dof, ok

    monkeypatch.setattr(module, "fit_mode", out_of_band_refit)
    refit_out = analyze_resonance(clean)
    assert calls == 2
    assert math.isnan(refit_out.natural_hz)


def test_rigid_cradle_uses_direct_kept_gain_ci() -> None:
    # Audit F68: when no resonance lies inside the kept band, gain CI
    # comes directly from the kept flat gains rather than the
    # ill-conditioned 3-parameter covariance (1.87x inflated before).
    test = CradleResonanceTest()
    bench = SimBench(seed=1)
    result = test.analyze(test.execute(bench.rig(), ListSink()))
    assert math.isnan(result.natural_hz)
    hk = np.abs(result.response[result.kept])
    direct_ci = t95(hk.size - 1) * float(hk.std(ddof=1)) / math.sqrt(hk.size)
    assert result.gain_ci95_nm_a == pytest.approx(direct_ci, rel=1e-6)
    assert result.gain_ci95_nm_a < 0.00016


def test_a_modes_intervals_are_students_t_on_the_fits_covariance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Audit F89 (M06): with a mode, each half-width is Student's t for
    # the fit's degrees of freedom times the square root of the
    # covariance's diagonal, the gain's on its logarithm. The fit's own
    # covariance and degrees of freedom are replaced by known ones.
    real = cradle_resonance.fit_mode

    def with_known_covariance(*args: Any) -> Any:
        params, _, _, ok = real(*args)
        return params, np.diag([1e-6, 4e-4, 1e-8]), 17, ok

    monkeypatch.setattr(cradle_resonance, "fit_mode", with_known_covariance)
    result = analyze_resonance(through_mode(40.0, 0.05))
    assert result.natural_ci95_hz == pytest.approx(t95(17) * 0.02)
    assert result.damping_ci95 == pytest.approx(t95(17) * 1e-4)
    assert result.gain_ci95_nm_a == pytest.approx(
        t95(17) * result.gain_nm_a * 1e-3
    )
    # Audit F90: the headline then names the mode with its intervals.
    headline = CradleResonanceTest().headline(result)
    assert headline.startswith("Resonance 39.990 ± 0.042 Hz, damping ratio")
    assert "flat within 5% to 8.8 Hz" in headline
