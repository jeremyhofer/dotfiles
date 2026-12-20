#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for mutant-text-check, which refuses a mutant whose planted text is gone from its tool,
and the check itself on this repository's own mutants (`tests/mutants.map`).

Run: python3 tests/apply-suites.py run suite-mutant-text-check
 or: uv run --script tests/test-mutant-text-check.py [-k <pattern>]

THE GATE. `test_every_mutant_of_this_repository_names_text_in_its_tool` runs the check on this
repository, so a commit that removes a mutant's text from its tool, or adds a mutant test with no
map line, fails here, in the fast tier, and not a day later in the nightly mutant run.

THE CLAIMS. Each case builds a scratch repository (a tool, a test file, a map) and runs the real
check on it. A planted defect must exit 1 naming the test file, the mutant and the tool; a clean
twin must exit 0. Each refusal was seen to fail against a copy of the check with that check planted
out (MUTANT_TEXT_CHECK_TOOL points the suite at such a copy): the count test removed, the `once`
bound removed, the empty-line test removed, the unmapped scan removed, the unread listing removed.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = Path(os.environ.get("MUTANT_TEXT_CHECK_TOOL") or ROOT / "private_dot_local/bin/executable_mutant-text-check")


def check(root, *args):
    return subprocess.run([sys.executable, "-I", str(TOOL), "--root", str(root), *map(str, args)],
                          capture_output=True, text=True)


class Repo:
    """A scratch repository: `tool.py` and `tests/`, with the map written by `map()`."""

    def __init__(self, base):
        self.root = base
        (base / "tests").mkdir()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        return path

    def map(self, *lines):
        self.write("tests/mutants.map", "# a comment\n\n" + "".join(line + "\n" for line in lines))

    def run(self, *args):
        return check(self.root, *args)


LIST_LINE = "tests/test-tool.py tool.py list MUTANTS name={0} find={2} count=once"

TOOL_TEXT = """\
def gate(n):
    if n < 3:
        return "refused"
    return "ok"
"""


def list_test(*finds):
    """A test file whose MUTANTS list holds one mutant per find."""
    rows = "".join('    ("m%d", "breaks %d", %r, "pass", "test_x"),\n' % (i, i, f) for i, f in enumerate(finds))
    return "MUTANTS = [\n%s]\n\ndef make_mutant(find, replace):\n    pass\n" % rows


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path)
    r.write("tool.py", TOOL_TEXT)
    return r


# --- the list form -------------------------------------------------------------------------------

def test_a_mutant_whose_text_is_in_its_tool_passes(repo):
    repo.write("tests/test-tool.py", list_test("if n < 3:", 'return "refused"'))
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "2 mutants in 1 test files: 2 read, 0 failing, 0 not read" in r.stdout, r.stdout


def test_a_stale_mutant_fails_naming_the_test_file_the_mutant_and_the_tool(repo):
    repo.write("tests/test-tool.py", list_test("if n < 3:", "if n <= 3:"))
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 1, r.stdout + r.stderr
    stale = [line for line in r.stdout.splitlines() if line.startswith("STALE")]
    assert len(stale) == 1, r.stdout
    assert "tests/test-tool.py:3:" in stale[0] and "mutant m1" in stale[0] and "tool.py" in stale[0], stale[0]
    assert "'if n <= 3:'" in stale[0], "the line shows the text it looked for: " + stale[0]


def test_a_tool_edit_that_removes_a_mutants_text_makes_it_stale(repo):
    """The case the check exists for: the test is unchanged, the tool moved on."""
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.map(LIST_LINE)
    assert repo.run().returncode == 0
    repo.write("tool.py", TOOL_TEXT.replace("if n < 3:", "if n < LIMIT:"))
    r = repo.run()
    assert r.returncode == 1 and "STALE tests/test-tool.py:2: mutant m0" in r.stdout, r.stdout


def test_text_twice_fails_a_once_line_and_passes_a_some_line(repo):
    repo.write("tool.py", TOOL_TEXT + "def again(n):\n    if n < 3:\n        return 0\n")
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 1 and "AMBIGUOUS tests/test-tool.py:2: mutant m0: its text occurs 2 times" in r.stdout, r.stdout
    repo.map(LIST_LINE.replace("count=once", "count=some"))
    r = repo.run()
    assert r.returncode == 0, r.stdout


HELPER_BUILT = """\
        def _off(name):
            return (name, "off", "def %s(" % name, "x", "test_x")

        MUTANTS = [
            ("lit", "a literal", "if n < 3:", "pass", "test_x"),
            _off("gate"),
            _off("other"),
        ]
        MUTANTS += [("late", "added later", 'return "ok"', "pass", "test_x")]
        MUTANTS.append(_off("third"))

        def make_mutant(find, replace):
            pass
        """


