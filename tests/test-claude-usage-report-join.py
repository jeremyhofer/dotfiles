#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-usage-report's join mode (--join).

Run: python3 tests/apply-suites.py run suite-claude-usage-report-join
 or: uv run --script tests/test-claude-usage-report-join.py [-k <pattern>]

What is held: every source is cut to [--from, --to): a request, commit, register History heading
and work-log record one second before --from or exactly at --to are outside; a window that crosses
local midnight prints one section per day, each with its own counts and its own weekly-limit
points; a commit on an unmerged side branch counts once, a merge commit not at all, and a commit
visible from two clones of one repository is counted once; a session whose cwd is below
<repo>/.claude/worktrees/<name> folds into <repo>; only `source: human` turns count as human turns;
a note's model-fit is classed by its first word, and a note the agent never wrote is "missing";
subjects, register titles and note text appear with --detail and never without it; a project that
is not a git repository, or whose git fails, shows "-" for commits with one note, not a crash; a
missing work log or history file costs one line; no transcript text reaches either output; and
flags that do not apply to --join are refused. `--json` carries the same figures as the text under the
schema key "claude-usage-report.join/1", and its detail lists only with --detail.

Everything runs against a scratch tree (CLAUDE_PROJECTS_DIR, CLAUDE_SESSIONS_DIR,
CLAUDE_USAGE_HISTORY, CLAUDE_WORKLOG_DIR, HOME) with TZ=UTC. The fixture repositories are unsigned
throwaways with fixed dates.
"""
import calendar
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_claude-usage-report"
NOW = 1792238400
SECRET = "SECRETPLANT-do-not-print"
FROM, TO = "2026-10-16 10:00:00", "2026-10-16 12:00:00"
NIGHT_FROM, NIGHT_TO = "2026-10-16 22:00:00", "2026-10-17 02:00:00"
RESET = "2026-10-16 08:00:00"
LONG_NOTE = "NOTETEXT-" + "x" * 300
LONG_FIT = "Right " + "y" * 100


def epoch(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M:%S"))


def line(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")


def rec(path, mid, ts, cwd, cr=0, cc=0, out=0, model="claude-test", **extra):
    r = {"type": "assistant", "timestamp": ts, "cwd": str(cwd),
         "message": {"id": mid, "model": model, "content": [{"type": "text", "text": SECRET}],
                     "usage": {"input_tokens": 1, "cache_read_input_tokens": cr,
                               "cache_creation_input_tokens": cc, "output_tokens": out}}}
    r.update(extra)
    line(path, r)


def git(repo, *args, when=None):
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", TZ="UTC",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when + "T" + "+0000"
    p = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "-C", str(repo), *args], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def commit(repo, subject, when):
    git(repo, "commit", "--allow-empty", "-m", subject, when=when.replace(" ", "T"))
    return git(repo, "rev-parse", "HEAD")


def worklog(tree, ts, kind, cwd, **kw):
    line(tree["wl"] / "worklog.jsonl", dict(ts=ts, kind=kind, cwd=str(cwd), session_id="s", **kw))


@pytest.fixture
def tree(tmp_path):
    a = tmp_path / "repo-a"
    a.mkdir()
    git(a, "init", "-q", "-b", "main")
    commit(a, "first-commit-subj", "2026-10-16 09:59:59")
    c2 = commit(a, "subject-in-window", "2026-10-16 10:15:00")
    git(a, "checkout", "-q", "-b", "side")
    commit(a, "side branch work", "2026-10-16 10:45:00")
    git(a, "checkout", "-q", "main")
    git(a, "merge", "--no-ff", "side", "-m", "merge commit subject", when="2026-10-16T11:00:00")
    git(a, "checkout", "-q", "-b", "side2")
    commit(a, "unmerged side", "2026-10-16 11:15:00")
    git(a, "checkout", "-q", "main")
    commit(a, "at-to-commit", "2026-10-16 12:00:00")
    commit(a, "late night commit", "2026-10-16 23:15:00")
    commit(a, "after midnight commit", "2026-10-17 00:45:00")
    commit(a, "at-night-to-commit", "2026-10-17 02:00:00")
    b = tmp_path / "repo-b"                                    # a clone: the same commits again
    subprocess.run(["git", "clone", "-q", str(a), str(b)], check=True, capture_output=True,
                   env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1"))
    (tmp_path / "plain").mkdir()                               # not a git repository
    (tmp_path / "broken" / ".git").mkdir(parents=True)         # a .git entry git cannot use
    reg = a / "docs" / "register"
    (reg / "closed").mkdir(parents=True)
    (reg / "ABC-0001.md").write_text(
        "---\nid: ABC-0001\ntitle: first\n---\n\n## History\n\n"
        "### 2026-10-16 (09:59) — before window\n\n"
        "### 2026-10-16 (10:20) — opened the thing\n\n"
        "### 2026-10-16 (12:00) — at to heading\n\n"
        "### 2026-10-16 (23:30) — night entry\n")
    (reg / "closed" / "ABC-0002.md").write_text(
        "# no frontmatter\n\n### 2026-10-16 (11:00)\n\n### 2026-10-17 (00:10) — next day\n")

    proj = tmp_path / "projects"
    wt = a / ".claude" / "worktrees" / "wt1" / "sub"           # a worktree session folds into repo-a
    wt.mkdir(parents=True)                                     # a real worktree holds its own .git entry
    (wt.parent / ".git").write_text("gitdir: elsewhere\n")
    main = proj / "-a" / "aaaaaaaa-1.jsonl"
    rec(main, "pre", "2026-10-16T09:59:59Z", wt, cr=9_000_000)
    rec(main, "m1", "2026-10-16T10:00:00Z", wt, cr=1_000_000, out=100_000)
    rec(main, "m1", "2026-10-16T10:00:01Z", wt, cr=1_000_000, out=100_000)
    rec(main, "m2", "2026-10-16T10:30:00Z", a, cr=2_000_000, out=200_000)
    rec(main, "late", "2026-10-16T12:00:00Z", a, cr=7_000_000)
    rec(main, "n1", "2026-10-16T22:30:00Z", a, cr=4_000_000, out=400_000)
    rec(main, "n2", "2026-10-17T00:30:00Z", a, cr=5_000_000, out=500_000)
    rec(main, "n3", "2026-10-17T02:00:00Z", a, cr=8_000_000)
    line(main, "not json {{{")
    sd = proj / "-a" / "aaaaaaaa-1" / "subagents"
    rec(sd / "agent-x.jsonl", "s1", "2026-10-16T10:10:00Z", a, cr=500_000)
    (sd / "agent-x.meta.json").write_text(json.dumps({"agentType": "t", "model": "claude-opus-test"}))
    rec(sd / "agent-y.jsonl", "s2", "2026-10-16T10:20:00Z", a, cr=500_000)
    (sd / "agent-y.meta.json").write_text(json.dumps({"agentType": "t", "model": "claude-haiku-test"}))
    rec(proj / "-b" / "bbbbbbbb-2.jsonl", "b1", "2026-10-16T10:40:00Z", b, cr=1_000_000)
    rec(proj / "-plain" / "pppppppp-3.jsonl", "p1", "2026-10-16T10:15:00Z", tmp_path / "plain", cr=1_000_000)
    for f in proj.rglob("*.jsonl"):
        os.utime(f, (NOW, NOW))

    hist = tmp_path / "history.jsonl"
    for t, p in (("2026-10-16 08:00:00", 10), ("2026-10-16 10:00:00", 20), ("2026-10-16 11:59:00", 30),
                 ("2026-10-16 23:00:00", 40), ("2026-10-17 01:00:00", 45)):
        line(hist, {"ts": epoch(t), "seven_day_pct": p, "five_hour_pct": 1})
    (tmp_path / "sessions").mkdir()
    t = {"tmp": tmp_path, "a": a, "b": b, "hist": hist, "wl": tmp_path / "worklog", "c2": c2[:7]}
    t["env"] = dict(os.environ, CLAUDE_PROJECTS_DIR=str(proj), CLAUDE_SESSIONS_DIR=str(tmp_path / "sessions"),
                    CLAUDE_USAGE_HISTORY=str(hist), CLAUDE_WORKLOG_DIR=str(t["wl"]),
                    CLAUDE_USAGE_NOW=str(NOW), TZ="UTC", HOME=str(tmp_path),
                    GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")

    w = lambda ts, kind, cwd=a, **kw: worklog(t, ts, kind, cwd, **kw)
    w("2026-10-16T09:59:59Z", "turn", source="human")                   # one second before
    w("2026-10-16T10:05:00Z", "turn", source="human", secret_extra=SECRET)
    w("2026-10-16T10:06:00Z", "turn", wt, source="human")
    for s in ("peer", "subagent", "task", "other"):
        w("2026-10-16T10:07:00Z", "turn", source=s)
    w("2026-10-16T12:00:00Z", "turn", source="human")                   # exactly --to
    w("2026-10-16T10:00:00Z", "start")
    w("2026-10-16T10:10:00Z", "dispatch", resolved_model="claude-opus-test", subagent_type="t")
    w("2026-10-16T10:11:00Z", "dispatch", resolved_model="claude-opus-test", subagent_type="t")
    w("2026-10-16T10:50:00Z", "note", agent_type="general-purpose", note=LONG_NOTE, model_fit=LONG_FIT,
      secret_extra=SECRET)
    w("2026-10-16T10:51:00Z", "note", agent_type="g", note="n2", model_fit="over: could be haiku")
    w("2026-10-16T10:52:00Z", "note", agent_type="g", note="n3", model_fit="UNDER")
    w("2026-10-16T10:53:00Z", "note", agent_type="g", note="n4", model_fit="dunno")
    w("2026-10-16T10:54:00Z", "note", agent_type="g", note=None, model_fit=None, missing=True)
    w("2026-10-16T09:59:59Z", "note", agent_type="g", note="OUTSIDE-NOTE-early", model_fit="right")
    w("2026-10-16T12:00:00Z", "note", agent_type="g", note="OUTSIDE-NOTE-late", model_fit="right")
    line(t["wl"] / "worklog.jsonl", "not json {{{")
    line(t["wl"] / "worklog.jsonl", {"ts": "garbage", "kind": "turn", "cwd": str(a), "source": "human"})
    w("2026-10-16T23:00:00Z", "turn", source="human")
    w("2026-10-17T00:20:00Z", "turn", source="human")
    return t


def join(tree, *args, frm=FROM, to=TO, env=None, rc=0):
    p = subprocess.run([sys.executable, str(TOOL), "--join", "--from", frm, "--to", to, *args],
                       env=env or tree["env"], capture_output=True, text=True)
    assert p.returncode == rc, p.stderr
    return p.stdout


def join_json(tree, *args, **kw):
    data = json.loads(join(tree, "--json", *args, **kw))
    assert data["schema"] == "claude-usage-report.join/1"
    return data


def day_rows(day):
    return {r["project"]: r for r in day["projects"]}


def section(out, head):
    """The lines of the section whose `== ` heading starts with head, up to the next heading."""
    lines = out.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("== " + head):
            j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("== ")), len(lines))
            return lines[i:j]
    raise AssertionError("no section %r in:\n%s" % (head, out))


def cells(lines, name):
    """The whitespace-split cells of the first table row of `lines` whose first cell is name."""
    for ln in lines:
        c = ln.split()
        if c and c[0] == name:
            return c
    raise AssertionError("no row %r in:\n%s" % (name, "\n".join(lines)))


# column order after the project cell
COLS = ["cr", "out", "proxy", "reqs", "subs", "human", "disp", "notes", "commits", "register"]


def row(lines, name):
    return dict(zip(COLS, cells(lines, name)[1:]))


def test_window_bounds_for_every_source(tree):
    out = join(tree)
    day = section(out, "2026-10-16")
    a = row(day, "~/repo-a")
    # cache read: m1 once (streamed) 1.0 + m2 2.0 + sub 0.5 + 0.5; pre and late are outside
    assert a["cr"] == "4.0" and a["out"] == "0.3" and a["reqs"] == "2"
    assert a["subs"] == "1/0/1"                              # an opus and a haiku subagent
    assert a["human"] == "2" and a["disp"] == "2"            # 09:59:59 and 12:00:00 are outside
    assert a["notes"] == "1/1/1/1/1"                         # the two outside notes are not counted
    assert a["commits"] == "3"                               # 09:59:59 and 12:00:00 are outside
    assert a["register"] == "2"                              # 09:59 and 12:00 are outside


def test_header_window_hours_and_requests(tree):
    out = join(tree)
    assert "2026-10-16 10:00:00 to 2026-10-16 12:00:00 (2.00 h)" in out
    assert "requests in window: 6" in out


def test_day_total_row_and_proxy_order(tree):
    day = section(join(tree), "2026-10-16")
    names = [ln.split()[0] for ln in day if ln.split() and ln.split()[0].startswith("~/")]
    assert names[0] == "~/repo-a" and set(names) == {"~/repo-a", "~/repo-b", "~/plain"}
    # proxy: repo-a 4.0M*0.05 + 0.3M*5 = 1.7M; repo-b and plain 0.05M each; total 1.8M
    assert row(day, "~/repo-a")["proxy"] == "94.4"
    assert row(day, "~/plain")["proxy"] == "2.8"
    t = row(day, "TOTAL")
    assert (t["cr"], t["out"], t["reqs"], t["subs"], t["human"], t["disp"], t["notes"],
            t["commits"], t["register"]) == ("6.0", "0.3", "4", "1/0/1", "2", "2", "1/1/1/1/1", "3", "2")
    assert t["proxy"] == "100.0"


def test_window_total_table_matches_a_single_day(tree):
    out = join(tree)
    assert row(section(out, "Window total"), "TOTAL") == row(section(out, "2026-10-16"), "TOTAL")


def test_midnight_crossing_gives_two_day_sections(tree):
    out = join(tree, "--weekly-reset", RESET, frm=NIGHT_FROM, to=NIGHT_TO)
    d1, d2 = section(out, "2026-10-16"), section(out, "2026-10-17")
    assert "partial" in d1[0] and "partial" in d2[0]
    a1, a2 = row(d1, "~/repo-a"), row(d2, "~/repo-a")
    assert (a1["cr"], a1["reqs"], a1["human"], a1["commits"], a1["register"]) == ("4.0", "1", "1", "1", "1")
    assert (a2["cr"], a2["reqs"], a2["human"], a2["commits"], a2["register"]) == ("5.0", "1", "1", "1", "1")
    # the running maximum since the weekly reset: 30 at 22:00, 40 at midnight, 45 at 02:00
    assert re.search(r"30 at start, 40 at end -> 10 points", " ".join(d1))
    assert re.search(r"40 at start, 45 at end -> 5 points", " ".join(d2))
    tot = row(section(out, "Window total"), "TOTAL")
    assert (tot["cr"], tot["reqs"], tot["human"], tot["commits"], tot["register"]) == ("9.0", "2", "2", "2", "2")


def test_weekly_curve_defaults_to_from(tree):
    day = section(join(tree), "2026-10-16")
    assert re.search(r"0 at start, 30 at end -> 30 points", " ".join(day))
    day = section(join(tree, "--weekly-reset", RESET), "2026-10-16")
    assert re.search(r"20 at start, 30 at end -> 10 points", " ".join(day))


def test_full_day_is_not_labeled_partial(tree):
    out = join(tree, frm="2026-10-16 00:00:00", to="2026-10-17 00:00:00")
    assert "partial" not in section(out, "2026-10-16")[0]
    with pytest.raises(AssertionError):
        section(out, "2026-10-17")


def test_side_branch_counts_once_and_merge_not_at_all(tree):
    day = section(join(tree, "--detail"), "2026-10-16")
    text = "\n".join(day)
    assert text.count("side branch work") == 1 and text.count("unmerged side") == 1
    assert "merge commit subject" not in text
    assert row(day, "~/repo-a")["commits"] == "3"            # c2, side branch work, unmerged side


def test_a_clone_does_not_count_the_same_commits_twice(tree):
    day = section(join(tree), "2026-10-16")
    assert row(day, "~/repo-b")["commits"] == "0"
    assert row(day, "TOTAL")["commits"] == "3"


def test_worktree_session_folds_into_the_repository(tree):
    out = join(tree)
    assert "worktrees" not in out
    # m1 came from a cwd below .claude/worktrees; it is in repo-a's two main requests
    assert row(section(out, "2026-10-16"), "~/repo-a")["reqs"] == "2"


def test_only_human_turns_count(tree):
    # in the window: human 10:05, human 10:06 (worktree cwd); peer, subagent, task and other do not
    assert row(section(join(tree), "2026-10-16"), "~/repo-a")["human"] == "2"


def test_model_fit_classes_and_missing(tree):
    assert row(section(join(tree), "2026-10-16"), "~/repo-a")["notes"] == "1/1/1/1/1"


def test_detail_shows_subjects_titles_and_notes(tree):
    out = join(tree, "--detail")
    assert re.search(r"commit 10:15 %s subject-in-window" % tree["c2"], out)
    assert re.search(r"register 10:20 ABC-0001 opened the thing", out)
    assert re.search(r"register 11:00 ABC-0002\s*$", out, re.M)       # id from the file name, no title
    assert re.search(r"note 10:50 general-purpose: %s " % re.escape("NOTETEXT-" + "x" * 191), out)
    assert "NOTETEXT-" + "x" * 192 not in out                           # the note is cut at 200
    assert "Right " + "y" * 74 in out and "Right " + "y" * 75 not in out  # model-fit cut at 80
    for outside in ("first-commit-subj", "at-to-commit", "before window", "at to heading",
                    "OUTSIDE-NOTE-early", "OUTSIDE-NOTE-late", "late night commit"):
        assert outside not in out


def test_history_heading_shapes(tree):
    """Registers write a heading's time in several shapes, and many headings have none."""
    (tree["a"] / "docs" / "register" / "ABC-0003.md").write_text(
        "---\nid: ABC-0003\n---\n\n## History\n\n"
        "### 2026-10-16 — 10:30, dash shape\n\n"
        "### 2026-10-16 — 10:40 to 10:50, range shape\n\n"
        "### 2026-10-16, 10:55 — comma shape\n\n"
        "### 2026-10-16 11:05 — bare shape\n\n"
        "### 2026-10-16 (11:10 EDT) — zone shape\n\n"
        "### 2026-10-16 — 09:30, before window\n\n"
        "### 2026-10-16 — 12:30, after window\n\n"
        "### 2026-10-16 — untimed in-day\n\n"
        "### 2026-10-16 (evening) — paren word\n\n"
        "### 2026-10-15 — untimed other day\n\n"
        "### 2026-10-16-ish not a date\n\n"
        "#### 2026-10-16 (10:30) — level four\n")
    a = row(section(join(tree), "2026-10-16"), "~/repo-a")
    assert a["register"] == "9"                  # the fixture's 2, five timed shapes, two untimed
    out = join(tree, "--detail")
    for want in ("10:30 ABC-0003 dash shape", "10:40 ABC-0003 range shape",
                 "10:55 ABC-0003 comma shape", "11:05 ABC-0003 bare shape",
                 "11:10 ABC-0003 zone shape", "--:-- ABC-0003 untimed in-day",
                 "--:-- ABC-0003 paren word"):
        assert "register " + want in out, want
    for outside in ("before window", "after window", "untimed other day", "not a date", "level four"):
        assert outside not in out


