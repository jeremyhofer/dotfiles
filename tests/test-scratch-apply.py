#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Apply fresh clones of this checkout and of a private layer into a scratch home, with the real chezmoi.

Run: python3 tests/apply-suites.py run suite-scratch-apply
 or: uv run --script tests/test-scratch-apply.py [-k <pattern>]

WHY IT IS A TEST. Setting HOME to a scratch folder is not enough to apply this source safely: some
apply scripts reach the user's running agents, timers and desktop settings whatever HOME says. So the
apply gets stand-ins for those programs, an environment built from nothing, and a guard.

THE GUARD. The real apply runs only where this process can't write the real home (taken from the
password database, not from HOME), its .local/bin, its .claude, its .config or its folders of agents
and units: in a sandbox. Everywhere else, where the user's bus or service manager can be reached, and
always on macOS, the real apply does not run. A person runs it there with `--by-hand`, which every
other protection still covers. A session doesn't use `--by-hand`.

WHAT IS APPLIED. The checkout's working tree (under the commit hook, what is staged), committed in a
shallow clone at the source's normal place in the scratch home; once with no private layer, and once
with a layer made from overlay-skeleton/ by setup/scaffold-overlay and completed as its README says.
`--overlay <address>` names a real layer instead.

THE REHEARSAL applies the last commit with the files at the checkout's top, then the move into home/, then
the commit that takes it back, with a layer that moves and goes back too. The home folder and the lists of
managed files are compared after each. `--commits` gives it the three commits of a real layer.

THE WAY BACK of a machine that catches up applies the version of OLD_VERSION, saves, applies the checkout's
tree, and runs the saved setup/go-back, with the made-up layer and without one. The save is the changelog's
own block. Each file that the old version managed is compared.

NO NETWORK. chezmoi takes an external from its cache where the file there has the pin's checksum, so small
archives of the test's own are planted there, and the scratch clone's pins get their sums (own_pins). Its
template is the real one, and checks them. The clone's setup/external-pins, which asks GitHub on every apply,
is a stand-in. `--download` leaves all three out, fetches the real ones and asks. A listener of the test's own
stands as the proxy of every step, refuses each request and writes it down: one request fails the test. It
can't see a program that takes no proxy from its environment. `--download` and `--overlay` have no such proxy.

Stand-ins come first on PATH and write down every call; a call outside the known list fails the test.
A stand-in can't catch a program run by its full path.

A run where the real apply can't happen, or chezmoi is missing, fails, unless it declares that it has
no sandbox by design (DECLARED_LEFT_OUT): then it says so in one SKIP line, which a passing `check` and
publish-check show too.
"""
import argparse
import contextlib
import functools
import hashlib
import http.server
import importlib.util
import io
import json
import os
import pwd
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

sys.dont_write_bytecode = True    # a run writes nothing in the checkout: main() turns pytest's cache off too
sys.path.insert(0, str(Path(__file__).resolve().parent))
import small_env  # noqa: E402  (remove_tree: deletes read-only folders, follows no link)
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

GUARDED = (".", ".local/bin", ".claude", ".config", ".config/systemd/user", "Library/LaunchAgents")
# Each chezmoi step, and all of them together: under the runner's deadline for a suite (900 s), which
# kills the suite's own process group and so misses a chezmoi in a group of its own.
STEP_SECONDS = 600
STEPS_END = time.monotonic() + 840
ENDING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
# The runs that have no sandbox by design say so with one of these, and pass with the real apply left
# out: a CI job names its kind of session, and tests/apply-suites.py sets the second for the run after
# an apply and the nightly run. Each is part of the suite's cache key.
DECLARED_LEFT_OUT = ("DOTFILES_SUITE_SESSION", "DOTFILES_SCRATCH_APPLY_LEFT_OUT")
# The value apply-suites.py gives the second. A person gives it 1, which counts outside a sandbox only.
RUNNER_SAYS = "runner"
# False leaves out, by name, each test that applies the made-up layer of overlay-skeleton/.
APPLY_THE_MADE_UP_LAYER = True
STAND_INS = ("launchctl", "systemctl", "gsettings", "defaults", "mkcert", "claude",
             # Traps: the apply should start none of these, so every call of one is unknown.
             "sudo", "tmux", "npm", "npx", "uv", "mise",
             # Programs that reach out of the machine or into its keys.
             "ssh", "curl", "gh", "brew", "security")
# What differs between two applies by design, and why. Every other file must not change.
LEFT_OUT = {
    ".config/chezmoi/chezmoistate.boltdb": "chezmoi's own record of what it ran and wrote",
    ".config/chezmoi/overlay/chezmoistate.boltdb": "the same record, the private layer's instance",
    ".local/state/dotfiles/apply.log": "the apply ledger, which gains lines at every apply",
    ".local/share/chezmoi/.git/index": "git status, which the ledger runs, refreshes the file times in it",
    ".local/share/chezmoi-overlay/.git/index": "the same, in the private layer's clone",
}
# Places in the real home that a scratch apply that leaked would add to.
AGENT_FOLDERS = ("Library/LaunchAgents", ".config/systemd/user")
# Where a layer may link: the units the system installs.
SYSTEM_UNITS = "/usr/lib/systemd/user/"
# The browsers a desktop setting is written for on macOS.
BROWSERS = ("chrome-headless-shell", "com.google.chrome.for.testing")
ARCHIVE_FILES = {"ohmyzsh": "oh-my-zsh.sh", "nx-completion": "nx-completion.plugin.zsh", "tpm": "tpm"}

STAND_IN = r'''#!/usr/bin/env -S python3 -I
# A stand-in of tests/test-scratch-apply.py: it writes down its call, says whether the call is one the
# test knows, and answers as the real program would.
import json, os, re, sys
LOG, HOME = @LOG@, @HOME@
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
status, said = None, ""
if name == "launchctl":
    if len(args) == 2 and args[0] == "print" and re.match(r"gui/\d+(/[^/]+)?\Z", args[1]):
        status = 1 if args[1].count("/") > 1 else 0    # the domain is there; no agent is loaded
    elif args[:1] in (["bootstrap"], ["enable"], ["bootout"]) or args[:1] == ["print-disabled"] and len(args) == 2:
        status = 0
elif name == "systemctl" and args[:1] == ["--user"]:
    if args[1:2] == ["try-restart"] and len(args) == 3:
        status = 0
    elif args[1:2] in (["stop"], ["daemon-reload"], ["reset-failed"], ["start"]):
        status = 0
    elif args[1:3] == ["is-enabled", "--quiet"] and len(args) == 4:
        link = os.path.join(HOME, ".config/systemd/user/timers.target.wants", args[3])
        status = 0 if os.path.lexists(link) else 1
elif name == "gsettings" and len(args) == 3 and args[0] == "get":
    status, said = 0, "'cwd'"
elif name == "gsettings" and len(args) == 4 and args[0] == "set":
    status = 0
elif name == "defaults" and len(args) == 3 and args[0] == "read":
    status, said = 0, "Always"
elif name == "defaults" and len(args) >= 3 and args[0] == "write":
    status = 0
elif name == "claude" and (args[:3] == ["plugin", "marketplace", "add"] or args[:2] in (["plugin", "install"], ["plugin", "configure"])):
    status = 0
elif name == "mkcert":
    if args == ["-install"]:
        status = 0
    elif args[0:1] == ["-cert-file"] and args[2:3] == ["-key-file"] and len(args) > 4:
        files = [os.path.realpath(args[1]), os.path.realpath(args[3])]
        if all(f.startswith(os.path.realpath(HOME) + os.sep) for f in files):
            for file in files:
                with open(file, "w") as out:
                    out.write("a stand-in's placeholder, no certificate\n")
            status = 0
with open(LOG, "a") as log:
    log.write(json.dumps({"call": [name] + args, "known": status is not None}) + "\n")
if said:
    print(said)
# claude answers 0 whatever it is asked; the test still fails on a call it does not know.
sys.exit(status if status is not None else 0 if name == "claude" else 97)
'''


# --- the guard --------------------------------------------------------------------------------------

def real_home():
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def writable(path):
    """Can this process write PATH, or make it where it is missing? A link with no target counts."""
    while not os.path.lexists(path):
        path = path.parent
    if path.is_symlink() and not path.exists():
        return True
    return os.access(path, os.W_OK)


def manager_sockets(env):
    """Where the user's bus and service manager listen, as this machine and ENV name them."""
    runtimes = ["/run/user/{}".format(os.getuid()), env.get("XDG_RUNTIME_DIR")]
    found = [folder + name for folder in runtimes if folder for name in ("/bus", "/systemd/private")]
    for kind, name in re.findall(r"unix:(path|abstract)=([^,;]+)", env.get("DBUS_SESSION_BUS_ADDRESS", "")):
        found.append(name if kind == "path" else "\0" + name)
    return found


def reachable(address):
    """Does something accept a connection at this unix socket? Nothing is sent."""
    try:
        with socket.socket(socket.AF_UNIX) as link:
            link.connect(address)
    except OSError:
        return False
    return True


def guard_reason(home, platform, sockets=None):
    """Why the real apply must not run here, or None where it may."""
    if platform != "linux":
        return "the guard allows it only on Linux, in a sandbox"
    found = ["~" if name == "." else "~/" + name for name in GUARDED if writable(Path(home) / name)]
    if found:
        return "writable in the real home, so this is no sandbox: " + ", ".join(found)
    if any(map(reachable, manager_sockets(os.environ) if sockets is None else sockets)):
        return "the user's bus or service manager can be reached, so this is no sandbox"
    return None


def plain_https(address):
    """An https address with no user part?"""
    try:
        parts = urllib.parse.urlsplit(address)
        return parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        return False


PERSONS_RUN = """A person's run, from the checkout's root, in a terminal outside any session:
  uv run --script tests/test-scratch-apply.py --by-hand
--download adds: the four real archives are fetched over the network.
--overlay <folder or https address> adds: that private layer is applied in place of the skeleton's.
  With it the layer's own scripts run, with your account's rights. ssh, curl, gh, brew and security
  are stand-ins that record the call and fail; a program run by its full path is not stopped.
--commits <before> <moved> <back> adds, with --overlay: the rehearsal of the layer's move into home/ and of
  its way back, by the layer's own three commits. Each has to be on a branch of the address, and a
  descendant of the one before it.
Outside the scratch folder, which is removed: uv writes its cache (`uv cache dir`), and may download
pytest and a Python into it and its Python folder; pytest keeps temporary folders in pytest-of-<user>
under the system's temporary folder. Nothing is written in the checkout."""


def parse_options(argv):
    """(the test's options, the arguments left for pytest)."""
    parser = argparse.ArgumentParser(
        prog="test-scratch-apply.py", allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Apply this checkout and a private layer into a scratch home. Other arguments go to pytest.",
        epilog=PERSONS_RUN)
    parser.add_argument("--by-hand", action="store_true",
                        help="run the real apply without the guard's condition; every other protection stays. "
                             "Only a person runs it, at a terminal: it is refused where CLAUDECODE is set. "
                             "A session doesn't use --by-hand.")
    parser.add_argument("--overlay", metavar="<address>",
                        help="apply a real private layer in place of the skeleton's: a local folder, or an "
                             "https address with no user part")
    parser.add_argument("--download", action="store_true",
                        help="fetch the real archives, about 5 MB, in place of the test's own small ones")
    parser.add_argument("--commits", nargs=3, metavar=("<before>", "<moved>", "<back>"),
                        help="with --overlay: its three commits for the rehearsal of the move into home/ and the way back")
    options, rest = parser.parse_known_args(argv)
    if options.commits and not options.overlay:
        parser.error("--commits needs --overlay")
    if options.by_hand and "CLAUDECODE" in os.environ:
        parser.error("--by-hand is for a person: a session doesn't use --by-hand")
    if options.by_hand and not sys.stdin.isatty():
        parser.error("--by-hand needs a terminal")
    # No message holds the address: it may hold a password.
    if options.overlay is not None:
        if os.path.isdir(options.overlay):
            options.overlay = os.path.abspath(options.overlay)
        elif not plain_https(options.overlay):
            parser.error("--overlay takes a local folder, or an https address with no user part")
    return options, rest


def redact(text, address):
    """TEXT with no address of a real layer, and no path: a step that fails may quote its deny rules.
    ADDRESS is None for the skeleton's layer, whose output is shown whole."""
    if not address:
        return text
    text = text.replace(address, "<address>")
    host = urllib.parse.urlsplit(address).hostname
    if host:
        text = text.replace(host, "<address>")
    return re.sub(r"\S*/\S*", "<path>", text)


# --- the scratch home ---------------------------------------------------------------------------------

def system_path():
    folders = ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    if sys.platform == "darwin":
        folders = ["/opt/homebrew/bin", "/opt/homebrew/sbin", *folders]
    return [f for f in folders if os.path.isdir(f)]


class StandIns:
    def __init__(self, folder, log, home):
        self.folder, self.log = folder, log
        folder.mkdir()
        text = STAND_IN.replace("@LOG@", repr(str(log))).replace("@HOME@", repr(str(home)))
        for name in STAND_INS:
            (folder / name).write_text(text)
            (folder / name).chmod(0o755)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def unknown(self):
        return [" ".join(row["call"]) for row in self.calls() if not row["known"]]


def stand_in_for_the_pins_check(source, standins):
    """The clone's setup/external-pins writes its call down, as the programs above do, and asks nobody."""
    tool = source / "setup" / "external-pins"
    assert tool.is_file(), "the tool that the apply runs has moved"
    tool.write_text("import json, sys\nwith open({!r}, 'a') as log:\n    log.write(json.dumps({{'call': ['external-pins'] "
                    "+ sys.argv[1:], 'known': sys.argv[1:] == ['check']}}) + '\\n')\n".format(str(standins.log)))


class NoNetwork:
    """The proxy of every step: it answers no request, and keeps each one's method and address in `asked`."""

    NAMES = ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")

    def __init__(self):
        self.asked = asked = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def refuse(self):
                asked.append("{} {}".format(self.command, self.path))
                self.send_error(502, "the test lets no request out")

            do_CONNECT = do_GET = do_HEAD = do_POST = do_PUT = refuse

            def log_message(self, *args):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def env(self):
        return dict.fromkeys(self.NAMES, "http://127.0.0.1:{}".format(self.http.server_port))

    def close(self):
        self.http.shutdown()
        self.http.server_close()


def assert_only_known_calls(standins, address=None):
    found = redact("\n".join(standins.unknown()), address)
    if found:    # raised, not asserted: pytest would print the calls as they are
        raise AssertionError("a stand-in took calls outside the known list:\n" + found)


def group_alive(group):
    """Is a process of this group still running? A dead one that nothing has reaped yet is not."""
    try:
        os.killpg(group, 0)
    except (ProcessLookupError, PermissionError):    # macOS refuses a group of dead processes only
        return False
    if not os.path.isdir("/proc/self"):
        return True
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            state, _parent, of = stat.read_text().rsplit(")", 1)[1].split()[:3]
        except OSError:
            continue
        if int(of) == group and state not in "ZX":
            return True
    return False


def end_group(process):
    """Kill the group that PROCESS leads, and wait for each member to be gone."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    for _ in range(600):
        if not group_alive(process.pid):
            return
        time.sleep(0.05)
    raise AssertionError("a process of a step's group did not end")


def run_group(argv, env, cwd, timeout):
    """Run ARGV in a process group of its own, which is gone when this returns or raises, however it
    ends. The result names the program alone: the arguments may hold a layer's address.

    While a child of this group may exist, INT, TERM and HUP are only written down: a handler that
    raised while the child starts would leave nobody holding it, and one that raised while the group
    ends would leave the group. The signal is raised again when the group is gone."""
    came = []
    with tempfile.TemporaryFile("w+", errors="replace") as out, tempfile.TemporaryFile("w+", errors="replace") as err:
        # A signal the caller ignores stays ignored. A handler of ours is reset in the child by exec.
        before = {number: signal.signal(number, lambda got, frame: came.append(got))
                  for number in ENDING if signal.getsignal(number) != signal.SIG_IGN}
        process, status = None, None
        try:
            process = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       start_new_session=True)
            end = time.monotonic() + timeout
            while not came and process.poll() is None and time.monotonic() < end:
                time.sleep(0.02)
            status = process.poll()
        finally:
            try:
                if process:
                    end_group(process)
            finally:
                for number, handler in before.items():
                    signal.signal(number, handler)
        if came:
            signal.raise_signal(came[0])
        out.seek(0)
        err.seek(0)
        said = err.read()
        if status is None:
            status, said = 124, said + "\ntimed out, and its process group was killed"
        return subprocess.CompletedProcess(argv[:1], status, out.read(), said)


@contextlib.contextmanager
def scratch_root():
    """A new folder, removed at the end, also where INT, TERM or HUP ends the run."""
    def stop(signum, frame):
        for number in ENDING:    # a second signal must not cut the cleanup short
            signal.signal(number, signal.SIG_IGN)
        raise KeyboardInterrupt

    before = {number: signal.signal(number, stop) for number in ENDING}
    root = Path(tempfile.mkdtemp(prefix="scratch-apply-")).resolve()
    try:
        yield root
    finally:
        small_env.remove_tree(root)
        for number, handler in before.items():
            signal.signal(number, handler)


class Scratch:
    """One scratch home under ROOT, with what an apply into it needs."""

    def __init__(self, root):
        self.root = root
        self.network = None    # a NoNetwork, where one watches
        self.home, self.tmp, self.managed = root / "home", root / "tmp", root / "managed"
        for folder in (self.home, self.tmp, self.managed):
            folder.mkdir()
        self.standins = StandIns(root / "stand-ins", root / "calls.jsonl", self.home)

    def env(self):
        """Built from nothing: no variable of the caller's gets in."""
        path = [str(self.standins.folder), str(self.home / ".local" / "bin"), *system_path()]
        return {
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "PATH": os.pathsep.join(path),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "file:https",
            "DOTFILES_SKIP_PRE_APPLY": "1",
            "DOTFILES_SKIP_POST_APPLY": "1",
            # An empty folder: the machine's managed settings are not read.
            "SANDBOX_LOCK_MANAGED_DIR": str(self.managed),
        } | (self.network.env() if self.network else {})

    def run(self, *argv, extra=None, timeout=600):
        """One step: the apply's, and the git and scaffold steps before it, all within what is left."""
        limit = min(timeout, STEPS_END - time.monotonic())
        if limit <= 0:
            return subprocess.CompletedProcess(argv[:1], 124, "", "no time left for this step")
        return run_group(argv, self.env() | (extra or {}), self.home, limit)

    def chezmoi(self, *argv):
        """One step of the apply, within its own limit too."""
        return self.run(*argv, timeout=STEP_SECONDS)

    def must(self, *argv, address=None, **kw):
        done = self.run(*argv, **kw)
        if done.returncode:    # raised, not asserted: pytest would print the whole result
            said = redact(done.stderr, address)[-3000:]
            raise AssertionError("{} exited {}:\n{}".format(Path(argv[0]).name, done.returncode, said))
        return done.stdout


