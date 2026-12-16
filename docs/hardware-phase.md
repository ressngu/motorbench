# Hardware phase

What motorbench needs before, and on, the first day with the rig (audit items COM-5, RIG-3 to RIG-5, RT-6 and RT-10). The tests, the safety layer and the window run on the rig unchanged once each device has an adapter; this page lists what is left, in the order to do it.

## 1. Decide and buy

| Item | Why | Finding |
| --- | --- | --- |
| The absorber's fast link: an analog torque command from the hub or the AD3, with the drive's current monitor read by the hub; or a drive with CANopen or EtherCAT; or the absorber at 10 ms | Modbus RTU cannot carry a command and a reading every 1 ms (`timing.md`, Bus load). Choose before buying the absorber's drive | F34 |
| Enforce 90% of full scale in the hub and report overload as a latched flag | Host scheduling and link delays can interrupt the 0.1 s cradle checks. Preserve raw history for overlapping reads. | F99 |
| A low-pass filter below 500 Hz in front of the hub's load-cell ADC, or faster sampling | A cradle mode above 500 Hz would alias into the band the resonance test reads | F25 |
| The cradle's 150 mm arm, or a longer one, for the current step | 15 A makes about 14 N·m, more than the 200 N cells' ±10 N·m at 50 mm | F32 |
| The voltage and current probes' calibrations, with their uncertainties | No interval holds the probes' gains yet: the back-EMF constant's and the current step's would grow by them | COM-5 |
| Absorber module B, the 4:1 gearbox, for loads above module A's 7.17 N·m | The loaded tests are capped at module A's torque | COM-5 |
| A second CAN bus, only if a second ODrive joins | One ODrive at 1 ms fills 36 to 43% of the bus; two would fill 71 to 87% | RT-7 |

## 2. Write the adapters

Each adapter implements its interface in `interfaces.py` and gets a contract test against a stand-in device, a virtual CAN bus or a recorded serial stream, so CI tests it without the rig (RIG-3).

| Adapter | Interfaces | Through | What it must do |
| --- | --- | --- | --- |
| ODrive S1 | `MotorDrive` | python-can, CAN at 1 Mbit/s | Enable cyclic 1 ms frames (`Get_Encoder_Estimates` `0x009`, `Get_Iq` `0x014`) and 10 ms frames (`Get_Bus_Voltage_Current` `0x017`, `Get_Temperature` `0x015`) (`timing.md`); stamp `DriveState.t_s` from the 1 ms stream while enforcing internal staleness timeouts on the 10 ms bus and temperature streams; select `Set_Controller_Mode` and zero stale setpoints before `enable()`; scale `set_current()` into `Set_Input_Torque` (`0x00E`) by `<axis>.config.motor.torque_constant`; use `RxSdo`/`TxSdo` (`0x004`/`0x005`) with `flat_endpoints.json` endpoint IDs for `measure_phase()`; enter `start_guard` before acquiring the bus lock, send the calibration start under both locks in order with any disable, then release both before waiting for IDLE (F97); keep cyclic telemetry active with the motor drive off while the absorber runs (F98); make `disable()` thread-safe to call from another thread while `measure_phase()` runs (decision 017; audits F77 and F85) |
| Hub (STM32) | `TorqueSensor`, `ShaftEncoder`, `Interlocks` | USB serial, frames at 1 kHz with a checksum | Time-stamp at the source; drop the drives' enables itself on the E-stop, the guard or a lost heartbeat (`failure-modes.md`, Not covered yet) |
| AD3 | `VoltageSensor`, `CurrentProbe` | pydwf | For THD through the 40th harmonic at 200 rpm on the BotWheel, sample above 4 kHz with headroom for the anti-aliasing filter (decision 007). Stream continuously in `acqmodeRecord` over USB into a host ring buffer and slice the last `duration_s` on `read_block()`. At 10 kHz, the longest `BackEmfSettings.record_s` of 30 s needs 300,000 samples, far above the AD3's 32,768-sample hardware FIFO (audit F85). |
| Absorber drive | `MotorDrive` | As F34 decides | The same safety layer holds it (decision 007); `disable()` must be thread-safe if called concurrently from STOP |
| Bench teardown | `Bench` | Hardware bench factory passed to `app.main()` | Implement `Bench.close()` to release exclusive CAN, USB-serial and AD3 device handles and stop background reader threads at the end of every run or on start refusal; return static `rig_info` metadata so the window hides the simulation-speed control and avoids opening live handles on test selection (audit F85) |
| Clock | `Clock` | `WallClock`, already built | Measured on the rig's computer (below) |

## 3. Before rig day

