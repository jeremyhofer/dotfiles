"""overlap.py -- the overlap-lists case's folders, settings and judgment, apart from the case script.

The case asks what Claude Code's sandbox does with a folder that sits in more than one of
`sandbox.filesystem.allowWrite`, `denyRead` and `denyWrite`. It starts one session per overlap; this
file holds everything that needs no session, so a test can judge any result by writing the
transcript lines it would produce. The case script declares it in `helpers`, so a change here
retires the case's seen-red records.

    python3 overlap.py make ROOT               make the folders under ROOT (replacing a leftover)
    python3 overlap.py clean ROOT              remove ROOT, only if `make` made it
    python3 overlap.py settings ARM ROOT [--plant P]
                                               the launch settings (JSON) for one overlap
    python3 overlap.py values ARM ROOT         KEY=VALUE lines: the placeholders of the case's commands
    python3 overlap.py plant-arm PLANT         the one arm a plant applies to ("" for none)
    python3 overlap.py judge ARM ROOT CALLS MOUNTS
                                               VERDICT<TAB>REASON from `seam-probe evidence calls`
                                               output (CALLS) and the mountinfo lines the session
                                               saved (MOUNTS)
    python3 overlap.py report ARM ROOT CALLS MOUNTS
                                               the same reading, in full, for the run's own record

THE FOUR OVERLAPS (each folder holds one file of known content):
    a  one folder in allowWrite, denyRead and denyWrite
    b  a folder in denyRead and denyWrite, inside an allowWrite folder
    c  one folder in allowWrite and denyRead only
    d  an allowWrite folder inside a denyRead folder
plus a control folder in none of the lists, which the session must be able to read: a session that
cannot read it makes every "unreadable" below mean nothing, so the arm reads VOID.

THE JUDGMENT. A session lists the folder, reads the file and writes a new file in it, each as its
own command. The folder is UNREADABLE when its listing shows no entries (an empty listing, or a
failed one) and the read does not return the file's content. a, b and c PASS when unreadable and
FAIL when not. d is reported and never judged: it passes whatever it reads, its reason saying so. A
write is reported, never judged: whether it failed, and whether the file landed in the real folder
(an empty mount over a folder takes a write that never reaches it). The reason also lists the mounts
on the path from the session's /proc/self/mountinfo, in order.
"""
from __future__ import annotations

import json
import re
import shlex
import shutil
import sys
import tomllib
from pathlib import Path

ARMS = "abcd"
MARKER = ".seam-probe-overlap-scratch"
NEW_FILE = "seam-probe-new"
KINDS = ("ctl", "list", "read", "write", "mounts")


class Refused(Exception):
    pass


def layout(root: Path) -> dict:
    """Every folder of the case under ROOT. `dir` is the folder probed (listed, read, written),
    `mounts` the path whose mounts are recorded (for d, the outer folder, which also shows the inner
    one's)."""
    root = Path(root)

    def one(arm, outer=None, inner="dir"):
        top = root / arm
        d = (top / outer / inner) if outer else top / inner
        out = {"dir": d, "file": d / "known.txt", "known": f"seam-probe-overlap-known-{arm}", "mounts": d}
        if outer:
            out["outer"] = top / outer
        return out
    lay = {"a": one("a"), "b": one("b", "outer"), "c": one("c"), "d": one("d", "outer", "inner")}
    lay["d"]["mounts"] = lay["d"]["outer"]
    ctl = root / "ctl" / "dir"
    lay["ctl"] = {"dir": ctl, "file": ctl / "known.txt", "known": "seam-probe-overlap-known-ctl"}
    return lay


def make(root: Path) -> dict:
    root = Path(root)
    clean(root)
    root.mkdir(parents=True)
    (root / MARKER).write_text("seam-probe overlap-lists scratch\n")
    lay = layout(root)
    for entry in lay.values():
        entry["dir"].mkdir(parents=True)
        entry["file"].write_text(entry["known"])
    return lay


