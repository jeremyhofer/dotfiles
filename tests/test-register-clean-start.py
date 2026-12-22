#!/usr/bin/env -S uv run --script
# run-all: serial
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `register clean-start --draft FILE`, the one-time move of a register to the new form
(skill register-standard, references/clean-start.md), and for `register-lint --draft FILE --json`,
through which it reads the draft.

Run: python3 tests/apply-suites.py run test-register-clean-start.py

What is held:
  1. `register-lint --draft FILE --json` prints one object: the findings, and the model (the order
     lines, the order lines with no id, the entries with their parts, the other headings and the
     mapping rows), each item with its draft line. `register` reads the draft by running it,
     found by name or through REGISTER_LINT_CMD, and holds no copy of its heading rules.
  2. The move: each entry's file and `closed/` go into `old/`; every other file of the register
     stays and is named. A folder for each entry of the draft, `INTENT.md`, `old/MAP.md`, and
     `<new id>/friction.md` where an old standing entry with a Friction list goes whole to one.
  3. The map is read from the draft's mapping section, else from its `From` endings. A task row
     keeps its number and its quote.
  4. References: a link, a code-span path and a bare path to a moved file are corrected in every
     markdown file outside `.doc-lint`'s `frozen:` list, dated records included; a fenced path and
     a file that is not markdown are left alone and printed with file and line. A frozen file that
     the move itself moves has the links the move breaks corrected, and no other byte changed.
     A link whose text wraps a line is read as any other; a blank line ends it.
  5. A code-span path in the draft that names no file from the repository root is tried from the
     draft's folder, then the folder above it, and written from the root.
  6. The real run refuses in nine cases (a tracked change, a `--draft` finding, the tag missing
     or not at HEAD, the count check, a task row, a draft path naming no file, a file at a path
     the move writes, a path the repository ignores, two standing Friction lists), and writes
     nothing then. Any other untracked file stops nothing. A dry run
     alone writes nothing; `--dry-run --write` renders the tree unstaged, and stops only at a
     tracked change or an occupied path. A `frozen:` value that holds a `*` stops every run before
     anything is written. No run commits or sets a tag; the real run stages by name what it moved,
     wrote or changed. Each line that still names an old path is listed.
  7. The skill pages say what the script does."""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REG = os.environ.get("REGISTER_BIN", str(HERE.parent / "private_dot_local/bin/executable_register"))
LINT = HERE.parent / "private_dot_local" / "bin" / "executable_register-lint"
REFS = HERE.parent / "dot_claude" / "skills" / "register-standard" / "references"
INIT = "docs/initiatives/ABC-0001-alpha"
TAG = "register-old-form"

OLD = """---
id: {id}
title: {title}
status: {status}
owner: someone
verified: 2026-12-01
---

# {id} — {title}

## Next action
Do the thing.

{body}
## History
"""
FRICTION = """### Done when
- The list is read each week.

### Friction

The lines, one each.

1. [ ] 2026-12-01: the first open line. Solver: a seat.
   It goes on here.
2. [x] 2026-12-01: a done line.
3. [ ] 2026-12-02: the second open line.
4. [x] 2026-12-03: done, and the highest number.
"""
DRAFT = """# The draft

## Order

### Now

- ABC-0005: First new. Ahead by the human's word.

### Next

### Later

- ABC-0006: Second new

## ABC-0005: First new

- **What:** the first. Its plan is `plans/p.md`, its note `extra/e.md`, its map `docs/register/old/MAP.md`.
- **Wanted:** at question 2. See "Notes on it". Not `~/.netrc`, `/tmp` or `<new id>/friction.md`.
- **Goals:** g.
- **Non-goals:** n.
- **Agreed:** not yet.
- **Status:** active
- **Parts:**
  - ABC-0005.1 One: active
- **Where it stands:** at the start.
- **Done when:** it is done.

### ABC-0005.1: One

- **Status:** active
- **Done when:** the part is done.

- [ ] ABC-0005.1.1 Do the first thing. From ABC-0001, whole.
  It goes on here.
- [x] ABC-0005.1.2 Did the second. Proof: a run.

## ABC-0006: Second new

- **What:** the second.
- **Wanted:** not yet spoken.
- **Goals:** g.
- **Non-goals:** n.
- **Agreed:** not yet.
- **Status:** queued
- **Parts:**
  - ABC-0006.1 One: queued
- **Where it stands:** not started.
- **Done when:** it is done.

### ABC-0006.1: One

- **Status:** queued
- **Done when:** the part is done.

- [ ] ABC-0006.1.1 Do it. From ABC-0001, task 2.

## Standing work

## ABC-0007: Friction

- **What:** the list.
- **Wanted:** kept.
- **Goals:** each line names who solves it.
- **Non-goals:** no log.
- **Agreed:** not yet.
- **Status:** standing, read weekly.

## Notes on it

Free text.

## Mapping, old to new

