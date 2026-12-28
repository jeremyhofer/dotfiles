#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the second run of the two commit guards, git-secret-scan and leak-guard, at `commit-msg`.

Run: python3 tests/apply-suites.py run suite-guards-at-commit-msg
 or: uv run --script tests/test-guards-at-commit-msg.py [-k <pattern>]

Git runs both guards at `pre-commit` before a repository's own gate, and reads the staged content again
after the last `pre-commit` hook. So what is staged while a gate runs gets into the commit. `commit-msg`
is the first event where the content is settled, and both guards read what is staged there again.

Every case makes real commits, in a scratch HOME whose global config holds the guards' entries exactly
as this repository's `dot_gitconfig` ships them, and the tools as this tree has them. The made-up token
opens nothing and is put together at run time, and the marker is from an invented vocabulary.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "private_dot_local/bin"
SHARE = ROOT / "private_dot_local/share/git-secret-scan"

TOKEN = "gh" + "p_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z5A"
MARKER = "ZZP" + "-4242"
# guard -> (a line that it refuses, what its refusal says, its entry for what is staged)
GUARDS = {
    "secret-scan": (f'token = "{TOKEN}"', "git-secret-scan: the floor's rules found", "secret-scan"),
    "leak-guard": (f"see {MARKER}", "leak-guard: BLOCKED", "publish-guard-pre-commit"),
}
both = pytest.mark.parametrize("guard", GUARDS)


class Box:
    def __init__(self, tmp):
        self.tmp = tmp
        self.home = home = tmp / "home"
        for d in (".local/bin", ".local/share/git-secret-scan", ".config/gitleaks", ".dotlocal"):
            (home / d).mkdir(parents=True)
        for tool in ("git-secret-scan", "hook-launcher", "leak-guard", "fleet-decl"):
            shutil.copy(BIN / f"executable_{tool}", home / ".local/bin" / tool)
        for tool in ("merge-filter", "rule-allowances"):
            shutil.copy(SHARE / f"executable_{tool}", home / ".local/share/git-secret-scan" / tool)
        for d in (".local/bin", ".local/share/git-secret-scan"):
            for f in (home / d).iterdir():
                f.chmod(0o755)
        shutil.copy(ROOT / "dot_config/gitleaks/floor.toml", home / ".config/gitleaks/floor.toml")
        (home / ".dotlocal/git-leak-markers").write_text("\\bZZP-[0-9]+\n")
        (home / ".dotlocal/git-leak-sensitive").write_text("hush-term\n")
        record = tmp / "mani.yaml"
        record.write_text("projects:\n  seed:\n    scope: seed\n")
        self.cfg = tmp / "gitconfig"
        self.cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                            "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
        shipped = subprocess.run(["git", "config", "--file", str(ROOT / "dot_gitconfig"), "--get-regexp",
                                  r"^hook\.(secret-scan|publish-guard-.*)\."],
                                 capture_output=True, text=True, check=True).stdout.splitlines()
        assert len(shipped) >= 8, shipped
        for line in shipped:
            key, _, value = line.partition(" ")
            self.config(key, value)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.pop("DOTFILES_MISE_SHIMS", None)
        self.env.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(self.cfg), GIT_CONFIG_NOSYSTEM="1",
                        GIT_EDITOR="true", GIT_MERGE_AUTOEDIT="no", XDG_CONFIG_HOME=str(home / "xdg"),
                        FLEET_RECORD=str(record), FLEET_DEVEL_ROOT=str(tmp))
        self.repo = tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.write("a.txt", "one\ntwo\nthree\n")
        self.git("add", "a.txt")
        self.git("commit", "-qm", "base")

    def config(self, key, value):
        """One more value in the global config."""
        subprocess.run(["git", "config", "--file", str(self.cfg), "--add", key, value], check=True)

    def git(self, *args, check=True, cwd=None, **env):
        p = subprocess.run(["git", *args], cwd=cwd or self.repo, env={**self.env, **env},
                           capture_output=True, text=True)
        assert not check or p.returncode == 0, f"git {args} exited {p.returncode}:\n{p.stdout}{p.stderr}"
        return p

    def unguarded(self, *args):
        """A git command with both guards off: how a finding is already on a branch."""
        off = [x for e in ("secret-scan", "publish-guard-pre-commit", "publish-guard-commit-msg")
               for x in ("-c", f"hook.{e}.enabled=false")]
        return self.git(*off, *args)

    def write(self, name, text, cwd=None):
        ((cwd or self.repo) / name).write_text(text)

    def script(self, name, body):
        f = self.tmp / name
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(0o755)
        return f

    def planting(self, line, name="late.txt"):
        """A gate that stages LINE in NAME while it runs, as another session could."""
        return self.script("gate", f"printf '%s\\n' '{line}' > {name}\ngit add {name}\n")

    def gate(self, script, event="pre-commit"):
        """SCRIPT as the repository's gate: a configured hook, after the guards."""
        self.config("hook.repo-gate.command", str(script))
        self.config("hook.repo-gate.event", event)

    def head(self, cwd=None):
        return self.git("rev-parse", "HEAD", cwd=cwd).stdout.strip()

    def diverge(self, line, conflict=False):
        """A `side` branch that already holds LINE, from before the guards; main moves on too."""
        self.git("checkout", "-qb", "side")
        self.write("side.txt", line + "\n")
        self.git("add", "side.txt")
        if conflict:
            self.write("a.txt", "one\nside\nthree\n")
            self.git("add", "a.txt")
        self.unguarded("commit", "-qm", "side")
        self.git("checkout", "-q", "main")
        self.write("a.txt" if conflict else "b.txt", "one\nmain\nthree\n")
        self.git("add", ".")
        self.git("commit", "-qm", "main")


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path.resolve())


