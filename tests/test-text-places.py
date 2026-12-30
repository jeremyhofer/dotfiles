#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""A text in use names a file of this repository where it is: below home/ where chezmoi deploys it.

The texts are every tracked file but the tests, the dated research and initiative pages, and the changelog,
whose old entries stay as they were (test-catching-up-section.py reads its one section in use). Of a test only
the comments are judged, and for the first fault alone. Three faults are refused:

- a path that names a deployed file or folder without `home/` before it, a comment included;
- a command that puts a path after `chezmoi source-path`, which answers with home/ and not with the
  checkout's top, or a `~/.local/share/chezmoi/<path>` that isn't there;
- a link of a Markdown page to a file that isn't there.

A bare name with no folder (`.chezmoiignore`, `run_after_x.sh`) passes: it names a kind of file.

Run: python3 tests/apply-suites.py run test-text-places.py"""
import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

from source_dir import SOURCE_DIR, source_path

REPO = Path(__file__).resolve().parent.parent
OUT = re.compile(r"(tests|docs/research|docs/initiatives|loops|dot_claude|\.claude)/|CHANGELOG|package-lock")
NAME = re.compile(r"(?<![\w./{}$*-])(?:\.\./)*((?:\.chezmoi|dot_|private_|run_|executable_|modify_)[\w.-]*(?:/[\w.<>*-]*)+)")
# chezmoi's own folder names mean any source where nothing follows them.
KIND = re.compile(r"\.chezmoi\w+")
# Code that starts at home/ already: chezmoi's include, and a joined path.
FROM_HOME = re.compile(r"\{\{-? .*(include|includeTemplate|sourceDir)\b")
# Lines that must hold such a path, each by its file and a part of the line. Worktrunk's configuration is made
# from base.toml by a script that runs once for each text. chezmoi keeps a record of the old text, so after the
# way back from the move into home/ it would not run, and the file would keep a changed line.
KEPT = {
    source_path("dot_config/worktrunk/base.toml.tmpl"): "The one mapping from flag to directory is",
    "AGENTS.md": "at the top: six links",
    source_path("private_dot_local/bin/executable_seam-probe"): "CANDIDATE_HOOK = ",
    source_path("private_dot_local/bin/executable_lint-tasknames"): "SKILL_CANDIDATES.append",
    source_path("private_dot_local/bin/executable_install-test-gate"): "a --paths pattern written for the top",
    "overlay-skeleton/opt-in/run_onchange_install-test-gate.sh.tmpl.example": "--paths",
    "setup/publish-check": "skills/",
}

# The same for a comment in a test: it speaks of an older commit, of a made-up repository or of the old layout.
KEPT_IN_TESTS = {
    "tests/test-handoff-repositories.py": ["git show f71231e7:"],
    "tests/test-overlay-checks.py": ["path loses .chezmoiscripts/"],
}


def tracked():
    done = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


FILES = tracked()


def below_home():
    names = set()
    for name in FILES:
        path = name.removeprefix(SOURCE_DIR + "/") if name.startswith(SOURCE_DIR + "/") else ""
        while path:
            names.add(path)
            path = path.rpartition("/")[0]
    return names


BELOW = below_home()


def faults(name, text):
    """[(line, what)] in TEXT, a file at NAME."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        kept = name in KEPT and KEPT[name] in line
        for hit in NAME.finditer(line):
            path = re.split(r"/[<*]", hit[1])[0].rstrip("/.")
            if path in BELOW and not (kept or KIND.fullmatch(hit[1].rstrip("/")) or FROM_HOME.search(line)):
                found.append((number, "without home/: " + path))
        if re.search(r"chezmoi source-path\)\"?/", line):
            found.append((number, "a path after chezmoi source-path"))
        for hit in re.finditer(r"(?:~|HOME)/\.local/share/chezmoi/([\w.-]+(?:/[\w.-]+)*)", line):
            path = hit[1].rstrip(".")
            if not path.startswith((".git", ".claude", "node_modules")) and not (REPO / path).exists():
                found.append((number, "not in the checkout: " + path))
        if name.endswith(".md"):
            for hit in re.finditer(r"\]\((?!https?:|mailto:|#|~|/)([^)#\s]+)(?:#[^)\s]*)?\)", re.sub(r"`[^`]*`", "", line)):
                if not (REPO / name).parent.joinpath(hit[1]).exists():
                    found.append((number, "a link to nothing: " + hit[1]))
    return found


