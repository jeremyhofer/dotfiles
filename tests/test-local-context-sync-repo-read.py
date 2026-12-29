#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""`local-context-sync` asks `repo-read name` about a clone, and runs no git there itself.

Three things are held. The question's answers equal those of the git commands that the tool ran before.
A program that the clone's config names does not run. A submodule and a `--separate-git-dir` clone are
refused with one line, and nothing changes there.

The planted cases first run a git command and assert that the marker RAN: a case whose control stays
silent proves nothing. The marker only writes a file inside the fixture. The tool before already set
core.fsmonitor=false, and none of its commands reached a filter or a textconv. What it did reach is the
fetch program of a partial clone, on reading an object that is not there."""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", source_path("private_dot_local"), "bin")
TOOL = os.path.join(BIN, "executable_local-context-sync")
READER = os.path.join(BIN, "executable_repo-read")
NAME = "CLAUDE.local.md"
# A name and a folder with characters that git quotes, or reads as a pattern or as pathspec magic.
ODD_NAME = ":(x) a[1]*?\n\u00e9\"\\.md"
ODD_FOLDER = "od d[1]*\u00e9"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="lcs-reader-test."))
        self.addCleanup(shutil.rmtree, self.top, True)
        for name in ("home", "texts", "state", "tmp", "user"):
            os.mkdir(os.path.join(self.top, name))
        self.home = os.path.join(self.top, "home")
        self.marker = os.path.join(self.top, "marker")
        self.program = os.path.join(self.top, "planted")
        with open(self.program, "w") as fh:
            fh.write("#!/bin/sh\necho ran >> '%s'\nexit 0\n" % self.marker)
        os.chmod(self.program, 0o755)
        self.env = {"PATH": os.environ["PATH"], "HOME": os.path.join(self.top, "user"), "LC_ALL": "C",
                    "TMPDIR": os.path.join(self.top, "tmp"), "XDG_CONFIG_HOME": os.path.join(self.top, "xdg"),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "LOCAL_CONTEXT_SYNC_HOME": self.home,
                    "LOCAL_CONTEXT_SYNC_TEXTS": os.path.join(self.top, "texts"),
                    "LOCAL_CONTEXT_SYNC_STATE": os.path.join(self.top, "state")}

    def git(self, where, *args, ok=True, data=None, env=None):
        p = subprocess.run(["git", "-C", where, "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                            "commit.gpgsign=false", "-c", "protocol.file.allow=always"] + list(args),
                           env=dict(self.env, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60, **({"input": data} if data is not None else {"stdin": subprocess.DEVNULL}))
        if ok:
            self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr.decode()))
        return p

    def write(self, *parts, text="x\n"):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def clone(self, rel="w/repo", ignore=NAME + "\n"):
        path = os.path.join(self.home, rel)
        os.makedirs(path)
        self.git(path, "init", "-q", "-b", "main")
        if ignore is not None:
            self.write(path, ".gitignore", text=ignore)
        return path

    def commit(self, repo):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "--allow-empty", "-m", "one")

    def worktree(self, main, rel):
        path = os.path.join(self.home, rel)
        self.git(main, "worktree", "add", "-q", "--detach", path)
        return path

    def text(self, rel="w/repo", body="rule one\n"):
        return self.write(self.top, "texts", rel, NAME, text=body)

    def run_tool(self):
        return subprocess.run([sys.executable, TOOL], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)

    def ask(self, repo, name=NAME, others=True):
        args = [sys.executable, READER, "name"] + (["--others"] if others else []) + [repo, "--", name]
        p = subprocess.run(args, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        return json.loads(p.stdout)

    def ran(self):
        found = os.path.exists(self.marker)
        if found:
            os.unlink(self.marker)
        return found


class Answers(Fixture):
    """Each answer against the command that the tool ran before."""

    def old(self, repo, name):
        def run(*args, **kw):
            return self.git(repo, "-c", "core.fsmonitor=false", "-c", "core.excludesFile=" + os.devnull,
                            *args, ok=False, env={"GIT_OPTIONAL_LOCKS": "0"}, **kw)

        def out(p):
            return p.stdout.decode("utf-8", "surrogateescape").rstrip("\n")

        def blob(spec):
            p = run("cat-file", "blob", spec)
            return sha(p.stdout) if p.returncode == 0 else None

        literal = "./" + name
        head = run("rev-parse", "-q", "--verify", "HEAD").returncode == 0
        tree = run("--literal-pathspecs", "ls-tree", "-z", "--name-only", "HEAD", "--", name)
        ignored = run("check-ignore", "-q", "--", literal).returncode
        why = run("check-ignore", "-v", "-z", "--no-index", "--stdin", data=literal.encode() + b"\0")
        negated = None
        if why.returncode == 0:
            source, line, pattern = why.stdout.split(b"\0")[:3]
            if pattern.startswith(b"!"):
                negated = "%s:%s" % (os.fsdecode(source), line.decode())
        others = []
        if head:
            staged = run("diff", "--cached", "-z", "--name-only", "--no-renames", "--diff-filter=AMT",
                         "HEAD", "--").stdout.split(b"\0")
            others = sorted([p.decode("utf-8", "replace"), blob(b":" + p)] for p in staged
                            if p and p != os.fsencode(name))
        return {"toplevel": out(run("rev-parse", "--show-toplevel")),
                "git_dir": out(run("rev-parse", "--absolute-git-dir")),
                "exclude": out(run("rev-parse", "--git-path", "info/exclude")),
                "tracked": bool(run("--literal-pathspecs", "ls-files", "-z", "--", name).stdout),
                "committed": bool(tree.stdout) if tree.returncode == 0 else (None if head else False),
                "head": blob("HEAD:" + name), "index": blob(":" + name),
                "ignored": {0: True, 1: False}.get(ignored), "negated": negated, "others": others}

    def same(self, repo, name=NAME, **expect):
        got, old = self.ask(repo, name), self.old(repo, name)
        self.assertEqual(got, old)
        for key, value in expect.items():
            self.assertEqual(got[key], value, key)
        return got

    def states(self, repo, name=NAME):
        """Every state of one file, in a checkout that has no commit of it yet."""
        ignore = os.path.join(repo, ".gitignore")
        self.same(repo, name, tracked=False, committed=False, head=None, index=None)
        self.write(repo, name, text="mine\n")
        self.write(ignore, text="*.md\n")
        self.same(repo, name, tracked=False, ignored=True, negated=None)
        self.write(ignore, text="")
        self.same(repo, name, ignored=False, negated=None)
        self.git(repo, "add", "-f", "--", "./" + name)
        self.same(repo, name, tracked=True, committed=False, head=None, index=sha(b"mine\n"), ignored=False)
        self.git(repo, "commit", "-q", "-m", "two")
        self.same(repo, name, committed=True, head=sha(b"mine\n"), index=sha(b"mine\n"))
        self.write(repo, name, text="edited\n")
        self.same(repo, name, committed=True, head=sha(b"mine\n"), index=sha(b"mine\n"))
        self.git(repo, "add", "-f", "--", "./" + name)
        self.same(repo, name, head=sha(b"mine\n"), index=sha(b"edited\n"))
        # A removal staged, and the text staged at another path with an odd name.
        self.git(repo, "rm", "-q", "--cached", "-f", "--", "./" + name)
        other = "o\nth er %s.md" % sha(name.encode())[:6]       # a new one for each file asked about
        self.write(repo, other, text="mine\n")
        self.git(repo, "add", "-f", "--", other)
        got = self.same(repo, name, tracked=False, committed=True, index=None)
        self.assertEqual(got["others"], [[other, sha(b"mine\n")]])

    def test_an_unborn_head(self):
        repo = self.clone()
        self.same(repo, tracked=False, committed=False, ignored=True, others=[])

    def test_every_state_of_one_file(self):
        repo = self.clone()
        self.commit(repo)
        self.states(repo)

    def test_every_state_in_a_linked_worktree(self):
        repo = self.clone("w/main")
        self.commit(repo)
        self.states(self.worktree(repo, "w/wt"))

    def test_unusual_characters(self):
        repo = self.clone("w/" + ODD_FOLDER, ignore=None)
        self.commit(repo)
        self.states(repo, ODD_NAME)
        self.commit(repo)
        self.states(self.worktree(repo, "w/wt " + ODD_FOLDER), ODD_NAME.replace(".md", "2.md"))

    def test_the_line_that_negates(self):
        main = self.clone("w/main", ignore="# x\n*.md\n!%s\n" % NAME)
        self.commit(main)
        wt = self.worktree(main, "w/wt")
        for repo in (main, wt):
            self.same(repo, ignored=False, negated=".gitignore:3")
            os.unlink(os.path.join(repo, ".gitignore"))
        self.write(main, ".git", "info", "exclude", text="!%s\n" % NAME)
        self.same(main, ignored=False, negated=".git/info/exclude:1", exclude=".git/info/exclude")
        real = os.path.join(main, ".git", "info", "exclude")
        self.same(wt, ignored=False, negated=real + ":1", exclude=real)
        self.write(real, text=NAME + "\n")
        self.same(wt, ignored=True, negated=None)

    def test_a_global_ignore_file_does_not_count(self):
        repo = self.clone(ignore=None)
        self.write(self.top, "xdg", "git", "ignore", text=NAME + "\n")
        self.write(self.top, "user", ".gitconfig", text="[core]\n\texcludesFile = %s\n"
                   % self.write(self.top, "outside", text=NAME + "\n"))
        self.assertFalse(self.ask(repo)["ignored"])

    def test_the_other_paths_are_read_only_when_asked(self):
        repo = self.clone()
        self.commit(repo)
        self.assertIsNone(self.ask(repo, others=False)["others"])

    def test_a_name_in_a_folder_is_refused(self):
        repo = self.clone()
        for name in ("a/b", "", ".", "..", ".git"):
            p = subprocess.run([sys.executable, READER, "name", repo, "--", name], env=self.env,
                               capture_output=True, timeout=60)
            self.assertEqual(p.returncode, 1, (name, p.stderr))

    def test_help(self):
        p = subprocess.run([sys.executable, READER, "--help"], env=self.env, capture_output=True, timeout=60)
        self.assertIn(b"repo-read name [--others] DIR -- NAME", p.stdout)


class Planted(Fixture):
    def test_fsmonitor(self):
        repo = self.clone()
        self.commit(repo)
        self.git(repo, "config", "core.fsmonitor", self.program)
        self.git(repo, "status", ok=False)
        self.assertTrue(self.ran(), "the control did not run the marker")
        self.text()
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.ran(), "the tool ran the planted program")

    def test_the_fetch_program_of_a_partial_clone(self):
        repo = self.clone()
        self.write(repo, NAME, text="the repository's own\n")
        self.git(repo, "add", "-f", NAME)
        self.commit(repo)
        blob = self.git(repo, "rev-parse", "HEAD:" + NAME).stdout.decode().strip()
        for key, value in (("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                           ("remote.origin.url", repo), ("remote.origin.uploadpack", self.program)):
            self.git(repo, "config", key, value)
        os.unlink(os.path.join(repo, ".git", "objects", blob[:2], blob[2:]))
        self.git(repo, "cat-file", "blob", "HEAD:" + NAME, ok=False)
        self.assertTrue(self.ran(), "the control did not run the marker")
        self.text()
        # The record says the tool wrote the path, so it reads HEAD's blob.
        self.write(self.top, "state", "record.json", text=json.dumps(
            {"version": 1, "files": {"w/repo/" + NAME: sha(b"rule one\n")}}))
        r = self.run_tool()
        self.assertFalse(self.ran(), "the tool ran the planted program")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Git could not say", r.stderr)


class OtherLayouts(Fixture):
    """A submodule and a --separate-git-dir clone: nothing changes, one line, and the run fails."""

    def snapshot(self, *roots):
        found = {}
        for root in roots:
            for folder, _dirs, files in os.walk(root):
                for name in files:
                    with open(os.path.join(folder, name), "rb") as fh:
                        found[os.path.join(folder, name)] = fh.read()
        return found

    def refused(self, repo, *also):
        before = self.snapshot(repo, *also)
        r = self.run_tool()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertIn(repo + ":", r.stderr)
        self.assertEqual(self.snapshot(repo, *also), before)

    def case(self, make):
        text = self.text()
        repo, gitdir = make()
        self.refused(repo, gitdir)
        self.assertFalse(os.path.exists(os.path.join(repo, NAME)))
        # A file the tool wrote before stays, also once its text has left.
        self.write(repo, NAME, text="rule one\n")
        self.write(self.top, "state", "record.json", text=json.dumps(
            {"version": 1, "files": {"w/repo/" + NAME: sha(b"rule one\n")}}))
        self.write(self.top, "state", "record.v2.json", text=json.dumps(
            {"version": 2, "files": {"w/repo/" + NAME: {"hashes": [sha(b"rule one\n")], "released": False}},
             "mirror": {"w/repo/" + NAME: sha(b"rule one\n")}}))
        os.unlink(text)
        self.refused(repo, gitdir)

    def test_the_line_says_the_way_out(self):
        """A refused layout names its own way out, not `git status`; another Git failure keeps that line."""
        text = self.text()
        inner, outer = self.clone("src/inner"), self.clone("w", ignore=None)
        self.commit(inner)
        self.git(outer, "submodule", "add", "-q", inner, "repo")
        repo = os.path.join(outer, "repo")
        dot = os.path.join(repo, ".git")
        with open(dot) as fh:
            submodule = fh.read()

        def line():
            r = self.run_tool()
            self.assertEqual((r.returncode, r.stdout, len(r.stderr.splitlines())), (1, "", 1), r.stderr)
            return r.stderr

        def linked():
            os.unlink(dot)
            os.symlink(os.path.join(self.top, "apart"), dot)

        def separate():
            self.git(self.top, "init", "-q", "--bare", os.path.join(self.top, "apart"))
            os.unlink(dot)
            self.write(dot, text="gitdir: %s\n" % os.path.join(self.top, "apart"))

        for make in (lambda: None, separate, linked):
            make()
            said = line()
            self.assertNotIn("git status", said)
            self.assertIn("remove the text for this clone from the private layer", said)
            self.assertIn("make it an ordinary clone", said)
            self.assertNotIn("record", said)        # the tool never wrote here
        # Where the record names the file, removing the text alone would not let a run pass.
        self.write(self.top, "state", "record.json", text=json.dumps(
            {"version": 1, "files": {"w/repo/" + NAME: sha(b"rule one\n")}}))
        self.assertIn('remove the entry "w/repo/%s"' % NAME, line())
        os.unlink(text)
        for there in (False, True):                 # the file gone, then standing
            if there:
                self.write(repo, NAME, text="rule one\n")
            said = line()
            self.assertNotIn("git status", said)
            self.assertNotIn("remove the text", said)
            self.assertIn("make it an ordinary clone", said)
            self.assertIn('remove the entry "w/repo/%s"' % NAME, said)
        os.unlink(dot)
        self.write(dot, text=submodule)
        self.assertNotIn("git status", line())
        # Another Git failure: an empty .git file.
        self.write(dot, text="")
        self.assertIn("check the clone with git status", line())
        os.unlink(os.path.join(repo, NAME))
        self.assertIn("check the clone with git status", line())
        self.text()
        self.assertIn("check the clone with git status", line())

    def test_a_submodule(self):
        def make():
            inner, outer = self.clone("src/inner"), self.clone("w", ignore=None)
            self.commit(inner)
            self.git(outer, "submodule", "add", "-q", inner, "repo")
            return os.path.join(outer, "repo"), os.path.join(outer, ".git", "modules", "repo")
        self.case(make)

    def test_a_separate_git_dir(self):
        def make():
            repo, gitdir = os.path.join(self.home, "w", "repo"), os.path.join(self.top, "apart")
            os.makedirs(repo)
            self.git(repo, "init", "-q", "--separate-git-dir", gitdir)
            self.write(repo, ".gitignore", text=NAME + "\n")
            return repo, gitdir
        self.case(make)


class Refusals(Fixture):
    """A refusal names what was found and the step that mends it, and the step does mend it."""

    def refused(self, repo):
        r = self.run_tool()
        self.assertEqual((r.returncode, r.stdout, len(r.stderr.splitlines())), (1, "", 1), r.stderr)
        self.assertIn(repo + ":", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(repo, NAME)))
        self.assertNotIn("git status", r.stderr)
        self.assertNotIn("ordinary clone", r.stderr)
        return r.stderr

    def passes(self, repo):
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(repo, NAME)), r.stdout)

    def test_a_linked_info_exclude(self):
        repo = self.clone(ignore=None)
        real = self.write(self.top, "shared-exclude", text=NAME + "\n")
        exclude = os.path.join(repo, ".git", "info", "exclude")
        if os.path.exists(exclude):
            os.unlink(exclude)
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        os.symlink(real, exclude)
        self.text()
        said = self.refused(repo)
        self.assertIn("%s is a symbolic link" % exclude, said)
        self.assertIn("replace it with a regular file that holds the same lines", said)
        with open(exclude) as fh:                                    # the step
            lines = fh.read()
        os.unlink(exclude)
        self.write(exclude, text=lines)
        self.passes(repo)

    def test_a_worktree_moved_by_hand(self):
        main = self.clone("w/main one")
        self.commit(main)
        old = self.worktree(main, "w/wt")
        repo = os.path.join(self.home, "w", "moved to")
        os.rename(old, repo)
        self.write(repo, ".gitignore", text=NAME + "\n")
        self.text("w/moved to")
        said = self.refused(repo)
        self.assertIn("moved by hand", said)
        step = said.split("run `", 1)[1].split("`", 1)[0]
        self.assertEqual(shlex.split(step), ["git", "-C", main, "worktree", "repair", repo])
        self.git(self.top, *shlex.split(step)[1:])                   # the step
        self.passes(repo)

    def test_a_chezmoi_checkout_is_named_by_its_entry(self):
        repo = self.clone()
        self.write(repo, ".chezmoiroot", text="home\n")
        self.text()
        r = self.run_tool()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("the clone holds .chezmoiroot, so", r.stderr)


class Copied(Fixture):
    """The two tools copied into the fixture, so a case can change a constant of theirs."""

    def copies(self, *changes):
        folder = os.path.join(self.top, "bin")
        os.mkdir(folder)
        for source, name in ((TOOL, "local-context-sync"), (READER, "repo-read")):
            with open(source) as fh:
                code = fh.read()
            for tool, old, new in changes:
                if tool == name:
                    self.assertIn(old, code)
                    code = code.replace(old, new)
            with open(os.path.join(folder, name), "w") as fh:
                fh.write(code)
        return os.path.join(folder, "local-context-sync")

    def run_copy(self, tool):
        return subprocess.run([sys.executable, tool], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)

    def test_a_clone_that_runs_out_of_time_is_asked_no_more(self):
        """A pipe for a .gitignore keeps git waiting. One command waits out the limit, and the next clone is
        still written."""
        tool = self.copies(("local-context-sync", '"--timeout", "60"', '"--timeout", "2"'))
        slow, next_one = self.clone("w/a-slow", ignore=None), self.clone("w/b-next")
        self.commit(slow)
        os.mkfifo(os.path.join(slow, ".gitignore"))
        self.text("w/a-slow")
        self.text("w/b-next")
        log, bin_dir = os.path.join(self.top, "log"), os.path.join(self.top, "gitbin")
        self.write(bin_dir, "git", text="#!/bin/sh\ncase \" $* \" in *\" check-ignore \"*) echo \"$GIT_WORK_TREE\" "
                   ">> '%s';; esac\nexec '%s' \"$@\"\n" % (log, shutil.which("git")))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        self.env["PATH"] = bin_dir + ":" + self.env["PATH"]
        r = self.run_copy(tool)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("%s: git check-ignore took over 2 seconds" % slow, r.stderr)
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(next_one, NAME)), r.stderr)
        with open(log) as fh:
            self.assertEqual(fh.read().splitlines().count(slow), 1, "the slow clone was asked again")

    def test_a_later_question_that_runs_out_of_time_is_the_last(self):
        """The time can run out on a question after the first, where the tool goes on without that answer. A
        stand-in repo-read logs each call: the fourth call for the slow clone runs out of time."""
        tool = self.copies()
        log = os.path.join(self.top, "log")
        self.write(os.path.dirname(tool), "repo-read", text='''import json, sys
clone = sys.argv[sys.argv.index("--") - 1]
with open(%r, "a") as fh:
    fh.write(clone + "\\n")
with open(%r) as fh:
    calls = fh.read().splitlines().count(clone)
if calls > 3 and clone.endswith("a-slow"):
    sys.stderr.write("repo-read: git log took over 2 seconds\\n")
    sys.exit(4)
print(json.dumps({"toplevel": clone, "git_dir": clone + "/.git", "exclude": ".git/info/exclude", "tracked": False,
                  "committed": False, "head": None, "index": None, "ignored": not clone.endswith("a-slow"), "negated": None, "others": []}))
''' % (log, log))
        slow, next_one = self.clone("w/a-slow"), self.clone("w/b-next")
        self.text("w/a-slow")
        self.text("w/b-next")
        r = self.run_copy(tool)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(next_one, NAME)), r.stderr)
        with open(log) as fh:
            self.assertEqual(fh.read().splitlines().count(slow), 4, "the slow clone was asked again")

    def test_a_linked_state_folder_is_not_the_clones_fault(self):
        """No runtime folder, so repo-read uses its state folder, which is a link."""
        tool = self.copies(("repo-read", 'RUNTIME = "/run/user"', "RUNTIME = %r" % os.path.join(self.top, "no-run")))
        repo = self.clone()
        self.text()
        state = os.path.join(self.top, "user", ".local", "state", "repo-read")
        elsewhere = os.path.join(self.top, "elsewhere")
        os.makedirs(elsewhere, 0o700)
        os.makedirs(os.path.dirname(state))
        os.symlink(elsewhere, state)
        r = self.run_copy(tool)
        self.assertEqual((r.returncode, len(r.stderr.splitlines())), (1, 1), r.stderr)
        self.assertIn("%s is a symbolic link" % state, r.stderr)
        self.assertNotIn("ordinary clone", r.stderr)
        self.assertNotIn("git status", r.stderr)
        self.assertIn("remove the link", r.stderr)
        os.unlink(state)                                             # the step
        r = self.run_copy(tool)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(repo, NAME)))


if __name__ == "__main__":
    unittest.main()