def refused(box, before, p, says, cwd=None):
    log = box.git("log", "-p", "-1", "--format=%s", cwd=cwd).stdout
    assert p.returncode != 0 and box.head(cwd) == before, \
        f"the commit landed, exit {p.returncode}. HEAD is:\n{log}\n{p.stderr}"
    assert says in p.stderr, p.stderr


def landed(box, before, p, cwd=None):
    assert p.returncode == 0 and box.head(cwd) != before, f"refused:\n{p.stdout}{p.stderr}"


# --- staged while a gate runs ---------------------------------------------------------------------

@both
def test_staged_during_a_configured_gate_is_refused_and_the_message_is_kept(box, guard):
    line, says, _ = GUARDS[guard]
    box.gate(box.planting(line))
    before = box.head()
    box.write("a.txt", "clean\n")
    box.git("add", "a.txt")
    p = box.git("commit", "-m", "feat: words worth keeping", check=False)
    refused(box, before, p, says)
    kept = box.repo / ".git/COMMIT_EDITMSG"
    assert kept.read_text() == "feat: words worth keeping\n"
    assert f"your commit message is kept in {kept} until the next commit" in p.stderr, p.stderr
    assert TOKEN not in p.stderr + p.stdout


@both
def test_staged_during_a_native_hook_is_refused(box, guard):
    line, says, _ = GUARDS[guard]
    shutil.copy(box.planting(line), box.repo / ".git/hooks/pre-commit")
    before = box.head()
    box.write("a.txt", "clean\n")
    box.git("add", "a.txt")
    refused(box, before, box.git("commit", "-m", "m", check=False), says)


@both
def test_staged_during_the_gate_of_a_commit_of_named_paths_is_refused(box, guard):
    line, says, _ = GUARDS[guard]
    box.gate(box.planting(line))
    before = box.head()
    box.write("a.txt", "clean\n")
    refused(box, before, box.git("commit", "-m", "m", "--", "a.txt", check=False), says)


