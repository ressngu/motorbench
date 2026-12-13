# 027. Torque constant across rotor angles

- Status: Accepted
- Date: 2026-12-07
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The torque-constant test follows Lee et al. (2019, Sec. II-B-1): the rotor is locked, and the drive holds currents from −5 to 5 A in 1 A steps, 9 s each, five trials at each, with the first and last second left out. Lee et al. lock the rotor at one position and do not say which, and they do not discuss torque ripple or how the torque constant varies with rotor position. The rig plan's B2 asks for more: three lock angles, from −10 to 10 A in 2 A steps (audit finding F15).

The rotor's angle matters. With sinusoidal phase currents, as a field-oriented drive makes, any 5th and 7th harmonic in the phase back-EMF turns into torque ripple at six times the electrical angle. Summing e·i over the three phases gives, per unit of the fundamental,

T(θ) / T₀ = 1 + (E₇ − E₅) cos 6θ,

with E₅ and E₇ the harmonics' amplitudes over the fundamental's and θ the electrical angle. Locked at one angle, the test measures T₀ times that factor. The simulator's back-EMF has a 4% 5th and a 2% 7th harmonic, assumed until the back-EMF test measures them (decision 007); for those, Kt at one angle is off by up to 2%. Lee et al. found their torque and back-EMF constants 3% apart and suggested the back-EMF's shape as a cause.

The current range matters too. Above the continuous current, a motor's torque constant can fall as its iron saturates, which matters for an actuator used at its peak torque. Hsieh et al. (2023) characterize a motor across its full operating range, including torque saturation at high current. But a 9 s hold at 10 A is more heat than the safety layer allows: its I²t limit allows 8 s at 10 A (decision 006).

## Options

### Rotor angles

| Option | For | Against |
| --- | --- | --- |
| One angle, as Lee et al. | The source protocol as published; quickest | Off by the torque ripple at that angle, which is not known |
| Three angles, a third of the ripple's period apart (20° electrical) | Averaging cancels the 6th and the 12th harmonics, since cos(x), cos(x + 120°) and cos(x + 240°) sum to zero; three angles also measure the ripple | Three times as long; the operator relocks the rotor twice |
| A full turn in small steps, as a static torque-against-angle test | Measures every harmonic | Dozens of relockings; a cogging-style test does this better with the rotor turning (decision 008) |

### Current range

| Option | For | Against |
| --- | --- | --- |
| −5 to 5 A, Lee et al.'s range, within the continuous current | The source protocol; within the I²t limit at 9 s per level | Does not show saturation |
| −10 to 10 A in 2 A steps, the rig plan's | Reaches into saturation | 9 s at 10 A trips the I²t limit; shorter holds give the cradle less time to settle |
| Lee et al.'s range for Kt, and the current-loop step's 5, 10 and 15 A levels for Kt at high current | Kt stays the source's linear constant; the step test already holds 15 A for 0.25 s within I²t (decision 023), and the cradle reads its torque | Saturation is read at one angle; the ratio to its 5 A level cancels the angle's ripple |

## Decision

- **Three lock angles.** The test runs Lee et al.'s currents and trials at three lock angles, 20° electrical apart: 20° divided by the pole pairs, 1.33° of shaft angle for the BotWheel. Between angles the operator unlocks the rotor, turns it to the angle the window gives, and locks it again (decision 018's operator steps). A setting allows one angle, which reproduces Lee et al.
- **The analysis.** Each angle gets its own regression, Kt(θ) with its interval. The three values are fitted exactly by Kt₀ + a cos 6θ + b sin 6θ, at each angle's measured electrical angle, the drive's shaft angle times the pole pairs. The angles need not be exactly 20° apart, and the unknown offset between the shaft angle and the electrical angle only shifts the ripple's phase. Kt₀ is the torque constant on the datasheet, with its interval propagated from the three; √(a² + b²) / Kt₀ is the torque ripple, reported beside it.
- **High current.** The current-loop step reports the cradle's torque per amp at each of its levels, 5, 10 and 15 A, and each level's ratio to the 5 A one. A ratio below one shows saturation.
- **The rig plan's B2 changes.** Its three angles stay. Its ±10 A range is replaced by Lee et al.'s ±5 A for Kt and the step test's levels for high current, because 9 s holds at 10 A exceed the I²t limit.
- **The simulator.** The simulated motor's torque gains the ripple its own back-EMF harmonics imply, (E₇ − E₅) cos 6θ, so the simulator and the analysis agree on the physics. The implementation reports every result this moves.

## Consequences

