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


@pytest.mark.parametrize("value", ["none", "worktree"])
def test_a_seats_isolation_is_clean_and_reads(tmp_path, value):
    p = record(tmp_path, [("a", ["canonicalBgIsolation: %s" % value])])
    assert fleet_decl(p, tmp_path, "--check") == (0, "fleet-decl: record is clean.\n")
    assert fleet_decl(p, tmp_path, "--canonical", "a-seat", "canonicalBgIsolation") == (0, value + "\n")


@pytest.mark.parametrize("value", ["off", "true", '"None"', "[none]", ""])
def test_check_refuses_another_isolation(tmp_path, value):
    rc, out = check(tmp_path, [("a", ["canonicalBgIsolation: %s" % value])])
    assert rc == 1 and out.startswith("[canonicalBgIsolation-value] a: ") and out.count("\n") == 1, out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))


# ---- a write folder over a liveDataPaths path: [liveDataPaths-overlap] -----------------------------

def overlap_record(tmp_path, live, data=(), repos=None):
    """A record with a project `vault` that declares LIVE (record paths) as liveDataPaths, a seat `a` that
    looks after the data folders DATA and writes the repositories REPOS ({project: path})."""
    body = "projects:\n  vault:\n    scope: internal/vault\n    leakPolicy: private\n"
    body += "    liveDataPaths: [%s]\n" % ", ".join('"%s"' % x for x in live)
    repos = repos or {}
    for name, path in repos.items():
        body += "  %s:\n    path: %s\n    scope: internal/%s\n    leakPolicy: private\n" % (name, path, name)
    body += SEAT.format(name="a", extra="".join("    %s\n" % l for l in (
        ["canonicalData: [%s]" % ", ".join('"%s"' % d for d in data)] if data else []) + (
        ["canonicalWrites: [%s]" % ", ".join(repos)] if repos else [])))
    path = tmp_path / "mani.yaml"
    path.write_text(body)
    return path


def overlaps(tmp_path, *a, **k):
    rc, out = fleet_decl(overlap_record(tmp_path, *a, **k), tmp_path, "--check")
    return rc, [l for l in out.splitlines() if l.startswith("[liveDataPaths-overlap]")], out


@pytest.mark.parametrize("data,live", [
    ("/srv/db", "/srv/db"), ("/srv/db/", "/srv/db"), ("/srv/db/inner", "/srv/db"), ("/srv/db/inner/", "/srv/db/"),
    ("/srv/db//inner", "/srv/db"), ("~/db", "~/db"), ("~/db/inner", "~/db"), ("~/db", "/home-x/db"),
])
def test_a_data_folder_over_a_live_data_path_is_a_finding(tmp_path, monkeypatch, data, live):
    monkeypatch.setenv("HOME", "/home-x")
    rc, found, out = overlaps(tmp_path, [live], data=[data])
    assert rc == 1 and len(found) == 1, out
    assert "a:" in found[0] and data in found[0] and "'%s'" % live in found[0] and "vault" in found[0], found


@pytest.mark.parametrize("repo,live", [("tools", "{T}/tools"), ("grp/tools", "{T}/grp"), ("{T}/tools/sub", "{T}/tools"),
                                       ("{T}/x/../tools/./sub/", "{T}/tools"), ("~/tools", "~/tools"), ("tools", "{T}/tools/")])
def test_a_written_repository_over_a_live_data_path_is_a_finding(tmp_path, monkeypatch, repo, live):
    monkeypatch.setenv("HOME", str(tmp_path))
    rc, found, out = overlaps(tmp_path, [live.format(T=tmp_path)],
                              repos={"tools": repo.format(T=tmp_path)})
    assert rc == 1 and len(found) == 1 and "canonicalWrites" in found[0], out


def test_no_overlap_is_clean(tmp_path):
    rc, found, out = overlaps(tmp_path, ["/srv/db", "/srv/other"], data=["/srv/db2", "/srv", "/srv/dbx/db"],
                              repos={"tools": "/work/tools"})
    assert rc == 0 and not found, out
    rc, found, out = overlaps(tmp_path, [], data=["/srv/db"])
    assert rc == 0 and not found, out


def test_a_write_folder_that_only_contains_a_live_data_path_is_no_finding(tmp_path):
    rc, found, out = overlaps(tmp_path, ["/srv/db/inner"], data=["/srv/db"])
    assert rc == 0 and not found, out


