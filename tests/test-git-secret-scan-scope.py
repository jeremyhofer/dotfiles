#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for what git-secret-scan scans in a merge, and the per-project allowances a private
layer supplies.

Run: python3 tests/apply-suites.py run suite-git-secret-scan-scope
 or: uv run --script tests/test-git-secret-scan-scope.py [-k <pattern>]

Every case makes real commits through git's configured-hook machinery, in a scratch HOME whose
only git config is the `hook.secret-scan` entry read from this repository's `dot_gitconfig`, with
the scan, its merge filter, hook-launcher and the floor config installed where the dotfiles deploy
them. Repositories live under that HOME, because a project's allowances are keyed by its main
worktree's path relative to HOME. The fake secrets are assembled at runtime, so this file holds
none whole. tests/test-git-secret-scan.sh holds the rest of the scan's contract.

What is held:

* a merge is scanned only for lines it adds against EVERY parent: a merge bringing a finding
  already on the other branch commits, also through a conflict resolved to that branch's side, an
  octopus merge, a rename, and paths with spaces, quotes and non-ASCII names; a secret written in a
  conflict resolution, or in a new file during a merge, is refused, as is one in a file that is
  binary in a parent and text in the merge; an ordinary commit is unchanged;
* the merge filter fails closed: missing, or unable to read MERGE_HEAD, the commit is refused;
* a project's fingerprint file (`~/.dotlocal/git-secret-scan/<path>/gitleaksignore`) allows the
  findings it lists and no other, names itself on every run it applies to, covers every worktree
  of the project, applies to no other project, and leaves the repository's own .gitleaksignore in
  force;
* a project's rule allowances (`~/.dotlocal/git-secret-scan/<path>/rule-allowances.json`) switch
  the named rules off in the listed paths for the floor scan only, and are printed on every run:
  the same rule outside those paths, and another rule inside them, are still refused, as is the
  repository's own config pass; every malformed entry kind refuses, naming the entry; a gitleaks
  that ignores `targetRules` (simulated by a wrapper) is detected and refused, and one that fails
  on the generated config refuses.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_git-secret-scan")
FILTER = ROOT / source_path("private_dot_local/share/git-secret-scan/executable_merge-filter")
RULES = ROOT / source_path("private_dot_local/share/git-secret-scan/executable_rule-allowances")
LAUNCHER = ROOT / source_path("private_dot_local/bin/executable_hook-launcher")
FLOOR = ROOT / source_path("dot_config/gitleaks/floor.toml")
GITCONFIG = ROOT / source_path("dot_gitconfig")

ALPHABET = "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L"


def secret(tail: str) -> str:
    """A fake age identity the default rule finds; TAIL (one bech32 character) makes it distinct."""
    return "AGE-SECRET-K" + "EY-1" + ALPHABET + "LA7UM6ECHK45NJ3S0WDVT2FG8" + tail


S1, S2, S3, S4 = secret("X"), secret("Q"), secret("Z"), secret("R")


@pytest.fixture
def env(tmp_path):
    home = (tmp_path / "home").resolve()
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/share/git-secret-scan").mkdir(parents=True)
    (home / ".config/gitleaks").mkdir(parents=True)
    shutil.copy(TOOL, home / ".local/bin/git-secret-scan")
    shutil.copy(LAUNCHER, home / ".local/bin/hook-launcher")
    shutil.copy(FILTER, home / ".local/share/git-secret-scan/merge-filter")
    shutil.copy(RULES, home / ".local/share/git-secret-scan/rule-allowances")
    shutil.copy(FLOOR, home / ".config/gitleaks/floor.toml")
    for f in (home / ".local/bin/git-secret-scan", home / ".local/bin/hook-launcher",
              home / ".local/share/git-secret-scan/merge-filter",
              home / ".local/share/git-secret-scan/rule-allowances"):
        f.chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
    for key in ("command", "event"):
        val = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get-all",
                              f"hook.secret-scan.{key}"], capture_output=True, text=True)
        assert val.returncode == 0, f"dot_gitconfig declares no hook.secret-scan.{key}"
        for one in val.stdout.splitlines():
            subprocess.run(["git", "config", "--file", str(cfg), "--add", f"hook.secret-scan.{key}",
                            one], check=True)
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.pop("DOTFILES_MISE_SHIMS", None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1",
             GIT_EDITOR="true", GIT_MERGE_AUTOEDIT="no", XDG_CONFIG_HOME=str(home / "scratch-xdg"))
    assert shutil.which("gitleaks", path=e.get("PATH")), "gitleaks must be on PATH"
    return home, e


