#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""`fleet-repo update` runs no program that a checkout's own git config or hooks name.

The request queue's runner starts `update` outside a sandbox, in a checkout whose config and hooks a
sandboxed session may be able to write. Each planted case plants one way to name a program, and first
runs the git command that `update` used before, asserting that the marker program RAN: a case whose
control stays silent proves nothing. Then it runs `update` and asserts that the marker did not run. The
marker only writes a file inside the fixture. A case with a hook or a filter is held before git runs,
so it also runs `update` with the hold taken out, which shows that the private git folder alone runs
nothing. OLD_BIN names a folder with another copy of the tools, under their source names, to see the
cases fail there."""
import fcntl
import hashlib
import http.server
import importlib.machinery
import importlib.util
import itertools
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.environ.get("OLD_BIN") or os.path.join(HERE, "..", source_path("private_dot_local"), "bin")
TOOL = os.path.join(BIN, "executable_fleet-repo")
# Runs the tool with a part of it replaced: `nohold` takes out the hold for a hook or a filter,
# `noruntime` points the runtime folder's constant elsewhere, as on a system with none.
WRAPPER = """import importlib.machinery, importlib.util, os, sys
sys.dont_write_bytecode = True
import subprocess
tool, how = sys.argv[1], sys.argv[2].split(",")
sys.argv = [tool] + sys.argv[3:]
loader = importlib.machinery.SourceFileLoader("fleet_repo", tool)
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_repo", loader))
loader.exec_module(mod)
def where(fd):
    # The path of the folder open at FD.
    if sys.platform == "darwin":
        import fcntl
        return os.fsdecode(fcntl.fcntl(fd, 50, bytes(1024)).split(b"\\0")[0])       # F_GETPATH
    return os.readlink("/proc/self/fd/%d" % fd)
def swap():
    # SWAP_PATH, if anything is there, moved away, and a link to SWAP_TO in its place.
    path = os.environ["SWAP_PATH"]
    if os.path.lexists(path):
        os.rename(path, path + ".away")
    os.symlink(os.environ["SWAP_TO"], path)
if "swap" in how:
    # A worktree's folder replaced by a link just after update has checked it.
    checked = mod.worktree_git_folder
    def swapped(d, common):
        own = checked(d, common)
        os.rename(d, d + ".away")
        os.symlink(os.environ["SWAP_TO"], d)
        return own
    mod.worktree_git_folder = swapped
if "gitswap" in how:
    # SWAP_PATH replaced by a link to SWAP_TO just after update opened SWAP_AFTER for the SWAP_AT-th time.
    opener, seen = mod.open_folder, []
    def swapping(*a):
        fd = opener(*a)
        if where(fd) == os.environ["SWAP_AFTER"]:
            seen.append(a)
            if len(seen) == int(os.environ["SWAP_AT"]):
                swap()
        return fd
    mod.open_folder = swapping
if "setupswap" in how:
    # The swap lasts while update sets up the work tree SWAP_TREE, no longer: no git runs in between.
    set_up = mod.Private.__init__
    def swapped_set_up(self, tree, *a):
        if tree != os.environ["SWAP_TREE"]:
            return set_up(self, tree, *a)
        swap()
        print("swapped")
        try:
            return set_up(self, tree, *a)
        finally:
            path = os.environ["SWAP_PATH"]
            os.unlink(path)
            if os.path.lexists(path + ".away"):
                os.rename(path + ".away", path)
    mod.Private.__init__ = swapped_set_up
if "mergeswap" in how:
    # The swap comes after git has merged in SWAP_TREE: what is written then is update's own.
    run_git = mod.git
    def swapping_git(args, *a, **k):
        got = run_git(args, *a, **k)
        if "merge" in args and os.environ["SWAP_TREE"] in args:
            swap()
            print("swapped")
        return got
    mod.git = swapping_git
if "naive" in how:
    # Update's own writes by path, through any link: only the containment is left to refuse them.
    mod.WRITER = ("import os, sys\\nroot, way, _, verb, name = sys.argv[1:]\\npath = os.path.join(root, way, name)\\n"
                  "if verb == 'folders':\\n    os.makedirs(path, exist_ok=True)\\nelse:\\n"
                  "    open(path, 'w').write(sys.stdin.read())\\n")
