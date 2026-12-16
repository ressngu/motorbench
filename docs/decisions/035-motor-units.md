# 035. Motor units and datasheets

- Status: Accepted
- Date: 2026-12-15

## Context

Two BotWheels share a model and published constants. Mixing their runs can put a torque constant from one shaft into the inertia of another. Decisions 005, 009, 024 and 030 already provide run folders, a latest-run rule and a motor file. Decision 031 gives the cradle its own identity.

## Options

A directory per unit would change the flat archive and hide calibrations shared by a rig. A register could retain unused labels but could become separated from the measurements. Recording the unit in each run travels with the evidence. Free text suits labels but is ambiguous in paths. A short identifier can serve both the selector and the file name.

## Decision

Use an ASCII letter or digit followed by up to 39 letters, digits, underscores or hyphens. Reuse the spelling of an existing ID. A short optional label describes it. The reserved ID unassigned includes legacy evidence. Never infer a serial number. Select the latest completed run per test within the unit, motor digest, bench type and bench motor description. Without an explicit bench the latest matching run selects it. Use legacy runs without a digest only when the unassigned archive lacks motor files. Keep those runs in their own group. The window and command line use the selected motor file. The same scope governs inherited Kt. Calibration remains a property of the cradle.

## Consequences

The file datasheet-ID.md leaves other units intact. Unassigned keeps datasheet.md. Rebuilding a sheet for another bench with the same ID replaces that sheet, so distinct units require distinct identifiers. A file edit starts a separate group even if it changes only a comment. The sheet records exclusions. Unit labels become available across launches through the saved runs.

(Added 2026-12-16: Reusing the spelling also protects files on case-insensitive systems. If two existing IDs differ only in case, their run folders must be separated before writing either sheet. A stopped attempt with a motor digest rules out the legacy fallback for both the sheet and the torque constant. Audits F114 and F115.)

AI usage: options researched and text drafted with GPT-6.3 Astra and GPT-6 in Codex; I made the decisions and reviewed the text.
