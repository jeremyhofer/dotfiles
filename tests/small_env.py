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

An asked name in PATHS stands for one folder or file under the real home, so that its suite needs no
HOME. Where the caller holds no value, it is worked out here from the caller's XDG variable or home.

uv keys its cache by package index, and tests/seed-uv-cache.py fills it with the caller's settings,
so the suite gets the same ones: UV_CONFIG_FILE naming the caller's own uv config file (its
UV_CONFIG_FILE, else uv/uv.toml under XDG_CONFIG_HOME or ~/.config), and uv's index variables. A
setting whose address holds a user name, a password, or a part after `?` or `#` is withheld, and only
its name is printed. UV_CONFIG_FILE replaces every file uv would find, a system-wide one included. The cache
folder is the one the caller's uv says it uses (`uv cache dir`), so a `cache-dir` in a config file
holds for the suites too. Nx's key does not cover that folder: a recorded pass is replayed under another.

WHAT IS LEFT. A token written into an index address's path passes. And a suite can read the
environment of the processes above it from /proc, since they keep the caller's: this keeps secrets
out of a suite's own output, and is no barrier against code that goes looking for them.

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
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The locale's variables, by name: any other LC_* name may hold anything.
LOCALE = ("LC_ALL", "LC_ADDRESS", "LC_COLLATE", "LC_CTYPE", "LC_IDENTIFICATION", "LC_MEASUREMENT",
          "LC_MESSAGES", "LC_MONETARY", "LC_NAME", "LC_NUMERIC", "LC_PAPER", "LC_TELEPHONE", "LC_TIME")
# Kept from the caller, where set.
KEPT = LOCALE + ("PATH", "TMPDIR", "LANG", "LANGUAGE", "TZ", "USER", "LOGNAME", "SHELL",
        "SANDBOX_RUNTIME", "RUN_MUTANTS", "DOTFILES_SUITE_SESSION", "DOTFILES_SUITE_WORKERS")
# What the runner sets for every suite (tools/nx/suites.js, and SUITE_CPU_DIR from
# tests/apply-suites.py), passed on by name.
RUNNER = ("DOTFILES_SUITE_INPUTS", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "TEST_GIT_ISOLATED", "PYTEST_ADDOPTS",
          "PYTHONPYCACHEPREFIX", "FORCE_COLOR", "NO_COLOR", "PY_COLORS", "FLEET_SLOT_STATE",
          "FLEET_SLOT_SHARE", "FLEET_SLOT_SHARE_TASKS", "SUITE_CPU_DIR")
# Set here whatever the caller holds (UV_OFFLINE: the caller's value stays).
FIXED = {
    "TERM": "dumb",
    # Nx loads its compiled file from the checkout, and leaves no copy of it in /tmp/.nx.
    "NX_SKIP_NATIVE_FILE_CACHE": "true",
    # mise: none of its configured variables, and nothing installed or fetched.
    "MISE_NO_ENV": "1",
    "MISE_EXEC_AUTO_INSTALL": "false",
    "MISE_AUTO_INSTALL": "false",
    "MISE_NOT_FOUND_AUTO_INSTALL": "false",
    "MISE_OFFLINE": "1",
}
COMPUTED = ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE", "MISE_CEILING_PATHS", "TMPPREFIX",
            "UV_CONFIG_FILE", "UV_NO_CONFIG")
# {name: (XDG variable, its default under the home, what is taken in it)}
PATHS = {
    "WORKTREES_SUBVOLUME_TEST_ROOT": ("XDG_CACHE_HOME", ".cache", ""),
    "FLEET_SUITE_LIVE_STATE": ("XDG_STATE_HOME", os.path.join(".local", "state"), "fleet-canonicals"),
    "ZSHRC_SUITE_OMZ_FILE": ("", "", os.path.join(".oh-my-zsh", "oh-my-zsh.sh")),
}
# uv's variables that say which index it reads (`uv help run`, and uv's page on package indexes).
# Not the UV_INDEX_<NAME>_USERNAME and _PASSWORD pair: a cached package needs no login.
INDEX = re.compile(r"(?:UV_INDEX|UV_DEFAULT_INDEX|UV_DEFAULT_INDEX_IS_PROXY|UV_INDEX_URL"
                   r"|UV_EXTRA_INDEX_URL|UV_FIND_LINKS|UV_INDEX_STRATEGY|UV_PROXY_INDEX"
                   r"|UV_PROXY_INDEX_\w+_(?:PROXY_FOR|ARTIFACT_BASE_URL)"
                   r"|UV_INDEX_\w+_ARTIFACT_BASE_URL)\Z")
# A user name or password in front of a host. It may hold anything but a slash or a space.
LOGIN = re.compile(r"://[^/\s\"']*@")
# A query string, which some indexes take a token in, or a fragment.
QUERY = re.compile(r"://[^\s\"']*[?#]")
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'`<>)\]]+")

# A name that may hold a secret, or a way to one (a key file, an agent's socket, a proxy address
# with a password in it). SOPS_AGE_KEY_FILE is one.
SECRET = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL|COOKIE|WEBHOOK|PROXY|APIKEY"
                    r"|SSHPASS|PGPASS|MYSQL_PWD|(?:DATABASE|DB|REDIS|MONGODB)_UR[LI]|(?:BW|OP)_SESSION"
                    r"|PRIVATEKEY|MASTERKEY|(?:^|_)(?:KEY|AUTH|PAT|DSN|PASS|JWT|BEARER)(?:_|$)", re.IGNORECASE)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class Refused(ValueError):
    pass


