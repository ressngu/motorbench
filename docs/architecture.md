# Architecture

motorbench is split the way Lecture 19 (slide 16) splits a machine-control program. The model is the `motorbench` package: the devices, the tests, the simulator and the analysis. The controller (`RunController`) runs one test at a time in a worker thread. The view (`MainWindow`) builds forms, displays events and manages saved-run review and session preferences. Neither the model nor the controller imports Qt, so both are tested without a display (decision 004).

Five ideas hold the model together:

| Idea | Where | Source |
| --- | --- | --- |
| Every device is an abstract base class, so a test runs unchanged on the simulator or the rig | `interfaces.py`, `sim.py` | Decision [001](decisions/001-interfaces.md) |
| Every test is a template method: `run()` checks the rig, calls the test's `execute()`, then its `analyze()` | `procedure.py` and one module per test | Lecture 18; decisions [004](decisions/004-gui.md) and [009](decisions/009-datasheet.md) |
| A test sends what it reads as events, and sinks such as the run folder and the window receive them | `events.py`, `run_folder.py` | Decision [005](decisions/005-events-and-run-folders.md) |
| A decorator checks every command and reading against the safety limits | `safety.py` | Decision [006](decisions/006-safety-layer.md) |
| Every periodic loop wakes at absolute times and records how late each tick woke; a writer thread drains a bounded queue, which can block the producer if it fills | `interfaces.py`, `run_folder.py`, `wall_clock.py` | Decision [029](decisions/029-timing-of-periodic-loops.md) |

The class diagrams use the notation of Lecture 18 (slide 14): a hollow triangle is inheritance (is-a), a filled diamond is composition (has-a), and `«abstract»` marks an abstract base class. They add three standard UML marks. A hollow diamond is a reference to an object that something else owns, a dashed arrow is use, and abstract methods are in italics. Each diagram shows the classes and members that explain the design, not every field. GitHub draws the diagrams from their text, and `tests/unit/test_docs.py` checks that every class and member they name exists in the code.

## Devices and the rig

A test only ever sees a `Rig`: the motor's drive, the torque sensor and the clock, plus the absorber, the voltage probe and the shaft encoder when the rig is driven (decision 007), and the operator, for steps only a person can do, such as hanging masses (decision 018). A fast current probe on a phase lead joins them on the locked rotor (decision 023). The simulator provides one implementation of each device, and the rig's own implementations follow in the hardware phase. `SafeDrive` is a `MotorDrive` that wraps another `MotorDrive`, so a test cannot tell it apart from a plain drive (the decorator pattern; decision 006). All the drives in a run share one `SafetyLatch`, so a trip or STOP in one disables them all. `CalibratedTorqueSensor` wraps the cradle the same way: for the tests that measure with it, it divides each reading by the sensitivity the cradle's latest calibration found for the reading's sign (decision 019).

