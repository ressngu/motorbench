# 014. Loaded configuration and load tests

- Status: Accepted
- Date: 2026-12-04
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Torres et al. (2026, Sec. 4.3) test an actuator under load in five ways, with a second actuator or a brake providing the torque:

- **DL-1:** a speed step to the nominal speed, held 5 s, then the nominal torque for 1 min.
- **DL-2:** speed sines from 1 to 100 Hz under the nominal torque.
- **DL-3:** position sines of ±π rad from 1 to 50 Hz under the nominal torque.
- **DL-4:** a held position while the load adds a sine torque of 10% of nominal, 1 to 400 Hz.
- **DL-5:** a 0 to π rad step, holding 0 for 2 s with the nominal torque applied 0.5 s in, then π for 2 s.

Under load, their GL80's speed bandwidth fell from 28 to 10.4 Hz and its position bandwidth from 12.0 to 7.3 Hz (Tables 2 and 4), so load matters. The rig plan names this the loaded configuration, both drives active, and decision 007 built the rig for it: the absorber coupled to the motor. Only the driven configuration, with the motor's phases open, uses it so far. Decision 012's loop tests and their analysis can run unchanged with the absorber holding a torque.

## Options

### How the loaded rig is named

| Option | For | Against |
| --- | --- | --- |
| A configuration of its own, loaded, set up as driven | `run.json` says what was done, the window builds the right bench, and `check_rig` refuses a mismatch | One more configuration |
| The driven configuration with both drives on | No change | Decision 007 defines driven as the motor's phases open; the record would say driven for a run the motor drove |

### How the load is applied

| Option | For | Against |
| --- | --- | --- |
| The absorber in torque control: its current is the load over its Kt | A constant torque whatever the speed, as Torres et al.'s "nominal load torque" | Only as good as the absorber's Kt, from its datasheet |
| The absorber in speed control | Already used by the driven tests | It would fight the motor's loop instead of loading it |

### How much load

| Option | For | Against |
| --- | --- | --- |
| The motor's nominal torque, as Torres et al. use | Their protocol exactly | The BotWheel's is about 4.76 N·m (5 A × 0.951 N·m/A); the absorber is rated 2.39 N·m and holds 7.17 N·m for only seconds |
| Up to the absorber's rated torque, 2 N·m by default | Within the absorber's rating; 42% of the BotWheel's nominal torque | Less than Torres et al. apply |

### How the tests are split

| Option | For | Against |
| --- | --- | --- |
| A load setting on decision 012's tests | Fewer tests in the list | A setting would change a test's configuration, but the window builds the bench from the test's class |
| Two loaded tests: speed (DL-1 and DL-2) and position (DL-5 and DL-3) | Each has its own configuration and protocol; free and loaded results sit side by side on the datasheet | Two more tests in the list |

## Decision

