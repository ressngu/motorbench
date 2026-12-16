# 025. Rig checks

- Status: Accepted
- Date: 2026-12-07
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Every test assumes the same things of the rig. Each device stamps its readings with the run's clock (decision 005). A positive current command makes positive torque on the cradle (decision 001). The motor's drive, the absorber's drive and the shaft encoder agree on which way the shaft turns (decisions 007 and 008). The voltage probe's ratio is the one set (decision 007). The cradle, the encoder and the probe sample at the 1 kHz the analyses assume.

On the simulator all of these hold by construction. On the rig, each is set by wiring or a setting: the load cells' order, the encoder's direction, the probe's ratio, the hub's sample rate, the clock each stream is stamped with. The rig plan stores each stream with its own timestamps and aligns them to the hub's time, so a stream on the wrong clock is a real risk. A rig that breaks one of these still runs every test and gives wrong numbers, and the error shows only as a disagreement much later, if at all. The rig plan's first step is commissioning, before any parameter test.

Lecture 17 places hardware-in-the-loop tests above software-in-the-loop ones: the same code, now on the hardware. A short test that checks each assumption directly, on the rig as built, is that step for motorbench.

## Options

### How to check the rig

| Option | For | Against |
| --- | --- | --- |
| Run the torque-constant and back-EMF tests and look at the results | Nothing new | Minutes each; a wrong sign or ratio shows as a wrong number, not a named cause |
| A checklist in the manual | Nothing to code | Cannot measure timestamps or sample rates; easy to skip |
| Rig checks: short tests that measure each assumption and name what fails | Seconds each; the message says which device and what it gave; the run folder keeps the evidence | Two more tests in the window |

### What each check allows

| Quantity | Band | Why |
| --- | --- | --- |
| A 0.5 s wait on the clock | 0.495 to 0.55 s | Half a drive-reading period late at most |
| A reading's or block's newest sample before the clock's now | 0 to 0.05 s | The same; a stream on another clock fails |
| Sample rate, with times in order | At least 900 Hz | The 1 kHz the analyses assume, less 10% |
| The cradle at rest after taring | Within 5% of the test torque | Taring works |
| The drive's current against its command | Within 5% | The current loop holds a locked rotor's current closely |
| The cradle's torque per amp | The expected Kt within 30%, sign included | Catches a reversed cradle, a wrong arm (3×) and a current read as rms instead of peak (41%), yet passes the 5 to 10% by which Lee et al. (2023) found a back-EMF above its datasheet's |
| Speeds against the absorber's | Within 5%, sign included | Catches a reversed encoder or drive |
| The voltage's amplitude | ke times speed within 30% | Catches a probe ratio set wrong by 2 or more |

## Decision

- **Two rig checks, as tests in the window**, after the others in the list: `LockedRigCheck` for the locked rig (the drive and the cradle) and `DrivenRigCheck` for the driven rig (both drives, the shaft encoder and the voltage probe). Each is a `TestProcedure`, so it runs, stops and records like any test, behind the same safety layer.
- **The locked check** times the clock, tares the cradle, reads it at rest, then holds 1 A forward and backward: the drive's current and the cradle's torque per amp are checked each way.
- **The driven check** keeps the motor's drive off, as the back-EMF test does, and has the absorber turn the shaft at 30 rpm forward. The absorber's speed is capped at 7 rad/s.
- **Each check names its measurement and its band**, and the headline names every failure. The run completes either way: a failed check is a result, and the run folder keeps the readings behind it.
- **The expected Kt and ke are settings**, defaulting to the BotWheel's published values. On another motor, set them from its motor file (decision 024).

## Consequences

- On the simulator every check passes, and each fault is built into a test device that gets one thing wrong (a reversed cradle, a 3× arm, a cradle on another clock, a 500 Hz cradle, a reversed encoder, a probe set 1:1 for 10:1): each fails the check meant for it, and only that one. (Added 2026-12-09: every one of the 23 checks now has a fault of its own, among them a clock whose waits run long, a cradle never tared, a drive holding half its current, an absorber slower than asked and a drive reading turns, not rad/s; audit TST-4.)
- The checks do not cover the current probe or the operator; the current-loop step and the calibration check those themselves.
- On rig day the order is: the locked check, the cradle calibration (decision 018), then the driven check before the driven tests. (Added 2026-12-12: audit F66 moved each `clock.now_s()` capture to immediately after its device read so real read latency does not cause negative lags, and gave `span_s` a symmetric 5% upper slack, 0.95 to 1.05 times the requested duration. Audit F86 added a 5 to 50 °C idle `drive_temp_c` check to `LockedRigCheck`, raising the total from 23 to 24 checks across the two rig checks, and added `min_voltage_rate_hz` to `DrivenCheckSettings`, defaulting to 900 Hz for the 1 kHz simulator and set to 3,600 Hz on hardware to enforce audit F3's 4 kHz back-EMF rate. A separate loaded commissioning check for `ibus_a` and absorber Kt is deferred to the January hardware phase alongside audit F34 so the program retains 18 tests.)

(Added 2026-12-16: The 3,600 Hz threshold checks only the rate of the commissioning stream. At the BotWheel's 200 rpm back-EMF point, 3,600 Hz allows harmonics through the 35th. For a sweep through the 40th harmonic, set the minimum above 4,000 Hz, allow for filtering and verify the highest harmonic actually counted in the subsequent run (decision 007). The 900 Hz simulator threshold is unchanged.)

## References

- Gao, J. (2026). *Software Testing and Test Pipelines* (MECH 410G Lecture 17): slides 16 to 18, software- and hardware-in-the-loop testing. (Added 2026-12-07: the lecture's title corrected; it was given as *Testing*.)
- Lee, U. H., Shepherd, T., Kim, S., De, A., Su, H., Gregg, R., Mooney, L., & Rouse, E. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080. Sec. III-A2 (a back-EMF 5 to 10% above the datasheet's). https://arxiv.org/abs/2310.00080
- ODrive Robotics. ODrive Motors, BotWheel table (Kt 0.951 N·m/A, Kv 8.7 rpm/V). https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html
- Decisions 001, 005, 007, 008 (the conventions each check confirms) and 024 (motor files).

---

AI usage: options researched and text drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; I made the decisions and reviewed the text.
