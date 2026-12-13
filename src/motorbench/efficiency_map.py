"""Efficiency map and torque-speed envelope (decision 020).

In the loaded configuration the absorber holds each of a set of speeds
while the motor's drive ramps its current to each of a set of levels,
as Hsieh et al. (2023, Sec. 2.2) map a motor: the driving machine
holds the speed, and the motor under test is current-controlled. The
output power is the cradle's torque times the speed (their Eq. 3), and
the input power is the bus voltage times the bus current (Eq. 2), so
the efficiency is the motor's and its drive's together. Where the drive
cannot reach the current it is asked for, its voltage limit sets the
envelope. The nominal speed is where that limit cuts the continuous
current: the rated working point, in maxon's terms. Every reading is
sent out as events, so the run folder keeps them (decision 005).

Each point's efficiency, the peak efficiency, the nominal speed and its
torque carry 95% intervals from the means of contiguous sub-windows of
each hold, the blocking method for readings correlated in time (GUM,
Sec. 4.2.7; Flyvbjerg and Petersen 1989); the nominal point adds its
linear interpolation's error (audit F24).

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed
and edited by me.
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray

from motorbench.driven import AbsorberSpeed, rpm
from motorbench.events import (
    DriveStates,
    EventSink,
    Progress,
    TorqueSamples,
    TrialRow,
)
from motorbench.interfaces import DriveState, TorqueSeries
from motorbench.intervals import combined_u95, mean_ci
from motorbench.motors import MotorValues
from motorbench.params import (
    FromMotor,
    Param,
    check_params,
    floor_decimals,
    for_motor,
    param,
)
from motorbench.procedure import (
    Configuration,
    DatasheetRow,
    LivePlot,
    Rig,
    TestWithSettings,
)

STATE_PERIOD_S = 0.01
"""Time between commands and readings.

The drive sends its bus current every 10 ms on the rig (decision 016).
"""

CURRENT_RAMP_A_S = 10.0
"""How fast the motor's current command changes.

Stepped by 6 A at 20 rpm, the simulated shaft swings to 8.7 times the
held speed before the absorber's speed loop catches it; ramped at
10 A/s, to 2.4 times. Lee et al. (2019, Sec. II-A) ramp their drive
over 1 s too.
"""

SATURATED = 0.98
"""Share of the command below which a point's current is held down.

Such a point is on the envelope: the drive's voltage limit held it.
"""

MIN_INPUT_W = 1.0
"""Bus power below which a point gets no efficiency.

Dividing by almost nothing would magnify the noise.
"""

BLOCKS = 5
"""Sub-windows each point's recording is split into for its interval.

