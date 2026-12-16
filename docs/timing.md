# Timing

How fast each test samples, and whether that is fast enough for what it measures (audit item RT-8). Two rules from Lecture 20 (slide 14) apply:

- **Nyquist.** A signal must be sampled at more than twice its highest frequency, or it aliases, so anything above half the sample rate must be filtered out before sampling.
- **Control.** A loop is sampled at about 10 to 30 times its closed-loop bandwidth. Here the drive closes its own loops; the PC only sends setpoints and reads.

The simulator samples torque, shaft angle and voltage at 1 kHz and phase current at 20 kHz. It has no anti-aliasing filter. On the rig, the hub reads the load cells and the shaft encoder at 1 kHz, the drives report over CAN, and the AD3 records the fast signals.

## Each test

| Test | What is measured | Highest frequency that matters | Sampled at | Enough? |
| --- | --- | --- | --- | --- |
| Torque constant | Steady torque at each current | Steady; cogging at the locked angle is constant | Cradle 1 kHz, averaged over 7 s; drive every 0.1 s | Yes |
| Phase R and L | The drive's own calibration | Inside the drive | – | Not the PC's to sample |
| Back-EMF | V_AB's fundamental and harmonics | 50 Hz fundamental at 200 rpm (15 pole pairs); the 40th harmonic at 2 kHz | Simulator 1 kHz: THD counts to the 9th at 200 rpm (F3, fixed) | The fundamental is resolved. At 4 kHz the 40th harmonic falls exactly at Nyquist, so the last usable harmonic is the 39th. The 40th requires more than 4 kHz with an anti-aliasing filter and room for its transition band (decision 007). |
| Cogging | Torque against angle at 1 rpm | Order 270 at 4.5 Hz; orders kept up to the cradle's 10 Hz band | Cradle and encoder 1 kHz | Yes: 100 times the band. Above its natural frequency the cradle itself filters (decision 022) |
| Shorted drag | Steady drag at each speed | Steady | Drive every 10 ms; cradle 1 kHz | Yes |
| Thermal | Winding temperature | Time constants of 47 s and 32 min | Every 0.25 s | Yes: about 190 readings in the shorter time constant |
| Speed loop | Setpoint and speed | Sines to 100 Hz; bandwidth 12.8 Hz | Setpoints and readings every 1 ms | Yes: 10 samples per period at 100 Hz, and 78 times the bandwidth. The sine fit uses only the known frequency, so harmonics below 500 Hz do not bias it |
| Position loop | Setpoint and angle | Sines to 30 Hz; bandwidth 4.0 Hz | Every 1 ms | Yes |
| Inertia and friction | Current and speed | Sines 1 to 20 Hz; steady speeds | Sines every 1 ms; steady speeds every 10 ms | Yes |
| Loop tests under load | As the loop tests, plus the absorber's current | As the loop tests | Every 1 ms, both drives | Yes |
| Disturbance rejection | Absorber torque and the shaft's angle | Sines 1 to 100 Hz | Every 1 ms | Yes: 10 samples per period at 100 Hz. The angle comes from speed, because encoder counts are too coarse there (decision 015) |
| Efficiency map | Bus power, torque and speed at each point | Steady | Drive every 10 ms; cradle 1 kHz | Yes |
| Cradle calibration | Static torque from masses | Steady | Cradle 1 kHz, averaged | Yes |
| Cradle resonance | Current against cradle torque | Noise to 200 Hz; the cradle's mode | Every 1 ms | The excitation is below 500 Hz. The hub must filter the signal before sampling to suppress modes at or above 500 Hz (F25). |
| Current step | Phase current from the probe | Rise of about 2.2 ms (159 Hz) | Probe 20 kHz on the simulator; the AD3 faster on the rig | Yes: about 44 samples in the rise |
| Rig checks | Each stream's rate and clock | – | Checks at least 900 Hz | Checks the others' assumption |

## On the rig

