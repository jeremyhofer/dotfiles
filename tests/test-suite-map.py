#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for suite-map, which reads a repository's tests/coverage.map for a commit gate.

Run: python3 tests/apply-suites.py run suite-suite-map
 or: uv run --script tests/test-suite-map.py [-k <pattern>]

The tool is run as it is deployed: a copy at <home>/.local/bin/suite-map beside a copy of the map's
parser at <home>/.local/libexec/dotfiles/suites.cjs, with no checkout of this repository. The parser
is tools/nx/suites.js; the deployed file is a template that includes it, held here to be that and
nothing else. Each rule has a planted defect with the status it must give, on a fixture that is
otherwise sound. A caller runs every suite on any status but 0, so each way of failing is held to
print no suite.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_suite-map")
PARSER = ROOT / "tools/nx/suites.js"
TEMPLATE = ROOT / source_path("private_dot_local/libexec/dotfiles/suites.cjs.tmpl")

MAP = """\
core core.sh
test-a.sh  bin/a
test-b.py  bin/b* private_dot_local/bin/executable_tool
tree test-t.sh bin/*
exempt skip/** tests/coverage.map
"""


def real(name: str) -> str:
    found = shutil.which(name)
    if not found:
        pytest.fail(f"{name} is not on PATH (run this through tests/apply-suites.py)")
    if name == "node":  # the binary itself, never a version manager's shim
        found = subprocess.run([found, "-p", "process.execPath"], capture_output=True, text=True,
                               check=True).stdout.strip()
    return found


def bin_dir(at: Path, *names: str) -> Path:
    at.mkdir(parents=True, exist_ok=True)
    for n in names:
        (at / n).symlink_to(real(n))
    return at


def stub(at: Path, body: str) -> Path:
    at.mkdir(parents=True, exist_ok=True)
    (at / "node").write_text("#!/bin/sh\n" + body)
    (at / "node").chmod(0o755)
    return at


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".local/bin").mkdir(parents=True)
    (h / ".local/libexec/dotfiles").mkdir(parents=True)
    shutil.copy(TOOL, h / ".local/bin/suite-map")
    shutil.copy(PARSER, h / ".local/libexec/dotfiles/suites.cjs")
    bin_dir(h / "path", "git", "node")
    return h


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    for d in ("tests", "bin", "skip", "private_dot_local/bin"):
        (r / d).mkdir(parents=True)
    # A python3 suite: the plugin's rule for how it runs a suite is not a rule of the map.
    for name, head in (("test-a.sh", "#!/bin/sh"), ("test-b.py", "#!/usr/bin/env python3"),
                       ("test-t.sh", "#!/bin/sh")):
        (r / "tests" / name).write_text(head + "\n")
    (r / "tests/coverage.map").write_text(MAP)
    for name in ("bin/a", "bin/b", "core.sh", "skip/x", "private_dot_local/bin/executable_tool"):
        (r / name).write_text("x\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    return r


def run(home: Path, *args, cwd=None, path=None, env=None):
    base = {k: v for k, v in os.environ.items()
            if k not in ("NX_SUITES_MAP_FOR_TESTS", "DOTFILES_MISE_SHIMS", "TEST_GATE_INDEX_FILE")
            and not k.startswith("GIT_")}
    base["PATH"] = str(path or home / "path")
    base["HOME"] = str(home)
    base.update(env or {})
    return subprocess.run([sys.executable, str(home / ".local/bin/suite-map"), *map(str, args)],
                          cwd=cwd or home, env=base, capture_output=True, text=True, timeout=60)


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text() + text)


def suites(home, repo, *paths):
    out = run(home, "suites-for", "--root", repo, *paths)
    assert out.returncode == 0, out.stderr
    return out.stdout.splitlines()


# --- check ---------------------------------------------------------------------------------------

