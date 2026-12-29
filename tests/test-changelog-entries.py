#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the text of this repository's changelog entries.

Run: python3 tests/apply-suites.py run suite-changelog-entries

Every assertion about what a real changelog entry says is here, and no other suite declares the
changelog as an input, so an edit to it re-runs this one quick suite instead of the suites of the
tools the entries describe. A tool's suite holds the tool to a sentence; this one holds the entry to
the same sentence, reading it from that suite's constant.

An entry is found by its heading, in CHANGELOG.md or in any monthly archive beside it, so moving a
month to its archive changes no result.
"""
import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def changelogs(root=REPO):
    """CHANGELOG.md, then the monthly archives, newest first."""
    return [root / "CHANGELOG.md", *sorted(root.glob("CHANGELOG-*.md"), reverse=True)]


def sections(root=REPO):
    """Each `## ` section of the changelogs, newest first, without the rule that ends it."""
    return [part.rstrip().removesuffix("\n---").rstrip() + "\n"
            for path in changelogs(root) for part in path.read_text().split("\n## ")[1:]]


def entry(marker, root=REPO):
    """The first entry whose heading names MARKER: the heading, without its `## `, and the body."""
    for section in sections(root):
        if marker in section.partition("\n")[0]:
            return section
    raise AssertionError("no changelog entry whose heading names " + marker)


def flat(text):
    return " ".join(text.split())


def constant(suite, name):
    """The literal NAME that SUITE assigns, so both suites hold the same sentence."""
    for node in ast.parse((HERE / suite).read_text()).body:
        if isinstance(node, ast.Assign) and any(isinstance(x, ast.Name) and x.id == name for x in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(suite + " assigns no " + name)


# --- finding an entry --------------------------------------------------------------------------------

def test_an_entry_is_found_in_the_changelog_or_any_monthly_archive_and_ends_at_the_next_one(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\nhead\n\n## 2026-02-01 (new)\n\nnew body\n")
    (tmp_path / "CHANGELOG-2026-01.md").write_text(
        "# Changelog archive: 2026-01\n\n## 2026-01-02 (second)\n\nsecond body\n\n---\n\n## 2026-01-01 (first)\n\nfirst body\n")
    (tmp_path / "CHANGELOG-2025-12.md").write_text("# Changelog archive: 2025-12\n\n## 2025-12-01 (old)\n\nold body\n")
    assert entry("(new)", tmp_path) == "2026-02-01 (new)\n\nnew body\n"
    assert entry("(second)", tmp_path) == "2026-01-02 (second)\n\nsecond body\n"
    assert entry("(first)", tmp_path) == "2026-01-01 (first)\n\nfirst body\n"
    assert entry("(old)", tmp_path) == "2025-12-01 (old)\n\nold body\n"
    with pytest.raises(AssertionError, match="no changelog entry"):
        entry("second body", tmp_path)


# --- the nested-data guard ---------------------------------------------------------------------------

def test_no_sentence_in_the_nested_data_guard_entry_runs_over_25_words():
    body = entry("the nested-data guard closes three gaps").partition("\n")[2]
    long = []
    for para in re.split(r"\n\s*\n|\n\s*- ", body):
        for sentence in re.split(r"(?<=[.?!])[\"`)]*\s+(?=[A-Z*`\"(])", flat(para)):
            if len(sentence.split()) > 25:
                long.append((len(sentence.split()), sentence[:80]))
    assert long == []


# --- register clean-start ----------------------------------------------------------------------------

def test_the_clean_start_entry_says_nine_cases():
    text = entry("2026-12-19 (`register clean-start`")
    assert text.startswith("2026-12-19 (`register clean-start`"), text[:80]
    assert "nine cases" in text and "seven cases" not in text and "six cases" not in text


# --- the sandbox lock --------------------------------------------------------------------------------

def lock_entry():
    return entry("(the sandbox lock and its way back")


def test_the_lock_entry_says_the_same_about_running_sessions_as_the_tool():
    assert constant("test-sandbox-lock.py", "RUNNING") in flat(lock_entry())


def test_the_lock_entry_gives_the_next_step_for_the_hidden_process_1_refusal():
    assert constant("test-sandbox-lock.py", "STEP") in flat(lock_entry())


def test_the_action_entry_says_the_exceptions_go_in_first_and_by_which_seam():
    action = lock_entry().split("- **The lock.**")[0]
    for word in ("before the apply", "sign", "declared.sandbox.filesystem.allowRead",
                 "allowManagedReadPathsOnly", "ssh-agent.socket"):
        assert word in flat(action), word


def changelog_commands():
    """The fenced commands of the entry's tmux step."""
    blocks = re.findall(r"```sh\n(.*?)```", lock_entry(), re.S)
    lines = [l.strip() for b in blocks for l in b.splitlines() if "tmux" in l and l.strip()]
    return lines


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux not installed")
def test_the_changelogs_command_ends_a_server_that_a_new_shell_cannot_reach(tmp_path):
    """On a fixture server only: its socket folder stands in for /tmp/tmux-<uid>."""
    assert "`tmux kill-server` in a new shell is not enough" in flat(lock_entry())
    kill, check = changelog_commands()
    old = "/tmp/tmux-$(id -u)/default"
    assert old in kill and old in check, (kill, check)
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"), prefix="tx") as root:
        sock_dir = os.path.join(root, "tmux-%d" % os.getuid())
        sock = os.path.join(sock_dir, "default")
        env = {"PATH": os.environ["PATH"], "HOME": root, "TMUX_TMPDIR": root}

        def sh(cmd, **more):
            return subprocess.run(["sh", "-c", cmd], env={**env, **more}, capture_output=True, text=True, timeout=30)

        def fixture(cmd):
            out = cmd.replace(old, shlex.quote(sock))
            assert "/tmp/tmux-" not in out.replace(sock, ""), out
            return out

        p = sh("tmux -f /dev/null new-session -d -s fixture 'sleep 60'")
        assert p.returncode == 0, p.stderr
        try:
            new = os.path.join(root, "new")
            os.mkdir(new)
            assert sh("tmux kill-server", TMUX_TMPDIR=new).returncode != 0
            assert sh("tmux -S %s ls" % shlex.quote(sock)).returncode == 0, "the old server lives on"
            assert sh(fixture(kill), TMUX_TMPDIR=new).returncode == 0
            gone = sh(fixture(check), TMUX_TMPDIR=new)
            # kill-server returns before the server has ended, so ask again while it is still leaving.
            end = time.monotonic() + 10
            while "server exited" in gone.stderr and time.monotonic() < end:
                time.sleep(0.05)
                gone = sh(fixture(check), TMUX_TMPDIR=new)
            assert gone.returncode != 0 and "no server running" in gone.stderr, (gone.returncode, gone.stderr)
        finally:
            sh("tmux -S %s kill-server" % shlex.quote(sock))


