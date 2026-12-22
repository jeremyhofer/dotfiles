"""Signals to a process a suite knows only by a pid it read from a file, and a bystander to test them
with. Nobody holds such a pid, so the system may have given it to another process by the time it is
signaled. A suite signals such a pid only while its command line holds a mark that only its own
processes carry, read right before the signal."""
import os
import subprocess
from contextlib import contextmanager


def command_of(pid):
    """PID's command line, as `ps` on Linux and macOS gives it; empty when the process is gone or `ps`
    cannot say."""
    try:
        return subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def signal_if_ours(pid, mark, sig, send=os.kill):
    """Sends SIG to PID (SEND=os.killpg: to the group it leads) if its command line holds MARK. Whether
    it was sent."""
    if mark not in command_of(pid):
        return False
    try:
        send(pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


@contextmanager
def bystander():
    """A process of the test's own that no cleanup under test started, leading its own group."""
    p = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        yield p
    finally:
        p.kill()
        p.wait()


def survives(p):
    """Whether P is still running a moment from now, which leaves a signal already sent time to end it."""
    try:
        p.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        return True
    return False
