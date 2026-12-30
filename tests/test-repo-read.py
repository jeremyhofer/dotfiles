#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""repo-read answers the same as git on a normal repository, and runs nothing that a repository names.

Each planted case first runs the git command that a tool used before, and asserts that the marker
program RAN: a case whose control stays silent proves nothing. Then it asks repo-read, and asserts that
the marker did not run. The marker only writes a file inside the fixture. OLD_BIN names a folder with
other copies of the callers, under their source names, to see their cases fail."""
import errno
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
import zlib
from unittest import mock
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", source_path("private_dot_local"), "bin")
TOOL = os.path.join(BIN, "executable_repo-read")
STATUS = ("status", "--porcelain=v1", "-z", "--ignore-submodules=all")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="repo-read-test."))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.tmp = os.path.join(self.top, "tmp")
        self.home = os.path.join(self.top, "home")
        os.mkdir(self.tmp)
        os.mkdir(self.home)
        self.marker = os.path.join(self.top, "marker")
        self.program = os.path.join(self.top, "planted")
        with open(self.program, "w") as fh:
            fh.write("#!/bin/sh\necho ran >> '%s'\nexit 0\n" % self.marker)
        os.chmod(self.program, 0o755)
        self.env = {"PATH": os.environ["PATH"], "HOME": self.home, "TMPDIR": self.tmp, "LC_ALL": "C",
                    "GIT_CONFIG_NOSYSTEM": "1"}
        with open(os.path.join(self.home, ".gitconfig"), "w") as fh:
            fh.write("[user]\n\tname = A\n\temail = a@example.com\n[protocol \"file\"]\n\tallow = always\n")

    def git(self, where, *args, ok=True, env=None, text=True, data=None):
        p = subprocess.run(["git", "-C", where] + list(args), env=dict(self.env, **(env or {})),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                           **({"input": data} if data is not None else {"stdin": subprocess.DEVNULL}))
        if ok:
            self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr.decode()))
        return p.stdout.decode() if text else p.stdout

    def write(self, *parts, text="x\n"):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def commit(self, repo, message, when, author=None):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "--allow-empty", "-m", message, env={
            "GIT_COMMITTER_DATE": "%d +0200" % when, "GIT_AUTHOR_DATE": "%d +0200" % (author or when)})

    def repo(self, name="repo", *init):
        path = os.path.join(self.top, name)
        subprocess.run(["git", "init", "-q", "-b", "main"] + list(init) + [path], env=self.env, check=True)
        self.write(path, "a.md", text="one\n")
        self.commit(path, "first: add a", 1700000000, 1690000000)
        self.write(path, "a.md", text="two\n")
        self.write(path, "sub", "b.md")
        self.commit(path, "second: change a\n\nplaced: x-park.md", 1700100000)
        return path

    def ask(self, *args, env=None, code=0):
        p = subprocess.run([sys.executable, TOOL] + list(args), env=dict(self.env, **(env or {})),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(p.returncode, code, p.stderr.decode())
        self.assertEqual(os.listdir(self.tmp), [], "a private folder was left behind")
        self.said = p.stderr.decode()
        return p.stdout

    def json(self, *args, **kw):
        return json.loads(self.ask(*args, **kw))

    def one(self, repo, path, *more):
        return self.json("file", *more, repo, "--", path)["files"][path]

    def ran(self):
        try:
            os.unlink(self.marker)
            return True
        except FileNotFoundError:
            return False


class Answers(Fixture):
    def same_status(self, repo):
        def entries(*more):
            toks, out = iter(self.git(repo, *STATUS, *more).split("\0")), []
            for entry in toks:
                if entry:
                    out.append(entry)
                    if entry[0] == "R":
                        next(toks)
            return out
        old = entries("--untracked-files=all")
        raw = self.ask("changed", "--each-file", repo).decode().split("\0")
        self.assertEqual([e[3:] for e in old], raw[:-1])
        self.assertEqual(int(self.ask("changed", "--count", repo)), len(entries()))
        return old

    def test_head(self):
        repo = self.repo()
        got = self.json("head", repo)
        self.assertEqual(got["branch"], "main")
        self.assertEqual(got["commit"], self.git(repo, "rev-parse", "HEAD").strip())
        self.assertEqual(got["short"], self.git(repo, "rev-parse", "--short", "HEAD").strip())
        self.assertEqual(got["date"], self.git(repo, "log", "-1", "--format=%cI").strip())
        self.assertEqual((got["subject"], got["time"]), ("second: change a", 1700100000))
        self.assertEqual((got["upstream"], got["ahead"], got["behind"]), (None, None, None))
        clone = os.path.join(self.top, "clone")
        self.git(self.top, "clone", "-q", repo, clone)
        self.git(clone, "reset", "-q", "--hard", "HEAD~1")
        self.commit(clone, "own", 1700200000)
        got = self.json("head", clone)
        self.assertEqual((got["upstream"], got["ahead"], got["behind"]), ("refs/remotes/origin/main", 1, 1))
        self.git(clone, "checkout", "-q", "--detach")
        got = self.json("head", clone)
        self.assertEqual((got["branch"], got["detached"], got["ahead"]), (None, True, None))

    def test_unborn(self):
        path = os.path.join(self.top, "new")
        subprocess.run(["git", "init", "-q", "-b", "main", path], env=self.env, check=True)
        self.write(path, "n")
        self.assertEqual((self.json("head", path)["branch"], self.json("head", path)["commit"]), ("main", None))
        self.assertEqual(self.ask("changed", path), b"n\0")
        self.assertIsNone(self.one(path, "n")["last"])

    def test_changed(self):
        repo = self.repo()
        self.assertEqual(self.ask("changed", repo), b"")
        self.assertEqual(self.ask("changed", "--count", repo), b"0\n")
        self.write(repo, "a.md", text="three\n")
        self.write(repo, "new\nline", text="n")
        self.write(repo, "folder", "x")
        self.write(repo, "folder", "y")
        self.git(repo, "mv", "sub/b.md", "sub/c.md")
        self.same_status(repo)
        self.assertEqual(set(self.ask("changed", "--only", "untracked", repo).split(b"\0")),
                         {b"new\nline", b"folder/", b""})

    def test_each_file_says_when_the_index_holds_a_submodule(self):
        repo = self.repo()
        self.write(repo, "new")
        before = self.ask("changed", "--each-file", repo)
        self.assertNotIn("submodule", self.said)
        self.git(repo, "update-index", "--add", "--cacheinfo",
                 "160000,%s,m" % self.git(repo, "rev-parse", "HEAD").strip())
        os.mkdir(os.path.join(repo, "m"))
        after = self.ask("changed", "--each-file", repo)
        self.assertIn("the index holds a submodule: m", self.said)
        self.assertEqual(after, before)                       # a submodule is still not looked at
        self.ask("changed", repo)
        self.assertEqual(self.said, "")

    def test_flags(self):
        repo = self.repo()
        self.assertEqual(self.ask("changed", "--flags", repo), b"")
        self.git(repo, "update-index", "--assume-unchanged", "a.md")
        self.git(repo, "update-index", "--skip-worktree", "sub/b.md")
        self.assertEqual(self.ask("changed", "--flags", repo), b"a.md\0sub/b.md\0")
        os.unlink(os.path.join(repo, "sub", "b.md"))          # as a sparse checkout leaves it
        self.assertEqual(self.ask("changed", "--flags", repo), b"a.md\0")
        self.assertEqual(self.ask("changed", "--flags", "--count", repo), b"1\n")

    def test_ignored(self):
        repo = self.repo()
        self.write(repo, ".gitignore", text="build/\n*.log\n")
        self.write(repo, "build", "deep", "x")
        self.write(repo, "new\n.log")
        self.write(repo, "seen")
        self.assertEqual(sorted(self.ask("changed", "--ignored", repo).split(b"\0")), [b"", b"build/", b"new\n.log"])
        self.ask("changed", "--ignored", "--flags", repo, code=2)
        self.ask("changed", "--ignored", "--only", "tracked", repo, code=2)
        for flag in ("--flags", "--ignored"):
            self.ask("changed", flag, "--moved-submodules", repo, code=2)

    def test_reflog(self):
        repo = self.repo()
        self.git(repo, "checkout", "-q", "-b", "side")
        self.commit(repo, "third: with\ttab", 1700200000)
        self.git(repo, "reset", "-q", "--hard", "HEAD~1")
        for ref in ("HEAD", "refs/heads/side", "refs/heads/main"):
            old = self.git(repo, "log", "-g", "-z", "--date=unix", "--format=%H%x00%gs%x00%gd", ref, "--")
            fields = old.rstrip("\n").split("\0")
            want = [[sha, subject, int(when.rsplit("@{", 1)[1].rstrip("}"))]
                    for sha, subject, when in zip(fields[0::3], fields[1::3], fields[2::3])]
            self.assertEqual(self.json("reflog", repo, ref)["entries"], want, ref)
        self.assertEqual(self.json("reflog", repo, "refs/heads/none")["entries"], [])
        for ref in ("refs/heads/../../HEAD", "config", "refs/heads/.x"):
            self.ask("reflog", repo, ref, code=1)
        log = os.path.join(repo, ".git", "logs", "refs", "heads", "side")
        os.rename(log, log + ".real")
        os.symlink(log + ".real", log)
        self.ask("reflog", repo, "refs/heads/side", code=1)

    def test_changed_same_size_soon_after_the_index(self):
        """A copy of the index with a new time would call a racy change clean."""
        repo = self.repo()
        path = self.write(repo, "a.md", text="old\n")
        self.git(repo, "add", "a.md")
        at = os.stat(path)
        self.write(repo, "a.md", text="new\n")
        os.utime(path, ns=(at.st_atime_ns, at.st_mtime_ns))
        index = os.path.join(repo, ".git", "index")
        os.utime(index, ns=(at.st_mtime_ns, at.st_mtime_ns))
        self.git(repo, "config", "core.trustctime", "false")
        self.same_status(repo)
        self.assertIn(b"a.md", self.ask("changed", repo))

    def test_a_git_folder_with_no_index_is_not_answered(self):
        repo = self.repo()
        container = os.path.join(self.top, "container")
        os.mkdir(container)
        self.git(self.top, "clone", "-q", "--bare", repo, os.path.join(container, ".git"))
        os.unlink(os.path.join(repo, ".git", "index"))
        # The control: git reads every file of the last commit as deleted.
        self.assertIn("D  a.md", self.git(repo, *STATUS, env={"GIT_OPTIONAL_LOCKS": "0"}))
        for folder in (repo, container):
            for only in ((), ("--only", "tracked"), ("--only", "untracked")):
                self.assertEqual(self.ask("changed", *only, folder, code=1), b"")
                self.assertIn("has no index", self.said)
        # The other two questions answer as before: each reads the index, and finds nothing in none.
        for flag in ("--flags", "--ignored"):
            self.assertEqual(self.ask("changed", flag, repo), b"")
        unborn = os.path.join(self.top, "unborn")
        subprocess.run(["git", "init", "-q", unborn], env=self.env, check=True)
        self.assertEqual(self.ask("changed", "--count", unborn), b"0\n")

    def test_a_mode_bit_counts_as_core_filemode_says(self):
        repo = self.repo()
        linked = os.path.join(self.top, "linked")
        self.git(repo, "worktree", "add", "-q", "-b", "side", linked)
        for folder in (repo, linked):
            os.chmod(os.path.join(folder, "a.md"), 0o755)
        for value, want in (("true", b"1\n"), ("false", b"0\n"), ("off", b"0\n")):
            self.git(repo, "config", "core.filemode", value)
            for folder in (repo, linked):
                self.assertEqual(int(want), len(self.git(folder, *STATUS).split("\0")) - 1, "the control")
                self.assertEqual(self.ask("changed", "--count", folder), want, value)
        self.git(repo, "config", "--unset", "core.filemode")
        self.write(repo, ".git", "extra", text="[core]\n\tfilemode = false\n")
        self.git(repo, "config", "include.path", os.path.join(repo, ".git", "extra"))
        self.assertEqual(self.ask("changed", "--count", repo), b"1\n")     # no include is followed

    def test_the_index_is_not_written(self):
        repo = self.repo()
        index = os.path.join(repo, ".git", "index")
        os.utime(os.path.join(repo, "a.md"), (1, 1))
        with open(index, "rb") as fh:
            before = (fh.read(), os.stat(index).st_mtime_ns)
        self.ask("changed", repo)
        self.one(repo, "a.md")
        with open(index, "rb") as fh:
            self.assertEqual(before, (fh.read(), os.stat(index).st_mtime_ns))

    def test_ignore_files(self):
        repo = self.repo()
        for name in ("by-global", "by-exclude", "by-repo", "seen"):
            self.write(repo, name)
        self.write(repo, ".git", "info", "exclude", text="by-exclude\n")
        self.write(repo, ".gitignore", text="by-repo\n")
        self.write(self.home, ".config", "git", "ignore", text="by-global\n")
        self.same_status(repo)
        self.assertNotIn(b"by-", self.ask("changed", repo))
        shutil.rmtree(os.path.join(self.home, ".config"))
        self.write(self.home, "my ignores", text="by-global\n")
        self.git(repo, "config", "--global", "core.excludesFile", "~/my ignores")
        self.same_status(repo)
        self.assertNotIn(b"by-", self.ask("changed", repo))

    def test_worktrees(self):
        repo = self.repo()
        self.git(repo, "branch", "old", "HEAD~1")
        for name, args in (("w old", ["%s", "old"]), ("wnew", ["-b", "new", "%s"]), ("wdet", ["--detach", "%s"])):
            self.git(repo, "worktree", "add", "-q", *[a.replace("%s", os.path.join(self.top, name)) for a in args])
        wnew = os.path.join(self.top, "wnew")
        self.write(wnew, "n")
        self.commit(wnew, "new work", 1700300000)
        for start in (repo, wnew):
            got = self.json("worktrees", start)
            self.assertEqual(got["default"], "main")
            rows = {os.path.basename(w["path"]): w for w in got["worktrees"]}
            self.assertEqual(got["worktrees"][0]["path"], repo)
            self.assertEqual([rows[n]["merged"] for n in ("repo", "w old", "wnew", "wdet")], [None, True, False, None])
            self.assertEqual([rows[n]["branch"] for n in ("w old", "wnew", "wdet")], ["old", "new", None])
            for w in rows.values():
                self.assertEqual(w["date"], self.git(w["path"], "log", "-1", "--format=%cI").strip())
        det = os.path.join(self.top, "wdet")
        self.write(det, "a.md", text="changed\n")
        self.same_status(det)
        self.assertTrue(self.json("head", det)["detached"])
        self.assertFalse(self.one(det, "a.md")["unchanged"])

    def test_commits(self):
        repo = self.repo()
        self.git(repo, "checkout", "-q", "-b", "side", "HEAD~1")
        self.commit(repo, "on side", 1700050000)
        self.git(repo, "checkout", "-q", "--detach", "main")
        self.commit(repo, "detached", 1700110000)
        self.git(repo, "tag", "-a", "-m", "t", "v1")
        self.git(repo, "tag", "tree", "HEAD^{tree}")
        self.commit(repo, "a snapshot", 1700120000)
        self.git(repo, "update-ref", "refs/git-snapshot/x", "HEAD")
        self.git(repo, "reset", "-q", "--hard", "HEAD~1")
        old = [ln.split("\x1f") for ln in self.git(
            repo, "log", "--exclude=refs/git-snapshot/*", "--exclude=refs/stash", "--all", "--no-merges",
            "--format=%H%x1f%at%x1f%s").splitlines()]
        got = self.json("commits", "--since", "0", "--until", "1800000000", repo)["commits"]
        self.assertEqual([[h, int(t), s] for h, t, s in old], got)
        got = self.json("commits", "--since", "1700050000", "--until", "1700110000", repo)["commits"]
        self.assertEqual([c[2] for c in got], ["second: change a", "on side"])

    def check_file(self, repo, path):
        got = self.one(repo, path)
        fmt = self.git(repo, "log", "-1", "--format=%H%n%ct%n%B", "--", path).split("\n", 2)
        self.assertEqual([got["last"]["commit"], got["last"]["time"]], [fmt[0], int(fmt[1])])
        self.assertEqual(got["last"]["message"].strip(), fmt[2].strip())
        added = self.git(repo, "log", "--follow", "--diff-filter=A", "--format=%ct", "-1", "--", path).strip()
        self.assertEqual(got["added"]["time"], int(added))
        quiet = subprocess.run(["git", "-C", repo, "diff", "--quiet", "HEAD", "--", path], env=self.env)
        self.assertEqual(got["unchanged"], quiet.returncode == 0)
        return got

    def test_file(self):
        repo = self.repo()
        got = self.check_file(repo, "a.md")
        self.assertTrue(got["tracked"] and got["unchanged"])
        ids = [self.git(repo, "hash-object", "--stdin", data=t).strip() for t in (b"one\n", b"two\n")]
        self.assertEqual(sorted(got["contents"]), sorted(ids))
        self.write(repo, "a.md", text="three\n")
        self.assertFalse(self.check_file(repo, "a.md")["unchanged"])
        self.git(repo, "add", "a.md")
        self.assertFalse(self.check_file(repo, "a.md")["unchanged"])
        self.git(repo, "mv", "sub/b.md", "sub/moved.md")
        self.commit(repo, "move b", 1700400000)
        self.assertEqual(self.check_file(repo, "sub/moved.md")["added"]["time"], 1700100000)
        self.write(repo, "loose")
        got = self.one(repo, "loose")
        self.assertEqual((got["tracked"], got["unchanged"], got["last"], got["contents"]), (False, False, None, []))
        for odd in ("new\nline.md", "gl*b[1].md", ":(top)x.md", "-dash.md"):
            self.write(repo, odd, text=odd)
        self.commit(repo, "odd names", 1700500000)
        for odd in ("new\nline.md", "gl*b[1].md", ":(top)x.md", "-dash.md"):
            got = self.one(repo, odd)
            self.assertTrue(got["unchanged"], odd)
            self.assertEqual(got["last"]["subject"], "odd names")
            self.assertEqual(len(got["contents"]), 1)
        self.assertEqual(self.one(repo, os.path.join(repo, "a.md"))["last"]["subject"], "move b")

    def test_file_outside_or_behind_another_repository(self):
        repo = self.repo()
        for path in ("../x", os.path.join(self.top, "marker"), ".git/config"):
            self.assertIn("error", self.one(repo, path))
        os.mkdir(os.path.join(repo, "sub", ".git"))
        got = self.one(repo, "sub/b.md")
        self.assertIn(os.path.join(repo, "sub", ".git"), got["error"])
        self.assertNotIn("last", got)

    def test_sha256(self):
        repo = self.repo("two", "--object-format=sha256")
        got = self.check_file(repo, "a.md")
        self.assertIn(hashlib.sha256(b"blob 4\0two\n").hexdigest(), got["contents"])
        self.write(repo, "a.md", text="three\n")
        self.same_status(repo)
        self.assertEqual(len(self.json("head", repo)["commit"]), 64)

    def test_shallow(self):
        repo = self.repo()
        path = os.path.join(self.top, "shallow")
        self.git(self.top, "clone", "-q", "--depth=1", "file://" + repo, path)
        self.check_file(path, "a.md")
        self.assertEqual(len(self.json("commits", "--since", "0", "--until", "1800000000", path)["commits"]), 1)
        self.write(path, "a.md", text="three\n")
        self.same_status(path)

    def test_split_index(self):
        repo = self.repo()
        self.git(repo, "update-index", "--split-index")
        self.write(repo, "c")
        self.git(repo, "add", "c")
        self.write(repo, "a.md", text="three\n")
        self.assertEqual(len(self.same_status(repo)), 2)

    def test_borrowed_objects(self):
        repo = self.repo()
        path = os.path.join(self.top, "borrower")
        self.git(self.top, "clone", "-q", "--shared", repo, path)
        self.check_file(path, "a.md")
        self.write(path, "a.md", text="three\n")
        self.same_status(path)

    def test_inherited_git_variables_are_dropped(self):
        repo, other = self.repo(), self.repo("other")
        self.write(other, "a.md", text="z")
        env = {"GIT_DIR": other + "/.git", "GIT_WORK_TREE": other, "GIT_INDEX_FILE": other + "/.git/index",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": self.program}
        self.assertEqual(self.ask("changed", repo, env=env), b"")
        self.assertFalse(self.ran())


class Name(Fixture):
    def name(self, repo, name="CLAUDE.local.md"):
        return self.json("name", repo, "--", name)

    def test_the_top_level_is_what_core_worktree_says(self):
        repo, other = self.repo(), os.path.join(self.top, "other")
        os.mkdir(other)
        self.git(repo, "config", "core.worktree", other)
        self.assertEqual(self.git(repo, "rev-parse", "--show-toplevel").strip(), other)
        self.assertEqual(self.name(repo)["toplevel"], other)

    def test_the_negating_line_of_a_tracked_file_and_of_a_name_that_reads_as_magic(self):
        repo, name = self.repo(), ":(x)a.md"
        for each in ("kept.md", name):
            self.write(repo, each)
        self.write(repo, ".gitignore", text="*.md\n!kept.md\n!*(x)a.md\n")
        self.git(repo, "add", "-f", "kept.md", "./" + name)
        self.assertEqual(self.name(repo, "kept.md")["negated"], ".gitignore:2")      # tracked: --no-index
        self.assertEqual(self.name(repo, name)["negated"], ".gitignore:3")           # "./" before the name


class FindsTheFolder(Fixture):
    def refused(self, folder, words):
        self.ask("head", folder, code=1)
        self.assertIn(words, self.said)

    def test_refusals(self):
        repo = self.repo()
        self.refused(os.path.join(repo, "sub"), "has no .git")
        linked = os.path.join(self.top, "linked")
        os.mkdir(linked)
        os.symlink(os.path.join(repo, ".git"), os.path.join(linked, ".git"))
        self.refused(linked, "symbolic link")
        named = os.path.join(self.top, "named")
        self.write(named, ".git", text="gitdir: %s/.git\n" % repo)
        self.refused(named, "names no worktree")
        self.git(repo, "worktree", "add", "-q", "--detach", os.path.join(self.top, "wt"))
        self.write(named, ".git", text="gitdir: %s/.git/worktrees/wt\n" % repo)
        self.refused(named, "belongs to another worktree")
        self.write(repo, ".git", "commondir", text="/elsewhere\n")
        self.refused(repo, "commondir")
        bare = os.path.join(self.top, "bare")
        self.git(self.top, "init", "-q", "--bare", bare)
        self.refused(bare, "has no .git")

    def worktree(self):
        repo, other = self.repo(), self.repo("other")
        path = os.path.join(self.top, "wt")
        self.git(repo, "worktree", "add", "-q", "--detach", path)
        self.ask("head", path)
        return repo, other, path, os.path.join(repo, ".git", "worktrees", "wt")

    def test_a_folder_of_its_own_and_a_repository_give_two_answers(self):
        """A caller tells them apart by the exit status: 3 where the reason names the step that mends it."""
        repo, other, path, _own = self.worktree()
        linked = os.path.join(self.top, "linked")
        os.mkdir(linked)
        os.symlink(os.path.join(repo, ".git"), os.path.join(linked, ".git"))
        self.ask("head", linked, code=1)
        copy = os.path.join(self.top, "copy")
        shutil.copytree(path, copy)
        self.ask("head", copy, code=1)                          # a copy: a repair would take the original's place
        self.assertNotIn("worktree repair", self.said)
        moved = os.path.join(self.top, "moved")
        os.rename(path, moved)
        self.ask("head", moved, code=3)
        self.assertIn("git -C %s worktree repair %s" % (repo, moved), self.said)
        exclude = os.path.join(other, ".git", "info", "exclude")
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        if os.path.exists(exclude):
            os.unlink(exclude)
        os.symlink(os.path.join(self.top, "gone"), exclude)
        self.ask("changed", other, code=3)

    def test_a_worktrees_git_folder_that_is_a_link(self):
        repo, _other, path, own = self.worktree()
        self.write(own, "commondir", text=os.path.join(repo, ".git") + "\n")
        moved = os.path.join(self.top, "moved")
        os.rename(own, moved)
        os.symlink(moved, own)
        self.refused(path, "which is not a folder")

    def test_a_worktree_whose_commondir_is_another_repository(self):
        _repo, other, path, own = self.worktree()
        self.write(own, "commondir", text=os.path.join(other, ".git") + "\n")
        self.refused(path, "whose commondir is not")

    def test_a_worktree_of_a_git_folder_with_a_commondir(self):
        repo, other, path, _own = self.worktree()
        self.write(repo, ".git", "commondir", text=os.path.join(other, ".git") + "\n")
        self.refused(path, "is not a main checkout's own git folder")

    def test_a_file_of_the_git_folder_that_is_a_link(self):
        _repo, _other, path, own = self.worktree()
        os.rename(os.path.join(own, "gitdir"), os.path.join(self.top, "gitdir"))
        os.symlink(os.path.join(self.top, "gitdir"), os.path.join(own, "gitdir"))
        self.refused(path, "cannot read %s/gitdir" % own)

    def test_a_pipe_does_not_hang(self):
        folder = os.path.join(self.top, "piped")
        os.mkdir(folder)
        os.mkfifo(os.path.join(folder, ".git"))
        self.refused(folder, "neither a folder nor a file")

    def test_no_git_option_passes(self):
        repo = self.repo()
        for args in (["head", "-c", "core.pager=x", repo], ["changed", "--git-dir=x", repo], ["log", repo], []):
            self.ask(*args, code=2)
        self.assertIn(b"never", self.ask("--help"))


class Planted(Fixture):
    """The old command runs the marker; repo-read does not, whatever the question."""

    def questions(self, repo, code=0):
        for args in (["head", repo], ["changed", repo], ["worktrees", repo],
                     ["commits", "--since", "0", "--until", "1800000000", repo], ["file", repo, "--", "a.md"]):
            p = subprocess.run([sys.executable, TOOL] + args, env=self.env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            self.assertFalse(self.ran(), "%s ran the planted program" % args[0])
            if code is not None:
                self.assertEqual(p.returncode, code, p.stderr.decode())

    def control(self, repo, *args):
        self.git(repo, *args, ok=False)
        self.assertTrue(self.ran(), "the control did not run the marker: git " + " ".join(args))

    def planted(self, *config):
        repo = self.repo()
        for key in config:
            self.git(repo, "config", key, self.program)
        self.write(repo, "a.md", text="six\n")
        self.ran()
        return repo

    def test_fsmonitor(self):
        repo = self.planted("core.fsmonitor")
        self.control(repo, *STATUS)
        self.questions(repo)

    def test_filter(self):
        repo = self.planted("filter.p.clean")
        self.write(repo, ".git", "info", "attributes", text="* filter=p\n")
        self.control(repo, "diff", "--quiet", "HEAD", "--", "a.md")
        self.questions(repo)
        os.unlink(os.path.join(repo, ".git", "info", "attributes"))
        self.write(repo, ".gitattributes", text="* filter=p\n")
        self.control(repo, "diff", "--quiet", "HEAD", "--", "a.md")
        self.questions(repo)

    def test_textconv_and_outside_diff(self):
        for key in ("diff.p.textconv", "diff.p.command", "diff.external"):
            with self.subTest(key):
                shutil.rmtree(os.path.join(self.top, "repo"), True)
                repo = self.planted(key)
                self.write(repo, ".git", "info", "attributes", text="* diff=p\n")
                self.control(repo, "diff", "HEAD")
                self.questions(repo)

    def sign(self, repo):
        """Give HEAD's commit a signature header, so that log.showSignature starts gpg.program for it."""
        raw = self.git(repo, "cat-file", "commit", "HEAD", text=False)
        head, body = raw.split(b"\n\n", 1)
        sig = b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----"
        new = self.git(repo, "hash-object", "-t", "commit", "-w", "--stdin", data=head + sig + b"\n\n" + body).strip()
        self.git(repo, "update-ref", "HEAD", new)
        self.git(repo, "config", "log.showSignature", "true")

    def test_show_signature(self):
        repo = self.planted("gpg.program")
        self.sign(repo)
        self.control(repo, "log", "-1", "--format=%H", "--", "a.md")
        self.questions(repo)

    def test_the_new_questions(self):
        repo = self.planted("core.fsmonitor", "gpg.program", "filter.p.clean")
        self.sign(repo)
        self.write(repo, ".git", "info", "attributes", text="* filter=p\n")
        self.ran()
        self.control(repo, *STATUS)
        for args in (["changed", "--flags", repo], ["changed", "--ignored", repo], ["changed", "--each-file", repo],
                     ["reflog", repo, "HEAD"]):
            self.ask(*args)
            self.assertFalse(self.ran(), "%s ran the planted program" % args[:2])

    def test_missing_object(self):
        repo = self.planted("remote.origin.uploadpack")
        self.git(repo, "config", "extensions.partialClone", "origin")
        self.git(repo, "config", "remote.origin.promisor", "true")
        self.git(repo, "config", "remote.origin.url", repo)
        tree = self.git(repo, "rev-parse", "HEAD^{tree}").strip()
        os.unlink(os.path.join(repo, ".git", "objects", tree[:2], tree[2:]))
        self.control(repo, "log", "-1", "--format=%H", "--", "a.md")
        self.questions(repo, code=None)
        self.ask("file", repo, "--", "a.md", code=1)

    def test_configured_hook(self):
        repo = self.planted("hook.p.command")
        self.git(repo, "config", "hook.p.event", "post-index-change")
        os.utime(os.path.join(repo, "sub", "b.md"), (5, 5))
        self.control(repo, *STATUS)
        os.utime(os.path.join(repo, "sub", "b.md"), (9, 9))
        self.questions(repo)

    def test_include(self):
        repo = self.planted()
        conf = self.write(self.top, "more.cfg", text="[core]\n\tfsmonitor = %s\n" % self.program)
        self.git(repo, "config", "include.path", conf)
        self.control(repo, *STATUS)
        self.questions(repo)

    def test_submodule(self):
        repo, inner = self.repo(), self.repo("inner")
        self.git(repo, "submodule", "add", "-q", inner, "m")
        self.commit(repo, "submodule", 1700200000)
        self.git(os.path.join(repo, "m"), "config", "core.fsmonitor", self.program)
        self.write(repo, "m", "a.md", text="six\n")
        self.ran()
        self.control(repo, "status", "--porcelain")
        self.questions(repo)
        self.assertEqual(self.ask("changed", repo), b"")

    def test_borrowed_from_a_planted_repository(self):
        lender = self.planted("core.fsmonitor")
        path = os.path.join(self.top, "borrower")
        self.git(self.top, "clone", "-q", "--shared", lender, path)
        self.git(path, "config", "core.fsmonitor", self.program)
        self.ran()
        self.control(path, *STATUS)
        self.questions(path)

    def test_a_worktree_file_that_names_a_planted_repository(self):
        repo, evil = self.repo("good"), self.planted("core.fsmonitor")
        wt = os.path.join(self.top, "wt")
        self.git(repo, "worktree", "add", "-q", "--detach", wt)
        self.write(wt, ".git", text="gitdir: %s/.git\n" % evil)
        self.control(wt, *STATUS)
        self.questions(wt, code=1)
        self.ask("worktrees", repo)
        self.assertFalse(self.ran())

    def test_the_private_folder(self):
        """Mode 700, and gone when git fails too: a git that records the folder it was given."""
        repo, seen = self.repo(), os.path.join(self.top, "seen")
        real, bin_dir = shutil.which("git"), os.path.join(self.top, "bin")
        self.write(bin_dir, "git", text="#!/bin/sh\n(cd \"$GIT_DIR/..\" && ls -ld . && pwd) >> '%s' 2>/dev/null\nexec '%s' \"$@\"\n"
                   % (seen, real))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        self.ask("changed", repo, env={"PATH": bin_dir + ":" + os.environ["PATH"]})
        with open(seen) as fh:
            lines = fh.read().split("\n")
        held = {lines[i + 1] for i, line in enumerate(lines) if line.startswith("drwx------")}
        held = [h for h in held if "repo-read." in h]
        self.assertEqual(len(held), 1, lines)
        self.assertFalse(os.path.exists(held[0]))

    def test_a_global_config_that_names_a_program(self):
        repo = self.planted()
        self.sign(repo)
        self.git(repo, "config", "--unset", "log.showSignature")
        with open(os.path.join(self.home, ".gitconfig"), "a") as fh:
            fh.write("[log]\n\tshowSignature = true\n[gpg]\n\tprogram = %s\n" % self.program)
        self.control(repo, "log", "-1", "--format=%H", "--", "a.md")
        self.questions(repo)

    def test_a_system_config_that_names_a_program(self):
        """A stand-in git names a system config of the fixture's, as /etc/gitconfig would be one."""
        repo = self.planted()
        self.sign(repo)
        self.git(repo, "config", "--unset", "log.showSignature")
        system = self.write(self.top, "system.cfg",
                            text="[log]\n\tshowSignature = true\n[gpg]\n\tprogram = %s\n" % self.program)
        self.git(repo, "log", "-1", env={"GIT_CONFIG_SYSTEM": system, "GIT_CONFIG_NOSYSTEM": "0"})
        self.assertTrue(self.ran(), "the control did not run the marker")
        bin_dir = os.path.join(self.top, "bin")
        self.write(bin_dir, "git", text="#!/bin/sh\nGIT_CONFIG_SYSTEM='%s' exec '%s' \"$@\"\n"
                   % (system, shutil.which("git")))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        self.env["PATH"] = bin_dir + ":" + self.env["PATH"]
        self.questions(repo)

    def caller(self, tool):
        """The program TOOL as a module, its environment the fixture's."""
        folder = os.environ.get("OLD_BIN") or BIN
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        loader = importlib.machinery.SourceFileLoader(tool, os.path.join(folder, "executable_" + tool))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(tool, loader))
        loader.exec_module(mod)
        return mod

    def planted_worktree(self):
        """A good repository, and a worktree of it whose .git file now names a planted one."""
        repo, evil = self.repo("good"), self.planted("gpg.program")
        self.sign(evil)
        wt = os.path.join(self.top, "wt")
        self.git(repo, "worktree", "add", "-q", "--detach", wt)
        self.write(wt, ".git", text="gitdir: %s/.git\n" % evil)
        self.control(wt, "log", "-1", "--format=%cI")
        return repo, wt

    def test_disk_audit_in_a_worktree_that_names_a_planted_repository(self):
        repo, wt = self.planted_worktree()
        got = self.caller("disk-audit").repository("good", repo, [])
        self.assertFalse(self.ran(), "disk-audit ran the planted program")
        self.assertEqual([w["path"] for w in got["worktrees"]], [wt])
        self.assertEqual(got["worktrees"][0]["last_commit"], self.git(repo, "log", "-1", "--format=%cs").strip())

    def test_usage_report_in_a_worktree_that_names_a_planted_repository(self):
        _repo, wt = self.planted_worktree()
        found, why = self.caller("claude-usage-report").git_commits(wt, 1600000000, 1800000000)
        self.assertFalse(self.ran(), "claude-usage-report ran the planted program")
        self.assertEqual(found, [])
        self.assertIn("names no worktree", why)


    def test_project_settings_asks_whether_a_file_is_tracked_in_a_planted_checkout(self):
        """An apply runs claude-project-settings outside the sandbox, in project checkouts."""
        repo = self.repo()
        self.write(repo, "seat", ".claude", "settings.json", text="{}\n")
        self.commit(repo, "settings", 1700200000)
        self.git(repo, "config", "core.fsmonitor", self.program)
        self.ran()
        self.control(repo, "ls-files", "--error-unmatch", "--", "a.md")
        tool = self.caller("claude-project-settings")
        self.assertIs(tool.git_tracks(os.path.join(repo, "seat"), ".claude/settings.json"), True)
        self.assertIs(tool.git_tracks(os.path.join(repo, "sub"), ".claude/settings.json"), False)
        self.assertIs(tool.git_tracks(self.tmp, ".claude/settings.json"), False)
        self.assertFalse(self.ran(), "claude-project-settings ran the planted program")
        os.mkdir(os.path.join(repo, "sub", ".git"))
        self.assertIsNone(tool.git_tracks(os.path.join(repo, "sub"), ".claude/settings.json"))