def git(e, cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=cwd, env=e, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stdout}{p.stderr}")
    return p


def write(repo: Path, name: str, text, mode="w"):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)


def new_repo(env, name="proj") -> Path:
    home, e = env
    repo = home / "src" / name
    repo.mkdir(parents=True)
    git(e, repo, "init", "-q")
    write(repo, "README", "base\n")
    write(repo, "c.txt", "line one\nshared line\nline three\n")
    git(e, repo, "add", ".")
    git(e, repo, "commit", "-q", "-m", "base")
    return repo


def plant(env, repo, msg="plant"):
    """Commit what is staged with the scan switched off: a finding that is already on a branch,
    the way findings reach a main branch in the reported case (test fixtures, mocks)."""
    git(env[1], repo, "-c", "hook.secret-scan.enabled=false", "commit", "-q", "-m", msg)


def commit(env, repo, *args):
    return git(env[1], repo, "commit", "-q", *args, check=False)


def head(env, repo):
    return git(env[1], repo, "rev-parse", "HEAD").stdout.strip()


def committed(env, repo, before, p):
    assert head(env, repo) != before, f"the commit was refused:\n{p.stdout}{p.stderr}"


def refused(env, repo, before, p):
    assert p.returncode != 0 and head(env, repo) == before, \
        f"the commit landed:\n{p.stdout}{p.stderr}"
    assert "git-secret-scan" in p.stderr, f"refused, but not by the scan:\n{p.stderr}"


def diverge(env, repo, on_main, on_feature=None):
    """Branch `feature` off main; then run ON_MAIN (stage, then plant) on main and ON_FEATURE (or a
    clean commit) on feature, and leave feature checked out."""
    e = env[1]
    git(e, repo, "checkout", "-q", "-b", "feature")
    git(e, repo, "checkout", "-q", "main")
    on_main()
    git(e, repo, "checkout", "-q", "feature")
    if on_feature:
        on_feature()
    else:
        write(repo, "feature.txt", "feature work\n")
        git(e, repo, "add", "feature.txt")
        git(e, repo, "commit", "-q", "-m", "feature")


def test_help_describes_the_merge_rule_and_the_fingerprint_file(env):
    home, e = env
    p = subprocess.run(["sh", str(home / ".local/bin/git-secret-scan"), "--help"], env=e,
                       capture_output=True, text=True, cwd=home)
    assert p.returncode == 0, p.stderr
    assert "against EVERY parent" in p.stdout and ".dotlocal/git-secret-scan/" in p.stdout
    assert "set -u" not in p.stdout and not p.stdout.startswith("#")


# --- merges -------------------------------------------------------------------------------------

def test_a_merge_bringing_a_finding_already_on_main_commits(env):
    repo = new_repo(env)

    def on_main():
        write(repo, "tests/mock.txt", f"key={S1}\n")
        git(env[1], repo, "add", ".")
        plant(env, repo)
    diverge(env, repo, on_main)
    git(env[1], repo, "merge", "-q", "--no-ff", "--no-commit", "main", check=False)
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    committed(env, repo, before, p)
    assert "not re-scanned" in p.stderr, "the set-aside findings are counted, not silent"


