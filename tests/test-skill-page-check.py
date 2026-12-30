#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for setup/skill-page-check, and the check itself on this checkout: no skill page is over its
limit and `.skill-page-limits` is in order.

Run: python3 tests/apply-suites.py run suite-skill-page-check

The first test is the gate: the commit hook and `land` run this suite, so a commit or a merge that
leaves a long page is refused. tests/coverage.map gives the suite a `tree **` line, because a skill
page can be added anywhere in the tree. The other cases run the tool on a scratch checkout."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True      # loading the tool must leave no cache beside it
ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "setup" / "skill-page-check"
LIMIT = 14000
FRONT = "---\nname: demo\ndescription: Use when demonstrating.\n---\n"
PAGE = "dot_claude/skills/demo/SKILL.md"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def check(*args, env=ENV):
    """(exit status, the findings, stderr) of the tool run with `args`."""
    r = subprocess.run([sys.executable, str(TOOL), *map(str, args)], env=env, capture_output=True,
                       text=True, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.splitlines(), r.stderr


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], env=ENV, check=True, capture_output=True)


def page(root, name, size, fill="x"):
    """A skill page of exactly `size` bytes, front matter included, added to the index."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    body = size - len(FRONT.encode())
    width = len(fill.encode())
    path.write_text(FRONT + fill * (body // width) + "x" * (body % width), encoding="utf-8")
    assert path.stat().st_size == size
    git(root, "add", "--", name)


def checkout(path, listing=None):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    if listing is not None:
        (path / ".skill-page-limits").write_text(listing)
    return path


@pytest.fixture
def repo(tmp_path):
    return checkout(tmp_path / "repo")


def listing(root, *lines):
    (root / ".skill-page-limits").write_text("".join(line + "\n" for line in lines))


def over(name, size, limit):
    return "%s is %d bytes, over its limit of %d: move text to the skill's references/ folder" % (
        name, size, limit)


def test_this_checkout_is_within_its_limits():
    status, found, err = check(ROOT)
    assert (status, found, err) == (0, [], "")
    # A pass that read no page would say the same.
    skills = sorted((ROOT / source_path("dot_claude") / "skills").glob("*/SKILL.md"))
    assert skills
    loader = importlib.machinery.SourceFileLoader("skill_page_check", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("skill_page_check", loader))
    loader.exec_module(mod)
    assert {p.relative_to(ROOT).as_posix() for p in skills} <= set(mod.pages(str(ROOT)))


@pytest.mark.parametrize("path", [
    source_path("dot_claude/skills/demo/SKILL.md"), ".claude/skills/demo/SKILL.md",
    "overlay-skeleton/dot_claude/skills/demo/SKILL.md", "setup/.skill-page-limits",
    "setup/skill-page-check",
])
def test_a_commit_of_this_path_runs_this_suite(path):
    r = subprocess.run(["node", str(ROOT / "tools" / "nx" / "suites.js"), "--suites-for", path],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True)
    assert "suite-skill-page-check" in r.stdout.split()


def test_a_new_page_of_the_limit_passes(repo):
    page(repo, PAGE, LIMIT)
    assert check(repo) == (0, [], "")


def test_a_new_page_one_byte_over_is_refused(repo):
    page(repo, PAGE, LIMIT + 1)
    assert check(repo) == (1, [over(PAGE, LIMIT + 1, LIMIT)], "")


def test_bytes_are_counted_and_not_characters(repo):
    page(repo, PAGE, LIMIT + 1, fill="\u00e9")
    assert len((repo / PAGE).read_text(encoding="utf-8")) < LIMIT
    assert check(repo)[:2] == (1, [over(PAGE, LIMIT + 1, LIMIT)])


def test_a_listed_page_at_its_figure_passes(repo):
    page(repo, PAGE, 15000)
    listing(repo, "# long pages", "", "%s 15000" % PAGE)
    assert check(repo) == (0, [], "")


def test_a_listed_page_one_byte_over_its_figure_is_refused(repo):
    page(repo, PAGE, 15001)
    listing(repo, "%s 15000" % PAGE)
    assert check(repo)[:2] == (1, [over(PAGE, 15001, 15000)])


def test_a_listed_page_that_shrank_needs_a_lower_figure(repo):
    page(repo, PAGE, 14500)
    listing(repo, "%s 15000" % PAGE)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits:1: %s has shrunk to 14500 bytes: lower its figure from 15000 to 14500" % PAGE])


def test_a_line_for_a_page_within_the_limit_is_refused(repo):
    page(repo, PAGE, LIMIT)
    listing(repo, "%s 15000" % PAGE)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits:1: %s is 14000 bytes, within the 14000-byte limit: delete the line" % PAGE])


@pytest.mark.parametrize("how", ["never there", "removed from the disk", "not in the index"])
def test_a_line_for_a_page_that_is_gone_is_refused(repo, how):
    if how != "never there":
        page(repo, PAGE, 15000)
    if how == "removed from the disk":
        (repo / PAGE).unlink()
    if how == "not in the index":
        git(repo, "rm", "-q", "--cached", "--", PAGE)
    listing(repo, "%s 15000" % PAGE)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits:1: %s is gone, or is no skill page of this checkout: delete the line" % PAGE])


@pytest.mark.parametrize("line", ["PAGE", "PAGE 15000 more", "PAGE 15k", "PAGE -1", "PAGE 15,000"])
def test_a_malformed_line_is_refused(repo, line):
    line = line.replace("PAGE", PAGE)
    listing(repo, line)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits:1: not a line of the form `<path> <bytes>`: %s" % line])


def test_a_doubled_line_is_refused(repo):
    page(repo, PAGE, 15000)
    listing(repo, "%s 15000" % PAGE, "%s 16000" % PAGE)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits:2: %s is listed twice (first on line 1): delete one line" % PAGE])


@pytest.mark.parametrize("name", [
    "SKILL.md", ".claude/skills/demo/SKILL.md", "elsewhere/deep/down/SKILL.md",
    "dot_claude/skills/demo/SKILL.md.tmpl", "dot_claude/skills/demo/private_SKILL.md",
    "dot_claude/skills/demo/readonly_SKILL.md",
])
def test_a_page_is_covered_wherever_and_however_it_is_spelled(repo, name):
    page(repo, name, LIMIT + 1)
    assert check(repo)[:2] == (1, [over(name, LIMIT + 1, LIMIT)])


def test_another_checkout_is_judged_by_its_own_list_under_a_hook(tmp_path):
    mine = checkout(tmp_path / "mine")
    other = checkout(tmp_path / "other")
    page(other, "skills/own/SKILL.md", 15000)
    listing(other, "skills/own/SKILL.md 15000")
    # A hook of `mine` runs with these set; the answer is still about `other`.
    hook = dict(ENV, GIT_DIR=str(mine / ".git"), GIT_WORK_TREE=str(mine),
                GIT_INDEX_FILE=str(mine / ".git" / "index"))
    assert check(other, env=hook) == (0, [], "")
    page(other, "skills/new/SKILL.md", LIMIT + 1)
    assert check(other, env=hook)[:2] == (1, [over("skills/new/SKILL.md", LIMIT + 1, LIMIT)])


@pytest.fixture
def setup_list(repo):
    """The list in setup/, where a checkout keeps it whose top is no source folder."""
    (repo / "setup").mkdir()
    return lambda *lines: (repo / "setup" / ".skill-page-limits").write_text("".join(x + "\n" for x in lines))


def test_the_list_is_read_from_setup_too(repo, setup_list):
    page(repo, "home/" + PAGE, 15000)
    setup_list("home/%s 15000" % PAGE)
    assert check(repo) == (0, [], "")


def test_a_finding_names_the_list_where_it_lies(repo, setup_list):
    page(repo, PAGE, LIMIT)
    setup_list("%s 15000" % PAGE, "one two three")
    assert check(repo)[:2] == (1, [
        "setup/.skill-page-limits:2: not a line of the form `<path> <bytes>`: one two three",
        "setup/.skill-page-limits:1: %s is 14000 bytes, within the 14000-byte limit: delete the line" % PAGE])


def test_the_list_in_setup_comes_first_and_a_second_one_is_refused(repo, setup_list):
    page(repo, PAGE, 15000)
    setup_list("%s 15000" % PAGE)
    listing(repo, "%s 14500" % PAGE)
    assert check(repo)[:2] == (1, [
        ".skill-page-limits: not read, since setup/.skill-page-limits is there: move its lines there and delete it"])


def test_a_setup_folder_without_a_list_leaves_the_one_at_the_top(repo):
    (repo / "setup").mkdir()
    page(repo, PAGE, 15000)
    listing(repo, "%s 15000" % PAGE)
    assert check(repo) == (0, [], "")


def test_a_folder_that_is_no_checkout_root_cannot_be_checked(repo):
    (repo / "below").mkdir()
    status, found, err = check(repo / "below")
    assert (status, found) == (2, [])
    assert "not the root of a Git checkout" in err


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