def test_the_lock_entry_names_each_good_answer_of_the_tmux_check():
    for answer in constant("test-sandbox-lock.py", "GOOD_ANSWERS"):
        assert "`%s" % answer in flat(lock_entry()), answer
    assert "(No such file or directory)" in flat(lock_entry())


def test_the_lock_entry_does_not_say_that_only_later_sessions_are_affected():
    text = flat(lock_entry())
    assert not re.search(r"session started after the apply|from the next session", text), text[:200]


# --- asks --------------------------------------------------------------------------------------------

def test_the_asks_entry_states_the_fork_rule_and_the_whole_id_rule():
    text = flat(entry("2026-12-18 (`asks`"))
    assert "never marks" in text and "fork" in text, "fork rule"
    assert "leading \"-\"" in text, "id rule"
    for part in ("100 characters", "whitespace", "control character"):
        assert part in text, part


def test_the_asks_replace_entry_says_who_may_and_that_an_answer_stands():
    text = flat(entry("`asks replace`"))
    assert text.startswith("2026-12-29 ") and "nothing to do" in text
    for part in ("`asks replace <old> <new>`", "asked both", "the director", "the answer stands"):
        assert part in text, part


# --- machine-log -------------------------------------------------------------------------------------

def test_the_machine_log_entry_names_both_rows():
    text = entry("`machine-log`: the journal and unit state")
    assert "write row" in text and "grants nothing" in text and "no write row" not in text


def test_the_machine_log_entry_states_the_residual_and_the_refusals():
    # Read from the tool's own entry, found by its heading: a later entry may name the tool too. The
    # window is 4000 characters from there, on into the entries below, whichever file holds them.
    mark = "(`machine-log`:"
    every = sections()
    first = every.index(entry(mark))
    text = "\n## ".join(every[first:])
    part = text[text.index(mark):][:4000]
    assert "any unit kind" not in part
    assert "residual" in part.lower() and ".slice" in part and "dropped" in part


# --- sandbox-grants ----------------------------------------------------------------------------------

def test_the_changelog_entry_for_the_exposed_check_says_action_if_in_its_heading_and_its_text():
    head, _, body = entry("EXPOSED").partition("\n")
    assert "ACTION if" in head, head
    assert "**ACTION if" in body and "No private-layer change" not in body, body


def test_the_symlink_entry_says_the_cap_counts_names_listed_per_alternative():
    # The round's own entry, found by its heading: a later entry above it must not move the check onto that one.
    text = flat(entry("`sandbox-grants check` follows symlinks a glob matches"))
    assert "2000 entries" not in text and "matches more than 2000" not in text
    assert "2000 names" in text and "alternative" in text


def test_no_changelog_says_that_no_unreadable_source_leaves_the_run_clean():
    for path in changelogs():
        assert "No unreadable source leaves the run clean." not in path.read_text(), path.name


def test_the_entry_for_the_folders_not_checked_names_the_file_that_lists_them():
    assert "~/.dotlocal/sandbox-grants/skip" in entry("skips the folders a domain lists")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
