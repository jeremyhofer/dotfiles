#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for land. Every repository is a scratch repository under a temp dir; the gate is a
stand-in shell command, so nothing depends on a real project. land runs as a subprocess, the way
a user meets it."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_land"


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.invalid")
    # Never the machine's real timing slot: `true check` answers "free".
    monkeypatch.setenv("LAND_SLOT_CMD", "true")
    # Never the machine's leak-guard or marker files: `true range ...` finds nothing. The tests
    # that mean the real guard use the real_guard fixture.
    monkeypatch.setenv("LAND_LEAK_CMD", "true")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def land(root, *args):
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=str(root),
                          capture_output=True, text=True)


def commit(root, name, text="x\n"):
    (Path(root) / name).write_text(text)
    git(root, "add", name)
    git(root, "commit", "-q", "-m", f"add {name}")


@pytest.fixture
def repo(tmp_path):
    """A repository on main with one commit and a passing gate, plus a feature worktree."""
    root = tmp_path / "main"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "config", "land.gate", "true")
    commit(root, "base.txt")
    feat = tmp_path / "feat"
    git(root, "worktree", "add", "-q", "-b", "feat", str(feat))
    return root, feat


def test_happy_path_ff_from_separate_worktree(repo):
    main, feat = repo
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")
    # the main checkout was updated, not just the ref
    assert (main / "a.txt").exists()
    assert git(main, "status", "--porcelain") == ""


def test_happy_path_no_ff_merge_commit_tree_equals_passed_tree(repo):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    commit(feat, "a.txt")
    tree = git(feat, "rev-parse", "HEAD^{tree}")
    assert land(feat, "check").returncode == 0
    r = land(feat, "merge")
    assert r.returncode == 0, r.stderr
    tip = git(main, "rev-parse", "main")
    assert len(git(main, "rev-list", "--parents", "-n1", tip).split()) == 3  # a merge commit
    assert git(main, "rev-parse", "main^{tree}") == tree


def signing_key(tmp_path):
    """A throwaway ssh key with no passphrase, made for the test; it opens nothing."""
    key = tmp_path / "signing-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)],
                   check=True, capture_output=True)
    return key


def signed(root, rev):
    return "\ngpgsig " in git(root, "cat-file", "commit", rev)


@pytest.mark.parametrize("setting", ["true", "false", None])
def test_a_no_ff_merge_made_with_commit_tree_is_signed_only_when_commit_gpgsign_is_true(
        repo, tmp_path, setting):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    git(main, "config", "gpg.format", "ssh")
    git(main, "config", "user.signingkey", str(signing_key(tmp_path)))
    git(main, "checkout", "-q", "-b", "other")  # main checked out nowhere: the commit-tree path
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    if setting is None:
        git(main, "config", "--unset", "commit.gpgsign")
    else:
        git(main, "config", "commit.gpgsign", setting)
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert len(git(main, "rev-list", "--parents", "-n1", "main").split()) == 3
    assert signed(main, "main") == (setting == "true")


def test_a_merge_that_cannot_be_signed_is_refused_and_never_made_unsigned(repo, tmp_path):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    git(main, "config", "gpg.format", "ssh")
    git(main, "config", "user.signingkey", str(tmp_path / "no-such-key"))
    git(main, "checkout", "-q", "-b", "other")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    git(main, "config", "commit.gpgsign", "true")
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode == 1
    assert "commit-tree" in r.stderr
    assert git(main, "rev-parse", "main") == before


def test_branch_not_checked_out_anywhere(repo):
    main, feat = repo
    git(main, "checkout", "-q", "-b", "other")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")


def test_no_ff_branch_not_checked_out_anywhere(repo):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    git(main, "checkout", "-q", "-b", "other")
    commit(feat, "a.txt")
    tree = git(feat, "rev-parse", "HEAD^{tree}")
    assert land(feat, "check").returncode == 0
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert git(main, "rev-parse", "main^{tree}") == tree
    assert len(git(main, "rev-list", "--parents", "-n1", "main").split()) == 3


def test_custom_integration_branch(repo):
    main, feat = repo
    git(main, "branch", "devel")
    git(feat, "rebase", "-q", "devel")
    git(main, "config", "land.branch", "devel")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    assert land(feat).returncode == 0
    assert git(main, "rev-parse", "devel") == git(feat, "rev-parse", "HEAD")
    assert git(main, "rev-parse", "main") != git(feat, "rev-parse", "HEAD")


def test_commit_after_pass_is_refused(repo):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    commit(feat, "b.txt")
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert "land check" in r.stderr
    assert git(main, "rev-parse", "main") == before


def test_rebase_after_pass_is_refused(repo):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    commit(main, "m.txt")
    git(feat, "rebase", "-q", "main")
    before = git(main, "rev-parse", "main")
    assert land(feat).returncode != 0
    assert git(main, "rev-parse", "main") == before


def test_failed_gate_records_nothing_and_landing_refused(repo):
    main, feat = repo
    git(main, "config", "land.gate", "exit 7")
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode != 0
    assert "7" in r.stderr
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert git(main, "rev-parse", "main") == before
    assert "no recorded pass" in land(feat, "status").stdout


# --- land.recheck: a pass made on another commit of the same tree -----------------------------------

# The gate of the case: the file `cited`, when there, names a commit that HEAD's history holds.
# The verdict depends on history, so it can change while the tree stays the same.
CITED = 'test ! -f cited || git merge-base --is-ancestor "$(cat cited)" HEAD'


def cite_then_reword(main, feat):
    """Commit A, then commit B with a file that names A's id, `land check`, then reword A: every id
    changes and each tree stays as it was."""
    git(main, "config", "land.gate", CITED)
    commit(feat, "a.txt")
    commit(feat, "cited", git(feat, "rev-parse", "HEAD") + "\n")
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    tree = git(feat, "rev-parse", "HEAD^{tree}")
    reword(feat)
    assert git(feat, "rev-parse", "HEAD^{tree}") == tree


