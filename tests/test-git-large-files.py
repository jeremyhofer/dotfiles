#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-large-files, the global pre-commit hook that refuses a staged file over the
repository's size limit.

Run: python3 tests/apply-suites.py run suite-git-large-files
 or: uv run --script tests/test-git-large-files.py [-k <pattern>]

Most cases make real commits in a scratch HOME whose only git config is the hook entry read from
this repository's `dot_gitconfig`, run through the real hook-launcher and the real fleet-decl, so
what is tested is the wiring a machine gets. A fleet manifest names the scratch repository; a case
about applicability changes or removes it. What is held:

* a file over the limit is refused naming its path, its size and the limit, and the same file under
  it commits; the boundary is exact (a file of exactly the limit commits, one byte more does not);
* a generated lockfile (`package-lock.json`, `*.lock`, `pnpm-lock.yaml`) over the limit commits at
  any depth with no `.large-files`, while a file merely named like one (`package-lock.json.bak`) is
  still checked;
* `.large-files`: `limit-kb` raises and lowers the limit, `allow` skips a path (a glob without a
  slash at any depth, one with a slash from the root), an unknown key and a bad limit are errors;
* an added, a modified, a copied and a renamed-and-changed file are each checked; an exact rename
  (the blob already in history) and a deleted file are not, and a Git LFS pointer (a small blob)
  passes;
* a new empty file under a name that a Claude Code sandbox masks (`.mcp.json`, `.bashrc`) is refused, at any
  depth, and one with content, one already in history or one that `allow` names commits;
* a repository the manifest does not list, one tagged `upstream`, a machine with no manifest and a
  machine with no fleet-decl all commit untouched, while an unreadable manifest refuses.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / source_path("private_dot_local/bin")
