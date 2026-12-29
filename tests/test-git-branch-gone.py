#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-branch-gone. Every repository is a scratch one under a temp dir: a working clone
with two bare remotes, `origin` and `github`, so deletion is exercised against real remotes and
confirmed with real ls-remote. git-branch-gone runs as a subprocess, the way a user meets it."""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_git-branch-gone"


class Env(dict):
    """An environment that a failure's traceback prints by its variables' names alone."""
    def __repr__(self) -> str:
        return "Env(%s)" % ", ".join(sorted(self))


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch):
    # a small environment of the suite's own: none of the caller's variables or Git configuration reaches a
    # fixture. HOME stays, so a personal Git attributes file still does. PYTHONPYCACHEPREFIX stays: without it
    # the tool run as a program looks for bytecode beside its source, an ignored file that no cache key holds
    for name in list(os.environ):
        if name not in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
                        "PYTHONPYCACHEPREFIX") and not name.startswith("PYTEST_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "t")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "t@example.invalid")


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def gone(cwd, *args):
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=str(cwd), capture_output=True, text=True)


def commit(cwd, name, text=None):
    (Path(cwd) / name).write_text(text or f"{name}\n")
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", f"add {name}")


def heads(remote):
    return set(git(remote, "for-each-ref", "--format=%(refname:short)", "refs/heads").split())


@pytest.fixture
def repo(tmp_path):
    """A clone with main pushed to two bare remotes; origin's HEAD is main."""
    origin, github, work = tmp_path / "origin.git", tmp_path / "github.git", tmp_path / "work"
    for bare in (origin, github):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "commit.gpgsign", "false")
    commit(work, "base.txt")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "remote", "add", "github", str(github))
    git(work, "push", "-q", "origin", "main")
    git(work, "push", "-q", "github", "main")
    return work, origin, github


def feature(work, name="feat", files=("a.txt",)):
    git(work, "checkout", "-q", "-b", name, "main")
    for f in files:
        commit(work, f)
    git(work, "push", "-q", "origin", name)
    git(work, "push", "-q", "github", name)
    git(work, "checkout", "-q", "main")


def land_on_main(work, how, name="feat"):
    """Integrate the branch into main by `how` and push main to both remotes."""
    if how == "ff":
        git(work, "merge", "-q", "--ff-only", name)
    elif how == "squash":
        git(work, "merge", "-q", "--squash", name)
        git(work, "commit", "-q", "-m", "squash")
    elif how == "cherry-pick":
        commit(work, "unrelated.txt")   # main moves on, so a cherry-pick makes new commits
        for c in reversed(git(work, "rev-list", f"main..{name}").split()):
            git(work, "cherry-pick", c)
    for r in ("origin", "github"):
        git(work, "push", "-q", r, "main")


def test_an_unmerged_branch_is_refused_and_stays_everywhere(repo):
    work, origin, github = repo
    feature(work)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1
    assert "not in origin/main" in r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_a_branch_with_one_unique_commit_is_refused(repo):
    work, origin, github = repo
    feature(work, files=("a.txt", "b.txt"))
    git(work, "checkout", "-q", "main")
    git(work, "cherry-pick", git(work, "rev-list", "-n1", "feat~1"))  # a.txt lands, b.txt does not
    git(work, "push", "-q", "origin", "main")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("how,test", [("ff", "ancestor"), ("cherry-pick", "cherry"), ("squash", "merge-tree")])
def test_an_integrated_branch_is_deleted_from_every_remote_and_confirmed(repo, how, test):
    work, origin, github = repo
    feature(work, files=("a.txt", "b.txt"))   # two commits, so a squash's patch matches neither
    land_on_main(work, how)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert f"integrated: {test}" in r.stdout
    assert r.stdout.count("ls-remote confirms it is gone") == 2
    assert "feat" not in heads(origin) and "feat" not in heads(github)
    assert git(work, "for-each-ref", "refs/git-branch-gone") == ""   # its temporary refs are gone


def test_a_remote_tip_ahead_of_a_merged_local_branch_is_refused_on_that_remote(repo, tmp_path):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    other = tmp_path / "other"   # someone else adds a commit to feat on github only
    subprocess.run(["git", "clone", "-q", "-b", "feat", str(github), str(other)], check=True)
    git(other, "config", "commit.gpgsign", "false")
    commit(other, "late.txt")
    git(other, "push", "-q", "origin", "feat")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1
    assert "feat" not in heads(origin)          # origin's tip was merged: deleted
    assert "feat" in heads(github)              # github's tip has a later commit: kept
    assert "github: refused" in r.stderr


def push_main(work):
    for r in ("origin", "github"):
        git(work, "push", "-q", r, "main")


def merged_with_an_edit(work, pick=True):
    """`feat` holds a.txt, merges main with an edit made in the merge itself, and main then takes a.txt by
    cherry-pick. No commit but the merge holds that edit. Returns the merge commit."""
    feature(work)
    commit(work, "unrelated.txt")
    git(work, "checkout", "-q", "feat")
    git(work, "merge", "-q", "--no-ff", "--no-commit", "main")
    (work / "in-the-merge.txt").write_text("only here\n")
    git(work, "add", "in-the-merge.txt")
    git(work, "commit", "-q", "-m", "merge main")
    merge = git(work, "rev-parse", "HEAD")
    for r in ("origin", "github"):
        git(work, "push", "-q", r, "feat")
    git(work, "checkout", "-q", "main")
    if pick:
        git(work, "cherry-pick", "feat^")
        push_main(work)
    return merge


