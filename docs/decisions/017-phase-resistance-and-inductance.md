# 017. Phase resistance and inductance

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Lee et al. (2019) list the motor's terminal resistance and inductance in Table I, and its motor constant in Sec. IV-E, which "describes the thermal loss per unit torque". They do not say how they measured the resistance, and their inductance is the maker's figure. ODrive publishes 0.8 Ω and 1.7 mH for the BotWheel, phase to neutral (decision 009). The rig plan's B1 measures both with the AD3: a 4 V step across two phases, read at 100 kHz, with the resistance corrected to 25 °C. Decision 016 planned this test as its second follow-up.

The ODrive measures both itself in its motor calibration: it raises a DC voltage until `calibration_current` flows, then applies a square wave. ODrive advises a calibration current of "around 50% of the motor's continuous current", and a `resistance_calib_max_voltage` "slightly higher than" 3/2 × R × I, below half the bus voltage. The results are `phase_resistance` and `phase_inductance`, line to neutral, which the drive's current loop is tuned with.

## Options

### How R and L are measured

| Option | For | Against |
| --- | --- | --- |
| The drive's own motor calibration | No extra hardware; the values the drive's current loop uses; repeatable on demand | Only as good as the drive's measurement, whose repeatability ODrive does not publish |
| A 4 V step across two phases with the AD3 (rig plan B1) | Independent of the drive; the step's time constant gives L/R | The motor's leads come off the drive; needs current sensing at 100 kHz |

### The current

| Option | For | Against |
| --- | --- | --- |
| ODrive's default, 10 A | No setting to change | Twice the BotWheel's 5 A continuous current |
| About half the continuous current, 2.5 A, as ODrive advises | The safety layer's I²t budget, which counts only current above continuous, is not needed | ODrive warns that low currents can lower the accuracy |

### The temperature

| Option | For | Against |
| --- | --- | --- |
| R at the winding's temperature | No correction | It changes 0.39% per kelvin, so runs on a warm motor cannot be compared |
| R corrected to 25 °C with copper's 0.0039 /K, as the thermal test does (decision 011) | Comparable between runs and with ODrive's figure | Assumes the thermistor reads the winding |

### Where Km comes from

| Option | For | Against |
| --- | --- | --- |
| In this test, from a Kt setting, as the inertia test does (decision 013) | Self-contained | Kt's interval is lost |
| On the datasheet, from the torque-constant test's Kt and this test's R | Both measured, with both intervals | Shown only when both runs are there |

## Decision

- **A test on the locked rotor.** `PhaseTest` uses the locked configuration, as the torque-constant test does, with its speed limit tightened to 2 rad/s. In each of five trials the drive measures the phases at 2.5 A, and a reading straight after gives the winding's temperature. The resistance is corrected to 25 °C: R₂₅ = R / (1 + 0.0039 (T − 25)). Both values are averaged with 95% intervals from Student's t. Their datasheet keys are the published values', so the datasheet sets them side by side.
- **A new drive method.** `MotorDrive.measure_phase(current_a)` returns a `PhaseMeasurement` of resistance and inductance. The drive must be off, and ends off. On the ODrive: set `calibration_current`, request the MOTOR_CALIBRATION axis state over CAN (`Set_Axis_State`), wait for IDLE, then read `phase_resistance` and `phase_inductance` with `RxSdo`/`TxSdo`.
- **Safety.** `SafeDrive.measure_phase` refuses an enabled drive and trips on a current outside 0 to the continuous current. It checks the readings before and after, and does not hold its lock during the measurement, so the window's readings and STOP are not held up. (Added 2026-12-12: `SafeDrive` tracks `_measuring` under its lock, refuses concurrent `enable()` or re-entrant `measure_phase()` while measuring, re-issues `disable()` in a `finally` block if the latch trips during the measurement, and keeps the `MotorDrive.measure_phase()` signature unchanged; `interfaces.py` and `docs/hardware-phase.md` document that hardware adapters must make `disable()` thread-safe while `measure_phase()` runs, audit F77.)
- **Simulator.** The simulated drive holds the current on the d axis for 3 s, which heats the winding but makes no torque, and the bus pays the loss. It returns the resistance at the winding's temperature at the end, with 0.5% scatter, and the inductance with 1% (both assumed).
- **Km on the datasheet.** Km = Kt / √(1.5 R₂₅), in N·m/√W, with Kt from the torque-constant test. It is the torque over the square root of the copper loss, 1.5 i² R (decision 006), so it does not depend on the current convention. Its interval adds Kt's and half of R's relative intervals in quadrature (GUM, Sec. 5.1.6). (Added 2026-12-04: decision 021 measures Km a second way, from the drag with the phases shorted, and the datasheet compares the two by E_n.)
- **Window.** The live plot shows each trial's resistance at 25 °C; the time plot, the motor's temperature.

