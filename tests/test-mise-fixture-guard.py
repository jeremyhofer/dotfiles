#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for mise-fixture-guard, which refuses a mise run inside a test fixture until MISE_STATE_DIR
points into a temporary directory and hands every other run to `mise` on PATH, and for the shell function `mise` that claude-mise-path-hook writes for a Claude Code session so
that the session's runs go through it.

Run: python3 tests/apply-suites.py run suite-mise-fixture-guard
 or: uv run --script tests/test-mise-fixture-guard.py [-k <pattern>]

In most cases the "real" mise is a stub that records its arguments. A temporary directory is this
suite's "fixture"; /usr stands for a real checkout, since the guard decides by where the run is and
nothing under /usr is temporary.

THE CASES THAT RUN THE INSTALLED MISE (test_real_mise_*) give it a HOME and mise directories of the
test's own, all under its temporary directory, with mise offline and its auto-install off, so a run
reads nothing of the account's home and installs nothing. The HOME and the other directories stand
beside the fixture, not in it, so a write to any of them counts as one outside it: MISE_STATE_DIR
alone moves what mise records. They skip where mise, or a working strace, is missing. strace names
every path the run's own processes wrote.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GUARD = ROOT / source_path("private_dot_local/libexec/executable_mise-fixture-guard")
HOOK = ROOT / source_path("private_dot_local/bin/executable_claude-mise-path-hook")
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


def test_refused_in_a_fixture_without_a_state_directory(box):
    err = refused(box, mise(box))
    assert "MISE_STATE_DIR is not set" in err
    assert not re.search(r"\bHOME\b", err), err


def test_refused_with_only_home_in_the_fixture(box):
    refused(box, mise(box, home=box / "fx/home"))


def test_passes_with_the_state_directory_in_the_fixture_and_the_real_home(box):
    passed(box, mise(box, state=box / "fx/state"))


def test_refused_with_a_state_directory_outside(box):
    err = refused(box, mise(box, state="/var/lib/mise-state"))
    assert "MISE_STATE_DIR is /var/lib/mise-state" in err


def test_refused_with_a_relative_state_directory(box):
    refused(box, mise(box, state="state"))


def printed(err):
    """The lines a refusal gives to paste: the indented ones, the export first, the trust second."""
    lines = [line.strip() for line in err.splitlines() if line.startswith("  ")]
    assert len(lines) == 2, err
    return lines


SHELLS = ["/bin/sh", pytest.param(ZSH, marks=pytest.mark.skipif(ZSH is None, reason="zsh not installed"),
                                  id="zsh")]


@pytest.mark.parametrize("shell", SHELLS)
def test_the_printed_line_runs_as_pasted(box, shell):
    tmpdir = box / "a tmp dir"
    tmpdir.mkdir()
    export, trust = printed(refused(box, mise(box, tmpdir=tmpdir)))
    assert export.startswith("export MISE_STATE_DIR=")
    passed(box, mise(box, shell=shell, tmpdir=tmpdir, script=f'{export}\nmise "$@"'))
    args = ["-C", os.path.realpath(box / "fx/repo"), "trust"]
    passed(box, mise(box, shell=shell, cwd=REAL_DIR, tmpdir=tmpdir, script=f"{export}\n{trust}"), args=args)


@pytest.mark.parametrize("tmpdir", [None, "/", "relative"])
def test_the_printed_line_names_a_temporary_directory_whatever_tmpdir_is(box, tmpdir):
    export, _ = printed(refused(box, mise(box, tmpdir=tmpdir)))
    assert export == f"export MISE_STATE_DIR=/tmp/mise-state-{os.getuid()}"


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


@pytest.mark.parametrize("before", [["run"], ["r"], ["tasks", "run"], ["task", "r"], ["t", "run"],
                                    ["-q", "-E", "dev", "run"], ["run", "-fq", "-j", "2"],
                                    ["run", "--jobs=2"], ["run", "-j2"], ["-C", REAL_DIR, "run"]])