- Kt no longer depends on where the rotor happened to lock, to within the 18th harmonic.
- The test takes about 25 minutes instead of 8, with two operator steps.
- The datasheet gains the torque ripple at standstill and the saturation ratios at 10 and 15 A.
- Tests that lock once (the current step, the cradle's resonance, the locked rig check) still read their torque per amp at one angle. Their purposes are dynamics and commissioning, not Kt, and the datasheet says so.
- The software-in-the-loop test shows the bias: on the simulator, one angle reads off by the ripple at that angle, and the three-angle Kt₀ comes back within its interval.

- (Added 2026-12-07: as built in v0.19.0.)
  - **The harmonics' signs.** E₅ and E₇ are the signed fractions in the simulator's line-to-line back-EMF, sin θ + E₅ sin 5θ + E₇ sin 7θ, not magnitudes. Another phase between the harmonics shifts the ripple's phase, which the fit does not need.
  - **The relock.** The drive turns off, and the status bar gives the turn and the angle it reaches on the window's new Angle reading, each angle the spacing on from where the first locked. The analysis uses the angle the drive measures during each angle's trials, so the turn need not be exact. The test reads the angle once the operator presses Continue, and asks again if the rotor is more than half a spacing from it, so no angle's 8 minutes go to a lock too near another. Each angle starts with its own tare. The test always declares an operator, so a one-angle run asks for one too.
  - **The angles' uncertainty.** The drive reads its angle in whole counts, 0.1125° of shaft angle on the simulated BotWheel, so each electrical angle is uncertain within 15 × 0.1125° / 2 either way. An error in an angle acts on the fit as an error in its slope of Kt(θ)'s gradient there times the error. That Type B term goes into Kt₀'s interval with each slope's own, and the coverage factor comes from the effective degrees of freedom (GUM, Sec. G.4.1). It is the larger part: on the simulator, Kt₀ = 0.95109 ± 0.00080 N·m/A, where the slopes alone give ±0.00012. A Monte Carlo gives ±0.00078. A new setting holds the resolution.
  - **The ripple's interval** comes from the same weights, to first order. On the simulator the ripple reads 2.021 ± 0.086% against the 2% the simulator applies; a Monte Carlo gives ±0.082%.
  - **One angle.** On the simulator, locked at 0, Kt reads 0.93190 ± 0.00025 N·m/A, 2.0% low and far outside its interval. The current step's torque per amp, the cradle resonance's gain and the locked rig check's torque per amp move by the same −2.0%. Their datasheet rows now say "at one rotor angle".
  - **The simulator.** The ripple factor multiplies the q-axis current's torque, the drive's and the shorted phases'. The shorted phases' d-axis current meets the harmonics too, in a ripple that averages to zero over a turn; it is left out. The tests whose motor turns while carrying current move by 0.8% or less: the lowest dynamic stiffness 0.8%, the shorted drag's L/R 0.2%, the loop tests' bandwidths 0.3% or less. The disturbance test's linear model leaves the ripple out, as it leaves out cogging and Coulomb friction.
  - **On the rig.** The window shows the last reading the test took, so while the test waits for the relock, the Angle reading does not follow the rotor; it shows where the rotor locked once Continue is pressed (audit F27).
- (Added 2026-12-10: what the fit shows, after the review of v0.32.0.)
  - **The fit is exact.** Three slopes determine Kt₀, a and b with nothing left over, so they cannot test the sixth harmonic's form. The form rests on the back-EMF's harmonics, as the Context derives it, not on the three values. At angles exactly 20° electrical apart, Kt₀ is the plain mean of the three slopes. The fit changes their weights only where the measured angles miss that spacing, as the drive's whole counts and a relock by hand make them. On the simulator the angles are 20.25° apart, twelve counts, and the weights are 0.328, 0.343 and 0.328. Kt₀ is 0.95109 N·m/A and the plain mean 0.95095 N·m/A, both within the interval of ±0.00080 N·m/A around the 0.951 applied. On the rig, a relock several counts off would leave the plain mean biased by part of the ripple, and the weights remove that part.
  - **The 12th harmonic.** It cancels from Kt₀, as the Options say, but at three angles a third of the 6th's period apart it cannot be told from the 6th, so a 12th harmonic would change a and b and the ripple reported. The simulator has none. Four to six lock angles, which the setting allows, leave residuals that would show any harmonic other than the 6th.
  - **The plot.** v0.32.0 drew Kt₀ + a cos 6θ + b sin 6θ through the three slopes (decision 034). A curve of three terms passes through any three points, so it showed the model rather than evidence for it, and v0.33.0 removed it (audit F47). The panel shows each angle's slope and Kt₀, each with its 95% interval.
- (Added 2026-12-12: mid-run shaft-lock re-check, audit F81.) The relock loop checks `rig.interlocks.read().shaft_locked` alongside the angle tolerance and re-prompts with the existing `RelockRotor` step until the pin is engaged, preserving earlier angle trials while keeping the drive off. Before taring and re-enabling the drive, the procedure also calls `check_interlocks()` so an engaged E-stop stops the run cleanly.

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-B-1: −5 to 5 A at 1 A intervals, 9 s per trial, 1 s removed at each end, five trials; the rotor held stationary; Kt and the back-EMF constant 3% apart. https://par.nsf.gov/servlets/purl/10297861
- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. Torque saturation across the full operating range. https://doi.org/10.3390/act12080318
- Odhano, S. A., et al. Identification of three-phase IPM machine parameters using torque tests. University of Nottingham repository: torque measured with DC currents at several rotor positions to identify the torque constant. https://nottingham-repository.worktribe.com/output/831893
- Decisions 006 (I²t), 007 (back-EMF harmonics), 008 (cogging), 018 (operator steps), 023 (the current-loop step).
- Rig plan, test B2.
- Gao, J. (2026). *Software Testing and Test Pipelines* (MECH 410G Lecture 17): slides 16 to 18.
- JCGM 100:2008, *Evaluation of measurement data: Guide to the expression of uncertainty in measurement* (GUM). Sec. 4.3.7, a rectangular distribution's standard uncertainty, a/√3; Sec. 5.1.2, propagation; Sec. G.4.1, the Welch–Satterthwaite effective degrees of freedom, truncated to the next lower integer (Note 1); Sec. G.4.3, infinite degrees of freedom for a Type B term treated as exactly known. https://www.bipm.org/en/doi/10.59161/JCGM100-2008E

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