def test_a_mutant_built_by_a_helper_is_listed_by_name_with_the_count_and_does_not_fail(repo):
    repo.write("tests/test-tool.py", HELPER_BUILT)
    repo.map(LIST_LINE + " unread=3")
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not read without running code (3)" in r.stdout, r.stdout
    assert 'tests/test-tool.py:6: _off("gate")' in r.stdout and 'tests/test-tool.py:7: _off("other")' in r.stdout, r.stdout
    assert 'tests/test-tool.py:10: MUTANTS.append(_off("third"))' in r.stdout, r.stdout
    assert "5 mutants in 1 test files: 2 read, 0 failing, 3 not read" in r.stdout, r.stdout


@pytest.mark.parametrize("declared,found", [(0, 3), (2, 3), (4, 3)])
def test_an_unread_count_that_differs_from_the_map_fails_naming_both_counts(repo, declared, found):
    """A new mutant the check cannot read must change a number in the map, where a reviewer sees it;
    no unread= at all is a count of 0."""
    repo.write("tests/test-tool.py", HELPER_BUILT)
    repo.map(LIST_LINE + (" unread=%d" % declared if declared else ""))
    r = repo.run()
    assert r.returncode == 1, r.stdout + r.stderr
    assert ("UNREAD-COUNT tests/test-tool.py: tests/mutants.map says %d mutant(s) the check cannot read, "
            "and it found %d" % (declared, found)) in r.stdout, r.stdout


def test_unread_counts_sum_over_a_test_files_lines(repo):
    repo.write("tests/test-tool.py", textwrap.dedent(HELPER_BUILT) + '\nmutant(1, "c", "if n < 3:", "x")\nmutant(1, "d", NAME, "x")\n')
    repo.map(LIST_LINE + " unread=2", "tests/test-tool.py tool.py call mutant name={1} find={2} count=once unread=2")
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    repo.map(LIST_LINE + " unread=3", "tests/test-tool.py tool.py call mutant name={1} find={2} count=once unread=2")
    r = repo.run()
    assert r.returncode == 1 and "says 5 mutant(s) the check cannot read, and it found 4" in r.stdout, r.stdout


def test_a_list_that_is_not_a_literal_is_listed_not_skipped(repo):
    repo.write("tests/test-tool.py", "MUTANTS = build()\n")
    repo.map(LIST_LINE + " unread=1")
    r = repo.run()
    assert r.returncode == 0 and "tests/test-tool.py:1: build()" in r.stdout, r.stdout
    assert "1 not read" in r.stdout, r.stdout


# --- the call and sh forms -----------------------------------------------------------------------

def test_the_call_form_reads_each_call_of_the_helper(repo):
    repo.write("tests/test-tool.py", """\
        def mutant(tmp, name, anchor, inserted):
            pass

        def test_a(tmp):
            mutant(tmp, "a", "def gate(n):\\n", "    return 1\\n")

        def test_b(tmp):
            mutant(tmp, "b", "def gone(n):\\n", "    return 1\\n")
        """)
    repo.map("tests/test-tool.py tool.py call mutant name={1} find={2} count=once")
    r = repo.run()
    assert r.returncode == 1, r.stdout
    assert "STALE tests/test-tool.py:8: mutant b" in r.stdout and "mutant a" not in r.stdout, r.stdout
    assert "2 mutants in 1 test files: 2 read, 1 failing" in r.stdout, r.stdout


def test_the_sh_form_reads_each_call_line_and_its_template(repo):
    repo.write("tool.sh", "bad tree \"dirty\"\nbad origin \"behind\"\n")
    repo.write("tests/test-tool.sh", """\
        mutant() {
          sed "s/bad $2 /: /g" tool.sh > copy
        }
        mutant "dirty tree" tree --skip-tests
        mutant "a gone check" changelog --skip-tests
        # mutant "a comment" nothing
        mutants_seen=1
        mutant "a variable" "$tag"
        """)
    repo.map("tests/test-tool.sh tool.sh sh mutant name={0} find='bad {1} ' count=some unread=1")
    r = repo.run()
    assert r.returncode == 1, r.stdout
    assert "STALE tests/test-tool.sh:5: mutant a gone check: its text is not in tool.sh: 'bad changelog '" in r.stdout, r.stdout
    assert 'tests/test-tool.sh:8: mutant "a variable" "$tag"' in r.stdout, "a word holding $ is listed: " + r.stdout
    assert "3 mutants in 1 test files: 2 read, 1 failing, 1 not read" in r.stdout, r.stdout


# --- the map -------------------------------------------------------------------------------------

