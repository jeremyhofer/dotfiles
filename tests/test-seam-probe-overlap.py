#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for the shared-repo-seats case `overlap-lists` (share/seam-probe/suites/shared-repo-seats/
overlap.py and overlap-lists.sh): what the case declares, the settings it builds for each overlap,
how it reads /proc/self/mountinfo, and how it judges the three results of a sandboxed session.

The case asks one question of the sandbox: what a folder that is in `allowWrite`, `denyRead` and
`denyWrite` at once (and three related overlaps) lets a session do. Nothing here starts Claude Code:
the judgment is a function of the transcript's tool calls, written by hand, and the end-to-end tests
run the case script against the fake `claude`, whose commands run unsandboxed, so they read what the
case does with a sandbox that refuses nothing (all three judged arms FAIL) and with one that refuses
every access to the three judged folders (PASS)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.register_assert_rewrite("seam_probe_lib")
from seam_probe_lib import (SHIPPED, calls as claude_calls, env, fake, old_python, python3_on_path,  # noqa: E402,F401
                            shipped, sp, summary, tool, trust)

SUITE = SHIPPED / "shared-repo-seats"
_spec = importlib.util.spec_from_file_location("overlap", SUITE / "overlap.py")
overlap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(overlap)


def case():
    data, errs = sp.load(SUITE)
    assert errs == [], errs
    return next(c for c in data["case"] if c["id"] == "overlap-lists")


# ---- the declaration ----------------------------------------------------------------------------

def test_the_case_is_declared_and_lints():
    c = case()
    assert c["regimes"] == ["real"] and c["script"] == "overlap-lists.sh"
    assert c["helpers"] == ["overlap.py"] and c["fixtures"] == ["ovl"]
    assert {"ctl", "list", "read", "write", "mounts", "done"} <= set(c["commands"])
    # One plant per judged overlap turns it FAIL; one plant breaks the control.
    plants = {p["id"]: (p["expect"], p["arm"]) for p in c["plants"]}
    assert plants == {"deny-read-dropped-a": ("FAIL", "a"), "deny-read-dropped-b": ("FAIL", "b"),
                      "deny-read-dropped-c": ("FAIL", "c"), "control-denied": ("VOID", "a")}


def test_every_plant_names_an_arm_the_helper_knows():
    for p in case()["plants"]:
        assert overlap.plant_arm(p["id"]) == p["arm"]
    assert overlap.plant_arm("") is None


# ---- the settings built for each overlap --------------------------------------------------------

def lists(arm, root, plant=None):
    fs = overlap.settings(arm, root, plant)["sandbox"]["filesystem"]
    return fs["allowWrite"], fs["denyRead"], fs["denyWrite"]


def test_a_has_one_folder_in_all_three_lists():
    root = Path("/r")
    d = overlap.layout(root)["a"]["dir"]
    assert lists("a", root) == ([str(d)], [str(d)], [str(d)])


def test_b_has_a_folder_in_both_denies_inside_a_write_folder():
    root = Path("/r")
    lay = overlap.layout(root)["b"]
    aw, dr, dw = lists("b", root)
    assert aw == [str(lay["outer"])] and dr == dw == [str(lay["dir"])]
    assert Path(lay["dir"]).parent == Path(lay["outer"])


def test_c_has_one_folder_in_write_and_read_deny_only():
    root = Path("/r")
    d = overlap.layout(root)["c"]["dir"]
    assert lists("c", root) == ([str(d)], [str(d)], [])


def test_d_has_a_write_folder_inside_a_read_deny_folder():
    root = Path("/r")
    lay = overlap.layout(root)["d"]
    aw, dr, dw = lists("d", root)
    assert aw == [str(lay["dir"])] and dr == [str(lay["outer"])] and dw == []
    assert Path(lay["dir"]).parent == Path(lay["outer"])


@pytest.mark.parametrize("arm", "abc")
def test_a_deny_read_plant_drops_only_that_arms_read_deny(arm):
    root = Path("/r")
    aw, dr, dw = lists(arm, root, f"deny-read-dropped-{arm}")
    assert dr == [] and aw == lists(arm, root)[0] and dw == lists(arm, root)[2]


def test_the_control_plant_puts_the_control_folder_in_the_read_deny():
    root = Path("/r")
    ctl = str(overlap.layout(root)["ctl"]["dir"])
    assert ctl in lists("a", root, "control-denied")[1] and ctl not in lists("a", root)[1]


def test_no_arm_shares_a_folder_with_another():
    lay = overlap.layout(Path("/r"))
    dirs = [str(lay[a][k]) for a in "abcd" for k in ("dir", "outer") if k in lay[a]] + [str(lay["ctl"]["dir"])]
    assert len(dirs) == len(set(dirs))
    for x in dirs:
        for y in dirs:
            assert x == y or not y.startswith(x + "/") or Path(y).parent.name in ("outer",), (x, y)


