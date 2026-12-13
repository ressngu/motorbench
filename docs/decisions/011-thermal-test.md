# 011. Thermal test

- Status: Accepted
- Date: 2026-12-03
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The three tests in the plan's scope are built: the torque constant, the back-EMF constant and cogging torque. The rig plan lists more tests from the same literature, so the question is which, if any, to build before December 20, and which belong to the hardware phase.

Four facts point to a thermal test:

- **No one publishes the BotWheel's thermal behaviour.** ODrive publishes a continuous current (5 A, free air) but no thermal resistances or time constants, and its support team confirmed it has none (ODrive Robotics, personal communication, November 30, 2026). The same is true of most hobby and drone motors.
- **The datasheet already shows the gap.** Continuous current sits in its "published, not measured yet" table (decision 009).
- **The simulator's thermal values are assumptions.** Decision 006 took them "until the rig's thermal test measures them" and found them conservative: ODrive expects 10 A to take the BotWheel to 110 °C in 5 to 10 minutes, and the simulator takes 3.7.
- **The method is published.** Lee et al. (2019, Sec. II-C) fit a two-node model, winding and housing, to a motor heated by a constant current, then compute the continuous current for a winding limit. Their two motors' winding time constants were 12.9 s and 65 s, and the motor time constants 549 s and 671 s.

## Options

### Which test to add

| Test (rig plan) | Source | Can this rig measure it? | Value now |
| --- | --- | --- | --- |
| Phase resistance and inductance (B1) | IEEE Std 1812; Lee et al. (2023) | The ODrive measures both in its motor calibration. A separate test would need fast voltage capture and an electrical model in the simulator. | Read from the drive in the hardware phase |
| Drag against speed (B4) | Lee et al. (2019), Sec. II-B-2 | The cradle could read it during the back-EMF test | Moderate; nothing published to compare with |
| Inertia (B6) | Lee et al. (2019), Sec. II-B-2 | Needs the free configuration and readings faster than every 0.1 s | Hardware phase |
| Torque–speed envelope and efficiency map (C1, C2) | Lee et al. (2019), Sec. II-A; Hsieh et al. (2023) | Needs the loaded configuration, the bus current and an electrical model in the simulator | Hardware phase |
| Thermal model and continuous current (C3) | Lee et al. (2019), Sec. II-C | Yes: the rotor locked as for Kt, and the drive's own thermistor. The simulator already has the two-node model. | High: fills the datasheet's gap and replaces decision 006's assumptions |
| Current-loop and speed-loop frequency response (D1, D2) | Torres et al. (2026), LR-2 and NL-2; Lee et al. (2019), Sec. II-D | Not from the cradle, which follows about 10 Hz (decision 008); Torres et al. measure torque up to 1500 Hz with an inline transducer. The speed and position loops can be measured from the drive's own readings with the shaft free. The current loop needs a signal into the drive and a fast current probe. | High: the proposal's goal, and large enough for its own decision |

### How long the test runs

| Option | For | Against |
| --- | --- | --- |
| Heat until thermal equilibrium, the standard heat run | Reads the steady temperature directly. IEC defines equilibrium as temperature rises that vary by no more than 2 K per hour (IEV 411-51-08). | With the simulated BotWheel's 32 min time constant, that takes about 2 hours; no time constants |
| Heat for a set time, then cool, and fit the model (Lee et al.) | 60 min of heating is enough to fit; gives both time constants and the thermal resistances | Relies on the model |

### How the winding temperature is read