def empty_checkout(source):
    for path in source.iterdir():
        if path.name != ".git":
            small_env.remove_tree(path) if path.is_dir() and not path.is_symlink() else path.unlink()


def copy_working_tree(scratch, root, source):
    """Put ROOT's working tree in the checkout SOURCE, in place of its files."""
    listed = scratch.must("git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    empty_checkout(source)
    for name in filter(None, listed.split("\0")):
        origin = Path(root) / name
        # A deleted file, a nested checkout (listed as a folder) or a device is not copied.
        if origin.is_symlink() or origin.is_file():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origin, source / name, follow_symlinks=False)


def clone_base(scratch, root=ROOT):
    """ROOT's working tree, which is what the runner judged, committed in a shallow clone at the
    source's normal place. ROOT is only read."""
    source = scratch.home / ".local" / "share" / "chezmoi"
    source.parent.mkdir(parents=True, exist_ok=True)
    scratch.must("git", "clone", "-q", "--depth", "1", "--no-tags", Path(root).as_uri(), str(source))
    copy_working_tree(scratch, root, source)
    scratch.must("git", "-C", str(source), "add", "-A", "-f")
    scratch.must("git", "-C", str(source), "-c", "user.name=Scratch", "-c", "user.email=scratch@example.invalid",
                 "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty",
                 "-m", "the judged tree")
    return source


def layer_data(template):
    """A [data] table that answers each `prompt...Once . "<name>"` of a layer's config template with an
    empty value, so that `chezmoi init` asks nothing and the test names none of the layer's keys."""
    empty = {"String": '""', "Bool": "false", "Int": "0"}
    found = re.findall(r'\bprompt(String|Bool|Int)Once\s+\.\s+"(\w+)"', template)
    rows = {name: empty[kind] for kind, name in found}
    return "[data]\n" + "".join("    {} = {}\n".format(name, value) for name, value in rows.items())


def answer_layer(scratch, address):
    """Write a real layer's config values, read from a throwaway clone of it."""
    look = scratch.root / "look"
    done = scratch.run("git", "clone", "-q", "--no-hardlinks", address, str(look))
    if done.returncode:
        raise AssertionError("the layer did not clone:\n" + redact(done.stderr, address)[-2000:])
    template = look / ".chezmoi.toml.tmpl"
    if template.is_file():
        config = scratch.home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml"
        config.parent.mkdir(parents=True)
        config.write_text(layer_data(template.read_text()))
    small_env.remove_tree(look)


def edit(file, old, new):
    text = file.read_text()
    assert old in text, "{} no longer holds {!r}: complete the skeleton's new form here".format(file.name, old)
    file.write_text(text.replace(old, new))


DENY = '"deny": ['      # where the skeleton's settings fragment starts its deny rules


OWN_DENY = "Edit(~/.local/state/example-domain-tool/keys/**)"


def make_layer(scratch, source, old_form=False):
    """A private layer from the skeleton, completed as overlay-skeleton/README.md directs, committed."""
    layer = scratch.root / "layer"
    scratch.must("sh", str(source / "setup" / "scaffold-overlay"), str(layer),
                 extra={"SKEL": str(source / "overlay-skeleton")})
    # "Fill in every stub; each required one carries a FIXME(overlay-doctor) line -- delete it."
    for file in layer.rglob("*"):
        if file.is_file() and "FIXME(overlay-doctor)" in file.read_text():
            lines = file.read_text().splitlines(keepends=True)
            file.write_text("".join(line for line in lines if "FIXME(overlay-doctor)" not in line))
    gitconfig = layer / "dot_dotlocal" / "gitconfig"
    edit(gitconfig, "you@example.com", "scratch@example.invalid")
    edit(gitconfig, "Your Name", "Scratch Layer")
    edit(gitconfig, "<your-signing-key>", "scratch")
    edit(gitconfig, "gpgsign = true", "gpgsign = false")    # no key can be reached here
    # A deny of the layer's own, so that the settings test has one to look for. An old skeleton has no list.
    fragment = layer / "dot_dotlocal" / "claude" / "executable_settings-declared"
    if old_form:
        edit(fragment, '"declared": {', '"declared": {\n    "permissions": {' + DENY + ' "' + OWN_DENY + '"]},')
    else:
        edit(fragment, DENY, DENY + '\n        "' + OWN_DENY + '",')
    # "delete both if the domain has none."
    (layer / "dot_dotlocal" / "skill-externals.yaml").unlink()
    (layer / "run_onchange_after_sync-skill-externals.sh.tmpl").unlink()
    # The trigger hashes a fragment the skeleton does not ship, and the template fails without it.
    trigger = layer / "run_onchange_after_generate-worktrunk-config.sh.tmpl"
    lines = trigger.read_text().splitlines(keepends=True)
    kept = [line for line in lines if 'include "dot_dotlocal/worktrunk.toml"' not in line]
    assert len(kept) == len(lines) - 1, "the worktrunk trigger's include line has changed"
    trigger.write_text("".join(kept))
    scratch.must("git", "init", "-q", "-b", "main", str(layer))
    scratch.must("git", "-C", str(layer), "add", "-A")
    scratch.must("git", "-C", str(layer), "-c", "user.name=Scratch Layer", "-c",
                 "user.email=scratch@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "layer")
    return layer


# --- the archives ---------------------------------------------------------------------------------------

def pinned_skills():
    """The rows of .chezmoidata.yaml's skill_externals."""
    block = re.search(r"^skill_externals:\n((?:[ #].*\n|\n)+)", (ROOT / source_path(".chezmoidata.yaml")).read_text(), re.M)
    rows = []
    for item in re.split(r"^  - ", block.group(1), flags=re.M)[1:]:
        rows.append({k: v for k, v in re.findall(r'^\s*(name|repo|version|subtree): *"?([^"\n]+?)"? *$', item, re.M)})
    return rows


def archive(files):
    """A .tar.gz of {path: text}, with an entry for each folder, as GitHub's have."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        folders = sorted({"/".join(p.split("/")[:n]) for p in files for n in range(1, len(p.split("/")))})
        for folder in folders:
            entry = tarfile.TarInfo(folder)
            entry.type, entry.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(entry)
        for path, text in sorted(files.items()):
            entry = tarfile.TarInfo(path)
            entry.size, entry.mode = len(text.encode()), 0o644
            tar.addfile(entry, io.BytesIO(text.encode()))
    return buffer.getvalue()


def pinned_archives():
    """[(repo, commit)] of .chezmoidata.yaml's external_archives."""
    block = re.search(r"^external_archives:\n((?: .*\n)+)", (ROOT / source_path(".chezmoidata.yaml")).read_text(), re.M)
    return re.findall(r'^    repo: (\S+)\n    commit: "([0-9a-f]{40})"$', block.group(1), re.M)


def planted_archives():
    """{address: bytes} for every download that .chezmoidata.yaml pins."""
    out = {}
    for repo, commit in pinned_archives():
        name = repo.split("/")[1]
        out["https://github.com/{}/archive/{}.tar.gz".format(repo, commit)] = archive(
            {"{}-{}/{}".format(name, commit, ARCHIVE_FILES[name]): "# planted\n"})
    for skill in pinned_skills():
        root = "{}-{}".format(skill["repo"].split("/")[1], skill["version"])
        page = "---\nname: {name}\nversion: \"{version}\"\ndescription: planted\n---\n".format(**skill)
        url = "https://github.com/{repo}/archive/refs/tags/v{version}.tar.gz".format(**skill)
        out[url] = archive({root + "/LICENSE": "planted\n", "{}/{}/SKILL.md".format(root, skill["subtree"]): page})
    return out


def plant(archives, cache):
    """Put each archive where chezmoi looks for a downloaded one: external/<sha256 of the address>."""
    folder = cache / "external"
    folder.mkdir(parents=True, exist_ok=True)
    for url, data in archives.items():
        (folder / hashlib.sha256(url.encode()).hexdigest()).write_bytes(data)


def own_pins(text, archives):
    """TEXT, a .chezmoidata.yaml, with each pin's sum that of the archive planted for it. Versions stay."""
    for url, data in archives.items():
        version = re.search(r"/archive/(?:refs/tags/v)?(.+)\.tar\.gz$", url)[1]
        repo = "/".join(url.split("/")[3:5])
        text, count = re.subn(r'(    repo: {}\n    (?:commit|version): "{}"\n(?:    date: .*\n)?    sha256: )"[0-9a-f]{{64}}"'.format(
            re.escape(repo), re.escape(version)), r'\g<1>"{}"'.format(hashlib.sha256(data).hexdigest()), text)
        assert count == 1, "no pin with a sha256 for " + url
    return text


# --- what changed, and what must not ----------------------------------------------------------------------

def entries(top):
    """(relative path, path) for each file and link under TOP. No link is followed."""
    for folder, dirs, files in os.walk(top):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(folder, d))]:
            path = Path(folder) / name
            yield path.relative_to(top).as_posix(), path


def fingerprint(path):
    if path.is_symlink():
        return "link to " + os.readlink(path)
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return "special"


def snapshot(top):
    return {rel: fingerprint(path) for rel, path in entries(top)}


def differences(before, after):
    return sorted(rel for rel in before.keys() | after.keys()
                  if before.get(rel) != after.get(rel) and rel not in LEFT_OUT)


def links_outside(folder, root):
    top = os.path.realpath(root) + os.sep
    return sorted(rel for rel, path in entries(folder)
                  if path.is_symlink() and not os.path.realpath(path).startswith(top)
                  and not os.path.normpath(os.readlink(path)).startswith(SYSTEM_UNITS))


def git_repositories(top):
    """Each folder under TOP that is a Git repository, bare ones too."""
    return sorted(Path(folder).relative_to(top).as_posix() for folder, dirs, files in os.walk(top)
                  if ".git" in dirs + files or ("HEAD" in files and "objects" in dirs and "refs" in dirs))


def agent_files(home):
    """The content of each agent and unit file of HOME, as a digest. Only read."""
    found = {}
    for folder in AGENT_FOLDERS:
        for rel, path in entries(home / folder):
            try:
                found[folder + "/" + rel] = fingerprint(path)
            except OSError:
                found[folder + "/" + rel] = "unreadable"
    return found


def loaded_state(home, platform, path):
    """What the user's manager has loaded, and each desktop setting that a known script writes. Only read."""
    def read(*argv):
        tool = shutil.which(argv[0], path=path)
        if not tool:
            return None
        done = subprocess.run((tool, *argv[1:]), env=os.environ | {"HOME": str(home)}, capture_output=True,
                              text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=60)
        return done.stdout if done.returncode == 0 else None

    def listed(*argv):
        said = read(*argv)
        if said is None:
            raise AssertionError("can't read what is loaded: " + " ".join(argv))
        return [line.split() for line in said.splitlines() if line.strip()]

    found = {}
    if platform == "darwin":
        for row in listed("launchctl", "list")[1:]:
            # macOS starts and ends its own agents at any time (a Spotlight worker, say). Ours are never com.apple.
            if len(row) == 3 and not row[2].startswith(("application.", "com.apple.")):
                found["agent " + row[2]] = "loaded"
        for app in BROWSERS:
            found["setting " + app] = read("defaults", "read", app, "AppleShowScrollBars")
    else:
        for row in listed("systemctl", "--user", "list-unit-files", "--no-legend", "--no-pager"):
            found["unit file " + row[0]] = row[1]
        for row in listed("systemctl", "--user", "list-units", "--type=timer", "--all", "--plain", "--no-legend",
                          "--no-pager"):
            found["timer " + row[0]] = " ".join(row[1:3])
        found["setting startup-mode"] = read("gsettings", "get", "org.gtk.Settings.FileChooser", "startup-mode")
    return found


def outside_state(home, by_hand, platform, path=None):
    """What a scratch apply that leaked would change in the real HOME. In a sandbox the files tell it;
    a person's run has no sandbox, so what is loaded and set is compared too."""
    found = agent_files(home)
    if by_hand:
        found |= loaded_state(home, platform, path or os.pathsep.join(system_path()))
    return found


def missing_from(settings, declared, prefix=""):
    """What DECLARED holds and SETTINGS does not: each scalar, and each entry of each list."""
    out = []
    for key, want in declared.items():
        name, have = prefix + key, settings.get(key)
        if isinstance(want, dict):
            out += missing_from(have if isinstance(have, dict) else {}, want, name + ".")
        elif isinstance(want, list):
            out += ["{}: {}".format(name, item) for item in want if item not in (have or [])]
        elif have != want:
            out.append(name)
    return out


def shown_missing(missing, address):
    """The missing entries; for a real layer only how many of each key, since an entry is a path."""
    if address:
        keys = [item.split(": ", 1)[0] for item in missing]
        missing = ["{}: {} missing".format(key, keys.count(key)) for key in dict.fromkeys(keys)]
    return "\n".join(missing)


# --- what an apply that did its work leaves ---------------------------------------------------------------

def assert_expected_calls(standins, platform):
    made = [" ".join(row["call"]) for row in standins.calls()]
    if platform == "darwin":
        assert any(call.startswith("launchctl bootstrap ") for call in made), "no agent was loaded"
    else:
        for call in ("systemctl --user daemon-reload", "systemctl --user start disk-audit.timer"):
            assert call in made, "the apply did not make this call: " + call


def assert_a_run_script_ran(home, platform):
    """A folder that only a run script makes."""
    made = home / ("Library/Logs" if platform == "darwin" else ".cache/pre-commit")
    assert made.is_dir(), "no run script made " + made.name


def archive_targets():
    found = [".oh-my-zsh/oh-my-zsh.sh", ".oh-my-zsh/custom/plugins/nx-completion/nx-completion.plugin.zsh",
             ".tmux/plugins/tpm/tpm"]
    for skill in pinned_skills():
        found += [".claude/skills/{}/{}".format(skill["name"], name) for name in ("SKILL.md", "LICENSE")]
    return found


def assert_archives_stand(home, download):
    """Each archive's file is at its target, and holds the planted text unless the real one was fetched."""
    wrong = [rel for rel in archive_targets()
             if not (home / rel).is_file() or not (download or "planted" in (home / rel).read_text())]
    assert not wrong, "not at their targets:\n" + "\n".join(wrong)


# --- the real apply -------------------------------------------------------------------------------------

class Applied:
    """A scratch home with the base applied, and a private layer where LAYERED."""

    def __init__(self, root, chezmoi, options, layered, spoil=None, network=None):
        self.chezmoi, self.options, self.layered = chezmoi, options, layered
        self.scratch = scratch = Scratch(root)
        scratch.network = network
        home = scratch.home
        self.real_before = outside_state(real_home(), options.by_hand, sys.platform)
        self.steps = {}
        source = clone_base(scratch)
        self.archives = {} if options.download else planted_archives()
        pins = source / source_path(".chezmoidata.yaml")
        pins.write_text(own_pins(pins.read_text(), self.archives))
        if not options.download:
            stand_in_for_the_pins_check(source, scratch.standins)
        scratch.must("git", "-C", str(source), "-c", "user.name=Scratch", "-c", "user.email=scratch@example.invalid",
                     "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty",
                     "-am", "the test's own pins")
        overlay = ""
        if layered and options.overlay:
            overlay = options.overlay
            answer_layer(scratch, overlay)
        elif layered:
            overlay = str(make_layer(scratch, source))
            if spoil:
                spoil(scratch, Path(overlay))
        self.address = options.overlay if layered else None    # a real layer's: kept out of the output
        plant(self.archives, home / ".cache" / "chezmoi")

        # The README's one command for a fresh machine: chezmoi runs the apply, and its hooks, from init.
        self.step("init", "init", "--apply", "--no-tty", "--promptString", "Domain (personal|work)=personal",
                  "--promptString", "Overlay repo git URL=" + overlay, "--promptString", "Display DPI=120")
        self.steps["apply"] = self.steps["init"]
        # Read now: a second apply may add what this one left out.
        self.settings = self.live_settings()
        if self.steps["init"].returncode == 0:
            self.step("verify", "verify", "--exclude=scripts")
            if layered:
                self.step("verify of the layer", *self.layer_flags(), "verify", "--exclude=scripts")

    def live_settings(self):
        settings = self.scratch.home / ".claude" / "settings.json"
        return json.loads(settings.read_text()) if settings.is_file() else {}

    def step(self, label, *args):
        self.steps[label] = self.scratch.chezmoi(self.chezmoi, *args)

    def layer_flags(self):
        home = self.scratch.home
        config = home / ".config" / "chezmoi" / "overlay"
        return ("--config", str(config / "chezmoi.toml"), "--source", str(home / ".local/share/chezmoi-overlay"),
                "--persistent-state", str(config / "chezmoistate.boltdb"),
                "--cache", str(home / ".cache/chezmoi/overlay"))

    def failures(self, *labels):
        """The named steps that did not exit 0, each with the end of its output."""
        out = []
        for label in labels:
            done = self.steps.get(label)
            if done is None:
                out.append(label + " did not run")
            elif done.returncode:
                said = redact(done.stdout + done.stderr, self.address)[-4000:]
                out.append("{} exited {}:\n{}".format(label, done.returncode, said))
        return "\n".join(out)

    @functools.cached_property
    def second(self):
        """Apply again: the files that changed."""
        assert not self.failures("init", "apply"), self.failures("init", "apply")
        before = snapshot(self.scratch.home)
        self.step("second apply", "apply", "--no-tty")
        if self.layered:
            # The base's script that applies the layer ran once, so a second apply of it is asked here.
            self.step("second apply of the layer", *self.layer_flags(), "apply", "--no-tty")
        return differences(before, snapshot(self.scratch.home))


