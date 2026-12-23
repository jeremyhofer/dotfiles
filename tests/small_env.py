#!/usr/bin/env python3
"""The small environment a test suite runs in, built from a named list.

A suite that inherits its caller's environment holds every variable of the session that started it,
secrets among them, and one failing assertion or traceback can print any of them. So a suite gets
only the names below. It is the last step before the suite, so it also drops what a tool in between
added (mise gives its configured variables to every program it starts).

Usage: small_env.py [--ask NAME]... -- COMMAND [ARG]...
Runs COMMAND in the small environment with a HOME of its own, removed when COMMAND ends, and exits
as it did (128 + the signal for a signal). --ask adds one of the caller's variables; a suite asks
by a line `env <suite file> NAME...` in tests/coverage.map, with its reason in the suite's code.
A name that looks like a secret is refused (exit 2). Nothing here prints a value.

As a module: build(caller, home, ask) returns the environment; fresh(caller, ask) does the same
with a new HOME for the length of a `with` block.

Stdlib only, and Python 3.9 syntax: the python3 on a Mac's PATH may run it.
"""
import contextlib
import os
import pwd
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Kept from the caller, where set; so is every LC_* name (the locale).
KEPT = ("PATH", "TMPDIR", "LANG", "LANGUAGE", "TZ", "USER", "LOGNAME", "SHELL",
        "SANDBOX_RUNTIME", "RUN_MUTANTS", "DOTFILES_SUITE_SESSION", "DOTFILES_SUITE_WORKERS")
# What the runner sets for every suite (tools/nx/suites.js, and SUITE_CPU_DIR from
# tests/apply-suites.py), passed on by name.
RUNNER = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "TEST_GIT_ISOLATED", "PYTEST_ADDOPTS",
          "PYTHONPYCACHEPREFIX", "FORCE_COLOR", "NO_COLOR", "PY_COLORS", "FLEET_SLOT_STATE",
          "FLEET_SLOT_SHARE", "FLEET_SLOT_SHARE_TASKS", "SUITE_CPU_DIR")
# Set here whatever the caller holds (UV_OFFLINE: the caller's value stays).
FIXED = {
    "TERM": "dumb",
    # mise: none of its configured variables, and nothing installed or fetched.
    "MISE_NO_ENV": "1",
    "MISE_EXEC_AUTO_INSTALL": "false",
    "MISE_AUTO_INSTALL": "false",
    "MISE_NOT_FOUND_AUTO_INSTALL": "false",
    "MISE_OFFLINE": "1",
}
COMPUTED = ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE", "MISE_CEILING_PATHS")

# A name that may hold a secret, or a way to one (a key file, an agent's socket, a proxy address
# with a password in it). SOPS_AGE_KEY_FILE is one.
SECRET = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL|COOKIE|WEBHOOK|PROXY|APIKEY"
                    r"|(?:^|_)(?:KEY|AUTH|PAT|DSN)(?:_|$)", re.IGNORECASE)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class Refused(ValueError):
    pass


def refusal(name):
    """Why NAME cannot be asked for, or "" where it can."""
    if not NAME.match(name):
        return "not a variable name"
    if SECRET.search(name):
        return "it looks like a secret"
    if name in FIXED or name in COMPUTED:
        return "every suite's value is set here"
    return ""


def build(caller, home, ask=()):
    """The environment for a suite: CALLER's named variables, with HOME set to HOME. A name in ASK
    that the caller does not hold stays unset; an asked HOME is the caller's own."""
    for name in ask:
        why = refusal(name)
        if why:
            raise Refused("a suite cannot ask for {}: {}".format(name, why))
    out = {k: v for k, v in caller.items() if k in KEPT or k in RUNNER or k.startswith("LC_")}
    out.update(FIXED)
    real = caller.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
    out["HOME"] = str(home)
    # uv's packages and Pythons stay the real home's: the suites run offline, against what is there.
    out["UV_CACHE_DIR"] = caller.get("UV_CACHE_DIR") or os.path.join(
        caller.get("XDG_CACHE_HOME") or os.path.join(real, ".cache"), "uv")
    out["UV_PYTHON_INSTALL_DIR"] = caller.get("UV_PYTHON_INSTALL_DIR") or os.path.join(
        caller.get("XDG_DATA_HOME") or os.path.join(real, ".local", "share"), "uv", "python")
    out["UV_OFFLINE"] = caller.get("UV_OFFLINE", "1")
    # MISE_NO_ENV leaves mise the tools and tasks of the configuration it finds above the working
    # directory; the ceiling ends that search below the real home and above this checkout.
    ceilings = [real, os.path.dirname(ROOT)] + caller.get("MISE_CEILING_PATHS", "").split(os.pathsep)
    out["MISE_CEILING_PATHS"] = os.pathsep.join(dict.fromkeys(c for c in ceilings if c))
    for name in ask:
        if name in caller:
            out[name] = caller[name]
    return out


def remove_tree(top):
    """Delete TOP, read-only directories included. No link is followed."""
    for parent, dirs, _files in os.walk(top):
        for name in dirs:
            sub = os.path.join(parent, name)
            if not os.path.islink(sub):
                with contextlib.suppress(OSError):
                    os.chmod(sub, stat.S_IMODE(os.lstat(sub).st_mode) | stat.S_IRWXU)
    shutil.rmtree(top, ignore_errors=True)


@contextlib.contextmanager
def fresh(caller, ask=()):
    """build() with a new, empty HOME under the caller's TMPDIR, removed when the block ends."""
    home = tempfile.mkdtemp(prefix="suite-home-", dir=caller.get("TMPDIR") or None)
    try:
        yield build(caller, home, ask)
    finally:
        remove_tree(home)


def run(command, caller, ask=()):
    child = []
    pending = []

    def forward(sig, _frame):
        if child:
            child[0].send_signal(sig)
        else:
            pending.append(sig)

    # Caught before the HOME exists: a signal ends the command, and this process stays to clean up.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, forward)
    with fresh(caller, ask) as env:
        if pending:
            return 128 + pending[0]
        try:
            child.append(subprocess.Popen(command, env=env))
        except OSError as e:
            print("small_env: {} did not start: {}".format(command[0], e.strerror), file=sys.stderr)
            return 127
        rc = child[0].wait()
    return rc if rc >= 0 else 128 - rc


def main(argv):
    ask = []
    while len(argv) >= 2 and argv[0] == "--ask":
        ask.append(argv[1])
        argv = argv[2:]
    if len(argv) < 2 or argv[0] != "--":
        print("usage: small_env.py [--ask NAME]... -- COMMAND [ARG]...", file=sys.stderr)
        return 2
    try:
        return run(argv[1:], dict(os.environ), ask)
    except Refused as e:
        print("small_env: {}".format(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
