#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the start file, home/.chezmoitemplates/claude-start-file.md: the numbered rules every Claude Code
session loads, and the startFile* chezmoi data that fills and switches its lines. home/dot_claude/CLAUDE.md.tmpl,
the source of ~/.claude/CLAUDE.md, includes it and nothing else.

Run: python3 tests/apply-suites.py run suite-start-file
 or: uv run --script tests/test-start-file.py [-k <pattern>]

What is held:

* With no data set, lines 14 and 33 stay out, line 3 names no folder, and every other line is there.
* Each value reaches its own line and no other.
* Switching off any one line removes that line alone, and a heading only with its last line.
* The import of the machine's own rules is there unless startFileImport is false, and changes no line.
* A number no line has fails the render, so a typo cannot leave a line loaded unnoticed.
* The rendered ~/.claude/CLAUDE.md is the base's marker line, then the start file with the machine's import.
* The old standards files are gone from the source, and nothing imports them or the tool lists.
* Regenerating the config writes each default and keeps each value.
* The render with every line on and home-sized values filled in is at most 12,000 characters.

Skips where chezmoi is not installed.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")
LAST = 33
FULL = {
    "startFileDecisionsDir": '"~/work/decisions/"',
    "startFileOwnReposDir": '"~/work/mine/"',
    "startFileMemoryOff": "true",
    "startFileImport": "false",
}
LIMIT = 12000                   # characters, as rendered with every line on
# Values as long as a home machine's: the longest the four fills are likely to be.
HOME_SIZED = FULL | {
    "startFileDecisionsDir": '"/home/someone/Devel/internal/records/docs/decisions/"',
    "startFileOwnReposDir": '"/home/someone/Devel/mine/"',
    "startFileImport": "true",
}
IMPORT = f"@{Path.home()}/.dotlocal/claude/CLAUDE.md"

pytestmark = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")


def chezmoi(tmp, data, *args, stdin=None):
    """Run chezmoi against this source with a scratch config and state, holding `data` as TOML."""
    config = tmp / "chezmoi.toml"
    lines = [f"    {key} = {value}" for key, value in data.items()]
    config.write_text("\n".join(["[data]", *lines, ""]))
    command = [CHEZMOI, "--config", str(config), "--source", str(chezmoi_source(ROOT, __file__)),
               "--persistent-state", str(tmp / "state.db"), *args]
    return subprocess.run(command, input=stdin, capture_output=True, text=True)


def render(tmp, data):
    done = chezmoi(tmp, data, "execute-template", '{{ template "claude-start-file.md" . }}')
    assert done.returncode == 0, done.stderr
    return done.stdout


TARGET = ROOT / source_path("dot_claude") / "CLAUDE.md.tmpl"
MARKER = "<!-- dotfiles-base: ~/.claude/CLAUDE.md -->\n"


def render_target(tmp, data):
    """What chezmoi writes to ~/.claude/CLAUDE.md, rendered from the target's own source."""
    done = chezmoi(tmp, data, "execute-template", stdin=TARGET.read_text())
    assert done.returncode == 0, done.stderr
    return done.stdout


def rules(text):
    """Each numbered line's whole text, by number."""
    found = {}
    for part in re.split(r"\n(?=\d+\. |\n)", text):
        match = re.match(r"(\d+)\. ", part)
        if match:
            found[int(match.group(1))] = part.rstrip("\n")
    return found


def headings(text):
    return re.findall(r"^\*\*(.+)\*\*$", text, re.M)


def test_no_data_leaves_out_what_needs_a_value(tmp_path):
    text = render(tmp_path, {})
    assert sorted(rules(text)) == [n for n in range(1, LAST + 1) if n not in (14, LAST)]
    assert rules(text)[3].endswith("if it has any.")
    assert "Before you finish" not in headings(text)


def test_every_value_set_gives_every_line(tmp_path):
    text = render(tmp_path, FULL)
    assert sorted(rules(text)) == list(range(1, LAST + 1))
    assert "`~/work/decisions/`" in rules(text)[3]
    assert "`~/work/mine/`" in rules(text)[14]
    assert text.count("~/work/") == 2


@pytest.mark.parametrize("data", [{}, FULL])
def test_the_text_is_clean(tmp_path, data):
    text = render(tmp_path, data)
    assert "{{" not in text and "<no value>" not in text
    assert "\n\n\n" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("data", [{}, {"startFileImport": "true"}])
def test_the_import_is_the_last_line_unless_switched_off(tmp_path, data):
    text = render(tmp_path, data)
    assert text.endswith(f"\n\n{IMPORT}\n")
    assert text.count("@") == 1


def test_switching_the_import_off_removes_it_alone(tmp_path):
    values = {key: value for key, value in FULL.items() if key != "startFileImport"}
    assert render(tmp_path, values) == f"{render(tmp_path, FULL)}\n{IMPORT}\n"
    assert "@" not in render(tmp_path, FULL)


def test_the_goal_replaces_line_4_alone(tmp_path):
    before, after = (rules(render(tmp_path, data)) for data in
                     (FULL, FULL | {"startFileGoal": '"Give the result first."'}))
    assert after[4] == "4. Give the result first."
    assert [n for n in before if before[n] != after[n]] == [4]


@pytest.mark.parametrize("number", range(1, LAST + 1))
def test_one_line_switched_off_removes_that_line_alone(tmp_path, number):
    before = render(tmp_path, FULL)
    after = render(tmp_path, FULL | {"startFileSkip": f"[{number}]"})
    expected = rules(before)
    del expected[number]
    assert rules(after) == expected
    gone = set(headings(before)) - set(headings(after))
    assert gone == ({"Before you finish"} if number == LAST else set())


