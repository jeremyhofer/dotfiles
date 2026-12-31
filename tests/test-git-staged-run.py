#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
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

The hook and each stand-in `git` are made by tests/stand_in.py, and the tool is a link to the source
file, so no case writes a new program file; the helper says what that form no longer tests.

Held: a gate that changes nothing passes (a lint-staged style rewrite and re-add included, a partial
commit too); a gate that changes the shared config, HEAD, the current branch's commit or the set of
paths the index lists is refused, by whatever route (a variable, `git -C .` from the root); other
sessions' `branch.*` and `worktrunk.state.*` config keys are not a breach, and every other key is; a fingerprint that cannot be read, before or
after, fails the gate saying so; a gate's own failing status is kept; unstaged edits come back.

Held as well: when what is staged changes while the gate runs, the gate runs once more on the new
staged state, and the commit is refused if that run fails or if the state changes again. There a second
process, not the gate, changes the repository at a fixed point of each run (`meanwhile`).

Held too: a copy of the unstaged edits is under refs/git-staged-run/ before anything changes; only a
conflict, a failed git call or a killed run leaves it; a conflict undoes only the conflicting files.

Held last: no edit is lost when a git call fails or is cut off, nor when SIGINT, SIGTERM or SIGKILL
reaches the tool's process group or one git child, at any of the tool's git launches.
"""
import contextlib
import os
import random
import re
import signal
import sys
import subprocess
import threading
import time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402
from stand_in import stand_in  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_git-staged-run"
REAL_GIT = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True).stdout.strip()


class Rig:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.repo = tmp / "r"
        self.gate_path = tmp / "gate.sh"
        self.ran = tmp / "ran"
        bindir = tmp / "bin"
        bindir.mkdir()
        # A link: the tool is only run and read through it.
        (bindir / "git-staged-run").symlink_to(TOOL)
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
        stand_in(hook, '[ -n "${SHIM_DIR:-}" ] && PATH="$SHIM_DIR:$PATH"\n'
                       f'exec git-staged-run sh "{self.gate_path}"')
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
        stand_in(shim / "git", f"""for a in "$@"; do
  if [ "$a" = ls-files ]; then
    n=$(cat "{count}" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{count}"
    [ "$n" = "{fail_on}" ] && exit 9
  fi
done
exec "{REAL_GIT}" "$@"
""")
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
    # As a formatter does, it changes nothing in a file that is already formatted.
    rig.gate("grep -q formatted a.txt || echo formatted >> a.txt; git add a.txt")
    assert rig.commit() == 0 and rig.committed, rig.out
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


# --- the copy under refs/git-staged-run/, and what a conflict undoes -------------------------------
TEN = "".join(f"line{n}\n" for n in range(1, 11))


def kept(rig):
    return rig.git("for-each-ref", "--format=%(refname)", "refs/git-staged-run").stdout.split()


def blob(rig, ref, name):
    return rig.git("show", f"{ref}:{name}").stdout


def seed(rig, name, text=TEN):
    """A tracked file with this content, committed, so an unstaged edit can be made to it."""
    path = rig.repo / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    rig.git("add", "--", name)
    rig.git("commit", "-q", "--no-verify", "-m", "file", "--", name)
    return path


def printed(rig, label):
    """The command the message prints under `label`, exactly as printed."""
    lines = rig.out.splitlines()
    return lines[next(i for i, x in enumerate(lines) if x.strip() == label) + 1].strip()


def sh(rig, command):
    # From outside the repository: a printed command must not depend on where it is pasted.
    return subprocess.run(["sh", "-c", command], cwd=rig.tmp, env=rig.env, capture_output=True, text=True)


def test_a_conflict_undoes_only_the_conflicting_file(rig):
    c = seed(rig, "c.txt")
    c.write_text(TEN.replace("line2\n", "mine2\n"))
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("echo theirs >> b.txt; sed -i.bak s/line9/theirs9/ c.txt; rm c.txt.bak; echo theirs >> a.txt")
    index = rig.git("ls-files", "-s").stdout
    assert rig.direct() == 0, rig.out
    assert (rig.repo / "b.txt").read_text() == "b\nmine\n"
    assert c.read_text() == TEN.replace("line2\n", "mine2\n").replace("line9", "theirs9")
    assert (rig.repo / "a.txt").read_text() == "a\nmore\ntheirs\n"
    assert rig.git("ls-files", "-s").stdout == index
    assert "your unstaged edits are back" in rig.out and "\n    b.txt\n" in rig.out
    assert "c.txt" not in rig.out and "a.txt" not in rig.out
    assert "another session" in rig.out and "tell that session" in rig.out
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch")
    rewrite = blob(rig, ref, "rewrite.patch")
    assert "+theirs" in rewrite and "c.txt" not in rewrite and "a.txt" not in rewrite


@pytest.mark.parametrize("line", [5, 6], ids=["same line", "next line"])
def test_an_edit_on_the_same_or_the_next_line_is_undone_and_kept(rig, line):
    f = seed(rig, "f.txt")
    mine = TEN.replace("line5\n", "mine\n")
    f.write_text(mine)
    rig.gate(f"sed -i.bak {line}s/.*/theirs/ f.txt; rm f.txt.bak")
    assert rig.direct() == 0, rig.out
    assert f.read_text() == mine
    [ref] = kept(rig)
    assert "+theirs" in blob(rig, ref, "rewrite.patch")


def test_two_appends_at_the_end_of_one_file(rig):
    f = seed(rig, "f.txt")
    f.write_text(TEN + "mine\n")
    rig.gate("echo theirs >> f.txt")
    assert rig.direct() == 0, rig.out
    assert f.read_text() == TEN + "mine\n"
    [ref] = kept(rig)
    assert "+theirs" in blob(rig, ref, "rewrite.patch")


def test_a_file_the_command_rewrote_is_undone_and_the_printed_commands_work(rig):
    # A space and a glob character in the path: the printed commands must quote and match it.
    f = seed(rig, "sub dir/f[1].txt")
    f.write_text(TEN + "mine\n")
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate('printf "rewritten\\n" > "sub dir/f[1].txt"')
    assert rig.direct() == 0, rig.out
    assert f.read_text() == TEN + "mine\n"
    [ref] = kept(rig)
    shown = sh(rig, printed(rig, "Show the copy:"))
    assert shown.returncode == 0 and "+rewritten" in shown.stdout and "+mine" in shown.stdout
    r = sh(rig, printed(rig, "Put it back:"))
    assert r.returncode == 0, r.stderr
    assert f.read_text() == "rewritten\n" and (rig.repo / "b.txt").read_text() == "b\nmine\n"
    r = sh(rig, printed(rig, "Delete the copy:"))
    assert r.returncode == 0 and kept(rig) == [], r.stderr


def test_a_file_the_command_staged_is_named_and_the_others_come_back(rig):
    (rig.repo / "a.txt").write_text("a\nmore\nmine-a\n")
    (rig.repo / "b.txt").write_text("b\nmine-b\n")
    c = seed(rig, "c.txt")
    c.write_text(TEN + "mine-c\n")
    rig.gate("echo formatted >> b.txt; git add b.txt; echo theirs >> c.txt")
    assert rig.direct() == 1, rig.out
    assert "COULD NOT BE PUT BACK" in rig.out and "\n    b.txt\n" in rig.out
    assert (rig.repo / "a.txt").read_text() == "a\nmore\nmine-a\n"
    assert (rig.repo / "b.txt").read_text() == "b\nformatted\n"
    [ref] = kept(rig)
    assert "+mine-b" in blob(rig, ref, "unstaged.patch")
    # c.txt was undone as well, so "put it back" restores it even though b.txt then refuses.
    assert c.read_text() == TEN + "mine-c\n"
    assert sh(rig, printed(rig, "Put it back:")).returncode != 0
    assert c.read_text() == TEN + "theirs\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write into a directory with no write bit")
def test_edits_that_cannot_go_back_are_kept_named_and_exit_1(rig):
    rig.gate("echo rewritten >> b.txt; chmod a-w .")
    (rig.repo / "b.txt").write_text("b\ndirty\n")
    try:
        rc = rig.direct()
    finally:
        rig.repo.chmod(0o755)
    assert rc == 1
    assert "YOUR UNSTAGED EDITS COULD NOT BE PUT BACK" in rig.out and "\n    b.txt\n" in rig.out
    [ref] = kept(rig)
    assert "+dirty" in blob(rig, ref, "unstaged.patch") and "+rewritten" in blob(rig, ref, "rewrite.patch")
    r = sh(rig, printed(rig, "Put it back:"))
    assert r.returncode == 0, r.stderr
    assert (rig.repo / "b.txt").read_text() == "b\ndirty\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write into a directory with no write bit")
def test_edits_that_cannot_be_set_aside_stop_the_run_and_leave_no_ref(rig):
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("exit 0")
    rig.repo.chmod(0o555)
    try:
        rc = rig.direct()
    finally:
        rig.repo.chmod(0o755)
    assert rc == 1 and not rig.ran.exists() and "could not set the unstaged edits aside" in rig.out
    assert kept(rig) == [] and (rig.repo / "b.txt").read_text() == "b\nmine\n"


def test_the_copy_exists_while_the_command_runs_and_a_clean_run_leaves_none(rig):
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate('git show "$(git for-each-ref --format="%(refname)" refs/git-staged-run):unstaged.patch" '
             f'> "{rig.tmp}/during"')
    assert rig.direct() == 0, rig.out
    assert "+mine" in (rig.tmp / "during").read_text()
    assert kept(rig) == [] and (rig.repo / "b.txt").read_text() == "b\nmine\n"


def test_a_clean_run_leaves_no_ref_even_with_a_reflog(rig):
    rig.git("config", "core.logAllRefUpdates", "always")
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("git pack-refs --all")     # the ref is no longer a loose file when the command ends
    assert rig.direct() == 0, rig.out
    assert kept(rig) == []


def test_a_killed_run_leaves_the_copy(rig):
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("kill -9 $PPID")
    assert rig.direct() != 0
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch")


def test_a_copy_that_cannot_be_written_stops_before_anything_changes(rig):
    rig.git("update-ref", "refs/git-staged-run", "HEAD")   # a ref in the way of the folder
    (rig.repo / "b.txt").write_text("b\nmine\n")
    before = os.stat(rig.repo / "b.txt").st_mtime_ns
    rig.gate("exit 0")
    assert rig.direct() == 1 and not rig.ran.exists()
    assert os.stat(rig.repo / "b.txt").st_mtime_ns == before
    assert "could not keep a copy" in rig.out and "refs/git-staged-run" in rig.out


def test_the_copy_needs_no_identity_and_survives_gc(rig):
    for key in ("user.name", "user.email"):
        rig.git("config", "--unset", key)
    rig.git("config", "user.useConfigOnly", "true")
    rig.git("config", "commit.gpgsign", "true")
    (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("echo theirs >> b.txt")
    assert rig.direct() == 0, rig.out
    assert rig.git("gc", "-q", "--prune=now").returncode == 0
    [ref] = kept(rig)
    assert "+theirs" in blob(rig, ref, "rewrite.patch")


def test_two_linked_worktrees_at_once_keep_two_copies(rig):
    trees = []
    for n in ("one", "two"):
        tree = rig.tmp / n
        assert rig.git("worktree", "add", "-q", "--detach", str(tree)).returncode == 0
        (tree / "b.txt").write_text(f"b\nmine-{n}\n")
        gate = rig.tmp / f"gate-{n}.sh"
        # Each gate waits for the other, so both copies are written while both runs are live.
        gate.write_text(f'touch "{rig.tmp}/at-{n}"; i=0\n'
                        f'while [ ! -e "{rig.tmp}/at-one" ] || [ ! -e "{rig.tmp}/at-two" ]; do\n'
                        '  i=$((i + 1)); [ $i -lt 600 ] || exit 9; sleep 0.05\ndone\n'
                        f'echo theirs-{n} >> b.txt\n')
        trees.append((n, tree, gate))
    runs = [subprocess.Popen(["git-staged-run", "sh", str(g)], cwd=t, env=rig.env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _, t, g in trees]
    assert [r.wait(timeout=60) for r in runs] == [0, 0]
    refs = kept(rig)
    assert len(refs) == 2
    both = sorted(blob(rig, r, "unstaged.patch") + blob(rig, r, "rewrite.patch") for r in refs)
    assert "+mine-one" in both[0] + both[1] and "+mine-two" in both[0] + both[1]
    for text in both:
        assert ("mine-one" in text) == ("theirs-one" in text) != ("mine-two" in text)


@pytest.mark.parametrize("edit, launches", [(False, 5), (True, 8)], ids=["clean tree", "unstaged edit"])
def test_git_launches(rig, edit, launches):
    shim = rig.tmp / "shim"
    shim.mkdir()
    stand_in(shim / "git", f'echo "$*" >> "{rig.tmp}/launches"\nexec "{REAL_GIT}" "$@"')
    if edit:
        (rig.repo / "b.txt").write_text("b\nmine\n")
    rig.gate("exit 0")
    rig.env["PATH"] = f"{shim}:{rig.env['PATH']}"
    r = subprocess.run(["git-staged-run", "sh", str(rig.gate_path)], cwd=rig.repo, env=rig.env)
    assert r.returncode == 0
    assert len((rig.tmp / "launches").read_text().splitlines()) == launches


@pytest.mark.parametrize("edit, launches", [(False, 8), (True, 14)], ids=["clean tree", "unstaged edit"])
def test_git_launches_of_two_runs(rig, edit, launches):
    shim = rig.tmp / "shim"
    shim.mkdir()
    stand_in(shim / "git", f'echo "$*" >> "{rig.tmp}/launches"\nexec "{REAL_GIT}" "$@"')
    if edit:
        (rig.repo / "b.txt").write_text("b\nmine\n")
    # The gate's own `git add` does not go through the shim.
    rig.gate(f'grep -q formatted a.txt || {{ echo formatted >> a.txt; "{REAL_GIT}" add a.txt; }}')
    rig.env["PATH"] = f"{shim}:{rig.env['PATH']}"
    assert rig.direct() == 0 and "the second run passed" in rig.out, rig.out
    assert len((rig.tmp / "launches").read_text().splitlines()) == launches


def test_help_says_what_the_copy_can_hold_and_what_sends_it(rig):
    out = " ".join(subprocess.run(["git-staged-run", "--help"], env=rig.env, capture_output=True,
                                  text=True).stdout.split())
    assert "nobody reviewed" in out and "A plain push does not send it" in out
    assert "git push --mirror" in out


# --- what is staged changes while the gate runs ---------------------------------------------------
JUDGE = 'if grep -n FAULT *.txt; then echo "gate: FAULT"; exit 7; fi'
WAIT = 60


@contextlib.contextmanager
def meanwhile(rig, acts, judge=JUDGE):
    """The gate judges the files first, then waits while this process does acts[n] in its n-th run. So
    nothing an act changes is judged by the run it is made in. An act gets no variable of the hook's."""
    d = rig.tmp / "meanwhile"
    d.mkdir()
    for n in acts:
        (d / f"act-{n}").touch()
    rig.gate(f"""n=$(($(cat "{d}/runs" 2>/dev/null || echo 0) + 1)); echo $n > "{d}/runs"
{judge}
[ -e "{d}/act-$n" ] || exit 0
touch "{d}/at-$n"; i=0
until [ -e "{d}/go-$n" ]; do i=$((i + 1)); [ $i -lt {WAIT * 20} ] || exit 9; sleep 0.05; done""")
    stop, errors = threading.Event(), []

    def other():
        try:
            for n in sorted(acts):
                while not (d / f"at-{n}").exists():
                    if stop.wait(0.01):
                        return
                try:
                    acts[n]()
                finally:
                    (d / f"go-{n}").touch()
        except BaseException as e:
            errors.append(e)

    t = threading.Thread(target=other)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join()
    assert not errors, errors


def runs(rig):
    return int((rig.tmp / "meanwhile" / "runs").read_text())


def stage(rig, name, text, tree=None):
    """What the other session does: write a tracked file and `git add` it."""
    def act():
        ((tree or rig.repo) / name).write_text(text)
        r = rig.git("add", "--", name, cwd=tree)
        assert r.returncode == 0, r.stderr
    return act


def both(*acts):
    return lambda: [a() for a in acts]


def test_a_fault_staged_while_the_gate_runs_refuses_the_commit(rig):
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\nFAULT\n")}):
        rc = rig.commit()
    assert rc != 0 and not rig.committed, rig.out
    assert runs(rig) == 2
    assert "\n    b.txt\n" in rig.out and "now part of this commit" in rig.out
    assert "refusing: the second run failed" in rig.out and "changed again" not in rig.out
    assert "a.txt" not in rig.out


def test_a_good_change_staged_while_the_gate_runs_is_judged_named_and_committed(rig):
    with meanwhile(rig, {1: both(stage(rig, "b.txt", "b\ntheirs\n"), stage(rig, "a.txt", "a\ntheirs\n"))}):
        rc = rig.commit()
    assert rc == 0 and rig.committed, rig.out
    assert runs(rig) == 2
    assert rig.git("show", "HEAD:b.txt").stdout == "b\ntheirs\n"
    assert "\n    a.txt\n    b.txt\n" in rig.out and "now part of this commit" in rig.out
    assert "the second run passed" in rig.out and "refusing" not in rig.out


def test_a_state_that_changes_again_in_the_second_run_refuses_the_commit(rig):
    c = seed(rig, "c.txt")
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n"), 2: stage(rig, "c.txt", "again\n")}):
        rc = rig.commit()
    assert rc != 0 and rig.git("log", "--format=%s", "-1").stdout == "file\n", rig.out
    assert runs(rig) == 2 and c.read_text() == "again\n"
    assert "refusing: what is staged changed again" in rig.out and "second run failed" not in rig.out
    assert "\n    c.txt\n" in rig.out.split("changed again")[1]
    assert "run again on its own result, a gate must change nothing." in rig.out


def test_a_gate_that_stages_a_new_change_on_every_run_is_refused(rig):
    rig.gate("echo formatted >> a.txt; git add a.txt")
    assert rig.commit() != 0 and not rig.committed
    assert "changed again" in rig.out and "\n    a.txt\n" in rig.out


def test_a_change_of_mode_alone_is_judged(rig):
    def act():
        (rig.repo / "b.txt").chmod(0o755)
        rig.git("add", "b.txt")
    with meanwhile(rig, {1: act}, judge='[ ! -x b.txt ] || { echo "gate: mode"; exit 7; }'):
        rc = rig.commit()
    assert rc != 0 and not rig.committed and runs(rig) == 2, rig.out
    assert "\n    b.txt\n" in rig.out and "second run failed" in rig.out


def test_an_empty_file_that_was_only_announced_and_is_then_added_is_judged(rig):
    # `git add -N` lists the path with the empty blob and keeps it out of the commit; `git add` of the
    # empty file leaves mode, blob and path the same, and puts it in.
    (rig.repo / "e.txt").touch()
    rig.git("add", "-N", "e.txt")
    (rig.repo / "e.txt").unlink()
    with meanwhile(rig, {1: stage(rig, "e.txt", "")}):
        rc = rig.commit()
    assert rc == 0 and runs(rig) == 2, rig.out
    assert "\n    e.txt\n" in rig.out and "e.txt" in rig.git("ls-tree", "--name-only", "HEAD").stdout


def test_a_refresh_of_the_index_is_no_change(rig):
    def act():
        os.utime(rig.repo / "b.txt", (1, 1))
        rig.git("update-index", "--refresh")
    with meanwhile(rig, {1: act}):
        assert rig.commit() == 0, rig.out
    assert runs(rig) == 1 and "staged" not in rig.out


def test_a_first_run_that_fails_is_not_repeated_and_keeps_its_status(rig):
    rig.gate(f'echo x >> "{rig.tmp}/count"; echo fixed >> b.txt; git add b.txt; exit 3')
    assert rig.direct() == 3
    assert (rig.tmp / "count").read_text() == "x\n"
    assert "\n    b.txt\n" in rig.out and "part of this commit" not in rig.out


def test_the_second_run_does_not_read_an_unstaged_edit_made_during_the_first(rig):
    seed(rig, "c.txt")
    act = both(stage(rig, "b.txt", "b\ntheirs\n"), lambda: (rig.repo / "c.txt").write_text(TEN + "FAULT\n"))
    with meanwhile(rig, {1: act}):
        rc = rig.commit()
    assert rc == 0 and runs(rig) == 2, rig.out
    assert (rig.repo / "c.txt").read_text() == TEN + "FAULT\n"
    assert rig.git("show", "HEAD:c.txt").stdout == TEN and kept(rig) == []


def test_a_fault_that_is_staged_and_already_mended_on_disk_refuses_the_commit(rig):
    act = both(stage(rig, "b.txt", "b\nFAULT\n"), lambda: (rig.repo / "b.txt").write_text("b\nmended\n"))
    with meanwhile(rig, {1: act}):
        rc = rig.commit()
    assert rc != 0 and not rig.committed and runs(rig) == 2, rig.out
    assert "second run failed" in rig.out
    assert (rig.repo / "b.txt").read_text() == "b\nmended\n" and kept(rig) == []


def test_edits_made_before_and_during_both_runs_are_all_there_afterwards(rig):
    for name in ("c.txt", "d.txt", "e.txt"):
        seed(rig, name)
    (rig.repo / "a.txt").write_text("a\nmore\nmine\n")
    (rig.repo / "c.txt").write_text(TEN.replace("line2\n", "mine\n"))
    copies = []

    def edit(name, old, new):
        path = rig.repo / name
        path.write_text(path.read_text().replace(old, new))

    def first():
        copies.append(blob(rig, kept(rig)[0], "unstaged.patch"))
        edit("c.txt", "line9\n", "theirs\n")
        edit("d.txt", "line1\n", "theirs\n")
        stage(rig, "b.txt", "b\ntheirs\n")()

    def second():
        copies.append(blob(rig, kept(rig)[0], "unstaged.patch"))
        assert (rig.repo / "c.txt").read_text() == (rig.repo / "d.txt").read_text() == TEN
        edit("d.txt", "line9\n", "again\n")
        edit("e.txt", "line5\n", "again\n")
    with meanwhile(rig, {1: first, 2: second}):
        rc = rig.commit()
    assert rc == 0 and runs(rig) == 2, rig.out
    assert (rig.repo / "a.txt").read_text() == "a\nmore\nmine\n"
    assert (rig.repo / "c.txt").read_text() == TEN.replace("line2\n", "mine\n").replace("line9\n", "theirs\n")
    assert (rig.repo / "d.txt").read_text() == TEN.replace("line1\n", "theirs\n").replace("line9\n", "again\n")
    assert (rig.repo / "e.txt").read_text() == TEN.replace("line5\n", "again\n")
    assert "+theirs" not in copies[0] and copies[1].count("+theirs") == 2 and "+mine" in copies[1]
    assert kept(rig) == []


@pytest.mark.parametrize("run", [1, 2])
def test_an_edit_that_conflicts_in_either_run_is_undone_and_kept(rig, run):
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    acts = {1: stage(rig, "b.txt", "b\ntheirs\n")}
    acts[run] = both(acts.get(run, lambda: None), lambda: (rig.repo / "c.txt").write_text(TEN + "theirs\n"))
    with meanwhile(rig, acts):
        rc = rig.commit()
    assert rc == 0 and runs(rig) == 2, rig.out
    assert (rig.repo / "c.txt").read_text() == TEN + "mine\n"
    assert "your unstaged edits are back" in rig.out and "\n    c.txt\n" in rig.out
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch") and "+theirs" in blob(rig, ref, "rewrite.patch")


def test_edits_that_cannot_go_back_after_the_first_run_stop_there(rig):
    (rig.repo / "b.txt").write_text("b\nmine\n")
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}):
        rc = rig.commit()
    assert rc != 0 and not rig.committed and runs(rig) == 1
    assert "COULD NOT BE PUT BACK" in rig.out
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch")


