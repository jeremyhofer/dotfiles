#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktree-removable, which lists the linked worktrees that may be removed.

Real git, against a bare origin in a scratch directory. Held: a worktree whose branch has a commit of
its own that is on main, by commit or by patch id, is listed as removable, with no command, and so is
a detached one at a landed commit. Kept, each with its reason: one in use (a live process's working
folder or open file, or a lock); one whose branch has no commit of its own; one whose branch is only
pushed; a dirty one (an untracked sandbox placeholder aside); and every one where the tool cannot
see the machine's processes. `land`'s record of a landed branch is read. The tool removes nothing; a
directory outside any repository exits 2.

The suite runs in sandboxes too, which hide processes, so it sets WORKTREE_REMOVABLE_VIEW=whole.
The tests of the detection itself call it in-process."""
import contextlib
import errno
import importlib.machinery
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_worktree-removable"
LAND = HERE.parent / source_path("private_dot_local") / "bin" / "executable_land"
# A small environment of the suite's own, not a copy of the caller's: a failure's traceback prints the
# environment that a subprocess call was given.
class Env(dict):
    """An environment that a failure's traceback prints by its variables' names alone."""
    def __repr__(self) -> str:
        return "Env(%s)" % ", ".join(sorted(self))


# PYTHONPYCACHEPREFIX stays: without it a child that loads the tool looks for bytecode beside its source, an
# ignored file that no cache key holds.
# No automatic maintenance or gc (the GIT_CONFIG_* pairs): a commit starts it in the background, and a
# process inside a worktree is what the tool under test looks for.
ENV = Env({**{k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
                               "PYTHONPYCACHEPREFIX") if k in os.environ},
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "WORKTREE_REMOVABLE_VIEW": "whole",
       "GIT_CONFIG_COUNT": "2",
       "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
       "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"})


@pytest.fixture(autouse=True)
def small_environment(monkeypatch) -> None:
    """The same for the tool loaded into this process, and for a child given no environment."""
    for name in list(os.environ):
        if name not in ENV and not name.startswith("PYTEST_"):
            monkeypatch.delenv(name)


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=ENV).stdout.strip()


def commit(where: Path, name: str) -> None:
    (where / name).write_text(name + "\n")
    git("add", name, cwd=where)
    git("commit", "-q", "-m", name, cwd=where)


# The tool run as a program, its /proc reduced to the suite's own processes (this one's parent and what
# descends from it): reading every process of the machine for each run takes long on a busy one. Only
# here: the tool itself has no setting that narrows what it reads. macOS asks lsof, which this leaves.
OWN_PROCESSES = """
import importlib.machinery, importlib.util, os, sys
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("worktree_removable", sys.argv.pop(1))
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(tool)
listdir, suite = os.listdir, os.getppid()

def own(pid):
    while pid > 1 and pid != suite:
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:
                pid = int(f.read().rsplit(b")", 1)[1].split()[1])
        except OSError:
            return False
    return pid == suite

os.listdir = lambda path=".": ([n for n in listdir(path) if n.isdigit() and own(int(n))]
                               if path == "/proc" else listdir(path))
