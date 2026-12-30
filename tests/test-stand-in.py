#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for tests/stand_in.py: a stand-in made by it behaves as a script of its own with that body.

Run: python3 tests/apply-suites.py run suite-stand-in
 or: uv run --script tests/test-stand-in.py [-k <pattern>]
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from stand_in import SCRIPT, stand_in

HERE = Path(__file__).resolve().parent


def run(program, *args, **kwargs):
    return subprocess.run([program, *args], capture_output=True, text=True, **kwargs)


@pytest.fixture(params=["by full path", "by PATH"])
def call(request, tmp_path):
    """Make a stand-in named `prog` with a body, and run it in the way the parameter says."""
    def call(body, *args, **kwargs):
        path = stand_in(tmp_path / "prog", body)
        if request.param == "by full path":
            return run(str(path), *args, **kwargs)
        return run("prog", *args, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}, **kwargs)
    return call


def test_arguments_with_spaces_and_empty_ones_arrive_as_they_are(call):
    r = call('echo $#; for a in "$@"; do printf "[%s]\\n" "$a"; done', "a b", "", "*", "c", "")
    assert r.stdout == "5\n[a b]\n[]\n[*]\n[c]\n[]\n", r.stderr


@pytest.mark.parametrize("body, status", [("exit 7", 7), ("true", 0), ("false", 1), ("exit 7\nexit 0", 7)],
                         ids=["exit", "last command passes", "last command fails", "exit ends it"])
def test_the_exit_status_is_the_bodys(call, body, status):
    assert call(body).returncode == status


def test_a_signal_the_body_sends_itself_ends_the_stand_in(call):
    assert call("kill -9 $$").returncode == -9


def test_ppid_is_the_caller(call):
    assert call('echo "$PPID"').stdout == f"{os.getpid()}\n"


def test_standard_input_reaches_the_body(call):
    assert call("cat", input="one\ntwo\n").stdout == "one\ntwo\n"


def test_dollar_0_is_the_stand_ins_own_path(call, tmp_path):
    assert call('echo "$0"').stdout == f"{tmp_path / 'prog'}\n"


def test_it_is_a_link_to_the_one_script_and_a_new_body_replaces_the_old(tmp_path):
    before = SCRIPT.read_bytes(), SCRIPT.stat().st_mtime_ns
    path = stand_in(tmp_path / "prog", "echo one")
    assert path.is_symlink() and path.readlink() == SCRIPT and run(path).stdout == "one\n"
    assert stand_in(path, "echo two") == path and run(path).stdout == "two\n"
    assert (SCRIPT.read_bytes(), SCRIPT.stat().st_mtime_ns) == before


@pytest.mark.parametrize("name", ["prog", "prog.body"])
def test_it_writes_through_no_link_and_replaces_no_file(tmp_path, name):
    other = tmp_path / "other"
    other.write_text("kept\n")
    if name == "prog":
        (tmp_path / name).write_text("kept\n")
    else:
        (tmp_path / name).symlink_to(other)
    with pytest.raises(FileExistsError):
        stand_in(tmp_path / "prog", "echo new")
    assert (tmp_path / name).read_text() == "kept\n" and other.read_text() == "kept\n"


def test_as_a_git_hook(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")}
    env.update(GIT_CONFIG_GLOBAL=str(HERE / "git-isolated.gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    repo = tmp_path / "r"
    assert run("git", "init", "-q", str(repo), env=env).returncode == 0
    seen = tmp_path / "seen"
    stand_in(repo / ".git" / "hooks" / "pre-commit",
             f'echo "$# $(basename "$(ps -o comm= -p $PPID)") ${{GIT_INDEX_FILE:+index}}" > "{seen}"; exit 1')
    (repo / "a").write_text("a\n")
    assert run("git", "add", "a", cwd=repo, env=env).returncode == 0
    r = run("git", "commit", "-qm", "a", cwd=repo, env=env)
    assert r.returncode == 1 and seen.read_text() == "0 git index\n", r.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
