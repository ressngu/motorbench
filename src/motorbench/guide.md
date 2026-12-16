# motorbench guide

The "?" button beside the test in the window opens this guide at the chosen test ([decision 033](../../docs/decisions/033-setup-choice-guide-and-signals.md)). The guide begins with three general pages, which describe the purpose of motorbench, the rig-day workflow and the Signals view. Each setup then follows in the window's order, together with the pages of its tests. Every simulated result below comes from the simulated BotWheel at the default settings and seed 1, and it is compared with the values built into the simulator.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.

## About motorbench

A motor's datasheet is a starting point and not a measurement of a particular motor. ODrive describes its own BotWheel figures as approximate, and [Lee et al. (2023, Sec. III-A2)](https://arxiv.org/abs/2310.00080) measured a line-to-line back-EMF 5 to 10% above the value implied by a datasheet. A robot designed from such figures inherits their error. [Torres et al. (2026)](https://doi.org/10.3390/act15060301) also report that actuator characterization lacks reproducible methods, which makes results difficult to compare between laboratories.

motorbench runs sixteen published tests and two rig checks. It saves every run in a folder that records exactly how the run was made, and it builds a datasheet that reports 95% intervals where the data support them and compares independent estimates.

### Purpose of building the software before the rig

Every test communicates only through interfaces, such as a motor drive, a torque sensor, an encoder and a voltage probe ([decision 001](../../docs/decisions/001-interfaces.md)). A simulated BotWheel serves those interfaces today. Because the simulated motor is known exactly, each test is verified against the true values. Agreement with the known torque constant checks the combined protocol and analysis under the simulated conditions (Lecture 17). A single interval cannot establish coverage over repeated runs. On the rig, only the device adapters are new. The tests, the analyses, the safety layer, the run folders and the datasheet arrive already tested, so time on the rig is spent measuring the motor rather than correcting code.

### Present scope

The default simulated results agree with the reference values within the stated test tolerances ([the audit](../../docs/audit.md), RES-3). They do not yet describe the real BotWheel. That measurement is planned for January, and [the hardware phase](../../docs/hardware-phase.md) lists the work that remains.

## Rig-day workflow

The window lists the setups in the order in which a new rig is commissioned ([decision 026](../../docs/decisions/026-test-groups-in-the-window.md)), and [the hardware phase](../../docs/hardware-phase.md) describes each step in full. Working from the top changes the rig as little as possible, and every test that depends on the cradle's calibration follows the calibration.

### Working in the window

The guide opens at the selected test. Use Ctrl+F to search the current page, including its tables and references. Enter or F3 moves to the next match. Shift+F3 moves back. The arrows repeat the search in either direction. Drag the divider to give a figure more space. Reopen the guide with "?" to return to the selected test.

The top bar identifies the bench and unit. A source note names the motor file or the dated run supplying the initial K<sub>t</sub>. A rig check lists each measurement with its band and verdict. Open the folder in the window to review the same table. During operator steps, the time estimate pauses until Continue ([decision 038](../../docs/decisions/038-operator-steps-and-checks.md)).

A setup counts complete tests for the selected unit. A mark identifies the latest attempt as complete, incomplete and stopped, failed, in need of review or not yet run. The tooltip gives the folder and date. Before Start, check the warnings below the settings. The locked rig check covers the early setups and the driven check covers both absorber setups. Without calibration, torque is uncorrected. Without measured K<sub>t</sub>, the motor file supplies the default. These warnings leave Start available ([decision 037](../../docs/decisions/037-test-status-and-readiness.md)).

### Choosing the motor

For another motor of the same model, keep the motor file and add a distinct unit. For a different model, open the arrow beside the motor name and choose "New motor file…". Record the source, electrical conventions, encoder counts and limits. The file requires direct drive and a winding thermistor. The simulator can run only the ODrive BotWheel. Other files can be prepared for the rig.

Select the motor file and unit before the first check. "Add unit…" records an ID and an optional label. The datasheet and inherited K<sub>t</sub> use only that unit on the matching bench and motor file. Older runs remain unassigned ([decision 035](../../docs/decisions/035-motor-units.md)).

"Open run…" displays a saved result and plot. Readings are blank. Check the recorded settings and any differences in the motor and rig files before "Run again". The repeat uses the present limits and calibration. "Reset to defaults" leaves review and resets the selected test. The next launch restores the last selection and form edits. Start with `--fresh` to leave the session untouched ([decision 036](../../docs/decisions/036-saved-runs-and-session.md)).

A fresh window opens on "1. Check and calibrate", with "Rig check, locked" selected. The form shows the range allowed by the setting, motor and rig. A tooltip explains each narrower limit. Start checks the settings again. In saved results, Full-size plot opens the original figure. The guide and Signals leave the run controls visible. Closing an active test offers Keep running or Stop and close. STOP and Esc remain available. After a run, "Last readings" identifies the final values and "Open last run" opens the saved folder.

### Before the rig day

Write the device adapters, the rig file and, for a motor other than the BotWheel, its motor file. On the rig's computer, measure the loop timing with `scripts/measure_timing.py`, align the devices' clocks and time the STOP button.

### On the rig day

