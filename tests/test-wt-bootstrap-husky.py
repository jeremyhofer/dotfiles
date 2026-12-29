#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for wt-bootstrap's warning that a husky repository's hooks are not wired.

Run: python3 tests/apply-suites.py run suite-wt-bootstrap-husky
 or: uv run --script tests/test-wt-bootstrap-husky.py [-k <pattern>]

husky wires itself in the package's `prepare` script, which only the dependency install runs, and
sets core.hooksPath in the SHARED repository config. A worktree that skipped the install inherits
the setting with no `.husky/_` behind it, so git runs no hook and says nothing. wt-bootstrap prints
one line to stderr then and keeps its exit status. These cases use a real git repository and no
lockfile, so no package manager runs; what the install leaves behind (the generated `.husky/_` and
the hooks path) is created by hand.
"""
import os
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_wt-bootstrap")
HUSKY_PKG = '{"name":"x","devDependencies":{"husky":"^9.0.0"},"scripts":{"prepare":"husky"}}\n'


@pytest.fixture
def repo(tmp_path):
    tmp_path = tmp_path.resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(tmp_path / "home"), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    (tmp_path / "home").mkdir()
    d = tmp_path / "wt"
    d.mkdir()
    subprocess.run(["git", "init", "-q", str(d)], env=env, check=True)
    return d, env


def bootstrap(d, env):
    p = subprocess.run(["sh", str(TOOL), "-C", str(d)], env=env, capture_output=True, text=True)
    return p.returncode, p.stderr


def test_husky_declared_without_install_warns_and_exits_zero(repo):
    d, env = repo
    (d / "package.json").write_text(HUSKY_PKG)
    rc, err = bootstrap(d, env)
    assert rc == 0, err
    assert "husky is declared" in err and "not wired" in err, err


def test_inherited_hooks_path_with_no_directory_still_warns(repo):
    d, env = repo
    (d / "package.json").write_text(HUSKY_PKG)
    subprocess.run(["git", "-C", str(d), "config", "core.hooksPath", ".husky/_"], env=env, check=True)
    rc, err = bootstrap(d, env)
    assert rc == 0 and "husky is declared" in err, err


def test_after_the_install_it_is_silent(repo):
    d, env = repo
    (d / "package.json").write_text(HUSKY_PKG)
    (d / ".husky/_").mkdir(parents=True)
    (d / ".husky/_/h").write_text("#!/bin/sh\n")
    subprocess.run(["git", "-C", str(d), "config", "core.hooksPath", ".husky/_"], env=env, check=True)
    rc, err = bootstrap(d, env)
    assert rc == 0 and "husky" not in err, err


def test_a_package_without_husky_is_silent(repo):
    d, env = repo
    (d / "package.json").write_text('{"name":"x","devDependencies":{"vitest":"1"}}\n')
    rc, err = bootstrap(d, env)
    assert rc == 0 and err == "", err


def test_a_husky_directory_without_the_dependency_is_silent(repo):
    d, env = repo
    (d / "package.json").write_text('{"name":"x"}\n')
    (d / ".husky").mkdir()
    (d / ".husky/pre-commit").write_text("true\n")
    rc, err = bootstrap(d, env)
    assert rc == 0 and err == "", err


def test_the_husky_config_key_form_counts_as_declared(repo):
    d, env = repo
    (d / "package.json").write_text('{\n  "husky": {\n    "hooks": {}\n  }\n}\n')
    rc, err = bootstrap(d, env)
    assert rc == 0 and "husky is declared" in err, err


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, *os.sys.argv[1:]]))
