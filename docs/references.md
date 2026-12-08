# References

Every source the decision records cite, in one list, with what each is cited for and whether this audit checked it (audit item RES-1, December 2026). A decision record keeps its own reference list; this page is the index across them.

**Checked** means the source was opened on the date given and the cited point found in it. **Exists** means the work was found as cited (authors, title, venue) but the cited section was not re-read. **Not re-checked** means this audit did not reach it.

## Papers

| Source | Cited in | For | Status |
| --- | --- | --- | --- |
| Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025. | 001, 002, 004–007, 011–013, 016, 017, 020–022 | Kt and back-EMF, thermal model, coherence, friction, Km, test structure | Checked 2026-12-07 |
| Lee, U. H., Shepherd, T., Kim, S., De, A., Su, H., Gregg, R., Mooney, L., & Rouse, E. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080. | 001, 007, 009, 011, 021, 025 | Motor model, shorted-phase drag (Eqs. 35, 39, 103, 105), back-EMF above the datasheet's | Checked 2026-12-07 |
| Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. https://doi.org/10.3390/act15060301 | 002, 005, 011–016, 020, 023 | NL, DL and LR tests; Eqs. 2–11 (ideal baselines, BWPI, dynamic robustness) | Checked 2026-12-07 |
| Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. https://doi.org/10.3390/act12080318 | 011, 016, 020 | Efficiency map method, Eqs. 1–3 | Checked 2026-12-07 |
| Zhu, Z. Q., & Howe, D. (2000). Influence of design parameters on cogging torque in permanent magnet machines. *IEEE Transactions on Energy Conversion*, 15(4), 407–412. https://doi.org/10.1109/60.900501 | 008 | Cogging's fundamental order, the least common multiple of slots and poles | Checked 2026-12-07 (venue, pages; the slot–pole "goodness" factor) |
| Piccoli, M., & Yim, M. (2016). Anticogging: torque ripple suppression, modeling, and parameter selection. *The International Journal of Robotics Research*, 35(1–3), 148–160. https://doi.org/10.1177/0278364915599045 | 008 | Waveforms in both directions; friction in the ripple model | Exists 2026-12-07 |
| Leitner, S., Krenn, G., Gruebler, H., & Muetze, A. (2020). Rheometer-based cogging and hysteresis torque and iron loss determination of sub-fractional horsepower motors. *IEEE Transactions on Industry Applications*. https://doi.org/10.1109/TIA.2020.2990876 | 008 | Cogging as the mean of the two directions, hysteresis as half the difference | Checked 2026-12-07 in the Anton Paar summary (both equations). The DOI was found; the volume and pages decision 008 gives, 56(4), 3679–3690, were not confirmed |
| Taran, N., Rallabandi, V., Ionel, D. M., Zhou, P., Thiele, M., & Heins, G. (2019). A systematic study on the effects of dimensional and materials tolerances on permanent magnet synchronous machines based on the IEEE Std 1812. *IEEE Transactions on Industry Applications*, 55(2), 1360–1371. | 008 | IEEE 1812's cogging test; eccentricity as sidebands | Exists 2026-12-07 (decision 008 omits the pages) |
| Rallabandi, V., Taran, N., Ionel, D. M., & Zhou, P. (2017). Inductance testing according to the new IEEE Std 1812: application and possible extensions for IPM machines. *IEEE ECCE*. | 007 | IEEE 1812's open-circuit test | Not re-checked |
| Ellis, G., & Lorenz, R. D. (1999). Comparison of motion control loops for industrial applications. *Conference Record of the 1999 IEEE Industry Applications Conference*, vol. 4, 2599–2605. | 015 | Dynamic stiffness, Eq. 9 | Checked 2026-12-07 (Eq. 9, the dynamic stiffness of a PI speed loop) |
| Armstrong-Hélouvry, B., Dupont, P., & Canudas de Wit, C. (1994). A survey of models, analysis tools and compensation methods for the control of machines with friction. *Automatica*, 30(7), 1083–1138. | 013 | The Stribeck region near standstill | Not re-checked |
| Welch, P. D. (1967). The use of fast Fourier transform for the estimation of power spectra. *IEEE Transactions on Audio and Electroacoustics*, 15(2), 70–73. | 022 | Averaged spectra | Not re-checked |
| Braun, S. (1975). The extraction of periodic waveforms by time domain averaging. *Acustica*, 32(2). | 008 | Averaging in angle | Not re-checked |

