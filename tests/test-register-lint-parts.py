#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for register-lint's checks on a new-form register's parts, each seat's limit of active
entries, the order file `INTENT.md`, and the archive `old/`. Each rule has a good case and a bad
case. The fleet record the limit is read from is a fixture, given to `fleet-decl` through
FLEET_RECORD, FLEET_DEVEL_ROOT and FLEET_DECL_CMD."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOL = ROOT / source_path("private_dot_local") / "bin" / "executable_register-lint"
DECL = ROOT / source_path("private_dot_local") / "bin" / "executable_fleet-decl"
NO_RECORD = "/nonexistent/record.yaml"


def lint(*args, record=NO_RECORD, devel=None, decl=None, cwd=None):
    env = dict(os.environ, FLEET_RECORD=str(record),
               FLEET_DECL_CMD=decl if decl is not None else "%s %s" % (sys.executable, DECL))
    if devel:
        env["FLEET_DEVEL_ROOT"] = str(devel)
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True,
                          env=env, cwd=cwd)


# ---- builders ----------------------------------------------------------------------------

def state_text(eid, status="queued", seats=""):
    return ("# %s: A piece of work\n\n- **What:** w.\n- **Wanted:** x.\n- **Goals:** g.\n"
            "- **Non-goals:** n.\n- **Agreed:** y.\n- **Status:** %s%s\n- **Done when:** d.\n"
            % (eid, status, (" " + seats) if seats else ""))


def part_text(eid, n, status="active", tasks=None, heading=None, done_when=True):
    tasks = ["- [ ] %s.%d.1 Do it." % (eid, n)] if tasks is None else tasks
    head = heading if heading is not None else "# %s.%d: A part" % (eid, n)
    return "%s\n\n- **Status:** %s\n%s\n## Tasks\n\n%s\n" % (
        head, status, "- **Done when:** d.\n" if done_when else "", "\n".join(tasks))


def add_entry(reg, eid, status="queued", seats="", parts=None, state=None):
    """parts: list of (status, tasks or None) in order from part 1, or a dict n -> text."""
    d = reg / eid
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.md").write_text(state if state is not None else state_text(eid, status, seats))
    if parts is None:
        parts = [("active" if status == "active" else "queued", None)]
    if isinstance(parts, dict):
        for n, text in parts.items():
            (d / ("part-%d.md" % n)).write_text(text)
    else:
        for n, (pst, tasks) in enumerate(parts, 1):
            (d / ("part-%d.md" % n)).write_text(part_text(eid, n, pst, tasks))


def write_intent(reg, now=(), nxt=(), later=(), extra=""):
    def lines(ids):
        return "".join("- %s: A piece of work\n" % i for i in ids)
    (reg / "INTENT.md").write_text("## Now\n\n%s\n## Next\n\n%s\n## Later\n\n%s%s"
                                   % (lines(now), lines(nxt), lines(later), extra))


def make(tmp_path, entries=("ABC-0001",), intent=True, **kw):
    """A register with one queued entry per id, each in Later."""
    reg = tmp_path / "devel" / "proj" / "docs" / "register"
    reg.mkdir(parents=True)
    (tmp_path / "devel" / "proj" / ".git").mkdir()
    for eid in entries:
        add_entry(reg, eid)
    if intent:
        write_intent(reg, later=entries)
    return reg


def sub(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def refused(r, kind, where=None):
    assert r.returncode == 1, r.stdout + r.stderr
    assert "[%s]" % kind in r.stdout, r.stdout
    if where:
        assert any(l.startswith("[%s] %s" % (kind, where)) for l in r.stdout.splitlines()), r.stdout


def clean(r):
    assert r.returncode == 0, r.stdout + r.stderr


# ---- parts: numbering and headings ---------------------------------------------------------

def test_baseline_register_is_clean(tmp_path):
    clean(lint(str(make(tmp_path))))


def test_part_numbers_with_a_gap_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-3.md").write_text(part_text("ABC-0001", 3, "queued"))
    refused(lint(str(reg)), "part-number", "ABC-0001")


def test_part_numbers_not_starting_at_one_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").rename(reg / "ABC-0001" / "part-2.md")
    (reg / "ABC-0001" / "part-2.md").write_text(part_text("ABC-0001", 2))
    refused(lint(str(reg)), "part-number")


def test_part_numbers_without_a_gap_pass(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-2.md").write_text(part_text("ABC-0001", 2, "queued"))
    clean(lint(str(reg)))


@pytest.mark.parametrize("heading", ["# ABC-0001.2: A part", "# ABC-0002.1: A part",
                                     "# ABC-0001.1 A part", "## ABC-0001.1: A part", "A part"])
def test_part_heading_must_match_file_and_entry(tmp_path, heading):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(part_text("ABC-0001", 1, heading=heading))
    refused(lint(str(reg)), "heading-id", "ABC-0001/part-1.md")


def test_state_heading_must_match_folder(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "state.md").write_text(state_text("ABC-0009"))
    refused(lint(str(reg)), "heading-id", "ABC-0001/state.md")


def test_part_without_done_when_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(part_text("ABC-0001", 1, done_when=False))
    refused(lint(str(reg)), "no-done-when", "ABC-0001/part-1.md")


# ---- parts: tasks --------------------------------------------------------------------------

def tasks(eid, n, count, mark=" "):
    return ["- [%s] %s.%d.%d Task %d." % (mark, eid, n, k, k) for k in range(1, count + 1)]


def test_twenty_open_tasks_pass(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=tasks("ABC-0001", 1, 20)))
    clean(lint(str(reg)))


def test_twenty_one_open_tasks_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=tasks("ABC-0001", 1, 21)))
    r = lint(str(reg))
    refused(r, "part-tasks", "ABC-0001/part-1.md")
    assert "split" in r.stdout.lower()


