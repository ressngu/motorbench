# Conventions

Every result motorbench reports depends on a few conventions: which current, which voltage, which resistance. A datasheet that mixes them is wrong by a constant factor, √2, √3 or 1.5, and looks right. This page collects them in one place. Each line names the decision where it was chosen and argued.

## Electrical quantities

| Quantity | Convention | Why | Decision |
| --- | --- | --- | --- |
| Current, `iq_a` | The q-axis current, equal to the peak phase current | ODrive's convention: its `Iq_measured` and `Iq_setpoint` are phase amplitudes, and its BotWheel table gives currents the same way | 001, 009 |
| Torque constant, Kt | N·m per ampere of peak phase current | Follows from the current convention | 001, 009 |
| Back-EMF constant, ke_ll | Line-to-line voltage amplitude per mechanical rad/s, from the fundamental only | Measured across two phases, so no neutral is needed and triplen harmonics cancel; the fundamental, because harmonics would inflate an RMS or peak reading (Bojoi & Armando) | 007 |
| Kt from ke_ll | Kt = (√3 / 2) · ke_ll | Power balance with amplitudes: 1.5 · e · i = Kt · i · ω, with the phase back-EMF e = ke_ll · ω / √3 | 007 |
| Speed constant, Kv | Kv = 60 / (2π · ke_ll), in rpm per volt of line-to-line amplitude | ODrive's BotWheel table states Kv this way; ODrive's 8.27 / Kv rule assumes it | 007, 009 |
| Ke for other datasheets | V rms (line-to-line) per 1000 rpm = ke_ll · (2π · 1000 / 60) / √2 | The form many servo datasheets use; reported so the numbers can be compared | 007 |
| Phase resistance, R | Phase to neutral | ODrive's `phase_resistance` is phase to neutral; datasheets that give terminal (line-to-line) resistance give 2R for a wye winding | 011, 017 |
| Phase inductance, L | Phase to neutral | As for R | 017 |
| Copper loss | P = 1.5 · i² · R, with i the peak phase current and R phase to neutral | Three phases, each carrying i/√2 rms | 006, 020 |
| Motor constant, Km | Km = Kt / √(1.5 · R₂₅), in N·m/√W | Torque per root watt of copper loss, at 25 °C so motors compare fairly | 017, 021 |
| Flux linkage, ψ | ψ = Kt / (1.5 · p), with p pole pairs | From Kt = 1.5 · p · ψ | 021 |
| Resistance against temperature | R(T) = R₂₅ · (1 + 0.0039 · (T − 25 °C)) | Copper's 0.00393 /K at 20 °C (NBS Handbook 100, p. 4), referred to 25 °C | 006, 011 |
| Bus current, `ibus_a` | Positive while the drive draws power from the supply, negative while it returns power | ODrive's `ibus` | 016 |
| A maker's other conventions | Converted when the motor file is read: Kt per rms amp over √2; Kv against line-to-line rms over √2; R and L line to line over 2. Each published Kt, Kv, R and L must state its convention | So a published value is compared in motorbench's conventions, and a missing convention is refused rather than guessed | 030 |

## Mechanical quantities and signs

| Quantity | Convention | Decision |
| --- | --- | --- |
| Positive direction | The motor's drive defines it: positive current makes positive torque and positive speed | 001 |
| Cradle torque | Reported with the motor's sign: positive when the motor makes positive torque, although the load cells feel the stator's reaction (the simulator's cradle, `sim.py`) | 018 |
| Calibration arm | Positive on the arm that turns the cradle the way positive torque does | 018 |
| Agreement between sensors | Checked, not assumed: the rig checks compare the cradle's torque per amp and the encoder's speed with the drives', sign included | 025 |
| Friction | Torque = Tc · sign(ω) + b · ω, opposing motion | 013 |
| Cogging | The mean of the two directions' angle profiles; hysteresis is half their difference | 008 |

The physical direction of positive rotation, which way the shaft turns seen from its end, is set when the drive is calibrated on the rig. The rig file records it as `positive`, every run names it, and the datasheet states it (audit finding F19; `hardware-phase.md`).

## Units

Inside the code every quantity is in SI units: rad, rad/s, N·m, A, V, Ω, H and s, with temperatures in °C. Settings are entered in the units the operator thinks in, rpm, degrees or mH, and each carries its unit next to its label (`params.py`). Summary keys end in their unit (`_rpm`, `_mh`, `_pct`), so a run folder reads without guessing.

## Uncertainty

| What | Convention | Decision |
| --- | --- | --- |
| Interval | 95%: Student's t with the result's degrees of freedom, from repeated trials or a fit's covariance, computed one way for every test (`intervals.py`) | 008, 012, 013 |
| Combining | Relative uncertainties of a product of powers add in quadrature, weighted by the powers (GUM 5.1.6) | 017, 018 |
| Rounding | The interval to two significant figures, the value to the interval's last digit (NIST GLP 9) | 009 |
| Agreement between two tests that measure the same value | E_n = (a − b) / √(U_a² + U_b² − 2 cov), agreeing when \|E_n\| ≤ 1 (ISO 13528 §9.7, as summarized by NIST), the covariance of a shared cradle calibration taken out (GUM 5.2.2; audit UNC-3). A published value has no interval, so it is compared by its percent difference only (audit F74) | 009, 019 |
| What an interval covers | Trial-to-trial scatter and fit residuals. Method biases are not in it; the audit lists the ones found (F12, F13) and what each interval holds (`uncertainty.md`) | audit |

AI usage: drafted with Claude; reviewed and edited by me.
