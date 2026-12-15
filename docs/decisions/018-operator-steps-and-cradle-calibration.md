# 018. Operator steps and cradle calibration

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Every torque result depends on the cradle's sensitivity, which nothing calibrates yet, and the datasheet's intervals leave its calibration out (decision 009). The rig plan's A1 calibrates the cradle with masses hung 150 mm from the axis, loading and unloading, for its gain, offset and hysteresis. Decision 016 made it the first of the rig-dependent tests, with steps that the test hands to an `Operator`.

EURAMET cg-14 (v.01) gives the procedure for a static torque transducer:
- preload three times at the top torque (Sec. 4.4.1);
- at least five steps, about equal, from 20 to 100% (Sec. 4.4.3), in series of rising then falling torque;
- two rising series in one mounting position for the repeatability, and more positions for the reproducibility (Sec. 4.4.2);
- each reading taken once the indication settles, at a temperature steady within ±1 °C (Sec. 4.4.4);
- a fit of first to third degree with no constant term (Sec. 4.4.6.7).

DIN 51309 defines the characteristics, as Weidinger et al. (2023, Sec. 2.3) summarize it:
- repeatability b′: between the first and second rising series;
- reproducibility b: between mounting positions;
- zero error f₀: between the zero before and after a series;
- reversibility h: between rising and falling at one step;
- fit error f_a: from the fitted line.

Without a calibration machine, W = 2 √(w_b² + w_b′² + 2 w_r² + w₀² + w_fa²), each term relative to the reading (their Eq. 26), with r the resolution. Reversibility counts only for a device used with falling torque (Weidinger and Foyer, 2019, Sec. 4.1.4).

Every test so far runs on its own. This one needs a person to hang the masses and to say when they are on.

## Options

### How the window asks

| Option | For | Against |
| --- | --- | --- |
| A modal dialog | The usual prompt | It blocks the rest of the window, STOP included, which must always work (Lecture 19, slide 26) |
| The step in the status bar, and a Continue button in the Run box | STOP stays where it is and works while the test waits; the request goes through the window's queue like any event | The status bar must be read |

### Mounting positions

| Option | For | Against |
| --- | --- | --- |
| One position, and no reproducibility b | What the cradle allows: the motor sits in it one way | W cannot show an error that depends on how the motor is mounted |
| The two directions as two positions | Two values for b | They are different load paths, not the same path turned |

### Reversibility in W

| Option | For | Against |
| --- | --- | --- |
| Left out, as for a device used only with rising torque | DIN 51309's budget | The torque-constant test steps its currents in random order, and the cogging test turns both ways, so the cradle reads falling torque too |
| Added as a rectangular half-width, h / (2√3) | Covers falling torque | Not in DIN 51309's budget |

## Decision

- **Operator steps.** `Operator.carry_out(step)` returns once the step is done, and raises `RunStoppedError` if the run stops first. The only step so far is `HangMasses(mass_kg, arm_m)`, the total mass to leave hanging and the signed arm; its `instruction` says it in the operator's words. `Rig` gains an `operator`, a test declares `needs_operator`, and `check_rig` refuses a rig without one. (Added 2026-12-04: decision 021 adds `ShortPhases`. Added 2026-12-07: decision 027 adds `RelockRotor`.)
- **The window.** The controller wraps the bench's operator. The worker puts an `AskOperator` in the window's queue and waits for Continue, checking for STOP every 50 ms. The window shows the instruction in the status bar and lights Continue, between Start and STOP. Then the bench's own operator does the step: on the simulator, it hangs the masses; on the rig, the person already has.
- **The simulator.** `SimOperator` adds the masses' torque, m g × arm, to what the cradle reads, with g = 9.81 m/s². The simulated cradle gains a gain and a hysteresis that holds its reading like backlash. Both default to none (1 and 0), so no other test's result changes.
- **The test.** `CalibrationTest` runs on the free shaft with both drives off, so the masses' torque passes through the load cells only. On each side it preloads three times, then runs two series. Each series is a zero reading, five rising steps to 5 kg at 150 mm (7.36 N·m), four falling steps, and a zero again. Each step settles for 10 s, then 5 s of samples are averaged, and every sample is saved.
- **The analysis, for each side.** Each reading is zeroed by its series' zero. The sensitivity S is the least-squares slope of the rising readings against the masses' torque, with no constant term, and its 95% interval comes from Student's t. Relative to each step's mean reading:
  - b′ is the two rising series' difference;
  - h is their mean falling-against-rising difference;
  - f_a is the mean's distance from the fit;
  - f₀, the largest change of zero, is relative to the top step;
  - r is half the span of the zero readings (Weidinger and Foyer, 2019, Eq. 18).

  At each step, W = 2 √(b′² + 2 r² + f₀² + f_a² + (h / (2√3))² + w_ref²). Here w_ref is the masses' torque's own uncertainty: the masses' tolerance (OIML class M1: 50 mg in 1 kg), the arm's 0.1 mm and gravity's 0.01%, each rectangular. b is left out. (Added 2026-12-12: audit F65 corrected the distribution divisors in `calibration.analyze_side()` to match EURAMET cg-14 v2.0 Sec. 5.4 Table 2 and JCGM 100:2008 Sec. 4.3.7, giving w_b′ = b′ / √2, w_r = r / (2√3) entered twice as 2 w_r², w_fa = f_a / √6, and w_h = h / (2√3). Because EURAMET cg-14 Sec. 4.4.6.5 treats zero error f₀ as a classification criterion rather than a Table 2 budget term, w₀ = f₀ / √3 enters from DIN 51309 through Weidinger et al. (2023), Eq. 26, as a conservative ±f₀ rectangular half-width. Resolution r is now computed from the half-span of five sub-window means inside each unloaded zero block without load cycles between them, avoiding double-counting zero drift f₀, and is floored by the optional quantization step `resolution_nm` in `[cradle]` of the rig file, defaulting to 0.0.)