(Added 2026-12-14: The F77 fix left a gap between checking the latch and energizing the motor. `MotorDrive.measure_phase` now accepts a keyword-only `start_guard` context manager. After configuring the current, the ODrive adapter enters the guard before taking the bus lock and sends `Set_Axis_State(MOTOR_CALIBRATION)` inside it. If STOP won the latch, entry raises and the adapter sends no start. Otherwise the start must precede any subsequent disable on the bus. The adapter releases both locks before waiting for IDLE and reading the results (audit F97).)

## How it will be tested, and why

| Test | Why |
| --- | --- |
| 20 K warm, a resistance 7.8% high corrects to the true value | The correction |
| Known trials give their mean and Student's t interval; a measurement that is not positive is an error | The analysis |
| The datasheet rows have the published values' keys and units | The comparison |
| A short run measures each trial with the drive off and reads it straight after; the winding warms | The protocol |
| `SafeDrive`: refuses an enabled drive; never uses a current above continuous, zero or NaN; stops a winding too hot after; lets readings through during the measurement | The safety layer |
| Simulator: the measurement takes 3 s, warms the winding, makes no torque on a free shaft, and refuses an enabled drive | The simulated calibration |
| The datasheet gives Km from known Kt and R, with its interval | The motor constant |
| Simulator: R and L recovered within 1% and 2%, started at 25 °C and at 60 °C; the phase and Kt runs give Km within 2% of 0.951 / √1.2 | Software-in-the-loop test of the whole chain, correction included (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `phase.py`, the new drive method, Km on the datasheet, the documents and the tests. It adds a test, so the version becomes 0.9.0.
- On the simulated BotWheel (seed 1), R = 0.7984 ± 0.0043 Ω at 25 °C and L = 1.700 ± 0.020 mH, against 0.8 and 1.7 built in. Started at 60 °C, the resistance reads about 0.91 Ω and corrects to 0.8012 ± 0.0038 Ω. With the default torque-constant run, Km = 0.8689 ± 0.0023 N·m/√W, beside Lee et al.'s 0.23 N·m/√W for a much smaller motor.
- Each measurement warms the winding about 0.15 K; five take about 15 s.
- On the rig, set `resistance_calib_max_voltage` to about 3 V for 2.5 A. The drive measures through the motor's leads, so R includes them, as a terminal resistance does. (Added 2026-12-12: audit F57. 3 V is exactly 3/2 × R × I for 0.8 Ω and 2.5 A, with no margin, while ODrive asks for slightly more; set it to 4 to 5 V, still below half the 36 V bus.)
- The AD3 step of the rig plan stays as a cross-check for the hardware phase.

## References

- ODrive Robotics. Motor calibration parameters. https://docs.odriverobotics.com/v/latest/articles/motor-parameters.html
- ODrive Robotics. API reference (`phase_resistance`, `phase_inductance`, `calibration_current`, `resistance_calib_max_voltage`). https://docs.odriverobotics.com/v/latest/fibre_types/com_odriverobotics_ODrive.html
- ODrive Robotics. CAN protocol (`Set_Axis_State`, `RxSdo`, `TxSdo`). https://docs.odriverobotics.com/v/latest/manual/can-protocol.html
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Table I, Sec. IV-E. https://par.nsf.gov/servlets/purl/10297861
- JCGM 100:2008. Evaluation of measurement data: Guide to the expression of uncertainty in measurement (GUM). Sec. 5.1.6.
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; I made the decisions and reviewed the text.
