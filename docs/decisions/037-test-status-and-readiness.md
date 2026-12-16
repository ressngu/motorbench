# 037. Test status and readiness

- Status: Accepted
- Date: 2026-12-15

## Context

The commissioning order in decisions 025, 026 and 033 guides a new rig but says little about progress on an individual motor. A stopped repeat must be visible even if a completed result remains on the datasheet. A completed rig check can report failed bands.

## Options

A binary checklist hides interruptions and failed bands. Replacing a completed result after a stopped repeat discards useful evidence. A start interlock on every missing item would prevent the initial calibration and diagnostic work. Colour alone is ambiguous.

## Decision

Mark the newest attempt on the unit, bench and motor file of decision 035 with a symbol, colour and tooltip. Count only complete attempts. An absent attempt is not run. A stopped or interrupted attempt is stopped. A completed check with failed bands is failed. A changed rig file or a torque result recorded without the required cradle correction needs review. Otherwise it is complete. Expiry today does not change yesterday’s correction. A datasheet still uses completed measurements.

Use the locked check for calibration, resonance, locked and free tests. Use the driven check for driven and loaded tests. Neither check requires itself. Torque constant, current step, resonance, cogging, shorted drag and efficiency need the cradle correction. Decision 031 governs its setup, direction and age across units. The locked check and inertia form start from measured Kt when available. The locked check tests the cradle itself before calibration. A failed or missing check leaves that setup unverified. Missing calibration leaves torque uncorrected. Missing Kt leaves the file value as the default.

## Consequences

Warnings describe the next run. Status describes the last attempt. Neither changes the independent limits, interlocks, validation or STOP path. An operator can run a diagnostic before the rest of commissioning and see the missing evidence.

(Added 2026-12-16: A failure to read the archive clears earlier marks and counts. An unverifiable check cannot establish readiness. Audits F122 and F123.)

AI usage: options researched and text drafted with GPT-6.3 Astra and GPT-6 in Codex; I made the decisions and reviewed the text.