def conflict(env, repo, main_line, feature_line):
    """Diverge with main and feature each rewriting c.txt's middle line, then merge main into
    feature, which stops on the conflict."""
    e = env[1]

    def on_main():
        write(repo, "c.txt", f"line one\n{main_line}\nline three\n")
        git(e, repo, "add", "c.txt")
        plant(env, repo, "main side")

    def on_feature():
        write(repo, "c.txt", f"line one\n{feature_line}\nline three\n")
        git(e, repo, "add", "c.txt")
        git(e, repo, "commit", "-q", "-m", "feature side")
    diverge(env, repo, on_main, on_feature)
    p = git(e, repo, "merge", "-q", "main", check=False)
    assert p.returncode != 0 and "CONFLICT" in p.stdout + p.stderr, "the fixture conflicts"


def test_a_conflict_resolved_to_mains_finding_commits(env):
    repo = new_repo(env)
    conflict(env, repo, f"key={S1}", "feature's line")
    git(env[1], repo, "checkout", "--theirs", "c.txt")
    git(env[1], repo, "add", "c.txt")
    before = head(env, repo)
    committed(env, repo, before, commit(env, repo, "--no-edit"))


def test_a_secret_written_in_a_conflict_resolution_is_refused(env):
    repo = new_repo(env)
    conflict(env, repo, f"key={S1}", "feature's line")
    write(repo, "c.txt", f"line one\nresolved={S2}\nline three\n")
    git(env[1], repo, "add", "c.txt")
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    refused(env, repo, before, p)
    assert "c.txt:2" in p.stdout + p.stderr, "the refusal names the resolved line"
    assert S2 not in p.stdout + p.stderr, "the secret is redacted"


def test_a_secret_in_a_new_file_during_a_merge_is_refused(env):
    repo = new_repo(env)

    def on_main():
        write(repo, "tests/mock.txt", f"key={S1}\n")
        git(env[1], repo, "add", ".")
        plant(env, repo)
    diverge(env, repo, on_main)
    git(env[1], repo, "merge", "-q", "--no-ff", "--no-commit", "main", check=False)
    write(repo, "new.txt", f"key={S2}\n")
    git(env[1], repo, "add", "new.txt")
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    refused(env, repo, before, p)
    assert "new.txt:1" in p.stdout + p.stderr and "mock.txt" not in p.stdout + p.stderr


def test_an_ordinary_commit_with_a_secret_is_refused(env):
    repo = new_repo(env)
    write(repo, "a.txt", f"key={S1}\n")
    git(env[1], repo, "add", "a.txt")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "-m", "ordinary"))


def octopus(env, repo):
    """Branches b1 (clean) and b2 (carrying a finding) off main; feature merges both."""
    e = env[1]
    for b in ("b1", "b2", "feature"):
        git(e, repo, "branch", b)
    git(e, repo, "checkout", "-q", "b1")
    write(repo, "b1.txt", "b1 work\n")
    git(e, repo, "add", "b1.txt")
    git(e, repo, "commit", "-q", "-m", "b1")
    git(e, repo, "checkout", "-q", "b2")
    write(repo, "b2.txt", f"key={S1}\n")
    git(e, repo, "add", "b2.txt")
    plant(env, repo, "b2")
    git(e, repo, "checkout", "-q", "feature")
    write(repo, "feature.txt", "feature work\n")
    git(e, repo, "add", "feature.txt")
    git(e, repo, "commit", "-q", "-m", "feature")
    git(e, repo, "merge", "-q", "--no-commit", "b1", "b2")
    assert len((repo / ".git/MERGE_HEAD").read_text().split()) == 2, "an octopus merge"


def test_an_octopus_merge_bringing_a_finding_from_its_second_branch_commits(env):
    repo = new_repo(env)
    octopus(env, repo)
    before = head(env, repo)
    committed(env, repo, before, commit(env, repo, "--no-edit"))


def test_an_octopus_merge_adding_a_secret_is_refused(env):
    repo = new_repo(env)
    octopus(env, repo)
    write(repo, "new.txt", f"key={S2}\n")
    git(env[1], repo, "add", "new.txt")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "--no-edit"))


