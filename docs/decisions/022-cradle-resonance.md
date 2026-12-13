# 022. Cradle resonance

- Status: Accepted
- Date: 2026-12-06
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The cradle holds the motor's stator on load cells, so it is a mass on a spring, and it reads a torque faithfully only well below its natural frequency. The rig plan's A2 measures that frequency. Until then, the cogging test trusts the cradle to 10 Hz, from the rig plan's rule of a fifth of the natural frequency (decision 008), and leaves out cogging orders above that. Decision 016 planned A2 as its fifth follow-up: a random current, with the response estimated as Lee et al. (2019, Sec. II-B-2) estimate their motor's. They keep only frequencies where the coherence between input and output is above 0.85. The simulated cradle is rigid, so it needs a mode of its own first.

With the rotor locked, the motor's torque acts between the locked rotor and the stator, so it reaches the cradle whole. The cradle's reading over the drive's current is then Kt at low frequency, shaped by the cradle's mode above.

## Options

### How the cradle is excited

| Option | For | Against |
| --- | --- | --- |
| A random current on the locked rotor (Lee et al.) | Every frequency at once, through the motor the rig already drives; the coherence shows where the estimate holds | Needs spectra, and many averages |
| A sine at each frequency, as the loop tests do (decision 012) | Each point is clean | Many minutes for the resolution a narrow mode needs |
| A tap with an instrumented hammer | The usual modal test | Another instrument, and outside the software |

### The estimate

| Option | For | Against |
| --- | --- | --- |
| H1, the cross-spectrum over the current's spectrum (Bendat and Piersol, 2010, Ch. 6) | Unbiased by noise on the output, here the load cells' | Biased low by noise on the input |
| H2, the torque's spectrum over the cross-spectrum | Unbiased by noise on the input | Biased high by the load cells' noise, which is the larger |

Both use Welch's averaged periodograms (Welch, 1967), with Hann windows of 2048 samples overlapping by half: 0.49 Hz apart at 1 kHz. Lee et al. use Blackman–Tukey estimates, which smooth the same way by averaging.

### Where the cradle stops being flat

| Option | For | Against |
| --- | --- | --- |
| −3 dB, as for the loops' bandwidths | Familiar | A lightly damped cradle reads 41% high before its gain falls |
| Where the fitted gain strays 10% from its low-frequency value | A range sensors are often specified over (Mayo, Endevco TP328) | At light damping, half as much band again as the rig plan's rule, where the reading is already 10% high |
| Where it strays 5% | At light damping it ends at about a fifth of the natural frequency, the rig plan's rule; at heavy damping it follows the damping | Stricter, so a narrower band |

## Decision

- **The test.** `CradleResonanceTest` runs on the locked rotor with the cradle's calibration, if there is one. Its speed limit is tightened to 2 rad/s, as the torque-constant test's is.
  - The cradle is tared with the drive off.
  - The drive then follows a random current: Gaussian white noise through a fourth-order Butterworth low-pass at 200 Hz, scaled to 1 A RMS, from a set seed.
  - The current runs for 1 s, then 60 s are recorded, sent and read every 1 ms in 1 s pieces. The cradle is read after each piece.
- **The analysis.**
  - The cradle's samples are interpolated to the drive's reading times, and both lose their means.
  - H1 and the coherence come from the spectra above. Frequencies up to the band with a coherence of at least 0.85 are kept.
  - The gain's magnitude is fitted on a log scale by least squares as a mass on a spring: g / √((1 − r²)² + (2ζr)²), with r the frequency over the natural frequency. The fit gives g, which is Kt, the natural frequency and the damping ratio ζ.
  - If the mode lies within the kept frequencies, it is fitted again up to twice its natural frequency. Above that, other things shape the response: on the simulator, its 1 ms steps, which pull a whole-band fit's gain 2% low; on the rig, the cradle's higher modes.
  - Intervals come from the covariance and Student's t.
- **The flat band.** It ends where the fitted gain first strays 5% from g. With no mode within the kept frequencies, the cradle is flat at least to the last of them, if every measured gain stays within 5%.
- **Results.** The datasheet lists:
  - the low-frequency gain, proportional to the cradle's readings (decision 019);
  - the natural frequency and damping ratio, if seen;
  - the flat band.

  Set the cogging test's cradle bandwidth from the flat band.
