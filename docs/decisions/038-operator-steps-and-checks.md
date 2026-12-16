# 038. Operator steps, check results and setting sources

- Status: Accepted
- Date: 2026-12-15

## Context

A mass change or relock (decisions 018 and 027) can take longer than the measurement. The status line truncates long instructions and the elapsed time includes the wait. A single pass count hides the bands of decision 025. Values from decisions 030 and 035 can look identical to a manual entry.

## Options

A modal prompt would take focus from STOP. The status line cannot fit a full relock instruction. A panel above Continue keeps the action beside the request. A second file with formatted checks could drift from the numerical summary. Reusing the band calculations for events and saved data keeps one interpretation. A tooltip alone would hide the source of Kt.

## Decision

Follow the [interface design references](../references.md#interface-design). Fitts’s law favours a large fixed STOP target. Proximity puts the step beside Continue and the reset beside the settings. A persistent bench and unit heading and explicit verdicts apply Nielsen’s visibility and recognition heuristics. Use restrained colour, visible keyboard focus and redundant symbols, with WCAG 2.2 criteria 1.4.3 and 2.4.7 as references. Retain the native form editors and use the space below the readings for the method.

Number each action, including preloads and removals, and show the destination angle number for relocks. Replace the idle controls above Continue while waiting. Exclude the waiting interval from the estimate. Keep the STOP shortcut active. Show each rig measurement, band and verdict in the trial area. Reconstruct the same rows from recorded settings and measurements for review. Use the setting metadata to identify file defaults and name the source run and date for measured Kt. Leave space for values and units by allocating more of the column to labels. Longer forms scroll vertically.

## Consequences

Operator delays remain part of wall time in the archive. No new result keys are required. The recorded failed count and plot remain the historical evidence if a future version changes a band. An edited setting may differ from its labelled starting value.

### Window review (added 2026-12-15, PR 45)

A long index alone requires scanning every setup. Filtering titles keeps the hierarchy visible, and the movable divider and fitted figures leave more room for the current page. The diagram explains connections but shortens values. A second tab preserves each message and count. Centre the brand and selectors together, separate state marks from test names and keep the method apart from readings. Give the motor more width than the unit.

Separate physical units of a known model need only IDs. Copying the BotWheel file for an unknown motor risks carrying over its ratings. A blank form asks for the source, conventions and limits and uses the motor parser before creating a file. The direct-drive and temperature assumptions of decisions 006 and 030 still apply. Preparing a file cannot change the simulated plant.

Confirming every exit would interrupt routine review. Confirm only a running test and leave STOP available while the choice is open. Keep running is the default. If the worker has not stopped, keep the window open.

A sheet restricted to the highlighted setup would lose comparisons across configurations. The window takes the latest completed test for the selected unit, motor and bench, with the selected rig file digest where available. A missing digest cannot establish the same rig. Keep excluded attempts separate. Omit unmeasured reference rows and describe only methods with data. Preserve command-line Markdown for existing scripts. The window also embeds original plots in a printable HTML file. This increases file size but keeps figures attached when the report is copied. In the review window, show the measured quantities before raw fields and offer the original figure at full size for reading small annotations. Captions name the run and setting details come from the run record, since a method summary can describe defaults that were changed.

### Finding a passage (added 2026-12-15, PR 45)

Title filtering misses terms in procedures, references and check tables. Removing the field would leave long pages difficult to scan. Replace the title filter with Ctrl+F on the displayed page, a visible match count and navigation in both directions. The full index remains available. Keep captions close to their figures. Give initial keyboard focus to the test selector so the motor menu does not appear to be pressed at launch. Separate the settings from the source and readiness notes with a rule and consistent space.

(Added 2026-12-16: Display reconstructed bands only when their failure count matches the archive. If reconstruction fails, show the recorded fields and refer to the original plot. Audit F123.)

AI usage: options researched and text drafted with GPT-6.3 Astra and GPT-6 in Codex; I made the decisions and reviewed the text.
