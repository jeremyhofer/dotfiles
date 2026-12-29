#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for two hook-doctor verdicts that read WHERE a setting came from or WHETHER an install ran.

Run: python3 tests/apply-suites.py run suite-hook-doctor-wiring
 or: uv run --script tests/test-hook-doctor-wiring.py [-k <pattern>]

* OFF: a leak-guard entry switched off in an included GLOBAL file is a deliberate machine-wide
  policy, reported as `OFF` with the file named and not counted as DARK; the same switch in the
  repository's own config is still DARK, and so is a repository switch on a different event, each
  at the per-event resolution (the other events are not blamed).
* HUSKY-UNWIRED: a worktree whose package.json declares husky, with no husky hooks directory in
  effect and nothing else running its gates, is reported; creating the hooks directory and setting
  the `core.hooksPath` husky's install sets makes it silent.

The home is a fixture built from the entries this tree's `dot_gitconfig` ships and the source
leak-guard, run-repo-gates and hook-launcher, so the suite tests what this tree ships, not what the
machine has applied. The guard's domain (markers, probe marker) is an invented vocabulary.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / source_path("private_dot_local/bin")
DOCTOR = BIN / "executable_hook-doctor"
EVENTS = ("commit-msg", "pre-commit", "pre-push")


def git(env, *args, cwd=None, check=True):
    p = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env,
                       capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stderr}")
    return p


@pytest.fixture
def fx(tmp_path):
    tmp_path = tmp_path.resolve()
    home = tmp_path / "home"
    (home / ".dotlocal").mkdir(parents=True)
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    for tool in ("leak-guard", "run-repo-gates", "hook-launcher", "fleet-decl"):
        shutil.copy(BIN / f"executable_{tool}", bindir / tool)
        (bindir / tool).chmod(0o755)
    (home / ".dotlocal/git-leak-markers").write_text("\\b(ZZP|ZZQ)-[0-9]+\n")
    (home / ".dotlocal/git-leak-sensitive").write_text("hush-term\n")
    (home / ".dotlocal/git-leak-policy").write_text("probe-marker=ZZP-9999\n")
    gcfg = tmp_path / "gcfg"
    gcfg.write_text("")
    shipped = subprocess.run(["git", "config", "--file", str(ROOT / source_path("dot_gitconfig")), "--get-regexp",
                              r"^hook\.(publish-guard|repo-gates)-"], capture_output=True, text=True,
                             check=True).stdout.splitlines()
    assert len(shipped) == 13, shipped
    for line in shipped:
        key, _, val = line.partition(" ")
        subprocess.run(["git", "config", "--file", str(gcfg), "--add", key, val], check=True)
    devel = tmp_path / "fleet"
    devel.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "HOOK_DOCTOR_"))}
    env.pop("DOTFILES_MISE_SHIMS", None)
    env.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(gcfg), GIT_CONFIG_NOSYSTEM="1",
               XDG_CONFIG_HOME=str(home / ".config"),
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t",
               HOOK_DOCTOR_MANIFEST=str(tmp_path / "mani.yaml"), HOOK_DOCTOR_DEVEL_ROOT=str(devel),
               FLEET_RECORD=str(tmp_path / "mani.yaml"), FLEET_DEVEL_ROOT=str(devel),
               HOOK_DOCTOR_CHEZMOI_SRC="/nonexistent", HOOK_DOCTOR_OVERLAY_SRC="/nonexistent",
               PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return type("Fx", (), dict(tmp=tmp_path, home=home, gcfg=gcfg, devel=devel, env=env))


def make_repo(fx, name="work/r", package_json=None):
    d = fx.devel / name
    d.mkdir(parents=True)
    (fx.tmp / "mani.yaml").write_text(f"projects:\n  r:\n    path: {d}\n    scope: {d}\n")
    git(fx.env, "init", "-q", str(d))
    (d / "f").write_text("x\n")
    files = ["f"]
    if package_json is not None:
        (d / "package.json").write_text(package_json)
        files.append("package.json")
    git(fx.env, "add", *files, cwd=d)
    git(fx.env, "commit", "-qm", "init", cwd=d)
    return d


def doctor(fx, *args):
    p = subprocess.run([str(DOCTOR), *args], env=fx.env, capture_output=True, text=True)
    return p.stdout + p.stderr


def include_disable(fx, events=EVENTS):
    inc = fx.tmp / "policy.gitconfig"
    inc.write_text("")
    for ev in events:
        subprocess.run(["git", "config", "--file", str(inc), f"hook.publish-guard-{ev}.enabled",
                        "false"], check=True)
    subprocess.run(["git", "config", "--file", str(fx.gcfg), "--add", "include.path", str(inc)],
                   check=True)
    return inc


# --- 1.4: where a disable came from ---------------------------------------------------------------

def test_control_an_untouched_guard_is_guarded(fx):
    make_repo(fx)
    out = doctor(fx, "check")
    assert "GUARDED 1 " in out, out


def test_a_machine_wide_disable_in_an_included_file_is_off_not_dark(fx):
    make_repo(fx)
    inc = include_disable(fx)
    out = doctor(fx, "check")
    assert "SUMMARY: 0 DARK" in out, out
    assert "DARK — fail-open, highest severity" not in out, out
    assert "OFF" in out and "disabled by policy in %s" % inc in out, out