@pytest.mark.parametrize("args", [(), ("--delete",)], ids=["report", "delete"])
def test_content_only_in_a_merge_commit_is_refused_and_the_commit_named(repo, args):
    work, origin, github = repo
    merge = merged_with_an_edit(work)
    r = gone(work, "feat", *args)
    assert r.returncode == 1, r.stdout
    assert r.stdout == ""
    assert r.stderr.count(f"({merge[:12]})") == 2 and r.stderr.count("a person decides") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("how,test", [("ff", "ancestor"), ("squash", "merge-tree")])
def test_a_branch_with_a_merge_commit_is_accepted_where_another_test_finds_it(repo, how, test):
    work, origin, github = repo
    merged_with_an_edit(work, pick=False)     # main stays an ancestor, so it can fast-forward
    land_on_main(work, how)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert r.stdout.count(f"integrated: {test}") == 2
    assert "feat" not in heads(origin) and "feat" not in heads(github)


def picked_and_changed_since(work):
    """main takes feat's one commit by cherry-pick and then changes the same file, so that `git cherry`
    alone finds it."""
    feature(work)
    commit(work, "unrelated.txt")
    git(work, "cherry-pick", "feat")
    commit(work, "a.txt", "changed since\n")
    push_main(work)


def test_a_merge_commit_the_target_holds_too_does_not_stop_the_cherry_test(repo):
    work, origin, github = repo
    git(work, "checkout", "-q", "-b", "side", "main")
    commit(work, "side.txt")
    git(work, "checkout", "-q", "main")
    git(work, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    picked_and_changed_since(work)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("integrated: cherry") == 2


def test_a_git_error_while_looking_for_merge_commits_never_counts_as_integrated(repo, tmp_path, monkeypatch):
    work, origin, github = repo
    picked_and_changed_since(work)
    real = shutil.which("git")
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(f"#!{sys.executable}\nimport os, sys\nif '--merges' in sys.argv:\n    sys.exit(128)\n"
                    f"os.execv({real!r}, ['git', *sys.argv[1:]])\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1, r.stdout
    assert r.stderr.count("could not be read") == 2 and r.stderr.count("a person decides") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def picked_but_for_an_indent(work):
    """feat and main each add code.py under one message, and one line is indented differently."""
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "code.py", "if x:\n    y()\n    z()\n")
    for r in ("origin", "github"):
        git(work, "push", "-q", r, "feat")
    git(work, "checkout", "-q", "main")
    commit(work, "code.py", "if x:\n    y()\nz()\n")
    push_main(work)


@pytest.mark.parametrize("args", [(), ("--delete",)], ids=["report", "delete"])
def test_a_difference_in_whitespace_alone_is_refused(repo, args):
    work, origin, github = repo
    picked_but_for_an_indent(work)
    r = gone(work, "feat", *args)
    assert r.returncode == 1, r.stdout
    assert r.stdout == "" and r.stderr.count("not in origin/main") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def deployed(tmp_path, *names):
    """The tools under the names they have once deployed, in a folder of their own."""
    bin_dir = tmp_path / "deployed"
    bin_dir.mkdir()
    for name in names:
        shutil.copy(TOOL.parent / f"executable_{name}", bin_dir / name)
    return bin_dir / "git-branch-gone"


def test_the_deployed_tools_work_from_their_own_folder(repo, tmp_path):
    work, origin, github = repo
    picked_and_changed_since(work)
    tool = deployed(tmp_path, "git-branch-gone", "worktree-removable")
    r = subprocess.run([sys.executable, str(tool), "feat"], cwd=str(work), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.count("integrated: cherry") == 2, r.stderr
    assert sorted(p.name for p in tool.parent.iterdir()) == ["git-branch-gone", "worktree-removable"]


def test_without_worktree_removable_it_says_so_and_deletes_nothing(repo, tmp_path):
    work, origin, github = repo
    picked_and_changed_since(work)
    tool = deployed(tmp_path, "git-branch-gone")
    r = subprocess.run([sys.executable, str(tool), "feat", "--delete"], cwd=str(work), capture_output=True,
                       text=True)
    assert r.returncode == 2 and "worktree-removable is not installed" in r.stderr, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_without_delete_nothing_changes(repo):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    r = gone(work, "feat")
    assert r.returncode == 0 and r.stdout.count("would delete feat") == 2
    assert "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("name", ["main", "devel"])
def test_a_protected_branch_is_refused(repo, name):
    work, origin, github = repo
    if name != "main":
        git(work, "branch", name)
        git(work, "push", "-q", "origin", name)
    r = gone(work, name, "--delete")
    assert r.returncode == 1 and "protected" in r.stderr
    assert name in heads(origin)


def test_land_branch_is_protected(repo):
    work, origin, github = repo
    feature(work, name="release")
    land_on_main(work, "ff", name="release")
    git(work, "config", "land.branch", "release")
    r = gone(work, "release", "--delete")
    assert r.returncode == 1 and "release" in heads(origin)


def test_a_remote_without_the_branch_is_skipped_and_one_url_is_one_remote(repo):
    work, origin, github = repo
    git(work, "remote", "add", "all", str(origin))   # a fan-out remote with origin's URL
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "a.txt")
    git(work, "push", "-q", "origin", "feat")         # on origin only
    git(work, "checkout", "-q", "main")
    land_on_main(work, "ff")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("deleted feat") == 1        # origin once, not again as `all`
    assert "feat" not in heads(origin)


def test_a_clone_integrating_into_devel_judges_against_devel(repo):
    """The remote's default is main, but the clone integrates into devel (worktrunk's default
    branch), as a repository whose release branch is main does."""
    work, origin, github = repo
    git(work, "branch", "devel")
    git(work, "push", "-q", "origin", "devel")
    git(work, "config", "worktrunk.default-branch", "devel")
    git(work, "checkout", "-q", "-b", "feat", "devel")
    commit(work, "a.txt")
    git(work, "push", "-q", "origin", "feat")
    git(work, "checkout", "-q", "devel")
    git(work, "merge", "-q", "--ff-only", "feat")
    git(work, "push", "-q", "origin", "devel")       # in devel, not in main
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert "feat" not in heads(origin)
    r = gone(work, "main", "--delete")               # the remote's default stays protected
    assert r.returncode == 1 and "main" in heads(origin)

def test_no_remote_has_it(repo):
    work, _, _ = repo
    r = gone(work, "nope", "--delete")
    assert r.returncode == 0 and "nothing to do" in r.stdout


# -- what must not count as integrated, and what must not be deleted ---------------------------------

def shim(tmp_path, monkeypatch, body):
    """A `git` first on PATH that runs `body`, then the real one."""
    real = shutil.which("git")
    fake = tmp_path / "shim" / "git"
    fake.parent.mkdir()
    fake.write_text(f"#!{sys.executable}\nimport os, subprocess, sys\nREAL = {real!r}\n{body}\n"
                    "os.execv(REAL, ['git', *sys.argv[1:]])\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")


def refused(r):
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout == "" and r.stderr.count("not in origin/main") == 2, r.stdout + r.stderr


def publish(work, name="feat"):
    for r in ("origin", "github"):
        git(work, "push", "-q", r, name)


def gitlink(work, sha):
    git(work, "update-index", "--add", "--cacheinfo", f"160000,{sha},sub")


@pytest.mark.parametrize("where", [".gitmodules", "config"])
def test_a_submodule_move_that_git_is_told_to_ignore_is_seen(repo, where):
    work, _, _ = repo
    first = git(work, "rev-parse", "HEAD")
    ignore = "\tignore = all\n" if where == ".gitmodules" else ""
    (work / ".gitmodules").write_text(f'[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n{ignore}')
    git(work, "add", ".gitmodules")
    (work / "sub").mkdir()
    gitlink(work, first)
    git(work, "commit", "-q", "-m", "submodule")
    second = git(work, "rev-parse", "HEAD")
    if where == "config":
        git(work, "config", "submodule.sub.ignore", "all")
    git(work, "checkout", "-q", "-b", "feat")
    (work / "a.txt").write_text("a.txt\n")
    git(work, "add", "a.txt")
    gitlink(work, second)
    git(work, "commit", "-q", "-m", "add a.txt")
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "unrelated.txt")
    commit(work, "a.txt")
    push_main(work)
    refused(gone(work, "feat", "--delete"))