def test_done_tasks_do_not_count_towards_twenty(tmp_path):
    reg = make(tmp_path)
    t = tasks("ABC-0001", 1, 30, "x")
    t[0] = "- [ ] ABC-0001.1.1 Open one."
    (reg / "ABC-0001" / "part-1.md").write_text(part_text("ABC-0001", 1, tasks=t))
    clean(lint(str(reg)))


def test_task_id_of_another_part_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] ABC-0001.2.1 Wrong part."]))
    refused(lint(str(reg)), "task-id", "ABC-0001/part-1.md")


def test_task_id_of_another_entry_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] ABC-0002.1.1 Wrong entry."]))
    refused(lint(str(reg)), "task-id")


def test_task_without_an_id_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] Do a thing with no number."]))
    refused(lint(str(reg)), "task-id")


def test_repeated_task_id_refused(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] ABC-0001.1.1 One.", "- [x] ABC-0001.1.1 Again."]))
    refused(lint(str(reg)), "task-id")


def test_distinct_task_ids_of_the_part_pass(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] ABC-0001.1.1 One.", "- [x] ABC-0001.1.7 Two.",
                                        "- [-] ABC-0001.1.3 Three, dropped."]))
    clean(lint(str(reg)))


# ---- parts: closing ------------------------------------------------------------------------

@pytest.mark.parametrize("entry_status", ["done", "dropped"])
@pytest.mark.parametrize("open_status", ["queued", "active", "held", "blocked on x"])
def test_closed_entry_with_an_open_part_refused(tmp_path, entry_status, open_status):
    reg = make(tmp_path, intent=False)
    add_entry(reg, "ABC-0001", entry_status,
              parts=[("done", ["- [x] ABC-0001.1.1 Done. Proof: run."]), (open_status, None)])
    write_intent(reg)
    r = lint(str(reg))
    refused(r, "entry-closed-open-part", "ABC-0001/state.md")
    assert "ABC-0001.2" in r.stdout


@pytest.mark.parametrize("entry_status", ["done", "dropped"])
def test_closed_entry_with_closed_parts_passes(tmp_path, entry_status):
    reg = make(tmp_path, intent=False)
    add_entry(reg, "ABC-0001", entry_status,
              state=state_text("ABC-0001", entry_status) + PROOF_LINE,
              parts=[("done", ["- [x] ABC-0001.1.1 Done. Proof: run."]),
                     ("dropped", ["- [-] ABC-0001.2.1 Dropped."])])
    proof_file(reg, "ABC-0001")
    write_intent(reg)
    clean(lint(str(reg)))


def test_done_part_with_an_open_task_refused(tmp_path):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0001", parts=[("done", ["- [x] ABC-0001.1.1 A.", "- [ ] ABC-0001.1.2 B."]),
                                      ("active", None)])
    r = lint(str(reg))
    refused(r, "part-done-open-task", "ABC-0001/part-1.md")
    assert "ABC-0001.1.2" in r.stdout


def test_done_part_with_only_closed_tasks_passes(tmp_path):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0001", parts=[("done", ["- [x] ABC-0001.1.1 A.", "- [-] ABC-0001.1.2 B."]),
                                      ("active", None)])
    clean(lint(str(reg)))


# ---- draft: the part-number and 20-task rules ----------------------------------------------

def draft_text(parts, tasks_for=None):
    body = ("## Order\n\n### Now\n\n- ABC-0040: Tidy\n\n## ABC-0040: Tidy\n\n- **Goals:** g.\n"
            "- **Status:** active\n- **Done when:** d.\n\n")
    for n in parts:
        body += "### ABC-0040.%d: Part\n\n- **Status:** %s\n- **Done when:** d.\n" % (
            n, "active" if n == parts[0] else "queued")
        body += "".join("- [ ] ABC-0040.%d.%d Task.\n" % (n, k)
                        for k in range(1, ((tasks_for or {}).get(n, 1)) + 1)) + "\n"
    return body


def draft(tmp_path, text):
    f = tmp_path / "draft.md"
    f.write_text(text)
    return str(f)


def test_draft_good_parts_pass(tmp_path):
    clean(lint("--draft", draft(tmp_path, draft_text([1, 2], {1: 20}))))


def test_draft_part_gap_refused(tmp_path):
    refused(lint("--draft", draft(tmp_path, draft_text([1, 3]))), "part-number", "ABC-0040")


def test_draft_twenty_one_tasks_refused(tmp_path):
    refused(lint("--draft", draft(tmp_path, draft_text([1, 2], {1: 21}))), "part-tasks",
            "ABC-0040.1")


def with_task(tmp_path, task):
    return draft(tmp_path, draft_text([1]).replace("- [ ] ABC-0040.1.1 Task.", task))


@pytest.mark.parametrize("task", [
    "- [ ] ABC-0040.1.1 Task. From ABC-0007, task 3.",
    "- [ ] ABC-0040.1.1 Task. From ABC-0007, whole.",
    "- [ ] ABC-0040.1.1 Task with no source.",
    "- [ ] ABC-0040.1.1 Task. From ABC-0007, task 3. More.",
    "- [ ] ABC-0040.1.1 From ABC-0007's notes, write the plan.",
    "- [ ] ABC-0040.1.1 Write the plan from the notes in From ABC-0007's file.",
    "- [x] ABC-0040.1.1 Task. From ABC-0007, task 3. Proof: run 12.",
    "- [x] ABC-0040.1.1 Task. From ABC-0007, whole. Proof: commit abc123.",
    "- [-] ABC-0040.1.1 Task. From ABC-0007, task 3. Dropped 2026-12-17: not needed."])