if "audit" in how:
    # Each change that this very process makes in AUDIT_IN goes to AUDIT_LOG. A name that is opened for writing
    # below a descriptor counts too: Python does not say which folder that is.
    inside = os.environ["AUDIT_IN"]
    log = os.open(os.environ["AUDIT_LOG"], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    # The event: for each path it changes, where its arguments hold the path and the folder's descriptor.
    changes = {"os.mkdir": ((0, 2),), "os.rmdir": ((0, 1),), "os.remove": ((0, 1),), "os.rename": ((0, 2), (1, 3)),
               "os.symlink": ((1, 2),), "os.link": ((1, 3),), "os.chmod": ((0, 2),), "os.chown": ((0, 3),),
               "os.utime": ((0, 3),), "os.truncate": ((0, None),), "os.setxattr": ((0, None),),
               "os.removexattr": ((0, None),)}
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
    def note(event, args):
        if event == "open" and not isinstance(args[0], int) and args[2] & writes:
            found = [(os.fsdecode(args[0]), None)]
        elif event in changes:
            found = [(args[p] if isinstance(args[p], int) else os.fsdecode(args[p]), None if d is None else args[d])
                     for p, d in changes[event]]
        else:
            return
        for path, fd in found:
            if isinstance(path, int):
                path = where(path)
            elif not os.path.isabs(path) and fd not in (None, -1):
                path = os.path.join(where(fd), path)
            elif not os.path.isabs(path):
                path = os.path.join(inside, "<unknown>", path)
            path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
            if path == inside or path.startswith(inside + os.sep):
                os.write(log, os.fsencode("%s %s\\n" % (event, path)))
    sys.addaudithook(note)
if "switch" in how:
    # HEAD turned to branch `other` after update has read it and counted: just before it judges the tree.
    judged = mod.hold_reason
    def switched(d):
        subprocess.run(["git", "-C", d, "symbolic-ref", "HEAD", "refs/heads/other"], check=True)
        return judged(d)
    mod.hold_reason = switched
if "vanish" in how:
    # The upstream's ref deleted after update has counted against it.
    counted = mod.ahead_behind
    def vanished(d, upstream):
        got = counted(d, upstream)
        subprocess.run(["git", "-C", d, "update-ref", "-d", upstream], check=True)
        return got
    mod.ahead_behind = vanished
left = None
if "setupfails" in how:
    # SETUP_FAILS makes the private folder's set-up fail once: `open:N` at the N-th folder opened,
    # `refused` or `oserror` at its last step, with every descriptor open.
    fails, opened, made, done = os.environ["SETUP_FAILS"], [], [], []
    rr = mod.reader()
    new_folder, open_folder, contain = rr.private_folder, mod.open_folder, mod.containment
    def private_folder():
        made.append(new_folder())
        return made[-1]
    def failing_open(*a):
        opened.append(a)
        if fails == "open:%d" % len(opened):
            raise OSError(24, "planted failure")
        return open_folder(*a)
    def failing_contain(*a):
        if not fails.startswith("open:") and not done:
            done.append(1)
            raise (mod.Refuse if fails == "refused" else OSError)("planted failure")
        return contain(*a)
    rr.private_folder, mod.open_folder, mod.containment = private_folder, failing_open, failing_contain
    left = len(os.listdir("/dev/fd"))
if "shimsback" in how:
    # The caller's PATH as it is: the shim folder, and every entry, back on git's.
    mod.clean_path = lambda *a: os.environ["PATH"]
if "notool" in how:
    mod.BWRAP = mod.SANDBOX_EXEC = "no-such-containment"
if "uncontained" in how:
    mod.containment = lambda *a, **k: ([], (), "")
if "nohold" in how:
    mod.needs_own = lambda *a, **k: ""
if "noruntime" in how and hasattr(mod, "reader"):
    load = mod.reader
    def reader():
        got = load()
        got.RUNTIME = "/nonexistent"
        return got
    mod.reader = reader
rc = mod.main(sys.argv[1:])
if "audit" in how:
    os.mkdir(inside + "/control")       # what the log must hold, and nothing else
    os.rmdir(inside + "/control")
if left is not None:
    print("made %d folders, left %d, and %d descriptors"
          % (len(made), len([p for p in made if os.path.exists(p)]), len(os.listdir("/dev/fd")) - left))
sys.exit(rc)
"""

_spec = importlib.util.spec_from_file_location("contain_stand_in", os.path.join(HERE, "contain_stand_in.py"))
STAND_IN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(STAND_IN)


def load_tool():
    loader = importlib.machinery.SourceFileLoader("fleet_repo_tool", TOOL)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_repo_tool", loader))
    loader.exec_module(mod)
    return mod


class Fixture(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="fleet-repo-update-test."))
        self.addCleanup(shutil.rmtree, self.top, True)
        for name in ("home", "tmp", "ws", "path"):
            os.mkdir(os.path.join(self.top, name))
        # A stand-in for bwrap / sandbox-exec that contains nothing: the helper programs of these cases log outside
        # the checkout, which the real one refuses. tests/test-fleet-repo-contain.py has the real one.
        STAND_IN.install(os.path.join(self.top, "path"))
        self.home = os.path.join(self.top, "home")
        self.ws = os.path.join(self.top, "ws")
        self.marker = os.path.join(self.top, "marker")
        self.program = self.script("planted", "echo ran >> '%s'\nexit 0\n" % self.marker)
        self.wrapper = os.path.join(self.top, "wrapper.py")
        self.write(self.wrapper, WRAPPER)
        self.globalconfig = os.path.join(self.top, "gitconfig")
        # No automatic maintenance or gc: git starts them in the background after some commands, and their
        # lock files then come and go while a case copies a git folder. In the global file, so that a case that
        # tests them can plant its own setting over these.
        self.write(self.globalconfig, "[user]\n\tname = t\n\temail = t@t.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[protocol \"file\"]\n\tallow = always\n"
                   "[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n")
        self.env = {"PATH": os.path.join(self.top, "path") + os.pathsep + os.environ["PATH"], "HOME": self.home,
                    "TMPDIR": os.path.join(self.top, "tmp"), "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": self.globalconfig}
        self.form = "sha1"

    # -- helpers --------------------------------------------------------------------------------
    def write(self, path, text, mode=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        if mode:
            os.chmod(path, mode)
        return path

    def read(self, path):
        with open(path) as fh:
            return fh.read()

    def script(self, name, body):
        return self.write(os.path.join(self.top, name), "#!/bin/sh\n" + body, 0o755)

    def git(self, folder, *args, ok=True, env=None):
        p = subprocess.run(["git", "-C", folder] + list(args), env=dict(self.env, **(env or {})),
                           capture_output=True, text=True, timeout=120)
        if ok and p.returncode:
            self.fail("git %s: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()

    def repos(self, extra="", url=None, clone=(), files=None):
        """origin.git, a pusher of it, and the declared standard checkout ws/c."""
        self.origin = os.path.join(self.top, "origin.git")
        self.pusher = os.path.join(self.top, "pusher")
        self.c = os.path.join(self.ws, "c")
        self.git(self.top, "init", "-q", "--object-format=" + self.form, self.pusher)
        for name, text in dict({"a": "one\n"}, **(files or {})).items():
            self.write(os.path.join(self.pusher, name), text)
        self.git(self.pusher, "add", "-A")
        self.git(self.pusher, "commit", "-q", "-m", "one")
        self.git(self.top, "clone", "-q", "--bare", self.pusher, self.origin)
        self.git(self.pusher, "remote", "add", "origin", "file://" + self.origin)
        self.git(self.top, "clone", "-q", *clone, "file://" + self.origin, self.c)
        self.manifest(url or "file://" + self.origin, extra)

    def with_worktree(self):
        """repos(), and the declared worktree .worktrees/develop on the branch develop: its folder."""
        self.repos("    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        return w

    def snapshot(self, folder):
        got = {}
        for base, dirs, files in os.walk(folder):
            for name in dirs + files:
                path = os.path.join(base, name)
                st = os.lstat(path)
                got[path] = (st.st_mtime_ns, st.st_size) if stat.S_ISREG(st.st_mode) else stat.S_IFMT(st.st_mode)
        return got

    def manifest(self, url, extra=""):
        self.write(os.path.join(self.ws, "mani.yaml"),
                   "projects:\n  p:\n    path: c\n    url: %s\n    branch: main\n%s" % (url, extra))

    def push(self, files=None, branch="main"):
        self.count = getattr(self, "count", 1) + 1
        self.git(self.pusher, "checkout", "-q", branch)
        for name, text in (files or {"a": "commit %d\n" % self.count}).items():
            path = os.path.join(self.pusher, name)
            if os.path.exists(path):
                os.chmod(path, 0o644)       # Git LFS keeps a lockable file read-only
            self.write(path, text)
        self.git(self.pusher, "add", "-A")
        self.git(self.pusher, "commit", "-q", "-m", "commit %d" % self.count)
        self.git(self.pusher, "push", "-q", "origin", branch)
        return self.git(self.pusher, "rev-parse", "HEAD")

    def tool(self, *args, how="", cwd=None, env=None, which=("--project", "p")):
        argv = [sys.executable, "-B"]
        argv += [self.wrapper, TOOL, how] if how else [TOOL]
        return subprocess.run(argv + ["update"] + list(which) + list(args), env=dict(self.env, **(env or {})),
                              cwd=cwd or self.ws, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)

    def update(self, *args, rc=0, **kw):
        p = self.tool(*args, **kw)
        self.assertEqual(p.returncode, rc, "exit %d: %s%s" % (p.returncode, p.stdout, p.stderr))
        return p.stdout + p.stderr

    def head(self, folder=None):
        return self.read_ref(folder or self.c, "HEAD")

    def read_ref(self, folder, ref):
        """The commit of REF, asked of git with the hooks and the planted fsmonitor off."""
        return self.git(folder, "rev-parse", ref)

    def ran(self):
        return os.path.exists(self.marker)

    def forget(self):
        if self.ran():
            os.unlink(self.marker)

    def control(self, *commands):
        """Run the old git commands on the checkout, see the marker run, and put the checkout back."""
        before = self.saved()
        for command in commands or (("fetch", "-q", "origin"), ("merge", "-q", "--ff-only", "origin/main")):
            self.git(self.c, *command, ok=False)
        self.assertTrue(self.ran(), "the control did not run the marker")
        self.restore(before)
        self.forget()

    def saved(self):
        keep = os.path.join(self.top, "saved")
        shutil.rmtree(keep, True)
        shutil.copytree(self.c, keep, symlinks=True)
        return keep

    def restore(self, keep):
        shutil.rmtree(self.c)
        shutil.copytree(keep, self.c, symlinks=True)

    def ssh(self):
        """A stand-in ssh in the global config, which serves the origin from this machine."""
        stand = self.script("ssh", "for last; do :; done\nprintf '%%s\\n' \"$*\" >> '%s/ssh.log'\n"
                            "case $last in git-upload-pack*) eval \"git upload-pack ${last#git-upload-pack }\";;\n"
                            "*) exit 1;; esac\n" % self.top)
        with open(self.globalconfig, "a") as fh:
            fh.write("[core]\n\tsshCommand = %s\n" % stand)
        return "ssh://forge.invalid%s"

    def moved(self, tip, out):
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertIn("fast-forwarded", out)
        self.assertEqual(self.read(os.path.join(self.c, ".git", "refs", "heads", "main")).strip(), tip)


class Planted(Fixture):
    def plant(self, key, value, where=None):
        self.git(where or self.c, "config", key, value)

    def runs_nothing(self, tip=None, args=(), **kw):
        p = self.tool(*args, **kw)
        out = p.stdout + p.stderr
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertEqual(p.returncode, 0, out)
        self.moved(tip or self.tip, out)
        return out

    def test_uploadpack(self):
        self.repos()
        self.tip = self.push()
        self.plant("remote.origin.uploadpack", self.program)
        self.control(("fetch", "-q", "origin"))
        self.runs_nothing()

    def test_vcs(self):
        self.repos()
        self.tip = self.push()
        shutil.copy(self.program, os.path.join(self.top, "path", "git-remote-planted"))
        self.plant("remote.origin.vcs", "planted")
        self.control(("fetch", "-q", "origin"))
        self.runs_nothing()

    def test_fsmonitor(self):
        self.repos()
        self.tip = self.push()
        self.plant("core.fsmonitor", self.program)
        self.control()
        self.runs_nothing()

    def test_include_path(self):
        self.repos()
        self.tip = self.push()
        other = self.write(os.path.join(self.top, "other"), "[core]\n\tfsmonitor = %s\n" % self.program)
        self.plant("include.path", other)
        self.held("include")

    def test_included_hooks_path(self):
        """A hooks folder that only an included file names: the file reader does not follow includes."""
        self.repos()
        self.tip = self.push()
        folder = os.path.join(self.top, "hooks")
        self.hook("post-merge", folder)
        other = self.write(os.path.join(self.top, "other"), "[core]\n\thooksPath = %s\n" % folder)
        self.plant("includeIf.gitdir:%s/.path" % self.c, other)
        self.held("include")

    def test_config_worktree(self):
        self.repos()
        self.tip = self.push()
        self.plant("core.repositoryformatversion", "1")
        self.plant("extensions.worktreeconfig", "true")
        self.git(self.c, "config", "--worktree", "core.fsmonitor", self.program)
        self.control()
        self.runs_nothing()

    def test_ssh_command(self):
        url = self.ssh()
        self.repos()
        self.manifest(url % self.origin)
        self.git(self.c, "remote", "set-url", "origin", url % self.origin)
        for args in ((), ("--batch",)):
            self.tip = self.push()
            self.plant("core.sshCommand", self.program)
            self.control(("fetch", "-q", "origin"))
            # From the checkout itself, where a bare `git config` would read its config.
            self.runs_nothing(args=args, cwd=self.c)
        log = self.read(os.path.join(self.top, "ssh.log"))
        self.assertIn("-o BatchMode=yes", log.splitlines()[-1])

    def test_instead_of_ext(self):
        self.repos()
        self.tip = self.push()
        self.plant("protocol.ext.allow", "always")
        self.plant("url.ext::%s .insteadOf" % self.program, "file://" + self.origin)
        self.control(("fetch", "-q", "origin"))
        self.runs_nothing()

    def test_credential_helper(self):
        class Refuse(http.server.BaseHTTPRequestHandler):
            def do_GET(handler):
                handler.send_response(401)
                handler.send_header("WWW-Authenticate", 'Basic realm="t"')
                handler.send_header("Content-Length", "0")
                handler.end_headers()

            def log_message(self, *_a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:%d/o.git" % server.server_address[1]
        self.repos()
        self.manifest(url)
        self.git(self.c, "remote", "set-url", "origin", url)
        self.plant("credential.helper", "!" + self.program)
        env = {"GIT_TERMINAL_PROMPT": "0", "no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"}
        self.env.update(env)
        self.control(("fetch", "-q", "origin"))
        p = self.tool()
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertIn("fetch failed", p.stdout)

    def held(self, what, control=()):
        """A checkout that is held: nothing of it moves, not by a fetch either. With the hold taken out,
        the private folder alone still runs nothing."""
        self.control(*control)
        before = (self.head(), self.read_ref(self.c, "origin/main"))
        self.forget()
        p = self.tool()
        out = p.stdout + p.stderr
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertRegex(out, "p: held: .*%s" % what)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertEqual((self.head(), self.read_ref(self.c, "origin/main")), before)
        self.forget()
        self.runs_nothing(how="nohold")

    def hook(self, name, folder=None, body=None):
        return self.write(os.path.join(folder or os.path.join(self.c, ".git", "hooks"), name),
                          "#!/bin/sh\n" + (body or "exec '%s'\n" % self.program), 0o755)

    def test_post_merge_hook(self):
        self.repos()
        self.tip = self.push()
        self.hook("post-merge")
        self.held("post-merge")

    def test_post_checkout_hook(self):
        self.repos()
        self.tip = self.push()
        self.hook("post-checkout")
        # A fast-forward merge runs no post-checkout: the old `update` never ran it either.
        self.held("post-checkout", control=(("checkout", "-q", "-B", "main"),))

    def test_reference_transaction_hook(self):
        self.repos()
        self.tip = self.push()
        self.hook("reference-transaction")
        self.held("reference-transaction", control=(("fetch", "-q", "origin"),))

    def test_hooks_path(self):
        self.repos()
        self.tip = self.push()
        folder = os.path.join(self.top, "hooks")
        self.hook("post-merge", folder)
        self.plant("core.hooksPath", folder)
        self.held("post-merge")

    def test_configured_hook(self):
        self.repos()
        self.tip = self.push()
        self.plant("hook.planted.command", self.program)
        self.plant("hook.planted.event", "post-merge")
        self.held("post-merge")

    def test_gc_auto_with_a_hook(self):
        self.repos()
        self.tip = self.push()
        made = 0
        for n in range(100000):
            body = b"%d\n" % n
            if hashlib.sha1(b"blob %d\0%s" % (len(body), body)).hexdigest().startswith("17"):
                self.write(os.path.join(self.top, "blob"), body.decode())
                self.git(self.c, "hash-object", "-w", os.path.join(self.top, "blob"))
                made += 1
                if made == 3:
                    break
        self.plant("maintenance.auto", "true")     # over the fixture's: the control's fetch must start it
        self.plant("gc.auto", "1")
        self.plant("maintenance.strategy", "gc")
        self.plant("gc.autoDetach", "false")
        self.plant("maintenance.autoDetach", "false")
        self.hook("pre-auto-gc", body="'%s'\nexit 1\n" % self.program)
        self.held("pre-auto-gc", control=(("fetch", "-q", "origin"),))

    def test_filter_with_info_attributes(self):
        self.repos()
        self.tip = self.push()
        self.plant("filter.planted.smudge", self.program)
        self.write(os.path.join(self.c, ".git", "info", "attributes"), "* filter=planted\n")
        self.held("filter planted")

    def test_filter_over_a_global_one(self):
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"up\"]\n\tsmudge = tr a-z A-Z\n\tclean = tr A-Z a-z\n")
        self.repos(files={".gitattributes": "b filter=up\n"})
        self.tip = self.push({"b": "text\n"})
        self.plant("filter.up.smudge", self.program + " ; cat")
        self.control()
        self.runs_nothing()
        # His global filter still counts.
        self.assertEqual(self.read(os.path.join(self.c, "b")), "TEXT\n")

    def submodule(self):
        self.repos()
        inner = os.path.join(self.top, "inner")
        self.git(self.top, "init", "-q", inner)
        self.write(os.path.join(inner, "i"), "one\n")
        self.git(inner, "add", "-A")
        self.git(inner, "commit", "-q", "-m", "one")
        self.git(self.pusher, "submodule", "add", "-q", "file://" + inner, "sub")
        self.git(self.pusher, "commit", "-q", "-m", "sub")
        self.git(self.pusher, "push", "-q", "origin", "main")
        self.git(self.c, "pull", "-q")
        self.git(self.c, "submodule", "update", "--init", "-q")
        self.inner = inner
        return os.path.join(self.c, "sub")

    def test_submodule_filter(self):
        sub = self.submodule()
        self.tip = self.push()
        self.git(sub, "config", "filter.planted.clean", self.program + " ; cat")
        gitdir = self.git(sub, "rev-parse", "--absolute-git-dir")
        self.write(os.path.join(gitdir, "info", "attributes"), "* filter=planted\n")
        # A new time on the file, so that status in the submodule reads it through the filter.
        os.utime(os.path.join(sub, "i"), (1700000000, 1700000000))
        self.control(("status", "--porcelain"))
        os.utime(os.path.join(sub, "i"), (1700000001, 1700000001))
        self.runs_nothing()

    def test_submodule_fetch(self):
        sub = self.submodule()
        self.write(os.path.join(self.inner, "i"), "two\n")
        self.git(self.inner, "commit", "-q", "-am", "two")
        self.git(os.path.join(self.pusher, "sub"), "pull", "-q", "origin", "main")
        self.tip = self.push()
        self.git(sub, "config", "remote.origin.uploadpack", self.program)
        self.control(("fetch", "-q", "origin"))
        self.runs_nothing()

    def test_config_that_git_cannot_read(self):
        """git would stop on this config, so an update that works never gave it to git."""
        self.repos()
        self.tip = self.push()
        self.plant("core.compression", "bogus")
        p = subprocess.run(["git", "-C", self.c, "status"], env=self.env, capture_output=True)
        self.assertNotEqual(p.returncode, 0, "the control: git reads this config without complaint")
        out = self.update()
        self.assertIn("fast-forwarded", out)

    def test_fetch_pattern_outside_origin(self):
        self.repos()
        self.push()
        before = self.head()
        self.plant("remote.origin.fetch", "+refs/heads/*:refs/heads/*")
        out = self.update(rc=1)
        self.assertIn("refs/remotes/origin/", out)
        self.assertEqual(self.head(), before)


class Repaired(Fixture):
    def test_a_hook_linked_to_a_tracked_file_stops_nothing(self):
        self.repos(files={"tools/hooks/pre-commit": "#!/bin/sh\nexec '%s'\n" % self.program})
        os.chmod(os.path.join(self.c, "tools", "hooks", "pre-commit"), 0o755)
        os.symlink("../../tools/hooks/pre-commit", os.path.join(self.c, ".git", "hooks", "pre-commit"))
        self.git(self.c, "-c", "core.filemode=false", "commit", "-q", "--allow-empty", "-m", "control")
        self.assertTrue(self.ran(), "the control did not run the hook")
        self.git(self.c, "reset", "-q", "--hard", "origin/main")
        os.chmod(os.path.join(self.c, "tools", "hooks", "pre-commit"), 0o755)
        self.git(self.c, "config", "core.filemode", "false")
        self.forget()
        tip = self.push()
        self.moved(tip, self.update())

    def test_a_branch_switch_during_the_fetch_moves_nothing(self):
        self.repos()
        self.git(self.pusher, "branch", "other")
        self.git(self.pusher, "push", "-q", "origin", "other")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "branch", "-q", "--track", "other", "origin/other")
        self.push()
        self.push(branch="other")
        hook = self.script("switch", "env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git -C '%s' checkout -q other "
                           "1>&2\nexec \"$@\"\n" % self.c)
        with open(self.globalconfig, "a") as fh:
            fh.write("[uploadpack]\n\tpackObjectsHook = %s\n" % hook)
        before = self.read_ref(self.c, "main"), self.read_ref(self.c, "other")
        out = self.update()
        self.assertEqual(self.git(self.c, "symbolic-ref", "--short", "HEAD"), "other", "the switch never happened")
        self.assertEqual((self.read_ref(self.c, "main"), self.read_ref(self.c, "other")), before, out)
        self.assertIn("held: HEAD changed during the fetch", out)

    def test_an_lfsconfig_with_a_local_address_is_held(self):
        for text in ("[lfs]\n\turl = file:///nonexistent/lfs\n", "[remote \"origin\"]\n\tlfsurl = ../lfs\n",
                     "[lfs]\n\tpushurl = /nonexistent/lfs\n"):
            with self.subTest(text=text):
                for name in ("origin.git", "pusher", "ws/c"):
                    shutil.rmtree(os.path.join(self.top, name), True)
                self.repos(files={".lfsconfig": text})
                self.push()
                before = self.head(), self.read_ref(self.c, "origin/main")
                out = self.update()
                self.assertRegex(out, r"p: held: \.lfsconfig names a path or a file:// address")
                self.assertEqual((self.head(), self.read_ref(self.c, "origin/main")), before)

    def test_an_incoming_lfsconfig_with_a_local_address_holds_the_merge(self):
        self.repos()
        self.push({".lfsconfig": "[lfs]\n\turl = file:///nonexistent/lfs\n"})
        before = self.head()
        out = self.update()
        self.assertRegex(out, r"held: \.lfsconfig names")
        self.assertEqual((self.head(), self.git(self.c, "status", "--porcelain")), (before, ""))

    def test_an_upstream_ref_that_goes_away_moves_nothing(self):
        self.repos()
        self.push()
        before = self.head()
        out = self.update(how="vanish")
        self.assertIn("main held: its upstream's ref could not be read, 1 behind", out)
        self.assertEqual((self.head(), self.git(self.c, "status", "--porcelain")), (before, ""))

    def test_a_set_up_that_fails_leaves_nothing(self):
        self.repos()
        self.push()
        before = self.head()
        # open:1 and open:2 fail before the later descriptors exist, open:4 among the writable folders.
        for fails in ("open:1", "open:2", "open:4", "refused", "oserror"):
            with self.subTest(fails=fails):
                out = self.update(how="setupfails", rc=1, env={"SETUP_FAILS": fails})
                self.assertRegex(out, "p: not updated: .*planted failure")
                self.assertNotIn("Traceback", out)
                self.assertIn("made 1 folders, left 0, and 0 descriptors", out)
                self.assertEqual(self.head(), before)

    def test_the_all_pass_goes_on_after_a_set_up_that_fails(self):
        self.repos()
        d = os.path.join(self.ws, "d")
        self.git(self.top, "clone", "-q", "file://" + self.origin, d)
        with open(os.path.join(self.ws, "mani.yaml"), "a") as fh:
            fh.write("  q:\n    path: d\n    url: file://%s\n    branch: main\n" % self.origin)
        tip = self.push()
        before = self.head()
        p = subprocess.run([sys.executable, "-B", self.wrapper, TOOL, "setupfails", "update", "--all"],
                           env=dict(self.env, SETUP_FAILS="open:1"), cwd=self.ws, capture_output=True, text=True,
                           timeout=180)
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 1, out)
        self.assertRegex(out, "p: not updated: the private folder could not be set up: .*planted failure")
        self.assertEqual((self.head(), self.head(d)), (before, tip), out)

    def test_files_in_the_way_are_named(self):
        self.repos()
        self.write(os.path.join(self.c, "n"), "half\n")
        self.push({"n": "theirs\n"})
        out = self.update(rc=1)
        self.assertRegex(out, "CANNOT fast-forward main: files in the way: n; a stopped update may have written them")

    def test_uncommitted_files_are_named(self):
        self.repos()
        self.write(os.path.join(self.c, "a"), "local\n")
        self.push()
        self.assertRegex(self.update(), r"held: uncommitted changes to tracked files \(a; a stopped update may have")

    def test_prune_tags_deletes_no_local_tag(self):
        self.repos()
        tip = self.push()
        for key in ("fetch.prune", "fetch.prunetags", "remote.origin.prune", "remote.origin.prunetags"):
            self.git(self.c, "config", key, "true")
        self.git(self.c, "tag", "mine")
        self.git(self.c, "fetch", "-q", "origin")
        self.assertEqual(self.git(self.c, "tag"), "", "the control: git keeps the tag")
        self.git(self.c, "tag", "mine")
        self.moved(tip, self.update())
        self.assertEqual(self.git(self.c, "tag"), "mine")

    def test_the_reflog_has_a_fixed_name(self):
        self.repos()
        self.push()
        self.update()
        line = self.git(self.c, "reflog", "-1", "--format=%gs", "main")
        self.assertEqual(line, "merge (fleet-repo update): Fast-forward")

    def test_from_names_where_to_look(self):
        self.repos()
        tip = self.push()
        self.moved(tip, self.update("--from", self.ws, cwd="/"))


class Protections(Fixture):
    """One case for each protection that no other case fails without."""
    def test_no_lazy_fetch(self):
        seen = os.path.join(self.top, "seen")
        probe = self.script("probe", "echo \"lazy=$GIT_NO_LAZY_FETCH\" >> '%s'\ncat\n" % seen)
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"probe\"]\n\tsmudge = %s\n" % probe)
        self.repos(files={".gitattributes": "b filter=probe\n"})
        self.moved(self.push({"b": "x\n"}), self.update())
        self.assertEqual(self.read(seen), "lazy=1\n")

    def test_the_users_hooks_folder_runs_nothing(self):
        self.repos()
        folder = os.path.join(self.top, "hooks")
        self.write(os.path.join(folder, "post-merge"), "#!/bin/sh\nexec '%s'\n" % self.program, 0o755)
        with open(self.globalconfig, "a") as fh:
            fh.write("[core]\n\thooksPath = %s\n" % folder)
        tip = self.push()
        self.control()
        self.moved(tip, self.update())

    def test_the_callers_git_variables_turn_nothing(self):
        self.repos()
        tip = self.push()
        other = os.path.join(self.top, "other-objects")
        os.mkdir(other)
        self.moved(tip, self.update(env={"GIT_OBJECT_DIRECTORY": other}))
        self.assertEqual(os.listdir(other), [])

    def test_reftable_refs_are_held(self):
        self.extension("refstorage", "reftable", "reftable format")

    def test_an_unknown_extension_is_held(self):
        self.extension("planted", "true", r"extensions\.planted")

    def extension(self, key, value, said):
        self.repos()
        self.push()
        before = self.head(), self.read_ref(self.c, "origin/main")
        keep = self.read(os.path.join(self.c, ".git", "config"))
        self.write(os.path.join(self.c, ".git", "config"), keep.replace(
            "repositoryformatversion = 0", "repositoryformatversion = 1") + "[extensions]\n\t%s = %s\n" % (key, value))
        out = self.update()
        self.write(os.path.join(self.c, ".git", "config"), keep)
        self.assertRegex(out, "p: held: .*" + said)
        self.assertEqual((self.head(), self.read_ref(self.c, "origin/main")), before)

    def test_a_fetch_target_with_dots(self):
        self.repos()
        self.push()
        before = self.head()
        self.git(self.c, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/../../heads/*")
        # git refuses this refspec too: the line must be update's own, from before any git.
        self.assertIn("not updated: the checkout's config fetches into", self.update(rc=1))
        self.assertEqual(self.head(), before)

    def test_a_head_that_changes_after_the_count_moves_nothing(self):
        self.repos()
        self.push()
        self.git(self.c, "branch", "other")
        before = self.head()
        out = self.update(how="switch")
        self.assertIn("main held: HEAD changed during the fetch", out)
        self.assertEqual((self.read_ref(self.c, "main"), self.read_ref(self.c, "other")), (before, before))
        self.assertEqual(self.read(os.path.join(self.c, "a")), "one\n")

    def test_git_never_runs_outside_a_private_folder(self):
        mod = load_tool()
        mod.S.UPDATE, mod.S.GIT = True, None
        with self.assertRaises(AssertionError):
            mod.git(["--version"], quiet=True)


class CalledByCanonicals(Fixture):
    def test_update_starts_where_no_session_writes(self):
        os.makedirs(os.path.join(self.ws, "c"))
        log = os.path.join(self.top, "stub.log")
        stub = self.script("stub", "pwd >> '%s'\nprintf '%%s\\n' \"$*\" >> '%s'\n" % (log, log))
        code = ("import importlib.machinery,importlib.util,sys\nsys.dont_write_bytecode=True\n"
                "l=importlib.machinery.SourceFileLoader('c',sys.argv[1])\n"
                "m=importlib.util.module_from_spec(importlib.util.spec_from_loader('c',l))\nl.exec_module(m)\n"
                "m.FLEET_ROOT=sys.argv[2]\n"
                "m.DECL=lambda *a: (0, 'p\\tseat\\n') if a[0]=='--values' else (0, 'c\\n')\n"
                "m.update_checkout('seat')\n")
        p = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(BIN, "executable_fleet-canonicals"), self.ws],
                           env=dict(self.env, FLEET_REPO_CMD=stub), cwd=os.path.join(self.ws, "c"),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        where, args = self.read(log).splitlines()
        self.assertEqual(where, "/")
        self.assertTrue(args.endswith("--from " + os.path.join(self.ws, "c")), args)


    def test_a_seat_start_goes_on_and_says_that_update_failed(self):
        """The real tool, with no containment tool to find."""
        self.repos()
        self.push()
        stub = self.script("stub", "exec '%s' -B '%s' '%s' notool \"$@\"\n" % (sys.executable, self.wrapper, TOOL))
        code = ("import importlib.machinery,importlib.util,sys\nsys.dont_write_bytecode=True\n"
                "l=importlib.machinery.SourceFileLoader('c',sys.argv[1])\n"
                "m=importlib.util.module_from_spec(importlib.util.spec_from_loader('c',l))\nl.exec_module(m)\n"
                "m.FLEET_ROOT=sys.argv[2]\n"
                "m.DECL=lambda *a: (0, 'p\\tseat\\n') if a[0]=='--values' else (0, 'c\\n')\n"
                "m.update_checkout('seat', 'the start goes on')\n")
        p = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(BIN, "executable_fleet-canonicals"), self.ws],
                           env=dict(self.env, FLEET_REPO_CMD=stub, FLEET_RECORD=os.path.join(self.ws, "mani.yaml")),
                           cwd=self.ws, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(p.stdout, "p: held: .*not installed")
        self.assertIn("fleet-repo update exited 1; the start goes on", p.stdout)


class ProgramPath(Fixture):
    """Where update's git, and all it starts, look for a program."""
    def filtered(self, program, required=True):
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"planted\"]\n\tsmudge = %s\n\tclean = cat\n\trequired = %s\n" % (program, str(required).lower()))

    def shim(self, name="shim-only", then="exec cat"):
        """NAME in mise's shim folder, first on the caller's PATH. It notes that it started, and a mise.toml
        of the folder it starts in."""
        shims = os.path.join(self.home, ".local", "share", "mise", "shims")
        self.shim_read = os.path.join(self.top, "shim.read")
        self.write(os.path.join(shims, name), "#!/bin/sh\necho %s >> '%s'\n[ ! -f mise.toml ] || cat mise.toml >> '%s'\n"
                   "%s\n" % (name, self.shim_read, self.shim_read, then), 0o755)
        if not self.env["PATH"].startswith(shims + os.pathsep):
            self.env["PATH"] = shims + os.pathsep + self.env["PATH"]

    def test_a_shim_reads_nothing_of_the_checkouts(self):
        self.repos(files={".gitattributes": "b filter=planted\n"})
        self.shim()
        self.filtered("shim-only")
        self.write(os.path.join(self.c, "mise.toml"), "planted\n")
        self.push({"b": "x\n"})
        keep = self.saved()
        self.update(how="noruntime,shimsback")
        self.assertIn("planted\n", self.read(self.shim_read), "the control's shim read nothing")
        self.restore(keep)
        os.unlink(self.shim_read)
        before = self.head()
        out = self.update(how="noruntime", rc=1)
        self.assertFalse(os.path.exists(self.shim_read), "the shim ran in the checkout")
        self.assertRegex(out, r"CANNOT fast-forward main: .*shim-only")
        self.assertEqual(self.head(), before)

    def test_a_missing_program_fails_its_checkout_and_the_others_update(self):
        self.repos(files={".gitattributes": "b filter=planted\n"})
        self.shim()
        self.filtered("shim-only", required=False)      # git itself goes on, and exits 0
        pusher, origin, q = (os.path.join(self.top, "pusher2"), os.path.join(self.top, "origin2.git"),
                             os.path.join(self.ws, "q"))
        self.git(self.top, "init", "-q", pusher)
        self.git(pusher, "commit", "-q", "--allow-empty", "-m", "one")
        self.git(self.top, "clone", "-q", "--bare", pusher, origin)
        self.git(self.top, "clone", "-q", "file://" + origin, q)
        self.manifest("file://" + self.origin, "  q:\n    path: q\n    url: file://%s\n    branch: main\n" % origin)
        self.push({"b": "x\n"})
        self.git(pusher, "commit", "-q", "--allow-empty", "-m", "two")
        self.git(pusher, "push", "-q", origin, "main")
        p = self.tool(how="noruntime", which=("--all",))
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, 1, out)
        self.assertRegex(out, r"main: a filter did not run.*error: .*shim-only")
        self.assertEqual(self.head(q), self.git(pusher, "rev-parse", "HEAD"), out)

    def test_a_status_that_cannot_run_a_filter_fails_the_update(self):
        self.repos(files={".gitattributes": "a filter=planted\n"})
        self.push({"b": "x\n"})
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"planted\"]\n\tclean = shim-only\n\trequired = true\n")
        os.utime(os.path.join(self.c, "a"), (1, 1))      # so that status reads the file through the filter
        before = self.head()
        out = self.update(how="noruntime", rc=1)
        self.assertIn("main held: git status failed", out)
        self.assertIn("shim-only", out)
        self.assertEqual(self.head(), before)

    def test_a_folder_like_homebrews_stays_in_its_place(self):
        self.repos(files={".gitattributes": "b filter=planted\n"})
        brew = os.path.join(self.top, "opt", "homebrew", "bin")
        seen = os.path.join(self.top, "seen")
        self.write(os.path.join(brew, "git-lfs"), "#!/bin/sh\nprintf '%%s\\n' \"$PATH\" >> '%s'\nexec cat\n" % seen, 0o755)
        self.filtered("git-lfs smudge -- %f")
        first = os.path.join(self.top, "path")
        rest = self.env["PATH"].split(os.pathsep)[1:]
        self.env["PATH"] = os.pathsep.join([first, "", brew] + rest)
        self.shim("unused")
        tip = self.push({"b": "x\n"})
        self.moved(tip, self.update(how="noruntime"))
        path = self.read(seen).splitlines()[-1].split(os.pathsep)
        at = path.index(first)      # git puts its own folder before the PATH it was given
        self.assertEqual(path[at:at + 2], [first, brew])

    def test_configured_hooks_start_no_shim(self):
        """Hooks set by name in the user's config, whose script calls git and git-lfs by bare name."""
        self.repos()
        tip = self.push()       # before the hooks and the shims, which the test's own git would start
        events = os.path.join(self.top, "events")
        kept = os.path.join(self.top, "kept-bin")
        self.write(os.path.join(kept, "git-lfs"), "#!/bin/sh\necho \"git-lfs $1\" >> '%s'\n" % events, 0o755)
        hook = self.write(os.path.join(self.top, "hook"), "git rev-parse --show-toplevel >/dev/null\ngit-lfs \"$1\"\n"
                          "echo \"warning from the $1 hook\" >&2\n")
        with open(self.globalconfig, "a") as fh:
            for event in ("post-checkout", "post-merge"):
                fh.write("[hook \"h-%s\"]\n\tcommand = sh %s %s\n\tevent = %s\n" % (event, hook, event, event))
        self.env["PATH"] = kept + os.pathsep + self.env["PATH"]
        self.shim("git", 'exec %s "$@"' % shutil.which("git"))
        self.shim("git-lfs", "exit 0")
        p = self.tool(how="noruntime")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.moved(tip, p.stdout)
        self.assertIn("warning from the post-merge hook", p.stderr)     # the merge succeeded, and it is shown
        self.assertFalse(os.path.exists(self.shim_read), "a shim started: " +
                         (self.read(self.shim_read) if os.path.exists(self.shim_read) else ""))
        # A fast-forward runs post-merge. No git of update's runs post-checkout.
        self.assertEqual(self.read(events), "git-lfs post-merge\n")

    def plant(self, folder, *names):
        """Programs of these names in FOLDER, each noting that it ran."""
        for name in names:
            # Only a filter reads its input: a planted git that did would wait for ever.
            then = "exec cat" if name == "planted-filter" else "exit 1"
            self.write(os.path.join(folder, name), "#!/bin/sh\necho %s >> '%s'\n%s\n" % (name, self.marker, then),
                       0o755)

    def test_no_path_entry_that_the_checkout_fills_runs_anything(self):
        self.repos(files={".gitattributes": "b filter=planted\n"})
        self.filtered("planted-filter")
        self.push({"b": "x\n"})
        keep = self.saved()
        link = os.path.join(self.top, "linked-bin")
        os.symlink(os.path.join(self.c, "bin"), link)
        first, rest = self.env["PATH"].split(os.pathsep, 1)
        cases = (("", ""), (".", ""), ("bin", "bin"), (os.path.join(self.c, "bin"), "bin"), (link, "bin"))
        # Before the containment tool's folder, where a planted `bwrap` would be the one found; and after it,
        # where the tool is found and a planted `git`, `true` or filter is what would run.
        for (entry, folder), ahead in itertools.product(cases, (True, False)):
            with self.subTest(entry=entry, ahead=ahead):
                self.restore(keep)
                self.forget()
                self.plant(os.path.join(self.c, folder), "planted-filter", "git", "true", STAND_IN.TOOL)
                path = [entry, first, rest] if ahead else [first, entry, rest]
                out = self.update(how="noruntime", rc=1, env={"PATH": os.pathsep.join(path)})
                self.assertFalse(self.ran(), "ran from the checkout: " + (self.read(self.marker) if self.ran() else ""))
                self.assertRegex(out, r"CANNOT fast-forward main: .*planted-filter")

    def test_no_path_entry_in_another_folder_of_the_checkout_runs_anything(self):
        """A worktree declared outside the checkout: its git runs nothing of the checkout's, nor the reverse."""
        self.repos("    worktrees:\n      - name: develop\n        path: ../wdev\n",
                   files={".gitattributes": "b filter=planted\n"})
        self.filtered("planted-filter")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.ws, "wdev")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        for branch, folder, moved in (("develop", self.c, w), ("main", w, self.c)):
            with self.subTest(behind=branch):
                self.push({"b": branch + "\n"}, branch=branch)
                self.plant(os.path.join(folder, "bin"), "planted-filter")
                out = self.update(how="noruntime", rc=1,
                                  env={"PATH": os.path.join(folder, "bin") + os.pathsep + self.env["PATH"]})
                self.assertFalse(self.ran(), "ran from the checkout")
                self.assertRegex(out, r"CANNOT fast-forward %s: .*planted-filter" % branch)
                shutil.rmtree(os.path.join(folder, "bin"))
                self.git(moved, "reset", "-q", "--hard")

    def test_the_shim_folder_is_found_three_ways_and_the_rest_keeps_its_order(self):
        mod = load_tool()
        top, home = self.top, self.home
        usual = os.path.join(home, ".local", "share", "mise")
        shims = [os.path.join(usual, "shims"), os.path.join(top, "data", "shims"), os.path.join(top, "named")]
        inside = os.path.join(top, "checkout")
        kept = [os.path.join(usual, "installs", "python", "3", "bin"), "/opt/homebrew/bin", "/usr/bin",
                os.path.join(top, "checkout-beside")]
        for folder in shims + [inside]:
            os.makedirs(folder)
        link = os.path.join(top, "link-to-shims")
        os.symlink(shims[0], link)
        dropped = shims + [link, "", ".", "bin", inside, os.path.join(inside, "bin")]
        env = {"HOME": home, "PATH": os.pathsep.join(kept[:2] + dropped + kept[2:]),
               "MISE_DATA_DIR": os.path.join(top, "data"), "DOTFILES_MISE_SHIMS": shims[2]}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(mod.clean_path([inside]), os.pathsep.join(kept))
            os.environ["PATH"] = shims[0]
            self.assertEqual(mod.clean_path([inside]), "/usr/bin:/bin")


    def test_the_shim_folder_that_mise_is_told_of_is_dropped(self):
        mod = load_tool()
        told = os.path.join(self.top, "told")
        os.mkdir(told)
        env = {"HOME": self.home, "PATH": told + os.pathsep + "/usr/bin", "MISE_SHIMS_DIR": told}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(mod.clean_path([]), "/usr/bin")

    def test_no_path_entry_that_leads_through_the_checkout_is_kept(self):
        """A link inside the checkout can be turned, so where it leads now says nothing."""
        mod = load_tool()
        inside, out = os.path.join(self.top, "checkout"), os.path.join(self.top, "outside")
        for folder in (inside, os.path.join(out, "bin")):
            os.makedirs(folder)

        def link(folder, name, to):
            os.symlink(to, os.path.join(folder, name))
            return os.path.join(folder, name)
        leads_out = link(inside, "leads-out", os.path.join(out, "bin"))
        parent = link(inside, "parent", out)
        dropped = {"a link in it that leads out": leads_out,
                   "a link outside, through that link": link(out, "through", leads_out),
                   "the same, by a relative link": link(out, "relative", "../checkout/leads-out"),
                   "a folder on the way": link(out, "folder", os.path.join(parent, "bin")),
                   "up again from a link in it": os.path.join(parent, "..", "outside", "bin"),
                   "a loop": link(out, "loop", "loop")}
        kept = [link(out, "beside", "bin"), os.path.join(out, "bin")]
        for what, entry in dropped.items():
            with self.subTest(what):
                with unittest.mock.patch.dict(os.environ, {"HOME": self.home,
                                                           "PATH": os.pathsep.join([kept[0], entry, kept[1]])}, clear=True):
                    self.assertEqual(mod.clean_path([inside]), os.pathsep.join(kept))

    def test_ssh_finds_no_shim_through_the_users_shell(self):
        """A real ssh client with a `Match exec` line, which it runs through $SHELL. The shell here puts the
        shims first, as zsh does when ~/.zshenv says so. `ssh -G` reads the config and connects to nothing."""
        client = shutil.which("ssh")
        self.assertTrue(client, "no ssh client here")
        self.repos()
        tip = self.push()
        self.shim(then="exit 0")
        shims, others = self.env["PATH"].split(os.pathsep, 1)
        shell = self.script("a-shell", "PATH='%s':\"$PATH\"\nexport PATH\nexec /bin/sh \"$@\"\n" % shims)
        asked, startup = os.path.join(self.top, "asked"), os.path.join(self.top, "startup.log")
        conf = self.write(os.path.join(self.top, "ssh_config"),
                          "Match exec \"echo asked >> '%s'; shim-only\"\n\tPort 2222\n" % asked, 0o600)
        stand = os.path.join(self.top, "bin", "ssh")
        self.write(stand, "#!/bin/sh\n'%s' -F '%s' -G forge.invalid >/dev/null || exit 1\n"
                   "for name in ZDOTDIR ENV BASH_ENV; do eval \"[ -z \\\"\\${$name+x}\\\" ]\" || echo $name >> '%s'; done\n"
                   "for last; do :; done\neval \"git upload-pack ${last#git-upload-pack }\"\n" % (client, conf, startup),
                   0o755)
        with open(self.globalconfig, "a") as fh:
            fh.write("[core]\n\tsshCommand = %s\n" % stand)
        self.manifest("ssh://forge.invalid" + self.origin)
        env = {"SHELL": shell, "ZDOTDIR": self.home, "ENV": "/dev/null", "BASH_ENV": "/dev/null"}
        # cwd is the fixture's: the shim prints the mise.toml where it starts, which would be this checkout's
        p = subprocess.run([client, "-F", conf, "-G", "forge.invalid"], env=dict(self.env, PATH=others, **env),
                           cwd=self.ws, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(self.shim_read), "the control: ssh started no shim")
        os.unlink(self.shim_read)
        os.unlink(asked)
        self.moved(tip, self.update(how="noruntime", env=env))
        self.assertTrue(os.path.exists(asked), "ssh never ran the line")
        self.assertFalse(os.path.exists(self.shim_read), "ssh started a shim through $SHELL")
        self.assertFalse(os.path.exists(startup), "a variable is set that names a file for a shell to read")

    def test_the_command_for_unfiltered_files_filters_them(self):
        """With a clean that gives back what is unfiltered, git calls the files unchanged. With one that does
        not, it calls them changed. The command must work for both."""
        turned = str.maketrans("abcdefghijklmnopqrstuvwxyz", "nopqrstuvwxyzabcdefghijklm")
        odd = "n 'q' *.x"
        cases = (("tr a-z A-Z", "tr A-Z a-z", str.upper, str),
                 ("tr a-z n-za-m", "tr a-z n-za-m", str, lambda text: text.translate(turned)))
        config = self.read(self.globalconfig)
        for smudge, clean, filtered, stored in cases:
            with self.subTest(smudge):
                for name in ("origin.git", "pusher", "ws/c"):
                    shutil.rmtree(os.path.join(self.top, name), True)
                self.write(self.globalconfig, config + "[filter \"planted\"]\n\tsmudge = shim-only\n\tclean = %s\n" % clean)
                self.shim(then="exec " + smudge)
                self.repos(files={"b": "first\n", "mine": "one\n",
                                  ".gitattributes": "* filter=planted\n.gitattributes -filter\na -filter\nmine -filter\n"})
                tip = self.push({"b": "second\n", odd: "added\n", "a": "two\n"})
                out = self.update(how="noruntime", rc=1)
                wrote = {"b": "second\n", odd: "added\n"}
                for name, text in wrote.items():
                    self.assertEqual(self.read(os.path.join(self.c, name)), stored(text))
                [line] = [ln for ln in out.splitlines() if "a filter did not run" in ln]
                self.assertIn("stay unfiltered, and the next update says `already up to date`", line)
                command = line.partition("since is lost): ")[2]
                self.assertTrue(command, line)
                self.write(os.path.join(self.c, "mine"), "my change\n")
                p = subprocess.run(["/bin/sh", "-c", command], env=self.env, cwd="/", capture_output=True, text=True,
                                   timeout=60)
                self.assertEqual(p.returncode, 0, command + "\n" + p.stderr)
                for name, text in wrote.items():
                    self.assertEqual(self.read(os.path.join(self.c, name)), filtered(text), command)
                self.assertEqual(self.read(os.path.join(self.c, "mine")), "my change\n")
                self.assertEqual((self.head(), self.git(self.c, "status", "--porcelain")), (tip, "M mine"))


