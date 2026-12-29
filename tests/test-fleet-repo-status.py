#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""`fleet-repo`'s `status` call runs no program that the checkout's `core.fsmonitor` names.

The request queue's runner starts `fleet-repo update` outside a sandbox, in a checkout whose config a
sandboxed session may be able to write. The case first runs `git status` as the control and asserts that
the marker program RAN: a case whose control stays silent proves nothing. The marker only writes a file
inside the fixture. This holds the `status` call only, not the tool's other git calls."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True
TOOL = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", source_path("private_dot_local"), "bin",
                    "executable_fleet-repo")


class Status(unittest.TestCase):
    def test_the_status_call_runs_no_fsmonitor_program(self):
        top = os.path.realpath(tempfile.mkdtemp(prefix="fleet-repo-status-test."))
        self.addCleanup(shutil.rmtree, top, True)
        repo, marker, program = (os.path.join(top, n) for n in ("repo", "marker", "planted"))
        with open(program, "w") as fh:
            fh.write("#!/bin/sh\necho ran >> '%s'\nexit 0\n" % marker)
        os.chmod(program, 0o755)
        env = {"PATH": os.environ["PATH"], "HOME": top, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull}

        def git(*args):
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                            "commit.gpgsign=false"] + list(args), env=env, check=True, capture_output=True,
                           timeout=60)
        os.mkdir(repo)
        git("init", "-q", "-b", "main")
        with open(os.path.join(repo, "a"), "w") as fh:
            fh.write("one\n")
        git("add", "a")
        git("commit", "-q", "-m", "one")
        git("config", "core.fsmonitor", program)
        git("status")
        self.assertTrue(os.path.exists(marker), "the control did not run the marker")
        os.unlink(marker)
        with mock.patch.dict(os.environ, env, clear=True):
            loader = importlib.machinery.SourceFileLoader("fleet_repo", TOOL)
            tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_repo", loader))
            loader.exec_module(tool)
            self.assertEqual(tool.hold_reason(repo), "")
            self.assertFalse(os.path.exists(marker), "fleet-repo ran the planted program")
            # The status is still read: a change to a tracked file holds the tree.
            with open(os.path.join(repo, "a"), "w") as fh:
                fh.write("two\n")
            self.assertEqual(tool.hold_reason(repo),
                             "uncommitted changes to tracked files (a; a stopped update may have written them)")
            self.assertFalse(os.path.exists(marker), "fleet-repo ran the planted program")


if __name__ == "__main__":
    unittest.main()
