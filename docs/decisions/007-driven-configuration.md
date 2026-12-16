# 007. Driven configuration and back-EMF measurement

- Status: Accepted
- Date: 2026-11-30
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Decision 001 chose how back-EMF is measured: the absorber spins the motor at constant speed while its phases are open, and the voltage is measured directly (the conventional no-load test in Bojoi & Armando). It left two things open: what measures the voltage, and its interface. Decision 006 added that once the rig has a second drive, a trip must disable both.

The rig plan has four configurations: locked (shaft pinned), driven (the absorber spins the passive motor), loaded (both active) and free. The back-EMF test (B3) and the cogging test (B5) both use the driven configuration, so this decision sets it up once for both. It also decides how the back-EMF test turns voltage and speed into constants.

The question to answer is what back-EMF reveals: the motor's flux linkage, which sets both its speed per volt (Kv) and its torque per amp (Kt). Measuring it gives a second, independent route to Kt, with no current or torque sensor involved.

## Options

### What measures the voltage

| Option | For | Against |
| --- | --- | --- |
| Analog Discovery 3 (AD3), one differential channel on phases A–B through an attenuating probe | Already in the rig plan for phase voltages; 14-bit; record mode streams to the PC at up to about 10 MS/s | Its own clock, so its samples carry their own timestamps (as the rig plan already requires); inputs are ±25 V from its ground and protected only to ±50 V DC, so it needs attenuation |
| The STM32 hub's ADC through a divider | Same clock as the torque readings | 1 kHz frames: harmonics above 500 Hz alias (at 200 rpm, the 11th harmonic is 550 Hz); floating phases need a differential front end anyway |
| The motor's own drive | No extra hardware | Ruled out in decision 001 |

### How each trial's amplitude is estimated

| Option | For | Against |
| --- | --- | --- |
| Peak of the waveform | Simplest; IEEE 1812's open-circuit test computes flux linkage from the peak open-circuit voltage (as described by Rallabandi et al.) | Includes harmonics and noise spikes |
| RMS × √2 (the conventional test in Bojoi & Armando) | Simple; averages noise | Assumes a sine. Reads high by √(1 + THD²): 0.5% at 10% THD, 3% at 25%. Bojoi & Armando: the result "must correspond only to the fundamental components" |
| Fundamental by FFT over a whole number of electrical periods | Industry practice: power analyzers use the FFT, with a PLL tracking the fundamental so the window holds whole cycles, and Yokogawa defines Ke from the RMS of the fundamental line-to-line voltage; also gives the harmonic content | The window must hold whole periods, or the fundamental leaks into other bins; needs the electrical frequency |
| Flux integration (the method Bojoi & Armando propose) | Works at uneven speed, even turning the motor by hand | Needs all three phases or the neutral, plus drift correction; meant for when there is no dynamometer |

### How a test gets the absorber and the voltage sensor

| Option | For | Against |
| --- | --- | --- |
| Optional devices on `Rig`, plus the configuration it is in; each test declares the configuration it needs | `TestProcedure` stays as it is; the rig has its devices (composition); one check before anything moves | A wrong rig is caught when the run starts, not by mypy |
| One rig class per configuration, with `TestProcedure` generic over it | mypy catches a mismatch | Changes the base class's interface and every existing test; heavier generics |

### What a trip does with two drives

| Option | For | Against |
| --- | --- | --- |
| Both drives wrapped in `SafeDrive`, sharing one latch | Any trip, or STOP, disables both; matches decision 006 | Two sets of limits to keep |
| Only the motor under test wrapped | Simpler | The absorber could keep spinning a tripped motor |

## Decision

