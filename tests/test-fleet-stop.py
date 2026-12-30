#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `fleet-stop`, the record of stops and holds (home/private_dot_local/bin/executable_fleet-stop).

Run: python3 tests/apply-suites.py run suite-fleet-stop
 or: uv run --script tests/test-fleet-stop.py [-k <pattern>]

Every case runs the real tool as a process against a scratch $FLEET_REQUESTS (never the real one), with
no session id unless the case plants one. What it must do, each check seen to fail against a deliberate
break of the tool:
  * each writer appends to its own <seat>/stops.jsonl only, and nothing is rewritten;
  * the writer is the calling session's name, `--as` cannot contradict it, and with neither it refuses;
  * a stop on `all` counts only from the director, `jeremy`, or a record saying Jeremy was told;
  * who may end what: the starter, the director for its own stop, Jeremy; only Jeremy ends `all`;
  * a hold ends by itself at its time; `check` exits 1 for covered, 0 for clear, 2 for a usage error;
  * `PAUSED` is Jeremy's stop on everything, shown and counted, and never written or removed.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-stop"
QUEUE = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-canonicals-queue"
DIRECTOR = "director-canonical"
T0 = 1_800_000_000  # the fixed "now" of the cases that need a clock

# Stands for `fleet-decl --values-keyed`, answering from the fixture's record.
DECL_STUB = """import sys
from pathlib import Path
here = Path(__file__).resolve().parent
rc = here / "record.rc"
if rc.exists():
    sys.exit(int(rc.read_text()))
rows = [r for r in (here / "record.tsv").read_text().splitlines() if r.split(chr(9))[0] in sys.argv[2:]]
print(chr(10).join(rows))
sys.exit(0 if rows else 1)
"""


class Fleet:
    def __init__(self, root: Path):
        self.root = root
        self.req = root / "requests"
        self.req.mkdir()
        self.run_dir = root / "run"
        (self.run_dir / "claude-usage").mkdir(parents=True)
        self.now = None
        (root / "decl.py").write_text(DECL_STUB)
        self.record(DIRECTOR)

    def record(self, *directors, repos=("alpha", "a", "b", "proj")):
        """The fleet record: these seats have the director role, and it names these repositories."""
        rows = []
        for i, seat in enumerate(directors):
            rows += [f"canonical\tlead{i}\t{seat}", f"canonicalRole\tlead{i}\tdirector"]
        rows += [f"path\t{r}\twork/{r}" for r in repos]
        (self.root / "record.tsv").write_text("".join(r + "\n" for r in rows))

    def env(self, session=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "FLEET_"))}
        env.update(FLEET_REQUESTS=str(self.req), XDG_RUNTIME_DIR=str(self.run_dir), HOME=str(self.root),
                   FLEET_QUEUE_TOOL=str(QUEUE), FLEET_STATE=str(self.root / "state"),
                   FLEET_CANONICALS_CONFIG=str(self.root / "no-config"),
                   FLEET_DECL_CMD=f"{sys.executable} {self.root / 'decl.py'}")
        if self.now is not None:
            env["FLEET_STOP_NOW"] = str(self.now)
        if session:
            sid = "sid-" + session
            (self.run_dir / "claude-usage" / f"{sid}.json").write_text(json.dumps({"session_name": session}))
            env["CLAUDE_CODE_SESSION_ID"] = sid
        return env

    def run(self, *args, session=None, as_=None):
        argv = [sys.executable, str(TOOL), *args]
        if as_:
            argv += ["--as", as_]
        return subprocess.run(argv, env=self.env(session), capture_output=True, text=True, timeout=60)

    def as_seat(self, seat, *args):
        """Run as SEAT the way a seat does: inside a named session."""
        return self.run(*args, session=seat)

    def as_terminal(self, who, *args):
        """Run from a terminal, outside any session, saying who with --as."""
        return self.run(*args, as_=who)

    def snapshot(self, seats, age=0, text=None):
        """The session snapshot the runner writes: each seat's state, taken AGE seconds ago."""
        (self.root / "state").mkdir(exist_ok=True)
        taken = (self.now or int(time.time())) - age
        (self.root / "state" / "sessions.json").write_text(text if text is not None else json.dumps(
            {"version": 1, "takenAt": taken, "seats": {n: {"state": s} for n, s in seats.items()}}))

    def file(self, seat):
        return self.req / seat / "stops.jsonl"

    def lines(self, seat):
        f = self.file(seat)
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def plant(self, seat, rec):
        (self.req / seat).mkdir(exist_ok=True)
        with self.file(seat).open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def start(self, seat, covers, why="because", *extra):
        r = self.as_seat(seat, "start", "--covers", covers, "--why", why, *extra)
        assert r.returncode == 0, r.stderr
        return r.stdout.split()[0]


@pytest.fixture
def fleet(tmp_path):
    return Fleet(tmp_path)


# ---- start, records, identity ----------------------------------------------------------------