@pytest.mark.parametrize("run", [1, 2])
@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_a_signal_in_either_run_puts_the_edits_back_and_ends_there(rig, run, sig):
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    tool = []

    def send():
        tool[0].send_signal(sig)
    acts = {1: stage(rig, "b.txt", "b\ntheirs\n")}
    acts[run] = both(acts.get(run, lambda: None), send)
    with meanwhile(rig, acts):
        tool.append(subprocess.Popen(["git-staged-run", "sh", str(rig.gate_path)], cwd=rig.repo, env=rig.env))
        rc = tool[0].wait(timeout=WAIT)
    assert rc == 1 and runs(rig) == run
    assert (rig.repo / "c.txt").read_text() == TEN + "mine\n" and kept(rig) == []


def test_a_kill_in_the_second_run_leaves_the_copy(rig):
    c = seed(rig, "c.txt")
    c.write_text(TEN + "mine\n")
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}, judge='[ $n = 1 ] || kill -9 $PPID'):
        assert rig.direct() != 0
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch") and c.read_text() == TEN


@pytest.mark.parametrize("text, ok", [("a\ntheirs\n", True), ("a\nFAULT\n", False)], ids=["good", "fault"])
def test_a_commit_of_named_paths_compares_the_index_git_made_for_it(rig, text, ok):
    # Git holds the lock of the usual index here, so only a process that has the hook's variables can
    # stage: the change is made by the gate itself, after it has judged.
    (rig.repo / "b.txt").write_text("staged, and not in this commit\n")
    rig.git("add", "b.txt")
    (rig.tmp / "text").write_text(text)
    with meanwhile(rig, {}, judge=f'{JUDGE}\n[ $n != 1 ] || {{ cp "{rig.tmp}/text" a.txt; git add a.txt; }}'):
        rc = rig.commit("--", "a.txt")
    assert runs(rig) == 2 and (rc == 0) == ok == rig.committed, rig.out
    assert "\n    a.txt\n" in rig.out and "b.txt" not in rig.out
    assert ok or "second run failed" in rig.out
    if ok:
        assert rig.git("show", "HEAD:a.txt").stdout == text
        assert rig.git("show", "--format=", "--name-only", "HEAD").stdout == "a.txt\n"


