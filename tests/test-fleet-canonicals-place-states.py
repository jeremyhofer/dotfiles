#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""What `fleet-canonicals place` does with each state of a seat's one file, `<seat>.md`. Only the newest
staged handoff of a seat ever goes there.

The table crosses the state of the file (absent, untracked, clean, with uncommitted edits, half written,
a link) with whose text it holds (the handoff being placed, an older or a newer staged one, nobody's) and
`place-commit` on and off. Every cell runs `place --dry-run` and then `place`: the two give the same verdict
and exit status, and no text that was there before is gone afterwards.

Run: python3 tests/apply-suites.py run test-fleet-canonicals-place-states.py
 or: uv run --script tests/test-fleet-canonicals-place-states.py [-k <pattern>]

Everything a case writes is under one folder in $TMPDIR. FLEET_CANONICALS_TOOL points the suite at a
modified copy.
"""
import calendar
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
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
        (root / "roster").write_text("alpha-canonical\nbeta-canonical\n")
        self.one = self.dest / ONE
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(root / "home"), "TMPDIR": str(root),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "TZ": "UTC",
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

    def hand_commit(self, body: str, date=None, message="docs(handoffs): by hand") -> None:
        # A commit in place's own form is dated as place would date it: after the stamps it names.
        date = date or ("2026-09-28T00:00:00" if "placed: " in message else BEFORE)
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

    def status(self):
        snapshot = self.root / "sessions.json"
        snapshot.write_text(json.dumps({"version": 1, "takenAt": int(time.time()), "seats": {}}) + "\n")
        env = dict(self.env, FLEET_CLAUDE_CMD="false", FLEET_AGENTS_JSON_CMD="echo []",
                   FLEET_SNAPSHOT_FILE=str(snapshot), SANDBOX_LOCK_CMD=str(self.root / "no-sandbox-lock"))
        p = subprocess.run([str(TOOL), "status"], env=env, cwd=self.root, stdin=subprocess.DEVNULL,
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


def command(o: str, start: str) -> str:
    """The command in backticks in O that starts with START."""
    found = re.search(r"`(%s[^`]*)`" % re.escape(start), o)
    assert found, o
    return found.group(1)


def refusing(o: str) -> list:
    return [line for line in o.split("\n") if line.startswith(REFUSALS)]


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
#   newer       the newer handoff (P3) is what the file holds or gets; P2 stays in staging, named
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
    (untracked,      NEWER,  "newer",          "newer"),
    (untracked,      NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (clean,          SAME,   "there",          "there"),
    (clean,          OLDER,  "place",          "place"),
    (clean,          NEWER,  "newer",          "newer"),
    (clean,          NOBODY, "place",          "place"),
    (clean_later,    NOBODY, "NEEDS-JUDGMENT", "NEEDS-JUDGMENT"),
    (edited,         SAME,   "place",          "there"),
    (edited,         OLDER,  "place",          "place"),
    (edited,         NEWER,  "newer",          "newer"),
    (edited,         NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (half_untracked, SAME,   "NOT-PLACED",     "NOT-PLACED"),
    (half_untracked, OLDER,  "NOT-PLACED",     "NOT-PLACED"),
    (half_edited,    SAME,   "NOT-PLACED",     "NOT-PLACED"),
    (symbolic_link,  NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (hard_link,      NOBODY, "NOT-PLACED",     "NOT-PLACED"),
    (deleted,        NEWER,  "newer",          "newer"),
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
    elif want == "newer":
        assert rc == 0 and not verdicts(o) and P2 not in placed(o, False), o
        assert (w.staging / P2).read_text() == text(P2), o
        assert now in (text(P3), None), "the newer handoff is not the one kept: %r %s" % (now, o)
        assert not (w.staging / P3).exists() or re.search(r"^older +alpha-canonical: .*%s" % P2, o, re.M), o
    else:
        assert rc == 0 and not verdicts(o), o
        assert now == text(P2), o
        assert (P2 in placed(o, False)) == (want == "place"), o
        if commit and want == "place":
            assert w.git("show", "HEAD:handoffs/" + ONE) == text(P2), o


# ---- only the newest ----------------------------------------------------------------------------------

def parked(w, *names, commit_each=True) -> None:
    """Stage and place NAMES one after the other, the pointer at each as `stage` leaves it."""
    for name in names:
        w.stage(name)
        w.point_at(w.staging / name)
        assert w.place()[0] == 0


def newest_for_a_start(w, monkeypatch) -> str:
    """What the start gate reads as the seat's newest handoff."""
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    loader = importlib.machinery.SourceFileLoader("fc_states_under_test", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return os.path.basename(mod.newest_standard_handoff("alpha-canonical")[1])


@pytest.mark.parametrize("how", ["moved-aside", "deleted", "killed-at-a-write"])
def test_a_refused_newest_lets_no_older_one_in(make, monkeypatch, how):
    w = make(commit=False)
    parked(w, P1, P2)
    (w.staging / P2).write_text(text(P2) + "added since\n")
    w.point_at(w.staging / P2)
    w.commit_on(True)
    if how == "deleted":
        w.one.unlink()
    else:
        if how == "killed-at-a-write":
            w.one.write_text(text(P2)[:12])
        rc, o = both(w)
        assert rc == 1, o
        settle(w, o)
    w.refuse_commits_of("added since")
    was = w.one.read_text() if w.one.exists() else None
    rc, o = w.place()
    assert rc == 1 and re.search(r"^NOT-PLACED +%s" % P2, o, re.M), o
    assert re.search(r"^older +alpha-canonical: %s" % P1, o, re.M), o
    assert (w.one.read_text() if w.one.exists() else None) == was, o
    assert w.pointed() == str(w.staging / P2) and newest_for_a_start(w, monkeypatch) == P2, o
    rc, o = w.place()
    assert rc == 1 and (w.one.read_text() if w.one.exists() else None) == was, o


def test_a_newer_untracked_file_the_gate_refuses_stays(make):
    w = make(commit=False)
    parked(w, P1, P2)
    w.commit_on(True)
    w.refuse_commits_of("text of " + P2)
    rc, o = w.place()
    assert rc == 1 and "NOT-PLACED" in o and w.one.read_text() == text(P2), o
    assert w.pointed() == str(w.one), o


def test_commit_by_hand_between_off_and_on_keeps_the_newest(make):
    w = make(commit=False)
    parked(w, P1, P2)
    w.git("add", "--", str(w.one))
    w.git("commit", "-q", "-m", "docs(handoffs): place by hand")
    w.commit_on(True)
    for _ in range(2):
        rc, o = both(w)
        assert rc == 0 and w.one.read_text() == text(P2) and w.pointed() == str(w.one), o


def test_copies_older_than_the_one_in_force_write_nothing(make):
    w = make()
    w.stage(P1, P2)
    w.hand_commit(text(P3), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P3, P3))
    head = w.git("rev-parse", "HEAD")
    for _ in range(2):
        rc, o = both(w)
        assert rc == 0 and w.one.read_text() == text(P3) and w.git("rev-parse", "HEAD") == head, o
        assert re.search(r"^older +alpha-canonical: %s %s" % (P1, P2), o, re.M), o


PARK = "2026-09-27-1200-alpha-canonical-park.md"
CHECK = "2026-09-27-1200-alpha-canonical-checkpoint.md"


@pytest.mark.parametrize("commit", [True, False], ids=["on", "off"])
def test_in_one_minute_the_copy_the_pointer_names_wins(make, commit):
    w = make(commit)
    parked(w, PARK)
    w.stage(CHECK)
    w.point_at(w.staging / CHECK)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(CHECK) and w.pointed() == str(w.one), o
    rc, o = both(w)      # the pointer names <seat>.md now: what is in force stays
    assert rc == 0 and w.one.read_text() == text(CHECK), o


def test_in_one_minute_without_a_pointer_the_park_is_taken(make):
    w = make()
    w.stage(PARK, CHECK)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(PARK), o


def test_one_typo_fix_gives_one_verdict_and_one_command_that_keeps_the_stamp(make):
    w = make()
    w.stage(P1, P2, P3)
    w.point_at(w.staging / P3)
    w.hand_commit("a typo fix\n", date=AFTER)
    rc, o = both(w)
    assert rc == 1 and len(refusing(o)) == 1 and refusing(o)[0].split()[1] == P3, o
    over = command(o, "fleet-canonicals place --seat alpha-canonical --over")
    rc, o = w.place("--seat", "alpha-canonical", "--over", "0000000")
    assert rc == 1 and w.one.read_text() == "a typo fix\n", o
    rc, o = w.place(*shlex.split(over)[2:])
    assert rc == 0 and w.one.read_text() == text(P3), o
    assert w.pointer().read_text() == "%s\n# set-at 5\n" % w.one, o
    assert not (w.state / "alpha-canonical.follows").exists()
    assert both(w)[0] == 0


NOTE = "> **SUPERSEDED**\n"


def test_the_file_being_newer_is_settled_by_marking_the_staged_copies(make):
    w = make()
    w.stage(P1, P2)
    w.point_at(w.staging / P2)
    w.hand_commit(HAND, date=AFTER)
    rc, o = both(w)
    assert rc == 1 and "--keep" not in o, o
    listed = re.search(r"at the top of (.*?), and run `", o).group(1)
    for path in shlex.split(listed.replace(" and ", " ")):
        Path(path).write_text(NOTE + Path(path).read_text())
    words = shlex.split(command(o, "fleet-canonicals handoff"))[1:]
    p = subprocess.run([str(TOOL)] + words, env=w.env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    rc, o = both(w)
    assert rc == 0 and not refusing(o) and w.one.read_text() == HAND, o
    assert w.pointed() == str(w.one) and os.path.exists(w.pointed()), o


def test_with_no_file_only_the_route_that_works_is_printed(make):
    w = make()
    w.stage(P2)
    w.hand_commit(HAND)
    w.git("rm", "-q", "--", str(w.one))
    w.git("commit", "-q", "-m", "drop it", date=AFTER)
    rc, o = both(w)
    assert rc == 1 and "--over" in o and "SUPERSEDED" not in o, o


def test_an_old_superseded_copy_and_a_typo_fix_are_no_fault(make):
    w = make()
    w.stage(P1)
    w.hand_commit(text(P2), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P2, P2))
    w.hand_commit("a typo fix\n", date=AFTER)
    rc, o = both(w)
    assert rc == 0 and not refusing(o) and w.one.read_text() == "a typo fix\n", o


def stamped(name: str, seconds: int) -> str:
    """A commit date SECONDS after the minute in NAME (the tool runs in UTC here)."""
    y, mo, d, h, mi = (int(x) for x in (name[0:4], name[5:7], name[8:10], name[11:13], name[13:15]))
    return "@%d +0000" % (calendar.timegm((y, mo, d, h, mi, 0)) + seconds)


@pytest.mark.parametrize("seconds,judged", [(-60, False), (30, False), (59, False), (60, True), (7200, True)])
def test_a_hand_commit_within_the_minute_of_the_stamp_is_not_later(make, seconds, judged):
    w = make()
    w.stage(P2)
    w.hand_commit(HAND, date=stamped(P2, seconds))
    rc, o = both(w)
    assert (rc == 1 and "NEEDS-JUDGMENT" in o) if judged else (rc == 0 and w.one.read_text() == text(P2)), o


def test_only_the_seats_own_placed_line_counts(make):
    w = make()
    w.stage(P2)
    other = "2026-10-01-1200-beta-canonical-park.md"
    w.hand_commit(HAND, message="docs(handoffs): place two seats\n\nplaced: %s\nplaced: %s" % (P1, other), date="2026-10-02T00:00:00")
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_a_hand_commit_of_a_staged_text_is_known_by_that_text(make):
    w = make()
    w.stage(P1, P2)
    w.hand_commit(text(P1), date=AFTER)
    w.one.unlink()
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_what_head_holds_is_in_force_with_the_file_gone(make):
    w = make()
    w.stage(PARK, CHECK)
    w.hand_commit(text(CHECK))
    w.one.unlink()
    rc, o = both(w)
    assert rc == 0 and not w.one.exists(), o


def test_a_dated_name_of_another_kind_is_judged_like_the_others(make):
    w = make()
    name = "2026-09-27-1200-alpha-canonical-notes.md"
    w.stage(name)
    w.hand_commit(HAND, date=AFTER)
    rc, o = both(w)
    assert rc == 1 and "NEEDS-JUDGMENT  %s" % name in o and w.one.read_text() == HAND, o


# ---- what else can go wrong with the file ----------------------------------------------------------------

def test_text_that_only_a_merge_commit_holds_is_committed(make):
    w = make()
    w.hand_commit("base text\n")
    w.git("checkout", "-q", "-b", "side")
    w.hand_commit("side text\n")
    w.git("checkout", "-q", "-")
    (w.dest / "other").write_text("x\n")
    w.git("add", "-A")
    w.git("commit", "-q", "-m", "other", date=BEFORE)
    w.git("merge", "-q", "--no-commit", "--no-ff", "side")
    w.one.write_text("text made in the merge\n")
    w.git("add", "--", str(w.one))
    w.git("commit", "-q", "-m", "merge", date=BEFORE)
    w.stage(P2)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_text_only_git_add_holds_is_named_and_kept(make):
    w = make()
    w.hand_commit("an earlier text\n")
    w.one.write_text("added and not committed\n")
    w.git("add", "--", str(w.one))
    w.one.write_text("an earlier text\n")
    w.stage(P2)
    rc, o = both(w)
    assert rc == 1 and str(w.one) in o and "git add" in o, o
    cmd = command(o, "git -C")
    subprocess.run(cmd, shell=True, env=w.env, check=True)
    assert [f.read_text() for f in w.dest.glob(ONE + ".aside-*")] == ["added and not committed\n"]
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


@pytest.mark.parametrize("other", ["commits", "writes"])
def test_a_failed_commit_takes_back_its_write_unless_head_moved(make, other):
    w = make()
    w.hand_commit("an earlier text\n")
    w.stage(P2)
    shim = w.root / "shim"
    shim.mkdir()
    git = shutil.which("git")
    then = ("subprocess.run([%r, '-C', %r, 'commit', '-q', '-m', 'docs(handoffs): other run', '--', %r], check=True)"
            % (git, str(w.repo), str(w.one))) if other == "commits" else "pass"
    (shim / "git").write_text(
        "#!%s\nimport os, subprocess, sys\n"
        "if 'commit' in sys.argv:\n"
        "    open(%r, 'w').write(%r)\n"
        "    %s\n"
        "    sys.exit(1)\n"
        "os.execv(%r, [%r] + sys.argv[1:])\n" % (sys.executable, str(w.one), text(P3), then, git, git))
    (shim / "git").chmod(0o755)
    w.env["PATH"] = "%s%s%s" % (shim, os.pathsep, w.env["PATH"])
    rc, o = w.place()
    want = text(P3) if other == "commits" else "an earlier text\n"
    assert rc == 1 and w.one.read_text() == want, o


def hook(w, body: str) -> None:
    path = w.root / "hooks" / "pre-commit"
    path.write_text("#!%s\nimport subprocess, sys\nONE = %r\n%s" % (sys.executable, str(w.one), body))
    path.chmod(0o755)


def test_a_hook_that_rewrites_and_refuses_leaves_file_and_index_as_they_were(make):
    w = make()
    w.hand_commit("an earlier text\n")
    w.stage(P2)
    hook(w, "open(ONE, 'a').write('reformatted\\n')\nsys.exit(1)\n")
    rc, o = w.place()
    assert rc == 1 and w.one.read_text() == "an earlier text\n", o
    assert w.git("status", "--porcelain") == "", w.git("status", "--porcelain")
    (w.root / "hooks" / "pre-commit").unlink()
    rc, o = w.place()
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_a_hook_that_reformats_and_succeeds_is_placed_once(make):
    w = make()
    w.stage(P2)
    os.utime(w.staging / P2, (1, 1))     # staged before the second it is placed in
    w.point_at(w.staging / P2)
    hook(w, "open(ONE, 'a').write('reformatted\\n')\nsubprocess.run(['git', 'add', ONE], check=True)\n")
    assert w.place()[0] == 0
    head = w.git("rev-parse", "HEAD")
    w.point_at(w.staging / P2)
    for _ in range(2):
        rc, o = both(w)
        assert rc == 0 and w.git("rev-parse", "HEAD") == head, o
    assert "UNPLACED" not in w.status()[1]


@pytest.mark.parametrize("message", ["notes on a commit\n\nplaced: {0}",
                                     "docs(handoffs): place {0} from staging\n\nplaced: {0}"],
                         ids=["quoted", "stamped-after-the-commit"])
def test_a_placed_line_that_place_did_not_write_marks_nothing_old(make, message):
    w = make()
    wrong = "2030-06-01-1200-alpha-canonical-park.md"
    w.hand_commit(HAND, message=message.format(wrong), date="2026-09-01T00:00:00")
    w.stage(P2)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_a_reverted_handoff_staged_again_is_placed(make):
    w = make()
    parked(w, P1, P2)
    w.git("revert", "--no-edit", "HEAD", date=BEFORE)
    assert w.one.read_text() == text(P1)
    (w.staging / P3).write_text(text(P2))
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_a_refused_newest_whose_text_is_in_history_is_not_pruned(make):
    w = make()
    parked(w, P1, P2)
    w.git("revert", "--no-edit", "HEAD", date=BEFORE)
    (w.staging / P3).write_text(text(P2))
    w.refuse_commits_of("text of " + P2)
    rc, o = w.place()
    assert rc == 1 and (w.staging / P3).exists() and w.one.read_text() == text(P1), o


def test_a_file_deleted_but_committed_is_written_again_without_a_commit(make):
    w = make()
    w.stage(P2)
    w.hand_commit(text(P2))
    w.one.unlink()
    head = w.git("rev-parse", "HEAD")
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2) and w.git("rev-parse", "HEAD") == head, o