def test_draft_from_good_endings_pass(tmp_path, task):
    clean(lint("--draft", with_task(tmp_path, task)))


@pytest.mark.parametrize("task", [
    "- [ ] ABC-0040.1.1 Task. From ABC-0007.",
    "- [ ] ABC-0040.1.1 Task. From ABC-0007, task 3",
    "- [ ] ABC-0040.1.1 Task. From ABC-0007, parts.",
    "- [ ] ABC-0040.1.1 Task. From XYZ-0007, whole.",
    "- [x] ABC-0040.1.1 Task. From ABC-0007. Proof: run 12.",
    "- [-] ABC-0040.1.1 Task. From ABC-0007, parts. Dropped 2026-12-17: not needed."])
def test_draft_from_bad_endings_refused(tmp_path, task):
    r = lint("--draft", with_task(tmp_path, task))
    refused(r, "draft-from", "ABC-0040.1")
    assert "task <n>" in r.stdout and "whole" in r.stdout


# ---- the limit of active entries -----------------------------------------------------------

SEAT = """  {name}:
    scope: {scope}
    leakPolicy: private
    canonical: {name}-seat
    canonicalIdentity: x
    canonicalLaunchDir: {scope}
    canonicalLaunchModel: opus
    canonicalMachines: [one]
{extra}"""


def fleet_record(tmp_path, reg, limit=None, builder_limit=None, builder=True, raw=None, own=True):
    """A record: a project `proj` holding the register, with a seat `proj-seat`, and a builder
    seat `bld-seat` whose canonicalRegister is the register's directory."""
    path = tmp_path / "mani.yaml"
    if raw is not None:
        path.write_text(raw)
        return path
    body = "projects:\n"
    if own:
        body += SEAT.format(name="proj", scope="proj", extra=(
            "    canonicalActiveLimit: %s\n" % limit if limit is not None else ""))
    if builder:
        extra = ["canonicalRole: builder", "canonicalManager: proj-seat",
                 "canonicalRegister: %s" % reg, "canonicalDecisions: %s" % (reg.parent / "adr")]
        if builder_limit is not None:
            extra.append("canonicalActiveLimit: %s" % builder_limit)
        body += SEAT.format(name="bld", scope="bld", extra="".join("    %s\n" % l for l in extra))
    path.write_text(body)
    return path


def three_active(tmp_path, seats=("", "", ""), status="active"):
    reg = make(tmp_path, entries=(), intent=False)
    ids = ["ABC-000%d" % (i + 1) for i in range(len(seats))]
    for eid, s in zip(ids, seats):
        add_entry(reg, eid, status, seats=s)
    write_intent(reg, now=ids)
    return reg


def run(tmp_path, reg, record=None, **kw):
    return lint(str(reg), record=record or NO_RECORD, devel=tmp_path / "devel", **kw)


def test_default_limit_is_two_with_no_record_and_says_so(tmp_path):
    reg = three_active(tmp_path, ("", ""))
    r = run(tmp_path, reg)
    clean(r)
    assert "is 2 for the register as a whole" in r.stderr
    reg = three_active(tmp_path / "x", ("", "", ""))
    r = run(tmp_path / "x", reg)
    refused(r, "active-limit")
    assert "limit of 2" in r.stdout and "ABC-0001" in r.stdout and "ABC-0003" in r.stdout


def test_default_limit_with_no_fleet_decl_at_all(tmp_path):
    reg = three_active(tmp_path, ("", "", ""))
    r = run(tmp_path, reg, decl="/nonexistent/fleet-decl")
    refused(r, "active-limit")
    assert "fleet-decl" in r.stderr


def test_blocked_and_queued_entries_do_not_count(tmp_path):
    reg = three_active(tmp_path, ("", ""))
    add_entry(reg, "ABC-0003", "blocked on the human, since 2026-12-01")
    add_entry(reg, "ABC-0004", "queued")
    write_intent(reg, now=["ABC-0001", "ABC-0002", "ABC-0003", "ABC-0004"])
    clean(run(tmp_path, reg))


def test_a_seat_limit_read_from_the_record_raises_the_limit(tmp_path):
    reg = three_active(tmp_path, ("", "", ""))
    clean(run(tmp_path, reg, fleet_record(tmp_path, reg, limit=3)))


def test_a_seat_with_no_key_has_two(tmp_path):
    reg = three_active(tmp_path, ("", "", ""))
    r = run(tmp_path, reg, fleet_record(tmp_path, reg))
    refused(r, "active-limit")
    assert "proj-seat" in r.stdout and "limit of 2" in r.stdout


def test_a_seat_limit_lower_than_two_is_enforced(tmp_path):
    reg = three_active(tmp_path, ("", ""))
    r = run(tmp_path, reg, fleet_record(tmp_path, reg, limit=1))
    refused(r, "active-limit")
    assert "proj-seat" in r.stdout and "limit of 1" in r.stdout


def test_entries_naming_a_builder_seat_count_for_it(tmp_path):
    # Three active: two name the builder seat (limit 1), one names none (the register's own seat).
    reg = three_active(tmp_path, ("(bld-seat)", "bld-seat", ""))
    rec = fleet_record(tmp_path, reg, builder_limit=1)
    r = run(tmp_path, reg, rec)
    refused(r, "active-limit")
    assert "bld-seat" in r.stdout and "limit of 1" in r.stdout
    assert "ABC-0001" in r.stdout and "ABC-0002" in r.stdout
    assert "proj-seat" not in r.stdout
    clean(run(tmp_path, reg, fleet_record(tmp_path, reg, builder_limit=2)))