## Standards, metrology guides and handbooks

| Source | Cited in | For | Status |
| --- | --- | --- | --- |
| JCGM 100:2008, *Guide to the expression of uncertainty in measurement* (GUM). | 017–019, 027 | 5.1.6, relative uncertainty of a product of powers; 5.1.2 and Annex G; 4.3.7, a rectangular distribution's u = a/√3; G.4.1, effective degrees of freedom truncated to the next lower integer (Note 1); G.4.3, ν → ∞ for a Type B term treated as exactly known | The 5.1.6 form checked 2026-12-07 against NIST's summary of the GUM (uc,r² = Σ pᵢ² ur²(xᵢ)); 4.3.7, G.4.1 Note 1 and G.4.3 checked 2026-12-07 against the GUM's text on iso.org |
| ISO 13528:2015, *Statistical methods for use in proficiency testing by interlaboratory comparison*, §9.7. | 009, 019, 021 | E_n numbers | Checked 2026-12-07 through NIST's Dataplot ENSCORE page: E_n uses expanded uncertainties, critical value 1 |
| NIST (2019). GLP 9, *Rounding expanded uncertainties and calibration values*. NISTIR 6969-2019. | 009 | Two significant figures | Checked 2026-12-07 |
| EURAMET (2007). *Guidelines on the calibration of static torque measuring devices*, cg-14 v.01. | 016, 018, 019 | Calibration procedure (4.4), fit through zero (4.4.6.7), uncertainty (5) | Checked 2026-12-07 |
| Weidinger, P., Song, Z., Soares de Oliveira, R., et al. (2023). Report describing the calibration of the 5 MN·m torque transfer standard. EMPIR 19ENG08 WindEFCY, D3. https://doi.org/10.5281/zenodo.8112428 | 018 | Sec. 2.3; Eq. 26 | Exists 2026-12-07 (contents list has Sec. 2.3, static calibration) |
| Weidinger, P., & Foyer, G. (2019). *Traceable torque measurement under rotation in nacelle test benches: a good practice guide*. PTB. https://doi.org/10.7795/530.20190111 | 018 | Eq. 18, resolution | Exists 2026-12-07 |
| OIML R 111-1 (2004). *Weights of classes E1 … M3*, Table 1. | 018 | Class M1: 50 mg in 1 kg | Checked 2026-12-07 |
| National Bureau of Standards (1966). *Copper Wire Tables*, Handbook 100. | 006, 011 | 0.00393 /K at 20 °C | Checked 2026-12-07 (p. 4, §1.1(b)) |
| IEC 60050-411, IEV 411-51-08, thermal equilibrium. | 011 | Rises varying by no more than 2 K per hour | Checked 2026-12-07 |
| IEEE Std 1812, *Guide for Testing Permanent Magnet Machines* (2014; revised 2023). | 007, 008, 011 | Open-circuit and cogging tests, through Rallabandi et al. and Taran et al. | Not re-checked (paywalled; cited through the papers) |
| ISO 13850 and IEC 60204-1 (stop categories, through Schneider Electric's summary). | 006 | Emergency stop; stop category 0 | Not re-checked |

## Books

| Source | Cited in | For | Status |
| --- | --- | --- | --- |
| Åström, K. J., & Murray, R. M. (2008). *Feedback Systems*. Princeton University Press. | 012, 023, `loop_response.py` | 5.3, rise time, overshoot and settling; 9.3, stability margins | Checked 2026-12-07 (section titles in the contents) |
| Bendat, J. S., & Piersol, A. G. (2010). *Random Data* (4th ed.). Wiley. | 022 | Ch. 6, the H1 estimate and coherence | Not re-checked |
| Pintelon, R., & Schoukens, J. (2012). *System Identification: A Frequency Domain Approach* (2nd ed.). Wiley–IEEE. | 012 | 5.2.2, stepped sine against broadband | Not re-checked |
| Incropera, F. P., et al. *Fundamentals of Heat and Mass Transfer*. | 006 | Table A.1, specific heats | Not re-checked |
| Gamma, E., Helm, R., Johnson, R., & Vlissides, J. (1994). *Design Patterns*. | 006 | Decorator | Not re-checked |

## Manufacturers' documents

| Source | Cited in | For | Status |
| --- | --- | --- | --- |
| ODrive Robotics. ODrive Motors, BotWheel table. | 006, 009, 024, 025, `botwheel.toml` | Published values; Kv line-to-line, current in phase amplitude | Checked 2026-12-07 |
| ODrive Robotics. API reference, CAN protocol, hardware configuration, motor parameters, control, component selection, S1 datasheet. | 002, 004, 006, 007, 011–013, 015–017, 023 | Interfaces, limits, conventions | `current_control_bandwidth` checked 2026-12-07; the rest not re-checked |
| Bojoi, R., & Armando, E. *Getting the back-EMF voltage constant of permanent magnet motors with just one lap wrist using GEN3i data recorder*. HBM. | 001, 007 | The conventional no-load test; the fundamental only | Checked 2026-12-07 ("must correspond only to the fundamental components") |
| maxon motor (2009). *maxon DC motor and maxon EC motor: key information*. | 020 | Rated working point, p. 37 | Checked 2026-12-07 |
| Mayo, S. *Practical understanding of key accelerometer specifications*. Endevco TP 328. | 022 | A ±10% band as a common sensor specification | Checked 2026-12-07 ("typical bands being ±10%, ±1 dB and ±3 dB") |
| Microchip. AN2590, Sec. 1.7, Space Vector Modulation. | 016 | V_bus / √3 | Checked 2026-12-07: the phase voltage stays sinusoidal up to V_bus / √3, the linear range's limit |
| Roboteq. Calculating the motor dynamic braking 3-phase short current. | 016, 021 | Shorted-phase current and drag | Not re-checked |
| Yokogawa. Measuring back EMF; How to make successful harmonic measurements. | 007 | Ke from the fundamental; whole-period windows | Not re-checked |
| Magtrol CTS 100; FUTEK cogging application page. | 008 | Industry cogging practice | Not re-checked |
| Digilent Analog Discovery 3 specifications; Allegro ACS724 datasheet; StepperOnline DSY80-750L2B2M17S datasheet. | 007, 014, 016, 023, `sim.py` | Instrument and absorber figures | Not re-checked |
| Crumlish (2024), Copley Controls, I²t protection; maxon, I²t protection (EPOS4). | 006 | I²t limits | Not re-checked |

## Course material

| Source | Cited in | For |
| --- | --- | --- |
| Gao, J. (2026). MECH 410G Lecture 14, *Development Workflow*. | 010 | Feature branches, pull-request tests, documentation |
| Gao, J. (2026). MECH 410G Lecture 17, *Software Testing and Test Pipelines*. | 003, 006–009, 011–023, 025 | Test pyramid, SIL and HIL |
| Gao, J. (2026). MECH 410G Lecture 18, *Object-Oriented Programming: a Robot Arm*. | 004, 006, 007, 009, 010 | Abstract base classes, template method, class diagrams |
| Gao, J. (2026). MECH 410G Lecture 19, *GUI Design: a Robot Arm Jog Panel*. | 003–005, 009, 010, 018 | Model–view separation, validation |
| Gao, J. (2026). MECH 410G Lectures 20 and 21, *Real-Time Systems*, Parts I and II. | 007 (added 2026-12-07), audit | Nyquist and anti-aliasing; deadlines, jitter and logging |

Software documentation (Python, Qt, pyqtgraph, uv, pytest-qt, GitHub, WCAG) is cited in decisions 003, 004, 010 and 024 for how the tools behave. It was not re-checked in this audit.

## Citation form

Two inconsistencies were found. Decision 025 gave Lecture 17 a title it doesn't have; corrected with a dated note. Lee et al. (2023) appears both with its full author list and as "Lee, U. H., et al."; this page gives the full list, and the accepted records are left as they are.

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
