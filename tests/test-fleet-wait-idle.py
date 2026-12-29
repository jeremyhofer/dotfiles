#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for what `fleet-wait` says of an idle or a blocked seat.

Run: python3 tests/apply-suites.py run test-fleet-wait-idle.py
 or: uv run --script tests/test-fleet-wait-idle.py [-k <pattern>]

fleet-wait runs as a subprocess, as in test-fleet-wait.py. Everything it reads is a fixture under a
temp dir: the snapshot, the request folders, the fleet record (a stub FLEET_DECL_CMD) and the
transcripts. The seats are made up and the clock is the case's own (FLEET_IDLE_NOW). A seat's reason
and a stop are written by the tools that write them.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = BIN / "executable_fleet-wait"
T0 = 1_800_000_000          # the case's clock
HUB = "director-canonical"
ALPHA, BETA, GAMMA = "alpha-canonical", "beta-canonical", "gamma-canonical"
ONCE = ("--heartbeat", "30m", "--interval", "0.05s", "--once")

DECL_STUB = """#!%s
import sys
seats = {"hub": "director-canonical", "Alpha": "alpha-canonical", "beta": "beta-canonical",
         "gamma": "gamma-canonical"}
roles = %r
if sys.argv[1:] == ["--values-keyed", "canonical", "canonicalRole"]:
    for p, s in seats.items():
        print("canonical\\t%%s\\t%%s" %% (p, s))
    for p, r in roles.items():
        print("canonicalRole\\t%%s\\t%%s" %% (p, r))
elif sys.argv[1:] == ["--values", "canonical"]:
    for p, s in seats.items():
        print("%%s\\t%%s" %% (p, s))
else:
    sys.exit(2)
"""


def spell(activity, age, session="s-1", **more):
    """A live seat's snapshot entry: ACTIVITY since AGE seconds before the case's clock."""
    return dict({"state": "live", "activity": activity, "activitySince": T0 - age,
                 "activitySessionId": session, "sessionIds": [session]}, **more)


