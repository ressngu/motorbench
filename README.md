
# MECH 410G Project: Motor Test Bench Software

**Goal:** Build a python application that runs characterization tests on brushless motors and analyzes the results.

**Approval status:** Proposal was approved by Jian and I am allowed to proceed independently. However, I am required to use feature branches and submit pull requests for all repository changes.

Tests should follow published brushless motor and actuator characterization methods, with:

- common interfaces for motor drives and torque sensors, with a simulated motor so everything runs without hardware;
- scripted tests for torque constant, back-EMF, cogging, and frequency response, each logged with its test conditions; and
- analysis with FFTs and frequency-response estimates (Bode and Nyquist plots), reporting each parameter with its uncertainty.

The testing protocol is especially motivated by the following papers:

1. Lee, U. H., Pan, C.-W., & Rouse, E. J. (2019). Empirical characterization of a high-performance exterior-rotor type brushless DC motor and drive. IEEE/RSJ IROS, 8018–8025.
2. Torres Rodríguez, I. J., et al. (2026). Toward reproducible actuator characterization: a comprehensive framework for robotics applications. Actuators 15(6), 301. doi.org/10.3390/act15060301.

## Status

Version 1.1.0 runs sixteen tests on a simulated ODrive BotWheel:

- The torque constant (locked rotor, at three rotor angles so that its torque ripple does not bias it; [decision 027](docs/decisions/027-torque-constant-across-rotor-angles.md)).
- The phase resistance and inductance (the drive's own calibration, with the motor constant Km on the datasheet; [decision 017](docs/decisions/017-phase-resistance-and-inductance.md)).
- The back-EMF constant (the absorber spins the motor).
- Cogging torque (the absorber turns the motor at 1 rpm, both ways, and the datasheet adds back the drag its own speed ripple puts on it; [decision 008](docs/decisions/008-cogging-measurement.md)).
- The drag with the phases shorted (the operator shorts them, and the drag gives Km a second way; [decision 021](docs/decisions/021-drag-with-the-phases-shorted.md)).
- A thermal model (a constant current heats the locked motor, which then cools).
- The speed-loop and position-loop responses (a step, then a sine at each test frequency, with Bode and Nyquist plots and stability margins; [decision 012](docs/decisions/012-loop-response-tests.md)).
- The rotor's inertia and friction (steady speeds and speed sines on the free shaft; [decision 013](docs/decisions/013-inertia-and-friction.md)).
- The two loop tests again under a load the absorber holds ([decision 014](docs/decisions/014-loaded-tests.md)).
- Disturbance rejection (the absorber adds a sine torque while the motor holds its angle; [decision 015](docs/decisions/015-disturbance-and-load-robustness.md)).
- The efficiency map and torque–speed envelope (the absorber holds each speed while the motor's current steps up; the nominal speed completes Torres et al.'s BWPI and UBUL on the datasheet; all at the bus voltage the map names; decisions [020](docs/decisions/020-efficiency-map-and-envelope.md) and [028](docs/decisions/028-bus-voltage-of-the-efficiency-map.md)).
- The cradle's own calibration with masses the operator hangs ([decision 018](docs/decisions/018-operator-steps-and-cradle-calibration.md)), which then corrects the torque tests' readings ([decision 019](docs/decisions/019-applying-the-cradle-calibration.md)).
- The cradle's resonance and flat band, from a random current ([decision 022](docs/decisions/022-cradle-resonance.md)).
- The current loop's step, timed by a fast probe on a phase lead, with the torque per amp at each level to show saturation ([decision 023](docs/decisions/023-current-loop-step.md)).

Two rig checks come first on a new rig: they confirm that each device's clock, sample rate, sign and scale are what the tests assume ([decision 025](docs/decisions/025-rig-checks.md)). A rig file says how the bench is set up: a cradle calibration belongs to the cradle's arm and load cells, the cradle stops a run at 90% of their full scale, and the file says which way positive turns the shaft ([decision 031](docs/decisions/031-rig-files.md)). Each test checks the E-stop, guard and shaft lock before it starts, and a drive or hub gone silent stops the run ([decision 032](docs/decisions/032-interlocks-and-silent-devices.md)). Each test's settings start from the motor file, whose published values state their conventions and are converted to motorbench's ([decision 030](docs/decisions/030-motor-values-in-test-settings.md)). Every periodic loop wakes at absolute times and each run records how late its ticks woke, while a separate thread writes the run's files, so the timing holds on the rig's own clock too ([decision 029](docs/decisions/029-timing-of-periodic-loops.md)). The hardware rig follows after the course, and the same tests will run on it unchanged.

The current loop's frequency response, Torres et al.'s LR-2, needs a current reference faster than the drive's CAN commands, so it waits for the hardware phase. [Decision 016](docs/decisions/016-rig-dependent-tests.md) plans these tests and gives the simulator what they need first.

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
uv run python scripts/run_every_test.py   # every test on the simulator, then the datasheet
uv run python scripts/measure_timing.py   # how late a 1 ms loop wakes on this computer
uv run python scripts/guide_figures.py runs   # the guide's figures from a set of runs
```

Each run is saved in `runs/` with its settings, raw data, results and plot. "Make datasheet" collects the latest run of each test into `runs/datasheet.md`, beside the motor's published values. In the window, choose the rig's setup and then the test; "?" opens the guide at that test, and "Signals…" draws the rig's boards and links with the commands and readings passing along them.

## Documentation

- [User manual](docs/user-manual.md): running tests, their settings, the safety limits, and the results.
- [Guide](src/motorbench/guide.md): the purpose of motorbench, the rig-day workflow, and each test's purpose, procedure, rig signals, simulated result and references, with figures and links; the window's "?" opens it.
- [Run folders](docs/run-folders.md): every key and column a run saves, with its unit.
- [Architecture](docs/architecture.md): the class diagrams and how a run works.
- [Decision records](docs/decisions): each design decision, the options considered and the evidence.
- [Conventions](docs/conventions.md): which current, voltage, resistance, sign and units each result uses.
- [References](docs/references.md): every cited source, what it is cited for, and when it was checked.
- [Uncertainty](docs/uncertainty.md): what each result's interval holds and leaves out.
- [Timing](docs/timing.md): how fast each test samples, and why that is enough.
- [Failure modes](docs/failure-modes.md): what can go wrong in a run, how it is caught, and the test that shows it.
- [Sprints](docs/sprints.md): the plan against what was merged.
- [Audit](docs/audit.md): the audit before v1.0.0, its baseline and its findings.
- [Hardware phase](docs/hardware-phase.md): what is left for the rig, and rig day in order.

## Development

From the repository folder, after `uv sync`:

```
uv run ruff check     # lint
uv run ruff format    # format
uv run mypy           # type check
uv run pytest --cov   # tests with coverage (must stay at or above 85%)
```

Every change goes through a feature branch and a pull request, and CI runs these checks on Ubuntu and Windows. Tests in `tests/unit/test_docs.py` check that the documentation matches the code.

## AI usage

I use Claude and Antigravity to research options, explain trade-offs and draft some files and decision records. I make the design decisions, review every change in a pull request, and note AI involvement at the end of each Python module docstring, on the last line of each Markdown document, and in a comment at the top of other files.

AI usage: drafted with Claude and Gemini 4 Neon in Antigravity; reviewed and edited by me.
