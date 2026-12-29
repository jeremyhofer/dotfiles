#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for disk-audit, a read-only report of where a machine's disk is going.

Everything it asks the machine goes through a command found on PATH, so each run puts a directory of
stub executables first on PATH: `findmnt`, `df`, `btrfs`, `snapper`, `paccache` and `uv` serve
recorded output from a fixture file, and `git` records the call and runs the real git against real
throwaway repositories and worktrees. `sudo`, `npm` and `compsize` exist only to be recorded: the tool
must never run them. Every stub appends its argument list to a call log, which a test reads to prove
what the tool did and did not run. Mounts, homes, caches, the manifest and the state directory all
live under a temp dir. A subvolume's root has inode 256, which a scratch directory cannot have, so
DISK_AUDIT_FAKE_INODES names the directories to treat as subvolume roots. disk-audit runs as a
subprocess, the way a user meets it."""
import builtins
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_disk-audit"
# Git reads no machine config, and every commit has an author.
os.environ.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
                   "GIT_COMMITTER_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_EMAIL": "t@example.invalid"})
MiB = 1024 * 1024
GiB = 1024 * MiB

STUB = f"""#!{sys.executable}
import json, os, sys
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
d = os.environ["DA_STUB_DIR"]
if name == "git":
    with open(os.path.join(d, "calls.jsonl"), "a") as f:
        f.write(json.dumps({{"cmd": name, "args": args, "matched": True}}) + "\\n")
    os.execv(os.environ["DA_REAL_GIT"], ["git"] + args)
fx = json.load(open(os.path.join(d, "fixtures.json"))).get(name, {{}})
hit = fx.get(" ".join(args))
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"cmd": name, "args": args, "matched": hit is not None}}) + "\\n")
if hit is None:
    sys.stderr.write("stub %s: no fixture for %r\\n" % (name, args))
    sys.exit(127)