def test_start_appends_to_own_folder_only_and_check_sees_it(fleet):
    sid = fleet.start("dotfiles-canonical", "repo:alpha", "a broken hook")
    assert [p.name for p in fleet.req.iterdir()] == ["dotfiles-canonical"]
    rec = fleet.lines("dotfiles-canonical")[0]
    assert rec["id"] == sid and rec["kind"] == "stop" and rec["covers"] == "repo:alpha"
    assert rec["by"] == "dotfiles-canonical" and rec["why"] == "a broken hook"
    assert isinstance(rec["time"], int) and rec["at"].endswith("Z")
    r = fleet.run("check", "--repo", "alpha")
    assert r.returncode == 1 and sid in r.stdout and "a broken hook" in r.stdout
    assert fleet.run("check", "--repo", "beta").returncode == 0
    assert fleet.run("check", "--tool", "alpha").returncode == 0  # a repo stop does not cover a tool of that name
    assert fleet.run("check", "--repo", "beta").stdout == ""


def test_records_are_appended_never_rewritten(fleet):
    fleet.start("s1", "repo:a")
    first = fleet.file("s1").read_bytes()
    i2 = fleet.start("s1", "repo:b")
    assert fleet.file("s1").read_bytes().startswith(first)
    assert len(fleet.lines("s1")) == 2
    assert fleet.as_seat("s1", "end", i2).returncode == 0
    assert fleet.file("s1").read_bytes().startswith(first)
    assert len(fleet.lines("s1")) == 3


def test_identity_is_the_session_name_and_as_cannot_contradict_it(fleet):
    r = fleet.run("start", "--covers", "repo:a", "--why", "x", "--as", "other-seat", session="mine")
    assert r.returncode != 0 and "mine" in r.stderr
    assert not list(fleet.req.glob("*/stops.jsonl"))
    ok = fleet.run("start", "--covers", "repo:a", "--why", "x", "--as", "mine", session="mine")
    assert ok.returncode == 0 and fleet.lines("mine")


def test_no_session_and_no_as_is_refused_and_as_must_be_a_plain_name(fleet):
    r = fleet.run("start", "--covers", "repo:a", "--why", "x")
    assert r.returncode != 0 and "--as" in r.stderr and not list(fleet.req.glob("*/stops.jsonl"))
    r = fleet.run("start", "--covers", "repo:a", "--why", "x", "--as", "../evil")
    assert r.returncode != 0 and not list(fleet.req.iterdir())


@pytest.mark.parametrize("covers", ["repo:", "thing", "repo:a/b", "tool:", "all:x", ""])
def test_covers_must_be_a_known_shape(fleet, covers):
    r = fleet.as_seat("s1", "start", "--covers", covers, "--why", "x")
    assert r.returncode != 0 and not list(fleet.req.glob("*/stops.jsonl"))


def test_why_is_required(fleet):
    r = fleet.as_seat("s1", "start", "--covers", "repo:a", "--why", "  ")
    assert r.returncode != 0 and not list(fleet.req.glob("*/stops.jsonl"))


# ---- a stop on everything --------------------------------------------------------------------

def test_all_from_a_plain_seat_is_refused_and_writes_nothing(fleet):
    r = fleet.as_seat("s1", "start", "--covers", "all", "--why", "x")
    assert r.returncode == 1 and "--told-jeremy" in r.stderr
    assert not list(fleet.req.glob("*/stops.jsonl"))
    assert fleet.run("check", "--repo", "a").returncode == 0


@pytest.mark.parametrize("who,extra", [(DIRECTOR, ()), ("s1", ("--told-jeremy",))])
def test_all_counts_from_director_or_with_told_jeremy(fleet, who, extra):
    sid = fleet.start(who, "all", "everything is wrong", *extra)
    for a in (("--repo", "x"), ("--tool", "y"), ("--tool", "y", "--repo", "x")):
        r = fleet.run("check", *a)
        assert r.returncode == 1 and sid in r.stdout


def test_all_counts_from_jeremys_folder(fleet):
    r = fleet.as_terminal("jeremy", "start", "--covers", "all", "--why", "hold on")
    assert r.returncode == 0 and fleet.lines("jeremy")
    assert fleet.run("check", "--tool", "ci").returncode == 1


def test_a_hand_planted_all_that_does_not_count_is_ignored_but_shown_in_past(fleet):
    fleet.plant("s1", {"kind": "stop", "id": "p1", "time": T0, "at": "x", "by": "s1", "covers": "all",
                       "why": "planted", "told_jeremy": False})
    assert fleet.run("check", "--repo", "a").returncode == 0
    listed = fleet.run("list").stdout
    assert "p1" in listed and "not counted: s1 is not the director" in listed
    past = fleet.run("list", "--past").stdout
    assert "p1" in past and "not counted" in past


def test_a_record_whose_by_is_not_its_folder_is_ignored(fleet):
    fleet.plant("s1", {"kind": "stop", "id": "f1", "time": T0, "at": "x", "by": DIRECTOR, "covers": "all",
                       "why": "forged", "told_jeremy": False})
    assert fleet.run("check", "--repo", "a").returncode == 0


