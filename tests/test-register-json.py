#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `register list --json`, `register stats --json` and `register health --json`.

Run: python3 tests/apply-suites.py run suite-register-json
 or: uv run --script tests/test-register-json.py [-k <pattern>]

What is held: `list --json` prints one JSON array with one object per selected entry (`--open`,
`--status` and `--match` select as the text list does; an empty selection is `[]`), each with the
keys id, status, owner, title, folder, tasks_open, tasks_total (counted inside `### Tasks` only),
last_history (the newest date among History's `### YYYY-MM-DD` headings, `- **YYYY-MM-DD` list
items (only in a History with no dated heading) and paragraphs opening with a date), bytes, over_rolloff (past the roll-history limit), done (the first sentence of the
Definition of done) and next (the first Next action paragraph). `health --json` prints an array of
{id, kind, text} whose `text` values are exactly the lines the text report prints, in order, and
whose kinds name the finding. `stats --json` prints one object of status -> count (a status with no entries is absent) plus
`total`. The text output of each verb is unchanged by the flag.

Each case runs against a scratch repository; register runs as a subprocess."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
REG = os.environ.get("REGISTER_BIN", str(HERE.parent / source_path("private_dot_local/bin/executable_register")))
GITENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def reg(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run([sys.executable, REG, "--root", str(root), *args],
                          capture_output=True, text=True, env=env)


def entry(root, eid, status="ready", title="Thing", extra="", next_="Keep going.", body=None,
          history="### 2026-11-02 (09:00) — first\n\nx\n\n### 2026-11-05 (10:00) — second\n\ny\n",
          closed=False):
    if body is None:
        body = ("### Definition of done\n\nCloses when   the thing\nis shipped. And then more.\n\n"
                "Second paragraph.\n\n### Tasks\n\n- [ ] one\n- [x] two\n- [X] three\n\n"
                "### Notes\n\n- [ ] not a task of this entry\n")
    d = root / "closed" if closed else root
    d.mkdir(parents=True, exist_ok=True)
    (d / (eid + ".md")).write_text(
        "---\nid: %s\ntitle: %s\nstatus: %s\nowner: bob\n%s---\n\n# %s — %s\n\n## Next action\n\n%s\n"
        "\nolder paragraph\n\n## Body\n\n%s\n## History\n\n%s" % (eid, title, status, extra, eid,
                                                                    title, next_, body, history))


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "docs" / "register"
    (tmp_path / ".git").mkdir()
    entry(r, "ABC-0001", "active", "First")
    entry(r, "ABC-0002", "ready", "Second", next_="Line one\nline two.", body="no sections\n",
          history="")
    entry(r, "ABC-0003", "done", "Third", closed=True)
    return r


def listing(root, *args):
    p = reg(root, "list", "--json", *args)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_one_object_per_entry_with_every_key(root):
    out = listing(root)
    assert [e["id"] for e in out] == ["ABC-0001", "ABC-0002", "ABC-0003"]
    assert sorted(out[0]) == sorted(["id", "status", "owner", "title", "folder", "tasks_open",
                                     "tasks_total", "last_history", "bytes", "over_rolloff",
                                     "done", "next"])
    one = out[0]
    assert (one["status"], one["owner"], one["title"]) == ("active", "bob", "First")
    assert one["bytes"] == (root / "ABC-0001.md").stat().st_size
    assert one["over_rolloff"] == 0


def test_tasks_are_counted_inside_the_tasks_subsection_only(root):
    one = listing(root)[0]
    assert (one["tasks_open"], one["tasks_total"]) == (1, 3)     # the Notes box is not counted
    assert (listing(root)[1]["tasks_open"], listing(root)[1]["tasks_total"]) == (0, 0)


def test_done_is_the_first_sentence_whitespace_collapsed(root):
    out = listing(root)
    assert out[0]["done"] == "Closes when the thing is shipped."
    assert out[1]["done"] == ""


def test_done_reads_the_list_s_name_as_another_name_for_the_section(tmp_path, monkeypatch):
    # The names come from the list the handing-over tools share; a missing list leaves only
    # today's heading, and an entry with both headings reads the older one.
    r = tmp_path / "docs" / "register"
    entry(r, "ABC-0001", "active", "New name",
          body="### Done when\n\nIt ships. Then more.\n\n### Tasks\n")
    entry(r, "ABC-0002", "active", "Both",
          body="### Definition of done\n\nOld.\n\n### Done when\n\nNew.\n")
    forms = tmp_path / "forms.json"
    forms.write_text('{"required": {"active_entry": "Done when", "closed_entry": "Proof"}}')
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(forms))
    assert [e["done"] for e in listing(r)] == ["It ships.", "Old."]
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(tmp_path / "missing.json"))
    assert [e["done"] for e in listing(r)] == ["", "Old."]
    forms.write_text("not json")
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(forms))
    assert [e["done"] for e in listing(r)] == ["", "Old."]


