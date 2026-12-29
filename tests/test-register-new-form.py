#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `register` on a register in the new form (skill register-standard: SKILL.md, references/
new-form.md and clean-start.md): entry folders read beside today's single-file entries, `log`,
`next <id>`, and the archive `old/`.

Run: python3 tests/apply-suites.py run test-register-new-form.py

What is held:
  1. A folder entry (`ABC-0040/state.md`, `part-<n>.md`) is listed, counted and shown in the same
     register as a single-file entry; its task counts come from its part files.
  2. `log <id> <text>` appends `- HH:MM <text>` to `history/<date>.md`, creating the file with its
     `# <id>: <date>` heading, and appends to a file that exists.
  3. `next <id>` gives the next free part id and task id; `next <id>.<n>` the next task id in part n;
     a dropped task's number is not given again.
  4. `next`, `show` and `list --match` read `old/`, so an archived id is never reused and can be
     found; `show <old id>` prints that id's lines from `old/MAP.md`.
  5. `list --open`, `list` and `stats` leave the archive out; `related` and `health` read it,
     and `health` reports nothing about an archived entry itself.
  6. `register-lint` and `register` agree on what an entry folder is."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
REG = os.environ.get("REGISTER_BIN", str(HERE.parent / source_path("private_dot_local/bin/executable_register")))
LINT = HERE.parent / source_path("private_dot_local") / "bin" / "executable_register-lint"


def reg(root, *args, now="2026-12-17T09:05"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["REGISTER_NOW"] = now
    return subprocess.run([sys.executable, REG, "--root", str(root), *args],
                          capture_output=True, text=True, env=env)


STATE = """# {id}: {title}

- **What:** w.
- **Wanted:** x.
- **Goals:** g.
- **Non-goals:** n.
- **Agreed:** not yet.
- **Status:** {status}
- **Parts:**
  - {id}.1 One: active
- **Where it stands:** at the start.
- **Done when:** it is done. And more.
"""
PART = """# {id}.{n}: Part

- **Status:** {status}
- **Done when:** the part is done.

## Tasks

{tasks}
"""


def folder_entry(root, eid, title="New thing", status="active", parts=None):
    d = root / eid
    d.mkdir(parents=True)
    (d / "state.md").write_text(STATE.format(id=eid, title=title, status=status))
    for n, (pstatus, tasks) in (parts or {1: ("active", ["- [ ] %s.1.1 first" % eid])}).items():
        (d / ("part-%d.md" % n)).write_text(
            PART.format(id=eid, n=n, status=pstatus, tasks="\n".join(tasks)))
    return d


def old_entry(directory, eid, status="active", title="Old thing"):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (eid + "-slug.md")).write_text(
        "---\nid: %s\ntitle: %s\nstatus: %s\nowner: x\n---\n\n# %s\n" % (eid, title, status, eid))


@pytest.fixture
def r(tmp_path):
    root = tmp_path / "docs" / "register"
    root.mkdir(parents=True)
    old_entry(root, "ABC-0002", "active", "Single file thing")
    folder_entry(root, "ABC-0040", "Folder thing", parts={
        1: ("active", ["- [ ] ABC-0040.1.1 a", "- [x] ABC-0040.1.2 b. Proof: run 1.",
                       "- [-] ABC-0040.1.4 c. Dropped 2026-12-01: no."]),
        2: ("queued", ["- [ ] ABC-0040.2.1 d"])})
    old = root / "old"
    old_entry(old, "ABC-0007", "active", "Archived open")
    old_entry(old / "closed", "ABC-0009", "done", "Archived closed")
    (old / "MAP.md").write_text("# Map\n\n- ABC-0007: went to ABC-0040.1.\n"
                                "- ABC-0071: left out, dup.\n- ABC-0009, task 2: ABC-0040.2.1\n")
    return root


# 1. both forms, one register
def test_list_reads_both_forms(r):
    out = reg(r, "list").stdout
    assert "ABC-0002" in out and "ABC-0040" in out and "Folder thing" in out


def test_stats_counts_folder_entry_status(r):
    d = json.loads(reg(r, "stats", "--json").stdout)
    assert d == {"active": 2, "total": 2}


def test_list_json_task_counts_from_part_files(r):
    rows = {e["id"]: e for e in json.loads(reg(r, "list", "--json").stdout)}
    f = rows["ABC-0040"]
    assert (f["tasks_open"], f["tasks_total"]) == (2, 3)    # [-] is neither open nor total
    assert f["title"] == "Folder thing" and f["done"] == "it is done."


def test_show_folder_entry_prints_state_and_parts(r):
    out = reg(r, "show", "ABC-0040").stdout
    assert "# ABC-0040: Folder thing" in out and "ABC-0040.2.1 d" in out


