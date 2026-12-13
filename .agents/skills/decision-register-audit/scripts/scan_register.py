"""List informal wording in Markdown files: contractions and "you".

Usage: python scan_register.py <file or folder> [...]

Prints each match with its file and line, then a count per file and in
all. It finds the two things the guide's register test forbids
(tests/unit/test_guide.py); tone beyond them needs a reader.

AI usage: drafted with Claude; reviewed and edited by me.
"""

import re
import sys
from pathlib import Path

INFORMAL = re.compile(
    r"\b(?:\w+n't|it's|that's|there's|what's|here's|let's|who's"
    r"|\w+'(?:ve|ll|re|d)|I'm|you|your|yours)\b",
    re.IGNORECASE,
)


def files(arguments: list[str]) -> list[Path]:
    """Expand folders into their Markdown files, sorted."""
    found: list[Path] = []
    for argument in arguments:
        path = Path(argument)
        found += sorted(path.rglob("*.md")) if path.is_dir() else [path]
    return found


def main() -> int:
    """Scan the files named on the command line."""
    total = 0
    counts = []
    for path in files(sys.argv[1:]):
        lines = path.read_text(encoding="utf-8").splitlines()
        count = 0
        for number, line in enumerate(lines, start=1):
            for match in INFORMAL.finditer(line):
                print(f"{path}:{number}: {match.group(0)}")
                count += 1
        counts.append((path, count))
        total += count
    for path, count in counts:
        if count:
            print(f"{count:4d}  {path}")
    print(f"{total} in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
