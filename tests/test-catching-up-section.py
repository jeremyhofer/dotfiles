#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The command blocks of the changelog's section "Catching up from 2026-12-14 in one pass", run as they are
written, in a made-up home: the two that only look, those of the preparation, and the one that saves.
The way back is a program, setup/go-back, with its own suite; here, only what the section says about it.
A person pastes them on a machine where nothing else tests them, so this runs them with the system's own
`tar`, `cp`, `find` and shells, on Linux and macOS. `chezmoi`, `chezmoi-overlay` and `apply-status`
are stand-ins; Git is the real one, on made-up checkouts. The blocks are read from the changelog or, once the section has moved, from its archive.

On macOS the first block also asks the real `defaults` and reads the administrator's real rules. So a failure
prints the name of the check alone, and never what a block printed.

Run: python3 tests/apply-suites.py run test-catching-up-section.py"""
import os
import re
import shutil
import subprocess
import sys
import tomllib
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


def saving(home):
    for name in (".claude/settings.json", ".claude/agents/builder.md", ".config/chezmoi/chezmoi.toml"):
        home.put(name, "theirs")
    home.put(".local/share/chezmoi/CHANGELOG.md", "steps")
    home.put(".local/share/chezmoi/setup/go-back", "program")
    home.tool("apply-status", "echo deployed head abc")
    home.tool("chezmoi-overlay", "exit 1")
    return block("mkdir -m 700")


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_the_save_step_keeps_the_way_back_and_never_saves_twice(home, shell):
    save = saving(home)
    code, out = home.run(save, shell)
    need(code == 0 and out.rstrip().endswith("saved"), "save: it did not print saved")
    for name, text in (("go-back", "program"), ("CHANGELOG.md", "steps"), ("apply-status.txt", "deployed head abc\n")):
        need(home.read("dotfiles-before/" + name) == text, "save: not kept: " + name)
    home.put(".claude/settings.json", "newer")
    code, out = home.run(save, shell)
    need(code != 0 and "saved" not in out.split(), "save: a second run did not refuse")


@pytest.mark.parametrize("program", [None, ""])
def test_saved_is_not_printed_without_the_program(home, program):
    save = saving(home)
    path = home.root / ".local/share/chezmoi/setup/go-back"
    path.unlink()
    if program is not None:
        path.write_text(program)
    code, out = home.run(save)
    need(code != 0 and "saved" not in out.split(), "save: it printed saved with no program")


RECORDED = "printf 'base     apply\\n         deployed head abc at x\\noverlay  apply\\n         deployed head def at x\\n'"
UNRECORDED = "printf 'base     apply\\n         deployed head abc at x\\noverlay  no apply recorded\\n'"


def with_layer(home, status, state=""):
    """The save block, on a machine with a private layer that is a real checkout. STATE is a shell line
    of the stand-in for `chezmoi-overlay`, run before all else."""
    save = saving(home)
    layer = home.root / "layer"
    git = ["git", "-C", str(layer), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(layer)], check=True)
    home.put("layer/f", "applied")
    subprocess.run([*git, "add", "f"], check=True)
    subprocess.run([*git, "commit", "-qm", "c"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout
    home.tool("apply-status", status)
    home.tool("chezmoi-overlay", state + '\ncase "$1" in source-path) echo "$HOME/layer";; git) echo "$HOME/layer";;\n'
              'status) echo " M .dot/a $*";; esac')
    return save, head


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
@pytest.mark.parametrize("status", [RECORDED, UNRECORDED])
def test_the_save_step_keeps_the_layers_commit_and_status(home, shell, status):
    save, head = with_layer(home, status)
    code, out = home.run(save, shell)
    need(code == 0 and out.rstrip().endswith("saved"), "save: it did not print saved: " + out)
    need(home.read("dotfiles-before/overlay-head") == head, "save: the layer's commit isn't kept")
    need(home.read("dotfiles-before/overlay-status.txt") == " M .dot/a status --exclude=scripts\n",
         "save: the layer's status isn't kept")


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
@pytest.mark.parametrize("failing", ['[ "$1" != git ] || exit 1', '[ "$1" != status ] || exit 1'])
def test_saved_is_not_printed_where_an_unrecorded_layers_commit_cannot_be_kept(home, shell, failing):
    save, _head = with_layer(home, UNRECORDED, failing)
    code, out = home.run(save, shell)
    need(code != 0 and "saved" not in out.split(), "save: it printed saved with no commit of the layer")
    need("not saved" in out, "save: no line says why")


def test_a_recorded_layer_needs_no_kept_commit(home):
    save, _head = with_layer(home, RECORDED, '[ "$1" != git ] || exit 1')
    code, out = home.run(save)
    need(code == 0 and out.rstrip().endswith("saved"), "save: a recorded layer was refused: " + out)


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_saved_is_not_printed_for_an_unrecorded_layer_with_uncommitted_changes(home, shell):
    save, _head = with_layer(home, UNRECORDED)
    home.put("layer/new", "x")
    code, out = home.run(save, shell)
    need(code != 0 and "saved" not in out.split(), "save: it printed saved over uncommitted changes")
    need(re.search(r"(?i)commit", out), "save: the line doesn't say to commit them first")


def test_a_recorded_layer_with_uncommitted_changes_is_saved(home):
    save, _head = with_layer(home, RECORDED)
    home.put("layer/new", "x")
    code, out = home.run(save)
    need(code == 0 and out.rstrip().endswith("saved"), "save: a recorded layer was refused: " + out)


def compare_before_a_second_save(home, shell, record, kept, moved=False, folder=True):
    """What the second try's comparison prints. KEEP is what the first save kept as the layer's commit:
    True for the commit the layer is on, False for none. MOVED commits once more after that."""
    _save, head = with_layer(home, "exit 1")
    if folder:
        layer = "         deployed head def at x" if record else "         no apply recorded"
        home.put("dotfiles-before.1/apply-status.txt",
                 "base     apply\n         deployed head abc at x\noverlay\n%s\n" % layer)
        if kept:
            home.put("dotfiles-before.1/overlay-head", head if kept is True else kept)
    if moved:
        subprocess.run(["git", "-C", str(home.root / "layer"), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "d", "--allow-empty"], check=True)
    code, out = home.run(block('old="$HOME/dotfiles-before.1"'), shell)
    need(code == 0, "compare: the block failed: " + out)
    lines = out.strip().splitlines()
    need(len(lines) == 1 and lines[0].startswith(("go on: ", "stop and report: ")), "compare: no one verdict: " + out)
    return lines[0].split(":")[0]


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
@pytest.mark.parametrize("case,verdict", [
    (dict(record=False, kept=True), "go on"),
    (dict(record=False, kept=True, moved=True), "stop and report"),      # the layer was switched too early
    (dict(record=False, kept=False), "stop and report"),
    (dict(record=True, kept="0" * 40 + "\n"), "go on"),                 # pulled and not applied before the save
    (dict(record=True, kept=False), "go on"),
    (dict(record=False, kept=False, folder=False), "stop and report")])
def test_the_second_try_compares_the_layer_before_it_saves(home, shell, case, verdict):
    need(compare_before_a_second_save(home, shell, **case) == verdict, "compare: the wrong verdict")


def test_the_first_look_explains_a_layer_with_no_record():
    text = section()
    need("no apply recorded" in text and re.search(r"pulled or changed since its last apply", text),
         "look: the text does not say what a layer with no record means")


def posts_of(text):
    """The suites that run after an apply, by a map's TEXT: slow, and not critical."""
    named = {kind: re.findall(r"test-(\S+)\.(?:py|sh)\b", " ".join(re.findall(r"(?m)^%s (.*)$" % kind, text)))
             for kind in ("slow", "critical")}
    return [name for name in named["slow"] if name not in named["critical"]]


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
def test_the_skip_line_names_every_suite_that_runs_after_an_apply(home, shell):
    text = block("postApplySkip = [")
    made_up = "# slow test-no.py\nslow test-a.py test-b-c.sh\nslow test-d.py\ncritical test-a.py\nenv test-d.py X\n"
    real = (REPO / "tests/coverage.map").read_text()
    for given, want in ((made_up, ["b-c", "d"]), (real, posts_of(real))):
        home.put(".local/share/chezmoi/tests/coverage.map", given)
        code, out = home.run(text, shell)
        need(code == 0 and tomllib.loads("[data]\n" + out) == {"data": {"postApplySkip": want}}, "skip line: the wrong suites")
    need(len(want) > 20, "skip line: the real map names too few suites to prove it")


