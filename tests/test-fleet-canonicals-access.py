#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for what `fleet-canonicals` lets a seat reach (home/private_dot_local/bin/executable_fleet-canonicals): the
record's canonicalWrites and canonicalData turned into the launch's settings, and the `access` verb that
prints, saves and compares them.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-access
 or: uv run --script tests/test-fleet-canonicals-access.py [-k <pattern>]

Every case drives the real tool as a process, in the fixture world of tests/test-fleet-canonicals.py, whose
helpers it loads (the `fx` fixture, the record builders, the checks). A launch is the real `up`, with a
stub launcher that logs its arguments, so a case reads the --settings a session would get.

THE CLAIMS THESE CASES MAKE, each seen to fail against a copy of the tool with one defect planted at the
grain of the claim (FLEET_CANONICALS_TOOL points the suite at such a copy): one path missing from one list.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = spec_from_file_location("fleet_canonicals_suite", HERE / "test-fleet-canonicals.py")
base = module_from_spec(_spec)
sys.modules["fleet_canonicals_suite"] = base
_spec.loader.exec_module(base)

# The fixture world and its checks are the launcher suite's own; pytest finds them by name in this module.
world = base.world
fx = base.fx
chk, seq, seat_yaml, RECORD_HEAD = base.chk, base.seq, base.seat_yaml, base.RECORD_HEAD

CATS = ("write", "directories", "refuseSandbox", "deny", "commands", "hosts", "allow")

# seat -> (project and launch directory, repositories it may write, data folders it looks after)
CLAIMS = {
    "writer-canonical": ("writer", "writer", ["site", "ghost"], ["data-w"]),
    "keeper-canonical": ("keeper", "keeper", ["docs"], ["data-k"]),
    # A coordinating seat: it starts inside the repository `site`, which the writer seat holds.
    "coord-canonical": ("coord", "site/sub", [], []),
}


def abs_of(fx, p):
    """A record path as a directory of the case: `data-*` is a data folder, anything else a project path."""
    return str(fx.T / p)


def reach_record(fx, claims=None, extra_by_seat=None):
    """Write the case's fleet record and make what it names: launch directories, handoff pointers, two
    git repositories (site, docs), the data folders, and NO directory for the project `ghost`."""
    claims = claims or CLAIMS
    text = RECORD_HEAD
    for seat, (proj, launch, writes, data) in claims.items():
        extra = "    path: %s\n" % launch.split("/")[0] if proj != "coord" else "    path: coord\n"
        if writes:
            extra += "    canonicalWrites: [%s]\n" % ", ".join(writes)
        if data:
            extra += "    canonicalData: [%s]\n" % ", ".join(abs_of(fx, d) for d in data)
        extra += "    leakPolicy: private\n" + (extra_by_seat or {}).get(seat, "")
        text += seat_yaml(proj, proj, seat, launch, "opus", extra)
    for proj in ("site", "docs", "ghost"):
        text += "  %s:\n    path: %s\n    scope: %s\n" % (proj, proj, proj)
    (fx.T / "rec.yaml").write_text(text)
    for seat, (proj, launch, writes, data) in claims.items():
        (fx.T / launch).mkdir(parents=True, exist_ok=True)
        fx.pointer(fx.state, seat, fx.first_launch_handoff(fx.state, seat), fx.now)
        for d in data:
            (fx.T / d).mkdir(parents=True, exist_ok=True)
    for repo in ("site", "docs"):
        (fx.T / repo).mkdir(exist_ok=True)
        if not (fx.T / repo / ".git").exists():
            subprocess.run(["git", "-C", str(fx.T / repo), "init", "-q"], check=True, env=fx.env, capture_output=True)
    (fx.T / "site" / "sub").mkdir(exist_ok=True)
    fx.env["FLEET_DEVEL_ROOT"] = str(fx.T)


@pytest.fixture
def rw(fx):
    """The case's world with the reach record written; `fx.env` is the case's environment."""
    reach_record(fx)
    fx.env["FLEET_USER_SETTINGS"] = str(fx.T / "user-settings.json")
    return fx


def settings_of(text):
    """The --settings object of the LAST launch in a launch log."""
    i = text.rindex("--settings ") + len("--settings ")
    obj, _ = json.JSONDecoder().raw_decode(text[i:])
    return obj


def launch(fx, seat):
    """Start SEAT with the real `up`; (result, the settings it was handed or None)."""
    fx.launchlog.write_text("")
    r = fx.run("up", seat)
    return r, (settings_of(fx.launches()) if "--settings " in fx.launches() else None)


def lists(settings):
    """The seven access lists of a settings object, read here and not by the tool's own reader."""
    sb = settings.get("sandbox", {})
    fs = sb.get("filesystem", {})
    pm = settings.get("permissions", {})
    return {"write": fs.get("allowWrite", []), "refuseSandbox": fs.get("denyWrite", []),
            "commands": sb.get("excludedCommands", []), "hosts": sb.get("network", {}).get("allowedDomains", []),
            "directories": pm.get("additionalDirectories", []), "allow": pm.get("allow", []),
            "deny": pm.get("deny", [])}


def edit_rule(path, tree=True):
    return "Edit(/%s%s)" % (path, "/**" if tree else "")


# What each seat is refused, as paths (every repository and data folder another seat holds), and which of
# them exist on this machine: `ghost` does not.
def refused_paths(fx, seat):
    everything = {"site": fx.T / "site", "ghost": fx.T / "ghost", "docs": fx.T / "docs",
                  "data-w": fx.T / "data-w", "data-k": fx.T / "data-k"}
    own = {"writer-canonical": {"site", "ghost", "data-w"}, "keeper-canonical": {"docs", "data-k"},
           "coord-canonical": set()}[seat]
    held_by_a_seat = set(everything)
    out = {k: str(v) for k, v in everything.items() if k in held_by_a_seat - own}
    if seat == "coord-canonical":
        out.pop("site")      # the exception: the repository that holds the seat's launch directory
    return out


# ============================================================================== what a launch grants

