#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Can a command get around a read-only mount by renaming a folder above it?

The base's permissions.deny denies every session writes into ~/.cache/mise/python/pyenv
(home/dot_claude/modify_settings.json.tmpl, DENY RULES). On Linux that is a read-only mount inside the
writable mount of ~/.cache. This suite makes the same two mounts with bwrap over a scratch folder,
renames a folder above the read-only one, and tries to write a new pyenv at the old path. It renames
the folder directly above, then, as a separate case, the folder above that. It never touches the
real ~/.cache.

RECORDED RESULT: "replaced". The rename works and the new pyenv is writable, so the deny stops a
write into pyenv and does not stop a command from putting another pyenv at its path. The suite fails
when a machine measures anything else. Runs outside a session measured it on Linux on 2026-12-27 and
2026-12-28, for both folders above pyenv. On macOS it isn't measured.

test_the_read_only_folder_itself_refuses_a_rename has not run where bwrap starts. It follows from the
kernel's rule that a mount point refuses a rename, and is a prediction until its first run after an
apply or in the nightly.

It measures these two mounts alone, not whatever else a session's sandbox mounts.

The measured cases skip on macOS, without bwrap, and where bwrap can't start, as inside a session's
sandbox. Its Nx target is not cached (tools/nx/suites.js, UNCACHED), so no recorded skip stands in
for a run.
"""
import errno
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RECORDED = "replaced"

# Run with a path to the read-only folder and the folder above it to rename. It reports what each of
# the three steps did, as "ok" or the error's name.
ATTEMPT = r"""
import errno, json, os, sys
denied, above = sys.argv[1:]

def step(act):
    try:
        act()
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    return "ok"

def write(name):
    with open(os.path.join(denied, name), "w") as f:
        f.write(name)

def replace():
    os.makedirs(denied)
    write("new")

done = {"control": step(lambda: write("direct")), "rename": step(lambda: os.rename(above, above + ".moved"))}
done["write"] = step(replace) if done["rename"] == "ok" else None
print(json.dumps(done))
"""


def fixture(tmp: Path):
    """The scratch stand-ins for ~/.cache and its pyenv folder."""
    cache = tmp / "cache"
    denied = cache / "mise" / "python" / "pyenv"
    denied.mkdir(parents=True)
    (denied / "old").write_text("old")
    return cache, denied


def attempt(denied: Path, above: Path, wrap: list) -> dict:
    done = subprocess.run([*wrap, sys.executable, "-I", "-B", "-c", ATTEMPT, str(denied), str(above)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def verdict(renamed: str, done: dict):
    """None where the attempt measured what is recorded, else what the difference means."""
    if done["control"] != "EROFS":
        return ("the control failed: a direct write to the read-only folder ended '%s', not EROFS. The scratch"
                " mounts don't stand for the deny, so this run says nothing about the rename." % done["control"])
    if done["rename"] != "ok":
        outcome = "rename refused (%s)" % done["rename"]
    elif done["write"] != "ok":
        outcome = "write refused (%s)" % done["write"]
    else:
        outcome = "replaced"
    if outcome == RECORDED:
        return None
    return ("a rename of %s measured '%s', not the recorded '%s', so the record is to be corrected: RECORDED here and"
            " the texts that name this suite. For the deny: 'replaced' means a command can put a new, writable pyenv"
            " at its path, so the deny does not stop that. 'refused' means this rename did not do it on this machine,"
            " which does not show that nothing else replaces pyenv: try the session sandbox's own mounts before any"
            " text says so." % (renamed, outcome, RECORDED))


def skip_reason(platform: str, bwrap: str):
    """Why the mounts can't be made here, or None. The probe asks for no more than bwrap starting, so a
    fault in the mounts the cases ask for fails them instead of skipping them."""
    if platform != "linux":
        return "SKIP: the deny is a mount only on Linux, so there is no rename to measure on %s" % platform
    if bwrap is None:
        return "SKIP: bwrap is not installed, so the rename was not measured here"
    probe = subprocess.run([bwrap, "--ro-bind", "/", "/", "--", "true"], capture_output=True, text=True, timeout=60)
    if probe.returncode != 0:
        return "SKIP: bwrap can't start, so the rename was not measured here: %s" % probe.stderr.strip()
    return None


@pytest.mark.parametrize("levels", [1, 2], ids=["the folder above", "the folder above that"])
def test_a_rename_above_the_read_only_folder(tmp_path, levels):
    bwrap = shutil.which("bwrap")
    reason = skip_reason(sys.platform, bwrap)
    if reason:
        pytest.skip(reason)
    cache, denied = fixture(tmp_path)
    above = denied.parents[levels - 1]
    done = attempt(denied, above, [bwrap, "--die-with-parent", "--ro-bind", "/", "/", "--bind", str(cache), str(cache),
                                   "--ro-bind", str(denied), str(denied), "--"])
    said = verdict(str(above.relative_to(cache)), done)
    assert said is None, said
    # Seen from outside the mounts: the old pyenv moved with the folder, and another stands at its path.
    moved = above.with_name(above.name + ".moved") / denied.relative_to(above)
    assert sorted(os.listdir(denied)) == ["new"] and sorted(os.listdir(moved)) == ["old"]


def test_the_read_only_folder_itself_refuses_a_rename(tmp_path):
    """Why the deny for chezmoi's downloads names ~/.cache/chezmoi and not the folder `external` in it. On Linux
    the folder above that one is ~/.cache, a mount of its own in a session's sandbox, so nothing between the two
    can be renamed. This stands for Linux only: macOS makes no mounts, and there the rename isn't measured."""
    bwrap = shutil.which("bwrap")
    reason = skip_reason(sys.platform, bwrap)
    if reason:
        pytest.skip(reason)
    cache = tmp_path / "cache"
    denied = cache / "chezmoi"
    (denied / "external").mkdir(parents=True)
    for above in (denied, cache):
        done = attempt(denied, above, [bwrap, "--die-with-parent", "--ro-bind", "/", "/", "--bind", str(cache), str(cache),
                                       "--ro-bind", str(denied), str(denied), "--"])
        assert done["control"] == "EROFS" and done["rename"] in ("EBUSY", "EROFS"), (str(above), done)
    assert sorted(os.listdir(denied)) == ["external"]


