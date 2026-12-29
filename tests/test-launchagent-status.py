#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for launchagent-status, which reports LaunchAgent plists that are deployed but not loaded.

Run: python3 tests/apply-suites.py run suite-launchagent-status
 or: uv run --script tests/test-launchagent-status.py [-k <pattern>]

The tool is Python for macOS; these tests run it on any machine by putting fake `uname`,
`launchctl` and `plutil` first on PATH in a scratch directory. The fakes read their answers from
the scratch tree: a "plist" is a text file of `Key=Value` lines (which the fake plutil extracts
from), launchd's loaded set is one file per label under `loaded/` (its content is what
`launchctl print gui/<uid>/<label>` prints), and `disabled.txt` is what `print-disabled` prints.

What is held: not macOS and an unreadable gui domain are exit 3 (cannot tell); a loaded agent is
fine; an unloaded one is NOT-LOADED and exit 1; both spellings of launchd's disabled list and the
plist's own Disabled key make an agent disabled (not a problem); a plist with no Label is
unreadable; an agent launchd loaded from another file is loaded-elsewhere; `--problems` filters;
`--json` parses and carries the counts; an empty or absent directory is zero agents, exit 0.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_launchagent-status"

FAKE_UNAME = '#!/bin/sh\nprintf "%s\\n" "${FAKE_UNAME:-Darwin}"\n'

FAKE_LAUNCHCTL = r'''#!/bin/sh
echo "$*" >> "$FAKE_ROOT/calls"
case "$1" in
    print)
        case "$2" in
            gui/*/*)
                label=${2#gui/*/}
                if [ -f "$FAKE_ROOT/loaded/$label" ]; then
                    cat "$FAKE_ROOT/loaded/$label"
                    # running/<label> holds how many more prints show the agent mid-run.
                    if [ -f "$FAKE_ROOT/running/$label" ]; then
                        n=$(cat "$FAKE_ROOT/running/$label")
                        if [ "$n" -gt 0 ]; then
                            printf '\tpid = 4242\n'
                            echo $((n - 1)) > "$FAKE_ROOT/running/$label"
                        fi
                    fi
                    exit 0
                fi
                echo "Could not find service \"$label\" in domain for user gui: 501" >&2
                exit 113 ;;
            gui/*) exit "${FAKE_DOMAIN_RC:-0}" ;;
        esac ;;
    print-disabled)
        [ -f "$FAKE_ROOT/disabled.txt" ] && cat "$FAKE_ROOT/disabled.txt"
        exit 0 ;;
    bootout)
        label=${2#gui/*/}
        [ -f "$FAKE_ROOT/loaded/$label" ] || exit 113
        rm -f "$FAKE_ROOT/loaded/$label"
        exit 0 ;;
    bootstrap)
        if [ -f "$FAKE_ROOT/bootstrap-fail" ]; then
            echo "Bootstrap failed: 5: Input/output error" >&2
            exit 5
        fi
        label=$(sed -n 's/^Label=//p' "$3" | sed -n 1p)
        printf '%s = {\n\tactive count = 1\n\tpath = %s\n\tstdout path = /tmp/x\n}\n' "$label" "$3" \
            > "$FAKE_ROOT/loaded/$label"
        exit 0 ;;
    enable) exit 0 ;;
esac
exit 64
'''

# tmux list-sessions: prints tmux-sessions.txt when it exists, exits FAKE_TMUX_RC (default 0).
FAKE_TMUX = r'''#!/bin/sh
echo "tmux $*" >> "$FAKE_ROOT/calls"
[ -f "$FAKE_ROOT/tmux-sessions.txt" ] && cat "$FAKE_ROOT/tmux-sessions.txt"
[ -n "${FAKE_TMUX_STDERR:-}" ] && echo "$FAKE_TMUX_STDERR" >&2
exit "${FAKE_TMUX_RC:-0}"
'''

# plutil -extract KEY raw -o - FILE over a Key=Value text file.
FAKE_PLUTIL = r'''#!/bin/sh
key=$2
file=$6
[ -f "$file" ] || exit 1
val=$(sed -n "s/^$key=//p" "$file" | sed -n 1p)
[ -n "$(grep "^$key=" "$file")" ] || exit 1
printf '%s\n' "$val"
'''


