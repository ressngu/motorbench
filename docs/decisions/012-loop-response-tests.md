# 012. Speed-loop and position-loop tests

- Status: Accepted
- Date: 2026-12-03
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The proposal's goal includes frequency-response estimates with Bode and Nyquist plots (README). Decision 011 left them out because the torque cradle follows only about 10 Hz (decision 008). That limits torque alone. A drive's speed and position loops can be measured from the drive's own readings with nothing on the shaft, and both motivating papers measure them that way:

- **Torres et al. (2026, Sec. 4.1)** define four no-load tests. NL-1 steps the speed from 0 to the nominal speed and holds it for 10 s, NL-2 drives speed sines from 1 to 400 Hz, NL-3 steps the position by π rad for 10 s, and NL-4 drives position sines of ±π rad from 1 to 50 Hz. Each frequency gets five periods. The steps give the rise time, overshoot, steady-state error and their Dynamic Stability Score (DSS, Eq. 6).
- **Lee et al. (2019, Sec. II-D)** step the position loop by 180°, 360° and 720°, 3 s each, five trials, for the rise time, overshoot, settling time and steady-state error. For the frequency response they drive a filtered random reference, estimate the response with Blackman–Tukey spectra, and take the bandwidth where the gain crosses −3 dB. Their position loop reached 15 to 20 Hz (Sec. III-D).

Neither paper reports stability margins or a Nyquist plot, which the proposal asks for. The simulator has a PI speed loop tuned for a 10 Hz crossover but no position loop.

## Options

### Excitation

| Option | For | Against |
| --- | --- | --- |
| Stepped sine, one frequency at a time (Torres et al.) | All the signal is at one frequency, so a fitted sine rejects noise and harmonics, and distortion shows as a poor fit (Pintelon and Schoukens, 2012, Sec. 5.2.2) | Slow: several periods at each frequency |
| Filtered random reference with a spectral estimate (Lee et al.) | Every frequency at once; coherence flags poor estimates | Needs window, overlap and averaging choices; less signal at each frequency |
| Swept sine (chirp) | Fast | The loop's transients mix with its response; neither paper uses it |

### How each frequency is measured

| Option | For | Against |
| --- | --- | --- |
| Least-squares fit of an offset and a sine at the test frequency, to the command and to the reading | Works at any frequency; R² shows how much of the reading is the sine | None found at this scale |
| A Fourier transform of whole periods | Standard | Needs a whole number of readings per period, which log-spaced frequencies at 1 ms do not give |

### Where the speed sine is centred

| Option | For | Against |
| --- | --- | --- |
| About zero, as Torres et al. do | Their protocol exactly | Coulomb friction flips twice a period, so the response depends on the amplitude |
| About a speed above zero | Friction stays constant, so the loop is linear about the centre | Departs from Torres et al. |

### How the open loop is found

| Option | For | Against |
| --- | --- | --- |
| L = T / (1 − T), from the measured closed loop T | Uses only the command and the reading | Holds only with unity feedback of the signal read; noisy where T is close to 1 |
| Add a signal inside the loop and measure on both sides of it | The usual direct method | Needs the drive's internal signals at 1 kHz; the bench reads only its outputs |

## Decision

