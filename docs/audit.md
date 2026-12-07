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
| F13 | UNC | S3 | P1 | Open | Loop bandwidths are interpolated linearly between 20 frequencies. On that grid the exact model gives 12.673 Hz, against 12.754 Hz on a fine one: 0.6% low, far outside the reported ±0.0001 Hz, which covers trial-to-trial scatter only |
| F14 | SIM | S3 | P2 | Open | With 1 ms steps, the BotWheel's 270th-order cogging aliases above about 111 rpm (270 × 111/60 Hz = 500 Hz), and sensors are sampled at 1 kHz with no anti-aliasing filter. The cogging test runs at 1 rpm, so no result changes; the driven tests' speed ripple is slightly wrong |
| F15 | COM, RES | S2 | P1 | Open | The rig plan's B2 asks Kt at three lock angles from −10 to 10 A in 2 A steps; the test uses one angle from −5 to 5 A in 1 A steps, and no decision records why. On a real motor, back-EMF harmonics make torque ripple, so Kt at one angle is biased by the ripple there; the simulator has no such ripple, so its tests can't show it. Above 5 A, Kt(i) shows saturation, but needs holds within the 15 A, 3 s peak |
| F16 | COM, SAF | S2 | P1 | Open | The rig plan's C1 and C2 map efficiency at 24 and 36 V; the test runs at whatever the bus is, and the BotWheel's limits (32 to 40 V) would stop a 24 V run. Decide which gives way |
| F17 | COM | S3 | P2 | Open | The rig plan's E1, cart emulation, is not built |
| F18 | RES, DAT | S3 | P1 | Open | With friction, the position loop's bandwidth depends on the sine's amplitude: 4.0 Hz at the default 5°, against 5.0 Hz without friction (a tested behaviour, decision 012). The datasheet row doesn't name the amplitude |
| F19 | RIG, DOC | S3 | P1 | Open | Which way positive turns, seen from the shaft's end, is set when the drive is calibrated and recorded nowhere. The rig checks confirm the sensors agree with each other, not with a stated direction |
| F20 | DOC | S4 | P0 | Fixed (this PR) | Decision 025 gave Lecture 17 the title *Testing*; it is *Software Testing and Test Pipelines* |
| F21 | DOC | S4 | P2 | Open | Citation form: Lee et al. (2023) appears in two forms; Taran et al. (2019) lacks pages; Leitner et al.'s volume and pages were not confirmed (the DOI was). `references.md` gives the checked forms |
| F22 | RES | S4 | P1 | Open | 15 of the 40 source rows in `references.md` were not re-checked in this audit |
| F23 | DES | S3 | P1 | Open | `run_folder.py`, a shared module, imports the calibration test's module for `CradleCalibration` and `CalibratedTorqueSensor`. Move both to a shared module when F1 is fixed, since both concern the cradle; the architecture test allows this one import until then |

## Results by item

### COM-2: the rig plan's tests against what is built

| Rig plan | Status | Where |
| --- | --- | --- |
| A1, cradle calibration | Built | Decision 018 |
| A2, cradle resonance | Built | Decision 022 |
| B1, phase R and L | Built differently: the ODrive's own calibration, not a 4 V step read by the AD3. The step was weighed and set aside | Decision 017 |
| B2, torque constant | Partial: one lock angle, −5 to 5 A | F15 |
| B3, back-EMF | Built | Decision 007 |
| B4, shorted drag | Built | Decision 021 |
| B5, cogging | Built | Decision 008 |
| B6, inertia and friction | Built by Lee et al.'s sines, not the two-slope method | Decision 013 |
| C1 and C2, efficiency and envelope | Built, at one bus voltage | Decision 020, F16 |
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

The simulator's parameters are the truth; each result should come back within its interval. Baseline run, default settings:

| Quantity | Truth | Result | Bias | 95% interval | Bias / interval | SIL tolerance |
| --- | --- | --- | --- | --- | --- | --- |
| Kt (N·m/A) | 0.951 | 0.950898 | −0.011% | ±0.028% | 0.4 | 2% |
| ke_ll (V·s/rad) | 1.09812 | 1.09810 | −0.002% | ±0.011% | 0.2 | 1% |
| THD | 0.04472 | 0.04483 | +0.25% | none | – | ±0.003 |
| R (Ω) | 0.8 | 0.7984 | −0.20% | ±0.54% | 0.4 | 1% |
| L (mH) | 1.7 | 1.6998 | −0.013% | ±1.19% | 0.0 | 2% |
| Cogging amplitude (N·m) | 0.025 | 0.024782 | −0.87% | ±0.23% | **3.8** | 2% |
| Shorted damping (N·m·s/rad) | 0.75367 | 0.75354 | −0.017% | ±0.012% | 1.4 | 0.1% |
| L/R (ms) | 2.125 | 2.1240 | −0.046% | ±0.23% | 0.2 | 1% |
| Inertia (kg·m²) | 0.004 | 0.0039942 | −0.15% | ±0.11% | 1.3 | 0.3% |
| Coulomb friction (N·m) | 0.06 | 0.05990 | −0.17% | ±1.3% | 0.1 | 2% |
| Viscous friction (N·m·s/rad) | 0.0025 | 0.0025108 | +0.43% | ±2.4% | 0.2 | 3% |
| R winding–housing (K/W) | 0.45 | 0.4490 | −0.22% | none | – | 3% |
| R housing–air (K/W) | 1.9 | 1.9008 | +0.04% | none | – | 2% |
| C winding (J/K) | 120 | 119.34 | −0.55% | none | – | 5% |
| C housing (J/K) | 900 | 899.99 | −0.001% | none | – | 3% |
| Speed bandwidth (Hz) | 12.754 | 12.674 | −0.63% | ±0.001% | **845** | 1% |
| Current bandwidth (Hz) | 159.15 | 159.29 | +0.08% | ±0.96% | 0.1 | 1% |
| Torque per amp, current step (N·m/A) | 0.951 | 0.95076 | −0.025% | none | – | 0.2% |
| Cradle resonance gain (N·m/A) | 0.951 | 0.95082 | −0.019% | ±0.028% | 0.7 | 0.1% |

Two results lie well outside their intervals, and both are explained: the cogging amplitude (F12) and the speed loop's bandwidth (F13). The position loop's 4.0 Hz against the frictionless model's 5.0 Hz is friction, as its own test expects (F18). The shorted damping and the inertia sit just outside their intervals, about as often as a 95% interval allows across 19 results. The thermal fit reports no intervals.

### DES-1: dependencies between modules

The architecture test already kept test modules from importing each other. It now also checks that only the window imports Qt or chooses the simulator, that the simulator builds only on the device interfaces and `procedure.py`, and that no shared module imports a test's module. One exception remains: F23.

### SAF-6: STOP in every test

A unit test now starts each of the 18 tests on a bench in its own setup, presses STOP 0.3 s in, and checks three things: every drive is disabled when `stop()` returns, the run ends as stopped, and its folder says so. All 18 tests pass, in 7 s together.

### GUI-1: choosing a test

The tests are grouped under a heading for each setup, in rig-day order (decision 026, F9). Unit tests hold the rules: every test is grouped once, each group after the first is one setup, the rig checks come first, and the calibration comes before the tests that use it. The window still opens on the torque constant.

### DOC-1: the decisions index

`docs/decisions/README.md` lists every decision with its date and how many dated notes it has; a documentation test fails if a new record is left out.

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

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