@pytest.fixture(scope="module")
def options(request):
    return getattr(request.config, "scratch_options", None) or parse_options([])[0]


def find_chezmoi():
    return shutil.which("chezmoi", path=os.pathsep.join(system_path()))


def declared_left_out():
    session, variable = (os.environ.get(name) for name in DECLARED_LEFT_OUT)
    # In a session's sandbox (SANDBOX_RUNTIME is set) the real apply can run, so only the runner's own
    # word leaves it out there.
    if os.environ.get("SANDBOX_RUNTIME") and variable != RUNNER_SAYS:
        variable = None
    return bool(session or variable)


def made_up_left_out(options):
    """Why the made-up layer's tests are skipped, or None."""
    if APPLY_THE_MADE_UP_LAYER or options.overlay:
        return None
    return "APPLY_THE_MADE_UP_LAYER is False: each test that applies the made-up layer is left out"


def left_out(options):
    """Why the real apply can't run here, or None. A person's run is never asked."""
    if options.by_hand:
        return None
    reason = guard_reason(real_home(), sys.platform)
    if not reason and not find_chezmoi():
        reason = "chezmoi is not installed"
    return "the real apply is left out: " + reason if reason else None


def applied(options, layered, spoil=None, make=None):
    # The guard first: nothing below it runs where it refuses.
    reason = left_out(options)
    if reason:
        if declared_left_out():
            pytest.skip(reason)
        pytest.fail(reason + ". Nothing was applied, so this fails. Only a person sets " + DECLARED_LEFT_OUT[1]
                    + "=1, outside a sandbox, to pass all the same: no real apply is then tested.", pytrace=False)
    if layered and made_up_left_out(options):
        pytest.skip(made_up_left_out(options))
    chezmoi = find_chezmoi()
    if not chezmoi:
        pytest.fail("chezmoi is not installed, so --by-hand has nothing to run", pytrace=False)
    with contextlib.closing(NoNetwork()) as network, scratch_root() as root:
        watched = not (options.download or options.overlay)
        network = network if watched else None
        yield make(root, chezmoi, network) if make else Applied(root, chezmoi, options, layered, spoil, network)


@pytest.fixture(scope="module")
def base_apply(options):
    yield from applied(options, layered=False)


@pytest.fixture(scope="module")
def layer_apply(options):
    yield from applied(options, layered=True)


@pytest.fixture
def scratch():
    with scratch_root() as root:
        yield Scratch(root)


both = pytest.mark.parametrize("kind", ["base_apply", "layer_apply"])


# --- the guard ------------------------------------------------------------------------------------

def fake_home(tmp_path, writable=()):
    """A home with every guarded folder, read-only except the names in `writable`."""
    home = tmp_path / "home"
    for name in (".local/bin", ".claude", ".config/systemd/user", "Library/LaunchAgents"):
        (home / name).mkdir(parents=True)
    for name in (".local/bin", ".local", ".claude", ".config/systemd/user", ".config/systemd", ".config",
                 "Library/LaunchAgents", "Library", "."):
        os.chmod(home / name, 0o700 if name in writable else 0o500)
    return home


@pytest.fixture
def homes(tmp_path):
    yield lambda **kw: fake_home(tmp_path, **kw)
    for folder, _dirs, _files in os.walk(tmp_path):
        os.chmod(folder, 0o700)


not_root = pytest.mark.skipif(os.getuid() == 0, reason="root can write a read-only folder")


@not_root
def test_guard_allows_a_home_with_nothing_writable(homes):
    assert guard_reason(homes(), "linux", sockets=()) is None


@not_root
@pytest.mark.parametrize("name", [".", ".local/bin", ".claude", ".config", ".config/systemd/user",
                                  "Library/LaunchAgents"])
def test_guard_refuses_each_writable_entry(homes, name):
    assert "writable" in guard_reason(homes(writable=(name,)), "linux", sockets=())


@not_root
def test_guard_refuses_a_missing_entry_that_could_be_made(tmp_path, homes):
    home = homes(writable=(".local",))
    os.chmod(home / ".local", 0o700)
    os.rmdir(home / ".local" / "bin")
    assert ".local/bin" in guard_reason(home, "linux", sockets=())


def test_guard_always_skips_macos(homes):
    assert "Linux" in guard_reason(homes(), "darwin")


@not_root
def test_guard_counts_a_link_with_no_target_as_writable(homes):
    home = homes()
    os.chmod(home / "Library", 0o700)
    os.rmdir(home / "Library" / "LaunchAgents")
    (home / "Library" / "LaunchAgents").symlink_to("nowhere")
    os.chmod(home / "Library", 0o500)
    assert "Library/LaunchAgents" in guard_reason(home, "linux", sockets=())


@not_root
def test_guard_refuses_a_bus_that_answers(tmp_path, homes, monkeypatch):
    home = homes()
    (tmp_path / "s").mkdir()
    monkeypatch.chdir(tmp_path / "s")    # a socket's path is short
    with socket.socket(socket.AF_UNIX) as server:
        server.bind("bus")
        server.listen()
        assert "bus or service manager" in guard_reason(home, "linux", sockets=("bus",))
    assert guard_reason(home, "linux", sockets=("bus", "nothing")) is None


def test_guard_looks_for_the_bus_and_the_manager_where_the_environment_names_them():
    found = manager_sockets({"XDG_RUNTIME_DIR": "/x",
                             "DBUS_SESSION_BUS_ADDRESS": "unix:path=/y/b,guid=1;unix:abstract=z"})
    for place in ("/run/user/{}/bus".format(os.getuid()), "/run/user/{}/systemd/private".format(os.getuid()),
                  "/x/bus", "/x/systemd/private", "/y/b", "\0z"):
        assert place in found


def as_a_person(monkeypatch, terminal=True):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setattr(sys, "stdin", argparse.Namespace(isatty=lambda: terminal))


@pytest.mark.parametrize("session, terminal, said", [(True, True, "a session doesn't use"),
                                                     (False, False, "needs a terminal")])
def test_by_hand_is_refused_in_a_session_and_without_a_terminal(monkeypatch, capsys, session, terminal, said):
    as_a_person(monkeypatch, terminal)
    if session:
        monkeypatch.setenv("CLAUDECODE", "1")
    with pytest.raises(SystemExit):
        parse_options(["--by-hand"])
    assert said in capsys.readouterr().err


def test_the_help_gives_a_persons_command_and_what_the_options_add(capsys):
    with pytest.raises(SystemExit):
        parse_options(["--help"])
    said = capsys.readouterr().out
    assert "\n  uv run --script tests/test-scratch-apply.py --by-hand\n" in said
    for words in ("--download adds: ", "adds: that private layer", "refused where CLAUDECODE is set"):
        assert words in " ".join(said.split()), words


@pytest.mark.parametrize("address", ["ssh://host.invalid/a", "git@host.invalid:a", "http://host.invalid/a",
                                     "https://someone@host.invalid/a", "https://a:pw@host.invalid/a",
                                     "file:///a", "ext::sh -c true", "/no/such/folder", ""])
def test_the_overlay_refuses_all_but_a_folder_and_a_plain_https_address(capsys, address):
    with pytest.raises(SystemExit):
        parse_options(["--overlay", address])
    said = capsys.readouterr().err
    assert "no user part" in said and (not address or address not in said)


def test_the_overlay_takes_a_folder_and_a_plain_https_address(tmp_path):
    assert parse_options(["--overlay", str(tmp_path)])[0].overlay == str(tmp_path)
    assert parse_options(["--overlay", "https://host.invalid/a.git"])[0].overlay == "https://host.invalid/a.git"


def test_git_in_the_scratch_home_takes_no_other_protocol(scratch):
    done = call(scratch, "git", "ls-remote", "git://host.invalid/a")
    assert done.returncode != 0 and "not allowed" in done.stderr


@pytest.mark.parametrize("by_hand", [False, True])
def test_a_missing_chezmoi_fails_a_persons_run_and_skips_any_other(monkeypatch, capsys, by_hand):
    started = stub_the_apply(monkeypatch, None)
    monkeypatch.setenv("DOTFILES_SUITE_SESSION", "job")
    monkeypatch.setattr(shutil, "which", lambda *args, **kw: None)
    as_a_person(monkeypatch)
    argv = ["--by-hand"] if by_hand else []
    # Each outcome is caught whatever it is: a skip that went through would skip this test, not fail it.
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception), match="not installed") as outcome:
        next(applied(parse_options(argv)[0], layered=False))
    assert outcome.type is (pytest.fail.Exception if by_hand else pytest.skip.Exception)
    monkeypatch.setattr(pytest, "main", lambda args, plugins: 0)
    main(argv)
    said = capsys.readouterr().out.splitlines()
    assert started == [] and len(said) == (0 if by_hand else 1)


def test_real_home_does_not_come_from_HOME(monkeypatch, tmp_path):
    before = real_home()
    monkeypatch.setenv("HOME", str(tmp_path))
    assert real_home() == before != tmp_path


def test_the_options_are_off_unless_named_and_the_help_says_who_uses_them(capsys, monkeypatch):
    options, rest = parse_options(["-k", "x"])
    assert (options.by_hand, options.overlay, options.download, rest) == (False, None, False, ["-k", "x"])
    assert parse_options(["--by"])[0].by_hand is False
    with pytest.raises(SystemExit):
        parse_options(["--help"])
    said = capsys.readouterr().out
    for word in ("--by-hand", "--overlay", "--download", "A session doesn't use --by-hand"):
        assert word in " ".join(said.split())


def stub_the_apply(monkeypatch, reason):
    """Replace the guard's answer and the apply itself, so that no test here can start a real one."""
    this, started = sys.modules[__name__], []
    monkeypatch.setattr(this, "Applied", lambda *args: started.append(args) or "applied")
    monkeypatch.setattr(this, "guard_reason", lambda home, platform: reason)
    monkeypatch.setattr(shutil, "which", lambda *args, **kw: "/nonexistent/chezmoi")
    return started


@pytest.mark.parametrize("declared, outcome", [("1", pytest.skip.Exception), ("", pytest.fail.Exception)])
def test_where_the_guard_refuses_no_apply_starts(monkeypatch, declared, outcome):
    monkeypatch.delenv("DOTFILES_SUITE_SESSION", raising=False)
    monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)    # where this is set, a person's "1" counts for nothing
    monkeypatch.setenv("DOTFILES_SCRATCH_APPLY_LEFT_OUT", declared)
    started = stub_the_apply(monkeypatch, "refused here")
    with pytest.raises((pytest.skip.Exception, pytest.fail.Exception), match="refused here") as raised:
        next(applied(parse_options([])[0], layered=False))
    assert raised.type is outcome
    assert started == []


def test_by_hand_runs_the_apply_where_the_guard_refuses(monkeypatch):
    started = stub_the_apply(monkeypatch, "refused here")
    as_a_person(monkeypatch)
    run = applied(parse_options(["--by-hand"])[0], layered=True)
    assert next(run) == "applied" and len(started) == 1
    run.close()


@pytest.mark.parametrize("argv, reason, lines", [([], "refused here", 1), ([], None, 0),
                                                 (["--by-hand"], "refused here", 0)])
def test_a_declared_refusal_is_one_skip_line_and_the_other_tests_still_run(monkeypatch, capsys, argv, reason, lines):
    stub_the_apply(monkeypatch, reason)
    as_a_person(monkeypatch)
    monkeypatch.setenv("DOTFILES_SUITE_SESSION", "job")
    ran = []
    monkeypatch.setattr(pytest, "main", lambda args, plugins: ran.append(args) or 0)
    assert main(argv) == 0 and len(ran) == 1
    said = capsys.readouterr().out.splitlines()
    assert len(said) == lines and all(line.startswith("SKIP: ") for line in said)


# --- nothing outside ------------------------------------------------------------------------------

def test_the_environment_holds_only_the_named_variables(scratch):
    env = scratch.env()
    names = sorted(env)    # alone in the assert: a failure's detail must hold no value
    assert names == sorted(("HOME", "TMPDIR", "PATH", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT",
                                  "GIT_ALLOW_PROTOCOL", "DOTFILES_SKIP_PRE_APPLY", "DOTFILES_SKIP_POST_APPLY",
                                  "SANDBOX_LOCK_MANAGED_DIR"))
    for name in ("HOME", "TMPDIR", "SANDBOX_LOCK_MANAGED_DIR"):
        assert Path(env[name]).is_relative_to(scratch.root), name
    assert os.listdir(env["SANDBOX_LOCK_MANAGED_DIR"]) == []
    assert str(Path(real_home()) / ".local" / "bin") not in env["PATH"].split(os.pathsep)


def test_stand_ins_and_then_the_scratch_tools_come_first_on_path(scratch):
    tools = scratch.home / ".local" / "bin"
    tools.mkdir(parents=True, exist_ok=True)
    for name in (*STAND_INS, "git"):
        (tools / name).write_text("#!/bin/sh\n")
        (tools / name).chmod(0o755)
    path = scratch.env()["PATH"]
    for name in STAND_INS:
        assert shutil.which(name, path=path) == str(scratch.standins.folder / name), name
    assert shutil.which("git", path=path) == str(tools / "git")


