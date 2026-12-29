#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Tests for `writing-lint` (Vale with the writing standard's shipped config, report only) and
`claude-writing-hook` (the PostToolUse hook that shows a session the report on a markdown file).

Run: python3 tests/apply-suites.py run suite-writing-lint
 or: uv run --script tests/test-writing-lint.py

Each check prints `ok ...` or `bad ...`; the suite exits 1 on any `bad`.

Through the hook (a Write and an Edit payload on stdin, the alert read from `additionalContext`):
 1. a planted 26-word sentence is reported; the hook passes the extension, so Vale checks the text.
 2. an Edit reports an alert inside the lines the new text occupies and not one elsewhere.
 3. a clean file, a `.txt` file and garbage input print nothing and exit 0.
Through `--staged`, in a scratch git repository:
 4. a planted long sentence on an added line is reported.
 5. a long sentence wrapped over two lines, only the second line changed, is still reported.
 6. a `UsSpelling` alert on an unchanged line of that changed sentence is not reported, and the
    same alert on an added line is.
 7. a rename with no change reports nothing (the file does carry an alert when checked whole).
 8. a file under a `copy:` path of `.writing-standard` is skipped by `--staged`, by the hook and by
    `writing-lint FILE`, and the same text outside the path is reported by each.
 9. a non-markdown file is ignored.
By hand, `writing-lint FILE [--lines]`:
10. `--lines` keeps the alerts whose sentence touches a line in the range; the report names the
    Vale version; the exit status is 0 after a report and 2 for a bad option, a bad range and no files.
11. a `.writing-standard` with an unknown key is refused (exit 2, the line number named), with a
    comment, a blank line and a repeated `copy:` accepted.
Without Vale (always run; PATH holds no `vale`):
12. one line says Vale is not installed and the check did not run, exit 0, from the tool and the hook.
With Vale, after 11: a quotation in emphasis is hidden from the sentence-length rule (12), and a
config Vale rejects (13) is named by its `Text`, from FILE, `--staged` and the hook, with exit 1
from the tool and no "0 alerts". The base's `.githooks/pre-commit` refuses that commit, and lets a
commit with alerts go on (14); without Vale it lets the commit go on (with 12).

Where `vale` is not installed, one `SKIP:` line names it and checks 1 to 11 are skipped.

HERMETIC. HOME and the XDG directories are in a scratch directory, no `VALE_*` or `GIT_*` variable
is passed on, git reads no global or system config, and the scratch repository signs nothing.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / source_path("private_dot_local") / "bin"
TOOL = BIN / "executable_writing-lint"
HOOK = BIN / "executable_claude-writing-hook"
PRECOMMIT = ROOT / ".githooks" / "pre-commit"
CONFIG = ROOT / source_path("dot_config") / "writing-standard" / "vale.ini"

passed = 0
failed = 0


def ok(msg):
    global passed
    passed += 1
    print(f"ok {msg}")


def bad(msg):
    global failed
    failed += 1
    print(f"bad {msg}")


def check(cond, msg, detail=""):
    if cond:
        ok(msg)
    else:
        bad(f"{msg}{(' -- ' + detail) if detail else ''}")


def words(n, first=0):
    pool = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
            "november oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee "
            "zulu").split()
    return " ".join(pool[(first + i) % len(pool)] for i in range(n))


LONG = f"{words(26)}."          # one sentence of 26 words: over the limit of 25
SHORT = "Run the check after the build."
LONG_RULE = "Writing.SentenceLength"
SPELL_RULE = "Writing.UsSpelling"


class Env:
    def __init__(self, scratch):
        home = scratch / "home"
        for sub in ("config", "data", "cache", "state"):
            (home / sub).mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("VALE_", "GIT_", "WRITING_LINT"))}
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"),
                   XDG_DATA_HOME=str(home / "data"), XDG_CACHE_HOME=str(home / "cache"),
                   XDG_STATE_HOME=str(home / "state"), NO_COLOR="1",
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
                   WRITING_LINT_CONFIG=str(CONFIG))
        self.env = env

    def run(self, script, *args, cwd, stdin=None, env=None):
        return subprocess.run([sys.executable, str(script), *args], cwd=cwd, input=stdin,
                              env=env or self.env, capture_output=True, text=True)


