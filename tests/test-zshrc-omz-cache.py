#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for where ~/.zshrc keeps oh-my-zsh's cache: a folder that no sandboxed session can write,
and never the folder under ~/.cache that oh-my-zsh falls back to.

Run: python3 tests/apply-suites.py run suite-zshrc-omz-cache
 or: uv run --script tests/test-zshrc-omz-cache.py [-k <pattern>]

Why. oh-my-zsh autoloads functions from its cache folder (it puts `<cache>/completions` first on
fpath) and its plugins source files kept there. A folder that a sandboxed session can write is
therefore code that the next shell outside the sandbox runs. ~/.cache is such a folder, and
oh-my-zsh falls back to `${XDG_CACHE_HOME:-$HOME/.cache}/oh-my-zsh` whenever the folder it is given
is not writable.

What is held, each with the rendered ~/.zshrc sourced by `zsh -f` under a scratch HOME, with a
stand-in oh-my-zsh that chooses its cache with upstream's own lines and then reads it the two ways
upstream does (a file sourced, a function autoloaded from fpath):

* The cache is ~/.local/state/oh-my-zsh, made with mode 0700 (a looser one is tightened), and a
  function and a file planted in ~/.cache/oh-my-zsh run neither; no fpath entry is under ~/.cache.
* When that folder is not writable, the shell prints one line and keeps the cache in a fresh
  folder of its own under $TMPDIR, which it removes on exit; the planted function and file still
  run neither.
* When that folder is a link, the shell refuses it the same way and leaves the link in place.

Each zsh gets an empty environment apart from HOME, PATH and TMPDIR, so nothing of the machine's own
shell setup is read. Cases skip where chezmoi or zsh is not installed; the unwritable case skips for
root, for whom no mode makes a folder unwritable.

