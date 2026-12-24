#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for the help text of `fleet-canonicals` (private_dot_local/bin/executable_fleet-canonicals): the
forms that print it on stdout, and an unknown word that prints it on stderr and exits 2.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-help.py
 or: uv run --script tests/test-fleet-canonicals-help.py [-k <pattern>]

WHY THIS SUITE IS SEPARATE: the help text is pinned whole (by SHA-256 and line count), so a change to
it must fail at commit, not at landing. tests/test-fleet-canonicals.py is declared slow in
tests/coverage.map and the commit hook runs only the fast tier, so a pin held there let a changed help
pass its own commits and fail only at landing. This suite is fast and maps to the tool's file, so the
hook refuses a help change until the pin follows it.

The tool runs as a process, by its path, with HOME pointed at $TMPDIR; no fixture world is needed.
FLEET_CANONICALS_TOOL points the suite at a modified copy of the tool.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "private_dot_local" / "bin"
TOOL = Path(os.environ.get("FLEET_CANONICALS_TOOL") or BIN / "executable_fleet-canonicals")


def chk(cond, label, detail=""):
    """One check: its label is the assertion message, with what the tool printed after it."""
    assert cond, "%s: %s" % (label, detail) if detail != "" else label


USAGE_SHA256 = "6551b7dd15454b03e61941bd0bf288ff8a0f4dcd20b0e9de2251c2ff412f0081"


def _help_run(*args):
    """The tool with these arguments, stdout and stderr kept apart."""
    p = subprocess.run([str(TOOL), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, env=dict(os.environ, HOME=os.environ.get("TMPDIR") or "/tmp"), timeout=60)
    return p.returncode, p.stdout, p.stderr


def test_help_forms_print_the_usage_on_stdout():
    # Help is a request, so its text is the output: stdout, nothing on stderr, exit 0. No argument, an empty
    # one, `help`, `-h` and `--help` are the same request, and anything after the first word is ignored.
    first = _help_run("help")[1]
    chk(first.startswith("usage: fleet-canonicals <command>\n"), "help starts with the usage line",
        "help began: %r" % first[:60])
    chk(first.endswith('an empty cache is "not cached yet"\n'), "help ends with the last variable's line", "help ended: %r" % first[-80:])
    # The text itself is the interface (callers and people read it), so it is pinned whole: the digest was that
    # of the usage the bash original printed, and a deliberate change to the help updates it with the text.
    digest = hashlib.sha256(first.encode("utf-8")).hexdigest()
    chk(digest == USAGE_SHA256 and first.count("\n") == 752, "help prints the usage text the bash original printed",
        "help text differs from the pinned usage: sha256 %s, %d lines" % (digest, first.count("\n")))
    for args in ((), ("",), ("help",), ("-h",), ("--help",), ("help", "up"), ("-h", "--bogus")):
        rc, o, e = _help_run(*args)
        chk(rc == 0 and e == "" and o == first, "help form %r prints the usage on stdout, exit 0" % (args,),
            "help form %r: rc=%s stderr=%r stdout differs=%s" % (args, rc, e[:80], o != first))


def test_stage_help_names_the_way_through_a_spelling_refusal():
    # A stage-check that runs codespell refuses a real word it does not know (a file name, a term). The seat that
    # stages cannot edit the handoffs repository's word list, so the one way through it can use is the inline
    # comment on the line; the help of `stage` names it, so a refused seat need not search for it.
    usage = _help_run("help")[1]
    start = usage.index("  stage <name> <content-file>")
    block = usage[start:usage.index("\n  place ", start)]
    chk("<!-- codespell:ignore <word> -->" in block, "the help of stage names the inline codespell comment",
        "stage's help: %r" % block)


def test_handoff_check_help_names_what_the_check_cannot_see():
    # The check compares times, so it can pass an old text. Its help says when, and what to do before a start.
    usage = _help_run("help")[1]
    start = usage.index("  handoff --check <name>")
    words = " ".join(usage[start:usage.index("\n  stage <name>", start)].split())
    for part in ("It goes by times, not by the text.", "`git revert`, a branch switch or a merge",
                 "`stage` of an old text", "`handoff --set`",
                 "read the file that `handoff <name>` names"):
        chk(part in words, "the help of handoff --check says %r" % part, words)
    # `up` updates before this check; `refresh` does not, and the help says so.
    chk("`up` updates first" in words and "`refresh` updates after its check" in words,
        "the help of handoff --check names the update of each start", words)


def test_help_says_a_builder_commits_before_a_park():
    # A stream is carried past a park by its branch and commit, so staging is only the fallback.
    words = " ".join(_help_run("help")[1].split())
    chk("a builder commits its work first, or stages it where the commit fails." in words,
        "the critical level says what a builder does with its work",
        words[words.find("context-critical-pct"):][:400])


def test_an_unknown_word_prints_the_usage_on_stderr_and_exits_2():
    usage = _help_run("help")[1]
    for args in (("bogus",), ("--bogus",), ("Help",), ("status-x",), ("bogus", "up")):
        rc, o, e = _help_run(*args)
        chk(rc == 2 and o == "" and e == usage, "unknown word %r prints the usage on stderr, exit 2" % (args,),
            "unknown word %r: rc=%s stdout=%r stderr is usage=%s" % (args, rc, o[:80], e == usage))


if __name__ == "__main__":
    base = tempfile.mkdtemp(prefix="fch-basetemp-")
    try:
        sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base, *sys.argv[1:]]))
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