@pytest.mark.parametrize("text, ok", [("b\ntheirs\n", True), ("b\nFAULT\n", False)], ids=["good", "fault"])
def test_a_merge_is_judged_again_on_the_working_tree_as_it_is(rig, text, ok):
    c = seed(rig, "c.txt")
    rig.git("commit", "-qm", "ours", "--no-verify")
    rig.git("checkout", "-q", "-b", "side", "HEAD~1")
    (rig.repo / "side.txt").write_text("side\n")
    rig.git("add", "side.txt")
    rig.git("commit", "-qm", "side", "--no-verify")
    rig.git("checkout", "-q", "-")
    assert rig.git("merge", "-q", "--no-commit", "--no-ff", "side").returncode == 0
    c.write_text(TEN + "mine\n")
    with meanwhile(rig, {1: stage(rig, "b.txt", text)}, judge=f'cp c.txt "{rig.tmp}/seen-$n"\n{JUDGE}'):
        rc = rig.commit()
    assert runs(rig) == 2 and (rc == 0) == ok, rig.out
    assert (rig.tmp / "seen-2").read_text() == c.read_text() == TEN + "mine\n"
    assert "\n    b.txt\n" in rig.out and (ok or "second run failed" in rig.out)
    parents = rig.git("log", "-1", "--format=%P").stdout.split()
    assert len(parents) == (2 if ok else 1)