- **The AD3 measures the line-to-line voltage V_AB** on one differential channel, through a probe or divider of at least 10:1. The open phases float anywhere up to the bus voltage, which reaches 60 V on the rig. At 10:1 that is 6 V at the inputs, well inside their ±25 V range.
- **The software sees a `VoltageSensor`.** Its `read_block(duration_s)` returns the last `duration_s` of samples as a `VoltageSeries` (times and volts), exactly like `TorqueSensor`. As decision 001 argued for torque, only `Clock.wait()` lets time pass, so the simulator and the rig behave the same way.
- **The amplitude is the fundamental, found by FFT over a whole number of electrical periods.** Instead of a power analyzer's PLL, the software uses the electrical frequency from the encoder (mechanical speed × pole pairs) to trim the record to whole periods. Where the record allows, it uses whole mechanical revolutions, so every pole pair counts equally. The fundamental bin gives the peak line-to-line amplitude, and the harmonics give THD, which is reported as a description of the waveform, not a pass/fail check. (Added 2026-12-07: the THD can count only harmonics below the Nyquist frequency, half the sample rate (Gao, Lecture 20, slide 14). It meant to count to the 40th, but stopped silently at the last bin of the spectrum: with the simulator's 1 kHz samples at 200 rpm, the 10th harmonic, which sits on the Nyquist frequency itself, where its bin depends on the samples' phase. It now stops below the Nyquist frequency (the 9th, there), each trial records the highest harmonic counted, and the datasheet names it. Faster trials count fewer harmonics, so the run's THD averages only the trials that count to the lowest, the fastest, which also have the most signal. On the rig, sample V_AB at 2 × 40 times the highest electrical frequency or more, 4 kHz at 200 rpm, behind an anti-aliasing filter.)
- **ke_ll is the slope of a straight-line fit** of amplitude against mean encoder speed across all trials, as the torque-constant test fits torque against current. It is reported with its 95% interval and R². The intercept is reported too: it should be near zero, and a large one points to a probe offset or gain error. Forward and reverse are also fitted separately and should agree.
- **The test reports, derived from ke_ll:**

  ```text
  ke_ll  = V_AB,peak / ω_mech                          V·s/rad (line-to-line peak per mechanical rad/s)
  Kv     = 60 / (2π · ke_ll)                           rpm/V
  Ke     = ke_ll · (1000 · 2π / 60) / √2               V_rms per 1000 rpm, line-to-line (common on datasheets)
  Kt     = (√3 / 2) · ke_ll                            N·m/A, ODrive's peak-current convention
  ```

  Why Kt = (√3/2)·ke_ll: each phase's back-EMF peak is p·ψ·ω, and the line-to-line peak is √3 times that, so ke_ll = √3·p·ψ. With current as the peak phase current (ODrive's convention; Lee et al., 2023), torque is 1.5·p·ψ·i_q, so Kt = 1.5·p·ψ = (√3/2)·ke_ll. ODrive publishes the same relation as kt = 8.27 / kv. For the BotWheel, the published 8.7 rpm/V gives 0.951 N·m/A and ke_ll = 1.098 V·s/rad. Comparing this Kt with the torque-constant test's result checks both tests, since they share no sensor.
- **Speeds: 25 to 200 rpm in 25 rpm steps, both directions, 3 trials each, in random order** (rig plan, test B3), with 2 s to settle and 3 s recorded. The 3 s covers one whole revolution at 25 rpm (2.4 s). That makes 48 trials, about 4 minutes. All of these are settings with limits (`param()`), like the torque-constant test's.
- **The back-EMF test tightens the speed limit to 23 rad/s (220 rpm).** There the back-EMF peak is 25 V, below the lowest bus voltage the safety layer allows (32 V). So the open phases never push current through the drive's diodes. Decision 001 notes those diodes conduct above about Kv × Vbus (313 rpm at 36 V), which brakes the motor and charges the bus. (Added 2026-11-30: the simulator showed that a step to 200 rpm overshoots by 10%, to 23.05 rad/s, and stays above the cap for only 15 ms, which readings every 0.1 s miss. So the test ramps its speed commands at 20 rad/s², which overshoots 0.93%. On the rig, the absorber drive's own velocity limit is the backstop, as decision 006 prescribes for firmware limits. With the ramps, the default protocol takes about 5 minutes rather than 4.)
- **`Rig` gains optional devices and a configuration:** `absorber: MotorDrive | None`, `voltage: VoltageSensor | None` and `configuration` (locked, driven or free; loaded comes later). (Added 2026-12-04: decision 014 adds the loaded configuration, set up as driven with both drives on.) Each test declares the configuration it needs. Before anything is enabled, `Run` checks that the rig is in that configuration and has the devices the test needs. That is one check in one place (Lecture 18, slide 21: "Validate inputs in one place"). The absorber is a `MotorDrive`, as decision 001 decided, so the rig has its devices rather than being a different kind of rig (slide 10: "Prefer composition when the relation is not a true is-a"). `TestProcedure` keeps its interface (slide 21: "Keep the base class interface small and stable").
- **Both drives are wrapped in `SafeDrive` and share one latch.** A trip on either drive, or STOP, disables both and latches, and `run.json` records which drive tripped and why. Each drive has its own limits: the motor's from its ratings, the absorber's from its own. A test may tighten both. The motor under test stays disabled for the whole back-EMF test, so its phases stay open.

