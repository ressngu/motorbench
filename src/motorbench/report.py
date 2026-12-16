"""Portable, printable view of a unit's completed tests (decision 038).

Only the numeric sections of the datasheet use the table renderer.
Captions and conditions come from the selected runs. No script or
external resource is needed to read the report.

AI usage: drafted with GPT-6.3 Astra and GPT-6 in Codex; reviewed
and edited by me.
"""

import base64
import json
from collections.abc import Sequence
from datetime import datetime
from html import escape

from motorbench import __version__
from motorbench.run_folder import SavedRun

STYLE = """
* {box-sizing:border-box}
body {color:#162d39; font:16px/1.5 "Segoe UI",sans-serif;
 margin:0 auto; max-width:1120px; padding:3%; overflow-wrap:anywhere}
header {border-top:5px solid #07646c; padding-top:16px}
small,figcaption {color:#435869}
h1,h2,h3 {line-height:1.2; break-after:avoid}
h1 {margin:6px 0 10px}
h2 {color:#075e68; margin:1.6em 0 .5em}
p {max-width:83ch}
aside {background:#e9f4f6; padding:12px; border-left:4px solid #07646c}
div {overflow:auto}
table {width:100%; border-spacing:0; font-variant-numeric:tabular-nums;
 font-size:.93em; text-align:left; margin-bottom:10px}
th,td {padding:.55em .7em; border-bottom:1px solid #c8d5db;
 vertical-align:top; overflow-wrap:normal}
th {background:#e3eef1; color:#10454f}
tbody tr:nth-child(even) {background:#f4f7f9}
td:nth-child(2) {font-weight:600}
td:empty::after {content:"—"; color:#657888}
figure {margin:26px 0; border-top:1px solid #bacfd2}
figcaption {font-size:.94em; margin:.5em 0}
img {display:block; width:auto; max-width:100%; max-height:83vh;
 height:auto; margin:auto; object-fit:contain}
summary {color:#075e68; cursor:pointer; font-weight:600}
details {padding:10px 0}
pre {white-space:pre-wrap; font-size:.9em}
@page {margin:14mm}
@media print {
 body {padding:0; font-size:10pt}
 div {overflow:visible}
 table {font-size:8.5pt}
 th,td {overflow-wrap:anywhere; padding:.4em}
 tr,figure {break-inside:avoid}
 h2 + p {break-after:avoid}
 th {overflow-wrap:normal}
 figure {margin:14px 0}
 img {max-height:173mm}
 details {display:none}
}
"""
"""On-screen layout and print pagination for decision 038."""


def sections(lines: Sequence[str]) -> str:
    """Render the headings, tables and notes from the analysis."""
    parts: list[str] = []
    table = False
    for line in [*lines, ""]:
        if line.startswith("| ---"):
            continue
        if line.startswith("| "):
            cell = "td" if table else "th"
            if not table:
                parts.append("<div><table><thead>")
            parts.append("<tr>")
            for value in line.strip("|").split("|"):
                parts.append(f"<{cell}>{escape(value.strip())}</{cell}>")
            parts.append("</tr>")
            if not table:
                parts.append("</thead><tbody>")
            table = True
            continue
        if table:
            parts.append("</tbody></table></div>")
            table = False
        if line.startswith("## "):
            parts.append(f"<h2>{escape(line[3:])}</h2>")
        elif line:
            parts.append(f"<p>{escape(line)}</p>")
    return "".join(parts)


def figure(index: int, run: SavedRun, title: str, result: str) -> str:
    """Embed the saved plot unchanged with its result and conditions."""
    file = run.folder / "plot.png"
    try:
        png = file.read_bytes()
    except OSError:
        image = "<p>The saved plot is unavailable.</p>"
    else:
        data = base64.b64encode(png).decode("ascii")
        image = (
            f'<img alt="{escape(title)} — saved plot.png" '
            f'src="data:image/png;base64,{data}">'
        )
    settings = json.dumps(run.info.get("settings", {}), indent=2)
    setup = escape(str(run.info.get("configuration", "unknown")))
    version = escape(str(run.info.get("motorbench_version", "unknown")))
    commit = escape(run.short_commit)
    return (
        f"<figure><h3>Figure {index} · {escape(title)}</h3>{image}"
        f"<figcaption>{escape(result)}<br>Setup · {setup} · "
        f"{escape(run.folder.name)} · motorbench {version} {commit}"
        "</figcaption></figure>"
        "<details><summary>Recorded settings</summary>"
        f"<pre>{escape(settings)}</pre></details>"
    )


def report_html(
    motor: str,
    made: datetime,
    analysis: Sequence[str],
    figures: Sequence[tuple[SavedRun, str, str]],
    provenance: Sequence[str],
    excluded: Sequence[str],
) -> str:
    """Combine the selected evidence in a single offline document."""
    latest = max((run for run, _, _ in figures), key=lambda r: r.order)
    unit = escape(latest.unit)
    count = len(figures)
    heading = f"{escape(motor)} · {unit}"
    rig = latest.info.get("rig_file", {})
    name = rig.get("name") if isinstance(rig, dict) else None
    page = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{heading}</title><style>{STYLE}</style><body>",
        f"<header><small>motorbench {__version__} · MOTOR DATASHEET"
        f" · {made:%Y-%m-%d %H:%M}</small>",
        f"<h1>{escape(motor)}</h1><p>Unit <strong>{unit}</strong> "
        f"{escape(latest.label)} · {escape(str(name or latest.bench))}"
        f" · {count} completed {'test' if count == 1 else 'tests'}"
        "</p></header>",
    ]
    if latest.bench == "simulator":
        page.append(
            "<aside><strong>Simulated bench.</strong> These results "
            "describe the model. They do not characterize a physical "
            "motor.</aside>"
        )
    page.extend(
        [sections(analysis), sections(provenance), "<h2>Test figures</h2>"]
    )
    for index, (run, title, result) in enumerate(figures, 1):
        page.append(figure(index, run, title, result))
    if excluded:
        page.append(
            f"<details><summary>Runs left out ({len(excluded)})</summary>"
        )
        page.extend(f"<p>{escape(reason[2:])}</p>" for reason in excluded)
        page.append("</details>")
    return "".join(page) + "</body></html>"