class Fake:
    def __init__(self, tmp: Path):
        self.root = tmp / "root"
        self.bin = tmp / "fakebin"
        self.agents = tmp / "LaunchAgents"
        for d in (self.root / "loaded", self.bin, self.agents):
            d.mkdir(parents=True)
        for name, body in (("uname", FAKE_UNAME), ("launchctl", FAKE_LAUNCHCTL),
                           ("plutil", FAKE_PLUTIL), ("tmux", FAKE_TMUX)):
            p = self.bin / name
            p.write_text(body)
            p.chmod(0o755)

    def plist(self, name, label=None, **keys):
        lines = [] if label is None else ["Label=%s" % label]
        lines += ["%s=%s" % kv for kv in keys.items()]
        p = self.agents / name
        p.write_text("\n".join(lines) + "\n")
        return p

    def load(self, label, path):
        (self.root / "loaded" / label).write_text(
            "%s = {\n\tactive count = 1\n\tpath = %s\n\tstdout path = /tmp/x\n}\n" % (label, path))

    def disabled(self, text):
        (self.root / "disabled.txt").write_text(text)

    def run(self, *args, **extra):
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                   FAKE_ROOT=str(self.root), HOME=str(self.root))
        env.pop("XDG_STATE_HOME", None)
        env.pop("TMUX", None)
        env.pop("LAUNCHAGENT_STATUS_BOOTSTRAP_PAUSE", None)
        env.update(extra)
        return subprocess.run([sys.executable, str(TOOL), *args], env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)

    def check(self, *args, **extra):
        return self.run("--dir", str(self.agents), *args, **extra)

    def reload(self, *args, **extra):
        return self.run("reload", "--dir", str(self.agents), *args, **extra)

    def calls(self):
        p = self.root / "calls"
        return p.read_text().splitlines() if p.exists() else []

    def acted(self, verb):
        """The launchctl calls of one verb (bootout, bootstrap), in order."""
        return [c for c in self.calls() if c.split()[0] == verb]

    def record(self, label):
        p = self.root / ".local" / "state" / "launchagent-status" / (label + ".sha256")
        return p.read_text().strip() if p.exists() else None

    def running(self, label, prints):
        (self.root / "running").mkdir(exist_ok=True)
        (self.root / "running" / label).write_text(str(prints))


@pytest.fixture
def f(tmp_path):
    return Fake(tmp_path)


def test_not_macos_cannot_tell(f):
    r = f.check(FAKE_UNAME="Linux")
    assert r.returncode == 3
    assert "launchagent-status: not macOS; there are no LaunchAgents to check" in r.stderr


def test_an_unreadable_gui_domain_cannot_tell(f):
    f.load("com.x.a", f.plist("a.plist", "com.x.a"))
    r = f.check(FAKE_DOMAIN_RC="113")
    assert r.returncode == 3
    assert "gui domain" in r.stderr and "cannot tell" in r.stderr
    assert "NOT-LOADED" not in r.stdout


def test_a_loaded_agent_is_fine(f):
    p = f.plist("a.plist", "com.x.a")
    f.load("com.x.a", p)
    r = f.check()
    assert r.returncode == 0
    assert "loaded  com.x.a  %s" % p in r.stdout
    assert "1 agents: 1 loaded, 0 disabled, 0 not loaded, 0 stale, 0 other problems" in r.stdout


def test_an_unloaded_agent_is_a_problem(f):
    p = f.plist("a.plist", "com.x.a")
    r = f.check()
    assert r.returncode == 1
    assert "NOT-LOADED  com.x.a  %s" % p in r.stdout
    assert "1 agents: 0 loaded, 0 disabled, 1 not loaded, 0 stale, 0 other problems" in r.stdout


@pytest.mark.parametrize("spelling", ["disabled", "true"])
def test_launchd_disabled_list_makes_an_agent_disabled(f, spelling):
    f.plist("a.plist", "com.x.a")
    f.disabled('disabled services = {\n\t"com.x.a" => %s\n\t"com.x.other" => enabled\n}\n' % spelling)
    r = f.check()
    assert r.returncode == 0, r.stdout
    assert "disabled  com.x.a" in r.stdout
    assert "NOT-LOADED" not in r.stdout
    assert "1 disabled" in r.stdout


