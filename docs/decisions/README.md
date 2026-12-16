# Decision records

Each record gives a design decision: its context, the options weighed with the evidence for each, what was decided, and its consequences. A record is not rewritten once accepted; a later correction or addition goes in as a dated note, such as "(Added 2026-12-07: …)", so the record shows what was known when. The one exception is wording: a record's wording may be made formal, as decision 034 asks of the program's text, if every decision, option, number, citation, quotation and published title stays as it was and the record gets the dated note "(Added YYYY-MM-DD: wording made formal, audit F48; no decision changed.)". `tests/unit/test_docs.py` holds the records it covers to that register, quotations, code and the References sections aside.

| Record | Decision | Date | Dated notes |
| --- | --- | --- | --- |
| [001](001-interfaces.md) | Hardware interfaces for test procedures | 2026-11-26 | 12 |
| [002](002-language.md) | Programming language for the test software | 2026-11-26 | 1 |
| [003](003-tooling.md) | Development tooling | 2026-11-26 | 1 |
| [004](004-gui.md) | Graphical user interface | 2026-11-27 | 11 |
| [005](005-events-and-run-folders.md) | Progress events and run folders | 2026-11-27 | 7 |
| [006](006-safety-layer.md) | Safety layer and simulated motor temperature | 2026-11-29 | 6 |
| [007](007-driven-configuration.md) | Driven configuration and back-EMF measurement | 2026-11-30 | 4 |
| [008](008-cogging-measurement.md) | Cogging measurement | 2026-12-01 | 3 |
| [009](009-datasheet.md) | Datasheet summary | 2026-12-01 | 8 |
| [010](010-documentation.md) | Documentation | 2026-12-03 | 1 |
| [011](011-thermal-test.md) | Thermal test | 2026-12-03 | 3 |
| [012](012-loop-response-tests.md) | Speed-loop and position-loop tests | 2026-12-03 | 5 |
| [013](013-inertia-and-friction.md) | Inertia and friction test | 2026-12-03 | 2 |
| [014](014-loaded-tests.md) | Loaded configuration and load tests | 2026-12-04 | 5 |
| [015](015-disturbance-and-load-robustness.md) | Disturbance rejection and load robustness | 2026-12-04 | 4 |
| [016](016-rig-dependent-tests.md) | Rig-dependent tests: the electrical model and the plan | 2026-12-04 | 8 |
| [017](017-phase-resistance-and-inductance.md) | Phase resistance and inductance | 2026-12-04 | 5 |
| [018](018-operator-steps-and-cradle-calibration.md) | Operator steps and cradle calibration | 2026-12-04 | 5 |
| [019](019-applying-the-cradle-calibration.md) | Applying the cradle calibration | 2026-12-04 | 3 |
| [020](020-efficiency-map-and-envelope.md) | Efficiency map and envelope | 2026-12-04 | 5 |
| [021](021-drag-with-the-phases-shorted.md) | Drag with the phases shorted | 2026-12-04 | 4 |
| [022](022-cradle-resonance.md) | Cradle resonance | 2026-12-06 | 1 |
| [023](023-current-loop-step.md) | Current-loop step | 2026-12-06 | 3 |
| [024](024-motor-files.md) | Motor files | 2026-12-07 | 2 |
| [025](025-rig-checks.md) | Rig checks | 2026-12-07 | 4 |
| [026](026-test-groups-in-the-window.md) | Test groups in the window | 2026-12-07 | 3 |
| [027](027-torque-constant-across-rotor-angles.md) | Torque constant across rotor angles | 2026-12-07 | 4 |
| [028](028-bus-voltage-of-the-efficiency-map.md) | Bus voltage of the efficiency map | 2026-12-07 | 3 |
| [029](029-timing-of-periodic-loops.md) | Timing of periodic loops | 2026-12-08 | 2 |
| [030](030-motor-values-in-test-settings.md) | Motor values in test settings | 2026-12-08 | 1 |
| [031](031-rig-files.md) | Rig files | 2026-12-08 | 4 |
| [032](032-interlocks-and-silent-devices.md) | Interlocks and silent devices | 2026-12-08 | 2 |
| [033](033-setup-choice-guide-and-signals.md) | The setup choice, the guide and the Signals view | 2026-12-10 | 2 |
| [034](034-guide-format-and-signals-diagram.md) | The guide's form and the Signals diagram | 2026-12-10 | 2 |
| [035](035-motor-units.md) | Motor units and datasheets | 2026-12-15 | 0 |
| [036](036-saved-runs-and-session.md) | Saved runs and session restoration | 2026-12-15 | 0 |
| [037](037-test-status-and-readiness.md) | Test status and readiness | 2026-12-15 | 0 |
| [038](038-operator-steps-and-checks.md) | Operator steps, check results and setting sources | 2026-12-15 | 2 |

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
