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
starts from, even to a dot folder. A `.chezmoidata` that is a symlink to a folder is followed and listed on one line
as `sub/.chezmoidata -> <target> (a link to a folder: remove the link itself with `unlink sub/.chezmoidata`, ...) holds: ...`,
so that removing what a line says never deletes a link's target (a path below the link, or the link with a trailing
slash, would); a dangling link, a mode-000 file or a mode-000 folder in or below a data folder or any plain
folder exits 2 (chezmoi fails there), and the message names the link, not a path through it. The source root's
own data link (`.chezmoidata.<format>`, `.chezmoidata/`, or a link inside that folder) holds its target back, and
has a line with a step that loses no data only while it holds something back. A same-bytes line says
what an apply does with that kind of file (read, ignored, or fails), checked against `chezmoi cat`; a finding below
a folder with a `.git` entry says to move the folder; a `.chezmoidata.<format>` that is a folder is a finding. A tree with no nested data prints nothing and exits 0; ROOT that is not a directory exits 2. APPLY_SUITES_UNDER_TEST=<file>
tests a copy instead of this source tree's (how the old tool is shown to fail)."""
import os
import hashlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = Path(os.environ.get("APPLY_SUITES_UNDER_TEST") or HERE / "apply-suites.py")


def how(rel: str) -> str:
    """What every link line says about removing the link (apply-suites.py UNLINK_HOW)."""
    return (f"remove the link itself with `unlink {shlex.quote(rel)}`, never its target and never with a trailing"
            " slash (`rm -r` on a path with one follows the link and empties the folder it points to)")


RERUN = "Re-run after the unlink: the folder it points to may hold findings of its own."


DEADLINE = 20  # seconds: a run that needs longer is a hang, and fails the test instead of stalling it


def nested(root: Path) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([sys.executable, str(TOOL), "nested-data", str(root)],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=DEADLINE)
    except subprocess.TimeoutExpired:
        pytest.fail(f"nested-data did not finish in {DEADLINE} s (it opened a file that blocks?)")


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
        "nested/same/.chezmoidata.toml (.chezmoidata.toml holds a copy of this data; same bytes as the checkout's .chezmoidata.toml, still read by an apply)",
        "nested/same/.chezmoidata/grants.yaml"
        " (.chezmoidata/grants.yaml holds a copy of this data; same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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
        "node_modules/n/.chezmoidata.toml (.chezmoidata.toml holds a copy of this data; same bytes as the checkout's .chezmoidata.toml, still read by an apply)",
        "node_modules/n/.chezmoidata/grants.yaml"
        " (.chezmoidata/grants.yaml holds a copy of this data; same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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
        "sub/.chezmoidata/deep/a.yaml (.chezmoidata/deep/a.yaml holds a copy of this data; same bytes as the checkout's .chezmoidata/deep/a.yaml, still read by an apply)"]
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
        "sub/.chezmoidata/grants.yaml (.chezmoidata/grants.yaml holds a copy of this data; same bytes as the checkout's .chezmoidata/grants.yaml, still read by an apply)"]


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
    r = nested(src)
    assert r.returncode == 1, r.stderr
    assert r.stdout.splitlines() == [
        f"sub/.chezmoidata -> {target.resolve()} (a link to a folder: {how('sub/.chezmoidata')}. {RERUN})"
        " holds: x.yaml (the checkout has no .chezmoidata/x.yaml)"]


def test_every_file_below_a_symlinked_data_folder_is_on_the_links_one_line(src: Path) -> None:
    target = linked(src)
    (target / "deep").mkdir()
    (target / "deep" / "y.yaml").write_text("who: deep\n")
    r = nested(src)
    assert r.stdout.splitlines() == [
        f"sub/.chezmoidata -> {target.resolve()} (a link to a folder: {how('sub/.chezmoidata')}. {RERUN})"
        " holds: x.yaml (the checkout has no .chezmoidata/x.yaml);"
        " deep/y.yaml (the checkout has no .chezmoidata/deep/y.yaml)"]


def test_a_symlinked_data_folder_with_the_roots_file_name_is_compared(src: Path) -> None:
    linked(src, files={"grants.yaml": "grants: [z]\n"})
    r = nested(src)
    assert "holds: grants.yaml (differs from the checkout's .chezmoidata/grants.yaml)" in r.stdout


def test_a_symlink_to_a_folder_that_leads_back_up_terminates(src: Path) -> None:
    target = linked(src)
    (target / "back").symlink_to(src, target_is_directory=True)
    r = nested(src)
    # The link back up reaches every data file, so its `unlink` comes first; it removes no file.
    assert r.returncode == 1 and r.stdout.count("\n") == 1 and "so remove the link itself" in r.stdout, r.stdout
    subprocess.run(printed_command(r.stdout, "unlink"), cwd=src, check=True)
    r = nested(src)
    assert r.stdout.count("\n") == 1 and "holds: x.yaml (" in r.stdout


def test_a_second_link_to_a_followed_folder_is_listed_too(src: Path) -> None:
    target = linked(src)
    (src / "sub2").mkdir()
    (src / "sub2" / ".chezmoidata").symlink_to(target, target_is_directory=True)
    r = nested(src)
    lines = r.stdout.splitlines()
    assert [ln.split(" -> ")[0] for ln in lines] == ["sub/.chezmoidata", "sub2/.chezmoidata"]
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


def test_a_plain_symlinked_folder_holding_data_is_not_read(src: Path) -> None:
    (src / "holder").mkdir()
    (src / "holder" / ".chezmoidata.yaml").write_text("who: plainlink\n")
    (src / "sub2").symlink_to(src / "holder", target_is_directory=True)
    r = nested(src)
    # The link reaches the folder's data, so the data is held and the link's line is the one printed.
    [line] = r.stdout.splitlines()
    assert line.startswith("sub2 -> ") and "keep its target" in line, line
    follow_to_exit_0(src)
    assert (src / "sub2" / ".kept-chezmoidata.yaml").read_text() == "who: plainlink\n"


# --- a file that is a link, a file chezmoi cannot read, and a dot folder inside a data folder ---

def test_a_file_link_inside_a_data_folder_is_listed_as_a_link(src: Path) -> None:
    (src / "store").mkdir()
    (src / "store" / "a.yaml").write_text("who: x\n")
    (src / "sub" / ".chezmoidata").mkdir(parents=True)
    (src / "sub" / ".chezmoidata" / "a.yaml").symlink_to(src / "store" / "a.yaml")
    r = nested(src)
    assert r.stdout.splitlines() == [
        f"sub/.chezmoidata/a.yaml -> {(src / 'store' / 'a.yaml').resolve()} (a link to a file:"
        f" {how('sub/.chezmoidata/a.yaml')}; the checkout has no .chezmoidata/a.yaml)"]


