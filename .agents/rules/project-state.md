---
trigger: model_decision
description: The state of motorbench after v1.3.1 and the work that remains. Read when planning work, the hardware phase or the course report.
---

# State after v1.3.1

Updated 2026-12-20, audit PR 48 (documentation only). Follow `docs/audit.md` and update this file when a pull request changes the project state.

## Where things stand

- Version 1.3.1 addresses F113 to F125. The audit separates the released v1.3.0 evidence from the patch.
- Version 1.3.0 (2026-12-15) covers audit PRs 40 to 45. Decisions 035 to 038 add units, separate datasheets and Kt sources, archived configurations, repeat and restore, readiness and operator guidance. Every default summary and CSV matches v1.2.0. Use `--fresh` for a window without saved preferences.
- Version 1.2.0 (2026-12-15) includes the fixes from audit PRs 35 to 38, following v1.1.0 (#79) and PR 34's documentation corrections (#80). Every version is tagged except v0.26.0, which was withdrawn.
- There are 826 test functions and 1176 cases with parameters. CI checks Ubuntu and Windows. A documentation test holds TST-1's counts to the test files (F110).
- There are 128 audit findings in `docs/audit.md`. F1 to F48 come from the audit before v1.0.0. F49 to F95 come from the post-release audit and are all fixed in v1.1.0, F85 in software with its hardware adapters left for January. F96 is fixed in PR 34. F97 to F109 are fixed in v1.2.0. F110 is fixed and F111 documented in PR 40. PR 41 fixes F112. PR 47 fixes F113 to F125. Audit PR 48 corrects the attribution record (F126) and documents two open issues (F127 and F128). Of the S2 findings, F11 was checked and found right, and F32 and F34 are documented with their plans for the rig. F33 is accepted.
- The final MECH 410G report is kept outside the repository. It describes v1.3.1 and the audits, reviews and fixes that led to it. Its results come from the v1.3.1 runs (`scripts/run_every_test.py` into a new, empty folder).

## Open findings

| ID | Sev. / pri. | What is left |
| --- | --- | --- |
| F127 | S1 / P1 | Some non-default torque trial lengths produce overlapping sample blocks and a shorter averaging interval than requested. |
| F128 | S3 / P1 | Failure to write the initial `run.json` may leave a writer waiting on its queue. This risk was identified by inspection only. |
| F25 | S3 / P1 | No anti-aliasing before the hub's 1 kHz load-cell samples; a hardware choice |
| F10 | S3 / P2 | The simulator models only the BotWheel |
| F14 | S3 / P2, deferred past v1.1.0 | The 270th-order cogging aliases above about 111 rpm at 1 ms steps |
| F17 | S3 / P2 | Cart emulation, the rig plan's E1, is not built |
| F35 | S3 / P2 | Readings are kept as Python objects; the longest allowed run would need about 4.5 GB |
| F28 | S4 / P2 | The drive's angle reading dominates Kt's interval |

The audit plan's items still open are in `docs/audit.md`, "Left open at v1.0.0": DES-2, RES-4, SIM-5, RT-6, RT-10, MOT-4 and PER-3.

## Order of work

1. Resolve F127 and investigate F128 before operating the rig.
2. In January 2027, carry out the hardware phase in `docs/hardware-phase.md` in its order, deciding and buying first (F25, F32, F34), writing the adapters with contract tests, and then running the checks before rig day (RT-5, RT-6, RT-10) and rig day itself.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex. GPT-6 in Codex drafted the 2026-12-20 update.