@pytest.mark.parametrize("spelling", ["enabled", "false"])
def test_an_enabled_entry_in_the_disabled_list_does_not_disable(f, spelling):
    f.plist("a.plist", "com.x.a")
    f.disabled('disabled services = {\n\t"com.x.a" => %s\n}\n' % spelling)
    r = f.check()
    assert r.returncode == 1
    assert "NOT-LOADED  com.x.a" in r.stdout


def test_the_plist_disabled_key_makes_an_agent_disabled(f):
    f.plist("a.plist", "com.x.a", Disabled="true")
    r = f.check()
    assert r.returncode == 0, r.stdout
    assert "disabled  com.x.a" in r.stdout


def test_a_plist_disabled_false_does_not_disable(f):
    f.plist("a.plist", "com.x.a", Disabled="false")
    r = f.check()
    assert r.returncode == 1
    assert "NOT-LOADED  com.x.a" in r.stdout


def test_a_plist_with_no_label_is_unreadable(f):
    p = f.plist("bad.plist")
    r = f.check()
    assert r.returncode == 1
    assert "unreadable  -  %s" % p in r.stdout
    assert "0 not loaded, 0 stale, 1 other problems" in r.stdout


def test_an_agent_loaded_from_another_file_is_loaded_elsewhere(f):
    p = f.plist("a.plist", "com.x.a")
    f.load("com.x.a", "/somewhere/else/a.plist")
    r = f.check()
    assert r.returncode == 1
    line = next(ln for ln in r.stdout.splitlines() if ln.startswith("loaded-elsewhere"))
    assert str(p) in line and "/somewhere/else/a.plist" in line
    assert "0 loaded, 0 disabled, 0 not loaded, 0 stale, 1 other problems" in r.stdout


def test_problems_prints_only_problem_lines_and_the_summary(f):
    good = f.plist("a.plist", "com.x.a")
    f.load("com.x.a", good)
    f.plist("b.plist", "com.x.b")
    f.plist("c.plist", "com.x.c", Disabled="true")
    r = f.check("--problems")
    assert r.returncode == 1
    lines = r.stdout.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("NOT-LOADED  com.x.b")
    assert lines[1].startswith("3 agents: 1 loaded, 1 disabled, 1 not loaded")


def test_agents_are_listed_sorted(f):
    for n in ("b", "a", "c"):
        f.load("com.x." + n, f.plist(n + ".plist", "com.x." + n))
    r = f.check()
    labels = [ln.split()[1] for ln in r.stdout.splitlines() if ln.startswith("loaded")]
    assert labels == ["com.x.a", "com.x.b", "com.x.c"]


def test_json_parses_and_carries_states_and_the_problem_count(f):
    good = f.plist("a.plist", "com.x.a")
    f.load("com.x.a", good)
    f.plist("b.plist", 'com.x."b"\\')
    f.load("com.x.e", "/elsewhere.plist")
    el = f.plist("e.plist", "com.x.e")
    r = f.check("--json")
    assert r.returncode == 1
    data = json.loads(r.stdout)
    assert data["dir"] == str(f.agents)
    assert data["domain"] == "gui/%d" % os.getuid()
    assert data["problems"] == 2
    by = {a["label"]: a for a in data["agents"]}
    assert by["com.x.a"]["state"] == "loaded" and by["com.x.a"]["loaded_path"] == str(good)
    assert by['com.x."b"\\']["state"] == "NOT-LOADED" and by['com.x."b"\\']["loaded_path"] is None
    assert by["com.x.e"]["state"] == "loaded-elsewhere"
    assert by["com.x.e"]["loaded_path"] == "/elsewhere.plist" and by["com.x.e"]["file"] == str(el)


def test_json_for_a_clean_directory_has_no_problems(f):
    f.load("com.x.a", f.plist("a.plist", "com.x.a"))
    r = f.check("--json")
    assert r.returncode == 0
    assert json.loads(r.stdout)["problems"] == 0


def test_an_empty_directory_is_zero_agents(f):
    r = f.check()
    assert r.returncode == 0
    assert "no LaunchAgent plists" in r.stdout
    assert "0 agents: 0 loaded, 0 disabled, 0 not loaded, 0 stale, 0 other problems" in r.stdout
    assert json.loads(f.check("--json").stdout)["agents"] == []