@pytest.mark.parametrize("where", ["real", "linked"])
def test_a_dangling_link_inside_a_data_folder_exits_2_with_no_root_copy(src: Path, where: str) -> None:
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
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)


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

    def cat_full(self, timeout: int = 60) -> tuple:
        """(exit status, stdout, stderr); the status is None when chezmoi did not finish in `timeout` s."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("CHEZMOI")}
        env.update(HOME=str(self.root / "home"), XDG_CONFIG_HOME=str(self.root / "xc"),
                   XDG_DATA_HOME=str(self.root / "xd"), XDG_CACHE_HOME=str(self.root / "xk"),
                   XDG_STATE_HOME=str(self.root / "xs"))
        try:
            r = subprocess.run(
                [CHEZMOI, "--config", str(self.root / "c.toml"), "--source", str(self.src), "--destination",
                 str(self.root / "home"), "--persistent-state", str(self.root / "s.db"), "--cache",
                 str(self.root / "cache"), "--no-tty", "cat", str(self.root / "home" / ".probe")],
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


# --- following a line's own words must never delete a file outside the source ---------------------
# The store sits OUTSIDE the source tree. Each test builds the case, runs the command a line (or an
# error) prints on the exact path it prints, and compares the store's files by hash.

@pytest.fixture
def out(tmp_path: Path) -> Path:
    """A source tree with root data, and a store beside it, both under tmp_path."""
    s = tmp_path / "source"
    (s / ".chezmoidata").mkdir(parents=True)
    (s / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    (tmp_path / "store").mkdir()
    return s


def hashes(d: Path) -> dict:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file()}


def printed_command(text: str, verb: str) -> list:
    """The argv of the first `<verb> <path>` a line or an error prints in backticks."""
    for chunk in text.split("`"):
        words = shlex.split(chunk)
        if words and words[0] == verb and len(words) == 2:
            return words
    raise AssertionError(f"no `{verb} <path>` in: {text!r}")


def test_the_unlink_a_folder_link_line_prints_keeps_the_stores_files(out: Path) -> None:
    store = out.parent / "store"
    (store / "x.yaml").write_text("who: linked\n")
    (store / "deep").mkdir()
    (store / "deep" / "y.yaml").write_text("who: deep\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    before = hashes(store)
    r = nested(out)
    assert r.returncode == 1, r.stderr
    argv = printed_command(r.stdout, "unlink")
    assert argv == ["unlink", "sub/.chezmoidata"], argv
    assert "trailing slash" in r.stdout
    subprocess.run(argv, cwd=out, check=True)
    assert hashes(store) == before, "the printed command deleted the store's files"
    assert not (out / "sub" / ".chezmoidata").is_symlink()
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the trailing-slash result is GNU rm's")
def test_the_trailing_slash_form_the_line_warns_of_does_empty_the_store(out: Path) -> None:
    """Why the line says `unlink` and no trailing slash: on GNU rm, `rm -r sub/.chezmoidata/` fails with
    "Not a directory" after deleting every file in the folder the link points to, and leaves the link."""
    store = out.parent / "store"
    (store / "x.yaml").write_text("who: linked\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    r = subprocess.run(["rm", "-r", "--", "sub/.chezmoidata/"], cwd=out, capture_output=True, text=True)
    print("rm -r sub/.chezmoidata/ ->", r.returncode, r.stderr.strip(), "| store now:", hashes(store))
    assert hashes(store) == {}, "the trailing-slash form no longer empties the target: update the line's reason"
    assert (out / "sub" / ".chezmoidata").is_symlink()


def test_the_unlink_a_file_link_line_prints_keeps_its_target(out: Path) -> None:
    store = out.parent / "store"
    (store / "a.yaml").write_text("who: x\n")
    (out / "sub" / ".chezmoidata").mkdir(parents=True)
    (out / "sub" / ".chezmoidata" / "a.yaml").symlink_to(store / "a.yaml")
    (out / "sub" / ".chezmoidata.yaml").symlink_to(store / "a.yaml")
    before = hashes(store)
    r = nested(out)
    assert r.returncode == 1 and r.stdout.count("`unlink ") == 2, r.stdout
    for line in r.stdout.splitlines():
        subprocess.run(printed_command(line, "unlink"), cwd=out, check=True)
    assert hashes(store) == before
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


def test_a_path_with_a_space_is_quoted_so_the_printed_command_unlinks_the_link(out: Path) -> None:
    store = out.parent / "store"
    (store / "x.yaml").write_text("who: linked\n")
    (out / "my sub").mkdir()
    (out / "my sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    argv = printed_command(nested(out).stdout, "unlink")
    assert argv == ["unlink", "my sub/.chezmoidata"]
    subprocess.run(argv, cwd=out, check=True)
    assert hashes(store) == {"x.yaml": hashlib.sha256(b"who: linked\n").hexdigest()}


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_an_unreadable_file_below_a_linked_folder_names_the_link_and_its_unlink_keeps_the_store(out: Path) -> None:
    store = out.parent / "store"
    f = store / "real.yaml"
    f.write_text("who: real\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    want = hashes(store)
    f.chmod(0)
    try:
        r = nested(out)
        assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)
        assert "real.yaml" not in r.stderr, "the error names the target's file"
        assert "sub/.chezmoidata/" not in r.stderr, "the error names a path through the link"
        assert "sub/.chezmoidata -> " in r.stderr and "Permission denied" in r.stderr
        argv = printed_command(r.stderr, "unlink")
        assert argv == ["unlink", "sub/.chezmoidata"]
        subprocess.run(argv, cwd=out, check=True)
    finally:
        f.chmod(0o644)
    assert hashes(store) == want
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


def test_a_dangling_link_below_a_linked_folder_names_the_link_and_its_unlink_keeps_the_store(out: Path) -> None:
    store = out.parent / "store"
    (store / "keep.yaml").write_text("who: keep\n")
    (store / "a.yaml").symlink_to(out.parent / "nowhere.yaml")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    want = hashes(store)
    r = nested(out)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)
    assert "a.yaml" not in r.stderr and "sub/.chezmoidata/" not in r.stderr, r.stderr
    argv = printed_command(r.stderr, "unlink")
    subprocess.run(argv, cwd=out, check=True)
    assert hashes(store) == want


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
        assert "deep" not in r.stderr and "sub/.chezmoidata/" not in r.stderr, r.stderr


# --- a `.chezmoidata.<format>` that is a folder, or a link to one: chezmoi fails on it -------------

def test_a_data_named_folder_is_a_finding(out: Path) -> None:
    (out / "sub" / ".chezmoidata.yaml").mkdir(parents=True)
    r = nested(out)
    assert (r.returncode, r.stdout.splitlines()) == (1, [
        'sub/.chezmoidata.yaml (a folder named like a data file; chezmoi fails on it, "is a directory")']), r.stderr


def test_a_link_to_a_folder_named_like_a_data_file_is_a_finding_and_its_unlink_keeps_the_store(out: Path) -> None:
    store = out.parent / "store"
    (store / "x.yaml").write_text("who: x\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").symlink_to(store, target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1 and r.stdout.startswith("sub/.chezmoidata.yaml -> "), r.stdout
    assert "a link to a folder named like a data file" in r.stdout
    before = hashes(store)
    subprocess.run(printed_command(r.stdout, "unlink"), cwd=out, check=True)
    assert hashes(store) == before
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


@pytest.mark.parametrize("name", [".chezmoidata.d", ".chezmoidata.txt", ".chezmoidata.yaml.bak",
                                  ".chezmoidata.foo.yaml", ".chezmoidata.foo.bar.json"])
def test_a_folder_with_a_name_chezmoi_does_not_read_as_data_is_not_a_finding(out: Path, name: str) -> None:
    (out / "sub" / name).mkdir(parents=True)
    assert (nested(out).returncode, nested(out).stdout) == (0, "")


# --- a link to a real nested data folder inside the source tree: one line, then the target's own ---

def in_tree_pair(out: Path) -> Path:
    """`sub/.chezmoidata` links to `real/.chezmoidata`, a nested data folder of its own, in the same tree."""
    target = out / "real" / ".chezmoidata"
    target.mkdir(parents=True)
    (target / "x.yaml").write_text("who: real\n")
    (target / "deep").mkdir()
    (target / "deep" / "y.yaml").write_text("who: deep\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(target, target_is_directory=True)
    return target


def test_a_link_to_a_nested_data_folder_in_the_tree_prints_only_its_own_line_and_the_commands_keep_the_target(
        out: Path) -> None:
    target = in_tree_pair(out)
    before = hashes(target)
    r = nested(out)
    assert r.returncode == 1, r.stderr
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/.chezmoidata -> ") and RERUN in line, line
    assert "real/.chezmoidata/" not in line.split(" holds: ")[0] and "remove the file" not in line
    commands = [printed_command(line, "unlink")]
    for argv in commands:
        subprocess.run(argv, cwd=out, check=True)
    assert hashes(target) == before, "a printed command changed the target"
    again = nested(out)
    assert again.returncode == 1, again.stderr
    assert sorted(ln.split(" (")[0] for ln in again.stdout.splitlines()) == [
        "real/.chezmoidata/deep/y.yaml", "real/.chezmoidata/x.yaml"], again.stdout
    for ln in again.stdout.splitlines():
        assert "->" not in ln and "unlink" not in ln, ln
    assert hashes(target) == before


def test_a_link_to_a_folder_outside_the_tree_says_nothing_of_a_rerun(out: Path) -> None:
    store = out.parent / "store"
    (store / "x.yaml").write_text("who: x\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1 and "Re-run" not in r.stdout, r.stdout


# --- a finding below a git checkout says to move it ------------------------------------------------

def test_a_finding_below_a_git_worktree_says_to_move_it_and_one_below_a_plain_folder_does_not(out: Path) -> None:
    (out / "wt" / ".chezmoidata").mkdir(parents=True)
    (out / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    (out / "wt" / ".chezmoidata" / "g.yaml").write_text("x: 1\n")
    (out / "clone" / "deep").mkdir(parents=True)
    (out / "clone" / ".git").mkdir()
    (out / "clone" / "deep" / ".chezmoidata.yaml").write_text("x: 1\n")
    (out / "plain").mkdir()
    (out / "plain" / ".chezmoidata.yaml").write_text("x: 1\n")
    lines = {ln.split(" (")[0]: ln for ln in nested(out).stdout.splitlines()}
    assert set(lines) == {"wt/.chezmoidata/g.yaml", "clone/deep/.chezmoidata.yaml", "plain/.chezmoidata.yaml"}
    assert ("it sits in a git worktree or clone at wt: that folder has to leave the source tree, and moving it is"
            " the user's to do, in a terminal of their own (`git worktree move`); do not move it yourself and"
            " do not delete files from it)") in lines["wt/.chezmoidata/g.yaml"]
    assert "it sits in a git worktree or clone at clone: move the clone's folder out of the source tree" in lines[
        "clone/deep/.chezmoidata.yaml"]
    assert "worktree" not in lines["plain/.chezmoidata.yaml"] and "move" not in lines["plain/.chezmoidata.yaml"]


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
        assert line.endswith("still read by an apply)"), line
    elif truth == "ignored":
        assert "an apply ignores it" in line and "still read" not in line, line
    else:
        said = line.split(", chezmoi fails: ")[1].rstrip(")")
        assert said in err, (said, err)
        assert "still read" not in line and "ignores" not in line, line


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


# --- a link to an in-tree folder whose own findings are held back always has its line --------------

def test_a_link_to_an_in_tree_folder_holding_only_a_data_named_folder_still_fails_the_check(out: Path) -> None:
    real = out / "real"
    (real / ".chezmoidata.yaml").mkdir(parents=True)
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to(real, target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1, (r.stdout, r.stderr)
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/.chezmoidata -> ") and RERUN in line, line
    subprocess.run(printed_command(line, "unlink"), cwd=out, check=True)
    assert (real / ".chezmoidata.yaml").is_dir()
    again = nested(out)
    assert again.returncode == 1 and again.stdout.startswith("real/.chezmoidata.yaml (a folder named like"), again.stdout


@needs_chezmoi
def test_chezmoi_fails_through_a_link_to_a_folder_holding_a_data_named_folder_and_so_does_the_guard(crig: Rig) -> None:
    (crig.src / "real" / ".chezmoidata.yaml").mkdir(parents=True)
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata").symlink_to(crig.src / "real", target_is_directory=True)
    code, _, err = crig.cat_full()
    assert code != 0, err
    assert nested(crig.src).returncode != 0


# --- a link to a file in the tree: its line only, the target's own line held back -------------------

@pytest.mark.parametrize("target_rel,link_rel", [
    ("real/.chezmoidata.yaml", "sub/.chezmoidata.yaml"),
    ("real/.chezmoidata/x.yaml", "sub/.chezmoidata/y.yaml"),
])
def test_a_link_to_an_in_tree_data_file_prints_only_its_own_line_and_the_commands_keep_the_target(
        out: Path, target_rel: str, link_rel: str) -> None:
    target = out / target_rel
    target.parent.mkdir(parents=True)
    target.write_text("who: real\n")
    link = out / link_rel
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)
    before = hashes(out / "real")
    r = nested(out)
    assert r.returncode == 1, r.stderr
    [line] = r.stdout.splitlines()
    assert line.startswith(f"{link_rel} -> ") and "Re-run after the unlink" in line, line
    assert "remove the file it names" not in line and target_rel not in line.split(" -> ")[0], line
    subprocess.run(printed_command(line, "unlink"), cwd=out, check=True)
    assert hashes(out / "real") == before, "a printed command changed the target"
    again = nested(out)
    assert again.returncode == 1 and again.stdout.startswith(f"{target_rel} ("), again.stdout
    assert "->" not in again.stdout and "unlink" not in again.stdout


def test_a_link_to_a_data_file_outside_the_tree_says_nothing_of_a_rerun(out: Path) -> None:
    store = out.parent / "store"
    (store / "a.yaml").write_text("who: x\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").symlink_to(store / "a.yaml")
    r = nested(out)
    assert r.returncode == 1 and "Re-run" not in r.stdout, r.stdout


# --- a clone is moved as a folder, a worktree with git ----------------------------------------------

def test_a_finding_in_a_clone_says_to_move_the_folder_and_names_no_git_command(out: Path) -> None:
    (out / "clone" / "deep").mkdir(parents=True)
    (out / "clone" / ".git").mkdir()
    (out / "clone" / "deep" / ".chezmoidata.yaml").write_text("x: 1\n")
    (out / "wt").mkdir()
    (out / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    (out / "wt" / ".chezmoidata.yaml").write_text("x: 1\n")
    lines = {ln.split(" (")[0]: ln for ln in nested(out).stdout.splitlines()}
    clone, wt = lines["clone/deep/.chezmoidata.yaml"], lines["wt/.chezmoidata.yaml"]
    assert "git worktree move" not in clone, clone
    assert "move the clone's folder out of the source tree" in clone and "no git command" in clone, clone
    assert "`git worktree move`" in wt and "clone's folder" not in wt, wt


# --- a link to a data-named folder in the tree: the link's line wins, the target's line waits ------
# A link line says "never its target"; the target's own line (a folder named like a data file) would say to
# remove it, and the target holds files. Printed together, the two lines delete them. The link's line is
# printed alone; the run after its unlink lists the folder.

def follow_every_step(text: str, cwd: Path) -> None:
    """Do what each line of one run says, as a reader would: a line with an `unlink` runs it, any other line
    is "remove the file it names" (its first word)."""
    for line in text.splitlines():
        if "`unlink " in line:
            subprocess.run(printed_command(line, "unlink"), cwd=cwd, check=True)
        else:
            victim = cwd / line.split(" (")[0]
            if victim.is_dir():
                shutil.rmtree(victim)
            else:
                victim.unlink()


@pytest.mark.parametrize("link_rel", ["sub/.chezmoidata", "sub/.chezmoidata.yaml"])
def test_a_link_to_a_data_named_folder_in_the_tree_prints_only_the_links_line_and_following_it_keeps_the_files(
        out: Path, link_rel: str) -> None:
    target = out / "real" / ".chezmoidata.yaml"
    target.mkdir(parents=True)
    (target / "notes.txt").write_text("keep\n")
    (out / "sub").mkdir()
    (out / link_rel).symlink_to(target, target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1, r.stderr
    [line] = r.stdout.splitlines()
    assert line.startswith(f"{link_rel} -> ") and "Re-run after the unlink" in line, line
    follow_every_step(r.stdout, out)
    assert (target / "notes.txt").read_text() == "keep\n"
    again = nested(out)
    assert again.returncode == 1, again.stderr
    assert again.stdout.startswith("real/.chezmoidata.yaml (a folder named like a data file"), again.stdout
    assert (target / "notes.txt").exists()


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
    [line] = r.stdout.splitlines()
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
    assert len(r.stdout.splitlines()) == 1 and ".chezmoifoo/a.yaml (" in r.stdout, r.stdout


@needs_chezmoi
def test_chezmoi_fails_on_a_link_named_chezmoi_something_in_a_data_folder_and_the_guard_lists_it_with_its_unlink(
        crig: Rig) -> None:
    d = data_folder(crig, "real")
    (d / ".chezmoifoo").symlink_to(crig.store, target_is_directory=True)
    (crig.store / "keep.yaml").write_text("x: 1\n")
    code, _, err = crig.cat_full(timeout=10)
    assert code == 1 and "not allowed in .chezmoidata directory" in err, (code, err)
    r = nested(crig.src)
    assert r.returncode == 1, r.stderr
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/.chezmoidata/.chezmoifoo -> ") and "`unlink sub/.chezmoidata/.chezmoifoo`" in line, line
    subprocess.run(printed_command(line, "unlink"), cwd=crig.src, check=True)
    assert (crig.store / "keep.yaml").exists()


# --- a link line inside another checkout gives the checkout's step, not an unlink --------------------
# An unlink inside a worktree edits another branch's files, which the checkout's note forbids.

@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_a_link_line_inside_a_checkout_gives_the_checkouts_step_and_no_unlink(out: Path, git_entry: str) -> None:
    store = out.parent / "store"
    (store / "a.yaml").write_text("who: x\n")
    (out.parent / "store2" / "d.yaml").parent.mkdir()
    wt = out / "wt"
    wt.mkdir()
    if git_entry == "file":
        (wt / ".git").write_text("gitdir: /elsewhere\n")
    else:
        (wt / ".git").mkdir()
    (wt / ".chezmoidata.yaml").symlink_to(store / "a.yaml")
    (wt / "sub").mkdir()
    (wt / "sub" / ".chezmoidata").symlink_to(store, target_is_directory=True)
    (wt / "sub2").mkdir()
    (wt / "sub2" / ".chezmoidata.yaml").symlink_to(out.parent / "store2", target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == 3, lines
    for ln in lines:
        assert "unlink" not in ln, ln
        assert "do not delete files from it" in ln and "git worktree or clone at wt" in ln, ln
        assert ("git worktree move" in ln) == (git_entry == "file"), ln
    (wt / ".git").unlink() if git_entry == "file" else (wt / ".git").rmdir()
    for ln in nested(out).stdout.splitlines():
        assert "`unlink " in ln, ln


# --- one rule: nothing at or below the target of a listed link prints a step in the same run --------
# A fixture is a list of (path, what): text makes a file, `-> x` a link with that relative text, None a folder.
# Paths are relative to a fixture root that holds the source tree (`source/`) and a store beside it.

FOLLOWED = {
    "P1 data link to a folder holding a data file": [
        ("source/other/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata.yaml", "-> ../other")],
    "P2 data link to a data folder": [
        ("source/other/.chezmoidata/a.yaml", "k: 1\n"),
        ("source/sub/.chezmoidata.yaml", "-> ../other/.chezmoidata")],
    "P3 chezmoi link in a data folder to a folder": [
        ("source/other/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata/.chezmoifoo", "-> ../../other")],
    "P6 data link of another format": [
        ("source/other/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata.json", "-> ../other")],
    "P7 data link to a folder holding a data-named folder": [
        ("source/other/.chezmoidata.yaml/notes.txt", "keep\n"), ("source/sub/.chezmoidata.yaml", "-> ../other")],
    "P8 chezmoi link to a data-named folder": [
        ("source/real/.chezmoidata.yaml/notes.txt", "keep\n"),
        ("source/sub/.chezmoidata/.chezmoifoo", "-> ../../real/.chezmoidata.yaml")],
    "P9 chezmoi link inside a linked folder of the tree": [
        ("source/real/.chezmoidata.yaml/notes.txt", "keep\n"),
        ("source/store/.chezmoifoo", "-> ../real/.chezmoidata.yaml"), ("source/sub/.chezmoidata", "-> ../store")],
    "L8 data folder link to a data-named folder": [
        ("source/real/.chezmoidata.yaml/notes.txt", "keep\n"),
        ("source/sub/.chezmoidata", "-> ../real/.chezmoidata.yaml")],
    "L9 data link to a data-named folder": [
        ("source/real/.chezmoidata.yaml/notes.txt", "keep\n"),
        ("source/sub/.chezmoidata.yaml", "-> ../real/.chezmoidata.yaml")],
    "a chain of data links": [
        ("source/c/.chezmoidata.yaml", "k: 1\n"), ("source/b/.chezmoidata.yaml", "-> ../c/.chezmoidata.yaml"),
        ("source/a/.chezmoidata.yaml", "-> ../b/.chezmoidata.yaml")],
    "a chain whose first link is itself held": [
        ("source/f/.chezmoidata.yaml", "k: 1\n"), ("source/b/.chezmoidata.yaml", "-> ../f/.chezmoidata.yaml"),
        ("source/t/.chezmoidata.yaml", "-> ../b/.chezmoidata.yaml"), ("source/sub/.chezmoidata.yaml", "-> ../t")],
    "a chain through a data folder link": [
        ("source/real/a.yaml", "k: 1\n"), ("source/m/.chezmoidata", "-> ../real"),
        ("source/t/.chezmoidata.yaml", "-> ../m/.chezmoidata/a.yaml"), ("source/sub/.chezmoidata.yaml", "-> ../t")],
    "a target that holds another link": [
        ("source/real/.chezmoidata.yaml", "k: 1\n"),
        ("source/other/.chezmoidata.yaml", "-> ../real/.chezmoidata.yaml"),
        ("source/sub/.chezmoidata", "-> ../other")],
    "a file link inside a linked folder outside the tree": [
        ("source/real/.chezmoidata.yaml", "k: 1\n"), ("store/a.yaml", "-> ../source/real/.chezmoidata.yaml"),
        ("source/sub/.chezmoidata", "-> ../../store")],
    "a chezmoi link inside a linked folder outside the tree": [
        ("source/real/.chezmoidata.yaml/notes.txt", "keep\n"),
        ("store/.chezmoifoo", "-> ../source/real/.chezmoidata.yaml"), ("source/sub/.chezmoidata", "-> ../../store")],
    "a target inside a folder whose line would remove it": [
        ("source/real/.chezmoidata.yaml/inner/notes.txt", "keep\n"),
        ("source/sub/.chezmoidata", "-> ../real/.chezmoidata.yaml/inner")],
    "two links that hold each other": [
        ("source/a/.chezmoidata.yaml", "-> ../b"), ("source/b/.chezmoidata.yaml", "-> ../a"),
        ("source/a/x/.chezmoidata.yaml", "k: 1\n")],
    "a link to the source root": [
        ("source/other/.chezmoidata.yaml", "k: 1\n"), ("source/o2/.chezmoidata.yaml", "-> ../other"),
        ("source/sub/.chezmoidata", "-> ..")],
}


def build(root: Path, entries: list) -> Path:
    s = root / "source"
    (s / ".chezmoidata").mkdir(parents=True)
    (s / ".chezmoidata" / "grants.yaml").write_text("grants: [a, b]\n")
    (root / "store").mkdir()
    for rel, what in entries:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if what is None:
            p.mkdir(exist_ok=True)
        elif what.startswith("-> "):
            p.symlink_to(what[3:])
        else:
            p.write_text(what)
    return s


def content(p: str) -> dict:
    """What is at `p`: a file's hash, or the hash of every file below a folder. Missing is its own answer."""
    path = Path(p)
    if path.is_dir():
        return hashes(path)
    return {".": hashlib.sha256(path.read_bytes()).hexdigest()} if path.is_file() else {"missing": ""}