def texts():
    for name in FILES:
        path = REPO / name
        if OUT.match(name) or path.is_symlink() or not path.is_file():
            continue
        try:
            yield name, path.read_text()
        except UnicodeDecodeError:
            continue


def test_each_text_names_the_place_that_a_file_has():
    found = ["%s:%d: %s" % (name, n, what) for name, text in texts() for n, what in faults(name, text)]
    assert not found, "\n" + "\n".join(found)


def comments(name, text):
    """TEXT with all but its comments blank: a line that starts with `#`, and in Python every comment and each
    string that stands alone, as a docstring does."""
    lines = text.splitlines()
    if not name.endswith(".py"):
        return "\n".join(line if line.lstrip().startswith("#") else "" for line in lines)
    kept = [""] * len(lines)
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            kept[token.start[0] - 1] = token.string
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for n in range(node.lineno - 1, node.end_lineno):
                kept[n] = lines[n]
    return "\n".join(kept)


def comments_of_the_tests():
    for name in FILES:
        if name.startswith("tests/") and not name.endswith((".md", "test-text-places.py")) and (REPO / name).is_file():
            yield name, comments(name, (REPO / name).read_text())


def test_each_comment_of_a_test_names_the_place_that_a_file_has():
    found, read = [], 0
    for name, text in comments_of_the_tests():
        read += 1
        lines = text.splitlines()
        found += ["%s:%d: %s" % (name, n, what) for n, what in faults(name, text) if what.startswith("without home/")
                  and not any(part in lines[n - 1] for part in KEPT_IN_TESTS.get(name, ()))]
    assert read > 100, "only %d tests were read" % read
    assert not found, "\n" + "\n".join(found)


def test_only_the_comments_of_a_test_are_judged():
    text = '"""See dot_claude/a."""\nx = "dot_claude/b"  # dot_claude/c\n'
    assert comments("x.py", text).splitlines() == ['"""See dot_claude/a."""', "# dot_claude/c"]
    assert comments("x.sh", "# dot_claude/a\ncat dot_claude/b\n").splitlines() == ["# dot_claude/a"]


def test_no_kept_line_is_left_over():
    read = dict(texts())
    assert [name for name, part in KEPT.items() if part not in read.get(name, "")] == []
    tests = dict(comments_of_the_tests())
    assert [part for name, parts in KEPT_IN_TESTS.items() for part in parts if part not in tests.get(name, "")] == []


@pytest.mark.parametrize("line", [
    "see `dot_claude/tooling.md`", "[x](../../dot_claude/tooling.md)", "`.chezmoitemplates/<topic>.<scope>`",
    "# merged by dot_claude/modify_settings.json.tmpl).", 'brew bundle --file "$(chezmoi source-path)/Brewfile"',
    "sh ~/.local/share/chezmoi/bootstrap-mac.sh", "[x](no-such-page.md)"])
def test_an_old_place_is_refused(line):
    assert faults("docs/reference/x.md", line)


@pytest.mark.parametrize("line", [
    "see `home/dot_claude/tooling.md`", "[x](../../home/dot_claude/tooling.md)", "a `.chezmoidata/` folder",
    "`.chezmoiignore` and `dot_dotlocal/skill-externals.yaml`", '# {{ include "dot_config/worktrunk/base.toml.tmpl" }}',
    "sh ~/.local/share/chezmoi/setup/bootstrap-mac.sh"])
def test_a_right_place_passes(line):
    assert not faults("docs/reference/x.md", line)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