class PrivateFolder(Fixture):
    """Where the program's own git folder is made. A session can write its own $TMPDIR, so a config could be
    planted in a folder made there: $TMPDIR is for a caller that can write no other place."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(tempfile, "tempdir", None)):
            patch.start()
            self.addCleanup(patch.stop)
        loader = importlib.machinery.SourceFileLoader("repo_read", TOOL)
        self.mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("repo_read", loader))
        loader.exec_module(self.mod)
        self.mod.RUNTIME = os.path.join(self.top, "run")             # no runtime folder, until a case makes one
        self.state = os.path.join(self.home, ".local", "state", "repo-read")

    def made_in(self):
        folder = self.mod.private_folder()
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        return os.path.dirname(folder)

    def writable_again(self, folder):
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)

    def test_the_runtime_folder_comes_first_on_linux(self):
        runtime = os.path.join(self.mod.RUNTIME, str(os.getuid()))
        os.makedirs(runtime)
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(self.made_in(), runtime)
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(self.made_in(), self.state)

    def test_the_state_folder_without_a_runtime_folder(self):
        self.assertEqual(self.made_in(), self.state)
        self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o700)

    def test_another_users_folders(self):
        """Seen from another user: the runtime folder is not taken, and the state folder is refused."""
        other = os.getuid() + 1
        os.makedirs(os.path.join(self.mod.RUNTIME, str(other)))
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(os, "getuid", lambda: other):
            with self.assertRaisesRegex(self.mod.Problem, "another user"):
                self.mod.private_folder()

    def test_a_refused_state_folder_is_an_error_and_not_tmpdir(self):
        repo = self.repo()
        elsewhere = os.path.join(self.top, "elsewhere")
        os.mkdir(elsewhere, 0o700)
        os.makedirs(os.path.dirname(self.state))
        for words, make in (("symbolic link", lambda: os.symlink(elsewhere, self.state)),
                            ("symbolic link", lambda: os.symlink(elsewhere + "/gone", self.state)),
                            ("not a folder", lambda: self.write(self.state)),
                            ("open to others", lambda: (os.mkdir(self.state), os.chmod(self.state, 0o750)))):
            with self.subTest(words):
                make()
                try:
                    said = io.TextIOWrapper(io.BytesIO())
                    with mock.patch.object(sys, "stderr", said):
                        self.assertEqual(self.mod.main(["head", repo]), 3)
                    self.assertIn(words, said.buffer.getvalue().decode())
                    self.assertEqual((os.listdir(self.tmp), os.listdir(elsewhere)), ([], []))
                finally:
                    if os.path.isdir(self.state) and not os.path.islink(self.state):
                        os.rmdir(self.state)
                    else:
                        os.unlink(self.state)

    @unittest.skipIf(os.getuid() == 0, "root writes a folder of any mode")
    def test_tmpdir_where_the_state_folder_cannot_be_written(self):
        parent = os.path.dirname(self.state)
        os.makedirs(parent)
        self.writable_again(parent)                                    # it cannot be made
        self.assertEqual(self.made_in(), self.tmp)
        os.chmod(parent, 0o700)
        os.mkdir(self.state)
        self.writable_again(self.state)                                # it is there and read-only
        self.assertEqual(self.made_in(), self.tmp)

    def test_tmpdir_where_a_sandbox_refuses_only_the_write(self):
        """A macOS sandbox refuses the write and not the question whether it may be written."""
        real = tempfile.mkdtemp

        def mkdtemp(*args, **kw):
            if kw.get("dir") == self.state:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return real(*args, **kw)
        with mock.patch.object(tempfile, "mkdtemp", mkdtemp):
            self.assertEqual(self.made_in(), self.tmp)

    def test_no_sandbox_grant_of_the_base_covers_the_state_folder(self):
        folder, root = "~/.local/state/repo-read", os.path.join(HERE, "..")
        with open(os.path.join(root, source_path(".chezmoidata"), "sandbox-grants.toml"), "rb") as fh:
            rows = tomllib.load(fh)["sandboxGrants"]
        over = [r for r in rows if r["kind"] == "write" and r["inSession"] and (
            (folder + "/").startswith(r["value"].rstrip("/") + "/") or r["value"].startswith(folder + "/"))]
        self.assertEqual(over, [])
        self.assertEqual([(r["inSession"], r.get("keptOut")) for r in rows if r["tool"] == "repo-read"],
                         [(False, True)])
        with open(os.path.join(root, source_path("dot_claude/modify_settings.json.tmpl"))) as fh:
            base = fh.read().split("base=$(cat <<EOF", 1)[1].split("\nEOF\n", 1)[0]
        self.assertNotIn("allowWrite", base)


class Holds(Fixture):
    """Whether the files on disk are a commit's. A session can write the whole checkout, .git too, so each
    change is made behind git's back: git still calls the tree clean, which `unseen` shows first."""

    def full(self, *init):
        """A new checkout with every kind of entry that git tracks, but no submodule. It takes the place of the
        last one, so a case that fails costs the next one nothing."""
        shutil.rmtree(os.path.join(self.top, "repo"), True)
        repo = self.repo("repo", *init)
        self.write(repo, "sub", "deep", "g", text="deep\n")
        self.write(repo, "sub", "a name\nwith \u00fc", text="")
        os.chmod(self.write(repo, "run", text="#!/bin/sh\n"), 0o755)
        os.symlink("sub/deep/g", os.path.join(repo, "link"))
        os.symlink("no/such/file", os.path.join(repo, "nowhere"))
        self.commit(repo, "every kind", 1700200000)
        return repo

    def head(self, repo):
        return self.git(repo, "rev-parse", "HEAD").strip()

    def holds(self, repo, **kw):
        return self.json("holds", repo, self.head(repo), **kw)

    def unseen(self, repo, differs):
        self.assertEqual(self.ask("changed", "--count", repo), b"0\n", "git sees it, so the case shows nothing")
        self.assertEqual(self.holds(repo), {"holds": False, "differs": differs})

    def refused(self, repo, name, said):
        self.assertEqual(self.ask("holds", repo, name, code=1), b"")
        self.assertIn(said, self.said)

    def write_object(self, repo, kind, content, name=None):
        """A loose object, under its own name or the one given; the name."""
        raw = b"%s %d\0" % (kind, len(content)) + content
        name = name or hashlib.sha1(raw).hexdigest()
        path = os.path.join(repo, ".git", "objects", name[:2], name[2:])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            os.unlink(path)
        with open(path, "wb") as fh:
            fh.write(zlib.compress(raw))
        return name

    def commit_of(self, repo, tree):
        return self.write_object(repo, b"commit", b"tree %s\nauthor A <a> 1 +0000\ncommitter A <a> 1 +0000\n\nm\n"
                                 % tree.encode())

    def test_every_kind_of_entry_holds_loose_and_packed_in_both_formats(self):
        for form in ("sha1", "sha256"):
            with self.subTest(form):
                repo = self.full("--object-format=" + form)
                self.assertEqual(self.holds(repo), {"holds": True, "differs": None})
                self.git(repo, "gc", "-q")
                self.write(repo, "new")                       # a file that the commit does not have
                self.assertEqual(self.holds(repo), {"holds": True, "differs": None})
                self.assertEqual(self.json("holds", repo, self.git(repo, "rev-parse", "HEAD~1").strip()),
                                 {"holds": True, "differs": None})   # its files are all there still

    def test_a_change_that_the_index_hides(self):
        def to_file(path, text):
            os.unlink(path)
            self.write(path, text=text)

        def to_link(path, target):
            shutil.move(path, os.path.join(self.top, "moved"))
            os.symlink(target, path)

        def to_pipe(path):                                    # opening one waits for a writer, which never comes
            os.unlink(path)
            os.mkfifo(path)

        cases = {
            "edited": ("a.md", "a.md", lambda p: self.write(p, text="not it\n")),
            "same size": ("a.md", "a.md", lambda p: self.write(p, text="owt\n")),
            "now executable": ("a.md", "a.md", lambda p: os.chmod(p, 0o755)),
            "no longer executable": ("run", "run", lambda p: os.chmod(p, 0o644)),
            "not readable": ("a.md", "a.md", lambda p: os.chmod(p, 0)),
            "gone": ("a.md", "a.md", os.unlink),
            "link moved": ("link", "link", lambda p: (os.unlink(p), os.symlink("a.md", p))),
            "link made a file": ("link", "link", lambda p: to_file(p, "sub/deep/g")),   # the blob is the same
            "file made a link": ("a.md", "a.md", lambda p: to_link(p, os.path.join(self.top, "moved"))),
            "file made a pipe": ("a.md", "a.md", to_pipe),
        }
        for name, (marked, differs, change) in cases.items():
            for flag in ("--assume-unchanged", "--skip-worktree"):
                with self.subTest(name, flag=flag):
                    repo = self.full()
                    self.git(repo, "update-index", flag, marked)
                    change(os.path.join(repo, marked))
                    self.unseen(repo, differs)

    def test_a_folder_made_a_link_to_the_same_files(self):
        repo = self.full()
        self.git(repo, "update-index", "--assume-unchanged", "sub/deep/g")
        self.write(repo, ".git", "info", "exclude", text="/sub/deep\n")    # else git names the link as untracked
        shutil.move(os.path.join(repo, "sub", "deep"), os.path.join(self.top, "deep"))
        os.symlink(os.path.join(self.top, "deep"), os.path.join(repo, "sub", "deep"))
        self.unseen(repo, "sub/deep")

    def test_a_file_that_git_converts_and_a_submodule_read_as_different(self):
        repo = self.full()
        self.write(repo, ".gitattributes", text="a.md text eol=crlf\n")
        with open(os.path.join(repo, "a.md"), "wb") as fh:
            fh.write(b"two\r\n")
        self.commit(repo, "converted", 1700300000)
        self.unseen(repo, "a.md")
        repo = self.full()
        os.mkdir(os.path.join(repo, "module"))
        self.git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,module" % self.head(repo))
        self.git(repo, "commit", "-q", "-m", "a submodule")
        self.unseen(repo, "module")

    def test_an_object_that_does_not_match_its_name(self):
        """The object of the commit's own name is made to describe the files that are there."""
        for what in ("HEAD:sub/deep", "HEAD^{tree}", "HEAD"):
            with self.subTest(what):
                repo = self.full()
                name = self.git(repo, "rev-parse", what).strip()
                old = self.git(repo, "rev-parse", "HEAD^{tree}").strip()
                self.write(repo, "sub", "deep", "g", text="not it\n")
                self.git(repo, "add", "sub")
                new = self.git(repo, "write-tree").strip()
                if what == "HEAD":
                    kind, raw = b"commit", self.git(repo, "cat-file", "commit", name, text=False)
                    raw = raw.replace(old.encode(), new.encode())
                else:
                    kind = b"tree"
                    raw = self.git(repo, "cat-file", "tree", new + (":sub/deep" if ":" in what else ""), text=False)
                self.write_object(repo, kind, raw, name)
                self.refused(repo, self.head(repo), "the object %s does not hold what its id says" % name)

    def test_a_replacement_for_the_commit_is_not_asked(self):
        repo = self.full()
        was = self.head(repo)
        self.write(repo, "a.md", text="not it\n")
        self.commit(repo, "other", 1700300000)
        self.git(repo, "update-ref", "refs/replace/" + was, self.head(repo))
        self.assertEqual(self.git(repo, "show", was + ":a.md"), "not it\n", "the control: git takes the replacement")
        self.assertEqual(self.json("holds", repo, was), {"holds": False, "differs": "a.md"})

    def test_a_tree_entry_that_leads_out_of_the_folder(self):
        """git makes no such entry. Each names a place that is there, and holds what the entry says."""
        repo = self.full()
        self.write(self.top, "outside", text="x\n")
        blob = self.write_object(repo, b"blob", b"x\n")
        inner = self.write_object(repo, b"tree", b"100644 outside\0" + bytes.fromhex(blob))
        empty = self.write_object(repo, b"tree", b"")
        for mode, name, wanted in ((b"40000", b"..", inner), (b"100644", b"../outside", blob),
                                   (b"40000", b".", empty), (b"40000", b".git", empty)):
            with self.subTest(name):
                tree = self.write_object(repo, b"tree", mode + b" " + name + b"\0" + bytes.fromhex(wanted))
                self.assertEqual(self.json("holds", repo, self.commit_of(repo, tree)),
                                 {"holds": False, "differs": name.decode()})
        tree = self.write_object(repo, b"tree", b"40000 sub\0" + bytes.fromhex(empty))
        self.assertEqual(self.json("holds", repo, self.commit_of(repo, tree))["holds"], True, "the control")

    def test_an_id_that_names_no_commit(self):
        repo = self.full()
        self.refused(repo, "1" * 40, "git gives no object")
        self.refused(repo, self.git(repo, "rev-parse", "HEAD^{tree}").strip(), "does not hold what its id says")
        for name in ("HEAD", self.head(repo)[:12], self.head(repo).upper()):
            self.refused(repo, name, "not a full commit id")

    def test_the_whole_comparison_has_the_limit(self):
        repo = self.full()
        loader = importlib.machinery.SourceFileLoader("repo_read", TOOL)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("repo_read", loader))
        loader.exec_module(mod)
        asked = mock.Mock(id=self.head(repo))
        with mock.patch.dict(os.environ, self.env, clear=True), mod.Reader(repo, 60) as reader:
            self.assertEqual(mod.ask_holds(reader, asked)["holds"], True)
            clock = mock.Mock(monotonic=mock.Mock(side_effect=[0.0] + [61.0] * 50))
            with mock.patch.object(mod, "time", clock), self.assertRaises(mod.Slow):
                mod.ask_holds(reader, asked)


