#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""No tracked file names a commit that this branch's history does not hold.

Such an id leads a reader nowhere, or to history that was replaced on purpose and that a hosting site can
still show. An id is a run of 7 to 40 lowercase hexadecimal digits, as git prints one. Two rules, over every
tracked text file but those in ELSEWHERE:

  1. An id that this clone knows as a commit is in HEAD's history. This is exact, and it holds everywhere,
     a test's strings included.
  2. Outside `tests/`, and in a comment line under `tests/`, an id with both a letter and a digit is a commit in
     HEAD's history, or is in NOT_COMMITS. A test's other lines are full of made-up ids, so there only rule 1
     applies, and a clone that lacks the old commit does not see it there.

To name an example commit, use one of MADE_UP. A shallow clone cannot judge, and is skipped."""
import os
import re
import subprocess
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
SELF = "tests/test-named-commits.py"
MADE_UP = {"abc1234", "abc1234d", "0123abc", "0123abcdef", "1a2b3c4d", "0123456789abcdef"}
# What has an id's form and is something else, with what it is.
NOT_COMMITS = {
    "ed25519": "a kind of key",
    "fc2e22bc6ee647b6b90729ab34a250b1": "systemd's id for a crash record",
    "4b825dc642cb6eb9a060e54bf8d69288fbee4904": "git's id for an empty folder",
}
# Files whose ids are other projects' commits: a lock file, and a generated list with its source's version.
ELSEWHERE = {"dot_config/nvim/lazy-lock.json", "dot_config/writing-standard/styles/Writing/UsSpelling.yml"}
ID = re.compile(r"(?<![0-9A-Za-z_-])[0-9a-f]{7,40}(?![0-9A-Za-z_-])")


def git(root, *args, data=None, quiet=False):
    p = subprocess.run(["git", "-C", root, *args], input=data, stdout=subprocess.PIPE, check=True,
                       stderr=subprocess.DEVNULL if quiet else None)
    return p.stdout.decode("utf-8", "replace")


def named(path, text):
    """Each id in a file, as (line number, id, whether rule 2 reads it)."""
    prose = not path.startswith("tests/")
    for n, line in enumerate(text.split("\n"), 1):
        strict = prose or line.lstrip().startswith("#")
        for m in ID.finditer(line):
            i = m.group()
            yield n, i, strict and re.search("[a-f]", i) is not None and re.search("[0-9]", i) is not None


def heads(root):
    """HEAD, and each branch that a merge in progress brings in: its files may name its own commits."""
    merging = git(root, "rev-parse", "--git-path", "MERGE_HEAD").strip()
    try:
        with open(os.path.join(root, merging), encoding="ascii") as fh:
            return ["HEAD", *fh.read().split()]
    except FileNotFoundError:
        return ["HEAD"]


def faults(root):
    found = []
    for path in git(root, "ls-files", "-z").split("\0"):
        full = os.path.join(root, path)
        if not path or path in ELSEWHERE or path == SELF or os.path.islink(full) or not os.path.isfile(full):
            continue
        with open(full, "rb") as fh:
            data = fh.read()
        if b"\0" not in data:
            found += [(path, *hit) for hit in named(path, data.decode("utf-8", "replace"))]
    held = git(root, "rev-list", *heads(root)).split()
    ids = sorted({i for _p, _n, i, _s in found})
    short = {size: {c[:size] for c in held} for size in {len(i) for i in ids}}
    unknown = [i for i in ids if i not in short[len(i)]]
    # `<id>^{commit}` asks for a commit alone, so a file's or a folder's id is "missing" here, which git
    # also remarks on.
    answers = git(root, "cat-file", "--batch-check", data="".join(i + "^{commit}\n" for i in unknown).encode(),
                  quiet=True).splitlines()
    assert len(answers) == len(unknown), "git gave %d answers for %d ids" % (len(answers), len(unknown))
    here = {i for i, line in zip(unknown, answers) if line.split()[1:2] == ["commit"]}
    out = []
    for path, n, i, strict in found:
        if i in here:
            out.append("%s:%d: %s is a commit that HEAD's history does not hold" % (path, n, i))
        elif i in unknown and strict and i not in MADE_UP and i not in NOT_COMMITS:
            out.append("%s:%d: %s is no commit in HEAD's history" % (path, n, i))
    return out


def check_the_check(tmp):
    """Plant each kind of id in a repository of this test's own, and see what is named."""
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.test", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    os.environ.update(env)
    git(tmp, "init", "-q", "-b", "main")
    git(tmp, "commit", "-q", "--allow-empty", "-m", "kept")
    kept = git(tmp, "rev-parse", "HEAD").strip()
    dropped = git(tmp, "commit-tree", "-m", "dropped", "HEAD^{tree}").strip()
    # Not a commit anywhere: a real one's digits turned round, with a letter and a digit for certain.
    unknown = "a1" + kept[::-1][:8]
    os.mkdir(os.path.join(tmp, "tests"))
    rows = {"kept.md": ("since %s" % kept[:9], False), "dropped.md": ("since %s" % dropped[:9], True),
            "whole.md": (dropped, True), "unknown.md": ("since %s" % unknown, True),
            "made-up.md": ("at `abc1234`", False), "key.md": ("ed25519", False),
            "tests/string.py": ('x = "%s"' % unknown, False), "tests/comment.py": ("# since %s" % unknown, True),
            "tests/dropped.py": ('x = "%s"' % dropped[:9], True)}
    for path, (text, _named) in rows.items():
        with open(os.path.join(tmp, path), "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    git(tmp, "add", *rows)
    got = {f.split(":", 1)[0] for f in faults(tmp)}
    want = {path for path, (_text, is_named) in rows.items() if is_named}
    assert got == want, "planted ids: named %s, expected %s" % (sorted(got), sorted(want))
    print("ok:   each planted id is judged as it is")
    # While a merge of the dropped commit is in progress, its id is one that the merge will hold.
    with open(os.path.join(tmp, ".git", "MERGE_HEAD"), "w", encoding="ascii") as fh:
        fh.write(dropped + "\n")
    got = {f.split(":", 1)[0] for f in faults(tmp)}
    want -= {"dropped.md", "whole.md", "tests/dropped.py"}
    assert got == want, "in a merge: named %s, expected %s" % (sorted(got), sorted(want))
    print("ok:   a merge in progress counts the branch that it brings in")


def main():
    if git(ROOT, "rev-parse", "--is-shallow-repository").strip() == "true":
        print("SKIP: a shallow clone does not hold the history to judge by")
        return 0
    out = faults(ROOT)
    if out:
        print("FAIL: a file names a commit that a reader cannot find in this repository's history:")
        print("".join("      %s\n" % line for line in out), end="")
        print("      name what the commit did instead, or use a made-up id from MADE_UP in " + SELF)
        return 1
    print("ok:   every commit id in a tracked file is in this history")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="named-commits.") as tmp:
        check_the_check(tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
