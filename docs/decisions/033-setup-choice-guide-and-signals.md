# 033. The setup choice, the guide and the Signals view

- Status: Accepted
- Date: 2026-12-10
- (Added 2026-12-12: wording made formal, audit F48; no decision changed.)

## Context

Walking through the window on Windows before v1.0.0 (audit items GUI-2 and DOC-2) found four things the operator could not tell from the window itself:

1. **Which items can be chosen.** Decision 026 put each setup's tests under a grey heading in one drop-down. The headings read as items to click, not as dividers.
2. **Why a plot is empty.** The rig checks and the cradle's resonance have no trials to plot as they run, so their "Each trial" plot stayed empty with no reason given.
3. **Why each test is run.** The Test box gives one line of method. Nothing said what a test shows about the motor, what it sends on the rig, or where its method comes from, short of the user manual and the decision records.
4. **Why the program exists before the rig.** The tests talk only to device interfaces (decision 001), which is what lets the simulator stand in for the rig, but the window showed none of that: nothing showed what each device was sent, or where that device sits on the real rig.

## Options

**Choosing a test.**

| Option | For | Against |
| --- | --- | --- |
| Keep the headings (decision 026) | Nothing new | The walk-through found them confusing |
| Headings in bold, with separator lines (`QComboBox.insertSeparator`) | Still one control | Still headings in a list of things to pick; a style cannot make a row read as "not a choice" on every platform |
| Two drop-downs: the setup, then its tests | The setup becomes an explicit step, as it is on the rig, and gets a line on how to set the rig up | Two choices for one, which decision 026 weighed against |
| A tree of setups and tests | Every test visible | Takes the space the settings need (decision 004) |

**Where the explanations live.**

| Option | For | Against |
| --- | --- | --- |
| Tooltips | No new window | A paragraph and a source list do not fit a tooltip |
| The user manual only | Already written | Outside the window; describes how to run a test, not why |
| A string on each test class | Next to the code | Prose in code; hard to read and review as a whole |
| One Markdown file in the package, shown in a guide window | One document, readable on GitHub as written; the window shows it with Qt's Markdown support (GitHub dialect by default); a test can check it against the tests and the references | A file to keep in step with the tests, which the test enforces |

Figures from the papers cannot be copied into the program: they are the publishers' copyright. Each page names the section, equation or table to look at instead, and the run's own `plot.png` is its figure.

**Showing the signals.**

| Option | For | Against |
| --- | --- | --- |
| The live readings, as now | Nothing new | One device, readings only, and nothing about the rig |
| From the events the tests already send | No new code in the run | Events carry readings, not commands; most devices send none |
| A traced copy of each device, below the safety layer | Sees every command and reading that reaches each device; decorators, as `SafeDrive` is (Gamma et al. 1994, p. 175) | A call and a lock for every command and reading |
| Every call written to a file | A full record | The run folders already hold the readings; memory and disk (audit finding F35) |

## Decision

- **Setup, then test.** A Setup drop-down lists the five setups of `TEST_GROUPS`, numbered in rig-day order, with a line under it on how to set the rig up (`TEST_SETUPS` in `controller.py`). The Test drop-down then lists that setup's tests only. Decision 026's groups, their order and their tests are unchanged.
- **A guide, from `guide.md`.** A "?" beside the Test drop-down opens the guide at the chosen test. Its pages are why motorbench exists, the rig-day workflow, the Signals view, each setup, and each test, in the window's order. Each test's page has the same parts: what it shows about the motor, how it runs, what it sends and reads on the rig, what the simulator gives, and its sources. `tests/unit/test_guide.py` checks that there is a page for everything the window lists, in order, with those parts, and that every author and decision a page cites is in `docs/references.md` and `docs/decisions`.
- **A Signals view.** "Signals…" beside the live readings opens a table of every device a test can talk to: where it sits on the rig, over which link, the last command sent to it, the last reading it sent back, and how many of each since Start. A device the test's setup lacks is greyed. The controller wraps each of the bench's devices in a traced one (`signals.py`) before the run adds the safety layer, so the log holds what reaches each device. It keeps the last command and reading and the counts, not every call. (Added 2026-12-10: decision 034 replaces the table with a diagram of the rig's boards and links, and gives the guide a formal register, figures from the simulated runs, subscripts and links.)
- **An empty plot says why.** For a test without trials, the "Each trial" box is greyed and says where the result goes instead.
- **Both open beside the window,** not over it (non-modal), so STOP stays in reach (Lecture 19, slide 26).

## Consequences

- The operator chooses the setup first, as on the rig, and the window says how to set the rig up for it.
- A new test needs a page in `guide.md`; its test fails until it has one, with every part.
- A traced run gives the same results as an untraced one: the unit tests compare both rig checks with and without tracing, and all 18 tests run through the window's controller, traced, gave run folders identical to `scripts/run_every_test.py`'s, untraced.
- Each command and reading costs a method call and a lock: about 0.2 µs on the cloud machine, so under 1 µs in a tick of the loaded loops, which make four calls every 1 ms.
- On the rig, the Signals view shows each adapter at work: whether commands reach the drive and readings come back, before any result depends on them.

## References

- Gao, J. (2026). *GUI Design: a Robot Arm Jog Panel* (MECH 410G Lecture 19), slide 26: STOP always reachable.
- Gamma, E., Helm, R., Johnson, R., & Vlissides, J. (1994). *Design Patterns*: Decorator, p. 175.
- Qt. QTextEdit, the `markdown` property: the GitHub dialect by default. https://doc.qt.io/qt-6/qtextedit.html
- Decisions 001 (the interfaces), 004 (the window), 006 (the safety layer) and 026 (the test groups).

AI usage: options researched and text drafted with Claude; I made the decisions and reviewed the text.
