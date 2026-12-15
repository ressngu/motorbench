"""The cradle in use: its calibration applied, and its overload guarded.

What a completed cradle calibration found, as later runs apply it
(decision 019), and two decorators on the cradle, as ``SafeDrive`` is
on a drive: one divides each reading by the calibration's sensitivity,
the other stops the run when a reading nears the load cells' full
scale (decision 031; audit item SAF-2). They live here, not with the
calibration test, because the run folder applies them to every cradle
test (audit finding F23).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6
in Codex; reviewed and edited by me.
"""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Self

import numpy as np
from numpy.typing import NDArray

from motorbench.interfaces import Clock, TorqueSensor, TorqueSeries
from motorbench.safety import SafetyStopError


@dataclass(frozen=True)
class CradleCalibration:
    """What a saved calibration found, as later runs apply it.

    Attributes:
        run: The calibration's run folder name.
        sensitivity_pos: Reading per newton-metre, positive torque.
        sensitivity_neg: Reading per newton-metre, negative torque.
        uncertainty_pct: Its expanded uncertainty W (k = 2), the
            largest of either side, relative to the reading.
        low_nm: The smallest torque it was calibrated at.
        high_nm: The largest.
        resolution_nm: The cradle indicator's digital quantization step
            from the rig file, 0.0 when unquantized (audit F30).
    """

    run: str
    sensitivity_pos: float
    sensitivity_neg: float
    uncertainty_pct: float
    low_nm: float
    high_nm: float
    resolution_nm: float = 0.0

    def __post_init__(self) -> None:
        """Check sensitivities, uncertainty and resolution.

        Raises:
            ValueError: If a sensitivity is not positive and finite, or
                the expanded uncertainty or resolution is negative or
                non-finite.
        """
        for sensitivity in (self.sensitivity_pos, self.sensitivity_neg):
            if not (math.isfinite(sensitivity) and sensitivity > 0.0):
                raise ValueError(
                    f"A cradle sensitivity must be positive, not"
                    f" {sensitivity}: check the load cells' wiring and the"
                    " arm's side, then calibrate again."
                )
        if not (
            math.isfinite(self.uncertainty_pct) and self.uncertainty_pct >= 0.0
        ):
            raise ValueError(
                "A cradle calibration's uncertainty must be finite and"
                f" non-negative, not {self.uncertainty_pct}."
            )
        if not (
            math.isfinite(self.resolution_nm) and self.resolution_nm >= 0.0
        ):
            raise ValueError(
                "A cradle calibration's resolution must be finite and"
                f" non-negative, not {self.resolution_nm}."
            )

    @classmethod
    def from_run(
        cls,
        run: str,
        settings: Mapping[str, Any],
        summary: Mapping[str, float],
        resolution_nm: float = 0.0,
    ) -> Self:
        """Read it from a calibration's saved settings and summary.

        Args:
            run: The run folder's name.
            settings: The ``settings`` of its ``run.json``.
            summary: Its ``summary.json``.
            resolution_nm: The rig file's cradle quantization step in
                N·m (audit F30; defaults to 0.0 for older runs).
        """
        top_nm = (
            settings["top_mass_kg"]
            * settings["gravity_m_s2"]
            * settings["arm_mm"]
            / 1000.0
        )
        return cls(
            run=run,
            sensitivity_pos=summary["sensitivity_pos"],
            sensitivity_neg=summary["sensitivity_neg"],
            uncertainty_pct=summary["uncertainty_pct"],
            low_nm=top_nm / settings["steps"],
            high_nm=top_nm,
            resolution_nm=resolution_nm,
        )

    def correct(self, torque_nm: NDArray[np.float64]) -> NDArray[np.float64]:
        """Return tared readings divided by their sign's sensitivity."""
        return np.where(
            torque_nm >= 0.0,
            torque_nm / self.sensitivity_pos,
            torque_nm / self.sensitivity_neg,
        )


class CalibratedTorqueSensor(TorqueSensor):
    """A cradle whose readings come corrected by its calibration.

    A decorator, as ``SafeDrive`` is for drives: the test reads it as
    any torque sensor (decision 019).
    """

    def __init__(
        self, sensor: TorqueSensor, calibration: CradleCalibration
    ) -> None:
        """Wrap a cradle.

        Args:
            sensor: The cradle, read raw.
            calibration: Its calibration.
        """
        self.sensor = sensor
        self.calibration = calibration

    @property
    def history_s(self) -> float:
        """History held by the underlying cradle."""
        return self.sensor.history_s

    def tare(self) -> None:
        """Zero the cradle, which the correction then starts from."""
        self.sensor.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the cradle's samples, corrected."""
        block = self.sensor.read_block(duration_s)
        corrected = self.calibration.correct(block.torque_nm)
        return TorqueSeries(block.t_s, corrected)