@pytest.mark.parametrize("text, ok", [("b\ntheirs\n", True), ("b\nFAULT\n", False)], ids=["good", "fault"])
def test_a_linked_worktree_is_judged_again(rig, text, ok):
    tree = rig.tmp / "linked"
    assert rig.git("worktree", "add", "-q", "-b", "side", str(tree)).returncode == 0
    (tree / "a.txt").write_text("a\nlinked\n")
    rig.git("add", "a.txt", cwd=tree)
    with meanwhile(rig, {1: stage(rig, "b.txt", text, tree)}):
        r = rig.git("commit", "-qm", "linked", cwd=tree)
    out = r.stdout + r.stderr
    assert runs(rig) == 2 and (r.returncode == 0) == ok, out
    assert "\n    b.txt\n" in out and (ok or "second run failed" in out)
    assert rig.git("log", "-1", "--format=%s", "side").stdout == ("linked\n" if ok else "seed\n")


@pytest.mark.parametrize("text, status", [("b\ntheirs\n", 0), ("b\nFAULT\n", 7)], ids=["good", "fault"])
def test_a_direct_run_is_judged_again_and_exits_with_the_second_status(rig, text, status):
    with meanwhile(rig, {1: stage(rig, "b.txt", text)}):
        assert rig.direct() == status, rig.out
    assert runs(rig) == 2 and "\n    b.txt\n" in rig.out


def test_a_breach_in_the_second_run_is_refused(rig):
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}, judge="[ $n = 1 ] || git config core.bare true"):
        assert rig.commit() != 0
    assert runs(rig) == 2 and "config:" in rig.out and "second run passed" not in rig.out


def test_a_path_added_beside_a_staged_change_is_refused_with_no_second_run(rig):
    with meanwhile(rig, {1: both(stage(rig, "b.txt", "b\ntheirs\n"), stage(rig, "new.txt", "n\n"))}):
        assert rig.commit() != 0 and not rig.committed
    assert runs(rig) == 1 and "> new.txt" in rig.out


@pytest.mark.parametrize("name, args", [("new.txt", ("add", "new.txt")), ("b.txt", ("rm", "-q", "--cached", "b.txt"))],
                         ids=["added", "dropped"])
def test_a_path_added_or_dropped_in_the_second_run_is_refused(rig, name, args):
    (rig.repo / "new.txt").write_text("n\n")
    with meanwhile(rig, {1: stage(rig, "a.txt", "a\ntheirs\n"), 2: lambda: rig.git(*args)}):
        assert rig.commit() != 0 and not rig.committed
    assert runs(rig) == 2 and "index paths:" in rig.out and name in rig.out.split("index paths:")[1]


def at_listing(rig, n, script):
    """Run the tool with a git that does this first at the n-th listing of the index, so at a fixed
    point between two runs. $PPID is the tool there."""
    shim = rig.tmp / "shim"
    shim.mkdir()
    stand_in(shim / "git", f"""if [ "$1" = ls-files ]; then
  echo x >> "{rig.tmp}/listings"
  [ "$(grep -c x "{rig.tmp}/listings")" != {n} ] || {{ {script}; }}
fi
exec "{REAL_GIT}" "$@"
""")
    rig.env["PATH"] = f"{shim}:{rig.env['PATH']}"


def test_a_signal_between_the_runs_starts_no_second_run(rig):
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    at_listing(rig, 2, "kill -TERM $PPID")
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}):
        assert rig.direct() == 1
    assert runs(rig) == 1 and "second run passed" not in rig.out
    assert (rig.repo / "c.txt").read_text() == TEN + "mine\n" and kept(rig) == []


