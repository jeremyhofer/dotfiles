#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for doc-lint's `frozen:` exemption of the `memory-ptr` check.

A file under a `frozen:` prefix is a snapshot of what was written at the time, so a memory pointer
in it is history and not a claim a reader must follow. The fixture plants the same pointer inside
and outside the prefix: the one outside is reported, the one inside is not."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
DOC_LINT = HERE.parent / "private_dot_local" / "bin" / "executable_doc-lint"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": str(HERE / "git-isolated.gitconfig"),
       "GIT_CONFIG_NOSYSTEM": "1"}
for _k in [k for k in ENV if k.startswith("GIT_") and k not in ("GIT_CONFIG_GLOBAL",
                                                                 "GIT_CONFIG_NOSYSTEM")]:
    del ENV[_k]

POINTER = "As recorded (memory some-slug-name), this holds.\n"


def fixture(tmp_path, config):
    r = tmp_path / "r"
    (r / "docs" / "archive").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=r, check=True, env=ENV)
    (r / ".doc-lint").write_text(config)
    (r / "docs" / "live.md").write_text(POINTER)
    (r / "docs" / "archive" / "old.md").write_text(POINTER)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, env=ENV)
    return r


def lint(r):
    p = subprocess.run(["python3", str(DOC_LINT)], cwd=r, capture_output=True, text=True, env=ENV)
    return p.stdout + p.stderr


def test_pointer_outside_the_frozen_prefix_is_reported_and_inside_is_not(tmp_path):
    out = lint(fixture(tmp_path, "frozen: docs/archive/\n"))
    assert "[memory-ptr] docs/live.md" in out
    assert "archive/old.md" not in out


def test_without_a_frozen_key_both_pointers_are_reported(tmp_path):
    out = lint(fixture(tmp_path, ""))
    assert "[memory-ptr] docs/live.md" in out
    assert "[memory-ptr] docs/archive/old.md" in out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-s", *sys.argv[1:]]))