def test_a_flag_after_a_tasks_name_is_the_tasks_own(box, before):
    args = [*before, "build", "-C", str(box / "fx/repo")]
    passed(box, mise(box, args=args, cwd=REAL_DIR), args=args)


@pytest.mark.parametrize("args", [["run", "-C", "{}", "build"], ["run", "--cd={}", "build"],
                                  ["tasks", "run", "-C{}", "build"], ["run", "-j", "2", "-C", "{}", "build"],
                                  ["-C", "{}", "run", "build", "-C", REAL_DIR]])
def test_a_directory_flag_before_a_tasks_name_is_mises_own(box, args):
    refused(box, mise(box, args=[a.format(box / "fx/repo") for a in args], cwd=REAL_DIR))


@pytest.mark.parametrize("args", [["run", "--unlisted", "word", "-C", "{}", "build"],
                                  ["run", "-fC", "word", "-C", "{}", "build"],
                                  ["ls", "node", "-C", "{}"]])
def test_an_unlisted_flag_or_another_command_leaves_every_directory_flag_read(box, args):
    """A flag the guard does not list may take the next word, so it can't tell where a task's name is."""
    refused(box, mise(box, args=[a.format(box / "fx/repo") for a in args], cwd=REAL_DIR))


def test_a_tasks_directory_flag_does_not_excuse_a_fixture_run(box):
    refused(box, mise(box, args=["run", "build", "-C", REAL_DIR]))


def test_a_state_directory_that_links_out_of_the_temporary_directory_is_refused(box):
    (box / "fx/link").symlink_to("/usr/share")
    refused(box, mise(box, state=box / "fx/link"))


def test_tmpdir_that_holds_the_account_home_makes_nothing_a_fixture(box):
    passed(box, mise(box, cwd=REAL_DIR, tmpdir="/"))


def test_another_tmpdir_is_a_temporary_directory(box):
    refused(box, mise(box, cwd="/usr/share", tmpdir="/usr/share"))


def test_no_mise_on_path_is_said(box):
    r = mise(box, cwd=REAL_DIR, path="/nonexistent")
    assert r.returncode == 127 and "no mise on PATH" in r.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_variables_set_for_one_command_and_a_cd_count(box, shell):
    """The guard sees what the shell gives the run: assignments before `mise`, and a `cd`."""
    one = f'MISE_STATE_DIR="{box}/fx/state" mise "$@"'
    passed(box, mise(box, shell=shell, script=one))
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


def run_home(box):
    """The HOME of the installed mise's runs: the test's own, beside the fixture."""
    return box / "account"


def real_run(box, script, **extra):
    """`script` in a session's shell with the installed mise, a HOME of the test's own, and a temporary
    MISE_CACHE_DIR. No MISE_STATE_DIR is set; `script` sets it."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "USER", "LOGNAME", "TERM") if k in os.environ}
    for d in ("CONFIG", "DATA", "SYSTEM_CONFIG", "SYSTEM_DATA", "TMP"):
        env[f"MISE_{d}_DIR"] = str(box / "mise" / d.lower())
    env.update(HOME=str(run_home(box)), TMPDIR=str(box / "fx"),
               MISE_CACHE_DIR=str(box / "fx/cache"), MISE_OFFLINE="1", MISE_AUTO_INSTALL="false",
               MISE_EXEC_AUTO_INSTALL="false", **extra)
    return subprocess.run(["/bin/sh", "-c", f'. "{box}/env"\n{script}'], env=env, cwd=box / "fx/repo",
                          capture_output=True, text=True, timeout=120)


@pytest.fixture
def real(tmp_path):
    """A deployed session and a fixture repository holding a mise.toml, for the installed mise."""
    if shutil.which("mise") is None:
        pytest.skip("mise not installed")
    if shutil.which("strace") is None or subprocess.run(
            ["strace", "-f", "-o", os.devnull, "true"], capture_output=True).returncode:
        pytest.skip("no working strace")
    (tmp_path / "fx/repo").mkdir(parents=True)
    run_home(tmp_path).mkdir()
    (tmp_path / "fx/repo/mise.toml").write_text('[env]\nFIXTURE_MARK = "seen"\n')
    deploy(tmp_path)
    return tmp_path


def real_state(box):
    """Where the runs' mise would record with no MISE_STATE_DIR."""
    return run_home(box) / ".local/state/mise"


