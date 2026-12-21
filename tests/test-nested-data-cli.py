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
starts from, even to a dot folder. A tree with no nested data prints nothing and exits 0; ROOT that is not a directory exits 2. APPLY_SUITES_UNDER_TEST=<file>
tests a copy instead of this source tree's (how the old tool is shown to fail)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = Path(os.environ.get("APPLY_SUITES_UNDER_TEST") or HERE / "apply-suites.py")


def nested(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), "nested-data", str(root)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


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
        "nested/same/.chezmoidata.toml (same bytes as the checkout's .chezmoidata.toml, still read by an apply)",
        "nested/same/.chezmoidata/grants.yaml"
        " (same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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
        "node_modules/n/.chezmoidata.toml (same bytes as the checkout's .chezmoidata.toml, still read by an apply)",
        "node_modules/n/.chezmoidata/grants.yaml"
        " (same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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
        "sub/.chezmoidata/deep/a.yaml (same bytes as the checkout's .chezmoidata/deep/a.yaml, still read by an apply)"]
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
        "sub/.chezmoidata/grants.yaml (same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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


def test_a_symlinked_data_folder_is_followed_and_named_by_the_link(src: Path) -> None:
    linked(src)
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == ["sub/.chezmoidata/x.yaml (the checkout has no .chezmoidata/x.yaml)"]


def test_a_file_below_a_symlinked_data_folder_is_followed(src: Path) -> None:
    target = linked(src)
    (target / "deep").mkdir()
    (target / "deep" / "y.yaml").write_text("who: deep\n")
    r = nested(src)
    assert r.stdout.splitlines() == ["sub/.chezmoidata/x.yaml (the checkout has no .chezmoidata/x.yaml)",
                                     "sub/.chezmoidata/deep/y.yaml (the checkout has no .chezmoidata/deep/y.yaml)"]


def test_a_symlinked_data_folder_with_the_roots_file_name_is_compared(src: Path) -> None:
    linked(src, files={"grants.yaml": "grants: [z]\n"})
    r = nested(src)
    assert r.stdout.splitlines() == ["sub/.chezmoidata/grants.yaml (differs from the checkout's .chezmoidata/grants.yaml)"]


def test_a_symlink_to_a_folder_that_leads_back_up_terminates(src: Path) -> None:
    target = linked(src)
    (target / "back").symlink_to(src, target_is_directory=True)
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == ["sub/.chezmoidata/x.yaml (the checkout has no .chezmoidata/x.yaml)"]


def test_a_second_link_to_a_followed_folder_is_not_walked_again(src: Path) -> None:
    target = linked(src)
    (src / "sub2").mkdir()
    (src / "sub2" / ".chezmoidata").symlink_to(target, target_is_directory=True)
    r = nested(src)
    assert r.stdout.splitlines() == ["sub/.chezmoidata/x.yaml (the checkout has no .chezmoidata/x.yaml)"]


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


def test_a_plain_symlinked_folder_holding_data_is_not_read(src: Path) -> None:
    (src / "holder").mkdir()
    (src / "holder" / ".chezmoidata.yaml").write_text("who: plainlink\n")
    (src / "sub2").symlink_to(src / "holder", target_is_directory=True)
    r = nested(src)
    # The folder itself is a plain folder with data, so it is refused by its own name only.
    assert r.stdout.splitlines() == ["holder/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
