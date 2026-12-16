# Sprints: planned against actual

The plan of November 11, 2026 ("Motor Test Bench: Rig Elements and MECH 410G Plan", section 2.6) set five weekly sprints and a final week, about 35 hours, on the proposal's dates. This page compares that plan with what was merged, from the repository's history. Dates are merge dates on `main`, and numbers are pull requests. It feeds the report's "Objectives vs. Reality".

## The plan and what happened

| Sprint | Planned | Planned work | Done when | What was merged | Against the plan |
| --- | --- | --- | --- | --- | --- |
| 0, setup | Nov 11–13 | Scaffold, CI, PR template, branch protection; the abstract classes and clock; a quick simulator with a contract test | v0.1.0 | Repository and README Nov 25 (#1); decisions 001–004 and tooling with CI Nov 26–27 (#2–#5); interfaces and the simulated bench Nov 27 (#6, #7) | Started 14 days late. The sprint was restarted on Nov 20, then re-planned on Nov 25, when the repository was made. No PR template |
| 1, torque constant | Nov 14–20 | Run logger, fits and intervals, the torque-constant test, a safety monitor, a command-line run | Kt within 2% on the simulator; v0.2.0 (milestone 1) | Torque-constant test with its SIL test, Nov 27 (#8, v0.1.0); events and run folders Nov 28 (#10); safety layer Nov 29 (#11–#13); a window instead of a command-line run, Nov 29–30 (#14–#17) | Kt recovered 7 days late. The window replaced the command line (decision 004) |
| 2, back-EMF and cogging | Nov 21–27 | Cogging, friction and back-EMF harmonics in the model; FFT helpers; the back-EMF and cogging tests | Both tests pass their checks | Back-EMF Nov 30 (#18–#21, v0.2.0); cogging and the shaft encoder Dec 1 (#22) | 4 days late |
| 3, frequency response | Nov 28–Dec 4 | Electrical model; frequency-response estimate with Bode, Nyquist and margins; the frequency-response test; datasheet; nightly workflow | v0.3.0 (milestone 2) | Datasheet Dec 2 (#23); speed and position loop tests with Bode, Nyquist and margins Dec 4 (#27, v0.5.0); electrical model Dec 4 (#33) | On time. The plan's rule, all four procedures by Dec 4, held. No nightly workflow: CI runs every test on both systems in each pull request |
| 4, documents | Dec 5–11 | Hardware classes with mocked connections; README, user manual, class diagram, review notes | v1.0.0-rc1 | User manual, class diagrams and documentation tests Dec 3 (#25) | Documents 8 days early. The hardware adapters moved to January, with the rig. The audit (#46 on) takes the place of review notes |
| Final | Dec 12–20 | Report; fixes only | v1.0.0 Dec 20 | v1.0.0 on Dec 10 (#66), after the audit's fixes and the walk-through's; the report from Dec 9; then v1.1.0 on Dec 13 (#79), the post-release audit's fixes | v1.0.0 before the final week, not at its end; v1.1.0 before the report, by Ress's decision of December 12 (audit F96) |

## Beyond the plan

The plan's scope was four test procedures. Once those were in, the rest of the rig plan's tests were built on the simulator, so that rig day needs adapters rather than new tests:

| Dates | Pull requests | Added |
| --- | --- | --- |
| Dec 3–4 | #26, #28–#31 | Thermal model, inertia and friction, loop tests under load, disturbance rejection |
| Dec 4 | #32–#35 | Absorber readings, the drive's voltage limit, phase resistance and inductance, operator steps and the cradle calibration |
| Dec 6–7 | #36–#40 | Calibrated cradle readings, efficiency map, shorted-phase drag, cradle resonance, current-loop step |
| Dec 7 | #41–#45 | Form precision, speed, motor files, shared modules, rig checks |
| Dec 7 | #46–#52 | The audit before v1.0.0 (`docs/audit.md`): its records, settings declared once, Kt at three rotor angles, and each result's conditions named on the datasheet |
| Dec 9–10 | #53–#66 | The audit's fixes: results' accuracy, timing, motor values, rig files, interlocks, run folders, which way positive turns and a fault for every rig check; then the walk-through's: the setup chosen first, the guide and the Signals view, their formal text, figures, links and diagram, and the plots checked against their sources; #53 to #61 merged on Dec 9 and #62 to #66 on Dec 10 (audit F95) |
| Dec 13 | #67–#79, the audit's PRs 21 to 33 | The post-release audit's fixes: the safety stop and interlocks, the calibration, resonance and rig checks, the loop and current-step analyses, the electromagnetic, thermal and efficiency results, run folders and the window, intervals for the efficiency map, BWPI and UBUL, tests for every interval's size, the decision records' register, the polish batch, and v1.1.0 |
| Dec 15 | Audit PRs 35 to 39 | STOP and passive monitoring, cradle protection, current-step timing, analysis corrections and window fixes (F97 to F109), released as v1.2.0 |
| Dec 15 | #86–#92, audit PRs 40 to 46 | Release history and AI usage, the motor-specific shorted-drag bound, unit datasheets, saved runs and session restoration, progress and readiness, operator prompts and rig-check tables (decisions 035 to 038), released as v1.3.0 |

## What changed and why

- **Late start, early documents.** Sprint 0 began two weeks late, on Nov 25. By Dec 4 the four planned procedures were merged, as the plan's risk table asked ("all four procedures by December 4; December is docs and report"), and the documents were merged eight days early.
- **A window, not a command line.** Decision 004 (#5) chose a window with a STOP button, after Lecture 19. Building it took four pull requests in Sprint 1 (#14–#17) and a layout pass later (#24).
- **Version numbers.** The plan tied versions to milestones (v0.2.0 for milestone 1, v0.3.0 for milestone 2). In practice each test raised the minor version, following Lecture 16's small, frequent releases, so the versions do not line up with the plan's.
- **Hardware classes.** The adapters with mocked connections wait for the rig: the interfaces and the simulator already show the design (decisions 001 and 016), and the rig checks (decision 025) will commission the adapters.
- **Not done from the plan.** A PR template, a nightly workflow and review notes. CI on every pull request and the audit took their place.

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and edited by me.
