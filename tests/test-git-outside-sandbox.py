#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A tool that runs outside the sandbox asks `repo-read` about a repository, and calls git in no other way.

A repository's own config can name a program, which git runs. Every Python tool in bin is read, whatever
its first line calls Python; a shell script is not read, and nor is a template. Each git call of a tool in
OUTSIDE is named in STAYS with the reason it may stay. Any other tool that holds a git call is named in
OTHERS, with who starts it and why its call is safe, or in OPEN where the call is not shown safe; the
output repeats OPEN. A new call fails this test until it is moved to repo-read, or judged and listed. A
call is known by the function it is in and by git's verb."""
import ast
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", "private_dot_local", "bin", "executable_")
SHELLS = ("sh", "bash", "dash", "zsh")
ASKS = "ran no program that a config names, in trials with every such key set"
PLACE = "a placement commits with the owner's hooks and signing, in the handoffs' own checkout only"
SESSION = ASKS + "; a session runs this verb in its own checkout"
# The tools whose calls are judged one by one, with who starts each outside the sandbox.
OUTSIDE = {
    "fleet-canonicals": "the request runner and the snapshot timer, and a person",
    "fleet-canonicals-queue": "fleet-canonicals, the request runner's verbs among them",
    "disk-audit": "its daily timer, and a person",
    "claude-usage-report": "a person, and fleet-readout",
    "apply-status": "the apply's hooks, and a person",
    "claude-project-settings": "an apply, where a private layer wires it, and a person",
    "claude-trust-check": "the request runner",
    "fleet-slot": "the commit hook and the nightly run, through the suites' claim on the cores, and a person",
}
WRAPPERS = ("git_capture", "git_locked_retry")
STAYS = {
    ("fleet-canonicals", "warn_if_worktree", "rev-parse"): ASKS,
    ("fleet-canonicals", "place_rollback", "reset"): PLACE,
    ("fleet-canonicals", "cmd_place", "add"): PLACE,
    ("fleet-canonicals", "cmd_place", "commit"): PLACE,
    ("fleet-canonicals-queue", "repository", "rev-parse"): SESSION,
    ("fleet-canonicals-queue", "event_given", "rev-parse"): SESSION,
    ("fleet-canonicals-queue", "event_given", "config"): SESSION,
    ("fleet-canonicals-queue", "cmd_waits", "rev-parse"): SESSION,
    ("fleet-canonicals-queue", "cmd_waits", "remote"): SESSION,
    ("fleet-canonicals", "git_exe", "git"): "finds the program for the two wrappers, whose calls are judged here",
    ("fleet-canonicals", "git_capture", "?"): "the wrapper: each call of it is judged here",
    ("fleet-canonicals", "git_locked_retry", "?"): "the wrapper: each call of it is judged here",
    ("claude-trust-check", "git_common_dir", "rev-parse"): ASKS,
    ("claude-trust-check", "run", "git"): "looks for git on PATH, and starts nothing",
    ("fleet-slot", "repo_root", "rev-parse"): ASKS,
}
# Every other Python tool in bin that holds a git call: who starts it, and why its call is safe there, by
# that text. A tool that is in no list here fails the test. "A session starts it" is a reason only where the
# tool then runs in that session's sandbox.
OTHERS = {
    "a commit hook or a gate starts it, and the git that runs the hook already read that config":
        "comment-lint commit-msg-lint context-lint doc-lint git-ai-coauthor git-conflict-markers git-large-files "
        "git-lockfile-lint git-staged-run git-toolchain-floor leak-guard lint-tasknames portability-lint "
        "python39-lint suite-map typo-lint us-spelling-lint writing-lint",
    "whoever asks about a repository starts it; it is the program that asks git, from a folder of its own":
        "repo-read",
    "a person or an alias starts it to change a checkout: git must read that checkout's config for that":
        "fleet-repo git-branch-gone",
    "wt's hooks start it, inside the change of checkout that wt is making": "wt-fetch-base",
    "the apply starts it; it clones into new folders beside the skills folder, which no session may write":
        "skill-externals-sync",
    "a person or a session starts it to run the checkout's own gate, hooks or tasks, which runs its code anyway":
        "hook-doctor land loop-time",
    "the nightly timer starts it in a clone that no session is granted; elsewhere it runs the checkout's tasks":
        "verify-task-io",
    "the request runner and sessions start it; only its --check asks git, `ls-files` with core.fsmonitor=false":
        "fleet-decl",
    "a person or a commit hook starts it; `rev-parse` " + ASKS: "prose-lint",
    "a person starts it; `git config --file` reads one file as text, and runs nothing": "sandbox-route-scan",
    "a person starts it; its git is `init` in an empty folder that it makes": "pre-commit-rebuild",
    "a person starts it; its git builds fixtures in a new folder of its own, before a session starts there":
        "claude-context-probe",
}
# Not shown safe: a person can start each at a terminal, outside the sandbox, and its git then reads the
# config of a folder that a session can write. Each leaves this list when it asks repo-read.
OPEN = {
    "its `log`, `ls-files` and `status` read the checkouts of the fleet and its registers": "fleet-readout register",
    "its `status` and `ls-files` read worktrees": "worktree-removable",
    "its clean-up DELETES the worktrees that a record names, and a session can write that record: look at the "
    "folders before you start it": "seam-probe",
    "its call is still open: the apply runs it in clones whose config a session can write": "local-context-sync",
}
# What stays outside and is no Python file of bin, so no call of it is read here.
ELSEWHERE = {
    "wt": "the worktree tool changes a checkout, which is its work",
    "tests/apply-suites.py": "the nightly audit's clone is made fresh in a folder that no session is granted",
}