def test_a_launch_adds_each_written_folder_to_both_lists(rw):
    r, s = launch(rw, "writer-canonical")
    chk(r.rc == 0 and s is not None, "the writer seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    got = lists(s)
    site, data = str(rw.T / "site"), str(rw.T / "data-w")
    for p in (site, data):
        chk(p in got["write"], "allowWrite names %s" % p, "allowWrite: %s" % got["write"])
        chk(p in got["directories"], "additionalDirectories names %s" % p, "additionalDirectories: %s" % got["directories"])
    chk(str(rw.T / "ghost") not in got["write"] + got["directories"],
        "a project whose directory does not exist here is in neither list",
        "ghost was granted: %s %s" % (got["write"], got["directories"]))
    chk(str(rw.T / "writer") not in got["write"] + got["directories"],
        "the launch directory needs no entry", "the launch directory is listed: %s" % got["write"])


@pytest.mark.parametrize("seat,repo", [("writer-canonical", "site"), ("keeper-canonical", "docs")])
@pytest.mark.parametrize("what", [".git/hooks", ".git/config"])
def test_a_written_repository_has_its_git_hooks_and_config_refused_both_ways(rw, seat, repo, what):
    r, s = launch(rw, seat)
    got = lists(s)
    p = str(rw.T / repo / what)
    chk(p in got["refuseSandbox"], "denyWrite names %s" % p, "denyWrite: %s" % got["refuseSandbox"])
    rule = edit_rule(p, tree=what == ".git/hooks")
    chk(rule in got["deny"], "the file tools are denied %s" % p, "deny: %s" % got["deny"])


@pytest.mark.parametrize("macos", [False, True])
def test_the_repository_a_seat_starts_in_has_its_git_hooks_and_config_refused(rw, macos):
    # `site` is the writer seat's; the coordinating seat starts inside it and may write it.
    site = rw.T / "site"
    hooks, config = str(site / ".git" / "hooks"), str(site / ".git" / "config")
    tool = platform_tool(rw, macos)
    for there in (True, False):
        if not there:
            shutil.rmtree(hooks)
        rw.launchlog.write_text("")
        r = rw.run("up", "coord-canonical", tool=tool)
        chk(r.rc == 0 and "--settings " in rw.launches(), "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
        got = lists(settings_of(rw.launches()))
        for p, tree in ((hooks, True), (config, False)):
            chk(edit_rule(p, tree=tree) in got["deny"], "the file tools are denied %s" % p, "deny: %s" % got["deny"])
        chk(config in got["refuseSandbox"], "denyWrite names the config", "denyWrite: %s" % got["refuseSandbox"])
        chk((hooks in got["refuseSandbox"]) == there, "denyWrite names the hooks only where they exist",
            "exists=%s, denyWrite: %s" % (there, got["refuseSandbox"]))
        chk(str(site) not in got["refuseSandbox"], "the repository itself stays writable", str(got["refuseSandbox"]))
        rw.run("down", "coord-canonical", tool=tool)


# The files from which Claude Code starts programs when a session starts in the folder that holds them.
START_FILES = (".claude/settings.json", ".claude/settings.local.json", ".mcp.json")


# Every folder where a seat meets such a file: a repository it writes, its launch directory, and the
# repository that holds its launch directory. The coordinating seat writes no repository of its own.
@pytest.mark.parametrize("seat,folder", [
    ("writer-canonical", "site"), ("writer-canonical", "writer"),
    ("keeper-canonical", "docs"), ("keeper-canonical", "keeper"),
    ("coord-canonical", "site"), ("coord-canonical", "site/sub")])
@pytest.mark.parametrize("macos", [False, True])
def test_the_file_tools_are_refused_the_files_claude_code_starts_programs_from(rw, seat, folder, macos):
    paths = [rw.T / folder / what for what in START_FILES]
    rules = [edit_rule(str(p), tree=False) for p in paths]
    tool = platform_tool(rw, macos)
    chk(not any(p.exists() for p in paths), "none of the files exists yet", "the fixture holds one: %s" % paths)
    rw.launchlog.write_text("")
    r = rw.run("up", seat, tool=tool)
    chk(r.rc == 0 and "--settings " in rw.launches(), "%s starts" % seat, "up (rc=%s): %s" % (r.rc, r.out))
    deny = lists(settings_of(rw.launches()))["deny"]
    chk([x for x in rules if x not in deny] == [], "the file tools are denied each file of %s" % folder, "deny: %s" % deny)
    (rw.T / folder / ".claude").mkdir(exist_ok=True)
    for p in paths:
        p.write_text("{}")
    a = rw.run("access", seat, tool=tool)
    chk(a.rc == 0 and [x for x in rules if x not in a.out] == [], "`access` prints each rule, for files that exist too",
        "access (rc=%s): %s" % (a.rc, a.out))


def test_a_launch_directory_no_seat_claims_has_its_start_files_refused_to_its_repository_root(rw):
    # `depot` is a repository that no seat's canonicalWrites lists; the coordinating seat starts inside it.
    reach_record(rw, {**CLAIMS, "coord-canonical": ("coord", "depot/sub", [], [])})
    subprocess.run(["git", "-C", str(rw.T / "depot"), "init", "-q"], check=True, env=rw.env, capture_output=True)
    r, s = launch(rw, "coord-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    got = lists(s)
    for folder in ("depot", "depot/sub"):
        for what in START_FILES:
            rule = edit_rule(str(rw.T / folder / what), tree=False)
            chk(rule in got["deny"], "the file tools are denied %s/%s" % (folder, what), "deny: %s" % got["deny"])


@pytest.mark.parametrize("seat", ["writer-canonical", "keeper-canonical", "coord-canonical"])
def test_every_folder_the_record_gives_another_seat_is_refused_both_ways(rw, seat):
    r, s = launch(rw, seat)
    chk(r.rc == 0, "%s starts" % seat, r.out)
    got = lists(s)
    for name, p in refused_paths(rw, seat).items():
        rule = edit_rule(p)
        chk(rule in got["deny"], "%s: the file tools are denied %s" % (seat, name), "deny: %s" % got["deny"])
        if Path(p).exists():
            chk(p in got["refuseSandbox"], "%s: the sandbox refuses %s" % (seat, name),
                "denyWrite: %s" % got["refuseSandbox"])
        else:
            chk(p not in got["refuseSandbox"], "%s: a path that does not exist is in no sandbox list (%s)" % (seat, name),
                "denyWrite: %s" % got["refuseSandbox"])


@pytest.mark.parametrize("how", ["mounted", "idle automount", "through a symlink"])
def test_a_folder_on_a_network_mount_is_refused_to_the_file_tools_only(rw, how):
    share, table = rw.T / "share", rw.T / "mounts"
    data = rw.T / "data-w"
    if how == "through a symlink":
        data.rmdir()
        share.mkdir()
        data.symlink_to(share)
    else:
        share = data
    kind = "nfs4" if how != "idle automount" else "nfs"
    table.write_text("# a comment nfs\n/dev/sda1 / ext4 rw 0 0\nsystemd-1 %s autofs rw 0 0\nhost:/x %s %s rw 0 0\n"
                     % (share, share, kind))
    rw.env["FLEET_MOUNT_TABLES"] = "%s:%s" % (rw.T / "absent", table)
    r, s = launch(rw, "keeper-canonical")
    got = lists(s)
    chk(str(data) not in got["refuseSandbox"], "the sandbox list leaves it out", "denyWrite: %s" % got["refuseSandbox"])
    chk(edit_rule(str(data)) in got["deny"], "the file tools are denied it", "deny: %s" % got["deny"])
    chk(str(rw.T / "site") in got["refuseSandbox"], "a local folder stays", "denyWrite: %s" % got["refuseSandbox"])
    out = rw.run("access", "keeper-canonical").out
    chk("no sandbox refusal: %s" % data in out, "`access` says so", out)


def test_a_network_folder_inside_one_the_seat_writes_stays_refused_both_ways(rw):
    inner = rw.T / "data-k" / "inner"
    inner.mkdir()
    reach_record(rw, {**CLAIMS, "writer-canonical": ("writer", "writer", ["site"], ["data-k/inner"])})
    (rw.T / "mounts").write_text("host:/x %s nfs4 rw 0 0\n" % inner)
    rw.env["FLEET_MOUNT_TABLES"] = str(rw.T / "mounts")
    r, s = launch(rw, "keeper-canonical")
    got = lists(s)
    chk(str(inner) in got["refuseSandbox"], "denyWrite keeps it", "denyWrite: %s" % got["refuseSandbox"])


def test_the_repository_holding_the_launch_directory_is_never_refused(rw):
    r, s = launch(rw, "coord-canonical")
    got = lists(s)
    site = str(rw.T / "site")
    chk(site not in got["refuseSandbox"] and edit_rule(site) not in got["deny"],
        "the coordinating seat is not refused the repository it starts in", "site is refused: %s %s" % (got["refuseSandbox"], got["deny"]))
    start = [edit_rule("%s/%s" % (d, f), tree=False) for d in (site, site + "/sub") for f in START_FILES]
    git = [edit_rule(site + "/.git/hooks"), edit_rule(site + "/.git/config", tree=False)]
    chk(all(not d.startswith(edit_rule(site)[:-3]) or d in start + git for d in got["deny"]),
        "nothing under that repository is refused but its git settings and the files Claude Code starts programs from",
        "deny: %s" % got["deny"])
    a = rw.run("access", "coord-canonical")
    chk(seq(a.out, "not refused:", site, "holds this seat's launch directory"),
        "the printed access names the exception", a.out)


def test_a_refusal_that_would_close_a_seats_own_folder_refuses_the_launch(rw):
    # keeper's data folder lies inside the repository `site`, which writer holds: refusing `site` to keeper
    # would be fine, but refusing it to keeper while keeper looks after a folder inside it closes that folder.
    claims = dict(CLAIMS)
    claims["keeper-canonical"] = ("keeper", "keeper", ["docs"], ["site/inner"])
    reach_record(rw, claims)
    r, s = launch(rw, "keeper-canonical")
    inner, site = str(rw.T / "site" / "inner"), str(rw.T / "site")
    chk(r.rc != 0 and s is None and inner in r.out and site in r.out,
        "the launch is refused, naming both paths", "up (rc=%s): %s / %s" % (r.rc, r.out, rw.launches()))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc != 0 and inner in a.out and site in a.out, "access says the same", "access (rc=%s): %s" % (a.rc, a.out))
    # Control: the same seat starts when its folder is outside `site`.
    reach_record(rw)
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "control: the seat starts with its folder elsewhere", "up (rc=%s): %s" % (r.rc, r.out))


def test_an_unreadable_record_refuses_the_launch(rw):
    (rw.T / "rec.yaml").write_text("projects: [\n")
    r, s = launch(rw, "writer-canonical")
    chk(r.rc != 0 and s is None, "an unreadable record starts nothing", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "writer-canonical")
    chk(a.rc == 2, "access refuses too", "access (rc=%s): %s" % (a.rc, a.out))


# ============================================================================== a write folder over a live-data path
# A folder that is granted for writing and also denied for reading and writing (a live-data path) is left
# READABLE by the sandbox, so a launch whose write folder is, or lies inside, a live-data path is refused.

def live_record(fx, live, claims=None, extra_by_seat=None, repo_over=None, vault_extra=""):
    """The reach record, plus a project `vault` that declares LIVE (record paths, as written) as liveDataPaths.
    REPO_OVER moves the project `docs` to another path under the devel root, as a git repository."""
    reach_record(fx, claims, extra_by_seat)
    text = (fx.T / "rec.yaml").read_text()
    if live is not None:
        text += "  vault:\n    path: vault\n    scope: vault\n    liveDataPaths: [%s]\n%s" % (
            ", ".join('"%s"' % l for l in live), vault_extra)
    if repo_over:
        text = text.replace("  docs:\n    path: docs\n", "  docs:\n    path: %s\n" % repo_over)
        (fx.T / repo_over).mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(fx.T / repo_over), "init", "-q"], check=True, env=fx.env, capture_output=True)
    (fx.T / "rec.yaml").write_text(text)
    fx.env["FLEET_USER_SETTINGS"] = str(fx.T / "user-settings.json")