def test_history_paragraph_entries(tree):
    """A register may write each History entry as a paragraph that opens with its date."""
    (tree["a"] / "docs" / "register" / "ABC-0004.md").write_text(
        "---\nid: ABC-0004\n---\n\n## Body\n\n"
        "2026-10-16 10:31 — body paragraph, not history\n\n"
        "## History\n\n"
        "2026-10-16 10:32 — para timed\nwrapped line\n"
        "2026-10-16 10:33 — wrapped date line, not an entry\n\n"
        "2026-10-16 — para untimed\n\n"
        "2026-10-16, 10:34 — para comma\n\n"
        "2026-10-16 12:30 — para after window\n\n"
        "## Resolution\n\n"
        "2026-10-16 10:35 — resolution paragraph, not history\n")
    a = row(section(join(tree), "2026-10-16"), "~/repo-a")
    assert a["register"] == "5"                  # the fixture's 2 and three paragraph entries
    out = join(tree, "--detail")
    for want in ("10:32 ABC-0004 para timed", "--:-- ABC-0004 para untimed", "10:34 ABC-0004 para comma"):
        assert "register " + want in out, want
    for outside in ("not history", "not an entry", "para after window"):
        assert outside not in out


def test_history_list_item_entries(tree):
    """A register may write each History entry as a list item opening with its date in bold; one
    counts only in a History with no dated heading."""
    reg = tree["a"] / "docs" / "register"
    (reg / "ABC-0005.md").write_text(
        "---\nid: ABC-0005\n---\n\n## Body\n\n- **2026-10-16 (10:31):** body item, not history\n\n"
        "## History\n\n"
        "- **2026-10-16 (10:32):** item timed\n"
        "- **2026-10-16**, item untimed\n"
        "- 2026-10-16 10:33 — not bold, not an entry\n"
        "- **2026-10-16 (12:30):** item after window\n")
    (reg / "ABC-0006.md").write_text(
        "---\nid: ABC-0006\n---\n\n## History\n\n### 2026-10-01 — lessons\n\n"
        "- **2026-10-16**, a lesson under a heading, not an entry\n")
    a = row(section(join(tree), "2026-10-16"), "~/repo-a")
    assert a["register"] == "4"                  # the fixture's 2 and two list entries
    out = join(tree, "--detail")
    for want in ("10:32 ABC-0005 item timed", "--:-- ABC-0005 item untimed"):
        assert "register " + want in out, want
    for outside in ("not history", "not an entry", "item after window"):
        assert outside not in out


