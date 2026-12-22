#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktree-removable, which lists the linked worktrees that may be removed.

Real git, against a bare origin in a scratch directory. Held: a worktree whose branch has a commit of
its own that is on main, by commit or by patch id, is listed with its removal command, and so is a
detached one at a landed commit. Kept, each with its reason: one in use (a live process's working
folder or open file, or a lock); one whose branch has no commit of its own; one whose branch is only
pushed; a dirty one (an untracked sandbox placeholder aside); and every one where the tool cannot
see the machine's processes. `land`'s record of a landed branch is read. The tool removes nothing; a
directory outside any repository exits 2.

The suite runs in sandboxes too, which hide processes, so it sets WORKTREE_REMOVABLE_VIEW=whole.
The tests of the detection itself call it in-process."""
import contextlib
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_worktree-removable"
LAND = HERE.parent / "private_dot_local" / "bin" / "executable_land"
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           WORKTREE_REMOVABLE_VIEW="whole")


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=ENV).stdout.strip()


def commit(where: Path, name: str) -> None:
    (where / name).write_text(name + "\n")
    git("add", name, cwd=where)
    git("commit", "-q", "-m", name, cwd=where)


def lister(*repos: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *map(str, repos)], capture_output=True,
                          text=True, env={**ENV, **env}, stdin=subprocess.DEVNULL)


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


def entry(r: subprocess.CompletedProcess, kind: str, name: str) -> str:
    hits = [l for l in lines(r) if l.startswith(kind) and f"/worktrees/{name}  " in l]
    assert len(hits) == 1, r.stdout
    return hits[0]


def test_a_landed_clean_worktree_is_listed_with_its_removal_command(repo: Path) -> None:
    wt = add(repo, "landed")
    commit(wt, "a")
    git("merge", "-q", "--ff-only", "landed", cwd=repo)
    r = lister(repo)
    assert r.returncode == 0, r.stderr
    assert "landed: in main" in entry(r, "removable", "landed")
    out = lines(r)
    assert out[out.index(entry(r, "removable", "landed")) + 1] == "wt remove --no-hooks --foreground landed"


def test_the_commands_are_marked_as_the_users_to_run_in_their_terminal(repo: Path) -> None:
    wt = add(repo, "landed2")
    commit(wt, "a2")
    git("merge", "-q", "--ff-only", "landed2", cwd=repo)
    head = lines(lister(repo))[0]
    assert "for the user's terminal" in head and "a session does not run them" in head, head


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


def test_a_detached_landed_worktree_gets_the_git_removal(repo: Path) -> None:
    path = add(repo, "detached", "--detach")
    r = lister(repo)
    out = lines(r)
    assert out[out.index(entry(r, "removable", "detached")) + 1] == f"git worktree remove {path}"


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
    assert "its work is not on main" in entry(lister(repo), "kept", "merged")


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


def land(repo: Path, wt: Path, command: str) -> None:
    env = {**ENV, "LAND_LEAK_CMD": "true", "LAND_SLOT_CMD": "true", "LAND_SLOT_WAIT_MIN": "0"}
    subprocess.run([sys.executable, str(LAND), command], cwd=wt, env=env, check=True,
                   capture_output=True, text=True, stdin=subprocess.DEVNULL)


def landed_by_land_with_no_reflog(repo: Path, name: str) -> Path:
    git("config", "land.gate", "true", cwd=repo)
    wt = add(repo, name)
    commit(wt, "own-" + name)
    land(repo, wt, "check")
    land(repo, wt, "merge")
    git("reflog", "expire", "--expire=all", "--all", cwd=repo)
    return wt


def test_a_branch_that_land_recorded_is_listed_without_a_reflog(repo: Path) -> None:
    landed_by_land_with_no_reflog(repo, "recorded")
    assert "landed: in main" in entry(lister(repo), "removable", "recorded")
    (repo / ".git" / "land" / "landed").unlink()
    assert "no commit of its own" in entry(lister(repo), "kept", "recorded")


def test_an_old_record_does_not_speak_for_a_new_branch_of_the_same_name(repo: Path) -> None:
    wt = landed_by_land_with_no_reflog(repo, "again")
    record = repo / ".git" / "land" / "landed"
    sha, _, branch = record.read_text().split(" ", 2)
    record.write_text(f"{sha} 1000000 {branch}")  # landed long before the branch below was made
    git("worktree", "remove", str(wt), cwd=repo)
    git("branch", "-q", "-D", "again", cwd=repo)
    add(repo, "again")
    assert "no commit of its own" in entry(lister(repo), "kept", "again")


def test_a_live_process_keeps_a_fresh_worktree(repo: Path) -> None:
    wt = add(repo, "building")
    with process_in(wt) as p:
        got = entry(lister(repo), "kept", "building")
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
    assert not [l for l in lines(r) if l.startswith(("removable", "wt remove", "git worktree remove"))], r.stdout
    assert "run `worktree-removable` in your own terminal" in r.stdout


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
    assert mod.parse_lsof(text) == [(12, "zsh", "cwd", "/a/b"), (13, "vim", "4", "/a/c/.x.swp")]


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
    assert lines(r)[0].startswith(f"{repo}:"), r.stdout
    entry(r, "removable", "inside")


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

    land = load(HERE.parent / "private_dot_local" / "bin" / "executable_land", "land_names")
    assert load(TOOL, "worktree_removable_names").PLACEHOLDER_NAMES == land.PLACEHOLDER_NAMES