# ---- who may end what ------------------------------------------------------------------------

def test_the_starter_ends_its_own_stop_in_its_own_folder(fleet):
    sid = fleet.start("s1", "repo:a")
    r = fleet.as_seat("s1", "end", sid)
    assert r.returncode == 0
    end = fleet.lines("s1")[-1]
    assert end["kind"] == "end" and end["stop"] == sid and end["by"] == "s1"
    assert fleet.run("check", "--repo", "a").returncode == 0
    assert sid not in fleet.run("list").stdout
    past = fleet.run("list", "--past").stdout
    assert sid in past and "ended" in past and "s1" in past


def test_another_seat_may_not_end_it(fleet):
    sid = fleet.start("s1", "repo:a")
    r = fleet.as_seat("s2", "end", sid)
    assert r.returncode == 1 and not fleet.file("s2").exists()
    assert fleet.run("check", "--repo", "a").returncode == 1


def test_the_director_ends_its_own_but_not_a_seats(fleet):
    mine = fleet.start(DIRECTOR, "tool:ci")
    theirs = fleet.start("s1", "repo:a")
    assert fleet.as_seat(DIRECTOR, "end", theirs).returncode == 1
    assert fleet.run("check", "--repo", "a").returncode == 1
    assert fleet.as_seat(DIRECTOR, "end", mine).returncode == 0
    assert fleet.run("check", "--tool", "ci").returncode == 0


def test_jeremy_ends_any_stop(fleet):
    sid = fleet.start("s1", "repo:a")
    assert fleet.as_terminal("jeremy", "end", sid).returncode == 0
    assert fleet.lines("jeremy")[-1]["stop"] == sid
    assert fleet.run("check", "--repo", "a").returncode == 0


def test_only_jeremy_ends_a_stop_on_all(fleet):
    sid = fleet.start(DIRECTOR, "all")
    assert fleet.as_seat(DIRECTOR, "end", sid).returncode == 1
    assert fleet.run("check", "--repo", "a").returncode == 1
    sid2 = fleet.start("s1", "all", "x", "--told-jeremy")
    assert fleet.as_seat("s1", "end", sid2).returncode == 1
    assert fleet.as_terminal("jeremy", "end", sid).returncode == 0
    assert fleet.as_terminal("jeremy", "end", sid2).returncode == 0
    assert fleet.run("check", "--repo", "a").returncode == 0


def test_a_forged_end_in_the_wrong_folder_ends_nothing(fleet):
    sid = fleet.start("s1", "repo:a")
    fleet.plant("s2", {"kind": "end", "id": "e1", "stop": sid, "time": T0, "at": "x", "by": "s2"})
    fleet.plant("s1", {"kind": "end", "id": "e2", "stop": sid, "time": T0, "at": "x", "by": "jeremy"})
    assert fleet.run("check", "--repo", "a").returncode == 1


def test_ending_an_unknown_or_already_ended_stop_is_an_error(fleet):
    assert fleet.as_seat("s1", "end", "nope").returncode == 2
    sid = fleet.start("s1", "repo:a")
    assert fleet.as_seat("s1", "end", sid).returncode == 0
    r = fleet.as_seat("s1", "end", sid)
    assert r.returncode == 2 and "already" in r.stderr


def test_the_seat_that_asked_for_a_stop_may_end_it_and_so_may_the_starter(fleet):
    asked = fleet.start(DIRECTOR, "repo:a", "asked for", "--asked-by", "s1")
    assert fleet.lines(DIRECTOR)[0]["asked_by"] == "s1"
    assert "asked by s1" in fleet.run("list").stdout
    assert fleet.as_seat("s2", "end", asked).returncode == 1 and not fleet.file("s2").exists()
    r = fleet.as_seat("s1", "end", asked)
    assert r.returncode == 0, r.stderr
    assert fleet.run("check", "--repo", "a").returncode == 0
    mine = fleet.start(DIRECTOR, "repo:b", "asked for", "--asked-by", "s1")
    assert fleet.as_seat(DIRECTOR, "end", mine).returncode == 0


def test_the_asker_of_a_stop_on_all_may_not_end_it(fleet):
    sid = fleet.start(DIRECTOR, "all", "x", "--asked-by", "s1")
    r = fleet.as_seat("s1", "end", sid)
    assert r.returncode == 1 and "only Jeremy" in r.stderr
    assert fleet.run("check", "--repo", "a").returncode == 1


def test_asked_by_must_be_a_plain_name_and_the_help_says_who_may_end(fleet):
    r = fleet.as_seat("s1", "start", "--covers", "repo:a", "--why", "x", "--asked-by", "../s2")
    assert r.returncode == 2 and not fleet.file("s1").exists()
    help_ = " ".join(fleet.run("--help").stdout.split())
    assert "--asked-by <seat>" in help_
    assert "the seat named by --asked-by" in help_


