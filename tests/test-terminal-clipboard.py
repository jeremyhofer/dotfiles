#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""How a copy made inside the terminal reaches the desktop's clipboard on Wayland.

Ghostty on Linux refuses copies that a program makes through it (OSC 52): home/dot_config/ghostty/config.tmpl
says why. So tmux hands each copy to wl-copy itself: copy mode by `copy-command`, a program's OSC 52 by
the `pane-set-clipboard` hook.

Run: python3 tests/apply-suites.py run suite-terminal-clipboard

Each tmux case starts a server of its own (its own socket, HOME and PATH) from dot_tmux.conf, attaches a
client on a pty, and types or drags through it. wl-copy there is a stand-in that writes what it receives to
a file, so no real clipboard is read or written."""
import base64
import os
import pty
import shlex
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GHOSTTY = ROOT / source_path("dot_config/ghostty/config.tmpl")
CONF = ROOT / source_path("dot_tmux.conf")
TMUX = shutil.which("tmux")
TEXT = "alpha-beta-gamma"
needs_tmux = pytest.mark.skipif(TMUX is None, reason="tmux not installed")


def wait_for(what, timeout=10):
    end = time.monotonic() + timeout
    while True:
        value = what()
        if value or time.monotonic() > end:
            return value
        time.sleep(0.05)


class Server:
    """A private tmux with one client, whose only pane shows TEXT on its first line."""

    reader_seconds = 10     # for the reader to end, once the client is gone

    reader_seconds = 10     # for the reader to end, once the client is gone

    def __init__(self, wl_copy=True):
        self.dir = Path(tempfile.mkdtemp(prefix="tc-"))
        self.got = self.dir / "got"
        self.client = None
        tpm = self.dir / "home/.tmux/plugins/tpm"
        tools = self.dir / "bin"
        tpm.mkdir(parents=True)
        tools.mkdir()
        self.program(tpm / "tpm", "exit 0")
        # The tools that the settings themselves run, and no clipboard program but the stand-in.
        for name in ("tmux", "sh", "cat", "ps", "grep", "mv", "sleep"):
            os.symlink(shutil.which(name), tools / name)
        if wl_copy:
            part = shlex.quote(str(self.dir / "part"))
            self.program(tools / "wl-copy", "cat > %s && mv %s %s" % (part, part, shlex.quote(str(self.got))))
        shutil.copy(CONF, self.dir / "home/.tmux.conf")
        self.env = {"HOME": str(self.dir / "home"), "PATH": str(tools), "TERM": "xterm-256color",
                    "LC_ALL": "C.UTF-8", "SHELL": "/bin/sh"}
        self.tmux("-f", str(self.dir / "home/.tmux.conf"), "new-session", "-d", "-x", "80", "-y", "24",
                  "printf '%s\\n'; exec cat" % TEXT)
        master, slave = pty.openpty()
        termios.tcsetwinsize(slave, (24, 80))
        self.client = subprocess.Popen([TMUX, "-S", str(self.dir / "s"), "attach"], env=self.env, stdin=slave,
                                       stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        self.master = master
        self.reader = threading.Thread(target=self.drain, daemon=True)
        self.reader.start()
        assert wait_for(lambda: self.tmux("list-clients")), "no client attached"
        assert wait_for(lambda: TEXT in self.tmux("capture-pane", "-p")), "the pane shows no text"

    @staticmethod
    def program(path, body):
        path.write_text("#!/bin/sh\n%s\n" % body)
        path.chmod(0o755)

    def tmux(self, *args):
        p = subprocess.run([TMUX, "-S", str(self.dir / "s"), *args], env=self.env, capture_output=True,
                           text=True, timeout=20)
        assert p.returncode == 0, (args, p.stderr)
        return p.stdout

    def drain(self):
        try:
            while os.read(self.master, 65536):
                pass
        except OSError:
            pass

    def type(self, data):
        os.write(self.master, data)
        time.sleep(0.3)                 # tmux reads bytes that arrive together as one paste

    def copied(self, timeout=10):
        return wait_for(lambda: self.got.exists() and self.got.read_text(), timeout)

    def close(self):
        subprocess.run([TMUX, "-S", str(self.dir / "s"), "kill-server"], env=self.env, capture_output=True, timeout=20)
        if self.client:
            self.client.kill()
            self.client.wait()
            # The reader ends first: after a close, the next file this process opens can get the same
            # number, and the reader would read it. Where it does not end, the descriptor stays open.
            self.reader.join(self.reader_seconds)
            if not self.reader.is_alive():
                os.close(self.master)
        shutil.rmtree(self.dir, ignore_errors=True)


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


@needs_tmux
def test_y_in_copy_mode_reaches_wl_copy(server):
    server.type(b"\x00")                # the prefix, C-Space
    server.type(b"[")
    assert wait_for(lambda: server.tmux("display", "-p", "#{pane_in_mode}").strip() == "1")
    for key in (b"g", b"0", b"v", b"$", b"y"):
        server.type(key)
    assert (server.copied() or "").strip() == TEXT


@needs_tmux
def test_a_mouse_drag_reaches_wl_copy(server):
    server.type(b"\x1b[<0;1;1M")        # press at the first column, drag over the word, release
    server.type(b"\x1b[<32;5;1M")
    server.type(b"\x1b[<32;%d;1M" % len(TEXT))
    server.type(b"\x1b[<0;%d;1m" % len(TEXT))
    assert (server.copied() or "").strip() == TEXT


@needs_tmux
def test_osc_52_from_a_program_reaches_wl_copy(server):
    text = "from a program \u20ac\nsecond line"
    seq = "\\033]52;c;%s\\007" % base64.b64encode(text.encode()).decode()
    server.tmux("respawn-pane", "-k", "printf '%s'; exec cat" % seq)
    assert server.copied() == text


@needs_tmux
def test_without_wl_copy_tmux_is_as_before():
    s = Server(wl_copy=False)
    try:
        assert s.tmux("show", "-s", "copy-command").strip() in ("copy-command", "copy-command ''")
        assert "wl-copy" not in s.tmux("show-hooks", "-g")
        assert s.tmux("show", "-s", "set-clipboard").split() == ["set-clipboard", "on"]
        s.tmux("respawn-pane", "-k", "printf '\\033]52;c;%s\\007'; exec cat" % base64.b64encode(b"kept").decode())
        assert wait_for(lambda: s.tmux("list-buffers")) and s.tmux("show-buffer") == "kept"
    finally:
        s.close()


def reader_held_between_two_reads(monkeypatch):
    """A Server whose reader, once `hold` is set, waits after its next read until `release` is set.
    Returns the server, the reader and `release`."""
    hold, held_now, release, readers = threading.Event(), threading.Event(), threading.Event(), []
    real_read, main = os.read, threading.current_thread()

    def read(fd, size):
        data = real_read(fd, size)
        thread = threading.current_thread()
        if thread is not main and hold.is_set() and not release.is_set():
            readers.append(thread)
            held_now.set()
            release.wait(30)
        return data

    monkeypatch.setattr(os, "read", read)
    s = Server(wl_copy=False)
    hold.set()
    os.write(s.master, b"x")            # the pane echoes it, so the reader's read returns
    assert held_now.wait(10), "the reader did not read again"
    return s, readers[0], release


def the_next_output(folder, number):
    """A file open for reading at NUMBER, as the next program's output would be, where that number is
    free. Returns every descriptor opened on the way; the last one is the file that matters."""
    path = folder / "next"
    path.write_bytes(b"listing\n")
    opened = [os.open(path, os.O_RDONLY)]
    while opened[-1] < number:
        opened.append(os.open(path, os.O_RDONLY))
    return opened


def is_open(fd):
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


@needs_tmux
def test_close_ends_the_reader_before_it_closes_the_terminal(monkeypatch, tmp_path):
    s, reader, release = reader_held_between_two_reads(monkeypatch)
    later = threading.Timer(0.5, release.set)
    later.start()
    s.close()
    opened = the_next_output(tmp_path, s.master)
    later.join()
    reader.join(10)
    read_away = os.lseek(opened[-1], 0, os.SEEK_CUR)
    for fd in opened:
        os.close(fd)
    assert not reader.is_alive()
    assert read_away == 0, "the reader of a closed server read %d bytes of the next output" % read_away


@needs_tmux
def test_close_leaves_the_terminal_open_under_a_reader_that_does_not_end(monkeypatch, tmp_path):
    s, reader, release = reader_held_between_two_reads(monkeypatch)
    s.reader_seconds = 0.2
    s.close()
    still_open = is_open(s.master)
    opened = the_next_output(tmp_path, s.master)
    release.set()
    reader.join(10)
    read_away = os.lseek(opened[-1], 0, os.SEEK_CUR)
    for fd in opened:
        os.close(fd)
    assert not reader.is_alive()
    assert read_away == 0, "the reader of a closed server read %d bytes of the next output" % read_away
    assert still_open, "close() closed the terminal under a reader"
    os.close(s.master)


def held(folder):
    """The files found in FOLDER, or "no folder". A folder that cannot be listed counts as empty."""
    if not Path(folder).is_dir():
        return "no folder"
    return sorted(str(f.relative_to(folder)) for f in Path(folder).rglob("*") if not f.is_dir())


def ghostty_settings(os_name, tmp_path):
    # From a copy of this suite's own files: chezmoi reads the whole source folder before it renders, and a
    # checkout holds worktrees, whose files come and go.
    (tmp_path / "chezmoi.toml").touch()
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    source = chezmoi_source(ROOT, __file__)
    made = held(source)
    p = subprocess.run(["chezmoi", "--config", str(tmp_path / "chezmoi.toml"), "--source", source,
                        "--override-data", '{"chezmoi":{"os":"%s"}}' % os_name, "execute-template"],
                       input=GHOSTTY.read_text(), env=env, capture_output=True, text=True, timeout=60)
    # In a full gate, though never when this suite ran by itself, the copy lacked a declared file. So say what it held.
    assert p.returncode == 0 and p.stdout, (
        "chezmoi ended with %d and printed %r: %s\nthe copy before: %s\nand after: %s" % (
            p.returncode, p.stdout, p.stderr, made, held(source)))
    return p.stdout


@pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")
def test_ghostty_refuses_osc_52_on_linux_only(tmp_path):
    linux, mac = ghostty_settings("linux", tmp_path), ghostty_settings("darwin", tmp_path)
    assert "clipboard-write = deny" in linux.splitlines()
    assert "clipboard" not in mac
    assert linux.startswith(mac.rstrip("\n")), "the two differ in more than the added lines"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
