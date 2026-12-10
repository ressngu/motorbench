# motorbench guide

The window's "?" opens this guide at the chosen test (decision 033). Each page below is one page of the guide: first why motorbench exists, how a rig day runs and what the Signals view shows, then each setup in the window's order, followed by its tests. The numbers under "On the simulator" are the simulated BotWheel's at the defaults, seed 1, against the values built into the simulator.

AI usage: drafted with Claude; reviewed and edited by me.

## Why motorbench

A motor's datasheet is a starting point, not a measurement of the motor in front of you. ODrive calls its own BotWheel figures approximate, and Lee et al. (2023, Sec. III-A2) found a motor's line-to-line back-EMF 5 to 10% above what its datasheet implied. A robot designed on those numbers inherits their error. Torres et al. (2026) argue that actuator characterization lacks reproducible methods, so results are hard to compare from one lab to another.

motorbench runs sixteen published tests and two rig checks, saves every run as a folder that says exactly how it was made, and builds a datasheet in which every result carries its 95% interval and independent results are checked against each other.

**Why build it before the rig exists.** Every test talks only to interfaces: a motor drive, a torque sensor, an encoder, a voltage probe and so on (decision 001). Today a simulated BotWheel answers them. Because the simulator's motor is known exactly, each test is checked against the truth: a test that recovers the simulator's torque constant within its interval has a correct protocol, analysis and interval (software-in-the-loop testing, Lecture 17). On the rig, only the adapters are new. The tests, the analyses, the safety layer, the run folders and the datasheet arrive already tested, so rig time goes into measuring the motor rather than debugging code.

**What it shows now, and what it doesn't.** It shows that the software measures correctly: every result comes back within its test's tolerance of the truth (`docs/audit.md`, RES-3). It doesn't yet say anything about the real BotWheel; that is January's work, and `docs/hardware-phase.md` lists what is left.

## Rig-day workflow

The window lists the setups in the order a new rig is commissioned (decision 026), and `docs/hardware-phase.md` gives each step in full. Work from the top: the rig changes as little as possible, and every test that uses the cradle's calibration comes after it.

**Before the day.** Write the adapters, the rig file and, for a motor other than the BotWheel, its motor file. On the rig's computer, measure the timing with `scripts/measure_timing.py`, align the devices' clocks, and time STOP.

**On the day.**

1. **Interlocks and direction.** Check that a locked test is refused with the shaft lock out, and a free test with the guard open. Note which way positive turns in the rig file.
2. **Check and calibrate.** Rig check, locked: fix anything it fails before going on. Then the cradle calibration, with masses, and the cradle's resonance, whose flat band sets the cogging test's bandwidth.
3. **Rotor locked.** Torque constant, phase resistance and inductance, the current-loop step, and the thermal model last, because it leaves the motor hot.
4. **Shaft free.** Speed loop, position loop, inertia and friction.
5. **Absorber turning the motor.** Rig check, driven, then back-EMF, cogging and the drag with the phases shorted.
6. **Absorber loading the motor.** The loops under load, disturbance rejection, and the efficiency map.
7. **The datasheet.** Press "Make datasheet". On the rig there is no truth to compare with, so look at the cross-checks: Kt from the torque test against Kt from the back-EMF, and Km two ways, should agree with |E_n| ≤ 1 (ISO 13528).

Each test asks for any change it needs, such as hanging masses or relocking the rotor, in the status bar, and waits for Continue.

## Signals

"Signals…", beside the live readings, opens a view of every device a test can talk to: where it sits on the rig, over which link the computer reaches it, the last command sent to it, the last reading it sent back, and how many of each since Start.

It shows how the program is built to meet the rig. A test never knows what answers it: it calls an interface (decision 001), and the run puts its safety layer between the test and the device (decision 006). The Signals view logs the calls below the safety layer, so it shows what actually reaches each device. On the simulator, the simulator answers those calls. On the rig, each device's adapter carries the same calls over the link shown: CAN to the ODrive, USB serial to the hub that reads the load cells, the encoder and the interlocks, and USB to the Analog Discovery 3 for the voltage and current probes. The tests themselves don't change.

A device a test's setup doesn't use is greyed out. The commands and readings are in the live readings' units; an adapter converts them to each device's own, such as turns per second for the ODrive.

## Check and calibrate