sys.exit(tool.main(sys.argv[1:]))
"""


def lister(*repos: Path, every_process: bool = False, timeout: int | None = None,
           **env: str) -> subprocess.CompletedProcess:
    run = [str(TOOL)] if every_process else ["-c", OWN_PROCESSES, str(TOOL)]
    return subprocess.run([sys.executable, *run, *map(str, repos)], capture_output=True,
                          text=True, env=Env({**ENV, **env}), stdin=subprocess.DEVNULL, timeout=timeout)


def landed(repo: Path, name: str) -> Path:
    """A worktree whose branch has a commit of its own, fast-forwarded into main."""
    wt = add(repo, name)
    commit(wt, "own-" + name)
    git("merge", "-q", "--ff-only", name, cwd=repo)
    return wt


@contextlib.contextmanager
def process_in(cwd: Path, holding: Path | None = None):
    """A live process whose working folder is `cwd`, holding `holding` open when given."""
    code = "import sys\nf = open(sys.argv[1]) if sys.argv[1:] else None\nprint(flush=True)\nsys.stdin.read()"
    p = subprocess.Popen([sys.executable, "-c", code, *([str(holding)] if holding else [])], cwd=cwd,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        p.stdout.readline()  # it is up, with the file open
        yield p
    finally:
        p.communicate("")


def load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    origin, src = tmp_path / "origin.git", tmp_path / "src"
    git("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    git("init", "-q", "-b", "main", str(src), cwd=tmp_path)
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        git("config", k, v, cwd=src)
    (src / ".gitignore").write_text(".claude/worktrees/\n")
    git("add", ".gitignore", cwd=src)
    git("commit", "-q", "-m", "one", cwd=src)
    git("remote", "add", "origin", str(origin), cwd=src)
    git("push", "-q", "origin", "main", cwd=src)
    return src


def add(repo: Path, name: str, *extra: str) -> Path:
    path = repo / ".claude" / "worktrees" / name
    git("worktree", "add", "-q", *extra, str(path), *([] if "--detach" in extra else ["-b", name]),
        cwd=repo)
    return path


def lines(r: subprocess.CompletedProcess) -> list:
    return [l.strip() for l in r.stdout.splitlines()]


NO_COMMAND = "no command: a removal here could start a filter that this repository can name"


def commands(r: subprocess.CompletedProcess) -> list:
    """The lines of the answer that a person could run to remove a worktree or a branch."""
    return [l for l in lines(r) if l.startswith(("git ", "wt ", "rm "))]


def entry(r: subprocess.CompletedProcess, kind: str, name: str) -> str:
    hits = [l for l in lines(r) if l.startswith(kind) and f"/worktrees/{name}  " in l]
    assert len(hits) == 1, r.stdout
    return hits[0]


def test_a_landed_clean_worktree_is_listed_and_no_removal_command_is_printed(repo: Path) -> None:
    wt = add(repo, "landed")
    commit(wt, "a")
    git("merge", "-q", "--ff-only", "landed", cwd=repo)
    r = lister(repo)
    assert r.returncode == 0, r.stderr
    assert "landed: in main" in entry(r, "removable", "landed")
    out = lines(r)
    assert out[out.index(entry(r, "removable", "landed")) + 1] == NO_COMMAND
    assert "NO REMOVAL COMMANDS" in out[1] and "filter" in out[1], r.stdout
    assert not commands(r), r.stdout


def test_a_worktree_whose_folder_was_moved_is_kept_and_no_command_is_given(repo: Path) -> None:
    wt = add(repo, "moved")
    commit(wt, "a")
    wt.rename(wt.with_name("elsewhere"))
    r = lister(repo)
    assert entry(r, "kept", "moved").endswith("its folder is gone or was moved"), r.stdout
    assert "git worktree prune" not in r.stdout, r.stdout


def test_a_branch_that_is_only_pushed_is_kept(repo: Path) -> None:
    wt = add(repo, "pushed")
    commit(wt, "b")
    git("push", "-q", "origin", "pushed", cwd=wt)
    git("push", "-q", "origin", "pushed:refs/heads/other-name", cwd=wt)
    assert "its work is not on main" in entry(lister(repo), "kept", "pushed")


def test_a_cherry_picked_branch_counts_as_landed(repo: Path) -> None:
    wt = add(repo, "picked")
    commit(wt, "c")
    commit(repo, "main-moved-on")  # so the pick is a new commit, not the branch's own
    git("cherry-pick", "picked", cwd=repo)
    assert "every commit already in main" in entry(lister(repo), "removable", "picked")


def detached_landed(repo: Path, name: str) -> Path:
    """A detached worktree with a commit of its own, fast-forwarded into main."""
    wt = add(repo, name, "--detach")
    commit(wt, "own-" + name)
    git("merge", "-q", "--ff-only", git("rev-parse", "HEAD", cwd=wt), cwd=repo)
    return wt


def test_a_detached_landed_worktree_gets_no_removal_command_either(repo: Path) -> None:
    detached_landed(repo, "detached")
    r = lister(repo)
    out = lines(r)
    assert out[out.index(entry(r, "removable", "detached")) + 1] == NO_COMMAND
    assert not commands(r), r.stdout


@pytest.mark.parametrize("where", ["info", "variable"])
def test_a_graft_does_not_make_a_branch_landed(repo: Path, tmp_path: Path, where: str) -> None:
    wt = add(repo, "grafted")
    commit(wt, "g")
    commit(repo, "main-moved-on")
    # gives main's tip the unmerged branch as a second parent, in this clone only
    line = " ".join(git("rev-parse", x, cwd=repo) for x in ("main", "main~1", "grafted")) + "\n"
    path = repo / ".git" / "info" / "grafts" if where == "info" else tmp_path / "grafts"
    path.parent.mkdir(exist_ok=True)
    path.write_text(line)
    r = lister(repo, **({} if where == "info" else {"GIT_GRAFT_FILE": str(path)}))
    assert "its work is not on main" in entry(r, "kept", "grafted")


def test_an_unpushed_worktree_is_kept(repo: Path) -> None:
    wt = add(repo, "unpushed")
    commit(wt, "d")
    assert "its work is not on main" in entry(lister(repo), "kept", "unpushed")


def test_an_unlanded_worktree_with_commits_past_main_is_kept(repo: Path) -> None:
    wt = landed(repo, "ahead")
    commit(wt, "f")
    assert "its work is not on main" in entry(lister(repo), "kept", "ahead")


def test_work_on_origins_main_counts_when_the_local_main_is_behind(repo: Path) -> None:
    wt = add(repo, "upstream")
    commit(wt, "u")
    git("push", "-q", "origin", "upstream:main", cwd=wt)
    git("fetch", "-q", "origin", cwd=repo)
    assert "landed: in origin/main" in entry(lister(repo), "removable", "upstream")


def test_a_rebased_branch_that_was_landed_is_listed(repo: Path) -> None:
    wt = add(repo, "rebased")
    commit(wt, "r")
    commit(repo, "main-went-on")
    git("rebase", "-q", "main", cwd=wt)
    git("merge", "-q", "--ff-only", "rebased", cwd=repo)
    assert "landed: in main" in entry(lister(repo), "removable", "rebased")


def test_a_squash_of_two_commits_is_not_recognised(repo: Path) -> None:
    wt = add(repo, "squashed")
    commit(wt, "s1")
    commit(wt, "s2")
    git("merge", "-q", "--squash", "squashed", cwd=repo)
    git("commit", "-q", "-m", "squash", cwd=repo)
    assert "its work is not on main" in entry(lister(repo), "kept", "squashed")


def test_a_merge_commit_that_main_lacks_keeps_a_picked_branch(repo: Path) -> None:
    wt = add(repo, "merged")
    commit(wt, "m1")
    commit(repo, "main-side")
    git("merge", "-q", "--no-commit", "main", cwd=wt)
    commit(wt, "only-in-the-merge")
    git("cherry-pick", "merged~1", cwd=repo)
    got = entry(lister(repo), "kept", "merged")
    assert "its work is not on main" in got and git("rev-parse", "--short=12", "merged", cwd=repo) in got, got


def test_a_new_worktree_has_no_commit_yet_and_is_kept_with_its_age(repo: Path) -> None:
    wt = add(repo, "fresh")
    os.utime(wt / ".git", (0, os.path.getmtime(wt / ".git") - 3 * 86400))
    commit(repo, "main-moved")
    r = lister(repo)
    got = entry(r, "kept", "fresh")
    assert "no commit of its own" in got and "made 3 days ago" in got, got
    assert "no commit yet (kept):" in lines(r), r.stdout


def test_a_new_branch_off_work_that_was_then_picked_has_no_commit_of_its_own(repo: Path) -> None:
    first = add(repo, "first")
    commit(first, "p")
    path = repo / ".claude" / "worktrees" / "second"
    git("worktree", "add", "-q", str(path), "-b", "second", "first", cwd=repo)
    commit(repo, "main-on")
    git("cherry-pick", "first", cwd=repo)
    r = lister(repo)
    assert "no commit of its own" in entry(r, "kept", "second")
    entry(r, "removable", "first")


def test_a_commit_that_was_reset_away_does_not_count(repo: Path) -> None:
    wt = add(repo, "undone")
    commit(wt, "z")
    git("reset", "-q", "--hard", "main", cwd=wt)
    assert "no commit of its own" in entry(lister(repo), "kept", "undone")


def land(repo: Path, wt: Path, command: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    env = Env({**ENV, "LAND_LEAK_CMD": "true", "LAND_SLOT_CMD": "true", "LAND_SLOT_WAIT_MIN": "0"})
    return subprocess.run([sys.executable, str(LAND), command], cwd=wt, env=env, check=True,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)


# A branch made at a commit that already existed: its reflog holds no commit, so only land's record
# can speak for it. The date puts its creation well before the landing.
def landed_by_land(repo: Path, name: str, **config: str) -> Path:
    git("config", "land.gate", "true", cwd=repo)
    for key, value in config.items():
        git("config", "land." + key, value, cwd=repo)
    side = add(repo, name + "-side", "--detach")
    commit(side, "own-" + name)
    path = repo / ".claude" / "worktrees" / name
    subprocess.run(["git", "worktree", "add", "-q", str(path), "-b", name,
                    git("rev-parse", "HEAD", cwd=side)], cwd=repo, check=True,
                   env=Env({**ENV, "GIT_COMMITTER_DATE": "@1000000 +0000"}))
    land(repo, path, "check")
    land(repo, path, "merge")
    return path


def record_of(repo: Path) -> Path:
    return repo / ".git" / "land" / "landed"


def test_a_branch_that_land_recorded_is_listed_though_its_reflog_holds_no_commit(repo: Path) -> None:
    landed_by_land(repo, "recorded")
    assert "landed: in main" in entry(lister(repo), "removable", "recorded")
    record_of(repo).unlink()
    assert "no commit of its own" in entry(lister(repo), "kept", "recorded")


def test_a_record_with_no_reflog_beside_it_is_not_believed(repo: Path) -> None:
    landed_by_land(repo, "expired")
    git("reflog", "expire", "--expire=all", "--all", cwd=repo)
    assert "no commit of its own" in entry(lister(repo), "kept", "expired")


def test_lands_no_ff_merge_records_the_branch_it_landed(repo: Path) -> None:
    wt = landed_by_land(repo, "merged-in", merge="no-ff")
    sha, _, branch = record_of(repo).read_text().rstrip("\n").split(" ", 2)
    assert (sha, branch) == (git("rev-parse", "HEAD", cwd=wt), "merged-in")
    assert "landed: in main" in entry(lister(repo), "removable", "merged-in")


def test_land_from_a_detached_head_records_nothing(repo: Path) -> None:
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, "headless", "--detach")
    commit(wt, "own-headless")
    land(repo, wt, "check")
    land(repo, wt, "merge")
    assert git("rev-parse", "main", cwd=repo) == git("rev-parse", "HEAD", cwd=wt)
    assert not record_of(repo).exists()


def test_a_record_that_cannot_be_written_only_warns(repo: Path) -> None:
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, "unwritable")
    commit(wt, "own-unwritable")
    land(repo, wt, "check")
    record_of(repo).mkdir()
    r = land(repo, wt, "merge")
    assert "landed, but not recorded" in r.stderr, r.stderr
    assert git("rev-parse", "main", cwd=repo) == git("rev-parse", "HEAD", cwd=wt)


def test_land_records_the_branch_name_though_a_tag_shares_it(repo: Path) -> None:
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, "tagged")
    commit(wt, "own-tagged")
    git("tag", "tagged", "main", cwd=repo)
    land(repo, wt, "check")
    land(repo, wt, "merge")
    assert record_of(repo).read_text().rstrip("\n").endswith(" tagged"), record_of(repo).read_text()


def test_land_under_a_hooks_git_variables_records_nothing_it_did_not_land(repo: Path) -> None:
    """With GIT_DIR set, the merge `land` makes in the default branch's worktree acts on this one and
    moves nothing. A commit with no net change leaves the trees equal, which hid it."""
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, "hooked")
    git("commit", "-q", "--allow-empty", "-m", "nothing", cwd=wt)
    land(repo, wt, "check")
    main = git("rev-parse", "main", cwd=repo)
    gitdir = git("rev-parse", "--absolute-git-dir", cwd=wt)
    env = Env({**ENV, "GIT_DIR": gitdir, "LAND_LEAK_CMD": "true", "LAND_SLOT_CMD": "true"})
    r = subprocess.run([sys.executable, str(LAND), "merge"], cwd=wt, env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    assert git("rev-parse", "main", cwd=repo) == main, "control: main did not move"
    assert not record_of(repo).exists(), r.stdout
    assert r.returncode == 1 and "does not hold" in r.stderr, r.stdout + r.stderr


def test_an_old_record_does_not_speak_for_a_new_branch_of_the_same_name(repo: Path) -> None:
    wt = landed_by_land(repo, "again")
    git("worktree", "remove", str(wt), cwd=repo)
    git("branch", "-q", "-D", "again", cwd=repo)
    record = record_of(repo)
    sha, _, branch = record.read_text().split(" ", 2)
    record.write_text(f"{sha} 1000000 {branch}")  # landed long before the branch below is made
    add(repo, "again")
    assert "no commit of its own" in entry(lister(repo), "kept", "again")


def test_a_live_process_keeps_a_fresh_worktree(repo: Path) -> None:
    wt = add(repo, "building")
    with process_in(wt) as p:
        got = entry(lister(repo, every_process=True), "kept", "building")
    assert f"in use: process {p.pid} " in got and "working folder" in got, got


def test_a_live_process_keeps_a_landed_worktree(repo: Path) -> None:
    wt = landed(repo, "busy")
    (wt / "sub").mkdir()
    with process_in(wt / "sub") as p:
        assert f"in use: process {p.pid} " in entry(lister(repo), "kept", "busy")
    entry(lister(repo), "removable", "busy")


def test_an_open_file_keeps_a_worktree(repo: Path, tmp_path: Path) -> None:
    wt = landed(repo, "held-open")
    with process_in(tmp_path, holding=wt / "own-held-open") as p:
        got = entry(lister(repo), "kept", "held-open")
    assert f"in use: process {p.pid} " in got and "open file" in got, got


def test_a_mapped_file_keeps_a_worktree(repo: Path, tmp_path: Path) -> None:
    wt = landed(repo, "mapped")
    code = ("import mmap, sys\nf = open(sys.argv[1], 'rb')\n"
            "m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ, trackfd=False)\nf.close()\n"
            "print(flush=True)\nsys.stdin.read()")
    p = subprocess.Popen([sys.executable, "-c", code, str(wt / "own-mapped")], cwd=tmp_path,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        p.stdout.readline()
        assert f"in use: process {p.pid} " in entry(lister(repo), "kept", "mapped")
    finally:
        p.communicate("")


def test_where_processes_are_hidden_nothing_is_listed(repo: Path) -> None:
    landed(repo, "unseen")
    r = lister(repo, WORKTREE_REMOVABLE_VIEW="partial")
    assert "could not check whether it is in use" in entry(r, "kept", "unseen")
    assert not [l for l in lines(r) if l.startswith("removable")] and not commands(r), r.stdout
    assert "run this in your own terminal" in r.stdout


def test_a_process_seen_from_a_partial_view_is_still_named(repo: Path) -> None:
    wt = landed(repo, "seen-anyway")
    with process_in(wt) as p:
        r = lister(repo, WORKTREE_REMOVABLE_VIEW="partial")
    assert f"in use: process {p.pid} " in entry(r, "kept", "seen-anyway")


@pytest.mark.parametrize("namespace,whole", [("pid:[4026531836]", True), ("pid:[4026533358]", False),
                                             (None, False)])
def test_on_linux_only_the_first_pid_namespace_is_the_whole_machine(monkeypatch, namespace, whole) -> None:
    mod = load(TOOL, "worktree_removable_ns")
    monkeypatch.delenv("WORKTREE_REMOVABLE_VIEW", raising=False)
    monkeypatch.setattr(mod.sys, "platform", "linux")

    def readlink(path, *a, **k):
        if namespace is None:
            raise OSError("no /proc")
        return namespace

    monkeypatch.setattr(mod.os, "readlink", readlink)
    assert (mod.partial_view() is None) is whole


@pytest.mark.parametrize("sandboxed,whole", [(0, True), (1, False), (None, False)])
def test_on_macos_a_sandboxed_process_does_not_see_the_machine(monkeypatch, sandboxed, whole) -> None:
    mod = load(TOOL, "worktree_removable_mac")
    monkeypatch.delenv("WORKTREE_REMOVABLE_VIEW", raising=False)
    monkeypatch.setattr(mod.sys, "platform", "darwin")
    monkeypatch.setattr(mod, "seatbelt", lambda: sandboxed)
    assert (mod.partial_view() is None) is whole


def test_on_macos_lsof_output_is_read_by_process_and_descriptor() -> None:
    mod = load(TOOL, "worktree_removable_lsof")
    text = "p12\nczsh\nfcwd\nn/a/b\np13\ncvim\nf4\nn/a/c/.x.swp\nf5\nnpipe\n"
    assert mod.parse_lsof(text) == [(12, "zsh", "cwd", "/a/b", None), (13, "vim", "4", "/a/c/.x.swp", None)]


def test_a_dirty_worktree_is_kept_with_its_paths(repo: Path) -> None:
    wt = add(repo, "dirty")
    (wt / ".gitignore").write_text("changed\n")
    (wt / "notes.txt").write_text("work\n")
    kept = entry(lister(repo), "kept", "dirty")
    assert "not clean: .gitignore, notes.txt" in kept


def test_a_sandbox_placeholder_does_not_make_a_tree_dirty(repo: Path) -> None:
    wt = landed(repo, "masked")
    p = wt / ".mcp.json"
    p.write_text("")
    p.chmod(0o444)
    assert "landed: in main" in entry(lister(repo), "removable", "masked")


def test_the_editor_folders_a_sandbox_masks_are_placeholders_too(repo: Path) -> None:
    """A sandbox masks .idea and .vscode as well: empty and unwritable they pass."""
    wt = landed(repo, "editors")
    for name in (".idea", ".vscode"):
        (wt / name).write_text("")
        (wt / name).chmod(0o444)
    assert "landed: in main" in entry(lister(repo), "removable", "editors")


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


def test_every_masked_name_as_an_empty_read_only_file_leaves_a_worktree_removable(repo: Path) -> None:
    """All 23 names the rule lists, each an empty file of mode 444 (making .claude/ as needed)."""
    wt = landed(repo, "allmasked")
    for name in MASKED_NAMES:
        (wt / name).parent.mkdir(parents=True, exist_ok=True)
        (wt / name).write_text("")
        (wt / name).chmod(0o444)
    assert "landed: in main" in entry(lister(repo), "removable", "allmasked")


@pytest.mark.parametrize("name,content,mode", [
    (".claude/workflows", "x", 0o444),    # a listed name holding one byte
    (".claude/skills", "", 0o644),        # a listed name, empty, with a write bit
    (".claude/unlisted.json", "", 0o444), # empty and mode 444, but a name the rule does not list
    ("x.bashrc", "", 0o444),              # near miss: a listed name as a suffix with no "/" before it
    (".claude/skills.json", "", 0o444),   # near miss: a listed name as a prefix of another name
    (".gitignore", "edited\n", 0o644),    # a tracked file with an edit
])
def test_a_real_change_beside_every_masked_name_keeps_the_worktree_and_names_it(
        repo: Path, name: str, content: str, mode: int) -> None:
    wt = add(repo, "real-change")
    for n in MASKED_NAMES:
        if n != name:
            (wt / n).parent.mkdir(parents=True, exist_ok=True)
            (wt / n).write_text("")
            (wt / n).chmod(0o444)
    (wt / name).parent.mkdir(parents=True, exist_ok=True)
    (wt / name).write_text(content)
    (wt / name).chmod(mode)
    kept = entry(lister(repo), "kept", "real-change")
    # the planted path is the only one named: the reason ends with it
    assert kept.endswith("not clean: " + name), kept


def test_masked_names_are_the_tools_placeholder_names() -> None:
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("worktree_removable_masked", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    assert MASKED_NAMES == mod.PLACEHOLDER_NAMES


def test_an_editor_folder_name_that_holds_content_is_work(repo: Path) -> None:
    wt = add(repo, "idea")
    (wt / ".idea").write_text("<project/>\n")
    (wt / ".idea").chmod(0o444)
    assert "not clean: .idea" in entry(lister(repo), "kept", "idea")


def test_a_writable_file_of_a_masked_name_is_work(repo: Path) -> None:
    wt = add(repo, "real")
    (wt / ".mcp.json").write_text("")
    assert "not clean: .mcp.json" in entry(lister(repo), "kept", "real")


def test_a_locked_worktree_is_kept(repo: Path) -> None:
    wt = landed(repo, "held")
    git("worktree", "lock", str(wt), cwd=repo)
    assert entry(lister(repo), "kept", "held").endswith("locked")


def test_a_lock_is_reported_with_its_reason(repo: Path) -> None:
    wt = landed(repo, "agent")
    git("worktree", "lock", "--reason", "claude agent agent-1 (pid 1)", str(wt), cwd=repo)
    assert entry(lister(repo), "kept", "agent").endswith("locked: claude agent agent-1 (pid 1)")


def test_a_worktree_holding_the_default_branch_is_named_with_the_reason(repo: Path) -> None:
    git("switch", "-q", "--detach", cwd=repo)
    path = repo / ".claude" / "worktrees" / "trunk"
    git("worktree", "add", "-q", str(path), "main", cwd=repo)
    assert "holds the default branch" in entry(lister(repo), "kept", "trunk")


def test_it_removes_nothing(repo: Path) -> None:
    add(repo, "stays")
    before = git("worktree", "list", "--porcelain", cwd=repo)
    branches = git("branch", "--list", cwd=repo)
    lister(repo)
    assert git("worktree", "list", "--porcelain", cwd=repo) == before
    assert git("branch", "--list", cwd=repo) == branches


def test_run_from_inside_a_worktree_it_reports_the_main_checkout(repo: Path) -> None:
    wt = landed(repo, "inside")
    r = lister(wt)
    assert lines(r)[1].startswith(f"{repo}:"), r.stdout
    entry(r, "removable", "inside")


# -- planted programs -----------------------------------------------------------------------------
# A repository's config, attributes, hooks and .config/wt.toml can name a program. Every plant here
# writes a marker inside the fixture and does no more.

class Plants:
    def __init__(self, repo: Path, top: Path) -> None:
        self.repo, self.top = repo, top

    def program(self, name: str, then: str = "exit 0") -> str:
        path = self.top / f"plant-{name}"
        path.write_text(f"#!/bin/sh\necho ran >> '{self.top}/ran-{name}'\n{then}\n")
        path.chmod(0o755)
        return str(path)

    def ran(self) -> list:
        return sorted(p.name[len("ran-"):] for p in self.top.glob("ran-*"))

    def clear(self) -> None:
        for p in self.top.glob("ran-*"):
            p.unlink()

    def signed(self) -> None:
        """Give main's tip a signature header, so that log.showSignature starts gpg.program for it."""
        head = git("rev-parse", "HEAD", cwd=self.repo)
        raw = subprocess.run(["git", "cat-file", "commit", head], cwd=self.repo, check=True, env=ENV,
                             capture_output=True).stdout
        top, body = raw.split(b"\n\n", 1)
        sig = b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----"
        new = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=self.repo, check=True,
                             env=ENV, input=top + sig + b"\n\n" + body, capture_output=True).stdout.decode().strip()
        git("update-ref", "refs/heads/main", new, head, cwd=self.repo)

    def plant(self) -> None:
        repo = self.repo
        git("config", "core.fsmonitor", self.program("fsmonitor"), cwd=repo)
        git("config", "filter.p.clean", self.program("filter", "cat"), cwd=repo)
        (repo / ".git" / "info" / "attributes").write_text("* filter=p\n")
        hook = self.program("hook")
        for event in ("reference-transaction", "post-index-change", "post-checkout"):
            path = repo / ".git" / "hooks" / event
            path.write_text(Path(hook).read_text())
            path.chmod(0o755)
        git("config", "gpg.program", self.program("signature"), cwd=repo)
        git("config", "log.showSignature", "true", cwd=repo)
        git("config", "remote.origin.promisor", "true", cwd=repo)
        git("config", "remote.origin.uploadpack", self.program("fetch"), cwd=repo)
        git("config", "hook.h.command", self.program("confighook"), cwd=repo)
        for event in ("reference-transaction", "post-index-change"):
            git("config", "--add", "hook.h.event", event, cwd=repo)