The cradle's and the drive's readings within one hold are correlated in
time, so their scatter about the mean understates the mean's
uncertainty (GUM, Sec. 4.2.7). The means of contiguous blocks much
longer than the correlation time are close to independent, and their
scatter gives the mean's (Flyvbjerg and Petersen 1989): five blocks of
0.2 s at the defaults, against the speed loop's 12.8 Hz bandwidth, with
4 degrees of freedom (audit F24).
"""


@dataclass(frozen=True)
class MapBlock:
    """One sub-window's means at a point (audit F24).

    Attributes:
        speed_rad_s: The mean speed the motor's drive read.
        iq_a: The mean current it reached.
        torque_nm: The cradle's mean torque.
        input_w: Mean bus voltage times bus current.
    """

    speed_rad_s: float
    iq_a: float
    torque_nm: float
    input_w: float

    @property
    def efficiency(self) -> float:
        """Output over input, or NaN below ``MIN_INPUT_W``."""
        if self.input_w < MIN_INPUT_W:
            return math.nan
        return self.torque_nm * self.speed_rad_s / self.input_w


@dataclass(frozen=True)
class EfficiencyMapSettings:
    """Test settings. The defaults follow decision 020.

    Attributes:
        low_speed_rpm: The lowest speed held.
        high_speed_rpm: The highest; below the no-load speed, 244 rpm
            on a 36 V bus, or the motor can only brake.
        speed_step_rpm: Between speeds.
        current_step_a: Between currents, from one step up.
        top_current_a: The largest current asked for. The absorber
            must hold its torque: 6 A is 5.7 N·m, within its 7.17 N·m
            peak.
        continuous_current_a: The motor's continuous current, which
            sets the nominal point: ODrive's 5 A for the BotWheel.
        settle_s: Time at each current before recording.
        record_s: Time averaged for each point.
        rest_s: Time at zero current after each point, so the
            absorber's I²t and the winding recover.
    """

    low_speed_rpm: float = param(
        20.0, label="Lowest speed", unit="rpm", low=5.0, high=250.0
    )
    high_speed_rpm: float = param(
        240.0, label="Highest speed", unit="rpm", low=5.0, high=260.0
    )
    speed_step_rpm: float = param(
        20.0, label="Speed step", unit="rpm", low=5.0, high=100.0
    )
    current_step_a: float = param(
        1.0, label="Current step", unit="A", low=0.1, high=5.0
    )
    top_current_a: float = param(
        6.0, label="Top current", unit="A", low=0.5, high=15.0
    )
    # The motor file's (decision 030).
    continuous_current_a: float = param(
        5.0,
        label="Continuous current",
        unit="A",
        low=0.1,
        high=200.0,
        motor=FromMotor("continuous_current_a"),
    )
    settle_s: float = param(
        0.5, label="Settling time", unit="s", low=0.1, high=10.0
    )
    record_s: float = param(
        1.0, label="Recording time", unit="s", low=0.2, high=10.0
    )
    rest_s: float = param(
        4.0, label="Rest between points", unit="s", low=0.0, high=60.0
    )

    def __post_init__(self) -> None:
        """Check the settings before anything runs.

        Raises:
            ValueError: If a parameter is outside its limits, or the
                highest speed is below the lowest.
        """
        check_params(self)
        if self.high_speed_rpm < self.low_speed_rpm:
            raise ValueError("The highest speed must not be below the lowest.")

    def speeds_rad_s(self) -> list[float]:
        """Return the speeds held, lowest first."""
        span = self.high_speed_rpm - self.low_speed_rpm
        count = math.floor(span / self.speed_step_rpm + 1e-9) + 1
        return [
            rpm(self.low_speed_rpm + k * self.speed_step_rpm)
            for k in range(count)
        ]

    def currents_a(self) -> list[float]:
        """Return the currents asked for at each speed, lowest first.

        Whole steps up to the top current, and the top current itself.
        """
        count = math.floor(self.top_current_a / self.current_step_a + 1e-9)
        levels = [self.current_step_a * k for k in range(1, count + 1)]
        if not levels or levels[-1] < self.top_current_a - 1e-9:
            levels.append(self.top_current_a)
        return levels


DEFAULT_SETTINGS = EfficiencyMapSettings()
"""The protocol of decision 020."""


@dataclass(frozen=True)
class MapPoint:
    """One point of the map, averaged over its recording.

    Attributes:
        command_rad_s: The speed the absorber held.
        command_a: The current the motor's drive was asked for.
        speed_rad_s: The mean speed the motor's drive read.
        iq_a: The mean current it reached.
        torque_nm: The cradle's mean torque: the shaft's output.
        input_w: Mean bus voltage times bus current.
        output_w: Torque times speed.
        temp_c: The winding's temperature at the end.
        bus_v: The mean bus voltage: the map holds for it (decision
            028).
        blocks: The means of each of ``BLOCKS`` sub-windows, for the
            intervals; none for a recording too short to split.
    """

    command_rad_s: float
    command_a: float
    speed_rad_s: float
    iq_a: float
    torque_nm: float
    input_w: float
    output_w: float
    temp_c: float
    bus_v: float
    blocks: tuple[MapBlock, ...] = ()

    @property
    def efficiency(self) -> float:
        """Output over input, or NaN below ``MIN_INPUT_W``."""
        if self.input_w < MIN_INPUT_W:
            return math.nan
        return self.output_w / self.input_w

    @property
    def efficiency_ci95(self) -> float:
        """Half of the efficiency's 95% interval, or NaN without one.

        Student's t over the sub-windows' efficiencies (audit F24).
        """
        found = mean_ci([block.efficiency for block in self.blocks])
        return math.nan if found is None else found[1]

    @property
    def saturated(self) -> bool:
        """Whether the voltage limit held the current down."""
        return self.iq_a < SATURATED * self.command_a

    def row(self) -> dict[str, float]:
        """Return the point as a row of ``trials.csv``."""
        values = {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name != "blocks"
        }
        return {
            **values,
            "efficiency_pct": 100.0 * self.efficiency,
            "efficiency_ci95_pct": 100.0 * self.efficiency_ci95,
            "saturated": float(self.saturated),
        }


def measure_point(
    command_rad_s: float,
    command_a: float,
    states: Sequence[DriveState],
    torque: TorqueSeries,
) -> MapPoint:
    """Average one point's readings: Hsieh et al.'s Eqs. 2 and 3.

    Args:
        command_rad_s: The speed held.
        command_a: The current asked for.
        states: The motor's drive's readings over the recording.
        torque: The cradle's samples over the recording.
    """
    speed = float(np.mean([s.speed_rad_s for s in states]))
    torque_nm = float(np.mean(torque.torque_nm))
    return MapPoint(
        command_rad_s=command_rad_s,
        command_a=command_a,
        speed_rad_s=speed,
        iq_a=float(np.mean([s.iq_a for s in states])),
        torque_nm=torque_nm,
        input_w=float(np.mean([s.vbus_v * s.ibus_a for s in states])),
        output_w=torque_nm * speed,
        temp_c=states[-1].temp_c,
        bus_v=float(np.mean([s.vbus_v for s in states])),
        blocks=split_blocks(states, torque),
    )


def split_blocks(
    states: Sequence[DriveState], torque: TorqueSeries
) -> tuple[MapBlock, ...]:
    """Return the means over each of ``BLOCKS`` contiguous sub-windows.

    The drive's readings and the cradle's samples are each split into
    blocks of equal count, which cover the same times since each is
    sampled evenly over the recording. A recording with fewer readings
    than blocks gives none (audit F24).
    """
    if len(states) < BLOCKS or torque.torque_nm.size < BLOCKS:
        return ()
    by_state = np.array(
        [(s.speed_rad_s, s.iq_a, s.vbus_v * s.ibus_a) for s in states]
    )
    return tuple(
        MapBlock(
            speed_rad_s=float(part[:, 0].mean()),
            iq_a=float(part[:, 1].mean()),
            torque_nm=float(samples.mean()),
            input_w=float(part[:, 2].mean()),
        )
        for part, samples in zip(
            np.array_split(by_state, BLOCKS),
            np.array_split(torque.torque_nm, BLOCKS),
            strict=True,
        )
    )


@dataclass(frozen=True)
class EfficiencyMapRun:
    """Everything the map recorded.

    Attributes:
        points: Each point, in the order run.
        continuous_current_a: The motor's continuous current.
    """

    points: tuple[MapPoint, ...]
    continuous_current_a: float


@dataclass(frozen=True)
class EfficiencyMapResult:
    """The map, its envelope and its nominal point.

    Attributes:
        points: Every point.
        envelope: At each speed, the point at the top current.
        continuous_current_a: The motor's continuous current.
        nominal_speed_rad_s: Where the envelope's current falls to the
            continuous current; NaN if it does not within the map.
        nominal_torque_nm: The torque there; NaN likewise.
        peak: The point of highest efficiency, or None.
        temp_range_c: Highest less lowest temperature at the points.
        bus_v: The points' mean bus voltage, which the map holds for
            (decision 028).
        bus_range_v: Highest less lowest bus voltage at the points.
        nominal_speed_ci95_rad_s: Half of the nominal speed's 95%
            interval; NaN without one (audit F24).
        nominal_torque_ci95_nm: The same for the torque there.
    """

    points: tuple[MapPoint, ...]
    envelope: tuple[MapPoint, ...]
    continuous_current_a: float
    nominal_speed_rad_s: float
    nominal_torque_nm: float
    peak: MapPoint | None
    temp_range_c: float
    bus_v: float
    bus_range_v: float
    nominal_speed_ci95_rad_s: float = math.nan
    nominal_torque_ci95_nm: float = math.nan


class EfficiencyMapTest(
    TestWithSettings[
        EfficiencyMapRun, EfficiencyMapResult, EfficiencyMapSettings
    ]
):
    """Map the efficiency, the envelope and the nominal speed."""

    name = "efficiency_map"
    needs_torque = True
    title = "Efficiency map and envelope"
    method = (
        "Loaded: the absorber holds each speed while the motor's current"
        " steps up; efficiency is the cradle's torque times speed over"
        " bus voltage times bus current, and the voltage limit gives the"
        " envelope and the nominal speed (Hsieh et al. 2023, Sec. 2.2,"
        " Eqs. 2-3; Lee et al. 2019, Sec. II-A)"
    )
    live_plot = LivePlot(
        x="speed_rad_s",
        y="torque_nm",
        x_label="Speed (rpm)",
        y_label="Torque (N·m)",
        x_scale=1.0 / rpm(1.0),
    )
    configuration = Configuration.LOADED
    calibrated_cradle = True

    @classmethod
    def defaults(cls) -> EfficiencyMapSettings:
        """Return the settings of decision 020's protocol."""
        return DEFAULT_SETTINGS

    @classmethod
    def for_motor(cls, motor: MotorValues | None) -> EfficiencyMapSettings:
        """Return the protocol for a motor (decision 030; audit F69).

        Sets the continuous current from the motor file and scales the
        top current to 1.2 times the continuous current, capped by the
        motor's peak current and the parameter's upper limit, while
        keeping ``top_current_a >= continuous_current_a`` valid.
        """
        if motor is None:
            return DEFAULT_SETTINGS
        settings = for_motor(DEFAULT_SETTINGS, motor)
        top_field = next(
            f
            for f in fields(EfficiencyMapSettings)
            if f.name == "top_current_a"
        )
        top_param: Param = top_field.metadata["param"]
        scaled = min(
            1.2 * motor.continuous_current_a,
            motor.peak_current_a,
            top_param.high,
        )
        top_a = max(top_param.low, floor_decimals(scaled, top_param.decimals))
        return replace(settings, top_current_a=top_a)

    def execute(self, rig: Rig, events: EventSink) -> EfficiencyMapRun:
        """Hold each speed, and ramp the current to each level there.

        The cradle is tared with both drives off. At each point the
        current ramps up, settles and is recorded, then ramps back to
        zero for the rest. Both drives are read every 10 ms throughout.

        Raises:
            ValueError: If the rig has no absorber; ``check_rig``
                refuses that first.
        """
        if rig.absorber is None:  # check_rig makes this unreachable
            raise ValueError("The efficiency map needs the absorber.")
        s = self.settings
        speeds, currents = s.speeds_rad_s(), s.currents_a()
        total = len(speeds) * len(currents)
        rig.tare()
        absorber = AbsorberSpeed(rig.absorber, rig, STATE_PERIOD_S, events)
        absorber.drive.enable()
        rig.drive.enable()
        rig.drive.set_current(0.0)
        points: list[MapPoint] = []
        for speed in speeds:
            states = absorber.ramp_to(speed) + absorber.hold(s.settle_s)
            events.emit(DriveStates(tuple(states)))
            for current in currents:
                states = absorber.ramp_motor_current(current, CURRENT_RAMP_A_S)
                states += absorber.hold(s.settle_s)
                recorded = absorber.hold(s.record_s)
                torque = rig.torque.read_block(s.record_s)
                events.emit(TorqueSamples(torque))
                after = absorber.ramp_motor_current(0.0, CURRENT_RAMP_A_S)
                after += absorber.hold(s.rest_s)
                events.emit(DriveStates((*states, *recorded, *after)))
                point = measure_point(speed, current, recorded, torque)
                points.append(point)
                events.emit(TrialRow(point.row()))
                message = f"{speed / rpm(1.0):.0f} rpm, {current:.3g} A"
                events.emit(Progress(len(points), total, message, "points"))
        events.emit(DriveStates(tuple(absorber.ramp_to(0.0))))
        return EfficiencyMapRun(tuple(points), s.continuous_current_a)

    def analyze(self, data: EfficiencyMapRun) -> EfficiencyMapResult:
        """Find the envelope, the nominal point and the peak."""
        return analyze_map(data)

    def summary(self, result: EfficiencyMapResult) -> dict[str, float]:
        """Return the nominal point, the peak efficiency and the extent.

        A value the map does not reach is left out. The bus voltage is
        part of the result (decision 028).
        """
        r = result
        summary = {
            "points": float(len(r.points)),
            "envelope_points": float(sum(p.saturated for p in r.points)),
            "top_torque_nm": max(p.torque_nm for p in r.points),
            "temp_range_c": r.temp_range_c,
            "bus_v": r.bus_v,
            "bus_range_v": r.bus_range_v,
        }
        if math.isfinite(r.nominal_speed_rad_s):
            summary["nominal_speed_rpm"] = r.nominal_speed_rad_s / rpm(1.0)
            if math.isfinite(r.nominal_speed_ci95_rad_s):
                summary["nominal_speed_ci95_rpm"] = (
                    r.nominal_speed_ci95_rad_s / rpm(1.0)
                )
            summary["nominal_torque_nm"] = r.nominal_torque_nm
            if math.isfinite(r.nominal_torque_ci95_nm):
                summary["nominal_torque_ci95_nm"] = r.nominal_torque_ci95_nm
        if r.peak is not None:
            summary["peak_efficiency_pct"] = 100.0 * r.peak.efficiency
            if math.isfinite(r.peak.efficiency_ci95):
                summary["peak_efficiency_ci95_pct"] = (
                    100.0 * r.peak.efficiency_ci95
                )
            summary["peak_efficiency_speed_rpm"] = r.peak.speed_rad_s / rpm(
                1.0
            )
            summary["peak_efficiency_torque_nm"] = r.peak.torque_nm
        return summary

    @classmethod
    def datasheet_rows(
        cls, summary: Mapping[str, float]
    ) -> list[DatasheetRow]:
        """Return the bus, the nominal point and the peak efficiency.

        Each row names the bus voltage it holds for (decision 028);
        runs from before it have no bus row and keep their labels. The
        nominal point and the peak carry their intervals, which runs
        from before audit F24 lack.
        """
        rows = []
        at = ""
        if "bus_v" in summary:
            at = f" at {summary['bus_v']:.1f} V"
            rows.append(
                DatasheetRow(
                    "map_bus_v",
                    "Bus voltage over the efficiency map, mean",
                    summary["bus_v"],
                    "V",
                )
            )
        if "nominal_speed_rpm" in summary:
            rows += [
                DatasheetRow(
                    "nominal_speed_rpm",
                    f"Nominal speed{at} (continuous current at the"
                    " voltage limit)",
                    summary["nominal_speed_rpm"],
                    "rpm",
                    summary.get("nominal_speed_ci95_rpm"),
                ),
                DatasheetRow(
                    "nominal_torque_nm",
                    f"Torque at the nominal speed{at}",
                    summary["nominal_torque_nm"],
                    "N·m",
                    summary.get("nominal_torque_ci95_nm"),
                    from_cradle=True,
                ),
            ]
        if "peak_efficiency_pct" in summary:
            speed = summary["peak_efficiency_speed_rpm"]
            torque = summary["peak_efficiency_torque_nm"]
            rows.append(
                DatasheetRow(
                    "peak_efficiency_pct",
                    f"Peak efficiency, motor and drive{at} ({speed:.0f}"
                    f" rpm, {torque:.2f} N·m)",
                    summary["peak_efficiency_pct"],
                    "%",
                    summary.get("peak_efficiency_ci95_pct"),
                    from_cradle=True,
                )
            )
        return rows

    def headline(self, result: EfficiencyMapResult) -> str:
        """Return the bus, the nominal point and the peak efficiency."""
        r = result
        if math.isfinite(r.nominal_speed_rad_s):
            nominal = (
                f"nominal speed {r.nominal_speed_rad_s / rpm(1.0):.0f} rpm"
                f" at {r.nominal_torque_nm:.2f} N·m"
            )
        else:
            nominal = "no nominal speed within the map"
        headline = f"On a {r.bus_v:.1f} V bus, {nominal}"
        if r.peak is None:
            return headline
        return (
            f"{headline}; peak efficiency {100.0 * r.peak.efficiency:.1f}%"
            f" at {r.peak.speed_rad_s / rpm(1.0):.0f} rpm and"
            f" {r.peak.torque_nm:.2f} N·m"
        )

    def plot(self, result: EfficiencyMapResult, path: Path) -> None:
        """Save the map, its envelope and the envelope's current."""
        plot_efficiency_map(result, path)


