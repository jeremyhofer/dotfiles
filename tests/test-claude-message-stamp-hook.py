#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-message-stamp-hook, the PreToolUse hook that refuses a SendMessage call whose
first line holds a time ahead of the local clock.

Run: python3 tests/apply-suites.py run suite-claude-message-stamp-hook
 or: uv run --script tests/test-claude-message-stamp-hook.py [-k <pattern>]

The clock is fixed through CLAUDE_MESSAGE_STAMP_NOW except in the two cases that hold the hook to
the real clock. What is held:

* A time 1 to 60 minutes ahead is refused, by day and across midnight, with a reason that says to
  take out the time being written and to move any other below the first line.
* The current minute, a time further ahead, a later time on the line or below it, and a first line
  with no time pass.
* A time right after "until" or "by" passes, with "about" or "around" between them or not.
* A time with a day word or a date within 20 characters of it, or a zone beside it, passes. So does
  the rest of its line. am and pm are read.
* "about" or "around" alone, a quoted time, a duration, a ratio and a port are refused, as accepted
  costs, and the refusal names them.
* What only looks like a time is skipped, and the next real time on the line is the one judged.
* Another tool and any input the hook cannot read pass. It exits 0 and writes no file.
* The base's settings source wires it once, on SendMessage.
"""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOOK = ROOT / source_path("private_dot_local/bin/executable_claude-message-stamp-hook")
SETTINGS = ROOT / source_path("dot_claude/modify_settings.json.tmpl")


def run(stdin, now="12:30", cwd=None, tz=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd or "/nonexistent"), "PYTHONDONTWRITEBYTECODE": "1"}
    if now is not None:
        env["CLAUDE_MESSAGE_STAMP_NOW"] = now
    tz = os.environ.get("TZ") if tz is None else tz  # else the hook and the suite could read two clocks
    if tz is not None:
        env["TZ"] = tz
    return subprocess.run([str(HOOK)], input=stdin, capture_output=True, text=True, env=env,
                          cwd=cwd, timeout=30)


def call(message, tool="SendMessage"):
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool,
                       "tool_input": {"to": "peer", "message": message}})


def reason(r):
    """The refusal's text, or None when the call passed."""
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    if not r.stdout:
        return None
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "deny"
    return out["permissionDecisionReason"]


def test_one_minute_ahead_is_refused():
    assert reason(run(call("12:31 the build passed"))) == (
        "Refused: this message's first line holds 12:31, later than this machine's clock (12:30). "
        "If it is the time you are writing, take it out: a typed time is often wrong. If it is "
        "anything else, such as an event's time, move it below the first line. So too after "
        '"about" or "around" alone, or for a quoted time, a duration, a ratio or a port.')


@pytest.mark.parametrize("refused,advised", [
    ("12:31 the build passed", "the build passed"),                          # the time taken out
    ("the job runs at 13:00", "the job runs later\nIt starts at 13:00."),    # the event's time, below
])
def test_the_refusals_advice_passes(refused, advised):
    assert reason(run(call(refused))) is not None
    assert reason(run(call(advised))) is None


@pytest.mark.parametrize("message", [
    "12:30 the build passed",                       # the current minute
    "12:29 the build passed",                       # past
    "00:30 the build passed",                       # twelve hours away
    "12:25 your 12:59 report arrived",              # a later, quoted stamp
    "12:25 done\n12:59 was the quoted stamp",
    "the build passed\n12:59 quoted",               # no time on the first line
    "\n12:59 the first line is empty",
    "the build passed",
    "",
    "13:31 the job runs",                           # 61 minutes ahead
    "the job runs at 17:00",
    "last night's 23:10 run passed",
    "ratio 16:10",
    "port 22:22",
])
def test_passes(message):
    assert reason(run(call(message))) is None


@pytest.mark.parametrize("message", [
    "(12:31) done",
    "[12:31] done",
    "Sent 12:31: done",
    "done, 12:31.",
    "12:31-12:45 window",
    "**12:31** done",
    "12:45 later than the clock",
    "13:30 sixty minutes ahead",
    "12:31-12:45 window, 12:31 to 12:45",
    "the build\x0c12:45",        # only a newline ends the first line
    "the build\u202812:45",
])
def test_stamp_forms_are_judged(message):
    assert reason(run(call(message))) is not None