- **Results.** Both sensitivities with their intervals, the largest W, the reversibility, the repeatability, the fit error, the zero error, the resolution, and the range of the motor's temperature. The datasheet lists both sensitivities, W and the reversibility.
- **The test list.** The calibration comes last, so the window still opens on the torque-constant test.
- **Next.** Correcting torque readings with S, and adding W to torque results' intervals, through `CalibratedTorqueSensor` (decision 016), comes in the next pull request. (Added 2026-12-04: decision 019 does this.)

## How it will be tested, and why

| Test | Why |
| --- | --- |
| A perfect cradle gives its gain exactly, and W is twice w_ref | The analysis with nothing to find |
| A cradle with backlash shows twice it as reversibility; series that differ show as repeatability | The characteristics, against a closed form |
| w_ref adds mass, arm and gravity | The reference torque |
| The operator is told what to hang, on which side, and when to take it off | The instructions |
| A short run preloads, steps up and down on each side, and saves every reading's samples | The protocol |
| The test needs an operator and the free shaft | The rig check |
| Hung masses load the simulated cradle by m g × arm; its gain and hysteresis read as set | The simulator |
| The controller waits for Continue at each step, then finishes; STOP ends a run that waits; Continue with nothing asked does nothing | The window's side of the steps, without Qt |
| The window lights Continue for each of 16 steps, then shows the result | The window |
| Simulator: a cradle 2% high with 2 mN·m of hysteresis is found within 0.1%, its reversibility within 5%; a perfect cradle's W is w_ref's within 20%; a run reaches the datasheet | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, the operator steps, the window's Continue, `calibration.py`, the simulated cradle's errors, the documents and the tests. It adds a test, so the version becomes 0.10.0.
- On a perfect simulated cradle, S = 1.0000 on both sides and W = 0.08%, nearly all of it from the arm's 0.1 mm. On a cradle 2% high with 2 mN·m of hysteresis, S = 1.0192, the reversibility at the first step is 0.27%, and W = 0.44%. The hysteresis also tilts the fit through zero 0.07% low.
- The test takes about 13 minutes at 1×, plus the 52 times the operator hangs or removes masses.
- On the rig, the arm is fixed to the cradle and the motor's shaft is left free. The motor's thermistor stands in for the cradle's temperature.
- With one mounting position, W assumes the cradle reads the same however the motor sits in it.

## References

- EURAMET (2007). Guidelines on the calibration of static torque measuring devices, cg-14 v.01. Sec. 4.4. https://www.euramet.org/Media/docs/Publications/calguides/previous_versions/EURAMET-cg-14.01_Static_Torque_Measuring_Devices.pdf
- Weidinger, P., Song, Z., Soares de Oliveira, R., et al. (2023). Report describing the calibration of the 5 MN·m torque transfer standard. EMPIR 19ENG08 WindEFCY, deliverable D3. Sec. 2.3, Sec. 3.2.2 (Eq. 26). https://doi.org/10.5281/zenodo.8112428
- Weidinger, P., & Foyer, G. (2019). Traceable torque measurement under rotation in nacelle test benches: a good practice guide. PTB. Eq. 18 (resolution). https://doi.org/10.7795/530.20190111
- OIML R 111-1 (2004). Weights of classes E1, E2, F1, F2, M1, M1–2, M2, M2–3 and M3. Table 1 (class M1: 50 mg in 1 kg).
- JCGM 100:2008 (GUM). Sec. 5.1.6.
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18, and Lecture 19, slide 26.

---

(Added 2026-12-14: The window opens on the locked rig check in commissioning order. The datasheet order is unchanged (audit F109).)

AI usage: options researched and text drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; I made the decisions and reviewed the text.
