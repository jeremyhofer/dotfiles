#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""git-snapshot runs no program that a repository names, and still saves and restores the work.

Run: python3 tests/apply-suites.py run git-snapshot-safe
 or: uv run --script tests/test-git-snapshot-safe.py [-k <pattern>]

Each case is a fixture under $TMPDIR with a home of its own, removed afterwards. A planted program writes its
name into a log, so a case reads there what ran. GIT_SNAPSHOT_TOOL=<file> runs the cases against another
git-snapshot, an older shell one included, to see them fail there.
"""
import os
import pty
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = os.environ.get("GIT_SNAPSHOT_TOOL") or str(ROOT / source_path("private_dot_local/bin/executable_git-snapshot"))
GIT = shutil.which("git")


def command():
    with open(TOOL, "rb") as fh:
        return [sys.executable if b"python" in fh.readline() else "sh", TOOL]


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-git-snapshot-safe.")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.log = self.tmp / "home", self.tmp / "ran"
        (self.home / "tmp").mkdir(parents=True)
        (self.home / "ignore").write_text("*.global\n")
        (self.home / ".gitconfig").write_text(
            "[user]\n\tname = t\n\temail = t@example.invalid\n[core]\n\texcludesFile = %s\n" % (self.home / "ignore")
            + "[maintenance]\n\tauto = false\n")      # or it writes into a fixture while a case compares it
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "TMPDIR": str(self.home / "tmp"),
                    "XDG_STATE_HOME": str(self.home / "state"), "XDG_CONFIG_HOME": str(self.home / ".config"),
                    "GIT_CONFIG_NOSYSTEM": "1"}

    # -- fixtures --------------------------------------------------------------------------------

    def git(self, where, *args, codes=(0,)):
        p = subprocess.run([GIT, "-C", str(where)] + list(args), env=self.env, capture_output=True)
        self.assertIn(p.returncode, codes, "git %s: %s" % (args, p.stderr.decode(errors="replace")))
        return p.stdout.decode(errors="surrogateescape")

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)

    def repo(self, name="repo", commit=True):
        path = self.tmp / name
        path.mkdir()
        self.git(path, "init", "-q", "--initial-branch=main")
        if commit:
            for rel, data in (("a", "one\n"), ("d/b", "two\n"), ("gone", "three\n"), ("mv", "four\n"),
                              ("mode", "five\n"), ("bin", b"\0\1\2")):
                self.write(path / rel, data)
            self.git(path, "add", "-A")
            self.git(path, "commit", "-qm", "init")
        return path

    def program(self, name, then="exit 0", folder=None):
        path = (folder or self.tmp / "programs") / name
        self.write(path, "#!/bin/sh\necho '%s' >> '%s'\n%s\n" % (name, self.log, then))
        path.chmod(0o755)
        return str(path)

    def with_submodule(self):
        source = self.repo("source")
        sup = self.repo("super")
        self.git(sup, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "sub")
        self.git(sup, "commit", "-qm", "sub")
        return sup

    # -- the program -------------------------------------------------------------------------------

    def snapshot(self, where, *args, env=None, stdout=None, cwd=None):
        self.log.write_text("")
        return subprocess.run(command() + ["-C", str(where)] + list(args), env=dict(self.env, **(env or {})),
                              cwd=cwd or str(self.tmp), stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              stdout=stdout or subprocess.PIPE, timeout=120)

    def ran(self):
        return sorted(set(self.log.read_text().split()))

    def refs(self, repo):
        return self.git(repo, "for-each-ref", "--format=%(refname)", "refs/git-snapshot/").split()

    def archive(self, repo):
        found = sorted((self.home / "state/git-snapshot" / repo.name).glob("*/untracked.tar"))
        self.assertEqual(len(found), 1, found)
        return found[0]

    def said(self, result):
        return result.stderr.decode(errors="replace")

    def saved(self, result, repo):
        self.assertEqual(result.returncode, 0, self.said(result))
        refs = self.refs(repo)
        self.assertEqual(len(refs), 1, self.said(result))
        return refs[0]

    def refused(self, result, reason):
        self.assertEqual(result.returncode, 1, self.said(result))
        self.assertIn(reason, self.said(result))


class Planted(Case):
    """Each program is one that the old code ran. None may run, and the work is saved all the same."""

    def dirty(self, repo):
        self.write(repo / "a", "PRECIOUS\n")

    def clean_case(self, repo):
        self.dirty(repo)
        result = self.snapshot(repo, "--untracked")
        self.assertEqual(self.ran(), [])
        ref = self.saved(result, repo)
        self.assertEqual(self.git(repo, "cat-file", "blob", ref + ":a"), "PRECIOUS\n")

    def test_fsmonitor(self):
        repo = self.repo()
        self.git(repo, "config", "core.fsmonitor", self.program("fsmonitor"))
        self.clean_case(repo)

    def test_clean_filter_by_gitattributes(self):
        repo = self.repo()
        self.git(repo, "config", "filter.planted.clean", self.program("filter", "exec cat"))
        self.write(repo / ".gitattributes", "a filter=planted\n")
        self.clean_case(repo)

    def test_clean_filter_by_info_attributes(self):
        repo = self.repo()
        self.git(repo, "config", "filter.planted.clean", self.program("filter", "exec cat"))
        self.write(repo / ".git/info/attributes", "a filter=planted\n")
        self.clean_case(repo)

    def test_configured_hooks(self):
        repo = self.repo()
        for name, event in (("index", "post-index-change"), ("own-name", "reference-transaction")):
            self.git(repo, "config", "hook.%s.command" % name, self.program(name))
            self.git(repo, "config", "hook.%s.event" % name, event)
        self.clean_case(repo)

    def test_hooks_in_the_hooks_folder(self):
        repo = self.repo()
        for name in ("post-index-change", "reference-transaction"):
            self.program(name, folder=repo / ".git/hooks")
        self.clean_case(repo)

    def test_hooks_path(self):
        repo = self.repo()
        self.program("reference-transaction", folder=self.tmp / "hooks")
        self.git(repo, "config", "core.hooksPath", str(self.tmp / "hooks"))
        self.clean_case(repo)

    def test_pager_with_a_terminal(self):
        repo = self.repo()
        self.git(repo, "config", "pager.update-ref", self.program("pager", "exec cat"))
        self.dirty(repo)
        main, terminal = pty.openpty()

        def drain():
            try:
                while os.read(main, 4096):
                    pass
            except OSError:
                pass

        def end():
            # The reader ends before the close, or it could read the next file opened under this number.
            reader.join(10)
            if not reader.is_alive():
                os.close(main)

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        self.addCleanup(end)
        try:
            result = self.snapshot(repo, stdout=terminal)
        finally:
            os.close(terminal)
        self.assertEqual(self.ran(), [])
        self.saved(result, repo)

    def test_uploadpack_in_a_partial_clone(self):
        source = self.repo("source")
        self.git(source, "config", "uploadpack.allowFilter", "true")
        repo = self.tmp / "partial"
        self.git(self.tmp, "clone", "-q", "--no-checkout", "--filter=blob:none", "file://%s" % source, str(repo))
        self.git(repo, "read-tree", "HEAD")             # the index names blobs that are not here
        self.write(repo / "a", "ONE\n")
        self.git(repo, "config", "remote.origin.uploadpack", self.program("uploadpack", "exit 1"))
        result = self.snapshot(repo)
        self.assertEqual(self.ran(), [])
        self.refused(result, "git ")
        self.assertEqual(self.refs(repo), [])

    def test_core_worktree_names_another_folder(self):
        repo, other = self.repo(), self.tmp / "other"
        self.write(other / "a", "other\n")
        self.write(other / ".gitattributes", "a filter=planted\n")
        self.git(repo, "config", "filter.planted.clean", self.program("filter", "exec cat"))
        self.git(repo, "config", "core.worktree", str(other))
        self.dirty(repo)
        result = self.snapshot(repo, "--untracked")
        self.assertEqual(self.ran(), [])
        self.refused(result, "core.worktree")

    def test_folder_shaped_like_a_bare_repository(self):
        repo, bare, other = self.repo(), self.tmp / "shaped", self.tmp / "other"
        shutil.copytree(repo / ".git", bare)
        self.write(other / "a", "other\n")
        self.git(bare, "config", "--file", "config", "core.bare", "false")
        self.git(bare, "config", "--file", "config", "core.worktree", str(other))
        self.git(bare, "config", "--file", "config", "core.fsmonitor", self.program("fsmonitor"))
        self.write(bare / "below/x", "x\n")
        for where in (bare, bare / "below"):
            with self.subTest(where=where.name):
                result = self.snapshot(where, "--untracked", cwd=str(where))
                self.assertEqual(self.ran(), [])
                self.refused(result, "git folder with no checkout")

    def test_submodule_of_the_checkout(self):
        sup = self.with_submodule()
        self.git(sup / "sub", "config", "core.fsmonitor", self.program("fsmonitor"))
        self.git(sup / "sub", "config", "filter.planted.clean", self.program("filter", "exec cat"))
        self.write(sup / "sub/.gitattributes", "a filter=planted\n")
        self.write(sup / "sub/a", "ONE\n")     # of the same size, so git reads it through the filter to compare
        self.dirty(sup)
        result = self.snapshot(sup, "--untracked")
        self.assertEqual(self.ran(), [])
        self.saved(result, sup)

    def test_a_submodule_that_alone_is_dirty(self):
        # With no other change the look for changes reaches the submodule, where git would run its filter.
        sup = self.with_submodule()
        self.git(sup / "sub", "config", "filter.planted.clean", self.program("filter", "exec cat"))
        self.write(sup / "sub/.gitattributes", "a filter=planted\n")
        self.write(sup / "sub/a", "ONE\n")     # of the same size, so git reads it through the filter to compare
        result = self.snapshot(sup)
        self.assertEqual(self.ran(), [])
        self.assertEqual(result.returncode, 0, self.said(result))
        self.assertEqual(self.refs(sup), [])

    def test_inside_a_submodule(self):
        sup = self.with_submodule()
        self.git(sup / "sub", "config", "core.fsmonitor", self.program("fsmonitor"))
        self.write(sup / "sub/a", "dirty inside\n")
        result = self.snapshot(sup / "sub")
        self.assertEqual(self.ran(), [])
        self.refused(result, "names no worktree of a main checkout")


class OutOfTheRepository(Case):
    """A repository whose config or files send the ref write outside its git folder. It is refused, and
    nothing is saved first."""

    def dirty(self, name="repo", *init):
        repo = self.repo(name) if not init else self.repo_in(name, *init)
        self.write(repo / "a", "PRECIOUS\n")
        self.write(repo / "u", "untracked\n")
        return repo

    def repo_in(self, name, *init):
        """A repository with one commit, made with more options of `git init`."""
        path = self.tmp / name
        made = subprocess.run([GIT, "init", "-q", "--initial-branch=main", *init, str(path)], env=self.env,
                              capture_output=True)
        if made.returncode != 0:
            self.skipTest("this git has no %s" % " ".join(init))
        self.write(path / "a", "one\n")
        self.git(path, "add", "-A")
        self.git(path, "commit", "-qm", "init")
        return path

    def reftable(self, name="repo"):
        return self.dirty(name, "--ref-format=reftable")

    def files_in(self, folder):
        return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))

    def unwritten(self, repo, reason, where=None):
        objects = self.files_in(repo / ".git/objects")
        result = self.snapshot(where or repo, "--untracked")
        self.refused(result, reason)
        self.assertIn("nothing was saved", self.said(result))
        self.assertNotIn(" saved -> ", self.said(result))
        self.assertEqual(self.files_in(repo / ".git/objects"), objects)
        self.assertFalse((self.home / "state/git-snapshot").exists())

    # -- extensions.refStorage -----------------------------------------------------------------------

    def elsewhere(self, repo):
        """The value that keeps REPO's refs in another folder, whose snapshot refs are another repository's
        branches. Returns it, and that repository's branch folder."""
        victim = self.repo("victim")
        heads = victim / ".git/refs/heads"
        other = self.tmp / "elsewhere"
        self.write(other / "refs/heads/main", self.git(repo, "rev-parse", "HEAD"))
        (other / "refs/git-snapshot").symlink_to(heads)
        self.git(repo, "config", "core.repositoryformatversion", "1")
        return "files://%s" % other, heads

    def test_refs_kept_in_another_folder(self):
        repo = self.dirty()
        value, heads = self.elsewhere(repo)
        self.git(repo, "config", "extensions.refStorage", value)
        self.unwritten(repo, "extensions.refStorage")
        self.assertEqual(os.listdir(heads), ["main"])

    def test_ref_storage_in_an_included_file(self):
        repo = self.dirty()
        value, heads = self.elsewhere(repo)
        self.git(repo, "config", "--file", str(repo / ".git/extra"), "extensions.refStorage", value)
        self.git(repo, "config", "include.path", "extra")
        self.unwritten(repo, "extensions.refStorage")
        self.assertEqual(os.listdir(heads), ["main"])

    def test_ref_storage_in_a_worktrees_config(self):
        repo = self.repo()
        side = self.tmp / "side"
        self.git(repo, "worktree", "add", "-q", "-b", "side", str(side))
        self.write(side / "a", "PRECIOUS\n")
        self.git(repo, "config", "core.repositoryformatversion", "1")
        self.git(repo, "config", "extensions.worktreeConfig", "true")
        self.git(repo, "config", "--file", str(repo / ".git/worktrees/side/config.worktree"),
                 "extensions.refStorage", "files://%s" % (self.tmp / "nowhere"))
        self.unwritten(repo, "extensions.refStorage", where=side)

    def test_ref_storage_that_git_does_not_know(self):
        repo = self.dirty()
        self.git(repo, "config", "core.repositoryformatversion", "1")
        self.git(repo, "config", "--file", str(repo / ".git/config"), "extensions.refStorage", "bogus")
        self.unwritten(repo, "git ")

    def test_ref_storage_files_is_saved(self):
        repo = self.dirty()
        self.git(repo, "config", "core.repositoryformatversion", "1")
        self.git(repo, "config", "extensions.refStorage", "files")
        self.saved(self.snapshot(repo), repo)

    def test_ref_storage_set_after_the_first_look(self):
        repo = self.dirty()
        value, heads = self.elsewhere(repo)
        folder = self.tmp / "bin"
        self.write(folder / "git", "#!/bin/sh\nfor a in \"$@\"; do\n  [ \"$a\" = commit-tree ] && "
                   "'%s' config --file '%s' extensions.refStorage '%s'\ndone\nexec '%s' \"$@\"\n"
                   % (GIT, repo / ".git/config", value, GIT))
        (folder / "git").chmod(0o755)
        result = self.snapshot(repo, env={"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])})
        self.refused(result, "extensions.refStorage")
        self.assertIn("nothing was saved", self.said(result))
        self.assertEqual(os.listdir(heads), ["main"])

    # -- reftable/tables.list ------------------------------------------------------------------------

    def plant(self, listed, line):
        listed.write_text(line + "\n" + listed.read_text())

    def test_a_reftable_list_that_names_another_repositorys_table(self):
        repo, victim = self.reftable(), self.reftable("victim")
        tables = victim / ".git/reftable"
        theirs = tables / (tables / "tables.list").read_text().split()[0]
        before = self.files_in(tables)
        self.plant(repo / ".git/reftable/tables.list", os.path.relpath(theirs, repo / ".git/reftable"))
        self.unwritten(repo, "no bare file name")
        self.assertEqual(self.files_in(tables), before)

    def test_a_reftable_list_line_that_is_no_file_name(self):
        for number, line in enumerate(("", ".", "..", "below/table")):
            with self.subTest(line=line):
                repo = self.reftable("r%d" % number)
                self.plant(repo / ".git/reftable/tables.list", line)
                self.unwritten(repo, "no bare file name")

    def test_a_reftable_list_that_is_a_link(self):
        repo = self.reftable()
        listed, moved = repo / ".git/reftable/tables.list", self.tmp / "moved.list"
        listed.rename(moved)
        listed.symlink_to(moved)
        self.unwritten(repo, "tables.list is a symbolic link")

    def test_a_reftable_list_that_cannot_be_read(self):
        repo = self.reftable()
        listed = repo / ".git/reftable/tables.list"
        listed.chmod(0)
        self.unwritten(repo, "cannot read %s" % listed)

    def test_a_linked_worktrees_own_reftable_list(self):
        repo = self.reftable()
        side = self.tmp / "side"
        self.git(repo, "worktree", "add", "-q", "-b", "side", str(side))
        self.write(side / "a", "PRECIOUS\n")
        self.plant(repo / ".git/worktrees/side/reftable/tables.list", "../x")
        self.unwritten(repo, "no bare file name", where=side)

    def linked(self, repo):
        side = self.tmp / ("side-of-" + repo.name)
        self.git(repo, "worktree", "add", "-q", "-b", side.name, str(side))
        self.write(side / "a", "PRECIOUS\n")
        return side

    def test_a_linked_worktree_and_refs_kept_in_another_folder(self):
        repo = self.dirty()
        side = self.linked(repo)
        value, heads = self.elsewhere(repo)
        self.git(repo, "config", "extensions.refStorage", value)
        before = sorted(os.listdir(heads))
        self.unwritten(repo, "extensions.refStorage", where=side)
        self.assertEqual(sorted(os.listdir(heads)), before)

    def test_a_linked_worktree_and_a_shared_list_that_names_another_repositorys_table(self):
        repo, victim = self.reftable(), self.reftable("victim")
        side = self.linked(repo)
        tables = victim / ".git/reftable"
        theirs = tables / (tables / "tables.list").read_text().split()[0]
        before = self.files_in(tables)
        self.plant(repo / ".git/reftable/tables.list", os.path.relpath(theirs, repo / ".git/reftable"))
        self.unwritten(repo, "no bare file name", where=side)
        self.assertEqual(self.files_in(tables), before)

    def test_a_reftable_repository_is_saved(self):
        repo = self.reftable()
        self.saved(self.snapshot(repo), repo)

    # -- HEAD and the ref that is written -------------------------------------------------------------

    def head_names(self, repo, target, folder=None):
        """Point HEAD at TARGET, a ref that does not exist. It still resolves, through a tag called HEAD."""
        self.git(repo, "update-ref", "refs/tags/HEAD", self.git(repo, "rev-parse", "refs/heads/main").strip())
        self.write((folder or repo / ".git") / "HEAD", "ref: %s\n" % target)

    def behind_the_log(self, folder):
        """Make FOLDER's logs/HEAD a link; the file behind it."""
        behind = self.tmp / "behind"
        behind.write_text("KEEP\n")
        (folder / "logs/HEAD").unlink(missing_ok=True)
        (folder / "logs/HEAD").symlink_to(behind)
        return behind

    def at_the_frozen_second(self, repo):
        """A save whose clock names the ref refs/git-snapshot/<FROZEN>. An older shell tool asks `date`."""
        if command()[0] == "sh":
            folder = self.tmp / "clock"
            self.write(folder / "date", "#!/bin/sh\necho %s\n" % Archive.FROZEN)
            (folder / "date").chmod(0o755)
            return self.snapshot(repo, env={"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])})
        return subprocess.run([sys.executable, "-c", DRIVER, TOOL, "", "-C", str(repo)], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=120)

    def test_head_names_the_ref_that_is_written_and_its_log_is_a_link(self):
        repo = self.dirty()
        self.head_names(repo, "refs/git-snapshot/" + Archive.FROZEN)
        behind = self.behind_the_log(repo / ".git")
        result = self.at_the_frozen_second(repo)
        self.assertEqual(behind.read_text(), "KEEP\n")
        self.refused(result, "nothing was saved")

    def test_head_names_a_snapshot_ref(self):
        repo = self.dirty()
        self.head_names(repo, "refs/git-snapshot/" + Archive.FROZEN)
        self.unwritten(repo, "names refs/git-snapshot/")

    def test_head_leads_to_a_snapshot_ref(self):
        for number, last in enumerate(("refs/heads/main", "refs/heads/unborn")):
            with self.subTest(last=last):
                repo = self.dirty("r%d" % number)
                self.head_names(repo, "refs/heads/chain")
                self.write(repo / ".git/refs/heads/chain", "ref: refs/git-snapshot/x\n")
                self.write(repo / ".git/refs/git-snapshot/x", "ref: %s\n" % last)
                self.unwritten(repo, "names refs/git-snapshot/x")

    def test_a_reftable_head_names_a_snapshot_ref(self):
        repo = self.reftable()
        self.git(repo, "symbolic-ref", "HEAD", "refs/git-snapshot/x")
        self.unwritten(repo, "names refs/git-snapshot/x")

    def test_a_linked_worktrees_head_names_a_snapshot_ref(self):
        repo = self.repo()
        side = self.tmp / "side"
        self.git(repo, "worktree", "add", "-q", "-b", "side", str(side))
        self.write(side / "a", "PRECIOUS\n")
        own = repo / ".git/worktrees/side"
        self.head_names(repo, "refs/git-snapshot/x", own)
        self.unwritten(repo, "names refs/git-snapshot/x", where=side)
        self.write(own / "HEAD", "ref: refs/worktree/chain\n")        # a ref that the worktree has alone
        self.write(own / "refs/worktree/chain", "ref: refs/git-snapshot/y\n")
        self.unwritten(repo, "names refs/git-snapshot/y", where=side)

    def test_the_head_log_is_a_link(self):
        repo = self.dirty()
        behind = self.behind_the_log(repo / ".git")
        self.unwritten(repo, "logs/HEAD is a symbolic link")
        self.assertEqual(behind.read_text(), "KEEP\n")

    def test_a_linked_worktrees_head_log_is_a_link(self):
        repo = self.repo()
        side = self.tmp / "side"
        self.git(repo, "worktree", "add", "-q", "-b", "side", str(side))
        self.write(side / "a", "PRECIOUS\n")
        behind = self.behind_the_log(repo / ".git/worktrees/side")
        self.unwritten(repo, "logs/HEAD is a symbolic link", where=side)
        self.assertEqual(behind.read_text(), "KEEP\n")

    def test_head_changed_after_the_first_look(self):
        repo = self.dirty()
        folder = self.tmp / "bin"
        self.write(folder / "git", "#!/bin/sh\nfor a in \"$@\"; do\n  [ \"$a\" = commit-tree ] && "
                   "echo 'ref: refs/git-snapshot/x' > '%s'\ndone\nexec '%s' \"$@\"\n" % (repo / ".git/HEAD", GIT))
        (folder / "git").chmod(0o755)
        result = self.snapshot(repo, env={"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])})
        self.refused(result, "names refs/git-snapshot/x")
        self.assertEqual(self.refs(repo), [])

    # -- what git would write beside the ref ------------------------------------------------------------

    def test_no_log_is_written(self):
        repo = self.dirty()
        self.git(repo, "config", "core.logAllRefUpdates", "always")
        before = (repo / ".git/logs/HEAD").read_bytes()
        ref = self.saved(self.snapshot(repo), repo)
        self.assertFalse((repo / ".git/logs" / ref).exists())
        self.assertEqual((repo / ".git/logs/HEAD").read_bytes(), before)

    def test_a_symbolic_ref_at_the_name_is_not_written_through(self):
        repo = self.dirty()
        taken = repo / ".git/refs/git-snapshot" / Archive.FROZEN
        self.write(taken, "ref: refs/heads/planted\n")
        result = subprocess.run([sys.executable, "-c", DRIVER, TOOL, "", "-C", str(repo)], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, self.said(result))
        self.assertFalse((repo / ".git/refs/heads/planted").exists())
        self.assertEqual(taken.read_text(), "ref: refs/heads/planted\n")
        self.assertIn("saved -> refs/git-snapshot/%s-1 " % Archive.FROZEN, self.said(result))

    # -- the hand-written ref ---------------------------------------------------------------------------

    def shim(self, at_the_second_look):
        """A git that runs the shell text AT_THE_SECOND_LOOK after the commits are made and before the ref is
        written, past the second look at links. Returns the environment that puts it first."""
        folder, mark = self.tmp / "shim", self.tmp / "mark"
        self.write(folder / "git", "#!/bin/sh\nfor a in \"$@\"; do\n  [ \"$a\" = commit-tree ] && : > '%s'\n"
                   "  if [ \"$a\" = --show-ref-format ] && [ -e '%s' ]; then\n    rm '%s'\n    %s\n  fi\n"
                   "done\nexec '%s' \"$@\"\n" % (mark, mark, mark, at_the_second_look, GIT))
        (folder / "git").chmod(0o755)
        return {"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])}

    def frozen_in(self, where, env=None):
        return subprocess.run([sys.executable, "-c", DRIVER, TOOL, "", "-C", str(where)],
                              env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=120)

    def id_of(self, repo, ref):
        return self.git(repo, "rev-parse", ref).strip()

    def test_a_lock_that_exists(self):
        repo = self.dirty()
        lock = repo / ".git/refs/git-snapshot" / (Archive.FROZEN + ".lock")
        self.write(lock, "held\n")
        result = self.frozen_in(repo)
        self.refused(result, "NOT saved")
        self.assertEqual(lock.read_text(), "held\n")
        self.assertEqual(self.refs(repo), [])

    def test_a_ref_made_after_the_name_was_picked_is_not_overwritten(self):
        ref = "refs/git-snapshot/" + Archive.FROZEN
        for packed in (False, True):
            with self.subTest(packed=packed):
                repo = self.dirty("packed" if packed else "loose")
                then = "'%s' -C '%s' update-ref %s HEAD" % (GIT, repo, ref)
                if packed:
                    then += " && '%s' -C '%s' pack-refs --all" % (GIT, repo)
                result = self.frozen_in(repo, self.shim(then))
                self.assertEqual(result.returncode, 0, self.said(result))
                self.assertEqual(self.id_of(repo, ref), self.id_of(repo, "HEAD"))
                self.assertIn("saved -> %s-1 " % ref, self.said(result))
                self.assertEqual(list(repo.glob(".git/refs/git-snapshot/*.lock")), [])

    def test_a_reftable_ref_made_after_the_name_was_picked_is_not_overwritten(self):
        ref = "refs/git-snapshot/" + Archive.FROZEN
        repo = self.reftable()
        result = self.frozen_in(repo, self.shim("'%s' -C '%s' update-ref %s HEAD" % (GIT, repo, ref)))
        self.refused(result, "update-ref failed")
        self.assertEqual(self.id_of(repo, ref), self.id_of(repo, "HEAD"))

    def test_a_linked_worktree_writes_the_common_folder(self):
        repo = self.repo()
        side = self.tmp / "side"
        self.git(repo, "worktree", "add", "-q", "-b", "side", str(side))
        self.write(side / "a", "PRECIOUS\n")
        ref = "refs/git-snapshot/" + Archive.FROZEN
        self.git(repo, "update-ref", ref, "HEAD")
        result = self.frozen_in(side)
        self.assertEqual(result.returncode, 0, self.said(result))
        self.assertEqual(self.id_of(repo, ref), self.id_of(repo, "HEAD"))
        self.assertTrue((repo / ".git" / (ref + "-1")).is_file())
        self.assertEqual(self.git(repo, "cat-file", "blob", ref + "-1:a"), "PRECIOUS\n")

    def test_the_git_folder_replaced_after_the_first_look(self):
        repo = self.dirty()
        dot, moved = repo / ".git", self.tmp / "moved.git"
        result = self.snapshot(repo, env=self.shim("mv '%s' '%s' && cp -R '%s' '%s'" % (dot, moved, moved, dot)))
        self.refused(result, "was replaced during the save")
        self.assertEqual(self.refs(repo), [])

    def test_a_ref_that_git_does_not_read_back(self):
        repo = self.dirty()
        written = repo / ".git/refs/git-snapshot" / Archive.FROZEN
        folder = self.tmp / "shim"
        self.write(folder / "git", "#!/bin/sh\n[ -f '%s' ] && echo junk > '%s'\nexec '%s' \"$@\"\n"
                   % (written, written, GIT))
        (folder / "git").chmod(0o755)
        result = self.frozen_in(repo, {"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])})
        self.refused(result, "NOT saved")
        self.assertNotIn("tracked changes saved", self.said(result))

    def test_a_snapshot_survives_a_gc(self):
        repo = self.dirty()
        ref = self.saved(self.snapshot(repo), repo)
        sha = self.id_of(repo, ref)
        self.git(repo, "reflog", "expire", "--expire=now", "--all")
        self.git(repo, "gc", "-q", "--prune=now")
        self.assertEqual(self.id_of(repo, ref + "^{commit}"), sha)
        self.assertEqual(self.git(repo, "cat-file", "blob", ref + ":a"), "PRECIOUS\n")
        self.git(repo, "cat-file", "-e", ref + "^2^{tree}")

    def test_the_help_says_what_is_ignored(self):
        said = " ".join(self.snapshot(self.tmp, "--help").stdout.decode().split())
        for text in ("core.sharedRepository is ignored for the ref's file and folder and for the snapshot's objects",
                     "show <ref>:<path>", "--assume-unchanged", "a link at info/exclude or info/attributes",
                     "A staged version that differs from the file is not in it", "A GAP IS LEFT",
                     "as git stores them, before a filter", "`eol`, `working-tree-encoding`, `ident`",
                     "the right line ends and encoding", "neither command gives it back exactly",
                     "Two things are not saved", "an edit inside a submodule", "`submodule.recurse` is on"):
            with self.subTest(text=text):
                self.assertIn(text, said)
        for text in ("as they were on disk", "One change is lost"):
            with self.subTest(gone=text):
                self.assertNotIn(text, said)

    def test_the_ref_is_on_the_disk_before_it_counts_as_saved(self):
        repo = self.dirty()
        log = self.tmp / "synced"
        result = subprocess.run([sys.executable, "-c", SYNC_DRIVER, TOOL, str(log), "-C", str(repo)], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, self.said(result))
        ref = repo / ".git" / self.saved(result, repo)
        seen = log.read_text().split()
        renamed = seen.index("rename")
        self.assertIn(str(ref.stat().st_ino), seen[:renamed])
        # refs/ too, since the folder below it is new.
        for folder in (ref.parent, ref.parent.parent):
            self.assertIn(str(folder.stat().st_ino), seen[renamed:seen.index("said")])

    def test_hooks_in_a_reftable_repository(self):
        repo = self.reftable()
        self.git(repo, "config", "hook.own-name.command", self.program("own-name"))
        self.git(repo, "config", "hook.own-name.event", "reference-transaction")
        self.program("reference-transaction", folder=repo / ".git/hooks")
        result = self.snapshot(repo)
        self.assertEqual(self.ran(), [])
        self.saved(result, repo)

    # -- links that git writes through ---------------------------------------------------------------

    def test_a_link_in_the_object_folder(self):
        for number, name in enumerate(("objects", "objects/info", "objects/pack", "objects/<new blob's>")):
            with self.subTest(name=name):
                repo = self.dirty("r%d" % number)
                name = name.replace("<new blob's>", self.git(repo, "hash-object", "a")[:2])
                link, target = repo / ".git" / name, self.tmp / ("objects%d" % number)
                if link.exists():
                    link.rename(target)
                else:
                    target.mkdir()
                link.symlink_to(target)
                before = self.files_in(target)
                self.unwritten(repo, "%s is a symbolic link" % link)
                self.assertEqual(self.files_in(target), before)

    def test_a_link_made_after_the_last_look_is_not_followed(self):
        # The program writes the ref's file itself, and opens each folder on the way in the one before it.
        for number, name in enumerate(("refs", "refs/git-snapshot")):
            with self.subTest(name=name):
                repo = self.dirty("r%d" % number)
                link, target = repo / ".git" / name, self.tmp / ("late%d" % number)
                if not link.exists():
                    target.mkdir()
                then = ("[ -e '{link}' ] && mv '{link}' '{target}'\n    ln -s '{target}' '{link}'"
                        .format(link=link, target=target))
                result = self.snapshot(repo, env=self.shim(then))
                self.assertTrue(link.is_symlink(), "the link was not planted")
                self.refused(result, "%s is not opened" % link)
                self.assertEqual([p for p in self.files_in(target) if "git-snapshot/" in p or p[:2] == "20"], [])


    def test_a_link_that_git_would_write_through(self):
        victim = self.repo("victim")
        heads = victim / ".git/refs/heads"
        names = ("refs", "packed-refs", "logs", "logs/refs", "reftable", "refs/git-snapshot",
                 "logs/refs/git-snapshot", "refs/git-snapshot/20270115T080000Z")
        for number, name in enumerate(names):
            with self.subTest(name=name):
                repo = self.dirty("r%d" % number)
                link, target = repo / ".git" / name, self.tmp / ("target%d" % number)
                if name == "refs/git-snapshot":
                    target = heads
                elif os.path.lexists(link):
                    link.rename(target)
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
                self.unwritten(repo, "%s is a symbolic link" % link)
        self.assertEqual(os.listdir(heads), ["main"])


class Refusals(Case):
    def test_a_variable_that_names_another_repository(self):
        repo, other = self.repo(), self.repo("other")
        self.write(repo / "a", "PRECIOUS\n")
        for where in (repo, self.home):
            with self.subTest(where=where.name):
                self.refused(self.snapshot(where, env={"GIT_DIR": str(other / ".git")}), "GIT_DIR")

    def test_variables_that_name_this_repository(self):
        repo = self.repo()
        self.write(repo / "a", "PRECIOUS\n")
        env = {"GIT_DIR": ".git", "GIT_INDEX_FILE": str(repo / ".git/index")}
        self.saved(self.snapshot(repo, env=env), repo)

    def fake_git(self, version):
        folder = self.tmp / "bin"
        self.write(folder / "git", "#!/bin/sh\nfor a in \"$@\"; do\n  [ \"$a\" = version ] && { echo 'git version "
                   "%s'; exit 0; }\ndone\nexec '%s' \"$@\"\n" % (version, GIT))
        (folder / "git").chmod(0o755)
        return {"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])}

    def test_git_2_54_writes_no_ref(self):
        repo = self.repo()
        self.write(repo / "a", "PRECIOUS\n")
        self.refused(self.snapshot(repo, env=self.fake_git("2.54.1")), "git 2.54")
        self.assertEqual(self.refs(repo), [])

    def test_the_versions_beside_it_write_one(self):
        for version in ("2.53.9", "2.55.0", "2.50.1 (Apple Git-155)"):
            with self.subTest(version=version):
                repo = self.repo("v" + version.split()[0])
                self.write(repo / "a", "PRECIOUS\n")
                self.saved(self.snapshot(repo, env=self.fake_git(version)), repo)


# The program as a module, with its clock held still. PLANT puts a link where the tar goes, after the program
# has made the time folder: the one way a link can get there.
DRIVER = """
import importlib.machinery, importlib.util, os, sys, time
sys.dont_write_bytecode = True
tool, plant = sys.argv[1], sys.argv[2]
time.time = lambda: 1800000000.0
made = os.mkdir
def mkdir(name, *args, **kwargs):
    made(name, *args, **kwargs)
    if plant and name == "20270115T080000Z":
        os.symlink(plant, os.path.join(name, "untracked.tar"), dir_fd=kwargs["dir_fd"])
os.mkdir = mkdir
loader = importlib.machinery.SourceFileLoader("git_snapshot", tool)
module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(module)
sys.exit(module.main(sys.argv[3:]))
"""


# The program as a module, which notes each file or folder that it syncs, its rename, and its word "saved".
SYNC_DRIVER = """
import importlib.machinery, importlib.util, os, sys
sys.dont_write_bytecode = True
tool, log = sys.argv[1], sys.argv[2]
def note(text):
    with open(log, "a") as fh:
        fh.write(text + "\\n")
sync, rename = os.fsync, os.rename
def fsync(fd):
    sync(fd)
    note(str(os.fstat(fd).st_ino))
def renames(*args, **kwargs):
    rename(*args, **kwargs)
    note("rename")
os.fsync, os.rename = fsync, renames
loader = importlib.machinery.SourceFileLoader("git_snapshot", tool)
module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(module)
say = module.say
module.say = lambda text: (note("said") if "saved ->" in text else None, say(text))
sys.exit(module.main(sys.argv[3:]))
"""


class Archive(Case):
    """The untracked copies lie where a session can write."""

    FROZEN = "20270115T080000Z"

    def setUp(self):
        super().setUp()
        self.work = self.repo()
        self.write(self.work / "u", "first\n")
        self.state = self.home / "state/git-snapshot"
        self.outside = self.tmp / "outside"
        self.outside.mkdir()

    def frozen(self, plant=""):
        return subprocess.run([sys.executable, "-c", DRIVER, TOOL, str(plant), "-C", str(self.work), "--untracked"],
                              env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)

    def nothing_outside(self, result, link):
        self.refused(result, str(link))
        self.assertNotIn("untracked files saved", self.said(result))
        self.assertEqual(os.listdir(self.outside), [])

    def test_a_link_in_place_of_a_folder(self):
        for number, below in enumerate(("", self.work.name)):
            with self.subTest(below=below or "git-snapshot"):
                self.env["XDG_STATE_HOME"] = str(self.tmp / ("state%d" % number))
                link = Path(self.env["XDG_STATE_HOME"]) / "git-snapshot" / below
                link.parent.mkdir(parents=True)
                link.symlink_to(self.outside)
                self.nothing_outside(self.snapshot(self.work, "--untracked"), link)

    def test_a_link_in_place_of_the_time_folder(self):
        link = self.state / self.work.name / self.FROZEN
        link.parent.mkdir(parents=True)
        link.symlink_to(self.outside)
        self.nothing_outside(self.frozen(), link)

    def test_a_link_in_place_of_the_tar(self):
        result = self.frozen(plant=self.outside / "written")
        self.nothing_outside(result, "untracked.tar")

    def test_the_folders_above_may_be_links(self):
        (self.home / "state").symlink_to(self.outside)
        result = self.snapshot(self.work, "--untracked")
        self.assertEqual(result.returncode, 0, self.said(result))
        self.archive(self.work)

    def test_two_saves_in_one_second(self):
        first = self.frozen()
        self.write(self.work / "u", "second\n")
        second = self.frozen()
        for result, name, content in ((first, self.FROZEN, b"first\n"), (second, "20270115T080001Z", b"second\n")):
            self.assertEqual(result.returncode, 0, self.said(result))
            path = self.state / self.work.name / name / "untracked.tar"
            self.assertIn("-> %s\n" % path, self.said(result))
            with tarfile.open(path) as tar:
                self.assertEqual(tar.extractfile("u").read(), content)

    def test_a_half_written_tar_is_not_reported_as_saved(self):
        self.write(self.work / "v", "unreadable\n")
        (self.work / "v").chmod(0)
        result = self.snapshot(self.work, "--untracked")
        self.refused(result, "is incomplete")
        self.assertNotIn("untracked files saved", self.said(result))

    def test_a_failure_after_the_ref_does_not_say_that_nothing_was_saved(self):
        self.write(self.work / "a", "PRECIOUS\n")
        (self.work / "u").chmod(0)
        result = self.snapshot(self.work, "--untracked")
        self.refused(result, "not everything was saved")
        self.assertNotIn("nothing was saved", self.said(result))
        self.assertEqual(len(self.refs(self.work)), 1)


class Restores(Case):
    """What a snapshot holds comes back after the work is thrown away."""

    def change(self, repo):
        self.write(repo / "a", "staged\n")
        self.git(repo, "add", "a")
        self.write(repo / "d/b", "unstaged\n")
        (repo / "gone").unlink()
        self.git(repo, "mv", "mv", "moved")
        (repo / "mode").chmod(0o755)
        self.write(repo / "bin", b"\0\xff\0")
        self.write(repo / "new", "intent to add\n")
        self.git(repo, "add", "-N", "new")
        self.write(repo / "u n", "untracked\n")
        self.write(repo / "d/-dash", "untracked\n")
        self.write(repo / "d/é\nline", "untracked\n")
        (repo / "link").symlink_to("a")

    def files(self, repo):
        found = {}
        for folder, dirs, names in os.walk(repo):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                path = Path(folder) / name
                if name == ".git":
                    continue
                found[str(path.relative_to(repo))] = ("link", os.readlink(path)) if path.is_symlink() else (
                    path.stat().st_mode & 0o111 != 0, path.read_bytes())
        return found

    def index(self, repo):
        return [e for e in self.git(repo, "ls-files", "-s", "-z").split("\0") if e and not e.endswith("\tnew")]

    def round_trip(self, repo, where=None, apply=("--index",)):
        self.change(repo)
        files, index = self.files(repo), self.index(repo)
        status = self.git(repo, "status", "--porcelain", "-z")
        result = self.snapshot(where or repo, "--untracked")
        ref = self.saved(result, repo)
        self.assertEqual(self.git(repo, "status", "--porcelain", "-z"), status, "the snapshot changed the checkout")
        archive = self.archive(repo)
        self.git(repo, "reset", "-q", "--hard")
        self.git(repo, "clean", "-qfd")
        self.git(repo, "stash", "apply", "-q", *apply, ref)
        with tarfile.open(archive) as tar:
            tar.extractall(repo, filter="tar")
        self.assertEqual(self.files(repo), files)
        if apply:
            self.assertEqual(self.index(repo), index)

    def test_everything_with_its_index(self):
        self.round_trip(self.repo())

    def test_stash_apply(self):
        self.round_trip(self.repo(), apply=())

    def test_from_a_subfolder(self):
        repo = self.repo()
        self.round_trip(repo, where=repo / "d")

    def test_linked_worktree(self):
        main = self.repo()
        self.git(main, "worktree", "add", "-q", "-b", "side", str(self.tmp / "side"))
        self.round_trip(self.tmp / "side")

    def test_split_index(self):
        repo = self.repo()
        self.git(repo, "config", "core.splitIndex", "true")
        self.git(repo, "update-index", "--split-index")
        self.assertTrue(list((repo / ".git").glob("sharedindex.*")))
        self.round_trip(repo)

    def test_one_file(self):
        repo = self.repo()
        self.change(repo)
        ref = self.saved(self.snapshot(repo), repo)
        self.git(repo, "checkout", "-q", "--", "d/b")
        self.git(repo, "checkout", "-q", ref, "--", "d/b")
        self.assertEqual((repo / "d/b").read_text(), "unstaged\n")

    def test_the_checkouts_filemode_counts(self):
        repo = self.repo()
        self.git(repo, "config", "core.filemode", "false")     # a filesystem that keeps no mode bits
        (repo / "mode").chmod(0o755)
        self.write(repo / "a", "PRECIOUS\n")
        ref = self.saved(self.snapshot(repo), repo)
        self.assertEqual(self.git(repo, "ls-tree", ref, "mode").split()[0], "100644")

    def test_the_author_is_the_program(self):
        repo = self.repo()
        (self.home / ".gitconfig").write_text("")
        self.write(repo / "a", "PRECIOUS\n")
        ref = self.saved(self.snapshot(repo), repo)
        self.assertEqual(self.git(repo, "log", "-1", "--format=%an %cn", ref), "git-snapshot git-snapshot\n")

    def test_without_a_commit(self):
        repo = self.repo(commit=False)
        self.write(repo / "staged", "s\n")
        self.git(repo, "add", "staged")
        self.write(repo / "u", "u\n")
        for args in ((), ("--untracked",)):
            with self.subTest(args=args):
                result = self.snapshot(repo, *args)
                self.refused(result, "NOT saved: no commit yet")
                self.assertNotIn(" saved -> ", self.said(result))
        self.git(repo, "rm", "-q", "--cached", "staged")
        (repo / "staged").unlink()
        result = self.snapshot(repo, "--untracked")
        self.assertEqual(result.returncode, 0, self.said(result))
        self.assertEqual(self.refs(repo), [])
        with tarfile.open(self.archive(repo)) as tar:
            self.assertEqual(tar.getnames(), ["u"])

    def unborn(self, name, branch, *init):
        """A repository with commits whose HEAD names BRANCH, which does not exist, and with an empty index."""
        repo = self.tmp / name
        made = subprocess.run([GIT, "init", "-q", "--initial-branch=main", *init, str(repo)], env=self.env,
                              capture_output=True)
        if made.returncode != 0:
            self.skipTest("this git has no %s" % " ".join(init))
        self.git(repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.git(repo, "branch", "feat/below")
        self.git(repo, "symbolic-ref", "HEAD", branch)
        return repo

    def test_a_branch_that_does_not_exist_yet(self):
        # refs/heads/feat is a folder, and refs/heads/main/below would lie in a file: neither is a ref.
        for init in ((), ("--ref-format=reftable",)):
            for number, branch in enumerate(("refs/heads/new", "refs/heads/feat", "refs/heads/main/below")):
                with self.subTest(init=init, branch=branch):
                    repo = self.unborn("r%d%d" % (len(init), number), branch, *init)
                    result = self.snapshot(repo, "--untracked")
                    self.assertEqual(result.returncode, 0, self.said(result))
                    self.write(repo / "staged", "s\n")
                    self.git(repo, "add", "staged")
                    self.refused(self.snapshot(repo), "NOT saved: no commit yet")

    def test_a_branch_that_cannot_be_read(self):
        def packed(repo):
            self.git(repo, "pack-refs", "--all")
            path = repo / ".git/packed-refs"
            path.write_text(path.read_text().replace(self.git(repo, "rev-parse", "HEAD").strip(), "junk"))

        def text(content):
            return lambda repo: self.write(repo / ".git/refs/heads/main", content)

        cases = {"junk": text("junk\n"), "empty": text(""), "zeros": text("0" * 40 + "\n"), "packed": packed,
                 "unreadable": lambda repo: (repo / ".git/refs/heads/main").chmod(0),
                 "folder": lambda repo: (repo / ".git/refs/heads").chmod(0)}
        for name, spoil in cases.items():
            with self.subTest(name=name):
                repo = self.repo(name)
                self.write(repo / "a", "PRECIOUS\n")
                self.write(repo / "u", "untracked\n")
                spoil(repo)
                try:
                    result = self.snapshot(repo, "--untracked")
                finally:
                    (repo / ".git/refs/heads").chmod(0o755)
                self.assertEqual(result.returncode, 1, self.said(result))
                self.assertIn("nothing was saved", self.said(result))
                self.assertNotIn(" saved -> ", self.said(result))

    def test_a_branch_that_is_there_while_git_gives_no_commit(self):
        folder = self.tmp / "bin"
        self.write(folder / "git", "#!/bin/sh\ncase \" $* \" in *' --verify -q HEAD ') exit 128;; esac\n"
                   "exec '%s' \"$@\"\n" % GIT)
        (folder / "git").chmod(0o755)
        env = {"PATH": "%s%s%s" % (folder, os.pathsep, self.env["PATH"])}
        for name, init in (("loose", ()), ("packed", ()), ("reftable", ("--ref-format=reftable",))):
            with self.subTest(name=name):
                repo = self.unborn(name, "refs/heads/main", *init)      # with nothing staged
                if name == "packed":
                    self.git(repo, "pack-refs", "--all")
                self.write(repo / "u", "untracked\n")
                result = self.snapshot(repo, "--untracked", env=env)
                self.refused(result, "NOT saved: refs/heads/main cannot be read")
                self.assertNotIn(" saved -> ", self.said(result))

    def test_a_tracked_folder_that_is_a_link_now(self):
        repo = self.repo()
        (repo / "d").rename(self.tmp / "moved")
        (repo / "d").symlink_to(self.tmp / "moved")
        self.refused(self.snapshot(repo), "d/b cannot be saved: the tracked folder d is a symbolic link now")

    def ignore_fixture(self, name="repo"):
        """Files that only the global ignore file, and only another ignore file, names."""
        repo = self.repo(name)
        self.write(self.tmp / "other-ignore", "*.other\n")
        for rel in ("x.global", "x.other", "x.kept"):
            self.write(repo / rel, "x\n")
        return repo

    def saves_all(self, repo, env=None):
        result = self.snapshot(repo, "--untracked", env=env)
        self.assertEqual(result.returncode, 0, self.said(result))
        with tarfile.open(self.archive(repo)) as tar:
            self.assertEqual(sorted(tar.getnames()), ["x.global", "x.kept", "x.other"])

    def test_an_ignore_file_of_the_repositorys_own(self):
        other = str(self.tmp / "other-ignore")

        def included(repo):
            self.git(repo, "config", "--file", str(repo / ".git/extra"), "core.excludesFile", other)
            self.git(repo, "config", "include.path", "extra")

        def of_the_worktree(repo):
            self.git(repo, "config", "extensions.worktreeConfig", "true")
            self.git(repo, "config", "--worktree", "core.excludesFile", other)

        cases = {"own": lambda repo: self.git(repo, "config", "core.excludesFile", other),
                 "empty": lambda repo: self.git(repo, "config", "core.excludesFile", ""),
                 "included": included, "worktree": of_the_worktree}
        for name, change in cases.items():
            with self.subTest(name=name):
                repo = self.ignore_fixture(name)
                change(repo)
                self.saves_all(repo)

    def test_an_ignore_file_that_the_environment_names(self):
        repo = self.ignore_fixture()
        self.saves_all(repo, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile",
                              "GIT_CONFIG_VALUE_0": str(self.tmp / "other-ignore")})

    def test_an_empty_ignore_file_setting_is_not_the_default(self):
        repo = self.ignore_fixture()
        self.write(self.home / ".config/git/ignore", "*.global\n")
        self.git(repo, "config", "--global", "core.excludesFile", "")
        self.saves_all(repo)

    def test_the_default_ignore_file_counts_where_nothing_is_set(self):
        repo = self.ignore_fixture()
        self.write(self.home / ".config/git/ignore", "*.global\n")
        self.git(repo, "config", "--global", "--unset", "core.excludesFile")
        result = self.snapshot(repo, "--untracked")
        self.assertEqual(result.returncode, 0, self.said(result))
        with tarfile.open(self.archive(repo)) as tar:
            self.assertEqual(sorted(tar.getnames()), ["x.kept", "x.other"])

    def test_the_bytes_come_back_where_a_filter_changes_them(self):
        repo = self.repo()
        with open(self.home / ".gitconfig", "a") as fh:
            fh.write('[filter "shift"]\n\tclean = tr a-y b-z\n\tsmudge = tr b-z a-y\n')
        self.write(repo / ".gitattributes", "a filter=shift\n")
        self.write(repo / "a", "precious\n")
        ref = self.saved(self.snapshot(repo), repo)
        self.assertEqual(self.git(repo, "show", ref + ":a"), "precious\n")

    def test_the_three_ignore_files(self):
        repo = self.repo()
        self.write(repo / ".gitignore", "*.tree\n")
        self.write(repo / ".git/info/exclude", "*.info\n")
        for name in ("x.tree", "x.info", "x.global", "x.kept"):
            self.write(repo / name, "x\n")
        result = self.snapshot(repo, "--untracked")
        self.assertEqual(result.returncode, 0, self.said(result))
        with tarfile.open(self.archive(repo)) as tar:
            self.assertEqual(sorted(tar.getnames()), [".gitignore", "x.kept"])

    def test_merge_conflict(self):
        repo = self.repo()
        self.git(repo, "checkout", "-qb", "side")
        self.write(repo / "a", "side\n")
        self.git(repo, "commit", "-qam", "side")
        self.git(repo, "checkout", "-q", "main")
        self.write(repo / "a", "main\n")
        self.git(repo, "commit", "-qam", "main")
        self.git(repo, "merge", "side", codes=(1,))
        self.write(repo / "a", "half resolved\n")
        ref = self.saved(self.snapshot(repo), repo)
        self.assertIn("plain commit", self.git(repo, "log", "-1", "--format=%s", ref))
        self.git(repo, "reset", "-q", "--hard")
        self.git(repo, "checkout", "-q", ref, "--", "a")
        self.assertEqual((repo / "a").read_text(), "half resolved\n")

    def test_moved_submodule_pointer(self):
        sup = self.with_submodule()
        self.write(sup / "sub/a", "next\n")
        self.git(sup / "sub", "commit", "-qam", "next")
        moved = self.git(sup / "sub", "rev-parse", "HEAD").strip()
        ref = self.saved(self.snapshot(sup), sup)
        self.assertEqual(self.git(sup, "rev-parse", ref + ":sub").strip(), moved)

    def test_a_clean_filter_saves_the_full_content(self):
        # As Git LFS is set up: the filter is in the user's own config, and the index holds its pointer.
        repo = self.repo()
        with open(self.home / ".gitconfig", "a") as fh:
            fh.write('[filter "large"]\n\tclean = %s\n' % self.program("large", "sed s/content/pointer/"))
        self.write(repo / ".gitattributes", "*.large filter=large\n")
        self.write(repo / "s.large", "staged content\n")
        self.write(repo / "u.large", "content\n")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "large")
        self.write(repo / "s.large", "new staged content\n")
        self.git(repo, "add", "s.large")
        self.write(repo / "u.large", "new unstaged content\n")
        self.assertEqual(self.git(repo, "cat-file", "blob", ":s.large"), "new staged pointer\n")
        result = self.snapshot(repo)
        self.assertEqual(self.ran(), [])
        ref = self.saved(result, repo)
        self.assertEqual(self.git(repo, "cat-file", "blob", ref + ":s.large"), "new staged content\n")
        self.assertEqual(self.git(repo, "cat-file", "blob", ref + ":u.large"), "new unstaged content\n")
        (self.home / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@example.invalid\n")
        self.git(repo, "reset", "-q", "--hard")
        self.git(repo, "stash", "apply", "-q", ref)
        self.assertEqual((repo / "s.large").read_text(), "new staged content\n")
        self.assertEqual((repo / "u.large").read_text(), "new unstaged content\n")


if __name__ == "__main__":
    unittest.main()
