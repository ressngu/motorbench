# 006. Safety layer and simulated motor temperature

- Status: Accepted
- Date: 2026-11-29
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Decision 004 named four safety layers: the physical E-stop, the ODrive's own limits and watchdog, the hub's watchdog (later), and a software layer with STOP (called the SafetyMonitor there). This decision designs the software layer.

The software layer is not a certified safety function: Python on a Windows PC can pause, and the procedures read the drive only about 10 times a second. The E-stop and the ODrive firmware stay the real protection. The software layer's jobs are to catch mistakes early, stop cleanly, and record why.

What can go wrong, and what catches it, outermost layer first:

| Hazard | Caught by |
| --- | --- |
| A typo, such as 50 A instead of 5.0 A | Settings check before the run (exists); the software layer refuses the command; ODrive `current_soft_max` |
| Too much current for too long, overheating the winding | Software current-time (I²t) and temperature limits; ODrive thermistor derating, then `MOTOR_OVER_TEMP` |
| The shaft lock slips during a locked-rotor test | Software speed limit; ODrive velocity limit |
| Regeneration pushes the bus voltage up | Software bus limit; brake resistor; ODrive overvoltage trip |
| The program hangs or crashes with current on | Only the ODrive watchdog, which puts the axis in idle |
| A person needs it stopped now | E-stop; the GUI's STOP (decision 004) |

The simulator also needs a motor temperature. It reports a fixed 25 °C, so temperature limits cannot be tested without hardware.

## Options

### Where the checks live

| Option | For | Against |
| --- | --- | --- |
| In each procedure | Obvious | Repeated in every test; easy to forget |
| A wrapper around the drive (`SafeDrive`) | Procedures do not change; same on the simulator and the rig; repeatable in tests | Sees the drive only when a procedure calls it |
| A thread that polls the drive | Checks even while a procedure is busy | Two threads share one drive; the simulated clock only moves when the procedure waits, so simulator tests stop being repeatable |
| ODrive firmware only | Fast (8 kHz) and independent of the PC | Does not know test-specific limits; cannot record why it stopped; not available until the hardware phase |

### What happens when a limit is crossed

| Option | For | Against |
| --- | --- | --- |
| Raise an error | Simplest | The drive stays on if the procedure mishandles the error |
| Disable the drive, then raise | The motor stops whatever the procedure does | A procedure that catches the error could carry on |
| Disable, raise, and latch until a new run | As above, and nothing can restart the motor in this run | A stopped run cannot be resumed |

### How long the current may exceed the continuous rating