def by_hand(home, shell, mac=False, pre=0, back=0):
    """The run by hand with stand-ins for both programs: (exit code, output, what each one was called with)."""
    log = '"$HOME/log"'
    home.put(".local/share/chezmoi/tests/pre-apply.sh", "echo pre $SUITE_DEADLINE_SECONDS $AWAKE >> %s\nexit %d\n" % (log, pre))
    home.put(".local/share/chezmoi/tests/apply-suites.py", "")
    home.tool("python3", "echo python3 $* $SUITE_DEADLINE_SECONDS $AWAKE >> %s\nexit %d" % (log, back))
    # Only what the block starts by name: a Mac's own `caffeinate` must not be found where MAC is false.
    path = home.root / "bin"
    path.mkdir()
    for name in ("sh", "sleep"):
        (path / name).symlink_to(shutil.which(name))
    if mac:
        home.tool("caffeinate", '[ "$1" = -is ] && shift && AWAKE=awake exec "$@"')
    text = "PATH=%s:%s\n" % (home.tools, path) + block("by_hand=") + '\nended=$?; echo "then $SUITE_DEADLINE_SECONDS"; exit $ended'
    code, out = home.run(text, shell)
    return code, out, (home.read("log") or "").splitlines()


@pytest.mark.parametrize("shell", ["zsh", "sh", "bash"])
@pytest.mark.parametrize("mac", [True, False])
def test_the_run_by_hand_raises_the_limit_and_runs_go_back_too(home, shell, mac):
    code, out, log = by_hand(home, shell, mac)
    awake = " awake" if mac else ""
    need(log == ["pre 7200" + awake, "python3 tests/apply-suites.py run suite-go-back 7200" + awake],
         "by hand: not both programs with the limit, kept awake on a Mac")
    need(code == 0 and out.splitlines() == ["both ended without a failure", "then 7200"],
         "by hand: no last line, or the limit is gone for the next step")


