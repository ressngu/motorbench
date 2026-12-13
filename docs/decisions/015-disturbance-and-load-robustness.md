# 015. Disturbance rejection and load robustness

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Decision 014 added four of Torres et al.'s five load tests and left the last, DL-4, for this record, with their indices that compare loaded runs with free ones.

- **DL-4 (Sec. 4.3).** The actuator holds 0 rad in position control while a sine torque of 10% of its nominal torque is applied, from 1 to 400 Hz, five periods at each frequency. It "assesses vibration rejection and stability" under disturbances.
- **Vibration Rejection Index (Sec. 5.1.5, Eq. 9).** VRI = |max(e_θ) − min(e_θ)|, the range of the position error over the disturbance. Lower is better.
- **Load Robustness Index (Sec. 5.1.4, Eq. 8).** LRI_RT is the change in rise time under load over the free rise time; LRI_OS is the change in overshoot, in percentage points. Their only step under load is DL-5's position step, since DL-1 loads the shaft after the speed step.
- **BWPI and UBUL (Sec. 5.1.3, Eq. 7; Sec. 5.1.7, Eq. 11).** The free and loaded bandwidths over an ideal one, from datasheet values (Sec. 5.1.1, Eqs. 2–5): the time to reach the nominal speed at peak torque for speed, and the nominal speed with the step's size for position. Torres et al. call UBUL "a normalized descriptive metric rather than an absolute measure".

The VRI is one number for the whole sweep. It grows with the torque applied and is set by the frequency where the hold is weakest, which it does not report. Ellis and Lorenz (1999, Sec. V-F) describe that weakness as dynamic stiffness, "the ability of the system to maintain speed or position when subjected to a disturbance torque": torque over angle at each frequency. For a P position loop on a PI speed loop it is Js² + Bs + K_S + K_I/s (their Eq. 9), which the integral raises at low frequencies, the inertia at high ones, and which is lowest in between.

Torres et al. measure the torque with an inline transducer. This rig has none: the absorber's current and its Kt give the load (decision 014).

## Options

### Where the angle comes from

| Option | For | Against |
| --- | --- | --- |
| The drive's angle readings | Direct | 3200 counts a revolution, 0.0020 rad each. On the simulated BotWheel the swing is about 4 counts at 20 Hz and a sixth of a count at 100 Hz. |
| The drive's speed over jω | The speed is read every 1 ms with the angle; a sine's angle is its speed over jω, so no counts are needed | The drive's speed is an estimate, which it filters |

### What is reported

| Option | For | Against |
| --- | --- | --- |
| The VRI only (Torres et al.) | Their protocol | Does not say at which frequency the hold is weakest, and depends on the torque chosen |
| The VRI, and the dynamic stiffness at each frequency with its lowest value (Ellis and Lorenz) | Shows where the hold is weakest; on a linear loop, does not depend on the torque | Not in Torres et al. |

### The frequencies

| Option | For | Against |
| --- | --- | --- |
| 1 to 400 Hz (Torres et al.) | Their protocol | With readings every 1 ms, 400 Hz has 2.5 readings a period, too few to fit a sine |
| 1 to 100 Hz | Ten readings a period at the top, as in decision 012 | A quarter of their range. Above the speed loop's bandwidth, inertia does most of the resisting (Ellis and Lorenz), so the lowest stiffness is well inside it. |

### Which comparison indices

| Option | For | Against |
| --- | --- | --- |
| LRI, for the position step (Eq. 8) | Needs only the free and loaded position runs (decisions 012 and 014) | The speed step has nothing to compare, as in Torres et al. |
| BWPI and UBUL as well (Eqs. 7 and 11) | Torres et al.'s full set | Their ideal bandwidth needs a nominal speed, which ODrive does not publish for the BotWheel; choosing one would set the result |

## Decision

