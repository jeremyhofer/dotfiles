#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for mise-fixture-guard, which refuses a mise run inside a test fixture until HOME and
MISE_STATE_DIR both point into a temporary directory and hands every other run to `mise` on PATH,
and for the shell function `mise` that claude-mise-path-hook writes for a Claude Code session so
that the session's runs go through it.

Run: python3 tests/apply-suites.py run suite-mise-fixture-guard
 or: uv run --script tests/test-mise-fixture-guard.py [-k <pattern>]

Every "real" mise here is a stub that records its arguments, so no case runs mise or writes its
state. A temporary directory is this suite's "fixture"; /usr stands for a real checkout, since the
guard decides by where the run is and nothing under /usr is temporary.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GUARD = ROOT / "private_dot_local/libexec/executable_mise-fixture-guard"
HOOK = ROOT / "private_dot_local/bin/executable_claude-mise-path-hook"
REAL_DIR = "/usr"
# A home that is not temporary, for the cases where the caller's HOME is the real one.
REAL_HOME = "/usr/share"
ZSH = shutil.which("zsh")


def deploy(tmp, with_guard=True):
    """The session hook and the guard in the shape `chezmoi apply` gives them, then the hook run;
    returns the env file it wrote."""
    bin_dir = tmp / "local" / "bin"
    bin_dir.mkdir(parents=True)
    shutil.copy(HOOK, bin_dir / "claude-mise-path-hook")
    if with_guard:
        (tmp / "local" / "libexec").mkdir()
        shutil.copy(GUARD, tmp / "local" / "libexec" / "mise-fixture-guard")
        (tmp / "local" / "libexec" / "mise-fixture-guard").chmod(0o755)
    env_file = tmp / "env"
    env_file.touch()
    shims = tmp / "shims"
    shims.mkdir()
    r = subprocess.run(["/usr/bin/env", "python3", str(bin_dir / "claude-mise-path-hook"),
                        "--shims", str(shims)], input="{}", capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/x"),
                            "CLAUDE_ENV_FILE": str(env_file)}, timeout=30)
    assert r.returncode == 0, r.stderr
    return env_file


@pytest.fixture
def box(tmp_path):
    """A deployed session (deploy), a stub `mise` on PATH, and a fixture directory with a home and a
    mise state directory."""
    for d in ("stub", "fx/repo", "fx/home", "fx/state"):
        (tmp_path / d).mkdir(parents=True)
    stub = tmp_path / "stub" / "mise"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/ran"\nexit 7\n')
    stub.chmod(0o755)
    deploy(tmp_path)
    return tmp_path


def mise(box, args=("exec", "--", "true"), cwd=None, home=None, state=None, tmpdir=None,
         shell="/bin/sh", script='mise "$@"', path=None):
    """Run `mise` as a session's Bash command would: the env file sourced, then the command.
    home/state default to the real-looking pair."""
    env = {"PATH": path or f"{box}/stub:/usr/bin:/bin", "HOME": str(home or REAL_HOME)}
    if state is not None:
        env["MISE_STATE_DIR"] = str(state)
    if tmpdir is not None:
        env["TMPDIR"] = str(tmpdir)
    (box / "ran").unlink(missing_ok=True)
    return subprocess.run([shell, "-c", f'. "{box}/env"; {script}', "sh", *args], env=env,
                          cwd=str(cwd or box / "fx" / "repo"), capture_output=True, text=True,
                          timeout=30)


def ran(box):
    f = box / "ran"
    return f.read_text().splitlines() if f.exists() else None


def refused(box, r):
    assert r.returncode == 1, (r.returncode, r.stderr)
    assert ran(box) is None, "the real mise ran"
    assert "mise-fixture-guard: refused" in r.stderr
    return r.stderr


def passed(box, r, args=("exec", "--", "true")):
    assert (r.returncode, r.stderr) == (7, ""), (r.returncode, r.stderr)
    assert ran(box) == list(args)


def test_refused_in_a_fixture_with_the_real_home(box):
    err = refused(box, mise(box))
    assert "HOME" in err and "MISE_STATE_DIR" in err