def test_an_html_comment_is_not_content(tmp_path):
    # The register template's placeholder is an HTML comment; carried into a readout's table, a
    # stray `<!--` hides the rest of the rendered document.
    r = tmp_path / "docs" / "register"
    entry(r, "ABC-0001", "idea", "Placeholder",
          body="### Definition of done\n\n<!-- NOT WRITTEN. Say what closes it.\n-->\n\n### Tasks\n")
    entry(r, "ABC-0002", "idea", "Inline", next_="Do <!-- aside --> the thing. <!-- unclosed",
          body="### Definition of done\n\nShipped <!-- a note --> and used.\n")
    out = listing(r)
    assert out[0]["done"] == ""
    assert out[1]["done"] == "Shipped and used."
    assert out[1]["next"] == "Do the thing."


def test_next_is_the_first_paragraph_whitespace_collapsed(root):
    out = listing(root)
    assert out[0]["next"] == "Keep going."
    assert out[1]["next"] == "Line one line two."


def test_last_history_is_the_last_dated_heading(root):
    out = listing(root)
    assert out[0]["last_history"] == "2026-11-05"
    assert out[1]["last_history"] == ""


PARAGRAPHS = ("### 2026-10-01 — an early heading\n\nx\n\n"
              "2026-11-20 12:45 — a dated paragraph,\nwrapped onto a second line.\n\n"
              "2026-11-23 09:00 — the newest.\n\n"
              "A paragraph that cites 2026-12-01 mid-line.\n"
              "2026-12-02 opens a line inside a paragraph, so it dates nothing.\n\n"
              "```\n\n2026-12-03 inside a fence\n```\n")


@pytest.mark.parametrize("history,want", [
    (PARAGRAPHS, "2026-11-23"),
    ("2026-11-04 10:00 — the only entry, as a paragraph\n", "2026-11-04"),
    ("- **2026-12-02 (15:46):** filed\n- **2026-12-03 (06:31):** next item\n", "2026-12-03"),
    ("### 2026-11-01 — x\n\n- a plain list item\n- 2026-12-05 not bold, so not an entry\n",
     "2026-11-01"),
    ("### 2026-11-01 — lessons\n\n- **2026-12-06**, a lesson listed under a heading\n", "2026-11-01"),
    ("2026-11-01 10:00 — a paragraph\n\n- **2026-12-06**, a list item beside it\n", "2026-12-06"),
    ("### 2026-11-09 — newer, but first\n\nx\n\n### 2026-11-02 — older\n\ny\n", "2026-11-09"),
    ("### Notes\n\nno date\n\n### 2026-11-07 — dated\n", "2026-11-07"),
])
def test_last_history_reads_headings_and_dated_paragraphs(tmp_path, history, want):
    r = tmp_path / "docs" / "register"
    (tmp_path / ".git").mkdir()
    entry(r, "ABC-0001", history=history)
    assert listing(r)[0]["last_history"] == want


def test_a_date_after_the_history_section_is_not_history(tmp_path):
    r = tmp_path / "docs" / "register"
    (tmp_path / ".git").mkdir()
    entry(r, "ABC-0001", history="### 2026-11-02 — x\n\n## Appendix\n\n2026-12-09 not History\n")
    assert listing(r)[0]["last_history"] == "2026-11-02"


def test_over_rolloff_counts_bytes_past_the_roll_history_limit(root):
    entry(root, "ABC-0009", "active", "Big", history="### 2026-11-02 (09:00) — big\n\n"
          + "x" * (250 * 1024) + "\n")
    big = [e for e in listing(root) if e["id"] == "ABC-0009"][0]
    assert big["over_rolloff"] == big["bytes"] - 250 * 1024 > 0


def test_open_status_and_match_select_as_the_text_list_does(root):
    assert [e["id"] for e in listing(root, "--open")] == ["ABC-0001", "ABC-0002"]
    assert [e["id"] for e in listing(root, "--status", "done")] == ["ABC-0003"]
    assert [e["id"] for e in listing(root, "--match", "second")] == ["ABC-0002"]
    assert listing(root, "--status", "dropped") == []


def test_folder_is_the_folder_artifact(root):
    entry(root, "ABC-0010", "active", "Foldered",
          extra="artifacts:\n  - folder:docs/initiatives/ABC-0010-x/\n")
    got = [e for e in listing(root) if e["id"] == "ABC-0010"][0]
    assert got["folder"] == "docs/initiatives/ABC-0010-x/"
    assert listing(root)[0]["folder"] == ""


def test_text_list_is_unchanged_by_the_flag_existing(root):
    p = reg(root, "list", "--open")
    assert p.stdout.splitlines()[0].startswith("ABC-0001  active")
    assert not p.stdout.lstrip().startswith("[")


