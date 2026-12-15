# motorbench: test software for a brushless motor test bench

motorbench runs characterization tests on brushless motors, analyzes each by a published method, and reports every result with its 95% interval. It is my MECH 410G term project at UBC. Until the physical rig is built in January 2027, it runs on a simulated ODrive BotWheel, behind the same device interfaces that the rig's hardware will use.

**Version 1.2.0**, released on 2026-12-15, runs 16 characterization tests and 2 rig checks, saves each run as a folder with its settings, raw data, results and plot, and builds a datasheet from the folders.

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
| Shaft free | Speed loop and position loop | A step, then a sine at each frequency, with Bode and Nyquist plots and stability margins | [012](docs/decisions/012-loop-response-tests.md) |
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
- Every periodic loop wakes at absolute times, each run records how late its ticks woke, and a separate thread writes the run's files, so that the timing holds on the rig's own clock ([decision 029](docs/decisions/029-timing-of-periodic-loops.md)).

The same tests will run on the rig unchanged once its device adapters exist. [Hardware phase](docs/hardware-phase.md) lists what is left for it, in order.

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

In the window, choose the rig's setup and then the test. "?" opens the guide at that test, and "Signals…" draws the rig's boards and links with the commands and readings passing along them. Each run is saved in `runs/`, and "Make datasheet" collects the latest run of each test into `runs/datasheet.md`.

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
- [Audit](docs/audit.md): the audit before v1.0.0 and the post-release audit after it, with their findings (F1 to F109), each item's result and a log of the pull requests.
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

- **v1.2.0**, 2026-12-15 (audit PRs 35 to 39). The fixes for F97 to F109 cover STOP, passive monitoring, cradle overloads, current-step timing, ripple uncertainty, loop margins, shorted drag and the window.
- **v1.1.0**, 2026-12-13 (#67 to #79): the post-release audit's 47 findings fixed, among them one S1, an interlock left open after an operator step during a run, and 22 S2; intervals for the efficiency map, BWPI and UBUL; the cradle calibration's uncertainty by EURAMET cg-14's divisors.
- **v1.0.0**, 2026-12-10 (#66): 16 tests and 2 rig checks on the simulator, after the first audit's fixes and a walk-through of the window on Windows.

Every version is tagged except v0.26.0, which was withdrawn; `docs/audit.md` and `docs/sprints.md` give the history behind each.

## AI usage

I use Claude and Antigravity to research options, explain trade-offs, and draft code, tests, documents and decision records. I make the design decisions, review every change in a pull request, and note AI involvement at the end of each Python module docstring, on the last line of each Markdown document, in a comment at the top of other files, and at the end of each pull request.

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
