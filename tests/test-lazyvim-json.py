#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""LazyVim rewrites ~/.config/nvim/lazyvim.json itself, so an apply must not own the file after it
first wrote it.

Run: python3 tests/apply-suites.py run suite-lazyvim-json
 or: uv run --script tests/test-lazyvim-json.py

The source file is a `create_` one: a new machine gets it, and an apply leaves an existing file
alone, so it asks nothing. A plain source file made chezmoi ask whether to overwrite it at each
apply after LazyVim had written it. Held with chezmoi in a fixture home (--source, --destination,
config, state and cache all under tmp_path, no terminal), on this tree's own two nvim state files:
a fresh home gets them; a home where LazyVim has rewritten lazyvim.json keeps its bytes, also one
whose last apply was from the plain file; and the autocmd's `chezmoi re-add` still copies the lock
file back to the source.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NVIM = ROOT / source_path("dot_config") / "nvim"
WRITTEN = b'{"extras": ["lazyvim.plugins.extras.lang.rust"], "version": 8}'

pytestmark = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")


class Home:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.source = tmp / "source"
        self.home = tmp / "home"
        self.home.mkdir()
        nvim = self.source / "dot_config" / "nvim"
        nvim.mkdir(parents=True)
        for found in [*NVIM.glob("*lazyvim.json"), NVIM / "lazy-lock.json"]:
            shutil.copy(found, nvim / found.name)
        (tmp / "chezmoi.toml").write_text("")
        self.json = self.home / ".config" / "nvim" / "lazyvim.json"
        self.lock = self.home / ".config" / "nvim" / "lazy-lock.json"

    def chezmoi(self, *args: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CHEZMOI")}
        env["HOME"] = str(self.home)
        return subprocess.run(["chezmoi", "--source", str(self.source), "--destination", str(self.home),
                               "--config", str(self.tmp / "chezmoi.toml"), "--persistent-state",
                               str(self.tmp / "state.db"), "--cache", str(self.tmp / "cache"), "--no-tty",
                               *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)

    def apply(self) -> None:
        out = self.chezmoi("apply")
        assert out.returncode == 0, f"the apply asked, or failed: {out.stderr}"

    def source_json(self) -> Path:
        [found] = (self.source / "dot_config" / "nvim").glob("*lazyvim.json")
        return found


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)


def test_a_new_machine_gets_the_file(home):
    home.apply()
    assert home.json.read_bytes() == home.source_json().read_bytes()


def test_an_apply_keeps_what_lazyvim_wrote_and_asks_nothing(home):
    home.apply()
    home.json.write_bytes(WRITTEN)
    home.apply()
    assert home.json.read_bytes() == WRITTEN
    assert home.chezmoi("status").stdout == ""


def test_a_machine_last_applied_from_a_plain_file_is_not_asked(home):
    here = home.source_json()
    plain = here.with_name("lazyvim.json")
    here.rename(plain)
    home.apply()
    plain.rename(here)
    home.json.write_bytes(WRITTEN)
    home.apply()
    assert home.json.read_bytes() == WRITTEN


def test_the_autocmds_re_add_still_takes_the_lock_file(home):
    home.apply()
    home.json.write_bytes(WRITTEN)
    home.lock.write_text('{"a": 1}\n')
    out = home.chezmoi("re-add", str(home.lock), str(home.json))
    assert out.returncode == 0, out.stderr
    assert (home.source / "dot_config" / "nvim" / "lazy-lock.json").read_text() == '{"a": 1}\n'


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
