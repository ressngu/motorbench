---
name: post-release-audit
description: Plan and run motorbench's audit after v1.0.0, area by area, with findings recorded in docs/audit.md. Use when Ress asks for the post-release audit, a review of an area, or what to work on next.
---

# The audit after v1.0.0

The audit before v1.0.0 (December 7 to 10, 2026) followed a plan with 14 areas, scales and exit criteria; its findings F1 to F48, its results by item and its log are in `docs/audit.md`. This audit continues it with the same scales and format.

## Scales and format

- Severity: S1 a wrong result or unsafe; S2 wrong for the rig or another motor; S3 design, works but costs time or invites mistakes; S4 polish.
- Priority: P0 before the next release; P1 before the rig; P2 later.
- Areas: COM completeness, DES design, RES research accuracy, UNC uncertainty, SIM simulator, RT real time, SAF safety, MOT other motors, RIG physical setup, GUI window, TST tests, DOC documentation, DAT data, PER performance.
- Each finding: the next ID (F49 onward), areas, severity, priority, status, and evidence a reader can check (a file and line, a source's section, or a measured number).

## Scope, in order

1. **The open findings** in `docs/audit.md` and the items under "Left open at v1.0.0". For each, state whether it can be done without hardware, its smallest fix, and its cost. F48 has its own skill, `decision-register-audit`.
2. **Research accuracy again.** Re-read each test's sources against its module, decision and guide page (RES-5's table). Check each plot against its method's presentation and its fit (F46 and F47 are the precedents).
3. **Readiness for the rig.** Walk `docs/hardware-phase.md` against the code: every adapter's interface, every item to decide or buy, and every check before rig day, with what is missing.
4. **Consistency.** Numbers in the README, user manual, guide, audit and decisions agree with each other and with fresh run folders (the `check-results` skill makes them).

## How to run it

- Present the plan with the findings expected in each area, and wait for Ress to agree before changing anything.
- Record each finding in `docs/audit.md` as it is found, with its evidence, even before it is fixed.
- One pull request per area or per closely related set of findings (the `make-a-change` skill). A fix that should not change results is checked byte for byte; a fix that does states by how much and why.
- Report each finding to Ress in plain terms: what is wrong, the evidence, the options with their sources, and a recommendation. He decides.
- Update `.agents/rules/project-state.md` when findings close or new ones open.

AI usage: drafted with Claude; reviewed and edited by me.
