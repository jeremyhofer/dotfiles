#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The command blocks of the changelog's section "Catching up from 2026-12-14 in one pass", run as they are
written, in a made-up home: the two that only look, and those that save, list, move aside and put back.
A person pastes them on a machine where nothing else tests them, so this runs them with the system's own
`tar`, `comm`, `cp`, `find` and shells, on Linux and macOS. `chezmoi`, `chezmoi-overlay` and `apply-status`
are stand-ins; Git is the real one, on made-up checkouts. For the record of the scripts chezmoi is the real one too. The blocks are read from the changelog or, once the section has moved, from its archive.

On macOS the first block also asks the real `defaults` and reads the administrator's real rules. So a failure
prints the name of the check alone, and never what a block printed.

Run: python3 tests/apply-suites.py run test-catching-up-section.py"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_dir import source_path

REPO = Path(__file__).resolve().parent.parent
TITLE = "### Catching up from 2026-12-14 in one pass"
MANAGED = "/Library/Application Support/ClaudeCode"
RESET = "nx reset --onlyWorkspaceData"


def need(ok, what):
    if not ok:
        pytest.fail(what, pytrace=False)


def section():
    for page in sorted(REPO.glob("CHANGELOG*.md")):
        text = page.read_text()
        if "\n" + TITLE in text:
            return text.split("\n" + TITLE, 1)[1].split("\n## ", 1)[0]
    pytest.fail("no changelog page holds the section", pytrace=False)


def move_entry():
    """The entry of the move into home/, which stands above the section."""
    text = (REPO / "CHANGELOG.md").read_text()
    return text.split("all that chezmoi reads moves into `home/`, a Mac", 1)[1].split("\n## ", 1)[0]


def block(mark, text=None):
    """The one shell block that holds MARK, without its list indent."""
    text = section() if text is None else text
    found = [re.sub("(?m)^" + i, "", b) for i, b in re.findall(r"(?ms)^( {3}| {5})```sh\n(.*?)^\1```", text) if mark in b]
    need(found, "no block holds: " + mark)
    return found[-1]