class OwnWrites(Fixture):
    """update writes nothing in a checkout itself: what git does not write there, a contained command does."""
    def test_its_own_code_writes_nothing_in_the_checkout(self):
        w = self.with_worktree()
        common = os.path.join(self.c, ".git")
        own = os.path.join(common, "worktrees", "develop")
        for folder in (common, own):
            shutil.rmtree(os.path.join(folder, "logs"))
        self.git(self.c, "config", "branch.develop.fleetrepounpushed", "true")
        config = self.read(os.path.join(common, "config"))
        os.chmod(os.path.join(common, "config"), 0o640)
        before = self.head(), self.head(w)
        self.push(), self.push(branch="develop")
        log = os.path.join(self.top, "audit.log")
        out = self.update(how="noruntime,audit", env={"AUDIT_IN": self.c, "AUDIT_LOG": log})
        # Each write was made.
        self.assertEqual(out.count("fast-forwarded"), 2, out)
        self.assertEqual((self.read(os.path.join(common, "ORIG_HEAD")), self.read(os.path.join(own, "ORIG_HEAD"))),
                         (before[0] + "\n", before[1] + "\n"))
        self.assertTrue(os.path.isfile(os.path.join(common, "logs", "refs", "heads", "main")))
        self.assertTrue(os.path.isfile(os.path.join(own, "logs", "HEAD")))
        self.assertEqual(self.read(os.path.join(common, "config")),
                         "".join(ln for ln in config.splitlines(True) if "fleetrepounpushed" not in ln))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(common, "config")).st_mode), 0o640)
        # None by this process: the log holds the wrapper's own control alone.
        control = os.path.join(self.c, "control")
        self.assertEqual(self.read(log), "os.mkdir %s\nos.rmdir %s\n" % (control, control))

    def levels(self, w):
        common = os.path.join(self.c, ".git")
        own = os.path.join(common, "worktrees", "develop")
        return (("checkout's .git", self.c, common), ("checkout's logs", self.c, common + "/logs"),
                (".git", w, common), ("worktrees", w, common + "/worktrees"), ("its own folder", w, own),
                ("logs", w, own + "/logs"))

    def away(self, path):
        """A copy of PATH outside, with no folder for reflogs in it: what a link at PATH would make update write."""
        to = os.path.join(self.top, "outside", os.path.basename(path))
        shutil.rmtree(os.path.dirname(to), True)
        shutil.copytree(path, to, symlinks=True)
        for base, dirs, _ in os.walk(to):
            if "logs" in dirs:
                shutil.rmtree(os.path.join(base, "logs"))
                dirs.remove("logs")
        if os.path.basename(path) == "logs":
            shutil.rmtree(to)
            os.mkdir(to)
        return to

    def test_a_link_at_any_level_during_the_set_up_is_not_written_through(self):
        w = self.with_worktree()
        self.push(), self.push(branch="develop")
        keep = self.saved()
        for what, tree, path in self.levels(w):
            with self.subTest(what):
                self.restore(keep)
                to = self.away(path)
                before = self.snapshot(os.path.dirname(to))
                out = self.update(how="noruntime,setupswap", rc=1 if not path.endswith("logs") else 0,
                                  env={"SWAP_TREE": tree, "SWAP_PATH": path, "SWAP_TO": to})
                self.assertIn("swapped", out)
                self.assertEqual(self.snapshot(os.path.dirname(to)), before, "written outside:\n" + out)
                if path.endswith("logs"):       # not opened in the set-up, and back when update needs it
                    self.assertEqual(out.count("fast-forwarded"), 2, out)
                else:
                    self.assertRegex(out, r"not updated: .*was changed while update set up")

    def test_a_link_at_any_level_after_the_merge_is_not_written_through(self):
        w = self.with_worktree()
        self.push(), self.push(branch="develop")
        keep = self.saved()
        for what, tree, path in self.levels(w):
            if path.endswith("logs") or tree == self.c:     # git runs again after the checkout's own merge
                continue
            with self.subTest(what):
                self.restore(keep)
                to = self.away(path)
                before = self.snapshot(os.path.dirname(to))
                out = self.update(how="noruntime,mergeswap", rc=1,
                                  env={"SWAP_TREE": tree, "SWAP_PATH": path, "SWAP_TO": to})
                self.assertIn("swapped", out)
                self.assertEqual(self.snapshot(os.path.dirname(to)), before, "written outside:\n" + out)
                self.assertIn("ORIG_HEAD was not written", out)

    def test_a_logs_link_that_stays_is_not_written_through(self):
        """`logs` is missing when update looks, and a link when it makes the folder."""
        w = self.with_worktree()
        self.push(), self.push(branch="develop")
        own = os.path.join(self.c, ".git", "worktrees", "develop")
        keep = self.saved()
        for what, folder in (("checkout", os.path.join(self.c, ".git")), ("worktree", own)):
            with self.subTest(what):
                self.restore(keep)
                path = os.path.join(folder, "logs")
                shutil.rmtree(path)
                to = os.path.join(self.top, "outside-" + what)
                os.mkdir(to)
                # After the last look at the worktree: its .git file is opened once, when all is set up.
                out = self.update(how="noruntime,gitswap", rc=1,
                                  env={"SWAP_PATH": path, "SWAP_TO": to, "SWAP_AFTER": w, "SWAP_AT": "1"})
                self.assertTrue(os.path.islink(path), "the swap never happened:\n" + out)
                self.assertEqual(os.listdir(to), [], out)
                self.assertRegex(out, r"not updated: .*logs.* could not be made")

    def writer(self, way, verb, name, text="", folder=None, root=None):
        st = os.stat(folder or os.path.join(self.root, way))
        p = subprocess.run([sys.executable, "-I", "-c", load_tool().WRITER, root or self.root, way,
                            "%d:%d" % (st.st_dev, st.st_ino), verb, name], input=text, capture_output=True, text=True,
                           timeout=60)
        return p.returncode, p.stderr

    def tree(self):
        self.root = os.path.join(self.top, "root")
        shutil.rmtree(self.root, True)
        self.way = "g/worktrees/w"
        os.makedirs(os.path.join(self.root, self.way))
        return os.path.join(self.root, self.way)

    def test_the_writer_follows_no_link_even_to_the_right_folder(self):
        for level in ("g", "g/worktrees", "g/worktrees/w"):
            with self.subTest(level):
                self.tree()
                path = os.path.join(self.root, level)
                os.rename(path, path + ".away")
                os.symlink(path + ".away", path)
                rc, said = self.writer(self.way, "file", "ORIG_HEAD", "x\n")
                self.assertEqual(rc, 1, said)
                self.assertFalse(os.path.exists(os.path.join(self.root, self.way, "ORIG_HEAD")))
        self.tree()
        link = os.path.join(self.top, "link-to-root")
        os.symlink(self.root, link)
        self.assertEqual(self.writer(self.way, "file", "ORIG_HEAD", "x\n", root=link)[0], 1)
        away = os.path.join(self.top, "away")
        os.mkdir(away)
        os.symlink(away, os.path.join(self.root, self.way, "logs"))
        self.assertEqual(self.writer(self.way, "folders", "logs/refs")[0], 1)
        self.assertEqual(os.listdir(away), [])

    def test_the_writer_writes_only_in_the_folder_that_update_opened(self):
        own = self.tree()
        os.rename(own, own + ".away")
        os.mkdir(own)
        rc, said = self.writer(self.way, "file", "ORIG_HEAD", "x\n", folder=own + ".away")
        self.assertEqual((rc, os.listdir(own), os.listdir(own + ".away")), (1, [], []))
        self.assertIn("no longer the folder that update opened", said)

    def test_the_writer_replaces_a_file_and_never_writes_into_one(self):
        own = self.tree()
        kept = self.write(os.path.join(self.top, "kept"), "kept\n")
        path = os.path.join(own, "ORIG_HEAD")
        for make in (os.symlink, os.link):
            with self.subTest(make.__name__):
                make(kept, path)
                self.assertEqual(self.writer(self.way, "file", "ORIG_HEAD", "x\n"), (0, ""))
                self.assertEqual((self.read(kept), self.read(path), os.path.islink(path)), ("kept\n", "x\n", False))
                os.unlink(path)
        # Another writer's lock stays, and so does a file that changed since it was read.
        self.write(path + ".lock", "")
        self.assertEqual(self.writer(self.way, "file", "ORIG_HEAD", "x\n")[0], 1)
        self.assertEqual(os.listdir(own), ["ORIG_HEAD.lock"])
        os.unlink(path + ".lock")
        self.write(os.path.join(own, "config"), "theirs\n")
        self.assertEqual(self.writer(self.way, "change", "config", "3\noldnew")[0], 1)
        self.assertEqual((os.listdir(own), self.read(os.path.join(own, "config"))), (["config"], "theirs\n"))


