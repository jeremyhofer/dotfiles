#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Entering a folder runs no program that the folder names: not the shell prompt's mark for changed
files, and not the guard check that the shell starts there.

Each planted program writes its own name to a file in the fixture. A planted case first runs the code
used before (oh-my-zsh's own prompt functions; `hook-doctor check --path` without --on-entry) and
asserts which programs RAN, so a case whose control stays silent proves nothing. Then it runs the
prompt with this tree's fragment, or the check with --on-entry, and asserts that none did.

The prompt cases source the installed oh-my-zsh's lib/git.zsh, and skip where there is none. The runner
names the file through ZSHRC_SUITE_OMZ_FILE (`env` line in tests/coverage.map). Cases also skip where
zsh is not installed."""
import os
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from source_dir import source_path  # noqa: E402

BIN = os.path.join(ROOT, source_path("private_dot_local/bin"))
PROMPT = os.path.join(ROOT, source_path(".chezmoitemplates"), "zshrc.git-prompt")
CHPWD = os.path.join(ROOT, source_path(".chezmoitemplates"), "zshrc.guard-check")
ZSH = shutil.which("zsh")
OMZ = os.environ.get("ZSHRC_SUITE_OMZ_FILE") or os.path.expanduser("~/.oh-my-zsh/oh-my-zsh.sh")
GIT_ZSH = os.path.join(os.path.dirname(OMZ), "lib", "git.zsh")
TOOLS = ("repo-read", "hook-doctor", "leak-guard", "run-repo-gates", "hook-launcher", "fleet-decl")
CLEAN, DIRTY, UNREAD = "git:(main)", "git:(main) ✗", "git:(main) ?"
# No automatic maintenance or gc: git starts them in the background after some commands, and their
# lock files then come and go while a case copies a git folder.
# In the environment, so that it holds where a case drops the global config too.
NO_MAINTENANCE = {"GIT_CONFIG_COUNT": "2",
                  "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                  "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}
# The stand-in for the secret scan: like the real one it reads the staged diff, with git in the checkout.
# A function, since git appends the hook's own arguments to the command.
SCAN = ("scan() { if git diff --cached | grep -q ghp_; then echo 'git-secret-scan: refused' >&2; exit 1; fi; }; scan")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="entry-test."))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home = os.path.join(self.top, "home")
        self.tmp = os.path.join(self.top, "tmp")
        self.bin = os.path.join(self.home, ".local", "bin")
        self.marker = os.path.join(self.top, "ran")
        for folder in (self.tmp, self.bin, os.path.join(self.home, ".dotlocal")):
            os.makedirs(folder)
        for tool in TOOLS:
            shutil.copy(os.path.join(BIN, "executable_" + tool), os.path.join(self.bin, tool))
            os.chmod(os.path.join(self.bin, tool), 0o755)
        self.write(self.home, ".dotlocal", "git-leak-markers", text="\\b(ZZP|ZZQ)-[0-9]+\n")
        self.write(self.home, ".dotlocal", "git-leak-sensitive", text="hush-term\n")
        self.write(self.home, ".dotlocal", "git-leak-policy", text="probe-marker=ZZP-9999\n")
        self.write(self.top, "mani.yaml", text="projects: {}\n")
        self.gcfg = self.write(self.home, ".gitconfig", text=(
            "[user]\n\tname = t\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n"
            "[protocol \"file\"]\n\tallow = always\n"))
        for key, value in self.shipped(r"^hook\.(publish-guard|repo-gates)-"):
            subprocess.run(["git", "config", "--file", self.gcfg, "--add", key, value], check=True)
        subprocess.run(["git", "config", "--file", self.gcfg, "hook.secret-scan.command", SCAN], check=True)
        for event in ("pre-commit", "commit-msg"):              # as the base ships it
            subprocess.run(["git", "config", "--file", self.gcfg, "--add", "hook.secret-scan.event", event], check=True)
        # The machine's own shims fail under the fixture's HOME; a case that wants a shim makes a stand-in.
        path = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if os.path.basename(p) != "shims")
        self.env = {"PATH": self.bin + os.pathsep + path, "HOME": self.home, "TMPDIR": self.tmp,
                    "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"), "LC_ALL": "C.UTF-8",
                    "GIT_CONFIG_NOSYSTEM": "1", "FLEET_RECORD": os.path.join(self.top, "mani.yaml"),
                    "FLEET_DEVEL_ROOT": self.top, "HOOK_DOCTOR_MANIFEST": os.path.join(self.top, "mani.yaml"),
                    **NO_MAINTENANCE}

    def shipped(self, pattern):
        """(key, value) of each entry of the base's own gitconfig whose key matches PATTERN."""
        out = subprocess.run(["git", "config", "--file", os.path.join(ROOT, source_path("dot_gitconfig")), "--get-regexp", pattern],
                             stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout
        return [line.partition(" ")[::2] for line in out.splitlines()]

    def write(self, *parts, text="x\n"):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def git(self, where, *args):
        p = subprocess.run(["git", "-C", where] + list(args), env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, universal_newlines=True)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr))
        return p.stdout

    def program(self, name, then="exit 0"):
        """A program that writes NAME to the marker when it runs."""
        path = self.write(self.top, "planted", name, text="#!/bin/sh\necho %s >> '%s'\n%s\n" % (name, self.marker, then))
        os.chmod(path, 0o755)
        return path

    def ran(self):
        """The names of the planted programs that ran since the last call."""
        try:
            with open(self.marker) as fh:
                names = set(fh.read().split())
        except FileNotFoundError:
            return set()
        os.unlink(self.marker)
        return names

    def repo(self, name="repo"):
        path = os.path.join(self.top, name)
        subprocess.run(["git", "init", "-q", path], env=self.env, check=True)
        self.write(path, "a.txt", text="one\n")
        self.write(path, "b.txt", text="one\n")
        self.write(path, "dir", "c.txt", text="one\n")
        self.git(path, "add", "-A")
        self.git(path, "-c", "core.hooksPath=" + os.devnull, "commit", "-qm", "first")
        self.ran()
        return path

    def config(self, repo, key, value):
        self.git(repo, "config", key, value)

    # --- the programs, one each ----------------------------------------------------------------

    def plant_fsmonitor(self, repo):
        self.config(repo, "core.fsmonitor", self.program("fsmonitor"))

    def plant_attributes_filter(self, repo):
        self.write(repo, ".gitattributes", text="a.txt filter=one\n")
        self.config(repo, "filter.one.clean", self.program("attributes-filter", "exec cat"))
        self.write(repo, "a.txt", text="two\n")

    def plant_info_filter(self, repo):
        self.write(repo, ".git", "info", "attributes", text="b.txt filter=two\n")
        self.config(repo, "filter.two.clean", self.program("info-filter", "exec cat"))
        self.write(repo, "b.txt", text="two\n")

    def plant_textconv(self, repo):
        self.write(repo, ".git", "info", "attributes", text="* diff=three\n")
        self.config(repo, "diff.three.textconv", self.program("textconv", 'exec cat "$1"'))

    def plant_configured_hook(self, repo):
        self.config(repo, "hook.planted.command", self.program("configured-hook"))
        self.config(repo, "hook.planted.event", "pre-commit")

    def plant_folder_hook(self, repo):
        hook = self.write(repo, ".git", "hooks", "post-index-change",
                          text="#!/bin/sh\necho folder-hook >> '%s'\n" % self.marker)
        os.chmod(hook, 0o755)

    def plant_uploadpack(self, repo):
        """A partial clone that has lost the tree of its commit, so that git goes to fetch it."""
        for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                           ("remote.origin.promisor", "true"), ("remote.origin.url", self.repo("remote")),
                           ("remote.origin.uploadpack", self.program("uploadpack", "exit 1"))):
            self.config(repo, key, value)
        tree = self.git(repo, "rev-parse", "HEAD^{tree}").strip()
        os.unlink(os.path.join(repo, ".git", "objects", tree[:2], tree[2:]))
        self.ran()

    def plant_update_ref(self, repo):
        """What a write of a reference would run; neither the prompt nor the check writes one."""
        self.config(repo, "hook.mine.command", self.program("reference-hook"))
        self.config(repo, "hook.mine.event", "reference-transaction")
        self.config(repo, "pager.update-ref", self.program("pager"))