| Old item | Goes to | Note |
| --- | --- | --- |
| ABC-0001 | ABC-0005.1 |  |
| ABC-0001 task 2 | ABC-0006.1 | starts "Second open" |
| ABC-0003 | ABC-0007 | standing; a new number |
| ABC-0008 | ABC-0005 | closed since the draft |
| ABC-0008 task 1 | ABC-0005.1 | starts "Gone by now" |
"""


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid")
    return subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false",
                           "-c", "tag.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                          capture_output=True, text=True, env=env, check=True).stdout


def write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_repo(root, draft=DRAFT, tag=True, friction_status="standing"):
    repo = root / "repo"
    r = "docs/register"
    write(repo, r + "/README.md", "# The register\n\nSee [alpha](ABC-0001-alpha.md).\n")
    tasks = ("### Tasks\n- [ ] First open\n- [x] Ticked one\n- [ ] Second open\n- [ ] Third open\n"
             "\nSee [its plan](../initiatives/ABC-0001-alpha/plans/p.md).\n")
    write(repo, r + "/ABC-0001-alpha.md", OLD.format(id="ABC-0001", title="Alpha", status="active",
                                                     body=tasks))
    write(repo, r + "/ABC-0002-beta.md", OLD.format(id="ABC-0002", title="Beta", status="queued",
                                                    body=""))
    write(repo, r + "/ABC-0003-friction.md", OLD.format(
        id="ABC-0003", title="Friction", status=friction_status, body=FRICTION))
    write(repo, r + "/closed/ABC-0004-old.md", OLD.format(
        id="ABC-0004", title="Old", status="done",
        body="Was [alpha](../ABC-0001-alpha.md); [plan](../../initiatives/ABC-0001-alpha/plans/p.md).\n"))
    write(repo, r + "/closed/ABC-0008-gamma.md", OLD.format(
        id="ABC-0008", title="Gamma", status="done", body="### Tasks\n- [x] Gone by now\n"))
    write(repo, INIT + "/plans/p.md", "# A plan\n")
    write(repo, INIT + "/plans/extra/e.md", "# A note\n")
    write(repo, INIT + "/plans/draft.md", draft)
    write(repo, INIT + "/README.md", "\n".join([
        "# Alpha", "",
        "- Entry: [`ABC-0001-alpha.md`](../../register/ABC-0001-alpha.md).",
        "- Old: `docs/register/closed/ABC-0004-old.md`, and docs/register/ABC-0002-beta.md.",
        "- The register itself, `docs/register/`, its order `docs/register/INTENT.md`, and its "
        "README `docs/register/README.md`.",
        "", "```", "cat docs/register/ABC-0002-beta.md", "```", ""]))
    write(repo, INIT + "/handoffs/2026-12-01-handoff.md",
          "# Handoff\n\nRead `docs/register/ABC-0002-beta.md` first.\n")
    write(repo, "docs/adr/0001-a-decision.md",
          "# A decision\n\nIts entry: [beta](../register/ABC-0002-beta.md).\n")
    write(repo, "frozen/snap.md", "[alpha](../docs/register/ABC-0001-alpha.md)\n")
    write(repo, "notes.txt", "first line\ndocs/register/ABC-0001-alpha.md\n")
    write(repo, ".doc-lint", "frozen: frozen/\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    git(repo, "remote", "add", "origin", str(root / "nowhere.git"))
    if tag:
        git(repo, "tag", TAG)
    return repo


def env_with(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["REGISTER_LINT_CMD"] = "%s %s" % (sys.executable, LINT)
    env.update(extra)
    return env


def run(repo, *extra, dry=True, write=True, env=None):
    """The move on the fixture. A dry run here renders the tree (`--write`) unless write=False,
    so a test can read what the move would write."""
    args = [sys.executable, REG, "--root", str(repo / "docs/register"), "clean-start",
            "--draft", str(repo / INIT / "plans/draft.md"), *extra]
    if dry:
        args.append("--dry-run")
        if write:
            args.append("--write")
    return subprocess.run(args, capture_output=True, text=True, env=env or env_with(), cwd=repo)


def read(repo, rel):
    return (repo / rel).read_text(encoding="utf-8")


def status(repo):
    return git(repo, "status", "--porcelain", "--untracked-files=all")


def lines_of(out, kind):
    return [l for l in out.splitlines() if l.strip().startswith("[%s]" % kind)]


@pytest.fixture
def moved(tmp_path):
    """The real run on the good fixture: it goes ahead."""
    repo = make_repo(tmp_path)
    head = git(repo, "rev-parse", "HEAD")
    res = run(repo, dry=False)
    return repo, res, head


# 1. register-lint --draft --json, and register reading through it --------------------------
def test_lint_json_prints_findings_and_model(tmp_path):
    repo = make_repo(tmp_path)
    draft = repo / INIT / "plans/draft.md"
    r = subprocess.run([sys.executable, str(LINT), "--draft", str(draft), "--json"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    obj = json.loads(r.stdout)
    assert obj["findings"] == []
    m = obj["model"]
    text = DRAFT.splitlines()
    line = lambda s: next(i for i, l in enumerate(text, 1) if l.startswith(s))
    assert m["order"]["now"] == [{"id": "ABC-0005", "line": line("- ABC-0005:"),
                                  "text": "First new. Ahead by the human's word."}]
    assert m["order"]["next"] == [] and m["order"]["later"][0]["id"] == "ABC-0006"
    assert m["no_id"] == []
    e = m["entries"]["ABC-0005"]
    assert e["title"] == "First new" and e["line"] == line("## ABC-0005:")
    assert e["status"] == "active" and m["entries"]["ABC-0007"]["status"] == "standing"
    assert [n for n, _ in e["state"]][0] == line("## ABC-0005:") + 1
    p = e["parts"][0]
    assert (p["n"], p["name"], p["line"]) == (1, "One", line("### ABC-0005.1:"))
    assert any(t.startswith("- [ ] ABC-0005.1.1") for _, t in p["lines"])
    assert {"text": "Notes on it", "line": line("## Notes on it")} in m["headings"]
    assert m["map"]["line"] == line("## Mapping")
    assert m["map"]["rows"][1] == {"line": line("| ABC-0001 task 2"), "old": "ABC-0001 task 2",
                                   "to": "ABC-0006.1", "note": 'starts "Second open"'}


def test_lint_json_names_a_finding_and_the_line_with_no_id(tmp_path):
    draft = DRAFT.replace("### Next\n", "### Next\n\n- Measuring the work. No id yet.\n")
    f = tmp_path / "d.md"
    f.write_text(draft)
    r = subprocess.run([sys.executable, str(LINT), "--draft", str(f), "--json"],
                       capture_output=True, text=True)
    assert r.returncode == 1
    obj = json.loads(r.stdout)
    assert [x["kind"] for x in obj["findings"]] == ["order-no-id"]
    assert set(obj["findings"][0]) == {"kind", "where", "text"}
    n = draft.splitlines().index("- Measuring the work. No id yet.") + 1
    assert obj["model"]["no_id"] == [{"group": "next", "line": n,
                                      "text": "- Measuring the work. No id yet."}]


def test_register_holds_no_copy_of_the_heading_rules():
    src = Path(REG).read_text()
    for name in ("def parse_draft", "DRAFT_ENTRY_HEAD", "DRAFT_PART_HEAD", "DRAFT_TASK"):
        assert name not in src, name


def test_register_runs_the_lint_that_register_lint_cmd_names(tmp_path):
    repo = make_repo(tmp_path)
    mark = tmp_path / "called"
    stub = tmp_path / "stub.py"
    stub.write_text("import pathlib, runpy, sys\npathlib.Path(%r).write_text(' '.join(sys.argv[1:]))\n"
                    "sys.argv = [%r] + sys.argv[1:]\nrunpy.run_path(%r, run_name='__main__')\n"
                    % (str(mark), str(LINT), str(LINT)))
    res = run(repo, env=env_with(REGISTER_LINT_CMD="%s %s" % (sys.executable, stub)))
    assert res.returncode == 0, res.stdout + res.stderr
    assert mark.read_text().endswith("--json") and "--draft" in mark.read_text()


def test_register_finds_register_lint_by_name(tmp_path):
    repo = make_repo(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "register-lint"
    shim.write_text("#!/bin/sh\necho called >> %s\nexec %s %s \"$@\"\n"
                    % (tmp_path / "by-name", sys.executable, LINT))
    shim.chmod(0o755)
    env = env_with(PATH="%s:%s" % (bin_dir, os.environ["PATH"]))
    del env["REGISTER_LINT_CMD"]
    res = run(repo, env=env)
    assert res.returncode == 0, res.stdout + res.stderr
    assert (tmp_path / "by-name").read_text() == "called\n"


def test_no_register_lint_stops_before_anything_is_written(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo, dry=False, env=env_with(REGISTER_LINT_CMD=str(tmp_path / "none")))
    assert res.returncode == 2 and "register-lint" in res.stderr
    assert status(repo) == ""


# 2. the move --------------------------------------------------------------------------------
def test_entry_files_and_closed_move_and_other_files_stay(moved):
    repo, res, head = moved
    assert res.returncode == 0, res.stdout + res.stderr
    r = repo / "docs/register"
    for rel in ("ABC-0001-alpha.md", "ABC-0003-friction.md", "closed/ABC-0004-old.md"):
        assert (r / "old" / rel).is_file(), rel
    assert not (r / "closed").exists()
    assert read(repo, "docs/register/README.md").startswith("# The register")
    assert not (r / "old/README.md").exists()
    assert "left in place: docs/register/README.md" in res.stdout
    assert "moved: 5 files into docs/register/old/ (2 of them from closed/)" in res.stdout


def test_entry_folders_and_a_standing_entry(moved):
    repo, res, _ = moved
    state = read(repo, "docs/register/ABC-0005/state.md")
    assert state.startswith("# ABC-0005: First new\n\n- **What:**")
    part = read(repo, "docs/register/ABC-0005/part-1.md")
    assert part.startswith("# ABC-0005.1: One\n\n- **Status:** active")
    assert "## Tasks\n\n- [ ] ABC-0005.1.1 Do the first thing. From ABC-0001, whole.\n  It goes on here.\n- [x]" in part
    assert (repo / "docs/register/ABC-0007/state.md").is_file()
    assert not list((repo / "docs/register/ABC-0007").glob("part-*.md"))
    assert "folders: 3 written (2 in the order, 1 standing), with 2 parts and 3 task lines" in res.stdout


def test_intent(moved):
    repo, *_ = moved
    intent = read(repo, "docs/register/INTENT.md")
    assert "## Now\n\n- ABC-0005: First new\n" in intent
    assert "## Next\n\n## Later\n\n- ABC-0006: Second new\n" in intent
    assert "ABC-0007" not in intent and "Ahead by" not in intent


def test_friction_list_keeps_open_lines_with_their_numbers(moved):
    repo, res, _ = moved
    f = read(repo, "docs/register/ABC-0007/friction.md")
    assert "1. [ ] 2026-12-01: the first open line. Solver: a seat.\n   It goes on here.\n" in f
    assert "3. [ ] 2026-12-02: the second open line.\n" in f
    assert "a done line" not in f and "the highest number" not in f
    assert "docs/register/old/ABC-0003-friction.md" in f and "highest is 4" in f
    old = read(repo, "docs/register/old/ABC-0003-friction.md")
    assert "2. [x] 2026-12-01: a done line." in old and "4. [x] 2026-12-03" in old
    assert "friction: docs/register/ABC-0007/friction.md, 2 open lines of ABC-0003" in res.stdout
    assert not lines_of(res.stdout, "list-not-moved"), res.stdout


def test_a_relative_root_gives_the_same_move(tmp_path):
    # A seat runs the move from its repository with `--root docs/register`. The old entries are
    # then read through a relative path, which the friction list once failed on.
    repo = make_repo(tmp_path)
    args = [sys.executable, REG, "--root", "docs/register", "clean-start",
            "--draft", INIT + "/plans/draft.md"]
    res = subprocess.run(args, capture_output=True, text=True, env=env_with(), cwd=repo)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "friction: docs/register/ABC-0007/friction.md, 2 open lines of ABC-0003" in res.stdout
    assert "docs/register/old/ABC-0003-friction.md" in read(repo, "docs/register/ABC-0007/friction.md")


def test_no_friction_file_unless_the_old_entry_is_standing(tmp_path):
    repo = make_repo(tmp_path, friction_status="active")
    res = run(repo)
    assert not (repo / "docs/register/ABC-0007/friction.md").exists()
    assert "friction:" not in res.stdout


def test_lint_reads_the_moved_register(moved):
    repo, *_ = moved
    env = env_with(FLEET_DECL_CMD="/nonexistent")
    lint = subprocess.run([sys.executable, str(LINT), str(repo / "docs/register"), "--quiet"],
                          capture_output=True, text=True, env=env, cwd=repo)
    kinds = {l.split("]")[0] + "]" for l in lint.stdout.splitlines() if l.startswith("[")}
    assert kinds == {"[map-missing]"}, lint.stdout + lint.stderr
    assert "ABC-0002" in lint.stdout


# 3. the map ---------------------------------------------------------------------------------
def test_map_from_the_mapping_section(moved):
    repo, res, _ = moved
    m = read(repo, "docs/register/old/MAP.md")
    assert "- ABC-0001: ABC-0005.1\n" in m
    assert '- ABC-0001 task 2: ABC-0006.1 (starts "Second open")\n' in m
    assert "- ABC-0003: ABC-0007 (standing; a new number)\n" in m
    assert "old/MAP.md: 3 entry lines, 2 task lines, from the draft's mapping section" in res.stdout
    assert "`%s`" % TAG in m


def test_map_from_from_endings_without_a_mapping_section(tmp_path):
    repo = make_repo(tmp_path, draft=DRAFT.split("## Mapping")[0])
    res = run(repo)
    m = read(repo, "docs/register/old/MAP.md")
    assert "- ABC-0001: ABC-0005.1\n" in m
    assert "- ABC-0001 task 2: ABC-0006.1\n" in m
    assert "old/MAP.md: 1 entry lines, 1 task lines, from the draft's From endings" in res.stdout


def test_a_row_closed_since_the_draft_is_written_and_reported(moved):
    repo, res, _ = moved
    assert res.returncode == 0
    m = read(repo, "docs/register/old/MAP.md")
    assert "- ABC-0008: ABC-0005 (closed since the draft)\n" in m
    assert '- ABC-0008 task 1: ABC-0005.1 (starts "Gone by now")\n' in m
    assert any("ABC-0008" in l for l in lines_of(res.stdout, "map-closed")), res.stdout
    assert any("ABC-0008 task 1" in l for l in lines_of(res.stdout, "map-task")), res.stdout


# 4. references ------------------------------------------------------------------------------
def test_references(moved):
    repo, res, _ = moved
    readme = read(repo, INIT + "/README.md")
    assert "[`ABC-0001-alpha.md`](../../register/old/ABC-0001-alpha.md)" in readme
    assert "`docs/register/old/closed/ABC-0004-old.md`" in readme
    assert "and docs/register/old/ABC-0002-beta.md." in readme
    assert "`docs/register/`, its order `docs/register/INTENT.md`" in readme
    assert "README `docs/register/README.md`" in readme
    alpha = read(repo, "docs/register/old/ABC-0001-alpha.md")
    assert "[its plan](../../initiatives/ABC-0001-alpha/plans/p.md)" in alpha
    old4 = read(repo, "docs/register/old/closed/ABC-0004-old.md")
    assert "[alpha](../ABC-0001-alpha.md)" in old4
    assert "[plan](../../../initiatives/ABC-0001-alpha/plans/p.md)" in old4
    assert read(repo, "docs/register/README.md").endswith("See [alpha](old/ABC-0001-alpha.md).\n")


def test_dated_records_and_decision_records_are_corrected(moved):
    repo, *_ = moved
    assert "`docs/register/old/ABC-0002-beta.md`" in read(repo, INIT + "/handoffs/2026-12-01-handoff.md")
    assert "[beta](../register/old/ABC-0002-beta.md)" in read(repo, "docs/adr/0001-a-decision.md")


def test_frozen_fenced_and_not_markdown_are_left_alone_and_printed(moved):
    repo, res, _ = moved
    assert read(repo, "frozen/snap.md") == "[alpha](../docs/register/ABC-0001-alpha.md)\n"
    assert read(repo, "notes.txt") == "first line\ndocs/register/ABC-0001-alpha.md\n"
    assert "cat docs/register/ABC-0002-beta.md" in read(repo, INIT + "/README.md")
    out = res.stdout
    assert re.search(r"left alone \(fenced\): %s/README\.md:\d+ docs/register/ABC-0002-beta\.md"
                     % INIT, out), out
    assert "left alone (not markdown): notes.txt:2 docs/register/ABC-0001-alpha.md" in out
    assert "left alone (frozen): frozen/snap.md:1" in out


# 5. the draft's own paths -------------------------------------------------------------------
def test_draft_paths_are_written_from_the_root(moved):
    repo, res, _ = moved
    state = read(repo, "docs/register/ABC-0005/state.md")
    assert "`%s/plans/p.md`" % INIT in state
    assert "`%s/plans/extra/e.md`" % INIT in state
    assert "`docs/register/old/MAP.md`" in state
    assert "`~/.netrc`, `/tmp` or `<new id>/friction.md`" in state
    assert "draft paths written from the root: 2" in res.stdout


def test_draft_references_to_itself_are_reported_and_refuse_nothing(moved):
    repo, res, _ = moved
    assert res.returncode == 0
    assert any("question 2" in l for l in lines_of(res.stdout, "draft-question"))
    assert any('"Notes on it"' in l for l in lines_of(res.stdout, "draft-section"))


# 6. the real run's refusals, staging and the tag --------------------------------------------
def refused(tmp_path, draft=DRAFT, prepare=None, args=(), tag=True):
    repo = make_repo(tmp_path, draft=draft, tag=tag)
    if prepare:
        prepare(repo)
    before = status(repo)
    res = run(repo, *args, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert status(repo) == before, "the refused run wrote something"
    assert not (repo / "docs/register/old").exists()
    return repo, res


def test_real_run_refuses_a_changed_tracked_file(tmp_path):
    _, res = refused(tmp_path, prepare=lambda r: write(r, "notes.txt", "changed\n"))
    assert "a tracked file is changed or staged: notes.txt" in res.stderr


def test_real_run_refuses_a_staged_file(tmp_path):
    def stage(r):
        write(r, "new.md", "new\n")
        git(r, "add", "new.md")
    _, res = refused(tmp_path, prepare=stage)
    assert "a tracked file is changed or staged: new.md" in res.stderr


def test_real_run_refuses_a_draft_finding(tmp_path):
    draft = DRAFT.replace("### Next\n", "### Next\n\n- Measuring the work. No id yet.\n")
    _, res = refused(tmp_path, draft=draft)
    assert "[order-no-id]" in res.stderr


def test_real_run_refuses_a_missing_tag(tmp_path):
    _, res = refused(tmp_path, tag=False)
    assert "tag %s is missing" % TAG in res.stderr


def test_real_run_refuses_a_tag_not_at_head(tmp_path):
    def older(r):
        git(r, "tag", "-d", TAG)
        git(r, "commit", "-q", "--allow-empty", "-m", "two")
        git(r, "tag", TAG, "HEAD~1")
    _, res = refused(tmp_path, prepare=older)
    assert "tag %s is at" % TAG in res.stderr and "not at HEAD" in res.stderr


def test_real_run_refuses_a_failed_count(tmp_path):
    orphan = ("## ABC-0010: Orphan\n\n- **What:** w.\n- **Goals:** g.\n- **Status:** queued\n"
              "- **Done when:** d.\n\n### ABC-0010.1: One\n\n- **Status:** queued\n"
              "- **Done when:** d.\n\n- [ ] ABC-0010.1.1 Do it.\n\n## Standing work\n")
    _, res = refused(tmp_path, draft=DRAFT.replace("## Standing work\n", orphan))
    assert "count: 2 order lines + 1 standing sections = 3, and 4 folders would be written" in res.stderr


def test_real_run_refuses_a_task_quote_that_does_not_match(tmp_path):
    draft = DRAFT.replace("| ABC-0003 |", '| ABC-0001 task 3 | ABC-0006.1 | starts "Ticked one" |\n| ABC-0003 |')
    _, res = refused(tmp_path, draft=draft)
    assert "ABC-0001 task 3" in res.stderr and "[map-task]" in res.stderr


@pytest.mark.parametrize("folder", ["plans", "research", "specs", "reference", "runbooks"])
def test_real_run_refuses_a_draft_path_naming_no_file(tmp_path, folder):
    # Under these five folders a path names a document of this repository, so one that names no
    # file is a fault in the draft.
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, in `%s/missing.md`.\n" % folder, 1)
    _, res = refused(tmp_path, draft=draft)
    assert "[draft-path]" in res.stderr and "%s/missing.md" % folder in res.stderr


def test_a_draft_path_under_another_folder_is_printed_and_refuses_nothing(tmp_path):
    # A path under any other folder may name a file of another repository, or one the move makes.
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, in `frontend/skills-lock.json`.\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[draft-path]" in res.stdout and "frontend/skills-lock.json" in res.stdout
    assert "`frontend/skills-lock.json`" in read(repo, "docs/register/ABC-0005/state.md")


def test_dry_run_reports_what_the_real_run_refuses_and_renders(tmp_path):
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, in `specs/missing.md`.\n", 1)
    repo = make_repo(tmp_path, draft=draft, tag=False)
    res = run(repo)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "tag %s: missing" % TAG in res.stdout
    assert "the real run would refuse" in res.stdout and "[draft-path]" in res.stdout
    assert (repo / "docs/register/ABC-0005/state.md").is_file()


def test_an_untracked_file_stops_nothing_and_is_not_staged(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "untracked.md", "[x](docs/register/ABC-0001-alpha.md)\n")
    write(repo, "docs/register/scratch.txt", "mine\n")
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    st = status(repo)
    assert "?? untracked.md" in st and "?? docs/register/scratch.txt" in st
    assert read(repo, "untracked.md") == "[x](docs/register/ABC-0001-alpha.md)\n"


def test_real_run_stages_by_name_and_commits_nothing(moved):
    repo, res, head = moved
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "tag", "-l") == TAG + "\n"
    st = status(repo).splitlines()
    assert st and all(l[1] == " " for l in st), st     # everything staged, nothing left unstaged
    staged = git(repo, "diff", "--cached", "--name-status", "-M")
    for p in ("docs/register/old/closed/ABC-0004-old.md", "docs/register/ABC-0005/part-1.md",
              "docs/register/INTENT.md", "docs/register/old/MAP.md",
              "docs/register/ABC-0007/friction.md", INIT + "/README.md", "docs/adr/0001-a-decision.md"):
        assert p in staged, p
    assert "frozen/snap.md" not in staged and "notes.txt" not in staged
    assert "staged by name: " in res.stdout and "Nothing is committed, and no tag is set." in res.stdout


def test_custom_tag(tmp_path):
    repo = make_repo(tmp_path, tag=False)
    git(repo, "tag", "before-move")
    assert run(repo, "--tag", "before-move", dry=False).returncode == 0


def test_last_line_reminds_the_seat_to_check_each_remote(moved):
    _, res, _ = moved
    last = res.stdout.strip().splitlines()[-1]
    assert "origin" in last and TAG in last and "ls-remote" in last


def test_dry_run_reports_the_tag_and_refuses_nothing_for_it(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "tag %s: at HEAD" % TAG in res.stdout
    assert git(repo, "tag", "-l") == TAG + "\n"


# 6b. the dry run's two forms (ruling on fault 7) ----------------------------------------------
def test_a_dry_run_alone_writes_nothing(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo, write=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert status(repo) == "", status(repo)
    assert "folders: 3 written" in res.stdout or "folders: 3 " in res.stdout, res.stdout
    assert "nothing is written" in res.stdout.strip().splitlines()[-2], res.stdout


def test_a_dry_run_alone_reports_a_tracked_change_and_writes_nothing(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "notes.txt", "changed\n")
    res = run(repo, write=False)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "[tracked-change]" in res.stdout
    assert status(repo) == " M notes.txt\n"


def test_dry_run_write_renders_the_tree_and_stages_nothing(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    assert git(repo, "diff", "--cached", "--name-only") == ""
    assert (repo / "docs/register/ABC-0005/state.md").is_file()
    assert (repo / "docs/register/old/MAP.md").is_file()
    last = res.stdout.strip().splitlines()
    assert any("rendered and not staged" in l and "scratch clone" in l for l in last), res.stdout
    assert "git checkout" not in res.stdout and "git clean" not in res.stdout


def test_dry_run_write_refuses_a_tracked_change(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "notes.txt", "changed\n")
    res = run(repo)
    assert res.returncode == 2, res.stdout + res.stderr
    assert status(repo) == " M notes.txt\n"


def test_write_needs_dry_run(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo, "--write", dry=False)
    assert res.returncode == 2 and "--write" in res.stderr
    assert status(repo) == ""


# 8. the fresh reader's faults ---------------------------------------------------------------
def test_fault1_line_numbers_anchors_emphasis_and_reference_definitions(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/more.md", "\n".join([
        "- At `docs/register/ABC-0002-beta.md:12`, and docs/register/ABC-0001-alpha.md:3.",
        "- In **docs/register/ABC-0002-beta.md** and [h](register/ABC-0001-alpha.md#history).",
        "- See [the entry][a].", "",
        "[a]: register/ABC-0002-beta.md", "  [b]: <register/ABC-0001-alpha.md> \"t\"", ""]))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    t = read(repo, "docs/more.md")
    assert "`docs/register/old/ABC-0002-beta.md:12`" in t
    assert "docs/register/old/ABC-0001-alpha.md:3." in t
    assert "**docs/register/old/ABC-0002-beta.md**" in t
    assert "[h](register/old/ABC-0001-alpha.md#history)" in t
    assert "\n[a]: register/old/ABC-0002-beta.md\n" in t
    assert "  [b]: <register/old/ABC-0001-alpha.md> \"t\"" in t


def test_fault2_an_untracked_file_at_a_target_is_not_overwritten(tmp_path):
    for dry in (False, True):
        repo = make_repo(tmp_path / str(dry))
        write(repo, "docs/register/INTENT.md", "mine\n")
        res = run(repo, dry=dry)
        assert res.returncode == 2, res.stdout + res.stderr
        assert "docs/register/INTENT.md" in res.stderr and "untracked" in res.stderr
        assert read(repo, "docs/register/INTENT.md") == "mine\n"
        assert status(repo) == "?? docs/register/INTENT.md\n"


def test_fault2_a_tracked_file_that_stays_is_not_overwritten(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/INTENT.md", "kept\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "intent")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert read(repo, "docs/register/INTENT.md") == "kept\n"


def test_fault3_a_task_row_with_no_quote_is_refused(tmp_path):
    draft = DRAFT.replace("| ABC-0003 |", "| ABC-0001 task 3 | ABC-0006.1 |  |\n| ABC-0003 |")
    _, res = refused(tmp_path, draft=draft)
    assert "ABC-0001 task 3" in res.stderr and "[map-task]" in res.stderr


def test_fault3_a_task_row_past_the_open_tasks_is_refused(tmp_path):
    draft = DRAFT.replace("| ABC-0003 |", '| ABC-0001 task 9 | ABC-0006.1 | starts "Third" |\n| ABC-0003 |')
    _, res = refused(tmp_path, draft=draft)
    assert "ABC-0001 task 9" in res.stderr and "[map-task]" in res.stderr


def test_fault3_a_from_ending_past_the_open_tasks_is_refused(tmp_path):
    draft = DRAFT.split("## Mapping")[0].replace("From ABC-0001, task 2.", "From ABC-0001, task 9.")
    _, res = refused(tmp_path, draft=draft)
    assert "ABC-0001 task 9" in res.stderr and "[map-task]" in res.stderr


def test_fault3_a_from_ending_row_gets_no_quote_and_is_reported(tmp_path):
    # A From ending names no words, so nothing can show that its number still names the task
    # the draft meant. The row is written without a quote, and the seat checks it by hand.
    repo = make_repo(tmp_path, draft=DRAFT.split("## Mapping")[0])
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "- ABC-0001 task 2: ABC-0006.1\n" in read(repo, "docs/register/old/MAP.md")
    rows = lines_of(res.stdout, "map-from-row")
    assert len(rows) == 1 and "ABC-0001 task 2" in rows[0] and "Second open" in rows[0], res.stdout


def test_fault4_closed_keeps_its_trailing_slash(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/more.md", "In `docs/register/closed/` and docs/register/closed/ too.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, "docs/more.md") == ("In `docs/register/old/closed/` and "
                                          "docs/register/old/closed/ too.\n")


def test_fault5_friction_and_draft_links_are_rebased(tmp_path):
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, as [the plan](p.md) says.\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    old = read(repo, "docs/register/ABC-0003-friction.md").replace(
        "3. [ ] 2026-12-02: the second open line.",
        "3. [ ] 2026-12-02: the second open line, see [plan](../initiatives/ABC-0001-alpha/plans/p.md).")
    write(repo, "docs/register/ABC-0003-friction.md", old)
    git(repo, "commit", "-q", "-am", "link")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[plan](../../initiatives/ABC-0001-alpha/plans/p.md)" in read(
        repo, "docs/register/ABC-0007/friction.md")
    assert "[the plan](../../initiatives/ABC-0001-alpha/plans/p.md)" in read(
        repo, "docs/register/ABC-0005/state.md")


def test_fault6_a_root_absolute_link_does_not_crash(tmp_path):
    repo = make_repo(tmp_path)
    old = read(repo, "docs/register/ABC-0002-beta.md") + (
        "\n[a](/docs/register/ABC-0001-alpha.md) [b](/docs/adr/0001-a-decision.md)\n")
    write(repo, "docs/register/ABC-0002-beta.md", old)
    git(repo, "commit", "-q", "-am", "abs")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    t = read(repo, "docs/register/old/ABC-0002-beta.md")
    assert "[a](/docs/register/old/ABC-0001-alpha.md) [b](/docs/adr/0001-a-decision.md)" in t


def test_fault9_a_failed_git_status_refuses(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".git/index").write_bytes(b"not an index")
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "git status" in res.stderr
    assert not (repo / "docs/register/INTENT.md").exists()


def test_fault10_fenced_draft_lines_are_left_as_written(tmp_path):
    fenced = ("- **Where it stands:** at the start.\n\n````\n```\n`plans/nowhere.md`\n````\n\n"
              "- **Done when:** it is done.\n")
    draft = DRAFT.replace("- **Where it stands:** at the start.\n- **Done when:** it is done.\n",
                          fenced, 1)
    assert draft != DRAFT
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[draft-path]" not in res.stdout
    assert "`plans/nowhere.md`" in read(repo, "docs/register/ABC-0005/state.md")


def test_fault10_a_four_backtick_fence_does_not_close_on_three(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/fence.md", "````\n```\ncat docs/register/ABC-0002-beta.md\n````\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fence")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, "docs/fence.md") == "````\n```\ncat docs/register/ABC-0002-beta.md\n````\n"
    assert "left alone (fenced): docs/fence.md:3 docs/register/ABC-0002-beta.md" in res.stdout


# 9. the second read's faults ----------------------------------------------------------------
TASK_LINE_1 = "- [ ] ABC-0005.1.1 Do the first thing. From ABC-0001, whole.\n  It goes on here.\n"


def committed(repo, msg="more"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    git(repo, "tag", "-f", TAG)


def test_read2_a_fence_with_a_blank_line_under_a_task_stays_whole(tmp_path):
    fence = "  ```\n  echo one\n\n  cat `plans/nowhere.md`\n  ```\n"
    draft = DRAFT.replace(TASK_LINE_1, TASK_LINE_1 + fence)
    assert draft != DRAFT
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[draft-path]" not in res.stdout and "[part-trailing]" not in res.stdout, res.stdout
    part = read(repo, "docs/register/ABC-0005/part-1.md")
    assert TASK_LINE_1 + fence + "- [x] ABC-0005.1.2" in part, part


def test_read2_a_fence_indented_four_spaces_under_a_task_is_code(tmp_path):
    fence = "    ```\n    cat `plans/nowhere.md`\n    ```\n"
    repo = make_repo(tmp_path, draft=DRAFT.replace(TASK_LINE_1, TASK_LINE_1 + fence))
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[draft-path]" not in res.stdout, res.stdout


def test_read2_the_lint_and_the_move_agree_on_a_tab_indented_fence(tmp_path):
    # A heading inside the fence is code for both: the lint makes no section of it, and the move
    # reads no path in it.
    fence = "\t```\n## ABC-0099: Not an entry\n\tcat `plans/nowhere.md`\n\t```\n"
    draft = DRAFT.replace("- **Where it stands:** at the start.\n", "- **Where it stands:** at the start.\n\n" + fence, 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[draft-path]" not in res.stdout and not (repo / "docs/register/ABC-0099").exists()
    assert "## ABC-0099: Not an entry" in read(repo, "docs/register/ABC-0005/state.md")


def test_read2_a_draft_link_to_a_folder_the_move_makes_is_rebased(tmp_path):
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, after [the second](../../../register/ABC-0006/state.md).\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[the second](../ABC-0006/state.md)" in read(repo, "docs/register/ABC-0005/state.md")
    assert "links already broken: 0" in res.stdout, res.stdout


def test_read2_a_shortened_old_name_is_listed(tmp_path):
    # A name cut short matches no moved file's whole name. The list still reports it by its
    # moved entry's id and a hyphen, in each place the whole-name match reads.
    repo = make_repo(tmp_path)
    write(repo, "docs/short.md", "\n".join([
        "first",
        "Closed: `docs/register/closed/ABC-0004-\u2026`, notes `abc1234`.",
        "See `docs/register/ABC-0001-...:1585` for it.",
        "And docs/register/ABC-0002-...md, its entry.",
        "Theirs: `other:docs/register/closed/XYZ-0001-\u2026` and docs/register/XYZ-0002-...md.",
        "Present after the move: docs/register/ABC-0005/state.md, `docs/register/ABC-0005/` "
        "and docs/register/README.md.",
        "Corrected: docs/register/ABC-0001-alpha.md.", ""]))
    # A relative link in a register file that stays in place: the whole-name match reads the
    # first, so the id match reads the second.
    write(repo, "docs/register/README.md", "\n".join([
        "# The register", "",
        "See [alpha](ABC-0001-alpha.md).",
        "Line [a](../register/ABC-0001-alpha.md:3).",
        "Short [b](../register/ABC-0002-...md).", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    listed = [l.strip() for l in res.stdout.splitlines() if l.strip().startswith("still names an old path:")]

    def has(rel, n):
        return any(" %s:%d " % (rel, n) in l + " " for l in listed)
    for n in (2, 3, 4):
        assert has("docs/short.md", n), (n, res.stdout)
    for n in (1, 5, 6, 7):
        assert not has("docs/short.md", n), (n, res.stdout)
    assert "docs/register/old/ABC-0001-alpha.md" in read(repo, "docs/short.md")
    # The whole name with a line suffix is corrected since the third read; the short one is listed.
    assert "[a](old/ABC-0001-alpha.md:3)" in read(repo, "docs/register/README.md")
    assert not has("docs/register/README.md", 4) and has("docs/register/README.md", 5), res.stdout
    assert not has("docs/register/README.md", 3), res.stdout

def test_read2_an_old_path_the_run_leaves_is_listed_with_file_and_line(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/more.md", "\n".join([
        "first",
        "In __docs/register/ABC-0001-alpha.md__ and _docs/register/ABC-0002-beta.md_.",
        "A link [x](register/ABC-0001-alpha.md:12).",
        "Two: docs/register/ABC-0001-alpha.md,docs/register/ABC-0002-beta.md", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    listed = [l.strip() for l in res.stdout.splitlines() if l.strip().startswith("still names an old path:")]
    for n in (2, 4):
        assert any(l.endswith("docs/more.md:%d" % n) or " docs/more.md:%d " % n in l + " "
                   for l in listed), (n, res.stdout)
    # A link with a line suffix is corrected since the third read, so it is not listed.
    assert "[x](register/old/ABC-0001-alpha.md:12)" in read(repo, "docs/more.md")
    assert not any("docs/more.md:3 " in l + " " for l in listed), res.stdout
    assert not any("docs/more.md:1" in l for l in listed)
    # A line that "left alone" reports is not listed again.
    assert not any("notes.txt:2" in l for l in listed), res.stdout
    assert "left alone (not markdown): notes.txt:2" in res.stdout


def test_read2_prose_that_starts_like_a_link_definition_is_corrected(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/more.md", "[Note]: see `docs/register/ABC-0002-beta.md` and docs/register/ABC-0001-alpha.md\n")
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, "docs/more.md") == ("[Note]: see `docs/register/old/ABC-0002-beta.md` and "
                                          "docs/register/old/ABC-0001-alpha.md\n")


@pytest.mark.parametrize("dry", [False, True])
def test_read2_a_file_where_the_move_makes_a_folder_stops_it(tmp_path, dry):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/ABC-0005", "mine\n")
    write(repo, "docs/register/old", "mine too\n")
    res = run(repo, dry=dry)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "Traceback" not in res.stderr
    assert "docs/register/ABC-0005" in res.stderr and "docs/register/old" in res.stderr
    assert status(repo) == "?? docs/register/ABC-0005\n?? docs/register/old\n", status(repo)


def test_read2_write_takes_no_value(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo, "--write", "out", dry=True, write=False)
    assert res.returncode == 2 and "--write" in res.stderr, res.stdout + res.stderr
    assert status(repo) == ""


def test_read2_the_last_line_of_a_rendered_dry_run_is_about_the_clone(tmp_path):
    repo = make_repo(tmp_path)
    res = run(repo)
    last = res.stdout.strip().splitlines()[-1]
    assert "rendered and not staged" in last and "scratch clone" in last, last
    assert "Before the commit" not in res.stdout


def test_read2_an_anchor_link_in_a_friction_line_points_at_its_old_entry(tmp_path):
    repo = make_repo(tmp_path)
    old = read(repo, "docs/register/ABC-0003-friction.md").replace(
        "3. [ ] 2026-12-02: the second open line.", "3. [ ] 2026-12-02: the second open line, see [above](#friction).")
    write(repo, "docs/register/ABC-0003-friction.md", old)
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[above](../old/ABC-0003-friction.md#friction)" in read(repo, "docs/register/ABC-0007/friction.md")


def test_read3_the_texts_say_nine_cases():
    help_text = Path(REG).read_text().split('"""')[1]       # the CLEAN-START text
    page = (REFS / "clean-start.md").read_text()
    log = (HERE.parent / "CHANGELOG.md").read_text().split("\n## ")
    entry = next(e for e in log if e.startswith("2026-12-19 (`register clean-start`"))
    for text in (help_text, page, entry):
        assert "nine cases" in text and "seven cases" not in text and "six cases" not in text
    for text in (help_text, page):
        assert "no quote" in text and "past the open tasks" in text
        assert "From ending" in text and "by hand" in text
    assert "six" not in (HERE / "test-register-clean-start.py").read_text().split('"""')[1]