1. **Timing (RT-5).** On the rig's computer, with the window open and a browser running: `uv run python scripts/measure_timing.py --seconds 600`. Decision 029's budget: 99.99% of 1 ms ticks within one period, none later than 0.5 s. If it is not met, the 1 ms waveforms move to the hub.
2. **The rig file.** Copy `rig_files/simulated.toml` and give the real arm, load cells and serial numbers, full scale, optional indicator quantization step `resolution_nm` (audit F65 and F30), supply window, and `[absorber]` `kt_nm_a`, `max_load_nm` and `[absorber.limits]` (audit F85), with `interlocks = true` and the 100 ms `reading_timeout_s` (decisions 031 and 032). Start the window with `--rig` and the file.
3. **The motor file.** The BotWheel's ships with motorbench; another motor needs its own, with each published value's convention (decision 030).
4. **Clocks (RT-6).** With the hub, the drives and the AD3 connected, align their time stamps to the hub's, as the rig plan says, and measure the offset left. It must be under one period, 1 ms; the rig checks catch only a stream more than 50 ms behind.
5. **STOP (RT-10).** With the hub's heartbeat at 100 ms or less, time how long the drives take to turn off after STOP is pressed, and after the USB cable is pulled. Write both in `failure-modes.md`.

## 4. Rig day, in order

The window lists the tests in this order (decision 026). Each step needs the one before it (RIG-4).

1. **Interlocks.** With the drives unpowered, start a locked test with the shaft lock out, then a free test with the guard open: each must be refused, saying which switch to set.
2. **Direction (F19).** After ODrive's calibration, command a slow positive speed from `odrivetool` and watch the shaft from its end. Record the observed direction in the rig file as `positive = "counterclockwise"` or `"clockwise"`; every run then records it, and the datasheet states it.
3. **Rig check, locked.** All 11 checks pass: each stream's clock and rate, the drive's idle temperature (5 to 50 °C, confirming `Get_Temperature` CAN frames are enabled; audit F86), the cradle's zero, and its torque per amp in sign and scale. Keep "Signals…" open while it runs: the arrows of the ODrive's and the hub's links should light as commands go out and readings come back through their adapters (decisions 033 and 034).
4. **Cradle calibration.** Then compare its resolution with the 25 mN·m cogging the BotWheel should show; if the resolution is not well below it, use the smaller load-cell pair for the cogging test (F30).
5. **Cradle resonance.** The flat band must cover what the torque tests read; a mode near 500 Hz needs F25's filter first.
6. **The locked and free tests,** top to bottom in the window. The thermal test ends the locked group because it leaves the motor hot.
7. **Rig check, driven.** Once the absorber is coupled, verify all 13 checks. For the BotWheel sweep to 200 rpm with 40 harmonics, set `Minimum voltage sample rate` above 4,000 Hz and within the probe's configured rate. The check measures the stream during commissioning. Confirm `thd_top_harmonic` in the subsequent back-EMF summary before reporting distortion through the 40th harmonic (decisions 007 and 025).
8. **The absorber's tests,** turning and then loading the motor, and then the datasheet. A dedicated loaded commissioning check verifying `ibus_a` polarity and absorber Kt against the cradle is deferred to this hardware phase alongside F34 (decision 025, note of 2026-12-12).

## 5. What carries over from the simulator

On the rig no result has a known truth, so the software-in-the-loop tolerances give way to agreement between independent measurements (RIG-5).

| Check | On the simulator (v0.25.0) | On the rig, passes when |
| --- | --- | --- |
| Rig checks | All 11 and all 13 pass | All pass |
| Kt from torque against Kt from back-EMF | E_n = 0.14 | \|E_n\| ≤ 1 |
| Km from Kt and R against Km from the shorted drag | E_n = 0.38 | \|E_n\| ≤ 1 |
| Kt against ODrive's published 0.951 N·m/A | +0.0099% | Reported, not judged: ODrive calls its figures approximate |
| Run timing | No tick late | Within decision 029's budget, from each `run.json` |
| Safety trips (`failure-modes.md`) | Each shown by a test | Repeat the E-stop, guard and silent-drive cases by hand once |

## 6. After the first rig day

- **LR-2,** the current loop's frequency response, needs a current reference faster than CAN, such as the AD3 driving an analog input (decision 023).
- **A finer angle reading** in the locked setup (F28); live angle polling during manual rotor relocks on non-simulator benches is built (F27).
- **Other motors and drives:** a simulator built from any motor file (F10), drives that lack a feature such as `measure_phase` (MOT-3), gearboxes (MOT-4) and each motor's ranges (MOT-5).
- **Cart emulation,** the rig plan's E1 (F17).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