def test_without_detail_no_subject_title_or_note_text(tree):
    out = join(tree)
    for text in ("subject-in-window", "side branch work", "unmerged side", "opened the thing",
                 "NOTETEXT", "could be haiku", "ABC-0001", "Right "):
        assert text not in out
    assert "commit 10:15" not in out and "register 10:20" not in out


def test_non_git_project_shows_dash_and_one_note(tree):
    out = join(tree)
    assert row(section(out, "2026-10-16"), "~/plain")["commits"] == "-"
    assert out.count("~/plain is not a git repository") == 1
    assert "Traceback" not in out


def test_git_failure_shows_dash_and_a_note(tree):
    rec(tree["tmp"] / "projects" / "-broken" / "cccccccc-4.jsonl", "k1", "2026-10-16T10:25:00Z",
        tree["tmp"] / "broken", cr=1_000_000)
    out = join(tree)
    assert row(section(out, "2026-10-16"), "~/broken")["commits"] == "-"
    assert re.search(r"git log failed for ~/broken", out)
    assert "Traceback" not in out


def test_missing_work_log_and_history_cost_one_line_each(tree):
    env = dict(tree["env"], CLAUDE_WORKLOG_DIR=str(tree["tmp"] / "none"),
               CLAUDE_USAGE_HISTORY=str(tree["hist"]) + ".absent")
    out = join(tree, env=env)
    assert out.count("no work log file found") == 1
    assert out.count("no usage history file found") == 1
    assert "Traceback" not in out and "at start" not in out
    a = row(section(out, "2026-10-16"), "~/repo-a")
    assert a["human"] == "0" and a["cr"] == "4.0" and a["commits"] == "3"


