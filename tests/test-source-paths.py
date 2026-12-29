#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""A test never types the path of a file that chezmoi deploys: it builds it from tests/source_dir.py.

The folder those files sit in is named once, so that moving it changes one line. Found is a path
that is joined to the checkout (a variable made from __file__ or $0, or a copy of the checkout), and
a bare word that names a tracked file or folder of this checkout. A path joined to anything else
belongs to a fixture's own made-up repository, and a string with a space in it is a message: neither
is found. EXCEPTIONS lists what is found and stays, each with its reason.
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
# of the checkout, so it is not one.
LANDS = re.compile(r"(?!\.chezmoiroot\b)(?:(?:dot|private|run|symlink|modify|create|exact|readonly|encrypted|empty|"
                   r"remove)_|\.chezmoi)[^/]*")

# Suites not yet changed to the one name: each lot of that change takes its lines out.
NOT_YET = (
    "seam_probe_lib.py", "seed-uv-cache.py", "test-adr-lint.sh", "test-agent-context-keys.py",
    "test-alert-digest.sh", "test-apply-status.py", "test-apply-suites.py", "test-asks.py",
    "test-bing-webmaster.py", "test-cache-denies.py", "test-changelog-rehearsal.py", "test-chezmoi-overlay.sh",
    "test-chezmoiremove.py", "test-claude-context-probe-fleet.sh", "test-claude-context-probe-subagent.py",
    "test-claude-context-probe.sh", "test-claude-dispatch-hook.sh", "test-claude-hooks-switch.py",
    "test-claude-mask-sweep.sh", "test-claude-message-stamp-hook.py", "test-claude-mise-path-hook.py",
    "test-claude-project-settings-inert.py", "test-claude-project-settings.sh", "test-claude-scratch-hook.sh",
    "test-claude-trust-check.sh", "test-claude-usage-override.py", "test-claude-usage-report-join.py",
    "test-claude-usage-report-phases.py", "test-claude-usage-report-read.py",
    "test-claude-usage-report-sessions.py", "test-claude-usage-report.sh", "test-claude-worklog-hook.sh",
    "test-claude-worktree-hook.sh", "test-claude-worktrees-flag-readers.py", "test-comment-lint.sh",
    "test-commit-msg-lint.py", "test-context-footprint.sh", "test-context-lint.sh", "test-coverage-map.py",
    "test-disk-audit.py", "test-doc-lint-frozen.py", "test-doc-lint-labels.py", "test-doc-lint.sh",
    "test-external-pins.py", "test-first-install.py", "test-first-seats.py", "test-fixed-python.py",
    "test-fleet-canonicals-bounds.sh", "test-fleet-canonicals-help.py", "test-fleet-canonicals-launch-settings.py",
    "test-fleet-canonicals-lines.py", "test-fleet-canonicals-links.py", "test-fleet-canonicals-mcp.py",
    "test-fleet-canonicals-place.sh", "test-fleet-canonicals-requests.py", "test-fleet-canonicals-update-order.py",
    "test-fleet-canonicals-watch.py", "test-fleet-canonicals.py", "test-fleet-decl-seats.py", "test-fleet-decl.sh",
    "test-fleet-readout-unlanded.py", "test-fleet-readout.py", "test-fleet-repo-status.py",
    "test-fleet-repo-update.py", "test-fleet-repo.sh", "test-fleet-slot.py", "test-fleet-stop.py",
    "test-fleet-wait-idle.py", "test-fleet-wait.py", "test-git-ai-coauthor.sh", "test-git-branch-gone.py",
    "test-git-clone-worktree.sh", "test-git-conflict-markers.py", "test-git-large-files.py",
    "test-git-lockfile-lint.py", "test-git-outside-sandbox.py", "test-git-secret-scan-scope.py",
    "test-git-secret-scan.sh", "test-git-snapshot-safe.py", "test-git-snapshot.sh", "test-git-staged-run.py",
    "test-git-toolchain-floor.py", "test-guards-at-commit-msg.py", "test-handoff-repositories.py",
    "test-hc-status.sh", "test-hook-doctor-chpwd.sh", "test-hook-doctor-wiring.py", "test-hook-doctor.sh",
    "test-hook-launcher.py", "test-hyprlock-or-swaylock.py", "test-image-bump.py",
    "test-install-claude-plugins.sh", "test-install-test-gate.sh", "test-land.py", "test-launch-count.py",
    "test-launchagent-reload.py", "test-launchagent-status.py", "test-layer-repair.py", "test-lazyvim-json.py",
    "test-leak-guard-perf.sh", "test-leak-guard-push.py", "test-leak-guard.sh", "test-lint-new-register.py",
    "test-lint-tasknames-allowances.py", "test-lint-tasknames-mise.py", "test-lint-tasknames-staged.py",
    "test-lint-tasknames-walk.py", "test-lint-tasknames.sh", "test-local-context-sync-repo-read.py",
    "test-local-context-sync.py", "test-loop-declarations.py", "test-loop-time.py", "test-machine-log.py",
    "test-machine-snapshot-darwin.sh", "test-machine-snapshot.sh", "test-mani-config.sh", "test-memory-doctor.sh",
    "test-mise-base.py", "test-mise-fixture-guard.py", "test-mise-fleet-trust.py", "test-mise-installed.py",
    "test-mise-literals.py", "test-mise-path.py", "test-mise-strict.py", "test-modify-settings.sh",
    "test-mutant-text-check.py", "test-named-commits.py", "test-no-new-shell.py", "test-ntfy-inbox.sh",
    "test-nx-suites.sh", "test-overlay-checks.py", "test-overlay-doctor.sh", "test-portability-lint.sh",
    "test-pre-commit-rebuild.py", "test-pre-commit-sandbox-sync.py", "test-pre-commit-trigger.sh",
    "test-prose-lint.py", "test-publish-check.sh", "test-python39-lint.py", "test-python39-syntax.sh",
    "test-register-clean-start.py", "test-register-json.py", "test-register-lint-new-form.py",
    "test-register-lint-parts.py", "test-register-lint.sh", "test-register-new-form.py",
    "test-register-roll-history.py", "test-register-standard-pages.py", "test-register.sh", "test-repo-hygiene.sh",
    "test-repo-read.py", "test-run-repo-gates.sh", "test-sandbox-grants-wide-glob.py", "test-sandbox-grants.py",
    "test-sandbox-lock-sockets.py", "test-sandbox-lock.py", "test-sandbox-route-scan.py", "test-scratch-apply.py",
    "test-scratch-expiring.py", "test-seam-probe-classify.py", "test-settings-shapes.py", "test-shell-parse.sh",
    "test-skill-externals-sync.sh", "test-skill-page-check.py", "test-skip-skills.sh", "test-sops-key-loader.py",
    "test-source-copy.py", "test-spell-capture.sh", "test-spell-tier-name.sh", "test-start-file.py",
    "test-start-rows.py", "test-start-user-timers.py", "test-statusline-context-window.py",
    "test-statusline-dir.sh", "test-statusline-usage.sh", "test-suite-map.py", "test-terminal-clipboard.py",
    "test-tooling-inventory.sh", "test-tuicr-config.py", "test-typo-lint.py", "test-ui-shot.sh",
    "test-update-refusal.py", "test-us-spelling-lint.sh", "test-verify-task-io.py", "test-work-forms.py",
    "test-worktree-cap.py", "test-worktree-post-create.sh", "test-worktree-removable.py",
    "test-worktrees-subvolume.py", "test-writing-lint.py", "test-writing-standard-vale.py",
    "test-wt-bootstrap-husky.py", "test-wt-bootstrap-registry-env.py", "test-wt-bootstrap.sh",
    "test-wt-config-gen.sh", "test-wt-fetch-base.sh", "test-zshrc-omz-cache.py",
)