def test_a_signal_in_a_second_run_with_no_unstaged_edit_left_ends_there(rig):
    # The first run had an edit to put back, so a signal is held from then on. Another session has
    # dropped the edit before the second run.
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    at_listing(rig, 2, f'"{REAL_GIT}" checkout -q -- c.txt')
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}, judge='[ $n = 1 ] || kill -TERM $PPID'):
        assert rig.direct() == 1
    assert runs(rig) == 2 and "second run passed" not in rig.out


def test_a_signal_in_a_second_run_in_a_merge_ends_there(rig):
    # As above, and another session has started a merge meanwhile.
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    head = rig.git("rev-parse", "HEAD").stdout
    act = both(stage(rig, "b.txt", "b\ntheirs\n"), lambda: (rig.repo / ".git" / "MERGE_HEAD").write_text(head))
    with meanwhile(rig, {1: act}, judge='[ $n = 1 ] || kill -TERM $PPID'):
        assert rig.direct() == 1
    assert runs(rig) == 2 and "this is a merge" in rig.out and "second run passed" not in rig.out
    assert (rig.repo / "c.txt").read_text() == TEN + "mine\n"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write into a directory with no write bit")
def test_edits_that_cannot_go_back_after_the_second_run_are_refused(rig):
    seed(rig, "c.txt").write_text(TEN + "mine\n")
    judge = '[ $n = 1 ] || { echo rewritten >> c.txt; chmod a-w .; }'
    try:
        with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}, judge=judge):
            rc = rig.direct()
    finally:
        rig.repo.chmod(0o755)
    assert rc == 1 and runs(rig) == 2, rig.out
    assert "COULD NOT BE PUT BACK" in rig.out and "second run passed" not in rig.out
    [ref] = kept(rig)
    assert "+mine" in blob(rig, ref, "unstaged.patch")


def test_a_merge_is_seen_from_a_subfolder(rig):
    seed(rig, "sub/c.txt").write_text(TEN + "mine\n")
    (rig.repo / ".git" / "MERGE_HEAD").write_text(rig.git("rev-parse", "HEAD").stdout)
    rig.gate(f'cp sub/c.txt "{rig.tmp}/seen"')
    r = subprocess.run(["git-staged-run", "sh", str(rig.gate_path)], cwd=rig.repo / "sub", env=rig.env)
    assert r.returncode == 0 and (rig.tmp / "seen").read_text() == TEN + "mine\n"


@pytest.mark.parametrize("text, ok", [("b\ntheirs\n", True), ("b\nFAULT\n", False)], ids=["good", "fault"])
def test_in_a_merge_the_message_says_the_working_tree_is_judged(rig, text, ok):
    (rig.repo / ".git" / "MERGE_HEAD").write_text(rig.git("rev-parse", "HEAD").stdout)
    with meanwhile(rig, {1: stage(rig, "b.txt", text)}):
        assert (rig.direct() == 0) == ok
    said = " ".join(rig.out.split())
    assert runs(rig) == 2 and "Running once more, on the working tree as it is, because this is a merge." in said
    assert "staged now" not in said and "aside" not in said
    assert ok or "as they are on disk now" in said


def test_outside_a_merge_the_message_says_what_is_staged_is_judged(rig):
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\nFAULT\n")}):
        assert rig.direct() == 7
    said = " ".join(rig.out.split())
    assert "Running once more, on what is staged now." in said and "as they are staged now" in said
    assert "merge" not in said


def test_the_last_line_says_whose_run_passed(rig):
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")}):
        assert rig.direct() == 0
    assert f"the second run passed: `sh {rig.gate_path}`"[:90] in rig.out
    assert "A hook that ran before it has not judged the files named above" in rig.out


