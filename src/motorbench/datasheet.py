"""Datasheet: everything measured on one motor, in one table.

Implements decisions 009 and 035. It reads the folders for the latest
completed run of each test on the same motor, and writes
a sheet for the selected unit. Each test supplies its own lines from
its saved summary (a hook, as with the window's forms). The datasheet
adds the published values beside them, compares two tests that
measure the same thing, and records where each number came from.

Run it from the window, or with ``uv run motorbench-datasheet``.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity,
GPT-6.3 Astra and GPT-6 in Codex; reviewed and edited by me.
"""

import argparse
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from motorbench import __version__
from motorbench.controller import TESTS
from motorbench.intervals import propagated_u95
from motorbench.motors import BOTWHEEL, PublishedSpec, load_motor
from motorbench.procedure import DatasheetRow, TestProcedure
from motorbench.report import report_html
from motorbench.rounding import with_interval
from motorbench.run_folder import (
    SavedRun,
    archive_digest,
    check_unit,
    saved_runs,
)

DATASHEET_NAME = "datasheet.md"
"""File name of the datasheet, written in the runs folder."""


BOTWHEEL_PUBLISHED = BOTWHEEL.published
"""What ODrive publishes for the BotWheel, from its motor file."""


def latest_runs(
    root: Path,
    unit: str = "unassigned",
    *,
    digest: str | None = None,
    rig: Mapping[str, object] | None = None,
    excluded: list[str] | None = None,
    rig_digest: str | None = None,
) -> list[SavedRun]:
    """Select one unit, motor file and bench before grouping by test."""
    check_unit(unit, existing=("unassigned",))
    runs = saved_runs(root)
    check_unit(unit, existing=(r.unit for r in runs))
    digest = archive_digest(runs, unit, digest)
    latest: dict[str, SavedRun] = {}
    names = {test.name for test in TESTS}
    for run in reversed(runs):
        outcome = run.info.get("outcome", "interrupted")
        record = run.info.get("rig_file")
        if outcome != "completed":
            why = str(outcome)
        elif run.unit != unit:
            why = "different unit"
        elif run.test not in names:
            why = "unknown test"
        elif digest is not None and run.digest != digest:
            why = "different motor file"
        elif rig is not None and not run.matches(unit, run.digest, rig):
            why = "different motor or bench"
        elif rig_digest and (
            not isinstance(record, dict) or record.get("sha256") != rig_digest
        ):
            why = "different or unknown rig file"
        elif run.test in latest:
            why = "superseded"
        else:
            digest = run.digest
            rig = {"type": run.bench, "motor": run.motor}
            latest[run.test] = run
            continue
        if excluded is not None:
            excluded.append(f"- {run.folder.name}: {why}.")
    if not latest:
        raise ValueError(
            f"There are no completed runs in {root} for unit {unit}"
            " and this motor. Check the selection or complete a run first."
        )
    return [latest[test.name] for test in TESTS if test.name in latest]


def percent_difference(measured: float, reference: float) -> str:
    """Write how far a value is from another, to two digits."""
    if reference == 0:
        return "undefined"
    return f"{100.0 * (measured - reference) / reference:+.2g}%"


def en_number(
    a: float, u_a: float, b: float, u_b: float, shared: float = 0.0
) -> float:
    """Return E_n, the difference over the combined 95% half-widths.

    ISO 13528's measure of agreement: |E_n| <= 1 means the two values
    agree within their intervals. It takes the two as independent. When
    an input moves both, ``shared`` is the product of the parts of u_a
    and u_b that come from it, their covariance, which comes off twice
    from the difference's variance (GUM, Sec. 5.2.2, Eq. 13; audit
    UNC-3).
    """
    variance = u_a**2 + u_b**2 - 2.0 * shared
    if variance <= 0.0:
        # Nothing but the shared input: only a zero difference agrees.
        return 0.0 if a == b else math.copysign(math.inf, a - b)
    return (a - b) / math.sqrt(variance)