def link_targets(source: Path) -> dict:
    """{link: its resolved target} for each link with a data role: a data name, or a place in a `.chezmoidata`
    folder, linked folders included. A link left behind in a store that no data folder reaches has none."""
    out_, seen = {}, set()

    def walk(d: str, inside: bool) -> None:
        if (os.path.realpath(d), inside) in seen:
            return
        seen.add((os.path.realpath(d), inside))
        for entry in os.scandir(d):
            data = inside or entry.name == ".chezmoidata"
            if entry.is_symlink():
                if data or entry.name.startswith(".chezmoidata."):
                    out_[entry.path] = os.path.realpath(entry.path)
                if entry.name == ".chezmoidata" and entry.is_dir():
                    walk(entry.path, True)
            elif entry.is_dir():
                walk(entry.path, data)

    walk(str(source), False)
    return out_


def follow_one_run(text: str, s: Path) -> None:
    for line in text.splitlines():
        if "`unlink " in line:
            subprocess.run(printed_command(line, "unlink"), cwd=s, check=True)
            continue
        if one_step(line):
            subprocess.run(["sh", "-ec", one_step(line)], cwd=s, check=True)
            continue
        assert " -> " not in line.split(" (")[0], "a link line with no step: " + line
        victim = s / line.split(" (")[0]
        if victim.is_dir():
            shutil.rmtree(victim)
        elif os.path.lexists(victim):
            victim.unlink()


