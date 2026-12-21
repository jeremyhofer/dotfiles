#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The folders under ~/.cache that no session may write, because a program later runs what they hold
outside every sandbox: the base's permissions.deny rules in the composed user settings
(dot_claude/modify_settings.json.tmpl), and the apply step that makes the folders
(run_after_create-sandbox-deny-dirs.sh.tmpl).

Each case renders a template with chezmoi from a copy of this source and runs the result under a
scratch HOME. The cases skip where chezmoi is not installed.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)

REPO = Path(__file__).resolve().parent.parent
MERGE = REPO / "dot_claude" / "modify_settings.json.tmpl"
DIRS = REPO / "run_after_create-sandbox-deny-dirs.sh.tmpl"
YAY, PYENV = ".cache/yay", ".cache/mise/python/pyenv"
pytestmark = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")


def render(tmp: Path, template: Path, os_name: str = "linux", release: dict = None) -> str:
    (tmp / "chezmoi.toml").touch()
    # chezmoi merges the override into what it reads from this machine, so both keys are always set.
    data = {"chezmoi": {"os": os_name, "osRelease": {"id": "", "idLike": "", **(release or {})}}}
    done = subprocess.run(["chezmoi", "--config", str(tmp / "chezmoi.toml"), "--persistent-state",
                           str(tmp / "state.boltdb"), "--source", str(chezmoi_source(REPO)), "--destination",
                           str(tmp / "home"), "--override-data", json.dumps(data), "execute-template"],
                          input=template.read_text(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("fragment", [None, ["Edit(~/domain-only/**)"]])
def test_the_composed_settings_deny_each_folder_and_what_it_holds(tmp_path, fragment):
    script = tmp_path / "merge.sh"
    script.write_text(render(tmp_path, MERGE))
    frag = tmp_path / "settings-declared"
    if fragment is not None:
        out = json.dumps({"declared": {"permissions": {"deny": fragment}}})
        frag.write_text("#!/bin/sh\ncat <<'JSON'\n%s\nJSON\n" % out)
        frag.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path / "home"), "CLAUDE_SETTINGS_FRAGMENT": str(frag),
           "CLAUDE_CONTEXT_CAP_FILE": str(tmp_path / "no-cap")}
    done = subprocess.run(["bash", str(script)], input="", capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    deny = json.loads(done.stdout)["permissions"]["deny"]
    for folder in (YAY, PYENV):
        # `/**` covers what the folder holds; the bare path covers the name itself.
        assert "Edit(~/%s/**)" % folder in deny and "Edit(~/%s)" % folder in deny, deny
    assert set(fragment or []) <= set(deny), deny


def apply(tmp: Path, os_name: str, release: dict, home: Path) -> subprocess.CompletedProcess:
    script = tmp / "dirs.sh"
    script.write_text(render(tmp, DIRS, os_name, release))
    home.mkdir(exist_ok=True)
    done = subprocess.run(["sh", str(script)], env={**os.environ, "HOME": str(home)}, capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done


@pytest.mark.parametrize("os_name, release, made", [
    ("linux", {"id": "arch"}, {YAY, PYENV}),
    ("linux", {"id": "derived", "idLike": "arch"}, {YAY, PYENV}),
    ("linux", {"id": "ubuntu", "idLike": "debian"}, {PYENV}),
    ("linux", {}, {PYENV}),
    ("darwin", {}, set()),
])
def test_the_apply_makes_the_folders_where_they_are_wanted(tmp_path, os_name, release, made):
    home = tmp_path / "home"
    apply(tmp_path, os_name, release, home)
    assert {f for f in (YAY, PYENV) if (home / f).is_dir()} == made


def test_the_apply_replaces_an_empty_file_left_where_a_folder_belongs(tmp_path):
    home = tmp_path / "home"
    for folder in (YAY, PYENV):
        (home / folder).parent.mkdir(parents=True, exist_ok=True)
        (home / folder).touch(mode=0o400)
    apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / YAY).is_dir() and (home / PYENV).is_dir()


def test_the_apply_keeps_a_folder_and_what_it_holds(tmp_path):
    home = tmp_path / "home"
    (home / YAY / "pkg").mkdir(parents=True)
    apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / YAY / "pkg").is_dir()


def test_the_apply_leaves_a_file_with_content_says_so_and_goes_on(tmp_path):
    home = tmp_path / "home"
    (home / YAY).parent.mkdir(parents=True)
    (home / YAY).write_text("someone's")
    done = apply(tmp_path, "linux", {"id": "arch"}, home)
    assert (home / YAY).read_text() == "someone's" and str(home / YAY) in done.stderr, done.stderr
    assert (home / PYENV).is_dir(), "the other folder is still made"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
