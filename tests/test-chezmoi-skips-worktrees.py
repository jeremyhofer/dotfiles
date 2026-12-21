#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Pins what the nested-data guard (`shadowing_data` in tests/apply-suites.py) relies on: the chezmoi
on this machine does not read a worktree below a dot folder when it lists or renders targets.

The guard no longer refuses a worktree under `.claude/worktrees/` or `.worktrees/`, because chezmoi's
apply path (`managed`, `cat`, `diff`, `apply`) enters no dot folder whose name does not start with
`.chezmoi` (measured on v2.74.2). If an upgrade changes that, this suite fails before the apply it
would have corrupted. `pre` runs it, so each machine tests its own chezmoi before each apply.

Held, in a source fixture under $TMPDIR whose `.claude/worktrees/w/` and `.worktrees/w/` each hold a
differing `.chezmoidata.yaml` and `.chezmoidata/` file, a `.chezmoitemplates/` template, a
`.chezmoiscripts/` script, a `.chezmoiremove`, a `.chezmoiexternal.toml` and a `dot_` file:
* `chezmoi managed` lists no path of a worktree, and lists the root's own targets;
* `chezmoi cat` of a root template renders the root's value;
* positive control: a differing `sub/.chezmoidata.yaml` at the fixture's root changes what `cat`
  renders, so a `cat` that ignored every nested file would not pass;
* `chezmoi data` and `execute-template` DO read a worktree's data (why the guard's reasoning still
  holds for a suite). Should an upgrade stop that, one line says so and the test still passes.

Only `managed`, `cat`, `data` and `execute-template` run, never `apply`; config, state, cache, home and
destination are all inside the fixture. The suite prints the chezmoi version it ran with.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CHEZMOI = shutil.which("chezmoi")
# The dot folders a worktree lives in. A chezmoi that stopped pruning them reads what a plain folder's
# worktree gets read; replacing these names with "claude/worktrees" and "wt" in a scratch copy shows
# the suite fails then (`managed` lists the worktree, `cat` renders its data).
WORKTREE_PARENTS = (".claude/worktrees", ".worktrees")

pytestmark = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    root = tmp_path_factory.mktemp("pin")
    src, home = root / "source", root / "home"
    home.mkdir()
    write(src / ".chezmoidata.yaml", "who: root\nlist: [a, b]\n")
    write(src / "dot_probe.tmpl", "{{ .who }}")
    write(src / "dot_rootfile", "root\n")
    write(src / ".chezmoitemplates" / "t", "root")
    for parent in WORKTREE_PARENTS:
        wt = src / parent / "w"
        write(wt / ".chezmoidata.yaml", "who: worktree\nlist: [z]\n")
        write(wt / ".chezmoidata" / "extra.yaml", "who: worktree-dir\n")
        write(wt / ".chezmoitemplates" / "t", "worktree")
        write(wt / ".chezmoiscripts" / "run_once_wt.sh", "#!/bin/sh\necho worktree\n")
        write(wt / ".chezmoiremove", ".rootfile\n")
        write(wt / ".chezmoiexternal.toml", '[".wtext"]\n    type = "file"\n    url = "file:///nonexistent"\n')
        write(wt / "dot_wtfile", "worktree\n")
    write(root / "c.toml", "")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CHEZMOI")}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(root / "xdg-config"), XDG_DATA_HOME=str(root / "xdg-data"),
               XDG_CACHE_HOME=str(root / "xdg-cache"), XDG_STATE_HOME=str(root / "xdg-state"))

    def run(*args, source=src, stdin=None):
        done = subprocess.run(
            [CHEZMOI, "--config", str(root / "c.toml"), "--source", str(source), "--destination", str(home),
             "--persistent-state", str(root / "state.db"), "--cache", str(root / "cache"),
             "--refresh-externals=never", "--no-tty", *args],
            env=env, input=stdin, capture_output=True, text=True, timeout=60, stdin=None if stdin else subprocess.DEVNULL)
        assert done.returncode == 0, done.stderr
        return done.stdout

    run.src, run.home, run.root = src, home, root
    return run


def test_the_version_this_machine_ran(rig, capsys):
    version = subprocess.run([CHEZMOI, "--version"], capture_output=True, text=True).stdout.strip()
    with capsys.disabled():
        print(f"\nchezmoi-skips-worktrees: ran with {version}")
    assert version


def test_managed_lists_no_worktree_path(rig):
    listed = rig("managed", "--include=all", "--path-style=relative").splitlines()
    assert ".probe" in listed and ".rootfile" in listed, f"the root's targets are missing: {listed}"
    stray = [p for p in listed if "wtfile" in p or "worktree" in p or "wtext" in p or "run_once_wt" in p]
    assert not stray, f"chezmoi lists a worktree's path, so an apply would deploy it: {stray}"


def test_cat_renders_the_roots_value(rig):
    assert rig("cat", str(rig.home / ".probe")) == "root"


def test_a_nested_data_file_at_the_root_changes_cat(rig):
    """Positive control: chezmoi does read data below a plain folder, so the checks above could fail."""
    nested = rig.src / "sub" / ".chezmoidata.yaml"
    write(nested, "who: sub\n")
    try:
        assert rig("cat", str(rig.home / ".probe")) == "sub"
    finally:
        nested.unlink()
        nested.parent.rmdir()


def test_data_and_execute_template_do_read_a_worktrees_data(rig, capsys):
    data = json.loads(rig("data", "--format=json"))
    template = rig("execute-template", stdin="{{ .who }}")
    if data.get("who") == "root" or template == "root":
        with capsys.disabled():
            print("\nchezmoi-skips-worktrees: NOTE `data` or `execute-template` no longer reads a"
                  " worktree's data on this chezmoi; a suite's render is now safe from one without a copy.")
    else:
        assert data["who"].startswith("worktree") and template.startswith("worktree")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
