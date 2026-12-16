# 036. Saved runs and session restoration

- Status: Accepted
- Date: 2026-12-15

## Context

Decision 005 records settings, but the hashes in decisions 024 and 031 cannot reconstruct a changed file. Checking a historical result must leave the current equipment under the limits of decision 006. An inherited constant may change overnight.

## Options

A list of recent folders misses copied runs. Opening the folder directly keeps the evidence portable. Applying archived files automatically risks using obsolete limits. Displaying differences leaves the operator in control. Saving entire forms would freeze measured defaults. Saving explicit edits permits a new calibration or torque measurement to take effect. A platform registry is less readily inspected or isolated for testing than an INI file.

## Decision

Archive the UTF-8 text used by each loader with the run. Open a folder for review, clear live readings and identify the saved unit, date and result. Load the editable settings and compare the archive with the active configuration. Run again uses a fresh bench, the current calibration, independent limit checks and a new folder. Retain the simulation seed for a repeat. Warn of missing files, changed fixed settings or values that cannot be represented. A repeat is a new measurement.

Save geometry, speed, equipment paths, unit, test and explicit edits per test with QSettings. The selected test identifies its setup. The two columns are fixed, so geometry determines their layout. Explicit launch paths win over saved paths. Missing restored files fall back to the packaged defaults. Check edits against current limits and discard incompatible values with a warning. A fresh session bypasses the INI entirely.

## Consequences

The archive is independent of the original paths. Legacy folders still support review without a guarantee of identical configuration. Operators must review differences before a repeat. A reset affects only the selected test. No drive state, live readings, operator confirmations or pending runs survive a restart.

(Added 2026-12-16: Loading a saved setting for a repeat is separate from explicitly editing it. Opening a saved run or changing equipment releases the preceding readings and signal log. Audits F120 and F121.)

AI usage: options researched and text drafted with GPT-6.3 Astra and GPT-6 in Codex; I made the decisions and reviewed the text.
