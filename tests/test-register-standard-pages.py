#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the pages of skill register-standard: the new form's standard is on SKILL.md, the old
form's numbered sections are on pages under references/, and each page stays small enough to load.

Run: python3 tests/apply-suites.py run test-register-standard-pages.py

What is held:
  1. Every page of the skill (SKILL.md and each markdown file under references/, found by listing
     the folder) is under 14,000 bytes, front matter counted.
  2. Each heading `## 0.` to `## 13.` is on exactly one page, and SKILL.md holds none.
  3. A page that holds a name of the form `references/<name>.md` has such a page beside it.
  4. The description is at most 1,000 bytes and holds each of the 16 terms the skill loads on.
Each check is also run on a made-up skill that breaks it, which it must refuse: a check that
passes everything would pass on the real pages too."""
import re
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / source_path("dot_claude") / "skills" / "register-standard"

PAGE_CAP = 14000
DESCRIPTION_CAP = 1000
# Each term as the description must hold it: its exact characters, without quotation marks or
# backticks around it.
TERMS = (
    # the new form
    "state.md", "INTENT.md", "register log", "clean start", "friction", "is this done?",
    # the old form
    "closed/", "closure condition", "ALIGNMENT REQUIRED", "TRIAGE REQUIRED", "close this entry",
    # both
    "docs/register/", "file a register entry", "register next", "register list", "register-lint",
)
NUMBERED = re.compile(r"^## (\d+)\. ", re.M)
PAGE_NAME = re.compile(r"references/([A-Za-z0-9_.-]+)\.md")


def pages(skill: Path) -> dict:
    """Every page that exists: SKILL.md and each markdown file under references/."""
    found = {"SKILL.md": skill / "SKILL.md"}
    for p in sorted((skill / "references").rglob("*.md")):
        found[str(p.relative_to(skill))] = p
    return found


def oversize(skill: Path) -> list:
    return [n for n, p in pages(skill).items() if len(p.read_bytes()) >= PAGE_CAP]


def fence_free(text: str) -> str:
    """The text with fenced code blocks blanked, so a `## ` line inside one is not a heading."""
    return re.sub(r"^```.*?^```", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S | re.M)


def section_placement(skill: Path) -> list:
    """What is wrong with where the numbered headings sit; an empty list when each of 0 to 13 is on
    exactly one page and SKILL.md holds none."""
    where = {}
    for name, p in pages(skill).items():
        for m in NUMBERED.finditer(fence_free(p.read_text())):
            where.setdefault(int(m.group(1)), []).append(name)
    problems = []
    for n in range(14):
        homes = where.get(n, [])
        if len(homes) != 1:
            problems.append("section %d is on %d pages: %s" % (n, len(homes), homes))
    for n, homes in where.items():
        if "SKILL.md" in homes:
            problems.append("SKILL.md holds the heading of section %d" % n)
        if n > 13:
            problems.append("a heading numbered %d is on %s" % (n, homes))
    return problems


def dangling(skill: Path) -> list:
    """Each `references/<name>.md` named on a page of the skill that is not a page of the skill.
    No other form of name is read."""
    have = {str(p.relative_to(skill / "references"))[:-3] for p in (skill / "references").rglob("*.md")}
    out = []
    for name, p in pages(skill).items():
        for m in PAGE_NAME.finditer(p.read_text()):
            if m.group(1) not in have:
                out.append("%s names references/%s.md" % (name, m.group(1)))
    return out


def description(skill: Path) -> str:
    text = (skill / "SKILL.md").read_text()
    front = text.split("\n---\n", 1)[0]
    m = re.search(r"^description: '((?:[^']|'')*)'\s*$", front, re.M)
    assert m, "description is not a single-quoted one-line value"
    return m.group(1).replace("''", "'")


def description_problems(skill: Path) -> list:
    d = description(skill)
    out = []
    if len(d.encode()) > DESCRIPTION_CAP:
        out.append("description is %d bytes" % len(d.encode()))
    out += ["description lacks %r" % t for t in TERMS if t not in d]
    return out


# A made-up skill that breaks every check, and a mended copy of it.
def make_skill(root: Path, *, big=False, numbered=("0", "1"), ghost=None, terms=True) -> Path:
    desc = " ".join(TERMS) if terms else "nothing"
    (root / "references").mkdir(parents=True)
    body = "x" * (PAGE_CAP if big else 10)
    (root / "SKILL.md").write_text("---\nname: s\ndescription: '%s'\n---\n\n%s\n" % (desc, body))
    (root / "references" / "a.md").write_text(
        "".join("## %s. Heading\n\ntext\n\n" % n for n in numbered)
        + ("See `references/%s.md`.\n" % ghost if ghost else ""))
    return root


def test_the_check_of_size_can_fail(tmp_path):
    assert oversize(make_skill(tmp_path / "ok")) == []
    assert oversize(make_skill(tmp_path / "big", big=True)) == ["SKILL.md"]


def test_the_check_of_sections_can_fail(tmp_path):
    ok = make_skill(tmp_path / "ok", numbered=[str(n) for n in range(14)])
    assert section_placement(ok) == []
    assert section_placement(make_skill(tmp_path / "few", numbered=("0", "1")))
    twice = make_skill(tmp_path / "twice", numbered=[str(n) for n in range(14)])
    (twice / "references" / "b.md").write_text("## 3. Again\n")
    assert section_placement(twice)
    held = make_skill(tmp_path / "held", numbered=[str(n) for n in range(14)])
    (held / "SKILL.md").write_text((held / "SKILL.md").read_text() + "\n## 5. Here\n")
    assert section_placement(held)


def test_the_check_of_names_can_fail(tmp_path):
    assert dangling(make_skill(tmp_path / "ok", ghost="a")) == []
    assert dangling(make_skill(tmp_path / "bad", ghost="nowhere-at-all")) == [
        "references/a.md names references/nowhere-at-all.md"]


def test_the_check_of_the_description_can_fail(tmp_path):
    assert description_problems(make_skill(tmp_path / "ok")) == []
    assert description_problems(make_skill(tmp_path / "bare", terms=False))


def test_every_page_is_under_the_cap():
    assert oversize(SKILL) == [], "pages of %d bytes or more" % PAGE_CAP


def test_each_numbered_section_is_on_one_page_and_not_on_skill_md():
    assert section_placement(SKILL) == []


def test_every_name_of_a_page_is_a_page():
    assert dangling(SKILL) == []


def test_the_description_is_short_and_holds_the_terms():
    assert description_problems(SKILL) == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
