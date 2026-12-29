#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for typo-lint, the global pre-commit hook that refuses a commit whose added lines hold a
common misspelling (codespell's default dictionaries).

Run: python3 tests/apply-suites.py run suite-typo-lint
 or: uv run --script tests/test-typo-lint.py [-k <pattern>]

Most cases make real commits in a scratch HOME whose only git config is the hook entry read from
this repository's `dot_gitconfig`, run through the real hook-launcher and the real fleet-decl, with
a fleet manifest naming the scratch repository. The misspelling is `teh`, built here without being
spelled out, so this file does not trip a spellchecker over the repository. What is held:

* a misspelling on an ADDED line is refused naming its file and line; the same word on a line the
  commit did not add, or a clean change, commits; only the added line of a file is judged;
* `.codespellrc`: `ignore-words-list` is honored natively by codespell and `skip` is applied by the
  tool to paths (a file name glob, a directory, a path glob); the built-in lockfile skip works with
  no `.codespellrc`; an inline `codespell:ignore` works; a `.codespellrc` that cannot be parsed
  is an error;
* a binary file, a deleted file and a pure rename are not judged;
* the British-to-American dictionary is NOT in use (that is us-spelling-lint's);
* a repository the manifest does not list, one tagged `upstream`, a machine with no manifest and a
  machine with no fleet-decl commit untouched, an unreadable manifest refuses, and with codespell
  missing the tool exits 2.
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
TOOL = BIN / "executable_typo-lint"
HOOK = "typo-lint-pre-commit"
TYPO = "t" + "eh"          # a codespell default-dictionary word, not spelled out here
FIX = "the"


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    for src, name in ((TOOL, "typo-lint"), (BIN / "executable_hook-launcher", "hook-launcher"),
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
    for tool in ("git", "python3", "yq", "codespell"):
        found = shutil.which(tool)
        assert found, f"{tool} is needed on PATH by this suite"
        if not (bare / tool).exists():
            (bare / tool).symlink_to(found)
    return bare


def put(w, name, text):
    path = w / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def commit(e, w, *paths):
    run(e, w, "add", "--", *paths)
    return run(e, w, "commit", "-qm", "m", check=False)


def refused(p, *words):
    assert p.returncode != 0, "the commit was not refused"
    for word in words:
        assert word in p.stdout + p.stderr, f"{word!r} missing from:\n{p.stdout}{p.stderr}"


def test_a_typo_on_an_added_line_is_refused_with_file_and_line(env):
    w, _, e = env
    put(w, "notes.txt", f"one\ntwo\nsee {TYPO} cat\nfour\n")
    refused(commit(e, w, "notes.txt"), f"notes.txt:3: {TYPO} ==> {FIX}", "hint:")


def test_a_clean_change_commits(env):
    w, _, e = env
    put(w, "notes.txt", "one\nsee the cat\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_a_typo_on_an_unchanged_line_passes_and_an_added_one_beside_it_does_not(env):
    w, _, e = env
    put(w, "notes.txt", f"old {TYPO} line\nb\n")
    run(e, w, "add", "notes.txt")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    put(w, "notes.txt", f"old {TYPO} line\nb\nc fine\n")
    assert commit(e, w, "notes.txt").returncode == 0, "an old line was judged"
    put(w, "notes.txt", f"old {TYPO} line\nb\nc fine\nnew {TYPO} line\n")
    p = commit(e, w, "notes.txt")
    refused(p, "notes.txt:4")
    assert "notes.txt:1" not in p.stdout, "the old line was reported beside the new one"


def test_each_file_is_reported_under_its_own_name(env):
    w, _, e = env
    put(w, "a/clean.txt", "fine\n")
    put(w, "b/dirty.txt", f"fine\n{TYPO}\n")
    p = commit(e, w, "a", "b")
    refused(p, "b/dirty.txt:2")
    assert "clean.txt" not in p.stdout


def test_a_path_with_a_space_is_judged_under_its_name(env):
    w, _, e = env
    put(w, "my notes.txt", f"{TYPO}\n")
    refused(commit(e, w, "my notes.txt"), "my notes.txt:1")


def test_british_spellings_are_not_this_hooks_business(env):
    w, _, e = env
    put(w, "notes.txt", "the behaviour of the colour\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_ignore_words_list_in_codespellrc_is_honored(env):
    w, _, e = env
    put(w, ".codespellrc", f"[codespell]\nignore-words-list = {TYPO},other\n")
    put(w, "notes.txt", f"{TYPO}\n")
    assert commit(e, w, ".codespellrc", "notes.txt").returncode == 0


def test_skip_in_codespellrc_drops_files_dirs_and_globs(env):
    w, _, e = env
    put(w, ".codespellrc", "[codespell]\nskip = *.min.js, vendor, docs/gen/*.txt\n")
    put(w, "app.min.js", f"{TYPO}\n")
    put(w, "vendor/lib/x.txt", f"{TYPO}\n")
    put(w, "docs/gen/out.txt", f"{TYPO}\n")
    assert commit(e, w, ".codespellrc", "app.min.js", "vendor", "docs").returncode == 0
    put(w, "src/own.txt", f"{TYPO}\n")
    refused(commit(e, w, "src"), "src/own.txt:1")


def test_the_default_skip_covers_lockfiles_without_a_codespellrc(env):
    w, _, e = env
    put(w, "package-lock.json", f'{{"{TYPO}": 1}}\n')
    put(w, "deep/pnpm-lock.yaml", f"{TYPO}: 1\n")
    put(w, "Cargo.lock", f"{TYPO}\n")
    assert commit(e, w, ".").returncode == 0
    put(w, "package.json", f'{{"{TYPO}": 1}}\n')
    refused(commit(e, w, "package.json"), "package.json:1")


def test_inline_ignore_comment_is_honored(env):
    w, _, e = env
    put(w, "notes.txt", f"{TYPO} # codespell:ignore {TYPO}\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_an_unparsable_codespellrc_is_an_error(env):
    w, _, e = env
    put(w, ".codespellrc", "this is not an ini file\n[unclosed\n")
    put(w, "notes.txt", "fine\n")
    p = commit(e, w, ".codespellrc", "notes.txt")
    assert p.returncode != 0 and "cannot read" in p.stderr and ".codespellrc" in p.stderr, p.stderr


def test_a_binary_file_is_skipped(env):
    w, _, e = env
    (w / "blob.dat").write_bytes(b"\0\1\2" + TYPO.encode() + b"\n\0")
    assert commit(e, w, "blob.dat").returncode == 0


def test_a_deleted_file_and_a_pure_rename_are_not_judged(env):
    w, _, e = env
    put(w, "old.txt", f"{TYPO}\n")
    put(w, "gone.txt", f"{TYPO}\n")
    run(e, w, "add", ".")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    run(e, w, "mv", "old.txt", "new.txt")
    run(e, w, "rm", "-q", "gone.txt")
    assert run(e, w, "commit", "-qm", "move and delete", check=False).returncode == 0


def test_a_repository_the_manifest_does_not_list_is_left_alone(env):
    w, record, e = env
    record.write_text(f"projects:\n  other:\n    scope: {w}-elsewhere\n    tags: [internal]\n")
    put(w, "notes.txt", f"{TYPO}\n")
    p = commit(e, w, "notes.txt")
    assert p.returncode == 0 and TYPO not in p.stdout + p.stderr


def test_an_upstream_tagged_repository_is_left_alone(env):
    w, record, e = env
    record.write_text(f"projects:\n  work:\n    scope: {w}\n    tags: [upstream]\n")
    put(w, "notes.txt", f"{TYPO}\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_a_machine_with_no_manifest_file_is_left_alone(env):
    w, record, e = env
    record.unlink()
    put(w, "notes.txt", f"{TYPO}\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_a_machine_with_no_fleet_decl_is_left_alone(env):
    w, _, e = env
    e = dict(e, PATH=str(bare_path(e)))   # git, python3, yq and codespell, and no fleet-decl
    put(w, "notes.txt", f"{TYPO}\n")
    assert commit(e, w, "notes.txt").returncode == 0
    e = dict(e, PATH=f"{Path(e['HOME'])}/.local/bin{os.pathsep}{e['PATH']}")
    assert commit(e, w, "notes.txt").returncode != 0, "with fleet-decl on PATH the typo was let through"


def test_an_unreadable_manifest_refuses(env):
    w, record, e = env
    record.write_text("projects: [unclosed\n  - : :\n")
    put(w, "notes.txt", "fine\n")
    p = commit(e, w, "notes.txt")
    assert p.returncode != 0 and "manifest could not be read" in p.stderr, p.stderr


def test_without_the_hook_flag_the_manifest_is_not_consulted(env):
    w, record, e = env
    record.unlink()
    put(w, "notes.txt", f"{TYPO}\n")
    run(e, w, "add", "notes.txt")
    p = subprocess.run([sys.executable, str(TOOL)], cwd=w, env=e, capture_output=True, text=True)
    assert p.returncode == 1 and "notes.txt:1" in p.stdout, p.stdout + p.stderr


def test_with_codespell_missing_the_tool_exits_2(env):
    w, _, e = env
    bare = bare_path(e, "no-codespell")      # the tools of bare_path, minus codespell
    (bare / "codespell").unlink(missing_ok=True)
    (bare / "fleet-decl").symlink_to(Path(e["HOME"]) / ".local/bin/fleet-decl")
    put(w, "notes.txt", f"{TYPO}\n")
    run(e, w, "add", "notes.txt")
    e2 = dict(e, PATH=str(bare))
    p = subprocess.run([sys.executable, str(TOOL), "--hook", "pre-commit"], cwd=w, env=e2,
                       capture_output=True, text=True)
    assert p.returncode == 2 and "codespell" in p.stderr, (p.returncode, p.stdout, p.stderr)
    # The same run with codespell on PATH reports the finding, so the 2 above was the missing engine.
    p = subprocess.run([sys.executable, str(TOOL), "--hook", "pre-commit"], cwd=w, env=e,
                       capture_output=True, text=True)
    assert p.returncode == 1, (p.returncode, p.stdout, p.stderr)


def run_tool(e, w, *args, cap_mb=None):
    """Run the tool directly in W, optionally under an address-space cap (Linux)."""
    pre = None
    if cap_mb is not None:
        import resource
        limit = cap_mb * 1024 * 1024
        pre = lambda: resource.setrlimit(resource.RLIMIT_AS, (limit, limit))   # noqa: E731
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=w, env=e, capture_output=True,
                          text=True, preexec_fn=pre)


@pytest.mark.skipif(sys.platform != "linux", reason="needs RLIMIT_AS to cap address space")
def test_a_very_large_commit_is_judged_in_bounded_memory(env):
    # Measured on the unmodified tool: this fixture (3000 files, about 20 MB of added text) needs
    # more than the cap below, because the whole diff and every added line were held at once.
    w, _, e = env
    for i in range(3000):
        put(w, f"d{i % 50}/f{i}.txt", "".join(
            f"line {j} of file {i} some ordinary words here and more words to pad\n"
            for j in range(100)))
    put(w, "d7/planted.txt", f"fine\nsee {TYPO} cat\n")
    run(e, w, "add", "-A")
    p = run_tool(e, w, cap_mb=100)
    assert p.returncode == 1, (p.returncode, p.stdout[-300:], p.stderr[-600:])
    assert f"d7/planted.txt:2: {TYPO} ==> {FIX}" in p.stdout
    assert p.stdout.count("==>") == 1, "a finding other than the planted one"


def test_a_whitespace_only_reformat_does_not_resurface_an_old_typo(env):
    w, _, e = env
    put(w, "notes.txt", f"keep\nold {TYPO} line\n")
    run(e, w, "add", "notes.txt")
    run(e, w, "commit", "-qm", "planted", "--no-verify")
    put(w, "notes.txt", f"keep\n    old {TYPO} line\n")        # indented, nothing else changed
    assert commit(e, w, "notes.txt").returncode == 0, "a reindented old line was judged"
    put(w, "notes.txt", f"keep\n    old {TYPO} line\n  \t\n")
    assert commit(e, w, "notes.txt").returncode == 0


def test_a_changed_line_is_still_judged_whole_after_the_whitespace_rule(env):
    w, _, e = env
    put(w, "notes.txt", "keep\nold line\n")
    run(e, w, "add", "notes.txt")
    run(e, w, "commit", "-qm", "base")
    put(w, "notes.txt", f"keep\n    old {TYPO} line\n")        # reindented AND a new word
    refused(commit(e, w, "notes.txt"), "notes.txt:2")


def test_locale_and_gettext_files_are_skipped_by_default(env):
    w, _, e = env
    for name in ("locales/en.json", "src/i18n/de.json", "locale/fr/app.json", "po/app.po",
                 "po/app.pot"):
        put(w, name, f'{{"{TYPO}": "{TYPO}"}}\n')
    assert commit(e, w, ".").returncode == 0
    put(w, "config/en.json", f'{{"{TYPO}": 1}}\n')              # a JSON file outside a locale dir
    put(w, "locales/notes.md", f"{TYPO}\n")                     # only JSON is skipped in one
    p = commit(e, w, ".")
    refused(p, "config/en.json:1", "locales/notes.md:1")


def merge_fixture(e, w, branches):
    """main and each branch add their own file holding a typo (committed past the hook); returns
    after leaving main checked out."""
    put(w, "base.txt", "base\n")
    run(e, w, "add", "base.txt")
    run(e, w, "commit", "-qm", "base")
    for name in branches:
        run(e, w, "checkout", "-q", "-b", name, "main")
        put(w, f"{name}.txt", f"{name} {TYPO}\n")
        run(e, w, "add", f"{name}.txt")
        run(e, w, "commit", "-qm", name, "--no-verify")
    run(e, w, "checkout", "-q", "main")
    put(w, "main.txt", f"main {TYPO}\n")
    run(e, w, "add", "main.txt")
    run(e, w, "commit", "-qm", "main", "--no-verify")


def test_a_merge_is_checked_only_for_the_lines_it_adds_against_every_parent(env):
    w, _, e = env
    merge_fixture(e, w, ["side"])
    run(e, w, "merge", "-q", "--no-commit", "--no-ff", "side")
    p = run(e, w, "commit", "-qm", "merge", check=False)
    assert p.returncode == 0, f"a typo already committed on a parent was refused:\n{p.stdout}"


def test_an_octopus_merge_is_checked_against_every_parent(env):
    w, _, e = env
    merge_fixture(e, w, ["one", "two"])
    run(e, w, "merge", "-q", "--no-commit", "one", "two")
    assert len((w / ".git/MERGE_HEAD").read_text().split()) == 2
    p = run(e, w, "commit", "-qm", "octopus", check=False)
    assert p.returncode == 0, f"a typo already committed on a parent was refused:\n{p.stdout}"


def test_a_typo_in_a_conflict_resolution_is_refused(env):
    w, _, e = env
    put(w, "c.txt", "one\nbase line\nthree\n")
    run(e, w, "add", "c.txt")
    run(e, w, "commit", "-qm", "base")
    run(e, w, "checkout", "-q", "-b", "side")
    put(w, "c.txt", "one\nside line\nthree\n")
    run(e, w, "commit", "-qam", "side")
    run(e, w, "checkout", "-q", "main")
    put(w, "c.txt", "one\nmain line\nthree\n")
    run(e, w, "commit", "-qam", "main")
    assert run(e, w, "merge", "side", check=False).returncode != 0
    put(w, "c.txt", f"one\nresolved {TYPO} line\nthree\n")
    refused(commit(e, w, "c.txt"), f"c.txt:2: {TYPO} ==> {FIX}")


def test_a_merge_whose_parent_diff_fails_falls_back_to_every_added_line(env):
    w, _, e = env
    merge_fixture(e, w, ["side"])
    run(e, w, "merge", "-q", "--no-commit", "--no-ff", "side")
    (w / ".git/MERGE_HEAD").write_text("0" * 40 + "\n")   # a parent git cannot resolve
    p = run_tool(e, w)
    assert p.returncode == 1 and "side.txt:1" in p.stdout, (p.returncode, p.stdout, p.stderr)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
