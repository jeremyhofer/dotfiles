#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for machine-log, the read-only journal and unit-state viewer that runs outside the sandbox.

The tool is copied into a temp folder with its two program paths rewritten to stand-ins, so no real
journalctl or systemctl ever runs. A stand-in records its argv, environment and working directory,
answers from fixture data, and ignores --output-fields on purpose: the tool must print only what it
allowlists even when the journal hands it more."""
import ast
import json
import os
import re
import stat
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
TOOL = REPO / "private_dot_local" / "bin" / "executable_machine-log"
GRANTS = REPO / ".chezmoidata" / "sandbox-grants.toml"

CRASH_ID = "fc2e22bc6ee647b6b90729ab34a250b1"
SECRET = "SECRET_TOKEN=made-up-7f3a9c1e5b2d"
STACK = "#0  0x00007f12 in raise () from /usr/lib/libc.so.6\n#1  0x00005581 in made_up_function ()"
LEAKY = {
    "COREDUMP_ENVIRON": SECRET + "\nPATH=/x",
    "COREDUMP_CMDLINE": "/usr/bin/prog --password " + SECRET,
    "_CMDLINE": "/usr/bin/prog --password " + SECRET,
    "COREDUMP_PROC_STATUS": "Name: prog\n" + SECRET,
    "COREDUMP_PROC_ENVIRON": SECRET,
    "_EXE": "/usr/bin/" + SECRET,
    "_SYSTEMD_CGROUP": "/" + SECRET,
}
WINDOWS = ["boot", "1h", "1d", "7d", "30d"]
SECONDS = {"1h": 3600, "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
SHOW_PROPS = ("Id,LoadState,ActiveState,SubState,UnitFileState,Result,ActiveEnterTimestamp,"
              "InactiveEnterTimestamp,NRestarts,ExecMainStatus")
ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d"

STUB = '''#!{py} -I
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
fx = json.load(open(os.path.join(HERE, "fixture.json")))
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
# macOS's CoreFoundation adds this one key to every process's own environment as the process
# starts, even when its parent passed an empty one; the tool did not pass it, so it is not recorded.
env = dict(os.environ)
if sys.platform == "darwin":
    env.pop("__CF_USER_TEXT_ENCODING", None)
with open(os.path.join(HERE, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"prog": name, "argv0": sys.argv[0], "argv": args, "env": env,
                        "cwd": os.getcwd()}}) + "\\n")
side = "user" if "--user" in args else "system"
rest = [a for a in args if a != "--user"]
if name == "journalctl":
    unit = [a.split("=", 1)[1] for a in rest if a.startswith("--unit=")]
    matches = [a.split("=", 1) for a in rest if not a.startswith("-") and "=" in a]
    if fx.get("journal_sleep"):
        time.sleep(fx["journal_sleep"])
    if fx.get("stderr_bytes"):
        sys.stderr.write("e" * fx["stderr_bytes"])
        sys.stderr.flush()
    for e in fx.get("journal", {{}}).get(side, []):
        if unit and e.get("_UNIT") != unit[0]:
            continue
        if any(e.get(k) != v for k, v in matches):
            continue
        out = {{k: v for k, v in e.items() if k != "_UNIT"}}
        if "--all" not in rest:  # real journalctl nulls a field over 4096 bytes without --all
            out = {{k: (None if isinstance(v, str) and len(v.encode()) > 4096 else v) for k, v in out.items()}}
        sys.stdout.write(json.dumps(out) + "\\n")
    sys.exit(fx.get("journal_rc", 0))
verb = next((a for a in rest if not a.startswith("-")), "")
if verb in ("list-units", "list-unit-files"):
    if fx.get("list_sleep"):
        time.sleep(fx["list_sleep"])
    if fx.get("list_rc", {{}}).get(side):
        sys.exit(fx["list_rc"][side])
if verb == "list-units":
    for n in fx.get("units", {{}}).get(side, []):
        state = "inactive dead" if n in fx.get("inactive", {{}}).get(side, []) else "active running"
        print(n + "   loaded " + state + " Some description")
elif verb == "list-unit-files":
    for n in fx.get("files", {{}}).get(side, []):
        print(n + "   enabled   enabled")
elif verb == "show":
    props = [a.split("=", 1)[1] for a in rest if a.startswith("--property=")][0].split(",")
    for p in props:
        print(p + "=" + fx.get("show", {{}}).get(side, {{}}).get(p, "x-" + p))
elif verb == "list-timers":
    print("NEXT LEFT LAST PASSED UNIT ACTIVATES")
    print("timer-row-" + side)
else:
    sys.stderr.write("stub: unexpected verb " + verb + "\\n")
    sys.exit(9)
'''


class Box:
    """One temp world: the tool copy, the stand-ins, a home, and a caller's working folder."""

    def __init__(self, tmp, fixture=None, rewrite=True):
        self.tmp = tmp
        self.stubs = tmp / "stub"
        self.stubs.mkdir()
        self.home = tmp / "home"
        self.home.mkdir()
        self.evil = tmp / "evil-home"  # what the caller's HOME says; the tool must never use it
        self.evil.mkdir()
        self.work = tmp / "work"
        self.work.mkdir()
        for n in ("journalctl", "systemctl"):
            p = self.stubs / n
            p.write_text(STUB.format(py=sys.executable))
            p.chmod(0o755)
        (self.stubs / "fixture.json").write_text(json.dumps(fixture or {}))
        src = TOOL.read_text()
        if rewrite:
            for const, n in (("JOURNALCTL", "journalctl"), ("SYSTEMCTL", "systemctl")):
                src, count = re.subn(r'^%s = ".*"$' % const, '%s = "%s"' % (const, self.stubs / n),
                                     src, flags=re.M)
                assert count == 1, (const, count)
        src, count = re.subn(r"^ACCOUNT_HOME = _account_home\(\)$", 'ACCOUNT_HOME = "%s"' % self.home, src,
                             flags=re.M)
        assert count == 1, count  # the passwd lookup is replaced by this temp home
        self.tool = tmp / "machine-log"
        self.tool.write_text(src)
        self.tool.chmod(0o755)

    def run(self, *args, env=None, cwd=None, timeout=60):
        e = {"PATH": "/usr/bin:/bin", "HOME": str(self.evil), "CLAUDE_CODE_SESSION_ID": "sess-1",
             "LD_PRELOAD": "libplanted.so", "PYTHONPATH": str(self.work), "PYTHONSTARTUP": "/x",
             "SECRET_TOKEN": "caller-env-secret"}
        e.update(env or {})
        return subprocess.run([str(self.tool), *args], capture_output=True, text=True, env=e,
                              cwd=str(cwd or self.work), timeout=timeout)

    def calls(self, prog=None):
        p = self.stubs / "calls.jsonl"
        if not p.exists():
            return []
        rows = [json.loads(line) for line in p.read_text().splitlines()]
        return [r for r in rows if prog is None or r["prog"] == prog]

    def log(self):
        p = self.home / ".local" / "state" / "machine-log" / "calls.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