1. **Interlocks and direction.** Confirm that a locked test is refused with the shaft lock removed and that a free test is refused with the guard open. Record the positive direction of rotation in the rig file.
2. **Check and calibrate.** Run the locked rig check and correct any failure before continuing. Then run the cradle calibration with its masses, and the cradle resonance, whose flat band sets the bandwidth of the cogging test.
3. **Rotor locked.** Run the torque constant, the phase resistance and inductance, and the current-loop step. Run the thermal model last, because it leaves the motor hot.
4. **Shaft free.** Run the speed loop, the position loop, and the inertia and friction test.
5. **Absorber turning the motor.** Run the driven rig check, then the back-EMF constant, the cogging torque and the drag with the phases shorted.
6. **Absorber loading the motor.** Run the loops under load, the disturbance rejection and the efficiency map.
7. **Datasheet.** Press "Make datasheet". The printable sheet combines only completed tests for this unit, motor file and matching rig across the required setups. Expand Recorded settings below each figure to check its conditions. The rig provides no true values, so the cross-checks carry the weight. K<sub>t</sub> from the torque test and K<sub>t</sub> from the back-EMF, and K<sub>m</sub> found in two ways, should agree with |E<sub>n</sub>| ≤ 1 ([ISO 13528:2015](../../docs/references.md), §9.7).

A test that needs a change at the rig, such as hanging masses or relocking the rotor, states the change in a numbered panel above Continue and waits for Continue.

## Signals view

The Latest values tab gives the full commands, responses and counts. The Connections tab shows the links and abbreviates long values. The "Signals…" button beside the live readings opens a diagram of the rig. The computer appears on the left and each board of the rig on the right, joined by the link that reaches it. The ODrive S1 is reached over CAN at 1 Mbit/s, the hub (STM32) that reads the load cells, the shaft encoder and the interlocks over USB serial, and the Analog Discovery 3 that samples the voltage and current probes over USB. Each board lists its devices with the last command sent to each, the last reading it returned, and the number of each since Start.

Two arrows on each link show the direction of the traffic. The upper arrow carries commands to the board and the lower arrow carries readings back. An arrow is highlighted while messages pass along it, so the diagram shows which devices a test is using at each moment. A dashed board was unused in the most recent run. Opening a saved run does not replay live traffic.

The diagram shows how the program meets the rig. A test never knows which device serves it, because it calls an interface ([decision 001](../../docs/decisions/001-interfaces.md)), and the run places its safety layer between the test and the device ([decision 006](../../docs/decisions/006-safety-layer.md)). The view records the calls below the safety layer, so it shows what actually reaches each device. The simulator serves those calls today. On the rig, each board's adapter carries the same calls over the link shown, and the tests do not change ([decision 034](../../docs/decisions/034-guide-format-and-signals-diagram.md)).

Commands and readings appear in the units of the live readings. Each adapter converts them to its device's own units, such as turns per second for the ODrive.

## Check and calibrate

**Rig configuration.** The rotor is locked to the frame for the locked rig check and the cradle resonance. For the cradle calibration, the shaft is free and both drives are off.

These tests come first on a new or rebuilt rig. The rig check finds mistakes in wiring, sign, scale and timing before any result depends on them. The calibration finds the cradle's true sensitivity, which corrects every later torque result ([decision 019](../../docs/decisions/019-applying-the-cradle-calibration.md)). The resonance test finds the fastest torque change the cradle can follow, which bounds what the cogging and current-step tests can resolve.

## Rig check, locked

Verifies that the devices of the locked setup are wired, scaled and timed as the tests assume.

### Purpose

The check describes the rig rather than the motor. A reversed cradle, a wrongly entered arm length, a current read as rms instead of peak, or a data stream on a different clock would each corrupt every later result without any visible sign. This check fails explicitly instead ([decision 025](../../docs/decisions/025-rig-checks.md)).

### Procedure

The check times the clock over a 0.5 s wait. It confirms that the drive's readings and the cradle's samples carry the run's clock, that the drive reports a plausible idle temperature between 5 and 50 °C, that the cradle samples at 1 kHz, and that the cradle reads zero after taring. The drive then holds 1 A in each direction. The drive's current must follow the command within 5%, and the cradle's torque divided by the current must equal the expected torque constant, with the same sign, within 30%. Each of the eleven checks reports its measured value and the band it had to fall within. The check takes about 10 seconds.

### Rig setup and signals

The rotor is locked and the absorber is uncoupled. The program sends a tare to the cradle, and it sends enable, ±1 A and disable to the motor's drive. It reads the drive's current and temperature and the cradle's torque samples.

### Simulated result

All eleven checks pass, with the values below. The unit tests build one fault for each check, such as a clock whose waits run long, a drive whose temperature reads 0 °C, or a cradle that was never tared, and each fault fails its own check and no other ([the audit](../../docs/audit.md), TST-4).

| Check | Simulated value | Accepted band |
| --- | --- | --- |
| The clock over a 0.5 s wait | 0.5 s | 0.495 to 0.55 s |
| Drive's reading before the clock's now | 0 s | 0 to 0.05 s |
| Motor's drive's temperature at rest | 24.89 °C | 5 to 50 °C |
| Cradle's sample rate, times in order | 1000 Hz | at least 900 Hz |
| Cradle's newest sample before the clock's now | 0 s | 0 to 0.05 s |
| Cradle's block for 1 s | 0.999 s | 0.95 to 1.05 s |
| Cradle at rest after taring | 0.0004848 N·m | −0.04755 to 0.04755 N·m |
| Drive's current at +1 A | 0.9958 A | 0.95 to 1.05 A |
| Cradle's torque per amp at +1 A | 0.9364 N·m/A | 0.6657 to 1.236 N·m/A |
| Drive's current at −1 A | −1.006 A | −1.05 to −0.95 A |
| Cradle's torque per amp at −1 A | 0.9265 N·m/A | 0.6657 to 1.236 N·m/A |

### References

- [Decision 025](../../docs/decisions/025-rig-checks.md), which gives each check's band and its reason.

## Cradle calibration

Determines the cradle's true sensitivity and its uncertainty, so that every torque read through the cradle can be trusted.

### Purpose

