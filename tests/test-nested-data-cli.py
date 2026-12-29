#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `apply-suites.py nested-data [ROOT]`, the command line of the nested-data guard that
`pre` runs, which dotfiles-apply runs on each machine before an apply.

Held: nested data that an apply reads (below a plain folder, below `node_modules` at any depth, or in
`.chezmoidata`, `.chezmoiexternals`, `.chezmoiscripts` or `.chezmoitemplates`) is printed and the exit
is 1, whether it differs from the root's file at the same relative path, matches it byte for byte, or
the root lacks it: a twin of the root's data still changes an apply's result (measured on chezmoi 2.74.2). A `.chezmoidata/` folder counts at every
depth below it. Under `node_modules` only `.chezmoidata*` names count, nothing else. Data below any other
dot folder (`.claude/worktrees/`, `.worktrees/`, `.github/`, an unknown `.chezmoi<name>/`) is skipped,
since an apply never enters one (measured on chezmoi 2.74.2). A `.chezmoiroot` moves the root the walk
starts from, even to a dot folder. A `.chezmoidata` that is a symlink to a folder is followed and listed on one
line, which names the link and no path through it. A dangling link, a mode-000 file or a mode-000 folder in or
below a data folder or any plain folder exits 2 (chezmoi fails there). No output holds a step or a command, whatever the finding:
stdout holds one line for each finding and each link that reaches one, names quoted and escaped, and stderr holds
one fixed text for the session that works out the step. Shapes that once got a step that lost content, and random
setups, are run. A same-bytes line says what an apply does with that kind of file (read, ignored, or fails), and says when `.chezmoiignore` naming the folder changes that,
checked against `chezmoi cat`; a `.chezmoidata.<format>` that is a folder is a finding. Exit 1 when a finding
is printed, also beside something unread; 2 when none is printed and something was not read; else 0. The known
exceptions, a finding that is not printed or a 0 where chezmoi fails, are in the docstring of `nested_data` in
apply-suites.py, and are not held here. Each unread thing has one stderr line, which names it. The cases with
something unread run twice, once with the answers `pathlib` gives before Python 3.14. APPLY_SUITES_UNDER_TEST=<file>
tests a copy instead of this source tree's (how the old tool is shown to fail)."""
import collections
import errno
import importlib.util
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = Path(os.environ.get("APPLY_SUITES_UNDER_TEST") or HERE / "apply-suites.py")


NOTE = ("Paths are relative to the source root. Chezmoi reads data by name in folders below the root. A finding is"
        " such a file or folder, or a link that may lead to one. Nothing was changed. This check prints no command: a"
        " session works out the step. First it checks four things. Is there a Git repository around or inside the data,"
        " with or without a .git entry? Is the data in a worktree or a clone? Does a link lead into its folder or out"
        " of it? Does that folder hold files that exist nowhere else? Until each of these is answered, it moves the"
        " data aside and does not delete it.")


STEP = re.compile(r"\b(?:unlink|rm|rmdir|mv|cp|remove|move|delete|leave)\b|git worktree |`git ", re.IGNORECASE)


def no_command(text: str) -> None:
    """No part of `text` outside the one fixed text holds a step: neither a shell command nor words for one."""
    rest = text.replace(NOTE, "")
    assert not STEP.findall(rest), rest


def bare(text: str) -> str:
    """`text` with the quotes around each plain name taken off, for an assertion about something else."""
    return re.sub(r"(?<![^\s(])'([^'\n]*)'", r"\1", text)


def refused(root: Path, *starts: str) -> list:
    """The finding lines of a run with a link in it: exit 1, a line that begins with each of `starts` and no other
    on stdout, and the fixed text on stderr."""
    r = nested(root)
    assert r.returncode == 1, (r.stdout, r.stderr)
    no_command(r.stdout + r.stderr)
    assert NOTE in r.stderr.splitlines(), r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == len(starts) and all(any(ln.startswith(s) for ln in lines) for s in starts), r.stdout
    return lines


UNLESS = " unless .chezmoiignore names a plain folder above it"
READ = "of a kind an apply reads" + UNLESS
DEADLINE = 20  # seconds: a run that needs longer is a hang, and fails the test instead of stalling it