class Fleet:
    def __init__(self, tmp, monkeypatch):
        self.tmp, self.state, self.requests = tmp, tmp / "state", tmp / "requests"
        self.mp, self.taken = monkeypatch, T0 - 10

    def decl(self, roles):
        stub = self.tmp / "decl"
        stub.write_text(DECL_STUB % (sys.executable, roles))
        stub.chmod(0o755)

    def config(self, *lines):
        (self.tmp / "config").write_text("".join(x + "\n" for x in ("snapshot-max-age = 100",) + lines))

    def snapshot(self, taken=None, **seats):
        """Seats by their first name (alpha=...). Each call is a new snapshot: takenAt moves on."""
        self.taken = self.taken + 1 if taken is None else taken
        (self.state / "sessions.json").write_text(json.dumps(
            {"version": 1, "takenAt": self.taken,
             "seats": {(HUB if k == "director" else k + "-canonical"): v for k, v in seats.items()}}))

    def tool(self, name, *argv, at=T0, **env):
        p = subprocess.run([sys.executable, str(BIN / ("executable_" + name)), *argv], capture_output=True,
                           text=True, env=dict(os.environ, FLEET_IDLE_NOW=str(at), **env), timeout=60)
        assert p.returncode == 0, p.stdout + p.stderr
        return p.stdout

    def reason(self, seat=ALPHA, waits="the answer on the fixture page", ago=3600, look="+1h", event=None, **env):
        """`idle set`, written AGO seconds before the case's clock, to be looked at again LOOK after it."""
        when = T0 + {"+1h": 3600, "-10m": -600}[look]
        self.tool("fleet-canonicals-queue", "idle", "set", "--task", "tidy the fixtures", "--waits-for", waits,
                  "--tried", "read the page", "--look-again", time.strftime("%Y-%m-%d %H:%M", time.gmtime(when)),
                  *(["--event", event] if event else []), "--as", seat, at=T0 - ago, **env)

    def stop(self, covers):
        return self.tool("fleet-stop", "start", "--covers", covers, "--why", "a fixture", "--told-jeremy",
                         "--as", ALPHA).split()[0]

    def mark(self):
        return self.requests / HUB / "idle-marks.json"

    def wait(self, *args):
        """(exit status, the lines after the first, the first line, stderr) of one `--once` wait."""
        p = subprocess.run([str(TOOL), *(args or ONCE)], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ))
        lines = p.stdout.splitlines()
        assert lines, p.stderr
        return p.returncode, lines[1:], lines[0], p.stderr

    def woken(self):
        """The seat lines of one `--once` wait."""
        rc, lines, _header, err = self.wait()
        found = [x for x in lines if x.startswith("event ")]
        assert (rc, lines) == ((0, found) if found else (1, ["no change"])), (rc, lines, err)
        return found

    def start(self):
        p = subprocess.Popen([str(TOOL), "--heartbeat", "20s", "--interval", "0.1s"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=dict(os.environ))
        raw = b""
        while not raw.endswith(b"\n"):
            byte = os.read(p.stdout.fileno(), 1)
            assert byte, p.stderr.read()
            raw += byte
        return p

    @staticmethod
    def finish(p):
        out, _err = p.communicate(timeout=15)
        return p.returncode, out.decode().splitlines()


@pytest.fixture
def fl(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)
    for d in ("state/handoff-staging", "state/slot", "requests/" + HUB, "requests/" + ALPHA, "requests/" + BETA,
              "transcripts", "pids"):
        (tmp_path / d).mkdir(parents=True)
    env = {"FLEET_STATE": str(f.state), "FLEET_REQUESTS": str(f.requests), "FLEET_SLOT_STATE": str(f.state / "slot"),
           "FLEET_CANONICALS_CONFIG": str(tmp_path / "config"), "FLEET_DECL_CMD": str(tmp_path / "decl"),
           "FLEET_TRANSCRIPT_DIR": str(tmp_path / "transcripts"), "FLEET_PID_RECORD_DIR": str(tmp_path / "pids"),
           "FLEET_CLAUDE_CMD": "false", "FLEET_IDLE_NOW": str(T0), "TZ": "UTC", "FLEET_SLOT_AS": HUB,
           "XDG_STATE_HOME": str(tmp_path / "xdg"), "XDG_RUNTIME_DIR": str(tmp_path / "run"),
           "FLEET_WAIT_NTFY_CMD": str(BIN / "executable_ntfy-inbox")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    f.decl({"hub": "director"})
    f.config()
    return f


NO_REASON = "event seat-idle alpha-canonical idle 20m, NO REASON"


# ---- the three wakes -----------------------------------------------------------------------------

@pytest.mark.parametrize("age,lines", [(1199, []), (1200, [NO_REASON])])
def test_a_seat_idle_20_minutes_with_no_reason_wakes(fl, age, lines):
    fl.snapshot(alpha=spell("idle", age))
    assert fl.woken() == lines


@pytest.mark.parametrize("age,lines", [
    (299, []), (300, ["event seat-blocked alpha-canonical blocked 5m: waits for permission prompt"])])
def test_a_seat_blocked_5_minutes_wakes_with_what_it_waits_for(fl, age, lines):
    fl.snapshot(alpha=spell("blocked", age, waitingFor="permission prompt"))
    assert fl.woken() == lines


def test_a_reason_that_counts_keeps_the_seat_from_waking(fl):
    fl.reason()
    fl.snapshot(alpha=spell("idle", 1800))
    assert fl.woken() == []


def test_a_reason_whose_time_has_passed_wakes_before_the_idle_limit(fl):
    fl.reason(look="-10m")
    fl.snapshot(alpha=spell("idle", 60))
    assert fl.woken() == ["event seat-idle alpha-canonical idle 1m: its reason ended (its time has passed); "
                          "it waited for the answer on the fixture page"]


def test_a_reason_whose_event_has_happened_wakes(fl):
    sid = fl.stop("tool:fixture")
    fl.reason(event="stop-ended:" + sid)
    fl.snapshot(alpha=spell("idle", 60))
    assert fl.woken() == []
    fl.tool("fleet-stop", "end", sid, "--as", ALPHA)
    fl.snapshot(alpha=spell("idle", 60))
    assert fl.woken() == ["event seat-idle alpha-canonical idle 1m: its reason ended (its event has happened: "
                          "stop-ended:%s); it waited for the answer on the fixture page" % sid]


@pytest.mark.parametrize("more", [{"workingSince": T0 - 2000},
                                  {"sessionIds": ["s-2"], "activitySessionId": "s-2"}])
def test_an_ended_reason_of_an_earlier_spell_is_not_reported(fl, more):
    """The reason's time has passed, but the seat has worked, or has a new session, since it was
    written: the spell has no reason, and waits for the idle limit as any such spell does."""
    fl.reason(look="-10m", CLAUDE_CODE_SESSION_ID="s-1")
    fl.snapshot(alpha=spell("idle", 60, **more))
    assert fl.woken() == []
    fl.snapshot(alpha=spell("idle", 1200, **more))
    assert fl.woken() == [NO_REASON]


# ---- once for each spell -------------------------------------------------------------------------

def test_a_spell_wakes_once_across_waits_and_a_new_spell_wakes_again(fl):
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []
    fl.snapshot(alpha=spell("idle", 1500))                  # another start: another spell
    assert fl.woken() == ["event seat-idle alpha-canonical idle 25m, NO REASON"]
    fl.snapshot(alpha=spell("idle", 1500, session="s-2"))   # another session: another spell
    assert fl.woken() == ["event seat-idle alpha-canonical idle 25m, NO REASON"]


def test_a_spell_wakes_once_more_when_its_reason_ends_and_no_more(fl):
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]
    fl.reason(look="-10m")
    fl.snapshot(alpha=spell("idle", 1200))
    assert [x.split(" (")[0] for x in fl.woken()] == ["event seat-idle alpha-canonical idle 20m: its reason ended"]
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []


def test_a_blocked_spell_is_said_once(fl):
    fl.snapshot(alpha=spell("blocked", 600))
    assert len(fl.woken()) == 1
    fl.snapshot(alpha=spell("blocked", 600))
    assert fl.woken() == []


def test_at_the_marks_limit_the_snapshots_own_seats_are_kept_first(fl):
    """The marks of seats that are gone sort before the present seat's name."""
    fl.mark().write_text(json.dumps({"seats": {"a%03d" % i: ["s-1", 1, ["spell"]] for i in range(200)}}))
    fl.snapshot(**{"zulu": spell("idle", 1200)})
    assert len(fl.woken()) == 1
    fl.snapshot(**{"zulu": spell("idle", 1200)})
    assert fl.woken() == []
    assert len(json.loads(fl.mark().read_text())["seats"]) == 200


def test_the_mark_is_a_file_of_its_own_in_the_waiting_seats_folder(fl):
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]
    assert fl.mark().is_file()
    assert "alpha-canonical" not in (fl.requests / HUB / "park-marks.json").read_text()
    assert not (fl.requests / ALPHA / "idle-marks.json").exists()