@pytest.mark.parametrize("bad", [{"kind": "end", "id": "m1", "stop": [1]}, {"kind": "stop", "id": "m2", "covers": "all", "at": 5},
                                 {"kind": "hold", "id": "m3", "covers": "tool:ci", "until": 10 ** 30}],
                         ids=["stop-not-a-name", "at-not-text", "until-past-any-clock"])
def test_a_record_with_a_field_of_the_wrong_shape_crashes_no_reader(fleet, bad):
    fleet.plant("s1", dict(bad, by="s1"))
    # A hold with no usable time cannot be read as a hold, so the record is not clear.
    status = 2 if bad["kind"] == "hold" else 0
    for verb in (("list", "--past"), ("check", "--repo", "a")):
        r = fleet.run(*verb)
        assert r.returncode == status and "Traceback" not in r.stderr, (r.returncode, r.stderr[-300:])


# ---- who to tell -----------------------------------------------------------------------------

START = ("start", "--covers", "repo:a", "--why", "x")
HOLD = ("hold", "--tool", "ci", "--until", "+1h", "--why", "x")


@pytest.mark.parametrize("verb", [START, HOLD], ids=["start", "hold"])
def test_a_stop_and_a_hold_print_every_running_seat_and_who_sends_the_message(fleet, verb):
    fleet.snapshot({"alpha": "live", "beta": "dead", "gamma": "live", "delta": "unknown", "eps": "stopped",
                    "bad name\n": "live"})
    r = fleet.as_seat("alpha", *verb)
    assert r.returncode == 0, r.stderr
    after = r.stdout.splitlines()[1:]
    assert [ln.strip() for ln in after if ln.startswith("  ")] == ["alpha", "gamma", "delta"], r.stdout
    assert "beta" not in r.stdout and "eps" not in r.stdout and "bad name" not in r.stdout
    assert "may be running" in r.stdout
    assert "Whoever starts the stop or hold sends the message to each running seat that it reaches" in r.stdout
    assert "cannot be read" not in r.stdout


@pytest.mark.parametrize("how", ["none", "stale", "garbage", "no-seats"])
def test_with_no_readable_list_of_seats_it_says_so_and_still_records(fleet, how):
    if how == "stale":
        fleet.snapshot({"alpha": "live"}, age=3600)
    elif how == "garbage":
        fleet.snapshot({}, text="{not json")
    elif how == "no-seats":
        fleet.snapshot({}, text=json.dumps({"takenAt": int(time.time())}))
    for verb in (START, HOLD):
        r = fleet.as_seat("s1", *verb)
        assert r.returncode == 0, r.stderr
        assert "which seats run cannot be read" in r.stdout and "alpha" not in r.stdout, r.stdout
        assert "Whoever starts the stop or hold sends the message" in r.stdout
    assert [rec["kind"] for rec in fleet.lines("s1")] == ["stop", "hold"]


# ---- holds -----------------------------------------------------------------------------------

def test_a_hold_covers_its_tool_until_its_time_then_stops_by_itself(fleet):
    fleet.now = T0
    r = fleet.as_seat("ci-keeper", "hold", "--tool", "ci", "--until", str(T0 + 3600), "--why", "update")
    assert r.returncode == 0
    hid = r.stdout.split()[0]
    assert fleet.lines("ci-keeper")[0]["kind"] == "hold"
    c = fleet.run("check", "--tool", "ci")
    assert c.returncode == 1 and hid in c.stdout and "update" in c.stdout
    assert fleet.run("check", "--tool", "other").returncode == 0
    assert fleet.run("check", "--repo", "ci").returncode == 0
    fleet.now = T0 + 3599
    assert fleet.run("check", "--tool", "ci").returncode == 1
    fleet.now = T0 + 3600
    assert fleet.run("check", "--tool", "ci").returncode == 0
    assert hid not in fleet.run("list").stdout
    past = fleet.run("list", "--past").stdout
    assert hid in past and "expired" in past


def test_hold_until_accepts_iso_and_relative_and_refuses_the_past(fleet):
    fleet.now = T0
    base = ["hold", "--tool", "ci", "--why", "u"]
    assert fleet.as_seat("k", *base, "--until", "+2h").returncode == 0
    assert fleet.lines("k")[-1]["until"] == T0 + 7200
    assert fleet.as_seat("k", *base, "--until", "2027-06-01T00:00:00Z").returncode == 0
    assert fleet.lines("k")[-1]["until"] == 1_811_808_000
    for bad in (str(T0 - 1), "+0m", "tomorrow-ish", "+3x"):
        assert fleet.as_seat("k", *base, "--until", bad).returncode != 0
    assert len(fleet.lines("k")) == 2


