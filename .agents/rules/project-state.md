---
trigger: model_decision
description: The state of motorbench after v1.0.0 and the work that remains. Read when planning work, the post-release audit, the hardware phase or the course report.
---

# State after v1.0.0

Updated 2026-12-12. `docs/audit.md` is the authority; update this file when a pull request changes what follows.

## Where things stand

- `main` is v1.0.0 (#66), with every earlier change squash-merged through #1 to #65 and each version tagged except v0.26.0, which was withdrawn.
- 634 test functions, 908 collected with parameters; CI passes on Ubuntu and Windows.
- 49 audit findings recorded in `docs/audit.md` (F1 to F48 plus F92 fixed in PR 21), none S1 on `main` yet. Of the 13 S2 findings at v1.0.0, 10 are fixed, F11 was checked and found right, and F32 and F34 are documented with their plans for the rig. F33 is accepted. Post-release audit findings F49 to F95 are addressed in the v1.1.0 fix package.
- The MECH 410G report is due 2026-12-20 and is written outside the repository. The full v1.1.0 fix package merges before the report, overriding the earlier freeze that had limited pre-report changes to S1 and S2 fixes. The report describes v1.1.0 and the audit, verification, review and fixes that led to it.

## Open findings

| ID | Sev. / pri. | What is left |
| --- | --- | --- |
| F48 | S4 / P2 | The decision records' register: 33 of 34 contain contractions. The `decision-register-audit` skill covers it |
| F24 | S3 / P1 | No interval on the efficiency map's points, the nominal speed, peak efficiency, BWPI or UBUL |
| F25 | S3 / P1 | No anti-aliasing before the hub's 1 kHz load-cell samples; a hardware choice |
| F27 | S3 / P1 | The Angle reading does not follow the rotor while a test waits for the operator to relock it |
| F30 | S3 / P1 | The cogging interval scales the cradle's sensitivity, where its resolution in N·m is what matters |
| F10 | S3 / P2 | The simulator models only the BotWheel |
| F14 | S3 / P2 | The 270th-order cogging aliases above about 111 rpm at 1 ms steps |
| F17 | S3 / P2 | Cart emulation, the rig plan's E1, is not built |
| F35 | S3 / P2 | Readings are kept as Python objects; the longest allowed run would need about 4.5 GB |
| F28 | S4 / P2 | The drive's angle reading dominates Kt's interval |
| F36 | S4 / P2 | Red error text fails contrast on a dark theme |

The audit plan's items still open are in `docs/audit.md`, "Left open at v1.0.0": DES-2, RES-4, SIM-5, RT-6, RT-10, MOT-4 and PER-3.

## Order of work

1. Before 2026-12-20, land the full v1.1.0 fix package (Batches 0 to 7, the three F48 decision-record wording pull requests, Batch 8, and the final "Release 1.1.0" pull request) and write the report describing v1.1.0 and the audit, verification, review and fixes that led to it. Any item left unfinished by the evening of 2026-12-15 waits for v1.2.0 after the report.
2. In January 2027, carry out the hardware phase in `docs/hardware-phase.md` in its order, deciding and buying first (F25, F32, F34), writing the adapters with contract tests, and then running the checks before rig day (RT-5, RT-6, RT-10) and rig day itself.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed and edited by me.