def reword(feat):
    """HEAD and its parent again under new ids, with the same trees: the parent's message changes."""
    a = git(feat, "commit-tree", "HEAD~1^{tree}", "-p", "HEAD~2", "-m", "reworded")
    b = git(feat, "commit-tree", "HEAD^{tree}", "-p", a, "-m", "again")
    git(feat, "reset", "-q", "--hard", b)


def counted(main, tmp_path, then="true"):
    """Set land.recheck to a command that notes each run, then does `then`; returns the note file."""
    ran = tmp_path / "recheck-ran"
    git(main, "config", "land.recheck", f"pwd >> '{ran}'; {then}")
    return ran


def passed_then_amended(main, feat):
    """A pass, then the same tree under another commit id."""
    commit(feat, "a.txt")
    commit(feat, "b.txt")
    assert land(feat, "check").returncode == 0
    reword(feat)


def test_a_file_naming_a_reworded_commit_is_refused_at_the_merge(repo):
    main, feat = repo
    git(main, "config", "land.recheck", CITED)
    cite_then_reword(main, feat)
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git(main, "rev-parse", "main") == before
    assert "land.recheck failed" in r.stderr and "land check" in r.stderr, r.stderr
    assert "another commit" in r.stderr, r.stderr
    assert not (main / ".git" / "land" / "landed").exists()


def test_without_land_recheck_the_old_pass_lands_and_the_ledger_is_as_before(repo):
    main, feat = repo
    cite_then_reword(main, feat)
    [line] = ledger(main).read_text().splitlines()
    tree, when, head = line.split(" ")
    assert tree == git(feat, "rev-parse", "HEAD^{tree}") and "T" in when and head != git(feat, "rev-parse", "HEAD")
    r = land(feat, "status")
    assert r.returncode == 0 and "land.recheck" not in r.stdout + r.stderr, r.stdout
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert "land.recheck" not in r.stdout + r.stderr
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")
    assert ledger(main).read_text().splitlines() == [line]
    assert (main / ".git" / "land" / "landed").read_text().split()[0] == git(feat, "rev-parse", "HEAD")


def test_a_pass_on_the_commit_that_lands_does_not_run_land_recheck(repo, tmp_path):
    main, feat = repo
    ran = counted(main, tmp_path, "false")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    r = land(feat, "status")
    assert r.returncode == 0 and "land.recheck" not in r.stdout, r.stdout
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert not ran.exists()


def test_a_later_pass_on_head_itself_needs_no_recheck(repo, tmp_path):
    main, feat = repo
    ran = counted(main, tmp_path, "false")
    passed_then_amended(main, feat)
    assert land(feat, "check").returncode == 0
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert not ran.exists()


@pytest.mark.parametrize("mode,elsewhere", [("ff", False), ("no-ff", False), ("no-ff", True)])
def test_a_passing_land_recheck_runs_once_in_the_root_and_the_merge_lands(repo, tmp_path, mode, elsewhere):
    main, feat = repo
    git(main, "config", "land.merge", mode)
    if elsewhere:
        git(main, "checkout", "-q", "-b", "other")
    ran = counted(main, tmp_path)
    passed_then_amended(main, feat)
    (feat / "sub").mkdir()
    r = land(feat / "sub")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ran.read_text().splitlines() == [str(feat.resolve())]
    assert git(main, "rev-parse", "main^{tree}") == git(feat, "rev-parse", "HEAD^{tree}")


def test_a_pass_that_names_no_commit_runs_land_recheck(repo, tmp_path):
    main, feat = repo
    ran = counted(main, tmp_path, "false")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    ledger(main).write_text(" ".join(ledger(main).read_text().split()[:2]) + "\n")
    before = git(main, "rev-parse", "main")
    r = land(feat, "status")
    assert r.returncode == 0 and "land.recheck" in r.stdout and "names no commit" in r.stdout, r.stdout
    r = land(feat)
    assert r.returncode == 1 and "names no commit" in r.stderr, r.stderr
    assert ran.exists()
    assert git(main, "rev-parse", "main") == before


def test_status_says_that_merge_would_run_land_recheck_and_does_not_run_it(repo, tmp_path):
    main, feat = repo
    ran = counted(main, tmp_path, "false")
    passed_then_amended(main, feat)
    r = land(feat, "status")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "would run land.recheck first" in r.stdout and "another commit" in r.stdout, r.stdout
    assert "lands only if it passes" in r.stdout, r.stdout
    assert not ran.exists()


def test_land_recheck_does_not_run_while_something_else_refuses(repo, tmp_path):
    main, feat = repo
    ran = counted(main, tmp_path)
    passed_then_amended(main, feat)
    (feat / "junk").write_text("x\n")
    r = land(feat)
    assert r.returncode == 1 and "uncommitted" in r.stderr, r.stderr
    assert not ran.exists()


@pytest.mark.parametrize("then,said", [
    ("echo x > made", "uncommitted"),
    ("git commit -q --allow-empty -m more", "HEAD moved"),
    ('git -C "$(git worktree list | head -1 | cut -d" " -f1)" commit -q --allow-empty -m m', "not an ancestor"),
], ids=["dirties the tree", "moves HEAD", "moves the integration branch"])
def test_what_changes_while_land_recheck_runs_is_judged_again(repo, tmp_path, then, said):
    main, feat = repo
    counted(main, tmp_path, then)
    passed_then_amended(main, feat)
    r = land(feat)
    assert r.returncode == 1, r.stdout + r.stderr
    assert said in r.stderr, r.stderr
    assert not (main / "a.txt").exists()


# The gate rewords HEAD while it runs: another commit id, the same tree.
REWORD_DURING = "git commit -q --amend -m reworded"