def test_a_hold_is_ended_early_by_its_keeper_or_jeremy_only(fleet):
    fleet.now = T0
    hid = fleet.as_seat("k", "hold", "--tool", "ci", "--until", "+1d", "--why", "u").stdout.split()[0]
    assert fleet.as_seat("s2", "end", hid).returncode == 1
    assert fleet.as_seat(DIRECTOR, "end", hid).returncode == 1
    assert fleet.run("check", "--tool", "ci").returncode == 1
    assert fleet.as_seat("k", "end", hid).returncode == 0
    assert fleet.run("check", "--tool", "ci").returncode == 0
    h2 = fleet.as_seat("k", "hold", "--tool", "ci", "--until", "+1d", "--why", "u").stdout.split()[0]
    assert fleet.as_terminal("jeremy", "end", h2).returncode == 0


# ---- check -----------------------------------------------------------------------------------

def test_check_takes_tool_and_repo_together_and_is_covered_if_either_is(fleet):
    fleet.start("s1", "repo:proj")
    fleet.start("s2", "tool:ci")
    both = ["check", "--tool", "ci", "--repo", "proj"]
    r = fleet.run(*both)
    assert r.returncode == 1 and "repo:proj" in r.stdout and "tool:ci" in r.stdout
    assert fleet.run("check", "--tool", "ci", "--repo", "other").returncode == 1
    assert fleet.run("check", "--tool", "lint", "--repo", "proj").returncode == 1
    assert fleet.run("check", "--tool", "lint", "--repo", "other").returncode == 0


def test_check_usage_errors_exit_2_not_1(fleet):
    for argv in (["check"], ["check", "--repo", "a/b"], ["check", "--tool", ""], ["bogus"], []):
        assert fleet.run(*argv).returncode == 2, argv


@pytest.mark.parametrize("line", [b"{not json", b"[1]", b"\xff\xfe", b'{"kind": "stop", "by": "s1"}'],
                         ids=["not-json", "not-an-object", "not-utf8", "stop-with-nothing"])
def test_a_line_that_cannot_be_read_is_said_and_never_reads_as_clear(fleet, line):
    sid = fleet.start("s1", "repo:a")
    with fleet.file("s1").open("ab") as f:
        f.write(line + b"\n\n")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and sid in r.stdout and "stops.jsonl:2 cannot be read" in r.stderr, r
    assert "s1 mends it, or Jeremy by hand where that seat isn't running" in r.stderr, r
    r = fleet.run("check", "--repo", "other")
    assert r.returncode == 2 and "stops.jsonl:2 cannot be read" in r.stderr, r
    r = fleet.run("list")
    assert r.returncode == 2 and sid in r.stdout and "cannot be read" in r.stderr, r
    # A stop can still be ended.
    assert fleet.as_seat("s1", "end", sid).returncode == 0


def test_a_torn_last_line_is_ended_before_the_next_record(fleet):
    (fleet.req / "s1").mkdir()
    fleet.file("s1").write_bytes(b'{"kind": "stop", "id": "half')
    sid = fleet.start("s1", "repo:a")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and sid in r.stdout and "stops.jsonl:1 cannot be read" in r.stderr, r


def test_a_line_separator_inside_a_reason_does_not_split_its_record(fleet):
    sid = fleet.start("s1", "repo:a", "one\u2028two")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and sid in r.stdout and "cannot be read" not in r.stderr, r


# ---- one id in two folders -------------------------------------------------------------------

def _second(sid, seat, **fields):
    rec = {"kind": "stop", "id": sid, "time": T0, "at": "x", "by": seat, "covers": "repo:a", "why": "second"}
    rec.update(fields)
    return rec


@pytest.mark.parametrize("fields", [{"kind": "hold", "covers": "tool:x", "until": T0 - 10},
                                    {"covers": "all"}, {"covers": "repo:other"}],
                         ids=["expired-hold", "not-counted", "other-cover"])
def test_a_second_record_with_the_same_id_never_hides_the_first(fleet, fields):
    sid = fleet.start("s1", "repo:a")
    fleet.plant("a0", _second(sid, "a0", **fields))        # a folder read before the first one's
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and sid in r.stdout and "DISPUTED" in r.stdout and "s1" in r.stdout, r
    assert "DISPUTED" in fleet.run("list").stdout


def test_a_second_record_ends_and_shortens_only_itself(fleet):
    fleet.now = T0
    hid = fleet.as_seat("s1", "hold", "--tool", "ci", "--until", "+2h", "--why", "u").stdout.split()[0]
    fleet.plant("a0", _second(hid, "a0", kind="hold", covers="tool:ci", until=T0 + 60))
    fleet.now = T0 + 120
    assert fleet.run("check", "--tool", "ci").returncode == 1, "a shorter hold shortens nothing"
    fleet.now = T0
    r = fleet.as_seat("a0", "end", hid)
    assert r.returncode == 0 and "stays on" in r.stdout, r
    r = fleet.run("check", "--tool", "ci")
    # Its own record is gone; the line that stays still names a0 as holding the id.
    assert r.returncode == 1 and "  by s1  " in r.stdout and "  by a0  " not in r.stdout, r
    assert fleet.as_seat("a0", "end", hid).returncode == 1, "its own copy is ended, and s1's is not its own"
    assert fleet.as_seat("s1", "end", hid).returncode == 0
    assert fleet.run("check", "--tool", "ci").returncode == 0


