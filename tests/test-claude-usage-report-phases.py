#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-usage-report's phases of a sitting (--phases).

Run: python3 tests/apply-suites.py run suite-claude-usage-report-phases
 or: uv run --script tests/test-claude-usage-report-phases.py [-k <pattern>]

What is held: a sitting (one main transcript) splits into start, resume, work and park at the first
request that does more than orient and at the start of the seat's own park; subagents are outside
the four phases; a message split over records counts once; a sitting belongs whole to the window of
its first request; the sittings left out are listed with why; seats come from
`fleet-decl --canonicals` when it runs; and no transcript text reaches the output, on success or on
error.

Everything runs against a scratch tree (CLAUDE_PROJECTS_DIR, CLAUDE_SESSIONS_DIR), with the clock
fixed by CLAUDE_USAGE_NOW, the pid namespace by CLAUDE_USAGE_PID_NS and PATH holding only the fake
`fleet-decl` a test writes.
"""
import itertools
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_claude-usage-report"
NOW = 1792238400  # 2026-10-17T12:00:00Z
NS = "pid:[4242]"
SECRET = "SECRETPLANT do not print"
DAY = 86400


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def line(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")


_IDS = itertools.count()


def use(name, **inp):
    return {"type": "tool_use", "id": "t%d" % next(_IDS), "name": name, "input": inp}


def bash(cmd):
    return use("Bash", command=cmd, description=SECRET)


def skill(name="parking-and-handoff"):
    return use("Skill", skill=name)


ORIENT = bash("git status && cat docs/register/x.md")
WORK = use("Edit", file_path="/w/proj/src/a.py", old_string=SECRET, new_string=SECRET)


def stage(seat="seat-a"):
    return bash("fleet-canonicals stage %s /h/%s.md" % (seat, SECRET))


class Tree:
    def __init__(self, tmp):
        self.proj = tmp / "projects" / "-w-proj"
        self.proj.mkdir(parents=True)
        self.sessions = tmp / "sessions"
        self.sessions.mkdir()
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, CLAUDE_PROJECTS_DIR=str(tmp / "projects"),
                        CLAUDE_SESSIONS_DIR=str(self.sessions), CLAUDE_USAGE_NOW=str(NOW),
                        CLAUDE_USAGE_PID_NS=NS, TZ="UTC", HOME=str(tmp / "home"), PATH=str(self.bin))

    def sitting(self, sid, requests, seat="seat-a", start=NOW - DAY, output=10, compact=False):
        """One main transcript: a request per (context in thousands, [tool calls]), a minute apart."""
        f = self.proj / ("%s.jsonl" % sid)
        if seat:
            line(f, {"type": "custom-title", "customTitle": seat})
        line(f, {"type": "user", "message": {"content": SECRET}})
        for i, (k, calls) in enumerate(requests):
            self.request(f, "%s-%d" % (sid, i), start + i * 60, k, calls, output)
        if compact:
            line(f, {"type": "system", "subtype": "compact_boundary", "content": SECRET})
        os.utime(f, (NOW, NOW))
        return f

    def request(self, f, mid, t, k, calls, output=10, **extra):
        line(f, dict({"type": "assistant", "timestamp": iso(t), "cwd": "/w/" + SECRET, "message": {
            "id": mid, "model": "claude-test", "content": [{"type": "text", "text": SECRET}] + calls,
            "usage": {"input_tokens": 0, "cache_read_input_tokens": k * 1000,
                      "cache_creation_input_tokens": 0, "output_tokens": output}}}, **extra))

    def live(self, sid, ns=NS):
        d = {"pid": os.getpid(), "sessionId": sid, "pidDomain": "linux:boot:" + ns}
        (self.sessions / ("%s.json" % sid)).write_text(json.dumps(d))

    def canonicals(self, *names, rc=0):
        p = self.bin / "fleet-decl"
        body = "".join("echo '%s'\n" % n for n in names)
        p.write_text('#!/bin/sh\n[ "$1" = --canonicals ] || exit 9\n%sexit %d\n' % (body, rc))
        p.chmod(0o755)

    def run(self, *args):
        return subprocess.run([sys.executable, str(TOOL), "--phases", *args], env=self.env,
                              capture_output=True, text=True)

    def data(self, *args):
        p = self.run("--json", *args)
        assert p.returncode == 0, p.stderr
        assert "SECRET" not in p.stdout + p.stderr
        return json.loads(p.stdout)


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def whole():
    """start 30k, resume 20k (to request 3), work 70k (to request 5), park 10k."""
    return [(30, [use("Read", file_path="/w/handoffs/x.md")]), (40, [ORIENT]), (50, [WORK]),
            (90, [bash("pytest")]), (120, [stage()]), (130, [])]


def phases(row):
    m = row["median_tokens"]
    return (m["start"], m["resume"], m["work"], m["park"])


def reasons(d):
    return {x["session"]: x["reason"] for x in d["left_out"]}


def test_a_whole_sitting(tree):
    tree.sitting("aaaaaaaa-1", whole(), output=100)
    d = tree.data()
    assert d["schema"] == "claude-usage-report.phases/1"
    assert (d["window"]["from_epoch"], d["window"]["to_epoch"]) == (NOW - 7 * DAY, NOW)
    assert d["against"] is None and d["difference"] is None and d["left_out"] == []
    for row in (d["total"], d["seats"][0]):
        assert row["sittings"] == 1 and row["no_park"] == 0
        assert phases(row) == (30000, 20000, 70000, 10000)
        assert row["share_pct"] == pytest.approx({"start": 3000 / 130, "resume": 2000 / 130,
                                                  "work": 7000 / 130, "park": 1000 / 130})
        assert row["median_minutes"] == 5 and row["median_output"] == 600
        assert row["subagent_input_share_pct"] == 0 and row["subagent_output_share_pct"] == 0
    assert d["seats"][0]["seat"] == "seat-a"


def test_medians_and_summed_shares_over_sittings(tree):
    tree.sitting("aaaaaaaa-1", whole())
    tree.sitting("bbbbbbbb-2", [(10, []), (10, [WORK]), (20, [])])
    t = tree.data()["total"]
    assert (t["sittings"], t["no_park"]) == (2, 1)
    assert phases(t) == (20000, 10000, 40000, 10000)      # park's median is over the parked one
    assert t["share_pct"] == pytest.approx({"start": 4000 / 150, "resume": 2000 / 150,
                                            "work": 8000 / 150, "park": 1000 / 150})


def test_no_park_leaves_everything_after_resume_as_work(tree):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [WORK]), (50, [skill()]), (80, [])])
    t = tree.data()["total"]
    assert t["no_park"] == 1
    assert phases(t) == (10000, 10000, 60000, None)
    assert t["share_pct"]["park"] == 0


def test_still_running_is_left_out_until_it_parks(tree):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [WORK]), (30, [])])
    tree.sitting("bbbbbbbb-2", whole())
    tree.sitting("cccccccc-3", [(10, []), (20, [WORK])], start=NOW - 600)
    tree.sitting("dddddddd-4", [(10, []), (20, [WORK])])
    tree.live("aaaaaaaa-1")
    tree.live("bbbbbbbb-2")
    tree.live("cccccccc-3", ns="pid:[9]")     # unseen, last request 9 minutes old
    tree.live("dddddddd-4", ns="pid:[9]")     # unseen, a day old
    d = tree.data()
    assert reasons(d) == {"aaaaaaaa": "running", "cccccccc": "running"}
    assert d["total"]["sittings"] == 2


def test_the_other_reasons_to_leave_a_sitting_out(tree):
    tree.sitting("aaaaaaaa-1", [(10, [WORK])])
    tree.sitting("bbbbbbbb-2", [(10, []), (20, [ORIENT]), (30, [skill()])])
    tree.sitting("cccccccc-3", [(10, []), (90, [WORK]), (95, [])], compact=True)
    tree.sitting("dddddddd-4", [(10, []), (90, [WORK]), (40, [])])      # context fell
    d = tree.data()
    assert reasons(d) == {"aaaaaaaa": "one request", "bbbbbbbb": "no work found",
                          "cccccccc": "compacted", "dddddddd": "compacted"}
    assert d["total"]["sittings"] == 0 and d["total"]["median_minutes"] is None and d["seats"] == []
    x = d["left_out"][0]
    assert x["seat"] == "seat-a" and x["start_epoch"] == NOW - DAY
    out = tree.run().stdout
    assert "Left out: 4" in out and "cccccccc" in out and "no work found" in out


def test_subagents_are_in_none_of_the_four_phases(tree):
    tree.sitting("aaaaaaaa-1", whole(), output=100)
    sub = tree.proj / "aaaaaaaa-1" / "subagents" / "agent-x.jsonl"
    tree.request(sub, "s1", NOW - DAY + 90, 340, [WORK], output=200, isSidechain=True)
    tree.request(sub, "s2", NOW - DAY + 95, 0, [stage()], output=0, isSidechain=True)
    t = tree.data()["total"]
    assert phases(t) == (30000, 20000, 70000, 10000)
    assert t["subagent_input_share_pct"] == pytest.approx(100 * 340 / (460 + 340))
    assert t["subagent_output_share_pct"] == pytest.approx(100 * 200 / 800)


def test_the_last_parking_load_before_the_own_stage_starts_an_early_park(tree):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [WORK]), (40, [skill()]), (60, [skill()]),
                                (90, [WORK]), (100, [stage()]), (140, [])])
    assert phases(tree.data()["total"]) == (10000, 10000, 40000, 80000)


@pytest.mark.parametrize("call", [
    use("Write", file_path="/tmp/s/2026-10-16-1200-seat-a-park.md", content=SECRET),
    use("Edit", file_path="/tmp/park.md", new_string=SECRET),
    bash("cat > /tmp/s/seat-a-park.md <<'E'\nx\nE"),
    bash("fleet-canonicals handoff seat-a --set /h/x.md"),
    bash("git add h && git commit -m p handoffs/2026-10-16-1200-seat-a-park.md"),
    bash("git commit -m p -- handoffs/seat-a.md"),
    use("Write", file_path="/h/handoffs/seat-a.md", content=SECRET),
])
def test_each_way_a_park_starts_without_a_load(tree, call):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [WORK]), (50, [call]), (60, [])])
    assert phases(tree.data()["total"]) == (10000, 10000, 30000, 10000)


@pytest.mark.parametrize("call", [
    stage("seat-z"),
    bash("fleet-canonicals handoff seat-z --set /h/x.md"),
    bash("git commit -m p handoffs/2026-10-16-1200-seat-z-park.md"),
    use("Write", file_path="/tmp/2026-10-16-1200-seat-z-park.md", content="x"),
    bash("cat > /tmp/2026-10-16-1200-seat-z-park.md"),
])
def test_another_seats_park_is_not_this_ones(tree, call):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [WORK]), (50, [call]), (60, [])])
    assert tree.data()["total"]["no_park"] == 1


def test_a_parking_load_during_resume_is_ignored(tree):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [skill()]), (30, [WORK]), (80, [stage()]), (90, [])])
    assert phases(tree.data()["total"]) == (10000, 20000, 50000, 10000)


@pytest.mark.parametrize("calls", [
    [ORIENT],
    [use("Grep", pattern="x", path="/w/docs/register")],
    [skill("other")],
    [use("ToolSearch", query=SECRET)],
    [bash("fleet-canonicals handoff seat-a")],
    [bash("mytool --help")],
    [use("SendMessage", to="a", message=SECRET) for _ in range(3)],
])
def test_orientation_is_not_work(tree, calls):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, calls), (30, [WORK]), (40, [])])
    assert phases(tree.data()["total"])[1] == 20000


@pytest.mark.parametrize("call", [
    use("SendMessage", to="a", message=SECRET),
    use("Agent", prompt=SECRET),
    use("Read", file_path="/w/src/a.py"),
    bash("make"),
    bash("git log -1 && git commit -m x"),
])
def test_what_counts_as_work(tree, call):
    tree.sitting("aaaaaaaa-1", [(10, []), (20, [call]), (30, [WORK]), (40, [])])
    assert phases(tree.data()["total"])[1] == 10000


def test_a_message_split_over_records_counts_once(tree):
    f = tree.sitting("aaaaaaaa-1", [(10, [])])
    msgs = [use("SendMessage", to=x) for x in "abc"]
    for c in msgs:                                                  # one broadcast, three records
        tree.request(f, "m2", NOW - DAY + 60, 20, [c], output=50)
    tree.request(f, "m3", NOW - DAY + 120, 30, [WORK])
    tree.request(f, "m4", NOW - DAY + 180, 40, [])
    t = tree.data()["total"]
    assert phases(t) == (10000, 20000, 10000, None)
    assert t["median_output"] == 10 + 50 + 10 + 10


def test_against_compares_two_windows(tree):
    tree.sitting("aaaaaaaa-1", whole())
    tree.sitting("bbbbbbbb-2", [(10, []), (20, [WORK]), (30, [])], seat="seat-b", start=NOW - 9 * DAY)
    tree.sitting("cccccccc-3", [(10, [])], start=NOW - 10 * DAY)
    # starts in the older window and runs on into the newer: counted there, whole, once
    tree.sitting("dddddddd-4", [(20, []), (30, [WORK]), (50, [])], start=NOW - 7 * DAY - 30)
    args = ("--from", str(NOW - 7 * DAY), "--to", str(NOW),
            "--against", str(NOW - 14 * DAY), str(NOW - 7 * DAY))
    d = tree.data(*args)
    a = d["against"]
    assert a["window"]["to_epoch"] == NOW - 7 * DAY
    assert d["total"]["sittings"] == 1 and a["total"]["sittings"] == 2
    assert [s["seat"] for s in d["seats"]] == [s["seat"] for s in a["seats"]] == ["seat-a", "seat-b"]
    assert d["seats"][1]["sittings"] == 0 and d["seats"][1]["median_tokens"]["start"] is None
    assert reasons(a) == {"cccccccc": "one request"} and d["left_out"] == []
    x = d["difference"]["total"]
    assert x["sittings"] == -1 and x["median_tokens"]["start"] == 30000 - 15000
    assert x["share_pct"]["start"] == pytest.approx(3000 / 130 - 100 * 30 / 80)
    assert d["difference"]["seats"][1]["median_tokens"]["start"] is None
    out = tree.run(*args).stdout
    assert "against" in out and "difference" in out and "+15k" in out


def test_window_times_are_read_as_read_does(tree):
    tree.sitting("aaaaaaaa-1", whole())
    d = tree.data("--from", "2026-10-16 00:00", "--to", "2026-10-17 00:00:00")
    assert d["total"]["sittings"] == 1
    assert tree.data("--to", str(NOW - 2 * DAY))["total"]["sittings"] == 0
    for bad in (["--from", SECRET], ["--from", str(NOW), "--to", str(NOW - 1)],
                ["--against", "x", "y"], ["--days", "3"], ["--sessions"], ["--read"]):
        p = tree.run(*bad)
        assert p.returncode == 2 and p.stdout == ""


def test_seats_are_the_declared_canonicals_else_every_named_session(tree):
    tree.sitting("aaaaaaaa-1", whole())
    tree.sitting("bbbbbbbb-2", whole(), seat="side-b")
    tree.sitting("cccccccc-3", whole(), seat=None)
    d = tree.data()
    assert d["seats_from"] == "named sessions"
    assert [s["seat"] for s in d["seats"]] == ["seat-a", "side-b"]
    assert "every named session" in tree.run().stdout
    tree.canonicals("seat-a", "seat-q")
    d = tree.data()
    assert d["seats_from"] == "fleet-decl" and [s["seat"] for s in d["seats"]] == ["seat-a"]
    assert "fleet-decl --canonicals" in tree.run().stdout
    d = tree.data("--seat", "side-*", "--seat", "nothing")
    assert d["seats_from"] == "--seat" and [s["seat"] for s in d["seats"]] == ["side-b"]
    tree.canonicals("seat-a", rc=2)
    assert tree.data()["seats_from"] == "named sessions"


def test_no_transcript_text_is_printed_on_success_or_error(tree):
    f = tree.sitting("aaaaaaaa-1", [(10, []), (20, [bash("echo '%s'" % SECRET)]), (30, [
        use("Read", file_path="/w/%s" % SECRET)]), (40, [])])
    line(f, '{"type": "assistant", "message": "%s' % SECRET)
    line(f, SECRET)
    tree.sitting("bbbbbbbb-2", [(10, [bash(SECRET)])])
    for args in ((), ("--json",)):
        p = tree.run(*args)
        assert p.returncode == 0 and "SECRET" not in p.stdout + p.stderr
    # a record shaped so that reading it fails
    line(f, {"type": "assistant", "timestamp": iso(NOW - DAY), "message": {"content": 5, "x": SECRET}})
    for args in ((), ("--json",)):
        p = tree.run(*args)
        assert p.returncode == 1 and p.stdout == "" and "SECRET" not in p.stderr
        assert "aaaaaaaa" in p.stderr and "Traceback" not in p.stderr


def test_help_gives_the_rules_and_the_hand_check(tree):
    p = subprocess.run([sys.executable, str(TOOL), "--help"], env=tree.env, capture_output=True, text=True)
    text = " ".join(p.stdout.split())
    for want in ("--phases", "--against", "no park", "7 of 14", "11 of the 13", "23k and 58k",
                 "it measures the process, not whether an answer was good"):
        assert want in text, want


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