def test_a_picked_submodule_move_counts_though_git_is_told_to_ignore_it(repo):
    work, _, _ = repo
    first = git(work, "rev-parse", "HEAD")
    (work / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n')
    git(work, "add", ".gitmodules")
    (work / "sub").mkdir()
    gitlink(work, first)
    git(work, "commit", "-q", "-m", "submodule")
    second = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "-b", "feat")
    commit(work, "a.txt")
    gitlink(work, second)
    git(work, "commit", "-q", "-m", "move sub")
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "unrelated.txt")
    git(work, "cherry-pick", "feat~1", "feat")
    commit(work, "a.txt", "changed since\n")
    push_main(work)
    r = gone(work, "feat")
    assert r.returncode == 0 and r.stdout.count("integrated: cherry") == 2, r.stderr


@pytest.mark.parametrize("what", ["late-nul", "utf-16"])
def test_a_patch_that_holds_a_nul_is_no_proof(repo, what):
    work, _, _ = repo
    if what == "utf-16":
        commit(work, ".gitattributes", "*.dat diff\n")
        mine, theirs = ("k v\n".encode("utf-16-le"), "k\tv\n".encode("utf-16-le"))
    else:
        mine, theirs = (b"x" * 9000 + b"\nk\0    v\n", b"x" * 9000 + b"\nk\0  v\n")

    def add(data):
        (work / "f.dat").write_bytes(data)
        git(work, "add", "f.dat")
        git(work, "commit", "-q", "-m", "add f.dat")

    git(work, "checkout", "-q", "-b", "feat", "main")
    add(mine)
    publish(work)
    git(work, "checkout", "-q", "main")
    add(theirs)
    push_main(work)
    refused(gone(work, "feat", "--delete"))