# ---- a missing record ------------------------------------------------------------------------

@pytest.mark.parametrize("verb", [("check", "--repo", "a"), ("list",)], ids=["check", "list"])
def test_a_named_folder_that_is_not_there_is_not_clear(fleet, verb):
    fleet.req.rmdir()
    r = fleet.run(*verb)
    assert r.returncode == 2 and "no such folder" in r.stderr, r


def test_a_machine_with_no_record_is_clear_and_says_so(fleet):
    env = fleet.env()
    del env["FLEET_REQUESTS"]
    env.pop("XDG_STATE_HOME", None)
    r = subprocess.run([sys.executable, str(TOOL), "check", "--repo", "a"], env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0 and r.stdout == "" and "no record of stops on this machine" in r.stderr, r


# ---- who the director is ---------------------------------------------------------------------

def test_the_director_is_the_seat_the_fleet_record_gives_the_role(fleet):
    fleet.record("boss-canonical")
    assert fleet.as_seat(DIRECTOR, "start", "--covers", "all", "--why", "x").returncode == 1
    sid = fleet.start("boss-canonical", "all")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and sid in r.stdout


def test_a_stop_on_all_that_the_role_has_moved_from_is_named_not_silent(fleet):
    sid = fleet.start(DIRECTOR, "all")
    fleet.record("boss-canonical")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 0 and r.stdout == "", r
    assert sid in r.stderr and "by " + DIRECTOR in r.stderr and "not counted: " in r.stderr, r
    r = fleet.run("list")
    assert r.returncode == 0 and sid in r.stdout and "not counted: " + DIRECTOR in r.stdout, r
    assert fleet.as_terminal("jeremy", "end", sid).returncode == 0
    assert sid not in fleet.run("check", "--repo", "a").stderr and sid not in fleet.run("list").stdout


def test_the_help_gives_the_step_for_a_moving_director_role(fleet):
    out = " ".join(fleet.run("--help").stdout.split())
    assert "isn't counted" in out


def test_no_variable_names_the_director(fleet, monkeypatch):
    env = dict(fleet.env("s1"), FLEET_STOP_DIRECTOR="s1")
    r = subprocess.run([sys.executable, str(TOOL), "start", "--covers", "all", "--why", "x"], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and not fleet.file("s1").exists(), r


def test_while_the_record_cannot_be_read_a_stop_on_all_counts_from_anyone(fleet):
    fleet.plant("s1", _second("p1", "s1", covers="all"))
    assert fleet.run("check", "--repo", "a").returncode == 0
    (fleet.root / "record.rc").write_text("2")
    assert fleet.run("check", "--repo", "a").returncode == 1
    r = fleet.as_seat(DIRECTOR, "start", "--covers", "all", "--why", "x")
    assert r.returncode == 1 and "cannot be read" in r.stderr, r
    assert fleet.as_seat(DIRECTOR, "start", "--covers", "all", "--why", "x", "--told-jeremy").returncode == 0


# ---- never 1 for a crash ---------------------------------------------------------------------

def test_a_lone_surrogate_is_escaped_not_a_crash(fleet):
    fleet.plant("s1", _second("u1", "s1", why="bad \ud800 text"))
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and "\\ud800" in r.stdout and "Traceback" not in r.stderr, r
    for verb in (("list",), ("list", "--json")):
        r = fleet.run(*verb)
        assert r.returncode == 0 and "u1" in r.stdout, r
    r = fleet.as_seat("s1", "start", "--covers", "repo:b", "--why", b"raw \xff byte")
    assert r.returncode == 0 and len(fleet.lines("s1")) == 2, r


@pytest.mark.parametrize("verb", [("check", "--repo", "a"), ("list",)], ids=["check", "list"])
def test_an_unexpected_error_ends_with_2(fleet, verb):
    fleet.now = "not-a-number"
    r = fleet.run(*verb)
    assert r.returncode == 2 and "unexpected error" in r.stderr, r


def test_a_stop_on_an_unknown_repository_is_recorded_with_a_warning(fleet):
    r = fleet.as_seat("s1", "start", "--covers", "repo:alpah", "--why", "x")  # codespell:ignore alpah
    assert r.returncode == 0 and "no such repository is known" in r.stderr, r
    assert fleet.run("check", "--repo", "alpah").returncode == 1  # codespell:ignore alpah
    r = fleet.as_seat("s1", "start", "--covers", "repo:alpha", "--why", "x")
    assert r.returncode == 0 and "warning" not in r.stderr, r


def test_an_unreadable_record_folder_is_a_read_error_not_clear(fleet):
    fleet.start("s1", "repo:a")
    shutil_target = fleet.req / "s1"
    shutil_target.chmod(0)
    try:
        if os.access(shutil_target, os.R_OK):
            pytest.skip("permissions not enforced (root)")
        assert fleet.run("check", "--repo", "a").returncode == 2
    finally:
        shutil_target.chmod(0o755)


# ---- PAUSED ----------------------------------------------------------------------------------

def test_paused_is_jeremys_stop_on_everything_and_is_never_touched(fleet):
    paused = fleet.req / "PAUSED"
    paused.write_text("pausing for the move\n")
    before = (paused.read_bytes(), paused.stat().st_mtime_ns)
    out = fleet.run("list").stdout
    assert "PAUSED" in out and "jeremy" in out and "all" in out and "pausing for the move" in out
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 1 and "PAUSED" in r.stdout
    assert fleet.run("check", "--tool", "ci").returncode == 1
    r = fleet.as_terminal("jeremy", "end", "PAUSED")
    assert r.returncode == 1 and "never removes" in r.stderr
    fleet.start("s1", "repo:a")
    fleet.as_seat("s1", "end", fleet.lines("s1")[0]["id"])
    assert (paused.read_bytes(), paused.stat().st_mtime_ns) == before
    assert not (fleet.req / "jeremy").exists()
    paused.unlink()
    assert fleet.run("check", "--repo", "a").returncode == 0 and "PAUSED" not in fleet.run("list").stdout


@pytest.mark.parametrize("data,why", [(b"maintenance\n", "maintenance"), (b"off \xff today\nmore\n", "off \ufffd today")],
                         ids=["text", "not-utf-8"])
def test_the_text_of_a_paused_file_is_shown_as_text(fleet, data, why):
    (fleet.req / "PAUSED").write_bytes(data)
    r = fleet.run("list", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)[0]["why"] == why
    for verb in (("list",), ("check", "--repo", "a")):
        r = fleet.run(*verb)
        assert r.stdout.splitlines()[0].endswith("  -- " + why), r


# ---- a damaged record never reads as clear ---------------------------------------------------

def _stop(**change):
    rec = {"kind": "stop", "id": "d1", "time": T0, "at": "x", "by": "s1", "covers": "repo:a", "why": "w"}
    rec.update(change)
    return {k: v for k, v in rec.items() if v is not None}


DAMAGED = {"no-kind": _stop(kind=None), "misspelled-kind": _stop(kind="stpo"),  # codespell:ignore stpo
           "newer-kind": _stop(kind="freeze"), "misspelled-kind-key": _stop(kind=None, knd="stop"),
           "no-by": _stop(by=None), "misspelled-by-key": _stop(by=None, bye="s1")}


def _refused(fleet, named, mender):
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 2 and named + " cannot be read" in r.stderr and mender in r.stderr, r
    r = fleet.run("list")
    assert r.returncode == 2 and named in r.stderr, r


@pytest.mark.parametrize("rec", DAMAGED.values(), ids=DAMAGED)
def test_a_line_with_no_usable_kind_or_writer_is_not_clear(fleet, rec):
    fleet.plant("s1", rec)
    _refused(fleet, f"{fleet.file('s1')}:1", "s1 mends it, or Jeremy by hand")


def test_a_record_folder_that_can_be_listed_but_not_entered_is_not_clear(fleet):
    fleet.start("s1", "repo:a")
    fleet.req.chmod(0o600)
    try:
        if os.access(fleet.req, os.X_OK):
            pytest.skip("permissions not enforced (root)")
        _refused(fleet, str(fleet.req), "Jeremy mends it by hand")
    finally:
        fleet.req.chmod(0o755)


@pytest.mark.parametrize("to", ["nowhere", "a-file", "a-folder"])
def test_any_link_under_a_seats_name_is_not_clear_and_jeremy_mends_it(fleet, tmp_path, to):
    """A seat's sandbox cannot replace a link in the root, so the seat is never told to."""
    (tmp_path / "a-file").write_text("")
    (tmp_path / "a-folder").mkdir()
    os.symlink(tmp_path / to, fleet.req / "x-canonical")
    _refused(fleet, str(fleet.req / "x-canonical"), "Jeremy mends it by hand")
    assert "x-canonical mends it" not in fleet.run("check", "--repo", "a").stderr


@pytest.mark.parametrize("linked", [False, True])
def test_the_runners_log_in_the_root_is_no_seats_folder(fleet, tmp_path, linked):
    log = tmp_path / "a-log" if linked else fleet.req / "audit.jsonl"
    log.write_text("{}\n")
    if linked:
        os.symlink(log, fleet.req / "audit.jsonl")
    r = fleet.run("check", "--repo", "a")
    assert r.returncode == 0 and "cannot be read" not in r.stderr, r


@pytest.mark.parametrize("until", [True, False])
def test_a_hold_until_a_boolean_is_not_clear(fleet, until):
    fleet.plant("s1", {"id": "h1", "kind": "hold", "by": "s1", "covers": "tool:ci", "until": until, "why": "w"})
    _refused(fleet, f"{fleet.file('s1')}:1", "s1 mends it, or Jeremy by hand")


# ---- names in any capitals -------------------------------------------------------------------

def test_a_stop_covers_its_name_in_any_capitals(fleet):
    sid = fleet.start("s1", "repo:a")
    hid = fleet.as_seat("s1", "hold", "--tool", "CI", "--until", "+1h", "--why", "u").stdout.split()[0]
    r = fleet.run("check", "--repo", "A")
    assert r.returncode == 1 and sid in r.stdout, r
    r = fleet.run("check", "--tool", "ci")
    assert r.returncode == 1 and hid in r.stdout, r
    r = fleet.as_seat("s1", "start", "--covers", "repo:Alpha", "--why", "x")
    assert r.returncode == 0 and "warning" not in r.stderr, r


# ---- list and help ---------------------------------------------------------------------------

def test_list_shows_what_is_on_and_json_is_parseable(fleet):
    fleet.now = T0
    a = fleet.start("s1", "repo:a", "one")
    h = fleet.as_seat("k", "hold", "--tool", "ci", "--until", "+1h", "--why", "two").stdout.split()[0]
    out = fleet.run("list").stdout
    assert a in out and h in out and "repo:a" in out and "tool:ci" in out and "s1" in out and "one" in out
    rows = json.loads(fleet.run("list", "--json").stdout)
    assert {r["id"] for r in rows} == {a, h}
    assert all({"id", "kind", "covers", "by", "why", "status"} <= set(r) for r in rows)
    assert fleet.run("list").returncode == 0
    (fleet.root / "e").mkdir()
    assert Fleet(fleet.root / "e").run("list").returncode == 0


def test_help_carries_the_rule_lines_29_to_33(fleet):
    out = fleet.run("--help").stdout
    for frag in ("29. A stop keeps every seat away from what it names",
                 "30. While a stop is on, change nothing it covers.",
                 "31. When you meet a stop, leave your work as it is",
                 "32. The seat that asked for a stop may end it.",
                 "33. The seat that looks after a shared tool may hold it"):
        assert frag in out
    assert fleet.run("--help").returncode == 0


def test_help_claims_no_reader_that_does_not_exist(fleet):
    out = " ".join(fleet.run("--help").stdout.split())
    assert "The launcher shows each stop" not in out and "`ci-trigger` refuses a run" not in out
    assert "shows a starting seat the stops that are on" in out and "a CI trigger may not check the stops" in out


# ---- a file another seat can plant -----------------------------------------------------------

def _plant_at(path, kind, victim):
    if kind == "symlink":
        os.symlink(victim, path)
    elif kind == "hardlink":
        os.link(victim, path)
    elif kind == "fifo":
        os.mkfifo(path)
    else:
        with open(path, "wb") as fh:
            fh.truncate(16 * 1024 * 1024 + 1)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "oversize"])
