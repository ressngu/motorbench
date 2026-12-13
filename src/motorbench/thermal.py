"""Thermal test, following Lee et al. (2019), section II-C.

With the rotor locked, hold a constant current until the winding has
warmed, then switch it off and let the motor cool. The drive's
thermistor gives the winding temperature throughout. A two-node
thermal model (winding and housing) is fitted to the whole record by
least squares, which gives the thermal resistances, the time
constants and the continuous current: the current that holds the
winding at its rated temperature in 25 °C air (decision 011). Every
reading is sent out as events, so the run folder keeps them
(decision 005).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import itertools
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray
from scipy import optimize

from motorbench.events import DriveStates, EventSink, Progress, TrialRow
from motorbench.interfaces import DriveState
from motorbench.intervals import t95
from motorbench.params import (
    FromMotor,
    check_params,
    param,
)
from motorbench.procedure import (
    Configuration,
    DatasheetRow,
    LivePlot,
    Rig,
    TestWithSettings,
)
from motorbench.rounding import with_interval
from motorbench.winding import COPPER_COEFF_PER_K, REFERENCE_C

RATING_AIR_C = 25.0
"""Air temperature the continuous current is quoted for."""

PEAK_S = 20.0
"""How long the peak current lasts: Lee et al. (2019, Table I) give the
current that brings the winding to its limit in 20 s."""

BASELINE_S = 30.0
"""Time read with no current, before heating, to start the record."""

BLOCK_S = 60.0
"""Time between progress updates, trial rows and blocks of readings."""


@dataclass(frozen=True)
class ThermalSettings:
    """Test settings. The defaults follow decision 011.

    Attributes:
        current_a: Current held while heating.
        heat_min: Longest heating time.
        cool_min: Cooling time, with no current.
        ceiling_c: Winding temperature at which heating stops early.
        resistance_ohm: Phase resistance at 25 °C, phase to neutral:
            the motor's published value, or the drive's own
            measurement. Only the thermal resistances and capacities
            depend on it.
        rated_c: Winding temperature the continuous current is for.
        state_period_s: Time between drive-state readings.
    """

    # 70% of the continuous rating, so I²t never builds (decision 030).
    current_a: float = param(
        3.5,
        label="Heating current",
        unit="A",
        low=0.1,
        high=200.0,
        motor=FromMotor("continuous_current_a", scale=0.7),
    )
    # Lee et al. record 65 min; the fit needs a good part of the slow
    # time constant, not equilibrium.
    heat_min: int = param(
        60, label="Heating time", unit="min", low=5, high=240
    )
    cool_min: int = param(
        30, label="Cooling time", unit="min", low=0, high=240
    )
    # 10 K below the safety limit, so heating ends before a trip.
    ceiling_c: float = param(
        90.0,
        label="Highest temperature",
        unit="°C",
        low=30.0,
        high=145.0,
        decimals=0,
        motor=FromMotor("max_temp_c", offset=-10.0),
    )
    resistance_ohm: float = param(
        0.8,
        label="Phase resistance at 25 °C",
        unit="Ω",
        low=0.01,
        high=10.0,
        decimals=4,
        motor=FromMotor("phase_resistance_ohm"),
    )
    # The bench's own temperature limit (decision 006).
    rated_c: float = param(
        100.0,
        label="Rated winding temperature",
        unit="°C",
        low=40.0,
        high=155.0,
        decimals=0,
        motor=FromMotor("max_temp_c"),
    )
    # SafeDrive needs a drive call at least every 0.5 s.
    state_period_s: float = 0.25

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits.
        """
        check_params(self)


DEFAULT_SETTINGS = ThermalSettings()
"""The protocol of decision 011."""


@dataclass(frozen=True)
class HeatRun:
    """Everything the test read, for the fit.

    Attributes:
        t_s: Time of each reading, from the start of the baseline.
        current_a: Measured current at each reading.
        temp_c: Winding temperature at each reading.
        heat_on_s: Time the current came on.
        heat_off_s: Time the current went off.
    """

    t_s: NDArray[np.float64]
    current_a: NDArray[np.float64]
    temp_c: NDArray[np.float64]
    heat_on_s: float
    heat_off_s: float