@pytest.mark.parametrize("picks", [2, 3], ids=["once", "twice"])
def test_a_patch_counts_as_often_as_the_target_has_it(repo, picks):
    work, _, _ = repo
    commit(work, "list.txt", "1\n2\n")
    git(work, "checkout", "-q", "-b", "feat", "main")
    for text in ("1\n2\nX\n", "1\n2\n", "1\n2\nX\n"):
        commit(work, "list.txt", text)
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "unrelated.txt")
    for c in ("feat~2", "feat~1", "feat")[:picks]:
        git(work, "cherry-pick", c)
    push_main(work)
    r = gone(work, "feat", "--delete")
    if picks == 2:
        refused(r)
    else:
        assert r.returncode == 0 and r.stdout.count("integrated: cherry") == 2, r.stderr


@pytest.mark.parametrize("variable", [None, "GIT_GLOB_PATHSPECS", "GIT_ICASE_PATHSPECS", "GIT_LITERAL_PATHSPECS"])
def test_the_answer_is_the_same_in_every_folder(repo, monkeypatch, variable):
    work, _, _ = repo
    picked_and_changed_since(work)
    (work / "deep" / "er").mkdir(parents=True)
    if variable:
        monkeypatch.setenv(variable, "1")
    for folder in (work, work / "deep" / "er"):
        r = gone(folder, "feat")
        assert r.returncode == 0 and r.stdout.count("integrated: cherry") == 2, r.stderr


def late_commit(work):
    """A commit on top of feat that origin holds under another name."""
    git(work, "checkout", "-q", "-b", "late", "feat")
    commit(work, "late.txt")
    git(work, "push", "-q", "origin", "late")
    git(work, "checkout", "-q", "main")
    return git(work, "rev-parse", "late")


@pytest.mark.parametrize("when,said", [("push", "the deletion did not take"), ("fetch", "moved while it was read")])
def test_a_commit_pushed_after_the_tip_was_read_is_not_deleted(repo, tmp_path, monkeypatch, when, said):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    late = late_commit(work)
    shim(tmp_path, monkeypatch,
         f"if {when!r} in sys.argv and 'origin' in sys.argv and any('feat' in a for a in sys.argv):\n"
         f"    subprocess.run([REAL, '-C', {str(origin)!r}, 'update-ref', 'refs/heads/feat', {late!r}], check=True)")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and said in r.stderr, r.stdout + r.stderr
    assert git(origin, "rev-parse", "refs/heads/feat") == late
    assert "feat" not in heads(github)


def test_a_push_that_leaves_the_branch_listed_is_not_a_deletion(repo, tmp_path, monkeypatch):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    shim(tmp_path, monkeypatch, "if 'push' in sys.argv:\n    sys.exit(0)")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and r.stderr.count("the deletion did not take") == 2, r.stdout + r.stderr
    assert "deleted" not in r.stdout


@pytest.mark.parametrize("how", ["another-added", "another-instead", "two-urls"])
def test_a_remote_that_pushes_somewhere_it_was_not_read_from_is_refused(repo, tmp_path, how):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    other = tmp_path / "other.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(origin), str(other)], check=True)
    late = late_commit(work)
    git(work, "push", "-q", str(other), f"{late}:refs/heads/feat")
    if how == "another-added":
        git(work, "remote", "set-url", "--add", "--push", "origin", str(origin))
        git(work, "remote", "set-url", "--add", "--push", "origin", str(other))
    elif how == "another-instead":
        git(work, "remote", "set-url", "--push", "origin", str(other))
    else:
        git(work, "remote", "set-url", "--add", "origin", str(other))
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and "origin: refused" in r.stderr and "push URL" in r.stderr, r.stdout + r.stderr
    assert "differ" in r.stderr and ".git" not in r.stderr, r.stderr    # says so, and prints no address
    assert "feat" in heads(origin) and git(other, "rev-parse", "refs/heads/feat") == late
    assert "feat" not in heads(github)


def test_each_run_has_refs_of_its_own_and_leaves_none(repo, tmp_path, monkeypatch):
    work, _, _ = repo
    feature(work)
    log = tmp_path / "fetched"
    git(work, "update-ref", "refs/git-branch-gone/into", "HEAD")     # as another run holds it
    git(work, "update-ref", "refs/git-branch-gone/tip", "HEAD")
    before = git(work, "for-each-ref", "refs/git-branch-gone")
    shim(tmp_path, monkeypatch,
         f"if 'fetch' in sys.argv:\n    open({str(log)!r}, 'a').write(sys.argv[-1].split(':')[1] + '\\n')")
    gone(work, "feat")
    gone(work, "feat")
    refs = log.read_text().split()
    runs = [ref.rsplit("/", 1)[0] for ref in refs]      # three fetches a run
    assert len(runs) == 6 and len(set(runs[:3])) == len(set(runs[3:])) == 1 and runs[0] != runs[3], refs
    assert git(work, "for-each-ref", "refs/git-branch-gone") == before