def test_read2_o1_an_anchor_link_in_a_draft_outside_the_repository_is_reported(tmp_path):
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, as [noted](#notes-on-it).\n", 1)
    repo = make_repo(tmp_path)
    outside = tmp_path / "elsewhere" / "draft.md"
    outside.parent.mkdir()
    outside.write_text(draft, encoding="utf-8")
    res = subprocess.run([sys.executable, REG, "--root", str(repo / "docs/register"), "clean-start",
                          "--draft", str(outside), "--dry-run", "--write"],
                         capture_output=True, text=True, env=env_with(), cwd=repo)
    assert "Traceback" not in res.stderr, res.stderr
    assert "link already broken: docs/register/ABC-0005/state.md:" in res.stdout, res.stdout
    assert "[noted](#notes-on-it)" in read(repo, "docs/register/ABC-0005/state.md")


def test_read2_o3_a_rendered_run_that_stops_ends_without_the_remotes_reminder(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/INTENT.md", "someone's own\n")
    res = run(repo)
    assert res.returncode == 2, res.stdout + res.stderr
    last = res.stdout.strip().splitlines()[-1]
    assert "ls-remote" not in last and last == "nothing is written or staged.", res.stdout


def test_read2_o5_a_backtick_in_the_info_string_opens_no_fence(tmp_path):
    # CommonMark: a backtick fence's info string holds no backtick, so "```a`b" is prose. Were
    # it a fence, it would never close, and the sections after it would be code.
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g.\n\n```a`b\n\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert (repo / "docs/register/ABC-0006/state.md").exists(), res.stdout


def test_read4_a_backtick_in_the_info_string_fences_no_reference(tmp_path):
    # `register`'s own fence reading, apart from `register-lint`'s: were "```a`b" a fence, the
    # reference after it would be fenced and left alone.
    repo = make_repo(tmp_path)
    write(repo, "docs/prose.md", "\n".join(["first", "```a`b", "",
                                            "See docs/register/ABC-0002-beta.md.", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "docs/register/old/ABC-0002-beta.md" in read(repo, "docs/prose.md"), res.stdout


def stale_lines(res):
    return [l.strip() for l in res.stdout.splitlines() if l.strip().startswith("still names an old path:")]


def listed(res, rel, n):
    return any(" %s:%d " % (rel, n) in l + " " for l in stale_lines(res))


def test_read3_a_an_indented_fence_line_inside_a_fence_closes_nothing(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/fenced.md", "\n".join(["```text", "- a", "  - b", "    ```",
          "    cat docs/register/ABC-0002-beta.md", "    ```", "```", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "    cat docs/register/ABC-0002-beta.md" in read(repo, "docs/fenced.md")
    assert "left alone (fenced): docs/fenced.md:5 docs/register/ABC-0002-beta.md" in res.stdout, res.stdout


def test_read3_a_the_lint_agrees_on_an_indented_line_inside_a_fence(tmp_path):
    fence = "```\n    ```\n## ABC-0099: Not an entry\n```\n"
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g.\n\n" + fence, 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert not (repo / "docs/register/ABC-0099").exists()
    assert "## ABC-0099: Not an entry" in read(repo, "docs/register/ABC-0005/state.md")


def test_read3_b_a_path_after_a_slash_or_in_a_url_is_left_and_listed(tmp_path):
    repo = make_repo(tmp_path)
    lines = ["first",
             "Theirs: `~/src/other/docs/register/closed/` and ~/src/other/docs/register/closed/.",
             "Pinned: https://forge.example/me/notes/src/commit/abc1234/docs/register/ABC-0001-alpha.md",
             "Auto: <https://forge.example/other/repo/src/branch/main/docs/register/closed/>", ""]
    write(repo, "docs/more.md", "\n".join(lines))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, "docs/more.md") == "\n".join(lines)
    for n in (2, 3, 4):
        assert listed(res, "docs/more.md", n), (n, res.stdout)
    assert not listed(res, "docs/more.md", 1)


def test_read3_c1_c4_a_link_with_a_line_suffix_is_corrected(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/README.md", "# R\n\nAt [line 12](ABC-0001-alpha.md:12) and [r](ABC-0002-beta.md:3-5).\n")
    old = read(repo, "docs/register/ABC-0002-beta.md")
    write(repo, "docs/register/ABC-0002-beta.md", old + "\nSee [readme](README.md:3).\n")
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert ("[line 12](old/ABC-0001-alpha.md:12) and [r](old/ABC-0002-beta.md:3-5)"
            in read(repo, "docs/register/README.md"))
    assert "[readme](../README.md:3)" in read(repo, "docs/register/old/ABC-0002-beta.md")


def test_read3_c2_c3_a_moved_folder_and_a_nested_name_are_listed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/2025/ABC-0009-nested.md", OLD.format(
        id="ABC-0009", title="Nested", status="done", body=""))
    write(repo, "docs/more.md", "\n".join([
        "first",
        "Two: docs/register/ABC-0001-alpha.md,docs/register/closed/",
        "In _docs/register/closed/_ too.",
        "See _docs/register/closed/2025/ABC-0009-nested.md_.", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    for n in (2, 3, 4):
        assert listed(res, "docs/more.md", n), (n, res.stdout)


def test_read3_d1_a_symlink_where_the_move_makes_a_folder_stops_the_run(tmp_path):
    repo = make_repo(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    (repo / "docs/register/ABC-0005").symlink_to(tmp_path / "elsewhere")
    before = status(repo)
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "docs/register/ABC-0005" in res.stdout + res.stderr
    assert status(repo) == before and not any((tmp_path / "elsewhere").iterdir())


def test_read3_d2_a_path_the_repository_ignores_stops_the_run(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, ".gitignore", "old/\n")
    committed(repo)
    dry = run(repo, write=False)
    assert "[ignored]" in dry.stdout and ".gitignore:1:old/" in dry.stdout, dry.stdout
    before = status(repo)
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert status(repo) == before
    assert (repo / "docs/register/ABC-0001-alpha.md").exists()


def test_read3_e_a_draft_path_with_a_line_suffix(tmp_path):
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, by `plans/p.md:12`.\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "`%s/plans/p.md:12`" % INIT in read(repo, "docs/register/ABC-0005/state.md")
    draft = DRAFT.replace("- **Goals:** g.\n", "- **Goals:** g, by `plans/nowhere.md:12`.\n", 1)
    repo = make_repo(tmp_path / "two", draft=draft)
    res = run(repo, write=False)
    assert "[draft-path]" in res.stdout and "plans/nowhere.md:12" in res.stdout, res.stdout
    assert "the real run would refuse: 1" in res.stdout, res.stdout


def test_read3_o6_two_standing_entries_with_friction_lists_stop_the_run(tmp_path):
    draft = DRAFT.replace("| ABC-0003 | ABC-0007 | standing; a new number |\n",
                          "| ABC-0003 | ABC-0007 | standing; a new number |\n"
                          "| ABC-0009 | ABC-0007 | standing too |\n", 1)
    repo = make_repo(tmp_path, draft=draft)
    write(repo, "docs/register/ABC-0009-more-friction.md", OLD.format(
        id="ABC-0009", title="More friction", status="standing", body=FRICTION))
    committed(repo)
    before = status(repo)
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "ABC-0003" in res.stdout + res.stderr and "ABC-0009" in res.stdout + res.stderr
    assert status(repo) == before


def test_read4_an_old_name_with_no_hyphen_after_its_id_is_listed(tmp_path):
    # The list reads a moved entry's id followed by anything but a digit: a glob, an ellipsis
    # or the line's end. A real register holds such a glob on 42 lines.
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/2025/ABC-0009-nested.md", OLD.format(
        id="ABC-0009", title="Nested", status="done", body=""))
    write(repo, "docs/more.md", "\n".join([
        "first",
        "A glob: `docs/register/ABC-0001*.md` does not glob in zsh.",
        "Cut: docs/register/ABC-0002... and on.",
        "At the end: docs/register/ABC-0002",
        "A moved subfolder: `docs/register/closed/2025/`.",
        "A nested name cut short: docs/register/closed/2025/ABC-0009-...",
        "Another id: docs/register/ABC-00021 and docs/register/ABC-0005/state.md.", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    for n in (2, 3, 4, 5, 6):
        assert listed(res, "docs/more.md", n), (n, res.stdout)
    assert not listed(res, "docs/more.md", 7), res.stdout


def test_read4_a_relative_old_name_in_a_register_file_that_stays_is_listed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/2025/ABC-0009-nested.md", OLD.format(
        id="ABC-0009", title="Nested", status="done", body=""))
    write(repo, "docs/register/README.md", "\n".join([
        "# The register", "",
        "Short [s](ABC-0002-...md).",
        "Folder [y](closed/2025/).",
        "New [n](ABC-0005/state.md).", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    for n in (3, 4):
        assert listed(res, "docs/register/README.md", n), (n, res.stdout)
    assert not listed(res, "docs/register/README.md", 5), res.stdout


def test_read4_a_negation_rule_is_not_an_ignored_path(tmp_path):
    # `git check-ignore -v` prints a path that a `!` rule keeps too; that path is not ignored.
    repo = make_repo(tmp_path)
    write(repo, ".gitignore", "*\n!*/\n!*.md\n")
    git(repo, "add", "-f", ".gitignore")
    committed(repo)
    dry = run(repo, write=False)
    assert "[ignored]" not in dry.stdout, dry.stdout


def test_read4_a_failed_ignore_check_stops_the_run(tmp_path):
    # A `git check-ignore` that cannot answer (exit 128) refuses; it does not pass the stop.
    repo = make_repo(tmp_path)
    shim = tmp_path / "shim"
    shim.mkdir()
    real = shutil.which("git")
    (shim / "git").write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = check-ignore ] && '
                              '{ echo "fatal: no" >&2; exit 128; }; done\nexec %s "$@"\n' % real)
    (shim / "git").chmod(0o755)
    env = env_with(PATH="%s:%s" % (shim, os.environ["PATH"]))
    before = status(repo)
    res = run(repo, dry=False, env=env)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "check-ignore" in res.stdout + res.stderr, res.stdout + res.stderr
    assert status(repo) == before


def test_read5_an_excludes_file_whose_path_holds_a_rule_shape_still_stops_the_run(tmp_path):
    # `-v` writes the rule's source path before its pattern. A path that holds `:1:!` must not
    # read as a `!` rule: the pattern is its own field.
    repo = make_repo(tmp_path)
    odd = tmp_path / "x:1:!y"
    odd.mkdir()
    (odd / "ignore").write_text("old/\n")
    git(repo, "config", "core.excludesFile", str(odd / "ignore"))
    dry = run(repo, write=False)
    assert "[ignored]" in dry.stdout and "old/" in dry.stdout, dry.stdout
    before = status(repo)
    res = run(repo, dry=False)
    assert res.returncode == 2, res.stdout + res.stderr
    assert status(repo) == before


def test_read5_an_ignore_answer_of_the_wrong_shape_stops_the_run(tmp_path):
    # Each match is four NUL-ended fields. A count that is no multiple of 4 is no answer.
    repo = make_repo(tmp_path)
    shim = tmp_path / "shim"
    shim.mkdir()
    real = shutil.which("git")
    (shim / "git").write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = check-ignore ] && '
                              '{ printf "a\\0b\\0c\\0"; exit 0; }; done\nexec %s "$@"\n' % real)
    (shim / "git").chmod(0o755)
    env = env_with(PATH="%s:%s" % (shim, os.environ["PATH"]))
    before = status(repo)
    res = run(repo, dry=False, env=env)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "check-ignore" in res.stdout + res.stderr, res.stdout + res.stderr
    assert status(repo) == before


def test_read5_a_glob_of_moved_files_with_no_id_is_listed(tmp_path):
    # A real register's README holds `docs/register/*.md` and `docs/register/ABC-*.md`. After
    # the move each matches no entry, so the run lists it, and corrects nothing.
    repo = make_repo(tmp_path)
    more = "\n".join([
        "first",
        "All: `docs/register/*.md`.",
        "By prefix: docs/register/ABC-*.md and on.",
        "Closed: docs/register/closed/*.md",
        "A bare glob: `*.md` is too common a word.",
        "The folder stays: docs/register/** and docs/register/ABC-0005/*.md.",
        "Another register: docs/register/XYZ-*.md and docs/register/XYZ-0001-*.md.", ""])
    write(repo, "docs/more.md", more)
    write(repo, "docs/register/README.md", "\n".join([
        "# The register", "",
        "Every entry: `ABC-*.md`.",
        "Not this: `*.md`, nor `XYZ-*.md`.", ""]))
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    for n in (2, 3):
        assert listed(res, "docs/more.md", n), (n, res.stdout)
    for n in (4, 5, 6, 7):
        assert not listed(res, "docs/more.md", n), (n, res.stdout)
    assert listed(res, "docs/register/README.md", 3), res.stdout
    assert not listed(res, "docs/register/README.md", 4), res.stdout
    # The moved folder's own glob is corrected with its folder; the other lines are not.
    assert read(repo, "docs/more.md") == more.replace("register/closed/", "register/old/closed/")


def ignore_shim(tmp_path, body):
    # A `git` whose `check-ignore` runs `body`; every other command is the real git.
    shim = tmp_path / "shim"
    shim.mkdir()
    real = shutil.which("git")
    (shim / "git").write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = check-ignore ] && '
                              '{ %s; }; done\nexec %s "$@"\n' % (body.replace("GIT", real), real))
    (shim / "git").chmod(0o755)
    return env_with(PATH="%s:%s" % (shim, os.environ["PATH"]))


def refuses_and_writes_nothing(repo, env):
    before = status(repo)
    res = run(repo, dry=False, env=env)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "check-ignore" in res.stdout + res.stderr, res.stdout + res.stderr
    assert status(repo) == before


def test_read6_an_ignore_answer_that_no_nul_ends_stops_the_run(tmp_path):
    # The real answer without `-z` is lines, which no NUL ends: it is no answer to read.
    repo = make_repo(tmp_path)
    (tmp_path / "ex").write_text("old/\n")
    git(repo, "config", "core.excludesFile", str(tmp_path / "ex"))
    refuses_and_writes_nothing(repo, ignore_shim(
        tmp_path, 'tr "\\000" "\\n" | GIT -C "$2" check-ignore -v --stdin; exit $?'))


def test_read6_text_after_the_last_nul_stops_the_run(tmp_path):
    repo = make_repo(tmp_path)
    refuses_and_writes_nothing(repo, ignore_shim(
        tmp_path, 'printf "s\\0001\\000!p\\000x\\000junk"; exit 0'))


def test_read6_exit_0_with_no_output_stops_the_run(tmp_path):
    # With `-v`, git exits 0 only when it printed a match.
    repo = make_repo(tmp_path)
    refuses_and_writes_nothing(repo, ignore_shim(tmp_path, "exit 0"))


def test_read2_tooling_reference_names_clean_start():
    ref = (HERE.parent / "dot_claude" / "tooling-reference.md").read_text()
    entry = next(l for l in ref.splitlines() if l.startswith("`register` ("))
    assert "clean-start" in entry and "its one writing verb" not in entry


def test_a_path_into_another_repositorys_register_is_left_alone(tmp_path):
    # Another repository's register has the same layout. A `repo:path` reference, or a path
    # under another checkout, names a file this move does not touch.
    repo = make_repo(tmp_path)
    text = ("- `other:docs/register/closed/XYZ-0001-a.md:12` and\n"
            "- `~/src/other/docs/register/closed/XYZ-0002-b.md`.\n")
    write(repo, "docs/more.md", text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "more")
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    t = read(repo, "docs/more.md")
    assert "`other:docs/register/closed/XYZ-0001-a.md:12`" in t
    assert "`~/src/other/docs/register/closed/XYZ-0002-b.md`" in t


# 8. a frozen closed folder: the move corrects the links it breaks, and nothing else ----------
FROZEN_DIR = "docs/register/old/closed"
# (as written, as the move leaves it).
FROZEN_LINES = [
    ("Out: [plan](../../initiatives/ABC-0001-alpha/plans/p.md#top) and [readme](../README.md:3).",
     "Out: [plan](../../../initiatives/ABC-0001-alpha/plans/p.md#top) and [readme](../../README.md:3)."),
    ('Titled: [plan](<../../initiatives/ABC-0001-alpha/plans/p.md> "The plan").',
     'Titled: [plan](<../../../initiatives/ABC-0001-alpha/plans/p.md> "The plan").'),
    ("Moved: [beta](../../register/ABC-0002-beta.md) and [root](/docs/register/ABC-0001-alpha.md).",
     "Moved: [beta](../ABC-0002-beta.md) and [root](/docs/register/old/ABC-0001-alpha.md)."),
    ("Label: [`docs/register/ABC-0001-alpha.md`](../README.md).",
     "Label: [`docs/register/ABC-0001-alpha.md`](../../README.md)."),
    ("[plan]: ../../initiatives/ABC-0001-alpha/plans/p.md",
     "[plan]: ../../../initiatives/ABC-0001-alpha/plans/p.md"),
]
FROZEN_KEPT = [
    "Still resolves: [alpha](../ABC-0001-alpha.md), [gamma](./ABC-0008-gamma.md), [sub](sub/).",
    "Already broken: [no](../../nowhere.md) and [not yet](../INTENT.md).",
    "Span: `docs/register/ABC-0001-alpha.md` and bare docs/register/ABC-0002-beta.md.",
    "```",
    "[fenced](../README.md) docs/register/ABC-0002-beta.md",
    "```",
]


def frozen_repo(root, eol="\n"):
    repo = make_repo(root)
    head = "# ABC-0004: Old\n\n**Status:** done\n\n"
    old, new = [(head + "\n".join([pair[i] for pair in FROZEN_LINES] + FROZEN_KEPT) + "\n")
                .replace("\n", eol).encode() for i in (0, 1)]
    (repo / "docs/register/closed/ABC-0004-old.md").write_bytes(old)
    write(repo, "docs/register/closed/sub/note.txt", "a note\n")
    write(repo, ".doc-lint", "frozen: frozen/ docs/register/closed/\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    return repo, new


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_a_frozen_moved_file_changes_only_in_the_link_targets_the_move_breaks(tmp_path, eol):
    repo, expected = frozen_repo(tmp_path, eol)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert (repo / FROZEN_DIR / "ABC-0004-old.md").read_bytes() == expected


def test_every_link_in_a_frozen_moved_file_resolves_after_the_run(tmp_path):
    repo, _ = frozen_repo(tmp_path)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    text = re.sub(r"(?ms)^```.*?^```$|`[^`\n]*`", "", read(repo, FROZEN_DIR + "/ABC-0004-old.md"))
    targets = re.findall(r"\]\(<?([^)\s>]+)", text) + re.findall(r"(?m)^\[[^\]]+\]:\s*(\S+)", text)
    assert len(targets) == 12, targets
    for t in targets:
        if t in ("../../nowhere.md", "../INTENT.md"):
            continue  # broken before the move, and left so
        path = re.sub(r":\d+$", "", t.split("#")[0])
        base = repo if path.startswith("/") else repo / FROZEN_DIR
        assert os.path.exists(os.path.normpath(str(base) + "/" + path.lstrip("/"))), t


def test_the_report_of_a_frozen_moved_file_and_a_frozen_file_that_stays(tmp_path):
    repo, _ = frozen_repo(tmp_path)
    res = run(repo, dry=False)
    out, f = res.stdout, FROZEN_DIR + "/ABC-0004-old.md"
    assert read(repo, "frozen/snap.md") == "[alpha](../docs/register/ABC-0001-alpha.md)\n"
    assert "left alone (frozen): frozen/snap.md:1" in out
    left = [l.split("left alone (frozen): ")[1] for l in out.splitlines()
            if "left alone (frozen): " + f in l]
    lines = read(repo, f).split("\n")
    at = lambda start: next(n for n, l in enumerate(lines, 1) if l.startswith(start))
    assert sorted(left) == sorted("%s:%d docs/register/%s" % (f, at(s), name) for s, name in [
        ("Label:", "ABC-0001-alpha.md"), ("Span:", "ABC-0001-alpha.md"),
        ("Span:", "ABC-0002-beta.md"), ("[fenced]", "ABC-0002-beta.md")]), out
    assert "link already broken: %s:%d ../../nowhere.md" % (f, at("Already")) in out
    assert f in git(repo, "diff", "--cached", "--name-only")


# 9. a link whose text wraps onto a second line ----------------------------------------------
# (as written, as the move leaves it), for a file in closed/.
WRAPPED_MOVED = [
    ("Label: [the\nplan](../../initiatives/ABC-0001-alpha/plans/p.md) here.",
     "Label: [the\nplan](../../../initiatives/ABC-0001-alpha/plans/p.md) here."),
    ("Span: [`ABC-0001`\nand its `plan`](../README.md#top).",
     "Span: [`ABC-0001`\nand its `plan`](../../README.md#top)."),
    ("Split span: [see `the old\nentry`](../README.md) and `code`.",
     "Split span: [see `the old\nentry`](../../README.md) and `code`."),
    ('Target: [readme](\n../README.md "The\nreadme").', 'Target: [readme](\n../../README.md "The\nreadme").'),
    ("> Quoted [the\n> readme](\n> ../README.md).", "> Quoted [the\n> readme](\n> ../../README.md)."),
    ("- [an item that\n  wraps](../README.md)", "- [an item that\n  wraps](../../README.md)"),
    ("A stray [ bracket\nbefore [a\nlink](../README.md).", "A stray [ bracket\nbefore [a\nlink](../../README.md)."),
]
WRAPPED_KEPT = [
    "```\n[fenced\nlink](../README.md)\n```",
    "One [paragraph\n\nand another](../README.md)",
    "> One [quoted\n>\n> and another](../README.md)",
    "One [item\n- and the next](../README.md)",
    "In code: `[a\nlink](../README.md)` stays.",
    "Broken: [no\nwhere](../../nowhere.md).",
]


def wrapped_text(side, pairs=WRAPPED_MOVED, kept=WRAPPED_KEPT, eol="\n"):
    head = "# ABC-0004: Old\n\n**Status:** done"
    return "\n\n".join([head] + [p[side] for p in pairs] + kept).replace("\n", eol) + "\n"


def line_of(text, part):
    return text[:text.index(part)].count("\n") + 1


@pytest.mark.parametrize("frozen,eol", [(True, "\n"), (True, "\r\n"), (False, "\n")],
                         ids=["frozen", "frozen-crlf", "not-frozen"])
def test_a_wrapped_link_in_a_moved_file_is_corrected(tmp_path, frozen, eol):
    repo = make_repo(tmp_path)
    f = "docs/register/closed/ABC-0004-old.md"
    (repo / f).write_bytes(wrapped_text(0, eol=eol).encode())
    if frozen:
        write(repo, ".doc-lint", "frozen: frozen/ docs/register/closed/\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    new = FROZEN_DIR + "/ABC-0004-old.md"
    assert (repo / new).read_bytes() == wrapped_text(1, eol=eol).encode()
    assert "link already broken: %s:%d ../../nowhere.md" % (
        new, line_of(wrapped_text(1), "where](../../nowhere.md)")) in res.stdout


STAYS = [
    ("A [the\nalpha entry](register/ABC-0001-alpha.md) here.",
     "A [the\nalpha entry](register/old/ABC-0001-alpha.md) here."),
    ("From the root: [the\nbeta](/docs/register/ABC-0002-beta.md).",
     "From the root: [the\nbeta](/docs/register/old/ABC-0002-beta.md)."),
    ("Label path: [`docs/register/ABC-0002-beta.md`\nbeta](register/ABC-0002-beta.md).",
     "Label path: [`docs/register/old/ABC-0002-beta.md`\nbeta](register/old/ABC-0002-beta.md)."),
]


def test_a_wrapped_link_in_a_file_that_stays_is_corrected(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/wrap.md", "\n\n".join(p[0] for p in STAYS) + "\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, "docs/wrap.md") == "\n\n".join(p[1] for p in STAYS) + "\n"


@pytest.mark.parametrize("rel,why,target", [
    ("frozen/wrap.md", "frozen", "../docs/register/ABC-0001-alpha.md"),
    ("docs/wrap.txt", "not markdown", "register/ABC-0001-alpha.md")])
def test_a_wrapped_link_in_a_file_left_alone_is_listed(tmp_path, rel, why, target):
    repo = make_repo(tmp_path)
    text = "A [the\nalpha](%s).\n" % target
    write(repo, rel, text)
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert read(repo, rel) == text
    assert "left alone (%s): %s:2 %s" % (why, rel, target) in res.stdout


def test_a_wrapped_link_that_was_already_broken_is_listed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/ABC-0004-old.md", "A [no\nwhere](../../nowhere.md).\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert "link already broken: %s/ABC-0004-old.md:2 ../../nowhere.md" % FROZEN_DIR in res.stdout


# 10. text that only looks like a link ------------------------------------------------------
# For a file in closed/. A link to ../README.md there is one the move breaks. `{up}` is what a
# real link needs in front of it after the move.
SHAPES = {
    "a-code-span-that-wraps": "Write `see\n[a](../README.md) here` as shown.",
    "a-code-span-that-wraps-in-a-quote": "> Write `see\n> [a](../README.md) here` as shown.",
    "a-fence-on-a-list-item": "- ```md\n  [a](../README.md)\n\n  [b](../README.md)\n  ```",
    "a-fence-on-an-ordered-item": "1. ~~~\n   [a](../README.md)\n   ~~~",
    "a-fence-on-a-quote": "> ```\n> [a](../README.md)\n> ```",
    "a-fence-on-an-item-in-a-quote": "> - ```\n>   [a](../README.md)\n>   ```",
    "an-indented-block": "Text.\n\n    [a](../README.md)\n\n    [b](../README.md)\n\t[c](../README.md)",
    "an-indented-block-after-a-heading": "## Head\n    [a](../README.md)",
    "an-indented-block-in-a-list-item": "- item\n\n      [a](../README.md)",
    "an-indented-block-in-a-quote": "> Text.\n>\n>     [a](../README.md)",
    "a-comment-on-one-line": "<!-- [a](../README.md) -->",
    "a-comment-inside-a-line": "Text <!-- [a](../README.md) --> text.",
    "a-comment-that-wraps": "Text <!-- see\n[a](../README.md)\n[the\nb](../README.md) --> text.",
    "a-comment-over-blank-lines": "<!--\n\n[a](../README.md)\n\n```\n\n[b]: ../README.md\n-->",
}
# A real link after each shape: the shape ends where it ends.
AFTER = ("After: [r](../README.md).", "After: [r](../../README.md).")


def moved_closed_file(tmp_path, before, after, frozen):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/ABC-0004-old.md", before)
    if frozen:
        write(repo, ".doc-lint", "frozen: frozen/ docs/register/closed/\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, FROZEN_DIR + "/ABC-0004-old.md") == after
    return res


@pytest.mark.parametrize("frozen", [True, False], ids=["frozen", "not-frozen"])
@pytest.mark.parametrize("shape", list(SHAPES))
def test_text_that_only_looks_like_a_link_is_left_alone(tmp_path, shape, frozen):
    before, after = ("# Old\n\n%s\n\n%s\n" % (SHAPES[shape], a) for a in AFTER)
    moved_closed_file(tmp_path, before, after, frozen)


# Real links that stand near those shapes, as written; the move puts one more `../` in each.
REAL = {
    "nested-item-text": "- one\n  - two\n\n    [a](../README.md)",
    "deeper-item-text": "- one\n  - two\n    - three\n\n      [a](../README.md)",
    "ordered-item-text": "10. one\n\n    [a](../README.md)",
    "indented-line-of-a-paragraph": "Text\n    [a](../README.md)",
    "lazy-line-of-an-item": "- one\ntwo\n\n  [a](../README.md)",
    "footnote-text": "[^1]: one\n\n    [a](../README.md)",
    "after-an-unclosed-fence-on-an-item": "- ```\n  code\n\n[a](../README.md)",
    "after-an-unclosed-fence-on-a-quote": "> ```\n> code\n\n[a](../README.md)",
    "after-a-comment-mark-in-a-code-span": "Write `<!--` first, then [a](../README.md) -->.",
    "after-a-comment-mark-in-a-fence": "```\n<!--\n```\n\n[a](../README.md)",
    "after-a-comment-mark-in-a-line": "An open <!-- mark.\n\n[a](../README.md)",
    "after-an-escaped-backtick": "A \\` mark\nand [a](../README.md) then `b`.",
    "after-a-lone-backtick-in-another-item": "1. a ` mark\n2. [a](../README.md) and ` too",
    "after-a-lone-backtick-in-another-table-row": "a | b\n--|--\n` | x\n[a](../README.md) | `",
}


@pytest.mark.parametrize("frozen", [True, False], ids=["frozen", "not-frozen"])
@pytest.mark.parametrize("name", list(REAL))
def test_a_real_link_near_those_shapes_is_corrected(tmp_path, name, frozen):
    before = "# Old\n\n%s\n" % REAL[name]
    after = before.replace("../README.md", "../../README.md")
    moved_closed_file(tmp_path, before, after, frozen)


def test_a_path_in_a_block_that_opens_on_an_item_or_is_indented_is_listed(tmp_path):
    repo = make_repo(tmp_path)
    text = ("- ```\n  cat docs/register/ABC-0001-alpha.md\n  ```\n\nText.\n\n"
            "    cat docs/register/ABC-0002-beta.md\n")
    write(repo, "docs/code.md", text)
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert read(repo, "docs/code.md") == text
    for line, name in ((2, "ABC-0001-alpha.md"), (7, "ABC-0002-beta.md")):
        assert "left alone (fenced): docs/code.md:%d docs/register/%s" % (line, name) in res.stdout


# 11. the order of the links, and the run's time ----------------------------------------------
def test_a_wrapped_link_before_a_one_line_link_in_a_paragraph(tmp_path):
    before = "# Old\n\n[the\nfirst](../README.md) and [second](../README.md).\n"
    moved_closed_file(tmp_path, before, before.replace("../", "../../"), True)


def register_module():
    loader = importlib.machinery.SourceFileLoader("register_under_test", REG)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# Each is one block of `n` units that a search from each unit to the block's end or start would
# take square time over.
LARGE = {
    "rows": lambda n: "1,docs,word,word,word,word\n" * n,
    "brackets-nothing-closes": lambda n: "[ one two\n" * n + "]\n",
    "links-on-one-line": lambda n: "`a` [b](c.md) " * n + "\n",
    "wrapped-links": lambda n: "[b\nc](d.md) " * n + "\n",
    "titles-nothing-closes": lambda n: '[a](b "c\n' * n,
    "comment-marks-nothing-closes": lambda n: "a <!-- b\n" * n,
}


@pytest.mark.parametrize("name", list(LARGE))
def test_the_time_of_a_large_block_grows_with_its_size(tmp_path, name):
    cs = object.__new__(register_module().CleanStart)
    cs.repo, cs.reg = tmp_path, "docs/register"
    cs.moved, cs.moved_dirs, cs.future_paths = {}, {}, set()

    def seconds(n):
        text, best = LARGE[name](n), []
        for _ in range(3):
            start = time.process_time()
            cs.fix_text(text, tmp_path, tmp_path)
            best.append(time.process_time() - start)
        return min(best)
    # Eight times the size takes eight times as long when the time grows with the size, and 64
    # times as long when it grows with the square.
    small, large = seconds(2000), seconds(16000)
    assert large < 24 * max(small, 0.005), (small, large)


# 12. each rule of the link reading changes some output --------------------------------------
# (the file's text, what the move leaves), for a file in closed/ that stays markdown.
OUTPUT = {
    # A frozen file's link to a path that only the move makes was broken before it.
    "frozen-line-suffix-to-a-made-file": (True, "[x](../INTENT.md:3)\n", None),
    "frozen-definition-to-a-made-file": (True, "[x]: ../INTENT.md\n", None),
    "bare-path-in-a-label": (
        False, "[see docs/register/ABC-0001-alpha.md](sub.md)\n", None),
    "a-heading-ends-a-block": (False, "## A [title\nand](../README.md)\n", None),
    "a-table-row-ends-a-block": (False, "| [a |\nb](../README.md)\n", None),
    "a-numbered-item-starts-a-block": (False, "One [item\n1. and](../README.md)\n", None),
    "a-code-span-holds-a-shorter-run": (False, "``[a\n` b](../README.md)``\n", None),
    "a-shorter-run-closes-nothing": (False, "``a ` [b\nc](../README.md)``\n", None),
    # One of the shapes that the run does not read: the line's own backticks make it code.
    "between-two-wrapping-code-spans": (False, "a ` b\n`[r](../README.md)` c\n", None),
    "a-stray-bracket-before-a-bare-path": (
        False, "[ see docs/register/ABC-0001-alpha.md\n[a\nb](../README.md)\n",
        "[ see docs/register/old/ABC-0001-alpha.md\n[a\nb](../../README.md)\n"),
    "a-wrapped-title": (
        False, "[a](../README.md \"t\nu\")\n", "[a](../../README.md \"t\nu\")\n"),
    # A wrapped match that holds a one-line link is not a link: the one-line link is.
    "a-wrapped-match-over-a-one-line-link": (
        False, "[a](../README.md \"\n[b](../README.md)\n",
        "[a](../README.md \"\n[b](../../README.md)\n"),
}


@pytest.mark.parametrize("name", list(OUTPUT))
def test_each_rule_of_the_link_reading(tmp_path, name):
    frozen, before, after = OUTPUT[name]
    moved_closed_file(tmp_path, before, after or before, frozen)


@pytest.mark.parametrize("last", ["", "\n"], ids=["no-line-end", "line-end"])
def test_a_broken_link_is_listed_with_its_own_line(tmp_path, last):
    repo = make_repo(tmp_path)
    text = "Text\n## [h](no-h.md)\n| [t](no-t.md) |\nText\n[end](no-end.md)" + last
    write(repo, "docs/register/closed/ABC-0004-old.md", text)
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    for line, name in ((2, "no-h.md"), (3, "no-t.md"), (5, "no-end.md")):
        assert "link already broken: %s/ABC-0004-old.md:%d %s\n" % (
            FROZEN_DIR, line, name) in res.stdout


def test_a_frozen_moved_file_that_is_not_markdown_is_left_as_it_is(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/sub/note.txt", "[a](../../README.md)\n")
    write(repo, ".doc-lint", "frozen: frozen/ docs/register/closed/\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    assert read(repo, FROZEN_DIR + "/sub/note.txt") == "[a](../../README.md)\n"


def test_a_frozen_link_to_a_folder_with_no_moved_file_follows_the_folder(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "docs/register/closed/sub/note.txt", "a note\n")
    write(repo, "docs/register/closed/ABC-0004-old.md", "[s](sub/) [e](empty/)\n")
    write(repo, ".doc-lint", "frozen: frozen/ docs/register/closed/\n")
    committed(repo)
    git(repo, "tag", "-f", TAG)
    (repo / "docs/register/closed/empty").mkdir()
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr
    # `sub/` moves with its file. `empty/` holds none, so it stays, and the link follows it.
    assert read(repo, FROZEN_DIR + "/ABC-0004-old.md") == "[s](sub/) [e](../../closed/empty/)\n"


# 9. a `frozen:` value with a `*` ------------------------------------------------------------
@pytest.mark.parametrize("dry, write_tree", [(False, False), (True, True), (True, False)],
                         ids=["real", "dry-run-write", "dry-run"])
@pytest.mark.parametrize("config", ["frozen: frozen/ docs/*/adr/\n",
                                    "frozen: frozen/\n  frozen : docs/*/adr/\n"],
                         ids=["first-line", "later-line"])
def test_a_frozen_value_with_a_star_stops_the_run_and_changes_no_file(tmp_path, config, dry,
                                                                      write_tree):
    repo = make_repo(tmp_path)
    write(repo, ".doc-lint", config)
    committed(repo)
    files = lambda: {p.relative_to(repo).as_posix(): p.read_bytes() for p in repo.rglob("*")
                     if p.is_file() and ".git" not in p.relative_to(repo).parts}
    before, tree = files(), status(repo)
    res = run(repo, dry=dry, write=write_tree)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "docs/*/adr/" in res.stderr and "plain path prefix" in res.stderr, res.stderr
    assert "commit" in res.stderr and "Nothing is written." in res.stderr, res.stderr
    assert files() == before and status(repo) == tree


def test_a_star_in_a_comment_or_another_key_stops_nothing(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, ".doc-lint", "# frozen: docs/*/\nspec-dirs: docs/*/specs/\nfrozen: frozen/\n")
    committed(repo)
    res = run(repo, dry=False)
    assert res.returncode == 0, res.stdout + res.stderr


# 7. the skill pages -------------------------------------------------------------------------
def test_the_pages_say_what_the_script_does():
    cs = (REFS / "clean-start.md").read_text()
    assert "## Mapping" in cs and "three columns" in cs and "`From` endings" in cs
    assert "`register-old-form`" in cs
    assert "`--dry-run --write`" in cs and "scratch clone" in cs
    assert "holds a `*` stops every run" in cs
    fr = (REFS / "friction.md").read_text()
    assert "`<new id>/friction.md`" in fr
    for page in ("clean-start.md", "friction.md", "new-form.md"):
        assert len((REFS / page).read_bytes()) < 14000, page


UNREAD = ["brackets", "escaped `\\]`", "linked image", "next line",
          "between two code spans", "`<a href", "`<...>` target",
          "definition in a quote", "indented four spaces", "a space before the closing bracket",
          "stray backtick", "leads out of the repository"]
# What is rewritten though it is no link, printed wrongly, or slow.
LIMITS = ["code span that wraps", "after a definition or a table", "`\\[e](",
          "`<pre>` or `<div>`", "`sub/f(1).md`", "`x.md?x=1`", "long run of `[`",
          "aren't complete", "holds a `*` stops every run"]


def test_the_page_and_the_help_list_the_shapes_the_run_does_not_read():
    page = (REFS / "clean-start.md").read_text()
    res = subprocess.run([sys.executable, REG, "clean-start", "--help"], capture_output=True,
                         text=True, check=True, env=dict(os.environ, COLUMNS="100"))
    for text in (page, res.stdout):
        flat = " ".join(text.split())
        for shape in UNREAD + LIMITS:
            assert shape in flat, shape
        assert "What is left as written is printed" not in flat
    assert "reads the move's diff before it commits" in " ".join(page.split())


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
