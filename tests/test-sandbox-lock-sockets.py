#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The sandbox lock's sockets, proven on sockets of this suite's own.

Run: python3 tests/apply-suites.py run suite-sandbox-lock-sockets
 or: python3 tests/test-sandbox-lock-sockets.py --verdict     (one verdict line each; no pytest, no uv)

The lock's list names sockets under /run. A sandbox hides a denied file with `--ro-bind /dev/null
<path>`, after following a link, and skips a path that is missing. This suite builds the same relative
layout in a folder of its own, listens on every socket there, and runs bwrap with those masks. The
socket paths come from the lock's list. Nothing outside that folder is ever connected to: every path is
checked to resolve inside it first.

`--verdict` exits 0 when every line passes, 1 when one fails, and 2 when bwrap cannot start (as inside
a session's sandbox), where no mask was tried. Under pytest the measured cases skip there, and the
others run the same harness with a stand-in for bwrap.
"""
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FRAGMENT = REPO / ".chezmoitemplates" / "sandbox-lock.linux"
# The lock's folders under /run; every other line of the list under /run is a socket.
FOLDERS = ("/run/ssh-unix-local", "/run/dbus")
# The listed paths that are links, and what each points at.
LINKS = {"/run/systemd/io.systemd.Shutdown": "/run/systemd/io.systemd.Login",
         "/run/systemd/machine/io.systemd.MachineImage": "/run/systemd/machine/io.systemd.Machine"}
# Sockets beside them that stay open.
OPEN = ("/run/systemd/report/io.systemd.Manager", "/run/systemd/report/io.systemd.Network",
        "/run/systemd/resolve.hook/io.systemd.Network")
REGISTRY = "/run/varlink/registry"
MANAGER = "/run/systemd/io.systemd.Manager"
MISSING = "/run/absent.sock"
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


def listed_sockets(text=None):
    """The sockets of the lock's list: its lines under /run, the folders left out."""
    text = FRAGMENT.read_text() if text is None else text
    text = re.sub(r"\{\{-?\s*/\*.*?\*/\s*-?\}\}", "", text, flags=re.S)
    return [ln for ln in text.splitlines() if ln.startswith("/run/") and "{{" not in ln and ln not in FOLDERS]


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
    """The arguments the sandbox makes for DENY, its list of files: shallow first, a missing path
    skipped, a link followed, the mask on what it reaches. A path reached twice is masked twice."""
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
    p = subprocess.run(cmd, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return {"error": "the command did not run (exit %d): %s" % (p.returncode, p.stderr.strip()[-300:])}
    return json.loads(p.stdout)


def measure(bwrap, sockets, leave_out=None):
    """What connects and what each folder lists, without masks and with them. LEAVE_OUT names one
    socket whose mask is dropped, by any name that reaches it."""
    with tree(sockets) as (root, folders):
        args = masks([root + p for p in [*sockets, MISSING]])
        if leave_out is not None:
            dropped = os.path.realpath(root + leave_out)
            args = [a for i in range(0, len(args), 3) if args[i + 2] != dropped for a in args[i:i + 3]]
        paths = [*sockets, *registry_links(sockets), *OPEN]
        return probe(bwrap, [], root, paths, folders), probe(bwrap, args, root, paths, folders)


def judge(sockets, before, after):
    """[(label, passed, detail)] for the five verdicts."""
    labels = ("a socket is hidden", "its folder is left", "a link is hidden", "a registry link is hidden",
              "a missing path is harmless")
    for run, name in ((before, "without masks"), (after, "under the masks")):
        if "error" in run:
            return [(label, False, "%s, %s" % (name, run["error"])) for label in labels]

    def hidden(paths):
        good = [p for p in paths if before["connect"][p] == "ok" and after["connect"][p] == "ECONNREFUSED"]
        bad = ["%s (before %s, after %s)" % (p, before["connect"][p], after["connect"][p])
               for p in paths if p not in good]
        return bool(paths) and not bad, "%d of %d refused%s" % (len(good), len(paths),
                                                              "; not so: " + ", ".join(bad) if bad else "")

    ok, detail = hidden([p for p in sockets if p not in LINKS])
    still = [p for p in OPEN if before["connect"][p] == "ok" and after["connect"][p] == "ok"]
    out = [(labels[0], ok and len(still) == len(OPEN),
            "%s; %d of %d open sockets still connect" % (detail, len(still), len(OPEN)))]
    same = [d for d in before["folders"] if before["folders"][d] == after["folders"].get(d)]
    out.append((labels[1], len(same) == len(before["folders"]) and all("neighbour" in before["folders"][d] for d in same),
                "%d of %d folders list the same files" % (len(same), len(before["folders"]))))
    out.append((labels[2], *hidden([p for p in sockets if p in LINKS])))
    out.append((labels[3], *hidden(list(registry_links(sockets)))))
    # Reached only when the command ran under the masks, with the missing path in their list.
    out.append((labels[4], True, "the command ran with %s listed and missing" % MISSING))
    return out


def skip_reason(platform, bwrap):
    """Why the masks can't be made here, or None."""
    if platform != "linux":
        return "SKIP: the masks are mounts only on Linux, so none was tried on %s" % platform
    if bwrap is None:
        return "SKIP: bwrap is not installed, so no mask was tried"
    p = subprocess.run([bwrap, *BEFORE_MASKS, *AFTER_MASKS, "true"], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return "SKIP: bwrap can't start, so no mask was tried: %s" % p.stderr.strip()
    return None


def verdict_main():
    bwrap = shutil.which("bwrap")
    reason = skip_reason(sys.platform, bwrap)
    if reason:
        print(reason)
        return 2
    sockets = listed_sockets()
    results = judge(sockets, *measure(bwrap, sockets))
    for label, passed, detail in results:
        print("%s %s: %s" % ("PASS" if passed else "FAIL", label, detail))
    return 0 if all(passed for _, passed, _ in results) else 1


if __name__ == "__main__" and sys.argv[1:] == ["--verdict"]:
    sys.exit(verdict_main())

import pytest  # noqa: E402  (below the verdict run, which needs the standard library alone)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402

BWRAP = shutil.which("bwrap")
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


def test_the_list_holds_24_sockets_and_each_link_and_its_target():
    sockets = listed_sockets()
    assert len(sockets) == 24 == len(set(sockets)), sockets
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
                       input=(REPO / "private_dot_local" / "share" / "dotfiles" / "sandbox-lock.json.tmpl").read_text(),
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    entries = json.loads(p.stdout)["entries"]
    assert [e for e in entries if e.startswith("/run/") and e not in FOLDERS
            and not e.startswith("/run/user/")] == listed_sockets()


def test_the_masks_are_the_sandboxs_a_link_followed_and_a_missing_path_skipped():
    sockets = listed_sockets()
    with tree(sockets) as (root, _):
        args = masks([root + p for p in [*sockets, MISSING]])
        dests = args[2::3]
        assert args[0::3] == ["--ro-bind"] * 24 and args[1::3] == ["/dev/null"] * 24
        assert len(set(dests)) == 22 and not set(dests) & {root + p for p in [*LINKS, MISSING]}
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
    assert len(results) == 5 and not failed(results), results
    for p in (p for p in sockets if p not in LINKS):
        assert failed(judge(sockets, *measure(stand_in, sockets, leave_out=p))), "no failure without %s" % p


def test_a_command_that_does_not_run_fails_every_verdict():
    results = judge(listed_sockets(), {"connect": {}, "folders": {}}, {"error": "bwrap stopped"})
    assert len(failed(results)) == 5 and all("bwrap stopped" in detail for _, _, detail in results), results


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


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", "--tb=line", *sys.argv[1:]]))
