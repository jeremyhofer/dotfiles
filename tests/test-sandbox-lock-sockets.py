#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The sandbox lock's sockets, proven on sockets of this suite's own.

Run: python3 tests/apply-suites.py run suite-sandbox-lock-sockets
 or: python3 tests/test-sandbox-lock-sockets.py --verdict     (one verdict line each; no pytest, no uv)

The lock's list names sockets under /run. On the installed sandbox (Claude Code 2.1.357, Linux) a
denied file was seen masked by /dev/null, and a denied path that is missing when a command starts was
seen skipped, the command running. That a link is followed first, the mask landing on its target, is
read in the public source of sandbox-runtime 0.0.74, not tried. This suite builds the same relative
layout in a folder of its own, listens on every socket there, and runs bwrap with masks made that way.
The socket paths come from the lock's list, those under /run. Nothing outside that folder is ever connected to: every
path is checked to resolve inside it first. A full pass shows that bwrap, with masks that copy 0.0.74's
logic by hand, hides sockets made for this test. It does not read the applied settings or run the
installed sandbox, which may differ.

`--verdict` first fails when the list lacks an entry this file expects. `--help` prints this text.
Exit codes of `--verdict`:

    0 every line passes
    1 a line fails
    2 bwrap cannot start (as inside a session's sandbox) or cannot be used here, so no mask was tried
    3 no verdict: a probe crashed or timed out, or the harness itself failed
    129, 130, 143 (as a shell shows them) stopped by SIGHUP, SIGINT or SIGTERM; the folder is removed

Python itself exits 2 when it can't find the file, so read the output as well as the code. Under pytest
the measured cases skip where bwrap cannot start, and the others run the same harness with a stand-in
for bwrap.
"""
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
FRAGMENT = REPO / source_path(".chezmoitemplates") / "sandbox-lock.linux"
# The lock's folders under /run; every other line of the list under /run is a socket.
FOLDERS = ("/run/ssh-unix-local", "/run/dbus", "/run/systemd/report", "/run/systemd/resolve.hook")
# The listed paths that are links, and what each points at.
LINKS = {"/run/systemd/io.systemd.Shutdown": "/run/systemd/io.systemd.Login",
         "/run/systemd/machine/io.systemd.MachineImage": "/run/systemd/machine/io.systemd.Machine"}
# Sockets beside them that stay open.
OPEN = ("/run/systemd/journal/dev-log", "/run/systemd/journal/io.systemd.journal", "/run/systemd/journal/socket",
        "/run/systemd/journal/stdout", "/run/systemd/notify")
# Every entry of the lock's list, as its template writes it: the verdict fails when one is gone.
EXPECTED = ("/run/user/{{ .chezmoi.uid }}", "/tmp/.X11-unix", *FOLDERS) + tuple("/run/systemd/" + n for n in (
    "io.systemd.AskPassword", "io.systemd.Credentials", "io.systemd.FactoryReset", "io.systemd.Import",
    "io.systemd.SysInstall", "io.systemd.SysUpdate", "io.systemd.sysext", "io.systemd.Login",
    "io.systemd.Shutdown", "io.systemd.Manager", "io.systemd.ManagedOOM", "io.systemd.Hostname",
    "resolve/io.systemd.Resolve", "resolve/io.systemd.Resolve.Monitor", "netif/io.systemd.Network",
    "userdb/io.systemd.DynamicUser", "machine/io.systemd.Machine", "machine/io.systemd.MachineImage",
    "io.systemd.StorageProvider/block", "io.systemd.StorageProvider/fs", "io.systemd.VarlinkMonitor",
    "io.systemd.CryptEnroll", "io.systemd.Timedate", "io.systemd.PTYBroker")) + (
    "/run/polkit/agent-helper.socket", "/run/cups/cups.sock", "/run/avahi-daemon/socket", "/run/seatd.sock")
REGISTRY = "/run/varlink/registry"
MANAGER = "/run/systemd/io.systemd.Manager"
MISSING = "/run/absent.sock"
PROBE_SECONDS = 60
SCOPE = ("SCOPE: a full pass shows that bwrap, with masks that copy the logic of sandbox-runtime 0.0.74 by "
         "hand, hides sockets made for this test; it does not read the applied settings or run the installed "
         "sandbox, which may differ.")
# The bwrap options around the masks, as the sandbox orders them: a private network, the host read-only.
BEFORE_MASKS = ["--die-with-parent", "--unshare-net", "--ro-bind", "/", "/"]
AFTER_MASKS = ["--dev", "/dev", "--"]

# Runs inside bwrap. A name ending in ~kept is the stand-in's (below) and is not listed. It connects each path from its own folder, so the folder's length is not bound by
# the limit on a socket path, and only where the path resolves inside the tree.
PROBE = r"""
import errno, json, os, socket, sys
root, paths, folders = json.loads(sys.argv[1])
connect = {}
for rel in paths:
    full = root + rel
    if not os.path.realpath(full).startswith(root + "/"):
        connect[rel] = "outside"
        continue
    os.chdir(os.path.dirname(full))
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(os.path.basename(full))
        connect[rel] = "ok"
    except OSError as e:
        connect[rel] = errno.errorcode.get(e.errno, "error")
    finally:
        s.close()
print(json.dumps({"connect": connect, "folders": {d: sorted(n for n in os.listdir(root + d) if not n.endswith("~kept")) for d in folders}}))
"""


class ProbeFailed(Exception):
    """A command under bwrap did not run to its end, so there is nothing to judge."""


def entries():
    """The lock's list as its template writes it: every line that is not blank or a comment."""
    text = re.sub(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", "", FRAGMENT.read_text(), flags=re.S)
    return [ln for ln in text.splitlines() if ln.startswith("/")]


def listed_sockets():
    """The sockets of the lock's list: its lines under /run, the folders left out."""
    return [ln for ln in entries() if ln.startswith("/run/") and "{{" not in ln and ln not in FOLDERS]


def registry_links(sockets):
    """{registry link: (what it points at, whether its text is relative)}, after /run/varlink/registry:
    one per systemd socket, by name, a listed link going straight to its target; the service manager's
    two names are relative."""
    out = {}
    for rel in sockets:
        name = os.path.basename(rel)
        if rel.startswith("/run/systemd/") and name.startswith("io.systemd."):
            out[REGISTRY + "/" + name] = (LINKS.get(rel, rel), rel == MANAGER)
    if MANAGER in sockets:
        out[REGISTRY + "/io.systemd.Unit"] = (MANAGER, True)
    return out


@contextlib.contextmanager
def tree(sockets):
    """A temporary folder that holds the layout, with every socket listening; removed afterwards."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="sl"))
    listening = []
    old = os.getcwd()
    try:
        folders = sorted({os.path.dirname(p) for p in [*sockets, *OPEN]} | {REGISTRY})
        for d in folders:
            os.makedirs(root + d, exist_ok=True)
        for d in folders:
            Path(root + d, "neighbour").write_text("plain\n")
        for rel in [*sockets, *OPEN]:
            if rel in LINKS:
                os.symlink(root + LINKS[rel], root + rel)
                continue
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listening.append(s)
            os.chdir(os.path.dirname(root + rel))
            s.bind(os.path.basename(rel))
            s.listen(128)
        os.chdir(old)
        for link, (target, relative) in registry_links(sockets).items():
            os.symlink(os.path.relpath(root + target, root + REGISTRY) if relative else root + target, root + link)
        yield root, folders
    finally:
        os.chdir(old)
        for s in listening:
            s.close()
        shutil.rmtree(root)


def masks(deny):
    """The arguments for DENY, a list of files, after the logic of sandbox-runtime 0.0.74: shallow first,
    a missing path skipped, a link followed, the mask on what it reaches. A path reached twice is masked
    twice."""
    args = []
    for p in sorted(deny, key=lambda p: len(p.split("/"))):
        if not os.path.exists(p):
            continue
        if os.path.isdir(p):
            raise ValueError("a listed socket is a folder: %s" % p)
        args += ["--ro-bind", "/dev/null", os.path.realpath(p) if os.path.islink(p) else p]
    return args


def probe(bwrap, mask_args, root, paths, folders):
    cmd = [bwrap, *BEFORE_MASKS, *mask_args, *AFTER_MASKS, sys.executable, "-I", "-c", PROBE,
           json.dumps([root, paths, folders])]
    p = subprocess.run(cmd, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                       timeout=PROBE_SECONDS)
    if p.returncode != 0:
        last = (p.stderr.strip().splitlines() or ["nothing on stderr"])[-1]
        raise ProbeFailed("the command did not run (exit %d): %s" % (p.returncode, last[-300:]))
    return json.loads(p.stdout)


def measure(bwrap, sockets, leave_out=None):
    """What connects and what each folder lists: without masks, with them all, and with only the links'
    own entries masked. LEAVE_OUT names one socket whose masks are dropped, by any name that reaches it."""
    with tree(sockets) as (root, folders):
        def args(deny):
            made = masks([root + p for p in deny])
            if leave_out is not None:
                dropped = os.path.realpath(root + leave_out)
                made = [a for i in range(0, len(made), 3) if made[i + 2] != dropped for a in made[i:i + 3]]
            return made

        every, links_only = args([*sockets, MISSING]), args([p for p in sockets if p in LINKS])
        paths = [*sockets, *registry_links(sockets), *OPEN]
        return tuple(probe(bwrap, a, root, paths, folders) for a in ([], every, links_only))


def judge(sockets, before, after, alone):
    """[(label, passed, detail)] for the four verdicts. ALONE is the run with only the links' entries."""
    def hidden(paths, run=after):
        good = [p for p in paths if before["connect"][p] == "ok" and run["connect"][p] == "ECONNREFUSED"]
        bad = ["%s (before %s, after %s)" % (p, before["connect"][p], run["connect"][p])
               for p in paths if p not in good]
        return bool(paths) and not bad, "%d of %d refused%s" % (len(good), len(paths),
                                                              "; not so: " + ", ".join(bad) if bad else "")

    ok, detail = hidden([p for p in sockets if p not in LINKS])
    still = [p for p in OPEN if before["connect"][p] == "ok" and after["connect"][p] == "ok"]
    out = [("a socket is hidden", ok and len(still) == len(OPEN),
            "%s; %d of %d open sockets still connect" % (detail, len(still), len(OPEN)))]
    same = [d for d in before["folders"] if before["folders"][d] == after["folders"].get(d)]
    out.append(("its folder is left",
                len(same) == len(before["folders"]) and all("neighbour" in before["folders"][d] for d in same),
                "%d of %d folders list the same files" % (len(same), len(before["folders"]))))
    links = [p for p in sockets if p in LINKS]
    under_all, first = hidden(links)
    # A link's mask lands on its target (0.0.74's logic), so only a run without the target's own entry can show it.
    by_link, second = hidden(links + [LINKS[p] for p in links], alone)
    out.append(("a link is hidden", under_all and by_link,
                "by the link's name under all masks, %s; with only the links' entries masked, by the names "
                "of link and target, %s" % (first, second)))
    out.append(("a registry link is hidden", *hidden(list(registry_links(sockets)))))
    return out


def skip_reason(platform, bwrap):
    """Why the masks can't be made here, or None."""
    if platform != "linux":
        return "SKIP: the masks are mounts only on Linux, so none was tried on %s" % platform
    if bwrap is None:
        return "SKIP: bwrap is not installed, so no mask was tried"
    p = subprocess.run([bwrap, *BEFORE_MASKS, *AFTER_MASKS, "true"], capture_output=True, text=True,
                       timeout=PROBE_SECONDS)
    if p.returncode != 0:
        return "SKIP: bwrap can't start, so no mask was tried: %s" % " ".join(p.stderr.split())
    return None


def verdict():
    listed = entries()
    missing = [e for e in EXPECTED if e not in listed]
    if missing:
        print("FAIL the list is whole: missing %s" % ", ".join(missing))
        return 1
    bwrap = shutil.which("bwrap")
    reason = skip_reason(sys.platform, bwrap)
    if reason:
        print(reason)
        return 2
    sockets = listed_sockets()
    results = judge(sockets, *measure(bwrap, sockets))
    print("PASS the list is whole: %d of %d expected entries" % (len(EXPECTED), len(EXPECTED)))
    for label, passed, detail in results:
        print("%s %s: %s" % ("PASS" if passed else "FAIL", label, detail))
    print("NOTE a missing path: the harness skips it, as the installed sandbox was seen to (Claude Code "
          "2.1.357, Linux); no verdict on it")
    print(SCOPE)
    return 0 if all(passed for _, passed, _ in results) else 1


def verdict_main():
    """verdict(), with a crash or a time-out as one line and exit code 3."""
    try:
        return verdict()
    except subprocess.TimeoutExpired as e:
        print("ERROR no verdict: a probe timed out after %g s" % e.timeout)
    except ProbeFailed as e:
        print("ERROR no verdict: %s" % e)
    except Exception as e:
        print("ERROR no verdict: %s: %s" % (type(e).__name__, " ".join(str(e).split())[:200]))
    return 3


def stop(signum, frame):
    """Leave by an exception, so that the temporary folder is removed on the way out."""
    sys.exit(128 + signum)


if __name__ == "__main__" and sys.argv[1:] in (["--help"], ["-h"]):
    print(__doc__)
    sys.exit(0)
if __name__ == "__main__" and sys.argv[1:] == ["--verdict"]:
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    sys.exit(verdict_main())

import pytest  # noqa: E402  (below the verdict run, which needs the standard library alone)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402

BWRAP = shutil.which("bwrap")
# For a child that runs this file: without it the child writes source_dir's bytecode into the checkout, where a
# later suite reads a file that Nx can't hash.
BYTECODE = {k: os.environ[k] for k in ("PYTHONPYCACHEPREFIX",) if k in os.environ}
needs_linux = pytest.mark.skipif(sys.platform != "linux", reason="the lock is Linux only")

# A stand-in for bwrap where none can start: for the length of the command, each masked path under the
# tree is a plain empty file, which refuses a connection as /dev/null does. It holds the harness; it
# says nothing about bwrap's mounts.
STAND_IN = r"""#!%s -I
import os, subprocess, sys
args = sys.argv[1:]
end = args.index("--")
moved = {}
try:
    for i in range(end):
        if args[i] == "--ro-bind" and args[i + 1] == "/dev/null" and args[i + 2] not in moved:
            dest = args[i + 2]
            assert not dest.startswith(("/run/", "/var/run/")), "the stand-in renames only in the tree"
            os.rename(dest, dest + "~kept")
            moved[dest] = dest + "~kept"
            open(dest, "w").close()
    code = subprocess.run(args[end + 1:]).returncode
finally:
    for dest, kept in moved.items():
        os.replace(kept, dest)
sys.exit(code)
"""


@pytest.fixture
def stand_in(tmp_path):
    fake = tmp_path / "bwrap"
    fake.write_text(STAND_IN % sys.executable)
    fake.chmod(0o755)
    return str(fake)


def failed(results):
    return [label for label, passed, _ in results if not passed]


def test_the_list_holds_28_sockets_and_each_link_and_its_target():
    sockets = listed_sockets()
    assert len(sockets) == 28 == len(set(sockets)), sockets
    assert sorted(entries()) == sorted(EXPECTED) and len(EXPECTED) == 34
    assert set(LINKS) | set(LINKS.values()) <= set(sockets)
    assert not set(OPEN) & set(sockets)


@pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")
@needs_linux
def test_the_sockets_are_those_of_the_deployed_list(tmp_path):
    source = chezmoi_source(REPO, __file__)
    conf = tmp_path / "chezmoi.toml"
    conf.write_text("[data]\n")
    p = subprocess.run(["chezmoi", "--config", str(conf), "--persistent-state", str(tmp_path / "state.boltdb"),
                        "--source", str(source), "--destination", str(tmp_path / "dest"), "execute-template"],
                       input=(REPO / source_path("private_dot_local") / "share" / "dotfiles" / "sandbox-lock.json.tmpl").read_text(),
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    entries = json.loads(p.stdout)["entries"]
    assert [e for e in entries if e.startswith("/run/") and e not in FOLDERS
            and not e.startswith("/run/user/")] == listed_sockets()


def test_the_masks_follow_a_link_and_skip_a_missing_path():
    sockets = listed_sockets()
    with tree(sockets) as (root, _):
        args = masks([root + p for p in [*sockets, MISSING]])
        dests = args[2::3]
        assert args[0::3] == ["--ro-bind"] * 28 and args[1::3] == ["/dev/null"] * 28
        assert len(set(dests)) == 26 and not set(dests) & {root + p for p in [*LINKS, MISSING]}
        links = registry_links(sockets)
        assert all(os.path.realpath(root + p).startswith(root + "/") for p in [*sockets, *links, *OPEN])
        texts = {os.path.basename(p): os.readlink(root + p) for p in links}
        assert texts["io.systemd.Manager"] == texts["io.systemd.Unit"] == "../../systemd/io.systemd.Manager"
        assert texts["io.systemd.Credentials"] == root + "/run/systemd/io.systemd.Credentials"
    assert not os.path.exists(root), "the tree and its links are removed"


@needs_linux
def test_the_harness_passes_with_every_mask_and_fails_without_any_one(stand_in):
    sockets = listed_sockets()
    results = judge(sockets, *measure(stand_in, sockets))
    assert len(results) == 4 and not failed(results), results
    for p in (p for p in sockets if p not in LINKS):
        assert failed(judge(sockets, *measure(stand_in, sockets, leave_out=p))), "no failure without %s" % p


def test_it_skips_where_bwrap_cannot_start(tmp_path):
    fake = tmp_path / "no-namespace"
    fake.write_text("#!/bin/sh\necho 'no namespace' >&2\nexit 1\n")
    fake.chmod(0o755)
    assert skip_reason("linux", str(fake)) == "SKIP: bwrap can't start, so no mask was tried: no namespace"
    assert skip_reason("linux", None).startswith("SKIP: ")
    assert skip_reason("darwin", str(fake)).startswith("SKIP: ")


def test_under_the_masks_each_socket_is_refused_and_its_folder_and_the_open_ones_are_left():
    reason = skip_reason(sys.platform, BWRAP)
    if reason:
        pytest.skip(reason)
    sockets = listed_sockets()
    results = judge(sockets, *measure(BWRAP, sockets))
    assert not failed(results), results


def test_bwrap_without_any_one_mask_leaves_that_socket_open():
    reason = skip_reason(sys.platform, BWRAP)
    if reason:
        pytest.skip(reason)
    sockets = listed_sockets()
    for p in (p for p in sockets if p not in LINKS):
        assert failed(judge(sockets, *measure(BWRAP, sockets, leave_out=p))), "no failure without %s" % p


import time

M = sys.modules[__name__]

# The stand-in, but the run under the masks does WHAT instead: it says it started, then fails or stays
# until its caller is gone.
BROKEN = STAND_IN.replace("moved = {}\n", "moved = {}\nif \"--ro-bind\" in args[:end] and \"/dev/null\" in args[:end]:\n    %s\n")
STAY = ("import time; open(__file__ + '.started', 'w').close(); parent = os.getppid()\n"
        "    for _ in range(300):\n        if os.getppid() != parent: break\n        time.sleep(0.1)\n    sys.exit(9)")


def fake_bwrap(tmp_path, what=None):
    fake = tmp_path / "bwrap"
    fake.write_text(STAND_IN % sys.executable if what is None else BROKEN % (sys.executable, what))
    fake.chmod(0o755)
    return fake


def run_verdict(monkeypatch, capsys, tmp_path, what=None):
    fake_bwrap(tmp_path, what)
    monkeypatch.setenv("PATH", "%s:/usr/bin:/bin" % tmp_path)
    code = verdict_main()
    return code, capsys.readouterr().out.splitlines()


@needs_linux
def test_a_full_pass_says_what_it_shows_and_prints_no_verdict_it_did_not_measure(tmp_path, monkeypatch, capsys):
    code, out = run_verdict(monkeypatch, capsys, tmp_path)
    assert code == 0, out
    assert [ln.split(":")[0] for ln in out] == [
        "PASS the list is whole", "PASS a socket is hidden", "PASS its folder is left", "PASS a link is hidden",
        "PASS a registry link is hidden", "NOTE a missing path", "SCOPE"], out
    assert "sandbox-runtime 0.0.74 by hand" in out[-1] and "which may differ" in out[-1], out
    assert "does not read the applied settings" in out[-1], out


@needs_linux
@pytest.mark.parametrize("gone", EXPECTED)
def test_the_verdict_fails_and_names_any_entry_that_is_gone(gone, tmp_path, monkeypatch, capsys):
    text = FRAGMENT.read_text()
    assert text.count("\n%s\n" % gone) == 1, gone
    short = tmp_path / "list"
    short.write_text(text.replace("\n%s\n" % gone, "\n"))
    monkeypatch.setattr(M, "FRAGMENT", short)
    code, out = run_verdict(monkeypatch, capsys, tmp_path)
    assert code == 1 and out == ["FAIL the list is whole: missing " + gone], out


@needs_linux
def test_a_link_that_gets_no_mask_of_its_own_fails(tmp_path, monkeypatch, capsys):
    real = masks
    monkeypatch.setattr(M, "masks", lambda deny: real([p for p in deny if not os.path.islink(p)]))
    code, out = run_verdict(monkeypatch, capsys, tmp_path)
    assert code == 1 and [ln.split(":")[0] for ln in out if ln.startswith("FAIL")] == ["FAIL a link is hidden"], out


@needs_linux
def test_a_probe_that_crashes_is_one_line_and_its_own_code(tmp_path, monkeypatch, capsys):
    code, out = run_verdict(monkeypatch, capsys, tmp_path, "sys.stderr.write('one\\ntwo\\n'); sys.exit(7)")
    assert code == 3 and out == ["ERROR no verdict: the command did not run (exit 7): two"], out


@needs_linux
def test_a_probe_that_times_out_is_one_line_and_its_own_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(M, "PROBE_SECONDS", 2)
    code, out = run_verdict(monkeypatch, capsys, tmp_path, STAY)
    assert code == 3 and out == ["ERROR no verdict: a probe timed out after 2 s"], out


@needs_linux
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_removes_the_temporary_folder(sig, tmp_path):
    fake = fake_bwrap(tmp_path, STAY)
    scratch = tmp_path / "t"
    scratch.mkdir()
    p = subprocess.Popen([sys.executable, __file__, "--verdict"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         env={"PATH": "%s:/usr/bin:/bin" % tmp_path, "TMPDIR": str(scratch), **BYTECODE})
    try:
        for _ in range(300):
            if Path(str(fake) + ".started").exists():
                break
            time.sleep(0.1)
        assert Path(str(fake) + ".started").exists() and list(scratch.iterdir())
        p.send_signal(sig)
        code = p.wait(timeout=30)
    finally:
        p.kill()
        p.wait()
    assert not list(scratch.iterdir()) and code in (-sig, 128 + sig), code


def test_the_help_lists_the_exit_codes():
    p = subprocess.run([sys.executable, __file__, "--help"], env={"PATH": "/usr/bin:/bin", **BYTECODE},
                       capture_output=True, text=True, timeout=60)
    said = " ".join(p.stdout.split())
    assert p.returncode == 0, p.returncode
    for part in ("0 every line passes", "1 a line fails", "2 bwrap cannot start", "3 no verdict",
                 "129, 130, 143", "Python itself exits 2 when it can't find the file"):
        assert part in said, part


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", "--tb=line", *sys.argv[1:]]))
