#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""setup/go-back, the program that takes a machine back to the version before an update, run with the real
chezmoi on made-up homes: the whole way, a second run, and a failure at each step.

Each case builds a small base and a small private layer with an old and a new commit, applies the old one,
runs the save block of the catch-up section as it is written, applies the new one, and runs the saved copy
of the program. A stand-in for one command fails where a case needs it. GO_BACK names another copy of the
program, to see that a case fails without its check.

Run: python3 tests/apply-suites.py run test-go-back.py"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_dir import source_path

REPO = Path(__file__).resolve().parent.parent
PROGRAM = Path(os.environ.get("GO_BACK") or REPO / "setup/go-back")
CHEZMOI = shutil.which("chezmoi")
PYTHON = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable

pytestmark = pytest.mark.skipif(not CHEZMOI, reason="chezmoi not installed")


def need(ok, what):
    if not ok:
        pytest.fail(what, pytrace=False)


def save_block():
    """Part 2's save block of the catch-up section, as it is written."""
    for page in sorted(REPO.glob("CHANGELOG*.md")):
        found = [b for b in re.findall(r"(?ms)^ {3}```sh\n(.*?)^ {3}```", page.read_text()) if "mkdir -m 700" in b]
        if found:
            return re.sub("(?m)^ {3}", "", found[-1])
    pytest.fail("no changelog page holds the save block", pytrace=False)


def script(word, text):
    return ('#!/bin/sh\n# %s\n[ ! -e "$HOME/broken-%s" ] || { echo "%s: broken" >&2; exit 1; }\necho %s >> "$HOME/ran"\n'
            % (text, word, word, word))


# The old base's check before an apply: it refuses as the old one does, and can interrupt or kill a run.
PRE = """#!/bin/sh
[ ! -e "$HOME/interrupt" ] || { kill -INT 0; sleep 5; }
if [ -e "$HOME/suites-fail" ]; then
  echo "Remove each worktree that holds one, or bring its branch up to date with main. Apply ABORTED, nothing was deployed." >&2
  exit 1
fi
case $CHEZMOI_ARGS in *settings.json*) [ ! -e "$HOME/merge-fails" ] || { echo "Apply ABORTED, nothing was deployed." >&2; exit 1; };; esac
"""
MODIFY = """#!/bin/sh
cat >/dev/null
printf '{"v":"%s","fragment":"%%s"}\\n' "$(cat "$HOME/.dotlocal/claude/settings-declared" 2>/dev/null)"
"""
MERGE = """#!/bin/sh
# {{ include "dot_dotlocal/claude/settings-declared" | sha256sum }}
[ -e "$HOME/merge-off" ] || chezmoi apply --no-tty "$HOME/.claude/settings.json" || echo "merge-claude-settings: failed" >&2
exit 0
"""