def test_an_absent_directory_is_zero_agents(f):
    r = f.run("--dir", str(f.agents / "nowhere"))
    assert r.returncode == 0
    assert "0 agents" in r.stdout


def test_the_default_directory_is_home_library_launchagents(f):
    d = f.root / "Library" / "LaunchAgents"
    d.mkdir(parents=True)
    (d / "a.plist").write_text("Label=com.x.a\n")
    r = f.run()
    assert r.returncode == 1
    assert "NOT-LOADED  com.x.a  %s" % (d / "a.plist") in r.stdout


def test_a_directory_reached_through_a_symlink_is_the_same_directory(f, tmp_path):
    p = f.plist("a.plist", "com.x.a")
    f.load("com.x.a", p)  # launchd knows the real path
    link = tmp_path / "linked"
    link.symlink_to(f.agents)
    r = f.run("--dir", str(link))
    assert r.returncode == 0, r.stdout
    assert "loaded  com.x.a  %s" % (link / "a.plist") in r.stdout
    assert "loaded-elsewhere" not in r.stdout


@pytest.mark.parametrize("args", [["--bogus"], ["--dir"]])
def test_usage_errors_are_exit_2(f, args):
    assert f.run(*args).returncode == 2


def test_help_is_exit_0_and_names_the_stale_limit_and_reload(f):
    r = f.run("--help")
    assert r.returncode == 0
    assert "STALE is known only for an agent this tool loaded" in r.stdout
    assert "launchagent-status reload [--dir DIR] [--changed]" in r.stdout


# --- STALE in the report ---------------------------------------------------------------------------

def agent(f, label="com.x.a", **keys):
    """A plist named for its label, as `reload` finds it."""
    return f.plist(label + ".plist", label, **keys)


def test_a_loaded_agent_with_no_record_says_current_is_unknown(f):
    p = agent(f)
    f.load("com.x.a", p)
    r = f.check()
    assert r.returncode == 0
    assert "loaded  com.x.a  %s (its load was not recorded, so current or stale is unknown)" % p in r.stdout
    assert json.loads(f.check("--json").stdout)["agents"][0]["current"] is None


def test_an_agent_changed_since_reload_is_stale(f):
    p = agent(f)
    assert f.reload("com.x.a").returncode == 0
    assert f.check().returncode == 0
    p.write_text(p.read_text() + "PATH=/usr/bin:/bin:/usr/sbin:/sbin\n")
    r = f.check()
    assert r.returncode == 1
    assert ("STALE  com.x.a  %s (changed since it was loaded; reload: launchagent-status reload com.x.a)"
            % p) in r.stdout
    assert "1 agents: 0 loaded, 0 disabled, 0 not loaded, 1 stale, 0 other problems" in r.stdout
    assert f.check("--problems").stdout.splitlines()[0].startswith("STALE  com.x.a")
    data = json.loads(f.check("--json").stdout)
    assert data["problems"] == 1
    assert data["agents"][0]["state"] == "STALE" and data["agents"][0]["current"] is False


def test_a_reloaded_agent_is_current(f):
    agent(f)
    f.reload("com.x.a")
    r = f.check("--json")
    assert r.returncode == 0
    a = json.loads(r.stdout)["agents"][0]
    assert a["state"] == "loaded" and a["current"] is True
    assert "not recorded" not in f.check().stdout


def test_xdg_state_home_moves_the_record(f, tmp_path):
    agent(f)
    f.reload("com.x.a", XDG_STATE_HOME=str(tmp_path / "xdg"))
    assert (tmp_path / "xdg" / "launchagent-status" / "com.x.a.sha256").exists()
    assert f.record("com.x.a") is None


# --- reload -------------------------------------------------------------------------------------------

def test_reload_loads_an_unloaded_agent_and_records_its_hash(f):
    p = agent(f)
    r = f.reload("com.x.a")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["loaded: com.x.a"]
    assert f.acted("bootout") == []
    assert f.acted("bootstrap") == ["bootstrap gui/%d %s" % (os.getuid(), p)]
    assert "enable gui/%d/com.x.a" % os.getuid() in f.calls()
    assert f.record("com.x.a") == hashlib.sha256(p.read_bytes()).hexdigest()


