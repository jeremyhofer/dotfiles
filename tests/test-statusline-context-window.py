#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the status line's per-session context-window recording (home/dot_claude/statusline-command.sh).

Run: python3 tests/apply-suites.py run suite-statusline-context-window
 or: uv run --script tests/test-statusline-context-window.py [-k <pattern>]

Claude Code hands the status-line command a payload that includes the session's real context-window
size. The script writes it to one small file per session under
$XDG_STATE_HOME/claude-context-window/<session id>, so a tool that reads sessions from outside
(fleet-canonicals status) can use the measured window instead of a configured one.

What is held: a valid payload writes the size and leaves no temp file; a changed size replaces it; an
unchanged size is not rewritten; nothing is written (and the line is unchanged) for a missing size or id,
a non-integer, zero or negative size, or an unsafe session id; an unwritable state location leaves the
rendered line and the exit status alone, silently.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

LINE = Path(__file__).resolve().parent.parent / source_path("dot_claude") / "statusline-command.sh"
SID = "0a1b2c3d-1111-2222-3333-444455556666"

pytestmark = pytest.mark.skipif(shutil.which("jq") is None or shutil.which("bash") is None, reason="needs jq and bash")


@pytest.fixture
def env(tmp_path):
    (tmp_path / "home").mkdir()
    tr = tmp_path / "transcript.jsonl"
    tr.write_text("")
    os.utime(tr, (1767225600, 1767225600))           # a fixed mtime keeps the cache segment stable
    return tmp_path


def payload(env, sid=SID, size=1000000):
    cw = {"used_percentage": 12, "total_input_tokens": 120000}
    if size is not None:
        cw["context_window_size"] = size
    d = {"model": {"display_name": "Opus 5"}, "workspace": {"current_dir": "/home/x/proj"},
         "context_window": cw, "transcript_path": str(env / "transcript.jsonl")}
    if sid is not None:
        d["session_id"] = sid
    return json.dumps(d)


def render(env, state, body, unset_xdg=False):
    e = {k: v for k, v in os.environ.items() if k != "XDG_STATE_HOME"}
    e.update(HOME=str(env / "home"), TZ="UTC")
    if not unset_xdg:
        e["XDG_STATE_HOME"] = str(state)
    p = subprocess.run(["bash", str(LINE)], input=body, capture_output=True, text=True, env=e, timeout=60)
    return p


def recdir(state):
    return Path(state) / "claude-context-window"


def test_a_valid_payload_writes_the_size_and_leaves_no_temp_file(env):
    state = env / "s1"
    p = render(env, state, payload(env))
    assert p.returncode == 0 and p.stderr == ""
    assert (recdir(state) / SID).read_text().strip() == "1000000"
    assert [f.name for f in recdir(state).iterdir()] == [SID]


def test_a_changed_size_replaces_the_recorded_one(env):
    state = env / "s1"
    render(env, state, payload(env))
    render(env, state, payload(env, size=200000))
    assert (recdir(state) / SID).read_text().strip() == "200000"


def test_an_unchanged_size_leaves_the_file_untouched(env):
    state = env / "s1"
    render(env, state, payload(env))
    f = recdir(state) / SID
    os.utime(f, (1577836800, 1577836800))
    render(env, state, payload(env))
    assert int(f.stat().st_mtime) == 1577836800


@pytest.mark.parametrize("what,sid,size", [
    ("missing size", SID, None), ("missing session id", None, 1000000),
    ("string size", SID, "big"), ("fractional size", SID, 1.5), ("zero size", SID, 0),
    ("negative size", SID, -5), ("null size", SID, "NULL"),
    ("path-escaping id", "../x", 1000000), ("slash in id", "a/b", 1000000), ("dot-leading id", ".hidden", 1000000),
])
def test_nothing_is_written_for_unusable_input(env, what, sid, size):
    state = env / "none"
    body = payload(env, sid, None if size == "NULL" else size)
    if size == "NULL":
        body = body.replace('"used_percentage"', '"context_window_size": null, "used_percentage"')
    p = render(env, state, body)
    assert not state.exists() or not any(state.rglob("*")), "%s: wrote %s" % (what, list(state.rglob("*")))
    assert p.returncode == 0


def test_the_line_does_not_depend_on_the_recording(env):
    plain = render(env, env / "plain", payload(env, sid=None)).stdout
    rec = render(env, env / "rec", payload(env)).stdout
    assert plain and plain == rec


def test_an_unwritable_state_location_leaves_the_line_alone(env):
    rec = render(env, env / "rec", payload(env)).stdout
    blocker = env / "blocker"
    blocker.write_text("")
    ro = env / "ro"
    ro.mkdir()
    ro.chmod(0o555)
    ro2 = env / "ro2"
    recdir(ro2).mkdir(parents=True)
    recdir(ro2).chmod(0o555)
    try:
        for state in (blocker, ro, ro2):
            p = render(env, state, payload(env))
            assert p.returncode == 0 and p.stdout == rec and p.stderr == "", state
    finally:
        ro.chmod(0o755)
        recdir(ro2).chmod(0o755)


def test_the_default_location_is_under_home_local_state(env):
    render(env, None, payload(env), unset_xdg=True)
    assert (env / "home" / ".local" / "state" / "claude-context-window" / SID).read_text().strip() == "1000000"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