def test_folder_entry_done_is_closed(r):
    (r / "ABC-0040" / "state.md").write_text(
        STATE.format(id="ABC-0040", title="Folder thing", status="done"))
    assert [e["id"] for e in json.loads(reg(r, "list", "--open", "--json").stdout)] == ["ABC-0002"]


# 2. log
def test_log_creates_the_dated_file_with_heading(r):
    p = reg(r, "log", "ABC-0040", "ABC-0040.1.1", "done:", "run", "5")
    assert p.returncode == 0, p.stderr
    f = r / "ABC-0040" / "history" / "2026-12-17.md"
    assert f.read_text() == "# ABC-0040: 2026-12-17\n\n- 09:05 ABC-0040.1.1 done: run 5\n"


def test_log_appends_to_an_existing_day_and_uses_that_days_file(r):
    reg(r, "log", "ABC-0040", "one", now="2026-12-17T09:05")
    reg(r, "log", "ABC-0040", "two", now="2026-12-17T14:30")
    reg(r, "log", "ABC-0040", "next day", now="2026-12-18T08:00")
    h = r / "ABC-0040" / "history"
    assert (h / "2026-12-17.md").read_text() == (
        "# ABC-0040: 2026-12-17\n\n- 09:05 one\n- 14:30 two\n")
    assert (h / "2026-12-18.md").read_text().endswith("- 08:00 next day\n")


def test_log_refuses_old_form_archive_and_empty(r):
    assert reg(r, "log", "ABC-0002", "x").returncode == 1
    assert reg(r, "log", "ABC-0007", "x").returncode == 1
    assert reg(r, "log", "ABC-0040").returncode == 1
    assert not (r / "ABC-0002" ).exists()


# 3. next <id>
def test_next_entry_gives_next_part_and_task_in_current_part(r):
    # parts 1, 2 exist -> part 3; part 1 is the current (active) part, tasks 1, 2 and 4 (dropped) used
    assert reg(r, "next", "ABC-0040").stdout.splitlines() == ["part ABC-0040.3", "task ABC-0040.1.5"]


def test_next_part_id_task(r):
    assert reg(r, "next", "ABC-0040.2").stdout.strip() == "ABC-0040.2.2"
    assert reg(r, "next", "ABC-0040.9").returncode == 1


def test_next_for_an_entry_with_no_parts_starts_at_one(r):
    d = r / "ABC-0041"
    d.mkdir()
    (d / "state.md").write_text(STATE.format(id="ABC-0041", title="t", status="queued"))
    assert reg(r, "next", "ABC-0041").stdout.splitlines()[0] == "part ABC-0041.2"  # state names .1


def test_next_id_of_an_old_form_entry_is_refused(r):
    assert reg(r, "next", "ABC-0002").returncode == 1


# 4. archive read by next, show, list --match
def test_next_entry_id_skips_archived_ids(r):
    old_entry(r / "old", "ABC-0099", "done")
    assert reg(r, "next").stdout.strip() == "ABC-0100"


def test_list_match_finds_archived(r):
    out = reg(r, "list", "--match", "Archived").stdout
    assert "ABC-0007" in out and "ABC-0009" in out


def test_show_old_id_prints_map_lines_and_entry(r):
    out = reg(r, "show", "ABC-0007").stdout
    assert "went to ABC-0040.1" in out and "# ABC-0007" in out
    assert "ABC-0071" not in out and "ABC-0009" not in out


def test_show_old_id_with_only_map_lines(r):
    p = reg(r, "show", "ABC-0071")
    assert p.returncode == 0 and "left out, dup" in p.stdout


def test_show_unknown_id_fails(r):
    assert reg(r, "show", "ABC-0500").returncode == 1


# 5. the archive is out of open lists and counts
def test_open_list_and_count_leave_the_archive_out(r):
    assert [e["id"] for e in json.loads(reg(r, "list", "--open", "--json").stdout)] == [
        "ABC-0002", "ABC-0040"]
    assert [e["id"] for e in json.loads(reg(r, "list", "--json").stdout)] == ["ABC-0002", "ABC-0040"]
    assert json.loads(reg(r, "stats", "--json").stdout)["total"] == 2
    assert "ABC-0007" not in reg(r, "list", "--match", "Archived", "--open").stdout


def test_a_register_of_only_folders_and_an_archive_works(tmp_path):
    root = tmp_path / "register"
    folder_entry(root, "ABC-0040")
    old_entry(root / "old", "ABC-0007")
    assert json.loads(reg(root, "stats", "--json").stdout)["total"] == 1