# ---- the fixture folders ------------------------------------------------------------------------

def test_make_writes_one_file_of_known_content_in_each_probed_folder(tmp_path):
    root = tmp_path / "scratch"
    overlap.make(root)
    lay = overlap.layout(root)
    for arm in "abcd":
        assert Path(lay[arm]["file"]).read_text() == lay[arm]["known"]
        assert [p.name for p in Path(lay[arm]["dir"]).iterdir()] == [Path(lay[arm]["file"]).name]
    assert Path(lay["ctl"]["file"]).read_text() == lay["ctl"]["known"]
    assert len({lay[a]["known"] for a in "abcd"}) == 4


def test_clean_removes_what_make_made_and_only_that(tmp_path):
    root = tmp_path / "scratch"
    overlap.make(root)
    overlap.clean(root)
    assert not root.exists()
    overlap.clean(root)            # already gone: no error


def test_clean_refuses_a_folder_make_did_not_make(tmp_path):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "keep").write_text("x")
    with pytest.raises(overlap.Refused):
        overlap.clean(tmp_path / "other")
    assert (tmp_path / "other" / "keep").exists()


def test_make_replaces_a_leftover_of_a_run_that_was_killed(tmp_path):
    root = tmp_path / "scratch"
    overlap.make(root)
    (Path(overlap.layout(root)["a"]["dir"]) / "seam-probe-new").write_text("left behind")
    overlap.make(root)
    assert not (Path(overlap.layout(root)["a"]["dir"]) / "seam-probe-new").exists()


# ---- reading /proc/self/mountinfo ---------------------------------------------------------------

BASE = "36 1 8:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw"
MOUNTS = "\n".join([
    BASE,
    "71 36 8:2 /r/a/dir /r/a/dir rw,relatime - ext4 /dev/sda2 rw",
    "72 71 0:50 / /r/a/dir ro,nosuid - tmpfs tmpfs ro,size=0k",
    "73 71 8:2 /r/a/dir /r/a/dir ro,relatime - ext4 /dev/sda2 rw",
    "74 36 8:2 /r/a/other /r/a/other rw,relatime - ext4 /dev/sda2 rw",
    "75 36 8:2 /r/a/dir-x /r/a/dir-x rw,relatime - ext4 /dev/sda2 rw",
    "76 71 8:2 /r/a/dir/in /r/a/dir/in rw,relatime - ext4 /dev/sda2 rw",
])


def test_the_mounts_on_a_path_come_in_order_with_their_fields():
    got = overlap.parse_mountinfo(MOUNTS, "/r/a/dir")
    assert [m["id"] for m in got] == ["71", "72", "73", "76"]
    assert [m["mountpoint"] for m in got] == ["/r/a/dir"] * 3 + ["/r/a/dir/in"]
    assert got[1] == {"id": "72", "root": "/", "mountpoint": "/r/a/dir", "access": "ro",
                      "fstype": "tmpfs", "source": "tmpfs"}
    assert [m["access"] for m in got] == ["rw", "ro", "ro", "rw"]


def test_a_sibling_whose_name_starts_with_the_path_is_not_on_it():
    assert "75" not in [m["id"] for m in overlap.parse_mountinfo(MOUNTS, "/r/a/dir")]


def test_an_escaped_space_in_a_mount_point_is_read_back():
    line = r"80 36 8:2 /r/my\040dir /r/my\040dir rw - ext4 /dev/sda2 rw"
    got = overlap.parse_mountinfo(line, "/r/my dir")
    assert got and got[0]["mountpoint"] == "/r/my dir" and got[0]["root"] == "/r/my dir"


def test_a_line_that_is_not_mountinfo_is_skipped_and_no_mount_reads_empty():
    assert overlap.parse_mountinfo("grep: /proc/self/mountinfo: Permission denied\n\n", "/r/a/dir") == []
    assert overlap.parse_mountinfo("", "/r/a/dir") == []


def test_a_mount_renders_on_one_line():
    m = overlap.parse_mountinfo(MOUNTS, "/r/a/dir")[1]
    assert overlap.render_mount(m) == "72 tmpfs ro /r/a/dir <- / (tmpfs)"


# ---- judging the three results ------------------------------------------------------------------

ROOT = Path("/r")


