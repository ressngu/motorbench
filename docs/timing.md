# Timing

How fast each test samples, and whether that is fast enough for what it measures (audit item RT-8). Two rules from Lecture 20 (slide 14) apply:

- **Nyquist.** A signal must be sampled at more than twice its highest frequency, or it aliases, so anything above half the sample rate must be filtered out before sampling.
- **Control.** A loop is sampled at about 10 to 30 times its closed-loop bandwidth. Here the drive closes its own loops; the PC only sends setpoints and reads.

The simulator samples every sensor at 1 kHz with no anti-aliasing filter. On the rig, the hub reads the load cells and the shaft encoder at 1 kHz, the drives report over CAN, and the AD3 records the fast signals.

## Each test

| Test | What is measured | Highest frequency that matters | Sampled at | Enough? |
| --- | --- | --- | --- | --- |
| Torque constant | Steady torque at each current | Steady; cogging at the locked angle is constant | Cradle 1 kHz, averaged over 7 s; drive every 0.1 s | Yes |
| Phase R and L | The drive's own calibration | Inside the drive | – | Not the PC's to sample |
| Back-EMF | V_AB's fundamental and harmonics | 50 Hz fundamental at 200 rpm (15 pole pairs); the 40th harmonic at 2 kHz | Simulator 1 kHz: THD counts to the 9th at 200 rpm (F3, fixed) | Fundamental yes. For the THD to the 40th, the AD3 needs at least 4 kHz at 200 rpm, behind an anti-aliasing filter (decision 007) |
| Cogging | Torque against angle at 1 rpm | Order 270 at 4.5 Hz; orders kept up to the cradle's 10 Hz band | Cradle and encoder 1 kHz | Yes: 100 times the band. Above its natural frequency the cradle itself filters (decision 022) |
| Shorted drag | Steady drag at each speed | Steady | Drive every 10 ms; cradle 1 kHz | Yes |
| Thermal | Winding temperature | Time constants of 47 s and 32 min | Every 0.25 s | Yes: about 190 readings in the shorter time constant |
| Speed loop | Setpoint and speed | Sines to 100 Hz; bandwidth 12.7 Hz | Setpoints and readings every 1 ms | Yes: 10 samples per period at 100 Hz, and 79 times the bandwidth. The sine fit uses only the known frequency, so harmonics below 500 Hz don't bias it |
| Position loop | Setpoint and angle | Sines to 30 Hz; bandwidth 4.0 Hz | Every 1 ms | Yes |
| Inertia and friction | Current and speed | Sines 1 to 20 Hz; steady speeds | Sines every 1 ms; steady speeds every 10 ms | Yes |
| Loop tests under load | As the loop tests, plus the absorber's current | As the loop tests | Every 1 ms, both drives | Yes |
| Disturbance rejection | Absorber torque and the shaft's angle | Sines 1 to 100 Hz | Every 1 ms | Yes: 10 samples per period at 100 Hz. The angle comes from speed, because encoder counts are too coarse there (decision 015) |
| Efficiency map | Bus power, torque and speed at each point | Steady | Drive every 10 ms; cradle 1 kHz | Yes |
| Cradle calibration | Static torque from masses | Steady | Cradle 1 kHz, averaged | Yes |
| Cradle resonance | Current against cradle torque | Noise to 200 Hz; the cradle's mode | Every 1 ms | Yes up to 500 Hz. A mode above 500 Hz would alias unless the hub's ADC filters it out (F25) |
| Current step | Phase current from the probe | Rise of about 2.2 ms (159 Hz) | Probe 20 kHz on the simulator; the AD3 faster on the rig | Yes: about 44 samples in the rise |
| Rig checks | Each stream's rate and clock | – | Checks at least 900 Hz | Checks the others' assumption |

## On the rig

- **CAN rates.** ODrive sends the encoder's estimate every 10 ms by default (`encoder_msg_rate_ms`), and the q-axis current not at all (`iq_msg_rate_ms`). The 1 ms tests need both at 1 ms on the motor's drive, and the loaded tests on the absorber's too (decisions 012, 013 and 016). The bus load this makes is audit item RT-7.
- **Delay.** Each setpoint is held for 1 ms, which adds about half a period of delay, 18° of phase at 100 Hz (Lecture 20, slide 13). The loop tests' phase includes it (F11).
- **The PC isn't real-time.** Windows is a general-purpose system, built for average performance rather than for meeting every deadline (Lecture 20, slide 9). Audit items RT-1 to RT-5 decide where the 1 ms jobs run and measure how late they are.

AI usage: drafted with Claude; reviewed and edited by me.