def refusal(name):
    """Why NAME cannot be asked for, or "" where it can."""
    if not NAME.match(name):
        return "not a variable name"
    if name in FIXED or name in COMPUTED or INDEX.match(name):
        return "every suite's value is set here"
    if SECRET.search(name):
        return "it looks like a secret"
    return ""


def real_home(caller):
    return caller.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir


def read_text(file):
    try:
        with open(file, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def config_file(caller):
    """The uv config file CALLER's uv reads in place of a user's, absolute, or "" where none."""
    if caller.get("UV_NO_CONFIG"):
        return ""
    named = caller.get("UV_CONFIG_FILE") or os.path.join(
        caller.get("XDG_CONFIG_HOME") or os.path.join(real_home(caller), ".config"), "uv", "uv.toml")
    return os.path.abspath(named) if os.path.isfile(named) else ""


def secret_address(text):
    return bool(LOGIN.search(text) or QUERY.search(text))


def cache_folder(caller, real):
    """uv's cache folder as CALLER's uv gives it, config files included; its default where uv does
    not answer."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        uv = shutil.which("uv", path=caller.get("PATH", ""))
        if uv:
            said = subprocess.run([uv, "cache", "dir"], env=caller, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=30)
            if said.returncode == 0 and said.stdout.strip():
                return os.path.abspath(said.stdout.strip())
    return caller.get("UV_CACHE_DIR") or os.path.join(
        caller.get("XDG_CACHE_HOME") or os.path.join(real, ".cache"), "uv")


def index_settings(caller):
    """(passed, withheld): the uv settings a suite gets, and the names of those it does not."""
    passed, withheld = {}, []
    if caller.get("UV_NO_CONFIG"):
        passed["UV_NO_CONFIG"] = caller["UV_NO_CONFIG"]
    config = config_file(caller)
    if config:
        if secret_address(read_text(config)):
            withheld.append("UV_CONFIG_FILE")
        else:
            passed["UV_CONFIG_FILE"] = config
    for name in sorted(n for n in caller if INDEX.match(n)):
        if secret_address(caller[name]):
            withheld.append(name)
        else:
            passed[name] = caller[name]
    return passed, withheld


def scrubbed(text, caller):
    """TEXT, a message of uv's, with every package index address taken out, and the names of the
    settings here that may have given one."""
    settings = {n: v for n, v in caller.items() if INDEX.match(n)}
    for file in (config_file(caller), "/etc/uv/uv.toml"):
        found = URL.findall(read_text(file)) if file else []
        if found:
            settings["UV_CONFIG_FILE" if file != "/etc/uv/uv.toml" else "the system uv config"] = " ".join(found)
    addresses = set()
    for value in settings.values():
        for word in re.split(r"[\s,]+", value):
            word = word[word.find("=") + 1:] if re.match(r"[\w.-]+=", word) else word
            if "/" in word:
                addresses.add(word.rstrip("/"))
                with contextlib.suppress(ValueError):
                    addresses.add(urllib.parse.urlsplit(word).hostname or "")
    out = URL.sub("<address>", text)
    for address in sorted(addresses, key=len, reverse=True):
        if len(address) > 3:
            out = out.replace(address, "<address>")
    if out != text:
        out += "\n(an address is left out; index settings here: {})".format(", ".join(sorted(settings)) or "none")
    return out


def build(caller, home, ask=()):
    """The environment for a suite: CALLER's named variables, with HOME set to HOME. A name in ASK
    that the caller does not hold stays unset; an asked HOME is the caller's own."""
    for name in ask:
        why = refusal(name)
        if why:
            raise Refused("a suite cannot ask for {}: {}".format(name, why))
    out = {k: v for k, v in caller.items() if k in KEPT or k in RUNNER}
    out.update(FIXED)
    real = real_home(caller)
    out["HOME"] = str(home)
    # zsh writes its here-documents under TMPPREFIX, by default outside TMPDIR.
    if caller.get("TMPDIR"):
        out["TMPPREFIX"] = os.path.join(caller["TMPDIR"], "zsh")
    # uv's packages and Pythons stay the real home's: the suites run offline, against what is there.
    out["UV_CACHE_DIR"] = cache_folder(caller, real)
    out["UV_PYTHON_INSTALL_DIR"] = caller.get("UV_PYTHON_INSTALL_DIR") or os.path.join(
        caller.get("XDG_DATA_HOME") or os.path.join(real, ".local", "share"), "uv", "python")
    out["UV_OFFLINE"] = caller.get("UV_OFFLINE", "1")
    out.update(index_settings(caller)[0])
    # MISE_NO_ENV leaves mise the tools and tasks of the configuration it finds above the working
    # directory; the ceiling ends that search below the real home and above this checkout.
    ceilings = [real, os.path.dirname(ROOT)] + caller.get("MISE_CEILING_PATHS", "").split(os.pathsep)
    out["MISE_CEILING_PATHS"] = os.pathsep.join(dict.fromkeys(c for c in ceilings if c))
    for name in ask:
        if name in caller:
            out[name] = caller[name]
        elif name in PATHS:
            xdg, under_home, leaf = PATHS[name]
            base = caller.get(xdg) or os.path.join(real, under_home)
            out[name] = os.path.join(base, leaf) if leaf else base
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
        for name in index_settings(caller)[1]:
            print("small_env: {} holds an address with a user name, a password, or a part after ? or #, "
                  "so no suite gets it".format(name), file=sys.stderr)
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