def refused_over(fx, seat, folder, live, label=None):
    """The launch of SEAT is refused with the line that names the seat, the write folder and the live-data
    path (and its LABEL, when given), and starts nothing; `access` prints the same line and exits non-zero."""
    r, s = launch(fx, seat)
    line = [l for l in r.out.splitlines() if "live-data path" in l]
    chk(r.rc != 0 and s is None and not fx.launches().strip(),
        "the launch of %s is refused and starts nothing" % seat, "up (rc=%s): %s / %s" % (r.rc, r.out, fx.launches()))
    chk(line and seat in line[0] and str(folder) in line[0] and str(live) in line[0],
        "the refusal names the seat, the write folder and the live-data path", "up said: %s" % r.out)
    chk(label is None or (line and label in line[0]), "the refusal says which write folder it is (%s)" % label,
        "up said: %s" % r.out)
    a = fx.run("access", seat)
    said = line[0][line[0].index("refusing to start"):]
    chk(a.rc != 0 and said in a.out, "access prints the same line and exits non-zero", "access (rc=%s): %s" % (a.rc, a.out))


def test_a_data_folder_equal_to_a_live_data_path_refuses_the_launch(rw):
    live = rw.T / "data-k"
    live_record(rw, [str(live)])
    refused_over(rw, "keeper-canonical", live, live)


def test_a_data_folder_inside_a_live_data_path_refuses_the_launch(rw):
    live = rw.T / "vault-data"
    claims = {**CLAIMS, "keeper-canonical": ("keeper", "keeper", ["docs"], ["vault-data/inner"])}
    live_record(rw, [str(live)], claims)
    refused_over(rw, "keeper-canonical", live / "inner", live)


def test_a_written_repository_inside_a_live_data_path_refuses_the_launch(rw):
    live = rw.T / "vault-group"
    live_record(rw, [str(live)], repo_over="vault-group/docs")
    refused_over(rw, "keeper-canonical", live / "docs", live)


@pytest.mark.parametrize("spelling", ["{live}", "{live}/", "{live}/sub/..", "{live}/./inner", "~/{rel}"])
def test_a_launch_file_write_folder_over_a_live_data_path_refuses_the_launch(rw, spelling):
    live = rw.T / "vault-data"
    rel = os.path.relpath(live, rw.T)
    rw.env["HOME"] = str(rw.T)
    ss = rw.T / "ss"
    (ss / "seats").mkdir(parents=True)
    (ss / "seats" / "k.json").write_text(json.dumps(
        {"sandbox": {"filesystem": {"allowWrite": [spelling.format(live=live, rel=rel)]}}}))
    live_record(rw, [str(live)], extra_by_seat={"keeper-canonical": "    canonicalLaunchSettings: seats/k.json\n"})
    rw.env["FLEET_SEAT_SETTINGS_ROOT"] = str(ss)
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc != 0 and s is None and "live-data path" in r.out and str(live) in r.out and "keeper-canonical" in r.out,
        "a launch-file allowWrite over a live-data path (%s) refuses the launch" % spelling, "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc != 0 and "live-data path" in a.out, "access refuses too", "access (rc=%s): %s" % (a.rc, a.out))


def test_a_live_data_path_of_another_project_refuses_the_launch(rw):
    # The live-data path is declared by the project of keeper-canonical; the folder is writer-canonical's.
    live = rw.T / "data-w"
    live_record(rw, None, extra_by_seat={"keeper-canonical": '    liveDataPaths: ["%s"]\n' % live})
    refused_over(rw, "writer-canonical", live, live)


def test_a_write_folder_that_contains_a_live_data_path_is_a_note_and_no_refusal(rw):
    live = rw.T / "data-k" / "db"
    live_record(rw, [str(live), str(rw.T / "data-k" / "db2")])
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    chk(str(rw.T / "data-k") in lists(s)["write"], "the folder is granted as before", "allowWrite: %s" % lists(s)["write"])
    a = rw.run("access", "keeper-canonical")
    notes = [l for l in a.out.splitlines() if l.strip().startswith("note: ") and "live-data path" in l]
    chk(a.rc == 0 and len(notes) == 2 and str(live) in notes[0] and str(rw.T / "data-k") in notes[0],
        "access prints one note for each folder and live-data path pair, and exits 0", "access (rc=%s): %s" % (a.rc, a.out))


def platform_tool(fx, folds):
    """A wrapper that runs the tool under test with its platform decision (path_case_folds) fixed to FOLDS: True
    is macOS, whose file system ignores case by default, and False is Linux. sys.argv[0] stays the tool's own
    path, so it finds the files installed beside it."""
    w = fx.T / ("tool-folds-%s" % folds)
    w.write_text("#!%s\nimport importlib.machinery, importlib.util, sys\nsys.dont_write_bytecode = True\n"
                 "sys.argv[0] = %r\nloader = importlib.machinery.SourceFileLoader('fleet_canonicals_platform', sys.argv[0])\n"
                 "mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('fleet_canonicals_platform', loader))\n"
                 "loader.exec_module(mod)\nmod.path_case_folds = lambda: %r\nsys.exit(mod.main(sys.argv[1:]))\n"
                 % (sys.executable, str(base.TOOL), folds))
    w.chmod(0o755)
    return w


@pytest.mark.parametrize("verb", ["up", "access"])
def test_on_macos_a_write_folder_that_differs_only_in_case_from_a_live_data_path_refuses_the_launch(rw, verb):
    # The data folder data-k exists; the live-data path is the same name in capitals, which macOS reads as the
    # same folder. Linux does not, so there the seat starts.
    live = rw.T / "DATA-K"
    live_record(rw, [str(live)])
    rw.launchlog.write_text("")
    r = rw.run(verb, "keeper-canonical", tool=platform_tool(rw, True))
    line = [l for l in r.out.splitlines() if "live-data path" in l]
    chk(r.rc != 0 and line and str(rw.T / "data-k") in line[0] and str(live) in line[0] and not rw.launches().strip(),
        "on macOS, `%s` refuses a data folder that differs only in case from a live-data path" % verb,
        "%s (rc=%s): %s / %s" % (verb, r.rc, r.out, rw.launches()))
    r = rw.run(verb, "keeper-canonical", tool=platform_tool(rw, False))
    chk(r.rc == 0 and "live-data path" not in r.out, "on Linux, `%s` does not" % verb, "%s (rc=%s): %s" % (verb, r.rc, r.out))


def test_on_macos_a_write_folder_that_contains_a_case_differing_live_data_path_is_a_note(rw):
    live = rw.T / "Data-K" / "db"
    live_record(rw, [str(live)])
    a = rw.run("access", "keeper-canonical", tool=platform_tool(rw, True))
    notes = [l for l in a.out.splitlines() if l.strip().startswith("note: ") and "live-data path" in l]
    chk(a.rc == 0 and len(notes) == 1 and str(live) in notes[0], "on macOS, access notes the case-differing path",
        "access (rc=%s): %s" % (a.rc, a.out))
    a = rw.run("access", "keeper-canonical", tool=platform_tool(rw, False))
    chk(a.rc == 0 and "live-data path" not in a.out, "on Linux, it does not", "access (rc=%s): %s" % (a.rc, a.out))


def test_the_platform_decision_is_macos_alone():
    spec = spec_from_file_location("fleet_canonicals_platform_check", base.TOOL,
                                   loader=SourceFileLoader("fleet_canonicals_platform_check", str(base.TOOL)))
    mod = module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    chk(mod.path_case_folds() == (sys.platform == "darwin"), "paths fold case on macOS and nowhere else",
        "path_case_folds() is %s on %s" % (mod.path_case_folds(), sys.platform))
    real = sys.platform
    try:
        for plat, want in (("darwin", True), ("linux", False)):
            sys.platform = plat
            chk(mod.path_case_folds() is want, "path_case_folds() on %s is %s" % (plat, want), "it was not")
            chk(mod.glob_matches(["a", "B*"], ["A", "bc"]) is want, "the matcher folds case on %s: %s" % (plat, want),
                "it did not")
    finally:
        sys.platform = real


def test_an_unusable_live_data_declaration_refuses_the_launch(rw):
    live_record(rw, ["relative/path"])
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc != 0 and s is None and not rw.launches().strip(), "an unusable record starts nothing",
        "up (rc=%s): %s / %s" % (r.rc, r.out, rw.launches()))
    chk("liveDataPaths" in r.out or "live-data" in r.out, "the refusal says what could not be read", r.out)
    a = rw.run("access", "keeper-canonical")
    chk(a.rc == 2, "access refuses too", "access (rc=%s): %s" % (a.rc, a.out))


@pytest.mark.parametrize("verb", [["up"], ["up", "--dry-run"], ["refresh", "--dry-run"], ["refresh"],
                                  ["resume", "--fork"], ["resume", "--fork", "--dry-run"], ["init", "--dry-run"]])
