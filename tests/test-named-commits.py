#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""No tracked file names a commit that this branch's history does not hold.

Such an id leads a reader nowhere, or to history that was replaced on purpose and that a hosting site can
still show. An id is a run of 7 to 40 lowercase hexadecimal digits, as git prints one, that touches no other
letter, digit, `_` or `-`, and follows no `#` (a color). The history is HEAD's, and while a merge is in progress
that of each branch it brings in too. Two rules, over every tracked text file but links, this file and those in
ELSEWHERE:

  1. An id that this clone knows as a commit is in the history. This holds everywhere, a test's strings included.
  2. Outside `tests/`, and under `tests/` in a line that starts with `#`, an id with both a letter and a digit is
     a commit in the history, or is in MADE_UP or NOT_COMMITS. A test's other lines are full of made-up ids, so
     there only rule 1 applies, and a clone that lacks the old commit does not see it there. The same holds
     for a pin's own line in .chezmoidata.yaml, whose commit is another project's.

To name an example commit, use one of MADE_UP. A shallow clone cannot judge, and is skipped."""
import os
import re
import subprocess
import sys
import tempfile
from source_dir import source_path  # noqa: E402

# Git's own variables, which a hook sets, would point every command below at another repository.
for name in [n for n in os.environ if n.startswith("GIT_")]:
    del os.environ[name]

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
ELSEWHERE = {source_path("dot_config/nvim/lazy-lock.json"), source_path("dot_config/writing-standard/styles/Writing/UsSpelling.yml")}
# The one kind of line in PINS that names another project's commit: rule 2 leaves out its id, and rule 1 holds.
PINS, PIN = source_path(".chezmoidata.yaml"), re.compile(r' {4}commit: "[0-9a-f]{40}"')
ID = re.compile(r"(?<![0-9A-Za-z_#-])[0-9a-f]{7,40}(?![0-9A-Za-z_-])")


def git(root, *args, data=None, quiet=False):
    p = subprocess.run(["git", "-C", root, *args], input=data, stdout=subprocess.PIPE, check=True,
                       stderr=subprocess.DEVNULL if quiet else None)
    return p.stdout.decode("utf-8", "replace")


def named(path, text):
    """Each id in a file, as (line number, id, whether rule 2 reads it)."""
    prose = not path.startswith("tests/")
    for n, line in enumerate(text.split("\n"), 1):
        strict = (prose or line.lstrip().startswith("#")) and not (path == PINS and PIN.fullmatch(line))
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
    # also remarks on. A tag's id is answered with the id of its commit, so the answer must be the id asked for.
    answers = git(root, "cat-file", "--batch-check", data="".join(i + "^{commit}\n" for i in unknown).encode(),
                  quiet=True).splitlines()
    assert len(answers) == len(unknown), "git gave %d answers for %d ids" % (len(answers), len(unknown))
    here = {i for i, line in zip(unknown, answers) if line.startswith(i) and line.split()[1:2] == ["commit"]}
    out = []
    for path, n, i, strict in found:
        if i in here:
            out.append("%s:%d: %s is a commit that HEAD's history does not hold" % (path, n, i))
        elif i in unknown and strict and i not in MADE_UP and i not in NOT_COMMITS:
            out.append("%s:%d: %s is no commit in HEAD's history" % (path, n, i))
    return out


def check_the_check(tmp):
    """Plant each kind of id in a repository of this test's own, and see what is named."""
    os.environ.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@example.test", "GIT_CONFIG_GLOBAL": os.devnull,
                       "GIT_CONFIG_NOSYSTEM": "1"})
    main_tree, linked = os.path.join(tmp, "main"), os.path.join(tmp, "linked")
    git(tmp, "init", "-q", "-b", "main", main_tree)
    git(main_tree, "commit", "-q", "--allow-empty", "-m", "kept")
    kept = git(main_tree, "rev-parse", "HEAD").strip()
    dropped, second = (git(main_tree, "commit-tree", "-m", m, "HEAD^{tree}").strip() for m in ("dropped", "second"))
    git(main_tree, "tag", "-a", "-m", "t", "v1")
    tag = git(main_tree, "rev-parse", "v1").strip()
    # Not a commit anywhere: a real one's digits turned round, with a letter and a digit for certain.
    unknown = "a1" + kept[::-1][:8]
    rows = {"kept.md": ("since %s" % kept[:9], False), "dropped.md": ("since %s" % dropped[:9], True),
            "whole.md": (dropped, True), "second.md": (second, True), "unknown.md": ("since %s" % unknown, True),
            "made-up.md": ("at `abc1234`", False), "key.md": ("ed25519", False), "color.md": ("#0d1117ff", False),
            "digits.md": ("at 12345678", False), "word.md": ("defaced", False), "binary": ("\0 " + dropped, False),
            PINS: ('    commit: "%s"' % ("a1" * 20), False), "pins.md": ('    commit: "%s"' % ("a1" * 20), True),
            SELF: (dropped, False), sorted(ELSEWHERE)[0]: (dropped, False),
            "tests/tag.py": ('x = "%s"' % tag, False), "tests/string.py": ('x = "%s"' % unknown, False),
            "tests/comment.py": ("# since %s" % unknown, True), "tests/indented.py": ("    # since %s" % unknown, True),
            "tests/dropped.py": ('x = "%s"' % dropped[:9], True)}
    for path, (text, _named) in rows.items():
        full = os.path.join(main_tree, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    git(main_tree, "add", *rows)
    git(main_tree, "commit", "-q", "-m", "rows")
    git(main_tree, "worktree", "add", "-q", "--detach", linked)

    def named_in(tree):
        return {f.split(":", 1)[0] for f in faults(tree)}

    want = {path for path, (_text, is_named) in rows.items() if is_named}
    for tree in (main_tree, linked):
        got = named_in(tree)
        assert got == want, "planted ids: named %s, expected %s" % (sorted(got), sorted(want))
    assert [strict for _n, _i, strict in named(PINS, "# since " + unknown)] == [True], "a pins' comment is not judged"
    print("ok:   each planted id is judged as it is")
    # While a merge of both commits is in progress, their ids are ones that the merge will hold.
    want -= {"dropped.md", "whole.md", "second.md", "tests/dropped.py"}
    for tree in (main_tree, linked):
        merging = os.path.join(tree, git(tree, "rev-parse", "--git-path", "MERGE_HEAD").strip())
        with open(merging, "w", encoding="ascii") as fh:
            fh.write(dropped + "\n" + second + "\n")
        got = named_in(tree)
        assert got == want, "in a merge: named %s, expected %s" % (sorted(got), sorted(want))
    print("ok:   a merge in progress counts each branch that it brings in, also in a linked worktree")
    shallow = os.path.join(tmp, "shallow")
    git(tmp, "clone", "-q", "--depth", "1", "file://" + main_tree, shallow)
    assert is_shallow(shallow) and not is_shallow(main_tree), "a shallow clone is not told from a whole one"
    print("ok:   a shallow clone is told from a whole one")


def is_shallow(root):
    return git(root, "rev-parse", "--is-shallow-repository").strip() == "true"


def main():
    if is_shallow(ROOT):
        print("SKIP: a shallow clone does not hold the history to judge by")
        return 0
    out = faults(ROOT)
    if out:
        print("FAIL: a file names a commit that a reader cannot find in this repository's history:")
        print("".join("      %s\n" % line for line in out), end="")
        print("      name what the commit did instead, or use a made-up id from MADE_UP in " + SELF)
        print("      if it is no commit of this repository, such as a checksum, add it to NOT_COMMITS there")
        return 1
    print("ok:   every commit id in a tracked file is in this history")
    with tempfile.TemporaryDirectory(prefix="named-commits.") as tmp:
        check_the_check(tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