def listing(root):
    """Every entry under `root`: its size, modification time and link target."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(d, name)
            try:
                st = os.lstat(path)
                target = os.readlink(path) if os.path.islink(path) else None
            except FileNotFoundError:
                continue
            out[path] = (st.st_size, st.st_mtime_ns, target)
    return out


def written(trace):
    """The paths a strace of file syscalls shows the traced processes writing, or trying to."""
    changes = re.compile(r"^\d+ +(mkdir|mkdirat|rename|renameat2?|unlink|unlinkat|symlink|symlinkat|link"
                         r"|linkat|chmod|fchmodat2?|utimensat|truncate|rmdir|setxattr|lsetxattr|chown|lchown"
                         r"|fchownat|mknod|mknodat|creat)\((.*)")
    opens = re.compile(r"^\d+ +(open|openat|openat2)\((.*(?:O_WRONLY|O_RDWR|O_CREAT|O_TRUNC).*)")
    out = []
    for line in trace.splitlines():
        m = changes.match(line) or opens.match(line)
        if not m:
            continue
        paths = re.findall(r'"((?:[^"\\]|\\.)*)"', m[2])
        if m[1].startswith("symlink"):
            paths = paths[1:]  # the first string is what the link says, not a path written
        out += paths
    return out


def test_real_mise_runs_under_a_home_of_the_tests_own(real):
    r = real_run(real, 'printf "%s" "$HOME"')
    assert Path(r.stdout).is_relative_to(real), "the installed mise ran under a home outside the test"


def test_real_mise_leaves_the_real_state_and_home_unwritten(real):
    """With only MISE_STATE_DIR (and, for this test, the cache) moved, a run writes nothing else."""
    fx = os.path.realpath(real / "fx")
    before = listing(real_state(real))
    r = real_run(real, f'export MISE_STATE_DIR="{fx}/state"\n'
                       f'strace -f -qq -e trace=%file -o "{fx}/trace" "{shutil.which("mise")}" exec -- '
                       f'sh -c \'echo "$FIXTURE_MARK"\'\n'
                       f'mise exec -- sh -c \'echo "$FIXTURE_MARK"\'')
    after = listing(real_state(real))
    assert (r.returncode, r.stdout) == (0, "seen\nseen\n"), (r.stdout, r.stderr)
    paths = written((real / "fx/trace").read_text(errors="replace"))
    outside = [p for p in paths if not (p.startswith(fx + os.sep) or p.startswith("/dev/"))]
    assert outside == []
    # The control: the trace does see this run's writes, the link to the fixture's config among them.
    links = [p for p in paths if p.startswith(f"{fx}/state/tracked-configs/")]
    assert links, paths
    assert f"{fx}/repo/mise.toml" in [os.readlink(p) for p in Path(fx, "state/tracked-configs").iterdir()]
    changed = {p: v for p, v in after.items() if before.get(p) != v}
    ours = {p: v for p, v in changed.items() if v[2] and (v[2] == fx or v[2].startswith(fx + os.sep))}
    assert ours == {}


def test_real_mise_takes_the_printed_export_and_trust_lines(real):
    """Paranoid mode makes mise ask for trust of the fixture's config."""
    command = "mise exec -- sh -c 'echo \"$FIXTURE_MARK\"'"
    r = real_run(real, command, MISE_PARANOID="1")
    assert r.returncode == 1, r.stderr
    export, trust = printed(r.stderr)
    r = real_run(real, f"{export}\n{command}", MISE_PARANOID="1")
    assert r.returncode != 0 and "not trusted" in r.stderr, (r.returncode, r.stderr)
    r = real_run(real, f"{export}\n{trust}\n{command}", MISE_PARANOID="1")
    assert (r.returncode, r.stdout) == (0, "seen\n"), (r.stdout, r.stderr)


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-rs", *sys.argv[1:]]))