def test_refused_with_only_home_in_the_fixture(box):
    err = refused(box, mise(box, home=box / "fx/home"))
    assert "MISE_STATE_DIR is not set" in err


def test_refused_with_only_the_state_directory_in_the_fixture(box):
    err = refused(box, mise(box, state=box / "fx/state"))
    assert f"HOME is {REAL_HOME}" in err


def test_refused_with_a_state_directory_outside(box):
    refused(box, mise(box, home=box / "fx/home", state="/var/lib/mise-state"))


def test_refused_with_a_relative_state_directory(box):
    refused(box, mise(box, home=box / "fx/home", state="state"))


def test_passes_with_both_in_the_fixture(box):
    passed(box, mise(box, home=box / "fx/home", state=box / "fx/state"))


def test_a_run_in_a_real_directory_passes(box):
    passed(box, mise(box, cwd=REAL_DIR))


def test_a_run_in_this_checkout_passes_unless_the_checkout_is_temporary(box):
    if str(ROOT).startswith(("/tmp/", "/private/tmp/", "/var/tmp/")):
        pytest.skip("this checkout is itself a temporary copy")
    passed(box, mise(box, cwd=ROOT))


@pytest.mark.parametrize("flag", [["-C", "{}"], ["--cd", "{}"], ["--cd={}"], ["-C{}"]])
def test_the_directory_flag_decides(box, flag):
    """Named from a real directory, a fixture is still a fixture, and the reverse."""
    into = [f.format(box / "fx/repo") for f in flag]
    refused(box, mise(box, args=[*into, "ls"], cwd=REAL_DIR))
    out = [f.format(REAL_DIR) for f in flag]
    passed(box, mise(box, args=["ls", *out]), args=["ls", *out])


def test_the_directory_flag_of_the_command_after_the_dashes_is_not_read(box):
    args = ["exec", "--", "make", "-C", str(box / "fx/repo")]
    passed(box, mise(box, args=args, cwd=REAL_DIR), args=args)


def test_tmpdir_that_holds_the_account_home_makes_nothing_a_fixture(box):
    passed(box, mise(box, cwd=REAL_DIR, tmpdir="/"))


def test_another_tmpdir_is_a_temporary_directory(box):
    refused(box, mise(box, cwd="/usr/share", tmpdir="/usr/share"))


def test_no_mise_on_path_is_said(box):
    r = mise(box, cwd=REAL_DIR, path="/nonexistent")
    assert r.returncode == 127 and "no mise on PATH" in r.stderr


@pytest.mark.parametrize("shell", ["/bin/sh", pytest.param(ZSH, marks=pytest.mark.skipif(
    ZSH is None, reason="zsh not installed"), id="zsh")])
def test_variables_set_for_one_command_and_a_cd_count(box, shell):
    """The guard sees what the shell gives the run: assignments before `mise`, and a `cd`."""
    both = f'HOME="{box}/fx/home" MISE_STATE_DIR="{box}/fx/state" mise "$@"'
    passed(box, mise(box, shell=shell, script=both))
    refused(box, mise(box, shell=shell, cwd=REAL_DIR, script=f'cd "{box}/fx/repo" && mise "$@"'))


def test_the_function_leaves_path_and_mise_itself_alone(box):
    """mise points its shims at the `mise` it finds on PATH, so the guard must not be found there."""
    out = mise(box, script='command -v mise; /bin/sh -c "command -v mise"', cwd=REAL_DIR)
    assert out.stdout.splitlines()[-1] == f"{box}/stub/mise", out.stdout


def test_no_function_where_no_guard_is_deployed(tmp_path):
    assert "mise()" not in deploy(tmp_path, with_guard=False).read_text()


def test_the_function_is_added_once(box):
    hook = box / "local" / "bin" / "claude-mise-path-hook"
    subprocess.run(["/usr/bin/env", "python3", str(hook), "--shims", str(box / "shims")], input="{}",
                   text=True, check=True, timeout=30,
                   env={"PATH": os.environ["PATH"], "CLAUDE_ENV_FILE": str(box / "env")})
    assert (box / "env").read_text().count("mise()") == 1


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
