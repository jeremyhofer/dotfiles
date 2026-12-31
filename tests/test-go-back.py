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
import signal
import subprocess
import sys
import time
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


def try_again_steps():
    """The shell blocks of "To try again on another day", in the order of the text, with the save block
    where the text names part 2's first step."""
    for page in sorted(REPO.glob("CHANGELOG*.md")):
        parts = page.read_text().split("\nTo try again on another day", 1)
        if len(parts) == 2:
            text = parts[1].split("\n## ", 1)[0]
            steps = [(b.start(), re.sub("(?m)^ {3}", "", b[1]))
                     for b in re.finditer(r"(?ms)^ {3}```sh\n(.*?)^ {3}```", text)]
            at = text.find("part 2, step 1")
            need(len(steps) == 3 and at >= 0, "again: the text has not three blocks and the save between them")
            return [step for _, step in sorted(steps + [(at, save_block())])]
    pytest.fail("no changelog page says how to try again", pytrace=False)


def script(word, text):
    return ('#!/bin/sh\n# %s\n[ ! -e "$HOME/broken-%s" ] || { echo "%s: broken" >&2; exit 1; }\necho %s >> "$HOME/ran"\n'
            % (text, word, word, word))


# The old base's check before an apply: it refuses as the old one does, and can ask for an interrupt, which
# Machine.run sends to the whole process group from outside it, as a terminal does. A member that signals its own
# group is no stand-in for that: on one managed Mac such a signal reached its sender alone.
PRE = """#!/bin/sh
[ ! -e "$HOME/interrupt" ] || { : > "$HOME/interrupt-asked"; sleep 30; }
if [ -e "$HOME/suites-fail" ]; then
  cat "$HOME/suites-fail" >&2
  exit 1
fi
case $CHEZMOI_ARGS in *settings.json*) [ ! -e "$HOME/merge-fails" ] || { echo "Apply ABORTED, nothing was deployed." >&2; exit 1; };; esac
"""
# What the old version prints where its tests refuse an apply, as its apply-suites.py has it.
ABORTS = {
    "nested-data": "  Remove each worktree that holds one, or bring its branch up to date with main (data files "
                   "identical to the checkout's change nothing). Apply ABORTED, nothing was deployed.\n",
    "suite": "dotfiles pre-apply: a suite failed -- apply ABORTED, nothing was deployed:\n",
    "no-log": "dotfiles pre-apply: no temp file for the log; apply refused\n",
}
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
    def __init__(self, root, moved=True, layer=True, old_extra=None, unrecorded=False, layer_extra=None,
                 layer_gone=()):
        self.home = root / "h"
        self.shims = root / "shims"
        self.tmp = root
        self.layer = layer
        self.unrecorded = unrecorded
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
            self.make_layer(layer_extra or {}, layer_gone)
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
        # Part 2: the base's new version is pulled, and the save block runs. The layer is never pulled: its
        # new commit is made after the save.
        self.switch("main", [self.base])
        done = self.run(["sh", "-c", save_block()])
        need(done[0] == 0 and done[1].rstrip().endswith("saved"), "setup: the save block failed: " + done[1])
        # Part 3: the new version, applied.
        self.switch("main")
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
        with subprocess.Popen(args, env=self.env(shims), cwd=cwd or self.home, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              start_new_session=True) as p:
            try:
                if (self.home / "interrupt").exists():
                    self.interrupt_when_asked(p)
                out = p.communicate(timeout=120)[0]
                return p.returncode, out
            except BaseException:
                p.kill()
                raise

    def interrupt_when_asked(self, p):
        asked, until = self.home / "interrupt-asked", time.monotonic() + 120
        while not asked.exists():
            if p.poll() is not None or time.monotonic() > until:
                return
            time.sleep(0.01)
        (self.home / "interrupt").unlink()    # sent once: the commands that look at the result run in peace
        os.killpg(p.pid, signal.SIGINT)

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
        gone = [n for n in old if n.startswith(("dot_", "run_", "symlink_", "exact_"))] if moved else \
            ["dot_claude/standards", "dot_local/bin/executable_kb"]
        self.commit(self.base, new, gone)

    def make_layer(self, extra, gone):
        self.make_repo(self.over)
        self.commit(self.over, {"dot_overlay": "old", "dot_dotlocal/claude/settings-declared": "old",
                                "run_onchange_after_merge.sh.tmpl": MERGE, **extra})
        self.git(self.over, "branch", "old-version")
        self.commit(self.over, {"dot_overlay": "new", "dot_dotlocal/claude/settings-declared": "new",
                                "dot_dot/new": "layer's new"}, gone)

    def config(self, version):
        hook = '[data]\nv = "%s"\n[hooks.apply.pre]\ncommand = "sh"\nargs = ["%s/tests/pre-apply.sh"]\n'
        self.put(".config/chezmoi/chezmoi.toml", hook % (version, self.base))
        if self.layer:
            self.put(".config/chezmoi/overlay/chezmoi.toml", '[data]\nv = "%s"\n' % version)

    def switch(self, branch, repos=None):
        for repo in repos or self.repos():
            self.git(repo, "switch", "-q", branch)

    def repos(self):
        return [self.base] + ([self.over] if self.layer else [])

    def tools(self):
        return ["chezmoi"] + (["chezmoi-overlay"] if self.layer else [])

    def apply(self):
        for tool in self.tools():
            self.ok(tool, "apply", "--force", "--no-tty")

    def record_apply(self):
        # A layer whose own config has no apply hooks writes no line of its own.
        for name, repo in zip(("base",) if self.unrecorded else ("base", "overlay"), self.repos()):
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

    def go(self, patch=None):
        """(exit code, output, last line) of the saved program. PATCH is run inside it first, where
        no stand-in for a command can reach the fault."""
        args = [PYTHON, str(self.keep / "go-back")]
        if patch:
            wrapper = self.tmp / "wrapper.py"
            wrapper.write_text("import runpy, shutil, sys\n%s\nsys.argv = sys.argv[1:]\n"
                               "runpy.run_path(sys.argv[0], run_name='__main__')\n" % patch)
            args.insert(1, str(wrapper))
        code, out = self.run(args)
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
            # On a Mac, the system's own Python writes its byte code into Library/Caches/com.apple.python/.
            if name.startswith(("dotfiles-before", ".cache", ".local/state", "offline",
                                "Library/Caches/com.apple.python/")) or "/.git/" in "/" + name + "/" \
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
    (m.keep / "overlay-head").unlink(missing_ok=True)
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