def test_an_error_leaves_no_temporary_ref(repo, tmp_path, monkeypatch):
    work, _, _ = repo
    feature(work)
    shim(tmp_path, monkeypatch, "if 'fetch' in sys.argv and 'feat' in sys.argv[-1]:\n    sys.exit(128)")
    assert gone(work, "feat").returncode == 2
    assert git(work, "for-each-ref", "refs/git-branch-gone") == ""


def replaced_to_look_merged(work):
    """A replace ref that gives main's tip the unmerged feat as a second parent."""
    feature(work)
    commit(work, "unrelated.txt")
    push_main(work)
    fake = git(work, "commit-tree", "-p", "main~1", "-p", "feat", "-m", "m", "main^{tree}")
    git(work, "replace", "main", fake)


def test_a_replace_ref_does_not_make_a_branch_merged(repo):
    work, _, _ = repo
    replaced_to_look_merged(work)
    refused(gone(work, "feat", "--delete"))


def load_tool():
    loader = importlib.machinery.SourceFileLoader("branch_gone", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def small_env():
    return Env({k: os.environ[k] for k in ("PATH", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")})


def test_a_replace_ref_is_not_honored_for_a_caller_with_its_own_environment(repo):
    work, _, _ = repo
    replaced_to_look_merged(work)
    tip, target = git(work, "rev-parse", "feat"), git(work, "rev-parse", "main")
    assert load_tool().integrated(tip, target, repo=str(work), env=small_env()) is None


OLDER = ("def picked(run, ref, head):\n    return True\n\n\ndef merges_only_on(run, ref, head):\n    return []\n\n\n"
         "def named(commits):\n    return ''\n")


@pytest.mark.parametrize("content", ["", "def picked(:\n", OLDER], ids=["empty", "broken", "older"])
def test_a_half_done_apply_is_said_plainly_and_deletes_nothing(repo, tmp_path, content):
    work, origin, github = repo
    feature(work)
    tool = deployed(tmp_path, "git-branch-gone")
    (tool.parent / "worktree-removable").write_text(content)
    r = subprocess.run([sys.executable, str(tool), "feat", "--delete"], cwd=str(work), capture_output=True,
                       text=True)
    assert r.returncode == 2 and "worktree-removable" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr and r.stdout == "", r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)
    r = subprocess.run([sys.executable, str(tool), "nope"], cwd=str(work), capture_output=True, text=True)
    assert r.returncode == 2 and r.stdout == "", r.stdout


def test_a_link_to_the_tool_finds_the_file_beside_its_target(repo, tmp_path):
    work, _, _ = repo
    picked_and_changed_since(work)
    tool = deployed(tmp_path, "git-branch-gone", "worktree-removable")
    link = tmp_path / "linked" / "git-branch-gone"
    link.parent.mkdir()
    link.symlink_to(tool)
    r = subprocess.run([sys.executable, str(link), "feat"], cwd=str(work), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.count("integrated: cherry") == 2, r.stderr


def test_a_git_error_in_the_ancestor_test_is_not_an_ancestor(repo, tmp_path, monkeypatch):
    work, _, _ = repo
    feature(work)
    shim(tmp_path, monkeypatch, "if '--is-ancestor' in sys.argv:\n    sys.exit(128)")
    refused(gone(work, "feat", "--delete"))


def test_a_merge_that_conflicts_is_not_integrated_though_its_tree_is_the_targets(repo):
    work, _, _ = repo
    commit(work, "a.txt")
    git(work, "checkout", "-q", "-b", "feat", "main")
    git(work, "rm", "-q", "a.txt")
    git(work, "commit", "-q", "-m", "remove a.txt")
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "a.txt", "changed\n")
    push_main(work)
    refused(gone(work, "feat", "--delete"))


@pytest.mark.parametrize("landed", ["half", "but-for-an-empty-commit"])
def test_a_branch_of_which_only_part_can_be_shown_is_refused(repo, landed):
    work, _, _ = repo
    git(work, "checkout", "-q", "-b", "feat", "main")
    if landed == "half":
        commit(work, "a.txt")
        commit(work, "b.txt")
    else:
        git(work, "commit", "-q", "--allow-empty", "-m", "empty")
        commit(work, "a.txt")
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "unrelated.txt")
    if landed == "half":
        git(work, "cherry-pick", "feat~1")
    else:
        git(work, "commit", "-q", "--allow-empty", "-m", "another empty")
        git(work, "cherry-pick", "feat")
    commit(work, "a.txt", "changed since\n")        # so that merging feat is no empty change
    push_main(work)
    refused(gone(work, "feat", "--delete"))

# -- where a merge driver could hide an edit --------------------------------------------------------

def squash_merged(work):
    """feat squashed into main, which then moves on: the two trees differ, so only a merge can show it."""
    feature(work, files=("a.txt", "b.txt"))
    land_on_main(work, "squash")
    commit(work, "since.txt")
    push_main(work)


def driver_setting(work, tmp_path, monkeypatch, level):
    """Set a merge setting at `level`, and give its name. Only the repository's own file names a command."""
    if level == "local-driver":
        git(work, "config", "merge.mine.driver", "true")
        return "merge.mine.driver"
    if level == "other-driver":     # any name, one with a dot in it too
        git(work, "config", "merge.Keep.theirs.driver", "true")
        return "merge.Keep.theirs.driver"
    if level == "local":
        git(work, "config", "merge.default", "text")
    elif level == "worktree":
        git(work, "config", "extensions.worktreeConfig", "true")
        git(work, "config", "--worktree", "merge.default", "text")
    elif level in ("system", "global"):
        path = tmp_path / f"{level}.gitconfig"
        path.write_text("[merge]\n\tdefault = text\n")
        monkeypatch.setenv(f"GIT_CONFIG_{level.upper()}", str(path))
        if level == "system":
            monkeypatch.delenv("GIT_CONFIG_NOSYSTEM")
    elif level == "count":
        for k, v in (("COUNT", "1"), ("KEY_0", "merge.default"), ("VALUE_0", "text")):
            monkeypatch.setenv(f"GIT_CONFIG_{k}", v)
    else:
        monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'merge.default=text'")
    return "merge.default"


@pytest.mark.parametrize("level", ["system", "global", "local", "worktree", "count", "parameters",
                                   "local-driver", "other-driver"])
def test_a_merge_setting_at_any_level_stops_the_merge_tree_test(repo, tmp_path, monkeypatch, level):
    work, origin, github = repo
    squash_merged(work)
    name = driver_setting(work, tmp_path, monkeypatch, level)
    r = gone(work, "feat", "--delete")
    refused(r)
    assert r.stderr.count(f"configuration sets {name}") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_a_configuration_that_cannot_be_read_stops_the_merge_tree_test(repo, tmp_path, monkeypatch):
    work, _, _ = repo
    squash_merged(work)
    shim(tmp_path, monkeypatch, "if '--get-regexp' in sys.argv:\n    sys.exit(128)")
    r = gone(work, "feat", "--delete")
    refused(r)
    assert r.stderr.count("could not be read") == 2, r.stderr


def test_a_callers_own_environment_carries_a_merge_setting(repo):
    work, _, _ = repo
    squash_merged(work)
    tip, target = git(work, "rev-parse", "feat"), git(work, "rev-parse", "main")
    mod = load_tool()
    assert mod.integrated(tip, target, repo=str(work), env=small_env()) == "merge-tree"
    env = {**small_env(), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "merge.default",
           "GIT_CONFIG_VALUE_0": "text"}
    assert mod.integrated(tip, target, repo=str(work), env=env) is None


@pytest.mark.parametrize("where", ["tracked", "info", "attributesFile", "renamed", "subfolder"])
def test_a_union_merge_does_not_hide_a_deleted_line(repo, tmp_path, where):
    work, origin, github = repo
    (work / "deep").mkdir()
    lines = "1\n2\n3\n4\n5\n6\n7\n8\n"
    commit(work, "list.txt", lines)
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "list.txt", lines.replace("2\n", ""))
    publish(work)
    git(work, "checkout", "-q", "main")
    name = "list.txt"
    if where == "renamed":
        name = "moved.txt"
        git(work, "mv", "list.txt", name)
    commit(work, name, lines.replace("2\n", "two\n"))
    attribute = f"{name} merge=union\n"
    if where == "info":
        (work / ".git" / "info").mkdir(exist_ok=True)
        (work / ".git" / "info" / "attributes").write_text(attribute)
    elif where == "attributesFile":
        (tmp_path / "attributes").write_text(attribute)
        git(work, "config", "core.attributesFile", str(tmp_path / "attributes"))
    else:
        commit(work, ".gitattributes", attribute)
    push_main(work)
    r = gone(work / "deep" if where == "subfolder" else work, "feat", "--delete")
    refused(r)
    assert r.stderr.count(f"{name} has merge=union") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_union_on_a_path_the_branch_does_not_change_leaves_a_squash_merge_accepted(repo):
    work, _, _ = repo
    commit(work, ".gitattributes", "base.txt merge=union\n")
    squash_merged(work)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0 and r.stdout.count("integrated: merge-tree") == 2, r.stderr

# -- grafts, which give a commit other parents in this clone only -----------------------------------

def grafted_to_look_merged(work):
    """The line of a grafts file that gives main's tip the unmerged feat as a second parent."""
    feature(work)
    commit(work, "unrelated.txt")
    push_main(work)
    return " ".join(git(work, "rev-parse", x) for x in ("main", "main~1", "feat")) + "\n"


@pytest.mark.parametrize("where", ["info", "variable"])
def test_a_graft_does_not_make_a_branch_merged(repo, tmp_path, monkeypatch, where):
    work, origin, github = repo
    line = grafted_to_look_merged(work)
    if where == "info":
        (work / ".git" / "info").mkdir(exist_ok=True)
        (work / ".git" / "info" / "grafts").write_text(line)
    else:
        (tmp_path / "grafts").write_text(line)
        monkeypatch.setenv("GIT_GRAFT_FILE", str(tmp_path / "grafts"))
    refused(gone(work, "feat", "--delete"))
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_a_graft_is_not_honored_for_a_caller_with_its_own_environment(repo, tmp_path):
    work, _, _ = repo
    (tmp_path / "grafts").write_text(grafted_to_look_merged(work))
    tip, target = git(work, "rev-parse", "feat"), git(work, "rev-parse", "main")
    env = Env({**small_env(), "GIT_GRAFT_FILE": str(tmp_path / "grafts")})
    assert load_tool().integrated(tip, target, repo=str(work), env=env) is None


# -- settings that change what a merge yields --------------------------------------------------------

@pytest.mark.parametrize("target", ["edits", "deletes"])
def test_merge_renormalize_does_not_hide_an_edit(repo, target):
    work, origin, github = repo
    commit(work, "f.txt", "one\ntwo\nthree\n")
    push_main(work)
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "f.txt", "one\nOUT an edit\ntwo\nthree\n")
    publish(work)
    git(work, "checkout", "-q", "main")
    if target == "edits":
        commit(work, "f.txt", "one\ntwo\nthree\nfour\n")
    else:
        git(work, "rm", "-q", "f.txt")
        git(work, "commit", "-q", "-m", "remove f.txt")
    push_main(work)
    # the fixture's own file alone names the command
    (work / ".git" / "info").mkdir(exist_ok=True)
    (work / ".git" / "info" / "attributes").write_text("f.txt filter=strip\n")
    git(work, "config", "filter.strip.clean", "sed /^OUT/d")
    git(work, "config", "merge.renormalize", "true")
    refused(gone(work, "feat", "--delete"))
    assert "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("setting", ["merge.renames", "diff.renames"])