**Setup:** the rotor locked to the frame for the locked rig check and the resonance; the shaft free and both drives off for the calibration.

These come first on a new or rebuilt rig. The rig check finds wiring, sign, scale and clock mistakes before any result depends on them. The calibration finds the cradle's true sensitivity, which every later torque result is corrected by (decision 019). The resonance finds how fast a torque the cradle can follow, which bounds what the cogging and current-step tests can see.

## Rig check, locked

Checks that the locked setup's devices are wired, scaled and timed as the tests assume, before any result depends on them.

### What it tells you about the motor

Nothing about the motor itself: it tells you whether the rig can be trusted to measure it. A reversed cradle, an arm length entered wrong, a current read as rms instead of peak, or a stream on another clock would each spoil every later result quietly. This check fails loudly instead (decision 025).

### How it runs

It times the clock over a 0.5 s wait, checks that the drive's readings and the cradle's samples carry the run's clock and that the cradle samples at 1 kHz, and checks that the cradle reads zero after taring. Then the drive holds 1 A one way and then the other: the drive's current must follow the command within 5%, and the cradle's torque over the current must be the expected torque constant, with the same sign, within 30%. Each of its ten checks names what it measured and the band it had to fall in; the plot in the run's folder lists them all. It takes about 10 seconds.

### On the rig

**Setup:** rotor locked, absorber uncoupled. **Sent:** a tare to the cradle; enable, ±1 A and disable to the motor's drive. **Read:** the drive's current and the cradle's torque samples.

### On the simulator

All 10 checks pass. The unit tests build one fault for each check, such as a clock whose waits run long or a cradle never tared, and each fault fails its own check and no other (`docs/audit.md`, TST-4).

### Sources

- Decision 025, which gives each check's band and why.

## Cradle calibration

Finds the cradle's true sensitivity, so a torque read on it is a torque you can trust, and the uncertainty that comes with it.

### What it tells you about the motor

Indirectly, everything measured as a torque: Kt, the cogging, the drag and the efficiency are only as good as the cradle. Load cells, the arm and its mounting can each be a few percent off. The calibration measures the cradle against known masses on a known arm, and every later torque test reads through it (decision 019). Its expanded uncertainty W joins those tests' intervals on the datasheet.

### How it runs

Nothing is attached to the shaft and both drives stay off. You fix the calibration arm to the cradle and hang masses where the status bar asks, pressing Continue after each. The test loads the top mass three times, then runs two series on each side of the arm, up in five equal steps and back down, reading the cradle after each step settles. The sensitivity is the slope of the zeroed readings against the masses' torque, fitted through zero; the zero error, repeatability, reversibility and fit error then combine into W. It takes about 15 minutes, plus the time to hang the masses.

### On the rig

**Setup:** shaft free, both drives off, the calibration arm on the cradle. **Sent:** a tare to the cradle; each mass to you, the operator. **Read:** the cradle's torque samples after each step.

### On the simulator

Sensitivity 0.999994 ± 0.000017 for positive torque and 1.00000 ± 0.00001 for negative, against 1 built in; W = 0.084%.

### Sources

- EURAMET (2007), cg-14, Sec. 4.4 (preloads and series), 4.4.6.7 (the fit through zero) and 5 (uncertainty).
- DIN 51309, through Weidinger et al. (2023), Sec. 2.3.
- OIML R 111-1 (2004), Table 1, for the masses' tolerance.
- Decisions 018 and 019.

## Cradle resonance

Finds how fast a torque the cradle can follow before its own springiness distorts the reading.

### What it tells you about the motor

It bounds what the rig can see of the motor. The cradle is a mass on a spring: below its resonance it reads torque faithfully, near it the reading is amplified. Cogging at 270 cycles per revolution, or a current step's torque, is only trustworthy within the flat band this test finds (decision 022).

### How it runs

The rotor is locked and the drive follows a random current, white noise filtered to a 200 Hz band, while the cradle reads the torque it makes for 60 s. The cradle's response is the cross-spectrum of current and torque over the current's spectrum, kept where their coherence is at least 0.85. It is fitted as a mass on a spring: a gain, which is Kt at low frequency, a natural frequency and a damping ratio. The cradle is flat while the fitted gain stays within 5% of the low-frequency gain. The test has no trials, so the "Each trial" plot stays empty; its spectrum is in the run's `plot.png`. It takes about a minute.