def test_every_verb_that_starts_a_seat_refuses_the_overlap(rw, verb):
    live = rw.T / "data-k"
    live_record(rw, [str(live)])
    rw.launchlog.write_text("")
    env = {}
    if verb[0] == "resume":
        # A stopped session of the seat with a transcript, so that `resume` has one to start again.
        uuid = "5e5a1e0f-0000-4000-8000-000000000002"
        tr = rw.T / "transcripts" / "proj"
        tr.mkdir(parents=True)
        (tr / (uuid + ".jsonl")).write_text('{"type":"user","timestamp":"2026-01-01T00:00:00.000Z"}\n')
        listing = rw.agents("live-agents.json", [{"pid": None, "id": "5e5a1e0f", "name": "keeper-canonical",
                                                  "sessionId": uuid, "startedAt": 1000, "cwd": str(rw.T / "keeper")}])
        env = {"FLEET_AGENTS_JSON_CMD": rw.cat(listing), "FLEET_TRANSCRIPT_DIR": str(rw.T / "transcripts")}
    r = rw.run(verb[0], *verb[1:], "keeper-canonical", env=env)
    chk(r.rc != 0 and "live-data path" in r.out and "keeper-canonical" in r.out and str(live) in r.out,
        "`%s` refuses a seat whose write folder is a live-data path" % " ".join(verb), "rc=%s: %s" % (r.rc, r.out))
    chk(not rw.launches().strip() and "would start" not in r.out, "`%s` starts nothing and plans no start" % " ".join(verb),
        "launches: %s / %s" % (rw.launches(), r.out))


def test_a_record_with_no_overlap_starts_as_before(rw):
    live_record(rw, [str(rw.T / "elsewhere"), str(rw.T / "data-k-other")])
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc == 0 and "live-data" not in a.out, "access is clean", "access (rc=%s): %s" % (a.rc, a.out))
    live_record(rw, None)
    r2, s2 = launch(rw, "keeper-canonical")
    chk(r2.rc == 0 and lists(s2) == lists(s), "a record with no live-data path passes the same lists", "%s vs %s" % (s, s2))


# ---------------------------------------------------------------------- the launch directory is a write folder
# The sandbox lets a session write its launch directory with no list entry, so the launch directory is
# checked as a write folder too, whether or not the record gives the seat any canonicalWrites or canonicalData.

NO_REACH = {"keeper-canonical": ("keeper", "keeper", [], [])}
INSIDE = {"keeper-canonical": ("keeper", "vault-group/keeper", [], [])}


@pytest.mark.parametrize("reach", [True, False], ids=["with-reach", "no-reach"])
@pytest.mark.parametrize("where", ["equal", "inside"])
def test_a_launch_directory_over_a_live_data_path_refuses_the_launch(rw, reach, where):
    if where == "equal":
        claims, live = (CLAIMS if reach else NO_REACH), rw.T / "keeper"
    else:
        claims = {**CLAIMS, "keeper-canonical": ("keeper", "vault-group/keeper", ["docs"], ["data-k"])} if reach else INSIDE
        live = rw.T / "vault-group"
    live_record(rw, [str(live)], claims)
    folder = rw.T / ("keeper" if where == "equal" else "vault-group/keeper")
    refused_over(rw, "keeper-canonical", folder, live, label="launch directory")


def test_a_launch_directory_that_contains_a_live_data_path_is_a_note_and_no_refusal(rw):
    live = rw.T / "keeper" / "db"
    live_record(rw, [str(live)])
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    notes = [l for l in a.out.splitlines() if l.strip().startswith("note: ") and "launch directory" in l]
    chk(a.rc == 0 and len(notes) == 1 and str(live) in notes[0], "access prints one note naming the launch directory",
        "access (rc=%s): %s" % (a.rc, a.out))


def test_a_launch_directory_elsewhere_starts_as_before(rw):
    live_record(rw, [str(rw.T / "keeper-other"), str(rw.T / "keepe")], NO_REACH)
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc == 0 and "live-data" not in a.out, "access is clean", "access (rc=%s): %s" % (a.rc, a.out))


@pytest.mark.parametrize("verb", [["up", "--dry-run"], ["refresh", "--dry-run"], ["refresh"], ["init", "--dry-run"]])
def test_every_verb_refuses_a_launch_directory_over_a_live_data_path(rw, verb):
    live = rw.T / "keeper"
    live_record(rw, [str(live)], NO_REACH)
    rw.launchlog.write_text("")
    r = rw.run(verb[0], *verb[1:], "keeper-canonical")
    chk(r.rc != 0 and "live-data path" in r.out and "launch directory" in r.out and str(live) in r.out,
        "`%s` refuses" % " ".join(verb), "rc=%s: %s" % (r.rc, r.out))
    chk(not rw.launches().strip() and "would start" not in r.out, "`%s` starts nothing" % " ".join(verb),
        "launches: %s / %s" % (rw.launches(), r.out))


# ---------------------------------------------------------------------- symlinks: compared as written and resolved

def link(fx, name, target):
    """A symlink NAME under the case's folder to TARGET (a folder made here), both fixture paths."""
    (fx.T / target).mkdir(parents=True, exist_ok=True)
    (fx.T / name).symlink_to(fx.T / target)
    return fx.T / name


def test_a_data_folder_that_is_a_symlink_to_a_live_data_path_refuses_the_launch(rw):
    link(rw, "link-k", "real-live")
    claims = {**CLAIMS, "keeper-canonical": ("keeper", "keeper", ["docs"], ["link-k"])}
    live_record(rw, [str(rw.T / "real-live")], claims)
    refused_over(rw, "keeper-canonical", rw.T / "link-k", rw.T / "real-live")


def test_a_data_folder_under_a_symlink_to_a_live_data_path_refuses_the_launch(rw):
    link(rw, "link-k", "real-live")
    claims = {**CLAIMS, "keeper-canonical": ("keeper", "keeper", ["docs"], ["link-k/inner"])}
    live_record(rw, [str(rw.T / "real-live")], claims)
    refused_over(rw, "keeper-canonical", rw.T / "link-k" / "inner", rw.T / "real-live")


def test_a_live_data_path_that_is_a_symlink_to_a_data_folder_refuses_the_launch(rw):
    link(rw, "live-link", "data-k")
    live_record(rw, [str(rw.T / "live-link")])
    refused_over(rw, "keeper-canonical", rw.T / "data-k", rw.T / "live-link")


def test_a_data_folder_inside_a_target_of_a_live_data_symlink_refuses_the_launch(rw):
    link(rw, "live-link", "vault-data")
    claims = {**CLAIMS, "keeper-canonical": ("keeper", "keeper", ["docs"], ["vault-data/inner"])}
    live_record(rw, [str(rw.T / "live-link")], claims)
    refused_over(rw, "keeper-canonical", rw.T / "vault-data" / "inner", rw.T / "live-link")


def test_a_symlink_that_leads_elsewhere_starts_as_before(rw):
    link(rw, "link-k", "elsewhere-real")
    link(rw, "live-link", "other-real")
    claims = {**CLAIMS, "keeper-canonical": ("keeper", "keeper", ["docs"], ["link-k"])}
    live_record(rw, [str(rw.T / "live-link")], claims)
    r, s = launch(rw, "keeper-canonical")
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))


def test_a_launch_directory_that_is_a_symlink_to_a_live_data_path_refuses_the_launch(rw):
    (rw.T / "keeper").rmdir()
    link(rw, "keeper", "real-live")
    live_record(rw, [str(rw.T / "real-live")], NO_REACH)
    refused_over(rw, "keeper-canonical", rw.T / "keeper", rw.T / "real-live", label="launch directory")


# ---------------------------------------------------------------------- globs: matched as text, never expanded

def glob_launch(rw, entries, live, home=False):
    """Start keeper-canonical whose launch file lists ENTRIES (as written) in allowWrite, with LIVE (paths)
    as the live-data paths; no folder of LIVE is made, so a match cannot come from the disk."""
    ss = rw.T / "ss"
    (ss / "seats").mkdir(parents=True, exist_ok=True)
    (ss / "seats" / "k.json").write_text(json.dumps({"sandbox": {"filesystem": {"allowWrite": entries}}}))
    if home:
        rw.env["HOME"] = str(rw.T)
    live_record(rw, [str(l) for l in live],
                extra_by_seat={"keeper-canonical": "    canonicalLaunchSettings: seats/k.json\n"})
    rw.env["FLEET_SEAT_SETTINGS_ROOT"] = str(ss)
    return launch(rw, "keeper-canonical")


# (glob under the fixture folder, live-data path under it): the glob can match the path or one inside it.
# A trailing /** is no glob: Linux reads it as the folder before it (the cases at the end of the list).
GLOB_REFUSED = [
    ("vault-d*", "vault-data"), ("vault-dat?", "vault-data"), ("vault-[a-z]ata", "vault-data"),
    ("vault-{data,other}", "vault-data"), ("vault-data/in*", "vault-data"),
    ("vault-d*/inner/deep*", "vault-data/inner"), ("**/db", "a/b/db"),
    ("a/**/db", "a/b/c/db"), ("v*/*", "vault-data"),
    ("vault-data/**", "vault-data"), ("vault-data/inner/**", "vault-data"), ("vault-data/**/**", "vault-data"),
]


