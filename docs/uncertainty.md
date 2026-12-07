# Uncertainty

What each reported interval holds, and what it leaves out (audit items UNC-1 and UNC-2). Every ± is half of a 95% interval. A Type A part comes from the test's own scatter, with Student's t for its degrees of freedom (`intervals.py`). A Type B part comes from elsewhere, such as the cradle's calibration (GUM, Sec. 4). When a value has both, the datasheet adds them in quadrature.

## Each result

| Test | Result | Type A part (degrees of freedom) | Type B part | Left out |
| --- | --- | --- | --- | --- |
| Torque constant | Kt | Line through 11 current levels (9) | The cradle's calibration, W (decision 019) | The drive's current reading; torque ripple at the one lock angle (F15) |
| Phase | R and L | Mean of 5 trials (4) | – | The drive's method; the thermistor in the 25 °C correction |
| Back-EMF | ke, and Kt, Kv and Ke from it | Line through 16 speeds (14) | – | The voltage probe's ratio and the AD3's gain, which the datasheet's notes name |
| Back-EMF | THD | None | – | Harmonics above the one it names (F3) |
| Cogging | Dominant order's amplitude | Mean of 3 trials (2) | W | The angle bins and the viscous drag on the speed ripple, together 0.9% low on the simulator (decision 008, F12) |
| Shorted drag | Damping, L/R | Fit through 12 speeds (10) | W, on the damping | Copper's coefficient in the temperature correction |
| Thermal | Thermal resistances and capacities, continuous and 20 s currents | Fit's covariance (readings less the fitted parameters); the currents from it | – | The thermistor's accuracy; the two-node model's form |
| Speed and position loops, free and loaded | Bandwidth, margins, step | Mean of 5 trials (4) | – | Interpolation between the 20 frequencies, 0.6% on the speed bandwidth (F13); the 1 ms hold (F11); the sine's amplitude (F18) |
| Inertia and friction | J; Coulomb and viscous friction | J: mean of 3 sweeps (2). Friction: fit through 48 holds (46) | – | Kt's interval: J and both frictions scale with the Kt setting (UNC-3) |
| Disturbance | Lowest stiffness, VRI | Mean of 3 trials (2) | – | The absorber's torque constant, from its data sheet |
| Efficiency map | Points, nominal speed, its torque, peak efficiency | None | – | Everything: these carry no interval (F24) |
| Cradle calibration | Sensitivities S+ and S−; W | S: fit through the steps. W: EURAMET cg-14's terms | W: the masses (OIML R 111 class M1), arm length, local g, resolution, hysteresis | Temperature drift between calibration and use |
| Cradle resonance | Natural frequency, damping, gain | Fit's covariance | W, on the gain | – |
| Current step | Bandwidth, rise time; torque per amp | Mean of 5 trials (4) | W, on the torque per amp | The probe's gain and bandwidth |
| Datasheet | Km from Kt and R | Kt's and R's relative intervals in quadrature, R's at half weight (GUM 5.1.6) | As its inputs | – |
| Datasheet | Km from the shorted drag | Half the damping's relative interval | W | – |
| Datasheet | BWPI and UBUL | None | – | Everything (F24) |

## Monte Carlo spot checks

Each input was drawn from a Student's t with its own degrees of freedom, shifted to its value and scaled to its interval, the distribution GUM Supplement 1 (JCGM 101:2008) assigns to a Type A input. Two million draws each, from the v0.18.0 runs:

| Check | Formula's interval | Monte Carlo | Verdict |
| --- | --- | --- | --- |
| Km = Kt / √(1.5 R) | ±0.002347 N·m/√W | ±0.002341 | Within 0.3% |
| Km = √(damping) | ±0.0000525 | ±0.0000525 | Within 0.1% |
| \|E_n\| > 1 when two results measure the same value: Kt from the torque test (9) and from back-EMF (14) | 5% expected | 4.9% | Agrees |
| The same for the two Km values | 5% expected | 5.0% | Agrees |
| The same, two results of 2 trials each (1) | 5% expected | 7.1% | E_n alarms more often with very few trials; no datasheet comparison uses so few |
| Speed-loop BWPI from J, friction, Kt and the bandwidth | None reported | ±0.12% of BWPI, with the nominal speed held fixed | Small; but BWPI changes 1% for each 1% of nominal speed, which has no interval (F24) |

Adding expanded half-widths in quadrature, as the datasheet does, assumes each input's coverage factor is about the same. With these degrees of freedom the Monte Carlo agrees within 1%, so the shortcut holds here.

## Correlated inputs

E_n assumes its two results are independent. Kt and cogging share the cradle's calibration, and the inertia and friction test uses a Kt setting. Comparing two results that share an input this way would overstate their agreement (audit item UNC-3, before the rig).

AI usage: drafted with Claude; reviewed and edited by me.
