# 029. Timing of periodic loops

- Status: Accepted
- Date: 2026-12-08
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

The tests send commands and take readings in loops: every 1 ms in the sweeps, sines and ramps (`sweep.py`), every 10 to 100 ms in the absorber's ramps and holds (`driven.py`), every 0.1 s in the torque-constant test and every 0.25 s in the thermal test. On the rig these loops run on a PC, under Windows and Python, and neither is a real-time system (Lecture 20, slide 9; Lecture 21, slide 11).

Three findings of the audit concern them:

- **The loops drifted (F4).** Each loop waited one period after its work, so on a real clock each pass would take the period plus the work. Lecture 21 (slides 5 and 8) wakes a loop at absolute times instead. Only the simulated clock existed, whose time stands still during the work, so nothing showed the drift.
- **Writing was in the test's thread (F5).** Every event was written and flushed before the test went on. The tests send their readings after each loop, never inside one, so the writing landed between loops, where the drives hold their last command and nothing checks them. Timed on the simulator, all 18 tests at their defaults, the longest single write took 0.32 s: the loaded speed loop's 60,000 readings after its 60 s hold. The safety layer stops a run after 0.5 s without a call to the drive (decision 006), so on a slower computer that write would stop the run.
- **Nothing measured the lateness (RT-2).** Lecture 21 (slide 16) judges a loop by its worst case: the maximum and the 99.99th percentile of how late it wakes.

Two facts about Python shape the options. Python runs one thread at a time: a thread that wakes must wait for the running one to let go, which it is asked to do after the switch interval, 5 ms by default (`sys.setswitchinterval()`). And Python 3.14.5 went back to 3.13's generational garbage collector, after the incremental one shipped in 3.14.0 caused memory pressure, so the collector's pauses are what they were in 3.13.

The analyses already use the time of each command and reading: `sweep.py` keeps the time each command was sent, and each reading keeps its own. A late tick therefore does not bias a fit; it only makes the hold between two commands uneven.

## Options

### Where the periodic loops run (audit item RT-1)