### On the rig

**Setup:** rotor locked, absorber uncoupled. **Sent:** a new current to the motor's drive every 1 ms. **Read:** the drive's current every 1 ms and the cradle's torque samples.

### On the simulator

The simulated cradle is rigid by default, so no resonance shows: flat within 5% to at least 199.7 Hz, with a low-frequency gain of 0.93180 ± 0.00082 N·m/A, Kt at that one rotor angle.

### Sources

- Bendat and Piersol (2010), Ch. 6: the H1 estimate and coherence.
- Welch (1967): averaged spectra.
- Lee et al. (2019), Sec. II-B-2: coherence above 0.85.
- Decision 022.

## Rotor locked

**Setup:** the rotor pinned to the frame, so the cradle reads the motor's torque; the absorber uncoupled.

With the rotor held still, current makes torque but no motion, so the motor's electrical and thermal constants can be measured without speed in the way. The thermal model goes last because it leaves the motor hot.

## Torque constant

Measures Kt, the torque the motor makes per amp: the single most used number in a motor's design.

### What it tells you about the motor

Kt sets how much current a joint needs for a torque, and so the drive, the battery and the heat. It comes from the rotor's magnets and the winding, so a weak magnet, a wrong winding or a datasheet in another current convention all show here. It also varies a little with the rotor's angle: the back-EMF's 5th and 7th harmonics make a ripple at six times the electrical angle, which this test measures too (decision 027).

### How it runs

At each of three lock angles, 20° electrical apart, the drive holds currents from −5 A to +5 A in 1 A steps, in random order, five times each. The slope of the cradle's torque against current is Kt at that angle, with its 95% interval. Between angles the status bar asks you to turn the rotor and lock it again. A constant plus the sixth harmonic of the measured electrical angle is fitted through the three slopes: the constant is Kt, and the harmonic's size is the torque ripple. The plot in the window is torque against current as the trials finish. It takes about 25 minutes, plus the two relocks.

### On the rig

**Setup:** rotor locked; the cradle calibrated. **Sent:** a tare to the cradle; enable, each current and disable to the motor's drive; the relocks to you. **Read:** the drive's current and angle, and the cradle's torque samples.

### On the simulator

Kt = 0.95109 ± 0.00080 N·m/A against 0.951 built in, +0.010%; ripple 2.021 ± 0.086% against 2%. Kt from the back-EMF test agrees, E_n = 0.14.

### Sources

- Lee et al. (2019), Sec. II-B-1: the locked-rotor current steps and their regression.
- JCGM 100:2008 (GUM), G.4: the interval from the three angles.
- Decision 027.

## Phase resistance and inductance

Measures the winding's resistance and inductance, the two numbers that set the motor's copper loss and how fast its current can change.

### What it tells you about the motor

The resistance sets the heat per amp squared, and with Kt it gives the motor constant Km, torque per square root of watt lost, which Lee et al. (2019, Sec. IV-E) also report for comparing motors. The inductance, with the resistance, sets the electrical time constant L/R, which limits how fast the drive can change the current.

### How it runs

The rotor is locked and the drive measures the phases itself, as ODrive's motor calibration does: a DC current for the resistance, then a square wave for the inductance. The current makes no torque. The winding warms a little each time, so its temperature is read straight after and the resistance is corrected to 25 °C with copper's 0.0039 per kelvin. Five trials; about 15 seconds.

### On the rig

**Setup:** rotor locked. **Sent:** "measure R and L at 2.5 A" to the motor's drive, which ODrive runs as its own calibration. **Read:** the resistance, the inductance and the drive's temperature.

### On the simulator

R = 0.7984 ± 0.0043 Ω against 0.8; L = 1.700 ± 0.020 mH against 1.7; Km = 0.8691 ± 0.0024 N·m/√W.

### Sources

- ODrive's motor calibration and its parameters.
- Lee et al. (2019), Table I: the values reported this way.
- Decision 017.

## Current-loop step

Times how fast the drive's current loop reaches a new current, and checks the torque at high current.

### What it tells you about the motor

How quickly the motor's torque can follow a command, which bounds every faster loop built on top of it. The torque per amp at 10 and 15 A against 5 A shows whether the iron saturates: a ratio below one means Kt falls at high current.

