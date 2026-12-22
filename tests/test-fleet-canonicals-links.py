#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests that `stage`, `handoff --set` and `place` of `fleet-canonicals` follow no symbolic link that
another session could have planted under the state folder or at a handoff's name.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-links.py
 or: uv run --script tests/test-fleet-canonicals-links.py [-k <pattern>]

Every link, its target and everything a case writes is inside one folder under $TMPDIR, removed when the
case ends. The tool runs as a process; the cases that plant a link after the tool's first look at a path
load it and run `main` in this process instead. FLEET_CANONICALS_TOOL points the suite at a modified copy.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "private_dot_local" / "bin"
TOOL = Path(os.environ.get("FLEET_CANONICALS_TOOL") or BIN / "executable_fleet-canonicals")

OLD = "2026-09-01-0900-alpha-canonical-park.md"
NEW = "2026-09-27-1200-alpha-canonical-park.md"
BETA = "2026-09-27-1200-beta-canonical-park.md"
STAMP = "2026-09-27-1400"
STAGED_AS = "%s-alpha-canonical-park.md" % STAMP
SECRET = "text from outside the folders\n"


def document(supersedes=""):
    body = "# Park\n\n"
    if supersedes:
        body += "**Parked.** Supersedes `%s`.\n" % supersedes
    return (body + "**What follows this park: (1) refresh now.**\n"
            "\n## First part\nbody\n\n## Second part\nbody\n")


class World:
    """One fixture: a notes repository with a handoffs folder, a state folder, and a folder `out` that
    holds what a planted link points at."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.repo = root / "notes"
        self.search = self.repo / "program"
        self.dest = self.search / "handoffs"
        self.state = root / "state"
        self.staging = self.state / "handoff-staging"
        self.stubs = self.state / "stub-handoffs"
        self.out = root / "out"
        for d in (self.dest, self.staging, self.out, root / "home", root / "nohooks"):
            d.mkdir(parents=True)
        (self.dest / OLD).write_text("# old\n")
        (root / "roster").write_text("alpha-canonical\nbeta-canonical\n")
        (root / "forms.json").write_text(json.dumps(
            {"forms": {"handoff": {"parts": ["First part", "Second part"], "max_lines": 20}}}))
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(root / "home"), "TMPDIR": str(root),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "FLEET_STATE": str(self.state), "CANONICAL_ROSTER": str(root / "roster"),
            "FLEET_HANDOFFS_DIR": str(self.dest), "FLEET_HANDOFFS_SEARCH": str(self.search),
            "FLEET_PLACE_COMMIT": "true", "FLEET_CANONICALS_CONFIG": str(root / "no-config"),
            "HANDING_OVER_WORK_FORMS": str(root / "forms.json"), "FLEET_STAGE_STAMP": STAMP,
        }
        self.git("init", "-q")
        for k, v in (("user.name", "test"), ("user.email", "test@example.invalid"),
                     ("commit.gpgsign", "false"), ("core.hooksPath", str(root / "nohooks"))):
            self.git("config", k, v)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def git(self, *args) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def fc(self, *args):
        p = subprocess.run([str(TOOL), *args], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def commits(self) -> int:
        return int(self.git("rev-list", "--count", "HEAD"))

    def victim(self, name="victim", text=SECRET) -> Path:
        p = self.out / name
        p.write_text(text)
        return p

    def pointer(self, seat="alpha-canonical") -> Path:
        return self.state / (seat + ".handoff")

    def staged(self, name=NEW, supersedes=OLD) -> Path:
        p = self.staging / name
        p.write_text(document(supersedes))
        return p

    def draft(self) -> Path:
        p = self.root / "draft.md"
        p.write_text(document())
        return p

    def link_folder(self, folder: Path) -> Path:
        """FOLDER's content moved into `out`, and a link to it left under its name."""
        moved = self.out / folder.name
        if folder.exists():
            folder.rename(moved)
        else:
            moved.mkdir()
        folder.symlink_to(moved)
        return moved

    def outside(self) -> dict:
        """Every file under `out` with its text."""
        return {str(p.relative_to(self.out)): p.read_text()
                for p in sorted(self.out.rglob("*")) if p.is_file()}


