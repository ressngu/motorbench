# Audit

A full audit of motorbench before v1.0.0 and before the rig is built: is it complete against the rig plan, designed so it is easy to change, accurate to its sources, ready for other motors and for the hardware, and does it meet the course's goals. The audit plan lists every item; this page holds the baseline, the findings and each item's result. Findings are kept here, open or closed, so the report can cite them.

## Scales

| Severity | Meaning |
| --- | --- |
| S1 | A wrong result, or unsafe |
| S2 | Wrong for the rig or for another motor, or blocks v1.0.0 |
| S3 | Design: works, but costs time or invites mistakes |
| S4 | Polish |

| Priority | When |
| --- | --- |
| P0 | Before v1.0.0 |
| P1 | Before the rig |
| P2 | Later |

Areas: COM completeness, DES design, RES research accuracy, UNC uncertainty, SIM simulator, RT real time, SAF safety, MOT other motors, RIG physical setup, GUI window, TST tests, DOC documentation, DAT data, PER performance.

## Baseline

v0.17.0, commit 6841ee4 on main, 2026-12-07. 406 unit and 67 software-in-the-loop test functions; 613 tests pass locally (two Qt-only tests deselected), 615 in CI.

Every test at its defaults on the simulated BotWheel (PER-1), wall time on the audit machine:

| Test | Time (s) | Test | Time (s) |
| --- | --- | --- | --- |
| Torque constant | 3.4 | Inertia and friction | 3.4 |
| Phase R and L | 0.3 | Speed loop under load | 27.0 |
| Back-EMF | 3.2 | Position loop under load | 16.3 |
| Cogging | 4.9 | Disturbance | 4.0 |
| Shorted drag | 3.7 | Efficiency map | 5.9 |
| Thermal | 27.8 | Cradle calibration | 3.0 |
| Speed loop | 7.6 | Cradle resonance | 1.9 |
| Position loop | 8.9 | Current step | 0.6 |
| | | Rig checks, locked and driven | 0.1 and 0.2 |

The run folders and datasheet of this baseline are the reference for every later change: a change that should not move a result is checked by comparing its run folders byte for byte.

## Findings

