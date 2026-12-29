#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""pre-commit-sandbox-sync: copies the installed hooks a session may only read (~/.cache/pre-commit)
into the session's own hook folder, PRE_COMMIT_HOME, so that no copied file leads back to the first.

The fixtures are folders in pre-commit's layout (db.db with its `repos` table, one folder for each
hook repository) under a scratch HOME.
"""
import fcntl
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

TOOL = Path(__file__).resolve().parent.parent / source_path("private_dot_local/bin/executable_pre-commit-sandbox-sync")
URL = "https://example.com/hooks"


class Folders:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.shared = self.home / ".cache/pre-commit"
        self.own = self.home / ".cache/pre-commit-sandbox"
        self.shared.mkdir(parents=True)
        with sqlite3.connect(self.shared / "db.db") as db:
            db.execute("CREATE TABLE repos (repo TEXT NOT NULL, ref TEXT NOT NULL, path TEXT NOT NULL,"
                       " PRIMARY KEY (repo, ref))")

    def add(self, name: str, ref: str) -> Path:
        repo = self.shared / name
        env = repo / "py_env"
        (env / "bin").mkdir(parents=True)
        hook = env / "bin/hook"
        hook.write_text("#!/bin/sh\necho ran from %s/bin\n" % env)
        hook.chmod(0o555)
        (env / "bin/abs").symlink_to(hook)
        (env / "bin/rel").symlink_to("hook")
        (env / "bin/tool").symlink_to("/bin/sh")
        (env / "cached.pyc").write_bytes(b"\0" + str(env).encode())
        with sqlite3.connect(self.shared / "db.db") as db:
            db.execute("INSERT INTO repos VALUES (?, ?, ?)", (URL, ref, str(repo)))
        return repo

    def rows(self) -> dict:
        with sqlite3.connect(self.own / "db.db") as db:
            return {ref: Path(where) for ref, where in db.execute("SELECT ref, path FROM repos")}

    def env(self, **extra) -> dict:
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "PRE_COMMIT_HOME": str(self.own), **extra}
        return {k: v for k, v in env.items() if v is not None}

    def run(self, **extra) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TOOL)], env=self.env(**extra), capture_output=True,
                              text=True, timeout=60)


@pytest.fixture
def at(tmp_path):
    return Folders(tmp_path)


def test_a_copied_hook_runs_from_the_session_folder_and_never_from_the_shared_one(at):
    at.add("repoaaa", "v1")
    done = at.run()
    assert done.returncode == 0, done.stderr
    copy = at.rows()["v1"]
    assert copy.parent == at.own
    env = copy / "py_env"
    for name in ("hook", "abs", "rel"):
        ran = subprocess.run([str(env / "bin" / name)], capture_output=True, text=True)
        assert ran.stdout == "ran from %s/bin\n" % env, name
    assert os.readlink(env / "bin/abs") == str(env / "bin/hook")
    assert os.readlink(env / "bin/rel") == "hook" and os.readlink(env / "bin/tool") == "/bin/sh"
    assert (env / "bin/hook").stat().st_mode & 0o777 == 0o555


def test_the_shared_folder_is_left_as_it_was(at):
    at.add("repoaaa", "v1")
    def state():
        return sorted((str(p), p.lstat().st_mtime_ns, p.lstat().st_mode) for p in at.shared.rglob("*"))
    before = state()
    assert at.run().returncode == 0
    assert state() == before


def test_a_second_run_copies_only_what_is_new(at):
    at.add("repoaaa", "v1")
    assert at.run().returncode == 0
    first = at.rows()["v1"]
    (first / "own-file").touch()
    at.add("repobbb", "v2")
    assert at.run().returncode == 0
    assert at.rows()["v1"] == first and (first / "own-file").exists()
    assert set(at.rows()) == {"v1", "v2"}
    assert "nothing to copy" in at.run().stdout


def test_an_environment_installed_later_is_added_to_the_copy(at):
    repo = at.add("repoaaa", "v1")
    assert at.run().returncode == 0
    (repo / "py_env-new").mkdir()
    (repo / "py_env-new/cfg").write_text("home = %s/py_env-new" % repo)
    assert at.run().returncode == 0
    copy = at.rows()["v1"]
    assert (copy / "py_env-new/cfg").read_text() == "home = %s/py_env-new" % copy


def test_a_row_whose_copy_is_gone_is_copied_again(at):
    at.add("repoaaa", "v1")
    assert at.run().returncode == 0
    gone = at.rows()["v1"]
    gone.rename(at.own / "moved-away")
    assert at.run().returncode == 0
    assert (at.rows()["v1"] / "py_env/bin/hook").exists()


def test_it_adds_to_a_folder_pre_commit_already_made(at):
    at.add("repoaaa", "v1")
    at.own.mkdir()
    with sqlite3.connect(at.own / "db.db") as db:
        db.execute("CREATE TABLE repos (repo TEXT NOT NULL, ref TEXT NOT NULL, path TEXT NOT NULL,"
                   " PRIMARY KEY (repo, ref))")
        db.execute("INSERT INTO repos VALUES ('local', '1', ?)", (str(at.own / "repolocal"),))
    assert at.run().returncode == 0
    assert set(at.rows()) == {"1", "v1"}


def test_a_row_that_names_a_path_outside_the_shared_folder_is_not_followed(at, tmp_path):
    (tmp_path / "private").mkdir()
    with sqlite3.connect(at.shared / "db.db") as db:
        db.execute("INSERT INTO repos VALUES (?, 'v9', ?)", (URL, str(tmp_path / "private")))
    done = at.run()
    assert done.returncode == 0 and "v9" in done.stderr
    assert at.rows() == {}


def test_a_row_of_the_session_database_that_leads_outside_its_folder_is_not_written_to(at, tmp_path):
    at.add("repoaaa", "v1")
    outside = tmp_path / "outside"
    outside.mkdir()
    at.own.mkdir()
    (at.own / "repolink").symlink_to(outside)
    for where in (outside, at.own / "repolink"):
        with sqlite3.connect(at.own / "db.db") as db:
            db.execute("DROP TABLE IF EXISTS repos")
            db.execute("CREATE TABLE repos (repo TEXT NOT NULL, ref TEXT NOT NULL, path TEXT NOT NULL,"
                       " PRIMARY KEY (repo, ref))")
            db.execute("INSERT INTO repos VALUES (?, 'v1', ?)", (URL, str(where)))
        done = at.run()
        assert done.returncode == 0 and str(where) in done.stderr, done.stderr
        assert list(outside.iterdir()) == []
        copy = at.rows()["v1"]
        assert copy.parent == at.own and not copy.is_symlink() and (copy / "py_env/bin/hook").exists()


def test_a_binary_file_is_copied_as_it_is(at):
    repo = at.add("repoaaa", "v1")
    assert at.run().returncode == 0
    assert (at.rows()["v1"] / "py_env/cached.pyc").read_bytes() == (repo / "py_env/cached.pyc").read_bytes()


def test_a_copy_that_fails_leaves_no_part_of_it_and_a_later_run_completes_it(at):
    repo = at.add("repoaaa", "v1")
    os.mkfifo(repo / "py_env/pipe")  # copying a named pipe fails, after the files beside it
    done = at.run()
    assert done.returncode == 1 and "the copy stopped" in done.stderr, done.stderr
    assert "Traceback" not in done.stderr
    assert [p.name for p in at.own.glob("repo*/*")] == []
    (repo / "py_env/pipe").unlink()
    assert at.run().returncode == 0
    assert (at.rows()["v1"] / "py_env/bin/hook").exists()


def test_a_link_in_the_shared_folder_that_leads_out_of_it_is_not_followed(at, tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "private/file").write_text("x")
    (at.shared / "repolink").symlink_to(tmp_path / "private")
    with sqlite3.connect(at.shared / "db.db") as db:
        db.execute("INSERT INTO repos VALUES (?, 'v9', ?)", (URL, str(at.shared / "repolink")))
    done = at.run()
    assert done.returncode == 0 and "v9" in done.stderr
    assert at.rows() == {}


def test_outside_a_sandboxed_session_it_does_nothing(at):
    at.add("repoaaa", "v1")
    done = at.run(PRE_COMMIT_HOME=None)
    assert done.returncode == 2 and "PRE_COMMIT_HOME" in done.stderr
    assert not at.own.exists()


def test_it_refuses_to_copy_the_shared_folder_onto_itself(at):
    at.add("repoaaa", "v1")
    done = at.run(PRE_COMMIT_HOME=str(at.shared))
    assert done.returncode == 2 and at.shared.name in done.stderr


def test_with_no_hooks_installed_it_says_what_installs_them(at):
    (at.shared / "db.db").unlink()
    done = at.run()
    assert done.returncode == 1 and "terminal" in done.stderr


def test_it_waits_while_pre_commit_installs_a_hook(at):
    at.add("repoaaa", "v1")
    with open(at.shared / ".lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        tool = subprocess.Popen([sys.executable, str(TOOL)], env=at.env(), stdout=subprocess.DEVNULL)
        time.sleep(1)
        assert tool.poll() is None and not (at.own / "db.db").exists()
    assert tool.wait(timeout=60) == 0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
