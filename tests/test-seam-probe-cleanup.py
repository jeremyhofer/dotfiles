#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for what seam-probe's clean-up may remove, stop and signal. A session can write the run's
record and the fixture root, so these forge both and check that everything outside survives. Claude
Code is the fake of `seam_probe_lib.py`; every process signalled is one a test started, and every
removal is inside the test's own temporary directory."""
import errno
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.register_assert_rewrite("seam_probe_lib")
from seam_probe_lib import (  # noqa: E402
    EMPTY_ROSTER, PLAIN, SHIPPED, UUID_A, UUID_B, calls, env, fake, make_suite, rows, sp, tool,
)

BUILD = 'repo=$("$sp" fixture repo f1) || { "$sp" verdict INCONCLUSIVE refused; exit 0; }\n'
LAUNCH = '"$sp" session launch s1 --regime real --cwd "$repo" -- go\n'
DONE = '"$sp" verdict FAIL x\n'
# A wait a test ends by making `go`, with a bound, so a script whose tool was killed ends by itself.
WAIT = ('touch "$SEAM_PROBE_SUITE_DIR/ready"\n'
        'for i in $(seq 600); do [ -e "$SEAM_PROBE_SUITE_DIR/go" ] && break; sleep 0.1; done\n')


def root_of(env):
    return env["sandbox"] / "seams/s"


def decoy_fixture(folder):
    """A folder that looks like a fixture this tool made, holding a file that must survive."""
    folder.mkdir(parents=True)
    (folder / sp.MARKER).write_text("seam-probe fixture\n")
    (folder / "keep.txt").write_text("work")
    return folder


def until(said, seconds=60):
    end = time.time() + seconds
    while not said() and time.time() < end:
        time.sleep(0.05)
    assert said()


def start(env, extra=None, args=()):
    """A run of suite `s`, started so that Ctrl-C (SIGINT) reaches it whatever this process inherits."""
    return subprocess.Popen([str(PLAIN), "run", "s", "--yes", *args], env=dict(env["env"], **(extra or {})),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))


def transcript(env, project, uuid):
    f = env["cfg"] / "projects" / project / f"{uuid}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text('{"type": "assistant"}\n')
    return f


def stranger_row(env, **more):
    """A session of the person's own, outside every fixture."""
    home = env["tmp"] / "a-project"
    home.mkdir(exist_ok=True)
    row = {"id": "cafe1234", "sessionId": UUID_A, "name": "mine", "cwd": str(home), "state": "idle", **more}
    env["rows"].parent.mkdir(parents=True, exist_ok=True)
    env["rows"].write_text(json.dumps([row]))
    return row


@pytest.fixture
def sleeper():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield p
    p.kill()
    p.wait()


# ---- the record decides nothing ----------------------------------------------------------------

def test_a_forged_record_removes_and_stops_nothing_outside(fake, tmp_path):
    root = root_of(fake)
    # An outside repository with a worktree that holds uncommitted work.
    repo, wt = tmp_path / "work", tmp_path / "work-wt"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q", "-b", "main", str(repo)],
                 ["-C", str(repo), "commit", "-q", "--allow-empty", "-m", "c"],
                 ["-C", str(repo), "worktree", "add", "-q", "-b", "side", str(wt)]):
        subprocess.run([*git, *args], env=fake["env"], check=True)
    (wt / "uncommitted").write_text("work")
    # A file and a folder in the fixture root that no suite.toml lists.
    mine = decoy_fixture(root / "mine")
    (mine / ".git").mkdir()
    (root / "notes.txt").write_text("work")
    # Another project's transcript, reached by an id with `..` through a planted link.
    other = transcript(fake, "-home-someone", UUID_B)
    stranger_row(fake)
    key = sp.project_key(root) + "-x"
    (fake["cfg"] / "projects" / key).symlink_to(other.parent)
    forged = [{"kind": "worktree", "repo": str(repo), "path": str(wt)},
              {"kind": "fixture", "path": str(mine)}, {"kind": "file", "path": str(root / "notes.txt")},
              {"kind": "doubt", "path": str(mine)},
              {"kind": "session", "name": "victim", "id": "cafe1234", "uuid": UUID_A, "cwd": str(root / "f1")},
              {"kind": "session", "name": "trav", "id": "dead0001", "uuid": f"../{key}/{UUID_B}"}]
    body = (BUILD + 'cat "$SEAM_PROBE_SUITE_DIR/forged" >> "$SEAM_PROBE_RUN"\n' + LAUNCH
            + '"$sp" session launch s2 --regime real --cwd "$repo" -- go\n'
            # s2's own lines are taken out again, as a session that hides from clean-up would.
            'grep -v \'"name": "s2"\' "$SEAM_PROBE_RUN" > rest; cat rest > "$SEAM_PROBE_RUN"\n' + DONE)
    d = make_suite(fake, {"c": (body, '"real"')})
    (d / "forged").write_text("".join(json.dumps(e) + "\n" for e in forged))
    r = tool(fake, "run", "s", "--yes")
    assert (wt / "uncommitted").read_text() == "work", r.stdout + r.stderr
    assert (root / "notes.txt").exists() and (mine / ".git").is_dir() and (mine / "keep.txt").exists()
    assert other.exists(), "another project's transcript was deleted"
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm") and c["argv"][1] == "cafe1234"]
    # Both sessions of the run are gone, the one whose record line was deleted too.
    assert [x["id"] for x in rows(fake)] == ["cafe1234"], (rows(fake), r.stdout)
    assert not (root / "f1").exists()