def test_a_pass_of_a_gate_that_saw_head_move_names_no_commit(repo, tmp_path):
    """The gate may have judged either commit, so the recheck runs for both, the first one too."""
    main, feat = repo
    ran = counted(main, tmp_path, "false")
    git(main, "config", "land.gate", REWORD_DURING)
    commit(feat, "a.txt")
    started = git(feat, "rev-parse", "HEAD")
    r = land(feat, "check")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(feat, "rev-parse", "HEAD") != started
    [line] = ledger(main).read_text().splitlines()
    # an older land reads the first field alone, so the line stays a pass of the tree for it
    assert line.split(" ")[0] == git(feat, "rev-parse", "HEAD^{tree}") and len(line.split()) == 2, line
    assert "HEAD moved" in r.stdout and started[:12] in r.stdout, r.stdout
    assert "once land.recheck passes" in r.stdout, r.stdout
    git(feat, "reset", "-q", "--hard", started)
    r = land(feat)
    assert r.returncode == 1 and "names no commit" in r.stderr, r.stdout + r.stderr
    assert ran.exists()


def test_without_land_recheck_a_pass_that_names_no_commit_counts_for_its_tree(repo):
    main, feat = repo
    git(main, "config", "land.gate", REWORD_DURING)
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode == 0 and "HEAD moved" in r.stdout and "land.recheck" not in r.stdout, r.stdout
    r = land(feat)
    assert r.returncode == 0, r.stderr
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")


def test_check_says_nothing_of_a_move_when_head_stays(repo):
    main, feat = repo
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode == 0 and "HEAD moved" not in r.stdout + r.stderr, r.stdout


def test_a_commit_made_as_merge_reads_head_again_does_not_land_unrechecked(repo, tmp_path, monkeypatch):
    """Another session commits, with the same tree, just after land first reads HEAD following the
    recheck. A stand-in git makes that moment."""
    main, feat = repo
    counted(main, tmp_path)
    ran = tmp_path / "recheck-ran"
    passed_then_amended(main, feat)
    rechecked = git(feat, "rev-parse", "HEAD")
    real = shutil.which("git")
    moved = tmp_path / "moved"
    stand_in = tmp_path / "bin" / "git"
    stand_in.parent.mkdir()
    stand_in.write_text(f"""#!/bin/sh
if [ "$*" = "rev-parse HEAD" ] && [ -e '{ran}' ] && [ ! -e '{moved}' ]; then
  : > '{moved}'
  '{real}' "$@"
  exec '{real}' commit -q --allow-empty -m late
fi
exec '{real}' "$@"
""")
    stand_in.chmod(0o755)
    with monkeypatch.context() as m:
        m.setenv("PATH", f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}")
        r = land(feat)
    assert moved.exists(), "the moment never came"
    late = git(feat, "rev-parse", "HEAD")
    assert late != rechecked
    assert subprocess.run(["git", "-C", str(main), "merge-base", "--is-ancestor", late, "main"]).returncode == 1, \
        "the commit that no recheck saw landed: " + r.stdout + r.stderr


# What the refusal says to do, by how the command ended.
@pytest.mark.parametrize("then,code,said", [
    ("exit 1", "exit 1", "fix it and commit"),
    ("exit 2", "exit 2", "`land check` alone"),
    ("exit 127", "exit 127", "git config land.recheck"),
    ("exit 126", "exit 126", "git config land.recheck"),
    ("no-such-command-here", "exit 127", "git config land.recheck"),
    ("kill -9 $$", "was killed (signal 9)", "`land` again"),
    ("sh -c 'kill -15 $$'; exit $?", "or a kill by signal 15", "`land` again"),
    ("exit 129", "exited 129, which is its own failure or a kill by signal 1", "fix it and commit"),
    ("exit 255", "failed (exit 255)", "fix it and commit"),
], ids=["finding", "usage", "not-found", "not-executable", "unknown", "killed", "child-killed",
        "git-usage", "past-signals"])
def test_a_recheck_that_ends_badly_lands_nothing_and_says_what_to_do(repo, tmp_path, then, code, said):
    main, feat = repo
    counted(main, tmp_path, then)
    passed_then_amended(main, feat)
    before, passes = git(main, "rev-parse", "main"), ledger(main).read_text()
    r = land(feat)
    assert r.returncode == 1, r.stdout + r.stderr
    assert git(main, "rev-parse", "main") == before
    assert ledger(main).read_text() == passes
    assert code in r.stderr and said in r.stderr and "nothing was landed" in r.stderr, r.stderr
    assert "land check" in r.stderr, r.stderr
    assert ("land.recheck was killed" in r.stderr) == code.startswith("was killed"), r.stderr
    assert then != "exit 255" or "kill" not in r.stderr, r.stderr


def test_a_new_check_on_head_is_the_way_past_a_command_that_cannot_run(repo, tmp_path):
    main, feat = repo
    counted(main, tmp_path, "exit 2")
    passed_then_amended(main, feat)
    assert land(feat).returncode == 1
    assert land(feat, "check").returncode == 0
    r = land(feat)
    assert r.returncode == 0, r.stderr


def test_a_recheck_records_no_pass(repo, tmp_path):
    main, feat = repo
    counted(main, tmp_path)
    passed_then_amended(main, feat)
    passes = ledger(main).read_text()
    assert land(feat).returncode == 0
    assert ledger(main).read_text() == passes


def test_status_names_the_recheck_under_no_ff_too(repo, tmp_path):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    counted(main, tmp_path, "false")
    passed_then_amended(main, feat)
    r = land(feat, "status")
    assert r.returncode == 0 and "would run land.recheck first" in r.stdout, r.stdout
    assert "by no-ff" in r.stdout, r.stdout