def git(env, repo, *args):
    p = subprocess.run(["git", *args], cwd=repo, env=env.env, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr}")
    return p.stdout


def new_repo(env, scratch, name):
    repo = scratch / name
    repo.mkdir()
    git(env, repo, "init", "-q", "-b", "main")
    git(env, repo, "config", "user.name", "Test")
    git(env, repo, "config", "user.email", "test@example.invalid")
    git(env, repo, "config", "commit.gpgsign", "false")
    return repo


def commit_all(env, repo):
    git(env, repo, "add", "-A")
    git(env, repo, "commit", "-q", "-m", "chore: base")


def staged(env, repo):
    p = env.run(TOOL, "--staged", cwd=repo)
    return p.returncode, p.stdout


def hook(env, payload, cwd):
    p = env.run(HOOK, cwd=cwd, stdin=payload if isinstance(payload, str) else json.dumps(payload))
    context = ""
    if p.stdout.strip():
        context = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
    return p.returncode, p.stdout, context


def write_payload(path, content):
    return {"hook_event_name": "PostToolUse", "tool_name": "Write",
            "tool_input": {"file_path": str(path), "content": content}}


def edit_payload(path, new, name="Edit"):
    inp = {"file_path": str(path), "old_string": "x", "new_string": new}
    if name == "MultiEdit":
        inp = {"file_path": str(path), "edits": [{"old_string": "x", "new_string": new}]}
    return {"hook_event_name": "PostToolUse", "tool_name": name, "tool_input": inp}


