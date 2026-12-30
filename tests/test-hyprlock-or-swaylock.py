#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for hypridle's lock_cmd and the script it names, hyprlock-or-swaylock, which starts
swaylock when hyprlock ends without an unlock.

Run: python3 tests/apply-suites.py run suite-hyprlock-or-swaylock
 or: uv run --script tests/test-hyprlock-or-swaylock.py [-k <pattern>]

Every case runs the lock_cmd string of home/dot_config/hypr/hypridle.conf through /bin/sh, as hypridle
does, in a scratch HOME holding a copy of the script. PATH is one scratch directory of fakes
(hyprlock, swaylock, pidof), so no real locker is started and the real `pidof` never sees one:
the suite passes while the screen locker of the machine runs. The one look outside the fixture
reads the installed hyprlock program file for the words the script judges by.
"""
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

SRC = Path(__file__).resolve().parent.parent
TOOL = SRC / source_path("private_dot_local") / "bin" / "executable_hyprlock-or-swaylock"
CONF = SRC / source_path("dot_config") / "hypr" / "hypridle.conf"
MARKER = "Unlocked, exiting!"

FAKE = '''#!{python}
import os, signal, subprocess, sys, time
T = {root!r}
name = os.path.basename(sys.argv[0])

def note(line):
    with open(os.path.join(T, "log"), "a") as f:
        f.write(line + "\\n")

def hold():
    while not os.path.exists(os.path.join(T, "release-" + name)):
        time.sleep(0.02)

if name == "pidof":
    if os.environ.get("FAKE_PIDOF") == "blind":
        sys.exit(1)
    for entry in os.listdir(os.path.join(T, "run")):
        locker, pid = entry.split(".")
        try:
            os.kill(int(pid), 0)
        except OSError:
            continue
        if locker in sys.argv[1:]:
            sys.exit(0)
    sys.exit(1)

time.sleep(float(os.environ.get("FAKE_DELAY", "0")))     # a busy machine: started, and not seen by pidof yet
open(os.path.join(T, "run", "%s.%d" % (name, os.getpid())), "w").close()
note(" ".join([name] + sys.argv[1:]))

def say(text, stream=sys.stdout):
    stream.write(text)
    stream.flush()

if name == "swaylock":
    if os.environ.get("FAKE_SWAYLOCK") == "hold":
        hold()
    sys.exit(0)

mode = os.environ["FAKE_MODE"]
say("[LOG] first line\\n")
say("[ERR] on stderr\\n", sys.stderr)
if mode == "unlock":
    say("DEBUG ]: " + "{marker}" + "\\n[LOG] cleaning up\\n")
elif mode == "unlock-segv":
    say("{marker}\\n")
    os.kill(os.getpid(), signal.SIGSEGV)
elif mode == "unlock-split":
    say("{marker}"[:9])
    time.sleep(0.2)
    say("{marker}"[9:] + "\\n")
elif mode == "crash":
    sys.exit(1)
elif mode == "kill":
    os.kill(os.getpid(), signal.SIGKILL)
elif mode in ("hold", "hold-then-crash"):
    hold()
    say("{marker}\\n" if mode == "hold" else "[LOG] dying\\n")
elif mode == "crash-with-child":
    # A helper that outlives hyprlock and keeps its output open.
    child = subprocess.Popen(["/bin/sleep", "30"])
    note("child %d" % child.pid)
    sys.exit(1)
elif mode == "crash-with-noisy-child":
    note("child %d" % subprocess.Popen(["/usr/bin/yes"]).pid)
    sys.exit(1)
'''


def lock_cmd():
    lines = [ln.split("=", 1)[1].strip() for ln in CONF.read_text().splitlines()
             if ln.strip().startswith("lock_cmd")]
    assert len(lines) == 1, lines
    return lines[0]


class Box:
    def __init__(self, root):
        self.root = root
        self.bin = root / "bin"
        self.home = root / "home"
        self.runtime = root / "runtime"
        for d in (self.bin, root / "run", self.runtime, self.home / ".local" / "bin"):
            d.mkdir(parents=True)
        for name in ("hyprlock", "swaylock", "pidof"):
            fake = self.bin / name
            fake.write_text(FAKE.format(python=sys.executable, root=str(root), marker=MARKER))
            fake.chmod(0o755)
        self.script = self.home / ".local" / "bin" / "hyprlock-or-swaylock"
        if TOOL.exists():
            shutil.copy(TOOL, self.script)
            self.script.chmod(0o755)
        self.procs = []

    def env(self, mode, **extra):
        # The bin directory alone: neither a real locker nor the real pidof is reachable.
        return {"PATH": str(self.bin), "HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime),
                "FAKE_MODE": mode, **extra}

    def start(self, mode, **extra):
        proc = subprocess.Popen(["/bin/sh", "-c", lock_cmd()], env=self.env(mode, **extra),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.procs.append(proc)
        return proc

    def run(self, mode, **extra):
        proc = self.start(mode, **extra)
        out, err = proc.communicate(timeout=20)
        return proc.returncode, out.decode(), err.decode()

    def log(self):
        path = self.root / "log"
        return path.read_text().splitlines() if path.exists() else []

    def started(self, name):
        return [ln for ln in self.log() if ln.split()[0] == name]

    def wait_for(self, name):
        end = time.monotonic() + 10
        while not self.started(name):
            assert time.monotonic() < end, "%s never started: %s" % (name, self.log())
            time.sleep(0.02)

    def release(self, name):
        (self.root / ("release-" + name)).touch()

    def close(self):
        for name in ("hyprlock", "swaylock"):
            self.release(name)
        for proc in self.procs:
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate()
        for line in self.started("child"):
            try:
                os.kill(int(line.split()[1]), signal.SIGKILL)
            except OSError:
                pass


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.close()


SWAYLOCK = ["swaylock -c 000000"]


def test_lock_cmd_names_a_script_whose_name_hypridle_recognizes():
    # hypridle looks for the word in lock_cmd to choose its way of holding off sleep. On Sway that does
    # not make sleep wait for the lock.
    assert lock_cmd().split()[0] == "~/.local/bin/hyprlock-or-swaylock"
    assert TOOL.is_file() and os.access(TOOL, os.X_OK)


@pytest.mark.parametrize("mode", ["unlock", "unlock-segv", "unlock-split"])
def test_an_unlock_starts_no_second_locker(box, mode):
    code, out, err = box.run(mode)
    assert box.started("hyprlock") == ["hyprlock"], err
    assert box.started("swaylock") == []
    assert code == 0, err


@pytest.mark.parametrize("mode", ["crash", "kill", "silent"])
def test_an_end_without_an_unlock_starts_swaylock(box, mode):
    code, out, err = box.run(mode)
    assert box.started("swaylock") == SWAYLOCK, err
    assert code == 0, err


def test_hyprlock_missing_starts_swaylock(box):
    (box.bin / "hyprlock").unlink()
    code, out, err = box.run("unlock")
    assert box.started("swaylock") == SWAYLOCK, err
    assert "hyprlock" in err


@pytest.mark.parametrize("mode", ["crash", "silent"])
def test_swaylock_missing_is_an_error_that_is_logged(box, mode):
    (box.bin / "swaylock").unlink()
    code, out, err = box.run(mode)
    assert code != 0
    assert "cannot start swaylock" in err


def test_both_lockers_missing_is_an_error_that_is_logged(box):
    (box.bin / "swaylock").unlink()
    (box.bin / "hyprlock").unlink()
    code, out, err = box.run("unlock")
    assert code != 0 and "cannot start swaylock" in err


def test_a_crash_with_a_helper_holding_the_output_still_starts_swaylock(box):
    code, out, err = box.run("crash-with-child")
    assert box.started("swaylock") == SWAYLOCK, err


@pytest.mark.parametrize("planted", ["def locker_running():", "def follow(proc):", "def relay(data):",
                                     "def single_instance():"])
def test_an_error_inside_the_script_still_locks(box, planted):
    text = box.script.read_text()
    assert text.count(planted) == 1
    box.script.write_text(text.replace(planted, planted + "\n    raise RuntimeError('planted')"))
    code, out, err = box.run("unlock")
    assert box.started("swaylock") == SWAYLOCK, err
    assert "planted" in err


def test_no_pidof_still_locks(box):
    (box.bin / "pidof").unlink()
    code, out, err = box.run("crash")
    assert box.started("hyprlock") and box.started("swaylock") == SWAYLOCK, err


def test_no_runtime_directory_still_locks(box):
    code, out, err = box.run("crash", XDG_RUNTIME_DIR=str(box.root / "absent"))
    assert box.started("hyprlock") and box.started("swaylock") == SWAYLOCK, err


def test_a_closed_journal_stream_does_not_stop_the_second_locker(box):
    proc = box.start("hold-then-crash")
    box.wait_for("hyprlock")
    proc.stdout.close()
    box.release("hyprlock")
    proc.wait(timeout=20)
    proc.stdout = None
    assert box.started("swaylock") == SWAYLOCK


def test_an_unlock_after_the_journal_stream_closed_starts_no_second_locker(box):
    proc = box.start("hold")
    box.wait_for("hyprlock")
    proc.stdout.close()
    box.release("hyprlock")
    proc.wait(timeout=20)
    proc.stdout = None
    assert box.started("swaylock") == []


def test_output_is_passed_on_line_by_line_while_hyprlock_runs(box):
    proc = box.start("hold")
    seen, end = b"", time.monotonic() + 10
    while not (b"first line\n" in seen and b"on stderr\n" in seen):
        assert time.monotonic() < end, seen
        if select.select([proc.stdout], [], [], 0.1)[0]:
            seen += os.read(proc.stdout.fileno(), 4096)
    assert not (box.root / "release-hyprlock").exists() and proc.poll() is None
    box.release("hyprlock")
    out, _ = proc.communicate(timeout=20)
    assert MARKER in out.decode()
    assert box.started("swaylock") == []


def test_two_signals_close_together_start_one_locker(box):
    # A blind pidof: neither run can see a locker, as before the first one has started.
    procs = [box.start("hold", FAKE_PIDOF="blind") for _ in range(6)]
    box.wait_for("hyprlock")
    end = time.monotonic() + 10
    while sum(p.poll() is None for p in procs) > 1 and time.monotonic() < end:
        time.sleep(0.02)
    assert sum(p.poll() is None for p in procs) == 1
    assert box.started("hyprlock") == ["hyprlock"]
    box.release("hyprlock")


def test_a_signal_while_only_the_script_runs_starts_nothing(box):
    # hyprlock has ended and left no process for pidof: the first run alone is left.
    first = box.start("crash", FAKE_SWAYLOCK="hold", FAKE_PIDOF="blind")
    box.wait_for("swaylock")
    code, out, err = box.run("crash", FAKE_PIDOF="blind")
    assert code == 0, err
    assert box.started("hyprlock") == ["hyprlock"] and box.started("swaylock") == SWAYLOCK
    assert first.poll() is None


@pytest.mark.parametrize("locker", ["hyprlock", "swaylock"])
def test_a_signal_while_a_locker_started_elsewhere_runs_starts_nothing(box, locker):
    (box.root / "run" / ("%s.%d" % (locker, os.getpid()))).touch()
    code, out, err = box.run("crash")
    assert code == 0, err
    assert box.log() == []


def test_a_left_over_lock_file_does_not_prevent_a_lock(box):
    (box.runtime / "hyprlock-or-swaylock.lock").write_text("999999\n")
    box.run("unlock")
    box.run("unlock")
    assert box.started("hyprlock") == ["hyprlock", "hyprlock"]


def script_pids(box):
    listing = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "args="], capture_output=True, text=True).stdout
    pids = [int(ln.split()[0]) for ln in listing.splitlines() if str(box.script) in ln and "-c" not in ln.split()]
    assert pids, "no process runs the script"
    return pids


def test_a_killed_script_does_not_prevent_the_next_lock(box):
    proc = box.start("hold", FAKE_PIDOF="blind")
    box.wait_for("hyprlock")
    for pid in script_pids(box):
        os.kill(pid, signal.SIGKILL)
    proc.wait(timeout=10)
    box.start("hold", FAKE_PIDOF="blind")
    end = time.monotonic() + 10
    while len(box.started("hyprlock")) < 2:
        assert time.monotonic() < end, box.log()
        time.sleep(0.02)
    box.release("hyprlock")


@pytest.mark.parametrize("sig", [signal.SIGUSR1, signal.SIGUSR2])
def test_a_signal_meant_for_hyprlock_does_not_end_the_script(box, sig):
    # hyprlock takes SIGUSR1 (unlock) and SIGUSR2 (reload), and a `pkill` without -x matches both names.
    proc = box.start("hold-then-crash")
    box.wait_for("hyprlock")
    for pid in script_pids(box):
        os.kill(pid, sig)
    time.sleep(0.2)
    box.release("hyprlock")
    proc.communicate(timeout=20)
    assert box.started("swaylock") == SWAYLOCK


def missing(box):
    box.script.unlink()


def not_executable(box):
    box.script.chmod(0o644)


def no_interpreter(box):
    text = box.script.read_text()
    box.script.write_text("#!/nonexistent/python3\n" + text.split("\n", 1)[1])


def failed_import(box):
    plant(box, "import fcntl\n", "import fcntl\nimport no_such_module\n")


def plant(box, old, new):
    text = box.script.read_text()
    assert text.count(old) == 1, old
    box.script.write_text(text.replace(old, new))


CANNOT_START = [missing, not_executable, no_interpreter, failed_import]


@pytest.mark.parametrize("broken", CANNOT_START)
def test_a_script_that_cannot_start_still_gets_a_locker(box, broken):
    broken(box)
    code, out, err = box.run("unlock")
    assert box.started("swaylock") == SWAYLOCK, "exit %d, no locker: %s" % (code, err)
    assert code == 0, err


@pytest.mark.parametrize("broken", CANNOT_START)
@pytest.mark.parametrize("locker", ["hyprlock", "swaylock"])
def test_a_script_that_cannot_start_starts_nothing_beside_a_live_locker(box, broken, locker):
    broken(box)
    (box.root / "run" / ("%s.%d" % (locker, os.getpid()))).touch()
    box.run("unlock")
    assert box.log() == []


# Leaves a file behind, so a case can tell that the planted end was reached.
REACHED = "open(os.environ['HOME'] + '/reached', 'w').close()"


# Waits until the fake hyprlock has said all that it says before it holds. Until then pidof does not see
# it, or its next line would meet a closed pipe and end it: a real hyprlock has its name from the start.
UNTIL_IT_HOLDS = '''        seen, end = b"", time.monotonic() + 10
        while b"on stderr\\n" not in seen:
            assert time.monotonic() < end, "hyprlock said only %r" % seen
            if select.select([proc.stdout], [], [], 0.1)[0]:
                seen += os.read(proc.stdout.fileno(), 4096)
'''


@pytest.mark.parametrize("end", ["os._exit(1)", "os.kill(os.getpid(), signal.SIGKILL)"])
def test_a_script_that_fails_beside_a_live_hyprlock_starts_no_second_locker(box, end):
    plant(box, "        return follow(proc)\n", UNTIL_IT_HOLDS + "        %s\n        %s\n" % (REACHED, end))
    code, out, err = box.run("hold", FAKE_DELAY="1")
    assert (box.home / "reached").exists(), err
    assert box.started("hyprlock") == ["hyprlock"] and box.started("swaylock") == [], err


def test_a_script_killed_after_an_unlock_starts_no_second_lock_screen(box):
    plant(box, "        if run_hyprlock():\n            return 0\n",
          "        if run_hyprlock():\n            %s\n            os.kill(os.getpid(), signal.SIGKILL)\n" % REACHED)
    code, out, err = box.run("unlock")
    assert (box.home / "reached").exists(), err
    assert box.started("swaylock") == [], err


def test_an_unlock_is_read_when_the_script_stood_still(box):
    # A busy machine: hyprlock has unlocked and ended, and the script gets no turn until after its limit.
    plant(box, "    stream = proc.stdout.fileno()\n", "    stream = proc.stdout.fileno()\n    proc.wait()\n")
    limit = "        # Past the deadline, "
    plant(box, limit, "        if not os.path.exists(os.environ['HOME'] + '/reached'):\n"
          "            %s\n            time.sleep(1.2)\n%s" % (REACHED, limit))
    code, out, err = box.run("unlock")
    assert (box.home / "reached").exists(), err
    assert MARKER in out and box.started("swaylock") == [], err


def test_a_helper_that_writes_without_end_still_gets_the_second_locker(box):
    # The script is the slower of the two, so the pipe is never empty.
    plant(box, "        while data:\n", "        time.sleep(0.01)\n        while data:\n")
    proc = box.start("crash-with-noisy-child")
    proc.stdout.close()          # nobody has to read what the helper writes
    proc.wait(timeout=20)
    proc.stdout = None
    assert box.started("swaylock") == SWAYLOCK


def test_the_script_is_deployed_only_where_the_hypr_configs_are():
    text = (SRC / source_path(".chezmoiignore")).read_text()
    darwin = text.split('{{ if eq .chezmoi.os "darwin" }}')[1].split("{{ end }}")[0].splitlines()
    assert ".config/hypr" in darwin and ".local/bin/hyprlock-or-swaylock" in darwin


def test_the_installed_hyprlock_still_says_the_words():
    program = shutil.which("hyprlock", path=os.pathsep.join([os.environ.get("PATH", ""), "/usr/bin"]))
    if not program:
        pytest.skip("hyprlock is not installed: its words for an unlock were not checked")
    assert MARKER.encode() in Path(program).read_bytes(), (
        "%s no longer holds %r, so every unlock would be followed by swaylock" % (program, MARKER))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", "-p", "no:cacheprovider", *sys.argv[1:]]))
