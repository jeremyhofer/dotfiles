#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `asks`, the questions seats put to Jeremy and his answers (private_dot_local/bin/executable_asks),
and the launcher's showing of an answer to a starting seat (executable_fleet-canonicals).

Run: python3 tests/apply-suites.py run test-asks.py
 or: uv run --script tests/test-asks.py [-k <pattern>]

Every case runs the real tool as a process against a scratch $FLEET_REQUESTS (never the real one), with no
session id unless the case plants one. What it must do, each check seen to fail against a deliberate break:
  * add, list, answer and show round trip; each writer appends to its own <seat>/asks.jsonl only, and
    nothing is rewritten;
  * `add` without --entry, or with no or an empty --searched, is refused and writes nothing;
  * `list` shows open questions across all folders, oldest first; `list --mine` only the caller's own and
    those that name it with --seat; an answered question leaves the list;
  * `answer` is refused for a seat that is neither the director nor says Jeremy spoke to it; the record shows
    which; an answer is not written twice; a hand-written answer by anyone else answers nothing;
  * the writer is the calling session's name, `--as` cannot contradict it, and with neither it refuses;
  * the director is read from the fleet record (canonicalRole: director);
  * the launcher shows an unseen answer to a seat's question once, under its own heading, and not at the next
    start, and a start with no answer has the prompt it had before.