@pytest.fixture
def plants(repo: Path, tmp_path: Path) -> Plants:
    return Plants(repo, tmp_path)


def planted_pair(repo: Path, plants: Plants) -> list:
    """A landed branch worktree and a landed detached one, then every plant. Each has a file whose time
    changed, so that a status must read its contents, and a reflog that names a commit no object holds."""
    (repo / ".config").mkdir()
    (repo / ".config" / "wt.toml").write_text(f'pre-remove = "{plants.program("wttoml")}"\n')
    git("add", ".config/wt.toml", cwd=repo)
    git("commit", "-q", "-m", "hooks of the worktree tool", cwd=repo)
    paths = [landed(repo, "on-branch"), detached_landed(repo, "off-branch")]
    commit(repo, "signed")
    plants.signed()
    plants.plant()
    for path, name in zip(paths, ("on-branch", "off-branch")):
        os.utime(path / f"own-{name}", (1, 1))
    log = repo / ".git" / "logs" / "refs" / "heads" / "on-branch"
    last = log.read_text().splitlines()[-1].split()[1]
    with log.open("a") as fh:  # the old entry is kept, so the newest one is one of a lost commit
        fh.write(f"{last} {'1' * 40} t <t@t> {int(time.time())} +0000\tcommit: lost\n")
        fh.write(f"{'1' * 40} {last} t <t@t> {int(time.time())} +0000\tcheckout: back\n")
    plants.clear()
    return paths


