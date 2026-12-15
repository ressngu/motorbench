# 026. Test groups in the window

- Status: Accepted
- Date: 2026-12-07
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The window offered all 18 tests in one drop-down, in the order they were built (audit finding F9). On the rig, each test needs a setup: the rotor locked, the shaft free, the absorber turning the motor with its drive off, or the absorber loading it with its drive on. Changing the setup means pinning or unpinning the rotor, or coupling the absorber. The order matters too. The locked rig check comes before the cradle's calibration, and the driven check before the driven tests (decision 025). A test that uses the cradle's calibration should run after it (decision 019), or it runs uncalibrated.

A drop-down in build order showed none of this, so the operator had to work out the order from the manual.

## Options

| Option | For | Against |
| --- | --- | --- |
| One drop-down, reordered | Nothing new | Nothing shows where one setup ends and the next begins |
| One drop-down with a heading for each setup, which cannot be chosen | Still one control in the Test box, where decision 004's layout puts the choice; the setup is visible before a test is chosen | The headings are rows, so the window maps rows to tests |
| Two drop-downs: setup, then test | The setup is an explicit choice | Two choices for one; the commissioning steps span setups |
| A list or tree beside the form | Every test visible at once | Takes the column the settings need (decision 004) |

## Decision

- **One drop-down with headings.** Each heading is a disabled item, which Qt greys out and the mouse cannot pick. If code picks one, the window moves to the test under it. The box gets its own `QStandardItemModel` rather than relying on the one Qt makes internally (Qt forum, "How to disable few lines in the QComboBox"). (Added 2026-12-10: the walk-through on Windows found that the grey headings read as items to click, so the window now asks for the setup, then the test, in two drop-downs. The groups, their order and their tests are unchanged. Decision 033.)
- **The groups, in rig-day order** (`TEST_GROUPS` in `controller.py`):
  1. Check and calibrate: the locked rig check, the cradle's calibration, the cradle's resonance.
  2. Rotor locked: torque constant, phase resistance and inductance, current-loop step, thermal model. The thermal test comes last because it leaves the motor hot.
  3. Shaft free: speed loop, position loop, inertia and friction.
  4. Absorber turning the motor: the driven rig check, back-EMF, cogging, the drag with the phases shorted.
  5. Absorber loading the motor: the two loop tests under load, disturbance rejection, the efficiency map.
- **The datasheet keeps its order.** `TESTS` still lists every test with the motor's constants first, which is the order a reader of the datasheet wants. The window opens on the torque constant, as before (`DEFAULT_TEST`).
- **The rules are tested.** Unit tests check that:
  - every test in `TESTS` is in exactly one group;
  - each group after the first holds one setup, different from the others';
  - the locked check comes before the calibration, and the driven check before every other driven test;
  - every test that uses the cradle's calibration comes after it.

## Consequences

- Run top to bottom, the drop-down is the rig day. The rotor is pinned twice: for the locked check, and again after the calibration, for the cradle's resonance and the locked tests.
- Adding a test takes a line in `TESTS` and one in a group; the unit tests fail if one is missing.
- The macOS native popup ignores disabled items (QTBUG-56064). The window does not use that style, and choosing a heading still lands on a test.

## References

- Gao, J. (2026). *GUI Design: a Robot Arm Jog Panel* (MECH 410G Lecture 19): adding a robot is one line (slide 18).
- Decisions 004 (the window), 019 (applying the cradle's calibration) and 025 (rig checks and their order).
- Qt forum. How to disable few lines in the QComboBox or change their color? (a disabled `QStandardItem`; give the box a model of its own). https://forum.qt.io/post/207911
- Qt bug tracker. QTBUG-56064: `QStandardItem::setEnabled()` has no effect on QComboBox items when `SH_ComboBox_UseNativePopup` is applied. https://bugreports-test.qt.io/browse/QTBUG-56064

(Added 2026-12-14: The window opens on the locked rig check in commissioning order. The datasheet order is unchanged (audit F109).)

AI usage: options researched and text drafted with Claude and GPT-6 in Codex; I made the decisions and reviewed the text.