def test_a_sound_map_is_0(home, repo):
    out = run(home, "check", repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "covers all" in out.stdout


def test_check_without_a_root_takes_the_repository_it_is_run_in(home, repo):
    out = run(home, "check", cwd=repo / "bin")
    assert out.returncode == 0, out.stdout + out.stderr


# Nothing claims bin/new, though `tree bin/*` matches it: a tree line claims nothing.
@pytest.mark.parametrize("new", ["bin/new", "loose"])
def test_an_unclaimed_tracked_file_is_1_until_a_line_claims_it(home, repo, new):
    (repo / new).write_text("n\n")
    git(repo, "add", new)
    out = run(home, "check", repo)
    assert out.returncode == 1
    assert f"unclaimed: {new}" in out.stdout
    append(repo / "tests/coverage.map", f"test-a.sh {new}\n")
    assert run(home, "check", repo).returncode == 0


@pytest.mark.parametrize("text, named", [
    ("cat bin/b\n", "bin/b"),
    ("run executable_tool\n", "private_dot_local/bin/executable_tool"),
])
def test_a_suite_reading_a_path_it_does_not_claim_is_1_and_refs_clears_it(home, repo, text, named):
    append(repo / "tests/test-a.sh", text)
    out = run(home, "check", repo)
    assert out.returncode == 1
    assert f"test-a.sh names {named} but does not claim it" in out.stdout
    append(repo / "tests/coverage.map", f"refs test-a.sh {named}\n")
    assert run(home, "check", repo).returncode == 0


@pytest.mark.parametrize("text", ["cat home/bin/b", "cat bin/b", "run executable_tool"])
def test_a_layer_that_moved_below_a_source_folder_is_judged_as_before(home, repo, text):
    (repo / "home").mkdir()
    (repo / ".chezmoiroot").write_text("home\n")
    git(repo, "mv", "bin", "private_dot_local", "home/")
    (repo / "tests/coverage.map").write_text("""\
core core.sh .chezmoiroot
test-a.sh  home/bin/a
test-b.py  home/bin/b* home/private_dot_local/bin/executable_tool
tree test-t.sh home/bin/*
exempt skip/** tests/coverage.map
""")
    git(repo, "add", "-A")
    assert run(home, "check", repo).returncode == 0
    append(repo / "tests/test-a.sh", text + "\n")
    out = run(home, "check", repo)
    assert out.returncode == 1, out.stderr
    assert "unclaimed read: test-a.sh names home/" in out.stdout


@pytest.mark.parametrize("line, message", [
    ("test-gone.sh bin/a", "names no suite in tests/: test-gone.sh"),
    ("tree test-gone.sh bin/a", "names no suite in tests/: test-gone.sh"),
    ("slow test-gone.sh", "slow names no suite"),
    ("critical", "a critical line naming no suite"),
    ("test-a.sh bin/renamed-away", "matches no tracked file"),
    ("test-a.sh", "a line with no globs"),
    ("test-a.sh bin/{a}", "outside the subset"),
    ("test-a.sh **/a", "uses ** other than"),
])
def test_a_refused_map_is_2_for_both_commands_and_prints_no_suite(home, repo, line, message):
    append(repo / "tests/coverage.map", line + "\n")
    for args in (("check", repo), ("suites-for", "--root", repo, "bin/a")):
        out = run(home, *args)
        assert out.returncode == 2, args
        assert message in out.stderr
        assert out.stdout == ""


def test_a_suite_with_no_line_is_2(home, repo):
    (repo / "tests/test-c.sh").write_text("#!/bin/sh\n")
    git(repo, "add", "tests/test-c.sh")
    out = run(home, "check", repo)
    assert out.returncode == 2
    assert "test-c.sh has no line in the map" in out.stderr


@pytest.mark.parametrize("break_it", [
    lambda r: (r / "tests/coverage.map").unlink(),
    lambda r: shutil.rmtree(r / ".git"),
    lambda r: shutil.rmtree(r / "tests"),
])
def test_no_map_no_git_or_no_tests_directory_is_2(home, repo, break_it):
    break_it(repo)
    out = run(home, "suites-for", "--root", repo, "bin/a",
              env={"GIT_CEILING_DIRECTORIES": str(repo.parent)})
    assert out.returncode == 2, out.stderr
    assert out.stdout == ""


def test_the_parsers_test_override_does_not_reach_the_tool(home, repo, tmp_path):
    other = tmp_path / "other.map"
    other.write_text("nonsense\n")
    out = run(home, "check", repo, env={"NX_SUITES_MAP_FOR_TESTS": str(other)})
    assert out.returncode == 0, out.stderr


# --- suites-for ----------------------------------------------------------------------------------

@pytest.mark.parametrize("paths, want", [
    (["bin/a"], ["tests/test-a.sh", "tests/test-t.sh"]),       # its own line and the tree line
    (["core.sh"], ["tests/test-a.sh", "tests/test-b.py", "tests/test-t.sh"]),
    (["tests/test-b.py"], ["tests/test-b.py"]),                # a suite claims itself
    (["skip/x"], []),                                          # exempt
    (["nothing/claims/this"], []),
    (["skip/x", "private_dot_local/bin/executable_tool"], ["tests/test-b.py"]),
    (["./bin//a"], ["tests/test-a.sh", "tests/test-t.sh"]),
])
def test_suites_for(home, repo, paths, want):
    assert suites(home, repo, *paths) == want


def test_a_path_git_no_longer_tracks_prints_what_a_line_still_matches(home, repo):
    (repo / "bin/bb").write_text("x\n")
    git(repo, "add", "bin/bb")
    git(repo, "rm", "-qf", "bin/bb")
    assert suites(home, repo, "bin/bb") == ["tests/test-b.py", "tests/test-t.sh"]
    assert suites(home, repo, "gone/away") == []


def test_suites_for_takes_the_repository_it_is_run_in_and_root_relative_paths(home, repo):
    out = run(home, "suites-for", "tests/test-a.sh", cwd=repo / "bin")
    assert (out.returncode, out.stdout) == (0, "tests/test-a.sh\n"), out.stderr


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "bin/../..", "."])
def test_a_path_that_is_not_inside_the_root_is_2(home, repo, path):
    out = run(home, "suites-for", "--root", repo, path)
    assert out.returncode == 2
    assert out.stdout == ""


