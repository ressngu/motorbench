"""Datasheet: everything measured on one motor, in one table.

Implements decision 009. It reads the run folders, takes the latest
completed run of each test on the same motor, and writes
``datasheet.md`` beside them. Each test supplies its own lines from
its saved summary (a hook, as with the window's forms). The datasheet
adds the published values beside them, compares two tests that
measure the same thing, and records where each number came from.

Run it from the window, or with ``uv run motorbench-datasheet``.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from motorbench import __version__
from motorbench.controller import TESTS
from motorbench.procedure import DatasheetRow, TestProcedure
from motorbench.run_folder import SavedRun, completed_runs

DATASHEET_NAME = "datasheet.md"
"""File name of the datasheet, written in the runs folder."""


@dataclass(frozen=True)
class SpecValue:
    """One value a manufacturer publishes.

    Attributes:
        key: The datasheet row it is compared with, such as
            ``"kt_nm_a"``.
        label: Name shown, such as ``"Torque constant"``.
        value: The published value.
        unit: Its unit.
        note: How it is defined, such as ``"phase to neutral"``.
    """

    key: str
    label: str
    value: float
    unit: str
    note: str = ""


@dataclass(frozen=True)
class PublishedSpec:
    """A motor's published values, to compare measurements with.

    Attributes:
        motor: The motor's name.
        source: Where the values come from.
        values: The values, in the order to list them.
    """

    motor: str
    source: str
    values: tuple[SpecValue, ...]

    def get(self, key: str) -> SpecValue | None:
        """Return the published value with this key, if there is one."""
        return next((v for v in self.values if v.key == key), None)


BOTWHEEL_PUBLISHED = PublishedSpec(
    motor="ODrive BotWheel",
    source=(
        "ODrive Robotics, ODrive Motors, BotWheel table"
        " (https://docs.odriverobotics.com/v/latest/hardware/"
        "odrive-motors.html), which calls its figures approximate"
    ),
    values=(
        SpecValue(
            "kt_nm_a", "Torque constant", 0.951, "N·m/A", "phase amplitude"
        ),
        SpecValue(
            "kv_rpm_v",
            "Speed constant",
            8.7,
            "rpm/V",
            "line-to-line amplitude",
        ),
        SpecValue(
            "phase_resistance_ohm",
            "Phase resistance",
            0.8,
            "Ω",
            "phase to neutral",
        ),
        SpecValue(
            "phase_inductance_mh",
            "Phase inductance",
            1.7,
            "mH",
            "phase to neutral",
        ),
        SpecValue("pole_pairs", "Pole pairs", 15, ""),
        SpecValue(
            "continuous_current_a", "Continuous current", 5.0, "A", "free air"
        ),
        SpecValue("peak_current_a", "Peak current", 15.0, "A", "for 3 s"),
    ),
)
"""What ODrive publishes for the BotWheel."""


def latest_runs(root: Path) -> list[SavedRun]:
    """Return the latest completed run of each test, all on one motor.

    The motor is the newest completed run's, so the datasheet follows
    whatever was tested last. The runs come in the window's order of
    tests, and tests it doesn't offer are left out.

    Raises:
        ValueError: If there is no completed run.
    """
    runs = completed_runs(root)
    if not runs:
        raise ValueError(f"There are no completed runs in {root}.")
    motor = runs[-1].motor
    latest = {run.test: run for run in runs if run.motor == motor}
    return [latest[test.name] for test in TESTS if test.name in latest]


def with_interval(value: float, u95: float | None) -> str:
    """Write a value with its 95% interval, rounded as NIST advises.

    The interval keeps two significant digits and the value is rounded
    to the same decimal place (NIST GLP 9), but to no more than six
    significant digits: an interval narrower than that, as between
    noiseless simulated trials, shows as zero. A value without an
    interval keeps four significant digits.
    """
    if u95 is None or not u95 > 0.0:
        return f"{value:.4g}"
    exponent = math.floor(math.log10(u95))
    if round(u95, 1 - exponent) >= 10.0 ** (exponent + 1):
        exponent += 1  # 0.0996 rounds up to 0.10
    places = 1 - exponent
    if value != 0.0:
        places = min(places, 5 - math.floor(math.log10(abs(value))))
    digits = max(places, 0)
    return (
        f"{round(value, places):.{digits}f} ± {round(u95, places):.{digits}f}"
    )


def percent_difference(measured: float, reference: float) -> str:
    """Write how far a value is from another, to two digits."""
    return f"{100.0 * (measured - reference) / reference:+.2g}%"


def en_number(a: float, u_a: float, b: float, u_b: float) -> float:
    """Return E_n, the difference over the combined 95% half-widths.

    ISO 13528's measure of agreement: |E_n| <= 1 means the two values
    agree within their intervals.
    """
    return (a - b) / math.hypot(u_a, u_b)


def build_datasheet(
    runs: Sequence[SavedRun],
    published: PublishedSpec | None,
    made: datetime,
) -> str:
    """Return the datasheet as Markdown.

    Args:
        runs: The runs to report, from ``latest_runs()``.
        published: The motor's published values, if known.
        made: When the datasheet is made.
    """
    rows = [
        (run, with_cradle(run, row))
        for run in runs
        for row in test_of(run).datasheet_rows(run.summary)
    ]
    motor = published.motor if published else "motor under test"
    count = f"{len(runs)} run{'' if len(runs) == 1 else 's'}"
    lines = [
        f"# Datasheet: {motor}",
        "",
        f"Made {made:%Y-%m-%d %H:%M} by motorbench {__version__} from the"
        f" latest completed run of each test on this motor ({count}).",
        "",
    ]
    if any(rig_of(run).get("type") == "simulator" for run in runs):
        lines += [
            "> **Simulated bench.** The simulator's motor is built from"
            " the published values, so agreeing with them shows that the"
            " software works, not the motor.",
            "",
        ]
    lines += measured_table(rows, published)
    lines += notes(runs, published)
    lines += cross_checks(rows, published)
    lines += load_robustness(rows)
    lines += motor_constant(rows)
    lines += ideal_bandwidth(rows, published)
    lines += unmeasured_table(rows, published)
    lines += ["## Methods", ""]
    for run in runs:
        test = test_of(run)
        lines.append(f"- **{test.title}:** {test.method}.")
    lines += ["", "## Plots", ""]
    for run in runs:
        title = test_of(run).title
        lines += [
            f"### {title}",
            "",
            f"![{title}]({run.folder.name}/plot.png)",
        ]
        lines.append("")
    lines += cradle_table(runs)
    lines += runs_table(runs)
    return "\n".join(lines)


def test_of(run: SavedRun) -> type[TestProcedure[Any, Any]]:
    """Return the test class that made a run."""
    return next(test for test in TESTS if test.name == run.test)


def rig_of(run: SavedRun) -> dict[str, Any]:
    """Return how the run's rig was described, or nothing."""
    rig = run.info.get("rig")
    return rig if isinstance(rig, dict) else {}