def test_reload_of_a_loaded_agent_boots_it_out_first(f):
    p = agent(f)
    f.load("com.x.a", p)
    r = f.reload("com.x.a")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["reloaded: com.x.a"]
    verbs = [c.split()[0] for c in f.calls() if c.split()[0] in ("bootout", "bootstrap", "enable")]
    assert verbs == ["bootout", "bootstrap", "enable"]


def test_reload_waits_out_a_run_in_progress(f):
    agent(f)
    f.load("com.x.a", f.agents / "com.x.a.plist")
    f.running("com.x.a", 2)
    r = f.reload("com.x.a", "--wait", "30")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["reloaded: com.x.a"]
    assert (f.root / "running" / "com.x.a").read_text().strip() == "0"


def test_reload_skips_an_agent_still_running_after_the_wait(f):
    agent(f)
    f.load("com.x.a", f.agents / "com.x.a.plist")
    f.running("com.x.a", 1000)
    r = f.reload("com.x.a", "--wait", "1")
    assert r.returncode == 1
    assert "com.x.a: still running after 1 s, so not reloaded" in r.stderr
    assert f.acted("bootout") == [] and f.acted("bootstrap") == []
    assert f.record("com.x.a") is None


def test_a_failed_bootstrap_is_exit_1_and_records_nothing(f):
    agent(f)
    (f.root / "bootstrap-fail").write_text("")
    r = f.reload("com.x.a", LAUNCHAGENT_STATUS_BOOTSTRAP_PAUSE="0.05")
    assert r.returncode == 1
    assert "com.x.a: launchctl bootstrap failed (exit 5): Bootstrap failed: 5: Input/output error" in r.stderr
    assert len(f.acted("bootstrap")) == 5
    assert f.record("com.x.a") is None


