#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for a seat's reason for being idle (`fleet-canonicals idle`, and what `status` shows of it) and
for what a waiting branch waits for (`land waits`).

Run: python3 tests/apply-suites.py run test-fleet-canonicals-idle.py
 or: uv run --script tests/test-fleet-canonicals-idle.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py, loaded as a module. The seats and the person
are made up, the repositories and records are fixture files, and the clock is the case's own
(FLEET_IDLE_NOW).
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("fcq_requests", HERE / "test-fleet-canonicals-requests.py")
fcq = importlib.util.module_from_spec(_spec)
sys.modules["fcq_requests"] = fcq
_spec.loader.exec_module(fcq)

world = fcq.world
fleet = fcq.fleet

BIN = fcq.BIN
SEAT = "alpha-canonical"
HUB = "director-canonical"
PERSON = "Robin"
T0 = 1_800_000_000          # 2027-01-15 08:00 UTC, the case's clock
PARTS = {"--task": "tidy the fixtures", "--waits-for": "the answer on the fixture page",
         "--tried": "read the page and asked beta", "--look-again": "09:30"}


@pytest.fixture(autouse=True)
def clock(fleet):
    def at(t, zone="UTC"):
        fleet.mp.setenv("FLEET_IDLE_NOW", str(t))
        fleet.mp.setenv("TZ", zone)
        time.tzset()
    at(T0)
    fleet.config.write_text("person-name = %s Example\n" % PERSON)
    yield at
    fleet.mp.undo()
    time.tzset()


def idle(fleet, *argv, seat=SEAT):
    return fleet.call(fleet.q.cmd_idle, [*argv, *(["--as", seat] if seat else [])])


def set_(fleet, seat=SEAT, event=None, **over):
    parts = dict(PARTS, **{"--" + k.replace("_", "-"): v for k, v in over.items()})
    argv = [x for k, v in parts.items() if v is not None for x in (k, v)]
    return idle(fleet, "set", *argv, *(["--event", event] if event else []), seat=seat)


def records(fleet, seat=SEAT, name="idle.jsonl"):
    f = fleet.Q / seat / name
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def listed(fleet, seat=SEAT):
    r = idle(fleet, "list", seat=None)
    assert r.status == 0, r
    return next((x for x in r.out.splitlines() if x.startswith(seat)), "")


def counts(fleet, seat=SEAT):
    line = listed(fleet, seat)
    assert line, "no line for " + seat
    return " counts " in line


def snapshot(fleet, seat=SEAT, taken=None, **entry):
    fleet.snap.write_text(json.dumps({"version": 1, "takenAt": taken or T0 + 30,
                                      "seats": {seat: dict({"state": "live"}, **entry)}}))


# ================================================================= writing, and the refusals

def test_set_writes_the_reason_in_the_callers_own_folder(fleet):
    r = set_(fleet)
    assert r.status == 0, r
    [rec] = records(fleet)
    assert rec["waitsFor"] == PARTS["--waits-for"] and rec["written"] == T0, rec
    assert "Fri 2027-01-15 09:30 UTC" in r.out, r.out
    assert counts(fleet)


@pytest.mark.parametrize("part", ["task", "waits_for", "tried", "look_again"])
@pytest.mark.parametrize("value", [None, "", " \t "])
def test_a_missing_or_empty_part_is_refused(fleet, part, value):
    r = set_(fleet, **{part: value})
    assert r.status == 1 and "--%s" % part.replace("_", "-") in r.out, r
    assert records(fleet) == []


@pytest.mark.parametrize("tried", ["none", "Nothing.", " N/A ", "na"])
def test_a_tried_that_says_only_none_is_refused(fleet, tried):
    r = set_(fleet, tried=tried)
    assert r.status == 1 and "--tried" in r.out and records(fleet) == [], r


@pytest.mark.parametrize("waits", [PERSON, "waits on %s" % PERSON, "Waiting for %s's reply." % PERSON.lower(),
                                   "%s Example" % PERSON, "blocked on the human"])
def test_a_wait_that_names_only_the_person_is_refused(fleet, waits):
    r = set_(fleet, waits_for=waits)
    assert r.status == 1 and "the act, the question or the page" in r.out and records(fleet) == [], r