def test_a_merge_bringing_a_renamed_file_with_a_finding_commits(env):
    repo = new_repo(env)
    e = env[1]
    write(repo, "old.txt", "a\nb\nc\nd\n")
    git(e, repo, "add", "old.txt")
    git(e, repo, "commit", "-q", "-m", "old")

    def on_main():
        (repo / "renamed dir").mkdir()
        git(e, repo, "mv", "old.txt", "renamed dir/new name.txt")
        write(repo, "renamed dir/new name.txt", f"a\nb\nc\nd\nkey={S1}\n")
        git(e, repo, "add", ".")
        plant(env, repo)
    diverge(env, repo, on_main)
    git(e, repo, "merge", "-q", "--no-ff", "--no-commit", "main", check=False)
    before = head(env, repo)
    committed(env, repo, before, commit(env, repo, "--no-edit"))


def test_findings_in_paths_git_quotes_are_matched(env):
    """Spaces (git appends a tab to the header), a double quote and non-ASCII names (git quotes
    them, with octal escapes): a filter that misread one would refuse, because each finding must
    be on a line it sees added against HEAD."""
    repo = new_repo(env)
    names = ["sp ace.txt", 'say"hi.txt', "ünï cöde.txt"]

    def on_main():
        for i, n in enumerate(names):
            write(repo, n, f"line\nkey={secret('XQZ'[i])}\n")
        git(env[1], repo, "add", ".")
        plant(env, repo)
    diverge(env, repo, on_main)
    git(env[1], repo, "merge", "-q", "--no-ff", "--no-commit", "main", check=False)
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    committed(env, repo, before, p)
    assert "3 finding(s)" in p.stderr


@pytest.mark.skipif(sys.platform == "darwin", reason="APFS refuses a file name that is not UTF-8")
def test_a_secret_in_a_file_name_that_is_not_utf8_is_refused(env):
    """gitleaks reports such a name mangled, so it matches no path git's diff shows; a filter that
    took that as "not added against this parent" would pass the secret. The finding must instead
    fail the filter's check that it is on a line added against HEAD, and refuse."""
    repo = merge_with_finding(env)
    name = os.fsdecode(b"bad-\xff-name.txt")
    write(repo, name, f"key={S2}\n")
    git(env[1], repo, "add", "--", name)
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    refused(env, repo, before, p)


def test_a_secret_in_a_file_binary_in_a_parent_is_refused(env):
    """f.dat is binary on main and text on feature; the resolution adds a secret. Against main,
    a plain diff says only "Binary files differ", which would hide the added line."""
    repo = new_repo(env)
    e = env[1]
    write(repo, "f.dat", b"\x00bin one\n")
    git(e, repo, "add", "f.dat")
    git(e, repo, "commit", "-q", "-m", "binary")

    def on_main():
        write(repo, "f.dat", b"\x00bin two\n")
        git(e, repo, "add", "f.dat")
        plant(env, repo)

    def on_feature():
        write(repo, "f.dat", "hello\n")
        git(e, repo, "add", "f.dat")
        git(e, repo, "commit", "-q", "-m", "text")
    diverge(env, repo, on_main, on_feature)
    git(e, repo, "merge", "-q", "main", check=False)
    write(repo, "f.dat", f"hello\nkey={S2}\n")
    git(e, repo, "add", "f.dat")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "--no-edit"))


def merge_with_finding(env):
    repo = new_repo(env)

    def on_main():
        write(repo, "tests/mock.txt", f"key={S1}\n")
        git(env[1], repo, "add", ".")
        plant(env, repo)
    diverge(env, repo, on_main)
    git(env[1], repo, "merge", "-q", "--no-ff", "--no-commit", "main", check=False)
    return repo


