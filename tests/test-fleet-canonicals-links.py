#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests that `stage`, `handoff --set` and `place` of `fleet-canonicals` follow no symbolic link that
another session could have planted under the state folder or at a handoff's name. Also what
`place` says of one, and the record of launch texts under two launches at once.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-links.py
 or: uv run --script tests/test-fleet-canonicals-links.py [-k <pattern>]

Every link, its target and everything a case writes is inside one folder under $TMPDIR, removed when the
case ends. The tool runs as a process; the cases that plant a link after the tool's first look at a path
load it and run `main` in this process instead. FLEET_CANONICALS_TOOL points the suite at a modified copy.
"""
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = Path(os.environ.get("FLEET_CANONICALS_TOOL") or BIN / "executable_fleet-canonicals")

OLD = "2026-09-01-0900-alpha-canonical-park.md"
NEW = "2026-09-27-1200-alpha-canonical-park.md"
BETA = "2026-09-27-1200-beta-canonical-park.md"
PLACED = "alpha-canonical.md"          # the seat's one file, which `place` writes
BETA_PLACED = "beta-canonical.md"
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
            # No automatic maintenance or gc: a commit starts it in the background, in a repository
            # that the case then reads and removes.
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
            "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0",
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


def test_place_stops_at_a_link_at_a_staged_file(world):
    world.staging.joinpath(NEW).symlink_to(world.victim(text=document(OLD)))
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    stopped(world, "alpha-canonical", world.staging / NEW, rc, o, before)
    nothing_placed(world, n)


def test_place_refuses_a_hard_link_at_a_staged_file(world):
    os.link(world.victim(text=document(OLD)), world.staging / NEW)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    stopped(world, "alpha-canonical", world.staging / NEW, rc, o, before)
    nothing_placed(world, n)


def stopped(world, seat, path, rc, output, before):
    """SEAT is not placed, the line names PATH, and the run exits 1."""
    assert rc == 1, "exit 1: %s" % output
    line = [x for x in output.split("\n") if x.startswith("NOT-PLACED") and seat in x]
    assert len(line) == 1 and str(path) in line[0] and "link" in line[0], output
    assert world.outside() == before, "nothing outside was written: %s" % world.outside()


def test_place_stops_the_seat_whose_pointer_is_a_link(world):
    world.staged()
    victim = world.victim(text=str(world.staging / NEW) + "\n# set-at 5\n")
    world.pointer().symlink_to(victim)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    stopped(world, "alpha-canonical", world.pointer(), rc, o, before)
    nothing_placed(world, n)
    assert (world.staging / NEW).is_file()


@pytest.mark.parametrize("argv", [["place"], ["place", "--seat", "alpha-canonical"]], ids=["all", "seat"])
def test_a_link_at_another_seats_pointer_stops_that_seat_alone(world, argv):
    world.staged()
    world.staged(BETA, supersedes="")
    world.pointer("beta-canonical").symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc(*argv)
    assert (world.dest / PLACED).is_file() and not (world.dest / BETA_PLACED).exists(), o
    if "--seat" in argv:
        assert rc == 0 and "beta" not in o and world.outside() == before, o
    else:
        stopped(world, "beta-canonical", world.pointer("beta-canonical"), rc, o, before)


@pytest.mark.parametrize("where", ["staged", "stub"])
def test_a_link_that_is_no_handoff_is_passed_over(world, where):
    world.staged()
    world.stubs.mkdir()
    link = (world.staging if where == "staged" else world.stubs) / "notes.md"
    link.symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc("place")
    assert rc == 1 and (world.dest / PLACED).is_file() and str(link) in o and world.outside() == before, o


def test_a_stopped_seats_line_allows_for_the_pruning_of_a_committed_copy(world):
    committed = world.staging / OLD                     # the same content as the committed placed copy
    committed.write_text((world.dest / OLD).read_text())
    (world.staging / NEW).symlink_to(world.victim(text=document(OLD)))
    rc, o = world.fc("place")
    assert rc == 1 and not committed.exists() and "removed" in o, "control: the committed copy goes: %s" % o
    line = [x for x in o.split("\n") if x.startswith("NOT-PLACED")]
    assert len(line) == 1 and "placed or pruned" not in line[0], o
    assert "None of its handoffs is placed" in line[0] and "already committed can still be removed" in line[0], o


def test_a_link_in_the_stub_folder_says_that_it_holds_the_staged_handoff_back(world):
    staged = world.staged()
    world.stubs.mkdir()
    link = world.stubs / NEW
    link.symlink_to(world.victim())
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    assert rc == 1 and staged.is_file() and world.outside() == before, o
    nothing_placed(world, n)
    line = [x for x in o.split("\n") if str(link) in x]
    assert len(line) == 1 and str(staged) in line[0] and "not placed" in line[0], o


@pytest.mark.parametrize("commit", ["true", "false"], ids=["commit", "no-commit"])
@pytest.mark.parametrize("argv", [["place"], ["place", "--seat", "alpha-canonical"]], ids=["all", "seat"])
@pytest.mark.parametrize("kind", ["park", "stub"])
def test_a_link_with_an_older_handoffs_name_holds_the_later_ones_back(world, commit, argv, kind):
    """The older handoff is passed over while the link is there. Were the later one placed then, the older
    one would replace it once the link is gone."""
    world.env["FLEET_PLACE_COMMIT"] = commit
    older = "2026-09-27-1100-alpha-canonical-%s.md" % kind
    p1, p2 = document() + "\nP1\n", document() + "\nP2\n"
    (world.staging / older).write_text(p1)
    (world.staging / NEW).write_text(p2)
    world.pointer().write_text("%s\n# set-at 5\n" % (world.staging / NEW))
    world.staged(BETA, supersedes="")
    world.stubs.mkdir()
    link = world.stubs / older
    link.symlink_to(world.victim())
    before = world.outside()
    one = world.dest / PLACED
    # Under --seat, `place` looks only at the seat's own stubs, so there a link with a park's name holds nothing.
    seen = kind == "stub" or "--seat" not in argv

    dry_rc, dry = world.fc(*argv, "--dry-run")
    assert not one.exists() and (world.staging / NEW).is_file(), dry
    rc, o = world.fc(*argv)
    assert world.outside() == before, o
    if seen:
        assert not one.exists(), "no handoff of the seat is placed: %s" % o
        assert (world.staging / older).read_text() == p1 and (world.staging / NEW).read_text() == p2, o
        assert world.pointer().read_text() == "%s\n# set-at 5\n" % (world.staging / NEW), o
        for code, text in ((dry_rc, dry), (rc, o)):
            assert code == 1, "exit 1: %s" % text
            line = [x for x in text.split("\n") if x.startswith("NOT-PLACED") and NEW in x]
            assert len(line) == 1 and older in line[0], text
            assert "mv -n %s %s/" % (link, world.state) in line[0], text
            assert "would place     %s" % NEW not in text, text
    else:
        assert dry_rc == rc == 0 and one.read_text() == p2, o
    # Another seat's handoff goes on in the same run.
    assert (world.dest / BETA_PLACED).exists() == ("--seat" not in argv), o
    assert ("would place     %s" % BETA in dry) == ("--seat" not in argv), dry

    link.rename(world.state / older)          # the command that the line gives
    for _ in range(2):
        rc, o = world.fc(*argv)
        assert rc == 0 and one.read_text() == p2, "the newest handoff is in the file: %s" % o
        assert world.pointer().read_text() == "%s\n# set-at 5\n" % one, o
    if commit == "true":
        held = [world.git("show", "%s:%s" % (c, one.relative_to(world.repo)))
                for c in world.git("log", "--format=%H", "--", str(one)).split()]
        assert held == [p2, p1], "the older handoff was placed first, never over the newer: %s" % held


P1, P2, P3 = ("2026-09-27-%s-alpha-canonical-park.md" % t for t in ("1000", "1100", "1150"))
DATED_SUBJECT = "docs(handoffs): place %s from staging" % P2


def stopped_for_a_stub_link(world, name):
    """A link in the stub folder under NAME, which alpha has staged, and `place` run with another seat's
    handoff beside it: the dry run and the run both stop alpha as a whole and place beta. Returns what
    moving the link away takes."""
    world.staged(BETA, supersedes="")
    world.stubs.mkdir(exist_ok=True)
    link = world.stubs / name
    link.symlink_to(world.victim())
    one = world.dest / PLACED

    def seat() -> dict:
        kept = {p.name: p.read_text() for p in world.staging.iterdir() if "alpha" in p.name}
        kept.update({p.name: p.read_text() for p in world.dest.iterdir() if "alpha" in p.name})
        return kept

    before, outside = seat(), world.outside()
    dry_rc, dry = world.fc("place", "--dry-run")
    rc, o = world.fc("place")
    assert seat() == before, "nothing of the seat is touched: %s" % o
    assert world.outside() == outside and (world.dest / BETA_PLACED).is_file(), o
    assert "would place     %s" % BETA in dry, dry
    for code, text in ((dry_rc, dry), (rc, o)):
        assert code == 1, "exit 1: %s" % text
        line = [x for x in text.split("\n") if str(link) in x]
        assert len(line) == 1 and line[0].startswith("NOT-PLACED      alpha-canonical  ("), text
        assert "None of its handoffs is placed while the link is there" in line[0], text
        assert "`mv -n %s %s/`, then run `place` again" % (shlex.quote(str(link)),
                                                          shlex.quote(str(world.state))) in line[0], text
        for other in ("would place     2026-09-27-1000-alpha", "-> %s/%s" % (world.dest, one.name),
                      "would re-place", "re-placed ", "passed over", "commit or", "commit it"):
            assert other not in text, text

    def move_away():
        link.rename(world.state / name)          # the command that the line gives

    return move_away


@pytest.mark.parametrize("names, before, edited, after", [
    ((P1, P2, P3), "false", None, "true"),
    ((P1, P2, P3), "false", P3, "false"),
    ((P1, P2), "false", None, "true"),
    ((P1, P2), "false", P2, "false"),
], ids=["commit-turned-on", "newest-edited", "untracked-file-holds-the-newest", "linked-one-edited"])
def test_a_link_with_a_waiting_handoffs_name_stops_the_whole_seat(world, names, before, edited, after):
    """Placing any handoff of the seat while one is held could leave an older one in force."""
    for n in names:
        (world.staging / n).write_text(document() + "\n%s\n" % n)
    world.env["FLEET_PLACE_COMMIT"] = before
    rc, o = world.fc("place")
    one = world.dest / PLACED
    assert rc == 0 and one.read_text() == (world.staging / names[-1]).read_text(), o
    if edited:
        (world.staging / edited).write_text(document() + "\n%s, edited\n" % edited)
    newest = (world.staging / names[-1]).read_text()
    world.env["FLEET_PLACE_COMMIT"] = after

    move_away = stopped_for_a_stub_link(world, P2)
    move_away()
    for _ in range(2):
        rc, o = world.fc("place")
        assert rc == 0 and one.read_text() == newest, "the newest handoff is in the file: %s" % o


def test_a_link_with_the_name_of_a_dated_copy_edited_in_staging_stops_the_whole_seat(world):
    dated = world.dest / P2
    dated.write_text(document() + "\nas placed\n")
    world.git("add", "-A")
    world.git("commit", "-q", "-m", DATED_SUBJECT)
    staged = world.staging / P2
    staged.write_text(document() + "\nedited\n")
    later = dated.stat().st_mtime + 60          # newer than the placement's commit
    os.utime(staged, (later, later))
    (world.staging / P3).write_text(document() + "\nP3\n")

    edited, newest = staged.read_text(), (world.staging / P3).read_text()

    move_away = stopped_for_a_stub_link(world, P2)
    move_away()
    rc, o = world.fc("place")
    assert rc == 0 and "re-placed       %s" % P2 in o, o
    assert dated.read_text() == edited and (world.dest / PLACED).read_text() == newest, o


@pytest.mark.parametrize("name", ["handoff-staging", "stub-handoffs"])
def test_place_refuses_a_linked_folder_of_the_state(world, name):
    world.staged()
    folder = world.state / name
    world.link_folder(folder)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    refused(world, folder, rc, o, before)
    nothing_placed(world, n)


def test_a_linked_stub_is_no_predecessor(world):
    world.staged(supersedes="2026-09-01-000000-alpha-canonical-stub.md")
    world.stubs.mkdir()
    stub = world.stubs / "2026-09-01-000000-alpha-canonical-stub.md"
    stub.symlink_to(world.victim())
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    # No handoff names a predecessor to `place`, so the handoff is placed; the link is still said.
    assert rc == 1 and str(stub) in o and world.outside() == before, o
    assert (world.dest / PLACED).read_text() == document("2026-09-01-000000-alpha-canonical-stub.md"), o
    assert world.commits() == n + 1, o


@pytest.mark.parametrize("exists", [False, True], ids=["dangling", "to-a-file"])
def test_place_refuses_a_link_where_it_would_write_the_placed_copy(world, exists):
    world.staged()
    target = world.victim() if exists else world.out / "not-there"
    (world.dest / PLACED).symlink_to(target)
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    stopped(world, "alpha-canonical", world.dest / PLACED, rc, o, before)
    assert "If you made it" in o, o
    nothing_placed(world, n)


def test_place_refuses_a_link_in_the_searched_tree_under_a_staged_name(world):
    world.staged()
    (world.search / "archive").mkdir()
    (world.search / "archive" / NEW).symlink_to(world.victim())
    before, n = world.outside(), world.commits()
    rc, o = world.fc("place")
    stopped(world, "alpha-canonical", world.search / "archive" / NEW, rc, o, before)
    assert "If you made it" in o, o
    nothing_placed(world, n)


def test_place_of_one_seat_passes_a_link_at_another_seats_staged_file(world):
    world.staged()
    world.staging.joinpath(BETA).symlink_to(world.victim())
    before = world.outside()
    rc, o = world.fc("place", "--seat", "alpha-canonical")
    assert rc == 0 and (world.dest / PLACED).is_file() and world.outside() == before, o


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
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.dest / PLACED))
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
    if hasattr(mod, "place_look"):
        monkeypatch.setattr(mod, "place_look", lambda *a, **k: ({}, {}))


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
        if name == NEW and not os.path.lexists(world.dest / PLACED) and data[0] != SECRET.encode():
            (world.dest / PLACED).symlink_to(victim)
        return data

    monkeypatch.setattr(mod, "read_nofollow", plant_then_read)
    rc, o = run(mod, capfd, "place")
    assert (world.dest / PLACED).is_symlink(), "control: the link was planted: %s" % o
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
    temp = world.dest / (".%s.tmp" % PLACED)
    temp.symlink_to(victim)
    rc, o = run(mod, capfd, "place")
    assert rc != 0 and "NOT-PLACED" in o and str(temp) in o, o
    assert victim.read_text() == SECRET and not (world.dest / PLACED).exists()


def test_a_pointer_that_becomes_a_link_during_place_keeps_the_staged_copy(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    staged = world.staged()
    world.pointer().write_text("%s\n# set-at 5\n" % staged)
    victim = world.victim(text="%s\n" % staged)
    real_write = mod.write_replace

    def write_then_plant(dfd, name, *a, **kw):
        real_write(dfd, name, *a, **kw)
        if name == PLACED:
            world.pointer().unlink()
            world.pointer().symlink_to(victim)

    monkeypatch.setattr(mod, "write_replace", write_then_plant)
    rc, o = run(mod, capfd, "place")
    assert (world.dest / PLACED).is_file(), "control: the copy was placed: %s" % o
    assert rc != 0 and str(world.pointer()) in o and "link" in o, o
    assert staged.is_file(), "the staged copy the pointer may name was deleted: %s" % o
    assert victim.read_text() == "%s\n" % staged


def test_the_stage_check_reads_the_bytes_that_are_staged(world):
    src = world.draft()
    check, seen = world.root / "check", world.root / "seen"
    check.write_text("#!/bin/sh\nprintf 'swapped\\n' > '%s'\ncat \"$1\" > '%s'\necho \"$1\"\nexit 1\n" % (src, seen))
    check.chmod(0o755)
    world.env["FLEET_STAGE_CHECK"] = str(check)
    rc, o = stage(world, src)
    assert rc != 0 and seen.read_text() == document(), seen.read_text()
    assert str(src) in o.split("\n"), "the check's output names the draft: %s" % o


def test_set_refuses_a_hard_linked_staged_handoff(world):
    os.link(world.victim(), world.staging / NEW)
    before = world.outside()
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.staging / NEW))
    refused(world, world.staging / NEW, rc, o, before)
    assert not world.pointer().exists()


def test_set_knows_the_state_folder_by_another_spelling(world):
    world.staged()
    moved = world.link_folder(world.staging)
    (world.root / "via").symlink_to(world.root)
    world.env["FLEET_STATE"] = str(world.root / "via" / "state")
    before = world.outside()
    rc, o = world.fc("handoff", "alpha-canonical", "--set", str(world.state / "handoff-staging" / NEW))
    assert moved.joinpath(NEW).is_file(), "control"
    refused(world, "handoff-staging", rc, o, before)
    assert not world.pointer().exists()


def test_stage_refuses_a_draft_behind_a_linked_folder_of_the_state(world):
    (world.out / "drafts").mkdir()
    (world.out / "drafts" / "draft.md").write_text(document())
    (world.state / "drafts").symlink_to(world.out / "drafts")
    before = world.outside()
    rc, o = stage(world, world.state / "drafts" / "draft.md")
    refused(world, world.state / "drafts", rc, o, before)
    assert not list(world.staging.iterdir()), "nothing was published"


def test_stage_reads_its_own_input_by_that_name(world):
    with open(world.draft(), "rb") as fh:
        p = subprocess.run([str(TOOL), "stage", "alpha-canonical", "/dev/stdin"], env=world.env, cwd=world.root,
                           stdin=fh, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert (world.staging / STAGED_AS).read_text() == document()


def test_a_link_planted_at_the_temporary_name_of_a_staged_copy_is_refused(world, monkeypatch, capfd):
    mod = load(world, monkeypatch)
    monkeypatch.setattr(mod, "temporary_name", lambda name: ".%s.tmp" % name)
    world.draft()
    victim = world.victim()
    temp = world.staging / (".%s.tmp" % STAGED_AS)
    temp.symlink_to(victim)
    rc, o = run(mod, capfd, "stage", "alpha-canonical", "draft.md")
    assert rc != 0 and str(temp) in o and "Nothing was written" in o, o
    assert victim.read_text() == SECRET and not (world.staging / STAGED_AS).exists() and not world.pointer().exists()


# ---- the record of launch texts -----------------------------------------------------------------------

def launch_record(world, seat="alpha-canonical"):
    return world.state / (seat + ".launches")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_two_launches_at_once_both_keep_their_digest(world, monkeypatch):
    mod = load(world, monkeypatch)
    real = mod.read_nofollow
    second = []

    def read_then_launch_again(dfd, name, *a, **kw):
        """A second launch starts between the first one's read and its write."""
        try:
            return real(dfd, name, *a, **kw)
        finally:
            if str(name).endswith(".launches") and not second:
                second.append(threading.Thread(target=mod.record_launch, args=("alpha-canonical", "second")))
                second[0].start()
                second[0].join(1)

    monkeypatch.setattr(mod, "read_nofollow", read_then_launch_again)
    mod.record_launch("alpha-canonical", "first")
    second[0].join(30)
    assert sorted(launch_record(world).read_text().split()) == sorted([digest("first"), digest("second")])


def test_a_held_lock_on_the_state_folder_stops_no_launch(world, monkeypatch):
    mod = load(world, monkeypatch)
    monkeypatch.setattr(mod, "LAUNCH_LOCK_WAIT", 0.2, raising=False)
    world.state.mkdir(exist_ok=True)
    held = os.open(world.state, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        mod.record_launch("alpha-canonical", "first")
    finally:
        os.close(held)
    assert launch_record(world).read_text().split() == [digest("first")]


if __name__ == "__main__":
    base = tempfile.mkdtemp(prefix="fcl-basetemp-")
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    try:
        sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base, "-n", workers,
                              *sys.argv[1:]]))
    finally:
        shutil.rmtree(base, ignore_errors=True)