def test_a_wait_that_names_an_act_of_the_person_is_accepted(fleet):
    assert set_(fleet, waits_for="%s's word to land the fixture branch" % PERSON).status == 0


@pytest.mark.parametrize("waits", ["%s to respond", "%s to decide", "%s's go-ahead", "%s's sign-off",
                                   "waits on %s's sign-off.", "waits-on-%s"])
def test_a_wait_for_the_person_with_one_word_beside_names_only_the_person(fleet, waits):
    r = set_(fleet, waits_for=waits % PERSON)
    assert r.status == 1 and "the act, the question or the page" in r.out and records(fleet) == [], r


@pytest.mark.parametrize("waits", ["%s to reboot the workstation", "%s's review of page 3",
                                   "a sign-off"])
def test_a_wait_that_says_what_is_waited_for_is_accepted(fleet, waits):
    assert set_(fleet, waits_for=waits.replace("%s", PERSON)).status == 0


@pytest.mark.parametrize("tried", ["nothing yet", "None so far.", "n/a yet", "..."])
def test_a_tried_that_says_nothing_in_more_words_is_refused(fleet, tried):
    r = set_(fleet, tried=tried)
    assert r.status == 1 and "--tried" in r.out and records(fleet) == [], r


@pytest.mark.parametrize("tried", ["306 307", "\u043f\u0440\u043e\u0447\u0438\u0442\u0430\u043b",
                                   "\u8aad\u3093\u3060", "asked so far nobody"])
def test_a_tried_in_digits_or_another_script_is_accepted(fleet, tried):
    r = set_(fleet, tried=tried)
    assert r.status == 0 and records(fleet)[0]["tried"] == tried, r


def test_with_no_name_configured_no_name_is_taken_for_the_person(fleet):
    fleet.config.write_text("")
    assert set_(fleet, waits_for=PERSON).status == 0


# ================================================================= the time

@pytest.mark.parametrize("given, shown", [
    ("09:30", "Fri 2027-01-15 09:30 UTC"),
    ("07:59", "Sat 2027-01-16 07:59 UTC"),
    ("08:00", "Sat 2027-01-16 08:00 UTC"),
    ("2027-01-15 23:00", "Fri 2027-01-15 23:00 UTC"),
    ("2027-01-16T08:00", "Sat 2027-01-16 08:00 UTC"),
])
def test_look_again_says_which_day_it_means(fleet, given, shown):
    r = set_(fleet, look_again=given)
    assert r.status == 0 and shown in r.out, r


@pytest.mark.parametrize("given, why", [
    ("2027-01-15 07:00", "passed"), ("2027-01-15 08:00", "passed"), ("2027-01-16 08:01", "24 hours"),
    ("25:00", "--look-again"), ("tomorrow", "--look-again"), ("2027-02-30 10:00", "--look-again"),
])
def test_a_time_that_has_passed_or_is_too_far_is_refused(fleet, given, why):
    r = set_(fleet, look_again=given)
    assert r.status == 1 and why in r.out and records(fleet) == [], r


ZONE = "America/New_York"


@pytest.mark.parametrize("now, given, shown, hours", [
    # 2027-03-14 02:00 the clock jumps to 03:00; 2027-11-07 02:00 it goes back to 01:00.
    ("2027-03-13T23:00-05:00", "03:00", "Sun 2027-03-14 03:00 EDT", 3),
    ("2027-03-13T03:30-05:00", "03:00", "Sun 2027-03-14 03:00 EDT", 22.5),
    ("2027-11-07T00:30-04:00", "01:30", "Sun 2027-11-07 01:30 EDT", 1),
    ("2027-11-07T01:40-04:00", "01:30", "Sun 2027-11-07 01:30 EST", 50 / 60),
])
def test_look_again_across_the_change_to_and_from_summer_time(fleet, clock, now, given, shown, hours):
    import datetime
    t = int(datetime.datetime.fromisoformat(now).timestamp())
    clock(t, ZONE)
    r = set_(fleet, look_again=given)
    assert r.status == 0 and shown in r.out, r
    assert records(fleet)[-1]["lookAgain"] - t == int(hours * 3600)