def plant(path, kind, tmp):
    if kind == "garbage":
        path.write_bytes(b"\x00{[" * 100)
    elif kind == "deep":
        path.write_text("[" * 100000)
    elif kind == "huge":
        path.write_text(json.dumps({"seats": {"x%d" % i: ["s", 1, []] for i in range(100000)}}))
    elif kind == "wrong-shape":
        path.write_text(json.dumps({"seats": {ALPHA: 7, BETA: ["s-1", "x", "spell"]}}))
    elif kind == "directory":
        (path / "inside").mkdir(parents=True)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "link":
        (tmp / "elsewhere").write_text("kept")
        path.symlink_to(tmp / "elsewhere")


@pytest.mark.parametrize("kind", ["missing", "garbage", "deep", "huge", "wrong-shape", "directory", "fifo", "link"])
def test_a_damaged_planted_or_missing_mark_costs_one_extra_wake_at_most(fl, kind):
    plant(fl.mark(), kind, fl.tmp)
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []
    if kind == "link":
        assert (fl.tmp / "elsewhere").read_text() == "kept"


def test_the_mark_does_not_grow_without_limit(fl):
    for round_ in range(3):
        fl.snapshot(**{"n%d-%d" % (round_, i): spell("idle", 1200) for i in range(150)})
        assert len(fl.woken()) == 150
    assert len(json.loads(fl.mark().read_text())["seats"]) <= 200 and fl.mark().stat().st_size < 64 * 1024


def test_with_no_folder_for_a_mark_the_start_says_but_does_not_wake(fl):
    """No mark can be kept, so a wake at the start would repeat on every re-arm. The seats already due
    are said in the output; a spell that passes its limit during the wait still wakes it."""
    for f in (fl.requests / HUB).iterdir():
        f.unlink()
    (fl.requests / HUB).rmdir()
    fl.snapshot(alpha=spell("idle", 1200))
    rc, lines, header, _err = fl.wait()
    assert (rc, lines) == (1, ["note seat-idle alpha-canonical idle 20m, NO REASON", "no change"])
    assert "no mark can be kept" in header, header
    p = fl.start()
    time.sleep(0.3)
    fl.snapshot(alpha=spell("idle", 1200), beta=spell("idle", 1200))
    rc, lines = fl.finish(p)
    assert (rc, lines[-1]) == (0, "event seat-idle beta-canonical idle 20m, NO REASON"), lines


# ---- at the start, and during a wait -------------------------------------------------------------