sys.stdout.write(hit.get("out", ""))
sys.stderr.write(hit.get("err", ""))
sys.exit(hit.get("rc", 0))
"""

# `du` is the one command the tool runs for real: this shim records each call, then runs the real one.
DU_SHIM = f"""#!{sys.executable}
import json, os, sys
d = os.environ["DA_STUB_DIR"]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"cmd": "du", "args": sys.argv[1:], "matched": True}}) + "\\n")
os.execv(os.environ["DA_REAL_DU"], ["du"] + sys.argv[1:])
"""

STUBBED = ("findmnt", "df", "btrfs", "snapper", "paccache", "uv", "git", "sudo", "npm", "compsize")

BTRFS_DF = """Data, single: total=469.00GiB, used=416.03GiB
System, DUP: total=32.00MiB, used=80.00KiB
Metadata, DUP: total=30.00GiB, used=27.89GiB
GlobalReserve, single: total=512.00MiB, used=0.00B
"""
PACCACHE_OLD = "==> finding candidate package(s)...\n==> finished dry run: 1031 candidates (disk space saved: 6.82 GiB)\n"
PACCACHE_UNINSTALLED = "==> finished dry run: 34 candidates (disk space saved: 320.13 MiB)\n"
UV_WARNING = ("warning: `uv cache size` is experimental and may change without warning. Pass "
              "`--preview-features cache-size` to disable this warning.\n")


def snapshot(number, cleanup, description, date="2026-09-01 08:48:05"):
    return {"subvolume": "/", "number": number, "default": False, "active": False, "type": "single",
            "pre-number": None, "date": date, "user": "root", "used-space": None, "cleanup": cleanup,
            "description": description, "userdata": None}


def forbidden(call):
    """Why a recorded call is not an allowed read-only one, or None.

    The allow-list is the point: anything the tool runs that is not named here is refused, so a new
    delete-capable command cannot slip in by being unlisted."""
    cmd, args = call["cmd"], call["args"]
    if cmd in ("sudo", "npm", "compsize"):
        return f"{cmd} must never run"
    if cmd == "uv":
        return None if args == ["cache", "size"] else "uv may only run `cache size`"
    if cmd == "paccache":
        if "-d" not in args and "--dryrun" not in args:
            return "paccache without a dry run"
        if any(a in ("-r", "-m", "--remove", "--move") for a in args):
            return "paccache removes or moves"
        return None
    if cmd == "snapper":
        rest = [a for a in args if a != "--jsonout"]
        if rest[:1] == ["-c"]:
            rest = rest[2:]
        return None if rest in (["list"], ["list-configs"], ["get-config"]) else f"snapper {rest}"
    if cmd == "btrfs":
        return None if args[:2] == ["filesystem", "df"] else f"btrfs {args}"
    if cmd == "git":
        sub = [a for a in args if not a.startswith("-")][:1]
        # repo-read asks git for the tool. Its one `init` makes the empty git folder it works from, and may
        # name no other place.
        read = {"worktree", "symbolic-ref", "rev-parse", "log", "for-each-ref", "rev-list"}
        if sub == ["init"]:
            made = re.fullmatch(r"/.+/repo-read\.[^/]+/git", args[-1])
            return None if made and "--bare" in args and "--template=" in args else f"git {args}"
        if args[:1] == ["-C"]:
            sub = [args[2]]
        return None if sub and sub[0] in read and "remove" not in args and "prune" not in args else f"git {args}"
    if cmd == "du":
        flags = [a for a in args if a.startswith("-")]
        return None if flags in (["-sk"], ["-sk", "-x"]) else f"du {args}"
    if cmd in ("findmnt", "df"):
        return None
    return f"unknown command {cmd}"


def git(cwd, *args, **env):
    e = {**os.environ, **env}
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env=e).stdout.strip()


def commit(cwd, name, size=10, date=None):
    (Path(cwd) / name).write_bytes(b"x" * size)
    git(cwd, "add", name)
    env = {"GIT_COMMITTER_DATE": f"{date}T10:00:00", "GIT_AUTHOR_DATE": f"{date}T10:00:00"} if date else {}
    git(cwd, "-c", "commit.gpgsign=false", "commit", "-q", "-m", f"add {name}", **env)


class World:
    """One scratch machine: mounts, a home, a fleet manifest with repositories, stubs and a state dir."""

    def __init__(self, root):
        self.root = root
        self.mnt = root / "mnt"
        self.home_mount = self.mnt / "home"
        self.data_mount = self.mnt / "data"
        self.ext_mount = self.mnt / "ext"
        self.home = self.home_mount / "user"
        self.devel = root / "devel"
        self.stubs = root / "stubs"
        self.state = root / "state"
        self.pacman = self.data_mount / "pkg"
        self.snapper_cfg = root / "snapper-configs"
        self.manifest = self.devel / "mani.yaml"
        for d in (self.home, self.data_mount, self.ext_mount, self.devel, self.stubs, self.state,
                  self.pacman, self.snapper_cfg):
            d.mkdir(parents=True, exist_ok=True)
        self.fixtures = {}
        self.real_git = shutil.which("git")
        self.real_du = shutil.which("du")
        (self.stubs / "du").write_text(DU_SHIM)
        (self.stubs / "du").chmod(0o755)
        script = self.stubs / "stub"
        script.write_text(STUB)
        script.chmod(0o755)
        for name in STUBBED:
            (self.stubs / name).symlink_to("stub")
        self._machine()
        self._home()
        self._fleet()
        self.write_fixtures()

    # ---- the machine --------------------------------------------------------------------------
    def fx(self, cmd, args, out="", err="", rc=0):
        self.fixtures.setdefault(cmd, {})[args] = {"out": out, "err": err, "rc": rc}

    def df(self, mount, size_gib=100, used_gib=50):
        size, used = size_gib * 1024 * 1024, used_gib * 1024 * 1024
        self.fx("df", f"-Pk {mount}",
                "Filesystem     1024-blocks      Used Available Capacity Mounted on\n"
                f"/dev/x {size} {used} {size - used} 50% {mount}\n")

    def _machine(self):
        h, d, e = self.home_mount, self.data_mount, self.ext_mount
        self.fx("findmnt", "-rn -o TARGET,SOURCE,FSTYPE,OPTIONS",
                f"/ /dev/sda2 ext4 rw,relatime\n"
                f"{h} /dev/mapper/vg0-root[/@home] btrfs rw,relatime,subvolid=257,subvol=/@home\n"
                f"{d} /dev/mapper/vg0-root[/@data] btrfs rw,relatime,subvolid=258,subvol=/@data\n"
                f"{e} /dev/sdb1 ext4 rw,relatime\n"
                "/proc proc proc rw,nosuid\n"
                "/run tmpfs tmpfs rw,nosuid\n")
        self.df(h)
        self.df(e, 200, 20)
        self.df("/", 30, 10)
        self.fx("btrfs", f"filesystem df {h}", BTRFS_DF)
        self.fx("snapper", "--jsonout list-configs", json.dumps({"configs": [
            {"config": "home", "subvolume": str(h)}, {"config": "data", "subvolume": str(d)}]}))
        self.fx("snapper", "--jsonout -c home list", json.dumps({"home": [
            snapshot(0, "", "current", ""),
            snapshot(1, "timeline", "timeline", "2026-09-01 08:48:05"),
            snapshot(2, "", "before the big upgrade", "2026-10-02 09:00:00"),
            snapshot(3, "number", "pre upgrade", "2026-11-01 07:00:00")]}))
        self.fx("snapper", "--jsonout -c data list", "No permissions.\n", rc=1)
        (self.snapper_cfg / "home").write_text(
            'SUBVOLUME="%s"\nTIMELINE_CLEANUP="yes"\nTIMELINE_LIMIT_HOURLY="24"\nTIMELINE_LIMIT_DAILY="7"\n'
            'NUMBER_CLEANUP="yes"\nNUMBER_LIMIT="50"\nNUMBER_LIMIT_IMPORTANT="10"\n' % h)
        (self.snapper_cfg / "data").write_text('SUBVOLUME="%s"\nTIMELINE_LIMIT_HOURLY="5"\n' % d)
        self.fx("paccache", "-d", PACCACHE_OLD)
        self.fx("paccache", "-d -u -k0", PACCACHE_UNINSTALLED)
        self.fx("uv", "cache size", "13522644992\n", err=UV_WARNING)

    def _home(self):
        def blob(path, mib):
            path.mkdir(parents=True, exist_ok=True)
            (path / "blob").write_bytes(b"\0" * (mib * MiB))
        h = self.home
        blob(h / ".cache" / "uv", 5)
        blob(h / ".cache" / "pip", 2)
        for i, mib in enumerate((9, 8, 7, 6, 1, 1), 1):   # with uv and pip: 8 children, 5 largest listed
            blob(h / ".cache" / f"child{i}", mib)
        blob(h / ".npm", 2)
        blob(self.pacman, 1)
        (h / "d1" / "d2" / "d3").mkdir(parents=True)
        (h / "proj" / "vendor").mkdir(parents=True)
        self.inodes = {str(self.home_mount): 256, str(self.data_mount): 256, str(h / ".npm"): 256,
                       str(h / "proj" / "vendor"): 256, str(h / "d1" / "d2" / "d3"): 256}
        (self.root / "inodes.json").write_text(json.dumps(self.inodes))

    def _fleet(self):
        d = self.devel
        for name in ("alpha", "beta", "gamma"):
            (d / name).mkdir()
            git(d / name, "init", "-q", "-b", "main")
            commit(d / name, "base.txt", date="2026-01-01")
        alpha = d / "alpha"
        git(alpha, "branch", "merged-feature")
        git(alpha, "worktree", "add", "-q", str(alpha / ".claude" / "worktrees" / "merged"), "merged-feature")
        wt = alpha / ".claude" / "worktrees" / "merged"
        commit(wt, "m.txt", size=MiB, date="2026-01-10")
        git(alpha, "merge", "-q", "--ff-only", "merged-feature")
        git(alpha, "worktree", "add", "-q", "-b", "open-feature", str(alpha / ".claude" / "worktrees" / "open"))
        wt2 = alpha / ".claude" / "worktrees" / "open"
        commit(wt2, "o.txt", size=3 * MiB, date="2026-01-15")
        beta = d / "beta"
        git(beta, "worktree", "add", "-q", "-b", "small", str(beta / ".claude" / "worktrees" / "small"))
        commit(beta / ".claude" / "worktrees" / "small", "s.txt", size=MiB // 2, date="2026-01-12")
        self.manifest.write_text(
            "projects:\n  alpha:\n    path: alpha\n    tags: [internal, active]\n"
            "  beta:\n    path: beta   # a comment\n    tags: [internal]\n"
            "  gamma:\n    path: gamma\n    tags: [upstream]\n")

    def write_fixtures(self):
        (self.stubs / "fixtures.json").write_text(json.dumps(self.fixtures))

    # ---- running it ---------------------------------------------------------------------------
    def env(self, **over):
        path = f"{self.stubs}{os.pathsep}{os.environ['PATH']}"
        e = {"PATH": path, "HOME": str(self.home), "XDG_STATE_HOME": str(self.state / "xdg"),
             "DA_STUB_DIR": str(self.stubs), "DA_REAL_GIT": self.real_git, "DA_REAL_DU": self.real_du,
             "FLEET_RECORD": str(self.manifest), "DISK_AUDIT_SNAPPER_CONFIGS": str(self.snapper_cfg),
             "DISK_AUDIT_PACMAN_CACHE": str(self.pacman), "DISK_AUDIT_FAKE_INODES": str(self.root / "inodes.json"),
             "DISK_AUDIT_PLATFORM": "linux", "DISK_AUDIT_DIR": str(self.state / "records"),
             "DISK_AUDIT_NOW": "2026-11-29T12:00:00", "GIT_CONFIG_GLOBAL": os.devnull,
             "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C.UTF-8"}
        for k, v in over.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = str(v)
        return e

    def run(self, *args, cwd=None, **over):
        self.write_fixtures()
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True,
                              cwd=str(cwd or self.root), env=self.env(**over))

    def calls(self):
        p = self.stubs / "calls.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def clear_calls(self):
        (self.stubs / "calls.jsonl").unlink(missing_ok=True)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("da").resolve())


@pytest.fixture(scope="module")
def rep(world):
    world.clear_calls()
    r = world.run("report", "--json", "--pin", str(world.home_mount / ".snapshots" / "9" / "snapshot"))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def text(world):
    r = world.run("report")
    assert r.returncode == 0, r.stderr
    return r.stdout


def cache(rep, name):
    return next(e for e in rep["caches"]["entries"] if e["name"] == name)


# ---- the interface -----------------------------------------------------------------------------
def test_help_teaches_the_terms(world):
    r = world.run("--help")
    assert r.returncode == 0
    h = r.stdout.lower()
    for term in ("subvolume", "snapper config", "cleanup algorithm", "pins", "upper bound", "compsize",
                 "npm cache verify", "uv cache prune", "never runs sudo", "disk_audit_keep_days",
                 "holders", "du -sk -x", "disk_audit_holder_timeout", "macos privacy-protected", "partly unreadable"):
        assert term in h, term


@pytest.mark.parametrize("args", [[], ["frobnicate"], ["report", "--nope"], ["history", "--days", "x"],
                                  ["record", "extra"]])
def test_usage_errors_exit_2(world, args):
    assert world.run(*args).returncode == 2


def test_report_sections_in_order(text):
    heads = ["== Filesystems ==", "== Layout ==", "== Snapshots ==", "== Caches ==", "== Worktrees ==",
             "== Holders ==", "== Root block =="]
    pos = [text.index(h) for h in heads]
    assert pos == sorted(pos)


# ---- filesystems and layout --------------------------------------------------------------------
def test_each_btrfs_filesystem_once_with_profiles(rep):
    fss = rep["filesystems"]
    btrfs = [f for f in fss if f["fstype"] == "btrfs"]
    assert len(btrfs) == 1                                   # two mounts of one device
    fs = btrfs[0]
    assert len(fs["mounts"]) == 2
    assert fs["size"] == 100 * GiB and fs["used"] == 50 * GiB
    assert fs["btrfs"]["data"]["profile"] == "single"
    assert fs["btrfs"]["metadata"]["profile"] == "DUP"
    assert abs(fs["btrfs"]["data"]["used"] - 416.03 * GiB) < 0.01 * GiB
    assert abs(fs["btrfs"]["metadata"]["total"] - 30 * GiB) < 0.01 * GiB
    assert "btrfs filesystem df" in fs["btrfs"]["method"]


def test_non_btrfs_local_filesystems_get_the_df_line_only(rep):
    ext = [f for f in rep["filesystems"] if f["fstype"] == "ext4"]
    assert {f["device"] for f in ext} == {"/dev/sda2", "/dev/sdb1"}
    assert all(f.get("btrfs") is None for f in ext)
    assert not any(f["fstype"] in ("proc", "tmpfs") for f in rep["filesystems"])


def test_layout_lists_nested_subvolumes_within_three_levels(rep, text, world):
    m = next(x for x in rep["layout"]["mounts"] if x["mount"] == str(world.home_mount))
    assert m["subvol"] == "/@home" and m["config"] == "home"
    nested = set(m["nested"])
    assert str(world.home / ".npm") in nested                       # two levels down
    assert str(world.home / "proj" / "vendor") in nested            # three levels down
    assert str(world.home / "d1" / "d2" / "d3") not in nested       # four levels down: missed by design
    assert rep["layout"]["depth"] == 3
    assert "within 3 levels" in text and "btrfs subvolume list" in text


# ---- snapshots ---------------------------------------------------------------------------------
def test_blank_cleanup_snapshots_are_flagged(rep, text):
    home = next(c for c in rep["snapshots"]["configs"] if c["config"] == "home")
    assert [s["number"] for s in home["blank_cleanup"]] == [2]       # not #0 (current), not #1 or #3
    assert home["count"] == 3
    assert home["oldest"] == {"number": 1, "date": "2026-09-01 08:48:05"}
    assert home["retention"]["TIMELINE_LIMIT_HOURLY"] == "24"
    assert home["retention"]["NUMBER_LIMIT"] == "50"
    flagged = [ln for ln in text.splitlines() if "FLAG" in ln]
    assert len(flagged) == 1 and "#2" in flagged[0] and "before the big upgrade" in flagged[0]


def test_unlistable_config_is_named_and_flag_free(rep, text):
    data = next(c for c in rep["snapshots"]["configs"] if c["config"] == "data")
    assert data["listable"] is False and data["count"] is None and data["blank_cleanup"] == []
    assert "data" in text and "cannot list" in text
    assert data["retention"]["TIMELINE_LIMIT_HOURLY"] == "5"


# ---- caches ------------------------------------------------------------------------------------
def test_cache_sizes_come_from_du(rep, world):
    uv = cache(rep, "uv")
    assert 5 * MiB <= uv["bytes"] < 5.1 * MiB and "du" in uv["method"]
    assert cache(rep, "pacman packages")["bytes"] >= MiB
    assert "nx" not in {e["name"] for e in rep["caches"]["entries"]}      # absent: not listed


def test_cache_held_by_snapshot_only_when_not_its_own_subvolume(rep, world):
    uv = cache(rep, "uv")
    assert uv["held_by_snapshot"] is True and uv["config"] == "home"
    npm = cache(rep, "npm")
    assert npm["held_by_snapshot"] is False and npm["config"] is None   # a subvolume of its own
    pacman = cache(rep, "pacman packages")
    assert pacman["held_by_snapshot"] is True and pacman["config"] == "data"


def test_five_largest_cache_children(rep):
    names = [c["name"] for c in rep["caches"]["cache_children"]]
    assert names == ["child1", "child2", "child3", "child4", "uv"]


def test_stale_and_uv_figures_and_what_is_not_run(rep, text):
    s = rep["caches"]["stale"]
    assert s["pacman_old_versions"]["candidates"] == 1031
    assert abs(s["pacman_old_versions"]["bytes"] - 6.82 * GiB) < 0.01 * GiB
    assert s["pacman_uninstalled"]["candidates"] == 34
    assert abs(s["pacman_uninstalled"]["bytes"] - 320.13 * MiB) < 0.01 * MiB
    assert rep["caches"]["uv_cache_size"]["bytes"] == 13522644992
    assert "paccache -d -u -k0" in text
    assert "Not run" in text and "npm cache verify" in text and "uv cache prune" in text


# ---- worktrees ---------------------------------------------------------------------------------
def test_worktree_merged_flag(rep):
    alpha = next(r for r in rep["worktrees"]["repositories"] if r["name"] == "alpha")
    by = {Path(w["path"]).name: w for w in alpha["worktrees"]}
    assert by["merged"]["merged"] is True and by["merged"]["branch"] == "merged-feature"
    assert by["open"]["merged"] is False and by["open"]["branch"] == "open-feature"
    assert by["open"]["last_commit"] == "2026-01-15" and by["merged"]["last_commit"] == "2026-01-10"
    assert alpha["default_branch"] == "main"


def test_worktrees_grouped_largest_first_with_totals(rep):
    repos = rep["worktrees"]["repositories"]
    assert [r["name"] for r in repos] == ["alpha", "beta"]           # gamma is tagged upstream
    alpha = repos[0]
    assert [Path(w["path"]).name for w in alpha["worktrees"]] == ["open", "merged"]
    assert alpha["total"] == sum(w["bytes"] for w in alpha["worktrees"])
    assert alpha["total"] > repos[1]["total"] > 0.5 * MiB


def test_manifest_lookup_order(world, tmp_path):
    other = tmp_path / "up" / "work"
    other.mkdir(parents=True)
    # nearest mani file above the working directory
    (tmp_path / "up" / "mani.yaml").write_text(
        f"projects:\n  only:\n    path: {world.devel / 'beta'}\n    tags: [x]\n")
    r = world.run("report", "--json", cwd=other, FLEET_RECORD=None)
    assert [x["name"] for x in json.loads(r.stdout)["worktrees"]["repositories"]] == ["only"]
    # FLEET_RECORD wins over it
    r = world.run("report", "--json", cwd=other, FLEET_RECORD=world.manifest)
    assert [x["name"] for x in json.loads(r.stdout)["worktrees"]["repositories"]] == ["alpha", "beta"]
    # else ~/Devel/mani.yaml
    home = tmp_path / "h"
    (home / "Devel").mkdir(parents=True)
    shutil.copy(world.manifest, home / "Devel" / "mani.yaml")
    text = (home / "Devel" / "mani.yaml").read_text().replace("path: ", f"path: {world.devel}/")
    (home / "Devel" / "mani.yaml").write_text(text)
    bare = tmp_path / "nowhere"
    bare.mkdir()
    r = world.run("report", "--json", cwd=bare, FLEET_RECORD=None, HOME=home)
    assert [x["name"] for x in json.loads(r.stdout)["worktrees"]["repositories"]] == ["alpha", "beta"]
    # no manifest anywhere: a note, not a failure
    r = world.run("report", "--json", cwd=bare, FLEET_RECORD=None, HOME=tmp_path / "empty")
    assert r.returncode == 0 and json.loads(r.stdout)["worktrees"]["repositories"] == []


# ---- the root block ----------------------------------------------------------------------------
def test_root_block_names_unlistable_config(rep, text, world):
    block = [ln for ln in rep["root_block"] if not ln.startswith("#")]
    assert "sudo snapper --jsonout -c data list" in block
    fenced = text.split("== Root block ==")[1]
    assert fenced.count("```") == 2 and "sudo snapper --jsonout -c data list" in fenced


def test_root_block_has_usage_listing_and_pin_commands(rep, world):
    block = rep["root_block"]
    h = str(world.home_mount)
    assert f"sudo btrfs filesystem usage -T {h}" in block
    assert f"sudo btrfs subvolume list {h}" in block
    # the oldest listable snapshot of `home` is #1: union and live, to subtract
    live = f"sudo compsize -x {h}"
    union = f"sudo compsize -x {h} {h}/.snapshots/1/snapshot"
    assert live in block and union in block
    pinned = f"sudo compsize -x {h} {h}/.snapshots/9/snapshot"      # --pin PATH
    assert pinned in block


def test_root_block_pins_every_snapshot_of_each_config(rep, world):
    # The whole config's pin, for a config this user cannot list as well: the `.snapshots` glob is
    # readable by root only, so it is expanded by a root shell, with the live tree passed as $0.
    block = rep["root_block"]
    for live in (str(world.home_mount), str(world.data_mount)):
        assert f"sudo compsize -x {live}" in block
        assert f"sudo sh -c 'compsize -x \"$0\" \"$0\"/.snapshots/*/snapshot' {live}" in block


# ---- holders -----------------------------------------------------------------------------------
def fake_home(tmp_path, name="h"):
    """A scratch HOME with known sizes: big 3 MiB, small 1 MiB, a 2 MiB file, lesson-inbox 4 MiB."""
    h = tmp_path / name
    for d, mib in (("big", 3), ("small", 1), ("lesson-inbox", 4)):
        (h / d).mkdir(parents=True)
        (h / d / "blob").write_bytes(b"\0" * (mib * MiB))
    (h / "file.bin").write_bytes(b"\0" * (2 * MiB))
    (h / ".hidden").mkdir()
    (h / ".hidden" / "blob").write_bytes(b"\0" * (MiB // 2))
    return h


def holder_rows(rep, scope="home"):
    return {e["name"]: e for e in rep["holders"]["scopes"][scope]}


def holders_of(world, home, *extra, **over):
    r = world.run("report", "--json", *extra, HOME=home, **over)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_holders_sizes_each_depth_one_entry_of_home_largest_first(world, tmp_path):
    h = fake_home(tmp_path)
    rep = holders_of(world, h)
    rows = rep["holders"]["scopes"]["home"]
    sizes = {e["name"]: e["bytes"] for e in rows}
    for name, mib in (("~/lesson-inbox", 4), ("~/big", 3), ("~/file.bin", 2), ("~/small", 1)):
        assert mib * MiB <= sizes[name] < mib * MiB + 64 * 1024, name   # a directory adds its own blocks
    assert sizes["~/.hidden"] > 0                                         # hidden entries count
    assert [e["bytes"] for e in rows] == sorted((e["bytes"] for e in rows), reverse=True)
    assert [e["name"] for e in rows][:2] == ["~/lesson-inbox", "~/big"]
    assert {e["name"]: e["kind"] for e in rows}["~/file.bin"] == "file"
    assert rep["holders"]["method"] == "du -sk -x" and rep["holders"]["scopes"]["library"] is None
    assert rep["holders"]["not_sized"] == []


def test_holders_text_section_names_method_and_lists_entries(world, tmp_path):
    h = fake_home(tmp_path)
    t = world.run("report", HOME=h).stdout
    sec = t.split("== Holders ==")[1].split("== Root block ==")[0]
    assert "du -sk -x" in sec and "one filesystem" in sec and "300s limit per entry" in sec
    assert sec.index("~/lesson-inbox") < sec.index("~/big") < sec.index("~/file.bin") < sec.index("~/small")


def test_holders_are_in_the_record(world, tmp_path):
    h = fake_home(tmp_path)
    d = tmp_path / "rec"
    assert world.run("record", HOME=h, DISK_AUDIT_DIR=d).returncode == 0
    rec = json.loads((d / "2026-11-29.json").read_text())
    assert "~/lesson-inbox" in holder_rows(rec)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads an unreadable directory")
def test_unreadable_part_marks_the_entry_partly_unreadable_and_does_not_crash(world, tmp_path):
    h = fake_home(tmp_path)
    locked = h / "big" / "locked"
    locked.mkdir()
    (locked / "x").write_bytes(b"x")
    locked.chmod(0)
    try:
        rep = holders_of(world, h)
        text = world.run("report", HOME=h).stdout
    finally:
        locked.chmod(0o700)
    big = holder_rows(rep)["~/big"]
    assert big["partial"] is True and big["bytes"] >= 3 * MiB and big["error"]
    assert holder_rows(rep)["~/small"]["partial"] is False
    assert "partly unreadable" in text


def test_holder_that_hits_its_time_limit_is_reported_and_the_run_goes_on(world, tmp_path):
    h = fake_home(tmp_path)
    rep = holders_of(world, h, DISK_AUDIT_HOLDER_TIMEOUT="0.0001")
    rows = holder_rows(rep)
    assert rows and all(e["bytes"] is None and "timed out" in e["error"] for e in rows.values())
    t = world.run("report", HOME=h, DISK_AUDIT_HOLDER_TIMEOUT="0.0001").stdout
    assert "not sized  ~/big  (timed out after 0.0001s)" in t


def darwin_home(tmp_path):
    h = fake_home(tmp_path, "mac")
    for d in ("Desktop", "Documents", "Downloads", "Library/Mail", "Library/Messages", "Library/Safari",
              "Library/Containers/com.apple.Notes", "Library/Containers/org.example.App",
              "Library/Group Containers/group.org.example",
              "Library/Caches/thing", "Library/Application Support/other"):
        (h / d).mkdir(parents=True)
        (h / d / "blob").write_bytes(b"\0" * MiB)
    (h / "Library" / "Caches" / "thing" / "blob").write_bytes(b"\0" * (5 * MiB))
    return h


def test_darwin_never_reads_the_privacy_protected_folders(world, tmp_path):
    h = darwin_home(tmp_path)
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    protected = ("Desktop", "Documents", "Downloads", "Library/Mail", "Library/Messages",
                 "Library/Safari", "Library/Containers", "Library/Group Containers")
    touched = [a for c in world.calls() if c["cmd"] == "du" for a in c["args"] if not a.startswith("-")]
    assert touched                                                       # the shim saw the du calls
    for p in protected:
        assert not any(t == str(h / p) or t.startswith(str(h / p) + "/") for t in touched), p
    listed = {e["name"]: e["reason"] for e in rep["holders"]["not_sized"]}
    assert set(listed) == {f"~/{p}" for p in protected}
    assert set(listed.values()) == {"macOS privacy-protected"}
    home_names = set(holder_rows(rep))
    assert {"~/Desktop", "~/Documents", "~/Downloads", "~/Library"}.isdisjoint(home_names)
    assert "~/lesson-inbox" in home_names                                # not protected: sized
    t = world.run("report", HOME=h, DISK_AUDIT_PLATFORM="darwin").stdout
    assert "Not sized (macOS privacy-protected" in t
    assert "~/Desktop" in t.split("Not sized (macOS privacy-protected")[1]


def test_darwin_lists_library_entries_and_withholds_other_apps_data(world, tmp_path):
    h = darwin_home(tmp_path)
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    lib = holder_rows(rep, "library")
    assert [e["name"] for e in rep["holders"]["scopes"]["library"]][0] == "~/Library/Caches"
    assert 5 * MiB <= lib["~/Library/Caches"]["bytes"] < 6 * MiB
    assert MiB <= lib["~/Library/Application Support"]["bytes"] < 2 * MiB
    assert {"~/Library/Mail", "~/Library/Messages", "~/Library/Safari", "~/Library/Containers",
            "~/Library/Group Containers"}.isdisjoint(lib)


# Folders macOS guards beyond the first list (Apple's privacy categories: Photos, media library, file
# providers, contacts, calendars, home data, device backups). Each is a depth-1 entry of $HOME or
# ~/Library, or sits below ~/Library/Application Support, which du would walk through.
GUARDED_DEPTH_ONE = ("Music", "Pictures", "Movies", ".Trash", "Library/Photos", "Library/Mobile Documents",
                     "Library/CloudStorage", "Library/Calendars", "Library/HomeKit")
GUARDED_BELOW = ("Library/Application Support/AddressBook", "Library/Application Support/MobileSync")


def guarded_home(tmp_path):
    h = darwin_home(tmp_path)
    for d in GUARDED_DEPTH_ONE + GUARDED_BELOW:
        (h / d / "inner").mkdir(parents=True)
        (h / d / "inner" / "blob").write_bytes(b"\0" * MiB)
    return h


def du_operands(world):
    return [a for c in world.calls() if c["cmd"] == "du" for a in c["args"] if not a.startswith("-")]


def reads(operands, path):
    """True when some du operand is the path, below it, or above it (a walk of a parent reaches it)."""
    p = str(path)
    return any(o == p or o.startswith(p + "/") or p.startswith(o.rstrip("/") + "/") for o in operands)


def git_operands(world):
    """The directory of each git call (every call the tool makes is `git -C <dir> ...`)."""
    return [c["args"][1] for c in world.calls() if c["cmd"] == "git" and c["args"][:1] == ["-C"]]


def load_tool():
    loader = importlib.machinery.SourceFileLoader("disk_audit_inproc", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def os_touches(world, monkeypatch, home, *args, **over):
    """The paths a run opens, lists or stats that lie in, or through a link into, a guarded folder.

    The tool runs in this process with the file-system calls it makes wrapped to record their path
    argument, because a `du` stub sees only the programs it starts, not the tool's own reads. Calls that
    follow a final link (stat, listdir, scandir, open) are resolved in full; lstat and readlink only
    through the parent. A path is guarded when, with case folded, it or its resolved form is a guarded
    folder or below one: the strict reading, in which even a stat of the folder itself counts."""
    world.write_fixtures()
    env = world.env(HOME=home, **over)
    for k in list(os.environ):
        monkeypatch.delenv(k)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = load_tool()
    log, real, real_open = [], {n: getattr(os, n) for n in ("stat", "lstat", "listdir", "scandir", "readlink")}, builtins.open

    def wrap(name, orig):
        def w(*a, **k):
            path = a[0] if a else k.get("path")
            if isinstance(path, (str, bytes, os.PathLike)):
                log.append((name, os.path.join(os.getcwd(), os.fsdecode(path))))
            return orig(*a, **k)
        return w
    with monkeypatch.context() as m:
        m.chdir(world.root)
        for n, f in real.items():
            m.setattr(os, n, wrap(n, f))
        m.setattr(builtins, "open", wrap("open", real_open))
        with contextlib.redirect_stdout(io.StringIO()):
            assert mod.main(list(args)) == 0
    roots = {str(base / rel).casefold() for base in (Path(home), Path(home).resolve())
             for rel in mod.MACOS_PROTECTED}

    def inside(p):
        return any(p.casefold() == r or p.casefold().startswith(r + "/") for r in roots)
    out = []
    for name, p in log:
        p = os.path.normpath(p)
        follows = name in ("stat", "listdir", "scandir", "open")
        resolved = os.path.realpath(p) if follows else os.path.join(os.path.realpath(os.path.dirname(p)),
                                                                      os.path.basename(p))
        if inside(p) or inside(resolved):
            out.append((name, p))
    return out


def test_darwin_does_not_open_the_other_guarded_depth_one_folders(world, tmp_path):
    h = guarded_home(tmp_path)
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    touched = du_operands(world)
    assert touched
    for p in GUARDED_DEPTH_ONE:
        assert not any(t == str(h / p) or t.startswith(str(h / p) + "/") for t in touched), p
    listed = {e["name"] for e in rep["holders"]["not_sized"]}
    assert {f"~/{p}" for p in GUARDED_DEPTH_ONE} <= listed


def test_darwin_does_not_walk_a_parent_into_a_guarded_folder(world, tmp_path):
    h = guarded_home(tmp_path)
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    touched = du_operands(world)
    for p in GUARDED_BELOW:
        assert not any(t == str(h / p) or t.startswith(str(h / p) + "/") for t in touched), p
    support = str(h / "Library" / "Application Support")
    assert support not in touched                                    # the parent is not one du call
    row = holder_rows(rep, "library")["~/Library/Application Support"]
    assert MiB <= row["bytes"] < 2 * MiB                              # only its unguarded child was read
    assert sorted(row["excluded"]) == sorted(f"~/{p}" for p in GUARDED_BELOW)
    listed = {e["name"] for e in rep["holders"]["not_sized"]}
    assert {f"~/{p}" for p in GUARDED_BELOW} <= listed


def test_text_says_a_total_leaves_out_the_guarded_folders_inside_it(world, tmp_path):
    h = guarded_home(tmp_path)
    t = world.run("report", HOME=h, DISK_AUDIT_PLATFORM="darwin").stdout
    line = next(ln for ln in t.splitlines() if "~/Library/Application Support" in ln and "excludes" in ln)
    assert "~/Library/Application Support/AddressBook" in line and "MiB" in line
    assert "~/Music" in t.split("Not sized (macOS privacy-protected")[1]


def test_record_opens_no_guarded_folder_either(world, tmp_path):
    h = guarded_home(tmp_path)
    world.clear_calls()
    assert world.run("record", HOME=h, DISK_AUDIT_PLATFORM="darwin", DISK_AUDIT_DIR=tmp_path / "rec").returncode == 0
    touched = du_operands(world)
    for p in GUARDED_DEPTH_ONE + GUARDED_BELOW:
        assert not reads(touched, h / p), p
    rec = json.loads((tmp_path / "rec" / "2026-11-29.json").read_text())
    assert f"~/{GUARDED_DEPTH_ONE[0]}" in {e["name"] for e in rec["holders"]["not_sized"]}
    world.clear_calls()
    assert world.run("history", HOME=h, DISK_AUDIT_PLATFORM="darwin", DISK_AUDIT_DIR=tmp_path / "rec").returncode == 0
    assert [c for c in world.calls() if c["cmd"] == "du"] == []      # history reads records, never the disk


def test_caches_do_not_walk_into_a_guarded_folder(world, tmp_path):
    # a cache directory that is itself a parent of guarded folders: its children are sized one by one
    h = guarded_home(tmp_path)
    (h / "Library" / "uv").mkdir()
    (h / "Library" / "uv" / "blob").write_bytes(b"\0" * MiB)
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin", XDG_CACHE_HOME=h / "Library")
    touched = du_operands(world)
    for p in ("Library/Mail", "Library/Photos", "Library/Mobile Documents", "Library/CloudStorage"):
        assert not reads(touched, h / p), p
    assert any("not measured" in n and "macOS privacy-protected" in n for n in rep["notes"])


def test_a_worktree_inside_a_guarded_folder_is_not_measured(world, tmp_path):
    h = guarded_home(tmp_path)
    repo = tmp_path / "code" / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "base.txt", date="2026-01-01")
    git(repo, "worktree", "add", "-q", "-b", "wt", str(h / "Documents" / "wt"))
    manifest = tmp_path / "mani.yaml"
    manifest.write_text(f"projects:\n  repo:\n    path: {repo}\n")
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin", FLEET_RECORD=manifest)
    assert not reads(du_operands(world), h / "Documents")
    assert not reads(git_operands(world), h / "Documents")             # git is a program that opens it too
    assert any("not measured" in n and "~/Documents/wt" in n for n in rep["notes"])
    assert rep["worktrees"]["repositories"][0]["worktrees"][0]["bytes"] == 0


def test_a_repository_inside_a_guarded_folder_runs_no_git(world, tmp_path, monkeypatch):
    h = guarded_home(tmp_path)
    repo = h / "Documents" / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "base.txt", date="2026-01-01")
    git(repo, "worktree", "add", "-q", "-b", "wt", str(h / "Pictures" / "wt"))
    manifest = tmp_path / "mani.yaml"
    manifest.write_text(f"projects:\n  repo:\n    path: {repo}\n")
    world.clear_calls()
    touched = os_touches(world, monkeypatch, h, "report", DISK_AUDIT_PLATFORM="darwin", FLEET_RECORD=manifest)
    assert git_operands(world) == []
    assert touched == []
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin", FLEET_RECORD=manifest)
    assert any("not measured" in n and "~/Documents/repo" in n for n in rep["notes"])
    assert rep["worktrees"]["repositories"] == []


def test_a_cache_home_that_links_into_a_guarded_folder_is_never_opened(world, tmp_path, monkeypatch):
    h = guarded_home(tmp_path)
    (h / "cachelink").symlink_to(h / "Documents")
    world.clear_calls()
    touched = os_touches(world, monkeypatch, h, "report", DISK_AUDIT_PLATFORM="darwin",
                         XDG_CACHE_HOME=h / "cachelink")
    assert touched == []
    assert [c for c in world.calls() if c["cmd"] == "uv"] == []        # uv's cache is under the link


def test_uv_cache_size_is_not_run_when_uvs_cache_is_guarded(world, tmp_path, monkeypatch):
    h = guarded_home(tmp_path)
    world.clear_calls()
    touched = os_touches(world, monkeypatch, h, "report", DISK_AUDIT_PLATFORM="darwin",
                         UV_CACHE_DIR=h / "Documents" / "uv-cache")
    assert [c for c in world.calls() if c["cmd"] == "uv"] == []
    assert touched == []
    world.clear_calls()
    holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")                  # control: the default cache is read
    assert [c["args"] for c in world.calls() if c["cmd"] == "uv"] == [["cache", "size"]]


def test_a_guarded_path_is_decided_before_anything_touches_it(world, tmp_path, monkeypatch):
    h = guarded_home(tmp_path)
    (h / "lnk").symlink_to(h / "Pictures")                              # a link into a guarded folder
    world.clear_calls()
    touched = os_touches(world, monkeypatch, h, "report", DISK_AUDIT_PLATFORM="darwin",
                         DISK_AUDIT_PACMAN_CACHE=h / "Documents" / "pkg", GOMODCACHE=h / "Music" / "gomod")
    assert touched == []
    assert not reads(du_operands(world), h / "Pictures")


def test_the_guard_on_macos_ignores_case_and_on_linux_does_not(world, tmp_path):
    h = darwin_home(tmp_path)
    # Every name differs in case from a guarded folder and from everything darwin_home makes: on a Mac's own
    # case-insensitive disk `documents` would be the existing Documents, not a second folder.
    spelled = ("pictures", "MUSIC", "Library/mobile documents", "Library/Application Support/addressbook")
    for d in spelled:
        (h / d / "inner").mkdir(parents=True)
        (h / d / "inner" / "blob").write_bytes(b"\0" * MiB)
    world.clear_calls()
    rep = holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    touched = du_operands(world)
    for d in spelled:
        assert not reads(touched, h / d), d
    listed = {e["name"] for e in rep["holders"]["not_sized"]}
    assert {"~/pictures", "~/MUSIC", "~/Library/mobile documents"} <= listed
    world.clear_calls()
    holders_of(world, h)                                                  # linux: another name, so it is read
    assert reads(du_operands(world), h / "pictures") and reads(du_operands(world), h / "MUSIC")


def test_record_and_history_do_not_use_a_guarded_state_directory(world, tmp_path):
    h = guarded_home(tmp_path)
    rec = h / "Documents" / "rec"
    for verb in ("record", "history"):
        r = world.run(verb, HOME=h, DISK_AUDIT_PLATFORM="darwin", DISK_AUDIT_DIR=rec)
        assert r.returncode == 1 and "privacy-protected" in r.stderr, (verb, r.stderr)
    assert not rec.exists()


def test_linux_does_not_list_library_or_withhold_anything(world, tmp_path):
    h = darwin_home(tmp_path)
    rep = holders_of(world, h)                                            # platform linux
    names = holder_rows(rep)
    assert "~/Desktop" in names and "~/Library" in names and rep["holders"]["not_sized"] == []


def test_holders_leave_no_forbidden_du_call(world, tmp_path):
    h = darwin_home(tmp_path)
    world.clear_calls()
    holders_of(world, h, DISK_AUDIT_PLATFORM="darwin")
    du_calls = [c for c in world.calls() if c["cmd"] == "du"]
    assert du_calls and all(forbidden(c) is None for c in du_calls)
    assert all(c["args"][:2] == ["-sk", "-x"] for c in du_calls if c["args"][-1].startswith(str(h)))


# ---- never changes anything --------------------------------------------------------------------
def test_forbidden_predicate_can_fail():
    bad = [("sudo", ["btrfs", "filesystem", "usage", "/"]), ("npm", ["cache", "verify"]),
           ("uv", ["cache", "prune"]), ("paccache", ["-r"]), ("paccache", ["-d", "-r"]),
           ("paccache", ["-m"]), ("snapper", ["-c", "home", "delete", "3"]),
           ("snapper", ["-c", "home", "modify", "-c", "number", "3"]), ("btrfs", ["subvolume", "delete", "x"]),
           ("du", ["-sk", "-L", "x"]), ("du", ["-a", "x"]), ("git", ["worktree", "remove", "x"]), ("git", ["-C", "x", "branch", "-D", "y"]),
           ("git", ["init", "-q", "--bare", "--template=", "/home/x/repo"]),
           ("git", ["init", "-q", "/run/user/1/repo-read.a/git"]), ("git", ["fetch"]), ("git", ["update-ref", "x"]),
           ("compsize", ["-x", "/"])]
    for cmd, args in bad:
        assert forbidden({"cmd": cmd, "args": args}), (cmd, args)
    for cmd, args in [("uv", ["cache", "size"]), ("paccache", ["-d"]), ("paccache", ["-d", "-u", "-k0"]),
                      ("snapper", ["--jsonout", "-c", "home", "list"]), ("btrfs", ["filesystem", "df", "/"]),
                      ("du", ["-sk", "-x", "x"]), ("du", ["-sk", "x"]),
                      ("git", ["-C", "x", "worktree", "list", "--porcelain"])]:
        assert forbidden({"cmd": cmd, "args": args}) is None, (cmd, args)


def test_no_forbidden_command_is_ever_run(world, rep):
    world.clear_calls()
    for args in (["report"], ["report", "--json"], ["record"], ["history"]):
        assert world.run(*args).returncode == 0
    calls = world.calls()
    assert {c["cmd"] for c in calls} >= {"findmnt", "df", "btrfs", "snapper", "paccache", "uv", "git"}
    problems = [(c, forbidden(c)) for c in calls if forbidden(c)]
    assert problems == []
    assert [c for c in calls if not c["matched"]] == []       # every call was one the fixtures know


# ---- macOS -------------------------------------------------------------------------------------
def test_darwin_skips_btrfs_and_snapper_and_keeps_the_rest(world):
    world.clear_calls()
    r = world.run("report", "--json", DISK_AUDIT_PLATFORM="darwin")
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["platform"] == "darwin"
    assert "do not apply" in " ".join(out["notes"])
    assert {c["cmd"] for c in world.calls()}.isdisjoint({"snapper", "btrfs", "findmnt"})
    assert out["worktrees"]["repositories"] and out["caches"]["entries"]
    t = world.run("report", DISK_AUDIT_PLATFORM="darwin").stdout
    assert t.count("do not apply") >= 1


# ---- record ------------------------------------------------------------------------------------
def test_record_writes_the_days_report_and_replaces_it(world, tmp_path):
    d = tmp_path / "rec"
    assert world.run("record", DISK_AUDIT_DIR=d).returncode == 0
    f = d / "2026-11-29.json"
    first = json.loads(f.read_text())
    assert first["filesystems"] and first["generated"].startswith("2026-11-29")
    (world.home / ".cache" / "uv" / "extra").write_bytes(b"\0" * MiB)
    assert world.run("record", DISK_AUDIT_DIR=d).returncode == 0
    second = json.loads(f.read_text())
    (world.home / ".cache" / "uv" / "extra").unlink()
    assert sorted(p.name for p in d.iterdir()) == ["2026-11-29.json"]
    assert cache_bytes(second, "uv") > cache_bytes(first, "uv")


def cache_bytes(report, name):
    return next(e for e in report["caches"]["entries"] if e["name"] == name)["bytes"]


def test_record_default_directory_follows_xdg_state_home(world, tmp_path):
    r = world.run("record", DISK_AUDIT_DIR=None, XDG_STATE_HOME=tmp_path / "xs")
    assert r.returncode == 0 and (tmp_path / "xs" / "disk-audit" / "2026-11-29.json").is_file()


def test_record_failure_leaves_no_partial_file(world, tmp_path):
    d = tmp_path / "rec"
    d.mkdir()
    f = d / "2026-11-29.json"
    f.write_text('{"old": true}')
    ancient = d / "2020-01-01.json"
    ancient.write_text("{}")
    r = world.run("record", DISK_AUDIT_DIR=d, DISK_AUDIT_DIE_MID_WRITE="1")
    assert r.returncode == 1
    assert f.read_text() == '{"old": true}'                   # the reader still sees a whole file
    assert sorted(p.name for p in d.iterdir()) == ["2020-01-01.json", "2026-11-29.json"]   # no temp left
    assert ancient.exists()                                    # nothing pruned after a failed write


def test_record_prunes_only_after_success_and_by_age(world, tmp_path):
    d = tmp_path / "rec"
    d.mkdir()
    for name in ("2025-10-01.json", "2025-11-01.json", "notes.txt"):   # 424 and 393 days before the run
        (d / name).write_text("{}")
    assert world.run("record", DISK_AUDIT_DIR=d).returncode == 0
    assert sorted(p.name for p in d.iterdir()) == ["2025-11-01.json", "2026-11-29.json", "notes.txt"]
    assert world.run("record", DISK_AUDIT_DIR=d, DISK_AUDIT_KEEP_DAYS="10").returncode == 0
    assert sorted(p.name for p in d.iterdir()) == ["2026-11-29.json", "notes.txt"]


def test_record_into_an_unwritable_place_exits_1(world, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert world.run("record", DISK_AUDIT_DIR=blocker / "sub").returncode == 1


# ---- history -----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def recorded(world, tmp_path_factory):
    """Five daily records whose filesystem use is 10, 20, 30, 40, 50 GiB."""
    d = tmp_path_factory.mktemp("hist")
    for day, used in (("2026-11-08", 10), ("2026-11-15", 20), ("2026-11-21", 30), ("2026-11-22", 40),
                      ("2026-11-29", 50)):
        world.df(world.home_mount, 100, used)
        r = world.run("record", DISK_AUDIT_DIR=d, DISK_AUDIT_NOW=f"{day}T03:00:00")
        assert r.returncode == 0, r.stderr
    world.df(world.home_mount, 100, 50)
    return d


def test_history_picks_record_nearest_n_days_before_newest(world, recorded):
    def compared(*args):
        r = world.run("history", *args, DISK_AUDIT_DIR=recorded)
        assert r.returncode == 0, r.stderr
        return r.stdout
    out = compared()                                           # 7 days before 11-29 is 11-22
    assert "2026-11-22 -> 2026-11-29" in out and "+10.0 GiB" in out
    out = compared("--days", "3")                              # target 11-26: 11-22 (4 off) beats 11-21
    assert "2026-11-22 -> 2026-11-29" in out
    out = compared("--days", "10")                             # target 11-19: 11-21 (2 off) beats 11-15
    assert "2026-11-21 -> 2026-11-29" in out and "+20.0 GiB" in out
    out = compared("--days", "400")                            # nothing earlier than the oldest: the oldest
    assert "2026-11-08 -> 2026-11-29" in out and "+40.0 GiB" in out


def test_history_reports_each_kind_of_change(world, recorded):
    out = world.run("history", DISK_AUDIT_DIR=recorded).stdout
    for head in ("Filesystems", "Caches", "Worktrees", "Snapshots"):
        assert f"== {head} ==" in out


def test_history_with_fewer_than_two_records_says_so_and_exits_0(world, tmp_path):
    d = tmp_path / "one"
    r = world.run("history", DISK_AUDIT_DIR=d)
    assert r.returncode == 0 and "fewer than two records" in r.stdout
    assert world.run("record", DISK_AUDIT_DIR=d).returncode == 0
    r = world.run("history", DISK_AUDIT_DIR=d)
    assert r.returncode == 0 and "fewer than two records" in r.stdout


def write_record(d, day, holders, scopes_library=None):
    rows = [{"name": n, "bytes": b, "partial": False, "error": None, "kind": "dir", "path": "/x", "scope": "home"}
            for n, b in holders.items()]
    rec = {"version": 1, "generated": f"{day}T03:00:00", "filesystems": [], "caches": {"entries": []},
           "worktrees": {"repositories": []}, "snapshots": None,
           "holders": {"method": "du -sk -x", "scopes": {"home": rows, "library": scopes_library}}}
    Path(d).mkdir(parents=True, exist_ok=True)
    (Path(d) / f"{day}.json").write_text(json.dumps(rec))


def test_history_names_holder_growth_largest_first_with_new_and_gone(world, tmp_path):
    d = tmp_path / "hh"
    write_record(d, "2026-11-22", {"~/a": 10 * GiB, "~/b": 5 * GiB, "~/gone": 2 * GiB, "~/same": GiB, "~/shrank": 9 * GiB})
    write_record(d, "2026-11-29", {"~/a": 12 * GiB, "~/b": 25 * GiB, "~/new": 6 * GiB, "~/same": GiB, "~/shrank": 3 * GiB})
    r = world.run("history", DISK_AUDIT_DIR=d)
    assert r.returncode == 0, r.stderr
    sec = r.stdout.split("== Holders ==")[1]
    order = [sec.index(x) for x in ("~/b:", "~/new:", "~/a:", "~/same", "~/gone:", "~/shrank:")[:3]]
    assert order == sorted(order)                                         # +20, +6, +2
    assert "~/b: 5.0 GiB -> 25.0 GiB (+20.0 GiB)" in sec
    assert "~/new: new, 6.0 GiB" in sec and "~/gone: gone, was 2.0 GiB" in sec
    assert sec.index("~/a:") < sec.index("~/gone:") < sec.index("~/shrank:")   # growth first, losses last
    assert "~/same" not in sec


def test_history_does_not_call_a_holder_gone_when_it_was_only_not_sized(world, tmp_path):
    d = tmp_path / "hu"
    write_record(d, "2026-11-22", {"~/a": GiB})
    write_record(d, "2026-11-29", {"~/b": GiB})
    rec = json.loads((d / "2026-11-29.json").read_text())
    rec["holders"]["scopes"]["home"].append({"name": "~/a", "bytes": None, "error": "timed out"})
    (d / "2026-11-29.json").write_text(json.dumps(rec))
    sec = world.run("history", DISK_AUDIT_DIR=d).stdout.split("== Holders ==")[1]
    assert "~/a: gone" not in sec and "not compared (not sized in one of the two records): ~/a" in sec
    assert "~/b: new" in sec


def test_history_says_when_an_older_record_predates_holders(world, tmp_path):
    d = tmp_path / "ho"
    write_record(d, "2026-11-22", {"~/a": GiB})
    old = json.loads((d / "2026-11-22.json").read_text())
    del old["holders"]
    (d / "2026-11-22.json").write_text(json.dumps(old))
    write_record(d, "2026-11-29", {"~/a": 2 * GiB})
    r = world.run("history", DISK_AUDIT_DIR=d)
    assert r.returncode == 0 and "not compared: the 2026-11-22 record has no holders section" in r.stdout


# ---- a flag does not change the exit status -----------------------------------------------------
def test_a_flag_leaves_exit_status_0(world, text):
    assert "FLAG" in text
    assert world.run("report").returncode == 0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