```mermaid
classDiagram
    direction TB
    class MotorDrive {
        <<abstract>>
        +enable()*
        +disable()*
        +set_current(iq_a)*
        +set_velocity(speed_rad_s)*
        +set_position(angle_rad)*
        +read_state()* DriveState
        +measure_phase(current_a, start_guard)* PhaseMeasurement
    }
    class TorqueSensor {
        <<abstract>>
        +tare()*
        +read_block(duration_s)* TorqueSeries
    }
    class VoltageSensor {
        <<abstract>>
        +read_block(duration_s)* VoltageSeries
    }
    class ShaftEncoder {
        <<abstract>>
        +read_block(duration_s)* AngleSeries
    }
    class CurrentProbe {
        <<abstract>>
        +read_block(duration_s)* CurrentSeries
    }
    class SimCurrentProbe
    class Clock {
        <<abstract>>
        +lateness : Lateness
        +now_s()* float
        +wait(duration_s)*
        +wait_until(t_s)
        +ticker(period_s) Ticker
        +request_stop()
    }
    class Ticker {
        +wait()
    }
    class Lateness {
        +add(late_s, period_s)
        +summary(since) dict
    }
    class WallClock
    class Rig {
        +configuration : Configuration
    }
    class SafeDrive {
        +limits : SafetyLimits
        +last_reading : DriveState
        +stop(reason)
    }
    class SafetyLatch {
        +reason : str
        +trip(reason)
    }
    class SafetyLimits {
        +strictest(other) SafetyLimits
    }
    class SimBench {
        +rig() Rig
        +describe() dict
        +close()
    }
    class SimMotorDrive
    class SimTorqueSensor
    class SimVoltageSensor
    class SimShaftEncoder
    class SimClock
    class Operator {
        <<abstract>>
        +carry_out(step)*
    }
    class SimOperator
    class Interlocks {
        <<abstract>>
        +read()* InterlockState
    }
    class SimInterlocks
    class CalibratedTorqueSensor {
        +calibration : CradleCalibration
    }
    class GuardedTorqueSensor {
        +limit_nm : float
    }
    class CradleCalibration {
        +correct(torque_nm) ndarray
    }

    Rig *-- "1" MotorDrive : drive
    Rig *-- "0..1" MotorDrive : absorber
    Rig *-- "1" TorqueSensor : torque
    Rig *-- "0..1" VoltageSensor : voltage
    Rig *-- "0..1" ShaftEncoder : encoder
    Rig *-- "0..1" CurrentProbe : current_probe
    CurrentProbe <|-- SimCurrentProbe
    Rig *-- "1" Clock : clock
    MotorDrive <|-- SimMotorDrive
    MotorDrive <|-- SafeDrive
    TorqueSensor <|-- SimTorqueSensor
    TorqueSensor <|-- CalibratedTorqueSensor
    TorqueSensor <|-- GuardedTorqueSensor
    GuardedTorqueSensor o-- "1" TorqueSensor : stops at 90% of full scale
    VoltageSensor <|-- SimVoltageSensor
    ShaftEncoder <|-- SimShaftEncoder
    Clock <|-- SimClock
    Clock <|-- WallClock
    Clock *-- "1" Lateness : lateness
    Ticker --> Clock : waits until each tick
    Rig o-- "0..1" Operator : operator
    Operator <|-- SimOperator
    Rig o-- "0..1" Interlocks : interlocks
    Interlocks <|-- SimInterlocks
    SafeDrive o-- "1" MotorDrive : protects
    CalibratedTorqueSensor o-- "1" TorqueSensor : corrects
    CalibratedTorqueSensor --> CradleCalibration : divides by
    SafeDrive --> SafetyLimits : checks against
    SafetyLatch o-- "1..*" SafeDrive : stops together
    SimBench ..> Rig : builds
```

## Tests

`TestProcedure` fixes the order of every test in `run()` and leaves the test-specific steps to each subclass (the template method; Lecture 18). Its class variables and class methods are hooks with defaults: each test declares its form, its live plot, its rig configuration, the reading it plots against time and its datasheet lines, so the same form builder serves every test. Rig checks also have a dedicated table (Lecture 19, slide 17). Each test keeps its settings in a frozen dataclass whose fields are declared with `param()`, so their limits live in one place. `TestWithSettings` holds them: a test only names the settings of its protocol (`defaults()`), and the window's form, the run's record and the test's construction follow from them.

The speed-loop and position-loop tests share one more template, `LoopResponseTest` (decision 012). It runs every trial and does every analysis; each subclass only says which command to send, where a trial starts, and its protocol in SI units (`plan()`). Both drive the loop through `drive()` in `sweep.py`, which sends a command every 1 ms and reads the drive after each, and fit the readings with `sine_fit()`. Under load (decision 014), the plan also says when the absorber's load comes on, and `drive()` commands and reads the absorber with the motor. The inertia and friction test (decision 013) and the disturbance test (decision 015) use the same functions. These are functions, so the diagram leaves them out.