def test_a_repo_local_disable_of_all_three_is_still_dark(fx):
    d = make_repo(fx)
    for ev in EVENTS:
        git(fx.env, "config", f"hook.publish-guard-{ev}.enabled", "false", cwd=d)
    out = doctor(fx, "check")
    assert "SUMMARY: 1 DARK" in out, out
    assert "disabled by policy" not in out, out


def test_a_local_disable_on_another_event_is_dark_naming_only_that_event(fx):
    d = make_repo(fx)
    include_disable(fx, ("commit-msg",))
    git(fx.env, "config", "hook.publish-guard-pre-push.enabled", "false", cwd=d)
    out = doctor(fx, "check")
    assert "SUMMARY: 1 DARK" in out, out
    assert "pre-push (planted" in out, out
    assert "commit-msg (planted" not in out, out


def test_explain_off_and_dark_point_at_the_right_place(fx):
    off = doctor(fx, "explain", "OFF")
    assert "policy" in off and "global" in off.lower(), off
    assert "OFF" in off.split("\n")[0], off
    dark = doctor(fx, "explain", "DARK")
    assert "disabled by policy" in dark or "OFF" in dark, dark


# --- the probes at commit-msg -----------------------------------------------------------------------

def hook(fx, name, event, body, cwd=None):
    """A configured hook that runs BODY, in the global config or in CWD's own."""
    f = fx.tmp / name
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(0o755)
    where = ["config"] if cwd else ["config", "--file", str(fx.gcfg)]
    for key, val in (("command", str(f)), ("event", event)):
        git(fx.env, *where, "--add", f"hook.{name}.{key}", val, cwd=cwd)


def test_the_probes_switch_off_the_other_entries_at_commit_msg(fx):
    """A hook that refuses everything, and a marker staged in the worktree itself, which the guard's other
    entry would read in the probe of the message: neither is the guard failing."""
    d = make_repo(fx)
    hook(fx, "refuse-all", "commit-msg", "exit 1\n")
    (d / "staged").write_text("see ZZP" + "-77\n")
    git(fx.env, "add", "staged", cwd=d)
    out = doctor(fx, "check")
    assert "GUARDED 1 " in out, out


def test_a_scan_that_refuses_a_clean_input_at_commit_msg_alone_is_blocked_there(fx):
    make_repo(fx)
    # One command for both events, so it reads the event from the `git hook run` that started it.
    hook(fx, "secret-scan", "commit-msg",
         'echo "git-secret-scan: refused" >&2\n'
         'case $(ps -o args= -p $PPID) in *"hook run commit-msg"*) exit 1 ;; esac\n'
         '! git grep --cached -q -e token\n')
    git(fx.env, "config", "--file", str(fx.gcfg), "--add", "hook.secret-scan.event", "pre-commit")
    out = doctor(fx, "check")
    assert "SCAN-BLOCKED" in out and "refused a clean input on: commit-msg (rc=1)" in out, out


# --- 1.5: husky declared but not wired ------------------------------------------------------------

HUSKY_PKG = '{"name":"x","devDependencies":{"husky":"^9.0.0"},"scripts":{"prepare":"husky"}}\n'


def test_husky_declared_with_no_install_is_reported(fx):
    d = make_repo(fx, package_json=HUSKY_PKG)
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" in out, out


def test_after_the_install_it_is_silent(fx):
    d = make_repo(fx, package_json=HUSKY_PKG)
    # What husky's install leaves: its generated hooks directory, and the hooks path it sets.
    (d / ".husky/_").mkdir(parents=True)
    (d / ".husky/_/h").write_text("#!/bin/sh\n")
    (d / ".husky/_/pre-commit").write_text("#!/bin/sh\n")
    (d / ".husky/_/pre-commit").chmod(0o755)
    git(fx.env, "config", "core.hooksPath", ".husky/_", cwd=d)
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" not in out, out


def test_a_hooks_path_set_but_the_directory_missing_is_reported(fx):
    # A new worktree inherits the shared config's core.hooksPath, but husky's `_` is untracked.
    d = make_repo(fx, package_json=HUSKY_PKG)
    git(fx.env, "config", "core.hooksPath", ".husky/_", cwd=d)
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" in out, out


def test_a_global_hooks_path_does_not_hide_the_missing_husky_install(fx):
    d = make_repo(fx, package_json=HUSKY_PKG)
    other = fx.tmp / "shared-hooks"
    other.mkdir()
    subprocess.run(["git", "config", "--file", str(fx.gcfg), "core.hooksPath", str(other)], check=True)
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" in out, out
    # The repository's own hooks path, which husky's install sets, outranks the global one.
    (d / ".husky/_").mkdir(parents=True)
    (d / ".husky/_/h").write_text("#!/bin/sh\n")
    git(fx.env, "config", "core.hooksPath", ".husky/_", cwd=d)
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" not in out, out


def test_a_repo_that_does_not_declare_husky_is_not_reported(fx):
    d = make_repo(fx, package_json='{"name":"x","devDependencies":{"vitest":"1"}}\n')
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" not in out, out


def test_a_husky_directory_without_the_dependency_is_not_reported(fx):
    # Repositories that dropped husky but kept .husky/<event> are run by run-repo-gates.
    d = make_repo(fx)
    (d / ".husky").mkdir()
    (d / ".husky/pre-commit").write_text("true\n")
    out = doctor(fx, "check", "--path", str(d))
    assert "HUSKY-UNWIRED" not in out, out


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, *os.sys.argv[1:]]))