def test_an_entry_naming_no_seat_counts_for_the_own_seat(tmp_path):
    reg = three_active(tmp_path, ("bld-seat", "bld-seat", ""))
    rec = fleet_record(tmp_path, reg, limit=1)
    clean(run(tmp_path, reg, rec))
    reg2 = three_active(tmp_path / "y", ("bld-seat", "", ""))
    r = run(tmp_path / "y", reg2, fleet_record(tmp_path / "y", reg2, limit=1))
    refused(r, "active-limit")
    assert "proj-seat" in r.stdout and "ABC-0002" in r.stdout and "ABC-0003" in r.stdout


def test_a_seat_name_is_matched_as_a_whole_word(tmp_path):
    reg = three_active(tmp_path, ("bld-seats", "xbld-seat", "bld-seat-two"))
    # None names the builder seat, so all three count for the own seat (limit 2).
    r = run(tmp_path, reg, fleet_record(tmp_path, reg))
    refused(r, "active-limit")
    assert "proj-seat has 3 active entries" in r.stdout and "bld-seat has" not in r.stdout


def test_an_unusable_record_fails_closed(tmp_path):
    reg = three_active(tmp_path, ("", ""))
    rec = fleet_record(tmp_path, reg, raw="projects: [unclosed\n")
    r = run(tmp_path, reg, rec)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "unusable" in r.stderr and "[active-limit]" not in r.stdout


# "²" passes str.isdigit() and int() refuses it.
@pytest.mark.parametrize("seat, limits", [
    ("proj-seat", {"limit": "0"}),
    ("proj-seat", {"limit": "-1"}),
    ("proj-seat", {"limit": "1.5"}),
    ("proj-seat", {"limit": "many"}),
    ("proj-seat", {"limit": "²"}),
    ("bld-seat", {"builder_limit": "0"}),
], ids=["zero", "negative", "fraction", "word", "superscript-digit", "builder-zero"])
def test_a_limit_that_is_no_positive_integer_fails_closed(tmp_path, seat, limits):
    reg = three_active(tmp_path, ("", ""))
    r = run(tmp_path, reg, fleet_record(tmp_path, reg, **limits))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "unusable" in r.stderr and "[active-limit]" not in r.stdout
    assert seat in r.stderr and "canonicalActiveLimit" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr


def worktree_copy(tmp_path, reg, name="w1"):
    """A git worktree of the register's repository, under <repo>/.claude/worktrees/<name>, with
    the register copied in and a `.git` file naming the main checkout's worktree directory."""
    import shutil
    top = reg.parent.parent
    wt = top / ".claude" / "worktrees" / name
    wt.mkdir(parents=True)
    (top / ".git" / "worktrees" / name).mkdir(parents=True)
    (wt / ".git").write_text("gitdir: %s\n" % (top / ".git" / "worktrees" / name))
    shutil.copytree(reg, wt / "docs" / "register")
    return wt / "docs" / "register"


def test_builder_seats_are_found_in_a_worktree_as_in_the_main_checkout(tmp_path):
    reg = three_active(tmp_path, ("bld-seat", "bld-seat", "bld-seat"))
    rec = fleet_record(tmp_path, reg, builder_limit=3)
    clean(run(tmp_path, reg, rec))
    wt = worktree_copy(tmp_path, reg)
    r = run(tmp_path, wt, rec)
    clean(r)
    # And the limit still bites there: a builder at 2 refuses three entries naming it.
    r = run(tmp_path, wt, fleet_record(tmp_path, reg, builder_limit=2))
    refused(r, "active-limit")
    assert "bld-seat has 3 active entries" in r.stdout


def test_builder_with_no_own_seat_does_not_crash(tmp_path):
    reg = three_active(tmp_path, ("bld-seat", "bld-seat", ""))
    rec = fleet_record(tmp_path, reg, own=False)
    r = run(tmp_path, reg, rec)
    clean(r)      # the entry naming no seat has no seat to count for; the builder has two of three
    assert "Traceback" not in r.stderr
    reg2 = three_active(tmp_path / "q", ("bld-seat", "bld-seat", "bld-seat"))
    r = run(tmp_path / "q", reg2, fleet_record(tmp_path / "q", reg2, own=False))
    refused(r, "active-limit")
    assert "bld-seat has 3 active entries" in r.stdout and "Traceback" not in r.stderr


# ---- tasks inside a fenced code block ------------------------------------------------------

def test_task_lines_in_a_fence_are_not_counted_or_checked(tmp_path):
    reg = make(tmp_path)
    fenced = ["", "```markdown"] + tasks("ABC-0001", 1, 25) + ["- [ ] Bad id line.", "```"]
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["- [ ] ABC-0001.1.1 Real."] + fenced))
    clean(lint(str(reg)))


def test_a_fence_does_not_supply_the_tasks_a_current_part_needs(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "part-1.md").write_text(
        part_text("ABC-0001", 1, tasks=["```", "- [ ] ABC-0001.1.1 Example.", "```"]))
    refused(lint(str(reg)), "no-tasks", "ABC-0001/part-1.md")


def test_an_open_task_in_a_fence_does_not_hold_a_done_part_open(tmp_path):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0001", parts={1: part_text(
        "ABC-0001", 1, "done", ["- [x] ABC-0001.1.1 A. Proof: run.", "```", "- [ ] ABC-0001.1.2 Ex.",
                                "```"]), 2: part_text("ABC-0001", 2, "active")})
    clean(lint(str(reg)))


# ---- fleet-decl --check: the key ----------------------------------------------------------