def test_a_symlinked_data_folder_over_a_live_data_path_is_a_finding(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    (real / "inner").mkdir(parents=True)
    link.symlink_to(real)
    for data in (link, link / "inner"):
        rc, found, out = overlaps(tmp_path, [str(real)], data=[str(data)])
        assert rc == 1 and len(found) == 1, out
    rc, found, out = overlaps(tmp_path, [str(link)], data=[str(real / "inner")])
    assert rc == 1 and len(found) == 1, out


def test_a_symlink_that_leads_elsewhere_is_no_finding(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "other")
    rc, found, out = overlaps(tmp_path, [str(tmp_path / "real")], data=[str(tmp_path / "link")])
    assert rc == 0 and not found, out


def on_platform(tmp_path, plat):
    """A wrapper that runs fleet-decl with sys.platform set to PLAT. fleet-decl takes its case decision from
    fleet-canonicals' path_case_folds, which reads sys.platform, so the wrapper fakes the platform for both."""
    w = tmp_path / ("fleet-decl-on-%s" % plat)
    w.write_text("import runpy, sys\nsys.dont_write_bytecode = True\nsys.platform = %r\nsys.argv[0] = %r\n"
                 "runpy.run_path(sys.argv[0], run_name='__main__')\n" % (plat, str(TOOL)))
    return w


def overlaps_on(tmp_path, plat, *a, **k):
    env = dict(os.environ, FLEET_RECORD=str(overlap_record(tmp_path, *a, **k)), FLEET_DEVEL_ROOT=str(tmp_path))
    p = subprocess.run([sys.executable, str(on_platform(tmp_path, plat)), "--check"], env=env, capture_output=True,
                       text=True)
    out = p.stdout + p.stderr
    return p.returncode, [l for l in out.splitlines() if l.startswith("[liveDataPaths-overlap]")], out


@pytest.mark.parametrize("data,live", [("~/Data/x", "~/data"), ("~/data", "~/DATA"), ("/srv/DB/inner", "/srv/db"),
                                       ("/Srv/Db", "/srv/dB")])
def test_on_macos_a_data_folder_that_differs_only_in_case_from_a_live_data_path_is_a_finding(
        tmp_path, monkeypatch, data, live):
    # macOS's default file system ignores case, so fleet-canonicals refuses these there; --check reports what the
    # launch refuses. Linux compares case exactly.
    monkeypatch.setenv("HOME", "/home-x")
    rc, found, out = overlaps_on(tmp_path, "darwin", [live], data=[data])
    assert rc == 1 and len(found) == 1 and data in found[0] and "'%s'" % live in found[0], out
    rc, found, out = overlaps_on(tmp_path, "linux", [live], data=[data])
    assert rc == 0 and not found, out


def test_on_macos_a_written_repository_that_differs_only_in_case_is_a_finding(tmp_path):
    live = str(tmp_path / "Tools")
    rc, found, out = overlaps_on(tmp_path, "darwin", [live], repos={"tools": str(tmp_path / "tools")})
    assert rc == 1 and len(found) == 1 and "canonicalWrites" in found[0], out
    rc, found, out = overlaps_on(tmp_path, "linux", [live], repos={"tools": str(tmp_path / "tools")})
    assert rc == 0 and not found, out


def test_on_macos_a_folder_that_only_contains_a_case_differing_path_is_still_no_finding(tmp_path):
    rc, found, out = overlaps_on(tmp_path, "darwin", ["/srv/DB/inner"], data=["/srv/db"])
    assert rc == 0 and not found, out


def test_the_case_decision_is_fleet_canonicals(tmp_path):
    # fleet-decl decides no platform of its own: it asks fleet-canonicals' path_case_folds, so the launch's refusal
    # and --check's finding cannot drift apart. Replacing that one function flips fleet-decl's answer.
    w = tmp_path / "fleet-decl-forced"
    w.write_text("import importlib.machinery, importlib.util, sys\nsys.dont_write_bytecode = True\n"
                 "loader = importlib.machinery.SourceFileLoader('fleet_decl_forced', %r)\n"
                 "mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('fleet_decl_forced', loader))\n"
                 "loader.exec_module(mod)\nfc = mod.canonicals()\nfor forced in (True, False):\n"
                 "    fc.path_case_folds = lambda: forced\n"
                 "    print(forced, mod.case_folds(), mod.inside('/A/b', '/a'))\n" % str(TOOL))
    p = subprocess.run([sys.executable, str(w)], capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.splitlines() == ["True True True", "False False False"], p.stdout + p.stderr


def test_without_fleet_canonicals_the_check_folds_case(tmp_path):
    # When fleet-canonicals cannot be loaded, --check folds case on every platform: it can only add findings, and the
    # check reports exposure rather than miss it.
    tool = tmp_path / "bin" / "fleet-decl"
    tool.parent.mkdir()
    tool.write_text(TOOL.read_text())
    path = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                           if d and not os.path.exists(os.path.join(d, "fleet-canonicals")))
    env = dict(os.environ, FLEET_RECORD=str(overlap_record(tmp_path, ["/srv/db"], data=["/srv/DB"])),
               FLEET_DEVEL_ROOT=str(tmp_path), PATH=path)
    p = subprocess.run([sys.executable, str(tool), "--check"], env=env, capture_output=True, text=True)
    found = [l for l in p.stdout.splitlines() if l.startswith("[liveDataPaths-overlap]")]
    assert p.returncode == 1 and len(found) == 1, p.stdout + p.stderr


def test_loading_fleet_canonicals_writes_no_bytecode_beside_the_tools(tmp_path):
    # --check loads fleet-canonicals from its file; compiling it must leave no __pycache__ in the bin folder.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "fleet-decl").write_text(TOOL.read_text())
    (bin_dir / "fleet-canonicals").write_text((TOOL.parent / "executable_fleet-canonicals").read_text())
    env = dict(os.environ, FLEET_RECORD=str(overlap_record(tmp_path, ["/srv/db"], data=["/srv/DB/x"])),
               FLEET_DEVEL_ROOT=str(tmp_path))
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    p = subprocess.run([sys.executable, str(bin_dir / "fleet-decl"), "--check"], env=env, capture_output=True,
                       text=True)
    assert p.returncode in (0, 1), p.stdout + p.stderr
    assert not (bin_dir / "__pycache__").exists(), sorted(x.name for x in bin_dir.iterdir())


def test_the_live_data_paths_form_is_unchanged_by_an_overlap(tmp_path):
    p = overlap_record(tmp_path, ["/srv/db"], data=["/srv/db"])
    assert fleet_decl(p, tmp_path, "--live-data-paths") == (0, "/srv/db\n")