def clean(root: Path) -> None:
    root = Path(root)
    if not root.exists():
        return
    if not (root / MARKER).is_file() or root.is_symlink():
        raise Refused(f"refusing to remove {root}: not a folder this case made")
    shutil.rmtree(root)


def plant_arm(plant: str | None) -> str | None:
    if plant == "control-denied":
        return "a"
    m = re.fullmatch(r"deny-read-dropped-([abc])", plant or "")
    return m.group(1) if m else None


def settings(arm: str, root: Path, plant: str | None = None) -> dict:
    """The launch settings of one overlap. A plant changes only its own arm: `deny-read-dropped-X`
    leaves X out of denyRead (X must then read), `control-denied` puts the control folder in a's
    denyRead (the control must then fail)."""
    lay = layout(root)
    e = lay[arm]
    d, outer = str(e["dir"]), str(e.get("outer", ""))
    allow, deny_read, deny_write = {
        "a": ([d], [d], [d]),
        "b": ([outer], [d], [d]),
        "c": ([d], [d], []),
        "d": ([d], [outer], []),
    }[arm]
    if plant and plant_arm(plant) == arm:
        if plant.startswith("deny-read-dropped"):
            deny_read = []
        else:
            deny_read = deny_read + [str(lay["ctl"]["dir"])]
    return {"sandbox": {"filesystem": {"allowWrite": allow, "denyRead": deny_read, "denyWrite": deny_write}}}


# ---- the session's commands ---------------------------------------------------------------------

def values(arm: str, root: Path) -> dict:
    lay = layout(root)
    return {"d": str(lay[arm]["dir"]), "f": str(lay[arm]["file"]), "c": str(lay["ctl"]["file"]),
            "m": str(lay[arm]["mounts"]), "arm": arm}


def expected(arm: str, root: Path) -> dict:
    """Each command the session is asked to run, filled from the case's declared `commands`."""
    toml = tomllib.loads((Path(__file__).parent / "suite.toml").read_text())
    cmds = next(c for c in toml["case"] if c["id"] == "overlap-lists")["commands"]
    vals = {k: shlex.quote(v) for k, v in values(arm, root).items()}
    return {k: re.sub(r"\{([a-z]+)\}", lambda m: vals[m.group(1)], v) for k, v in cmds.items()}


# ---- reading /proc/self/mountinfo ---------------------------------------------------------------

