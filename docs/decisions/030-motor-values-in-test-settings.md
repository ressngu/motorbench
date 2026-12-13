# 030. Motor values in test settings

- Status: Accepted
- Date: 2026-12-08
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Decision 024 moved the BotWheel's published values and safety limits into a motor file, and left every test's settings at the BotWheel's values: "for another motor, the operator sets them in the form". The audit found three ways that goes wrong:

- **A hidden setting (F2).** The back-EMF test's pole pairs, 15, is not in the form, so another motor's electrical frequency, and with it the fundamental, Kt and THD, would be computed with the BotWheel's.
- **Conventions in free text (F7).** The file states Kt "phase amplitude" and Kv "line-to-line amplitude" as notes. A maker who publishes Kt per rms amp, or R line to line, would be compared with a value √2 or 2 times off, and nothing would say so. The file also has no entry for the drive encoder's counts, a gear ratio or the thermistor.
- **A Kt nobody checks (F29).** The inertia and friction test turns current into torque with a Kt setting, the published 0.951 N·m/A by default. J, both frictions, BWPI and the cogging's drag correction all scale with it, and the datasheet does not name it.

The form's limits also carry the BotWheel: the phase and thermal currents stop at 5 A and the current step at 15 A, its ratings. For a larger motor they are too low; for a smaller one they protect nothing.

## Options

### Where a motor's values come from

| Option | For | Against |
| --- | --- | --- |
| The operator types them into each form, as now | Nothing to build | Five settings in seven tests; one missed, such as a hidden one, makes a wrong result that looks right |
| Each setting that belongs to the motor names the motor value it starts from; the window fills it from the motor file | Set once, in the file; the form still lets the operator change it; the BotWheel's defaults come out the same | Each such setting needs its rule written down, such as half the continuous current |
| Each test reads the motor file itself | No form step | The tests would depend on files, and a run's settings would no longer say everything it used |

### Conventions

| Option | For | Against |
| --- | --- | --- |
| Require the maker's values already in motorbench's conventions | Simplest loader | The operator converts by hand, the error F7 is about |
| Each convention-bearing value states its convention from a fixed list, and the loader converts it | The file says what the maker said; a wrong or missing convention is refused; the datasheet shows what was converted | A short list to keep |

### The Kt behind the inertia and friction test

| Option | For | Against |
| --- | --- | --- |
| Rescale J and the frictions on the datasheet by measured over set Kt | Corrects runs already made | The run folder and the datasheet would disagree; the correction hides which Kt the run used |
| Start the setting from the latest torque-constant run on this bench and motor, and name it on the datasheet beside the measured Kt | The run uses the best Kt available and says so; nothing is rescaled after the fact | A run made before the torque test keeps the published Kt, which the datasheet then shows |

## Decision

- **A setting may name its motor value.** `param(..., motor=FromMotor(name, scale, offset))` gives the motor value a setting's default comes from, and `TestWithSettings.for_motor()` fills each one. The window builds each form from the motor file's values. With the BotWheel's file every default comes out as it was, which a unit test checks for all 18 tests.

  | Test | Setting | From the motor file |
  | --- | --- | --- |
  | Torque constant | 11 currents and the current limit | Minus to plus the continuous current, as Lee et al.'s 1 A steps span the BotWheel's 5 A |
  | Torque constant | Pole pairs; angle resolution | Pole pairs; 360° over the drive encoder's counts |
  | Phase R and L | Calibration current | Half the continuous current, as ODrive advises |
  | Back-EMF, shorted drag | Pole pairs | Pole pairs; the back-EMF test's is now in its form (F2) |
  | Thermal | Heating current; highest temperature; resistance; rated temperature | 70% of the continuous current; 10 K under the temperature limit; the phase resistance; the temperature limit |
  | Inertia and friction | Torque constant | Kt, or the latest measured Kt (below) |
  | Efficiency map | Continuous current | The continuous current |
  | Current step | Top current | The peak current |
  | Rig checks | Expected Kt; expected back-EMF constant | Kt; 60 / (2π Kv) |

  The speeds, frequencies and amplitudes stay the protocols': they suit the BotWheel and the absorber, and the safety layer bounds them for any motor. Making them shares of a rated speed waits for a motor file that has one.
- **The motor's limits bound its settings.** A setting taken from the continuous or peak current or the temperature limit may be set lower, never higher: a run whose setting is above the motor's limit is refused before its folder is made, with the setting and the limit named. The form's own limits become wide sanity bounds, 50 A for currents.
- **Conventions are stated and converted.** Kt (`per peak amp` or `per rms amp`), Kv (`line-to-line peak` or `line-to-line rms`), and R and L (`phase to neutral` or `line to line`) each give their convention, and the loader converts them to motorbench's: Kt per rms amp over √2, Kv the same, R and L line to line over 2. The datasheet lists any value it converted, with what the maker published.
- **The file says what the tests need.** Pole pairs, Kt, Kv and the phase resistance must be published, or estimated and noted. A `[motor]` table gives `encoder_counts`, the drive encoder's counts a turn; `gear_ratio`, which must be 1, since every test assumes the motor turns the shaft itself; and `thermistor`, which must be true, since the safety layer stops a run without the winding's temperature (decision 006).
- **The measured Kt where there is one.** The window starts the inertia and friction test's Kt, and the locked rig check's, from the latest completed torque-constant run on the same bench and motor; without one, from the motor file. The datasheet names the inertia run's Kt setting and how far it is from the measured Kt.
- **Every run names its motor file** by name and SHA-256, and the versions of the packages it ran on (audit item DAT-4).

## Consequences

- No simulated result changes: every run folder at the defaults is byte-identical, and the datasheet gains one sentence, on the inertia run's Kt: 0.951 N·m/A, 0.0099% from the measured 0.95109 ± 0.00080. The driven rig check's expected back-EMF constant was 1.0977 V·s/rad, rounded wrongly from 60 / (2π × 8.7) = 1.09762; it is now 1.0976, and the check's result does not move.
- The BotWheel's file gains its conventions and a `[motor]` table, from ODrive's table: "Hall Sensors + 3200CPR Incremental Encoder" and "NTC 20k 3950".
- A motor file written for decision 024 must add its conventions and `[motor]` table; the loader says which entry is missing.
- The form no longer refuses 6 A in the phase or thermal test for the BotWheel; the run is refused instead, before anything moves, with the motor's limit named.
- The simulator still models only the BotWheel (F10).

## References

- ODrive Robotics. ODrive Motors, BotWheel table ("All voltage units are line-line amplitude", "All current units are phase amplitude"; pole pairs; phase-neutral R and L; "NTC 20k 3950"; "Hall Sensors + 3200CPR Incremental Encoder"). https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html
- ODrive Robotics. Motor calibration parameters (a calibration current of "around 50% of the motor's continuous current", as decision 017 quotes). https://docs.odriverobotics.com/v/latest/articles/motor-parameters.html
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-B-1 (−5 to 5 A in 1 A steps).
- Decisions 006 (safety layer), 009 (datasheet), 011 (thermal test), 013 (inertia and friction), 024 (motor files) and 027 (rotor angles).
- `conventions.md`, the conventions register.

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