@pytest.mark.parametrize("words", ABORTS)
def test_the_old_base_refuses_by_its_tests(make, words):
    m = make()
    m.put("suites-fail", ABORTS[words])
    before = m.picture()
    code, out, last = m.go()
    stopped_as_before(m, before, code, last, "tests")
    need(("Do not remove a worktree" in out) == ("worktree" in ABORTS[words]), "abort: the worktree line")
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
    need((m.home / "interrupt-asked").exists(), "interrupt: the old base's check never ran, so none was sent")
    stopped_as_before(m, before, code, last, "interrupted")


def test_a_run_that_was_killed_before_the_first_write_is_given_back_first(make):
    m = make()
    m.shim("chezmoi", "status*", "kill -9 $PPID; exit 1")
    code, out, last = m.go()
    need(code != 0 and not m.branch(m.base), "killed: the run was not killed while it was switched")
    m.unshim()
    m.put("suites-fail", ABORTS["suite"])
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
    for _ in range(2):    # and each later run, until the script works
        code, out, last = m.go()
        need(code == 3 and last.startswith("Gone back, but a script still fails:") and "gen" in last, "later: " + out)
        gone_back(m)
    need('"gen.sh"' in "".join(p.read_text() for p in m.keep.glob("going-back*/record.json")), "later: not in the record")
    (m.home / "broken-gen").unlink()
    m.put("ran")
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back.") and "gen" in m.read("ran").split(), "mended: " + out)
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "mended, once more: " + out)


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


# --- what an apply would replace or delete is copied first ------------------------------------------

KINDS = ("file", "link", "folder", "gone")          # what the old version has at a name; "gone": it removes it
DISKS = ("file", "link", "folder", "missing")       # what the person has there


def leaves(path, at=""):
    """{place below PATH: what is there} for each file and link, following no link."""
    if path.is_symlink():
        return {at: "-> " + os.readlink(path)}
    if path.is_dir():
        found = {}
        for child in path.iterdir():
            found.update(leaves(child, at + "/" + child.name))
        return found
    return {at: path.read_bytes()} if path.exists() else {}