@pytest.mark.parametrize("now, given, why", [
    ("2027-03-14T00:00-05:00", "2027-03-14 02:30", "never reads"),
    ("2027-03-14T01:00-05:00", "02:30", "24 hours"),       # next read a day later, over 24 hours on
    ("2027-11-06T12:00-04:00", "2027-11-07 11:30", "24 hours"),   # 23.5 h by the wall, 24.5 h in truth
])
def test_look_again_refuses_what_summer_time_makes_impossible(fleet, clock, now, given, why):
    import datetime
    clock(int(datetime.datetime.fromisoformat(now).timestamp()), ZONE)
    r = set_(fleet, look_again=given)
    assert r.status == 1 and why in r.out, r


# ================================================================= when a reason ends

def test_a_reason_ends_when_its_time_has_passed(fleet, clock):
    set_(fleet)
    clock(T0 + 90 * 60 - 1)
    assert counts(fleet)
    clock(T0 + 90 * 60)
    assert not counts(fleet) and "time has passed" in listed(fleet)


def test_clear_ends_the_callers_own_and_no_other(fleet):
    set_(fleet); set_(fleet, seat="beta-canonical")
    assert idle(fleet, "clear").status == 0
    assert not counts(fleet) and "cleared" in listed(fleet)
    assert counts(fleet, "beta-canonical")


def session(fleet, sid="s-a"):
    """Run the case as the session SID of the seat."""
    fleet.mp.setenv("CLAUDE_CODE_SESSION_ID", sid)
    (fleet.usage / (sid + ".json")).write_text(json.dumps({"session_name": SEAT}))


@pytest.mark.parametrize("entry, why", [
    ({"sessionIds": ["s-a"], "activitySessionId": "s-a", "workingSince": T0 - 60}, None),
    ({"sessionIds": ["s-a"], "activitySessionId": "s-a", "workingSince": T0}, None),
    ({"sessionIds": ["s-a"], "activitySessionId": "s-a", "workingSince": T0 + 1}, "started work"),
    ({"sessionIds": ["s-b"], "activitySessionId": "s-b"}, "new session"),
    ({"sessionIds": [], "workingSince": "soon"}, None),
])
def test_a_reason_ends_when_the_seat_works_again_or_is_a_new_session(fleet, clock, entry, why):
    session(fleet)
    assert set_(fleet, seat=None).status == 0
    clock(T0 + 60)
    snapshot(fleet, **entry)
    assert counts(fleet) is (why is None), listed(fleet)
    assert why is None or why in listed(fleet)


def test_a_snapshot_taken_before_the_reason_shows_no_new_session(fleet):
    session(fleet)
    set_(fleet, seat=None)
    snapshot(fleet, taken=T0 - 10, sessionIds=["s-old"])
    assert counts(fleet)


# ================================================================= events

def tool(fleet, name, *argv, cwd=None, env=None):
    p = subprocess.run([sys.executable, str(BIN / ("executable_" + name)), *argv], cwd=cwd, capture_output=True,
                       text=True, env=dict(os.environ, **(env or {})), timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout.strip()


def ended_by_event(fleet):
    return not counts(fleet) and "event has happened" in listed(fleet)


def test_an_answered_question_ends_the_reason(fleet):
    qid = tool(fleet, "asks", "add", "--as", SEAT, "--entry", "e1", "--searched", "the page", "Which one?")
    assert set_(fleet, event="answered:" + qid).status == 0
    assert counts(fleet)
    tool(fleet, "asks", "answer", qid, "--as", HUB, "--words", "that one", "--at", "08:10")
    assert ended_by_event(fleet), listed(fleet)


def test_an_ended_stop_ends_the_reason_and_an_unread_record_does_not(fleet):
    tool(fleet, "fleet-stop", "start", "--as", SEAT, "--covers", "tool:fixture", "--why", "a case")
    sid = next(json.loads(x)["id"] for x in (fleet.Q / SEAT / "stops.jsonl").read_text().splitlines())
    assert set_(fleet, event="stop-ended:" + sid).status == 0
    assert counts(fleet)
    tool(fleet, "fleet-stop", "end", sid, "--as", SEAT)
    assert ended_by_event(fleet), listed(fleet)
    (fleet.Q / HUB).mkdir(exist_ok=True)
    os.mkfifo(fleet.Q / HUB / "stops.jsonl")
    assert counts(fleet), "a record that cannot be read never says it happened"


def git(cwd, *argv):
    return subprocess.run(["git", "-C", str(cwd), *argv], check=True, capture_output=True, text=True,
                          env=dict(os.environ, **fcq.GIT_ENV)).stdout.strip()


@pytest.fixture
def repo(fleet):
    """A repository with a gate for `land` and a branch `topic` one commit ahead of main."""
    r = fleet.T / "repo"
    r.mkdir()
    fleet.mp.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    fleet.mp.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    for k, v in fcq.GIT_ENV.items():
        fleet.mp.setenv(k, v)
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "land.gate", "true")
    git(r, "commit", "-q", "--allow-empty", "-m", "one")
    git(r, "switch", "-q", "-c", "topic")
    git(r, "commit", "-q", "--allow-empty", "-m", "two")
    return r