class Machine:
    def __init__(self, root, moved=True, layer=True, old_extra=None):
        self.home = root / "h"
        self.shims = root / "shims"
        self.tmp = root
        self.layer = layer
        self.keep = self.home / "dotfiles-before"
        self.base = self.home / ".local/share/chezmoi"
        self.over = self.home / ".local/share/chezmoi-overlay"
        self.shims.mkdir(parents=True)
        for name in ("chezmoi-overlay", "apply-status", "repo-read"):
            tool = self.put(".local/bin/" + name,
                            (REPO / source_path("private_dot_local/bin/executable_" + name)).read_text())
            tool.chmod(0o755)
        self.make_base(moved, old_extra or {})
        if layer:
            self.make_layer()
        for name, text in (("old-only", "THEIRS"), ("list.yaml", "record")):
            self.put("Devel/" + name, text)
        (self.home / "Devel/mani.yaml").symlink_to("list.yaml")
        # The old version, applied.
        self.config("old")
        self.switch("old-version")
        self.apply()
        self.record_apply()
        self.put(".claude/agents/theirs.md", "THEIRS")
        self.put(".claude/settings.json", "SAVED")
        # Part 2: the new version is pulled, and the save block runs.
        self.switch("main")
        done = self.run(["sh", "-c", save_block()])
        need(done[0] == 0 and done[1].rstrip().endswith("saved"), "setup: the save block failed: " + done[1])
        # Part 3: the new version, applied.
        self.config("new")
        self.apply()

    # --- building --------------------------------------------------------------------------------

    def put(self, name, text="", root=None):
        path = (root or self.home) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def env(self, shims=True):
        h = str(self.home)
        path = [h + "/.local/bin", str(Path(CHEZMOI).parent), "/usr/bin", "/bin"]
        return {"HOME": h, "PATH": ":".join(([str(self.shims)] if shims else []) + path), "TMPDIR": str(self.tmp),
                "XDG_CONFIG_HOME": h + "/.config", "XDG_STATE_HOME": h + "/.local/state",
                "XDG_DATA_HOME": h + "/.local/share", "XDG_CACHE_HOME": h + "/.cache",
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

    def run(self, args, shims=True, cwd=None):
        done = subprocess.run(args, env=self.env(shims), cwd=cwd or self.home, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120,
                              start_new_session=True)
        return done.returncode, done.stdout

    def ok(self, *args, cwd=None):
        code, out = self.run(list(args), shims=False, cwd=cwd)
        need(code == 0, "setup: %s failed: %s" % (" ".join(args), out))
        return out

    def git(self, repo, *args):
        return self.ok("git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                       "-c", "commit.gpgsign=false", *args)

    def commit(self, repo, files, remove=()):
        for name in remove:
            self.git(repo, "rm", "-qr", name)
        for name, text in files.items():
            self.put(name, text, repo)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "c")

    def make_repo(self, repo):
        repo.mkdir(parents=True)
        self.ok("git", "init", "-q", "-b", "main", str(repo))

    def make_base(self, moved, old_extra):
        self.make_repo(self.base)
        old = {".gitignore": "*.log\n", ".chezmoiignore": ".gitignore\ntests\nsetup\n", "tests/pre-apply.sh": PRE,
               "dot_zshrc": "old", "dot_zz": "old", "dot_local/bin/executable_kb": "kb",
               "dot_claude/standards/a.md": "standard", "dot_claude/modify_settings.json": MODIFY % "old",
               "dot_claude/agents/builder.md": "old builder",
               "run_before_preserve-claude-md.sh": script("preserve", "1"),
               "run_onchange_after_gen.sh": script("gen", "1"), "run_onchange_hooks.sh": script("hooks", "1"),
               "run_once_after_once.sh": script("once", "1")}
        old.update(old_extra)
        self.commit(self.base, old)
        self.git(self.base, "branch", "old-version")
        top = "home/" if moved else ""
        scripts = "home/.chezmoiscripts/" if moved else ""
        new = {top + "dot_zshrc": "new", top + "dot_zz": "new", top + "dot_claude/modify_settings.json": MODIFY % "new",
               top + "dot_claude/agents/builder.md": "new builder", top + "dot_claude/agents/critic.md": "critic",
               top + "dot_local/bin/executable_asks": "asks", top + "dot_homebrew/Brewfile": "new list",
               top + ".chezmoiremove": ".claude/standards/a.md\n",
               scripts + "run_before_preserve-claude-md.sh": script("preserve", "1"),
               scripts + "run_onchange_after_gen.sh": script("gen", "2"),
               scripts + "run_onchange_hooks.sh": script("hooks", "1"),
               scripts + "run_once_after_once.sh": script("once", "1"),
               "setup/go-back": PROGRAM.read_text() if PROGRAM.exists() else "", "CHANGELOG.md": "steps\n"}
        if moved:
            new[".chezmoiroot"] = "home\n"
            new["home/.chezmoiignore"] = ".gitignore\n"
        gone = [n for n in old if n.startswith(("dot_", "run_"))] if moved else \
            ["dot_claude/standards", "dot_local/bin/executable_kb"]
        self.commit(self.base, new, gone)

    def make_layer(self):
        self.make_repo(self.over)
        self.commit(self.over, {"dot_overlay": "old", "dot_dotlocal/claude/settings-declared": "old",
                                "run_onchange_after_merge.sh.tmpl": MERGE})
        self.git(self.over, "branch", "old-version")
        self.commit(self.over, {"dot_overlay": "new", "dot_dotlocal/claude/settings-declared": "new",
                                "dot_dot/new": "layer's new"})

    def config(self, version):
        hook = '[data]\nv = "%s"\n[hooks.apply.pre]\ncommand = "sh"\nargs = ["%s/tests/pre-apply.sh"]\n'
        self.put(".config/chezmoi/chezmoi.toml", hook % (version, self.base))
        if self.layer:
            self.put(".config/chezmoi/overlay/chezmoi.toml", '[data]\nv = "%s"\n' % version)

    def switch(self, branch):
        for repo in self.repos():
            self.git(repo, "switch", "-q", branch)

    def repos(self):
        return [self.base] + ([self.over] if self.layer else [])

    def tools(self):
        return ["chezmoi"] + (["chezmoi-overlay"] if self.layer else [])

    def apply(self):
        for tool in self.tools():
            self.ok(tool, "apply", "--force", "--no-tty")

    def record_apply(self):
        for name, repo in zip(("base", "overlay"), self.repos()):
            for event in ("start", "deployed"):
                self.ok("apply-status", "append", "--source", str(repo), name, event)
        (self.keep.parent / "status-now").write_text(self.ok("apply-status"))

    # --- using -----------------------------------------------------------------------------------

    def shim(self, tool, pattern, then="exit 1"):
        """A stand-in for TOOL that does THEN where its arguments match PATTERN."""
        real = self.home / ".local/bin" / tool
        real = str(real) if real.exists() else shutil.which(tool)
        path = self.shims / tool
        path.write_text('#!/bin/sh\ncase "$*" in %s) %s;; esac\nexec "%s" "$@"\n' % (pattern, then, real))
        path.chmod(0o755)

    def unshim(self):
        for path in self.shims.iterdir():
            path.unlink()

    def go(self):
        """(exit code, output, last line) of the saved program."""
        code, out = self.run([PYTHON, str(self.keep / "go-back")])
        lines = out.strip().splitlines()
        return code, out, lines[-1] if lines else ""

    def read(self, name):
        path = self.home / name
        return path.read_text() if path.exists() else None

    def head(self, repo, what="HEAD"):
        return self.git(repo, "rev-parse", what).strip()

    def branch(self, repo):
        return self.run(["git", "-C", str(repo), "symbolic-ref", "-q", "--short", "HEAD"], shims=False)[1].strip()

    def records(self, tool):
        return self.ok(tool, "state", "get-bucket", "--bucket=entryState")

    def picture(self):
        """What a stop before the first write has to leave as it was."""
        found = {}
        for path in sorted(self.home.rglob("*")):
            name = path.relative_to(self.home).as_posix()
            if name.startswith(("dotfiles-before", ".cache", ".local/state", "offline")) or "/.git/" in "/" + name + "/" \
                    or name.endswith("boltdb") or name == "ran" or name.startswith(("broken-", "suites-", "interrupt")):
                continue
            if path.is_symlink():
                found[name] = "-> " + os.readlink(path)
            elif path.is_file():
                found[name] = path.read_bytes()
        for repo in self.repos():
            found["branch of " + repo.name] = (self.branch(repo), self.head(repo))
        for tool in self.tools():
            found["records of " + tool] = sorted(re.findall(r'"([^"]*\.sh)"', self.records(tool)))
        return found


@pytest.fixture
def make(tmp_path):
    return lambda **kw: Machine(tmp_path, **kw)


def gone_back(m, moved=True):
    """The whole machine is on the old version, with the saved files back."""
    for repo in m.repos():
        need(m.head(repo) == m.head(repo, "old-version") and not m.branch(repo), "back: not on the old commit: " + repo.name)
    want = {".zshrc": "old", ".zz": "old", ".local/bin/kb": "kb", ".claude/standards/a.md": "standard",
            ".claude/settings.json": "SAVED", ".claude/agents/theirs.md": "THEIRS", "Devel/mani.yaml": "record"}
    if m.layer:
        want.update({".overlay": "old", ".dotlocal/claude/settings-declared": "old"})
    for name, text in want.items():
        need(m.read(name) == text, "back: wrong content: %s: %r" % (name, m.read(name)))
    need((m.home / "Devel/mani.yaml").is_symlink(), "back: the record is no longer a link")
    for name in [".claude/agents/critic.md", ".local/bin/asks", ".homebrew/Brewfile"] + ([".dot/new"] if m.layer else []):
        need(m.read(name) is None, "back: still in place: " + name)
        need(list(m.keep.glob("going-back*/leftover-files*/" + name)), "back: not kept: " + name)
    need('v = "old"' in m.read(".config/chezmoi/chezmoi.toml"), "back: the config is not the saved one")


def stopped_as_before(m, before, code, last, *words):
    need(code != 0, "stop: exit 0")
    need(last.startswith(("Stopped, and the machine is as before:", "Stop, change nothing more, and report.")),
         "stop: wrong last line: " + last)
    need("as before" in last, "stop: the last line does not say the machine is as before: " + last)
    for word in words:
        need(word in last, "stop: the last line does not say %r: %s" % (word, last))
    after = m.picture()
    need(after == before, "stop: changed: %s" % sorted(k for k in set(after) | set(before) if after.get(k) != before.get(k)))


# --- the whole way ---------------------------------------------------------------------------------

@pytest.mark.parametrize("moved,layer", [(True, True), (False, True), (True, False), (False, False)])
def test_the_whole_way_and_a_second_run(make, moved, layer):
    m = make(moved=moved, layer=layer)
    m.put(".local/share/chezmoi/home/x/stray.log", "ignored")
    m.put("ran")
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "way: " + out)
    gone_back(m, moved)
    ran = set(m.read("ran").split())
    need({"gen", "hooks", "preserve"} <= ran and "once" not in ran, "way: the wrong scripts ran: %s" % ran)
    if moved:
        need(not (m.base / "home").exists() and list(m.keep.glob("going-back*/leftover-home*/x/stray.log")),
             "way: the leftover folder was not moved aside")
    for repo in m.repos():
        need(m.head(repo, "old-version") in out, "way: the commit is not shown")
    m.put(".zshrc", "edited since")
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back") and m.read(".zshrc") == "edited since", "second run: " + out)


