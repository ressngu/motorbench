# Test data

`runs-0.25.0/` holds the 18 runs that `scripts/run_every_test.py` saved at v0.25.0, one of each test, on the simulated BotWheel with seed 1: each run's `run.json` and `summary.json` whole, and each CSV file cut to its header. `tests/unit/test_run_folders.py` checks that they still read as `docs/run-folders.md` describes, and that the datasheet and the lookups still read them (audit item DAT-2).

They were made on the audit's cloud computer, with Python 3.13 and outside a git checkout, so their `python_version` is 3.13.18 and their `git_commit` is `unknown`. Leave them as saved: they stand for runs already on disk. When the format changes, add the new version's runs beside them rather than replacing them.

AI usage: drafted with Claude; reviewed and edited by me.
