# 013. Inertia and friction test

- Status: Accepted
- Date: 2026-12-03
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The rig plan's B4 (drag against speed) and B6 (rotor inertia) are the last mechanical parameters Lee et al. (2019) measure that motorbench does not. The simulator's inertia (0.004 kg·m²) and friction (0.060 N·m Coulomb, 0.0025 N·m·s/rad viscous) are assumptions (decision 006), and ODrive publishes neither for the BotWheel. Decision 011 left both to the hardware phase, but decision 012's speed loop, with readings every 1 ms on a free shaft, is everything they need.

Lee et al. (2019) measure both in two ways:

- **Inertia and damping (Sec. II-B-2).** A second motor in position control drives the test motor, with its leads open, through an inline torque sensor. The reference is filtered random noise. The response from torque to speed is estimated with Blackman–Tukey spectra and fitted with 1 / (Js + b) where the coherence is above 0.85: five trials of 60 s at 250 Hz. They found J = 1.21 × 10⁻⁴ kg·m² and b = 2.6 mN·m·s/rad.
- **No-load damping (Sec. II-B-1 and III-B-2).** The motor spins unloaded at steady voltages from −22 to 22 V, and a line is fitted to its torque, from current, against speed. The slope was 0.16 mN·m·s/rad and the intercept 9.1 mN·m, which they read as nonlinear damping.

Their two estimates of b differ sixteenfold. Torres et al. (2026) have no inertia or friction test.

## Options

### How the torque is measured

| Option | For | Against |
| --- | --- | --- |
| An inline torque sensor between the absorber and the motor (Lee et al., Sec. II-B-2) | Measures the shaft's torque directly | The rig has none; the cradle reads the stator's reaction and follows only about 10 Hz (decision 008) |
| The motor's own current times Kt, with the shaft free | Already read every 1 ms; the drive's torque is Kt times its current | As good as Kt, so the result scales with the Kt used |

### How the inertia is excited

| Option | For | Against |
| --- | --- | --- |
| Speed sines through the speed loop, as in decision 012 | Speed stays above zero, so Coulomb friction is constant; a fitted sine leaves out noise and cogging | Needs a working speed loop |
| Current steps, with J from torque over acceleration | Simple | Differentiates a noisy speed; friction adds to every step |
| Current sines with no speed loop | No loop to tune | The shaft drifts, and friction flips as the speed crosses zero |

### Which part of the response gives each value

| Option | For | Against |
| --- | --- | --- |
| Both J and b from fitting 1 / (Js + b) to the sines (Lee et al., Sec. II-B-2) | One fit | b is the in-phase part, a few percent of torque over speed above 1 Hz. A 0.5 ms offset between the current and speed readings, which arrive in separate CAN messages on the ODrive, moves it by ωJ sin(ωΔt): twelve times b at 20 Hz. |
| J from the sines' quadrature part; Coulomb and viscous friction from steady speeds (Lee et al., Sec. III-B-2) | The same offset changes the quadrature part by only 0.2% at 20 Hz; steady speeds measure friction with no inertia at all | Two protocols in one test |

## Decision

- **One test, two parts, on a free shaft.** `InertiaFrictionTest` (free configuration, decision 007) runs the friction part, then the inertia part. Torque is the drive's current times Kt, a setting that defaults to ODrive's published 0.951 N·m/A. On the rig it should be the torque-constant test's result.
- **Friction.** The speed loop holds the back-EMF test's speeds, 25 to 200 rpm in 25 rpm steps, both ways, three times each, in a seeded random order. Commands ramp at the driven tests' 20 rad/s² (decision 007). Each speed settles for 2 s, then 3 s of readings, every 10 ms, are averaged. A line, torque = Tc sign(ω) + bω, is fitted by least squares. Its 95% intervals come from the fit's covariance with Student's t, as for Kt. The slowest speed is 25 rpm because the line has no Stribeck term, which matters only near standstill (Armstrong-Hélouvry et al., 1994).
- **Inertia.** The speed loop drives sines of 100 ± 50 rpm (decision 012) at 10 frequencies from 1 to 20 Hz, with two settling periods and five fitted periods each, read every 1 ms. The current and the speed are each fitted with a sine. For a rotor 1 / (Js + b), torque over speed is b + jωJ, so the inertia is its imaginary part over ω. A frequency is used only if every fit has R² ≥ 0.85 (decision 012). Each sweep's inertia is the mean over its frequencies, and the result is the mean of three sweeps with a 95% interval from Student's t.
- **Results.** J, Tc and b with their intervals go to the summary and the datasheet, with the friction line's R². The plot shows torque against speed with the line, and the inertia at each frequency, whose flatness checks the model.
- **Window.** The live plot shows friction torque against speed in rpm; the time plot shows the shaft speed.
- **Shared code.** The sine and ramp commands, the 1 ms period and the R² threshold move to `sweep.py`, since two tests now use them.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The friction fit recovers a known Tc and b from noisy torques, and its intervals hold the truth about 95% of the time over 200 draws | The fit and its intervals |
| The inertia from a sine of known J, b and Tc is J at 1, 5 and 20 Hz; a noisy sine gives none | That friction falls out of the quadrature part |
| The analysis recovers known values, and refuses a run with no good fit | The whole analysis |
| The speeds run in a seeded random order, each three times; a short run holds each speed, sweeps, reports each point and ends at rest | The protocol |
| A ramp moves at its rate, then holds | The new command |
| Simulator: the test recovers the simulated BotWheel's 0.060 N·m within 2%, its 0.0025 N·m·s/rad within 3% and its 0.004 kg·m² within 0.3% | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `inertia_friction.py`, the helpers moved to `sweep.py`, the documents and the tests. It adds a feature, so the version becomes 0.6.0.
- On the simulated BotWheel (seed 1), J = 0.003994 ± 0.000004 kg·m², Tc = 0.0599 ± 0.0008 N·m and b = 0.00251 ± 0.00006 N·m·s/rad, against 0.004, 0.060 and 0.0025 built in. (Added 2026-12-07: J's interval is 0.0000045 kg·m², which rounds to 0.000005, not 0.000004; with two significant digits, as the datasheet writes it, J = 0.0039942 ± 0.0000045 kg·m².) J reads 0.15% low because the simulator's shaft takes 1 ms steps: its torque over speed has an imaginary part over ω of J(1 − (ωT)²/6) − bT, not J. A continuous rotor on the rig has no such error.
- The test takes about 6 minutes at 1×.
- The datasheet lists the inertia and both friction terms. The cogging test's drag at 1 rpm (decision 008) should match Tc within b × 0.1 rad/s, which checks the two tests against each other.
- On the rig, J is the rotor's with whatever is fixed to the shaft. Any error in Kt carries into J, Tc and b in proportion. The drive's current comes in the CAN `Get_Iq` message, which is off by default and must be set to 1 ms with `iq_msg_rate_ms` (ODrive Robotics, CAN protocol).

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. II-B-1 (no-load runs), Sec. II-B-2 (inertia and viscous loss), Sec. III-B-2 (results, no-load damping). https://par.nsf.gov/servlets/purl/10297861
- ODrive Robotics. CAN protocol (`Get_Iq`, `iq_msg_rate_ms`, off by default). https://docs.odriverobotics.com/v/latest/manual/can-protocol.html
- Armstrong-Hélouvry, B., Dupont, P., & Canudas de Wit, C. (1994). A survey of models, analysis tools and compensation methods for the control of machines with friction. *Automatica*, 30(7), 1083–1138.
- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. https://doi.org/10.3390/act15060301
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