### How it runs

A fast current probe is clamped on one phase lead. The drive steps its current from zero to 5, 10 and 15 A, holding each for 0.25 s, five times. The drive reports its current only every few milliseconds, so the probe times the rise, the overshoot and the settling. For a first-order loop, as ODrive tunes its current loop, the bandwidth is 0.35 over the 10–90% rise time. The cradle's torque over the current checks the torque at each level. It takes about 35 seconds.

### On the rig

**Setup:** rotor locked, the probe on a phase lead. **Sent:** enable, each current step and disable to the motor's drive; a tare to the cradle. **Read:** the probe's samples, the drive's current, the cradle's torque.

### On the simulator

Bandwidth 159.3 ± 1.5 Hz against 159.2 built in; rise 2.197 ms at 5 A; torque per amp at 15 A over 5 A is 1.0008 ± 0.0014, no saturation, since the simulator has none.

### Sources

- Torres et al. (2026), Sec. 4.2, test LR-1.
- Åström and Murray (2008), Sec. 5.3: rise, overshoot and settling.
- Decision 023.

## Thermal model

Finds how fast the motor heats and cools, and from that the current it can carry continuously and for 20 s.

### What it tells you about the motor

Heat, not magnets, usually limits a motor's torque. The two-node model, winding and housing, gives the continuous current, which holds the winding at its rated temperature in 25 °C air, and the current that takes it there from cold in 20 s. These are the numbers a joint's duty cycle is checked against.

### How it runs

The rotor is locked and the drive holds 3.5 A until the winding has warmed, up to 60 minutes or 90 °C, then switches it off while the motor cools for 30 minutes. A two-node thermal model is fitted to the thermistor's readings: two time constants, two thermal resistances and two heat capacities. Start with the motor at room temperature. It takes about 90 minutes; on the simulator, use "As fast as possible".

### On the rig

**Setup:** rotor locked. **Sent:** enable, the heating current, then disable to the motor's drive. **Read:** the drive's current and the motor's temperature every 0.25 s.

### On the simulator

Continuous current 4.536 A at a 100 °C winding, against ODrive's 5 A: the simulator's thermal values are assumed and cautious. Time constants 47 s and 32.4 minutes.

### Sources

- Lee et al. (2019), Sec. II-C and Table I.
- Decision 011.

## Shaft free

**Setup:** nothing on the motor's shaft; the absorber uncoupled.

With nothing attached, the motor's only load is its own rotor and friction, so the drive's control loops and the rotor's inertia and friction can be measured alone.

## Speed loop

Measures how fast and how stably the drive's speed loop follows a command.

### What it tells you about the motor

Not the motor alone but the motor with its drive and tuning: the closed loop's bandwidth, its stability margins, and its step's rise, overshoot and settling. These say how well a joint will track a speed, and how close the tuning is to oscillating.

### How it runs

Each of five trials starts at rest, steps the speed to 100 rpm and holds it, then drives a sine of 100 ± 50 rpm at 20 frequencies from 0.5 to 100 Hz: two periods to settle, then five that are fitted. The drive is commanded and read every 1 ms. The step gives the rise time, overshoot, settling time and Torres et al.'s Dynamic Stability Score; the sines give the Bode plot and −3 dB bandwidth, and from the open loop, the Nyquist plot and the margins. The "Each trial" plot shows the gain at each frequency as it is measured. It takes about 5 minutes.

### On the rig

**Setup:** shaft free. **Sent:** enable, a speed every 1 ms, disable to the motor's drive. **Read:** the drive's speed every 1 ms.

### On the simulator

Bandwidth 12.7538 ± 0.0002 Hz against 12.7526 from the simulator's loop; phase margin 75.5°; overshoot 8.9%.

### Sources

- Torres et al. (2026), Sec. 4.1 (tests NL-1 and NL-2), Sec. 5.1.1 and 5.1.2 (Eq. 6, the Dynamic Stability Score).
- Lee et al. (2019), Sec. II-D.
- Åström and Murray (2008), Sec. 5.3 and 9.3.
- Decision 012.

## Position loop

Measures how fast and how stably the drive's position loop follows a command.

### What it tells you about the motor

How well a joint holds and moves to an angle: the bandwidth, the margins and the step's response of the motor with its drive. Friction matters more in a small motion, so the result depends on the sine's size, as Lee et al. found; compare motors at the same amplitude.

