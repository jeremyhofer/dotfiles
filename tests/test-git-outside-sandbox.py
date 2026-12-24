#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A tool that runs outside the sandbox asks `repo-read` about a repository, and calls git in no other way.

A repository's own config can name a program, which git runs. So each git call in the tools of OUTSIDE is
named in STAYS with the reason it may stay. A new call fails this test until it is moved to repo-read, or
judged and listed. A call is known by the function it is in and by git's verb."""
import ast
import glob
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
BIN = os.path.join(HERE, "..", "private_dot_local", "bin", "executable_")
ASKS = "ran no program that a config names, in trials with every such key set"
PLACE = "a placement commits with the owner's hooks and signing, in the handoffs' own checkout only"
SESSION = ASKS + "; a session runs this verb in its own checkout"
OUTSIDE = ("fleet-canonicals", "fleet-canonicals-queue", "disk-audit", "claude-usage-report", "apply-status")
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
}
# Every other Python tool in bin that holds a git call, by why it needs no repo-read. A tool that is in no
# list here fails the test: say where it runs. Shell scripts are not read.
OTHERS = {
    "it is the program that asks git": "repo-read",
    "clone, fetch, checkout and merge change a checkout, which is this tool's work": "fleet-repo skill-externals-sync",
    "its git runs only in its form check, which no timer and no runner asks for": "fleet-decl",
    "a commit hook or a gate: git itself already trusted that config":
        "comment-lint commit-msg-lint context-lint doc-lint git-ai-coauthor git-conflict-markers git-large-files "
        "git-lockfile-lint git-staged-run git-toolchain-floor hook-doctor leak-guard lint-tasknames portability-lint "
        "pre-commit-rebuild python39-lint register suite-map typo-lint us-spelling-lint writing-lint",
    "only a person or a session starts it":
        "claude-context-probe claude-project-settings claude-trust-check fleet-readout local-context-sync "
        "sandbox-route-scan worktree-removable wt-fetch-base",
}
# What stays outside and is no Python file of bin, so no call of it is read here.
ELSEWHERE = {
    "wt": "the worktree tool changes a checkout, which is its work",
    "tests/apply-suites.py": "the nightly audit's clone is made fresh in a folder that no session is granted",
}


def calls(source):
    """(function, verb) for each git command in SOURCE: a list that starts with "git", or a wrapper's list.
    Any other text "git" is reported with the verb "git"."""
    found, used = [], set()

    def verb(items):
        words = [i.value if isinstance(i, ast.Constant) else None for i in items]
        n = 0
        while n < len(words):
            if words[n] in ("-C", "-c", "--git-dir", "--work-tree"):
                n += 2
            elif words[n] is not None and str(words[n]).startswith("-"):
                n += 1
            else:
                return words[n] or "?"
        return "?"

    def walk(node, where):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            where = node.name
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in WRAPPERS and node.args:
            arg = node.args[0]
            while isinstance(arg, ast.BinOp):
                arg = arg.left
            found.append((where, verb(arg.elts) if isinstance(arg, (ast.List, ast.Tuple)) else "?"))
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            first = node.elts[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and (
                    first.value == "git" or first.value.endswith("/git")) and len(node.elts) > 1:
                used.add(id(first))
                found.append((where, verb(node.elts[1:])))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in used and (
                node.value == "git" or node.value.startswith("git -") or node.value.endswith("bin/git")):
            found.append((where, "git"))
        for child in ast.iter_child_nodes(node):
            walk(child, where)
    walk(ast.parse(source), "")
    return found


def unlisted(tool, source):
    return [(tool, f, v) for f, v in calls(source) if (tool, f, v) not in STAYS]


def main():
    bad, seen = [], set()
    for tool in OUTSIDE:
        with open(BIN + tool, encoding="utf-8") as fh:
            source = fh.read()
        bad += unlisted(tool, source)
        seen |= {(tool, f, v) for f, v in calls(source)}
    judged = set(OUTSIDE).union(*(names.split() for names in OTHERS.values()))
    for path in sorted(glob.glob(BIN + "*")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            source = fh.read()
        name = os.path.basename(path)[len("executable_"):]
        if "python" in source.split("\n", 1)[0] and name not in judged and calls(source):
            bad.append((name, "a tool in no list", "?"))
    stale = [k for k in STAYS if k not in seen]
    stale += [p for p in ELSEWHERE if "/" in p and not os.path.isfile(os.path.join(HERE, "..", p))]
    # The check itself: each way to write a call is seen.
    for text in ('def f():\n    run(["git", "-C", d, "log"])', 'def f():\n    git_capture(["-C", d, "log"] + x)',
                 'def f():\n    p = "git"', 'def f():\n    sh("git -C x log")'):
        assert unlisted("disk-audit", text), text
    for tool, function, verb in bad:
        print("FAIL %s: %s calls git %s. Ask repo-read, or list the call in STAYS with its reason." % (tool, function, verb))
    for key in stale:
        print("FAIL a call that is listed is gone: %s" % (key,))
    print("%d calls outside the sandbox, all listed" % len(seen) if not bad and not stale else "failed")
    return 1 if bad or stale else 0


if __name__ == "__main__":
    sys.exit(main())