def test_a_dirty_ending_of_the_saved_commit_is_dropped(make):
    m = make()
    status = m.keep / "apply-status.txt"
    status.write_text(re.sub(r"(deployed head \w+)", r"\1-dirty", status.read_text()))
    code, out, last = m.go()
    need(code == 0, "dirty: " + out)
    gone_back(m)


def test_a_changed_file_is_copied_before_the_apply_and_no_question_comes(make):
    m = make()
    m.put(".zshrc", "my own line")
    (m.home / ".zz").unlink()                       # a question about a file that isn't there
    code, out, last = m.go()
    need(code == 0, "asked: " + out)
    gone_back(m)
    copies = [p.read_text() for p in m.keep.glob("going-back*/asked*/base/.zshrc")]
    need(copies == ["my own line"], "asked: the changed file was not copied: %s" % copies)


# The old version removes this folder, so what a person put in it has to be copied first.
REMOVES = {".chezmoiremove": ".oldthing\n"}


def test_a_folder_that_the_old_version_removes_is_copied_first(make):
    m = make(old_extra=REMOVES)
    m.put(".oldthing/mine", "my own")
    code, out, last = m.go()
    need(code == 0 and m.read(".oldthing/mine") is None, "removed: " + out)
    copies = [p.read_text() for p in m.keep.glob("going-back*/asked*/base/.oldthing/mine")]
    need(copies == ["my own"], "removed: the folder was not copied: %s" % copies)


