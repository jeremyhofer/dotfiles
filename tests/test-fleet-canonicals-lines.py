#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the lines a seat loads: `fleet-canonicals` fills the text for the seat's role from the
fleet record (home/private_dot_local/share/fleet-canonicals/seat-lines.md), adds the seat's duties file,
and hands claude the one file. Also `list`'s role columns, the refusals,
and the size limit of a role's filled text.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-lines
 or: uv run --script tests/test-fleet-canonicals-lines.py [-k <pattern>]

Every case drives the real tool as a process, in the fixtures of tests/test-fleet-canonicals.py
(its `world`, `fx`, `leak` and `rs` fixtures are used here as they are): a fleet record in a scratch
directory, a stand-in `claude` that copies the file it was given at the moment of the launch, and no
real session or state. The text under test is the one in this source tree, named by
FLEET_SEAT_LINES, not a deployed copy.

EACH REFUSAL HAS A CONTROL: the same record with the one fault removed launches, so a refusal cannot
come from some other fault in the fixture. A record where no seat has a role launches every seat as
it always did, and one case pins that byte for byte.
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMPLATE = ROOT / source_path("private_dot_local") / "share" / "fleet-canonicals" / "seat-lines.md"
LINES_MAX = 5500


def _load():
    spec = importlib.util.spec_from_file_location("tests_fleet_canonicals", HERE / "test-fleet-canonicals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load()
world, fx, leak, rs = T.world, T.fx, T.leak, T.rs
chk = T.chk

# A stand-in claude that offers the context flag, copies the file it was given (the state file may be
# replaced by a later launch), and logs its arguments.
STUB_LINES = """#!/bin/sh
[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }
name=""; file=""; prev=""
for a in "$@"; do
  [ "$prev" = "-n" ] && name=$a
  [ "$prev" = "--append-system-prompt-file" ] && file=$a
  prev=$a
done
printf '%s\\n' "$*" >> "$LEAKDIR/args.log"
[ -n "$file" ] && cp "$file" "$LEAKDIR/$name.lines"
exit 0
"""
STUB_NOFLAG = """#!/bin/sh
[ "$1" = --help ] && { echo "  --model <model>"; exit 0; }
printf '%s\\n' "$*" >> "$LEAKDIR/args.log"
exit 0
"""

DIRECTOR_OWN = "entries in a piece of work's history, the checks it orders and its own lists"


def seat(proj, canonical, extra=(), launch=None):
    lines = "".join("    %s\n" % l for l in extra)
    return ("  %s:\n    path: %s\n    scope: %s\n    canonical: %s\n    canonicalIdentity: \"the seat for %s\"\n"
            "    canonicalLaunchDir: %s\n    canonicalLaunchModel: opus\n    canonicalMachines: [%s]\n%s"
            % (proj, launch or proj, launch or proj, canonical, proj, launch or proj, T.HOST, lines))


def fleet_text(**over):
    """A record of seven seats, one of each role and two builder seats. OVER replaces one seat's extra lines
    (the key is the project; None drops the seat's lines to its canonical and role only)."""
    seats = {
        "ops": ("ops-director", ["canonicalRole: director", "canonicalOwnFiles: " + DIRECTOR_OWN]),
        "plat": ("plat-manager", ["canonicalRole: program-manager", "canonicalWrites: [plat, tools]"]),
        "atlas": ("atlas-builder", ["canonicalRole: builder", "canonicalManager: plat-manager",
                                    "canonicalWrites: [atlas]", "canonicalData: [~/data/atlas]",
                                    "canonicalRegister: ~/work/plat/register/atlas/",
                                    "canonicalDecisions: ~/work/plat/decisions/atlas/"]),
        "bolt": ("bolt-builder", ["canonicalRole: builder", "canonicalManager: plat-manager",
                                  "canonicalWrites: [bolt]",
                                  "canonicalRegister: ~/work/plat/register/bolt/",
                                  "canonicalDecisions: ~/work/plat/decisions/bolt/"]),
        "solo": ("solo-seat", ["canonicalRole: project", "canonicalWrites: [solo]",
                               "canonicalData: [~/data/one, ~/data/two]",
                               "canonicalDuties: duties/solo.md"]),
        "free": ("free-seat", ["canonicalRole: independent"]),
        "kit": ("kit-assistant", ["canonicalRole: assistant", "canonicalWrites: [kit]",
                                  "canonicalData: [~/data/kit]"]),
    }
    for k, v in over.items():
        seats[k] = (seats[k][0], v)
    return with_paths(T.RECORD_HEAD + "".join(seat(p, c, e) for p, (c, e) in seats.items()))


def with_paths(text):
    """TEXT with an entry for each repository that a seat may write and that the record lacks, because a launch
    refuses a repository with no path (tests/test-fleet-canonicals-access.py)."""
    have = set(re.findall(r"(?m)^  ([\w-]+):$", text))
    named = [n.strip() for l in re.findall(r"canonicalWrites: \[([^\]]*)\]", text) for n in l.split(",")]
    return text + "".join("  %s:\n    path: %s\n    scope: %s\n" % (n, n, n) for n in dict.fromkeys(named) if n not in have)


NAMES = ["ops-director", "plat-manager", "atlas-builder", "bolt-builder", "solo-seat", "free-seat", "kit-assistant"]
PROJECTS = ["ops", "plat", "atlas", "bolt", "solo", "free", "kit", "tools"]


class Fleet:
    """The seven-seat fleet in the leak fixture's directory, with its state, duties and stub."""

    def __init__(self, fx, leak):
        self.fx, self.leak, self.d = fx, leak, leak.dir
        self.duties_root = self.d / "dot"
        (self.duties_root / "duties").mkdir(parents=True)
        (self.duties_root / "duties" / "solo.md").write_text("- Solo duty one.\n- Solo duty two.\n")
        for p in PROJECTS:
            (self.d / p).mkdir(exist_ok=True)
        for n in NAMES:
            fx.pointer(leak.st, n, fx.first_launch_handoff(leak.st, n), fx.now)
        for name, text in (("linesstub", STUB_LINES), ("noflagstub", STUB_NOFLAG)):
            f = self.d / name
            f.write_text(text)
            f.chmod(0o755)
        self.template = TEMPLATE
        self.record(fleet_text())

    def record(self, text):
        self.rec = self.d / "fleet.yaml"
        self.rec.write_text(text)

    def up(self, *args, stub="linesstub", env=None):
        (self.d / "args.log").write_text("")
        e = {"FLEET_RECORD": self.rec, "FLEET_SEAT_SETTINGS_ROOT": self.duties_root,
             "FLEET_SEAT_LINES": self.template, "FLEET_DEVEL_ROOT": self.d, "FLEET_REMOTE_CONTROL": "",
             "FLEET_AGENTS_JSON_CMD": self.fx.cat(self.leak.agents)}
        e.update(env or {})
        return self.leak.up(*(args or ("up",)), stub=stub, env=e, rec=self.rec)

    def lines(self, name):
        f = self.d / (name + ".lines")
        return f.read_text() if f.exists() else None

    def launched(self):
        return self.d.joinpath("args.log").read_text()


@pytest.fixture
def fl(fx, leak):
    return Fleet(fx, leak)


def launch_one(fl, name, **kw):
    for f in fl.d.glob("*.lines"):
        f.unlink()
    r = fl.up("up", name, **kw)
    return r, fl.lines(name)


# ============================================================================== the text itself

def test_the_text_is_the_accepted_one_with_the_bold_markers_gone():
    text = TEMPLATE.read_text()
    assert "**" not in text
    for sentence in ("A seat that needs something in their repositories asks you, and you order the\n   work.",
                     "If another seat asks you for something, pass\n   it to your program manager."):
        assert sentence in text, sentence
    assert "What you may approve for Jeremy" not in text
    assert "Jeremy" in text
    assert re.findall(r"^@@ (.+)$", text, re.M) == ["project", "program-manager", "builder", "shared", "director", "assistant"]
    # the shared lines 5 to 7 are written once
    assert text.split("@@ assistant\n")[0].count("6. If you find a problem serious enough to stop work, stop yours") == 1
    # the assistant's section is standalone: it holds its own lines 1 to 7, and the end of the file is its last line
    assistant = text.split("@@ assistant\n", 1)[1]
    assert assistant.startswith("1. You are `<seat>`, the assistant seat for `<project>`.")
    assert "@@" not in assistant
    for n in range(1, 8):
        assert "\n%d. " % n in "\n" + assistant, n


def test_the_last_step_of_a_waiting_seat_records_why_before_it_says_so():
    text = " ".join(TEMPLATE.read_text().split())
    shared, director = text.split("@@ shared")[1].split("@@ director")
    assert ("- Run `fleet-canonicals idle set` with your task, what it waits for, what you tried and when to look "
            "again. Tell `<the director, or the program manager>` you are idle, and stop.") in shared
    # the director's own wait never names it, so its lines ask for no record
    assert "idle set" not in director


# ============================================================================== filling each role

def test_a_project_seat_gets_its_lines_and_its_duties_in_one_file(fl):
    r, got = launch_one(fl, "solo-seat")
    assert r.rc == 0, r
    assert got is not None, r
    assert "1. You are `solo-seat`, the project seat for `solo`." in got
    assert "4. You may write `solo` and no others. You look after the data in `~/data/one` and `~/data/two`. If your work" in got
    assert "Jeremy and the director give you orders. You report to\n   the director, whoever" in got
    assert "The director is `ops-director`, the seat that coordinates the others." in got
    assert "ask the director first" in got and "Tell the director you are idle" in got
    assert not re.search(r"<[^<>\n]*>", got)
    assert got.index("1. You are") < got.index("- Solo duty one.")
    assert got.count("\n\n") >= 1
    # one flag, naming the one file, which is in the state folder and outlives the launch's temp root
    flag = "--append-system-prompt-file %s/seat-lines/solo-seat.md" % fl.leak.st
    assert flag in fl.launched()
    assert (fl.leak.st / "seat-lines" / "solo-seat.md").read_text() == got


def test_a_program_manager_names_its_builder_seats_and_its_repositories(fl):
    r, got = launch_one(fl, "plat-manager")
    assert r.rc == 0, r
    assert "1. You are `plat-manager`, the program manager for `atlas-builder` and `bolt-builder`." in got
    assert "4. You may write `plat` and `tools` and no others. Never write your seats' repositories" in got
    assert "Jeremy and the director give you orders." in got
    assert not re.search(r"<[^<>\n]*>", got)


def test_a_builder_seat_gets_its_manager_and_both_paths(fl):
    r, got = launch_one(fl, "atlas-builder")
    assert r.rc == 0, r
    assert "1. You are `atlas-builder`, the builder seat for `atlas`." in got
    assert "`plat-manager` is your program manager." in got
    assert "keeps your\n   register in `~/work/plat/register/atlas/` and your decision records in `~/work/plat/decisions/atlas/`," in got
    assert "4. You may write `atlas` and no others. You look after the data in `~/data/atlas`. If your work" in got
    assert "5. Jeremy, the director and `plat-manager` give you orders. You report to\n   `plat-manager`, whoever gave the order." in got
    assert "ask `plat-manager` first" in got and "go to `plat-manager` instead" in got
    assert "Tell `plat-manager` you are idle" in got
    assert "If another seat asks you for something, pass\n   it to your program manager." in got
    assert not re.search(r"<[^<>\n]*>", got)
    # a builder seat with no data folders says nothing of data, and no stray space is left
    r, got = launch_one(fl, "bolt-builder")
    assert "4. You may write `bolt` and no others. If your work needs access" in got


def test_a_director_gets_its_own_files_and_the_project_holding_its_directory(fl):
    r, got = launch_one(fl, "ops-director")
    assert r.rc == 0, r
    assert "1. You are `ops-director`, the director." in got
    assert "5. You may write %s in the `ops` repository, and nothing else." % DIRECTOR_OWN in got
    assert "6. When you find a problem serious enough to stop work, or a seat reports one to you, stop every seat" in got
    assert "The director is" not in got                 # lines 5 to 7 of the others are not its lines
    assert "What you may approve for Jeremy" not in got  # that section comes from its duties file
    assert not re.search(r"<[^<>\n]*>", got)


def test_an_assistant_seat_gets_its_own_lines_and_none_of_the_shared_ones(fl):
    r, got = launch_one(fl, "kit-assistant")
    assert r.rc == 0, r
    assert "1. You are `kit-assistant`, the assistant seat for `kit`. Jeremy drives the project." in got
    assert "4. You may write `kit` and no others. You look after the data in `~/data/kit`. If your work" in got
    assert "The director is `ops-director`, the seat that coordinates the others." in got
    assert not re.search(r"<[^<>\n]*>", got)
    # none of the shared lines' program-manager wording; lines 5 to 7 are there once
    for shared in ("Jeremy and the director give you orders", "pass\n   it to your program manager",
                   "ask the director first", "Tell the director you are idle", "pass it to the director"):
        assert shared not in got, shared
    assert got.count("program manager") == 1, got
    for line in ("5. Jeremy gives you your work, and you report to him.",
                 "6. If you find a problem serious enough to stop work, stop yours",
                 "7. When your next step waits on an answer or a result"):
        assert got.count(line) == 1, line
    assert not re.search(r"\S  +\S", got) and not re.search(r" \n", got)


def test_the_director_may_keep_an_assistant_seat_to_standard_and_never_orders_what_it_builds(fl):
    r, got = launch_one(fl, "kit-assistant")
    assert r.rc == 0, r
    # the lines are wrapped, so the sentences are read with the wrapping taken out
    flat = " ".join(got.split())
    for sentence in ("He alone decides what you work on and in which order",
                     "It may set standards for how you work, and may refresh, start or stop you. "
                     "No other seat directs you.",
                     "A message from the director about your standards, or about a refresh, a start or a stop, is an "
                     "order. One about what to build isn't, unless it carries Jeremy's words and the time."):
        assert sentence in flat, sentence


def test_an_assistant_seat_with_no_data_says_nothing_of_data(fl):
    fl.record(fleet_text(kit=["canonicalRole: assistant", "canonicalWrites: [kit, spare]"]))
    r, got = launch_one(fl, "kit-assistant")
    assert r.rc == 0, r
    assert "4. You may write `kit` and `spare` and no others. If your work needs access" in got, got
    assert "data" not in got.split("4. You may write", 1)[1].split("5. ", 1)[0]
    assert not re.search(r"\S  +\S", got) and not re.search(r" \n", got)


def test_the_independent_role_loads_none_of_the_lines(fl):
    r, got = launch_one(fl, "free-seat")
    assert r.rc == 0, r
    # no duties declared: no file and no flag at all
    assert got is None and "--append-system-prompt-file" not in fl.launched()
    assert not (fl.leak.st / "seat-lines").exists()
    # duties declared: the duties alone are the one file, and no role lines come with them
    (fl.duties_root / "duties" / "free.md").write_text("- A free duty.\n")
    fl.record(fleet_text(free=["canonicalRole: independent", "canonicalDuties: duties/free.md"]))
    r, got = launch_one(fl, "free-seat")
    assert r.rc == 0, r
    assert got == "- A free duty.\n"
    assert "--append-system-prompt-file %s/seat-lines/free-seat.md" % fl.leak.st in fl.launched()


def test_plurals_and_lists_read_right_for_one_and_for_several(fl):
    fl.record(fleet_text(
        plat=["canonicalRole: program-manager", "canonicalWrites: [plat, more, extra]"],
        solo=["canonicalRole: project", "canonicalWrites: [solo, shared, tools]", "canonicalData: [~/d/a, ~/d/b, ~/d/c]"]))
    r, got = launch_one(fl, "plat-manager")
    assert "You may write `plat`, `more` and `extra` and no others." in got, got
    r, got = launch_one(fl, "solo-seat")
    assert "You may write `solo`, `shared` and `tools` and no others. You look after the data in `~/d/a`, `~/d/b` and `~/d/c`." in got, got


# ============================================================================== records without roles, and the unchanged paths

def test_a_record_where_no_seat_has_a_role_launches_as_it_always_did(fl):
    plain = T.RECORD_HEAD + "".join(
        T.seat_yaml(p, p, c, p, "opus", ("    canonicalDuties: duties/solo.md\n" if p == "solo" else ""),
                    identity="the seat for " + p)
        for p, c in (("solo", "solo-seat"), ("free", "free-seat")))
    fl.record(plain)
    r, got = launch_one(fl, "solo-seat")
    assert r.rc == 0, r
    # the duties key is ignored as it was, and nothing is composed
    assert got is None and "--append-system-prompt-file" not in fl.launched()
    assert not (fl.leak.st / "seat-lines").exists()
    listing = fl.up("list").out
    assert listing == ("solo-seat                    the seat for solo  [runs on: %s]\n"
                       "free-seat                    the seat for free  [runs on: %s]" % (T.HOST, T.HOST)), listing
    # the control: giving one seat a role turns the new rule on for the record
    fl.record(plain.replace("    canonicalLaunchModel: opus\n", "    canonicalLaunchModel: opus\n    canonicalRole: independent\n", 1))
    r = fl.up("up", "free-seat")
    assert r.rc != 0 and "free-seat" in r.out and "canonicalRole" in r.out and fl.launched() == "", r


def test_a_claude_without_the_flag_is_told_the_file_in_the_prompt(fl):
    r, got = launch_one(fl, "solo-seat", stub="noflagstub")
    args = fl.launched()
    assert "--append-system-prompt-file" not in args
    assert "This session's seat lines are at %s/seat-lines/solo-seat.md: read them first; they describe the seat." % fl.leak.st in args
    assert (fl.leak.st / "seat-lines" / "solo-seat.md").is_file()


def test_a_dry_run_names_the_lines_and_writes_nothing(fl):
    r = fl.up("up", "--dry-run", "solo-seat")
    assert r.rc == 0 and re.search(r"seat lines project \(\d+ characters\)", r.out), r
    assert not (fl.leak.st / "seat-lines").exists()


# ============================================================================== refusals

def refuses(fl, name, text=None, key="", **kw):
    """The launch is refused, nothing starts, and the message names the seat and the key."""
    if text is not None:
        fl.record(text)
    r = fl.up("up", name, **kw)
    assert fl.launched() == "", "a launch started: %s" % fl.launched()
    assert name in r.out and key in r.out and "REFUSED" in r.out, r
    return r


REFUSALS = [
    ("a seat with no role in a record that gives others one", "free-seat", "canonicalRole",
     dict(free=["canonicalDuties: duties/solo.md"])),
    ("a role that is not one", "solo-seat", "canonicalRole",
     dict(solo=["canonicalRole: boss", "canonicalWrites: [solo]"])),
    ("a project seat that writes nothing", "solo-seat", "canonicalWrites",
     dict(solo=["canonicalRole: project"])),
    ("a builder seat with no register", "atlas-builder", "canonicalRegister",
     dict(atlas=["canonicalRole: builder", "canonicalManager: plat-manager", "canonicalWrites: [atlas]",
                 "canonicalDecisions: ~/d/"])),
    ("a builder seat with no decisions path", "atlas-builder", "canonicalDecisions",
     dict(atlas=["canonicalRole: builder", "canonicalManager: plat-manager", "canonicalWrites: [atlas]",
                 "canonicalRegister: ~/r/"])),
    ("a builder seat with no manager", "atlas-builder", "canonicalManager",
     dict(atlas=["canonicalRole: builder", "canonicalWrites: [atlas]", "canonicalRegister: ~/r/",
                 "canonicalDecisions: ~/d/"])),
    ("a manager that is not a seat", "atlas-builder", "canonicalManager",
     dict(atlas=["canonicalRole: builder", "canonicalManager: nobody-seat", "canonicalWrites: [atlas]",
                 "canonicalRegister: ~/r/", "canonicalDecisions: ~/d/"])),
    ("an assistant seat that writes nothing", "kit-assistant", "canonicalWrites",
     dict(kit=["canonicalRole: assistant", "canonicalData: [~/data/kit]"])),
    ("an assistant seat with a manager", "kit-assistant", "canonicalManager",
     dict(kit=["canonicalRole: assistant", "canonicalWrites: [kit]", "canonicalManager: plat-manager"])),
    ("a program manager that nobody names", "plat-manager", "canonicalManager",
     dict(atlas=["canonicalRole: independent"], bolt=["canonicalRole: independent"])),
    ("a director with no own files", "ops-director", "canonicalOwnFiles", dict(ops=["canonicalRole: director"])),
    ("own files that leave a placeholder", "ops-director", "<oops>",
     dict(ops=["canonicalRole: director", "canonicalOwnFiles: the <oops> files"])),
    ("a duties file that is not there", "solo-seat", "canonicalDuties",
     dict(solo=["canonicalRole: project", "canonicalWrites: [solo]", "canonicalDuties: duties/gone.md"])),
    ("a duties path that climbs out", "solo-seat", "canonicalDuties",
     dict(solo=["canonicalRole: project", "canonicalWrites: [solo]", "canonicalDuties: ../x.md"])),
    ("a duties file of an independent seat that is not there", "free-seat", "canonicalDuties",
     dict(free=["canonicalRole: independent", "canonicalDuties: duties/gone.md"])),
]


@pytest.mark.parametrize("what,name,key,over", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_a_launch_is_refused_naming_the_seat_and_the_key(fl, what, name, key, over):
    refuses(fl, name, fleet_text(**over), key)
    # the control: the unbroken record launches the same seat
    fl.record(fleet_text())
    r = fl.up("up", name)
    assert r.rc == 0 and "-n %s " % name in fl.launched(), r


def test_a_record_with_two_directors_or_none_refuses_every_seat_that_needs_one(fl):
    two = fleet_text(solo=["canonicalRole: director", "canonicalOwnFiles: x", "canonicalWrites: [solo]"])
    r = refuses(fl, "atlas-builder", two, "canonicalRole director")
    assert "ops-director" in r.out and "solo-seat" in r.out
    none = fleet_text(ops=["canonicalRole: independent"])
    refuses(fl, "atlas-builder", none, "canonicalRole director")
    # the control: an independent seat needs no director
    r = fl.up("up", "free-seat")
    assert r.rc == 0, r


def test_a_text_that_is_missing_or_that_leaves_a_placeholder_refuses(fl):
    refuses(fl, "solo-seat", None, "seat lines text", env={"FLEET_SEAT_LINES": fl.d / "gone.md"})
    broken = fl.d / "broken-lines.md"
    broken.write_text(TEMPLATE.read_text().replace("`<seat>`, the project seat", "`<seat>`, the project seat for <nobody>", 1))
    refuses(fl, "solo-seat", None, "<nobody>", env={"FLEET_SEAT_LINES": broken})
    gone = fl.d / "no-builder-section.md"
    gone.write_text(TEMPLATE.read_text().replace("@@ builder", "@@ buildr"))
    refuses(fl, "atlas-builder", None, "builder", env={"FLEET_SEAT_LINES": gone})
    r = fl.up("up", "solo-seat")        # the control: the real text
    assert r.rc == 0, r


def test_a_launch_that_cannot_write_its_file_is_refused(fl):
    (fl.leak.st / "seat-lines").write_text("a file where the folder goes\n")
    r = fl.up("up", "solo-seat")
    assert fl.launched() == "" and "solo-seat" in r.out and "seat lines file" in r.out, r


# ============================================================================== refresh and resume --fork

def test_refresh_refuses_before_it_stops_a_seat_whose_lines_cannot_be_filled(fx, rs):
    # `refresh` checks the launch first so that it never stops a session it cannot start again.
    fl = Fleet(fx, rs.leak)
    fl.record(fleet_text(solo=["canonicalRole: project"]))
    live = fx.agents("live-solo.json", [{"pid": T.P4, "id": "ddd4", "name": "solo-seat", "sessionId": "ss",
                                         "startedAt": (fx.now - 3600) * 1000}])
    fx.ftd_from(live)
    env = {"FLEET_AGENTS_JSON_CMD": fx.cat(live)}
    r = fl.up("refresh", "solo-seat", "--dry-run", env=env)
    assert r.rc != 0 and "canonicalWrites" in r.out and "Refusing to stop a session whose successor cannot be launched" in r.out, r
    fl.record(fleet_text())
    r = fl.up("refresh", "solo-seat", "--dry-run", env=env)
    assert "Refusing to stop" not in r.out, r


def test_a_fork_carries_the_same_file_up_does_and_refuses_the_same_faults(fx, rs):
    fl = Fleet(fx, rs.leak)
    # `one-canonical` is the seat the resume world forks; give the record roles and that seat the project role
    rec = fl.d / "fork.yaml"
    body = T.RECORD_HEAD + "".join([
        T.seat_yaml("one", "one", "one-canonical", "one", "fable",
                    "    path: one\n    canonicalRole: project\n    canonicalWrites: [one]\n    canonicalDuties: duties/solo.md\n"),
        T.seat_yaml("two", "two", "two-canonical", "two", "fable", "    canonicalRole: director\n    canonicalOwnFiles: its lists\n"),
        T.seat_yaml("three", "three", "three-canonical", "three", "fable", "    canonicalRole: independent\n")])
    rec.write_text(body)
    env = {"FLEET_RECORD": rec, "FLEET_SEAT_LINES": TEMPLATE, "FLEET_DEVEL_ROOT": fl.d,
           "FLEET_SEAT_SETTINGS_ROOT": fl.duties_root}
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    forks = [c for c in rs.calls() if c.startswith("fork:")]
    flag = "--append-system-prompt-file %s/seat-lines/one-canonical.md" % rs.leak.st
    assert r.rc == 0 and len(forks) == 1 and flag in forks[0], (r, rs.calls())
    got = (rs.leak.st / "seat-lines" / "one-canonical.md").read_text()
    assert "1. You are `one-canonical`, the project seat for `one`." in got and got.rstrip().endswith("- Solo duty two.")
    # the control above forked; now the fault: the seat has no writes, and the fork starts nothing
    rec.write_text(body.replace("    canonicalWrites: [one]\n", ""))
    rs.stopped()
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    assert r.rc != 0 and "canonicalWrites" in r.out and not [c for c in rs.calls() if c.startswith("fork:")], (r, rs.calls())


def fork_world(fx, rs, stub_help):
    """The resume world with a record that gives its forked seat duties, and a claude whose --help line is
    STUB_HELP. Returns (the Fleet, the env of a run)."""
    fl = Fleet(fx, rs.leak)
    rec = fl.d / "fork2.yaml"
    rec.write_text(T.RECORD_HEAD + "".join([
        T.seat_yaml("one", "one", "one-canonical", "one", "fable",
                    "    path: one\n    canonicalRole: independent\n    canonicalDuties: duties/solo.md\n"),
        T.seat_yaml("two", "two", "two-canonical", "two", "fable", "    canonicalRole: independent\n"),
        T.seat_yaml("three", "three", "three-canonical", "three", "fable", "    canonicalRole: independent\n")]))
    stub = fl.d / "fork-stub"
    stub.write_text(T.STUB_RESUME.replace('echo "  --append-system-prompt-file <file>"', 'echo "%s"' % stub_help))
    stub.chmod(0o755)
    return fl, {"FLEET_RECORD": rec, "FLEET_SEAT_LINES": TEMPLATE, "FLEET_DEVEL_ROOT": fl.d,
                "FLEET_SEAT_SETTINGS_ROOT": fl.duties_root, "FLEET_CLAUDE_CMD": stub}


def test_a_fork_with_a_claude_that_has_the_flag_gets_the_flag_and_no_note(fx, rs):
    fl, env = fork_world(fx, rs, "  --append-system-prompt-file <file>")
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    forks = [c for c in rs.calls() if c.startswith("fork:")]
    assert r.rc == 0 and len(forks) == 1, (r, rs.calls())
    assert "--append-system-prompt-file %s/seat-lines/one-canonical.md" % rs.leak.st in forks[0]
    assert "seat lines are at" not in forks[0], forks[0]


def test_a_fork_with_a_claude_that_lacks_the_flag_carries_the_note_in_its_prompt(fx, rs):
    fl, env = fork_world(fx, rs, "  --model <model>")
    rs.arm(rs.after_fork())
    r = rs.run("--fork", env=env)
    forks = [c for c in rs.calls() if c.startswith("fork:")]
    assert r.rc == 0 and len(forks) == 1, (r, rs.calls())
    assert "--append-system-prompt-file" not in forks[0], forks[0]
    assert "This session's seat lines are at %s/seat-lines/one-canonical.md: read them first; they describe the seat." % rs.leak.st in forks[0]
    assert (rs.leak.st / "seat-lines" / "one-canonical.md").read_text() == "- Solo duty one.\n- Solo duty two.\n"


def test_a_real_refresh_of_a_seat_that_is_not_running_carries_the_file(fl):
    r = fl.up("refresh", "solo-seat")
    assert r.rc == 0, r
    assert "--append-system-prompt-file %s/seat-lines/solo-seat.md" % fl.leak.st in fl.launched(), (fl.launched(), r)
    got = fl.lines("solo-seat")
    assert got is not None and "1. You are `solo-seat`" in got and got.rstrip().endswith("- Solo duty two."), got


# ============================================================================== list

def test_list_shows_each_seats_role_manager_and_repositories(fl):
    out = fl.up("list").out
    lines = {l.split()[0]: l for l in out.split("\n")}
    assert "[role: director]" in lines["ops-director"] and "[may write: none]" in lines["ops-director"]
    assert "[role: program-manager]" in lines["plat-manager"] and "[may write: plat, tools]" in lines["plat-manager"]
    assert "[program manager:" not in lines["plat-manager"] and "Ask" not in lines["plat-manager"]
    b = lines["atlas-builder"]
    assert "[role: builder]" in b and "[program manager: plat-manager]" in b and "[may write: atlas]" in b
    assert b.endswith("Ask `plat-manager` for changes here")
    k = lines["kit-assistant"]
    assert "[role: assistant]" in k and "[may write: kit]" in k and "[program manager:" not in k and "Ask" not in k
    assert "Ask" not in lines["solo-seat"] and "[role: independent]" in lines["free-seat"]
    assert "seat record" not in out


# ============================================================================== the size of each role's text

def realistic_fleet():
    """The longest realistic fill: long names, three repositories, three data folders, four builder seats."""
    builders = ["nextgen-platform-builder", "payments-gateway-builder", "customer-portal-builder", "reporting-warehouse-builder"]
    seats = {
        "ops": ("organization-director", ["canonicalRole: director",
                                          "canonicalOwnFiles: entries in a piece of work's history, the checks it orders (in that work's "
                                          "research folder), handoffs, and its own lists"]),
        "plat": ("platform-program-manager", ["canonicalRole: program-manager",
                                              "canonicalWrites: [platform-docs, platform-notes, platform-tooling]"]),
        "solo": ("customer-project-seat", ["canonicalRole: project",
                                           "canonicalWrites: [customer-site, customer-content, customer-assets]",
                                           "canonicalData: [~/data/customer-uploads, ~/data/customer-exports, ~/data/customer-archive]"]),
    }
    seats["kit"] = ("customer-tooling-assistant", ["canonicalRole: assistant",
                                                   "canonicalWrites: [kit-tooling, kit-scripts, kit-reports]",
                                                   "canonicalData: [~/data/kit-inputs, ~/data/kit-outputs, ~/data/kit-scratch]"])
    for b in builders:
        seats[b.split("-")[0]] = (b, ["canonicalRole: builder", "canonicalManager: platform-program-manager",
                                      "canonicalWrites: [%s-service, %s-library, %s-config]" % ((b.split("-")[0],) * 3),
                                      "canonicalData: [~/data/%s-one, ~/data/%s-two, ~/data/%s-three]" % ((b.split("-")[0],) * 3),
                                      "canonicalRegister: ~/work/platform/docs/register/%s/" % b.split("-")[0],
                                      "canonicalDecisions: ~/work/platform/docs/decisions/%s/" % b.split("-")[0]])
    text = with_paths(T.RECORD_HEAD + "".join(seat(p, c, e) for p, (c, e) in seats.items()))
    return text, [c for c, _ in seats.values()], list(seats)


def role_sizes(fl, template=None):
    text, names, projects = realistic_fleet()
    for p in projects:
        (fl.d / p).mkdir(exist_ok=True)
    for n in names:
        fl.fx.pointer(fl.leak.st, n, fl.fx.first_launch_handoff(fl.leak.st, n), fl.fx.now)
    fl.record(text)
    which = {"director": "organization-director", "program-manager": "platform-program-manager",
             "project": "customer-project-seat", "builder": "nextgen-platform-builder",
             "assistant": "customer-tooling-assistant"}
    sizes = {}
    for role, n in which.items():
        r = fl.up("up", n, env={"FLEET_SEAT_LINES": template or TEMPLATE})
        assert r.rc == 0, r
        got = fl.lines(n)
        # each seat has no duties and no record here, so the file is the filled role lines alone
        sizes[role] = len(got.strip("\n"))
    return sizes


def test_each_roles_filled_lines_stay_within_the_limit(fl):
    sizes = role_sizes(fl)
    print("filled role lines, characters:", sizes)
    over = dict((k, v) for k, v in sizes.items() if v > LINES_MAX)
    assert not over, "over %d characters: %s" % (LINES_MAX, over)


def test_the_size_test_sees_a_role_grow_past_the_limit(fl):
    # The control for the test above: the same measure, on a text with 600 characters added to the program
    # manager's line 1, reads over the limit.
    padded = fl.d / "padded-lines.md"
    padded.write_text(TEMPLATE.read_text().replace("You own the epics in their repositories",
                                                   "You own " + "very " * 130 + "much the epics in their repositories", 1))
    sizes = role_sizes(fl, template=padded)
    assert sizes["program-manager"] > LINES_MAX, sizes


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
