# User manual

motorbench runs characterization tests on a brushless motor, saves everything each run measured, and sums the results up in a datasheet. For now it runs on a simulated bench: a simulated ODrive BotWheel on a torque cradle, with an absorber motor that can spin it or load it. The same tests will run on the real rig in the hardware phase; until then, every number it reports comes from the simulator.

## Install

motorbench needs [uv](https://docs.astral.sh/uv/getting-started/installation/), version 0.13.10 or later. uv installs the right Python (3.14) and every package the first time it runs.

```
git clone https://github.com/ressngu/motorbench.git
cd motorbench
uv sync
```

## Open the window

```
uv run motorbench
```

Preferences are stored in `~/.motorbench/session.ini` under the account home directory. The window restores its size and position, simulation speed, motor and rig paths, unit, selected setup and test, and explicit form edits. Changing unit or motor clears the edits and the preceding readings. A question mark in the setup count or test status means that readiness could not be read. Command-line `--motor` and `--rig` take precedence. A missing restored file falls back to the packaged one. Use `--fresh` to bypass both reading and writing the INI.

A fresh window opens on "1. Check and calibrate", with "Rig check, locked" selected. The form shows the range allowed by the setting, motor and rig. A tooltip explains each narrower limit. Start checks the settings again.

The Test selector has keyboard focus at launch. A rule separates the settings from their source and readiness notes. The left side of the window follows the order of the work from top to bottom: choose a test, set it up and run it. The right side shows what the test is doing.

```text
motorbench  Bench  Motor [Model v]  Unit [ID v] [Add unit] [Open run] [Open last run] [Make datasheet]
+-- Test ---------------------------+  +-- Live readings -------------------+
| Setup [2. Rotor locked       v]   |  | Current Speed Bus    Temp.   Angle |
| how to set the rig up             |  | 1.00 A  0 rpm 36.0 V 31.2 °C 0.00° |
| Test  [Torque constant   v] [?]   |  |                      [Signals…]    |
|                                   |  | method and paper                   |
+-----------------------------------+  +------------------------------------+
+-- Settings -----------------------+  +-- Each trial ----------------------+
| Settling time (0 to 5 s) [1.00 s] |  | one point per trial                |
| ... one row per setting           |  |                                    |
+-----------------------------------+  +------------------------------------+
+-- Run ----------------------------+  +-- Drive current or Shaft speed ----+
| Simulation speed  [10x        v]  |  | the test's reading against time    |
| [Start]                           |  |                                    |
| [Continue]                        |  |                                    |
| [#######   STOP (Esc)   #######]  |  |                                    |
+-----------------------------------+  +------------------------------------+
Status bar: Ready | Running | Kt = ... | Stopped: ...              [progress]
```

| Part | What it shows |
| --- | --- |
| Open run… | Select a folder to see the saved date, result and plot with blank readings. Full-size plot opens the original image. The reported quantities precede the recorded fields. Check the unit, both file comparisons and the settings before Run again. The current limits and calibration apply. A new folder preserves the original. Reviewing saved values does not store them as manual edits. If check rows disagree with the recorded failure count, the original fields and plot take precedence. |
| Reset to defaults | Restore the selected form from the current configuration and leave review. |
| Motor and Unit | The motor button selects a TOML file while idle and clears the unit. Add unit accepts an ID such as BW-01 and an optional label. Existing IDs come from run folders. Reuse the exact spelling. If two IDs differ only in case, move the two sets of run folders to separate archives before producing either sheet. |
| Status | Each setup counts complete tests. The latest attempt shows ✓ complete, ○ not run, △ needs review, ✕ failed or ■ stopped. Hover for the date and folder. Review indicates an uncorrected measurement or a changed rig. |
| Readiness | The form lists the preceding rig check, calibration and measured Kt where applicable. These warnings leave Start available. |
| Test | The rig's setup, numbered in the order a new rig is commissioned, with a line on how to set the rig up; then that setup's tests, with one line on the chosen test's method and the paper it comes from. "?" opens the guide at the chosen test |
| Operator | The panel counts mass changes, lock angles or lead changes. Continue confirms the action. Esc still stops the test. |
| Settings | The test's settings, each with its limits beside its name; they scroll if there are more than fit. The source note identifies the initial value even after an edit |
| Run | The simulation speed, Start, Continue and STOP. The top bar groups the bench, motor, unit, run folders and datasheet |
| Live readings | The motor drive's latest current, speed, bus voltage, temperature and shaft angle. The angle is shown within its turn, 0 to 360°, and the tile's name gives the turn, such as "Angle, turn 52", as a multi-turn encoder reports it. "Signals…" opens the Signals view |
| Each trial | One point for each trial as it finishes; for the loop tests, the gain at each frequency, on a log scale. The rig checks list each measurement, band and verdict as it arrives and on review. Only the resonance test greys this box |
| Time plot | The reading that changes in this test, against time: drive current for the torque-constant test, the efficiency map, the cradle resonance and the current-loop step, motor temperature for the thermal, phase and calibration tests, and shaft speed for the others |
| Status bar | Ready, Running, the result, or why the test stopped; the progress bar shows how far the test is, in trials, minutes or points (a step or a frequency), and the time left |

## Run a test

1. Choose the rig's setup, then the test, in the Test box. The settings change to that test's own. Press "?" to read the test's purpose, procedure, rig signals and references.
2. Change any settings. Each one is limited to the range beside its name, and the defaults follow the test's method.
3. Choose the simulation speed. 1x runs in real time, like the rig will. 10x and "As fast as possible" give the same results sooner, because the simulator's clock only counts steps.
4. Press Start. The settings are locked until the test ends.
5. Watch the readings, the plots and the progress bar. When the test ends, the status bar shows the result, such as `Kt = 0.95109 ± 0.00080 N·m/A (95%), R² = 1.00000; over 3 rotor angles, ripple 2.021 ± 0.084% of Kt` from the simulator. Results are rounded as on the datasheet: the interval to two significant digits and the value to match. `± < 0.000005` means the trials agreed to better than the last digit shown, which happens only on the simulator.
   After a run ends or stops, the heading changes to "Last readings". A new run shows dashes until the first reading. Selecting another test clears the result, messages and progress and resets the plot scales. Frequency plots start at the selected limits and label 1, 2 and 5 in each decade.
6. Press "Open last run" to see everything the run saved.

Some tests need a change at the rig, such as hanging masses for the cradle calibration or shorting the motor's phases for the drag test. The numbered operator panel above Continue explains the next action. The remaining-time estimate excludes the wait. Make the change, then press Continue. STOP works while the test waits. On the simulated bench, the simulator makes the change when Continue is pressed.

If a setting is refused, the status bar says why in red, and nothing starts.

## Stop a test

Press STOP, or Esc while the window is active, at any time. STOP disables every drive at once, then the test ends at its next wait. Closing an active window asks whether to keep running or stop and close. Keep running is the default. STOP and Esc remain available. An idle window closes immediately. The run folder keeps every trial finished before the stop, and `run.json` records why the run stopped.

The safety layer stops a test the same way if a command or a reading crosses a limit. The status bar then shows the reason, such as `Stopped: speed 2.13 rad/s is above 2 rad/s`. A stopped run stays stopped: start a new run to try again.

### Safety limits

These are the BotWheel's limits, from its motor file (see [Another motor](#another-motor)). A test may only tighten them: the torque-constant test caps the speed at 2 rad/s, so a rotor that is not locked stops the test at once.

| Limit | Value | Why |
| --- | --- | --- |
| Current command | 15 A | The BotWheel's peak current |
| Current above 5 A | 600 A²s of I²t, which allows 15 A for 3 s | The BotWheel's 5 A continuous and 15 A peak ratings |
| Motor temperature | 100 °C | 25 K below the 125 °C winding limit Lee et al. (2019) assume |
| Speed | 30 rad/s (286 rpm) | Below the speed where the back-EMF reaches the bus voltage |
| Bus voltage | 32 to 40 V | Around the 36 V supply, below where the brake resistor saturates |
| Time between drive calls | 0.5 s | Like the ODrive's own watchdog |

A missing reading also stops the test. Decision 006 gives the evidence for each limit.

## The guide

"?" beside the Test drop-down opens the guide beside the window, at the chosen test (decisions 033 and 034). Ctrl+F searches within the page. Enter or F3 advances through the matches. Shift+F3 goes back. The arrows work in either direction. Drag the divider to change the reading width. Its list on the left holds three general pages, About motorbench, Rig-day workflow and Signals view, followed by each setup with its tests under it. Each test's page has the same parts: Purpose, which states what the test reveals about the motor; Procedure; Rig setup and signals, which lists what the test sends and reads on the rig; Simulated result, with the run's plot from the simulated BotWheel; and References. Constants appear with their subscripts, such as K<sub>t</sub>. Each source and decision is a link that opens in the web browser, at its DOI or on GitHub. The pages are [`src/motorbench/guide.md`](../src/motorbench/guide.md), which GitHub shows as well, and `scripts/guide_figures.py` copies the figures from a set of runs.

The guide and Signals open beside the main window or in a narrower space on the right, leaving Start, Continue and STOP visible. Esc remains available to stop the run.

## The Signals view

"Signals…" in the Live readings box opens a diagram of the rig (decision 034). The computer appears on the left and each board on the right, joined by the link that reaches it: the ODrive S1 over CAN, the absorber's drive over a link still to be chosen (audit F34), the hub that reads the load cells, the shaft encoder and the interlocks over USB serial, the Analog Discovery 3 over USB, and the operator through the operator panel and Continue. The Latest values tab gives the full text and counts, including entries abbreviated in Connections. Each board lists its devices with the last command sent to each, the last reading it returned, and the number of each since Start.

Two arrows on each link show the traffic: commands to the board above, readings from it below. An arrow is highlighted for one second after a message passes along it, and a board that the last test did not use is drawn dashed. The calls are recorded below the safety layer, so they are what reaches each device. The simulator serves them now; on the rig, each board's adapter carries the same calls over its link. Commands and readings are in the live readings' units.

## The tests

Each test follows a published method. Its defaults come from that method or from the test's decision record.

The Setup drop-down lists five setups, in the order a new rig is commissioned (decision 026), and the Test drop-down that setup's tests (decision 033). Run from the top, the rig changes as little as possible, and every test that uses the cradle's calibration comes after it:

| Setup | How the rig is set up | Tests |
| --- | --- | --- |
| Check and calibrate | Rotor locked for the check and the resonance, shaft free for the calibration | Rig check, locked; Cradle calibration; Cradle resonance |
| Rotor locked | The rotor pinned to the frame | Torque constant; Phase resistance and inductance; Current-loop step; Thermal model, last because it leaves the motor hot |
| Shaft free | Nothing on the motor's shaft | Speed loop; Position loop; Inertia and friction |
| Absorber turning the motor | The absorber coupled; the motor's drive off | Rig check, driven; Back-EMF constant; Cogging torque; Drag with the phases shorted |
| Absorber loading the motor | The absorber coupled; both drives on | Speed loop under load; Position loop under load; Disturbance rejection; Efficiency map and envelope |

The sections below follow the datasheet's order, the motor's constants first.

### Torque constant

The rotor is locked to the torque sensor, and the drive holds currents from −5 A to +5 A in 1 A steps, in random order. The slope of torque against current is the torque constant at that rotor angle, with its 95% interval. Method: Lee et al. (2019), Sec. II-B-1.

The torque constant varies a little with the rotor's angle: the back-EMF's 5th and 7th harmonics make a torque ripple at six times the electrical angle. So the test runs at three lock angles, 20° electrical apart, which is 1.33° of shaft angle for the BotWheel's 15 pole pairs. Between angles the drive turns off and the operator panel asks the operator to unlock the rotor, turn it by the angle given, lock it again and press Continue. The turn need not be exact, because the analysis uses the angle the drive measures, which the Angle reading shows once Continue is pressed. If the rotor is more than a third of a step from the angle, the operator panel asks again. A constant plus a cosine and a sine of six times the measured electrical angle are fitted through the three slopes. The constant is Kt, with its interval from the three slopes', and the cosine and sine's amplitude is the torque ripple, as a percentage of Kt. One lock angle reproduces Lee et al.'s protocol. Decision 027. It takes about 25 minutes with the defaults, plus the two steps.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Trials at each current | 1 to 20 | 5 | How many times each current is held |
| Settling time | 0 to 5 s | 1 s | Time discarded at the start of each trial |
| Recording time | 0.2 to 60 s | 7 s | Time averaged in each trial. Settling, recording and discarded time together must fit the cradle history (60 s on the simulator). |
| Discarded time at the end | 0 to 5 s | 1 s | Time discarded at the end of each trial |
| Trial order seed | 0 to 999999 | 0 | Sets the random trial order, so the same order can be run again |
| Lock angles | 1 to 6 | 3 | Rotor angles, spread evenly over 60° electrical; three cancel the ripple's 6th and 12th harmonics |
| Pole pairs | 1 to 50 | 15 | The motor's, to turn electrical degrees into the shaft's |
| Angle resolution | 0 to 2 deg | 0.1125 deg | One count of the drive's angle reading: 360° over its encoder's counts a revolution. The true angle is within half a count of the reading, and that uncertainty goes into Kt's interval; 0 leaves it out |

### Phase resistance and inductance

The rotor is locked, and the drive measures the motor's phases itself, as ODrive's motor calibration does: a DC current for the resistance, then a square wave for the inductance. The current makes no torque. The winding warms a little each time, so its temperature is read straight after, and the resistance is corrected to 25 °C with copper's 0.0039 /K. Both are phase to neutral, as ODrive publishes them. When the torque constant has been tested too, the datasheet adds the motor constant Km. Method: ODrive's motor calibration; values as in Lee et al. (2019), Table I. It takes about 15 seconds with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Calibration current | 0.1 to 200 A | 2.5 A | The drive's measuring current: half the motor's continuous current, as ODrive advises. A run above the continuous current is refused before it starts. |
| Trials | 2 to 20 | 5 | Number of measurements |

On the rig, set the drive's `resistance_calib_max_voltage` a little above 1.5 × the calibration current × the phase resistance, and below half the bus voltage (ODrive, motor calibration parameters).

### Back-EMF constant

The absorber spins the motor with its phases open, from 25 to 200 rpm in 25 rpm steps, both ways. The back-EMF constant is the slope of the line-to-line voltage's fundamental against speed, and Kt and Kv follow from it. The distortion (THD) counts the harmonics up to the 40th, or up to the last one below half the sample rate: the 9th at 200 rpm with the simulator's 1 kHz samples. Faster trials count fewer, so the THD averages the trials that count the fewest, and the datasheet names how far they count. Method: the no-load test described by Bojoi and Armando, with conventions from Lee et al. (2023). It takes about 5 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Trials at each speed | 1 to 10 | 3 | How many times each speed is run, each way |
| Settling time | 0.5 to 10 s | 2 s | Time at each speed before recording |
| Recording time | 0.5 to 30 s | 3 s | Time recorded at each speed |
| Pole pairs | 1 to 50 | 15 | The motor's, to find the electrical frequency the back-EMF's fundamental and harmonics are at |
| Trial order seed | 0 to 999999 | 0 | Sets the random trial order, so the same order can be run again |

### Cogging torque

The absorber turns the motor slowly with its phases open, one revolution each way. The shaft encoder gives the angle of every torque sample. The average of the two directions is the cogging torque, and half their difference is the drag. At this speed the cogging also ripples the shaft's speed, so the test records that ripple too; the datasheet uses it to add back the viscous drag it puts on the reading, 0.9% on the simulated BotWheel (decision 008). Methods: Leitner et al. (2020) for the two directions, and IEEE Std 1812 as described by Taran et al. (2019) for the peak-to-peak value. It takes about 6 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Speed | 0.5 to 5 rpm | 1 rpm | Shaft speed, the same both ways |
| Revolutions each way | 1 to 5 | 1 | Whole revolutions recorded in each pass |
| Trials | 2 to 10 | 3 | Trials, each a forward and then a reverse pass |
| Settling time | 0.5 to 10 s | 2 s | Time at speed before recording |
| Cradle bandwidth | 1 to 100 Hz | 10 Hz | The highest frequency the torque cradle follows faithfully: set it to the cradle resonance test's flat band. Cogging orders above it at the test speed are left out, and the status bar says if a larger one was found. |

### Drag with the phases shorted

The absorber is coupled to the motor, whose drive stays off, and turns it at each speed, both ways: first with the phases open, then shorted. When the operator panel asks, disconnect the motor's three phase leads from its drive and join them together, then press Continue; at the end, separate them and connect the drive again. The absorber is stopped and off during the change. Shorted, the back-EMF drives a current through the winding that brakes the rotor. The shorted drag less the open drag is fitted with that current's torque. At low speed it is the motor constant squared times the speed, so the test gives Km a second way, from the cradle alone, and the electrical time constant L/R from how the drag bends. The datasheet sets this Km beside the one from Kt and R. Methods: Lee et al. (2023), Sec. II-D; Roboteq; decision 021. It takes about 4 minutes with the defaults, plus the two steps.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Lowest speed | 1 to 60 rpm | 5 rpm | First speed, held both ways |
| Highest speed | 5 to 60 rpm | 50 rpm | Last speed. The BotWheel allows 50 rpm with a 10% overshoot allowance. |
| Speed step | 1 to 30 rpm | 5 rpm | Between speeds |
| Settling time | 0.2 to 10 s | 1 s | Time at each speed before recording |
| Recording time | 0.2 to 10 s | 1 s | Time averaged at each speed |
| Rest after each point | 0 to 60 s | 6 s | Time at rest after each shorted point, so the absorber's I²t and the winding recover |
| Pole pairs | 1 to 50 | 15 | The motor's, to turn speed into electrical speed |

The safety layer cannot measure the shorted current: it flows in the short, not the drive. The test caps the absorber's speed from the motor's continuous current, phase resistance and back-EMF constant instead (55 rpm for the BotWheel, using the winding resistance at the minimum of 5 °C). If the test stops while the phases are shorted, separate them and connect the drive again before the next test.

### Thermal model

The rotor is locked, and the drive holds a constant current until the winding has warmed, then switches it off while the motor cools. A two-node thermal model, winding and housing, is fitted to the drive's thermistor readings. It gives the two time constants, the thermal resistances, the continuous current (the current that holds the winding at the rated temperature in 25 °C air) and the 20 s peak current (the current that takes the winding from 25 °C to the rated temperature in 20 s, as Lee et al. report it). Method: Lee et al. (2019), Sec. II-C. It takes about 90 minutes with the defaults, so start with the motor at room temperature and use "As fast as possible" on the simulator.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Heating current | 0.1 to 200 A | 3.5 A | Current held while heating: 70% of the motor's continuous current, so I²t never builds up. A run above the continuous current is refused |
| Heating time | 5 to 240 min | 60 min | Longest heating time |
| Cooling time | 0 to 240 min | 30 min | Time with no current after heating |
| Highest temperature | 30 to 145 °C | 90 °C | Heating ends early if the winding reaches it: 10 K under the motor's temperature limit, 100 °C for the BotWheel, so heating ends before a trip |
| Phase resistance at 25 °C | 0.01 to 10 Ω | 0.8 Ω | Phase to neutral: the motor's published value, or the drive's own measurement. Only the thermal resistances depend on it, not the continuous current. |
| Rated winding temperature | 40 to 155 °C | 100 °C | The winding temperature the continuous current is for |

### Speed loop

Nothing is attached to the shaft. Each trial starts at rest, steps the speed and holds it, then drives a sine about a set speed at each test frequency in turn, from the lowest: two periods to settle, then five that are fitted. The drive is commanded and read every 1 ms. The step gives the rise time (10% to 90%), the overshoot, the 2% settling time, the steady-state error and Torres et al.'s Dynamic Stability Score. The sines give the closed loop's Bode plot and −3 dB bandwidth, and, from the open loop, its Nyquist plot and stability margins. The bandwidth is read from a cubic spline through the gain in dB against log frequency, since straight lines between the 20 frequencies read it up to 1% low. A margin the loop does not reach within the frequencies tested is left out. With friction, the results depend on the sine's amplitude and the step's size, so the datasheet names them with each row, as "±50 rpm sines"; the loaded tests name the load too. Methods: Torres et al. (2026), Sec. 4.1, tests NL-1 and NL-2, and Lee et al. (2019), Sec. II-D. It takes about 5 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Step | 10 to 190 rpm | 100 rpm | Speed stepped to from rest |
| Step hold | 1 to 20 s | 3 s | How long the step is held; its last 20% is taken as steady |
| Sine centre | 20 to 180 rpm | 100 rpm | Speed the sine is centred on |
| Sine amplitude | 5 to 90 rpm | 50 rpm | The sine's amplitude. The sine must stay between 10 and 190 rpm, so friction keeps one sign and the loop stays linear. |
| Lowest frequency | 0.1 to 10 Hz | 0.5 Hz | First test frequency |
| Highest frequency | 1 to 100 Hz | 100 Hz | Last test frequency; 100 Hz leaves ten readings a period |
| Frequencies | 5 to 50 | 20 | Number of test frequencies, spaced evenly on a log scale |
| Trials | 2 to 10 | 5 | Number of trials, each a step and a sweep |
| Delay outside the loop | 0 to 20 ms | 0 ms | The command's latency and the reading's filtering, outside the loop; taken out of the response before the margins, since it would lower the phase margin. 0 on the simulator; measured on the rig |

### Position loop

Nothing is attached to the shaft. Each trial holds the shaft where it is, steps the angle and holds it, then drives a sine about the new angle at each test frequency in turn, as the speed-loop test does. It gives the same results for the position loop. Methods: Torres et al. (2026), Sec. 4.1, tests NL-3 and NL-4, and Lee et al. (2019), Sec. II-D. It takes about 6 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Step | 1 to 720 deg | 180 deg | Angle stepped through; Torres et al. and Lee et al. step 180° |
| Step hold | 1 to 20 s | 3 s | How long the step is held; its last 20% is taken as steady |
| Sine amplitude | 0.5 to 45 deg | 5 deg | The sine's amplitude. Following it at the highest frequency must take no more than 20 rad/s, the drive's speed limit for the position loop. |
| Lowest frequency | 0.1 to 10 Hz | 0.5 Hz | First test frequency |
| Highest frequency | 1 to 100 Hz | 30 Hz | Last test frequency |
| Frequencies | 5 to 50 | 20 | Number of test frequencies, spaced evenly on a log scale |
| Trials | 2 to 10 | 5 | Number of trials, each a step and a sweep |
| Delay outside the loop | 0 to 20 ms | 0 ms | The command's latency and the reading's filtering, outside the loop; taken out of the response before the margins, since it would lower the phase margin. 0 on the simulator; measured on the rig |

Friction matters more in a small sine, so the bandwidth depends on the amplitude, as Lee et al. found. To compare two motors, use the same amplitude.

### Inertia and friction

Nothing is attached to the shaft. The speed loop holds 25 to 200 rpm in 25 rpm steps, both ways, in random order, and the motor's torque at each speed, Kt times its current, is all friction. A line through those torques gives the Coulomb friction (its step at zero speed) and the viscous friction (its slope). Then the speed loop drives a sine of 100 ± 50 rpm at 10 frequencies from 1 to 20 Hz. The part of torque over speed that leads by 90° gives the rotor's inertia. Method: Lee et al. (2019), Sec. II-B-2 and III-B-2. It takes about 6 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Torque constant | 0.001 to 10 N·m/A | 0.951 N·m/A | Turns current into torque. It starts at the latest torque-constant run's Kt on this bench and motor, or the motor file's. The results scale with it, and the datasheet names it. |
| Trials | 2 to 10 | 3 | How many times each speed is held, and how many times the sines are swept |
| Trial order seed | 0 to 999999 | 0 | Sets the random order of the speeds, so the same order can be run again |

### Speed loop under load

The absorber is coupled to the motor, as for the back-EMF test, and holds a torque against it. Each trial starts at rest, steps the speed and holds it, then the load comes on and the step is held again. The speed's dip and the time until it stays within 5% of the command show how the loop recovers. The speed-loop test's sines, 100 ± 50 rpm, then run under the load. The results are the speed-loop test's, under load, with the dip and the recovery time. Methods: Torres et al. (2026), Sec. 4.3, tests DL-1 and DL-2. It takes about 10 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Step | 10 to 190 rpm | 100 rpm | Speed stepped to from rest |
| Step hold | 1 to 20 s | 5 s | How long the step is held before the load comes on |
| Load torque | 0.1 to 50 N·m | 2 N·m | Torque the absorber holds against the motor; each run caps it at the rig file's `[absorber] max_load_nm` (2.39 N·m on the simulated bench) |
| Load hold | 5 to 120 s | 60 s | How long the step is held with the load on |
| Lowest frequency | 0.1 to 10 Hz | 0.5 Hz | First test frequency |
| Highest frequency | 1 to 100 Hz | 100 Hz | Last test frequency |
| Frequencies | 5 to 50 | 20 | Number of test frequencies, spaced evenly on a log scale |
| Trials | 2 to 10 | 5 | Number of trials |
| Delay outside the loop | 0 to 20 ms | 0 ms | The command's latency and the reading's filtering, outside the loop; taken out of the response before the margins, since it would lower the phase margin. 0 on the simulator; measured on the rig |

### Position loop under load

The absorber is coupled to the motor and holds a torque against the step. Each trial holds the shaft where it is for 2 s, with the load coming on after 0.5 s, then steps the angle and holds it. The position-loop test's sines then run under the load. The results are the position-loop test's, under load. Methods: Torres et al. (2026), Sec. 4.3, tests DL-5 and DL-3. It takes about 6 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Step | 1 to 720 deg | 180 deg | Angle stepped through, against the load |
| Step hold | 1 to 20 s | 2 s | How long the step is held |
| Load torque | 0.1 to 50 N·m | 2 N·m | Torque the absorber holds against the step; each run caps it at the rig file's `[absorber] max_load_nm` (2.39 N·m on the simulated bench) |
| Sine amplitude | 0.5 to 45 deg | 5 deg | The sine's amplitude, limited as in the position-loop test |
| Lowest frequency | 0.1 to 10 Hz | 0.5 Hz | First test frequency |
| Highest frequency | 1 to 100 Hz | 30 Hz | Last test frequency |
| Frequencies | 5 to 50 | 20 | Number of test frequencies, spaced evenly on a log scale |
| Trials | 2 to 10 | 5 | Number of trials |
| Delay outside the loop | 0 to 20 ms | 0 ms | The command's latency and the reading's filtering, outside the loop; taken out of the response before the margins, since it would lower the phase margin. 0 on the simulator; measured on the rig |

The load is the absorber's current times its torque constant from the rig file's `[absorber] kt_nm_a` (0.0912 N·m/A on the simulated bench, from its datasheet). Torres et al. load an actuator with its nominal torque, about 4.76 N·m for the BotWheel, which is more than the simulated absorber can hold for long.

### Disturbance rejection

The absorber is coupled to the motor and adds a sine torque while the motor's position loop holds the shaft where it is. Each trial rests for 1 s, then the torque follows a sine at each test frequency in turn, from the lowest: two periods to settle, then five that are fitted. The torque over the angle it moves the shaft is the dynamic stiffness: the lower it is, the more the torque moves the shaft. The test reports the lowest stiffness and its frequency, and Torres et al.'s Vibration Rejection Index (VRI), the range of the angle over the whole sweep. The angle is the speed's sine over its frequency, because the encoder's counts are too coarse at high frequencies. Methods: Torres et al. (2026), Sec. 4.3, test DL-4, and Sec. 5.1.5; Ellis and Lorenz (1999), Sec. V-F. It takes about 2 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Disturbance amplitude | 0.05 to 50 N·m | 0.5 N·m | The sine torque's amplitude; each run caps it at the rig file's `[absorber] max_load_nm` (2.39 N·m on the simulated bench). Torres et al. use 10% of the nominal torque, about 0.48 N·m for the BotWheel. |
| Lowest frequency | 0.1 to 10 Hz | 1 Hz | First test frequency |
| Highest frequency | 1 to 100 Hz | 100 Hz | Last test frequency. Readings every 1 ms give ten a period at 100 Hz. |
| Frequencies | 5 to 50 | 20 | Number of test frequencies, spaced evenly on a log scale |
| Trials | 2 to 10 | 3 | Number of trials, each a sweep |

The VRI grows with the torque, so compare runs made with the same amplitude.

### Efficiency map and envelope

The absorber is coupled to the motor and holds each speed in turn, from the lowest, while the motor's drive ramps its current to each level, from the lowest, at 10 A/s. Each point settles, is recorded, and ramps back to zero for a rest. The output power is the cradle's torque times the speed, and the input power is the bus voltage times the bus current, so the efficiency is the motor's and the drive's together. Where the drive's voltage cannot push the current asked for, the current it reaches is the envelope. The nominal speed is where that current falls to the motor's continuous current, and the datasheet gives it with the torque there and the peak efficiency. Above the nominal speed the envelope depends on the bus, so a map holds for one bus voltage: the test records the mean over its points, and the headline, the plot and each datasheet row name it, as "at 36.0 V" (decision 028). Run the map on the bus the motor runs from in use. The plot shows the map, its envelope and the nominal point. Methods: Hsieh et al. (2023), Sec. 2.2 and Eqs. 2–3; Lee et al. (2019), Sec. II-A; the nominal point is maxon's rated working point. It takes about 8 minutes with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Lowest speed | 5 to 250 rpm | 20 rpm | First speed held |
| Highest speed | 5 to 260 rpm | 240 rpm | Last speed held. Keep it below the no-load speed, 244 rpm on a 36 V bus, or the motor can only brake there. |
| Speed step | 5 to 100 rpm | 20 rpm | Between speeds |
| Current step | 0.1 to 5 A | 1 A | Between currents, from one step up |
| Top current | 0.5 to 15 A | 6 A | The largest current asked for. The absorber must hold its torque: 6 A is 5.7 N·m, under its 7.17 N·m peak. |
| Continuous current | 0.1 to 200 A | 5 A | The motor's continuous current, which sets the nominal point; ODrive publishes 5 A for the BotWheel |
| Settling time | 0.1 to 10 s | 0.5 s | Time at each current before recording |
| Recording time | 0.2 to 10 s | 1 s | Time averaged for each point |
| Rest between points | 0 to 60 s | 4 s | Time at zero current after each point, so the absorber's I²t and the winding recover |

Below the speed where the top current meets the voltage limit, the envelope is the test's top current, not the motor's: the absorber cannot hold the BotWheel's 14 N·m peak.

### Cradle calibration

Nothing is attached to the shaft, and both drives stay off. Fix the calibration arm to the cradle, and hang the masses where the operator panel asks, pressing Continue after each. The test hangs the top mass and takes it off three times, then runs two series on each side of the arm: up in equal steps to the top mass, and back down. It reads the cradle after each step settles. The sensitivity is the slope of the cradle's zeroed readings against the masses' torque. The zero error, repeatability, reversibility and fit error then give the calibration's expanded uncertainty W, as DIN 51309 combines them, with the masses' own tolerances. The cradle should be at a steady temperature: the summary gives the range the motor's thermistor read, and EURAMET asks for ±1 °C. Method: EURAMET cg-14 and DIN 51309. It takes about 15 minutes with the defaults, not counting the time to hang the masses.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Arm length | 50 to 500 mm | 150 mm | From the motor's axis to where the masses hang |
| Top mass | 0.1 to 20 kg | 5 kg | The most hung at once; 5 kg at 150 mm is 7.4 N·m |
| Steps | 2 to 10 | 5 | Equal steps up to the top mass; EURAMET asks for 5 or more |
| Preloads | 0 to 5 | 3 | Times the top mass is hung and taken off first; EURAMET asks for 3 |
| Settling time | 1 to 60 s | 10 s | Time after each change before reading |
| Recording time | 1 to 30 s | 5 s | Time averaged for each reading |
| Local gravity | 9.7 to 9.9 m/s² | 9.81 m/s² | Gravity where the rig is |
| Mass tolerance | 0 to 1 % | 0.005 % | The masses' tolerance, such as OIML class M1's |
| Arm tolerance | 0 to 5 mm | 0.1 mm | How far the arm's length may be off |

Once a calibration has completed, the six cradle-measuring tests — the torque-constant, cogging, shorted-drag, efficiency-map, cradle-resonance and current-step tests — read the cradle through it, dividing each reading by the sensitivity for its sign. A calibration applies to later runs on the same cradle setup, the arm and load cells the rig file names, whatever motor is in it, until it is older than the rig file's `recalibrate_days` (decision 031). Run those six tests again after calibrating, and calibrate again whenever the arm or the load cells change, updating the rig file so a calibration on another setup no longer applies. `run.json` names the calibration a run used, and the datasheet adds its W to the torque results' intervals (decision 019). W was found from the lowest step to the top, 1.5 to 7.4 N·m with the defaults; cogging's much smaller torques lie below that range.

### Cradle resonance

The rotor is locked, and the drive follows a random current, white noise filtered to a band, while the cradle reads the torque it makes. The cradle's response is the cross-spectrum of current and torque over the current's spectrum, kept where their coherence is at least 0.85. It is fitted as a mass on a spring: a gain, which is Kt at low frequency, a natural frequency and a damping ratio. The cradle is flat while the fitted gain stays within 5% of the low-frequency gain, about a fifth of the natural frequency for a lightly damped cradle. Set the cogging test's cradle bandwidth to that flat band. If no resonance shows within the band, the cradle is flat at least that far. Methods: Lee et al. (2019), Sec. II-B-2; Bendat and Piersol (2010), Ch. 6; decision 022. It takes about a minute with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| RMS current | 0.1 to 3 A | 1 A | The random current's size |
| Band | 10 to 450 Hz | 200 Hz | The white noise is filtered to it, so the response is found up to it |
| Recording time | 10 to 600 s | 60 s | Longer averages more, for a smoother response |
| Random seed | 0 to 999999 | 0 | Picks the random current, so a run can be repeated |

### Current-loop step

The rotor is locked, and a fast current probe is clamped on one of the motor's phase leads. The drive steps its current from zero to each level and holds it, as Torres et al.'s LR-1 steps the torque to the peak, with steps between. The drive reports its current only every few milliseconds, so the probe times the rise, the overshoot and the settling. For a first-order loop, as ODrive tunes its current loop, the bandwidth is 0.35 over the rise time; the datasheet gives it from the smallest step. The cradle's torque over the current checks the torque, at each level and as each level's ratio to the smallest: a ratio below one shows the iron saturating, and the ratio cancels the torque ripple at the lock angle (decision 027). A probe's phase carries less of the current at some rotor angles: if it carries less than 30%, the test stops and asks for the rotor to be locked a few degrees further on. Methods: Torres et al. (2026), Sec. 4.2; Åström and Murray (2008), Sec. 5.3; decision 023. It takes about 35 seconds with the defaults.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Top current | 0.2 to 200 A | 15 A | The largest step: the motor's peak current, 15 A for the BotWheel |
| Steps | 1 to 5 | 3 | Levels in equal parts up to the top |
| Hold | 0.05 to 1 s | 0.25 s | Time each level is held, Torres et al.'s 0.25 s |
| Rest | 0.5 to 10 s | 2 s | Time at zero current before each step |
| Trials | 2 to 20 | 5 | Times each level is stepped |

On the rig, larger steps may rise more slowly: the drive's voltage limits how fast the current can change.

### Rig check, locked

Run this first on a new or rebuilt rig, with the rotor locked (decision 025). It times the clock, checks that the drive's reading and the cradle's samples carry the run's clock, checks that the motor's drive reports a plausible idle temperature (5 to 50 °C) and that the cradle samples at 1 kHz, and checks that the cradle reads zero after taring. Then the drive holds a current one way and then the other: the drive's current must follow the command within 5%, and the cradle's torque over the current must be the expected torque constant, with the same sign, within the tolerance. A reversed cradle, a wrong arm length, disabled temperature frames, or a current read as rms instead of peak fails it. The status bar says how many checks failed and which; the plot lists every check. It takes about 10 seconds.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Current each way | 0.2 to 5 A | 1 A | Current held forward, then backward |
| Expected torque constant | 0.001 to 10 N·m/A | 0.951 N·m/A | The motor's published Kt, which the cradle should read per amp |
| Torque tolerance | 5 to 40 % | 30 % | How far the cradle may read from it |
| Settling time | 0.2 to 10 s | 1 s | Time after each command before recording |
| Recording time | 0.2 to 10 s | 1 s | Recording time for each block |

### Rig check, driven

Run this with the absorber coupled, after the locked check (decision 025). The motor's drive stays off. The absorber turns the shaft slowly forward; its speed must follow its command within 5%, and the motor's drive and the shaft encoder must give the same speed, with the same sign, within 5%. The voltage's amplitude must be the expected back-EMF constant times the speed, within the tolerance, which catches a probe ratio set wrong. The encoder must sample at 1 kHz on the run's clock, and the voltage probe must meet the configured minimum voltage sample rate (900 Hz on the 1 kHz simulator; set to 3600 Hz on hardware for a 4 kHz back-EMF probe). It takes about 10 seconds.

| Setting | Range | Default | What it does |
| --- | --- | --- | --- |
| Speed | 5 to 60 rpm | 30 rpm | Speed the absorber turns the shaft at |
| Expected back-EMF constant | 0.001 to 10 V·s/rad | 1.0976 V·s/rad | Line-to-line, from the motor's published Kv: 60 / (2π Kv) |
| Voltage tolerance | 5 to 40 % | 30 % | How far the voltage may be from it |
| Settling time | 0.5 to 10 s | 2 s | Time at speed before recording |
| Recording time | 0.5 to 10 s | 2 s | Recording time |
| Minimum voltage sample rate | 500 to 50000 Hz | 900 Hz | Slowest voltage sample rate accepted; set to 3600 Hz on hardware for a 4 kHz back-EMF probe (audit F3 and F86) |

If a check fails, fix the rig before running the tests: the message names what was measured and what was expected.

## Results

Each run is saved in its own folder in `runs/`, named by its start time and test, such as `runs/2026-12-03_101500_torque_constant/`. Files are written as the data arrives, so a crash keeps every finished trial.

| File | What it holds |
| --- | --- |
| `run.json` | Its format, the test, its settings, the rig and the rig file, the motor file, the package versions, the safety limits, the motorbench version and git commit, the start and end times, and how the run ended. For the torque-constant, cogging, shorted-drag, efficiency-map, cradle-resonance and current-step tests, also the cradle calibration their readings were corrected by, or null if there was none. Its `timing` says how many ticks the test's periodic loops took and how late they woke: the maximum and the 99.99th percentile in ms, and how many were later than their own period. On the simulator none is late (decision 029). |
| `trials.csv` | One row for each trial, or for each frequency of each trial in the loop tests |
| `drive_states.csv` | Every reading of the motor's drive: time, current, speed, angle, bus voltage, temperature and bus current (positive while the drive draws power). The loop tests read every 1 ms, so theirs holds about 30 MB, and the speed loop under load about 60 MB. |
| `absorber_states.csv` | Every reading of the absorber's drive, with the same columns, in the tests that couple it to the motor. In the loaded and disturbance tests its current is the load, so the file is about as large as `drive_states.csv`. |
| `torque_samples.csv` | Every torque sample, corrected by the cradle's calibration in the torque-constant, cogging, shorted-drag, efficiency-map, cradle-resonance and current-step tests |
| `voltage_samples.csv` | Every voltage sample (back-EMF test and driven rig check) |
| `current_samples.csv` | Every sample from the fast current probe on a phase lead (current-loop step) |
| `angle_samples.csv` | Every shaft-encoder sample (cogging test and driven rig check) |
| `summary.json` | The results, such as Kt, its 95% interval and R² |
| `plot.png` | The result plot |

The CSV files open in Python, Excel or MATLAB, so any run can be analyzed again later. [Run folders](run-folders.md) lists every column and every key of `summary.json`, with its unit.

## The datasheet

Press "Make datasheet" to open a self-contained HTML report beside the Markdown file. The report selects completed tests on the current motor file, unit and bench. With a selected rig file, its digest must also match. A rig can support several test configurations, so a locked test and a driven test on the same equipment can supply a cross-check. The window omits unmeasured quantities. Each figure uses the saved plot and names its run, setup and result. Expand Recorded settings for the inputs and Runs left out for exclusions. The browser can print the report.

The command line retains the Markdown sheet with its published comparison values, including the unmeasured reference table. Run

```
uv run motorbench-datasheet
```

Use `--unit BW-01` with either motorbench-datasheet or scripts/run_every_test.py. The sheet takes the latest completed run per test for that unit, motor file and bench type and lists excluded attempts. The command uses the most recent matching bench. The output is `runs/datasheet-BW-01.md`. With no ID, legacy and unassigned runs use `runs/datasheet.md`. The latest matching measured Kt follows the same unit. Cradle calibration follows the rig. The sheet lists each measurement and any available 95% interval beside the manufacturer's published value and the percent difference. Two tests measure Kt, so the datasheet also checks them against each other with E_n, the difference over their combined intervals: they agree when E_n is between −1 and 1 (ISO 13528). When the position loop has been tested with and without load, a "Load robustness" section compares the two steps with Torres et al.'s Load Robustness Index (Sec. 5.1.4): the change in rise time over the free rise time, and the change in overshoot in percentage points. When the torque constant and the phases have both been measured, a "Motor constant" section gives Km, the torque over the square root of the copper loss (decision 017). The drag test gives Km too, and when both are there the section compares them with E_n (decision 021); if both runs used the same cradle calibration, E_n allows for the error they share (decision 009). When the cogging and the inertia and friction tests have both run, a "Cogging less the drag on its speed ripple" section adds back the viscous drag that the cogging's own speed ripple puts on the reading (decision 008). When the inertia and friction, the efficiency map and a loop test have run, a "Bandwidth against the ideal" section gives Torres et al.'s BWPI and UBUL: each loop's bandwidth, free and under load, over an ideal one from the inertia, the friction, the peak torque and the nominal speed (Sec. 5.1.1, Eqs. 2–5, 7 and 11; decision 020). A "Cradle correction" section gives the calibration each torque-constant, cogging, shorted-drag, efficiency-map, cradle-resonance and current-step run was corrected by, or says it had none; the intervals of their results include the calibration's W (decision 019). Decision 009 explains each choice.

## The rig file

A rig file says how the bench is set up, in TOML (decision 031): the cradle's arm and load cells, the supply's bus window, and the absorber with its safety limits. The simulated bench's is `src/motorbench/rig_files/simulated.toml`; give another with `--rig`:

```
uv run motorbench --rig my_rig.toml
```

| Entry | What it does |
| --- | --- |
| `positive` | Which way positive torque and speed turn the shaft, seen from its end: `"counterclockwise"` or `"clockwise"`. Set it on rig day, after the drive's calibration (`hardware-phase.md`); the simulated bench's file leaves it out |
| `[cradle] arm_mm`, `load_cells` | The setup a calibration belongs to: a calibration applies to runs on the same arm and cells, whatever motor is in the cradle. Name the cells' model and serial numbers |
| `[cradle] full_scale_nm` | The cells' full scale as a torque at that arm. A run stops when the cradle reads more than 90% of it |
| `[cradle] recalibrate_days` | How old a calibration may be and still apply |
| `[cradle] resolution_nm` | Optional digital quantization step of the cradle indicator in N·m (default 0.0). Floors calibration resolution and enters the datasheet's cogging amplitude interval as δ / √3 (audit F65 and F30) |
| `[supply] min_bus_v`, `max_bus_v` | The supply's bus window; a run holds the motor drive to the stricter of this and the motor file's bus window, while `[absorber.limits]` governs the absorber |
| `[safety] interlocks` | Whether the bench has the hub's E-stop, guard and shaft-lock switches. Each test then checks them before it starts (decision 032) |
| `[safety] reading_timeout_s` | How old a drive's newest reading, or the cradle's newest sample, may be before the run stops as silent; 0.1 s, the rig plan's heartbeat timeout |
| `[absorber] name`, `kt_nm_a`, `max_load_nm`, `[absorber.limits]` | The absorber's name, torque constant for peak phase current, rated continuous load torque and safety limits (audit F85) |

Every run's `run.json` names the rig file, with its hash, the cradle's arm and cells, and `positive` when the file gives it; the datasheet then says which way positive turns. Change the file whenever the arm or the load cells change: the next cradle test then asks for a new calibration.

## Another motor

A motor file holds a motor's published values and its safety limits, in TOML (decision 024), and what the tests start from (decision 030). The BotWheel's is `src/motorbench/motor_files/botwheel.toml`; give each limit a reason in a comment, as decision 006 does. For another unit of the same model, use Add unit. For a new model, use the arrow beside the motor name and choose New motor file. Enter the source and assumptions, required starting values and conventions, counts per revolution and limits. Confirm direct drive and a winding thermistor. Save under an unused name. The file is validated before saving. An unsupported model stays on disk and the current selection remains unchanged. Give the file with `--motor`:

```
uv run motorbench --motor my_motor.toml
uv run motorbench-datasheet --motor my_motor.toml
```

The file is checked before anything runs, and a mistake, such as a misspelt limit or a continuous current above the peak, is named with the file. The simulator models the BotWheel only, so the window takes another motor's file only once the rig is connected; a BotWheel file with other limits, such as a 44 to 49 V bus window for a 48 V supply, works on the simulator too. Each test's settings start from the motor file: its pole pairs, Kt, Kv, phase resistance, the drive encoder's counts, and currents and temperatures as shares of its limits, such as half the continuous current for the phase test. When a torque-constant run on this bench and motor has completed, the tests that turn current into torque start from its Kt instead. A run whose current or temperature is set above the motor's limit is refused before anything moves.

Kt, Kv, R and L each state their convention, and motorbench converts them to its own: Kt `per peak amp` or `per rms amp`, Kv `line-to-line peak` or `line-to-line rms`, R and L `phase to neutral` or `line to line`. The datasheet lists any value it converted. The `[motor]` table gives the drive encoder's `encoder_counts`, a `gear_ratio`, which must be 1 for now, and `thermistor`, which must be true, since the safety layer needs the winding's temperature. Pole pairs, Kt, Kv and the phase resistance are needed; if the maker does not publish one, estimate it and say so in its note.

## Messages

| Message | What to do |
| --- | --- |
| Setup unverified. | Run the indicated rig check and inspect any failed bands. |
| Calibration missing. Torque uncorrected. | Calibrate the current cradle before relying on torque. |
| No usable Kt. | Check the motor file value or measure the torque constant. |
| Defaults restored for … | Review settings outside the current limits. A conflicting combination resets the form. |
| A file differs or is unavailable. | Compare the archived TOML files with the active configuration. Earlier runs may lack both files. |
| Choose a run folder with readable settings. | Select the folder containing run.json. |
| The unit ID must start with a letter or digit. | Use up to 40 ASCII letters, digits, underscores or hyphens. Use a different ID for each motor. |
| An instruction ending `then press Continue.`, such as `Hang 2 kg in all on the positive arm, …` or `Unlock the rotor, turn it …` | Do it, then press Continue. STOP still works while the test waits. |
| `… must be from … to …` or `… must be a whole number.` | Change that setting in the form; each test's table above gives its range. |
| `… must be at most …, the motor's continuous current.`, `peak current.` or `temperature limit.` | The setting is above what the motor file allows. Lower it; a different motor needs its own motor file (`--motor`). |
| `2 of 11 rig checks failed:` and each failed check, in red | The run completed, but the rig does not match its files. Fix what each failed check names, then run the check again before any test. |
| `Stopped: STOP pressed` | Start a new run when ready. |
| A test is running. | Keep running returns to the test. Stop and close ends it. |
| Waiting for the test to stop. | The worker has not finished. The window stays open. |
| That file exists. | Save the new motor file under an unused name. |
| `Stopped: window closed` | The window was closed during a run. The run folder keeps what was read. |
| `Stopped:` and a limit, such as `temperature 100.20 °C is above 100 °C` | Find out why the limit was crossed before running again. `run.json` keeps the reason. A reason that starts with `absorber:` came from the absorber's drive. |
| `Release the E-stop before …`, `… requires the shaft lock. Insert the shaft lock.`, `… turns the shaft. Remove the shaft lock.` or `… Close the guard.` | Set the switch as it says, then start again. A locked test needs the lock in; a test that turns the shaft needs it out and the guard closed (decision 032). |
| `Stopped: drive silent …` or `Stopped: cradle silent …` | A drive or the hub stopped sending. Check its cable and power, and that its timestamps are on the run's clock. |
| `The rig file … says the bench has interlocks, but the rig gives none: connect the hub.` | Connect the hub, or use a rig file whose `[safety] interlocks` is false. |
| `The rig has an absorber but no limits for it: …` | Give the absorber's limits in the rig file's `[absorber.limits]` table. |
| `Stopped: cradle … N·m is above … N·m, 90% of its … N·m full scale` | The cradle neared its load cells' rating, and every drive is off. Move the cells to a longer arm, or use a smaller current, and say so in the rig file (decision 031). |
| `The run … is in format …, newer than this motorbench's …: update motorbench to read it.` | The folder was made by a newer motorbench. Update this one before making the datasheet from it. |
| `Stopped: error:` and a description | Something unexpected happened. The run folder keeps the data up to the error. |
| `Stopped: error: RuntimeError('The thermal model did not fit the readings: ...')` | Check that the motor started at room temperature and that the temperature readings are steady, then run the test again. |
| `Stopped: error: ValueError('No frequency fitted with R² of 0.85 or more: ...')` | The inertia test found no clean sine. Check that the shaft turns freely and the speed readings are steady. |
| `Stopped: error: ValueError('The drive returned a measurement that is not positive: ...')` | The phase test got a bad value from the drive. Check the motor's leads, then run it again. |
| `Stopped: error: ValueError('The voltage is sampled too slowly for its second harmonic: ...')` | Record the back-EMF at least four times faster than the electrical frequency, or run slower. |
| `A cradle sensitivity must be positive, ...` | The latest calibration reads torque backwards. Check the load cells' wiring and which arm the masses hang on, then calibrate again. |
| `Stopped: error: RuntimeError('The shaft turned ...; check the coupling.')` | The cogging test found the shaft falling behind the absorber. Check the coupling. |
| `There is no runs folder at runs: ...` or `There are no completed runs in runs: ...` | Complete at least one run before making the datasheet, or give the folder the runs are in. |
| `motor.toml:` and what is wrong with it | Correct the motor file; the message names the value. |
| `The simulator models the ODrive BotWheel only, ...` | Use the BotWheel's file on the simulator, or connect the rig. |
| `The latest runs are of the ..., but the published values are the ...'s.` | Make the datasheet with that motor's file: `--motor` and its file. |

## Without the window

A script can run a test and save it the same way, with the BotWheel's motor file, the simulated rig's file and the latest cradle calibration in its folder, `runs` unless another is given:

```
uv run python scripts/kt_demo.py
```

Another runs every test at its defaults on the simulator, as fast as the computer allows, then writes the datasheet. The tests run in the order of the window's setups, so the cradle calibration comes before every test that uses it, and running again into the same folder gives the same results. It takes a few minutes; `--only` and test names, such as `--only torque_constant back_emf`, run fewer:

```
uv run python scripts/run_every_test.py
```

## References

- Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. *IEEE/RSJ IROS*, 8018–8025.
- EURAMET (2007). Guidelines on the calibration of static torque measuring devices, cg-14 v.01.
- Weidinger, P., et al. (2023). Report describing the calibration of the 5 MN·m torque transfer standard (EMPIR 19ENG08 WindEFCY, deliverable D3). Sec. 2.3, Sec. 3.2.2 (DIN 51309).
- ODrive Robotics. Motor calibration parameters. https://docs.odriverobotics.com/v/latest/articles/motor-parameters.html
- Lee, U. H., Shepherd, T., Kim, S., De, A., Su, H., Gregg, R., Mooney, L., & Rouse, E. (2023). How to model brushless electric motors for the design of lightweight robotic systems. arXiv:2310.00080.
- Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. *Actuators*, 15(6), 301.
- Roboteq. Calculating the motor dynamic braking 3-phase short current.
- Bendat, J. S., & Piersol, A. G. (2010). *Random Data: Analysis and Measurement Procedures* (4th ed.). Wiley. Ch. 6.
- Hsieh, T.-H., Yeon, S. H., & Herr, H. (2023). Energy efficiency and performance evaluation of an exterior-rotor brushless DC motor and drive system across the full operating range. *Actuators*, 12(8), 318. Sec. 2.2, Eqs. 2–3.
- maxon motor (2009). *maxon DC motor and maxon EC motor: key information*. "Rated working point", p. 37.
- Ellis, G., & Lorenz, R. D. (1999). Comparison of motion control loops for industrial applications. *Conference Record of the 1999 IEEE Industry Applications Conference*, vol. 4, 2599–2605. Sec. V-F (dynamic stiffness).
- Åström, K. J., & Murray, R. M. (2008). *Feedback Systems: An Introduction for Scientists and Engineers*. Princeton University Press. Sec. 5.3 (step response), Sec. 9.3 (stability margins).
- Bojoi, R., & Armando, E. (n.d.). *Getting the back-EMF voltage constant of permanent magnet motors with just one lap wrist using GEN3i data recorder* [Technical article]. HBM.
- Leitner, S., Krenn, G., Gruebler, H., & Muetze, A. (2020). Rheometer-based cogging and hysteresis torque and iron loss determination of sub-fractional horsepower motors. *IEEE Transactions on Industry Applications*, 56(4), 3679–3690.
- Taran, N., Rallabandi, V., Ionel, D. M., Zhou, P., Thiele, M., & Heins, G. (2019). A systematic study on the effects of dimensional and materials tolerances on permanent magnet synchronous machines based on the IEEE Std 1812. *IEEE Transactions on Industry Applications*, 55(2), 1360–1371.
- ISO 13528:2015, *Statistical methods for use in proficiency testing by interlaboratory comparison*, §9.7.

The decision records in [decisions](decisions) give the full references and the reasons behind each choice.

---

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
