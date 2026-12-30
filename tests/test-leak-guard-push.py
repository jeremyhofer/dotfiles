#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A push or a range that git cannot read in full is refused or scanned whole, never passed unread.

Covers leak-guard's walk of a pushed range (a forced push over a commit this clone lacks, a clone with a
missing object, a failing git call), its `range` mode, and the fallback pre-push hook that
run_onchange_after_install-git-hooks.sh.tmpl writes. Each push goes between throwaway repositories in this
test's own folder, through a real `git push`, with an invented vocabulary: `hush-term` and `ZZQ-<n>`."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from source_dir import source_path  # noqa: E402

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
BIN = os.path.join(ROOT, source_path("private_dot_local"), "bin")
GUARD = os.path.join(BIN, "executable_leak-guard")
INSTALLER = os.path.join(ROOT, source_path("run_onchange_after_install-git-hooks.sh.tmpl"))
OVERLAY_URL = "ssh://git@private.example/overlay.git"
KEY_LINE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"


def fallback_hook():
    """The hook text as the installer writes it, with the one template value it takes filled in."""
    with open(INSTALLER, encoding="utf-8") as fh:
        body = fh.read().split("<<'HOOK'\n", 1)[1].split("\nHOOK\n", 1)[0] + "\n"
    assert body.count("{{ .overlayRepo }}") == 1 and body.count("{{") == 1, "the hook's template changed"
    return body.replace("{{ .overlayRepo }}", OVERLAY_URL)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="leak-guard-push."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        dot = os.path.join(self.tmp, ".dotlocal")
        os.makedirs(dot)
        self.write(os.path.join(dot, "git-leak-markers"), "\\bZZQ-[0-9]+\n")
        self.write(os.path.join(dot, "git-leak-sensitive"), "hush-term\n")
        self.write(os.path.join(dot, "git-leak-policy"), "private-url=private-host\\.example\n")
        record = os.path.join(self.tmp, "rec.yaml")
        self.write(record, "projects:\n  seed:\n    scope: seed\n")
        tools = os.path.join(self.tmp, "tools")
        os.makedirs(tools)
        os.symlink(os.path.join(BIN, "executable_fleet-decl"), os.path.join(tools, "fleet-decl"))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=self.tmp, FLEET_RECORD=record, FLEET_DEVEL_ROOT=self.tmp,
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file",      # no made-up address is ever asked for
                        PATH=tools + os.pathsep + os.environ.get("PATH", ""))
        self.hooks = os.path.join(self.tmp, "hooks")
        os.makedirs(self.hooks)
        self.script(os.path.join(self.hooks, "pre-push"), '#!/bin/sh\nexec "%s" pre-push "$@"\n' % GUARD)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def script(self, path, text):
        self.write(path, text)
        os.chmod(path, 0o755)

    def run_in(self, cwd, *cmd, env=None):
        return subprocess.run(cmd, cwd=cwd, env=env or self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace")

    def git(self, cwd, *args):
        p = self.run_in(cwd, "git", *args)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (args[0], p.stderr))
        return p.stdout.strip()

    def repo(self, name):
        path = os.path.join(self.tmp, name)
        self.git(self.tmp, "init", "-q", "-b", "main", path)
        for key, value in (("user.email", "t@example.test"), ("user.name", "t"), ("gc.auto", "0"),
                           ("maintenance.auto", "false")):
            self.git(path, "config", key, value)
        return path

    def guarded(self, repo):
        self.git(repo, "config", "core.hooksPath", self.hooks)

    def commit(self, repo, name, body, message="a commit"):
        self.write(os.path.join(repo, name), body + "\n")
        self.git(repo, "add", name)
        self.git(repo, "commit", "-q", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def drop(self, repo, sha):
        """Take one loose object out of a repository, as damage does."""
        path = os.path.join(repo, ".git", "objects", sha[:2], sha[2:])
        os.chmod(path, 0o644)
        os.unlink(path)

    def tip(self, remote, ref="refs/heads/main"):
        return self.git(remote, "rev-parse", ref)

    def overtaken(self, first="clean"):
        """A remote whose main holds a commit that `mine` lacks, pushed there by another clone."""
        remote = os.path.join(self.tmp, "remote.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", remote)
        mine, other = self.repo("mine"), self.repo("other")
        self.commit(mine, "base.txt", first)
        self.git(mine, "remote", "add", "origin", remote)
        self.git(mine, "push", "-q", "origin", "main")
        self.git(other, "pull", "-q", remote, "main")
        theirs = self.commit(other, "theirs.txt", "from another clone")
        self.git(other, "push", "-q", remote, "main")
        self.assertNotEqual(self.run_in(mine, "git", "cat-file", "-e", theirs).returncode, 0)
        self.guarded(mine)
        return remote, mine, theirs

    def failing(self, call):
        """An environment whose git fails at `call`, and is the real one for the rest."""
        folder = os.path.join(self.tmp, "failing-" + call)
        os.makedirs(folder)
        self.script(os.path.join(folder, "git"),
                    '#!/bin/sh\n[ "$1" = %s ] && { echo "made-up fault" >&2; exit 71; }\nexec "%s" "$@"\n'
                    % (call, shutil.which("git", path=self.env["PATH"])))
        return dict(self.env, PATH=folder + os.pathsep + self.env["PATH"])

    def guard(self, repo, *args, refs="", env=None):
        return subprocess.run([sys.executable, GUARD, *args], cwd=repo, env=env or self.env, input=refs,
                              capture_output=True, text=True)


class UnknownTip(Fixture):
    def test_a_planted_word_is_refused(self):
        remote, mine, theirs = self.overtaken()
        self.commit(mine, "f.txt", "has hush-term in it")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("hush-term", p.stderr)
        self.assertIn("git fetch origin", p.stderr)
        self.assertEqual(self.tip(remote), theirs)

    def test_a_marker_in_a_message_is_refused(self):
        remote, mine, theirs = self.overtaken()
        self.commit(mine, "f.txt", "clean", "about ZZQ-7")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.tip(remote), theirs)

    def test_a_clean_push_goes_through(self):
        remote, mine, _theirs = self.overtaken()
        sha = self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("leak-guard:", p.stderr)
        self.assertEqual(self.tip(remote), sha)

    def test_a_word_that_another_branch_of_the_remote_holds_is_not_new(self):
        remote, mine, _theirs = self.overtaken("an old hush-term")
        self.git(remote, "branch", "kept", self.git(mine, "rev-parse", "HEAD"))
        self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_fetch_it_names_ends_a_refusal_for_an_old_word(self):
        remote, mine, _theirs = self.overtaken("an old hush-term")
        sha = self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("`git fetch origin refs/heads/main`", p.stderr)
        self.git(mine, "fetch", "-q", "origin", "refs/heads/main")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.tip(remote), sha)

    def test_the_fetch_it_names_works_for_a_remote_given_as_an_address(self):
        remote, mine, _theirs = self.overtaken("an old hush-term")
        self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", remote, "main")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("`git fetch %s refs/heads/main`" % remote, p.stderr)
        self.git(mine, "fetch", "-q", remote, "refs/heads/main")
        p = self.run_in(mine, "git", "push", "--force", remote, "main")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_destination_is_asked_and_not_the_place_it_fetches_from(self):
        """A remote that fetches from a private place holding the word, and pushes to a public one."""
        remote, mine, theirs = self.overtaken()
        sha = self.commit(mine, "f.txt", "has hush-term in it")
        private = os.path.join(self.tmp, "private.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", private)
        self.git(private, "fetch", "-q", mine, "main:main")
        self.git(mine, "remote", "set-url", "origin", private)
        self.git(mine, "remote", "set-url", "--push", "origin", remote)
        for ref in ("main", "main:refs/heads/new"):
            with self.subTest(ref=ref):
                p = self.run_in(mine, "git", "push", "--force", "origin", ref)
                self.assertNotEqual(p.returncode, 0, p.stderr)
                self.assertIn("hush-term", p.stderr)
        self.assertEqual((self.tip(private), self.tip(remote)), (sha, theirs))

    def test_the_fetch_it_names_works_where_a_remote_pushes_elsewhere(self):
        remote, mine, theirs = self.overtaken("an old hush-term")
        sha = self.commit(mine, "f.txt", "clean")
        first = os.path.join(self.tmp, "first.git")
        self.git(self.tmp, "clone", "-q", "--bare", mine, first)
        self.git(mine, "remote", "set-url", "origin", first)
        for urls in ([remote], [first, remote]):
            with self.subTest(urls=len(urls)):
                self.git(remote, "update-ref", "refs/heads/main", theirs)
                self.run_in(mine, "git", "config", "--unset-all", "remote.origin.pushurl")
                for url in urls:
                    self.git(mine, "config", "--add", "remote.origin.pushurl", url)
                if len(urls) == 1:
                    p = self.run_in(mine, "git", "push", "--force", "origin", "main")
                    self.assertNotEqual(p.returncode, 0, p.stderr)
                    self.assertIn("`git fetch %s refs/heads/main`" % remote, p.stderr)
                    self.git(mine, "fetch", "-q", remote, "refs/heads/main")
                p = self.run_in(mine, "git", "push", "--force", "origin", "main")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(self.tip(remote), sha)

    def test_no_credential_in_an_address_is_printed(self):
        _remote, mine, theirs = self.overtaken()
        sha = self.commit(mine, "f.txt", "has hush-term in it")
        refs = "refs/heads/main %s refs/heads/main %s\n" % (sha, theirs)
        for url, shown in (("https://user:made-up@public.example/x", "`git fetch https://public.example/x "),
                           ("https://made-up@public.example/x", "`git fetch https://public.example/x "),
                           ("https://user:a@made-up@public.example/x", "`git fetch https://public.example/x "),
                           ("ssh://git:made-up@public.example/x", "`git fetch ssh://git@public.example/x "),
                           ("ssh://git@public.example/x", "`git fetch ssh://git@public.example/x "),
                           ("https://user:made-up/a@public.example/x", "`git fetch <the push address> "),
                           ("https://public.example/x?token=made-up", "`git fetch <the push address> "),
                           ("gcrypt::https://user:made-up@public.example/x", "`git fetch <the push address> "),
                           ("user:made-up@public.example:x", "`git fetch <the push address> "),
                           ("git@public.example:x", "`git fetch git@public.example:x ")):
            with self.subTest(url=url):
                p = self.guard(mine, "pre-push", url, url, refs=refs)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn(shown, p.stderr)
                self.assertNotIn("made-up", p.stderr)

    def test_an_address_with_a_space_is_quoted(self):
        remote, mine, _theirs = self.overtaken("an old hush-term")
        spaced = os.path.join(self.tmp, "a remote.git")
        os.rename(remote, spaced)
        self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", spaced, "main")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("`git fetch '%s' refs/heads/main`" % spaced, p.stderr)

    def test_a_remote_that_does_not_answer_means_the_whole_history(self):
        _remote, mine, theirs = self.overtaken("an old hush-term")
        sha = self.commit(mine, "f.txt", "clean")
        refs = "refs/heads/main %s refs/heads/main %s\n" % (sha, theirs)
        p = self.guard(mine, "pre-push", "gone", "https://public.example/x", refs=refs)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("base.txt", p.stderr)

    def test_a_second_ref_is_still_scanned(self):
        remote, mine, theirs = self.overtaken()
        self.git(mine, "checkout", "-q", "-b", "side")
        self.commit(mine, "g.txt", "has hush-term in it")
        self.git(mine, "checkout", "-q", "main")
        self.commit(mine, "f.txt", "clean")
        p = self.run_in(mine, "git", "push", "--force", "origin", "main", "side")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("g.txt", p.stderr)
        self.assertEqual(self.tip(remote), theirs)