| ID | Area | Sev. | Pri. | Status | Finding |
| --- | --- | --- | --- | --- | --- |
| F1 | DAT, RIG | S2 | P1 | Open | `run_folder.py` keys a cradle calibration by motor (`SAME_CRADLE = ("type", "motor")`), not by the cradle's setup. A new motor on the same cradle finds no calibration; a re-mounted cradle keeps an old one |
| F2 | MOT | S2 | P1 | Open | The back-EMF test's `pole_pairs: int = 15` is a setting the window doesn't show, so another motor's Kt and THD would be computed with the BotWheel's 15 |
| F3 | RES, RT | S2 | P0 | Fixed (this PR) | The THD meant to count to the 40th harmonic but stopped silently at the spectrum's last bin: the 10th at 200 rpm with 1 kHz samples, which sits on the Nyquist frequency itself. It now counts only harmonics below Nyquist, averages only trials that count the same harmonics, and the datasheet names the highest one counted (decision 007, note of 2026-12-07). The simulated THD moves from 0.04483 to 0.04478, against the model's 0.04472 |
| F4 | RT | S2 | P1 | Open | `Clock.wait` is relative, so on hardware each wait adds the loop's own time and the period drifts (Lecture 20: wait until absolute times). Only `SimClock` exists |
| F5 | RT, PER | S2 | P1 | Open | `RunFolder._append` writes and flushes on every event, in the test's thread. On the rig, disk latency lands inside the loop (Lecture 21: log through a buffer to a low-priority writer) |
| F6 | DAT | S3 | P1 | Open | `run.json` has no format version, so a later reader can't tell old folders from new |
| F7 | MOT, RIG | S2 | P1 | Open | Motor files state their conventions in free text and have no entries for a gear ratio, encoder counts or the thermistor |
| F8 | SAF, RIG | S2 | P1 | Open | No check stops a run when the cradle nears its load cells' range (90% of full scale), and no interlock input exists |
| F9 | GUI | S3 | P0 | Fixed (PR 2) | All 18 tests sat in one drop-down, in no order the operator follows. Now grouped under a heading for each setup, in rig-day order (decision 026) |
| F10 | SIM, MOT | S3 | P2 | Open | The simulator models the BotWheel only and refuses another motor's file (decision 024), so a new motor can't be rehearsed before it is on the rig |
| F11 | RT, RES | S2 | P1 | To check | The loop tests' phase includes the simulator's 1 ms hold, half a step of delay (Lecture 20: ZOH adds T/2) |
| F12 | RES, UNC | S3 | P1 | Open | The cogging amplitude reads 0.9% low, 3.8 times its interval. Decision 008 explains why: 0.2% comes from the angle bins, and the rest is viscous drag on the speed ripple that cogging itself causes (with no viscous friction the test reads 0.024994 against 0.025 N·m). The rig will see the same bias, yet neither the interval nor the datasheet carries it. Correct for it from the encoder's speed and b, or report it as a bias |
| F13 | UNC | S3 | P1 | Fixed (PR 7): the bandwidth is read from a cubic spline through the gain in dB against log frequency; on the simulator it now reads 12.7538 Hz against the model's 12.7526 Hz | Loop bandwidths are interpolated linearly between 20 frequencies. On that grid the exact model gives 12.673 Hz, against 12.754 Hz on a fine one: 0.6% low, far outside the reported ±0.0001 Hz, which covers trial-to-trial scatter only |
| F14 | SIM | S3 | P2 | Open | With 1 ms steps, the BotWheel's 270th-order cogging aliases above about 111 rpm (270 × 111/60 Hz = 500 Hz), and sensors are sampled at 1 kHz with no anti-aliasing filter. The cogging test runs at 1 rpm, so no result changes; the driven tests' speed ripple is slightly wrong |
| F15 | COM, RES | S2 | P1 | Fixed (PR 6): decision 027 built; Kt at three lock angles with the ripple fitted out, and the current step's torque per amp at each level with its ratio to the smallest | The rig plan's B2 asks Kt at three lock angles from −10 to 10 A in 2 A steps; the test uses one angle from −5 to 5 A in 1 A steps, and no decision records why. On a real motor, back-EMF harmonics make torque ripple, so Kt at one angle is biased by the ripple there; the simulator has no such ripple, so its tests can't show it. Above 5 A, Kt(i) shows saturation, but needs holds within the 15 A, 3 s peak |
| F16 | COM, SAF | S2 | P1 | Fixed (PR 7): decision 028 built; the map records its bus voltage and every row that rests on it names it. The bus window moves to the rig file with RIG-1 | The rig plan's C1 and C2 map efficiency at 24 and 36 V; the test runs at whatever the bus is, and the BotWheel's limits (32 to 40 V) would stop a 24 V run. Decide which gives way |
| F17 | COM | S3 | P2 | Open | The rig plan's E1, cart emulation, is not built |
| F18 | RES, DAT | S3 | P1 | Fixed (PR 7): each loop row on the datasheet names its sine amplitude, step size or load, such as "±5° sines" | With friction, the position loop's bandwidth depends on the sine's amplitude: 4.0 Hz at the default 5°, against 5.0 Hz without friction (a tested behaviour, decision 012). The datasheet row doesn't name the amplitude |
| F19 | RIG, DOC | S3 | P1 | Open | Which way positive turns, seen from the shaft's end, is set when the drive is calibrated and recorded nowhere. The rig checks confirm the sensors agree with each other, not with a stated direction |
| F20 | DOC | S4 | P0 | Fixed (this PR) | Decision 025 gave Lecture 17 the title *Testing*; it is *Software Testing and Test Pipelines* |
| F21 | DOC | S4 | P2 | Open | Citation form: Lee et al. (2023) appears in two forms; Taran et al. (2019) lacks pages; Leitner et al.'s volume and pages were not confirmed (the DOI was). `references.md` gives the checked forms |
| F22 | RES | S4 | P1 | Open | 15 of the 40 source rows in `references.md` were not re-checked in this audit |
| F23 | DES | S3 | P1 | Open | `run_folder.py`, a shared module, imports the calibration test's module for `CradleCalibration` and `CalibratedTorqueSensor`. Move both to a shared module when F1 is fixed, since both concern the cradle; the architecture test allows this one import until then |
| F24 | UNC | S3 | P1 | Open | The efficiency map's points, nominal speed and peak efficiency carry no interval, nor do BWPI and UBUL, which use the nominal speed. BWPI moves 1% for each 1% of nominal speed (`uncertainty.md`) |
| F25 | RIG, RT | S3 | P1 | Open | The cradle resonance test samples at 1 kHz with no anti-aliasing filter; a cradle mode above 500 Hz would alias into the band it reads. The hub's load-cell ADC must low-pass below 500 Hz, or the hub must sample faster (`timing.md`) |
| F26 | DOC | S4 | P0 | Fixed (PR 3) | `conventions.md` called the positive-direction finding F27; it is F19 |
| F27 | RIG, GUI | S3 | P1 | Open | While a test waits for the operator, the window shows the last reading the test took. To relock the rotor at an angle (decision 027) on the rig, the Angle reading should follow the rotor: the worker could read the drive while it waits. On the simulator the angle changes only on Continue, and extra readings would shift the noise sequence, so this waits for the rig |
| F28 | UNC, RIG | S4 | P2 | Open | The drive's angle reading, 3200 counts a turn on the simulated BotWheel, is most of Kt's interval: ±0.00080 N·m/A, where the slopes alone give ±0.00012. A finer angle reading in the locked setup, such as the rig's 14-bit shaft encoder (decision 008), would cut that part about fivefold |