def test_nothing_from_the_transcripts_is_printed(tree):
    assert SECRET not in join(tree)
    assert SECRET not in join(tree, "--detail")


def test_json_window_and_header(tree):
    d = join_json(tree, "--weekly-reset", RESET)
    w = d["window"]
    assert (w["from_epoch"], w["to_epoch"], w["weekly_reset_epoch"]) == (
        epoch(FROM), epoch(TO), epoch(RESET))
    assert (w["from_utc"], w["to_utc"], w["hours"]) == ("2026-10-16T10:00:00Z", "2026-10-16T12:00:00Z", 2.0)
    assert d["requests_in_window"] == 6 and d["detail"] is False
    assert d["work_log"]["available"] is True and d["history"]["available"] is True
    assert join_json(tree)["window"]["weekly_reset_epoch"] == epoch(FROM)
    assert "starts_after_epoch" not in w


def test_json_day_rows_match_the_text(tree):
    d = join_json(tree)
    assert [x["day"] for x in d["days"]] == ["2026-10-16"]
    day = d["days"][0]
    a = day_rows(day)["~/repo-a"]
    assert (a["cache_read"], a["output"], a["requests"]) == (4_000_000, 300_000, 2)
    assert a["subagents"] == {"opus": 1, "sonnet": 0, "haiku": 1}
    assert (a["human_turns"], a["dispatches"], a["commits"], a["register_entries"]) == (2, 2, 3, 2)
    assert a["notes"] == {"right": 1, "over": 1, "under": 1, "other": 1, "missing": 1}
    assert a["proxy_share_pct"] == pytest.approx(94.4, abs=0.05)
    assert [r["project"] for r in day["projects"]][0] == "~/repo-a"
    assert day_rows(day)["~/plain"]["commits"] is None
    assert day_rows(day)["~/repo-b"]["commits"] == 0
    t = day["total"]
    assert t["project"] == "TOTAL" and (t["cache_read"], t["requests"], t["commits"]) == (6_000_000, 4, 3)
    assert t["proxy_share_pct"] == 100.0
    assert day["window_partial"] is True
    # the text and the JSON are one set of figures
    text = row(section(join(tree), "2026-10-16"), "~/repo-a")
    assert text["cr"] == "%.1f" % (a["cache_read"] / 1e6) and text["reqs"] == str(a["requests"])
    assert text["commits"] == str(a["commits"]) and text["subs"] == "1/0/1"
    tot = join_json(tree)["window_total"]
    assert tot["total"] == day["total"] and day_rows(tot) == day_rows(day)


