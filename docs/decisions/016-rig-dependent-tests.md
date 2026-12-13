# 016. Rig-dependent tests: the electrical model and the plan

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The tests still missing from the papers and the rig plan all need the rig, or a number the simulator cannot give yet:

- **Phase resistance, inductance and Km** (Lee et al., 2019, Table I; rig plan B1).
- **Efficiency map and torque–speed envelope** (Lee et al., 2019, Sec. II-A; Hsieh et al., 2023; rig plan C1 and C2). The envelope would also give the nominal speed that BWPI and UBUL need (decision 015).
- **Current-loop response** (Torres et al., 2026, LR-1 and LR-2; Lee et al., 2019, Sec. II-D; rig plan D1).
- **Cradle calibration and resonance** (rig plan A1 and A2). Every torque interval leaves out the cradle's calibration (decision 009).
- **Drag with the phases shorted** (rig plan B4).

Every test so far has three parts: an interface the rig's hardware implements, a simulator with the physics the test needs, and a software-in-the-loop test against a model (Lecture 17, slides 16–18). On rig day only the adapter is new. For these tests, the simulator lacks three things: the motor's voltages while the drive is on, a way for a test to ask the operator to do something, and a cradle with its own errors and dynamics.

What ODrive provides, from its documentation:

- The drive measures phase resistance and inductance during motor calibration: it raises a DC voltage until `calibration_current` flows, then applies a square wave. Both values are line-to-neutral (`phase_resistance`, `phase_inductance`).
- `current_control_bandwidth` sets the current loop's PI gains from R and L, "to create a critically-damped controller with a -3dB bandwidth at this frequency". Two options, `bEMF_FF_enable` and `wL_FF_enable`, feed the back-EMF and the R and ωL terms forward.
- The drive reports `ibus`, the DC bus current, positive while it draws power, and the motor's `electrical_power` and `mechanical_power`. Over CAN they come in `Get_Bus_Voltage_Current` (0x017) and `Get_Powers` (0x01d), both off by default.
- ODrive's staff give the S1 a 78% modulation depth limit, "effectively the maximum utilizable percentage of DC bus voltage". Decision 006 used it for the S1's no-load speed, 244 rpm at 36 V.

## Options

### How the simulator models the motor's electrics

| Option | For | Against |
| --- | --- | --- |
| A circuit model: R-L phases, ODrive's PI current loop and the back-EMF, at the drive's 8 kHz | Closest to the drive | Without the feedforwards, the back-EMF disturbs the current loop and changes every result in decisions 012 to 015; eight steps for each one now |
| The present first-order current loop, plus the voltage it needs, a voltage limit and the bus power | With both feedforwards on, ODrive's current loop is that lag; results within the limit do not change; steady state is exact | The voltage the inductance takes while the current changes (L di/dt) is left out, so transients at the limit are approximate; the rig must run with both feedforwards on |

### The voltage limit

| Option | For | Against |
| --- | --- | --- |
| V_bus / √3, space-vector modulation's limit (Microchip AN2590, Sec. 1.7), which ODrive's `mod_magn_max` of √3/2 gives for an ideal inverter | The textbook value | The S1 does not reach it |
| 78% of that, the S1's modulation depth | What the S1 reaches, and decision 006's no-load speed | ODrive says a future firmware will lift it |

### Where the bus current comes from

| Option | For | Against |
| --- | --- | --- |
| A new reading, `ibus_a`, from `Get_Bus_Voltage_Current` | One reading each period, like the others; the same message gives the bus voltage the safety layer checks | Every reading and CSV gains a column |
| `Get_Powers` | The drive computes it | It is the motor's electrical power, not the supply's, so it misses the drive's own losses, which Hsieh et al. (2023, Eq. 2) include |
| A separate power meter | Independent of the drive | More hardware |

### How a test asks the operator to act

| Option | For | Against |
| --- | --- | --- |
| Text in the status bar and a Continue button | Simple | The simulator cannot act on text, so the test cannot run in software-in-the-loop tests |
| Steps as data: the test hands an `Operator` a step, the instruction and what it changes (such as 1 kg hung 150 mm out). The window shows it and waits for Continue; the simulated operator applies it to the bench. | One test runs on both; tests can check what was asked | A new interface, and the worker waits on the window |

### How the cradle's calibration reaches torque results