def test_the_help_says_that_merge_does_not_wait_for_the_slot_before_the_recheck(repo):
    main, feat = repo
    said = " ".join(land(feat, "--help").stdout.split())
    assert "without waiting for the timing slot" in said, said


def logging_guard(tmp_path, monkeypatch):
    """A leak-guard stand-in that notes its arguments, one call a line."""
    log = tmp_path / "leak-args"
    write_fake_guard(tmp_path, monkeypatch, f"echo \"$*\" >> '{log}'\n")
    return log


@pytest.mark.parametrize("args", [("check",), ("status",), ("merge",)], ids=["check", "status", "merge"])
def test_the_leak_scan_reads_the_commit_by_its_id(repo, tmp_path, monkeypatch, args):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    log = logging_guard(tmp_path, monkeypatch)
    head, tip = git(feat, "rev-parse", "HEAD"), git(main, "rev-parse", "main")
    r = land(feat, *args)
    assert r.returncode == 0, r.stdout + r.stderr
    assert log.read_text().splitlines() == [f"range {tip} {head}"]


def commit_as_the_tree_is_read(tmp_path, monkeypatch):
    """A stand-in git that commits a new file just before land first reads a tree, as another session
    would. Returns the note it leaves once it has."""
    real = shutil.which("git")
    moved = tmp_path / "moved"
    stand_in = tmp_path / "bin" / "git"
    stand_in.parent.mkdir()
    stand_in.write_text(f"""#!/bin/sh
case "$*" in
  "rev-parse "*"^{{tree}}")
    if [ ! -e '{moved}' ]; then
      : > '{moved}'
      echo late > late.txt
      '{real}' add late.txt
      '{real}' commit -q -m late
    fi ;;
esac
exec '{real}' "$@"
""")
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}")
    return moved


def test_merge_judges_the_tree_of_the_commit_it_read(repo, tmp_path, monkeypatch):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    passed = git(feat, "rev-parse", "HEAD")
    with monkeypatch.context() as m:
        moved = commit_as_the_tree_is_read(tmp_path, m)
        r = land(feat)
    assert moved.exists()
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(main, "rev-parse", "main") == passed


def test_check_records_no_pass_of_a_tree_that_came_after_the_commit_it_read(repo, tmp_path, monkeypatch):
    main, feat = repo
    commit(feat, "a.txt")
    with monkeypatch.context() as m:
        moved = commit_as_the_tree_is_read(tmp_path, m)
        r = land(feat, "check")
    assert moved.exists()
    assert r.returncode == 1, r.stdout + r.stderr
    assert not ledger(main).exists()


def test_the_help_names_the_move_that_is_not_seen(repo):
    main, feat = repo
    said = " ".join(land(feat, "--help").stdout.split())
    assert "A move of HEAD there and back inside one run of the gate or of land.recheck is not seen" in said, said


def slot_stub(tmp_path, rc, text, wait_rc=0):
    """A stand-in fleet-slot: `check` prints text and exits rc; `wait` exits wait_rc. Every call is
    logged, one line of arguments each, to the returned log, which the gate below also appends to,
    so the log shows the order of the wait and the gate."""
    p = tmp_path / "fleet-slot-stub"
    log = tmp_path / "slot.log"
    p.write_text(f"#!/bin/sh\necho \"$*\" >> '{log}'\n"
                 f"case \"$1\" in check) echo '{text}'; exit {rc} ;; wait) exit {wait_rc} ;; esac\n")
    p.chmod(0o755)
    return str(p), log


def held(repo, tmp_path, monkeypatch, wait_rc=0, name="a.txt"):
    main, feat = repo
    stub, log = slot_stub(tmp_path, 1, "held by other-session since 13:00", wait_rc)
    monkeypatch.setenv("LAND_SLOT_CMD", stub)
    git(main, "config", "land.gate", f"echo gate >> '{log}'")
    commit(feat, name)
    return feat, log


def test_check_waits_for_another_sessions_slot_then_runs_the_gate(repo, tmp_path, monkeypatch):
    feat, log = held(repo, tmp_path, monkeypatch)
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    assert "waiting for the timing slot, held by other-session since 13:00 (up to 45 min" in r.stderr
    assert log.read_text().splitlines() == ["check", "wait --timeout 2700", "gate"]
    assert "still held" not in r.stderr
    assert land(feat).returncode == 0


def test_check_runs_the_gate_anyway_when_the_wait_times_out_or_fails(repo, tmp_path, monkeypatch):
    for wait_rc in (3, 2):
        log = tmp_path / "slot.log"
        log.unlink(missing_ok=True)
        feat, log = held(repo, tmp_path, monkeypatch, wait_rc, name=f"a{wait_rc}.txt")
        r = land(feat, "check")
        assert r.returncode == 0, r.stderr
        assert "warning: the timing slot is still held after 45 min; the gate runs anyway" in r.stderr
        assert log.read_text().splitlines()[-1] == "gate"


def test_land_slot_wait_min_sets_the_cap_and_zero_does_not_wait(repo, tmp_path, monkeypatch):
    feat, log = held(repo, tmp_path, monkeypatch)
    monkeypatch.setenv("LAND_SLOT_WAIT_MIN", "5")
    assert land(feat, "check").returncode == 0
    assert "wait --timeout 300" in log.read_text()
    log.unlink()
    monkeypatch.setenv("LAND_SLOT_WAIT_MIN", "0")
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == ["check", "gate"]
    assert "warning: the timing slot is still held after 0 min; the gate runs anyway" in r.stderr
    log.unlink()
    monkeypatch.setenv("LAND_SLOT_WAIT_MIN", "soon")
    assert land(feat, "check").returncode == 0
    assert "wait --timeout 2700" in log.read_text()