@pytest.mark.parametrize("pat,live", GLOB_REFUSED)
def test_a_glob_write_folder_that_matches_a_live_data_path_refuses_the_launch(rw, pat, live):
    folder = "%s/%s" % (rw.T, pat)
    r, s = glob_launch(rw, [folder], [rw.T / live])
    chk(r.rc != 0 and s is None and "live-data path" in r.out and folder in r.out and str(rw.T / live) in r.out
        and "keeper-canonical" in r.out, "the glob %s refuses a launch over %s" % (pat, live), "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc != 0 and "live-data path" in a.out, "access refuses too", "access (rc=%s): %s" % (a.rc, a.out))


def test_a_home_relative_glob_that_matches_a_live_data_path_refuses_the_launch(rw):
    r, s = glob_launch(rw, ["~/vault-d*"], [rw.T / "vault-data"], home=True)
    chk(r.rc != 0 and s is None and "~/vault-d*" in r.out, "a ~/ glob refuses", "up (rc=%s): %s" % (r.rc, r.out))


# (glob, live-data path): the glob matches only a folder that CONTAINS the path, so it is a note
GLOB_NOTED = [("vault-d*a", "vault-data/db"), ("*", "vault-data/db"), ("vault-*", "vault-data/in/db"),
              ("a/*/b", "a/b/b/c"), ("**", "vault-data"), ("a/**", "a/db"), ("a/**", "a/b/db")]


@pytest.mark.parametrize("pat,live", GLOB_NOTED)
def test_a_glob_write_folder_that_matches_a_folder_holding_a_live_data_path_is_a_note(rw, pat, live):
    folder = "%s/%s" % (rw.T, pat)
    r, s = glob_launch(rw, [folder], [rw.T / live])
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    notes = [l for l in a.out.splitlines() if l.strip().startswith("note: ") and "live-data path" in l]
    chk(a.rc == 0 and len(notes) == 1 and folder in notes[0] and str(rw.T / live) in notes[0],
        "access prints one note for the glob %s" % pat, "access (rc=%s): %s" % (a.rc, a.out))


@pytest.mark.parametrize("pat,live", [("other-*", "vault-data"), ("vault-?", "vault-data"), ("vault-[x-z]*", "vault-data"),
                                      ("a/*/db", "a/b/c/db"), ("vault-{x,y}", "vault-data"), ("v*/inner", "vault-data/db"),
                                      ("other/**", "vault-data")])
def test_a_glob_that_matches_nothing_near_a_live_data_path_starts_as_before(rw, pat, live):
    r, s = glob_launch(rw, ["%s/%s" % (rw.T, pat)], [rw.T / live])
    chk(r.rc == 0 and s is not None, "the seat starts", "up (rc=%s): %s" % (r.rc, r.out))
    a = rw.run("access", "keeper-canonical")
    chk(a.rc == 0 and "live-data" not in a.out, "access is clean", "access (rc=%s): %s" % (a.rc, a.out))


def test_a_glob_under_a_symlinked_prefix_that_matches_a_live_data_path_refuses_the_launch(rw):
    link(rw, "link-dir", "real-dir")
    (rw.T / "real-dir" / "vault-data").mkdir()
    folder = "%s/link-dir/vault-d*" % rw.T
    r, s = glob_launch(rw, [folder], [rw.T / "real-dir" / "vault-data"])
    chk(r.rc != 0 and s is None and "live-data path" in r.out, "the glob refuses through its symlinked prefix",
        "up (rc=%s): %s" % (r.rc, r.out))


def test_a_trailing_wildcard_folder_through_a_symlink_refuses_the_launch(rw):
    link(rw, "link-dir", "real-dir")
    r, s = glob_launch(rw, ["%s/link-dir/**" % rw.T], [rw.T / "real-dir"])
    chk(r.rc != 0 and s is None and "live-data path" in r.out, "`link/**` is the folder `link`, resolved",
        "up (rc=%s): %s" % (r.rc, r.out))


def test_a_glob_that_matches_a_live_data_symlink_target_refuses_the_launch(rw):
    link(rw, "live-link", "vault-data")
    r, s = glob_launch(rw, ["%s/vault-d*" % rw.T], [rw.T / "live-link"])
    chk(r.rc != 0 and s is None and "live-data path" in r.out, "the glob refuses through the live-data symlink",
        "up (rc=%s): %s" % (r.rc, r.out))


def test_a_glob_is_never_expanded_on_the_disk(rw):
    # `vault-data` exists as a folder but is no live-data path; the live-data path `vault-data-x` does not exist.
    (rw.T / "vault-data").mkdir()
    r, s = glob_launch(rw, ["%s/vault-data*" % rw.T], [rw.T / "vault-data-x"])
    chk(r.rc != 0 and s is None, "a glob matches the live-data path by its text, though it names no folder",
        "up (rc=%s): %s" % (r.rc, r.out))


def test_the_lists_join_the_launch_file_and_the_queue_grants(rw):
    ss = rw.T / "ss"
    (ss / "seats").mkdir(parents=True)
    (ss / "seats" / "w.json").write_text(json.dumps({
        "sandbox": {"filesystem": {"allowWrite": ["/own/one"], "denyWrite": ["/own/refused"]},
                    "excludedCommands": ["ls *"], "network": {"allowedDomains": ["example.org"]}},
        "permissions": {"allow": ["Bash(ls)"], "deny": ["Edit(/own/nope)"], "additionalDirectories": ["/own/dir"]}}))
    reach_record(rw, extra_by_seat={"writer-canonical": "    canonicalLaunchSettings: seats/w.json\n"})
    rw.env["FLEET_SEAT_SETTINGS_ROOT"] = str(ss)
    r, s = launch(rw, "writer-canonical")
    got = lists(s)
    q = str(rw.T / "requests" / "writer-canonical")
    chk(got["write"][:2] == ["/own/one", q] and str(rw.T / "site") in got["write"],
        "allowWrite: the file's entry, the queue's folder, then the record's", "allowWrite: %s" % got["write"])
    chk(got["refuseSandbox"][0] == "/own/refused" and str(rw.T / "docs") in got["refuseSandbox"],
        "denyWrite keeps the file's entry and adds the record's", "denyWrite: %s" % got["refuseSandbox"])
    chk(got["directories"][0] == "/own/dir" and str(rw.T / "site") in got["directories"],
        "additionalDirectories keeps the file's entry and adds the record's", "dirs: %s" % got["directories"])
    chk(got["deny"][0] == "Edit(/own/nope)" and any(d.startswith("Edit(/%s/requests/" % rw.T) for d in got["deny"])
        and edit_rule(str(rw.T / "docs")) in got["deny"],
        "deny keeps the file's rule, the queue's and the record's", "deny: %s" % got["deny"])
    chk(got["commands"] == ["ls *"] and got["hosts"] == ["example.org"] and got["allow"] == ["Bash(ls)"],
        "commands, hosts and allow rules of the file stand untouched", "got %s" % got)


def test_a_record_with_no_claims_gives_the_settings_it_always_gave(rw):
    claims = {k: (p, d, [], []) for k, (p, d, w, _) in CLAIMS.items()}
    reach_record(rw, claims)
    r, s = launch(rw, "keeper-canonical")
    q = rw.T / "requests"
    others = sorted({"writer-canonical", "coord-canonical", "director-canonical", "jeremy"})
    deny = ["Edit(/%s/%s/**)" % (q, n) for n in others] + ["Edit(/%s/%s)" % (q, f) for f in ("audit.jsonl", "PAUSED", ".serve.lock")]
    root = (rw.state / "keeper-canonical.tmproot").read_text().rstrip("\n")
    want = ('{"env":{"CLAUDE_CODE_TMPDIR":"%s"},"sandbox":{"filesystem":{"allowWrite":["%s/keeper-canonical"]}},"permissions":{"deny":%s}}'
            % (root, q, json.dumps(deny, separators=(",", ":"))))
    chk(want in rw.launches(), "no seat declares a claim: the --settings is what it was, byte for byte",
        "wanted %s in %s (rc=%s: %s)" % (want, rw.launches(), r.rc, r.out))


# ============================================================================== access prints what a launch passes

@pytest.mark.parametrize("seat", list(CLAIMS))
def test_access_is_what_the_launch_passes(rw, seat):
    rw.env["FLEET_USER_SETTINGS"] = str(rw.T / "user-settings.json")
    r, s = launch(rw, seat)
    a = rw.run("access", "--json", seat)
    doc = json.loads(a.out)
    printed = {k: [g["value"] for g in doc["grants"][k]] for k in CATS}
    passed = lists(s)
    for k in CATS:
        chk(printed[k] == passed[k], "access lists the launch's %s exactly" % k, "access %s vs launch %s" % (printed[k], passed[k]))
    text = rw.run("access", seat).out
    for k in CATS:
        for v in passed[k]:
            chk(v in text, "the text prints %s (%s)" % (v, k), text)


def test_the_dry_run_of_init_prints_the_access_even_for_a_seat_that_has_run(rw):
    a = rw.run("access", "writer-canonical")
    chk(a.rc == 0, "access works", a.out)
    # The seat has a handoff pointer and a transcript under its launch directory: init refuses it, and still prints.
    itd = rw.T / "init-transcripts"
    key = itd / re.sub(r"[^A-Za-z0-9]", "-", str(rw.T / "writer"))
    key.mkdir(parents=True)
    (key / "s1.jsonl").write_text('{"type":"agent-name","agentName":"writer-canonical","sessionId":"s1"}\n')
    r = rw.run("init", "--dry-run", "writer-canonical", env={"FLEET_TRANSCRIPT_DIR": itd})
    chk(r.rc != 0 and r.out.startswith(a.out), "a seat that has run is refused, after its access is printed", "init (rc=%s): %s" % (r.rc, r.out))
    chk(str(rw.T / "site") in r.out, "the printed access names a folder the seat may write", r.out)
    # A seat that never ran: the access, then the usual dry run.
    (rw.state / "keeper-canonical.handoff").unlink()
    r = rw.run("init", "--dry-run", "keeper-canonical")
    k = rw.run("access", "keeper-canonical")
    chk(r.rc == 0 and r.out.startswith(k.out) and "would init" in r.out, "a seat that never ran gets its access, then `would init`",
        "init (rc=%s): %s" % (r.rc, r.out))


def test_access_names_the_shared_settings_apart_and_what_it_cannot_see(rw):
    (rw.T / "user-settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(echo user)"]}}))
    d = rw.T / "writer" / ".claude"
    d.mkdir()
    (d / "settings.local.json").write_text(json.dumps({"sandbox": {"excludedCommands": ["project-tool *"]}}))
    r = rw.run("access", "writer-canonical")
    chk(seq(r.out, "Shared settings a launch does not pass", "user-settings.json", "Bash(echo user)",
            "settings.local.json", "project-tool *", "What it cannot see"),
        "the shared grants come in a part of their own, then the limits", r.out)
    doc = json.loads(rw.run("access", "--json", "writer-canonical").out)
    chk("Bash(echo user)" in doc["user"]["grants"]["allow"] and
        any("project-tool *" in f["grants"]["commands"] for f in doc["files"]),
        "the JSON carries both", json.dumps(doc["files"]))
    chk("project-tool *" not in lists(launch(rw, "writer-canonical")[1])["commands"],
        "and a launch does not pass them", "")