def build_datasheet(
    runs: Sequence[SavedRun],
    published: PublishedSpec | None,
    made: datetime,
    *,
    measured_only: bool = False,
) -> str:
    """Return the datasheet as Markdown.

    Args:
        runs: The runs to report, from ``latest_runs()``.
        published: The motor's published values, if known.
        made: When the datasheet is made.
        measured_only: Omit unmeasured values in window reports.
    """
    if not runs:
        raise ValueError("There are no completed runs for this datasheet.")
    rows = [(run, row) for run in runs for row in measured_rows(run)]
    motor = published.motor if published else "motor under test"
    count = f"{len(runs)} run{'' if len(runs) == 1 else 's'}"
    latest = max(runs, key=lambda r: r.order)
    lines = [
        f"# Datasheet: {motor}",
        "",
        f"Unit **{latest.unit}** {latest.label}".rstrip(),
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
    lines += analysis_lines(runs, rows, published)
    if not measured_only:
        lines += unmeasured_table(rows, published)
    lines += ["## Recorded settings" if measured_only else "## Methods", ""]
    for run in runs:
        test = test_of(run)
        if measured_only:
            settings = run.info.get("settings", {})
            lines.append(f"- **{test.title}**")
            if isinstance(settings, dict):
                lines.extend(f"  - {key} = {v}" for key, v in settings.items())
        else:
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


def analysis_lines(
    runs: Sequence[SavedRun],
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
    published: PublishedSpec | None,
) -> list[str]:
    """Keep the Markdown and printable calculations identical."""
    lines: list[str] = []
    lines += measured_table(rows, published)
    lines += notes(runs, published)
    lines += cross_checks(rows, published)
    lines += inertia_kt(rows)
    lines += load_robustness(rows)
    lines += motor_constant(rows)
    lines += cogging_less_drag(rows)
    lines += ideal_bandwidth(rows, published)
    return lines


def test_of(run: SavedRun) -> type[TestProcedure[Any, Any]]:
    """Return the test class that made a run."""
    return next(test for test in TESTS if test.name == run.test)


def measured_rows(run: SavedRun) -> list[DatasheetRow]:
    """Identify a damaged result by its folder before writing."""
    try:
        values = [
            with_cradle(run, row)
            for row in test_of(run).datasheet_rows(run.summary)
        ]
        if not run.summary:
            raise ValueError("The summary is empty.")
        return values
    except (KeyError, TypeError, ArithmeticError, ValueError) as error:
        raise ValueError(
            f"Check the saved result in {run.folder.name}. "
            f"A required value is missing or invalid ({error})."
        ) from error


def rig_of(run: SavedRun) -> dict[str, Any]:
    """Return how the run's rig was described, or nothing."""
    rig = run.info.get("rig")
    return rig if isinstance(rig, dict) else {}


def direction_note(runs: Sequence[SavedRun]) -> list[str]:
    """Say which way positive turns, as the runs' rig files record it.

    The sign of every torque and speed means a turn of the shaft that
    only the rig file states (audit F19). The simulator has no shaft,
    so its runs say nothing; a real rig's runs say if it is missing.
    """
    directions = set()
    for run in runs:
        rig_file = run.info.get("rig_file")
        if isinstance(rig_file, dict) and "positive" in rig_file:
            directions.add(str(rig_file["positive"]))
    if len(directions) == 1:
        (direction,) = directions
        return [
            "Positive torque and speed turn the shaft"
            f" {direction}, seen from its end (the rig file's `positive`).",
            "",
        ]
    if directions:
        named = " and ".join(sorted(directions))
        return [
            f"The runs' rig files give positive as {named}: check which"
            " way the shaft turned in each before comparing signs.",
            "",
        ]
    if all(rig_of(run).get("type") == "simulator" for run in runs):
        return []
    return [
        "The positive direction of rotation is not recorded. Give the"
        " rig file's `positive`, seen from the shaft's end (audit F19).",
        "",
    ]


def cradle_calibration_of(run: SavedRun) -> dict[str, Any] | None:
    """Return the cradle calibration a run was corrected by, or None."""
    calibration = run.info.get("cradle_calibration")
    return calibration if isinstance(calibration, dict) else None


def with_cradle(run: SavedRun, row: DatasheetRow) -> DatasheetRow:
    """Add the cradle's calibration to a row's interval.

    The calibration's W, relative to the value, and the trials'
    interval are both 95% half-widths, so they add in quadrature
    (decision 019). For ``cogging_amplitude_nm``, any non-zero cradle
    quantization step delta from the rig file also adds its k = 2
    expanded half-width 2 * delta / (2 sqrt 3) = delta / sqrt(3) in
    quadrature (GUM Sec. 4.3.7; audit F30). A row with no interval
    keeps none, and a run the cradle was not calibrated for keeps its
    interval.
    """
    calibration = cradle_calibration_of(run)
    if not row.from_cradle or row.u95 is None or calibration is None:
        return row
    w = calibration["uncertainty_pct"] / 100.0 * abs(row.value)
    resolution_nm = float(calibration.get("resolution_nm", 0.0))
    if (
        row.key == "cogging_amplitude_nm"
        and math.isfinite(resolution_nm)
        and resolution_nm > 0.0
    ):
        quantization_u95 = resolution_nm / math.sqrt(3.0)
        return replace(row, u95=math.hypot(row.u95, w, quantization_u95))
    return replace(row, u95=math.hypot(row.u95, w))


def shared_cradle_w(a: SavedRun, b: SavedRun) -> float:
    """Return W, relative, if two runs used one cradle calibration.

    Their torques are then divided by the same sensitivity, so the
    calibration moves both the same way: fully correlated (audit
    UNC-3). Different calibrations, or none, are taken as independent,
    and give 0.
    """
    first, second = cradle_calibration_of(a), cradle_calibration_of(b)
    if first is None or second is None or first["run"] != second["run"]:
        return 0.0
    return float(first["uncertainty_pct"]) / 100.0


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
        " sign, from the latest calibration of the same cradle setup, its"
        " arm and load cells, within the rig file's recalibration"
        " interval (decision 031)."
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
    """Compare two tests that measure the same quantity, by E_n.

    Two results from the cradle under one calibration share its W,
    which E_n then takes out (audit UNC-3).
    """
    by_key: dict[str, list[tuple[SavedRun, DatasheetRow]]] = {}
    for run, row in rows:
        if row.u95 is not None and row.u95 > 0.0:
            by_key.setdefault(row.key, []).append((run, row))
    lines = []
    for key, entries in by_key.items():
        if len(entries) < 2:
            continue
        spec = published.get(key) if published else None
        (run_a, row_a), (run_b, row_b) = entries[0], entries[1]
        a, u_a, test_a = row_a.value, row_a.u95 or 0.0, test_of(run_a).title
        b, u_b, test_b = row_b.value, row_b.u95 or 0.0, test_of(run_b).title
        w = (
            shared_cradle_w(run_a, run_b)
            if row_a.from_cradle and row_b.from_cradle
            else 0.0
        )
        en = en_number(a, u_a, b, u_b, shared=(w * a) * (w * b))
        agree = "yes" if abs(en) <= 1.0 else "no: check both calibrations"
        lines.append(
            f"| {spec.label if spec else row_a.label}"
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
    in percentage points. Shown only when both runs are here and took
    the same step, since a step of another size rises in another time
    (audit F64).
    """
    values = {row.key: row.value for _, row in rows}
    free, loaded = "position_loop", "position_loop_load"
    steps = {
        run.summary.get("step_size")
        for run, _ in rows
        if run.test in (free, loaded)
    }
    if len(steps) > 1:
        return []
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
    (decision 021). If both runs used the same cradle calibration, its
    W moves Kt's Km by W and the drag's by W / 2, so E_n takes that
    shared part out of the difference's interval (audit UNC-3).
    """
    kt_run, kt = next(
        (
            (run, (row.value, row.u95 or 0.0))
            for run, row in rows
            if run.test == "torque_constant" and row.key == "kt_nm_a"
        ),
        (None, None),
    )
    r = next(
        (
            (row.value, row.u95 or 0.0)
            for _, row in rows
            if row.key == "phase_resistance_ohm"
        ),
        None,
    )
    drag_run, damping = next(
        (
            (run, (row.value, row.u95 or 0.0))
            for run, row in rows
            if row.key == "shorted_damping_nm_s_rad"
        ),
        (None, None),
    )
    found: list[tuple[str, float, float]] = []
    from_phase = (
        kt is not None
        and r is not None
        and all(math.isfinite(v) for v in (*kt, *r))
        and kt[0] != 0.0
        and r[0] > 0.0
    )
    if from_phase:
        assert kt
        assert r
        # A Kt of the wrong sign, as from a cradle wired backwards,
        # keeps its row: its interval stays positive, so E_n below
        # shows the disagreement instead of hiding it (audit F73).
        km = kt[0] / math.sqrt(1.5 * r[0])
        relative = math.hypot(kt[1] / kt[0], 0.5 * r[1] / r[0])
        found.append(("Motor constant Km", km, abs(km) * relative))
    from_drag = (
        damping is not None
        and all(math.isfinite(v) for v in damping)
        and damping[0] > 0.0
    )
    if from_drag:
        assert damping
        km = math.sqrt(damping[0])
        relative = 0.5 * damping[1] / damping[0]
        found.append(
            ("Motor constant Km, from the shorted drag", km, km * relative)
        )
    if not found:
        return []
    method = "Km is the torque over the square root of the copper loss."
    if from_phase:
        method += (
            " Kt / √(1.5 R) uses the measured Kt and the phase resistance"
            " at 25 °C (Lee et al. 2019, Sec. IV-E). Its interval combines"
            " the two tests' intervals (GUM, Sec. 5.1.6)."
        )
    if from_drag:
        method += (
            " With the phases shorted, the drag at low speed is Km²"
            " times the speed. The shorted-drag test estimates Km at"
            " 25 °C from the cradle alone (decision 021)."
        )
    lines = [
        "## Motor constant",
        "",
        method,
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
        w = (
            shared_cradle_w(kt_run, drag_run)
            if kt_run is not None and drag_run is not None
            else 0.0
        )
        en = en_number(a, u_a, b, u_b, shared=(w * a) * (0.5 * w * b))
        verdict = "agree" if abs(en) <= 1.0 else "do not agree"
        lines += [
            f"The two {verdict} within their intervals: E_n = {en:.2f}.",
            "",
        ]
    return lines


def cogging_less_drag(
    rows: Sequence[tuple[SavedRun, DatasheetRow]],
) -> list[str]:
    """Return the cogging amplitude less the drag on its speed ripple.

    At the cogging test's low speed, cogging ripples the shaft speed at
    its own order, and the cradle reads viscous drag on that ripple, b
    times it, against the cogging. Averaging the two directions cancels
    the drag at the mean speed, not this. As phasors at the dominant
    order the cogging is the reading plus b times the speed ripple
    (decision 008, audit F12). Its interval adds the reading's, b's
    times the ripple and the ripple's times b in quadrature (GUM, Sec.
    5.1.2), the ripple's quadrature part taken as exact. Shown when the
    cogging run recorded its ripple and an inertia and friction run is
    here.
    """
    cogging = next(
        (
            (run, row)
            for run, row in rows
            if row.key == "cogging_amplitude_nm"
            and "speed_ripple_rad_s" in run.summary
        ),
        None,
    )
    b = next(
        (
            (row.value, row.u95 or 0.0)
            for _, row in rows
            if row.key == "viscous_friction_nm_s_rad"
        ),
        None,
    )
    if cogging is None or b is None:
        return []
    run, row = cogging
    read, u_read = row.value, row.u95 or 0.0
    ripple = run.summary["speed_ripple_rad_s"]
    u_ripple = run.summary["speed_ripple_ci95_rad_s"]
    quadrature = run.summary["speed_ripple_quadrature_rad_s"]
    in_phase = read + b[0] * ripple
    corrected = math.hypot(in_phase, b[0] * quadrature)
    u95 = math.hypot(u_read, ripple * b[1], b[0] * u_ripple)
    order = round(run.summary["dominant_order"])
    return [
        "## Cogging less the drag on its speed ripple",
        "",
        "At the cogging test's low speed, the cogging itself ripples the"
        " shaft's speed at its order, and the cradle reads viscous drag"
        " on that ripple, b times it, against the cogging. Averaging the"
        " two directions cancels the drag at the mean speed but not this"
        " part. With b from the inertia and friction test, the cogging"
        " is the reading plus b times the ripple in phase with it"
        " (decision 008).",
        "",
        "| Quantity | Value (± 95%) | Unit |",
        "| --- | --- | --- |",
        f"| Cogging amplitude at order {order}, as read |"
        f" {with_interval(read, u_read)} | N·m |",
        "| Speed ripple at that order, in phase with the cogging |"
        f" {with_interval(ripple, u_ripple)} | rad/s |",
        f"| Viscous friction b | {with_interval(*b)} | N·m·s/rad |",
        "| Cogging amplitude, less the drag on the ripple |"
        f" {with_interval(corrected, u95)} | N·m |",
        "",
    ]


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
    current and a loop's bandwidth are all here, finite and positive
    where they divide (decision 020; audit F73). The nominal speed, and
    so the ideal, holds for the map's bus voltage, which the section
    names when the map recorded it (decision 028).

    The ideal, BWPI and UBUL carry the intervals of J, τ_k, b, Kt, ω_N
    and the bandwidth, propagated through these formulas with the
    inputs taken as independent (GUM, Sec. 5.1.3, Note 2;
    ``propagated_u95()``); the published peak current is taken as
    exact. A value whose inputs lack an interval, as in runs from
    before audit F24, is shown without one.
    """
    values: dict[str, tuple[float, float | None]] = {}
    for _, row in rows:
        # The window's first test.
        values.setdefault(row.key, (row.value, row.u95))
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
    inputs = [values[key][0] for key in needed]
    j, _, _, kt, nominal_rpm = inputs
    if not (
        all(math.isfinite(v) for v in inputs) and j > 0.0 and nominal_rpm > 0.0
    ):
        return []
    peak_a = peak.value
    u95s = [values[key][1] for key in needed]

    def speed_ideal(x: Sequence[float]) -> float:
        j, tau_k, b, kt, nominal_rpm = x[:5]
        nominal = nominal_rpm * 2.0 * math.pi / 60.0
        spare = kt * peak_a - tau_k - b * nominal
        if spare <= 0.0 or j <= 0.0 or nominal <= 0.0:
            return math.nan
        return 0.35 / (0.8 * j * nominal / spare)

    def position_ideal(x: Sequence[float]) -> float:
        nominal = x[4] * 2.0 * math.pi / 60.0
        return 0.35 * nominal / (0.8 * math.pi)

    ideals = {"speed_loop": speed_ideal, "position_loop": position_ideal}
    lines = []
    for loop, label in (
        ("speed_loop", "Speed"),
        ("position_loop", "Position"),
    ):
        ideal_of = ideals[loop]
        ideal = ideal_of(inputs)
        free = usable(values.get(f"{loop}_bandwidth_hz"))
        loaded = usable(values.get(f"{loop}_load_bandwidth_hz"))
        if not math.isfinite(ideal) or (free is None and loaded is None):
            continue
        cells = [
            with_interval_or_digits(ideal, ideal_of, inputs, u95s, unit=" Hz")
        ]
        for measured in (free, loaded):
            if measured is None:
                cells += ["", ""]
                continue
            share = percent_of(ideal_of)
            cells += [
                f"{three_digits(measured[0])} Hz",
                with_interval_or_digits(
                    share([*inputs, measured[0]]),
                    share,
                    [*inputs, measured[0]],
                    [*u95s, measured[1]],
                    unit="%",
                    whole=True,
                ),
            ]
        lines.append(f"| {label} | {' | '.join(cells)} |")
    if not lines:
        return []
    tau_peak = kt * peak_a
    bus_v = values.get("map_bus_v")
    on_bus = "" if bus_v is None else f" on its {bus_v[0]:.1f} V bus"
    ideal_at = "Ideal" if bus_v is None else f"Ideal at {bus_v[0]:.1f} V"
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
        f" inertia and friction test, ω_N from the efficiency map{on_bus},"
        " and"
        f" τ_peak is Kt times the published peak current, {peak_a:g}"
        f" A: {tau_peak:.3g} N·m. BWPI is the free bandwidth over the"
        " ideal (Eq. 7), and UBUL the bandwidth under load over it (Eq."
        " 11); Torres et al. call UBUL descriptive. The loop tests' sines"
        " are smaller than Torres et al.'s (decision 012), so their"
        " bandwidths are small-signal ones, and can pass an ideal that"
        " assumes the whole step at the nominal speed. The intervals"
        " carry those of J, τ_k, b, Kt, ω_N and the bandwidth, taken as"
        " independent (GUM, Sec. 5.1.3, Note 2), with the peak current"
        " taken as exact.",
        "",
        f"| Loop | {ideal_at} | Free | BWPI | Under load | UBUL |",
        "| --- | --- | --- | --- | --- | --- |",
        *lines,
        "",
    ]


def usable(
    found: tuple[float, float | None] | None,
) -> tuple[float, float | None] | None:
    """Return a bandwidth and its interval if finite and positive."""
    if found is None or not (math.isfinite(found[0]) and found[0] > 0.0):
        return None
    return found


def percent_of(
    ideal_of: Callable[[Sequence[float]], float],
) -> Callable[[Sequence[float]], float]:
    """Return BWPI or UBUL as a function of its inputs and a bandwidth.

    The bandwidth is the input after the ideal's own (Torres et al.
    2026, Eqs. 7 and 11).
    """
    return lambda x: 100.0 * x[5] / ideal_of(x)


def with_interval_or_digits(
    value: float,
    model: Callable[[Sequence[float]], float],
    inputs: Sequence[float],
    u95s: Sequence[float | None],
    unit: str,
    whole: bool = False,
) -> str:
    """Write a derived value with its propagated interval, if any.

    Without an interval for every input, a percentage keeps whole
    digits and anything else three significant digits, as before audit
    F24.
    """
    if all(u is not None for u in u95s):
        u95 = propagated_u95(model, inputs, [u or 0.0 for u in u95s])
        if math.isfinite(u95):
            return f"{with_interval(value, u95)}{unit}"
    if whole:
        return f"{value:.0f}{unit}"
    return f"{three_digits(value)}{unit}"


def three_digits(value: float) -> str:
    """Return a positive value to three significant digits.

    Anything else, as zero or NaN, is written with Python's general
    format to three digits instead of failing (audit F73).
    """
    if not (math.isfinite(value) and value > 0.0):
        return f"{value:.3g}"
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
        " probe's calibration is not included yet. Intervals keep two"
        " significant digits, and values are rounded to match (NIST"
        " GLP 9), to at most six significant digits, so an interval can"
        " keep only one, as in '12.7538 ± 0.0002'; '± < 0.000005' means"
        " the trials agreed to better than the last digit shown.",
        "",
        f"Current is the peak phase current ({convention}), and voltage"
        " is the line-to-line peak.",
        "",
    ]
    lines += direction_note(runs)
    if published:
        lines += [
            f"Published values: {published.source}. Measured values can"
            " differ: Lee et al. (2023, Sec. III-A2) measured a back-EMF"
            " about 5 to 10% above what a datasheet's constant implied.",
            "",
        ]
        converted = [v for v in published.values if v.as_published]
        if converted:
            lines += [
                "Converted to these conventions from the maker's"
                " (decision 030): "
                + "; ".join(
                    f"{v.label} from {v.as_published:g} {v.unit}"
                    f" {v.convention}"
                    for v in converted
                )
                + ".",
                "",
            ]
    return lines


def inertia_kt(rows: Sequence[tuple[SavedRun, DatasheetRow]]) -> list[str]:
    """Return the Kt the inertia and friction run used, against Kt's.

    That test's torque is its current times a Kt setting, so its J,
    both frictions and what uses them scale with the setting (decision
    030; audit F29). Shown when an inertia and friction run is here
    with its settings.
    """
    run = next(
        (run for run, _ in rows if run.test == "inertia_friction"), None
    )
    settings = run.info.get("settings") if run is not None else None
    if not isinstance(settings, dict) or "kt_nm_a" not in settings:
        return []
    setting = float(settings["kt_nm_a"])
    text = (
        "J and both frictions are torques over speeds, each torque the"
        " inertia and friction run's current times its Kt setting,"
        f" {setting:g} N·m/A, so they scale with it."
    )
    measured = next(
        (
            row
            for run, row in rows
            if run.test == "torque_constant" and row.key == "kt_nm_a"
        ),
        None,
    )
    if measured is not None:
        apart = percent_difference(setting, measured.value)
        text += (
            " The torque-constant test measured"
            f" {with_interval(measured.value, measured.u95)} N·m/A, so the"
            f" setting is {apart} from it."
        )
    return [text, ""]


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
            f"| {v.label} | {v.value:g} | {v.unit}"
            f" | {v.convention or v.note} |"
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
        commit = run.short_commit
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
    *,
    unit: str = "unassigned",
    digest: str | None = None,
    rig: Mapping[str, object] | None = None,
    rig_digest: str | None = None,
    printable: bool = False,
) -> Path:
    """Write the unit sheet in the runs folder and return its path.

    A rig that names its motor in ``run.json`` must name the one the
    published values are for (decision 024). The simulator describes
    its motor by its parameters instead, so it is not checked.

    Raises:
        ValueError: If there is no completed run to report, or the runs
            are of another motor than the published values.
    """
    excluded: list[str] = []
    runs = latest_runs(
        root,
        unit,
        digest=digest,
        rig=rig,
        excluded=excluded,
        rig_digest=rig_digest,
    )
    named = runs[-1].motor
    if published and isinstance(named, str) and named != published.motor:
        raise ValueError(
            f"The latest runs are of the {named}, but the published values"
            f" are the {published.motor}'s. Give its motor file."
        )
    made = made or datetime.now()
    try:
        text = build_datasheet(runs, published, made, measured_only=printable)
    except (KeyError, TypeError, ArithmeticError) as error:
        raise ValueError(
            f"Check the saved results for unit {unit}. "
            f"A required value is missing or invalid ({error})."
        ) from error
    if excluded:
        text += "\n## Runs left out\n\n" + "\n".join(excluded) + "\n"
    path = root / (
        DATASHEET_NAME if unit == "unassigned" else f"datasheet-{unit}.md"
    )
    # The owner may have moved the original folders but kept the sheets.
    for target in root.iterdir():
        if (
            target.suffix.lower() in (".md", ".html")
            and target.stem.lower() == path.stem.lower()
            and target.stem != path.stem
        ):
            raise ValueError(
                f"The unit ID conflicts with {target.name}. "
                "Use the same spelling or a distinct ID."
            )
    path.write_text(text, encoding="utf-8")
    if printable:
        rows: list[tuple[SavedRun, DatasheetRow]] = []
        figures = []
        for run in runs:
            test = test_of(run)
            values = measured_rows(run)
            rows.extend((run, r) for r in values)
            caption = ""
            if values:
                first = values[0]
                measurement = with_interval(first.value, first.u95)
                caption = f"{first.label} · {measurement} {first.unit}"
            figures.append((run, test.title, caption))
        html = report_html(
            published.motor if published else "Motor under test",
            made,
            analysis_lines(runs, rows, published),
            figures,
            cradle_table(runs),
            excluded,
        )
        path = path.with_suffix(".html")
        path.write_text(html, encoding="utf-8")
    return path


def main(argv: Sequence[str] | None = None) -> int:
    """Write the datasheet for ``runs`` (or the folder given).

    ``--motor`` gives the motor file whose published values the
    measurements are compared with (decision 024); the BotWheel's
    by default.
    """
    parser = argparse.ArgumentParser(
        prog="motorbench-datasheet",
        description="Write the datasheet from the latest completed runs.",
    )
    parser.add_argument(
        "runs", nargs="?", type=Path, default=Path("runs"), help="runs folder"
    )
    parser.add_argument(
        "--motor", type=Path, help="motor file (default: the BotWheel's)"
    )
    parser.add_argument("--unit", default="unassigned")
    args = parser.parse_args(argv)
    try:
        motor = BOTWHEEL if args.motor is None else load_motor(args.motor)
        path = write_datasheet(
            args.runs, motor.published, unit=args.unit, digest=motor.sha256
        )
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Wrote {path}")
    return 0
