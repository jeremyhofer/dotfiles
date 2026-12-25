#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""`fleet-repo update` runs each git where it can write only the checkout and its private folder.

Two groups. `Logic` uses a stand-in for `bwrap` / `sandbox-exec` (tests/contain_stand_in.py), which
contains nothing, and checks what the tool asks of it. It runs everywhere. `Real` uses the real tool and
shows that a link in the checkout's .git, made before the fetch or during it, does not make git write
outside, and that the same link does when the containment is taken away. Where the real tool cannot start,
as inside a sandbox, `Real` is SKIPPED and nothing about the containment is proven.

Run by hand, from a plain terminal: uv run --script tests/test-fleet-repo-contain.py"""
import importlib.util
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


U = _load("update_suite", os.path.join(HERE, "test-fleet-repo-update.py"))
S = _load("contain_stand_in", os.path.join(HERE, "contain_stand_in.py"))
WHY_NOT = S.real_fails()
NOT_PROVEN = "NOTHING IS PROVEN about the containment: %s cannot start here (%s)" % (S.TOOL, WHY_NOT)


class Logic(U.Fixture):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.top, "contain.log")
        self.env["CONTAIN_LOG"] = self.log

    def calls(self):
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def git_calls(self):
        return [c for c in self.calls() if os.path.basename(c["command"][0]) == "git"]

    @unittest.skipIf(sys.platform == "darwin", "the Linux arguments")
    def test_every_git_call_is_contained(self):
        self.repos("    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        self.push()
        self.push(branch="develop")
        self.assertEqual(self.update(how="noruntime").count("fast-forwarded"), 2)
        common = os.path.join(self.c, ".git")
        state = os.path.join(self.home, ".local", "state", "repo-read") + os.sep
        seen = set()
        for call in self.git_calls():
            self.assertEqual(call["argv"][:5], ["--ro-bind", "/", "/", "--dev", "/dev"])
            self.assertNotIn("--bind", call["argv"])
            for dest, held in call["binds"]:
                self.assertEqual(dest, held)
            dests = [d for d, _ in call["binds"]]
            hold = [d for d in dests if d.startswith(state)]
            self.assertEqual(len(hold), 1, dests)
            seen.add(tuple(d for d in dests if d not in hold))
        self.assertEqual(seen, {(self.c,), (w, common)})
        verbs = [c["command"] for c in self.git_calls()]
        for verb in ("fetch", "merge", "status", "config"):
            self.assertTrue(any(verb in v for v in verbs), "no contained git " + verb)

    def test_a_worktree_folder_swapped_for_a_link_is_not_made_writable(self):
        self.repos("    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        self.push()
        away = os.path.join(self.top, "outside")
        os.mkdir(away)
        out = self.update(how="noruntime,swap", env={"SWAP_TO": away}, rc=1)
        self.assertRegex(out, r"not updated: .*develop is not a worktree of")
        for call in self.calls() if os.path.exists(self.log) else []:
            self.assertNotIn(away, [d for d, _ in call["binds"]])

    def test_held_where_the_tool_is_missing(self):
        self.repos()
        self.push()
        before = self.head()
        out = self.update(how="notool")
        self.assertRegex(out, r"p: held: .*no-such-containment.*not (installed|found)")
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertEqual(self.head(), before)

    def test_held_where_the_tool_cannot_start(self):
        self.repos()
        self.push()
        before = self.head(), self.read_ref(self.c, "origin/main")
        self.script("path/" + S.TOOL, "echo '%s: no namespaces here' >&2\nexit 1\n" % S.TOOL)
        out = self.update()
        self.assertRegex(out, r"p: held: .*could not start.*no namespaces here.*Likely: a session's sandbox")
        # Both likely causes, neither claimed: sandbox-exec has no --bind-fd to lack.
        self.assertEqual("or a bwrap too old for --bind-fd" in out, S.TOOL == "bwrap", out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertEqual((self.head(), self.read_ref(self.c, "origin/main")), before)

    def test_ssh_makes_no_control_socket(self):
        url = self.ssh()
        self.repos()
        self.manifest(url % self.origin)
        tip = self.push()
        self.moved(tip, self.update())
        with open(os.path.join(self.top, "ssh.log")) as fh:
            self.assertIn("-o ControlMaster=no", fh.read())

    @unittest.skipIf(sys.platform == "darwin" or not os.path.isdir("/etc/ssh/ssh_config.d"), "no ssh_config.d")
    def test_ssh_reads_the_systems_config_files_from_copies_of_the_users_own(self):
        """In bwrap's user namespace root's files are nobody's, and ssh refuses an included one."""
        self.repos()
        self.push()
        self.update(how="noruntime")
        argv = self.git_calls()[0]["argv"]
        at = argv.index("/etc/ssh/ssh_config.d")
        self.assertEqual(argv[at - 2], "--ro-bind")
        self.assertTrue(argv[at - 1].startswith(self.home), argv[at - 1])

    def test_macos_profile(self):
        mod = U.load_tool()
        argv = mod.sandbox_exec_argv("sandbox-exec", ["/w/one", "/w/two"])
        profile = argv[argv.index("-p") + 1]
        self.assertIn("(deny file-write*)", profile)
        self.assertLess(profile.index("(deny file-write*)"), profile.index('(subpath (param "W0"))'))
        self.assertIn('(subpath (param "W1"))', profile)
        self.assertNotIn("/w/one", profile)
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "-D"], ["W0=/w/one", "W1=/w/two"])