@pytest.mark.parametrize("case", sorted(FOLLOWED))
def test_following_every_printed_step_to_exit_0_changes_no_target_of_a_link_in_that_run(
        tmp_path: Path, case: str) -> None:
    s = build(tmp_path, FOLLOWED[case])
    assert nested(s).returncode == 1, "every case has something to report"
    for _ in range(10):
        r = nested(s)
        if r.returncode == 0:
            break
        assert r.returncode == 1 and r.stdout, (r.returncode, r.stdout, r.stderr)
        targets = link_targets(s)
        before = {link: content(t) for link, t in targets.items()}
        follow_one_run(r.stdout, s)
        for link, t in targets.items():
            assert content(t) == before[link], f"{link} -> {t} changed by following:\n{r.stdout}"
    assert r.returncode == 0, r.stdout
    assert link_targets(s) == {}, "a link was never listed"
    assert (s / ".chezmoidata" / "grants.yaml").is_file()


@pytest.mark.parametrize("entries,fault", [
    ([("source/other/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata.yaml", "-> ../other")],
     "other/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"),
    ([("source/other/.chezmoidata.yaml", None), ("source/sub/.chezmoidata/.chezmoifoo", "-> ../../other")],
     "other/.chezmoidata.yaml (a folder named like a data file; chezmoi fails on it, \"is a directory\")"),
    ([("source/real/.chezmoidata.yaml/inner", None),
      ("source/sub/.chezmoidata", "-> ../real/.chezmoidata.yaml/inner")],
     "real/.chezmoidata.yaml (a folder named like a data file; chezmoi fails on it, \"is a directory\")"),
])
def test_a_held_targets_own_fault_blocks_and_is_reported_after_the_unlink(
        tmp_path: Path, entries: list, fault: str) -> None:
    s = build(tmp_path, entries)
    r = nested(s)
    assert r.returncode == 1, (r.stdout, r.stderr)
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/") and "Re-run after the unlink" in line, line
    subprocess.run(printed_command(line, "unlink"), cwd=s, check=True)
    again = nested(s)
    assert (again.returncode, again.stdout.splitlines()) == (1, [fault]), again.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