def pair_sources():
    old = {".chezmoiremove": "".join(".p-gone-%s\n" % d for d in DISKS)}
    for d in DISKS:
        old["dot_p-file-" + d] = "old"
        old["symlink_dot_p-link-" + d] = "Devel/list.yaml\n"
        old["dot_p-folder-%s/keep" % d] = "old"
    old["exact_dot_p-exact/keep"] = "old"
    return old


def test_each_thing_the_apply_would_replace_or_delete_is_copied_first(make):
    m = make(old_extra=pair_sources())
    # A file where the old version has a folder has a case of its own: chezmoi can't read past it.
    names = [".p-%s-%s" % (kind, disk) for kind in KINDS for disk in DISKS if (kind, disk) != ("folder", "file")]
    shutil.rmtree(m.home / ".p-folder-file")
    for name in names:
        path, disk = m.home / name, name.rsplit("-", 1)[1]
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
        if disk == "file":
            m.put(name, "mine " + name)
        elif disk == "link":          # a relative link to a folder that holds a file of the same name
            m.put("Devel/other%s/keep" % name, "theirs " + name)
            path.symlink_to("Devel/other" + name)
        elif disk == "folder":
            m.put(name + "/keep", "mine " + name)
            m.put(name + "/deep/mine", "deep " + name)
    m.put(".p-exact/mine", "extra")
    m.put(".p-exact/sub/mine", "extra too")
    names.append(".p-exact")
    before = {name: leaves(m.home / name) for name in names}
    theirs = leaves(m.home / "Devel")
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "pairs: " + out)
    lost = []
    for name in names:
        now = leaves(m.home / name)
        copies = [leaves(p) for p in m.keep.glob("going-back*/asked*/base/" + name)]
        for at, was in before[name].items():
            if now.get(at) != was and not any(c.get(at) == was for c in copies):
                lost.append(name + at)
    need(not lost, "pairs: lost, with no copy: %s" % lost)
    need(leaves(m.home / "Devel") == theirs, "pairs: what a link of the person's leads to has changed")


@pytest.mark.parametrize("there", ["file", "link"])
def test_a_file_where_the_old_version_has_a_folder_stops_and_is_kept(make, there):
    m = make(old_extra={"dot_p-folder/keep": "old"})
    shutil.rmtree(m.home / ".p-folder")
    mine = m.put(".p-folder" if there == "file" else "Devel/aim", "my own")
    if there == "link":
        (m.home / ".p-folder").symlink_to("Devel/aim")
    before = m.picture()
    code, out, last = m.go()
    stopped_as_before(m, before, code, last, ".p-folder is not a folder", "Move it")
    need(mine.read_text() == "my own", "in the way: changed")
    (m.home / ".p-folder").rename(m.home / "mine-moved")
    code, out, last = m.go()
    need(code == 0 and m.read(".p-folder/keep") == "old", "in the way, moved: " + out)


def test_a_copy_that_differs_stops(make):
    m = make()
    m.put(".zshrc", "my own line")
    before = m.picture()
    code, out, last = m.go(patch="real = shutil.copy2\n"
                                 "def bad(source, target, **kw):\n"
                                 "    real(source, target, **kw)\n"
                                 "    if '/asked' in str(target):\n"
                                 "        open(target, 'a').write('x')\n"
                                 "shutil.copy2 = bad")
    stopped_as_before(m, before, code, last, "differs")


# --- a private layer whose applies write no record --------------------------------------------------

def test_a_layer_without_a_record_goes_back_to_the_commit_of_the_save(make):
    m = make(unrecorded=True)
    need("deployed head" not in (m.keep / "apply-status.txt").read_text().split("\noverlay")[1],
         "setup: the layer has a record")
    kept = m.head(m.over, "old-version").strip()
    need((m.keep / "overlay-head").read_text().strip() == kept, "unrecorded: the save kept another commit")
    need((m.keep / "overlay-status.txt").is_file(), "unrecorded: the save kept no status")
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "unrecorded: " + out)
    gone_back(m)
    need(any("names no commit for the private layer" in line and kept in line for line in out.splitlines()),
         "unrecorded: it does not say which commit it took")