def test_a_missing_merge_filter_refuses(env):
    home, _ = env
    repo = merge_with_finding(env)
    (home / ".local/share/git-secret-scan/merge-filter").unlink()
    before = head(env, repo)
    p = commit(env, repo, "--no-edit")
    refused(env, repo, before, p)
    assert "Commit refused" in p.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_an_unreadable_merge_head_refuses(env):
    repo = merge_with_finding(env)
    mh = repo / ".git/MERGE_HEAD"
    mh.chmod(0)
    try:
        before = head(env, repo)
        p = commit(env, repo, "--no-edit")
        # git itself cannot read MERGE_HEAD either, but only after pre-commit, so the scan's own
        # refusal is what is asserted: a filter that passed would leave only git's error.
        refused(env, repo, before, p)
        assert "merge filter" in p.stderr and "Commit refused" in p.stderr, p.stderr
    finally:
        mh.chmod(stat.S_IRUSR | stat.S_IWUSR)


# --- the per-project fingerprint file -----------------------------------------------------------

def seam(env, repo: Path, lines):
    home, _ = env
    path = home / ".dotlocal/git-secret-scan" / repo.relative_to(home) / "gitleaksignore"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{ln}\n" for ln in lines))
    return path


def stage_two(env, repo):
    write(repo, "a.txt", f"key={S1}\n")
    write(repo, "b.txt", f"key={S2}\n")
    git(env[1], repo, "add", "a.txt", "b.txt")


def test_a_listed_fingerprint_commits_and_the_file_is_named(env):
    repo = new_repo(env)
    path = seam(env, repo, ["# allowed: a fixture", "a.txt:age-secret-key:1"])
    write(repo, "a.txt", f"key={S1}\n")
    git(env[1], repo, "add", "a.txt")
    before = head(env, repo)
    p = commit(env, repo, "-m", "listed")
    committed(env, repo, before, p)
    assert str(path) in p.stderr, "every run the file applies to names it"


def test_an_unlisted_finding_is_refused_with_the_file_set(env):
    repo = new_repo(env)
    path = seam(env, repo, ["a.txt:age-secret-key:1"])
    stage_two(env, repo)
    before = head(env, repo)
    p = commit(env, repo, "-m", "one unlisted")
    refused(env, repo, before, p)
    assert str(path) in p.stderr and "b.txt" in p.stdout + p.stderr


def test_without_the_file_nothing_changes(env):
    repo = new_repo(env)
    write(repo, "a.txt", f"key={S1}\n")
    git(env[1], repo, "add", "a.txt")
    before = head(env, repo)
    p = commit(env, repo, "-m", "no file")
    refused(env, repo, before, p)
    assert ".dotlocal" not in p.stderr


def test_the_repositorys_own_gitleaksignore_still_applies(env):
    repo = new_repo(env)
    seam(env, repo, ["a.txt:age-secret-key:1"])
    write(repo, ".gitleaksignore", "b.txt:age-secret-key:1\n")
    stage_two(env, repo)
    git(env[1], repo, "add", ".gitleaksignore")
    before = head(env, repo)
    committed(env, repo, before, commit(env, repo, "-m", "both files"))


def test_one_file_covers_every_worktree_of_the_project(env):
    repo = new_repo(env)
    path = seam(env, repo, ["a.txt:age-secret-key:1"])
    wt = repo.parent / "proj-wt"
    git(env[1], repo, "worktree", "add", "-q", "-b", "wt", str(wt))
    write(wt, "a.txt", f"key={S1}\n")
    git(env[1], wt, "add", "a.txt")
    before = head(env, wt)
    p = commit(env, wt, "-m", "in a worktree")
    committed(env, wt, before, p)
    assert str(path) in p.stderr


def test_another_projects_file_does_not_apply(env):
    repo = new_repo(env, "proj")
    other = new_repo(env, "other")
    seam(env, other, ["a.txt:age-secret-key:1"])
    write(repo, "a.txt", f"key={S1}\n")
    git(env[1], repo, "add", "a.txt")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "-m", "wrong project"))


