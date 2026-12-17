#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for what `fleet-canonicals` lets a seat reach (private_dot_local/bin/executable_fleet-canonicals): the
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


def test_the_repository_holding_the_launch_directory_is_never_refused(rw):
    r, s = launch(rw, "coord-canonical")
    got = lists(s)
    site = str(rw.T / "site")
    chk(site not in got["refuseSandbox"] and edit_rule(site) not in got["deny"],
        "the coordinating seat is not refused the repository it starts in", "site is refused: %s %s" % (got["refuseSandbox"], got["deny"]))
    chk(all(not d.startswith(edit_rule(site)[:-3]) or ".git" in d for d in got["deny"]),
        "nothing else under that repository is refused", "deny: %s" % got["deny"])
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


def compare(rw, before, after):
    return rw.run("access", "--compare", before, after)


def test_compare_of_two_equal_files_gains_nothing(rw):
    a, b = save(rw, "a.json"), save(rw, "b.json")
    r = compare(rw, a, b)
    chk(r.rc == 0 and "no seat gains or loses anything" in r.out, "equal files: exit 0", "compare (rc=%s): %s" % (r.rc, r.out))


def test_compare_exits_1_when_a_seat_can_write_more(rw):
    before = save(rw, "before.json")
    claims = dict(CLAIMS)
    claims["coord-canonical"] = ("coord", "site/sub", ["docs"], [])
    claims["keeper-canonical"] = ("keeper", "keeper", [], ["data-k"])
    reach_record(rw, claims)
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and seq(r.out, "coord-canonical", "GAIN", "new folder it can write (sandbox allowWrite): %s" % (rw.T / "docs")),
        "a new allowed path is a gain: exit 1", "compare (rc=%s): %s" % (r.rc, r.out))
    back = compare(rw, after, before)
    chk(back.rc == 1 and "LOSS" in back.out, "the other way, coord loses but keeper gains its refusal back... gains are what exit 1 reads",
        "reverse (rc=%s): %s" % (back.rc, back.out))


def test_compare_counts_a_refusal_that_went_away_as_a_gain(rw):
    before = save(rw, "before.json")
    claims = dict(CLAIMS)
    claims["keeper-canonical"] = ("keeper", "keeper", ["docs"], [])
    reach_record(rw, claims)
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    d = str(rw.T / "data-k")
    chk(r.rc == 1 and seq(r.out, "writer-canonical", "GAIN", "refusal removed, folder the sandbox refuses it (denyWrite): " + d)
        and ("GAIN  the launch: refusal removed, permission deny rule: " + edit_rule(d)) in r.out,
        "a refusal that went away is a gain, in both lists", "compare (rc=%s): %s" % (r.rc, r.out))


def test_compare_with_only_losses_exits_0(rw):
    fl = rw.T / "ss"
    (fl / "seats").mkdir(parents=True)
    (fl / "seats" / "w.json").write_text(json.dumps({"sandbox": {"network": {"allowedDomains": ["example.org"]}}}))
    reach_record(rw, extra_by_seat={"writer-canonical": "    canonicalLaunchSettings: seats/w.json\n"})
    rw.env["FLEET_SEAT_SETTINGS_ROOT"] = str(fl)
    rich = save(rw, "rich.json")
    reach_record(rw)
    poor = save(rw, "poor.json")
    r = compare(rw, rich, poor)
    chk(r.rc == 0 and "LOSS  the launch: dropped network host: example.org" in r.out and "GAIN" not in r.out,
        "only losses: exit 0", "compare (rc=%s): %s" % (r.rc, r.out))
    # The same change the other way is a gain, and a seat's gains are listed before its losses.
    (fl / "seats" / "w.json").write_text(json.dumps({"sandbox": {"network": {"allowedDomains": ["example.net"]}}}))
    reach_record(rw, extra_by_seat={"writer-canonical": "    canonicalLaunchSettings: seats/w.json\n"})
    swapped = save(rw, "swapped.json")
    r = compare(rw, rich, swapped)
    chk(r.rc == 1 and r.out.index("GAIN") < r.out.index("LOSS")
        and "GAIN  the launch: new network host: example.net" in r.out and "LOSS  the launch: dropped network host: example.org" in r.out,
        "a seat's gains come before its losses", "compare (rc=%s): %s" % (r.rc, r.out))


@pytest.mark.parametrize("kind,field,value,label", [
    ("command", "excludedCommands", "tool *", "new command outside the sandbox: tool *"),
    ("host", "allowedDomains", "example.net", "new network host: example.net"),
    ("allow rule", "allow", "Bash(tool)", "new permission allow rule: Bash(tool)"),
])
def test_compare_counts_each_new_allowance_as_a_gain(rw, kind, field, value, label):
    before = save(rw, "before.json")
    body = {"allowedDomains": {"sandbox": {"network": {"allowedDomains": [value]}}},
            "excludedCommands": {"sandbox": {"excludedCommands": [value]}},
            "allow": {"permissions": {"allow": [value]}}}[field]
    fl = rw.T / "ss"
    (fl / "seats").mkdir(parents=True)
    (fl / "seats" / "k.json").write_text(json.dumps(body))
    reach_record(rw, extra_by_seat={"keeper-canonical": "    canonicalLaunchSettings: seats/k.json\n"})
    rw.env["FLEET_SEAT_SETTINGS_ROOT"] = str(fl)
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and seq(r.out, "keeper-canonical", "GAIN", label), "a new %s is a gain" % kind, "compare (rc=%s): %s" % (r.rc, r.out))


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


def test_compare_counts_a_gain_in_the_shared_user_settings(rw):
    before = save(rw, "before.json")
    (rw.T / "user-settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(new)"]}}))
    after = save(rw, "after.json")
    r = compare(rw, before, after)
    chk(r.rc == 1 and seq(r.out, "(shared user settings)", "GAIN", "Bash(new)"),
        "a new allow rule in the user settings is a gain", "compare (rc=%s): %s" % (r.rc, r.out))
    # A project settings file of a seat's launch repository is part of that seat's reach.
    d = rw.T / "keeper" / ".claude"
    d.mkdir()
    (d / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(proj)"]}}))
    third = save(rw, "third.json")
    r = compare(rw, after, third)
    chk(r.rc == 1 and seq(r.out, "keeper-canonical", "GAIN", "Bash(proj)"), "so is one in a project file", r.out)


def test_compare_exits_2_for_a_file_it_cannot_read(rw):
    good = save(rw, "good.json")
    bad = rw.T / "bad.json"
    bad.write_text("not json")
    for pair in ((good, rw.T / "missing.json"), (rw.T / "missing.json", good), (good, bad), (bad, good)):
        r = compare(rw, *pair)
        chk(r.rc == 2, "an unreadable file is exit 2 (%s)" % [p.name for p in pair], "compare (rc=%s): %s" % (r.rc, r.out))


# ============================================================================== entry point

if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    basetemp = tempfile.mkdtemp(prefix="fcs-access-basetemp-", dir=base.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", basetemp, "-n", workers, *sys.argv[1:]])
    finally:
        shutil.rmtree(basetemp, ignore_errors=True)
    sys.exit(status)
