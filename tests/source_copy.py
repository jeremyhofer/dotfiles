"""A copy of the source checkout for a suite to point chezmoi at, free of sandbox placeholders.

While any sandboxed command of a Claude Code session runs, the sandbox puts placeholders at its
protected names (.bashrc, .gitconfig, .mcp.json, a .vscode folder and others) in the directory the
session started in, and removes them when the command ends. chezmoi that lists a checkout in which a
session started can see a placeholder and find it gone by the time it reads it ("lstat ...: no such
file or directory"), so a suite that gives chezmoi the live checkout as its source depends on what
another session is running. A suite asks `chezmoi_source(ROOT, __file__)` instead: one copy per
process, of the tracked and the untracked-but-not-ignored files (uncommitted edits are still tested),
taken without the placeholders, and removed when the process exits. A placeholder that vanishes while
the copy is made is skipped, not an error.

THE COPY HOLDS ONLY WHAT THE SUITE DECLARES: of those files, the ones tests/coverage.map gives the
calling suite (its own lines, its `tree` lines, the core, and itself), which are what its Nx target
hashes. A file the suite needs and does not declare is absent, so the suite fails at once instead of
replaying an old pass after an edit to it. Where chezmoi takes an absent file without an error
(.chezmoidata, .chezmoiignore, .chezmoiremove, .chezmoiexternal), a suite whose verdict depends on one
declares it, or passes without it. The runner gives each suite its globs in DOTFILES_SUITE_INPUTS
(tools/nx/suites.js); a suite run by hand asks the plugin for them, which needs node.

A shell suite runs `python3 tests/source_copy.py SUITE ROOT DEST` for the same copy in a folder of
its own.

A suite still reads a file of the checkout by its own path (a template it pipes in, a tool it runs).
Only the directory chezmoi lists, its `--source`, must be the copy. The copy leaves out `.git` (it is
not listed), so a rendering that asks chezmoi for a git fact about its source is not covered.

The placeholder rule is the one `land` applies to an untracked file (home/private_dot_local/bin/executable_land):
a character or block device, or an empty regular file with no write bit whose name is on the fixed
list of the sandbox's protected names. Keep the two lists the same
(tests/test-source-copy.py checks it).
"""
import atexit
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

# The names a Claude Code sandbox masks, as a path ending (the sandbox masks the folders between the
# session's start and its current one too, so a name can sit at any depth). The same list as land's.
PLACEHOLDER_NAMES = (".bashrc", ".bash_profile", ".zshrc", ".zprofile", ".profile", ".gitconfig",
                     ".gitmodules", ".ripgreprc", ".mcp.json", ".claude/settings.json",
                     ".claude/settings.local.json", ".idea", ".vscode",
                     ".claude/agents", ".claude/commands", ".claude/hooks", ".claude/launch.json",
                     ".claude/loop.md", ".claude/output-styles", ".claude/routines",
                     ".claude/scheduled_tasks.json", ".claude/skills", ".claude/workflows")


def placeholder(root, rel):
    """Is REL (a path relative to ROOT) a sandbox placeholder? True for a device file of any name,
    or an empty regular file with no write bit for anyone and a name on PLACEHOLDER_NAMES. A path
    that is gone is not one: the caller decides what a vanished file means."""
    try:
        st = os.lstat(os.path.join(root, rel))
    except OSError:
        return False
    if stat.S_ISCHR(st.st_mode) or stat.S_ISBLK(st.st_mode):
        return True
    if not any(rel == p or rel.endswith("/" + p) for p in PLACEHOLDER_NAMES):
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == 0 and not st.st_mode & 0o222


def listed(root):
    """The paths of ROOT's working tree that are tracked, or untracked and not ignored, relative to
    ROOT, in git's order. A tracked file deleted in the working tree is still listed; the copy skips it."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                          "--exclude-standard"], capture_output=True, check=True).stdout
    return sorted(set(p for p in out.decode().split("\0") if p))


# The runner's variable: the suite's file name, then its globs, separated by spaces.
INPUTS_ENV = "DOTFILES_SUITE_INPUTS"


def declared(root, suite):
    """The globs coverage.map gives SUITE (a suite file's name or path): from the runner's variable
    where it is this suite's, else from ROOT's map through the Nx plugin."""
    name = Path(suite).name
    given = os.environ.get(INPUTS_ENV, "").split()
    if given[:1] == [name]:
        return given[1:]
    out = subprocess.run(["node", str(Path(root) / "tools" / "nx" / "suites.js"), "--inputs", str(root)],
                         capture_output=True, text=True, check=True).stdout
    project = "suite-" + re.sub(r"^test-|\.(sh|py)$", "", name)
    head = "{workspaceRoot}/"
    return [i[len(head):] for i in json.loads(out)[project] if isinstance(i, str) and i.startswith(head)]


def matcher(globs):
    """A predicate over relative paths, in the map's dialect (tools/nx/suites.js, globToRegExp): `*`
    any run but `/`, `**` any run, `?` one character but `/`."""
    parts = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
    patterns = [re.compile("".join(parts.get(t, re.escape(t)) for t in re.split(r"(\*\*|\*|\?)", g)))
                for g in globs]
    return lambda rel: any(p.fullmatch(rel) for p in patterns)


def copy_source(root, dest, globs=None):
    """Copy ROOT's listed files to DEST, only those GLOBS match where given, leaving out placeholders
    and anything that vanishes while the copy is made. Returns DEST. Symbolic links are copied as
    links."""
    root, dest = Path(root), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    wanted = None if globs is None else matcher(globs)
    for rel in listed(root):
        if (wanted and not wanted(rel)) or placeholder(root, rel):
            continue
        src, dst = root / rel, dest / rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)
        except OSError:
            # A file deleted since the listing, or a placeholder the sandbox mounted or removed
            # between the check and the read. A file that is there and no placeholder is an error.
            if placeholder(root, rel) or not os.path.lexists(src):
                continue
            raise
    if (root / ".chezmoiroot").is_file() and not (dest / ".chezmoiroot").is_file():
        raise RuntimeError(f"the copy of {root} has no .chezmoiroot, so chezmoi would read another folder of it: "
                           "tests/coverage.map names that file as core")
    return dest


_copies = {}


def chezmoi_source(root, suite):
    """The one copy of ROOT for SUITE in this process, made on first use under $TMPDIR and removed at
    exit."""
    key = (str(Path(root).resolve()), Path(suite).name)
    if key not in _copies:
        tmp = Path(tempfile.mkdtemp(prefix="source-copy-"))
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        _copies[key] = copy_source(root, tmp / "source", declared(root, suite))
    return _copies[key]


if __name__ == "__main__":
    # `python3 source_copy.py SUITE ROOT DEST`: the copy for a shell suite, which has no process of its
    # own to remove one at exit. DEST is the caller's, under its own temporary folder, and it removes it.
    import sys
    if len(sys.argv) != 4 or not Path(sys.argv[2]).is_dir():
        print("usage: source_copy.py SUITE ROOT DEST   (ROOT must be a directory)", file=sys.stderr)
        sys.exit(2)
    copy_source(sys.argv[2], sys.argv[3], declared(sys.argv[2], sys.argv[1]))
