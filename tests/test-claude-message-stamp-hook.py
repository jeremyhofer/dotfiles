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

* A time one minute or more ahead is refused, with a reason that says to take it out and to put an
  event's time below the first line. A message changed either way passes.
* The current minute, a past time, a later time after the first time or below the first line, and a
  first line with no time pass.
* What only looks like a time is skipped, and the next real time on the line is the one judged.
* Across midnight: a time over 12 hours ahead is yesterday's; a time just after midnight sent just
  before it is ahead, up to an hour.
* Another tool and any input the hook cannot read pass. It exits 0 and writes no file.
* The base's settings source wires it on SendMessage.
"""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOOK = ROOT / "private_dot_local/bin/executable_claude-message-stamp-hook"
SETTINGS = ROOT / "dot_claude/modify_settings.json.tmpl"


def run(stdin, now="12:30", cwd=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd or "/nonexistent"), "PYTHONDONTWRITEBYTECODE": "1"}
    if now is not None:
        env["CLAUDE_MESSAGE_STAMP_NOW"] = now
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
        "Refused: this message's first line holds 12:31, later than the clock's 12:30. Take the "
        "time out: the receiver's hook prints the arrival time. A time that belongs to an event "
        "goes below the first line.")


@pytest.mark.parametrize("refused,advised", [
    ("12:31 the build passed", "the build passed"),                          # the time taken out
    ("the job runs at 17:00", "the job runs later\nIt starts at 17:00."),    # the event's time, below
])
def test_the_refusals_advice_passes(refused, advised):
    assert reason(run(call(refused))) is not None
    assert reason(run(call(advised))) is None


@pytest.mark.parametrize("message", [
    "12:30 the build passed",                       # the current minute
    "12:29 the build passed",                       # past
    "00:30 the build passed",                       # exactly twelve hours past
    "12:25 your 12:59 report arrived",              # a later, quoted stamp
    "12:25 done\n12:59 was the quoted stamp",
    "the build passed\n12:59 quoted",               # no time on the first line
    "\n12:59 the first line is empty",
    "the build passed",
    "",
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
])
def test_stamp_forms_are_judged(message):
    assert reason(run(call(message))) is not None


@pytest.mark.parametrize("not_a_time", [
    "src/app.py:45",            # file:line
    "app.py:13:45",             # file:line:column
    "25:99",                    # out of range
    "24:00",
    "12:60",
    "13:45:10",                 # HH:MM:SS
    "13:45.5",                  # a duration
    "16:9",                     # a ratio
    "3:45",                     # one-digit hour
    "113:45",
    "13:450",
    "2026-12-21T13:45Z",        # another zone's clock
    "v13:45",
    "13:45pm",
])
def test_not_a_time(not_a_time):
    assert reason(run(call(f"see {not_a_time} now"))) is None
    # It is skipped, not taken as the line's first time: the next real time is judged.
    assert reason(run(call(f"see {not_a_time} at 12:31"))) is not None


@pytest.mark.parametrize("now,stamp,refused", [
    ("00:01", "23:59", False),   # yesterday's, two minutes old
    ("00:00", "12:01", False),   # over twelve hours ahead: yesterday's
    ("00:00", "12:00", True),    # exactly twelve hours ahead: today's
    ("23:59", "00:01", True),    # tomorrow's, two minutes ahead
    ("23:59", "00:59", True),    # an hour ahead across midnight
    ("23:59", "01:00", False),   # further: read as the same day, so past
    ("23:00", "08:00", False),   # a morning time named in the evening
])
def test_midnight(now, stamp, refused):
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


def test_writes_no_file(tmp_path):
    assert reason(run(call("12:59 done"), cwd=tmp_path)) is not None
    assert list(tmp_path.iterdir()) == []


def test_wired_on_send_message():
    text = SETTINGS.read_text()
    entry = ('"matcher": "SendMessage",\n        "hooks": [ { "command": '
             '"${HOME}/.local/bin/claude-message-stamp-hook", "type": "command" } ]')
    block = text[text.index('"PreToolUse": ['):text.index('"SubagentStart": [')]
    assert entry in block


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *os.sys.argv[1:]]))