def test_a_failed_bootstrap_pauses_1_s_between_tries_and_not_after_the_last(f, monkeypatch):
    """The retry's timing, read without waiting it out: the tool loaded as a module with its
    launchctl call and its clock replaced."""
    import importlib.machinery
    import importlib.util
    monkeypatch.delenv("LAUNCHAGENT_STATUS_BOOTSTRAP_PAUSE", raising=False)
    loader = importlib.machinery.SourceFileLoader("launchagent_status_retry", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    seen = []
    monkeypatch.setattr(mod, "run3", lambda *a: seen.append("try") or (5, "", "failed"))
    monkeypatch.setattr(mod.time, "sleep", lambda s: seen.append(s))
    assert mod.bootstrap("gui/1", "/p.plist") == (5, "failed")
    assert seen == ["try", 1.0, "try", 1.0, "try", 1.0, "try", 1.0, "try"]


def test_one_failure_does_not_stop_the_other_labels(f):
    agent(f, "com.x.b")
    r = f.reload("com.x.missing", "com.x.b")
    assert r.returncode == 1
    assert "com.x.missing: no plist at" in r.stderr
    assert "loaded: com.x.b" in r.stdout


@pytest.mark.parametrize("args,rc", [([], 2), (["--bogus", "com.x.a"], 2)])
def test_reload_usage_errors(f, args, rc):
    assert f.run("reload", *args).returncode == rc


def test_reload_cannot_tell_off_macos_or_with_no_gui_domain(f):
    agent(f)
    assert f.reload("com.x.a", FAKE_UNAME="Linux").returncode == 3
    assert f.reload("com.x.a", FAKE_DOMAIN_RC="113").returncode == 3
    assert f.acted("bootstrap") == []


# --- reload --changed (what the apply runs) ----------------------------------------------------

def test_changed_leaves_an_unloaded_agent_alone(f):
    agent(f)
    r = f.reload("--changed", "com.x.a")
    assert r.returncode == 0
    assert r.stdout.splitlines() == [
        "not loaded, left alone: com.x.a (its owner loads it once: launchagent-status reload com.x.a)"]
    assert f.acted("bootstrap") == []


def test_changed_skips_an_agent_whose_record_matches(f):
    agent(f)
    f.reload("com.x.a")
    before = len(f.calls())
    r = f.reload("--changed", "com.x.a")
    assert r.returncode == 0
    assert r.stdout.splitlines() == ["current: com.x.a"]
    assert not any(c.split()[0] in ("bootout", "bootstrap") for c in f.calls()[before:])


@pytest.mark.parametrize("recorded", [False, True])
def test_changed_reloads_a_stale_or_unrecorded_agent(f, recorded):
    p = agent(f)
    if recorded:
        f.reload("com.x.a")
        p.write_text(p.read_text() + "X=1\n")
    else:
        f.load("com.x.a", p)
    r = f.reload("--changed", "com.x.a")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["reloaded: com.x.a"]
    assert f.record("com.x.a") == hashlib.sha256(p.read_bytes()).hexdigest()
    assert f.check().returncode == 0


def test_changed_defers_a_resident_agent_and_the_report_shows_it_stale(f):
    p = agent(f, KeepAlive="true")
    f.load("com.x.a", p)
    r = f.reload("--changed", "com.x.a")
    assert r.returncode == 0
    assert r.stdout.splitlines() == [
        "STALE: com.x.a still runs its old plist; not reloaded, because it is a resident service, "
        "which a reload ends. At a convenient time, from a terminal outside it: "
        "launchagent-status reload com.x.a"]
    assert f.acted("bootout") == [] and f.acted("bootstrap") == []
    assert f.record("com.x.a") == "deferred"
    assert f.check().returncode == 1
    assert "STALE  com.x.a" in f.check().stdout


def test_an_explicit_reload_of_a_resident_agent_reloads_it(f):
    p = agent(f, KeepAlive="true")
    f.load("com.x.a", p)
    r = f.reload("com.x.a")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["reloaded: com.x.a"]
    assert len(f.acted("bootout")) == 1


TMUX = "local.dotfiles.tmux-server"


def tmux_agent(f):
    p = agent(f, TMUX, KeepAlive="true")
    f.load(TMUX, p)
    return p


def test_changed_reloads_the_tmux_server_when_it_has_no_sessions(f):
    tmux_agent(f)
    r = f.reload("--changed", TMUX)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["reloaded: %s" % TMUX]
    assert "tmux list-sessions -F #{session_name}" in f.calls()


@pytest.mark.parametrize("sessions,rc,stderr", [
    ("main\n", "0", ""),                                        # sessions open
    ("", "1", "no server running on /private/tmp/tmux-501/default"),  # another socket
    ("", "127", "tmux: command not found"),                     # tmux not found
])
def test_changed_defers_the_tmux_server_unless_it_is_seen_idle(f, sessions, rc, stderr):
    tmux_agent(f)
    (f.root / "tmux-sessions.txt").write_text(sessions)
    r = f.reload("--changed", TMUX, FAKE_TMUX_RC=rc, FAKE_TMUX_STDERR=stderr)
    assert r.returncode == 0
    assert r.stdout.startswith("STALE: %s still runs its old plist; not reloaded, because it closes "
                               "every tmux session." % TMUX)
    assert f.acted("bootout") == []
    assert f.record(TMUX) == "deferred"


def test_changed_inside_tmux_defers_the_tmux_server_without_asking_it(f):
    tmux_agent(f)
    r = f.reload("--changed", TMUX, TMUX="/private/tmp/tmux-501/default,1,0")
    assert r.returncode == 0
    assert "deferred: this runs inside tmux" in r.stdout
    assert f.acted("bootout") == []
    assert not any(c.startswith("tmux ") for c in f.calls())


def test_an_explicit_reload_of_the_tmux_server_is_refused_inside_tmux(f):
    tmux_agent(f)
    r = f.reload(TMUX, TMUX="/private/tmp/tmux-501/default,1,0")
    assert r.returncode == 1
    assert "refused from inside tmux" in r.stderr
    assert f.acted("bootout") == []


def test_an_explicit_reload_of_the_tmux_server_outside_tmux_reloads_it(f):
    tmux_agent(f)
    (f.root / "tmux-sessions.txt").write_text("main\n")
    r = f.reload(TMUX)
    assert r.returncode == 0, r.stderr
    assert len(f.acted("bootout")) == 1
    assert f.record(TMUX) == hashlib.sha256((f.agents / (TMUX + ".plist")).read_bytes()).hexdigest()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