- **Two tests on one template.** `SpeedLoopTest` and `PositionLoopTest` share `LoopResponseTest`, in the free configuration (decision 007). Each trial rests for 1 s, steps and holds for 3 s, waits 1 s at the sine's centre, then drives a sine at each test frequency from the lowest. There are five trials, as Lee et al. ran.
- **Steps.** The speed loop steps from rest to 100 rpm. The BotWheel publishes no nominal speed, and 100 rpm is about 40% of its 244 rpm no-load speed at 36 V (decision 006), so the current stays within its continuous rating. The position loop steps 180°, as both papers do. The hold is 3 s, as Lee et al. used; Torres et al.'s 10 s is a setting.
- **Step results.** Rise time from 10% to 90%, overshoot, and settling time to within 2%, as Åström and Murray (2008, Sec. 5.3) define them. Steady-state error is the command less the final value, as a share of the step. DSS is the peak to peak of the last 20% of the hold over the step (Torres et al., Eq. 6). The start is the mean of the last half of the rest, and the final value the mean of the last 20% of the hold. A response that covers less than a tenth of the step, as from a drive that is not following, gets no times.
- **Sines.** Each frequency gets two periods to settle, then the five that are fitted (Torres et al.). The drive is commanded and read every 1 ms; on the rig, over CAN at 1 Mbit/s, with the drive's encoder messages set to 1 ms instead of their 10 ms default (ODrive Robotics, CAN protocol). The speed sine is 100 ± 50 rpm, at 20 frequencies from 0.5 to 100 Hz. It must stay between 10 and 190 rpm, above zero so friction stays constant and well under the 30 rad/s (286 rpm) safety limit. 100 Hz keeps ten readings a period and is ten times the loop's design bandwidth. The position sine is ±5° about where the step ends, from 0.5 to 30 Hz. Following it at the highest frequency may take no more than 20 rad/s, the position loop's speed limit. Torres et al.'s ±π rad would pass that limit above 1 Hz, and the response would then show the limit, not the loop.
- **Response.** Each fitted sine is a phasor on the bench's clock, so T, the reading's phasor over the command's, includes every delay between them, including the 1 ms each command is held. A frequency is used only if every trial's fit has R² ≥ 0.85, by analogy with the coherence above 0.85 that Lee et al. (2019, Sec. II-B-2) required.
- **Bandwidth.** The first frequency where the gain falls below −3 dB, interpolated in log frequency (Lee et al.).
- **Margins.** The open loop is L = T / (1 − T). This holds because the drive feeds back the same estimate the bench reads: ODrive's encoder messages carry its own position and velocity estimates. The phase margin is read where |L| first falls through 1, and the gain margin where the phase of L then falls through −180° (Åström and Murray, 2008, Sec. 9.3). A margin not reached within the tested frequencies is left out. The plot shows the Bode plot of T, the Nyquist plot of L with the unit circle and −1, and the steps.
- **Uncertainty.** Each result is the mean over the trials with a 95% interval from Student's t, as in the other tests. The Bode plot shows each frequency's interval.
- **Simulator.** A position loop like ODrive's cascade: a proportional gain on the angle gives the speed command for the PI speed loop (ODrive Robotics, Control). The gain is 2π × 3 rad/s per rad, an assumption that makes it about three times slower than the speed loop, and the speed command is limited to 20 rad/s, like ODrive's `vel_limit`. `MotorDrive` gains `set_position` (a dated note in decision 001). `SafeDrive` passes on a position command only if it is a number; the speed limit still applies to every reading.
- **Window.** The live plot shows the gain at each frequency on a log axis (`LivePlot.x_log`), and the time plot shows the shaft speed. A run has about 300,000 readings, so the time plot draws each pixel's highest and lowest. Progress counts points: each step and each frequency.
- **Datasheet.** The bandwidth, the phase margin, the gain margin when reached, the rise time and the overshoot, each named for its loop.
- **Not now.** The current loop's response (Torres et al., LR-1 and LR-2) needs a signal into the drive and a fast current probe, and a finer simulator step. The loaded tests (DL-1 to DL-5) need the absorber as a load. Both wait for the hardware phase. Torres et al.'s composite indices (BWPI, UBUL and others) need a nominal speed the BotWheel does not publish.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The sine fit recovers a known amplitude and phase, leaves out a harmonic while R² reports it, and the response recovers a known gain and delay | The fit and the timing |
| A first-order loop's bandwidth is its −3 dB point; L = 2 / (s + 1)³ has a 67.6° phase margin and a 12.04 dB gain margin; margins not reached are left out | The analysis, against closed forms |
| A second-order step gives its rise time, its 16.3% overshoot and its settling time; a short final value and a ripple give the steady-state error and DSS | The step results, against closed forms and Torres et al.'s Eq. 6 |
| The settings refuse a speed sine that reaches 10 or 190 rpm, and a position sine faster than 20 rad/s | The limits above |
| Each trial rests, steps and sweeps, with progress for each point and every reading recorded; each position trial starts where the last ended | The protocol |
| The safety layer passes only finite position commands; the simulator's position loop holds an angle and cruises at its limit | The new command |
| Simulator: the speed loop's response matches the simulator's exact linear loop within 0.1 dB and 0.5°, its bandwidth within 1%, and the continuous loop the gains were designed from within 0.2 dB below 20 Hz; its crossover is within 3% of 10 Hz | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |
| Simulator: without friction, the speed step matches the linear loop's, and the position loop's response matches within 0.6 dB and 1.5° | The same, for the step and the position loop |
| Simulator: friction lowers the position bandwidth, less at 20° than at 5° | The amplitude dependence Lee et al. saw |
| Simulator: a 180° step rises in Torres et al.'s ideal time, 0.8 × angle / speed limit (Eq. 5) | The large step, limited by speed |
| The window's frequency axis is logarithmic for the loop tests only | The window |

## Consequences

