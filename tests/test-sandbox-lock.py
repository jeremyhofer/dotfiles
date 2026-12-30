#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the sandbox lock and its way back: the places the shared settings hide from every
sandboxed command, `sandbox-lock` (the one command that takes the lock out, and its opposite), and
the apply's honouring of what the tool leaves behind.

Run: python3 tests/apply-suites.py run suite-sandbox-lock
 or: uv run --script tests/test-sandbox-lock.py [-k <pattern>]

What is held:

* The lock is DATA: one path per line in home/.chezmoitemplates/sandbox-lock.linux (an empty .darwin twin),
  rendered into sandbox.filesystem.denyRead of ~/.claude/settings.json by the merge script with the
  user id taken from the machine. No code names a place, so a later part adds a line and no code. A
  domain's own denyRead joins the base's entries, each once, base first. On macOS nothing renders.
* `sandbox-lock off` removes the entries from the live settings and writes the state file and a dated
  log line; `on` reverses each step; each says what it changed and names the record; a repeat changes
  nothing and says so. It refuses under CLAUDECODE, when process 1 is bwrap, and on Linux when process
  1's name cannot be read (a sandbox can hide it). It refuses a symlink or a file that is not plain at
  any path it touches.
* An empty file where the state folder belongs, which a sandbox can leave there, counts as no folder:
  the tool replaces it, and the apply makes the folder beforehand.
* The apply (the merge script) leaves the entries out ONLY for a state file the tool wrote, whole and
  well formed, read without following a link; every other state is "the lock is in" (one case each).
* A failing fragment, or one with no denyRead, leaves every denyRead entry of the live file in place,
  after the lock's.
* No write grant covers the state folder or the settings file, and permissions.deny holds Edit rules
  for both, so no session can run the command or change what it leaves behind. The real
  sandbox's refusal is shown at part 5's live run, not here: a suite cannot nest bwrap in a session.
* The apply's after-script says that the lock is in and names the command that takes it out.
* TMUX_TMPDIR is set to the runtime directory through session_env.

Every run of the tool uses a fixture HOME under pytest's tmp_path; nothing of the machine's own
settings or state is read or written. The chezmoi renders skip where chezmoi is not installed.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / source_path("private_dot_local") / "bin" / "executable_sandbox-lock"
MODIFY = REPO / source_path("dot_claude") / "modify_settings.json.tmpl"
JSON_TMPL = REPO / source_path("private_dot_local") / "share" / "dotfiles" / "sandbox-lock.json.tmpl"
DIRS_TMPL = REPO / source_path("run_after_create-sandbox-deny-dirs.sh.tmpl")
AFTER_TMPL = REPO / source_path("run_onchange_after_announce-sandbox-lock.sh.tmpl")
LINUX_FRAGMENT = REPO / source_path(".chezmoitemplates") / "sandbox-lock.linux"
DARWIN_FRAGMENT = REPO / source_path(".chezmoitemplates") / "sandbox-lock.darwin"
GRANTS = REPO / source_path(".chezmoidata") / "sandbox-grants.toml"
needs_chezmoi = pytest.mark.skipif(shutil.which("chezmoi") is None or shutil.which("jq") is None,
                                   reason="chezmoi or jq not installed")
needs_linux = pytest.mark.skipif(sys.platform != "linux", reason="the lock is Linux only")

# The entries of a fixture HOME's deployed copy, the way the apply renders them (a made-up user id).
ENTRIES = ["/run/user/4242", "/tmp/.X11-unix", "/run/ssh-unix-local", "/run/dbus"]
# What the lock's list names after its first four folders, in the list's order: sockets, then two folders of
# sockets.
LOCK_SOCKETS = ["/run/systemd/%s" % n for n in (
    "io.systemd.AskPassword", "io.systemd.Credentials", "io.systemd.FactoryReset", "io.systemd.Import",
    "io.systemd.SysInstall", "io.systemd.SysUpdate", "io.systemd.sysext", "io.systemd.Login", "io.systemd.Shutdown",
    "io.systemd.Manager", "io.systemd.ManagedOOM", "io.systemd.Hostname", "resolve/io.systemd.Resolve",
    "resolve/io.systemd.Resolve.Monitor", "netif/io.systemd.Network", "userdb/io.systemd.DynamicUser",
    "machine/io.systemd.Machine", "machine/io.systemd.MachineImage", "io.systemd.StorageProvider/block",
    "io.systemd.StorageProvider/fs")] + [
    "/run/polkit/agent-helper.socket", "/run/cups/cups.sock",
    "/run/avahi-daemon/socket", "/run/seatd.sock"] + ["/run/systemd/%s" % n for n in (
        "io.systemd.VarlinkMonitor", "io.systemd.CryptEnroll", "io.systemd.PTYBroker", "io.systemd.Timedate",
        "report", "resolve.hook")]


def lock_places(uid=None):
    """The whole list as the apply renders it on Linux."""
    uid = os.getuid() if uid is None else uid
    return ["/run/user/%d" % uid, "/tmp/.X11-unix", "/run/ssh-unix-local", "/run/dbus"] + LOCK_SOCKETS


ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d"


@pytest.fixture(autouse=True)
def no_managed_settings(tmp_path, monkeypatch):
    """The tool reads the managed settings too; no test reads the machine's own."""
    d = tmp_path / "managed"
    d.mkdir()
    monkeypatch.setenv("SANDBOX_LOCK_MANAGED_DIR", str(d))
    return d


def load_tool():
    loader = importlib.machinery.SourceFileLoader("sandbox_lock", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sandbox_lock", loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def tool():
    return load_tool()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fixture HOME with live settings that hold the lock's entries and one more, and the deployed
    copy of the lock's entries. The guards that read the environment and process 1 are neutral."""
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    (h / ".local" / "share" / "dotfiles").mkdir(parents=True)
    (h / ".claude" / "settings.json").write_text(json.dumps(
        {"keep": 1, "sandbox": {"enabled": True,
                                "filesystem": {"denyRead": ENTRIES + ["~/domain-only"], "allowWrite": ["~/x"]}}},
        indent=2) + "\n")
    (h / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(json.dumps({"entries": ENTRIES}))
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CLAUDECODE", raising=False)
    return h


def run(tool, monkeypatch, capsys, *argv, pid1="init"):
    monkeypatch.setattr(tool, "pid1_name", lambda: pid1)
    rc = tool.main(list(argv))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def deny(home):
    return json.loads((home / ".claude" / "settings.json").read_text())["sandbox"]["filesystem"].get("denyRead")


STATE = lambda h: h / ".local" / "state" / "sandbox-lock" / "state"   # noqa: E731
LOG = lambda h: h / ".local" / "state" / "sandbox-lock" / "log"       # noqa: E731


# --- the way back: off and on ---------------------------------------------------------------------

def test_off_takes_the_entries_out_writes_the_state_and_one_dated_line(tool, home, monkeypatch, capsys):
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 0, (out, err)
    assert deny(home) == ["~/domain-only"], "only the lock's entries leave; another entry stays"
    st = json.loads(STATE(home).read_text())
    assert st["state"] == "off" and st["writer"] == "sandbox-lock" and re.fullmatch(ISO, st["since"])
    lines = LOG(home).read_text().splitlines()
    assert len(lines) == 1 and re.match(ISO + r" off\b", lines[0]), lines
    assert stat.S_IMODE(os.stat(STATE(home).parent).st_mode) == 0o700, "the folder is made with mode 0700"
    assert stat.S_IMODE(os.stat(STATE(home)).st_mode) == 0o600
    assert json.loads((home / ".claude" / "settings.json").read_text())["keep"] == 1, "other keys stay"
    assert "removed 4" in out and str(LOG(home)) in out and str(STATE(home)) in out, out
    assert "sandbox-lock on" in out, "it names its opposite"


def test_a_repeated_off_changes_nothing_and_says_so(tool, home, monkeypatch, capsys):
    run(tool, monkeypatch, capsys, "off")
    before = (STATE(home).read_bytes(), LOG(home).read_bytes(), (home / ".claude" / "settings.json").read_bytes())
    rc, out, _ = run(tool, monkeypatch, capsys, "off")
    assert rc == 0 and "changed nothing" in out and str(LOG(home)) in out, out
    after = (STATE(home).read_bytes(), LOG(home).read_bytes(), (home / ".claude" / "settings.json").read_bytes())
    assert before == after, "a repeated off must change no file, the log included"


def test_on_puts_each_step_back_and_a_repeated_on_changes_nothing(tool, home, monkeypatch, capsys):
    run(tool, monkeypatch, capsys, "off")
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0, out
    assert deny(home) == ENTRIES + ["~/domain-only"], "the lock's entries come back first, the other after"
    assert not STATE(home).exists(), "the state file is deleted"
    lines = LOG(home).read_text().splitlines()
    assert len(lines) == 2 and re.match(ISO + r" on\b", lines[1]), lines
    assert "put back 4" in out and str(LOG(home)) in out and str(STATE(home)) in out, out
    before = (LOG(home).read_bytes(), (home / ".claude" / "settings.json").read_bytes())
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0 and "changed nothing" in out and str(LOG(home)) in out, out
    assert before == (LOG(home).read_bytes(), (home / ".claude" / "settings.json").read_bytes())


def test_on_without_any_earlier_off_changes_nothing(tool, home, monkeypatch, capsys):
    before = (home / ".claude" / "settings.json").read_bytes()
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0 and "changed nothing" in out
    assert (home / ".claude" / "settings.json").read_bytes() == before and not LOG(home).exists()


def test_status_says_in_or_out_since_a_date(tool, home, monkeypatch, capsys):
    rc, out, _ = run(tool, monkeypatch, capsys, "status")
    assert rc == 0 and out.startswith("sandbox lock: IN"), out
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1].strip() == "in"
    run(tool, monkeypatch, capsys, "off")
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert re.match(r"sandbox lock: OUT since " + ISO, out) and str(LOG(home)) in out, out
    assert re.fullmatch(r"out " + ISO, run(tool, monkeypatch, capsys, "status", "--porcelain")[1].strip())


def test_status_works_from_a_session_and_from_a_sandbox(tool, home, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert run(tool, monkeypatch, capsys, "status", pid1="bwrap")[0] == 0, "status only reads"


def test_a_missing_deployed_copy_refuses_before_changing_anything(tool, home, monkeypatch, capsys):
    (home / ".local" / "share" / "dotfiles" / "sandbox-lock.json").unlink()
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "apply" in err, err
    assert not (home / ".local" / "state").exists()


def test_a_repair_off_with_the_state_written_but_the_entries_still_live_removes_them(tool, home, monkeypatch, capsys):
    run(tool, monkeypatch, capsys, "off")
    (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"filesystem": {"denyRead": ENTRIES}}}))
    rc, out, _ = run(tool, monkeypatch, capsys, "off")
    assert rc == 0 and "removed 4" in out and "wrote" not in out, out
    assert deny(home) is None or deny(home) == []