def test_the_help_and_the_usage_describe_access(rw):
    h = rw.run("help").out
    chk(seq(h, "access", "canonicalWrites", "--compare", "WHAT IT CANNOT SEE"), "the usage describes the verb and its limits", h)


# ============================================================================== --save and --compare

def save(rw, name):
    f = rw.T / name
    r = rw.run("access", "--all", "--save", f)
    chk(r.rc == 0 and f.is_file(), "access --all --save writes %s" % name, "save (rc=%s): %s" % (r.rc, r.out))
    return f


def compare(rw, before, after, *extra):
    return rw.run("access", "--compare", before, after, *extra)


HM = "/h"      # the home folder the hand-made files below were "saved" under
LAUNCH = HM + "/w"


def entry(launch=LAUNCH, grants=None, files=None):
    """One saved seat. GRANTS maps a category to values ("v" or ("v", "record: x")) of the launch; FILES maps a
    project settings file name to its categories (kept under the launch directory's .claude)."""
    g = {c: [] for c in CATS}
    for cat, vals in (grants or {}).items():
        g[cat] = [{"value": v, "from": "launch file"} if isinstance(v, str) else {"value": v[0], "from": v[1]} for v in vals]
    fl = [{"path": "%s/.claude/%s" % (launch, n), "present": True, "grants": {c: list(gr.get(c, [])) for c in CATS}}
          for n, gr in (files or {}).items()]
    return {"seat": "x", "launchDir": launch, "grants": g, "notes": [], "files": fl}


def snap(rw, name, seats=None, user=None, version=2, home=HM):
    """Write a saved access file by hand: SEATS maps a name to an entry, USER is the shared settings' categories."""
    doc = {"user": {"path": home + "/.claude/settings.json", "present": True,
                    "grants": {c: list((user or {}).get(c, [])) for c in CATS}},
           "seats": {n: dict(e, seat=n) for n, e in (seats or {"s-canonical": entry()}).items()}}
    if version is not None:
        doc["version"] = version
    if version == 2:
        doc["home"] = home
    f = rw.T / name
    f.write_text(json.dumps(doc))
    return f


def gain_lines(out):
    return [l for l in out.splitlines() if l.startswith("  GAIN")]


def one(rw, before, after, *extra):
    """Compare two hand-made files of one seat; (result, its gain lines)."""
    r = compare(rw, snap(rw, "b.json", **before), snap(rw, "a.json", **after), *extra)
    return r, gain_lines(r.out)


def seat(**kw):
    return {"seats": {"s-canonical": entry(**kw)}}


def with_user(d, **user):
    return dict(d, user=user)


# ---------------------------------------------------------------- the saved files

def test_the_present_save_writes_a_version_and_the_home_folder(rw):
    doc = json.loads(save(rw, "s.json").read_text())
    chk(doc.get("version") == 2 and doc.get("home") == str(rw.env.get("HOME") or os.environ["HOME"]),
        "a saved file carries its version and the home folder its `~` means", "keys: %s" % {k: doc.get(k) for k in ("version", "home")})


def test_compare_of_two_equal_files_gains_nothing(rw):
    a, b = save(rw, "a.json"), save(rw, "b.json")
    r = compare(rw, a, b)
    chk(r.rc == 0 and "no seat gains or loses anything" in r.out, "equal files: exit 0", "compare (rc=%s): %s" % (r.rc, r.out))


def test_compare_reads_a_version_1_file_and_refuses_an_unknown_version(rw):
    g = {"write": [HM + "/x"]}
    old = snap(rw, "old.json", version=1)
    same = snap(rw, "same.json", version=2)
    r = compare(rw, old, same)
    chk(r.rc == 0, "a file from the earlier `--save` (version 1) is still read", "compare (rc=%s): %s" % (r.rc, r.out))
    for v in (3, 0, None, "2"):
        bad = snap(rw, "bad.json", version=v)
        for pair in ((bad, same), (same, bad)):
            r = compare(rw, *pair)
            chk(r.rc == 2 and "version" in r.out, "version %r is refused with exit 2 and a message" % (v,), "compare (rc=%s): %s" % (r.rc, r.out))


def test_compare_exits_2_for_a_file_it_cannot_read(rw):
    good = save(rw, "good.json")
    bad = rw.T / "bad.json"
    bad.write_text("not json")
    skew = rw.T / "skew.json"
    skew.write_text(json.dumps({"version": 2, "user": {"grants": {"write": "no"}}, "seats": {}}))
    for pair in ((good, rw.T / "missing.json"), (rw.T / "missing.json", good), (good, bad), (bad, good), (good, skew)):
        r = compare(rw, *pair)
        chk(r.rc == 2, "an unreadable file is exit 2 (%s)" % [p.name for p in pair], "compare (rc=%s): %s" % (r.rc, r.out))


# ---------------------------------------------------------------- point 1: the whole reach, and where a grant comes from

def test_a_grant_that_moved_from_a_project_file_to_the_launch_is_no_gain(rw):
    r, g = one(rw, seat(files={"settings.local.json": {"write": [HM + "/x"], "commands": ["tool *"], "hosts": ["a.example"]}}),
               seat(grants={"write": [HM + "/x"], "commands": ["tool *"], "hosts": ["a.example"]}))
    chk(r.rc == 0 and not g, "a grant that only moved between sources is no gain", "compare (rc=%s): %s" % (r.rc, r.out))
    chk(seq(r.out, "moved", "3 grants moved between sources"), "the moves are counted in one line", r.out)
    chk(r.out.count("\n") <= 3, "and take no more than that line", r.out)


def test_a_grant_that_moved_from_the_user_settings_to_the_launch_is_no_gain(rw):
    r, g = one(rw, with_user(seat(), write=[HM + "/x"], allow=["Bash(t)"]), seat(grants={"write": [HM + "/x"], "allow": ["Bash(t)"]}))
    chk(r.rc == 0 and not g, "moving from the shared settings is no gain either", r.out)


def test_a_gain_names_where_it_comes_from(rw):
    r, g = one(rw, seat(), seat(files={"settings.local.json": {"hosts": ["a.example"]}}))
    chk(r.rc == 1 and len(g) == 1 and "[from the launch directory's settings.local.json]" in g[0], "a gain from a project file says so", r.out)
    r, g = one(rw, seat(), seat(grants={"commands": ["tool *"]}))
    chk(r.rc == 1 and "[from the launch (launch file)]" in g[0], "a gain from the launch says so", r.out)


def test_a_gain_in_the_shared_settings_reaches_every_seat_and_is_printed_once(rw):
    two = {"seats": {"a-canonical": entry(launch=HM + "/a"), "b-canonical": entry(launch=HM + "/b")}}
    r, g = one(rw, two, with_user(two, allow=["Bash(new)"]))
    chk(r.rc == 1 and len(g) == 1 and "Bash(new)" in g[0] and "every seat (from the shared user settings)" in r.out,
        "one line, for every seat", "compare (rc=%s): %s" % (r.rc, r.out))


def test_the_reach_is_the_launch_the_project_files_and_the_user_settings_together(rw):
    # The refusal sits in the user settings, the grant in the launch: together the seat cannot write the place.
    r, g = one(rw, seat(), with_user(seat(grants={"write": [HM + "/x"]}), refuseSandbox=[HM + "/x"]))
    chk(r.rc == 0 and not g, "a user-settings refusal covers a launch grant", r.out)
    # And a refusal in a project file covers a grant of the user settings.
    r, g = one(rw, seat(), with_user(seat(files={"settings.json": {"refuseSandbox": [HM + "/x"]}}), write=[HM + "/x"]))
    chk(r.rc == 0 and not g, "a project-file refusal covers a user grant", r.out)