def test_renames_are_detected_whatever_the_clone_says(repo, setting):
    work, origin, github = repo
    commit(work, "f.txt", "1\n2\n3\n4\n5\n6\n7\n8\n")
    push_main(work)
    git(work, "checkout", "-q", "-b", "feat", "main")
    git(work, "rm", "-q", "f.txt")
    git(work, "commit", "-q", "-m", "remove f.txt")
    publish(work)
    git(work, "checkout", "-q", "main")
    git(work, "mv", "f.txt", "g.txt")
    git(work, "commit", "-q", "-m", "rename f.txt")
    push_main(work)
    git(work, "config", setting, "false")
    refused(gone(work, "feat", "--delete"))
    assert "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("setting", ["merge.renameLimit", "diff.renameLimit"])
def test_a_low_rename_limit_does_not_hide_a_deletion(repo, setting):
    work, origin, github = repo
    old = {n: "".join(f"{n} {i}\n" for i in range(9)) for n in ("f1", "f2")}
    for name, text in old.items():
        commit(work, name, text)
    push_main(work)
    git(work, "checkout", "-q", "-b", "feat", "main")
    git(work, "rm", "-q", "f1", "f2")
    git(work, "commit", "-q", "-m", "remove both")
    publish(work)
    git(work, "checkout", "-q", "main")
    git(work, "mv", "f1", "g1")
    git(work, "mv", "f2", "g2")
    for name, text in old.items():      # edited too: an exact rename is found under any limit
        (work / name.replace("f", "g")).write_text(text + "more\n")
    git(work, "commit", "-q", "-a", "-m", "rename both")
    push_main(work)
    git(work, "config", setting, "1")
    refused(gone(work, "feat", "--delete"))
    assert "feat" in heads(origin) and "feat" in heads(github)


