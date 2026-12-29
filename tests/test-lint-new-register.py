#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for adr-lint and doc-lint reading the register in its new form. Each point has a good
and a bad case: an id found in the register, its `closed/`, the archive `old/` (and
`old/closed/`) and the entry folder `<ID>/state.md`, and an id found nowhere; a part or task id
that resolves to its entry; and no [broken-link] for a link-shaped string in a code span or a
fenced block, while a real broken link beside a code span is still reported."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
ADR_LINT = BIN / "executable_adr-lint"
DOC_LINT = BIN / "executable_doc-lint"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": str(HERE / "git-isolated.gitconfig"),
       "GIT_CONFIG_NOSYSTEM": "1"}


# --- adr-lint ------------------------------------------------------------------------------

def adr_repo(tmp_path, tracker="ABC-0001"):
    adr = tmp_path / "adr"
    adr.mkdir()
    (adr / "0079-a-decision.md").write_text(
        "# ADR-0079: A decision\n- **Status:** Accepted\n- **Date:** 2026-09-22\n"
        "- **Deciders:** J\n- **Tags:** test\n\n> Tracked by %s (the thing).\n\n"
        "## Context\nSomething had to be chosen.\n" % tracker)
    reg = tmp_path / "docs" / "register"
    reg.mkdir(parents=True)
    return adr, reg


def old_entry(path, ident="ABC-0001", adr="ABC-ADR-0079"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nid: %s\ntitle: t\nstatus: active\nowner: j\nverified: 2026-09-22\n"
                    "artifacts:\n  - adr:%s\n---\n" % (ident, adr))


def adr_lint(adr, reg):
    return subprocess.run([sys.executable, str(ADR_LINT), str(adr), "--register", str(reg),
                           "--quiet"], capture_output=True, text=True, env=ENV)


def test_adr_control_open_entry_found(tmp_path):
    adr, reg = adr_repo(tmp_path)
    old_entry(reg / "ABC-0001-t.md")
    r = adr_lint(adr, reg)
    assert "[tracking" not in r.stdout + r.stderr


@pytest.mark.parametrize("where", ["closed/ABC-0001-t.md", "old/ABC-0001-t.md",
                                   "old/closed/ABC-0001-t.md"])
def test_adr_entry_found_in_closed_and_archive(tmp_path, where):
    adr, reg = adr_repo(tmp_path)
    old_entry(reg / where)
    r = adr_lint(adr, reg)
    assert "[tracking" not in r.stdout + r.stderr


def test_adr_archive_entry_still_checked_for_reciprocity(tmp_path):
    adr, reg = adr_repo(tmp_path)
    old_entry(reg / "old" / "ABC-0001-t.md", adr="ABC-ADR-0080")
    assert "one-way" in adr_lint(adr, reg).stdout


def test_adr_new_form_folder_found(tmp_path):
    adr, reg = adr_repo(tmp_path)
    (reg / "ABC-0001").mkdir()
    (reg / "ABC-0001" / "state.md").write_text("# ABC-0001: The thing\n")
    r = adr_lint(adr, reg)
    assert "[tracking" not in r.stdout + r.stderr


def test_adr_folder_without_state_is_not_an_entry(tmp_path):
    adr, reg = adr_repo(tmp_path)
    (reg / "ABC-0001").mkdir()
    assert "no such entry exists" in adr_lint(adr, reg).stdout


def test_adr_id_found_nowhere_is_refused(tmp_path):
    adr, reg = adr_repo(tmp_path, tracker="ABC-0099")
    old_entry(reg / "old" / "ABC-0001-t.md")
    (reg / "ABC-0002").mkdir()
    (reg / "ABC-0002" / "state.md").write_text("# ABC-0002: Other\n")
    assert "ABC-0099 as its tracker, and no such entry exists" in adr_lint(adr, reg).stdout


def test_adr_artifact_pointer_read_in_archive(tmp_path):
    adr, reg = adr_repo(tmp_path)
    old_entry(reg / "old" / "ABC-0001-t.md", adr="ABC-ADR-9999")
    assert "[artifact-record]" in adr_lint(adr, reg).stdout


# --- doc-lint ------------------------------------------------------------------------------

def doc_repo(tmp_path, files=(), dirs=()):
    r = tmp_path / "repo"
    (r / "docs" / "specs").mkdir(parents=True)
    (r / "docs" / "real.md").write_text("# real\n")
    for f in files:
        (r / f).parent.mkdir(parents=True, exist_ok=True)
        (r / f).write_text("# x\n")
    for d in dirs:
        (r / d).mkdir(parents=True, exist_ok=True)
    (r / ".doc-lint").write_text("spec-dirs: docs/specs/\nspec-cutover: 2026-10-01\n"
                                 "own-prefix: ABC\nregister-dir: docs/register/\n")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True, env=ENV)
    return r


def doc_lint(r, name, text, flags=("--blocking-only",)):
    (r / "docs" / name).write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, env=ENV)
    p = subprocess.run([sys.executable, str(DOC_LINT), *flags, "docs/" + name],
                       cwd=r, capture_output=True, text=True, env=ENV)
    return p.stdout + p.stderr


def spec_with_home(home):
    return "# A spec\n\nStatus: draft\n\n## Decisions\n\n- Track it — %s\n" % home


def test_doc_control_plain_id_in_old_form(tmp_path):
    r = doc_repo(tmp_path, ["docs/register/ABC-0012-a-thing.md"])
    assert "[spec-decisions]" not in doc_lint(r, "specs/2026-10-02-a.md", spec_with_home("ABC-0012"))


