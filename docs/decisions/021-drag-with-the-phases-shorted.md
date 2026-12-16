# 021. Drag with the phases shorted

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The rig plan's B4 measures the drag of the motor with its phases shorted. Decision 016 planned it as its fourth follow-up, in the driven configuration, with the operator shorting the phases. When the phases are shorted, the back-EMF drives a current through each phase's resistance and inductance, and that current brakes the rotor. In the rotor's frame, with no applied voltage (Lee et al., 2023, Sec. II-D, Eq. 39, and App. D, Eq. 105, with both voltages zero):

    0 = R i_d − ω_e L i_q
    0 = R i_q + ω_e L i_d + ω_e ψ

(Added 2026-12-07: the q-axis equation with the ω_e L i_d term is App. D's Eq. 103, with L_d = L_q = L; Eq. 39 is its reduced form for i_d = 0, which does not hold with the phases shorted. The d-axis equation is Eq. 105 as cited.) Here ψ = Kt / (1.5 p) is the magnet's flux linkage and ω_e = p ω is the electrical speed. These give i_q = −ω_e ψ R / (R² + (ω_e L)²), the current Roboteq gives for a three-phase short. The drag is Kt |i_q|:

    drag = 1.5 p ψ² ω_e R / (R² + (ω_e L)²)

The drag peaks at ω_e = R/L. For ODrive's published BotWheel values that is about 300 rpm and 11.8 N·m.

At low speed, where ω_e L ≪ R, the drag is Kt² ω / (1.5 R). That is Km² ω, with Km = Kt / √(1.5 R), the motor constant of decision 017. So the drag measures Km a second way, with the cradle alone and no current sensor. How the drag bends away from that line gives the electrical time constant L/R.

Three things limit the test:
- **The absorber.** It holds 7.17 N·m at its peak (decision 014).
- **The winding.** Shorted, its current flows whatever the drive does. At 60 rpm it reaches the BotWheel's continuous 5 A.
- **The safety layer.** That current flows in the short, not in the drive, so the safety layer cannot see it.

## Options

### How the phases are shorted

| Option | For | Against |
| --- | --- | --- |
| The operator disconnects the leads from the drive and joins them, as an operator step (decision 018) | A plain short, independent of the drive; the drive cannot be turned on into it | Hands at the leads, twice a run |
| The drive shorts them itself, switching on all three low-side transistors | No hands at the leads | Needs a drive mode this project has not checked on the S1, and a drive fault would open the short mid-run |

### Taking out the open drag

| Option | For | Against |
| --- | --- | --- |
| The same speeds with the phases open first, in the same run | Friction, iron loss and the cradle's offset at the same speeds, temperature and mounting | Doubles the points |
| The inertia and friction test's line (decision 013) | No extra points | Another run and day, from current rather than the cradle, and without iron loss |

### The speeds

| Option | For | Against |
| --- | --- | --- |
| Up to the peak, about 300 rpm | The whole curve | 11.8 N·m is past the absorber's peak, and the shorted current, about 18 A, far past the continuous current with nothing to stop it |
| 5 to 60 rpm | The shorted current stays within the continuous 5 A, which the winding carries indefinitely, and the drag within 4.5 N·m, under the absorber's peak | The bend is only 4% at 60 rpm, so L/R comes from a small effect |

### What is fitted

| Option | For | Against |
| --- | --- | --- |
| A line through zero, for Km² | Simplest | The 4% bend biases it |
| The whole model, a ω r / (r² + (p ω τ)²), for a = Km² and τ = L/R at 25 °C, with r the resistance over its 25 °C value | Unbiased, and gives L/R too | A nonlinear fit |

## Decision

- **The test.** `ShortedDragTest` runs in the driven configuration with an operator, on the cradle's calibration if there is one. The motor's drive is never turned on. The cradle is tared with both drives off. The absorber then holds 5 to 60 rpm in 5 rpm steps, each both ways: 1 s to settle, then 1 s recorded. This runs twice:
  - first with the phases open;
  - then after `ShortPhases(shorted=True)`, the operator having joined the leads. Each shorted point ends at rest for 6 s, so that the absorber's I²t and the winding recover.

  Finally, `ShortPhases(shorted=False)` has the leads reconnected. The absorber is stopped and off during both steps.
- **The analysis.** At each speed, the drag is half the difference between the two directions' cradle readings, which takes out the cradle's offset. The open drag is then subtracted from the shorted drag. Each speed's resistance ratio r comes from the winding's mean temperature over the recording, with copper's 0.0039 /K. Least squares fits a and τ, with intervals from the covariance and Student's t. Km = √a, with half a's relative interval.
- **Results.** The damping a, Km and L/R at 25 °C, the fit's R², the largest drag measured, and the drag's peak extrapolated from the fit.
- **On the datasheet.** The damping, which is proportional to the cradle's readings (decision 019), and L/R. Km joins the "Motor constant" section beside Kt / √(1.5 R). When both are there, E_n compares them.
- **Safety.** The absorber's speed limit is tightened to 7 rad/s (67 rpm), which bounds the shorted current. The highest speed setting cannot exceed 60 rpm.
- **Operator steps.** `OperatorStep` becomes `HangMasses | ShortPhases`.
- **The simulator.** Shorted, the simulated motor carries the dq currents above, solved exactly over each 1 ms step at that step's speed. Their torque, Kt i_q, acts on the shaft and the cradle, and their copper loss heats the winding. The line voltage is zero, and the simulated drive refuses to turn on. The simulated operator refuses to short the phases while the drive is on.
- **The test list.** The test comes after the cogging test, the other test that turns the motor with its drive off.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The default speeds; a highest speed below the lowest, or above 60 rpm, is refused | The settings |
| The model is a ω at low speed, peaks at half a ω at ω_e = R/L, and falls as 1/r when hot | The model |
| Points made from the model, with an offset, friction and a warming winding, give back a and τ exactly; a speed held one way only is an error | The analysis |
| A short run holds each speed both ways, open then shorted; the absorber is off at both steps; the motor's drive is never on; the phases end separated; shorted reads more drag | The protocol |
| The test needs an operator and the driven rig, and caps the absorber's speed; its datasheet lines | The rig and the datasheet |
| Simulator: shorted, i_d and i_q are the closed form's, the line voltage is zero, and the torque is Kt i_q; the winding warms; the drive refuses to turn on, and the operator to short a driven motor | The simulated short |
| Km from the damping alone; with Kt and R, E_n between the two | The datasheet |
| Simulator: the built-in Kt² / (1.5 R) within 0.1% and L/R within 1%; the extrapolated peak 11.8 N·m within 2%; both Kms reach the datasheet and agree | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, `shorted_drag.py`, the operator step, the simulated short, Km on the datasheet, the documents and the tests. It adds a test, so the version becomes 0.13.0.
- On the simulated BotWheel (seed 1, default settings):
  - The damping is 0.7535 ± 0.0001 N·m·s/rad, against Kt² / (1.5 R) = 0.7537 built in. Km is 0.8681 N·m/√W.
  - L/R is 2.124 ± 0.005 ms, against 2.125 ms.
  - The fit extrapolates a peak of 11.8 N·m at 300 rpm.
  - The open drag runs from 0.062 to 0.076 N·m.
  - The winding warms by 2 K.
  - The run takes 4.3 minutes at 1×, plus the two operator steps.
- A first version took each point's temperature at the end of its recording. Its winding was then about 0.1 K warmer than over the recording, which read L/R 1.4% low, outside its own interval. The mean over the recording fixed it. L/R comes from a 4% bend, so small systematic errors move it, and its interval covers noise, not model error.
- If a run stops while the phases are shorted, the operator must separate them and reconnect the drive before the next test. The manual says so.
- On the rig, the open phases are the S1's leads with the drive off. At 60 rpm, the back-EMF, 7 V, is far below the bus voltage, so its diodes do not conduct.
- On the rig, the open drag includes iron loss as well as friction, and the difference takes both out.

(Added 2026-12-14: The locked rig check admits a winding as cold as 5 °C. Check that minimum before the shorted sweep and use R at 5 °C, 0.922 times R at 25 °C by the copper coefficient of 0.0039 per kelvin (decision 011). Neglecting inductance in Lee et al. (2023), App. D, Eqs. 103 and 105, gives the speed bound √3 I_cont R_cold / k_e. Divide by 1.10 to reserve 10% for ramp overshoot. The BotWheel uses the last 5 rpm increment below that bound, 50 rpm, with a 55 rpm absorber trip. A lower motor or rig limit still applies (audit F100).)

## References

- Lee, U. H., Shepherd, T., Kim, S., De, A., Su, H., Gregg, R., Mooney, L., & Rouse, E. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080. Sec. II-D (Eqs. 35, 39), App. D (Eq. 105; Eq. 103 added 2026-12-07). https://arxiv.org/abs/2310.00080
- Roboteq. Calculating the motor dynamic braking 3-phase short current. https://roboteq.freshdesk.com/support/solutions/articles/70000681905-calculating-the-motor-dynamic-braking-3-phase-short-current
- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. Sec. IV-E (Km). https://par.nsf.gov/servlets/purl/10297861
- ISO 13528:2015. *Statistical methods for use in proficiency testing by interlaboratory comparison*. §9.7 (E_n numbers).
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

(Added 2026-12-15: The 50 rpm command and 55 rpm trip apply to the BotWheel winding at its rated current. Round its command bound down to a whole rpm. Other windings use their own cold bound and the same 10% margin in the form, the start check and the absorber trip. Without a file the BotWheel supplies the values. The 60 rpm protocol ceiling remains in force. Audit F112.)

(Added 2026-12-16: The active continuous current can be lower than the rating of the fallback winding. Use the lower current for both the command bound and the absorber trip, including calls to Run without a motor file. The assumed winding does not count as an archived file. Audit F113.)

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