def test_proxy_prices_cache_writes_by_the_measured_ttl(tree):
    """A main write with a 5m breakdown is priced 1.25; the same write without one falls back to 2."""
    def plain_proxy():
        return day_rows(join_json(tree)["days"][0])["~/plain"]["proxy"]
    base = plain_proxy()
    f = tree["tmp"] / "projects" / "-plain" / "pppppppp-3.jsonl"
    rec(f, "w1", "2026-10-16T10:16:00Z", tree["tmp"] / "plain", cc=1_000_000)
    assert plain_proxy() == pytest.approx(base + 2_000_000)
    line(f, {"type": "assistant", "timestamp": "2026-10-16T10:17:00Z", "cwd": str(tree["tmp"] / "plain"),
             "message": {"id": "w2", "model": "claude-test", "usage": {
                 "input_tokens": 0, "cache_creation_input_tokens": 1_000_000,
                 "cache_creation": {"ephemeral_5m_input_tokens": 1_000_000,
                                    "ephemeral_1h_input_tokens": 0}}}})
    assert plain_proxy() == pytest.approx(base + 2_000_000 + 1_250_000)


def test_json_weekly_limit_and_midnight_days(tree):
    d = join_json(tree, "--weekly-reset", RESET, frm=NIGHT_FROM, to=NIGHT_TO)
    d1, d2 = d["days"]
    assert (d1["day"], d2["day"]) == ("2026-10-16", "2026-10-17") and d1["window_partial"] and d2["window_partial"]
    assert (d1["from_epoch"], d1["to_epoch"]) == (epoch(NIGHT_FROM), epoch("2026-10-17 00:00:00"))
    l1, l2 = d1["weekly_limit"], d2["weekly_limit"]
    assert (l1["pct_at_start"], l1["pct_at_end"], l1["points_gained"]) == (30, 40, 10)
    assert (l2["pct_at_start"], l2["pct_at_end"], l2["points_gained"]) == (40, 45, 5)
    assert l1["since_epoch"] == epoch(RESET)
    a1, a2 = day_rows(d1)["~/repo-a"], day_rows(d2)["~/repo-a"]
    assert (a1["cache_read"], a2["cache_read"]) == (4_000_000, 5_000_000)
    assert d["window_total"]["total"]["cache_read"] == 9_000_000
    assert d["window_total"]["weekly_limit"]["points_gained"] == 15
    full = join_json(tree, frm="2026-10-16 00:00:00", to="2026-10-17 00:00:00")
    assert full["days"][0]["window_partial"] is False


