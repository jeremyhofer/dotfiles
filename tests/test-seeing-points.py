#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Holds two pages together: each configuration point with an entry in private-layer.md's part "Seeing
each point at work" also stands in the seams table of architecture.md. It compares names only. An entry
is a `####` heading in that part, and its name is the heading's first backticked word.

Run: python3 tests/apply-suites.py run test-seeing-points.py"""
import re
import sys
from pathlib import Path

REFERENCE = Path(__file__).resolve().parent.parent / "docs" / "reference"


def part(page, title):
    """The text under the heading line TITLE, up to the next heading of its level or above."""
    level = len(title.split()[0])
    found = re.split(r"(?m)^%s$" % re.escape(title), (REFERENCE / page).read_text())
    if len(found) != 2:
        sys.exit("%s: no one heading %r" % (page, title))
    return re.split(r"(?m)^#{1,%d} " % level, found[1])[0]


def main():
    entries = re.findall(r"(?m)^#### [^`\n]*`([^`]+)`", part("private-layer.md", "### Seeing each point at work"))
    if not entries:
        sys.exit("private-layer.md: the part has no entry")
    table = "\n".join(line for line in part("architecture.md", "## Seams: how a domain plugs in").split("\n")
                      if line.startswith("|"))
    missing = [name for name in entries if "`%s`" % name not in table]
    if missing:
        sys.exit("architecture.md: the seams table does not name: %s" % ", ".join(missing))
    print("OK: the seams table names all %d points that have an entry" % len(entries))


if __name__ == "__main__":
    main()