def cradle_calibration_of(run: SavedRun) -> dict[str, Any] | None:
    """Return the cradle calibration a run was corrected by, or None."""
    calibration = run.info.get("cradle_calibration")
    return calibration if isinstance(calibration, dict) else None


def with_cradle(run: SavedRun, row: DatasheetRow) -> DatasheetRow:
    """Add the cradle's calibration to a row's interval.

    The calibration's W, relative to the value, and the trials'
    interval are both 95% half-widths, so they add in quadrature
    (decision 019). A row with no interval keeps none, and a run the
    cradle wasn't calibrated for keeps its interval.
    """
    calibration = cradle_calibration_of(run)
    if not row.from_cradle or row.u95 is None or calibration is None:
        return row
    w = calibration["uncertainty_pct"] / 100.0 * abs(row.value)
    return replace(row, u95=math.hypot(row.u95, w))


def measured_table(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
    published: PublishedSpec | None,
) -> list[str]:
    """Return every measured line, beside its published value."""
    lines = [
        "## Measured",
        "",
        "| Quantity | Measured (± 95%) | Unit | Published | Difference"
        " | Test |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run, row in rows:
        spec = published.get(row.key) if published else None
        shown = f"{spec.value:g}" if spec else ""
        difference = percent_difference(row.value, spec.value) if spec else ""
        lines.append(
            f"| {row.label} | {with_interval(row.value, row.u95)}"
            f" | {row.unit} | {shown} | {difference}"
            f" | {test_of(run).title} |"
        )
    return [*lines, ""]


def cradle_table(runs: Sequence[SavedRun]) -> list[str]:
    """Return the cradle calibration each cradle test's run used."""
    lines = []
    for run in runs:
        if not test_of(run).calibrated_cradle:
            continue
        title = test_of(run).title
        c = cradle_calibration_of(run)
        if c is None:
            lines.append(
                f"| {title} | none: torque uncorrected, and its interval"
                " leaves the cradle out | | | | |"
            )
            continue
        lines.append(
            f"| {title} | {c['run']} | {c['sensitivity_pos']:.4f}"
            f" | {c['sensitivity_neg']:.4f} | {c['uncertainty_pct']:.2f}%"
            f" | {c['low_nm']:.3g} to {c['high_nm']:.3g} N·m |"
        )
    if not lines:
        return []
    return [
        "## Cradle correction",
        "",
        "The cradle's readings are divided by its sensitivity for their"
        " sign, from the latest calibration on the same bench and motor."
        " The calibration's expanded uncertainty W, relative to the"
        " value, is added in quadrature to the interval of each result"
        " proportional to them (decision 019). W was found over the"
        " range calibrated; for smaller torques, such as cogging, it may"
        " not cover the cradle's error.",
        "",
        "| Test | Calibration run | Sensitivity, positive"
        " | Sensitivity, negative | W (k = 2) | Range |",
        "| --- | --- | --- | --- | --- | --- |",
        *lines,
        "",
    ]


def cross_checks(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
    published: PublishedSpec | None,
) -> list[str]:
    """Compare two tests that measure the same quantity, by E_n."""
    by_key: dict[str, list[tuple[str, float, float]]] = {}
    names: dict[str, str] = {}
    for run, row in rows:
        if row.u95 is not None and row.u95 > 0.0:
            entry = (test_of(run).title, row.value, row.u95)
            by_key.setdefault(row.key, []).append(entry)
            names.setdefault(row.key, row.label)
    lines = []
    for key, entries in by_key.items():
        if len(entries) < 2:
            continue
        spec = published.get(key) if published else None
        (test_a, a, u_a), (test_b, b, u_b) = entries[0], entries[1]
        en = en_number(a, u_a, b, u_b)
        agree = "yes" if abs(en) <= 1.0 else "no: check both calibrations"
        lines.append(
            f"| {spec.label if spec else names[key]}"
            f" | {test_a} and {test_b} | {percent_difference(a, b)}"
            f" | {en:.2f} | {agree} |"
        )
    if not lines:
        return []
    return [
        "## Cross-checks",
        "",
        "Two tests measure the same quantity with different sensors."
        " E_n is their difference over their combined 95% half-widths:"
        " |E_n| ≤ 1 means they agree within their intervals"
        " (ISO 13528).",
        "",
        "| Quantity | Tests | Difference | E_n | Agree |",
        "| --- | --- | --- | --- | --- |",
        *lines,
        "",
    ]


def load_robustness(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
) -> list[str]:
    """Compare the position step under load with the free one.

    Torres et al.'s Load Robustness Index (2026, Eq. 8): the change in
    rise time as a share of the free one, and the change in overshoot
    in percentage points. Shown only when both runs are here.
    """
    values = {row.key: row.value for _, row in rows}
    free, loaded = "position_loop", "position_loop_load"
    needed = [
        f"{test}_{name}"
        for test in (free, loaded)
        for name in ("rise_time_s", "overshoot_pct")
    ]
    if not all(key in values for key in needed):
        return []
    rise, over, rise_load, over_load = (values[key] for key in needed)
    return [
        "## Load robustness",
        "",
        "Torres et al.'s Load Robustness Index (2026, Eq. 8) compares the"
        " position step under load with the free one. Values near zero"
        " mean the load barely changes the step; positive values mean it"
        " slows the rise or adds overshoot.",
        "",
        "| Index | Value |",
        "| --- | --- |",
        f"| LRI_RT, change in rise time over the free rise time"
        f" | {(rise_load - rise) / rise:+.3f} |",
        f"| LRI_OS, change in overshoot | {over_load - over:+.2f}"
        " percentage points |",
        "",
    ]


def motor_constant(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
) -> list[str]:
    """Return Km, from Kt and R, and from the shorted drag.

    Km = Kt / sqrt(1.5 R): torque over the square root of the copper
    loss, which is 1.5 * i^2 * R for a peak phase current i (decision
    006), so Km is the same whatever the current convention. Its
    interval adds the relative intervals in quadrature, R's at half
    weight, as for any product of powers (GUM, Sec. 5.1.6); shown when
    the torque-constant and phase runs are both here (decision 017).
    With the phases shorted, the drag at low speed is Km^2 times the
    speed, so the shorted-drag test gives Km with half its damping's
    relative interval; when both are here, E_n compares them
    (decision 021).
    """
    kt = next(
        (
            (row.value, row.u95 or 0.0)
            for run, row in rows
            if run.test == "torque_constant" and row.key == "kt_nm_a"
        ),
        None,
    )
    r = next(
        (
            (row.value, row.u95 or 0.0)
            for _, row in rows
            if row.key == "phase_resistance_ohm"
        ),
        None,
    )
    damping = next(
        (
            (row.value, row.u95 or 0.0)
            for _, row in rows
            if row.key == "shorted_damping_nm_s_rad"
        ),
        None,
    )
    found: list[tuple[str, float, float]] = []
    if kt is not None and r is not None:
        km = kt[0] / math.sqrt(1.5 * r[0])
        relative = math.hypot(kt[1] / kt[0], 0.5 * r[1] / r[0])
        found.append(("Motor constant Km", km, km * relative))
    if damping is not None and damping[0] > 0.0:
        km = math.sqrt(damping[0])
        relative = 0.5 * damping[1] / damping[0]
        found.append(
            ("Motor constant Km, from the shorted drag", km, km * relative)
        )
    if not found:
        return []
    lines = [
        "## Motor constant",
        "",
        "Km is the torque over the square root of the copper loss,"
        " Kt / √(1.5 R), with Kt from the torque-constant test and R, at"
        " 25 °C, from the phase test. Lee et al. (2019, Sec. IV-E) use"
        " it to compare motors' thermal loss for a torque. Its interval"
        " combines the two tests' intervals (GUM, Sec. 5.1.6). With the"
        " phases shorted, the drag at low speed is Km² times the speed,"
        " so the shorted-drag test measures Km again, at 25 °C, with the"
        " cradle alone (decision 021).",
        "",
        "| Quantity | Value (± 95%) | Unit |",
        "| --- | --- | --- |",
        *(
            f"| {label} | {with_interval(km, u95)} | N·m/√W |"
            for label, km, u95 in found
        ),
        "",
    ]
    if len(found) == 2 and found[0][2] + found[1][2] > 0.0:
        (_, a, u_a), (_, b, u_b) = found
        en = en_number(a, u_a, b, u_b)
        verdict = "agree" if abs(en) <= 1.0 else "disagree"
        lines += [
            f"The two {verdict} within their intervals: E_n = {en:.2f}.",
            "",
        ]
    return lines


def ideal_bandwidth(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
    published: PublishedSpec | None,
) -> list[str]:
    """Compare each loop's bandwidth with Torres et al.'s ideal one.

    For speed, the time to reach the nominal speed at the peak torque,
    t = J ω_N / (τ_peak - τ_k - b ω_N) (Eq. 2), gives 0.35 / (0.8 t)
    (Eqs. 3 and 4); for position, a π step at the nominal speed gives
    0.35 ω_N / (0.8 π) (Eq. 5). BWPI is the free bandwidth over the
    ideal (Eq. 7) and UBUL the bandwidth under load over it (Eq. 11),
    both as percentages, as Torres et al. report them. Shown when the
    inertia and friction, a Kt, the nominal speed, the published peak
    current and a loop's bandwidth are all here (decision 020).
    """
    values: dict[str, float] = {}
    for _, row in rows:
        values.setdefault(row.key, row.value)  # the window's first test
    peak = published.get("peak_current_a") if published else None
    needed = (
        "inertia_kg_m2",
        "coulomb_friction_nm",
        "viscous_friction_nm_s_rad",
        "kt_nm_a",
        "nominal_speed_rpm",
    )
    if peak is None or not all(key in values for key in needed):
        return []
    j, tau_k, b, kt, nominal_rpm = (values[key] for key in needed)
    nominal = nominal_rpm * 2.0 * math.pi / 60.0
    tau_peak = kt * peak.value
    ideal = {"position_loop": 0.35 * nominal / (0.8 * math.pi)}
    spare = tau_peak - tau_k - b * nominal
    if spare > 0.0:
        ideal["speed_loop"] = 0.35 / (0.8 * j * nominal / spare)
    lines = []
    for loop, label in (
        ("speed_loop", "Speed"),
        ("position_loop", "Position"),
    ):
        free = values.get(f"{loop}_bandwidth_hz")
        loaded = values.get(f"{loop}_load_bandwidth_hz")
        if loop not in ideal or (free is None and loaded is None):
            continue
        cells = [f"{three_digits(ideal[loop])} Hz"]
        for measured in (free, loaded):
            if measured is None:
                cells += ["", ""]
            else:
                share = 100.0 * measured / ideal[loop]
                cells += [f"{three_digits(measured)} Hz", f"{share:.0f}%"]
        lines.append(f"| {label} | {' | '.join(cells)} |")
    if not lines:
        return []
    return [
        "## Bandwidth against the ideal",
        "",
        "Torres et al. (2026, Sec. 5.1.1) compare each loop's bandwidth"
        " with an ideal one, from the time an actuator with only its"
        " inertia and friction would take. For speed, reaching the"
        " nominal speed ω_N at the peak torque takes t = J ω_N / (τ_peak"
        " - τ_k - b ω_N) (Eq. 2), and the ideal bandwidth is 0.35 / (0.8"
        " t) (Eqs. 3 and 4). For position, a π step at the nominal speed"
        " gives 0.35 ω_N / (0.8 π) (Eq. 5). J, τ_k and b come from the"
        " inertia and friction test, ω_N from the efficiency map, and"
        f" τ_peak is Kt times the published peak current, {peak.value:g}"
        f" A: {tau_peak:.3g} N·m. BWPI is the free bandwidth over the"
        " ideal (Eq. 7), and UBUL the bandwidth under load over it (Eq."
        " 11); Torres et al. call UBUL descriptive. The loop tests' sines"
        " are smaller than Torres et al.'s (decision 012), so their"
        " bandwidths are small-signal ones, and can pass an ideal that"
        " assumes the whole step at the nominal speed.",
        "",
        "| Loop | Ideal | Free | BWPI | Under load | UBUL |",
        "| --- | --- | --- | --- | --- | --- |",
        *lines,
        "",
    ]


def three_digits(value: float) -> str:
    """Return a positive value to three significant digits."""
    decimals = max(0, 2 - math.floor(math.log10(value)))
    return f"{value:.{decimals}f}"


def notes(
    runs: Sequence[SavedRun], published: PublishedSpec | None
) -> list[str]:
    """Return what the numbers mean: intervals, rounding, units."""
    convention = runs[0].info.get("current_convention", "")
    lines = [
        "Each ± is half of a 95% interval from the test's repeated"
        " trials. For torque from a calibrated cradle, it includes the"
        " cradle's calibration too (see Cradle correction); the voltage"
        " probe's calibration isn't included yet. Intervals keep two"
        " significant digits, and values are rounded to match (NIST"
        " GLP 9), to at most six significant digits.",
        "",
        f"Current is the peak phase current ({convention}), and voltage"
        " is the line-to-line peak.",
        "",
    ]
    if published:
        lines += [
            f"Published values: {published.source}. Measured constants"
            " commonly differ from datasheets by 5 to 10% (Lee et al., 2023).",
            "",
        ]
    return lines


def unmeasured_table(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
    published: PublishedSpec | None,
) -> list[str]:
    """Return the published values that no test measures yet."""
    measured = {row.key for _, row in rows}
    missing = [
        value
        for value in (published.values if published else ())
        if value.key not in measured
    ]
    if not missing:
        return []
    return [
        "## Published, not measured yet",
        "",
        "| Quantity | Published | Unit | Defined as |",
        "| --- | --- | --- | --- |",
        *(
            f"| {v.label} | {v.value:g} | {v.unit} | {v.note} |"
            for v in missing
        ),
        "",
    ]


def runs_table(runs: Sequence[SavedRun]) -> list[str]:
    """Return where each number came from."""
    lines = [
        "## Runs",
        "",
        "| Test | Run folder | Started | Bench | motorbench | Commit |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run in runs:
        info = run.info
        commit = str(info.get("git_commit", ""))[:12]
        lines.append(
            f"| {test_of(run).title} | {run.folder.name}"
            f" | {info.get('started', '')} | {rig_of(run).get('type', '')}"
            f" | {info.get('motorbench_version', '')} | {commit} |"
        )
    return [*lines, ""]


def write_datasheet(
    root: Path,
    published: PublishedSpec | None = None,
    made: datetime | None = None,
) -> Path:
    """Write ``datasheet.md`` in the runs folder and return its path.

    Raises:
        ValueError: If there is no completed run to report.
    """
    runs = latest_runs(root)
    text = build_datasheet(runs, published, made or datetime.now())
    path = root / DATASHEET_NAME
    path.write_text(text, encoding="utf-8")
    return path


def main(argv: Sequence[str] | None = None) -> int:
    """Write the datasheet for ``runs`` (or the folder given)."""
    args = sys.argv[1:] if argv is None else list(argv)
    root = Path(args[0]) if args else Path("runs")
    try:
        path = write_datasheet(root, BOTWHEEL_PUBLISHED)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Wrote {path}")
    return 0
