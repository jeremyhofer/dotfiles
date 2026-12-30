#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A test never types the path of a file that chezmoi deploys: it builds it from tests/source_dir.py.

The folder those files sit in is named once, so that moving it changes one line. Found is a path
that is joined to the checkout (a variable made from __file__ or $0, or a copy of it), and a bare
word that names a tracked file or folder of this checkout. A copy of it is what copy_source makes
or what a function in COPIERS returns. EXCEPTIONS lists what is found and stays, each with its
reason.

A pass is not proof that no typed path is left. A path joined to anything else is taken for a
made-up repository's, and a string with a space in it for a message. The check does not see:
- a root that comes from a fixture's parameter, or that is the target of copytree
- a path in a string with spaces, or one built by `%` or `.format`
- a path with `./` or `$(dirname "$0")/..` before it
- a path from a loop variable, or in `HEAD:<path>`, `git rev-parse`, `BASH_SOURCE`, a brace list or
  a second variable for the same root
- a run script behind the source folder's name in place of the scripts folder's
- an untracked glob
- a new real use of an excepted path in the same file
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_dir import SCRIPTS_DIR, SOURCE_DIR, source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# Not scanned: these two, and the suites' runner, which is no test and also runs as a deployed copy that
# has no source_dir.py beside it.
OWN = ("test-source-paths.py", "source_dir.py", "apply-suites.py")
# A name that chezmoi reads as a source entry at the top of its folder. .chezmoiroot stays at the top
# of the checkout, so it is not one. `executable_` is left out: a suite adds such a name to a variable that
# holds the tools' folder, and no entry at the top of the source has it.
LANDS = re.compile(r"(?!\.chezmoiroot\b)(?:(?:dot|private|run|symlink|modify|create|exact|readonly|encrypted|empty|"
                   r"remove|external|literal)_|\.chezmoi)[^/]*")


def lands(path):
    """Does PATH, from the checkout's top or from the source folder, name what chezmoi reads? The
    source folder's own name counts too: it is typed nowhere but in source_dir.py."""
    parts = path.rstrip("/").split("/")
    if SOURCE_DIR and parts[0] == SOURCE_DIR:
        parts = parts[1:]
        if not parts:
            return True
    return LANDS.fullmatch(parts[0]) is not None


# Why a path is typed: it is not this checkout's.
MADE_UP = "written into the suite's own made-up repository"
NAME = "a file's own name, compared as a name: moving the folder does not change it"

# suite -> {path: why it is typed}
EXCEPTIONS = {
    "test-apply-suites.py": dict.fromkeys(
        (".chezmoidata.yaml", ".chezmoidata/", ".chezmoiignore"), MADE_UP),
    "test-coverage-map.py": dict.fromkeys(("private_dot_local", "private_dot_local/bin"), MADE_UP),
    "test-first-seats.py": {".chezmoi.toml.tmpl": NAME},
    "test-go-back.py": dict.fromkeys(
        (".chezmoiignore", ".chezmoiremove", "home/.chezmoiignore", "dot_claude/agents/builder.md"), MADE_UP),
    "test-install-test-gate.sh": dict.fromkeys(("private_dot_local/", "private_dot_local", "dot_config"), MADE_UP),
    "test-layer-repair.py": {".chezmoiignore": MADE_UP},
    "test-local-context-sync.py": dict.fromkeys((".chezmoiignore", ".chezmoidata", ".chezmoi.toml.tmpl"), MADE_UP),
    "test-mise-literals.py": {".chezmoiignore": NAME},
    "test-nested-data-cli.py": dict.fromkeys(
        (".chezmoiignore", ".chezmoiremove", ".chezmoi.toml.tmpl", ".chezmoidata.yaml", ".chezmoitemplates",
         ".chezmoidata"), MADE_UP),
    "test-overlay-checks.py": dict.fromkeys((".chezmoiignore", ".chezmoiremove", "dot_claude/", "home/dot_claude/"), MADE_UP),
    "test-overlay-doctor.sh": {"private_dot_local": MADE_UP},
    "test-publish-check.sh": dict.fromkeys(
        (".chezmoiignore", "dot_claude/tooling.md", "dot_claude", "private_dot_local", "home/.chezmoiignore",
         "home/dot_claude/tooling.md", "home/dot_claude", "home/private_dot_local"), MADE_UP),
    "test-suite-map.py": dict.fromkeys(("private_dot_local", "private_dot_local/bin"), MADE_UP),
}