@pytest.mark.parametrize("git_entry", ["file", "folder"])
def test_an_unreadable_file_below_a_link_inside_a_checkout_gives_the_checkouts_step_and_no_unlink(
        out: Path, git_entry: str) -> None:
    bad = out.parent / "store" / "a.yaml"
    bad.write_text("who: x\n")
    wt = out / "wt"
    (wt / "sub").mkdir(parents=True)
    if git_entry == "file":
        (wt / ".git").write_text("gitdir: /elsewhere\n")
    else:
        (wt / ".git").mkdir()
    (wt / "sub" / ".chezmoidata").symlink_to(out.parent / "store", target_is_directory=True)
    bad.chmod(0)
    try:
        r = nested(out)
    finally:
        bad.chmod(0o644)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "unlink" not in r.stderr, r.stderr
    assert "wt/sub/.chezmoidata -> " in r.stderr and "git worktree or clone at wt" in r.stderr, r.stderr
    assert ("git worktree move" in r.stderr) == (git_entry == "file"), r.stderr


def test_a_link_inside_a_checkout_to_a_folder_of_the_tree_says_to_rerun_after_the_move(out: Path) -> None:
    (out / "real").mkdir()
    (out / "wt" / "sub").mkdir(parents=True)
    (out / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    (out / "wt" / "sub" / ".chezmoidata").symlink_to("../../real", target_is_directory=True)
    r = nested(out)
    assert r.returncode == 1, r.stderr
    [line] = r.stdout.splitlines()
    assert "Re-run after the move" in line and "after the unlink" not in line and "`unlink " not in line, line


# --- the source root's own data, read through a link ------------------------------------------------
# `.chezmoidata.<format>`, the `.chezmoidata/` folder and a link inside that folder can point at nested
# data. The guard then listed the target for removal, and removing it loses the root's data.

def commands(line: str) -> str:
    """The one backticked shell command of a root link's line that does its step."""
    found = [c for c in line.split("`")[1::2] if c.startswith(("unlink ", "cp "))]
    assert found, "no step in: " + line
    return found[0]


def do_step(line: str, cwd: Path) -> None:
    subprocess.run(["sh", "-ec", commands(line)], cwd=cwd, check=True)


def removals(text: str, s: Path) -> list:
    """What the lines of a run say to remove: the first word of each line that is no link's line."""
    return [s / line.split(" (")[0] for line in text.splitlines() if " -> " not in line.split(" (")[0]]


def keeps(text: str, s: Path, target: Path) -> None:
    for victim in removals(text, s):
        v, t = Path(os.path.realpath(victim)), Path(os.path.realpath(target))
        assert not v.is_relative_to(t) and not t.is_relative_to(v), f"{victim} takes {target}:\n{text}"


def one_root_line(s: Path, rel: str, target: Path) -> str:
    r = nested(s)
    assert r.returncode == 1, (r.stdout, r.stderr)
    keeps(r.stdout, s, target)
    [line] = r.stdout.splitlines()
    assert line.startswith(f"{rel} -> {os.path.realpath(target)} (") and "keep its target" in line, line
    return line


def passes(s: Path) -> None:
    r = nested(s)
    assert (r.returncode, r.stdout) == (0, ""), (r.stdout, r.stderr)


@pytest.mark.parametrize("fmt", ["json", "jsonc", "toml", "yaml", "yml"])
def test_a_root_data_file_linked_to_nested_data_keeps_the_target_and_its_step_reaches_exit_0(
        out: Path, fmt: str) -> None:
    name = f".chezmoidata.{fmt}"
    target = out / "sub" / name
    target.parent.mkdir()
    target.write_text("{}\n")
    (out / name).symlink_to(f"sub/{name}")
    do_step(one_root_line(out, name, target), out)
    passes(out)
    assert not (out / name).is_symlink() and (out / name).read_text() == "{}\n"


def test_a_root_data_folder_linked_to_a_nested_one_keeps_the_target_and_its_step_reaches_exit_0(
        tmp_path: Path) -> None:
    s = build(tmp_path, [("source/sub/.chezmoidata/a.yaml", "k: 1\n"), ("source/sub/.chezmoidata/d/b.yaml", "j: 2\n")])
    shutil.rmtree(s / ".chezmoidata")
    (s / ".chezmoidata").symlink_to("sub/.chezmoidata")
    before = hashes(s / "sub" / ".chezmoidata")
    do_step(one_root_line(s, ".chezmoidata", s / "sub" / ".chezmoidata"), s)
    passes(s)
    assert not (s / ".chezmoidata").is_symlink() and hashes(s / ".chezmoidata") == before


@pytest.mark.parametrize("root", ["real", "linked"])
def test_a_link_inside_the_root_data_folder_keeps_its_target_and_its_step_reaches_exit_0(
        tmp_path: Path, root: str) -> None:
    s = build(tmp_path, [("source/sub/.chezmoidata.yaml", "k: 1\n")])
    if root == "linked":
        shutil.rmtree(s / ".chezmoidata")
        (s / "shared").mkdir()
        (s / ".chezmoidata").symlink_to("shared")
    (s / ".chezmoidata" / "a.yaml").symlink_to(s / "sub" / ".chezmoidata.yaml")
    do_step(one_root_line(s, ".chezmoidata/a.yaml", s / "sub" / ".chezmoidata.yaml"), s)
    passes(s)
    assert (s / ".chezmoidata" / "a.yaml").read_text() == "k: 1\n"


# Cases where moving the target would leave another link dangling, or take more than data with it: the
# step copies, the next runs list the old files, and following them keeps what the root's link read.
COPIED = {
    "a chain through a nested link": (".chezmoidata.yaml", [
        ("source/real/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata.yaml", "-> ../real/.chezmoidata.yaml"),
        ("source/.chezmoidata.yaml", "-> sub/.chezmoidata.yaml")]),
    "a target that a nested link shares": (".chezmoidata.yaml", [
        ("source/real/.chezmoidata.yaml", "k: 1\n"), ("source/sub/.chezmoidata.yaml", "-> ../real/.chezmoidata.yaml"),
        ("source/.chezmoidata.yaml", "-> real/.chezmoidata.yaml")]),
    "a folder that holds data below it": (".chezmoidata.toml", [
        ("source/real/.chezmoidata/a.yaml", "-> ../x"), ("source/real/x", "k: 1\n"),
        ("source/.chezmoidata.toml", "-> real/.chezmoidata/a.yaml")]),
    "a target inside a data-named folder": (".chezmoidata.yaml", [
        ("source/real/.chezmoidata.toml/x", "k: 1\n"), ("source/.chezmoidata.yaml", "-> real/.chezmoidata.toml/x")]),
}


@pytest.mark.parametrize("case", sorted(COPIED))
def test_following_a_root_links_line_to_exit_0_keeps_what_the_root_read(tmp_path: Path, case: str) -> None:
    rel, entries = COPIED[case]
    s = build(tmp_path, entries)
    read = (s / rel).read_bytes()
    for _ in range(10):
        r = nested(s)
        if r.returncode == 0:
            break
        assert r.returncode == 1 and r.stdout, (r.returncode, r.stdout, r.stderr)
        for line in r.stdout.splitlines():
            if line.startswith(".chezmoidata"):
                keeps(r.stdout, s, s / line.split(" -> ")[0])
                do_step(line, s)
            else:
                follow_one_run(line, s)
        assert (s / rel).read_bytes() == read, r.stdout
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("rel,target", [(".chezmoidata.yaml", "shared/data.yaml"), (".chezmoidata", "../store")])
def test_a_root_link_to_nothing_the_guard_would_refuse_is_no_finding(out: Path, rel: str, target: str) -> None:
    (out / "shared").mkdir()
    (out / "shared" / "data.yaml").write_text("k: 1\n")
    (out.parent / "store" / "a.yaml").write_text("k: 1\n")
    shutil.rmtree(out / ".chezmoidata")
    (out / rel).symlink_to(target)
    passes(out)


@pytest.mark.parametrize("rel", [".chezmoidata/d", ".chezmoidata/.h.yaml"])
def test_a_link_chezmoi_does_not_read_in_the_root_data_folder_holds_its_target_and_says_to_unlink(
        out: Path, rel: str) -> None:
    target = out / "sub" / ".chezmoidata.yaml"
    target.parent.mkdir()
    target.write_text("k: 1\n")
    (out / rel).symlink_to(target if rel.endswith(".yaml") else target.parent)
    line = one_root_line(out, rel, target if rel.endswith(".yaml") else target.parent)
    do_step(line, out)
    assert commands(line).startswith("unlink "), line
    assert nested(out).stdout.startswith("sub/.chezmoidata.yaml ("), "listed once the link is gone"
    assert target.exists()


def test_a_target_folder_that_holds_a_relative_link_is_copied_not_moved(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/real/x", "k: 1\n"), ("source/real/.chezmoidata/a.yaml", "-> ../x")])
    shutil.rmtree(s / ".chezmoidata")
    (s / ".chezmoidata").symlink_to("real/.chezmoidata")
    line = next(x for x in nested(s).stdout.splitlines() if x.startswith(".chezmoidata -> "))
    do_step(line, s)
    assert commands(line).startswith("cp -RL "), line
    assert (s / ".chezmoidata" / "a.yaml").read_text() == "k: 1\n"


def test_a_target_inside_a_checkout_is_copied_and_the_checkout_is_left_as_it_was(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/wt/.git", "gitdir: /elsewhere\n"), ("source/wt/.chezmoidata.yaml", "k: 1\n"),
                         ("source/.chezmoidata.yaml", "-> wt/.chezmoidata.yaml")])
    before = hashes(s / "wt")
    line = one_root_line(s, ".chezmoidata.yaml", s / "wt" / ".chezmoidata.yaml")
    do_step(line, s)
    assert commands(line).startswith("cp -RL "), line
    assert hashes(s / "wt") == before and (s / ".chezmoidata.yaml").read_text() == "k: 1\n"


def test_a_chain_through_a_link_that_is_not_data_is_copied_so_that_link_keeps_its_target(
        tmp_path: Path) -> None:
    s = build(tmp_path, [("source/real/.chezmoidata.yaml", "k: 1\n"), ("source/mid", "-> real/.chezmoidata.yaml"),
                         ("source/.chezmoidata.yaml", "-> mid")])
    [line] = [x for x in nested(s).stdout.splitlines() if x.startswith(".chezmoidata.yaml -> ")]
    do_step(line, s)
    assert commands(line).startswith("cp -RL "), line
    follow_to_exit_0(s)
    assert (s / "mid").read_text() == "k: 1\n"


def test_a_shared_targets_root_step_run_first_leaves_no_link_dangling(tmp_path: Path) -> None:
    rel, entries = COPIED["a target that a nested link shares"]
    s = build(tmp_path, entries)
    [line] = [x for x in nested(s).stdout.splitlines() if x.startswith(f"{rel} -> ")]
    do_step(line, s)
    assert commands(line).startswith("cp -RL "), line
    assert (s / "sub" / rel).read_text() == "k: 1\n"
    r = nested(s)
    assert r.returncode == 1 and r.stdout, (r.stdout, r.stderr)


def test_a_link_in_a_root_data_folder_outside_the_tree_is_copied_not_moved(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/sub/.chezmoidata.yaml", "k: 1\n"), ("store/data", None)])
    shutil.rmtree(s / ".chezmoidata")
    (s / ".chezmoidata").symlink_to("../store/data")
    (s / ".chezmoidata" / "a.yaml").symlink_to(s / "sub" / ".chezmoidata.yaml")
    line = one_root_line(s, ".chezmoidata/a.yaml", s / "sub" / ".chezmoidata.yaml")
    do_step(line, s)
    assert commands(line).startswith("cp -RL "), line
    assert (s / "sub" / ".chezmoidata.yaml").read_text() == "k: 1\n"
    assert (s / ".chezmoidata" / "a.yaml").read_text() == "k: 1\n"


def test_a_root_line_waits_for_a_link_whose_target_holds_the_root_link(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/other/.chezmoidata.yaml", "k: 1\n"),
                         ("source/.chezmoidata.yaml", "-> other/.chezmoidata.yaml"), ("source/sub/.chezmoidata", "-> ..")])
    r = nested(s)
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/.chezmoidata -> "), r.stdout
    follow_one_run(r.stdout, s)
    do_step(one_root_line(s, ".chezmoidata.yaml", s / "other" / ".chezmoidata.yaml"), s)
    passes(s)


def test_the_copy_step_overwrites_no_file_that_is_already_there(tmp_path: Path) -> None:
    rel, entries = COPIED["a target that a nested link shares"]
    s = build(tmp_path, entries + [("source/.chezmoidata.yaml.copy", "mine\n")])
    r = nested(s)
    [line] = [x for x in r.stdout.splitlines() if x.startswith(f"{rel} -> ")]
    do_step(line, s)
    assert (s / ".chezmoidata.yaml.copy").read_text() == "mine\n" and (s / rel).read_text() == "k: 1\n"


def test_links_that_go_round_through_the_root_data_folder_still_print_a_line(tmp_path: Path) -> None:
    s = build(tmp_path, [("source/.chezmoidata/a", "-> ../f"), ("source/f/.chezmoidata.yaml", "-> ../g"),
                         ("source/g/.chezmoidata", "-> ../.chezmoidata")])
    r = nested(s)
    assert r.returncode == 1 and r.stdout, (r.stdout, r.stderr)
    for _ in range(10):
        r = nested(s)
        if r.returncode == 0:
            break
        assert r.stdout, r.stderr
        follow_one_run(r.stdout, s)
    assert r.returncode == 0 and (s / ".chezmoidata" / "grants.yaml").is_file(), r.stdout


# A link to a folder above the source holds the whole tree. Some line must still be printed, and doing
# what is printed must reach exit 0 without removing a file a link read.
ABOVE = {
    "the root folder": [(".chezmoidata", "..")],
    "a root format name": [(".chezmoidata.yaml", "..")],
    "a nested folder link": [("sub/.chezmoidata", "../..")],
    "root and nested": [(".chezmoidata", ".."), ("sub/.chezmoidata", "../..")],
    "a format name and nested": [(".chezmoidata.yaml", ".."), ("sub/.chezmoidata", "../..")],
    "the root folder is the source": [(".chezmoidata", ".")],
}


@pytest.mark.parametrize("case", sorted(ABOVE))
def test_a_link_to_a_folder_above_the_source_leaves_something_to_act_on(tmp_path: Path, case: str) -> None:
    s = tmp_path / "a" / "b" / "source"
    (s / "sub").mkdir(parents=True)
    (s / "other").mkdir()
    (s / "other" / ".chezmoidata.yaml").write_text("k: 1\n")
    for rel, target in ABOVE[case]:
        (s / rel).symlink_to(target)
    for _ in range(10):
        r = nested(s)
        if r.returncode == 0:
            break
        assert r.returncode == 1 and r.stdout, (r.returncode, r.stdout, r.stderr)
        if any(" -> " in line for line in r.stdout.splitlines()):
            assert (s / "other" / ".chezmoidata.yaml").is_file()
            assert not removals(r.stdout, s), r.stdout
        follow_one_run(r.stdout, s)
    assert r.returncode == 0, r.stdout


@needs_chezmoi
@pytest.mark.parametrize("kind", ["file", "folder", "inner"])
def test_chezmoi_renders_the_same_before_and_after_a_root_links_step(crig: Rig, kind: str) -> None:
    (crig.src / ".chezmoidata.yaml").unlink()
    nested_dir = crig.src / "sub" / ".chezmoidata"
    nested_dir.mkdir(parents=True)
    (crig.src / "dot_probe.tmpl").write_text("{{ .extra }}")
    if kind == "file":
        (nested_dir.parent / ".chezmoidata.yaml").write_text("extra: x\n")
        (crig.src / ".chezmoidata.yaml").symlink_to("sub/.chezmoidata.yaml")
    else:
        (nested_dir / "a.yaml").write_text("extra: x\n")
        if kind == "folder":
            (crig.src / ".chezmoidata").symlink_to("sub/.chezmoidata")
        else:
            (crig.src / ".chezmoidata").mkdir()
            (crig.src / ".chezmoidata" / "a.yaml").symlink_to("../sub/.chezmoidata/a.yaml")
    assert crig.cat() == (0, "x")
    r = nested(crig.src)
    do_step(r.stdout.splitlines()[0], crig.src)
    passes(crig.src)
    assert crig.cat() == (0, "x")


# --- a link anywhere else in the checkout that reaches nested data ----------------------------------
# A template, the ignore list or any other file can be a link to nested data. The guard listed the target
# for removal, and removing it loses what the link reads.

def one_step(line: str) -> str | None:
    found = [c for c in line.split("`")[1::2] if c.startswith(("unlink ", "cp ", "mv "))]
    return found[0] if found else None


def follow_to_exit_0(s: Path, source: Path | None = None) -> list:
    """Run one step at a time, as a reader would, and remove the listed files once no step is left. Returns
    every run's output."""
    source = source or s
    runs = []
    for _ in range(20):
        r = nested(s)
        runs.append(r.stdout)
        if r.returncode == 0:
            return runs
        assert r.returncode == 1 and r.stdout, (r.returncode, r.stdout, r.stderr)
        steps = [c for c in map(one_step, r.stdout.splitlines()) if c]
        if steps:
            subprocess.run(["sh", "-ec", steps[0]], cwd=source, check=True)
            continue
        for line in r.stdout.splitlines():
            assert " -> " not in line.split(" (")[0], "a link line with no step: " + line
            victim = source / line.split(" (")[0]
            shutil.rmtree(victim) if victim.is_dir() else victim.unlink()
    raise AssertionError("no exit 0 after 20 runs:\n" + "\n".join(runs))


LINKERS = [".chezmoitemplates/t", ".chezmoiignore", ".chezmoiscripts/run_a.sh", ".chezmoiexternal.toml",
           ".chezmoiexternals/a.toml", ".chezmoiremove", ".chezmoi.toml.tmpl", ".chezmoiversion", "dot_file",
           "sub2/dot_file", ".claude/notes"]


@pytest.mark.parametrize("style", ["relative", "absolute"])
@pytest.mark.parametrize("linker", LINKERS)
def test_a_link_to_nested_data_holds_it_and_the_steps_keep_what_the_link_reads(
        out: Path, linker: str, style: str) -> None:
    target = out / "sub" / ".chezmoidata.yaml"
    target.parent.mkdir()
    target.write_text("kept: 1\n")
    link = out / linker
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(os.path.relpath(target, link.parent) if style == "relative" else target)
    r = nested(out)
    assert r.returncode == 1, (r.stdout, r.stderr)
    [line] = r.stdout.splitlines()
    assert line.startswith(f"{linker} -> {os.path.realpath(target)} (") and "keep its target" in line, line
    follow_to_exit_0(out)
    assert link.read_text() == "kept: 1\n"


def test_a_link_in_the_checkout_above_a_chezmoiroot_holds_its_target(tmp_path: Path) -> None:
    s = tmp_path / "source"
    (s / "home" / "sub").mkdir(parents=True)
    (s / "home" / "sub" / ".chezmoidata.yaml").write_text("home\n")
    (s / ".chezmoiroot").symlink_to("home/sub/.chezmoidata.yaml")
    r = nested(s)
    [line] = r.stdout.splitlines()
    assert line.startswith("../.chezmoiroot -> ") and "keep its target" in line, line
    runs = follow_to_exit_0(s, s / "home")
    assert (s / ".chezmoiroot").read_text() == "home\n"
    assert any("../.chezmoiroot holds a copy" in text for text in runs), runs


@pytest.mark.parametrize("chain", [
    [(".chezmoitemplates/t", "../one"), ("one", "two"), ("two", "sub/.chezmoidata.yaml")],
    [(".chezmoiignore", "dirlink/.chezmoidata.yaml"), ("dirlink", "sub")],
    [(".chezmoitemplates/a", "../sub/.chezmoidata.yaml"), (".chezmoiignore", "sub/.chezmoidata.yaml")],
])
def test_links_through_a_chain_keep_what_they_read(out: Path, chain: list) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    for rel, target in chain:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).symlink_to(target)
    r = nested(out)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert all(" -> " in line.split(" (")[0] for line in r.stdout.splitlines()), r.stdout
    follow_to_exit_0(out)
    for rel, _ in chain:
        if rel.startswith(".chezmoi"):
            assert (out / rel).read_text() == "kept: 1\n", rel