- **A loaded configuration.** `Configuration.LOADED`, set up as driven: the rig must have the absorber, and the simulator builds it the same way.
- **The load.** The absorber holds a current of the load torque over its Kt, 0.0912 N·m/A for peak phase current (its datasheet's 0.129 N·m/A rms, decision 007), opposing the step. It is commanded and read every 1 ms with the motor, so its safety checks run every period (decision 006), and its readings are kept with the motor's. The load is 2 N·m by default and at most the absorber's rated 2.39 N·m. (Added 2026-12-09: the rig plan's absorber drive talks Modbus RTU, which cannot carry a command and a reading every 1 ms; audit F34 and `timing.md` give the ways out, to choose with the absorber's drive.)
- **Speed loop under load (DL-1 and DL-2).** Each trial rests for 1 s, steps to 100 rpm and holds it for 5 s, then the load comes on and the step is held for 60 s more (Torres et al., DL-1). The dip and the time until the speed stays within 5% of the command are Torres et al.'s Dynamic Robustness, DR_A and DR_Tr (Eq. 10, with their 5% bound). The speed-loop test's sines, 100 ± 50 rpm from 0.5 to 100 Hz, then run under the load (DL-2). The load comes off at the end. The results are the speed-loop test's, under load, with the dip and the recovery time.
- **Position loop under load (DL-5 and DL-3).** Each trial holds its start for 2 s with the load coming on 0.5 s in, steps 180° and holds it for 2 s (Torres et al., DL-5). The position-loop test's sines, ±5° from 0.5 to 30 Hz, then run under the load (DL-3). Torres et al.'s ±π rad is not used, for the speed-limit reason in decision 012. The results are the position-loop test's, under load.
- **Datasheet.** Each loaded result is named for its test, such as "Speed loop under load bandwidth", so it sits beside the free value. The dip and the recovery time are added for the speed loop.
- **Next.** DL-4, the vibration test, and Torres et al.'s indices that compare loaded with free runs (LRI and UBUL), come in the next pull request. (Added 2026-12-04: decision 015 adds DL-4 and the LRI, and leaves out BWPI and UBUL, which need a nominal speed that ODrive does not publish for the BotWheel.)

## How it will be tested, and why

| Test | Why |
| --- | --- |
| The plans load at Torres et al.'s times: after the 5 s hold for speed, 0.5 s into the 2 s rest for position | The protocols |
| The load step gives a known dip and recovery time; a loop that never recovers has none | The analysis, against a closed form |
| A short loaded run has no load at rest or during the step, the load after that, and none at the end | The load's timing on the simulator |
| A loaded rig needs the absorber; the simulator builds it as driven; a loaded test refuses a free rig | The configuration |
| A load with no absorber is refused | The new command |
| Simulator: the load step's dip and recovery time match a linear model of the coupled shaft | Software-in-the-loop test of the whole chain (Lecture 17, slides 16–18) |
| Simulator: a constant load leaves the simulated speed loop's response as it was; under load, the position step still ends where it was sent, as fast | What a linear loop that does not saturate should do |
| A loaded run reaches the datasheet | The records |

## Consequences

- One pull request: this decision, the loaded configuration, the two tests, the load in `sweep.drive`, the documents and the tests. With the 20 s peak current already merged, the version becomes 0.7.0.
- On the simulated BotWheel (seed 1, five trials), the speed loop under load has a 12.67 Hz bandwidth and a 75.5° phase margin, as without load. The simulated drive is tuned for the shaft it turns, and a constant load does not change a linear loop. When the 2 N·m load comes on at 100 rpm, the speed dips 5.89 rad/s (56 rpm) and is back within 5% in 0.20 s, as the linear model predicts (5.89 rad/s, 0.20 s). The position loop under load has a 3.77 Hz bandwidth, against 4.01 Hz without, because the absorber's friction adds to the motor's (decision 012). Its 180° step rises in 129 ms, against 128 ms. (Added 2026-12-04: with the simulated shaft fixed (decision 015), the position loop under load has a 3.76 Hz bandwidth, against 4.00 Hz without, and both 180° steps rise in 128 ms. The speed loop's results are unchanged.)
- Torres et al.'s actuators lost far more under load. On the rig, current limits, saturation and compliance in the coupling will show what the simulator cannot.
- The tests take about 10 and 6 minutes at 1×. The loaded speed run holds about 620,000 readings, or 60 MB in `drive_states.csv`.
- The absorber's readings stay in the analysis but not yet in the run folder, as for the driven tests. (Added 2026-12-04: they are now saved, in `absorber_states.csv`; see decision 005.)

## References

- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301. Sec. 4.3 (DL-1 to DL-5), Sec. 5.1.6 (Eq. 10, Dynamic Robustness), Tables 2 and 4. https://doi.org/10.3390/act15060301
- StepperOnline. DSY80-750L2B2M17S servo motor datasheet (2.39 N·m rated, 7.17 N·m peak, 0.129 N·m/A rms), as in decision 007.
- Gao, J. (2026). MECH 410G Lecture 17, slides 16–18.

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