@pytest.mark.parametrize("path", ["docs/register/closed/ABC-0012-a-thing.md",
                                  "docs/register/old/ABC-0012-a-thing.md",
                                  "docs/register/old/closed/ABC-0012-a-thing.md",
                                  "docs/register/old/ABC-0012.md",
                                  "docs/register/ABC-0012/state.md"])
def test_doc_id_found_by_file_or_folder(tmp_path, path):
    r = doc_repo(tmp_path, [path])
    assert "[spec-decisions]" not in doc_lint(r, "specs/2026-10-02-a.md", spec_with_home("ABC-0012"))


def test_doc_folder_entry_without_files_found_by_directory(tmp_path):
    r = doc_repo(tmp_path, ["docs/register/ABC-0012/history/2026-12-01.md"])
    assert "[spec-decisions]" not in doc_lint(r, "specs/2026-10-02-a.md", spec_with_home("ABC-0012"))


@pytest.mark.parametrize("home", ["ABC-0012.2", "ABC-0012.2.3"])
def test_doc_part_and_task_resolve_to_entry(tmp_path, home):
    r = doc_repo(tmp_path, ["docs/register/ABC-0012/state.md"])
    assert "[spec-decisions]" not in doc_lint(r, "specs/2026-10-02-a.md", spec_with_home(home))


@pytest.mark.parametrize("home", ["ABC-0012", "ABC-0012.2", "ABC-0012.2.3"])
def test_doc_missing_id_still_flagged(tmp_path, home):
    r = doc_repo(tmp_path, ["docs/register/ABC-0013/state.md",
                            "docs/register/old/ABC-0014-x.md"])
    assert "does not resolve to an entry" in doc_lint(r, "specs/2026-10-02-a.md",
                                                      spec_with_home(home))


def test_doc_id_prefix_of_another_id_does_not_resolve(tmp_path):
    r = doc_repo(tmp_path, ["docs/register/ABC-00123/state.md"])
    assert "does not resolve" in doc_lint(r, "specs/2026-10-02-a.md", spec_with_home("ABC-0012"))


# --- doc-lint: code spans and fences ---------------------------------------------------------

SPAN_TABLE = "| a | b |\n|---|---|\n| x | `['\\\"](accent\\|muted\\|context)` |\n"


def test_doc_span_in_table_cell_not_broken_link(tmp_path):
    r = doc_repo(tmp_path)
    assert "[broken-link]" not in doc_lint(r, "t.md", SPAN_TABLE)


def test_doc_double_backtick_span_not_broken_link(tmp_path):
    r = doc_repo(tmp_path)
    out = doc_lint(r, "t.md", "| x | ``a ` b`` and ``['\\\"](q\\|w)`` |\n")
    assert "[broken-link]" not in out


def test_doc_real_broken_link_beside_span_flagged(tmp_path):
    r = doc_repo(tmp_path)
    out = doc_lint(r, "t.md", "| `['\\\"](accent\\|muted)` | [gone](missing.md) |\n")
    assert "[broken-link]" in out and "missing.md" in out and "accent" not in out


def test_doc_fenced_block_not_broken_link(tmp_path):
    r = doc_repo(tmp_path)
    assert "[broken-link]" not in doc_lint(r, "t.md", "```\n[x](nowhere.md)\n```\n")


def test_doc_longer_fence_holds_a_shorter_one(tmp_path):
    r = doc_repo(tmp_path)
    text = "````\n```\n[x](nowhere.md)\n```\n[y](nowhere2.md)\n````\n"
    assert "[broken-link]" not in doc_lint(r, "t.md", text)


def test_doc_text_after_a_fence_is_read_again(tmp_path):
    r = doc_repo(tmp_path)
    text = "````\n```\n````\n[y](nowhere2.md)\n"
    assert "[broken-link]" in doc_lint(r, "t.md", text)


def test_doc_inline_triple_backtick_line_is_not_a_fence(tmp_path):
    r = doc_repo(tmp_path)
    text = "``` inline ``` text\n[y](nowhere2.md)\n"
    assert "[broken-link]" in doc_lint(r, "t.md", text)


def test_doc_tilde_fence_not_closed_by_backticks(tmp_path):
    r = doc_repo(tmp_path)
    assert "[broken-link]" not in doc_lint(r, "t.md", "~~~\n```\n[y](nowhere.md)\n~~~\n")


def test_doc_link_in_span_does_not_make_dangling_path(tmp_path):
    r = doc_repo(tmp_path)
    assert "[dangling-path]" not in doc_lint(r, "t.md", "Syntax `[x](docs/gone.md)` quoted.\n", ())


CUT_ROW = ("| step | command | note |\n|---|---|---|\n"
           "| one | folds into `mu | `rg -l \"a\\|b\" \\| while read -r f; do x \"['\\\"]"
           "(red\\|blue\\|green)['\\\"]\" \"$f\"; done` | ok |\n")


def test_doc_cut_off_span_in_one_cell_does_not_pair_into_the_next(tmp_path):
    r = doc_repo(tmp_path)
    assert "[broken-link]" not in doc_lint(r, "t.md", CUT_ROW)


def test_doc_real_broken_link_in_a_cell_beside_a_cut_off_span_flagged(tmp_path):
    r = doc_repo(tmp_path)
    row = CUT_ROW.replace("| ok |", "| [gone](missing.md) |")
    out = doc_lint(r, "t.md", row)
    assert "[broken-link]" in out and "missing.md" in out and "red" not in out


def test_doc_cut_off_span_outside_a_table_keeps_whole_line_reading(tmp_path):
    r = doc_repo(tmp_path)
    assert "[broken-link]" in doc_lint(r, "t.md", CUT_ROW.splitlines()[2] + "\n")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-s", *sys.argv[1:]]))