## Results by item

### COM-2: the rig plan's tests against what is built

| Rig plan | Status | Where |
| --- | --- | --- |
| A1, cradle calibration | Built | Decision 018 |
| A2, cradle resonance | Built | Decision 022 |
| B1, phase R and L | Built differently: the ODrive's own calibration, not a 4 V step read by the AD3. The step was weighed and set aside | Decision 017 |
| B2, torque constant | Built at three lock angles, from −5 to 5 A; Kt at 10 and 15 A from the current step, since 9 s holds at 10 A exceed the I²t limit | Decision 027 |
| B3, back-EMF | Built | Decision 007 |
| B4, shorted drag | Built | Decision 021 |
| B5, cogging | Built | Decision 008 |
| B6, inertia and friction | Built by Lee et al.'s sines, not the two-slope method | Decision 013 |
| C1 and C2, efficiency and envelope | Built, at the bus the motor runs from, which every row names; the 24 V map dropped | Decisions 020 and 028 |
| C3, thermal | Built | Decision 011 |
| D1, current loop (LR-2) | Built on the simulator; its rig half waits for the probe | Decision 023 |
| D2, speed and position loops | Built | Decision 012 |
| D3, disturbance (DL-1) | Built | Decision 015 |
| E1, cart emulation | Not built | F17 |

### RES-1: references

`references.md` lists every source, what it's cited for and whether it was checked. Of its 40 rows outside the course lectures (some group several documents from one maker), 21 were checked on 2026-12-07, 4 were found to exist as cited, and 15 were not reached (F22). Every checked source supported the claim it is cited for; two citations were corrected or qualified (F20, F21).

### RES-2: conventions

`conventions.md` collects the current, voltage, resistance, sign, unit and uncertainty conventions, each with its decision. No result was found using a different convention from its decision. One gap: the physical positive direction (F19).

### RES-3: each simulated result against the model's truth

The simulator's parameters are the truth; each result should come back within its interval. Default settings, on v0.19.0. Decision 027 gave the simulator its torque ripple, so the tests locked at one angle now have Kt at that angle, 0.98 × 0.951 = 0.93198 N·m/A, as their truth. Its other moves are in its dated note.