def run_checks(env, scratch):
    out = subprocess.run(["vale", "--version"], capture_output=True, text=True)
    print(f"vale: {out.stdout.strip() or out.stderr.strip()}")

    work = scratch / "plain"
    work.mkdir()

    # 1. the hook, a Write
    doc = work / "doc.md"
    doc.write_text(f"# Title\n\n{LONG}\n", encoding="utf-8")
    rc, raw, ctx = hook(env, write_payload(doc, doc.read_text()), work)
    check(rc == 0 and LONG_RULE in ctx and ":3:" in ctx,
          "hook: a planted 26-word sentence is reported in additionalContext", f"{raw!r}")
    check("vale 3." in ctx, "hook: the report names Vale's version", ctx)

    # 2. the hook, an Edit
    two = work / "two.md"
    two.write_text(f"# Title\n\nThe colour is wrong.\n\n{SHORT}\n\n{LONG}\n", encoding="utf-8")
    rc, raw, ctx = hook(env, edit_payload(two, LONG), work)
    check(rc == 0 and ":7:" in ctx and ":3:" not in ctx,
          "hook: an Edit reports the alert in the new text and not one elsewhere", ctx)
    rc, raw, ctx = hook(env, edit_payload(two, "The colour is wrong.", "MultiEdit"), work)
    check(rc == 0 and ":3:" in ctx and ":7:" not in ctx,
          "hook: a MultiEdit reports only the lines of its new text", ctx)
    rc, raw, ctx = hook(env, edit_payload(two, "text that is not in the file"), work)
    check(rc == 0 and ":3:" in ctx and ":7:" in ctx,
          "hook: an Edit whose new text is not found falls back to the whole file", ctx)

    # 3. nothing to say
    clean = work / "clean.md"
    clean.write_text(f"# Clean\n\n{SHORT}\n", encoding="utf-8")
    txt = work / "notes.txt"
    txt.write_text(f"{LONG}\n", encoding="utf-8")
    for label, payload in (("a clean markdown file", write_payload(clean, "")),
                           ("a .txt file", write_payload(txt, "")), ("garbage input", "not json")):
        rc, raw, ctx = hook(env, payload, work)
        if label == "garbage input":
            check(rc == 0 and "hook" in ctx, "hook: garbage input exits 0 with one line naming it", raw)
        else:
            check(rc == 0 and raw.strip() == "", f"hook: {label} prints nothing, exit 0", raw)

    # 4. --staged, a planted long sentence
    repo = new_repo(env, scratch, "repo-add")
    (repo / "a.md").write_text(f"# A\n\n{SHORT}\n\n{LONG}\n", encoding="utf-8")
    git(env, repo, "add", "a.md")
    rc, text = staged(env, repo)
    check(rc == 0 and f"a.md:5: {LONG_RULE}" in text, "--staged reports a planted long sentence", text)
    check("vale 3." in text, "--staged names Vale's version", text)

    # 5 and 6. a wrapped sentence changed on its second line only
    repo = new_repo(env, scratch, "repo-wrap")
    first = f"The colour of {words(12)}"
    (repo / "w.md").write_text(f"# W\n\n{first}\n{words(10, 3)} end.\n", encoding="utf-8")
    commit_all(env, repo)
    (repo / "w.md").write_text(f"# W\n\n{first}\n{words(10, 3)} stop.\n", encoding="utf-8")
    git(env, repo, "add", "w.md")
    rc, text = staged(env, repo)
    check(rc == 0 and f"w.md:3: {LONG_RULE}" in text,
          "--staged: a wrapped sentence changed only on its second line is reported", text)
    check(f"w.md:3: {SPELL_RULE}" not in text,
          "--staged: a UsSpelling alert on an unchanged line of the changed sentence is not", text)
    (repo / "w.md").write_text(f"# W\n\nThe colour of {words(12)} more\n{words(10, 3)} stop.\n",
                               encoding="utf-8")
    git(env, repo, "add", "w.md")
    rc, text = staged(env, repo)
    check(f"w.md:3: {SPELL_RULE}" in text, "--staged: a UsSpelling alert on an added line is reported", text)

    # 7. a rename with no change
    repo = new_repo(env, scratch, "repo-rename")
    (repo / "old.md").write_text(f"# R\n\n{LONG}\n", encoding="utf-8")
    commit_all(env, repo)
    git(env, repo, "mv", "old.md", "new.md")
    rc, text = staged(env, repo)
    check(rc == 0 and text.strip() == "", "--staged: a rename with no change reports nothing", text)
    whole = env.run(TOOL, "new.md", cwd=repo)
    check(LONG_RULE in whole.stdout, "the renamed file does carry an alert when checked whole",
          whole.stdout)

    # 8. a copy path
    repo = new_repo(env, scratch, "repo-copy")
    (repo / ".writing-standard").write_text(
        "# website copy is not governed by the standard\n\ncopy: site/**\ncopy: *.page.md\n",
        encoding="utf-8")
    for rel in ("site/deep/index.md", "home.page.md", "docs/notes.md", "docs/deep/x.page.md"):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# T\n\n{LONG}\n", encoding="utf-8")
    git(env, repo, "add", "-A")
    rc, text = staged(env, repo)
    check(rc == 0 and f"docs/notes.md:3: {LONG_RULE}" in text,
          "copy: a file outside the copy paths is reported by --staged", text)
    check("site/deep/index.md" not in text and "home.page.md" not in text
          and "docs/deep/x.page.md" not in text,
          "copy: --staged skips a `**` path, and a name glob at any depth", text)
    for rel, skipped in (("site/deep/index.md", True), ("docs/deep/x.page.md", True),
                         ("docs/notes.md", False)):
        rc, raw, ctx = hook(env, write_payload(repo / rel, ""), repo)
        check((ctx == "") == skipped, f"copy: the hook {'skips' if skipped else 'reports'} {rel}",
              ctx)
        p = env.run(TOOL, rel, cwd=repo)
        check((LONG_RULE not in p.stdout) == skipped,
              f"copy: `writing-lint {rel}` {'skips' if skipped else 'reports'} it", p.stdout)

    # 9. non-markdown
    repo = new_repo(env, scratch, "repo-txt")
    (repo / "n.txt").write_text(f"{LONG}\n", encoding="utf-8")
    git(env, repo, "add", "n.txt")
    rc, text = staged(env, repo)
    check(rc == 0 and text.strip() == "", "--staged ignores a non-markdown file", text)
    p = env.run(TOOL, "n.txt", cwd=repo)
    check(p.returncode == 0 and LONG_RULE not in p.stdout,
          "a non-markdown FILE is ignored", p.stdout)

    # 10. FILE and --lines, exit status
    many = work / "many.md"
    many.write_text(f"# M\n\n{LONG}\n\nThe colour is wrong.\n\n{words(26, 5)}.\n", encoding="utf-8")
    p = env.run(TOOL, str(many), cwd=work)
    check(p.returncode == 0 and p.stdout.count(LONG_RULE) == 2 and SPELL_RULE in p.stdout,
          "FILE: the whole file is reported", p.stdout)
    p = env.run(TOOL, str(many), "--lines", "7-7", cwd=work)
    check(f"many.md:7: {LONG_RULE}" in p.stdout and ":3:" not in p.stdout and ":5:" not in p.stdout,
          "--lines keeps only the alerts that touch the range", p.stdout)
    p = env.run(TOOL, str(many), "--lines", "1-2,5", cwd=work)
    check(f":5: {SPELL_RULE}" in p.stdout and ":3:" not in p.stdout and ":7:" not in p.stdout,
          "--lines accepts a list of ranges and a single line", p.stdout)
    for label, args in (("an unknown option", ["--bogus", str(many)]), ("no files", []),
                        ("a bad range", [str(many), "--lines", "9-2"]),
                        ("--staged with a file", ["--staged", str(many)])):
        p = env.run(TOOL, *args, cwd=work)
        check(p.returncode == 2, f"usage: {label} exits 2", f"exit {p.returncode}")

    # 11. the .writing-standard file
    repo = new_repo(env, scratch, "repo-badkey")
    (repo / ".writing-standard").write_text("# comment\n\ncopy: a/**\ncopyy: b/**\n", encoding="utf-8")
    (repo / "x.md").write_text(f"# X\n\n{LONG}\n", encoding="utf-8")
    git(env, repo, "add", "-A")
    rc, text = staged(env, repo)
    p = env.run(TOOL, "--staged", cwd=repo)
    check(p.returncode == 2 and "line 4" in p.stderr and "copyy" in p.stderr and LONG_RULE not in p.stdout,
          "an unknown key in .writing-standard is refused by --staged, naming the line", p.stderr)
    p = env.run(TOOL, "x.md", cwd=repo)
    check(p.returncode == 2 and "line 4" in p.stderr,
          "an unknown key in .writing-standard is refused by FILE", p.stderr)
    rc, raw, ctx = hook(env, write_payload(repo / "x.md", ""), repo)
    check(rc == 0 and ctx.startswith("writing-lint hook"),
          "the hook exits 0 and reports a refused .writing-standard in one line", f"{rc} {ctx!r}")

    # 12. a quotation in emphasis is hidden from the sentence-length rule
    q = work / "quote.md"
    q.write_text(f'# Q\n\nA note: *"{words(40)}."*\n\nAnother note: **"{words(40, 3)}."**\n', encoding="utf-8")
    p = env.run(TOOL, str(q), cwd=work)
    check(p.returncode == 0 and LONG_RULE not in p.stdout,
          "a long quotation in *\"...\"* and in **\"...\"** raises no sentence-length alert", p.stdout)
    q.write_text(f'# Q\n\nA note: *"{words(40)}."*\n\nAnother note: **"{words(40, 3)}."**\n\n{LONG}\n',
                 encoding="utf-8")
    p = env.run(TOOL, str(q), cwd=work)
    check(p.stdout.count(LONG_RULE) == 1 and f"quote.md:7: {LONG_RULE}" in p.stdout,
          "a long sentence outside any quote, on the same page, still raises one alert", p.stdout)

    # 13. a config Vale rejects: the tool names Vale's error and exits nonzero, never "0 alerts"
    bad_dir = scratch / "bad-config"
    bad_dir.mkdir()
    bad_ini = bad_dir / "vale.ini"
    bad_ini.write_text("StylesPath = nowhere\n[*.md]\nBasedOnStyles = Writing\n", encoding="utf-8")
    broken = dict(env.env, WRITING_LINT_CONFIG=str(bad_ini))
    doc = work / "unchecked.md"
    doc.write_text(f"# U\n\n{SHORT}\n", encoding="utf-8")
    p = env.run(TOOL, str(doc), cwd=work, env=broken)
    check(p.returncode == 1 and "Vale failed on" in p.stdout and "doesn't exist" in p.stdout
          and "0 alerts" not in p.stdout,
          "a config Vale rejects: its Text is named, exit 1, no \"0 alerts\"",
          f"{p.returncode} {p.stdout!r}")
    repo = new_repo(env, scratch, "repo-broken-vale")
    (repo / "a.md").write_text(f"# A\n\n{SHORT}\n", encoding="utf-8")
    git(env, repo, "add", "a.md")
    p = env.run(TOOL, "--staged", cwd=repo, env=broken)
    check(p.returncode == 1 and "doesn't exist" in p.stdout and "0 alerts" not in p.stdout,
          "a config Vale rejects: --staged names its Text and exits 1", f"{p.returncode} {p.stdout!r}")
    p = env.run(HOOK, cwd=work, env=broken, stdin=json.dumps(write_payload(doc, "")))
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
    check(p.returncode == 0 and "doesn't exist" in ctx,
          "a config Vale rejects: the hook exits 0 and shows Vale's Text", f"{p.returncode} {ctx!r}")

    # 14. the base's pre-commit refuses a commit Vale could not check, and only that
    gate_bin = scratch / "gate-bin"
    gate_bin.mkdir()
    shim = gate_bin / "writing-lint"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TOOL}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    on_path = f"{gate_bin}{os.pathsep}{env.env['PATH']}"
    p = subprocess.run(["sh", str(PRECOMMIT)], cwd=repo, capture_output=True, text=True,
                       env=dict(broken, PATH=on_path))
    check(p.returncode == 1 and "doesn't exist" in p.stdout and "commit refused" in p.stderr,
          "pre-commit: a config Vale rejects refuses the commit", f"{p.returncode} {p.stdout!r} {p.stderr!r}")
    (repo / "a.md").write_text(f"# A\n\n{LONG}\n", encoding="utf-8")
    git(env, repo, "add", "a.md")
    p = subprocess.run(["sh", str(PRECOMMIT)], cwd=repo, capture_output=True, text=True,
                       env=dict(env.env, PATH=on_path))
    check(p.returncode == 0 and LONG_RULE in p.stdout,
          "pre-commit: a report of alerts refuses nothing", f"{p.returncode} {p.stdout!r} {p.stderr!r}")


