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
call of a tool in OUTSIDE is known by the function it is in and by git's verb. HELD has the verbs of each
tool in OTHERS and OPEN, one for each git command in its source and one for each call of a function of the
tool that hands its arguments to git, so a call added to such a tool fails too.

What it does not see: a command held in a variable and run from there as one string, `"git log".split()`,
`sh -c`, and git behind another program (`wt`, `mise`, `make`). It reads no shell script and no template.
A call moved or replaced inside one tool passes where the tool's verbs stay the same, and a verb that it
cannot read is "?" or "git", which any other such call can take the place of."""
import ast
import glob
import os
import re
import sys
from source_dir import source_path  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", source_path("private_dot_local"), "bin", "executable_")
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
    "git-snapshot": "a hook, before a command that discards work, and a person",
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
    ("git-snapshot", "run", "git"):
        "names git only to word a failure; its calls go through repo-read's runner, from a folder of the "
        "program's own, but for reads that run nothing and, in reftable storage, one `update-ref` with every "
        "hook off",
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
    "a person or a session starts it; its own git reads folders, refs and the worktree list, with no lazy "
    "fetch, and whatever could start a program it asks repo-read": "worktree-removable",
    "a person or an alias starts it to change a checkout: git must read that checkout's config for that":
        "git-branch-gone",
    "wt's hooks start it, inside the change of checkout that wt is making": "wt-fetch-base",
    "the apply starts it; it clones into new folders beside the skills folder, which no session may write":
        "skill-externals-sync",
    "a person or a session starts it to run the checkout's own gate, hooks or tasks, which runs its code anyway":
        "land loop-time",
    "a person starts it, and wt's hooks, to run a checkout's own hooks, which runs its code anyway; the shell "
    "starts `check --path --on-entry` in any folder, which first reads the config and goes on only where it "
    "names no program, with no hook of the folder's hooks folder; a config changed during the check is still "
    "a way in": "hook-doctor",
    "the nightly timer starts it in a clone that no session is granted; elsewhere it runs the checkout's tasks":
        "verify-task-io",
    "the request runner and sessions start it; only its --check asks git, `ls-files` with core.fsmonitor=false":
        "fleet-decl",
    "a person or a commit hook starts it; `rev-parse` " + ASKS: "prose-lint",
    "a person starts it; it asks chezmoi-overlay for the layer's top, by a `rev-parse`, which " + ASKS: "image-bump",
    "a person starts it; `git config --file` reads one file as text, and runs nothing": "sandbox-route-scan",
    "a person starts it; its git is `init` in an empty folder that it makes": "pre-commit-rebuild",
    "a person starts it; its git builds fixtures in a new folder of its own, before a session starts there":
        "claude-context-probe",
}
# Not shown safe: each can start outside the sandbox, by a person at a terminal or as its reason says, and
# its git then reads the config of a folder that a session can write. Each leaves this list when it asks
# repo-read.
OPEN = {
    # `update`, which the request runner starts, is closed: its git runs from a private folder
    # (test-fleet-repo-update.py), and `git()` refuses a call of it from anywhere else.
    "a person starts its `clone` and `check`, whose git reads the checkout's config; its `update` is closed, "
    "and asks git only from a private folder of its own": "fleet-repo",
    "its `log`, `ls-files` and `status` read the checkouts of the fleet and its registers": "fleet-readout register",
    "it makes and reads git repositories in its fixture folder, which its sessions write, and `claude` and `wt` "
    "run git there too": "seam-probe",
}
# The git calls of each tool in OTHERS and OPEN, as their verbs (held_calls). A change here is a new
# judgement of the tool: read the call, and see that the reason above still holds for it.
HELD = {
    "claude-context-probe": "git git",
    "comment-lint": "? diff ls-files rev-parse show",
    "commit-msg-lint": "config",
    "context-lint": "ls-files rev-parse rev-parse",
    "doc-lint": "? diff diff diff diff ls-files rev-parse rev-parse rev-parse rev-parse show show show show",
    "fleet-decl": "git git ls-files",
    "fleet-readout":
        "config for-each-ref for-each-ref git git git git git git refs/heads refs/remotes/origin remote "
        "rev-parse rev-parse rev-parse rev-parse",
    "fleet-repo":
        "? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? ? branch branch branch branch branch check-attr clone clone "
        "config config config config config config config config config config config diff-tree fetch fetch fetch "
        "for-each-ref for-each-ref git git ls-remote ls-remote ls-remote merge remote remote rev-list rev-parse rev-parse rev-parse rev-parse rev-parse "
        "rev-parse rev-parse status symbolic-ref update-ref update-ref worktree worktree worktree worktree",
    "git-ai-coauthor": "config git interpret-trailers",
    "git-branch-gone":
        "? ? check-attr config config config diff-tree fetch ls-remote ls-remote merge-base merge-base "
        "merge-tree push remote remote remote rev-parse rev-parse rev-parse rev-parse rev-parse update-ref",
    "git-conflict-markers": "? ? cat-file diff hash-object log rev-list",
    "git-large-files": "? cat-file diff ls-tree rev-parse rev-parse",
    "git-lockfile-lint": "? cat-file cat-file cat-file diff ls-files rev-parse rev-parse",
    "git-staged-run":
        "? ? ? ? ? ? ? ? ? ? ? apply config fast-import git git git ls-files rev-parse rev-parse rev-parse "
        "rev-parse rev-parse rev-parse symbolic-ref update-ref",
    "git-toolchain-floor": "? diff grep ls-files rev-parse show",
    "hook-doctor":
        "? ? ? ? ? ? config config config config git git git git ls-files rev-parse rev-parse update-index "
        "worktree write-tree",
    "land":
        "? ? config config merge merge merge-base merge-base rev-parse rev-parse rev-parse "
        "status symbolic-ref update-ref",
    "leak-guard":
        # "?" is read_diff's `diff --cached` or `diff-tree`, with no external diff and no textconv. One
        # rev-parse asks where MERGE_HEAD is, and runs nothing
        "? cat-file cat-file cat-file cat-file cat-file config config diff git git git log ls-files "
        "ls-remote ls-remote ls-tree rev-list rev-parse rev-parse rev-parse",
    "image-bump": "git",
    "lint-tasknames": "? diff rev-parse rev-parse rev-parse",
    "loop-time": "? archive rev-parse rev-parse rev-parse status status",
    "portability-lint": "ls-files",
    "pre-commit-rebuild": "git init",
    "prose-lint": "rev-parse",
    "python39-lint": "ls-files",
    "register":
        "? add check-ignore log ls-files ls-files ls-files ls-files ls-files remote rev-parse rev-parse "
        "status",
    # One "worktree" is no call: the command that a refusal tells a person to run.
    "repo-read":
        "./ ? ? ? ? cat-file cat-file cat-file cat-file check-ignore config config diff diff for-each-ref for-each-ref git "
        "git init log log log log log log log ls-files ls-files ls-files ls-files ls-tree rev-list rev-list rev-parse rev-parse "
        "rev-parse status symbolic-ref symbolic-ref worktree "
        "worktree",
    "sandbox-route-scan": "config",
    "seam-probe":
        "? ? ? ? ? ? ? ? agents check config git log rev-parse rev-parse rm rm rm stop stop worktree worktree",
    "skill-externals-sync": "clone git rev-parse",
    "suite-map": "rev-parse",
    "typo-lint": "diff rev-parse rev-parse",
    "us-spelling-lint": "? config diff diff diff ls-files rev-parse rev-parse rev-parse show",
    "verify-task-io": "check-ignore ls-files rev-parse update-index",
    "worktree-removable": "? for-each-ref for-each-ref for-each-ref git rev-parse rev-parse rev-parse symbolic-ref worktree",
    "writing-lint": "? diff rev-parse rev-parse show",
    "wt-fetch-base":
        "+refs/heads/%s:refs/remotes/%s/%s ? ? ? config git git log ls-remote reset rev-list rev-parse "
        "rev-parse rev-parse show-ref status symbolic-ref",
}
# What stays outside and is no Python file of bin, so no call of it is read here.
ELSEWHERE = {
    "wt": "the worktree tool changes a checkout, which is its work",
    "tests/apply-suites.py": "the nightly audit's clone is made fresh in a folder that no session is granted, from a "
                             "repository of the run's own that borrows the checkout's objects; the checkout itself "
                             "is asked only `rev-parse` and `config`, both through one guarded function, and that "
                             + ASKS,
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


def spliced(node, params):
    """The names of PARAMS whose items NODE puts into a list, as `*x`, `+ x` or `list(x)`."""
    got = set()
    for n in ast.walk(node):
        parts = [n.value] if isinstance(n, ast.Starred) else \
            [n.left, n.right] if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) else []
        for part in parts:
            if isinstance(part, ast.Call) and name_of(part.func) in ("list", "tuple") and part.args:
                part = part.args[0]
            if isinstance(part, ast.Name) and part.id in params:
                got.add(part.id)
    return got


def other_program(function, first, names):
    """Whether FIRST is a name that FUNCTION itself gives only to another program than git."""
    given = [n.value for n in ast.walk(function) if isinstance(n, ast.Assign) and isinstance(first, ast.Name)
             and any(name_of(t) == first.id for t in n.targets)]
    return bool(given) and not any(holds(v, names) for v in given)


def wrappers(tree):
    """{name: whether it is a method} of each function in TREE that hands its arguments to git, straight or
    through another such function."""
    names, found = git_names(tree), {}
    methods = {f for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for f in c.body}
    functions = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    while True:
        before = len(found)
        for f in functions:
            every = f.args.posonlyargs + f.args.args + [f.args.vararg]
            params = {a.arg for a in every if a} - {"self"}
            for node in ast.walk(f):
                git_list = isinstance(node, (ast.List, ast.Tuple)) and node.elts and holds(node.elts[0], names) \
                    and not other_program(f, node.elts[0], names)
                if git_list:
                    # The whole sum that the list starts.
                    whole = next((b for b in ast.walk(f) if isinstance(b, ast.BinOp) and node in ast.walk(b)), node)
                    if spliced(whole, params):
                        found[f.name] = f in methods
                elif isinstance(node, ast.Call) and calls_one(node, found) and node.args:
                    first = node.args[0]
                    if spliced(first, params) or (isinstance(first, ast.Call) and name_of(first.func) == "list"
                                                  and first.args and name_of(first.args[0]) in params):
                        found[f.name] = f in methods
        if len(found) == before:
            return found


def calls_one(node, found):
    """Whether NODE calls one of the functions in FOUND: by its name, or a method on an object."""
    f = node.func
    if isinstance(f, ast.Name):
        return f.id in found and not found[f.id]
    return isinstance(f, ast.Attribute) and found.get(f.attr, False) and name_of(f.value) not in ("subprocess", "sp")


def held_calls(source):
    """The verbs, sorted and joined, of each git command in SOURCE and of each call of a function there that
    hands its arguments to git."""
    tree = ast.parse(source)
    got = [v for _f, v in calls(source)]
    found = wrappers(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and calls_one(node, found):
            words = []
            for arg in node.args:
                while isinstance(arg, ast.BinOp):
                    arg = arg.left
                items = arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg]
                words += [i.value if isinstance(i, ast.Constant) and isinstance(i.value, str) else None for i in items]
            n, verb = 0, "?"
            while n < len(words):
                if words[n] in ("-C", "-c", "--git-dir", "--work-tree"):
                    n += 2
                elif words[n] is None or words[n].startswith("-"):
                    n += 1
                else:
                    verb = words[n]
                    break
            got.append(verb)
    return " ".join(sorted(got))


def changed_calls(found, held):
    """A line for each tool in HELD whose calls in FOUND are not the ones that HELD lists for it."""
    bad = []
    for name, verbs in sorted(held.items()):
        got = found.get(name)
        if got and got != verbs:
            bad.append("%s: its git calls are now \"%s\", and HELD lists \"%s\". Ask repo-read, or judge the call "
                       "and list it." % (name, got, verbs))
    return bad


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
    # A call added to a listed tool is seen, in each shape that the tools use.
    for tool in ('def f():\n    run(["git", "status"])\n',
                 'def git(*a):\n    run(["git", *a])\ndef f(d):\n    git("-C", d, "log")\n',
                 'def git(cwd, *a):\n    run(["git", *a], cwd)\ndef f(d):\n    git(d, "log")\n',
                 'def git(args):\n    run(["git"] + list(args))\ndef f():\n    git(["log"])\n',
                 'G = "git"\nclass R:\n    def run(self, args):\n        subprocess.run([G] + args)\n'
                 '    def git(self, *a):\n        self.run(list(a))\ndef f(r):\n    r.git("log")\n'):
        more = tool + tool[tool.index("def f"):].replace("def f", "def g")
        assert changed_calls({"tool": held_calls(more)}, {"tool": held_calls(tool)}), "not seen: %r" % tool
        assert not changed_calls({"tool": held_calls(tool)}, {"tool": held_calls(tool)}), tool
    assert held_calls('def git(*a):\n    run(["git", *a])\ndef f(d):\n    git("-C", d, "log")\n') == "? log"
    assert not wrappers(ast.parse('G = shutil.which("git")\nX = 1\ndef f(*a):\n    G = which("x")\n    run([G, *a])\n'))
    assert not wrappers(ast.parse('def f(d):\n    subprocess.run(["git", "-C", d, "log"])\n'))


def main():
    check_itself()
    bad, seen, found, held = [], set(), {}, {}
    for path in sorted(glob.glob(BIN + "*")):
        name = os.path.basename(path)[len("executable_"):]
        try:
            got = read(path)
        except SyntaxError as e:
            bad.append("%s is neither a shell script by its first line nor Python: %s" % (name, e.msg))
            continue
        if got is not None:
            found[name] = got
            if name in HELD:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    held[name] = held_calls(fh.read())
    listed = [name for group in (OTHERS, OPEN) for names in group.values() for name in names.split()]
    judged = set(OUTSIDE) | set(listed)
    for name, got in found.items():
        if name in OUTSIDE:
            bad += ["%s: %s calls git %s. Ask repo-read, or list the call in STAYS with its reason." % (name, f, v)
                    for f, v in got if (name, f, v) not in STAYS]
            seen |= {(name, f, v) for f, v in got}
        elif got and name not in judged:
            bad.append("%s calls git and is in no list: %s" % (name, ", ".join(sorted({"%s %s" % c for c in got}))))
    bad += changed_calls(held, HELD)
    bad += ["%s is in OTHERS or OPEN, and HELD has no calls for it" % n for n in listed if n not in HELD]
    stale = [k for k in STAYS if k not in seen]
    stale += [name for name in HELD if name not in listed]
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