def analyze_map(run: EfficiencyMapRun) -> EfficiencyMapResult:
    """Find the envelope, the nominal point and the peak efficiency.

    At each speed the envelope is the point at the top current. The
    nominal speed is where the voltage-saturated envelope's current
    falls to the continuous current, by linear interpolation along the
    saturated tail (or bounded backward extrapolation from its first
    two saturated points), with the nominal torque interpolated
    linearly (decision 020, note of 2026-12-12; audit F69).
    """
    envelope: dict[float, MapPoint] = {}
    for point in run.points:
        top = envelope.get(point.command_rad_s)
        if top is None or point.command_a > top.command_a:
            envelope[point.command_rad_s] = point
    edge = tuple(envelope[speed] for speed in sorted(envelope))
    speed, torque = nominal_point(edge, run.continuous_current_a)
    speed_ci95, torque_ci95 = nominal_interval(edge, run.continuous_current_a)
    rated = [p for p in run.points if math.isfinite(p.efficiency)]
    temps = [p.temp_c for p in run.points]
    buses = [p.bus_v for p in run.points]
    return EfficiencyMapResult(
        points=run.points,
        envelope=edge,
        continuous_current_a=run.continuous_current_a,
        nominal_speed_rad_s=speed,
        nominal_torque_nm=torque,
        peak=max(rated, key=lambda p: p.efficiency) if rated else None,
        temp_range_c=max(temps) - min(temps),
        bus_v=float(np.mean(buses)),
        bus_range_v=max(buses) - min(buses),
        nominal_speed_ci95_rad_s=speed_ci95,
        nominal_torque_ci95_nm=torque_ci95,
    )


