---
trigger: glob
globs: tests/**/*.py
description: How motorbench's tests are written and counted.
---

# Tests

- Each test function's name states the behaviour it checks, as a sentence, such as `test_the_angle_panel_draws_only_the_measurements`.
- A test that checks a method or a number names its paper and section, or its decision, in a comment.
- A software-in-the-loop test in `tests/sil/` runs a test on the simulator and checks its result against the model's truth with a stated tolerance; the tolerance and the cause of any known bias are in `docs/audit.md`, RES-3.
- A new test should fail on the code before the change. Check that it does.
- When test functions are added or removed, update the counts by level in `docs/audit.md`, TST-1, and the total that pytest collects.
- Each test file's module docstring ends with the AI usage line.

AI usage: drafted with Claude; reviewed and edited by me.