@pytest.fixture
def world():
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="fcl-", dir=os.environ.get("TMPDIR"))))
    try:
        yield World(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def refused(world, path, rc, output, before):
    assert rc != 0, "exits non-zero: %s" % output
    assert str(path) in output and "Nothing was written" in output and "link" in output, output
    assert world.outside() == before, "nothing outside was written: %s" % world.outside()


# ---- handoff --set ----------------------------------------------------------------------------------

def test_set_refuses_a_link_at_the_pointer(world):
    target = world.staged()
    world.pointer().symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(target))
    refused(world, world.pointer(), rc, o, before)


def test_set_refuses_a_dangling_link_at_the_pointer(world):
    target = world.staged()
    world.pointer().symlink_to(world.out / "not-there")
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(target))
    refused(world, world.pointer(), rc, o, {})


def test_set_refuses_a_link_at_the_file_it_names(world):
    world.staging.joinpath(NEW).symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.staging / NEW))
    refused(world, world.staging / NEW, rc, o, before)
    assert not world.pointer().exists()


def test_set_refuses_a_file_behind_a_linked_folder_of_the_state(world):
    world.staged()
    world.link_folder(world.staging)
    before = world.outside()
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.staging / NEW))
    refused(world, world.staging, rc, o, before)
    assert not world.pointer().exists()


# ---- stage ------------------------------------------------------------------------------------------

def stage(world, src):
    return world.fc("stage", "alpha-canonical", str(src))


def test_stage_refuses_a_link_at_the_pointer(world):
    world.pointer().symlink_to(world.victim(text=str(world.out / OLD) + "\n"))
    before = world.outside()
    rc, o = stage(world, world.draft())
    refused(world, world.pointer(), rc, o, before)
    assert not list(world.staging.iterdir()), "nothing was staged"


def test_stage_refuses_a_linked_staging_folder(world):
    world.link_folder(world.staging)
    rc, o = stage(world, world.draft())
    refused(world, world.staging, rc, o, {})
    assert not world.pointer().exists()


@pytest.mark.parametrize("exists", [False, True], ids=["dangling", "to-a-file"])
def test_stage_refuses_a_link_at_the_staged_name(world, exists):
    target = world.victim() if exists else world.out / "not-there"
    world.staging.joinpath(STAGED_AS).symlink_to(target)
    before = world.outside()
    rc, o = stage(world, world.draft())
    refused(world, world.staging / STAGED_AS, rc, o, before)
    assert not world.pointer().exists()


def test_stage_refuses_a_link_at_the_draft(world):
    src = world.root / "draft.md"
    src.symlink_to(world.victim(text=document()))
    before = world.outside()
    rc, o = stage(world, src)
    refused(world, src, rc, o, before)
    assert not list(world.staging.iterdir()), "nothing was published"


def test_stage_refuses_a_link_at_the_stage_lock(world):
    lock = world.state / "alpha-canonical.stage.lock"
    lock.symlink_to(world.victim())
    before = world.outside()
    rc, o = stage(world, world.draft())
    assert rc != 0 and str(lock) in o and "symlink" in o and "nothing was written" in o, o
    assert world.outside() == before and not list(world.staging.iterdir()), o


# ---- place ------------------------------------------------------------------------------------------

def nothing_placed(world, commits):
    assert world.commits() == commits, "nothing was committed"
    assert sorted(p.name for p in world.dest.iterdir() if not p.is_symlink()) == [OLD]


def test_place_refuses_a_link_at_a_staged_file(world):
    world.staging.joinpath(NEW).symlink_to(world.victim(text=document(OLD)))
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, world.staging / NEW, rc, o, before)
    nothing_placed(world, n)