def test_a_second_try_of_a_layer_without_a_record_goes_back_too(make):
    m = make(unrecorded=True)
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "first time: " + out)
    gone_back(m)
    for step in try_again_steps():
        code, out = m.run(["sh", "-c", step], shims=False)
        need(code == 0 and "stop and report" not in out, "again: a step of the text failed: " + out)
        need(step != save_block() or out.rstrip().endswith("saved"), "again: not saved: " + out)
    # Part 3 once more.
    m.config("new")
    m.apply()
    code, out, last = m.go()
    need(code == 0 and last.startswith("Gone back."), "second time: " + out)
    gone_back(m)


def test_a_commit_that_apply_status_names_wins(make):
    m = make()
    (m.keep / "overlay-head").write_text(m.head(m.over, "main"))
    code, out, last = m.go()
    need(code == 0, "wins: " + out)
    gone_back(m)
    need("names no commit" not in out, "wins: it says that it took the kept commit")


# --- each check, with a case that fails without it ---------------------------------------------------

def test_a_change_in_a_checkout_stops_the_switch_of_a_later_run(make):
    m = make()
    m.put("broken-gen")
    code, out, last = m.go()
    partly(code, last)
    m.git(m.base, "switch", "-q", "main")
    mine = m.put(".local/share/chezmoi/new-file", "x")
    code, out, last = m.go()
    partly(code, last, "uncommitted")
    need(m.branch(m.base) == "main" and mine.exists(), "later switch: it switched")


@pytest.mark.parametrize("moves", [False, True])
def test_the_layers_scripts_are_forgotten_only_where_the_newer_version_dropped_one(make, moves):
    lay = {"run_onchange_after_lay.sh": script("lay", "1")}
    m = make(layer_extra=lay, layer_gone=list(lay) if moves else ())
    m.put("ran")
    code, out, last = m.go()
    need(code == 0, "layer records: " + out)
    need(("lay" in m.read("ran").split()) == moves, "layer records: ran %s" % m.read("ran"))


EVERY = {"run_after_every.sh": script("every", "1")}


def test_another_script_that_fails_on_a_later_run_stops(make):
    m = make(old_extra=EVERY)
    m.put("broken-gen")
    code, out, last = m.go()
    partly(code, last, "gen")
    (m.home / "broken-gen").unlink()
    m.put("broken-every")
    code, out, last = m.go()
    partly(code, last, "every")


BREW = {"run_after_check-required-brew-tools.sh": script("brew", "1")}


def test_a_script_that_stops_on_purpose_after_a_write_is_never_passed(make):
    m = make(old_extra={**BREW, "run_after_zz-later.sh": script("later", "1")})
    m.put("broken-brew")
    for _ in range(2):
        m.put("ran")
        code, out, last = m.go()
        partly(code, last, "on purpose", "check-required-brew-tools")
        need("later" not in m.read("ran").split(), "on purpose: a script after it ran")


# It sorts after `gen`, so it is reached only past the script that failed.
LATE = {"run_after_zz-check-required-brew-tools.sh": script("brew", "1")}


def test_a_script_that_stops_on_purpose_is_not_counted_as_one_that_still_fails(make):
    m = make(old_extra=LATE)
    m.put("broken-gen")
    code, out, last = m.go()
    partly(code, last, "gen")
    m.put("broken-brew")
    code, out, last = m.go()
    partly(code, last, "on purpose", "check-required-brew-tools")


def test_another_fault_beside_the_known_script_stops(make):
    m = make()
    m.put("broken-gen")
    code, out, last = m.go()
    partly(code, last, "gen")
    m.shim("chezmoi", "apply*--keep-going*", '"%s" "$@"; echo "chezmoi: odd fault" >&2; exit 1' % CHEZMOI)
    code, out, last = m.go()
    partly(code, last)


def test_an_interrupt_during_an_apply_that_works_stops_at_once(make):
    m = make()
    m.shim("chezmoi", "apply*", 'trap "" INT; "%s" "$@" && { : > "$HOME/interrupt-came"; kill -INT $PPID; sleep 1; }; exit 0'
           % CHEZMOI)
    m.shim("chezmoi-overlay", "status*", '[ ! -e "$HOME/interrupt-came" ] || : > "$HOME/interrupt-passed"')
    code, out, last = m.go()
    partly(code, last, "interrupted")
    need(not (m.home / "interrupt-passed").exists(), "interrupt: a further command ran")