- **CAN rates.** ODrive sends the encoder's estimate every 10 ms by default (`encoder_msg_rate_ms`), and the q-axis current not at all (`iq_msg_rate_ms`). The 1 ms tests need both at 1 ms on the motor's drive (decisions 012, 013 and 016). The bus load this makes is below.
- **Delay.** Each setpoint is held for 1 ms, which adds about half a period of delay, 18° of phase at 100 Hz (Lecture 20, slide 13). The hold is inside the loop, so the loop tests' margins rightly include it; a delay outside the loop is taken out by their "Delay outside the loop" setting (F11).
- **The PC is not real-time.** Windows is a general-purpose system, built for average performance rather than for meeting every deadline (Lecture 20, slide 9). Decision 029 keeps the periodic loops on the PC, waking at absolute times, with each tick's lateness in `run.json` and the files written by another thread.

## Bus load

Lecture 21 (slide 10) recommends leaving time on a real-time processor core for jitter. For the CAN bus, this project uses a separate planning ceiling of 70% to leave room for bursts and retries (audit item RT-7). The utilization estimate alone cannot establish a worst-case response time.

**The motor's drive: CAN at 1 Mbit/s.** In a 1 ms test it carries:

| Frame | Period | Frames a second |
| --- | --- | --- |
| The command: `Set_Input_Vel`, `Set_Input_Pos` or `Set_Input_Torque` | 1 ms | 1,000 |
| `Get_Encoder_Estimates`: angle and speed | 1 ms | 1,000 |
| `Get_Iq`: the q-axis current | 1 ms | 1,000 |
| `Get_Bus_Voltage_Current` and `Get_Temperature`, for the safety layer | 10 ms each | 200 |
| `Heartbeat` | 100 ms, ODrive's default | 10 |
| Total | | 3,210 |

Every payload fits in 8 bytes. With an 11-bit identifier and 8 data bytes, a frame is 111 bits, and up to 135 with the most stuff bits and the gap after it (Davis et al. 2007, Sec. 2.1.3, Eq. 2). The bus is 36 to 43% busy, inside the budget. A second ODrive on the same bus would make it 71 to 87%, over the budget, so a second drive on CAN needs its own bus.

**The absorber: Modbus RTU over RS485.** Decision 014 commands and reads the absorber every 1 ms in the loaded loop tests and the disturbance test. The rig plan's absorber drive talks Modbus RTU, and the Modbus serial-line guide asks for 1.75 ms of silence after every frame at any rate above 19,200 baud (Modbus Organization 2006, Sec. 2.5.1.1). A command and a reading take two exchanges, four frames, so more than 7 ms; even function 23, which writes and reads in one exchange, takes more than 3.5 ms. The absorber cannot keep a 1 ms period over Modbus (audit F34). The ways out, to choose with the absorber's drive before the rig:

- **An analog torque command,** from the hub or the AD3's waveform generator, with the drive's analog current monitor read by the hub at 1 kHz. Timed by hardware; the PC sets the waveform and reads the hub's frames.
- **A drive with a faster fieldbus,** such as CANopen on a second CAN bus, or EtherCAT.
- **The absorber every 10 ms.** Load steps and holds still work; the disturbance test's sines stop near 10 Hz, at 10 samples a period.

## Where each periodic job runs

Decision 029 (audit item RT-1). Lateness is how much later than its scheduled time a tick wakes.

| Job | Period | Runs on | Budget |
| --- | --- | --- | --- |
| Sweeps, sines, ramps and holds: a command and a reading each period | 1 ms | The PC, on a ticker | 99.99% of ticks within 1 ms; none later than 0.5 s, the safety layer's limit |
| The absorber's ramps and holds; the driven tests' readings | 10 or 100 ms | The PC, on a ticker | Within one period |
| The torque-constant and thermal tests' readings, the rig checks' | 0.1 and 0.25 s | The PC, on a ticker | Within one period |
| Writing the run folder | As events come | The PC, a writer thread | Never inside the test's thread |
| Current, speed and position loops | The drive's control period | The drive | Not the PC's |
| Load cells and shaft encoder | 1 ms | The hub, time-stamped at the source | Not the PC's; clocks aligned to the hub's (RT-6) |
| Phase voltage, phase current | The AD3's rate | The AD3, time-stamped at the source | Not the PC's |

`scripts/measure_timing.py` measures a 1 ms loop on any computer, with the run folder writing as a run does: run it for ten minutes on the rig's computer with the window open (RT-5).

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and edited by me.
