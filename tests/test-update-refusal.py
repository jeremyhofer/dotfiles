#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the hook that refuses `chezmoi update` (.chezmoi.toml.tmpl, hooks.read-source-state.pre).

Run: python3 tests/apply-suites.py run suite-update-refusal
 or: uv run --script tests/test-update-refusal.py [-k <pattern>]

`chezmoi update` pulls and applies in one command, and runs no `apply` hook. It does read the source
state after the pull, so a hook there can refuse it. No case here runs `update` or `apply`: the
rendered hook is run by itself with CHEZMOI_COMMAND set, and chezmoi runs it through `diff` and
`cat` in a scratch tree with its own HOME, config, state and cache.

What is held:

* With CHEZMOI_COMMAND=update the hook exits non-zero and names the two steps; with any other value,
  or none, it exits 0 and prints nothing.
* `diff` and `cat` give the same output and status with the hook and without it.
* chezmoi does run the hook at a read: the same hook, matching `diff` in place of `update`, stops it.
* The hook needs no file of the checkout and nothing from PATH, so neither a checkout older than the
  config nor a bare PATH blocks a command.
"""
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")
HEADER = "[hooks.read-source-state.pre]\n"
STEPS = ("chezmoi update --apply=false", "chezmoi apply")

pytestmark = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi is not installed")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> str:
    """The config `chezmoi init` would write from the checkout's template."""
    tmp = tmp_path_factory.mktemp("render")
    old = tmp / "old.toml"
    old.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n')
    with open(ROOT / ".chezmoi.toml.tmpl") as template:
        return subprocess.run([CHEZMOI, "--config", str(old), "--source", str(chezmoi_source(ROOT)),
                               "--persistent-state", str(tmp / "state.db"), "execute-template",
                               "--init", "--no-tty"], stdin=template, capture_output=True, text=True,
                              check=True).stdout


def hook_of(config: str) -> list[str]:
    hook = tomllib.loads(config).get("hooks", {}).get("read-source-state", {}).get("pre")
    assert hook is not None, "the rendered config has no hooks.read-source-state.pre"
    return [hook["command"], *hook["args"]]


def without_hook(config: str) -> str:
    """CONFIG with the hook's table cut off; it is the last table the template writes."""
    assert config.count(HEADER) == 1, config
    cut = config[:config.index(HEADER)]
    assert "read-source-state" not in tomllib.loads(cut)["hooks"]
    return cut


def run_hook(config: str, command: str | None) -> subprocess.CompletedProcess:
    env = {} if command is None else {"CHEZMOI_COMMAND": command}
    return subprocess.run(hook_of(config), env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=30)


def test_the_hook_refuses_update_and_names_the_two_steps(rendered):
    out = run_hook(rendered, "update")
    assert out.returncode != 0
    lines = [line.strip() for line in out.stderr.splitlines()]
    assert [line for line in lines if line in STEPS] == list(STEPS), out.stderr


@pytest.mark.parametrize("command", [None, "", "apply", "diff", "cat", "status", "init", "upgrade",
                                     "update-x", "data"])
def test_the_hook_is_silent_for_every_other_command(rendered, command):
    out = run_hook(rendered, command)
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")


class Tree:
    """A scratch source and destination, with their own HOME, config, state and cache."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        for name in ("home", "source", "cache", "bin"):
            (tmp / name).mkdir()
        (tmp / "source" / "dot_example").write_text("from the source\n")
        (tmp / "home" / ".example").write_text("on the machine\n")

    def chezmoi(self, config: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        (self.tmp / "chezmoi.toml").write_text(config)
        base = {k: v for k, v in os.environ.items()
                if not k.startswith(("CHEZMOI", "XDG_", "GIT_"))}
        base.update(HOME=str(self.tmp / "home"), **env)
        return subprocess.run(
            [CHEZMOI, "--config", str(self.tmp / "chezmoi.toml"),
             "--source", str(self.tmp / "source"), "--destination", str(self.tmp / "home"),
             "--persistent-state", str(self.tmp / "state.db"), "--cache", str(self.tmp / "cache"),
             "--no-tty", "--no-pager", "--color=false", *args],
            env=base, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)


@pytest.fixture
def tree(tmp_path) -> Tree:
    return Tree(tmp_path)


def outcome(out: subprocess.CompletedProcess) -> tuple:
    return out.returncode, out.stdout, out.stderr


@pytest.mark.parametrize("args", [("diff",), ("cat", ".example")])
def test_a_read_is_the_same_with_the_hook_and_without_it(rendered, tree, args):
    args = tuple(str(tree.tmp / "home" / a) if a.startswith(".") else a for a in args)
    with_it = tree.chezmoi(rendered, *args)
    assert with_it.returncode == 0 and "from the source" in with_it.stdout, with_it.stderr
    assert outcome(with_it) == outcome(tree.chezmoi(without_hook(rendered), *args))


def test_chezmoi_runs_the_hook_before_it_reads_the_source(rendered, tree):
    assert "= update ]" in rendered
    out = tree.chezmoi(rendered.replace("= update ]", "= diff ]"), "diff")
    assert out.returncode != 0 and out.stdout == ""
    assert all(step in out.stderr for step in STEPS), out.stderr
    assert "read-source-state" in out.stderr


def test_no_file_of_the_checkout_and_nothing_on_path_is_needed(rendered, tree):
    command, *args = hook_of(rendered)
    assert command == "/bin/sh" and args[0] == "-c" and len(args) == 2
    assert str(chezmoi_source(ROOT)) not in args[1]
    assert not (tree.tmp / "source" / "tests").exists()
    out = tree.chezmoi(rendered, "diff", PATH=str(tree.tmp / "bin"))
    assert out.returncode == 0 and "from the source" in out.stdout, out.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