@pytest.mark.parametrize("args", [(), ("suites-for",), ("nonsense",)])
def test_bad_usage_is_2(home, args):
    assert run(home, *args).returncode == 2


@pytest.mark.parametrize("path", ["loose", "tests/test-data.json"])
def test_a_tracked_path_nothing_claims_is_1_and_prints_no_suite(home, repo, path):
    (repo / path).write_text("x\n")
    git(repo, "add", path)
    out = run(home, "suites-for", "--root", repo, "--", "bin/a", path)
    assert (out.returncode, out.stdout) == (1, "")
    assert path in out.stderr


def test_a_tree_or_refs_line_claims_no_path_for_suites_for(home, repo):
    (repo / "bin/new").write_text("x\n")
    git(repo, "add", "bin/new")
    append(repo / "tests/coverage.map", "refs test-a.sh bin/new\n")
    assert run(home, "suites-for", "--root", repo, "--", "bin/new").returncode == 1


@pytest.mark.parametrize("path", ["bin", "bin/", "gone", "untracked-dir"])
def test_a_directory_is_2(home, repo, path):
    (repo / "gone").mkdir()
    (repo / "gone/f").write_text("x\n")
    git(repo, "add", "gone/f")
    append(repo / "tests/coverage.map", "exempt gone/**\n")
    shutil.rmtree(repo / "gone")  # tracked below, not on disk
    (repo / "untracked-dir").mkdir()
    out = run(home, "suites-for", "--root", repo, "--", path)
    assert (out.returncode, out.stdout) == (2, ""), out.stderr
    assert "directory" in out.stderr


def test_gits_quoted_form_is_2_and_names_z(home, repo):
    out = run(home, "suites-for", "--root", repo, "--", '"bin/\\303\\251"')
    assert (out.returncode, out.stdout) == (2, "")
    assert "-z" in out.stderr


@pytest.mark.parametrize("name", ["tests/test-helper.zsh", "tests/test-data.json", "tests/test-link.sh"])
def test_a_test_file_that_is_no_suite_needs_a_line(home, repo, name):
    if name.endswith("link.sh"):
        (repo / name).symlink_to("test-a.sh")
    else:
        (repo / name).write_text("x\n")
    git(repo, "add", name)
    out = run(home, "check", repo)
    assert out.returncode == 1, out.stderr
    assert f"unclaimed: {name}" in out.stdout
    append(repo / "tests/coverage.map", f"exempt {name}\n")
    assert run(home, "check", repo).returncode == 0


# --- the suites are the index's ---------------------------------------------------------------

@pytest.mark.parametrize("name", ["tests/test-new.py", "tests/test-new.sh"])
def test_an_untracked_test_file_changes_nothing(home, repo, name):
    before = suites(home, repo, "core.sh")
    (repo / name).write_text("#!/bin/sh\n# reads bin/b\n")
    out = run(home, "check", repo)
    assert out.returncode == 0, out.stdout + out.stderr
    assert suites(home, repo, "core.sh") == before
    assert suites(home, repo, name) == []