- **One test, on the loaded rig.** `DisturbanceTest` (loaded configuration, decision 014) holds the angle where the shaft starts, with the position loop. Torres et al. hold 0 rad, but on a wheel no angle is special. Each trial rests 1 s with no load, then the absorber's current follows a sine of the torque over its Kt at 20 frequencies from 1 to 100 Hz, spaced evenly in log. Each frequency gets two periods to settle and five that are fitted (decision 012). There are three trials, and the absorber's current ends at zero.
- **The torque.** 0.5 N·m by default, 10.5% of the BotWheel's nominal 4.76 N·m (decision 014), as Torres et al.'s 10%. It can be set from 0.05 N·m to the absorber's rated 2.39 N·m.
- **Dynamic stiffness.** At each frequency, sines are fitted to the absorber's current and to the motor's speed. The stiffness is K = Kt_abs · I / Θ, with Θ = Ω / (jω) (Ellis and Lorenz, Sec. V-F). A frequency is used only if both fits have R² ≥ 0.85 in every trial (decision 012). Each trial's lowest |K| and its frequency are averaged over the trials, with 95% intervals from Student's t. (Added 2026-12-12: for each trial whose minimum lies strictly inside the kept frequency grid, the lowest dynamic stiffness and its frequency are located by a local three-point quadratic fit in (log f, log |K|), matching the continuous interpolation approach of audit F13, whereas an endpoint or flat minimum falls back to the discrete grid frequency and omits its 95% interval rather than printing zero scatter across a 27.4% log-spaced grid; the residual asymmetric-valley interpolation bias is noted in `docs/uncertainty.md` as audit F63. On the simulated BotWheel at default settings, the reported minimum moves from 7.1748 N·m/rad at 2.63665 Hz to 7.1732 ± 0.0029 N·m/rad at 2.68345 ± 0.00094 Hz.)
- **VRI.** Each trial's range of the angle readings, less the hold angle, over its whole sweep (Torres et al., Eq. 9), averaged over the trials with a 95% interval. The datasheet gives it in rad; the headline, in degrees.
- **LRI.** The datasheet computes LRI_RT and LRI_OS (Eq. 8) from the latest position-loop runs with and without load, when both are there, in a "Load robustness" section.
- **BWPI and UBUL are left out,** for want of a published nominal speed. The datasheet lists the free and loaded bandwidths side by side.
- **Window and plot.** The live plot shows |K| in dB against frequency, on a log axis; the time plot shows the shaft speed. The saved plot shows |K| against frequency on log axes with the intervals, and the first trial's angle error over time.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| Readings of a known stiffness under a known sine give it back at 1, 10 and 50 Hz | The fits and the step from speed to angle |
| The VRI is the range of a known swing; the lowest stiffness and its frequency are found | The analysis |
| The summary, datasheet rows and headline; with no good fit, the stiffness is left out | The records |
| A short run reports each frequency, swings the absorber's current by the torque over its Kt and ends at zero; the second trial holds the same angle | The protocol |
| The test refuses a rig that is not loaded | The configuration |
| Two position runs with known steps give LRI_RT +0.250 and LRI_OS +5 points; one run gives no section | Torres et al.'s Eq. 8 |
| A step that would reverse the simulated shaft stops it only if friction can hold it | The simulator fix below |
| A step that ends exactly on its target has no overshoot | The rounding fix below |
| Simulator without Coulomb friction and cogging: the stiffness is within 1% and 1° of a linear model of the coupled shaft from 1 to 100 Hz, and the VRI within 5% of twice the torque over the model's lowest stiffness | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |
| Disturbance and position runs reach the datasheet, with the LRI | The records |

## Consequences

- One pull request: this decision, `disturbance.py`, the LRI in the datasheet, the simulator fix, the documents and the tests. It adds a feature, so the version becomes 0.8.0.
- On the simulated BotWheel (seed 1, three trials), the lowest dynamic stiffness is 7.232 ± 0.003 N·m/rad at 2.64 Hz, and the VRI is 0.134 rad (7.65°). It rises to about 1500 N·m/rad at 100 Hz, where Jω² is 1640 N·m/rad. Without Coulomb friction and cogging it is 6.96 N·m/rad at 3.36 Hz; the linear model's is 6.96 N·m/rad at 3.44 Hz.
- **The software-in-the-loop test found a simulator bug.** The simulated shaft stopped for one 1 ms step at every reversal, even when the drive, not friction, reversed it. Holding against a sine, the shaft reverses twice a period, so the lost steps made it up to 21% too stiff at 78 Hz. A reversal now stops the shaft only if the driving torque cannot overcome static friction. Of the earlier results, only the position loop's change, and by little: 4.00 Hz free and 3.76 Hz under load, against 4.01 and 3.77 (dated notes in decisions 012 and 014). The other tests' simulated results are unchanged.
- With the shaft fixed, the loaded position step ends exactly on its target, and the datasheet showed its overshoot as 0.000000000000013%: the mean of identical readings, rounded in the last bit. A peak less than a billionth of the step past the final value now counts as no overshoot.
- The fits are poorest at 1 Hz (R² 0.87 on the simulator). There the swing is slowest, so friction, which holds the shaft briefly at each reversal, and cogging distort it most. On the rig, the lowest frequencies may be the ones dropped.
- Cogging varies with angle. Where the angle swings less than a cogging period (1.3° at order 270), it adds a spring of up to its amplitude times its order (6.75 N·m/rad on the simulator), so the stiffness there depends on the hold angle. At the lowest stiffness the swing spans several periods, and cogging moves the simulated result by 1.5%.
- The test takes about 1.7 minutes at 1× and holds about 100,000 readings. The absorber's readings stay in the analysis but not yet in the run folder, as for the other driven and loaded tests. (Added 2026-12-04: they are now saved, in `absorber_states.csv`; see decision 005.)
- On the rig, the angle comes from the drive's speed estimate, which ODrive filters with `<axis>.config.encoder_bandwidth` (ODrive Robotics, hardware configuration). Near 100 Hz that filter's lag shows in the result, so the highest frequencies should be read with the setting in mind. The absorber's current must also come every 1 ms (decision 013).
- BWPI and UBUL can come later if a nominal speed is chosen and recorded with the run. (Added 2026-12-04: decision 020 measures the nominal speed with the efficiency map and adds BWPI and UBUL to the datasheet.)

## References

- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.3 (DL-4), Sec. 5.1.1 (Eqs. 2–5, ideal baselines), Sec. 5.1.3 (Eq. 7, BWPI), Sec. 5.1.4 (Eq. 8, LRI), Sec. 5.1.5 (Eq. 9, VRI), Sec. 5.1.7 (Eq. 11, UBUL). https://doi.org/10.3390/act15060301
- Ellis, G., & Lorenz, R. D. (1999). Comparison of motion control loops for industrial applications. *Conference Record of the 1999 IEEE Industry Applications Conference*, vol. 4, 2599–2605. Sec. III (Eq. 9) and Sec. V-F (dynamic stiffness). https://doi.org/10.1109/IAS.1999.799205
- ODrive Robotics. Hardware configuration (`<axis>.config.encoder_bandwidth`). https://docs.odriverobotics.com/v/latest/manual/hardware-config.html
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
