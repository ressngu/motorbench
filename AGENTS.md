# Instructions for coding agents

motorbench is test software for characterizing brushless motors, written as the MECH 410G term project at UBC. It runs 16 characterization tests and 2 rig checks on a simulated ODrive BotWheel, saves each run as a folder, and builds a datasheet from the folders. Version 1.0.0 was released on 2026-12-10, and version 1.1.0, with the post-release audit's fixes, on 2026-12-13. Version 1.2.0 followed on 2026-12-15 with the fixes for F97 to F109. Version 1.3.0 on 2026-12-15 adds motor units, saved-run review and session restoration, readiness and operator guidance (decisions 035 to 038), and fixes F112. The v1.3.1 patch addresses F113 to F125 from the review of v1.3.0. The physical rig follows in January 2027 (`docs/hardware-phase.md`). Every result must be one its owner can cite and defend, so correctness and evidence come before speed.

## Where things are

- `src/motorbench/`: the package. `interfaces.py` holds the eight abstract device classes, `sim.py` the simulated bench, `safety.py` the safety layer, `run_folder.py` the run folders and `datasheet.py` the datasheet. Each test has its own module, such as `torque_constant.py`. The window is `app.py`, `controller.py` and `signal_diagram.py`, and its guide is `guide.md` with `guide_figures/`. Motor and rig files are in `motor_files/` and `rig_files/`.
- `tests/unit/`: unit tests, with the window (`test_app.py`), document (`test_docs.py`, `test_guide.py`), architecture and script tests. `tests/sil/`: software-in-the-loop tests, each checking a test on the simulator against the model's truth. `tests/data/`: run folders saved by v0.25.0, which must stay readable.
- `docs/`: `decisions/` (decision records and their index), `audit.md` (findings, results and log), `conventions.md`, `uncertainty.md`, `references.md`, `run-folders.md`, `timing.md`, `failure-modes.md`, `architecture.md`, `user-manual.md`, `hardware-phase.md` and `sprints.md`.
- `scripts/run_every_test.py` makes a run folder for every test at its defaults, and `scripts/guide_figures.py` copies their plots into the guide.

## Commands

From the repository folder, after `uv sync`:

```
uv run ruff check
uv run ruff format
uv run mypy
uv run pytest --cov
uv run python scripts/run_every_test.py runs/<name>
```

Branch coverage must stay at or above 85%. CI runs the same checks on Ubuntu and Windows, and both checks are required to merge.

## Rules for every change

1. Each change gets its own branch, `ress/<feature>`, made from an up-to-date `main`. Nothing is committed to `main` directly; the course requires a branch and a pull request for every change.
2. Before a commit, `ruff check`, `ruff format --check`, `mypy` and `pytest` pass. A change that should not move a result is checked by making all 18 run folders and comparing them with the previous version's, byte for byte (the `check-results` skill). A change that moves a result states by how much and why.
3. Commit, push and open the pull request only when Ress asks. Never merge, tag, release, force-push, rewrite history or delete a branch without his explicit instruction in the conversation.
4. A pull request has an imperative title that states what changes, and a concise description in the form of the earlier ones: a line naming its findings and decisions, `## Changes`, `## Evidence`, then the AI usage line. Give Ress the title and description as raw Markdown in a code block. Pull requests are squash-merged.
5. A release bumps its version in its feature pull request (`pyproject.toml`, `src/motorbench/__init__.py` and the README), is tagged `vX.Y.Z` at its merge commit, and gets release notes. Changes to repository tooling or agent instructions alone need no version.
6. Every file notes AI involvement: at the end of the module docstring in Python, on the last line of a document, and in a comment at the top of other files. Name the model and the tool actually used, such as "AI usage: drafted with GPT-6 in Codex; reviewed and edited by me." or "drafted with Claude". Decision records and the audit use "AI usage: options researched and text drafted with <model and tool>; I made the decisions and reviewed the text." When a file's line already names another tool, add this one to it rather than replacing it. Pull requests end with the AI usage line and carry no other attribution, and a squash commit carries its own pull request's line (audit F111). A release adds its row to the README's AI usage table.
7. Keep the repository about the course project. Any later use of the rig is "continued development after graduation".

## Research and evidence

- Each test method cites the paper and section it follows, in its module docstring, its decision record, the guide and `docs/references.md`. A new source goes into `references.md`, and each test comment names its paper, section or decision.
- Results carry 95% intervals, computed as `docs/uncertainty.md` describes. Quantities follow `docs/conventions.md`: peak phase current, line-to-line back-EMF amplitude, phase-to-neutral resistance and inductance, and SI units inside the code.
- A plot shows what was measured, and a fit only where degrees of freedom are left over; a curve with as many terms as points tests nothing (audit F47).
- When Ress delegates a decision, choose what is best practice in the research literature on motor characterization, and cite it.
- Tests in `tests/unit/test_docs.py` check that the documents match the code. Change both together.

## Decision records and the audit

- An accepted decision record is not rewritten. A correction or addition is a dated note, "(Added YYYY-MM-DD: ...)", or a section titled "### ... (added YYYY-MM-DD, ...)". The index in `docs/decisions/README.md` counts them, and a test checks the count.
- A new finding goes into the findings table of `docs/audit.md` with the next ID (F49 onward), its areas, severity (S1 to S4), priority (P0 to P2), status and evidence, and the log gets a line for the pull request that fixes it. When test functions are added or removed, the counts in TST-1 are updated.
- A mistake in an earlier change is recorded as a finding, not hidden.

## Text in the program and the documents

- Formal register: no "you" or "your", no contractions, complete sentences, few colons. `tests/unit/test_guide.py` enforces this for the guide.
- The guide writes constants with subscripts, such as K<sub>t</sub>, and links each source and decision.

AI usage: drafted with Claude and GPT-6 in Codex; reviewed and edited by me.