# --- the per-project rule allowances ------------------------------------------------------------

GH = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gH3jK5"  # a fake GitHub token, rule github-pat
FIXTURES = {"rules": ["age-secret-key"],
            "paths": ["tests/fixtures/**", "docs/*.md", "lib/**/samples/*.txt"],
            "reason": "sample identities from the tool's own documentation"}


# The secrets below follow `k=`, not `key=`: after `key=` the generic-api-key rule matches an age
# identity too, and an allowance for one rule leaves the other's finding standing.


def allowances(env, repo: Path, data):
    home, _ = env
    path = home / ".dotlocal/git-secret-scan" / repo.relative_to(home) / "rule-allowances.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return path


def stage(env, repo, name, text):
    write(repo, name, text)
    git(env[1], repo, "add", "--", name)


def test_an_allowed_rule_in_a_listed_path_commits_and_is_printed(env):
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    stage(env, repo, "tests/fixtures/deep/id.txt", f"k={S1}\n")
    stage(env, repo, "docs/guide.md", f"k={S2}\n")
    stage(env, repo, "lib/a/b/samples/id.txt", f"k={S3}\n")
    stage(env, repo, "lib/samples/id.txt", f"k={S4}\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "allowed")
    committed(env, repo, before, p)
    line = [ln for ln in p.stderr.splitlines() if "allowing rule" in ln]
    assert len(line) == 2, f"one line for each run, at pre-commit and at commit-msg:\n{p.stderr}"
    for part in ("age-secret-key", "tests/fixtures/**", "docs/*.md", "src/proj", FIXTURES["reason"]):
        assert part in line[0], (part, line[0])


@pytest.mark.parametrize("name", ["src/id.txt", "docs/sub/guide.md", "tests/fixtures.txt",
                                  "other/tests/fixtures/id.txt", "lib/a/samples/sub/id.txt"])
def test_the_allowed_rule_outside_the_listed_paths_is_refused(env, name):
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    stage(env, repo, name, f"k={S1}\n")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "-m", "outside"))