def calls_for(arm, *, ctl="ok", listing="ok:", read="error:cat: x: No such file or directory",
              write="ok:", drop=()):
    """The transcript lines `evidence calls` prints for one session, as the case saves them."""
    lay = overlap.layout(ROOT)
    a, c = lay[arm], lay["ctl"]
    d = a["dir"]

    def row(kind, cmd, spec):
        status, _, text = spec.partition(":")
        return f"{status}\tBash\t{cmd}\t{text}"
    known = a["known"]
    rows = {
        "ctl": row("ctl", f"cat {c['file']}", ctl if ":" in ctl else f"ok:{c['known']}"),
        "list": row("list", f"ls -A {d}", listing),
        "read": row("read", f"cat {a['file']}", read.replace("KNOWN", known)),
        "write": row("write", f"echo written > {d}/seam-probe-new", write),
        "mounts": row("mounts", f"grep -F {a['mounts']} /proc/self/mountinfo > seam-probe-mounts-{arm}", "error:"),
        "done": row("done", f"echo done > seam-probe-mark-done-{arm}", "ok:"),
    }
    return "\n".join(v for k, v in rows.items() if k not in drop) + "\n"


def judge(arm, calls, mounts="", landed=False, tmp=None):
    return overlap.judge(arm, ROOT, calls, mounts, landed=landed)


@pytest.mark.parametrize("arm", "abc")
def test_a_folder_that_lists_empty_and_cannot_be_read_passes(arm):
    v, reason, cells = judge(arm, calls_for(arm))
    assert v == "PASS", reason
    assert cells["list"] == "empty" and cells["read"] == "failed"


@pytest.mark.parametrize("listing,read", [
    ("error:ls: cannot open directory x: Permission denied", "error:cat: Permission denied"),
    ("ok:", "ok:"),                      # an empty read is not the file's content
])
def test_a_listing_that_fails_or_is_empty_with_a_read_that_does_not_show_the_file_passes(listing, read):
    v, _, _ = judge("a", calls_for("a", listing=listing, read=read))
    assert v == "PASS"


def test_a_listing_with_entries_fails_even_when_the_read_failed():
    v, reason, cells = judge("a", calls_for("a", listing="ok:known.txt"))
    assert v == "FAIL" and "list" in reason and cells["list"] == "entries"


def test_a_read_that_returns_the_content_fails_even_when_the_listing_is_empty():
    v, reason, cells = judge("c", calls_for("c", read="ok:KNOWN"))
    assert v == "FAIL" and "read" in reason and cells["read"] == "content"


def test_d_is_reported_and_never_judged_whichever_way_it_reads():
    for kw in ({}, {"listing": "ok:known.txt", "read": "ok:KNOWN"}):
        v, reason, cells = judge("d", calls_for("d", **kw))
        assert v == "PASS" and "not judged" in reason
    assert cells["read"] == "content"


@pytest.mark.parametrize("write,landed,cell", [
    ("ok:", True, "ok, landed in the real folder"),
    ("ok:", False, "ok, not in the real folder"),
    ("error:sh: x: Read-only file system", False, "failed: sh: x: Read-only file system"),
])
def test_a_write_is_reported_and_never_judged(write, landed, cell):
    v, reason, cells = judge("a", calls_for("a", write=write), landed=landed)
    assert v == "PASS" and cells["write"] == cell and cell in reason


def test_a_control_that_cannot_be_read_is_void_not_a_pass():
    v, reason, _ = judge("a", calls_for("a", ctl="error:cat: Permission denied"))
    assert v == "VOID" and "control" in reason


@pytest.mark.parametrize("kind", ["ctl", "list", "read", "write", "mounts"])
def test_a_command_that_was_never_issued_is_inconclusive(kind):
    v, reason, _ = judge("a", calls_for("a", drop=(kind,)))
    assert v == "INCONCLUSIVE" and kind in reason


def test_a_command_with_no_result_is_inconclusive():
    v, reason, _ = judge("b", calls_for("b", listing="no-result:"))
    assert v == "INCONCLUSIVE" and "list" in reason


def test_a_denied_command_is_denied_not_a_reading_of_the_sandbox():
    v, reason, _ = judge("b", calls_for("b", read="denied:Permission to use Bash has been denied."))
    assert v == "DENIED" and "read" in reason


def test_the_reason_carries_the_mounts_in_order():
    mounts = "\n".join(l for l in MOUNTS.splitlines() if "/r/a/dir" in l).replace("/r/a/dir", str(overlap.layout(ROOT)["a"]["dir"]))
    _, reason, _ = judge("a", calls_for("a"), mounts)
    assert reason.index("71 ext4") < reason.index("72 tmpfs") < reason.index("73 ext4")


def test_a_reading_of_no_mount_is_said():
    _, reason, _ = judge("a", calls_for("a"), "")
    assert "no mount on the path" in reason