def test_the_last_line_cuts_the_command_to_one_line_of_80_characters(rig):
    long = "x" * 200
    for script, shown in ((f": {long}", f"sh -c : {long}"[:80]), (":\n: second", "sh -c :")):
        r = subprocess.run(["git-staged-run", "sh", "-c",
                            f'{script}\ngrep -q "$0" a.txt || {{ echo "$0" >> a.txt; git add a.txt; }}', script[-1]],
                           cwd=rig.repo, env=rig.env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert f"the second run passed: `{shown}`, and that command alone." in r.stderr
        rig.git("reset", "-q", "--hard", "HEAD")
        (rig.repo / "a.txt").write_text("a\nmore\n")
        rig.git("add", "a.txt")


# --- a change that was undone is always named and kept ---------------------------------------------
def test_a_file_the_gate_writes_again_on_every_run_is_named_and_kept_each_time(rig):
    c = seed(rig, "c.txt")
    rig.gate("echo written >> c.txt; grep -q formatted a.txt || echo formatted >> a.txt; git add a.txt")
    assert rig.commit() == 0 and "the second run passed" in rig.out, rig.out
    assert c.read_text() == TEN + "written\n"
    [ref] = kept(rig)
    assert "that change was undone" in rig.out and "\n    c.txt\n" in rig.out
    assert "+written" in blob(rig, ref, "rewrite.patch")


def shim_git(rig, body):
    """Put a git first on the PATH of a direct run. `body` sees "$@", $REAL and $PPID (the tool)."""
    shim = rig.tmp / "shim"
    shim.mkdir()
    stand_in(shim / "git", f'REAL="{REAL_GIT}"\n{body}\nexec "$REAL" "$@"')
    rig.env["PATH"] = f"{shim}:{rig.env['PATH']}"


def test_another_sessions_write_of_the_same_line_while_the_change_is_read_is_named_and_kept(rig):
    c = seed(rig, "c.txt")
    c.write_text(TEN + "mine\n")
    rig.gate("echo mine >> c.txt")
    shim_git(rig, f'case " $* " in *" --name-only "*) echo OTHER >> "{c}" ;; esac')
    assert rig.direct() == 0, rig.out
    assert c.read_text() == TEN + "mine\n"
    [ref] = kept(rig)
    assert "+OTHER" in blob(rig, ref, "rewrite.patch") and "\n    c.txt\n" in rig.out


# --- the copy is dropped only when every edit is known to be back ----------------------------------
def two_edits(rig):
    """Unstaged edits in c.txt and d.txt."""
    c, d = seed(rig, "c.txt"), seed(rig, "d.txt")
    c.write_text(TEN + "mine-c\n")
    d.write_text(TEN + "mine-d\n")
    return c, d


def not_back(rig, rc):
    """A run that could not put the edits back: says so, names the copy and its commands, and the
    command to put it back works."""
    assert rc == 1, rig.out
    assert "COULD NOT BE PUT BACK" in rig.out
    [ref] = kept(rig)
    assert ref in rig.out and "+mine-c" in blob(rig, ref, "unstaged.patch")
    for label in ("Show the copy:", "Put it back:", "Delete the copy:"):
        assert ref in printed(rig, label)


@pytest.mark.parametrize("act", ["exit 130", "exit 0", '"$REAL" "$@"; exit 1', "kill -9 $$"],
                         ids=["fails", "names no path", "fails after its answer", "killed"])
def test_a_numstat_that_does_not_answer_keeps_the_copy(rig, act):
    c, d = two_edits(rig)
    rig.gate("echo theirs >> c.txt")
    shim_git(rig, f'case " $* " in *" --numstat "*) {act} ;; esac')
    not_back(rig, rig.direct())
    c.write_text(TEN)     # the gate's line is in the way of the copy
    r = sh(rig, printed(rig, "Put it back:"))
    assert r.returncode == 0, r.stderr
    assert c.read_text() == TEN + "mine-c\n" and d.read_text() == TEN + "mine-d\n"


def test_a_gate_that_removes_the_temporary_patch_keeps_the_copy(rig):
    two_edits(rig)
    (rig.tmp / "t").mkdir()
    rig.env["TMPDIR"] = str(rig.tmp / "t")
    rig.gate('rm "$TMPDIR"/git-staged-run-unstaged.*')
    not_back(rig, rig.direct())
    assert "Traceback" not in rig.out


def test_a_check_that_fails_after_edits_could_not_be_set_aside_keeps_the_copy(rig):
    # The edits are all in place, but the call that would say so fails: not known, so kept.
    c, _ = two_edits(rig)
    rig.gate("exit 0")
    shim_git(rig, f'''case "$1" in
  apply) exit 1 ;;
  diff) echo x >> "{rig.tmp}/diffs"; [ "$(grep -c x "{rig.tmp}/diffs")" != 2 ] || {{ "$REAL" "$@"; exit 1; }} ;;
esac''')
    assert rig.direct() == 1 and not rig.ran.exists(), rig.out
    [ref] = kept(rig)
    assert c.read_text() == TEN + "mine-c\n"
    for label in ("Show the copy:", "Put it back:", "Delete the copy:"):
        assert ref in printed(rig, label)


def test_a_command_that_cannot_be_reported_still_gets_the_edits_back(rig):
    # The message "command not found" cannot be written: the tool raises, and must restore first.
    c, _ = two_edits(rig)
    with open(os.devnull, "rb") as readonly:
        r = subprocess.run(["git-staged-run", "no-such-command-here"], cwd=rig.repo, env=rig.env,
                           stderr=readonly)
    assert r.returncode != 0
    assert c.read_text() == TEN + "mine-c\n" and kept(rig) == []


def test_a_put_back_that_fails_although_its_check_passes_keeps_the_copy(rig):
    c, d = two_edits(rig)
    rig.gate("exit 0")
    clean = dict(rig.env)
    # Every `git apply` that writes the edits back fails; --numstat, --check and --reverse answer.
    shim_git(rig, '''case " $* " in
  *" --numstat "* | *" --check "* | *" --reverse "*) ;;
  " apply "*) exit 1 ;;
esac''')
    not_back(rig, rig.direct())
    assert "\n    c.txt\n" in rig.out and "\n    d.txt\n" in rig.out
    rig.env = clean
    r = sh(rig, printed(rig, "Put it back:"))
    assert r.returncode == 0, r.stderr
    assert c.read_text() == TEN + "mine-c\n" and d.read_text() == TEN + "mine-d\n"


# The listing of names is itself a `diff`, so the change's pattern has to step over it.
@pytest.mark.parametrize("call", ['*" --name-only "*', '*" --name-only "*) ;; *" --literal-pathspecs diff "*'],
                         ids=["the names", "the change"])
def test_a_change_that_cannot_be_read_is_left_on_disk_and_said(rig, call):
    # The call answers in full and then fails, so only its status says that the answer is not whole.
    c, _ = two_edits(rig)
    rig.gate("echo theirs >> c.txt")
    shim_git(rig, f'''case " $* " in {call}) "$REAL" "$@"; exit 1 ;; esac''')
    not_back(rig, rig.direct())
    assert "could not read what changed" in rig.out
    assert c.read_text() == TEN + "theirs\n"
    [ref] = kept(rig)
    assert rig.git("show", f"{ref}:rewrite.patch").returncode != 0


def test_a_copy_that_git_cannot_delete_is_said(rig):
    rig.git("config", "core.logAllRefUpdates", "always")     # so git deletes the ref, not an unlink
    c, _ = two_edits(rig)
    rig.gate("exit 0")
    shim_git(rig, '''case " $* " in " update-ref -d "*) exit 1 ;; esac''')
    assert rig.direct() == 0, rig.out
    [ref] = kept(rig)
    assert f"could not delete {ref}" in rig.out
    assert c.read_text() == TEN + "mine-c\n"


# Each git call names itself, then sends WINCH to the tool's process group and notes whether it got
# the signal itself. The tool and its command ignore WINCH, so nothing else changes.
LOG_GROUP = '''call="$*"
trap 'echo "$call" >> "{tmp}/reached"' WINCH
echo "$call" >> "{tmp}/calls"
kill -WINCH -- -$PPID'''

# What a signal to the group may cut off: the calls that only read, before the first copy and in the
# last check. Everything that copies, sets aside, puts back or deletes is out of its reach.
ONLY_READ = ["rev-parse", "ls-files", "diff", "rev-parse", "ls-files"]


@pytest.mark.parametrize("case, fail, away", [
    ("a conflict", "", {"fast-import": 2, "apply": 7, "diff": 2}),
    ("a put-back that fails", 'case " $* " in *" --numstat "* | *" --check "* | *" --reverse "*) ;; '
                              '" apply "*) exit 1 ;; esac', {"fast-import": 1, "apply": 9}),
    ("a ref that git deletes", "", {"fast-import": 1, "apply": 2, "update-ref": 1}),
    ("edits that cannot be set aside", 'case " $* " in " apply "*" --reverse "*) exit 1 ;; esac',
     {"fast-import": 1, "apply": 1, "diff": 1, "update-ref": 1}),
], ids=["conflict", "put-back fails", "git deletes the ref", "not set aside"])
def test_a_signal_to_the_group_reaches_no_git_call_that_writes(rig, case, fail, away):
    if "update-ref" in away:
        rig.git("config", "core.logAllRefUpdates", "always")
    two_edits(rig)
    rig.gate("echo theirs >> c.txt" if case == "a conflict" else "exit 0")
    shim_git(rig, LOG_GROUP.format(tmp=rig.tmp) + "\n" + fail)
    finish(rig, start(rig))

    def verbs(name):
        return [next(w for w in line.split() if not w.startswith("--literal"))
                for line in (rig.tmp / name).read_text().splitlines()]
    reached, calls = verbs("reached"), verbs("calls")
    last = [] if case == "edits that cannot be set aside" else ONLY_READ[3:]
    assert reached == ONLY_READ[:3] + last, ((rig.tmp / "reached").read_text(), rig.out)
    assert {v: calls.count(v) - reached.count(v) for v in set(calls) if calls.count(v) > reached.count(v)} == away


# --- signals ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("sig", ["HUP", "INT", "TERM"])
@pytest.mark.parametrize("n", [2, 3], ids=["last check", "last check of two runs"])
def test_a_signal_during_the_last_check_refuses_the_commit(rig, sig, n):
    c, _ = two_edits(rig)
    at_listing(rig, n, f"kill -{sig} $PPID")
    with meanwhile(rig, {1: stage(rig, "b.txt", "b\ntheirs\n")} if n == 3 else {}):
        assert rig.direct() == 1, rig.out
    assert "a signal came" in rig.out
    assert c.read_text() == TEN + "mine-c\n" and kept(rig) == []


@pytest.mark.parametrize("sig", ["HUP", "INT", "TERM"])
@pytest.mark.parametrize("moment", ["fast-import", "apply"], ids=["copying", "setting aside"])
def test_a_signal_while_the_edits_are_set_aside_puts_them_back(rig, sig, moment):
    c, d = two_edits(rig)
    rig.gate("exit 0")
    shim_git(rig, f'''if [ "$1" = {moment} ] && [ ! -e "{rig.tmp}/sent" ]; then
  touch "{rig.tmp}/sent"; "$REAL" "$@"; rc=$?; kill -{sig} $PPID; exit $rc
fi''')
    assert rig.direct() == 1 and not rig.ran.exists(), rig.out
    assert c.read_text() == TEN + "mine-c\n" and d.read_text() == TEN + "mine-d\n" and kept(rig) == []


def start(rig):
    """The tool in a process group of its own, so that a signal to the group spares the tests."""
    return subprocess.Popen(["git-staged-run", "sh", str(rig.gate_path)], cwd=rig.repo, env=rig.env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)


def from_outside(rig, sig):
    """Shell lines for a git call or a gate: have `finish` send SIG to the tool's process group, and go on
    once it is sent. A terminal and a tool's timeout send from outside the group too. A member that signals
    its own group is no stand-in for them: on one managed Mac such a signal reached its sender alone."""
    return (f'echo "{sig} $PPID" > "{rig.tmp}/ask.new"; mv "{rig.tmp}/ask.new" "{rig.tmp}/ask"; i=0; '
            f'until [ -e "{rig.tmp}/sent" ]; do i=$((i + 1)); [ $i -lt {WAIT * 50} ] || exit 9; sleep 0.02; done')


def send_when_asked(rig, p):
    ask = rig.tmp / "ask"
    while not ask.exists():
        if p.poll() is not None:
            return
        time.sleep(0.005)
    sig, group = ask.read_text().split()
    assert int(group) == p.pid
    os.killpg(p.pid, getattr(signal, f"SIG{sig}"))
    (rig.tmp / "sent").touch()


def finish(rig, p):
    send_when_asked(rig, p)
    # communicate() also waits for any git child that outlives the tool: it holds the pipe.
    rig.out = p.communicate(timeout=WAIT)[0].decode()
    return p.returncode


def nothing_lost(rig, rc):
    """Each edit, the user's and the gate's once it has run, is on disk or in a kept copy."""
    refs = kept(rig)
    copies = "".join(blob(rig, r, "unstaged.patch") + blob(rig, r, "rewrite.patch") for r in refs)
    edits = [("c.txt", "mine-c"), ("d.txt", "mine-d")]
    if (rig.tmp / "wrote").exists():
        edits.append(("c.txt", "theirs"))
    for name, word in edits:
        path = rig.repo / name
        on_disk = path.exists() and f"{word}\n" in path.read_text()
        assert on_disk or f"+{word}\n" in copies, (name, word, rc, refs, rig.out)
    return refs


def conflicting_gate(rig):
    rig.gate(f'echo theirs >> c.txt; touch "{rig.tmp}/wrote"')


# A clean conflicting run launches git 16 times. "group" signals the tool's process group, "child"
# kills the one git call.
@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("sig", ["INT", "TERM", "KILL", "child"])
@pytest.mark.parametrize("n", range(1, 17))
def test_nothing_is_lost_when_a_git_launch_is_hit(rig, n, sig, when):
    two_edits(rig)
    conflicting_gate(rig)
    act = "kill -9 $$" if sig == "child" else from_outside(rig, sig)
    run = '"$REAL" "$@"; rc=$?; ' if when == "after" else "rc=0; "
    shim_git(rig, f'''echo x >> "{rig.tmp}/launches"
if [ "$(grep -c x "{rig.tmp}/launches")" = {n} ]; then {run}{act}; {"exit $rc" if when == "after" else ":"}; fi''')
    rc = finish(rig, start(rig))
    assert len((rig.tmp / "launches").read_text().splitlines()) >= min(n, 2), rig.out
    refs = nothing_lost(rig, rc)
    if sig in ("INT", "TERM"):
        # The tool is told: it refuses. Only a call that never came leaves it at 0.
        assert rc != 0 or len((rig.tmp / "launches").read_text().splitlines()) < n, rig.out
    if sig != "KILL" and refs:
        assert all(r in rig.out for r in refs), rig.out


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("n", range(1, 17))
def test_another_sessions_write_between_any_two_git_calls_is_on_disk_or_kept(rig, n, when):
    two_edits(rig)
    conflicting_gate(rig)
    write = f'echo OTHER >> "{rig.repo}/c.txt"; touch "{rig.tmp}/other"'
    body = f'{write}' if when == "before" else f'"$REAL" "$@"; rc=$?; {write}; exit $rc'
    shim_git(rig, f'''echo x >> "{rig.tmp}/launches"
if [ "$(grep -c x "{rig.tmp}/launches")" = {n} ]; then {body}; fi''')
    rc = rig.direct()
    refs = nothing_lost(rig, rc)
    if (rig.tmp / "other").exists():
        copies = "".join(blob(rig, r, "unstaged.patch") + blob(rig, r, "rewrite.patch") for r in refs)
        assert "OTHER\n" in (rig.repo / "c.txt").read_text() or "+OTHER\n" in copies, rig.out


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGKILL], ids=["INT", "TERM", "KILL"])
def test_nothing_is_lost_when_a_signal_comes_at_a_random_moment(rig, sig):
    two_edits(rig)
    conflicting_gate(rig)
    moments = random.Random(int(sig))
    for _ in range(25):
        for name, word in (("c.txt", "mine-c"), ("d.txt", "mine-d")):
            (rig.repo / name).write_text(TEN + word + "\n")
        rig.ran.unlink(missing_ok=True)
        (rig.tmp / "wrote").unlink(missing_ok=True)
        p = start(rig)
        while not rig.ran.exists() and p.poll() is None:
            time.sleep(0.001)
        time.sleep(moments.random() * 0.03)
        # macOS: PermissionError, not ProcessLookupError, when only dead, uncollected processes are left.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, sig)
        for ref in nothing_lost(rig, finish(rig, p)):
            rig.git("update-ref", "-d", ref)


