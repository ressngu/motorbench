# 008. Cogging measurement

- Status: Accepted
- Date: 2026-12-01
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Cogging is the torque between a motor's magnets and its stator teeth with no current flowing. It repeats with the rotor's angle, and its fundamental has as many cycles per revolution as the least common multiple of the slot and pole counts (Zhu & Howe, 2000, Sec. III). It is felt as torque ripple at low speed, and it limits how smoothly a motor can hold or follow a position.

The rig plan's test B5 measures it in the driven configuration of decision 007: the absorber turns the motor slowly with its phases open, the motor is turned both ways, and the two directions are averaged to cancel friction, with an FFT over angle. This record settles four questions that plan left open: the speed, how cogging is separated from friction, where each sample's angle comes from, and how the result is summarized.

Two constraints shape the answers:

- **The cradle is trusted only at low frequencies.** The rig plan treats it as quasi-static and trusts readings below about a fifth of its natural frequency, roughly 10 Hz, until its resonance test (A2) measures it. A cogging order k turning at n rpm appears at k·n/60 Hz.
- **The BotWheel's slot count is not published.** It has 30 poles; the simulator assumes 27 slots, so cogging order 270, and the test reports whatever order it finds. At 2 rpm, the rig plan's speed, order 270 is at 9 Hz and its second harmonic at 18 Hz.

## Options

### How the motor turns

| Option | For | Against |
| --- | --- | --- |
| Step the angle, stop, read (the position method in Piccoli & Yim, 2016) | No speed effects at all | Thousands of positions, each waiting to settle: hours per revolution; needs the absorber in position control |
| Constant low speed, both directions | The usual method: IEEE Std 1812 turns the motor at about 3 rpm (as described in Taran et al., 2019, Sec. II); Magtrol's cogging test system turns it at 1–10 rpm both ways and recommends the lower speeds; Leitner et al. (2020) used 1 rpm | The cogging frequency must stay inside the cradle's band, so it has to be slow; cogging swings the speed |

### How cogging is separated from friction

| Option | For | Against |
| --- | --- | --- |
| One direction, minus its mean | Half the time | Friction that varies with angle stays in the result; the offset and the friction cannot be told apart |
| Both directions: their average is cogging, half their difference is drag | Cogging depends on angle only, while bearing friction and iron hysteresis reverse with direction (Leitner et al., 2020; Piccoli & Yim, 2016); gives the drag as a by-product; the cogging comes out free of offset | Twice the time |
| No friction to remove: an air-bearing rheometer (Leitner et al., 2020) | Cleanest | Not this rig |

### Where each sample's angle comes from

| Option | For | Against |
| --- | --- | --- |
| From time, assuming a steady speed | No extra sensor | In the simulator, at 1 rpm cogging swings the speed by ±88% and the angle strays 13% of a cogging period from a straight line, which smears the cogging |
| The drives' encoders, through `read_state()` | No new interface | Read every 0.1 s, too slow for a swing at 4.5 Hz; faster polling from Python on Windows is uneven (decision 001); the absorber's servo is read over Modbus |
| The rig's own encoder on the shaft, read by the hub at the same instants as the load cells | Angle and torque sampled together at 1 kHz on one clock; independent of both drives; cogging test systems pair the torque with an encoder this way (Magtrol; FUTEK; Piccoli & Yim used a 12-bit encoder) | A fourth interface, and an encoder to buy |

### How the result is summarized

| Option | For | Against |
| --- | --- | --- |
| Peak-to-peak over a revolution | IEEE Std 1812's measure (Taran et al., 2019, Sec. II) and Magtrol's | Noise and content the cradle cannot follow both push it up |
| Order spectrum: FFT over one revolution | Shows which orders are present: the slot-pole order comes from the design, while low orders and sidebands point to eccentricity and tolerances (Taran et al., 2019, Sec. VI) | Not one number |

## Decision