def nominal_point(
    envelope: Sequence[MapPoint],
    continuous_a: float,
    saturated: Sequence[bool] | None = None,
) -> tuple[float, float]:
    """Return where the voltage-saturated envelope reaches continuous_a.

    Uses at least two voltage-saturated points (``p.saturated``, or
    the flags given, as for one sub-window's means)
    so unsaturated command-clamped points neither trigger false noise
    crossings when ``top_current_a == continuous_current_a`` nor pull
    the crossing low on coarse speed grids (decision 020, note of
    2026-12-12; audit F69). When bracketed by two saturated points,
    interpolates speed and torque linearly. When the first saturated
    point already lies below ``continuous_a``, extrapolates backward
    from the first two saturated points only if current decreases with
    speed and the extrapolated speed lies between the last unsaturated
    speed (if any) and the first saturated speed.

    Returns:
        The speed and the torque there, or NaN for both if the
        voltage-saturated envelope does not define the crossing.
    """
    found = crossing(envelope, continuous_a, saturated)
    return (math.nan, math.nan) if found is None else found[:2]


def crossing(
    envelope: Sequence[MapPoint],
    continuous_a: float,
    saturated: Sequence[bool] | None = None,
) -> tuple[float, float, int] | None:
    """Return ``nominal_point()``'s speed and torque, and where it was.

    The index is that of the first of the two saturated points the
    crossing was found from, counted among the saturated points; None
    if there is no crossing.
    """
    flags = [p.saturated for p in envelope] if saturated is None else saturated
    tail = [p for p, flag in zip(envelope, flags, strict=True) if flag]
    if len(tail) < 2:
        return None
    for k, (a, b) in enumerate(itertools.pairwise(tail)):
        if a.iq_a >= continuous_a >= b.iq_a and a.iq_a > b.iq_a:
            share = (a.iq_a - continuous_a) / (a.iq_a - b.iq_a)
            speed = a.speed_rad_s + share * (b.speed_rad_s - a.speed_rad_s)
            torque = a.torque_nm + share * (b.torque_nm - a.torque_nm)
            return speed, torque, k
    first, second = tail[0], tail[1]
    if first.iq_a < continuous_a and first.iq_a > second.iq_a:
        share = (first.iq_a - continuous_a) / (first.iq_a - second.iq_a)
        speed = first.speed_rad_s + share * (
            second.speed_rad_s - first.speed_rad_s
        )
        before = [
            p
            for p, flag in zip(envelope, flags, strict=True)
            if not flag and p.speed_rad_s < first.speed_rad_s
        ]
        low_speed = before[-1].speed_rad_s if before else 0.0
        if low_speed <= speed <= first.speed_rad_s and speed > 0.0:
            torque = first.torque_nm + share * (
                second.torque_nm - first.torque_nm
            )
            return speed, torque, 0
    return None