The calibration governs every result measured as a torque, including K<sub>t</sub>, the cogging, the drag and the efficiency. Load cells, the arm and their mounting can each be in error by a few percent. The calibration measures the cradle against known masses on a known arm, and every later torque test reads through it ([decision 019](../../docs/decisions/019-applying-the-cradle-calibration.md)). Its expanded uncertainty W joins the intervals of those tests on the datasheet.

### Procedure

The shaft carries nothing and both drives stay off. The operator fixes the calibration arm to the cradle and hangs the masses that the operator panel requests, pressing Continue after each. The test loads the top mass three times and then runs two series on each side of the arm, rising in five equal steps and falling again, and it reads the cradle after each step settles. The sensitivity is the slope of the zeroed readings against the torque of the masses, fitted through zero. The zero error, repeatability, reversibility and fit error then combine into W. The test takes about 15 minutes in addition to the time needed to hang the masses.

### Rig setup and signals

The shaft is free, both drives are off, and the calibration arm is fixed to the cradle. The program requests each mass from the operator and reads the cradle's torque samples after each step. It does not tare the cradle: each series is zeroed by its own unloaded reading.

### Simulated result

The sensitivity is 0.999994 ± 0.000017 for positive torque and 1.00000 ± 0.00001 for negative torque, against 1 in the simulator, and W is 0.081%.

![Cradle calibration, simulated run](guide_figures/calibration.png)

*Deviation of each reading from the fitted sensitivity for the rising and falling series on each side of the arm (top), and the expanded uncertainty W at each load (bottom).*

### References