def test_a_copy_that_fails_stops_before_the_apply(make):
    m = make(old_extra=REMOVES)
    mine = m.put(".oldthing/mine", "my own")
    mine.chmod(0)
    try:
        if os.access(mine, os.R_OK):
            pytest.skip("this user reads every file")
        code, out, last = m.go()
    finally:
        mine.chmod(0o644)
    need(code != 0 and mine.read_text() == "my own" and "as before" in last and "could not be copied" in last, "copy: " + out)
    need(m.branch(m.base) == "main", "copy: the branch was not given back")


def test_a_layer_that_changes_the_settings_fragment_late_gets_the_base_applied_again(make):
    m = make()
    m.put("merge-off")
    code, out, last = m.go()
    need(code == 0, "settings: " + out)
    gone_back(m)


# --- look first: refusals that change nothing ------------------------------------------------------

def no_tar(m):
    (m.keep / "files.tar").unlink()


def broken_tar(m):
    (m.keep / "files.tar").write_bytes(b"junk" * 200)


def short_tar(m):
    with (m.keep / "list").open("a") as f:
        f.write(".not/in/the/archive\n")


def no_status(m):
    (m.keep / "apply-status.txt").unlink()


def unknown_commit(m):
    status = m.keep / "apply-status.txt"
    status.write_text(re.sub(r"deployed head \w+", "deployed head 0123456789abc", status.read_text()))


def no_layer_head(m):
    status = m.keep / "apply-status.txt"
    status.write_text(status.read_text().split("\noverlay")[0] + "\n")


def layer_gone(m):
    m.shim("chezmoi-overlay", "source-path")


def dirty_base(m):
    m.put(".local/share/chezmoi/new-file", "x")


def dirty_layer(m):
    m.put(".local/share/chezmoi-overlay/new-file", "x")


def detached(m):
    m.git(m.over, "switch", "-q", "--detach")


def nested_data(m):
    m.put(".local/share/chezmoi/.claude/worktrees/w/.chezmoidata.yaml", "x: 1\n")
    m.put(".local/share/chezmoi/.git/info/exclude", ".claude/\n")