def nominal_interval(
    envelope: Sequence[MapPoint], continuous_a: float
) -> tuple[float, float]:
    """Return half of the nominal speed's and torque's 95% intervals.

    Type A: the crossing is found again from each sub-window's means,
    with the whole recording's saturated points, and the spread of the
    ``BLOCKS`` crossings gives the mean's standard uncertainty with
    ``BLOCKS - 1`` degrees of freedom (GUM, Sec. 4.2.7; Flyvbjerg and
    Petersen 1989). Type B: the straight line between two envelope
    points stands in for a curve. The crossing found instead on the
    parabola through three saturated points, the two used and their
    neighbour, differs from it by at most the linear interpolation's
    error, taken as the half-width of a rectangular distribution (GUM,
    Sec. 4.3.7); with only two saturated points it is left out. The
    two combine with the effective degrees of freedom (GUM, Sec.
    G.4.1; audit F24).

    Returns:
        NaN for both if there is no crossing, or a point lacks its
        sub-windows or a sub-window finds no crossing.
    """
    found = crossing(envelope, continuous_a)
    if found is None or any(len(p.blocks) != BLOCKS for p in envelope):
        return math.nan, math.nan
    speed, torque, k = found
    flags = [p.saturated for p in envelope]
    by_block = []
    for b in range(BLOCKS):
        again = crossing(
            [
                replace(
                    p,
                    speed_rad_s=p.blocks[b].speed_rad_s,
                    iq_a=p.blocks[b].iq_a,
                    torque_nm=p.blocks[b].torque_nm,
                )
                for p in envelope
            ],
            continuous_a,
            flags,
        )
        if again is None:
            return math.nan, math.nan
        by_block.append(again[:2])
    spread = np.array(by_block).std(axis=0, ddof=1) / math.sqrt(BLOCKS)
    tail = [p for p in envelope if p.saturated]
    curved = [0.0, 0.0]
    three = tail[min(k, len(tail) - 3) :][:3]
    currents = [p.iq_a for p in three]
    if len(three) == 3 and len(set(currents)) == 3:
        speeds = [p.speed_rad_s for p in three]
        torques = [p.torque_nm for p in three]
        curved = [
            abs(parabola_at(currents, speeds, continuous_a) - speed),
            abs(parabola_at(currents, torques, continuous_a) - torque),
        ]
    speed_u95, torque_u95 = (
        combined_u95(
            [(float(u), BLOCKS - 1), (bound / math.sqrt(3.0), math.inf)]
        )
        for u, bound in zip(spread, curved, strict=True)
    )
    return speed_u95, torque_u95