def test_compare_counts_a_gain_in_the_shared_user_settings(rw):
    before = save(rw, "before.json")
    (rw.T / "user-settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(new)"]}}))
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and seq(r.out, "every seat (from the shared user settings)", "GAIN", "Bash(new)"),
        "a new allow rule in the user settings is a gain", "compare (rc=%s): %s" % (r.rc, r.out))
    # A project settings file of a seat's launch repository is part of that seat's reach.
    d = rw.T / "keeper" / ".claude"
    d.mkdir()
    (d / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(proj)"]}}))
    third = save(rw, "third.json")
    r = compare(rw, after, third)
    chk(r.rc == 1 and seq(r.out, "keeper-canonical", "GAIN", "Bash(proj)"), "so is one in a project file", r.out)


# ---------------------------------------------------------------- point 2: paths are places

@pytest.mark.parametrize("old,new", [
    ("~/x", HM + "/x"), (HM + "/x/", HM + "/x"), ("~/x/", "~/x"), (HM + "/x", HM + "/y/../x"), (HM + "/x", "/" + HM + "/x"),
])
def test_one_place_written_two_ways_is_no_gain_and_no_loss(rw, old, new):
    r, g = one(rw, seat(grants={"write": [old], "directories": [old]}), seat(grants={"write": [new], "directories": [new]}))
    chk(r.rc == 0 and not g and "LOSS" not in r.out, "%s and %s are the same place" % (old, new), "compare (rc=%s): %s" % (r.rc, r.out))


def test_a_rule_and_a_directory_name_the_same_place(rw):
    r, g = one(rw, seat(grants={"directories": [HM + "/x"]}), seat(grants={"allow": ["Edit(/" + HM + "/x/**)"]}))
    chk(r.rc == 0 and not g, "Edit(//x/**) is the folder x, as a directory is", r.out)


def test_a_folder_inside_one_the_seat_could_already_write_is_no_gain(rw):
    r, g = one(rw, seat(grants={"write": [HM + "/x"], "directories": [HM + "/x"]}),
               seat(grants={"write": [HM + "/x", HM + "/x/sub"], "directories": [HM + "/x", "~/x/sub/deeper"]}))
    chk(r.rc == 0 and not g, "a folder under a writable one adds nothing", r.out)
    r, g = one(rw, seat(), seat(grants={"write": [LAUNCH + "/sub"], "directories": [LAUNCH + "/sub"]}))
    chk(r.rc == 0 and not g, "nor does one inside the launch directory", r.out)


def test_a_folder_that_widens_to_its_parent_is_a_gain(rw):
    r, g = one(rw, seat(grants={"write": [HM + "/x/sub"], "directories": [HM + "/x/sub"]}),
               seat(grants={"write": [HM + "/x"], "directories": [HM + "/x"]}))
    chk(r.rc == 1 and len(g) == 2 and all(HM + "/x " in l for l in g), "the parent is a gain, once for each kind of write", r.out)


def test_two_spellings_of_one_place_make_one_line(rw):
    r, g = one(rw, seat(), seat(grants={"write": [HM + "/x", "~/x/"], "directories": [HM + "/x", "~/x", "~/x/"]},
                                files={"settings.json": {"write": ["~/x"]}}))
    chk(len(g) == 2, "one line for each kind, however the place is written", r.out)


# ---------------------------------------------------------------- point 3: a refusal in force covers a sandbox grant

def test_a_sandbox_grant_covered_by_a_refusal_is_shown_and_is_no_gain(rw):
    r, g = one(rw, seat(), with_user(seat(grants={"write": [HM + "/x"]}), refuseSandbox=[HM + "/x/"]))
    chk(r.rc == 0 and not g and seq(r.out, HM + "/x", "granted, and refused by the shared user settings"),
        "granted, and refused by the shared settings", "compare (rc=%s): %s" % (r.rc, r.out))
    r, g = one(rw, seat(), with_user(seat(grants={"write": [HM + "/x/sub"]}), refuseSandbox=["~/x"]))
    chk(r.rc == 0 and not g and "granted, and refused by" in r.out, "a refusal of a parent covers it", r.out)


def test_a_refusal_in_any_source_beats_a_grant_in_any_source(rw):
    for place, where in (("launch", {"grants": {"refuseSandbox": [HM + "/x"]}}), ("a file", {"files": {"settings.json": {"refuseSandbox": [HM + "/x"]}}})):
        r, g = one(rw, seat(), with_user(seat(**where), write=[HM + "/x"]))
        chk(r.rc == 0 and not g and "granted, and refused by" in r.out, "a refusal in %s beats a user grant" % place, r.out)


def test_a_refusal_that_goes_away_uncovers_the_write_and_is_a_gain(rw):
    refused = with_user(seat(grants={"write": [HM + "/x"]}), refuseSandbox=[HM + "/x"])
    r, g = one(rw, refused, seat(grants={"write": [HM + "/x"]}))
    chk(r.rc == 1 and len(g) == 1 and "may now write " + HM + "/x with commands" in g[0], "the write the refusal covered is a gain", r.out)


def test_a_refusal_that_moved_between_sources_leaves_the_write_covered(rw):
    r, g = one(rw, with_user(seat(grants={"write": [HM + "/x"]}), refuseSandbox=[HM + "/x"]),
               seat(grants={"write": [HM + "/x"], "refuseSandbox": [HM + "/x"]}))
    chk(r.rc == 0 and not g, "still refused, from another source", r.out)


# ---------------------------------------------------------------- point 4: commands and the file tools stay apart

def test_a_folder_the_commands_could_write_and_the_file_tools_now_may_is_a_small_gain(rw):
    r, g = one(rw, seat(grants={"write": [HM + "/x"]}), seat(grants={"write": [HM + "/x"], "directories": [HM + "/x"]}))
    chk(r.rc == 1 and len(g) == 1 and
        "may now edit " + HM + "/x with the file tools without asking (its commands could already write it)" in g[0],
        "the gain is the file tools, worded as small", r.out)


def test_an_edit_allow_rule_is_a_file_tool_grant(rw):
    r, g = one(rw, seat(grants={"write": [HM + "/x"]}), seat(grants={"write": [HM + "/x"], "allow": ["Edit(/" + HM + "/x/**)"]}))
    chk(r.rc == 1 and len(g) == 1 and "may now edit " + HM + "/x with the file tools" in g[0], "Edit(//x/**) allows the file tools", r.out)
    r, g = one(rw, seat(), seat(grants={"allow": ["Write(/" + HM + "/y/**)"]}))
    chk(r.rc == 1 and "may now edit " + HM + "/y with the file tools" in g[0] and "could already" not in g[0], "so does Write, with no earlier reach", r.out)


def test_a_folder_the_file_tools_could_edit_and_the_commands_now_may_write_is_a_gain(rw):
    r, g = one(rw, seat(grants={"directories": [HM + "/x"]}), seat(grants={"directories": [HM + "/x"], "write": [HM + "/x"]}))
    chk(r.rc == 1 and len(g) == 1 and "may now write " + HM + "/x with commands in the sandbox (its file tools could already edit it)" in g[0],
        "the other direction is a gain too", r.out)


def test_a_file_tool_refusal_covers_a_file_tool_grant_and_not_a_command_grant(rw):
    both = {"write": [HM + "/x"], "directories": [HM + "/x"]}
    r, g = one(rw, seat(), seat(grants=dict(both, deny=["Edit(/" + HM + "/x/**)"])))
    chk(r.rc == 1 and len(g) == 1 and "with commands" in g[0] and "granted, and refused by" in r.out,
        "an Edit deny refuses the file tools only; the sandbox grant stands", r.out)
    r, g = one(rw, seat(), seat(grants=dict(both, refuseSandbox=[HM + "/x"])))
    chk(r.rc == 1 and len(g) == 1 and "with the file tools" in g[0], "a denyWrite refuses the commands only", r.out)


# ---------------------------------------------------------------- point 5: when a refusal that goes away is a gain

def test_a_refusal_that_goes_away_with_nothing_to_reach_is_no_gain(rw):
    r, g = one(rw, seat(grants={"refuseSandbox": [HM + "/x"], "deny": ["Edit(/" + HM + "/x/**)"]}), seat())
    chk(r.rc == 0 and not g, "nothing in the new reach covers the place: no gain", r.out)


def test_a_refusal_that_goes_away_where_the_reach_covers_it_is_a_gain(rw):
    wide = {"write": [HM], "directories": [HM]}
    r, g = one(rw, seat(grants=dict(wide, refuseSandbox=[HM + "/x"])), seat(grants=wide))
    chk(r.rc == 1 and any("no longer refused to commands in the sandbox: " + HM + "/x" in l for l in g), "the sandbox refusal, over a writable parent", r.out)
    r, g = one(rw, seat(grants=dict(wide, deny=["Edit(/" + HM + "/x/**)"])), seat(grants=wide))
    chk(r.rc == 1 and any("no longer refused to the file tools: " + HM + "/x" in l for l in g), "the Edit deny, over an added directory", r.out)


def test_a_refusal_that_goes_away_where_the_file_tools_could_reach_it_is_a_gain(rw):
    # Only the file tools reach it (a directory), and the sandbox refusal goes: the file tools are not bound by
    # the sandbox, so this is reported, in doubt, as a gain.
    r, g = one(rw, seat(grants=dict(directories=[HM + "/x"], refuseSandbox=[HM + "/x"])), seat(grants={"directories": [HM + "/x"]}))
    chk(r.rc == 1 and any("no longer refused to commands in the sandbox: " + HM + "/x" in l for l in g), "reported, in doubt, as a gain", r.out)


def test_a_refusal_a_wider_one_now_covers_is_neither_gain_nor_loss(rw):
    wide = {"write": [HM], "directories": [HM]}
    r, g = one(rw, seat(grants=dict(wide, refuseSandbox=[HM + "/x"])), seat(grants=dict(wide, refuseSandbox=[HM + "/x/.."])))
    chk(r.rc == 0 and not g, "widened (to the parent HM): not removed", r.out)
    r, g = one(rw, seat(grants=dict(wide, refuseSandbox=[HM + "/x/y"])), seat(grants=dict(wide, refuseSandbox=[HM + "/x"])))
    chk(r.rc == 0 and not g, "a refusal now covered by a wider one is not removed", r.out)


def test_a_refusal_that_moved_between_sources_is_neither(rw):
    wide = {"write": [HM], "directories": [HM]}
    r, g = one(rw, seat(grants=wide, files={"settings.local.json": {"refuseSandbox": [HM + "/x"], "deny": ["Edit(/" + HM + "/x/**)"]}}),
               seat(grants=dict(wide, refuseSandbox=["~/x"], deny=["Edit(/" + HM + "/x/**)"])))
    chk(r.rc == 0 and not g, "the same refusals from another source: no gain", r.out)


def test_a_narrower_refusal_replacing_a_wide_one_leaves_the_rest_uncovered(rw):
    wide = {"write": [HM], "directories": [HM]}
    r, g = one(rw, seat(grants=dict(wide, refuseSandbox=[HM + "/x"])), seat(grants=dict(wide, refuseSandbox=[HM + "/x/y"])))
    chk(r.rc == 1 and any("no longer refused" in l and HM + "/x" in l for l in g), "the part no refusal covers any more is a gain", r.out)


# ---------------------------------------------------------------- point 6: the output

def test_the_gains_come_first_and_each_place_has_one_line_for_each_kind(rw):
    both = {"write": [HM + "/x", HM + "/y"], "directories": [HM + "/x"], "allow": ["Edit(/" + HM + "/y/**)", "Write(/" + HM + "/y/**)"],
            "hosts": ["a.example", "A.example"], "commands": ["tool *"], "refuseSandbox": [HM + "/z"], "deny": ["Edit(/" + HM + "/z/**)"]}
    r, g = one(rw, seat(grants={"write": [HM + "/old"]}), seat(grants=both))
    chk(r.rc == 1, "gains: exit 1", r.out)
    texts = [l.split("  [from")[0] for l in g]
    chk(len(texts) == len(set(texts)), "no line twice", r.out)
    chk(sum(HM + "/y with the file tools" in t for t in texts) == 1 and sum(HM + "/y with commands" in t for t in texts) == 1,
        "one line for each kind of write to the one place", r.out)
    chk(sum("a.example" in t.lower() for t in texts) == 1, "a host written two ways is one line", r.out)
    first_other = min([i for i, l in enumerate(r.out.splitlines()) if l.startswith("  ") and not l.startswith("  GAIN")] or [99])
    chk(all(i < first_other for i, l in enumerate(r.out.splitlines()) if l.startswith("  GAIN")), "every gain comes before anything else of the seat", r.out)
    chk("  refusals added: 2 (--verbose lists them)" in r.out and HM + "/z" not in r.out, "added refusals are counted in one line", r.out)


def test_verbose_lists_the_refusals_added_and_the_grants_dropped(rw):
    r, g = one(rw, seat(grants={"write": [HM + "/old"]}), seat(grants={"refuseSandbox": [HM + "/z"], "deny": ["Edit(/" + HM + "/z/**)", "Bash(rm:*)"]}), "--verbose")
    chk(r.rc == 0 and seq(r.out, "refusals added: 3", "commands: " + HM + "/z", "file tools: " + HM + "/z", "Bash(rm:*)",
                          "LOSS  1 grant dropped", "commands: " + HM + "/old"), "--verbose names them", r.out)
    r, _ = one(rw, seat(), seat(), "--verbose")
    chk(r.rc == 0, "--verbose with nothing to say is still 0", r.out)
    chk(rw.run("access", "--all", "--verbose").rc != 0, "--verbose goes with --compare", "")


def test_compare_exits_1_when_a_seat_can_write_more(rw):
    before = save(rw, "before.json")
    claims = dict(CLAIMS)
    claims["coord-canonical"] = ("coord", "site/sub", ["docs"], [])
    claims["keeper-canonical"] = ("keeper", "keeper", [], ["data-k"])
    reach_record(rw, claims)
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and seq(r.out, "coord-canonical", "GAIN", "may now write %s with commands in the sandbox" % (rw.T / "docs")),
        "a new allowed path is a gain: exit 1", "compare (rc=%s): %s" % (r.rc, r.out))
    back = compare(rw, after, before)
    chk("LOSS" in back.out, "the other way, coord loses a grant", "reverse (rc=%s): %s" % (back.rc, back.out))