"""
import importlib.util
import json
import os
import subprocess
import tempfile
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "private_dot_local" / "bin"
TOOL = BIN / "executable_asks"
QUEUE = BIN / "executable_fleet-canonicals-queue"
DECL = BIN / "executable_fleet-decl"
DIRECTOR = "boss-seat"
HEADING = "Answers to your questions:"

# The launcher cases reuse the scratch fleet of the request-queue suite (a record, a state directory and a
# `claude` stub that records its arguments), loaded as a module and used by name so pytest finds the fixtures.
_spec = importlib.util.spec_from_file_location("fcq_requests", HERE / "test-fleet-canonicals-requests.py")
fcq = importlib.util.module_from_spec(_spec)
sys.modules["fcq_requests"] = fcq
_spec.loader.exec_module(fcq)
world = fcq.world
fleet = fcq.fleet


class Asks:
    def __init__(self, root: Path):
        self.root = root
        self.req = root / "requests"
        self.req.mkdir()
        self.run_dir = root / "run"
        (self.run_dir / "claude-usage").mkdir(parents=True)
        self.extra = {}
        self.director_env = True     # False: leave the director to the fleet record

    def env(self, session=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "FLEET_", "ASKS_"))}
        env.update(FLEET_REQUESTS=str(self.req), XDG_RUNTIME_DIR=str(self.run_dir), HOME=str(self.root),
                   FLEET_QUEUE_TOOL=str(QUEUE), FLEET_DECL_TOOL=str(DECL))
        if self.director_env:
            env["ASKS_DIRECTOR"] = DIRECTOR
        env.update(self.extra)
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

    def file(self, seat):
        return self.req / seat / "asks.jsonl"

    def lines(self, seat):
        f = self.file(seat)
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def add(self, seat, text="may it?", entry="E-1", searched="the entry and the decision records", *extra):
        r = self.as_seat(seat, "add", "--entry", entry, "--searched", searched, *extra, text)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def listed(self, *args, seat=None):
        r = self.as_seat(seat, "list", *args) if seat else self.run("list", *args)
        assert r.returncode == 0, r.stderr
        return [ln.split()[0] for ln in r.stdout.splitlines()]


@pytest.fixture
def asks(tmp_path):
    return Asks(tmp_path)


# ---- the round trip ---------------------------------------------------------------------------

def test_add_list_answer_show_round_trip(asks):
    qid = asks.add("alpha-canonical", "may the base drop the old flag?", "E-7", "the entry; the decision records")
    rec = asks.lines("alpha-canonical")[0]
    assert rec["kind"] == "question" and rec["id"] == qid and rec["by"] == "alpha-canonical"
    assert rec["entry"] == "E-7" and rec["searched"] == "the entry; the decision records"
    assert isinstance(rec["time"], int) and rec["at"].endswith("Z")
    assert [p.name for p in asks.req.iterdir()] == ["alpha-canonical"], "a seat writes only its own folder"
    r = asks.run("list")
    assert r.returncode == 0 and qid in r.stdout and "alpha-canonical" in r.stdout and "E-7" in r.stdout
    assert "may the base drop the old flag?" in r.stdout
    shown = asks.run("show", qid).stdout
    assert "may the base drop the old flag?" in shown and "none yet" in shown

    r = asks.as_seat(DIRECTOR, "answer", qid, "--words", "yes, drop it", "--at", "2026-12-17T21:30")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith('"yes, drop it"') and "2026-12-17T21:30" in r.stdout and DIRECTOR in r.stdout
    reply = asks.lines(DIRECTOR)[0]
    assert reply["kind"] == "answer" and reply["question"] == qid and reply["how"] == "director"
    assert reply["words"] == "yes, drop it" and reply["said_at"] == "2026-12-17T21:30" and reply["by"] == DIRECTOR
    assert asks.listed() == [], "an answered question is no longer open"
    shown = asks.run("show", qid).stdout
    assert "may the base drop the old flag?" in shown and '"yes, drop it"' in shown and "none yet" not in shown
    assert asks.run("show", "nonesuch").returncode == 1


def test_records_are_appended_never_rewritten(asks):
    asks.add("s1")
    first = asks.file("s1").read_bytes()
    asks.add("s1", "another?")
    assert asks.file("s1").read_bytes().startswith(first) and len(asks.lines("s1")) == 2


def test_list_is_oldest_first_across_folders(asks):
    ids = []
    for i, seat in enumerate(["zeta", "alpha", "mid"]):
        asks.extra["ASKS_NOW"] = str(1_800_000_000 + i * 10)
        ids.append(asks.add(seat, f"q{i}"))
    assert asks.listed() == ids


def test_list_with_nothing_asked_is_empty_and_succeeds(asks):
    r = asks.run("list")
    assert r.returncode == 0 and r.stdout == ""


# ---- list --mine ------------------------------------------------------------------------------

def test_list_mine_is_own_questions_and_those_naming_the_caller(asks):
    own = asks.add("s1", "mine")
    named = asks.add("s2", "for s1 too", "E-2", "x", "--seat", "s1", "--seat", "s3")
    other = asks.add("s2", "not for s1")
    assert set(asks.listed("--mine", seat="s1")) == {own, named}
    assert set(asks.listed("--mine", seat="s3")) == {named}
    assert set(asks.listed(seat="s1")) == {own, named, other}, "without --mine every open question is listed"
    assert asks.run("list", "--mine").returncode != 0, "--mine needs to know who is asking"


# ---- add refuses what is missing --------------------------------------------------------------

@pytest.mark.parametrize("args,missing", [
    (["--searched", "the entry", "q?"], "--entry"),
    (["--entry", "E-1", "q?"], "--searched"),
    (["--entry", "E-1", "--searched", "", "q?"], "--searched"),
    (["--entry", "E-1", "--searched", "   ", "q?"], "--searched"),
    (["--entry", "", "--searched", "the entry", "q?"], "--entry"),
    (["--entry", "E-1", "--searched", "the entry"], "question"),
])
def test_add_without_entry_or_searched_is_refused_and_writes_nothing(asks, args, missing):
    r = asks.as_seat("s1", "add", *args)
    assert r.returncode != 0 and missing in r.stderr, r.stderr
    assert not list(asks.req.glob("*/asks.jsonl")) and asks.run("list").stdout == ""


def test_add_names_other_seats_once_and_never_the_caller(asks):
    asks.add("s1", "q", "E-1", "x", "--seat", "s2", "--seat", "s2", "--seat", "s1")
    assert asks.lines("s1")[0]["seats"] == ["s2"]
    r = asks.run("add", "--entry", "E-1", "--searched", "x", "--seat", "../bad", "q", as_="s1")
    assert r.returncode != 0


# ---- who may answer ---------------------------------------------------------------------------

def test_answer_is_refused_for_a_seat_that_is_neither_director_nor_spoken_to(asks):
    qid = asks.add("s1")
    r = asks.as_seat("s2", "answer", qid, "--words", "yes", "--at", "now")
    assert r.returncode == 1 and "--spoke-to-me" in r.stderr and DIRECTOR in r.stderr
    assert not asks.file("s2").exists() and asks.listed() == [qid]


def test_a_seat_he_spoke_to_may_answer_and_the_record_says_so(asks):
    qid = asks.add("s1")
    r = asks.as_seat("s2", "answer", qid, "--words", "go ahead", "--at", "2026-12-17T22:00", "--spoke-to-me")
    assert r.returncode == 0, r.stderr
    rec = asks.lines("s2")[0]
    assert rec["how"] == "spoke-to-me" and rec["by"] == "s2"
    assert "s2" in r.stdout and "the seat he spoke to" in r.stdout and '"go ahead"' in r.stdout
    assert asks.listed() == []


def test_the_director_answers_as_director_even_with_the_flag(asks):
    qid = asks.add("s1")
    asks.as_seat(DIRECTOR, "answer", qid, "--words", "yes", "--at", "t", "--spoke-to-me")
    assert asks.lines(DIRECTOR)[0]["how"] == "director"


@pytest.mark.parametrize("flags,missing", [(["--at", "t"], "--words"), (["--words", "w"], "--at"),
                                           (["--words", " ", "--at", "t"], "--words")])
def test_answer_needs_his_words_and_the_time(asks, flags, missing):
    qid = asks.add("s1")
    r = asks.as_seat(DIRECTOR, "answer", qid, *flags)
    assert r.returncode == 1 and missing in r.stderr and not asks.file(DIRECTOR).exists()


def test_an_answer_is_not_written_twice_and_needs_a_real_question(asks):
    qid = asks.add("s1")
    assert asks.as_seat(DIRECTOR, "answer", qid, "--words", "a", "--at", "t").returncode == 0
    r = asks.as_seat(DIRECTOR, "answer", qid, "--words", "b", "--at", "t")
    assert r.returncode == 1 and "already answered" in r.stderr and len(asks.lines(DIRECTOR)) == 1
    assert asks.as_seat(DIRECTOR, "answer", "nonesuch", "--words", "b", "--at", "t").returncode == 1


def test_a_hand_written_answer_by_someone_else_answers_nothing(asks):
    qid = asks.add("s1")
    (asks.req / "s2").mkdir()
    forged = {"kind": "answer", "id": "20261217T000000Z-aaaa", "time": 1, "at": "x", "by": "s2", "question": qid,
              "words": "yes", "said_at": "t", "how": "director"}
    asks.file("s2").write_text(json.dumps(forged) + "\n")
    assert asks.listed() == [qid], "how=director counts only from the director"
    asks.file("s2").write_text(json.dumps(dict(forged, how="spoke-to-me", by="s9")) + "\n")
    assert asks.listed() == [qid], "a record whose by is not its folder is ignored"


# ---- identity ---------------------------------------------------------------------------------

def test_identity_is_the_session_name_and_as_cannot_contradict_it(asks):
    r = asks.run("add", "--entry", "E", "--searched", "x", "q", "--as", "other", session="mine")
    assert r.returncode != 0 and "mine" in r.stderr and not list(asks.req.glob("*/asks.jsonl"))
    assert asks.run("add", "--entry", "E", "--searched", "x", "q", "--as", "mine", session="mine").returncode == 0
    assert asks.lines("mine")


def test_no_session_and_no_as_is_refused_and_as_must_be_a_plain_name(asks):
    r = asks.run("add", "--entry", "E", "--searched", "x", "q")
    assert r.returncode != 0 and "--as" in r.stderr and not list(asks.req.glob("*/asks.jsonl"))
    assert asks.run("add", "--entry", "E", "--searched", "x", "q", as_="../evil").returncode != 0


# ---- the director comes from the fleet record -------------------------------------------------

def test_the_director_is_the_seat_the_fleet_record_gives_the_role(asks, tmp_path):
    rec = tmp_path / "rec.yaml"
    rec.write_text("projects:\n"
                   "  ops:\n    path: ops\n    scope: ops\n    canonical: ops-chief\n    canonicalRole: director\n"
                   "  plat:\n    path: plat\n    scope: plat\n    canonical: plat-seat\n    canonicalRole: project\n")
    asks.director_env = False
    asks.extra.update(FLEET_RECORD=str(rec))
    qid = asks.add("s1")
    assert asks.as_seat("plat-seat", "answer", qid, "--words", "w", "--at", "t").returncode == 1
    r = asks.as_seat("ops-chief", "answer", qid, "--words", "w", "--at", "t")
    assert r.returncode == 0, r.stderr
    assert asks.lines("ops-chief")[0]["how"] == "director"


def test_with_no_readable_record_the_director_is_the_queues_default(asks, tmp_path):
    asks.director_env = False
    asks.extra.update(FLEET_RECORD=str(tmp_path / "missing.yaml"))
    qid = asks.add("s1")
    assert asks.as_seat("someone", "answer", qid, "--words", "w", "--at", "t").returncode == 1
    assert asks.as_seat("director-canonical", "answer", qid, "--words", "w", "--at", "t").returncode == 0


# ---- the help ---------------------------------------------------------------------------------

def test_help_says_what_each_verb_does_and_who_may_answer(asks):
    h = asks.run("--help").stdout
    for word in ("add", "list", "answer", "show", "--entry", "--searched", "--seat", "--mine", "--words", "--at",
                 "--spoke-to-me", "director", "paste", "once"):
        assert word in h, word
    assert asks.run().returncode == 2


# ---- the launcher -----------------------------------------------------------------------------

def _prompt(fleet):
    argv = Path(str(fleet.log) + ".argv").read_bytes().split(b"\0")
    return argv[-2].decode()


def _asks(fleet, *args, as_):
    env = dict(os.environ, FLEET_REQUESTS=str(fleet.Q), ASKS_DIRECTOR=DIRECTOR, FLEET_QUEUE_TOOL=str(QUEUE),
               FLEET_DECL_TOOL=str(DECL))
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    p = subprocess.run([sys.executable, str(TOOL), *args, "--as", as_], env=env, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _answered(fleet, asker, text, *also):
    fleet.mp.setenv("ASKS_DIRECTOR", DIRECTOR)      # the launcher reads the director the same way
    seat_args = [x for s in also for x in ("--seat", s)]
    qid = _asks(fleet, "add", "--entry", "E-9", "--searched", "the entry", *seat_args, text, as_=asker)
    _asks(fleet, "answer", qid, "--words", "use the second one", "--at", "2026-12-17T21:30", as_=DIRECTOR)
    return qid


def _reset(fleet):
    fleet.log.write_text("")
    Path(str(fleet.log) + ".argv").unlink(missing_ok=True)
    fleet.agents.write_text("[]")


def test_the_launcher_shows_an_unseen_answer_once_and_not_at_the_next_start(fleet):
    qid = _answered(fleet, "gamma-canonical", "which of the two should it be?")
    first = fleet.fc("up", "gamma-canonical")
    assert first.status == 0, first
    p = _prompt(fleet)
    assert HEADING in p and "use the second one" in p and "2026-12-17T21:30" in p and qid in p, p
    assert "which of the two should it be?" in p and "E-9" in p
    assert p.index(HEADING) < p.index("handoff is at"), "its own heading, above the handoff sentence"
    recs = [json.loads(x) for x in (fleet.Q / "gamma-canonical" / "asks.jsonl").read_text().splitlines()]
    assert [r["kind"] for r in recs] == ["question", "shown"] and recs[1]["by"] == "gamma-canonical"

    _reset(fleet)
    second = fleet.fc("up", "gamma-canonical")
    assert second.status == 0, second
    assert HEADING not in _prompt(fleet) and "use the second one" not in _prompt(fleet)


def test_the_launcher_shows_each_named_seat_the_answer_once_and_no_other_seat(fleet):
    _answered(fleet, "alpha-canonical", "for gamma too?", "gamma-canonical")
    assert fleet.fc("up", "gamma-canonical").status == 0
    assert "use the second one" in _prompt(fleet)
    _reset(fleet)
    assert fleet.fc("up", "beta-canonical").status == 0
    assert HEADING not in _prompt(fleet), "beta neither asked nor is named"
    _reset(fleet)
    assert fleet.fc("up", "alpha-canonical").status == 0
    assert "use the second one" in _prompt(fleet), "the asker is shown it too, separately from gamma"


def test_an_open_question_is_not_shown_and_the_prompt_is_as_it_was(fleet):
    _asks(fleet, "add", "--entry", "E-9", "--searched", "x", "still open?", as_="gamma-canonical")
    assert fleet.fc("up", "gamma-canonical").status == 0
    p = _prompt(fleet)
    assert HEADING not in p
    assert p.startswith("This session is gamma-canonical, the canonical session for gamma. "
                        "The previous session's handoff is at ")
    assert p.rstrip().endswith("then begin.")


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="asks-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)