@pytest.mark.parametrize("line", ["test-new.sh bin/a", "tree test-new.sh bin/a", "slow test-new.sh"])
def test_a_line_naming_a_suite_that_was_not_added_is_refused_until_it_is(home, repo, line):
    (repo / "tests/test-new.sh").write_text("#!/bin/sh\n")
    append(repo / "tests/coverage.map", line + "\n")
    if line.startswith("slow"):
        append(repo / "tests/coverage.map", "test-new.sh bin/a\n")
    out = run(home, "check", repo)
    assert out.returncode == 2
    assert "test-new.sh" in out.stderr and "git add" in out.stderr
    git(repo, "add", "tests/test-new.sh")
    assert run(home, "check", repo).returncode == 0


def test_the_nx_plugin_still_has_a_suite_that_was_not_added(repo):
    (repo / "tests/test-b.py").unlink()
    (repo / "tests/test-b.py").write_text("#!/usr/bin/env -S uv run --script\n")
    (repo / "tests/test-new.sh").write_text("#!/bin/sh\n")
    append(repo / "tests/coverage.map", "test-new.sh bin/a\n")
    script = "console.log(Object.values(require(process.argv[1]).buildProjects(process.argv[2])).map((p) => p.name).join(' '))"
    out = subprocess.run([real("node"), "-e", script, "--", str(PARSER), str(repo)], capture_output=True,
                         text=True, env={k: v for k, v in os.environ.items() if k != "NX_SUITES_MAP_FOR_TESTS"})
    assert out.returncode == 0, out.stderr
    assert "suite-new" in out.stdout.split()


# --- the commit's index --------------------------------------------------------------------------

def other_index(repo: Path, tmp_path: Path) -> Path:
    """A copy of the index that also holds bin/new, which nothing claims."""
    other = tmp_path / "other-index"
    shutil.copy(repo / ".git/index", other)
    (repo / "bin/new").write_text("x\n")
    subprocess.run(["git", "-C", str(repo), "add", "bin/new"], check=True,
                   env={**os.environ, "GIT_INDEX_FILE": str(other)})
    return other


def test_the_commits_index_is_the_one_read(home, repo, tmp_path):
    other = other_index(repo, tmp_path)
    assert run(home, "check", repo).returncode == 0
    for named, cwd in ((str(other), None), (other.name, tmp_path)):
        out = run(home, "check", repo, cwd=cwd, env={"TEST_GATE_INDEX_FILE": named})
        assert out.returncode == 1, out.stderr
        assert "unclaimed: bin/new" in out.stdout
    out = run(home, "suites-for", "--root", repo, "--", "bin/new",
              env={"TEST_GATE_INDEX_FILE": str(other)})
    assert out.returncode == 1


@pytest.mark.parametrize("content", [None, "", "not an index"])
def test_an_index_that_cannot_be_read_is_2(home, repo, tmp_path, content):
    named = tmp_path / "bad-index"
    if content:
        named.write_text(content)
    for value in (str(named), ""):
        for args in (("check", repo), ("suites-for", "--root", repo, "--", "bin/a")):
            out = run(home, *args, env={"TEST_GATE_INDEX_FILE": value})
            assert (out.returncode, out.stdout) == (2, ""), out.stderr


def documented_snippet() -> str:
    page = (ROOT / "docs/reference/private-layer.md").read_text()
    blocks = [b.split("\n```", 1)[0] for b in page.split("```python\n")[1:]]
    (found,) = [b for b in blocks if "def staged_paths" in b]
    return found


def test_the_snippet_on_the_page_does_what_the_page_says(repo, tmp_path):
    other = other_index(repo, tmp_path)
    script = tmp_path / "snippet.py"
    script.write_text(documented_snippet() + "\nimport json\nprint(json.dumps(staged_paths()))\n")

    def read(index):
        env = {k: v for k, v in os.environ.items()
               if k != "TEST_GATE_INDEX_FILE" and not k.startswith("GIT_")}
        if index is not None:
            env["TEST_GATE_INDEX_FILE"] = str(index)
        out = subprocess.run([sys.executable, str(script)], cwd=repo, env=env, capture_output=True,
                             text=True, check=True)
        return json.loads(out.stdout)

    normal = read(None)
    assert "bin/a" in normal and "bin/new" not in normal
    assert read(other) == sorted([*normal, "bin/new"])
    (tmp_path / "junk").write_text("not an index")
    for bad in (tmp_path / "missing", "", tmp_path / "junk"):
        assert read(bad) is None


# --- the parser and Node -------------------------------------------------------------------------