@dataclass(frozen=True)
class ThermalModel:
    """A two-node thermal model of a motor (Lee et al., 2019).

    C_w dT_w/dt = P - (T_w - T_h) / R_wh
    C_h dT_h/dt = (T_w - T_h) / R_wh - (T_h - T_a) / R_ha
    P = 1.5 i^2 R_25 (1 + alpha (T_w - 25 °C))

    Attributes:
        c_w_j_k: Winding heat capacity.
        c_h_j_k: Housing heat capacity.
        r_wh_k_w: Thermal resistance from winding to housing.
        r_ha_k_w: Thermal resistance from housing to air.
        air_c: Air temperature, where the motor starts.
        resistance_ohm: Phase resistance at 25 °C.
    """

    c_w_j_k: float
    c_h_j_k: float
    r_wh_k_w: float
    r_ha_k_w: float
    air_c: float
    resistance_ohm: float

    def system(
        self, current_a: float
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return A and b of dx/dt = A x + b, with x = (T_w, T_h).

        The loss grows with the winding temperature, so with a constant
        current the model is still linear.
        """
        k_w = 1.5 * current_a**2 * self.resistance_ohm
        g_wh = 1.0 / self.r_wh_k_w
        g_ha = 1.0 / self.r_ha_k_w
        a = np.array(
            [
                [
                    (k_w * COPPER_COEFF_PER_K - g_wh) / self.c_w_j_k,
                    g_wh / self.c_w_j_k,
                ],
                [g_wh / self.c_h_j_k, -(g_wh + g_ha) / self.c_h_j_k],
            ]
        )
        b = np.array(
            [
                k_w * (1.0 - COPPER_COEFF_PER_K * REFERENCE_C) / self.c_w_j_k,
                g_ha * self.air_c / self.c_h_j_k,
            ]
        )
        return a, b

    def time_constants_s(self) -> tuple[float, float]:
        """Return the fast and slow time constants with no current."""
        a, _ = self.system(0.0)
        rates = np.sort(-np.linalg.eigvals(a).real)[::-1]
        return float(1.0 / rates[0]), float(1.0 / rates[1])

    def winding_c(
        self,
        t_s: NDArray[np.float64],
        steps: list[tuple[float, float]],
    ) -> NDArray[np.float64]:
        """Return the winding temperature at each time.

        The motor starts at air temperature at t = 0 (and any sample
        before the first step returns ``air_c``). Each step is a
        (start time, current) pair, in order, starting at 0 s; within a
        step the model is linear and is solved in eigen-coordinates
        using ``phi1(z) = expm1(z) / z`` so ``det(A) == 0`` at the
        thermal runaway threshold has no singularity (audit F70).
        """
        out = np.full_like(t_s, self.air_c, dtype=float)
        x = np.array([self.air_c, self.air_c], dtype=float)
        ends = [start for start, _ in steps[1:]] + [math.inf]
        for (start_s, current_a), end_s in zip(steps, ends, strict=True):
            # In eigen-coordinates x = V y, each mode obeys
            # dy_k/dt = lambda_k y_k + c_k, with exact solution
            # y_k(dt) = y0_k + dt * phi1(lambda_k * dt) * slope_k.
            a, b = self.system(current_a)
            rates, vectors = (part.real for part in np.linalg.eig(a))
            y0 = np.linalg.solve(vectors, x)
            forcing = np.linalg.solve(vectors, b)
            slope = rates * y0 + forcing
            inside = (t_s >= start_s) & (t_s < end_s)
            with np.errstate(over="ignore", invalid="ignore"):
                if inside.any():
                    dt = t_s[inside] - start_s
                    z = np.outer(dt, rates)
                    phi = _phi1(z)
                    y = y0 + (dt[:, None] * phi) * slope
                    out[inside] = y @ vectors[0]
                if math.isfinite(end_s):
                    step_dt = end_s - start_s
                    phi_end = _phi1(rates * step_dt)
                    x = vectors @ (y0 + step_dt * phi_end * slope)
        return out

    def continuous_current_a(self, rated_c: float) -> float:
        """Return the current that holds the winding at rated_c.

        In steady state, all the loss crosses both thermal resistances
        to air at RATING_AIR_C.
        """
        rise_k = rated_c - RATING_AIR_C
        heat_per_a2 = (
            1.5
            * self.resistance_ohm
            * (1.0 + COPPER_COEFF_PER_K * (rated_c - REFERENCE_C))
        )
        return math.sqrt(
            rise_k / (heat_per_a2 * (self.r_wh_k_w + self.r_ha_k_w))
        )

    def peak_current_a(
        self, rated_c: float, duration_s: float = PEAK_S
    ) -> float:
        """Return the current that heats the winding to rated_c in time.

        The motor starts at RATING_AIR_C throughout, as for the
        continuous current, and duration_s later the winding reaches
        rated_c (Lee et al., 2019, Sec. III-C).
        """
        start = replace(self, air_c=RATING_AIR_C)
        at = np.array([duration_s])

        def excess_k(current_a: float) -> float:
            return float(start.winding_c(at, [(0.0, current_a)])[0]) - rated_c

        # The continuous current never reaches rated_c, so it is below.
        low = self.continuous_current_a(rated_c)
        high = 2.0 * low
        while excess_k(high) < 0.0:
            high *= 2.0
        return float(optimize.brentq(excess_k, low, high, xtol=1e-9))


@dataclass(frozen=True, eq=False)
class ThermalResult:
    """The fitted model, and the data behind it.

    Attributes:
        model: The fitted model.
        ci95: Half-width of each parameter's 95% interval, by name:
            c_w_j_k, c_h_j_k, r_wh_k_w, r_ha_k_w and air_c.
        continuous_current_a: Current that holds the winding at the
            rated temperature in 25 °C air.
        continuous_ci95_a: Half-width of its 95% interval.
        peak_current_a: Current that takes the winding from 25 °C to the
            rated temperature in 20 s.
        peak_ci95_a: Half-width of its 95% interval.
        rated_c: The rated winding temperature.
        rms_error_k: RMS difference between the readings and the model.
        run: The readings.
        steps: The current steps the model was solved with.
    """

    model: ThermalModel
    ci95: dict[str, float]
    continuous_current_a: float
    continuous_ci95_a: float
    peak_current_a: float
    peak_ci95_a: float
    rated_c: float
    rms_error_k: float
    run: HeatRun
    steps: list[tuple[float, float]]


class ThermalTest(TestWithSettings[HeatRun, ThermalResult, ThermalSettings]):
    """Fit a two-node thermal model to a heat run (Lee et al., 2019)."""

    name = "thermal"
    title = "Thermal model"
    method = (
        "Locked rotor, constant current then cooling, two-node thermal"
        " model fitted to the winding temperature (Lee et al. 2019,"
        " Sec. II-C)"
    )
    live_plot = LivePlot(
        x="time_min",
        y="temp_c",
        x_label="Time (min)",
        y_label="Winding temperature (°C)",
    )
    configuration = Configuration.LOCKED
    trace = "temp_c"

    @classmethod
    def defaults(cls) -> ThermalSettings:
        """Return the settings of decision 011's protocol."""
        return DEFAULT_SETTINGS

    def execute(self, rig: Rig, events: EventSink) -> HeatRun:
        """Read a baseline, heat, then cool, sending out every reading.

        Heating ends early if the winding reaches the ceiling, so the
        safety layer's limit is never reached. The minutes are then
        counted on from the last heated one, so the progress does not
        jump (audit F71).
        """
        s = self.settings
        total = s.heat_min + s.cool_min
        rig.drive.enable()
        start_s = rig.clock.now_s()
        states = self._hold(rig, events, 0.0, BASELINE_S, None)
        on_s = rig.clock.now_s() - start_s
        heated = 0
        for done in range(1, s.heat_min + 1):
            block = self._hold(rig, events, s.current_a, BLOCK_S, s.ceiling_c)
            states += block
            heated = done
            hot = block[-1].temp_c >= s.ceiling_c
            if hot:
                total = done + s.cool_min
            self._report(events, block, start_s, done, total, "Heating")
            if hot:
                break
        off_s = rig.clock.now_s() - start_s
        for number in range(heated + 1, total + 1):
            block = self._hold(rig, events, 0.0, BLOCK_S, None)
            states += block
            self._report(events, block, start_s, number, total, "Cooling")
        return HeatRun(
            t_s=np.array([state.t_s for state in states]) - start_s,
            current_a=np.array([state.iq_a for state in states]),
            temp_c=np.array([state.temp_c for state in states]),
            heat_on_s=on_s,
            heat_off_s=off_s,
        )

    def _hold(
        self,
        rig: Rig,
        events: EventSink,
        current_a: float,
        duration_s: float,
        ceiling_c: float | None,
    ) -> list[DriveState]:
        """Hold a current, reading the drive, and send the readings."""
        rig.drive.set_current(current_a)
        ticker = rig.clock.ticker(self.settings.state_period_s)
        states = []
        for _ in range(round(duration_s / self.settings.state_period_s)):
            ticker.wait()
            states.append(rig.drive.read_state())
            if ceiling_c is not None and states[-1].temp_c >= ceiling_c:
                break
        events.emit(DriveStates(tuple(states)))
        return states

    @staticmethod
    def _report(
        events: EventSink,
        block: list[DriveState],
        start_s: float,
        done: int,
        total: int,
        phase: str,
    ) -> None:
        """Send one trial row and the progress for a finished block."""
        events.emit(
            TrialRow(
                {
                    "time_min": (block[-1].t_s - start_s) / 60.0,
                    "current_a": float(np.mean([s.iq_a for s in block])),
                    "temp_c": block[-1].temp_c,
                }
            )
        )
        events.emit(Progress(done, total, f"{phase}, minute {done}", "min"))

    def analyze(self, data: HeatRun) -> ThermalResult:
        """Fit the two-node model to the heat run."""
        s = self.settings
        return fit_thermal(data, s.resistance_ohm, s.rated_c)

    def summary(self, result: ThermalResult) -> dict[str, float]:
        """Return the model, the continuous current and the fit."""
        m = result.model
        fast_s, slow_s = m.time_constants_s()
        return {
            "continuous_current_a": result.continuous_current_a,
            "continuous_ci95_a": result.continuous_ci95_a,
            "peak_current_20s_a": result.peak_current_a,
            "peak_current_20s_ci95_a": result.peak_ci95_a,
            "rated_c": result.rated_c,
            "tau_winding_s": fast_s,
            "tau_motor_s": slow_s,
            "r_wh_k_w": m.r_wh_k_w,
            "r_wh_ci95_k_w": result.ci95["r_wh_k_w"],
            "r_ha_k_w": m.r_ha_k_w,
            "r_ha_ci95_k_w": result.ci95["r_ha_k_w"],
            "c_w_j_k": m.c_w_j_k,
            "c_w_ci95_j_k": result.ci95["c_w_j_k"],
            "c_h_j_k": m.c_h_j_k,
            "c_h_ci95_j_k": result.ci95["c_h_j_k"],
            "air_c": m.air_c,
            "resistance_ohm": m.resistance_ohm,
            "rms_error_k": result.rms_error_k,
            "max_temp_c": float(result.run.temp_c.max()),
        }

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the continuous current and the thermal model."""
        rated = f"{summary['rated_c']:g} °C winding, {RATING_AIR_C:g} °C air"
        return [
            DatasheetRow(
                "continuous_current_a",
                f"Continuous current ({rated})",
                summary["continuous_current_a"],
                "A",
                summary["continuous_ci95_a"],
            ),
            DatasheetRow(
                "peak_current_20s_a",
                f"Peak current for {PEAK_S:g} s ({rated})",
                summary["peak_current_20s_a"],
                "A",
                summary["peak_current_20s_ci95_a"],
            ),
            DatasheetRow(
                "tau_winding_s",
                "Winding time constant",
                summary["tau_winding_s"],
                "s",
            ),
            DatasheetRow(
                "tau_motor_s",
                "Motor time constant",
                summary["tau_motor_s"],
                "s",
            ),
            DatasheetRow(
                "r_wh_k_w",
                "Thermal resistance, winding to housing",
                summary["r_wh_k_w"],
                "K/W",
                summary["r_wh_ci95_k_w"],
            ),
            DatasheetRow(
                "r_ha_k_w",
                "Thermal resistance, housing to air",
                summary["r_ha_k_w"],
                "K/W",
                summary["r_ha_ci95_k_w"],
            ),
        ]

    def headline(self, result: ThermalResult) -> str:
        """Return the continuous current and the time constants."""
        fast_s, slow_s = result.model.time_constants_s()
        current = with_interval(
            result.continuous_current_a, result.continuous_ci95_a
        )
        return (
            f"Continuous current {current} A (95%) at"
            f" {result.rated_c:g} °C; time constants {fast_s:.0f} s and"
            f" {slow_s / 60.0:.1f} min"
        )

    def plot(self, result: ThermalResult, path: Path) -> None:
        """Save the readings, the model and their difference."""
        plot_thermal(result, path)


NAMES = ("c_w_j_k", "c_h_j_k", "r_wh_k_w", "r_ha_k_w")
"""The fitted parameters that must be positive, fitted as logarithms."""

FIT_LOWER = np.array(
    [
        math.log(1e-2),
        math.log(1e-2),
        math.log(1e-3),
        math.log(1e-3),
        -50.0,
    ]
)
"""Lower physical bounds for bounded TRF fallback in ``fit_thermal()``
(C_w, C_h >= 1e-2 J/K; R_wh, R_ha >= 1e-3 K/W; air_c >= -50 °C;
audit F70).
"""

FIT_UPPER = np.array(
    [
        math.log(1e6),
        math.log(1e6),
        math.log(1e4),
        math.log(1e4),
        100.0,
    ]
)
"""Upper physical bounds for bounded TRF fallback in ``fit_thermal()``
(C_w, C_h <= 1e6 J/K; R_wh, R_ha <= 1e4 K/W; air_c <= 100 °C;
audit F70).
"""


def _phi1(z: NDArray[np.float64]) -> NDArray[np.float64]:
    """Return ``(exp(z) - 1) / z`` accurately near ``z = 0``."""
    small = np.abs(z) <= 1e-8
    safe_z = np.where(small, 1.0, z)
    series = 1.0 + z * (0.5 + z / 6.0)
    with np.errstate(over="ignore", invalid="ignore"):
        ratio = np.expm1(safe_z) / safe_z
    out: NDArray[np.float64] = np.where(small, series, ratio)
    return out


def current_steps(run: HeatRun) -> list[tuple[float, float]]:
    """Return the baseline, heating and cooling as current steps.

    Each step's current is the mean measured current over it, so the
    model uses what flowed, not what was asked for.
    """
    edges = [0.0, run.heat_on_s, run.heat_off_s, math.inf]
    steps = []
    for start_s, end_s in itertools.pairwise(edges):
        inside = (run.t_s > start_s) & (run.t_s <= end_s)
        if inside.any():
            steps.append((start_s, float(run.current_a[inside].mean())))
    return steps


def fit_thermal(
    run: HeatRun, resistance_ohm: float, rated_c: float
) -> ThermalResult:
    """Fit the two-node model to a heat run by least squares.

    Lee et al. (2019) fit the same model with a genetic algorithm;
    least squares on the exact solution gives the same fit plus a
    covariance. It starts from three guesses of the winding's time
    constant and keeps the best fit. The 95% intervals come from the
    covariance, so they cover the readings' noise, not model error.

    Raises:
        RuntimeError: If no fit converges.
    """
    steps = current_steps(run)
    air_c = float(run.temp_c[run.t_s <= run.heat_on_s].mean())
    heat_a = max(abs(current) for _, current in steps)
    heated = run.t_s <= run.heat_off_s
    rise_k = max(float(run.temp_c[heated].max()) - air_c, 0.1)
    loss_w = 1.5 * heat_a**2 * resistance_ohm
    r_total = 1.5 * rise_k / max(loss_w, 1e-9)
    slow_s = max(run.heat_off_s - run.heat_on_s, 60.0) / 2.0

    def model_of(theta: NDArray[np.float64]) -> ThermalModel:
        with np.errstate(over="ignore", under="ignore"):
            c_w, c_h, r_wh, r_ha = np.exp(theta[:4])
        if not all(
            math.isfinite(float(v)) and float(v) > 0.0
            for v in (c_w, c_h, r_wh, r_ha)
        ):
            raise ValueError("Thermal parameters overflowed physical bounds.")
        return ThermalModel(
            float(c_w),
            float(c_h),
            float(r_wh),
            float(r_ha),
            float(theta[4]),
            resistance_ohm,
        )

    def residuals(theta: NDArray[np.float64]) -> NDArray[np.float64]:
        return model_of(theta).winding_c(run.t_s, steps) - run.temp_c

    best: Any = None
    for fast_s in (20.0, 60.0, 200.0):
        # Starting points only: a fifth of the resistance from winding
        # to housing, the rest to the air. The fit moves from them.
        r_wh, r_ha = 0.2 * r_total, 0.8 * r_total
        guess = np.array(
            [
                math.log(fast_s / r_wh),
                math.log(slow_s / r_ha),
                math.log(r_wh),
                math.log(r_ha),
                air_c,
            ]
        )
        fit: Any = None
        try:
            fit = optimize.least_squares(residuals, guess, method="lm")
        except (
            ZeroDivisionError,
            FloatingPointError,
            np.linalg.LinAlgError,
            ValueError,
        ):
            fit = None
        if fit is None or not fit.success:
            clipped = np.clip(guess, FIT_LOWER + 1e-6, FIT_UPPER - 1e-6)
            try:
                fit = optimize.least_squares(
                    residuals,
                    clipped,
                    method="trf",
                    bounds=(FIT_LOWER, FIT_UPPER),
                )
            except (
                ZeroDivisionError,
                FloatingPointError,
                np.linalg.LinAlgError,
                ValueError,
            ):
                fit = None
        if (
            fit is not None
            and fit.success
            and math.isfinite(fit.cost)
            and (best is None or fit.cost < best.cost)
        ):
            best = fit
    if best is None:
        raise RuntimeError(
            "The thermal model did not fit the readings: check that the"
            " motor started at room temperature and that the temperature"
            " readings are steady, then run the test again."
        )

    n, p = len(run.t_s), len(best.x)
    variance = 2.0 * best.cost / (n - p)
    jac = np.asarray(best.jac, dtype=float)  # dense with method="lm"
    cov = np.linalg.pinv(jac.T @ jac) * variance
    t_95 = t95(n - p)
    model = model_of(best.x)
    values = asdict(model)
    ci95 = {
        name: t_95 * values[name] * math.sqrt(cov[i, i])
        for i, name in enumerate(NAMES)
    }
    ci95["air_c"] = t_95 * math.sqrt(cov[4, 4])

    # The continuous current scales as (r_wh + r_ha) ** -0.5, so its
    # relative interval is half that of the sum.
    r_sum = model.r_wh_k_w + model.r_ha_k_w
    grad = np.array([model.r_wh_k_w, model.r_ha_k_w]) / r_sum
    sum_rel_sd = math.sqrt(float(grad @ cov[2:4, 2:4] @ grad))
    continuous_a = model.continuous_current_a(rated_c)

    # The peak current's interval by the delta method: its slope with
    # each fitted logarithm, by a small step.
    peak_a = model.peak_current_a(rated_c)
    step = 1e-4
    slopes = np.array(
        [
            math.log(
                model_of(best.x + step * unit).peak_current_a(rated_c) / peak_a
            )
            / step
            for unit in np.eye(len(best.x))[:4]
        ]
    )
    peak_rel_sd = math.sqrt(float(slopes @ cov[:4, :4] @ slopes))
    return ThermalResult(
        model=model,
        ci95=ci95,
        continuous_current_a=continuous_a,
        continuous_ci95_a=t_95 * continuous_a * sum_rel_sd / 2.0,
        peak_current_a=peak_a,
        peak_ci95_a=t_95 * peak_a * peak_rel_sd,
        rated_c=rated_c,
        rms_error_k=math.sqrt(2.0 * best.cost / n),
        run=run,
        steps=steps,
    )


def plot_thermal(result: ThermalResult, path: Path) -> None:
    """Save the readings with the fitted model, and the difference."""
    run = result.run
    t_min = run.t_s / 60.0
    model_c = result.model.winding_c(run.t_s, result.steps)
    fig = Figure(figsize=(6.4, 5.2), layout="constrained")
    top, bottom = fig.subplots(2, 1, sharex=True, height_ratios=(3, 1))
    for ax in (top, bottom):
        ax.axvspan(
            run.heat_on_s / 60.0,
            run.heat_off_s / 60.0,
            color="C1",
            alpha=0.08,
            lw=0,
        )
        ax.grid(alpha=0.3)
    top.plot(t_min, run.temp_c, color="0.6", lw=1, label="Winding, measured")
    fast_s, slow_s = result.model.time_constants_s()
    top.plot(
        t_min,
        model_c,
        color="C0",
        lw=1.5,
        label=(f"Two-node model: {fast_s:.0f} s and {slow_s / 60.0:.1f} min"),
    )
    top.plot(
        [],
        [],
        " ",
        label=(
            f"Continuous current {result.continuous_current_a:.3f} A"
            f" at {result.rated_c:g} °C"
        ),
    )
    top.set_ylabel("Winding temperature [°C]")
    top.set_title("Thermal model (Lee et al. 2019 method)")
    top.legend(loc="lower right")
    bottom.plot(t_min, run.temp_c - model_c, color="0.4", lw=0.8)
    bottom.set_ylabel("Error [K]")
    bottom.set_xlabel("Time [min] (shaded: current on)")
    fig.savefig(path, dpi=150)