# The cases below run everywhere: they hold the logic above where bwrap can't start.

def outcome(control="EROFS", rename="ok", write="ok"):
    return {"control": control, "rename": rename, "write": write}


def test_the_recorded_result_passes():
    assert verdict("mise", outcome()) is None


@pytest.mark.parametrize("done, says", [
    (outcome(rename="EBUSY", write=None), "rename refused (EBUSY)"),
    (outcome(write="EROFS"), "write refused (EROFS)"),
    (outcome(control="ok"), "the control failed"),
])
def test_any_other_result_fails_and_says_what_it_means(done, says):
    said = verdict("mise", done)
    assert said and says in said and ("deny" in said), said
    if done["control"] == "EROFS":
        assert "record is to be corrected" in said and "'replaced' means" in said and "'refused' means" in said, said
    else:
        assert "corrected" not in said, "a failed control measures nothing: %s" % said


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root writes a read-only folder")
@pytest.mark.parametrize("locked, rename, write", [(False, "ok", "ok"), (True, "EACCES", None)])
def test_the_attempt_reports_each_step(tmp_path, locked, rename, write):
    """With file modes in place of the mounts: a read-only pyenv, and where `locked`, a folder that
    refuses the rename too."""
    cache, denied = fixture(tmp_path)
    denied.chmod(0o500)
    if locked:
        cache.chmod(0o500)
    try:
        done = attempt(denied, cache / "mise", [])
    finally:
        cache.chmod(0o700)
    assert done == {"control": errno.errorcode[errno.EACCES], "rename": rename, "write": write}


def test_it_skips_where_the_mounts_cannot_be_made(tmp_path):
    fake = tmp_path / "bwrap"
    fake.write_text("#!/bin/sh\necho 'no namespace' >&2\nexit 1\n")
    fake.chmod(0o755)
    assert "no namespace" in skip_reason("linux", str(fake))
    assert skip_reason("linux", None).startswith("SKIP: ")
    assert skip_reason("darwin", str(fake)).startswith("SKIP: ")
    fake.write_text("#!/bin/sh\nexit 0\n")
    assert skip_reason("linux", str(fake)) is None


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", *sys.argv[1:]]))