def no_git(m):
    m.shim("git", "*", "exit 127")


def chezmoi_fails(m):
    m.shim("chezmoi", "*managed*")


@pytest.mark.parametrize("fault,word", [
    (no_tar, "files.tar"), (broken_tar, "files.tar"), (short_tar, ".not/in/the/archive"), (no_status, "apply-status.txt"),
    (unknown_commit, "0123456789abc"), (no_layer_head, "layer"), (layer_gone, "layer"), (dirty_base, "uncommitted"),
    (dirty_layer, "uncommitted"), (detached, "branch"), (nested_data, "Move the folder"), (no_git, "git"),
    (chezmoi_fails, "managed")])
def test_a_refusal_of_the_first_look(make, fault, word):
    m = make()
    before_fault = m.picture()
    fault(m)
    before = before_fault if fault in (no_git,) else m.picture()
    code, out, last = m.go()
    m.unshim()
    stopped_as_before(m, before, code, last, word)
    need("remove" not in last.lower(), "look: it says remove")


def test_no_folder_to_save_into_stops(make):
    m = make()
    before = m.picture()
    m.keep.chmod(0o500)
    try:
        if os.access(m.keep, os.W_OK):
            pytest.skip("this user writes every folder")
        code, out, last = m.go()
    finally:
        m.keep.chmod(0o700)
    stopped_as_before(m, before, code, last)


# --- a failure before the first write: all is given back -------------------------------------------

BEFORE_THE_WRITE = {
    # the switch fails, in each layer; or says it worked and did nothing
    "base-switch": ("git", '*"/chezmoi checkout "*--detach*', "exit 1", "switch"),
    "layer-switch": ("git", '*"/chezmoi-overlay checkout "*--detach*', "exit 1", "switch"),
    "switch-does-nothing": ("git", '*"/chezmoi checkout "*--detach*', "exit 0", "commit"),
    "unpack": ("tar", "*-xpf*dotfiles-before/files.tar*", '[ "$2" != "$HOME" ] || exit 1', "saved files"),
    "unpack-does-nothing": ("tar", "*-xpf*dotfiles-before/files.tar*", '[ "$2" != "$HOME" ] || exit 0', "saved files"),
    "forget": ("chezmoi", '*"state delete"*', "exit 1", "script"),
    "forget-does-nothing": ("chezmoi", '*"state delete"*', "exit 0", "script"),
    "status": ("chezmoi", "status*", "exit 1", "status"),
}


@pytest.mark.parametrize("case", BEFORE_THE_WRITE)
def test_a_step_that_fails_before_the_first_write(make, case):
    m = make()
    tool, pattern, then, word = BEFORE_THE_WRITE[case]
    before = m.picture()
    m.shim(tool, pattern, then)
    code, out, last = m.go()
    m.unshim()
    stopped_as_before(m, before, code, last, word)
    code, out, last = m.go()
    need(code == 0, "run again: " + out)
    gone_back(m)


def test_the_old_base_refuses_by_its_tests(make):
    m = make()
    m.put("suites-fail")
    before = m.picture()
    code, out, last = m.go()
    stopped_as_before(m, before, code, last, "tests")
    need("Do not remove a worktree" in out, "abort: no line of its own about the worktree")
    (m.home / "suites-fail").unlink()
    code, out, last = m.go()
    need(code == 0, "abort: run again: " + out)
    gone_back(m)


def test_a_script_that_stops_on_purpose(make):
    m = make()
    before = m.picture()
    m.put("broken-preserve")
    for _ in range(2):    # the second time too: it is never passed by
        code, out, last = m.go()
        stopped_as_before(m, before, code, last, "on purpose", "preserve-claude-md")


def test_a_download_that_fails(make):
    ext = ('{{ if stat (joinPath .chezmoi.homeDir "offline") }}[".ext"]\n    type = "archive"\n'
           '    url = "http://127.0.0.1:1/x.tar.gz"\n{{ end }}')
    m = make(old_extra={".chezmoiexternal.toml": ext})
    before = m.picture()
    m.put("offline")
    code, out, last = m.go()
    stopped_as_before(m, before, code, last, "download")


def test_an_interrupt(make):
    m = make()
    before = m.picture()
    m.put("interrupt")
    code, out, last = m.go()
    stopped_as_before(m, before, code, last, "interrupted")