def test_a_file_that_defines_a_mutant_helper_with_no_map_line_fails(repo):
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.write("tests/test-new.py", "def make_mutant(find, replace):\n    pass\n")
    repo.write("tests/test-new.sh", "mutant() {\n  :\n}\n")
    repo.write("tests/test-plain.py", "def test_runs_without_mutants():\n    pass\n")
    # A fixture whose text holds a helper's definition, on lines of their own: not a helper.
    repo.write("tests/test-fixture.py", 'FIXTURE = """\ndef make_mutant(find):\n    pass\nMUTANTS = []\n"""\n')
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 1, r.stdout
    unmapped = [line for line in r.stdout.splitlines() if line.startswith("UNMAPPED")]
    assert unmapped == ["UNMAPPED tests/test-new.py: it defines a mutant helper and has no line in tests/mutants.map",
                        "UNMAPPED tests/test-new.sh: it defines a mutant helper and has no line in tests/mutants.map"], r.stdout


def test_a_none_line_with_its_reason_answers_for_a_file(repo):
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.write("tests/test-data.py", "def mutate_data(d):\n    pass\n\ndef make_mutant_record():\n    pass\n")
    repo.map(LIST_LINE, "tests/test-data.py none it plants faults in data, not in a tool")
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    repo.map(LIST_LINE, "tests/test-data.py none")
    r = repo.run()
    assert r.returncode == 2 and "a `none` line gives its reason" in r.stderr, r.stderr


def test_a_line_that_finds_no_mutant_fails(repo):
    repo.write("tests/test-tool.py", "CASES = [(1, 2)]\n\ndef make_mutant(find, replace):\n    pass\n")
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 1 and "EMPTY tests/mutants.map:3: no list 'MUTANTS' in tests/test-tool.py" in r.stdout, r.stdout


@pytest.mark.parametrize("line,why", [
    ("tests/test-gone.py tool.py list MUTANTS name={0} find={2} count=once", "no test file tests/test-gone.py"),
    ("tests/test-tool.py gone.py list MUTANTS name={0} find={2} count=once", "no tool gone.py"),
    ("tests/test-tool.py tool.py table MUTANTS name={0} find={2} count=once", "form 'table'"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find={2} count=twice", "count 'twice'"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find=text count=once", "names no field"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find={2}", "want <test> <tool>"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find={2} cnt=once", "want name=, find= and count="),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find={2} count=once unread=-1", "unread='-1': want a count"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find={2} count=once unread=1 unread=1", "want <test> <tool>"),
    ("tests/test-tool.py tool.py list MUTANTS name={0} find='{2} count=once", "No closing quotation"),
])
def test_a_malformed_map_line_is_a_usage_error(repo, line, why):
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.map(line)
    r = repo.run()
    assert r.returncode == 2 and why in r.stderr, r.stderr


def test_no_map_is_a_usage_error(repo):
    r = repo.run()
    assert r.returncode == 2 and "cannot read the map" in r.stderr, r.stderr


def test_a_test_file_that_does_not_parse_is_a_usage_error(repo):
    repo.write("tests/test-tool.py", "MUTANTS = [\n")
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 2 and "does not parse" in r.stderr, r.stderr


def test_the_map_option_names_another_map(repo):
    repo.write("tests/test-tool.py", list_test("if n < 3:"))
    repo.write("elsewhere/my.map", LIST_LINE + "\n")
    r = repo.run("--map", repo.root / "elsewhere/my.map")
    assert r.returncode == 0 and "1 mutants in 1 test files: 1 read" in r.stdout, r.stdout + r.stderr


# --- it reads; it runs nothing ---------------------------------------------------------------------

def test_the_check_imports_no_test_file_and_starts_no_tool(repo):
    marker = repo.root / "ran"
    repo.write("tool.py", "#!/usr/bin/env python3\nopen(%r, 'w').write('tool')\nif n < 3:\n    pass\n" % str(marker))
    (repo.root / "tool.py").chmod(0o755)
    repo.write("tests/test-tool.py", "open(%r, 'w').write('test')\n" % str(marker) + list_test("if n < 3:"))
    repo.map(LIST_LINE)
    r = repo.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert not marker.exists(), "the check ran " + marker.read_text()


# --- the gate on this repository --------------------------------------------------------------------

def test_every_mutant_of_this_repository_names_text_in_its_tool():
    r = check(ROOT)
    assert r.returncode == 0, "mutant-text-check on this repository:\n" + r.stdout + r.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, *sys.argv[1:]]))


def test_help_prints_the_map_line_forms(tmp_path):
    p = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True)
    assert p.returncode == 0
    for form in ("<test file> <tool> <form> <selector> name=<template> find=<template> count=once|some [unread=N]",
                 "<test file> none <reason>...", "list   a module-level Python list", "call   every call",
                 "sh     every line of a shell file", "count=once", "UNREAD-COUNT"):
        assert form in p.stdout, form