| Option | For | Against |
| --- | --- | --- |
| A fixed time, such as 3 s above 5 A | Simple | Arbitrary between 5 and 15 A; ignores cooling between peaks |
| A first-order model of the winding (maxon's I²t) | Physical | Needs the winding's thermal time constant, which is not published for the BotWheel |
| An I²t budget from the continuous and peak ratings (Copley Controls) | Built from exactly the two numbers ODrive publishes; standard in servo drives; allows for cooling | A crude thermal model, so the temperature limit backs it up |

### Temperature: measured or estimated

| Option | For | Against |
| --- | --- | --- |
| Measured by the motor's thermistor | Real data from this motor, which is what the rig is for | Lags the winding's hottest spot |
| Estimated from current with a thermal model | No sensor lag | Only as good as its parameters, which are unknown until measured on the rig |

### Simulated temperature

| Option | For | Against |
| --- | --- | --- |
| Fixed 25 °C (current) | Nothing to do | Temperature limits cannot be tested in simulation |
| One-node model | Simplest | Cannot show the fast winding rise and slow housing rise Lee et al. (2019) measured |
| Two-node model (Lee et al., 2019, §II-C) | Matches measured behaviour; the same model the rig's thermal test will fit | Four parameters to assume until measured |

## Decision

- **`SafeDrive` wraps the rig's drive.** It is a `MotorDrive` (inheritance, so procedures use it like any drive) and has a `MotorDrive` (composition; Lecture 18, slide 10), which is the decorator pattern. It checks every command before sending it and every reading after receiving it.
- **A limit crossed disables the drive, raises `SafetyStopError` with the reason, and latches,** like an E-stop: until the run ends, only `disable()` and reads go through. Resetting means starting a new run. A stopped run is never resumed, because the motor's temperature and the trial order would no longer match a clean run. The reason reaches `run.json` through `record_run` (decision 005). Disabling removes torque and lets the motor coast (stop category 0 in IEC 60204-1), which suits a bench wheel with little inertia.
- **Limits come from the motor, and a test may tighten them but never loosen them.** The limits used are saved in `run.json`. (Added 2026-12-07: the motor's limits now come from its motor file, decision 024; the BotWheel's file holds the values below.)
- **Each software limit sits inside the matching firmware limit,** so the clean, recorded stop happens first and the firmware is the backstop.
- **A missing reading (NaN) counts as a trip.** NaN fails every comparison, so without this rule a dead thermistor would pass silently; ODrive users report thermistor readings stuck at NaN.

BotWheel limits, for a 36 V bus:

| Rule | Checked | Default | Basis |
| --- | --- | --- | --- |
| Peak current: larger commands are refused and never sent | Every command | 15 A | ODrive: 15 A peak (phase amplitude) |
| I²t: ∫(i² − 5²) dt ≤ (15² − 5²) × 3 = 600 A²s, using measured current; drains below 5 A, never below zero | Every reading | 5 A continuous, 15 A for 3 s | ODrive ratings and Copley's I²t method. Allows 3 s at 15 A, 8 s at 10 A, 25 s at 7 A, and any time at 5 A |
| Motor temperature, also checked before enabling | Every reading, `enable()` | 100 °C | Lee et al. assume a 125 °C maximum winding temperature (§IV-C); 25 K margin for thermistor lag and the locked-rotor hot spot |
| Speed | Every reading | 30 rad/s (286 rpm; corrected 2026-12-03 in the documentation PR, from 287) | Above the S1's no-load speed at 36 V (8.7 rpm/V × 36 V × 0.78 = 244 rpm); below 8.7 × 36 = 313 rpm, where the back-EMF reaches the bus voltage and the drive's diodes start to conduct, braking the wheel and charging the bus |
| Bus voltage | Every reading | 32–40 V | Above 38 V the brake resistor starts absorbing regeneration; it reaches full duty at 42 V (ODrive's suggested ramp, 36 V + 2 V to 36 V + 6 V). Stopping at 40 V leaves margin before it saturates; 32 V keeps the same 4 V margin below |
| Time between drive calls while enabled | Every call | 0.5 s | The layer sees only what it is shown. Procedures read every 0.1 s; this mirrors the ODrive watchdog |

- **At the I²t limit the test stops.** Copley's drives instead fold the current back to the continuous rating, but on a test rig a silently reduced current would make the test's data wrong.
- **The torque-constant test tightens speed to 2 rad/s,** because a locked rotor should not move (decision 001: "confirm the shaft is locked"). 2 rad/s is far above lock wind-up and encoder noise, and far below what a free wheel reaches within one reading. (Added 2026-12-07: every locked test now gets this limit from `TestProcedure`'s default, so a new locked test cannot leave it out.)
- **Temperature is measured** by the BotWheel's thermistor (NTC, 20 kΩ at 25 °C, β 3950 K), read through the S1. A model-based estimate can come later, once the rig's thermal test has measured this motor's parameters.
- **The simulator gets Lee et al.'s two-node thermal model** (§II-C, Fig. 2, Eq. 8):

```text
C_w · dT_w/dt = P − (T_w − T_h) / R_wh
C_h · dT_h/dt = (T_w − T_h) / R_wh − (T_h − T_a) / R_ha
P = 1.5 · i_q² · R(T_w),   R(T) = R_25 · (1 + 0.0039 · (T − 25 °C))
```

- Lee's third path, winding straight to ambient, is dropped: 9862 K/W, against 4.2 K/W housing to ambient, for their motor (Table I).
- 1.5 · i_q² · R is the copper loss of all three phases when i_q is the peak phase current (ODrive's convention). The total is the same at any rotor angle, but at standstill the phase currents are steady and one phase can carry the full peak current, twice the average phase's heat. The two-node model cannot see that hot spot; it is part of the 25 K margin.
- Resistance rises with temperature, so the heat grows as the winding warms (Lee §II-C). Copper's coefficient is 0.00393 /K at 20 °C (NBS Handbook 100); 0.0039 /K is used with ODrive's 0.8 Ω taken at 25 °C.
- Assumed parameters, until the rig's thermal test measures them: C_w = 120 J/K, C_h = 900 J/K, R_wh = 0.45 K/W, R_ha = 1.9 K/W, ambient 25 °C. Checks on them:
  - C_w is about 0.3 kg of copper at 385 J/(kg·K).
  - C_h is about the rest of the 2.2 kg wheel, mostly steel at about 450 J/(kg·K), kept low so the simulated motor heats faster rather than slower.
  - The total resistance, 2.35 K/W, is half that of Lee's smaller T-motor (4.7 K/W).
  - The current that settles at 100 °C is 4.5 A, close to ODrive's 5 A free-air rating.
- With these values the model's two time constants are about 47 s (winding) and 32 min (housing); 15 A takes about 40 s to reach 100 °C. The simulated thermistor reads the winding node, the worst case. (Corrected 2026-11-29 in the thermal-model PR: the first figures, 54 s and 40 min, were single-node estimates, R_wh · C_w and (R_wh + R_ha) · (C_w + C_h).)
- Forward Euler at the simulator's 1 ms step: the step is more than 40,000 times shorter than the fastest thermal time constant, so the error is negligible.

(Added 2026-12-14: The adapter enters `start_guard` to check the latch and issue the phase measurement start under the same lock as STOP. It releases the lock before waiting for completion, so STOP can still interrupt calibration (audits F77 and F97). While either drive is enabled, both drives' readings must be finite, within the rig's timestamp tolerance and within their temperature, speed and bus limits. A passive motor has no command deadline or commanded-current budget. With both drives off, idle display readings cannot trip the latch (audit F98).)

## How it is tested, and why

| Test | Why |
| --- | --- |
| Thermal model: steady state is T_a + P · (R_wh + R_ha) when resistance is held constant | Lee §II-C: steady-state temperatures are the heat flux times the thermal resistance |
| Thermal model: the winding's starting slope is P / C_w | Checks the 1.5 · i² · R power and the winding capacity |
| Thermal model: a hot winding heats faster at the same current | Resistance rises with temperature (Lee §II-C) |
| A command above 15 A is refused and never reaches the drive | Lecture 18, slide 16: a rejected command leaves the arm unchanged. Lecture 17, slide 8: test invalid input |
| Each reading limit trips (temperature, speed, bus voltage, NaN), using a mock drive that returns injected faults | Lecture 17, slides 9–10: inject faults that would never be created on the real machine, as in the over-temperature example |
| I²t trips after 3 s at 15 A and 8 s at 10 A, never at 5 A, and drains below 5 A | Matches the published ratings through Copley's method |
| After a trip, only `disable()` and reads work | The latch: stopped operations cannot restart until reset (ISO 13850, §4.1.1) |
| A gap over 0.5 s trips; a hot motor will not enable | Lecture 17, slide 8: test limits, faults and timeouts |
| A test can tighten the limits but not loosen them | A bug in a test's own limits must not silently remove the motor's protection |
| Simulator: the torque-constant test completes with all limits active | No false trips on a valid test |
| Simulator: the torque-constant test on an unlocked rotor stops at its first reading, and `run.json` says why | Lecture 17, slides 16–18: a simulator test finds the problem "before the motor does" |
| Simulator: a motor that starts hot stops on temperature | Back-to-back runs on a hot motor |

## Consequences

- `record_run` wraps the drive in `SafeDrive` for every recorded run, so no recorded test runs without limits. Unit tests that call `run()` directly on mocks are unaffected.
- The GUI's STOP (PR G) uses the same trip, so a manual stop latches too. `SafeDrive` holds the lock that decision 004 asks for, so STOP cannot interleave with a test command.
- Decision 005 suggested reporting stops as events. That is not needed: the error already reaches `run.json`, and the GUI's worker will catch it.
- Running above the ratings, for example for a peak-torque curve, will need a deliberate, recorded override: a later decision.
- Hardware phase: set the ODrive's limits outside the software's:
  - motor thermistor `r_ref` 20 kΩ, `beta` 3950; `temp_limit_lower` 105 °C and `temp_limit_upper` 120 °C (derating between them, then `MOTOR_OVER_TEMP` at 125 °C, Lee's maximum);
  - `current_soft_max` 15 A, with `current_hard_max` above it;
  - `vel_limit` above 30 rad/s (4.8 turn/s), with `enable_torque_mode_vel_limit` on. In the simulator, which has no such limit, a free wheel reached 90 rad/s before the first reading;
  - overvoltage trip above 42 V; brake resistor ramp 38–42 V;
  - watchdog on, with `watchdog_timeout` longer than 0.5 s.
- When the rig gets a second drive (the absorber), a trip must disable both. (Designed 2026-11-30 in decision 007: both drives share one latch.)
- Simulated Kt results do not change: temperature does not feed back into torque in the simulator.
- Pull requests: PR E adds the thermal model; PR F adds `SafeDrive`, the limits and the `record_run` wiring; PR G is the GUI.

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. §II-C, Fig. 2 and Eq. 8, p. 8021; Table I, p. 8024; §IV-C, p. 8025 (pp. 21, 24 and 25 of the combined PDF).
- ODrive Robotics. ODrive Motors (BotWheel ratings, thermistor, maximum modulation depth). https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html
- ODrive Robotics. BotWheels product page (mass, thermistor R25 and β). https://shop.odriverobotics.com/products/botwheels
- ODrive Robotics. Hardware configuration (thermistor derating, bus trip levels, brake resistor ramp). https://docs.odriverobotics.com/v/latest/manual/hardware-config.html
- ODrive Robotics. API reference (watchdog, current and velocity limits). https://docs.odriverobotics.com/v/latest/fibre_types/com_odriverobotics_ODrive.html
- ODrive community forum. "Motor_thermistor.temperature always NaN despite valid ADC on GPIO1 (fw 0.6.11)". https://discourse.odriverobotics.com/t/motor-thermistor-temperature-always-nan-despite-valid-adc-on-gpio1-fw-0-6-11/13927
- Crumlish, D. (2024, May 28). Protecting motors against overload conditions using "I squared T" methods. *Machine Design* (Copley Controls). https://www.machinedesign.com/mechanical-motion-systems/article/55042920/copley-controls-protecting-motors-against-overload-conditions-using-i-squared-t-methods
- maxon. I²t motor protection (EPOS4). https://support.maxongroup.com/hc/en-us/articles/4412763373970
- ISO 13850:2006 (since replaced by the 2015 edition). Safety of machinery: emergency stop, principles for design. §4.1.1.
- IEC 60204-1. Safety of machinery: electrical equipment of machines. Stop categories (category 0: immediate removal of power), summarized by Schneider Electric. https://www.se.com/us/en/faqs/FA122781
- National Bureau of Standards (1966). *Copper Wire Tables*, Handbook 100, §1.1(b), p. 4: 0.00393 /K at 20 °C.
- Incropera, F. P., et al. *Fundamentals of Heat and Mass Transfer*, Table A.1 (specific heats).
- Gamma, E., Helm, R., Johnson, R., & Vlissides, J. (1994). *Design Patterns*. Decorator.
- Gao, J. (2026). MECH 410G Lecture 17, slides 8–10 and 16–18; Lecture 18, slides 10 and 16.

---

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