### How it runs

Each trial holds the shaft, steps the angle 180° and holds it, then drives a ±5° sine at 20 frequencies from 0.5 to 30 Hz, as the speed-loop test does. It takes about 6 minutes.

### On the rig

**Setup:** shaft free. **Sent:** enable, an angle every 1 ms, disable to the motor's drive. **Read:** the drive's angle and speed every 1 ms.

### On the simulator

Bandwidth 4.0222 ± 0.0051 Hz; phase margin 72.6°; the 180° step rises in 128 ms, limited by the speed limit.

### Sources

- Torres et al. (2026), Sec. 4.1, tests NL-3 and NL-4.
- Lee et al. (2019), Sec. II-D.
- Decision 012.

## Inertia and friction

Measures the rotor's inertia and its friction, the motor's own mechanical load.

### What it tells you about the motor

The rotor's inertia adds to every joint's load when it accelerates, and the friction takes torque the joint never delivers. Coulomb friction is the torque needed just to keep turning; viscous friction grows with speed.

### How it runs

The speed loop holds 25 to 200 rpm in 25 rpm steps, both ways, in random order. At steady speed the motor's torque, Kt times its current, is all friction: a line through those torques gives the Coulomb friction (its step at zero speed) and the viscous friction (its slope). Then the loop drives a 100 ± 50 rpm sine at 10 frequencies from 1 to 20 Hz, and the part of torque over speed that leads by 90° gives the inertia. It takes about 6 minutes.

### On the rig

**Setup:** shaft free. **Sent:** enable, each speed and sine, disable to the motor's drive. **Read:** the drive's current and speed.

### On the simulator

Inertia 0.0039942 ± 0.0000045 kg·m² against 0.004; Coulomb friction 0.05989 ± 0.00079 N·m against 0.06; viscous 0.002511 ± 0.000060 N·m·s/rad against 0.0025.

### Sources

- Lee et al. (2019), Sec. II-B-2 and III-B-2.
- Armstrong-Hélouvry et al. (1994): friction near standstill.
- Decision 013.

## Absorber turning the motor

**Setup:** the absorber coupled to the shaft; the motor's drive off.

A second motor, the absorber, turns the motor under test. With its drive off, the motor makes no torque of its own, so what the rig measures is the motor as a generator: its back-EMF, its cogging and its drag.

## Rig check, driven

Checks that the driven setup's absorber, encoder and voltage probe are wired, scaled and timed as the tests assume.

### What it tells you about the motor

As with the locked check, nothing about the motor: it tells you whether the driven rig can be trusted. A probe set to 1:1 when it is 10:1, an encoder counting backwards or a drive on another clock would spoil the back-EMF and cogging results quietly; this fails loudly instead (decision 025).

### How it runs

The motor's drive stays off. The absorber turns the shaft forward at 30 rpm. Its speed must follow its command within 5%; the motor's drive and the shaft encoder must give the same speed, with the same sign, within 5%; and the voltage's amplitude must be the expected back-EMF constant times the speed within 30%. The encoder and the probe must sample at 1 kHz on the run's clock. Thirteen checks; about 10 seconds.

### On the rig

**Setup:** absorber coupled, motor's drive off. **Sent:** enable, a speed and disable to the absorber's drive. **Read:** both drives' readings, the encoder's angles and the probe's voltages.

### On the simulator

All 13 checks pass, and each has a fault of its own in the unit tests (`docs/audit.md`, TST-4).

### Sources

- Decision 025.

## Back-EMF constant

Measures the voltage the motor makes per unit speed, which gives Kt and Kv a second, independent way.

### What it tells you about the motor

The back-EMF constant is the magnets' strength seen from the winding. It sets the speed the motor can reach on a given bus, and, by energy balance, it is Kt in another form, so it checks the torque test without using the cradle. Its distortion shows how far the back-EMF is from a sine, which is what makes torque ripple.

### How it runs

The absorber spins the motor with its phases open, from 25 to 200 rpm in 25 rpm steps, both ways, three trials each. The line-to-line voltage's fundamental is measured over whole revolutions, and its slope against speed is the back-EMF constant. Kt = (√3/2)·ke for ODrive's peak-current convention, and Kv follows. It takes about 5 minutes.