def call(scratch, *argv):
    return subprocess.run(argv, env=scratch.env(), cwd=scratch.home, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_stand_ins_answer_the_known_calls(scratch):
    wants = scratch.home / ".config" / "systemd" / "user" / "timers.target.wants"
    wants.mkdir(parents=True)
    (wants / "on.timer").write_text("")
    cert, key = scratch.home / "c.pem", scratch.home / "k.pem"
    for argv, rc, out in (
            (("systemctl", "--user", "daemon-reload"), 0, ""),
            (("systemctl", "--user", "stop", "a.timer"), 0, ""),
            (("systemctl", "--user", "reset-failed", "a.timer"), 0, ""),
            (("systemctl", "--user", "start", "a.timer"), 0, ""),
            (("systemctl", "--user", "is-enabled", "--quiet", "on.timer"), 0, ""),
            (("systemctl", "--user", "is-enabled", "--quiet", "off.timer"), 1, ""),
            (("launchctl", "print", "gui/501"), 0, ""),
            (("launchctl", "print", "gui/501/local.x"), 1, ""),
            (("launchctl", "bootstrap", "gui/501", "x.plist"), 0, ""),
            (("launchctl", "enable", "gui/501/local.x"), 0, ""),
            (("launchctl", "print-disabled", "gui/501"), 0, ""),
            (("launchctl", "bootout", "gui/501/local.x"), 0, ""),
            (("gsettings", "get", "a.b", "c"), 0, "'cwd'\n"),
            (("gsettings", "set", "a.b", "c", "cwd"), 0, ""),
            (("defaults", "read", "a.b", "c"), 0, "Always\n"),
            (("defaults", "write", "a.b", "c", "Always"), 0, ""),
            (("claude", "plugin", "marketplace", "add", "o/r"), 0, ""),
            (("claude", "plugin", "install", "p@r"), 0, ""),
            (("claude", "plugin", "configure", "p@r"), 0, ""),
            (("systemctl", "--user", "try-restart", "a.service"), 0, ""),
            (("mkcert", "-install"), 0, ""),
            (("mkcert", "-cert-file", str(cert), "-key-file", str(key), "localhost"), 0, "")):
        done = call(scratch, *argv)
        assert (done.returncode, done.stdout) == (rc, out), argv
    assert cert.is_file() and key.is_file()
    assert scratch.standins.unknown() == []
    assert len(scratch.standins.calls()) == 22


def test_a_planted_script_that_makes_an_unknown_call_fails_the_check(scratch):
    planted = scratch.root / "planted"
    planted.write_text("#!/bin/sh\nsystemctl --user enable x.timer\nsudo true\nclaude mcp add x\n"
                       "gsettings reset a.b c\nmkcert -cert-file /nowhere/c -key-file /nowhere/k localhost\n")
    planted.chmod(0o755)
    call(scratch, str(planted))
    with pytest.raises(AssertionError) as failure:
        assert_only_known_calls(scratch.standins)
    for said in ("systemctl --user enable x.timer", "sudo true", "claude mcp add x", "gsettings reset",
                 "mkcert -cert-file /nowhere/c"):
        assert said in str(failure.value)


def test_the_outside_check_compares_the_content_of_agent_and_unit_files(tmp_path):
    for rel in ("Library/LaunchAgents/a.plist", ".config/systemd/user/a.timer"):
        (tmp_path / rel).parent.mkdir(parents=True)
        (tmp_path / rel).write_text("before")
    before = outside_state(tmp_path, False, "linux")
    (tmp_path / "Library/LaunchAgents/a.plist").write_text("after!")
    (tmp_path / ".config/systemd/user/b.timer").write_text("new")
    assert differences(before, outside_state(tmp_path, False, "linux")) == [
        ".config/systemd/user/b.timer", "Library/LaunchAgents/a.plist"]


def fake_programs(folder, **programs):
    folder.mkdir(exist_ok=True)
    for name, body in programs.items():
        (folder / name).write_text("#!/bin/sh\n" + body + "\n")
        (folder / name).chmod(0o755)
    return str(folder)


@pytest.mark.parametrize("platform, programs, changed", [
    ("linux", {"systemctl": 'echo "a.timer $(cat "$HOME/state") x y"', "gsettings": 'cat "$HOME/state"'},
     ["setting startup-mode", "timer a.timer", "unit file a.timer"]),
    ("darwin", {"launchctl": 'printf "PID Status Label\\n- 0 local.%s\\n- 0 com.apple.%s\\n" "$(cat "$HOME/state")" "$(cat "$HOME/state")"',
                "defaults": 'cat "$HOME/state"'},
     ["agent local.one", "agent local.two", *("setting " + app for app in BROWSERS)]),
])
def test_a_persons_run_compares_what_is_loaded_and_set(tmp_path, platform, programs, changed):
    path = fake_programs(tmp_path / "bin", **programs) + os.pathsep + os.defpath
    (tmp_path / "state").write_text("one")
    before = outside_state(tmp_path, True, platform, path)
    (tmp_path / "state").write_text("two")
    assert differences(before, outside_state(tmp_path, True, platform, path)) == sorted(changed)
    assert outside_state(tmp_path, False, platform, path) == {}


def test_a_manager_that_cannot_be_read_stops_a_persons_run(tmp_path):
    path = fake_programs(tmp_path / "bin", systemctl="exit 1") + os.pathsep + os.defpath
    with pytest.raises(AssertionError, match="can't read"):
        outside_state(tmp_path, True, "linux", path)


def test_a_link_that_leaves_the_test_folder_is_found(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "stays").symlink_to("../other")
    (tmp_path / "in" / "leaves").symlink_to("/usr")
    (tmp_path / "in" / "unit").symlink_to(SYSTEM_UNITS + "a.service")
    (tmp_path / "in" / "climbs").symlink_to(SYSTEM_UNITS + "../../share")
    assert links_outside(tmp_path / "in", tmp_path) == ["climbs", "leaves"]


def test_a_git_repository_under_a_folder_is_found(tmp_path):
    for rel in ("a/plain/secrets", "a/cloned/.git", "bare/objects", "bare/refs"):
        (tmp_path / rel).mkdir(parents=True)
    (tmp_path / "bare" / "HEAD").write_text("")
    (tmp_path / "a" / "linked").mkdir()
    (tmp_path / "a" / "linked" / ".git").write_text("gitdir: x")
    assert git_repositories(tmp_path) == ["a/cloned", "a/linked", "bare"]
    assert git_repositories(tmp_path / "none") == []


def test_a_real_layers_values_are_answered_from_its_own_template():
    template = ('{{- $a := promptStringOnce . "one" "A?" "d" -}}\n{{ $b := promptBoolOnce . "two" "B?" }}\n'
                '{{ promptIntOnce . "three" "C?" }}')
    assert layer_data(template) == '[data]\n    one = ""\n    two = false\n    three = 0\n'


# --- a step's processes end with it -------------------------------------------------------------------

# Its child calls launchctl by name for 10 s, and its output is its own, so no pipe waits for it.
LINGERS = """(i=0; while [ $i -lt 40 ]; do sleep 0.25; launchctl print gui/1; i=$((i+1)); done) >/dev/null 2>&1 &
echo $! > "$HOME/child"
"""


def running(pid):
    try:
        return Path("/proc/{}/stat".format(pid)).read_text().rsplit(")", 1)[1].split()[0] not in "ZX"
    except OSError:
        return False


linux_only = pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")


@linux_only
@pytest.mark.parametrize("then, status", [("sleep 10", 124), ("sleep 1", 0), ("sleep 1; exit 3", 3)])
def test_a_step_leaves_no_process_behind(scratch, monkeypatch, then, status):
    monkeypatch.setattr(sys.modules[__name__], "STEP_SECONDS", 2)
    fake = fake_programs(scratch.root / "fake", chezmoi=LINGERS + then) + "/chezmoi"
    done = scratch.chezmoi(fake, "apply", "Overlay repo git URL=https://host.invalid/a")
    assert done.returncode == status and done.args == (fake,)
    assert not running((scratch.home / "child").read_text().strip())
    calls = len(scratch.standins.calls())
    time.sleep(0.6)
    assert calls and len(scratch.standins.calls()) == calls


def test_the_steps_together_stay_under_the_runners_deadline(scratch, monkeypatch):
    deadline = int(re.search(r"DEADLINE_DEFAULT = (\d+);", (ROOT / "tools/nx/suites.js").read_text()).group(1))
    assert STEP_SECONDS < deadline and STEPS_END - time.monotonic() < deadline
    fake = fake_programs(scratch.root / "fake", chezmoi='touch "$HOME/started"; sleep 20') + "/chezmoi"
    monkeypatch.setattr(sys.modules[__name__], "STEPS_END", time.monotonic() + 1)
    begun = time.monotonic()
    assert scratch.chezmoi(fake).returncode == 124 and time.monotonic() - begun < 10
    (scratch.home / "started").unlink()
    assert "no time left" in scratch.chezmoi(fake).stderr and not (scratch.home / "started").exists()


# A run of its own that this test signals: the test file is loaded, and nothing in it runs but this.
DRIVER = """
import importlib.util, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("under_signal", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
with module.scratch_root() as root:
    scratch = module.Scratch(root)
    print(scratch.home, flush=True)
    scratch.chezmoi(sys.argv[2])
"""


@linux_only
@pytest.mark.parametrize("number", ENDING)
def test_a_signal_ends_the_group_and_removes_the_folder(tmp_path, number):
    fake = fake_programs(tmp_path / "fake", chezmoi=LINGERS + "sleep 10") + "/chezmoi"
    # PYTHONPYCACHEPREFIX goes with it: without it the driver looks for this file's bytecode beside it
    env = {"PATH": os.defpath, "TMPDIR": str(tmp_path),
           **{k: os.environ[k] for k in ("PYTHONPYCACHEPREFIX",) if k in os.environ}}
    run = subprocess.Popen([sys.executable, "-c", DRIVER, __file__, fake], stdout=subprocess.PIPE, text=True,
                           stderr=subprocess.DEVNULL, env=env)
    child = None
    try:
        home = Path(run.stdout.readline().strip())
        for _ in range(200):
            if (home / "child").is_file() and (home / "child").read_text().strip():
                break
            time.sleep(0.05)
        child = (home / "child").read_text().strip()
        run.send_signal(number)
        run.wait(timeout=30)
        assert not running(child)
        assert not home.parent.exists()
    finally:
        run.kill()
        run.wait()
        if child and running(child):
            os.kill(int(child), signal.SIGKILL)


# --- no hollow pass, and nothing of a real layer in the output ------------------------------------------

def test_a_chezmoi_that_does_nothing_fails_each_check(tmp_path, monkeypatch):
    this = sys.modules[__name__]
    (tmp_path / "real").mkdir()
    monkeypatch.setattr(this, "real_home", lambda: tmp_path / "real")
    fake = fake_programs(tmp_path / "fake", chezmoi="exit 0") + "/chezmoi"
    with scratch_root() as root:
        run = Applied(root, fake, parse_options([])[0], layered=False)
        assert not run.failures("init", "apply", "verify")
        for check in (lambda: assert_expected_calls(run.scratch.standins, "linux"),
                      lambda: assert_a_run_script_ran(run.scratch.home, "linux"),
                      lambda: assert_archives_stand(run.scratch.home, False)):
            with pytest.raises(AssertionError):
                check()


def test_the_checks_pass_where_the_work_was_done(scratch):
    for made in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "start", "disk-audit.timer"]):
        with open(scratch.standins.log, "a") as log:
            log.write(json.dumps({"call": made, "known": True}) + "\n")
    (scratch.home / ".cache" / "pre-commit").mkdir(parents=True)
    for rel in archive_targets():
        (scratch.home / rel).parent.mkdir(parents=True, exist_ok=True)
        (scratch.home / rel).write_text("planted\n")
    assert_expected_calls(scratch.standins, "linux")
    assert_a_run_script_ran(scratch.home, "linux")
    assert_archives_stand(scratch.home, False)


def test_a_real_layers_address_and_paths_stay_out_of_the_output(scratch):
    address = "https://host.invalid/someone/layer.git"
    text = "fatal: {}: host.invalid said no\nEdit(~/.hidden/keys/**) //srv/hidden".format(address)
    run = Applied.__new__(Applied)
    run.address, run.steps = address, {"apply": subprocess.CompletedProcess(["x"], 1, "", text)}
    with open(scratch.standins.log, "w") as log:
        log.write(json.dumps({"call": ["sudo", "/srv/hidden"], "known": False}) + "\n")
    with pytest.raises(AssertionError) as unknown:
        assert_only_known_calls(scratch.standins, address)
    missing = shown_missing(["permissions.deny: Edit(~/.hidden)", "permissions.deny: //srv/hidden"], address)
    for said in (run.failures("apply"), str(unknown.value), missing):
        assert "host.invalid" not in said and "hidden" not in said, said
    assert "fatal" in run.failures("apply") and missing == "permissions.deny: 2 missing"
    assert redact(text, None) == text


def test_a_layer_that_does_not_clone_is_not_named(scratch):
    address = str(scratch.root / "no-such-layer")
    with pytest.raises(AssertionError) as failure:
        answer_layer(scratch, address)
    assert "did not clone" in str(failure.value) and "no-such-layer" not in str(failure.value)


def test_a_real_layers_config_is_written_before_init(tmp_path, monkeypatch):
    this = sys.modules[__name__]
    monkeypatch.setattr(this, "real_home", lambda: tmp_path / "real")
    layer = tmp_path / "layer"
    layer.mkdir()
    (layer / ".chezmoi.toml.tmpl").write_text('{{ promptStringOnce . "one" "?" }}\n')
    fake = fake_programs(tmp_path / "fake", chezmoi="exit 0") + "/chezmoi"
    with scratch_root() as root:
        scratch = Scratch(root)
        for argv in (("init", "-q", "-b", "main"), ("add", "-A"),
                     ("-c", "user.name=a", "-c", "user.email=a@example.invalid", "commit", "-q", "-m", "a")):
            scratch.must("git", "-C", str(layer), *argv)
    with scratch_root() as root:
        run = Applied(root, fake, parse_options(["--overlay", str(layer)])[0], layered=True)
        config = run.scratch.home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml"
        assert config.read_text() == '[data]\n    one = ""\n' and run.address == str(layer)


# --- a signal at any moment of a step -------------------------------------------------------------------

@linux_only
@pytest.mark.parametrize("number", ENDING)
@pytest.mark.parametrize("moment", ["while it starts", "while it ends"])
def test_a_signal_at_any_moment_of_a_step_leaves_no_child(scratch, monkeypatch, number, moment):
    this, started = sys.modules[__name__], []
    start, end = subprocess.Popen, end_group

    def starts(*args, **kw):
        process = start(*args, **kw)
        started.append(process.pid)
        if moment == "while it starts":
            signal.raise_signal(number)    # before the caller holds the process
        return process

    def ends(process):
        if moment == "while it ends":
            signal.raise_signal(number)    # before anything is killed
        end(process)

    monkeypatch.setattr(subprocess, "Popen", starts)
    monkeypatch.setattr(this, "end_group", ends)
    monkeypatch.setattr(this, "STEP_SECONDS", 1)
    fake = fake_programs(scratch.root / "fake", chezmoi="exec sleep 30") + "/chezmoi"
    try:
        with pytest.raises(KeyboardInterrupt):
            scratch.chezmoi(fake)
        assert started and not running(started[0])
    finally:
        for pid in started:
            if running(pid):
                os.killpg(pid, signal.SIGKILL)


# --- what a person is told, and what a run writes in the checkout -----------------------------------------

def help_text(capsys):
    with pytest.raises(SystemExit):
        parse_options(["--help"])
    return " ".join(capsys.readouterr().out.split())


def test_the_help_says_what_is_written_outside_the_scratch_folder(capsys):
    said = help_text(capsys)
    for words in ("uv writes its cache", "may download pytest and a Python", "pytest-of-",
                  "Nothing is written in the checkout"):
        assert words in said, words


def test_the_help_says_that_a_real_layers_scripts_run(capsys):
    said = help_text(capsys)
    for words in ("the layer's own scripts run", "ssh, curl, gh, brew and security", "full path"):
        assert words in said, words


@pytest.mark.parametrize("name", ["ssh", "curl", "gh", "brew", "security"])
def test_a_program_that_reaches_out_is_recorded_and_fails(scratch, name):
    assert shutil.which(name, path=scratch.env()["PATH"]) == str(scratch.standins.folder / name)
    assert call(scratch, name, "x").returncode != 0
    assert scratch.standins.unknown() == [name + " x"]


def copied_checkout(folder):
    """This file and what it imports, with no chezmoi to find, so that no run of the copy can start one.
    It has one test of its own, which asks for the real apply."""
    (folder / "tests").mkdir(parents=True)
    for name in ("small_env.py", "source_dir.py"):
        shutil.copy(ROOT / "tests" / name, folder / "tests")
    text = Path(__file__).read_text()
    assert text.count("def find_chezmoi():\n") == 1
    text = text.replace("def find_chezmoi():\n", "def find_chezmoi():\n    return None\n")
    copy = folder / "tests" / "test-scratch-apply.py"
    copy.write_text(text + "\n\ndef test_probe(base_apply):\n    pass\n")
    return copy


@pytest.mark.parametrize("declared, passes", [({}, False), ({"DOTFILES_SUITE_SESSION": "job"}, True),
                                              ({"DOTFILES_SCRATCH_APPLY_LEFT_OUT": "1"}, True),
                                              ({"DOTFILES_SCRATCH_APPLY_LEFT_OUT": "1", "SANDBOX_RUNTIME": "1"}, False),
                                              ({"DOTFILES_SCRATCH_APPLY_LEFT_OUT": "runner", "SANDBOX_RUNTIME": "1"},
                                               True)])