TOOL = BIN / "executable_git-large-files"
HOOK = "large-files-pre-commit"
KB = 1024


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    for src, name in ((TOOL, "git-large-files"), (BIN / "executable_hook-launcher", "hook-launcher"),
                      (BIN / "executable_fleet-decl", "fleet-decl")):
        shutil.copy(src, bindir / name)
        (bindir / name).chmod(0o755)
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n")
    for key in ("command", "event"):
        val = subprocess.run(["git", "config", "--file", str(ROOT / source_path("dot_gitconfig")), "--get",
                              f"hook.{HOOK}.{key}"], capture_output=True, text=True)
        assert val.returncode == 0, f"dot_gitconfig declares no hook.{HOOK}.{key}"
        subprocess.run(["git", "config", "--file", str(cfg), f"hook.{HOOK}.{key}",
                        val.stdout.strip()], check=True)
    work = tmp_path / "work"
    record = tmp_path / "mani.yaml"
    record.write_text(f"projects:\n  work:\n    scope: {work}\n    tags: [internal]\n")
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.pop("DOTFILES_MISE_SHIMS", None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1",
             XDG_CONFIG_HOME=str(home / ".config"), FLEET_RECORD=str(record),
             PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    run(e, tmp_path, "init", "-q", str(work))
    return work, record, e


def run(e, cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=cwd, env=e, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stderr}")
    return p


def bare_path(e, name="bare-path"):
    """A PATH holding only the tools a hook needs, so a tool the real PATH has (the machine's own
    fleet-decl, say) cannot answer for one a case removed."""
    bare = Path(e["HOME"]) / name
    bare.mkdir(exist_ok=True)
    for tool in ("git", "python3", "yq"):
        found = shutil.which(tool)
        assert found, f"{tool} is needed on PATH by this suite"
        if not (bare / tool).exists():
            (bare / tool).symlink_to(found)
    return bare


def put(w, name, size, fill=b"x"):
    path = w / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(fill * size)


def commit(e, w, *paths):
    run(e, w, "add", "--", *paths)
    return run(e, w, "commit", "-qm", "m", check=False)


def refused(p, *words):
    assert p.returncode != 0, "the commit was not refused"
    assert "git-large-files" in p.stderr, p.stderr
    for word in words:
        assert word in p.stderr, f"{word!r} missing from:\n{p.stderr}"


def test_over_the_default_limit_is_refused_naming_path_size_and_limit(env):
    w, _, e = env
    put(w, "big.bin", 600 * KB)
    p = commit(e, w, "big.bin")
    refused(p, "big.bin", "600.0 KB", "500 KB", "hint:")


def test_under_the_limit_commits(env):
    w, _, e = env
    put(w, "small.bin", 400 * KB)
    assert commit(e, w, "small.bin").returncode == 0


def test_the_limit_is_exact(env):
    w, _, e = env
    put(w, "exact.bin", 500 * KB)
    assert commit(e, w, "exact.bin").returncode == 0, "a file of exactly the limit was refused"
    put(w, "one-more.bin", 500 * KB + 1)
    refused(commit(e, w, "one-more.bin"), "one-more.bin")


def test_a_refused_commit_names_every_file_not_just_the_first(env):
    w, _, e = env
    put(w, "a.bin", 600 * KB)
    put(w, "b.bin", 700 * KB)
    put(w, "ok.txt", 10)
    refused(commit(e, w, "a.bin", "b.bin", "ok.txt"), "a.bin", "b.bin")


def test_config_limit_raises_and_lowers(env):
    w, _, e = env
    (w / ".large-files").write_text("# a bigger repository\nlimit-kb: 2000  # two megabytes\n")
    put(w, "big.bin", 600 * KB)
    assert commit(e, w, ".large-files", "big.bin").returncode == 0
    (w / ".large-files").write_text("limit-kb: 1\n")
    put(w, "mid.bin", 2 * KB)
    refused(commit(e, w, ".large-files", "mid.bin"), "mid.bin", "1 KB")


@pytest.mark.parametrize("path", ["package-lock.json", "web/package-lock.json", "uv.lock",
                                  "Cargo.lock", "yarn.lock", "app/pnpm-lock.yaml"])
def test_a_generated_lockfile_over_the_limit_commits_with_no_config(env, path):
    w, _, e = env
    put(w, path, 811 * KB)
    p = commit(e, w, path)
    assert p.returncode == 0, f"{path} at 811 KB was refused:\n{p.stderr}"


def test_a_file_merely_named_like_a_lockfile_is_checked(env):
    w, _, e = env
    put(w, "package-lock.json.bak", 811 * KB)
    refused(commit(e, w, "package-lock.json.bak"), "package-lock.json.bak")


def test_allow_glob_without_slash_matches_at_any_depth(env):
    w, _, e = env
    (w / ".large-files").write_text("allow: *.png\n")
    put(w, "deep/er/pic.png", 600 * KB)
    assert commit(e, w, ".large-files", "deep/er/pic.png").returncode == 0
    put(w, "deep/er/pic.bin", 600 * KB)
    refused(commit(e, w, "deep/er/pic.bin"), "pic.bin")


def test_allow_glob_with_slash_matches_from_the_root(env):
    w, _, e = env
    (w / ".large-files").write_text("allow: assets/*\n")
    put(w, "assets/x/big.bin", 600 * KB)
    assert commit(e, w, ".large-files", "assets/x/big.bin").returncode == 0
    put(w, "other/assets/big.bin", 600 * KB)
    refused(commit(e, w, "other/assets/big.bin"), "other/assets/big.bin")


@pytest.mark.parametrize("text, fragment", [
    ("limt-kb: 5\n", "unknown key"),
    ("limit-kb: lots\n", "limit-kb"),
    ("limit-kb: 0\n", "limit-kb"),
    ("allow:\n", "allow"),
    ("no colon here\n", "unknown key"),
])
def test_a_bad_config_is_an_error_not_a_pass(env, text, fragment):
    w, _, e = env
    (w / ".large-files").write_text(text)
    put(w, "small.txt", 10)
    run(e, w, "add", ".large-files", "small.txt")
    p = run(e, w, "commit", "-qm", "m", check=False)
    assert p.returncode != 0, "a bad .large-files let the commit through"
    assert fragment in p.stderr and ".large-files:1" in p.stderr, p.stderr
    direct = subprocess.run([sys.executable, str(TOOL)], cwd=w, env=e, capture_output=True, text=True)
    assert direct.returncode == 2, direct.stderr


def test_a_modified_file_is_checked(env):
    w, _, e = env
    put(w, "grow.bin", 10)
    assert commit(e, w, "grow.bin").returncode == 0
    put(w, "grow.bin", 600 * KB)
    refused(commit(e, w, "grow.bin"), "grow.bin")


def test_an_exact_rename_of_a_big_file_commits(env):
    """Moving a file already in history adds no byte to it, so the move is not refused."""
    w, _, e = env
    put(w, "old.bin", 600 * KB)
    run(e, w, "add", "old.bin")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    (w / "moved").mkdir()
    run(e, w, "mv", "old.bin", "moved/new.bin")
    p = run(e, w, "commit", "-qm", "rename", check=False)
    assert p.returncode == 0, p.stderr


def test_a_renamed_and_changed_big_file_is_checked(env):
    w, _, e = env
    put(w, "old.bin", 600 * KB)
    run(e, w, "add", "old.bin")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    run(e, w, "mv", "old.bin", "new.bin")
    put(w, "new.bin", 600 * KB, fill=b"y")
    refused(commit(e, w, "new.bin"), "new.bin")


def test_a_copy_of_a_big_file_is_checked_even_under_copy_detection(env):
    """A user config asking for copy detection must not hide a new path holding a big blob."""
    w, _, e = env
    put(w, "old.bin", 600 * KB)
    run(e, w, "add", "old.bin")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    run(e, w, "config", "diff.renames", "copies")
    (w / "copy.bin").write_bytes((w / "old.bin").read_bytes())
    refused(commit(e, w, "copy.bin"), "copy.bin")


def test_a_deleted_big_file_commits(env):
    w, _, e = env
    put(w, "big.bin", 600 * KB)
    run(e, w, "add", "big.bin")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    run(e, w, "rm", "-q", "big.bin")
    assert run(e, w, "commit", "-qm", "remove it", check=False).returncode == 0


@pytest.mark.parametrize("name", [".mcp.json", ".bashrc", ".claude/settings.json", "docs/research/.gitconfig"])
@pytest.mark.parametrize("mode", [0o444, 0o644])
def test_a_new_empty_file_under_a_name_the_sandbox_masks_is_refused(env, name, mode):
    w, _, e = env
    put(w, name, 0)
    (w / name).chmod(mode)
    put(w, "ok.txt", 10)
    p = commit(e, w, name, "ok.txt")
    refused(p, f"{name}: ", "placeholder", "reset -q")
    assert "ok.txt" not in p.stderr and "Git LFS" not in p.stderr


def test_the_step_it_names_lets_the_rest_commit(env):
    w, _, e = env
    put(w, "a dir/.mcp.json", 0)
    put(w, "ok.txt", 10)
    p = commit(e, w, "a dir/.mcp.json", "ok.txt")
    step = [line.strip() for line in p.stderr.splitlines() if line.startswith("    git ")]
    assert len(step) == 1, p.stderr
    subprocess.run(["sh", "-c", step[0]], cwd=w, env=e, check=True, capture_output=True)
    assert run(e, w, "commit", "-qm", "m", check=False).returncode == 0
    assert run(e, w, "ls-files").stdout.split() == ["ok.txt"]
    assert (w / "a dir/.mcp.json").exists(), "the step deleted the file itself, which a session may have in use"


def test_the_step_works_on_a_file_that_was_filled_since_and_on_no_other_path(env):
    w, _, e = env
    put(w, "app/[id]/.mcp.json", 0)
    put(w, "app/i/.mcp.json", 3)
    run(e, w, "add", "app")
    put(w, "app/[id]/.mcp.json", 5)
    p = run(e, w, "commit", "-qm", "m", check=False)
    step = [line.strip() for line in p.stderr.splitlines() if line.startswith("    git ")]
    assert len(step) == 1, p.stderr
    subprocess.run(["sh", "-c", step[0]], cwd=w, env=e, check=True, capture_output=True)
    assert run(e, w, "ls-files").stdout.split() == ["app/i/.mcp.json"]


def test_a_deleted_empty_file_does_not_hide_a_placeholder(env):
    w, _, e = env
    put(w, "pkg/__init__.py", 0)
    assert commit(e, w, "pkg/__init__.py").returncode == 0
    run(e, w, "rm", "-q", "pkg/__init__.py")
    put(w, ".mcp.json", 0)
    refused(commit(e, w, ".mcp.json"), ".mcp.json: ", "placeholder")


def test_ending_a_merge_is_not_refused_for_a_file_the_other_branch_holds(env):
    w, _, e = env
    put(w, "f.txt", 1)
    commit(e, w, "f.txt")
    run(e, w, "checkout", "-q", "-b", "other")
    put(w, "f.txt", 2)
    put(w, ".profile", 0)
    run(e, w, "add", "f.txt", ".profile")
    run(e, w, "commit", "-qm", "theirs", "--no-verify")
    run(e, w, "checkout", "-q", "main")
    put(w, "f.txt", 3)
    assert commit(e, w, "f.txt").returncode == 0
    assert run(e, w, "merge", "other", check=False).returncode != 0, "the merge was meant to conflict"
    put(w, ".bashrc", 0)
    p = commit(e, w, "f.txt", ".bashrc")
    refused(p, ".bashrc: ")
    assert ".profile: " not in p.stderr, p.stderr
    run(e, w, "rm", "-q", "--cached", ".bashrc")
    assert run(e, w, "commit", "-qm", "merged", check=False).returncode == 0


def test_a_file_of_that_name_with_content_commits_and_so_does_another_empty_file(env):
    w, _, e = env
    (w / ".mcp.json").write_text("{}\n")
    put(w, "pkg/__init__.py", 0)
    put(w, "x.bashrc", 0)
    assert commit(e, w, ".mcp.json", "pkg/__init__.py", "x.bashrc").returncode == 0


def test_an_empty_file_of_that_name_that_history_holds_or_config_allows_commits(env):
    w, _, e = env
    (w / ".bashrc").write_text("x=1\n")
    assert commit(e, w, ".bashrc").returncode == 0
    (w / ".bashrc").write_text("")
    assert commit(e, w, ".bashrc").returncode == 0, "emptying a file that is there was refused"
    (w / ".large-files").write_text("allow: .zshrc\n")
    put(w, ".zshrc", 0)
    assert commit(e, w, ".large-files", ".zshrc").returncode == 0


def test_the_placeholder_names_are_lands():
    """The rule has copies in several tools, so the lists must not drift."""
    import importlib.machinery
    import importlib.util

    def load(tool):
        loader = importlib.machinery.SourceFileLoader(tool.replace("-", "_"), str(BIN / ("executable_" + tool)))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(mod)
        return mod
    assert load("git-large-files").PLACEHOLDER_NAMES == load("land").PLACEHOLDER_NAMES


def test_an_lfs_pointer_passes(env):
    w, _, e = env
    pointer = ("version https://git-lfs.github.com/spec/v1\n"
               "oid sha256:" + "ab" * 32 + "\nsize 734003200\n")
    (w / "video.mp4").write_text(pointer)
    (w / ".gitattributes").write_text("*.mp4 filter=lfs diff=lfs merge=lfs -text\n")
    assert commit(e, w, ".gitattributes", "video.mp4").returncode == 0


def test_many_files_are_all_judged(env):
    w, _, e = env
    for i in range(40):
        put(w, f"f{i}.txt", 10)
    put(w, "zz-big.bin", 600 * KB)
    refused(commit(e, w, "."), "zz-big.bin")


def test_a_repository_the_manifest_does_not_list_is_left_alone(env):
    w, record, e = env
    record.write_text(f"projects:\n  other:\n    scope: {w}-elsewhere\n    tags: [internal]\n")
    put(w, "big.bin", 600 * KB)
    p = commit(e, w, "big.bin")
    assert p.returncode == 0 and "git-large-files" not in p.stderr, p.stderr


def test_an_upstream_tagged_repository_is_left_alone(env):
    w, record, e = env
    record.write_text(f"projects:\n  work:\n    scope: {w}\n    tags: [upstream]\n")
    put(w, "big.bin", 600 * KB)
    assert commit(e, w, "big.bin").returncode == 0


def test_a_machine_with_no_manifest_file_is_left_alone(env):
    w, record, e = env
    record.unlink()
    put(w, "big.bin", 600 * KB)
    p = commit(e, w, "big.bin")
    assert p.returncode == 0 and "git-large-files" not in p.stderr, p.stderr


def test_a_machine_with_no_fleet_decl_is_left_alone(env):
    w, _, e = env
    e = dict(e, PATH=str(bare_path(e)))   # git, python3 and yq, and no fleet-decl
    put(w, "big.bin", 600 * KB)
    assert commit(e, w, "big.bin").returncode == 0
    e = dict(e, PATH=f"{Path(e['HOME'])}/.local/bin{os.pathsep}{e['PATH']}")
    assert commit(e, w, "big.bin").returncode != 0, "with fleet-decl on PATH the file was let through"


def test_an_unreadable_manifest_refuses(env):
    w, record, e = env
    record.write_text("projects: [unclosed\n  - : :\n")
    put(w, "small.txt", 10)
    p = commit(e, w, "small.txt")
    assert p.returncode != 0 and "manifest could not be read" in p.stderr, p.stderr


def test_without_the_hook_flag_the_manifest_is_not_consulted(env):
    w, record, e = env
    record.unlink()
    put(w, "big.bin", 600 * KB)
    run(e, w, "add", "big.bin")
    p = subprocess.run([sys.executable, str(TOOL)], cwd=w, env=e, capture_output=True, text=True)
    assert p.returncode == 1 and "big.bin" in p.stderr, p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
