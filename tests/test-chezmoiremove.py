#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Test that .chezmoiremove removes nothing this source deploys.

.chezmoiremove lists targets the apply deletes from a machine. chezmoi refuses the whole apply when a
listed target is also one the source deploys ("inconsistent state"), and a directory counts as deployed
when any file in it is. It refuses only where that target already exists, so the fault passes on a new
machine and stops the apply on one that has the older files. An old line for a whole directory did this
when the source began to deploy a file there again.

Run: python3 tests/apply-suites.py run suite-chezmoiremove
 or: uv run --script tests/test-chezmoiremove.py [-k <pattern>]

How it works: chezmoi lists every target of a copy of this source, the test makes an empty file or
directory at each one in a scratch home, and chezmoi lists them again. The second listing fails if
.chezmoiremove names any of them, by name, by pattern or by a parent directory. So chezmoi judges, and
this suite holds no copy of its matching rules. It runs once as Linux and once as macOS, with every
per-machine switch set so that the most is deployed.

The archives of .chezmoiexternal.toml.tmpl are downloads, so the copy points each at one small local
archive. Their targets are judged; the files inside a real archive are not.

Skips where chezmoi is not installed.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source_copy  # noqa: E402  (git's list of the source, without ignored files or placeholders)
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")
# The switches that deploy something when on. Those left out deploy when absent (docs/reference/private-layer.md).
DATA = {key: True for key in ("miseActive", "miseStrict", "devTls", "toolchainFloor", "machineSnapshot",
                              "nightlyAudit")} | {"dpi": "120"}
EXTERNALS = source_path(".chezmoiexternal.toml.tmpl")
HEAVY = {".git", ".nx", ".claude", ".worktrees", "node_modules", "tests", "docs"}  # never deployed, and large

pytestmark = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")


def copy_source(tmp):
    """A copy of this source whose downloads are one local archive."""
    tree = tmp / "source"
    source_copy.copy_source(ROOT, tree, source_copy.declared(ROOT, __file__))
    for name in HEAVY:
        shutil.rmtree(tree / name, ignore_errors=True)
    archive = tmp / "stand-in.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        (tmp / "stand-in").mkdir()
        tar.add(tmp / "stand-in", "stand-in")
    text, count = re.subn(r'(?m)^(\s*url = ).*$', rf'\1"file://{archive}"', (tree / EXTERNALS).read_text())
    assert count, f"{EXTERNALS} holds no url line, so this copy would download"
    total = hashlib.sha256(archive.read_bytes()).hexdigest()
    text, count = re.subn(r'(?m)^(\s*checksum\.sha256 = ).*$', rf'\1"{total}"', text)
    assert count, f"{EXTERNALS} holds no checksum line, so the stand-in would be refused"
    # A single file taken from an archive becomes a plain file: its path is not in the stand-in.
    (tree / EXTERNALS).write_text(text.replace('type = "archive-file"', 'type = "file"'))
    return tree


def managed(tmp, tree, system, *args):
    config = tmp / "chezmoi.json"
    config.write_text(json.dumps({"data": DATA}))
    (tmp / "home").mkdir(exist_ok=True)
    return subprocess.run(
        [CHEZMOI, "--config", str(config), "--source", str(tree), "--destination", str(tmp / "home"),
         "--persistent-state", str(tmp / "state.db"), "--cache", str(tmp / "cache"),
         "--override-data", json.dumps({"chezmoi": {"os": system}}), "managed", "--path-style=relative", *args],
        capture_output=True, text=True)


def targets(tmp, tree, system, *args):
    done = managed(tmp, tree, system, *args)
    assert done.returncode == 0, done.stderr
    return [line for line in done.stdout.splitlines() if line]


def refusal(tmp, tree, system):
    """chezmoi's message where .chezmoiremove names a deployed target, or an empty string."""
    home = tmp / "home"
    # Both listings come before anything exists, or the second would already be refused.
    folders = targets(tmp, tree, system, "--include=dirs")
    files = targets(tmp, tree, system, "--exclude=dirs,scripts")
    assert files, "chezmoi lists no file, so nothing would be judged"
    for name in folders:
        (home / name).mkdir(parents=True, exist_ok=True)
    for name in files:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).touch()
    done = managed(tmp, tree, system)
    return "" if done.returncode == 0 else done.stderr.strip()


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_nothing_deployed_is_removed(tmp_path, system):
    message = refusal(tmp_path, copy_source(tmp_path), system)
    assert not message, (f".chezmoiremove removes a target this source deploys on {system}, so an apply would stop: "
                         f"{message}\nName the retired file there, not the directory or the pattern that holds it.")


@pytest.mark.parametrize("system, line, named", [
    ("linux", ".local/share/fleet-canonicals/seat-lines.md", ".local/share/fleet-canonicals/seat-lines.md"),
    ("linux", ".local/share/fleet-canonicals", ".local/share/fleet-canonicals"),  # the old line that named the directory
    ("linux", ".local/share", ".local/share"),
    ("linux", ".claude/skills/writing-*", ".claude/skills/writing-"),
    ("linux", ".tmux/plugins/tpm", ".tmux/plugins/tpm"),  # a download's directory
    ("darwin", "Library/LaunchAgents/*.plist", "Library/LaunchAgents/"),
    ("darwin", '{{ if eq .chezmoi.os "darwin" }}.local/bin/land{{ end }}', ".local/bin/land"),
])
def test_a_line_that_removes_a_deployed_target_is_refused(tmp_path, system, line, named):
    tree = copy_source(tmp_path)
    with open(tree / source_path(".chezmoiremove"), "a") as file:
        file.write(f"\n{line}\n")
    message = refusal(tmp_path, tree, system)
    assert named in message and "inconsistent state" in message, message


@pytest.mark.parametrize("line", [
    ".local/bin/some-tool-that-is-gone",                                       # not deployed
    '{{ if eq .chezmoi.os "darwin" }}.local/bin/land{{ end }}',                # another system's line
])
def test_a_line_that_removes_only_what_is_gone_passes(tmp_path, line):
    tree = copy_source(tmp_path)
    with open(tree / source_path(".chezmoiremove"), "a") as file:
        file.write(f"\n{line}\n")
    assert refusal(tmp_path, tree, "linux") == ""


def test_the_copy_leaves_out_both_worktree_folders():
    """`.claude/worktrees/` and `.worktrees/` hold other branches' trees; an apply never reads either."""
    assert {".claude", ".worktrees"} <= HEAVY


def test_every_switch_of_the_ignore_list_is_set_or_deploys_when_absent():
    """A new off-by-default switch in .chezmoiignore must join DATA, or its targets go unjudged."""
    text = (ROOT / source_path(".chezmoiignore")).read_text()
    off_by_default = set(re.findall(r'not \(get \. "(\w+)"\)', text))
    assert off_by_default, "the pattern no longer finds the switches"
    assert off_by_default <= set(DATA), sorted(off_by_default - set(DATA))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