@both
def test_staged_during_a_gate_in_a_linked_worktree_is_refused(box, guard):
    line, says, _ = GUARDS[guard]
    wt = box.tmp / "wt"
    box.git("worktree", "add", "-q", str(wt))
    box.gate(box.planting(line))
    before = box.head(wt)
    box.write("a.txt", "clean\n", wt)
    p = box.git("commit", "-am", "m", check=False, cwd=wt)
    refused(box, before, p, says, wt)
    kept = box.repo / ".git/worktrees/wt/COMMIT_EDITMSG"
    assert f"your commit message is kept in {kept} until the next commit" in p.stderr, p.stderr


@both
def test_staged_during_the_gate_of_a_merge_with_a_resolved_conflict_is_refused(box, guard):
    line, says, _ = GUARDS[guard]
    box.diverge("clean", conflict=True)
    assert box.git("merge", "side", check=False).returncode != 0
    box.write("a.txt", "one\nboth\nthree\n")
    box.git("add", "a.txt")
    box.gate(box.planting(line))
    before = box.head()
    refused(box, before, box.git("commit", "--no-edit", check=False), says)
    assert (box.repo / ".git/MERGE_HEAD").exists(), "the merge can still be concluded"


@both
def test_staged_during_the_gate_of_a_merge_with_no_conflict_is_refused(box, guard):
    """`git merge` runs no pre-commit hook, so this is the only run of either guard. The gate is one
    that runs at `pre-merge-commit`."""
    line, says, _ = GUARDS[guard]
    box.diverge("clean")
    box.gate(box.planting(line), "pre-merge-commit")
    before = box.head()
    p = box.git("merge", "side", check=False)
    refused(box, before, p, says)
    assert f"kept in {box.repo / '.git/MERGE_MSG'} until" in p.stderr, p.stderr


@both
def test_staged_during_the_gate_of_an_amend_is_refused(box, guard):
    line, says, _ = GUARDS[guard]
    box.gate(box.planting(line))
    before = box.head()
    refused(box, before, box.git("commit", "--amend", "-m", "m", check=False), says)


# --- what passes ----------------------------------------------------------------------------------

def test_a_clean_commit_and_a_commit_of_named_paths_pass(box):
    before = box.head()
    box.write("a.txt", "clean\n")
    p = box.git("commit", "-am", "m", check=False)
    landed(box, before, p)
    assert "kept in" not in p.stderr
    before = box.head()
    box.write("a.txt", "clean again\n")
    # Staged, and not named: it isn't in this commit, so neither guard reads it.
    box.write("other.txt", f"{TOKEN}\n{MARKER}\n")
    box.git("add", "other.txt")
    landed(box, before, box.git("commit", "-m", "m", "--", "a.txt", check=False))


@both
def test_a_merge_with_no_conflict_that_brings_an_old_finding_passes(box, guard):
    box.diverge(GUARDS[guard][0])
    before = box.head()
    landed(box, before, box.git("merge", "side", check=False))
    assert box.git("rev-list", "--parents", "-1", "HEAD").stdout.count(" ") == 2


def test_in_a_merge_the_leak_guard_names_the_new_line_and_not_the_parents(box):
    box.diverge(f"see {MARKER}")
    box.gate(box.script("gate", "echo 'see ZZP" + "-77' >> side.txt\ngit add side.txt\n"), "pre-merge-commit")
    before = box.head()
    p = box.git("merge", "side", check=False)
    refused(box, before, p, "leak-guard: staged side.txt:2:  marker: ZZP" + "-77")
    assert MARKER not in p.stderr, p.stderr


@pytest.mark.parametrize("content", ["", "no commit\n", "f" * 40 + "\n"])
def test_the_leak_guard_refuses_a_merge_whose_parents_it_cannot_read(box, content):
    (box.repo / ".git/MERGE_HEAD").write_text(content)
    box.write("msg", "m\n")
    p = subprocess.run([str(box.home / ".local/bin/leak-guard"), "pre-commit", "msg"], cwd=box.repo,
                       env=box.env, capture_output=True, text=True)
    assert p.returncode == 1 and "refused" in p.stderr, p.stderr
    assert f"your commit message is kept in {box.repo / 'msg'} until" in p.stderr, p.stderr