def decl_check(tmp_path, value):
    reg = make(tmp_path)
    rec = fleet_record(tmp_path, reg, limit=value, builder=False)
    env = dict(os.environ, FLEET_RECORD=str(rec), FLEET_DEVEL_ROOT=str(tmp_path / "devel"))
    p = subprocess.run([sys.executable, str(DECL), "--check"], env=env, capture_output=True,
                       text=True)
    return p.returncode, p.stdout + p.stderr


@pytest.mark.parametrize("value", ["3", "1", "12"])
def test_fleet_decl_accepts_a_positive_integer(tmp_path, value):
    rc, out = decl_check(tmp_path, value)
    assert rc == 0, out


@pytest.mark.parametrize("value", ["0", "-1", "2.5", '"3"', "many", "true"])
def test_fleet_decl_refuses_other_values(tmp_path, value):
    rc, out = decl_check(tmp_path, value)
    assert rc != 0 and "[canonicalActiveLimit-value]" in out, out


# ---- INTENT.md -----------------------------------------------------------------------------

def test_missing_intent_refused(tmp_path):
    refused(lint(str(make(tmp_path, intent=False))), "intent-missing")


def test_open_entry_not_in_intent_refused(tmp_path):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0002")
    r = lint(str(reg))
    refused(r, "intent-absent")
    assert "ABC-0002" in r.stdout and "ABC-0001" not in r.stdout


def test_open_entry_under_a_different_heading_not_counted(tmp_path):
    reg = make(tmp_path)
    (reg / "INTENT.md").write_text("## Now\n\n## Next\n\n## Later\n\n## Notes\n\n"
                                   "- ABC-0001: A piece of work\n")
    refused(lint(str(reg)), "intent-absent")


@pytest.mark.parametrize("group", ["now", "nxt", "later"])
def test_entry_in_each_group_passes(tmp_path, group):
    reg = make(tmp_path)
    write_intent(reg, **{group: ["ABC-0001"]})
    clean(lint(str(reg)))


def test_standing_entry_must_not_be_in_intent(tmp_path):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0002", state=("# ABC-0002: Friction\n\n- **Goals:** g.\n"
                                      "- **Status:** standing, weekly.\n"), parts={})
    clean(lint(str(reg)))
    write_intent(reg, later=["ABC-0001", "ABC-0002"])
    refused(lint(str(reg)), "intent-standing")


def test_intent_line_naming_no_entry_refused(tmp_path):
    reg = make(tmp_path)
    write_intent(reg, later=["ABC-0001", "ABC-0077"])
    refused(lint(str(reg)), "intent-unknown")


@pytest.mark.parametrize("closed", ["done", "dropped"])
def test_intent_line_naming_a_closed_entry_refused(tmp_path, closed):
    reg = make(tmp_path, intent=False)
    add_entry(reg, "ABC-0001", closed, parts=[("done", ["- [x] ABC-0001.1.1 A."])])
    write_intent(reg, later=["ABC-0001"])
    refused(lint(str(reg)), "intent-unknown")


def test_a_closed_entry_not_in_intent_passes(tmp_path):
    reg = make(tmp_path, intent=False)
    add_entry(reg, "ABC-0001", "done", state=state_text("ABC-0001", "done") + PROOF_LINE,
              parts=[("done", ["- [x] ABC-0001.1.1 A."])])
    proof_file(reg, "ABC-0001")
    write_intent(reg)
    clean(lint(str(reg)))


# ---- the archive old/ ----------------------------------------------------------------------

def archive(reg, junk="not an entry at all\n"):
    old = reg / "old"
    (old / "closed").mkdir(parents=True)
    (old / "ABC-0101-open-thing.md").write_text(junk)
    (old / "closed" / "ABC-0102-closed-thing.md").write_text(junk)
    (old / "MAP.md").write_text("ABC-0101 -> ABC-0201\n")
    return old


def test_archived_entries_are_checked_for_neither_form(tmp_path):
    reg = make(tmp_path, entries=("ABC-0201",))
    archive(reg, junk="---\nid: ABC-0101\nstatus: bogus\n---\n- **Status:** nonsense\n")
    r = lint(str(reg))
    clean(r)
    assert "not-renamed" not in r.stdout


def test_new_entry_reusing_an_archived_id_refused(tmp_path):
    reg = make(tmp_path, entries=("ABC-0101",))
    archive(reg)
    refused(lint(str(reg)), "id-reused", "ABC-0101")
    reg2 = make(tmp_path / "z", entries=("ABC-0102",))
    archive(reg2)
    refused(lint(str(reg2)), "id-reused")


def test_ids_after_the_archived_ones_pass(tmp_path):
    reg = make(tmp_path, entries=("ABC-0103", "ABC-0201"))
    archive(reg)
    clean(lint(str(reg)))


def test_one_prefix_rule_covers_the_archive(tmp_path):
    reg = make(tmp_path, entries=("XYZ-0201",))
    archive(reg)
    refused(lint(str(reg)), "id-integrity")


def test_old_is_not_closed_and_not_the_legacy_archive(tmp_path):
    reg = make(tmp_path)
    archive(reg)
    r = lint(str(reg))
    clean(r)
    assert "not-renamed" not in r.stdout and "location" not in r.stdout


def test_old_form_entries_beside_old_not_read_from_it(tmp_path):
    # `old/closed/` holds a file with an id and a status: it is not the register's closed/.
    reg = make(tmp_path)
    archive(reg, junk="---\nid: ABC-0101\ntitle: t\nstatus: done\n---\n")
    clean(lint(str(reg)))


def test_initiative_folder_whose_entry_is_archived_accepted(tmp_path):
    reg = make(tmp_path)
    archive(reg)
    top = reg.parent.parent
    (top / "docs" / "initiatives" / "ABC-0101-the-old-work").mkdir(parents=True)
    clean(lint(str(reg)))
    (top / "docs" / "initiatives" / "ABC-0999-nobody").mkdir()
    refused(lint(str(reg)), "initiative-id", "docs/initiatives/ABC-0999-nobody")