def test_control_characters_in_a_commit_message_stop_no_seat(make):
    w = make()
    w.hand_commit(HAND, message="odd \x02 subject \x03\x01\n\nbody \x02 \x03")
    w.stage(P2)
    other = "2026-09-27-1200-beta-canonical-park.md"
    w.stage(other)
    rc, o = both(w)
    assert rc == 0 and "Traceback" not in o, o
    assert w.one.read_text() == text(P2) and (w.dest / "beta-canonical.md").read_text() == text(other), o


def test_an_edit_by_hand_after_a_hooks_rewrite_is_not_taken_for_it(make):
    w = make()
    w.stage(P2)
    os.utime(w.staging / P2, (1, 1))
    w.point_at(w.staging / P2)
    hook(w, "open(ONE, 'a').write('reformatted\\n')\nsubprocess.run(['git', 'add', ONE], check=True)\n")
    assert w.place()[0] == 0
    w.one.write_text("edited by hand\n")
    rc, o = both(w)
    assert rc == 1 and "no commit and in no staged copy" in o, o


def test_a_marked_newest_copy_leaves_the_next_one_as_the_candidate(make):
    w = make()
    w.stage(P1, P2)
    (w.staging / P2).write_text(NOTE + text(P2))
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P1), o


def test_an_undeclared_seats_staged_files_are_each_named(make):
    w = make()
    names = ["2026-09-27-%s-gamma-canonical-park.md" % t for t in ("1100", "1200")]
    w.stage(*names)
    rc, o = both(w)
    assert rc == 1 and all("NEEDS-JUDGMENT  %s" % n in o for n in names), o


