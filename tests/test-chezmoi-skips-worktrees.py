#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Pins what the nested-data guard (`shadowing_data` in tests/apply-suites.py) relies on: the chezmoi
on this machine does not read a worktree below a dot folder when it lists or renders targets.

The guard no longer refuses a worktree under `.claude/worktrees/` or `.worktrees/`, because chezmoi's
apply path (`managed`, `cat`, `diff`, `apply`) enters no dot folder but `.chezmoidata`,
`.chezmoiexternals`, `.chezmoiscripts` and `.chezmoitemplates` (measured on v2.74.2). If an upgrade changes that, this suite fails before the apply it
would have corrupted. `pre` runs it, so each machine tests its own chezmoi before each apply.

Held, in a source fixture under $TMPDIR whose `.claude/worktrees/w/` and `.worktrees/w/` each hold a
differing `.chezmoidata.yaml` and `.chezmoidata/` file, a `.chezmoitemplates/` template, a
`.chezmoiscripts/` script, a `.chezmoiremove` naming a file that exists in the destination, a
`.chezmoiexternal.toml` and a `dot_` file:
* `chezmoi managed` lists no path of a worktree, and lists the root's own targets;
* `chezmoi cat` of a root template renders the root's value, and of a root template that calls the
  template `t` (the worktree's own `t` differs) renders the root's `t`;
* `chezmoi diff` shows no removal from a worktree's `.chezmoiremove`; positive control: a
  `.chezmoiremove` in a plain folder does show its removal, so a `diff` that read none would not pass;
* positive control: a differing `sub/.chezmoidata.yaml` at the fixture's root changes what `cat`
  renders, so a `cat` that ignored every nested file would not pass;
* each data form alone, in `.worktrees/ci-x/file/` (a `.chezmoidata.yaml`) and `.worktrees/ci-x/dir/` (a
  `.chezmoidata/` folder): `cat` of a template that tests for each key renders `file=root dir=root`,
  while `data` lists both keys and `execute-template` renders `file=worktree dir=worktree` (measured on
  v2.74.2);
* `chezmoi data` and `execute-template` DO read a worktree's data (why the guard's reasoning still
  holds for a suite). Should an upgrade stop that, one line says so and the test still passes.

Only `managed`, `cat`, `diff`, `data` and `execute-template` run, never `apply`; config, state, cache,
home and destination are all inside the fixture. The suite prints the chezmoi version it ran with.

Two ways to run it. Under pytest (`python3 tests/apply-suites.py run test-chezmoi-skips-worktrees.py`).
And `python3 tests/test-chezmoi-skips-worktrees.py --plain`, which needs only python3 and chezmoi, no uv
and no pytest: `pre` (tests/apply-suites.py) runs it before it looks for the other tools the suites
need, so a machine missing one of them still tests its chezmoi before the apply. Exit 0 when every check
holds, 1 when one fails (the failure on stderr), 2 when chezmoi is not installed. Both ways run the
same functions.
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

try:
    import pytest
except ImportError:  # --plain: no pytest needed
    pytest = None

CHEZMOI = shutil.which("chezmoi")
# The dot folders a worktree lives in. A chezmoi that stopped pruning them reads what a plain folder's
# worktree gets read; replacing these names with "claude/worktrees" and "wt" in a scratch copy shows
# the suite fails then (`managed` lists the worktree, `cat` renders its data, `diff` shows its removal).
WORKTREE_PARENTS = (".claude/worktrees", ".worktrees")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class Rig:
    """The fixture's source and home, and one way to run chezmoi in it."""

    def __init__(self, root: Path):
        self.root = root
        self.src, self.home = root / "source", root / "home"
        self.home.mkdir()
        src = self.src
        write(src / ".chezmoidata.yaml", "who: root\nlist: [a, b]\n")
        write(src / "dot_probe.tmpl", "{{ .who }}")
        write(src / "dot_rootfile", "root\n")
        write(src / ".chezmoitemplates" / "t", "root")
        write(src / "dot_calls.tmpl", '{{ template "t" . }}')
        write(src / "plain" / ".chezmoiremove", ".victim\n")
        write(self.home / "plain" / ".victim", "x\n")
        for parent in WORKTREE_PARENTS:
            wt = src / parent / "w"
            write(wt / ".chezmoidata.yaml", "who: worktree\nlist: [z]\n")
            write(wt / ".chezmoidata" / "extra.yaml", "who: worktree-dir\n")
            write(wt / ".chezmoitemplates" / "t", "worktree")
            write(wt / ".chezmoiscripts" / "run_once_wt.sh", "#!/bin/sh\necho worktree\n")
            write(wt / ".chezmoiremove", ".victim\n")
            write(self.home / parent / "w" / ".victim", "x\n")
            write(wt / ".chezmoiexternal.toml", '[".wtext"]\n    type = "file"\n    url = "file:///nonexistent"\n')
            write(wt / "dot_wtfile", "worktree\n")
        # One worktree per data form, each with a key of its own, so that a chezmoi that read only one
        # form still fails: a `.chezmoidata.yaml` file, and a file in a `.chezmoidata/` folder.
        write(src / "dot_forms.tmpl",
              'file={{ if hasKey . "ci_file" }}worktree{{ else }}root{{ end }}'
              ' dir={{ if hasKey . "ci_dir" }}worktree{{ else }}root{{ end }}')
        write(src / WORKTREE_PARENTS[1] / "ci-x" / "file" / ".chezmoidata.yaml", "ci_file: x\n")
        write(src / WORKTREE_PARENTS[1] / "ci-x" / "dir" / ".chezmoidata" / "f.yaml", "ci_dir: x\n")
        write(root / "c.toml", "")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CHEZMOI")}
        self.env.update(HOME=str(self.home), XDG_CONFIG_HOME=str(root / "xdg-config"),
                        XDG_DATA_HOME=str(root / "xdg-data"), XDG_CACHE_HOME=str(root / "xdg-cache"),
                        XDG_STATE_HOME=str(root / "xdg-state"))

    def __call__(self, *args, stdin=None):
        done = subprocess.run(
            [CHEZMOI, "--config", str(self.root / "c.toml"), "--source", str(self.src), "--destination",
             str(self.home), "--persistent-state", str(self.root / "state.db"), "--cache",
             str(self.root / "cache"), "--refresh-externals=never", "--no-tty", *args],
            env=self.env, input=stdin, capture_output=True, universal_newlines=True, timeout=60,
            stdin=None if stdin else subprocess.DEVNULL)
        assert done.returncode == 0, done.stderr
        return done.stdout


