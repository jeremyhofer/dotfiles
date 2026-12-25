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
as inside a sandbox, `Real` is SKIPPED and nothing about the containment is proven. Where it cannot start
and SANDBOX_RUNTIME is unset, so no sandbox explains it, `Real` FAILS. The runner never caches this suite
(UNCACHED in the Nx plugin).

Run by hand, from a plain terminal: uv run --script tests/test-fleet-repo-contain.py"""
import importlib.util
import json
import os
import shutil
import subprocess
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
SANDBOXED = bool(os.environ.get("SANDBOX_RUNTIME"))     # Claude Code sets it in a sandboxed command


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
        self.assertRegex(out, r"not updated: .*develop was changed while update set up")
        for call in self.calls() if os.path.exists(self.log) else []:
            self.assertNotIn(away, [d for d, _ in call["binds"]])

    def test_held_where_the_tool_is_missing(self):
        self.repos()
        self.push()
        before = self.head()
        # No sandbox takes a tool away, so it is exit 1 in one too.
        for env in ({}, {"SANDBOX_RUNTIME": "1"}):
            out = self.update(how="notool", env=env, rc=1)
            self.assertRegex(out, r"p: held: .*no-such-containment.*not (installed|found)")
            self.assertEqual(len(out.strip().splitlines()), 1, out)
            self.assertEqual(self.head(), before)

    def test_held_where_the_tool_cannot_start(self):
        self.repos()
        self.push()
        before = self.head(), self.read_ref(self.c, "origin/main")
        self.script("path/" + S.TOOL, "echo '%s: no namespaces here' >&2\nexit 1\n" % S.TOOL)
        self.update(env={"SANDBOX_RUNTIME": "1"})     # expected there: exit 0
        out = self.update(rc=1)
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
        # The whole text: one more `allow` would open what no other case here can see.
        profile = ('(version 1)\n(allow default)\n(deny file-write*)\n'
                   '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper")'
                   ' (regex #"^/dev/(ttys[0-9]+|fd/[0-9]+)$")'
                   ' (subpath (param "W0")) (subpath (param "W1")))')
        self.assertEqual(argv, ["sandbox-exec", "-D", "W0=/w/one", "-D", "W1=/w/two", "-p", profile])

    def test_every_contained_command_has_a_plain_shell(self):
        """ssh, git, update's own writes and the helper alike."""
        self.repos()
        shutil.rmtree(os.path.join(self.c, ".git", "logs"))
        self.push()
        self.update(how="noruntime", env={"SHELL": "/nonexistent/zsh", "ZDOTDIR": self.home, "ENV": "/dev/null",
                                          "BASH_ENV": "/dev/null"})
        for call in self.calls():
            self.assertEqual((call["shell"], call["startup"]), ("/bin/sh", []), call["command"][:2])

    @unittest.skipIf(sys.platform == "darwin", "the Linux arguments")
    def test_updates_own_writes_are_contained(self):
        """The folder for reflogs and ORIG_HEAD, of the checkout and of a linked worktree."""
        w = self.with_worktree()
        common = os.path.join(self.c, ".git")
        for folder in (common, os.path.join(common, "worktrees", "develop")):
            shutil.rmtree(os.path.join(folder, "logs"))
        self.push(), self.push(branch="develop")
        self.update(how="noruntime")
        writes = [c for c in self.calls() if c["command"][-2:] in (["folders", "logs/refs"], ["folders", "logs"],
                                                                  ["file", "ORIG_HEAD"])]
        self.assertEqual(len(writes), 4, [c["command"][-2:] for c in self.calls()])
        state = os.path.join(self.home, ".local", "state", "repo-read") + os.sep
        for call in writes:
            self.assertEqual((call["command"][0], call["cwd"]), (sys.executable, "/"))
            self.assertIn([d for d, _ in call["binds"] if not d.startswith(state)], ([self.c], [w, common]))

    def helper_calls(self):
        return [c for c in self.calls() if any(os.path.basename(w) == "worktrees-subvolume"
                                               or w.endswith("executable_worktrees-subvolume") for w in c["command"])]

    @unittest.skipIf(sys.platform != "linux", "the helper starts on Linux only")
    def test_the_helper_is_contained(self):
        self.repos()
        self.push()
        self.update(how="noruntime")
        calls = self.helper_calls()
        self.assertEqual(len(calls), 1, self.calls())
        self.assertIn(self.c, [d for d, _ in calls[0]["binds"]])

    @unittest.skipIf(sys.platform != "linux", "the helper starts on Linux only")
    def test_the_helper_starts_outside_the_checkout_with_updates_own_python(self):
        """A `python3` on PATH that a version manager put there reads the config of the folder it starts in."""
        self.repos()
        self.push()
        seen = os.path.join(self.top, "shim.log")
        self.script("path/python3", "pwd >> '%s'\nexec '%s' \"$@\"\n" % (seen, sys.executable))
        self.update(how="noruntime", env={"PATH": self.env["PATH"] + os.pathsep + "."})
        self.assertFalse(os.path.exists(seen), "python3 was looked up on PATH: " +
                         (self.read(seen) if os.path.exists(seen) else ""))
        [call] = self.helper_calls()
        self.assertEqual((call["command"][0], call["cwd"]), (sys.executable, "/"))
        self.assertNotIn(".", call["path"].split(os.pathsep))     # its PATH is git's

    @unittest.skipIf(sys.platform == "darwin", "the Linux arguments")
    def test_the_contained_command_dies_with_fleet_repo(self):
        self.repos()
        self.push()
        self.update(how="noruntime")
        for call in self.calls():
            self.assertIn("--die-with-parent", call["argv"][:call["argv"].index("--")])

    def other_clone(self, path=None):
        """Another clone of the origin, behind it once this has pushed: what a write would move."""
        other = path or os.path.join(self.top, "other")
        self.git(self.top, "clone", "-q", "file://" + self.origin, other)
        return other

    def swapped_during_the_set_up(self, path, to, after, at=2, out=r"p: not updated: .*was changed while"):
        """PATH becomes a link to TO just after update opened AFTER for the AT-th time."""
        said = self.update(how="noruntime,gitswap", rc=1,
                           env={"SWAP_PATH": path, "SWAP_TO": to, "SWAP_AFTER": after, "SWAP_AT": str(at)})
        self.assertTrue(os.path.islink(path), "the swap never happened:\n" + said)
        self.assertRegex(said, out)

    def test_a_git_folder_swapped_for_a_link_during_the_set_up_is_not_written(self):
        self.repos()
        other = self.other_clone()
        self.push()
        before = self.read_ref(other, "origin/main")
        dot = os.path.join(self.c, ".git")
        self.swapped_during_the_set_up(dot, os.path.join(other, ".git"), dot)
        self.assertEqual(self.read_ref(other, "origin/main"), before)
        for call in self.calls() if os.path.exists(self.log) else []:
            self.assertNotIn(os.path.join(other, ".git"), [d for d, _ in call["binds"]])

    def test_a_git_folder_swapped_for_a_link_into_the_checkout_is_refused(self):
        """The folder it leads to is writable already, so only the folder's own identity tells."""
        self.repos()
        decoy = os.path.join(self.c, "decoy")
        other = self.other_clone()
        shutil.copytree(os.path.join(other, ".git"), decoy, symlinks=True)
        self.push()
        dot = os.path.join(self.c, ".git")
        self.swapped_during_the_set_up(dot, decoy, dot)

    def test_a_checkout_swapped_for_a_link_during_the_set_up_is_not_written(self):
        """After the first open of .git, so what is opened and resolved later is all the other clone's."""
        self.repos()
        other = self.other_clone()
        self.push()
        before = self.read_ref(other, "origin/main")
        self.swapped_during_the_set_up(self.c, other, os.path.join(self.c, ".git"), at=1)
        self.assertEqual(self.read_ref(other, "origin/main"), before)

    def test_a_git_folder_swapped_while_a_linked_worktree_is_set_up_is_not_made_writable(self):
        self.repos("    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        other = self.other_clone()
        self.push()
        self.push(branch="develop")
        dot = os.path.join(self.c, ".git")
        # The third open of .git: two for the checkout's own set-up, then the worktree's.
        self.swapped_during_the_set_up(dot, os.path.join(other, ".git"), dot, at=3,
                                       out=r"develop: not updated: .*was changed while")
        for call in self.calls():
            self.assertNotIn(os.path.join(other, ".git"), [d for d, _ in call["binds"]])

    def test_a_skip_outside_a_sandbox_fails(self):
        self.script("path/" + S.TOOL, "echo 'no namespaces here' >&2\nexit 1\n")
        for env, want in (({}, 1), ({"SANDBOX_RUNTIME": "1"}, 0)):
            p = subprocess.run([sys.executable, "-B", os.path.realpath(__file__), "Real"], env=dict(self.env, **env),
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, want, "%r: %s" % (env, p.stderr))
            self.assertIn("NOTHING IS PROVEN", p.stderr)


@unittest.skipIf(WHY_NOT and SANDBOXED, NOT_PROVEN)
class Real(U.Fixture):
    @classmethod
    def setUpClass(cls):
        if WHY_NOT:
            raise AssertionError(NOT_PROVEN + "; SANDBOX_RUNTIME is unset, so no sandbox explains it")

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

    def test_a_link_at_any_level_is_refused_by_the_containment_alone(self):
        """update's own write as a program that follows every link: `naive`."""
        shutil.rmtree(self.c)
        shutil.rmtree(self.pusher)
        shutil.rmtree(self.origin)
        w = self.with_worktree()
        self.push(), self.push(branch="develop")
        keep = self.saved()
        common = os.path.join(self.c, ".git")
        own = os.path.join(common, "worktrees", "develop")
        for path in (common, os.path.dirname(own), own):
            with self.subTest(os.path.relpath(path, self.c)):
                self.restore(keep)
                shutil.rmtree(self.outside)
                to = os.path.join(self.outside, "copy")
                shutil.copytree(path, to, symlinks=True)
                env = {"SWAP_TREE": w, "SWAP_PATH": path, "SWAP_TO": to}
                before = self.snapshot(self.outside)
                p = self.tool(how="noruntime,naive,mergeswap", env=env)
                self.assertIn("swapped", p.stdout, p.stderr)
                self.assertEqual(self.snapshot(self.outside), before, "written outside:\n" + p.stdout + p.stderr)
                self.restore(keep)
                p = self.tool(how="noruntime,naive,mergeswap,uncontained", env=env)
                self.assertNotEqual(self.snapshot(self.outside), before, "the control wrote nothing outside:\n" + p.stdout)

    def test_a_linked_worktree_is_updated_contained(self):
        self.manifest("file://" + self.origin,
                      "    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        for folder in (self.c + "/.git", self.c + "/.git/worktrees/develop"):
            shutil.rmtree(folder + "/logs")
        before = self.head(w)
        main, dev = self.push(), self.push(branch="develop")
        out = self.update()
        self.assertEqual(out.count("fast-forwarded"), 2, out)
        self.assertEqual((self.head(), self.head(w)), (main, dev))
        self.assertEqual(self.git(w, "rev-parse", "ORIG_HEAD"), before)
        self.assertTrue(os.path.isfile(self.c + "/.git/worktrees/develop/logs/HEAD"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS: a file system that ignores letter case")
    def test_a_checkout_named_in_another_letter_case(self):
        """The profile names folders as text, and the manifest may spell one as the disk does not."""
        named = os.path.join(self.ws, "C")
        if not (os.path.isdir(named) and os.path.samefile(named, self.c)):
            self.skipTest("the fixture's file system tells the cases apart")
        path = os.path.join(self.ws, "mani.yaml")
        self.write(path, self.read(path).replace("path: c\n", "path: C\n"))

        def outside():
            """Every file but the checkout's, the home's and $TMPDIR's: the private folder is in one of those."""
            got = {}
            for base, dirs, files in os.walk(self.top):
                dirs[:] = [d for d in dirs if os.path.join(base, d) not in
                           (self.c, os.path.join(self.top, "home"), os.path.join(self.top, "tmp"))]
                for name in files:
                    st = os.lstat(os.path.join(base, name))
                    got[os.path.join(base, name)] = (st.st_mtime_ns, st.st_size)
            return got

        before = outside()
        p = self.tool(how="noruntime")
        if p.returncode == 0:
            self.assertEqual(self.head(), self.tip, "exit 0 and not updated:\n" + p.stdout + p.stderr)
        else:
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertRegex(p.stdout + p.stderr, "(?i)p:|/c:")
        self.assertEqual(outside(), before, "written outside the checkout:\n" + p.stdout + p.stderr)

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