### On the rig

**Setup:** absorber coupled, motor's drive off. **Sent:** enable, each speed and disable to the absorber's drive. **Read:** the probe's line-to-line voltage, the encoder and both drives' speeds.

### On the simulator

ke = 1.09810 ± 0.00012 V·s/rad against 1.09812; Kt from it 0.95098 ± 0.00010 N·m/A, agreeing with the torque test (E_n = 0.14); Kv 8.696 rpm/V against ODrive's 8.7.

### Sources

- Bojoi and Armando (HBM): the no-load test, the fundamental only.
- Rallabandi et al. (2017), Sec. II: IEEE Std 1812's open-circuit test.
- Lee et al. (2023), Sec. III-A2: back-EMF above the datasheet's.
- Decision 007.

## Cogging torque

Measures the torque the magnets make against the stator teeth with no current at all: the motor's "notchiness".

### What it tells you about the motor

Cogging is felt as ripple at low speed and limits how smoothly a joint can hold or move slowly. Its main order, the least common multiple of the slots and poles, 270 per revolution for the BotWheel, says where it comes from; other orders point to eccentricity or magnet tolerances.

### How it runs

The absorber turns the motor at 1 rpm with its phases open, one revolution each way, three times. The shaft encoder gives the angle of every torque sample. The average of the two directions is the cogging, and half their difference is the drag. At this speed the cogging also ripples the shaft's speed, so the test records that ripple, and the datasheet adds back the viscous drag it puts on the reading (decision 008). It takes about 6 minutes.

### On the rig

**Setup:** absorber coupled, motor's drive off; the cradle calibrated. **Sent:** enable, 1 rpm each way and disable to the absorber's drive; a tare to the cradle. **Read:** the cradle's torque and the encoder's angle at 1 kHz.

### On the simulator

Amplitude at order 270 0.024782 ± 0.000057 N·m as read, 0.025001 ± 0.000057 after the drag correction, against 0.025 built in; peak to peak 0.0513 N·m.

### Sources

- Leitner et al. (2020): cogging as the mean of the two directions.
- Taran et al. (2019), Sec. II, for IEEE Std 1812's cogging test.
- Zhu and Howe (2000), Sec. III: the main order.
- Piccoli and Yim (2016): both directions, and friction in the ripple.
- Decision 008.

## Drag with the phases shorted

Measures the braking torque when the motor's phases are shorted, which gives Km and L/R from the cradle alone.

### What it tells you about the motor

Shorted, the back-EMF drives a current around the winding that brakes the rotor. That drag is how a robot joint resists being back-driven with its drive off, or after a fault. At low speed it is Km² times the speed, so it gives the motor constant a second way, independent of the drive's current reading, and its bend gives the electrical time constant L/R.

### How it runs

The absorber turns the motor at each speed from 5 to 60 rpm, both ways, first with the phases open and then, once you have disconnected the leads from the drive and joined them, shorted. The shorted drag less the open drag is fitted with the short-circuit current's torque. The safety layer can't see that current, so the test caps the absorber's speed. It takes about 4 minutes, plus the two changes of the leads.

### On the rig

**Setup:** absorber coupled, motor's drive off. **Sent:** enable, each speed and disable to the absorber's drive; a tare to the cradle; "short the phases" and "connect them again" to you. **Read:** the cradle's torque, the absorber's speed and the motor's temperature.

### On the simulator

Drag per speed 0.75370 ± 0.00013 N·m·s/rad against 0.7537; L/R 2.1287 ± 0.0066 ms against 2.125; Km 0.868157 ± 0.000072 N·m/√W, agreeing with Km from Kt and R.

### Sources

- Lee et al. (2023), Sec. II-D and App. D (Eqs. 103 and 105).
- Roboteq: the shorted-phase current.
- Decision 021.

## Absorber loading the motor

**Setup:** the absorber coupled to the shaft; both drives on.

Now the absorber holds a torque or a speed against the motor while the motor's drive controls it, as a robot's load would. These tests show what changes under load.

## Speed loop under load

Measures the speed loop as the speed-loop test does, but against a load, and how fast it recovers when the load comes on.

### What it tells you about the motor

Whether the drive's tuning holds when the joint carries a load: the dip in speed as a load torque arrives, and the time until the speed is back within 5% of its command.