# ---- state.md: at most 25 lines that are not blank -----------------------------------------

def long_state(eid, total, status="queued", extra=""):
    """A state.md of `total` lines that are not blank, blank lines between them uncounted."""
    base = state_text(eid, status) + extra
    have = len([l for l in base.splitlines() if l.strip()])
    pad = "".join("- **Note %d:** n.\n\n" % k for k in range(total - have))
    return base + "\n" + pad


def test_open_state_of_25_lines_passes(tmp_path):
    reg = make(tmp_path)
    (reg / "ABC-0001" / "state.md").write_text(long_state("ABC-0001", 25))
    clean(lint(str(reg)))


@pytest.mark.parametrize("status", ["queued", "active", "blocked", "held"])
def test_open_state_of_26_lines_refused(tmp_path, status):
    reg = make(tmp_path)
    add_entry(reg, "ABC-0001", status, state=long_state("ABC-0001", 26, status))
    r = lint(str(reg))
    refused(r, "state-long", "ABC-0001/state.md")
    assert "26" in r.stdout and "25" in r.stdout


def test_standing_state_of_26_lines_refused(tmp_path):
    reg = make(tmp_path, entries=(), intent=False)
    write_intent(reg)
    st = long_state("ABC-0002", 26, "standing, weekly.")
    add_entry(reg, "ABC-0002", state=st, parts={})
    refused(lint(str(reg)), "state-long", "ABC-0002/state.md")


def test_closed_state_over_25_lines_passes(tmp_path):
    reg = make(tmp_path, intent=False)
    write_intent(reg)
    st = long_state("ABC-0001", 30, "done", extra=PROOF_LINE)
    add_entry(reg, "ABC-0001", "done", state=st, parts=[("done", ["- [x] ABC-0001.1.1 A."])])
    proof_file(reg, "ABC-0001")
    clean(lint(str(reg)))


def draft_with_state(lines):
    body = draft_text([1])
    head = "- **Goals:** g.\n"
    have = 4  # the section's heading, Goals, Status and Done when
    pad = "".join("- **Note %d:** n.\n\n" % k for k in range(lines - have))
    return body.replace(head, head + pad, 1)


def test_draft_state_section_of_25_lines_passes(tmp_path):
    clean(lint("--draft", draft(tmp_path, draft_with_state(25))))


def test_draft_state_section_of_26_lines_refused(tmp_path):
    refused(lint("--draft", draft(tmp_path, draft_with_state(26))), "state-long", "ABC-0040")


# ---- a closed entry's proof ----------------------------------------------------------------

PROOF_LINE = "- **Proof:** [the checks](history/2026-12-18.md), each item of Done when.\n"


def proof_file(reg, eid, day="2026-12-18"):
    h = reg / eid / "history"
    h.mkdir(parents=True, exist_ok=True)
    (h / ("%s.md" % day)).write_text("# %s: %s\n\n- 10:00 done.\n" % (eid, day))


def closed_entry(tmp_path, status="done", proof=PROOF_LINE, history=True):
    reg = make(tmp_path, intent=False)
    write_intent(reg)
    add_entry(reg, "ABC-0001", status, state=state_text("ABC-0001", status) + (proof or ""),
              parts=[("done", ["- [x] ABC-0001.1.1 A."])])
    if history:
        proof_file(reg, "ABC-0001")
    return reg


@pytest.mark.parametrize("status", ["done", "dropped"])
def test_closed_entry_with_proof_passes(tmp_path, status):
    clean(lint(str(closed_entry(tmp_path, status))))


@pytest.mark.parametrize("line", [
    "**Proof:** [run](history/2026-12-18.md)\n",
    "- **Proof:** see [the day](./history/2026-12-18.md#checks) and [run 4](history/2026-12-18.md)\n"])
def test_proof_line_spellings_pass(tmp_path, line):
    clean(lint(str(closed_entry(tmp_path, proof=line))))


def test_done_entry_without_proof_refused(tmp_path):
    r = lint(str(closed_entry(tmp_path, "done", proof=None)))
    refused(r, "no-proof", "ABC-0001/state.md")
    assert "**Proof:**" in r.stdout and "history/" in r.stdout


def test_dropped_entry_owes_no_proof(tmp_path):
    clean(lint(str(closed_entry(tmp_path, "dropped", proof=None, history=False))))


@pytest.mark.parametrize("line", [
    "- **Proof:** the checks all passed.\n",
    "- **Proof:** [plan](plans/2026-12-18.md)\n",
    "- **Proof:** [up and out](history/../part-1.md)\n",
    "- **Proof:** [the folder](history/)\n",
    "- Proof: [run](history/2026-12-18.md)\n"])
def test_proof_line_with_no_link_into_history_refused(tmp_path, line):
    refused(lint(str(closed_entry(tmp_path, proof=line))), "no-proof", "ABC-0001/state.md")


def test_proof_link_naming_no_file_refused(tmp_path):
    r = lint(str(closed_entry(tmp_path, history=False)))
    refused(r, "no-proof", "ABC-0001/state.md")
    assert "history/2026-12-18.md" in r.stdout


def test_proof_in_a_fence_does_not_count(tmp_path):
    line = "```markdown\n" + PROOF_LINE + "```\n"
    refused(lint(str(closed_entry(tmp_path, proof=line))), "no-proof")


def test_open_entry_owes_no_proof(tmp_path):
    clean(lint(str(make(tmp_path))))


# ---- the archive's map ---------------------------------------------------------------------