@pytest.mark.parametrize("commit", [True, False], ids=["on", "off"])
def test_a_file_holding_older_than_its_last_commit_is_said(make, commit):
    w = make(commit)
    for name in (P1, P2):
        w.hand_commit(text(name), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (name, name))
    w.one.write_text(text(P1))
    rc, o = both(w)
    assert rc == 1 and "older than %s" % P2 in o, o
    assert "older than %s" % P2 in w.status()[1]
    subprocess.run(shlex.split(command(o, "git -C")), env=w.env, check=True)
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


@pytest.mark.parametrize("before", [True, False], ids=["committed-before", "never-committed"])
def test_a_commit_that_holds_older_text_than_it_names(make, before):
    """What two runs at once can leave: one commits the text the other has just written. While the newer
    one is staged, `place` writes it again."""
    w = make()
    w.stage(P1, P2)
    os.utime(w.staging / P2, (1, 1))     # staged before the commit that names it
    for name in (P2, P1) if before else (P1,):
        w.hand_commit(text(name), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P2, P2))
    o = w.status()[1]
    assert "UNPLACED  %s" % P2 in o and "older than %s" % P2 in o, o
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


def test_a_pointer_at_a_missing_file_is_said(make):
    w = make()
    w.point_at(w.one)
    rc, o = both(w)
    assert rc == 1 and str(w.one) in o and "missing" in o, o
    assert "missing" in w.status()[1]


