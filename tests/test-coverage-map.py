#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""tests/coverage.map covers the tracked tree: the check in tools/nx/suites.js, on this tree and on
a fixture with each finding planted.

Run: python3 tests/apply-suites.py run suite-coverage-map
 or: uv run --script tests/test-coverage-map.py [-k <pattern>]

WHY IT MATTERS. Each suite's Nx target hashes the paths its map lines claim, so a tracked file that
no line claims re-runs no suite when it changes: an edit there commits and applies on a replayed
pass. `node tools/nx/suites.js --check` refuses such a file until a line claims or exempts it, and
refuses a suite whose text names a tracked path (`dir/file`, or a tool as `executable_<name>`) that
its own lines do not claim, since that suite reads a file whose edit would not re-run it. The plugin
throws, failing every Nx command, on the map errors (a line naming no suite, a dead glob, a suite
with no line); the check reports those as exit 2.

The real tree is checked first. Then a fixture repository, a few files and a small map, is clean,
has each finding planted in turn and refused, and is clean again once each plant is reverted, so
every refusal is seen against the defect it names beside a control the same check passes. The check
reads `git ls-files`, so under the commit hook it judges what is staged; this suite's target hashes
that list (tools/nx/suites.js, THE SET OF TRACKED FILES).

`node tools/nx/suites.js --inputs ROOT [MAP]` prints each suite's inputs as JSON, from ROOT's map or
MAP: `land` (tests/apply-suites.py) compares two maps' with it. Held here: the real tree's output
whole, a given map read in place of the tree's own, and a refused map as exit 2.

`node tools/nx/suites.js --suites-for PATH...` prints the projects the map assigns to the paths (the commit
hook, tests/apply-suites.py `check`, runs those): the suite whose line claims a path, the `tree` suites that
match it, every suite for a `core` path, nothing of its own for `exempt` or an unclaimed path.
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGIN = ROOT / "tools" / "nx" / "suites.js"


def node() -> str:
    found = shutil.which("node")
    if not found:
        pytest.fail("node is not on PATH; the check is the Nx plugin's own (run this through Nx, "
                    "which runs under the Node the repository pins)")
    return found


def check(root: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "NX_SUITES_MAP_FOR_TESTS"}
    return subprocess.run([node(), str(PLUGIN), "--check", str(root)], capture_output=True,
                          text=True, env=env, timeout=60)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_the_real_map_covers_every_tracked_file():
    out = check(ROOT)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "the map covers all" in out.stdout