def test_json_detail_lists_only_with_detail(tree):
    plain = join_json(tree)
    assert all("events" not in r for r in plain["days"][0]["projects"])
    d = join_json(tree, "--detail")
    assert d["detail"] is True
    ev = day_rows(d["days"][0])["~/repo-a"]["events"]
    commit = next(e for e in ev if e["kind"] == "commit" and e["subject"] == "subject-in-window")
    assert commit["hash"].startswith(tree["c2"]) and len(commit["hash"]) == 40
    assert commit["time_utc"] == "2026-10-16T10:15:00Z" and commit["epoch"] == epoch("2026-10-16 10:15:00")
    reg = next(e for e in ev if e["kind"] == "register" and e["title"] == "opened the thing")
    assert (reg["id"], reg["timed"], reg["time_utc"]) == ("ABC-0001", True, "2026-10-16T10:20:00Z")
    note = next(e for e in ev if e["kind"] == "note" and e["text"].startswith("NOTETEXT-"))
    assert note["text"] == "NOTETEXT-" + "x" * 191 and note["agent_type"] == "general-purpose"
    assert note["model_fit"] == "Right " + "y" * 74 and note["missing"] is False
    assert any(e["kind"] == "note" and e["missing"] for e in ev)
    assert [e["epoch"] for e in ev] == sorted(e["epoch"] for e in ev)
    assert len([e for e in ev if e["kind"] == "commit"]) == 3
    assert len([e for e in ev if e["kind"] == "register"]) == 2
    assert len([e for e in ev if e["kind"] == "note"]) == 5
    assert "side branch work" in json.dumps(d) and "side branch work" not in json.dumps(plain)
    assert "NOTETEXT" not in json.dumps(plain) and "opened the thing" not in json.dumps(plain)
    for outside in ("first-commit-subj", "OUTSIDE-NOTE-early", "merge commit subject"):
        assert outside not in json.dumps(d)