class Destination(Fixture):
    """What the push goes to is asked what it holds, and never another place in its stead."""

    def swapped(self, body):
        """A mirror that holds `body`, and a public remote whose address git swaps for the mirror's."""
        public, mirror = os.path.join(self.tmp, "public.git"), os.path.join(self.tmp, "mirror.git")
        for path in (public, mirror):
            self.git(self.tmp, "init", "-q", "--bare", "-b", "main", path)
        mine = self.repo("mine")
        self.commit(mine, "f.txt", body)
        self.git(mine, "push", "-q", mirror, "main")
        self.git(mine, "remote", "add", "origin", public)
        self.git(mine, "config", "url.%s.insteadOf" % mirror, public)
        self.guarded(mine)
        return public, mirror, mine

    def test_a_mirror_is_not_asked(self):
        public, mirror, mine = self.swapped("has hush-term in it")
        self.git(mine, "config", "url.%s.pushInsteadOf" % public, public)
        self.git(mine, "config", "--add", "url.%s.pushInsteadOf" % public, "short:")
        self.git(mine, "config", "remote.chained.url", "short:")
        for remote in ("origin", "chained"):
            with self.subTest(remote=remote):
                p = self.run_in(mine, "git", "push", remote, "main:refs/heads/new")
                self.assertNotEqual(p.returncode, 0, p.stderr)
                self.assertIn("hush-term", p.stderr)
                self.assertIn("`url.%s.insteadOf`, set in file:.git/config" % mirror, p.stderr)
                self.assertEqual(self.git(public, "for-each-ref"), "")

    def test_the_step_it_names_gets_a_clean_push_through(self):
        public, mirror, mine = self.swapped("an old hush-term")
        self.git(mine, "config", "url.%s.pushInsteadOf" % public, public)
        self.git(public, "fetch", "-q", mine, "main:main")
        sha = self.commit(mine, "g.txt", "clean")
        p = self.run_in(mine, "git", "push", "origin", "main:refs/heads/new")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("`url.%s.insteadOf`, set in file:.git/config" % mirror, p.stderr)
        self.git(mine, "config", "--unset", "url.%s.insteadOf" % mirror)
        p = self.run_in(mine, "git", "push", "origin", "main:refs/heads/new")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.tip(public, "refs/heads/new"), sha)

    def test_the_setting_it_names_is_the_one_git_uses_with_no_credential(self):
        mine = self.repo("mine")
        sha = self.commit(mine, "f.txt", "has hush-term in it")
        self.git(mine, "config", "url.https://wrong.example/.insteadOf", "https://pub")
        self.git(mine, "config", "url.https://user:made-up@right.example/.insteadOf", "https://public.example/")
        self.git(mine, "config", "url.https://also-wrong.example/.insteadOf", "https://public")
        url = "https://public.example/x"
        p = self.guard(mine, "pre-push", url, url, refs="refs/heads/n %s refs/heads/n %s\n" % (sha, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`url.https://right.example/.insteadOf`, set in file:", p.stderr)
        self.assertNotIn("made-up", p.stderr)
        self.git(mine, "config", "url.gcrypt::https://user:made-up@far.example/.insteadOf", url)
        p = self.guard(mine, "pre-push", url, url, refs="refs/heads/n %s refs/heads/n %s\n" % (sha, "0" * 40))
        self.assertIn("`url.<hidden>.insteadOf`", p.stderr)
        self.assertNotIn("made-up", p.stderr)

    def test_a_remotes_own_settings_are_used(self):
        public = os.path.join(self.tmp, "public.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", public)
        mine = self.repo("mine")
        self.commit(mine, "f.txt", "an old hush-term")
        self.git(mine, "push", "-q", public, "main")
        self.commit(mine, "g.txt", "clean")
        used = os.path.join(self.tmp, "used")
        self.script(os.path.join(self.tmp, "up"), '#!/bin/sh\n: >"%s"\nexec git-upload-pack "$@"\n' % used)
        self.git(mine, "remote", "add", "origin", public)
        self.git(mine, "config", "remote.origin.uploadpack", os.path.join(self.tmp, "up"))
        self.guarded(mine)
        p = self.run_in(mine, "git", "push", "origin", "main:refs/heads/new")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(used))

    def test_a_remote_named_like_an_option_is_asked_and_runs_nothing(self):
        public = os.path.join(self.tmp, "public.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", public)
        mine = self.repo("mine")
        old = self.commit(mine, "f.txt", "an old hush-term")
        self.git(mine, "push", "-q", public, "main")
        sha = self.commit(mine, "g.txt", "clean")
        ran = os.path.join(self.tmp, "ran")
        name = "--upload-pack=touch %s;" % ran
        self.git(mine, "config", "remote.%s.url" % name, public)
        self.assertNotEqual(old, sha)
        p = self.guard(mine, "pre-push", name, public, refs="refs/heads/n %s refs/heads/n %s\n" % (sha, "0" * 40))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertFalse(os.path.exists(ran))


class HiddenPlaces(Fixture):
    """Places in a push that a plain diff of its commits does not show. Each has an ordinary twin."""

    def setUp(self):
        super().setUp()
        self.remote = os.path.join(self.tmp, "remote.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", self.remote)
        self.mine = self.repo("mine")
        self.commit(self.mine, "f.txt", "one\ntwo\nthree")
        self.git(self.mine, "remote", "add", "origin", self.remote)
        self.git(self.mine, "push", "-q", "origin", "main")
        self.guarded(self.mine)

    def refused(self, *refs, word="hush-term"):
        p = self.run_in(self.mine, "git", "push", "origin", *refs)
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn(word, p.stderr)
        self.assertNotIn("internal error", p.stderr)
        return p

    def passes(self, *refs):
        p = self.run_in(self.mine, "git", "push", "origin", *refs)
        self.assertEqual(p.returncode, 0, p.stderr)

    def merged(self, resolution, extra=None):
        """Two branches that change the same line, and a merge that settles it with `resolution`."""
        self.git(self.mine, "checkout", "-q", "-b", "side")
        self.commit(self.mine, "f.txt", "one\nside\nthree")
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "f.txt", "one\nmain\nthree")
        self.git(self.mine, "push", "-q", "origin", "main", "side")
        self.run_in(self.mine, "git", "merge", "-q", "side")
        self.write(os.path.join(self.mine, "f.txt"), resolution)
        for name, body in (extra or {}).items():
            self.write(os.path.join(self.mine, name), body)
        self.git(self.mine, "add", "f.txt", *(extra or {}))
        self.git(self.mine, "commit", "-q", "-m", "merge side")

    def test_a_word_added_only_in_a_merge_is_refused(self):
        self.merged("one\nside and main\nhas hush-term\nthree\n")
        self.assertIn("f.txt", self.refused("main").stderr)

    def test_the_line_number_in_a_merge_is_the_files_own(self):
        self.merged("one\nside and main\nhas hush-term\nthree\n")
        self.assertRegex(self.refused("main").stderr, r"f\.txt @[0-9a-f]+:3:")

    def test_a_file_added_only_in_a_merge_is_read(self):
        self.merged("one\nboth\nthree\n", {"new.txt": "has hush-term\n"})
        self.assertIn("new.txt", self.refused("main").stderr)

    def test_a_word_after_a_nul_that_only_a_merge_adds_is_refused(self):
        """Git's combined diff cuts a line at its first NUL."""
        self.commit(self.mine, ".gitattributes", "*.log diff")
        self.merged("one\nboth\nthree\n", {"a.log": "clean\nx\0y hush-term\n\0ZZQ-7\n"})
        said = self.refused("main").stderr
        self.assertRegex(said, r"a\.log @[0-9a-f]+:2:")
        self.assertRegex(said, r"a\.log @[0-9a-f]+:3:")

    def test_a_word_after_a_nul_far_into_a_file_that_a_merge_settles_is_refused(self):
        """Git calls a file text when its first 8000 bytes hold no NUL. The real binary file beside it
        makes the guard ask git a second time."""
        self.merged("one\nboth\n" + "clean\n" * 2000 + "x\0y hush-term\n", {"p.png": "PNG\0"})
        self.assertRegex(self.refused("main").stderr, r"f\.txt @[0-9a-f]+:2003:")

    def test_an_old_word_after_a_nul_passes_in_a_merge_that_changes_another_line(self):
        self.commit(self.mine, ".gitattributes", "*.txt diff")
        old = "\nx\0y hush-term"
        self.commit(self.mine, "f.txt", "one\ntwo\nthree" + old)
        self.git(self.mine, "push", "-q", "--no-verify", "origin", "main")
        self.git(self.mine, "checkout", "-q", "-b", "side")
        self.commit(self.mine, "f.txt", "one\nside\nthree" + old)
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "f.txt", "one\nmain\nthree" + old)
        self.run_in(self.mine, "git", "merge", "-q", "side")
        self.commit(self.mine, "f.txt", "one\nboth\nthree" + old)
        self.assertEqual(len(self.git(self.mine, "log", "-1", "--format=%P").split()), 2)
        self.passes("main")

    def under_a_removed_line(self, kept, added, tail=""):
        """A merge that drops the line above `kept` and settles the line below it as `added`. Git hangs the
        dropped line on `kept`, and counts from there."""
        def body(*lines):
            return "\n".join(lines) + "\n" + tail
        self.commit(self.mine, "f.txt", body("gone", kept, "zero"))
        self.git(self.mine, "push", "-q", "--no-verify", "origin", "main")
        self.git(self.mine, "checkout", "-q", "-B", "side")
        self.commit(self.mine, "f.txt", body("gone", kept, "one"))
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "f.txt", body("gone", kept, "two"))
        self.run_in(self.mine, "git", "merge", "-q", "side")
        self.commit(self.mine, "f.txt", body(kept, added))
        self.assertEqual(len(self.git(self.mine, "log", "-1", "--format=%P").split()), 2)

    def test_a_word_that_a_merge_adds_under_a_removed_line_is_refused(self):
        self.commit(self.mine, ".gitattributes", "*.txt diff")
        for tail in ("", "x\0y\n"):
            for added in ("has hush-term", "x\0y hush-term", "x\0y hush-term\r"):
                with self.subTest(added=added, tail=tail):
                    self.under_a_removed_line("keep", added, tail)
                    self.assertRegex(self.refused("main").stderr, r"f\.txt @[0-9a-f]+:2:")

    def test_an_old_word_under_a_line_that_a_merge_removes_passes(self):
        self.under_a_removed_line("an old hush-term", "clean", "clean\n" * 2000 + "x\0y\n")
        self.passes("main")

    def test_the_line_number_counts_a_blank_line_that_git_shows_empty(self):
        self.git(self.mine, "config", "diff.suppressBlankEmpty", "true")
        self.commit(self.mine, "f.txt", "a\n\nzero")
        self.commit(self.mine, "f.txt", "a\n\nhas hush-term")
        self.assertRegex(self.refused("main").stderr, r"f\.txt @[0-9a-f]+:3:")

    def test_a_line_that_is_not_the_one_git_showed_is_an_error(self):
        loader = importlib.machinery.SourceFileLoader("leak_guard", GUARD)
        guard = importlib.util.module_from_spec(importlib.util.spec_from_loader("leak_guard", loader))
        loader.exec_module(guard)
        self.commit(self.mine, "f.txt", "one\nx\0y")
        blob = self.git(self.mine, "rev-parse", "HEAD:f.txt")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.mine)
        recs = [(2, b"x")]
        guard.past_the_nul([(recs, blob)])
        self.assertEqual(recs, [(2, b"x\0y")])
        for number in (1, 9):
            with self.assertRaises(ValueError):
                guard.past_the_nul([([(number, b"x")], blob)])

    def test_a_merge_of_three_branches_is_read(self):
        for name in ("a", "b"):
            self.git(self.mine, "checkout", "-q", "-b", name, "main")
            self.commit(self.mine, name + ".txt", "clean")
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "c.txt", "clean")
        self.git(self.mine, "merge", "-q", "--no-commit", "a", "b")
        self.write(os.path.join(self.mine, "f.txt"), "one\nhas hush-term\nthree\n")
        self.git(self.mine, "add", "f.txt")
        self.git(self.mine, "commit", "-q", "-m", "merge both")
        self.refused("main")

    def test_an_ordinary_merge_passes_though_both_sides_hold_an_old_word(self):
        self.commit(self.mine, "f.txt", "an old hush-term\n1\n2\n3\nend")
        self.git(self.mine, "push", "-q", "--no-verify", "origin", "main")
        self.git(self.mine, "checkout", "-q", "-b", "side")
        self.commit(self.mine, "f.txt", "an old hush-term\n1\n2\n3\nend of side")
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "f.txt", "top\nan old hush-term\n1\n2\n3\nend")
        self.git(self.mine, "merge", "-q", "--no-edit", "side")
        self.passes("main")

    def test_a_settled_conflict_passes(self):
        self.merged("one\nside and main\nthree\n")
        self.passes("main")

    def test_a_word_in_a_tags_message_is_refused(self):
        self.git(self.mine, "tag", "-a", "v1", "-m", "about hush-term")
        self.refused("v1")

    def test_a_marker_in_the_message_of_a_tag_of_a_tag_is_refused(self):
        self.git(self.mine, "tag", "-a", "inner", "-m", "about ZZQ-4")
        self.git(self.mine, "tag", "-a", "outer", "-m", "clean", "inner")
        self.refused("outer", word="ZZQ-4")

    def test_an_ordinary_tag_passes_and_so_does_its_move(self):
        self.git(self.mine, "tag", "-a", "v1", "-m", "a release")
        self.git(self.mine, "tag", "light")
        self.passes("v1", "light")
        self.commit(self.mine, "g.txt", "clean")
        self.git(self.mine, "tag", "-f", "-a", "v1", "-m", "a later release")
        self.passes("--force", "v1")

    def test_the_name_of_who_tagged_is_not_judged(self):
        self.git(self.mine, "config", "user.name", "hush-term")
        self.git(self.mine, "tag", "-a", "v1", "-m", "a release")
        self.passes("v1")

    def test_a_tag_that_points_at_a_file_or_a_folder_is_read(self):
        self.write(os.path.join(self.tmp, "loose"), "has hush-term\n")
        blob = self.git(self.mine, "hash-object", "-w", os.path.join(self.tmp, "loose"))
        p = subprocess.run(["git", "mktree"], cwd=self.mine, env=self.env, capture_output=True, text=True,
                           input="100644 blob %s\tin.txt\n" % blob)
        self.git(self.mine, "tag", "file", blob)
        self.git(self.mine, "tag", "folder", p.stdout.strip())
        self.git(self.mine, "tag", "-a", "noted", "-m", "clean", blob)
        for name in ("file", "folder", "noted"):
            with self.subTest(tag=name):
                self.refused(name)

    def test_a_tag_that_points_at_a_clean_file_passes_and_moves(self):
        for body in ("clean", "clean too"):
            self.write(os.path.join(self.tmp, "loose"), body)
            blob = self.git(self.mine, "hash-object", "-w", os.path.join(self.tmp, "loose"))
            self.git(self.mine, "tag", "-f", "file", blob)
            self.passes("--force", "file")

    def test_a_new_branch_passes_where_the_remote_holds_a_tag_of_a_file(self):
        self.git(self.mine, "tag", "file", "HEAD:f.txt")
        self.git(self.mine, "tag", "folder", "HEAD^{tree}")
        self.git(self.mine, "tag", "-a", "noted", "-m", "clean", "HEAD:f.txt")
        self.passes("file", "folder", "noted")
        self.commit(self.mine, "g.txt", "clean")
        self.passes("main:refs/heads/new")
        self.commit(self.mine, "g.txt", "has hush-term")
        self.refused("main:refs/heads/newer")

    def test_a_text_file_marked_binary_is_read(self):
        for attribute in ("binary", "-diff"):
            with self.subTest(attribute=attribute):
                self.commit(self.mine, ".gitattributes", "*.dat " + attribute)
                self.commit(self.mine, "x.dat", "has hush-term " + attribute)
                self.assertIn("x.dat", self.refused("main").stderr)

    def test_a_text_file_marked_binary_by_the_users_own_file_is_read(self):
        self.write(os.path.join(self.tmp, "attributes"), "*.dat binary\n")
        self.git(self.mine, "config", "core.attributesFile", os.path.join(self.tmp, "attributes"))
        self.commit(self.mine, "x.dat", "has hush-term")
        self.refused("main")

    def test_a_text_file_that_was_binary_before_is_read(self):
        with open(os.path.join(self.mine, "u.txt"), "wb") as fh:
            fh.write("clean\n".encode("utf-16"))
        self.git(self.mine, "add", "u.txt")
        self.git(self.mine, "commit", "-q", "-m", "wide")
        self.passes("main")
        self.commit(self.mine, "u.txt", "clean\nhas hush-term")
        self.assertRegex(self.refused("main").stderr, r"u\.txt @[0-9a-f]+:2:")

    def test_no_setting_hides_a_text_file(self):
        self.commit(self.mine, "a dir é.dat", "clean")
        self.git(self.mine, "push", "-q", "origin", "main")
        self.commit(self.mine, "a dir é.dat", "has hush-term")
        mark = os.path.join(self.tmp, "attributes")
        self.write(mark, "*.dat binary\n")
        own = os.path.join(self.mine, ".git", "info", "attributes")
        os.makedirs(os.path.dirname(own), exist_ok=True)
        for setting in ("core.attributesFile=" + mark, "diff.default.binary=true", "core.bigFileThreshold=5",
                        None):
            with self.subTest(setting=setting):
                if setting is None:
                    self.write(own, "*.dat binary\n")
                p = self.run_in(self.mine, "git", *(["-c", setting] if setting else []), "push", "origin",
                                "main")
                self.assertNotEqual(p.returncode, 0, p.stderr)
                self.assertRegex(p.stderr, r"a dir .*dat @.*sensitive: hush-term")

    def test_the_commit_hook_reads_a_text_file_marked_binary(self):
        self.commit(self.mine, ".gitattributes", "*.dat binary")
        self.commit(self.mine, "x.dat", "an old ZZQ-1")
        self.write(os.path.join(self.mine, "x.dat"), "an old ZZQ-1\nclean\n")
        self.git(self.mine, "add", "x.dat")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.write(os.path.join(self.mine, "x.dat"), "an old ZZQ-1\nhas ZZQ-2\n")
        self.git(self.mine, "add", "x.dat")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("ZZQ-2", p.stderr)
        self.assertNotIn("ZZQ-1", p.stderr)

    def test_the_message_of_a_signed_tag_inside_a_merge_is_read(self):
        self.git(self.mine, "checkout", "-q", "-b", "side")
        side = self.commit(self.mine, "side.txt", "clean")
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "g.txt", "clean")
        self.git(self.mine, "push", "-q", "origin", "main", "side")
        for name, word in (("kept", "clean"), ("bad", "has hush-term")):
            raw = ("object %s\ntype commit\ntag %s\ntagger t <t@example.test> 1700000000 +0000\n\n%s\n"
                   "-----BEGIN SSH SIGNATURE-----\nmade up\n-----END SSH SIGNATURE-----\n" % (side, name, word))
            p = subprocess.run(["git", "hash-object", "-t", "tag", "-w", "--stdin"], cwd=self.mine, env=self.env,
                               input=raw, capture_output=True, text=True)
            self.git(self.mine, "update-ref", "refs/tags/" + name, p.stdout.strip())
        base = self.git(self.mine, "rev-parse", "HEAD")
        self.git(self.mine, "merge", "-q", "--no-ff", "-m", "clean", "kept")
        self.passes("main:refs/heads/one")
        self.git(self.mine, "reset", "-q", "--hard", base)
        self.git(self.mine, "merge", "-q", "--no-ff", "-m", "clean", "bad")
        self.assertIn("mergetag", self.git(self.mine, "cat-file", "commit", "HEAD"))
        self.refused("main:refs/heads/two")

    def test_a_submodule_is_never_taken_for_a_missing_file(self):
        inner = self.repo("inner")
        for n in range(2):
            self.commit(inner, "i.txt", "clean %d" % n)
            self.git(self.mine, "update-index", "--add", "--cacheinfo",
                     "160000," + self.git(inner, "rev-parse", "HEAD") + ",sub")
            self.git(self.mine, "commit", "-q", "-m", "a submodule")
            p = self.run_in(self.mine, "git", "-c", "diff.default.binary=true", "push", "origin", "main")
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_a_file_that_git_calls_binary_and_cannot_read_is_refused(self):
        self.commit(self.mine, "x.dat", "clean")
        self.git(self.mine, "push", "-q", "--no-verify", "origin", "main:refs/heads/elsewhere")
        self.drop(self.mine, self.git(self.mine, "rev-parse", "HEAD:x.dat"))
        refs = "refs/heads/n %s refs/heads/n %s\n" % (self.git(self.mine, "rev-parse", "HEAD"),
                                                      self.git(self.mine, "rev-parse", "HEAD~1"))
        self.git(self.mine, "config", "diff.default.binary", "true")
        p = self.guard(self.mine, "pre-push", "origin", self.remote, refs=refs)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git cat-file` failed", p.stderr)
        self.git(self.mine, "reset", "-q", "--soft", "HEAD~1")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("what is staged could not be read in full", p.stderr)
        self.assertNotIn("internal error", p.stderr)

    def test_the_step_that_a_commit_refusal_names_mends_it(self):
        self.git(self.mine, "config", "diff.default.binary", "true")
        folder = os.path.join(self.mine, "a dir")
        os.makedirs(folder)
        self.write(os.path.join(folder, "it's.dat"), "clean\n")
        self.git(self.mine, "add", "a dir/it's.dat")
        os.utime(os.path.join(folder, "it's.dat"), (1, 1))      # so that git sees the file as up to date
        self.git(self.mine, "add", "a dir/it's.dat")
        self.drop(self.mine, self.git(self.mine, "rev-parse", ":a dir/it's.dat"))
        p = self.guard(folder, "pre-commit")
        self.assertEqual(p.returncode, 1, p.stderr)
        step = [l for l in p.stderr.splitlines() if "hash-object" in l]
        self.assertEqual(len(step), 1, p.stderr)
        done = self.run_in(folder, "sh", "-c", step[0])
        self.assertEqual(done.returncode, 0, done.stderr)
        p = self.guard(folder, "pre-commit")
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_a_missing_older_version_does_not_stop_a_commit(self):
        self.commit(self.mine, ".gitattributes", "*.dat binary")
        self.commit(self.mine, "x.dat", "clean")
        old = self.git(self.mine, "rev-parse", "HEAD:x.dat")
        for body, code in (("clean too", 0), ("has hush-term", 1)):
            with self.subTest(body=body):
                self.write(os.path.join(self.mine, "x.dat"), body + "\n")
                self.git(self.mine, "add", "x.dat")
                if not code:
                    self.drop(self.mine, old)
                p = self.guard(self.mine, "pre-commit")
                self.assertEqual((p.returncode, "x.dat:1:  sensitive: hush-term" in p.stderr), (code, bool(code)), p.stderr)

    def test_a_file_with_a_nul_that_an_attribute_calls_text_is_read(self):
        self.commit(self.mine, ".gitattributes", "*.log diff")
        self.passes("main")
        for name, body in (("a.log", b"x\0y\nhas hush-term\n"), ("p.png", b"\x89PNG\0")):
            with open(os.path.join(self.mine, name), "wb") as fh:
                fh.write(body)
            self.git(self.mine, "add", name)
            p = self.guard(self.mine, "pre-commit")     # alone, then beside a real binary file
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn("a.log", p.stderr)
        self.git(self.mine, "commit", "-q", "-m", "a log")
        self.assertRegex(self.refused("main").stderr, r"a\.log @[0-9a-f]+:2:")

    def test_a_file_that_git_shows_is_read_once_and_only_where_it_is_new(self):
        """Beside a binary file, for which git is asked a second time."""
        self.commit(self.mine, ".gitattributes", "*.log diff")
        with open(os.path.join(self.mine, "a.log"), "wb") as fh:
            fh.write(b"an old ZZQ-1\n\0\n")
        with open(os.path.join(self.mine, "p.png"), "wb") as fh:
            fh.write(b"\x89PNG\0")
        self.git(self.mine, "add", "a.log")
        self.git(self.mine, "commit", "-q", "-m", "a log")
        self.write(os.path.join(self.mine, "a.log"), "an old ZZQ-1\nhas ZZQ-2\n")
        self.write(os.path.join(self.mine, "b.txt"), "has ZZQ-3\n")
        self.git(self.mine, "add", "a.log", "b.txt", "p.png")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual([p.stderr.count(word) for word in ("ZZQ-1", "ZZQ-2", "ZZQ-3")], [0, 1, 1], p.stderr)

    def test_a_change_that_only_removes_lines_adds_none(self):
        """Git shows it as text by its attribute, and not when asked again: its old version has a NUL."""
        self.commit(self.mine, ".gitattributes", "*.log diff")
        for name, body in (("a.log", b"an old ZZQ-1\n\0\n"), ("p.png", b"\x89PNG\0")):
            with open(os.path.join(self.mine, name), "wb") as fh:
                fh.write(body)
        self.git(self.mine, "add", "a.log")
        self.git(self.mine, "commit", "-q", "-m", "a log")
        self.write(os.path.join(self.mine, "a.log"), "an old ZZQ-1\n")
        self.git(self.mine, "add", "a.log", "p.png")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_a_range_asks_nothing_for_each_file_that_a_merge_brings(self):
        base = self.git(self.mine, "rev-parse", "HEAD")
        self.git(self.mine, "checkout", "-q", "-b", "side")
        for n in range(5):
            with open(os.path.join(self.mine, "p%d.png" % n), "wb") as fh:
                fh.write(b"\x89PNG\0%d" % n)
            self.git(self.mine, "add", "p%d.png" % n)
        self.git(self.mine, "commit", "-q", "-m", "pictures")
        self.git(self.mine, "checkout", "-q", "main")
        self.commit(self.mine, "g.txt", "clean")
        self.git(self.mine, "merge", "-q", "--no-edit", "side")
        p = self.guard(self.mine, "range", base, "HEAD", env=self.failing("ls-tree"))
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_a_submodules_own_files_are_not_read(self):
        inner = self.repo("mine/sub")
        first = self.commit(inner, "i.txt", "clean")
        with open(os.path.join(inner, "p.png"), "wb") as fh:
            fh.write(b"\x89PNG\0")
        self.git(inner, "add", "p.png")
        self.git(inner, "commit", "-q", "-m", "a picture")
        self.git(self.mine, "config", "diff.submodule", "diff")
        self.git(self.mine, "update-index", "--add", "--cacheinfo", "160000," + first + ",sub")
        self.git(self.mine, "commit", "-q", "-m", "a submodule")
        self.git(self.mine, "add", "sub")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_a_file_whose_id_ends_as_a_submodules_mode_does_is_read(self):
        self.commit(self.mine, "x.dat", "has hush-term 5408619")
        self.assertTrue(self.git(self.mine, "rev-parse", "HEAD:x.dat").endswith("160000"))
        self.git(self.mine, "config", "diff.default.binary", "true")
        self.refused("main")

    def test_a_file_after_a_submodule_is_read(self):
        self.git(self.mine, "config", "diff.default.binary", "true")
        self.write(os.path.join(self.mine, "z.dat"), "has hush-term\n")
        self.git(self.mine, "add", "z.dat")
        self.git(self.mine, "update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",asub")
        self.git(self.mine, "commit", "-q", "-m", "both")
        self.assertIn("z.dat", self.refused("main").stderr)

    def test_a_merge_that_settles_a_submodule_passes_and_its_files_are_read(self):
        """Git doesn't say that it is a submodule when every side has one there."""
        base = self.git(self.mine, "rev-parse", "HEAD")

        def made(digit, body, *parents):
            self.write(os.path.join(self.mine, "z.dat"), body)
            self.git(self.mine, "add", "z.dat")
            self.git(self.mine, "update-index", "--add", "--cacheinfo", "160000,%s,:(glob)sub" % (digit * 40))
            return self.git(self.mine, "commit-tree", self.git(self.mine, "write-tree"), "-m", "clean",
                            *[a for p in parents for a in ("-p", p)])

        one, two = made("1", "one\n", base), made("2", "two\n", base)
        for binary in ("false", "true"):
            with self.subTest(binary=binary):
                self.git(self.mine, "config", "diff.default.binary", binary)
                self.passes(made("3", "both\n", one, two) + ":refs/heads/clean-" + binary)
                self.assertIn("z.dat", self.refused(made("3", "has hush-term\n", one, two) + ":refs/heads/bad-" + binary).stderr)

    def test_a_text_conversion_hides_nothing_from_the_commit_hook(self):
        self.commit(self.mine, ".gitattributes", "*.dat diff=shout")
        self.git(self.mine, "config", "diff.shout.textconv", "echo nothing here #")
        self.write(os.path.join(self.mine, "x.dat"), "has hush-term\n")
        self.git(self.mine, "add", "x.dat")
        p = self.guard(self.mine, "pre-commit")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("hush-term", p.stderr)

    def test_a_tagged_folder_is_read_though_git_calls_its_file_binary(self):
        self.commit(self.mine, "x.dat", "has hush-term")
        self.git(self.mine, "config", "diff.default.binary", "true")
        self.git(self.mine, "tag", "folder", "HEAD^{tree}")
        self.refused("folder")

    def test_a_tags_own_name_is_read(self):
        self.git(self.mine, "tag", "-a", "hush-term", "-m", "clean")
        self.git(self.mine, "update-ref", "refs/tags/v1", "refs/tags/hush-term")
        self.refused("v1")

    def test_a_repository_with_long_ids_is_read_the_same_way(self):
        remote, mine = os.path.join(self.tmp, "long.git"), os.path.join(self.tmp, "long")
        self.git(self.tmp, "init", "-q", "--bare", "--object-format=sha256", "-b", "main", remote)
        self.git(self.tmp, "init", "-q", "--object-format=sha256", "-b", "main", mine)
        for key, value in (("user.email", "t@example.test"), ("user.name", "t"), ("remote.origin.url", remote)):
            self.git(mine, "config", key, value)
        self.guarded(mine)
        self.mine = mine
        self.commit(mine, ".gitattributes", "*.dat binary")
        self.passes("main")
        self.commit(mine, "x.dat", "has hush-term")
        self.git(mine, "tag", "folder", "HEAD^{tree}")
        self.refused("main")
        self.refused("folder")

    def test_a_real_binary_file_passes(self):
        """By its content, and by what it holds: a match in one is noise."""
        with open(os.path.join(self.mine, "x.png"), "wb") as fh:
            fh.write(b"\x89PNG" + b"x" * 7000 + b"\n hush-term \n" + bytes(range(256)))
        self.git(self.mine, "add", "x.png")
        self.git(self.mine, "commit", "-q", "-m", "a picture")
        self.git(self.mine, "tag", "picture", "HEAD:x.png")
        self.passes("main", "picture")

    def test_a_commit_that_a_replacement_hides_is_read(self):
        good = self.commit(self.mine, "g.txt", "clean")
        self.git(self.mine, "reset", "-q", "--hard", "HEAD~1")
        bad = self.commit(self.mine, "g.txt", "has hush-term")
        self.git(self.mine, "replace", bad, good)
        self.refused("main")

    def test_an_ignored_file_that_git_calls_binary_is_not_opened(self):
        """Its content is gone, so opening it would refuse. The twin beside it, not ignored, is refused."""
        before = self.git(self.mine, "rev-parse", "HEAD")
        self.git(self.mine, "config", "diff.default.binary", "true")
        for name, code in (("LICENSE", 0), ("x.dat", 1)):
            with self.subTest(name=name):
                self.commit(self.mine, name, "has hush-term in " + name)
                self.drop(self.mine, self.git(self.mine, "rev-parse", "HEAD:" + name))
                refs = "refs/heads/n %s refs/heads/n %s\n" % (self.git(self.mine, "rev-parse", "HEAD"), before)
                p = self.guard(self.mine, "pre-push", "origin", self.remote, refs=refs)
                self.assertEqual((p.returncode, "`git cat-file` failed" in p.stderr), (code, bool(code)), p.stderr)
                self.git(self.mine, "reset", "-q", "--soft", before)
                p = self.guard(self.mine, "pre-commit")
                self.assertEqual((p.returncode, "`git cat-file` failed" in p.stderr), (code, bool(code)), p.stderr)
                self.git(self.mine, "rm", "-q", "--cached", name)

    def test_a_commit_that_a_graft_hides_is_read(self):
        base = self.git(self.mine, "rev-parse", "HEAD")
        self.commit(self.mine, "g.txt", "has hush-term")
        tip = self.commit(self.mine, "g.txt", "clean")
        os.makedirs(os.path.join(self.mine, ".git", "info"), exist_ok=True)
        self.write(os.path.join(self.mine, ".git", "info", "grafts"), "%s %s\n" % (tip, base))
        self.refused("main")


class UnreadableRange(Fixture):
    """The old tip is known, and git still cannot read the range."""

    def setUp(self):
        super().setUp()
        self.mine = self.repo("mine")
        self.shas = [self.commit(self.mine, "f.txt", "clean %d" % n) for n in range(4)]
        self.refs = "refs/heads/main %s refs/heads/main %s\n" % (self.shas[3], self.shas[0])

    def push(self, refs=None, env=None):
        return self.guard(self.mine, "pre-push", "origin", "https://public.example/x",
                          refs=refs or self.refs, env=env)

    def refused(self, p, call):
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git %s` failed" % call, p.stderr)
        self.assertNotIn("internal error", p.stderr)

    def test_the_same_range_passes_whole(self):
        p = self.push()
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_a_missing_commit_is_refused(self):
        self.drop(self.mine, self.shas[1])
        p = self.push()
        self.refused(p, "rev-list")
        self.assertIn("git fsck", p.stderr)

    def mended_by_its_step(self, spec, kind, *command):
        """In a copy of the clone, take away or damage an object that the remote still holds, on a branch
        that a clone of one branch would not fetch, and take the step that the refusal names."""
        sha = self.git(self.mine, "rev-parse", spec)
        case = tempfile.mkdtemp(dir=self.tmp)
        remote, fresh, broken = (os.path.join(case, n) for n in ("remote.git", "fresh", "broken"))
        self.git(self.tmp, "clone", "-q", "--bare", "--no-local", self.mine, remote)
        self.git(remote, "branch", "-m", "main", "elsewhere")
        self.git(remote, "branch", "main", self.shas[0])
        shutil.copytree(self.mine, broken)
        self.git(broken, "remote", "add", "origin", remote)
        self.drop(broken, sha)
        if kind != "missing":
            self.write(os.path.join(broken, ".git", "objects", sha[:2], sha[2:]),
                       "junk" if kind == "damaged" else "")
        p = self.run_in(broken, *command)
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("GIT_ALTERNATE_OBJECT_DIRECTORIES=<new folder>/.git/objects", p.stderr)
        self.git(self.tmp, "clone", "-q", "--no-local", remote, fresh)
        p = self.run_in(broken, *command,
                        env=dict(self.env, GIT_ALTERNATE_OBJECT_DIRECTORIES=fresh + "/.git/objects"))
        self.assertEqual(p.returncode, 0, p.stderr)
        return remote

    def test_the_step_it_names_mends_a_clone(self):
        """A missing commit is not here: git's own look at the two tips stops that push before a hook runs."""
        self.guarded(self.mine)
        for kind in ("missing", "damaged", "empty"):
            for spec in (self.shas[2] + ":f.txt", self.shas[2] + "^{tree}"):
                with self.subTest(kind=kind, spec=spec):
                    remote = self.mended_by_its_step(spec, kind, "git", "push", "origin", "main")
                    self.assertEqual(self.tip(remote), self.shas[3])

    def test_the_step_it_names_mends_a_range(self):
        for kind in ("missing", "damaged", "empty"):
            with self.subTest(kind=kind):
                self.mended_by_its_step(self.shas[1], kind, sys.executable, GUARD, "range", self.shas[0],
                                        self.shas[3])

    def test_an_unreadable_ref_hides_no_finding_in_the_next(self):
        self.git(self.mine, "checkout", "-q", "--orphan", "side")
        bad = self.commit(self.mine, "g.txt", "has hush-term in it")
        self.drop(self.mine, self.shas[1])
        p = self.push(refs=self.refs + "refs/heads/side %s refs/heads/side %s\n" % (bad, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git rev-list` failed", p.stderr)
        self.assertIn("g.txt", p.stderr)

    def test_a_missing_commit_that_a_commit_graph_lists_is_refused(self):
        self.git(self.mine, "commit-graph", "write", "--reachable")
        self.drop(self.mine, self.shas[1])
        p = self.push()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("could not be read in full", p.stderr)

    def test_a_missing_blob_is_refused(self):
        self.drop(self.mine, self.git(self.mine, "rev-parse", self.shas[2] + ":f.txt"))
        self.refused(self.push(), "diff-tree")

    def test_a_missing_commit_on_a_new_branch_is_refused(self):
        self.drop(self.mine, self.shas[1])
        refs = "refs/heads/new %s refs/heads/new %s\n" % (self.shas[3], "0" * 40)
        self.refused(self.push(refs=refs), "rev-list")

    def test_each_failing_call_is_refused_and_named(self):
        for call in ("rev-list", "diff-tree", "log"):
            with self.subTest(call=call):
                p = self.push(env=self.failing(call))
                self.refused(p, call)
                self.assertIn("exit 71", p.stderr)
                self.assertIn("made-up fault", p.stderr)

    def test_warn_mode_reports_and_lets_it_through(self):
        with open(os.path.join(self.tmp, ".dotlocal", "git-leak-policy"), "a", encoding="utf-8") as fh:
            fh.write("mode=warn\n")
        self.drop(self.mine, self.shas[1])
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("`git rev-list` failed", p.stderr)

    def test_a_range_with_an_unknown_base_is_refused(self):
        self.refused(self.guard(self.mine, "range", "1" * 40, self.shas[3]), "rev-list")

    def test_a_range_with_a_missing_blob_is_refused(self):
        self.drop(self.mine, self.git(self.mine, "rev-parse", self.shas[2] + ":f.txt"))
        self.refused(self.guard(self.mine, "range", self.shas[0], self.shas[3]), "diff-tree")

    def test_a_range_whose_messages_cannot_be_read_is_refused(self):
        self.refused(self.guard(self.mine, "range", self.shas[0], self.shas[3], env=self.failing("log")),
                     "log")

    def test_the_commit_hook_refuses_a_failing_diff(self):
        self.write(os.path.join(self.mine, "f.txt"), "has hush-term in it\n")
        self.git(self.mine, "add", "f.txt")
        p = self.guard(self.mine, "pre-commit", env=self.failing("diff"))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("refused", p.stderr)


class FallbackHook(Fixture):
    """The hook in the base's own clone, for a domain that supplies no patterns."""

    def setUp(self):
        super().setUp()
        self.script(os.path.join(self.hooks, "pre-push"), fallback_hook())
        self.remote = os.path.join(self.tmp, "remote.git")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", self.remote)
        self.mine = self.repo("mine")
        self.guarded(self.mine)

    def push(self, env=None):
        return self.run_in(self.mine, "git", "push", self.remote, "main", env=env)

    def nothing_arrived(self):
        self.assertEqual(self.git(self.remote, "for-each-ref"), "")

    def test_a_clean_push_goes_through(self):
        sha = self.commit(self.mine, "f.txt", "clean")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("content leak", p.stderr)
        self.assertNotIn("hint:", p.stderr)
        self.assertEqual(self.tip(self.remote), sha)

    def test_a_private_key_is_refused(self):
        self.commit(self.mine, "k.txt", KEY_LINE)
        p = self.push()
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("k.txt", p.stderr)
        self.nothing_arrived()

    def test_the_private_address_is_refused(self):
        self.commit(self.mine, "u.txt", "at " + OVERLAY_URL)
        p = self.push()
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("u.txt", p.stderr)
        self.nothing_arrived()

    def test_a_failing_search_is_refused(self):
        # Run as git runs it, but not by git, which would put its own git first on PATH.
        sha = self.commit(self.mine, "f.txt", "clean")
        p = subprocess.run([os.path.join(self.hooks, "pre-push"), "origin", self.remote], cwd=self.mine,
                           env=self.failing("grep"), capture_output=True, text=True,
                           input="refs/heads/main %s refs/heads/main %s\n" % (sha, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git grep` failed", p.stderr)

    def test_a_file_that_cannot_be_searched_is_refused(self):
        """`git grep` prints an error for it and exits 1, as it does for no match."""
        sha = self.commit(self.mine, "k.txt", KEY_LINE)
        self.drop(self.mine, self.git(self.mine, "rev-parse", "HEAD:k.txt"))
        p = subprocess.run([os.path.join(self.hooks, "pre-push"), "origin", self.remote], cwd=self.mine,
                           env=self.env, capture_output=True, text=True,
                           input="refs/heads/main %s refs/heads/main %s\n" % (sha, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git grep` failed", p.stderr)

    def test_a_key_that_a_later_commit_removes_is_refused(self):
        self.commit(self.mine, "f.txt", "clean")
        self.git(self.mine, "push", "-q", self.remote, "main")
        before = self.tip(self.remote)
        self.commit(self.mine, "k.txt", KEY_LINE)
        self.commit(self.mine, "k.txt", "clean")
        for ref in ("main", "main:refs/heads/new"):
            with self.subTest(ref=ref):
                p = self.run_in(self.mine, "git", "push", self.remote, ref)
                self.assertNotEqual(p.returncode, 0, p.stderr)
                self.assertIn("k.txt", p.stderr)
        self.assertEqual(self.git(self.remote, "for-each-ref", "--format=%(objectname)"), before)

    def test_removing_a_key_that_is_there_already_goes_through(self):
        self.commit(self.mine, "k.txt", KEY_LINE)
        self.git(self.mine, "push", "-q", "--no-verify", self.remote, "main")
        sha = self.commit(self.mine, "k.txt", "clean")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.tip(self.remote), sha)

    def test_a_key_in_a_file_marked_binary_is_refused(self):
        self.commit(self.mine, ".gitattributes", "*.dat binary")
        self.commit(self.mine, "k.dat", KEY_LINE)
        self.assertNotEqual(self.push().returncode, 0)
        self.nothing_arrived()

    def merged_then_removed(self, sides, name="k.txt", body=KEY_LINE + "\n"):
        """A merge that itself adds `body`, and a commit that takes it out again."""
        self.commit(self.mine, "f.txt", "clean, for %d sides" % sides)
        self.git(self.mine, "push", "-q", "--no-verify", self.remote, "main")
        tree, main = self.git(self.mine, "rev-parse", "HEAD^{tree}"), self.git(self.mine, "rev-parse", "HEAD")
        parents = [self.git(self.mine, "commit-tree", tree, "-p", main, "-m", "side %d" % n) for n in range(sides)]
        self.write(os.path.join(self.mine, name), body)
        self.git(self.mine, "add", name)
        merge = self.git(self.mine, "commit-tree", self.git(self.mine, "write-tree"), "-m", "merge",
                         *[a for p in parents for a in ("-p", p)])
        self.git(self.mine, "reset", "-q", "--hard", merge)
        self.git(self.mine, "rm", "-q", name)
        self.git(self.mine, "commit", "-q", "-m", "gone")

    def test_a_key_that_only_a_merge_held_is_refused(self):
        for sides in (2, 40):
            with self.subTest(sides=sides):
                self.merged_then_removed(sides)
                p = self.push()
                self.assertNotEqual(p.returncode, 0, p.stderr)
                self.assertIn("k.txt", p.stderr)

    def test_a_key_that_only_a_merge_held_in_a_file_marked_binary_is_refused(self):
        self.commit(self.mine, ".gitattributes", "*.dat binary")
        self.merged_then_removed(2, "k.dat")
        self.assertNotEqual(self.push().returncode, 0)

    def test_the_address_that_a_later_commit_removes_is_refused(self):
        self.merged_then_removed(2, "u.txt", "at " + OVERLAY_URL + "\n")
        p = self.push()
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("u.txt", p.stderr)

    def test_a_key_that_a_replacement_hides_is_refused(self):
        good = self.commit(self.mine, "k.txt", "clean")
        self.git(self.mine, "reset", "-q", "--soft", good)
        self.git(self.mine, "commit", "-q", "--amend", "-m", "the other")
        self.write(os.path.join(self.mine, "k.txt"), KEY_LINE + "\n")
        self.git(self.mine, "add", "k.txt")
        self.git(self.mine, "commit", "-q", "--amend", "-m", "bad")
        self.git(self.mine, "replace", "HEAD", good)
        self.assertNotEqual(self.push().returncode, 0)
        self.nothing_arrived()

    def test_a_key_that_a_graft_hides_is_refused(self):
        base = self.commit(self.mine, "f.txt", "clean")
        self.commit(self.mine, "k.txt", KEY_LINE)
        tip = self.commit(self.mine, "k.txt", "clean")
        os.makedirs(os.path.join(self.mine, ".git", "info"), exist_ok=True)
        self.write(os.path.join(self.mine, ".git", "info", "grafts"), "%s %s\n" % (tip, base))
        p = self.push()
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("k.txt", p.stderr)
        self.nothing_arrived()

    def test_a_log_that_is_killed_partway_is_refused(self):
        sha = self.commit(self.mine, "f.txt", "clean")
        env = self.failing("log")
        self.script(os.path.join(self.tmp, "failing-log", "git"),
                    '#!/bin/sh\n[ "$1" = log ] && { printf "commit abc\\ndiff --gi"; kill -9 $$; }\nexec "%s" "$@"\n'
                    % shutil.which("git", path=self.env["PATH"]))
        p = subprocess.run([os.path.join(self.hooks, "pre-push"), "origin", self.remote], cwd=self.mine, env=env,
                           capture_output=True, text=True,
                           input="refs/heads/main %s refs/heads/main %s\n" % (sha, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git log` failed", p.stderr)

    def test_a_key_beside_an_invalid_byte_is_refused(self):
        with open(os.path.join(self.mine, "k.txt"), "wb") as fh:
            fh.write(b"\xe9 " + KEY_LINE.encode() + b"\n")
        self.git(self.mine, "add", "k.txt")
        self.git(self.mine, "commit", "-q", "-m", "a commit")
        for locale in ("C", "en_US.UTF-8"):
            self.assertNotEqual(self.push(env=dict(self.env, LC_ALL=locale)).returncode, 0)
        self.nothing_arrived()

    def test_a_failing_log_is_refused(self):
        sha = self.commit(self.mine, "f.txt", "clean")
        p = subprocess.run([os.path.join(self.hooks, "pre-push"), "origin", self.remote], cwd=self.mine,
                           env=self.failing("log"), capture_output=True, text=True,
                           input="refs/heads/main %s refs/heads/main %s\n" % (sha, "0" * 40))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git log` failed", p.stderr)

    def test_a_warning_beside_a_clean_search_refuses_nothing(self):
        self.commit(self.mine, "f.txt", "clean")
        self.commit(self.mine, ".gitattributes", "!f.txt text\n*.x a*b")
        sha = self.git(self.mine, "rev-parse", "HEAD")
        self.git(self.mine, "branch", sha)
        p = self.push(env=dict(self.env, GIT_TRACE="1"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.tip(self.remote), sha)

    def test_the_step_it_names_ends_a_refusal(self):
        self.commit(self.mine, "f.txt", "clean")
        self.git(self.mine, "push", "-q", "--no-verify", self.remote, "main:elsewhere")
        fresh = os.path.join(self.tmp, "fresh")
        self.git(self.tmp, "clone", "-q", "--no-local", self.remote, fresh)
        self.drop(self.mine, self.git(self.mine, "rev-parse", "HEAD:f.txt"))
        p = self.push()
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertIn("GIT_ALTERNATE_OBJECT_DIRECTORIES=<new folder>/.git/objects", p.stderr)
        p = self.push(env=dict(self.env, GIT_ALTERNATE_OBJECT_DIRECTORIES=fresh + "/.git/objects"))
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_a_finding_is_named_for_its_own_ref_only(self):
        self.commit(self.mine, "k.txt", KEY_LINE)
        self.git(self.mine, "checkout", "-q", "--orphan", "side")
        self.git(self.mine, "rm", "-rqf", ".")
        self.commit(self.mine, "f.txt", "clean")
        p = self.run_in(self.mine, "git", "push", self.remote, "main:refs/heads/a", "side:refs/heads/b")
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr.count("content leak:"), 1, p.stderr)
        self.nothing_arrived()

    def test_a_deletion_is_not_searched(self):
        for zeros in ("0" * 40, "0" * 64):
            p = subprocess.run([os.path.join(self.hooks, "pre-push"), "origin", self.remote], cwd=self.mine,
                               env=self.env, capture_output=True, text=True,
                               input="(delete) %s refs/heads/main %s\n" % (zeros, "1" * len(zeros)))
            self.assertEqual((p.returncode, p.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