def test_an_off_that_stops_half_way_leaves_the_live_lock_in(tool, home, monkeypatch, capsys):
    """The record moves first and the live settings last, so a failure between them leaves the live
    settings no more open than the record says; a second off finishes."""
    real = tool.stage_in_dir
    monkeypatch.setattr(tool, "stage_in_dir", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    rc, _, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "sandbox-lock off" in err, err
    assert deny(home) == ENTRIES + ["~/domain-only"], "the live entries stay while the state write fails"
    monkeypatch.setattr(tool, "stage_in_dir", real)
    rc, out, _ = run(tool, monkeypatch, capsys, "off")
    assert rc == 0 and deny(home) == ["~/domain-only"] and STATE(home).exists(), out


def test_an_on_that_stops_half_way_leaves_the_live_lock_in(tool, home, monkeypatch, capsys):
    """On puts the live entries back before it deletes the record, so a failure between them leaves
    the lock in; a second on finishes."""
    run(tool, monkeypatch, capsys, "off")
    real = os.unlink

    def unlink(name, *a, **k):
        if name == tool.STATE_NAME:
            raise OSError("read-only")
        return real(name, *a, **k)
    monkeypatch.setattr(tool.os, "unlink", unlink)
    rc, _, err = run(tool, monkeypatch, capsys, "on")
    monkeypatch.setattr(tool.os, "unlink", real)
    assert rc == 1 and "run it again" in err, err
    assert deny(home) == ENTRIES + ["~/domain-only"], "the entries are back before the state file goes"
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0 and not STATE(home).exists() and deny(home) == ENTRIES + ["~/domain-only"], out


def test_no_argument_prints_the_usage_and_exits_2(tool, home, monkeypatch, capsys):
    rc, out, err = run(tool, monkeypatch, capsys)
    assert rc == 2 and "usage:" in err, (out, err)


# --- who can run it ---------------------------------------------------------------------------------

def test_off_and_on_refuse_when_claudecode_is_set_and_change_nothing(home, tmp_path):
    env = {**os.environ, "HOME": str(home), "CLAUDECODE": "1"}
    before = (home / ".claude" / "settings.json").read_bytes()
    for verb in ("off", "on"):
        p = subprocess.run([sys.executable, str(TOOL), verb], env=env, capture_output=True, text=True)
        assert p.returncode == 2 and "session" in p.stderr, (verb, p.returncode, p.stderr)
    assert (home / ".claude" / "settings.json").read_bytes() == before
    assert not (home / ".local" / "state").exists()


def test_off_and_on_refuse_when_process_1_is_bwrap_and_change_nothing(tool, home, monkeypatch, capsys):
    before = (home / ".claude" / "settings.json").read_bytes()
    for verb in ("off", "on"):
        rc, out, err = run(tool, monkeypatch, capsys, verb, pid1="bwrap")
        assert rc == 2 and "sandbox" in err, (verb, rc, err)
    assert (home / ".claude" / "settings.json").read_bytes() == before
    assert not (home / ".local" / "state").exists()


@pytest.mark.parametrize("name", [None, ""])
def test_off_and_on_refuse_on_linux_when_process_1_cannot_be_read(tool, home, monkeypatch, capsys, name):
    monkeypatch.setattr(tool.sys, "platform", "linux")
    before = (home / ".claude" / "settings.json").read_bytes()
    for verb in ("off", "on"):
        rc, out, err = run(tool, monkeypatch, capsys, verb, pid1=name)
        assert rc == 2 and "sandbox" in err and "/proc/1/comm" in err, (verb, rc, err)
    assert (home / ".claude" / "settings.json").read_bytes() == before
    assert not (home / ".local" / "state").exists()


def test_a_missing_process_1_name_is_no_refusal_on_macos(tool, monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setattr(tool.sys, "platform", "darwin")
    monkeypatch.setattr(tool, "pid1_name", lambda: None)
    assert tool.refusal() is None


def test_the_process_1_read_is_the_proc_comm_name(tool):
    assert tool.pid1_name.__doc__ and "/proc/1" in tool.pid1_name.__doc__
    name = tool.pid1_name()
    assert name is None or isinstance(name, str)


# --- links and files that are not plain -------------------------------------------------------------

def plant(kind, path, other):
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "symlink":
        other.write_text("{}")
        os.symlink(other, path)
    elif kind == "dir":
        path.mkdir()
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "hardlink":
        other.write_text("{}")
        os.link(other, path)


@pytest.mark.parametrize("which", ["state", "log", "settings"])
@pytest.mark.parametrize("kind", ["symlink", "dir", "fifo", "hardlink"])
def test_off_refuses_a_link_or_a_file_that_is_not_plain_at_each_of_its_paths(tool, home, tmp_path, monkeypatch, capsys,
                                                                            which, kind):
    other = tmp_path / "elsewhere"
    target = {"state": STATE(home), "log": LOG(home), "settings": home / ".claude" / "settings.json"}[which]
    if which == "settings":
        target.unlink()
    plant(kind, target, other)
    snapshot = {p: p.lstat().st_mtime_ns for p in (target,)}
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and ("symlink" in err or "plain" in err or "links" in err), (rc, err)
    assert other.read_text() == "{}" if other.exists() else True, "nothing is written through the link"
    assert target.lstat().st_mtime_ns == snapshot[target]
    # nothing else changed either: the refusal comes before any step
    if which != "settings":
        assert deny(home) == ENTRIES + ["~/domain-only"]
    assert not (which != "state" and STATE(home).exists()) and not (which != "log" and LOG(home).exists())


def test_off_refuses_a_state_folder_that_is_a_symlink(tool, home, tmp_path, monkeypatch, capsys):
    real = tmp_path / "real-folder"
    real.mkdir(mode=0o700)
    (home / ".local" / "state").mkdir(parents=True)
    os.symlink(real, home / ".local" / "state" / "sandbox-lock")
    rc, _, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "symlink" in err
    assert list(real.iterdir()) == []
    assert deny(home) == ENTRIES + ["~/domain-only"]


def leave_placeholder(home, text="", mode=0o444):
    """What a killed sandboxed command can leave where the state folder belongs."""
    d = home / ".local" / "state" / "sandbox-lock"
    d.parent.mkdir(parents=True)
    d.write_text(text)
    d.chmod(mode)
    return d


def test_an_empty_file_where_the_folder_belongs_is_replaced_and_off_and_on_work(tool, home, monkeypatch, capsys):
    d = leave_placeholder(home)
    rc, out, _ = run(tool, monkeypatch, capsys, "status")
    assert rc == 0 and out.splitlines()[0] == "sandbox lock: IN", out
    assert d.is_file(), "status only reads"
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 0, (out, err)
    assert d.is_dir() and stat.S_IMODE(d.stat().st_mode) == 0o700
    assert deny(home) == ["~/domain-only"] and STATE(home).exists()
    assert run(tool, monkeypatch, capsys, "on")[0] == 0 and deny(home) == ENTRIES + ["~/domain-only"]


def test_a_file_with_content_where_the_folder_belongs_is_refused_and_kept(tool, home, monkeypatch, capsys):
    d = leave_placeholder(home, "mine\n", 0o600)
    rc, _, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "not a folder" in err, err
    assert d.read_text() == "mine\n" and deny(home) == ENTRIES + ["~/domain-only"]


def test_off_refuses_a_state_folder_others_can_write(tool, home, monkeypatch, capsys):
    d = home / ".local" / "state" / "sandbox-lock"
    d.mkdir(parents=True)
    d.chmod(0o770)
    rc, _, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "mode" in err
    assert deny(home) == ENTRIES + ["~/domain-only"]


def test_on_refuses_the_same_links(tool, home, tmp_path, monkeypatch, capsys):
    run(tool, monkeypatch, capsys, "off")
    STATE(home).unlink()
    os.symlink(tmp_path / "x", STATE(home))
    rc, _, err = run(tool, monkeypatch, capsys, "on")
    assert rc == 1 and "symlink" in err
    assert deny(home) == ["~/domain-only"], "a refused on changes nothing"


# --- the apply honors the state: the merge script ---------------------------------------------------

def render(tmp_path, template, source=None, os_name=None, data=""):
    source = chezmoi_source(REPO, __file__) if source is None else source
    text = Path(template).read_text()
    if os_name:
        text = text.replace(".chezmoi.os", '"%s"' % os_name)
    conf = tmp_path / "chezmoi.toml"
    conf.write_text("[data]\n" + data + "\n")
    p = subprocess.run(["chezmoi", "--config", str(conf), "--persistent-state", str(tmp_path / "state.boltdb"),
                        "--source", str(source), "--destination", str(tmp_path / "dest"), "execute-template"],
                       input=text, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def merge(tmp_path, home, live="", fragment=None, fragment_text=None, os_name=None, source=None, name="modify",
          warnings=None, path=None, data=""):
    script = tmp_path / (name + ".sh")
    script.write_text(render(tmp_path, MODIFY, source=source, os_name=os_name, data=data))
    frag = tmp_path / "absent-fragment"
    if fragment is not None:
        frag = tmp_path / "fragment"
        frag.write_text("#!/usr/bin/env bash\ncat <<'JSON'\n%s\nJSON\n" % json.dumps(fragment))
    if fragment_text is not None:
        frag = tmp_path / "fragment"
        frag.write_text("#!/usr/bin/env bash\n" + fragment_text)
    env = {**os.environ, "HOME": str(home), "CLAUDE_SETTINGS_FRAGMENT": str(frag),
           "CLAUDE_CONTEXT_CAP_FILE": str(tmp_path / "no-cap")}
    if path is not None:
        env["PATH"] = str(path)
    p = subprocess.run([shutil.which("bash"), str(script)], input=live, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    if warnings is not None:
        warnings.extend(p.stderr.splitlines())
    return json.loads(p.stdout) if p.stdout.strip() else {}


def deploy_tool(home):
    dst = home / ".local" / "bin" / "sandbox-lock"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TOOL, dst)
    dst.chmod(0o755)


def base_denies(out):
    return out.get("sandbox", {}).get("filesystem", {}).get("denyRead", [])


@needs_chezmoi
@needs_linux
def test_the_shared_settings_hide_the_folders_and_the_sockets_each_once(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    out = merge(tmp_path, h)
    assert len(LOCK_SOCKETS) == 30 == len(set(LOCK_SOCKETS))
    assert base_denies(out) == lock_places()


@needs_chezmoi
@needs_linux
def test_a_domains_denyread_joins_the_bases_each_entry_once_base_first(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    frag = {"declared": {"sandbox": {"filesystem": {"denyRead": ["~/live-data", "/run/dbus", "/home/.snapshots"]}}}}
    out = merge(tmp_path, h, live='{"sandbox":{"filesystem":{"denyRead":["~/hand-added"]}}}', fragment=frag)
    assert base_denies(out) == lock_places() + ["~/live-data", "/home/.snapshots"], base_denies(out)
    again = merge(tmp_path, h, live=json.dumps(out), fragment=frag, name="again")
    assert again == out, "a second apply changes nothing"
    print(json.dumps(out["sandbox"]["filesystem"]["denyRead"]))


# Two files and a folder that a domain hides from every session (made-up names).
SEALED = ["~/.config/sealed/one.cred", "~/.config/sealed/two.cred"]
KEPT = SEALED + ["/srv/snapshots"]
SEALED_RULES = ["%s(%s)" % (verb, p) for p in SEALED for verb in ("Read", "Edit")]


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("text", ["exit 1\n", "echo not json\n", "echo '[]'\n", "echo '{\"declared\":{}}'\n",
                                  "echo '{\"declared\":{\"sandbox\":{\"filesystem\":{\"allowWrite\":[\"~/d\"]}}}}'\n"])
def test_a_fragment_that_fails_or_lists_no_denyread_keeps_every_live_read_deny(tmp_path, text):
    h = tmp_path / "home"
    h.mkdir()
    lock = lock_places()
    declared = {"declared": {"sandbox": {"filesystem": {"denyRead": KEPT}}, "permissions": {"deny": SEALED_RULES}}}
    good = merge(tmp_path, h, fragment=declared, name="good")
    assert base_denies(good) == lock + KEPT and set(SEALED_RULES) <= set(good["permissions"]["deny"])
    out = merge(tmp_path, h, live=json.dumps(good), fragment_text=text, name="failed")
    assert base_denies(out) == lock + KEPT, base_denies(out)
    assert out["permissions"]["deny"] == good["permissions"]["deny"]
    # the first apply that brings the lock, with a live file that has none of its entries
    first = merge(tmp_path, h, live=json.dumps({"sandbox": {"filesystem": {"denyRead": KEPT}}}),
                  fragment_text=text, name="first")
    assert base_denies(first) == lock + KEPT, base_denies(first)


@needs_chezmoi
@needs_linux
def test_a_failing_fragment_with_the_lock_out_keeps_the_live_read_denies_and_not_the_locks(tmp_path):
    h = tmp_path / "home"
    d = h / ".local" / "state" / "sandbox-lock"
    d.mkdir(parents=True, mode=0o700)
    (d / "state").write_text(json.dumps({"format": 1, "writer": "sandbox-lock", "state": "off",
                                         "since": "2026-12-19T20:00:00+00:00"}) + "\n")
    (d / "state").chmod(0o600)
    deploy_tool(h)
    live = {"sandbox": {"filesystem": {"denyRead": ["/run/user/%d" % os.getuid(), "/run/dbus"] + KEPT}}}
    assert base_denies(merge(tmp_path, h, live=json.dumps(live), fragment_text="exit 1\n")) == KEPT


@needs_chezmoi
@needs_linux
def test_permissions_deny_holds_an_edit_rule_for_both_paths_base_first(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    # The base block's permissions.deny, in its order: the transcript rule, the cache folders' eight
    # (test-cache-denies.py), the lock's three, what starts outside the sandbox and the apply ledger's
    # folder (test-cache-denies.py too). No Write(path) rule: Claude Code matches none, and Edit(path) covers the Write tool.
    cache = ["Edit(~/.cache/%s%s)" % (d, end) for d in ("yay", "mise/python/pyenv", "pre-commit", "chezmoi")
             for end in ("", "/**")]
    base = ["Edit(~/.claude/projects/**/*.jsonl)"] + cache + ["Edit(%s)" % p for p in (
        "~/.claude/settings.json", "~/.local/state/sandbox-lock", "~/.local/state/sandbox-lock/**",
        "~/.zshenv", "~/.zshrc", "~/.dotlocal/zshenv", "~/.dotlocal/zshrc", "~/.dotlocal/claude/**",
        "~/.dotlocal/hooks/**", "~/.claude/shell-snapshots/**", "~/.claude/session-env/**",
        "~/.claude/rm-guard/**", "~/.claude/hooks/**", "~/.claude/statusline-command.sh",
        "~/.claude/plugins/**", "~/.config/chezmoi/**", "~/.local/bin/**", "~/.local/share/mise/**",
        "~/.config/mise/**", "~/.oh-my-zsh/**", "~/.local/state/oh-my-zsh/**",
        "~/.local/state/dotfiles", "~/.local/state/dotfiles/**",
        "~/.config/systemd/user/**", "~/Library/LaunchAgents/**", "~/.local/libexec/**",
        "~/.local/share/claude/versions/**", "~/.local/share/git-secret-scan/**", "~/.local/share/uv-tools/**",
        "~/.local/share/pipx/**", "~/.claude.json", "~/.claude/.config.json", "~/.gitconfig",
        "~/.dotlocal/gitconfig", "~/.zprofile", "~/.dotlocal/zprofile", "~/.ssh/config",
        "~/.dotlocal/ssh/config", "~/.config/autostart/**", "~/.config/environment.d/**", "~/.config/sway/**",
        "~/.config/i3/**", "~/.local/share/fnm/**", "~/Library/Application Support/fnm/**", "~/.fnm/**",
        "~/.config/git/**", "~/.homebrew/**", "~/.dotlocal/Brewfile.role")]
    out = merge(tmp_path, h)
    assert out["permissions"]["deny"] == base, out["permissions"]
    # where no domain declares a deny list, the live file's rules follow the base's, each once
    out = merge(tmp_path, h, live='{"permissions":{"deny":["Bash(live:*)","Edit(~/.claude/settings.json)"]}}', name="d1")
    assert out["permissions"]["deny"] == base + ["Bash(live:*)"], out["permissions"]
    # a domain's own deny list follows the base's and replaces the live one, as every declared array
    # does; a rule both declare is kept once, in the base's place
    out = merge(tmp_path, h, live='{"permissions":{"deny":["Bash(live:*)"]}}',
                fragment={"declared": {"permissions": {"deny": ["Bash(rm:*)", "Edit(~/.claude/settings.json)"]}}}, name="d2")
    assert out["permissions"]["deny"] == base + ["Bash(rm:*)"], out["permissions"]
    assert merge(tmp_path, h, live=json.dumps(out), fragment={"declared": {"permissions": {"deny": ["Bash(rm:*)"]}}},
                 name="d3") == out


@needs_chezmoi
def test_the_deny_rules_render_on_macos_too_but_no_entry_does(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    out = merge(tmp_path, h, os_name="darwin")
    assert "Edit(~/.claude/settings.json)" in out["permissions"]["deny"]
    assert base_denies(out) == [], "on macOS the settings hide none of the lock's places"
    out = merge(tmp_path, h, live='{"sandbox":{"filesystem":{"denyRead":["~/x"]}}}', os_name="darwin", name="d2")
    assert base_denies(out) == ["~/x"], "and a live entry there is left as it was"


@needs_chezmoi
def test_the_darwin_fragment_is_empty_and_the_deployed_copy_lists_nothing_there(tmp_path):
    assert render(tmp_path, REPO / source_path(".chezmoitemplates") / "sandbox-lock.darwin", os_name="darwin").strip() == ""
    assert json.loads(render(tmp_path, JSON_TMPL, os_name="darwin"))["entries"] == []


@needs_chezmoi
@needs_linux
def test_the_deployed_copy_lists_the_fragments_entries(tmp_path):
    assert json.loads(render(tmp_path, JSON_TMPL))["entries"] == lock_places()


@needs_chezmoi
@needs_linux
def test_the_entries_are_data_a_new_line_needs_no_code(tmp_path):
    src = chezmoi_source(REPO, __file__)
    work = tmp_path / "src"
    shutil.copytree(src, work, symlinks=True)
    with open(work / source_path(".chezmoitemplates") / "sandbox-lock.linux", "a") as f:
        f.write("/run/added-by-a-later-part\n")
    h = tmp_path / "home"
    h.mkdir()
    out = merge(tmp_path, h, source=work)
    assert base_denies(out) == lock_places() + ["/run/added-by-a-later-part"]
    assert "/run/added-by-a-later-part" in json.loads(render(tmp_path, JSON_TMPL, source=work))["entries"]
    for code in (TOOL, MODIFY, JSON_TMPL, AFTER_TMPL):
        text = code.read_text()
        for place in ("X11-unix", "ssh-unix-local", "/run/dbus", "/run/user", "/run/polkit", "/run/cups"):
            assert place not in text, "%s names %s: the entries are data" % (code.name, place)


def test_no_source_of_the_lock_holds_the_literal_user_id():
    for f in (LINUX_FRAGMENT, DARWIN_FRAGMENT, TOOL, JSON_TMPL, AFTER_TMPL):
        assert not re.search(r"\b1000\b", f.read_text()), f.name


def state_cases():
    """(label, planter) for each state the apply must read as 'the lock is in'."""
    def raw(text, mode=0o600):
        def f(h, tmp):
            d = h / ".local" / "state" / "sandbox-lock"
            d.mkdir(parents=True, exist_ok=True)
            d.chmod(0o700)
            p = d / "state"
            p.write_text(text)
            p.chmod(mode)
        return f
    good = json.dumps({"format": 1, "writer": "sandbox-lock", "state": "off", "since": "2026-12-19T20:00:00+00:00"}) + "\n"

    def variant(**kw):
        d = json.loads(good)
        d.update(kw)
        return json.dumps(d) + "\n"

    def symlinked_file(h, tmp):
        raw(good)(h, tmp)
        p = STATE(h)
        (tmp / "real-state").write_text(p.read_text())
        p.unlink()
        os.symlink(tmp / "real-state", p)

    def symlinked_dir(h, tmp):
        real = tmp / "real-dir"
        real.mkdir(mode=0o700)
        (real / "state").write_text(good)
        (h / ".local" / "state").mkdir(parents=True)
        os.symlink(real, h / ".local" / "state" / "sandbox-lock")

    def state_is_dir(h, tmp):
        (h / ".local" / "state" / "sandbox-lock" / "state").mkdir(parents=True)
        (h / ".local" / "state" / "sandbox-lock").chmod(0o700)

    def state_is_fifo(h, tmp):
        raw(good)(h, tmp)
        STATE(h).unlink()
        os.mkfifo(STATE(h))

    def hardlinked(h, tmp):
        raw(good)(h, tmp)
        os.link(STATE(h), tmp / "second-name")

    def folder_open(h, tmp):
        raw(good)(h, tmp)
        STATE(h).parent.chmod(0o770)

    def nothing(h, tmp):
        pass

    return [("missing", nothing), ("empty", raw("")), ("blank", raw("\n")),
            ("unreadable", raw(good, mode=0o000)), ("not json", raw("off\n")),
            ("truncated", raw(good[:40])), ("an array", raw("[]\n")),
            ("wrong writer", raw(variant(writer="someone"))), ("state on", raw(variant(state="on"))),
            ("state is something else", raw(variant(state="OFF"))),
            ("bad date", raw(variant(since="yesterday"))), ("date missing", raw(good.replace('"since"', '"when"'))),
            ("extra key", raw(variant(extra=1))), ("wrong format", raw(variant(format=2))),
            ("group writable", raw(good, mode=0o660)), ("a symlinked file", symlinked_file),
            ("a symlinked folder", symlinked_dir), ("a directory", state_is_dir), ("a fifo", state_is_fifo),
            ("a hard link", hardlinked), ("a folder others can write", folder_open)]


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("label", [c[0] for c in state_cases()])
def test_every_state_but_a_whole_one_the_tool_wrote_means_the_lock_is_in(tmp_path, label):
    plant_case = dict(state_cases())[label]
    h = tmp_path / "home"
    h.mkdir()
    deploy_tool(h)
    plant_case(h, tmp_path)
    out = merge(tmp_path, h)
    assert base_denies(out) == lock_places(), "%s: the lock must be in, got %s" % (label, base_denies(out))


@needs_chezmoi
@needs_linux
def test_a_state_file_the_tool_wrote_leaves_the_entries_out_and_a_later_apply_keeps_them_out(tmp_path, monkeypatch, capsys):
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    (h / ".local" / "share" / "dotfiles").mkdir(parents=True)
    entries = lock_places()
    (h / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(json.dumps({"entries": entries}))
    live = {"sandbox": {"filesystem": {"denyRead": entries + ["~/domain-only"]}}}
    (h / ".claude" / "settings.json").write_text(json.dumps(live))
    deploy_tool(h)
    tool = load_tool()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CLAUDECODE", raising=False)
    assert run(tool, monkeypatch, capsys, "off")[0] == 0
    live_now = (h / ".claude" / "settings.json").read_text()
    out = merge(tmp_path, h, live=live_now, fragment={"declared": {"sandbox": {"filesystem": {"denyRead": ["~/domain-only"]}}}})
    assert base_denies(out) == ["~/domain-only"], "an apply after the command does not bring the lock back"
    out2 = merge(tmp_path, h, live=json.dumps(out), name="again")
    assert base_denies(out2) == ["~/domain-only"], "and an entry that is not the lock's is left alone"
    # with no domain entry and the lock out, the apply still removes the entries a live file holds
    out3 = merge(tmp_path, h, live=json.dumps(live), name="third")
    assert base_denies(out3) == ["~/domain-only"] or base_denies(out3) == [], base_denies(out3)
    assert not set(entries) & set(base_denies(out3))
    assert run(tool, monkeypatch, capsys, "on")[0] == 0
    back = merge(tmp_path, h, live=(h / ".claude" / "settings.json").read_text(), name="fourth")
    assert base_denies(back)[:len(entries)] == entries, "only the opposite brings the lock back"


# --- the whole list: off, on, status, and a machine that holds the old four --------------------------------

@needs_chezmoi
@needs_linux
def test_off_on_and_status_handle_the_whole_list_and_a_machine_that_holds_only_the_folders(tmp_path, tool,
                                                                                         monkeypatch, capsys):
    """The new list arrives where the settings hold the four folders alone: `partial 4/34`, which `on`
    completes; then `off` takes all 34 out, and `on` puts them back in order. The domain's entry stays."""
    h = applied_home(tmp_path, {})
    listed = json.loads(render(tmp_path, JSON_TMPL))["entries"]
    assert listed == lock_places()
    (h / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(json.dumps({"entries": listed}))
    set_live(h, listed[:4] + ["~/domain-only"])
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CLAUDECODE", raising=False)

    def porcelain():
        return run(tool, monkeypatch, capsys, "status", "--porcelain")[1].strip()

    assert porcelain() == "partial 4/34"
    assert "4 of 34 places" in run(tool, monkeypatch, capsys, "status")[1]
    said = announce(tmp_path, h)
    assert "NOT CONFIRMED" in said and "partial 4/34" in said and "sandbox lock: IN" not in said, said
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0 and "put back 30" in out and deny(h) == listed + ["~/domain-only"], out
    assert porcelain() == "in"
    rc, out, _ = run(tool, monkeypatch, capsys, "off")
    assert rc == 0 and "removed 34" in out and deny(h) == ["~/domain-only"], out
    assert porcelain().startswith("out ")
    rc, out, _ = run(tool, monkeypatch, capsys, "on")
    assert rc == 0 and "put back 34" in out and deny(h) == listed + ["~/domain-only"], out
    assert porcelain() == "in"


@needs_chezmoi
@needs_linux
def test_an_apply_over_settings_that_hold_only_the_folders_completes_the_lock(tmp_path):
    h = applied_home(tmp_path, {})
    listed = json.loads(render(tmp_path, JSON_TMPL))["entries"]
    (h / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(json.dumps({"entries": listed}))
    old = {"sandbox": {"enabled": True, "filesystem": {"denyRead": listed[:4] + ["~/domain-only"]}}}
    (h / ".claude" / "settings.json").write_text(json.dumps(merge(tmp_path, h, live=json.dumps(old))))
    assert deny(h) == listed + ["~/domain-only"]
    said = announce(tmp_path, h)
    assert "sandbox lock: IN" in said and "/run/seatd.sock" in said, said
    assert "does not exist when a command starts is not hidden" in said, said


@pytest.mark.parametrize("allowed", ["/run/systemd/io.systemd.Login", "/run/systemd/io.systemd.Shutdown"])
def test_status_counts_a_reopened_socket_or_its_link_as_cancelling(tool, home, tmp_path, monkeypatch, capsys,
                                                                  allowed):
    """Both names reach one socket, so the tool names both, on a tree of its own in place of /run."""
    base = tmp_path / "run" / "systemd"
    base.mkdir(parents=True)
    login, shutdown = base / "io.systemd.Login", base / "io.systemd.Shutdown"
    login.write_text("")
    os.symlink(login, shutdown)
    entries = [str(login), str(shutdown)]
    (home / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(json.dumps({"entries": entries}))
    (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True, "filesystem": {
        "denyRead": entries, "allowRead": [str(tmp_path) + allowed]}}}))
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert answer.startswith("cancelled ") and answer.count("re-opens") == 2, answer


# --- no grant covers the lock's own paths -------------------------------------------------------------

def covers(grant, target):
    g = grant.rstrip("/")
    return g in ("~", "") or target == g or target.startswith(g + "/")


def test_no_write_grant_covers_the_state_folder_or_the_settings_file():
    import tomllib
    rows = tomllib.loads(GRANTS.read_text())["sandboxGrants"]
    for r in rows:
        if r["kind"] != "write":
            continue
        for target in ("~/.local/state/sandbox-lock", "~/.local/state/sandbox-lock/state", "~/.local/state/sandbox-lock/log",
                       "~/.claude/settings.json"):
            assert not (r["inSession"] and covers(r["value"], target)), "%s grants %s" % (r["tool"], target)
    row = [r for r in rows if r["tool"] == "sandbox-lock"]
    assert row and all(not r["inSession"] for r in row), "the tool has a row and it grants no session"
    assert all(r.get("keptOut") is True for r in row), "and a write entry elsewhere that reaches it is reported"


@needs_chezmoi
@needs_linux
def test_the_rendered_settings_grant_no_write_to_those_paths(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    out = merge(tmp_path, h)
    for g in out["sandbox"]["filesystem"]["allowWrite"]:
        for target in ("~/.local/state/sandbox-lock", "~/.claude/settings.json"):
            assert not covers(g, target), "%s grants %s" % (g, target)


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("left", [False, True])
def test_the_apply_makes_the_state_folder_closed_to_others_and_the_tool_accepts_it(tmp_path, tool, home, monkeypatch,
                                                                                  capsys, left):
    if left:
        leave_placeholder(home)
    script = tmp_path / "dirs.sh"
    script.write_text(render(tmp_path, DIRS_TMPL))
    p = subprocess.run(["sh", "-c", 'umask 002; exec sh "$1"', "_", str(script)],
                       env={**os.environ, "HOME": str(home)}, capture_output=True, text=True)
    assert p.returncode == 0 and not p.stderr, p.stderr
    assert stat.S_IMODE(STATE(home).parent.stat().st_mode) == 0o700
    assert run(tool, monkeypatch, capsys, "off")[0] == 0


# --- the apply's message ---------------------------------------------------------------------------------

@needs_chezmoi
@needs_linux
def test_the_after_script_says_the_lock_is_in_and_gives_the_command(tmp_path):
    text = render(tmp_path, AFTER_TMPL)
    script = tmp_path / "after.sh"
    script.write_text(text)
    h = applied_home(tmp_path, {})
    (h / ".claude" / "settings.json").write_text(json.dumps(merge(tmp_path, h, live=TURNED_ON)))
    p = subprocess.run(["sh", str(script)], env={**os.environ, "HOME": str(h)}, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "sandbox lock: IN" in p.stdout and "sandbox-lock off" in p.stdout and "terminal" in p.stdout, p.stdout
    assert "/tmp/.X11-unix" in p.stdout, "it names the places, taken from the fragment"
    # the lock left out: it says so and gives the opposite
    d = h / ".local" / "state" / "sandbox-lock"
    d.mkdir(parents=True, mode=0o700)
    (d / "state").write_text(json.dumps({"format": 1, "writer": "sandbox-lock", "state": "off",
                                         "since": "2026-12-19T20:00:00+00:00"}) + "\n")
    p = subprocess.run(["sh", str(script)], env={**os.environ, "HOME": str(h)}, capture_output=True, text=True)
    assert "OUT" in p.stdout and "sandbox-lock on" in p.stdout, p.stdout


@needs_chezmoi
@needs_linux
def test_the_after_script_is_keyed_on_the_fragment_and_empty_on_macos(tmp_path):
    first = render(tmp_path, AFTER_TMPL)
    work = tmp_path / "src"
    shutil.copytree(chezmoi_source(REPO, __file__), work, symlinks=True)
    with open(work / source_path(".chezmoitemplates") / "sandbox-lock.linux", "a") as f:
        f.write("/run/added\n")
    assert render(tmp_path, AFTER_TMPL, source=work) != first, "a changed fragment re-runs the script"
    assert render(tmp_path, AFTER_TMPL, os_name="darwin").strip() == ""


# --- the tmux socket moves --------------------------------------------------------------------------------

@needs_chezmoi
@needs_linux
def test_tmux_tmpdir_is_the_runtime_directory_in_the_shell_and_the_session_environment(tmp_path):
    zshenv = render(tmp_path, REPO / source_path("dot_zshenv.tmpl"))
    assert 'export TMUX_TMPDIR="${XDG_RUNTIME_DIR}"' in zshenv, "zshenv"
    conf = render(tmp_path, REPO / source_path("dot_config") / "environment.d" / "session-env.conf.tmpl")
    assert "TMUX_TMPDIR=${XDG_RUNTIME_DIR}" in conf.splitlines(), "environment.d"


# --- the skill names the log tool ---------------------------------------------------------------------

def test_fault_isolation_names_the_log_tool_not_systemctl_at_its_host_rung():
    text = (REPO / source_path("dot_claude") / "skills" / "fault-isolation" / "SKILL.md").read_text()
    row = next(l for l in text.splitlines() if l.startswith("| 2 | **Host**"))
    assert "machine-log" in row and "systemctl" not in row, row
    assert "a session without `machine-log` asks a seat that holds it, through the coordinator" in row, row


def test_every_hint_that_named_systemctl_user_names_machine_log_now():
    bin_ = REPO / source_path("private_dot_local") / "bin"
    for name in ("fleet-canonicals", "fleet-canonicals-queue", "ntfy-inbox"):
        text = (bin_ / ("executable_" + name)).read_text()
        for line in text.splitlines():
            if "systemctl --user" in line:
                assert line.lstrip().startswith(("#", '"""')) or "machine-log" in line, (name, line)
        assert "machine-log state" in text, name


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))


# --- a domain's deny value that cannot be meant keeps the live denies ---------------------------------------

LIVE_DENIES = {"sandbox": {"filesystem": {"denyRead": ["/srv/live-read"], "denyWrite": ["/srv/live-write"]}},
               "permissions": {"deny": ["Bash(live:*)"]}}
NOT_TEXTS = [None, "/srv/text", 3, False, {}, {"a": "/srv/x"}, [1, None], [""], ["/srv/ok", 2], [["/srv/x"]]]
KEYS = {"sandbox.filesystem.denyRead": lambda v: {"sandbox": {"filesystem": {"denyRead": v}}},
        "sandbox.filesystem.denyWrite": lambda v: {"sandbox": {"filesystem": {"denyWrite": v}}},
        "permissions.deny": lambda v: {"permissions": {"deny": v}}}


def denies(out):
    fs = out.get("sandbox", {}).get("filesystem", {})
    return fs.get("denyRead"), fs.get("denyWrite"), out.get("permissions", {}).get("deny")


def assert_live_denies_kept(tmp_path, declared, key):
    h = tmp_path / "home"
    h.mkdir(exist_ok=True)
    plain = merge(tmp_path, h, live=json.dumps(LIVE_DENIES), name="plain")
    warnings = []
    out = merge(tmp_path, h, live=json.dumps(LIVE_DENIES), fragment={"declared": dict(declared, editorMode="emacs")},
                warnings=warnings)
    assert denies(out) == denies(plain), (declared, denies(out))
    assert out["editorMode"] == "emacs", "the rest of the fragment still applies"
    named = [w for w in warnings if "settings fragment" in w]
    assert len(named) == 1 and re.search(r"declares %s(?![.\w])" % re.escape(key), named[0]), (declared, warnings)


@needs_chezmoi
@pytest.mark.parametrize("key", sorted(KEYS))
@pytest.mark.parametrize("value", NOT_TEXTS, ids=repr)
def test_a_deny_value_that_is_not_a_list_of_text_keeps_the_live_denies_and_is_named(tmp_path, key, value):
    assert_live_denies_kept(tmp_path, KEYS[key](value), key)


@needs_chezmoi
@pytest.mark.parametrize("key,declared", [("sandbox", {"sandbox": None}),
                                          ("sandbox.filesystem", {"sandbox": {"filesystem": None}})])
def test_a_null_sandbox_or_filesystem_keeps_the_live_denies_and_is_named(tmp_path, key, declared):
    assert_live_denies_kept(tmp_path, declared, key)


# Live settings with a value under each block a fragment can get wrong, none of them one the base declares.
LIVE_BLOCKS = {"permissions": {"allow": ["Bash(live:*)"], "deny": ["Bash(rm:*)"], "defaultMode": "plan"},
               "sandbox": {"enabled": True, "excludedCommands": ["live *"],
                           "filesystem": {"allowWrite": ["~/live-write"], "denyRead": ["/srv/live-read"],
                                          "denyWrite": ["/srv/live-deny"], "allowRead": ["/srv/live-open"]},
                           "network": {"allowedDomains": ["live.example"], "allowLocalBinding": True}}}


def lost(live, out, at=""):
    """The dotted names under which OUT no longer holds a value of LIVE."""
    if isinstance(live, dict):
        out = out if isinstance(out, dict) else {}
        return [n for k, v in live.items() for n in lost(v, out.get(k), (at + "." + k).lstrip("."))]
    if isinstance(live, list):
        return [] if isinstance(out, list) and all(x in out for x in live) else [at]
    return [] if out == live else [at]


@needs_chezmoi
@pytest.mark.parametrize("value", [None, "x"], ids=repr)
@pytest.mark.parametrize("key", ["permissions", "sandbox", "sandbox.filesystem", "sandbox.network"])
def test_a_block_that_is_not_an_object_loses_no_live_value_and_is_named(tmp_path, key, value):
    h = tmp_path / "home"
    h.mkdir()
    declared, mine = value, LIVE_BLOCKS
    for part in reversed(key.split(".")):
        declared = {part: declared}
    plain = merge(tmp_path, h, live=json.dumps(LIVE_BLOCKS), fragment={"declared": {"editorMode": "emacs"}},
                  name="plain")
    warnings = []
    out = merge(tmp_path, h, live=json.dumps(LIVE_BLOCKS), fragment={"declared": dict(declared, editorMode="emacs")},
                warnings=warnings)
    theirs = out
    for part in key.split("."):
        mine, theirs = mine[part], theirs[part]
    assert lost(mine, theirs) == [], (declared, theirs)
    assert lost(plain, out) == [], "nothing is worse off than with the key left out: %r" % out
    assert out["editorMode"] == "emacs", "the rest of the fragment still applies"
    named = [w for w in warnings if "settings fragment" in w]
    assert len(named) == 1 and re.search(r"declares %s(?![.\w])" % re.escape(key), named[0]), (declared, warnings)


@needs_chezmoi
def test_a_bad_block_leaves_the_fragments_other_grants_and_blocks_applying(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    fragment = {"declared": {"permissions": "x", "sandbox": {"excludedCommands": ["domain *"], "network": None,
                             "filesystem": {"allowWrite": ["~/domain"]}}}}
    out = merge(tmp_path, h, live=json.dumps(LIVE_BLOCKS), fragment=fragment)
    write = out["sandbox"]["filesystem"]["allowWrite"]
    assert "~/domain" in write and "~/live-write" not in write, write
    assert "domain *" in out["sandbox"]["excludedCommands"], out["sandbox"]
    assert "live *" not in out["sandbox"]["excludedCommands"], out["sandbox"]
    assert "live.example" in out["sandbox"]["network"]["allowedDomains"], out["sandbox"]


@needs_chezmoi
@pytest.mark.parametrize("text", ["exit 1\n", "echo not json\n", "echo '{\"declared\": {'\n", "echo '[]'\n", ":\n"])
def test_a_fragment_that_is_not_read_keeps_every_live_grant_and_is_named(tmp_path, text):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    plain = merge(tmp_path, h, name="plain")
    out = merge(tmp_path, h, live=json.dumps(LIVE_BLOCKS), fragment_text=text, warnings=warnings)
    assert lost(LIVE_BLOCKS, out) == [], out
    assert lost({"sandbox": plain["sandbox"]}, out) == [], "the base's grants still arrive: %r" % out
    named = [w for w in warnings if "settings fragment" in w]
    assert len(named) == 1 and str(tmp_path / "fragment") in named[0], warnings


@needs_chezmoi
@pytest.mark.parametrize("text", ["echo '[]'; echo '{}'\n", "echo '{}'; echo '{}'\n"], ids=["a-list-first", "two-objects"])
def test_a_fragment_that_prints_two_values_keeps_the_live_grants_and_is_named(tmp_path, text):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    out = merge(tmp_path, h, live=json.dumps(LIVE_BLOCKS), fragment_text=text, warnings=warnings)
    assert lost(LIVE_BLOCKS, out) == [], out
    named = [w for w in warnings if "settings fragment" in w]
    assert len(named) == 1 and str(tmp_path / "fragment") in named[0], warnings


# --- the live hooks while the fragment is not read --------------------------------------------------------------------

UNREAD_FRAGMENTS = ["exit 1\n", "echo not json\n", "echo '{\"declared\": {'\n", "echo '[]'\n", ":\n"]


def cmd(command):
    return {"type": "command", "command": command}


def entry(matcher, *commands):
    return dict({"hooks": [cmd(c) for c in commands]}, **({} if matcher is None else {"matcher": matcher}))


def commands(out, event):
    return [(e.get("matcher"), h["command"]) for e in out["hooks"].get(event, []) for h in e.get("hooks", [])]


def unread(tmp_path, hooks, text="exit 1\n", name="unread", data=""):
    """The merge over live HOOKS with a fragment that is not read: what it wrote, and its stderr lines."""
    h = tmp_path / "home"
    h.mkdir(exist_ok=True)
    warnings = []
    out = merge(tmp_path, h, live=json.dumps({"hooks": hooks}), fragment_text=text, name=name, warnings=warnings,
                data=data)
    return out, warnings


def base_hook(tmp_path, tail):
    return "%s/.local/bin/%s" % (tmp_path / "home", tail)


def removed(warnings):
    return [w for w in warnings if "live hook" in w and "removed" in w]


@needs_chezmoi
@pytest.mark.parametrize("text", UNREAD_FRAGMENTS)
def test_a_fragment_that_is_not_read_keeps_the_live_hooks_of_every_event_once(tmp_path, text):
    plain, _ = unread(tmp_path, {}, text, "plain")
    live = json.loads(json.dumps(plain["hooks"]))
    for event in ("PreToolUse", "SubagentStart", "Stop"):
        live.setdefault(event, []).append(entry("Bash", "/layer/guard-%s" % event))
    out, warnings = unread(tmp_path, live, text)
    assert {e: sorted(commands(out, e), key=repr) for e in out["hooks"]} \
        == {e: sorted(commands({"hooks": live}, e), key=repr) for e in live}, out["hooks"]
    named = [w for w in warnings if "settings fragment" in w]
    assert len(named) == 1 and str(tmp_path / "fragment") in named[0] and "hooks" in named[0], warnings
    assert not removed(warnings), warnings
    again, _ = unread(tmp_path, out["hooks"], text, "again")
    assert again["hooks"] == out["hooks"], "a second apply changes nothing"


@needs_chezmoi
@pytest.mark.parametrize("matcher,tail", [("Bash|Task", "claude-worktree-hook bash"),
                                          ("Bash", "claude-worktree-hook --old-argument")],
                         ids=["matcher", "argument"])
def test_a_changed_base_hook_stands_only_in_its_new_form(tmp_path, matcher, tail):
    plain, _ = unread(tmp_path, {}, name="plain")
    out, warnings = unread(tmp_path, {"PreToolUse": [entry(matcher, base_hook(tmp_path, tail))]})
    assert out["hooks"] == plain["hooks"], out["hooks"]
    said = removed(warnings)
    assert len(said) == 1 and "PreToolUse" in said[0] and "claude-worktree-hook" in said[0], warnings
    assert "--old-argument" not in said[0] and "bash" not in said[0].lower(), said


@needs_chezmoi
def test_a_guard_in_the_same_entry_as_an_old_base_hook_stays(tmp_path):
    old = entry("Bash|Task", base_hook(tmp_path, "claude-worktree-hook bash"), "/layer/guard")
    out, _ = unread(tmp_path, {"PreToolUse": [old]})
    mine = [c for c in commands(out, "PreToolUse") if c[1].endswith(("/layer/guard", "claude-worktree-hook bash"))]
    assert sorted(mine) == [("Bash", base_hook(tmp_path, "claude-worktree-hook bash")), ("Bash|Task", "/layer/guard")], mine


@needs_chezmoi
def test_a_base_program_where_the_base_does_not_declare_it_stays(tmp_path):
    live = {"Stop": [entry(None, base_hook(tmp_path, "claude-worktree-hook stop"))],
            "SubagentStart": [entry(None, base_hook(tmp_path, "claude-message-stamp-hook"))]}
    out, warnings = unread(tmp_path, live)
    assert commands(out, "Stop") == commands({"hooks": live}, "Stop"), out["hooks"]
    assert commands({"hooks": live}, "SubagentStart")[0] in commands(out, "SubagentStart"), out["hooks"]
    assert not removed(warnings), warnings


@needs_chezmoi
def test_the_program_of_a_live_command_is_the_first_word_that_is_no_assignment(tmp_path):
    old = "TOKEN=hush A_2=b /elsewhere/claude-worktree-hook --secret-argument"
    other = "TOOL=/x/claude-worktree-hook /layer/guard"
    out, warnings = unread(tmp_path, {"PreToolUse": [entry("Bash", old, other)]})
    mine = [c for _, c in commands(out, "PreToolUse")]
    assert old not in mine and other in mine, mine
    said = removed(warnings)
    assert len(said) == 1 and not any(w in said[0] for w in ("TOKEN", "hush", "secret", "elsewhere")), warnings


@needs_chezmoi
@pytest.mark.parametrize("hooks", [
    "x", None, ["x"], {"PreToolUse": "x"}, {"PreToolUse": {"a": 1}, "Stop": "x"},
    {"PreToolUse": ["x", 1, None, {"matcher": "Bash"}, {"hooks": "x"}, {"hooks": [1, "x", {"command": 5}]}]},
], ids=repr)
def test_live_hooks_of_a_wrong_shape_do_not_stop_the_merge(tmp_path, hooks):
    plain, _ = unread(tmp_path, {}, name="plain")
    out, _ = unread(tmp_path, hooks)
    for event, entries in plain["hooks"].items():
        assert all(e in out["hooks"][event] for e in entries), out["hooks"]


@needs_chezmoi
@pytest.mark.parametrize("event", ["SessionStart", "PreToolUse"])
def test_a_retired_hook_still_goes_and_its_neighbor_stays(tmp_path, event):
    live = {event: [entry("Bash", base_hook(tmp_path, "claude-mise-path-hook --shims /s"), "/layer/guard")]}
    out, _ = unread(tmp_path, live)
    mine = [c for _, c in commands(out, event)]
    assert "/layer/guard" in mine and not any("mise" in c for c in mine), mine


@needs_chezmoi
def test_a_fragment_that_works_still_removes_a_hook_it_no_longer_declares(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    fragment = {"declared": {"hooks": {"PreToolUse": [entry("Bash", "/layer/kept")]}}}
    live = {"hooks": {"PreToolUse": [entry("Bash", "/layer/kept"), entry("Bash", "/layer/dropped")]}}
    warnings = []
    out = merge(tmp_path, h, live=json.dumps(live), fragment=fragment, warnings=warnings)
    mine = [c for _, c in commands(out, "PreToolUse")]
    assert "/layer/kept" in mine and "/layer/dropped" not in mine, mine
    assert not removed(warnings), warnings


@needs_chezmoi
def test_the_bases_denies_arrive_while_a_fragment_is_not_read(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    plain = merge(tmp_path, h, name="plain")["permissions"]["deny"]
    assert plain, "the base declares denies"
    out = merge(tmp_path, h, live='{"permissions":{"deny":["Bash(live:*)"]}}', fragment_text="exit 1\n")
    assert out["permissions"]["deny"] == plain + ["Bash(live:*)"], out["permissions"]


@needs_chezmoi
def test_a_live_hook_with_no_command_stays_while_a_fragment_is_not_read(tmp_path):
    prompt = {"type": "prompt", "prompt": "is this allowed?"}
    out, warnings = unread(tmp_path, {"PreToolUse": [{"matcher": "Write", "hooks": [prompt]}]})
    assert {"matcher": "Write", "hooks": [prompt]} in out["hooks"]["PreToolUse"], out["hooks"]
    assert not removed(warnings), warnings


@needs_chezmoi
def test_with_mise_active_the_bases_session_hook_stands_once_and_a_guard_stays(tmp_path):
    on = "miseActive = true"
    plain, _ = unread(tmp_path, {}, name="plain", data=on)
    new = commands(plain, "SessionStart")
    assert len(new) == 1 and "claude-mise-path-hook" in new[0][1], plain["hooks"]
    old = entry(None, base_hook(tmp_path, "claude-mise-path-hook --shims /old"), "/layer/guard")
    out, warnings = unread(tmp_path, {"SessionStart": [old]}, data=on)
    assert commands(out, "SessionStart") == new + [(None, "/layer/guard")], out["hooks"]
    said = removed(warnings)
    assert len(said) == 1 and "SessionStart" in said[0] and "claude-mise-path-hook" in said[0], warnings


@needs_chezmoi
@pytest.mark.parametrize("key", sorted(KEYS))
def test_an_empty_deny_list_still_counts_as_meant(tmp_path, key):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    out = merge(tmp_path, h, live=json.dumps(LIVE_DENIES), fragment={"declared": KEYS[key]([])}, warnings=warnings)
    read, write, rules = denies(out)
    got = {"sandbox.filesystem.denyRead": read, "sandbox.filesystem.denyWrite": write, "permissions.deny": rules}[key]
    assert not {"/srv/live-read", "/srv/live-write", "Bash(live:*)"} & set(got or []), got
    assert not [w for w in warnings if "settings fragment" in w], warnings


# --- "in" means the entries are in the settings ---------------------------------------------------------------

def set_live(home, entries):
    (home / ".claude").mkdir(exist_ok=True)
    (home / ".claude" / "settings.json").write_text(json.dumps({"sandbox": {"enabled": True, "filesystem": {"denyRead": entries}}}))


@pytest.mark.parametrize("settings,answer", [
    (ENTRIES + ["~/other"], "in"), (ENTRIES[:2], "partial 2/4"), ([], "partial 0/4")])
def test_status_porcelain_says_in_only_when_the_settings_hold_every_entry(tool, home, monkeypatch, capsys,
                                                                          settings, answer):
    set_live(home, settings)
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[:2] == (0, answer + "\n")
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert ("sandbox lock: IN" in out) == (answer == "in"), out
    assert ("NOT WHOLE" in out) == (answer != "in"), out


@pytest.mark.parametrize("broken", [".claude/settings.json", ".local/share/dotfiles/sandbox-lock.json"])
@pytest.mark.parametrize("text", [None, "{not json"])
def test_status_does_not_say_in_when_it_cannot_read_what_it_checks(tool, home, monkeypatch, capsys, broken, text):
    (home / broken).unlink() if text is None else (home / broken).write_text(text)
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[:2] == (0, "unchecked\n")
    assert "sandbox lock: IN" not in run(tool, monkeypatch, capsys, "status")[1]


def path_without_jq(tmp_path):
    """A PATH that holds what the merge and the tool need, and no jq."""
    d = tmp_path / "no-jq-bin"
    d.mkdir()
    (d / "python3").symlink_to(sys.executable)
    for name in ("bash", "sh", "cat"):
        (d / name).symlink_to(shutil.which(name))
    return d


# Live settings that turn the sandbox on, as a domain's fragment does; the merge keeps the key.
TURNED_ON = json.dumps({"sandbox": {"enabled": True}})


def announce(tmp_path, h, path=None):
    script = tmp_path / "after.sh"
    script.write_text(render(tmp_path, AFTER_TMPL))
    env = {**os.environ, "HOME": str(h)}
    if path is not None:
        env["PATH"] = str(path)
    p = subprocess.run([shutil.which("sh"), str(script)], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def applied_home(tmp_path, settings):
    """A HOME as an apply leaves it: the tool, the deployed list and these settings."""
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    (h / ".local" / "share" / "dotfiles").mkdir(parents=True)
    (h / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text(render(tmp_path, JSON_TMPL))
    (h / ".claude" / "settings.json").write_text(json.dumps(settings))
    deploy_tool(h)
    return h


@needs_chezmoi
@needs_linux
def test_without_jq_neither_status_nor_the_apply_message_says_in(tmp_path):
    h = applied_home(tmp_path, {"keep": 1})
    bare = path_without_jq(tmp_path)
    assert shutil.which("jq", path=str(bare)) is None
    out = merge(tmp_path, h, live='{"keep":1}', path=bare)
    assert out == {"keep": 1}, "with no jq the merge changes nothing"
    p = subprocess.run([str(h / ".local" / "bin" / "sandbox-lock"), "status", "--porcelain"],
                       env={**os.environ, "HOME": str(h), "PATH": str(bare)}, capture_output=True, text=True)
    assert p.stdout == "partial 0/34\n", (p.stdout, p.stderr)
    text = announce(tmp_path, h, path=bare)
    assert "sandbox lock: IN" not in text and "NOT CONFIRMED" in text and "partial 0/34" in text, text
    assert "sandbox-lock status" in text, text


@needs_chezmoi
@needs_linux
def test_the_apply_message_says_in_only_after_it_read_the_entries(tmp_path):
    h = applied_home(tmp_path, {})
    assert "sandbox lock: IN" not in announce(tmp_path, h)
    (h / ".claude" / "settings.json").write_text(json.dumps(merge(tmp_path, h, live=TURNED_ON)))
    assert "sandbox lock: IN" in announce(tmp_path, h)
    (h / ".local" / "bin" / "sandbox-lock").unlink()
    assert "sandbox lock: IN" not in announce(tmp_path, h), "with no tool nothing was read"


# --- the record can be completed ------------------------------------------------------------------------------

@pytest.mark.parametrize("verb", ["off", "on"])
def test_a_second_run_after_a_failed_log_write_adds_the_missing_line(tool, home, monkeypatch, capsys, verb):
    if verb == "on":
        assert run(tool, monkeypatch, capsys, "off")[0] == 0
    real = tool.append_log

    def fail(*a, **k):
        raise OSError(28, "no space")

    monkeypatch.setattr(tool, "append_log", fail)
    assert run(tool, monkeypatch, capsys, verb)[0] == 1
    monkeypatch.setattr(tool, "append_log", real)
    rc, out, _ = run(tool, monkeypatch, capsys, verb)
    lines = LOG(home).read_text().splitlines()
    assert rc == 0 and len(lines) == (1 if verb == "off" else 2), (out, lines)
    assert re.match(ISO + " %s: " % verb, lines[-1]), lines
    before = LOG(home).read_bytes()
    assert run(tool, monkeypatch, capsys, verb)[0] == 0 and LOG(home).read_bytes() == before, "and only once"


# --- what the person is told ----------------------------------------------------------------------------------

RUNNING = "Whether a running session takes up this change is not verified, so treat running sessions as affected."
STEP = "make /proc/1/comm readable, then run it again"


def flat(text):
    return " ".join(text.split())


def test_off_and_on_say_what_happens_to_running_sessions(tool, home, monkeypatch, capsys):
    assert RUNNING in run(tool, monkeypatch, capsys, "off")[1]
    assert RUNNING in run(tool, monkeypatch, capsys, "on")[1]


@needs_chezmoi
@needs_linux
def test_the_apply_message_says_the_same_about_running_sessions(tmp_path):
    h = applied_home(tmp_path, {})
    (h / ".claude" / "settings.json").write_text(json.dumps(merge(tmp_path, h, live=TURNED_ON)))
    assert RUNNING in flat(announce(tmp_path, h))


@pytest.mark.parametrize("name", ["", None])
def test_the_hidden_process_1_refusal_and_help_give_the_next_step(tool, home, monkeypatch, capsys, name):
    if sys.platform == "linux":
        assert STEP in run(tool, monkeypatch, capsys, "off", pid1=name)[2]
    assert STEP in flat(run(tool, monkeypatch, capsys, "--help")[1])


def test_the_help_says_that_only_a_plain_boolean_is_read(tool, home, monkeypatch, capsys):
    said = flat(run(tool, monkeypatch, capsys, "--help")[1])
    assert "`sandbox.enabled` set to anything but true or false" in said, said
    assert 'a quoted "true" or "false" in the managed settings counts as that boolean' in said, said


def test_the_help_says_that_off_leaves_a_layers_own_entries(tool, home, monkeypatch, capsys):
    said = flat(run(tool, monkeypatch, capsys, "--help")[1])
    assert "`off` takes out the base's list only." in said, said
    assert "stays hidden until that layer's line goes and an apply runs" in said, said


def test_the_help_says_that_a_folder_or_one_name_of_a_link_re_opens_no_socket(tool, home, monkeypatch, capsys):
    said = flat(run(tool, monkeypatch, capsys, "--help")[1])
    assert ("For a socket `status` reports more than the sandbox does. By the public source of sandbox-runtime "
            "0.0.74, not tried: an `allowRead` on a folder above a socket does not re-open it, nor does one on only "
            "one of the two names of a link and its target, although `status` answers `cancelled` for each.") in said, said


# --- the tmux check's good answers, and who is affected ------------------------------------------------------

# What the changelog's entry says `tmux ls` answers when no server is there; suite-changelog-entries reads it.
GOOD_ANSWERS = ("no server running on", "error connecting to")


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux not installed")
def test_a_socket_that_no_server_used_gives_the_other_good_answer(tmp_path):
    """A socket that no server ever used answers in another way than one whose server was ended."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"), prefix="tx") as root:
        p = subprocess.run(["tmux", "-S", os.path.join(root, "never"), "ls"], capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "HOME": root}, timeout=30)
    assert p.returncode != 0 and p.stderr.startswith(GOOD_ANSWERS[1]), p.stderr


def test_no_line_says_that_only_later_sessions_are_affected():
    text = flat(AFTER_TMPL.read_text().replace("\n#", " "))
    assert not re.search(r"session started after the apply|from the next session", text), text[:200]


# --- a write that is cut short or fails ------------------------------------------------------------------------

CHILD = """
import importlib.machinery, importlib.util, resource, sys
loader = importlib.machinery.SourceFileLoader("sandbox_lock", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sandbox_lock", loader))
loader.exec_module(mod)
mod.pid1_name = lambda: "init"
limit = int(sys.argv[3])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
sys.exit(mod.main([sys.argv[2]]))
"""


def files_of(home):
    """The settings file and the state file, as bytes (None when absent), and any left-over new file."""
    left = [p.name for d in (home / ".claude", STATE(home).parent) if d.is_dir() for p in d.iterdir()
            if p.name.endswith(".tmp")]
    return ((home / ".claude" / "settings.json").read_bytes(),
            STATE(home).read_bytes() if STATE(home).exists() else None, left)


def big_settings(home):
    """Live settings longer than one block, as a full disk or a file-size limit can cut them."""
    path = home / ".claude" / "settings.json"
    doc = json.loads(path.read_text())
    doc["padding"] = ["x" * 100] * 100
    path.write_text(json.dumps(doc, indent=2) + "\n")


@pytest.mark.parametrize("limit", [4096, 16], ids=["cuts-the-settings", "cuts-the-state"])
@pytest.mark.parametrize("verb", ["off", "on"])
def test_a_write_cut_short_leaves_both_files_as_they_were(tool, home, monkeypatch, capsys, verb, limit):
    big_settings(home)
    if verb == "on":
        assert run(tool, monkeypatch, capsys, "off")[0] == 0
    before = files_of(home)
    p = subprocess.run([sys.executable, "-c", CHILD, str(TOOL), verb, str(limit)],
                       env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"},
                       capture_output=True, text=True)
    assert p.returncode == 1, (p.returncode, p.stdout, p.stderr)
    assert files_of(home) == before
    assert "as they were" in p.stderr and "sandbox-lock %s" % verb in p.stderr, p.stderr
    assert "lock is OUT" not in p.stdout and "lock is IN" not in p.stdout, p.stdout


@pytest.mark.parametrize("fault", ["enospc-after-half", "silently-half"])
@pytest.mark.parametrize("target", [1, 2], ids=["first-file", "second-file"])
def test_an_off_whose_disk_takes_half_a_file_changes_neither(tool, home, monkeypatch, capsys, fault, target):
    """`silently-half`: the write reports the whole length, so only reading the new file back shows it."""
    before = files_of(home)
    real = os.write
    # the new files are counted by their exclusive creation: a descriptor number can be used again
    opened, real_open = [], os.open

    def opening(path, flags, *a, **k):
        fd = real_open(path, flags, *a, **k)
        if flags & os.O_CREAT and flags & os.O_EXCL:
            opened.append(fd)
        return fd

    def write(fd, data, cut=[]):
        if len(opened) != target or fd != opened[-1]:
            return real(fd, data)
        if fault == "silently-half":
            real(fd, bytes(data)[:len(data) // 2])
            return len(data)
        if cut:
            raise OSError(28, "No space left on device")
        cut.append(1)
        return real(fd, bytes(data)[:len(data) // 2])

    monkeypatch.setattr(tool.os, "open", opening)
    monkeypatch.setattr(tool.os, "write", write)
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    monkeypatch.setattr(tool.os, "write", real)
    monkeypatch.setattr(tool.os, "open", real_open)
    assert rc == 1 and "as they were" in err, (rc, out, err)
    assert files_of(home) == before


def test_a_write_that_is_merely_partial_is_finished(tool, home, monkeypatch, capsys):
    real = os.write
    monkeypatch.setattr(tool.os, "write", lambda fd, data: real(fd, bytes(data)[:7]))
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    monkeypatch.setattr(tool.os, "write", real)
    assert rc == 0 and deny(home) == ["~/domain-only"] and json.loads(STATE(home).read_text())["state"] == "off", err
    assert re.match(ISO + " off: ", LOG(home).read_text().splitlines()[-1])


def test_an_off_that_cannot_rename_the_settings_takes_its_state_file_back(tool, home, monkeypatch, capsys):
    before = files_of(home)

    def replace(*a, **k):
        raise OSError(1, "no")

    monkeypatch.setattr(tool.os, "replace", replace)
    rc, out, err = run(tool, monkeypatch, capsys, "off")
    assert rc == 1 and "as they were" in err, err
    assert files_of(home) == before


def test_a_log_line_cut_short_is_taken_back_and_reported(tool, home, monkeypatch, capsys):
    run(tool, monkeypatch, capsys, "off")
    before = LOG(home).read_bytes()
    real = os.write
    fd_of_log = []

    def write(fd, data):
        if bytes(data).endswith(b"\n") and b" on: " in bytes(data):
            if fd_of_log:
                raise OSError(28, "No space left on device")
            fd_of_log.append(fd)
            return real(fd, bytes(data)[:5])
        if fd_of_log and fd == fd_of_log[0]:
            raise OSError(28, "No space left on device")
        return real(fd, data)

    monkeypatch.setattr(tool.os, "write", write)
    rc, out, err = run(tool, monkeypatch, capsys, "on")
    monkeypatch.setattr(tool.os, "write", real)
    assert rc == 1 and LOG(home).read_bytes() == before, (err, LOG(home).read_bytes())
    assert "log" in err and "sandbox-lock on" in err, err


# --- what cancels the entries -------------------------------------------------------------------------------------

UNSET = object()   # leaves the key out of the settings
UNSET_CAUSE = "sandbox.enabled is not set in the user or the managed settings"
UNREAD = "a project's or a launch's own settings are not read, and one of those may turn the sandbox on"


def settings_with(home, sandbox_extra=None, fs_extra=None):
    """The user's settings with the sandbox on and the lock's entries, changed by the two arguments."""
    fs = dict({"denyRead": ENTRIES}, **(fs_extra or {}))
    sb = dict({"enabled": True, "filesystem": fs}, **(sandbox_extra or {}))
    (home / ".claude" / "settings.json").write_text(json.dumps(
        {"sandbox": {k: v for k, v in sb.items() if v is not UNSET}}))


CANCELS = {
    "the four places": ({}, {"allowRead": ENTRIES}, "allowRead re-opens /run/user/4242"),
    "one place with a slash": ({}, {"allowRead": ["/run/dbus/"]}, "re-opens /run/dbus"),
    "one place with a glob": ({}, {"allowRead": ["/run/dbus/**"]}, "re-opens /run/dbus"),
    "a double slash": ({}, {"allowRead": ["//run/dbus"]}, "re-opens /run/dbus"),
    "a folder above": ({}, {"allowRead": ["/run"]}, "re-opens /run/user/4242"),
    "the root": ({}, {"allowRead": ["/"]}, "re-opens /tmp/.X11-unix"),
    "filesystem off": ({}, {"disabled": True}, "sandbox.filesystem.disabled is true"),
    "sandbox off": ({"enabled": False}, {}, "sandbox.enabled is false"),
    "sandbox unset": ({"enabled": UNSET}, {}, UNSET_CAUSE),
}


@pytest.mark.parametrize("case", sorted(CANCELS))
def test_status_does_not_say_in_while_something_cancels_the_entries(tool, home, monkeypatch, capsys, case):
    sandbox_extra, fs_extra, cause = CANCELS[case]
    settings_with(home, sandbox_extra, fs_extra)
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert answer.startswith("cancelled ") and cause in answer and answer.count("\n") == 1, answer
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert "sandbox lock: IN" not in out and "NOT IN EFFECT" in out and cause in out, out


def test_a_path_re_opened_inside_a_place_and_a_sandbox_that_is_on_stay_in(tool, home, monkeypatch, capsys):
    settings_with(home, {"enabled": True}, {"disabled": False, "allowRead": [
        "/run/user/4242/ssh-agent.socket", "/run/user/4242/claude-usage", "/run/dbus-other", "/run/user/42",
        "~/notes", "relative", 3]})
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == "in\n"


@pytest.mark.parametrize("name", ["managed-settings.json", "managed-settings.d/50-x.json"])
def test_the_managed_settings_count_too(tool, home, monkeypatch, capsys, no_managed_settings, name):
    target = no_managed_settings / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps({"sandbox": {"filesystem": {"allowRead": ["/run/dbus"]}}}))
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert "re-opens /run/dbus" in answer and "managed" in answer, answer


def test_the_managed_settings_override_the_users_switches(tool, home, monkeypatch, capsys, no_managed_settings):
    settings_with(home, {"enabled": False}, {"allowRead": ["/run/dbus"]})
    (no_managed_settings / "managed-settings.json").write_text(json.dumps(
        {"sandbox": {"enabled": True, "filesystem": {"allowManagedReadPathsOnly": True}}}))
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == "in\n"


def test_an_unset_sandbox_enabled_names_the_settings_that_are_not_read(tool, home, monkeypatch, capsys):
    settings_with(home, {"enabled": UNSET})
    for args in (("status", "--porcelain"), ("status",)):
        out = run(tool, monkeypatch, capsys, *args)[1]
        assert UNSET_CAUSE in out and UNREAD in out, out


@pytest.mark.parametrize("name", ["managed-settings.json", "managed-settings.d/50-x.json"])
def test_a_managed_true_alone_stays_in(tool, home, monkeypatch, capsys, no_managed_settings, name):
    settings_with(home, {"enabled": UNSET})
    target = no_managed_settings / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps({"sandbox": {"enabled": True}}))
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == "in\n"


def test_managed_settings_that_cannot_be_read_are_not_in(tool, home, monkeypatch, capsys, no_managed_settings):
    (no_managed_settings / "managed-settings.json").write_text("{cut")
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == "unchecked\n"


NEITHER = "which is neither true nor false"


@pytest.mark.parametrize("value,shown", [(None, "null"), ("true", '"true"'), ("false", '"false"'), (1, "1")])
def test_a_users_sandbox_enabled_that_is_neither_true_nor_false_is_a_cause(tool, home, monkeypatch, capsys, value, shown):
    settings_with(home, {"enabled": value})
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert answer == "cancelled sandbox.enabled is set to %s, %s\n" % (shown, NEITHER), answer
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert "sandbox lock: IN" not in out and "NOT IN EFFECT" in out and NEITHER in out, out


@pytest.mark.parametrize("name", ["managed-settings.json", "managed-settings.d/50-x.json"])
@pytest.mark.parametrize("value,shown", [(None, "null"), ("True", '"True"'), (1, "1")])
def test_a_managed_sandbox_enabled_that_is_neither_true_nor_false_is_a_cause(tool, home, monkeypatch, capsys,
                                                                             no_managed_settings, name, value, shown):
    target = no_managed_settings / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps({"sandbox": {"enabled": value}}))
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert answer == "cancelled sandbox.enabled is set to %s, %s in the managed settings\n" % (shown, NEITHER), answer


# Claude Code's managed-settings page: a quoted "true" or "false" there counts as that boolean
# (the sandbox grants reference, Sandbox off).
@pytest.mark.parametrize("value,answer", [("true", "in\n"),
                                          ("false", "cancelled sandbox.enabled is false in the managed settings\n")])
def test_a_quoted_managed_boolean_counts_as_claude_code_reads_it(tool, home, monkeypatch, capsys, no_managed_settings,
                                                                 value, answer):
    (no_managed_settings / "managed-settings.json").write_text(json.dumps({"sandbox": {"enabled": value}}))
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == answer


def quoted_disabled(value):
    return {"sandbox": {"filesystem": {"disabled": value}}}


@pytest.mark.parametrize("name", ["", "managed-settings.json", "managed-settings.d/50-x.json"])
def test_a_quoted_true_in_filesystem_disabled_is_a_cause(tool, home, monkeypatch, capsys, no_managed_settings, name):
    settings_with(home, fs_extra={} if name else {"disabled": "true"})
    where = ""
    if name:
        target = no_managed_settings / name
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(quoted_disabled("true")))
        where = " in the managed settings"
    answer = run(tool, monkeypatch, capsys, "status", "--porcelain")[1]
    assert answer == "cancelled sandbox.filesystem.disabled is true%s\n" % where, answer
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert "sandbox lock: IN" not in out and "NOT IN EFFECT" in out, out


# A managed value that is neither a boolean nor a quoted one lifts nothing of the user's.
@pytest.mark.parametrize("user,managed,answer", [
    ("true", None, "cancelled sandbox.filesystem.disabled is true\n"),
    (True, "x", "cancelled sandbox.filesystem.disabled is true\n"),
    ("true", "false", "in\n"),
    ("false", None, "in\n"),
    (1, None, "in\n"),
])
def test_only_a_value_that_counts_decides_filesystem_disabled(tool, home, monkeypatch, capsys, no_managed_settings,
                                                              user, managed, answer):
    settings_with(home, fs_extra={"disabled": user})
    (no_managed_settings / "managed-settings.json").write_text(json.dumps(quoted_disabled(managed)))
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == answer


def test_the_help_says_that_a_quoted_true_turns_the_file_rules_off(tool, home, monkeypatch, capsys):
    said = flat(run(tool, monkeypatch, capsys, "--help")[1])
    assert '`sandbox.filesystem.disabled` true or a quoted "true"' in said, said


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("sandbox,cause", [({"enabled": False}, "sandbox.enabled is false"),
                                          ({"filesystem": {"disabled": True}}, "sandbox.filesystem.disabled is true"),
                                          ({"enabled": UNSET}, UNSET_CAUSE + ": " + UNREAD)])
def test_the_apply_message_does_not_say_in_and_names_the_cause(tmp_path, sandbox, cause):
    h = applied_home(tmp_path, {})
    settings = merge(tmp_path, h, live=TURNED_ON)
    for key, value in sandbox.items():
        if value is UNSET:
            del settings["sandbox"][key]
        elif isinstance(value, dict):
            settings["sandbox"][key].update(value)
        else:
            settings["sandbox"][key] = value
    (h / ".claude" / "settings.json").write_text(json.dumps(settings))
    text = announce(tmp_path, h)
    assert "sandbox lock: IN" not in text and "is now refused" not in text and "NOT IN EFFECT" in text, text
    assert cause in text and "jq" not in text, text


# --- a machine whose list names no place ----------------------------------------------------------------------------

def test_status_on_a_machine_that_lists_no_place_says_it_hides_nothing(tool, home, monkeypatch, capsys):
    (home / ".local" / "share" / "dotfiles" / "sandbox-lock.json").write_text('{"entries": []}')
    set_live(home, [])
    assert run(tool, monkeypatch, capsys, "status", "--porcelain")[1] == "none\n"
    out = run(tool, monkeypatch, capsys, "status")[1]
    assert "hides nothing" in out and "sandbox lock: IN" not in out, out


# --- deny entries that nobody can mean, and a live file that cannot be read ---------------------------------------

@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("key", sorted(KEYS))
@pytest.mark.parametrize("value", [[" "], ["\t\n"], ["<no value>"], ["~/<no value>/x"], ["null"], ["/srv/ok", "  "]],
                         ids=repr)
def test_a_blank_or_no_value_deny_entry_keeps_the_live_denies_and_is_named(tmp_path, key, value):
    assert_live_denies_kept(tmp_path, KEYS[key](value), key)


def followed(declared, key):
    """DECLARED after its writer does what the warning for KEY says."""
    if key in ("sandbox", "sandbox.filesystem"):
        return {"sandbox": {"filesystem": {"denyRead": []}}}
    return KEYS[key]([])


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("key,declared", [("sandbox", {"sandbox": None}), ("sandbox.filesystem", {"sandbox": {"filesystem": None}})]
                         + [(k, KEYS[k](None)) for k in sorted(KEYS)])
def test_the_advice_in_each_warning_works(tmp_path, key, declared):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    merge(tmp_path, h, live=json.dumps(LIVE_DENIES), fragment={"declared": declared}, warnings=warnings)
    text = next(w for w in warnings if "settings fragment" in w)
    if key.startswith("sandbox.filesystem.") or key == "permissions.deny":
        assert "an empty list [] is what removes them" in text, text
    else:
        assert "an empty list [] is what removes them" not in text, text
        assert "leave the key out" in text and "[] at sandbox.filesystem.denyRead" in text, text
    warnings.clear()
    out = merge(tmp_path, h, live=json.dumps(LIVE_DENIES), fragment={"declared": followed(declared, key)},
                warnings=warnings, name="followed")
    assert not [w for w in warnings if "settings fragment" in w], warnings
    assert out


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("live", ['{"permissions":{"deny":["Bash(live:*)"]}', '{"a":1,}', "not json"])
def test_a_live_file_that_is_not_json_is_said_and_merged_as_before(tmp_path, live):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    out = merge(tmp_path, h, live=live, warnings=warnings)
    said = [w for w in warnings if "not valid JSON" in w and "denies" in w]
    assert len(said) == 1, warnings
    assert out == merge(tmp_path, h, live="", name="empty"), "what the merge writes does not change"


@needs_chezmoi
@needs_linux
@pytest.mark.parametrize("live", ["", " \n", "{}", "null"])
def test_a_live_file_that_is_empty_or_json_gets_no_such_line(tmp_path, live):
    h = tmp_path / "home"
    h.mkdir()
    warnings = []
    merge(tmp_path, h, live=live, warnings=warnings)
    assert not [w for w in warnings if "not valid JSON" in w], warnings
