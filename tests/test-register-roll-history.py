#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `register roll-history`, the one verb of `register` that writes.

Run: python3 tests/apply-suites.py run suite-register-roll-history
 or: uv run --script tests/test-register-roll-history.py [-k <pattern>]

What is held: an entry over the limit has its oldest whole days moved, in file order and verbatim
but for re-based relative links, into `reference/history-<first>-to-<last>.md` files in its
initiative folder, each under the limit; the newest day stays; no day is split, even where the
History's early blocks are out of date order; the entry's History opens with a list of the files
and the folder README lists them; a second roll extends both lists. It refuses, writing nothing,
an entry with no folder, a History preamble it did not write, a day bigger than the limit and a
History with no cut. A write that fails part way is undone.

Every case runs against a scratch repository (a directory holding `.git`) with small limits.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
REG = os.environ.get("REGISTER_BIN", str(HERE.parent / source_path("private_dot_local/bin/executable_register")))
FOLDER = "docs/initiatives/ABC-0001-thing"
FILLER = "Measured and recorded. " * 18   # about 400 bytes a block


def block(date, time, extra=""):
    return "### %s (%s) — work on %s\n\n%s%s\n\n" % (date, time, date, FILLER, extra)


def day(n):
    return "2026-11-%02d" % n


def make(tmp, blocks, folder=True, preamble="\n", readme="# ABC-0001\n\n## Documents\n\n- x\n"):
    (tmp / ".git").mkdir(exist_ok=True)
    reg = tmp / "docs/register"
    reg.mkdir(parents=True, exist_ok=True)
    (reg / "ABC-0002-other.md").write_text(
        "---\nid: ABC-0002\ntitle: Other\nstatus: idea\n---\n\n# ABC-0002 — Other\n")
    arts = "artifacts:\n  - folder:%s/\n" % FOLDER if folder else ""
    text = ("---\nid: ABC-0001\ntitle: Thing\nstatus: active\n%s---\n\n# ABC-0001 — Thing\n\n"
            "## Next action\n\nKeep going.\n\n## History\n%s%s" % (arts, preamble, "".join(blocks)))
    entry = reg / "ABC-0001-thing.md"
    entry.write_text(text)
    if folder:
        (tmp / FOLDER / "specs").mkdir(parents=True, exist_ok=True)
        (tmp / FOLDER / "specs/s.md").write_text("# s\n")
        (tmp / FOLDER / "README.md").write_text(readme)
    return entry


def run(tmp, *args):
    return subprocess.run([sys.executable, REG, "roll-history", "ABC-0001", "--root",
                           str(tmp / "docs/register"), "--limit-kb", "8", "--keep-kb", "4", *args],
                          capture_output=True, text=True)


def headings(text):
    return re.findall(r"^### .*$", text, re.M)


def history_of(text):
    return text.split("\n## History\n", 1)[1]


def moved_files(tmp):
    ref = tmp / FOLDER / "reference"
    return sorted(ref.glob("history-*.md")) if ref.is_dir() else []


def days_of(text):
    return {h.split()[1] for h in headings(text)}


def standard(n_days=30):
    return [block(day(d), "%02d:00" % h) for d in range(1, n_days + 1) for h in (9, 15)]


def test_moves_oldest_days_and_keeps_the_newest(tmp_path):
    blocks = standard()
    entry = make(tmp_path, blocks)
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    files = moved_files(tmp_path)
    assert files, r.stdout
    for f in files:
        assert f.stat().st_size <= 8 * 1024, f
    after = entry.read_text()
    assert len(after.encode()) <= 4 * 1024 + 1024   # keep, plus the pointer list's allowance
    assert day(30) in days_of(after)
    # Every heading, once, in the original order, across the files then the entry.
    moved = [h for f in files for h in headings(history_of(f.read_text()))]
    assert moved + headings(history_of(after)) == headings("".join(blocks))
    # Each file is named for its range and says so.
    for f in files:
        first, last = re.fullmatch(r"history-(.*)-to-(.*)\.md", f.name).groups()
        ds = sorted(days_of(f.read_text()))
        assert (ds[0], ds[-1]) == (first, last)


def test_no_day_is_split(tmp_path):
    make(tmp_path, standard())
    assert run(tmp_path).returncode == 0
    entry = (tmp_path / "docs/register/ABC-0001-thing.md").read_text()
    sets = [days_of(f.read_text()) for f in moved_files(tmp_path)] + [days_of(history_of(entry))]
    for i, a in enumerate(sets):
        for b in sets[i + 1:]:
            assert not a & b


def test_lists_in_the_entry_and_the_readme_resolve(tmp_path):
    entry = make(tmp_path, standard())
    assert run(tmp_path).returncode == 0
    text = entry.read_text()
    readme = (tmp_path / FOLDER / "README.md").read_text()
    for f in moved_files(tmp_path):
        links = re.findall(r"\]\(([^)]*%s)\)" % re.escape(f.name), history_of(text))
        assert len(links) == 1 and (entry.parent / links[0]).resolve() == f.resolve()
        assert "](reference/%s)" % f.name in readme
    assert "## Reference" in readme and readme.startswith("# ABC-0001\n\n## Documents\n\n- x\n")