def old_entry(eid, status):
    return "---\nid: %s\ntitle: t\nstatus: %s\n---\nbody\n" % (eid, status)


def mapped_archive(tmp_path, map_text, statuses=None):
    reg = make(tmp_path, entries=("ABC-0201",))
    old = reg / "old"
    (old / "closed").mkdir(parents=True)
    for eid, st in (statuses or {"ABC-0101": "active", "ABC-0103": "held"}).items():
        (old / ("%s-thing.md" % eid)).write_text(old_entry(eid, st))
    (old / "closed" / "ABC-0102-gone.md").write_text(old_entry("ABC-0102", "done"))
    if map_text is not None:
        (old / "MAP.md").write_text(map_text)
    return reg


def test_map_with_a_line_for_each_open_old_entry_passes(tmp_path):
    reg = mapped_archive(tmp_path, "| Old | New |\n|---|---|\n| ABC-0101 | ABC-0201 |\n"
                                   "ABC-0103 -> left out: not wanted\n")
    clean(lint(str(reg)))


def test_open_old_entry_with_no_map_line_refused(tmp_path):
    r = lint(str(mapped_archive(tmp_path, "ABC-0101 -> ABC-0201\n")))
    refused(r, "map-missing", "old/MAP.md")
    assert "ABC-0103" in r.stdout and "ABC-0101" not in r.stdout and "ABC-0102" not in r.stdout


def test_map_line_must_name_the_whole_id(tmp_path):
    r = lint(str(mapped_archive(tmp_path, "ABC-01011 and ABC-0103-x and XABC-0101\n"
                                         "ABC-0103 -> ABC-0201\n")))
    refused(r, "map-missing")
    assert "ABC-0101 " in r.stdout or "ABC-0101," in r.stdout or "ABC-0101." in r.stdout


def test_archive_with_open_entries_and_no_map_refused(tmp_path):
    r = lint(str(mapped_archive(tmp_path, None)))
    refused(r, "map-missing", "old/MAP.md")
    assert "ABC-0101" in r.stdout and "ABC-0103" in r.stdout


def test_status_is_read_from_the_old_entry_not_its_place(tmp_path):
    # An open status inside old/closed/ still owes a line; a closed one in old/ does not.
    reg = mapped_archive(tmp_path, "ABC-0102 -> ABC-0201\n",
                         {"ABC-0101": "done", "ABC-0103": "dropped"})
    clean(lint(str(reg)))
    (reg / "old" / "closed" / "ABC-0104-late.md").write_text(old_entry("ABC-0104", "standing"))
    refused(lint(str(reg)), "map-missing")


def test_an_old_entry_folder_is_read_for_its_status(tmp_path):
    reg = mapped_archive(tmp_path, "ABC-0101 ABC-0103\n")
    d = reg / "old" / "ABC-0105"
    d.mkdir()
    (d / "state.md").write_text(state_text("ABC-0105", "active"))
    refused(lint(str(reg)), "map-missing")


# ---- INTENT.md: its three groups and one line for each entry -------------------------------

@pytest.mark.parametrize("group", ["Now", "Next", "Later"])
def test_intent_without_a_group_heading_refused(tmp_path, group):
    reg = make(tmp_path)
    text = (reg / "INTENT.md").read_text()
    (reg / "INTENT.md").write_text(sub(text, "## %s\n" % group, ""))
    r = lint(str(reg))
    refused(r, "intent-missing", "INTENT.md")
    assert "## %s" % group in r.stdout


@pytest.mark.parametrize("where", [("now", "later"), ("later", "later")])
def test_entry_with_two_intent_lines_refused(tmp_path, where):
    reg = make(tmp_path)
    groups = {"now": [], "nxt": [], "later": []}
    for g in where:
        groups[g].append("ABC-0001")
    write_intent(reg, **groups)
    r = lint(str(reg))
    refused(r, "intent-twice", "INTENT.md")
    assert "ABC-0001" in r.stdout


# ---- a draft's order: a line under Now, Next or Later names an id ----------------------------

def order_draft(order_lines):
    return draft_text([1]).replace("### Now\n\n- ABC-0040: Tidy\n",
                                   "### Now\n\n- ABC-0040: Tidy\n" + order_lines, 1)


@pytest.mark.parametrize("line", [
    "\n### Next\n\n- Measuring the fleet. No id yet: it takes one at the move.\n",
    "\n**Later**\n\n* A thing with no id\n",
    "- ABC-40: a short id\n"])
def test_draft_order_line_with_no_id_refused(tmp_path, line):
    r = lint("--draft", draft(tmp_path, order_draft(line)))
    refused(r, "order-no-id")
    assert "## Order" in r.stdout


@pytest.mark.parametrize("line", [
    "\n### Next\n\nThe measures entry is first.\n\n### Later\n\nNone.\n",
    "  continued text of the line above, not a list line\n",
    "  - a note on the line above, indented under it\n",
    "\n### How the order was made\n\n- smaller before bigger.\n"])
def test_draft_order_prose_and_other_headings_pass(tmp_path, line):
    clean(lint("--draft", draft(tmp_path, order_draft(line))))


# ---- three faults put off to the move ------------------------------------------------------

@pytest.mark.parametrize("name", ["part-01.md", "part-0.md", "part-1a.md", "part-x.md"])
def test_misnamed_part_file_refused(tmp_path, name):
    reg = make(tmp_path)
    (reg / "ABC-0001" / name).write_text(part_text("ABC-0001", 1, "queued"))
    r = lint(str(reg))
    refused(r, "part-number", "ABC-0001/%s" % name)