def test_a_spell_from_before_the_wait_wakes_it_at_once(fl):
    fl.snapshot(alpha=spell("idle", 1200))
    began = time.monotonic()
    rc, lines, header, _err = fl.wait("--heartbeat", "30s", "--interval", "20s")
    assert (rc, lines) == (0, [NO_REASON]) and "idle seats watched" in header, (lines, header)
    assert time.monotonic() - began < 15, "it waited for the first poll"


def test_a_spell_that_passes_its_limit_during_the_wait_wakes_it(fl):
    fl.snapshot(alpha=spell("idle", 60))
    p = fl.start()
    time.sleep(0.3)
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.finish(p) == (0, [NO_REASON])


def test_an_events_source_is_read_only_when_the_snapshot_changes(fl):
    sid = fl.stop("tool:fixture")
    fl.reason(event="stop-ended:" + sid)
    fl.snapshot(alpha=spell("idle", 60))
    p = fl.start()
    time.sleep(0.3)
    fl.tool("fleet-stop", "end", sid, "--as", ALPHA)
    time.sleep(1)
    assert p.poll() is None, "it woke with the snapshot unchanged"
    fl.snapshot(alpha=spell("idle", 60))
    rc, lines = fl.finish(p)
    assert rc == 0 and "its event has happened" in lines[-1], lines


def test_each_event_source_is_read_once_for_all_the_seats(fl):
    reads = fl.tmp / "reads"
    stub = fl.tmp / "asks-stub"
    stub.write_text("def state():\n    with open(%r, 'a') as fh:\n        fh.write('read\\n')\n"
                    "    return {'Q1': {}, 'Q2': {}}, {}, None\n" % str(reads))
    fl.mp.setenv("FLEET_ASKS_TOOL", str(stub))
    fl.reason(seat=ALPHA, event="answered:Q1")
    fl.reason(seat=BETA, event="answered:Q2")
    reads.write_text("")
    fl.snapshot(alpha=spell("idle", 1800), beta=spell("idle", 1800))
    assert fl.woken() == []
    assert reads.read_text() == "read\n"


# ---- who is told, and the limits -----------------------------------------------------------------

def test_another_seats_wait_is_as_it_was(fl):
    fl.mp.setenv("FLEET_SLOT_AS", BETA)
    fl.snapshot(alpha=spell("idle", 5000))
    rc, lines, header, _err = fl.wait()
    assert (rc, lines) == (1, ["no change"]) and "idle" not in header, (lines, header)
    assert not (fl.requests / BETA / "idle-marks.json").exists()


def test_by_default_the_seat_the_fleet_record_names_director_is_told(fl):
    fl.decl({"beta": "director"})
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []
    fl.mp.setenv("FLEET_SLOT_AS", BETA)
    assert fl.woken() == [NO_REASON]


def test_with_no_director_in_the_record_the_default_name_is_told(fl):
    fl.decl({})
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]


@pytest.mark.parametrize("value,told", [("beta-canonical gamma-canonical", [BETA]), ("", [])])
def test_a_key_names_the_seats_that_are_told(fl, value, told):
    fl.config("idle-wake-seats = " + value)
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []                                 # the director is not named
    for seat in told:
        fl.mp.setenv("FLEET_SLOT_AS", seat)
        assert fl.woken() == [NO_REASON]


@pytest.mark.parametrize("key,activity,line", [
    ("idle-wake-minutes", "idle", "event seat-idle alpha-canonical idle 2m, NO REASON"),
    ("blocked-wake-minutes", "blocked", "event seat-blocked alpha-canonical blocked 2m: waits for (not recorded)")])
def test_each_limit_is_a_key(fl, key, activity, line):
    fl.config(key + " = 2")
    fl.snapshot(alpha=spell(activity, 119))
    assert fl.woken() == []
    fl.snapshot(alpha=spell(activity, 120))
    assert fl.woken() == [line]


# ---- what never wakes it -------------------------------------------------------------------------

@pytest.mark.parametrize("entry", [
    spell("working", 5000), spell("tasks", 5000), spell("unknown", 5000),
    dict(spell("idle", 5000), state="dead"), dict(spell("blocked", 5000), state="unknown"),
    dict(spell("idle", 5000), activitySince="x")], ids=["working", "tasks", "unknown", "dead", "not-live", "no-time"])
def test_only_a_live_idle_or_blocked_seat_wakes(fl, entry):
    fl.snapshot(alpha=entry, beta=spell("idle", 1200))
    assert fl.woken() == ["event seat-idle beta-canonical idle 20m, NO REASON"]