| Quantity | Truth | Result | Bias | 95% interval | Bias / interval | SIL tolerance |
| --- | --- | --- | --- | --- | --- | --- |
| Kt, three angles (N·m/A) | 0.951 | 0.951094 | +0.010% | ±0.085% | 0.1 | 2% |
| Torque ripple (% of Kt) | 2 | 2.021 | +1.1% | ±4.3% | 0.2 | Its interval |
| ke_ll (V·s/rad) | 1.09812 | 1.09810 | −0.002% | ±0.011% | 0.2 | 1% |
| THD | 0.04472 | 0.04478 | +0.12% | none | – | ±0.003 |
| R (Ω) | 0.8 | 0.7984 | −0.20% | ±0.54% | 0.4 | 1% |
| L (mH) | 1.7 | 1.6998 | −0.013% | ±1.19% | 0.0 | 2% |
| Cogging amplitude (N·m) | 0.025 | 0.024782 | −0.87% | ±0.23% | **3.8** | 2% |
| Shorted damping (N·m·s/rad) | 0.75367 | 0.75370 | +0.003% | ±0.017% | 0.2 | 0.1% |
| L/R (ms) | 2.125 | 2.1287 | +0.17% | ±0.31% | 0.6 | 1% |
| Inertia (kg·m²) | 0.004 | 0.0039942 | −0.15% | ±0.11% | 1.3 | 0.3% |
| Coulomb friction (N·m) | 0.06 | 0.05989 | −0.18% | ±1.3% | 0.1 | 2% |
| Viscous friction (N·m·s/rad) | 0.0025 | 0.0025110 | +0.44% | ±2.4% | 0.2 | 3% |
| R winding–housing (K/W) | 0.45 | 0.4490 | −0.22% | ±0.16% | 1.3 | 3% |
| R housing–air (K/W) | 1.9 | 1.9008 | +0.04% | ±0.04% | 1.0 | 2% |
| C winding (J/K) | 120 | 119.34 | −0.55% | ±0.36% | 1.5 | 5% |
| C housing (J/K) | 900 | 899.99 | −0.001% | ±0.07% | 0.0 | 3% |
| Speed bandwidth (Hz) | 12.7526 | 12.7538 | +0.010% | ±0.001% | **8.0** | 1% |
| Current bandwidth (Hz) | 159.15 | 159.29 | +0.08% | ±0.96% | 0.1 | 1% |
| Torque per amp, current step, one angle (N·m/A) | 0.93198 | 0.93174 | −0.025% | ±0.063% | 0.4 | 0.2% |
| Torque per amp at 10 A over 5 A | 1 | 1.00095 | +0.095% | ±0.24% | 0.4 | Its interval |
| Torque per amp at 15 A over 5 A | 1 | 1.00083 | +0.083% | ±0.14% | 0.6 | Its interval |
| Cradle resonance gain, one angle (N·m/A) | 0.93198 | 0.93180 | −0.019% | ±0.028% | 0.7 | 0.1% |
Every bias is inside its SIL tolerance. Two results lie well outside their intervals, and both are explained: the cogging amplitude (F12) and the speed loop's bandwidth. The bandwidth's interval holds only the noiseless simulator's trial-to-trial scatter, ±0.001%, and its +0.010% is what remains of the interpolation's bias once the spline replaced straight lines (F13; −0.63% before). Its truth is now the model's exact −3 dB point, 12.7526 Hz, where the table used to give 12.754 Hz, the first point below −3 dB on a fine grid. The position loop's 4.0 Hz against the frictionless model's 5.0 Hz is friction, as its own test expects (F18). Three more sit just outside, 1.3 to 1.5 times their intervals: the inertia and two of the thermal fit's values. That is more than a 95% interval allows by chance across 22 results, so the simulator's 1 ms steps leave small biases of 0.02 to 0.6%, as decision 013 found for the inertia, 0.15% low from the shaft's 1 ms steps. They are far inside the tolerances and matter only on the simulator; they are not chased further. Until PR 6 this table said the current step's torque per amp had no interval; its summary has had one, ±0.063%, since decision 023.

### DES-1: dependencies between modules

The architecture test already kept test modules from importing each other. It now also checks that only the window imports Qt or chooses the simulator, that the simulator builds only on the device interfaces and `procedure.py`, and that no shared module imports a test's module. One exception remains: F23.

### SAF-6: STOP in every test

A unit test now starts each of the 18 tests on a bench in its own setup, presses STOP 0.3 s in, and checks three things: every drive is disabled when `stop()` returns, the run ends as stopped, and its folder says so. All 18 tests pass, in 7 s together.

### GUI-1: choosing a test

The tests are grouped under a heading for each setup, in rig-day order (decision 026, F9). Unit tests hold the rules: every test is grouped once, each group after the first is one setup, the rig checks come first, and the calibration comes before the tests that use it. The window still opens on the torque constant.

### DOC-1: the decisions index

`docs/decisions/README.md` lists every decision with its date and how many dated notes it has; a documentation test fails if a new record is left out.

### DES-3: settings declared once

Every test wrote out the same four members: a constructor taking its settings, the window's form, the test made from the form, and the settings for the run's record, about 17 lines in each of the 17 test classes. `TestWithSettings` in `procedure.py` now holds them, and each test only names the settings of its protocol in `defaults()`. The loop tests' shared base is generic in its settings. The change removes about 270 lines; every run folder, and the settings each `run.json` records, are byte-identical. Two unit tests check the base on a test double.

### DES-6: what each error says

There are 95 `raise` statements. The ones an operator can meet were read against decision 004's rule that bad input is refused with a plain message: settings checks, rig checks, errors that stop a run, the datasheet command and motor files. Thirteen said what was wrong but not what to do, and now say both, such as "Keep every current at or below the current limit, 5 A." and "The drive returned a measurement that isn't positive: check the motor's leads, then run the test again." The manual's messages table follows. The rest guard the program's own assumptions, in the simulator, the interfaces and the controller, and are written for a developer.

