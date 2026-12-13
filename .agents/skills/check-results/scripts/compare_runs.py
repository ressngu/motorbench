"""Compare two folders of run folders, test by test, byte for byte.

Usage: python compare_runs.py <old runs> <new runs>

Each run folder is matched by the test named in its run.json. Every CSV
and JSON file except run.json, whose time stamps and commit always
differ, must be byte-identical. Prints each difference, then
"identical" or "not identical", and exits with 0 or 1.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import json
import sys
from pathlib import Path


def runs_by_test(root: Path) -> dict[str, Path]:
    """Map each test's name to its run folder under root."""
    found = {}
    for run_json in sorted(root.glob("*/run.json")):
        info = json.loads(run_json.read_text(encoding="utf-8"))
        found[info["test"]] = run_json.parent
    return found


def main() -> int:
    """Compare the two folders named on the command line."""
    old, new = runs_by_test(Path(sys.argv[1])), runs_by_test(Path(sys.argv[2]))
    same = bool(old)
    for test, old_folder in old.items():
        new_folder = new.get(test)
        if new_folder is None:
            print("missing", test)
            same = False
            continue
        for path in sorted(old_folder.iterdir()):
            if path.suffix not in (".csv", ".json") or path.name == "run.json":
                continue
            other = new_folder / path.name
            if not other.exists() or path.read_bytes() != other.read_bytes():
                print("differs", test, path.name)
                same = False
    for test in sorted(set(new) - set(old)):
        print("new", test)
    print("identical" if same else "not identical")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
