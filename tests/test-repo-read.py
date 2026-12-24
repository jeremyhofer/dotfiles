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
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", "private_dot_local", "bin")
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

    def test_the_private_folder_is_not_in_a_sessions_tmpdir(self):
        """A session can write its own $TMPDIR, so a config could be planted in a folder made there."""
        loader = importlib.machinery.SourceFileLoader("repo_read", TOOL)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("repo_read", loader))
        loader.exec_module(mod)
        runtime = "/run/user/%d" % os.getuid()
        if sys.platform == "darwin":
            self.assertTrue(mod.private_parent().startswith("/var/folders/"))
        elif os.access(runtime, os.W_OK):
            self.assertEqual(mod.private_parent(), runtime)
        else:
            self.assertIsNone(mod.private_parent())

    def test_the_private_folder_on_macos(self):
        """CPython has no name for the user's temporary folder, so it is asked for by its number. The
        stand-in refuses a name that CPython does not know, as os.confstr does."""
        loader = importlib.machinery.SourceFileLoader("repo_read", TOOL)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("repo_read", loader))
        loader.exec_module(mod)
        mine = os.path.join(self.top, "user-temp") + "/"
        os.mkdir(mine)

        def confstr(name):
            if isinstance(name, str) and name not in os.confstr_names:
                raise ValueError("unrecognized configuration name")
            return mine if name == 65537 else None          # _CS_DARWIN_USER_TEMP_DIR
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(os, "confstr", confstr):
            self.assertEqual(mod.private_parent(), mine)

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
        self.assertIsNotNone(why)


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
