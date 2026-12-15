# 031. Rig files

- Status: Accepted
- Date: 2026-12-08
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The motor file (decisions 024 and 030) describes the motor. Nothing yet describes the bench, and four things depend on it:

- **Which cradle calibration applies (audit F1).** A calibration was matched by the motor (`SAME_CRADLE = ("type", "motor")`). A new motor in the same cradle found none; moving the load cells to another arm position kept one that no longer applied. A calibration describes the cradle, its arm and load cells, not the motor in it.
- **When the cradle overloads (audit F8, item SAF-2).** The rig plan holds the cradle to 90% of its load cells' full scale. Nothing checked it. Full scale depends on the arm: the 200 N cells give about ±10 N·m at 50 mm, ±30 N·m at 150 mm and ±60 N·m at 300 mm, so the current step's 15 A, 14 N·m on the BotWheel, overloads the 50 mm arm.
- **The bus window and the absorber (SAF-5).** Decision 028 moved the bus window to "the rig's own settings when the rig file comes". The absorber's limits were written in `safety.py`.
- **Knowing the setup a run used (RIG-1).** `run.json` says which motor, not which arm, cells or absorber.

Decision 019's classes for the calibration also lived in the calibration test's module, so the run folder imported a test module (audit F23).

## Options

| Option | For | Against |
| --- | --- | --- |
| Settings in the window for the arm, cells and supply | Nothing new to load | Typed before each session; one forgotten, and a calibration or the overload limit is wrong |
| A rig file, read at start-up like the motor file, and named with its hash in every run | One place, kept with the rig; a change of arm is a change to the file, which the next run records | One more file to keep true |
| Read the setup from the hub, such as an arm-position switch | Cannot be forgotten | Hardware the rig does not have |

## Decision

- **A rig file.** `rigs.py` reads a TOML file with the bench's `name`, a `[cradle]` table (`arm_mm`, `load_cells` with their model and serial numbers, `full_scale_nm` and `recalibrate_days`), a `[supply]` table (`min_bus_v`, `max_bus_v`) and an `[absorber]` table with its `name` and `[absorber.limits]`. The simulated bench's, `rig_files/simulated.toml`, ships in the package; `--rig FILE` gives another. The simulated cradle sits on the 150 mm arm, ±30 N·m, so every simulated test fits.
- **A calibration belongs to its cradle setup.** It applies to a run whose rig file names the same arm and load cells, whatever motor is in the cradle, on the same kind of bench, and only while it is younger than `recalibrate_days`, 30 for the simulated bench. Changing the arm or cells in the file asks for a new calibration.
- **The cradle stops at 90% of full scale.** `GuardedTorqueSensor` checks every raw block; a sample past the limit trips the run's latch, which disables every drive, and the run ends as stopped with the reading and the limit.
- **The supply narrows the bus window.** A run holds the motor to the stricter of its motor file's window and the supply's, and the absorber to the rig file's limits.
- **Every run names its rig file,** with its SHA-256 and the cradle's arm and cells, and its `run.json` says its format, 2, so a later reader can tell the formats apart and refuse a newer one (audit item DAT-1). (Added 2026-12-09: a rig file may also say which way positive turns, `positive`, seen from the shaft's end; every run records it and the datasheet states it. The simulated bench's file leaves it out, having no shaft to watch; audit F19.)
- **`cradle.py` holds the cradle in use:** `CradleCalibration`, `CalibratedTorqueSensor` and the guard, so the run folder no longer imports a test (F23).

## Consequences

- Every simulated result is byte-identical: the simulated rig file holds the absorber limits and the bus window the code held, and no simulated test comes near 27 N·m.
- A calibration made before this version records no rig file, so it applies only to runs without one; in the window, calibrate once again.
- On the rig, the current step's top step needs the 150 mm arm or a lower top current; on the 50 mm arm the guard stops it at its first block above 9 N·m.
- The cogging test wants the smaller load-cell pair (decision 008); its rig file names that pair, and its calibration is then that pair's (F30).
- What the rig file does not hold yet: the voltage probe's ratio and the shaft encoder's counts, which come with the adapters (RIG-3), and the interlocks (SAF-3). (Added 2026-12-08: decision 032 adds a `[safety]` table, with the interlocks and how old a reading may be.)

(Added 2026-12-14: During waits the clock checks the last 0.2 s of raw cradle history at 0.1 s intervals, independently of the procedure's non-destructive reads. With the simulated 0.1 s timeout, an overload or lost stream trips within 0.2 s under normal scheduling (audit F99). A stalled host cannot guarantee that bound. The hub must also latch an overload locally.)

## References

- Rig plan and design summary (Rev B, updated 2026-11-30): arm positions 50, 150 and 300 mm with 200 N cells, about ±10, 30 and 60 N·m; cradle at most 90% of full scale; the 24 to 60 V bus and the 48 V supply.
- Decisions 006 (safety layer), 007 (the absorber's limits), 008 (cogging and the small load cells), 019 (applying the calibration), 024 and 030 (motor files) and 028 (the bus window).

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