def test_check_neither_waits_nor_speaks_when_the_slot_is_free_or_the_check_fails(repo, tmp_path, monkeypatch):
    main, feat = repo
    commit(feat, "a.txt")
    for rc, text in ((0, "free"), (2, "broken")):
        stub, log = slot_stub(tmp_path, rc, text)
        log.unlink(missing_ok=True)
        monkeypatch.setenv("LAND_SLOT_CMD", stub)
        r = land(feat, "check")
        assert r.returncode == 0 and "timing slot" not in r.stderr
        assert log.read_text().splitlines() == ["check"]


def test_passing_after_failure_then_lands(repo):
    main, feat = repo
    git(main, "config", "land.gate", "test -e fixed.txt")
    commit(feat, "a.txt")
    assert land(feat, "check").returncode != 0
    commit(feat, "fixed.txt")
    assert land(feat, "check").returncode == 0
    assert land(feat).returncode == 0


def test_dirty_tree_refused_at_check_and_gate_not_run(repo, tmp_path):
    main, feat = repo
    marker = tmp_path / "ran"
    git(main, "config", "land.gate", f"touch {marker}")
    commit(feat, "a.txt")
    (feat / "a.txt").write_text("changed\n")
    r = land(feat, "check")
    assert r.returncode != 0
    assert "uncommitted" in r.stderr
    assert not marker.exists()


def test_untracked_file_counts_as_dirty_but_ignored_does_not(repo):
    main, feat = repo
    commit(feat, ".gitignore", "ign.txt\n")
    (feat / "ign.txt").write_text("i\n")
    assert land(feat, "check").returncode == 0
    (feat / "new.txt").write_text("n\n")
    assert land(feat, "check").returncode != 0


def load_land():
    """land as a module, so a test can make os.lstat report a device file: making a real one needs
    root (mknod) or a user namespace (a bind mount of /dev/null), and a sandbox allows neither."""
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    loader = SourceFileLoader("land_under_test", str(TOOL))
    mod = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def placeholders(repo, monkeypatch):
    """The feature worktree with two empty untracked files that os.lstat reports as character
    devices, the way a sandbox's /dev/null placeholders look: one at the root, and one alone in an
    untracked directory, which git would list as the directory unless every file is listed."""
    import stat
    main, feat = repo
    (feat / ".bashrc").write_text("")
    (feat / ".claude").mkdir()
    (feat / ".claude" / "settings.json").write_text("")
    devices = {str(feat / ".bashrc"), str(feat / ".claude" / "settings.json")}
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path) in devices:
            return os.stat_result((stat.S_IFCHR | 0o666, *tuple(st)[1:]))
        return st

    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.chdir(feat)
    return main, feat, load_land()


def test_untracked_device_files_are_not_dirty_at_check_or_merge(placeholders, capsys):
    main, feat, mod = placeholders
    commit(feat, "a.txt")
    assert mod.main(["check"]) == 0, capsys.readouterr().err
    assert mod.main(["merge"]) == 0, capsys.readouterr().err
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")


def test_an_untracked_regular_file_beside_device_files_is_still_refused_and_named(placeholders, capsys):
    main, feat, mod = placeholders
    commit(feat, "a.txt")
    (feat / "new.txt").write_text("n\n")
    assert mod.main(["check"]) == 1
    err = capsys.readouterr().err
    assert "untracked" in err and "new.txt" in err and ".bashrc" not in err


def test_a_modified_tracked_file_beside_device_files_is_still_refused(placeholders, capsys):
    main, feat, mod = placeholders
    commit(feat, "a.txt")
    assert mod.main(["check"]) == 0
    (feat / "a.txt").write_text("changed\n")
    before = git(main, "rev-parse", "main")
    assert mod.main(["merge"]) == 1
    assert "a.txt" in capsys.readouterr().err
    assert git(main, "rev-parse", "main") == before


def empty_read_only(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o444)


def test_untracked_empty_read_only_placeholders_are_not_dirty_at_check_or_merge(repo):
    """The other form a sandbox's placeholders take: empty regular files with no write bit, under
    the masked names, at the root and inside an untracked directory."""
    main, feat = repo
    commit(feat, "a.txt")
    for name in (".bashrc", ".gitconfig", ".zshrc", ".claude/settings.json", "sub/.profile"):
        empty_read_only(feat / name)
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    r = land(feat, "merge")
    assert r.returncode == 0, r.stderr
    assert git(main, "rev-parse", "main") == git(feat, "rev-parse", "HEAD")


# The names a Claude Code sandbox masks, in the order the rule lists them. Written out here, not
# imported; test_masked_names_are_the_tools_placeholder_names holds this tuple equal to the tool's,
# so a name added to the rule without being added here fails that test.
MASKED_NAMES = (".bashrc", ".bash_profile", ".zshrc", ".zprofile", ".profile", ".gitconfig",
                ".gitmodules", ".ripgreprc", ".mcp.json", ".claude/settings.json",
                ".claude/settings.local.json", ".idea", ".vscode",
                ".claude/agents", ".claude/commands", ".claude/hooks", ".claude/launch.json",
                ".claude/loop.md", ".claude/output-styles", ".claude/routines",
                ".claude/scheduled_tasks.json", ".claude/skills", ".claude/workflows")
assert len(MASKED_NAMES) == 23


def test_every_masked_name_as_an_empty_read_only_file_is_not_dirty(repo):
    """All 23 names the rule lists, each an empty file of mode 444 (making .claude/ as needed),
    read as a clean tree at check and merge."""
    main, feat = repo
    for name in MASKED_NAMES:
        empty_read_only(feat / name)
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    r = land(feat, "merge")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("name,content,mode", [
    (".claude/workflows", "x", 0o444),    # a listed name holding one byte
    (".claude/skills", "", 0o644),        # a listed name, empty, with a write bit
    (".claude/unlisted.json", "", 0o444), # empty and mode 444, but a name the rule does not list
    ("x.bashrc", "", 0o444),              # near miss: a listed name as a suffix with no "/" before it
    (".claude/skills.json", "", 0o444),   # near miss: a listed name as a prefix of another name
    ("base.txt", "edited\n", 0o644),      # a tracked file with an edit
])
def test_a_real_change_beside_every_masked_name_is_still_refused_and_named(repo, name, content, mode):
    main, feat = repo
    for n in MASKED_NAMES:
        if n != name:
            empty_read_only(feat / n)
    (feat / name).parent.mkdir(parents=True, exist_ok=True)
    (feat / name).write_text(content)
    (feat / name).chmod(mode)
    r = land(feat, "check")
    assert r.returncode == 1, r.stderr
    assert f"({name})" in r.stderr, r.stderr   # the planted path is the only one named


