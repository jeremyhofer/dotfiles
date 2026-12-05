#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-staged-run's tripwire: a commit gate may read the repository and must not change it.

Run: python3 tests/apply-suites.py run suite-git-staged-run
 or: uv run --script tests/test-git-staged-run.py [-k <pattern>]

Every case drives a REAL `git commit` in a scratch repository whose pre-commit hook runs
`git-staged-run sh <gate>`, so GIT_INDEX_FILE (and any other variable git gives a hook) is set as in
production. The gate is a small script that does one thing to the repository it is gating. Nothing
here touches any repository but the scratch ones: git ignores the machine's configuration, and the
source copy of git-staged-run is the one under test, never a deployed one.

Held: a gate that changes nothing passes (a lint-staged style rewrite and re-add included, a partial
commit too); a gate that changes the shared config, HEAD, the current branch's commit or the set of
paths the index lists is refused, by whatever route (a variable, `git -C .` from the root); other
sessions' `branch.*` config keys are not a breach; a fingerprint that cannot be read, before or
after, fails the gate saying so; a gate's own failing status is kept; unstaged edits come back.
"""
import os
import sys
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_git-staged-run"
REAL_GIT = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True).stdout.strip()


class Rig:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.repo = tmp / "r"
        self.gate_path = tmp / "gate.sh"
        self.ran = tmp / "ran"
        bindir = tmp / "bin"
        bindir.mkdir()
        tool = bindir / "git-staged-run"
        tool.write_text(TOOL.read_text())
        tool.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
        self.env.update(
            GIT_CONFIG_GLOBAL=str(HERE / "git-isolated.gitconfig"), GIT_CONFIG_NOSYSTEM="1",
            PATH=f"{bindir}:{os.environ['PATH']}")
        self.git("init", "-q", str(self.repo), cwd=tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t.invalid"), ("commit.gpgsign", "false")):
            self.git("config", k, v)
        (self.repo / "a.txt").write_text("a\n")
        (self.repo / "b.txt").write_text("b\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "seed")
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text('#!/bin/sh\n[ -n "${SHIM_DIR:-}" ] && PATH="$SHIM_DIR:$PATH"\n'
                        f'exec git-staged-run sh "{self.gate_path}"\n')
        hook.chmod(0o755)
        with open(self.repo / "a.txt", "a") as f:
            f.write("more\n")
        self.git("add", "a.txt")

    def git(self, *args, cwd=None, env=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=env or self.env,
                              capture_output=True, text=True)

    def gate(self, body):
        self.gate_path.write_text(f'touch "{self.ran}"\n{body}\n')

    def commit(self, *extra, env=None):
        r = self.git("commit", "-qm", "change", *extra, env=env)
        self.out = r.stdout + r.stderr
        return r.returncode

    def direct(self):
        """Run git-staged-run in the repository, outside any commit."""
        r = subprocess.run(["git-staged-run", "sh", str(self.gate_path)], cwd=self.repo,
                           env=self.env, capture_output=True, text=True)
        self.out = r.stdout + r.stderr
        return r.returncode

    def shim_commit(self, fail_on):
        """Commit with a git shim first on the HOOK's PATH (git puts its own directory ahead of the
        caller's, so only the hook can put the shim first) that fails the n-th ls-files call."""
        shim = self.tmp / "shim"
        shim.mkdir(exist_ok=True)
        count = self.tmp / "count"
        count.unlink(missing_ok=True)
        (shim / "git").write_text(f"""#!/bin/sh
for a in "$@"; do
  if [ "$a" = ls-files ]; then
    n=$(cat "{count}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{count}"
    [ "$n" = "{fail_on}" ] && exit 9
  fi
done
exec "{REAL_GIT}" "$@"
""")
        (shim / "git").chmod(0o755)
        return self.commit(env={**self.env, "SHIM_DIR": str(shim)})

    @property
    def committed(self):
        return self.git("rev-list", "--count", "HEAD").stdout.strip() == "2"


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# --- no false alarm ---------------------------------------------------------------------------
def test_clean_gate_passes(rig):
    rig.gate("exit 0")
    assert rig.commit() == 0 and rig.committed and rig.ran.exists()