It asks the runner for ZSHRC_SUITE_OMZ_FILE (`env` line in tests/coverage.map), which
tests/small_env.py sets to the oh-my-zsh.sh under the caller's home: one test holds the stand-in to
that file, and HOME itself is not asked for. A direct run reads it under ~. The shells get their own.
"""
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHEZMOI = shutil.which("chezmoi")
ZSH = shutil.which("zsh")

pytestmark = [pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed"),
              pytest.mark.skipif(ZSH is None, reason="zsh not installed")]

OSES = ["linux", "darwin"]

# The stand-in for ~/.oh-my-zsh/oh-my-zsh.sh. UPSTREAM is upstream's own text, as released (a case
# below checks it against the installed copy where there is one): it chooses the cache, falling back
# to ~/.cache when the one given is not writable, and puts its completions folder first on fpath.
# The rest are the reads that make a planted file dangerous: compinit sourcing its dump, a plugin
# sourcing a file it cached (thefuck, lib/grep.zsh), and an autoloaded function.
UPSTREAM = '''[[ -n "$ZSH_CACHE_DIR" ]] || ZSH_CACHE_DIR="$ZSH/cache"

# Make sure $ZSH_CACHE_DIR is writable, otherwise use a directory in $HOME
if [[ ! -w "$ZSH_CACHE_DIR" ]]; then
  ZSH_CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/oh-my-zsh"
fi

# Create cache and completions dir and add to $fpath
[[ -d "$ZSH_CACHE_DIR/completions" ]] || mkdir -p "$ZSH_CACHE_DIR/completions"
(( ${fpath[(Ie)$ZSH_CACHE_DIR/completions]} )) || fpath=("$ZSH_CACHE_DIR/completions" $fpath)
'''

STAND_IN = UPSTREAM + r'''
[[ -n "$ZSH_COMPDUMP" ]] || ZSH_COMPDUMP="$ZSH_CACHE_DIR/.zcompdump"
[[ -r "$ZSH_COMPDUMP" ]] && source "$ZSH_COMPDUMP"
[[ -r "$ZSH_CACHE_DIR/marker.zsh" ]] && source "$ZSH_CACHE_DIR/marker.zsh"
autoload -Uz omz_marker_fn && omz_marker_fn 2>/dev/null
OMZ_LOADED=1
'''

REPORT = r'''
source "$HOME/.zshrc"
print -r -- "LOADED=${OMZ_LOADED:-0}"
print -r -- "CACHE=$ZSH_CACHE_DIR"
print -rl -- "FPATH="${^fpath}
'''


def render_zshrc(tmp: Path, os_name: str) -> str:
    """dot_zshrc.tmpl as chezmoi renders it, under a scratch config with chezmoi's OS set."""
    cfg = tmp / "chezmoi.toml"
    cfg.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    miseActive = true\n')
    out = subprocess.run([CHEZMOI, "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)),
                          "--refresh-externals=never", "--persistent-state", str(tmp / "state.db"),
                          "--override-data", '{"chezmoi":{"os":"%s"}}' % os_name, "execute-template"],
                         input=(ROOT / source_path("dot_zshrc.tmpl")).read_text(), capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


def plant(folder: Path, tag: str) -> None:
    """A file oh-my-zsh would source and a function it would autoload, each leaving a trace in HOME
    when it runs."""
    (folder / "completions").mkdir(parents=True, exist_ok=True)
    (folder / "marker.zsh").write_text(f'print -r -- {tag} >> "$HOME/ran-file"\n')
    (folder / ".zcompdump").write_text(f'print -r -- {tag} >> "$HOME/ran-file"\n')
    (folder / "completions" / "omz_marker_fn").write_text(f'print -r -- {tag} >> "$HOME/ran-fn"\n')


@pytest.fixture(params=OSES)
def home(tmp_path, request):
    """A scratch HOME holding the rendered ~/.zshrc, the stand-in oh-my-zsh, a TMPDIR, and the
    planted file and function in ~/.cache/oh-my-zsh."""
    home = tmp_path / "home"
    (home / ".oh-my-zsh").mkdir(parents=True)
    (home / ".oh-my-zsh" / "oh-my-zsh.sh").write_text(STAND_IN)
    (home / ".zshrc").write_text(render_zshrc(tmp_path, request.param))
    (home / "tmp").mkdir()
    plant(home / ".cache" / "oh-my-zsh", "cache")
    return home


def shell(home: Path, script: str = REPORT, **extra: str) -> subprocess.CompletedProcess:
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TMPDIR": str(home / "tmp"), **extra}
    return subprocess.run([ZSH, "-f", "-c", script], env=env, cwd=home, capture_output=True,
                          text=True, timeout=60)


def reported(out: subprocess.CompletedProcess) -> tuple[str, list[str]]:
    cache = [l.removeprefix("CACHE=") for l in out.stdout.splitlines() if l.startswith("CACHE=")]
    assert len(cache) == 1, (out.stdout, out.stderr)
    return cache[0], [l.removeprefix("FPATH=") for l in out.stdout.splitlines() if l.startswith("FPATH=")]


def assert_nothing_planted_ran(home: Path, fpath: list[str]) -> None:
    assert not (home / "ran-file").exists(), "a file planted in the cache was sourced"
    assert not (home / "ran-fn").exists(), "a function planted in the cache was autoloaded"
    under_cache = [p for p in fpath if Path(p).is_relative_to(home / ".cache")]
    assert not under_cache, f"fpath holds entries under ~/.cache: {under_cache}"


def assert_throwaway(home: Path, out: subprocess.CompletedProcess, cache: str, why: str) -> None:
    """The shell refused the folder: one line naming it and why, and a cache of its own under TMPDIR
    that is gone once the shell has exited."""
    lines = [l for l in out.stderr.splitlines() if "oh-my-zsh" in l]
    assert len(lines) == 1, out.stderr
    assert str(home / ".local/state/oh-my-zsh") in lines[0] and why in lines[0], lines[0]
    assert "LOADED=1" in out.stdout, out.stdout
    assert Path(cache).parent == home / "tmp", cache
    assert not Path(cache).exists(), "the throwaway cache outlived its shell"


def test_cache_is_a_private_folder_no_session_writes(home):
    out = shell(home)
    cache, fpath = reported(out)
    want = home / ".local" / "state" / "oh-my-zsh"
    assert cache == str(want), (out.stdout, out.stderr)
    assert stat.S_IMODE(want.stat().st_mode) == 0o700
    assert not want.is_symlink()
    assert_nothing_planted_ran(home, fpath)
    assert "oh-my-zsh" not in out.stderr, out.stderr


def test_a_loose_mode_is_tightened(home):
    want = home / ".local" / "state" / "oh-my-zsh"
    want.mkdir(parents=True)
    want.chmod(0o755)
    cache, fpath = reported(shell(home))
    assert cache == str(want)
    assert stat.S_IMODE(want.stat().st_mode) == 0o700
    assert_nothing_planted_ran(home, fpath)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a folder of any mode")
def test_an_unwritable_folder_never_falls_back_to_the_cache_folder(home):
    want = home / ".local" / "state" / "oh-my-zsh"
    want.mkdir(parents=True)
    want.chmod(0o500)
    try:
        out = shell(home)
    finally:
        want.chmod(0o700)
    cache, fpath = reported(out)
    assert_nothing_planted_ran(home, fpath)
    assert_throwaway(home, out, cache, "not writable")


def test_a_link_in_the_folders_place_is_refused(home):
    elsewhere = home / "elsewhere"
    plant(elsewhere, "link")
    want = home / ".local" / "state" / "oh-my-zsh"
    want.parent.mkdir(parents=True)
    want.symlink_to(elsewhere)
    out = shell(home)
    cache, fpath = reported(out)
    assert_nothing_planted_ran(home, fpath)
    assert_throwaway(home, out, cache, "a link")
    assert want.is_symlink(), "the shell removed the link; it only refuses it"


def test_a_link_above_the_folder_is_refused(home):
    elsewhere = home / ".cache" / "state"
    plant(elsewhere / "oh-my-zsh", "parent")
    (home / ".local").mkdir()
    (home / ".local" / "state").symlink_to(elsewhere)
    out = shell(home)
    cache, fpath = reported(out)
    assert_nothing_planted_ran(home, fpath)
    assert_throwaway(home, out, cache, "behind a link")


def test_a_file_in_the_folders_place_is_refused(home):
    want = home / ".local" / "state" / "oh-my-zsh"
    want.parent.mkdir(parents=True)
    want.write_text("")
    out = shell(home)
    cache, fpath = reported(out)
    assert_nothing_planted_ran(home, fpath)
    assert_throwaway(home, out, cache, "not a folder")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a folder of any mode")
def test_a_folder_that_cannot_be_made_is_refused(home):
    state = home / ".local" / "state"
    state.mkdir(parents=True)
    state.chmod(0o500)
    try:
        out = shell(home)
    finally:
        state.chmod(0o700)
    cache, fpath = reported(out)
    assert_nothing_planted_ran(home, fpath)
    assert_throwaway(home, out, cache, "could not be made")


def test_with_no_folder_at_all_oh_my_zsh_is_not_loaded(home):
    want = home / ".local" / "state" / "oh-my-zsh"
    want.parent.mkdir(parents=True)
    want.write_text("")
    out = shell(home, TMPDIR=str(home / "no-such-folder"))
    _, fpath = reported(out)
    assert "LOADED=0" in out.stdout, out.stdout
    assert_nothing_planted_ran(home, fpath)
    lines = [l for l in out.stderr.splitlines() if "oh-my-zsh" in l]
    assert len(lines) == 1 and "not loaded" in lines[0], out.stderr


def test_an_inherited_fpath_and_compdump_are_not_read(home):
    old = home / ".cache" / "oh-my-zsh"
    out = shell(home, FPATH=f"{old}/completions:{old}", ZSH_COMPDUMP=str(old / ".zcompdump"))
    cache, fpath = reported(out)
    assert cache == str(home / ".local" / "state" / "oh-my-zsh")
    assert_nothing_planted_ran(home, fpath)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a folder of any mode")
def test_sourcing_twice_leaves_no_throwaway_behind(home):
    want = home / ".local" / "state" / "oh-my-zsh"
    want.mkdir(parents=True)
    want.chmod(0o500)
    try:
        out = shell(home, 'source "$HOME/.zshrc"\n' + REPORT)
    finally:
        want.chmod(0o700)
    reported(out)
    assert list((home / "tmp").iterdir()) == [], "a throwaway cache outlived its shell"


INSTALLED = Path(os.environ.get("ZSHRC_SUITE_OMZ_FILE") or Path.home() / ".oh-my-zsh" / "oh-my-zsh.sh")


@pytest.mark.skipif(not INSTALLED.is_file(),
                    reason=f"oh-my-zsh is not installed here: ZSHRC_SUITE_OMZ_FILE names no file ({INSTALLED})")
def test_the_stand_in_quotes_the_installed_oh_my_zsh():
    """The stand-in's cache lines are the installed oh-my-zsh's own, word for word. When upstream
    changes how it picks or falls back from its cache, this fails, and the fragment needs a look."""
    assert UPSTREAM in INSTALLED.read_text()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", *sys.argv[1:]]))