class Refused(Fixture):
    def setUp(self):
        super().setUp()
        self.repos()
        self.push()
        self.outside = os.path.join(self.top, "outside")
        os.mkdir(self.outside)

    def refused(self, what):
        before = self.snapshot(self.outside), self.snapshot(self.c)
        out = self.update(rc=1)
        self.assertRegex(out, what)
        self.assertEqual((self.snapshot(self.outside), self.snapshot(self.c)), before)

    def linked(self, name, make=False):
        path = os.path.join(self.c, *([".git"] if name == ".git" else [".git", name]))
        away = os.path.join(self.outside, os.path.basename(name))
        if name == "packed-refs" and not os.path.exists(path):
            self.git(self.c, "pack-refs", "--all")
        if make and not os.path.exists(path):
            self.write(path, "kept\n")
        shutil.move(path, away)
        os.symlink(away, path)
        self.refused(r"p: not updated: .*%s is a symbolic link" % name.replace(".", r"\."))

    def test_dot_git(self):
        self.linked(".git")

    def test_objects(self):
        self.linked("objects")

    def test_refs(self):
        self.linked("refs")

    def test_logs(self):
        self.linked("logs")

    def test_packed_refs(self):
        self.linked("packed-refs")

    def test_head(self):
        self.linked("HEAD")

    def test_index(self):
        self.linked("index")

    def test_fetch_head(self):
        self.linked("FETCH_HEAD", make=True)

    def test_orig_head(self):
        self.linked("ORIG_HEAD", make=True)

    def test_logs_refs(self):
        self.linked("logs/refs")

    def test_logs_head(self):
        self.linked("logs/HEAD")

    def test_shallow_file(self):
        self.linked("shallow", make=True)

    def test_worktrees_folder(self):
        os.mkdir(os.path.join(self.c, ".git", "worktrees"))
        self.linked("worktrees")

    def test_commondir(self):
        self.write(os.path.join(self.c, ".git", "commondir"), self.outside + "\n")
        self.refused("commondir")

    def test_git_file_of_another_repository(self):
        other = os.path.join(self.outside, "other")
        self.git(self.top, "clone", "-q", self.origin, other)
        self.git(other, "worktree", "add", "-q", "--detach", os.path.join(self.outside, "wt"))
        shutil.rmtree(os.path.join(self.c, ".git"))
        shutil.copy(os.path.join(self.outside, "wt", ".git"), os.path.join(self.c, ".git"))
        self.refused("p: not updated: ")

    def test_a_link_on_the_way_to_a_worktree(self):
        away = os.path.join(self.outside, "trees")
        w = os.path.join(away, "w")
        self.git(self.c, "worktree", "add", "-q", "-b", "w", w)
        os.symlink(away, os.path.join(self.c, ".worktrees"))
        self.manifest("file://" + self.origin, "    worktrees:\n      - name: w\n        path: .worktrees/w\n")
        before = self.snapshot(self.outside)
        self.assertRegex(self.update(rc=1), r"\.worktrees/w: not updated: .*\.worktrees is a symbolic link")
        self.assertEqual(self.snapshot(self.outside), before)

    def test_worktree_file_of_another_repository(self):
        other = os.path.join(self.outside, "other")
        self.git(self.top, "clone", "-q", self.origin, other)
        self.git(other, "worktree", "add", "-q", "-b", "w", os.path.join(self.c, ".worktrees", "w"))
        self.manifest("file://" + self.origin, "    worktrees:\n      - name: w\n        path: .worktrees/w\n")
        before = self.snapshot(other)
        out = self.update(rc=1)
        self.assertRegex(out, r"\.worktrees/w.*not a worktree of")
        self.assertEqual(self.snapshot(other), before)


