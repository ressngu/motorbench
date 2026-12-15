# Uncertainty

What each reported interval holds, and what it leaves out (audit items UNC-1 and UNC-2). Every ± is half of a 95% interval. A Type A part comes from the test's own scatter, with Student's t for its degrees of freedom (`intervals.py`). A Type B part comes from elsewhere, such as the cradle's calibration (GUM, Sec. 4). When a value has both, the datasheet adds them in quadrature.

## Each result

| Test | Result | Type A part (degrees of freedom) | Type B part | Left out |
| --- | --- | --- | --- | --- |
| Torque constant | Kt | A line through 11 current levels (9) at each of 3 lock angles, through the ripple fit's weights, with the effective degrees of freedom (GUM G.4.1) | The cradle's calibration, W (decision 019); the angle reading's resolution, half a count either way, through Kt's gradient against angle (decision 027) | The drive's current reading; the ripple's 18th harmonic, which the three angles cannot tell from Kt |
| Torque constant | Torque ripple | For amplitude A, the slope weights of 100 A/Kt are (100/Kt)(w_A − (A/Kt) w_Kt). The same weights carry the angle terms (GUM Sec. 5.1.3, audit F101). | The angle reading's resolution | The ripple's 12th harmonic, which three angles cannot tell from the 6th |
| Phase | R and L | Mean of 5 trials (4) | – | The drive's method; the thermistor in the 25 °C correction |
| Back-EMF | ke, and Kt, Kv and Ke from it | Line through 16 speeds (14) | – | The voltage probe's ratio and the AD3's gain, which the datasheet's notes name |
| Back-EMF | THD | None | – | Harmonics above the one it names (F3) |
| Cogging | Dominant order's amplitude, as read | Mean of 3 trials (2) | W, plus the rig file's cradle quantization step δ as δ / √3 (k = 2 from u_q = δ / (2√3), GUM Sec. 4.3.7; decision 019, audit F30) | The viscous drag on the speed ripple, 0.9% low on the simulator, which the datasheet adds back (below); the angle bins, 0.07 to 0.09% low on the simulator and up to 0.18% at an even speed (decision 008, F12); cradle nonlinearity below the calibrated range (calibration's fluctuation-based r is excluded to avoid double-counting white noise already in the trial scatter); the peak-to-peak cogging, its order and the drag, which carry no interval on the datasheet (F74) |
| Cogging | The speed ripple at that order, in phase and in quadrature | Mean of 3 trials (2), in phase | – | The encoder's counts, 0.002% on the corrected amplitude (UNC-4) |
| Shorted drag | Damping, L/R | Fit through 12 speeds (10) | W, on the damping | Copper's coefficient in the temperature correction |
| Thermal | Thermal resistances and capacities, continuous and 20 s currents | Fit's covariance (readings less the fitted parameters); the currents from it | – | The thermistor's accuracy; the two-node model's form; the two time constants, `tau_winding_s` and `tau_motor_s`, which carry no interval (F71) |
| Speed and position loops, free and loaded | Bandwidth, margins, step | Mean of 5 trials (4) | – | The spline's own interpolation, 0.01% on the speed bandwidth (F13); any delay outside the loop not set in "Delay outside the loop", which lowers the phase margin (F11). Each result holds for the sine, step and load its datasheet row names (F18) |
| Inertia and friction | J; Coulomb and viscous friction | J: mean of 3 sweeps (2). Friction: fit through 48 holds (46) | – | The Kt setting's error: J and both frictions scale with it (F29) |
| Disturbance | Lowest stiffness, its frequency, and VRI | Mean of 3 trials (2); interior minimum interpolated by a local 3-point quadratic in (log f, log \|K\|), omitted on endpoints (decision 015, F63) | – | The absorber's torque constant, from its data sheet; residual asymmetric-valley interpolation bias on the minimum frequency (analogous to F13 on the speed bandwidth) |
| Efficiency map | Each point's efficiency, the peak efficiency, the nominal speed and its torque | Means of 5 contiguous sub-windows of each 1 s hold (4), the blocking method for readings correlated in time (GUM 4.2.7; Flyvbjerg and Petersen 1989); the nominal point is found again from each sub-window's means (F24) | W, on the torque and the efficiency; the nominal point's linear interpolation between two envelope points, bounded by the parabola through three saturated points and taken as rectangular (GUM 4.3.7) | The winding's temperature, which rises over the map (`temp_range_c`, 3.8 °C on the simulator) and moves the envelope, so the nominal point holds for the temperatures its points were recorded at; the choice of the most efficient of 72 points, which biases the peak up by a part of its own interval; the drive's bus-current reading |
| Cradle calibration | Sensitivities S+ and S−; W | S: fit through the steps. W: EURAMET cg-14 v2.0 Table 2 and GUM Sec. 4.3.7 divisors (b′/√2, r/(2√3) twice, f₀/√3, f_a/√6, h/(2√3); F65) | W: the masses (OIML R 111 class M1), arm length, local g, unloaded sub-window resolution floored by rig quantization step δ, hysteresis | Temperature drift between calibration and use |
| Cradle resonance | Natural frequency, damping, gain | Fit's covariance when a mode lies within the kept band; direct kept-gain mean CI when no mode is seen (F68) | W, on the gain | The torque ripple at the lock angle, on the gain (decision 027) |
| Current step | Bandwidth, rise time; torque per amp at each level | Mean of 5 trials (4); rise time and bandwidth omitted when raw steady-state normalized probe noise exceeds 2% (SNR below 50), and settling time omitted when 5σ of smoothed noise fills the 2% band (decision 023, F61) | W, on the torque per amp | The probe's gain and bandwidth; the torque ripple at the lock angle, on the torque per amp (decision 027) |
| Current step | Each level's torque per amp over the smallest's | Both means' relative intervals in quadrature (GUM 5.1.6) | – (W and the ripple cancel in the ratio) | – |
| Datasheet | Km from Kt and R | Kt's and R's relative intervals in quadrature, R's at half weight (GUM 5.1.6) | As its inputs | – |
| Datasheet | Km from the shorted drag | Half the damping's relative interval | W | – |
| Datasheet | The ideal bandwidth, BWPI and UBUL | J's, τ_k's, b's and the bandwidth's, through Torres et al.'s Eqs. 2 to 5, 7 and 11 by finite differences, the inputs taken as independent (GUM 5.1.3, Note 2; F24) | Kt's W and the nominal speed's interpolation term, through the same formulas | The published peak current, taken as exact; the covariance of J, τ_k and b, which come from one fit; their Kt setting (F29) |
| Datasheet | Cogging less the drag on its speed ripple | The reading's interval, b's times the ripple and the ripple's times b, in quadrature (GUM 5.1.2) | W and cradle quantization step δ / √3, through the reading (F30) | The ripple's quadrature part, taken as exact; b's Kt setting (F29) |

## Monte Carlo spot checks

Each input was drawn from a Student's t with its own degrees of freedom, shifted to its value and scaled to its interval, the distribution GUM Supplement 1 (JCGM 101:2008) assigns to a Type A input. Two million draws each, from the v0.18.0 runs:

| Check | Formula's interval | Monte Carlo | Verdict |
| --- | --- | --- | --- |
| Km = Kt / √(1.5 R) | ±0.002347 N·m/√W | ±0.002341 | Within 0.3% |
| Km = √(damping) | ±0.0000525 | ±0.0000525 | Within 0.1% |
| \|E_n\| > 1 when two results measure the same value: Kt from the torque test (9) and from back-EMF (14) | 5% expected | 4.9% | Agrees, for v0.18.0's Kt at one angle; with v0.19.0's three angles, whose rectangular angle terms dominate Kt's interval, the audit's Monte Carlo gives 3.8%, on the safe side (F74) |
| The same for the two Km values | 5% expected | 5.0% | Agrees |
| The same, two results of 2 trials each (1) | 5% expected | 7.1% | E_n alarms more often with very few trials; no datasheet comparison uses so few |
| Speed-loop BWPI from J, friction, Kt, the nominal speed and the bandwidth, at the PR 27 runs' values and intervals, each input normal (`test_intervals.py`) | ±0.0253 percentage points (±0.16% of BWPI) | ±0.0252 | Within 1% (F24) |
| Kt from three lock angles, each slope Student's t (9) and each angle rectangular within half a count, from the v0.19.0 run | ±0.00080 N·m/A | ±0.00078 | Within 3%, on the safe side: the angles' rectangular errors have shorter tails than the normal the coverage factor assumes |
| The torque ripple, the same way | ±0.084% of Kt | ±0.082% | Within 5%, on the safe side |

Adding expanded half-widths in quadrature, as the datasheet does, assumes each input's coverage factor is about the same. With these degrees of freedom the Monte Carlo agrees within 1%, so the shortcut holds here. Kt from three angles mixes Type A slopes with the angles' Type B terms, so it combines standard uncertainties and takes its coverage factor from the effective degrees of freedom instead (`combined_u95()`, GUM G.4.1).

## Correlated inputs

E_n takes its two results as independent. Where one input moves both, the difference's variance loses twice their covariance (GUM, Sec. 5.2.2, Eq. 13), and E_n is computed so (audit UNC-3):

| Results | Shared input | How it is handled |
| --- | --- | --- |
| Kt from the torque test and from back-EMF | None: the cradle and the drive's current against the voltage probe and the encoder | Independent, as E_n assumes |
| Km from Kt and R, and from the shorted drag | The cradle's calibration, when both runs used the same one: its W moves the first Km by W and the second by W / 2 | E_n takes the shared part out. Counted twice in quadrature, as before, it hid real differences: with W = 1% and these intervals, a Monte Carlo of 2 million pairs that truly agree gives \|E_n\| > 1 for 0.009% of them, against 5.0% now |
| Any two cradle results compared in the cross-checks | The same calibration | Taken out the same way; none of today's pairs has two |
| J, both frictions, and the BWPI and drag correction that use them | The Kt setting | Not an interval but a scale on all three: F29 |
| Kt and the current step's torque per amp at each level | W and the torque ripple at the lock angle | Cancel in the ratio, which carries neither |

Two runs under different calibrations are taken as independent. They still share the masses and the arm, whose tolerances are part of each W, so that part of E_n stays slightly low; running the cradle tests on one calibration, as rig day's order does, avoids it.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