def test_masked_names_are_the_tools_placeholder_names():
    assert MASKED_NAMES == load_land().PLACEHOLDER_NAMES


def test_the_editor_folders_a_sandbox_masks_are_placeholders_too(repo):
    """A sandbox masks .idea and .vscode as well: empty and unwritable they pass, holding content
    they refuse."""
    main, feat = repo
    commit(feat, "a.txt")
    for name in (".idea", ".vscode", "sub/.idea"):
        empty_read_only(feat / name)
    r = land(feat, "check")
    assert r.returncode == 0, r.stderr
    (feat / ".idea").chmod(0o644)
    (feat / ".idea").write_text("<project/>\n")
    (feat / ".idea").chmod(0o444)
    r = land(feat, "check")
    assert r.returncode == 1, r.stderr
    assert ".idea" in r.stderr and ".vscode" not in r.stderr


@pytest.mark.parametrize("name,content,mode", [
    (".bashrc", "", 0o644),          # writable: a real file someone may still write
    (".zshrc", "export X=1\n", 0o444),  # not empty: it holds content
    ("notes.txt", "", 0o444),        # empty and read-only, but not a masked name
    ("x.bashrc", "", 0o444),         # a masked name only as a suffix of the file name
])
def test_a_file_that_only_resembles_a_placeholder_is_still_refused_and_named(repo, name, content, mode):
    main, feat = repo
    commit(feat, "a.txt")
    empty_read_only(feat / ".gitconfig")
    (feat / name).write_text(content)
    (feat / name).chmod(mode)
    r = land(feat, "check")
    assert r.returncode == 1, r.stderr
    assert name in r.stderr and ".gitconfig" not in r.stderr


def test_a_leftover_placeholder_is_still_refused_and_the_refusal_says_what_it_is(repo):
    """An empty file under a masked name that lost its read-only mode, as Git writes one that was once
    committed by mistake. A person decides, so it refuses, and says that it may be deleted."""
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    for name in (".mcp.json", "sub/.bashrc"):
        (feat / name).parent.mkdir(exist_ok=True)
        (feat / name).write_text("")
    for command in ("check", "merge", "status"):
        r = land(feat, command)
        said = r.stdout + r.stderr
        assert "leftover" in said and "sub/.bashrc" in said.split("leftover", 1)[0], (command, said)
    (feat / ".mcp.json").write_text("{}\n")
    (feat / "sub/.bashrc").unlink()
    r = land(feat, "check")
    assert r.returncode == 1 and ".mcp.json" in r.stderr and "leftover" not in r.stderr, r.stderr


def test_a_leftover_in_the_checkout_of_the_integration_branch_is_named_there(repo):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    (main / ".mcp.json").write_text("")
    for command in ("merge", "status"):
        r = land(feat, command)
        said = r.stdout + r.stderr
        assert r.returncode == 1 and str(main) in said and ".mcp.json" in said, (command, said)
        assert "leftover" in said and "once no session" in said and "stash" not in said, (command, said)
    (main / "work.txt").write_text("x")
    said = land(feat, "merge").stderr
    assert "work.txt" in said and "stash that work" in said and "leftover" in said, said
    # Two changed files that Git tracks, one of them renamed, don't hide what comes after them.
    (main / "work.txt").unlink()
    for name in ("one", "two"):
        (main / name).write_text("x\n" * 9)
    git(main, "add", "one", "two")
    git(main, "commit", "-qm", "two files")
    git(main, "mv", "one", "moved")
    (main / "two").write_text("changed")
    said = land(feat, "merge").stderr
    assert "(moved, two, .mcp.json)" in said and "leftover" in said, said


def test_a_placeholder_that_may_be_in_use_is_not_called_a_leftover(repo):
    """HEAD holds the file and the index no longer does, so Git reports it. With no write bit it is the form
    that a running sandbox mounts over."""
    main, feat = repo
    (feat / ".mcp.json").write_text("")
    git(feat, "add", ".mcp.json")
    git(feat, "commit", "-qm", "a placeholder")
    (feat / ".mcp.json").chmod(0o444)
    git(feat, "rm", "-q", "--cached", ".mcp.json")
    r = land(feat, "check")
    assert r.returncode == 1 and ".mcp.json" in r.stderr and "leftover" not in r.stderr, r.stderr
    # With a write bit: deleting it would leave the removal to commit, so it is not called one either.
    (feat / ".mcp.json").chmod(0o644)
    r = land(feat, "check")
    assert r.returncode == 1 and "(.mcp.json)" in r.stderr and "leftover" not in r.stderr, r.stderr


def test_a_tracked_file_that_was_emptied_is_not_called_a_leftover(repo):
    main, feat = repo
    commit(feat, ".bashrc")
    (feat / ".bashrc").write_text("")
    r = land(feat, "check")
    assert r.returncode == 1 and ".bashrc" in r.stderr and "leftover" not in r.stderr, r.stderr


def test_dirty_tree_refused_at_land(repo):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    (feat / "a.txt").write_text("changed\n")
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert "uncommitted" in r.stderr
    assert git(main, "rev-parse", "main") == before