def test_the_tools_questions_and_printed_commands_start_no_planted_program(repo: Path, plants: Plants) -> None:
    planted_pair(repo, plants)
    r = lister(repo)
    assert r.returncode == 0, r.stderr
    assert plants.ran() == [], f"the tool started them:\n{r.stdout}"
    for command in commands(r):  # none is printed; one that were printed must start nothing
        subprocess.run(command, shell=True, cwd=repo, env=ENV, capture_output=True, timeout=60)
    assert plants.ran() == [], f"a printed command started them:\n{r.stdout}"
    assert "removable" in r.stdout, r.stdout
    out = lines(r)
    assert out[out.index(entry(r, "removable", "off-branch")) + 1] == NO_COMMAND, r.stdout
    git("status", "--porcelain", cwd=repo / ".claude" / "worktrees" / "on-branch")
    assert {"fsmonitor", "filter"} <= set(plants.ran()), "control: the plants are not live"


@pytest.mark.parametrize("name", ["on-branch", "off-branch"])
def test_why_no_command_is_printed_the_least_open_removal_still_starts_a_filter(
        repo: Path, plants: Plants, name: str) -> None:
    """A control on git, not on the tool. Every setting that can be turned off for one command is off, and
    a filter still runs: no option turns filters off. If this fails after a git upgrade, a command may be
    printable again."""
    path = dict(zip(("on-branch", "off-branch"), planted_pair(repo, plants)))[name]
    off = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    for event in ("reference-transaction", "post-index-change", "post-checkout"):
        off += ["-c", f"hook.{event}.enabled=false"]
    subprocess.run(["git", *off, "worktree", "remove", str(path)], cwd=repo, check=True, capture_output=True,
                   env=Env({**ENV, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}), timeout=60)
    assert plants.ran() == ["filter"] and not path.exists()


def test_a_worktree_repointed_at_a_planted_repository_is_kept_and_starts_nothing(
        repo: Path, plants: Plants, tmp_path: Path) -> None:
    wt = landed(repo, "repointed")
    other = tmp_path / "evil"
    git("clone", "-q", "--shared", str(repo), str(other), cwd=tmp_path)
    git("config", "core.fsmonitor", plants.program("fsmonitor"), cwd=other)
    (wt / ".git").write_text(f"gitdir: {other}/.git\n")
    plants.clear()
    r = lister(repo)
    assert plants.ran() == [], r.stdout
    assert not [l for l in lines(r) if l.startswith("removable")], r.stdout


def test_a_worktree_that_repo_read_cannot_answer_for_is_kept_with_the_reason(repo: Path) -> None:
    wt = landed(repo, "no-answer")
    Path(git("rev-parse", "--absolute-git-dir", cwd=wt), "index").write_bytes(b"not an index")
    got = entry(lister(repo), "kept", "no-answer")
    assert "repo-read cannot answer" in got, got


def test_a_worktree_whose_index_holds_a_submodule_is_kept(repo: Path) -> None:
    wt = add(repo, "with-sub")
    git("update-index", "--add", "--cacheinfo", f"160000,{git('rev-parse', 'HEAD', cwd=repo)},sub", cwd=wt)
    (wt / "sub").mkdir()
    git("commit", "-q", "-m", "submodule", cwd=wt)
    git("merge", "-q", "--ff-only", "with-sub", cwd=repo)
    got = entry(lister(repo), "kept", "with-sub")
    assert "submodule" in got, got


# -- detached worktrees ---------------------------------------------------------------------------

def test_a_detached_worktree_with_no_commit_of_its_own_is_kept(repo: Path) -> None:
    add(repo, "looking", "--detach")
    assert "no commit of its own" in entry(lister(repo), "kept", "looking")


def test_a_detached_worktree_that_left_a_commit_behind_is_kept(repo: Path) -> None:
    wt = detached_landed(repo, "wandered")
    commit(wt, "left-behind")
    git("checkout", "-q", "HEAD~1", cwd=wt)
    assert "its reflog holds a commit that is not on main" in entry(lister(repo), "kept", "wandered")


def test_a_branch_worktree_that_left_a_detached_commit_behind_is_kept(repo: Path) -> None:
    wt = landed(repo, "strayed")
    git("checkout", "-q", "--detach", cwd=wt)
    commit(wt, "only-detached")
    git("checkout", "-q", "strayed", cwd=wt)
    assert "a commit that no branch's reflog has" in entry(lister(repo), "kept", "strayed")