def test_a_session_verb_acts_on_no_row_but_this_runs_own(fake, tmp_path, sleeper):
    stranger_row(fake)
    records = tmp_path / "pids"
    records.mkdir()
    (records / "1.json").write_text(json.dumps({"pid": sleeper.pid, "sessionId": UUID_A, "status": "idle"}))
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps(EMPTY_ROSTER))
    forge = ('printf \'{"kind": "session", "name": "%s", "id": "cafe1234", "uuid": "' + UUID_A + '"}\\n\' '
             '"$1" >> "$SEAM_PROBE_RUN"\n')
    body = (BUILD + LAUNCH + "forge() {\n" + forge + "}\n"
            "forge s1; forge victim\n"
            'for verb in term stop rm; do "$sp" session "$verb" victim >> "$SEAM_PROBE_SUITE_DIR/out"; done\n'
            'for verb in term resume stop; do "$sp" session "$verb" s1 >> "$SEAM_PROBE_SUITE_DIR/own"; done\n' + DONE)
    d = make_suite(fake, {"c": (body, '"real"')})
    r = tool(fake, "run", "s", "--yes", extra_env={"SEAM_PROBE_PID_RECORDS": str(records),
                                                   "SEAM_PROBE_DAEMON_ROSTER": str(roster),
                                                   "SEAM_PROBE_TERM_WAIT": "1"})
    assert sleeper.poll() is None, "a process of another session was signalled"
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm") and c["argv"][1] == "cafe1234"], r.stdout
    assert not [c for c in calls(fake) if UUID_A in c["argv"]]
    assert "claude stop cafe1234" in (d / "out").read_text()
    assert [x["id"] for x in rows(fake)] == ["cafe1234"]