@pytest.mark.parametrize("not_a_time", [
    "src/app.py:45",            # file:line
    "app.py:12:45",             # file:line:column
    ".12:45",                   # led by a period
    "\u00e912:45",              # touched by a letter outside ASCII
    "12:45\u00e9",
    "25:99",                    # out of range
    "24:00",
    "12:60",
    "12:45:10",                 # HH:MM:SS
    "12:45.5",                  # a duration
    "16:9",                     # a ratio
    "3:45",                     # one-digit hour
    "112:45",
    "12:450",
    "v12:45",
    "12:45x",
])
def test_not_a_time(not_a_time):
    assert reason(run(call(f"see {not_a_time} now"))) is None
    # It is skipped, not taken as the line's first time: the next real time is judged.
    assert reason(run(call(f"see {not_a_time} at 12:31"))) is not None


@pytest.mark.parametrize("message", [
    "the slot is held until 12:45",
    "park by 12:45 with a handoff",
    "the slot is held until about 12:45",
    "the slot is held until around 12:45",
    "done by about 12:45",
    "done by around 12:45",
    "Until 12:45 the node is taken",
    "BY 12:45 at the latest",
    "held until **12:45**",
    "held until 12:45, then 12:59",     # the rest of the line passes too
])
def test_after_until_or_by_passes(message):
    assert reason(run(call(message))) is None


@pytest.mark.parametrize("message", [
    "about 12:45",                      # "about" and "around" alone: accepted
    "moves to around 12:45",
    'the reply was "be there 12:45"',   # a quoted time
    "the run took 12:45",               # a duration
    "ratio 12:45",
    "port 12:45",
    "nearby 12:45",                     # "by" is a whole word
    "bypass 12:45",
    "by then 12:45",                    # not right after
])
def test_accepted_costs_are_refused(message):
    assert reason(run(call(message))) is not None


@pytest.mark.parametrize("now,message", [
    ("12:30", "Yesterday's 12:45 run failed"),
    ("12:30", "Friday's 12:45 run failed"),
    ("12:30", "received 2026-12-20 around 12:45"),
    ("12:30", "12:45 last Friday"),
    ("12:30", "2026-12-20 | 12:45 |"),
    ("12:30", "2026-12-20-12:45"),
    ("23:00", "Last night's 23:50 run failed"),
    ("12:30", "today's 12:45 run is next"),
    ("23:00", "tonight at about 23:50"),
    ("12:30", "12:45 in the Dec 20 log"),
    ("12:30", "Friday" + " " * 20 + "12:45"),      # the far edge of "near"
    ("12:30", "12:45" + " " * 20 + "Friday"),
])
def test_a_day_word_or_date_near_the_time_passes(now, message):
    assert reason(run(call(message), now=now)) is None


@pytest.mark.parametrize("day", [
    "Monday", "Mon", "Tuesday", "Tue", "Tues", "Wednesday", "Wed", "Weds", "Thursday", "Thu",
    "Thur", "Thurs", "Friday", "Fri", "Saturday", "Sat", "Sunday", "Sun",  # codespell:ignore thur
])
def test_every_day_counts(day):
    assert reason(run(call(f"{day} 12:45 run failed"))) is None


@pytest.mark.parametrize("message", [
    "Friday" + " " * 21 + "12:45",
    "12:45" + " " * 21 + "Friday",
    "12:45 the sunset job is satisfied",    # a day's short form is a whole word
    "12:45 done\nFriday",                   # not on the line
])
def test_a_day_word_that_is_not_near_does_not_pass(message):
    assert reason(run(call(message))) is not None


@pytest.mark.parametrize("dated_or_zoned", [
    "12:45 UTC", "12:45 utc", "12:45Z", "12:45 Z", "12:45+01:00", "12:45 +0100", "12:45-05:00",
    "12:45 EST", "12:45 (CET)", "**12:45** GMT", "12:45 UTC+1", "12:45 Pacific", "UTC 12:45",
    "12:45-13:00 UTC", "12:45 to 13:00 UTC", "12:45 pm UTC",
    "2026-12-20 12:45", "2026-12-20, at 12:45", "2026-12-20T12:45", "2026-12-21T12:45Z",
    "12:45 2026-12-20", "12:45 on 2026-12-20", "Dec 20 12:45", "20 December 2026 at 12:45",
    "12:45 on 20 Dec", "yesterday 12:45", "12:45 tomorrow", "Monday 12:45",
])
def test_a_date_or_zone_beside_the_time_passes(dated_or_zoned):
    assert reason(run(call(f"seen {dated_or_zoned}, then 12:59"))) is None


