# 023. Current-loop step

- Status: Accepted
- Date: 2026-12-06
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Torres et al. (2026, Sec. 4.2) define two locked-rotor tests of the torque loop:
- **LR-1.** The torque reference steps to the actuator's peak torque and is held for 0.25 s, with intermediate steps if the peak is high. The torque measured is compared with the torque estimated.
- **LR-2.** A sine reference of the nominal torque sweeps from 1 to 1500 Hz, five periods at each frequency.

The P90 rises in 1.20 ms, and both their actuators' bandwidths are near 1.2 kHz (Sec. 6.1.2). (Added 2026-12-07: exactly, 1228.5 Hz for the P90 and 1290 Hz for the GL80, Table 3.) They give no metric for either test. Decision 016 planned the current loop's response as its sixth follow-up and left open how to drive and read the current fast enough.

For the BotWheel, the torque loop is the drive's current loop. ODrive sets that loop's gains from the phase resistance and inductance "to create a critically-damped controller with a -3dB bandwidth" at `current_control_bandwidth`. That is a first-order closed loop, so its 10–90% rise time t_r gives its bandwidth: f = ln 9 / (2π t_r) ≈ 0.35 / t_r. The simulated drive's loop is first-order at 1000 rad/s, 159 Hz, so it rises in 2.2 ms.

The rig's limits:
- **The drive's own readings.** The drive reports its current over CAN at most every 1 ms (`Get_Iq`, decision 013): two readings in the rise.
- **The cradle.** It reads faithfully only up to its flat band, which is about 10 Hz until the rig measures it (decisions 008 and 022).
- **The current command.** The S1 has no analog input, and its isolated pins are digital only (decision 016). A current reference changes only as fast as CAN commands arrive.

## Options

### Which test

| Option | For | Against |
| --- | --- | --- |
| LR-1, the steps | One command each, so CAN is fast enough; the rise gives a first-order loop's bandwidth | No frequency response, so a loop that is not first-order shows only as overshoot |
| LR-2, the sweep | The loop's whole frequency response | 1500 Hz needs a reference updated at 3 kHz or more; CAN commands at 1 kHz make a staircase that stops at 500 Hz |
| Both | Torres et al.'s full set | LR-2 cannot run on the S1 as it is |

### How the current is read

| Option | For | Against |
| --- | --- | --- |
| The drive's `Get_Iq` at 1 ms | No new hardware | Two readings in a 2 ms rise |
| A Hall probe on a phase lead, the ACS724 (120 kHz bandwidth), read by the AD3, as decision 016 planned | Fast, and independent of the drive | Reads one phase, so it depends on the rotor's angle |
| The drive's firmware oscilloscope, at 8 kHz | Inside the drive | Barely documented (decision 016) |

### One phase or the current vector

| Option | For | Against |
| --- | --- | --- |
| One probe; each step normalized by its own final value; the probe's share of the drive's current checked | One probe and one channel | At some angles the phase carries almost none of the current |
| Two probes, for the whole current vector | Any angle | A second sensor and channel |

## Decision

- **The test.** `CurrentStepTest` runs on the locked rotor with a probe and the cradle's calibration, if there is one. Its speed limit is tightened to 2 rad/s.
  - The cradle is tared with the drive off.
  - In each of five trials, the drive steps from zero to 5, 10 and 15 A: the BotWheel's 15 A peak, with Torres et al.'s intermediate steps. Each level is held 0.25 s after 2 s at zero.
  - The drive is read every 10 ms. After each hold, the probe's samples from 5 ms before the command to the end of the hold are read, and so are the cradle's over the hold.
- **Each step.** The probe's start is its mean before the command, and its final value its mean over the last 20% of the hold.
  - Rise, overshoot and settling are as Åström and Murray (2008, Sec. 5.3) define them.
  - The rise is read from the samples. Overshoot and settling are read from their moving mean over 0.25 ms, and overshoot counts only past five of that mean's standard deviations. Otherwise noise reads as overshoot: 1.5% at 5 A. (Added 2026-12-12: the unsmoothed 10–90% rise time is kept so default runs remain unchanged, while three guards handle readback latency and low signal-to-noise steps under audit F61. First, `execute()` widens the probe read with a 50 ms margin whenever readback latency clips the 5 ms pre-step window, and `measure_step()` slices drive states and cradle torque against their own end times and rejects missing or non-finite baselines. Second, `settling_s` returns `NaN` when five times the smoothed steady-state noise reaches or exceeds the 2% settling band. Third, unsmoothed rise time and bandwidth are omitted when raw steady-state normalized probe noise exceeds 2%, corresponding to a signal-to-noise ratio below 50.)
  - The bandwidth is 0.35 over the rise.
  - The probe's share is its step over the drive's steady current. If that share is under 0.3, the test stops and asks for the rotor to be locked a few degrees on.
  - The cradle's torque over the drive's current checks the torque, as LR-1 compares the torque made with the torque estimated.