@unittest.skipUnless(ZSH, "zsh is not installed")
@unittest.skipUnless(os.path.isfile(GIT_ZSH), "oh-my-zsh is not installed")
class Prompt(Fixture):
    def prompt(self, folder, new=True, setup=""):
        script = "\n".join((
            "zstyle ':omz:alpha:lib:git' async-prompt no",
            "ZSH_THEME_GIT_PROMPT_PREFIX='git:(' ZSH_THEME_GIT_PROMPT_SUFFIX=''",
            "ZSH_THEME_GIT_PROMPT_DIRTY=') ✗' ZSH_THEME_GIT_PROMPT_CLEAN=')'",
            "DISABLE_UNTRACKED_FILES_DIRTY=true",
            'source "$1"',
            'source "$2"' if new else "",
            setup,
            "_omz_git_prompt_info"))
        p = subprocess.run([ZSH, "-f", "-c", script, "zsh", GIT_ZSH, PROMPT], cwd=folder, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        return p.stdout.decode("utf-8").rstrip("\n")

    def test_it_shows_what_it_showed_before(self):
        repo = self.repo()
        linked = os.path.join(self.top, "linked")
        self.git(repo, "worktree", "add", "-q", "-b", "side", linked)
        outside = os.path.join(self.top, "outside")
        os.mkdir(outside)
        for folder, want in ((repo, CLEAN), (os.path.join(repo, "dir"), CLEAN), (outside, ""),
                             (linked, "git:(side)"), (os.path.join(repo, ".git"), CLEAN)):
            self.assertEqual(self.prompt(folder, new=False), want, folder)
            self.assertEqual(self.prompt(folder), want, folder)
        self.write(repo, "untracked.txt")
        self.assertEqual(self.prompt(repo), CLEAN)
        self.write(repo, "a.txt", text="changed\n")
        self.write(linked, "a.txt", text="changed\n")
        for folder, want in ((repo, DIRTY), (os.path.join(repo, "dir"), DIRTY), (linked, "git:(side) ✗")):
            self.assertEqual(self.prompt(folder, new=False), want, folder)
            self.assertEqual(self.prompt(folder), want, folder)
        self.config(repo, "oh-my-zsh.hide-dirty", "1")
        self.assertEqual(self.prompt(repo), CLEAN)

    def test_a_moved_submodule_is_a_change_and_nothing_runs_inside_it(self):
        lib, repo = self.repo("lib"), self.repo()
        self.git(repo, "submodule", "add", "-q", lib, "sub")
        self.git(repo, "commit", "-qm", "sub")
        sub = os.path.join(repo, "sub")
        self.write(sub, "a.txt", text="two\n")
        self.assertEqual(self.prompt(repo), CLEAN)                  # local edits inside it, as before
        self.git(sub, "commit", "-qam", "second")
        self.config(sub, "core.fsmonitor", self.program("submodule-fsmonitor"))
        self.ran()
        self.assertEqual(self.prompt(repo), DIRTY)
        self.assertEqual(self.ran(), set())
        self.assertEqual(self.prompt(sub), UNREAD)                  # repo-read refuses a submodule
        self.assertEqual(self.ran(), set())

    def test_core_worktree_names_no_other_folder(self):
        repo, other = self.repo(), self.repo("other")
        self.write(repo, "a.txt", text="changed\n")
        self.config(repo, "core.worktree", other)
        self.assertEqual(self.prompt(repo, new=False), CLEAN)       # the control: the other folder's state
        self.assertEqual(self.prompt(repo), DIRTY)

    def test_no_mark_inside_the_git_folder_of_a_path_with_pattern_characters(self):
        repo = self.repo("a (copy) [1]")
        self.write(repo, "a.txt", text="changed\n")
        for new in (False, True):
            self.assertEqual(self.prompt(os.path.join(repo, ".git"), new=new), CLEAN, "new=%s" % new)

    def test_a_folder_that_cannot_be_read_is_not_shown_clean(self):
        repo = self.repo()
        os.unlink(os.path.join(self.bin, "repo-read"))
        self.write(self.bin, "repo-read", text="#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(self.bin, "repo-read"), 0o755)
        self.assertEqual(self.prompt(repo), UNREAD)

    def one(self, plant, want):
        repo = self.repo()
        plant(repo)
        self.ran()
        self.prompt(repo, new=False)
        self.assertEqual(self.ran(), want, "the control")
        self.prompt(repo)
        self.assertEqual(self.ran(), set())

    def test_fsmonitor(self):
        self.one(self.plant_fsmonitor, {"fsmonitor"})

    def test_a_filter_named_by_gitattributes(self):
        self.one(self.plant_attributes_filter, {"attributes-filter"})

    def test_a_filter_named_by_info_attributes(self):
        self.one(self.plant_info_filter, {"info-filter"})

    def test_uploadpack_of_a_partial_clone(self):
        self.one(self.plant_uploadpack, {"uploadpack"})

    def test_describe_fetches_nothing_in_a_partial_clone(self):
        repo = self.repo()
        self.plant_uploadpack(repo)
        commit = self.git(repo, "rev-parse", "HEAD").strip()
        self.write(repo, ".git", "HEAD", text=commit + "\n")
        self.write(repo, ".git", "refs", "tags", "gone", text="1" * 40 + "\n")
        self.config(repo, "oh-my-zsh.hide-dirty", "1")             # so that only the tag is looked up
        self.ran()
        self.prompt(repo, new=False)
        self.assertEqual(self.ran(), {"uploadpack"}, "the control")
        self.prompt(repo)
        self.assertEqual(self.ran(), set())

    def test_a_folder_shaped_like_a_bare_repository(self):
        repo = self.repo()
        shaped = os.path.join(self.top, "shaped")
        shutil.copytree(os.path.join(repo, ".git"), shaped)
        self.write(shaped, "a.txt", text="changed\n")
        self.config(shaped, "core.bare", "false")
        self.config(shaped, "core.worktree", shaped)
        self.plant_fsmonitor(shaped)
        self.ran()
        self.prompt(shaped, new=False)
        self.assertEqual(self.ran(), {"fsmonitor"}, "the control")
        self.assertEqual(self.prompt(shaped), UNREAD)
        self.assertEqual(self.ran(), set())

    def test_a_changed_mode_and_a_git_folder_with_no_index(self):
        repo = self.repo()
        os.chmod(os.path.join(repo, "a.txt"), 0o755)
        self.assertEqual(self.prompt(repo), DIRTY)
        self.config(repo, "core.filemode", "false")
        self.assertEqual(self.prompt(repo, new=False), CLEAN)       # the control
        self.assertEqual(self.prompt(repo), CLEAN)
        os.unlink(os.path.join(repo, ".git", "index"))
        self.assertEqual(self.prompt(repo), UNREAD)

    def test_the_zsh_configuration_defines_them_after_oh_my_zsh(self):
        with open(os.path.join(ROOT, source_path("dot_zshrc.tmpl")), encoding="utf-8") as fh:
            text = fh.read()
        self.assertLess(text.index("source $ZSH/oh-my-zsh.sh"), text.index('includeTemplate "zshrc.git-prompt"'))


class Check(Fixture):
    def check(self, folder, on_entry=True, quiet=True, limit=180):
        args = ["check", "--path", folder] + (["--quiet"] if quiet else []) + (["--on-entry"] if on_entry else [])
        p = subprocess.run([sys.executable, os.path.join(self.bin, "hook-doctor")] + args, cwd=folder, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=limit)
        self.assertNotIn(b"Traceback", p.stderr)
        return p.returncode, p.stdout.decode("utf-8")

    def not_checked(self, folder, found, limit=180):
        code, out = self.check(folder, limit=limit)
        self.assertEqual((code, len(out.splitlines())), (2, 1), out)
        self.assertIn("NOT-CHECKED", out)
        self.assertIn(found, out)
        self.assertIn("the guard was not checked", out)

    def test_a_guarded_checkout_is_silent_and_a_missing_guard_is_named(self):
        repo = self.repo()
        self.assertEqual(self.check(repo), (0, ""))
        for key, value in (("core.hooksPath", ".husky/_"), ("worktrunk.default-branch", "main"),
                           ("branch.main.remote", "origin"), ("remote.origin.url", "git@example.com:a/b.git")):
            self.config(repo, key, value)
        code, out = self.check(repo)
        self.assertNotIn("NOT-CHECKED", out)
        self.assertNotIn("DARK", out)
        self.assertEqual(code, 0, out)
        self.config(repo, "hook.publish-guard-pre-commit.enabled", "false")
        code, out = self.check(repo)
        self.assertEqual(code, 1, out)
        self.assertIn("DARK", out)

    def one(self, plant, want, found=None):
        """The check by hand runs WANT; on entry nothing runs, and the line names FOUND."""
        repo = self.repo()
        plant(repo)
        self.ran()
        self.check(repo, on_entry=False)
        self.assertEqual(self.ran(), want, "the control")
        if found:
            self.not_checked(repo, found)
        else:
            self.check(repo)
        self.assertEqual(self.ran(), set())

    def test_fsmonitor(self):
        self.one(self.plant_fsmonitor, {"fsmonitor"}, "core.fsmonitor")

    def test_a_configured_hook(self):
        self.one(self.plant_configured_hook, {"configured-hook"}, "hook.planted.command")

    def test_a_program_named_through_attributes(self):
        self.one(self.plant_textconv, {"textconv"}, "diff.three.textconv")

    def test_uploadpack_of_a_partial_clone(self):
        self.one(self.plant_uploadpack, {"uploadpack"}, "remote.origin.uploadpack")

    def test_a_hook_in_the_hooks_folder(self):
        # Its config is harmless, so the check goes on and probes, with that folder left out.
        self.one(self.plant_folder_hook, {"folder-hook"})

    # The list of harmless keys: what is not on it is refused.

    def test_an_include_path_is_refused_whatever_its_file_holds(self):
        repo = self.repo()
        self.write(repo, ".git", "extra", text="[core]\n\tabbrev = 12\n")
        self.config(repo, "include.path", "extra")
        self.not_checked(repo, "include.path")

    def test_a_submodule_update_that_is_a_command_is_refused(self):
        repo = self.repo()
        self.config(repo, "submodule.x.update", "!" + self.program("submodule-update"))
        self.not_checked(repo, "submodule.x.update")
        self.assertEqual(self.ran(), set())

    def test_an_unknown_key_is_refused(self):
        repo = self.repo()
        self.config(repo, "core.zzunknown", "1")
        self.not_checked(repo, "core.zzunknown")

    # A config that includes a pipe: git waits for a writer, and the check must not.

    def include_a_pipe(self, config):
        """Make the file CONFIG include a pipe that nothing writes."""
        pipe = os.path.join(self.top, "pipe")
        os.mkfifo(pipe)

        def release():                                  # ends a git that is still waiting on the pipe
            try:
                os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
        self.addCleanup(release)
        with open(config, "a", encoding="utf-8") as fh:     # by hand: a git that read it would wait too
            fh.write("[include]\n\tpath = %s\n" % pipe)

    def test_a_config_that_includes_a_pipe_does_not_hang(self):
        repo = self.repo()
        self.include_a_pipe(os.path.join(repo, ".git", "config"))
        self.not_checked(repo, "did not read its config", limit=60)

    def test_a_bare_shaped_config_that_includes_a_pipe_does_not_hang(self):
        repo = self.repo()
        shaped = os.path.join(self.top, "shaped")
        shutil.copytree(os.path.join(repo, ".git"), shaped)
        self.include_a_pipe(os.path.join(shaped, "config"))
        self.not_checked(shaped, "did not read within", limit=60)

    def test_a_package_json_that_is_a_pipe_does_not_hang(self):
        repo = self.repo()
        os.mkfifo(os.path.join(repo, "package.json"))       # nothing writes it
        self.assertEqual(self.check(repo, limit=60), (0, ""))

    # The two events of the secret scan and of the leak-guard, on entry.

    def unwire(self, name, event):
        subprocess.run(["git", "config", "--file", self.gcfg, "--fixed-value", "--unset", "hook.%s.event" % name, event],
                       check=True)

    def test_a_scan_that_is_missing_at_commit_msg_alone_is_reported(self):
        repo = self.repo()
        self.unwire("secret-scan", "commit-msg")
        code, out = self.check(repo)
        self.assertIn("SCAN-DARK", out)
        self.assertIn("git-secret-scan on: commit-msg (", out)
        self.assertNotIn("NOT-CHECKED", out)
        self.assertEqual(code, 1, out)

    def test_a_guard_that_does_not_read_again_at_commit_msg_is_reported(self):
        repo = self.repo()
        self.unwire("publish-guard-pre-commit", "commit-msg")
        code, out = self.check(repo)
        self.assertIn("leak-guard on: commit-msg/staged (", out)
        self.assertNotIn("NOT-CHECKED", out)
        self.assertEqual(code, 1, out)

    # The hooks that the base ships.

    def ship_every_hook(self):
        """Add every other hook of dot_gitconfig, with its tools, and list the folder `repo` in the fleet
        record. Call it after the fixture's commits, which would run them."""
        for key, value in self.shipped(r"^hook\."):
            name = key[len("hook."):key.rindex(".")]
            if name == "secret-scan" or name.startswith(("publish-guard-", "repo-gates-")):
                continue                                    # the stand-in, and those that setUp added
            subprocess.run(["git", "config", "--file", self.gcfg, "--add", key, value], check=True)
            for tool in re.findall(r"\.local/bin/([\w-]+)", value):
                shutil.copy(os.path.join(BIN, "executable_" + tool), os.path.join(self.bin, tool))
                os.chmod(os.path.join(self.bin, tool), 0o755)
        self.write(self.top, "mani.yaml", text="projects:\n  repo:\n    path: repo\n    scope: repo\n")

    def test_no_hook_that_the_base_ships_starts_a_program_of_the_checkout_at_commit_msg(self):
        repo = self.repo()
        self.ship_every_hook()
        gate = self.write(repo, ".githooks", "commit-msg",
                          text="#!/bin/sh\necho commit-msg-gate >> '%s'\n" % self.marker)
        os.chmod(gate, 0o755)
        message = self.write(self.top, "message", text="chore: a message\n")
        self.ran()
        self.git(repo, "hook", "run", "commit-msg", "--", message)
        self.assertEqual(self.ran(), {"commit-msg-gate"}, "the control")
        code, out = self.check(repo)
        self.assertEqual(self.ran(), set())
        self.assertEqual(code, 0, out)
        self.assertNotIn("NOT-CHECKED", out)                    # it did probe
        self.assertNotIn("SCAN-", out)

    def test_no_hook_that_the_base_ships_starts_a_program_of_the_checkout_at_pre_commit(self):
        """In a folder that the fleet record lists. The commit's tree holds package-lock.json twice, so the
        lockfile looks staged to the index that a probe reads from it."""
        if not shutil.which("node", path=self.env["PATH"]):
            self.skipTest("node is not installed")
        repo = self.repo()

        def stored(data, *args):
            return subprocess.run(["git", "-C", repo, "hash-object", "-w", "--stdin"] + list(args), env=self.env,
                                  input=data, stdout=subprocess.PIPE, check=True, timeout=60).stdout.decode().strip()
        entries = b"".join(b"100644 package-lock.json\0" + bytes.fromhex(stored(text))
                           for text in (b'{"lockfileVersion": 3}\n', b'{"lockfileVersion": 2}\n'))
        tree = stored(entries, "-t", "tree", "--literally")
        self.git(repo, "update-ref", "HEAD", self.git(repo, "commit-tree", "-m", "twice", tree).strip())
        self.ship_every_hook()
        engine = self.write(repo, "node_modules", ".bin", "lockfile-lint",
                            text="#!/bin/sh\necho lockfile-lint >> '%s'\n" % self.marker)
        os.chmod(engine, 0o755)
        self.ran()
        self.check(repo, on_entry=False)
        self.assertEqual(self.ran(), {"lockfile-lint"}, "the control")
        code, out = self.check(repo)
        self.assertEqual(self.ran(), set())
        self.assertEqual(code, 0, out)
        self.assertNotIn("NOT-CHECKED", out)                    # it did probe
        self.assertNotIn("SCAN-", out)                          # and the scan judged the folder

    def test_the_help_says_that_the_race_is_open(self):
        out = subprocess.run([sys.executable, os.path.join(self.bin, "hook-doctor"), "help"], env=self.env,
                             stdout=subprocess.PIPE, check=True, universal_newlines=True, timeout=60).stdout
        self.assertIn("while the check runs can still get a program run", " ".join(out.split()))

    def test_core_worktree_that_names_another_folder(self):
        repo = self.repo()
        self.config(repo, "core.worktree", self.repo("other"))
        self.not_checked(repo, "core.worktree")

    def test_all_at_once_in_an_unknown_folder_and_in_a_linked_worktree(self):
        repo = self.repo()
        linked = os.path.join(self.top, "linked")
        self.git(repo, "worktree", "add", "-q", "-b", "side", linked)
        for plant in (self.plant_folder_hook, self.plant_attributes_filter, self.plant_info_filter,
                      self.plant_update_ref, self.plant_configured_hook, self.plant_fsmonitor):
            plant(repo)
        for folder in (repo, linked):
            self.ran()
            self.check(folder, on_entry=False)
            self.assertIn("fsmonitor", self.ran(), "the control")
            self.not_checked(folder, "the guard was not checked")
            self.assertEqual(self.ran(), set())

    def test_a_folder_shaped_like_a_bare_repository(self):
        repo = self.repo()
        shaped = os.path.join(self.top, "shaped")
        shutil.copytree(os.path.join(repo, ".git"), shaped)
        self.config(shaped, "core.bare", "false")
        self.config(shaped, "core.worktree", shaped)
        self.plant_fsmonitor(shaped)
        self.ran()
        self.check(shaped, on_entry=False)
        self.assertEqual(self.ran(), {"fsmonitor"}, "the control")
        self.not_checked(shaped, "shaped like a git folder")
        self.assertEqual(self.ran(), set())

    def test_a_bare_repository_is_silent(self):
        bare = os.path.join(self.top, "bare.git")
        subprocess.run(["git", "init", "-q", "--bare", bare], env=self.env, check=True)
        self.assertEqual(self.check(bare), (0, ""))

    def test_a_config_that_git_cannot_read_is_said(self):
        repo = self.repo()
        self.write(repo, ".git", "config", text="[core\n")
        self.not_checked(repo, "git cannot read")

    def test_on_entry_needs_a_path(self):
        p = subprocess.run([sys.executable, os.path.join(self.bin, "hook-doctor"), "check", "--on-entry"],
                           env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60)
        self.assertEqual(p.returncode, 2)

    def on_a_terminal(self, folder, args):
        """Run ARGS in FOLDER with a terminal for its output, so that git may start a pager."""
        main, side = pty.openpty()
        p = subprocess.Popen(args, cwd=folder, env=self.env, stdin=subprocess.DEVNULL, stdout=side, stderr=side)
        os.close(side)
        try:
            while os.read(main, 4096):
                pass
        except OSError:                                     # Linux ends a terminal's output with EIO
            pass
        os.close(main)
        self.assertEqual(p.wait(timeout=60), 0)

    def test_the_look_that_explain_advises_starts_nothing(self):
        repo = self.repo()
        self.config(repo, "core.pager", self.program("pager", "exec cat"))
        self.ran()
        text = subprocess.run([sys.executable, os.path.join(self.bin, "hook-doctor"), "explain", "NOT-CHECKED"],
                              env=self.env, stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout
        advised = re.search("`(git [^`]+)`", text).group(1).split()
        self.on_a_terminal(repo, [a for a in advised if a != "--no-pager"])
        self.assertEqual(self.ran(), {"pager"}, "the control")
        self.on_a_terminal(repo, advised)
        self.assertEqual(self.ran(), set())

    def hooks_in(self, checkout):
        """Hooks of the four events in CHECKOUT's own folder `hooks`."""
        for event in ("commit-msg", "pre-commit", "pre-push", "post-index-change"):
            hook = self.write(checkout, "hooks", event, text="#!/bin/sh\necho %s >> '%s'\n" % (event, self.marker))
            os.chmod(hook, 0o755)

    def none_of_the_hooks_runs(self, checkout):
        self.ran()
        bare_env = dict(self.env, GIT_CONFIG_GLOBAL=os.devnull)
        for event in ("commit-msg", "pre-commit", "pre-push", "post-index-change"):
            subprocess.run(["git", "-C", checkout, "hook", "run", event], env=bare_env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=True)
        self.assertEqual(self.ran(), {"commit-msg", "pre-commit", "pre-push", "post-index-change"}, "the control")
        self.check(checkout, on_entry=False)
        self.assertIn("post-index-change", self.ran(), "the control")
        code, out = self.check(checkout)
        self.assertNotIn("NOT-CHECKED", out)                    # it did probe
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ran(), set())

    def test_a_local_hooks_path_in_the_checkout(self):
        repo = self.repo()
        self.hooks_in(repo)
        self.config(repo, "core.hooksPath", "hooks")
        self.none_of_the_hooks_runs(repo)

    def test_a_hooks_path_of_a_linked_worktree(self):
        repo = self.repo()
        linked = os.path.join(self.top, "linked")
        self.git(repo, "worktree", "add", "-q", "-b", "side", linked)
        self.config(repo, "extensions.worktreeConfig", "true")
        self.git(linked, "config", "--worktree", "core.hooksPath", "hooks")
        self.hooks_in(linked)
        self.none_of_the_hooks_runs(linked)

    # --- PATH ----------------------------------------------------------------------------------

    def stand_in(self, folder, name="grep"):
        """A stand-in for a shim in FOLDER: it writes where it started, then runs the real program. The
        scan's stand-in looks grep up on PATH, as a hook does."""
        path = self.write(folder, name, text="#!/bin/sh\npwd >> '%s'\nexec '%s' \"$@\"\n"
                          % (self.marker, shutil.which(name, path=self.env["PATH"])))
        os.chmod(path, 0o755)

    def test_the_probes_start_nothing_from_a_shim_or_from_the_checkout(self):
        repo = self.repo()
        shims = os.path.join(self.home, ".local", "share", "mise", "shims")
        named = os.path.join(self.top, "named-shims")
        data = os.path.join(self.top, "mise-data")
        inside = os.path.join(repo, "inside")
        base = self.env["PATH"]
        for entry, folder, more in ((shims, shims, {}),
                                    (named, named, {"MISE_SHIMS_DIR": named}),
                                    (os.path.join(data, "shims"), os.path.join(data, "shims"), {"MISE_DATA_DIR": data}),
                                    ("relative", os.path.join(repo, "relative"), {}),
                                    ("", repo, {}),
                                    (inside, inside, {})):
            self.env = dict(self.env, PATH=base)
            self.stand_in(folder)
            self.env = dict(self.env, PATH=entry + os.pathsep + base, **more)
            self.ran()
            self.check(repo, on_entry=False)
            self.assertIn(repo, self.ran(), "the control: %r" % entry)
            self.check(repo)
            self.assertEqual(self.ran(), set(), "%r" % entry)
            os.unlink(os.path.join(folder, "grep"))

    def shim_only(self, name):
        """A program that only the stand-in shim folder gives."""
        shims = os.path.join(self.home, ".local", "share", "mise", "shims")
        os.chmod(self.write(shims, name, text="#!/bin/sh\nexit 0\n"), 0o755)
        self.env = dict(self.env, PATH=shims + os.pathsep + self.env["PATH"])

    def test_a_hook_whose_program_is_only_a_shim_is_not_silent(self):
        repo = self.repo()
        self.shim_only("zz-scanner")
        subprocess.run(["git", "config", "--file", self.gcfg, "hook.secret-scan.command",
                        "command -v zz-scanner >/dev/null || exit 1; " + SCAN], check=True)
        self.assertEqual(self.check(repo, on_entry=False), (0, ""), "the control: live today")
        code, out = self.check(repo)
        self.assertIn("SCAN-BLOCKED", out)
        self.assertIn("NOT-CHECKED", out)
        self.assertIn("shims were off PATH", out)

    def test_a_fleet_record_that_needs_a_shim_is_not_silent(self):
        repo = self.repo()
        self.shim_only("zz-reader")
        # Only hook-doctor's own question (--values-keyed) needs it, so the guard still reads its record.
        self.write(self.bin, "fleet-decl", text="#!/bin/sh\n[ \"$1\" != --values-keyed ] || command -v zz-reader "
                   ">/dev/null || exit 2\nexit 1\n")
        self.assertEqual(self.check(repo, on_entry=False), (0, ""), "the control")
        code, out = self.check(repo)
        self.assertEqual(code, 2, out)
        self.assertIn("could not read the fleet record", out)


@unittest.skipUnless(ZSH, "zsh is not installed")
class Entry(Fixture):
    """Which folder the shell hands to the check: found without asking git."""

    def entered(self, folder):
        log = os.path.join(self.top, "asked")
        self.write(self.bin, "hook-doctor", text="#!/bin/sh\necho \"$*\" >> '%s'\n" % log)
        shutil.rmtree(os.path.join(self.home, ".local", "state"), True)
        subprocess.run([ZSH, "-f", "-c", 'source "$1"; _hook_doctor_chpwd', "zsh", CHPWD], cwd=folder,
                       env=self.env, stdin=subprocess.DEVNULL, timeout=60, check=True)
        try:
            with open(log) as fh:
                got = fh.read().rstrip("\n")
        except FileNotFoundError:
            return None
        os.unlink(log)
        return got

    def test_the_check_starts_from_the_root_folder(self):
        """A shim reads the mise config of the folder it starts in."""
        repo = self.repo()
        self.write(self.bin, "hook-doctor", text="#!/bin/sh\npwd >> '%s'\n" % self.marker)
        self.ran()
        subprocess.run([ZSH, "-f", "-c", 'source "$1"; _hook_doctor_chpwd', "zsh", CHPWD], cwd=repo, env=self.env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60, check=True)
        self.assertEqual(self.ran(), {"/"})

    def asked(self, top):
        return "check --path %s --quiet --on-entry" % top

    def test_the_folder_it_hands_over(self):
        repo = self.repo()
        self.config(repo, "core.worktree", self.repo("other"))
        self.assertEqual(self.entered(os.path.join(repo, "dir")), self.asked(repo))
        self.assertEqual(self.entered(os.path.join(repo, ".git")), self.asked(repo))
        shaped = os.path.join(self.top, "shaped")
        shutil.copytree(os.path.join(repo, ".git"), shaped)
        self.assertEqual(self.entered(os.path.join(shaped, "refs")), self.asked(shaped))
        self.assertIsNone(self.entered(self.tmp))


if __name__ == "__main__":
    unittest.main()
