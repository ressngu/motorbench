# motorbench: test software for a brushless motor test bench

motorbench runs characterization tests on brushless motors, analyzes each by a published method, and reports estimates with 95% intervals where the data support them. It is my MECH 410G term project at UBC. Until the physical rig is built in January 2027, it runs on a simulated ODrive BotWheel, behind the same device interfaces that the rig's hardware will use.

**Version 1.3.1** runs 16 characterization tests and 2 rig checks, saves each run as a folder with its settings, raw data, results and plot, and builds a datasheet from the folders.

**Approval.** Jian approved the proposal and allowed me to proceed independently, on the condition that every change to the repository goes through a feature branch and a pull request.

## Goals

The proposal set three goals, each to follow published brushless motor and actuator characterization methods:

1. Common interfaces for motor drives and torque sensors, with a simulated motor so that everything runs without hardware.
2. Scripted tests for the torque constant, back-EMF, cogging and frequency response, each logged with its test conditions.
3. Analysis with FFTs and frequency-response estimates (Bode and Nyquist plots), reporting each parameter with its uncertainty.

The audit (COM-1) traces each goal to its code, decisions, tests and a sample run. Two papers motivate the testing protocol most:

1. Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. IEEE/RSJ IROS, 8018–8025.
2. Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. Actuators 15(6), 301. doi.org/10.3390/act15060301.

## The tests

The window lists the tests by the rig's setup, in the order a new rig is commissioned, so that the operator changes the rig as little as possible ([decision 026](docs/decisions/026-test-groups-in-the-window.md)).

| Setup | Test | How it works | Decision |
| --- | --- | --- | --- |
| Check and calibrate | Rig check, locked | Confirms each device's clock, sample rate, sign and scale before any test relies on them | [025](docs/decisions/025-rig-checks.md) |
| | Cradle calibration | Masses that the operator hangs on the cradle's arm calibrate it, and the calibration then corrects every torque reading | [018](docs/decisions/018-operator-steps-and-cradle-calibration.md), [019](docs/decisions/019-applying-the-cradle-calibration.md) |
| | Cradle resonance | The cradle's resonance and flat band, from a random current | [022](docs/decisions/022-cradle-resonance.md) |
| Rotor locked | Torque constant | Kt at three rotor angles, so that the torque ripple does not bias it | [027](docs/decisions/027-torque-constant-across-rotor-angles.md) |
| | Phase resistance and inductance | The drive's own calibration; the datasheet adds the motor constant Km | [017](docs/decisions/017-phase-resistance-and-inductance.md) |
| | Current-loop step | Steps timed by a fast probe on a phase lead, with the torque per amp at each level to show saturation | [023](docs/decisions/023-current-loop-step.md) |
| | Thermal model | A constant current heats the locked motor, which then cools; a two-node model gives the continuous current | [011](docs/decisions/011-thermal-test.md) |
| Shaft free | Speed loop and position loop | A step, then a sine at each frequency, with Bode and Nyquist plots and stability margins where the crossings are observed | [012](docs/decisions/012-loop-response-tests.md) |
| | Inertia and friction | Steady speeds and speed sines on the free shaft | [013](docs/decisions/013-inertia-and-friction.md) |
| Absorber turning the motor | Rig check, driven | Confirms that both drives and the encoder agree on the shaft's speed and sign, and that the voltage probe reads ke times the speed | [025](docs/decisions/025-rig-checks.md) |
| | Back-EMF constant | The absorber spins the motor with its phases open | [007](docs/decisions/007-driven-configuration.md) |
| | Cogging torque | The absorber turns the motor at 1 rpm both ways, and the datasheet adds back the drag that the cogging's own speed ripple causes | [008](docs/decisions/008-cogging-measurement.md) |
| | Drag with the phases shorted | The operator shorts the phases, and the drag gives Km a second way | [021](docs/decisions/021-drag-with-the-phases-shorted.md) |
| Absorber loading the motor | Speed loop and position loop under load | The two loop tests again, under a load that the absorber holds | [014](docs/decisions/014-loaded-tests.md) |
| | Disturbance rejection | The absorber adds a sine torque while the motor holds its angle | [015](docs/decisions/015-disturbance-and-load-robustness.md) |
| | Efficiency map and envelope | The absorber holds each speed while the motor's current steps up; the nominal speed completes Torres et al.'s BWPI and UBUL, all at the bus voltage that the map names | [020](docs/decisions/020-efficiency-map-and-envelope.md), [028](docs/decisions/028-bus-voltage-of-the-efficiency-map.md) |

The datasheet places each result beside the motor's published value and checks results that two tests measure alike against each other ([decision 009](docs/decisions/009-datasheet.md)). Two tests that the sources describe are not here yet. The current loop's frequency response, Torres et al.'s LR-2, needs a current reference faster than the drive's CAN commands, so it waits for the hardware ([decision 023](docs/decisions/023-current-loop-step.md); [decision 016](docs/decisions/016-rig-dependent-tests.md) plans the tests that need the rig). Cart emulation, the rig plan's E1, is not built (audit F17).