# -- a remote branch that is another branch's name ---------------------------------------------------

@pytest.mark.parametrize("args", [(), ("--delete",)], ids=["report", "delete"])
@pytest.mark.parametrize("to,protocol", [("main", None), ("other", None), ("main", "0")],
                         ids=["main", "another", "main-clone-says-protocol-0"])
def test_a_symbolic_ref_is_refused_and_what_it_names_stays(repo, to, protocol, args):
    work, origin, github = repo
    if to == "other":
        feature(work, name="other")
        land_on_main(work, "ff", name="other")
    git(origin, "symbolic-ref", "refs/heads/feat", f"refs/heads/{to}")
    if protocol:
        git(work, "config", "protocol.version", protocol)
    r = gone(work, "feat", *args)
    assert r.returncode == 1 and r.stdout == "", r.stdout + r.stderr
    assert f"origin: refused: feat is a symbolic ref to refs/heads/{to}" in r.stderr, r.stderr
    assert to in heads(origin) and git(origin, "symbolic-ref", "refs/heads/feat") == f"refs/heads/{to}"


def test_the_deletion_sends_no_tag(repo):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    git(work, "tag", "-a", "-m", "local only", "v1", "main")
    git(work, "config", "push.followTags", "true")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0 and r.stdout.count("deleted feat") == 2, r.stderr
    assert git(origin, "tag") == "" and git(github, "tag") == ""


# -- the same tree as the integration branch ---------------------------------------------------------

def squashed_with_a_driver(work, driver):
    """feat edits list.txt in two commits and is squashed into main, under a merge driver."""
    if driver == "union":
        commit(work, ".gitattributes", "list.txt merge=union\n")
    else:
        git(work, "config", "merge.default", "text")
    commit(work, "list.txt", "1\n2\n3\n")
    push_main(work)
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "list.txt", "1\n3\n")
    commit(work, "list.txt", "1\n3\n4\n")
    publish(work)
    git(work, "checkout", "-q", "main")
    land_on_main(work, "squash")


@pytest.mark.parametrize("driver", ["union", "default"])
def test_equal_trees_are_proof_whatever_merge_driver_is_set(repo, driver):
    work, origin, github = repo
    squashed_with_a_driver(work, driver)
    r = gone(work, "feat", "--delete")
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("integrated: same tree") == 2, r.stdout
    assert "feat" not in heads(origin) and "feat" not in heads(github)