def test_the_deployed_parser_is_the_one_nx_uses():
    assert TEMPLATE.read_text() == '{{ include (joinPath .chezmoi.workingTree "tools/nx/suites.js") }}\n'


def test_the_tool_runs_from_the_source_tree_too(home, repo):
    out = subprocess.run([sys.executable, str(TOOL), "check", str(repo)], capture_output=True,
                         text=True, env={**{k: v for k, v in os.environ.items()
                                            if k != "TEST_GATE_INDEX_FILE"}, "PATH": str(home / "path")})
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize("content", [None, "this is not javascript {", "module.exports = {};"])
def test_a_missing_or_broken_parser_is_2(home, repo, content):
    lib = home / ".local/libexec/dotfiles/suites.cjs"
    lib.unlink() if content is None else lib.write_text(content)
    for args in (("check", repo), ("suites-for", "--root", repo, "bin/a")):
        out = run(home, *args)
        assert out.returncode == 2, out.stderr
        assert out.stdout == ""


def test_a_node_that_dies_is_2_never_a_finding(home, repo, tmp_path):
    # It answers the probe, then exits 1, the status Node gives an uncaught error.
    d = stub(tmp_path / "dies", '[ $# = 2 ] && exit 0\nexit 1\n')
    bin_dir(d, "git")
    out = run(home, "check", repo, path=d)
    assert out.returncode == 2, out.stderr


@pytest.mark.parametrize("body", [None, "exit 1\n"])
def test_no_working_node_is_3(home, repo, tmp_path, body):
    d = bin_dir(tmp_path / "nonode", "git")
    if body:
        stub(d, body)
    for args in (("check", repo), ("suites-for", "--root", repo, "bin/a")):
        out = run(home, *args, path=d)
        assert out.returncode == 3, out.stderr
        assert "Node" in out.stderr
        assert out.stdout == ""


def test_a_node_that_will_not_start_in_the_repository_is_tried_outside_it(home, repo, tmp_path):
    # A version manager's shim where the repository pins a version that is not installed.
    d = stub(tmp_path / "shim", f'[ "$(pwd -P)" = / ] || exit 1\nexec "{real("node")}" "$@"\n')
    bin_dir(d, "git")
    out = run(home, "check", repo, path=d)
    assert out.returncode == 0, out.stderr


def test_a_shim_that_never_starts_is_skipped_for_a_later_node(home, repo, tmp_path):
    shims = stub(tmp_path / "shims", "exit 1\n")
    out = run(home, "check", repo, path=f"{shims}{os.pathsep}{home / 'path'}",
              env={"DOTFILES_MISE_SHIMS": str(shims)})
    assert out.returncode == 0, out.stderr


def test_fnms_default_node_is_the_last_resort(home, repo, tmp_path):
    d = bin_dir(tmp_path / "fnm", "git")
    (d / "fnm").write_text('#!/bin/sh\n[ "$1 $2 $3 $4" = "exec --using=default -- node" ] || exit 1\n'
                           f'shift 4\nexec "{real("node")}" "$@"\n')
    (d / "fnm").chmod(0o755)
    out = run(home, "check", repo, path=d)
    assert out.returncode == 0, out.stderr


def test_node_is_run_with_installing_and_the_network_off(home, repo, tmp_path):
    seen = tmp_path / "seen"
    d = stub(tmp_path / "rec", 'echo "$MISE_AUTO_INSTALL $MISE_NOT_FOUND_AUTO_INSTALL '
             f'$MISE_EXEC_AUTO_INSTALL $MISE_OFFLINE" >> "{seen}"\nexec "{real("node")}" "$@"\n')
    bin_dir(d, "git")
    assert run(home, "check", repo, path=d).returncode == 0
    assert set(seen.read_text().splitlines()) == {"false false false 1"}


def test_a_node_too_old_for_the_parser_is_3(home, repo, tmp_path):
    # Stands in for a Node without the `node:` module names: it fails a script that asks for one.
    d = stub(tmp_path / "old", f'case "$2" in *node:*) exit 1;; esac\nexec "{real("node")}" "$@"\n')
    bin_dir(d, "git")
    assert run(home, "check", repo, path=d).returncode == 3


def test_an_error_inside_the_tool_is_2_never_1(home, repo):
    (home / ".local/libexec/dotfiles/suites.cjs").write_text(
        "module.exports = { coverageFindings: () => ({}) };\n")
    out = run(home, "check", repo)
    assert out.returncode == 2
    assert "could not answer" in out.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