## Safety, timing and the rig

- Every command and reading passes a safety layer that enforces the motor file's current, speed, temperature and bus limits and I²t, with a latch that disables every drive ([decision 006](docs/decisions/006-safety-layer.md)).
- Each test checks the E-stop, guard and shaft lock before it starts, and the two tests whose operator steps open them during a run check them again before a drive restarts (audit F81). A drive or hub gone silent stops the run ([decision 032](docs/decisions/032-interlocks-and-silent-devices.md)).
- A rig file says how the bench is set up: a cradle calibration belongs to the cradle's arm and load cells, the cradle stops a run at 90% of their full scale, and the file says which way positive turns the shaft ([decision 031](docs/decisions/031-rig-files.md)).
- Each test's settings start from the motor file, whose published values state their conventions and are converted to motorbench's ([decision 030](docs/decisions/030-motor-values-in-test-settings.md)).
- Every periodic loop wakes at absolute times, each run records how late its ticks woke, and a separate thread writes the run's files, reducing disk activity in the sampling loop ([decision 029](docs/decisions/029-timing-of-periodic-loops.md)).

The device interfaces are designed to support the same tests on the rig. The adapters and their timing remain to be verified. [Hardware phase](docs/hardware-phase.md) lists what is left for it, in order.

## Running

Requires [uv](https://docs.astral.sh/uv/) 0.13.10 or later, which installs Python 3.14 and every package.

```
git clone https://github.com/ressngu/motorbench.git
cd motorbench
uv sync                             # create .venv from uv.lock
uv run motorbench                   # open the window on the simulated bench
uv run motorbench-datasheet         # datasheet from the runs in runs/
uv run motorbench --motor FILE      # another motor file's limits (decision 024)
uv run motorbench --rig FILE        # another rig file (decision 031)
uv run python scripts/kt_demo.py    # torque-constant test without the window
uv run python scripts/run_every_test.py runs/NAME   # every test into a new folder, then its datasheet
uv run python scripts/measure_timing.py   # how late a 1 ms loop wakes on this computer
uv run python scripts/guide_figures.py runs/NAME   # the guide's figures from a set of runs
```

Setup counts and test marks show progress for that unit. The form warns of missing checks, calibration or measured Kt. Numbered prompts pause the time estimate, and both rig checks show the measured values and bands live and on review. The window restores the previous session unless launched with `--fresh`. "Open run…" loads a saved result for review or a repeat under current limits. In the window, select the motor file and unit, then choose the rig's setup and then the test. "?" opens the guide at that test, and "Signals…" draws the rig's boards and links with the commands and readings passing along them. Each run is saved in `runs/`, and "Make datasheet" writes the latest matching results for one unit to `runs/datasheet-ID.md`. Unassigned runs keep `runs/datasheet.md`. The window also opens a printable HTML report with figures from the completed tests on the selected rig. Use the arrow beside the motor name to prepare a new motor file. The simulator supports only the BotWheel.

## Documentation

Using motorbench:

- [User manual](docs/user-manual.md): running tests, their settings, the safety limits, and the results.
- [Guide](src/motorbench/guide.md): the purpose of motorbench, the rig-day workflow, and each test's purpose, procedure, rig signals, simulated result and references, with figures and links; the window's "?" opens it.
- [Run folders](docs/run-folders.md): every key and column a run saves, with its unit.
- [Conventions](docs/conventions.md): which current, voltage, resistance, sign and units each result uses.

How it is built:

- [Architecture](docs/architecture.md): the class diagrams and how a run works.
- [Decision records](docs/decisions): each design decision, the options considered and the evidence.
- [Uncertainty](docs/uncertainty.md): what each result's interval holds and leaves out, and the Monte Carlo checks of the intervals.
- [Timing](docs/timing.md): how fast each test samples, and why that is enough.
- [Failure modes](docs/failure-modes.md): what can go wrong in a run, how it is caught, and the test that shows it.
- [References](docs/references.md): every cited source, what it is cited for, and when it was checked.

The project:

- [Sprints](docs/sprints.md): the plan against what was merged.
- [Audit](docs/audit.md): the audit before v1.0.0, the subsequent reviews and their findings (F1 to F125), each item's result and a log of the pull requests.
- [Hardware phase](docs/hardware-phase.md): what is left for the rig, and rig day in order.

## Development

From the repository folder, after `uv sync`:

```
uv run ruff check     # lint
uv run ruff format    # format
uv run mypy           # type check
uv run pytest --cov   # tests with coverage (must stay at or above 85%)
```

Every change goes through a feature branch and a squash-merged pull request, and CI runs these checks on Ubuntu and Windows; both must pass to merge. Tests in `tests/unit/test_docs.py` check that the documentation matches the code, and a change that should not move a result is checked by comparing all 18 run folders with the previous version's. A release bumps the version in its pull request and is tagged at its merge commit, with release notes on GitHub.

[AGENTS.md](AGENTS.md) and [.agents](.agents) hold the instructions given to the AI coding agents: the project's rules, and skills for repeated work such as comparing run folders. They are kept in the repository so that the way AI was directed is open to review. Local notes in `.agents/private/` are not committed.

## Releases

Each release is tagged at its merge commit on `main`, with its notes on GitHub. Every earlier version is tagged too, except v0.26.0, which was withdrawn. [Sprints](docs/sprints.md) sets the plan against what was merged, and the [audit](docs/audit.md) gives the finding behind each fix.

- **v1.3.1**. This patch keeps saved and live readings separate and preserves explicit settings when reviewing a run. It protects unit datasheets against file name collisions, keeps the source of a measured torque constant consistent with the archive and reports incomplete evidence. Without a motor file, shorted drag now applies the lower of the active and BotWheel current limits to both the command and the trip. All 18 default results match v1.3.0.
- **v1.3.0**, 2026-12-15 (#86 to #92). The window groups runs by motor unit, restores the last session and opens saved runs for review or repetition under the current limits. It also supports the creation of motor files. The selected unit's measurements supply the initial torque constant and the printable datasheet, which includes plots and settings from completed tests on the same equipment. The window shows each test's status, flags missing checks and calibration, and displays each rig measurement beside its acceptance limits. The time estimate pauses during operator steps. The guide supports searches within a page, and the Signals view shows complete messages. The speed limit for shorted drag now follows the motor's winding data. All 18 default results match v1.2.0.
- **v1.2.0**, 2026-12-15 (#81 to #85). A third review, of the code and of the window in use, found 13 problems (F97 to F109), and this release fixes them all. Two were gaps in the safety layer. STOP could arrive just before a phase measurement energized the motor, and a drive that was switched off went unwatched while the absorber turned its motor. The cradle's overload guard now checks every 0.1 s during a hold, and each current step ends before its readings are taken. The torque ripple's interval now includes the uncertainty of Kt. The gain margin is found even when the loop's gain never crosses 1, and noise near that gain can no longer set it. The shorted drag's speed limit now allows for a cold winding. The window opens on the locked rig check, marks readings left from a finished run, fits each setting's range to the motor and the rig, and keeps STOP in view.
- **v1.1.0**, 2026-12-13 (#67 to #79). After v1.0.0, a second and fuller audit found 47 problems (F49 to F95), and this release fixes them all. The most serious, rated S1, was an operator step during a run that could restart a drive while an interlock was open. Another 22, rated S2, could give a wrong result or miss a fault. The cradle's calibration now runs first, so every torque result carries the calibration's uncertainty, which is now combined as EURAMET cg-14 prescribes. The efficiency map, BWPI and UBUL gained 95% intervals. The safety layer now copes with a drive that fails to disable and with an infinite reading, and the rig check catches a drive that reports 0 °C. Ten deliberate errors planted in the analyses, which the tests had let through, are now caught.
- **v1.0.0**, 2026-12-10 (#1 to #66). The base release. Sixteen characterization tests and two rig checks run on a simulated ODrive BotWheel, behind the device interfaces that the rig will use. Each test is analyzed by its published method and saved as a run folder, and a datasheet is built from the folders. The window adds a guide to every test and a diagram of the signals on the rig, and a safety layer stands between every test and the drives. It followed 34 tagged versions from v0.1.0 on 2026-11-27, and a first audit of 48 findings before its release.

## AI usage

AI tools helped at every stage, and the tools changed from one release to the next. In every case I set the goals, made the design decisions, reviewed each change in its pull request, and merged it only after both CI checks had passed.

| Release | Tools | What they did |
| --- | --- | --- |
| v1.0.0 | Claude Opus 5.5 | Researched methods and sources, explained the trade-offs between options, and drafted the code, tests, documents and decision records. |
| v1.1.0 | Gemini 4 Neon in Antigravity, and Claude Opus 5.5 | A Gemini workflow checked each of the audit's 47 findings against the code. Gemini 4 Neon drafted the first six fixes (#67 to #72), and Claude drafted the other fixes and the release (#73 to #79). |
| v1.2.0 | GPT-6.2 Astra in Codex, and Claude Opus 5.5 | GPT-6.2 Astra in Codex reviewed the code, and operated the window to review it in use. Claude checked each finding against the code. Codex drafted the fixes and the release, and Claude reviewed each one before it merged and corrected one, the gain margin's search (#83). |
| v1.3.0 | GPT-6.3 Astra in Codex, and Claude Opus 5.5 | Claude Opus 5.5 planned the features and wrote #86. GPT-6.3 Astra in Codex drafted the fix, the features and the release (#87 to #92). |
| v1.3.1 | GPT-6 in Codex | Reviewed v1.3.0 against the course material, reproduced faults in the window and archive, and drafted the corrections and regression tests. |

Every file names the tools that drafted it, at the end of each Python module's docstring, on the last line of each Markdown document, and in a comment at the top of other files. Each pull request ends with the same line. The squash commits of #67 to #72 read "drafted with Claude", because the script that merged them gave every pull request one line. Their pull requests name Gemini 4 Neon in Antigravity, as the table does (audit F111).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