@pytest.mark.parametrize("failing", ["pre", "back"])
def test_the_run_by_hand_says_nothing_good_after_a_failure(home, failing):
    code, out, log = by_hand(home, "sh", **{failing: 1})
    need(code != 0 and "without a failure" not in out and len(log) == (1 if failing == "pre" else 2),
         "by hand: a failure is not the end")


def test_the_words_that_the_run_by_hand_waits_for_are_the_programs_own():
    runner = (REPO / "tests/apply-suites.py").read_text()
    for words in ("Successfully ran target", "SKIPPED", "Apply ABORTED", 'if argv[:1] == ["run"]'):
        need(words in runner, "by hand: the runner no longer has: " + words)
    need("exceeded its deadline" in (REPO / "tools/nx/suites.js").read_text(), "by hand: the limit's words changed")


def test_the_one_file_apply_has_both_switches_and_the_runner_checks_the_settings_first():
    need("`DOTFILES_SKIP_PRE_APPLY=1 DOTFILES_SKIP_POST_APPLY=1 chezmoi apply ~/.claude/settings.json`" in section(),
         "step 8: a switch is missing")
    post = (REPO / "tests/apply-suites.py").read_text().split('if argv == ["post"]:\n', 1)[1].split("if argv", 1)[0]
    need(post.split() == "merged = check_layer_settings() return post_detach() or merged".split(),
         "step 8: the settings check may no longer run with the switches")


def test_each_suite_that_a_command_names_is_there():
    named = set(re.findall(r"apply-suites\.py run ((?:suite-[\w-]+ ?)+)", section()))
    names = {name for part in named for name in part.split()} - {"suite-NAME"}
    need(names == {"suite-go-back", "suite-mise-installed", "suite-mise-strict"}, "names: other suites than the steps need")
    for name in names:
        need(list((REPO / "tests").glob("test-" + name[len("suite-"):] + ".*")), "names: no such suite: " + name)


def going_back():
    return section().split("\n#### Going back\n", 1)[1]


def test_going_back_is_one_command_from_the_saved_copy():
    text = going_back()
    need(re.findall(r"(?ms)^ *```sh\n(.*?)^ *```", text)[0].strip() == "python3 ~/dotfiles-before/go-back",
         "going back: the first block is not the one command")
    before, again = text.split("\nTo try again on another day", 1)
    need(len(re.findall(r"(?m)^ *```sh$", before)) == 3, "going back: more blocks than the command, with switches, and the late copy")
    need(block("DOTFILES_SKIP_POST_APPLY=1 python3", text).strip()
         == "DOTFILES_SKIP_PRE_APPLY=1 DOTFILES_SKIP_POST_APPLY=1 python3 ~/dotfiles-before/go-back",
         "going back: a switch is missing where the old tests take too long")
    need(len(re.findall(r"(?m)^ *```sh$", again)) == 3, "going back: a second try has not its three blocks")
    need("cp -p ~/.local/share/chezmoi/setup/go-back ~/dotfiles-before/" in text,
         "going back: nothing for a save that ran before there was a program")
    need("worktree remove" not in text and "Remove each worktree" not in text, "going back: it says to remove a worktree")
    for gone in ("git switch --detach", "chezmoi apply --force", "--bucket=entryState", "comm -23"):
        need(gone not in text, "going back: a pasted step is still there: " + gone)


def test_each_last_line_of_the_program_is_explained():
    program = (REPO / "setup/go-back").read_text()
    said = going_back()
    for ending in ("Gone back.", "Gone back, but a script still fails:", "Stopped, and the machine is as before:",
                   "Stopped, partly gone back:", "Stop, change nothing more, and report."):
        need(ending in program, "endings: the program no longer says: " + ending)
        need("\"" + ending in said, "endings: the text does not explain: " + ending)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
