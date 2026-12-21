# Motorbench

**Brushless motor characterization software · UBC MECH 410G · Ress Nguyen**

A motor datasheet may list torque per ampere without saying whether the current is a peak or root mean square (RMS) value. That distinction matters when comparing motors. Motorbench [converts published values to a common convention](docs/conventions.md), runs repeatable tests and builds a datasheet. Each measured value can be traced back to the settings, raw readings and plot for its run.

[**v1.3.1**](https://github.com/ressngu/motorbench/tree/v1.3.1) runs **16 characterization tests and 2 rig checks** on a **simulated ODrive BotWheel**. The simulator supplies known values for checking the software. Physical measurements and validation of the hardware adapters are planned for January 2027.

[Quick start](#quick-start) · [Full datasheet](#generate-a-full-datasheet) · [Software design](#software-design) · [Contributions and AI usage](#contributions-and-ai-usage) · [Verification](#verification)

## Quick start

Install Git and [uv](https://docs.astral.sh/uv/) 0.13.10 or later. The first sync installs the dependencies in `uv.lock` and downloads Python 3.14 if needed. This example runs without a display or motor hardware.

```sh
git clone https://github.com/ressngu/motorbench.git
cd motorbench
uv sync --locked
uv run python scripts/kt_demo.py runs/demo
```

The torque constant K<sub>t</sub> describes how much torque the motor produces per ampere. The [test](src/motorbench/torque_constant.py#L380-L415) averages the middle seven seconds of each nine-second hold at three locked rotor angles. It [fits torque against measured current](src/motorbench/torque_constant.py#L618-L645) at each angle to account for torque ripple.

With a new `runs/demo` folder, the expected result is **0.95109 ± 0.00080 N·m/A** (95%), about 0.01% above the model input of 0.951 N·m/A. Open the folder printed by the command. Start with `plot.png`, then compare the points with the individual holds in `trials.csv` and the estimate in `summary.json`. The [run folder reference](docs/run-folders.md) explains how to trace a trial back to the raw samples.

## Generate a full datasheet

Run the complete sequence in a new folder to reproduce the results in the course report.

```sh
uv run python scripts/run_every_test.py runs/report
```

Open **`runs/report/datasheet.md`**. The [batch runner](scripts/run_every_test.py) creates 18 run folders and compares the results with the published specifications. To keep two motors of the same model separate, add a unit ID such as `--unit BW-01`. That sheet is saved as `datasheet-BW-01.md`.

![Simulated torque versus measured current on the left and torque per ampere at three rotor angles on the right.](src/motorbench/guide_figures/torque_constant.png)

*The straight line on the left hides the effect of [rotor angle](docs/decisions/027-torque-constant-across-rotor-angles.md). Using only the first position on the right would underestimate the model’s mean torque constant by 2.01%, just outside the project’s 2% target.*

The standalone demo starts without a calibration. The full sequence first [calibrates the torque cradle](docs/decisions/019-applying-the-cradle-calibration.md), the fixture that measures the reaction torque. The plot shows the fit to the corrected readings, 0.95110 ± 0.00081 N·m/A. The datasheet also accounts for calibration uncertainty, giving **0.9511 ± 0.0011 N·m/A** at 95%.

### Run the tests interactively

On a graphical desktop, start the window with `uv run motorbench --fresh` to ignore saved preferences.

1. Select the motor unit and start with **Check and calibrate**. Choose **As fast as possible**, press **Start** and confirm each simulated operator step with **Continue**.
2. Work through the five setups in order. The window tracks completion and flags missing checks or calibration. For the torque example alone, select **Rotor locked → Torque constant**. Press **?** for the method and **Signals…** for the commands and readings.
3. Select **Make datasheet** to combine the latest completed runs for that unit and rig. The window saves runs directly under `runs/`. To inspect a batch result, use **Open run…** and select its timestamped folder under `runs/report/`.

The window and the scripts use different default random seeds, so the last digits can vary.

**Timing in v1.3.1.** Keep the default torque trial times. Some custom durations shorten the averaging window and cause adjacent raw sample blocks to overlap ([audit F127](docs/audit.md#findings)).

<details>
<summary>All 18 procedures by setup, with the design decisions behind each method</summary>

The torque and back-EMF methods follow Lee, Pan and Rouse (2019). The tests under load draw on Torres Rodríguez et al. (2026). The [reference list](docs/references.md#papers) connects each paper to the design decisions below.

| Setup | Procedure | What it establishes |
| --- | --- | --- |
| Check and calibrate | [Locked rig check](docs/decisions/025-rig-checks.md) | The check verifies timing, sign and scale before testing. |
| | [Cradle calibration](docs/decisions/018-operator-steps-and-cradle-calibration.md) | Known masses establish the torque scale and its uncertainty. |
| | [Cradle resonance](docs/decisions/022-cradle-resonance.md) | A random current input reveals the usable frequency range. |
| Rotor locked | [Torque constant](docs/decisions/027-torque-constant-across-rotor-angles.md) | Three rotor angles separate mean torque per ampere from ripple. |
| | [Phase resistance and inductance](docs/decisions/017-phase-resistance-and-inductance.md) | The drive estimates the winding parameters. |
| | [Current step](docs/decisions/023-current-loop-step.md) | A phase probe captures the current response at each step. |
| | [Thermal model](docs/decisions/011-thermal-test.md) | Heating and cooling curves give a continuous current estimate. |
| Shaft free | [Speed and position loops](docs/decisions/012-loop-response-tests.md) (2 tests) | Step responses, Bode plots and Nyquist plots show how well each loop tracks a command. |
| | [Inertia and friction](docs/decisions/013-inertia-and-friction.md) | Steady and varying speeds separate friction from inertia. |
| Absorber turning the motor | [Driven rig check](docs/decisions/025-rig-checks.md) | The check compares both drives with the encoder and voltage probe. |
| | [Back-EMF constant](docs/decisions/007-driven-configuration.md) | Open-circuit voltage versus speed gives a second estimate of K<sub>t</sub>. |
| | [Cogging torque](docs/decisions/008-cogging-measurement.md) | Slow rotation in both directions isolates torque that depends on angle. |
| | [Shorted drag](docs/decisions/021-drag-with-the-phases-shorted.md) | Drag with the phases shorted gives an independent estimate of the motor constant. |
| Absorber loading the motor | [Loaded speed and position loops](docs/decisions/014-loaded-tests.md) (2 tests) | Repeating both tracking tests shows the effect of a steady load. |
| | [Disturbance rejection](docs/decisions/015-disturbance-and-load-robustness.md) | An oscillating load tests how well the motor holds position. |
| | [Efficiency map](docs/decisions/020-efficiency-map-and-envelope.md) | A speed and current sweep maps losses and the operating envelope at a [specified bus voltage](docs/decisions/028-bus-voltage-of-the-efficiency-map.md). |

</details>

## Software design

The four proposed tests covered torque, back-EMF, cogging and speed response. The torque test requires a locked rotor, while the speed test needs a free shaft. Each procedure specifies the setup it needs. The shared code checks that setup, records the data and stops the drives, so a new procedure can reuse all three steps.

| Design choice | How it works in Motorbench |
| --- | --- |
| Interfaces and polymorphism | A procedure calls [`MotorDrive.read_state()`](src/motorbench/interfaces.py#L218). Both [`SimMotorDrive`](src/motorbench/sim.py#L609) and [`SafeDrive`](src/motorbench/safety.py#L110) implement that interface. Wrapping the simulator in `SafeDrive` adds limit checks without changing the procedure. |
| Inheritance and exception handling | Subclasses supply `execute` and `analyze`. [`TestProcedure.run`](src/motorbench/procedure.py#L353-L376) checks the setup and attempts to disable both drives even if the experiment fails. A [failure test](tests/unit/test_procedure.py#L161) verifies that the absorber still receives a stop command when the first drive fails to respond. |
| Encapsulation | Each test [declares its settings once](src/motorbench/procedure.py#L530). The input form and the saved record use that same definition, so changing a default does not require a separate edit to the window. |
| Threads and events | [`RunController`](src/motorbench/controller.py#L392) runs the procedure on a worker thread. The window polls a queue for readings and progress while a [separate writer](src/motorbench/run_folder.py) saves samples. The sampling loop can continue while the writer handles disk access. |

The [class diagrams and sequence diagram](docs/architecture.md) follow a run from the Start button to the saved result. The [audit](docs/audit.md#com-1-the-goals-traced) connects each proposal goal to its implementation, tests and evidence.

## Contributions and AI usage

Motorbench is my MECH 410G term project at the University of British Columbia. Dr. Gao approved my request to work individually on the condition that each change go through a feature branch and a pull request.

I defined the project goals and selected the initial four tests. For example, I worked through Lee, Pan and Rouse’s [torque and back-EMF procedures](docs/references.md#papers) by hand and drafted a method signature for each command and reading. With Claude’s feedback, I combined the current and speed readings in `read_state()` and practised implementing the revised interfaces in Python.

I used AI extensively for research, implementation, testing, review and documentation. I delegated some design decisions to Claude, which also generated complete interfaces, simulator code and tests.

To compare two motors of the same model without mixing their measurements, I requested a separate datasheet for each motor. Claude proposed unit IDs, and GPT-6.3 Astra drafted the filter and tests in [PR #88](https://github.com/ressngu/motorbench/pull/88). The [regression test](tests/unit/test_datasheet.py#L904) gives both motors the label “Front” and checks that their results stay separate.

[AGENTS.md](AGENTS.md) records the rules I set for AI-assisted work. The [project instructions](.agents) describe how to [compare all 18 runs](.agents/skills/check-results/SKILL.md) after a change.

<details>
<summary>AI contributions by release and corrections to earlier credits</summary>

| Release | Tools | Work |
| --- | --- | --- |
| v1.0.0 | Claude Opus 5.5 | Researched methods, compared design options and drafted code, tests, documentation and decision records. |
| v1.1.0 | Gemini 4 Neon in Antigravity and Claude Opus 5.5 | Gemini audited the code and drafted fixes #67–72. Claude drafted the remaining fixes and release changes in #73–79. |
| v1.2.0 | GPT-6.2 Astra in Codex and Claude Opus 5.5 | Codex reviewed the code and window and drafted fixes. Claude checked the findings and reviewed the changes, including a correction to the gain margin calculation in #83. |
| v1.3.0 | GPT-6.3 Astra in Codex and Claude Opus 5.5 | Claude planned the features and drafted #86. Codex drafted the changes in #87–92. |
| v1.3.1 | GPT-6 in Codex | Reviewed the release against the course material, reproduced faults in the window and archive, and drafted fixes and regression tests. |

Through v1.3.1, 80 of 93 merged pull request descriptions include an AI usage line. Pull requests #1–3 and #17–26 omit it. The squash commits for #67–72 incorrectly credit Claude. The corresponding pull requests credit Gemini 4 Neon in Antigravity ([audit F111 and F126](docs/audit.md#findings)).

</details>

## Verification

```sh
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest --cov
```

The [v1.3.1 workflow](https://github.com/ressngu/motorbench/actions/runs/49891837438) passed all **1,176 pytest cases** on both Windows and Ubuntu. The suite contains 826 test functions, many of which run once for each set of inputs.

[Unit tests](tests/unit) check calculations and failure handling, [software-in-the-loop tests](tests/sil) compare estimates with known model inputs, and [documentation tests](tests/unit/test_docs.py) check links, defaults and class diagrams. For example, the [back-EMF test](tests/unit/test_back_emf.py#L133-L138) checks whether the [fast Fourier transform](src/motorbench/back_emf.py#L500) recovers a known voltage amplitude in the presence of harmonics and noise.

Both [continuous integration checks](.github/workflows/ci.yml) must pass before merging. They enforce a combined statement and branch coverage threshold of 85%. The project also sets a separate 85% branch coverage target.

<details>
<summary>Other commands for configuration, timing and reports</summary>

Run these examples from the repository root. Replace `FILE` with a compatible configuration file and `NAME` with a folder containing a complete set of runs.

```sh
uv run motorbench                       # Restore the previous session
uv run motorbench --motor FILE          # Load a motor specification
uv run motorbench --rig FILE            # Load a rig configuration
uv run motorbench-datasheet             # Rebuild the default sheet from runs/
uv run python scripts/measure_timing.py # Measure how late a 1 ms loop wakes
```

The command `uv run python scripts/guide_figures.py runs/NAME` replaces the guide figures in the source tree.

</details>

## Limits and next steps

The simulated bench checks the guard, emergency stop and shaft lock. A common [safety layer](docs/decisions/006-safety-layer.md) monitors current, speed, temperature and bus voltage and attempts to disable both drives if a limit is exceeded. The [hardware phase](docs/hardware-phase.md) still requires device adapters, timing measurements and physical verification of the interlocks. The current loop has a step test. Its frequency sweep needs a faster command interface than the planned CAN connection can provide.

## Further reading

| Purpose | Documentation |
| --- | --- |
| Run a test or interpret a result | [User manual](docs/user-manual.md) · [Illustrated test guide](src/motorbench/guide.md) · [Run folders](docs/run-folders.md) |
| Check the method | [Research references](docs/references.md) · [Design decisions](docs/decisions) · [Uncertainty](docs/uncertainty.md) · [Sampling and timing](docs/timing.md) |
| Review limits and planned work | [Rig configuration](docs/decisions/031-rig-files.md) · [Interlocks](docs/decisions/032-interlocks-and-silent-devices.md) · [Failure modes](docs/failure-modes.md) · [Deferred tests](docs/decisions/016-rig-dependent-tests.md) |
| Follow development | [Sprints](docs/sprints.md) · [Audit](docs/audit.md) · [Release notes](https://github.com/ressngu/motorbench/releases) |

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex. GPT-6 in Codex drafted this documentation update.