class Home:
    def __init__(self, root):
        self.root = root
        self.tools = root / ".local/bin"
        root.mkdir()

    def put(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def tool(self, name, body):
        self.put(".local/bin/" + name, "#!/bin/sh\n" + body + "\n")
        (self.tools / name).chmod(0o755)

    def lists(self, base, overlay):
        for name, files in (("chezmoi", base), ("chezmoi-overlay", overlay)):
            self.tool(name, "exit 1" if files is None else "printf '%s\\n' " + " ".join("'%s'" % f for f in files))

    def run(self, text, shell="zsh", keep=True):
        """(exit code, output). `keep` is set as an earlier block of the same terminal sets it, unless
        KEEP is false, as in a new terminal."""
        exe = shutil.which(shell)
        need(exe, shell + " is not installed")
        env = {"HOME": str(self.root), "PATH": "%s:%s" % (self.tools, os.environ["PATH"]),
               "TMPDIR": str(self.root.parent), "TMPPREFIX": str(self.root.parent / "zsh")}
        args = [exe, "-f", "-c"] if shell == "zsh" else [exe, "-c"]
        done = subprocess.run([*args, ("keep=~/dotfiles-before\n" if keep else "") + text], env=env, cwd=self.root, capture_output=True,
                              text=True, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def read(self, name):
        path = self.root / name
        return path.read_text() if path.exists() else None


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "h")


def test_the_first_look_prints_each_heading_and_the_rules_it_reads(home):
    home.tool("apply-status", "echo 'base deployed head abc'")
    home.lists([], [".dot/a"])
    if sys.platform != "darwin":
        home.tool("defaults", '[ "$3" = allowManagedPermissionRulesOnly ] && echo 1')
    home.put(".local/share/chezmoi/tests/apply-suites.py", "")
    text = block("== 1 the last apply")
    # As written first: on macOS this reads the real place, so only its headings are looked at.
    _code, out = home.run(text)
    for n in range(1, 22):
        need("== %d " % n in out, "look: heading %d is missing" % n)
    for key in ("allowManagedHooksOnly", "allowManagedPermissionRulesOnly", "managedSourcesBehavior", "sandbox"):
        need(re.search(r"(?m)^%s: \S" % key, out), "look: no profile line for " + key)
    need("base deployed head abc" in out, "look: the last apply is missing")
    need("exit 0, and 0 with no line above is clean" in out, "look: the nested-data guard did not run")
    # Then a made-up place, with a folder name that holds a space, as the real one does.
    need(MANAGED in text, "look: the block names another place for the managed settings")
    home.put("m x/managed-settings.json", '{"allowManagedHooksOnly": true, "other": "HIDDEN"}')
    home.put("m x/managed-settings.d/a.json", '{"sandbox": {"enabled": true}}')
    _code, out = home.run(text.replace(MANAGED, str(home.root / "m x")))
    need('"allowManagedHooksOnly": true' in out, "look: the managed file was not read")
    need('"enabled": true' in out, "look: the managed folder was not read")
    need("HIDDEN" not in out, "look: a key that nobody asked for was printed")


def test_the_search_of_the_projects_prunes_and_keeps_out(home):
    for name in ("a/.pre-commit-config.yaml", "kept out/.pre-commit-config.yaml", "b/node_modules/x/.pre-commit-config.yaml"):
        home.put("Devel/" + name)
    for name in ("a/tools/x.sh", "kept out/x.sh", "other/k/x.sh", "a/.claude/worktrees/w/x.sh", "b/package.json"):
        home.put("Devel/" + name, RESET)
    home.put("Devel/b/clean.sh", "no")
    text = block("== projects that use pre-commit")

    def found(text):
        _code, out = home.run(text)
        need(out.rstrip().endswith("end"), "search: it did not reach its end")
        return {line.split("/Devel/", 1)[1] for line in out.splitlines() if "/Devel/" in line}

    everywhere = {"a/.pre-commit-config.yaml", "a/tools/x.sh", "b/package.json"}
    need(found(text) == everywhere | {"kept out/.pre-commit-config.yaml", "kept out/x.sh", "other/k/x.sh"},
         "search: the wrong files with nothing kept out")
    need('skip1=""; skip2=""' in text, "search: the block has no skip1 and skip2 to fill")
    kept = text.replace('skip1=""; skip2=""', 'skip1="$HOME/Devel/kept out"; skip2="$HOME/Devel/other"')
    need(found(kept) == everywhere, "search: a kept-out folder was opened, or another file was lost")


def under(out, n):
    """What the first block printed under heading N."""
    part = re.split(r"(?m)^== %d [^\n]*\n" % n, out)
    need(len(part) == 2, "look: heading %d is missing or stands twice" % n)
    return re.split(r"(?m)^== ", part[1])[0]


def test_the_first_look_names_what_the_newer_entries_ask_about(home):
    home.tool("apply-status", "echo 'base deployed head abc'")
    home.tool("chezmoi-overlay", 'case "$1" in source-path) echo "$HOME/layer src";; state) cat "$HOME/state";; *) echo .dot/a;; esac')
    home.put("state", "{}\n")
    base = home.root / ".local/share/chezmoi"
    if sys.platform != "darwin":
        home.tool("defaults", "exit 1")
    home.put(".local/share/chezmoi/tests/apply-suites.py", "")
    home.put(".local/share/chezmoi/setup/login-places",
             "# a comment\n\n~/.npmrc\tnpm\n~/.config/absent/\tNothing\n~/A b/\tSpaced\n")
    subprocess.run(["git", "init", "-q", str(base)], check=True)
    home.put(".local/share/chezmoi/.gitignore", "*.log\n")
    home.put(".local/share/chezmoi/home/dot_x", "tracked")
    subprocess.run(["git", "-C", str(base), "add", "home/dot_x"], check=True)
    text = block("== 1 the last apply")
    _code, out = home.run(text)
    need(under(out, 21).split("\n")[0] == "0", "look: a layer with no record of a script isn't said")
    for n in (*range(11, 17), 18, 19, 20):
        need(not under(out, n).strip(), "look: heading %d found something in a home that has nothing" % n)
    need("nightlyAudit: not set" in under(out, 10), "look: an unset nightlyAudit is not said")
    home.put(".config/chezmoi/chezmoi.toml", "[data]\n    nightlyAudit = true\n")
    home.put("layer src/home/.chezmoiexternal.toml", "x")
    home.put("layer src/.git/.chezmoiexternal", "HIDDEN")
    home.put("layer src/hooks/pre-commit", "exec hook-launcher /x/tool\n")
    home.put("layer src/run_onchange_after_trust.sh.tmpl", 'exec "$py" "$tool"\n')
    home.put("layer src/bin/apply-both", "chezmoi apply && chezmoi-overlay --no-pager apply\n")
    home.put(".dotlocal/claude/settings-declared", "seats=$(fleet-decl canonicals)\n")
    home.put(".config/dotfiles/alert", "HIDDEN")
    home.put(".npmrc", "HIDDEN")
    home.put("A b/x", "HIDDEN")
    for name in ("new", "old.log", "__pycache__/x.pyc", "a b"):
        home.put(".local/share/chezmoi/home/" + name, "HIDDEN")
    for name in ("home/bare/in", "home/__pycache__/bare", "docs/bare"):
        (base / name).mkdir(parents=True)
    home.put(".local/share/chezmoi/home/cached/deep/__pycache__/x.pyc", "HIDDEN")
    home.put(".local/share/chezmoi/other.log", "HIDDEN")
    home.put(".homebrew/Brewfile", "HIDDEN")
    home.put(".Brewfile", "HIDDEN")
    home.put("layer src/bin/brews", 'brew bundle --file "$HOME/.local/share/chezmoi/Brewfile"\n')
    home.put("state", '"runAt": "x"\n"runAt": "y"\n')
    for skipped in (".claude", "node_modules"):
        for name in (".chezmoiexternal.toml", "hook", "trust", "both"):
            home.put("layer src/%s/%s" % (skipped, name),
                     'hook-launcher /y\nexec "$py" "$tool"\nchezmoi-overlay apply\nbrew bundle --file Brewfile\n')
    _code, out = home.run(text)
    for n in (11, 12, 14, 16):
        need("/.claude/" not in under(out, n) and "/node_modules/" not in under(out, n),
             "look: heading %d searched a folder that heading 4 leaves out" % n)
    ten = under(out, 10)
    need(re.search(r"(?m)^Python 3\.\d+", ten), "look: no version of the system's Python")
    need(re.search(r"(?m)^git version \d", ten), "look: no version of Git")
    need("nightlyAudit = true" in ten, "look: the nightly switch is missing")
    for n, what in ((11, "/home/.chezmoiexternal.toml"), (12, "exec hook-launcher"), (13, "fleet-decl canonicals"),
                    (14, 'exec "$py" "$tool"'), (15, "/.config/dotfiles/alert"), (16, "chezmoi-overlay --no-pager apply")):
        need(what in under(out, n), "look: heading %d misses its find" % n)
    need(sorted(under(out, 18).split("\n")[:-1]) == ["home/a b", "home/bare/", "home/cached/", "home/new", "home/old.log"],
         "look: the wrong files and folders that would land by mistake")
    need(under(out, 19).split("\n")[:2] == ["~/.homebrew/Brewfile", "~/.Brewfile"], "look: Homebrew's own lists are missing")
    need(re.findall(r"layer src/([^:]*):", under(out, 20)) == ["bin/brews"], "look: the wrong old places")
    need(under(out, 21).split("\n")[0] == "2", "look: the layer's record was not counted")
    need("/.git/" not in under(out, 11), "look: Git's own folder was searched")
    need(under(out, 17).split("\n")[:2] == ["~/.npmrc (npm)", "~/A b/ (Spaced)"], "look: the wrong login places")
    need("HIDDEN" not in out, "look: the content of a file was printed")


def test_the_first_look_starts_no_python_of_apple_without_its_tools(home):
    home.tool("apply-status", "echo 'base deployed head abc'")
    home.lists([], [".dot/a"])
    home.tool("defaults", "exit 1")
    home.tool("uname", "echo Darwin")
    home.tool("xcode-select", "exit 2")
    home.put(".local/share/chezmoi/tests/apply-suites.py", "")
    text = block("== 1 the last apply")
    _code, out = home.run(text)
    ten = under(out, 10)
    need("not started" in ten and not re.search(r"(?m)^Python \d", ten), "look: Apple's Python was started")
    need(re.search(r"(?m)^git version \d", ten), "look: the rest of heading 10 was lost")
    home.tool("xcode-select", "exit 0")
    _code, out = home.run(text)
    need(re.search(r"(?m)^Python 3\.", under(out, 10)), "look: with the tools, no version of the system's Python")


def test_the_one_file_apply_has_its_folder_made_first(home):
    code, _out = home.run(block("mkdir -p ~/.dotlocal/sandbox-grants"))
    need(code == 0 and (home.root / ".dotlocal/sandbox-grants").is_dir(), "folder: it was not made")


def test_the_newer_python_is_installed_only_where_it_is_missing(home):
    py = ".local/share/mise/installs/python/3.15/bin/python3"
    home.tool("mise", 'echo "$PWD: $*" >> "$HOME/mise.log"\nmkdir -p "$HOME/%s" && rmdir "$HOME/%s" && '
              'printf x > "$HOME/%s" && chmod 755 "$HOME/%s"' % (py, py, py, py))
    text = block("mise install python@3.15")
    for _ in range(2):
        code, out = home.run(text)
        need(code == 0 and out.rstrip().endswith(py), "newer Python: it did not print the path")
    need(home.read("mise.log") == "%s: install python@3.15\n" % os.path.realpath(home.root),
         "newer Python: not installed once, from the home folder")


def test_the_downloads_are_compared_before_the_apply(home):
    home.tool("chezmoi", 'printf "%s\\n" "$@" > "$HOME/asked"; ls -A "$3" > "$HOME/cache"')
    text = block("chezmoi status --cache")
    code, _out = home.run(text)
    need(code == 0, "downloads: the block failed")
    asked = home.read("asked").split("\n")
    need(asked[:2] == ["status", "--cache"] and home.read("cache") == "", "downloads: not a status with a new folder")
    entry = re.search(r"(?ms)chezmoi status --cache \"\$\(mktemp -d\)\" (.*?)\n  ```",
                      (REPO / "CHANGELOG.md").read_text().split("\n" + TITLE, 1)[0])
    need(entry, "downloads: the entry's own block is gone")
    want = entry.group(1).replace("\\\n", " ").replace("~", str(home.root)).split()
    need(len(want) == 4 and asked[3:-1] == want, "downloads: other targets than the entry names")


def test_the_doctor_before_the_apply_says_its_exit_status(home):
    home.put(".local/share/chezmoi/setup/overlay-doctor", "echo '  MISSING     x'\nexit 1\n")
    _code, out = home.run(block("setup/overlay-doctor; echo"))
    need("exit 1" in out, "doctor: a layer that lacks a file did not show its exit status")


def checkout_with_strays(home):
    """A base checkout with one tracked file, ignored caches, and strays of every awkward kind."""
    base = home.root / ".local/share/chezmoi"
    subprocess.run(["git", "init", "-q", str(base)], check=True)
    for name in ("home/dot_x", "home/d/tracked", "home/__pycache__/x.pyc", "home/d/__pycache__/y.pyc", "other.log"):
        home.put(".local/share/chezmoi/" + name, name)
    home.put(".local/share/chezmoi/.gitignore", "*.log\n")
    subprocess.run(["git", "-C", str(base), "add", "-f", "home/dot_x", "home/d/tracked"], check=True)
    return base


# Each stray file, each stray folder that holds no file, and what stays.
STRAY_FILES = ("home/a b/n\u00e9w.log", "home/d/-dash", "home/d/{}", "home/d/*", "home/-d/in.log", "home/{}/x",
               "home/*/y", "home/d/link")
BARE = ("home/b c/d/e", "home/cached/__pycache__", "home/cached2/deep/__pycache__", "home/d/{} empty", "home/-e",
        "home/*e/in")
STAYS = ("home/dot_x", "home/d/tracked", "home/__pycache__/x.pyc", "home/d/__pycache__/y.pyc", "docs/bare", "other.log")


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_a_stray_file_or_folder_of_the_checkout_is_moved_out_and_no_other(home, shell):
    base = checkout_with_strays(home)
    for name in STRAY_FILES[:-1]:
        home.put(".local/share/chezmoi/" + name, name)
    (base / "home/d/link").symlink_to("../dot_x")
    for name in BARE:
        (base / name).mkdir(parents=True)
    for name in ("home/cached/__pycache__/x.pyc", "home/cached2/deep/__pycache__/x.pyc"):
        home.put(".local/share/chezmoi/" + name, name)
    (base / "docs/bare").mkdir(parents=True)
    (home.root / "dotfiles-before").mkdir()
    text = block("dotfiles-before/stray")

    def kept(name):
        return [p for p in home.root.glob("dotfiles-before/stray.*/**/*") if str(p).endswith("/" + name)]

    for _ in range(2):
        code, out = home.run(text, shell)
        need(code == 0 and out.rstrip().endswith("no stray file is left"), "stray: it did not print its last line")
    for name in STRAY_FILES + BARE:
        need(not (base / name).exists() and len(kept(name)) == 1, "stray: not moved and kept once: " + name)
    for name in ("home/a b", "home/b c", "home/cached", "home/cached2", "home/-d", "home/{}", "home/*", "home/*e"):
        need(not (base / name).exists(), "stray: the folder is left: " + name)
    for name in STAYS:
        need((base / name).exists(), "stray: moved, though it belongs: " + name)
    # A second stray of the same name replaces nothing.
    home.put(".local/share/chezmoi/home/d/-dash", "second")
    home.put(".local/share/chezmoi/home/b c/d/e/f", "second")
    code, out = home.run(text, shell)
    need(code == 0 and out.rstrip().endswith("no stray file is left"), "stray: the second time, no last line")
    need(sorted(p.read_text() for p in kept("home/d/-dash")) == ["home/d/-dash", "second"], "stray: a copy was replaced")


def test_the_stray_block_says_nothing_is_left_only_where_that_is_so(home):
    (home.root / "dotfiles-before").mkdir()
    text = block("dotfiles-before/stray")
    _code, out = home.run(text)
    need("no stray file is left" not in out, "stray: the last line, with no checkout")
    base = checkout_with_strays(home)
    (base / "home/bare").mkdir()
    # A folder that cannot be moved, with no stray file beside it.
    home.tool("mv", "exit 1")
    _code, out = home.run(text)
    need((base / "home/bare").is_dir() and "no stray file is left" not in out, "stray: the last line, with a folder left")


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
@pytest.mark.parametrize("failing", ["*", "*--others*", '*"ls-files -- home"', '*"ls-files -- home/d"',
                                     '*"ls-files -- home/bare"'])
def test_where_git_fails_the_stray_block_moves_nothing_that_git_did_not_call_untracked(home, shell, failing):
    base = checkout_with_strays(home)
    home.put(".local/share/chezmoi/home/d/new.log", "x")
    (base / "home/bare").mkdir()
    (home.root / "dotfiles-before").mkdir()
    text = block("dotfiles-before/stray")
    home.tool("git", 'case "$*" in %s) exit 128;; esac\nexec "%s" "$@"' % (failing, shutil.which("git")))
    _code, out = home.run(text, shell)
    need("no stray file is left" not in out, "stray: the last line, though git failed")
    for name in STAYS:
        need(name == "docs/bare" or (base / name).exists(), "stray: moved, though git failed: " + name)
    if failing == "*":
        need((base / "home/d/new.log").exists() and (base / "home/bare").is_dir(), "stray: moved with no word of git")
    if failing.endswith('home/bare"'):
        need((base / "home/bare").is_dir(), "stray: moved the folder that git failed on")
    (home.tools / "git").unlink()
    code, out = home.run(text, shell)
    need(code == 0 and out.rstrip().endswith("no stray file is left"), "stray: run again, no last line")


def test_the_first_look_shows_a_folder_that_it_cannot_read(home):
    home.tool("apply-status", "echo 'base deployed head abc'")
    home.lists([], [".dot/a"])
    home.tool("defaults", "exit 1")
    base = checkout_with_strays(home)
    home.put(".local/share/chezmoi/tests/apply-suites.py", "")
    locked = base / "home/locked"
    locked.mkdir(mode=0)
    try:
        if os.access(locked, os.R_OK):
            pytest.skip("this user reads every folder")
        _code, out = home.run(block("== 1 the last apply"))
    finally:
        locked.chmod(0o700)
    need(re.search(r"(?m)^find: .*home/locked", out), "look: heading 18 hides the error of find")


def test_the_entry_of_the_move_finds_a_stray_file_and_an_empty_folder(home):
    base = checkout_with_strays(home)
    home.put(".local/share/chezmoi/home/new.log", "x")
    home.put(".local/share/chezmoi/home/cached/__pycache__/x.pyc", "x")
    (base / "home/bare/in").mkdir(parents=True)
    code, out = home.run(block("ls-files --others -- home", move_entry()))
    named = {line for line in out.splitlines() if "__pycache__" not in line}
    need(code == 0 and named == {"home/new.log", "home/bare", "home/cached"}, "entry: the wrong files and folders")


def test_the_entry_of_the_move_installs_from_the_list_in_the_checkout(home):
    top = home.root / "top"
    home.put("top/home/dot_homebrew/Brewfile", "x")
    home.tool("chezmoi", 'echo "%s"' % top)
    home.tool("brew", '[ "$1 $2" = "bundle --file" ] && [ -f "$3" ] && echo installed')
    code, out = home.run(block("rev-parse --show-toplevel) && brew bundle", move_entry()))
    need(code == 0 and out.strip() == "installed", "entry: the command names no list that is there")


def test_a_command_of_the_users_own_takes_the_check_from_the_checkouts_top():
    line = re.search(r"python3 (\S+)/tests/apply-suites.py\" settings", section())
    need(line and line.group(1) == '"$b' and "b=$(chezmoi git -- rev-parse --show-toplevel) && python3" in section(),
         "own command: tests/ is not taken from the checkout's top")


def test_each_file_of_the_checkout_that_a_command_opens_is_there():
    named = set(re.findall(r"~/\.local/share/chezmoi/([\w./-]*\w)", section()))
    need({source_path("dot_homebrew/Brewfile"), source_path("private_dot_local/bin/executable_fleet-decl")} <= named,
         "places: the Brewfile or fleet-decl isn't named below home/")
    need(not [n for n in named if not (REPO / n).exists()], "places: a file that isn't in the checkout is named")


@pytest.mark.parametrize("shell", ["zsh", "sh"])
def test_a_leftover_folder_of_the_checkout_is_moved_aside(home, shell):
    home.put(".local/share/chezmoi/home/dot_x/old.log", "x")
    home.put("dotfiles-before/list")
    text = block("leftover-home")
    for said in ("moved aside", "no leftover"):
        code, out = home.run(text, shell)
        need(code == 0 and out.strip() == said, "leftover folder: it did not print: " + said)
    need(home.read("dotfiles-before/leftover-home/dot_x/old.log") == "x", "leftover folder: not kept")


OLD = [".zshrc", ".local/bin/kb", ".claude/settings.json"]
NEW = [".zshrc", ".claude/settings.json", ".claude/agents/builder.md", ".claude/agents/critic.md", ".local/bin/asks",
       "Library/A b/x", ".homebrew/Brewfile"]


@pytest.fixture
def saved(home):
    """A home on the old version, saved, then on the new one, with the new version's list taken."""
    for name in OLD:
        home.put(name, "old")
    home.put(".claude/settings.json", "SAVED")
    home.put(".claude/agents/builder.md", "THEIRS")
    home.put(".config/chezmoi/chezmoi.toml", "c")
    home.put(".config/kb/config.toml", "kb")
    home.put(".homebrew/Brewfile", "MINE")
    home.put(".local/share/chezmoi/CHANGELOG.md", "steps")
    home.put("Devel/real.yaml", "record")
    (home.root / "Devel/mani.yaml").symlink_to("real.yaml")
    home.tool("apply-status", "echo deployed head abc")
    save = block("mkdir -m 700")
    code, out = home.run(save)
    need(code == 0 and out.rstrip().endswith("saved"), "save: it did not print saved")
    code, out = home.run(save)
    need(code != 0 and "saved" not in out.split(), "save: a second run did not refuse")
    for name in NEW:
        home.put(name, "new")
    home.put(".dot/new", "new")
    for name in (".config/kb/config.toml", ".local/bin/kb"):
        (home.root / name).unlink()
    home.lists(NEW, [".dot/a", ".dot/new"])
    code, out = home.run(block('new.base" &&'))
    need(code == 0 and "listed" in out, "list of the new version: it did not print listed")
    return home


def test_a_listing_that_fails_does_not_print_listed(saved):
    saved.lists(None, [".dot/a"])
    code, out = saved.run(block('old.base" &&'))
    need(code != 0 and "listed" not in out, "list of the old version: a failure still printed listed")
    need(not (saved.root / "dotfiles-before/leftover").exists(), "list of the old version: a failure left a list to act on")


def test_going_back_moves_aside_only_what_is_new_and_puts_the_saved_files_back(saved):
    for name in OLD:
        saved.put(name, "old")
    saved.lists(OLD, [".dot/a"])
    code, out = saved.run(block('old.base" &&'))
    need(code == 0 and "listed" in out, "list of the old version: it did not print listed")
    saved.run(block("while IFS"))
    for name in (".claude/agents/critic.md", ".local/bin/asks", "Library/A b/x", ".dot/new", ".homebrew/Brewfile"):
        need(saved.read(name) is None, "move aside: still in place: " + name)
        need(saved.read("dotfiles-before/leftover-files/" + name) == "new", "move aside: not kept: " + name)
    need(saved.read(".zshrc") == "old", "move aside: a file of both versions was moved")
    # The last block that unpacks the saved files is step 6; step 3 unpacks them too, with git commands before.
    code, _out = saved.run(block("tar -C ~"))
    need(code == 0, "put back: tar failed")
    for name, text in ((".claude/settings.json", "SAVED"), (".claude/agents/builder.md", "THEIRS"),
                       (".config/kb/config.toml", "kb"), ("Devel/mani.yaml", "record"), (".local/bin/kb", "old"), (".homebrew/Brewfile", "MINE"),
                       ("dotfiles-before/CHANGELOG.md", "steps")):
        need(saved.read(name) == text, "put back: wrong content: " + name)
    need((saved.root / "Devel/mani.yaml").is_symlink(), "put back: the record is no longer a link")


# A base in its three states. `changed` reads another text in the new version, `same` doesn't, `renamed` has
# another word in its name there, `added` is only in the new version, and the last two run once and always.
SCRIPTS_OF = {
    "old": {"run_onchange_after_changed.sh": "1", "run_onchange_after_same.sh": "1", "run_onchange_renamed.sh": "1",
            "run_once_after_once.sh": "1", "run_after_always.sh": "1"},
    "new": {"run_onchange_after_changed.sh": "2", "run_onchange_after_same.sh": "1", "run_onchange_after_renamed.sh": "2",
            "run_onchange_after_added.sh": "1", "run_once_after_once.sh": "1", "run_after_always.sh": "1"},
}


class Base:
    """The real chezmoi on a made-up checkout, home and record. Each script writes its name down, and fails
    where the home holds `broken-<name>`. NAME is `chezmoi` for the base, `chezmoi-overlay` for a layer."""

    def __init__(self, home, name="chezmoi"):
        exe = shutil.which("chezmoi")
        if not exe:
            pytest.skip("chezmoi not installed")
        self.home, self.name, self.top = home, name, home.root / ".local/share" / name
        # The old base's two apply hooks: its suites before, which fail where the home holds `suites-fail`,
        # and the record of a finished apply after.
        home.put("empty.toml", '[hooks.apply.pre]\ncommand = "sh"\nargs = ["-c", \'[ ! -e "$HOME/suites-fail" ] || '
                 '{ echo "Apply ABORTED, nothing was deployed" >&2; exit 1; }\']\n'
                 '[hooks.apply.post]\ncommand = "sh"\nargs = ["-c", \'echo done >> "$HOME/post"\']\n')
        home.tool(name, 'exec "%s" --config "$HOME/empty.toml" --source "$HOME/.local/share/%s" --destination "$HOME" '
                  '--persistent-state "$HOME/%s.db" --cache "$HOME/cache-%s" --no-tty "$@"' % (exe, name, name, name))

    def checkout(self, version, moved=False):
        if self.top.exists():
            shutil.rmtree(self.top)
        top = ".local/share/%s/" % self.name
        folder = top + ("home/" if moved else "")
        if moved:
            self.home.put(top + ".chezmoiroot", "home\n")
        self.home.put(folder + "dot_file", version)
        self.home.put(folder + "zz_file", version)
        for name, text in SCRIPTS_OF[version].items():
            word = name.rpartition("_")[2].removesuffix(".sh")
            self.home.put(folder + (".chezmoiscripts/" if moved else "") + name,
                          '#!/bin/sh\n# %s\n[ ! -e "$HOME/broken-%s" ] || exit 1\necho %s >> "$HOME/ran"\n' % (text, word, word))

    def ask(self, *args):
        code, out = self.home.run(self.name + " " + " ".join(args), "sh")
        need(code == 0, "record: chezmoi failed: " + args[0])
        return out

    def apply(self, version, moved=False):
        """The scripts that ran."""
        self.checkout(version, moved)
        self.home.put("ran")
        self.ask("apply", "--force")
        return set(self.home.read("ran").split())

    def would_run(self):
        """What chezmoi's own status names, without the one that always runs."""
        lines = self.ask("status", "--include=scripts").splitlines()
        return {Path(line[3:]).stem for line in lines} - {"always"}


@pytest.fixture
def base(home):
    home.put("dotfiles-before/list")
    made = Base(home)
    need(made.apply("old") == {"changed", "same", "renamed", "once", "always"}, "record: the first apply ran other scripts")
    return made


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_going_back_from_the_moved_layout_runs_the_scripts_again(base, shell):
    # Without the move, the names stay, and the old version runs again what the new one had changed.
    base.apply("new")
    base.checkout("old")
    unmoved = base.would_run()
    need(unmoved == {"changed", "renamed"}, "scripts: the control without the move names others")
    base.apply("old")
    need(base.apply("new", moved=True) >= {"changed", "renamed", "added"}, "scripts: the move ran none")
    base.checkout("old")
    need(base.would_run() == set(), "scripts: the fault that the block mends is gone, so this test shows nothing")
    text = block("--bucket=entryState")
    for _ in range(2):    # the second time there is no record left
        code, out = base.home.run(text, shell)
        need(code == 0 and out.strip() == "forgotten", "scripts: the block did not print forgotten alone")
    need(base.would_run() == {"changed", "same", "renamed"}, "scripts: the wrong ones would run")
    need(".file" in base.ask("state", "get-bucket", "--bucket=entryState"), "scripts: the record of a file is gone")
    base.home.put("ran")
    base.ask("apply", "--force", "~/.file")
    need(base.home.read("ran") == "", "scripts: the apply of a path ran some, so the plain one after it would not")
    need(base.apply("old") == {"changed", "same", "renamed", "always"}, "scripts: the wrong ones ran")
    # On another day the new version's own scripts run once more too.
    need(base.apply("new", moved=True) == {"changed", "same", "renamed", "added", "always"},
         "scripts: a second try of the new version leaves some out")


def test_a_record_that_cannot_be_read_or_changed_does_not_print_forgotten(base):
    text = block("--bucket=entryState")
    real = base.home.read(".local/bin/chezmoi")
    for word in ("get-bucket", "delete"):
        base.home.put(".local/bin/chezmoi", real.replace("#!/bin/sh\n", '#!/bin/sh\n[ "$2" = %s ] && exit 1\n' % word))
        code, out = base.home.run(text)
        need(code != 0 and "forgotten" not in out, "scripts: a failing %s still printed forgotten" % word)


def test_a_delete_that_fails_before_the_last_does_not_print_forgotten(base):
    text = block("--bucket=entryState")
    real = base.home.read(".local/bin/chezmoi")
    base.home.put(".local/bin/chezmoi", real.replace(
        "#!/bin/sh\n", '#!/bin/sh\nif [ "$2" = delete ] && mkdir "$HOME/failed-once" 2>/dev/null; then exit 1; fi\n'))
    code, out = base.home.run(text)
    need(code != 0 and "forgotten" not in out, "scripts: one failed delete still printed forgotten")
    code, out = base.home.run(text)
    need(code == 0 and out.strip() == "forgotten", "scripts: run again, the block did not print forgotten")


def test_the_block_runs_again_in_a_new_terminal_and_once_jq_is_there(base):
    text = block("--bucket=entryState")
    code, out = base.home.run(text, keep=False)
    need("forgotten" not in out, "scripts: with no keep, it printed forgotten")
    typed = re.search(r"In a new terminal, type `(keep=[^`]+)`", section())
    need(typed, "scripts: nothing says what a new terminal needs")
    base.home.tool("jq", "exit 127")
    code, out = base.home.run(typed.group(1) + "\n" + text, keep=False)
    need("forgotten" not in out, "scripts: with no jq, it printed forgotten")
    need("`brew install jq`" in section(), "scripts: nothing says what to do without jq")
    (base.home.tools / "jq").unlink()
    code, out = base.home.run(typed.group(1) + "\n" + text, keep=False)
    need(code == 0 and out.strip() == "forgotten", "scripts: the advice did not lead to forgotten")


@pytest.mark.parametrize("broken", ["changed", "renamed"])
def test_a_script_that_fails_leaves_the_rest_to_keep_going(base, broken):
    base.apply("new")
    base.checkout("old")
    base.ask("state", "delete-bucket", "--bucket=entryState")
    base.home.put("ran")
    base.home.put("broken-" + broken)
    code, _out = base.home.run("chezmoi apply --force", "sh")
    need(code != 0, "scripts: the apply with a failing script did not stop")
    need("chezmoi apply --keep-going" in section(), "scripts: nothing says what to do when a script fails")
    code, _out = base.home.run("chezmoi apply --keep-going --force", "sh")
    need(code != 0, "scripts: keep-going hid the failure")
    need(set(base.home.read("ran").split()) >= {"changed", "same", "renamed"} - {broken}, "scripts: a script was left out")
    need(base.home.read("zz_file") == "old", "scripts: a file was left in the new version")
    (base.home.root / ("broken-" + broken)).unlink()
    base.home.put("ran")
    base.ask("apply", "--force")
    need(broken in base.home.read("ran").split(), "scripts: the failed one did not run again")


def in_place(base, shell="zsh"):
    """(the check before step 5 says go, what it printed)."""
    code, out = base.home.run(block("old files in place"), shell)
    return code == 0 and out.rstrip().endswith("old files in place"), out


@pytest.fixture
def gone_back(base):
    """The new version applied, and the sources on the old one, with no apply of it yet."""
    base.home.tool("chezmoi-overlay", "exit 0")
    base.apply("new")
    base.checkout("old")
    base.home.put("dotfiles-before/list")
    code, out = base.home.run(block("--bucket=entryState"))
    need(code == 0 and out.strip() == "forgotten", "going back: the scripts were not forgotten")
    base.home.put("ran")
    base.home.put("post")
    return base


def old_apply(base, more=""):
    return base.home.run("chezmoi apply --force" + more, "sh")


def files(base):
    return [base.home.read(".file"), base.home.read("zz_file")]


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_an_aborted_apply_leaves_the_new_version_and_the_check_says_stop(gone_back, shell):
    base = gone_back
    base.apply("new")
    base.checkout("old")
    base.home.put("ran")
    base.home.put("suites-fail")
    for more in ("", " --keep-going"):
        code, out = old_apply(base, more)
        need(code != 0 and "Apply ABORTED" in out, "abort: the failing hook did not stop the apply")
        need(files(base) == ["new", "new"] and not base.home.read("ran"), "abort: the apply wrote or ran something")
    go, out = in_place(base, shell)
    need(not go and ".file" in out and "zz_file" in out, "check: it did not name the files and say stop")


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_after_a_good_apply_the_check_says_go(gone_back, shell):
    code, _out = old_apply(gone_back)
    need(code == 0 and files(gone_back) == ["old", "old"], "apply: it did not work")
    go, out = in_place(gone_back, shell)
    need(go, "check: a good apply did not pass")


def test_a_failed_script_under_keep_going_passes_the_check_and_records_no_end(gone_back):
    gone_back.home.put("broken-changed")
    code, _out = old_apply(gone_back, " --keep-going")
    need(code != 0 and files(gone_back) == ["old", "old"], "keep-going: the rest was not applied")
    need(in_place(gone_back)[0], "check: a failed script turned it red")
    need(not gone_back.home.read("post"), "keep-going: the post hook ran")
    said = re.search(r"(?m)^9\. Check:.*$", section())
    need(said and "`--keep-going`" in said.group(0) and "`incomplete`" in said.group(0),
         "step 9: it does not say what apply-status shows then")


def test_a_file_that_was_kept_passes_the_check_and_one_left_behind_does_not(gone_back):
    gone_back.home.put("zz_file", "the user's own")
    need(not in_place(gone_back)[0], "check: a kept file must not hide one that the apply did not reach")
    code, _out = old_apply(gone_back, " ~/.file")
    need(code == 0 and gone_back.home.read("zz_file") == "the user's own", "apply: the kept file was replaced")
    need(in_place(gone_back)[0], "check: a kept file, or a script that has not run, turned it red")


@pytest.mark.parametrize("layer", ["echo ' M .x'", "exit 1"])
def test_the_check_says_stop_for_the_layer_too(gone_back, layer):
    old_apply(gone_back)
    gone_back.home.tool("chezmoi-overlay", layer)
    need(not in_place(gone_back)[0], "check: a layer that is not in place, or cannot be read, passed")


def test_with_no_private_layer_the_check_drops_the_word_and_still_checks(gone_back):
    need("take `chezmoi-overlay` out of the check's first line" in section(), "check: nothing says what to do with no layer")
    text = block("old files in place").replace("for c in chezmoi chezmoi-overlay; do", "for c in chezmoi; do")
    (gone_back.home.tools / "chezmoi-overlay").unlink()
    code, out = gone_back.home.run(text)
    need(code != 0 and "old files in place" not in out, "check: with no layer, it passed before the apply")
    old_apply(gone_back)
    code, out = gone_back.home.run(text)
    need(code == 0 and out.strip() == "old files in place", "check: with no layer, it did not pass")


def test_the_guards_are_not_passed_with_keep_going_since_it_would_pass_them(gone_back):
    gone_back.home.put(".local/share/chezmoi/run_before_preserve-claude-md.sh", "#!/bin/sh\nexit 1\n")
    code, _out = old_apply(gone_back)
    need(code != 0 and files(gone_back) == ["new", "new"], "guard: it did not stop the apply")
    old_apply(gone_back, " --keep-going")
    need(files(gone_back) == ["old", "old"], "guard: keep-going did not pass it, so this test shows nothing")
    text = section()
    do = text.find("do what the script says")
    keep = text.find("`chezmoi apply --keep-going`")
    need(-1 < do < keep, "guard: keep-going stands before doing what the script says")
    need("never pass them with `--keep-going`" in text and "`preserve-claude-md`" in text
         and "`check-required-brew-tools`" in text, "guard: nothing forbids keep-going for the two that stop on purpose")


def test_after_an_aborted_apply_the_new_version_is_whole_again(gone_back):
    gone_back.home.put("suites-fail")
    old_apply(gone_back)
    said = section()
    need("Apply ABORTED, nothing was deployed" in said, "abort: the text does not name the message")
    need(said.count("`git switch main` in both sources, then part 3 from step 3") == 1, "abort: no way to a whole state")
    need("put the machine back on the new version, as above" in said, "check: a check that cannot pass gives no way on")
    (gone_back.home.root / "suites-fail").unlink()
    gone_back.checkout("new")
    code, _out = old_apply(gone_back)
    need(code == 0 and files(gone_back) == ["new", "new"], "abort: the new version did not come back")
    need(in_place(gone_back)[0], "abort: the machine is not whole")


def test_the_check_stands_right_before_step_5():
    text = section()
    places = [text.find(mark) for mark in ("chezmoi apply --force ~/.claude/standards", "Apply ABORTED",
                                           "old files in place", "5. List what the old version manages")]
    need(-1 not in places and places == sorted(places), "check: it stands at another place")


@pytest.mark.parametrize("moved", [False, True])
def test_the_layer_that_moved_is_told_apart_and_its_scripts_run_again(home, moved):
    layer = Base(home, "chezmoi-overlay")

    def git(*args):
        return subprocess.run(["git", "-C", str(layer.top), "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                               "commit.gpgsign=false", *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(version, moved):
        if layer.top.exists():
            for path in layer.top.iterdir():
                if path.name != ".git":
                    shutil.rmtree(path) if path.is_dir() else path.unlink()
        folder = ".local/share/chezmoi-overlay/" + ("home/" if moved else "")
        if moved:
            home.put(".local/share/chezmoi-overlay/.chezmoiroot", "home\n")
        home.put(folder + (".chezmoiscripts/" if moved else "") + "run_onchange_after_layer.sh",
                 '#!/bin/sh\n# %s\necho layer >> "$HOME/ran"\n' % version)
        git("add", "-A")
        git("commit", "-q", "-m", version)

    layer.top.mkdir(parents=True)
    git("init", "-q", "-b", "main")
    commit("old", False)
    old = git("rev-parse", "HEAD")
    commit("new", moved)
    git("switch", "-q", "--detach", old)
    layer.ask("apply", "--force")
    git("switch", "-q", "main")
    layer.ask("apply", "--force")
    git("switch", "-q", "--detach", old)
    look = block("--diff-filter=D").replace("OVERLAY_HEAD", old)
    code, out = home.run(look)
    need(code == 0 and bool(out.strip()) == moved, "layer: the command does not tell whether it moved")
    home.put("ran")
    layer.ask("apply", "--force")
    need(home.read("ran").split() == ([] if moved else ["layer"]), "layer: the control ran other scripts")
    if not moved:
        return
    text = block("--bucket=entryState")
    need("c=chezmoi;" in text and "`c=chezmoi-overlay`" in section(), "layer: the block has no word to change")
    home.put("dotfiles-before/list")
    code, out = home.run(text.replace("c=chezmoi;", "c=chezmoi-overlay;"))
    need(code == 0 and out.strip() == "forgotten", "layer: the block did not print forgotten")
    home.put("ran")
    layer.ask("apply", "--force")
    need(home.read("ran").split() == ["layer"], "layer: its script did not run again")


def test_the_scripts_are_forgotten_after_the_sources_are_back_and_before_the_old_apply():
    text = section()
    places = [text.find(mark) for mark in ("switch --detach BASE_HEAD", "--bucket=entryState", "chezmoi apply --force ~/.claude/standards")]
    need(-1 not in places and places == sorted(places), "scripts: the block stands at another place")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
