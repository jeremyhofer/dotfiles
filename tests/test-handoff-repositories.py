#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A handoff question asks git about the handoffs' own checkout only, and never runs what a planted
repository names. Each planted case first runs `git status` in the folder, the way an ordinary caller
would, and asserts that the marker RAN. FC_TOOL and QUEUE_TOOL name other copies of the two programs, to
see the cases fail: `git show f71231e7:private_dot_local/bin/executable_fleet-canonicals` (and the queue's)
into a scratch folder gives the two that called git themselves."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", source_path("private_dot_local"), "bin")
SEAT = "x-canonical"


class Planted(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="handoff-repos-test."))
        self.addCleanup(shutil.rmtree, self.top, True)
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        for key in [k for k in os.environ if k.startswith(("GIT_", "FLEET_"))]:
            del os.environ[key]
        self.state, self.repo = self.top + "/state", self.top + "/notes"
        self.handoffs = self.repo + "/docs/handoffs"
        os.environ.update(HOME=self.top, FLEET_STATE=self.state, FLEET_CANONICALS_STATE=self.state,
                          FLEET_CANONICALS_CONFIG=self.top + "/none", GIT_CONFIG_NOSYSTEM="1",
                          FLEET_HANDOFFS_DIR=self.handoffs, FLEET_HANDOFFS_SEARCH=self.repo + "/docs",
                          FLEET_HANDOFFS_REPO=self.repo)
        self.marker, self.program = self.top + "/marker", self.top + "/planted"
        self.write(self.program, "#!/bin/sh\necho ran >> '%s'\n" % self.marker)
        os.chmod(self.program, 0o755)
        for d in ("handoff-staging", "stub-handoffs"):
            os.makedirs(self.state + "/" + d)
        self.write(self.handoffs + "/old.md", "good\n")
        self.init(self.repo)
        self.fc = self.load("fc", os.environ.get("FC_TOOL") or BIN + "/executable_fleet-canonicals")
        self.q = self.load("queue_tool", os.environ.get("QUEUE_TOOL") or BIN + "/executable_fleet-canonicals-queue")
        self.fc.FLEET_STATE = self.state
        self.q.STATE = self.q.Path(self.state)

    def load(self, name, path):
        loader = importlib.machinery.SourceFileLoader(name, path)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
        sys.modules[name] = mod
        loader.exec_module(mod)
        return mod

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def git(self, where, *args):
        subprocess.run(["git", "-C", where, "-c", "user.name=a", "-c", "user.email=a@example.com"] + list(args),
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    def init(self, folder):
        subprocess.run(["git", "init", "-q", folder], check=True)
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "--allow-empty", "-m", "planted or not")

    def plant(self, folder, shape):
        """A repository around FOLDER/h.md whose config names the marker program."""
        self.write(folder + "/h.md", "h\n")
        self.init(folder)
        self.git(folder, "config", "core.fsmonitor", self.program)
        if shape == "file":
            os.rename(folder + "/.git", self.top + "/evil")
            self.write(folder + "/.git", "gitdir: %s/evil\n" % self.top)
            self.git(folder, "config", "core.worktree", folder)
        elif shape == "bare":
            self.git(folder, "config", "core.bare", "false")
            self.git(folder, "config", "core.worktree", folder)
            for name in os.listdir(folder + "/.git"):
                os.rename(folder + "/.git/" + name, folder + "/" + name)
            os.rmdir(folder + "/.git")
        self.write(folder + "/h.md", "i\n")
        if os.path.exists(self.marker):
            os.unlink(self.marker)
        subprocess.run(["git", "-C", folder, "status", "--porcelain"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        self.assertTrue(os.path.exists(self.marker), "the control did not run the marker")
        os.unlink(self.marker)

    def test_planted(self):
        for place in ("state/handoff-staging", "state/handoff-staging/in", "state/stub-handoffs",
                      "state/stub-handoffs/in", "notes/docs/handoffs", "notes/docs/handoffs/in", "notes/docs",
                      "elsewhere"):
            for shape in ("folder", "file", "bare"):
                with self.subTest(place=place, shape=shape):
                    shutil.rmtree(self.top + "/evil", True)
                    folder = "%s/%s" % (self.top, place)
                    kept = self.top + "/kept"
                    if os.path.isdir(folder):
                        shutil.copytree(folder, kept)
                    try:
                        self.plant(folder, shape)
                        why = self.fc.handoff_problem(folder + "/h.md")
                        for mod in (self.fc, self.q):
                            mod.added_epoch(folder + "/h.md")
                            mod.one_file_epoch(folder + "/h.md", SEAT)
                        self.assertFalse(os.path.exists(self.marker), "the planted program ran")
                        if place.startswith("state/"):
                            self.assertIsNone(why)
                        else:
                            self.assertIsNotNone(why)
                            if shape != "bare" and place != "elsewhere":
                                self.assertIn(folder + "/.git", why)
                    finally:
                        shutil.rmtree(folder)
                        if os.path.isdir(kept):
                            os.rename(kept, folder)

    def test_a_repository_below_folders_that_are_in_none(self):
        """With no handoffs checkout to ask, only the gate itself can refuse the file."""
        plain = self.top + "/plain"
        os.environ.update(FLEET_HANDOFFS_DIR=plain, FLEET_HANDOFFS_SEARCH=plain)
        del os.environ["FLEET_HANDOFFS_REPO"]
        self.plant(plain + "/in", "folder")
        why = self.fc.handoff_problem(plain + "/in/h.md")
        self.assertIsNotNone(why)
        self.assertIn(plain + "/in/.git lies between", why)
        self.assertIn("remove it if nobody needs it", why)
        self.assertFalse(os.path.exists(self.marker), "the planted program ran")

    def test_the_checkout_answers(self):
        path = self.handoffs + "/old.md"
        for key in (self.repo, ""):
            os.environ["FLEET_HANDOFFS_REPO"] = key
            self.assertIsNone(self.fc.handoff_problem(path))
            self.assertIsInstance(self.fc.added_epoch(path), int)
            self.assertEqual(self.fc.added_epoch(path), self.q.added_epoch(path))
            staged = self.state + "/handoff-staging/s.md"
            self.write(staged, "good\n")
            self.assertTrue(self.fc.in_placed_history_one(staged, path))
            self.write(staged, "other\n")
            self.assertFalse(self.fc.in_placed_history_one(staged, path))
        self.write(path, "changed\n")
        self.assertIn("has changed", self.fc.handoff_problem(path))
        self.write(self.handoffs + "/new.md", "n")
        self.assertIn("not committed", self.fc.handoff_problem(self.handoffs + "/new.md"))

    def test_place_refuses_a_repository_on_the_way(self):
        self.plant(self.handoffs, "folder")
        self.write(self.handoffs + "/.git/hooks/pre-commit", "#!/bin/sh\necho ran >> '%s'\n" % self.marker)
        os.chmod(self.handoffs + "/.git/hooks/pre-commit", 0o755)
        staged = "2026-01-02-0304-%s-park.md" % SEAT
        self.write(self.state + "/handoff-staging/" + staged, "h\n")
        os.environ["FLEET_PLACE_COMMIT"] = "true"
        self.fc.all_canonical_names = lambda: (0, SEAT)
        try:
            self.fc.cmd_place([])
        except SystemExit as e:
            self.assertNotEqual(e.code, 0)
        self.assertFalse(os.path.exists(self.marker), "the planted hook ran")
        self.assertFalse(os.path.exists("%s/%s.md" % (self.handoffs, SEAT)))

    def test_an_edited_handoff_is_placed_again(self):
        """Its placed copy is committed by a placement and unchanged since; one with changes is left alone."""
        staged = "2026-01-02-0304-%s-park.md" % SEAT
        copy, placed = self.state + "/handoff-staging/" + staged, self.handoffs + "/" + staged
        self.write(placed, "first\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "docs(handoffs): place " + staged)
        self.write(copy, "first\nand more\n")
        later = os.stat(placed).st_mtime + 100
        os.utime(copy, (later, later))
        os.environ.update(FLEET_PLACE_COMMIT="true", GIT_AUTHOR_NAME="a", GIT_COMMITTER_NAME="a",
                          GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_EMAIL="a@example.com")
        self.fc.all_canonical_names = lambda: (0, SEAT)

        def place():
            said = []
            self.fc.out = said.append
            return self.fc.cmd_place([]), "".join(said)

        def text(path):
            with open(path) as fh:
                return fh.read()
        self.write(placed, "a change by hand\n")
        code, said = place()
        self.assertEqual((code, text(placed)), (1, "a change by hand\n"), said)
        self.assertIn("uncommitted changes", said)
        self.write(placed, "first\n")
        code, said = place()
        self.assertEqual((code, text(placed)), (0, "first\nand more\n"), said)
        self.assertIn("re-placed", said)
        self.assertTrue(self.fc.file_facts(placed, "state")["unchanged"], "the new copy is not committed")

    def test_the_queue_dates_no_file_in_a_folder_that_only_a_pointer_names(self):
        now = 2000000000
        self.q.transcript_start = lambda _sid: 1000
        self.q.tool_calls_after = lambda _sid, _at: 0
        elsewhere = self.top + "/elsewhere"
        self.plant(elsewhere, "folder")

        def ask(target):
            self.q.handoff_set_at = lambda _name: (target, now)
            return self.q.handoff_since_start(SEAT, "sid")
        why = ask(elsewhere + "/h.md")
        self.assertIn(elsewhere, why)
        self.assertIn("no handoffs folder", why)
        self.assertFalse(os.path.exists(self.marker), "the planted program ran")
        self.write(self.state + "/handoff-staging/plain.md", "x\n")
        self.assertIn("dated by its name only", ask(self.state + "/handoff-staging/plain.md"))
        self.assertIsNone(ask(self.handoffs + "/old.md"))
        os.environ["FLEET_HANDOFFS_SEARCH"] = self.handoffs
        self.write(self.repo + "/other/doc.md", "x\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "a document in the same checkout")
        self.assertIn("no handoffs folder", ask(self.repo + "/other/doc.md"))
        self.assertIsNone(self.q.handoff_since_start(SEAT, "sid", self.repo + "/other"))

    def refusal(self, target):
        """What the queue says of a pointer at TARGET, which it must refuse as undated."""
        self.q.transcript_start = lambda _sid: 1000
        self.q.tool_calls_after = lambda _sid, _at: 0
        self.q.handoff_set_at = lambda _name: (target, 2000000000)
        why = self.q.handoff_since_start(SEAT, "sid")
        self.assertIn("cannot be dated", why)
        return why

    def test_the_queue_names_a_repository_on_the_way(self):
        folder = self.handoffs + "/in\x1b[31m\x07"
        self.plant(folder, "folder")
        why = self.refusal(folder + "/h.md")
        self.assertIn(self.handoffs + "/in[31m/.git lies between", why)
        self.assertIn("remove it if nobody needs it", why)
        self.assertTrue(why.isprintable(), "control characters reach the message: %r" % why)
        self.assertFalse(os.path.exists(self.marker), "the planted program ran")

    def test_the_queue_names_a_file_outside_the_checkout(self):
        split = self.top + "/split\x1b"
        self.write(split + "/h.md", "h\n")
        os.environ["FLEET_HANDOFFS_DIR"] = split
        why = self.refusal(split + "/h.md")
        self.assertIn("is outside the checkout " + self.repo, why)
        self.assertIn("`handoffs-repo`", why)
        self.assertIn("`handoffs-repo`", self.fc.handoff_problem(split + "/h.md"), "the launch gate, and so place")
        self.assertTrue(why.isprintable(), "control characters reach the message: %r" % why)


if __name__ == "__main__":
    unittest.main()