### How it runs

Each trial steps the speed to 100 rpm and holds it, then the absorber puts on a 2 N·m load and the step is held again for 60 s. The speed-loop test's sines then run under the load. It takes about 10 minutes.

### On the rig

**Setup:** absorber coupled, both drives on. **Sent:** a speed every 1 ms to the motor's drive; a torque every 1 ms to the absorber's drive. **Read:** both drives every 1 ms.

### On the simulator

Dip 5.905 ± 0.011 rad/s as the load comes on, recovered in 0.203 s; bandwidth 12.7508 Hz, unchanged from the free loop, since the simulated loop is linear.

### Sources

- Torres et al. (2026), Sec. 4.3 (tests DL-1 and DL-2) and Sec. 5.1.6 (Eq. 10).
- Decision 014.

## Position loop under load

Measures the position loop as the position-loop test does, but against a load.

### What it tells you about the motor

How much a load slows the joint's position response: comparing this with the free test gives Torres et al.'s load robustness indices on the datasheet.

### How it runs

Each trial holds the shaft for 2 s, with a 2 N·m load coming on after 0.5 s, then steps the angle 180° and holds it. The position-loop test's ±5° sines then run under the load. It takes about 6 minutes.

### On the rig

**Setup:** absorber coupled, both drives on. **Sent:** an angle every 1 ms to the motor's drive; a torque to the absorber's drive. **Read:** both drives every 1 ms.

### On the simulator

Bandwidth 3.7632 Hz against 4.0222 free: the absorber's own friction adds to the load.

### Sources

- Torres et al. (2026), Sec. 4.3 (tests DL-5 and DL-3) and Sec. 5.1.4 (Eq. 8).
- Decision 014.

## Disturbance rejection

Measures how far a shaking torque moves the shaft while the drive holds it still.

### What it tells you about the motor

How stiff the joint is against a disturbance at each frequency. The dynamic stiffness, torque over the angle it moves the shaft, is lowest at one frequency, and that is where a load would shake the joint most.

### How it runs

The motor's position loop holds the shaft while the absorber adds a ±0.5 N·m sine torque at 20 frequencies from 1 to 100 Hz, three trials. The test reports the lowest stiffness and its frequency, and Torres et al.'s Vibration Rejection Index, the range of the angle over the sweep. It takes about 2 minutes.

### On the rig

**Setup:** absorber coupled, both drives on. **Sent:** "hold this angle" to the motor's drive; a torque every 1 ms to the absorber's drive. **Read:** both drives every 1 ms.

### On the simulator

Lowest stiffness 7.1748 ± 0.0029 N·m/rad at 2.64 Hz; VRI 0.1335 rad.

### Sources

- Torres et al. (2026), Sec. 4.3 (test DL-4) and Sec. 5.1.5 (Eq. 9).
- Ellis and Lorenz (1999), Eq. 9: dynamic stiffness.
- Decision 015.

## Efficiency map and envelope

Maps the motor and drive's efficiency over speed and torque, and finds the torque it can reach at each speed.

### What it tells you about the motor

Where the motor wastes least energy, which sets a robot's battery life, and the envelope of torque against speed that the bus voltage allows. The nominal speed, where the envelope's current falls to the continuous current, is the motor's rated working point.

### How it runs

The absorber holds each speed from 20 to 240 rpm in 20 rpm steps while the motor's drive ramps its current to each level, 1 to 6 A. Each point settles, is recorded and ramps back down. Efficiency is the cradle's torque times the speed over the bus voltage times the bus current, so it is the motor's and the drive's together. A map holds for one bus voltage, which the datasheet names. It takes about 8 minutes.

### On the rig

**Setup:** absorber coupled, both drives on; the cradle calibrated. **Sent:** each speed to the absorber's drive; each current ramp to the motor's drive; a tare to the cradle. **Read:** the cradle's torque, both drives' speeds, and the bus voltage and current.

### On the simulator

Peak efficiency 84.7% at 221 rpm and 1.68 N·m on a 36 V bus; nominal speed 180.3 rpm at 4.65 N·m.

### Sources

- Hsieh et al. (2023), Sec. 2.2, Eqs. 2 and 3.
- Lee et al. (2019), Sec. II-A.
- maxon motor (2009), p. 37: the rated working point.
- Decisions 020 and 028.