def test_compare_with_only_losses_exits_0(rw):
    r, g = one(rw, seat(grants={"hosts": ["example.org"]}), seat())
    chk(r.rc == 0 and not g and "LOSS  1 grant dropped" in r.out, "only losses: exit 0", "compare (rc=%s): %s" % (r.rc, r.out))
    r, g = one(rw, seat(grants={"hosts": ["example.org"]}), seat(grants={"hosts": ["example.net"]}))
    chk(r.rc == 1 and "may now reach host example.net" in g[0] and r.out.index("GAIN") < r.out.index("LOSS"),
        "a seat's gains come before its losses", "compare (rc=%s): %s" % (r.rc, r.out))


@pytest.mark.parametrize("cat,value,label", [
    ("commands", "tool *", "may now run outside the sandbox: tool *"),
    ("hosts", "example.net", "may now reach host example.net"),
    ("allow", "Bash(tool)", "new allow rule: Bash(tool)"),
])
def test_compare_counts_each_new_allowance_as_a_gain(rw, cat, value, label):
    r, g = one(rw, seat(), seat(grants={cat: [value]}))
    chk(r.rc == 1 and len(g) == 1 and label in g[0], "a new %s is a gain" % cat, "compare (rc=%s): %s" % (r.rc, r.out))


def test_a_deny_rule_that_goes_away_is_a_gain_and_an_allow_it_refuses_is_not(rw):
    r, g = one(rw, seat(grants={"deny": ["Bash(rm:*)"]}), seat())
    chk(r.rc == 1 and "deny rule gone: Bash(rm:*)" in g[0], "a deny rule that went away is a gain", r.out)
    r, g = one(rw, seat(), seat(grants={"allow": ["Bash(rm:*)"], "deny": ["Bash(rm:*)"]}))
    chk(r.rc == 0 and not g and "granted, and refused by" in r.out, "an allow rule an equal deny refuses is no gain", r.out)


def test_compare_shows_a_new_seat_and_a_gone_seat(rw):
    before = save(rw, "before.json")
    claims = {k: v for k, v in CLAIMS.items() if k != "coord-canonical"}
    claims["new-canonical"] = ("newp", "newp", [], [])
    reach_record(rw, claims)
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and "new-canonical  NEW SEAT (counts as a gain)" in r.out and "coord-canonical  SEAT GONE" in r.out,
        "a seat only in one file is new or gone, and a new one is a gain", "compare (rc=%s): %s" % (r.rc, r.out))
    gone_only = compare(rw, after, before)
    chk("coord-canonical  NEW SEAT" in gone_only.out, "the other way round names the gone seat as new", gone_only.out)
    fewer = {k: v for k, v in CLAIMS.items() if k != "coord-canonical"}
    reach_record(rw, fewer)
    only_gone = save(rw, "fewer.json")
    r = compare(rw, before, only_gone)
    chk(r.rc in (0, 1) and "SEAT GONE" in r.out, "a gone seat is shown", r.out)


# ---------------------------------------------------------------- point 7: an uncertain case is a gain

@pytest.mark.parametrize("cat,value", [
    ("allow", "Edit(*.md)"), ("allow", "Edit(//h/o/*.md)"), ("allow", "Edit"), ("write", "/h/o/*.md"),
])
def test_a_rule_the_compare_cannot_place_is_reported_as_a_gain(rw, cat, value):
    r, g = one(rw, seat(grants={"write": [HM + "/x"], "directories": [HM + "/x"]}), seat(grants={"write": [HM + "/x"], "directories": [HM + "/x"], cat: [value]}))
    chk(r.rc == 1 and len(g) == 1, "%s %s is a gain, as it cannot be shown to add nothing" % (cat, value), "compare (rc=%s): %s" % (r.rc, r.out))


def test_the_help_says_what_the_compare_treats_as_the_same(rw):
    h = rw.run("help").out
    chk(seq(h, "--compare", "moved between", "trailing slash", "the same place", "uncertain"), "the usage names what is treated as the same", h)


# ============================================================================== entry point

if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    basetemp = tempfile.mkdtemp(prefix="fcs-access-basetemp-", dir=base.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", basetemp, "-n", workers, *sys.argv[1:]])
    finally:
        shutil.rmtree(basetemp, ignore_errors=True)
    sys.exit(status)