def test_a_run_that_was_killed_before_the_first_write_is_given_back_first(make):
    m = make()
    m.shim("chezmoi", "status*", "kill -9 $PPID; exit 1")
    code, out, last = m.go()
    need(code != 0 and not m.branch(m.base), "killed: the run was not killed while it was switched")
    m.unshim()
    m.put("suites-fail")
    code, out, last = m.go()
    need(m.branch(m.base) == "main" and m.read(".zshrc") == "new" and "as before" in last, "killed: " + out)


def test_a_record_that_cannot_be_read_is_not_taken_for_an_unchanged_machine(make):
    m = make()
    m.put("dotfiles-before/going-back/record.json", "{half")
    code, out, last = m.go()
    need(code != 0 and last.startswith("Stop, change nothing more, and report.") and "as before" not in last
         and "record.json" in last, "record: " + last)


def test_giving_back_that_fails_is_said(make):
    m = make()
    m.shim("git", '*" checkout "*', 'case "$*" in *"/chezmoi-overlay "*--detach*|*"/chezmoi "*" main") exit 1;; esac')
    code, out, last = m.go()
    need(code != 0 and last.startswith("Stop, change nothing more, and report."), "give back: " + last)
    need("as before" not in last, "give back: it says as before")


# --- a failure after the first write ---------------------------------------------------------------

def partly(code, last, *words):
    need(code != 0 and last.startswith(("Stopped, partly gone back:", "Stop, change nothing more, and report.")),
         "partly: wrong last line: " + last)
    need("partly gone back" in last and "as before" not in last, "partly: wrong state: " + last)
    for word in words:
        need(word in last, "partly: the last line does not say %r: %s" % (word, last))


def finish(m):
    m.unshim()
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "run again: " + out)
    gone_back(m)


def test_a_script_that_fails_stops_and_the_next_run_keeps_going(make):
    m = make()
    m.put("broken-gen")
    code, out, last = m.go()
    partly(code, last, "script", "gen")
    need(m.read(".claude/agents/critic.md") == "critic", "script: it went on to move files")
    m.put("ran")
    code, out, last = m.go()
    need(code == 3 and last.startswith("Gone back, but a script still fails:") and "gen" in last, "keep going: " + out)
    gone_back(m)
    need(list(m.keep.glob("going-back*/before-unpack*/.claude/settings.json")), "keep going: no copy before the second unpack")


AFTER_THE_WRITE = {
    "apply-does-nothing": ("chezmoi", "apply*", "exit 0", "reach"),
    "anything-else": ("chezmoi", "apply*", '"%s" "$@"; echo "chezmoi: odd fault" >&2; exit 1' % CHEZMOI, "apply"),
    "layer-apply": ("chezmoi-overlay", "apply*", "exit 1", "layer"),
    "old-list": ("chezmoi", "*managed*", 'grep -q "v = \\"old\\"" "$HOME/.config/chezmoi/chezmoi.toml" && exit 1', "managed"),
    "old-list-empty": ("chezmoi", "*managed*", 'grep -q "v = \\"old\\"" "$HOME/.config/chezmoi/chezmoi.toml" && exit 0', "managed"),
    "last-unpack": ("tar", "*-xpf*dotfiles-before/files.tar*",
                    '[ "$2" != "$HOME" ] || [ ! -e "$HOME/.local/bin/kb" ] || [ -e "$HOME/.local/bin/asks" ] || exit 1', "saved files"),
}


@pytest.mark.parametrize("case", AFTER_THE_WRITE)
def test_a_step_that_fails_after_the_first_write(make, case):
    m = make()
    tool, pattern, then, word = AFTER_THE_WRITE[case]
    m.shim(tool, pattern, then)
    code, out, last = m.go()
    partly(code, last, word)
    if case in ("apply-does-nothing", "anything-else", "layer-apply", "old-list", "old-list-empty"):
        need(m.read(".claude/agents/critic.md") == "critic", "after: it moved files aside after a failure")
    finish(m)


def test_the_abort_inside_the_layers_merge(make):
    m = make()
    m.put("merge-fails")
    code, out, last = m.go()
    partly(code, last, "merge")
    (m.home / "merge-fails").unlink()
    finish(m)


def test_a_file_that_cannot_be_moved_aside_stops(make):
    m = make()
    locked = m.home / ".dot"
    locked.chmod(0o500)
    try:
        if os.access(locked, os.W_OK):
            pytest.skip("this user writes every folder")
        code, out, last = m.go()
    finally:
        locked.chmod(0o700)
    partly(code, last, "move")
    finish(m)


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, *sys.argv[1:]]))
