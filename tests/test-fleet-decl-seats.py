#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the per-seat keys of fleet-decl: a seat's role, its program manager, the repositories
it may write, the data folders it looks after, its duties file and, for a builder seat, the paths
of its register and decision records (the seat rows of the fleet manifest reference page).

Run: python3 tests/apply-suites.py run suite-fleet-decl-seats
 or: uv run --script tests/test-fleet-decl-seats.py [-k <pattern>]

Each refusal has a CONTROL: the same record with the one fault removed passes `--check`, so a
refusal cannot come from some other fault in the fixture. A record that declares none of the keys
stays valid, because the work machine's record has none.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "private_dot_local/bin/executable_fleet-decl"

SEAT = """  {name}:
    scope: internal/{name}
    leakPolicy: private
    canonical: {name}-seat
    canonicalIdentity: x
    canonicalLaunchDir: internal/{name}
    canonicalLaunchModel: opus
    canonicalMachines: [one]
{extra}"""


def record(tmp_path, seats):
    """A record with one project per (name, extra-lines) pair, plus a plain repository `shared`."""
    body = "projects:\n  shared:\n    scope: internal/shared\n    leakPolicy: private\n"
    for name, extra in seats:
        body += SEAT.format(name=name, extra="".join("    %s\n" % l for l in extra))
    path = tmp_path / "mani.yaml"
    path.write_text(body)
    return path