@pytest.mark.parametrize("number", range(1, LAST + 1))
def test_one_line_left_alone_keeps_its_own_heading_and_no_other(tmp_path, number):
    full = render(tmp_path, FULL)
    own = headings(full[:full.index(f"\n{number}. ")])[-1]
    others = [n for n in range(1, LAST + 1) if n != number]
    text = render(tmp_path, FULL | {"startFileSkip": str(others)})
    assert headings(text) == [own]
    assert list(rules(text)) == [number]
    assert "\n\n\n" not in text


@pytest.mark.parametrize("number", [0, LAST + 1])
def test_a_number_no_line_has_fails(tmp_path, number):
    done = chezmoi(tmp_path, {"startFileSkip": f"[{number}]"}, "execute-template",
                   '{{ template "claude-start-file.md" . }}')
    assert done.returncode != 0
    assert f"startFileSkip names line {number}" in done.stderr


def test_the_target_is_the_marker_then_the_start_file_and_its_import(tmp_path):
    text = render_target(tmp_path, {})
    assert text == MARKER + render(tmp_path, {})
    assert text.endswith(f"\n\n{IMPORT}\n")
    assert sorted(rules(text)) == [n for n in range(1, LAST + 1) if n not in (14, LAST)]


def test_the_target_follows_the_machines_values(tmp_path):
    text = render_target(tmp_path, FULL)
    assert text == MARKER + render(tmp_path, FULL)
    assert sorted(rules(text)) == list(range(1, LAST + 1))
    assert "@" not in text


def test_the_target_holds_no_other_text():
    lines = [line for line in TARGET.read_text().splitlines() if line.strip()]
    assert lines == [MARKER.strip(), '{{ template "claude-start-file.md" . -}}']


def test_nothing_imports_the_retired_standards_or_the_tool_lists():
    assert not (ROOT / source_path("dot_claude") / "standards").exists()
    import_line = re.compile(r"^@.*$", re.M)
    for text in (TARGET.read_text(), (ROOT / source_path(".chezmoitemplates") / "claude-start-file.md").read_text()):
        for found in import_line.findall(text):
            assert found.endswith(".dotlocal/claude/CLAUDE.md"), found


LEAST_ACCESS = "Give a session, a seat, a service or a tool only the access its work needs."
LISTENS = "He sometimes listens to replies read aloud, in the Claude app on his phone."


def flat(rule):
    """A rule's text on one line, its wrapping undone."""
    return " ".join(rule.split())


def test_line_15_states_least_access_before_its_bullets(tmp_path):
    rule = flat(rules(render(tmp_path, FULL))[15])
    assert LEAST_ACCESS in rule and rule.index(LEAST_ACCESS) < rule.index("- A session can run"), rule


def test_line_30_says_he_sometimes_listens_before_the_tables_rule(tmp_path):
    rule = flat(rules(render(tmp_path, FULL))[30])
    assert LISTENS in rule and rule.index(LISTENS) < rule.index("Don't use tables"), rule


DECISION = "Put it to him in the decision form of skill `handing-over-work`."
ONE_TOPIC = ("Put one topic in a message, and give a plan's specifics in full. "
             "A choice, a goals page and a register review take the decision form.")


@pytest.mark.parametrize("number, words", [(5, DECISION), (30, ONE_TOPIC)])
def test_a_line_sends_a_decision_to_its_form(tmp_path, number, words):
    rule = flat(rules(render(tmp_path, FULL))[number])
    assert words in rule, rule


def over(text, limit=LIMIT):
    """How many characters `text` is over `limit`: zero or less when it fits."""
    return len(text) - limit


@pytest.mark.parametrize("length, refused", [(LIMIT, False), (LIMIT + 1, True)])
def test_the_limit_refuses_one_character_over_and_passes_the_limit(length, refused):
    assert (over("x" * length) > 0) is refused


def test_the_start_file_fits_its_limit(tmp_path):
    text = render(tmp_path, HOME_SIZED)
    assert sorted(rules(text)) == list(range(1, LAST + 1)), "every line must be on for this measure"
    assert over(text) <= 0, (f"the start file renders {len(text)} characters with every line on, "
                             f"{over(text)} over the limit of {LIMIT}: cut a line, do not raise the limit")


def regenerate(tmp, data):
    base = {"domain": '"personal"', "overlayRepo": '""', "dpi": '"120"'}
    done = chezmoi(tmp, base | data, "execute-template", "--init", "--no-tty",
                   stdin=(ROOT / source_path(".chezmoi.toml.tmpl")).read_text())
    assert done.returncode == 0, done.stderr
    return [line.strip() for line in done.stdout.splitlines()]


def test_regenerating_the_config_writes_the_defaults(tmp_path):
    lines = regenerate(tmp_path, {})
    for expected in ("startFileSkip = []", 'startFileGoal = ""', 'startFileDecisionsDir = ""',
                     'startFileOwnReposDir = ""', "startFileMemoryOff = false",
                     "startFileImport = true"):
        assert expected in lines


def test_regenerating_the_config_keeps_the_values(tmp_path):
    values = FULL | {"startFileSkip": "[7, 28]", "startFileGoal": '"Give the result first."'}
    lines = regenerate(tmp_path, values)
    for key, value in values.items():
        assert f"{key} = {value}" in lines


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