@pytest.mark.parametrize("data", [".chezmoidata.yaml", ".chezmoidata/a.yaml", "deep/.chezmoidata.toml"])
@pytest.mark.parametrize("linker", [".chezmoitemplates/d", "shortcut"])
def test_a_link_to_a_folder_that_holds_data_keeps_the_data_and_says_what_to_repair(
        out: Path, linker: str, data: str) -> None:
    target = out / "sub" / data
    target.parent.mkdir(parents=True)
    target.write_text("kept: 1\n")
    (out / "sub" / "other").write_text("o\n")
    link = out / linker
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(os.path.relpath(out / "sub", link.parent))
    r = nested(out)
    [line] = r.stdout.splitlines()
    assert line.startswith(f"{linker} -> ") and "keep its target" in line and "repair" in line, line
    follow_to_exit_0(out)
    kept = [p for p in (out / "sub").rglob("*") if p.is_file() and p.read_text() == "kept: 1\n"]
    assert len(kept) == 1 and (link / kept[0].relative_to(out / "sub")).read_text() == "kept: 1\n"
    rel = kept[0].relative_to(out / "sub")
    assert f"{linker}/{rel.parent if rel.parent.name.startswith('.kept-') else rel}" in line, line


def test_a_link_to_a_data_folder_keeps_what_it_reads(out: Path) -> None:
    (out / "sub" / ".chezmoidata").mkdir(parents=True)
    (out / "sub" / ".chezmoidata" / "a.yaml").write_text("kept: 1\n")
    (out / ".chezmoitemplates").mkdir()
    (out / ".chezmoitemplates" / "d").symlink_to("../sub/.chezmoidata")
    follow_to_exit_0(out)
    assert (out / ".chezmoitemplates" / "d" / "a.yaml").read_text() == "kept: 1\n"