- One pull request: this decision, `loop_response.py`, `sweep.py`, `set_position` in the interface, the safety layer and the simulator, `LivePlot.x_log`, the window, the documents and the tests. It adds features, so the version becomes 0.5.0.
- On the simulated BotWheel (seed 1, five trials), the speed loop's bandwidth is 12.67 Hz, its crossover 10.24 Hz against the 10 Hz it was tuned for, and its phase margin 75.5°. Its phase stays above −180° up to 100 Hz, so no gain margin is reported. The step rises in 25 ms, overshoots 9% and settles in 0.18 s. The position loop at ±5° has a 4.01 Hz bandwidth and a 73° phase margin, and its 180° step rises in 128 ms, limited by speed.
- Friction makes the position loop's response depend on the amplitude. At ±5° its simulated bandwidth is 19% under the 4.97 Hz of the same loop without friction, and at ±20° it is 5% under. Lee et al. also saw responses change with the reference's size. Runs compared on one motor or between motors should use the same amplitude. (Added 2026-12-04: decision 015 fixed the simulated shaft, which stopped for a step at every reversal, even one the drive caused. The position loop at ±5° now has a 4.00 Hz bandwidth, 19% under the 4.97 Hz without friction, and 6% under at ±20°. Its phase margin and step are unchanged, and so are the speed loop's results.)
- The intervals are narrow on the simulator, whose speed reading has no noise. On the rig, the drive's estimates will widen them and lower R².
- (Added 2026-12-07: audit F13 and F18. Straight lines in dB against log frequency between the 20 test frequencies, 32% apart, read the bandwidth low: on the simulator 0.6% for speed and 1.3% for position, far outside the intervals. It is now read from a cubic spline through the same points, which reads the exact model within 0.02%. The speed loop's simulated bandwidth is 12.75 Hz and the position loop's 4.02 Hz. The margins keep straight lines, which read them within 0.04% and 0.07°. Since friction makes the results depend on the sine and the step, each datasheet row names them, such as "±5° sines" or "180° step", and the loaded tests name the load.)
- (Added 2026-12-08: audit F11. The simulator's 1 ms hold is inside the loop, as the drive's own control period is on the rig, so the margins rightly include it. A delay outside the loop is different: the command's latency on its way to the drive, or the age of the reading when it is logged, lags T's phase without being in the loop, and L = T / (1 − T) then reads the margins wrong. A 2 ms delay of this kind would move the simulated speed loop's phase margin from 75.5° to 70.1° and its crossover from 10.24 to 9.16 Hz, and would add a gain margin of about 20 dB that the loop does not have. Each loop test now has a "Delay outside the loop" setting, 0 ms by default and on the simulator, which multiplies T by exp(j2πfτ) before the margins are read. A pure delay leaves the gain, and so the bandwidth, as it is. On the rig the delay is measured, not guessed. Audit F22: Pintelon and Schoukens's Chapter 5, *Design of Excitation Signals*, was confirmed, but not the subsection 5.2.2 cited below.)
- The default runs take about 5 and 6 minutes at 1×, and about 5 s as fast as possible. Each run's `drive_states.csv` holds about 30 MB.
- On the rig, the commands go as CAN `Set_Input_Vel` and `Set_Input_Pos` messages, with no input filter, ramp or trajectory, since those input modes change the command before it reaches the loop (ODrive Robotics, Control).

(Added 2026-12-14: Following Åström and Murray (2008), Sec. 9.3, the two crossings are found independently. The first downward crossing of unity gain gives the phase margin. A downward crossing of −180° gives the gain margin, even if the gain never crosses unity or crosses it later. Where the phase crosses −180° more than once, the gain margin is read at the crossing whose gain is nearest unity, which is the smallest change in gain that brings the loop to −1. Noise in T near 1 is multiplied by |1 + L| in L, so a PI speed loop, whose phase starts just above −180°, can wrap below 1 Hz with 1% noise. Those crossings come where |L| is large, so they are never the one chosen; reading the lowest one instead gave a wrong gain margin in 200 of 200 such trials. With several crossings these values alone cannot establish stability. The search ignores T = 1 and detects a downward phase crossing locally at the wrap, so the initial phase cannot shift the result by a turn (audits F60 and F102).)

## References

- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.1 (NL-1 to NL-4), Sec. 5.1.1 (Eq. 5), Sec. 5.1.2 (Eq. 6). https://doi.org/10.3390/act15060301
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-B-2 (coherence), Sec. II-D and III-D (steps and frequency response). https://par.nsf.gov/servlets/purl/10297861
- Pintelon, R., & Schoukens, J. (2012). *System Identification: A Frequency Domain Approach* (2nd ed.). Wiley–IEEE Press. Sec. 5.2.2, stepped sine versus broadband excitations.
- Åström, K. J., & Murray, R. M. (2008). *Feedback Systems: An Introduction for Scientists and Engineers*. Princeton University Press. Sec. 5.3 (rise time, overshoot, settling time) and Sec. 9.3 (stability margins). https://www.cds.caltech.edu/~murray/amwiki/
- ODrive Robotics. CAN protocol (`Set_Input_Vel`, `Set_Input_Pos`, `encoder_msg_rate_ms`, 10 ms by default). https://docs.odriverobotics.com/v/latest/manual/can-protocol.html
- ODrive Robotics. Control ("a cascaded style position, velocity and current control loop"; input modes). https://docs.odriverobotics.com/v/latest/manual/control.html
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