```mermaid
classDiagram
    direction TB
    class TestProcedure {
        <<abstract>>
        +name : str
        +title : str
        +method : str
        +live_plot : LivePlot
        +configuration : Configuration
        +trace : str
        +calibrated_cradle : bool
        +run(rig, events) ResultT
        +check_rig(rig)
        +execute(rig, events)* DataT
        +analyze(data)* ResultT
        +summary(result)* dict
        +plot(result, path)*
        +headline(result) str
        +passed(result) bool
        +params() list
        +from_params(values) TestProcedure
        +datasheet_rows(summary) list
    }
    class TestWithSettings {
        <<abstract>>
        +settings : SettingsT
        +defaults()* SettingsT
        +params() list
        +from_params(values) TestWithSettings
        +settings_dict() dict
    }
    class TorqueConstantTest {
        +settings : TorqueConstantSettings
        +plan() list
    }
    class CalibrationTest {
        +settings : CalibrationSettings
        +readings() int
    }
    class CalibrationSettings
    class PhaseTest {
        +settings : PhaseSettings
    }
    class PhaseSettings
    class BackEmfTest {
        +settings : BackEmfSettings
        +plan() list
    }
    class CoggingTest {
        +settings : CoggingSettings
    }
    class ThermalTest {
        +settings : ThermalSettings
    }
    class LoopResponseTest {
        <<abstract>>
        +field : str
        +plan()* LoopPlan
        +sender(rig)* Callable
        +origin(rig)* float
    }
    class SpeedLoopTest {
        +settings : SpeedLoopSettings
    }
    class PositionLoopTest {
        +settings : PositionLoopSettings
    }
    class LoadedSpeedLoopTest {
        +settings : LoadedSpeedLoopSettings
    }
    class LoadedPositionLoopTest {
        +settings : LoadedPositionLoopSettings
    }
    class LoadedSpeedLoopSettings
    class LoadedPositionLoopSettings
    class InertiaFrictionTest {
        +settings : InertiaFrictionSettings
        +plan() list
    }
    class InertiaFrictionSettings
    class DisturbanceTest {
        +settings : DisturbanceSettings
    }
    class DisturbanceSettings
    class CurrentStepTest {
        +settings : CurrentStepSettings
    }
    class CurrentStepSettings {
        +levels_a() list
    }
    class LockedRigCheck {
        +settings : LockedCheckSettings
    }
    class LockedCheckSettings
    class DrivenRigCheck {
        +settings : DrivenCheckSettings
    }
    class DrivenCheckSettings
    class CradleResonanceTest {
        +settings : CradleResonanceSettings
    }
    class CradleResonanceSettings {
        +current_a() ndarray
    }
    class ShortedDragTest {
        +settings : ShortedDragSettings
    }
    class ShortedDragSettings {
        +speeds_rad_s() list
    }
    class EfficiencyMapTest {
        +settings : EfficiencyMapSettings
    }
    class EfficiencyMapSettings {
        +speeds_rad_s() list
        +currents_a() list
    }
    class LoopPlan {
        +step : float
        +frequencies_hz : tuple
        +load_nm : float
    }
    class SpeedLoopSettings
    class PositionLoopSettings
    class TorqueConstantSettings
    class BackEmfSettings
    class CoggingSettings
    class ThermalSettings
    class AbsorberSpeed {
        +ramp_to(speed_rad_s) list
        +ramp_motor_current(current_a, rate_a_s) list
        +hold(duration_s) list
    }
    class LivePlot {
        +x : str
        +y : str
        +x_scale : float
        +x_log : bool
    }
    class DatasheetRow {
        +key : str
        +value : float
        +u95 : float
    }
    class Rig
    class EventSink {
        <<abstract>>
        +emit(event)*
    }

    TestProcedure <|-- TestWithSettings
    TestWithSettings <|-- TorqueConstantTest
    TestWithSettings <|-- BackEmfTest
    TestWithSettings <|-- CoggingTest
    TestWithSettings <|-- ThermalTest
    TorqueConstantTest *-- "1" TorqueConstantSettings
    TestWithSettings <|-- CalibrationTest
    CalibrationTest *-- "1" CalibrationSettings
    TestWithSettings <|-- PhaseTest
    PhaseTest *-- "1" PhaseSettings
    BackEmfTest *-- "1" BackEmfSettings
    CoggingTest *-- "1" CoggingSettings
    ThermalTest *-- "1" ThermalSettings
    TestWithSettings <|-- LoopResponseTest
    LoopResponseTest <|-- SpeedLoopTest
    LoopResponseTest <|-- PositionLoopTest
    SpeedLoopTest *-- "1" SpeedLoopSettings
    PositionLoopTest *-- "1" PositionLoopSettings
    LoopResponseTest ..> LoopPlan : runs
    LoopResponseTest <|-- LoadedSpeedLoopTest
    LoopResponseTest <|-- LoadedPositionLoopTest
    LoadedSpeedLoopTest *-- "1" LoadedSpeedLoopSettings
    LoadedPositionLoopTest *-- "1" LoadedPositionLoopSettings
    TestWithSettings <|-- InertiaFrictionTest
    InertiaFrictionTest *-- "1" InertiaFrictionSettings
    TestWithSettings <|-- DisturbanceTest
    DisturbanceTest *-- "1" DisturbanceSettings
    TestWithSettings <|-- EfficiencyMapTest
    TestWithSettings <|-- ShortedDragTest
    TestWithSettings <|-- CradleResonanceTest
    TestWithSettings <|-- CurrentStepTest
    CurrentStepTest *-- "1" CurrentStepSettings
    TestWithSettings <|-- LockedRigCheck
    LockedRigCheck *-- "1" LockedCheckSettings
    TestWithSettings <|-- DrivenRigCheck
    DrivenRigCheck *-- "1" DrivenCheckSettings
    CradleResonanceTest *-- "1" CradleResonanceSettings
    ShortedDragTest *-- "1" ShortedDragSettings
    EfficiencyMapTest *-- "1" EfficiencyMapSettings
    BackEmfTest ..> AbsorberSpeed : ramps the absorber
    CoggingTest ..> AbsorberSpeed : ramps the absorber
    EfficiencyMapTest ..> AbsorberSpeed : holds speeds, ramps the current
    ShortedDragTest ..> AbsorberSpeed : holds speeds both ways
    TestProcedure ..> Rig : runs on
    TestProcedure ..> EventSink : sends data to
    TestProcedure ..> LivePlot : declares
    TestProcedure ..> DatasheetRow : returns
```