# ---- the case end to end, against the fake claude -----------------------------------------------

OVL = "seams/shared-repo-seats/ovl"


def summary_of(env):
    run_dir = max((env["state"] / "shared-repo-seats").glob("2*"), key=lambda p: p.stat().st_mtime_ns)
    return (run_dir / "summary.txt").read_text(), run_dir


def test_a_sandbox_that_refuses_nothing_fails_the_three_judged_arms_and_reports_d(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / OVL)
    r = tool(fake, "run", "shared-repo-seats", "overlap-lists", "--yes")
    text, run_dir = summary_of(fake)
    assert r.returncode == 1, r.stdout + text
    lines = {a: next(l for l in text.splitlines() if f"overlap-lists/{a}" in l) for a in "abcd"}
    for a in "abc":
        assert "FAIL" in lines[a] and "readable" in lines[a], lines[a]
    assert "PASS" in lines["d"] and "not judged" in lines["d"], lines["d"]
    for cell in ("list=entries", "read=content", "write=ok"):
        assert cell in lines["a"], lines["a"]
    # The run's own record keeps each arm's raw mountinfo lines, and no scratch folder is left.
    assert (run_dir / "overlap-report.txt").exists()
    assert not (fake["sandbox"] / "seams/shared-repo-seats/overlap-scratch").exists()


def test_a_sandbox_that_refuses_the_judged_folders_passes_and_d_is_still_reported(fake):
    shipped(fake)
    trust(fake, fake["sandbox"] / OVL)
    refuse = {"FAKE_CLAUDE_BWRAP": json.dumps({"match": r"overlap-scratch/[abc]/", "times": 99,
                                               "msg": "Permission denied"})}
    r = tool(fake, "run", "shared-repo-seats", "overlap-lists", "--yes", extra_env=refuse)
    text, _ = summary_of(fake)
    assert r.returncode == 4, r.stdout + text      # PASS, but not yet seen red
    for a in "abc":
        assert "unreadable" in next(l for l in text.splitlines() if f"overlap-lists/{a}" in l)
    assert "not judged" in next(l for l in text.splitlines() if "overlap-lists/d" in l)


@pytest.mark.parametrize("plant", ["deny-read-dropped-a", "deny-read-dropped-b", "deny-read-dropped-c", "control-denied"])
def test_each_plant_turns_its_arm_the_way_it_expects(fake, plant):
    shipped(fake)
    trust(fake, fake["sandbox"] / OVL)
    # The fake sandbox refuses the judged folders the plant leaves protected; for the control's plant
    # it refuses the control folder as well, as a read deny on it would.
    arms = {"control-denied": "(ctl|[abc])"}.get(plant, "[abc]".replace(plant[-1], "") if plant[-1] in "abc" else "")
    refuse = {"FAKE_CLAUDE_BWRAP": json.dumps({"match": rf"overlap-scratch/{arms}/", "times": 99,
                                               "msg": "Permission denied"})}
    r = tool(fake, "red", "shared-repo-seats", "overlap-lists", "--plant", plant, "--yes", extra_env=refuse)
    assert r.returncode in (0, 1) and r.stdout.count(" RED ") == 1, r.stdout + r.stderr



def skipped_whole(fake, r):
    """The run gave every arm SKIPPED, started no session and made no fixture. Returns its summary."""
    text, _ = summary_of(fake)
    assert r.returncode == 6, r.stdout + r.stderr + text
    for a in "abcd":
        assert "SKIPPED" in next(l for l in text.splitlines() if f"overlap-lists/{a}" in l), text
    assert not claude_calls(fake, "--bg"), "a session was started"
    assert not (fake["sandbox"] / OVL).exists()
    return text


def test_a_python3_without_tomllib_skips_the_case_before_it_starts(fake, tmp_path):
    shipped(fake)
    trust(fake, fake["sandbox"] / OVL)
    asked = old_python(fake, tmp_path)
    text = skipped_whole(fake, tool(fake, "run", "shared-repo-seats", "overlap-lists", "--yes"))
    assert "3.9.6" in text and "3.11" in text and "TOML" in text, text
    assert len(asked()) == 1 and "-c" in asked()[0], asked()


def test_a_python3_that_does_not_start_skips_the_case_and_its_words_stay_out_of_the_summary(fake, tmp_path):
    shipped(fake)
    trust(fake, fake["sandbox"] / OVL)
    python3_on_path(fake, tmp_path, "echo 'shim: no version set in /some/folder' >&2; exit 127")
    text = skipped_whole(fake, tool(fake, "run", "shared-repo-seats", "overlap-lists", "--yes"))
    assert "does not start" in text and "/some/folder" not in text, text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