OVERLOAD_SHARE = 0.9
"""Share of the load cells' full scale at which a run stops.

The rig plan's limit: the cradle at no more than 90% of full scale, so
an overload never reaches the cells' rating (decision 031).
"""


GUARD_PERIOD_S = 0.1
"""Check the raw history every 100 ms during waits (decision 031)."""


class GuardedTorqueSensor(TorqueSensor):
    """A cradle that stops the run before its load cells overload.

    Each block is read raw, before any calibration, since the cells'
    rating is in raw terms. A sample past ``OVERLOAD_SHARE`` of full
    scale trips the run's latch, which disables every drive, and
    raises (decision 031; audit item SAF-2).
    """

    def __init__(
        self,
        sensor: TorqueSensor,
        full_scale_nm: float,
        trip: Callable[[str], None],
        clock: Clock | None = None,
        timeout_s: float = math.inf,
    ) -> None:
        """Wrap a cradle.

        Args:
            sensor: The cradle, read raw.
            full_scale_nm: The load cells' full scale, as a torque at
                their arm.
            trip: Stops the run with a reason, such as the safety
                latch's ``trip()``.
            clock: The run's clock, to judge a block's age.
            timeout_s: How old a block's newest sample may be before
                the cradle counts as silent (decision 032).
        """
        self.sensor = sensor
        self.limit_nm = OVERLOAD_SHARE * full_scale_nm
        self._full_scale_nm = full_scale_nm
        self._trip = trip
        self._clock = clock
        self._timeout_s = timeout_s
        self._last_check_s = 0.0 if clock is None else clock.now_s()

    def monitor(self, now_s: float) -> None:
        """Check overlapping history without consuming samples (F99)."""
        elapsed_s = now_s - self._last_check_s
        if elapsed_s >= GUARD_PERIOD_S:
            self._last_check_s = now_s
            self.read_block(min(now_s, 2 * GUARD_PERIOD_S))

    @property
    def history_s(self) -> float:
        """History held by the underlying cradle."""
        return self.sensor.history_s

    def tare(self) -> None:
        """Zero the cradle."""
        self.sensor.tare()

    def read_block(self, duration_s: float) -> TorqueSeries:
        """Return the cradle's samples, after checking each one.

        Raises:
            SafetyStopError: If the block is empty when samples were
                requested, contains non-finite samples or timestamps,
                its newest sample is too old or too far ahead of the
                clock, or any sample exceeds the overload limit.
        """
        block = self.sensor.read_block(duration_s)
        if duration_s > 0.0 and block.t_s.size == 0:
            reason = "cradle silent: no samples returned"
            self._trip(reason)
            raise SafetyStopError(reason)
        if not np.isfinite(block.t_s).all():
            reason = "cradle reading has a non-finite timestamp"
            self._trip(reason)
            raise SafetyStopError(reason)
        if not np.isfinite(block.torque_nm).all():
            reason = "cradle reading has a non-finite torque value"
            self._trip(reason)
            raise SafetyStopError(reason)
        if self._clock is not None and block.t_s.size:
            age_s = self._clock.now_s() - float(block.t_s[-1])
            if not age_s <= self._timeout_s:
                reason = (
                    f"cradle silent: its newest sample is {age_s:.3f} s old"
                    f" (limit {self._timeout_s:g} s)"
                )
                self._trip(reason)
                raise SafetyStopError(reason)
            if not -self._timeout_s <= age_s:
                ahead_s = -age_s
                reason = (
                    f"cradle timestamp is {ahead_s:.3f} s ahead of the clock"
                    f" (limit {self._timeout_s:g} s)"
                )
                self._trip(reason)
                raise SafetyStopError(reason)
        peak = float(np.max(np.abs(block.torque_nm), initial=0.0))
        if not peak <= self.limit_nm:
            reason = (
                f"cradle {peak:.2f} N·m is above {self.limit_nm:.3g} N·m,"
                f" 90% of its {self._full_scale_nm:g} N·m full scale"
            )
            self._trip(reason)
            raise SafetyStopError(reason)
        return block