def test_out_of_order_early_blocks_move_together(tmp_path):
    early = [block(day(3), "09:00"), block(day(1), "09:00"), block(day(2), "09:00"),
             block(day(3), "10:00")]
    make(tmp_path, early + [block(day(d), "09:00") for d in range(4, 30)])
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    first = moved_files(tmp_path)[0]
    assert first.name.startswith("history-%s-to-" % day(1))
    assert headings(history_of(first.read_text()))[:4] == headings("".join(early))


def test_refuses_a_history_with_no_cut(tmp_path):
    entry = make(tmp_path, [block(day(29), "09:00")] + standard(28) + [block(day(29), "10:00")])
    before = entry.read_text()
    r = run(tmp_path)
    assert r.returncode == 1 and "no cut" in r.stderr
    assert entry.read_text() == before and not moved_files(tmp_path)


def test_relative_links_are_rebased_and_code_is_not(tmp_path):
    extra = ("[spec](../initiatives/ABC-0001-thing/specs/s.md) [other](ABC-0002-other.md#x) "
             "[web](https://example.org/a.md) [here](#anchor) `[code](ABC-0002-other.md)`\n\n"
             "```\n[fenced](ABC-0002-other.md)\n```")
    blocks = [block(day(1), "09:00", extra)] + standard()[2:]
    make(tmp_path, blocks)
    assert run(tmp_path).returncode == 0
    f = moved_files(tmp_path)[0]
    text = f.read_text()
    spec = re.search(r"\[spec\]\(([^)]*)\)", text).group(1)
    other = re.search(r"\[other\]\(([^)#]*)#x\)", text).group(1)
    assert (f.parent / spec).resolve() == (tmp_path / FOLDER / "specs/s.md").resolve()
    assert (f.parent / other).resolve() == (tmp_path / "docs/register/ABC-0002-other.md").resolve()
    assert "[web](https://example.org/a.md)" in text and "[here](#anchor)" in text
    assert "`[code](ABC-0002-other.md)`" in text and "[fenced](ABC-0002-other.md)" in text
    assert "relative links re-based" in text


def test_under_the_limit_moves_nothing(tmp_path):
    entry = make(tmp_path, standard(3))
    before = entry.read_text()
    r = run(tmp_path)
    assert r.returncode == 0 and "nothing to move" in r.stdout
    assert entry.read_text() == before and not moved_files(tmp_path)


def test_refuses_an_entry_with_no_folder(tmp_path):
    entry = make(tmp_path, standard(), folder=False)
    before = entry.read_text()
    r = run(tmp_path)
    assert r.returncode == 1 and "folder" in r.stderr and entry.read_text() == before


def test_refuses_a_preamble_it_did_not_write(tmp_path):
    entry = make(tmp_path, standard(), preamble="\nSome note about the History.\n\n")
    before = entry.read_text()
    r = run(tmp_path)
    assert r.returncode == 1 and "pointer list" in r.stderr and entry.read_text() == before


def test_refuses_a_day_bigger_than_the_limit(tmp_path):
    huge = [block(day(1), "%02d:%02d" % (h, m)) for h in range(9, 12) for m in range(0, 60, 5)]
    entry = make(tmp_path, huge + standard()[2:])
    before = entry.read_text()
    r = run(tmp_path)
    assert r.returncode == 1 and "between two cuts" in r.stderr
    assert entry.read_text() == before and not moved_files(tmp_path)


def test_dry_run_writes_nothing(tmp_path):
    entry = make(tmp_path, standard())
    before = entry.read_text()
    r = run(tmp_path, "--dry-run")
    assert r.returncode == 0 and "would move" in r.stdout
    assert entry.read_text() == before and not (tmp_path / FOLDER / "reference").exists()


def test_a_second_roll_extends_both_lists(tmp_path):
    entry = make(tmp_path, standard())
    assert run(tmp_path).returncode == 0
    first = moved_files(tmp_path)
    more = "".join(block("2026-12-%02d" % d, "%02d:00" % h) for d in range(1, 30) for h in (9, 15))
    entry.write_text(entry.read_text() + more)
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    files = moved_files(tmp_path)
    assert len(files) > len(first) and set(first) <= set(files)
    text, readme = entry.read_text(), (tmp_path / FOLDER / "README.md").read_text()
    assert history_of(text).count("is in this entry's initiative folder") == 1
    for f in files:
        assert "`%s`" % f.name in history_of(text) and "](reference/%s)" % f.name in readme
    assert readme.count("## Reference") == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")
def test_a_failed_write_is_undone(tmp_path):
    entry = make(tmp_path, standard())
    readme = tmp_path / FOLDER / "README.md"
    before, readme_before = entry.read_text(), readme.read_text()
    readme.chmod(0o444)
    try:
        r = run(tmp_path)
    finally:
        readme.chmod(0o644)
    assert r.returncode == 1 and "every write undone" in r.stderr
    assert entry.read_text() == before and readme.read_text() == readme_before
    assert not (tmp_path / FOLDER / "reference").exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"] + sys.argv[1:]))
