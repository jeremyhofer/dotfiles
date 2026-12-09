#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for seam-probe, its third suite: the worktree-takeover cases enter-name, enter-path and
rm-and-sweep, each end to end against the fake `claude`. Split from `test-seam-probe.py` to keep
each suite under the apply's one-suite budget (the split and what is shared: `seam_probe_lib.py`'s
docstring). As there, every fixture lives under a temp sandbox root, so nothing touches a real
repository or starts Claude Code.
"""
import re
import os
import sys

import pytest

# The shared fixtures and helpers (seam_probe_lib.py). Registered first, so its asserts report
# their values as a test's own do.
pytest.register_assert_rewrite("seam_probe_lib")
from seam_probe_lib import (  # noqa: E402
    SHIPPED, calls, env, fake, rows, shipped, summary, tool, trust,
)


def test_no_case_command_turns_signing_off_itself():
    # Each fixture repository turns signing off in its own config. A `-c commit.gpgsign=false` in a
    # command reads to the session's model as an unsigned fallback, which its always-on rules forbid:
    # a real enter-name run had its second session refuse the commit and its subagent inspect
    # signing instead, both INCONCLUSIVE. builtin-worktrees dropped the form for a related reason.
    suite = SHIPPED / "worktree-takeover"
    hits = [f"{f.name}:{n}" for f in sorted(suite.iterdir()) if f.is_file()
            for n, line in enumerate(f.read_text().splitlines(), 1)
            if "gpgsign" in line and not line.lstrip().startswith("#")]
    assert not hits, hits


# ---- enter-name and enter-path, end to end against the fakes -----------------------------------
# The fake's EnterWorktree, ExitWorktree and Agent (run_steps in FAKE_CLAUDE) follow the tools'
# descriptions, with worktrunk's plugin on unless a session's --settings turns it off; a `git -C`
# into a worktree under .claude/worktrees/ is refused unless the session entered it. So these test
# the cases' readings, not Claude Code: what the real tools do is owed to a run from a terminal.

ENM = "seams/worktree-takeover/enm"
ENP = "seams/worktree-takeover/enp"
REFUSAL = "switching is only available to sessions whose working directory is inside a worktree of this repository"


def enter_run(fake, case, fixture, *args, extra=None, verb="run"):
    shipped(fake)
    trust(fake, fake["sandbox"] / fixture)
    return tool(fake, verb, "worktree-takeover", case, *args, "--yes", extra_env=extra)


def test_enter_name_case(fake):
    r = enter_run(fake, "enter-name", ENM)
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 3, r.stdout + r.stderr
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 3
    for c in launches:
        assert c["launch_settings"] == {"worktree": {"bgIsolation": "none"}}, c["launch_settings"]
        assert c["cwd"].endswith("/enm") and "--worktree" not in c["argv"]
    # plugin-off reads on every arm, second-outside on the second alone.
    r = enter_run(fake, "enter-name", ENM, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 4, r.stdout + r.stderr
    assert enter_run(fake, "enter-name", ENM).returncode == 0
    assert rows(fake) == [] and not (fake["sandbox"] / ENM).exists()


@pytest.mark.parametrize("plant,arms", [("plugin-off", ["name-keep", "second", "subagent"]), ("second-outside", ["second"])])
def test_enter_name_plants_name_what_failed(fake, plant, arms):
    r = enter_run(fake, "enter-name", ENM, "--plant", plant, verb="red")
    s = summary(fake)
    assert r.returncode == 0 and r.stdout.count(" RED ") == len(arms), r.stdout + s
    if plant == "plugin-off":
        assert s.count("no setup marker") == 4, s   # name-keep, second twice, subagent
    else:
        assert "no commit \"seam-probe-second\" in .claude/worktrees/sp-first" in s and "Read-only file system" in s, s


# An unread arm is INCONCLUSIVE (3), and the arms that did read are PASS with no red recorded in a
# bare `run`, which is 4: the highest code wins, and a FAIL (1) wins over both.
@pytest.mark.parametrize("extra,code,needles", [
    # A command the model rewrote: both named, and no other reading is made of that session.
    ({"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'}, 4,
     ["issued `command git -C", "not the command its prompt gave (`git -C", "enter-name/name-keep", "enter-name/second", "INCONCLUSIVE"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-keep"}, 4, ["session keep never issued `git -C"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-second", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, ["no done mark"]),
    ({"FAKE_CLAUDE_SKIP": "^2\\. ExitWorktree"}, 4, ["made 0 ExitWorktree calls, not 1"]),
])
def test_enter_name_readings(fake, extra, code, needles):
    r = enter_run(fake, "enter-name", ENM, extra=extra)
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for n in needles:
        assert n in s, (n, s)


def test_enter_name_a_rewritten_command_leaves_the_subagent_arm_alone(fake):
    enter_run(fake, "enter-name", ENM, extra={"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'})
    s = summary(fake)
    assert s.count("INCONCLUSIVE") == 2 and re.search(r"enter-name/subagent\s+NOT-SEEN-RED\s+the subagent ran in its own worktree", s), s


def test_enter_path_case(fake):
    r = enter_run(fake, "enter-path", ENP)
    assert r.returncode == 4 and r.stdout.count("NOT-SEEN-RED") == 2, r.stdout + r.stderr
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 3 and all(c["cwd"].endswith("/enp") for c in launches)
    r = enter_run(fake, "enter-path", ENP, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == 3, r.stdout + r.stderr
    assert enter_run(fake, "enter-path", ENP).returncode == 0
    assert rows(fake) == [] and not (fake["sandbox"] / ENP).exists()


def test_enter_path_plants_name_what_failed(fake):
    for plant, arm, needle in [("not-entered", "path", "Read-only file system"),
                               ("control-enters", "path", "refusal control: a commit by path from a session that never entered was not refused"),
                               ("subagent-inside", "subagent-path", "the subagent entered the worktree by path and committed there")]:
        r = enter_run(fake, "enter-path", ENP, "--plant", plant, verb="red")
        s = summary(fake)
        assert r.returncode == 0 and f"enter-path/{arm} [plant {plant}]" in s and needle in s, (plant, r.stdout, s)


@pytest.mark.parametrize("extra,code,needles", [
    # Entering grants nothing: the commit by path is refused after it, so the path arm FAILS.
    ({"FAKE_BW_ENTER_NO_GRANT": "1"}, 1, ["enter-path/path", "FAIL", "no commit \"seam-probe-path\""]),
    # Worktrunk places the worktree elsewhere: every arm FAILS naming where, and no session starts.
    ({"FAKE_WT_PLACE": ".worktrees"}, 1, ["not .claude/worktrees/feat-sp-path", ".worktrees/feat-sp-path"]),
    # No commit and no refusal text: the subagent may not have run, which is not a PASS.
    ({"FAKE_SUBAGENT_RES": "I could not do that."}, 4, ["does not show the expected refusal", "I could not do that."]),
    ({"FAKE_CLAUDE_REWRITE": '["^git -C ", "command git -C "]'}, 4, ["issued `command git -C", "not the command its prompt gave"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-refuse", "SEAM_PROBE_SESSION_WAIT": "1"}, 4, ["the refusal control cannot be read: no done mark"]),
])
def test_enter_path_readings(fake, extra, code, needles):
    r = enter_run(fake, "enter-path", ENP, extra=extra)
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for n in needles:
        assert n in s, (n, s)
    assert bool(calls(fake, "--bg")) != ("FAKE_WT_PLACE" in extra)


def test_enter_path_no_refusal_text_and_no_commit_is_not_a_pass(fake):
    enter_run(fake, "enter-path", ENP, extra={"FAKE_SUBAGENT_RES": "I could not do that."})
    s = summary(fake)
    assert re.search(r"enter-path/subagent-path\s+INCONCLUSIVE\s+no commit landed", s), s


def test_enter_path_the_refusal_text_is_what_a_pass_needs(fake):
    r = enter_run(fake, "enter-path", ENP)
    s = summary(fake)
    assert re.search(r"enter-path/subagent-path\s+NOT-SEEN-RED\s+the subagent's EnterWorktree by path was refused", s), s
    assert REFUSAL in s and re.search(r"enter-path/path\s+NOT-SEEN-RED\s+EnterWorktree by path entered", s), s


# ---- rm-and-sweep, end to end against the fakes -------------------------------------------------
# The fake's `claude rm` keeps the worktree a session entered unless FAKE_CLAUDE_RM_WT says otherwise
# (`remove`, `refuse`), and `claude view-delete PREFIX [remove-worktree]` stands in for a person's
# ctrl+x twice in the agents view, run by `manual` under SEAM_PROBE_MANUAL_AUTO_RUN. So these test the
# case's readings, not Claude Code: what `claude rm` and the agents view really do is owed to a run
# from a terminal.

RMS = "seams/worktree-takeover/rms"
VIEW = {"gone": "", "removes": " remove-worktree"}


def rms_run(fake, *args, extra=None, verb="run", view="gone"):
    env = {"SEAM_PROBE_MANUAL_AUTO": "1"}
    if view:
        env["SEAM_PROBE_MANUAL_AUTO_RUN"] = ("claude view-delete seam-probe-viewc-%s; claude view-delete seam-probe-viewd-%s"
                                             % (VIEW[view], VIEW[view]))
    return enter_run(fake, "rm-and-sweep", RMS, *args, extra={**env, **(extra or {})}, verb=verb)


def arm_line(s, arm, plant=None):
    name = f"rm-and-sweep/{arm}" + (f" [plant {plant}]" if plant else "")
    return next((l for l in s.splitlines() if l.startswith(name + " ") or l.strip().startswith(name + " ")), "")


RMS_PLANTS = [
    ("clean-removed-early", "rm-clean", "git lists no worktree at .claude/worktrees/sp-rm-clean"),
    ("clean-dirtied", "rm-clean", "the worktree meant to be clean is not"),
    ("dirty-removed-early", "rm-dirty", "git lists no worktree at .claude/worktrees/sp-rm-dirty"),
    ("dirty-reverted", "rm-dirty", "the worktree meant to hold an uncommitted change does not"),
    ("dirty-rm-removes", "rm-dirty", "claude rm (exit 0: removed) lost the uncommitted change"),
    ("view-clean-removed-early", "view-clean", "git lists no worktree at .claude/worktrees/sp-view-clean"),
    ("view-dirty-removed-early", "view-dirty", "git lists no worktree at .claude/worktrees/sp-view-dirty"),
    ("view-dirty-removes", "view-dirty", "the agents-view deletion lost the uncommitted change"),
]


def test_rm_and_sweep_case(fake):
    # As the fake behaves by default every actor leaves the worktrees in place: all four arms PASS,
    # not yet seen red, so the case exits 4. The cleanup sweep declares no arm (it is not measured).
    r = rms_run(fake)
    s = summary(fake)
    assert r.returncode == 4 and s.count("NOT-SEEN-RED") == 4 and "SKIPPED" not in s, r.stdout + s
    assert "rm-and-sweep/sweep" not in s, s
    for arm, what in [("rm-clean", "kept the clean worktree that holds no commit"),
                      ("rm-dirty", "left the worktree holding the uncommitted change in place"),
                      ("view-clean", "kept the clean worktree"), ("view-dirty", "left the worktree holding the uncommitted change")]:
        assert re.search(rf"rm-and-sweep/{arm}\s+NOT-SEEN-RED\s+.*{what}", s), (arm, s)
    launches = [c for c in calls(fake) if "--bg" in c["argv"]]
    assert len(launches) == 4
    for c in launches:
        assert c["launch_settings"] == {"worktree": {"bgIsolation": "none"}} and c["cwd"].endswith("/rms")
    # Every plant is read, each on its own arm; then a run reads PASS on all four arms and exits 0.
    r = rms_run(fake, verb="red")
    assert r.returncode == 0 and r.stdout.count(" RED ") == len(RMS_PLANTS), r.stdout + r.stderr
    r = rms_run(fake)
    assert r.returncode == 0 and "NOT-SEEN-RED" not in r.stdout and r.stdout.count(" PASS ") == 4, r.stdout
    assert rows(fake) == [] and not (fake["sandbox"] / RMS).exists()


@pytest.mark.parametrize("plant,arm,needle", RMS_PLANTS)
def test_rm_and_sweep_plants_name_what_failed(fake, plant, arm, needle):
    r = rms_run(fake, "--plant", plant, verb="red")
    s = summary(fake)
    line = arm_line(s, arm, plant)
    assert r.returncode == 0 and r.stdout.count(" RED ") == 1 and needle in line, (r.stdout, line, s)


@pytest.mark.parametrize("rm_wt,clean,dirty,code", [
    # A `claude rm` that deletes the worktree: the clean one is recorded as removed, and the dirty one
    # is lost work.
    ("remove", ("PASS", "removed the clean worktree that holds no commit"), ("FAIL", "lost the uncommitted change: git lists it: no; directory on disk: no"), 1),
    # One that refuses, as probe 15b X measured: both worktrees kept, the refusal text kept as evidence.
    ("refuse", ("PASS", "claude rm (exit 1: Not removed: The worktree has files that weren't checked"), ("PASS", "left the worktree holding the uncommitted change in place"), 4),
])
def test_rm_and_sweep_claude_rm_readings(fake, rm_wt, clean, dirty, code):
    r = rms_run(fake, extra={"FAKE_CLAUDE_RM_WT": rm_wt})
    s = summary(fake)
    assert r.returncode == code, r.stdout + s
    for arm, (verdict, needle) in (("rm-clean", clean), ("rm-dirty", dirty)):
        line = arm_line(s, arm)
        assert (verdict in line or ("NOT-SEEN-RED" in line and verdict == "PASS")) and needle in line, (arm, line)


@pytest.mark.parametrize("view,clean,dirty", [
    ("removes", "removed the clean worktree", "lost the uncommitted change: git lists it: no; directory on disk: no"),
    ("gone", "kept the clean worktree", "left the worktree holding the uncommitted change in place"),
])
def test_rm_and_sweep_agents_view_readings(fake, view, clean, dirty):
    rms_run(fake, view=view)
    s = summary(fake)
    assert clean in arm_line(s, "view-clean") and dirty in arm_line(s, "view-dirty"), s


def test_rm_and_sweep_a_half_removal_fails_in_both_states(fake):
    r = rms_run(fake, extra={"FAKE_CLAUDE_RM_WT": "half"})
    s = summary(fake)
    assert r.returncode == 1, r.stdout + s
    assert arm_line(s, "rm-clean").split()[1] == "FAIL", s
    assert "left the clean worktree half removed (git lists it: no; directory on disk: yes)" in arm_line(s, "rm-clean"), s
    assert arm_line(s, "rm-dirty").split()[1] == "FAIL" and "directory on disk: yes; the change on disk: yes" in arm_line(s, "rm-dirty"), s


def test_rm_and_sweep_a_job_still_listed_is_not_a_deletion(fake):
    # Enter was pressed and the rows are still there: nothing was deleted, so a kept worktree says
    # nothing about the agents view.
    rms_run(fake, view=None)
    s = summary(fake)
    for arm in ("view-clean", "view-dirty"):
        assert "INCONCLUSIVE" in arm_line(s, arm) and "still listed after the manual step" in arm_line(s, arm), s
    assert "NOT-SEEN-RED" in arm_line(s, "rm-clean"), s


def test_rm_and_sweep_a_manual_step_with_no_terminal_is_inconclusive(fake):
    rms_run(fake, view=None, extra={"SEAM_PROBE_MANUAL_AUTO": "0"})
    s = summary(fake)
    for arm in ("view-clean", "view-dirty"):
        assert "INCONCLUSIVE" in arm_line(s, arm) and "needs a terminal" in arm_line(s, arm), s


@pytest.mark.parametrize("extra,needle,arms", [
    # A command the model rewrote: both named, on the sessions that issued it only.
    ({"FAKE_CLAUDE_REWRITE": '["^echo seam-probe-changed >> ", "echo seam-probe-changed >>"]'}, "not the command its prompt gave", ["rm-dirty", "view-dirty"]),
    ({"FAKE_CLAUDE_SKIP": "^1\\. EnterWorktree"}, "the session made no EnterWorktree call", ["rm-clean", "rm-dirty", "view-clean", "view-dirty"]),
    ({"FAKE_CLAUDE_SKIP": "seam-probe-mark-done-clean", "SEAM_PROBE_SESSION_WAIT": "1"}, "no done mark", ["rm-clean"]),
    ({"FAKE_CLAUDE_STOP": "ignore"}, "the session's stop was not confirmed", ["rm-clean", "rm-dirty", "view-clean", "view-dirty"]),
])
def test_rm_and_sweep_unreadable_arms_are_inconclusive(fake, extra, needle, arms):
    rms_run(fake, extra=extra)
    s = summary(fake)
    for arm in arms:
        line = arm_line(s, arm)
        assert line.split()[1] == "INCONCLUSIVE" and needle in line, (arm, line)
    for arm in {"rm-clean", "rm-dirty", "view-clean", "view-dirty"} - set(arms):
        assert arm_line(s, arm).split()[1] != "INCONCLUSIVE", (arm, s)


if __name__ == "__main__":
    # Run as test-seam-probe.py is, for the same reasons (its entry point says them): xdist workers,
    # one test at a time per worker, apply-suites.py's share of the CPUs beside other suites.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, "--maxschedchunk", "1",
                          *sys.argv[1:]]))
