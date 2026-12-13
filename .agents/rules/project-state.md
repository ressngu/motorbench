---
trigger: model_decision
description: The state of motorbench after v1.1.0 and the work that remains. Read when planning work, the hardware phase or the course report.
---

# State after v1.1.0

Updated 2026-12-13. `docs/audit.md` is the authority; update this file when a pull request changes what follows.

## Where things stand

- `main` is v1.1.0 (#79, 2026-12-13), with every earlier change squash-merged through #1 to #78, followed by PR 34's documentation corrections (F96). Every version is tagged except v0.26.0, which was withdrawn.
- 779 test functions, 1108 collected with parameters; CI passes on Ubuntu and Windows.
- 96 audit findings in `docs/audit.md`. F1 to F48 come from the audit before v1.0.0. F49 to F95 come from the post-release audit and are all fixed in v1.1.0, F85 in software with its hardware adapters left for January. F96 is fixed in PR 34. Of the S2 findings, F11 was checked and found right, and F32 and F34 are documented with their plans for the rig. F33 is accepted.
- The MECH 410G report is due 2026-12-20 and is written outside the repository. It describes v1.1.0 and the audit, verification, review and fixes that led to it, with its numbers from the runs of v1.1.0 (`scripts/run_every_test.py` into a new, empty folder).

## Open findings

| ID | Sev. / pri. | What is left |
| --- | --- | --- |
| F25 | S3 / P1 | No anti-aliasing before the hub's 1 kHz load-cell samples; a hardware choice |
| F10 | S3 / P2 | The simulator models only the BotWheel |
| F14 | S3 / P2, deferred past v1.1.0 | The 270th-order cogging aliases above about 111 rpm at 1 ms steps |
| F17 | S3 / P2 | Cart emulation, the rig plan's E1, is not built |
| F35 | S3 / P2 | Readings are kept as Python objects; the longest allowed run would need about 4.5 GB |
| F28 | S4 / P2 | The drive's angle reading dominates Kt's interval |

The audit plan's items still open are in `docs/audit.md`, "Left open at v1.0.0": DES-2, RES-4, SIM-5, RT-6, RT-10, MOT-4 and PER-3.

## Order of work

1. Before 2026-12-20, the report.
2. In January 2027, carry out the hardware phase in `docs/hardware-phase.md` in its order, deciding and buying first (F25, F32, F34), writing the adapters with contract tests, and then running the checks before rig day (RT-5, RT-6, RT-10) and rig day itself.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed and edited by me.