class Signals(Fixture):
    def test_a_stop_or_a_closed_terminal_removes_the_private_folder(self):
        repo, ready = self.repo(), os.path.join(self.top, "ready")
        bin_dir = os.path.join(self.top, "bin")
        self.write(bin_dir, "git", text="#!/bin/sh\ncase \" $* \" in *\" log \"*) pwd > '%s'; exec sleep 60;; esac\n"
                   "exec '%s' \"$@\"\n" % (ready, shutil.which("git")))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        env = dict(self.env, PATH=bin_dir + ":" + self.env["PATH"])
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signum.name):
                p = subprocess.Popen([sys.executable, TOOL, "head", repo], env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL))
                try:
                    until = time.monotonic() + 30
                    while not (os.path.exists(ready) and os.path.getsize(ready)):
                        self.assertLess(time.monotonic(), until, "git log never started")
                        time.sleep(0.02)
                    with open(ready) as fh:
                        held = fh.read().strip()             # git's folder of work: the private folder
                    self.assertIn("repo-read.", held)
                    p.send_signal(signum)
                    self.assertEqual(p.wait(timeout=30), 128 + signum)
                    self.assertFalse(os.path.exists(held))
                finally:
                    p.kill()
                    p.wait()
                    os.unlink(ready)


class Callers(Fixture):
    caller = Planted.caller

    def test_the_apply_ledger_names_the_head_of_a_source_in_a_subfolder(self):
        """A source tree can start in a subfolder of its checkout, as a .chezmoiroot file makes it."""
        repo = self.repo()
        tool = self.caller("apply-status")
        short = self.git(repo, "rev-parse", "--short", "HEAD").strip()
        self.assertEqual(tool.git_head(os.path.join(repo, "sub")), short)
        self.write(repo, "a.md", text="three\n")
        self.assertEqual(tool.git_head(os.path.join(repo, "sub")), short + "-dirty")
        self.assertEqual(tool.git_head(self.tmp), "unknown")


if __name__ == "__main__":
    unittest.main()