def test_place_refuses_a_hard_link_at_a_staged_file(world):
    os.link(world.victim(text=document(OLD)), world.staging / NEW)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, world.staging / NEW, rc, o, before)
    nothing_placed(world, n)


@pytest.mark.parametrize("seat", ["alpha-canonical", "beta-canonical"])
def test_place_refuses_a_link_at_any_pointer(world, seat):
    world.staged()
    victim = world.victim(text=str(world.staging / NEW) + "\n# set-at 5\n")
    world.pointer(seat).symlink_to(victim)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, world.pointer(seat), rc, o, before)
    nothing_placed(world, n)


@pytest.mark.parametrize("name", ["handoff-staging", "stub-handoffs"])
def test_place_refuses_a_linked_folder_of_the_state(world, name):
    world.staged()
    folder = world.state / name
    world.link_folder(folder)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, folder, rc, o, before)
    nothing_placed(world, n)


def test_place_refuses_a_link_at_a_stub_handoff(world):
    world.staged()
    world.stubs.mkdir()
    stub = world.stubs / "2026-09-01-000000-alpha-canonical-stub.md"
    stub.symlink_to(world.victim())
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, stub, rc, o, before)
    nothing_placed(world, n)


@pytest.mark.parametrize("exists", [False, True], ids=["dangling", "to-a-file"])
def test_place_refuses_a_link_where_it_would_write_the_placed_copy(world, exists):
    world.staged()
    target = world.victim() if exists else world.out / "not-there"
    (world.dest / NEW).symlink_to(target)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, world.dest / NEW, rc, o, before)
    nothing_placed(world, n)


def test_place_refuses_a_link_in_the_searched_tree_under_a_staged_name(world):
    world.staged()
    (world.search / "archive").mkdir()
    (world.search / "archive" / NEW).symlink_to(world.victim())
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, world.search / "archive" / NEW, rc, o, before)
    nothing_placed(world, n)


def test_place_of_one_seat_passes_a_link_at_another_seats_staged_file(world):
    world.staged()
    world.staging.joinpath(BETA).symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc("place", "--seat", "alpha-canonical")
    assert rc == 0 and (world.dest / NEW).is_file() and world.outside() == before, o


# ---- what the human links on purpose still works ----------------------------------------------------

@pytest.mark.parametrize("which", ["state", "above-state", "handoffs"])
def test_a_folder_linked_by_the_setup_still_works(world, which):
    if which == "handoffs":
        (world.root / "handoffs-link").symlink_to(world.dest)
        world.env["FLEET_HANDOFFS_DIR"] = str(world.root / "handoffs-link")
        world.env["FLEET_PLACE_COMMIT"] = "false"      # git refuses to commit a path through such a link
    elif which == "above-state":
        (world.out / "real" / "state").mkdir(parents=True)
        (world.root / "via").symlink_to(world.out / "real")
        world.env["FLEET_STATE"] = str(world.root / "via" / "state")
    else:
        world.link_folder(world.state)
    rc, o = stage(world, world.draft())
    assert rc == 0, o
    rc, o = world.fc("place")
    assert rc == 0, o
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.dest / STAGED_AS))
    assert rc == 0, o


# ---- a link planted after the first look --------------------------------------------------------------