def deployed(root=ROOT):
    """The tracked files and folders that chezmoi reads, each as named from the source folder."""
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    head, scripts = source_path(), SCRIPTS_DIR + "/" if SCRIPTS_DIR else ""
    names = set()
    for path in listed.stdout.decode().split("\0"):
        if not path.startswith(head and head.rstrip("/") + "/"):
            continue
        rel = path[len(head.rstrip("/")) + 1 if SOURCE_DIR else 0:]
        rel = rel[len(scripts):] if scripts and rel.startswith(scripts + "run_") else rel
        if not LANDS.fullmatch(rel.split("/")[0]):
            continue
        parts = rel.split("/")
        names.update("/".join(parts[:n]) for n in range(1, len(parts) + 1))
    return names


# --- Python -------------------------------------------------------------------------------------

# Calls whose result is still a path of what they are given.
CARRIES = {"Path", "PurePath", "PurePosixPath", "str", "fspath", "join", "joinpath", "dirname", "abspath",
           "realpath", "normpath", "resolve", "absolute", "chezmoi_source", "copy_source", "with_name"}
# Functions that copy this checkout and return the copy, whatever they are given.
COPIERS = {"source_copy", "scratch_source", "clone_base", "fixture_repository"}


def called(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def rooted(node, roots):
    """Is NODE a path of the checkout, by the names ROOTS that hold one?"""
    if isinstance(node, (ast.Name, ast.Attribute)) and ast.unparse(node) in roots | {"__file__"}:
        return True
    if isinstance(node, ast.Attribute):
        return node.attr in ("parent", "parents") and rooted(node.value, roots)
    if isinstance(node, ast.Subscript):
        return rooted(node.value, roots)
    if isinstance(node, ast.BinOp):
        return rooted(node.left, roots)
    if isinstance(node, ast.BoolOp):
        return any(rooted(v, roots) for v in node.values)
    if isinstance(node, ast.JoinedStr):
        return any(rooted(v.value, roots) for v in node.values[:1] if isinstance(v, ast.FormattedValue))
    if isinstance(node, ast.Call) and called(node) in COPIERS:
        return True
    if isinstance(node, ast.Call) and called(node) in CARRIES:
        inner = list(node.args) + ([node.func.value] if isinstance(node.func, ast.Attribute) else [])
        return any(rooted(a, roots) for a in inner)
    return False


def descended(node):
    """Does the path NODE already go below the top of the checkout? A name joined to it is then no
    source entry: below the source folder, or in another folder of the checkout."""
    calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
    # Not parts of the path: the name of a variable that is asked for, and what a copier is given.
    asked = {id(n) for call in calls if called(call) in ("get", "getenv") for n in call.args[:1]}
    asked |= {id(n) for call in calls if called(call) in COPIERS for arg in call.args for n in ast.walk(arg)}
    return any((isinstance(n, ast.Call) and called(n) == "source_path")
               or (isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in asked
                   and n.value.strip("/") not in ("", ".", "..", "../..", SOURCE_DIR))
               for n in ast.walk(node))


def checkout_names(tree):
    """The names that hold the top of the checkout, a folder above it or a copy of it."""
    roots = {"ROOT", "REPO"}
    assigns = [(t, n.value) for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value
               for t in (n.targets if isinstance(n, ast.Assign) else [n.target])]
    # `folder, root = a, b` gives each name its own value.
    assigns = [pair for t, v in assigns for pair in (zip(t.elts, v.elts) if isinstance(t, ast.Tuple)
               and isinstance(v, ast.Tuple) else [(t, v)])]
    while True:
        more = {ast.unparse(t) for t, v in assigns if rooted(v, roots) and not descended(v)}
        # The folder a copy of the checkout is made in.
        more |= {ast.unparse(n.args[1]) for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and called(n) == "copy_source" and len(n.args) > 1 and rooted(n.args[0], roots)}
        more -= roots
        if not more:
            return roots
        roots |= more


def base_of(node, parents):
    """What the string NODE is joined to, or None where it stands alone."""
    up = parents.get(node)
    if isinstance(up, ast.Call) and called(up) in ("glob", "rglob") and node in up.args:
        return up.func.value
    if isinstance(up, ast.BinOp) and isinstance(up.op, (ast.Div, ast.Add)) and up.right is node:
        return up.left
    if isinstance(up, ast.Call) and called(up) in ("join", "joinpath") and node in up.args:
        before = up.args[:up.args.index(node)]
        if called(up) == "joinpath":
            return up.func.value
        return before[0] if before else None
    if isinstance(up, ast.JoinedStr):
        at = up.values.index(node)
        return up.values[at - 1].value if at and isinstance(up.values[at - 1], ast.FormattedValue) else None
    return None


def python_findings(text, names):
    """(line, path, node) for each typed path in a Python suite's TEXT."""
    tree = ast.parse(text)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    roots = checkout_names(tree)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or re.search(r"\s", node.value):
            continue
        up = parents.get(node)
        if isinstance(up, ast.Call) and called(up) == "source_path":
            continue
        path = node.value.lstrip("/")
        while path.startswith("../"):
            path = path[3:]
        if not lands(path):
            continue
        base = base_of(node, parents)
        if rooted(base, roots) and not descended(base) if base is not None else known(path, names):
            found.append((node.lineno, path, node))
    return found


def below_source(path):
    """PATH as named from the source folder, a run script without the scripts folder, like deployed()."""
    for head in (SOURCE_DIR, SCRIPTS_DIR):
        if head and path.startswith(head + "/") and (head == SOURCE_DIR or path.startswith(head + "/run_")):
            path = path[len(head) + 1:]
    return path


def known(path, names):
    """Does PATH, standing alone, name a tracked file or folder, or a glob below one?"""
    parts = path.rstrip("/").split("/")
    if "*" in path:
        parts = parts[:next(n for n, part in enumerate(parts) if "*" in part)]
    return below_source("/".join(parts)) in names


# --- shell --------------------------------------------------------------------------------------

ASSIGN = re.compile(r"""^\s*(?:export\s+|local\s+|readonly\s+)?([A-Za-z_]\w*)=(.*)$""")
FROM_0 = r"""\$\(cd\ "\$\(dirname\ "\$0"\)[^"]*"\ &&\ pwd(?:\ -P)?\)"""
QUOTED = re.compile(r""""(?:\\.|\$\([^()]*(?:\([^()]*\))?[^()]*\)|[^"\\])*"|'[^']*'""")
PATHCHARS = r"[A-Za-z0-9_.*/-]*"


def shell_lines(text):
    """(number, line) for each line, its comment cut off."""
    for n, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith("#"):
            continue
        blanked = QUOTED.sub(lambda q: "_" * len(q[0]), line)
        comment = re.search(r"\s#", blanked)
        yield n, line[:comment.start()] if comment else line


def shell_roots(text):
    """The variables that hold the top of the checkout, a folder above it or a copy of it."""
    roots = set()
    lines = [line for _, line in shell_lines(text)]
    while True:
        more = set()
        for line in lines:
            m = ASSIGN.match(line)
            tops = [r'\$\(cd "\$\(dirname "\$0"\)(?:/\.\.)*" && pwd(?: -P)?\)', r'\$\(dirname "\$0"\)', r'\$\{0:A(?::h)+\}']
            tops += [r'\$\(cd "\$\{?%s\}?(?:/\.\.)*" && pwd(?: -P)?\)|\$\{?%s\b\}?' % (v, v) for v in roots]
            if m and re.match(r'''["']?(?:\$\{\w+:-)?(?:%s)(?:/\.\.)*\}?["']?\s*(?:;|$)''' % "|".join(tops), m[2]):
                more.add(m[1])
            # The folder a copy of the checkout is made in.
            c = re.search(r'source_copy\.py"?\s+\S+\s+\S+\s+"\$\{?(\w+)\}?(/[^"]*)?"', line)
            if c and not c[2]:
                more.add(c[1])
        if more <= roots:
            return roots
        roots |= more


def shell_findings(text, names):
    """(line, path, column of the path) for each typed path in a shell suite's TEXT."""
    roots = shell_roots(text)
    starts = [FROM_0] + [r"\$\{?%s\b\}?" % v for v in sorted(roots)]
    joined = re.compile(r'(?:%s)"?(?:/\.\.|/(?=/))*/(%s)' % ("|".join(starts), PATHCHARS))
    bare = re.compile(r'''(?<![^\s"'=(;])(%s)(?=$|[\s"');|])''' % PATHCHARS)
    found = []
    for n, line in shell_lines(text):
        at = {}
        for m in joined.finditer(line):
            if lands(m[1]):
                at[m.start(1)] = m[1]
        messages = [q.span() for q in QUOTED.finditer(line)
                    if re.search(r"\s", q[0]) and "$(" not in q[0]]
        for m in bare.finditer(line):
            path = m[1].rstrip("/")
            if known(path, names) and lands(path) and not any(
                    a <= m.start(1) < b for a, b in messages):
                at[m.start(1)] = m[1]
        found += [(n, path, col) for col, path in sorted(at.items())]
    return found


def findings(name, text, names):
    find = python_findings if name.endswith(".py") else shell_findings
    return [(line, path) for line, path, _ in find(text, names)]


# --- the check ----------------------------------------------------------------------------------

PLANTED = {
    "planted.py": ('from pathlib import Path\nHERE = Path(__file__).resolve().parent\n'
                   'BIN = HERE.parent / "private_dot_local" / "bin"\n'),
    "planted.sh": ('here=$(cd "$(dirname "$0")" && pwd)\nlint="$here/../private_dot_local/bin/executable_x"\n'),
    "planted-tuple.py": 'folder, root = "~/x", os.path.join(HERE, "..")\nHERE = Path(__file__).parent\n'
                        'open(os.path.join(root, "dot_claude", "x"))\n',
    **{"planted-%s.py" % name: 'tree = %s(tmp_path / "tree")\ncat(tree / "dot_config/x")\n' % name
       for name in ("source_copy", "scratch_source", "clone_base", "fixture_repository")},
    # The source folder typed with the path, in one string or in two.
    "planted-home.py": 'HERE = Path(__file__).parent\ncat(HERE.parent / "home" / "dot_claude" / "x")\n',
    "planted-home-string.py": 'HERE = Path(__file__).parent\ncat(HERE.parent / "home/dot_claude/x")\n',
    "planted-home.sh": 'root=$(cd "$(dirname "$0")/.." && pwd)\ncat "$root/home/.chezmoiscripts/run_after_x.sh"\n',
    "planted-home-bare.sh": 'git add home/dot_config\n',
    "planted-zsh.sh": 'HERE=${0:A:h}\nsrc=$(cd "$HERE/.." && pwd)\ncat "$src/dot_x"\n',
}
CLEAN = {
    "clean.py": ('from source_dir import source_path\nBIN = ROOT / source_path("private_dot_local") / "bin"\n'
                 '(tmp / "dot_config").mkdir()\nsay("no dot_config here")\n'),
    "clean.sh": ('root=$(cd "$(dirname "$0")/.." && pwd)\ncat "$root/${SOURCE_DIR}dot_config/x"\n'
                 'mkdir "$tmp/dot_config"\necho "FAIL: dot_config is gone"\n'),
}


def main():
    names, bad = deployed(), []
    if "private_dot_local/bin" not in names or "dot_config" not in names:
        bad.append("no deployed file is listed below %r: the check would pass on nothing" % source_path())
    for name, text in PLANTED.items():
        if not findings(name, text, names):
            bad.append("the typed path in %s was not found" % name)
    for name, text in CLEAN.items():
        if findings(name, text, names):
            bad.append("%s was refused: %s" % (name, findings(name, text, names)))
    used = set()
    for suite in sorted((ROOT / "tests").iterdir()):
        if suite.suffix not in (".py", ".sh") or suite.name in OWN:
            continue
        for line, path in findings(suite.name, suite.read_text(encoding="utf-8"), names):
            inner = below_source(path)
            if path in EXCEPTIONS.get(suite.name, {}):
                used.add((suite.name, path))
                continue
            var, arg = ("SCRIPTS_DIR", " scripts") if inner.startswith("run_") else ("SOURCE_DIR", "")
            how = ('source_path("%s")' % inner if suite.suffix == ".py"
                   else '"$root/${%s}%s" after %s=$(python3 "$root/tests/source_dir.py"%s)' % (var, inner, var, arg))
            bad.append("tests/%s:%d types %s: write %s" % (suite.name, line, path, how))
    bad += ["EXCEPTIONS lists %s for %s, which types it no more: drop the line" % (p, s)
            for s, paths in EXCEPTIONS.items() for p in paths if (s, p) not in used]
    for line in bad:
        print("FAIL: " + line)
    print("%d finding(s)" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
