---
name: check-results
description: Check that a change to motorbench leaves every test's results as they were, by making all 18 run folders and comparing them byte for byte with the previous version's. Use after changing an analysis, the simulator, a plot or the run folders.
---

# Check the results

The simulated runs at their defaults are deterministic, so a change that should not move a result must leave every summary and CSV byte-identical. This check has been run for every such change since v0.21.0, and the report's numbers depend on it.

1. **The previous version's runs.** If `runs/<previous version>` does not exist, make it from that version's tag in a temporary worktree:
   ```
   git worktree add ../motorbench-previous vX.Y.Z
   cd ../motorbench-previous
   uv run python scripts/run_every_test.py ../motorbench/runs/vX.Y.Z
   cd ../motorbench
   git worktree remove ../motorbench-previous
   ```
2. **This branch's runs.** `uv run python scripts/run_every_test.py runs/<feature>`. It takes several minutes, prints each test's time and result, and writes `datasheet.md`.
3. **Compare.** `uv run python .agents/skills/check-results/scripts/compare_runs.py runs/<previous version> runs/<feature>`. It compares each test's summary and every CSV byte for byte (`run.json` differs in its time stamps and commit, so it is left out) and prints `identical` or each file that differs.
4. **Report.** In the pull request's Evidence section: "All 18 run folders' results and CSVs are identical to vX.Y.Z's." If a result moves on purpose, give the old and new values, by how much and why, and update `docs/audit.md` (RES-3), the guide's simulated results, and any number the report quotes.
5. **Plots.** Plots are not compared byte for byte; open each changed `plot.png` and check its scale, centring, labels and fit lines against the guide's caption and the method's source.

AI usage: drafted with Claude; reviewed and edited by me.