def test_failing_gate_refuses_the_commit(rig):
    rig.gate("exit 3")
    assert rig.commit() != 0 and not rig.committed


def test_failing_gate_that_breaches_nothing_keeps_its_own_status(rig):
    rig.gate("exit 3")
    assert rig.direct() == 3


def test_partial_commit_passes(rig):
    rig.gate("exit 0")
    (rig.repo / "b.txt").write_text("c\n")
    rig.git("add", "b.txt")
    assert rig.commit("a.txt") == 0 and rig.committed


def test_lint_staged_style_rewrite_and_readd_passes(rig):
    rig.gate("echo formatted >> a.txt; git add a.txt")
    assert rig.commit() == 0 and rig.committed
    assert rig.git("show", "HEAD:a.txt").stdout.splitlines()[-1] == "formatted"


def test_unstaged_edits_are_put_back_after_a_passing_gate(rig):
    rig.gate("exit 0")
    with open(rig.repo / "b.txt", "a") as f:
        f.write("dirty\n")
    assert rig.commit() == 0
    assert (rig.repo / "b.txt").read_text().splitlines()[-1] == "dirty"


# --- set aside, and put back (added with the Python port: the cases above never read the gate's view) ---
def test_the_gate_sees_the_staged_version_not_the_disk(rig):
    rig.gate(f'cat a.txt > "{rig.tmp}/seen-a"; cat b.txt > "{rig.tmp}/seen-b"')
    with open(rig.repo / "a.txt", "a") as f:
        f.write("on disk only\n")        # a staged file with further edits on disk
    (rig.repo / "b.txt").write_text("b\nunstaged\n")   # an unstaged edit to a tracked file
    assert rig.commit() == 0
    assert (rig.tmp / "seen-a").read_text() == "a\nmore\n"
    assert (rig.tmp / "seen-b").read_text() == "b\n"
    assert (rig.repo / "a.txt").read_text() == "a\nmore\non disk only\n"
    assert (rig.repo / "b.txt").read_text() == "b\nunstaged\n"
    assert rig.git("show", "HEAD:a.txt").stdout == "a\nmore\n"


def test_untracked_files_stay_visible_to_the_gate(rig):
    rig.gate(f'cat u.txt > "{rig.tmp}/seen-u"')
    (rig.repo / "u.txt").write_text("untracked\n")
    assert rig.commit() == 0 and (rig.tmp / "seen-u").read_text() == "untracked\n"


def test_a_rewrite_that_conflicts_is_undone_and_named(rig):
    rig.env["TMPDIR"] = str(rig.tmp)
    rig.gate("echo rewritten >> b.txt")
    (rig.repo / "b.txt").write_text("b\ndirty\n")
    assert rig.direct() == 0
    assert (rig.repo / "b.txt").read_text() == "b\ndirty\n"
    assert "your unstaged edits are back" in rig.out and "git-staged-run-rewrite." in rig.out
    assert "rewritten" in next(rig.tmp.glob("git-staged-run-rewrite.*")).read_text()
    assert not list(rig.tmp.glob("git-staged-run-unstaged.*"))


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write into a directory with no write bit")
def test_edits_that_cannot_go_back_are_kept_named_and_exit_1(rig):
    rig.env["TMPDIR"] = str(rig.tmp)
    rig.gate("echo rewritten >> b.txt; chmod a-w .")
    (rig.repo / "b.txt").write_text("b\ndirty\n")
    try:
        rc = rig.direct()
    finally:
        rig.repo.chmod(0o755)
    assert rc == 1
    assert "YOUR UNSTAGED EDITS COULD NOT BE PUT BACK" in rig.out and "Reapply them with: git apply" in rig.out
    patch = next(rig.tmp.glob("git-staged-run-unstaged.*"))
    assert str(patch) in rig.out and "+dirty" in patch.read_text()
    assert str(next(rig.tmp.glob("git-staged-run-rewrite.*"))) in rig.out


# --- each watched item --------------------------------------------------------------------------
def test_config_change_is_refused_and_named(rig):
    rig.gate("git config core.bare true")
    assert rig.commit() != 0 and not rig.committed
    assert "config:" in rig.out and "> core.bare=true" in rig.out and "changed the repository" in rig.out