def test_gate_that_dirties_the_tree_records_nothing(repo):
    main, feat = repo
    git(main, "config", "land.gate", "echo gen > generated.txt")
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode == 1
    (feat / "generated.txt").unlink()
    git(main, "config", "land.gate", "true")
    # nothing was recorded by the dirtying run: only a clean passing run records
    assert "no recorded pass" in land(feat, "status").stdout


def test_integration_branch_not_ancestor_refused(repo):
    main, feat = repo
    commit(feat, "a.txt")
    commit(main, "m.txt")
    assert land(feat, "check").returncode == 0
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert "not an ancestor of HEAD" in r.stderr
    assert git(main, "rev-parse", "main") == before


def test_integration_branch_not_ancestor_refused_no_ff(repo):
    main, feat = repo
    git(main, "config", "land.merge", "no-ff")
    commit(feat, "a.txt")
    commit(main, "m.txt")
    assert land(feat, "check").returncode == 0
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert "not an ancestor of HEAD" in r.stderr
    assert git(main, "rev-parse", "main") == before


def test_landing_into_dirty_main_worktree_refused(repo):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    (main / "base.txt").write_text("dirty\n")
    before = git(main, "rev-parse", "main")
    r = land(feat)
    assert r.returncode != 0
    assert str(main) in r.stderr or "main" in r.stderr
    assert git(main, "rev-parse", "main") == before
    assert (main / "base.txt").read_text() == "dirty\n"


@pytest.mark.parametrize("change", ["add", "modify"])
def test_a_path_the_integration_checkout_cannot_write_is_refused_before_any_file_moves(repo, change):
    # Measured 2026-11-30: in a Claude Code sandbox one file of the main checkout was mounted
    # read-only; git's fast-forward wrote the branch's other files, failed on that one, and left
    # the checkout dirty with the branch unmoved. A directory without write permission stands in
    # for the mount here: git can neither create nor replace a file in it.
    main, feat = repo
    (main / "ro").mkdir()
    commit(main, "ro/keep.txt")
    git(feat, "merge", "-q", "--ff-only", "main")
    commit(feat, "a.txt")
    commit(feat, "ro/new.txt" if change == "add" else "ro/keep.txt", "changed\n")
    assert land(feat, "check").returncode == 0
    before = git(main, "rev-parse", "main")
    (main / "ro").chmod(0o555)
    try:
        st = land(feat, "status")
        r = land(feat)
    finally:
        (main / "ro").chmod(0o755)
    want = "ro/new.txt" if change == "add" else "ro/keep.txt"
    assert r.returncode != 0 and want in r.stderr and "a.txt" not in r.stderr, r.stderr
    assert st.returncode != 0 and want in st.stdout, st.stdout
    assert git(main, "rev-parse", "main") == before
    assert git(main, "status", "--porcelain") == "" and not (main / "a.txt").exists()


def test_ledger_shared_across_worktrees(repo, tmp_path):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    second = tmp_path / "second"
    git(main, "worktree", "add", "-q", "-b", "second", str(second), "feat")
    assert "recorded pass" in land(second, "status").stdout
    assert "no recorded pass" not in land(second, "status").stdout
    # and the ledger is inside the common git dir, never in a worktree
    assert git(second, "status", "--porcelain") == ""
    assert (main / ".git" / "land").exists()


def test_status_reports_without_changing_anything(repo):
    main, feat = repo
    commit(feat, "a.txt")
    before = git(main, "rev-parse", "main")
    r = land(feat, "status")
    assert "no recorded pass" in r.stdout
    assert git(main, "rev-parse", "main") == before


def test_nothing_to_land_when_on_integration_branch(repo):
    main, feat = repo
    r = land(main)
    assert r.returncode == 0
    assert "nothing to land" in r.stdout.lower()


def test_missing_gate_config_is_an_error(repo):
    main, feat = repo
    git(main, "config", "--unset", "land.gate")
    r = land(feat, "check")
    assert r.returncode == 2
    assert "land.gate" in r.stderr


def test_help_documents_exit_codes(repo):
    main, feat = repo
    r = land(feat, "--help")
    assert r.returncode == 0
    assert "exit" in r.stdout.lower() and "land.gate" in r.stdout


def test_never_pushes(repo, tmp_path):
    main, feat = repo
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(main, "remote", "add", "origin", str(bare))
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    assert land(feat).returncode == 0
    assert git(bare, "branch", "--list") == ""


# ---- leak-guard: `land check` refuses a commit that adds a marker, however it was made ----

GUARD = HERE.parent / source_path("private_dot_local") / "bin" / "executable_leak-guard"
FLEET_DECL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-decl"
MARKER_LINE = "see ABC-0001 for details\n"


@pytest.fixture
def real_guard(tmp_path, monkeypatch):
    """The leak-guard of this source tree, run against a fixture HOME whose marker file holds a
    placeholder prefix only, and a fleet record of its own (as tests/test-leak-guard.sh builds)."""
    home = tmp_path / "home"
    (home / ".dotlocal").mkdir(parents=True)
    (home / ".dotlocal" / "git-leak-markers").write_text("\\b(ABC)-(ADR-)?[0-9]+\n")
    (home / ".dotlocal" / "git-leak-sensitive").write_text("placeholder-sensitive-term\n")
    srcbin = tmp_path / "srcbin"
    srcbin.mkdir()
    (srcbin / "fleet-decl").symlink_to(FLEET_DECL)
    record = tmp_path / "rec.yaml"
    record.write_text("projects:\n  seed:\n    scope: seed\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{srcbin}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FLEET_RECORD", str(record))
    monkeypatch.setenv("FLEET_DEVEL_ROOT", str(tmp_path))
    monkeypatch.setenv("LAND_LEAK_CMD", str(GUARD))
    return GUARD