def test_the_waiting_seat_itself_never_wakes_it(fl):
    fl.snapshot(director=spell("idle", 5000), beta=spell("idle", 1200))
    assert fl.woken() == ["event seat-idle beta-canonical idle 20m, NO REASON"]


def test_the_seat_that_holds_the_presence_mark_never_wakes_it_while_it_does(fl):
    presence = fl.requests / HUB / "presence.jsonl"
    presence.write_text(json.dumps({"verb": "set", "name": ALPHA, "time": T0 - 60}) + "\n")
    both = {"alpha": spell("idle", 1200), "beta": spell("idle", 1200)}
    fl.snapshot(**both)
    assert fl.woken() == ["event seat-idle beta-canonical idle 20m, NO REASON"]
    presence.write_text(json.dumps({"verb": "clear", "name": ALPHA, "time": T0 - 30}) + "\n")
    fl.snapshot(**both)
    assert fl.woken() == [NO_REASON]                        # not marked while it was held


def test_the_presence_mark_is_sought_among_all_seats_not_only_the_due(fl):
    """Alpha is due and was marked first; beta, which is at work, was marked later and holds the mark."""
    presence = fl.requests / HUB / "presence.jsonl"
    presence.write_text("".join(json.dumps({"verb": "set", "name": n, "time": T0 - age}) + "\n"
                                for n, age in ((ALPHA, 300), (BETA, 60))))
    fl.snapshot(alpha=spell("idle", 1200), beta=spell("working", 60))
    assert fl.woken() == [NO_REASON]


@pytest.mark.parametrize("covers,lines", [
    ("all", []), ("repo:alpha", ["event seat-idle beta-canonical idle 20m, NO REASON"]),
    ("tool:alpha", [NO_REASON, "event seat-idle beta-canonical idle 20m, NO REASON"]),
    ("repo:ALPHA", ["event seat-idle beta-canonical idle 20m, NO REASON"])])
def test_a_seat_a_stop_covers_never_wakes_it(fl, covers, lines):
    fl.stop(covers)
    fl.snapshot(alpha=spell("idle", 1200), beta=spell("idle", 1200))
    assert fl.woken() == lines


def test_no_transcript_is_read_when_a_stop_leaves_no_seat(fl):
    """A `repo:` stop can stay on for hours, and the presence mark is read from every seat's transcript.
    The transcript here is a FIFO: a wait that opened it would hang."""
    fl.stop("repo:alpha")
    (fl.tmp / "transcripts" / "p").mkdir()
    os.mkfifo(fl.tmp / "transcripts" / "p" / "s-1.jsonl")
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == []


@pytest.mark.parametrize("broken", ["stops", "presence"])
def test_an_unread_record_of_stops_or_presence_mark_still_wakes(fl, broken):
    """A missed idle seat is worse than one extra wake."""
    if broken == "stops":
        fl.stop("all")
        fl.mp.setenv("FLEET_STOP_TOOL", str(fl.tmp / "broken-stop"))
        (fl.tmp / "broken-stop").write_text("def entries():\n    raise OSError('unread')\n")
        fl.config("idle-wake-seats = " + HUB)
    else:
        (fl.requests / HUB / "presence.jsonl").write_bytes(b"\xff\x00 not a record\n")
    fl.snapshot(alpha=spell("idle", 1200))
    assert fl.woken() == [NO_REASON]


# ---- a stale or missing snapshot -----------------------------------------------------------------

@pytest.mark.parametrize("how", ["current", "stale", "missing", "unreadable"])
def test_the_first_line_says_idle_seats_are_watched_only_when_a_snapshot_can_be_read(fl, how):
    if how == "unreadable":
        (fl.state / "sessions.json").write_text("{not json")
    elif how != "missing":
        fl.snapshot(taken=int(time.time()) - (101 if how == "stale" else 0), alpha=spell("working", 5))
    header = fl.wait()[2]
    assert ("idle seats watched" in header) is (how == "current"), header
    assert ("no current snapshot can be read" in header) is (how != "current"), header


@pytest.mark.parametrize("how", ["stale", "missing", "no-time"])
def test_a_stale_or_missing_snapshot_gives_no_seat_line(fl, how):
    if how != "missing":
        fl.snapshot(taken=T0 - 101, alpha=spell("idle", 5000), beta=spell("blocked", 5000))
    if how == "no-time":
        doc = json.loads((fl.state / "sessions.json").read_text())
        del doc["takenAt"]
        (fl.state / "sessions.json").write_text(json.dumps(doc))
    _rc, lines, _header, err = fl.wait()
    assert not [x for x in lines if " seat-idle " in x or " seat-blocked " in x], lines
    assert "could not be worked out" not in err, err


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