@both
def test_an_amend_and_a_reword_of_a_commit_with_an_old_finding_pass(box, guard):
    box.write("old.txt", GUARDS[guard][0] + "\n")
    box.git("add", "old.txt")
    box.unguarded("commit", "-qm", "old")
    before = box.head()
    box.write("a.txt", "clean\n")
    landed(box, before, box.git("commit", "-a", "--amend", "-m", "amended", check=False))
    box.write("a.txt", "later\n")
    box.git("commit", "-qam", "later")
    before = box.head()
    todo = box.script("todo", "sed '1s/^pick/reword/' \"$1\" > \"$1.new\" && mv \"$1.new\" \"$1\"\n")
    word = box.script("word", "echo reworded > \"$1\"\n")
    landed(box, before, box.git("rebase", "-i", "HEAD~2", check=False,
                                GIT_SEQUENCE_EDITOR=str(todo), GIT_EDITOR=str(word)))
    assert box.git("log", "--format=%s", "-2").stdout == "later\nreworded\n"


# --- the run at pre-commit, the message, and the switches -----------------------------------------

@both
def test_what_is_staged_before_the_commit_is_still_refused_at_pre_commit(box, guard):
    line, says, _ = GUARDS[guard]
    ran = box.tmp / "commit-msg-ran"
    box.gate(box.script("mark", f"touch {ran}\n"), "commit-msg")
    before = box.head()
    box.write("late.txt", line + "\n")
    box.git("add", "late.txt")
    p = box.git("commit", "-m", "m", check=False)
    refused(box, before, p, says)
    assert not ran.exists(), "the commit went on to commit-msg"
    assert "kept in" not in p.stderr, "no message was written yet"


def test_the_leak_guard_still_judges_the_message(box):
    before = box.head()
    p = box.git("commit", "--allow-empty", "-m", f"see {MARKER}", check=False)
    refused(box, before, p, "leak-guard: commit message:1:  marker: " + MARKER)


def test_a_finding_in_the_message_and_one_in_what_is_staged_are_both_named(box):
    box.gate(box.planting("see ZZP" + "-77"))
    before = box.head()
    box.write("a.txt", "clean\n")
    p = box.git("commit", "-am", f"see {MARKER}", check=False)
    refused(box, before, p, "leak-guard: commit message:1:  marker: " + MARKER)
    assert "leak-guard: staged late.txt:1:  marker: ZZP" + "-77" in p.stderr, p.stderr


@both
def test_one_switch_turns_the_reading_of_what_is_staged_off_at_both_events(box, guard):
    line, _, entry = GUARDS[guard]
    box.git("config", f"hook.{entry}.enabled", "false")
    box.write("early.txt", line + "\n")
    box.git("add", "early.txt")
    box.gate(box.planting(line))
    before = box.head()
    landed(box, before, box.git("commit", "-m", "m", check=False))


# --- what is still missed, as the help of both tools says -----------------------------------------

@both
def test_no_verify_and_a_continued_rebase_run_neither_event(box, guard):
    line = GUARDS[guard][0]
    before = box.head()
    box.write("early.txt", line + "\n")
    box.git("add", "early.txt")
    landed(box, before, box.git("commit", "--no-verify", "-m", "m", check=False))
    box.git("reset", "-q", "--hard", before)
    box.diverge("clean", conflict=True)
    box.git("checkout", "-q", "side")
    assert box.git("rebase", "main", check=False).returncode != 0
    box.write("a.txt", f"one\n{line}\nthree\n")
    box.git("add", "a.txt")
    box.git("rebase", "--continue")
    assert line in box.git("show", "HEAD:a.txt").stdout


@pytest.mark.parametrize("tool", ["git-secret-scan", "leak-guard"])
def test_the_help_says_when_the_tool_runs_and_what_is_still_missed(box, tool):
    p = subprocess.run([str(box.home / ".local/bin" / tool), "--help"], env=box.env, cwd=box.repo,
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    for words in ("commit-msg", "--no-verify", "git rebase --continue"):
        assert words in p.stdout, f"{words!r} is not in the help of {tool}"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