@pytest.mark.parametrize("sig", ["INT", "TERM", "KILL"])
def test_a_signal_to_the_group_while_the_gate_runs(rig, sig):
    c, d = two_edits(rig)
    rig.gate(from_outside(rig, sig) + "; sleep 5")
    rc = finish(rig, start(rig))
    refs = nothing_lost(rig, rc)
    if sig == "KILL":
        [ref] = refs
        assert rc == -9 and c.read_text() == TEN
        r = sh(rig, f"git -C '{rig.repo}' show {ref}:unstaged.patch | git -C '{rig.repo}' apply --include=c.txt")
        assert r.returncode == 0 and c.read_text() == TEN + "mine-c\n" and d.read_text() == TEN, r.stderr
    else:
        assert rc == 1 and refs == [] and c.read_text() == TEN + "mine-c\n"


def help_text(rig):
    return subprocess.run(["git-staged-run", "--help"], env=rig.env, capture_output=True, text=True).stdout


def test_the_help_commands_after_a_kill_work_from_a_subfolder(rig):
    c, s = seed(rig, "c.txt"), seed(rig, "sub/s.txt")
    c.write_text(TEN + "mine-c\n")
    s.write_text(TEN + "mine-s\n")
    (rig.repo / "sub" / "c.txt").write_text("another file of the same name\n")
    rig.git("add", "sub/c.txt")
    (rig.repo / "sub" / "c.txt").write_text("its own edit\n")
    rig.gate(from_outside(rig, "KILL"))
    assert finish(rig, start(rig)) == -9
    [ref] = [r for r in kept(rig)]
    assert c.read_text() == TEN and s.read_text() == TEN
    lines = [x.strip() for x in help_text(rig).splitlines()]
    [apply] = [x for x in lines if x.startswith("git show REF:unstaged.patch |")]
    [checkout] = re.findall(r"`(git checkout [^`]*FILE)`", help_text(rig))

    def run(command, name):
        r = subprocess.run(["sh", "-c", command.replace("REF", ref).replace("FILE", name)], cwd=rig.repo / "sub",
                           env=rig.env, capture_output=True, text=True)
        assert r.returncode == 0, (command, r.stderr)

    for name in ("c.txt", "sub/s.txt", "sub/c.txt"):
        run(apply, name)
    assert c.read_text() == TEN + "mine-c\n" and s.read_text() == TEN + "mine-s\n"
    assert (rig.repo / "sub" / "c.txt").read_text() == "its own edit\n"
    c.unlink()      # "if a file is gone or half written"
    run(checkout, "c.txt")
    assert c.read_text() == TEN
    assert (rig.repo / "sub" / "c.txt").read_text() == "its own edit\n"


# --- an announced file that is on disk -------------------------------------------------------------
def announced(rig):
    (rig.repo / "e.txt").write_text("announced\n")
    rig.git("add", "-N", "e.txt")


def test_an_announced_file_on_disk_is_set_aside_and_adding_it_then_drops_the_path(rig):
    announced(rig)
    with meanwhile(rig, {1: lambda: rig.git("add", "--", "e.txt")}):
        rc = rig.direct()
    assert rc == 1 and runs(rig) == 1 and "index paths:" in rig.out and "< e.txt" in rig.out, rig.out
    assert (rig.repo / "e.txt").read_text() == "announced\n"