- **Driven configuration, 1 rpm, both directions.** Each trial is a forward pass then a reverse pass, and each pass records one whole revolution, as IEEE Std 1812 does. There are 3 trials, with 2 s to settle before each pass; that takes about 6 minutes. At 1 rpm, order 540, twice the expected cogging order, sits at 9 Hz, inside the cradle's 10 Hz. At IEEE's 3 rpm, order 270 itself would be at 13.5 Hz. The speed, revolutions, trials, settling time and the cradle's band are settings with limits (`param()`).
- **The absorber's speed limit is tightened to 1 rad/s**, about twice the fastest setting (5 rpm).
- **A fourth interface, `ShaftEncoder`.** Its `read_block(duration_s)` returns an `AngleSeries` of times and shaft angles, exactly like `TorqueSensor`. The angle counts whole turns rather than wrapping. `Rig` gains an optional `encoder`, a test declares `needs_encoder`, and `check_rig` refuses a rig without one. The run folder saves `angle_samples.csv`. The simulator's encoder has 2¹⁴ counts, reads the shaft in whole counts at the same instants as the cradle, and is fitted in the driven configuration.
- **Each pass becomes a profile.** Every torque sample takes the encoder's angle at its timestamp, so an uneven speed does not matter. Only whole revolutions count, so every angle counts equally. The torque is averaged in 8,192 angle bins, and the passes in each direction are averaged. Averaging repeated revolutions at the same angle is synchronous averaging: noise falls with the number of revolutions, while anything tied to the angle stays (Braun, 1975).
- **Cogging is the average of the directions, and drag is half their difference.** The average's mean is the reading's offset, since cogging averages to zero over a revolution (Leitner et al., 2020); it is reported and removed. Drag is bearing friction and iron hysteresis at the test speed.
- **Orders above the cradle's band are dropped.** The highest order kept is band × 60 / speed: 600 at the defaults. The peak-to-peak value is taken after that, so the band limits the noise too. The largest dropped order is reported, and if it is bigger than the largest kept one, the headline says to run slower.
- **Reported:** peak-to-peak cogging, the dominant order and its amplitude with a 95% interval from the trials (Student's t with n − 1 degrees of freedom), the drag, the offset, the order spectrum, and a plot of the revolution, a close-up of both directions and the spectrum.
- **The shared driven code moves to `driven.py`.** The ramped absorber speed from decision 007 now serves both the back-EMF and cogging tests.

## How it will be tested, and why

| Test | Why |
| --- | --- |
| A synthetic pass gives back its amplitude, less the bin's known loss, sinc(270/8192), under 0.2% | The estimator against a known answer |
| A pass whose speed swings ±80% gives the same profile; the same pass with the angle taken from time loses more than 10% | Shows why the angle comes from the encoder |
| Forward and reverse passes with drag and an offset: the average is the cogging, half the difference is the drag | The separation of Leitner et al. (2020) |
| Three orders together: the peak-to-peak value matches the true one over a revolution | IEEE Std 1812's definition |
| An order above the band is dropped, reported, and flagged in the headline | The cradle's band (rig plan, test A2) |
| A short pass, or an encoder with fewer counts than bins, is refused | A bin without samples would be silently wrong |
| An encoder that does not turn stops the run after twice the pass's time | Fault injection: a slipping coupling (Lecture 17, slides 9–10) |
| Simulator: the full protocol finds order 270, its amplitude within 2%, the peak-to-peak within 5% and the drag within 2%, with every limit active | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |

## Consequences

- One pull request: this decision, the encoder interface, the simulated encoder, `driven.py`, and `CoggingTest` in the window.
- What the simulator showed, with its assumed 25 mN·m of cogging at order 270 and 60 mN·m of friction:
  - The order comes back exactly, the drag within 0.2% and the offset within 0.01%.
  - The amplitude reads 0.9% low. The bins account for 0.2%. The rest is viscous friction: the speed swing modulates it, and the two directions do not cancel it exactly, because the speed loop's lag shifts the swing opposite ways in the two passes. With viscous friction removed, the amplitude comes back within 0.1%.
  - The peak-to-peak value reads 2.5% high, from noise. More revolutions or trials lower it.

  On the rig, a stiffer absorber speed loop shrinks the swing and the viscous error with it.
- (Added 2026-12-08: audit F12. The test now also records the shaft's speed ripple at the dominant order, in phase with the cogging and in quadrature with it, from the encoder's angle differentiated and binned as the torque is. The cradle reads the cogging less b times that ripple, so the datasheet adds it back, with b from the inertia and friction test, in a section of its own; the summary keeps the amplitude as read. On the simulator the ripple is 0.0871 rad/s, 83% of the 1 rpm speed, and the amplitude goes from 0.024782 to 0.025000 N·m. The bins take off 0.07 to 0.09%, not the 0.2% above: that figure holds for an even speed, and with the speed swinging, each bin's samples crowd toward its slower side. This run's noise happens to add about as much, inside the interval.)
- Hardware phase:
  - The shaft encoder needs at least 8,192 counts per revolution, so every bin gets samples; 14 bits gives two counts per bin. The hub reads it in the same frame as the load cells.
  - At 1 kHz, a sample must move less than a bin, which limits the speed to about 5 rpm.
  - The cradle's band from test A2 replaces the 10 Hz default. (Added 2026-12-06: decision 022 adds A2; set the cradle bandwidth to its flat band.)
  - The BotWheel's cogging is small next to the 200 N load cells' range (the simulator's 25 mN·m is 0.25% of ±10 N·m at the 50 mm arm). Averaging removes noise but not a load cell's resolution, so the smaller load-cell pair planned for small motors suits this test.
- Decision 001 gets a dated note: a fourth device interface.

## References

- Zhu, Z. Q., & Howe, D. (2000). Influence of design parameters on cogging torque in permanent magnet machines. *IEEE Transactions on Energy Conversion*, 15(4), 407–412. Sec. III: the fundamental order is the least common multiple of the slot and pole numbers. https://eprints.whiterose.ac.uk/889/1/zhuzq20.pdf
- Leitner, S., Krenn, G., Gruebler, H., & Muetze, A. (2020). Rheometer-based cogging and hysteresis torque and iron loss determination of sub-fractional horsepower motors. *IEEE Transactions on Industry Applications*, 56(4), 3679–3690. Summarized in Anton Paar's application note: 1 rpm both ways, cogging as the average and hysteresis as half the difference, p. 2. https://www.theengineer.co.uk/media/1ielaxuz/no-load-investigations-of-sub-fractional-horsepower-permanent-magnet-motors.pdf
- Piccoli, M., & Yim, M. (2016). Anticogging: torque ripple suppression, modeling, and parameter selection. *The International Journal of Robotics Research*, 35(1–3), 148–160. Sections "Waveform Collection" (both directions) and "Ripple Modeling" (friction as half the difference). https://www.modlabupenn.org/wp-content/uploads/piccoli_matthew_anticogging_torque_ripple_suppression_modeling_and_parameter_selection.pdf
- Taran, N., Rallabandi, V., Ionel, D. M., Zhou, P., Thiele, M., & Heins, G. (2019). A systematic study on the effects of dimensional and materials tolerances on permanent magnet synchronous machines based on the IEEE Std 1812. *IEEE Transactions on Industry Applications*, 55(2). Sec. II: IEEE Std 1812's cogging test (peak-to-peak over one revolution, about 3 rpm, open circuit); Sec. VI: eccentricity as sidebands. https://sparklab.engr.uky.edu/sites/spark/files/2019%20IEEE%20TransOnIAS%20UKSpark%20Manufacturing%20Tolerances.pdf
- IEEE Std 1812, *IEEE Guide for Testing Permanent Magnet Machines* (2014; revised 2023).
- Magtrol. CTS 100 series cogging test system [Data sheet]. Low speed of 1–10 rpm, both directions, peak-to-peak cogging, FFT, friction as the average. https://pdf.directindustry.com/pdf/magtrol/cts-100-series-cogging-test-system/7124-711290.html
- FUTEK. Cogging torque measurement [Application page]. Torque sensor with an integrated encoder as the angle reference. https://www.futek.com/applications/Cogging-Torque-Measurement
- Braun, S. (1975). The extraction of periodic waveforms by time domain averaging. *Acustica*, 32(2). https://www.ingentaconnect.com/contentone/dav/aaua/1975/00000032/00000002/art00004
- Gao, J. (2026). MECH 410G Lecture 17, slides 9–10 and 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