# Why a path is typed: it is not this checkout's.
MADE_UP = "written into the suite's own made-up repository"
NAME = "a file's own name, compared as a name: moving the folder does not change it"

# suite -> {path: why it is typed}
EXCEPTIONS = {
    "test-apply-suites.py": dict.fromkeys(
        (".chezmoidata.yaml", ".chezmoidata/", ".chezmoiignore", "dot_claude/tooling.md"), MADE_UP),
    "test-coverage-map.py": dict.fromkeys(("private_dot_local", "private_dot_local/bin"), MADE_UP),
    "test-first-seats.py": {".chezmoi.toml.tmpl": NAME},
    "test-install-test-gate.sh": dict.fromkeys(("private_dot_local/", "private_dot_local", "dot_config"), MADE_UP),
    "test-layer-repair.py": {".chezmoiignore": MADE_UP},
    "test-local-context-sync.py": dict.fromkeys((".chezmoiignore", ".chezmoidata", ".chezmoi.toml.tmpl"), MADE_UP),
    "test-mise-literals.py": {".chezmoiignore": NAME},
    "test-nested-data-cli.py": dict.fromkeys(
        (".chezmoiignore", ".chezmoiremove", ".chezmoi.toml.tmpl", ".chezmoidata.yaml", ".chezmoitemplates",
         ".chezmoidata"), MADE_UP),
    "test-overlay-checks.py": dict.fromkeys((".chezmoiremove", ".chezmoiignore", "dot_claude/"), MADE_UP),
    "test-overlay-doctor.sh": {"private_dot_local": MADE_UP},
    "test-pre-commit-trigger.sh": dict.fromkeys(
        ("dot_claude/modify_settings.json.tmpl", "dot_gitconfig", "dot_zshrc.tmpl", ".chezmoi.toml.tmpl"), MADE_UP),
    "test-publish-check.sh": dict.fromkeys(
        (".chezmoiignore", "dot_claude/tooling.md", "dot_claude", "private_dot_local"), MADE_UP),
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
    if isinstance(node, ast.Call) and called(node) in CARRIES:
        inner = list(node.args) + ([node.func.value] if isinstance(node.func, ast.Attribute) else [])
        return any(rooted(a, roots) for a in inner)
    return False


def descended(node):
    """Does the path NODE already go below the top of the checkout? A name joined to it is then no
    source entry: below the source folder, or in another folder of the checkout."""
    asked = {id(n) for call in ast.walk(node) if isinstance(call, ast.Call) and called(call) in ("get", "getenv")
             for n in call.args[:1]}
    return any((isinstance(n, ast.Call) and called(n) == "source_path")
               or (isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in asked
                   and n.value.strip("/") not in ("", ".", "..", "../.."))
               for n in ast.walk(node))


def checkout_names(tree):
    """The names that hold the top of the checkout, a folder above it or a copy of it."""
    roots = {"ROOT", "REPO"}
    assigns = [(t, n.value) for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value
               for t in (n.targets if isinstance(n, ast.Assign) else [n.target])]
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
        if not LANDS.fullmatch(path.split("/")[0]):
            continue
        base = base_of(node, parents)
        if rooted(base, roots) and not descended(base) if base is not None else known(path, names):
            found.append((node.lineno, path, node))
    return found


def known(path, names):
    """Does PATH, standing alone, name a tracked file or folder, or a glob below one?"""
    parts = path.rstrip("/").split("/")
    if "*" in path:
        parts = parts[:next(n for n, part in enumerate(parts) if "*" in part)]
    return "/".join(parts) in names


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
            if LANDS.fullmatch(m[1].split("/")[0]):
                at[m.start(1)] = m[1]
        messages = [q.span() for q in QUOTED.finditer(line)
                    if re.search(r"\s", q[0]) and "$(" not in q[0]]
        for m in bare.finditer(line):
            path = m[1].rstrip("/")
            if known(path, names) and LANDS.fullmatch(path.split("/")[0]) and not any(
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
        if suite.suffix not in (".py", ".sh") or suite.name in OWN + NOT_YET:
            continue
        for line, path in findings(suite.name, suite.read_text(encoding="utf-8"), names):
            if path in EXCEPTIONS.get(suite.name, {}):
                used.add((suite.name, path))
                continue
            var, arg = ("SCRIPTS_DIR", " scripts") if path.startswith("run_") else ("SOURCE_DIR", "")
            how = ('source_path("%s")' % path if suite.suffix == ".py"
                   else '"$root/${%s}%s" after %s=$(python3 "$root/tests/source_dir.py"%s)' % (var, path, var, arg))
            bad.append("tests/%s:%d types %s: write %s" % (suite.name, line, path, how))
    bad += ["EXCEPTIONS lists %s for %s, which types it no more: drop the line" % (p, s)
            for s, paths in EXCEPTIONS.items() for p in paths if s not in NOT_YET and (s, p) not in used]
    for line in bad:
        print("FAIL: " + line)
    print("%d finding(s)" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