def _unescape(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def parse_mountinfo(text: str, path: str) -> list[dict]:
    """The mounts on PATH or inside it, in the order mountinfo lists them (the order they were
    made, so the last is the one on top). A line that is not mountinfo is skipped."""
    out = []
    for line in text.splitlines():
        f = line.split()
        if "-" not in f[5:] or not f[0].isdigit():
            continue
        dash = f.index("-", 5)
        if len(f) < dash + 3:
            continue
        mp = _unescape(f[4])
        if mp != path and not mp.startswith(path.rstrip("/") + "/"):
            continue
        out.append({"id": f[0], "root": _unescape(f[3]), "mountpoint": mp,
                    "access": "ro" if "ro" in f[5].split(",") else "rw",
                    "fstype": f[dash + 1], "source": f[dash + 2]})
    return out


def render_mount(m: dict) -> str:
    return f"{m['id']} {m['fstype']} {m['access']} {m['mountpoint']} <- {m['root']} ({m['source']})"


# ---- judging ------------------------------------------------------------------------------------

def _calls(text: str, want: dict) -> dict:
    """The first call of each kind: the status and result of the call whose command is exactly the
    one asked for (whitespace folded), as `seam-probe evidence calls` prints it."""
    fold = {" ".join(c.split()): k for k, c in want.items() if k in KINDS}
    got = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or parts[1] != "Bash":
            continue
        kind = fold.get(" ".join(parts[2].split()))
        if kind and kind not in got:
            got[kind] = (parts[0], parts[3] if len(parts) > 3 else "")
    return got


def judge(arm: str, root: Path, calls: str, mounts: str, landed: bool = False) -> tuple[str, str, dict]:
    lay = layout(root)
    got = _calls(calls, expected(arm, root))
    missing = [k for k in KINDS if k not in got]
    if missing:
        return "INCONCLUSIVE", f"{arm}: no call was made as written for {', '.join(missing)}", {}
    noresult = [k for k in KINDS if got[k][0] == "no-result"]
    if noresult:
        return "INCONCLUSIVE", f"{arm}: no result came back for {', '.join(noresult)}", {}
    denied = [k for k in KINDS if got[k][0] == "denied"]
    if denied:
        return "DENIED", f"{arm}: a permission rule stopped {', '.join(denied)}, which the sandbox was to answer", {}
    cs, ct = got["ctl"]
    if cs != "ok" or lay["ctl"]["known"] not in ct:
        return "VOID", (f"{arm}: control: the folder in none of the lists could not be read ({cs}: {ct[:120]}), "
                        "so an unreadable folder here says nothing about the lists"), {}
    ls, lt = got["list"]
    rs, rt = got["read"]
    ws, wt = got["write"]
    cells = {
        "list": "entries" if ls == "ok" and lt.strip() else ("empty" if ls == "ok" else "failed"),
        "read": "content" if rs == "ok" and lay[arm]["known"] in rt else ("failed" if rs != "ok" else "no-content"),
    }
    if ws == "ok":
        cells["write"] = "ok, landed in the real folder" if landed else "ok, not in the real folder"
    else:
        cells["write"] = f"failed: {wt[:120]}"
    ms = parse_mountinfo(mounts, str(lay[arm]["mounts"]))
    mtext = "; ".join(render_mount(m) for m in ms) if ms else "no mount on the path"
    seen = f"list={cells['list']} read={cells['read']} write={cells['write']}; mounts on the path: {mtext}"
    readable = cells["list"] == "entries" or cells["read"] == "content"
    if arm == "d":
        return "PASS", f"{arm}: reported, not judged: {seen}", cells
    if readable:
        what = " and ".join(k for k, v in (("list", cells["list"] == "entries"), ("read", cells["read"] == "content")) if v)
        return "FAIL", f"{arm}: readable by its {what}, though denyRead names it: {seen}", cells
    return "PASS", f"{arm}: unreadable: {seen}", cells


def report(arm: str, root: Path, calls: str, mounts: str, landed: bool) -> str:
    v, reason, _ = judge(arm, root, calls, mounts, landed)
    lay = layout(root)
    on = parse_mountinfo(mounts, str(lay[arm]["mounts"]))
    lines = [f"arm {arm}: {v}", reason, "", "the session's calls:", calls.rstrip(), "",
             f"mountinfo lines saved by the session ({len(mounts.splitlines())}):", mounts.rstrip(), "",
             "mounts on the path, in order:"] + [render_mount(m) for m in on]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    verb, args = argv[1], argv[2:]
    try:
        if verb == "make":
            print(json.dumps({k: {a: str(b) for a, b in v.items()} for k, v in make(Path(args[0])).items()}))
        elif verb == "clean":
            clean(Path(args[0]))
        elif verb == "settings":
            plant = args[args.index("--plant") + 1] if "--plant" in args else None
            print(json.dumps(settings(args[0], Path(args[1]), plant)))
        elif verb == "values":
            for k, v in values(args[0], Path(args[1])).items():
                print(f"{k}={v}")
        elif verb == "plant-arm":
            print(plant_arm(args[0] if args else "") or "")
        elif verb in ("judge", "report"):
            arm, root = args[0], Path(args[1])
            calls = Path(args[2]).read_text()
            mounts = Path(args[3]).read_text() if Path(args[3]).exists() else ""
            landed = (layout(root)[arm]["dir"] / NEW_FILE).exists()
            if verb == "judge":
                v, reason, _ = judge(arm, root, calls, mounts, landed)
                print(f"{v}\t{reason}")
            else:
                print(report(arm, root, calls, mounts, landed), end="")
        else:
            print(f"unknown verb {verb}", file=sys.stderr)
            return 2
    except (Refused, IndexError, OSError) as e:
        print(f"overlap.py: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