def test_the_version_this_machine_ran(rig, capsys):
    version = subprocess.run([CHEZMOI, "--version"], capture_output=True, universal_newlines=True).stdout.strip()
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


def test_cat_renders_the_roots_template_t_not_the_worktrees(rig):
    """The root template calls `t`; each worktree holds a `t` that says otherwise."""
    assert rig("cat", str(rig.home / ".calls")) == "root"


def test_cat_ignores_each_data_form_in_a_worktree(rig):
    """`.worktrees/ci-x/file/` holds only a `.chezmoidata.yaml`, `.worktrees/ci-x/dir/` only a
    `.chezmoidata/` folder. Measured on v2.74.2: `cat` renders `file=root dir=root`."""
    assert rig("cat", str(rig.home / ".forms")) == "file=root dir=root"


def test_data_reads_each_data_form_in_a_worktree(rig, capsys):
    """Measured on v2.74.2, `data` lists `ci_file` and `ci_dir`, so the control is a chezmoi that does
    read a worktree, against which the `cat` check above could fail. Should an upgrade stop that,
    one line says so and the test still passes."""
    data = json.loads(rig("data", "--format=json"))
    missing = [k for k in ("ci_file", "ci_dir") if k not in data]
    if missing:
        with capsys.disabled():
            print(f"\nchezmoi-skips-worktrees: NOTE `data` no longer reads {missing} from a worktree.")
    else:
        assert data["ci_file"] == data["ci_dir"] == "x"


def test_diff_shows_no_removal_from_a_worktrees_chezmoiremove(rig):
    """A .chezmoiremove removes a file from the destination, and each worktree's names one that
    exists there. Positive control: the plain folder's own `.chezmoiremove` does show its removal."""
    diff = rig("diff", "--no-pager", "--exclude=externals")
    assert "plain/.victim" in diff, f"the control shows no removal, so this diff could not fail: {diff}"
    stray = [p for p in WORKTREE_PARENTS if f"{p}/w/.victim" in diff]
    assert not stray, f"chezmoi reads a worktree's .chezmoiremove, so an apply would delete from it: {stray}"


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


class _NoCapture:
    def disabled(self):
        return contextlib.nullcontext()


def run_plain() -> int:
    """Every test_ function above, one after another, each with a new fixture under a temp folder."""
    if CHEZMOI is None:
        print("chezmoi-skips-worktrees: chezmoi is not installed", file=sys.stderr)
        return 2
    failed = 0
    for name, fn in [(n, f) for n, f in sorted(globals().items(), key=lambda kv: _order(kv[1]))
                     if n.startswith("test_") and callable(f)]:
        with tempfile.TemporaryDirectory(prefix="chezmoi-skips-worktrees-") as tmp:
            try:
                fn(*[Rig(Path(tmp)) if a == "rig" else _NoCapture()
                     for a in fn.__code__.co_varnames[:fn.__code__.co_argcount]])
            except Exception:  # noqa: BLE001 -- every failure is reported, then the exit code says it
                failed += 1
                print(f"chezmoi-skips-worktrees: FAIL {name}\n{traceback.format_exc()}", file=sys.stderr)
    return 1 if failed else 0


def _order(fn) -> int:
    code = getattr(fn, "__code__", None)
    return code.co_firstlineno if code else 0


if pytest is not None:
    pytestmark = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")

    @pytest.fixture(scope="module")
    def rig(tmp_path_factory):
        return Rig(tmp_path_factory.mktemp("pin"))


if __name__ == "__main__":
    if sys.argv[1:] == ["--plain"]:
        sys.exit(run_plain())
    sys.exit(pytest.main([__file__, "-q"]))