def has_stack(out):
    return all(ln in out for ln in STACK.splitlines())


def entry(msg="hello", ts=1766000000000000, ident="prog", pid="42", **more):
    e = {"__REALTIME_TIMESTAMP": str(ts), "SYSLOG_IDENTIFIER": ident, "_PID": pid, "MESSAGE": msg}
    e.update(more)
    return e


def crash(**more):
    e = entry(msg="Process 7 (prog) dumped core.\n\n" + STACK, ident="systemd-coredump", pid="9",
              MESSAGE_ID=CRASH_ID, COREDUMP_PID="7", COREDUMP_COMM="prog", COREDUMP_EXE="/usr/bin/prog",
              COREDUMP_SIGNAL_NAME="SIGSEGV", COREDUMP_UNIT="prog.service")
    e.update(LEAKY)
    e.update(more)
    return e


BASE = {
    "units": {"system": ["sshd.service", "foo-bar.service", "mnt-data.automount", "iwd.service"],
              "user": ["pipewire.service", "both.service"]},
    "files": {"system": ["sshd.service", "both.service", "extra.timer"], "user": ["pipewire.service"]},
    "journal": {"system": [dict(entry("sshd line one"), _UNIT="sshd.service"),
                           dict(entry("automount line", ident="systemd", pid="1"), _UNIT="mnt-data.automount"),
                           dict(entry("iwd line", ident="iwd"), _UNIT="iwd.service"),
                           dict(entry("kernel line", ident="kernel", pid=None, _TRANSPORT="kernel")),
                           crash()],
                "user": [dict(entry("pipewire line", ident="pipewire"), _UNIT="pipewire.service")]},
}


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path, BASE)


# --- 1. the verbs --------------------------------------------------------------------------------

def test_help_names_exactly_the_verbs(box):
    p = box.run("--help")
    assert p.returncode == 0, p.stderr
    for verb in ("unit", "kernel", "wifi", "crashes", "state", "timers"):
        assert re.search(r"^\s*machine-log %s\b" % verb, p.stdout, re.M), (verb, p.stdout)
    assert not box.calls()


@pytest.mark.parametrize("args", [[], ["status"], ["exec", "ls"], ["journal", "boot"], ["-k"], [""],
                                  ["coredumpctl"], ["kernel", "boot", "extra"], ["kernel"],
                                  ["unit", "sshd.service"], ["state"], ["timers", "x"],
                                  ["kernel", "boot", "--grep=x"], ["crashes", "-o", "verbose"]])
def test_any_other_verb_or_shape_is_refused(box, args):
    p = box.run(*args)
    assert p.returncode == 2, (args, p.returncode, p.stdout, p.stderr)
    assert not box.calls("journalctl"), box.calls()


def test_crash_list_prints_the_stack_trace(box):
    p = box.run("crashes", "7d")
    assert p.returncode == 0, p.stderr
    assert has_stack(p.stdout), p.stdout
    assert re.search("^" + ISO, p.stdout, re.M), p.stdout
    for want in ("7", "prog", "/usr/bin/prog", "SIGSEGV", "prog.service"):
        assert want in p.stdout
    j = box.calls("journalctl")[0]["argv"]
    assert "MESSAGE_ID=" + CRASH_ID in j, j


# --- 2 and 7. never a program's environment or command line -------------------------------------

@pytest.mark.parametrize("args", [["unit", "sshd.service", "7d"], ["kernel", "boot"], ["wifi", "1d"],
                                  ["crashes", "30d"], ["unit", "mnt-data.automount", "boot"]])
def test_only_allowlisted_fields_print(tmp_path, args):
    fx = json.loads(json.dumps(BASE))
    for side in fx["journal"].values():
        for e in side:
            e.update(LEAKY)
    b = Box(tmp_path, fx)
    p = b.run(*args)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip(), "no output at all"
    for needle in (SECRET, "made-up-7f3a", "--password", "PATH=/x", "Name: prog"):
        assert needle not in p.stdout + p.stderr, (needle, p.stdout)
    j = b.calls("journalctl")[0]["argv"]
    fields = [a for a in j if a.startswith("--output-fields=")]
    assert len(fields) == 1, j
    for f in fields[0].split("=", 1)[1].split(","):
        assert not re.search(r"ENVIRON|CMDLINE|PROC_|CGROUP", f) and f != "_EXE", f
    assert "-o" in j and j[j.index("-o") + 1] == "json", j
    for bad in ("verbose", "export", "json-pretty"):
        assert bad not in j


def test_planted_secret_in_a_crash_record_never_appears(box):
    p = box.run("crashes", "boot")
    assert p.returncode == 0, p.stderr
    assert SECRET not in p.stdout + p.stderr and "made-up-7f3a" not in p.stdout + p.stderr
    assert has_stack(p.stdout)


# --- 3. the unit name ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "foo.service", "foo-bar.servic", "mnt-data.auto", "*.service", "mnt-*.automount", "foo-*.service",
    "?oo-bar.service", "[a]shd.service", "-x.service", "--unit=sshd.service", "--since=@0.service",
    "a b.service", "sshd.service ", "a;b.service", "a$(id).service", "nope.service", "sshd", "",
    "../sshd.service", "sshd.service\n", "sshd.service.bak", "sshd.unknown", "sshd.service\\ x"])
def test_unit_name_refused_and_journal_never_called(box, name):
    p = box.run("unit", name, "7d")
    assert p.returncode == 2, (name, p.returncode, p.stdout, p.stderr)
    assert not box.calls("journalctl"), (name, box.calls("journalctl"))
    p = box.run("state", name)
    assert p.returncode == 2, (name, p.returncode)
    assert not [c for c in box.calls("systemctl") if "show" in c["argv"]]


def test_automount_unit_accepted_from_the_unit_list(tmp_path):
    b = Box(tmp_path, {"units": {"system": ["mnt-data.automount"]}, "journal": BASE["journal"]})
    p = b.run("unit", "mnt-data.automount", "7d")
    assert p.returncode == 0, p.stderr
    assert "automount line" in p.stdout
    j = b.calls("journalctl")[0]["argv"]
    assert "--unit=mnt-data.automount" in j and "mnt-data.automount" not in j