## Running a test from the window

The window asks a `RunController` to start a test on a fresh bench. The controller makes a `Run`, which wraps the rig's drives in `SafeDrive`s, and the cradle in a `CalibratedTorqueSensor` when the test measures with it and the cradle has a calibration (decision 019). The controller then executes the run in a worker thread, and the run makes its folder. Every event goes to the run folder and to a queue, and the window empties the queue every 50 ms (decision 004; Lecture 19, slides 22–23). When the rig has an operator, the controller wraps it in a `_PromptingOperator`: the worker puts each step in the same queue and waits for Continue, then the bench's own operator carries the step out, so the simulator hangs its masses only once the person has (decision 018). Before the run adds its safety layer, the controller also wraps each of the bench's devices in a traced one from `signals.py`, which records each command and reading in the run's `SignalLog` and passes it on unchanged. The window's Signals view reads the log and draws it as a diagram of the rig's boards and links, which `signal_diagram.py` builds as SVG with an `ActivityTracker` to mark the arrows with recent traffic (decisions 033 and 034).

```mermaid
classDiagram
    direction TB
    class MainWindow {
        <<view>>
        +controller : RunController
        +grid : QGridLayout
    }
    class RunController {
        <<controller>>
        +running : bool
        +root : Path
        +start(procedure, bench)
        +stop(reason)
        +poll() list
        +latest_reading() DriveState
        +continue_step()
        +close(timeout_s) bool
        +signals : SignalLog
    }
    class Bench {
        <<interface>>
        +rig() Rig
        +describe() dict
        +close()
    }
    class Run {
        +procedure : TestProcedure
        +drive : SafeDrive
        +latch : SafetyLatch
        +calibration : CradleCalibration
        +folder : Path
        +execute() tuple
        +stop(reason)
    }
    class EventSink {
        <<abstract>>
        +emit(event)*
    }
    class RunFolder {
        +write_json(name, data)
    }
    class FanOut
    class ListSink
    class NullSink
    class _QueueSink
    class SimBench
    class TestProcedure
    class Operator
    class _PromptingOperator {
        +carry_out(step)
        +answer()
    }
    class GuideWindow {
        <<view>>
        +shown : str
        +show_page(title)
    }
    class SignalsWindow {
        <<view>>
        +svg : str
        +show_log(log, now)
    }
    class ActivityTracker {
        +hold_s : float
        +update(rows, now) dict
    }
    class SignalLog {
        +bench_type : str
        +traced(rig) Rig
        +snapshot() tuple
    }
    class TracedDrive
    class TracedTorqueSensor
    class TracedEncoder
    class TracedVoltageSensor
    class TracedCurrentProbe
    class TracedInterlocks
    class TracedOperator
    class MotorDrive
    class TorqueSensor
    class ShaftEncoder
    class VoltageSensor
    class CurrentProbe
    class Interlocks

    MainWindow --> "1" RunController : starts and polls
    MainWindow *-- "1" GuideWindow : opens beside it
    MainWindow *-- "1" SignalsWindow : opens beside it
    SignalsWindow ..> SignalLog : shows
    SignalsWindow *-- "1" ActivityTracker : marks recent traffic
    RunController *-- "0..1" SignalLog : current run's signals
    SignalLog ..> TracedDrive : wraps each device in its own
    MotorDrive <|-- TracedDrive
    TorqueSensor <|-- TracedTorqueSensor
    ShaftEncoder <|-- TracedEncoder
    VoltageSensor <|-- TracedVoltageSensor
    CurrentProbe <|-- TracedCurrentProbe
    Interlocks <|-- TracedInterlocks
    Operator <|-- TracedOperator
    MainWindow ..> Bench : makes one for each run
    SimBench ..|> Bench
    RunController *-- "0..1" Run : current run
    RunController ..> _QueueSink : makes one for each run
    RunController *-- "0..1" _PromptingOperator : asks the window
    Operator <|-- _PromptingOperator
    _PromptingOperator o-- "1" Operator : then has the step done by
    Run --> "1" TestProcedure : runs
    Run ..> RunFolder : makes
    Run ..> FanOut : sends events through
    Run o-- "0..*" EventSink : extra sinks
    EventSink <|-- RunFolder
    EventSink <|-- FanOut
    EventSink <|-- ListSink
    EventSink <|-- NullSink
    EventSink <|-- _QueueSink
    FanOut o-- "1..*" EventSink : passes each event to
```