def test_draft_part_of_another_entry_refused(tmp_path):
    text = draft_text([1, 2]).replace("### ABC-0040.2: Part", "### ABC-0041.2: Part")
    r = lint("--draft", draft(tmp_path, text))
    refused(r, "draft-heading", "ABC-0040")
    assert "ABC-0041.2" in r.stdout


def test_draft_repeated_part_refused(tmp_path):
    text = draft_text([1, 2]).replace("### ABC-0040.2: Part", "### ABC-0040.1: Part")
    r = lint("--draft", draft(tmp_path, text))
    refused(r, "draft-heading", "ABC-0040.1")


def test_draft_repeated_section_refused(tmp_path):
    text = draft_text([1]) + "\n## ABC-0040: Tidy again\n\n- **Goals:** g.\n- **Status:** queued\n"
    r = lint("--draft", draft(tmp_path, text))
    refused(r, "draft-heading", "ABC-0040")


def test_id_shaped_names_inside_old_entries_do_not_count_as_ids(tmp_path):
    reg = make(tmp_path, entries=("ABC-0201",))
    old = archive(reg)
    nested = old / "closed" / "ABC-0102-attachments"
    nested.mkdir()
    (nested / "XYZ-123.md").write_text("id: XYZ-0123\n")
    (nested / "UTF-8-notes.md").write_text("notes\n")
    (old / "SHA-256.md").write_text("a note, not an entry\n")
    clean(lint(str(reg)))



@pytest.mark.parametrize("name", ["XYZ-123.md", "XYZ-123.txt", "XYZ-0123", "XYZ-0123.d"])
def test_an_id_shaped_name_that_is_no_entry_does_not_count(tmp_path, name):
    # A file with no slug and no `id:` line, or a folder with no state.md, is not an entry.
    reg = make(tmp_path, entries=("ABC-0201",))
    old = archive(reg)
    if "." in name and not name.endswith(".d"):
        (old / name).write_text("a note\n")
    else:
        (old / name).mkdir()
    clean(lint(str(reg)))


def test_a_status_line_in_the_body_is_not_the_old_entrys_status(tmp_path):
    reg = mapped_archive(tmp_path, "ABC-0101 ABC-0103\n")
    (reg / "old" / "ABC-0106-x.md").write_text("---\nid: ABC-0106\ntitle: t\n---\nstatus: active\n")
    (reg / "old" / "ABC-0107-y.md").write_text("id: ABC-0107\nstatus: active\n")
    clean(lint(str(reg)))


def test_intent_lines_and_groups_in_a_fence_do_not_count(tmp_path):
    reg = make(tmp_path)
    (reg / "INTENT.md").write_text("## Now\n\n## Next\n\n```\n## Later\n\n- ABC-0001: x\n```\n")
    r = lint(str(reg))
    refused(r, "intent-missing")
    refused(r, "intent-absent")

def test_a_foreign_entry_at_the_archive_top_still_counts(tmp_path):
    reg = make(tmp_path, entries=("ABC-0201",))
    old = archive(reg)
    (old / "XYZ-0123-other.md").write_text("x\n")
    refused(lint(str(reg)), "id-integrity")


# ---- --citations on a moved register -------------------------------------------------------

def moved(tmp_path):
    reg = make(tmp_path, entries=("ABC-0201",))
    (reg / "ABC-0201" / "state.md").write_text(state_text("ABC-0201") + "From ABC-0101.\n")
    old = reg / "old"
    (old / "closed").mkdir(parents=True)
    (old / "ABC-0101-open-thing.md").write_text(old_entry("ABC-0101", "active") + "See ABC-0102.\n")
    (old / "closed" / "ABC-0102-closed.md").write_text(old_entry("ABC-0102", "done"))
    (old / "MAP.md").write_text("ABC-0101 -> ABC-0201\n")
    top = reg.parent.parent
    (top / "AGENTS.md").write_text("Work is ABC-0201, and was ABC-0101.\n")
    return reg


def test_citations_read_entry_folders_and_the_archive(tmp_path):
    r = lint(str(moved(tmp_path)), "--citations")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "3 entries (1 open, 2 closed)" in r.stderr or "3 entries" in r.stderr, r.stderr


def test_citations_on_a_moved_register_still_refuse_a_dangling_id(tmp_path):
    reg = moved(tmp_path)
    (reg / "ABC-0201" / "part-1.md").write_text(part_text("ABC-0201", 1, "queued") + "ABC-0999\n")
    r = lint(str(reg), "--citations")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "[citation-integrity]" in r.stdout and "ABC-0999" in r.stdout
    assert "ABC-0201/part-1.md" in r.stdout


def test_citations_refuse_a_folder_and_an_archive_entry_with_one_id(tmp_path):
    reg = moved(tmp_path)
    (reg / "old" / "ABC-0201-old-twin.md").write_text(old_entry("ABC-0201", "done"))
    r = lint(str(reg), "--citations")
    assert r.returncode == 1 and "[id-uniqueness]" in r.stdout, r.stdout

# ---- today's one-file form is unchanged ----------------------------------------------------

def test_register_without_entry_folders_has_no_new_form_findings(tmp_path):
    reg = tmp_path / "devel" / "proj" / "docs" / "register"
    reg.mkdir(parents=True)
    (reg / "ABC-0001-x.md").write_text(
        "---\nid: ABC-0001\ntitle: t\nstatus: active\nowner: o\nverified: 2026-12-01\n---\n"
        "## Body\n\n### Definition of done\n\nit works, `register show` prints it.\n\n"
        "## Next action\n\nDo it.\n")
    assert not (reg / "INTENT.md").exists()
    r = lint(str(reg), "--quiet")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "intent-" not in r.stdout and "active-limit" not in r.stdout and "part-" not in r.stdout

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