def nested_raw(root: Path, **env: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([sys.executable, str(TOOL), "nested-data", str(root)], env={**os.environ, **env},
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=DEADLINE)
    except subprocess.TimeoutExpired:
        pytest.fail(f"nested-data did not finish in {DEADLINE} s (it opened a file that blocks?)")


def nested(root: Path) -> subprocess.CompletedProcess:
    r = nested_raw(root)
    r.stdout, r.stderr = bare(r.stdout), bare(r.stderr)
    return r


@pytest.fixture
def src(tmp_path: Path) -> Path:
    (tmp_path / ".chezmoidata").mkdir()
    (tmp_path / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    (tmp_path / ".chezmoidata.toml").write_text("x = 1\n")
    return tmp_path


def worktree(src: Path, name: str) -> Path:
    wt = src / ".claude" / "worktrees" / name
    (wt / ".chezmoidata").mkdir(parents=True)
    return wt


def plain(src: Path, name: str) -> Path:
    d = src / "nested" / name
    (d / ".chezmoidata").mkdir(parents=True)
    return d


SYSTEM_PYTHON = "/usr/bin/python3"


@pytest.mark.skipif(not os.access(SYSTEM_PYTHON, os.X_OK), reason="no " + SYSTEM_PYTHON)
def test_the_systems_own_python_gives_the_same_result(src: Path) -> None:
    """The page that leads a machine through an update starts this command with the python3 on PATH. On a Mac
    that is Python 3.9, and every other case here runs under the suite's own, newer one."""
    def with_system() -> tuple:
        r = subprocess.run([SYSTEM_PYTHON, "-I", str(TOOL), "nested-data", str(src)], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=DEADLINE)
        return r.returncode, r.stdout, r.stderr

    def with_this() -> tuple:
        r = nested_raw(src)
        return r.returncode, r.stdout, r.stderr

    assert with_system() == with_this() and with_system()[:2] == (0, ""), with_system()
    wt = plain(src, "old")
    (wt / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    (src / "nested" / "link").symlink_to(wt)
    assert with_system() == with_this(), with_system()
    assert with_system()[0] == 1 and "nested/old/.chezmoidata/grants.yaml" in with_system()[1]


def test_a_differing_nested_file_is_printed_and_exits_1(src: Path) -> None:
    wt = plain(src, "old")
    (wt / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        "nested/old/.chezmoidata/grants.yaml"
        " (differs from the checkout's .chezmoidata/grants.yaml)"]


def test_a_file_the_root_lacks_is_printed(src: Path) -> None:
    wt = plain(src, "new")
    (wt / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        "nested/new/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


def test_a_byte_identical_nested_file_is_refused(src: Path) -> None:
    wt = plain(src, "same")
    (wt / ".chezmoidata" / "grants.yaml").write_bytes((src / ".chezmoidata" / "grants.yaml").read_bytes())
    (wt / ".chezmoidata.toml").write_bytes((src / ".chezmoidata.toml").read_bytes())
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        "nested/same/.chezmoidata.toml (same bytes as the checkout's .chezmoidata.toml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)",
        "nested/same/.chezmoidata/grants.yaml"
        " (same bytes as the checkout's .chezmoidata/grants.yaml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)"]


def test_no_nested_data_passes(src: Path) -> None:
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


# --- what an apply reads: a dot folder is walked only when its name starts with `.chezmoi` ----------

@pytest.mark.parametrize("folder", [".claude/worktrees/x", ".worktrees/x", ".github/x"])
def test_a_differing_yaml_under_a_dot_folder_is_skipped(src: Path, folder: str) -> None:
    (src / folder).mkdir(parents=True)
    (src / folder / ".chezmoidata.yaml").write_text("grants: [z]\n")
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


def test_a_differing_data_directory_file_under_a_dot_folder_is_skipped(src: Path) -> None:
    wt = worktree(src, "old")
    (wt / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


def test_a_differing_yaml_in_a_plain_folder_is_still_refused(src: Path) -> None:
    (src / "sub").mkdir()
    (src / "sub" / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == ["sub/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


def test_a_differing_data_directory_file_in_a_plain_folder_is_still_refused(src: Path) -> None:
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "a.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == ["sub/.chezmoidata/a.yaml (the checkout has no .chezmoidata/a.yaml)"]


def test_a_dot_folder_named_chezmoi_something_is_still_walked(src: Path) -> None:
    (src / ".chezmoiscripts" / "x").mkdir(parents=True)
    (src / ".chezmoiscripts" / "x" / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        ".chezmoiscripts/x/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


# --- node_modules: every depth, `.chezmoidata*` names only (an apply reads these; measured, v2.74.2) ---

@pytest.mark.parametrize("rel,text,why", [
    ("node_modules/n/.chezmoidata.yaml", "y: 2\n", "the checkout has no .chezmoidata.yaml"),
    ("node_modules/a/node_modules/b/.chezmoidata.toml", "y = 2\n", "differs from the checkout's .chezmoidata.toml"),
    ("node_modules/n/.chezmoidata/grants.yaml", "grants: [z]\n", "differs from the checkout's .chezmoidata/grants.yaml"),
    ("node_modules/.chezmoidata.toml", "x = 2\n", "differs from the checkout's .chezmoidata.toml"),
])
def test_a_differing_data_file_under_node_modules_is_refused(src: Path, rel: str, text: str, why: str) -> None:
    (src / rel).parent.mkdir(parents=True)
    (src / rel).write_text(text)
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [f"{rel} ({why})"]


def test_a_byte_identical_data_file_under_node_modules_is_refused(src: Path) -> None:
    d = src / "node_modules" / "n"
    (d / ".chezmoidata").mkdir(parents=True)
    (d / ".chezmoidata" / "grants.yaml").write_bytes((src / ".chezmoidata" / "grants.yaml").read_bytes())
    (d / ".chezmoidata.toml").write_bytes((src / ".chezmoidata.toml").read_bytes())
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        "node_modules/n/.chezmoidata.toml (same bytes as the checkout's .chezmoidata.toml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)",
        "node_modules/n/.chezmoidata/grants.yaml"
        " (same bytes as the checkout's .chezmoidata/grants.yaml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)"]


def test_node_modules_is_read_for_data_names_only(src: Path) -> None:
    """Nothing else under node_modules counts: another yaml, a non-data name, a hidden folder."""
    n = src / "node_modules" / "n"
    (n / "sub").mkdir(parents=True)
    (n / "package.json").write_text("{}")
    (n / "other.yaml").write_text("y: 2\n")
    (n / "chezmoidata.yaml").write_text("y: 2\n")
    (n / "sub" / "grants.yaml").write_text("y: 2\n")
    (n / ".hid").mkdir()
    (n / ".hid" / ".chezmoidata.yaml").write_text("y: 2\n")
    (src / "node_modules" / ".cache" / "q").mkdir(parents=True)
    (src / "node_modules" / ".cache" / "q" / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


# --- a `.chezmoidata/` folder is read at every depth ---

@pytest.mark.parametrize("rel", [
    "sub/.chezmoidata/deep/a.yaml",
    "sub/.chezmoidata/deep/er/still/a.toml",
    "a/b/.chezmoidata/c/d.json",
    "node_modules/n/.chezmoidata/deep/a.yaml",
])
def test_a_differing_file_below_the_first_level_of_a_data_folder_is_refused(src: Path, rel: str) -> None:
    (src / rel).parent.mkdir(parents=True)
    (src / rel).write_text("y: 2\n")
    twin = rel[rel.index(".chezmoidata"):]
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [f"{rel} (the checkout has no {twin})"]


def test_a_deep_data_file_is_named_with_its_roots_file_at_the_same_relative_path(src: Path) -> None:
    (src / ".chezmoidata" / "deep").mkdir()
    (src / ".chezmoidata" / "deep" / "a.yaml").write_text("y: 1\n")
    same = src / "sub" / ".chezmoidata" / "deep"
    same.mkdir(parents=True)
    (same / "a.yaml").write_text("y: 1\n")
    r = nested(src)
    assert r.returncode == 1 and r.stdout.splitlines() == [
        "sub/.chezmoidata/deep/a.yaml (same bytes as the checkout's .chezmoidata/deep/a.yaml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)"]
    (same / "a.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1 and r.stdout.splitlines() == [
        "sub/.chezmoidata/deep/a.yaml (differs from the checkout's .chezmoidata/deep/a.yaml)"]


def test_the_roots_own_deep_data_file_is_not_a_finding(src: Path) -> None:
    (src / ".chezmoidata" / "deep").mkdir()
    (src / ".chezmoidata" / "deep" / "a.yaml").write_text("y: 1\n")
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


# --- a top-level plain folder and the one below it: an apply reads data in both (measured, v2.74.2) ---

@pytest.mark.parametrize("rel", [
    "ci-x/.chezmoidata.yaml",
    "ci-x/sub/.chezmoidata.yaml",
    "ci-x/.chezmoidata/f.yaml",
    "ci-x/sub/.chezmoidata/f.yaml",
])
def test_data_in_a_top_level_plain_folder_and_the_one_below_it_is_refused(src: Path, rel: str) -> None:
    (src / rel).parent.mkdir(parents=True)
    (src / rel).write_text("y: 2\n")
    twin = rel[rel.index(".chezmoidata"):]
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [f"{rel} (the checkout has no {twin})"]


# --- a `.chezmoi<unknown>` folder is skipped: an apply never enters it (cat reads no data from it) ---

@pytest.mark.parametrize("folder", [".chezmoifoo", "sub/.chezmoibar", ".chezmoidata.d", ".chezmoiignore.d"])
def test_data_below_an_unknown_chezmoi_dot_folder_is_skipped(src: Path, folder: str) -> None:
    (src / folder / "x").mkdir(parents=True)
    (src / folder / ".chezmoidata.yaml").write_text("y: 2\n")
    (src / folder / "x" / ".chezmoidata.yaml").write_text("y: 2\n")
    (src / folder / ".chezmoidata").mkdir()
    (src / folder / ".chezmoidata" / "a.yaml").write_text("y: 2\n")
    r = nested(src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@pytest.mark.parametrize("folder", [".chezmoiexternals", ".chezmoiscripts", ".chezmoitemplates"])
def test_the_chezmoi_folders_an_apply_reads_are_still_walked(src: Path, folder: str) -> None:
    (src / folder).mkdir()
    (src / folder / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [f"{folder}/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


# --- .chezmoiroot: the walk starts from the folder it names, a dot folder too ---

def rooted(tmp_path: Path, name: str) -> Path:
    (tmp_path / ".chezmoiroot").write_text(name + "\n")
    home = tmp_path / name
    (home / ".chezmoidata").mkdir(parents=True)
    (home / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    return home


@pytest.mark.parametrize("name", [".home", "home", "a/.b"])
def test_a_chezmoiroot_moves_the_walk_to_its_target(tmp_path: Path, name: str) -> None:
    home = rooted(tmp_path, name)
    (home / "sub").mkdir()
    (home / "sub" / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(tmp_path)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == ["sub/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


def test_with_a_chezmoiroot_data_outside_its_target_is_not_read(tmp_path: Path) -> None:
    rooted(tmp_path, ".home")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / ".chezmoidata.yaml").write_text("y: 2\n")
    r = nested(tmp_path)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


def test_with_a_chezmoiroot_the_roots_own_data_is_the_comparison(tmp_path: Path) -> None:
    home = rooted(tmp_path, ".home")
    (home / "sub" / ".chezmoidata").mkdir(parents=True)
    (home / "sub" / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    r = nested(tmp_path)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        "sub/.chezmoidata/grants.yaml (same bytes as the checkout's .chezmoidata/grants.yaml, of a kind an apply reads unless .chezmoiignore names a plain folder above it)"]


@pytest.mark.parametrize("text", [".missing", "../outside", "/etc"])
def test_a_chezmoiroot_that_names_no_folder_inside_the_tree_exits_2(tmp_path: Path, text: str) -> None:
    (tmp_path / ".chezmoiroot").write_text(text + "\n")
    r = nested(tmp_path)
    assert r.returncode == 2 and r.stdout == ""
    assert ".chezmoiroot" in r.stderr


def test_a_root_that_is_not_a_directory_exits_2(tmp_path: Path) -> None:
    r = nested(tmp_path / "missing")
    assert r.returncode == 2
    assert r.stdout == ""


# --- a symlinked `.chezmoidata` folder is read by an apply (measured, v2.74.2, `chezmoi cat`) ---

def linked(src: Path, where: str = "sub", files: dict = None) -> Path:
    """`<where>/.chezmoidata` as a symlink to a folder `store/<where>` in the same tree."""
    target = src / "store" / where
    target.mkdir(parents=True)
    for name, text in (files or {"x.yaml": "who: linked\n"}).items():
        (target / name).write_text(text)
    (src / where).mkdir(parents=True, exist_ok=True)
    (src / where / ".chezmoidata").symlink_to(target)
    return target


def test_a_symlinked_data_folder_is_followed_and_listed_as_a_link(src: Path) -> None:
    target = linked(src)
    assert refused(src, "sub/.chezmoidata -> ") == [
        f"sub/.chezmoidata -> {target.resolve()} (a link to a folder)"
        " holds: x.yaml (the checkout has no .chezmoidata/x.yaml)"]


def test_every_file_below_a_symlinked_data_folder_is_on_the_links_one_line(src: Path) -> None:
    target = linked(src)
    (target / "deep").mkdir()
    (target / "deep" / "y.yaml").write_text("who: deep\n")
    assert refused(src, "sub/.chezmoidata -> ") == [
        f"sub/.chezmoidata -> {target.resolve()} (a link to a folder)"
        " holds: x.yaml (the checkout has no .chezmoidata/x.yaml);"
        " deep/y.yaml (the checkout has no .chezmoidata/deep/y.yaml)"]


def test_a_symlinked_data_folder_with_the_roots_file_name_is_compared(src: Path) -> None:
    linked(src, files={"grants.yaml": "grants: [z]\n"})
    r = nested(src)
    assert "holds: grants.yaml (differs from the checkout's .chezmoidata/grants.yaml)" in r.stdout


def test_a_symlink_to_a_folder_that_leads_back_up_terminates(src: Path) -> None:
    target = linked(src)
    (target / "back").symlink_to(src, target_is_directory=True)
    refused(src, "sub/.chezmoidata -> ", "store/sub/back -> ")


def test_a_second_link_to_a_followed_folder_is_listed_too(src: Path) -> None:
    target = linked(src)
    (src / "sub2").mkdir()
    (src / "sub2" / ".chezmoidata").symlink_to(target, target_is_directory=True)
    lines = refused(src, "sub/.chezmoidata -> ", "sub2/.chezmoidata -> ")
    assert all("holds: x.yaml (" in ln for ln in lines)


def test_a_symlinked_data_folder_with_no_target_exits_2(src: Path) -> None:
    (src / "sub").mkdir()
    (src / "sub" / ".chezmoidata").symlink_to(src / "store" / "missing", target_is_directory=True)
    r = nested(src)
    assert r.returncode == 2 and r.stdout == ""
    assert "sub/.chezmoidata" in r.stderr


def test_a_symlinked_data_folder_that_loops_on_itself_exits_2(src: Path) -> None:
    (src / "sub").mkdir()
    (src / "sub" / ".chezmoidata").symlink_to(src / "sub" / ".chezmoidata", target_is_directory=True)
    r = nested(src)
    assert r.returncode == 2 and r.stdout == ""


def test_a_symlinked_subfolder_in_a_real_data_folder_is_not_read(src: Path) -> None:
    (src / "store").mkdir()
    (src / "store" / "y.yaml").write_text("who: inner\n")
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "lnk").symlink_to(src / "store", target_is_directory=True)
    assert nested(src).returncode == 0


def test_a_plain_symlinked_folder_holding_data_is_named_beside_the_data(src: Path) -> None:
    (src / "holder").mkdir()
    (src / "holder" / ".chezmoidata.yaml").write_text("who: plainlink\n")
    (src / "sub2").symlink_to(src / "holder", target_is_directory=True)
    refused(src, "holder/.chezmoidata.yaml (", "sub2 -> ")


# --- a file that is a link, a file chezmoi cannot read, and a dot folder inside a data folder ---

def test_a_file_link_inside_a_data_folder_is_listed_as_a_link(src: Path) -> None:
    (src / "store").mkdir()
    (src / "store" / "a.yaml").write_text("who: x\n")
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "a.yaml").symlink_to(src / "store" / "a.yaml")
    assert refused(src, "sub/.chezmoidata/a.yaml -> ") == [
        f"sub/.chezmoidata/a.yaml -> {(src / 'store' / 'a.yaml').resolve()} (a link to a file:"
        " the checkout has no .chezmoidata/a.yaml)"]


@pytest.mark.parametrize("where", ["real", "linked"])
def test_a_dangling_link_inside_a_data_folder_is_unread_with_no_root_copy(src: Path, where: str) -> None:
    d = src / "sub" / ".chezmoidata"
    if where == "linked":
        t = src / "store"
        t.mkdir()
        d.parent.mkdir()
        d.symlink_to(t, target_is_directory=True)
        d = t
    else:
        d.mkdir(parents=True)
    (d / "gone.yaml").symlink_to(src / "nowhere.yaml")
    r = nested(src)
    assert "cannot read the source tree" in r.stderr, r.stderr
    if where == "linked":  # the link into the tree is a finding of its own
        assert r.returncode == 1, (r.returncode, r.stdout)
        assert r.stdout.startswith("sub/.chezmoidata -> ") and "holds: no file that was read" in r.stdout, r.stdout
    else:
        assert (r.returncode, r.stdout) == (2, ""), r.stdout


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_a_file_chezmoi_cannot_read_exits_2_with_no_root_copy(src: Path) -> None:
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    f = src / "sub" / ".chezmoidata" / "new.yaml"
    f.write_text("y: 2\n")
    f.chmod(0)
    r = nested(src)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)


@pytest.mark.parametrize("where", ["real", "linked"])
def test_a_dot_folder_inside_a_data_folder_is_walked_alike_real_or_linked(src: Path, where: str) -> None:
    d = src / "sub" / ".chezmoidata"
    if where == "linked":
        t = src / "store"
        t.mkdir()
        d.parent.mkdir()
        d.symlink_to(t, target_is_directory=True)
        d = t
    (d / ".hid").mkdir(parents=True, exist_ok=True)
    (d / ".hid" / "a.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert ".hid/a.yaml (the checkout has no .chezmoidata/.hid/a.yaml)" in r.stdout


# --- each symlink fact, against the real chezmoi (measured on v2.74.2 with `chezmoi cat`) ---------
# A test here runs chezmoi in a fixture of its own (source, destination, config, cache and state all
# under tmp_path) and the guard on the same tree, and asserts both, so it fails when chezmoi's reading
# changes and when the guard's answer does.

CHEZMOI = shutil.which("chezmoi")
needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")


class Rig:
    def __init__(self, root: Path):
        self.root = root
        self.src = root / "source"
        self.store = root / "store"
        self.src.mkdir()
        self.store.mkdir()
        (self.src / ".chezmoidata.yaml").write_text("who: root\n")
        (self.src / "dot_probe.tmpl").write_text('{{ .who }}{{ if hasKey . "extra" }}+{{ .extra }}{{ end }}')
        (root / "home").mkdir()
        (root / "c.toml").write_text("")

    def cat(self) -> tuple:
        return self.cat_full()[:2]

    def template(self) -> tuple:
        """(exit status, stdout) of `chezmoi execute-template` of the probe's own text."""
        return self.cat_full(command=("execute-template", (self.src / "dot_probe.tmpl").read_text()))[:2]

    def cat_full(self, timeout: int = 60, command: tuple = ()) -> tuple:
        """(exit status, stdout, stderr); the status is None when chezmoi did not finish in `timeout` s."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("CHEZMOI")}
        env.update(HOME=str(self.root / "home"), XDG_CONFIG_HOME=str(self.root / "xc"),
                   XDG_DATA_HOME=str(self.root / "xd"), XDG_CACHE_HOME=str(self.root / "xk"),
                   XDG_STATE_HOME=str(self.root / "xs"))
        try:
            r = subprocess.run(
                [CHEZMOI, "--config", str(self.root / "c.toml"), "--source", str(self.src), "--destination",
                 str(self.root / "home"), "--persistent-state", str(self.root / "s.db"), "--cache",
                 str(self.root / "cache"), "--no-tty", *(command or ("cat", str(self.root / "home" / ".probe")))],
                env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return None, "", "timeout"
        return r.returncode, r.stdout, r.stderr

    def data(self, rel: str, text: str = "extra: x\n") -> Path:
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p


@pytest.fixture
def crig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


@needs_chezmoi
def test_chezmoi_a_data_folder_linked_to_a_folder_is_read_and_the_guard_lists_the_link(crig: Rig) -> None:
    crig.data("t/a.yaml")
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata").symlink_to(crig.store / "t", target_is_directory=True)
    assert crig.cat() == (0, "root+x")
    r = nested(crig.src)
    assert r.returncode == 1 and r.stdout.startswith("sub/.chezmoidata -> "), r.stdout


@needs_chezmoi
def test_chezmoi_a_linked_subfolder_inside_a_real_data_folder_is_not_read(crig: Rig) -> None:
    crig.data("t/a.yaml")
    (crig.src / "sub" / ".chezmoidata").mkdir(parents=True)
    (crig.src / "sub" / ".chezmoidata" / "lnk").symlink_to(crig.store / "t", target_is_directory=True)
    assert crig.cat() == (0, "root")
    assert nested(crig.src).returncode == 0


@needs_chezmoi
def test_chezmoi_a_plain_linked_folder_holding_data_is_not_read(crig: Rig) -> None:
    crig.data("t/.chezmoidata.yaml")
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / "lnk").symlink_to(crig.store / "t", target_is_directory=True)
    assert crig.cat() == (0, "root")
    assert nested(crig.src).returncode == 0


@needs_chezmoi
def test_chezmoi_a_file_linked_inside_a_data_folder_is_read(crig: Rig) -> None:
    a = crig.data("a.yaml")
    (crig.src / "sub" / ".chezmoidata").mkdir(parents=True)
    (crig.src / "sub" / ".chezmoidata" / "a.yaml").symlink_to(a)
    assert crig.cat() == (0, "root+x")
    r = nested(crig.src)
    assert r.returncode == 1 and r.stdout.startswith("sub/.chezmoidata/a.yaml -> "), r.stdout


@needs_chezmoi
def test_chezmoi_a_data_folder_name_linked_to_a_file_is_not_read(crig: Rig) -> None:
    a = crig.data("a.yaml")
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata").symlink_to(a)
    assert crig.cat() == (0, "root")
    r = nested(crig.src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@needs_chezmoi
def test_chezmoi_a_data_file_name_linked_to_a_file_is_read_and_the_guard_follows_it(crig: Rig) -> None:
    a = crig.data("a.yaml")
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata.yaml").symlink_to(a)
    assert crig.cat() == (0, "root+x")
    r = nested(crig.src)
    assert r.returncode == 1 and r.stdout.startswith("sub/.chezmoidata.yaml -> "), r.stdout


@needs_chezmoi
@pytest.mark.parametrize("kind", ["dangling", "loop"])
def test_chezmoi_a_dangling_or_looping_data_folder_link_fails_and_the_guard_exits_2(crig: Rig, kind: str) -> None:
    (crig.src / "sub").mkdir()
    link = crig.src / "sub" / ".chezmoidata"
    link.symlink_to(crig.store / "gone" if kind == "dangling" else link, target_is_directory=True)
    assert crig.cat()[0] != 0
    assert nested(crig.src).returncode == 2


@needs_chezmoi
def test_chezmoi_a_dangling_file_link_inside_a_data_folder_fails_and_the_guard_exits_2(crig: Rig) -> None:
    (crig.src / "sub" / ".chezmoidata").mkdir(parents=True)
    (crig.src / "sub" / ".chezmoidata" / "a.yaml").symlink_to(crig.store / "gone.yaml")
    assert crig.cat()[0] != 0
    assert nested(crig.src).returncode == 2


@needs_chezmoi
def test_chezmoi_a_plain_data_folder_below_the_root_is_read_and_the_guard_refuses_it(crig: Rig) -> None:
    """The base case every symlink form is measured against."""
    (crig.src / "sub" / ".chezmoidata").mkdir(parents=True)
    (crig.src / "sub" / ".chezmoidata" / "a.yaml").write_text("extra: x\n")
    assert crig.cat() == (0, "root+x")
    r = nested(crig.src)
    assert r.returncode == 1
    assert r.stdout.splitlines() == ["sub/.chezmoidata/a.yaml (the checkout has no .chezmoidata/a.yaml)"]


@needs_chezmoi
@pytest.mark.parametrize("where", ["real", "linked"])
def test_chezmoi_does_not_read_a_dot_folder_inside_a_data_folder_but_the_guard_walks_it(crig: Rig, where: str) -> None:
    d = crig.src / "sub" / ".chezmoidata"
    if where == "linked":
        crig.store.joinpath("t").mkdir()
        d.parent.mkdir()
        d.symlink_to(crig.store / "t", target_is_directory=True)
        d = crig.store / "t"
    (d / ".hid").mkdir(parents=True, exist_ok=True)
    (d / ".hid" / "a.yaml").write_text("extra: x\n")
    assert crig.cat() == (0, "root")
    assert nested(crig.src).returncode == 1


# --- a store outside the source tree --------------------------------------------------------------

@pytest.fixture
def out(tmp_path: Path) -> Path:
    """A source tree with root data, and a store beside it, both under tmp_path."""
    s = tmp_path / "source"
    (s / ".chezmoidata").mkdir(parents=True)
    (s / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    (tmp_path / "store").mkdir()
    return s


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
@pytest.mark.parametrize("folder", ["sub", "my sub"])
def test_an_unreadable_file_below_a_linked_folder_names_the_link_and_prints_no_command(out: Path, folder: str) -> None:
    f = out.parent / "store" / "real.yaml"
    f.write_text("who: real\n")
    (out / folder).mkdir()
    (out / folder / ".chezmoidata").symlink_to(f.parent, target_is_directory=True)
    f.chmod(0)
    try:
        r = nested(out)
    finally:
        f.chmod(0o644)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)
    assert " is a link to a folder, and real.yaml below it cannot be read" in r.stderr, r.stderr
    assert "/real.yaml" not in r.stderr, "the error joins the file's name to a path"
    assert f"{folder}/.chezmoidata/" not in r.stderr, "the error names a path through the link"
    assert f"{folder}/.chezmoidata -> " in r.stderr and "Permission denied" in r.stderr
    no_command(r.stderr)


def test_a_dangling_link_below_a_linked_folder_names_the_link_and_prints_no_command(out: Path) -> None:
    store = out.parent / "store"
    (store / "a.yaml").symlink_to(out.parent / "nowhere.yaml")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    r = nested(out)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)
    assert " is a link to a folder, and a.yaml below it cannot be read" in r.stderr, r.stderr
    assert "/a.yaml" not in r.stderr and "sub/.chezmoidata/" not in r.stderr, r.stderr
    assert "sub/.chezmoidata -> " in r.stderr
    no_command(r.stderr)


# --- an unreadable folder, below a real or a linked data folder or a plain folder ----------------

@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 folder")
@pytest.mark.parametrize("where", ["real", "linked", "plain"])
def test_an_unreadable_folder_exits_2_whether_real_linked_or_plain(out: Path, where: str) -> None:
    store = out.parent / "store"
    if where == "real":
        bad = out / "sub" / ".chezmoidata" / "deep"
    elif where == "linked":
        (out / "sub").mkdir()
        (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
        bad = store / "deep"
    else:
        bad = out / "sub" / "plain"
    bad.mkdir(parents=True)
    (bad / "a.yaml").write_text("x: 1\n")
    bad.chmod(0)
    try:
        r = nested(out)
    finally:
        bad.chmod(0o755)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout, r.stderr)
    assert "Permission denied" in r.stderr
    if where == "linked":
        assert " is a link to a folder, and deep below it cannot be read" in r.stderr, r.stderr
        assert "/deep" not in r.stderr and "sub/.chezmoidata/" not in r.stderr, r.stderr


# --- a `.chezmoidata.<format>` that is a folder, or a link to one: chezmoi fails on it -------------

def test_a_data_named_folder_is_a_finding(out: Path) -> None:
    (out / "sub" / ".chezmoidata.yaml").mkdir(parents=True)
    r = nested(out)
    assert (r.returncode, r.stdout.splitlines()) == (1, [
        f'sub/.chezmoidata.yaml (a folder named like a data file; chezmoi fails on it, "is a directory"{UNLESS})']), r.stderr


def test_a_link_to_a_folder_named_like_a_data_file_is_a_finding(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").symlink_to(out.parent / "store", target_is_directory=True)
    [line] = refused(out, "sub/.chezmoidata.yaml -> ")
    assert "a link to a folder named like a data file" in line


@pytest.mark.parametrize("name", [".chezmoidata.d", ".chezmoidata.txt", ".chezmoidata.yaml.bak",
                                  ".chezmoidata.foo.yaml", ".chezmoidata.foo.bar.json"])
def test_a_folder_with_a_name_chezmoi_does_not_read_as_data_is_not_a_finding(out: Path, name: str) -> None:
    (out / "sub" / name).mkdir(parents=True)
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


# --- the reason of a same-bytes line is true of the kind, against the real chezmoi ------------------
# Each kind: chezmoi cat with a differing file decides whether an apply reads it ("root+x"), ignores it
# ("root") or fails; the guard's line for the same-bytes copy of it must say the same.

KIND_NAMES = [
    "sub/.chezmoidata.yaml", "sub/.chezmoidata.json", "sub/.chezmoidata/a.yaml", "sub/.chezmoidata/deep/a.toml",
    "node_modules/pkg/.chezmoidata.yaml",
    "sub/.chezmoidata.txt", "sub/.chezmoidata.yaml.bak", "sub/.chezmoidata/.hidden.yaml",
    "sub/.chezmoidata.foo.yaml", "sub/.chezmoidata.foo.bar.yaml", "sub/.chezmoidata/a.foo.yaml",
    "sub/.chezmoidata/.hid/a.yaml", "sub/.chezmoidata/deep/.hid.yaml",
    ".chezmoitemplates/.chezmoidata.yaml", ".chezmoiscripts/.chezmoidata.yaml",
    ".chezmoiexternals/.chezmoidata.yaml", "sub/.chezmoitemplates/.chezmoidata.yaml",
    ".chezmoitemplates/.chezmoidata/a.yaml",
    "sub/.chezmoidata/README.md", "sub/.chezmoidata/a.txt",
    "sub/.chezmoidata/.chezmoifoo.yaml", "sub/.chezmoidata/.chezmoidata.yaml",
    "sub/.chezmoidata/deep/.chezmoifoo.yaml", "sub/.chezmoidata/.chezmoifoo/a.yaml",
    "sub/.chezmoidata/a/.chezmoifoo.yaml", "sub/.chezmoidata/.chezmoidata/a.yaml",
    # the first dot-led part below `.chezmoidata` decides: a plain dot folder ahead of a `.chezmoi*` name hides it
    "sub/.chezmoidata/.hid/.chezmoifoo.yaml", "sub/.chezmoidata/.hid/x/.chezmoidata.yaml",
    "sub/.chezmoidata/.hid/.chezmoifoo/a.yaml", "sub/.chezmoidata/a/.hid/.chezmoifoo.yaml",
    # the folders that refuse data are no exception to it below `.chezmoidata`
    "sub/.chezmoidata/.hid/.chezmoitemplates/a.yaml", "sub/.chezmoidata/.hid/.chezmoiscripts/a.yaml",
    "sub/.chezmoidata/.chezmoitemplates/a.yaml", "sub/.chezmoidata/a/.chezmoiexternals/a.yaml",
]


def chezmoi_truth(root: Path, rel: str) -> tuple:
    """(`read` | `ignored` | `fails`, chezmoi's stderr) for a differing data file at `rel`."""
    root.mkdir()
    rig = Rig(root)
    p = rig.src / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"extra": "x"}\n' if rel.endswith(".json") else
                 'extra = "x"\n' if rel.endswith(".toml") else "extra: x\n")
    code, out_, err = rig.cat_full()
    if code != 0:
        return "fails", err
    return ("read" if out_ == "root+x" else "ignored"), err


@needs_chezmoi
@pytest.mark.parametrize("rel", KIND_NAMES)
def test_the_reason_of_a_same_bytes_line_is_what_chezmoi_does_with_that_kind(tmp_path: Path, rel: str) -> None:
    truth, err = chezmoi_truth(tmp_path / "t", rel)
    d = tmp_path / "g"
    d.mkdir()
    parts = Path(rel).parts
    # the twin the guard compares with: the file at the same relative path below the folder it walks
    if ".chezmoidata" in parts:
        twin_rel = "/".join(parts[parts.index(".chezmoidata"):])
    else:
        twin_rel = parts[-1]
    for target in (twin_rel, rel):
        (d / target).parent.mkdir(parents=True, exist_ok=True)
        (d / target).write_text("x: 1\n")
    r = nested(d)
    line = next(ln for ln in r.stdout.splitlines() if ln.startswith(rel + " ("))
    assert f"same bytes as the checkout's {twin_rel}," in line, line
    if truth == "read":
        assert line.endswith(f", {READ})"), line
    elif truth == "ignored":
        assert line.endswith(", an apply ignores it)"), line
    else:
        said = line.split(", chezmoi fails: ")[1].rstrip(")").removesuffix(UNLESS)
        assert said in err, (said, err)
        assert "an apply reads" not in line and "ignores" not in line, line


@needs_chezmoi
@pytest.mark.parametrize("mode", ["deep", "plain"])
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 folder")
def test_chezmoi_fails_on_an_unreadable_folder_and_so_does_the_guard(crig: Rig, mode: str) -> None:
    bad = crig.src / "sub" / ".chezmoidata" / "deep" if mode == "deep" else crig.src / "sub" / "plain"
    bad.mkdir(parents=True)
    bad.chmod(0)
    try:
        assert crig.cat()[0] != 0
        assert nested(crig.src).returncode == 2
    finally:
        bad.chmod(0o755)


@needs_chezmoi
@pytest.mark.parametrize("kind", ["folder", "link to a folder"])
def test_chezmoi_does_not_fail_on_a_folder_named_with_an_extra_extension_and_the_guard_passes_it(
        crig: Rig, kind: str) -> None:
    """Measured, v2.74.2: `sub/.chezmoidata.foo.yaml` as a folder or a link to a folder reads as nothing
    (exit 0, the root's data alone); only `sub/.chezmoidata.yaml` as a folder fails. `Path.suffix` alone
    took the last extension and refused it."""
    f = crig.src / "sub" / ".chezmoidata.foo.yaml"
    f.parent.mkdir()
    if kind == "folder":
        f.mkdir()
    else:
        crig.data("x.yaml")
        f.symlink_to(crig.store, target_is_directory=True)
    code, out_, err = crig.cat_full()
    print("chezmoi cat ->", code, repr(out_), err.strip())
    assert (code, out_) == (0, "root"), err
    r = nested(crig.src)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@needs_chezmoi
@pytest.mark.parametrize("kind", ["folder", "link to a folder"])
def test_chezmoi_fails_on_a_data_named_folder_and_the_guard_refuses_it(crig: Rig, kind: str) -> None:
    f = crig.src / "sub" / ".chezmoidata.yaml"
    f.parent.mkdir()
    if kind == "folder":
        f.mkdir()
    else:
        f.symlink_to(crig.store, target_is_directory=True)
    code, _, err = crig.cat_full()
    assert code != 0 and "is a directory" in err, err
    r = nested(crig.src)
    assert r.returncode == 1 and '"is a directory"' in r.stdout, (r.stdout, r.stderr)


# --- a folder that .chezmoiignore names, against the real chezmoi ----------------------------------
# Measured on v2.74.2: `chezmoi cat` neither reads nor fails on data in a plain folder that `.chezmoiignore`
# names, whatever its kind, and `chezmoi execute-template` does both. Naming the data file alone, or a
# `.chezmoidata/` folder, changes nothing. In the three `.chezmoi<name>/` folders that refuse data, `cat`
# fails even when the folder is named. A line that says an apply reads or fails on data says so.

def lay(src: Path, rel: str, make: str) -> None:
    p = src / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if make == "folder":
        p.mkdir()
    elif make == "link":
        (src.parent / "store").mkdir(exist_ok=True)
        p.symlink_to(src.parent / "store", target_is_directory=True)
    else:
        p.write_text('{"extra": "x"}\n' if rel.endswith(".json") else
                     'extra = "x"\n' if rel.endswith(".toml") else "extra: x\n")


def ignored_line(src: Path, rel: str) -> str:
    """The guard's line for `rel`; the exit is 1 whatever `.chezmoiignore` names."""
    r = nested(src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    return next(ln for ln in r.stdout.splitlines() if ln.startswith((rel + " (", rel + " -> ")))


IGNORED = [(rel, "file") for rel in KIND_NAMES] + [
    ("sub/deep/.chezmoidata.yaml", "file"),
    (".chezmoiscripts/x/.chezmoidata.yaml", "file"),
    ("sub/.chezmoidata.yaml", "folder"), ("sub/.chezmoidata.yaml", "link"),
    (".chezmoiscripts/.chezmoidata.yaml", "folder"), (".chezmoiscripts/.chezmoidata.yaml", "link"),
    ("sub/.chezmoidata/.chezmoifoo", "folder"), ("sub/.chezmoidata/.chezmoifoo", "link"),
    ("sub/.chezmoidata/a/.chezmoidata.yaml", "folder"),
    (".chezmoitemplates/.chezmoidata/.chezmoifoo", "folder"),
]


@needs_chezmoi
@pytest.mark.parametrize("rel,make", IGNORED)
def test_a_line_about_data_in_a_folder_chezmoiignore_names_claims_only_what_cat_does(
        crig: Rig, rel: str, make: str) -> None:
    lay(crig.src, rel, make)
    before = crig.cat()
    (crig.src / ".chezmoiignore").write_text(rel.split("/")[0] + "\n")
    after = crig.cat()
    # The guard says what an apply does with a file only of one with the checkout's bytes, so it runs on a tree of
    # its own with that twin.
    d = crig.root / "g"
    d.mkdir()
    parts = Path(rel).parts
    twin = "/".join(parts[parts.index(".chezmoidata"):]) if make == "file" and ".chezmoidata" in parts else parts[-1]
    for target in ([twin] if make == "file" else []) + [rel]:
        lay(d, target, make)
    (d / ".chezmoiignore").write_text(parts[0] + "\n")
    line = ignored_line(d, rel)
    if before == (0, "root"):  # chezmoi ignores the kind wherever it is
        assert UNLESS not in line, line
    elif after == (0, "root"):
        assert UNLESS in line, (line, before)
    else:  # the folder being named changes nothing
        assert after[0] != 0 and UNLESS not in line, (line, after)


@needs_chezmoi
@pytest.mark.parametrize("name,read", [("sub", False), ("sub/**", False), ("sub/.chezmoidata.yaml", True)])
def test_cat_skips_a_named_folder_and_execute_template_does_not(crig: Rig, name: str, read: bool) -> None:
    lay(crig.src, "sub/.chezmoidata.yaml", "file")
    (crig.src / ".chezmoiignore").write_text(name + "\n")
    assert crig.cat() == (0, "root+x" if read else "root")
    assert crig.template() == (0, "root+x")
    assert ignored_line(crig.src, "sub/.chezmoidata.yaml").endswith("(differs from the checkout's .chezmoidata.yaml)")


@needs_chezmoi
@pytest.mark.parametrize("name,read", [("sub/.chezmoidata", True), ("sub", False)])
def test_cat_needs_a_plain_folder_above_the_data_named_and_the_line_says_so(crig: Rig, name: str, read: bool) -> None:
    """Naming the `.chezmoidata/` folder alone does not stop the read; naming the plain folder above it does."""
    lay(crig.src, "sub/.chezmoidata/a.yaml", "file")
    (crig.src / ".chezmoiignore").write_text(name + "\n")
    assert crig.cat() == (0, "root+x" if read else "root")
    lay(crig.src, ".chezmoidata/a.yaml", "file")  # the root's twin, so the line says what an apply does
    assert ignored_line(crig.src, "sub/.chezmoidata/a.yaml").endswith(f", {READ})")


# --- a file that is not a regular file is listed, never opened -------------------------------------
# A named pipe blocks a reader until a writer comes. chezmoi exits 1 on one ("unsupported file type
# named pipe"); the guard must list it and exit 1 without opening it.

def fifo(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(path)
    return path


PIPE_KINDS = ["sub/.chezmoidata/p.yaml", "sub/.chezmoidata.yaml", "node_modules/.chezmoidata.toml",
              "sub/.chezmoidata/deep/p.yaml", "sub/.chezmoidata.txt", "sub/.chezmoidata/.hidden",
              "sub/.chezmoidata/p.txt"]


@pytest.mark.parametrize("rel", PIPE_KINDS)
def test_a_named_pipe_is_listed_without_being_opened(src: Path, rel: str) -> None:
    fifo(src / rel)
    r = nested(src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stdout.splitlines() == [f"{rel} (not a regular file, so the guard did not open it)"]


def test_a_named_pipe_with_a_twin_at_the_root_is_listed_without_being_opened(src: Path) -> None:
    fifo(src / "sub" / ".chezmoidata" / "grants.yaml")
    r = nested(src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stdout.splitlines() == ["sub/.chezmoidata/grants.yaml (not a regular file, so the guard did not open it)"]


def test_a_named_pipe_anywhere_under_a_link_to_the_root_is_listed_without_being_opened(src: Path) -> None:
    (src / "sub").mkdir()
    (src / "sub" / ".chezmoidata").symlink_to(src, target_is_directory=True)
    fifo(src / "other" / "q.pipe")
    r = nested(src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "other/q.pipe (not a regular file, so the guard did not open it" in r.stdout, r.stdout


def test_a_link_to_a_named_pipe_is_listed_without_being_opened(src: Path) -> None:
    fifo(src / "store" / "p")
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "a.yaml").symlink_to(src / "store" / "p")
    r = nested(src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "not a regular file, so the guard did not open it" in r.stdout, r.stdout
    no_command(r.stdout)


# What chezmoi does with a pipe, measured on v2.74.2 (`chezmoi cat`, 5 s limit): in a `.chezmoidata/` folder, at
# any depth, whatever its name (a dot name aside) it exits 1 "unsupported file type named pipe"; as a plain
# `.chezmoidata.<format>` file or below `node_modules` it blocks on the pipe (a hang); as a name chezmoi does not
# read (`.chezmoidata.txt`, a dot file in `.chezmoidata/`) it exits 0 with the root's data. The guard's line says
# none of this, since it differs by kind; it lists every one and opens none.
PIPE_TRUTH = {
    "sub/.chezmoidata/p.yaml": "fails", "sub/.chezmoidata/p.txt": "fails", "sub/.chezmoidata/deep/p.yaml": "fails",
    "sub/.chezmoidata.yaml": "hangs", "node_modules/.chezmoidata.toml": "hangs",
    "sub/.chezmoidata.txt": "exit 0", "sub/.chezmoidata/.hidden": "exit 0",
}


def test_every_pipe_kind_the_guard_lists_has_a_measurement() -> None:
    assert sorted(PIPE_TRUTH) == sorted(PIPE_KINDS)


@needs_chezmoi
@pytest.mark.parametrize("rel", sorted(PIPE_TRUTH))
def test_what_chezmoi_does_with_a_named_pipe_is_measured_per_kind_and_the_guard_lists_each(crig: Rig, rel: str) -> None:
    fifo(crig.src / rel)
    code, out_, err = crig.cat_full(timeout=5)
    want = PIPE_TRUTH[rel]
    if want == "fails":
        assert code == 1 and "unsupported file type" in err, (code, err)
    elif want == "hangs":
        assert code is None, (code, out_, err)
    else:
        assert (code, out_) == (0, "root"), (code, out_, err)
    r = nested(crig.src)
    assert r.returncode == 1 and r.stdout.startswith(f"{rel} (not a regular file"), (r.stdout, r.stderr)


# --- a link to an in-tree folder always has its line -----------------------------------------------

def test_a_link_to_an_in_tree_folder_holding_only_a_data_named_folder_still_fails_the_check(out: Path) -> None:
    (out / "real" / ".chezmoidata.yaml").mkdir(parents=True)
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(out / "real", target_is_directory=True)
    refused(out, "sub/.chezmoidata -> ", "real/.chezmoidata.yaml (a folder named like")


@needs_chezmoi
def test_chezmoi_fails_through_a_link_to_a_folder_holding_a_data_named_folder_and_so_does_the_guard(crig: Rig) -> None:
    (crig.src / "real" / ".chezmoidata.yaml").mkdir(parents=True)
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata").symlink_to(crig.src / "real", target_is_directory=True)
    code, _, err = crig.cat_full()
    assert code != 0, err
    assert nested(crig.src).returncode != 0


# --- an empty folder named `.chezmoi...` inside a `.chezmoidata/` folder -----------------------------
# Measured on v2.74.2: chezmoi exits 1 ("not allowed in .chezmoidata directory") on such a folder, empty or not,
# at any depth, real or through a link; a plain dot folder ahead of it hides it (exit 0).

def data_folder(crig: Rig, where: str) -> Path:
    if where == "real":
        d = crig.src / "sub" / ".chezmoidata"
        d.mkdir(parents=True)
        return d
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata").symlink_to(crig.store, target_is_directory=True)
    return crig.store


@needs_chezmoi
@pytest.mark.parametrize("where", ["real", "linked"])
@pytest.mark.parametrize("folder", [".chezmoidata.yaml", ".chezmoifoo", "a/.chezmoifoo"])
def test_chezmoi_fails_on_an_empty_chezmoi_named_folder_in_a_data_folder_and_so_does_the_guard(
        crig: Rig, where: str, folder: str) -> None:
    (data_folder(crig, where) / folder).mkdir(parents=True)
    code, _, err = crig.cat_full(timeout=10)
    assert code == 1 and "not allowed in .chezmoidata directory" in err, (code, err)
    r = nested(crig.src)
    assert r.returncode == 1, (r.stdout, r.stderr)
    line = r.stdout.splitlines()[0]
    if where == "real":
        assert line.startswith(f"sub/.chezmoidata/{folder} ("), line
    else:
        assert line.startswith("sub/.chezmoidata -> ") and f"holds: {folder} (" in line, line
    assert 'chezmoi fails on it, "not allowed in .chezmoidata directory"' in line, line


@needs_chezmoi
@pytest.mark.parametrize("where", ["real", "linked"])
def test_chezmoi_passes_an_empty_chezmoi_named_folder_below_a_plain_dot_folder_and_so_does_the_guard(
        crig: Rig, where: str) -> None:
    (data_folder(crig, where) / ".hid" / ".chezmoifoo").mkdir(parents=True)
    code, out_, err = crig.cat_full(timeout=10)
    assert (code, out_) == (0, "root"), err
    r = nested(crig.src)
    assert (r.returncode, r.stdout) == (0, ""), (r.stdout, r.stderr)


@pytest.mark.parametrize("where", ["real", "linked"])
def test_a_chezmoi_named_folder_that_holds_a_file_is_one_line_not_two(src: Path, where: str) -> None:
    d = src / "sub" / ".chezmoidata"
    if where == "linked":
        (src / "store").mkdir()
        d.parent.mkdir()
        d.symlink_to(src / "store", target_is_directory=True)
        d = src / "store"
    (d / ".chezmoifoo").mkdir(parents=True, exist_ok=True)
    (d / ".chezmoifoo" / "a.yaml").write_text("y: 2\n")
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.count(".chezmoifoo") == 2 and ".chezmoifoo/a.yaml (" in r.stdout, r.stdout


@needs_chezmoi
def test_chezmoi_fails_on_a_link_named_chezmoi_something_in_a_data_folder_and_the_guard_lists_it(crig: Rig) -> None:
    (data_folder(crig, "real") / ".chezmoifoo").symlink_to(crig.store, target_is_directory=True)
    (crig.store / "keep.yaml").write_text("x: 1\n")
    code, _, err = crig.cat_full(timeout=10)
    assert code == 1 and "not allowed in .chezmoidata directory" in err, (code, err)
    refused(crig.src, "sub/.chezmoidata/.chezmoifoo -> ")


# --- a finding says nothing of what surrounds it, and gets no step -----------------------------------

@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_a_finding_in_a_checkout_gets_the_same_line_as_any_other(out: Path, git_entry: str) -> None:
    checkout(out / "wt", git_entry)
    (out / "wt" / ".chezmoidata.yaml").write_text("x: 1\n")
    checkout(out / "sub" / ".chezmoidata.yaml" / "deep", git_entry)
    r = nested(out)
    assert (r.returncode, r.stdout.splitlines()) == (1, [
        f'sub/.chezmoidata.yaml (a folder named like a data file; chezmoi fails on it, "is a directory"{UNLESS})',
        "wt/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]), r.stderr
    assert r.stderr.splitlines() == [NOTE]


# --- a link inside another checkout ------------------------------------------------------------------

@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_a_link_that_is_data_inside_a_checkout_is_named(out: Path, git_entry: str) -> None:
    store = out.parent / "store"
    (store / "a.yaml").write_text("who: x\n")
    checkout(out / "wt", git_entry)
    (out / "wt" / ".chezmoidata.yaml").symlink_to(store / "a.yaml")
    (out / "wt" / "sub").mkdir()
    (out / "wt" / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    refused(out, "wt/.chezmoidata.yaml -> ", "wt/sub/.chezmoidata -> ")


# --- where any link of the checkout reaches nested data: a refusal that prints no command --------------
# A fixture is a list of (path, what): text makes a file, `-> x` a link with that text, None a folder. Paths are
# relative to a fixture root that holds the source tree (`source/`) and a store beside it.

def checkout(folder: Path, git_entry: str = "file") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if git_entry == "file":
        (folder / ".git").write_text("gitdir: /elsewhere\n")
    else:
        (folder / ".git").mkdir()
    return folder


def build(root: Path, entries: list) -> Path:
    s = root / "source"
    s.mkdir()
    (root / "store").mkdir()
    for rel, what in entries:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if what is None:
            p.mkdir(exist_ok=True)
        elif what.startswith("-> "):
            p.symlink_to(what[3:].replace("$S", str(s)))
        else:
            p.write_text(what)
    return s


DATA = ("source/sub/.chezmoidata.yaml", "k: 1\n")
DATA_LINE = "sub/.chezmoidata.yaml (the checkout has no "
LINKERS = [".chezmoitemplates/t", ".chezmoiignore", ".chezmoiscripts/run_a.sh", ".chezmoiexternal.toml",
           ".chezmoiexternals/a.toml", ".chezmoiremove", ".chezmoi.toml.tmpl", ".chezmoiversion", "dot_file",
           "sub2/dot_file", ".claude/notes", ".claude/worktrees/w/notes", ".git/notes", "node_modules/n/x",
           ".chezmoidata.yaml", ".chezmoidata/a.yaml", ".chezmoidata/.h.yaml"]


@pytest.mark.parametrize("style", ["relative", "absolute"])
@pytest.mark.parametrize("linker", LINKERS)
def test_a_link_to_nested_data_is_named_with_the_data_whatever_its_name_or_place(
        tmp_path: Path, linker: str, style: str) -> None:
    text = "$S/sub/.chezmoidata.yaml" if style == "absolute" else os.path.relpath(
        "sub/.chezmoidata.yaml", Path(linker).parent)
    s = build(tmp_path, [DATA, (f"source/{linker}", "-> " + text)])
    line = refused(s, "sub/.chezmoidata.yaml (", f"{linker} -> ")[1]
    assert line == f"{linker} -> {s.resolve()}/sub/.chezmoidata.yaml (a link that reaches the nested data)"


# {case: (entries, the beginning of each line)}
REACHES = {
    "a chain of links": ([DATA, ("source/.chezmoitemplates/t", "-> ../one"), ("source/one", "-> two"),
                          ("source/two", "-> sub/.chezmoidata.yaml")],
                         [DATA_LINE, ".chezmoitemplates/t -> ", "one -> ", "two -> "]),
    "a path through a folder link": ([DATA, ("source/.chezmoiignore", "-> dirlink/.chezmoidata.yaml"),
                                      ("source/dirlink", "-> sub")], [DATA_LINE, ".chezmoiignore -> ", "dirlink -> "]),
    "a chain that leaves the checkout and comes back": (
        [DATA, ("source/t", "-> ../store/hop"), ("store/hop", "-> ../source/sub/.chezmoidata.yaml")],
        [DATA_LINE, "t -> "]),
    "a text that leaves the checkout and comes back": (
        [DATA, ("source/t", "-> ../source/sub/.chezmoidata.yaml")], [DATA_LINE, "t -> "]),
    "a folder link to the folder that holds the data": ([DATA, ("source/t", "-> sub")], [DATA_LINE, "t -> "]),
    "a folder link to the source root": ([DATA, ("source/x/t", "-> ..")], [DATA_LINE, "x/t -> "]),
    "a folder link above the source root": ([DATA, ("source/x/t", "-> ../..")], [DATA_LINE, "x/t -> "]),
    "a folder link to a folder that holds a link to the data": (
        [DATA, ("source/a/in", "-> ../sub/.chezmoidata.yaml"), ("source/b/t", "-> ../a"), ("source/c", "-> b")],
        [DATA_LINE, "a/in -> ", "b/t -> ", "c -> "]),
    "a link into a data folder": (
        [("source/sub/.chezmoidata/d/a.yaml", "k: 1\n"), ("source/t", "-> sub/.chezmoidata/d")],
        ["sub/.chezmoidata/d/a.yaml (", "t -> "]),
    "a link into a data-named folder": (
        [("source/sub/.chezmoidata.yaml/in/notes.txt", "keep\n"), ("source/t", "-> sub/.chezmoidata.yaml/in")],
        ["sub/.chezmoidata.yaml (a folder", "t -> "]),
    "a text that passes through a data-named folder and leaves it": (
        [("source/sub/.chezmoidata.yaml", None), ("source/keep", "k\n"),
         ("source/t", "-> sub/.chezmoidata.yaml/../../keep")], ["sub/.chezmoidata.yaml (a folder", "t -> "]),
    "a link that sits in a data-named folder": (
        [("source/sub/.chezmoidata.yaml/t", "-> ../../keep"), ("source/keep", "k\n")],
        ["sub/.chezmoidata.yaml (a folder", "sub/.chezmoidata.yaml/t -> "]),
    "a dangling link into a data-named folder": (
        [("source/sub/.chezmoidata.yaml", None), ("source/t", "-> sub/.chezmoidata.yaml/gone")],
        ["sub/.chezmoidata.yaml (a folder", "t -> "]),
    "a link to another file of a worktree that has to move": (
        [("source/wt/.git", "gitdir: /elsewhere\n"), ("source/wt/.chezmoidata.yaml", "k: 1\n"),
         ("source/wt/notes", "n\n"), ("source/t", "-> wt/notes")], ["wt/.chezmoidata.yaml (", "t -> "]),
    "a text that passes through a worktree that has to move": (
        [("source/wt/.git", "gitdir: /elsewhere\n"), ("source/wt/.chezmoidata.yaml", "k: 1\n"),
         ("source/keep", "k\n"), ("source/t", "-> wt/../keep")], ["wt/.chezmoidata.yaml (", "t -> "]),
    "a link beside a link that is data": (
        [("store/a.yaml", "k: 1\n"), ("source/sub/.chezmoidata", "-> ../../store"), ("source/t", "-> ../store/a.yaml")],
        ["sub/.chezmoidata -> ", "t -> "]),
    "nested data that no link reaches, beside data that one does": (
        [DATA, ("source/other/.chezmoidata.yaml", "k: 2\n"), ("source/t", "-> sub/.chezmoidata.yaml")],
        [DATA_LINE, "other/.chezmoidata.yaml (", "t -> "]),
    "two nested links that hold each other": (
        [("source/a/.chezmoidata.yaml", "-> ../b"), ("source/b/.chezmoidata.yaml", "-> ../a"),
         ("source/a/x/.chezmoidata.yaml", "k: 1\n")],
        ["a/.chezmoidata.yaml -> ", "b/.chezmoidata.yaml -> ", "a/x/.chezmoidata.yaml ("]),
    "a link to a nested data folder that is data too": (
        [("source/real/.chezmoidata/x.yaml", "k: 1\n"), ("source/sub/.chezmoidata", "-> ../real/.chezmoidata")],
        ["real/.chezmoidata/x.yaml (", "sub/.chezmoidata -> "]),
    # what the guard cannot rule out
    "a folder link out of the checkout": ([DATA, ("source/t", "-> ../store")], [DATA_LINE, "t -> "]),
    "a folder link out of the checkout, with a link back in it": (
        [DATA, ("source/t", "-> ../store"), ("store/back", "-> ../source/sub/.chezmoidata.yaml")],
        [DATA_LINE, "t -> "]),
    "a loop": ([DATA, ("source/a", "-> b"), ("source/b", "-> a")], [DATA_LINE, "a (", "b ("]),
}


@pytest.mark.parametrize("case", sorted(REACHES))
def test_a_link_that_reaches_nested_data_or_may_reach_it_is_named(
        tmp_path: Path, case: str) -> None:
    entries, starts = REACHES[case]
    refused(build(tmp_path, entries), *starts)


CLEAR = {
    "a link to another file": [DATA, ("source/a", "k\n"), ("source/t", "-> a")],
    "a link to a file beside the data": [DATA, ("source/sub/a", "k\n"), ("source/t", "-> sub/a")],
    "a link to a file outside the checkout": [DATA, ("store/a", "k\n"), ("source/t", "-> ../store/a")],
    "a dangling link": [DATA, ("source/t", "-> gone")],
    "a link that stays inside a worktree that has to move": [
        ("source/wt/.git", "gitdir: /elsewhere\n"), ("source/wt/.chezmoidata.yaml", "k: 1\n"),
        ("source/wt/a", "k\n"), ("source/wt/t", "-> a")],
}


@pytest.mark.parametrize("case", sorted(CLEAR))
def test_a_link_that_has_nothing_to_do_with_the_data_is_not_named(tmp_path: Path, case: str) -> None:
    s = build(tmp_path, CLEAR[case])
    r = nested(s)
    [line] = r.stdout.splitlines()
    assert r.returncode == 1 and " -> " not in line, r.stdout
    no_command(r.stdout + r.stderr)


def test_a_link_is_no_finding_where_there_is_no_nested_data(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/shared/data.yaml", "k: 1\n"), ("source/.chezmoidata.yaml", "-> shared/data.yaml"),
                         ("source/t", "-> ../store"), ("source/loop", "-> loop")])
    assert (nested(s).returncode, nested(s).stdout) == (0, "")


def test_a_link_in_the_checkout_above_a_chezmoiroot_is_named(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/home/sub/.chezmoidata.yaml", "home\n"),
                         ("source/.chezmoiroot", "-> home/sub/.chezmoidata.yaml")])
    refused(s, "sub/.chezmoidata.yaml (", "../.chezmoiroot -> ")


@pytest.mark.skipif(os.geteuid() == 0, reason="root lists a mode-000 folder")
def test_a_folder_the_guard_cannot_list_and_a_link_through_it_are_named(tmp_path: Path) -> None:
    s = build(tmp_path, [DATA, ("source/.shut/t", "-> ../sub/.chezmoidata.yaml"), ("source/via", "-> .shut/t")])
    (s / ".shut").chmod(0)
    try:
        lines = refused(s, "sub/.chezmoidata.yaml (", "via (a link: the guard cannot tell", ".shut (a folder the guard")
    finally:
        (s / ".shut").chmod(0o755)
    assert "Permission denied" in lines[1], lines


@pytest.mark.skipif(not Path("/proc/self").exists(), reason="no /proc")
def test_a_link_through_proc_is_named_since_its_target_differs_for_each_process(tmp_path: Path) -> None:
    refused(build(tmp_path, [DATA, ("source/t", "-> /proc/self/cwd/x")]), DATA_LINE, "t (a link: the guard cannot tell")


# --- random setups: no setup gets a command, and every link that reads the data is named --------------
# The guard once worked out steps for links. Of 4000 random setups, 15 then lost content that a link had read
# when the printed steps were followed. LOST holds those 15, `$S` being the source root.

LOST = {
    "an ignore-list link to the root data folder, with two dot-named links in it": {
        ".chezmoidata/.chezmoidata": "-> ../.chezmoitemplates/.chezmoidata.yaml",
        ".chezmoidata/.chezmoidata.yaml": "-> $S/.chezmoitemplates/.chezmoidata.yaml",
        ".chezmoitemplates/.chezmoidata.yaml": "k1: 1",
        ".chezmoitemplates/.chezmoiignore": "-> ../.chezmoidata"},
    "a folder link to the root data folder, with a chain of links in it": {
        ".chezmoidata/.chezmoiignore": "-> l", ".chezmoidata/l": "-> $S/.chezmoiscripts/.chezmoidata.toml",
        ".chezmoiscripts/.chezmoidata.toml": "k1: 1", "sub/f": "-> $S/.chezmoidata"},
    "a dot-folder link to the root data folder, with a data-named link in it": {
        ".chezmoidata/.chezmoidata.yaml": "-> $S/.chezmoitemplates/.chezmoidata.toml",
        ".chezmoitemplates/.chezmoidata.toml": "k2: 1", ".claude/m": "-> ../.chezmoidata", "f": "k1: 1"},
    "a chain of folder links to a folder whose data folder holds a link": {
        ".chezmoitemplates/.chezmoidata.yaml": "k1: 1", ".chezmoitemplates/a.yaml": "-> ../sub",
        "other/.chezmoiignore": "-> $S/.chezmoitemplates/a.yaml",
        "sub/.chezmoidata/.chezmoidata.toml": "-> ../../.chezmoitemplates/.chezmoidata.yaml"},
    "a data-named link through a folder link to a dot folder": {
        ".chezmoitemplates/.chezmoidata": "-> ../f",
        ".claude/.chezmoidata.toml": "-> ../other/.chezmoidata.yaml", ".claude/a.yaml": "k2: 1",
        "f": "-> .claude", "other/.chezmoidata.yaml": "k3: 1", "sub/.chezmoidata.yaml": "k1: 1"},
    "a script-folder link to a dot folder that holds a data-named link": {
        ".chezmoidata.toml": "k2: 1", ".chezmoiscripts/f": "-> ../.claude",
        ".claude/.chezmoidata.yaml": "-> ../sub/.chezmoidata.yaml", ".claude/a.yaml": "-> ../f", "f": "k3: 1",
        "sub/.chezmoidata.yaml": "k1: 1", "sub/m": "-> ../f"},
    "an ignore-list link to the root data folder, beside a link that goes back up": {
        ".chezmoidata/.chezmoidata": "-> ../sub/.chezmoidata.toml",
        ".chezmoiscripts/.chezmoidata.toml": "k1: 1",
        ".chezmoitemplates/.chezmoidata.toml": "-> ../sub/d/.chezmoidata.toml",
        ".chezmoitemplates/.chezmoiignore": "-> $S/.chezmoidata", "sub/.chezmoidata.toml": "k2: 1",
        "sub/d/.chezmoidata.toml": "-> ../../.chezmoitemplates"},
    "two folder links into each other, beside a data-folder link to a file": {
        ".chezmoidata/.chezmoidata.toml": "k2: 1",
        ".chezmoitemplates/.chezmoidata": "-> ../sub/.chezmoidata/.chezmoidata.toml",
        ".chezmoitemplates/.chezmoidata.yaml": "k1: 1", ".chezmoitemplates/f": "-> .",
        ".chezmoitemplates/m": "-> $S/sub/d", "sub/.chezmoidata/.chezmoidata.toml": "k3: 1",
        "sub/d/l": "-> $S/.chezmoitemplates"},
    "a dot-folder link to the root data folder, with a data-folder name in it": {
        ".chezmoidata/.chezmoidata": "-> ../.chezmoitemplates/.chezmoidata.yaml",
        ".chezmoitemplates/.chezmoidata.yaml": "k1: 1", ".claude/f": "k2: 1", ".claude/m": "-> ../.chezmoidata",
        "other/f": "-> ../.claude", "sub/.chezmoidata/.chezmoidata.toml": "k3: 1"},
    "a folder link to the root data folder, with a link to itself in it": {
        ".chezmoidata/.chezmoidata.toml": "k2: 1", ".chezmoidata/f": "-> ../sub/.chezmoidata/.chezmoidata.yaml",
        ".chezmoidata/l": "-> .", ".chezmoiscripts/.chezmoidata.toml": "k1: 1", "m": "-> .chezmoidata",
        "sub/.chezmoidata/.chezmoidata.yaml": "k3: 1", "sub/d/a.yaml": "k4: 1"},
    "an ignore-list link to the scripts folder, which holds a link to data": {
        ".chezmoidata/f": "k1: 1", ".chezmoiscripts/.chezmoidata": "-> ../.chezmoitemplates/.chezmoidata.yaml",
        ".chezmoitemplates/.chezmoidata": "-> $S/sub/.chezmoidata/.chezmoiignore",
        ".chezmoitemplates/.chezmoidata.yaml": "k2: 1", "other/.chezmoiignore": "-> ../.chezmoiscripts",
        "sub/.chezmoidata/.chezmoiignore": "-> $S/.chezmoidata"},
    "a template link to a dot folder that holds a data-named link": {
        ".chezmoidata/.chezmoidata.toml": "k1: 1", ".chezmoitemplates/a.yaml": "-> $S/.claude",
        ".claude/.chezmoidata.yaml": "-> $S/sub/.chezmoidata.toml", ".claude/l": "-> ../.chezmoidata",
        "other/f": "k4: 1", "sub/.chezmoidata.toml": "k2: 1", "sub/.chezmoidata.yaml": "k3: 1"},
    "a folder link to the root data folder, which nested data links to as well": {
        ".chezmoidata/.chezmoidata.yaml": "k3: 1", ".chezmoidata/a.yaml": "k1: 1", ".chezmoidata/f": "k4: 1",
        ".chezmoidata/m": "-> ../.chezmoitemplates/.chezmoidata.yaml",
        ".chezmoitemplates/.chezmoidata.yaml": "k2: 1",
        "sub/.chezmoidata/.chezmoidata": "-> ../../.chezmoidata", "sub/.chezmoidata.toml": "-> .chezmoidata",
        "sub/d/a.yaml": "-> ../../.chezmoidata"},
    "a dot-folder link to a folder whose data-folder name links to a file": {
        ".claude/a.yaml": "-> ../other", "other/.chezmoidata": "-> ../sub/.chezmoidata.toml",
        "other/.chezmoiignore": "-> $S/sub/a.yaml",
        "sub/.chezmoidata/.chezmoidata.yaml": "-> $S/sub/d/.chezmoidata.yaml", "sub/.chezmoidata.toml": "k1: 1",
        "sub/a.yaml": "k3: 1", "sub/d/.chezmoidata.yaml": "k2: 1", "sub/d/a.yaml": "k4: 1"},
    "a folder link to a folder that nested data links to as well": {
        ".chezmoiscripts/a.yaml": "k2: 1", ".claude/.chezmoidata.yaml": "k1: 1", ".claude/a.yaml": "k3: 1",
        "a.yaml": "-> .claude/.chezmoidata.yaml",
        "other/.chezmoidata": "-> $S/sub/.chezmoidata/.chezmoidata.toml",
        "sub/.chezmoidata/.chezmoidata.toml": "k4: 1", "sub/.chezmoidata/.chezmoidata.yaml": "-> ../../other",
        "sub/d/m": "-> ../../other"},
}


def tool_module():
    spec = importlib.util.spec_from_file_location("apply_suites_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_through(link: Path) -> dict:
    """{identity: bytes} of every file a reader gets to through `link`, each link on the way followed. It is worked
    out by reading, and shares no code with the guard."""
    out_, seen, todo = {}, set(), [str(link)]
    while todo:
        p = todo.pop()
        try:
            info = os.stat(p)
        except OSError:
            continue  # dangling, or a loop: nothing is read
        me = (info.st_dev, info.st_ino)
        if me in seen:
            continue
        seen.add(me)
        if os.path.isdir(p):
            todo += [os.path.join(p, n) for n in os.listdir(p)]
        else:
            out_[me] = Path(p).read_bytes()
    return out_


def all_links(s: Path) -> list:
    return [Path(d) / n for d, ds, fs in os.walk(s) for n in ds + fs if os.path.islink(os.path.join(d, n))]


def judge(guard, s: Path) -> str:
    """Run the guard on one setup and check its answer: `error`, `none`, `linked` or `plain`. No line holds a
    command, and each link that reads a finding's content is named."""
    links = all_links(s)
    before = {k: read_through(k) for k in links}
    lines, unread = guard.shadowing_data(s)
    lines = [bare(ln) for ln in lines]
    no_command("\n".join(lines + unread))
    if not lines:
        return "error" if unread else "none"
    named = [ln.split(" (")[0].split(" -> ")[0] for ln in lines]
    found = [(ln, s / n) for ln, n in zip(lines, named) if "(a link that reaches" not in ln
             and "the guard cannot" not in ln]
    files = [p for _, p in found] + [p / e for ln, p in found if ") holds: " in ln
                                     for e in re.findall(r"(?:holds: |; )(\S+) \(", ln)]
    data = {(i.st_dev, i.st_ino) for i in (os.stat(p) for p in files if p.is_file())}
    for link, read in before.items():
        if data & set(read):
            rel = str(link.relative_to(s))
            assert rel in named, f"{rel} reads the data and is not named: {lines}"
    return "linked" if any(" -> " in ln for ln in lines) else "plain"


@pytest.mark.parametrize("case", sorted(LOST))
def test_a_setup_that_once_lost_content_gets_no_command(tmp_path: Path, case: str) -> None:
    s = build(tmp_path, [(f"source/{rel}", what) for rel, what in LOST[case].items()]).resolve()
    r = nested(s)
    assert r.returncode == 1 and r.stderr.splitlines()[-1] == NOTE, (r.stdout, r.stderr)
    no_command(r.stdout + r.stderr)
    assert judge(tool_module(), s) == "linked"


FOLDERS = ["", "sub", "sub/d", "other", ".chezmoitemplates", ".chezmoiscripts", "sub/.chezmoidata", ".chezmoidata",
           ".claude"]
FILE_NAMES = [".chezmoidata.yaml", "a.yaml", ".chezmoidata.toml", "f"]
LINK_NAMES = [".chezmoidata.yaml", ".chezmoidata.toml", "a.yaml", "f", ".chezmoiignore", ".chezmoidata", "l", "m"]


def random_setup(rng: random.Random, s: Path, wide: bool) -> None:
    """Up to 4 files and 4 links in `s`. With `wide` also a data-named folder, a worktree or clone, a folder outside
    the checkout with a link back, link texts that pass through a folder and leave it, and dangling links."""
    s.mkdir(parents=True)

    def place(p: Path, make) -> None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            if not os.path.lexists(p):
                make(p)
        except OSError:
            pass  # a file is in the way of a folder: this one is left out

    if wide:
        if rng.random() < .3:
            place(s / rng.choice(["sub", "other"]) / ".chezmoidata.json" / "x", lambda p: p.write_text("x: 1\n"))
        if rng.random() < .3:
            place(s / rng.choice(["sub", "sub/d", "other"]) / ".git",
                  rng.choice([lambda p: p.write_text("gitdir: /elsewhere\n"), Path.mkdir]))
        if rng.random() < .2:
            place(s.parent / "store" / "in", lambda p: p.write_text("s: 1\n"))
    for n in range(rng.randint(1, 4)):
        place(s / rng.choice(FOLDERS) / rng.choice(FILE_NAMES), lambda p: p.write_text(f"k{n}: 1\n"))
    for _ in range(rng.randint(0 if wide else 1, 4)):
        link = s / rng.choice(FOLDERS) / rng.choice(LINK_NAMES)
        there = sorted(p for p in s.parent.rglob("*") if p != link and (wide or p != s))
        if not there:
            continue
        target = rng.choice(there)
        text = os.path.relpath(target, link.parent) if rng.random() < .7 else str(target)
        folders = [p for p in there if p.is_dir() and not p.is_symlink()]
        if wide and folders and rng.random() < .3:
            detour = rng.choice(folders)
            text = os.path.join(os.path.relpath(detour, link.parent), os.path.relpath(target, detour))
        if wide and rng.random() < .1:
            text += "-gone"
        place(link, lambda p: p.symlink_to(text))
        if not wide and os.path.islink(link) and not os.path.exists(link):
            link.unlink()
    if wide and (s.parent / "store").is_dir() and rng.random() < .5:
        place(s.parent / "store" / "back", lambda p: p.symlink_to(rng.choice(sorted(s.rglob("*")) or [s])))


SETUPS = 1000  # of each kind: kept low enough that the suite stays in the fast tier


@pytest.mark.parametrize("wide", [False, True], ids=["links among files", "wide"])
def test_random_setups_get_no_command_and_name_each_link_that_reads_the_data(
        tmp_path: Path, wide: bool) -> None:
    guard, tally = tool_module(), collections.Counter()
    for seed in range(SETUPS):
        d = tmp_path.resolve() / str(seed)
        random_setup(random.Random(seed), d / "source", wide)
        try:
            tally[judge(guard, d / "source")] += 1
        except AssertionError as e:
            raise AssertionError(f"seed {seed}: {e}") from None
        finally:
            shutil.rmtree(d)
    print(tally)
    assert min(tally["linked"], tally["plain"]) > SETUPS // 20, f"the setups say too little: {tally}"


# --- shapes that got a wrong step, and names that look like something else -------------------------

BARE = {"HEAD": "ref: refs/heads/main\n", "config": "[core]\n", "objects/aa/bb": "o", "refs/heads/main": "x"}
NOT_UTF8 = os.fsdecode(b"b\xff")
WT = [("source/wt/.git", "gitdir: /elsewhere\n"), ("source/wt/.chezmoidata.yaml", "k: 1\n"),
      ("source/wt/notes", "n\n"), ("source/keep", "k\n")]
# {case: (entries, the names at the head of the lines, as printed)}
SHAPES = {
    "a separate Git folder in a data-named folder": (
        [(f"source/sub/.chezmoidata.yaml/g/{k}", v) for k, v in BARE.items()]
        + [("source/proj/.git", "gitdir: ../sub/.chezmoidata.yaml/g\n")], ["'sub/.chezmoidata.yaml'"]),
    "a bare repository in a data folder": (
        [(f"source/sub/.chezmoidata/{k}", v) for k, v in BARE.items()],
        [f"'sub/.chezmoidata/{k}'" for k in BARE]),
    "hg and jj in a data-named folder": (
        [("source/sub/.chezmoidata.yaml/.hg/store", "m"), ("source/sub/.chezmoidata.yaml/.jj/x", "m")],
        ["'sub/.chezmoidata.yaml'"]),
    "a newline in a file name": (
        [("source/sub/.chezmoidata/a\nREADME.md", "x"), ("source/README.md", "keep")],
        ["'sub/.chezmoidata/a\\nREADME.md'"]),
    "a newline in a clone's name": (
        [("source/x\nkeep/.git", None), ("source/x\nkeep/.chezmoidata.yaml", "k")], ["'x\\nkeep/.chezmoidata.yaml'"]),
    "a space, a leading dash and a quote": (
        [("source/sub/.chezmoidata/a.yaml keep", "x"), ("source/-r/.chezmoidata.yaml", "k"),
         ("source/it's/.chezmoidata.yaml", "k")],
        ["'sub/.chezmoidata/a.yaml keep'", "'-r/.chezmoidata.yaml'", '"it\'s/.chezmoidata.yaml"']),
    "a folder name that is not UTF-8": (
        [(f"source/{NOT_UTF8}/.chezmoidata.yaml", "k"), ("source/sub/.chezmoidata.yaml", "k")],
        ["'b\\udcff/.chezmoidata.yaml'", "'sub/.chezmoidata.yaml'"]),
    "a link name that is not UTF-8": (
        [DATA, (f"source/{os.fsdecode(b'l' + bytes([255]))}", "-> sub/.chezmoidata.yaml")],
        ["'sub/.chezmoidata.yaml'", "'l\\udcff'"]),
    "an absolute link inside a worktree": (WT + [("source/wt/t", "-> $S/wt/notes")],
                                           ["'wt/.chezmoidata.yaml'"]),
    "a relative link inside a worktree by its own name": (WT + [("source/wt/t", "-> ../wt/notes")],
                                                          ["'wt/.chezmoidata.yaml'"]),
    "a relative link out of a worktree": (WT + [("source/wt/t", "-> ../keep")], ["'wt/.chezmoidata.yaml'"]),
}


@pytest.mark.parametrize("locale", [{"LC_ALL": "C.UTF-8", "PYTHONUTF8": "0"}, {"LC_ALL": "C"},
                                    {"LC_ALL": "en_US.UTF-8", "PYTHONUTF8": "0"}], ids=["c-utf8", "c", "en_US"])
@pytest.mark.parametrize("case", sorted(SHAPES))
def test_a_shape_that_got_a_wrong_step_gets_its_lines_and_no_command(tmp_path: Path, case: str, locale: dict) -> None:
    entries, names = SHAPES[case]
    try:
        source = build(tmp_path, entries)
    except OSError as e:
        # A Mac's file system refuses a name that is not UTF-8, so no such name can reach the guard there.
        if sys.platform == "darwin" and e.errno == errno.EILSEQ and "not UTF-8" in case:
            pytest.skip(f"{case}, {locale['LC_ALL']}: the file system refuses the name")
        raise
    r = nested_raw(source, **locale)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stderr.splitlines() == [NOTE]
    no_command(r.stdout)
    lines = r.stdout.split("\n")[:-1]
    assert len(lines) == len(names) and r.stdout.isascii(), r.stdout
    assert all(any(ln.startswith((n + " (", n + " -> ")) for ln in lines) for n in names), r.stdout


def test_the_fixed_text_holds_nothing_a_shell_would_run() -> None:
    assert tool_module().NESTED_DATA_NOTE == NOTE
    assert not set("`$'\"\\\n") & set(NOTE)


# --- the exit status: a finding is printed and exits 1, whatever else could not be read ------------

# {case: (entries, {path: mode}, what stderr names as unread)}. Each has one finding, at sub/.chezmoidata.yaml.
BESIDE = {
    "a link in a folder that lists and cannot be entered": (
        [("source/.d/l", "-> ../keep"), ("source/keep", "k")], {"source/.d": 0o444}, ".d/l"),
    "a folder of mode 444 that holds a file and a subfolder": (
        [("source/.chezmoidata.yaml", "k: 0\n"), ("source/other/x", "k"), ("source/other/in", None)],
        {"source/other": 0o444}, "other"),
    "a dangling link at a data name": ([("source/other/.chezmoidata.yaml", "-> gone")], {},
                                       "other/.chezmoidata.yaml"),
    "a data subfolder that cannot be entered and holds a chezmoi folder": (
        [("source/other/.chezmoidata/zz/.chezmoix", None)], {"source/other/.chezmoidata/zz": 0o444},
        "other/.chezmoidata/zz"),
    "a .chezmoiroot that links into a folder of mode 000": (
        [("source/.chezmoiroot", "-> shut/r"), ("source/shut/r", "home\n")], {"source/shut": 0}, ".chezmoiroot"),
    "a data-named folder in a folder that lists and cannot be entered": (
        [("source/other/.chezmoidata.yaml", None)], {"source/other": 0o444}, "other/.chezmoidata.yaml"),
    "a data file that cannot be read": ([("source/other/.chezmoidata.yaml", "k")],
                                        {"source/other/.chezmoidata.yaml": 0}, "other/.chezmoidata.yaml"),
    "a plain folder that cannot be listed": ([("source/other/x", "k")], {"source/other": 0}, "other"),
    "a data folder link with no target": ([("source/other/.chezmoidata", "-> gone")], {}, "other/.chezmoidata"),
    "a dangling link in a data folder": ([("source/other/.chezmoidata/a.yaml", "-> gone")], {},
                                         "other/.chezmoidata/a.yaml"),
}


# Before Python 3.14, `Path.is_symlink()` and its kind raise on "Permission denied"; from 3.14 they answer False.
# Before 3.13, `Path.resolve()` raises RuntimeError on a loop. This starts the tool with the older answers, so that
# the suite sees both whatever Python runs it.
OLDER = """
import errno, os, pathlib, runpy, stat, sys
def asks(call, kind):
    def ask(self, **kw):
        try:
            return kind(call(self).st_mode)
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP):
                raise
        except ValueError:
            pass
        return False
    return ask
P, resolve = pathlib.Path, pathlib.Path.resolve
P.is_symlink = asks(os.lstat, stat.S_ISLNK)
P.is_dir, P.is_file = asks(os.stat, stat.S_ISDIR), asks(os.stat, stat.S_ISREG)
P.exists = asks(os.stat, lambda mode: True)
def older_resolve(self, strict=False):
    try:
        os.stat(self)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise RuntimeError("Symlink loop from " + repr(str(self)))
    return resolve(self, strict)
P.resolve = older_resolve
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
PYTHONS = pytest.mark.parametrize("older", [False, True], ids=["this Python", "an older one's answers"])
NOT_ROOT = pytest.mark.skipif(os.geteuid() == 0, reason="root reads anything")


def run_with(root: Path, older: bool, modes: dict = {}) -> subprocess.CompletedProcess:
    """`nested(root)`, with an older Python's answers when `older`, and with `modes` ({path: mode}) while it runs."""
    for p, mode in modes.items():
        p.chmod(mode)
    try:
        if not older:
            return nested(root)
        r = subprocess.run([sys.executable, "-c", OLDER, str(TOOL), "nested-data", str(root)], capture_output=True,
                           text=True, stdin=subprocess.DEVNULL, timeout=DEADLINE)
    finally:
        for p in modes:
            p.chmod(0o755)
    r.stdout, r.stderr = bare(r.stdout), bare(r.stderr)
    return r


def not_read(r: subprocess.CompletedProcess) -> list:
    """What stderr says was not read. No other line than these and the fixed text is there: no traceback."""
    head = "apply-suites: nested-data: cannot read the source tree: "
    lines = [ln for ln in r.stderr.splitlines() if ln != NOTE]
    assert all(ln.startswith(head) for ln in lines), r.stderr
    return [ln[len(head):] for ln in lines]


@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("case", sorted(BESIDE))
def test_a_finding_beside_something_unread_is_printed_and_exits_1(tmp_path: Path, case: str, older: bool) -> None:
    entries, modes, unread = BESIDE[case]
    s = build(tmp_path, [DATA] + entries)
    r = run_with(s, older, {tmp_path / p: mode for p, mode in modes.items()})
    not_read(r)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert any(ln.startswith(("sub/.chezmoidata.yaml (the checkout has no ", "sub/.chezmoidata.yaml (differs from "))
               for ln in r.stdout.splitlines()), r.stdout
    assert unread in r.stderr and NOTE in r.stderr.splitlines(), r.stderr
    no_command(r.stdout + r.stderr)


# {case: (entries, {path: mode}, the line stderr has)}. No case has a finding of its own.
INCOMPLETE = {
    "a data folder link in a folder that cannot be entered": (
        [("source/other/.chezmoidata", "-> ../real"), ("source/real/a.yaml", "k")], {"source/other": 0o444},
        "other: Permission denied"),
    "a plain file in a folder that cannot be entered": (
        [("source/other/x", "k")], {"source/other": 0o444}, "other: Permission denied"),
    "an empty folder that cannot be entered": (
        [("source/other", None)], {"source/other": 0o444}, "other: Permission denied"),
    "a folder that cannot be entered, in a data folder": (
        [("source/other/.chezmoidata/in", None)], {"source/other/.chezmoidata/in": 0o444},
        "other/.chezmoidata/in: Permission denied"),
    "a linked data folder that cannot be entered": (
        [("source/real", None), ("source/other/.chezmoidata", "-> $S/../store")], {"store": 0o444},
        "other/.chezmoidata -> $T/store is a link to a folder that cannot be read (Permission denied)"),
    "a dangling link at a data name": (
        [("source/other/.chezmoidata.yaml", "-> gone")], {},
        "other/.chezmoidata.yaml: No such file or directory"),
    "a source root that cannot be entered": ([("source/x", "k")], {"source": 0o444}, ".: Permission denied"),
    "a .chezmoiroot that is a loop": ([("source/.chezmoiroot", "-> .chezmoiroot")], {},
                                      ".chezmoiroot: Too many levels of symbolic links"),
    "a .chezmoiroot that is a dangling link": ([("source/.chezmoiroot", "-> gone")], {},
                                               ".chezmoiroot: No such file or directory"),
    "a .chezmoiroot that links through a file": (
        [("source/x", "k"), ("source/.chezmoiroot", "-> x/in")], {}, ".chezmoiroot: Not a directory"),
    "a .chezmoiroot of mode 000": (
        [("source/.chezmoiroot", "home\n"), ("source/home", None)], {"source/.chezmoiroot": 0},
        ".chezmoiroot cannot be read (Permission denied), so the guard walked the checkout, skipping the dot"
        " folders that every walk skips"),
    "a .chezmoiroot that links to a file of mode 000": (
        [("source/.chezmoiroot", "-> r"), ("source/r", "home\n"), ("source/home", None)], {"source/r": 0},
        ".chezmoiroot cannot be read (Permission denied), so the guard walked the checkout, skipping the dot"
        " folders that every walk skips"),
}


@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("case", sorted(INCOMPLETE))
def test_an_incomplete_check_exits_2_with_no_finding_and_1_beside_one(tmp_path: Path, case: str, older: bool) -> None:
    entries, modes, unread = INCOMPLETE[case]
    s = build(tmp_path, entries)
    modes = {tmp_path / p: mode for p, mode in modes.items()}
    unread = unread.replace("$T", str(tmp_path))
    r = run_with(s, older, modes)
    assert (r.returncode, r.stdout) == (2, ""), (r.stdout, r.stderr)
    assert unread in not_read(r), r.stderr
    assert len(not_read(r)) == len(set(not_read(r))), r.stderr
    if s in modes:
        return  # nothing below it can be read, so no finding can be
    (s / "sub").mkdir()
    (s / "sub" / ".chezmoidata.yaml").write_text("k: 1\n")
    r = run_with(s, older, modes)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert any(ln.startswith(DATA_LINE) for ln in r.stdout.splitlines()), r.stdout
    assert unread in not_read(r) and NOTE in r.stderr.splitlines(), r.stderr


@PYTHONS
@pytest.mark.parametrize("text", ["a\0b", "loop", "loop/in"])
def test_a_chezmoiroot_that_names_no_path_is_not_read(tmp_path: Path, text: str, older: bool) -> None:
    s = build(tmp_path, [DATA, ("source/loop", "-> loop"), ("source/.chezmoiroot", text + "\n")])
    r = run_with(s, older)
    assert (r.returncode, r.stdout) == (2, ""), (r.stdout, r.stderr)
    [line] = not_read(r)
    assert line.startswith(".chezmoiroot names "), line


@NOT_ROOT
@PYTHONS
def test_a_folder_that_cannot_be_listed_for_links_is_named_on_stderr_too(tmp_path: Path, older: bool) -> None:
    s = build(tmp_path, [DATA, ("source/.shut", None), ("source/other", None)])
    r = run_with(s, older, {s / ".shut": 0, s / "other": 0})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert [ln.split(" (")[0] for ln in r.stdout.splitlines()] == ["sub/.chezmoidata.yaml", ".shut", "other"]
    assert sorted(not_read(r)) == [".shut: Permission denied", "other: Permission denied"]


@NOT_ROOT
@PYTHONS
def test_a_root_twin_in_a_folder_that_cannot_be_entered_is_not_called_absent(src: Path, older: bool) -> None:
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    r = run_with(src, older, {src / ".chezmoidata": 0o444})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stdout.splitlines() == [
        "sub/.chezmoidata/grants.yaml (the checkout's .chezmoidata/grants.yaml cannot be read)"]
    assert ".chezmoidata/grants.yaml: Permission denied" in not_read(r)


@PYTHONS
def test_a_root_twin_that_is_a_loop_is_still_called_absent(tmp_path: Path, older: bool) -> None:
    s = build(tmp_path, [DATA, ("source/.chezmoidata.yaml", "-> .chezmoidata.yaml")])
    r = run_with(s, older)
    loop = "Too many levels of symbolic links"
    assert (r.returncode, r.stdout.splitlines()) == (1, [
        DATA_LINE + ".chezmoidata.yaml)",  # the loop itself is a link, so it has a line of its own
        f".chezmoidata.yaml (a link: the guard cannot tell whether it reaches the nested data: {loop})"]), r.stderr
    assert not_read(r) == [f".chezmoidata.yaml: {loop}"], r.stderr


@NOT_ROOT
@PYTHONS
def test_a_root_below_a_folder_that_cannot_be_entered_exits_2(tmp_path: Path, older: bool) -> None:
    s = build(tmp_path, [DATA])
    r = run_with(s, older, {tmp_path: 0o444})
    assert (r.returncode, r.stdout) == (2, ""), (r.stdout, r.stderr)
    assert "Traceback" not in r.stderr and "is not a directory" in r.stderr, r.stderr


@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("mode", [0o444, 0], ids=["444", "000"])
@pytest.mark.parametrize("what", ["a pipe", "a link to a pipe"])
def test_a_pipe_keeps_its_line_when_the_roots_copy_cannot_be_looked_at(
        src: Path, what: str, mode: int, older: bool) -> None:
    """The line says the guard did not open it: a caller that opens one instead waits for a writer."""
    f = src / "sub" / ".chezmoidata" / "grants.yaml"
    if what == "a pipe":
        fifo(f)
    else:
        f.parent.mkdir(parents=True)
        f.symlink_to(fifo(src / "store" / "p"))
    r = run_with(src, older, {src / ".chezmoidata": mode})
    assert r.returncode == 1, (r.stdout, r.stderr)
    [line] = [ln for ln in r.stdout.splitlines() if ln.startswith("sub/.chezmoidata/grants.yaml ")]
    assert "not a regular file, so the guard did not open it" in line, line


@NOT_ROOT
@PYTHONS
def test_each_unread_thing_below_a_linked_folder_has_a_line_of_its_own(tmp_path: Path, older: bool) -> None:
    """A person who fixes the one thing a line names must not be refused again for a second it did not name."""
    s = build(tmp_path, [("source/sub/.chezmoidata", "-> ../r"), ("source/r/a.yaml", "k"), ("source/r/b.yaml", "k")])
    r = run_with(s, older, {s / "r" / "a.yaml": 0, s / "r" / "b.yaml": 0})
    assert r.returncode == 1, (r.stdout, r.stderr)
    link = f"sub/.chezmoidata -> {s.resolve()}/r is a link to a folder, and "
    assert not_read(r) == [f"{link}{n} below it cannot be read (Permission denied)" for n in ("a.yaml", "b.yaml")]


@NOT_ROOT
@PYTHONS
def test_each_unread_folder_below_a_linked_folder_has_a_line_of_its_own(tmp_path: Path, older: bool) -> None:
    s = build(tmp_path, [("source/sub/.chezmoidata", "-> $S/../store"), ("store/a/in", None), ("store/b", None)])
    r = run_with(s, older, {tmp_path / "store" / "a": 0o444, tmp_path / "store" / "b": 0o444})
    assert (r.returncode, r.stdout) == (2, ""), (r.stdout, r.stderr)
    link = f"sub/.chezmoidata -> {tmp_path.resolve()}/store is a link to a folder, and "
    assert sorted(not_read(r)) == [f"{link}{n} below it cannot be read (Permission denied)" for n in ("a", "a/in", "b")]


@NOT_ROOT
@PYTHONS
def test_an_unread_thing_met_twice_is_printed_once(src: Path, older: bool) -> None:
    """The root's copy is looked at for each nested file of its name."""
    for d in ("one", "two"):
        (src / d / ".chezmoidata").mkdir(parents=True)
        (src / d / ".chezmoidata" / "grants.yaml").write_text("grants: [a]\n")
    r = run_with(src, older, {src / ".chezmoidata": 0o444})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert sorted(not_read(r)) == [".chezmoidata/grants.yaml: Permission denied", ".chezmoidata: Permission denied"]


@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("mode", [0o444, 0], ids=["444", "000"])
def test_a_chezmoiroot_naming_a_folder_that_cannot_be_looked_at_is_named(tmp_path: Path, mode: int, older: bool) -> None:
    s = build(tmp_path, [("source/.chezmoiroot", "shut/home\n"), ("source/shut/home", None)])
    r = run_with(s, older, {s / "shut": mode})
    assert (r.returncode, r.stdout) == (2, ""), (r.stdout, r.stderr)
    [line] = not_read(r)
    assert line.startswith(".chezmoiroot names shut/home, which is no folder inside "), line


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_a_finding_whose_root_twin_cannot_be_read_is_printed(src: Path) -> None:
    (src / "sub").mkdir()
    (src / "sub" / ".chezmoidata.toml").write_text("x = 2\n")
    (src / ".chezmoidata.toml").chmod(0)
    try:
        r = nested(src)
    finally:
        (src / ".chezmoidata.toml").chmod(0o644)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stdout.splitlines() == ["sub/.chezmoidata.toml (the checkout's .chezmoidata.toml cannot be read)"]
    assert ".chezmoidata.toml: Permission denied" in r.stderr


# --- a `.chezmoi<name>` folder in a data folder whose files get no line has its own ----------------

@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("where", ["real", "linked"])
@pytest.mark.parametrize("case", ["a file of mode 000", "a dangling link", "a folder of mode 444",
                                  "a deeper file of mode 000"])
def test_a_chezmoi_named_folder_whose_files_get_no_line_has_its_own(
        tmp_path: Path, case: str, where: str, older: bool) -> None:
    data = "source/sub/.chezmoidata" if where == "real" else "store"
    f = data + "/.chezmoix/" + ("in/f" if case == "a deeper file of mode 000" else "f")
    entries = [(f, "-> gone" if case == "a dangling link" else "k")]
    if where == "linked":
        entries.append(("source/sub/.chezmoidata", "-> $S/../store"))
    s = build(tmp_path, entries)
    modes = {"a file of mode 000": {f: 0}, "a deeper file of mode 000": {f: 0}, "a dangling link": {},
             "a folder of mode 444": {data + "/.chezmoix": 0o444}}[case]
    r = run_with(s, older, {tmp_path / p: mode for p, mode in modes.items()})
    assert r.returncode == 1, (r.stdout, r.stderr)
    start = ("sub/.chezmoidata/.chezmoix (a folder whose name starts with " if where == "real" else
             f"sub/.chezmoidata -> {tmp_path.resolve()}/store (a link to a folder) holds: .chezmoix (a folder ")
    assert r.stdout.startswith(start), r.stdout
    assert not_read(r) and NOTE in r.stderr.splitlines(), r.stderr
    no_command(r.stdout + r.stderr)


@NOT_ROOT
@PYTHONS
def test_a_chezmoi_named_folder_with_one_file_that_gets_a_line_has_none_of_its_own(tmp_path: Path, older: bool) -> None:
    s = build(tmp_path, [("source/sub/.chezmoidata/.chezmoix/a", "k"), ("source/sub/.chezmoidata/.chezmoix/b", "k")])
    r = run_with(s, older, {s / "sub" / ".chezmoidata" / ".chezmoix" / "a": 0})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert [ln.split(" (")[0] for ln in r.stdout.splitlines()] == ["sub/.chezmoidata/.chezmoix/b"], r.stdout


@PYTHONS
def test_a_pipe_in_a_chezmoi_named_folder_is_listed_without_being_opened(tmp_path: Path, older: bool) -> None:
    """A guard that opens it waits for a writer: the run then ends at DEADLINE and the test fails."""
    s = build(tmp_path, [("source/sub/.chezmoidata/.chezmoix", None)])
    fifo(s / "sub" / ".chezmoidata" / ".chezmoix" / "f")
    r = run_with(s, older)
    assert r.returncode == 1, (r.stdout, r.stderr)
    [line] = r.stdout.splitlines()
    assert line == "sub/.chezmoidata/.chezmoix/f (not a regular file, so the guard did not open it)", line


# --- a link into a worktree is listed when a folder on the way to the finding cannot be entered -----

# {case: (the finding's entry, the folder of mode 444)}
UNENTERED = {
    "a data-named folder": (("source/wt/x/.chezmoidata.yaml", None), "source/wt/x"),
    "a chezmoi-named folder": (("source/wt/.chezmoidata/.chezmoix", None), "source/wt/.chezmoidata"),
}


@NOT_ROOT
@PYTHONS
@pytest.mark.parametrize("case", sorted(UNENTERED))
def test_a_link_into_a_checkout_is_listed_when_the_finding_cannot_be_looked_at(
        tmp_path: Path, case: str, older: bool) -> None:
    finding, shut = UNENTERED[case]
    s = build(tmp_path, [("source/wt/.git", None), finding, ("source/wt/other", "k"), ("source/l", "-> wt/other")])
    r = run_with(s, older, {tmp_path / shut: 0o444})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert any(ln.startswith("l -> ") for ln in r.stdout.splitlines()), r.stdout
    assert not_read(r), r.stderr
    no_command(r.stdout + r.stderr)


# --- which links count: conditions with no other test ----------------------------------------------

def test_a_link_into_a_folder_of_a_linked_data_folders_target_is_named(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/real/a.yaml", "k"), ("source/real/in", None), ("source/sub/.chezmoidata", "-> ../real"),
                         ("source/t", "-> real/in")])
    refused(s, "sub/.chezmoidata -> ", "t -> ")


def test_a_data_folder_linked_to_the_root_does_not_make_every_link_count(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/empty", None), ("source/sub/.chezmoidata", "-> .."), ("source/t", "-> empty")])
    [line] = refused(s, "sub/.chezmoidata -> ")
    assert " t -> " not in line


def test_a_link_to_a_link_that_reaches_the_data_is_named_from_inside_the_clone(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/clone/.git", None), ("source/clone/.chezmoidata.yaml", "k"),
                         ("source/clone/notes", "n"), ("source/b", "-> clone/notes"), ("source/clone/c", "-> ../b")])
    refused(s, "clone/.chezmoidata.yaml (", "b -> ", "clone/c -> ")


# --- the texts ---------------------------------------------------------------------------------------

def flat(text: str) -> str:
    return " ".join(text.split())


def test_the_shadowing_docstring_says_which_dot_files_in_a_data_folder_chezmoi_ignores() -> None:
    text = flat(TOOL.read_text())
    assert "a dot file in `.chezmoidata/`)" not in text
    assert "a dot file in `.chezmoidata/` whose first dot-led part does not start with `.chezmoi`" in text


if __name__ == "__main__":
    sys.exit(pytest.main(["-rs", __file__, "-q"]))