def interpreter(source):
    """The program that the first line starts, by its name; "" with no `#!` line."""
    first = source.split("\n", 1)[0]
    if not first.startswith("#!"):
        return ""
    words = first[2:].split()
    if words and os.path.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
    return os.path.basename(words[0]) if words else ""


def git_word(value):
    return isinstance(value, str) and (value == "git" or value.endswith("/git"))


def texts(node):
    """The literal text of a command that is written as one string, with each unknown part as `_`."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else "_"
    if isinstance(node, ast.JoinedStr):
        return "".join(texts(v) if isinstance(v, ast.Constant) else "_" for v in node.values)
    if isinstance(node, ast.BinOp):
        return texts(node.left) + (texts(node.right) if isinstance(node.op, ast.Add) else "")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return texts(node.func.value)
    return "_"


def name_of(node):
    """The name that NODE reads or writes: a variable, an attribute, a list's item or a call's function."""
    if isinstance(node, (ast.Subscript, ast.Starred)):
        return name_of(node.value)
    if isinstance(node, ast.Call):
        return name_of(node.func)
    return getattr(node, "id", getattr(node, "attr", ""))


def holds(node, names):
    """Whether the value of NODE can be git's name or path. NAMES are those known to hold it."""
    if isinstance(node, ast.Constant):
        return git_word(node.value)
    if isinstance(node, ast.BoolOp):
        return any(holds(v, names) for v in node.values)
    if isinstance(node, ast.IfExp):
        return holds(node.body, names) or holds(node.orelse, names)
    if isinstance(node, ast.Call) and name_of(node.func) in ("which", "get", "getenv"):
        return any(holds(a, names) for a in node.args)
    return bool(name_of(node)) and name_of(node) in names


def git_names(tree):
    """The names of variables, and of functions, whose value can be git's path."""
    names = set()
    while True:
        before = len(names)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                if holds(node.value, names):
                    names.update(filter(None, map(name_of, getattr(node, "targets", None) or [node.target])))
            elif isinstance(node, ast.Call) and name_of(node.func) == "append" and isinstance(node.func, ast.Attribute):
                if any(holds(a, names) for a in node.args):
                    names.add(name_of(node.func.value))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(isinstance(n, ast.Return) and n.value and holds(n.value, names) for n in ast.walk(node)):
                    names.add(node.name)
                args = node.args.posonlyargs + node.args.args
                pairs = list(zip(reversed(args), reversed(node.args.defaults))) + list(zip(node.args.kwonlyargs, node.args.kw_defaults))
                names.update(a.arg for a, d in pairs if d is not None and holds(d, names))
        if len(names) == before:
            return names


def shell_text(node):
    """The command text of a call that takes one string as a command line, else None."""
    if not isinstance(node, ast.Call) or not node.args:
        return None
    name = name_of(node.func)
    shell = any(k.arg == "shell" and not (isinstance(k.value, ast.Constant) and not k.value.value) for k in node.keywords)
    if shell or name in ("system", "popen", "getoutput", "getstatusoutput"):
        return texts(node.args[0])
    if name == "split" and isinstance(node.func, ast.Attribute):
        if name_of(node.func.value) == "shlex":
            return texts(node.args[0])
    return None


def calls(source):
    """(function, verb) for each git command in SOURCE: a list that starts with git or with a variable that
    holds it, a wrapper's list, or a command line in one string. Any other text "git" has the verb "git"."""
    found, used = [], set()
    tree = ast.parse(source)
    names = git_names(tree)

    def verb(words):
        n = 0
        while n < len(words):
            if words[n] in ("-C", "-c", "--git-dir", "--work-tree"):
                n += 2
            elif words[n] is not None and str(words[n]).startswith("-"):
                n += 1
            else:
                return words[n] or "?"
        return "?"

    def values(items):
        return [i.value if isinstance(i, ast.Constant) else None for i in items]

    def walk(node, where):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            where = node.name
        if isinstance(node, ast.Call) and name_of(node.func) in WRAPPERS and node.args:
            arg = node.args[0]
            while isinstance(arg, ast.BinOp):
                arg = arg.left
            found.append((where, verb(values(arg.elts)) if isinstance(arg, (ast.List, ast.Tuple)) else "?"))
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and isinstance(getattr(node, "ctx", None), ast.Load):
            first = node.elts[0]
            if holds(first, names) and (len(node.elts) > 1 or not isinstance(first, ast.Constant)):
                used.add(id(first))
                found.append((where, verb(values(node.elts[1:]))))
        line = shell_text(node)
        if line is not None:
            for hit in re.finditer(r"(?:^|[;&|(\n])\s*(?:\S*/)?git(?=\s|$)([^;&|)\n]*)", line):
                used.add(id(node.args[0]))
                found.append((where, verb(hit.group(1).split())))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in used and (
                node.value == "git" or node.value.startswith("git -") or node.value.endswith("bin/git")):
            found.append((where, "git"))
        for child in ast.iter_child_nodes(node):
            walk(child, where)
    walk(tree, "")
    return found