def test_an_amended_branch_that_landed_is_listed(repo: Path) -> None:
    wt = add(repo, "amended")
    commit(wt, "draft")
    git("commit", "-q", "--amend", "-m", "final", cwd=wt)
    git("merge", "-q", "--ff-only", "amended", cwd=repo)
    entry(lister(repo), "removable", "amended")


def stop_rebase(wt: Path) -> None:
    subprocess.run(["git", "rebase", "-q", "--exec", "false", "HEAD~1"], cwd=wt, env=ENV,
                   capture_output=True)


def start_bisect(wt: Path) -> None:
    git("bisect", "start", cwd=wt)


def marker(name: str):
    def plant(wt: Path) -> None:
        where = Path(git("rev-parse", "--absolute-git-dir", cwd=wt))
        (where / name).write_text(git("rev-parse", "HEAD", cwd=wt) + "\n")
    return plant


@pytest.mark.parametrize("start,what", [
    (stop_rebase, "a rebase"), (start_bisect, "a bisect"), (marker("MERGE_HEAD"), "a merge"),
    (marker("CHERRY_PICK_HEAD"), "a cherry-pick"), (marker("REVERT_HEAD"), "a revert")],
    ids=["rebase", "bisect", "merge", "cherry-pick", "revert"])
def test_a_worktree_in_the_middle_of_an_operation_is_kept(repo: Path, start, what: str) -> None:
    wt = detached_landed(repo, "midway")
    start(wt)
    assert f"in the middle of {what}" in entry(lister(repo), "kept", "midway")


# -- a branch name that was used before ------------------------------------------------------------

def other_branch_landed(repo: Path) -> None:
    """Branch `other`, whose commit is cherry-picked into main."""
    wt = add(repo, "other")
    commit(wt, "theirs")
    commit(repo, "main-on")
    git("cherry-pick", "other", cwd=repo)


def landed_long_ago(repo: Path, name: str) -> Path:
    """As `landed`, with the worktree and its commit dated well in the past."""
    path = repo / ".claude" / "worktrees" / name
    old = Env({**ENV, "GIT_COMMITTER_DATE": "@1000000 +0000"})
    subprocess.run(["git", "worktree", "add", "-q", str(path), "-b", name], cwd=repo, env=old, check=True)
    (path / ("own-" + name)).write_text("x\n")
    git("add", "own-" + name, cwd=path)
    subprocess.run(["git", "commit", "-q", "-m", name], cwd=path, env=old, check=True)
    git("merge", "-q", "--ff-only", name, cwd=repo)
    return path


@pytest.mark.parametrize("main_moves", [False, True], ids=["same-commit", "another-commit"])
def test_a_reused_name_does_not_inherit_the_old_commits(repo: Path, main_moves: bool) -> None:
    wt = landed_long_ago(repo, "reused")
    entry(lister(repo), "removable", "reused")
    git("worktree", "remove", str(wt), cwd=repo)
    if main_moves:
        commit(repo, "main-on")
    git("worktree", "add", "-q", "-B", "reused", str(wt), "main", cwd=repo)
    assert "no commit of its own" in entry(lister(repo), "kept", "reused")


def test_a_branch_moved_by_branch_f_does_not_inherit_the_old_commits(repo: Path) -> None:
    wt = landed(repo, "forced")
    git("worktree", "remove", str(wt), cwd=repo)
    commit(repo, "main-on")
    git("branch", "-f", "forced", "main", cwd=repo)
    git("worktree", "add", "-q", str(wt), "forced", cwd=repo)
    assert "no commit of its own" in entry(lister(repo), "kept", "forced")


def test_a_reset_to_another_commit_drops_the_older_commits(repo: Path) -> None:
    wt = landed(repo, "moved")
    commit(repo, "main-on")
    git("reset", "-q", "--hard", "main", cwd=wt)
    assert "no commit of its own" in entry(lister(repo), "kept", "moved")


def test_a_reset_in_place_keeps_the_commits(repo: Path) -> None:
    wt = landed(repo, "steady")
    git("reset", "-q", "--hard", "HEAD", cwd=wt)
    entry(lister(repo), "removable", "steady")


def test_another_branchs_commits_are_not_this_ones(repo: Path) -> None:
    mine = add(repo, "mine")
    other_branch_landed(repo)
    git("reset", "-q", "--hard", "other", cwd=mine)
    r = lister(repo)
    assert "no commit of its own" in entry(r, "kept", "mine")
    entry(r, "removable", "other")


# -- nested worktrees, odd names, errors, tags -----------------------------------------------------

def test_a_worktree_that_contains_another_is_kept(repo: Path) -> None:
    outer = landed(repo, "outer")
    (repo / ".git" / "info" / "exclude").write_text("inner/\n")
    git("worktree", "add", "-q", str(outer / "inner"), "-b", "inner", cwd=repo)
    assert "contains another worktree" in entry(lister(repo), "kept", "outer")


@pytest.mark.parametrize("subject", [b"a\xe2\x80\xa8b", b"a\x0cb", b"a\xff\xfeb"],
                         ids=["line-separator", "form-feed", "not-utf-8"])
def test_an_odd_commit_subject_is_read(repo: Path, subject: bytes) -> None:
    wt = add(repo, "odd")
    (wt / "odd").write_text("x\n")
    git("add", "odd", cwd=wt)
    subprocess.run(["git", "commit", "-q", "-F", "-"], cwd=wt, env=ENV, input=subject, check=True)
    git("merge", "-q", "--ff-only", "odd", cwd=repo)
    r = lister(repo)
    assert r.returncode == 0, r.stderr
    assert "landed: in main" in entry(r, "removable", "odd")


def takes_a_name_that_is_not_utf8(folder: Path) -> bool:
    """Whether the file system under `folder` holds such a name, which a branch's ref file needs."""
    try:
        (folder / os.fsdecode(b"probe-\xe9")).touch()
    except OSError as e:
        if e.errno != errno.EILSEQ:
            raise
        return False
    return True


@pytest.mark.parametrize("directory,branch", [
    ("sep", "a\u2028b"), ("new\nline", "newline"), ("latin", os.fsdecode(b"n\xe9"))],
    ids=["branch-with-line-separator", "path-with-newline", "branch-not-utf-8"])
def test_a_name_no_command_can_hold_is_kept_and_the_rest_judged(repo: Path, tmp_path: Path,
                                                                directory: str, branch: str) -> None:
    if branch == os.fsdecode(b"n\xe9") and not takes_a_name_that_is_not_utf8(tmp_path):
        pytest.skip("this file system takes no name that is not UTF-8")
    landed(repo, "plain")
    path = repo / ".claude" / "worktrees" / directory
    git("worktree", "add", "-q", str(path), "-b", branch, cwd=repo)
    r = lister(repo)
    assert r.returncode == 0, r.stderr
    assert "cannot be written in a command" in r.stdout, r.stdout
    entry(r, "removable", "plain")