| Option | For | Against |
| --- | --- | --- |
| Each analysis corrects its torque | No new code path | Every test must remember to |
| A `CalibratedTorqueSensor` around the cradle, as `SafeDrive` wraps a drive (decision 006), built from the latest calibration run. `run.json` names the calibration, and the datasheet adds its uncertainty to the intervals. | One place, and every torque test gets it | A run made before a calibration stays uncorrected |

## Decision

- **The electrical model, in this pull request.** The simulated drive keeps its first-order current loop. Each 1 ms step it also holds the current within what its largest phase voltage can drive at the shaft's speed. With i_d held at zero, (R i + e)² + (ω_e L i)² ≤ V², where e = Kt ω / 1.5 is the phase back-EMF's amplitude, ω_e the electrical speed and R the resistance at the winding's temperature. V is 78% of V_bus / √3, 16.2 V at 36 V. The speed loop's anti-windup uses the same range.
- **Bus current.** The drive reports the bus current: the motor's power, Kt i ω + 1.5 i² R, over the bus voltage, so negative while the motor brakes. The simulated drive itself loses nothing. With the drive off, it is zero. `DriveState` gains `ibus_a`, last so that nothing else moves, and the run folder's readings gain the column.
- **On the rig.** Turn on `bEMF_FF_enable` and `wL_FF_enable`, so the drive's current loop is the simulator's. Send `Get_Bus_Voltage_Current` every 10 ms. The encoder, current and command messages of both drives at 1 ms already take about 6,000 frames/s, three quarters of 1 Mbit/s, so the bus message at 1 ms would not fit. Efficiency is measured at steady points, so 10 ms is enough.
- **The follow-up tests, one pull request each, listed in the order they run when the rig is commissioned:**
  1. **Operator steps and cradle calibration (A1)**, following EURAMET cg-14: preload three times to the top torque, then at least five steps from 20 to 100%, rising and falling. It runs in each direction, since the cradle measures both. It reports the zero, repeatability, reversibility, fit error and resolution, combined to an expanded uncertainty with k = 2. Its result corrects every torque reading through `CalibratedTorqueSensor`. (Added 2026-12-04: decision 018 adds the operator steps and the calibration; `CalibratedTorqueSensor` follows.) (Added 2026-12-04: decision 019 adds `CalibratedTorqueSensor`.)
  2. **Phase R and L:** a `MotorDrive` method runs the drive's own motor calibration and returns R and L. R is corrected to 25 °C, and the datasheet adds the motor constant Km, as in Lee et al.'s Sec. IV-E. (Added 2026-12-04: decision 017 implements this. Corrected the same day: Km is in Lee et al.'s Sec. IV-E, not their Table I.)
  3. **Torque–speed envelope and efficiency map**, in the loaded configuration. The absorber holds each speed while the motor sweeps its current, as Hsieh et al. (2023, Sec. 2.2) did. Output is the cradle's torque times the speed; input is the bus voltage times the bus current (their Eq. 2 and 3). The envelope gives a measured nominal speed, which completes BWPI and UBUL (decision 015). (Added 2026-12-04: decision 020 implements this, with a top current of 6 A that the absorber can hold.)
  4. **Drag with the phases shorted (B4)**, in the driven configuration, with the operator shorting the phases. With the phases shorted, the current is the back-EMF over the phase impedance (Roboteq), and the drag is 1.5 p ψ² ω_e R / (R² + (ω_e L)²). It peaks at ω_e = R/L, about 300 rpm and 11.8 N·m for the BotWheel's published values. (Added 2026-12-04: decision 021 implements this up to 60 rpm, where the shorted current reaches the continuous current, and gets Km and L/R from it.)
  5. **Cradle resonance (A2):** a random current, with the response estimated as Lee et al. (2019, Sec. II-B-2) did, by spectra with a coherence threshold. It needs a cradle model with its own dynamics. (Added 2026-12-06: decision 022 implements this, with H1 and a mass-on-a-spring fit.)
  6. **Current-loop response**, with the ODrive CAN adapter. How to drive the current at up to 1500 Hz is still open: the S1's datasheet lists no analog input and calls its isolated pins digital-only, and ODrive's 8 kHz firmware oscilloscope is barely documented. The AD3 and the ACS724 stay the plan until the hardware shows otherwise. (Added 2026-12-06: decision 023 adds LR-1, the current steps, read by a probe on a phase lead; LR-2's sweep waits for a current reference faster than CAN.)

## How it will be tested, and why

| Test | Why |
| --- | --- |
| Locked, the speed loop reaches the 15 A limit | The current limit, with no back-EMF in the way |
| A free shaft tops out just under 0.78 × 8.7 rpm/V × 36 V = 244 rpm | The voltage limit, against decision 006 |
| At rest the current range is ±V/R; turning, a driving current gets less than a braking one, and both need exactly V | The range |
| Off, the bus carries nothing; locked, it carries the copper loss | The bus current |
| Simulator: the absorber holds 22 rad/s while the motor asks for 15 A, and the motor holds the voltage-limited current within 1%; asking for −5 A brakes in full; the bus carries the shaft's power plus the copper loss, negative while braking | The whole chain, against closed forms written apart from the simulator (Lecture 17, slides 16–18) |
| Every test's summary, at its defaults with seed 1, is the same before and after | No result already documented changes |

## Consequences

- One pull request: this decision, the electrical model, `ibus_a`, the documents and the tests. The window gains no test, so the version stays.
- No documented result changes: every test's summary is bit-identical. The loaded position step comes closest to the limit: 16.08 of 16.21 V, overshooting to 22 rad/s with 2.4 A against the load. On the rig, a bus at the safety layer's 32 V floor (14.4 V) or a hot winding would cap that step's speed, and its rise time would show it.
- Under its own power, the simulated BotWheel can no longer pass its no-load speed, 244 rpm, below the safety layer's 30 rad/s (286 rpm). Only the absorber can turn it faster.
- Runs as fast as possible take up to a quarter longer: the thermal test, 10 s before and 13 s now. At 1× nothing changes.
- On the rig, the drive's own losses add to the bus current, so the efficiency map will be the drive's and the motor's together, as Hsieh et al.'s drive efficiency is.
- Because L di/dt is left out, the simulated current changes faster near the limit than the rig's will.

## References

- ODrive Robotics. API reference (`phase_resistance`, `phase_inductance`, `current_control_bandwidth`, `bEMF_FF_enable`, `wL_FF_enable`, `ibus`, `electrical_power`, `mod_magn_max`). https://docs.odriverobotics.com/v/latest/fibre_types/com_odriverobotics_ODrive.html
- ODrive Robotics. Motor calibration parameters. https://docs.odriverobotics.com/v/latest/articles/motor-parameters.html
- ODrive Robotics. CAN protocol (`Get_Bus_Voltage_Current`, `Get_Powers`). https://docs.odriverobotics.com/v/latest/manual/can-protocol.html
- ODrive Robotics forum. "Motor runs 25% slower with ODrive S1 than with an average ESC controller", staff reply (78% modulation depth). https://discourse.odriverobotics.com/t/motor-runs-25-slower-woth-odrive-s1-than-with-a-average-esc-controller/14106
- ODrive Robotics. S1 datasheet (isolated IO digital only). https://docs.odriverobotics.com/v/latest/hardware/s1-datasheet.html
- Microchip. AN2590, Sensorless FOC for PMSM using Reduced Order Luenberger Observer, Sec. 1.7 (space-vector modulation reaches V_bus / √3). https://onlinedocs.microchip.com/oxy/GUID-94F279C6-1342-4E97-B4A0-AEBFA48CEF3D-en-US-3/GUID-E0374F7B-82D5-4E1D-99FF-232D7E90FAF5.html
- EURAMET (2007). Guidelines on the calibration of static torque measuring devices, cg-14 v.01. Sec. 4.4 (procedure), Sec. 5 (uncertainty). https://www.euramet.org/Media/docs/Publications/calguides/previous_versions/EURAMET-cg-14.01_Static_Torque_Measuring_Devices.pdf
- Roboteq. Calculating the motor dynamic braking 3-phase short current. https://roboteq.freshdesk.com/support/solutions/articles/70000681905-calculating-the-motor-dynamic-braking-3-phase-short-current
- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. Sec. 2.1, Sec. 2.2 (Eq. 1–3). https://www.mdpi.com/2076-0825/12/8/318
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-A, II-B-2, II-D, Table I. https://par.nsf.gov/servlets/purl/10297861
- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.2 (LR-1, LR-2). https://doi.org/10.3390/act15060301
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