@unittest.skipIf(WHY_NOT, NOT_PROVEN)
class Real(U.Fixture):
    def setUp(self):
        super().setUp()
        os.unlink(os.path.join(self.top, "path", S.TOOL))      # the real one
        self.outside = os.path.join(self.top, "outside")
        os.mkdir(self.outside)
        self.repos()
        self.tip = self.push()

    def victim(self, link):
        """(path of the link in .git, the file outside that a write through it changes, what to link to)."""
        if link == "reflog":
            file = self.write(os.path.join(self.outside, "rc"), "kept\n")
            return os.path.join(self.c, ".git", "logs", "refs", "heads", "main"), file, file
        heads = os.path.join(self.outside, "heads")
        file = self.write(os.path.join(heads, "main"), self.head() + "\n")
        return os.path.join(self.c, ".git", "refs", "remotes", "origin"), file, heads

    def plant(self, link, when):
        path, file, target = self.victim(link)
        command = "rm -rf '%s' && ln -s '%s' '%s'" % (path, target, path)
        if when == "before":
            self.assertEqual(os.system(command), 0)
        else:
            hook = self.script("during", "%s\nexec \"$@\"\n" % command)
            with open(self.globalconfig, "a") as fh:
                fh.write("[uploadpack]\n\tpackObjectsHook = %s\n" % hook)
        return file, self.read(file)

    def both(self, link, when):
        file, before = self.plant(link, when)
        keep = self.saved()
        p = self.tool(how="noruntime")
        self.assertNotIn("p: held", p.stdout, "the run was held, so it proves nothing")
        self.assertTrue(os.path.islink(self.victim_path(link)), "the link was not there for the run")
        self.assertEqual(self.read(file), before, "git wrote outside the checkout:\n" + p.stdout + p.stderr)
        # The same link, the containment taken away.
        self.restore(keep)
        self.write(file, before)
        p = self.tool(how="noruntime,uncontained")
        self.assertNotEqual(self.read(file), before, "the control wrote nothing outside:\n" + p.stdout + p.stderr)

    def victim_path(self, link):
        return os.path.join(self.c, ".git", *(("logs", "refs", "heads", "main") if link == "reflog"
                                              else ("refs", "remotes", "origin")))

    def test_an_update_works_contained(self):
        self.moved(self.tip, self.update())

    def test_reflog_link_made_before_the_fetch(self):
        self.both("reflog", "before")

    def test_reflog_link_made_during_the_fetch(self):
        self.both("reflog", "during")

    def test_ref_folder_link_made_before_the_fetch(self):
        self.both("refs", "before")

    def test_ref_folder_link_made_during_the_fetch(self):
        self.both("refs", "during")


if __name__ == "__main__":
    if WHY_NOT:
        sys.stderr.write(NOT_PROVEN + "\n")
    unittest.main()
