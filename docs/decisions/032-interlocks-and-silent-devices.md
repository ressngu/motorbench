# 032. Interlocks and silent devices

- Status: Accepted
- Date: 2026-12-08
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The rig plan's hub reads three switches, the E-stop, the guard and the shaft lock, and drops the drives' enables itself when the E-stop is pressed or the PC's heartbeat stops. Its safety limits include "100 ms heartbeat timeout; shaft-lock interlock". The software had neither (audit F8's second half; items SAF-3 and SAF-4):

- **A test could start with a switch wrong.** A locked test with the lock out would turn the rotor until the safety layer saw the speed; a driven test with the lock in would drive the absorber against it, and one with the guard open would turn an exposed coupling.
- **A silent device went unnoticed.** A drive that stops sending on CAN keeps its last reading, which the safety layer would go on checking as if new; a hub that stops sending leaves the cradle's buffer as it was. The 0.5 s call gap (decision 006) catches the PC going quiet, not a device.

## Options

### The switches

| Option | For | Against |
| --- | --- | --- |
| Leave them to the hub's hardware | Fast and independent of the software | A test still starts in a state it cannot run in, and stops only when the hardware cuts it |
| Check them before each test, in `check_rig()`, where a wrong rig is already refused | A clear message before anything moves; the one place rigs are checked (Lecture 18, slide 21) | Does not see a switch opened mid-run; the hardware must |
| Check them on every reading too | Sees a mid-run change | The shorted-drag and calibration tests open the guard by design, with the drives safe; a mid-run check would need per-step exceptions the hardware handles better |

### Silence

| Option | For | Against |
| --- | --- | --- |
| A timeout on how old each reading is, by the run's clock | Catches a stale value however it arises; the simulator's readings are always fresh, so nothing changes there | Needs the devices' timestamps on the run's clock (RT-6) |
| A heartbeat message from each device | Standard on CAN | ODrive's heartbeat says the axis is alive, not that its readings are current |

## Decision

- **An `Interlocks` device** reads the hub's switches as an `InterlockState`: the E-stop released, the guard closed, the shaft locked. `Rig.interlocks` holds it; the simulator's sets the switches as its configuration needs, and a test can change them.
- **`check_rig()` checks them before every test.** The E-stop must be out. A locked test needs the shaft lock in. Any other test needs it out, and a test that turns the shaft needs the guard closed; the cradle calibration, whose drives stay off, does not. Each refusal says which switch to change.
- **The rig file says whether the bench has them** (`[safety] interlocks`). If it does and the rig gives none, the run is refused: the hub is not connected.
- **A reading older than the rig file's `reading_timeout_s`** stops the run: a drive's newest reading, checked on every reading while it is enabled, and the cradle's newest sample, checked on every block. The simulated bench uses the rig plan's 100 ms.
- **Mid-run switches stay the hardware's.** The hub drops the drives' enables when the E-stop is pressed or the heartbeat stops (RT-10). (Added 2026-12-12: mid-run operator steps that ask the operator to open an interlock re-check `rig.interlocks` before re-energizing a drive, audit F81. `TorqueConstantTest` re-prompts in its `RelockRotor` loop until `shaft_locked` is restored, and `ShortedDragTest` calls `check_interlocks()` after `ShortPhases(shorted=True)` before enabling the absorber. In addition, `SafeDrive` and `GuardedTorqueSensor` trip on empty cradle blocks when `duration_s > 0`, non-finite readings or timestamps, and timestamps ahead of the run's clock by more than the timeout, audit F67 and F76.)

## Consequences

- Every simulated result is byte-identical: the simulated switches are always right for the test, and its readings always fresh.
- `docs/failure-modes.md` moves the interlocks and the silent devices from "not covered yet" to covered, each with its test.
- On the rig, the drives' and the hub's timestamps must be on the run's clock, or each reading would look old; aligning them is RT-6. Until then, a rig file can set a longer timeout.
- The hub's adapter implements `Interlocks` (RIG-3).

## References

- Rig design summary (Rev B, updated 2026-11-30): the hub reads the lock, guard and E-stop switches and runs a heartbeat watchdog that drops the drives' enables; safety limits "100 ms heartbeat timeout; shaft-lock interlock".
- Gao, J. (2026). MECH 410G Lecture 18, slide 21 ("Validate inputs in one place"); Lecture 17 (fault injection).
- Decisions 006 (the safety layer and the call gap), 018 (operator steps), 021 (shorting the phases) and 031 (rig files).

AI usage: options researched and text drafted with Claude and Gemini 4 Neon in Antigravity; I made the decisions and reviewed the text.
