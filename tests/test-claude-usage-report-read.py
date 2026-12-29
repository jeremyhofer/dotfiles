#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-usage-report's window read (--read).

Run: python3 tests/apply-suites.py run suite-claude-usage-report-read
 or: uv run --script tests/test-claude-usage-report-read.py [-k <pattern>]

What is held: the window is [--from, --to): a request one second before --from and one at --to are
outside; a streamed message (several records, one message.id, cumulative usage) counts once at each
field's maximum, also across two files; totals and the per-seat main/subagent split are exact; the
history curve is the running maximum of seven_day_pct from the weekly reset, so with --weekly-reset
a sub-window starts at the curve's value then, and a sample after the window is ignored; section 5
appears only with --starts-after and lists only main sessions that began inside its range; a
subagent's meta.json model decides its tier; a missing history file costs one line, not a crash;
bad flags are refused; and no transcript text reaches the output. `--json` carries the same figures
as the text, as numbers in named sections, under the schema key "claude-usage-report.read/1".

Everything runs against a scratch tree (CLAUDE_PROJECTS_DIR, CLAUDE_SESSIONS_DIR,
CLAUDE_USAGE_HISTORY) with TZ=UTC.
"""
import calendar
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_claude-usage-report"
NOW = 1792238400
SECRET = "SECRETPLANT-do-not-print"
FROM, TO = "2026-10-16 10:00:00", "2026-10-16 12:00:00"
RESET = "2026-10-16 08:00:00"


def epoch(s):
    return calendar.timegm(__import__("time").strptime(s, "%Y-%m-%d %H:%M:%S"))


def line(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as fh:
        fh.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")


def rec(path, mid, ts, cr=0, cc=0, inp=0, out=0, model="claude-test", **extra):
    r = {"type": "assistant", "timestamp": ts, "cwd": "/w/proj",
         "message": {"id": mid, "model": model, "content": [{"type": "text", "text": SECRET}],
                     "usage": {"input_tokens": inp, "cache_read_input_tokens": cr,
                               "cache_creation_input_tokens": cc, "output_tokens": out}}}
    r.update(extra)
    line(path, r)


@pytest.fixture
def tree(tmp_path):
    proj = tmp_path / "projects" / "-w-proj"
    a = proj / "aaaaaaaa-1.jsonl"
    line(a, {"type": "custom-title", "customTitle": "seat-a"})
    rec(a, "pre", "2026-10-16T09:59:59Z", cr=9_000_000)            # one second before --from
    # m1 is streamed: output peaks in the middle record
    rec(a, "m1", "2026-10-16T10:00:00Z", cr=1_000_000, cc=200_000, inp=100, out=100_000)
    rec(a, "m1", "2026-10-16T10:00:01Z", cr=1_000_000, cc=200_000, inp=100, out=500_000)
    rec(a, "m1", "2026-10-16T10:00:02Z", cr=1_000_000, cc=200_000, inp=100, out=300_000)
    rec(a, "m2", "2026-10-16T10:30:00Z", cr=3_000_000, cc=100_000, inp=100, out=300_000)
    rec(a, "late", "2026-10-16T12:00:00Z", cr=7_000_000)           # exactly --to
    line(a, "not json {{{")
    line(a, {"type": "user", "message": {"content": SECRET}})
    sub = proj / "aaaaaaaa-1" / "subagents" / "agent-x.jsonl"
    rec(sub, "s1", "2026-10-16T10:10:00Z", cr=500_000, cc=300_000, out=100_000)
    rec(sub, "s1", "2026-10-16T10:10:01Z", cr=500_000, cc=300_000, out=200_000)
    (proj / "aaaaaaaa-1" / "subagents" / "agent-x.meta.json").write_text(
        json.dumps({"agentType": "t", "model": "claude-opus-test"}))
    b = proj / "bbbbbbbb-2.jsonl"
    line(b, {"type": "custom-title", "customTitle": "seat-b"})
    rec(b, "b1", "2026-10-16T11:00:00Z", cr=2_000_000, cc=100_000, out=400_000)
    rec(b, "b2", "2026-10-16T11:30:00Z", cr=2_500_000, cc=100_000, out=100_000)
    c = proj / "cccccccc-3.jsonl"                                   # starts at --to: outside
    line(c, {"type": "custom-title", "customTitle": "seat-c"})
    rec(c, "c1", "2026-10-16T12:00:00Z", cr=1_000_000)
    for f in (a, b, c, sub):
        os.utime(f, (NOW, NOW))
    hist = tmp_path / "history.jsonl"
    for t, p in (("08:00:00", 10), ("09:00:00", 14), ("10:00:00", 20), ("11:00:00", 26),
                 ("11:30:00", 33), ("11:59:00", 28), ("12:30:00", 99)):
        line(hist, {"ts": epoch("2026-10-16 " + t), "seven_day_pct": p, "five_hour_pct": 1})
    (tmp_path / "sessions").mkdir()
    env = dict(os.environ, CLAUDE_PROJECTS_DIR=str(tmp_path / "projects"),
               CLAUDE_SESSIONS_DIR=str(tmp_path / "sessions"), CLAUDE_USAGE_HISTORY=str(hist),
               CLAUDE_USAGE_NOW=str(NOW), TZ="UTC", HOME=str(tmp_path / "home"))
    return {"env": env, "proj": proj, "hist": hist}


def read(tree, *args, frm=FROM, to=TO, env=None):
    p = subprocess.run([sys.executable, str(TOOL), "--read", "--from", frm, "--to", to, *args],
                       env=env or tree["env"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def read_json(tree, *args, **kw):
    out = read(tree, "--json", *args, **kw)
    data = json.loads(out)
    assert data["schema"] == "claude-usage-report.read/1"
    return data


def row(out, start):
    """The first line beginning with `start`, whitespace squeezed."""
    for ln in out.splitlines():
        if ln.strip().startswith(start):
            return re.sub(r"\s+", " ", ln.strip())
    raise AssertionError("no line starting %r in:\n%s" % (start, out))


def test_totals_and_window_cut(tree):
    out = read(tree)
    assert "requests in window: 5 " in out                 # pre and late are outside
    # cache read 1+3+0.5+2+2.5; write .2+.1+.3+.1+.1; output .5+.3+.2+.4+.1 (m1 once, at its max)
    assert "cache read 9.0M, cache write 0.8M, output 1.5M, requests 5" in out
    assert "WINDOW 2026-10-16 10:00:00 to 2026-10-16 12:00:00 (2.00 h)" in out


def test_per_seat_main_and_subagent_split(tree):
    out = read(tree)
    # columns: seat, main M, sub M, total M, share, req m+s, out M, proxy
    assert row(out, "seat-a").startswith("seat-a 4.0 0.5 4.5 50.0% 2 + 1 1.0 ")
    assert row(out, "seat-b").startswith("seat-b 4.5 0.0 4.5 50.0% 2 + 0 0.5 ")
    assert "main 8.5M (94.4%), subagents 0.5M (5.6%)" in out
    # proxy: 0.45M read + 1.0M main write + 0.375M sub write + 7.5M output = 9.325M
    assert "priced proxy" in out and ": 9.3M = 4.7M/h;" in out
    assert "main requests/h 2" in out


def test_streamed_message_counts_once_at_its_max_also_across_files(tree):
    twin = tree["proj"] / "dddddddd-4.jsonl"                # a resumed copy of m2, smaller
    rec(twin, "m2", "2026-10-16T10:30:00Z", cr=2_000_000, cc=100_000, inp=100, out=300_000)
    os.utime(twin, (NOW, NOW))
    out = read(tree)
    assert "requests in window: 5 (cross-file duplicate ids merged: 1)" in out
    assert "cache read 9.0M," in out
    assert "output 1.5M" in out


def test_history_curve_from_the_window_start_and_from_a_weekly_reset(tree):
    out = read(tree)                                        # the curve starts at --from: 0 at start
    assert "(since 2026-10-16 10:00:00): 0 at start, 33 at end -> 33 points, 16.50 points/h" in out
    out = read(tree, "--weekly-reset", RESET)               # the 12:30 sample is after the window
    assert "(since 2026-10-16 08:00:00): 20 at start, 33 at end -> 13 points, 6.50 points/h" in out
    # hourly, pct at the hour's end: 11:00 sample is 26 (+6 on the 20 at the start); the later 28
    # sample is below the 33 seen at 11:30, and the running max keeps 33 (+7)
    assert re.search(r"2026-10-16 10\s+pct 26\s+chg \+6 ", out)
    assert re.search(r"2026-10-16 11\s+pct 33\s+chg \+7 ", out)


def test_missing_history_is_one_line_not_a_crash(tree):
    env = dict(tree["env"], CLAUDE_USAGE_HISTORY=str(tree["hist"]) + ".absent")
    out = read(tree, env=env)
    assert out.count("no usage history file found") == 1
    assert "Traceback" not in out and "== 4." in out
    assert "cache read 9.0M" in out


def test_section_five_only_with_starts_after(tree):
    assert "== 5." not in read(tree)
    out = read(tree, "--starts-after", "2026-10-16 10:45:00")
    assert "== 5. Main sessions that started at or after 2026-10-16 10:45:00" in out
    assert re.search(r"11:00 seat-b\s+bbbbbbbb startup\s+2100k peak\s+2600k\s+30 min\s+2 req", out)
    sec5 = out.split("== 5.")[1]
    assert "aaaaaaaa" not in sec5 and "cccccccc" not in sec5   # began before / at --to
    assert row(sec5, "ALL") == "ALL 1 2100k 2600k 30 500k"


def test_subagent_tier_comes_from_meta_json(tree):
    out = read(tree)
    assert "1 subagents with requests in the window" in out
    assert re.search(r"seat-a\s+1\s+0\s+0\s+0\.5\s+100%", out)


def test_nothing_from_the_transcripts_is_printed(tree):
    assert SECRET not in read(tree, "--starts-after", "2026-10-16 10:45:00")


def test_json_window_and_totals(tree):
    d = read_json(tree, "--weekly-reset", RESET)
    w = d["window"]
    assert (w["from_epoch"], w["to_epoch"], w["weekly_reset_epoch"]) == (
        epoch(FROM), epoch(TO), epoch(RESET))
    assert (w["from_utc"], w["to_utc"], w["hours"]) == ("2026-10-16T10:00:00Z", "2026-10-16T12:00:00Z", 2.0)
    assert "starts_after_epoch" not in w and "sessions_started_after" not in d
    assert d["requests_in_window"] == 5 and d["cross_file_duplicate_ids"] == 0
    t = d["where_it_went"]["totals"]
    assert (t["cache_read"], t["cache_write"], t["output"], t["requests"]) == (9_000_000, 800_000, 1_500_000, 5)


def test_json_cache_write_ttl_split_and_proxy(tree):
    # The fixture has no breakdown: main writes (500k) fall back to 1h, the subagent's (300k) to 5m.
    t = read_json(tree)["where_it_went"]["totals"]
    assert (t["cache_write_5m"], t["cache_write_1h"], t["cache_write"]) == (300_000, 500_000, 800_000)
    # A main message that wrote at 5m by its own breakdown is counted as 5m and priced at 1.25, not 2.
    extra = tree["proj"] / "eeeeeeee-5.jsonl"
    line(extra, {"type": "assistant", "timestamp": "2026-10-16T10:45:00Z", "cwd": "/w/proj",
                 "message": {"id": "e1", "model": "claude-test", "usage": {
                     "input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0,
                     "cache_creation_input_tokens": 50_000,
                     "cache_creation": {"ephemeral_5m_input_tokens": 50_000,
                                        "ephemeral_1h_input_tokens": 0}}}})
    os.utime(extra, (NOW, NOW))
    d = read_json(tree)["where_it_went"]
    t = d["totals"]
    assert (t["cache_write_5m"], t["cache_write_1h"], t["cache_write"]) == (350_000, 500_000, 850_000)
    assert d["proxy"]["total"] == pytest.approx(9_325_000 + 50_000 * 1.25)


def test_json_cross_file_duplicates_and_default_weekly_reset(tree):
    twin = tree["proj"] / "dddddddd-4.jsonl"
    rec(twin, "m2", "2026-10-16T10:30:00Z", cr=2_000_000, cc=100_000, inp=100, out=300_000)
    os.utime(twin, (NOW, NOW))
    d = read_json(tree)
    assert d["cross_file_duplicate_ids"] == 1 and d["window"]["weekly_reset_epoch"] == epoch(FROM)


def test_json_per_seat_split_matches_the_text(tree):
    d = read_json(tree)["where_it_went"]
    seats = {s["seat"]: s for s in d["seats"]}
    a, b = seats["seat-a"], seats["seat-b"]
    assert (a["main_cache_read"], a["subagent_cache_read"], a["total_cache_read"]) == (4_000_000, 500_000, 4_500_000)
    assert (a["main_requests"], a["subagent_requests"], a["output"]) == (2, 1, 1_000_000)
    assert (b["main_cache_read"], b["subagent_cache_read"], b["main_requests"], b["output"]) == (
        4_500_000, 0, 2, 500_000)
    assert a["share_pct"] == pytest.approx(50.0) and b["share_pct"] == pytest.approx(50.0)
    assert [s["seat"] for s in d["seats"]][0] in ("seat-a", "seat-b")
    sp = d["split"]
    assert (sp["main_cache_read"], sp["subagent_cache_read"]) == (8_500_000, 500_000)
    assert sp["main_pct"] == pytest.approx(94.44, abs=0.01)
    assert d["proxy"]["total"] == pytest.approx(9_325_000)
    assert d["proxy"]["main_requests_per_hour"] == pytest.approx(2.0)
    # the text and the JSON are one set of figures
    text = read(tree)
    for s in d["seats"]:
        r = row(text, s["seat"])
        assert r.startswith("%s %.1f %.1f %.1f " % (s["seat"], s["main_cache_read"] / 1e6,
                                                    s["subagent_cache_read"] / 1e6, s["total_cache_read"] / 1e6))
    assert sum(s["proxy_share_pct"] for s in d["seats"]) == pytest.approx(100.0)


def test_json_history_curve_and_hourly(tree):
    h = read_json(tree)["where_it_went"]["history"]
    assert (h["available"], h["pct_at_start"], h["pct_at_end"], h["points_gained"]) == (True, 0, 33, 33)
    assert h["points_per_hour"] == pytest.approx(16.5)
    d = read_json(tree, "--weekly-reset", RESET)["where_it_went"]
    h = d["history"]
    assert (h["since_epoch"], h["pct_at_start"], h["pct_at_end"], h["points_gained"]) == (
        epoch(RESET), 20, 33, 13)
    assert h["points_per_hour"] == pytest.approx(6.5)
    hours = {x["hour"]: x for x in d["hourly"]}
    assert (hours["2026-10-16 10"]["pct"], hours["2026-10-16 10"]["change"]) == (26, 6)
    assert (hours["2026-10-16 11"]["pct"], hours["2026-10-16 11"]["change"]) == (33, 7)
    assert hours["2026-10-16 11"]["requests"] == 2 and hours["2026-10-16 10"]["requests"] == 3


def test_json_missing_history(tree):
    env = dict(tree["env"], CLAUDE_USAGE_HISTORY=str(tree["hist"]) + ".absent")
    d = read_json(tree, env=env)["where_it_went"]
    assert d["history"] == {"available": False}
    assert all(x["pct"] is None and x["change"] is None for x in d["hourly"])
    assert d["totals"]["cache_read"] == 9_000_000


def test_json_context_tiering_and_prefix_sections(tree):
    d = read_json(tree)
    main = d["context_size"]["buckets"]["main"]
    assert [b["label"] for b in main] == ["<100k", "100-200k", "200-400k", ">400k"]
    assert sum(b["cache_read"] for b in main) == 8_500_000
    sub = d["context_size"]["buckets"]["subagent"]
    assert sum(b["cache_read"] for b in sub) == 500_000 and sub[3]["share_pct"] == 100
    seats = {s["seat"]: s for s in d["context_size"]["main_sessions_by_seat"]}
    assert seats["seat-a"]["requests"] == 2 and seats["seat-b"]["requests"] == 2
    assert seats["seat-b"]["avg_context"] == pytest.approx((2_100_000 + 2_600_000) / 2)
    tier = d["subagent_tiering"]
    assert tier["subagents"] == 1
    a = {s["seat"]: s for s in tier["seats"]}["seat-a"]
    assert (a["opus"], a["sonnet"], a["haiku"], a["cache_read"], a["opus_share_pct"]) == (1, 0, 0, 500_000, 100)
    assert tier["largest_context"] == 800_000
    assert tier["by_requests"][-1]["label"] == "under 100" and tier["by_requests"][-1]["agents"] == 1
    p = d["always_on_prefix"]
    assert p["main"]["sessions"] == 1 and "(2100k to 2100k, 1 sessions)" in read(tree) and p["subagent"]["sessions"] == 1
    assert p["prefix_reads"]["all"] == p["prefix_reads"]["main"] + p["prefix_reads"]["subagent"]


def test_json_section_five_only_with_starts_after(tree):
    sa = "2026-10-16 10:45:00"
    d = read_json(tree, "--starts-after", sa)
    assert d["window"]["starts_after_epoch"] == epoch(sa)
    s5 = d["sessions_started_after"]
    assert len(s5["sessions"]) == 1
    r = s5["sessions"][0]
    assert (r["seat"], r["session"], r["start_epoch"], r["startup_context"], r["peak_context"],
            r["minutes"], r["requests"]) == ("seat-b", "bbbbbbbb", epoch("2026-10-16 11:00:00"),
                                             2_100_000, 2_600_000, 30, 2)
    assert s5["overall"]["sessions"] == 1 and s5["overall"]["median_work_tokens"] == 500_000
    assert [x["seat"] for x in s5["seats"]] == ["seat-b"]


def test_json_nothing_from_the_transcripts(tree):
    out = read(tree, "--json", "--starts-after", "2026-10-16 10:45:00")
    assert SECRET not in out and "aaaaaaaa-1" not in out


@pytest.mark.parametrize("args", [
    ["--read"], ["--read", "--from", "2026-10-16 10:00"], ["--from", FROM, "--to", TO],
    ["--read", "--from", TO, "--to", FROM], ["--read", "--from", "yesterday", "--to", TO],
    ["--read", "--from", FROM, "--to", TO, "--days", "3"],
    ["--json", "--from", FROM, "--to", TO]])
def test_bad_flags_are_refused(tree, args):
    p = subprocess.run([sys.executable, str(TOOL), *args], env=tree["env"], capture_output=True, text=True)
    assert p.returncode == 2 and "Traceback" not in p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