(Added 2026-12-16: The sample rate must strictly exceed twice the highest frequency of interest (Gao, Lecture 20, slide 14). At 200 rpm and 15 pole pairs, the electrical frequency is 50 Hz. A 4 kHz stream places the 40th harmonic at Nyquist, so the estimator stops at the 39th. For the 40th, sample above 4 kHz with headroom for the anti-aliasing filter and check `thd_top_harmonic` in the summary.)

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The FFT recovers a known amplitude from a synthetic waveform with harmonics and noise | The estimator against a known answer, before any simulator is involved |
| On the same waveform, RMS × √2 reads high by √(1 + THD²), and the FFT does not | Shows why the fundamental is used (Bojoi & Armando) |
| A record that is not a whole number of periods is trimmed, and the amplitude is still right | Leakage is the FFT's known failure mode |
| Simulator: the back-EMF test recovers ke_ll = 1.098 V·s/rad, and Kt within 2% of 0.951 N·m/A | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18), with the same 2% as the torque-constant test |
| `Run` refuses a test whose configuration does not match the rig, before anything is enabled | One validation, in one place (Lecture 18, slide 21) |
| A trip on either drive disables both; STOP disables both | The shared latch (decision 006: a trip must disable both) |
| An absorber that overspeeds trips the 23 rad/s limit | Fault injection (Lecture 17, slides 9–10) |

## Consequences

- Pull requests:
  - this decision;
  - rig and simulator: `VoltageSensor`, the `Rig` fields, the configuration check, the shared latch, and a simulated driven configuration;
  - `BackEmfTest` in the window, together with the version bump to 0.2.0, then the tag `v0.2.0`.

  The cogging test (B5) then reuses the driven configuration.
- The simulator's driven configuration needs:
  - a velocity-controlled absorber on the motor's shaft;
  - an open-circuit V_AB from ke_ll, speed and electrical angle, with small 5th and 7th harmonics and noise, labelled as assumptions;
  - the torque sensor (the cradle) reading the motor's reaction torque: cogging and friction, with no current.

  `SimBench(locked=...)` becomes `SimBench(configuration=...)`.
- The window builds the bench for the chosen test's configuration. On the real rig, the configuration is physical: the operator fits the shaft lock or the coupling. The shaft-lock interlock in the rig plan can confirm it in the hardware phase.
- Hardware phase:
  - AD3 record mode at 10 kS/s or more (Nyquist 5 kHz, the 100th harmonic at 200 rpm);
  - probe attenuation and calibration checked against a known voltage;
  - AD3 timestamps aligned to the hub's time (rig plan);
  - a `MotorDrive` adapter for the absorber's servo drive, with limits from its datasheet.
- This closes decision 001's open item on voltage measurement, and decision 006's note on a second drive.

## References

- Bojoi, R., & Armando, E. (n.d.). *Getting the back-EMF voltage constant of permanent magnet motors with just one lap wrist using GEN3i data recorder* [Technical article]. HBM. Conventional no-load test, pp. 2–3; fundamental component, p. 3; non-sinusoidal waveforms, p. 4. https://www.Hbm.com/fileadmin/mediapool/files/technical-articles-technotes-white-papers/Power_Analyzer_and_Electric_Power_Testing/Getting_the_Back_Emf_Voltage_Constant_of_Permanent_Magnet_Motors_with_Just_One_Lap_Wrist_using.pdf
- IEEE Std 1812, *IEEE Guide for Testing Permanent Magnet Machines* (2014; revised 2023). Open-circuit test as described in: Rallabandi, V., Taran, N., Ionel, D. M., & Zhou, P. (2017). Inductance testing according to the new IEEE Std 1812: application and possible extensions for IPM machines. *IEEE ECCE*, Cincinnati, OH, Sec. II. https://sparklab.engr.uky.edu/sites/spark/files/2017%20IEEE%20ECCE%20UKSpark%20Inductance%201812%20Std%20IPM.pdf
- Yokogawa Test & Measurement. Measuring back EMF: the electrical inertia of motors [Application note]. https://tmi.yokogawa.com/us/library/resources/application-notes/measuring-back-emf-the-electrical-inertia-of-motors/
- Yokogawa Test & Measurement (2021). How to make successful harmonic measurements [Application note AN-T-20210323-01]. https://cdn.tmi.yokogawa.com/1/1286/files/AN-T-20210323-01%20How%20to%20Make%20Successful%20Harmonic%20Measurements%20App%20Note%20Yokogawa%20Test%20Measurement.pdf
- ODrive Robotics. Component selection (kt = 8.27 / kv). https://docs.odriverobotics.com/v/latest/articles/component-selection.html
- Digilent. Analog Discovery 3 specifications (inputs, protection, resolution, record mode). https://assets.testequity.com/te1/Documents/pdf/digilent/Digilent_Analog-Discovery-3-Specifications_1123.pdf
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. §II-B-1 "Torque / Back-EMF constant".
- Lee, U. H., et al. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080. https://arxiv.org/abs/2310.00080
- Gao, J. (2026). MECH 410G Lecture 17, slides 9–10 and 16–18; Lecture 18, slides 10 and 21.

---

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