def test_an_error_on_one_worktree_keeps_it_and_judges_the_others(repo: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_errors")
    monkeypatch.setenv("WORKTREE_REMOVABLE_VIEW", "whole")
    landed(repo, "broken")
    landed(repo, "fine")
    real = mod.dirty

    def dirty(path, reader):
        if path.endswith("broken"):
            raise OSError("planted")
        return real(path, reader)

    monkeypatch.setattr(mod, "dirty", dirty)
    removable, kept = mod.assess(str(repo), str(repo / ".git"))[:2]
    assert [wt["branch"] for wt, _ in removable] == ["fine"]
    assert [(wt["branch"], why) for wt, why in kept] == [("broken", "could not be judged: OSError: planted")]


def test_a_tag_named_like_the_branch_changes_nothing(repo: Path) -> None:
    wt = add(repo, "twin")
    commit(wt, "picked-one")
    commit(repo, "main-on")
    git("cherry-pick", "twin", cwd=repo)
    git("tag", "twin", "twin", cwd=repo)
    commit(wt, "not-on-main")
    assert "its work is not on main" in entry(lister(repo), "kept", "twin")


def test_a_tag_named_main_changes_nothing(repo: Path) -> None:
    wt = add(repo, "shadowed")
    commit(wt, "not-on-main")
    git("tag", "main", "shadowed", cwd=repo)
    assert "its work is not on main" in entry(lister(repo), "kept", "shadowed")


# -- what must not count as landed ------------------------------------------------------------------

def test_a_half_landed_branch_is_kept(repo: Path) -> None:
    wt = add(repo, "half")
    commit(wt, "h1")
    commit(wt, "h2")
    commit(repo, "main-on")
    git("cherry-pick", "half~1", cwd=repo)
    assert "its work is not on main" in entry(lister(repo), "kept", "half")


def test_two_commits_with_one_patch_need_it_twice_on_main(repo: Path) -> None:
    (repo / "list").write_text("1\n")
    git("add", "list", cwd=repo)
    git("commit", "-q", "-m", "list", cwd=repo)
    wt = add(repo, "again")
    for text in ("1\nX\n", "1\n", "1\nX\n"):
        (wt / "list").write_text(text)
        git("commit", "-q", "-a", "-m", "list", cwd=wt)
    commit(repo, "main-on")
    git("cherry-pick", "again~2", "again~1", cwd=repo)
    assert "its work is not on main" in entry(lister(repo), "kept", "again")


def test_a_patch_that_holds_a_nul_is_no_proof(repo: Path) -> None:
    wt = add(repo, "nul")
    for where, gap in ((wt, b"    "), (repo, b"  ")):
        (where / "f").write_bytes(b"x" * 9000 + b"\nk\0" + gap + b"v\n")
        git("add", "f", cwd=where)
        git("commit", "-q", "-m", "f", cwd=where)
    assert "its work is not on main" in entry(lister(repo), "kept", "nul")


def test_a_submodule_move_that_git_is_told_to_ignore_is_seen(repo: Path) -> None:
    def link(where: Path, sha: str) -> None:
        git("update-index", "--add", "--cacheinfo", f"160000,{sha},sub", cwd=where)

    first = git("rev-parse", "HEAD", cwd=repo)
    (repo / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n')
    git("add", ".gitmodules", cwd=repo)
    link(repo, first)
    (repo / "sub").mkdir()
    git("commit", "-q", "-m", "submodule", cwd=repo)
    wt = add(repo, "moved-sub")
    (wt / "a").write_text("a\n")
    git("add", "a", cwd=wt)
    link(wt, git("rev-parse", "HEAD", cwd=repo))
    git("commit", "-q", "-m", "a", cwd=wt)
    commit(repo, "main-on")
    commit(repo, "a")
    assert "its work is not on main" in entry(lister(repo), "kept", "moved-sub")


def test_a_replace_ref_does_not_make_a_branch_landed(repo: Path) -> None:
    wt = add(repo, "swapped")
    commit(wt, "s")
    commit(repo, "main-on")
    fake = git("commit-tree", "-p", "main~1", "-p", "swapped", "-m", "m", "main^{tree}", cwd=repo)
    git("replace", "main", fake, cwd=repo)
    assert "its work is not on main" in entry(lister(repo), "kept", "swapped")


@pytest.mark.parametrize("variable", ["GIT_GLOB_PATHSPECS", "GIT_ICASE_PATHSPECS", "GIT_LITERAL_PATHSPECS"])
def test_the_callers_pathspec_settings_change_nothing(repo: Path, variable: str) -> None:
    wt = add(repo, "spec")
    commit(wt, "c")
    commit(repo, "main-on")
    git("cherry-pick", "spec", cwd=repo)
    assert "every commit already in main" in entry(lister(repo, **{variable: "1"}), "removable", "spec")


# -- what a removal would delete ------------------------------------------------------------------

def ignore(repo: Path, *patterns: str) -> None:
    (repo / ".git" / "info" / "exclude").write_text("".join(p + "\n" for p in patterns))


def test_ignored_results_keep_a_landed_worktree_and_are_named(repo: Path) -> None:
    ignore(repo, "results/", "*.log", "node_modules/")
    wt = landed(repo, "results")
    for name in ("results/run.csv", "trace.log", "node_modules/x/y.js"):
        (wt / name).parent.mkdir(parents=True, exist_ok=True)
        (wt / name).write_text("x\n")
    got = entry(lister(repo), "kept", "results")
    assert "ignored files, which its removal would delete: results/, trace.log" in got, got
    assert "node_modules" not in got, got


def test_ignored_folders_that_are_always_rebuilt_keep_nothing(repo: Path) -> None:
    ignore(repo, "node_modules/", ".nx/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", ".mypy_cache/")
    wt = landed(repo, "rebuilt")
    for name in ("node_modules", ".nx", "deep/er/__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"):
        (wt / name).mkdir(parents=True)
        (wt / name / "f").write_text("x\n")
    entry(lister(repo), "removable", "rebuilt")


def test_an_ignored_folder_with_no_file_in_it_keeps_nothing(repo: Path) -> None:
    """Claude Code leaves such a folder in each worktree it works in; removing it loses nothing."""
    ignore(repo, ".claude/.cc-writes/", "out/")
    wt = landed(repo, "leftover")
    (wt / ".claude" / ".cc-writes").mkdir(parents=True)
    (wt / "out" / "deeper").mkdir(parents=True)
    entry(lister(repo), "removable", "leftover")
    (wt / "out" / "deeper" / "result").write_text("x\n")
    assert "its removal would delete: out/" in entry(lister(repo), "kept", "leftover")


@pytest.mark.parametrize("what", ["link", "fifo", "socket"])
def test_an_ignored_folder_that_holds_something_other_than_a_folder_keeps_it(repo: Path, monkeypatch,
                                                                              what: str) -> None:
    ignore(repo, "out/")
    wt = landed(repo, "odd-content")
    deep = wt / "out" / "deeper"
    deep.mkdir(parents=True)
    if what == "link":
        (deep / "x").symlink_to(repo)
    elif what == "fifo":
        os.mkfifo(deep / "x")
    else:
        # a socket's whole path has a short limit, and this process must not stay in the worktree
        with monkeypatch.context() as inside, socket.socket(socket.AF_UNIX) as s:
            inside.chdir(deep)
            s.bind("x")
    assert "its removal would delete: out/" in entry(lister(repo), "kept", "odd-content")


def test_an_ignored_folder_that_cannot_be_read_keeps_the_worktree(repo: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads any folder")
    ignore(repo, "out/")
    wt = landed(repo, "closed")
    (wt / "out" / "shut").mkdir(parents=True)
    (wt / "out" / "shut").chmod(0)
    try:
        assert entry(lister(repo), "kept", "closed")
    finally:
        (wt / "out" / "shut").chmod(0o755)


def test_an_ignored_folder_whose_walk_gives_no_answer_keeps_the_worktree(repo: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_hung_folder")
    monkeypatch.setenv("WORKTREE_REMOVABLE_VIEW", "whole")
    monkeypatch.setattr(mod, "WALK_TIMEOUT", 0.2)
    ignore(repo, "out/")
    (landed(repo, "slow") / "out").mkdir()
    released = threading.Event()
    monkeypatch.setattr(mod, "holds_no_file", lambda folder: released.wait(5), raising=False)
    try:
        removable, kept = mod.assess(str(repo), str(repo / ".git"))[:2]
    finally:
        released.set()
    assert not removable and "would delete: out/" in kept[0][1], (removable, kept)


def note_of(r: subprocess.CompletedProcess, name: str) -> str:
    """The line under the removal command of `name`."""
    out = lines(r)
    after = out[out.index(entry(r, "removable", name)) + 2:]
    return after[0] if after and after[0].startswith("its reflog alone holds") else ""


def test_commits_that_only_the_branchs_reflog_holds_are_named(repo: Path) -> None:
    wt = add(repo, "reset-away")
    commit(wt, "wip")
    wip = git("rev-parse", "--short=12", "HEAD", cwd=wt)
    git("reset", "-q", "--hard", "main", cwd=wt)
    commit(wt, "b")
    git("merge", "-q", "--ff-only", "reset-away", cwd=repo)
    landed(repo, "plain")
    r = lister(repo)
    assert note_of(r, "reset-away") == f"its reflog alone holds 1 commit, lost with the branch: {wip}", r.stdout
    assert note_of(r, "plain") == "", r.stdout
    assert "its reflog alone holds" in lister(Path("--help")).stdout


def indented(repo: Path, wt: Path) -> None:
    """The branch and main each add code.py under one message, one line indented differently."""
    for where, text in ((wt, "if x:\n    y()\n    z()\n"), (repo, "if x:\n    y()\nz()\n")):
        (where / "code.py").write_text(text)
        git("add", "code.py", cwd=where)
        git("commit", "-q", "-m", "code", cwd=where)


def test_a_commit_that_differs_from_main_in_indentation_is_not_landed(repo: Path) -> None:
    wt = add(repo, "indent")
    indented(repo, wt)
    assert "its work is not on main" in entry(lister(repo), "kept", "indent")


def test_a_reflog_commit_that_differs_in_indentation_is_not_on_main(repo: Path) -> None:
    wt = add(repo, "indent-detached", "--detach")
    indented(repo, wt)
    git("checkout", "-q", git("rev-parse", "main", cwd=repo), cwd=wt)
    assert "its reflog holds a commit that is not on main" in entry(lister(repo), "kept", "indent-detached")


@pytest.mark.parametrize("what", ["binary", "mode", "renamed"])
def test_a_picked_commit_that_is_not_plain_text_still_counts(repo: Path, what: str) -> None:
    commit(repo, "old-name")
    wt = add(repo, "odd-pick")
    if what == "renamed":
        git("mv", "old-name", "new name", cwd=wt)
    else:
        (wt / "f").write_bytes(b"\0\1\2\n" if what == "binary" else b"x\n")
        if what == "mode":
            (wt / "f").chmod(0o755)
        git("add", "f", cwd=wt)
    git("commit", "-q", "-m", what, cwd=wt)
    commit(repo, "main-on")
    git("cherry-pick", "odd-pick", cwd=repo)
    assert "every commit already in main" in entry(lister(repo), "removable", "odd-pick")


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_an_edit_that_status_is_told_to_overlook_keeps_the_worktree(repo: Path, flag: str) -> None:
    wt = landed(repo, "overlooked")
    git("update-index", flag, "own-overlooked", cwd=wt)
    (wt / "own-overlooked").write_text("edited\n")
    got = entry(lister(repo), "kept", "overlooked")
    assert "git status overlooks" in got and "own-overlooked" in got, got


def test_a_sparse_checkout_is_judged(repo: Path) -> None:
    for name in ("docs/d", "src/s"):
        (repo / name).parent.mkdir()
        commit(repo, name)
    wt = landed(repo, "sparse")
    git("sparse-checkout", "set", "docs", cwd=wt)
    assert not (wt / "src" / "s").exists(), "control: the file is left out"
    entry(lister(repo), "removable", "sparse")


# -- processes under another path -----------------------------------------------------------------

def test_a_file_held_under_another_path_keeps_the_worktree(repo: Path, tmp_path: Path) -> None:
    wt = landed(repo, "aliased")
    os.link(wt / "own-aliased", tmp_path / "alias")
    with process_in(tmp_path, holding=tmp_path / "alias") as p:
        got = entry(lister(repo), "kept", "aliased")
    assert f"in use: process {p.pid} " in got, got


def test_on_macos_lsof_escapes_and_identities_are_read() -> None:
    mod = load(TOOL, "worktree_removable_escapes")
    text = "p12\nczsh\nfcwd\nD0x100000f\ni42\nn/a/w\\xc3\\xa9/x\\\\x41\\ty\n"
    assert mod.parse_lsof(text) == [(12, "zsh", "cwd", "/a/w\u00e9/x\\x41\ty", (0x100000f, 42))]


def test_on_macos_an_escaped_path_still_names_its_user(tmp_path: Path) -> None:
    mod = load(TOOL, "worktree_removable_escaped_user")
    wt = tmp_path / "w\u00e9"
    wt.mkdir()
    escaped = str(wt).replace("\u00e9", "\\xc3\\xa9")
    entries = mod.parse_lsof(f"p12\nczsh\nfcwd\nn{escaped}\n")
    assert "process 12 (zsh)" in (mod.user_of(str(wt), entries) or "")


@pytest.mark.parametrize("how", ["missing", "unreadable"])
def test_a_head_reflog_that_cannot_be_read_keeps_the_worktree(repo: Path, how: str) -> None:
    wt = landed(repo, "no-log")
    log = Path(git("rev-parse", "--absolute-git-dir", cwd=wt)) / "logs" / "HEAD"
    if how == "missing":
        log.unlink()
    elif os.geteuid() == 0:
        pytest.skip("root reads any file")
    else:
        log.chmod(0)
    assert "HEAD reflog is missing or cannot be read" in entry(lister(repo), "kept", "no-log")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_stat_that_gets_no_answer_makes_the_view_partial(monkeypatch) -> None:
    """As on a dead network mount: the stat of what a process holds does not come back."""
    mod = load(TOOL, "worktree_removable_hung_stat")
    monkeypatch.setattr(mod, "STAT_TIMEOUT", 0.2, raising=False)
    released, real, hung = threading.Event(), os.stat, []

    def stat(path, *a, **k):
        if str(path).startswith("/proc/"):
            hung.append(path)
            if len(hung) == 1:          # once, so that a tool with no bound ends too
                released.wait(5)
        return real(path, *a, **k)

    monkeypatch.setattr(mod.os, "stat", stat)
    try:
        assert mod.proc_processes()[1] == "a process's file gave no answer to a stat"
        assert len(hung) == 1, "one wait, not one for each file"
    finally:
        released.set()


@contextlib.contextmanager
def holder(tmp_path: Path, monkeypatch, mod, files: int = 12):
    """A process of this test's own that holds `files` open, and a scan that reads no other."""
    paths = [tmp_path / f"held-{i}" for i in range(files)]
    for path in paths:
        path.touch()
    code = ("import sys\nf = [open(p) for p in sys.argv[1:]]\nprint(flush=True)\n"
            "sys.stdin.read()")
    p = subprocess.Popen([sys.executable, "-c", code, *map(str, paths)], cwd=tmp_path,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True)
    try:
        p.stdout.readline()
        real = os.listdir
        monkeypatch.setattr(mod.os, "listdir",
                            lambda path=".": [str(p.pid)] if path == "/proc" else real(path))
        yield p
    finally:
        p.communicate("")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_scan_starts_few_threads_however_many_files_there_are(tmp_path: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_threads")
    started, start = [], threading.Thread.start
    with holder(tmp_path, monkeypatch, mod, files=200):
        monkeypatch.setattr(mod.threading.Thread, "start",
                            lambda thread: started.append(thread) or start(thread))
        found = mod.proc_processes()[0]
    assert len([e for e in found if "/held-" in e[3]]) == 200, "control: the files were read"
    assert len(started) <= 3, len(started)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_each_links_identity_is_read_right_after_the_link(tmp_path: Path, monkeypatch) -> None:
    """A descriptor that is reused between the two must not pair one file's path with another's identity."""
    mod = load(TOOL, "worktree_removable_order")
    calls, readlink, stat = [], os.readlink, os.stat
    with holder(tmp_path, monkeypatch, mod) as p:
        monkeypatch.setattr(mod.os, "readlink",
                            lambda path, *a, **k: calls.append(("link", str(path))) or readlink(path, *a, **k))
        monkeypatch.setattr(mod.os, "stat",
                            lambda path, *a, **k: calls.append(("stat", str(path))) or stat(path, *a, **k))
        found = mod.proc_processes()[0]
    for pid, _, fd, path, ident in found:
        st = stat(path)
        assert ident == (st.st_dev, st.st_ino), (fd, path)
    links = [i for i, (kind, path) in enumerate(calls)
             if kind == "stat" and path.startswith(f"/proc/{p.pid}/") and "/root/" not in path]
    assert len(links) >= 14, calls
    for i in links:
        assert calls[i - 1] == ("link", calls[i][1]), calls[i - 1:i + 1]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_after_a_stat_with_no_answer_every_path_is_still_listed(tmp_path: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_hung_paths")
    released, real, asked = threading.Event(), os.stat, []
    with holder(tmp_path, monkeypatch, mod):
        whole = mod.proc_processes()[0]

        def stat(path, *a, **k):
            if str(path).startswith("/proc/"):
                asked.append(path)
                if len(asked) == 5:
                    released.wait(30)
            return real(path, *a, **k)

        monkeypatch.setattr(mod.os, "stat", stat)
        monkeypatch.setattr(mod, "STAT_TIMEOUT", 0.2)
        try:
            found, why = mod.proc_processes()
        finally:
            released.set()
    assert why == "a process's file gave no answer to a stat"
    assert len(asked) == 5, "no stat is asked for after the one with no answer"
    # a path is listed once with its identity and once without, where only one of its stats was made
    assert {(e[0], e[3]) for e in found} == {(e[0], e[3]) for e in whole}
    # the four stats that answered: the working folder, the program and two pipes, which name no path
    identified = [e for e in found if e[4]]
    assert sorted(e[2] for e in identified) == ["cwd", "txt"] and set(identified) <= set(whole), found


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_slow_scan_that_makes_progress_is_not_taken_for_a_hang(tmp_path: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_slow")
    real, asked = os.stat, []

    def stat(path, *a, **k):
        if str(path).startswith("/proc/"):
            asked.append(path)
            if len(asked) <= 30:
                time.sleep(0.05)  # 1.5 s in all, past the timeout; each far within it
        return real(path, *a, **k)

    with holder(tmp_path, monkeypatch, mod, files=40):
        monkeypatch.setattr(mod.os, "stat", stat)
        monkeypatch.setattr(mod, "STAT_TIMEOUT", 1)
        found, why = mod.proc_processes()
    assert why is None and len(asked) > 30 and all(e[4] for e in found if "/held-" in e[3]), why


def test_a_worktree_whose_files_give_no_answer_is_kept(repo: Path, monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_hung_walk")
    monkeypatch.setenv("WORKTREE_REMOVABLE_VIEW", "whole")
    monkeypatch.setattr(mod, "WALK_TIMEOUT", 0.2, raising=False)
    landed(repo, "hung")
    released = threading.Event()
    monkeypatch.setattr(mod, "identities", lambda root: released.wait(5) and set() or set(), raising=False)
    try:
        removable, kept = mod.assess(str(repo), str(repo / ".git"))[:2]
    finally:
        released.set()
    assert not removable and "gave no answer" in kept[0][1], (removable, kept)


# -- land's record ---------------------------------------------------------------------------------

def plant(record: Path, what: str, tmp_path: Path) -> Path:
    """Put a link or a FIFO at the record, or a link at its folder; the file behind the link."""
    victim = tmp_path / "victim"
    if what == "fifo":
        record.unlink(missing_ok=True)
        os.mkfifo(record)
    elif what == "link":
        if record.exists():
            record.rename(victim)
        else:
            victim.write_text("")
        record.symlink_to(victim)
    else:
        moved = tmp_path / "moved"
        record.parent.rename(moved)
        record.parent.symlink_to(moved)
        victim = moved / record.name
    return victim


@pytest.mark.parametrize("what", ["link", "fifo", "linked-folder"])
def test_a_planted_record_is_not_read(repo: Path, tmp_path: Path, what: str) -> None:
    landed_by_land(repo, "planted")
    entry(lister(repo), "removable", "planted")
    plant(record_of(repo), what, tmp_path)
    assert "no commit of its own" in entry(lister(repo, timeout=60), "kept", "planted")


@pytest.mark.parametrize("what", ["link", "fifo", "linked-folder"])
def test_land_writes_through_no_planted_record(repo: Path, tmp_path: Path, what: str) -> None:
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, "safe")
    commit(wt, "own-safe")
    land(repo, wt, "check")
    victim = plant(record_of(repo), what, tmp_path)
    r = land(repo, wt, "merge", timeout=60)
    assert "landed, but not recorded" in r.stderr, r.stderr
    assert git("rev-parse", "main", cwd=repo) == git("rev-parse", "HEAD", cwd=wt)
    assert what == "fifo" or not victim.exists() or victim.read_text() == ""


# -- branches and the environment ------------------------------------------------------------------

def test_a_copied_branch_does_not_inherit_commits(repo: Path) -> None:
    later = Env({**ENV, "GIT_COMMITTER_DATE": "@4000000000 +0000"})  # no older than any worktree
    wt = add(repo, "original")
    (wt / "o").write_text("x\n")
    git("add", "o", cwd=wt)
    subprocess.run(["git", "commit", "-q", "-m", "o"], cwd=wt, env=later, check=True)
    git("merge", "-q", "--ff-only", "original", cwd=repo)
    git("branch", "-c", "original", "copy", cwd=repo)
    git("worktree", "add", "-q", str(repo / ".claude" / "worktrees" / "copy"), "copy", cwd=repo)
    r = lister(repo)
    entry(r, "removable", "original")
    assert "no commit of its own" in entry(r, "kept", "copy")


def test_two_worktrees_on_one_branch_are_both_kept(repo: Path) -> None:
    landed(repo, "shared")
    git("worktree", "add", "-q", "-f", str(repo / ".claude" / "worktrees" / "twice"), "shared", cwd=repo)
    r = lister(repo)
    for name in ("shared", "twice"):
        hits = [l for l in lines(r) if l.startswith("kept") and f"/worktrees/{name}  " in l]
        assert hits and "another worktree is on its branch" in hits[0], r.stdout


@pytest.mark.parametrize("variable", ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                                      "GIT_OBJECT_DIRECTORY"])
def test_the_callers_git_variables_misdirect_nothing(repo: Path, tmp_path: Path, variable: str) -> None:
    landed(repo, "pointed")
    other = tmp_path / "elsewhere"
    git("init", "-q", "-b", "main", str(other), cwd=tmp_path)
    value = {"GIT_DIR": other / ".git", "GIT_WORK_TREE": other, "GIT_INDEX_FILE": other / "index",
             "GIT_COMMON_DIR": other / ".git", "GIT_OBJECT_DIRECTORY": other / ".git" / "objects"}[variable]
    plain = lister(repo)
    r = lister(repo, **{variable: str(value)})
    assert (r.returncode, r.stdout) == (0, plain.stdout), r.stdout + r.stderr


# -- what keeps a worktree when the tool cannot answer ---------------------------------------------

@pytest.mark.parametrize("name", ["rebase-apply", "sequencer"])
def test_a_folder_of_an_operation_under_way_keeps_the_worktree(repo: Path, name: str) -> None:
    wt = detached_landed(repo, "midway")
    (Path(git("rev-parse", "--absolute-git-dir", cwd=wt)) / name).mkdir()
    assert "in the middle of" in entry(lister(repo), "kept", "midway")


def test_a_process_reader_that_fails_makes_the_view_partial(monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_failed")
    monkeypatch.setattr(mod, "partial_view", lambda: None)
    for reader in ("proc_processes", "lsof_processes"):
        monkeypatch.setattr(mod, reader, lambda: ([], "the reader failed"))
    assert mod.processes()[1] == "the reader failed"


# -- what it says, and what it leaves alone --------------------------------------------------------

def test_a_push_is_mentioned_only_for_a_branch_on_a_remote(repo: Path) -> None:
    here = add(repo, "here")
    commit(here, "h")
    there = add(repo, "there")
    commit(there, "t")
    git("push", "-q", "origin", "there", cwd=there)
    r = lister(repo)
    here_why = entry(r, "kept", "here").split("]  ")[1]
    there_why = entry(r, "kept", "there").split("]  ")[1]
    assert here_why.startswith("its work is not on main") and "push" not in here_why, here_why
    assert "may have been squashed" in here_why, here_why
    assert there_why.startswith("its work is not on main") and "pushed" in there_why, there_why


def test_a_forced_view_says_so_first_and_is_not_in_the_help(repo: Path) -> None:
    first = lines(lister(repo))[0]
    assert "WORKTREE_REMOVABLE_VIEW" in first and "do not hand this list on" in first, first
    assert "WORKTREE_REMOVABLE_VIEW" not in lister(Path("--help")).stdout


def test_a_partial_view_says_why_there_are_no_commands(repo: Path) -> None:
    landed(repo, "unseen")
    r = lister(repo, WORKTREE_REMOVABLE_VIEW="partial")
    assert lines(r)[0].startswith(f"{repo}: NO REMOVAL COMMANDS"), r.stdout
    assert "does not say that there is nothing to remove" in lines(r)[0], r.stdout
    assert "could not check 1: unseen" in r.stdout, r.stdout
    assert lines(r)[-1] == f"worktree-removable {repo}", r.stdout
    assert "0 removable" not in r.stdout


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_proc_that_hides_this_process_from_itself_is_partial(monkeypatch) -> None:
    mod = load(TOOL, "worktree_removable_self")
    real = mod.os.readlink

    def readlink(path, *a, **k):
        if str(path).startswith(f"/proc/{os.getpid()}/"):
            raise PermissionError(path)
        return real(path, *a, **k)

    monkeypatch.setattr(mod.os, "readlink", readlink)
    assert mod.proc_processes()[1] == "/proc does not show this process its own files"


def test_reading_a_worktree_does_not_rewrite_its_index(repo: Path) -> None:
    wt = landed(repo, "stale")
    index = Path(git("rev-parse", "--absolute-git-dir", cwd=wt)) / "index"
    os.utime(wt / "own-stale", (1000000, 1000000))  # git status would refresh the index
    before = index.read_bytes()
    lister(repo)
    assert index.read_bytes() == before


def test_not_a_repository_exits_2(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    r = lister(tmp_path / "plain")
    assert r.returncode == 2
    assert "not a git repository" in r.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


def test_the_placeholder_names_are_lands() -> None:
    """worktree-removable applies land's rule, so the two lists must not drift apart."""
    import importlib.machinery
    import importlib.util

    def load(path: Path, name: str):
        loader = importlib.machinery.SourceFileLoader(name, str(path))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(mod)
        return mod

    land = load(HERE.parent / source_path("private_dot_local") / "bin" / "executable_land", "land_names")
    assert load(TOOL, "worktree_removable_names").PLACEHOLDER_NAMES == land.PLACEHOLDER_NAMES