| Option | For | Against |
| --- | --- | --- |
| Infrared camera (Lee et al.) | Sees the winding and the housing | Not part of the rig |
| Resistance, from voltage and current (Lee et al.'s second method) | The winding's mean temperature | Lee et al. found it agreed less well with the camera; needs the phase voltage while the drive switches |
| The drive's thermistor | Already on the rig and read with every drive reading; ODrive suggested logging it | One point in the winding, with some lag |

### How the model is fitted

| Option | For | Against |
| --- | --- | --- |
| A genetic algorithm (Lee et al.) | Global search | Random, slow, and no uncertainty |
| Least squares on the model's exact solution | Deterministic and fast; the covariance gives intervals | Can stop at a local minimum, so it starts from three guesses |

## Decision

- **Add a thermal test (C3) now.** The frequency response gets its own decision (012). The rest of the table waits for the hardware phase.
- **Protocol.** The rotor is locked, with the torque-constant test's speed limit. The drive reads 30 s with no current, then holds 3.5 A for up to 60 min, then 0 A for 30 min. Heating ends early if the winding reaches 90 °C, below the 100 °C safety limit. The drive is read every 0.25 s, since the safety layer needs a call at least every 0.5 s, and every reading is sent out (decision 005). 3.5 A is below the BotWheel's 5 A continuous rating, so I²t never builds up, and it would settle the simulated winding about 40 K above the air.
- **Model.** Lee et al.'s two-node model, as in the simulator (decision 006), with copper loss P = 1.5 i² R₂₅ (1 + 0.0039 (T_w − 25 °C)). The motor starts at air temperature. With a constant current the model is linear, so each step (baseline, heating, cooling) is solved exactly, using the mean measured current of that step.
- **Fit.** Least squares (Levenberg–Marquardt) of the winding temperature, over the heat capacities and thermal resistances (as logarithms, so they stay positive) and the air temperature. It starts from three guesses of the winding's time constant and keeps the best fit. The 95% intervals come from the covariance.
- **Outputs.** The two time constants, the four thermal values with intervals, and the continuous current: the current that holds the winding at a rated temperature (100 °C by default, the bench's limit) in 25 °C air. The readings fix only the product of the resistance and the thermal resistances, so the continuous current and time constants do not depend on the phase resistance setting. The thermal resistances and capacities do.
- **Datasheet.** The continuous current goes beside ODrive's 5 A, with the time constants and the two thermal resistances.
- **Window.** The time plot shows the motor temperature, and progress counts minutes (`Progress.unit`).
- **Simulator.** The motor drive's thermistor gets 0.1 K of noise, an assumption, from its own random stream, so the other tests' results do not change.

_Added 2026-12-04: the test also reports Lee et al.'s (2019, Table I) 20 s peak current, the current that takes the winding from 25 °C to the rated temperature in 20 s. It comes from the fitted model, like the continuous current, and so does not depend on the phase resistance setting either. Its 95% interval comes from the fit's covariance by the delta method. On the simulated BotWheel it is 19.67 A at 100 °C, above the drive's 15 A, so the drive, not the winding, limits short bursts._

_Corrected 2026-12-03: the first version said the frequency-response test was dropped because this cradle cannot measure it. That holds for torque only. The drive's own readings measure the speed and position loops, which decision 012 adds. With those 1 ms readings, decision 013 also measures drag against speed (B4) and inertia (B6) on the free shaft._

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The exact solution matches a step-by-step integration of the same equations | Checks the solver against the simulator's method |
| A steady current settles where the heat in equals the heat out; the BotWheel model's time constants are decision 006's 47 s and 32 min; the continuous current holds the rated temperature | Lee et al.: steady temperature is the heat flux times the thermal resistance |
| The fit recovers a known model from noisy readings, and its intervals are the right size over eight noise draws | The fit and its intervals |
| The continuous current does not change with the phase resistance setting | The claim above |
| The protocol reads a baseline, heats, cools, reports each minute, and stops heating at the ceiling | The protocol and its safety margin |
| Simulator: the test recovers the simulated BotWheel's four thermal values and its 4.54 A continuous current | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `thermal.py`, the simulator's thermistor noise, `Progress.unit`, the documents and the tests. It adds a feature, so the version becomes 0.4.0.
- The default test takes 90.5 min at 1×, as it will on the rig, and about 15 s as fast as possible.
- On the simulated BotWheel (seed 1), the fit gives R_wh = 0.449 and R_ha = 1.901 K/W, C_w = 119 and C_h = 900 J/K, against 0.45, 1.9, 120 and 900 built in, and time constants of 47 s and 32.4 min. The continuous current at 100 °C is 4.54 A, 9% under ODrive's 5 A, because decision 006's assumed values are conservative.
- The interval covers the readings' noise only, so it is narrow on the simulator. On the rig, error from the model will dominate: the thermistor's position and lag, drift in the room's temperature, and the locked rotor. With the rotor locked, the phases carry unequal DC currents (one carries the full peak), so one phase runs hotter than in a spinning motor, which shares the loss evenly. Lee et al. note the same effect for their DC test. The rated temperature's 25 K margin to Lee et al.'s 125 °C covers this, as in decision 006.
- On the rig, the phase resistance should be the drive's own measurement (`motor.config.phase_resistance`, phase to neutral), and the motor should start at room temperature. After the first run on the BotWheel, the simulator's assumed thermal values can be replaced with measured ones.

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-C (thermal model, fit, continuous current), Table I. https://par.nsf.gov/servlets/purl/10297861
- Lee, U. H., et al. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080.
- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. https://doi.org/10.3390/act12080318
- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. https://doi.org/10.3390/act15060301
- IEC 60050-411, IEV 411-51-08, thermal equilibrium (temperature rises that vary by no more than 2 K per hour). https://electropedia.org/iev/iev.nsf/17127c61f2426ed8c1257cb5003c9bec/ba5c3e9e06d467edc12571ef00480249
- ODrive Robotics. Motor calibration parameters ("phase_resistance, where phase_resistance is the estimated phase-neutral resistance of your motor"). https://docs.odriverobotics.com/v/latest/articles/motor-parameters.html
- NBS (1966). *Copper Wire Tables*, Handbook 100: 0.00393 /K at 20 °C.
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