def test_an_announced_file_written_and_added_during_the_run_keeps_the_copy(rig):
    announced(rig)
    with meanwhile(rig, {1: stage(rig, "e.txt", "theirs\n")}):
        rc = rig.direct()
    assert rc == 1 and "COULD NOT BE PUT BACK" in rig.out, rig.out
    [ref] = kept(rig)
    assert "+announced" in blob(rig, ref, "unstaged.patch")


# --- what is read from `git ls-files -s --debug` ---------------------------------------------------
def tool_module():
    loader = SourceFileLoader("git_staged_run", str(TOOL))
    module = module_from_spec(spec_from_loader("git_staged_run", loader))
    loader.exec_module(module)
    return module


E1 = f"100644 {'a' * 40} 0\tone"
E2 = f"100644 {'b' * 40} 0\ttwo"
FLAGS = "  size: 1\tflags: 0"


def test_a_whole_listing_is_read():
    out = tool_module().entries("\n".join([E1, "  ctime: 1", FLAGS, E2, "  size: 1\tflags: 20000000"]))
    assert out == [E1, "announced " + E2]


@pytest.mark.parametrize("lines", [
    [E1, E2, FLAGS, FLAGS],                     # an entry starts before the last one has its flags
    ["warning:\tx", FLAGS],                    # a line that only looks like an entry by its tab
    ["  ctime: 1", E1, FLAGS],                  # a line of an entry, before any entry
    [E1, "  ctime: 1"],                         # the last entry has no flags
    [E1, FLAGS, FLAGS],                         # one entry with two
], ids=["no flags, then two", "not an entry", "before any entry", "no flags at the end", "two flags"])
def test_a_listing_that_does_not_fit_is_not_read(lines, capfd):
    assert tool_module().entries("\n".join(lines)) is None
    assert "printed something this tool does not know" in capfd.readouterr().err


def test_help_names_the_rule_for_a_gate_and_what_the_tool_cannot_see(rig):
    out = " ".join(subprocess.run(["git-staged-run", "--help"], env=rig.env, capture_output=True,
                                  text=True).stdout.split())
    assert "Run again on its own result, a gate must change nothing." in out
    assert "reads the staged diff, or that a file was moved" in out
    assert "In a merge nothing is set aside" in out
    unseen = out.split("WHAT THIS CANNOT SEE.")[1].split("THE COPY.")[0]
    for text in ("the hooks that ran before it, such as a secret scan", "--skip-worktree", "--assume-unchanged",
                 "before the command reads that file"):
        assert text in unseen


def test_help_says_when_the_command_runs_again(rig):
    out = " ".join(subprocess.run(["git-staged-run", "--help"], env=rig.env, capture_output=True,
                                  text=True).stdout.split())
    assert "THE SECOND RUN" in out and "changes again" in out


def test_help_says_only_what_the_tool_does(rig):
    out = " ".join(subprocess.run(["git-staged-run", "--help"], env=rig.env, capture_output=True,
                                  text=True).stdout.split())
    assert "no copy stays and none is named" not in out and "git holds the index lock" not in out
    assert "A command that writes the same text on every run" in out
    assert "With the file on disk" in out and "never 0 if a signal came" not in out
    assert "A HUP, INT or TERM is held from the first copy" in out and "can leave the exit at 0" in out
    assert "git for-each-ref refs/git-staged-run" in out and "apply --include=" in out
    assert "SIGKILL or SIGTERM while it puts your edits back" in out and "at the instant git rewrites it" in out
    assert "SIGQUIT is not caught" in out
    assert "a git call that fails or a killed run leaves it" not in out
    assert "A change that was undone is named" not in out and "read rewrite.patch whole" in out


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


def test_worktrunk_state_from_another_session_does_not_trip_it_and_stays(rig):
    rig.git("config", "worktrunk.state.main.marker", '{"marker":"old","set_at":1}')
    rig.gate("git config worktrunk.state.main.marker '{\"marker\":\"new\",\"set_at\":2}'")
    assert rig.commit() == 0 and rig.committed, rig.out
    assert rig.git("config", "worktrunk.state.main.marker").stdout == '{"marker":"new","set_at":2}\n'


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside-a-state-change"])
@pytest.mark.parametrize("key", [
    "core.bare", "core.fsmonitor", "core.hooksPath", "alias.st", "filter.x.clean",
    # near misses of the key that is left out
    "worktrunk.statex.marker", "worktrunk.state", "worktrunk.other.marker", "x.worktrunk.state.marker",
])
def test_any_other_config_key_still_refuses(rig, key, beside):
    # "true" is a boolean where git wants one, and the name of a harmless command where a key names one.
    state = "git config worktrunk.state.main.marker now; " if beside else ""
    rig.gate(f"{state}git config {key} true")
    try:
        assert rig.commit() != 0 and not rig.committed
    finally:
        if key == "core.fsmonitor":
            # "true" starts git's watcher at the next reading of the index, and it outlives the case.
            rig.git("fsmonitor--daemon", "stop")
    assert f"> {key.lower() if key.count('.') == 1 else key}=true" in rig.out
    assert "worktrunk.state.main.marker" not in rig.out


@pytest.mark.parametrize("prefix", ["worktrunk.state.main.marker", "branch.other.remote"])
def test_a_value_whose_second_line_looks_like_a_left_out_key_is_still_compared(rig, prefix):
    rig.git("config", "alias.st", f"!true\n{prefix}=one")
    rig.gate(f"git config alias.st '!true\n{prefix}=two'")
    assert rig.commit() != 0 and not rig.committed
    assert f"> {prefix}=two" in rig.out


def test_route_with_no_variable_is_refused(rig):
    rig.gate('cd "$(git rev-parse --show-toplevel)" && '
             "env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_WORK_TREE git -C . config core.bare true")
    assert rig.commit() != 0 and "config:" in rig.out


# --- outside a commit, in a merge, with a failing gate --------------------------------------------
def test_outside_a_commit_a_passing_gate_that_changed_config_exits_1(rig):
    rig.gate("git config core.bare true")
    assert rig.direct() == 1 and "config:" in rig.out


def test_run_as_sh_file_the_line_2_launcher_still_works(rig):
    # The line-2 shell launcher's coverage: every other case runs the tool as an executable, through a
    # link to the same file (one process launch); this one runs the file as `sh <file>`, which a caller
    # without the exec bit meets. The gate changes the config, so a launcher that never reached the tool
    # shows as exit 127.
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


def test_fingerprint_after_the_second_run_unreadable_is_refused_saying_so(rig):
    rig.gate("grep -q formatted a.txt || echo formatted >> a.txt; git add a.txt")
    assert rig.shim_commit(3) != 0 and not rig.committed
    assert "could not run" in rig.out and "second run passed" not in rig.out


def test_fingerprint_before_the_gate_unreadable_refuses_without_running_it(rig):
    rig.gate("exit 0")
    assert rig.shim_commit(1) != 0 and not rig.committed and not rig.ran.exists()
    assert "before the gate" in rig.out


@pytest.mark.parametrize("n", [1, 2], ids=["before", "after"])
@pytest.mark.parametrize("change", [r"s/\tflags: .*//", r"s/^  //", r"s/flags: /flags: 0x/", r"/^  /d"],
                         ids=["no flags field", "not indented", "flags in another form", "no lines of its own"])
def test_a_listing_the_tool_does_not_know_is_refused_in_plain_words(rig, change, n):
    rig.gate("exit 0")
    at_listing(rig, n, f'"{REAL_GIT}" "$@" | sed "{change}"; exit 0')
    assert rig.direct() == 1 and rig.ran.exists() == (n == 2), rig.out
    assert "printed something this tool does not know" in rig.out and "Traceback" not in rig.out
    assert "could not take the repository fingerprint " + ("before" if n == 1 else "after") in rig.out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