def load(world, monkeypatch):
    for k, v in world.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(world.root)
    monkeypatch.setattr(sys, "argv", [str(TOOL)])      # the tool looks for its queue beside itself
    loader = importlib.machinery.SourceFileLoader("fc_links_under_test", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def run(mod, capfd, *argv):
    try:
        rc = mod.main(list(argv))
    except SystemExit as e:
        rc = e.code
    out = capfd.readouterr()
    return rc, out.out + out.err


def unseen(mod, monkeypatch):
    """The first look finds nothing, as when the link is planted just after it."""
    assert hasattr(mod, "refuse_planted"), "the tool has no look for planted links"
    monkeypatch.setattr(mod, "refuse_planted", lambda *a, **k: None)


def test_a_link_planted_after_the_look_at_a_staged_file_is_not_read(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    unseen(mod, monkeypatch)
    world.staging.joinpath(NEW).symlink_to(world.victim(text=document(OLD)))
    before, n = world.outside(), world.commits()
    rc, o = run(mod, capfd, "place")
    assert rc != 0 and "NOT-PLACED" in o and "link" in o, o
    assert world.outside() == before
    nothing_placed(world, n)


def test_a_link_planted_after_the_look_at_the_placed_name_is_not_written_through(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    unseen(mod, monkeypatch)
    world.staged()
    victim = world.victim()
    real_read = mod.read_nofollow

    def plant_then_read(dfd, name, **kw):
        data = real_read(dfd, name, **kw)
        if name == NEW and not os.path.lexists(world.dest / NEW) and data[0] != SECRET.encode():
            (world.dest / NEW).symlink_to(victim)
        return data

    monkeypatch.setattr(mod, "read_nofollow", plant_then_read)
    rc, o = run(mod, capfd, "place")
    assert victim.read_text() == SECRET, "the link's target was written: %s" % o


@pytest.mark.parametrize("argv", [["stage", "alpha-canonical", "draft.md"],
                                  ["handoff", "alpha-canonical", "--set", "draft.md"]], ids=["stage", "set"])
def test_a_link_planted_after_the_look_at_the_pointer_is_not_written_through(world, monkeypatch, capfd, argv):
    mod = load(world, monkeypatch)
    unseen(mod, monkeypatch)
    world.draft()
    victim = world.victim()
    world.pointer().symlink_to(victim)
    rc, o = run(mod, capfd, *argv)
    assert rc != 0 and "link" in o and victim.read_text() == SECRET, o
    assert not list(world.staging.iterdir()), "stage took back what it wrote"


def test_a_staging_folder_swapped_for_a_link_after_the_look_is_not_written_into(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    unseen(mod, monkeypatch)
    world.link_folder(world.staging)
    rc, o = run(mod, capfd, "stage", "alpha-canonical", str(world.draft()))
    assert rc != 0 and "link" in o and world.outside() == {}, o


def test_a_link_planted_at_the_temporary_name_is_refused(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    assert hasattr(mod, "temporary_name"), "the tool writes no file through a temporary one"
    monkeypatch.setattr(mod, "temporary_name", lambda name: ".%s.tmp" % name)
    world.draft()
    victim = world.victim()
    temp = world.state / ".alpha-canonical.handoff.tmp"
    temp.symlink_to(victim)
    rc, o = run(mod, capfd, "handoff", "alpha-canonical", "--set", "draft.md")
    assert rc != 0 and str(temp) in o and "Nothing was written" in o, o
    assert victim.read_text() == SECRET and temp.is_symlink() and not world.pointer().exists()


def test_a_link_planted_at_the_temporary_name_of_a_placed_copy_is_refused(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    assert hasattr(mod, "temporary_name"), "the tool writes no file through a temporary one"
    monkeypatch.setattr(mod, "temporary_name", lambda name: ".%s.tmp" % name)
    world.staged()
    victim = world.victim()
    temp = world.dest / (".%s.tmp" % NEW)
    temp.symlink_to(victim)
    rc, o = run(mod, capfd, "place")
    assert rc != 0 and "NOT-PLACED" in o and str(temp) in o, o
    assert victim.read_text() == SECRET and not (world.dest / NEW).exists()


if __name__ == "__main__":
    base = tempfile.mkdtemp(prefix="fcl-basetemp-")
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    try:
        sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base, "-n", workers,
                              *sys.argv[1:]]))
    finally:
        shutil.rmtree(base, ignore_errors=True)