def ledger(main):
    # Absolute: a bare --git-common-dir prints ".git", which Python resolves against the test's own
    # working directory, not the fixture, and finds the real ledger of the checkout it runs from.
    return Path(git(main, "rev-parse", "--path-format=absolute", "--git-common-dir")).joinpath(
        "land", "passed")


def commit_unchecked(root, name, text, msg=None):
    (Path(root) / name).write_text(text)
    git(root, "add", name)
    git(root, "commit", "-q", "--no-verify", "-m", msg or f"add {name}")


def test_a_no_verify_commit_that_adds_a_marker_is_refused_and_nothing_recorded(repo, real_guard):
    main, feat = repo
    commit_unchecked(feat, "a.txt", MARKER_LINE)
    r = land(feat, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ABC-0001" in r.stderr          # leak-guard's own report reaches the user
    assert "land check" in r.stderr        # and land says what to do
    assert not ledger(main).exists()


def test_a_marker_a_later_commit_removes_is_still_refused(repo, real_guard):
    main, feat = repo
    commit_unchecked(feat, "a.txt", MARKER_LINE)
    commit_unchecked(feat, "a.txt", "clean now\n", msg="remove it")
    r = land(feat, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ABC-0001" in r.stderr
    assert not ledger(main).exists()


def test_a_marker_only_in_a_commit_message_is_refused(repo, real_guard):
    main, feat = repo
    commit_unchecked(feat, "a.txt", "clean\n", msg="work on ABC-0002")
    r = land(feat, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ABC-0002" in r.stderr
    assert not ledger(main).exists()


def test_a_clean_branch_passes_the_real_guard_and_lands(repo, real_guard):
    main, feat = repo
    commit(feat, "a.txt")
    assert not ledger(main).exists()
    assert land(feat, "check").returncode == 0
    assert ledger(main).exists()           # the control: ledger() names the fixture's ledger
    assert land(feat).returncode == 0


def test_merge_refuses_after_a_message_is_amended_to_add_a_marker(repo, real_guard):
    main, feat = repo
    commit(feat, "a.txt")
    assert land(feat, "check").returncode == 0
    git(feat, "commit", "-q", "--amend", "--no-verify", "-m", "add a.txt for ABC-0003")
    r = land(feat)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "leak-guard" in r.stderr
    assert git(main, "rev-parse", "main") != git(feat, "rev-parse", "HEAD")
    assert land(feat, "status").returncode == 1


def test_a_missing_leak_guard_refuses_and_names_it(repo, monkeypatch, tmp_path):
    main, feat = repo
    monkeypatch.delenv("LAND_LEAK_CMD")
    empty = tmp_path / "emptybin"
    empty.mkdir()
    (empty / "git").symlink_to(shutil.which("git"))
    monkeypatch.setenv("PATH", str(empty))
    commit(feat, "a.txt")
    r = land(feat, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "leak-guard" in r.stderr
    assert not ledger(main).exists()


def test_leak_guard_beside_land_is_found_when_not_on_path(repo, monkeypatch, tmp_path):
    main, feat = repo
    monkeypatch.delenv("LAND_LEAK_CMD")
    gitbin = tmp_path / "gitbin"           # on PATH: git only
    gitbin.mkdir()
    (gitbin / "git").symlink_to(shutil.which("git"))
    beside = tmp_path / "beside"           # not on PATH: land and a leak-guard beside it
    beside.mkdir()
    # a copy, since a symlink's real path is the source tree
    shutil.copy(TOOL, beside / "land")
    (beside / "leak-guard").write_text("#!/bin/sh\necho fake-guard-ran >&2\nexit 1\n")
    (beside / "leak-guard").chmod(0o755)
    commit(feat, "a.txt")
    r = subprocess.run([sys.executable, str(beside / "land"), "check"], cwd=str(feat),
                       capture_output=True, text=True,
                       env={**os.environ, "PATH": str(gitbin)})
    assert r.returncode == 1 and "fake-guard-ran" in r.stderr, r.stdout + r.stderr


def test_a_marker_added_in_a_merge_commit_itself_is_refused(repo, real_guard):
    main, feat = repo
    commit(main, "m.txt")                  # main moves on, so the merge below is a real one
    commit(feat, "a.txt")
    git(feat, "merge", "-q", "--no-commit", "--no-ff", "main")
    (Path(feat) / "evil.txt").write_text(MARKER_LINE)
    git(feat, "add", "evil.txt")
    git(feat, "commit", "-q", "--no-verify", "-m", "merge main")
    r = land(feat, "check")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ABC-0001" in r.stderr
    assert not ledger(main).exists()


def write_fake_guard(tmp_path, monkeypatch, body):
    fake = tmp_path / "fake-leak-guard"
    fake.write_text("#!/bin/sh\n" + body)
    fake.chmod(0o755)
    monkeypatch.setenv("LAND_LEAK_CMD", str(fake))


def test_an_old_leak_guard_without_range_is_named_not_blamed_on_a_marker(repo, monkeypatch, tmp_path):
    main, feat = repo
    write_fake_guard(tmp_path, monkeypatch, "echo \"leak-guard: unknown mode 'range'\" >&2\nexit 2\n")
    commit(feat, "a.txt")
    r = land(feat, "status")
    said = r.stdout + r.stderr
    assert r.returncode == 1, said
    assert "no `range` mode" in said and "apply" in said, said
    assert "unknown mode" in said          # its own report is shown, not thrown away
    assert "rewrite those commits" not in said


def test_status_and_merge_show_leak_guards_own_reason(repo, monkeypatch, tmp_path):
    main, feat = repo
    write_fake_guard(tmp_path, monkeypatch, "echo 'leak-guard: the marker file is empty' >&2\nexit 1\n")
    commit(feat, "a.txt")
    for args in (("status",), ()):
        r = land(feat, *args)
        said = r.stdout + r.stderr
        assert r.returncode == 1, said
        assert "the marker file is empty" in said, said


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