def test_status_names_skipped_copies_and_counts_them_as_no_fault(make):
    w = make()
    w.stage(P1)
    w.hand_commit(text(P2), message="docs(handoffs): place %s from staging\n\nplaced: %s" % (P2, P2))
    o = w.status()[1]
    assert re.search(r"^handoff SUPERSEDED +alpha-canonical: %s" % P1, o, re.M), o
    assert "UNPLACED" not in o and "WRONG" not in o, o


def test_the_prune_keeps_a_skipped_copy_and_says_why(make):
    w = make()
    w.stage(P1, P2)
    w.hand_commit(text(P2))
    rc, o = w.place("--dry-run")
    assert re.search(r"^kept +%s +\(content in no commit" % P1, o, re.M), o
    assert re.search(r"^kept +%s +\(committed;" % P2, o, re.M), o
    assert w.place()[0] == 0 and (w.staging / P1).exists() and (w.staging / P2).exists()
    rc, o = both(w)
    assert rc == 0 and w.one.read_text() == text(P2), o


@pytest.mark.parametrize("commit", [True, False], ids=["on", "off"])
def test_a_folder_that_cannot_be_written_is_the_same_verdict_dry_and_real(make, commit):
    w = make(commit)
    w.stage(P2)
    w.dest.chmod(0o555)
    try:
        rc, o = both(w)
    finally:
        w.dest.chmod(0o755)
    assert rc == 1 and "cannot be written" in o, o


def test_an_ignored_file_is_the_same_verdict_dry_and_real(make):
    w = make()
    (w.repo / ".git" / "info" / "exclude").write_text("handoffs/%s\n" % ONE)
    w.stage(P2)
    rc, o = both(w)
    assert rc == 1 and "ignores" in o and not w.one.exists(), o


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
    assert rc == 0 and "a commit gate, a hook or a held lock can still refuse" in o, o
    w.commit_on(False)
    rc, o = w.place("--dry-run")
    assert "commit gate" not in o, o


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", "8", *sys.argv[1:]]))
