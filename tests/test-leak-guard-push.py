#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A push or a range that git cannot read in full is refused or scanned whole, never passed unread.

Covers leak-guard's walk of a pushed range (a forced push over a commit this clone lacks, a clone with a
missing object, a failing git call), its `range` mode, and the fallback pre-push hook that
run_onchange_install-git-hooks.sh.tmpl writes. Each push goes between throwaway repositories in this
test's own folder, through a real `git push`, with an invented vocabulary: `hush-term` and `ZZQ-<n>`."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
BIN = os.path.join(ROOT, "private_dot_local", "bin")
GUARD = os.path.join(BIN, "executable_leak-guard")
INSTALLER = os.path.join(ROOT, "run_onchange_install-git-hooks.sh.tmpl")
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
                              capture_output=True, text=True)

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

    def test_a_token_in_an_address_is_never_printed(self):
        _remote, mine, theirs = self.overtaken()
        sha = self.commit(mine, "f.txt", "has hush-term in it")
        url = "https://user:made-up-token@public.example/x"
        refs = "refs/heads/main %s refs/heads/main %s\n" % (sha, theirs)
        p = self.guard(mine, "pre-push", url, url, refs=refs)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("https://public.example/x", p.stderr)
        self.assertNotIn("made-up-token", p.stderr)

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

    def mended_by_its_step(self, sha):
        """Drop an object that the remote still holds, and take the step that the refusal names."""
        remote = os.path.join(self.tmp, "remote.git")
        self.git(self.tmp, "clone", "-q", "--bare", self.mine, remote)
        self.git(self.mine, "remote", "add", "origin", remote)
        self.drop(self.mine, sha)
        p = self.push()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("`git fetch --refetch origin`", p.stderr)
        self.git(self.mine, "fetch", "-q", "--refetch", "origin")
        p = self.push()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_step_it_names_mends_a_missing_commit(self):
        self.mended_by_its_step(self.shas[1])

    def test_the_step_it_names_mends_a_missing_blob(self):
        self.mended_by_its_step(self.git(self.mine, "rev-parse", self.shas[2] + ":f.txt"))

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
        self.assertIn("`git grep` failed (exit 71)", p.stderr)


if __name__ == "__main__":
    unittest.main()
