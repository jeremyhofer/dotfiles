#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for doc-lint's `frozen:` key: what a value matches, and the checks it exempts a file from.

A file under a `frozen:` prefix is a snapshot of what was written at the time, so a memory pointer
in it is history and not a claim a reader must follow. The fixture plants the same pointer inside
and outside the prefix: the one outside is reported, the one inside is not."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
DOC_LINT = HERE.parent / source_path("private_dot_local") / "bin" / "executable_doc-lint"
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


def tree(tmp_path, config, text, *paths):
    r = tmp_path / "r"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True, env=ENV)
    (r / ".doc-lint").write_text(config)
    for p in paths:
        (r / p).parent.mkdir(parents=True, exist_ok=True)
        (r / p).write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, env=ENV)
    return r


def reported(out, category="memory-ptr"):
    return sorted(line.split()[1].split(":")[0] for line in out.splitlines()
                  if line.startswith("[%s]" % category))


@pytest.mark.parametrize("value,exempt,kept", [
    pytest.param("docs/initiatives/*/specs/", "docs/initiatives/A-1/specs/s.md",
                 "docs/initiatives/A-1/research/n.md", id="whole-segment"),
    pytest.param("docs/research/2026-*", "docs/research/2026-09-note.md",
                 "docs/research/2027-01-note.md", id="inside-a-segment-no-trailing-slash"),
    pytest.param("docs/*/specs/", "docs/a/specs/s.md", "docs/a/b/specs/s.md",
                 id="a-star-does-not-cross-a-slash"),
    pytest.param("docs/*.md", "docs/top.md", "docs/sub/deep.md", id="a-star-stays-in-its-folder"),
    pytest.param("docs/[ab]/*/", "docs/[ab]/x/s.md", "docs/a/x/s.md", id="brackets-are-literal"),
    pytest.param("docs/v?/*/", "docs/v?/x/s.md", "docs/v1/x/s.md", id="question-mark-is-literal"),
    pytest.param("docs/*/specs/", "docs/a/specs/s.md", "other/docs/a/specs/s.md",
                 id="matched-from-the-root"),
    pytest.param("docs/arch", "docs/archive/old.md", "docs/live.md", id="plain-prefix-as-before"),
])
def test_a_frozen_value_matches_as_a_prefix(tmp_path, value, exempt, kept):
    out = lint(tree(tmp_path, "frozen: %s\n" % value, POINTER, exempt, kept))
    assert reported(out) == [kept]


def test_every_frozen_value_counts(tmp_path):
    out = lint(tree(tmp_path, "frozen: docs/archive/ docs/old/\n", POINTER,
                    "docs/archive/a.md", "docs/old/b.md", "docs/live.md"))
    assert reported(out) == ["docs/live.md"]


def test_a_wikilink_in_a_frozen_file_is_not_reported(tmp_path):
    r = tree(tmp_path, "frozen: docs/archive/\n", "See [[some-slug]].\n",
             "docs/archive/old.md", "docs/live.md")
    assert reported(lint(r), "wikilink") == ["docs/live.md"]


def test_without_a_frozen_key_both_pointers_are_reported(tmp_path):
    out = lint(fixture(tmp_path, ""))
    assert "[memory-ptr] docs/live.md" in out
    assert "[memory-ptr] docs/archive/old.md" in out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-s", *sys.argv[1:]]))