A run, from Start to the result:

```mermaid
sequenceDiagram
    actor Operator
    participant MainWindow
    participant RunController
    participant Run as Run (worker thread)
    participant TestProcedure
    participant Sinks as RunFolder and queue

    Operator->>MainWindow: Start
    MainWindow->>MainWindow: from_params(form values)
    MainWindow->>RunController: start(procedure, bench)
    RunController->>Run: Run(procedure, bench.rig(), limits)
    Note over Run: checks the rig, wraps the drives in SafeDrives and, for a torque test, the cradle in its calibration
    RunController-)Run: start the worker thread
    RunController-->>MainWindow: returns at once
    par worker thread
        Run->>Sinks: run.json
        Run->>TestProcedure: run(rig, events)
        loop each trial
            TestProcedure->>Sinks: emit(DriveStates, TorqueSamples, ...)
            TestProcedure->>Sinks: emit(TrialRow, Check, Progress)
        end
        TestProcedure-->>Run: result
        Run->>Sinks: run.json outcome, summary.json, plot.png
        Run-->>RunController: result and folder
        Note over RunController: the worker queues Finished(headline, folder, passed)
    and window, every 50 ms
        MainWindow->>RunController: poll()
        RunController-->>MainWindow: events since the last poll
        MainWindow->>MainWindow: draw the plots, readings and status
    end
    opt STOP or Esc
        Operator->>MainWindow: STOP
        MainWindow->>RunController: stop()
        RunController->>Run: stop("STOP pressed")
        Note over Run: the latch disables every drive at once, and the test ends at its next wait
    end
```