def test_branch_switch_refuses_and_names_head(rig):
    rig.gate("git checkout -q -b other")
    assert rig.commit() != 0 and not rig.committed and "HEAD: was" in rig.out


def test_symbolic_ref_to_another_branch_refuses(rig):
    rig.gate("git symbolic-ref HEAD refs/heads/x")
    assert rig.commit() != 0 and "HEAD: was" in rig.out


def test_moving_the_current_branch_refuses_and_names_branch_ref(rig):
    rig.gate('git update-ref "$(git symbolic-ref HEAD)" "$(git hash-object -t commit --stdin -w <<X\n'
             'tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904\nauthor t <t@t> 0 +0000\n'
             'committer t <t@t> 0 +0000\n\nmoved\nX\n)"')
    assert rig.commit() != 0 and not rig.committed and "branch ref:" in rig.out


def test_path_dropped_from_the_index_refuses(rig):
    rig.gate("git rm --cached -q b.txt")
    assert rig.commit() != 0 and not rig.committed
    assert "index paths:" in rig.out and "< b.txt" in rig.out


def test_path_added_to_the_index_refuses(rig):
    rig.gate("echo n > new.txt; git add new.txt")
    assert rig.commit() != 0 and "> new.txt" in rig.out


def test_branch_sections_from_another_session_do_not_trip_it(rig):
    rig.gate("git config branch.other.remote origin; git config branch.other.merge refs/heads/other")
    assert rig.commit() == 0 and rig.committed


def test_branch_write_beside_a_real_config_change_still_refuses(rig):
    rig.gate("git config core.bare true; git config branch.other.remote origin")
    assert rig.commit() != 0
    assert "bare=true" in rig.out and "branch.other" not in rig.out


def test_route_with_no_variable_is_refused(rig):
    rig.gate('cd "$(git rev-parse --show-toplevel)" && '
             "env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_WORK_TREE git -C . config core.bare true")
    assert rig.commit() != 0 and "config:" in rig.out


# --- outside a commit, in a merge, with a failing gate --------------------------------------------
def test_outside_a_commit_a_passing_gate_that_changed_config_exits_1(rig):
    rig.gate("git config core.bare true")
    assert rig.direct() == 1 and "config:" in rig.out


def test_run_as_sh_file_the_line_2_launcher_still_works(rig):
    # The line-2 shell launcher's coverage: every other case runs the tool as an executable copy
    # (one process launch); this one runs the file as `sh <file>`, which a caller without the exec bit
    # meets. The gate changes the config, so a launcher that never reached the tool shows as exit 127.
    rig.gate("git config core.bare true")
    r = subprocess.run(["sh", str(TOOL), "sh", str(rig.gate_path)], cwd=rig.repo, env=rig.env,
                       capture_output=True, text=True)
    assert r.returncode == 1 and "config:" in r.stdout + r.stderr


def test_merge_state_still_gets_the_tripwire(rig):
    rig.gate("git config core.bare true")
    head = rig.git("rev-parse", "HEAD").stdout.strip()
    (rig.repo / ".git" / "MERGE_HEAD").write_text(head + "\n")
    assert rig.direct() == 1 and "config:" in rig.out


def test_failed_and_breached_keeps_the_gates_status_and_reports(rig):
    rig.gate("git config core.bare true; exit 3")
    assert rig.direct() == 3 and "config:" in rig.out


def test_a_breach_still_puts_unstaged_edits_back(rig):
    rig.gate("git config core.bare true")
    with open(rig.repo / "b.txt", "a") as f:
        f.write("dirty\n")
    assert rig.commit() != 0
    assert (rig.repo / "b.txt").read_text().splitlines()[-1] == "dirty"


# --- fail closed ----------------------------------------------------------------------------------
def test_fingerprint_after_the_gate_unreadable_is_refused_saying_so(rig):
    rig.gate("exit 0")
    assert rig.shim_commit(2) != 0 and not rig.committed and rig.ran.exists()
    assert "could not run" in rig.out and "after" in rig.out


def test_fingerprint_before_the_gate_unreadable_refuses_without_running_it(rig):
    rig.gate("exit 0")
    assert rig.shim_commit(1) != 0 and not rig.committed and not rig.ran.exists()
    assert "before the gate" in rig.out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