def test_a_planted_record_file_is_neither_read_nor_waited_on(fleet, tmp_path, kind):
    victim = tmp_path / "victim.jsonl"
    victim.write_text("")
    (fleet.req / "x-canonical").mkdir()
    _plant_at(fleet.file("x-canonical"), kind, victim)
    r = fleet.run("check", "--repo", "alpha")
    assert r.returncode == 2 and "cannot read" in r.stderr, (r.returncode, r.stderr)


def test_a_linked_seat_folder_is_not_entered(fleet, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", fleet.req / "x-canonical")
    r = fleet.run("check", "--repo", "alpha")
    assert r.returncode == 2 and "cannot be read (it is a link)" in r.stderr, (r.returncode, r.stderr)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "oversize"])
def test_a_record_is_never_appended_through_a_planted_file(fleet, tmp_path, kind):
    victim = tmp_path / "victim.jsonl"
    victim.write_text("keep\n")
    (fleet.req / "x-canonical").mkdir()
    _plant_at(fleet.file("x-canonical"), kind, victim)
    r = fleet.as_seat("x-canonical", "start", "--covers", "repo:alpha", "--why", "w")
    assert r.returncode == 2 and victim.read_text() == "keep\n", (r.returncode, r.stderr)


def test_a_line_nested_past_the_parser_is_skipped_not_a_crash(fleet):
    (fleet.req / "x-canonical").mkdir()
    fleet.file("x-canonical").write_text("[" * 200000 + "\n")
    r = fleet.run("check", "--repo", "alpha")
    assert r.returncode == 2 and "Traceback" not in r.stderr, (r.returncode, r.stderr[-300:])


@pytest.mark.parametrize("kind", ["fifo", "dangling"])
def test_a_paused_name_that_is_not_a_file_still_stops_without_hanging(fleet, tmp_path, kind):
    if kind == "fifo":
        os.mkfifo(fleet.req / "PAUSED")
    else:
        os.symlink(tmp_path / "nowhere", fleet.req / "PAUSED")
    r = fleet.run("check", "--repo", "alpha")
    assert r.returncode == 1 and "PAUSED" in r.stdout, (r.returncode, r.stdout, r.stderr)


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fstop-basetemp-")
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