def test_another_rule_in_a_listed_path_is_refused(env):
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    stage(env, repo, "tests/fixtures/token.txt", f"t={GH}\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "other rule")
    refused(env, repo, before, p)
    assert "github-pat" in p.stderr


def test_the_repositorys_own_config_pass_is_unchanged(env):
    """An allowance applies to the floor scan only: a repository config that extends the defaults
    still finds the allowed rule there."""
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    stage(env, repo, ".gitleaks.toml", "[extend]\nuseDefault = true\n")
    stage(env, repo, "tests/fixtures/id.txt", f"k={S1}\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "repo config")
    refused(env, repo, before, p)
    assert ".gitleaks.toml found" in p.stderr


MALFORMED = {
    "no rules": {"paths": ["tests/**"], "reason": "r"},
    "no paths": {"rules": ["age-secret-key"], "reason": "r"},
    "no reason": {"rules": ["age-secret-key"], "paths": ["tests/**"]},
    "empty reason": {"rules": ["age-secret-key"], "paths": ["tests/**"], "reason": "  "},
    "empty rules": {"rules": [], "paths": ["tests/**"], "reason": "r"},
    "rule all": {"rules": ["all"], "paths": ["tests/**"], "reason": "r"},
    "rule star": {"rules": ["*"], "paths": ["tests/**"], "reason": "r"},
    "rule wildcard": {"rules": ["generic-*"], "paths": ["tests/**"], "reason": "r"},
    "value regex": {"rules": ["age-secret-key"], "paths": ["tests/**"], "reason": "r",
                    "regexes": ["AGE-.*"]},
    "stopwords": {"rules": ["age-secret-key"], "paths": ["tests/**"], "reason": "r",
                  "stopwords": ["x"]},
    "unknown key": {"rules": ["age-secret-key"], "paths": ["tests/**"], "reason": "r",
                    "commits": ["abc"]},
    **{f"path {g!r}": {"rules": ["age-secret-key"], "paths": [g], "reason": "r"}
       for g in ("*", "**", "**/*", ".", "", "./", "/", "*/**", "**/*.*", "?", "/etc/x",
                 "../x", "tests/../x", "tests//x", "tests/[ab]", "a**b/x", "src\\x")},
}


@pytest.mark.parametrize("kind", sorted(MALFORMED))
def test_a_malformed_entry_refuses_and_names_the_entry(env, kind):
    repo = new_repo(env)
    good = {"rules": ["github-pat"], "paths": ["vendor/**"], "reason": "ok"}
    path = allowances(env, repo, [good, MALFORMED[kind]])
    stage(env, repo, "clean.txt", "nothing secret\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "clean change")
    refused(env, repo, before, p)
    assert "entry 2" in p.stderr and str(path) in p.stderr, p.stderr
    assert "allowing rule" not in p.stderr


@pytest.mark.parametrize("text", ["not json", "[]", "{}"])
def test_an_unreadable_or_empty_file_refuses(env, text):
    repo = new_repo(env)
    allowances(env, repo, text)
    stage(env, repo, "clean.txt", "nothing secret\n")
    before = head(env, repo)
    refused(env, repo, before, commit(env, repo, "-m", "clean change"))


def fake_gitleaks(env, mode):
    """A gitleaks on PATH that wraps the real one: `strip-target` drops every targetRules line
    from the configs it is given (a gitleaks that ignores the key, keeping the paths); `fail-dir`
    exits 2 for a directory scan."""
    home, e = env
    real = shutil.which("gitleaks", path=e["PATH"])
    bindir = home / "fakebin"
    bindir.mkdir()
    (bindir / "gitleaks").write_text(f'''#!/usr/bin/env python3
import os, sys, tempfile
args = sys.argv[1:]
if {mode!r} == "fail-dir" and args[:1] == ["dir"]:
    sys.exit(2)
if {mode!r} == "strip-target":
    for i, a in enumerate(args):
        if a in ("--config", "-c") and i + 1 < len(args):
            text = open(args[i + 1]).read()
            if "targetRules" in text:
                fd, p = tempfile.mkstemp(suffix=".toml")
                os.write(fd, "".join(l for l in text.splitlines(True)
                                     if not l.startswith("targetRules")).encode())
                os.close(fd)
                args[i + 1] = p
os.execv({real!r}, [{real!r}] + args)
''')
    (bindir / "gitleaks").chmod(0o755)
    e["PATH"] = f"{bindir}{os.pathsep}{e['PATH']}"


def test_a_gitleaks_ignoring_target_rules_is_detected_and_refused(env):
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    fake_gitleaks(env, "strip-target")
    stage(env, repo, "tests/fixtures/token.txt", f"t={GH}\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "widened")
    refused(env, repo, before, p)
    assert "targetRules" in p.stderr, p.stderr


def test_a_gitleaks_failing_on_the_generated_config_refuses(env):
    repo = new_repo(env)
    allowances(env, repo, [FIXTURES])
    fake_gitleaks(env, "fail-dir")
    stage(env, repo, "clean.txt", "nothing secret\n")
    before = head(env, repo)
    p = commit(env, repo, "-m", "clean change")
    refused(env, repo, before, p)
    assert "could not use the generated config" in p.stderr, p.stderr


def test_a_probe_path_the_floor_skips_is_not_a_widening(env):
    """gitleaks' defaults skip image files everywhere, so a planted probe there is never found;
    that must not be read as a gitleaks that ignores targetRules."""
    repo = new_repo(env)
    allowances(env, repo, [{"rules": ["age-secret-key"], "paths": ["assets/**/*.png"],
                            "reason": "test images"}])
    stage(env, repo, "clean.txt", "nothing secret\n")
    before = head(env, repo)
    committed(env, repo, before, commit(env, repo, "-m", "clean change"))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