- EURAMET (2007), cg-14, Sec. 4.4 for the preloads and series, 4.4.6.7 for the fit through zero, and 5 for the uncertainty.
- DIN 51309, through [Weidinger et al. (2023)](https://doi.org/10.5281/zenodo.8112428), Sec. 2.3.
- OIML R 111-1 (2004), Table 1, for the tolerance of the masses.
- [Decision 018](../../docs/decisions/018-operator-steps-and-cradle-calibration.md) and [decision 019](../../docs/decisions/019-applying-the-cradle-calibration.md).

## Cradle resonance

Finds the fastest torque change the cradle can follow before its own compliance distorts the reading.

### Purpose

The result bounds what the rig can resolve of the motor. The cradle behaves as a mass on a spring. Below its resonance it reads torque faithfully, and near the resonance the reading is amplified. Cogging at 270 cycles per revolution and the torque of a current step can only be trusted within the flat band that this test finds ([decision 022](../../docs/decisions/022-cradle-resonance.md)).

### Procedure

The rotor is locked and the drive follows a random current, white noise filtered to a 200 Hz band, while the cradle reads the resulting torque for 60 s. The cradle's response is the cross-spectrum of current and torque divided by the current's spectrum, kept where their coherence is at least 0.85. The response is fitted as a mass on a spring with a gain, which equals K<sub>t</sub> at low frequency, a natural frequency and a damping ratio. The cradle counts as flat while the fitted gain stays within 5% of its low-frequency value. The test has no trials, so the "Each trial" plot is greyed and the spectrum appears in the run's `plot.png`. The test takes about one minute.

### Rig setup and signals

The rotor is locked and the absorber is uncoupled. The program sends a tare to the cradle, enable and then a new current every 1 ms to the motor's drive, and disable at the end. It reads the drive's current every 1 ms and the cradle's torque samples.

### Simulated result

The simulated cradle is rigid by default, so no resonance appears. The response is flat within 5% to at least 199.7 Hz, with a low-frequency gain of 0.93187 ± 0.00076 N·m/A, which is K<sub>t</sub> at that single rotor angle.

![Cradle resonance, simulated run](guide_figures/cradle_resonance.png)

*Gain of the cradle's response relative to its low-frequency gain, with the ±5% band (top), its phase (middle), and the coherence with its least kept value of 0.85 (bottom). The simulated cradle is rigid, so the response stays flat across the band and no mode is fitted.*

### References

- Bendat and Piersol (2010), Ch. 6, for the H<sub>1</sub> estimate and the coherence.
- [Welch (1967)](https://doi.org/10.1109/TAU.1967.1161901), for averaged spectra.
- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-B-2, for a coherence above 0.85.
- [Decision 022](../../docs/decisions/022-cradle-resonance.md).

## Rotor locked

**Rig configuration.** The rotor is pinned to the frame so that the cradle reads the motor's torque, and the absorber is uncoupled.

With the rotor held still, current produces torque but no motion, so the motor's electrical and thermal constants are measured without the effects of speed. The thermal model runs last because it leaves the motor hot.

## Torque constant

Measures K<sub>t</sub>, the torque the motor produces per ampere, which is the most widely used figure in a motor's design.

### Purpose

K<sub>t</sub> sets the current a joint needs for a given torque, and therefore the drive, the battery and the heat. It follows from the rotor's magnets and the winding, so a weak magnet, a faulty winding or a datasheet in another current convention all appear here. K<sub>t</sub> also varies slightly with the rotor's angle. The back-EMF's 5th and 7th harmonics produce a ripple at six times the electrical angle, which this test also measures ([decision 027](../../docs/decisions/027-torque-constant-across-rotor-angles.md)).

### Procedure

At each of three lock angles, 20° electrical apart, the drive holds currents from −5 A to +5 A in 1 A steps, in random order, five times each. The slope of the cradle's torque against the current is K<sub>t</sub> at that angle, with its 95% interval. Between angles the operator panel asks the operator to turn the rotor and lock it again. A constant plus the sixth harmonic of the measured electrical angle is solved from the three slopes. The constant is K<sub>t</sub>, and the size of the harmonic is the torque ripple. Because the angles lie a third of the harmonic's period apart, the constant is nearly the mean of the three slopes, and the solution changes their weights only where the measured angles miss that spacing. Three slopes determine the three terms exactly, so they cannot test the sixth harmonic's form, which follows from the back-EMF instead. The window plots torque against current as the trials finish. The test takes about 25 minutes in addition to the two relocks.

### Rig setup and signals

The rotor is locked and the cradle is calibrated. The program sends a tare to the cradle, sends enable, each current and disable to the motor's drive, and asks the operator for each relock. It reads the drive's current and angle and the cradle's torque samples.

### Simulated result

K<sub>t</sub> is 0.9511 ± 0.0011 N·m/A against 0.951 in the simulator, a bias of +0.01%, its interval including the cradle calibration's W, and the ripple is 2.021 ± 0.084% against 2%. The angles are 20.25° apart, twelve counts of the drive's angle reading, so the weights of the three slopes are 0.328, 0.343 and 0.328, and their plain mean is 0.95095 N·m/A. K<sub>t</sub> from the back-EMF test agrees, with E<sub>n</sub> = 0.10.

![Torque constant, simulated run](guide_figures/torque_constant.png)

*Torque against measured current, averaged over the three lock angles at each current, with the line of the reported K<sub>t</sub> (left). K<sub>t</sub> at each lock angle with its 95% interval, and the reported K<sub>t</sub> with its interval (right).*

### References

- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-B-1, for the locked-rotor current steps and their regression.
- [JCGM 100:2008 (GUM)](https://doi.org/10.59161/JCGM100-2008E), G.4, for the interval from the three angles.
- [Decision 027](../../docs/decisions/027-torque-constant-across-rotor-angles.md).

## Phase resistance and inductance

Measures the winding's resistance and inductance, which set the motor's copper loss and the rate at which its current can change.

### Purpose

The resistance sets the heat produced per ampere squared. Together with K<sub>t</sub> it gives the motor constant K<sub>m</sub>, the torque per square root of the power lost, which [Lee et al. (2019, Sec. IV-E)](https://doi.org/10.1109/IROS40897.2019.8967626) also report for comparing motors. The inductance and the resistance set the electrical time constant L/R, which limits how quickly the drive can change the current.

### Procedure

The rotor is locked and the drive measures the phases itself, as ODrive's motor calibration does, with a DC current for the resistance and a square wave for the inductance. The current produces no torque. The winding warms slightly during each measurement, so its temperature is read immediately afterwards and the resistance is corrected to 25 °C with copper's coefficient of 0.0039 per kelvin. The test runs five trials and takes about 15 seconds.

### Rig setup and signals

The rotor is locked. The program sends "measure R and L at 2.5 A" to the motor's drive, which runs it as its own calibration. It reads the resistance, the inductance and the drive's temperature.

### Simulated result

R is 0.7984 ± 0.0043 Ω against 0.8 Ω, L is 1.700 ± 0.020 mH against 1.7 mH, and K<sub>m</sub> is 0.8691 ± 0.0024 N·m/√W.

![Phase resistance and inductance, simulated run](guide_figures/phase.png)

*Phase resistance against winding temperature, with copper's coefficient applied to the 25 °C mean and its 95% interval (top), and the inductance of each trial with the mean and its 95% interval (bottom).*

### References

- [ODrive's documentation](https://docs.odriverobotics.com/) of the motor calibration and its parameters.
- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Table I, for the values reported in this way.
- [Decision 017](../../docs/decisions/017-phase-resistance-and-inductance.md).

## Current-loop step

Measures how quickly the drive's current loop reaches a new current, and checks the torque at high current.

### Purpose

The speed of the current loop limits how quickly the motor's torque can follow a command, and so it bounds every outer loop built on it. The torque per ampere at 10 A and 15 A relative to 5 A shows whether the iron saturates. A ratio below one means that K<sub>t</sub> falls at high current.

### Procedure

A fast current probe is clamped on one phase lead. The drive steps its current from zero to 5, 10 and 15 A, holding each level for 0.25 s, five times. The drive reports its current only every few milliseconds, so the probe times the rise, the overshoot and the settling. For a first-order loop, which is how ODrive tunes its current loop, the bandwidth is 0.35 divided by the 10–90% rise time. The cradle's torque divided by the current checks the torque at each level. The test takes about 35 seconds.

### Rig setup and signals

The rotor is locked and the probe is clamped on a phase lead. The program sends enable, each current step and disable to the motor's drive, and a tare to the cradle. The drive reports its current throughout the hold. The program commands zero before reading back the probe and cradle samples for that step.

### Simulated result

The bandwidth is 159.3 ± 1.5 Hz against 159.2 Hz in the simulator, and the rise time at 5 A is 2.197 ms. The torque per ampere at 15 A relative to 5 A is 1.0008 ± 0.0014, which shows no saturation because the simulator models none.

![Current-loop step, simulated run](guide_figures/current_step.png)

*Phase current measured by the probe for steps to 5, 10 and 15 A (top), and the 10–90% rise time at each level (bottom).*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.2, test LR-1.
- Åström and Murray (2008), Sec. 5.3, for the rise time, overshoot and settling time.
- [Decision 023](../../docs/decisions/023-current-loop-step.md).

## Thermal model

Determines how quickly the motor heats and cools, and from that the current it can carry continuously and for 20 s.

### Purpose

Heat, rather than the magnets, usually limits a motor's torque. The two-node model of winding and housing gives the continuous current, which holds the winding at its rated temperature in 25 °C air, and the current that brings the winding from cold to that temperature in 20 s. A joint's duty cycle is checked against these two currents.

### Procedure

The rotor is locked and the drive holds 3.5 A until the winding has warmed, for up to 60 minutes or until it reaches 90 °C. The drive then switches off while the motor cools for 30 minutes. A two-node thermal model is fitted to the thermistor's readings, with two time constants, two thermal resistances and two heat capacities. The motor must start at room temperature. The test takes about 90 minutes on the rig, and on the simulator it runs best at "As fast as possible".

### Rig setup and signals

The rotor is locked. The program sends enable, the heating current and then disable to the motor's drive. It reads the drive's current and the motor's temperature every 0.25 s.

### Simulated result

The continuous current is 4.536 A at a winding temperature of 100 °C, against ODrive's 5 A, because the simulator's thermal values are assumed and conservative. The time constants are 47 s and 32.4 minutes.

![Thermal model, simulated run](guide_figures/thermal.png)

*Winding temperature during heating and cooling with the fitted two-node model (top), and the residual of the fit (bottom). The shaded interval marks the time with current on.*

### References

- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-C and Table I.
- [Decision 011](../../docs/decisions/011-thermal-test.md).

## Shaft free

**Rig configuration.** The motor's shaft carries no load, and the absorber is uncoupled.

With nothing attached, the motor's only load is its own rotor and friction, so the drive's control loops and the rotor's inertia and friction are measured in isolation.

## Speed loop

Measures how quickly and how stably the drive's speed loop follows a command.

### Purpose

The test describes the motor together with its drive and tuning rather than the motor alone. It gives the closed loop's bandwidth, its stability margins, and the rise time, overshoot and settling time of its step response. These figures show how well a joint will track a speed and how close the tuning is to oscillation.

### Procedure

Each of five trials starts at rest, steps the speed to 100 rpm and holds it, and then drives a sine of 100 ± 50 rpm at 20 frequencies from 0.5 to 100 Hz, with two periods to settle followed by five that are fitted. The drive is commanded and read every 1 ms. The step gives the rise time, the overshoot, the settling time and the Dynamic Stability Score of Torres et al. The sines give the Bode plot and the −3 dB bandwidth, and the open loop derived from them gives the Nyquist plot and the stability margins. The "Each trial" plot shows the gain at each frequency as it is measured. The test takes about 5 minutes.

### Rig setup and signals

The shaft is free. The program sends enable, a speed every 1 ms and disable to the motor's drive. It reads the drive's speed every 1 ms.

### Simulated result

The bandwidth is 12.7538 ± 0.0002 Hz against 12.7526 Hz for the simulator's loop, the phase margin is 75.5°, and the overshoot is 8.9%.

![Speed loop, simulated run](guide_figures/speed_loop.png)

*Closed-loop gain and phase with the −3 dB bandwidth (left), and the open-loop Nyquist plot with its phase margin above the step response of each trial (right). The Nyquist plot's low-frequency end leaves the axes, because the loop's integrator makes the open-loop gain large at low frequency.*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.1 for tests NL-1 and NL-2, and Sec. 5.1.1 and 5.1.2 for the Dynamic Stability Score (Eq. 6).
- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-D.
- Åström and Murray (2008), Sec. 5.3 and 9.3.
- [Decision 012](../../docs/decisions/012-loop-response-tests.md).

## Position loop

Measures how quickly and how stably the drive's position loop follows a command.

### Purpose

The test shows how well a joint holds an angle and moves to a new one, through the bandwidth, the margins and the step response of the motor with its drive. Friction matters more in a small motion, so the result depends on the size of the sine, as Lee et al. observed. Motors are therefore compared at the same amplitude.

### Procedure

Each trial holds the shaft, steps the angle by 180° and holds it, and then drives a ±5° sine at 20 frequencies from 0.5 to 30 Hz in the same way as the speed-loop test. The test takes about 6 minutes.

### Rig setup and signals

The shaft is free. The program sends enable, an angle every 1 ms and disable to the motor's drive. It reads the drive's angle and speed every 1 ms.

### Simulated result

The bandwidth is 4.0222 ± 0.0051 Hz and the phase margin is 72.6°. The 180° step rises in 128 ms, limited by the speed limit.

![Position loop, simulated run](guide_figures/position_loop.png)

*Closed-loop gain and phase with the −3 dB bandwidth (left), and the open-loop Nyquist plot with its phase margin above the 180° step response of each trial (right).*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.1, tests NL-3 and NL-4.
- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-D.
- [Decision 012](../../docs/decisions/012-loop-response-tests.md).

## Inertia and friction

Measures the rotor's inertia and friction, which form the motor's own mechanical load.

### Purpose

The rotor's inertia adds to a joint's load whenever it accelerates, and friction consumes torque that the joint never delivers. Coulomb friction is the torque needed to keep the rotor turning at all, and viscous friction grows with speed.

### Procedure

The speed loop holds speeds from 25 to 200 rpm in 25 rpm steps, in both directions and in random order. At steady speed the motor's torque, K<sub>t</sub> times its current, is entirely friction. A line through those torques gives the Coulomb friction as its step at zero speed and the viscous friction as its slope. The loop then drives a 100 ± 50 rpm sine at 10 frequencies from 1 to 20 Hz, and the component of torque over speed that leads by 90° gives the inertia. The test takes about 6 minutes.

### Rig setup and signals

The shaft is free. The program sends enable, each speed and sine, and disable to the motor's drive. It reads the drive's current and speed.

### Simulated result

The inertia is 0.0039942 ± 0.0000045 kg·m² against 0.004 kg·m², the Coulomb friction is 0.05989 ± 0.00079 N·m against 0.06 N·m, and the viscous friction is 0.002511 ± 0.000060 N·m·s/rad against 0.0025 N·m·s/rad.

![Inertia and friction, simulated run](guide_figures/inertia_friction.png)

*Friction torque, K<sub>t</sub> times current, against speed with the Coulomb and viscous fit (top), and the inertia found at each sine frequency (bottom).*

### References

- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-B-2 and III-B-2.
- [Armstrong-Hélouvry et al. (1994)](https://doi.org/10.1016/0005-1098%2894%2990209-7), for friction near standstill.
- [Decision 013](../../docs/decisions/013-inertia-and-friction.md).

## Absorber turning the motor

**Rig configuration.** The absorber is coupled to the shaft, and the motor's drive is off.

A second motor, the absorber, turns the motor under test. With its drive off, the motor produces no torque of its own, so the rig measures the motor as a generator, through its back-EMF, its cogging and its drag.

## Rig check, driven

Verifies that the absorber, the encoder and the voltage probe of the driven setup are wired, scaled and timed as the tests assume.

### Purpose

Like the locked check, this check describes the rig rather than the motor. A probe set to 1:1 when it is 10:1, an encoder counting backwards or a drive on a different clock would corrupt the back-EMF and cogging results without any visible sign. This check fails explicitly instead ([decision 025](../../docs/decisions/025-rig-checks.md)).

### Procedure

The motor's drive stays off while the absorber turns the shaft forward at 30 rpm. The absorber's speed must follow its command within 5%. The motor's drive and the shaft encoder must report the same speed, with the same sign, within 5%. The voltage's amplitude must equal the expected back-EMF constant times the speed within 30%. The encoder must sample at 1 kHz on the run's clock. The voltage probe must meet the configured minimum sample rate, which defaults to 900 Hz on the simulator. This check verifies the rate during commissioning. The back-EMF result states which harmonics the later run actually measured. The check has thirteen parts and takes about 10 seconds.

### Rig setup and signals

The absorber is coupled and the motor's drive is off. The program sends enable, a speed and disable to the absorber's drive. It reads both drives, the encoder's angles and the probe's voltages.

### Simulated result

All thirteen checks pass, with the values below, and each has a fault of its own in the unit tests ([the audit](../../docs/audit.md), TST-4).

| Check | Simulated value | Accepted band |
| --- | --- | --- |
| The clock over a 0.5 s wait | 0.5 s | 0.495 to 0.55 s |
| Motor's drive's reading before the clock's now | 0 s | 0 to 0.05 s |
| Absorber's drive's reading before the clock's now | 0 s | 0 to 0.05 s |
| Absorber's speed against its command | 3.142 rad/s | 2.985 to 3.299 rad/s |
| Motor's drive's speed against the absorber's | 3.142 rad/s | 2.985 to 3.299 rad/s |
| Shaft encoder's speed against the absorber's | 3.142 rad/s | 2.985 to 3.299 rad/s |
| Shaft encoder's sample rate, times in order | 1000 Hz | at least 900 Hz |
| Shaft encoder's newest sample before the clock's now | 0 s | 0 to 0.05 s |
| Shaft encoder's block for 2 s | 1.999 s | 1.9 to 2.1 s |
| Voltage's amplitude against k<sub>e</sub> times speed | 3.456 V | 2.414 to 4.483 V |
| Voltage probe's sample rate, times in order | 1000 Hz | at least 900 Hz |
| Voltage probe's newest sample before the clock's now | 0 s | 0 to 0.05 s |
| Voltage probe's block for 2 s | 1.999 s | 1.9 to 2.1 s |

### References

- [Decision 025](../../docs/decisions/025-rig-checks.md).

## Back-EMF constant

Measures the voltage the motor generates per unit of speed, which gives K<sub>t</sub> and K<sub>v</sub> by a second, independent method.

### Purpose

The back-EMF constant k<sub>e</sub> expresses the strength of the magnets as seen from the winding. It sets the speed the motor can reach on a given bus voltage, and by energy balance it equals K<sub>t</sub> in another form, so it checks the torque test without using the cradle. The distortion of the back-EMF shows how far it departs from a sine, which is the origin of torque ripple.

### Procedure

The absorber spins the motor with its phases open, from 25 to 200 rpm in 25 rpm steps, in both directions, three trials each. The fundamental of the line-to-line voltage is measured over whole revolutions, and its slope against speed is the back-EMF constant. For ODrive's peak-current convention, K<sub>t</sub> = (√3/2)·k<sub>e</sub>, and K<sub>v</sub> follows from k<sub>e</sub>. The test takes about 5 minutes.

At 200 rpm the BotWheel generates a 50 Hz fundamental. The simulator samples at 1 kHz, so the distortion calculation includes harmonics through the ninth. A measurement through the 40th harmonic requires a sample rate above 4 kHz with headroom for the anti-aliasing filter ([decision 007](../../docs/decisions/007-driven-configuration.md)).

### Rig setup and signals

The absorber is coupled and the motor's drive is off. The program sends enable, each speed and disable to the absorber's drive. It reads the probe's line-to-line voltage, the motor drive's encoder and the speeds of both drives.

### Simulated result

k<sub>e</sub> is 1.09810 ± 0.00012 V·s/rad against 1.09812 V·s/rad. K<sub>t</sub> derived from it is 0.95098 ± 0.00010 N·m/A, in agreement with the torque test (E<sub>n</sub> = 0.14), and K<sub>v</sub> is 8.696 rpm/V against ODrive's 8.7 rpm/V.

![Back-EMF constant, simulated run](guide_figures/back_emf.png)

*Peak line-to-line back-EMF against speed, with the forward and reverse averages and the fitted k<sub>e</sub>.*

### References

- Bojoi and Armando (HBM), for the no-load test and the use of the fundamental only.
- [Rallabandi et al. (2017)](https://doi.org/10.1109/ECCE.2017.8096742), Sec. II, for the open-circuit test of IEEE Std 1812.
- [Lee et al. (2023)](https://arxiv.org/abs/2310.00080), Sec. III-A2, for a back-EMF above the datasheet's.
- [Decision 007](../../docs/decisions/007-driven-configuration.md).

## Cogging torque

Measures the torque that the magnets produce against the stator teeth with no current at all, which is felt as the motor's notchiness.

### Purpose

Cogging appears as ripple at low speed and limits how smoothly a joint can hold a position or move slowly. Its main order, the least common multiple of the slots and poles, is 270 per revolution for the BotWheel and indicates its source. Other orders point to eccentricity or to tolerances in the magnets.

### Procedure

The absorber turns the motor at 1 rpm with its phases open, one revolution in each direction, three times. The shaft encoder gives the angle of every torque sample. The average of the two directions is the cogging, and half their difference is the drag. At this speed the cogging also ripples the shaft's speed, so the test records that ripple, and the datasheet adds back the viscous drag that the ripple places on the reading ([decision 008](../../docs/decisions/008-cogging-measurement.md)). The test takes about 6 minutes.

### Rig setup and signals

The absorber is coupled, the motor's drive is off and the cradle is calibrated. The program sends enable, 1 rpm in each direction and disable to the absorber's drive, and a tare to the cradle. It reads the cradle's torque and the encoder's angle at 1 kHz.

### Simulated result

The amplitude at order 270 is 0.024769 ± 0.000065 N·m as read and 0.024987 ± 0.000066 N·m after the drag correction, each interval including the cradle calibration's W, against 0.025 N·m in the simulator. The peak-to-peak cogging is 0.0514 N·m.

![Cogging torque, simulated run](guide_figures/cogging.png)

*Cogging torque over one revolution (top), the forward, reverse and averaged waveforms over 4° (middle), and the order spectrum with its main order at 270 (bottom).*

### References

- [Leitner et al. (2020)](https://doi.org/10.1109/TIA.2020.2990876), for the cogging as the mean of the two directions.
- Taran et al. (2019), Sec. II, for the cogging test of IEEE Std 1812.
- [Zhu and Howe (2000)](https://doi.org/10.1109/60.900501), Sec. III, for the main order.
- [Piccoli and Yim (2016)](https://doi.org/10.1177/0278364915599045), for measuring both directions and for friction in the ripple.
- [Decision 008](../../docs/decisions/008-cogging-measurement.md).

## Drag with the phases shorted

Measures the braking torque produced when the motor's phases are shorted, which gives K<sub>m</sub> and L/R from the cradle alone.

### Purpose

With the phases shorted, the back-EMF drives a current around the winding that brakes the rotor. That drag determines how strongly a robot joint resists being back-driven with its drive off or after a fault. At low speed the drag equals K<sub>m</sub><sup>2</sup> times the speed, so it gives the motor constant by a second method, independent of the drive's current reading, and the curvature of the drag gives the electrical time constant L/R.

### Procedure

The absorber turns the motor at each speed from 5 to 50 rpm, in both directions, first with the phases open. The operator then disconnects the leads from the drive and joins them, and the speeds are repeated with the phases shorted. The shorted drag minus the open drag is fitted with the torque of the short-circuit current. The safety layer cannot measure that current, so the test sets the speed from the winding resistance at 5 °C with 10% headroom for overshoot. The test takes about 3.5 minutes in addition to the two changes of the leads.

### Rig setup and signals

The absorber is coupled and the motor's drive is off. The program sends enable, each speed and disable to the absorber's drive and a tare to the cradle, and it asks the operator to short the phases and later to reconnect them. It reads the cradle's torque, the absorber's speed and the motor's temperature.

### Simulated result

The drag per unit speed is 0.75363 ± 0.00063 N·m·s/rad against 0.7537 N·m·s/rad, its interval including the cradle calibration's W, L/R is 2.124 ± 0.012 ms against 2.125 ms, and K<sub>m</sub> is 0.86812 ± 0.00036 N·m/√W, in agreement with K<sub>m</sub> from K<sub>t</sub> and R.

![Drag with the phases shorted, simulated run](guide_figures/shorted_drag.png)

*Drag with the phases shorted, with the open-phase drag removed, against speed with the fit and the low-speed line (top), and the open-phase drag from friction and iron loss (bottom).*

### References

- [Lee et al. (2023)](https://arxiv.org/abs/2310.00080), Sec. II-D and App. D (Eqs. 103 and 105).
- Roboteq, for the shorted-phase current.
- [Decision 021](../../docs/decisions/021-drag-with-the-phases-shorted.md).

## Absorber loading the motor

**Rig configuration.** The absorber is coupled to the shaft, and both drives are on.

The absorber now holds a torque or a speed against the motor while the motor's drive controls it, as a robot's load would. These tests show what changes under load.

## Speed loop under load

Measures the speed loop in the same way as the speed-loop test, but against a load, together with its recovery when the load is applied.

### Purpose

The test shows whether the drive's tuning holds when the joint carries a load, through the dip in speed as a load torque arrives and the time until the speed returns within 5% of its command.

### Procedure

Each trial steps the speed to 100 rpm and holds it. The absorber then applies a 2 N·m load, and the speed is held for a further 60 s. The sines of the speed-loop test then run under the load. The test takes about 10 minutes.

### Rig setup and signals

The absorber is coupled and both drives are on. The program sends a speed every 1 ms to the motor's drive and a torque every 1 ms to the absorber's drive. It reads both drives every 1 ms.

### Simulated result

The speed dips by 5.905 ± 0.011 rad/s when the load is applied and recovers in 0.203 s. The bandwidth is 12.7508 Hz, unchanged from the free loop because the simulated loop is linear.

![Speed loop under load, simulated run](guide_figures/speed_loop_load.png)

*Closed-loop gain and phase under the load (left), and the Nyquist plot above the step response and the recovery after the load is applied (right).*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.3 for tests DL-1 and DL-2, and Sec. 5.1.6 (Eq. 10).
- [Decision 014](../../docs/decisions/014-loaded-tests.md).

## Position loop under load

Measures the position loop in the same way as the position-loop test, but against a load.

### Purpose

The test shows how much a load slows the joint's position response. Comparing it with the free test gives the load robustness indices of Torres et al. on the datasheet.

### Procedure

Each trial holds the shaft for 2 s, with a 2 N·m load applied after 0.5 s, and then steps the angle by 180° and holds it. The ±5° sines of the position-loop test then run under the load. The test takes about 6 minutes.

### Rig setup and signals

The absorber is coupled and both drives are on. The program sends an angle every 1 ms to the motor's drive and a torque to the absorber's drive. It reads both drives every 1 ms.

### Simulated result

The bandwidth is 3.7632 Hz against 4.0222 Hz for the free loop, because the absorber's own friction adds to the load.

![Position loop under load, simulated run](guide_figures/position_loop_load.png)

*Closed-loop gain and phase under the load (left), and the Nyquist plot above the 180° step response (right).*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.3 for tests DL-5 and DL-3, and Sec. 5.1.4 (Eq. 8).
- [Decision 014](../../docs/decisions/014-loaded-tests.md).

## Disturbance rejection

Measures how far an oscillating torque moves the shaft while the drive holds it still.

### Purpose

The test gives the joint's stiffness against a disturbance at each frequency. The dynamic stiffness, the torque divided by the angle it causes, is lowest at one frequency, where a load would shake the joint most.

### Procedure

The motor's position loop holds the shaft while the absorber adds a ±0.5 N·m sine torque at 20 frequencies from 1 to 100 Hz, in three trials. The test reports the lowest stiffness and its frequency, and the Vibration Rejection Index of Torres et al., which is the range of the angle over the sweep. The test takes about 2 minutes.

### Rig setup and signals

The absorber is coupled and both drives are on. The program sends "hold this angle" to the motor's drive and a torque every 1 ms to the absorber's drive. It reads both drives every 1 ms.

### Simulated result

The lowest stiffness is 7.1732 ± 0.0029 N·m/rad at 2.68345 ± 0.00094 Hz, and the Vibration Rejection Index is 0.1335 rad.

![Disturbance rejection, simulated run](guide_figures/disturbance.png)

*Dynamic stiffness, the torque divided by the angle it causes, at each frequency with its lowest value marked (top), and the angle error during the first sweep (bottom).*

### References

- [Torres et al. (2026)](https://doi.org/10.3390/act15060301), Sec. 4.3 for test DL-4, and Sec. 5.1.5 (Eq. 9).
- [Ellis and Lorenz (1999)](https://doi.org/10.1109/IAS.1999.799205), Eq. 9, for the dynamic stiffness.
- [Decision 015](../../docs/decisions/015-disturbance-and-load-robustness.md).

## Efficiency map and envelope

Maps the efficiency of the motor and drive over speed and torque, and finds the torque available at each speed.

### Purpose

The map shows where the motor wastes the least energy, which sets a robot's battery life, and the envelope shows the torque against speed that the bus voltage allows. The nominal speed, where the envelope's current falls to the continuous current, is the motor's rated working point.

### Procedure

The absorber holds each speed from 20 to 240 rpm in 20 rpm steps while the motor's drive ramps its current to each level from 1 to 6 A. Each point settles, is recorded and ramps back down. The efficiency is the cradle's torque times the speed, divided by the bus voltage times the bus current, so it is the efficiency of the motor and the drive together. A map holds for one bus voltage, which the datasheet states. The test takes about 8 minutes.

### Rig setup and signals

The absorber is coupled, both drives are on and the cradle is calibrated. The program sends each speed to the absorber's drive, each current ramp to the motor's drive and a tare to the cradle. It reads the cradle's torque, the speeds of both drives, and the bus voltage and current.

### Simulated result

The peak efficiency is 84.70 ± 0.24% at 221 rpm and 1.68 N·m on a 36 V bus, and the nominal speed is 180.381 ± 0.024 rpm at 4.6466 ± 0.0040 N·m. Each interval comes from five sub-windows of each point's 1 s recording, because readings within one hold are correlated in time ([GUM](https://doi.org/10.59161/JCGM100-2008E), Sec. 4.2.7; [Flyvbjerg and Petersen (1989)](https://doi.org/10.1063/1.457480)), and the torque's and the efficiency's include the cradle calibration's W. [Hsieh et al. (2023)](https://doi.org/10.3390/act12080318), Figs. 4 and 5, show measured efficiency maps of an exterior-rotor motor and of its drive at 24 V and 36 V, which offer a comparison for the rig's results.

![Efficiency map and envelope, simulated run](guide_figures/efficiency_map.png)

*Efficiency of the motor and drive over speed and torque on a 36 V bus, interpolated between the measured points (grey dots), with the envelope at the top current and the nominal point (top), and the current reached at each speed against the continuous current (bottom).*

### References

- [Hsieh et al. (2023)](https://doi.org/10.3390/act12080318), Sec. 2.2, Eqs. 2 and 3.
- [Lee et al. (2019)](https://doi.org/10.1109/IROS40897.2019.8967626), Sec. II-A.
- maxon motor (2009), p. 37, for the rated working point.
- [GUM](https://doi.org/10.59161/JCGM100-2008E), Secs. 4.2.7, 4.3.7 and 5.1.3, and [Flyvbjerg and Petersen (1989)](https://doi.org/10.1063/1.457480), for the intervals.
- [Decision 020](../../docs/decisions/020-efficiency-map-and-envelope.md) and [decision 028](../../docs/decisions/028-bus-voltage-of-the-efficiency-map.md).