def parabola_at(x: Sequence[float], y: Sequence[float], at: float) -> float:
    """Return the parabola through three points, evaluated at ``at``."""
    return float(np.polyval(np.polyfit(x, y, 2), at))


def map_grid(
    result: EfficiencyMapResult,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Return the map's speed, torque and efficiency as a grid.

    Each column is one speed held and each row one current asked for.
    A point held below its current, where the voltage limit stopped it,
    takes the envelope's point at its speed, so the grid's top edge
    follows the envelope and nothing is drawn above it. Contours drawn
    on this grid follow the measured points, without the long, thin
    triangles that joining scattered points makes near the envelope.

    Returns:
        Speed in rpm, torque in N·m and efficiency in percent, each one
        row per current and one column per speed; a cell with no
        measured point is NaN in all three, and a measured point with
        non-finite efficiency keeps its finite speed and torque with
        NaN percent (audit F69).
    """
    speeds = sorted({p.command_rad_s for p in result.points})
    currents = sorted({p.command_a for p in result.points})
    at = {(p.command_rad_s, p.command_a): p for p in result.points}
    edge = {p.command_rad_s: p for p in result.envelope}
    shape = (len(currents), len(speeds))
    speed_rpm = np.full(shape, math.nan)
    torque_nm = np.full(shape, math.nan)
    percent = np.full(shape, math.nan)
    for col, speed in enumerate(speeds):
        for row, current in enumerate(currents):
            point = at.get((speed, current))
            if point is None or point.saturated:
                point = edge.get(speed)
            if point is None:
                continue
            speed_rpm[row, col] = point.speed_rad_s / rpm(1.0)
            torque_nm[row, col] = point.torque_nm
            if math.isfinite(point.efficiency):
                percent[row, col] = 100.0 * point.efficiency
    return speed_rpm, torque_nm, percent


def plot_efficiency_map(result: EfficiencyMapResult, path: Path) -> None:
    """Save the efficiency map and the envelope's current."""
    r = result
    fig = Figure(figsize=(6.4, 7.6), layout="constrained")
    top, bottom = fig.subplots(2, 1)
    edge_rpm = np.array([p.speed_rad_s / rpm(1.0) for p in r.envelope])
    edge_nm = np.array([p.torque_nm for p in r.envelope])
    # Points held below their current coincide with the envelope's.
    shown = [
        p
        for p in r.points
        if math.isfinite(p.efficiency) and (not p.saturated or p in r.envelope)
    ]
    x = np.array([p.speed_rad_s / rpm(1.0) for p in shown])
    y = np.array([p.torque_nm for p in shown])
    grid_rpm, grid_nm, grid_percent = map_grid(r)
    if (
        min(grid_rpm.shape) >= 2
        and np.isfinite(grid_rpm).all()
        and np.isfinite(grid_nm).all()
        and np.isfinite(grid_percent).any()
        and np.ptp(grid_rpm) > 0.0
        and np.ptp(grid_nm) > 0.0
    ):
        filled = top.contourf(
            grid_rpm,
            grid_nm,
            grid_percent,
            levels=np.arange(0.0, 101.0, 10.0),
            cmap="Blues",
        )
        fig.colorbar(filled, ax=top, label="Efficiency, motor and drive [%]")
    top.plot(x, y, ".", color="0.35", ms=3)
    top.plot(
        edge_rpm,
        edge_nm,
        color="k",
        lw=1.4,
        label=f"At the top current, {r.envelope[0].command_a:g} A",
    )
    if math.isfinite(r.nominal_speed_rad_s):
        top.plot(
            r.nominal_speed_rad_s / rpm(1.0),
            r.nominal_torque_nm,
            "*",
            color="C3",
            ms=12,
            label=(
                f"Nominal: {r.nominal_speed_rad_s / rpm(1.0):.0f} rpm,"
                f" {r.nominal_torque_nm:.2f} N·m"
            ),
        )
    top.set_xlabel("Speed [rpm]")
    top.set_ylabel("Torque [N·m]")
    top.set_title(
        f"Efficiency map on a {r.bus_v:.1f} V bus (Hsieh et al. 2023 method)"
    )
    # Below the axes, where it covers no point.
    top.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=2)
    top.grid(alpha=0.3)

    bottom.plot(
        edge_rpm,
        [p.iq_a for p in r.envelope],
        "o-",
        color="C0",
        ms=4,
        label=f"Reached at the top command, {r.envelope[0].command_a:g} A",
    )
    bottom.axhline(
        r.continuous_current_a,
        color="C1",
        lw=1.2,
        label=f"Continuous current, {r.continuous_current_a:g} A",
    )
    if math.isfinite(r.nominal_speed_rad_s):
        bottom.axvline(
            r.nominal_speed_rad_s / rpm(1.0), color="C3", lw=1.0, ls="--"
        )
    bottom.set_xlabel("Speed [rpm]")
    bottom.set_ylabel("Current [A]")
    bottom.set_title("Envelope: the current the voltage limit allows")
    bottom.legend(loc="lower left")
    bottom.grid(alpha=0.3)
    fig.savefig(path, dpi=150)