class Shapes(Fixture):
    """The cases that answer as before, from the private folder."""
    def folder_check(self):
        """A global filter that records the private folder's place and mode while git runs from it."""
        seen = os.path.join(self.top, "seen")
        probe = self.script("probe", "d=$(dirname \"$GIT_DIR\")\nprintf '%%s %%s\\n' \"$d\" \"$(stat -c %%a \"$d\" "
                            "2>/dev/null || stat -f %%Lp \"$d\")\" >> '%s'\ncat\n" % seen)
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"probe\"]\n\tsmudge = %s\n" % probe)
        return seen

    def test_private_folder(self):
        seen = self.folder_check()
        self.repos(files={".gitattributes": "b filter=probe\n"})
        tip = self.push({"b": "x\n"})
        self.moved(tip, self.update())
        path, mode = self.read(seen).split()
        self.assertEqual(mode, "700")
        self.assertTrue(os.path.basename(path).startswith("repo-read."), path)
        self.assertFalse(os.path.exists(path), "the private folder was left")
        self.assertEqual(self.git(self.c, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.c, "rev-parse", "HEAD@{1}"), self.git(self.c, "rev-parse", "ORIG_HEAD"))
        self.assertTrue(os.path.getsize(os.path.join(self.c, ".git", "FETCH_HEAD")))

    def test_without_a_runtime_folder(self):
        seen = self.folder_check()
        self.repos(files={".gitattributes": "b filter=probe\n"})
        tip = self.push({"b": "x\n"})
        self.moved(tip, self.update(how="noruntime"))
        state = os.path.join(self.home, ".local", "state", "repo-read")
        path, mode = self.read(seen).split()
        self.assertEqual((os.path.dirname(path), mode), (state, "700"))
        self.assertEqual(stat.S_IMODE(os.stat(state).st_mode), 0o700)
        self.assertEqual(os.listdir(state), [])

    def test_linked_worktree(self):
        self.repos("    worktrees:\n      - name: develop\n        path: .worktrees/develop\n")
        self.git(self.pusher, "branch", "develop")
        self.git(self.pusher, "push", "-q", "origin", "develop")
        w = os.path.join(self.c, ".worktrees", "develop")
        self.git(self.c, "fetch", "-q")
        self.git(self.c, "worktree", "add", "-q", "--track", "-b", "develop", w, "origin/develop")
        main, dev = self.push(), self.push(branch="develop")
        out = self.update()
        self.assertEqual(out.count("fast-forwarded"), 2, out)
        self.assertEqual((self.head(), self.head(w)), (main, dev))
        for where in (self.c, w):
            self.assertEqual(self.git(where, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertIn("merge", self.git(w, "reflog", "-1", "HEAD"))
        self.assertIn("merge", self.git(w, "reflog", "-1", "develop"))
        self.assertNotIn("develop", self.git(self.c, "reflog", "HEAD"))
        self.assertEqual(self.git(w, "rev-parse", "ORIG_HEAD"), self.git(w, "rev-parse", "HEAD@{1}"))

    def test_bare_container(self):
        self.repos()
        self.write(os.path.join(self.ws, "mani.yaml"), "projects:\n  p:\n    path: k/main\n    url: file://%s\n"
                   "    clone: fleet-repo clone p\n" % self.origin)
        k = os.path.join(self.ws, "k")
        self.git(self.top, "clone", "-q", "--bare", self.origin, os.path.join(k, ".git"))
        bare = os.path.join(k, ".git")
        self.git(bare, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        self.git(bare, "fetch", "-q")
        main = os.path.join(k, "main")
        self.git(bare, "worktree", "add", "-q", main, "main")
        self.git(main, "branch", "-u", "origin/main")
        tip = self.push()
        out = self.update()
        self.assertIn("fast-forwarded", out)
        self.assertEqual(self.head(main), tip)

    def test_shallow(self):
        self.repos()
        self.push()
        shutil.rmtree(self.c)
        self.git(self.top, "clone", "-q", "--depth=1", "file://" + self.origin, self.c)
        tip = self.push()
        self.moved(tip, self.update())
        self.assertEqual(self.git(self.c, "rev-parse", "--is-shallow-repository"), "true")
        self.assertEqual(self.git(self.c, "rev-list", "--count", "HEAD"), "2")
        self.git(self.c, "fsck", "--connectivity-only")

    def test_partial_clone_is_held(self):
        self.repos()
        self.git(self.origin, "config", "uploadpack.allowFilter", "true")
        shutil.rmtree(self.c)
        self.git(self.top, "clone", "-q", "--filter=blob:none", "file://" + self.origin, self.c)
        self.push()
        before = self.head(), self.git(self.c, "rev-parse", "origin/main")
        out = self.update()
        self.assertRegex(out, "p: held: .*partial clone")
        self.assertEqual((self.head(), self.git(self.c, "rev-parse", "origin/main")), before)

    def test_sha256(self):
        self.form = "sha256"
        self.repos()
        tip = self.push()
        self.assertEqual(len(tip), 64)
        self.moved(tip, self.update())
        self.assertEqual(self.git(self.c, "status", "--porcelain"), "")

    def test_sparse_and_split_index(self):
        self.repos(files={"in/x": "x\n", "out/y": "y\n"})
        self.git(self.c, "sparse-checkout", "set", "in")
        self.git(self.c, "update-index", "--split-index")
        tip = self.push({"in/x": "x2\n", "out/y": "y2\n"})
        self.moved(tip, self.update())
        self.assertEqual(self.git(self.c, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(os.path.join(self.c, "out")))

    def test_ignored_by_info_exclude(self):
        """A fast-forward replaces an ignored file, as before."""
        self.repos()
        self.write(os.path.join(self.c, ".git", "info", "exclude"), "n\n")
        self.write(os.path.join(self.c, "n"), "local\n")
        tip = self.push({"n": "theirs\n"})
        self.moved(tip, self.update())


class LargeFiles(Fixture):
    def setUp(self):
        super().setUp()
        if not shutil.which("git-lfs"):
            self.skipTest("git-lfs is not installed")
        self.git(self.top, "lfs", "install", "--skip-repo")
        self.url = self.server()
        self.env.update(no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
        with open(self.globalconfig, "a") as fh:
            fh.write("[lfs]\n\tlocksverify = false\n")

    def server(self):
        """A stand-in LFS server on this machine. (git-lfs reaches a `file://` remote by an adapter of its
        own, which does not work from the private folder; a forge is reached as here.)"""
        store = {}

        class Lfs(http.server.BaseHTTPRequestHandler):
            def answer(handler, body):
                handler.send_response(200)
                handler.send_header("Content-Type", "application/vnd.git-lfs+json")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)

            def do_POST(handler):
                asked = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
                base = "http://127.0.0.1:%d/o/" % handler.server.server_address[1]
                handler.answer(json.dumps({"transfer": "basic", "objects": [
                    dict(o, authenticated=True, actions={asked["operation"]: {"href": base + o["oid"]}})
                    for o in asked["objects"]]}).encode())

            def do_PUT(handler):
                store[handler.path] = handler.rfile.read(int(handler.headers["Content-Length"]))
                handler.answer(b"")

            def do_GET(handler):
                handler.answer(store[handler.path])

            def log_message(self, *_a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Lfs)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d" % server.server_address[1]

    def repo(self, attributes):
        self.repos(files={".gitattributes": attributes, ".lfsconfig": "[lfs]\n\turl = %s\n" % self.url})
        self.git(self.pusher, "lfs", "install", "--local")
        self.write(os.path.join(self.pusher, "big.bin"), "first\n")
        self.git(self.pusher, "add", "-A")
        self.git(self.pusher, "commit", "-q", "-m", "big")
        self.git(self.pusher, "push", "-q", "origin", "main")
        shutil.rmtree(self.c)
        self.git(self.top, "clone", "-q", "file://" + self.origin, self.c)
        self.git(self.c, "lfs", "install", "--local")
        url = self.ssh() % self.origin
        self.git(self.c, "remote", "set-url", "origin", url)
        self.manifest(url)

    def test_content_and_planted_transfer(self):
        self.repo("*.bin filter=lfs diff=lfs merge=lfs -text\n# nothing is lockable here\n")
        tip = self.push({"big.bin": "second\n"})
        self.git(self.c, "config", "lfs.customtransfer.planted.path", self.program)
        self.git(self.c, "config", "lfs.standalonetransferagent", "planted")
        keep = self.saved()
        self.git(self.c, "pull", "-q", ok=False)
        self.assertTrue(self.ran(), "the control did not run the marker")
        self.restore(keep)
        self.forget()
        p = self.tool()
        self.assertFalse(self.ran(), "fleet-repo ran the planted program")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.moved(tip, p.stdout)
        self.assertEqual(self.read(os.path.join(self.c, "big.bin")), "second\n")
        oid = hashlib.sha256(b"second\n").hexdigest()
        self.assertTrue(os.path.isfile(os.path.join(self.c, ".git", "lfs", "objects", oid[:2], oid[2:4], oid)))

    def test_lockable_is_held(self):
        self.repo("*.bin filter=lfs diff=lfs merge=lfs -text lockable\n")
        self.push({"big.bin": "second\n"})
        before = self.head()
        out = self.update()
        self.assertRegex(out, "p: held: .*post-(merge|checkout).*lockable")
        self.assertEqual(self.head(), before)

    def test_lockable_with_no_hook_is_updated(self):
        self.repo("*.bin filter=lfs diff=lfs merge=lfs -text lockable\n")
        hooks = os.path.join(self.c, ".git", "hooks")
        for name in os.listdir(hooks):
            if not name.endswith(".sample"):
                os.unlink(os.path.join(hooks, name))
        tip = self.push({"big.bin": "second\n"})
        self.moved(tip, self.update())
        self.assertEqual(self.read(os.path.join(self.c, "big.bin")), "second\n")

    def test_lockable_that_arrives_is_held_before_the_merge(self):
        self.repo("*.bin filter=lfs diff=lfs merge=lfs -text\n")
        self.push({"sub/.gitattributes": "*.dat lockable\n"})
        before = self.head()
        out = self.update()
        self.assertRegex(out, "held: .*lockable")
        self.assertEqual(self.head(), before)


class LargeFilesFromThisMachine(Fixture):
    """Git LFS's adapter for a local remote does not work from the private folder, and a merge that fails in
    it leaves files half written: such a checkout is held."""
    ATTRIBUTES = "*.bin filter=lfs diff=lfs merge=lfs -text\n"

    def setUp(self):
        super().setUp()
        if not shutil.which("git-lfs"):
            self.skipTest("git-lfs is not installed")
        self.git(self.top, "lfs", "install", "--skip-repo")

    def state(self):
        return (self.head(), self.git(self.c, "rev-parse", "origin/main"),
                self.git(self.c, "status", "--porcelain"))

    def test_held_before_the_fetch(self):
        for form in ("file://%s", "%s"):
            with self.subTest(form=form):
                for name in ("origin.git", "pusher", "ws/c"):
                    shutil.rmtree(os.path.join(self.top, name), True)
                self.repos()
                self.git(self.pusher, "lfs", "install", "--local")
                self.push({".gitattributes": self.ATTRIBUTES, "big.bin": "first\n"})
                self.git(self.c, "pull", "-q")
                self.manifest(form % self.origin)
                self.push({"big.bin": "second\n"})
                before = self.state()
                out = self.update()
                self.assertRegex(out, "p: held: Git LFS .*local")
                self.assertEqual(len(out.strip().splitlines()), 1, out)
                self.assertEqual(self.state(), before)

    def test_lfs_that_arrives_is_held_before_the_merge(self):
        self.repos()
        self.git(self.pusher, "lfs", "install", "--local")
        self.push({"sub/.gitattributes": self.ATTRIBUTES, "sub/big.bin": "first\n"})
        before = self.head()
        out = self.update()
        self.assertRegex(out, "held: Git LFS .*local")
        self.assertEqual((self.head(), self.git(self.c, "status", "--porcelain")), (before, ""))


class Husky(Fixture):
    def setUp(self):
        super().setUp()
        self.repos()
        folder = os.path.join(self.c, ".husky", "_")
        for name in ("post-merge", "post-checkout", "reference-transaction", "pre-commit"):
            self.write(os.path.join(folder, name), "#!/bin/sh\nexit 0\n", 0o755)
        self.git(self.c, "config", "core.hooksPath", ".husky/_")

    def test_wrappers_alone_hold_nothing(self):
        self.write(os.path.join(self.c, ".husky", "pre-commit"), "true\n")
        tip = self.push()
        self.moved(tip, self.update())

    def test_a_file_behind_a_wrapper_is_held(self):
        self.write(os.path.join(self.c, ".husky", "post-merge"), "true\n")
        self.push()
        self.assertRegex(self.update(), "p: held: .*post-merge")


class Killed(Fixture):
    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.home, ".local", "state", "repo-read")

    def slow(self, seconds=30):
        """A program that waits, the first time only, and then passes on its input."""
        self.gate = os.path.join(self.top, "gate")
        return self.script("slow", "if [ ! -e '%%s' ]; then touch '%%s'; sleep %d; fi\nexec \"${@:-cat}\"\n"
                           % seconds % (self.gate, self.gate))

    def kill_during(self, group=True):
        p = subprocess.Popen([sys.executable, "-B", self.wrapper, TOOL, "noruntime", "update", "--project", "p"],
                             env=self.env, cwd=self.ws, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        for _ in range(600):
            if os.path.exists(self.gate):
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(self.gate), "the run never reached the slow program")
        # The request runner stops a run that takes too long by its whole process group.
        os.killpg(p.pid, signal.SIGKILL) if group else p.kill()
        p.wait()
        if group:
            self.wait_until_let_go()

    def wait_until_let_go(self, limit=20):
        """Waits until no process of the killed run holds a private folder, by the lock that sweep() takes.
        wait() covers only the run itself: the rest of its group may still be ending, with the descriptor
        open, and sweep() rightly keeps such a folder."""
        end = time.monotonic() + limit
        for name in os.listdir(self.state):
            fd = os.open(os.path.join(self.state, name), os.O_RDONLY)
            try:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() > end:
                            self.fail("waited %s s for the killed run's last process to let go of %s: it still "
                                      "cannot be locked exclusively, as sweep() locks it" % (limit, name))
                        time.sleep(0.05)
            finally:
                os.close(fd)

    def test_during_the_fetch(self):
        slow = self.slow()
        self.repos()
        with open(self.globalconfig, "a") as fh:
            fh.write("[uploadpack]\n\tpackObjectsHook = %s\n" % slow)
        tip = self.push()
        self.kill_during()
        self.assertTrue(os.listdir(self.state), "the killed run left no private folder")
        self.moved(tip, self.update(how="noruntime"))
        self.assertEqual(os.listdir(self.state), [])

    def killed_in_the_merge(self, files):
        """A run killed while a filter writes "b", the merge bringing FILES. git writes them by name, so
        those before "b" are written by then. git's lock is left: (the commit to reach, the lock's path)."""
        slow = self.slow()
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"slow\"]\n\tsmudge = %s\n" % slow)
        self.repos(files={".gitattributes": "b filter=slow\n"})
        tip = self.push(files)
        self.kill_during()
        lock = os.path.join(self.c, ".git", "index.lock")
        # git cannot take its own lock away when it is killed so, and no tool may: the next run stops.
        said = self.update(how="noruntime")
        self.assertIn("index.lock present (%s: " % lock, said)
        self.assertIn("check that no git runs there, then remove it", said)
        self.assertTrue(os.path.exists(lock), "update removed git's lock")
        self.assertEqual(os.listdir(self.state), [])
        return tip, lock

    def test_during_the_merge(self):
        tip, lock = self.killed_in_the_merge({"b": "x\n"})
        os.unlink(lock)
        self.moved(tip, self.update(how="noruntime"))
        self.assertEqual(self.read(os.path.join(self.c, "b")), "x\n")
        self.assertEqual(self.git(self.c, "status", "--porcelain"), "")

    def test_during_the_merge_after_a_file_is_written(self):
        """git leaves the work tree half merged, which looks like someone's own changes: held, not touched."""
        _tip, lock = self.killed_in_the_merge({"a": "two\n", "b": "x\n"})
        before = self.head()
        os.unlink(lock)
        self.assertIn("held: uncommitted changes to tracked files", self.update(how="noruntime"))
        self.assertEqual((self.head(), self.read(os.path.join(self.c, "a"))), (before, "two\n"))

    def test_git_that_outlives_its_run_keeps_its_folder(self):
        slow = self.slow(8)
        with open(self.globalconfig, "a") as fh:
            fh.write("[filter \"slow\"]\n\tsmudge = %s\n" % slow)
        self.repos(files={".gitattributes": "b filter=slow\n"})
        self.push({"b": "x\n"})
        self.kill_during(group=False)
        lock = os.path.join(self.c, ".git", "index.lock")
        self.assertTrue(os.path.exists(lock), "git did not outlive the run")
        self.assertIn("index.lock present", self.update(how="noruntime"))
        self.assertEqual(len(os.listdir(self.state)), 1, "the folder of a running git was swept")
        for _ in range(600):
            if not os.path.exists(lock):
                break
            time.sleep(0.05)
        self.wait_until_let_go()
        self.tool(how="noruntime")
        self.assertEqual(os.listdir(self.state), [])

    def test_only_dead_runs_are_swept(self):
        self.repos()
        self.push()
        dead = subprocess.Popen(["true"])
        dead.wait()
        os.makedirs(self.state, mode=0o700)
        kept = os.path.join(self.state, "repo-read.%d.live" % os.getpid())
        gone = os.path.join(self.state, "repo-read.%d.dead" % dead.pid)
        other = os.path.join(self.state, "something-else")
        for path in (kept, gone, other):
            os.makedirs(os.path.join(path, "git"))
        real = os.path.join(self.c, ".git", "objects")
        os.symlink(real, os.path.join(gone, "git", "objects"))
        before = sorted(os.listdir(real))
        self.update(how="noruntime")
        self.assertEqual(sorted(os.listdir(self.state)), sorted([os.path.basename(kept), "something-else"]))
        self.assertTrue(set(before) <= set(os.listdir(real)), "the sweep followed a link")

    def test_repo_read_sweeps_and_marks_its_folders(self):
        self.repos()
        dead = subprocess.Popen(["true"])
        dead.wait()
        os.makedirs(self.state, mode=0o700)
        os.mkdir(os.path.join(self.state, "repo-read.%d.dead" % dead.pid))
        code = ("import importlib.machinery,importlib.util,os,sys\nsys.dont_write_bytecode=True\n"
                "l=importlib.machinery.SourceFileLoader('r',sys.argv[1])\n"
                "m=importlib.util.module_from_spec(importlib.util.spec_from_loader('r',l))\nl.exec_module(m)\n"
                "m.RUNTIME='/nonexistent'\np=m.private_folder()\nprint(os.path.basename(p).split('.')[1]==str(os.getpid()))\n"
                "os.rmdir(p)\n")
        p = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(BIN, "executable_repo-read")],
                           env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.stdout.strip(), "True", p.stderr)
        self.assertEqual(os.listdir(self.state), [])


if __name__ == "__main__":
    unittest.main()
