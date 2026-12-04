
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

Version 0.4.0 runs four tests on a simulated ODrive BotWheel: the torque constant (locked rotor), the back-EMF constant (the absorber spins the motor), cogging torque (the absorber turns the motor at 1 rpm, both ways) and a thermal model (a constant current heats the locked motor, which then cools). The hardware rig follows after the course, and the same tests will run on it unchanged.

The frequency-response test in the goal above was dropped in favour of the thermal test, because the rig's torque cradle follows only about 10 Hz ([decision 011](docs/decisions/011-thermal-test.md)).

## Running

Requires [uv](https://docs.astral.sh/uv/) 0.13.10 or later, which installs Python 3.14 and every package.

```
git clone https://github.com/ressngu/motorbench.git
cd motorbench
uv sync                             # create .venv from uv.lock
uv run motorbench                   # open the window on the simulated bench
uv run motorbench-datasheet         # datasheet from the runs in runs/
uv run python scripts/kt_demo.py    # torque-constant test without the window
```

Each run is saved in `runs/` with its settings, raw data, results and plot. "Make datasheet" collects the latest run of each test into `runs/datasheet.md`, beside the motor's published values.

## Documentation

- [User manual](docs/user-manual.md): running tests, their settings, the safety limits, and the results.
- [Architecture](docs/architecture.md): the class diagrams and how a run works.
- [Decision records](docs/decisions): each design decision, the options considered and the evidence.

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

I use Claude to research options, explain trade-offs and draft some files and decision records. I make the design decisions, review every change in a pull request, and note AI involvement at the top of each file.
