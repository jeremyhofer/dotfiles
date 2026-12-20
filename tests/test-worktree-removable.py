#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for worktree-removable, which lists the linked worktrees that may be removed.

Real git, against a bare origin in a scratch directory. Held: a clean worktree whose branch landed
in main, one whose branch is on origin, one whose commit is on origin under another branch name (at its
HEAD or past it), one cherry-picked into main and a detached one at a landed
commit are listed with their removal commands; a dirty one and an unpushed one (even while origin holds unrelated branches) are kept with the
reason; an untracked sandbox placeholder does not make a tree dirty, any other untracked file does;
a locked one is kept; the tool removes nothing; a directory outside any repository exits 2."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_worktree-removable"
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=ENV).stdout.strip()


def commit(where: Path, name: str) -> None:
    (where / name).write_text(name + "\n")
    git("add", name, cwd=where)
    git("commit", "-q", "-m", name, cwd=where)


def lister(*repos: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *map(str, repos)], capture_output=True,
                          text=True, env=ENV, stdin=subprocess.DEVNULL)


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


def test_a_clean_worktree_whose_branch_is_on_origin_is_listed(repo: Path) -> None:
    wt = add(repo, "pushed")
    commit(wt, "b")
    git("push", "-q", "origin", "pushed", cwd=wt)
    assert entry(lister(repo), "removable", "pushed").endswith("on origin")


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
    assert "its work is on neither main nor origin" in entry(lister(repo), "kept", "unpushed")


def test_a_commit_pushed_under_another_name_is_listed(repo: Path) -> None:
    wt = add(repo, "renamed")
    commit(wt, "g")
    git("push", "-q", "origin", "HEAD:refs/heads/other-name", cwd=wt)
    got = entry(lister(repo), "removable", "renamed")
    assert got.endswith("on origin as other-name"), got


def test_a_commit_under_another_name_which_is_past_it_is_listed(repo: Path) -> None:
    wt = add(repo, "behind")
    commit(wt, "h")
    other = add(repo, "further", "--detach")
    git("reset", "-q", "--hard", "behind", cwd=other)
    commit(other, "i")
    git("push", "-q", "origin", "HEAD:refs/heads/later-name", cwd=other)
    got = entry(lister(repo), "removable", "behind")
    assert got.endswith("on origin in later-name, which is past it"), got


def test_an_equal_tip_is_preferred_to_one_past_it(repo: Path) -> None:
    wt = add(repo, "pick")
    commit(wt, "j")
    git("push", "-q", "origin", "HEAD:refs/heads/a-equal", cwd=wt)
    git("push", "-q", "origin", "HEAD:refs/heads/b-equal", cwd=wt)
    commit(wt, "k")
    git("push", "-q", "origin", "HEAD:refs/heads/00-past", cwd=wt)
    git("reset", "-q", "--hard", "HEAD~1", cwd=wt)
    got = entry(lister(repo), "removable", "pick")
    assert got.endswith("on origin as a-equal"), got


def test_a_commit_on_no_origin_branch_is_kept_among_unrelated_ones(repo: Path) -> None:
    wt = add(repo, "lonely")
    commit(wt, "l")
    side = add(repo, "side")
    commit(side, "m")
    git("push", "-q", "origin", "side", cwd=side)
    git("push", "-q", "origin", "side:refs/heads/side-two", cwd=side)
    assert "its work is on neither main nor origin" in entry(lister(repo), "kept", "lonely")


def test_a_worktree_with_commits_past_origin_is_kept(repo: Path) -> None:
    wt = add(repo, "ahead")
    commit(wt, "e")
    git("push", "-q", "origin", "ahead", cwd=wt)
    commit(wt, "f")
    entry(lister(repo), "kept", "ahead")


def test_a_dirty_worktree_is_kept_with_its_paths(repo: Path) -> None:
    wt = add(repo, "dirty")
    (wt / ".gitignore").write_text("changed\n")
    (wt / "notes.txt").write_text("work\n")
    kept = entry(lister(repo), "kept", "dirty")
    assert "not clean: .gitignore, notes.txt" in kept


def test_a_sandbox_placeholder_does_not_make_a_tree_dirty(repo: Path) -> None:
    wt = add(repo, "masked")
    p = wt / ".mcp.json"
    p.write_text("")
    p.chmod(0o444)
    assert "landed: in main" in entry(lister(repo), "removable", "masked")


def test_the_editor_folders_a_sandbox_masks_are_placeholders_too(repo: Path) -> None:
    """A sandbox masks .idea and .vscode as well: empty and unwritable they pass."""
    wt = add(repo, "editors")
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
    wt = add(repo, "allmasked")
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
    add(repo, "held")
    git("worktree", "lock", str(repo / ".claude" / "worktrees" / "held"), cwd=repo)
    assert entry(lister(repo), "kept", "held").endswith("locked")


def test_it_removes_nothing(repo: Path) -> None:
    add(repo, "stays")
    before = git("worktree", "list", "--porcelain", cwd=repo)
    branches = git("branch", "--list", cwd=repo)
    lister(repo)
    assert git("worktree", "list", "--porcelain", cwd=repo) == before
    assert git("branch", "--list", cwd=repo) == branches


def test_run_from_inside_a_worktree_it_reports_the_main_checkout(repo: Path) -> None:
    wt = add(repo, "inside")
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