# 7. related and health read the archive
def test_related_finds_archived_entries(r):
    out = reg(r, "related", "archived").stdout
    assert "ABC-0007" in out and "ABC-0009" in out


def test_health_reads_the_archive_and_reports_nothing_about_it(tmp_path):
    (tmp_path / ".git").mkdir()
    root = tmp_path / "docs" / "register"
    root.mkdir(parents=True)
    (root / "ABC-0002-gated.md").write_text(
        "---\nid: ABC-0002\ntitle: Gated\nstatus: blocked\nowner: x\ngate: ABC-0009\n---\n\n# x\n")
    folder_entry(root, "ABC-0040")
    old = root / "old"
    old_entry(old / "closed", "ABC-0009", "done", "Archived closed")
    old.joinpath("ABC-0007-slug.md").write_text(
        "---\nid: ABC-0007\ntitle: Old standing\nstatus: standing\nowner: x\ncadence: weekly\n"
        "verified: 2026-01-01\n---\n\n# ABC-0007\n\nIts plan is x-plan.md.\n")
    plans = tmp_path / "docs" / "plans"
    plans.mkdir()
    (plans / "x-plan.md").write_text("# x\n")
    (plans / "y-plan.md").write_text("# y\n")
    out = reg(root, "health").stdout
    assert "y-plan.md: named by nothing" in out
    assert "x-plan.md" not in out
    assert "[gate-closed] ABC-0002: blocked, gated on ABC-0009, which is done" in out
    assert "gate-untyped" not in out
    assert "ABC-0007" not in out


# 6. agreement with register-lint
def test_lint_and_register_agree_on_what_an_entry_folder_is(r):
    (r / "NOTANID").mkdir()
    (r / "NOTANID" / "state.md").write_text("# x\n")
    (r / "ABC-0050").mkdir()          # no state.md
    (r / "ABC-0050" / "part-1.md").write_text("# x\n")
    lint = subprocess.run([sys.executable, str(LINT), str(r)], capture_output=True,
                          text=True)
    assert "1 entry folder(s)" in lint.stdout + lint.stderr
    ids = {e["id"] for e in json.loads(reg(r, "list", "--json").stdout) if e["owner"] == ""}
    assert ids == {"ABC-0040"}


# 8. the facts `fleet-readout week` reads: each part's status and each task's state, and the groups
# of INTENT.md
def test_list_json_gives_a_folder_entry_its_parts_with_status_and_task_states(r):
    rows = {e["id"]: e for e in json.loads(reg(r, "list", "--json").stdout)}
    assert rows["ABC-0040"]["parts"] == [
        {"file": "part-1.md", "status": "active", "tasks": [
            {"id": "ABC-0040.1.1", "state": "open"}, {"id": "ABC-0040.1.2", "state": "done"},
            {"id": "ABC-0040.1.4", "state": "dropped"}]},
        {"file": "part-2.md", "status": "queued", "tasks": [
            {"id": "ABC-0040.2.1", "state": "open"}]}]


def test_list_json_gives_a_single_file_entry_no_parts_key(r):
    rows = {e["id"]: e for e in json.loads(reg(r, "list", "--json").stdout)}
    assert "parts" not in rows["ABC-0002"]


def test_a_task_line_inside_a_fence_is_not_a_task(r):
    part = r / "ABC-0040" / "part-2.md"
    part.write_text(part.read_text() + "\n```\n- [x] ABC-0040.2.9 shown, not a task\n```\n")
    rows = {e["id"]: e for e in json.loads(reg(r, "list", "--json").stdout)}
    assert [t["id"] for t in rows["ABC-0040"]["parts"][1]["tasks"]] == ["ABC-0040.2.1"]


def test_intent_json_gives_the_ids_of_each_group_in_order(r):
    (r / "INTENT.md").write_text(
        "# Intent\n\n## Now\n\n- ABC-0040: Folder thing\n\n## Next\n\n- ABC-0002: Single\n"
        "- ABC-0099: no folder\n\n## Later\n\n")
    p = reg(r, "intent", "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"present": True, "now": ["ABC-0040"],
                                    "next": ["ABC-0002", "ABC-0099"], "later": []}


def test_intent_json_without_the_file_says_it_is_absent(r):
    p = reg(r, "intent", "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"present": False, "now": [], "next": [], "later": []}


def test_intent_text_prints_a_line_for_each_group(r):
    (r / "INTENT.md").write_text("## Now\n\n- ABC-0040: x\n\n## Next\n\n## Later\n\n- ABC-0002: y\n")
    out = reg(r, "intent").stdout
    assert out.splitlines() == ["now: ABC-0040", "next: -", "later: ABC-0002"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