def land(fleet, repo):
    for verb in ("check", "merge"):
        tool(fleet, "land", verb, cwd=repo, env={"LAND_LEAK_CMD": "true", "LAND_SLOT_CMD": "true"})


def test_a_landed_branch_ends_the_reason(fleet, clock, repo):
    now = int(time.time())          # `land` dates its ledger by the machine's clock
    clock(now - 5)
    again = time.strftime("%H:%M", time.gmtime(now + 3600))
    r = set_(fleet, event="landed:%s:topic" % repo, look_again=again)
    assert r.status == 0, r
    assert counts(fleet)
    land(fleet, repo)
    assert ended_by_event(fleet), listed(fleet)
    r = set_(fleet, event="landed:%s:topic" % repo, look_again=again)
    assert r.status == 1 and "already" in r.out, r


def test_a_landing_from_before_the_reason_does_not_end_it(fleet, repo):
    (repo / ".git" / "land").mkdir()
    (repo / ".git" / "land" / "landed").write_text("%s %d topic\n" % ("0" * 40, T0 - 3600))
    assert set_(fleet, event="landed:%s:topic" % repo).status == 0
    assert counts(fleet), listed(fleet)
    with open(repo / ".git" / "land" / "landed", "a") as fh:
        fh.write("%s %d topic\n" % ("1" * 40, T0 + 5))
    assert ended_by_event(fleet), listed(fleet)


def test_a_ledger_that_cannot_be_read_never_says_landed(fleet, repo):
    assert set_(fleet, event="landed:%s:topic" % repo).status == 0
    (repo / ".git" / "land").mkdir()
    (fleet.T / "forged").write_text("abc %d topic\n" % (T0 + 5))
    (repo / ".git" / "land" / "landed").symlink_to(fleet.T / "forged")
    assert counts(fleet)


@pytest.mark.parametrize("event", ["", "ci-green:main", "answered:nope", "stop-ended:nope", "stop-ended:PAUSED",
                                   "landed:no-such-branch", "answered:"])
def test_an_event_that_cannot_be_checked_is_refused(fleet, repo, event):
    fleet.mp.chdir(repo)
    r = idle(fleet, "set", *[x for kv in PARTS.items() for x in kv], "--event", event)
    assert r.status == 1 and "--event" in r.out and records(fleet) == [], r


# ================================================================= planted and malformed files

def good(**over):
    return json.dumps(dict({"kind": "set", "written": T0, "lookAgain": T0 + 60, "task": "t", "waitsFor": "w page",
                            "tried": "x", "session": ""}, **over)) + "\n"


def plant(fleet, how, text):
    folder = fleet.Q / SEAT
    folder.mkdir(exist_ok=True)
    f, other = folder / "idle.jsonl", fleet.T / "elsewhere"
    other.write_text(text)
    if how == "link":
        f.symlink_to(other)
    elif how == "hardlink":
        os.link(other, f)
    elif how == "fifo":
        os.mkfifo(f)
    elif how == "folder-link":
        folder.rmdir()
        (fleet.T / "d").mkdir()
        (fleet.T / "d" / "idle.jsonl").write_text(text)
        folder.symlink_to(fleet.T / "d")
    else:
        f.write_text(text)


@pytest.mark.parametrize("how", ["link", "hardlink", "fifo", "folder-link"])
def test_a_reason_behind_a_link_or_a_fifo_is_not_read(fleet, how):
    plant(fleet, how, good())
    assert listed(fleet) == ""