def fleet_decl(path, tmp_path, *args):
    env = dict(os.environ, FLEET_RECORD=str(path), FLEET_DEVEL_ROOT=str(tmp_path))
    p = subprocess.run([sys.executable, str(TOOL), *args], env=env, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def check(tmp_path, seats):
    return fleet_decl(record(tmp_path, seats), tmp_path, "--check")


GOOD = [("a", ["canonicalRole: project", "canonicalWrites: [a, shared]",
               "canonicalData: [~/data/a, /srv/a]", "canonicalDuties: claude/seats/duties/a.md"]),
        ("m", ["canonicalRole: program-manager", "canonicalWrites: [m]"]),
        ("b", ["canonicalRole: builder", "canonicalManager: m-seat", "canonicalWrites: [b]",
               "canonicalRegister: ~/m/register/", "canonicalDecisions: ~/m/decisions/"]),
        ("d", ["canonicalRole: director", "canonicalOwnFiles: its own lists and the checks it orders"]),
        ("i", ["canonicalRole: independent"])]


def test_a_record_without_the_keys_is_clean(tmp_path):
    rc, out = check(tmp_path, [("a", []), ("b", [])])
    assert rc == 0, out


def test_a_full_record_is_clean_and_every_key_reads(tmp_path):
    rc, out = check(tmp_path, GOOD)
    assert rc == 0, out
    p = record(tmp_path, GOOD)
    got = {k: fleet_decl(p, tmp_path, "--canonical", "b-seat", k) for k in
           ("canonicalRole", "canonicalManager", "canonicalRegister", "canonicalDecisions")}
    assert got["canonicalRole"] == (0, "builder\n")
    assert got["canonicalManager"] == (0, "m-seat\n")
    assert got["canonicalRegister"] == (0, "~/m/register/\n")
    assert got["canonicalDecisions"] == (0, "~/m/decisions/\n")
    assert fleet_decl(p, tmp_path, "--canonical-list", "a-seat", "canonicalWrites") == (0, "a\nshared\n")
    assert fleet_decl(p, tmp_path, "--canonical-list", "a-seat", "canonicalData") == (0, "~/data/a\n/srv/a\n")
    assert fleet_decl(p, tmp_path, "--canonical", "a-seat", "canonicalDuties") == (0, "claude/seats/duties/a.md\n")


def swap(seat, old, new):
    """GOOD with one line of one seat replaced (new None drops it)."""
    out = []
    for name, extra in GOOD:
        if name == seat:
            extra = [new if l == old else l for l in extra if not (l == old and new is None)]
            extra = [l for l in extra if l is not None]
        out.append((name, extra))
    return out


def add(seat, line):
    return [(n, e + [line]) if n == seat else (n, e) for n, e in GOOD]


REFUSALS = [
    ("canonicalRole-value", swap("a", "canonicalRole: project", "canonicalRole: boss")),
    ("canonicalManager-seat", swap("b", "canonicalManager: m-seat", "canonicalManager: nobody-seat")),
    ("canonicalWrites-value", swap("a", "canonicalWrites: [a, shared]", "canonicalWrites: [a, nowhere]")),
    ("canonicalWrites-value", swap("a", "canonicalWrites: [a, shared]", "canonicalWrites: shared")),
    ("canonicalWrites-claimed", swap("m", "canonicalWrites: [m]", "canonicalWrites: [m, shared]")),
    ("canonicalData-value", swap("a", "canonicalData: [~/data/a, /srv/a]", "canonicalData: [data/a]")),
    ("canonicalData-value", swap("a", "canonicalData: [~/data/a, /srv/a]", "canonicalData: [~/data/*]")),
    ("canonicalData-value", swap("a", "canonicalData: [~/data/a, /srv/a]", "canonicalData: [~/data/../x]")),
    ("canonicalData-claimed", add("m", "canonicalData: [~/data/a/]")),
    ("canonicalDuties-value", swap("a", "canonicalDuties: claude/seats/duties/a.md", "canonicalDuties: /abs/a.md")),
    ("canonicalDuties-value", swap("a", "canonicalDuties: claude/seats/duties/a.md", "canonicalDuties: a.txt")),
    ("canonicalRole-incomplete", swap("b", "canonicalRegister: ~/m/register/", None)),
    ("canonicalRole-incomplete", swap("b", "canonicalManager: m-seat", None)),
    ("canonicalRegister-role", add("a", "canonicalRegister: ~/x/")),
    ("canonicalDecisions-value", swap("b", "canonicalDecisions: ~/m/decisions/", "canonicalDecisions: decisions")),
    ("canonicalRole-incomplete", swap("d", "canonicalOwnFiles: its own lists and the checks it orders", None)),
    ("canonicalOwnFiles-role", add("a", "canonicalOwnFiles: its lists")),
    ("canonicalOwnFiles-value", swap("d", "canonicalOwnFiles: its own lists and the checks it orders", "canonicalOwnFiles: [lists]")),
    ("canonicalOwnFiles-value", swap("d", "canonicalOwnFiles: its own lists and the checks it orders", 'canonicalOwnFiles: ""')),
    ("canonicalOwnFiles-value", swap("d", "canonicalOwnFiles: its own lists and the checks it orders", "canonicalOwnFiles: |\n      two\n      lines")),
    ("canonicalManager-role", add("i", "canonicalManager: m-seat")),
]


@pytest.mark.parametrize("tag,seats", REFUSALS, ids=[f"{i}-{t}" for i, (t, _) in enumerate(REFUSALS)])
def test_a_malformed_value_is_refused_by_name(tmp_path, tag, seats):
    rc, out = check(tmp_path, seats)
    assert rc == 1 and f"[{tag}]" in out, out


def test_a_director_and_an_independent_seat_read_and_are_clean(tmp_path):
    p = record(tmp_path, GOOD)
    assert fleet_decl(p, tmp_path, "--canonical", "d-seat", "canonicalOwnFiles") == (0, "its own lists and the checks it orders\n")
    assert fleet_decl(p, tmp_path, "--canonical", "i-seat", "canonicalRole") == (0, "independent\n")
    assert fleet_decl(p, tmp_path, "--canonical", "a-seat", "canonicalOwnFiles")[0] == 1


def test_two_seats_claiming_one_repository_are_refused_and_naming_both(tmp_path):
    rc, out = check(tmp_path, swap("m", "canonicalWrites: [m]", "canonicalWrites: [m, shared]"))
    assert rc == 1 and "[canonicalWrites-claimed]" in out and "a-seat" in out and "m-seat" in out, out
    # the control: the same record with `shared` held by one seat alone
    rc, out = check(tmp_path, GOOD)
    assert rc == 0, out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