def test_a_folder_link_waits_until_no_file_link_reaches_the_data(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / ".chezmoiignore").symlink_to("sub/.chezmoidata.yaml")
    (out / "shortcut").symlink_to("sub")
    (out / ".chezmoidata.toml").symlink_to("sub/.chezmoidata.yaml")
    follow_to_exit_0(out)
    assert (out / ".chezmoiignore").read_text() == "kept: 1\n"
    assert (out / ".chezmoidata.toml").read_text() == "kept: 1\n"


def test_a_link_inside_a_checkout_that_reaches_data_outside_it_holds_it_and_prints_no_step(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / "wt").mkdir()
    (out / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    (out / "wt" / "lnk").symlink_to("../sub/.chezmoidata.yaml")
    r = nested(out)
    [line] = r.stdout.splitlines()
    assert line.startswith("wt/lnk -> ") and "git worktree move" in line and one_step(line) is None, line


def test_a_loop_of_links_holds_nothing_and_stops_nothing(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("k: 1\n")
    (out / "a").symlink_to("b")
    (out / "b").symlink_to("a")
    (out / "dangling").symlink_to("sub/none")
    r = nested(out)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert r.stdout.splitlines() == ["sub/.chezmoidata.yaml (the checkout has no .chezmoidata.yaml)"]


def test_the_root_lines_step_leaves_a_template_link_to_the_same_data_whole(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / ".chezmoidata.yaml").symlink_to("sub/.chezmoidata.yaml")
    (out / ".chezmoitemplates").mkdir()
    (out / ".chezmoitemplates" / "t").symlink_to("../sub/.chezmoidata.yaml")
    r = nested(out)
    [root] = [x for x in r.stdout.splitlines() if x.startswith(".chezmoidata.yaml -> ")]
    do_step(root, out)
    assert (out / ".chezmoitemplates" / "t").read_text() == "kept: 1\n"


def test_the_run_after_a_copy_says_which_file_holds_the_data(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / "sub2").mkdir()
    (out / "sub2" / ".chezmoidata.yaml").symlink_to("../sub/.chezmoidata.yaml")
    (out / ".chezmoidata.yaml").symlink_to("sub/.chezmoidata.yaml")
    [root] = [x for x in nested(out).stdout.splitlines() if x.startswith(".chezmoidata.yaml -> ")]
    do_step(root, out)
    [line] = nested(out).stdout.splitlines()
    subprocess.run(printed_command(line, "unlink"), cwd=out, check=True)
    [line] = nested(out).stdout.splitlines()
    assert line.startswith("sub/.chezmoidata.yaml (") and "(.chezmoidata.yaml holds a copy of this data; " in line, line


def test_a_folder_link_through_a_data_folder_link_is_copied_and_both_are_ended(out: Path) -> None:
    (out / "store").mkdir()
    (out / "store" / "a.yaml").write_text("kept: 1\n")
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata").symlink_to("../store")
    (out / "shortcut").symlink_to("sub/.chezmoidata")
    follow_to_exit_0(out)
    assert (out / "shortcut" / "a.yaml").read_text() == "kept: 1\n"


def test_a_folder_link_into_data_that_holds_data_names_gets_no_step(out: Path) -> None:
    (out / "sub" / ".chezmoidata" / "x").mkdir(parents=True)
    (out / "sub" / ".chezmoidata" / "x" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / "shortcut").symlink_to("sub/.chezmoidata")
    r = nested(out)
    [line] = r.stdout.splitlines()
    assert line.startswith("shortcut -> ") and "by hand" in line and one_step(line) is None, line


def test_a_link_inside_nested_data_is_unlinked_not_copied(out: Path) -> None:
    (out / "sub" / ".chezmoidata").mkdir(parents=True)
    (out / "other" / ".chezmoidata").mkdir(parents=True)
    (out / "other" / ".chezmoidata" / "a.yaml").write_text("kept: 1\n")
    (out / "sub" / ".chezmoidata" / "lnk").symlink_to("../../other/.chezmoidata")
    r = nested(out)
    [line] = r.stdout.splitlines()
    assert line.startswith("sub/.chezmoidata/lnk -> ") and one_step(line) == "unlink sub/.chezmoidata/lnk", line


def test_a_rename_names_each_other_link_it_leaves_to_repoint(out: Path) -> None:
    (out / "sub" / "x").mkdir(parents=True)
    (out / "sub" / ".chezmoidata.yaml").write_text("kept: 1\n")
    (out / "one").symlink_to("sub")
    (out / "two").symlink_to("sub")
    r = nested(out)
    lines = r.stdout.splitlines()
    assert [x.split(" -> ")[0] for x in lines] == ["one", "two"], r.stdout
    assert "Repoint two too" in lines[0] and "Repoint one too" in lines[1], r.stdout
    follow_to_exit_0(out)
    assert (out / "two" / ".kept-chezmoidata.yaml").read_text() == "kept: 1\n"


@pytest.mark.parametrize("hop", [".chezmoidata/hop", ".chezmoitemplates/.chezmoidata"])
def test_a_link_that_another_goes_through_is_not_unlinked_first(out: Path, hop: str) -> None:
    (out / "sub").mkdir()
    (out / "sub" / ".chezmoidata.toml").write_text("kept = 1\n")
    (out / hop).parent.mkdir(exist_ok=True)
    (out / hop).symlink_to("../sub/.chezmoidata.toml")
    (out / ".chezmoiignore").symlink_to(hop)
    [line] = [x for x in nested(out).stdout.splitlines() if x.startswith(f"{hop} -> ")]
    assert one_step(line) is None and ".chezmoiignore" in line, line
    follow_to_exit_0(out)
    assert (out / ".chezmoiignore").read_text() == "kept = 1\n"


def test_a_data_link_through_an_outside_link_is_unlinked_before_it(out: Path) -> None:
    (out / "sub").mkdir()
    (out / "sub" / "f").symlink_to(".")
    (out / "sub" / ".chezmoidata.yaml").symlink_to("f")
    (out / "sub" / "a.yaml").write_text("kept: 1\n")
    follow_to_exit_0(out)


@needs_chezmoi
@pytest.mark.parametrize("kind", ["template", "ignore"])
def test_chezmoi_renders_the_same_before_and_after_the_steps_for_a_link(crig: Rig, kind: str) -> None:
    (crig.src / "sub").mkdir()
    (crig.src / "sub" / ".chezmoidata.yaml").write_text("who: nested\n")
    if kind == "template":
        (crig.src / ".chezmoitemplates").mkdir()
        (crig.src / ".chezmoitemplates" / "t").symlink_to("../sub/.chezmoidata.yaml")
        (crig.src / "dot_probe.tmpl").write_text('{{ template "t" . }}')
    else:
        (crig.src / ".chezmoiignore").symlink_to("sub/.chezmoidata.yaml")
        (crig.src / "dot_probe.tmpl").write_text('{{ include ".chezmoiignore" }}')
    before = crig.cat()
    assert before == (0, "who: nested\n")
    follow_to_exit_0(crig.src)
    assert crig.cat() == before


# --- the texts ---------------------------------------------------------------------------------------

def flat(text: str) -> str:
    return " ".join(text.split())


def test_the_shadowing_docstring_says_which_dot_files_in_a_data_folder_chezmoi_ignores() -> None:
    text = flat(TOOL.read_text())
    assert "a dot file in `.chezmoidata/`)" not in text
    assert "a dot file in `.chezmoidata/` whose first dot-led part does not start with `.chezmoi`" in text


def changelog_entry(marker: str) -> str:
    text = (HERE.parent / "CHANGELOG.md").read_text()
    for part in text.split("\n## ")[1:]:
        head, _, body = part.partition("\n")
        if marker in head:
            return body.split("\n---")[0]
    raise AssertionError("no CHANGELOG entry whose heading names " + marker)


def test_no_sentence_in_the_nested_data_guard_entry_runs_over_25_words() -> None:
    import re
    body = changelog_entry("the nested-data guard closes three gaps")
    long = []
    for para in re.split(r"\n\s*\n|\n\s*- ", body):
        for sentence in re.split(r"(?<=[.?!])[\"`)]*\s+(?=[A-Z*`\"(])", flat(para)):
            if len(sentence.split()) > 25:
                long.append((len(sentence.split()), sentence[:80]))
    assert long == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