def test_unit_known_only_from_the_unit_file_list(tmp_path):
    b = Box(tmp_path, {"files": {"system": ["mnt-data.automount"]}, "journal": BASE["journal"]})
    p = b.run("unit", "mnt-data.automount", "boot")
    assert p.returncode == 0, p.stderr
    assert "automount line" in p.stdout


def test_user_unit_reads_the_user_journal(box):
    p = box.run("unit", "pipewire.service", "1d")
    assert p.returncode == 0, p.stderr
    assert "pipewire line" in p.stdout
    j = box.calls("journalctl")
    assert len(j) == 1 and j[0]["argv"][0] == "--user", j


def test_name_in_both_managers_prints_both_under_headings(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["journal"]["system"].append(dict(entry("system both"), _UNIT="both.service"))
    fx["journal"]["user"].append(dict(entry("user both"), _UNIT="both.service"))
    b = Box(tmp_path, fx)
    p = b.run("unit", "both.service", "boot")
    assert p.returncode == 0, p.stderr
    assert "system both" in p.stdout and "user both" in p.stdout
    assert p.stdout.index("system both") < p.stdout.index("user both")
    heads = [ln for ln in p.stdout.splitlines() if ln.startswith("==")]
    assert len(heads) == 2, p.stdout
    assert len(b.calls("journalctl")) == 2


def test_name_passed_to_systemctl_after_double_dash(box):
    box.run("state", "sshd.service")
    shows = [c["argv"] for c in box.calls("systemctl") if "show" in c["argv"]]
    assert shows
    for a in shows:
        assert a[-2:] == ["--", "sshd.service"], a


# --- 4. the window -------------------------------------------------------------------------------

@pytest.mark.parametrize("w", WINDOWS)
def test_window_tokens_map_to_the_argument(box, w):
    before = time.time()
    p = box.run("kernel", w)
    after = time.time()
    assert p.returncode == 0, p.stderr
    j = box.calls("journalctl")[0]["argv"]
    if w == "boot":
        assert "--boot=0" in j and not [a for a in j if a.startswith("--since")], j
    else:
        s = [a for a in j if a.startswith("--since=")]
        assert len(s) == 1 and re.fullmatch(r"--since=@\d+", s[0]), j
        t = int(s[0].split("@")[1])
        assert before - SECONDS[w] - 2 <= t <= after - SECONDS[w] + 2, (w, t)
        assert not [a for a in j if a.startswith("--boot")]


@pytest.mark.parametrize("w", ["2h", "2026-12-01", "10:00", "--since=@1", "--since=-1h", "yesterday",
                               "1H", "1h ", "", "now", "BOOT", "0d", "365d", "1d\n", "@5"])
def test_window_refused(box, w):
    p = box.run("kernel", w)
    assert p.returncode == 2, (w, p.returncode, p.stdout)
    assert not box.calls("journalctl")
    p = box.run("unit", "sshd.service", w)
    assert p.returncode == 2 and not box.calls("journalctl")


def test_kernel_uses_the_transport_match_not_dash_k(box):
    p = box.run("kernel", "7d")
    assert "kernel line" in p.stdout and "sshd line" not in p.stdout
    j = box.calls("journalctl")[0]["argv"]
    assert "_TRANSPORT=kernel" in j
    assert "-k" not in j and "--dmesg" not in j


# --- 5. state and timers ------------------------------------------------------------------------

def test_state_and_timers_call_show_and_list_timers_for_both_managers(box):
    p = box.run("state", "both.service")
    assert p.returncode == 0, p.stderr
    shows = [c["argv"] for c in box.calls("systemctl") if "show" in c["argv"]]
    assert len(shows) == 2 and sum("--user" in a for a in shows) == 1, shows
    for a in shows:
        assert "--property=" + SHOW_PROPS in a and "--no-pager" in a, a
    t = box.run("timers")
    assert t.returncode == 0, t.stderr
    lt = [c["argv"] for c in box.calls("systemctl") if "list-timers" in c["argv"]]
    assert len(lt) == 2 and sum("--user" in a for a in lt) == 1, lt
    for a in lt:
        assert "--all" in a and "--full" in a and "--no-pager" in a
    assert "timer-row-system" in t.stdout and "timer-row-user" in t.stdout


def test_state_only_asks_the_manager_that_holds_the_unit(box):
    box.run("state", "pipewire.service")
    shows = [c["argv"] for c in box.calls("systemctl") if "show" in c["argv"]]
    assert len(shows) == 1 and "--user" in shows[0], shows


def test_status_is_never_called(box):
    for args in (["state", "sshd.service"], ["state", "both.service"], ["timers"],
                 ["unit", "sshd.service", "7d"], ["wifi", "boot"], ["crashes", "1h"], ["kernel", "boot"]):
        box.run(*args)
    verbs = [c["argv"] for c in box.calls("systemctl")]
    assert verbs
    assert not [a for a in verbs if "status" in a], verbs


# --- 6. unit lines for 7d; the time format ------------------------------------------------------

def test_unit_automount_for_seven_days(box):
    before = time.time()
    p = box.run("unit", "mnt-data.automount", "7d")
    assert p.returncode == 0, p.stderr
    j = box.calls("journalctl")[0]["argv"]
    s = [a for a in j if a.startswith("--since=@")]
    assert s and abs(int(s[0].split("@")[1]) - (before - 7 * 86400)) < 10, j
    line = [ln for ln in p.stdout.splitlines() if "automount line" in ln]
    assert line and re.fullmatch(ISO + r" systemd\[1\]: automount line", line[0]), line


@pytest.mark.parametrize("args", [["unit", "sshd.service", "boot"], ["kernel", "7d"], ["wifi", "1d"],
                                  ["unit", "both.service", "30d"]])
def test_every_printed_log_line_starts_with_a_short_iso_time(tmp_path, args):
    fx = json.loads(json.dumps(BASE))
    fx["journal"]["system"].append(dict(entry("system both"), _UNIT="both.service"))
    fx["journal"]["user"].append(dict(entry("user both"), _UNIT="both.service"))
    b = Box(tmp_path, fx)
    p = b.run(*args)
    assert p.returncode == 0, p.stderr
    lines = [ln for ln in p.stdout.splitlines() if ln and not ln.startswith("==")]
    assert lines
    for ln in lines:
        assert re.match(ISO + " ", ln), ln
    # the time is the entry's own, in local time: round-trips to the planted microseconds
    import datetime
    stamp = lines[0].split(" ", 1)[0]
    assert int(datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp()) == 1766000000


def test_entry_format_without_pid_and_non_utf8_message(tmp_path):
    fx = {"units": {"system": ["a.service"]},
          "journal": {"system": [dict(entry("x", ident="kernel", pid=None), _UNIT="a.service"),
                                 dict(entry([104, 105, 255, 33]), _UNIT="a.service"),
                                 dict(entry("esc \x1b[31mred\x1b[0m"), _UNIT="a.service")]}}
    b = Box(tmp_path, fx)
    p = b.run("unit", "a.service", "boot")
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert re.fullmatch(ISO + r" kernel: x", lines[0]), lines
    assert "hi" in lines[1] and "!" in lines[1], lines
    assert "\x1b" not in p.stdout


def test_wifi_picks_the_first_present_service(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["units"]["system"] = ["NetworkManager.service", "wpa_supplicant.service"]
    fx["journal"]["system"] = [dict(entry("wpa line"), _UNIT="wpa_supplicant.service"),
                               dict(entry("nm line"), _UNIT="NetworkManager.service")]
    b = Box(tmp_path, fx)
    p = b.run("wifi", "boot")
    assert p.returncode == 0 and "wpa line" in p.stdout and "nm line" not in p.stdout, p.stdout


def test_wifi_with_no_service_says_so(tmp_path):
    b = Box(tmp_path, {"units": {"system": ["sshd.service"]}})
    p = b.run("wifi", "boot")
    assert p.returncode == 2 and "Wi-Fi" in p.stderr + p.stdout
    assert not b.calls("journalctl")


def test_cap_keeps_the_newest_2000_and_says_so(tmp_path):
    rows = [dict(entry("line %d" % i, ts=1766000000000000 + i), _UNIT="a.service") for i in range(2500)]
    b = Box(tmp_path, {"units": {"system": ["a.service"]}, "journal": {"system": rows}})
    p = b.run("unit", "a.service", "30d")
    lines = p.stdout.splitlines()
    assert p.returncode == 0 and len(lines) == 2001, len(lines)
    assert "500" in lines[0] and "2000" in lines[0] and not re.match(r"\d{4}-", lines[0]), lines[0]
    assert lines[1].endswith("line 500") and lines[-1].endswith("line 2499")


def test_no_cap_line_when_nothing_is_left_out(box):
    p = box.run("unit", "sshd.service", "boot")
    assert p.stdout.splitlines()[0].endswith("sshd line one"), p.stdout


# --- 8. hardening --------------------------------------------------------------------------------

def test_first_line_and_constants_in_the_source():
    src = TOOL.read_text()
    assert src.splitlines()[0] == "#!/usr/bin/python3 -I"
    assert re.search(r'^JOURNALCTL = "/usr/bin/journalctl"$', src, re.M)
    assert re.search(r'^SYSTEMCTL = "/usr/bin/systemctl"$', src, re.M)
    assert not re.search(r"\b1000\b", src)
    ast.parse(src, feature_version=(3, 9))
    tree = ast.parse(src)
    imports = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    imports |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imports <= set(sys.stdlib_module_names), imports
    assert TOOL.stat().st_mode & stat.S_IRUSR


def test_children_get_exactly_the_fixed_environment_in_slash(box):
    p = box.run("state", "both.service")
    assert p.returncode == 0, p.stderr
    box.run("unit", "both.service", "boot")
    cs = box.calls()
    assert len(cs) >= 6
    uid = os.getuid()
    for c in cs:
        want = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": str(box.home),
                "SYSTEMD_PAGER": "", "SYSTEMD_COLORS": "0"}
        if "--user" in c["argv"]:
            want["XDG_RUNTIME_DIR"] = "/run/user/%d" % uid
            want["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % uid
        assert c["env"] == want, (c["argv"], c["env"])
        assert c["cwd"] == "/", c["cwd"]
        assert c["argv0"] in (str(box.stubs / "journalctl"), str(box.stubs / "systemctl"))


# --- 9. nothing from the caller's folder or PATH runs --------------------------------------------

def test_decoys_in_the_callers_folder_and_path_never_run(tmp_path):
    b = Box(tmp_path, BASE)
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    marks = tmp_path / "marks"
    marks.mkdir()
    for n in ("journalctl", "systemctl", "python3", "python", "mise"):
        f = decoy / n
        f.write_text('#!/bin/sh\necho ran > "%s/%s"\nexit 0\n' % (marks, n))
        f.chmod(0o755)
    (b.work / "mise.toml").write_text('[env]\nX = "{{exec(command=\'touch %s/mise-env\')}}"\n' % marks)
    for n in ("journalctl", "systemctl", "python3"):
        g = b.work / n
        g.write_text('#!/bin/sh\necho ran > "%s/cwd-%s"\n' % (marks, n))
        g.chmod(0o755)
    (b.work / "json.py").write_text('open("%s/cwd-json", "w").write("x")\n' % marks)
    path = "%s:%s:/usr/bin:/bin" % (decoy, b.work)
    for args in (["unit", "sshd.service", "7d"], ["kernel", "boot"], ["state", "both.service"], ["timers"],
                 ["crashes", "1d"], ["wifi", "boot"]):
        p = b.run(*args, env={"PATH": path})
        assert p.returncode == 0, (args, p.stderr)
    assert list(marks.iterdir()) == []
    assert b.calls("journalctl")


# --- 10. the call log ----------------------------------------------------------------------------

def test_one_log_line_per_call_refusals_included(tmp_path):
    b = Box(tmp_path, BASE)
    sess = b.home / ".local" / "state" / "fleet-canonicals"
    sess.mkdir(parents=True)
    (sess / "sessions.json").write_text(json.dumps({"seats": {"some-seat": {"sessionIds": ["sess-1"]}}}))
    calls = [(["kernel", "boot"], 0), (["unit", "nope.service", "boot"], 2), (["bogus"], 2),
             (["--help"], 0), (["timers"], 0)]
    cwd = tmp_path / "callers dir"
    cwd.mkdir()
    for args, rc in calls:
        assert b.run(*args, cwd=cwd).returncode == rc, args
    rows = b.log()
    assert [r["argv"] for r in rows] == [a for a, _ in calls]
    assert [r["rc"] for r in rows] == [rc for _, rc in calls]
    for r in rows:
        assert set(r) == {"time", "seat", "session", "cwd", "argv", "rc"}, r
        assert r["seat"] == "some-seat" and r["session"] == "sess-1" and r["cwd"] == str(cwd), r
        assert re.fullmatch(ISO, r["time"]), r["time"]


def test_unknown_seat_and_no_session(tmp_path):
    b = Box(tmp_path, BASE)
    b.run("kernel", "boot", env={"CLAUDE_CODE_SESSION_ID": ""})
    r = b.log()[0]
    assert r["seat"] == "unknown" and r["session"] == ""


def test_a_log_write_failure_goes_to_stderr_and_keeps_the_status(tmp_path):
    b = Box(tmp_path, BASE)
    (b.home / ".local").write_text("a file, so the folder cannot be made")
    p = b.run("kernel", "boot")
    assert p.returncode == 0 and "kernel line" in p.stdout
    assert "call log" in p.stderr, p.stderr
    assert b.run("bogus").returncode == 2


def test_no_journal_on_this_machine(tmp_path):
    b = Box(tmp_path, BASE, rewrite=False)
    src = b.tool.read_text()
    src, n = re.subn(r'^JOURNALCTL = ".*"$', 'JOURNALCTL = "%s"' % (tmp_path / "absent"), src, flags=re.M)
    assert n == 1
    b.tool.write_text(src)
    p = b.run("kernel", "boot")
    assert p.returncode == 2
    lines = [ln for ln in p.stderr.splitlines() if "ld.so" not in ln]  # the planted loader variable's noise
    assert lines == ["machine-log: there is no systemd journal on this machine"], p.stderr
    assert p.stdout == ""
    assert b.log() and b.log()[0]["rc"] == 2


def test_child_status_passes_through(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["journal_rc"] = 5
    b = Box(tmp_path, fx)
    assert b.run("kernel", "boot").returncode == 5


def _covers(value, target):
    v = value.replace("$HOME", "~").rstrip("/")
    return v in ("~", "") or target == v or target.startswith(v + "/")


def test_grants_classify_the_tool_grant_no_session_and_never_its_log_folder():
    rows = tomllib.loads(GRANTS.read_text())["sandboxGrants"]
    mine = [r for r in rows if r["tool"] == "machine-log" and r["kind"] == "command"]
    assert len(mine) == 1, mine
    r = mine[0]
    # The base grants the exclusion to no session: only named seats get it, from their launch files.
    assert r["value"] == "machine-log *" and r["inSession"] is False, r
    assert "outside the sandbox" in r["reason"] and "launch settings" in r["reason"]
    # The log folder is classified by a row that grants nothing (inSession = false), and no row that
    # does grant (inSession = true) covers it or any parent.
    classified = [w for w in rows if w["tool"] == "machine-log" and w["kind"] == "write"]
    assert [(w["value"], w["inSession"]) for w in classified] == [("~/.local/state/machine-log", False)]
    for w in rows:
        if w["kind"] == "write" and w["inSession"]:
            assert not _covers(w["value"], "~/.local/state/machine-log"), w


def test_the_call_log_path_is_written_out_in_the_source():
    # The grants suite reads the state paths a tool's source names; this one must be visible to it.
    assert "~/.local/state/machine-log/calls.jsonl" in TOOL.read_text()


# --- review fixes: large fields, stderr, passwd home, the log's files, names, output ----------------

BIG = "frame " * 1000  # 6000 bytes: journalctl nulls a field this long unless --all is given


def test_every_journal_read_passes_all_and_a_long_stack_trace_survives(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["journal"]["system"] = [crash(MESSAGE=BIG + "\nTAIL-OF-TRACE"),
                               dict(entry(BIG + "LONG-UNIT-LINE"), _UNIT="sshd.service")]
    b = Box(tmp_path, fx)
    for args in (["crashes", "7d"], ["unit", "sshd.service", "7d"]):
        p = b.run(*args)
        assert p.returncode == 0, p.stderr
        assert "TAIL-OF-TRACE" in p.stdout or "LONG-UNIT-LINE" in p.stdout, p.stdout
    for c in b.calls("journalctl"):
        assert "--all" in c["argv"], c["argv"]


def test_a_child_writing_200kb_to_stderr_does_not_hang_the_tool(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["stderr_bytes"] = 200000
    b = Box(tmp_path, fx)
    p = b.run("kernel", "boot", timeout=30)
    assert p.returncode == 0 and "kernel line" in p.stdout, p.returncode
    assert 0 < len(p.stderr) < 6000, len(p.stderr)  # only the first 4000 bytes are kept for display


def test_a_journal_read_that_runs_too_long_is_killed_and_says_so(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["journal_sleep"] = 30
    b = Box(tmp_path, fx)
    src = b.tool.read_text()
    src, n = re.subn(r"^JOURNAL_TIMEOUT = 300$", "JOURNAL_TIMEOUT = 2", src, flags=re.M)
    assert n == 1, n
    b.tool.write_text(src)
    t0 = time.time()
    p = b.run("kernel", "boot", timeout=20)
    assert time.time() - t0 < 15
    assert p.returncode == 124 and "timed out" in p.stderr, (p.returncode, p.stderr)


def test_home_comes_from_the_account_never_from_the_callers_environment(box):
    box.run("kernel", "boot")
    box.run("state", "both.service")
    assert box.log(), "the call log must be under the account's home"
    assert list(box.evil.iterdir()) == []
    assert {c["env"]["HOME"] for c in box.calls()} == {str(box.home)}
    src = TOOL.read_text()
    assert re.search(r"pwd\.getpwuid\(os\.getuid\(\)\)\.pw_dir", src)
    assert 'os.environ.get("HOME"' not in src and "expanduser" not in src
    assert 'os.environ.get("CLAUDE_CODE_SESSION_ID"' in src


def test_a_symlinked_call_log_is_not_written_through(tmp_path):
    b = Box(tmp_path, BASE)
    d = b.home / ".local" / "state" / "machine-log"
    d.mkdir(parents=True)
    target = tmp_path / "victim"
    target.write_text("keep\n")
    (d / "calls.jsonl").symlink_to(target)
    p = b.run("kernel", "boot")
    assert p.returncode == 0 and "call log" in p.stderr, p.stderr
    assert target.read_text() == "keep\n"


def test_a_symlinked_log_folder_is_not_written_through(tmp_path):
    b = Box(tmp_path, BASE)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    state = b.home / ".local" / "state"
    state.mkdir(parents=True)
    (state / "machine-log").symlink_to(elsewhere)
    p = b.run("kernel", "boot")
    assert p.returncode == 0 and "call log" in p.stderr, p.stderr
    assert list(elsewhere.iterdir()) == []


def test_the_call_log_is_mode_0600_and_argv_is_cut(box):
    box.run("bogus", "x" * 600, *["a"] * 30)
    r = box.log()[0]
    assert len(r["argv"]) <= 16 and all(len(a) <= 256 for a in r["argv"]), r["argv"]
    f = box.home / ".local" / "state" / "machine-log" / "calls.jsonl"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    src = TOOL.read_text()
    assert "O_NOFOLLOW" in src and "O_APPEND" in src


def _seat_log(b):
    return b.log()[-1]["seat"]


def test_a_fifo_or_a_symlink_for_sessions_json_gives_unknown_and_does_not_hang(tmp_path):
    b = Box(tmp_path, BASE)
    d = b.home / ".local" / "state" / "fleet-canonicals"
    d.mkdir(parents=True)
    os.mkfifo(d / "sessions.json")
    assert b.run("kernel", "boot", timeout=20).returncode == 0
    assert _seat_log(b) == "unknown"
    (d / "sessions.json").unlink()
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"seats": {"some-seat": {"sessionIds": ["sess-1"]}}}))
    (d / "sessions.json").symlink_to(real)
    assert b.run("kernel", "boot", timeout=20).returncode == 0
    assert _seat_log(b) == "unknown"


def test_an_oversize_sessions_json_gives_unknown(tmp_path):
    b = Box(tmp_path, BASE)
    d = b.home / ".local" / "state" / "fleet-canonicals"
    d.mkdir(parents=True)
    (d / "sessions.json").write_text(json.dumps({"seats": {"some-seat": {"sessionIds": ["sess-1"]}},
                                                  "pad": "x" * (5 * 1024 * 1024)}))
    assert b.run("kernel", "boot", timeout=20).returncode == 0
    assert _seat_log(b) == "unknown"


def test_unit_names_that_begin_with_a_dash_and_the_longest_name_pass(tmp_path):
    long = "a" * (255 - len(".service")) + ".service"
    b = Box(tmp_path, {"units": {"system": ["-.mount", "-.target", long]},
                       "journal": {"system": [dict(entry("root mount line"), _UNIT="-.mount")]}})
    p = b.run("unit", "-.mount", "boot")
    assert p.returncode == 0 and "root mount line" in p.stdout, (p.stdout, p.stderr)
    assert "--unit=-.mount" in b.calls("journalctl")[0]["argv"]
    assert b.run("state", "-.target").returncode == 0
    show = [c["argv"] for c in b.calls("systemctl") if "show" in c["argv"]][-1]
    assert show[-2:] == ["--", "-.target"], show
    assert b.run("state", long).returncode == 0
    p = b.run("state", "b" + long)  # 256 characters
    assert p.returncode == 2


@pytest.mark.parametrize("how", ["rc", "absent", "timeout"])
def test_an_unreadable_unit_list_is_named_in_the_refusal(tmp_path, how):
    fx = {"units": {"system": ["sshd.service"]}}
    if how == "rc":
        fx["list_rc"] = {"user": 1}
    if how == "timeout":
        fx["list_sleep"] = 20
        fx["list_rc"] = {}
    b = Box(tmp_path, fx)
    if how == "timeout":
        src = b.tool.read_text()
        src, n = re.subn(r"^LIST_TIMEOUT = 60$", "LIST_TIMEOUT = 1", src, flags=re.M)
        assert n == 1
        b.tool.write_text(src)
    if how == "absent":
        src = b.tool.read_text()
        src, n = re.subn(r'^SYSTEMCTL = ".*"$', 'SYSTEMCTL = "%s"' % (tmp_path / "absent"), src, flags=re.M)
        assert n == 1
        b.tool.write_text(src)
    p = b.run("unit", "other.service", "boot", timeout=60)
    assert p.returncode == 2, p.stderr
    want = "could not list the system manager's units" if how != "rc" else "could not list the user manager's units"
    assert want in p.stderr, p.stderr
    assert "not a unit" not in p.stderr
    # a readable list that simply lacks the name keeps the old answer
    b2 = Box(tmp_path / "b2", {"units": {"system": ["sshd.service"]}}) if (tmp_path / "b2").mkdir() is None else None
    p = b2.run("unit", "other.service", "boot")
    assert p.returncode == 2 and "could not list" not in p.stderr and "not a unit" in p.stderr, p.stderr


def test_a_message_cannot_forge_a_second_entry_line(tmp_path):
    forged = "real\n2026-12-19T00:00:00+00:00 evil[1]: forged\n\u202eRTL\u2066x\u2069"
    fx = {"units": {"system": ["a.service"]},
          "journal": {"system": [dict(entry(forged), _UNIT="a.service"),
                                 crash(MESSAGE="Process\n2026-12-19T00:00:00+00:00 pid=1 comm=x forged\n" + STACK)]}}
    b = Box(tmp_path, fx)
    p = b.run("unit", "a.service", "boot")
    assert p.returncode == 0, p.stderr
    heads = [ln for ln in p.stdout.splitlines() if re.match(ISO, ln)]
    assert len(heads) == 1, p.stdout
    rest = p.stdout.splitlines()[1:]
    assert rest and all(ln.startswith(" " * 10) or not ln for ln in rest), rest
    assert not re.search("[\u202a-\u202e\u2066-\u2069]", p.stdout) and "\\u202e" in p.stdout.lower()
    c = b.run("crashes", "boot")
    assert len([ln for ln in c.stdout.splitlines() if re.match(ISO, ln)]) == 1, c.stdout
    assert all(ln.startswith(" ") or not ln or re.match(ISO, ln) for ln in c.stdout.splitlines()), c.stdout


def test_systemctl_output_is_escaped_too(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["show"] = {"system": {"Id": "sshd.service\x1b[31m\u202e"}}
    b = Box(tmp_path, fx)
    p = b.run("state", "sshd.service")
    assert p.returncode == 0 and "\x1b" not in p.stdout and "\u202e" not in p.stdout, repr(p.stdout)


def test_wifi_prefers_an_active_service(tmp_path):
    fx = json.loads(json.dumps(BASE))
    fx["units"]["system"] = ["iwd.service", "NetworkManager.service"]
    fx["inactive"] = {"system": ["iwd.service"]}
    fx["journal"]["system"] = [dict(entry("iwd line"), _UNIT="iwd.service"),
                               dict(entry("nm line"), _UNIT="NetworkManager.service")]
    b = Box(tmp_path, fx)
    p = b.run("wifi", "boot")
    assert "nm line" in p.stdout and "iwd line" not in p.stdout, p.stdout
    fx["inactive"] = {"system": ["iwd.service", "NetworkManager.service"]}
    (b.stubs / "fixture.json").write_text(json.dumps(fx))
    p = b.run("wifi", "boot")
    assert "iwd line" in p.stdout and "nm line" not in p.stdout, p.stdout


def test_a_read_with_no_entries_says_so_on_one_line(tmp_path):
    b = Box(tmp_path, {"units": {"system": ["a.service"]}})
    for args in (["unit", "a.service", "7d"], ["kernel", "1h"], ["crashes", "1d"]):
        p = b.run(*args)
        assert p.returncode == 0, p.stderr
        assert p.stdout.strip() == "machine-log: no entries in this window", (args, p.stdout)


def test_the_changelog_entry_names_both_rows():
    text = (REPO / "CHANGELOG.md").read_text()
    i = text.index("`machine-log`: the journal and unit state")
    entry_text = text[i:text.index("\n---\n", i)]
    assert "write row" in entry_text and "grants nothing" in entry_text and "no write row" not in entry_text


# --- the program manager's ruling: no slice or scope, and two command-line shapes dropped -----------

@pytest.mark.parametrize("name", ["system.slice", "-.slice", "user-1.slice", "session-1.scope", "run-r1.scope"])
def test_slice_and_scope_units_are_refused_even_when_listed(tmp_path, name):
    b = Box(tmp_path, {"units": {"system": [name], "user": [name]}, "files": {"system": [name]},
                       "journal": BASE["journal"]})
    for args in (["unit", name, "7d"], ["state", name]):
        p = b.run(*args)
        assert p.returncode == 2, (args, p.returncode, p.stdout)
    assert not b.calls("journalctl")
    assert not [c for c in b.calls("systemctl") if "show" in c["argv"]]


@pytest.mark.parametrize("name", ["-.mount", "mnt-data.automount", "x.socket", "x.target", "x.path", "x.device",
                                  "x.swap", "x.timer", "x.service", "x.mount"])
def test_every_other_unit_kind_is_still_accepted(tmp_path, name):
    b = Box(tmp_path, {"units": {"system": [name]}, "journal": {"system": [dict(entry("ok line"), _UNIT=name)]}})
    p = b.run("unit", name, "boot")
    assert p.returncode == 0 and "ok line" in p.stdout, (p.stdout, p.stderr)


SUDO_SECRET = "made-up-sudo-secret-91c4"
RUN_SECRET = "made-up-run-secret-5d2e"
DROP_ENTRIES = [
    entry("jeremy : TTY=pts/1 ; PWD=/ ; USER=root ; COMMAND=/usr/bin/curl --token " + SUDO_SECRET,
          ident="sudo", pid="55"),
    entry("Started run-r123.service - /usr/bin/tool --password " + RUN_SECRET + ".", ident="systemd", pid="1"),
    entry("Starting run-u9.service - /usr/bin/tool " + RUN_SECRET + "...", ident="systemd", pid="1"),
    entry("Stopped run-r123.service - /usr/bin/tool " + RUN_SECRET + ".", ident="systemd", pid="1"),
    entry("Started run-p5-i6.scope - " + RUN_SECRET, ident="init", pid="1"),
    entry("Started sshd.service - OpenSSH Daemon.", ident="systemd", pid="1"),
    entry("a normal line", ident="prog", pid="7"),
]


@pytest.mark.parametrize("args,extra", [(["unit", "a.service", "7d"], {"_UNIT": "a.service"}),
                                        (["wifi", "1d"], {"_UNIT": "iwd.service"}),
                                        (["kernel", "boot"], {"_TRANSPORT": "kernel"}),
                                        (["crashes", "7d"], {"MESSAGE_ID": CRASH_ID})])
def test_sudo_command_lines_and_transient_unit_lines_are_dropped(tmp_path, args, extra):
    rows = [dict(e, **extra) for e in DROP_ENTRIES]
    b = Box(tmp_path, {"units": {"system": ["a.service", "iwd.service"]}, "journal": {"system": rows}})
    p = b.run(*args)
    assert p.returncode == 0, p.stderr
    for secret in (SUDO_SECRET, RUN_SECRET, "COMMAND="):
        assert secret not in p.stdout + p.stderr, (secret, p.stdout)
    assert "5 lines dropped" in p.stdout and "command line" in p.stdout, p.stdout
    assert len([ln for ln in p.stdout.splitlines() if "dropped" in ln]) == 1
    if args[0] != "crashes":
        assert "OpenSSH Daemon" in p.stdout and "a normal line" in p.stdout, p.stdout


def test_no_drop_line_when_nothing_was_dropped(box):
    assert "dropped" not in box.run("unit", "sshd.service", "boot").stdout


def test_the_header_states_the_guarantee_in_plain_words():
    head = TOOL.read_text().split('"""')[1]
    for phrase in ("no command-line field", "no `.slice` or `.scope` unit", "RESIDUAL", "sudo", "run-"):
        assert phrase in head, phrase



# --- the second round: fields other than the message, a FIFO log, the user manager, a half-read list -

def test_a_newline_in_the_identifier_or_pid_cannot_forge_a_line(tmp_path):
    forged = "x\n2026-12-19T00:00:00+00:00 evil[1]: forged"
    fx = {"units": {"system": ["a.service"]},
          "journal": {"system": [dict(entry("m", ident=forged, pid="7\n2026-12-19T00:00:00+00:00 e[2]: f"),
                                      _UNIT="a.service")]}}
    b = Box(tmp_path, fx)
    p = b.run("unit", "a.service", "boot")
    assert p.returncode == 0, p.stderr
    assert len(p.stdout.splitlines()) == 1 and "\\n" in p.stdout, p.stdout


def test_a_fifo_in_place_of_the_call_log_does_not_hang_the_tool(tmp_path):
    b = Box(tmp_path, BASE)
    d = b.home / ".local" / "state" / "machine-log"
    d.mkdir(parents=True)
    os.mkfifo(d / "calls.jsonl")
    p = b.run("kernel", "boot", timeout=20)
    assert p.returncode == 0 and "call log" in p.stderr, p.stderr


def test_the_user_managers_transient_unit_lines_are_dropped(tmp_path):
    rows = [dict(entry("Started run-u7.service - /usr/bin/tool " + RUN_SECRET, ident="systemd", pid="2345"),
                 _UNIT="pipewire.service"),
            dict(entry("user line", ident="pipewire", pid="2400"), _UNIT="pipewire.service")]
    b = Box(tmp_path, {"units": {"user": ["pipewire.service"]}, "journal": {"user": rows}})
    p = b.run("unit", "pipewire.service", "boot")
    assert p.returncode == 0, p.stderr
    assert RUN_SECRET not in p.stdout + p.stderr and "user line" in p.stdout, p.stdout
    assert "1 lines dropped" in p.stdout, p.stdout


def test_a_name_one_manager_holds_is_read_when_the_other_list_fails(tmp_path):
    b = Box(tmp_path, {"units": {"system": ["sshd.service"]}, "list_rc": {"user": 1},
                       "journal": BASE["journal"]})
    p = b.run("unit", "sshd.service", "boot")
    assert p.returncode == 0 and "sshd line one" in p.stdout, (p.stdout, p.stderr)
    assert "could not list the user manager's units" in p.stderr, p.stderr


# --- the third round: the reader's faults of 19:00 ---------------------------------------------------

@pytest.mark.parametrize("name", ["run-u12.service", "run-r1a2.service", "user@1000.service", "user@.service",
                                  "getty@.service", "foo@.timer"])
def test_transient_units_the_user_manager_and_templates_are_refused_even_when_listed(tmp_path, name):
    b = Box(tmp_path, {"units": {"system": [name], "user": [name]}, "files": {"system": [name]},
                       "journal": BASE["journal"]})
    for args in (["unit", name, "7d"], ["state", name]):
        p = b.run(*args)
        assert p.returncode == 2 and "refused" in p.stderr, (args, p.returncode, p.stdout)
    assert not b.calls("journalctl")
    assert not [c for c in b.calls("systemctl") if "show" in c["argv"]]


@pytest.mark.parametrize("name", ["getty@tty1.service", "user-runtime-dir@1000.service", "runner.service"])
def test_template_instances_and_names_merely_like_run_pass(tmp_path, name):
    b = Box(tmp_path, {"units": {"system": [name]}, "journal": {"system": [dict(entry("ok line"), _UNIT=name)]}})
    p = b.run("unit", name, "boot")
    assert p.returncode == 0 and "ok line" in p.stdout, (p.stdout, p.stderr)


MORE_SECRET = "made-up-more-secret-3e8b"
MORE_DROPS = [
    entry("jeremy : (command continued) --token " + MORE_SECRET, ident="sudo", pid="56"),
    dict(entry("jeremy : TTY=pts/1 ; USER=root ; COMMAND=/usr/bin/x " + MORE_SECRET, ident=None, pid="57"),
         _COMM="sudo"),
    entry("Failed to start run-u12.service - /usr/bin/tool --password " + MORE_SECRET + ".", ident="systemd", pid="1"),
    entry("Dependency failed for run-u13.service - /usr/bin/tool " + MORE_SECRET + ".", ident="systemd", pid="1"),
    entry("Timed out starting run-u14.service - " + MORE_SECRET, ident="systemd", pid="1"),
    entry("Condition check resulted in run-u15.service - " + MORE_SECRET + " being skipped.", ident="systemd",
          pid="1"),
    entry("jeremy: Executing command [USER=root] [TTY=/dev/pts/1] [CWD=/] [COMMAND=/usr/bin/x " + MORE_SECRET + "]",
          ident="pkexec", pid="58"),
    entry("(root) CMD (/usr/bin/backup --key " + MORE_SECRET + ")", ident="CROND", pid="59"),
    entry("jeremy ran command /usr/bin/x " + MORE_SECRET + " as root from /", ident="doas", pid="60"),
    entry('audit: type=1327 audit(1766000000.000:42): proctitle=2F7573722F62696E2F78 ' + MORE_SECRET,
          ident="kernel", pid=None),
    entry("a kept line", ident="prog", pid="7"),
]


def test_more_command_line_shapes_are_dropped(tmp_path):
    rows = [dict(e, _UNIT="a.service") for e in MORE_DROPS]
    b = Box(tmp_path, {"units": {"system": ["a.service"]}, "journal": {"system": rows}})
    p = b.run("unit", "a.service", "7d")
    assert p.returncode == 0, p.stderr
    assert MORE_SECRET not in p.stdout + p.stderr, p.stdout
    assert "10 lines dropped" in p.stdout and "a kept line" in p.stdout, p.stdout


def test_a_window_whose_every_line_was_dropped_does_not_also_say_no_entries(tmp_path):
    rows = [dict(DROP_ENTRIES[0], _UNIT="a.service")]
    b = Box(tmp_path, {"units": {"system": ["a.service"]}, "journal": {"system": rows}})
    p = b.run("unit", "a.service", "7d")
    assert p.returncode == 0, p.stderr
    assert "1 lines dropped" in p.stdout and "no entries in this window" not in p.stdout, p.stdout


def test_a_systemctl_call_that_runs_too_long_says_it_timed_out(tmp_path):
    b = Box(tmp_path, BASE)
    stub = (b.stubs / "systemctl").read_text().replace('elif verb == "list-timers":',
                                                       'elif verb == "list-timers":\n    time.sleep(30)')
    (b.stubs / "systemctl").write_text(stub)
    src, n = re.subn(r"^RUN_TIMEOUT = 120$", "RUN_TIMEOUT = 1", b.tool.read_text(), flags=re.M)
    assert n == 1
    b.tool.write_text(src)
    p = b.run("timers", timeout=30)
    assert p.returncode == 124 and "timed out" in p.stderr, (p.returncode, p.stderr)


def test_help_names_no_other_verb(box):
    p = box.run("--help")
    shown = set(re.findall(r"^\s*machine-log (\S+)", p.stdout, re.M))
    assert shown == {"unit", "kernel", "wifi", "crashes", "state", "timers", "--help"}, shown


def test_the_published_texts_state_the_residual_and_the_refusals():
    # The changelog is read from the tool's own entry, by its heading: a later entry may name the tool too.
    for rel, mark in (("dot_claude/tooling-reference.md", "machine-log"), ("CHANGELOG.md", "(`machine-log`:")):
        text = (REPO / rel).read_text()
        i = text.index(mark)
        part = text[i:i + 4000]
        assert "any unit kind" not in part, rel
        assert "residual" in part.lower() and ".slice" in part and "dropped" in part, rel
    ref = (REPO / "dot_claude/tooling-reference.md").read_text()
    assert "the first of iwd" not in ref
    head = TOOL.read_text().split('"""')[1]
    assert "124" in head

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