def commit_old(base, folder, date="2020-01-01T00:00:00"):
    (base / folder).mkdir(parents=True, exist_ok=True)
    (base / folder / "f.md").write_text("x\n")
    env = {**os.environ, **GITENV, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "init", "-q"], cwd=base, env=env, check=True)
    subprocess.run(["git", "add", "."], cwd=base, env=env, check=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qm", "x"], cwd=base,
                   env=env, check=True)


@pytest.fixture
def stale(tmp_path):
    base = tmp_path / "repo"
    r = base / "docs" / "register"
    commit_old(base, "docs/initiatives/ABC-0001-q")
    entry(r, "ABC-0001", "active", "Quiet", extra="artifacts:\n  - folder:docs/initiatives/ABC-0001-q/\n")
    entry(r, "ABC-0002", "standing", "Overdue",
          extra="cadence: weekly\nverified: 2020-01-01\n")
    entry(r, "ABC-0003", "standing", "Overdue reported",
          extra="cadence: weekly\nverified: 2020-01-01\noverdue: report\n")
    entry(r, "ABC-0004", "active", "Never committed",
          extra="artifacts:\n  - folder:docs/initiatives/ABC-0004-none/\n")
    return r


def health(root, *args):
    return reg(root, "health", *args)


def test_health_json_kinds_and_ids(stale):
    p = health(stale, "--json")
    assert p.returncode == 0, p.stderr
    got = {(f["id"], f["kind"]) for f in json.loads(p.stdout)}
    assert ("ABC-0001", "quiet-folder") in got
    assert ("ABC-0004", "quiet-folder") in got
    assert ("ABC-0002", "standing") in got
    assert ("ABC-0003", "standing-overdue") in got


def test_health_json_text_equals_the_text_output(stale):
    for extra in ([], ["--mentions"]):
        text = health(stale, *extra).stdout.splitlines()
        js = json.loads(health(stale, "--json", *extra).stdout)
        assert [f["text"] for f in js] == text
        assert len(text) >= 4


def test_health_json_of_a_clean_register_is_an_empty_array(tmp_path):
    r = tmp_path / "docs" / "register"
    (tmp_path / ".git").mkdir()
    entry(r, "ABC-0001", "ready", "Fine")
    p = health(r, "--json")
    assert json.loads(p.stdout) == []
    assert health(r).stdout == "health: nothing to report\n"


def test_health_json_ids_are_null_where_no_entry_is_meant(stale):
    entry(stale, "ABC-0005", "ready", "Foreign", extra="relates: ZZZ-0001\n")
    js = json.loads(health(stale, "--json").stdout)
    foreign = [f for f in js if f["kind"] == "unresolved-foreign"]
    assert foreign and all(f["id"] is None for f in foreign)


def test_health_json_names_each_relation_kind(stale):
    entry(stale, "ABC-0007", "done", "Closed parent", closed=True)
    entry(stale, "ABC-0008", "ready", "Child", extra="part-of: ABC-0007\n")
    entry(stale, "ABC-0009", "blocked", "Gated", extra="gate: ABC-0007\n")
    kinds = {(f["id"], f["kind"]) for f in json.loads(health(stale, "--json").stdout)}
    assert ("ABC-0008", "child-of-closed") in kinds
    assert ("ABC-0009", "gate-closed") in kinds
    assert ("ABC-0009", "gate-untyped") in kinds


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))


# --- stats --json -------------------------------------------------------------------------------

def test_stats_json_is_status_counts_plus_total(root):
    p = reg(root, "stats", "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"active": 1, "ready": 1, "done": 1, "total": 3}


def test_stats_json_counts_what_the_selection_selects(root):
    p = reg(root, "stats", "--json", "--open")
    assert json.loads(p.stdout) == {"active": 1, "ready": 1, "total": 2}


def test_stats_text_output_is_byte_identical(root):
    expected = "active       1\nready        1\ndone         1\ntotal        3\n"
    assert reg(root, "stats").stdout == expected
    assert reg(root, "stats", "--open").stdout == "active       1\nready        1\ntotal        2\n"


def test_stats_json_counts_an_entry_with_no_status_as_the_text_does(root):
    # no `status:` line: the text output counts it under the empty label, so the JSON must too
    (root / "ABC-0009.md").write_text("---\nid: ABC-0009\ntitle: No status\nowner: bob\n---\n\n"
                                      "# ABC-0009\n\n## Next action\n\nx\n")
    p = reg(root, "stats", "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"": 1, "active": 1, "ready": 1, "done": 1, "total": 4}
    text = reg(root, "stats").stdout
    assert "  (outside the vocabulary)" in text and text.splitlines()[-2].split() == ["1", "(outside", "the", "vocabulary)"]