## Modules

Each test's module builds on the shared modules below and never imports another test's, so a test can change or go without touching the rest; what two tests share lives in a shared module. `tests/unit/test_architecture.py` checks this and three more rules:

- Only `app.py` imports Qt or pyqtgraph, so every test runs and every result is made without a window (Lecture 19, slide 16).
- Only `app.py` chooses the simulator, so the tests and analyses run unchanged on the rig.
- `sim.py` builds only on the device interfaces and `procedure.py`. If it shared code with an analysis, the two could agree by construction, and the software-in-the-loop tests would prove nothing.

No shared module imports a test's module, except `controller.py`, which lists the tests. The cradle's calibration, which the run folder applies, lives in `cradle.py` (audit finding F23).

| Module | What it holds |
| --- | --- |
| `interfaces.py` | The device interfaces and the data they return (`DriveState`, `TorqueSeries`, `VoltageSeries`, `AngleSeries`, `CurrentSeries`), `state_values()`, which lists a reading's values, the operator's steps (`HangMasses`, `ShortPhases`, `RelockRotor`), `Interlocks`, the hub's E-stop, guard and shaft lock (decision 032), and `Ticker` and `Lateness`, a periodic loop's ticks and how late each woke |
| `wall_clock.py` | `WallClock`, the computer's monotonic clock, for runs on the rig: it sleeps until each tick and notices STOP within 10 ms (decision 029) |
| `sim.py` | The simulated bench: the BotWheel, the absorber, the cradle, the probe and the encoder, on a simulated clock. Each drive holds its current within what the bus voltage can drive and reports the bus current (decision 016). Shorted, the motor's phases carry the current their back-EMF drives (decision 021). The cradle can be given a mode of its own (decision 022). The locked bench has a fast probe on phase A (decision 023). |
| `procedure.py` | `TestProcedure`, `Rig` (with `tare()`, the start of every cradle test), `LivePlot` and `DatasheetRow`; the lock-slip speed limit every locked test gets |
| `params.py` | `param()`, which declares a setting's label, unit, limits and decimals once; `FromMotor`, the motor value a setting starts from; `check_motor_limits()`, which refuses a setting above the motor's limit (decision 030) |
| `intervals.py` | Student's t intervals for every test: `t95()`, `mean_ci()` and `mean_half_widths()` for error bars |
| `winding.py` | Copper's temperature coefficient and the 25 °C reference, as the analyses assume them; the simulator keeps its own copy |
| `rounding.py` | `with_interval()`, which rounds a result with its interval the same way for every headline and the datasheet |
| `torque_constant.py`, `phase.py`, `back_emf.py`, `cogging.py`, `thermal.py` | One test each: its settings, protocol, analysis and plot |
| `loop_response.py` | The speed-loop and position-loop tests, free and under load: their settings, protocol, analysis and plot |
| `inertia_friction.py` | The inertia and friction test: its settings, protocol, analysis and plot |
| `calibration.py` | The cradle calibration: its settings, protocol, analysis and plot |
| `cradle.py` | The cradle in use: `CradleCalibration`, what a saved calibration found; `CalibratedTorqueSensor`, which applies it (decision 019); and `GuardedTorqueSensor`, which stops a run at 90% of the load cells' full scale (decision 031) |
| `disturbance.py` | The disturbance rejection test: its settings, protocol, analysis and plot |
| `efficiency_map.py` | The efficiency map and envelope: its settings, protocol, analysis and plot (decision 020) |
| `shorted_drag.py` | The drag with the phases shorted: its settings, protocol, analysis and plot (decision 021) |
| `cradle_resonance.py` | The cradle's resonance: its settings, protocol, analysis and plot (decision 022) |
| `current_step.py` | The current-loop step, Torres et al.'s LR-1: its settings, protocol, analysis and plot (decision 023) |
| `rig_check.py` | The rig checks for commissioning, locked and driven: each device's clock, rate, sign and scale against what the tests assume (decision 025) |
| `sweep.py` | Commands sent every period (held, ramped or sine), the rest at each end of a trial, the sine fit and the frequency response, for the tests that read every 1 ms |
| `driven.py` | `AbsorberSpeed`, the speed ramps the driven tests share, the motor's current ramps the efficiency map adds, and the absorber's torque constant and rated load |
| `events.py`, `run_folder.py` | The events, the sinks, and `Run`, which records a protected run in its folder; `completed_runs()`, which reads run folders back, and `latest_calibration()`, which finds the cradle calibration a run applies |
| `rigs.py` | Rig files: `load_rig()`, `RigFile` and `CradleSetup`, the bench's cradle, supply and absorber; the simulated bench's file is `rig_files/simulated.toml` (decision 031) |
| `motors.py` | Motor files: `load_motor()`, which reads, checks and converts one, `MotorFile`, `PublishedSpec`, `SafetyLimits` and `MotorValues`, what the tests' settings start from; the BotWheel's file is `motor_files/botwheel.toml` (decisions 024 and 030) |
| `safety.py` | `SafeDrive`, `SafetyLatch`, and the limits for the BotWheel (from its motor file) and the absorber |
| `controller.py` | `RunController`; `TESTS`, every test in the datasheet's order; `TEST_GROUPS`, the window's tests by setup (decision 026), and `TEST_SETUPS`, how to set the rig up for each (decision 033); and the readings in display units |
| `signals.py` | `SignalLog` and the traced devices: what a run sent each device and what it returned, and `DEVICES`, with each device's board and link (decision 033) |
| `signal_diagram.py` | The Signals view's diagram of the rig's boards, links and traffic, built as SVG; `ActivityTracker` marks the arrows with recent traffic (decision 034) |
| `guide.py`, `guide.md`, `guide_figures/` | The guide the window's "?" opens: the purpose of motorbench, the rig day, the Signals view, each setup and each test with its figure and references; `page_html` converts a page to the HTML the window shows (decisions 033 and 034) |
| `report.py` | Printable HTML using the datasheet calculations, recorded settings and embedded plots of the selected runs (decision 038) |
| `app.py` | The window and `MotorEditor`, which validates a new file through the motor loader before saving it; `TracePoints`, the time plot's points in arrays that grow; `GuideWindow` and `SignalsWindow`, which open beside it |
| `datasheet.py` | The datasheet summary, the comparisons between tests, Km, BWPI and UBUL, the cradle calibration each run used, and its command |

---

MainWindow reads one SavedRun for review and stores preferences through QSettings in an explicit INI file (decision 036). The motor and rig loaders retain the text that Run archives before execution. Preferences never reach the device interfaces directly.

The Check value in events.py travels through the same queue as Progress. Rig checks emit rows as readings become available. Their analysis and saved-run display share the band calculations in rig_check.py (decision 038).

AI usage: drafted with Claude, Gemini 4 Neon in Antigravity and GPT-6 in Codex; reviewed and edited by me.