def read(path):
    """The calls of the tool at PATH: None for a shell script; SyntaxError for what is neither."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        source = fh.read()
    return None if interpreter(source) in SHELLS else calls(source)


def unlisted(tool, source):
    return [(tool, f, v) for f, v in calls(source) if (tool, f, v) not in STAYS]


def check_itself():
    """Each way to write a call is seen, with its verb, and a text that only names git is no call."""
    seen = (
        ('def f():\n    run(["git", "-C", d, "log"])', "log"),
        ('def f():\n    git_capture(["-C", d, "log"] + x)', "log"),
        ('def f():\n    p = "git"', "git"),
        ('def f():\n    sh("git -C x log")', "git"),
        ('def f():\n    os.system("git log")', "log"),
        ('def f():\n    os.system(f"cd {d} && /usr/bin/git -C {d} status")', "status"),
        ('def f():\n    subprocess.run("git log -1 " + ref, shell=True)', "log"),
        ('def f():\n    subprocess.check_output("git -C %s diff" % d, shell=True)', "diff"),
        ('def f():\n    subprocess.run(shlex.split("git ls-files -z"))', "ls-files"),
        ('GIT = "git"\ndef f():\n    run([GIT, "log"])', "log"),
        ('GIT = shutil.which("git") or "git"\ndef f():\n    run([GIT, "-C", d, "status"])', "status"),
        ('def g():\n    return which("git")\ndef f():\n    run([g(), "show"])', "show"),
        ('def f(git="git"):\n    run([git, "add", p])', "add"),
        ('class C:\n    def f(self):\n        self.git = "/usr/bin/git"\n        run([self.git] + args)', "?"),
    )
    for source, verb in seen:
        assert ("f", verb) in calls(source), "not seen: %r gives %r" % (source, calls(source))
    for source in ('def f():\n    os.system("echo git")', 'def f():\n    run(shlex.split("ls git"))',
                   'def f():\n    say("git log failed")', 'def f(x):\n    run([x, "log"])'):
        assert not calls(source), "no call, yet found: %r %r" % (source, calls(source))
    for line, name in (("#!/usr/bin/env -S uv run --script", "uv"), ("#!/usr/bin/python3 -I", "python3"),
                       ("#!/bin/sh", "sh"), ("#!/usr/bin/env bash", "bash"), ('"""x"""', "")):
        assert interpreter(line) == name, line


def main():
    check_itself()
    bad, seen, found = [], set(), {}
    for path in sorted(glob.glob(BIN + "*")):
        name = os.path.basename(path)[len("executable_"):]
        try:
            got = read(path)
        except SyntaxError as e:
            bad.append("%s is neither a shell script by its first line nor Python: %s" % (name, e.msg))
            continue
        if got is not None:
            found[name] = got
    listed = [name for group in (OTHERS, OPEN) for names in group.values() for name in names.split()]
    judged = set(OUTSIDE) | set(listed)
    for name, got in found.items():
        if name in OUTSIDE:
            bad += ["%s: %s calls git %s. Ask repo-read, or list the call in STAYS with its reason." % (name, f, v)
                    for f, v in got if (name, f, v) not in STAYS]
            seen |= {(name, f, v) for f, v in got}
        elif got and name not in judged:
            bad.append("%s calls git and is in no list: %s" % (name, ", ".join(sorted({"%s %s" % c for c in got}))))
    stale = [k for k in STAYS if k not in seen]
    stale += [name for name in listed if not found.get(name)]
    stale += [name for name in OUTSIDE if name not in found]
    stale += [p for p in ELSEWHERE if "/" in p and not os.path.isfile(os.path.join(HERE, "..", p))]
    for line in bad:
        print("FAIL " + line)
    for why, names in OPEN.items():
        print("open: %s: %s" % (names, why))
    for key in stale:
        print("FAIL a call that is listed is gone: %s" % (key,))
    print("%s; %d Python tools read, shell scripts and templates are not read"
          % ("failed" if bad or stale else "%d calls outside the sandbox, all listed" % len(seen), len(found)))
    return 1 if bad or stale else 0


if __name__ == "__main__":
    sys.exit(main())