### COM-1: the goals, traced

| Goal (README) | Code | Decisions | Tests | Shown in |
| --- | --- | --- | --- | --- |
| Common interfaces for drives and sensors, and a simulated motor | `interfaces.py`, `sim.py` | 001, 007, 008, 016, 023 | `test_interfaces.py`, `test_sim.py`, and every SIL test | Every run folder |
| Torque constant | `torque_constant.py` | 001 (worked example), 019 | `test_torque_constant.py`, `test_torque_constant_sil.py` | Each test's run folder, made by `scripts/run_every_test.py` |
| Back-EMF | `back_emf.py` | 007 | `test_back_emf.py`, `test_back_emf_sil.py` | As above |
| Cogging | `cogging.py` | 008 | `test_cogging.py`, `test_cogging_sil.py` | As above |
| Frequency response, with Bode and Nyquist plots | `loop_response.py`, `sweep.py` | 012, 014 | `test_loop_response.py`, `test_loop_response_sil.py`, `test_loaded_sil.py` | As above; each run's `plot.png` |
| Each test logged with its conditions | `run_folder.py` | 005 | `test_run_folder.py` | `run.json`: settings, rig, limits, version, commit |
| FFTs | `back_emf.fundamental()`, `cogging.order_amplitudes()`, `cradle_resonance.py` | 007, 008, 022 | Their unit and SIL tests | As above |
| Each parameter with its uncertainty | `intervals.py`, `rounding.py`, `datasheet.py` | 009, 019 | `test_intervals.py`, `test_datasheet.py`, `test_datasheet_sil.py` | `datasheet.md`; `uncertainty.md` says what each interval holds |

Every goal has code, a decision, tests and a sample run. `scripts/run_every_test.py` now makes the sample runs and their datasheet in one command, so the baseline above and the report's numbers can be made again.

### COM-3: the course's conditions

- Every change since the repository was made went through a pull request: `main` holds 48 commits, GitHub's initial commit and squash merges #1 to #47, numbered without a gap.
- Every version on `main` has its tag at the commit that set it, v0.1.0 (lightweight) to v0.17.0. v0.17.1 and v0.18.0 still need theirs.
- Both CI checks are required by the ruleset on `main` (decision 003). On Dec 7, GitHub stopped starting pull-request workflows for about an hour; the checks ran once it recovered, and nothing merged without them.

### COM-4: deliverables for Dec 20

| Deliverable | Owner | When |
| --- | --- | --- |
| The report, about 10 pages | Ress | From Dec 9 |
| `docs/sprints.md` | Done in PR 3 | Dec 7 |
| Screenshots or a recording of the window | Ress, on Windows | Before the report's draft |
| Tags v0.17.1 and v0.18.0 | Ress | Now |
| v1.0.0, with release notes | Ress tags; Claude drafts the notes | Dec 20 |

### DOC-3 and DOC-5: form, AI usage and releases

- Every file in the repository carries an AI usage line, except `py.typed`, which must stay empty. Two early decisions word theirs differently, and accurately, so they stay as written. No file names the startup.
- `sim.py`'s line said "Claude (Anthropic)"; it now matches the other code files.
- Releases: see COM-3. A changelog file isn't needed: each release's pull request and GitHub release say what changed.

### DOC-4: sprints

`docs/sprints.md` compares the plan of Nov 11 with the merge dates: Sprint 0 started 14 days late, the four planned procedures were in by Dec 4 as the plan required, and the documents were merged 8 days early.

### DAT-3: the datasheet from run folders alone

The 18 run folders were copied to an empty folder and the datasheet written there by `motorbench-datasheet` in a new process. It is identical to the one written in the same process as the runs, apart from the time it was made.

### UNC-1 and UNC-2: what each interval holds

`uncertainty.md` gives each result's Type A part with its degrees of freedom, its Type B part, and what it leaves out. A Monte Carlo check agrees with the datasheet's propagated intervals for Km within 0.3%, and shows that |E_n| > 1 flags 4.9 to 5.0% of agreeing pairs, as a 95% criterion should. BWPI, UBUL and the efficiency map have no interval (F24).

### RT-8: sample rates

`timing.md` gives each test's rate against the highest frequency it measures. All are enough on the simulator. On the rig, the back-EMF THD needs the AD3 at 4 kHz or more at 200 rpm (F3), the drives' CAN messages must be set to 1 ms for the 1 ms tests, and the hub must filter the load cells below 500 Hz (F25).

