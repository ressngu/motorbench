# 024. Motor files

- Status: Accepted
- Date: 2026-12-07
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The BotWheel's published values (decision 009) and its safety limits (decision 006) were written in the code, in two modules. The rig plan names more motors to test after the BotWheel and gives each motor under test a "DUT file" that sets its current limit. Decision 009 noted that the hardware phase needs such a file, keeping a motor's published values and its limits together, and that `run.json` must then name the motor, so one motor's runs are not compared with another's values.

Testing another motor should therefore need a file, not a change to the code. The file must also keep the evidence for each limit beside it, as the code's comments did.

## Options

### Where a motor's values live

| Option | For | Against |
| --- | --- | --- |
| In the code, as before | Nothing new | Another motor means editing two modules; the values are not data the operator can check or change |
| A JSON file | Read by the standard library | No comments, so the evidence for each limit cannot sit beside it |
| A TOML file | Read by the standard library (`tomllib`, Python 3.11 on); allows comments; the format of `pyproject.toml` | Read-only in the standard library, which is all the bench needs |
| A YAML file | Allows comments | Needs a new dependency |

### What the file holds

| Option | For | Against |
| --- | --- | --- |
| Published values and limits | What decision 009 asked for; both are about the motor, not the rig | Each test's settings still default to the BotWheel's values |
| Those, plus each test's default settings | Another motor's form would start right | Couples every test's settings to the file; the operator can already set them in the form |

## Decision

- **One TOML file per motor**, with its `name`, the `source` of its published values, a `[[published]]` table for each published value (key, label, value, unit, note), and a `[limits]` table with every safety limit. The BotWheel's, `src/motorbench/motor_files/botwheel.toml`, ships in the package and holds exactly what the code held, with the code's comments.
- **`motors.py` reads and checks a file.** `load_motor()` refuses a file that cannot be read, is not TOML, misses a value, gives one it should not (a misspelt limit is caught this way), gives a published key twice, or holds limits that cannot all hold: a limit at or below zero (the bus minimum may be zero), a continuous current above the peak, or a bus window that is empty. The message names the file and the value. `SafetyLimits` moved there with it; `safety.py` still offers it, and `BOTWHEEL_LIMITS` and `BOTWHEEL_PUBLISHED` are the BotWheel file's.
- **`--motor FILE`** on `motorbench` and `motorbench-datasheet` gives another motor's file. The simulator models the BotWheel only, so the window refuses a file for another motor; a BotWheel file with other limits, such as a 44–49 V bus window for the 48 V supply (decision 006), is accepted.
- **The datasheet checks the motor.** When a rig names its motor in `run.json` as text, the datasheet refuses published values for another motor and asks for its file. The simulator describes its motor by its parameters, so its runs are not checked.
- **Settings stay as they are.** Each test's defaults remain the BotWheel's; for another motor, the operator sets them in the form, as now.

## Consequences

- Every result is unchanged: the file holds the values the code held, and a test checks them one by one.
- A new motor needs one file. Its limits must be checked against decision 006's reasoning (the drive's own limits outside the software's, and a speed below the one where the back-EMF reaches the bus) before its first run.
- On the rig, the bench's description in `run.json` must name the motor as its file does, so the datasheet's check applies. The simulator's description does not, which is why its runs pass unchecked.
- Each test's settings, such as the inertia test's torque constant and the shorted drag's pole pairs, still default to the BotWheel's. Filling them from the motor file is a later step if testing other motors shows the need. (Added 2026-12-08: decision 030 fills them from the motor file, adds each value's convention and a `[motor]` table, and refuses a run whose settings are above the motor's limits.)

## References

- Decision 006 (the safety layer) and decision 009 (the datasheet), which give the evidence for the BotWheel's limits and published values.
- Motor Test Bench: Rig Elements and MECH 410G Plan (my planning document, November 2026): the DUT file and the motors to test after the BotWheel.
- ODrive Robotics. ODrive Motors, BotWheel table. https://docs.odriverobotics.com/v/latest/hardware/odrive-motors.html
- Python Software Foundation. `tomllib`: parse TOML files. https://docs.python.org/3/library/tomllib.html
- Python Software Foundation. `importlib.resources`: package resources. https://docs.python.org/3/library/importlib.resources.html
- TOML v1.0.0 (comments, arrays of tables, `inf`). https://toml.io/en/v1.0.0
- Astral. The uv build backend: non-Python files in the module directory are packaged. https://docs.astral.sh/uv/concepts/build-backend/

---

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
