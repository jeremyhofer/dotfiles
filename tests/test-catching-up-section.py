#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The command blocks of the changelog's section "Catching up from 2026-12-14 in one pass", run as they are
written, in a made-up home: the two that only look, and those that save, list, move aside and put back.
A person pastes them on a machine where nothing else tests them, so this runs them with the system's own
`tar`, `comm`, `cp`, `find` and shells, on Linux and macOS. `chezmoi`, `chezmoi-overlay` and `apply-status`
are stand-ins. The blocks are read from the changelog or, once the section has moved, from its archive.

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


def block(mark):
    """The one shell block that holds MARK, without its list indent."""
    found = [re.sub(r"(?m)^   ", "", b) for b in re.findall(r"(?ms)^   ```sh\n(.*?)^   ```", section()) if mark in b]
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

    def run(self, text, shell="zsh"):
        """(exit code, output). `keep` is set as an earlier block of the same terminal sets it."""
        exe = shutil.which(shell)
        need(exe, shell + " is not installed")
        env = {"HOME": str(self.root), "PATH": "%s:%s" % (self.tools, os.environ["PATH"]),
               "TMPDIR": str(self.root.parent), "TMPPREFIX": str(self.root.parent / "zsh")}
        args = [exe, "-f", "-c"] if shell == "zsh" else [exe, "-c"]
        done = subprocess.run([*args, "keep=~/dotfiles-before\n" + text], env=env, cwd=self.root, capture_output=True,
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
    for n in range(1, 10):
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


OLD = [".zshrc", ".local/bin/kb", ".claude/settings.json"]
NEW = [".zshrc", ".claude/settings.json", ".claude/agents/builder.md", ".claude/agents/critic.md", ".local/bin/asks",
       "Library/A b/x"]


@pytest.fixture
def saved(home):
    """A home on the old version, saved, then on the new one, with the new version's list taken."""
    for name in OLD:
        home.put(name, "old")
    home.put(".claude/settings.json", "SAVED")
    home.put(".claude/agents/builder.md", "THEIRS")
    home.put(".config/chezmoi/chezmoi.toml", "c")
    home.put(".config/kb/config.toml", "kb")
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
    for name in (".claude/agents/critic.md", ".local/bin/asks", "Library/A b/x", ".dot/new"):
        need(saved.read(name) is None, "move aside: still in place: " + name)
        need(saved.read("dotfiles-before/leftover-files/" + name) == "new", "move aside: not kept: " + name)
    need(saved.read(".zshrc") == "old", "move aside: a file of both versions was moved")
    # The last block that unpacks the saved files is step 6; step 3 unpacks them too, with git commands before.
    code, _out = saved.run(block("tar -C ~"))
    need(code == 0, "put back: tar failed")
    for name, text in ((".claude/settings.json", "SAVED"), (".claude/agents/builder.md", "THEIRS"),
                       (".config/kb/config.toml", "kb"), ("Devel/mani.yaml", "record"), (".local/bin/kb", "old"),
                       ("dotfiles-before/CHANGELOG.md", "steps")):
        need(saved.read(name) == text, "put back: wrong content: " + name)
    need((saved.root / "Devel/mani.yaml").is_symlink(), "put back: the record is no longer a link")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