### SAF-1: failure modes

`failure-modes.md` lists 16 failures, each with its detection, its reaction and the test that shows it; a documentation test fails if a named test disappears. Four more wait for the rig: the cradle's overload, the interlocks, a silent stream and the heartbeat (F8, SAF-2 to SAF-4, RT-10).

### TST-1: tests by level

| Level | Test functions | What they check |
| --- | --- | --- |
| Unit | 389 in 28 files | Each module alone, with test doubles |
| Window | 18 in `test_app.py` | The window, on real Qt in CI |
| Documents | 9 in `test_docs.py` | Diagrams, settings, limits, links, the decisions index, the failure-mode table |
| Architecture | 6 in `test_architecture.py` | The dependency rules (DES-1) |
| Scripts | 2 in `test_scripts.py` | The scripts run as documented |
| Software in the loop | 67 in 18 files | Each test's analysis on the simulator against the model |

With parameters, pytest collects about 650. `rounding.py` and `winding.py` have no test file of their own; `test_datasheet.py` and `test_thermal.py` test them.

Branch coverage on Windows CI for v0.18.0 is 98% overall (5,038 statements, 750 branches). Three modules are under 95%:

| Module | Coverage | Lines not run | Plan |
| --- | --- | --- | --- |
| `app.py` | 94% | A refused setting in the form; opening the run's folder; a trial for a test without a live plot; the time plot's edge cases; `main()` | PR 5 tests the refused setting, the folder and the time plot. No test without a live plot sends trial rows yet, so that branch waits for one; `main()` starts Qt's event loop and is run by hand |
| `current_step.py` | 94% | A crossing interpolated, missed, or at the first sample; settling at once, or never; the headline | PR 5 tests each |
| `rig_check.py` | 94% | The checks' plot; the driven check's summary | PR 5 tests both checks' plot, summary and headline |

PR 5 also tests the three motor-file errors `motors.py` didn't reach. Two lines stay uncovered on purpose: guards against a missing device, which `check_rig()` refuses first; they narrow the type for mypy.

### SIM-1: how the simulator integrates

| Part | Method | Step against its time constant |
| --- | --- | --- |
| Shaft | Semi-implicit Euler | – |
| Current loop | Exact first-order response per step | aT = 1 |
| Absorber's current loop | Exact | 3000 rad/s, aT = 3 |
| Speed PI | Backward-Euler integral, integration paused while saturated | ω_c·T = 0.063 |
| Position P | – | 2π·3 /s, aT = 0.019 |
| Thermal | Forward Euler | aT about 2·10⁻⁵, argued in its docstring |
| Shorted dq currents | Exact per step | τ = L/R = 2.1 ms |
| Cradle mode | Exact zero-order hold, through the matrix exponential | – |
| Current probe | Exact within each segment | – |

Each step updates the drives before the shaft, so their coupling lags one step. Against Lecture 20's ω·T of 0.2 to 0.6, every loop here is sampled finely. The open questions are F11 (the hold's phase) and F14 (aliasing).

## Log

- 2026-12-07: baseline; F1 to F11 triaged; COM-2, RES-1 (part), RES-2, RES-3 and SIM-1 done; F12 to F22 found; F3 and F20 fixed.
- 2026-12-07, PR 2: DES-1, SAF-6, GUI-1 and DOC-1 done; F9 fixed; F23 found.
- 2026-12-07, PR 3: COM-1, COM-3, COM-4, DOC-3 to DOC-5, DAT-3, UNC-1, UNC-2, RT-8, SAF-1 and TST-1 (without coverage) done; thermal intervals added to RES-3; F24 to F26 found; F26 fixed.
- 2026-12-07, PR 4: DES-3 and DES-6 done.
- 2026-12-07, PR 5: F15 and F16 decided (decisions 027 and 028); TST-1's coverage gaps closed or justified.
- 2026-12-07, PR 6: F15 fixed (decision 027 built, v0.19.0); RES-3 and the uncertainty table brought to v0.19.0, and RES-3's current-step interval corrected; F27 and F28 found. Windows caught `combined_u95()` truncating 18 degrees of freedom to 17 when rounding left 17.999999999999996; fixed before merge, with a test.
- 2026-12-07, PR 7: F13, F16 and F18 fixed (decision 028 built, v0.20.0); the speed bandwidth's truth in RES-3 corrected to the model's exact −3 dB point.

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