@pytest.mark.parametrize("target", ["apply", "keep"])
def test_a_file_changed_after_chezmoi_wrote_it_is_not_taken_for_applied(make, target):
    m = make()
    change = 'echo changed > "$HOME/.zz"' if target == "apply" else 'echo changed > "$HOME/.claude/settings.json"'
    m.shim("chezmoi", "apply*", '"%s" "$@"; s=$?; %s; exit $s' % (CHEZMOI, change))
    code, out, last = m.go()
    if target == "apply":
        partly(code, last, "reach", ".zz")
    else:       # a saved file is put back in the last step, so a change to it is no fault
        need(code == 0 and m.read(".claude/settings.json") == "SAVED", "changed saved file: " + out)


def test_a_source_that_an_apply_moved_stops(make):
    m = make()
    m.shim("chezmoi-overlay", "apply*", '"%s" "$@" && git -C "$HOME/.local/share/chezmoi" -c user.name=t '
           '-c user.email=t@example.invalid -c commit.gpgsign=false commit -q --allow-empty -m x; exit 0'
           % (m.home / ".local/bin/chezmoi-overlay"))
    code, out, last = m.go()
    partly(code, last, "no longer on its old commit")
    finish(m)


def test_nothing_is_moved_aside_from_behind_a_link_of_the_old_version(make):
    m = make(old_extra={"symlink_dot_zlink": "Devel\n"})
    # The newer version has a folder there, with a file whose name the person's own folder has too.
    (m.home / ".zlink").unlink()
    m.put(".zlink/old-only", "newer")
    m.commit(m.base, {"home/dot_zlink/old-only": "newer"})
    status = m.keep / "apply-status.txt"
    need("deployed head" in status.read_text(), "setup: no record")
    code, out, last = m.go()
    need(code == 0, "link: " + out)
    need(m.read("Devel/old-only") == "THEIRS", "link: the person's file behind the link was moved")


def test_giving_back_keeps_what_it_takes_out_of_the_way(make):
    m = make()
    m.shim("chezmoi", '*"state delete"*')
    code, out, last = m.go()
    need(code != 0, "undone: " + out)
    kept = [p.read_text() for p in m.keep.glob("going-back*/undone*/.claude/settings.json")]
    need(kept == ["SAVED"], "undone: not moved and kept: %s" % kept)


def test_giving_back_says_where_a_branch_moved_meanwhile(make):
    m = make()
    m.shim("chezmoi", '*"state delete"*', 'git -C "$HOME/.local/share/chezmoi" update-ref refs/heads/main old-version; exit 1')
    code, out, last = m.go()
    need(code != 0 and last.startswith("Stop, change nothing more, and report.") and "as before" not in last,
         "moved branch: " + last)


def test_giving_back_puts_the_leftover_folder_back(make):
    m = make()
    m.put(".local/share/chezmoi/home/x/stray.log", "ignored")
    before = m.picture()
    m.shim("chezmoi", '*"state delete"*')
    code, out, last = m.go()
    m.unshim()
    need("leftover home/" in out, "leftover: it was not moved aside first")
    stopped_as_before(m, before, code, last)


def test_a_finished_way_back_is_not_called_so_after_the_sources_moved(make):
    m = make()
    code, out, last = m.go()
    need(code == 0, "finished: " + out)
    m.git(m.base, "switch", "-q", "main")
    code, out, last = m.go()
    need(code != 0 and "have moved since" in last and m.branch(m.base) == "main", "moved since: " + out)
    need(last.startswith("Stop, change nothing more, and report.") and "save again" not in out, "moved since: " + out)


@pytest.mark.parametrize("sig", ["TERM", "HUP"])
def test_a_closed_terminal_or_a_stop_signal_gives_the_machine_back(make, sig):
    m = make()
    before = m.picture()
    m.shim("chezmoi", '*"state delete"*', 'trap "" TERM HUP; kill -%s $PPID; sleep 1; exit 0' % sig)
    code, out, last = m.go()
    m.unshim()
    stopped_as_before(m, before, code, last, "interrupted")


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, *sys.argv[1:]]))