@pytest.mark.parametrize("path, suite", [
    ("package.json", "suite-suite-map"),
    ("package.json", "suite-lint-tasknames-walk"),
    (source_path("dot_claude/tooling-reference.md"), "suite-asks"),
    (source_path("dot_config/handing-over-work/forms.json"), "suite-fleet-canonicals-requests"),
    ("tests/mutants.map", "suite-portability-lint"),
    (source_path("private_dot_local/bin/executable_fleet-canonicals-queue"), "suite-fleet-canonicals-lines"),
    (source_path("private_dot_local/bin/executable_fleet-canonicals-queue"), "suite-fleet-canonicals-help"),
    ("setup/login-places", "suite-overlay-doctor"),
    ("setup/login-places", "suite-first-seats"),
    ("setup/outside-denies", "suite-overlay-doctor"),
    ("setup/outside-denies", "suite-first-seats"),
])
def test_an_edit_to_a_file_a_suite_reads_runs_it(path, suite):
    """Each was read and not declared, so an edit replayed the suite's old pass."""
    out = subprocess.run([node(), str(PLUGIN), "--suites-for", path], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    assert suite in out.stdout.split(), f"{path} does not run {suite}"


# These claim setup/overlay-doctor and run nothing in it that reads a file beside it.
DOCTOR_PARTIAL = {
    "suite-claude-hooks-switch": "runs `--machine` alone",
    "suite-coverage-map": "reads its text, below",
    "suite-python39-lint": "lints its text",
    "suite-python39-syntax": "compiles its text",
    "suite-sandbox-grants": "loads it and calls its grants tier alone",
}


def test_a_suite_that_runs_the_overlay_doctor_claims_what_it_reads_beside_itself():
    """A missing list reads as an empty one, so a suite passes on a list it never declared."""
    text = (ROOT / "setup" / "overlay-doctor").read_text()
    beside = {f"setup/{p.name}" for p in (ROOT / "setup").iterdir()
              if p.name != "overlay-doctor" and re.search(f'[/"]{re.escape(p.name)}"', text)}
    assert {"setup/login-places", "setup/outside-denies"} <= beside, "the search for what it reads finds too little"
    out = inputs(ROOT)
    assert out.returncode == 0, out.stderr
    claims = {suite: {i for i in found if isinstance(i, str)} for suite, found in json.loads(out.stdout).items()}
    runs = {suite for suite, found in claims.items() if "{workspaceRoot}/setup/overlay-doctor" in found}
    assert set(DOCTOR_PARTIAL) <= runs, "DOCTOR_PARTIAL names a suite that claims the tool no more"
    lacking = [f"{suite}: {path}" for suite in sorted(runs - set(DOCTOR_PARTIAL)) for path in sorted(beside)
               if "{workspaceRoot}/" + path not in claims[suite]]
    assert not lacking, "declare these in tests/coverage.map:\n" + "\n".join(lacking)


# Two root files that few suites read. Neither is `core`, so a suite that reads one has to claim it,
# or an edit to the file replays that suite's old pass.
NARROW = [source_path("dot_gitconfig"), source_path("run_onchange_after_install-git-hooks.sh.tmpl")]


def names(text: str, path: str) -> bool:
    """Whether TEXT spells PATH, whole or as a `dot_...` or `run_...` pattern that matches it."""
    head = path[:path.index("_") + 1]
    words = re.findall(r"(?<![\w.*?-])" + head + r"[\w.*?-]*", text)
    return path in text or any(("*" in w or "?" in w) and fnmatch.fnmatchcase(path, w) for w in words)


def map_entries() -> list:
    """(kind, suite, tracked paths matched) for each glob of the real tree's map."""
    js = ("const m=require(process.argv[1]).readMap(process.argv[2]);process.stdout.write(JSON.stringify("
          "m.entries.map(e=>[e.kind,e.owner,m.tracked.filter(p=>e.re.test(p))])))")
    env = {k: v for k, v in os.environ.items() if k != "NX_SUITES_MAP_FOR_TESTS"}
    out = subprocess.run([node(), "-e", js, str(PLUGIN), str(ROOT)], capture_output=True, text=True,
                         env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("path", NARROW)
def test_a_narrow_root_file_runs_the_suites_that_name_it_and_is_claimed_by_no_other(path):
    """A suite's text is its file and the helpers under tests/ that its lines or `core` claim. One
    whose text names PATH, as `names` reads it, is run by an edit to PATH, or has a `refs` line
    saying that it names the file and does not read it. One that claims PATH names it. PATH is not
    `core`.

    What text cannot show, so this cannot see: a read by the tool under test, a name built from
    parts, a pattern that starts with `*`, a walk of the whole tree, and a helper outside tests/.
    Of a `refs` suite it refuses only the name written after a `/` or inside `join(...)`, so a read
    spelled another way passes. The nightly input audit (`verify-task-io`) records what each suite
    opens, and catches those."""
    entries = map_entries()
    assert not any(kind == "core" and path in hit for kind, _, hit in entries), f"{path} is `core`"
    core = {p for kind, _, hit in entries if kind == "core" for p in hit}
    name = path.rsplit("/", 1)[-1]    # a suite spells it behind source_path or $SOURCE_DIR
    chosen = set(suites_for(ROOT, path).stdout.split())
    spelled_as_read = re.compile(r"""(?:/\s*["']?|join\([^)\n]*["'])""" + re.escape(name))
    for suite in sorted(p.name for p in HERE.glob("test-*") if p.suffix in (".sh", ".py")):
        mine = [(kind, hit) for kind, owner, hit in entries if owner == suite]
        claimed = core | {p for kind, hit in mine if kind == "suite" for p in hit}
        helpers = [p for p in claimed if p.startswith("tests/") and p != "tests/coverage.map"
                   and not p.startswith("tests/test-")]
        texts = [(ROOT / p).read_text(errors="replace") for p in ["tests/" + suite, *helpers]]
        named = any(names(text, name) for text in texts)
        assert path not in claimed or named, f"{suite} claims {path} and never names it"
        if any(kind == "refs" and path in hit for kind, hit in mine):
            assert not any(spelled_as_read.search(text) for text in texts), \
                f"{suite} has a `refs` line for {path} and spells it as a path to read"
        elif named:
            project = "suite-" + re.sub(r"\.(sh|py)$", "", suite[len("test-"):])
            assert project in chosen, f"{suite} names {path} and an edit to it does not run the suite"


MAP = """\
core core.sh
test-a.sh  bin/a
test-b.sh  bin/b
tree test-t.sh bin/*
exempt skip/** tests/coverage.map
"""


@pytest.fixture
def fixture(tmp_path):
    r = tmp_path / "r"
    for d in ("tests", "bin", "skip", "private_dot_local/bin"):
        (r / d).mkdir(parents=True)
    (r / "tests" / "test-a.sh").write_text("#!/bin/sh\n# reads bin/a\n")
    (r / "tests" / "test-b.sh").write_text("#!/bin/sh\n# reads bin/b\n")
    (r / "tests" / "test-t.sh").write_text("#!/bin/sh\n# a whole-tree check\n")
    (r / "tests" / "coverage.map").write_text(MAP + "test-b.sh private_dot_local/bin/executable_tool\n")
    for name, text in (("bin/a", "a"), ("bin/b", "b"), ("core.sh", "c"), ("skip/x", "s"),
                       ("private_dot_local/bin/executable_tool", "t")):
        (r / name).write_text(text + "\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    return r


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text() + text)


def test_a_covered_fixture_passes(fixture):
    out = check(fixture)
    assert out.returncode == 0, out.stdout + out.stderr


def test_a_tracked_file_nothing_claims_is_refused_until_a_line_claims_it(fixture):
    (fixture / "bin" / "new").write_text("n\n")
    git(fixture, "add", "bin/new")
    out = check(fixture)
    assert out.returncode == 1
    assert "unclaimed: bin/new" in out.stdout
    append(fixture / "tests" / "coverage.map", "test-b.sh bin/new\n")
    assert check(fixture).returncode == 0


def test_an_untracked_file_is_not_judged(fixture):
    (fixture / "bin" / "scratch").write_text("n\n")
    assert check(fixture).returncode == 0


def test_a_tree_line_claims_nothing(fixture):
    # test-t.sh's `tree bin/*` matches bin/new, yet bin/new is still unclaimed.
    (fixture / "bin" / "new").write_text("n\n")
    git(fixture, "add", "bin/new")
    assert "unclaimed: bin/new" in check(fixture).stdout


def test_an_exempt_path_is_covered(fixture):
    (fixture / "skip" / "y").write_text("y\n")
    git(fixture, "add", "skip/y")
    assert check(fixture).returncode == 0


def test_a_suite_naming_a_path_it_does_not_claim_is_refused_and_refs_clears_it(fixture):
    append(fixture / "tests" / "test-a.sh", "cat bin/b\n")
    out = check(fixture)
    assert out.returncode == 1
    assert "test-a.sh names bin/b but does not claim it" in out.stdout
    append(fixture / "tests" / "coverage.map", "refs test-a.sh bin/b\n")
    assert check(fixture).returncode == 0


def test_a_tool_named_by_its_file_name_counts_as_named(fixture):
    append(fixture / "tests" / "test-a.sh", "run executable_tool\n")
    out = check(fixture)
    assert out.returncode == 1
    assert "test-a.sh names private_dot_local/bin/executable_tool" in out.stdout


@pytest.fixture
def moved(fixture):
    """The fixture in the other form: what chezmoi reads lies below the folder .chezmoiroot names."""
    (fixture / "home").mkdir()
    (fixture / ".chezmoiroot").write_text("home\n")
    git(fixture, "mv", "bin", "private_dot_local", "home/")
    cover = fixture / "tests" / "coverage.map"
    cover.write_text(cover.read_text().replace("bin/a", "home/bin/a").replace("bin/b", "home/bin/b")
                     .replace("tree test-t.sh bin/*", "tree test-t.sh home/bin/*")
                     .replace(" private_dot_local", " home/private_dot_local") + "core .chezmoiroot\n")
    git(fixture, "add", "-A")
    return fixture


def test_a_moved_fixture_passes(moved):
    out = check(moved)
    assert out.returncode == 0, out.stdout + out.stderr


@pytest.mark.parametrize("text, named", [
    ("cat home/bin/b", "home/bin/b"),
    ("cat bin/b", "home/bin/b"),
    ("run executable_tool", "home/private_dot_local/bin/executable_tool"),
    ("run private_dot_local/bin/executable_tool", "home/private_dot_local/bin/executable_tool"),
])
def test_a_moved_file_is_named_by_either_path_and_by_its_tool_s_name(moved, text, named):
    append(moved / "tests" / "test-a.sh", text + "\n")
    out = check(moved)
    assert out.returncode == 1, out.stdout + out.stderr
    assert f"test-a.sh names {named} but does not claim it" in out.stdout
    append(moved / "tests" / "coverage.map", f"refs test-a.sh {named}\n")
    assert check(moved).returncode == 0


@pytest.mark.parametrize("text", ["cat home/bin/b", "cat bin/b", "run executable_tool"])
def test_a_file_moved_back_is_named_by_either_path_too(fixture, text):
    append(fixture / "tests" / "test-a.sh", text + "\n")
    out = check(fixture)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "unclaimed read: test-a.sh names" in out.stdout


@pytest.mark.parametrize("text", ["cat home/dot_rc", "cat dot_rc"])
def test_a_file_directly_below_the_source_folder_counts_and_one_at_the_top_does_not(moved, text):
    for at in ("dot_rc", "home/dot_rc"):
        (moved / at).write_text("x\n")
    append(moved / "tests" / "coverage.map", "test-b.sh dot_rc home/dot_rc\n")
    append(moved / "tests" / "test-a.sh", text + "\n")
    git(moved, "add", "-A")
    out = check(moved)
    assert out.returncode == 1, out.stdout + out.stderr
    assert out.stdout.count("unclaimed read:") == 1
    assert "test-a.sh names home/dot_rc but" in out.stdout


def test_the_staged_source_folder_is_the_one_read(moved):
    append(moved / "tests" / "test-a.sh", "cat bin/b\n")
    (moved / ".chezmoiroot").write_text("elsewhere\n")
    assert "names home/bin/b" in check(moved).stdout


@pytest.mark.parametrize("content", ["nowhere\n", "../home\n", "/home\n", "home\nbin\n", "", " \n\t\n"])
def test_a_source_folder_that_holds_nothing_here_is_exit_2(moved, content):
    (moved / ".chezmoiroot").write_text(content)
    git(moved, "add", ".chezmoiroot")
    out = check(moved)
    assert out.returncode == 2, out.stdout
    assert ".chezmoiroot" in out.stderr


@pytest.mark.parametrize("content", ["\n home/ \n", "./home", "."])
def test_the_source_folder_is_read_as_chezmoi_reads_it(moved, content):
    (moved / ".chezmoiroot").write_text(content)
    git(moved, "add", ".chezmoiroot")
    out = check(moved)
    assert out.returncode == 0, out.stdout + out.stderr


def test_a_name_inside_a_longer_word_is_not_a_name(fixture):
    append(fixture / "tests" / "test-a.sh", "echo xbin/b bin/bb\n")
    assert check(fixture).returncode == 0


def test_a_core_path_needs_no_claim(fixture):
    (fixture / "lib").mkdir()
    (fixture / "lib" / "core2").write_text("c\n")
    append(fixture / "tests" / "coverage.map", "core lib/core2\n")
    append(fixture / "tests" / "test-a.sh", "source lib/core2\n")
    git(fixture, "add", "-A")
    assert check(fixture).returncode == 0


@pytest.mark.parametrize("line, message", [
    ("test-gone.sh bin/a", "names no suite in tests/: test-gone.sh"),
    ("test-a.sh bin/renamed-away", "glob bin/renamed-away matches no tracked file"),
    ("test-a.sh", "a line with no globs"),
])
def test_a_map_the_plugin_refuses_is_exit_2(fixture, line, message):
    append(fixture / "tests" / "coverage.map", line + "\n")
    out = check(fixture)
    assert out.returncode == 2
    assert message in out.stderr


def test_a_suite_with_no_line_is_exit_2(fixture):
    (fixture / "tests" / "test-c.sh").write_text("#!/bin/sh\n")
    git(fixture, "add", "tests/test-c.sh")
    out = check(fixture)
    assert out.returncode == 2
    assert "test-c.sh has no line in the map" in out.stderr


def inputs(root: Path, *map_file: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "NX_SUITES_MAP_FOR_TESTS"}
    return subprocess.run([node(), str(PLUGIN), "--inputs", str(root), *map(str, map_file)],
                          capture_output=True, text=True, env=env, timeout=60)


def test_inputs_prints_every_suite_of_the_real_tree_whole():
    # The real tree's output is over 70 KB: a process.exit right after the write cut it short.
    out = inputs(ROOT)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    suites = [p for p in (ROOT / "tests").iterdir() if re.match(r"test-.*\.(sh|py)$", p.name)]
    assert len(got) == len(suites)


def test_inputs_reads_the_given_map_instead_of_the_tree_s_own(fixture):
    own = json.loads(inputs(fixture).stdout)
    assert "{workspaceRoot}/bin/a" in own["suite-a"] and "{workspaceRoot}/core.sh" in own["suite-a"]
    other = fixture.parent / "other.map"
    other.write_text(MAP.replace("test-a.sh  bin/a", "test-a.sh  bin/b")
                     + "test-b.sh private_dot_local/bin/executable_tool\n")
    then = json.loads(inputs(fixture, other).stdout)
    assert "{workspaceRoot}/bin/b" in then["suite-a"] and "{workspaceRoot}/bin/a" not in then["suite-a"]
    assert then["suite-b"] == own["suite-b"] and then["suite-t"] == own["suite-t"]


def test_inputs_of_a_refused_map_is_exit_2(fixture):
    append(fixture / "tests" / "coverage.map", "test-nope.sh bin/a\n")
    out = inputs(fixture)
    assert out.returncode == 2
    assert "names no suite" in out.stderr


def tags(root: Path) -> dict:
    """{project: tags} as the plugin builds the graph for this root."""
    js = ("const s=require(process.argv[1]);const o={};"
          "for(const p of Object.values(s.buildProjects(process.argv[2])))o[p.name]=p.tags||[];"
          "process.stdout.write(JSON.stringify(o))")
    out = subprocess.run([node(), "-e", js, str(PLUGIN), str(root)], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_slow_line_tags_its_suites_and_claims_nothing(fixture):
    before = json.loads(inputs(fixture).stdout)
    append(fixture / "tests" / "coverage.map", "slow test-a.sh test-t.sh\n")
    got = tags(fixture)
    assert got["suite-a"] == ["tier:slow", "apply:post"] and got["suite-t"] == ["tier:slow", "apply:post"]
    assert got["suite-b"] == [], "a suite not named is in the fast tier"
    assert json.loads(inputs(fixture).stdout) == before, "a slow line adds no input"
    assert check(fixture).returncode == 0


def test_a_slow_line_naming_a_suite_that_does_not_exist_is_refused(fixture):
    append(fixture / "tests" / "coverage.map", "slow test-nope.sh\n")
    out = check(fixture)
    assert out.returncode == 2
    assert "slow names no suite in tests/: test-nope.sh" in out.stderr


def test_a_slow_line_naming_no_suite_is_refused(fixture):
    append(fixture / "tests" / "coverage.map", "slow\n")
    out = check(fixture)
    assert out.returncode == 2
    assert "a slow line naming no suite" in out.stderr


def test_a_critical_slow_suite_stays_in_pre_and_a_critical_fast_one_is_only_marked(fixture):
    before = json.loads(inputs(fixture).stdout)
    append(fixture / "tests" / "coverage.map", "slow test-a.sh test-t.sh\ncritical test-a.sh test-b.sh\n")
    got = tags(fixture)
    assert got["suite-a"] == ["tier:slow", "apply:critical"], "a critical slow suite is not left to post"
    assert got["suite-t"] == ["tier:slow", "apply:post"], "a slow suite not declared critical runs in post"
    assert got["suite-b"] == ["apply:critical"], "a critical fast suite takes no post tag"
    assert json.loads(inputs(fixture).stdout) == before, "a critical line adds no input"
    assert check(fixture).returncode == 0


def test_a_critical_line_naming_a_suite_that_does_not_exist_is_refused(fixture):
    append(fixture / "tests" / "coverage.map", "critical test-nope.sh\n")
    out = check(fixture)
    assert out.returncode == 2
    assert "critical names no suite in tests/: test-nope.sh" in out.stderr


def test_a_critical_line_naming_no_suite_is_refused(fixture):
    append(fixture / "tests" / "coverage.map", "critical\n")
    out = check(fixture)
    assert out.returncode == 2
    assert "a critical line naming no suite" in out.stderr


def suites_for(root: Path, *paths: str) -> subprocess.CompletedProcess:
    """`--suites-for` reads the map of the tree the plugin sits in, so a fixture gets its own copy."""
    plugin = root / "tools" / "nx" / "suites.js"
    if not plugin.exists():
        plugin.parent.mkdir(parents=True)
        shutil.copy(PLUGIN, plugin)
    env = {k: v for k, v in os.environ.items() if k != "NX_SUITES_MAP_FOR_TESTS"}
    return subprocess.run([node(), str(plugin), "--suites-for", *paths], capture_output=True, text=True,
                          env=env, timeout=60)


def test_a_path_maps_to_the_suite_that_claims_it_and_not_to_another(fixture):
    out = suites_for(fixture, "bin/a")
    assert out.returncode == 0, out.stderr
    got = out.stdout.split()
    assert "suite-a" in got and "suite-b" not in got
    assert got == ["suite-a", "suite-t"], "a `tree` suite whose globs match is assigned too"


def test_a_suite_file_claims_itself_and_two_paths_give_the_union_once(fixture):
    assert suites_for(fixture, "tests/test-b.sh").stdout.split() == ["suite-b"]
    assert suites_for(fixture, "bin/a", "bin/b", "tests/test-a.sh").stdout.split() == [
        "suite-a", "suite-b", "suite-t"]


def test_a_core_path_maps_to_every_suite(fixture):
    assert suites_for(fixture, "core.sh").stdout.split() == ["suite-a", "suite-b", "suite-t"]


def test_exempt_and_unclaimed_paths_assign_nothing_of_their_own(fixture):
    out = suites_for(fixture, "skip/x", "no/such/file")
    assert out.returncode == 0 and out.stdout == ""


def test_a_tree_star_star_suite_is_assigned_by_any_path(fixture):
    append(fixture / "tests" / "coverage.map", "tree test-t.sh **\n")
    assert suites_for(fixture, "no/such/file").stdout.split() == ["suite-t"]
    assert suites_for(fixture, "skip/x").stdout.split() == ["suite-t"]


def test_the_real_tree_core_path_maps_to_every_suite_and_a_tool_to_its_own():
    suites = sorted("suite-" + re.sub(r"\.(sh|py)$", "", p.name[len("test-"):])
                    for p in (HERE).glob("test-*") if p.suffix in (".sh", ".py"))
    assert sorted(suites_for(ROOT, "tests/git-isolated.gitconfig").stdout.split()) == suites
    tool = suites_for(ROOT, source_path("private_dot_local/bin/executable_alert-digest")).stdout.split()
    assert "suite-alert-digest" in tool and "suite-adr-lint" not in tool
    assert "suite-coverage-map" in tool, "a `tree **` suite is assigned by any path"


def test_suites_for_with_a_refused_map_is_exit_2_and_with_no_path_is_usage(fixture):
    append(fixture / "tests" / "coverage.map", "test-nope.sh bin/a\n")
    out = suites_for(fixture, "bin/a")
    assert out.returncode == 2 and "names no suite" in out.stderr
    bare = subprocess.run([node(), str(PLUGIN), "--suites-for"], capture_output=True, text=True, timeout=60)
    assert bare.returncode == 2 and "usage:" in bare.stderr


def test_usage_is_exit_2():
    out = subprocess.run([node(), str(PLUGIN)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 2
    assert "usage:" in out.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