- **Results.** Each level's rise time with its 95% interval, overshoot and settling time. The loop's bandwidth comes from the smallest step, the least likely to meet the voltage limit. The torque per amp is proportional to the cradle's readings (decision 019). The live plot shows each step's rise time against its level, and the plot shows every step and the rise times.
- **`CurrentProbe`.** A new device: `read_block(duration_s)` returns a `CurrentSeries` of one phase's current, like the voltage probe. `Rig` gains an optional `current_probe`, and a test declares `needs_current_probe`. The run folder saves its samples as `current_samples.csv`.
- **The simulator.** Only the locked bench gets a probe, on phase A, sampling at 20 kHz with 0.02 A of noise.
  - Within each 1 ms step, the simulated current follows an exponential toward the step's target, and the drive's update lands on it exactly.
  - The probe keeps only where that path changes, and samples it when read.
  - Phase A carries the q-axis current times cos θ_e, with θ_e counted from where the q axis lines up with phase A.
  - The probe draws its noise from a sixth random stream, so the other five, and every other test's result, are unchanged.
- **LR-2 waits.** It needs a current reference faster than CAN, such as the AD3 driving an analog input on another drive.
- **The test list.** The test comes last, after the cradle's resonance.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| A first-order step rises in τ ln 9, settles within 2% after τ ln 50 and does not overshoot; its bandwidth is 1/(2πτ); its torque per amp is the cradle's | The measures, against closed forms |
| A second-order step with ζ = 0.6 overshoots by exp(−πζ/√(1−ζ²)) within 2% | Overshoot that is there is found |
| Noise of 0.4% of the step is no overshoot | Noise that is not overshoot is not counted |
| A phase carrying 20% of the current stops the test; one carrying −50% is fine | The probe's share |
| The levels follow the settings; the summary takes the bandwidth from the smallest step; its datasheet lines | The settings and results |
| A short run steps each level in each trial and keeps the probe's samples | The protocol |
| It needs the locked rotor and a probe, and holds the speed down | The rig |
| The current samples are saved as CSV rows | The run folder |
| Simulator: the probe sees the loop's exponential every 50 µs, landing on the drive's reading; phase A carries iq cos θ_e, all of it at 0° and none at 90°; only the locked bench has a probe | The simulated probe |
| Simulator: every step rises within 2% of τ ln 9 and settles within 0.2 ms of τ ln 50, with no overshoot; the bandwidth is within 1% of 159.2 Hz; the torque per amp within 0.2% of Kt; a probe at 90° stops the run | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, the probe, `current_step.py`, the documents and the tests. It adds a test, so the version becomes 0.15.0.
- On the simulated BotWheel (seed 1, default settings):
  - The loop's bandwidth is 159.3 ± 1.5 Hz, against 159.2 Hz built in.
  - The rise is 2.197, 2.193 and 2.198 ms at 5, 10 and 15 A, against τ ln 9 = 2.197 ms.
  - Each step settles in 3.85 to 4.05 ms, against 3.91 ms. Near the 2% band the current changes slowly, so noise moves the settling time.
  - No step overshoots.
  - The torque per amp is 0.9508 N·m/A.
  - The run takes 35 s at 1×.
- On the rig, the rise should lengthen with the level. A 15 A step in 2.2 ms needs L di/dt of about 25 V at first, more than the 16 V the drive can apply. The simulated drive leaves L di/dt out of its voltage limit (decision 016), so it cannot show this. The intermediate steps will.
- Each 15 A step uses 50 A²s of the motor's 600 A²s I²t budget, and the 2 s rests at zero give it back.
- The AD3 must timestamp the probe's samples on the run's clock, as the hub does the cradle's, and sample at 20 kHz or more.

## References

- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.2 (LR-1, LR-2), Sec. 6.1.2. https://doi.org/10.3390/act15060301
- Åström, K. J., & Murray, R. M. (2008). *Feedback Systems: An Introduction for Scientists and Engineers*. Princeton University Press. Sec. 5.3.
- ODrive Robotics. API reference (`current_control_bandwidth`). https://docs.odriverobotics.com/v/latest/fibre_types/com_odriverobotics_ODrive.html
- Allegro MicroSystems. ACS724 datasheet (120 kHz bandwidth). https://static6.arrow.com/aropdfconversion/83778cb96f41e2b96b29c62e47bac5f73f17751f/acs724datasheet.pdf
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