- **The window.** The time plot shows the drive's current, and the progress bar counts seconds. There is no plot for each trial.
- **The simulator.** `MeasurementParams` gains `cradle_natural_hz` and `cradle_damping_ratio`. The cradle's reading follows the torque through that mode, stepped exactly for a torque held over each 1 ms step, before its hysteresis and gain. The default, 0 Hz, leaves it rigid, so no other test's result changes.
- **The test list.** It comes last, after the calibration, so the cradle's two tests sit together.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The random current has its RMS and seed, and nothing above twice its band | The excitation |
| The model is g at low frequency and g / 2ζ at resonance | The model |
| The flat band ends where the gain reaches 1.05 for ζ = 0.05, about a fifth of the natural frequency, and where Butterworth's falls to 0.95 | The flat band, against closed forms |
| The random current through a known mode, 40 Hz at ζ = 0.05 and 25 Hz at 0.3, gives them back, Kt and the flat band; a rigid cradle is flat to the band at least, and the summary, datasheet and headline say so | The analysis |
| A short run reads the cradle each second, sends the current every 1 ms, and counts seconds | The protocol |
| It runs locked, with the speed held down; its datasheet lines | The rig and the datasheet |
| Simulator: a cradle with a mode settles on the torque and overshoots a step | The simulated cradle |
| Simulator: modes of 40 Hz at ζ = 0.05 and 25 Hz at 0.3 found within 0.2%, damping within 2%, flat band within 1%, gain within 0.5% of Kt; a rigid cradle reads Kt and is flat to 199 Hz at least, on the datasheet | Software-in-the-loop test of the whole chain, the drive's current loop and noise included (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `cradle_resonance.py`, the simulated cradle's mode, the documents and the tests. It adds a test, so the version becomes 0.14.0.
- On the simulator (seed 1, default settings):

  | Simulated cradle | Natural frequency | Damping ratio | Flat to | Closed form | Gain |
  | --- | --- | --- | --- | --- | --- |
  | 40 Hz, ζ = 0.05 | 39.99 ± 0.01 Hz | 0.0505 ± 0.0002 | 8.75 Hz | 8.75 Hz | 0.9486 N·m/A |
  | 25 Hz, ζ = 0.3 | 24.98 Hz | 0.3004 | 6.06 Hz | 6.06 Hz | 0.9509 N·m/A |
  | Rigid | none seen | — | at least 200 Hz | — | 0.9508 N·m/A |

  The simulator's Kt is 0.951 N·m/A.
- The light damping reads 1% high, outside its interval. The mode's half-power band, 4 Hz, spans only eight frequencies, and the window smears it. Segments of 1024 samples read it 3% high.
- The drive's current loop takes 15% off the RMS at a 200 Hz band: 0.85 A is read for 1 A asked. H1 uses the current read, so this does not bias the response.
- The run takes 62 s at 1× and under 2 s as fast as possible. It heats the winding with under 1.2 W.
- On the rig, the drive's current must be read every 1 ms (`Get_Iq`, decision 013), and the hub samples the load cells at 1 kHz on the same clock. The 200 Hz band stays under their 500 Hz Nyquist frequency.
- The simulated cradle stays rigid by default. A cradle with a mode would change the cogging test's result, which is what the flat band is for.

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-B-2. https://par.nsf.gov/servlets/purl/10297861
- Bendat, J. S., & Piersol, A. G. (2010). *Random Data: Analysis and Measurement Procedures* (4th ed.). Wiley. Ch. 6, Single-input/output relationships.
- Welch, P. D. (1967). The use of fast Fourier transform for the estimation of power spectra: a method based on time averaging over short, modified periodograms. *IEEE Transactions on Audio and Electroacoustics*, 15(2), 70–73.
- Mayo, S. Practical understanding of key accelerometer specifications. Endevco Technical Paper 328. "Frequency Response". https://www.endevco.com/contentStore/mktgContent/endevco/dlm_uploads/2019/02/TP328.pdf
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