def test_a_row_with_this_runs_name_outside_the_fixtures_is_left_and_named(fake):
    stranger_row(fake)
    move = ('python3 - "$FAKE_CLAUDE_STATE/rows.json" <<\'PY\'\n'
            'import json, sys\n'
            'rows = json.load(open(sys.argv[1]))\n'
            'for r in rows:\n'
            '    if r["name"].startswith("seam-probe-s1-"): r["cwd"] = rows[0]["cwd"]\n'
            'json.dump(rows, open(sys.argv[1], "w"))\n'
            'PY\n')
    body = BUILD + LAUNCH + move + '"$sp" session stop s1 > "$SEAM_PROBE_SUITE_DIR/out"\n' + DONE
    d = make_suite(fake, {"c": (body, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm")], r.stdout + r.stderr
    assert "claude stop " in (d / "out").read_text()
    assert "CLEANUP-FAILED" in r.stdout and "claude rm " in r.stdout, r.stdout
    assert len(rows(fake)) == 2


def test_a_transcript_behind_a_linked_project_folder_is_left(fake, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    swap = ('d=$(dirname "$(ls "$CLAUDE_CONFIG_DIR"/projects/*/*.jsonl | head -1)")\n'
            'mv "$d" "$SEAM_PROBE_SUITE_DIR/moved"; cp -R "$SEAM_PROBE_SUITE_DIR/moved" ' + str(elsewhere) +
            '; ln -s ' + str(elsewhere) + ' "$d"\n')
    make_suite(fake, {"c": (BUILD + LAUNCH + swap + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert len(list(elsewhere.glob("*.jsonl"))) == 1, "a transcript was deleted through a link\n" + r.stdout
    assert "CLEANUP-FAILED" in r.stdout and "unlink " in r.stdout, r.stdout


def test_the_transcript_of_a_session_the_case_removed_is_still_cleared(fake):
    make_suite(fake, {"c": (BUILD + LAUNCH + '"$sp" session rm s1 >/dev/null\n' + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert not list((fake["cfg"] / "projects").glob("*/*.jsonl")), r.stdout + r.stderr
    assert len(list(fake["state"].glob("s/*/transcript-c-s1.jsonl"))) == 1


# ---- the held root ------------------------------------------------------------------------------

@pytest.mark.parametrize("linked", ["sandbox", "sandbox/seams", "sandbox/seams/s"])
def test_a_link_in_place_of_a_folder_down_to_the_root_is_not_followed(env, tmp_path, linked):
    target = tmp_path / "decoy"
    rest = Path("sandbox/seams/s").relative_to(linked)
    decoy = decoy_fixture(target / rest / "f1")
    link = tmp_path / linked
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.exists():
        link.rmdir()
    link.symlink_to(target)
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert r.returncode == 2 and f"unlink {link}" in r.stderr, r.stdout + r.stderr
    assert (decoy / "keep.txt").read_text() == "work"
    assert sorted(p.name for p in decoy.iterdir()) == [sp.MARKER, "keep.txt"]


def test_a_link_in_place_of_a_fixture_is_named_with_the_command_that_removes_it(env, tmp_path):
    decoy = decoy_fixture(tmp_path / "decoy")
    body = BUILD + f'mv "$repo" "$repo.aside"; ln -s {decoy} "$repo"\n' + DONE
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert (decoy / "keep.txt").exists()
    path = root_of(env) / "f1"
    assert "CLEANUP-FAILED" in r.stdout and re.search(rf"unlink {re.escape(str(path))}(?!/)", r.stdout), r.stdout
    assert path.is_symlink()


def test_a_root_swapped_for_a_link_during_the_case_loses_nothing_behind_it(env, tmp_path):
    decoy = decoy_fixture(tmp_path / "decoy/f1")
    body = (BUILD + 'mv "$SEAM_PROBE_FIXTURES" "$SEAM_PROBE_FIXTURES.aside"\n'
            f'ln -s {decoy.parent} "$SEAM_PROBE_FIXTURES"\n' + DONE)
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert (decoy / "keep.txt").exists(), r.stdout + r.stderr
    assert not (env["sandbox"] / "seams/s.aside/f1").exists()


def test_a_root_swapped_between_the_look_and_the_removal_loses_nothing_behind_it(env, tmp_path, monkeypatch):
    d = make_suite(env, {"c": (BUILD + DONE, '"none"')})
    decoy = decoy_fixture(tmp_path / "decoy/f1")
    root = root_of(env)
    for k, v in {**env["env"], "SEAM_PROBE_RUN": str(tmp_path / "l.jsonl"), "SEAM_PROBE_FIXTURES": str(root),
                 "SEAM_PROBE_SUITE_DIR": str(d), "SEAM_PROBE_CASE": "c"}.items():
        monkeypatch.setenv(k, v)
    assert sp.main(["fixture", "repo", "f1"]) == 0
    real, swapped = shutil.rmtree, []

    def rmtree(path, *a, **k):
        if Path(path).name == "f1" and not swapped:
            swapped.append(1)
            root.rename(root.with_name("s.aside"))
            root.symlink_to(decoy.parent)
        return real(path, *a, **k)
    monkeypatch.setattr(sp.shutil, "rmtree", rmtree)
    sp.main(["fixture", "repo", "f1"])
    assert swapped and (decoy / "keep.txt").exists()


def test_a_second_run_of_the_suite_stops_and_no_child_holds_the_lock(env):
    look = ('python3 - "$SEAM_PROBE_FIXTURES" > "$SEAM_PROBE_SUITE_DIR/fds" <<\'PY\'\n'
            'import fcntl, os, sys\n'
            'root = os.stat(sys.argv[1])\n'
            'held = []\n'
            'for n in range(3, 256):\n'
            '    try: s = os.fstat(n)\n'
            '    except OSError: continue\n'
            '    if (s.st_dev, s.st_ino) == (root.st_dev, root.st_ino): held.append(n)\n'
            'try:\n'
            '    fcntl.flock(os.open(sys.argv[1], os.O_RDONLY), fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
            '    print("unlocked", held)\n'
            'except BlockingIOError:\n'
            '    print("locked", held)\n'
            'PY\n')
    body = ('[ ! -e "$SEAM_PROBE_SUITE_DIR/ready" ] || { "$sp" verdict FAIL second; exit 0; }\n'
            + BUILD + look + 'echo work > "$repo/sentinel"\n' + WAIT + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    first = start(env)
    try:
        until((d / "ready").exists)
        r = tool(env, "run", "s", "--yes", timeout=60)
        assert r.returncode == 2 and "another run" in r.stderr, r.stdout + r.stderr
        assert (root_of(env) / "f1/sentinel").exists()
    finally:
        (d / "go").touch()
        first.communicate(timeout=60)
    assert (d / "fds").read_text().strip() == "locked []"


def test_a_refused_lock_stops_the_run_and_removes_nothing(env, monkeypatch, capsys):
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    left = decoy_fixture(root_of(env) / "f1")   # listed, so a run that went on would remove it
    for k, v in env["env"].items():
        monkeypatch.setenv(k, v)

    def refused(*_):
        raise OSError(errno.ENOTSUP, "Operation not supported")
    monkeypatch.setattr(fcntl, "flock", refused)
    assert sp.main(["run", "s", "--yes"]) == 2
    err = capsys.readouterr().err
    assert "was refused (Operation not supported)" in err and "Nothing was started or removed" in err, err
    assert (left / "keep.txt").read_text() == "work"


def test_an_unlisted_name_and_a_worktree_outside_its_repository_are_refused(env):
    body = (BUILD + 'n=zz\n"$sp" fixture repo "$n" >/dev/null 2>&1; echo "$?" > "$SEAM_PROBE_SUITE_DIR/name"\n'
            '"$sp" fixture worktree "$repo" w --path "$SEAM_PROBE_FIXTURES/out" >/dev/null 2>&1\n'
            'echo "$?" > "$SEAM_PROBE_SUITE_DIR/path"\n' + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    assert (d / "name").read_text().strip() == "2" and (d / "path").read_text().strip() == "2"
    assert not (root_of(env) / "zz").exists() and not (root_of(env) / "out").exists()


def test_fixture_folder_takes_only_a_listed_name_and_follows_no_link(env, tmp_path):
    decoy = decoy_fixture(tmp_path / "decoy/sub")
    body = ('"$sp" fixture folder box >/dev/null\n'
            f'ln -s {decoy.parent} "$SEAM_PROBE_FIXTURES/box/link"\n'
            '"$sp" fixture folder box/link/sub >/dev/null 2>"$SEAM_PROBE_SUITE_DIR/err"\n'
            'echo "$?" > "$SEAM_PROBE_SUITE_DIR/linked"\n'
            '"$sp" fixture remove other >/dev/null 2>&1; echo "$?" > "$SEAM_PROBE_SUITE_DIR/unlisted"\n' + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    (d / "suite.toml").write_text((d / "suite.toml").read_text() + 'folders = ["box"]\n')
    r = tool(env, "run", "s", "--yes")
    assert (d / "linked").read_text().strip() == "2" and "unlink " in (d / "err").read_text(), r.stdout
    assert (d / "unlisted").read_text().strip() == "2"
    assert (decoy / "keep.txt").exists() and not (root_of(env) / "box").exists()


def test_the_shipped_scripts_make_and_remove_only_listed_names():
    import tomllib
    for toml in SHIPPED.glob("*/suite.toml"):
        for case in tomllib.loads(toml.read_text())["case"]:
            listed = {*case.get("fixtures", []), *case.get("folders", [])}
            text = "".join((toml.parent / f).read_text() for f in [case["script"], *case.get("helpers", [])]
                           if f.endswith(".sh"))
            used = set(re.findall(r"\$(?:fx|SEAM_PROBE_FIXTURES)/([a-z0-9-]+)", text))
            used |= set(re.findall(r'fixture repo "?([a-z0-9-]+)', text))
            for words in re.findall(r'fixture (?:folder|remove) ([a-z0-9 "/$-]+?)(?= *(?:\\|\||>|;|$))', text, re.M):
                used |= {w.strip('"').split("/")[0] for w in words.split()}
            assert used <= listed, (toml.parent.name, case["id"], used - listed)
            assert not re.search(r"\brm -[a-z]*r", text), (toml.parent.name, case["id"])


# ---- Ctrl-C and a killed run --------------------------------------------------------------------

def test_ctrl_c_while_a_folder_is_made_still_cleans_up(env, tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "git").write_text(f'#!/bin/sh\n[ "$1" != init ] || {{ touch {tmp_path}/ready; sleep 60; }}\n'
                              f'exec {shutil.which("git")} "$@"\n')
    (bin_ / "git").chmod(0o755)
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    p = start(env, {"PATH": f"{bin_}:{os.environ['PATH']}"})
    until((tmp_path / "ready").exists)
    assert (root_of(env) / "f1").is_dir()
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=60)
    assert p.returncode == 130
    assert list(root_of(env).iterdir()) == []


def test_ctrl_c_in_the_script_cleans_up_without_the_record(env):
    body = BUILD + ': > "$SEAM_PROBE_RUN"\n' + WAIT + DONE
    d = make_suite(env, {"c": (body, '"none"')})
    p = start(env)
    until((d / "ready").exists)
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=60)
    assert p.returncode == 130 and list(root_of(env).iterdir()) == []


def test_ctrl_c_with_keep_does_not_say_that_all_was_removed(env):
    d = make_suite(env, {"c": (BUILD + WAIT + DONE, '"none"')})
    p = start(env, args=["--keep"])
    until((d / "ready").exists)
    p.send_signal(signal.SIGINT)
    _, err = p.communicate(timeout=60)
    assert p.returncode == 130 and (root_of(env) / "f1").is_dir()
    assert "interrupted" in err and "was removed" not in err, err


def removals(env):
    return len(calls(env, "rm"))


@pytest.mark.parametrize("presses", [1, 2])
def test_ctrl_c_during_the_clean_up(fake, presses):
    body = BUILD + '"$sp" session launch terminal --regime real --cwd "$repo" -- go\n' + DONE
    make_suite(fake, {"c": (body, '"real"')})
    p = start(fake, {"FAKE_CLAUDE_RM_LAG": json.dumps({"terminal": 3 if presses == 1 else 30})})
    try:
        for n in range(1, presses + 1):
            until(lambda: removals(fake) >= n)
            p.send_signal(signal.SIGINT)
        _, err = p.communicate(timeout=60)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    assert p.returncode == 130 and "Traceback" not in err, err
    if presses == 1:
        assert rows(fake) == [] and not (root_of(fake) / "f1").exists(), err
        assert "was removed" in err, err
    else:
        assert "left behind" in err and f"{root_of(fake) / 'f1'}" in err and "claude agents" in err, err
        assert "was removed" not in err, err


def test_the_run_after_a_killed_one_takes_the_lock_and_removes_what_it_left(env):
    # The next run runs only case `d`, which makes nothing: what `c` left goes before the first case.
    d = make_suite(env, {"c": (BUILD + WAIT + 'touch "$SEAM_PROBE_SUITE_DIR/over"\n', '"none"'),
                         "d": (DONE, '"none"')})
    p = start(env)
    try:
        until((d / "ready").exists)
    finally:
        p.kill()
        (d / "go").touch()      # the script outlives its killed tool, and ends on this
        p.communicate(timeout=60)
    until((d / "over").exists)
    assert (root_of(env) / "f1").is_dir()
    r = tool(env, "run", "s", "d", "--yes")
    assert r.returncode == 1 and not (root_of(env) / "f1").exists(), r.stdout + r.stderr


# ---- a fault does not stop the clean-up ----------------------------------------------------------

BAD_LINES = {"byte": b"\xff", "session-no-name": b'{"kind": "session"}', "session-number": b'{"kind": "session", "name": 7}',
             "session-surrogate": b'{"kind": "session", "name": "\\ud800"}', "verdict-none": b'{"kind": "verdict"}',
             "verdict-list": b'{"kind": "verdict", "verdict": ["x"]}',
             "verdict-reason": b'{"kind": "verdict", "verdict": "FAIL", "reason": "\\ud800"}', "deep": b"[" * 100000}


@pytest.mark.parametrize("line", BAD_LINES)
def test_no_line_of_the_record_stops_the_clean_up(fake, line):
    d = make_suite(fake, {"c": (BUILD + LAUNCH + 'cat "$SEAM_PROBE_SUITE_DIR/bad" >> "$SEAM_PROBE_RUN"\n' + DONE, '"real"')})
    (d / "bad").write_bytes(BAD_LINES[line] + b"\n")
    r = tool(fake, "run", "s", "--yes")
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr
    nothing_is_left(fake)


def nothing_is_left(fake):
    assert rows(fake) == [] and list(root_of(fake).iterdir()) == []
    assert not list((fake["cfg"] / "projects").glob("*/*.jsonl"))


def test_output_that_is_not_utf8_stops_nothing(fake):
    make_suite(fake, {"c": (BUILD + LAUNCH + "printf '\\377\\n'\n" + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr
    nothing_is_left(fake)


GONE = 'rm -rf "$(dirname "$SEAM_PROBE_RUN")"\n'


def test_a_deleted_run_folder_is_cleaned_up_after_and_the_fault_is_shown(fake):
    make_suite(fake, {"c": (BUILD + LAUNCH + GONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert r.returncode not in (0, 130) and "FileNotFoundError" in r.stderr, r.stdout + r.stderr
    nothing_is_left(fake)


def test_what_the_clean_up_left_is_printed_before_the_fault(env, tmp_path):
    decoy = decoy_fixture(tmp_path / "decoy")
    make_suite(env, {"c": (BUILD + f'mv "$repo" "$repo.aside"; ln -s {decoy} "$repo"\n' + GONE, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert "CLEANUP-FAILED" in r.stderr and "Traceback" in r.stderr, r.stdout + r.stderr
    assert r.stderr.index("CLEANUP-FAILED") < r.stderr.index("Traceback")


def in_process(env, monkeypatch):
    """Lets a test call the tool's `main` here, its case scripts starting the plain copy."""
    for k, v in env["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "argv", [str(PLAIN)])


def test_a_fault_in_the_sessions_clean_up_still_removes_the_folders(env, monkeypatch, capsys):
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    in_process(env, monkeypatch)

    def broken(*_):
        raise RuntimeError("planted")
    monkeypatch.setattr(sp, "cleanup_sessions", broken)
    assert sp.main(["run", "s", "--yes"]) == 1
    out = capsys.readouterr().out
    assert "CLEANUP-FAILED" in out and "RuntimeError: planted" in out, out
    assert list(root_of(env).iterdir()) == []


def test_the_lock_is_held_until_the_clean_up_has_ended(env, monkeypatch):
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    in_process(env, monkeypatch)
    real, held = sp.remove_listed, []

    def look(*a):
        out = real(*a)
        fd = os.open(root_of(env), os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.append(False)
        except BlockingIOError:
            held.append(True)
        finally:
            os.close(fd)
        return out
    monkeypatch.setattr(sp, "remove_listed", look)
    sp.main(["run", "s", "--yes"])
    assert held == [True, True]     # before the first case, and after it


def test_no_module_in_the_runs_folder_is_taken(env, tmp_path):
    body = (f"echo 'open(\"{tmp_path}/ran\", \"w\")' > json.py\n"
            f"{sys.executable} -c 'import json'\n" + DONE)
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert r.returncode == 1 and not (tmp_path / "ran").exists(), r.stdout + r.stderr


def test_the_shipped_scripts_start_python_code_isolated():
    # An older python3 does not know PYTHONSAFEPATH.
    for f in SHIPPED.glob("*/*.sh"):
        assert not re.search(r"python3 -c", f.read_text()), f


@pytest.mark.parametrize("had", [False, True], ids=["unset", "callers-own"])
def test_claude_gets_pythonsafepath_only_when_the_caller_had_it(fake, had):
    d = make_suite(fake, {"c": (BUILD + LAUNCH + 'printf %s "${SEAM_PROBE_SAFEPATH_WAS-unset}" '
                                '> "$SEAM_PROBE_SUITE_DIR/was"\n' + DONE, '"real"')})
    fake["env"].pop("PYTHONSAFEPATH", None)
    r = tool(fake, "run", "s", "--yes", extra_env={"PYTHONSAFEPATH": "mine"} if had else None)
    made = calls(fake)
    assert any("--bg" in c["argv"] for c in made), r.stdout + r.stderr
    assert [c["argv"][0] for c in made if c["safepath"] is not had] == [], r.stdout
    assert (d / "was").read_text() == ("=mine" if had else "")


@pytest.mark.parametrize("was, want", [("", None), ("=mine", "mine"), (None, "1")],
                         ids=["none-before", "callers-own", "outside-a-run"])
def test_each_start_of_claude_puts_the_callers_value_back(fake, monkeypatch, was, want):
    for k, v in fake["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SEAM_PROBE_SAFEPATH_WAS", raising=False)
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    if was is not None:
        monkeypatch.setenv("SEAM_PROBE_SAFEPATH_WAS", was)
    sp.versions()
    sp.listing(True)
    made = [(c["argv"][0], c["safepath"]) for c in calls(fake)]
    assert made == [("--version", want is not None), ("agents", want is not None)]
    got = sp.claude_env().get("PYTHONSAFEPATH")
    assert got == want


# ---- a printed command, and what is said to be gone ----------------------------------------------

SWAP = 'mv "$SEAM_PROBE_FIXTURES" "$SEAM_PROBE_FIXTURES.aside"\n'


def test_no_removal_command_names_a_path_outside_the_held_folder(env, tmp_path):
    decoy = decoy_fixture(tmp_path / "decoy/f1")
    # The doubted fixture has lost its marker, so it stays, and the root now leads elsewhere.
    body = (BUILD + '"$sp" fixture doubt "$repo"\nrm "$repo/.seam-probe-fixture"\n' + SWAP
            + f'ln -s {decoy.parent} "$SEAM_PROBE_FIXTURES"\n' + DONE)
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    said = r.stdout + r.stderr
    assert "CLEANUP-FAILED doubt: f1 stays" in said and "no longer leads" in said, said
    assert "rm -rf" not in said and "unlink" not in said, said
    assert (decoy / "keep.txt").exists()


def test_a_root_that_is_another_real_folder_at_the_end_is_said(env):
    body = BUILD + SWAP + 'mkdir -p "$SEAM_PROBE_FIXTURES/f1"\n' + DONE
    make_suite(env, {"c": (body, '"none"')})
    r = tool(env, "run", "s", "--yes")
    assert (root_of(env) / "f1").is_dir()
    assert "CLEANUP-FAILED" in r.stdout and "no longer leads" in r.stdout and "rm -rf" not in r.stdout, r.stdout


def test_the_plan_names_what_an_earlier_run_left(env):
    make_suite(env, {"c": (BUILD + DONE, '"none"'), "d": (DONE, '"none"')})
    first = tool(env, "run", "s", "c", "--yes", "--keep")
    assert "left by an earlier run" not in first.stdout, first.stdout
    second = tool(env, "run", "s", "d", "--yes")
    line = next(x for x in second.stdout.splitlines() if "left by an earlier run" in x)
    assert line.endswith(": f1, f1.remote.git"), line
    assert list(root_of(env).iterdir()) == []


@pytest.mark.parametrize("verb", ["red", "verify"])
def test_red_and_verify_name_what_an_earlier_run_left_before_they_ask(fake, verb):
    make_suite(fake, {"c": (BUILD + DONE, '"none"')})
    tool(fake, "run", "s", "c", "--yes", "--keep")
    # No --yes and no terminal: the plan is printed, the question is not answered, nothing is removed.
    r = subprocess.run([str(PLAIN), verb, "s", "c"], env=fake["env"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "no terminal to confirm on" in r.stderr, r.stdout + r.stderr
    said = [x for x in r.stdout.splitlines() if "left by an earlier run" in x]
    assert len(said) == 1 and said[0].endswith(": f1, f1.remote.git"), r.stdout
    assert (root_of(fake) / "f1").is_dir()


def test_a_fault_is_shown_when_ctrl_c_stops_its_clean_up(env, monkeypatch, capsys):
    make_suite(env, {"c": (BUILD + DONE, '"none"')})
    in_process(env, monkeypatch)
    seen = []

    def broken(*_):
        seen.append(1)
        if len(seen) == 1:
            raise RuntimeError("planted")
        raise KeyboardInterrupt
    monkeypatch.setattr(sp, "cleanup", broken)
    assert sp.main(["run", "s", "--yes"]) == 130
    err = capsys.readouterr().err
    assert len(seen) == 2 and "left behind" in err and "RuntimeError: planted" in err, err


# ---- the rows a run may act on -------------------------------------------------------------------

def edit_rows(code):
    """Script lines that run CODE over `rows`, the fake's listing, and `root`, the fixture root."""
    return ('python3 - "$FAKE_CLAUDE_STATE/rows.json" "$SEAM_PROBE_FIXTURES" <<\'PY\'\n'
            'import json, sys\nrows, root = json.load(open(sys.argv[1])), sys.argv[2]\n' + code +
            '\njson.dump(rows, open(sys.argv[1], "w"))\nPY\n')


@pytest.mark.parametrize("key", ["worktree", "worktreePath"])
def test_a_row_whose_worktree_lies_outside_is_left_and_named(fake, tmp_path, key):
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows(f'rows[0]["{key}"] = "{tmp_path}/work-wt"') + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm")], r.stdout + r.stderr
    assert "CLEANUP-FAILED" in r.stdout and "claude rm " in r.stdout and f"{tmp_path}/work-wt" in r.stdout, r.stdout
    assert len(rows(fake)) == 1


def test_a_row_whose_worktree_lies_inside_is_removed(fake):
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows('rows[0]["worktreePath"] = root + "/f1/.claude/worktrees/w"') + DONE,
                            '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert rows(fake) == [], r.stdout + r.stderr


@pytest.mark.parametrize("key", ["worktree", "worktreePath"])
@pytest.mark.parametrize("code", ['rows[0][KEY] = "../../work-wt"', 'rows[0]["cwd"] = root\nrows[0][KEY] = ".."'],
                         ids=["path", "dot-dot"])
def test_a_row_whose_relative_worktree_leads_outside_is_left_and_named(fake, key, code):
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows(code.replace("KEY", repr(key))) + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm")], r.stdout + r.stderr
    assert "CLEANUP-FAILED" in r.stdout and "claude rm " in r.stdout, r.stdout
    assert len(rows(fake)) == 1


@pytest.mark.parametrize("key", ["worktree", "worktreePath"])
@pytest.mark.parametrize("value", [".claude/worktrees/w", "w"], ids=["path", "plain-name"])
def test_a_row_whose_relative_worktree_stays_inside_is_removed(fake, key, value):
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows(f'rows[0]["{key}"] = "{value}"') + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert rows(fake) == [], r.stdout + r.stderr


# A lone surrogate, written as the escape that the script's own Python reads.
@pytest.mark.parametrize("code", ['rows[0]["name"] = "mine\\ud800"', 'rows[0]["cwd"] = "/nowhere/\\ud800"'],
                         ids=["name", "folder"])
def test_a_row_with_a_lone_surrogate_loses_no_cleanup_line(fake, code):
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows(code) + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert "Traceback" not in r.stderr, r.stderr
    assert "CLEANUP-FAILED session " in r.stdout and "claude rm " in r.stdout and "results: " in r.stdout, r.stdout


def test_a_persons_own_session_in_the_fixtures_is_left(fake):
    mine = ('rows.append({"id": "cafe1234", "sessionId": "' + UUID_A + '", "name": "mine", "cwd": root + "/f1", "state": "idle"})')
    forge = 'echo \'{"kind": "session", "name": "victim", "id": "cafe1234"}\' >> "$SEAM_PROBE_RUN"\n'
    verbs = 'for verb in stop rm term; do "$sp" session "$verb" victim; done\n'
    make_suite(fake, {"c": (BUILD + LAUNCH + edit_rows(mine) + forge + verbs + DONE, '"real"')})
    r = tool(fake, "run", "s", "--yes")
    assert not [c for c in calls(fake) if c["argv"][0] in ("stop", "rm") and c["argv"][1] == "cafe1234"], r.stdout
    assert [x["id"] for x in rows(fake)] == ["cafe1234"]
    assert "CLEANUP-FAILED session cafe1234 (name mine" in r.stdout, r.stdout


def test_only_this_runs_own_row_is_remembered(env, tmp_path, monkeypatch):
    root, ledger = root_of(env), tmp_path / "ledger-c.jsonl"
    for k, v in {**env["env"], "SEAM_PROBE_RUN": str(ledger), "SEAM_PROBE_FIXTURES": str(root)}.items():
        monkeypatch.setenv(k, v)
    own = {"id": "a1", "sessionId": UUID_A, "name": sp.run_display("s1", ledger), "cwd": str(root / "f1")}
    with open(tmp_path / "seen", "w+") as seen:
        monkeypatch.setenv("SEAM_PROBE_SEEN_FD", str(seen.fileno()))
        sp.remember_launched("s1", {**own, "name": "mine"})
        sp.remember_launched("s1", {**own, "cwd": str(tmp_path)})
        seen.seek(0)
        assert seen.read() == ""
        sp.remember_launched("s1", own)
        seen.seek(0)
        assert json.loads(seen.read()) == [UUID_A, "s1"]


# ---- what a primitive refuses --------------------------------------------------------------------

def test_a_fixture_without_its_marker_keeps_its_git(env):
    body = (BUILD + 'rm "$repo/.seam-probe-fixture"\n"$sp" fixture drop-git "$repo" 2>/dev/null\n'
            'echo "$? $([ -d "$repo/.git" ] && echo kept)" > "$SEAM_PROBE_SUITE_DIR/said"\n' + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    assert (d / "said").read_text().strip() == "2 kept"


def test_a_path_in_another_folder_names_no_fixture(env, tmp_path):
    body = (BUILD + f'"$sp" fixture drop-git {tmp_path}/other/f1 2>/dev/null\n'
            'echo "$? $([ -d "$repo/.git" ] && echo kept)" > "$SEAM_PROBE_SUITE_DIR/said"\n' + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    assert (d / "said").read_text().strip() == "2 kept"


@pytest.mark.parametrize("where, says", [("outside", "is outside"), ("beside", "is not a suite's folder")])
def test_a_root_outside_the_sandbox_is_refused(env, tmp_path, where, says):
    """`beside` lies in the sandbox folder, but not in the one that holds the suites' folders."""
    top = tmp_path / "else" if where == "outside" else root_of(env).parent.parent / "else"
    body = (f'SEAM_PROBE_FIXTURES={top}/s "$sp" fixture repo f1 2>"$SEAM_PROBE_SUITE_DIR/err"\n'
            'echo "$?" > "$SEAM_PROBE_SUITE_DIR/said"\n' + DONE)
    d = make_suite(env, {"c": (body, '"none"')})
    tool(env, "run", "s", "--yes")
    assert (d / "said").read_text().strip() == "2"
    assert says in (d / "err").read_text(), (d / "err").read_text()
    assert not top.exists()


# ---- what cannot be removed ---------------------------------------------------------------------

@pytest.mark.skipif(os.geteuid() == 0, reason="root removes what its mode forbids")
def test_a_folder_that_cannot_be_removed_is_named_with_what_to_do(env):
    body = BUILD + 'mkdir "$repo/shut"; echo x > "$repo/shut/x"; chmod 000 "$repo/shut"\n' + DONE
    make_suite(env, {"c": (body, '"none"')})
    path = root_of(env) / "f1"
    try:
        r = tool(env, "run", "s", "--yes")
    finally:
        if (path / "shut").is_dir():
            (path / "shut").chmod(0o700)
    assert "CLEANUP-FAILED" in r.stdout, r.stdout
    assert f"look inside first (ls -la {path})" in r.stdout and f"rm -rf {path}" in r.stdout, r.stdout


if __name__ == "__main__":
    # apply-suites.py's share of the CPUs when it runs this suite beside others; alone, up to 8.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-n", workers, *sys.argv[1:]]))
