#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""What `fleet-canonicals place` does with each state of a seat's one file, `<seat>.md`.

The table crosses the state of the file (absent, untracked, clean, with uncommitted edits, half written,
a link) with whose text it holds (the handoff being placed, an older or a newer staged one, nobody's) and
`place-commit` on and off. Every cell runs `place --dry-run` and then `place`: the two give the same verdict
and exit status, and no text that was there before is gone afterwards.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-place-states.py
 or: uv run --script tests/test-fleet-canonicals-place-states.py [-k <pattern>]

Everything a case writes is under one folder in $TMPDIR. FLEET_CANONICALS_TOOL points the suite at a
modified copy.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / "private_dot_local" / "bin"
TOOL = Path(os.environ.get("FLEET_CANONICALS_TOOL") or BIN / "executable_fleet-canonicals")

# Three handoffs of one seat, by the time in their names.
P1 = "2026-09-27-1100-alpha-canonical-park.md"
P2 = "2026-09-27-1200-alpha-canonical-park.md"
P3 = "2026-09-27-1300-alpha-canonical-park.md"
ONE = "alpha-canonical.md"
BEFORE = "2026-01-01T00:00:00Z"     # a commit made before every handoff above was staged
AFTER = "2030-01-01T00:00:00Z"      # and one made after
HAND = "typed by hand\n"
REFUSALS = ("NOT-PLACED", "NEEDS-JUDGMENT")


def text(name: str) -> str:
    return "# Park\n\ntext of %s\n" % name


class World:
    def __init__(self, root: Path, commit: bool) -> None:
        self.root = root
        self.repo = root / "notes"
        self.dest = self.repo / "handoffs"
        self.state = root / "state"
        self.staging = self.state / "handoff-staging"
        self.hooks = root / "hooks"
        for d in (self.dest, self.staging, self.hooks, root / "home"):
            d.mkdir(parents=True)
        (root / "roster").write_text("alpha-canonical\n")
        self.one = self.dest / ONE
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(root / "home"), "TMPDIR": str(root),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "FLEET_STATE": str(self.state), "CANONICAL_ROSTER": str(root / "roster"),
            "FLEET_HANDOFFS_DIR": str(self.dest), "FLEET_HANDOFFS_SEARCH": str(self.dest),
            "FLEET_PLACE_COMMIT": "true" if commit else "false",
            "FLEET_CANONICALS_CONFIG": str(root / "no-config"),
        }
        self.git("init", "-q")
        for k, v in (("user.name", "test"), ("user.email", "test@example.invalid"),
                     ("commit.gpgsign", "false"), ("core.hooksPath", str(self.hooks))):
            self.git("config", k, v)
        (self.dest / "README").write_text("handoffs\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base", date=BEFORE)

    def commit_on(self, on: bool) -> None:
        self.env["FLEET_PLACE_COMMIT"] = "true" if on else "false"

    def git(self, *args, date=None) -> str:
        env = dict(self.env)
        if date:
            env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = date
        return subprocess.run(["git", "-C", str(self.repo), *args], env=env, check=True,
                              capture_output=True, text=True).stdout

    def hand_commit(self, body: str, date=BEFORE, message="docs(handoffs): by hand") -> None:
        self.one.write_text(body)
        self.git("add", "--", str(self.one))
        self.git("commit", "-q", "-m", message, date=date)

    def stage(self, *names) -> None:
        for n in names:
            (self.staging / n).write_text(text(n))

    def pointer(self) -> Path:
        return self.state / "alpha-canonical.handoff"

    def point_at(self, path: Path) -> None:
        self.pointer().write_text("%s\n# set-at 5\n" % path)

    def pointed(self) -> str:
        return self.pointer().read_text().split("\n")[0]

    def place(self, *args):
        p = subprocess.run([str(TOOL), "place", *args], env=self.env, cwd=self.root, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def refuse_commits_of(self, needle: str) -> None:
        hook = self.hooks / "pre-commit"
        hook.write_text("#!/usr/bin/env python3\nimport subprocess, sys\n"
                        "d = subprocess.run(['git', 'diff', '--cached'], capture_output=True, text=True).stdout\n"
                        "sys.exit(%r in d)\n" % ("+" + needle))
        hook.chmod(0o755)

    def texts(self) -> set:
        """Every handoff text that can still be got at: a file in the handoffs tree or in staging, or a
        commit."""
        got = {p.read_text() for d in (self.dest, self.staging) for p in d.iterdir() if p.is_file()}
        for rev in self.git("log", "--format=%H", "--", str(self.dest)).split():
            if ONE in self.git("ls-tree", "--name-only", rev, "handoffs/"):
                got.add(self.git("show", "%s:handoffs/%s" % (rev, ONE)))
        return got


@pytest.fixture(name="make")
def make_fixture():
    roots = []

    def make(commit=True) -> World:
        root = Path(tempfile.mkdtemp(prefix="place-states."))
        roots.append(root)
        return World(root, commit)

    yield make
    for root in roots:
        shutil.rmtree(root, ignore_errors=True)


def verdicts(o: str) -> list:
    """The refusal lines of a run, the timestamp in a suggested command set aside."""
    return sorted(re.sub(r"\.aside-\d+", ".aside-N", line) for line in o.split("\n") if line.startswith(REFUSALS))


def placed(o: str, dry: bool) -> list:
    lead = r"^would place +(\S+)" if dry else r"^(?:re-)?placed +(\S+)"
    return sorted(re.findall(lead, o, re.M))


def both(w: World):
    """`place --dry-run`, then `place`: the same verdicts, placements and exit status. (status, output)"""
    head = w.git("rev-parse", "HEAD")
    before = w.one.read_text() if w.one.is_file() else None
    dry_rc, dry = w.place("--dry-run")
    assert (w.one.read_text() if w.one.is_file() else None) == before and w.git("rev-parse", "HEAD") == head, \
        "the dry run wrote something"
    rc, o = w.place()
    said = "dry run:\n%s\nreal run:\n%s" % (dry, o)
    assert dry_rc == rc, said
    assert verdicts(dry) == verdicts(o), said
    assert placed(dry, True) == placed(o, False), said
    return rc, o


# ---- the table ----------------------------------------------------------------------------------------
# A cell stages P2, the handoff the cell is about, and builds <seat>.md. P1 (older) or P3 (newer) is staged
# too where the file holds its text. Expected:
#   place       P2 ends up in the file
#   there       P2 is there already: nothing to do
#   superseded  a newer handoff keeps the file; P2 stays in staging
#   NOT-PLACED / NEEDS-JUDGMENT  refused, the file as it was, exit 1

def absent(w, holder):
    pass


def untracked(w, holder):
    w.one.write_text(holder)


def clean(w, holder):
    w.hand_commit(holder)


def clean_later(w, holder):
    w.hand_commit(holder, date=AFTER)


def edited(w, holder):
    w.hand_commit("an earlier text\n")
    w.one.write_text(holder)


def half_untracked(w, holder):
    w.one.write_text(holder[:len(holder) // 2])


def half_edited(w, holder):
    w.hand_commit("an earlier text\n")
    w.one.write_text(holder[:len(holder) // 2])


def symbolic_link(w, holder):
    (w.root / "victim").write_text(holder)
    w.one.symlink_to(w.root / "victim")


def hard_link(w, holder):
    (w.root / "victim").write_text(holder)
    os.link(w.root / "victim", w.one)


def deleted(w, holder):
    w.hand_commit(holder, message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P3, P3))
    w.one.unlink()


SAME, OLDER, NEWER, NOBODY = P2, P1, P3, None

TABLE = [
    # state,         holder, on,               off
    (absent,         NOBODY, "place",          "place"),
    (untracked,      SAME,   "place",          "there"),
    (untracked,      OLDER,  "place",          "place"),
    (untracked,      NEWER,  "superseded",     "superseded"),
    (untracked,      NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (clean,          SAME,   "there",          "there"),
    (clean,          OLDER,  "place",          "place"),
    (clean,          NEWER,  "superseded",     "superseded"),
    (clean,          NOBODY, "place",          "place"),
    (clean_later,    NOBODY, "NEEDS-JUDGMENT", "NEEDS-JUDGMENT"),
    (edited,         SAME,   "place",          "there"),
    (edited,         OLDER,  "place",          "place"),
    (edited,         NEWER,  "superseded",     "superseded"),
    (edited,         NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (half_untracked, SAME,   "NOT-PLACED",     "NOT-PLACED"),
    (half_untracked, OLDER,  "NOT-PLACED",     "NOT-PLACED"),
    (half_edited,    SAME,   "NOT-PLACED",     "NOT-PLACED"),
    (symbolic_link,  NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (hard_link,      NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (deleted,        NEWER,  "superseded",     "superseded"),
]
CELLS = [pytest.param(state, holder, commit, want,
                      id="%s-%s-%s" % (state.__name__, {P2: "same", P1: "older", P3: "newer", None: "nobody"}[holder],
                                       "on" if commit else "off"))
         for state, holder, on, off in TABLE for commit, want in ((True, on), (False, off))]


@pytest.mark.parametrize("state,holder,commit,want", CELLS)
def test_cell(make, state, holder, commit, want):
    w = make(commit)
    w.stage(P2)
    if holder not in (None, P2):
        w.stage(holder)
    state(w, text(holder) if holder else HAND)
    had = w.texts()
    was = w.one.read_text() if w.one.is_file() else None
    rc, o = both(w)
    assert had <= w.texts(), "a text is gone: %s" % o
    now = w.one.read_text() if w.one.is_file() else None
    if want in REFUSALS:
        assert rc == 1 and any(line.startswith(want) for line in verdicts(o)), o
        assert now == was, "the file changed: %s" % o
        assert (w.staging / P2).exists(), o
    elif want == "superseded":
        assert rc == 0 and not verdicts(o) and P2 not in placed(o, False), o
        assert (w.staging / P2).read_text() == text(P2), o
        assert now in (text(P3), None), "the newer handoff is not the one kept: %r %s" % (now, o)
    else:
        assert rc == 0 and not verdicts(o), o
        assert now == text(P2), o
        assert (P2 in placed(o, False)) == (want == "place"), o
        if commit and want == "place":
            assert w.git("show", "HEAD:handoffs/" + ONE) == text(P2), o


# ---- an older handoff never ends up over a newer one ---------------------------------------------------

def test_commit_by_hand_between_off_and_on_keeps_the_newest(make):
    w = make(commit=False)
    for name in (P1, P2):
        w.stage(name)
        w.point_at(w.staging / name)
        assert w.place()[0] == 0
    w.git("add", "--", str(w.one))
    w.git("commit", "-q", "-m", "docs(handoffs): place by hand")
    w.commit_on(True)
    for _ in range(2):
        rc, o = both(w)
        assert rc == 0 and w.one.read_text() == text(P2), o
        assert w.pointed() == str(w.one), o


def test_a_newer_untracked_file_the_gate_refuses_is_not_replaced_by_the_older(make):
    w = make(commit=False)
    for name in (P1, P2):
        w.stage(name)
        w.point_at(w.staging / name)
        assert w.place()[0] == 0
    w.commit_on(True)
    w.refuse_commits_of("text of " + P2)
    rc, o = w.place()
    assert rc == 1 and "NOT-PLACED" in o and w.one.read_text() == text(P2), o
    assert w.pointed() == str(w.one), o
    (w.hooks / "pre-commit").unlink()
    rc, o = w.place()
    assert rc == 0 and w.git("show", "HEAD:handoffs/" + ONE) == text(P2), o


def test_after_the_newer_staged_copy_is_pruned_the_older_stays_out(make):
    w = make()
    w.stage(P1)
    w.hand_commit(text(P2), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P2, P2))
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2) and (w.staging / P1).exists(), o


def test_an_older_handoff_than_a_hand_commit_says_how_to_stage_it_again(make):
    w = make()
    w.stage(P2)
    w.hand_commit(HAND, date=AFTER)
    rc, o = both(w)
    command = re.search(r"`(fleet-canonicals stage [^`]+)`", o)
    assert rc == 1 and command and str(w.one) in o, o
    assert shlex.split(command.group(1))[1:] == ["stage", "alpha-canonical", str(w.staging / P2)], o


# ---- a refusal names the file, what is wrong, and a command that settles it ----------------------------

def settle(w: World, o: str) -> None:
    command = re.search(r"`(mv -n -- [^`]+)`", o)
    assert command, o
    subprocess.run(shlex.split(command.group(1)), env=w.env, check=True)


@pytest.mark.parametrize("commit", [True, False], ids=["on", "off"])
@pytest.mark.parametrize("state", [half_untracked, half_edited, untracked, edited], ids=lambda f: f.__name__)
def test_the_named_command_settles_a_refusal_and_keeps_the_text(make, state, commit):
    w = make(commit)
    w.stage(P2)
    state(w, text(P2) if state.__name__.startswith("half") else HAND)
    was = w.one.read_text()
    rc, o = both(w)
    assert rc == 1 and str(w.one) in o and "no commit and in no staged copy" in o, o
    if state.__name__.startswith("half"):
        assert P2 in o and "stopped part way" in o, o
    settle(w, o)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o
    assert was in w.texts(), "the text the command set aside is gone"


def test_a_staged_copy_edited_since_it_was_placed_with_commit_off(make):
    w = make(commit=False)
    w.stage(P2)
    assert w.place()[0] == 0
    (w.staging / P2).write_text(text(P2) + "added since\n")
    rc, o = both(w)
    assert rc == 1 and str(w.one) in o and P2 in o and "edit to that staged copy" in o, o
    settle(w, o)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2) + "added since\n" and text(P2) in w.texts(), o


def test_a_staged_copy_edited_since_it_was_committed_is_placed_again(make):
    w = make()
    w.stage(P2)
    assert w.place()[0] == 0
    w.stage(P2)
    (w.staging / P2).write_text(text(P2) + "added since\n")
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2) + "added since\n", o


def test_a_dated_copy_with_uncommitted_changes_names_the_command(make):
    w = make()
    dated = w.dest / P2
    dated.write_text(text(P2))
    w.git("add", "--", str(dated))
    w.git("commit", "-q", "-m", "docs(handoffs): place %s from staging" % P2, date=BEFORE)
    dated.write_text("edited here\n")
    (w.staging / P2).write_text(text(P2) + "edited there\n")
    rc, o = both(w)
    assert rc == 1 and str(dated) in o, o
    settle(w, o)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2) + "edited there\n" and "edited here\n" in w.texts(), o


# ---- what a dry run cannot know -------------------------------------------------------------------------

def test_the_dry_run_says_a_commit_gate_can_still_refuse(make):
    w = make()
    w.stage(P2)
    rc, o = w.place("--dry-run")
    assert rc == 0 and "commit gate or hook can still refuse" in o, o
    w.commit_on(False)
    rc, o = w.place("--dry-run")
    assert "commit gate" not in o, o


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", "8", *sys.argv[1:]]))