@pytest.mark.parametrize("text", ["junk\n", "[1]\n", "[" * 100000 + "\n", good(written="0"),
                                  good(lookAgain=T0 + 10 ** 6), good(written=T0 + 999, lookAgain=T0 + 2000),
                                  good(waitsFor=PERSON), good(tried="none"), good(task=7),
                                  good(task="x" * 5000)])
def test_a_malformed_or_forged_reason_never_counts(fleet, text):
    plant(fleet, "file", text)
    assert " counts " not in listed(fleet)


def test_the_folder_says_whose_reason_it_is_and_the_text_is_cleaned(fleet):
    plant(fleet, "file", good(seat="beta-canonical", by="beta-canonical", waitsFor="a\n\x1b[2J\u202epage"))
    assert counts(fleet) and listed(fleet, "beta-canonical") == ""
    assert "a [2Jpage" in listed(fleet) and "\x1b" not in listed(fleet)


# ================================================================= status

def status_line(fleet, **entry):
    fleet.write_snapshot(5, SEAT, "live", "pid 9 (fixture)", **entry)
    r = fleet.fc("status")
    return r, next((x for x in r.out.splitlines() if x.startswith(SEAT)), "")


def test_status_shows_the_reason_of_an_idle_seat(fleet):
    now = int(time.time())
    fleet.mp.delenv("FLEET_IDLE_NOW")
    since = now - 34 * 60 - 5
    r, line = status_line(fleet, activity="idle", activitySince=since)
    assert line.endswith("  idle 34m, NO REASON"), r.out
    again = time.strftime("%H:%M", time.gmtime(now + 7200))
    assert set_(fleet, look_again=again).status == 0
    r2, line = status_line(fleet, activity="idle", activitySince=since)
    assert line.endswith("  idle 34m: waits for %s, look again %s" % (PARTS["--waits-for"], again)), r2.out
    assert r2.status == r.status
    _r, line = status_line(fleet, activity="tasks", activitySince=since)
    assert line.endswith("  tasks 34m"), line


# ================================================================= land waits

def waits(fleet, repo, *argv, seat=SEAT):
    return subprocess.run([sys.executable, str(BIN / "executable_land"), "waits", *argv, "--as", seat],
                          cwd=repo, capture_output=True, text=True, timeout=120)


def test_land_waits_records_what_a_branch_waits_for(fleet, repo):
    git(repo, "remote", "add", "origin", "https://user:hidden@forge.example/x/fixture.git")
    p = waits(fleet, repo, "topic", "--for", "the review of the fixture page", "--look-again", "09:30")
    assert p.returncode == 0 and "Fri 2027-01-15 09:30 UTC" in p.stdout, p.stdout + p.stderr
    [rec] = records(fleet, name="waits.jsonl")
    assert rec == {"kind": "wait", "written": T0, "lookAgain": T0 + 5400, "branch": "topic",
                   "repo": str((repo / ".git").resolve()), "url": "https://forge.example/x/fixture.git",
                   "for": "the review of the fixture page"}
    assert waits(fleet, repo, "topic", "--for", "the second page", "--look-again", "10:00").returncode == 0
    assert waits(fleet, repo, "topic", "--clear").returncode == 0
    assert [(r["kind"], r.get("for")) for r in records(fleet, name="waits.jsonl")[1:]] == [
        ("wait", "the second page"), ("clear", None)]


@pytest.mark.parametrize("argv, why", [
    (["topic", "--for", "waits on %s" % PERSON, "--look-again", "09:30"], "the act, the question or the page"),
    (["topic", "--for", " ", "--look-again", "09:30"], "--for"),
    (["topic", "--for", "a page"], "--look-again"),
    (["topic", "--for", "a page", "--look-again", "2027-01-18 09:00"], "24 hours"),
    (["no-such", "--for", "a page", "--look-again", "09:30"], "no branch"),
])
def test_land_waits_refuses_as_idle_set_does(fleet, repo, argv, why):
    p = waits(fleet, repo, *argv)
    assert p.returncode == 1 and why in p.stderr, p.stdout + p.stderr
    assert records(fleet, name="waits.jsonl") == []


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fcid-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