@pytest.mark.parametrize("driver", ["union", "default"])
def test_once_the_trees_differ_the_merge_driver_counts_again(repo, driver):
    work, origin, github = repo
    squashed_with_a_driver(work, driver)
    commit(work, "since.txt")
    push_main(work)
    r = gone(work, "feat", "--delete")
    refused(r)
    assert r.stderr.count("merge-tree test does not count") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


def test_equal_trees_are_judged_on_the_remotes_tip_not_the_local_branch(repo):
    work, origin, github = repo
    squashed_with_a_driver(work, "union")
    git(work, "checkout", "-q", "-b", "late", "feat")
    commit(work, "late.txt")
    git(work, "push", "-q", "origin", "late:refs/heads/feat")     # origin's feat moves on; local feat does not
    git(work, "checkout", "-q", "feat")
    commit(work, "unpushed.txt")                                  # local feat differs from github's
    git(work, "checkout", "-q", "main")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and "origin: refused" in r.stderr, r.stdout + r.stderr
    assert "github: deleted feat" in r.stdout and "integrated: same tree" in r.stdout, r.stdout
    assert "feat" in heads(origin) and "feat" not in heads(github)


# -- rules that nothing else holds -------------------------------------------------------------------

def test_the_deletion_names_the_judged_tip_though_another_fetch_came_between(repo, tmp_path, monkeypatch):
    work, origin, github = repo
    feature(work)
    land_on_main(work, "ff")
    late = late_commit(work)
    # before the push, the branch moves on origin and another session's fetch updates the tracking ref
    shim(tmp_path, monkeypatch,
         "if 'push' in sys.argv and 'origin' in sys.argv:\n"
         f"    subprocess.run([REAL, '-C', {str(origin)!r}, 'update-ref', 'refs/heads/feat', {late!r}], check=True)\n"
         f"    subprocess.run([REAL, 'update-ref', 'refs/remotes/origin/feat', {late!r}], check=True)")
    r = gone(work, "feat", "--delete")
    assert r.returncode == 1 and "the deletion did not take" in r.stderr, r.stdout + r.stderr
    assert git(origin, "rev-parse", "refs/heads/feat") == late


def test_union_on_a_file_in_a_subfolder_is_found(repo):
    work, origin, github = repo
    lines = "1\n2\n3\n4\n5\n6\n7\n8\n"
    (work / "deep").mkdir()
    commit(work, "deep/list.txt", lines)
    git(work, "checkout", "-q", "-b", "feat", "main")
    commit(work, "deep/list.txt", lines.replace("2\n", ""))
    publish(work)
    git(work, "checkout", "-q", "main")
    commit(work, "deep/list.txt", lines.replace("2\n", "two\n"))
    commit(work, ".gitattributes", "deep/list.txt merge=union\n")
    push_main(work)
    r = gone(work, "feat", "--delete")
    refused(r)
    assert r.stderr.count("deep/list.txt has merge=union") == 2, r.stderr


@pytest.mark.parametrize("fails", ["'check-attr' in sys.argv",
                                   "'merge-base' in sys.argv and '--is-ancestor' not in sys.argv",
                                   "'diff-tree' in sys.argv and '--stdin' not in sys.argv"],
                         ids=["check-attr", "merge-base", "diff-tree"])
def test_a_git_error_while_looking_for_union_stops_the_merge_tree_test(repo, tmp_path, monkeypatch, fails):
    work, origin, github = repo
    squash_merged(work)
    shim(tmp_path, monkeypatch, f"if {fails}:\n    sys.exit(128)")
    r = gone(work, "feat", "--delete")
    refused(r)
    assert r.stderr.count("which paths have merge=union could not be read") == 2, r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


@pytest.mark.parametrize("changes", ["first", "second"])
def test_union_is_looked_for_from_every_merge_base(repo, changes):
    """feat and main each merge the other's side, so they have two merge bases, and u.txt differs from the
    tip against one of them alone."""
    work, origin, github = repo
    commit(work, "u.txt", "1\n2\n3\n4\n")
    commit(work, ".gitattributes", "u.txt merge=union\n")
    push_main(work)
    for side in ("first", "second"):
        git(work, "checkout", "-q", "-b", side, "main")
        if side == changes:
            commit(work, "u.txt", "1\n3\n4\n")
        else:
            commit(work, f"{side}.txt")
    git(work, "checkout", "-q", "-b", "feat", "second")
    git(work, "merge", "-q", "--no-ff", "-m", "take first", "first")
    publish(work)
    git(work, "checkout", "-q", "main")
    git(work, "merge", "-q", "--ff-only", "first")
    git(work, "merge", "-q", "--no-ff", "-m", "take second", "second")
    commit(work, "since.txt")
    push_main(work)
    assert len(git(work, "merge-base", "--all", "main", "feat").split()) == 2
    r = gone(work, "feat", "--delete")
    assert r.stderr.count("u.txt has merge=union") == 2, r.stdout + r.stderr
    assert "feat" in heads(origin) and "feat" in heads(github)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