@pytest.mark.parametrize("now,stamp,refused", [
    ("13:00", "01:45 pm", True),     # 13:45
    ("13:00", "01:45pm", True),
    ("13:00", "01:45 P.M.", True),
    ("13:00", "01:45\u00a0pm", True),
    ("01:00", "01:45 pm", False),    # not 01:45
    ("01:00", "01:45 am", True),
    ("00:00", "12:30 am", True),     # 00:30
    ("12:00", "12:30 pm", True),
    ("13:00", "13:45 pm", False),    # no such time: let through
    ("13:00", "13:45pm", False),
    ("00:30", "01:00-02:00 pm", False),   # pm may cover both ends: let through
])
def test_am_and_pm(now, stamp, refused):
    assert (reason(run(call(f"{stamp} done"), now=now)) is not None) is refused


@pytest.mark.parametrize("now,stamp,refused", [
    ("00:01", "23:59", False),   # yesterday's, two minutes old
    ("23:59", "00:01", True),    # tomorrow's, two minutes ahead
    ("23:59", "00:59", True),    # an hour ahead across midnight
    ("23:59", "01:00", False),   # further
    ("23:00", "08:00", False),   # a morning time named in the evening
    ("12:30", "13:30", True),    # an hour ahead by day
    ("12:30", "13:31", False),
])
def test_window(now, stamp, refused):
    assert (reason(run(call(f"{stamp} done"), now=now)) is not None) is refused


@pytest.mark.parametrize("stdin", [
    "",
    "not json",
    "[]",
    "null",
    json.dumps({"tool_name": "SendMessage"}),
    json.dumps({"tool_name": "SendMessage", "tool_input": "12:59"}),
    json.dumps({"tool_name": "SendMessage", "tool_input": {"message": {"type": "12:59"}}}),
    call("12:59 done", tool="Bash"),
    call("12:59 done", tool="mcp__mail__send_message"),
])
def test_other_tools_and_unreadable_input_pass(stdin):
    assert reason(run(stdin)) is None


@pytest.mark.parametrize("offset,refused", [(30, True), (-30, False)])
@pytest.mark.parametrize("override", [None, "", "noon", "99:99"])
def test_real_clock(override, offset, refused):
    """With no override, or one that is not a time, the local clock judges."""
    stamp = (datetime.now() + timedelta(minutes=offset)).strftime("%H:%M")
    assert (reason(run(call(f"{stamp} done"), now=override)) is not None) is refused


def test_an_override_with_more_after_the_time_is_ignored():
    now = datetime.now()
    past = (now - timedelta(hours=6)).strftime("%H:%M")
    stamp = (now + timedelta(minutes=30)).strftime("%H:%M")
    assert reason(run(call(f"{stamp} done"), now=f"{past}x")) is not None


@pytest.mark.parametrize("stamp,refused", [("13:20", True), ("12:10", False)])
def test_real_clock_counts_the_minutes(stamp, refused):
    """A zone made for the test puts the local clock near 12:30, whatever the minute is."""
    utc = datetime.now(timezone.utc)
    ahead = (12 * 60 + 30 - utc.hour * 60 - utc.minute + 12 * 60) % (24 * 60) - 12 * 60
    # POSIX spells the sign the other way round: a zone ahead of UTC is written with a minus.
    tz = "TST{}{:02d}:{:02d}".format("-" if ahead >= 0 else "+", *divmod(abs(ahead), 60))
    assert (reason(run(call(f"{stamp} done"), now=None, tz=tz)) is not None) is refused


@pytest.mark.parametrize("message", [
    "12:45" + " " * 100000,          # a long run of spaces after a time
    "12:45x " * 100000,              # many times that are skipped
])
def test_a_long_first_line_is_judged_in_time(message):
    """A slow pattern runs into the 30 seconds that run() allows."""
    assert reason(run(call(message + " 12:45"))) is not None


def test_writes_no_file(tmp_path):
    assert reason(run(call("12:59 done"), cwd=tmp_path)) is not None
    assert list(tmp_path.iterdir()) == []


def test_wired_once_on_send_message():
    text = SETTINGS.read_text()
    entry = ('"matcher": "SendMessage",\n        "hooks": [ { "command": '
             '"${HOME}/.local/bin/claude-message-stamp-hook", "type": "command" } ]')
    block = text[text.index('"PreToolUse": ['):text.index('"SubagentStart": [')]
    assert entry in block
    assert text.count("/claude-message-stamp-hook") == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *os.sys.argv[1:]]))