def test_json_problems_and_missing_sources(tree):
    d = join_json(tree)
    assert {"project": "~/plain", "kind": "not_a_git_repository"} in [
        {k: p[k] for k in ("project", "kind")} for p in d["problems"]]
    env = dict(tree["env"], CLAUDE_WORKLOG_DIR=str(tree["tmp"] / "none"),
               CLAUDE_USAGE_HISTORY=str(tree["hist"]) + ".absent")
    d = join_json(tree, env=env)
    assert d["work_log"]["available"] is False and d["history"]["available"] is False
    assert d["days"][0]["weekly_limit"] is None and d["window_total"]["weekly_limit"] is None
    assert day_rows(d["days"][0])["~/repo-a"]["human_turns"] == 0


def test_json_nothing_from_the_transcripts(tree):
    assert SECRET not in join(tree, "--json")
    assert SECRET not in join(tree, "--json", "--detail")


@pytest.mark.parametrize("args", [
    ["--join"], ["--join", "--from", FROM], ["--from", FROM, "--to", TO, "--detail"],
    ["--join", "--from", TO, "--to", FROM], ["--join", "--from", "yesterday", "--to", TO],
    *[["--join", "--from", FROM, "--to", TO, *x] for x in
      (["--days", "3"], ["--since", "2026-10-01"], ["--until", "2026-10-16"],
       ["--sessions"], ["--read"], ["--starts-after", FROM], ["--seat", "x"])]])
def test_incompatible_flags_are_refused(tree, args):
    p = subprocess.run([sys.executable, str(TOOL), *args], env=tree["env"], capture_output=True, text=True)
    assert p.returncode == 2 and "Traceback" not in p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))


def test_snapshot_and_stash_refs_are_not_commits(tree):
    """A commit reachable only from refs/git-snapshot/ or refs/stash is a capture of uncommitted
    work, not a commit; the count leaves it out and every other ref still counts."""
    a = tree["a"]
    base = git(a, "rev-parse", "main")
    for ref, subj, when in (("refs/git-snapshot/main/1", "index on main: snapshot capture", "2026-10-16T10:30:00"),
                            ("refs/stash", "WIP on main: stash capture", "2026-10-16T10:31:00")):
        tc = git(a, "commit-tree", "-p", base, "-m", subj, base + "^{tree}", when=when)
        git(a, "update-ref", ref, tc)
    day = section(join(tree, "--detail"), "2026-10-16")
    text = "\n".join(day)
    assert "snapshot capture" not in text and "stash capture" not in text
    assert row(day, "~/repo-a")["commits"] == "3"