| Option | For | Against |
| --- | --- | --- |
| The PC, waking at absolute times, every command and reading time-stamped, and the lateness of every tick recorded | The same code on the simulator and the rig; no firmware; the analyses already use the real times | Windows can wake a thread late, so it must be measured on the rig's computer (RT-5) |
| The drive makes the waveform (ODrive's input modes: filters, ramps, trapezoidal trajectories) | Timed by the drive's own control loop | Changes the command before it reaches the loop, which decision 012 rejected; no sine or stepped sine |
| The hub makes the waveform and sends it to the drive over CAN | Timed by the hub at 1 ms | New firmware, and the hub commanding the drive besides the PC; worth it only if the PC cannot keep time |

### Where the files are written (RT-3)

Measured with `scripts/measure_timing.py` on the cloud machine the tests run on (two shared processors, Linux, Python 3.13): 1 ms ticks for 60 s, with a block of 60,000 readings, like the loaded speed loop's, handed to the run folder every 10 s. Lateness in ms:

| Writing | Median | 99.9% | 99.99% | Maximum | Ticks 10 ms late or more | Longest time between ticks |
| --- | --- | --- | --- | --- | --- | --- |
| Nothing | 0.088 | 2.7 | 35.7 | 40.7 | 31 | 41.6 |
| In the loop's thread, as before | 0.081 | 85.7 | 112.7 | 117.7 | 435 | 118.6 |
| A writer thread, 5 ms switch interval | 0.086 | 26.4 | 46.4 | 51.4 | 204 | 51.5 |
| A writer thread, 50 rows at a time, 0.1 ms switch interval | 0.087 | 1.1 | 2.8 | 4.7 | 0 | 5.4 |
| The same, garbage collector off | 0.088 | 1.3 | 3.2 | 4.5 | 0 | 5.4 |

The run writing nothing caught one pause of the shared machine itself, 41 ms; the writer thread with the short switch interval met none in its minute. A first harness, in Python 3.14 alone, gave the same picture: with the default switch interval, ticks up to 30 to 54 ms late; at 0.1 ms, up to 3.3 to 4.2 ms, as with nothing written.

| Option | For | Against |
| --- | --- | --- |
| In the test's thread, between loops, as before | Simple; nothing waits on a lock | Up to 0.32 s with the drives unchecked; 118 ms gaps in the measurement |
| A writer thread at Python's default switch interval | The disk out of the test's thread | Ticks up to 51 ms late: the writer keeps the waking test waiting |
| A writer thread, writing a few rows at a time, with the switch interval at 0.1 ms during runs | Ticks as on time as with nothing written; no gap | A setting for the whole program while a run lasts; more thread switches |
| A writer process | No shared interpreter lock at all | Start-up on each run, copying every block between processes, and errors to carry back; more than the measurement asks for |

## Decision

- **Absolute ticks.** Every periodic loop waits on a `Ticker`, which wakes at its start plus a whole number of periods; `Clock.wait_until()` does the waiting. One-off waits, such as settling or recording, stay relative.
- **Lateness in every run.** Each tick records how late it woke. `run.json` gets `timing`: the number of ticks, the maximum and the 99.99th percentile in ms, and how many ticks were later than their own period. On the simulator no tick is late.
- **A clock for the rig.** `WallClock` reads `time.perf_counter()` and sleeps with `time.sleep()`, which uses a high-resolution timer on Windows 10 and later and `clock_nanosleep()` on Linux since Python 3.11. It sleeps at most 10 ms at a time, so it notices STOP within 10 ms; the drives are already off by then, through the safety latch.
- **A writer thread.** The run folder queues each event, at most 256 waiting, and a writer thread formats and writes it, 50 rows at a time, flushing after each event. If writing fails, the run stops at the next event and `run.json` says why.
- **A 0.1 ms switch interval during real-time runs,** set when a run starts and restored when it ends. A run is real-time on the rig's clock or on the simulator paced at a speed, as the window runs it at 1×. A simulated run as fast as it can go keeps Python's default: its ticks cannot be late, and the extra switching would only slow it.
- **The garbage collector stays on.** Turning it off changed nothing measurable (RT-4). The script's `--gc-off` measures it again on the rig's computer.
- **The budget.** For the 1 ms loops, 99.99% of ticks within one period and none later than 0.5 s, the safety layer's limit; for slower loops, within one period. The samples the hub, the AD3 and the drives take are timed by their own hardware and time-stamped at the source; aligning their clocks is RT-6.
- **On the rig's computer,** run `uv run python scripts/measure_timing.py --seconds 600` with the window open and a browser running (RT-5). If the budget is not met, the 1 ms waveforms move to the hub, the third option above.

## Consequences

- Every simulated result and file is byte-identical: the simulated clock wakes each tick at the time the old waits reached. Only `run.json` gains its `timing`.
- The simulator runs as fast as before: the speed loop, position loop and loaded speed loop together took 33.6 s before and 34.5 s after, averaged over three runs of each taken in turn, inside the cloud machine's scatter. (Added 2026-12-09: that scatter hid a real cost. Counted in instructions, which do not scatter, the speed loop does 2.6% more work on the simulator after this decision, mostly in the ticker; audit F33.)
- On the rig, a loop keeps its period whatever its work costs, and each run says how well it kept time.
- The longest write no longer holds the drives unchecked; the test's thread only queues the event.
- A new periodic loop must use a ticker; a plain wait inside a loop drifts again on the rig.
- The measurement here is a shared cloud machine's, not the rig's. RT-5 replaces it.

## References

- Gao, J. (2026). MECH 410G Lecture 20, *Real-Time Systems*, Part I, slides 4 to 10; Lecture 21, Part II, slides 5, 8 and 10 to 16.
- Python Software Foundation. `time` (`sleep()`: "On Windows 10 and newer the implementation uses a high-resolution timer"; changed in 3.11; `perf_counter()`). https://docs.python.org/3/library/time.html
- Python Software Foundation. `sys.setswitchinterval()`: "the ideal duration of the 'timeslices' allocated to concurrently running Python threads". https://docs.python.org/3/library/sys.html
- Python Software Foundation. What's New in Python 3.14, Garbage collection: the incremental collector of 3.14.0 to 3.14.4 reverted to 3.13's generational one in 3.14.5. https://docs.python.org/3.14/whatsnew/3.14.html
- ODrive Robotics. Control (input modes). https://docs.odriverobotics.com/v/latest/manual/control.html
- Decisions 005 (run folders), 006 (the 0.5 s call gap) and 012 (input modes rejected).

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