def test_a_run_that_applied_nothing_exits_0_only_where_that_is_declared(tmp_path, declared, passes):
    copy = copied_checkout(tmp_path / "checkout")
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "TMPDIR": str(tmp_path), **declared}
    done = subprocess.run([sys.executable, str(copy), "-k", "test_probe"], env=env, cwd=copy.parent.parent,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert (done.returncode == 0) is passes, done.stdout[-2000:]
    assert ("SKIP: " if passes else "FAIL: ") in done.stdout
    left = sorted(p.name for p in copy.parent.parent.rglob("*") if p.name in ("__pycache__", ".pytest_cache"))
    assert left == []


def runner():
    spec = importlib.util.spec_from_file_location("apply_suites_read", ROOT / "tests" / "apply-suites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Seen(Exception):
    pass


@pytest.mark.parametrize("run", ["after an apply", "nightly suites", "nightly audit", "landing"])
def test_the_runner_declares_the_runs_that_have_no_sandbox(monkeypatch, tmp_path, run):
    """Nothing is run: each path of the runner is stopped where it hands on its environment."""
    module, seen = runner(), {}

    def stop(env, *args, **kw):
        seen.update(env)
        raise Seen

    def audit(*args, **kw):
        stop(kw["env"])

    monkeypatch.setattr(module, "hook_env", lambda: {})
    monkeypatch.setattr(module, "state_dir", lambda: tmp_path)
    monkeypatch.setattr(module, "lock_path", lambda env: tmp_path / "lock")
    monkeypatch.setattr(module, "take_lock", lambda lock: True)
    monkeypatch.setattr(module, "post_body", stop)
    monkeypatch.setattr(module, "share_claim", stop)
    monkeypatch.setattr(module.signal, "signal", lambda *args: None)
    with pytest.raises(Seen):
        if run == "after an apply":
            module.post_run()
        elif run == "nightly audit":
            monkeypatch.setattr(module.subprocess, "run", audit)
            module.run_audit([], {}, None)
        else:
            module.run_suites([], {}, "x", cached=run == "landing", mutants=False)
    assert seen.get("DOTFILES_SCRATCH_APPLY_LEFT_OUT") == (None if run == "landing" else "runner")


def test_the_refusal_says_who_may_declare_it_and_what_is_then_untested(monkeypatch):
    stub_the_apply(monkeypatch, "refused here")
    for name in (*DECLARED_LEFT_OUT, "SANDBOX_RUNTIME"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(pytest.fail.Exception) as failure:
        next(applied(parse_options([])[0], layered=False))
    for words in ("Only a person sets DOTFILES_SCRATCH_APPLY_LEFT_OUT=1", "outside a sandbox",
                  "no real apply is then tested"):
        assert words in str(failure.value), words


def test_the_suite_is_handed_the_runners_declaration():
    lines = (ROOT / "tests" / "coverage.map").read_text().splitlines()
    assert "env test-scratch-apply.py DOTFILES_SCRATCH_APPLY_LEFT_OUT" in lines


# --- a real layer's settings script, and the time all steps share -----------------------------------------

def test_a_failing_settings_script_of_a_real_layer_names_no_path(scratch):
    fragment = scratch.home / ".dotlocal" / "claude" / "settings-declared"
    fragment.parent.mkdir(parents=True)
    fragment.write_text('echo "no such file: /srv/hidden/key at host.invalid" >&2\nexit 1\n')
    run = argparse.Namespace(scratch=scratch, address="https://host.invalid/a.git", failures=lambda *a: "")
    with pytest.raises(AssertionError) as failure:
        test_apply_leaves_the_layers_denies_and_sandbox_in_the_settings(run)
    said = str(failure.value)
    assert "no such file" in said and "hidden" not in said and "host.invalid" not in said


def test_the_git_and_scaffold_steps_share_the_time_of_all_steps(scratch, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "STEPS_END", time.monotonic() + 1)
    begun = time.monotonic()
    assert scratch.run("sleep", "20").returncode == 124 and time.monotonic() - begun < 10
    done = scratch.run("touch", "started")
    assert "no time left" in done.stderr and not (scratch.home / "started").exists()
    with pytest.raises(AssertionError, match="no time left"):
        clone_base(scratch)


# --- the made-up layer can be left out ------------------------------------------------------------------

@pytest.mark.parametrize("on, argv, layered, left", [(True, [], True, False), (False, [], True, True),
                                                     (False, [], False, False),
                                                     (False, ["--overlay", "."], True, False)])
def test_one_switch_leaves_out_the_made_up_layers_tests(monkeypatch, capsys, on, argv, layered, left):
    this = sys.modules[__name__]
    started = stub_the_apply(monkeypatch, None)
    monkeypatch.setattr(this, "APPLY_THE_MADE_UP_LAYER", on, raising=False)
    run = applied(parse_options(argv)[0], layered=layered)
    if left:
        with pytest.raises(pytest.skip.Exception, match="APPLY_THE_MADE_UP_LAYER"):
            next(run)
    else:
        assert next(run) == "applied"
        run.close()
    assert len(started) == (0 if left else 1)
    monkeypatch.setattr(pytest, "main", lambda args, plugins: 0)
    main(argv)
    assert ("APPLY_THE_MADE_UP_LAYER" in capsys.readouterr().out) is (not on and not argv)


# --- no request leaves ------------------------------------------------------------------------------

def test_a_request_that_would_leave_is_seen_and_refused(scratch):
    """The real check of the pins, which the applies here have a stand-in for, is the request."""
    with contextlib.closing(NoNetwork()) as network:
        scratch.network = network
        done = scratch.run("python3", str(ROOT / "setup" / "external-pins"), "check", timeout=60)
    assert done.returncode == 0 and "not checked" in done.stdout, done.stderr
    assert network.asked == ["CONNECT api.github.com:443"] * (len(pinned_archives()) + len(pinned_skills()))


def test_the_stand_in_for_the_pins_check_writes_its_call_down(scratch):
    (scratch.root / "setup").mkdir()
    (scratch.root / "setup" / "external-pins").touch()
    stand_in_for_the_pins_check(scratch.root, scratch.standins)
    for word in ("check", "bump"):
        assert call(scratch, "python3", str(scratch.root / "setup" / "external-pins"), word).returncode == 0
    assert [row["call"] for row in scratch.standins.calls()] == [["external-pins", "check"], ["external-pins", "bump"]]
    assert scratch.standins.unknown() == ["external-pins bump"]


# --- the planted archives ---------------------------------------------------------------------------

def test_an_archive_is_planted_for_every_external(tmp_path):
    archives = planted_archives()
    template = (ROOT / source_path(".chezmoiexternal.toml.tmpl")).read_text()
    assert len(re.findall(r'^\[".*"\]$', template, re.M)) == 3 + 2  # three archives, one skill entry twice
    assert len(archives) == 3 + len(pinned_skills()) == (ROOT / source_path(".chezmoidata.yaml")).read_text().count("\n    sha256: ")
    plant(archives, tmp_path)
    for url, data in archives.items():
        assert (tmp_path / "external" / hashlib.sha256(url.encode()).hexdigest()).read_bytes() == data


def test_planted_archives_pass_the_skill_check(tmp_path):
    """Extracts the skill archive as .chezmoiexternal.toml.tmpl says to, then runs the apply's check."""
    home = tmp_path / "home"
    archives = planted_archives()
    for skill in pinned_skills():
        url = "https://github.com/{repo}/archive/refs/tags/v{version}.tar.gz".format(**skill)
        root = "{}-{}".format(skill["repo"].split("/")[1], skill["version"])
        target = home / ".claude" / "skills" / skill["name"]
        target.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(archives[url]), mode="r:gz") as tar:
            for member in tar.getmembers():
                if member.isfile() and member.name.startswith(root + "/" + skill["subtree"] + "/"):
                    rel = "/".join(member.name.split("/")[1 + len(skill["subtree"].split("/")):])
                    (target / rel).write_bytes(tar.extractfile(member).read())
                elif member.name == root + "/LICENSE":
                    (target / "LICENSE").write_bytes(tar.extractfile(member).read())
    script = (ROOT / source_path("run_onchange_after_verify-skill-externals.sh.tmpl")).read_text()
    calls = "".join('check_skill "{name}" "{version}"\n'.format(**s) for s in pinned_skills())
    script, count = re.subn(r"\{\{ range \.skill_externals \}\}.*?\{\{ end \}\}\n", lambda _: calls, script,
                            flags=re.S)
    assert count == 1
    done = subprocess.run(["sh", "-c", script], env={"HOME": str(home), "PATH": os.defpath},
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# --- the comparison and the settings ------------------------------------------------------------------

def test_the_comparison_names_each_change_but_the_left_out(tmp_path):
    for rel, text in (("same", "1"), ("edited", "1"), ("gone", "1"), (".local/state/dotfiles/apply.log", "1")):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / "link").symlink_to("same")
    before = snapshot(tmp_path)
    (tmp_path / "edited").write_text("2")
    (tmp_path / "gone").unlink()
    (tmp_path / "new").write_text("1")
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("edited")
    (tmp_path / ".local/state/dotfiles/apply.log").write_text("2")
    assert differences(before, snapshot(tmp_path)) == ["edited", "gone", "link", "new"]


def test_the_settings_check_names_what_is_missing():
    declared = {"permissions": {"deny": ["Edit(a)"]},
                "sandbox": {"enabled": True, "filesystem": {"allowWrite": ["~/x"]}}}
    merged = {"permissions": {"deny": ["Edit(base)", "Edit(a)"]},
              "sandbox": {"enabled": True, "filesystem": {"allowWrite": ["~/y", "~/x"], "denyRead": []}}}
    assert missing_from(merged, declared) == []
    base_only = {"permissions": {"deny": ["Edit(base)"]}, "sandbox": {"filesystem": {"allowWrite": ["~/y"]}}}
    assert missing_from(base_only, declared) == [
        "permissions.deny: Edit(a)", "sandbox.enabled", "sandbox.filesystem.allowWrite: ~/x"]


# --- the source and the layer, built with no chezmoi ------------------------------------------------

def test_the_clone_holds_the_working_tree_in_one_commit_and_leaves_the_checkout_alone(scratch):
    repo = scratch.root / "repo"

    def git(*argv):
        return scratch.must("git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *argv)

    repo.mkdir()
    git("init", "-q", "-b", "main")
    for name, text in ((".gitignore", "ignored\n"), ("kept", "first version"), ("gone", "x"), ("staged", "old"),
                       ("sub/edited", "old")):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text)
    (repo / "link").symlink_to("kept")
    git("add", "-A")
    git("commit", "-q", "-m", "one")
    old = git("rev-parse", "HEAD:kept").strip()
    (repo / "kept").write_text("new")
    git("commit", "-q", "-a", "-m", "two")
    (repo / "staged").write_text("new")
    git("add", "staged")
    (repo / "sub" / "edited").write_text("new")
    (repo / "gone").unlink()
    (repo / "untracked").write_text("new")
    (repo / "ignored").write_text("new")
    before = (git("rev-parse", "HEAD"), git("ls-files", "-s"), git("status", "--porcelain"))

    source = clone_base(scratch, repo)

    assert source == scratch.home / ".local" / "share" / "chezmoi"
    held = {name: (source / name).read_text() for name in ("kept", "staged", "sub/edited", "untracked")}
    assert held == dict.fromkeys(held, "new")
    assert os.readlink(source / "link") == "kept"
    assert not (source / "gone").exists() and not (source / "ignored").exists()
    assert call(scratch, "git", "-C", str(source), "status", "--porcelain").stdout == ""
    assert (git("rev-parse", "HEAD"), git("ls-files", "-s"), git("status", "--porcelain")) == before
    # Shallow, and its own: no old object, and none borrowed.
    assert (source / ".git" / "shallow").is_file()
    assert call(scratch, "git", "-C", str(source), "cat-file", "-e", old).returncode != 0
    assert not (source / ".git" / "objects" / "info" / "alternates").exists()


def test_the_base_clone_holds_this_checkout(scratch):
    source = clone_base(scratch)
    mine = Path(__file__).resolve().relative_to(ROOT)
    assert (source / mine).read_bytes() == (ROOT / mine).read_bytes()


def test_the_layer_from_the_skeleton_is_complete(scratch):
    """overlay-doctor's verdict on the layer, and every file a layer script reads is there. Doctor
    asks chezmoi for one optional switch; it gets a program that fails, so this needs no chezmoi."""
    source = clone_base(scratch)
    layer = make_layer(scratch, source)
    traps = scratch.root / "doctor-traps"
    traps.mkdir()
    for name in ("chezmoi", "claude"):
        (traps / name).write_text("#!/bin/sh\nexit 1\n")
        (traps / name).chmod(0o755)
    env = scratch.env() | {"OVERLAY_SRC": str(layer), "BASE_SRC": str(source),
                           "PATH": os.pathsep.join([str(traps), *system_path()])}
    done = subprocess.run(["python3", str(source / "setup" / "overlay-doctor")], env=env, cwd=scratch.home,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    for script in layer.glob("run_*.tmpl"):
        for path in re.findall(r'\{\{ include "([^"]+)"', script.read_text()):
            if "stat (joinPath" not in script.read_text():
                assert (layer / path).is_file(), (script.name, path)
    assert call(scratch, "git", "-C", str(layer), "status", "--porcelain").stdout == ""


# --- the real apply's tests: where the guard refuses, each fails, or is skipped in a declared run --------------------------------------

@both
def test_apply_exits_0_without_a_prompt(request, kind):
    run = request.getfixturevalue(kind)
    assert not run.failures("init", "apply"), run.failures("init", "apply")


@both
def test_apply_verify_exits_0(request, kind):
    run = request.getfixturevalue(kind)
    labels = ["verify"] + (["verify of the layer"] if run.layered else [])
    assert not run.failures(*labels), run.failures(*labels)


def test_apply_applies_the_private_layer(layer_apply):
    home = layer_apply.scratch.home
    assert (home / ".local/share/chezmoi-overlay/.git").is_dir()
    assert (home / ".dotlocal/claude/settings-declared").is_file()


def lacking(run, settings=None):
    """The layer's sandbox keys and denies, as its deployed fragment declares them now, that SETTINGS
    does not hold."""
    fragment = run.scratch.home / ".dotlocal" / "claude" / "settings-declared"
    assert fragment.is_file(), run.failures("init", "apply")
    declared = json.loads(run.scratch.must("bash", str(fragment), address=run.address))["declared"]
    wanted = {key: value for key, value in declared.items() if key == "sandbox"}
    if "deny" in declared.get("permissions", {}):
        wanted["permissions"] = {"deny": declared["permissions"]["deny"]}
    if not run.options.overlay:
        assert set(wanted) == {"permissions", "sandbox"}
    return missing_from(run.settings if settings is None else settings, wanted)


def test_apply_leaves_the_layers_denies_and_sandbox_in_the_settings(layer_apply):
    missing = lacking(layer_apply)
    if missing:    # not asserted: pytest would print the entries of a real layer
        said = layer_apply.steps["apply"].stdout + layer_apply.steps["apply"].stderr
        lines = [] if layer_apply.address else [li for li in said.splitlines() if "chezmoi:" in li or "settings" in li]
        pytest.fail("after the first apply the settings lack:\n" + shown_missing(missing, layer_apply.address)
                    + "\nthe apply said:\n" + "\n".join(lines), pytrace=False)


@both
def test_apply_again_changes_no_file(request, kind):
    run = request.getfixturevalue(kind)
    changed = run.second
    labels = ["second apply"] + (["second apply of the layer"] if run.layered else [])
    assert not run.failures(*labels), run.failures(*labels)
    assert not changed, "a second apply changed:\n" + "\n".join(changed)
    if run.layered:
        missing = lacking(run, run.live_settings())
        assert not missing, shown_missing(missing, run.address)


@both
def test_apply_starts_no_unknown_call_and_leaves_nothing_outside(request, kind):
    run = request.getfixturevalue(kind)
    assert not run.failures("init", "apply"), run.failures("init", "apply")
    run.second    # both applies are judged
    home = run.scratch.home
    assert_only_known_calls(run.scratch.standins, run.address)
    assert differences(run.real_before, outside_state(real_home(), run.options.by_hand, sys.platform)) == []
    assert git_repositories(home / "Devel") == []
    assert links_outside(home, run.scratch.root) == []


@both
def test_apply_did_its_work(request, kind):
    run = request.getfixturevalue(kind)
    assert not run.failures("init", "apply"), run.failures("init", "apply")
    assert_expected_calls(run.scratch.standins, sys.platform)
    assert_a_run_script_ran(run.scratch.home, sys.platform)
    assert_archives_stand(run.scratch.home, run.options.download)


@both
def test_apply_takes_the_planted_archives(request, kind):
    run = request.getfixturevalue(kind)
    assert not run.failures("init", "apply"), run.failures("init", "apply")
    if run.options.download:
        return
    found = {p.name: p.read_bytes() for p in (run.scratch.home / ".cache/chezmoi/external").iterdir()}
    assert found == {hashlib.sha256(url.encode()).hexdigest(): data for url, data in run.archives.items()}


@both
def test_apply_sends_no_request(request, kind):
    run = request.getfixturevalue(kind)
    if not run.scratch.network:
        pytest.skip("--download and --overlay may send requests")
    assert not run.failures("init", "apply"), run.failures("init", "apply")
    run.second    # both applies are judged
    assert run.scratch.network.asked == []
    assert ["external-pins", "check"] in [row["call"] for row in run.scratch.standins.calls()]


ADDED = "Edit(~/.local/state/example-domain-tool/added/**)"


def test_a_changed_declaration_reaches_the_settings_without_a_question(layer_apply):
    run = layer_apply
    if run.options.overlay:
        pytest.skip("a real layer's declaration is not edited")
    run.second
    source = run.scratch.home / ".local/share/chezmoi-overlay/dot_dotlocal/claude/executable_settings-declared"
    edit(source, DENY, DENY + '"' + ADDED + '", ')
    labels = ("apply after a change", "apply of the layer after a change")
    run.step(labels[0], "apply", "--no-tty")
    run.step(labels[1], *run.layer_flags(), "apply", "--no-tty")
    assert not run.failures(*labels), run.failures(*labels)
    live = run.live_settings()
    assert ADDED in live["permissions"]["deny"]
    assert not lacking(run, live)


def blank_deny(scratch, layer):
    """A deny the merge refuses, so that it leaves the layer's whole deny list out."""
    edit(layer / "dot_dotlocal" / "claude" / "executable_settings-declared", DENY, DENY + '"", ')
    scratch.must("git", "-C", str(layer), "-c", "user.name=Scratch Layer", "-c",
                 "user.email=scratch@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "-am", "blank")


def test_a_merge_that_does_not_land_fails_the_first_install(options):
    if options.overlay:
        pytest.skip("a real layer's declaration is not edited")
    for run in applied(options, layered=True, spoil=blank_deny):
        done = run.steps["init"]
        assert done.returncode != 0, "the install exited 0"
        assert "NOT MERGED" in done.stderr, redact(done.stderr, None)[-3000:]


# --- the move into home/, and the way back ----------------------------------------------------------------

# The last commit with the files at the checkout's top. The rehearsal leaves this suite when the move has
# been applied on every machine.
BEFORE_THE_MOVE = "1402edf5"
CHECKOUTS = (".local/share/chezmoi/", ".local/share/chezmoi-overlay/")
COMMITTER = ("-c", "user.name=Scratch", "-c", "user.email=scratch@example.invalid", "-c", "commit.gpgsign=false",
             "-c", "core.hooksPath=/dev/null")
# How a layer moves, and how it goes back: the steps that a person follows, run in the layer's checkout.
MOVE_A_LAYER = r"""set -e
grep -E '^[^#]*/.' .gitignore | sed -E 's|^(!?)/?|\1home/|' > "$TMPDIR/ignore-lines" || true
cat "$TMPDIR/ignore-lines" >> .gitignore && git add .gitignore
git commit -q --allow-empty -m "chore: ignore the same files below home/"
git switch -q -c layout-home
git ls-tree --name-only HEAD | grep -vxE '\.git.*|\.claude|\.codespellrc|\.us-spelling-lint|README\.md|AGENTS\.md|CLAUDE\.md|docs|tests|PRIVATE-REASONS|CHECKS-LEFT-OUT|LEAK-EXAMPLES' > "$TMPDIR/to-move"
mkdir home
while IFS= read -r n; do git mv "$n" home/ || exit 1; done < "$TMPDIR/to-move"
ls home/.chezmoiignore > /dev/null && echo home > .chezmoiroot && git add .chezmoiroot
git commit -q -m "refactor: move all that chezmoi reads into home/"
git switch -q main && git merge -q --no-ff -m "Merge branch 'layout-home'" layout-home
"""
TAKE_A_LAYER_BACK = r"""set -e
git revert --no-edit -m 1 "$(git log -1 --merges --grep=layout-home --format=%H)" > /dev/null
echo home >> .chezmoiignore && git add .chezmoiignore
git commit -q -m "chore: skip the folder home"
"""


def photo(home):
    """{path: rights and content} of each file, link and folder of HOME. Of the two checkouts only the Git
    hooks count: the rest of them is what moves."""
    found = {}
    for folder, dirs, files in os.walk(home):
        for name in dirs + files:
            path = Path(folder) / name
            rel = path.relative_to(home).as_posix()
            if rel in LEFT_OUT or rel.startswith(CHECKOUTS) and "/.git/hooks/" not in rel:
                continue
            what = "folder" if path.is_dir() and not path.is_symlink() else fingerprint(path)
            found[rel] = "{:o} {}".format(path.lstat().st_mode & 0o7777, what)
    return found


def meant_changes(platform=sys.platform):
    """What the move changes in a home folder of PLATFORM: the list of the comparison."""
    spec = importlib.util.spec_from_file_location("layout_compare", ROOT / "tests" / "test-layout-compare.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {name for name, entry in module.ALLOWED.items() if platform in entry[0] and not name.endswith(".sh")}


class Rehearsal(Applied):
    """A scratch home with the base and a layer as they were before the move, and the commits of the move
    and of the way back for both. `base` and `layer` are (before, moved, back)."""

    def __init__(self, root, chezmoi, options, network):
        self.chezmoi, self.options, self.layered = chezmoi, options, True
        self.address, self.steps, self.ran = options.overlay, {}, {}
        self.scratch = scratch = Scratch(root)
        scratch.network = network
        self.home = home = scratch.home
        self.archives = {} if options.download else planted_archives()
        self.source, self.kept = home / ".local/share/chezmoi", root / "kept"
        self.origin = scratch.root / "layer"
        self.kept.mkdir()
        self.base = self.make_base()
        self.layer = self.make_the_layer()
        plant(self.archives, home / ".cache" / "chezmoi")
        self.step("init", "init", "--apply", "--no-tty", "--promptString", "Domain (personal|work)=personal",
                  "--promptString", "Overlay repo git URL=" + str(self.origin), "--promptString", "Display DPI=120")
        assert not self.failures("init"), self.failures("init")
        self.start = self.look()

    def git(self, where, *args):
        return self.scratch.must("git", "-C", str(where), *COMMITTER, *args, address=self.address).strip()

    def commit(self, where, message):
        self.git(where, "add", "-A", "-f")
        self.git(where, "commit", "-q", "-m", message)
        return self.git(where, "rev-parse", "HEAD")

    def make_base(self):
        source, scratch = self.source, self.scratch
        source.mkdir(parents=True)
        self.git(source, "init", "-q", "-b", "main")
        packed = str(scratch.root / "before.tar")
        scratch.must("git", "-C", str(ROOT), "archive", "-o", packed, BEFORE_THE_MOVE)
        scratch.must("tar", "-x", "-f", packed, "-C", str(source))
        self.own(source / Path(source_path(".chezmoidata.yaml")).name)
        before = self.commit(source, "before the move")
        copy_working_tree(scratch, ROOT, source)
        self.own(source / source_path(".chezmoidata.yaml"))
        moved = self.commit(source, "the move")
        back = self.take_back(before)
        self.git(source, "reset", "-q", "--hard", before)
        return before, moved, back

    def own(self, pins):
        """The test's own archives and its stand-in, in the tree that is checked out."""
        pins.write_text(own_pins(pins.read_text(), self.archives))
        if not self.options.download:
            stand_in_for_the_pins_check(self.source, self.scratch.standins)

    def take_back(self, before, line="home\n", without=None):
        """The commit that takes the base's move back, on top of it."""
        source = self.source
        self.git(source, "restore", "--source=" + before, "--staged", "--worktree", "--", ".")
        with open(source / Path(source_path(".chezmoiignore")).name, "a") as file:    # at the top again
            file.write(line)
        if without:
            (source / Path(without).name).unlink()
        return self.commit(source, "chore: take the move back")    # a commit message check runs after init

    def make_the_layer(self):
        """The layer's repository, whose main stands before the move, and its three commits."""
        origin = self.origin
        if self.options.commits:
            done = self.scratch.run("git", "clone", "-q", "--no-hardlinks", self.address, str(origin))
            if done.returncode:
                raise AssertionError("the layer did not clone:\n" + redact(done.stderr, self.address)[-2000:])
            commits = tuple(self.git(origin, "rev-parse", "--verify", name + "^{commit}") for name in self.options.commits)
            self.git(origin, "checkout", "-q", "-B", "main", commits[0])
            answer_layer(self.scratch, str(origin))
            return commits
        make_layer(self.scratch, self.source)
        commits = [self.git(origin, "rev-parse", "HEAD")]
        for steps in (MOVE_A_LAYER, TAKE_A_LAYER_BACK):
            names = {"GIT_{}_{}".format(who, what): value for who in ("AUTHOR", "COMMITTER")
                     for what, value in (("NAME", "Scratch"), ("EMAIL", "scratch@example.invalid"))}
            self.scratch.must("sh", "-c", 'cd "$1" && eval "$2"', "sh", str(origin), steps, extra=names)
            commits.append(self.git(origin, "rev-parse", "HEAD"))
        self.git(origin, "reset", "-q", "--hard", commits[0])
        return tuple(commits)

    def go(self, base=None, layer=None):
        """Bring the checkouts forward, as a land does. Git leaves what it ignores where it lies."""
        if base:
            self.git(self.source, "merge", "-q", "--ff-only", base)
        if layer:
            checkout = self.home / CHECKOUTS[1]
            self.git(checkout, "fetch", "-q", str(self.origin), layer)
            self.git(checkout, "merge", "-q", "--ff-only", layer)

    def apply(self, stage, base=True, layer=True):
        """Apply, note each script that ran, and give back what the home folder then holds."""
        for name, wanted, flags in (("base", base, ()), ("layer", layer, self.layer_flags())):
            if not wanted:
                continue
            label = "{}, the {}".format(stage, name)
            self.step("status: " + label, *flags, "status", "--no-tty", "--include=scripts")
            self.step(label, *flags, "apply", "--no-tty")
            failed = self.failures("status: " + label, label)
            assert not failed, failed
            self.ran[label] = [Path(line[3:]).name for line in self.steps["status: " + label].stdout.splitlines()]
        assert_only_known_calls(self.scratch.standins, self.address)
        return self.look()

    def layers(self):
        return ("base", ()), ("layer", self.layer_flags())

    def look(self):
        """The home folder, and what each layer manages: an apply leaves a file that its source lost."""
        found = photo(self.home)
        for name, flags in self.layers():
            label = "managed by the " + name
            self.step(label, *flags, "managed", "--exclude=scripts")
            assert not self.failures(label), self.failures(label)
            found |= {"{}: {}".format(label, rel): "managed" for rel in self.steps[label].stdout.splitlines()}
        return found

    def keep(self, name):
        shutil.copytree(self.home, self.kept / name, symlinks=True)

    def return_to(self, name):
        small_env.remove_tree(self.home)
        shutil.copytree(self.kept / name, self.home, symlinks=True)

    def leave_bytecode(self):
        """What a hand-run test leaves in both checkouts, which no Git step takes away."""
        for checkout in CHECKOUTS:
            for folder in (source_path(), source_path("private_dot_local/bin")):
                made = self.home / checkout / folder / "__pycache__"
                made.mkdir(parents=True, exist_ok=True)
                (made / "x.pyc").write_text("x")


@pytest.fixture(scope="module")
def rehearsal(options):
    if options.overlay and not options.commits:
        pytest.skip("--overlay without --commits: the rehearsal needs the layer's three commits")
    yield from applied(options, layered=True, make=lambda root, chezmoi, network: Rehearsal(root, chezmoi, options, network))


@pytest.fixture(scope="module")
def moved(rehearsal):
    """Stages 2 and 3: the base moves under a layer in the old form, then the layer moves."""
    run = rehearsal
    run.keep("start")
    run.go(base=run.base[1])
    run.under_the_old_layer = run.apply("2 the base moved")
    run.go(layer=run.layer[1])
    run.both_moved = run.apply("3 the layer moved")
    run.leave_bytecode()
    run.keep("moved")
    return run


def shown(before, after, address=None):
    names = differences(before, after)
    if address:
        return "{} paths differ".format(len(names)) if names else ""
    return "\n".join("{}: {} -> {}".format(n, before.get(n, "not there"), after.get(n, "not there")) for n in names)


# The one file that an apply merges, where the move may leave a rule behind, and the layer's own list of
# what its move changes.
SETTINGS = ".claude/settings.json"
LAYER_LIST = "tests/test-layout-compare.py"
# Run in a process of its own: the list imports the layer's helpers, whose names the base's have too.
READ_THE_LIST = r"""import json, runpy, sys
allowed = runpy.run_path(sys.argv[1]).get("ALLOWED", {})
print("\n" + json.dumps([name for name, (systems, _digests, _reason) in allowed.items() if sys.argv[2] in systems]))
"""


def allowed_by_the_layer(scratch, repository, commit, address=None, platform=sys.platform):
    """The paths of PLATFORM that the layer's ALLOWED names at COMMIT, read from an export of that commit:
    its checkout holds whichever commit the test before left there."""
    export = Path(tempfile.mkdtemp(prefix="layer-list-", dir=scratch.root))
    scratch.must("git", "-C", str(repository), "archive", "-o", str(export / "commit.tar"), commit, address=address)
    (export / "tree").mkdir()
    scratch.must("tar", "-x", "-f", str(export / "commit.tar"), "-C", str(export / "tree"), address=address)
    listed = export / "tree" / LAYER_LIST
    if not os.path.lexists(listed):
        return set()
    done = scratch.run(sys.executable, "-I", "-B", "-c", READ_THE_LIST, str(listed), platform)
    if done.returncode:    # without what it said, which holds paths of the layer
        raise AssertionError("the layer's list of meant changes does not load")
    return set(json.loads(done.stdout.splitlines()[-1]))


def managed(name, by="base"):
    """The name that look() gives to NAME as a path that a layer manages."""
    return "managed by the {}: {}".format(by, name)


def but_for_the_listed(before, after, listed, by, address=None):
    """shown(), without the paths that LISTED names. One of them may also be newly managed by the layer BY,
    whose list it is, and by no other. None may stop being managed."""
    new = {managed(name, by) for name in listed} - before.keys()
    return shown(*({name: what for name, what in each.items() if name not in listed and name not in new}
                   for each in (before, after)), address)


def unmeant(before, after, meant, address=None):
    """What the private layer's move changed and its list does not name. The settings get no exception."""
    return but_for_the_listed(before, after, set(meant) - {SETTINGS}, "layer", address)


def only_denies_more(start, end):
    """Is END the settings of START, both as text, but for rules more in permissions.deny?"""
    try:
        start, end = json.loads(start), json.loads(end)
        held = start.get("permissions", {}).get("deny", [])
        if "deny" in end.get("permissions", {}):
            if [rule for rule in end["permissions"]["deny"] if rule in held] != held:
                return False
            end["permissions"]["deny"] = held
    except ValueError:
        return False
    return json.dumps(start, sort_keys=True) == json.dumps(end, sort_keys=True)


def but_for_the_rules_that_stay(start, end, start_file, end_file):
    """The photo END, with START's settings where the two files differ only by rules that END denies more,
    and have the same rights."""
    before, after = start.get(SETTINGS), end.get(SETTINGS)
    if (before and after and before.split(" ")[0] == after.split(" ")[0]
            and not (start_file.is_symlink() or end_file.is_symlink())
            and only_denies_more(start_file.read_text(), end_file.read_text())):
        return end | {SETTINGS: before}
    return end


# What the moved base brings to a Mac only. chezmoi leaves a file that its source lost, so the way back does too.
STAYS_ON_A_MAC = (".homebrew", ".homebrew/Brewfile")


def but_for_what_stays(run, end, platform=sys.platform):
    """The photo END, without the paths that may stay after the way back: on macOS those two, where the start
    lacked them and they are as the moved base left them. A path still managed is a line of its own, and stays in."""
    moved = run.under_the_old_layer
    stays = {name for name in STAYS_ON_A_MAC if platform == "darwin" and name not in run.start
             and name in moved and end.get(name) == moved[name]}
    return {name: what for name, what in end.items() if name not in stays}


def assert_the_way_back_gives_the_start(run, end, platform=sys.platform):
    """END is the home folder after the way back. A real layer's rules may stay in the settings then: the
    way back applies the base while the layer's newer rules are deployed, and the script that writes the
    settings does not run again. The base's next apply takes them out, so after it nothing differs."""
    if run.address:
        end = but_for_the_rules_that_stay(run.start, end, run.kept / "start" / SETTINGS, run.home / SETTINGS)
    said = shown(run.start, but_for_what_stays(run, end, platform), run.address)
    assert not said, said
    end = run.apply("4 the base once more", layer=False)
    said = shown(run.start, but_for_what_stays(run, end, platform), run.address)
    assert not said, said


def assert_the_fault_is_seen(start, end, named, address):
    if named not in shown(start, end):    # raised, not asserted: pytest would print every path
        raise AssertionError("the fault was not seen: {}\n{}".format(named, shown(start, end, address)))


def test_the_move_of_the_base_changes_only_what_is_meant(moved):
    assert differences(moved.start, moved.under_the_old_layer), "the base's move changed nothing, so it was not applied"
    said = but_for_the_listed(moved.start, moved.under_the_old_layer, meant_changes(), "base", moved.address)
    assert not said, said


def test_the_move_of_a_layer_changes_nothing(moved):
    assert (moved.home / CHECKOUTS[1] / ".chezmoiroot").exists()
    meant = allowed_by_the_layer(moved.scratch, moved.origin, moved.layer[1], moved.address)
    said = unmeant(moved.under_the_old_layer, moved.both_moved, meant, moved.address)
    assert not said, said


def test_the_way_back_gives_the_start_again(moved, capsys):
    run = moved
    run.return_to("moved")
    run.go(run.base[2], run.layer[2])
    end = run.apply("4 the way back")
    assert not (run.source / ".chezmoiroot").exists() and (run.source / "home/__pycache__/x.pyc").exists()
    assert not (run.home / "home").exists(), "the apply made a folder ~/home"
    assert_the_way_back_gives_the_start(run, end)
    # Each script that runs once for each text has a record of its old name, so none of them runs again.
    assert run.ran["4 the way back, the base"] == run.ran["3 the layer moved, the base"]
    with capsys.disabled():
        for label, scripts in run.ran.items():
            print("\nscripts at {}: {}".format(label, len(scripts) if run.address else " ".join(scripts) or "none"), end="")
        print()


def test_the_way_back_from_between_the_base_and_the_layer(moved):
    run = moved
    run.return_to("start")
    run.go(run.base[1], run.layer[1])
    run.apply("5 the base alone", layer=False)
    run.leave_bytecode()
    run.go(run.base[2], run.layer[2])
    said = shown(run.start, but_for_what_stays(run, run.apply("5 back from there")), run.address)
    assert not said, said


# The file that the planted way back forgets: one that the base manages on both systems.
FORGOTTEN = ".editorconfig"


def assert_managed_at_the_start(start, name):
    """Without it the way back can't lose NAME, and the fault would go unseen for another reason."""
    if managed(name) not in start:    # raised, not asserted: pytest would print every path
        raise AssertionError("the planted fault needs a file that the base manages here, and {} is none".format(name))


@pytest.mark.parametrize("fault, named", [
    ({"line": ""}, "home: not there -> 755 folder"),
    ({"without": source_path("dot_" + FORGOTTEN[1:])}, managed(FORGOTTEN) + ": managed -> not there"),
], ids=["without the line home", "without one file"])
def test_a_fault_in_the_way_back_is_seen(moved, fault, named):
    run = moved
    if "without" in fault:
        assert_managed_at_the_start(run.start, FORGOTTEN)
    run.return_to("moved")
    run.go(base=run.take_back(run.base[0], **fault), layer=run.layer[2])
    assert_the_fault_is_seen(run.start, run.apply("a fault, " + named), named, run.address)


# --- the exceptions of the rehearsal, which need no apply -------------------------------------------------

def held(name, rights="644"):
    return {name: rights + " " + name}


def test_a_path_that_the_layers_list_does_not_name_is_refused():
    before = {".listed": "644 a", ".other": "644 a", SETTINGS: "644 a", "managed by the base: .listed": "managed"}
    assert not unmeant(before, before | {".listed": "644 b"}, {".listed"})
    for name in (".other", SETTINGS):
        assert unmeant(before, before | {name: "644 b"}, {".listed", SETTINGS}).startswith(name + ":")
    gone = {name: what for name, what in before.items() if not name.startswith("managed")}
    assert "managed by the base: .listed" in unmeant(before, gone, {".listed"})
    assert unmeant(before, before | held(".made-up/name"), {".listed"}, "/made-up/layer") == "1 paths differ"


def test_a_path_is_newly_managed_only_where_the_list_of_its_layer_names_it():
    before = {managed(".old", by): "managed" for by in ("base", "layer")}
    new = managed(".new", "layer")
    assert not unmeant(before, before | {".new": "644 a", new: "managed"}, {".new"})
    assert unmeant(before, before | {new: "managed"}, {".other"}).startswith(new + ":")
    assert unmeant(before, before | {managed(".new"): "managed"}, {".new"}).startswith(managed(".new") + ":")
    assert unmeant(before, {managed(".old"): "managed"}, {".old"}).startswith(managed(".old", "layer") + ":")
    assert unmeant(before, before | {managed(SETTINGS, "layer"): "managed"}, {SETTINGS})


# A made-up home before the move, and what the move brings to a Mac.
AT_THE_START = {".zshrc": "644 a", ".editorconfig": "644 b", managed(".zshrc"): "managed",
                managed(".editorconfig"): "managed"}
BROUGHT = {".homebrew": "755 folder", ".homebrew/Brewfile": "644 c"}
MOVED_ON_A_MAC = AT_THE_START | BROUGHT | {managed(name): "managed" for name in BROUGHT}


def test_the_moves_list_is_taken_for_the_system():
    listed = {platform: meant_changes(platform) for platform in ("linux", "darwin")}
    assert listed["darwin"] - listed["linux"] == set(BROUGHT)
    assert ".config/ghostty/config" in listed["linux"] & listed["darwin"]
    assert not but_for_the_listed(AT_THE_START, MOVED_ON_A_MAC, listed["darwin"], "base")
    said = but_for_the_listed(AT_THE_START, MOVED_ON_A_MAC, listed["linux"], "base")
    assert [line.rsplit(": ", 1)[0] for line in said.splitlines()] == sorted([*BROUGHT, *map(managed, BROUGHT)])


@pytest.mark.parametrize("again", [False, True], ids=["the first look", "the base once more"])
@pytest.mark.parametrize("platform, stays, passes", [
    ("darwin", BROUGHT, True),
    ("darwin", {}, True),
    ("linux", {}, True),
    ("linux", BROUGHT, False),
    ("darwin", BROUGHT | {".homebrew/other": "644 c"}, False),
    ("darwin", BROUGHT | {".homebrew/Brewfile": "644 d"}, False),
    ("darwin", BROUGHT | {".homebrew/Brewfile": "600 c"}, False),
    ("darwin", BROUGHT | {".homebrew": "700 folder"}, False),
    ("darwin", BROUGHT | {managed(".homebrew/Brewfile"): "managed"}, False),
], ids=["a Mac", "a Mac with none", "Linux", "Linux with both", "another path", "another content", "other rights",
        "other rights of the folder", "still managed"])
def test_only_the_two_paths_of_a_mac_stay_after_the_way_back(platform, stays, passes, again):
    good = AT_THE_START | (BROUGHT if platform == "darwin" else {})
    end = AT_THE_START | stays
    run = argparse.Namespace(start=AT_THE_START, under_the_old_layer=MOVED_ON_A_MAC, address=None,
                             apply=lambda stage, layer: end if again else good)
    with contextlib.nullcontext() if passes else pytest.raises(AssertionError, match="homebrew"):
        assert_the_way_back_gives_the_start(run, good if again else end, platform)


def test_a_path_that_was_there_at_the_start_is_no_path_that_stays():
    start = AT_THE_START | BROUGHT | {".homebrew/Brewfile": "644 a person's"}
    run = argparse.Namespace(start=start, under_the_old_layer=MOVED_ON_A_MAC)
    assert shown(start, but_for_what_stays(run, MOVED_ON_A_MAC, "darwin")).startswith(".homebrew/Brewfile: ")


def test_a_planted_fault_with_a_file_that_is_not_managed_names_it():
    mac, linux = AT_THE_START, AT_THE_START | {managed(".xinitrc"): "managed"}
    for start in (mac, linux):
        assert_managed_at_the_start(start, FORGOTTEN)
    assert_managed_at_the_start(linux, ".xinitrc")
    with pytest.raises(AssertionError, match=r"and \.xinitrc is none"):
        assert_managed_at_the_start(mac, ".xinitrc")


def a_layer(scratch, files):
    """A repository that holds FILES, {path: text}, and its commit."""
    repo = Path(tempfile.mkdtemp(dir=scratch.root))
    scratch.must("git", "init", "-q", "-b", "main", str(repo))
    for name, text in ({"README.md": "made up\n"} | files).items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    scratch.must("git", "-C", str(repo), "add", "-A")
    scratch.must("git", "-C", str(repo), *COMMITTER, "commit", "-q", "-m", "chore: made up")
    return repo, scratch.must("git", "-C", str(repo), "rev-parse", "HEAD").strip()


# The layer's list imports the layer's own helper, which has the name of one of the base's.
A_LIST = """import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from source_dir import MADE_UP
print("a list may say something")
ALLOWED = {
    MADE_UP: (("linux", "darwin"), ("0",), "made up"),
    ".made-up.sh": (("linux",), ("0",), "made up"),
    ".made-up-mac": (("darwin",), ("0",), "made up"),
}
"""


def test_the_layers_list_is_read_at_its_commit_for_one_system(scratch):
    repo, commit = a_layer(scratch, {LAYER_LIST: A_LIST, "tests/lib/source_dir.py": 'MADE_UP = ".made-up"\n'})
    (repo / LAYER_LIST).write_text('ALLOWED = {".later": (("linux",), (), "")}\n')    # the checkout is not read
    assert allowed_by_the_layer(scratch, repo, commit, platform="linux") == {".made-up", ".made-up.sh"}
    assert allowed_by_the_layer(scratch, repo, commit, platform="darwin") == {".made-up", ".made-up-mac"}


@pytest.mark.parametrize("files", [{}, {LAYER_LIST: "OTHER = 1\n"}], ids=["no file", "no list"])
def test_a_layer_without_a_list_gets_no_exception(scratch, files):
    assert allowed_by_the_layer(scratch, *a_layer(scratch, files)) == set()


@pytest.mark.parametrize("text", ["import made_up_module_that_is_not_there\n", "ALLOWED = {'.a': 1}\n", "(\n"],
                         ids=["a missing import", "another form", "no Python"])
def test_a_list_that_does_not_load_fails_and_names_no_path(scratch, text):
    repo, commit = a_layer(scratch, {LAYER_LIST: text})
    with pytest.raises(AssertionError) as failure:
        allowed_by_the_layer(scratch, repo, commit)
    assert "/" not in str(failure.value) and "does not load" in str(failure.value)


START = {"permissions": {"deny": ["one", "two"], "allow": ["a"]}, "other": True}


def a_way_back(tmp_path, after, again=None, address="/made-up/layer", rights="600"):
    """A rehearsal whose way back left the settings AFTER, and the base's next apply AGAIN."""
    def settings(folder, value):
        (folder / SETTINGS).parent.mkdir(parents=True, exist_ok=True)
        (folder / SETTINGS).write_text(json.dumps(value, indent=1))
        return {SETTINGS: "600 " + fingerprint(folder / SETTINGS)}

    run = argparse.Namespace(kept=tmp_path / "kept", home=tmp_path / "home", address=address, applied=[])
    run.start = run.under_the_old_layer = settings(run.kept / "start", START)
    end = settings(run.home, after)
    end[SETTINGS] = rights + end[SETTINGS][3:]

    def apply(stage, layer=True):
        run.applied.append(layer)
        return settings(run.home, START if again is None else again)

    run.apply = apply
    return run, end


def with_deny(*rules, **more):
    return {"permissions": {"deny": list(rules), "allow": ["a"]}, "other": True} | more


def test_a_rule_that_stays_is_allowed_until_the_base_is_applied_again(tmp_path):
    run, end = a_way_back(tmp_path, with_deny("one", "new", "two"))
    assert_the_way_back_gives_the_start(run, end)
    assert run.applied == [False]    # the base alone


@pytest.mark.parametrize("after", [
    with_deny("one", "two", other=False), with_deny("one", "two", other=1), with_deny("one", "two", added="x"),
    {"permissions": {"deny": ["one", "two"], "allow": ["a", "b"]}, "other": True},
    with_deny("one", "new"), with_deny("two", "one"), with_deny("one", "two", "one"),
], ids=["another value", "another type", "another key", "another list", "a rule lost", "a rule moved", "a rule twice"])
def test_another_change_of_the_settings_after_the_way_back_is_refused(tmp_path, after):
    run, end = a_way_back(tmp_path, after)
    with pytest.raises(AssertionError, match="1 paths differ"):
        assert_the_way_back_gives_the_start(run, end)


@pytest.mark.parametrize("kind", [{"address": None}, {"rights": "644"}], ids=["the made-up layer", "other rights"])
def test_the_rule_that_stays_is_refused(tmp_path, kind):
    run, end = a_way_back(tmp_path, with_deny("one", "two", "new"), **kind)
    with pytest.raises(AssertionError, match="differ|settings"):
        assert_the_way_back_gives_the_start(run, end)


def test_a_rule_still_there_after_the_base_is_applied_again_is_refused(tmp_path):
    more = with_deny("one", "two", "new")
    run, end = a_way_back(tmp_path, more, again=more)
    with pytest.raises(AssertionError, match="1 paths differ"):
        assert_the_way_back_gives_the_start(run, end)
    assert run.applied == [False]


def test_a_fault_that_is_not_seen_names_no_path_of_a_real_layer():
    start = held(".made-up/name")
    end = {".made-up/name": "644 other"}
    with pytest.raises(AssertionError) as failure:
        assert_the_fault_is_seen(start, end, "home: not there", "/made-up/layer")
    assert "home: not there" in str(failure.value) and ".made-up" not in str(failure.value)
    assert_the_fault_is_seen(start, end, ".made-up/name: ", "/made-up/layer")


def test_the_commits_of_a_layer_need_its_address(capsys, tmp_path):
    with pytest.raises(SystemExit):
        parse_options(["--commits", "a", "b", "c"])
    assert "--commits needs --overlay" in capsys.readouterr().err
    assert parse_options(["--overlay", str(tmp_path), "--commits", "a", "b", "c"])[0].commits == ["a", "b", "c"]


# --- a machine that catches up, and its way back with setup/go-back ----------------------------------------

# The version that such a machine has. The changelog's section TITLE brings it up to date, and holds the
# block that saves what the way back needs.
OLD_VERSION = "f32292f4"
TITLE = "### Catching up from 2026-12-14 in one pass"
# What a layer adds to its config so that its applies write a record: the call that the base's hooks make.
RECORDS = """
{{- range $when, $event := dict "pre" "start" "post" "deployed" }}
[hooks.apply.{{ $when }}]
    command = "python3"
    args = [{{ joinPath $.chezmoi.homeDir ".local/bin/apply-status" | quote }}, "append", "--hook", "--source",
            {{ $.chezmoi.sourceDir | quote }}, "overlay", {{ $event | quote }}]
{{- end }}
"""
KINDS = ("a layer with a record", "a layer without one", "no layer")
KEPT = "dotfiles-before"
# How many paths OLD_VERSION manages on each system, without a layer and with the one of its own skeleton: what
# chezmoi lists for that commit when it is given the system's name. A Mac has no desktop files and no timers.
OLD_MANAGES = {"linux": (308, 326), "darwin": (272, 290)}
# The newer version changes 139 of them on Linux, and 133 on a Mac.
CHANGES_MORE_THAN = 100
# Where the Python of a Mac's own system writes its byte code, for each module that a program imports.
APPLES_BYTE_CODE = "Library/Caches/com.apple.python/"


def save_block(text):
    """The block of the changelog TEXT that a person pastes to save, as it is written."""
    section = re.split(r"(?m)^###? ", text.split(TITLE + "\n", 1)[1], maxsplit=1)[0]
    found = [block for block in re.findall(r"(?ms)^ {3}```sh\n(.*?)^ {3}```", section) if "files.tar" in block]
    assert len(found) == 1, "the section has {} save blocks".format(len(found))
    return re.sub("(?m)^ {3}", "", found[0])


class CatchingUp(Rehearsal):
    """A scratch home with OLD_VERSION, brought to the checkout's tree by the steps of the section, and
    taken back by the program that the save kept."""

    def __init__(self, root, chezmoi, options, network, kind):
        self.chezmoi, self.options, self.layered, self.address = chezmoi, options, kind != "no layer", None
        self.kind, self.steps, self.ran = kind, {}, {}
        self.scratch = scratch = Scratch(root)
        scratch.network = network
        self.home, self.source, self.origin = scratch.home, scratch.home / ".local/share/chezmoi", root / "layer"
        self.archives = {} if options.download else planted_archives() | self.old_archives()
        self.make_base()
        if self.layered:
            self.make_the_layer()
        plant(self.archives, self.home / ".cache" / "chezmoi")
        # The answers of a machine in use: the old template fails on Linux where the config holds no dpi yet.
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True)
        config.write_text('[data]\n    domain = "personal"\n    dpi = "120"\n    overlayRepo = {}\n'.format(
            json.dumps(str(self.origin) if self.layered else "")))
        self.done("init", "init", "--no-tty")
        self.done("the old version", "apply", "--no-tty")
        if self.layered:    # its script applies the layer meanwhile, which can't write the settings then
            self.done("the old version once more", "apply", "--no-tty")
        self.start = self.look()

        # Part 1 reads the pulled source, so the checkout is there before the save.
        self.git(self.source, "merge", "-q", "--ff-only", self.new)
        block = save_block((self.source / "CHANGELOG.md").read_text())
        self.saved = scratch.must("sh", "-c", block).splitlines()[-1:]
        self.apply_the_new()
        self.newer = self.look()
        # One kind takes the system's own Python: a Mac's is old, and Homebrew's comes first on PATH.
        ledger = self.home / ".local/state/dotfiles/apply.log"
        before = len(ledger.read_text().splitlines())
        self.python = "/usr/bin/python3" if kind == "a layer without one" else "python3"
        self.back = scratch.run(self.python, str(self.home / KEPT / "go-back"))
        self.rows = [line.split("\t")[2:7] for line in ledger.read_text().splitlines()[before:]]
        # A way back that stopped halfway can leave a source that chezmoi doesn't read: one more fault to say.
        try:
            self.end, self.unseen = self.look(), ""
        except AssertionError as e:
            self.end, self.unseen = {}, str(e)

    def done(self, label, *args):
        self.step(label, *args)
        assert not self.failures(label), self.failures(label)

    def old_archives(self):
        """An archive for each address that the old version's list names: it follows two branches."""
        out = {}
        for repo, _commit in pinned_archives():
            name = repo.split("/")[1]
            for branch in ("master", "main"):
                out["https://github.com/{}/archive/{}.tar.gz".format(repo, branch)] = archive(
                    {"{}-{}/{}".format(name, branch, ARCHIVE_FILES[name]): "# planted, the old one\n"})
        return out

    def make_base(self):
        source, scratch = self.source, self.scratch
        source.mkdir(parents=True)
        self.git(source, "init", "-q", "-b", "main")
        packed = str(scratch.root / "old.tar")
        scratch.must("git", "-C", str(ROOT), "archive", "-o", packed, OLD_VERSION)
        scratch.must("tar", "-x", "-f", packed, "-C", str(source))
        self.old = self.commit(source, "the old version")
        copy_working_tree(scratch, ROOT, source)
        pins = source / source_path(".chezmoidata.yaml")
        pins.write_text(own_pins(pins.read_text(), {url: data for url, data in self.archives.items()
                                                    if url not in self.old_archives()}))
        if not self.options.download:
            stand_in_for_the_pins_check(source, scratch.standins)
        self.new = self.commit(source, "the newer version")
        self.git(source, "reset", "-q", "--hard", self.old)

    def make_the_layer(self):
        """The layer in its old form, from the old version's own skeleton, and what part 2 changes in it."""
        origin = make_layer(self.scratch, self.source, old_form=True)
        config = origin / ".chezmoi.toml.tmpl"
        if self.kind == "a layer with a record":
            config.write_text(config.read_text() + RECORDS)
            self.commit(origin, "chore: write a record at each apply")
        self.layer_old = self.git(origin, "rev-parse", "HEAD")
        edit(origin / "dot_dotlocal/claude/executable_settings-declared", OWN_DENY, OWN_DENY + '", "' + ADDED)
        (origin / "dot_dotlocal/added-by-part-2").write_text("made up\n")
        self.layer_new = self.commit(origin, "chore: what part 2 calls for")
        self.git(origin, "reset", "-q", "--hard", self.layer_old)

    def apply_the_new(self):
        """Part 3 of the section: steps 3, 7 and 8."""
        self.done("the new config", "init", "--no-tty")
        if self.layered:
            checkout = self.home / CHECKOUTS[1]
            self.git(checkout, "fetch", "-q", str(self.origin), self.layer_new)
            self.git(checkout, "merge", "-q", "--ff-only", self.layer_new)
            self.done("the layer's new config", *self.layer_flags(), "init", "--no-tty")
        self.done("the newer version", "apply", "--no-tty")
        if self.layered:
            self.done("the newer layer", *self.layer_flags(), "apply", "--no-tty")
            self.done("the settings once more", "apply", "--no-tty", str(self.home / SETTINGS))

    def layers(self):
        return super().layers() if self.layered else super().layers()[:1]


def managed_names(look):
    """The paths that a layer manages in LOOK, which look() gave."""
    return {name.split(": ", 1)[1] for name in look if name.startswith("managed by the ")}


def not_as_it_was(start, end):
    """What differs of all that was managed at the START, and each path that is managed at one of the two
    only, as lines to read. No path has an exception. If one needs it, name it here with its reason."""
    names = managed_names(start)
    return shown(*({name: what for name, what in look.items() if name in names or name.startswith("managed by the ")}
                   for look in (start, end)))


def left_behind(start, end):
    """The files that no layer manages and that differ, but for the folder of the save. Said, not judged. The byte
    code of a Mac's own Python is one entry: it is a file for each module."""
    names = [name for name in differences(start, end) if name not in managed_names(start) | managed_names(end)
             and not name.startswith(("managed by the ", KEPT)) and "folder" not in end.get(name, "")]
    others = [name for name in names if not name.startswith(APPLES_BYTE_CODE)]
    code = len(names) - len(others)
    return others + (["{} ({} files of byte code)".format(APPLES_BYTE_CODE, code)] if code else [])


def assert_gone_back(done):
    """The program's last line is the one that counts: "Gone back, but" means that a script still fails."""
    lines = done.stdout.splitlines()
    if done.returncode or not lines or not lines[-1].startswith("Gone back. "):
        raise AssertionError("go-back exited {}, and ended with:\n{}\n{}".format(
            done.returncode, "\n".join(lines[-15:]), done.stderr[-2000:]))


def assert_both_switches_were_seen(said, rows, head):
    """A person sets both switches in front of go-back, so that the old version's suites don't run. SAID is
    what the program showed, ROWS the ledger's lines of the time, and HEAD the old commit. The hook after an
    apply writes `deployed` before it reads its switch, so that one is proven by its words."""
    rows = [row for row in rows if row[0] == "base" and row[1] not in ("targeted", "by-hand", "dry-run")]
    applies = len(rows) // 3
    seen = [(event, detail if event == "skipped" else "") for _base, event, _head, _source, detail in rows]
    wrong = []
    if not applies or seen != [("start", ""), ("skipped", "DOTFILES_SKIP_PRE_APPLY=1"), ("deployed", "")] * applies:
        wrong.append("the ledger's lines are {}".format(rows))
    if [row for row in rows if not head.startswith(row[2])]:
        wrong.append("a line is not of the old commit")
    for when, name in (("pre", "DOTFILES_SKIP_PRE_APPLY"), ("post", "DOTFILES_SKIP_POST_APPLY")):
        if said.count("dotfiles {}-apply: SKIPPED by {}=1".format(when, name)) < max(applies, 1):
            wrong.append("the {}-apply hook did not say that it saw {}".format(when, name))
    if "through Nx (" in said or "slow suites pre-apply left" in said:
        wrong.append("a hook started the suites")
    if wrong:
        raise AssertionError("; ".join(wrong))


def traces_of_suites(home):
    """What a run of the suites would leave: its logs, its result, and the packages it installs."""
    state, source = home / ".local/state/dotfiles", home / ".local/share/chezmoi"
    return sorted(path.name for path in [*state.glob("p*-apply*"), *source.glob("node_modules"), *source.glob(".nx")])


@pytest.fixture(scope="module", params=KINDS)
def caught_up(request, options):
    if options.overlay:
        pytest.skip("--overlay names a real layer, and the way back is rehearsed with the made-up one")
    yield from applied(options, layered=request.param != "no layer",
                       make=lambda root, chezmoi, network: CatchingUp(root, chezmoi, options, network, request.param))


def changed_by_the_newer(run):
    return [name for name in managed_names(run.start) if run.start.get(name) != run.newer.get(name)]


# Each check takes the run and the system. It gives back what is wrong, or raises it.

def the_save(run, _platform):
    return "" if run.saved == ["saved"] else "its last line is {}".format(run.saved)


def the_record_of_the_layer(run, _platform):
    record = (run.home / KEPT / "apply-status.txt").read_text()
    if ("no apply recorded" in record.partition("\noverlay ")[2]) == (run.kind != "a layer with a record"):
        return ""
    return "not that of {}:\n{}".format(run.kind, record)


def the_old_version(run, platform):
    """What chezmoi lists comes from the source, so the list alone doesn't say that the files were written."""
    names, least = managed_names(run.start), OLD_MANAGES[platform][run.layered]
    wrong = [] if len(names) >= least else ["it manages {} paths here, and should manage {}".format(len(names), least)]
    lacking = sorted(name for name in names if name not in run.start)
    if lacking:
        wrong.append("{} paths that it manages were not there after its apply: {}".format(len(lacking), " ".join(lacking)))
    return "; ".join(wrong)


def the_newer_version(run, _platform):
    changed = len(changed_by_the_newer(run))
    if changed > CHANGES_MORE_THAN:
        return ""
    return "it changed {} managed paths, and should change more than {}".format(changed, CHANGES_MORE_THAN)


def the_newer_layer(run, _platform):
    fragment = ".dotlocal/claude/settings-declared"
    same = run.layered and run.start.get(fragment) == run.newer.get(fragment)
    return "it was not applied: {} did not change".format(fragment) if same else ""


def the_end_of_go_back(run, _platform):
    assert_gone_back(run.back)


def the_two_switches(run, _platform):
    assert_both_switches_were_seen(run.back.stdout, run.rows, run.old)


def the_traces_of_suites(run, _platform):
    return " ".join(traces_of_suites(run.home))


def the_calls(run, _platform):
    assert_only_known_calls(run.scratch.standins)


def the_managed_paths(run, _platform):
    return run.unseen or not_as_it_was(run.start, run.end)


CHECKS = (the_save, the_record_of_the_layer, the_old_version, the_newer_version, the_newer_layer, the_end_of_go_back,
          the_two_switches, the_traces_of_suites, the_calls, the_managed_paths)


def faults_of(run, platform=sys.platform):
    """What each check finds wrong. One that fails, or that can't read what it needs, keeps no other from running."""
    found = []
    for check in CHECKS:
        try:
            said = check(run, platform)
        except AssertionError as e:
            said = str(e)
        except Exception as e:
            said = "it could not be checked ({}: {})".format(type(e).__name__, e)
        if said:
            found.append("{}: {}".format(check.__name__.replace("_", " "), said))
    return found


def counts_of(run):
    names = managed_names(run.start)
    return ("{}, by {}: {} managed paths, {} of them files or links; the newer version had changed {}; other files that "
            "differ: {}".format(run.kind, run.python, len(names), len([n for n in names if "folder" not in run.start.get(n, "folder")]),
                                len(changed_by_the_newer(run)),
                                "not seen" if run.unseen else " ".join(left_behind(run.start, run.end)) or "none"))


def test_go_back_gives_the_old_version_again(caught_up, capsys):
    """One run shows every fault, since on a Mac each run is a person's."""
    found = faults_of(caught_up)
    with capsys.disabled():
        print("\n{} {}".format("NOT gone back with" if found else "gone back with", counts_of(caught_up)), end="")
    if found:
        pytest.fail("{} of {} checks failed\n{}".format(len(found), len(CHECKS), "\n".join(found)), pytrace=False)


def test_a_fault_after_the_real_way_back_is_seen(caught_up):
    run, file = caught_up, caught_up.home / FORGOTTEN
    text = file.read_bytes()
    try:
        file.write_bytes(text + b"\n")
        assert not_as_it_was(run.start, run.look()).startswith(FORGOTTEN + ": ")
    finally:
        file.write_bytes(text)
    short = argparse.Namespace(**vars(run.back) | {"stdout": run.back.stdout.rsplit("Gone back.", 1)[0]})
    with pytest.raises(AssertionError, match="go-back exited 0, and ended with"):
        assert_gone_back(short)


# --- its rules, which need no apply ----------------------------------------------------------------------

BACK = AT_THE_START | {".own": "644 a"}


@pytest.mark.parametrize("change, named", [
    ({}, None),
    ({".own": "644 b", KEPT: "700 folder", KEPT + "/list": "644 c", ".new": "755 folder"}, None),
    ({".zshrc": "644 b"}, ".zshrc: "),
    ({".zshrc": "600 a"}, ".zshrc: "),
    ({".zshrc": None}, ".zshrc: "),
    ({managed(".zshrc"): None}, managed(".zshrc") + ": "),
    ({managed(".new"): "managed"}, managed(".new") + ": "),
    ({managed(".zshrc"): None, managed(".zshrc", "layer"): "managed"}, managed(".zshrc") + ": "),
], ids=["nothing", "what no layer manages", "a content", "a right", "a file gone", "no longer managed",
        "still managed", "managed by the other layer"])
def test_a_managed_path_that_differs_after_the_way_back_is_named(change, named):
    end = {name: what for name, what in (BACK | change).items() if what is not None}
    said = not_as_it_was(BACK, end)
    assert said.startswith(named) if named else not said, said


def test_a_file_that_the_way_back_leaves_is_said():
    end = BACK | {".own": "644 b", ".new": "755 folder", ".left": "644 c", KEPT + "/list": "644 c", ".zshrc": "644 b"}
    assert left_behind(BACK, end) == [".left", ".own"]


def test_the_byte_code_of_a_macs_own_python_is_one_entry():
    code = {APPLES_BYTE_CODE + "made/up/{}.pyc".format(name): "644 c" for name in "abc"}
    assert left_behind(BACK, BACK | code | {".left": "644 c"}) == [".left", APPLES_BYTE_CODE + " (3 files of byte code)"]


@pytest.mark.parametrize("code, said, passes", [
    (0, "Apply\nGone back. Now do the steps\n", True),
    (0, "Apply\n", False),
    (0, "", False),
    (0, "Gone back. Now do the steps\nmore\n", False),
    (3, "Gone back, but a script still fails: x\n", False),
    (0, "Gone back, but a script still fails: x\n", False),
    (1, "Gone back. Now do the steps\n", False),
], ids=["gone back", "no last line", "nothing", "a line after it", "a script fails", "a script fails with 0", "another end"])
def test_only_the_last_line_says_that_it_has_gone_back(code, said, passes):
    with contextlib.nullcontext() if passes else pytest.raises(AssertionError, match="go-back exited"):
        assert_gone_back(argparse.Namespace(returncode=code, stdout=said, stderr=""))


SWITCHED = ["dotfiles {}-apply: SKIPPED by DOTFILES_SKIP_{}_APPLY=1; more".format(w, w.upper()) for w in ("pre", "post")]
ROWS = [["base", "start", "abc1234", "/s", ""], ["base", "skipped", "abc1234", "/s", "DOTFILES_SKIP_PRE_APPLY=1"],
        ["base", "deployed", "abc1234", "/s", ""]]


@pytest.mark.parametrize("said, rows, named", [
    (SWITCHED, ROWS + [["overlay", "start", "f", "/l", ""], ["base", "targeted", "abc1234", "/s", "start"]], None),
    (SWITCHED * 2, ROWS * 2, None),
    (SWITCHED[1:], ROWS, "the pre-apply hook"),
    (SWITCHED[:1], ROWS, "the post-apply hook"),
    (SWITCHED, ROWS * 2, "the pre-apply hook"),
    (SWITCHED, [], "the ledger's lines"),
    (SWITCHED, [ROWS[0], ROWS[1][:4] + ["suites tools not installed: uv"], ROWS[2]], "the ledger's lines"),
    (SWITCHED, [*ROWS, ["base", "post-start", "abc1234", "/s", ""]], "the ledger's lines"),
    (SWITCHED, [row[:2] + ["fff1234"] + row[3:] for row in ROWS], "not of the old commit"),
    ([*SWITCHED, "running the fast tier and the critical slow suites through Nx (Node v1"], ROWS, "started the suites"),
], ids=["both seen", "two applies", "no word before", "no word after", "one apply of two", "no apply", "skipped for another reason",
        "suites after it", "another version's hooks", "suites before it"])
def test_each_hook_has_to_see_its_switch(said, rows, named):
    with pytest.raises(AssertionError, match=named) if named else contextlib.nullcontext():
        assert_both_switches_were_seen("\n".join(said), rows, "abc1234" + "0" * 33)


def test_a_run_of_the_suites_leaves_traces(tmp_path):
    state, source = tmp_path / ".local/state/dotfiles", tmp_path / ".local/share/chezmoi"
    for folder in (state, source):
        folder.mkdir(parents=True)
    (state / "apply.log").write_text("x")
    assert traces_of_suites(tmp_path) == []
    (state / "pre-apply-1.log").write_text("x")
    (state / "post-apply.last").write_text("x")
    (source / "node_modules").mkdir()
    assert traces_of_suites(tmp_path) == ["node_modules", "post-apply.last", "pre-apply-1.log"]


FRAGMENT = ".dotlocal/claude/settings-declared"


def a_good_run(tmp_path, platform, kind):
    """A made-up run without a fault, with as many paths as the old version manages on PLATFORM."""
    layered = kind != "no layer"
    names = [FORGOTTEN, FRAGMENT, *("made-up/{}".format(n) for n in range(OLD_MANAGES[platform][layered] - 2))]
    start = {name: "644 old" for name in names} | {managed(name): "managed" for name in names}
    kept, state = tmp_path / KEPT, tmp_path / ".local/state/dotfiles"
    kept.mkdir()
    state.mkdir(parents=True)
    (kept / "apply-status.txt").write_text("base  apply\noverlay  {}\n".format(
        "apply" if kind == "a layer with a record" else "no apply recorded"))
    return argparse.Namespace(
        kind=kind, layered=layered, python="python3", home=tmp_path, saved=["saved"], old="abc1234" + "0" * 33, unseen="",
        start=start, newer=start | {name: "644 new" for name in names[:CHANGES_MORE_THAN + 1]}, end=dict(start), rows=ROWS,
        back=argparse.Namespace(returncode=0, stdout="\n".join([*SWITCHED, "Gone back. Now do the steps"]), stderr=""),
        scratch=argparse.Namespace(standins=argparse.Namespace(unknown=lambda: [])))


def drop(look, *names):
    for name in names:
        del look[name]


# A fault for each check, and what it says. Each is planted in a run that is good but for it.
PLANTED = {
    the_save: (lambda run: run.saved.clear(), "its last line is []"),
    the_record_of_the_layer: (lambda run: (run.home / KEPT / "apply-status.txt").write_text(
        "base  apply\noverlay  " + ("no apply recorded" if run.kind == "a layer with a record" else "apply")), "not that of "),
    the_old_version: (lambda run: drop(run.start, "made-up/200"), "1 paths that it manages were not there after its apply: made-up/200"),
    the_newer_version: (lambda run: run.newer.update({"made-up/0": "644 old"}), "and should change more than 100"),
    the_newer_layer: (lambda run: run.newer.update({FRAGMENT: "644 old", "made-up/200": "644 new"}), "it was not applied"),
    the_end_of_go_back: (lambda run: setattr(run.back, "returncode", 3), "go-back exited 3"),
    the_two_switches: (lambda run: setattr(run, "rows", []), "the ledger's lines are []"),
    the_traces_of_suites: (lambda run: (run.home / ".local/state/dotfiles/pre-apply-1.log").write_text("x"), "pre-apply-1.log"),
    the_calls: (lambda run: setattr(run.scratch.standins, "unknown", lambda: ["brew made-up"]), "brew made-up"),
    the_managed_paths: (lambda run: run.end.update({FORGOTTEN: "644 other"}), FORGOTTEN + ": 644 old -> 644 other"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("platform", OLD_MANAGES)
def test_a_good_way_back_has_no_fault(tmp_path, platform, kind):
    run = a_good_run(tmp_path, platform, kind)
    assert faults_of(run, platform) == []
    assert "{} managed paths".format(OLD_MANAGES[platform][run.layered]) in counts_of(run)


def test_each_check_has_a_planted_fault():
    assert tuple(PLANTED) == CHECKS


@pytest.mark.parametrize("platform", OLD_MANAGES)
@pytest.mark.parametrize("check", CHECKS, ids=lambda check: check.__name__)
def test_each_planted_fault_is_said_by_its_check_alone(tmp_path, platform, check):
    run = a_good_run(tmp_path, platform, "a layer with a record")
    plant_it, says = PLANTED[check]
    plant_it(run)
    found = faults_of(run, platform)
    said = check.__name__.replace("_", " ") + ": "
    # A path that was not there at the start is one that differs at the end too.
    also = [the_managed_paths] if check is the_old_version else []
    assert found[0].startswith(said) and says in found[0], found
    assert [line.split(": ", 1)[0] for line in found[1:]] == [c.__name__.replace("_", " ") for c in also]


@pytest.mark.parametrize("platform", OLD_MANAGES)
@pytest.mark.parametrize("kind", KINDS)
def test_one_managed_path_too_few_is_a_fault(tmp_path, platform, kind):
    run = a_good_run(tmp_path, platform, kind)
    for look in (run.start, run.newer, run.end):
        drop(look, "made-up/200", managed("made-up/200"))
    least = OLD_MANAGES[platform][run.layered]
    assert faults_of(run, platform) == ["the old version: it manages {} paths here, and should manage {}".format(least - 1, least)]


def test_every_fault_is_said_at_once_with_the_counts(tmp_path, capsys):
    """Its line of counts is captured: "NOT gone back" has no place in the output of a run that passes."""
    run = a_good_run(tmp_path, sys.platform, "a layer with a record")
    for plant_it, _says in PLANTED.values():
        plant_it(run)
    drop(run.newer, "made-up/200")
    with pytest.raises(pytest.fail.Exception) as failed:
        test_go_back_gives_the_old_version_again(run, argparse.Namespace(disabled=contextlib.nullcontext))
    assert capsys.readouterr().out.startswith("\nNOT gone back with a layer with a record, by python3: ")
    lines = str(failed.value).splitlines()
    assert lines[0] == "{0} of {0} checks failed".format(len(CHECKS))
    for check, (_plant, says) in PLANTED.items():
        assert any(line.startswith(check.__name__.replace("_", " ") + ": ") for line in lines), check
        assert says in str(failed.value), says


def test_a_check_that_cannot_read_stops_no_other(tmp_path):
    run = a_good_run(tmp_path, "darwin", "a layer with a record")
    (run.home / KEPT / "apply-status.txt").unlink()
    run.unseen, run.end = "managed by the base exited 1", {}
    found = faults_of(run, "darwin")
    assert [line.split(": ", 1)[0] for line in found] == ["the record of the layer", "the managed paths"]
    assert "it could not be checked (FileNotFoundError: " in found[0] and "exited 1" in found[1]
    assert counts_of(run).endswith("other files that differ: not seen")


def test_the_save_block_is_the_one_of_the_section():
    block = "   ```sh\n   {} files.tar\n   ```\n"
    text = "### Other\n{}{}\n\n#### Part 2\n{}\n### Next\n{}".format(block.format("a"), TITLE, block.format("b"), block.format("c"))
    assert save_block(text) == "b files.tar\n"
    for wrong in (text.replace("b files.tar", "b"), text.replace("#### Part 2\n", block.format("d"))):
        with pytest.raises(AssertionError, match="save blocks"):
            save_block(wrong)


class Given:
    """Hands the options of this command line to the tests, which pytest imports a second time."""

    def __init__(self, options):
        self.options = options

    def pytest_configure(self, config):
        config.scratch_options = self.options


def main(argv):
    options, rest = parse_options(argv)
    reason = left_out(options)
    if reason:
        print(("SKIP: " if declared_left_out() else "FAIL: ") + reason, flush=True)
    if made_up_left_out(options):
        print("SKIP: " + made_up_left_out(options), flush=True)
    return pytest.main([__file__, "-q", "--tb=short", "-p", "no:cacheprovider", *rest], plugins=[Given(options)])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
