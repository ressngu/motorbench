# Audit

A full audit of motorbench before v1.0.0 and before the rig is built: is it complete against the rig plan, designed so it is easy to change, accurate to its sources, ready for other motors and for the hardware, and does it meet the course's goals. The audit plan lists every item; this page holds the baseline, the findings and each item's result. Findings are kept here, open or closed, so the report can cite them. A second audit after v1.0.0, the post-release audit, continued the same scales and format: its findings F49 to F95 were fixed in v1.1.0 (PRs 21 to 33), and F96 records what its last documentation pass missed (PR 34).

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
| F1 | DAT, RIG | S2 | P1 | Fixed (PR 11): a calibration belongs to the rig file's cradle setup, arm and load cells, and applies within its recalibration interval (decision 031) | `run_folder.py` keys a cradle calibration by motor (`SAME_CRADLE = ("type", "motor")`), not by the cradle's setup. A new motor on the same cradle finds no calibration; a re-mounted cradle keeps an old one |
| F2 | MOT | S2 | P1 | Fixed (PR 10): the pole pairs are in the form and start from the motor file, as in the torque-constant and shorted-drag tests (decision 030) | The back-EMF test's `pole_pairs: int = 15` is a setting the window does not show, so another motor's Kt and THD would be computed with the BotWheel's 15 |
| F3 | RES, RT | S2 | P0 | Fixed (this PR) | The THD meant to count to the 40th harmonic but stopped silently at the spectrum's last bin: the 10th at 200 rpm with 1 kHz samples, which sits on the Nyquist frequency itself. It now counts only harmonics below Nyquist, averages only trials that count the same harmonics, and the datasheet names the highest one counted (decision 007, note of 2026-12-07). The simulated THD moves from 0.04483 to 0.04478, against the model's 0.04472 |
| F4 | RT | S2 | P1 | Fixed (PR 9): every periodic loop waits on a ticker, which wakes at absolute times; `WallClock` is the rig's clock (decision 029) | `Clock.wait` is relative, so on hardware each wait adds the loop's own time and the period drifts (Lecture 21, slides 5 and 8: wait until absolute times). Only `SimClock` exists |
| F5 | RT, PER | S2 | P1 | Fixed (PR 9): a writer thread writes the run folder, 50 rows at a time, with Python's switch interval at 0.1 ms during runs. The tests emit between loops, so writes had landed between them, not inside: the longest, 0.32 s, left the drives unchecked for most of the safety layer's 0.5 s. Measured 1 ms ticks: as on time as with nothing written (decision 029) | `RunFolder._append` writes and flushes on every event, in the test's thread. On the rig, disk latency lands inside the loop (Lecture 21: log through a buffer to a low-priority writer) |
| F6 | DAT | S3 | P1 | Fixed (PR 11): `run.json` says its format, 2, and a reader refuses a newer one (decision 031) | `run.json` has no format version, so a later reader cannot tell old folders from new |
| F7 | MOT, RIG | S2 | P1 | Fixed (PR 10): Kt, Kv, R and L state their convention from a fixed list and are converted when read; a `[motor]` table gives the encoder's counts, the gear ratio (1 only) and the thermistor (decision 030) | Motor files state their conventions in free text and have no entries for a gear ratio, encoder counts or the thermistor |
| F8 | SAF, RIG | S2 | P1 | Fixed (PRs 11 and 12): the cradle stops a run at 90% of its load cells' full scale (decision 031), and each test checks the E-stop, guard and shaft lock before it starts (decision 032) | No check stops a run when the cradle nears its load cells' range (90% of full scale), and no interlock input exists |
| F9 | GUI | S3 | P0 | Fixed (PR 2) | All 18 tests sat in one drop-down, in no order the operator follows. Now grouped under a heading for each setup, in rig-day order (decision 026) |
| F10 | SIM, MOT | S3 | P2 | Open | The simulator models the BotWheel only and refuses another motor's file (decision 024), so a new motor cannot be rehearsed before it is on the rig |
| F11 | RT, RES | S2 | P1 | Checked (PR 8): the hold is inside the simulated loop, as the drive's own period is on the rig, so the margins rightly include it. A delay outside the loop would not be: 2 ms of it would take the speed loop's phase margin from 75.5° to 70.1° and add a false 20 dB gain margin. Each loop test now has a "Delay outside the loop" setting that takes such a delay out before the margins; 0 ms on the simulator, measured on the rig | The loop tests' phase includes the simulator's 1 ms hold, half a step of delay (Lecture 20: ZOH adds T/2) |
| F12 | RES, UNC | S3 | P1 | Fixed (PR 8): the test records the shaft's speed ripple at the dominant order, and the datasheet adds b times it back: 0.025001 ± 0.000057 N·m against the model's 0.025. The bins' share is 0.07 to 0.09%, not 0.2%, because the uneven speed crowds each bin's samples to its slower side (decision 008, note of 2026-12-08) | The cogging amplitude reads 0.9% low, 3.8 times its interval. Decision 008 explains why: 0.2% comes from the angle bins, and the rest is viscous drag on the speed ripple that cogging itself causes (with no viscous friction the test reads 0.024994 against 0.025 N·m). The rig will see the same bias, yet neither the interval nor the datasheet carries it. Correct for it from the encoder's speed and b, or report it as a bias |
| F13 | UNC | S3 | P1 | Fixed (PR 7): the bandwidth is read from a cubic spline through the gain in dB against log frequency; on the simulator it now reads 12.7538 Hz against the model's 12.7526 Hz | Loop bandwidths are interpolated linearly between 20 frequencies. On that grid the exact model gives 12.673 Hz, against 12.754 Hz on a fine one: 0.6% low, far outside the reported ±0.0001 Hz, which covers trial-to-trial scatter only |
| F14 | SIM | S3 | P2 | Deferred past v1.1.0 (`decisions.md` 5): it affects only the simulator, never the rig, and the defaults' speeds put the aliased cogging at 10 Hz or more, which averages out over each record of 1 s or longer | With 1 ms steps, the BotWheel's 270th-order cogging aliases above about 111 rpm (270 × 111/60 Hz = 500 Hz), and sensors are sampled at 1 kHz with no anti-aliasing filter. The cogging test runs at 1 rpm, so no result changes; the driven tests' speed ripple is slightly wrong |
| F15 | COM, RES | S2 | P1 | Fixed (PR 6): decision 027 built; Kt at three lock angles with the ripple fitted out, and the current step's torque per amp at each level with its ratio to the smallest | The rig plan's B2 asks Kt at three lock angles from −10 to 10 A in 2 A steps; the test uses one angle from −5 to 5 A in 1 A steps, and no decision records why. On a real motor, back-EMF harmonics make torque ripple, so Kt at one angle is biased by the ripple there; the simulator has no such ripple, so its tests cannot show it. Above 5 A, Kt(i) shows saturation, but needs holds within the 15 A, 3 s peak |
| F16 | COM, SAF | S2 | P1 | Fixed (PR 7): decision 028 built; the map records its bus voltage and every row that rests on it names it. The bus window moves to the rig file with RIG-1 | The rig plan's C1 and C2 map efficiency at 24 and 36 V; the test runs at whatever the bus is, and the BotWheel's limits (32 to 40 V) would stop a 24 V run. Decide which gives way |
| F17 | COM | S3 | P2 | Open | The rig plan's E1, cart emulation, is not built |
| F18 | RES, DAT | S3 | P1 | Fixed (PR 7): each loop row on the datasheet names its sine amplitude, step size or load, such as "±5° sines" | With friction, the position loop's bandwidth depends on the sine's amplitude: 4.0 Hz at the default 5°, against 5.0 Hz without friction (a tested behaviour, decision 012). The datasheet row does not name the amplitude |
| F19 | RIG, DOC | S3 | P1 | Fixed (PR 15): the rig file's `positive` records it, every run names it and the datasheet states it; set on rig day (`hardware-phase.md`) | Which way positive turns, seen from the shaft's end, is set when the drive is calibrated and recorded nowhere. The rig checks confirm the sensors agree with each other, not with a stated direction |
| F20 | DOC | S4 | P0 | Fixed (this PR) | Decision 025 gave Lecture 17 the title *Testing*; it is *Software Testing and Test Pipelines* |
| F21 | DOC | S4 | P2 | Fixed (PR 14): Taran et al.'s and Leitner et al.'s volumes and pages confirmed; `references.md` gives every entry in the form to cite | Citation form: Lee et al. (2023) appears in two forms; Taran et al. (2019) lacks pages; Leitner et al.'s volume and pages were not confirmed (the DOI was). `references.md` gives the checked forms |
| F22 | RES | S4 | P1 | Fixed (PR 8): all 15 reached on 2026-12-08; 11 checked, and 4 found as cited (Armstrong-Hélouvry et al., Pintelon and Schoukens, Yokogawa's notes, IEEE 1812, which is paywalled). Pintelon and Schoukens's Sec. 5.2.2 could not be confirmed, so decision 012's note points to their Chapter 5 | 15 of the 40 source rows in `references.md` were not re-checked in this audit |
| F23 | DES | S3 | P1 | Fixed (PR 11): `cradle.py` holds the calibration's classes, and the architecture test no longer allows the import | `run_folder.py`, a shared module, imports the calibration test's module for `CradleCalibration` and `CalibratedTorqueSensor`. Move both to a shared module when F1 is fixed, since both concern the cradle; the architecture test allows this one import until then |
| F24 | UNC | S3 | P1 | Fixed (PR 27): each map point's efficiency, the peak efficiency, the nominal speed and its torque carry 95% intervals from five sub-window means of each hold (GUM 4.2.7; Flyvbjerg and Petersen 1989), the nominal point adding its linear interpolation's error (GUM 4.3.7); the datasheet propagates J, τ_k, b, Kt, the nominal speed and each bandwidth into the ideal bandwidth, BWPI and UBUL (GUM 5.1.3, Note 2; decision 020, note of 2026-12-12) | The efficiency map's points, nominal speed and peak efficiency carry no interval, nor do BWPI and UBUL, which use the nominal speed. BWPI moves 1% for each 1% of nominal speed (`uncertainty.md`) |
| F25 | RIG, RT | S3 | P1 | Open | The cradle resonance test samples at 1 kHz with no anti-aliasing filter; a cradle mode above 500 Hz would alias into the band it reads. The hub's load-cell ADC must low-pass below 500 Hz, or the hub must sample faster (`timing.md`) |
| F26 | DOC | S4 | P0 | Fixed (PR 3) | `conventions.md` called the positive-direction finding F27; it is F19 |
| F27 | RIG, GUI | S3 | P1 | Fixed (PR 26): `_PromptingOperator` polls `SafeDrive.read_state()` at about 10 Hz while waiting on Continue only when `rig_info.get("type") != "simulator"`, updating `latest_reading()` and the Angle tile live on hardware without importing `sim` or shifting simulator RNG | While a test waits for the operator, the window shows the last reading the test took. To relock the rotor at an angle (decision 027) on the rig, the Angle reading should follow the rotor: the worker could read the drive while it waits. On the simulator the angle changes only on Continue, and extra readings would shift the noise sequence, so this waits for the rig |
| F29 | UNC, MOT | S2 | P1 | Fixed (PR 10): the window starts the setting from the latest torque-constant run on this bench and motor, and the datasheet names it beside the measured Kt (decision 030) | The inertia and friction test turns current into torque with a Kt setting, the published 0.951 N·m/A by default, and the datasheet neither names it nor carries its error. J, both frictions, BWPI and the cogging's drag correction all scale with it, so on the rig a setting 1% off puts each 1% off. The simulator's Kt is 0.951, so no simulated result moves. Fill the setting from the torque-constant run and name it on the datasheet; with F2, the window should take motor values from the motor file and earlier runs |
| F30 | UNC, RIG | S3 | P1 | Fixed (PR 23): `CradleCalibration` carries the rig file's optional quantization step δ (`CradleSetup.resolution_nm`, defaulting to 0.0 for older runs and the simulator), and `datasheet.with_cradle()` adds its k = 2 expanded half-width δ / √3 (from u_q = δ / (2√3), GUM Sec. 4.3.7) in quadrature to `cogging_amplitude_nm` (propagating into `cogging_less_drag`). Calibration's fluctuation-based r is excluded so white noise already in `dominant_ci95_nm` is not double-counted (decision 019, note of 2026-12-12); on `SimBench` δ is 0.0 so no simulated cogging interval moves | The cogging amplitude's interval adds the cradle's W as a share of the reading, but W was found from 1.5 to 7.4 N·m. At the BotWheel's 25 mN·m the cradle's resolution in N·m matters, not its sensitivity, and the interval does not hold it. On rig day, compare the calibration's measured resolution r with the cogging amplitude, and use the smaller load-cell pair if r is not well below it (decision 008) |
| F31 | DOC | S4 | P0 | Fixed (PR 9) | The decisions index's count of dated notes had fallen behind for seven records (001, 004, 005, 008, 009, 011, 012, and 027 and 028 showed none). A documentation test now counts them |
| F32 | RIG, SAF | S2 | P1 | Documented (PR 11) | The current step's 15 A top step, 14 N·m on the BotWheel, is more than the rig plan's ±10 N·m at the 50 mm arm. On the rig, run it with the cells at 150 mm or a lower top current; on the 50 mm arm the overload guard stops it (decision 031) |
| F28 | UNC, RIG | S4 | P2 | Open | The drive's angle reading, 3200 counts a turn on the simulated BotWheel, is most of Kt's interval: ±0.00080 N·m/A, where the slopes alone give ±0.00012. A finer angle reading in the locked setup, such as the rig's 14-bit shaft encoder (decision 008), would cut that part about fivefold |
| F33 | PER | S4 | P2 | Accepted: the price of decision 029's ticks (PER-1) | Since v0.21.0 the speed loop does 3.5% more work on the simulator, counted in instructions: 2.6% from PR 9, mostly in the ticker that times each 1 ms tick, and 0.9% from PRs 10 to 12. The writer thread also switches threads about 5,000 times in a speed-loop run. Wall times on the cloud machine scatter by up to 15% from run to run, so decision 029's 33.6 s before and 34.5 s after could not show it |
| F34 | RT, RIG | S2 | P1 | Documented: decide with the absorber's drive, before the rig in January; the options are in `timing.md` (Bus load) and `hardware-phase.md` | Decision 014 commands and reads the absorber every 1 ms, but the rig plan's absorber drive talks Modbus RTU, whose guide asks for 1.75 ms of silence after every frame above 19,200 baud: a command and a reading take more than 3.5 ms. The loaded loop tests and the disturbance test cannot keep their 1 ms period on that link |
| F35 | PER | S3 | P2 | Open | Each drive reading is kept as a Python object of about 0.32 kB until the analysis. At the defaults the longest test peaks at 529 MB, but the settings allow a loaded speed loop of 112 minutes, which would need about 4.5 GB. Readings kept in arrays, seven floats in 56 bytes, would need about a sixth; until then, a run at long settings needs a computer with the memory to spare (PER-2) |
| F36 | GUI | S4 | P2 | Fixed (PR 32): the status line's error text takes a light red, 6.2:1, on a window whose red would fall below 4.5:1 (WCAG 2.2, 1.4.3) | Red error text has 5.6:1 contrast on white and 4.9:1 on Windows' light grey, above the 4.5:1 WCAG 2.2 asks of text (1.4.3), but about 3:1 on a dark theme's grey. No one red passes on both, so the window would have to pick it from its palette (GUI-4) |
| F37 | GUI | S3 | P0 | Fixed (PR 17): a Setup drop-down, numbered in rig-day order with a line on how to set the rig up, then a Test drop-down of that setup's tests (decision 033) | Found in the walk-through on Windows: the grey setup headings in the test drop-down read as items to click, not as dividers |
| F38 | GUI | S4 | P0 | Fixed (PR 17): the box is greyed and says where the result goes | The rig checks and the cradle resonance have no trials, so their "Each trial" plot stayed empty with no reason given |
| F39 | DOC, GUI | S3 | P0 | Fixed (PR 17): "?" opens a guide at the chosen test, from `guide.md`, with what the test shows about the motor, how it runs, what it sends on the rig, the simulator's result and its sources; a test checks every page and citation | The window gave one line of method per test; why a test is run, what it shows about the motor and where its method comes from were only in the manual and the decisions |
| F40 | GUI, DOC | S3 | P0 | Fixed (PR 17): "Signals…" shows every device, where it is on the rig, its link, and the last command and reading that reached it, with counts (decision 033) | Nothing in the window showed what the program sends each device, or how the simulated devices map to the rig's, which is why the program was built before the rig |
| F41 | DOC, GUI | S3 | P0 | Fixed (PR 18): the guide, the Signals view, the window's labels and tooltips, the setup notes and the status messages rewritten in a formal register, in complete sentences, without the second person or contractions; a test checks the guide (decision 034) | Found in the review of v0.30.0: fragments such as "Every device a test can talk to." and phrasing such as "the relocks to you" |
| F42 | DOC | S4 | P0 | Fixed (PR 18): the guide is shown as HTML with subscripts, links to each source's DOI and to each decision on GitHub, and on every test's page a figure from the simulated run (decision 034) | Constants appeared as Kt and ke, the sources and decisions were named but not linked, and no page had a figure |
| F43 | GUI | S3 | P0 | Fixed (PR 18): a diagram of the computer, the boards and their links, with each device's last command and reading, arrows highlighted while messages pass and unused boards dashed (decision 034) | The Signals table was seven columns of text that showed neither how the rig is connected nor which devices were active |
| F44 | GUI | S4 | P0 | Fixed (PR 19): the tile shows the angle within its turn, 0 to 360°, with the turn in its name, as a multi-turn encoder reports it; the relock step names its angle the same way (decision 004) | Found in the review of v0.31.0: the Angle tile counted across turns, so a spinning test drove it into the tens of thousands of degrees |
| F45 | DOC | S4 | P0 | Fixed (PR 19): every figure at 0.45 of its own size, so text is the same size on every page; captions centred; the rig checks as tables (decision 034) | The guide showed every figure 640 pixels wide, so single-column plots looked larger than the torque constant's, with larger text |
| F46 | RES, DOC | S3 | P0 | Fixed (PR 19): the fitted ripple drawn through the lock angles, later removed (F47); R's and L's 95% intervals; the Nyquist panel filled, its margin to 0.1°; the friction legend clear of the points; the resonance's band and coherence limit named; the lowest stiffness marked; the efficiency map drawn on its measured grid (decision 034) | Each plot checked against its source's presentation and its own fit: the Kt panel had no fitted ripple, R and L showed no interval, the Nyquist panel was smaller than the others, a legend covered a point, and the efficiency map's triangulation made a false notch near the envelope |
| F47 | RES, DOC | S3 | P0 | Fixed (PR 20): the curve removed; the panel shows each angle's Kt and the Kt reported, each with its interval, and decision 027's note says what three angles can and cannot show | Found in the review of v0.32.0: PR 19 drew Kt₀ + a cos 6θ + b sin 6θ through the three lock angles' Kt. Three terms pass through any three points, so the curve showed the model rather than a test of it, and made the reported Kt, nearly the angles' mean, look like the product of a fit the data could check |
| F48 | DOC | S4 | P2 | Fixed (PRs 29 to 31): the wording of decisions 001 to 033 made formal under a dated note, with no decision changed, and every record held to the register by a test (Option A) | Found in the review of v0.32.0: the decision records predate decision 034's formal register (F41), and 33 of the 34 contain contractions, 172 in all, with an informal tone in places. They are to be reviewed against it. The decisions README says that an accepted record is not rewritten, so the review must first settle whether editorial changes that leave every decision as it stands are allowed |
| F49 | DAT, RES, DOC | S3 | P1 | Fixed (PR 27) | `scripts/run_every_test.py` ran the tests in the window's datasheet order, with the cradle calibration 14th, so on an empty folder four of the six calibrated-cradle tests ran uncorrected and two corrected, and a second run into the same folder changed their intervals; it now runs in the commissioning order of `TEST_GROUPS` (decisions 026 and 031), so all six are corrected and a rerun gives the same calibration status |
| F50 | DOC, RIG | S4 | P2 | Fixed (PR 32) | Four values in the guide's locked rig-check table came from calling the check without the safety layer and matched no saved run; they are now the seed-1 run's, and a test checks them against `tests/data/runs-0.25.0` |
| F51 | DOC | S4 | P2 | Fixed (PR 32) | The manual quoted a Kt headline from before decision 027, `docs/timing.md` gave the speed loop's bandwidth as 12.7 Hz, and four RES-3 numbers were misrounded; each now matches the runs, and a test checks the manual's headline |
| F52 | RES, RIG, MOT | S2 | P1 | Fixed (PR 25) | `TorqueConstantTest.execute()` used `spacing_deg / 2.0` as the relock tolerance, allowing duplicate or single-count lock angles on some encoder grids, and `without_ripple()` called `pinv(design)` without rank or condition checks and divided by `amplitude` without a zero guard; tightened the relock tolerance to `spacing_deg / 3.0`, added `matrix_rank < 3` and `cond > 1e3` guards in `without_ripple()`, and returned `0.0%` with `NaN` interval when `amplitude <= 1e-12 * abs(kt)` |
| F53 | RES, RIG | S2 | P1 | Fixed (PR 25) | `CoggingTest.execute()` omitted `rig.tare()`, contradicting `guide.md` and `CalibratedTorqueSensor`'s tared-sample contract (decision 019) and biasing calibrated cogging amplitude and drag by up to −2.0% under asymmetric load-cell sensitivities (`S+ != S-`); added `rig.tare()` before enabling the absorber and updated `test_cogging_sil.py`, `guide.md` and `guide_figures/cogging.png` |
| F54 | RES, DES | S2 | P1 | Fixed (PR 25) | `ShortedDragSettings` permitted 1 or 2 speeds (crashing or returning `NaN` intervals), and unconstrained `(damping, tau)` fitting hit a singular Jacobian at `tau -> 0` on upward-curved or low-inductance data, emitting `inf` intervals, JSON `Infinity`, and `E_n = 0.0`; required at least 3 speeds, reparameterized in `tau_sq` first with a 1-parameter linear fallback and `NaN` guards across properties, `summary()`, `datasheet_rows()`, `headline()`, and `plot_drag()` |
| F55 | SAF, MOT | S2 | P1 | Fixed (PR 25) | `BackEmfTest` and `ShortedDragTest` hardcoded BotWheel speed caps and default speeds while the motor drive stayed off, leaving higher-Kt or lower-R motors unprotected against body-diode conduction and shorted-phase overcurrent (and `absorber_safety_limits()` could raise a slower absorber's limit), while `PhaseTest.for_motor()` rejected sub-1 A motors; plumbed optional `MotorValues` (with `min_bus_v`) from `Run.__init__()` into `check_limits()` and `absorber_safety_limits()`, enforced `0.8 * min_bus_v / ke_ll` and conservative R-only `sqrt(3) * I_cont * R / ke_ll` caps in `for_motor()`, `check_limits()`, and `min(limits.max_speed_rad_s, cap)` in `absorber_safety_limits()`, lowered `PhaseSettings.current_a` minimum to 0.1 A, and corrected `MOT-1, MOT-2 and DES-4` below |
| F57 | RES, DOC, SAF | S4 | P2 | Fixed (PR 32) | The cogging spectrum doubled the Nyquist order's amplitude, the torque constant's shortest recording could hold no reading under timing jitter, the back-EMF legend covered points, the guide's back-EMF read the wrong encoder, decision 017's 3 V had no margin, and references.md lacked Odhano et al.; each is corrected, the recording's minimum now 0.2 s |
| F56 | DOC, RIG | S3 | P1 | Fixed (PR 25) | `plot_phase()` hardcoded its copper-coefficient curve starting at 25.0 °C, detaching the line and 95% band from measured points whenever winding temperature started below 25 °C; spanned the curve from `min(temps.min(), 25.0)` through `max(temps.max(), low_c + 1.0, 25.0)` |
| F58 | RES, DES | S2 | P1 | Fixed (PR 24) | `sweep.sine_fit()` returned R² = 1.0 (or cancellation noise) on constant or zero-motion readings, keeping dead frequencies in small-amplitude position sweeps (fabricating 115 to 123 dB gain margins and +38% bandwidth error) and raising `ZeroDivisionError` in `disturbance.stiffness_at()` and `inertia_friction.inertia_at()` or `ValueError` in `math.log10(0)`; added a relative variance guard on `values - mean` returning `(0j, 0.0)` before running `lstsq()`, plus zero-denominator and `log10(0)` guards |
| F59 | RT, RIG, RES | S2 | P1 | Fixed (PR 24) | `loop_response.step_response()` estimated `hold_s` from the first tick interval (`len * (t[1] - t[0])`), crashing 8/10 to 10/10 trials on Windows `WallClock` when first-tick jitter exceeded 1.25 ms; replaced with actual elapsed duration `float(t_s[-1])` |
| F60 | RES, RIG, DES | S2 | P1 | Fixed (PR 24) | `loop_response.margins()` produced `NaN` at `T == 1` and jumped +360° on low-frequency noise near `T = 1` or Type-2 start phases, `plot_loop()` ignored `outside_delay_s` on the Nyquist curve and unwrapped Bode phase across rejected frequencies, and `headline()` reported `"Bandwidth above"` for below-band gain; filtered `closed == 1.0`, anchored crossover phase unwrapping in `(-360°, 0°]`, stored and applied `outside_delay_s` on `LoopResult` and `plot_loop()`, unwrapped kept phases only, and distinguished below-band gain in `headline()` |
| F61 | RES, RIG, RT | S2 | P1 | Fixed (PR 24) | `CurrentStepTest` left only a 5 ms pre-step read margin whose breach let `NaN` `projection` bypass `MIN_PROJECTION` and return `settling_s = 0.0`, sliced drive states and cradle torque against the probe's end time, crashed `plot_steps()` on `NaN` `rise_s`, had no settling-time noise floor (32× error at valid `projection = 0.31`), and biased unsmoothed bandwidth by +49% at 0.2 A; added adaptive 50 ms pre-step read retry, stream-local slicing, `NaN`-safe checks, finite `plot_steps()` limits, `settling_s = NaN` when `5σ >= 2%`, and omitted rise time and bandwidth above 2% raw steady-state probe noise (SNR below 50; decision 023, note of 2026-12-12) |
| F62 | RES, RIG, RT | S2 | P1 | Fixed (PR 24) | `disturbance.stiffness_at()` fitted absorber current against motor timestamps instead of `record.absorber` timestamps (+36° phase bias at 2 ms offset and −7.6% magnitude bias under jitter), and `plot_disturbance()` crashed on log scaling when zero frequencies were kept; fitted absorber current on `record.absorber` timestamps and moved log-scale calls inside `if mean.size:` |
| F63 | UNC, RES, DOC | S3 | P1 | Fixed (PR 24) | `DisturbanceTest` selected the discrete grid frequency from a 27.4%-spaced log grid and formatted zero trial scatter as `2.63665 ± < 0.000005 Hz`, while `docs/uncertainty.md` omitted it; added a local 3-point quadratic fit in `(log f, log |K|)` for interior minima with endpoint fallback omitting the frequency interval (`u95 = None`), documented residual asymmetric-valley interpolation bias in `docs/uncertainty.md`, and recorded a dated note on decision 015 (2026-12-12) |
| F65 | RES, UNC | S2 | P1 | Fixed (PR 23) | `calibration.analyze_side()` inserted raw characteristic spans b′, r, f₀ and f_a into W without distribution divisors (inflating W by 1.5× to 6.6× on a physical cradle with hysteresis, nonlinearity or zero drift) and computed r across load-separated before/after zero readings, double-counting zero drift f₀; corrected to EURAMET cg-14 v2.0 Sec. 5.4 Table 2 and GUM Sec. 4.3.7 divisors with unloaded sub-window mean fluctuation floored by optional `[cradle] resolution_nm` (decision 018, note of 2026-12-12) |
| F66 | RIG, RT | S2 | P1 | Fixed (PR 23) | `LockedRigCheck.execute()` and `DrivenRigCheck.execute()` captured `clock.now_s()` before device reads, producing negative lag failures under real read latency, and `timing_checks()` gave `span_s` zero upper slack above `duration_s`; timestamps now capture immediately after each read and `span_s` allows 0.95 to 1.05 times `duration_s` (decision 025, note of 2026-12-12) |
| F67 | SAF, RIG | S2 | P1 | Fixed (PR 22) | `GuardedTorqueSensor.read_block()` skipped the silence check on empty blocks when `duration_s > 0` and passed non-finite torque samples or timestamps through `>` comparisons, and `CradleCalibration` accepted negative or non-finite `uncertainty_pct` |
| F68 | RT, RES | S2 | P1 | Fixed (PR 23) | `CradleResonanceTest.execute()` restarted `drive()` and `Ticker` 60 times with `read_block()` between chunks (injecting 1.5 to 4.4 ms seams on Windows `WallClock`), `analyze_resonance()` crashed on fewer than 4 coherent bins and ignored `fit.success` and post-refit `seen`, and rigid-cradle `gain_ci95_nm_a` used an ill-conditioned 3-parameter covariance (1.87× inflated); fixed with a single continuous `Ticker`, torque deduplication, uniform 1 ms resampling before Welch, `< 4`-bin and convergence guards, and direct kept-gain CI when no mode is seen |
| F69 | RES, MOT | S2 | P1 | Fixed (PR 25) | `efficiency_map.nominal_point()` accepted unsaturated crossings (−68% false crossing when `top_current_a == continuous_current_a`, −9.1% coarse-grid bias) and carried a `1 / b.iq_a` pole (−48% near zero current), `map_grid()` erased all filled contours whenever any cell had `NaN` efficiency, and `EfficiencyMapTest.for_motor()` left `top_current_a` fixed at 6.0 A; extracted the nominal crossing from at least two voltage-saturated envelope points with bounded backward extrapolation and linear torque interpolation, kept finite speed and torque coordinates with `NaN` percent in `map_grid()`, and scaled `top_current_a` in `for_motor()` (decision 020, note of 2026-12-12) |
| F70 | RES, MOT, RIG | S2 | P1 | Fixed (PR 25) | Unconstrained LM in `fit_thermal()` raised `ZeroDivisionError` or `LinAlgError` on valid 15 A BotWheel runs and faster-heating motors, `ThermalModel.winding_c()` suffered catastrophic cancellation to 0.0 °C at `det(A) == 0`, and negative timestamps read uninitialized memory; wrapped LM-first fitting with bounded TRF fallback in `try/except`, initialized `out` with `self.air_c`, and replaced `inv(A)` with eigen-coordinate `phi1(z) = expm1(z) / z` |
| F64 | DOC, DAT | S4 | P2 | Fixed (PR 32) | The guide said the current loop bounds every faster loop, the current step's plot docstrings said normalized while it plots amperes and its legend could cover falling steps, `load_robustness()` compared position steps of different sizes, and Pintelon and Schoukens Sec. 5.2.2 was marked unconfirmed; each is corrected |
| F71 | DOC, RES | S4 | P2 | Fixed (PR 32) | Decision 028 gave Hsieh et al.'s bus as 22 V (24 and 36 V), the guide said the calibration tares the cradle and left the resonance's tare and enable out, the thermal progress jumped when heating stopped early, the locked rig check kept an unused `end_now_s`, the resonance plot claimed a flat band where it had a lower bound, and the thermal time constants' lack of interval was unstated; each is corrected |
| F72 | SIM | S3 | P2 | Fixed (PR 32) | The simulated speed loop froze its integral whenever its output was outside the current limits, so a set speed beyond the voltage limit latched it there after the set speed came back within reach; an error that pulls the output back inside now integrates (conditional integration, Lecture 20, slide 28) |
| F73 | DAT, RES, UNC | S3 | P1 | Fixed (PR 27) | `datasheet.motor_constant()` gave a negative interval to the Km of a negative Kt, written as "± < 0.0000005", which also hid E_n's disagreement, and divided by a zero Kt or R; `ideal_bandwidth()` and `three_digits()` failed on a zero or negative J or nominal speed or a NaN bandwidth; `intervals.mean_ci()` divided by zero on no values and gave NaN on one; `rounding.with_interval()` wrote "± < 0.5" for an interval of exactly half a digit, "-0.000", and seven digits when a value rounded up to a power of ten, and took a negative interval. Each is guarded, and every default run stays byte-identical |
| F74 | SIM, DOC | S4 | P2 | Fixed (PR 32) | The simulated absorber's inductance was its datasheet's line-to-line 0.43 mH, not the phase's 0.215 mH; `conventions.md` described E_n against published values; RES-3 blamed the thermal fit's bias on 1 ms steps rather than the seed's noise; `uncertainty.md` left two omissions; and the datasheet did not say six digits can leave an interval one; each is corrected |
| F75 | SAF, GUI | S2 | P1 | Fixed (PR 22) | A failing `motor.disable()` aborted `SafetyLatch.trip()` before disabling the absorber, caused `Run.stop()` to skip `clock.request_stop()`, cleared `SafeDrive._enabled` prematurely so later readings went unchecked, and left `RunController.close()` and `MainWindow._stop()` unguarded during shutdown |
| F76 | SAF | S2 | P1 | Fixed (PR 22) | `SafeDrive._check_reading()` tested only `math.isnan` and missed infinite `DriveState` fields, disabled `NaN` readings or clock skew could wipe `_i2t_a2s`, and both `SafeDrive` and `GuardedTorqueSensor` accepted frozen timestamps far ahead of the run's clock |
| F77 | SAF, RIG | S3 | P1 | Fixed (PR 22) | `SafeDrive.measure_phase()` had a narrow lock-release window before entering `MotorDrive.measure_phase()` and left concurrent `disable()` thread-safety undocumented in `interfaces.py` and `docs/hardware-phase.md` (decision 017, note of 2026-12-12) |
| F78 | DAT, DES, RIG | S2 | P1 | Fixed (PR 26) | `Run.execute()` wrote `"outcome": "completed"` before `plot.png` and `summary.json`, `write_json()` truncated files non-atomically, `RunFolder.close()` leaked remaining handles on `OSError`, same-second runs collided with `FileExistsError`, and corrupt JSON bricked `completed_runs()`; wrote `plot.png` and `summary.json` before `"completed"`, made `write_json()` atomic via temp file and `os.replace()` (and guarded `finally:` against masking prior exceptions), closed every handle in `RunFolder.close()`, disambiguated same-second folders with `_2`, `_3`, and skipped corrupt JSON folders in `completed_runs()` |
| F79 | SAF, MOT, GUI | S3 | P1 | Fixed (PR 22) | `SafetyLimits` accepted `continuous_current_a > peak_current_a` and disjoint motor/rig bus-voltage windows (`Run.__init__()` created a folder before failing at `enable()`), and a negative, non-finite, or out-of-range saved `torque_constant` `Kt` broke test selection in `MainWindow` |
| F80 | SAF, DOC, RT | S4 | P2 | Fixed (PR 32) | A locked shaft refused the calibration as a test that turns the shaft, `run-folders.md` called every setting SI, `simulated.toml` said the supply bounds every drive, `Ticker` took a NaN or infinite period, and `measure_timing.py` divided by a zero `--seconds` and turned the collector back on for a caller that had it off; each is corrected and tested |
| F81 | SAF | S1 | P1 | Fixed (PR 22) | Mid-run operator steps that open a safety interlock (`RelockRotor` in `TorqueConstantTest`, S1; `ShortPhases(shorted=True)` in `ShortedDragTest`, S2) re-enabled a drive without re-checking `rig.interlocks` (decisions 027 and 032, notes of 2026-12-12) |
| F82 | GUI, SAF, RIG | S2 | P1 | Fixed (PR 26) | A `NaN` or `±inf` `angle_rad` caused `MainWindow._tick()` to raise `ValueError` or `OverflowError` in `turn_and_angle()` before `_update_controls()`, permanently freezing GUI controls; guarded non-finite angles in `turn_and_angle()`, `controller.readout()`, and `controller.angle_name()`, skipped non-finite points in `TracePoints.add_preview()`, and ran `_update_controls()` in `finally:` inside `_tick()` |
| F83 | MOT, DES, GUI | S2 | P1 | Fixed (PR 26) | `params.for_motor()` rounded `MOTOR_LIMITS` defaults upward past `SafetyLimits`, narrow `Param` bounds rejected valid non-BotWheel motor files, and `format = 3` or out-of-range runs crashed `MainWindow` launch or cleared the form; floored `MOTOR_LIMITS` defaults downward toward zero, widened motor-sourced `Param` bounds (updating `docs/user-manual.md`), and caught `ValueError` in `MainWindow.motor_values()` and `_show_test()` with status-bar reporting and clean fallback |
| F84 | GUI, DES | S2 | P1 | Fixed (PR 26) | Worker `headline()` or `passed()` exceptions killed the worker thread without emitting `Stopped`, `_PromptingOperator` could execute a step after STOP if `answer()` fired, unread queue messages crashed test switches or leaked across runs, and idle ticks plotted stale readings onto cleared plots; moved `headline()` and `passed()` inside `try:`, checked `_stopped()` before and after waiting with `wake()` on STOP, created a fresh queue per run in `RunController.start()`, and added `_active_run` in `MainWindow` |
| F85 | RIG, DES, MOT | S2 | P1 | Software fixed (PR 26); hardware adapters deferred to January | `Bench` lacked `close()`, `MainWindow.motor_values()` constructed a live bench on every dropdown change, `app.main()` hardcoded `SimBench` and `simulated_motor()`, `[absorber]` `kt_nm_a` and `max_load_nm` were hardcoded in `driven.py`, and ODrive CANSimple and AD3 `acqmodeRecord` contracts were undocumented; added `Bench.close()` and teardown in `RunController`, passed static `rig_info` to `MainWindow`, hid simulation speed on non-simulator benches, added `bench_factory` dispatch in `app.main()`, moved `[absorber]` `kt_nm_a` and `max_load_nm` into `rigs.py` and `simulated.toml` (plumbed through `Rig`, `Run`, `driven.py`, `disturbance.py`, and `loop_response.py`, replacing `high=MAX_LOAD_NM` with a 50 N·m form sanity cap so `check_rig()` enforces each rig file's `max_load_nm`), and documented ODrive CANSimple and AD3 `acqmodeRecord` contracts in `interfaces.py` and `docs/hardware-phase.md` |
| F86 | RIG | S3 | P1 | Fixed (PR 23). See F124 for the corrected rate requirement. | `DrivenRigCheck` accepted 1 kHz voltage sampling despite F3 requiring at least 4 kHz on hardware, and `LockedRigCheck` did not verify idle `drive.temp_c` (0 °C when CAN `Get_Temperature` is off); added `min_voltage_rate_hz` (900 Hz default, 3,600 Hz on hardware) to `DrivenCheckSettings` and a 5 to 50 °C `drive_temp_c` check to `LockedRigCheck` (24 total checks across 2 rig checks, keeping 18 tests; loaded check for `ibus_a` and absorber Kt deferred to January with F34; decision 025, note of 2026-12-12) |
| F87 | GUI, MOT, RIG | S4 | P2 | Fixed (PR 32) | The Signals view drew every device of the simulated bench in use, a motor file's misspelt table was ignored, a file that is not UTF-8 raised a bare `UnicodeDecodeError`, a calibration with the shaft's positive direction the other way still applied, and 59.6 s left read as about 60 s; each is corrected and tested |
| F88 | TST, SAF | S3 | P1 | Fixed (PR 22) | `test_stop_disables_the_drives_and_ends_every_test` stopped 7 of 17 drive-using tests during pre-enable waits before any drive enabled, and `guard_closed = False` was untested on `DRIVEN` and `LOADED` procedures |
| F89 | UNC, TST | S3 | P1 | Fixed (PR 28) | Six interval calculations had no test of their size: inflating or shrinking the back-EMF's, the shorted drag's, the cradle resonance's, the thermal continuous current's and the cogging speed ripple's intervals, or the inertia's, passed every test, and the inertia's unit test used one sweep twice; each now has a test that computes the interval by hand or from a known covariance, the calibration's simulated W has an upper bound, and the inertia's sweeps draw their own noise. Only `tests/` changed |
| F90 | RES, MOT, TST | S3 | P1 | Fixed (PR 28) | Halving a line-to-line inductance and taking the outside delay out of the loop twice passed every test, the driven rig check never ran through a run folder, and a mode's headline, the traced current probe, the current block's shape check, `app.main()` on the simulator and with a bad file, and the efficiency map's edge cases had no test; each now has one, with `tests/sil/test_rig_check_sil.py` running both rig checks through `record_run()`. Only `tests/` changed |
| F91 | TST, DOC | S4 | P2 | Fixed (PR 32) | The architecture test missed relative imports, the guide's register test missed most contractions, `failure-modes.md` placed one test in the wrong row, and `phase.py` claimed a positive value is finite; each is corrected, with tests for the first two and for an infinite phase measurement |
| F92 | COM, DOC | S4 | P0 | Fixed (PR 21) | `docs/audit.md` mislabelled `COM-2` `D1` as built `LR-2` instead of built `LR-1` and deferred `LR-2` (decision 023 and `README.md`), `DOC-3` and `DOC-5` used off-scope venture wording contrary to `AGENTS.md` Rule 7, and `.gitignore` omitted `.agents/private/` |
| F93 | DOC, RIG, SAF | S3 | P1 | Fixed (PR 26) | `docs/user-manual.md` named only two of the six `calibrated_cradle` tests, stated that `[supply]` governed every drive rather than the motor drive alone, omitted `rig_check_driven` on `voltage_samples.csv` and `angle_samples.csv`, and lagged `docs/references.md` for Lee et al. (2023) and Taran et al. (2019); corrected all sections and added a check in `test_docs.py` |
| F94 | DAT, DES, TST | S3 | P2 | Fixed (PR 27) | `scripts/kt_demo.py` called `record_run()` without the motor and rig files, so its run recorded neither, ran without the cradle's guard and the rig's interlocks, and ignored a calibration in its folder; it now passes both files and the motor's limits, as `run_every_test.py` does, takes the folder as an argument, and has a test in `test_scripts.py` |
| F95 | DOC | S4 | P2 | Fixed (PR 32) | Stale bookkeeping in `audit.md` (RES-1's row count, RES-5's open F2 and F29, DES-1's F23, COM-3's commits and tags, COM-4's date, TST-1's coverage, F4's lecture), merge dates in `sprints.md` and the log, `references.md`'s missing POSITAL and Arguelles et al. and its Cited-in column, contractions in the top-level documents and docstrings, and the README's one long sentence; each is corrected, and tests hold the documents' register and RES-1's count |
| F96 | DOC | S4 | P0 | Fixed (PR 34) | After v1.1.0, several documents still described the state before it: GUI-4 said the red error text fails on a dark theme, which F36 fixed; SAF-1 counted 24 failure modes, where `failure-modes.md` has had 26 since F75 and F81, and that page said the software checks the switches only at a test's start; DOC-6 dated the report's evidence map to v0.25.0; COM-3 and COM-4 stopped at v1.0.0; `sprints.md` gave the fix package as Dec 12 to 16 without GitHub's numbers and dated Ress's decision to merge it before the report to December 11, where `decisions.md` records it on December 12; the log's v1.1.0 line had no date; the README described the audit as the one before v1.0.0; and `AGENTS.md` and `.agents/rules/project-state.md` described v1.0.0 as current. Each is corrected, and a test holds SAF-1's count to the table |
| F97 | SAF, RIG, RT | S1 | P1 | Fixed (PR 35) | STOP could return after preflight and before the drive started measuring. The adapter now issues the start under the latch lock and waits outside it. `test_stop_before_phase_start_blocks_energizing` places STOP in that gap. The F77 test still covers STOP during calibration. |
| F98 | SAF, RIG | S1 | P1 | Fixed (PR 35) | Shorted drag completed from 115 °C despite the 100 °C limit. While the absorber runs, the passive motor's readings now undergo timestamp, finite-value, temperature, speed and bus checks. `test_hot_shorted_motor_stops_the_absorber` checks shutdown and the recorded stop. `test_passive_motor_limits_apply_only_while_absorber_runs` covers stale and invalid readings and idle display. |
| F99 | SAF, RIG, RT | S2 | P1 | Fixed (PR 36) | A brief overload or silence could escape detection until a trial ended. The run clock now checks overlapping raw cradle history during waits. `test_cradle_fault_during_settling_stops_within_two_ticks` bounds the delay for both faults. |
| F103 | SAF, RT, RIG | S2 | P1 | Fixed (PR 36) | Sensor reads extended a 250 ms step to 280 ms. The drive now commands zero before readback and the analysis selects samples by timestamp. `test_step_ends_before_slow_sensor_reads` checks both records and the command duration. |
| F100 | SAF, MOT | S3 | P2 | Fixed (PR 37) | The shorted-current bound used warm resistance. The cap now uses 5 °C and reserves 10% for overshoot. The F55 motor-specific test checks three temperatures. The 50 rpm sweep gives less curvature than the former 60 rpm sweep and a wider L/R interval. |
| F101 | UNC, RES | S3 | P2 | Fixed (PR 37) | The ripple interval omitted the denominator. Both slope and angle terms use the ratio derivative. The ripple interval test checks unequal uncertainties by finite differences. |
| F102 | RES, TST | S3 | P2 | Fixed (PR 37) | The gain margin was lost without an earlier unity crossing. The searches now run independently, and of several −180° crossings the gain margin is read at the one whose gain is nearest unity, so noise near T = 1 cannot set it. The tests cover gains 0.5 and 10 and a noisy Type-2 speed loop. |
| F104 | DES, SIM | S3 | P2 | Fixed (PR 37) | A trial could exceed the cradle buffer after enabling. The rig check now compares all three durations with sensor history. The trial length test checks either side of 60 s and equality. |
| F105 | GUI | S3 | P1 | Fixed (PR 38) | Old readings and results appeared current. The last-readings test checks the idle heading, the last run link, the cleared status and progress on selection and blank readings on restart. |
| F106 | GUI, SAF | S3 | P1 | Fixed (PR 38) | The guide and Signals could cover STOP. Both open beside the window or shrink on the right. The dialog test checks their frames against Start, Continue and STOP. |
| F107 | GUI | S4 | P2 | Fixed (PR 38) | A linear range carried into a logarithmic plot. The frequency plot test checks both changes of scale, the initial frequency band and labels at 1, 2 and 5 per decade. |
| F108 | GUI, MOT | S3 | P1 | Fixed (PR 38) | The form offered settings above equipment limits. The form test checks the boxes, labels and reasons for the 5 A phase and 2.39 N·m load limits. Start still checks the settings. |
| F109 | GUI | S4 | P2 | Fixed (PR 38) | The window opened on the torque constant. The opening selection test checks the first setup and its locked rig check. |
| F110 | DOC, TST | S4 | P2 | Fixed (PR 40) | TST-1 gave 641 unit tests after PR 37 added one; its total, 791, was right. The row reads 642, and a documentation test now holds every row of TST-1, and its total, to the test files. |
| F111 | DOC, COM | S4 | P2 | Documented (PR 40) | The squash commits of #67 to #72 end "drafted with Claude", because the merge script of v1.1.0 gave every pull request one AI usage line; their pull requests and files name Gemini 4 Neon in Antigravity, which drafted them. Published commits are not rewritten (`AGENTS.md`, Rule 3), so the README's AI usage section gives each release's tools. The landing script of v1.2.0 takes each pull request's own line, and Rule 6 now asks for it. |
| F112 | MOT | S3 | P2 | Fixed (PR 41) | F100 applied the BotWheel command and trip to every winding. A motor with twice the phase resistance now admits 60 rpm in the form and at Start, with its own cold trip. The BotWheel retains 50 and 55 rpm (decision 021). |
| F113 | MOT, SAF | S2 | P0 | Fixed (PR 47) | Without a motor file, a 2.5 A continuous limit reduced the shorted-drag command but left the absorber trip at 55 rpm. It is now 27.79 rpm. A 10 A limit cannot raise the fallback winding above 5 A (decision 021, test_shorted_drag.py). |
| F114 | DAT, GUI | S1 | P0 | Fixed (PR 47) | BW-01 and bw-01 produced one Windows file. The second sheet replaced the first. The writer and selectors now reject conflicting spellings and preserve both archives (decision 035). |
| F115 | DAT, MOT | S1 | P0 | Fixed (PR 47) | A stopped attempt with a motor digest excluded an older unassigned result from the sheet but left its Kt available to a new run. Both lookups now inspect all attempts before using legacy data (run_folder.archive_digest). |
| F116 | DAT, GUI | S3 | P0 | Fixed (PR 47) | In the same second, suffix _9 sorted after _10. The sheet also took the label from the first procedure in registry order. SavedRun.order uses the numeric suffix and the sheet uses the latest selected label. |
| F117 | DAT | S3 | P0 | Fixed (PR 47) | A completed torque summary of {} raised KeyError during export. A local date in year 1 raised OSError on Windows during sorting. The archive reader checks dates and unit fields, and the sheet reports missing required values before writing. |
| F118 | DAT | S3 | P0 | Fixed (PR 47) | Abbreviating a revision to 12 characters hid +dirty on both sheets. SavedRun.short_commit preserves the marker. |
| F119 | COM, TST | S3 | P0 | Fixed (PR 47) | With output redirected to a Windows cp1252 pipe, printing Ω in the phase result stopped run_every_test.py before the datasheet. Redirected output now uses UTF-8. |
| F120 | GUI, DAT | S2 | P0 | Fixed (PR 47) | A poll after opening a saved run restored the preceding drive's current and bus voltage. Changing unit retained the previous folder. The window releases the old readings and signal log when the context changes (decision 036). |
| F121 | GUI, DAT | S2 | P0 | Fixed (PR 47) | Reviewing a saved Kt of 0.82 N·m/A replaced the operator's settings and could override the next session's default of 0.951. The form loads the archive before connecting edit signals (decision 036). |
| F122 | GUI | S3 | P0 | Fixed (PR 47) | An unsupported run format left another unit's completion marks and counts in place. Failed readiness lookups now show question marks (decision 037). |
| F123 | GUI, DAT | S2 | P0 | Fixed (PR 47) | A null clock value raised TypeError on review. A saved failure count of one could appear as eleven passes. The table now requires reproducible verdicts and otherwise shows the raw evidence (decision 038). |
| F124 | RT, RIG, DOC | S2 | P1 | Fixed (PR 47) | A 50 Hz signal sampled at 3,600 and 4,000 Hz yields harmonics only through 35 and 39. At 5,000 Hz it reaches 40. The stream check in F86 cannot certify the 40th harmonic. Decisions 007 and 025 and the timing instructions now distinguish these conditions. |
| F125 | DOC, DES | S4 | P2 | Fixed (PR 47) | Lecture 21 slide 10 gives processor headroom. The CAN planning ceiling is a separate project assumption. The architecture overstated the view's isolation, the timing page missed the 20 kHz current probe and the README stopped at F111 and promised an interval for every row, including descriptive counts. |
| F126 | DOC, COM | S4 | P2 | Documented (audit PR 48) | The v1.3.1 README attributed all design decisions to Ress, although some were delegated to Claude. It also claimed that every file and pull request carried an AI usage line. Of the 93 merged pull requests through v1.3.1, 80 include that line in their descriptions. Pull requests #1–3 and #17–26 omit it. The README now gives examples of the division of work and preserves the attribution correction in F111. |
| F127 | RT, DAT | S1 | P1 | Open, reproduced on v1.3.1 | The torque-constant test rounds the total duration to drive ticks of 0.1 s but requests the unrounded torque block (`torque_constant.py`, lines 385–406). With one trial per current, one lock angle, zero settling and end discard, and 0.24 s recording, the first two trials start at 1.000 s and 1.200 s. Consecutive 240-sample blocks overlap by 40 timestamps. The averaging window retains only 200 samples per trial and excludes the overlap from the second average. At the default 9 s duration, the blocks do not overlap and the average uses all 7,000 expected samples. |
| F128 | DAT, DES | S3 | P1 | Open, static inspection only | `RunFolder` starts a daemon writer before `Run.execute` writes the initial `run.json`. If that write raises an exception, execution may bypass the `finally` block that closes the folder and leave the writer waiting on the queue (`run_folder.py`, lines 132–143, 277–283 and 522–580). This path has not been reproduced. |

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
| D1, current loop (LR-1 / LR-2) | Built differently: LR-1 current steps built on the simulator (its rig half waits for the probe); LR-2 frequency sweep waits for hardware | Decision 023 |
| D2, speed and position loops | Built | Decision 012 |
| D3, disturbance (DL-1) | Built | Decision 015 |
| E1, cart emulation | Not built | F17 |

### RES-1: references

`references.md` lists every source, what it is cited for and whether it was checked. It now holds 46 rows outside the course lectures: Davis et al. (2007) and the Modbus specification were added on 2026-12-09, and Flyvbjerg and Petersen (1989), Odhano et al., Arguelles et al. (2020) and POSITAL on 2026-12-12 (audit F95). Of the 40 rows it held on 2026-12-07 (some group several documents from one maker), 21 were checked on 2026-12-07, 4 were found to exist as cited, and 15 were not reached (F22). On 2026-12-08 the other 15 were reached: 11 checked and 4 found as cited. Every checked source supported the claim it is cited for; three citations were corrected or qualified (F20, F21, and Pintelon and Schoukens's subsection under F22).

### RES-2: conventions

`conventions.md` collects the current, voltage, resistance, sign, unit and uncertainty conventions, each with its decision. No result was found using a different convention from its decision. One gap: the physical positive direction (F19).

### RES-3: each simulated result against the model's truth

The simulator's parameters are the truth; each result should come back within its interval. Default settings, on v0.19.0. Decision 027 gave the simulator its torque ripple, so the tests locked at one angle now have Kt at that angle, 0.98 × 0.951 = 0.93198 N·m/A, as their truth. Its other moves are in its dated note.

| Quantity | Truth | Result | Bias | 95% interval | Bias / interval | SIL tolerance |
| --- | --- | --- | --- | --- | --- | --- |
| Kt, three angles (N·m/A) | 0.951 | 0.951097 | +0.010% | ±0.085% | 0.1 | 2% |
| Torque ripple (% of Kt) | 2 | 2.021 | +1.1% | ±4.2% | 0.3 | Its interval |
| ke_ll (V·s/rad) | 1.09812 | 1.09810 | −0.002% | ±0.011% | 0.2 | 1% |
| THD | 0.04472 | 0.04477 | +0.12% | none | – | ±0.003 |
| R (Ω) | 0.8 | 0.7984 | −0.20% | ±0.54% | 0.4 | 1% |
| L (mH) | 1.7 | 1.6998 | −0.013% | ±1.19% | 0.0 | 2% |
| Cogging amplitude (N·m), PR 25 (F53) | 0.025 | 0.024769 | −0.93% | ±0.25% | **3.7** | 2% |
| Cogging amplitude less the drag on its speed ripple, datasheet (N·m), PR 25 (F53) | 0.025 | 0.024987 | −0.051% | ±0.25% | 0.2 | 1·10⁻³ and within 95% interval |
| Shorted damping (N·m·s/rad) | 0.75367 | 0.75363 | −0.006% | ±0.021% | 0.3 | 0.1% |
| L/R (ms) | 2.125 | 2.1244 | −0.026% | ±0.55% | 0.05 | 1% |
| Inertia (kg·m²) | 0.004 | 0.0039942 | −0.15% | ±0.11% | 1.3 | 0.3% |
| Coulomb friction (N·m) | 0.06 | 0.05989 | −0.18% | ±1.3% | 0.1 | 2% |
| Viscous friction (N·m·s/rad) | 0.0025 | 0.0025110 | +0.44% | ±2.4% | 0.2 | 3% |
| R winding–housing (K/W) | 0.45 | 0.4490 | −0.22% | ±0.16% | 1.3 | 3% |
| R housing–air (K/W) | 1.9 | 1.9008 | +0.04% | ±0.04% | 1.0 | 2% |
| C winding (J/K) | 120 | 119.34 | −0.55% | ±0.36% | 1.5 | 5% |
| C housing (J/K) | 900 | 899.99 | −0.001% | ±0.065% | 0.0 | 3% |
| Speed bandwidth (Hz) | 12.7526 | 12.7538 | +0.010% | ±0.001% | **8.0** | 1% |
| Current bandwidth (Hz) | 159.15 | 159.29 | +0.08% | ±0.96% | 0.1 | 1% |
| Torque per amp, current step, one angle (N·m/A) | 0.93198 | 0.93174 | −0.025% | ±0.063% | 0.4 | 0.2% |
| Torque per amp at 10 A over 5 A | 1 | 1.00095 | +0.095% | ±0.24% | 0.4 | Its interval |
| Torque per amp at 15 A over 5 A | 1 | 1.00083 | +0.083% | ±0.14% | 0.6 | Its interval |
| Cradle resonance gain, one angle (N·m/A) | 0.93198 | 0.93187 | −0.012% | ±0.015% | 0.8 | 0.1% |
Every bias is inside its SIL tolerance. Two results lie well outside their intervals, and both are explained: the cogging amplitude as read (F12, which the datasheet now corrects) and the speed loop's bandwidth. The bandwidth's interval holds only the noiseless simulator's trial-to-trial scatter, ±0.001%, and its +0.010% is what remains of the interpolation's bias once the spline replaced straight lines (F13; −0.63% before). Its truth is now the model's exact −3 dB point, 12.7526 Hz, where the table used to give 12.754 Hz, the first point below −3 dB on a fine grid. The position loop's 4.0 Hz against the frictionless model's 5.0 Hz is friction, as its own test expects (F18). Three more sit just outside, 1.3 to 1.5 times their intervals: the inertia and two of the thermal fit's values. That is more than a 95% interval allows by chance across 22 results. For the inertia, the shaft's 1 ms steps leave it 0.15% low, as decision 013 found. For the thermal fit they do not: without noise, the fit at 1 ms steps comes back within 0.0002% of every value, so the C winding's −0.55% is the seed's thermistor noise, not the step (audit F74). They are far inside the tolerances and matter only on the simulator; they are not chased further. Until PR 6 this table said the current step's torque per amp had no interval; its summary has had one, ±0.063%, since decision 023. The intervals here are each test's own. Since PR 27, `run_every_test.py` runs the cradle's calibration first (F49), so the datasheet adds its W, 0.081%, to every cradle result: Kt ±0.12%, the cogging amplitude ±0.26% as read and after the drag correction, the shorted damping ±0.083%, the cradle resonance's gain and the current step's torque per amp as before.

### RES-5: each test against its sources

Each test's method, read against the sources the audit plan names for it and against its own code. "Checked" sources are marked so in `references.md`.

| Test | Sources | Verified | Left open |
| --- | --- | --- | --- |
| Torque constant | Lee et al. 2019, II-B-1 (checked); decision 027 | 11 levels from −5 to 5 A, 5 trials each in a seeded random order; each hold 9 s, its first and last second dropped; a line per lock angle with its interval and intercept; three angles 20° electrical apart with the ripple fitted out; the cradle's correction and W. Simulated Kt +0.010%, a tenth of its interval | B2's ±10 A, replaced by the current step's ratios (decision 027); F27 and F28 |
| Phase R and L | ODrive's motor calibration (checked); decision 017 | R phase to neutral as the drive gives it (`conventions.md`), referred to 25 °C with copper's 0.0039 /K; 5 trials at 2.5 A, half the continuous current as ODrive advises. Simulated R −0.20%, L −0.013% | The drive's method stays outside the interval |
| Back-EMF | Rallabandi et al. 2017 for IEEE 1812's open-circuit test (checked); Bojoi and Armando (checked); Lee et al. 2023, III-A2 (checked) | The fundamental by FFT over whole electrical periods; Kt = (√3/2)·ke_ll; THD counted only below Nyquist (F3); speed from the encoder. Simulated ke −0.002% | The probe's and the AD3's calibration (COM-5); the pole pairs, a hidden setting until PR 10 (F2) |
| Cogging | Leitner et al. 2020 (checked through Anton Paar's summary); Taran et al. 2019 for IEEE 1812 (exists); Piccoli and Yim 2016 (exists); Magtrol and FUTEK (checked) | 8,192 bins on 16,384 counts, two counts a bin; the two directions averaged for cogging, halved difference for drag; orders kept up to the cradle's band; the drag on the speed ripple added back (F12). Simulated 0.025001 N·m against 0.025, after the correction | The cradle's band from A2 instead of 10 Hz; the cradle's resolution at small torque (F30) |
| Shorted drag | Lee et al. 2023, App. D, Eqs. 103 and 105 (checked; corrected 2026-12-07) | The dq solution with both voltages zero; the temperature correction; the speed cap; Km checked against Kt and R by E_n, which now allows for a shared calibration (UNC-3). Simulated damping +0.003%, L/R +0.17% | – |
| Thermal | Lee et al. 2019, II-C and Table I (checked) | Two nodes fitted to heating and cooling; the continuous current and the 20 s peak from the fit; copper's coefficient. Simulated values within 0.6%, some at 1.3 to 1.5 intervals from the 1 ms steps (RES-3) | The thermistor's accuracy |
| Speed and position loops | Torres et al. 2026, 4.1, 5.1.1 and 5.1.2 (checked); Lee et al. 2019, II-D (checked); Åström and Murray 2008, 5.3 and 9.3 (checked) | Bandwidth from a spline (F13); margins from L = T / (1 − T); rise, overshoot, settling and DSS; the hold's phase (F11); each row names its sine, step or load (F18). Simulated speed bandwidth +0.010% | A delay outside the loop on the rig, to be measured (F11) |
| Inertia and friction | Lee et al. 2019, II-B-2 and III-B-2 (checked) | J from the imaginary part of the impedance over ω; friction from a line through 48 holds; J 0.15% low from the shaft's 1 ms steps (decision 013) | Stribeck friction left out; the Kt setting, its own since PR 10 (F29) |
| Loaded loops and disturbance | Torres et al. 2026, DL-1 to DL-5, Eqs. 7 to 11 (checked); Ellis and Lorenz 1999, Eq. 9 (checked) | LRI, VRI and the lowest dynamic stiffness as defined; the load capped by the absorber | Loads above the absorber's limit (COM-5) |
| Efficiency map | Hsieh et al. 2023, 2.2, Eqs. 2 and 3 (checked) | Motor-and-drive efficiency, labelled so; the bus voltage named on every row that rests on it (decision 028); intervals from sub-window means (F24, PR 27) | The winding's temperature over the map, which moves the envelope |
| Cradle calibration | EURAMET cg-14 v.01, 4.4.1, 4.4.2 and 4.4.6.7 (checked); Weidinger and Foyer 2019 (exists) | Preloads, rising and falling steps, both directions; W's terms, resolution among them | Temperature drift between calibration and use |
| Cradle resonance | Bendat and Piersol 2010, Ch. 6 (checked, contents); Welch 1967 (checked) | H1 and coherence from averaged segments; the flat band read off them | The ripple at the lock angle, on the gain (decision 027) |
| Current step | Torres et al. 2026, 4.2, LR-1 (checked) | Bandwidth as 0.35 / t_r, a first-order rule, stated so; rise time from crossings interpolated between samples; the torque per amp at each level and its ratio to the smallest | The probe's gain and bandwidth (COM-5) |
| Rig checks | Decision 025 | Each band's reason is in the decision. Unit tests inject a fault for each of the 24 checks, and each fault fails its own check and no other (TST-4) | – |

Every row is signed off for what the simulator can show. What is left open is either a finding or waits for the rig.

### DES-1: dependencies between modules

The architecture test already kept test modules from importing each other. It now also checks that only the window imports Qt or chooses the simulator, that the simulator builds only on the device interfaces and `procedure.py`, and that no shared module imports a test's module. One exception remained, F23, fixed in PR 11.

### SAF-6: STOP in every test

A unit test now starts each of the 18 tests on a bench in its own setup, presses STOP 0.3 s in, and checks three things: every drive is disabled when `stop()` returns, the run ends as stopped, and its folder says so. All 18 tests pass, in 7 s together.

### GUI-1: choosing a test

The tests are grouped by setup, in rig-day order (decision 026, F9); since PR 17 the setup is chosen first, then the test (decision 033, F37). Unit tests hold the rules: every test is grouped once, each group after the first is one setup, the rig checks come first, and the calibration comes before the tests that use it. Since PR 38 the window opens on the locked rig check (F109).

### DOC-1: the decisions index

`docs/decisions/README.md` lists every decision with its date and how many dated notes it has; a documentation test fails if a new record is left out. (PR 9: the counts had drifted, F31; a second test now counts each record's notes.)

### DES-3: settings declared once

Every test wrote out the same four members: a constructor taking its settings, the window's form, the test made from the form, and the settings for the run's record, about 17 lines in each of the 17 test classes. `TestWithSettings` in `procedure.py` now holds them, and each test only names the settings of its protocol in `defaults()`. The loop tests' shared base is generic in its settings. The change removes about 270 lines; every run folder, and the settings each `run.json` records, are byte-identical. Two unit tests check the base on a test double.

### DES-6: what each error says

There are 95 `raise` statements. The ones an operator can meet were read against decision 004's rule that bad input is refused with a plain message: settings checks, rig checks, errors that stop a run, the datasheet command and motor files. Thirteen said what was wrong but not what to do, and now say both, such as "Keep every current at or below the current limit, 5 A." and "The drive returned a measurement that is not positive: check the motor's leads, then run the test again." The manual's messages table follows. The rest guard the program's own assumptions, in the simulator, the interfaces and the controller, and are written for a developer.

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

- Every change since the repository was made went through a pull request: at v1.0.0, `main` held 67 commits, GitHub's initial commit and squash merges #1 to #66, numbered without a gap (checked 2026-12-12; audit F95). At v1.1.0, `main` held 80 commits, through squash merge #79, still without a gap (checked 2026-12-13). This page numbers the pull requests it records from PR 1; its PRs 21 to 33 are GitHub's #67 to #79.
- Every version on `main` has its tag at the commit that set it, all 35 from v0.1.0 (lightweight) to v1.0.0, v0.26.0 having been withdrawn (checked 2026-12-12; audit F95), and v1.1.0 at #79's merge commit, 36 in all (checked 2026-12-13).
- Both CI checks are required by the ruleset on `main` (decision 003). On Dec 7, GitHub stopped starting pull-request workflows for about an hour; the checks ran once it recovered, and nothing merged without them.

### COM-4: deliverables for Dec 20

| Deliverable | Owner | When |
| --- | --- | --- |
| The report, about 10 pages | Ress | From Dec 9 |
| `docs/sprints.md` | Done in PR 3 | Dec 7 |
| Screenshots or a recording of the window | Ress, on Windows | Before the report's draft |
| Tags v0.17.1 and v0.18.0 | Ress | Done (checked 2026-12-09) |
| v1.0.0, with release notes | Ress tags; Claude drafts the notes | Done 2026-12-10 |
| v1.1.0, with release notes | Ress runs the merge script, which tags it; Claude drafts the notes | Done 2026-12-13 |

### DOC-3 and DOC-5: form, AI usage and releases

- Python modules and Markdown documents carry AI usage notes. Data files, figures, `uv.lock`, `.python-version` and the empty `py.typed` marker are examples of exceptions to the earlier claim about every file. F126 corrects the account of design decisions and AI attribution. The project scope remains the course project and continued development after graduation.
- `sim.py`'s line said "Claude (Anthropic)"; it now matches the other code files.
- Releases: see COM-3. A changelog file is not needed: each release's pull request and GitHub release say what changed.

### DOC-4: sprints

`docs/sprints.md` compares the plan of Nov 11 with the merge dates: Sprint 0 started 14 days late, the four planned procedures were in by Dec 4 as the plan required, and the documents were merged 8 days early.

### COM-5, RIG-4 and RIG-5: the hardware phase

`hardware-phase.md` lists what is left for the rig, linked from the README: what to decide and buy (F25, F32, F34, the probes' calibrations, absorber module B), the adapters with their interfaces and contract tests (RIG-3), what to do before rig day (RT-5, the rig and motor files), rig day in the window's order (RIG-4), which checks carry over from the simulator and when each passes on the rig (RIG-5), and what waits until after it (LR-2, F10, F17, F27, F28, MOT-3 to MOT-5; F24 was fixed in PR 27).

### GUI-3: messages

Every message the window can show was listed by where it comes from: the form's checks of each setting and of the motor's limits, the run's checks of the rig and its interlocks, the operator's steps, each test's headline, and each reason a run stops. DES-6 had already made the errors raised inside the tests say what to do. The manual's Messages table now has a row for each kind, with what to do.

Since PR 18, the window's labels, notes and tooltips are complete sentences, and the messages that used contractions use full forms (F41). One gap was fixed: a rig check that failed completed like any test, so the status bar showed its failures in the colour of a result. A test now says whether its result passed (`TestProcedure.passed()`, true for a measurement), and the window shows a failed rig check in red, as it shows a stopped run. The plot already marks each failed check. The absorber-limits error now names the rig file's table to fill in.

### DAT-2: the names in run folders

`run-folders.md` lists every key of each test's `summary.json` and every CSV column, with its unit, and says which keys a run may leave out. Two sets of tests hold the code to it: the software-in-the-loop tests check every run they complete, and the unit tests read the 18 runs saved by v0.25.0 (`tests/data/runs-0.25.0`) and check that the datasheet and the calibration and measured-Kt lookups still read them. A renamed key now fails before it breaks the runs already saved.

Writing the list found names whose unit is not in them: the loop tests' `sine_amplitude` and `step_size` (rpm or degrees, by loop), and the torque-constant trials' `angle`, which numbers the lock angles. Renaming them would break the saved runs, so the page states their units instead.

### DAT-3: the datasheet from run folders alone

The 18 run folders were copied to an empty folder and the datasheet written there by `motorbench-datasheet` in a new process. It is identical to the one written in the same process as the runs, apart from the time it was made.

### UNC-1 and UNC-2: what each interval holds

`uncertainty.md` gives each result's Type A part with its degrees of freedom, its Type B part, and what it leaves out. A Monte Carlo check agrees with the datasheet's propagated intervals for Km within 0.3%, and shows that |E_n| > 1 flags 4.9 to 5.0% of agreeing pairs, as a 95% criterion should. Since PR 27 the efficiency map, the nominal speed, BWPI and UBUL carry intervals too (F24), and a Monte Carlo check in `test_intervals.py` agrees with the speed-loop BWPI's propagated interval within 1%.

### UNC-3: correlated inputs

E_n takes its two results as independent. `uncertainty.md` now lists each pair of results that share an input. One pair did: Km from Kt and R, and Km from the shorted drag, both carry the cradle's W when the two runs used one calibration, the first fully and the second at half weight. Counting W in both intervals in quadrature hid real differences: with W = 1% and the simulator's intervals, a Monte Carlo of 2 million pairs that truly agree gave |E_n| > 1 for 0.009% of them, where a 95% criterion should give 5%. E_n now takes the shared part out of the difference's variance (GUM, Sec. 5.2.2, Eq. 13), and the Monte Carlo then gives 5.0%. A unit test shows the same data turn from E_n = 0.72 to 1.17. The cross-checks do the same for any two cradle results under one calibration. The Kt setting in the inertia and friction test is a scale, not an interval, and becomes F29. Decision 009's note of 2026-12-08 records the rule. The simulated datasheet does not move: in the audit's run order the calibration comes after the torque test.

### UNC-4: resolution

Where a reading's resolution could matter, and whether it does:

| Test | Resolution | Effect | In the interval |
| --- | --- | --- | --- |
| Torque constant | The drive's angle, 3200 counts a turn, 0.1125° | Most of Kt's interval: ±0.00080 N·m/A, where the slopes alone give ±0.00012 (F28) | Yes, Type B (decision 027) |
| Every cradle result | The load cells and their converter | The calibration measures the resolution r and puts it in W (EURAMET cg-14; Weidinger and Foyer, Eq. 18) | Yes, through W |
| Cogging | The cradle at 25 mN·m | W, a share found at 1.5 to 7.4 N·m, does not describe the indicator's quantization step | Yes, through the rig file's quantization step δ / √3 (F30) |
| Cogging | The shaft encoder, 16,384 counts, two a bin | 2²⁰ counts move the simulated amplitude by 0.002% | Negligible |
| Cogging | 8,192 angle bins | 0.07 to 0.09% low on the simulator, up to 0.18% at an even speed | No: named in `uncertainty.md` |
| Back-EMF | The AD3, 3.36 mV on ±25 V | 0.015% of the 23 V line peak at 200 rpm and 0.12% of 2.9 V at 25 rpm, per sample; the FFT over thousands of samples averages it | In the fit's scatter |
| Position loops | The drive's angle | At 30 Hz the response spans 1.3 counts and the sine fit's R² falls to 0.90, but the bandwidth (4.0 Hz) and margins (2.8 Hz) are read where it spans 30 counts or more | Negligible where read |
| Disturbance | The drive's angle | A sixth of a count at 100 Hz, so the angle comes from the speed over jω instead (decision 015) | Avoided |
| Current step | The probe's samples | Rise time from crossings interpolated between samples | Negligible |
| Every test | The 1 ms step | A sine's gain and phase come from a fit, not from the step's size; what the step limits is the sampling (RT-8) and any delay outside the loop (F11) | – |

Resolution dominates one result, Kt, and its interval carries it. It is left out of two, both named: the cogging's bins and, on the rig, the cradle at cogging's size (F30).

### MOT-1, MOT-2 and DES-4: what the tests take from the motor

Decision 030. The motor file states each convention and gives what the tests need (MOT-1, F7), and each setting that belongs to the motor names the motor value it starts from (MOT-2, F2, F29). With the BotWheel's file every test's defaults come out as before, which a unit test checks for all 18 tests, and another motor's values fit every form and its own limits. A run whose current or temperature is set above the motor's limit is refused before its folder is made.

The settings the window does not show (DES-4):

| Test | Setting | Whose | Why it is not in the form |
| --- | --- | --- | --- |
| Torque constant | 11 currents, the current limit | The motor's: the continuous current | They follow from the motor file; a form row for each would invite a level above the limit |
| Torque constant, back-EMF, cogging, thermal | Time between drive readings, 0.1 or 0.25 s | The protocol's | Within the safety layer's 0.5 s between drive calls (decision 006) |
| Back-EMF | Speeds, 25 to 200 rpm in 25 rpm steps | The protocol's | The rig plan's B3; because the motor's drive stays off in driven tests, `BackEmfTest` and `ShortedDragTest` enforce motor-specific speed caps from `MotorValues` and bus or current limits in `for_motor()`, `check_limits()`, and `absorber_safety_limits()` (audit F55). Shares of a rated speed wait for a motor file with one |

The back-EMF test's pole pairs, hidden before, are now in its form (F2). MOT-2's speeds as shares of a rated speed stay open: no motor file gives a rated speed yet, and the protocols' speeds suit the absorber.

### DAT-4: provenance

Every `run.json` now names its motor file by name and SHA-256, and the versions of numpy, scipy, matplotlib, PySide6 and pyqtgraph, besides the motorbench version, git commit and Python version it already had. The rig's file and its hash come with RIG-1.

### RIG-1, RIG-2, SAF-2, SAF-5 and DAT-1: the rig file

Decision 031. A rig file names the cradle's arm, load cells and full scale, the supply's bus window and the absorber with its limits; `run.json` records its name, hash and cradle setup (RIG-1). A calibration applies to runs on the same arm and cells, whatever motor is in the cradle, and only within the file's recalibration interval: changing the arm asks for a new one (RIG-2, F1). A zero-drift check before each test is left for the rig, where the tare's offset can be compared with the calibration's. The cradle stops a run at 90% of full scale (SAF-2): a fault-injection test with a 1 N·m full scale stops the torque-constant test at its 1 A level, both drives off. The bus window and the absorber's limits now come from files only (SAF-5). `run.json` has a format number, and a newer one is refused clearly (DAT-1, F6). With the simulated rig file, every test at its defaults completes and its files are byte-identical.

### SAF-3 and SAF-4: interlocks and silent devices

Decision 032. An `Interlocks` device reads the hub's E-stop, guard and shaft lock, and `check_rig()` refuses a start they do not allow, before a folder is made: the E-stop out; a locked test with the lock in; any other with it out, and the guard closed if the shaft turns (SAF-3). Four fault-injection tests show each refusal; the calibration, whose drives stay off, starts with the guard open. A rig file that says the bench has interlocks refuses a rig without them. A drive's reading, or the cradle's newest sample, older than the rig file's 100 ms stops the run (SAF-4); a unit test each. A switch opened mid-run is left to the hub's hardware. Every simulated result is byte-identical.

### RT-1 to RT-4: where the loops run, and how late they wake

Decision 029. The periodic loops stay on the PC, each on a `Ticker` that wakes at absolute times (RT-1, F4), with every command and reading time-stamped as before. `timing.md` gives each job its platform and budget: for the 1 ms loops, 99.99% of ticks within one period and none later than the safety layer's 0.5 s. Each run's `run.json` now gives its ticks' lateness: the maximum, the 99.99th percentile and the count later than a period (RT-2). A writer thread writes the run folder, with Python's switch interval at 0.1 ms while a real-time run lasts (RT-3, F5), and the garbage collector stays on, since turning it off changed nothing measurable (RT-4).

`scripts/measure_timing.py` measured it on the cloud machine: 1 ms ticks for a minute, with a 60,000-row block written every 10 s.

| Writing | 99.99% late | Maximum | Ticks 10 ms late or more | Longest time between ticks |
| --- | --- | --- | --- | --- |
| In the loop's thread, as before | 112.7 ms | 117.7 ms | 435 | 118.6 ms |
| Writer thread, Python's 5 ms switch interval | 46.4 ms | 51.4 ms | 204 | 51.5 ms |
| Writer thread, 0.1 ms switch interval, as built | 2.8 ms | 4.7 ms | 0 | 5.4 ms |

RT-5 is the same script, for ten minutes on the rig's computer with the window open. Every simulated result and file stayed byte-identical. Three long tests, taken in turn three times, averaged 33.6 s before and 34.5 s after, which looked like the cloud machine's scatter; counted in instructions, the speed loop does 2.6% more work (PER-1, F33).

### RT-8: sample rates

`timing.md` gives each test's rate against the highest frequency it measures. All are enough on the simulator. On the rig, the back-EMF THD needs the AD3 above 4 kHz with filtering margin at 200 rpm for harmonic 40 (F3, F124), the drives' CAN messages must be set to 1 ms for the 1 ms tests, and the hub must filter the load cells below 500 Hz (F25).

### SAF-1: failure modes

`failure-modes.md` lists each failure with its detection, its reaction and the test that shows it; a documentation test fails if a named test disappears. It began with 16; the cradle's overload, the interlocks and a silent stream joined them in PRs 11 and 12 (F8, SAF-2 to SAF-4), making 24, and PR 22 added two, a drive whose `disable()` fails during STOP or a trip (F75) and a switch left open after an operator step during a run (F81), making 26. Two are left to the hardware: a guard opened during a run, which the hub's enables stop, and the PC stopping altogether, which the hub's heartbeat and the drive's watchdog catch (`hardware-phase.md`).

### TST-1: tests by level

| Level | Test functions | What they check |
| --- | --- | --- |
| Unit | 653 in 35 files | Each module alone, with test doubles |
| Window | 64 in `test_app.py` | The window, on real Qt in CI |
| Documents | 19 in `test_docs.py` | Diagrams, settings, limits, links, the decisions index, the failure-mode table, audit scope, `COM-2` `D1`, user-manual cradle, supply, CSV, and reference scope, the decision records' and documents' register, the manual's example headline, the references and failure-mode counts, and these counts (F110) |
| Architecture | 8 in `test_architecture.py` | The dependency rules (DES-1); every constant explained (DES-5) |
| Scripts | 10 in `test_scripts.py` | The scripts run as documented, in commissioning order, with their files' provenance |
| Software in the loop | 72 in 19 files | Each test's analysis on the simulator against the model, and both rig checks through a run folder |

Counted on 2026-12-16, after PR 47: 826 test functions; with parameters, pytest collects 1176 (it collected about 650 at v0.18.0). The 18 saved runs that the run-folder tests read (DAT-2) and the rig checks' 23 faults (TST-4) account for most of the growth. `rounding.py` and `winding.py` have no test file of their own; `test_datasheet.py` and `test_thermal.py` test them.

Branch coverage on Windows CI at v1.0.0 was 98.68% (6,413 statements, 1,114 branches), with no module under 95% (audit F95). At v0.18.0 it was 98% overall (5,038 statements, 750 branches), and three modules were under 95%:

| Module | Coverage | Lines not run | Plan |
| --- | --- | --- | --- |
| `app.py` | 94% | A refused setting in the form; opening the run's folder; a trial for a test without a live plot; the time plot's edge cases; `main()` | PR 5 tests the refused setting, the folder and the time plot. No test without a live plot sends trial rows yet, so that branch waits for one; `main()` starts Qt's event loop and is run by hand |
| `current_step.py` | 94% | A crossing interpolated, missed, or at the first sample; settling at once, or never; the headline | PR 5 tests each |
| `rig_check.py` | 94% | The checks' plot; the driven check's summary | PR 5 tests both checks' plot, summary and headline |

PR 5 also tests the three motor-file errors `motors.py` did not reach. Two lines stay uncovered on purpose: guards against a missing device, which `check_rig()` refuses first; they narrow the type for mypy.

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

Each step updates the drives before the shaft, so their coupling lags one step. Against Lecture 20's ω·T of 0.2 to 0.6, every loop here is sampled finely. F11, the hold's phase, is settled: the hold is in the loop. F14, aliasing, stays open.

### SIM-2 to SIM-4: the speed PI, the sensors and independence

**SIM-2.** The simulated drive's speed PI integrates by backward Euler and holds its integral while its output would pass the current the drive can hold. Lecture 20 (slide 28) stops windup the same way in a PI written as increments, by storing the saturated output; the docstring now cites that slide. Every test at its defaults was counted step by step: of 3,534,662 speed-loop steps in the eleven tests that use the loop, motor's or absorber's, none reached the limit. The loop tests' linear analysis holds, and the anti-windup never acts in them.

**SIM-3.** Every sensor is sampled at 1 kHz with no anti-aliasing filter (F14, F25). The noises, each a standard deviation per sample, are assumed, and `MeasurementParams` now says so: none came from the planned parts' data sheets. They set how much the results scatter, which the intervals must cover, not where the results centre. The voltage's 0.05 V is about 15 of the AD3's 3.36 mV steps on its ±25 V range; the thermistor's was already marked assumed (decision 011).

**SIM-4.** No module but the window imports the simulator, and the simulator imports only the device interfaces and the procedure: `test_only_the_window_chooses_the_simulator` and `test_the_simulator_builds_only_on_the_device_contracts` (DES-1). Copper's coefficient is defined twice on purpose, in `winding.py` for the analyses and in `sim.py` for the model, so the two cannot agree by construction.

### PER-1: run time

All 18 tests at their defaults, then the datasheet, took 2 min 4 s on 2026-12-09, against 2 min 2 s at the baseline. On the shared cloud machine, though, the same run's wall time varied by up to 15% within an hour, too much to see a few percent. Valgrind's cachegrind counts the instructions a run executes, which does not vary from run to run. The speed loop at its defaults, seed 1, took 60.88 billion instructions on v0.21.0, 62.32 billion on v0.22.0 and 62.81 billion on v0.25.0, about 6.1 billion of each in starting Python and importing. In a shortened speed loop, plain waits in place of the ticker took away 45 of the 75 million instructions that PR 9 added. F33 records the 3.5% and accepts it. Later changes are compared by instruction count.

### PER-2: memory

Peak memory of the process running each test, from `scripts/run_every_test.py` on the cloud machine:

| Run | Drive readings held | Peak memory |
| --- | --- | --- |
| Current step, the shortest | – | 144 MB |
| Thermal | – | 164 MB |
| Speed loop | 312,565 | 246 MB |
| Speed loop under load, the longest | 1,245,130 (motor and absorber) | 529 MB |

Each reading held costs about 0.32 kB, since it is a Python object until the analysis. The settings bound the memory: at their longest, 10 trials of 50 frequencies from 0.1 Hz with 20 s holds and a 120 s load, the loaded speed loop would run 112 minutes and need about 4.5 GB (F35).

### TST-3: mutation spot checks

Twelve deliberate errors, each put alone into a copy of the code, with the module's unit and software-in-the-loop tests run on it. A mutation is caught when a test fails.

| Analysis | Mutation | Tests that failed |
| --- | --- | --- |
| Back-EMF | Kt = ke_ll, without the √3/2 | 3, the check against the torque constant among them |
| Back-EMF | The FFT's amplitude without its factor 2 | 7 |
| Cogging | The directions' difference taken for the cogging, not their mean | 9 |
| Cogging | The drag without its half | 3 |
| Torque constant | The ripple fitted at the 5th harmonic, not the 6th | 6 |
| Torque constant | The sign of the angle term in Kt's interval flipped | None; now `test_each_angles_term_is_how_far_its_error_moves_kt` |
| Loop response | The phase margin 180° minus the phase | 5 |
| Thermal | Copper's temperature term reversed in the continuous current | 5 |
| Datasheet | E_n adding the shared calibration's covariance instead of taking it out | 2 |
| Datasheet | Km without the 1.5 | 3 |
| Safety | I²t without the continuous allowance | 5 |
| Intervals | Student's t at 90%, not 95% | 3 |

The survivor changed the size of Kt's interval but not its value. The only test of the angle terms used a ripple with no sine part, for which the flipped sign leaves every term's size the same. The new test uses both parts at uneven angles, and checks each angle's term against how far Kt moves when that angle moves.

The post-release audit found nine more mutations that every test at v1.0.0 passed (F89, F90). PR 28 added a test for each, and each was checked against the module's tests on the branch before it and on PR 28's branch:

| Analysis | Mutation | Before PR 28 | Caught by |
| --- | --- | --- | --- |
| Motor files | A line-to-line inductance not halved | Passed | `test_a_line_to_line_inductance_is_halved` |
| Back-EMF | ke's and Kt's intervals five times too wide | Passed, with the back-EMF and datasheet SIL tests too | `test_the_interval_is_students_t_on_the_slopes_standard_error` |
| Shorted drag | The damping's or L/R's interval without Student's t | Passed | `test_the_intervals_are_students_t_on_the_fits_covariance` |
| Cradle resonance | The natural frequency's or damping ratio's interval ten times too wide | Passed | `test_a_modes_intervals_are_students_t_on_the_fits_covariance` |
| Cogging | The speed ripple's interval ten times too wide | Passed | `test_the_intervals_are_students_t_over_the_trials` |
| Thermal | The continuous current's interval without its half | Passed | `test_the_continuous_currents_interval_is_the_right_size` |
| Loop response | The outside delay taken out twice | Passed | `test_a_known_outside_delay_comes_out_exactly` |
| Inertia and friction | The inertia's interval ten times too wide | Passed | `test_the_inertias_interval_is_students_t_over_the_sweeps` |
| Efficiency map | The nominal speed at the midpoint of its two envelope points | Caught since PR 25 | Also `test_the_nominal_speed_interpolates_an_off_centre_crossing` |

The calibration's W without four of its six terms, the audit's tenth mutation, has been caught since PR 23 by `test_analyze_side_applies_euramet_cg14_and_gum_divisors`.

### TST-4: fault injection

`failure-modes.md` gives every safety trip, a NaN reading, a silent drive or hub, and a refused setting a test of its own (SAF-1), and STOP is tested in every test (SAF-6). The rig checks had five kinds of fault for their 23 checks (RES-5), now 24 checks after F86. Each check has a fault of its own, built as a clock, drive or sensor that gets one thing wrong:

| Check | Fault |
| --- | --- |
| The clock over a 0.5 s wait | A clock whose waits run 20% long |
| Each drive's and stream's newest reading against the clock | That device stamped by a clock 0.2 s behind |
| The motor's drive's temperature at rest | A drive reporting 0 °C, as when CAN `Get_Temperature` is off (F86) |
| Each stream's sample rate, and its block's span | Every second sample (500 Hz); half the block asked for |
| The cradle at rest | A cradle never tared, 0.1 N·m off |
| The drive's current against its command | A drive holding half the current asked |
| The cradle's torque per amp | A reversed cradle; the 150 mm arm entered as 50 mm |
| The absorber's speed against its command | An absorber at 80% of the speed asked |
| The motor's drive's speed against the absorber's | A drive reading turns a second, not rad/s |
| The encoder's speed against the absorber's | An encoder counting the other way |
| The voltage's amplitude against ke times speed | A probe set to 1:1 where it is 10:1 |

Each fault fails its own check and no other, and `test_every_check_has_a_fault_of_its_own` checks that the faults cover every check.

### DES-5: constants and literals

Every module-level constant has a docstring or a comment just above it, and `test_every_constant_says_what_it_is_or_where_it_comes_from` keeps it so; two styles in the window and the run folder's state columns had neither. Bare numbers inside the analyses were read one by one: 196 in 16 modules. Most are plots' sizes and styles, unit conversions (20·log₁₀, 180°, 360°, three-phase power's 1.5) or standard definitions (a rise from 10% to 90%, Student's t at 0.975); the bands are argued in their docstrings or decisions. Three fits' starting points had no reason given: the thermal model's split of its resistance, the shorted drag's 2 ms time constant, and the cradle mode's start and bounds. Each now has a comment.

### DES-7: types

mypy in strict mode passes on the package, the tests and the scripts. The package has no `type: ignore`; the tests have six, each where a test passes a wrong type on purpose or `pytest.approx` stands in for a float.

### RT-9: delay in the loop tests' phase

Done with F11 in PR 8. The 1 ms hold is inside the loop, so the margins include it. A delay outside the loop is taken out before the margins by each loop test's "Delay outside the loop" setting, and decision 012's note gives the margins both ways.

### GUI-4: contrast and keyboard STOP

Esc presses STOP, tested in `test_app.py`. The data's blue has 4.8:1 contrast on white and 3.5:1 on dark grey, above the 3:1 WCAG 2.2 asks of graphics (decision 004), and STOP's white on red has 5.6:1. Red error text passed on a light theme but not on a dark one (F36). Since PR 32 the window takes a light red, 6.2:1, wherever its own red would fall below WCAG 2.2's 4.5:1 for text.

### RIG-6: data volume

Every test at its defaults wrote 420 MB of run folders in all. The loaded speed loop wrote the most, 129 MB for 1.25 million drive readings, about 100 bytes a row; at its longest settings it would write about 1.4 GB. The torque constant wrote 44 MB, the cogging test 21 MB and the thermal test 1.6 MB. The datasheet reads only each run's `run.json` and `summary.json`, so its time does not grow with the readings. The AD3's bursts add to the back-EMF's and the current step's folders on the rig; measure them there.

### RT-7: bus load

`timing.md` counts the frames. The motor's drive at 1 ms fills 36 to 43% of a 1 Mbit/s CAN bus, below the project planning ceiling of 70% (F125); a second ODrive would need its own bus. The absorber is on Modbus RTU, which cannot carry a command and a reading every 1 ms: F34.

### DOC-6: the report's evidence map

Updated to v0.25.0 on 2026-12-09, to v1.0.0 on 2026-12-10 and to v1.1.0 on 2026-12-13, outside the repository, with the report: for each part, what it can claim, the evidence and where it lives, its figures, and the numbers it quotes with their sources. The numbers come from `scripts/run_every_test.py`, which now runs each test with the BotWheel's motor file and the simulated rig's file, as the window does, so each `run.json` names both (DAT-4). The results are the same as before. The v1.1.0 map takes its numbers from the 18 runs made on Windows on 2026-12-13, which give the same datasheet as the release branch's runs on Linux; their summaries agree to one part in a million.

### GUI-2, TST-2 and DOC-2: on Windows

The first walk-through on the Windows computer, on December 9, found F37 to F40, fixed in PR 17, and the reviews that followed found F41 to F43, fixed in PR 18, F44 to F46, fixed in PR 19, and F47, fixed in PR 20. After them, before v1.0.0: CI ran ten times in a row on main, on Ubuntu and Windows, and passed each time (TST-2). The user manual and the guide were walked through against the window, one test from each setup, and matched it (DOC-2). The window's wrapped labels, the form's decimals and a long run's responsiveness were checked then, and the report's screenshots taken (GUI-2).

## Left open at v1.0.0

The audit plan's items without a result above, with what is left and when.

| Item | Pri. | Left | When |
| --- | --- | --- | --- |
| DES-2 | P1 | `sim.py` (1,472 lines), `loop_response.py` (1,309) and `rig_check.py` (697) are not split. Each has one subject, and a split now would move code the report cites | After the report |
| RES-4 | P1 | Each decision argues its own departures from its sources, such as decision 012's ±5° sines from 0.5 to 100 Hz and decision 014's load capped at the absorber's 2.39 N·m. The one list is the report's | The report |
| SIM-5 | P2 | A simulated motor built from any motor file (F10) | Later |
| RT-6, RT-10 | P1 rig | The clocks' residual offset, and STOP's time from the button to the drives off (`hardware-phase.md`) | January |
| MOT-4 | P1 | Motor files take a gear ratio of 1 only (F7), so a geared motor such as the RobStride 01 is refused rather than described wrongly | With a geared motor |
| PER-3 | P1 | The window's work per tick at the end of the longest run | On Windows, before the rig |

## Log

- 2026-12-07: baseline; F1 to F11 triaged; COM-2, RES-1 (part), RES-2, RES-3 and SIM-1 done; F12 to F22 found; F3 and F20 fixed.
- 2026-12-07, PR 2: DES-1, SAF-6, GUI-1 and DOC-1 done; F9 fixed; F23 found.
- 2026-12-07, PR 3: COM-1, COM-3, COM-4, DOC-3 to DOC-5, DAT-3, UNC-1, UNC-2, RT-8, SAF-1 and TST-1 (without coverage) done; thermal intervals added to RES-3; F24 to F26 found; F26 fixed.
- 2026-12-07, PR 4: DES-3 and DES-6 done.
- 2026-12-07, PR 5: F15 and F16 decided (decisions 027 and 028); TST-1's coverage gaps closed or justified.
- 2026-12-07, PR 6: F15 fixed (decision 027 built, v0.19.0); RES-3 and the uncertainty table brought to v0.19.0, and RES-3's current-step interval corrected; F27 and F28 found. Windows caught `combined_u95()` truncating 18 degrees of freedom to 17 when rounding left 17.999999999999996; fixed before merge, with a test.
- 2026-12-07, PR 7: F13, F16 and F18 fixed (decision 028 built, v0.20.0); the speed bandwidth's truth in RES-3 corrected to the model's exact −3 dB point.
- 2026-12-09, PR 8: F11 checked and given a setting; F12 and F22 fixed; RES-5, UNC-3 and UNC-4 done, and E_n now allows for a shared cradle calibration; F29 and F30 found (v0.21.0).
- 2026-12-09, PR 9: F4 and F5 fixed, RT-1 to RT-4 done (decision 029); F31 found and fixed (v0.22.0).
- 2026-12-09, PR 10: F2, F7 and F29 fixed; MOT-1, DES-4 and DAT-4 done, MOT-2 but for rated speeds (decision 030; v0.23.0).
- 2026-12-09, PR 11: F1, F6 and F23 fixed, F8 half; RIG-1, RIG-2, SAF-2, SAF-5 and DAT-1 done; F32 found (decision 031; v0.24.0).
- 2026-12-09, PR 12: F8 fixed; SAF-3 and SAF-4 done (decision 032; v0.25.0).
- 2026-12-09, PR 13: PER-1, TST-3, RT-7 and DOC-6 done; COM-3 and TST-1 brought up to date; F33 and F34 found, F33 accepted.
- 2026-12-09, PR 14: DAT-2 and GUI-3 done; F21 fixed. The merge script took an old pull request with the same branch name, #10 of Nov 28, for this one: it skipped PR 14 and tagged #10's commit as v0.26.0. That tag and its release were deleted, and PR 14 merged after PR 15, as v0.28.0.
- 2026-12-09, PR 15: COM-5, RIG-4 and RIG-5 done; F19 fixed (v0.27.0).
- 2026-12-09, PR 16: SIM-2 to SIM-4, PER-2, TST-4, DES-5, DES-7, RT-9, GUI-4 and RIG-6 done; F35 and F36 found; the items left open listed (v0.29.0).
- 2026-12-10, PR 17: F37 to F40, found in the walk-through on Windows, fixed: the setup chosen before the test, the guide, the Signals view, and the greyed plot of a test without trials (decision 033; v0.30.0).
- 2026-12-10, PR 18: F41 to F43, found in the review of v0.30.0, fixed: a formal register throughout the program's text, the guide with subscripts, links and figures, and the Signals view as a diagram of the rig (decision 034; v0.31.0).
- 2026-12-10, PR 19: F44 to F46, found in the review of v0.31.0, fixed: the shaft's angle shown within its turn, the guide's figures at one scale with the rig checks as tables, and each plot checked against its source and its fit (decisions 004 and 034; v0.32.0).
- 2026-12-10, PR 20: F47, found in the review of v0.32.0, fixed: the torque constant's panel of lock angles without the curve that three angles cannot test (decision 027; v0.33.0). F48 found and left open until after v1.0.0: the decision records' register.
- v1.0.0: GUI-2, TST-2 and DOC-2 done; the exit criteria met: no S1 finding; every S2 finding fixed (10), checked (F11) or documented with its plan and date (F32, F34); the tests passing on Ubuntu and Windows ten times in a row; every citation checked or found as cited; the documents walked through against the window on Windows; the report's numbers traced to run folders.
- 2026-12-12, PR 21: F92 fixed. Corrected `COM-2` `D1` to distinguish built `LR-1` from deferred `LR-2`, reworded `DOC-3` and `DOC-5` to course-project scope and continued development after graduation, added `.agents/private/` to `.gitignore`, committed repository agent rules and skills, updated `README.md` AI usage wording, and added two documentation tests in `test_docs.py`.
- 2026-12-12, PR 22: F67, F75, F76, F77, F79, F81 and F88 fixed. Hardened `SafetyLatch.trip()`, `Run.stop()`, `SafeDrive._disable()`, `RunController.close()` and `MainWindow._stop()` against failing `disable()` calls; guarded `SafeDrive` and `GuardedTorqueSensor` against empty blocks, non-finite values, clock skew and future timestamps; added `_measuring` coordination in `SafeDrive.measure_phase()` and documented concurrent `disable()` thread-safety (decision 017); validated `SafetyLimits` invariants and invalid or out-of-range saved `Kt`; added mid-run interlock re-checks in `TorqueConstantTest` and `ShortedDragTest` (decisions 027 and 032); hardened STOP and `DRIVEN`/`LOADED` guard tests. All 18 simulated run folders and `datasheet.md` remained byte-identical to PR 21.
- 2026-12-12, PR 23: F65, F30, F66, F68 and F86 fixed. Corrected cradle calibration uncertainty divisors in `calibration.analyze_side()` to EURAMET cg-14 v2.0 Sec. 5.4 Table 2 and GUM Sec. 4.3.7 (b′/√2, r/(2√3) twice, f₀/√3, f_a/√6, h/(2√3)), computed resolution r from five unloaded sub-window means inside each zero block floored by optional `[cradle] resolution_nm` in `rigs.py` (decision 018), and added only the rig file's quantization step δ / √3 in quadrature to `cogging_amplitude_nm` in `datasheet.with_cradle()` without double-counting calibration fluctuation r (decision 019). Updated `CradleResonanceTest` to use a single continuous `Ticker`, torque deduplication, uniform 1 ms resampling before Welch, `< 4`-bin and convergence guards, and direct kept-gain CI when no mode is seen. Updated `rig_check.py` to capture `clock.now_s()` after each read, allow 0.95 to 1.05× `duration_s` on `span_s`, add a 5 to 50 °C `drive_temp_c` check in `LockedRigCheck` (24 checks across 2 rig checks; 18 tests unchanged), and add `min_voltage_rate_hz` to `DrivenCheckSettings` (decision 025). On simulated defaults, `calibration` `uncertainty_pct` moved from 0.08361% to 0.08068% (`resolution_nm` from 0.100 to 0.240 mN·m), `cradle_resonance` `gain_ci95_nm_a` tightened from 0.000264 to 0.000140 N·m/A (`gain_nm_a` from 0.93180 to 0.93187 N·m/A), `rig_check_locked` added `drive_temp_c` (24.89 °C), `cogging` stayed unchanged (δ = 0.0), and all other 14 characterization test summaries and all 18 CSV sets stayed byte-identical to PR 22.
- 2026-12-12, PR 24: F58, F59, F60, F61, F62 and F63 fixed. Added a relative zero-signal variance guard on `values - mean` in `sweep.sine_fit()` returning `(0j, 0.0)` before `lstsq()`, plus zero-denominator and `log10(0)` guards in `inertia_friction.py`, `disturbance.py`, and `loop_response.py` (F58). Replaced tick-0 `hold_s` with `float(t_s[-1])` in `loop_response.step_response()` (F59). Hardened `loop_response.margins()` against `T == 1` and low-frequency or Type-2 +360° phase jumps, stored and applied `outside_delay_s` on `LoopResult` and `plot_loop()`, unwrapped kept phases only, and distinguished below-band gain in `headline()` (F60). Hardened `current_step.py` with adaptive 50 ms pre-step probe retry, stream-local slicing, `NaN`-safe `projection` and settling checks, finite `plot_steps()` limits, `settling_s = NaN` when `5σ >= 2%`, and omitted unsmoothed rise time and bandwidth above 2% raw steady-state probe noise (SNR below 50; decision 023, F61). Fitted absorber current against `record.absorber` timestamps in `disturbance.stiffness_at()` and moved log-scale calls inside `if mean.size:` in `plot_disturbance()` (F62). Interpolated interior dynamic-stiffness minima with a local 3-point quadratic in `(log f, log |K|)` with endpoint fallback omitting `u95` (decision 015, F63). On simulated defaults, all 18 CSV sets and 13 of 18 `summary.json` files remained byte-identical to PR 23; `F59` flipped one boundary sample at `t_s == 0.8 * hold_s` on the four loop summaries (`position_loop` `settling_time_s` 0.2848 to 0.2854 s, +0.6 ms; zero datasheet rows moved); `F63` moved `disturbance` `min_stiffness_freq_hz` from 2.63665 to 2.68345 ± 0.00094 Hz (+1.77%) and `min_stiffness_nm_rad` from 7.1748 to 7.1732 ± 0.0029 N·m/rad (−0.022%), updating `disturbance/plot.png` and `guide_figures/disturbance.png`.
- 2026-12-12, PR 25: F69, F52, F53, F54, F55, F56 and F70 fixed. Extracted `efficiency_map.nominal_point()` from at least two voltage-saturated envelope points with bounded backward extrapolation and linear torque interpolation, kept finite speed and torque coordinates with `NaN` percent in `map_grid()` so `plot_efficiency_map()` renders valid contours, and scaled `top_current_a` in `EfficiencyMapTest.for_motor()` (decision 020, note of 2026-12-12; F69). Tightened `TorqueConstantTest` relock tolerance to `spacing_deg / 3.0`, added rank and condition-number guards in `without_ripple()`, and guarded `amplitude <= 1e-12 * abs(kt)` (F52). Added `rig.tare()` before enabling the absorber in `CoggingTest.execute()` and updated `test_cogging_sil.py`, `guide.md`, and `guide_figures/cogging.png` (decision 019; F53). Required at least 3 speeds in `ShortedDragSettings` and `analyze_drag()`, reparameterized in `tau_sq` first with a 1-parameter linear fallback and `NaN` guards across summary, datasheet, headline, and plot (F54). Plumbed optional `MotorValues` (including `min_bus_v`) from `Run.__init__()` into `check_limits()` and `absorber_safety_limits()`, enforced motor-specific back-EMF (`0.8 * min_bus_v / ke_ll`) and conservative R-only shorted-drag (`sqrt(3) * I_cont * R / ke_ll`) speed caps with `min(limits.max_speed_rad_s, cap)` in `absorber_safety_limits()`, lowered `PhaseSettings.current_a` minimum to 0.1 A (updating `docs/user-manual.md`), and corrected `MOT-1, MOT-2 and DES-4` (F55). Spanned `plot_phase()` across cold-start temperatures below 25 °C (F56). Added LM-first with bounded TRF fallback inside `try/except` in `fit_thermal()`, initialized `ThermalModel.winding_c()` with `self.air_c`, and replaced `inv(A)` with eigen-coordinate `phi1(z) = expm1(z) / z` to eliminate the `det(A) == 0` singularity (F70). On simulated defaults, 15 of 18 `summary.json` files and 17 of 18 CSV sets remained byte-identical to PR 24; `F69` shifted `efficiency_map` `nominal_speed_rpm` from 180.3469 to 180.3812 rpm (+0.0344 rpm, +0.019%, 180.3 to 180.4 rpm on `datasheet.md`) and `nominal_torque_nm` by +1.03e-5 N·m (unchanged at 4.647 N·m); `F53` moved `cogging` `offset_nm` from 0.050001 to −0.000107 N·m, `dominant_amplitude_nm` from 0.024782 ± 0.000057 to 0.024769 ± 0.000062 N·m (−0.056%, corrected 0.024987 ± 0.000063 N·m), `drag_nm` from 0.060382 to 0.060387 N·m, and `peak_to_peak_nm` from 0.05127 to 0.05139 N·m, updating `cogging` CSVs, `plot.png`, `datasheet.md`, and `guide_figures/cogging.png`; `F70` moved `thermal/summary.json` only at floating-point tolerance (`continuous_current_a` +6.7e-11 A, `peak_current_20s_a` −1.5e-8 A, zero display change).

- 2026-12-12, PR 26: F78, F82, F83, F84, F27, F85 (software-only) and F93 fixed. Hardened `run_folder.py` by writing `plot.png` and `summary.json` before marking `"completed"`, making `write_json()` atomic via temporary file and `os.replace()`, closing every open CSV handle on `OSError`, disambiguating same-second run folder collisions with `_2`, `_3`, and skipping corrupt JSON folders in `completed_runs()` (F78). Guarded non-finite `angle_rad` in `turn_and_angle()`, `controller.readout()`, `controller.angle_name()`, and `TracePoints.add_preview()`, and ran `MainWindow._update_controls()` in `finally:` inside `_tick()` (F82). Floored `MOTOR_LIMITS` defaults downward in `params.for_motor()`, widened motor-sourced `Param` bounds to match valid motor files (updating `docs/user-manual.md`), and guarded `ValueError` in `MainWindow.motor_values()` and `_show_test()` (F83). Moved `headline()` and `passed()` inside `try:` in `RunController._work()`, guarded `_PromptingOperator` against STOP races with `wake()` on STOP, isolated each run onto a fresh message queue, and added `_active_run` in `MainWindow` to prevent stale idle preview plots and cross-run test-switch races (F84). Added ~10 Hz `SafeDrive.read_state()` polling during operator waits on non-simulator benches (`rig_info.get("type") != "simulator"`) so the live Angle tile follows manual rotor relocks without affecting simulator RNG (F27). Added `Bench.close()` and lifecycle teardown in `RunController`, passed static `rig_info` to `MainWindow` to remove live bench construction on dropdown changes and hide simulation speed on non-simulator benches, added `bench_factory` dispatch in `app.main()`, moved `[absorber]` `kt_nm_a` and `max_load_nm` into `rigs.py` and `rig_files/simulated.toml` (plumbed into `driven.py`, `disturbance.py`, and `loop_response.py`, replacing `high=MAX_LOAD_NM` with a 50 N·m form sanity cap while `check_rig()` enforces each rig file's `max_load_nm`), and documented ODrive CANSimple and AD3 `acqmodeRecord` contracts in `interfaces.py` and `docs/hardware-phase.md` (F85). Updated `docs/user-manual.md` to name all six `calibrated_cradle` tests, state that `[supply]` narrows only the motor drive's bus window, list the driven rig check on `voltage_samples.csv` and `angle_samples.csv`, and align Lee et al. (2023) and Taran et al. (2019) with `docs/references.md` (F93). All 18 `summary.json`, CSV, `plot.png`, and `datasheet.md` files remained byte-identical to PR 25, with only `run.json` updating `rig_file.sha256` from adding `[absorber]` `kt_nm_a` and `max_load_nm` to `simulated.toml`.
- 2026-12-12, PR 27: F73, F24, F49 and F94 fixed. Guarded `datasheet.motor_constant()`, `ideal_bandwidth()` and `three_digits()` against zero, negative and non-finite inputs, kept a negative Kt's Km with a positive interval so E_n shows the disagreement, returned None from `intervals.mean_ci()` for fewer than two values, and made `rounding.with_interval()` refuse a negative interval, write an interval of exactly half a digit as the digit, drop the sign of zero and count six digits after rounding (F73; decision 009, note of 2026-12-12). Gave each efficiency-map point, the peak efficiency, the nominal speed and its torque 95% intervals from five sub-window means of each hold, with the nominal point's linear interpolation error as a rectangular term, and propagated J, τ_k, b, Kt, the nominal speed and each bandwidth into the ideal bandwidth, BWPI and UBUL by `intervals.propagated_u95()` (F24; GUM 4.2.7, 4.3.7 and 5.1.3, Note 2; Flyvbjerg and Petersen 1989; decision 020, notes of 2026-12-12); `trials.csv` gains `efficiency_ci95_pct`, which the run-folder contract lets older runs lack. Ran `scripts/run_every_test.py` in the commissioning order of `TEST_GROUPS`, so all six calibrated-cradle tests are corrected on an empty folder (F49), and passed the motor and rig files and the motor's limits in `scripts/kt_demo.py` (F94). On simulated defaults, 14 of 18 run folders stayed byte-identical to PR 26; the torque constant, cogging, shorted drag and efficiency map are now corrected by the calibration (their torques move by +0.00026% to +0.00058%), and on `datasheet.md` Kt moved from 0.95109 ± 0.00080 to 0.9511 ± 0.0011 N·m/A (E_n with back-EMF 0.14 to 0.10), Km from 0.8691 ± 0.0024 to 0.8691 ± 0.0025 and from the shorted drag 0.868157 ± 0.000072 to 0.86816 ± 0.00036 N·m/√W (E_n 0.38 unchanged), the shorted damping's interval from ±0.00013 to ±0.00062 N·m·s/rad, and the cogging amplitude's from ±0.000062 to ±0.000065 N·m as read (0.024987 ± 0.000066 corrected); the nominal speed became 180.381 ± 0.024 rpm, its torque 4.6466 ± 0.0040 N·m, the peak efficiency 84.70 ± 0.24%, and BWPI and UBUL 15.534 ± 0.026% and 15.530 ± 0.026% for speed and 152.90 ± 0.19% and 143.058 ± 0.019% for position.
- 2026-12-12, PR 28: F89 and F90 fixed, in `tests/` only. Added a hand-computed or known-covariance interval test for the back-EMF, shorted drag, cradle resonance, cogging, inertia and thermal analyses, an upper bound on the simulated calibration's W, and distinct sweeps in the inertia's unit test (F89); a line-to-line inductance test, an exact outside-delay test, an off-centre nominal crossing, `tests/sil/test_rig_check_sil.py` with both rig checks through `record_run()`, and tests of a mode's headline, the traced current probe, the current block's shape, `app.main()` and the efficiency map's edge cases (F90). The nine mutations that passed every test at v1.0.0 are each caught (TST-3), branch coverage rose from 97.76% to 98.08% on Linux, and all 18 run folders and `datasheet.md` stayed byte-identical to PR 27.
- 2026-12-12, PR 29: F48, first part. Made the wording of decision records 001 to 011 formal under the dated note "(Added 2026-12-12: wording made formal, audit F48; no decision changed.)": 73 contractions written out and one second-person phrase in 006 reworded, with no decision, option, number, citation, quotation or published title changed. `docs/decisions/README.md` and `.agents/rules/decision-records.md` allow such noted wording-only edits, and `test_the_decision_records_keep_a_formal_register` holds records 001 to 011 to the register. All 18 run folders stayed byte-identical to PR 28.
- 2026-12-12, PR 30: F48, second part. Made the wording of decision records 012 to 022 formal under the same dated note: 50 contractions written out, with no decision, option, number, citation, quotation or published title changed, and the register test extended to records 001 to 022. All 18 run folders stayed byte-identical to PR 29.
- 2026-12-12, PR 31: F48 fixed. Made the wording of decision records 023 to 033 formal under the same dated note: 47 contractions written out and two second-person phrases in 033 reworded, with no decision, option, number, citation, quotation or published title changed. The register test now covers every record, new ones included. All 18 run folders stayed byte-identical to PR 30.
- 2026-12-12, PR 32: F72, F36, F50, F51, F57, F64, F71, F74, F80, F87, F91 and F95 fixed, and F14 recorded as deferred past v1.1.0. The simulated speed loop integrates an error that pulls it back from a limit (F72); the error text keeps 4.5:1 contrast on dark windows (F36); the guide's locked rig-check values, the manual's Kt headline, `timing.md`'s bandwidth and four RES-3 numbers match the runs (F50, F51); the cogging spectrum's Nyquist order, the torque constant's shortest recording, the back-EMF and current-step legends, `load_robustness()`'s step sizes, the thermal progress, the resonance's flat-band label, the simulated absorber's inductance, the shaft-lock message, `Ticker`'s period, `measure_timing.py`, the Signals view's devices in use, motor and rig files that are misspelt or not UTF-8, a calibration's positive direction and the progress text's minute are corrected (F57, F64, F71, F74, F80, F87); the architecture and guide register tests catch what they missed (F91); and the audit's, sprints' and references' bookkeeping, the documents' and docstrings' contractions and the README's long sentence are corrected, with tests for the documents' register and RES-1's count (F95). The guide's figures were refreshed from these runs. All 18 run folders kept their `summary.json` and every CSV byte-identical to PR 31; the back-EMF and cradle-resonance plots changed, the absorber's inductance in `run.json` halved, and every run's `rig_file.sha256` changed with `simulated.toml`'s comment.
- 2026-12-13, PR 33: v1.1.0, the post-release audit's fix package, PRs 21 to 32, released. All 47 of its findings (F49 to F95) are fixed, F85 in software; of the first audit's, F10, F17, F25, F28 and F35 stay open for after the course and F14 is deferred past v1.1.0, as `decisions.md` asks; and every result on the simulated defaults is explained against the plan's section 6.2 in its pull request. The version is 1.1.0 in `pyproject.toml`, `src/motorbench/__init__.py`, `uv.lock` and the README.
- 2026-12-13, PR 34: F96 found and fixed: the audit's GUI-4, SAF-1, DOC-6, COM-3, COM-4 and TST-1, `failure-modes.md`, `sprints.md`, the README, `AGENTS.md` and `.agents/rules/project-state.md` brought up to v1.1.0, the README reorganized, and SAF-1's count held to `failure-modes.md` by a test. Only documents and one documentation test changed; every result is as at v1.1.0.
- 2026-12-14, PR 35: F97 and F98 fixed. STOP and the phase start share the latch lock. The passive motor remains monitored while the absorber runs (decisions 006 and 017).
- 2026-12-14, PR 36: F99 and F103 fixed. The cradle is checked during holds and each current step ends before readback.
- 2026-12-14, PR 37: F100, F101, F102 and F104 fixed. Corrected the shorted speed bound, ripple interval, crossover search and trial history check.
- 2026-12-14, PR 38: F105 to F109 fixed. Distinguished last readings, kept STOP visible, reset plot ranges, applied equipment limits to the form and opened on the locked rig check.
- 2026-12-15, PR 39: v1.2.0, the fixes for F97 to F109 (PRs 35 to 38), released.
- 2026-12-15, PR 40: F110 fixed and F111 documented. Corrected TST-1's unit count and added a test that holds TST-1 to the test files; described each release and its AI tools in the README.
- 2026-12-15, PR 41: F112 fixed. The shorted sweep and absorber use the selected winding (decision 021).
- 2026-12-15, PR 42: Decision 035 separates runs and inherited values by motor unit.
- 2026-12-15, PR 43: Decision 036 adds configuration archives, saved-run review, repeat and session restoration.
- 2026-12-15, PR 44: Decision 037 adds unit progress and readiness for each setup.
- 2026-12-15, PR 45: Decision 038 adds numbered instructions, paused estimates, live and saved check bands, setting sources, motor file creation, active-close confirmation, guide navigation, full signal values and printable reports for the selected equipment.
- 2026-12-15, PR 46: v1.3.0, PRs 40 to 45, released.
- 2026-12-16, PR 47: v1.3.1 corrects F113 to F125, covering the fallback winding, saved evidence, the window and the timing guidance. The v1.3.0 Windows baseline passed all 1,155 cases and covered 1,665 of 1,808 branches (92.09%). Its 18 default summaries and all CSVs matched v1.2.0.
- 2026-12-20, audit PR 48 (documentation only). The README explains the standalone torque result and the calibrated datasheet, links the software design to its tests and corrects the attribution record (F126). F127 and F128 remain open. The software and tests are unchanged.

AI usage: options researched and text drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex. GPT-6 in Codex drafted the 2026-12-20 update.