def run_without_vale(env, scratch):
    empty = scratch / "empty-path"
    empty.mkdir()
    bare = dict(env.env, PATH=str(empty))
    doc = scratch / "novale.md"
    doc.write_text(f"# N\n\n{LONG}\n", encoding="utf-8")
    p = env.run(TOOL, str(doc), cwd=scratch, env=bare)
    lines = p.stdout.strip().splitlines()
    check(p.returncode == 0 and len(lines) == 1 and "Vale is not installed" in lines[0]
          and "did not run" in lines[0], "no Vale: one line says so, exit 0", f"{p.returncode} {p.stdout!r}")
    p = env.run(TOOL, "--staged", cwd=scratch, env=bare)
    check(p.returncode == 0 and len(p.stdout.strip().splitlines()) == 1,
          "no Vale: --staged says so in one line, exit 0 (before it needs git)", p.stdout)
    p = env.run(HOOK, cwd=scratch, env=bare, stdin=json.dumps(write_payload(doc, "")))
    check(p.returncode == 0 and p.stdout.strip() == "", "no Vale: the hook prints nothing, exit 0",
          p.stdout)
    gate_bin = scratch / "gate-bin-novale"
    gate_bin.mkdir()
    shim = gate_bin / "writing-lint"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TOOL}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    p = subprocess.run(["/bin/sh", str(PRECOMMIT)], cwd=scratch, capture_output=True, text=True,
                       env=dict(bare, PATH=str(gate_bin)))
    check(p.returncode == 0 and "Vale is not installed" in p.stdout,
          "no Vale: the base's pre-commit says so and lets the commit go on", f"{p.returncode} {p.stdout!r}")


def main():
    scratch = Path(tempfile.mkdtemp(prefix="writing-lint."))
    try:
        env = Env(scratch)
        run_without_vale(env, scratch)
        if shutil.which("vale") is None:
            print("SKIP: vale not installed (checks 1 to 11 skipped)")
        else:
            run_checks(env, scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"passed {passed}, failed {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
