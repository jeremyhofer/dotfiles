#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for fleet-readout, the fixed format of the week, usage, fleet and closure readouts.

Run: python3 tests/apply-suites.py run suite-fleet-readout
 or: uv run --script tests/test-fleet-readout.py [-k <pattern>]
The cases run on pytest-xdist workers (DOTFILES_SUITE_WORKERS, else min(8, CPUs)): each case starts
several child tools (fleet-readout, register, fleet-decl, git, yq), so the suite is bound by process
starts, and parallel workers bring it under the per-suite budget. The cases share no state.

What is held: each verb renders its fixture data (tests/fixtures/fleet-readout/<verb>.json) to the
byte-for-byte expected markdown (<verb>.md); the output is the same on a second run; `--json` prints
the validated data; data that is wrong (the wrong verb, a missing or reordered section, an unknown
block kind or key, a required slot dropped) exits 2 with a message on stderr; a verb without
--from-json (week) collects its data; `closure`, `fleet`, `usage` and `week` collect
their data, which the closure-collection, fleet-collection, usage-collection and week-collection cases below hold. `lint` passes a readout whose every slot is
filled (a slot paragraph by one or more lines, an inline slot by text in place), and refuses, with
a finding naming the line, each of: an unfilled slot, a slot filled with nothing (paragraph and
inline), one changed table cell, a renamed section heading, swapped sections, a deleted row, an
extra `##` heading, edited embedded data, removed embedded data, and embedded data that is valid
JSON with its hash right but no longer valid for its verb. A `-->` inside the data cannot close the
comment. A usage error or an unreadable file exits 2.

`trend` (the series readout, its cases below the week collection's) holds: bucketing by day, week and
month (a day lands in its bucket at both edges and across a month boundary, weeks start on the reset's
weekday), empty buckets kept and partial ones marked, cost priced by model and cache-write lifetime
with the four segments summing to the total and an unpriced model shown unpriced, the SVG (well formed,
labels fitting their bars, axis scale, totals clear of titles, thinned axis labels, WCAG AA text, alt text
carrying the totals), golden markdown and SVG by day, week and month, and collection with one report read
over the range.

Each case is one deliberate defect planted in an otherwise passing readout, which is how a check is
shown to be able to fail. fleet-readout runs as a subprocess, the way a user meets it."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / source_path("private_dot_local") / "bin" / "executable_fleet-readout"
FIX = HERE / "fixtures" / "fleet-readout"
# The handoff form's parts and the part the readout reads come from the list the tools share, never from
# whatever this machine has deployed.
FORMS = HERE.parent / source_path("dot_config") / "handing-over-work" / "forms.json"
os.environ["HANDING_OVER_WORK_FORMS"] = str(FORMS)
VERBS = ["week", "usage", "fleet", "closure"]
OPEN = "<!-- fleet-readout-data sha256="


def run(*args):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True)


def lint(tmp_path, text):
    f = tmp_path / "readout.md"
    f.write_text(text, encoding="utf-8")
    p = run("lint", str(f))
    return p.returncode, p.stdout, p.stderr


def fill(skeleton):
    """Every slot filled: a slot paragraph by one line, an inline slot by a word."""
    head, sep, tail = skeleton.partition(OPEN)
    head = re.sub(r"^\[judge: [^\]]*\]$", "Filled paragraph.", head, flags=re.M)
    head = re.sub(r"\[judge: [^\]]*\]", "filled", head)
    return head + sep + tail


def skeleton(verb):
    return run(verb, "--from-json", str(FIX / (verb + ".json"))).stdout


@pytest.fixture
def week():
    return fill(skeleton("week"))


def split(text):
    """(body, data dict) of a readout."""
    body, _, rest = text.partition(OPEN)
    js = rest.split("\n", 1)[1].rsplit("\n-->", 1)[0]
    return body, json.loads(js)


def rehash(body, data):
    """The readout's text with `data` embedded under a correct hash (the tool's canonical form)."""
    js = json.dumps(data, sort_keys=True, indent=1, ensure_ascii=True)
    js = js.replace("<", "\\u003c").replace(">", "\\u003e")
    sha = hashlib.sha256(js.encode("utf-8")).hexdigest()
    return "%s%s%s\n%s\n-->\n" % (body, OPEN, sha, js)


def finds(out, what):
    assert [ln for ln in out.splitlines() if what in ln], "no finding with %r in:\n%s" % (what, out)


# --- rendering ----------------------------------------------------------------------------------

@pytest.mark.parametrize("verb", VERBS)
def test_golden(verb):
    p = run(verb, "--from-json", str(FIX / (verb + ".json")))
    assert p.returncode == 0, p.stderr
    assert p.stdout == (FIX / (verb + ".md")).read_text(encoding="utf-8")


def test_render_is_deterministic():
    assert skeleton("fleet") == skeleton("fleet")


def test_json_prints_the_validated_data():
    p = run("closure", "--from-json", str(FIX / "closure.json"), "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == json.loads((FIX / "closure.json").read_text())
    assert p.stdout == json.dumps(json.loads(p.stdout), sort_keys=True, indent=1) + "\n"


def test_arrow_in_data_cannot_close_the_comment(tmp_path):
    data = json.loads((FIX / "usage.json").read_text())
    data["sections"][0]["blocks"][0]["text"] = "a --> b <!-- c"
    f = tmp_path / "d.json"
    f.write_text(json.dumps(data))
    out = run("usage", "--from-json", str(f)).stdout
    assert out.partition(OPEN)[2].count("-->") == 1 and out.endswith("\n-->\n")
    assert lint(tmp_path, fill(out))[0] == 0


def test_week_from_json_still_works_beside_collection():
    p = run("week", "--from-json", str(FIX / "week.json"))
    assert p.returncode == 0 and p.stdout == (FIX / "week.md").read_text(encoding="utf-8")


# --- render validation --------------------------------------------------------------------------

def render_bad(tmp_path, verb, mutate):
    data = json.loads((FIX / (verb + ".json")).read_text())
    mutate(data)
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(data))
    return run(verb, "--from-json", str(f))


def test_wrong_verb_exits_2(tmp_path):
    p = render_bad(tmp_path, "usage", lambda d: d.update(verb="week"))
    assert p.returncode == 2 and "not 'usage'" in p.stderr


def test_missing_section_exits_2(tmp_path):
    p = render_bad(tmp_path, "week", lambda d: d["sections"].pop())
    assert p.returncode == 2 and "sections must be exactly" in p.stderr


def test_sections_out_of_order_exit_2(tmp_path):
    p = render_bad(tmp_path, "week", lambda d: d["sections"].reverse())
    assert p.returncode == 2 and "sections must be exactly" in p.stderr


def test_unknown_block_kind_exits_2(tmp_path):
    p = render_bad(tmp_path, "usage", lambda d: d["sections"][0]["blocks"].append({"kind": "chart"}))
    assert p.returncode == 2 and "unknown block kind" in p.stderr


def test_unknown_key_exits_2(tmp_path):
    p = render_bad(tmp_path, "usage", lambda d: d.update(extra=1))
    assert p.returncode == 2 and "unknown key extra" in p.stderr


def test_renamed_section_title_exits_2(tmp_path):
    p = render_bad(tmp_path, "usage", lambda d: d["sections"][0].update(title="The share"))
    assert p.returncode == 2 and "must be titled" in p.stderr


def test_fleet_required_slot_dropped_exits_2(tmp_path):
    def drop(d):
        sec = d["sections"][-1]
        sec["blocks"] = [b for b in sec["blocks"] if b["kind"] != "slot"] or [{"kind": "text", "text": "x"}]
    p = render_bad(tmp_path, "fleet", drop)
    assert p.returncode == 2 and "must hold a slot block" in p.stderr


def test_marker_in_mechanical_text_exits_2(tmp_path):
    p = render_bad(tmp_path, "usage",
                   lambda d: d["sections"][0]["blocks"].append({"kind": "text", "text": "a [judge: b]"}))
    assert p.returncode == 2 and "slot marker" in p.stderr


def test_unreadable_data_file_exits_2(tmp_path):
    p = run("usage", "--from-json", str(tmp_path / "nope.json"))
    assert p.returncode == 2 and p.stderr


# --- lint ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("verb", VERBS)
def test_filled_readout_passes(tmp_path, verb):
    rc, out, err = lint(tmp_path, fill(skeleton(verb)))
    assert (rc, out) == (0, ""), out + err


def test_line_after_a_closing_mechanical_line_is_a_finding(tmp_path):
    # A readout whose last block is mechanical: nothing after it may pass as a slot's fill.
    data = json.loads((FIX / "usage.json").read_text(encoding="utf-8"))
    data["sections"][-1]["blocks"] = [{"kind": "text", "text": "Cache reads: 80%."}]
    src = tmp_path / "usage-mech.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    text = run("usage", "--from-json", str(src)).stdout
    rc, out, err = lint(tmp_path, text)
    assert (rc, out) == (0, ""), out + err
    body, sep, tail = text.partition(OPEN)
    rc, out, _ = lint(tmp_path, body + "Stray line.\n\n" + sep + tail)
    assert rc == 1
    finds(out, "unexpected line: Stray line.")


def test_unfilled_slot_is_a_finding(tmp_path, week):
    text = week.replace("Filled paragraph.", "[judge: one sentence on whether that is high or low]", 1)
    rc, out, _ = lint(tmp_path, text)
    assert rc == 1
    finds(out, "unfilled slot: one sentence on whether that is high or low")
    assert re.match(r".*readout\.md:\d+: ", out.splitlines()[0])


def test_unfilled_inline_slot_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("| beta \\| gamma | 7 | filled |",
                                             "| beta \\| gamma | 7 | [judge: share, as a percent] |"))
    assert rc == 1
    finds(out, "unfilled slot: share, as a percent")


def test_empty_paragraph_fill_is_a_finding(tmp_path, week):
    text = week.replace("Filled paragraph.\n\n## 2.", "\n## 2.", 1)
    rc, out, _ = lint(tmp_path, text)
    assert rc == 1
    finds(out, "slot filled with nothing: one sentence on whether that is high or low")


def test_empty_inline_fill_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("| beta \\| gamma | 7 | filled |", "| beta \\| gamma | 7 |  |"))
    assert rc == 1
    finds(out, "slot filled with nothing")


def test_one_changed_cell_is_a_finding(tmp_path, week):
    assert "| alpha | 12 | 40% |" in week
    rc, out, _ = lint(tmp_path, week.replace("| alpha | 12 | 40% |", "| alpha | 12 | 41% |"))
    assert rc == 1
    finds(out, "changed line: expected | alpha | 12 | 40% |, found | alpha | 12 | 41% |")
    assert len(out.splitlines()) == 1


def test_renamed_heading_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("## 4. What drives the usage", "## 4. What drove the usage"))
    assert rc == 1
    finds(out, "expected ## 4. What drives the usage")


def test_swapped_sections_are_a_finding(tmp_path, week):
    a = week.index("## 2. ")
    b = week.index("## 3. ")
    c = week.index("## 4. ")
    swapped = week[:a] + week[b:c] + week[a:b] + week[c:]
    rc, out, _ = lint(tmp_path, swapped)
    assert rc == 1 and out


def test_deleted_row_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("| alpha | 12 | 40% |\n", ""))
    assert rc == 1
    finds(out, "missing line: expected | alpha | 12 | 40% |")


def test_extra_heading_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("- alpha: 12 commits\n", "- alpha: 12 commits\n\n## Notes\n\nmore\n"))
    assert rc == 1
    finds(out, "extra heading: ## Notes")


def test_extra_heading_in_a_slot_fill_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("Filled paragraph.", "Filled paragraph.\n## Notes", 1))
    assert rc == 1
    finds(out, "extra heading: ## Notes")


def test_edited_data_comment_is_a_finding(tmp_path, week):
    body, rest = week.split(OPEN)
    rc, out, _ = lint(tmp_path, body + OPEN + rest.replace('"12"', '"13"'))
    assert rc == 1
    finds(out, "embedded data missing/edited")


def test_removed_data_comment_is_a_finding(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.partition(OPEN)[0])
    assert rc == 1
    finds(out, "embedded data missing/edited")


def test_required_slot_removed_from_data_is_caught_by_the_data_check(tmp_path):
    text = fill(skeleton("fleet"))
    body, data = split(text)
    sec = data["sections"][-1]
    assert sec["id"] == "usage-plan"
    sec["blocks"] = [{"kind": "text", "text": "No plan."}]
    body = body.replace("Filled paragraph.\n", "No plan.\n") if body.endswith("Filled paragraph.\n\n") else body
    rc, out, _ = lint(tmp_path, rehash(body, data))
    assert rc == 1
    finds(out, "embedded data invalid: section usage-plan must hold a slot block")


def test_multi_line_paragraph_fill_passes(tmp_path, week):
    rc, out, _ = lint(tmp_path, week.replace("Filled paragraph.", "First line.\nSecond line.\n> a quote", 1))
    assert (rc, out) == (0, "")


def test_text_changed_by_the_reader_is_a_finding(tmp_path, week):
    body, sep, rest = week.partition(OPEN)
    rc, out, _ = lint(tmp_path, body.replace("The week used 41% of", "The week used 14% of") + sep + rest)
    assert rc == 1
    finds(out, "line: expected The week used 41% of the weekly limit.")


# --- closure collection -------------------------------------------------------------------------
# A scratch fleet: a manifest (FLEET_RECORD) of five projects under FLEET_DEVEL_ROOT, and a bin
# directory first on PATH whose `register` and `fleet-decl` are THIS tree's executables.

BIN = HERE.parent / source_path("private_dot_local") / "bin"
GITENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
          # No automatic maintenance or gc: a commit starts it in the background, and its lock file
          # comes and goes while a case compares the files under its folder.
          "GIT_CONFIG_COUNT": "2",
          "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
          "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}
NOW = "2026-12-01T10:00:00Z"
needs_yq = pytest.mark.skipif(shutil.which("yq") is None, reason="fleet-decl needs yq")


def entry(reg, eid, status="ready", title="Thing", owner="bob", extra="", next_="Nothing named.",
          done="Closes when the thing ships. More.", tasks="- [ ] a\n- [ ] b\n", padding=0,
          closed=False, history=None):
    d = reg / "closed" if closed else reg
    d.mkdir(parents=True, exist_ok=True)
    dod = "### Definition of done\n\n%s\n\n" % done if done else ""
    hist = "### 2026-11-20 (09:00) — start\n\nx\n\n### 2026-11-28 (10:00) — latest\n\ny\n"
    if history is not None:         # the dates of the History headings, oldest first; [] holds none
        hist = "".join("### %s (10:00) — h\n\ny\n\n" % h for h in history)
    (d / (eid + ".md")).write_text(
        "---\nid: %s\ntitle: %s\nstatus: %s\n%s%s---\n\n# %s — %s\n\n## Next action\n\n%s\n\n"
        "## Body\n\n%s### Tasks\n\n%s\n## History\n\n%s%s"
        % (eid, title, status, "owner: %s\n" % owner if owner else "", extra, eid, title, next_,
           dod, tasks, hist, "z" * padding))


def git_commit_old(repo, folder, date="2020-01-01T00:00:00"):
    (repo / folder).mkdir(parents=True, exist_ok=True)
    (repo / folder / "f.md").write_text("x\n")
    env = {**os.environ, **GITENV, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, env=env, check=True)
    subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qm", "x"], cwd=repo, env=env,
                   check=True)


class Fleet(object):
    def __init__(self, tmp):
        self.devel = tmp / "devel"
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, src in (("register", "executable_register"), ("fleet-decl", "executable_fleet-decl")):
            (self.bin / name).symlink_to(BIN / src)
        self.manifest = tmp / "mani.yaml"
        self.projects = []

    def project(self, name, canonical=None):
        self.projects.append((name, canonical))
        d = self.devel / name
        d.mkdir(parents=True)
        return d

    def write_manifest(self):
        lines = ["projects:"]
        for name, canon in self.projects:
            lines += ["  %s:" % name, "    path: %s" % name]
            if canon:
                lines.append("    canonical: %s" % canon)
        self.manifest.write_text("\n".join(lines) + "\n")

    def run(self, *args, human=("Jeremy",), path_extra=None):
        self.write_manifest()
        env = {**os.environ, **GITENV, "FLEET_RECORD": str(self.manifest),
               "FLEET_DEVEL_ROOT": str(self.devel),
               "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}
        env = {k: v for k, v in env.items() if not k.startswith("GIT_DIR")}
        hum = [a for h in human for a in ("--human", h)]
        return subprocess.run([sys.executable, str(TOOL), "closure", "--now", NOW, *hum, *args],
                              capture_output=True, text=True, env=env)


@pytest.fixture
def fleet(tmp_path):
    f = Fleet(tmp_path)
    a = f.project("alpha", "alpha-canonical")
    reg = a / "docs/register"
    git_commit_old(a, "docs/initiatives/ABC-0001-quiet")
    entry(reg, "ABC-0001", "active", "Quiet one", extra="artifacts:\n  - folder:docs/initiatives/ABC-0001-quiet/\n",
          tasks="- [x] a\n- [X] b\n\n### Notes\n\n- [ ] outside\n",
          next_="Waiting on alpha-canonical first, then Jeremy.")
    entry(reg, "ABC-0002", "ready", "No tasks, no done", done="", tasks="",
          next_="Jeremy decides; beta-canonical after.", owner="")
    entry(reg, "ABC-0003", "standing", "Overdue", extra="cadence: weekly\nverified: 2020-01-01\n",
          next_="Re-verify.")
    entry(reg, "ABC-0004", "standing", "Overdue reported",
          extra="cadence: weekly\nverified: 2020-01-01\noverdue: report\n", next_="ALPHA-CANONICAL-X is not a seat.")
    entry(reg, "ABC-0005", "active", "Big", padding=260 * 1024, next_="jeremy to review")
    entry(reg, "ABC-0006", "done", "Finished", closed=True)
    b = f.project("beta", "beta-canonical")
    entry(b / "docs/register", "XYZ-0003", "active", "Beta entry |pipe| [judge: x]",
          next_="Line one\nthen beta-canonical.", done="Done when it is [judge: tricky] done.")
    g = f.project("gamma")
    entry(g / "docs/register", "QRS-0001", "done", "Only closed")
    f.project("delta")          # no register
    e = f.project("epsilon")
    (e / "docs/register").mkdir(parents=True)     # a register directory holding no entries
    return f


def collected(fleet, *args, **kw):
    p = fleet.run("--json", *args, **kw)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def blocks(data):
    return data["sections"][0]["blocks"]


def table_rows(data, prefix):
    bl = blocks(data)
    for i, b in enumerate(bl):
        if b.get("kind") == "text" and b["text"].startswith(prefix + " ("):
            nxt = bl[i + 1] if i + 1 < len(bl) else {}
            return nxt.get("rows", []) if nxt.get("kind") == "table" else []
    raise AssertionError("no register block for %s in %s" % (prefix, [b.get("text") for b in bl]))


def row(data, eid):
    for b in blocks(data):
        for r in b.get("rows", []):
            if r[0].startswith(eid + ":"):
                return dict(zip(["entry", "status", "owner", "tasks", "hist", "size", "closes",
                                 "actor", "hint", "verdict"], r))
    raise AssertionError(eid)


@needs_yq
def test_closure_groups_by_register_in_manifest_order_and_skips_what_has_none(fleet):
    texts = [b["text"] for b in blocks(collected(fleet)) if b["kind"] == "text"]
    assert texts[0] == "ABC (alpha): 5 open"
    assert texts[1] == "XYZ (beta): 1 open"
    assert texts[2] == "QRS (gamma): 0 open"
    assert texts[3].startswith("unreadable: %s: " % (fleet.devel / "epsilon/docs/register"))
    assert len(texts) == 4          # delta has no register, silently skipped


@needs_yq
def test_a_register_with_no_open_entries_has_a_block_and_no_table(fleet):
    bl = blocks(collected(fleet))
    i = [n for n, b in enumerate(bl) if b.get("text") == "QRS (gamma): 0 open"][0]
    assert bl[i + 1]["kind"] == "text"      # the next block is epsilon's, not a table


@needs_yq
def test_closure_row_columns_and_verdict_slot(fleet):
    d = collected(fleet)
    tbl = [b for b in blocks(d) if b["kind"] == "table"][0]
    assert tbl["columns"] == ["entry", "status", "owner", "tasks", "last History", "size",
                              "closes when", "next actor", "hint", "verdict"]
    assert all(isinstance(r[-1], dict) and set(r[-1]) == {"slot"} for r in tbl["rows"])
    r = row(d, "ABC-0001")
    assert (r["entry"], r["status"], r["owner"]) == ("ABC-0001: Quiet one", "active", "bob")
    assert r["hist"] == "2026-11-28"
    assert r["closes"] == "Closes when the thing ships."
    assert re.fullmatch(r"\d+\.\d KB", r["size"])
    assert (d["window"], d["generated"]) == ({"start": NOW, "end": NOW}, NOW)


@needs_yq
def test_tasks_count_is_scoped_to_the_tasks_subsection(fleet):
    d = collected(fleet)
    assert row(d, "ABC-0001")["tasks"] == "0 of 2"      # the `- [ ]` under ### Notes is not counted
    assert row(d, "ABC-0005")["tasks"] == "2 of 2"
    assert row(d, "ABC-0002")["tasks"] == "-"


@needs_yq
def test_empty_cells_are_a_dash(fleet):
    r = row(collected(fleet), "ABC-0002")
    assert (r["owner"], r["closes"], r["hint"]) == ("-", "-", "-")


@needs_yq
def test_next_actor_is_the_earliest_name_as_a_whole_word(fleet):
    d = collected(fleet)
    assert row(d, "ABC-0001")["actor"] == "alpha-canonical"     # seat before the human
    assert row(d, "ABC-0002")["actor"] == "Jeremy"              # human before the seat
    assert row(d, "ABC-0005")["actor"] == "Jeremy"              # case-insensitive, as listed
    assert row(d, "ABC-0003")["actor"] == "-"
    assert row(d, "ABC-0004")["actor"] == "-"                   # a longer word is not the seat
    assert row(d, "XYZ-0003")["actor"] == "beta-canonical"


@needs_yq
def test_default_human_is_the_first_word_of_git_user_name(fleet, tmp_path):
    cfg = tmp_path / "gitcfg"
    cfg.write_text("[user]\n\tname = Jeremy Q Public\n")
    fleet.write_manifest()
    env = {**os.environ, "FLEET_RECORD": str(fleet.manifest), "FLEET_DEVEL_ROOT": str(fleet.devel),
           "PATH": str(fleet.bin) + os.pathsep + os.environ["PATH"], "GIT_CONFIG_GLOBAL": str(cfg),
           "GIT_CONFIG_NOSYSTEM": "1"}
    p = subprocess.run([sys.executable, str(TOOL), "closure", "--now", NOW, "--json"],
                       capture_output=True, text=True, env=env)
    assert row(json.loads(p.stdout), "ABC-0002")["actor"] == "Jeremy"
    none = subprocess.run([sys.executable, str(TOOL), "closure", "--now", NOW, "--json"],
                          capture_output=True, text=True, env={**env, "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert row(json.loads(none.stdout), "ABC-0002")["actor"] == "beta-canonical"


@needs_yq
def test_hint_ready_to_close_on_written_proof(fleet):
    d = collected(fleet)
    assert "ready to close on written proof" in row(d, "ABC-0001")["hint"]
    assert "ready to close on written proof" not in row(d, "ABC-0005")["hint"]       # open tasks
    assert "ready to close on written proof" not in row(d, "ABC-0002")["hint"]       # no tasks at all


@needs_yq
def test_hint_stale_carries_the_health_text(fleet):
    d = collected(fleet)
    assert "stale: ABC-0001: active, and its folder docs/initiatives/ABC-0001-quiet/ has no commit in 30 days" \
        in row(d, "ABC-0001")["hint"]
    assert row(d, "ABC-0003")["hint"].startswith("stale: ABC-0003: standing, last verified 2020-01-01")
    assert row(d, "ABC-0004")["hint"].startswith("stale: ABC-0004: standing-overdue,")
    assert row(d, "ABC-0002")["hint"] == "-"


@needs_yq
def test_hint_over_the_roll_off_size_and_order(fleet):
    assert row(collected(fleet), "ABC-0005")["hint"] == "over the roll-off size"
    h = row(collected(fleet), "ABC-0001")["hint"]
    assert h.index("ready to close on written proof") < h.index("stale:") and "; " in h


@needs_yq
def test_text_from_entries_cannot_break_the_data_rules(fleet):
    d = collected(fleet)
    r = row(d, "XYZ-0003")
    assert "[judge:" not in json.dumps(blocks(d)).replace('"slot"', "")
    assert r["entry"] == "XYZ-0003: Beta entry |pipe| [judge x]"
    assert r["closes"] == "Done when it is [judge tricky] done."
    p = fleet.run()
    assert p.returncode == 0 and "Beta entry \\|pipe\\|" in p.stdout


@needs_yq
def test_an_unreadable_register_does_not_abort_the_readout(fleet):
    d = collected(fleet)
    bad = [b["text"] for b in blocks(d) if b["kind"] == "text" and b["text"].startswith("unreadable:")]
    assert len(bad) == 1 and "exited 1" in bad[0] and "holds no entries" in bad[0]
    assert row(d, "ABC-0001")        # the registers around it are still there


@needs_yq
def test_unparsable_register_output_is_unreadable_too(fleet, tmp_path):
    shim = fleet.bin / "register"
    shim.unlink()
    shim.write_text("#!/bin/sh\necho 'not json'\n")
    shim.chmod(0o755)
    p = fleet.run("--json")
    assert p.returncode == 0
    texts = [b["text"] for b in blocks(json.loads(p.stdout))]
    assert texts and all(t.startswith("unreadable:") and "unparsable JSON" in t for t in texts)
    assert len(texts) == 4


@needs_yq
def test_register_option_narrows_by_prefix(fleet):
    d = collected(fleet, "--register", "xyz")
    texts = [b["text"] for b in blocks(d) if b["kind"] == "text"]
    assert texts == ["XYZ (beta): 1 open"]
    assert len([b for b in blocks(d) if b["kind"] == "table"]) == 1


@needs_yq
def test_register_option_with_no_match_exits_2(fleet):
    p = fleet.run("--register", "NOPE")
    assert p.returncode == 2 and "no register has the prefix NOPE" in p.stderr and p.stdout == ""


@needs_yq
def test_closure_with_a_missing_tool_exits_2(fleet):
    (fleet.bin / "register").unlink()
    env_path = str(fleet.bin) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
    fleet.write_manifest()
    env = {**os.environ, "FLEET_RECORD": str(fleet.manifest), "FLEET_DEVEL_ROOT": str(fleet.devel),
           "PATH": env_path}
    p = subprocess.run([sys.executable, str(TOOL), "closure", "--human", "J"], capture_output=True,
                       text=True, env=env)
    assert p.returncode == 2 and "register is not on PATH" in p.stderr


@needs_yq
def test_from_json_still_works_beside_collection(fleet):
    p = fleet.run("--from-json", str(FIX / "closure.json"))
    assert p.returncode == 0 and p.stdout == (FIX / "closure.md").read_text(encoding="utf-8")


@needs_yq
def test_collection_writes_no_file(fleet, tmp_path):
    fleet.write_manifest()      # the harness rewrites the manifest on each run; not the tool

    def state():
        return {str(p): p.stat().st_mtime_ns for p in tmp_path.rglob("*")
                if p.is_file() and p != fleet.manifest}
    before = state()
    assert fleet.run().returncode == 0
    assert state() == before


@needs_yq
def test_skeleton_lints_once_the_verdicts_are_filled(fleet, tmp_path):
    p = fleet.run()
    assert p.returncode == 0, p.stderr
    assert "[judge: verdict:" in p.stdout
    rc, out, err = lint(tmp_path, fill(p.stdout))
    assert (rc, out) == (0, ""), err
    assert lint(tmp_path, p.stdout)[0] == 1          # unfilled slots are findings


@needs_yq
def test_golden_closure_markdown(tmp_path):
    f = Fleet(tmp_path)
    a = f.project("alpha", "alpha-canonical")
    entry(a / "docs/register", "ABC-0001", "active", "First", tasks="- [x] a\n",
          next_="alpha-canonical to review, then Jeremy.")
    entry(a / "docs/register", "ABC-0002", "ready", "Second", done="", tasks="", owner="")
    g = f.project("gamma")
    entry(g / "docs/register", "QRS-0001", "done", "Only closed")
    p = f.run()
    assert p.returncode == 0, p.stderr
    body = p.stdout.partition(OPEN)[0]
    assert body == (FIX / "closure-collected.md").read_text(encoding="utf-8")


# --- fleet collection ---------------------------------------------------------------------------
# A scratch fleet whose PATH holds THIS tree's `register` and `fleet-decl`, a `python3` for them, and
# fake sh scripts for every other source (reading their answers from the $FAKE directory); git is
# the real one. Everything else on the real PATH is hidden, so a deployed tool cannot answer.

import datetime
import importlib.machinery
import importlib.util

FNOW = "2026-12-01T10:00:00Z"
FNOW_EPOCH = int(datetime.datetime(2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc).timestamp())
FETCH_EPOCH = int(datetime.datetime(2026, 11, 30, 12, 34, tzinfo=datetime.timezone.utc).timestamp())


def load_tool():
    loader = importlib.machinery.SourceFileLoader("fleet_readout_tool", str(TOOL))
    spec = importlib.util.spec_from_loader("fleet_readout_tool", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def git(repo, *args, date="2026-11-20T12:00:00+0000"):
    env = {**os.environ, **GITENV, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    env = {k: v for k, v in env.items() if not k.startswith("GIT_DIR")}
    p = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=repo, env=env,
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def commit(repo, name, date="2026-11-20T12:00:00+0000"):
    (repo / name).write_text(name + "\n")
    git(repo, "add", name)
    git(repo, "commit", "-qm", name, date=date)
    return git(repo, "rev-parse", "HEAD")


def make_repo(path, integration="main"):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", integration)
    return commit(path, "base")


def write_script(bin_dir, name, body):
    f = bin_dir / name
    if f.is_symlink() or f.exists():
        f.unlink()
    f.write_text("#!/bin/sh\n" + body)
    f.chmod(0o755)


FAKES = {
    "fleet-canonicals": 'case "$1" in\n'
                        '  status) cat "$FAKE/status.txt"; exit "$(cat "$FAKE/status.rc")";;\n'
                        '  handoff) if [ -f "$FAKE/handoff-$2" ]; then cat "$FAKE/handoff-$2"; else exit 1; fi;;\n'
                        'esac\n',
    "claude-usage-report": 'echo "$*" > "$FAKE/usage-args.txt"\necho "${CLAUDE_USAGE_NOW-unset}" > "$FAKE/usage-now.txt"\n'
                           'cat "$FAKE/sessions.json"\n',
    "fleet-slot": 'cat "$FAKE/slot.json"\n',
    "apply-status": 'case "$1" in\n  head) cat "$FAKE/head-$(basename "$2")" || exit 1;;\n'
                    '  *) cat "$FAKE/apply.json";;\nesac\n',
}


class FFleet(Fleet):
    """A Fleet that also runs `fleet`, with fakes installed and the manifest's branch: keys."""

    def __init__(self, tmp):
        super().__init__(tmp)
        self.tmp = tmp
        self.fake = tmp / "fake"
        self.fake.mkdir()
        self.branches = {}
        self.tags = {}
        (self.bin / "python3").symlink_to(sys.executable)
        for name, body in FAKES.items():
            write_script(self.bin, name, body)
        (self.fake / "status.rc").write_text("0")
        self.history = tmp / "history.jsonl"

    def write_manifest(self):
        lines = ["projects:"]
        for name, canon in self.projects:
            lines += ["  %s:" % name, "    path: %s" % name]
            if canon:
                lines.append("    canonical: %s" % canon)
            if name in self.branches:
                lines.append("    branch: %s" % self.branches[name])
            if name in getattr(self, "tags", {}):
                lines.append("    tags: [%s]" % ", ".join(self.tags[name]))
        self.manifest.write_text("\n".join(lines) + "\n")

    def put(self, name, content):
        (self.fake / name).write_text(content)

    def put_json(self, name, obj):
        self.put(name, json.dumps(obj))

    def frun(self, *args, drop=(), now=FNOW, history=True):
        for name in drop:
            (self.bin / name).unlink()
        self.write_manifest()
        sysdirs = []
        for exe in ("git", "yq", "sh", "cat", "env", "basename"):
            d = os.path.dirname(shutil.which(exe) or "")
            if d and d not in sysdirs:
                sysdirs.append(d)
        env = {**os.environ, **GITENV, "FLEET_RECORD": str(self.manifest),
               "FLEET_DEVEL_ROOT": str(self.devel), "FAKE": str(self.fake),
               "PATH": os.pathsep.join([str(self.bin)] + sysdirs), "HOME": str(self.tmp / "home")}
        if history:
            env["CLAUDE_USAGE_HISTORY"] = str(self.history)
        env = {k: v for k, v in env.items() if not k.startswith("GIT_DIR")}
        return subprocess.run([sys.executable, str(TOOL), "fleet", "--now", now, *args],
                              capture_output=True, text=True, env=env)

    def data(self, *args, **kw):
        p = self.frun("--json", *args, **kw)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)


def sec(data, sid):
    return [s for s in data["sections"] if s["id"] == sid][0]["blocks"]


def texts(data, sid):
    return [b["text"] for b in sec(data, sid) if b["kind"] == "text"]


def table(data, sid, which=0):
    return [b for b in sec(data, sid) if b["kind"] == "table"][which]


SESSIONS = {"window": {}, "sessions": [
    {"seat": "beta-canonical", "session": "bbbbbbbb-2222", "start": "2026-11-30T12:00:00+00:00",
     "end": "2026-11-30T13:30:45.5+00:00", "context": {"first": 80000, "last": 120000}},
    {"seat": "alpha-canonical", "session": "aaaaaaaa-2222", "start": "2026-11-30T20:00:00+00:00",
     "end": "2026-11-30T21:00:00+00:00", "context": {"first": 81000, "last": 150000}},
    {"seat": "alpha-canonical", "session": "aaaaaaaa-1111", "start": "2026-11-30T11:00:00+00:00",
     "end": "2026-11-30T12:00:00+00:00", "context": {"first": 82000, "last": None}},
    {"seat": "stranger", "session": "zzzzzzzz-0000", "start": "2026-11-30T11:00:00+00:00",
     "end": "2026-11-30T12:00:00+00:00", "context": {"first": 1, "last": 2}}]}

HANDOFF_A = """# Park

**What follows this park: (1) refresh now.** Jeremy wants more.

## What is in flight

1. **Land the thing**, then more words.
2. **Second**

## Other
"""

APPLY_HERE = {"host": "here", "instances": {
    "base": {"deployed_head": "aaa1111", "deployed_at": "2026-11-30T01:00:00Z", "source": "/src/base"},
    "overlay": {"deployed_head": "bbb2222", "deployed_at": "2026-11-30T01:00:05Z",
                "source": "/src/overlay"}}}


@pytest.fixture
def ff(tmp_path):
    f = FFleet(tmp_path)
    a = f.project("alpha", "alpha-canonical")
    base = make_repo(a)
    git(a, "branch", "merged", base)
    git(a, "checkout", "-q", "-b", "feat")
    commit(a, "feat-file", date="2026-11-25T12:00:00+0000")
    git(a, "checkout", "-q", "main")
    git(a, "checkout", "-q", "-b", "tmp-ahead")
    ahead = commit(a, "ahead-file")
    git(a, "checkout", "-q", "main")
    git(a, "branch", "-D", "tmp-ahead")
    git(a, "update-ref", "refs/remotes/origin/main", ahead)      # origin/main is ahead of local main
    git(a, "update-ref", "refs/remotes/origin/feat-r", git(a, "rev-parse", "feat"))
    git(a, "update-ref", "refs/remotes/origin/merged-r", base)
    # origin/HEAD points at an unmerged tip here, so only its explicit exclusion keeps it out
    git(a, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feat-r")
    (a / ".git" / "FETCH_HEAD").write_text("x\n")
    os.utime(a / ".git" / "FETCH_HEAD", (FETCH_EPOCH, FETCH_EPOCH))
    entry(a / "docs/register", "ABC-0001", "active", "One")
    entry(a / "docs/register", "ABC-0002", "blocked", "Two", padding=260 * 1024)
    entry(a / "docs/register", "ABC-0003", "done", "Three", closed=True)
    b = f.project("beta", "beta-canonical")
    f.branches["beta"] = "trunk"
    make_repo(b, "trunk")
    git(b, "checkout", "-q", "-b", "side")
    commit(b, "side-file")
    git(b, "checkout", "-q", "trunk")
    entry(b / "docs/register", "XYZ-0001", "idea", "Idea")
    g = f.project("gamma")
    g.rmdir()               # declared, but not on disk
    f.put("status.txt", "alpha-canonical   LIVE (working) [judge: x]  context 20%\n"
                        "beta-canonical    MISSING\nstranger  LIVE\n")
    f.put("status.rc", "1")
    hd = tmp_path / "handoffs"
    hd.mkdir()
    (hd / "2026-12-01-0900-alpha-park.md").write_text(HANDOFF_A)
    f.put("handoff-alpha-canonical", str(hd / "2026-12-01-0900-alpha-park.md") + "\n")
    f.put_json("sessions.json", SESSIONS)
    f.put_json("slot.json", {"holder": None, "queue": []})
    f.put_json("apply.json", APPLY_HERE)
    f.put("head-base", "aaa1111\n")
    f.put("head-overlay", "ccc3333\n")
    hist = [{"ts": FNOW_EPOCH - 4 * 86400 - 1000, "seven_day_pct": 99, "seven_day_resets_at": FNOW_EPOCH + 3 * 86400},
            {"ts": FNOW_EPOCH - 3 * 86400, "seven_day_pct": 20, "seven_day_resets_at": FNOW_EPOCH + 3 * 86400},
            {"ts": FNOW_EPOCH - 86400, "seven_day_pct": 55, "seven_day_resets_at": FNOW_EPOCH + 3 * 86400},
            {"ts": FNOW_EPOCH - 3600, "seven_day_pct": 40, "seven_day_resets_at": FNOW_EPOCH + 3 * 86400},
            {"ts": FNOW_EPOCH + 100, "seven_day_pct": 98, "seven_day_resets_at": FNOW_EPOCH + 3 * 86400}]
    f.history.write_text("\n".join(json.dumps(h) for h in hist) + "\nnot json\n")
    f.alerts = tmp_path / "alerts.json"
    f.alerts.write_text(json.dumps({"checks": [{"project": "fleet", "name": "backup", "status": "down",
                                                "last_ping": "2026-11-29T03:00:00+00:00"}],
                                    "errors": []}))
    f.node = tmp_path / "node-status.txt"
    f.node.write_text("uptime 3 days\n\n  link   ok  \n")
    f.other = tmp_path / "other-apply.json"
    f.other.write_text(json.dumps({"host": "other", "instances": {
        "base": {"deployed_head": "aaa1111", "deployed_at": "2026-11-30T02:00:00Z"},
        "overlay": {"deployed_head": "zzz9999", "deployed_at": "2026-11-30T02:00:05Z"}}}))
    return f


def fargs(f):
    return ["--alerts", str(f.alerts), "--apply", str(f.other), "--node", str(f.node)]


def unreadable(blocks):
    return [b["text"] for b in blocks if b["kind"] == "text" and b["text"].startswith("unreadable:")]


# -- seats --

@needs_yq
def test_fleet_seat_table_state_handoff_and_dash(ff):
    t = table(ff.data(*fargs(ff)), "seats", 0)
    assert t["columns"] == ["seat", "state", "handoff", "what follows", "first in flight"]
    a, b = t["rows"]
    assert a == ["alpha-canonical", "LIVE (working) [judge x] context 20%", "2026-12-01-0900-alpha-park.md",
                 "(1) refresh now.", "Land the thing"]
    assert b == ["beta-canonical", "MISSING", "-", "-", "-"]          # no handoff: dashes, not a failure


@needs_yq
def test_fleet_seat_without_a_status_line_reads_dash(ff):
    ff.put("status.txt", "beta-canonical MISSING\n")
    assert table(ff.data(), "seats", 0)["rows"][0][1] == "-"


NOFLIGHT = "no In flight heading"


def test_fleet_handoff_parsing_variants():
    parse = load_tool().parse_handoff
    assert parse("**What follows this park: (1) refresh now.** More.\n") == ("(1) refresh now.", NOFLIGHT)
    assert parse("**What follows.** Stop until noon. Then more.\n") == ("Stop until noon.", NOFLIGHT)
    assert parse("**What follows**\n") == ("What follows", NOFLIGHT)
    assert parse("**What follows: stop**\nsecond line\n\nother\n") == ("stop", NOFLIGHT)
    assert parse("a **What follows: x** mid line\n") == ("-", NOFLIGHT)          # not at line start
    assert parse("## Done\n- x\n") == ("-", NOFLIGHT)
    t = "## What is In Flight now\n\n- plain item. Then more\n- **b**\n\n## Next\n- **no**\n"
    assert parse(t) == ("-", "plain item.")
    assert parse("## in flight\n\n2) **Paren item** text\n") == ("-", "Paren item")
    assert parse("## In flight\n\nnothing listed\n\n## Later\n- **x**\n") == ("-", "-")
    assert parse("## Other\n- **x**\n") == ("-", NOFLIGHT)
    assert parse("## In flight\n") == ("-", "-")          # heading present, no item: a dash
    assert parse("") == ("-", NOFLIGHT)                    # no heading: said so


NEW_FORM = """# Park

**Parked 2026-12-16 10:00 UTC.**

## What follows

**What follows this park: (1) refresh now.** The hub acts on it.

## Read first

- ABC-0012, its Next action.

## Next step

- **ABC-0012: run the migration** on the second machine, then more words.
- ABC-0013: second.

## Not written elsewhere

none
"""


def test_fleet_handoff_in_the_new_form_reads_the_next_step_part():
    parse = load_tool().parse_handoff
    assert parse(NEW_FORM) == ("(1) refresh now.", "ABC-0012: run the migration")
    # A plain item reads its first sentence; a wrapped item is read whole; a numbered one counts.
    assert parse(NEW_FORM.replace("- **ABC-0012: run the migration** on", "- ABC-0012: run it. Then on")
                 )[1] == "ABC-0012: run it."
    assert parse(NEW_FORM.replace("- **ABC-0012: run the migration** on the second machine, then more words.",
                                  "1) **Wrapped item,\n  still** going")
                 )[1] == "Wrapped item, still"
    # The part with no list reads its first line; `none` and nothing read as a dash.
    assert parse(NEW_FORM.replace("- **ABC-0012: run the migration** on the second machine, then more words.\n"
                                  "- ABC-0013: second.", "Run the migration. Then stop."))[1] == "Run the migration."
    for none in ("none", "None.", "n/a", ""):
        assert parse(NEW_FORM.replace("- **ABC-0012: run the migration** on the second machine, then more words.\n"
                                      "- ABC-0013: second.", none))[1] == "-", none
    # Heading levels 3 and 4, and any case, count; a part runs to the next heading of its own level or higher,
    # and a deeper heading inside it belongs to it.
    t = NEW_FORM.replace("## Next step\n\n", "### NEXT STEP\n\n#### Detail\n\n")
    assert parse(t)[1] == "ABC-0012: run the migration"
    t = NEW_FORM.replace("## Next step\n\n- **ABC-0012", "## Next step\n\n#### Later\n\n- **Under a subheading** x\n- **ABC-0012")
    assert parse(t)[1] == "Under a subheading"


def test_fleet_old_handoffs_are_read_as_before_the_new_form_existed():
    parse = load_tool().parse_handoff
    # Only some of the form's parts, or none: the In flight reading holds, whatever else the handoff has.
    old = "**What follows this park: (2) stop.**\n\n## Next step\n- **Not this one**\n\n## In flight\n- **This one**\n"
    assert parse(old) == ("(2) stop.", "This one")
    assert parse("## Next step\n- **x**\n") == ("-", NOFLIGHT)
    # The new form with an In flight heading as well still reads the Next step part.
    both = NEW_FORM + "\n## In flight\n- **Not this**\n"
    assert parse(both)[1] == "ABC-0012: run the migration"


def test_fleet_the_part_read_comes_from_the_list_of_forms(tmp_path, monkeypatch):
    parse = load_tool().parse_handoff
    alt = tmp_path / "forms.json"
    alt.write_text(json.dumps({"forms": {"handoff": {"parts": ["What follows", "Read first", "Next step",
                   "Not written elsewhere"], "max_lines": 40}}, "roles": {"handoff_next": "Read first"}}))
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(alt))
    assert parse(NEW_FORM)[1] == "ABC-0012, its Next action."
    # A list that names a part the form lacks reads no part at all: the handoff reads as an older one.
    alt.write_text(json.dumps({"forms": {"handoff": {"parts": ["What follows", "Next step"], "max_lines": 40}},
                               "roles": {"handoff_next": "Next move"}}))
    assert parse(NEW_FORM)[1] == NOFLIGHT
    # An unusable list leaves the shipped names, so a readout does not fail for want of one.
    for bad in ("not json", "{}", '{"forms": {"handoff": {"parts": [], "max_lines": 1}}, "roles": {"handoff_next": "x"}}'):
        alt.write_text(bad)
        assert parse(NEW_FORM)[1] == "ABC-0012: run the migration", bad
    monkeypatch.setenv("HANDING_OVER_WORK_FORMS", str(tmp_path / "missing.json"))
    assert parse(NEW_FORM)[1] == "ABC-0012: run the migration"


@needs_yq
def test_fleet_unreadable_handoff_file_keeps_the_row(ff):
    ff.put("handoff-beta-canonical", "/nonexistent/h-beta.md\n")
    r = table(ff.data(), "seats", 0)["rows"][1]
    assert r == ["beta-canonical", "MISSING", "h-beta.md", "-", "-"]


@needs_yq
def test_fleet_sessions_in_the_window(ff):
    d = ff.data()
    assert texts(d, "seats") == ["3 sessions in the window",
                                 "Sessions per seat: alpha-canonical 2, beta-canonical 1"]
    t = table(d, "seats", 1)
    assert t["columns"] == ["seat", "session", "start", "end", "ctx@1", "ctx@end"]
    assert t["rows"] == [
        ["alpha-canonical", "aaaaaaaa", "2026-11-30T11:00Z", "2026-11-30T12:00Z", "82000", "-"],
        ["alpha-canonical", "aaaaaaaa", "2026-11-30T20:00Z", "2026-11-30T21:00Z", "81000", "150000"],
        ["beta-canonical", "bbbbbbbb", "2026-11-30T12:00Z", "2026-11-30T13:30Z", "80000", "120000"]]


@needs_yq
def test_fleet_no_sessions_prints_zero_and_none(ff):
    ff.put_json("sessions.json", {"sessions": []})
    d = ff.data()
    assert texts(d, "seats") == ["0 sessions in the window", "Sessions per seat: none"]
    assert len([b for b in sec(d, "seats") if b["kind"] == "table"]) == 1


@needs_yq
def test_fleet_missing_fleet_canonicals_makes_the_section_one_unreadable_block(ff):
    d = ff.data(drop=["fleet-canonicals"])
    assert [b["text"] for b in sec(d, "seats")] == ["unreadable: fleet-canonicals: fleet-canonicals is not on PATH"]
    assert table(d, "branches")        # the readout goes on


@needs_yq
def test_fleet_status_that_fails_with_no_output_is_unreadable(ff):
    ff.put("status.txt", "")
    d = ff.data()
    assert unreadable(sec(d, "seats"))[0].startswith("unreadable: fleet-canonicals: ")


@needs_yq
def test_fleet_sessions_part_unreadable_on_missing_tool_or_bad_json(ff):
    d = ff.data(drop=["claude-usage-report"])
    assert table(d, "seats", 0)["rows"]          # the seat table stays
    assert unreadable(sec(d, "seats")) == ["unreadable: sessions: claude-usage-report is not on PATH"]
    write_script(ff.bin, "claude-usage-report", FAKES["claude-usage-report"])
    ff.put("sessions.json", "not json")
    assert unreadable(sec(ff.data(), "seats")) == [
        "unreadable: sessions: claude-usage-report --sessions printed unparsable JSON"]
    ff.put_json("sessions.json", {"nope": 1})
    assert unreadable(sec(ff.data(), "seats"))[0].startswith("unreadable: sessions: unexpected data")


# -- branches --

@needs_yq
def test_fleet_unmerged_branches_filter(ff):
    d = ff.data()
    t = table(d, "branches")
    assert t["columns"] == ["repository", "branch", "tip date", "last fetch"]
    got = {(r[0], r[1]) for r in t["rows"]}
    # merged into main: absent; unmerged local and origin/*: present; origin/HEAD, origin/main absent
    assert got == {("alpha", "feat"), ("alpha", "origin/feat-r"), ("beta", "side")}   # not origin/main either
    assert texts(d, "branches")[0] == "3 unmerged branches in 2 repositories"
    assert all(len(r[2]) == 10 for r in t["rows"])


@needs_yq
def test_fleet_branches_skip_the_tagged_repositories(ff):
    ff.tags["beta"] = ["external", "upstream"]
    ff.tags["alpha"] = ["internal"]
    d = ff.data()
    assert {r[0] for r in table(d, "branches")["rows"]} == {"alpha"}
    assert texts(d, "branches")[:2] == ["2 unmerged branches in 1 repositories",
                                        "1 repositories skipped, tagged external in the manifest"]
    d = ff.data("--skip-tag", "internal")        # the option replaces the default
    assert {r[0] for r in table(d, "branches")["rows"]} == {"beta"}


@needs_yq
def test_fleet_last_fetch_is_the_fetch_head_mtime_or_never(ff):
    rows = {r[0]: r[3] for r in table(ff.data(), "branches")["rows"]}
    assert rows == {"alpha": "2026-11-30T12:34Z", "beta": "never"}


@needs_yq
def test_fleet_integration_branch_comes_from_the_manifest(ff):
    ff.branches["beta"] = "side"        # now `side` is the integration branch and `trunk` is behind it
    d = ff.data()
    assert unreadable(sec(d, "branches")) == []         # `side` was found, not the default `main`
    got = {(r[0], r[1]) for r in table(d, "branches")["rows"]}
    assert not any(r[0] == "beta" for r in got) and ("alpha", "feat") in got   # alpha keeps `main`


@needs_yq
def test_fleet_a_repository_where_git_fails_is_one_unreadable_block(ff):
    ff.branches["beta"] = "no-such-branch"
    d = ff.data()
    bad = unreadable(sec(d, "branches"))
    assert len(bad) == 1 and "beta" in bad[0] and "no-such-branch" in bad[0]
    assert {r[0] for r in table(d, "branches")["rows"]} == {"alpha"}
    assert texts(d, "branches")[0] == "2 unmerged branches in 1 repositories"


@needs_yq
def test_fleet_no_unmerged_branches_prints_the_count_and_no_table(ff):
    ff.branches["beta"] = "trunk"
    git(ff.devel / "alpha", "branch", "-D", "feat")
    git(ff.devel / "alpha", "update-ref", "-d", "refs/remotes/origin/feat-r")
    git(ff.devel / "beta", "branch", "-D", "side")
    d = ff.data()
    assert [b["kind"] for b in sec(d, "branches")] == ["text"]
    assert texts(d, "branches") == ["0 unmerged branches in 0 repositories"]


# -- registers --

@needs_yq
def test_fleet_register_row(ff):
    t = table(ff.data(), "registers")
    assert t["columns"] == ["register", "project", "active", "ready", "blocked", "held", "standing",
                            "scoped", "idea", "done", "dropped", "other", "total", "over roll-off"]
    assert t["rows"] == [["ABC", "alpha", "1", "0", "1", "0", "0", "0", "0", "1", "0", "0", "3", "1"],
                         ["XYZ", "beta", "0", "0", "0", "0", "0", "0", "1", "0", "0", "0", "1", "0"]]


@needs_yq
def test_fleet_failing_register_is_unreadable_after_the_table(ff):
    (ff.devel / "gamma").mkdir()
    (ff.devel / "gamma/docs/register").mkdir(parents=True)
    blocks = sec(ff.data(), "registers")
    assert blocks[0]["kind"] == "table" and len(blocks[0]["rows"]) == 2
    assert blocks[1]["text"].startswith("unreadable: %s: " % (ff.devel / "gamma/docs/register"))
    assert "holds no entries" in blocks[1]["text"]


@needs_yq
def test_fleet_register_missing_is_one_unreadable_block(ff):
    d = ff.data(drop=["register"])
    assert unreadable(sec(d, "registers")) == ["unreadable: register: register is not on PATH"]


@needs_yq
def test_fleet_register_printing_bad_json_is_unreadable(ff):
    write_script(ff.bin, "register", "echo 'not json'\n")
    bad = unreadable(sec(ff.data(), "registers"))
    assert len(bad) == 2 and all("unparsable JSON" in b for b in bad)


# -- slot --

@needs_yq
def test_fleet_slot_free_and_held(ff):
    assert sec(ff.data(), "slot") == [{"kind": "list", "items": ["Holder: free", "Queue: empty"]}]
    ff.put_json("slot.json", {"holder": {"name": "alpha-canonical", "what": "a timing", "since_iso": "S",
                                         "expected_end": "E", "overdue_minutes": 12},
                              "queue": [{"name": "beta-canonical"}, {"name": "gamma"}]})
    assert sec(ff.data(), "slot")[0]["items"] == [
        "Holder: alpha-canonical (a timing)", "Since: S", "Expected end: E", "Overdue: 12 minutes",
        "Queue: beta-canonical, gamma"]
    ff.put_json("slot.json", {"holder": {"name": "x", "since_iso": "S", "expected_end": "E",
                                         "overdue_minutes": 0}, "queue": []})
    assert "Overdue" not in " ".join(sec(ff.data(), "slot")[0]["items"])


@needs_yq
def test_fleet_slot_unreadable_cases(ff):
    assert texts(ff.data(drop=["fleet-slot"]), "slot") == ["unreadable: fleet-slot: fleet-slot is not on PATH"]
    write_script(ff.bin, "fleet-slot", FAKES["fleet-slot"])
    ff.put("slot.json", "nope")
    assert texts(ff.data(), "slot") == ["unreadable: fleet-slot: fleet-slot status printed unparsable JSON"]
    ff.put_json("slot.json", {"queue": []})
    assert texts(ff.data(), "slot")[0].startswith("unreadable: fleet-slot: unexpected data")


# -- alerts --

@needs_yq
def test_fleet_alerts_table_and_empty(ff):
    t = table(ff.data(*fargs(ff)), "alerts")
    assert t["columns"] == ["check", "status", "last ping"]
    assert t["rows"] == [["fleet: backup", "down", "2026-11-29T03:00:00+00:00"]]
    ff.alerts.write_text('{"checks": [], "errors": []}')
    assert texts(ff.data(*fargs(ff)), "alerts") == ["no problems"]
    ff.alerts.write_text("[]")
    assert texts(ff.data(*fargs(ff)), "alerts") == ["no problems"]


@needs_yq
def test_fleet_alerts_unreadable_cases(ff):
    assert texts(ff.data(), "alerts") == ["unreadable: alerts: no --alerts file given "
                                          "(run hc-status --problems --json and pass its output)"]
    ff.alerts.write_text("{not json")
    assert texts(ff.data("--alerts", str(ff.alerts)), "alerts") == ["unreadable: alerts: alerts: unparsable JSON"]
    assert texts(ff.data("--alerts", str(ff.tmp / "none.json")), "alerts")[0].startswith(
        "unreadable: alerts: alerts: cannot read")
    ff.alerts.write_text('{"nothing": 1}')
    assert texts(ff.data("--alerts", str(ff.alerts)), "alerts")[0].startswith("unreadable: alerts: unexpected data")


@needs_yq
def test_fleet_alerts_check_errors_are_unreadable_blocks(ff):
    ff.alerts.write_text(json.dumps({"checks": [], "errors": [{"project": "cloud", "error": "URLError: no"}]}))
    assert texts(ff.data("--alerts", str(ff.alerts)), "alerts") == ["unreadable: alerts: cloud: URLError: no"]


# -- apply --

@needs_yq
def test_fleet_apply_states(ff):
    t = table(ff.data(*fargs(ff)), "apply")
    assert t["columns"] == ["machine", "instance", "deployed head", "deployed at", "source head here", "state"]
    assert t["rows"] == [
        ["here", "base", "aaa1111", "2026-11-30T01:00:00Z", "aaa1111", "current"],
        ["here", "overlay", "bbb2222", "2026-11-30T01:00:05Z", "ccc3333", "apply pending"],
        ["other", "base", "aaa1111", "2026-11-30T02:00:00Z", "aaa1111", "current"],
        ["other", "overlay", "zzz9999", "2026-11-30T02:00:05Z", "ccc3333", "apply pending"]]


@needs_yq
def test_fleet_apply_unknown_when_a_head_is_missing(ff):
    (ff.fake / "head-overlay").unlink()          # no source head recoverable for the overlay
    rows = table(ff.data(*fargs(ff)), "apply")["rows"]
    assert [r[5] for r in rows] == ["current", "unknown", "current", "unknown"]
    assert rows[1][4] == "-"
    d = json.loads(json.dumps(APPLY_HERE))
    d["instances"]["base"]["deployed_head"] = None
    ff.put_json("apply.json", d)
    assert table(ff.data(), "apply")["rows"][0][2:6:3] == ["-", "unknown"]


@needs_yq
def test_fleet_bad_apply_file_is_unreadable_and_the_rest_continues(ff):
    junk = ff.tmp / "junk.json"
    junk.write_text("nope")
    d = ff.data("--apply", str(junk), "--apply", str(ff.other))
    assert unreadable(sec(d, "apply")) == ["unreadable: apply junk.json: junk.json: unparsable JSON"]
    assert len(table(d, "apply")["rows"]) == 4
    junk.write_text('{"host": "h"}')
    assert unreadable(sec(ff.data("--apply", str(junk)), "apply"))[0].startswith("unreadable: apply junk.json")


@needs_yq
def test_fleet_apply_status_missing_is_unreadable_not_empty(ff):
    d = ff.data("--apply", str(ff.other), drop=["apply-status"])
    assert unreadable(sec(d, "apply")) == ["unreadable: apply-status: apply-status is not on PATH"]
    assert [r[5] for r in table(d, "apply")["rows"]] == ["unknown", "unknown"]    # the other machine, no heads


# -- window --

@needs_yq
def test_fleet_window_arithmetic_running_maximum_and_old_lines(ff):
    d = ff.data()
    # reset at now+3d, so the week began 4d ago: 4/7 = 57% elapsed. Spent is the MAX in the week (55;
    # the later 40 is a dip, the 99 before the week and the 98 after now are not counted).
    assert d["window"] == {"start": "2026-11-30T10:00:00Z", "end": FNOW}
    assert texts(d, "window") == ["55% of the weekly limit spent, 57% of the week elapsed "
                                  "(resets 2026-12-04T10:00:00Z)"]


@needs_yq
def test_fleet_window_elapsed_is_clamped_and_rounded(ff):
    line = {"ts": FNOW_EPOCH - 60, "seven_day_pct": 12.5, "seven_day_resets_at": FNOW_EPOCH - 3600}
    ff.history.write_text(json.dumps(line) + "\n")
    assert texts(ff.data(), "window")[0].startswith("13% of the weekly limit spent, 100% of the week")
    line["seven_day_resets_at"] = FNOW_EPOCH + 7 * 86400 - 60      # the week began a minute ago; the one reading is older
    ff.history.write_text(json.dumps(dict(line, ts=FNOW_EPOCH - 120)) + "\n")
    assert texts(ff.data(), "window")[0].startswith("unreadable: window: no reading")


@needs_yq
def test_fleet_window_unreadable_cases(ff):
    ff.history.unlink()
    assert texts(ff.data(), "window")[0].startswith("unreadable: window: cannot read ")
    ff.history.write_text('{"ts": 1, "seven_day_pct": 5}\nnot json\n')
    assert texts(ff.data(), "window")[0].startswith("unreadable: window: no usable line")
    ff.history.write_text("")
    assert texts(ff.data(), "window")[0].startswith("unreadable: window: no usable line")


@needs_yq
def test_fleet_window_default_path_is_under_home(ff):
    p = ff.tmp / "home/.local/state/claude-usage/history.jsonl"
    p.parent.mkdir(parents=True)
    p.write_text(ff.history.read_text())
    assert texts(ff.data(history=False), "window")[0].startswith("55% of the weekly limit spent")


# -- node --

@needs_yq
def test_fleet_node_files_lines_and_the_closing_slot(ff):
    blocks = sec(ff.data(*fargs(ff)), "node")
    assert blocks[0] == {"kind": "text", "text": "node-status.txt:"}
    assert blocks[1] == {"kind": "list", "items": ["uptime 3 days", "link ok"]}
    assert blocks[-1] == {"kind": "slot", "prompt": 'node holds announced by the coordinating seat, or "none known"'}
    assert len(blocks) == 3


@needs_yq
def test_fleet_node_line_cap(ff):
    ff.node.write_text("".join("line %d\n" % i for i in range(47)))
    items = sec(ff.data(*fargs(ff)), "node")[1]["items"]
    assert len(items) == 41 and items[39] == "line 39" and items[40] == "… 7 more lines"
    ff.node.write_text("".join("line %d\n" % i for i in range(40)))
    assert len(sec(ff.data(*fargs(ff)), "node")[1]["items"]) == 40          # exactly the cap: no tail line


@needs_yq
def test_fleet_node_unreadable_cases_keep_the_slot(ff):
    d = ff.data()
    assert sec(d, "node")[0] == {"kind": "text", "text": "unreadable: node: no --node file given"}
    assert sec(d, "node")[-1]["kind"] == "slot"
    d = ff.data("--node", str(ff.tmp / "gone.txt"), "--node", str(ff.node))
    assert unreadable(sec(d, "node"))[0].startswith("unreadable: gone.txt: ")
    assert any(b.get("text") == "node-status.txt:" for b in sec(d, "node"))
    ff.node.write_text("\n  \n")
    assert unreadable(sec(ff.data("--node", str(ff.node)), "node")) == ["unreadable: node-status.txt: no lines"]


# -- the whole readout --

@needs_yq
def test_fleet_fatal_cases_exit_2(ff):
    p = ff.frun(drop=["fleet-decl"])
    assert p.returncode == 2 and "fleet-decl is not on PATH" in p.stderr and p.stdout == ""
    write_script(ff.bin, "fleet-decl", "echo 'manifest broken' >&2\nexit 2\n")
    p = ff.frun()
    assert p.returncode == 2 and "fleet-decl --values path failed (exit 2)" in p.stderr and p.stdout == ""


@needs_yq
def test_fleet_bad_now_exits_2(ff):
    p = ff.frun(now="yesterday")
    assert p.returncode == 2 and "not an ISO 8601 time" in p.stderr


@needs_yq
def test_fleet_window_is_the_24_hours_ending_at_now(ff):
    d = ff.data(now="2026-12-01T10:00:00+00:00")
    assert d["window"]["end"] == "2026-12-01T10:00:00+00:00" == d["generated"]
    assert d["window"]["start"] == "2026-11-30T10:00:00Z"


@needs_yq
def test_fleet_every_section_is_present_and_never_empty(ff):
    d = ff.data()
    assert [s["id"] for s in d["sections"]] == [i for i, _ in load_tool().VERBS["fleet"]["sections"]]
    assert all(s["blocks"] for s in d["sections"])


@needs_yq
def test_fleet_collection_writes_no_file(ff):
    ff.write_manifest()

    def state():
        return {str(p): p.stat().st_mtime_ns for p in ff.tmp.rglob("*")
                if p.is_file() and p != ff.manifest and ".git" not in p.parts
                and not p.name.startswith("usage-")}      # the fake usage tool's own call record
    before = state()
    assert ff.frun(*fargs(ff)).returncode == 0
    assert state() == before


@needs_yq
def test_fleet_tool_text_cannot_carry_a_slot_marker(ff):
    p = ff.frun(*fargs(ff))
    assert p.returncode == 0
    assert "[judge x]" in p.stdout and "[judge: x]" not in p.stdout


@needs_yq
def test_fleet_skeleton_lints_once_the_slots_are_filled(ff, tmp_path):
    p = ff.frun(*fargs(ff))
    assert p.returncode == 0, p.stderr
    rc, out, err = lint(tmp_path, fill(p.stdout))
    assert (rc, out) == (0, ""), out + err
    assert lint(tmp_path, p.stdout)[0] == 1


@needs_yq
def test_fleet_from_json_still_works_beside_collection(ff):
    p = ff.frun("--from-json", str(FIX / "fleet.json"))
    assert p.returncode == 0 and p.stdout == (FIX / "fleet.md").read_text(encoding="utf-8")


@needs_yq
def test_golden_fleet_collected_markdown(ff):
    p = ff.frun(*fargs(ff))
    assert p.returncode == 0, p.stderr
    body = p.stdout.partition(OPEN)[0].replace(str(ff.tmp), "<TMP>")
    if os.environ.get("FLEET_READOUT_REGEN"):          # FLEET_READOUT_REGEN=1 rewrites the golden
        (FIX / "fleet-collected.md").write_text(body, encoding="utf-8")
    assert body == (FIX / "fleet-collected.md").read_text(encoding="utf-8")


# --- usage collection ---------------------------------------------------------------------------

W_EPOCH = 1796461200                      # 2026-12-05T09:00:00Z, the fixture week's start
UNOW_EPOCH = W_EPOCH + 2 * 86400
UNOW = "2026-12-07T09:00:00Z"


def read_doc(pct_end=36, gained=36, pph=0.75, available=True):
    """A small claude-usage-report --read document, in the real one's shape."""
    hist = ({"available": True, "since_epoch": W_EPOCH, "pct_at_start": 0, "pct_at_end": pct_end,
             "points_gained": gained, "points_per_hour": pph} if available else {"available": False})
    return {
        "schema": "claude-usage-report.read/1",
        "window": {"from_epoch": W_EPOCH, "to_epoch": UNOW_EPOCH, "hours": 48.0,
                   "weekly_reset_epoch": W_EPOCH},
        "where_it_went": {
            "totals": {"cache_read": 400_000_000, "cache_write": 20_000_000, "output": 5_000_000,
                       "requests": 1234},
            "history": hist,
            "seats": [
                {"seat": "b-seat", "total_cache_read": 150_000_000, "share_pct": 37.5,
                 "proxy_share_pct": 40.0},
                {"seat": "a-seat", "total_cache_read": 250_000_000, "share_pct": 62.5,
                 "proxy_share_pct": 60.0}],
            "proxy": {"total": 90_000_000.0, "per_hour": 1_875_000.0},
            "split": {"main_pct": 75.0, "subagent_pct": 25.0, "subagent_cache_write_pct": 50.0,
                      "subagent_output_pct": 40.0}},
        "context_size": {"main_sessions_by_seat": [
            {"seat": "b-seat", "requests": 700, "avg_context": 187112.79, "share_over_200k_pct": 49.87,
             "share_over_300k_pct": 7.07, "peak_pct_of_1m": 40.45},
            {"seat": "a-seat", "requests": 30, "avg_context": 100000.0, "share_over_200k_pct": 0.0,
             "share_over_300k_pct": 0.0, "peak_pct_of_1m": 12.0}]},
        "subagent_tiering": {
            "subagents": 20,
            "seats": [
                {"seat": "a-seat", "opus": 5, "sonnet": 6, "haiku": 1, "other": 0,
                 "cache_read": 100_000_000, "opus_share_pct": 50.0},
                {"seat": "b-seat", "opus": 1, "sonnet": 6, "haiku": 0, "other": 1,
                 "cache_read": 300_000_000, "opus_share_pct": 10.0}],
            "by_requests": [{"label": "100+ requests", "agents": 3, "cache_read": 1, "share_pct": 60.0},
                            {"label": "under 100", "agents": 17, "cache_read": 1, "share_pct": 40.0}]},
        "always_on_prefix": {
            "main": {"median": 82586, "sessions": 223}, "subagent": {"median": 66534.0, "sessions": 356},
            "prefix_reads": {"main_pct": 44.0, "subagent_pct": 42.0, "all_pct": 43.5}}}


class Usage(object):
    """`usage` collection against a fake claude-usage-report that records its argv."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.fake = tmp / "fake"
        self.fake.mkdir()
        self.history = tmp / "history.jsonl"
        self.history.write_text(json.dumps({"ts": W_EPOCH + 100, "seven_day_pct": 1,
                                            "seven_day_resets_at": W_EPOCH + 7 * 86400}) + "\n")
        write_script(self.bin, "claude-usage-report",
                     'echo "$*" > "$FAKE/args.txt"\n'
                     'if [ -f "$FAKE/rc" ]; then echo "boom" >&2; exit "$(cat "$FAKE/rc")"; fi\n'
                     'cat "$FAKE/read.json"\n')
        self.put(read_doc())

    def put(self, doc):
        (self.fake / "read.json").write_text(doc if isinstance(doc, str) else json.dumps(doc))

    def run(self, *args, history=True, now=UNOW, tool=True):
        sysdirs = []
        for exe in ("sh", "cat"):
            d = os.path.dirname(shutil.which(exe) or "")
            if d and d not in sysdirs:
                sysdirs.append(d)
        env = {**os.environ, "FAKE": str(self.fake), "HOME": str(self.tmp / "home"),
               "PATH": os.pathsep.join(([str(self.bin)] if tool else []) + sysdirs)}
        env.pop("CLAUDE_USAGE_HISTORY", None)
        if history:
            env["CLAUDE_USAGE_HISTORY"] = str(self.history)
        return subprocess.run([sys.executable, str(TOOL), "usage", "--now", now, *args],
                              capture_output=True, text=True, env=env)

    def data(self, *args, **kw):
        p = self.run("--json", *args, **kw)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    def argv(self):
        a = (self.fake / "args.txt").read_text().split()
        return {k: int(a[a.index(k) + 1]) for k in ("--from", "--to", "--weekly-reset")}


@pytest.fixture
def us(tmp_path):
    return Usage(tmp_path)


def lines_of(d, sid):
    out = []
    for b in sec(d, sid):
        if b["kind"] == "text":
            out.append(b["text"])
        elif b["kind"] == "list":
            out += b["items"]
    return out


def test_usage_default_window_is_the_week_start_to_now(us):
    d = us.data()
    assert us.argv() == {"--from": W_EPOCH, "--to": UNOW_EPOCH, "--weekly-reset": W_EPOCH}
    assert d["window"] == {"start": "2026-12-05T09:00:00Z", "end": UNOW} and d["generated"] == UNOW


def test_usage_a_mid_week_from_still_resets_the_curve_at_the_week_start(us):
    mid = W_EPOCH + 86400
    d = us.data("--from", "2026-12-06T09:00:00Z", "--to", "2026-12-07T01:00:00+00:00")
    assert us.argv() == {"--from": mid, "--to": UNOW_EPOCH - 8 * 3600, "--weekly-reset": W_EPOCH}
    assert d["window"] == {"start": "2026-12-06T09:00:00Z", "end": "2026-12-07T01:00:00Z"}


def test_usage_without_history_needs_from_and_resets_at_it(us):
    p = us.run(history=False)
    assert p.returncode == 2 and p.stdout == ""
    assert "gave no week start" in p.stderr and "pass --from" in p.stderr
    us.history.write_text("")
    assert us.run().returncode == 2
    p = us.run("--from", "2026-12-06T09:00:00Z", history=False)
    assert p.returncode == 0, p.stderr
    assert us.argv()["--weekly-reset"] == us.argv()["--from"] == W_EPOCH + 86400


PREV = W_EPOCH - 7 * 86400        # the week before the fixture week


def two_weeks(us, lines=None):
    lines = lines or [(PREV + 100, W_EPOCH), (W_EPOCH + 100, W_EPOCH + 7 * 86400)]
    us.history.write_text("".join(json.dumps({"ts": t, "seven_day_pct": 1, "seven_day_resets_at": r}) + "\n"
                                  for t, r in lines))


def test_usage_the_week_is_found_from_to_not_from_the_newest_line(us):
    two_weeks(us)
    d = us.data("--to", "2026-11-29T09:00:00Z")                  # PREV + 1 day
    assert us.argv() == {"--from": PREV, "--to": PREV + 86400, "--weekly-reset": PREV}
    assert d["window"]["start"] == "2026-11-28T09:00:00Z"
    p = us.run("--from", "2026-11-28T09:00:00Z", "--to", "2026-11-29T09:00:00Z")
    assert p.returncode == 0, p.stderr
    assert us.argv() == {"--from": PREV, "--to": PREV + 86400, "--weekly-reset": PREV}
    us.data()                                                    # now: the later week again
    assert us.argv()["--weekly-reset"] == W_EPOCH


def test_usage_a_from_before_the_week_start_crosses_the_reset_and_exits_2(us):
    two_weeks(us)
    p = us.run("--from", "2026-12-04T09:00:00Z")
    assert p.returncode == 2 and p.stdout == ""
    assert "crosses the weekly reset at 2026-12-05T09:00:00Z" in p.stderr and "split" in p.stderr
    assert us.run("--from", "2026-12-05T09:00:00Z").returncode == 0      # at W is fine


def test_usage_with_no_line_at_or_before_to_the_newest_line_gives_the_week(us):
    two_weeks(us, [(W_EPOCH + 3 * 86400, W_EPOCH + 7 * 86400)])         # the only line is after --to
    d = us.data("--to", "2026-12-06T09:00:00Z")
    assert us.argv() == {"--from": W_EPOCH, "--to": W_EPOCH + 86400, "--weekly-reset": W_EPOCH}
    assert d["window"]["start"] == "2026-12-05T09:00:00Z"


def test_usage_a_week_that_starts_after_to_counts_as_no_week_start(us):
    two_weeks(us, [(PREV, W_EPOCH + 7 * 86400)])                        # its week starts at W_EPOCH
    p = us.run("--to", "2026-12-04T09:00:00Z")
    assert p.returncode == 2 and "gave no week start" in p.stderr
    p = us.run("--from", "2026-12-03T09:00:00Z", "--to", "2026-12-04T09:00:00Z")
    assert p.returncode == 0, p.stderr
    assert us.argv()["--weekly-reset"] == us.argv()["--from"]


def test_usage_from_not_before_to_exits_2(us):
    for args in (["--from", UNOW], ["--from", "2026-12-08T00:00:00Z"],
                 ["--from", "2026-12-06T00:00:00Z", "--to", "2026-12-05T00:00:00Z"]):
        p = us.run(*args)
        assert p.returncode == 2 and "not before" in p.stderr, args


def test_usage_bad_time_exits_2(us):
    assert us.run("--from", "yesterday").returncode == 2


@pytest.mark.parametrize("how", ["rc", "junk", "schema", "missing"])
def test_usage_a_bad_source_makes_both_sections_unreadable(us, how):
    if how == "rc":
        (us.fake / "rc").write_text("3")
    elif how == "junk":
        us.put("not json")
    elif how == "schema":
        us.put(dict(read_doc(), schema="claude-usage-report.read/2"))
    p = us.run("--json", tool=how != "missing")
    assert p.returncode == 0, p.stderr
    d = json.loads(p.stdout)
    want = {"rc": "claude-usage-report --read exited 3: boom",
            "junk": "claude-usage-report --read printed unparsable JSON",
            "schema": "claude-usage-report --read printed schema 'claude-usage-report.read/2'",
            "missing": "claude-usage-report is not on PATH"}[how]
    for sid in ("share", "drivers"):
        assert sec(d, sid) == [{"kind": "text", "text": "unreadable: usage read: " + want
                                + (", not claude-usage-report.read/1" if how == "schema" else "")}]
    assert us.run().returncode == 0


def test_usage_a_malformed_read_is_unreadable_not_a_crash(us):
    doc = read_doc()
    del doc["where_it_went"]["split"]
    us.put(doc)
    d = us.data()
    assert texts(d, "drivers")[0].startswith("unreadable: usage read: unexpected data")
    assert lines_of(d, "share")[0].startswith("36 points in")      # the share does not use `split`


def test_usage_without_limit_history_only_the_points_figures_are_unreadable(us):
    us.put(read_doc(available=False))
    d = us.data()
    share = sec(d, "share")
    assert [b["text"].startswith("unreadable: limit history") for b in share if b["kind"] == "text"] == [True]
    assert [r[-1] for r in share[-1]["rows"]] == ["-", "-"]
    assert not any("points per hour" in x for x in lines_of(d, "share"))
    assert lines_of(d, "drivers")[0].startswith("Totals: cache read 400.0M")


@pytest.mark.parametrize("key", ["points_gained", "pct_at_start", "pct_at_end", "points_per_hour"])
def test_usage_a_null_history_figure_is_the_unreadable_block_not_a_crash(us, key):
    doc = read_doc()
    doc["where_it_went"]["history"][key] = None
    us.put(doc)
    d = us.data()
    share = sec(d, "share")
    assert [b["text"] for b in share if b["kind"] == "text"] == [
        "unreadable: limit history: no limit reading in the window, so there are no points figures"]
    assert [r[-1] for r in share[-1]["rows"]] == ["-", "-"]
    assert lines_of(d, "drivers")[0].startswith("Totals: cache read 400.0M")


def test_usage_share_rate_and_even_pace(us):
    ls = lines_of(us.data(), "share")
    assert ls[0] == "36 points in 48.0 hours: 0% to 36% of the weekly limit."
    assert ls[1] == ("0.75 points per hour against an even pace of 0.60 (100 points over 168 hours), "
                     "1.3 times an even pace.")


def test_usage_share_spent_against_elapsed_at_the_window_end(us):
    # 2 of 7 days gone at the window's end is 28.6%, rounded to 29
    assert lines_of(us.data(), "share")[2] == (
        "36% of the weekly limit spent at 29% of the week elapsed (resets 2026-12-12T09:00:00Z).")
    doc = read_doc()
    doc["window"]["to_epoch"] = W_EPOCH + 7 * 86400 + 5000          # past the reset: clamped
    us.put(doc)
    assert "at 100% of the week elapsed" in lines_of(us.data(), "share")[2]


def test_usage_projection_before_the_reset(us):
    assert lines_of(us.data(), "share")[3] == (
        "If that rate held, the limit would be reached at 2026-12-10T22:20:00Z, 34.7 hours before the reset.")


def test_usage_projection_after_the_reset(us):
    us.put(read_doc(pct_end=10, gained=10, pph=0.2))
    assert lines_of(us.data(), "share")[3] == (
        "If that rate held, the week would reset first, 330.0 hours before the limit would be reached "
        "(at 2026-12-26T03:00:00Z).")


def test_usage_projection_at_the_limit_and_with_no_gain(us):
    us.put(read_doc(pct_end=100, gained=100, pph=2.0))
    assert lines_of(us.data(), "share")[3] == "The weekly limit is reached."
    us.put(read_doc(pct_end=5, gained=0, pph=0.0))
    assert lines_of(us.data(), "share")[3] == "No points were gained in the window."


def test_usage_modeled_points_table_values_and_order(us):
    share = sec(us.data(), "share")
    assert any("a model, not a measurement" in b["text"] for b in share if b["kind"] == "text")
    t = share[-1]
    assert t["columns"] == ["seat", "cache read (M)", "share of cache read", "proxy share", "modeled points"]
    assert t["rows"] == [["b-seat", "150.0", "37.5%", "40.0%", "14.4"],
                         ["a-seat", "250.0", "62.5%", "60.0%", "21.6"]]


def test_usage_drivers_lines(us):
    ls = lines_of(us.data(), "drivers")
    assert ls == [
        "Totals: cache read 400.0M, cache write 20.0M, output 5.0M, 1234 requests.",
        "Main sessions read 75.0% of cache read and subagents 25.0%; subagents wrote 50.0% of cache write "
        "and 40.0% of output.",
        "The always-on prefix: 43.5% of all cache read was re-reading it (main 44.0%, subagents 42.0%).",
        "Median startup context: 82.6k tokens in 223 main sessions, 66.5k tokens in 356 subagent sessions.",
        "Subagents: 20 in all; by model, opus 6, sonnet 12, haiku 1, other 1.",
        "Opus share of subagent cache read: 20.0%.",
        "Subagent cache read by agent size: 100+ requests: 3 agents, 60.0%; under 100: 17 agents, 40.0%.",
        "Priced proxy (the usage tool's input-token equivalents): 90.0M in all, 1.9M per hour."]


def test_usage_request_buckets_are_one_line_naming_the_nesting(us):
    doc = read_doc()
    doc["subagent_tiering"]["by_requests"] = [
        {"label": "150+ requests", "agents": 7, "cache_read": 1, "share_pct": 18.599},
        {"label": "100+ requests", "agents": 28, "cache_read": 1, "share_pct": 43.5047},
        {"label": "under 100", "agents": 332, "cache_read": 1, "share_pct": 56.4953}]
    us.put(doc)
    ls = lines_of(us.data(), "drivers")
    assert [x for x in ls if "agent size" in x] == [
        "Subagent cache read by agent size: 7 agents with 150+ requests read 18.6%; 28 with 100+ requests "
        "(those included) read 43.5%; 332 under 100 read 56.5%."]
    assert not any(x.startswith("By requests") for x in ls)


def test_usage_request_buckets_with_other_labels_list_each_on_one_line(us):
    doc = read_doc()
    doc["subagent_tiering"]["by_requests"] = [
        {"label": "200+ requests", "agents": 1, "cache_read": 1, "share_pct": 10.0},
        {"label": "under 100", "agents": 2, "cache_read": 1, "share_pct": 90.0}]
    us.put(doc)
    assert [x for x in lines_of(us.data(), "drivers") if "agent size" in x] == [
        "Subagent cache read by agent size: 200+ requests: 1 agents, 10.0%; under 100: 2 agents, 90.0%."]
    doc["subagent_tiering"]["by_requests"] = []
    us.put(doc)
    assert not any("agent size" in x for x in lines_of(us.data(), "drivers"))


def test_usage_opus_share_guards_a_zero_read(us):
    doc = read_doc()
    doc["subagent_tiering"]["seats"] = []
    us.put(doc)
    assert "Opus share of subagent cache read: 0.0%." in lines_of(us.data(), "drivers")


def test_usage_context_size_table(us):
    t = sec(us.data(), "drivers")[-1]
    assert t["columns"] == ["seat", "requests", "average context (k tokens)",
                            "share of cache read over 200k", "over 300k", "peak (% of 1M)"]
    assert t["rows"] == [["b-seat", "700", "187.1", "49.9%", "7.1%", "40.5%"],
                         ["a-seat", "30", "100.0", "0.0%", "0.0%", "12.0%"]]


def test_usage_output_is_deterministic_and_text_is_cleaned(us):
    doc = read_doc()
    doc["where_it_went"]["seats"][0]["seat"] = "x [judge: y]\n z"
    us.put(doc)
    a, b = us.run(), us.run()
    assert a.returncode == 0 and a.stdout == b.stdout
    assert "[judge: " not in a.stdout and "x [judge y] z" in a.stdout


def test_usage_skeleton_validates_and_lints_with_no_slots(us, tmp_path):
    p = us.run()
    assert p.returncode == 0, p.stderr
    assert "[judge:" not in p.stdout.partition(OPEN)[0]
    rc, out, err = lint(tmp_path, p.stdout)
    assert (rc, out) == (0, ""), out + err
    assert json.loads(us.run("--json").stdout)["verb"] == "usage"


def test_usage_collection_writes_no_file(us):
    def state():
        return {str(p): p.stat().st_mtime_ns for p in us.tmp.rglob("*")
                if p.is_file() and p.name != "args.txt"}
    before = state()
    assert us.run().returncode == 0
    assert state() == before


# --- week collection ----------------------------------------------------------------------------
# A scratch fleet like the fleet-collection one: THIS tree's `register` and `fleet-decl`, a fake
# `claude-usage-report` that answers --read and --join from files and logs its argv, a fake
# `apply-status`, and real git. alpha is a git repository and the base instance's source.

BASE_SHA = {}


def join_row(project, commits=(), share=50.0, hist=0, turns=0, disp=0, none=False):
    """One window_total project row, in claude-usage-report --join --detail --json's shape."""
    ev = [{"kind": "commit", "epoch": 1, "time_utc": "x", "hash": h, "subject": subj} for h, subj in commits]
    ev.append({"kind": "register", "epoch": 2, "time_utc": "x", "timed": True, "id": "A-1", "title": "t"})
    return {"project": project, "proxy_share_pct": share, "commits": None if none else len(commits),
            "register_entries": hist, "human_turns": turns, "dispatches": disp, "events": ev}


def join_doc(rows, gained=36, dispatches=7):
    return {"schema": "claude-usage-report.join/1", "days": [],
            "window_total": {"weekly_limit": None if gained is None else
                             {"since_epoch": W_EPOCH, "pct_at_start": 0, "pct_at_end": gained,
                              "points_gained": gained},
                             "projects": rows, "total": {"project": "TOTAL", "dispatches": dispatches}}}


def sittings_stats(n=2, no_park=0, scale=1, sign=1):
    """One row of claude-usage-report --phases --json; scale None is a row with nothing to count."""
    v = (lambda x: None) if scale is None else (lambda x: sign * x * scale)
    return {"sittings": n, "no_park": no_park,
            "median_tokens": {"start": v(30000), "resume": v(20000), "work": v(70000), "park": v(10000)},
            "share_pct": {"start": v(23.0), "resume": v(15.4), "work": v(53.8), "park": v(7.8)},
            "median_minutes": v(35), "median_output": v(60000),
            "subagent_input_share_pct": v(36.5), "subagent_output_share_pct": v(52.0)}


def sittings_doc():
    left = [{"seat": "a-seat", "session": "aaaaaaaa", "start_epoch": 1, "start_utc": "x", "reason": "running"}]
    part = lambda **kw: {"total": sittings_stats(**kw), "seats": [dict(seat="a-seat", **sittings_stats(**kw))]}
    return dict(part(), schema="claude-usage-report.phases/1", seats_from="fleet-decl", left_out=left,
                against=dict(part(n=1, scale=None), left_out=[]),
                difference=part(n=1, scale=None))


class WeekFleet(FFleet):
    def __init__(self, tmp):
        super().__init__(tmp)
        self.conventions = {}
        self.kinds = {}
        self.home = tmp / "home"
        self.home.mkdir()
        self.history.write_text(json.dumps({"ts": W_EPOCH + 100, "seven_day_pct": 1,
                                            "seven_day_resets_at": W_EPOCH + 7 * 86400}) + "\n")
        write_script(self.bin, "claude-usage-report",
                     'echo "$*" >> "$FAKE/calls.txt"\n'
                     'case " $* " in\n'
                     '  *" --phases "*) if [ -f "$FAKE/phases.rc" ]; then echo boom >&2; exit 3; fi; '
                     'cat "$FAKE/phases.json";;\n'
                     '  *" --join "*) if [ -f "$FAKE/join.rc" ]; then echo boom >&2; exit 3; fi; '
                     'cat "$FAKE/join.json";;\n'
                     '  *" --read "*) if [ -f "$FAKE/read.rc" ]; then echo boom >&2; exit 3; fi; '
                     'cat "$FAKE/read.json";;\n'
                     'esac\n')
        self.put_json("read.json", read_doc())
        self.put_json("phases.json", sittings_doc())
        (self.fake / "calls.txt").write_text("")

    def write_manifest(self):
        lines = ["projects:"]
        for name, canon in self.projects:
            lines += ["  %s:" % name, "    path: %s" % name]
            if canon:
                lines.append("    canonical: %s" % canon)
            if name in self.conventions:
                lines.append("    commitConvention: %s" % self.conventions[name])
            if name in self.kinds:
                lines.append("    readoutKind: %s" % self.kinds[name])
        self.manifest.write_text("\n".join(lines) + "\n")

    def wrun(self, *args, drop=(), now=UNOW, verb="week"):
        for name in drop:
            (self.bin / name).unlink()
        self.write_manifest()
        sysdirs = []
        for exe in ("git", "yq", "sh", "cat", "env", "basename"):
            d = os.path.dirname(shutil.which(exe) or "")
            if d and d not in sysdirs:
                sysdirs.append(d)
        env = {**os.environ, **GITENV, "FLEET_RECORD": str(self.manifest),
               "FLEET_DEVEL_ROOT": str(self.devel), "FAKE": str(self.fake),
               "PATH": os.pathsep.join([str(self.bin)] + sysdirs), "HOME": str(self.home), "TZ": "America/New_York",
               "CLAUDE_USAGE_HISTORY": str(self.history)}
        env = {k: v for k, v in env.items() if not k.startswith("GIT_DIR")}
        return subprocess.run([sys.executable, str(TOOL), verb, "--now", now, "--human", "Jeremy", *args],
                              capture_output=True, text=True, env=env)

    def wdata(self, *args, **kw):
        p = self.wrun("--json", *args, **kw)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    def put_join(self, rows, **kw):
        self.put_json("join.json", join_doc(rows, **kw))


def seed_decisions_and_friction(a, b):
    """What the week's provisional and friction sections read: a tracker, History lines and Friction lists."""
    (a / "docs/decisions").mkdir(parents=True)
    (a / "docs/decisions/small-1.md").write_text(
        "# Small decisions\n\n"
        "**ABC-DR-0031: The backup runs at 02:00.** 2026-12-06, provisional, alpha-canonical. Subjects: backups, disk.\n"
        "Why: the import runs at midnight.\n\n"
        "**ABC-DR-0032: Too old.** 2026-11-01, provisional, alpha-canonical. Subjects: backups.\n\n"
        "**ABC-DR-0033: Settled.** 2026-12-06, accepted, alpha-canonical. Subjects: backups.\n\n"
        "**ABC-DR-0034: The logs rotate daily.** 2026-12-07, provisional, alpha-canonical. Subjects: backups.\n")
    entry(a / "docs/register", "ABC-0020", "active", "Has a call", history=["2026-12-06"],
          next_="alpha-canonical builds it.")
    hist = a / "docs/register/ABC-0020.md"
    hist.write_text(hist.read_text().replace("### 2026-12-06 (10:00) — h\n\ny\n",
        "### 2026-12-06 (10:00) — h\n\nBuilt it. This seat's call, provisional: the cache is 5 minutes.\nA second provisional line.\n"))
    entry(a / "docs/register", "ABC-0021", "active", "Old call", history=["2026-11-02"],
          next_="alpha-canonical builds it.")
    old = a / "docs/register/ABC-0021.md"
    old.write_text(old.read_text().replace("### 2026-11-02 (10:00) — h\n\ny\n", "### 2026-11-02 (10:00) — h\n\nprovisional but old\n"))
    for repo, eid, lines in (
            (a, "ABC-0030", "- [ ] 2026-12-01, 2026-12-05: the spelling check refused `Colour-It`.\n"
                            "- [ ] 2026-12-06: the lock stalled once.\n"
                            "- [x] 2026-12-02: the port was busy. Change nothing: it is the sandbox.\n"
                            "- [x] 2026-12-03: a bad path, fixed in the tool.\n"
                            "- [ ] 2026-12-04: The Build was slow!\n"),
            (b, "XYZ-0030", "- [ ] 2026-12-05: the build was slow\n")):
        entry(repo / "docs/register", eid, "standing", "Friction", next_="alpha-canonical keeps it.",
              extra="cadence: weekly\nverified: 2026-12-01\n", tasks=lines)


@pytest.fixture
def wk(tmp_path):
    f = WeekFleet(tmp_path)
    f.devel = tmp_path / "home" / "devel"
    a = f.project("alpha", "alpha-canonical")
    commit(a, "x") if False else None
    make_repo(a)
    shas = []
    for name in ("one", "two", "three"):
        shas.append(commit(a, name))
    BASE_SHA["c1"], BASE_SHA["c2"], BASE_SHA["c3"] = shas
    entry(a / "docs/register", "ABC-0001", "active", "First", next_="Waiting on alpha-canonical first, then Jeremy.")
    entry(a / "docs/register", "ABC-0002", "ready", "Second", history=["2026-11-20", "2026-12-06"],
          next_="Setup is done.  Jeremy decides   the schema,\nthen alpha-canonical builds it. Later notes.")
    entry(a / "docs/register", "ABC-0010", "blocked", "Tenth", history=["2026-12-07"],
          next_="jeremy to review " + "word " * 80)
    entry(a / "docs/register", "ABC-0011", "ready", "Old quote", history=["2026-11-28"],
          next_="Jeremy decided this long ago.")                     # History before the window
    entry(a / "docs/register", "ABC-0012", "ready", "Never touched", history=[],
          next_="Jeremy decides.")                                   # no History at all
    entry(a / "docs/register", "ABC-0003", "done", "Closed", closed=True, next_="Jeremy was here.")
    b = f.project("beta", "beta-canonical")
    entry(b / "docs/register", "XYZ-0001", "idea", "Beta idea", next_="beta-canonical only.")
    seed_decisions_and_friction(a, b)
    f.project("gamma")                                     # no register
    d = f.project("delta")                                 # a register that fails
    (d / "docs/register").mkdir(parents=True)
    f.conventions["beta"] = "own"
    f.put_json("apply.json", {"host": "here", "instances": {
        "base": {"deployed_head": shas[1], "deployed_at": "t", "source": str(a)},
        "overlay": {"deployed_head": "bbb2222", "deployed_at": "t", "source": "/src/overlay"}}})
    f.put("head-alpha", shas[2][:9] + "\n")
    f.put("head-overlay", "bbb2222\n")
    h = str(f.home)
    f.shas = shas
    f.rows = [
        join_row("~/devel/alpha", [(shas[0], "feat: one"), (shas[1], "fix(core): two"), (shas[2], "wip stuff")],
                 share=60.0, hist=3, turns=5),
        join_row("~/devel/beta", [("b" * 40, "feat: not classified")], share=30.0, hist=1, turns=2),
        join_row("~/devel/gamma", [("c" * 40, "docs: g")], share=10.0),
    ]
    f.put_join(f.rows)
    return f


def wsec(d, sid):
    return sec(d, sid)


def bought(d):
    t = [b for b in sec(d, "bought") if b["kind"] == "table"][0]
    return t, {r[0]: dict(zip(t["columns"], r)) for r in t["rows"]}


BOUGHT_COLUMNS = ["project", "points", "commits", "feat+fix", "tooling", "docs", "other", "feature points",
                  "tooling points", "in use / built", "for Jeremy", "History entries", "human turns", "what it bought"]


@needs_yq
def test_week_reads_usage_twice_and_the_sittings_once_with_the_usage_window(wk):
    wk.wdata()
    calls = (wk.fake / "calls.txt").read_text().splitlines()
    t1 = W_EPOCH + 2 * 86400
    assert calls == ["--read --from %d --to %d --weekly-reset %d --json" % (W_EPOCH, t1, W_EPOCH),
                     "--join --detail --json --from %d --to %d --weekly-reset %d" % (W_EPOCH, t1, W_EPOCH),
                     "--phases --from %d --to %d --against %d %d --json"
                     % (W_EPOCH, t1, W_EPOCH - 7 * 86400, W_EPOCH)]
    d = wk.wdata()
    assert d["window"] == {"start": "2026-12-05T09:00:00Z", "end": "2026-12-07T09:00:00Z"}
    assert d["generated"] == "2026-12-07T09:00:00Z" and d["verb"] == "week"


@needs_yq
def test_week_window_errors_are_usage_exit_2(wk):
    p = wk.wrun("--from", "2026-12-01T00:00:00Z")
    assert p.returncode == 2 and "crosses the weekly reset" in p.stderr and p.stdout == ""
    assert wk.wrun("--to", "nonsense").returncode == 2
    assert wk.wrun("--from", "2026-12-07T09:00:00Z").returncode == 2


@needs_yq
def test_week_share_and_drivers_are_the_usage_sections_and_dispatches_follow(wk):
    d = wk.wdata()
    (wk.tmp / "u").mkdir()
    ud = Usage(wk.tmp / "u").data()
    assert wsec(d, "share") == sec(ud, "share")
    assert wsec(d, "drivers")[:-1] == sec(ud, "drivers")
    assert wsec(d, "drivers")[-1] == {"kind": "text", "text": "Dispatches recorded: 7 (the work log records "
            "no model tier for a dispatch; subagents by model are above)."}


@needs_yq
def test_week_bought_columns_and_points_model(wk):
    t, rows = bought(wk.wdata())
    assert t["columns"] == BOUGHT_COLUMNS
    assert [r[0] for r in t["rows"]] == ["~/devel/alpha", "~/devel/beta", "~/devel/gamma"]    # the join's order
    assert [r["points"] for r in rows.values()] == ["21.6", "10.8", "3.6"]    # 36 * share / 100
    assert rows["~/devel/alpha"]["History entries"] == "3" and rows["~/devel/alpha"]["human turns"] == "5"
    assert rows["~/devel/alpha"]["what it bought"] == {
        "slot": "~/devel/alpha: in use, for Jeremy, built not in use, one short line each"}
    first, second = [b for b in sec(wk.wdata(), "bought")][:2]
    assert first == {"kind": "text", "text": "Points by project are modeled: the window's points split by "
                     "each project's share of the priced proxy."}
    assert second == {"kind": "text", "text": "Feature and tooling points are a model too: a tooling "
                      "repository's points are all tooling, and a product repository's split by its "
                      "feat+fix and tooling commit counts, docs and other counted in neither."}


# The feature and tooling points: the repository-kind model, read from the manifest's readoutKind.
def kind_split(r):
    return (r["feature points"], r["tooling points"])


SPLIT_SUBJECTS = ["feat: a", "build: b", "ci: c", "chore(x): d", "docs: e", "docs: f", "wip g"]


@needs_yq
def test_week_a_product_splits_its_points_by_feat_fix_and_tooling_counts(wk):
    wk.kinds["alpha"] = "product"
    wk.put_join([join_row("~/devel/alpha", [("%040x" % i, s) for i, s in enumerate(SPLIT_SUBJECTS)],
                          share=50.0)])
    r = bought(wk.wdata())[1]["~/devel/alpha"]
    # 18 points, 1 feat+fix against 3 tooling: docs (2) and other (1) count in neither, which a
    # denominator of 7 (2.6 / 7.7) or of 6 (3.0 / 9.0) would not give
    assert (r["points"], r["feat+fix"], r["tooling"]) == ("18.0", "1", "3")
    assert kind_split(r) == ("4.5", "13.5")


@needs_yq
def test_week_a_tooling_repository_gives_all_its_points_to_tooling(wk):
    wk.kinds.update(gamma="tooling", beta="tooling")
    wk.put_join([join_row("~/devel/gamma", [("a" * 40, "feat: a"), ("b" * 40, "fix: b")], share=10.0),
                 join_row("~/devel/beta", [("c" * 40, "feat: c")], share=30.0),
                 join_row("~/devel/alpha", none=True, share=60.0)])
    wk.kinds["alpha"] = "tooling"
    rows = bought(wk.wdata())[1]
    assert kind_split(rows["~/devel/gamma"]) == ("0.0", "3.6")       # its feat commits do not count as feature
    assert kind_split(rows["~/devel/beta"]) == ("0.0", "10.8")       # an own convention does not matter
    assert kind_split(rows["~/devel/alpha"]) == ("0.0", "21.6")      # nor an unreadable git


@needs_yq
def test_week_a_product_split_with_no_basis_prints_a_dash(wk):
    wk.kinds.update(alpha="product", gamma="product")
    wk.put_join([join_row("~/devel/gamma", [("a" * 40, "docs: a"), ("b" * 40, "wip")], share=10.0),
                 join_row("~/devel/alpha", none=True, share=60.0)])
    rows = bought(wk.wdata())[1]
    assert kind_split(rows["~/devel/gamma"]) == ("-", "-")           # no feat+fix or tooling commit
    assert kind_split(rows["~/devel/alpha"]) == ("-", "-")           # the join could not read its git


@needs_yq
def test_week_a_product_with_its_own_convention_cannot_be_split(wk):
    wk.kinds["beta"] = "product"
    assert kind_split(bought(wk.wdata())[1]["~/devel/beta"]) == ("own convention", "own convention")


@needs_yq
def test_week_split_undeclared_unmatched_and_without_points(wk):
    wk.kinds["gamma"] = "product"
    rows = bought(wk.wdata())[1]
    assert kind_split(rows["~/devel/alpha"]) == ("undeclared", "undeclared")   # a manifest repository, no key
    assert kind_split(rows["~/devel/gamma"]) == ("-", "-")           # a product with only a docs commit
    wk.put_join([join_row("~/devel/stranger", [("a" * 40, "feat: a")])])
    assert kind_split(bought(wk.wdata())[1]["~/devel/stranger"]) == ("-", "-")
    wk.kinds["alpha"] = "tooling"
    wk.put_join(wk.rows, gained=None)
    assert kind_split(bought(wk.wdata())[1]["~/devel/alpha"]) == ("-", "-")


@needs_yq
def test_week_an_unreadable_readout_kind_is_contained_to_the_split(wk):
    real = wk.bin / "fleet-decl"
    real.rename(wk.bin / "fleet-decl-real")
    write_script(wk.bin, "fleet-decl", 'case " $* " in *" readoutKind "*) echo boom >&2; exit 2;; esac\n'
                 'exec "$(dirname "$0")/fleet-decl-real" "$@"\n')
    d = wk.wdata()
    rows = bought(d)[1]
    assert {kind_split(r) for r in rows.values()} == {("unreadable", "unreadable")}
    assert rows["~/devel/alpha"]["feat+fix"] == "2"             # the class counts still print
    assert any(t.startswith("unreadable: manifest readoutKind: ") for t in unreadable(sec(d, "bought")))


@needs_yq
def test_week_points_are_a_dash_without_a_limit_reading(wk):
    wk.put_join(wk.rows, gained=None)
    _, rows = bought(wk.wdata())
    assert {r["points"] for r in rows.values()} == {"-"}
    doc = join_doc(wk.rows)
    doc["window_total"]["weekly_limit"]["points_gained"] = None
    wk.put_json("join.json", doc)
    assert {r["points"] for r in bought(wk.wdata())[1].values()} == {"-"}


@needs_yq
def test_week_commit_types_are_classified(wk):
    subs = ["feat: a", "fix(core): b", "feat(core)!: c", "fix!: d", "build: e", "ci: f", "test: g",
            "perf: h", "refactor: i", "chore: j", "style: k", "revert: l", "docs: m", "docs(x): n",
            "Update things", "wip", "deps: o", "feat without colon"]
    wk.put_join([join_row("~/devel/gamma", [(("%040x" % i), s) for i, s in enumerate(subs)])])
    r = bought(wk.wdata())[1]["~/devel/gamma"]
    assert (r["commits"], r["feat+fix"], r["tooling"], r["docs"], r["other"]) == ("18", "4", "8", "2", "4")


@needs_yq
def test_week_each_class_alone(wk):
    for subj, col in (("feat: a", "feat+fix"), ("fix: a", "feat+fix"), ("build: a", "tooling"),
                      ("docs: a", "docs"), ("Whatever", "other"), ("feat(a b)!: z", "feat+fix")):
        wk.put_join([join_row("~/devel/gamma", [("a" * 40, subj)])])
        r = bought(wk.wdata())[1]["~/devel/gamma"]
        assert {c: r[c] for c in ("feat+fix", "tooling", "docs", "other")} == {
            c: ("1" if c == col else "0") for c in ("feat+fix", "tooling", "docs", "other")}, subj


@needs_yq
def test_week_own_convention_prints_in_all_four_cells(wk):
    r = bought(wk.wdata())[1]["~/devel/beta"]
    assert (r["commits"], r["feat+fix"], r["tooling"], r["docs"], r["other"]) == ("1", *["own convention"] * 4)
    assert bought(wk.wdata())[1]["~/devel/gamma"]["docs"] == "1"          # a project not declared own


@needs_yq
def test_week_a_project_in_no_manifest_repository_is_classified_normally(wk):
    wk.put_join([join_row("~/devel/stranger", [("a" * 40, "feat: a")])])
    r = bought(wk.wdata())[1]["~/devel/stranger"]
    assert (r["feat+fix"], r["in use / built"], r["for Jeremy"]) == ("1", "-", "-")


@needs_yq
def test_week_in_use_and_built_split_by_reachability(wk):
    r = bought(wk.wdata())[1]
    assert r["~/devel/alpha"]["in use / built"] == "2 / 1"        # one and two are in the deployed head, three is not
    assert r["~/devel/beta"]["in use / built"] == "-" and r["~/devel/gamma"]["in use / built"] == "-"
    wk.put_join([join_row("~/devel/alpha", [(wk.shas[0], "feat: a"), ("d" * 40, "feat: elsewhere")])])
    assert bought(wk.wdata())[1]["~/devel/alpha"]["in use / built"] == "1 / 1"


@needs_yq
def test_week_in_use_is_one_rev_list_per_instance(wk):
    log = wk.tmp / "git.log"
    real = shutil.which("git")
    write_script(wk.bin, "git", 'echo "$*" >> %s\nexec %s "$@"\n' % (log, real))
    wk.wdata()
    assert [ln for ln in log.read_text().splitlines() if "rev-list" in ln] == \
        ["-C %s rev-list %s" % (wk.devel / "alpha", wk.shas[1])]


@needs_yq
def test_week_dirty_missing_or_failing_deployed_head_is_unreadable(wk):
    for dep in (wk.shas[1] + "-dirty", None, "0" * 40):
        inst = {"deployed_at": "t", "source": str(wk.devel / "alpha")}
        if dep:
            inst["deployed_head"] = dep
        wk.put_json("apply.json", {"host": "here", "instances": {"base": inst}})
        assert bought(wk.wdata())[1]["~/devel/alpha"]["in use / built"] == "unreadable", dep


@needs_yq
def test_week_for_jeremy_counts_open_entries_whose_next_actor_is_a_human(wk):
    r = bought(wk.wdata())[1]
    assert r["~/devel/alpha"]["for Jeremy"] == "2"       # ABC-0002 and ABC-0010; ABC-0001 names the seat first
    assert r["~/devel/beta"]["for Jeremy"] == "0"        # a register with no human actor
    assert r["~/devel/gamma"]["for Jeremy"] == "-"       # no register
    assert r["~/devel/alpha"]["points"] == "21.6"


@needs_yq
def test_week_failing_register_makes_only_its_cells_and_rows_unreadable(wk):
    wk.put_join(wk.rows + [join_row("~/devel/delta", [("e" * 40, "feat: z")], share=0.0)])
    d = wk.wdata()
    r = bought(d)[1]
    assert r["~/devel/delta"]["for Jeremy"] == "unreadable" and r["~/devel/alpha"]["for Jeremy"] == "2"
    rows = [b for b in sec(d, "waits") if b["kind"] == "table"][0]["rows"]
    assert len(rows) == 2
    bad = unreadable(sec(d, "waits"))
    assert len(bad) == 1 and bad[0].startswith("unreadable: %s: " % (wk.devel / "delta/docs/register"))


@needs_yq
def test_week_waits_table_sentence_order_and_cut(wk):
    d = wk.wdata()
    t = [b for b in sec(d, "waits") if b["kind"] == "table"][0]
    assert t["columns"] == ["entry", "project", "status", "last History", "the sentence that names him"]
    assert [r[0] for r in t["rows"]] == ["ABC-0002: Second", "ABC-0010: Tenth"]    # entry id order, not text order
    assert t["rows"][0][1:4] == ["alpha", "ready", "2026-12-06"]
    assert t["rows"][0][4] == "Jeremy decides the schema, then alpha-canonical builds it."
    s = t["rows"][1][4]
    assert len(s) == 200 and s.endswith("...") and s.startswith("jeremy to review word word")
    assert sec(d, "waits")[-1] == {"kind": "slot", "prompt": "correct any row the heuristic misread, and add "
            "what else waits on him that no register names"}


@needs_yq
def test_week_a_human_entry_counts_only_with_History_in_the_window_by_local_date(wk):
    d = wk.wdata()
    ids = [r[0].split(":")[0] for b in sec(d, "waits") if b["kind"] == "table" for r in b["rows"]]
    assert ids == ["ABC-0002", "ABC-0010"]                    # ABC-0011 is before, ABC-0012 has no History
    assert bought(d)[1]["~/devel/alpha"]["for Jeremy"] == "2"   # the same rule in section 2
    reg = wk.devel / "alpha/docs/register"
    # the end date is local: 2026-12-08T02:00Z is 2026-12-07 in New York, so a 12-08 heading is outside
    entry(reg, "ABC-0013", "ready", "Edge", history=["2026-12-08"], next_="Jeremy decides.")
    entry(reg, "ABC-0014", "ready", "Start day", history=["2026-12-05"], next_="Jeremy decides.")
    d = wk.wdata("--to", "2026-12-08T02:00:00Z")
    ids = [r[0].split(":")[0] for b in sec(d, "waits") if b["kind"] == "table" for r in b["rows"]]
    assert ids == ["ABC-0002", "ABC-0010", "ABC-0014"]        # the start date itself is inside
    assert bought(d)[1]["~/devel/alpha"]["for Jeremy"] == "3"


@needs_yq
def test_week_waits_with_no_human_entry(wk):
    for p in (wk.devel / "alpha/docs/register").glob("ABC-000[12].md"):
        p.unlink()
    (wk.devel / "alpha/docs/register/ABC-0010.md").unlink()
    for p in (wk.devel / "alpha/docs/register").glob("ABC-001[12].md"):
        p.unlink()
    entry(wk.devel / "alpha/docs/register", "ABC-0001", "active", "First", next_="alpha-canonical only.")
    d = wk.wdata()
    assert "no open entry with History in the window names a human as its next actor" in [b.get("text") for b in sec(d, "waits")]
    assert not [b for b in sec(d, "waits") if b["kind"] == "table"]


@needs_yq
def test_week_apply_line_names_each_instance_that_is_behind(wk):
    d = wk.wdata()
    assert sec(d, "waits")[0] == {"kind": "text", "text": "The next full apply: base %s (deployed %s)."
                                  % (wk.shas[2][:9], wk.shas[1])}
    wk.put_json("apply.json", {"host": "here", "instances": {
        "base": {"deployed_head": wk.shas[1], "deployed_at": "t", "source": str(wk.devel / "alpha")},
        "overlay": {"deployed_head": "bbb2222", "deployed_at": "t", "source": "/src/overlay"}}})
    wk.put("head-overlay", "ccc3333\n")
    wk.put("head-alpha", wk.shas[1][:9] + "\n")
    assert sec(wk.wdata(), "waits")[0]["text"] == "The next full apply: overlay ccc3333 (deployed bbb2222)."
    wk.put("head-overlay", "bbb2222\n")
    assert sec(wk.wdata(), "waits")[0] == {"kind": "text",
                                           "text": "Apply: every instance deployed at its source head."}


@needs_yq
def test_week_apply_status_missing_is_unreadable_where_needed(wk):
    d = wk.wdata(drop=["apply-status"])
    assert unreadable(sec(d, "waits"))[0].startswith("unreadable: apply-status: ")
    r = bought(d)[1]
    assert r["~/devel/alpha"]["in use / built"] == "unreadable" and r["~/devel/alpha"]["for Jeremy"] == "2"
    assert [b for b in sec(d, "waits") if b["kind"] == "table"]       # the table needs no ledger


@needs_yq
@pytest.mark.parametrize("how", ["rc", "junk", "schema", "missing"])
def test_week_a_failing_join_degrades_sections_2_and_3_and_4_tail_only(wk, how):
    if how == "rc":
        (wk.fake / "join.rc").write_text("1")
    elif how == "junk":
        wk.put("join.json", "not json")
    elif how == "schema":
        doc = join_doc(wk.rows)
        doc["schema"] = "claude-usage-report.join/2"
        wk.put_json("join.json", doc)
    d = wk.wdata(drop=["claude-usage-report"] if how == "missing" else ())
    if how == "missing":
        return
    for sid in ("bought", "projects"):
        assert unreadable(sec(d, sid)) and unreadable(sec(d, sid))[0].startswith("unreadable: usage join: ")
        assert not [b for b in sec(d, sid) if b["kind"] == "table"]
    assert [b for b in sec(d, "projects") if b["kind"] == "slot"]
    assert sec(d, "share") and not unreadable(sec(d, "share"))
    assert sec(d, "drivers")[0]["kind"] == "list" and unreadable(sec(d, "drivers"))
    assert [b for b in sec(d, "waits") if b["kind"] == "table"]
    assert d["sections"][4]["blocks"][-1]["kind"] == "slot"
    if how == "schema":
        assert "claude-usage-report.join/1" in unreadable(sec(d, "bought"))[0]


@needs_yq
def test_week_sittings_is_the_total_and_each_seat_against_the_week_before(wk):
    blocks = sec(wk.wdata(), "sittings")
    table = [b for b in blocks if b["kind"] == "table"][0]
    assert table["columns"] == ["seat", "week", "sittings", "no park", "start (k)", "resume (k)", "work (k)",
                                "park (k)", "start share", "resume share", "work share", "park share",
                                "minutes", "output (k)", "subagent input", "subagent output"]
    assert [r[:2] for r in table["rows"]] == [
        ["total", "this"], ["total", "before"], ["total", "change"],
        ["a-seat", "this"], ["a-seat", "before"], ["a-seat", "change"]]
    assert table["rows"][0][2:] == ["2", "0", "30.0", "20.0", "70.0", "10.0", "23.0%", "15.4%", "53.8%",
                                    "7.8%", "35", "60.0", "36.5%", "52.0%"]
    assert table["rows"][1][2:] == ["1", "0"] + ["-"] * 12
    assert table["rows"][2][2:4] == ["+1", "+0"]
    said = " ".join(b["text"] for b in blocks if b["kind"] == "text")
    assert "not whether an answer was good" in said and "fleet-decl --canonicals" in said
    assert "Left out: 1 this week, 0 the week before" in said


@needs_yq
def test_week_sittings_change_is_signed(wk):
    doc = sittings_doc()
    doc["difference"]["total"] = sittings_stats(n=-1, scale=1, sign=-1)
    wk.put_json("phases.json", doc)
    row = [b for b in sec(wk.wdata(), "sittings") if b["kind"] == "table"][0]["rows"][2]
    assert row[2:5] == ["-1", "+0", "-30.0"] and row[8] == "-23.0%"


@needs_yq
@pytest.mark.parametrize("how", ["rc", "junk", "schema", "shape", "missing"])
def test_week_a_failing_sittings_read_is_one_unreadable_block(wk, how):
    if how == "rc":
        (wk.fake / "phases.rc").write_text("1")
    elif how == "junk":
        wk.put("phases.json", "not json")
    elif how == "schema":
        wk.put_json("phases.json", dict(sittings_doc(), schema="claude-usage-report.phases/2"))
    elif how == "shape":
        wk.put_json("phases.json", {"schema": "claude-usage-report.phases/1"})
    d = wk.wdata(drop=["claude-usage-report"] if how == "missing" else ())
    blocks = sec(d, "sittings")
    assert len(blocks) == 1 and blocks[0]["text"].startswith("unreadable: sittings: ")


def test_week_help_covers_the_sittings():
    text = " ".join(run("--help").stdout.split())
    assert "--phases" in text and "claude-usage-report.phases/1" in text and "Sittings" in text


@needs_yq
def test_week_a_failing_read_degrades_sections_1_and_4_only(wk):
    (wk.fake / "read.rc").write_text("1")
    d = wk.wdata()
    assert unreadable(sec(d, "share"))[0].startswith("unreadable: usage read: ")
    assert unreadable(sec(d, "drivers"))[0].startswith("unreadable: usage read: ")
    assert sec(d, "drivers")[-1]["text"].startswith("Dispatches recorded: 7")
    assert [b for b in sec(d, "bought") if b["kind"] == "table"]


@needs_yq
def test_week_a_failing_manifest_keeps_the_readout_and_the_waits_slot(wk):
    write_script(wk.bin, "fleet-decl", "echo 'manifest broken' >&2\nexit 2\n")
    d = wk.wdata()
    waits = sec(d, "waits")
    assert any(t.startswith("unreadable: manifest") for t in unreadable(waits))
    assert waits[-1] == {"kind": "slot", "prompt": "correct any row the heuristic misread, and add "
                                                   "what else waits on him that no register names"}
    assert sec(d, "share") and [b for b in sec(d, "bought") if b["kind"] == "table"]


@needs_yq
def test_week_no_activity_in_the_window(wk):
    wk.put_join([])
    d = wk.wdata()
    assert sec(d, "bought")[-1] == {"kind": "text", "text": "no activity in the window"}
    assert not [b for b in sec(d, "bought") if b["kind"] == "table"]
    assert sec(d, "projects") == [{"kind": "slot", "prompt": "what the week amounted to"}]


@needs_yq
def test_week_projects_section_has_one_slot_per_project_row(wk):
    assert sec(wk.wdata(), "projects") == [
        {"kind": "slot", "prompt": "%s: what its week amounted to, in a few lines" % p}
        for p in ("~/devel/alpha", "~/devel/beta", "~/devel/gamma")]


@needs_yq
def test_week_a_project_name_cannot_break_the_slot_rules(wk):
    wk.put_join([join_row("~/devel/we]ird [judge: x]", [])])
    p = wk.wrun()
    assert p.returncode == 0, p.stderr
    assert "[judge: x]" not in p.stdout.partition(OPEN)[0]


@needs_yq
def test_week_collection_writes_no_file(wk):
    def state():
        return {str(p): p.stat().st_mtime_ns for p in wk.tmp.rglob("*")
                if p.is_file() and ".git" not in p.parts and p.name not in ("calls.txt", "mani.yaml")}
    wk.write_manifest()
    before = state()
    assert wk.wrun().returncode == 0
    assert state() == before


@needs_yq
def test_week_skeleton_lints_once_the_slots_are_filled_and_refuses_a_left_slot(wk, tmp_path):
    p = wk.wrun()
    assert p.returncode == 0, p.stderr
    rc, out, err = lint(tmp_path, fill(p.stdout))
    assert (rc, out) == (0, ""), out + err
    filled = fill(p.stdout)
    left = filled.replace("Filled paragraph.", "[judge: what the week amounted to]", 1)
    rc, out, _ = lint(tmp_path, left)
    assert rc == 1 and "unfilled slot" in out
    rc, out, _ = lint(tmp_path, p.stdout)
    assert rc == 1 and "unfilled slot" in out


@needs_yq
def test_golden_week_collected_markdown(wk):
    wk.kinds.update(alpha="product", gamma="tooling")      # beta stays undeclared
    p = wk.wrun()
    assert p.returncode == 0, p.stderr
    body = p.stdout.partition(OPEN)[0].replace(str(wk.tmp), "<TMP>")
    for k, v in BASE_SHA.items():
        body = body.replace(v, "<%s>" % k).replace(v[:9], "<%s>" % k)
    if os.environ.get("FLEET_READOUT_REGEN"):
        (FIX / "week-collected.md").write_text(body, encoding="utf-8")
    assert body == (FIX / "week-collected.md").read_text(encoding="utf-8")


def rows_after(d, sid, label):
    bl = sec(d, sid)
    i = next(n for n, b in enumerate(bl) if b == {"kind": "text", "text": label})
    return bl[i + 1].get("rows", [])


@needs_yq
def test_week_provisional_reads_the_tracker_and_the_history_grouped_by_topic(wk):
    t = [b for b in wsec(wk.wdata(), "provisional") if b["kind"] == "table"][0]
    assert t["columns"] == ["topic", "project", "date", "the decision", "decided by"]
    assert t["rows"] == [
        ["ABC-0020: Has a call", "alpha", "2026-12-06",
         "Built it. This seat's call, provisional: the cache is 5 minutes.", "-"],
        ["backups", "alpha", "2026-12-06", "ABC-DR-0031: The backup runs at 02:00", "alpha-canonical"],
        ["backups", "alpha", "2026-12-07", "ABC-DR-0034: The logs rotate daily", "alpha-canonical"]]
    assert wsec(wk.wdata(), "provisional")[-1]["kind"] == "slot"       # a required judged paragraph


@needs_yq
def test_week_provisional_with_none_says_so_and_keeps_its_slot(wk):
    import shutil as sh
    sh.rmtree(wk.devel / "alpha/docs/decisions")
    for f in ("ABC-0020", "ABC-0021"):
        (wk.devel / "alpha/docs/register" / (f + ".md")).unlink()
    assert wsec(wk.wdata(), "provisional")[0] == {
        "kind": "text", "text": "no decision marked provisional has a date in the window"}
    assert wsec(wk.wdata(), "provisional")[-1]["kind"] == "slot"


@needs_yq
def test_week_friction_names_the_three_things(wk):
    d = wk.wdata()
    assert rows_after(d, "friction", "Happened twice and still open:") == [
        ["alpha", "2026-12-01, 2026-12-05: the spelling check refused `Colour-It`."]]
    assert rows_after(d, "friction", "Closed with no change:") == [
        ["alpha", "2026-12-02: the port was busy. Change nothing: it is the sandbox."]]
    assert rows_after(d, "friction", "The same in several seats:") == [
        ["alpha", "2026-12-04: The Build was slow!"], ["beta", "2026-12-05: the build was slow"]]
    assert wsec(d, "friction")[-1]["kind"] == "slot"


@needs_yq
def test_week_friction_with_no_list_says_none(wk):
    for repo, eid in (("alpha", "ABC-0030"), ("beta", "XYZ-0030")):
        (wk.devel / repo / "docs/register" / (eid + ".md")).unlink()
    d = wk.wdata()
    for label in ("Happened twice and still open:", "Closed with no change:", "The same in several seats:"):
        bl = wsec(d, "friction")
        assert bl[bl.index({"kind": "text", "text": label}) + 1] == {"kind": "text", "text": "none"}


# --- week: a register in the new form ------------------------------------------------------------
# The week's lines for a register in the new form (an entry as a folder holding state.md) come from
# comparing the register at two commits. Each case builds a repository whose commits are dated
# around the fixture window (2026-12-05T09:00Z to 2026-12-07T09:00Z).

NF_START = "2026-11-21T12:00:00+0000"      # before the window, and before the idle span's start
NF_MID = "2026-12-06T10:00:00+0000"
NF_END = "2026-12-06T20:00:00+0000"
NF_STATE = """# {id}: {title}

- **What:** w.
- **Wanted:** x.
- **Goals:** g.
- **Non-goals:** n.
- **Agreed:** not yet.
- **Status:** {status}
- **Parts:**
  - {id}.1 One: queued
- **Where it stands:** at the start.
- **Done when:** it is done.
"""
NF_PART = """# {id}.{n}: Part

- **Status:** {status}
- **Done when:** the part is done.

## Tasks

{tasks}
"""


def nf_task(eid, n, k, box=" "):
    return "- [%s] %s.%d.%d task %d" % (box, eid, n, k, k)


def nf_entry(repo, eid, status="queued", title=None, parts=None):
    """Write the folder of an entry. `parts` is {n: (status, [task lines])}; None gives part 1, queued."""
    d = repo / "docs" / "register" / eid
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "state.md").write_text(NF_STATE.format(id=eid, title=title or "Title of " + eid, status=status))
    for n, (pstatus, tasks) in (parts if parts is not None else {1: ("queued", [nf_task(eid, 1, 1)])}).items():
        (d / ("part-%d.md" % n)).write_text(NF_PART.format(id=eid, n=n, status=pstatus, tasks="\n".join(tasks)))


def nf_intent(repo, now=(), next_=(), later=()):
    def group(name, ids):
        return "## %s\n\n%s\n" % (name, "".join("- %s: Title of %s\n" % (i, i) for i in ids))
    (repo / "docs" / "register" / "INTENT.md").write_text(
        "# Intent\n\n" + "\n".join((group("Now", now), group("Next", next_), group("Later", later))))


def nf_commit(repo, date):
    git(repo, "add", "-A", "docs")
    git(repo, "commit", "-qm", "register " + date, date=date)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def nfw(tmp_path):
    f = WeekFleet(tmp_path)
    f.devel = tmp_path / "home" / "devel"
    f.repo = f.project("nf", "nf-canonical")
    make_repo(f.repo)
    f.put_join([])
    return f


def nf_read(d, name="nf"):
    """The week's lines for one register, as a dict: each label's items (None when it prints no
    list), the notes, and the Now group (None when it did not print)."""
    ids = [s["id"] for s in d["sections"]]
    assert "newform" in ids, "no section for the new form: %s" % ids
    out, notes, now, cur = {}, [], None, False
    last = None
    for b in sec(d, "newform"):
        if b["kind"] == "slot":
            continue
        if b["kind"] == "text" and b["text"].startswith("Register: "):
            cur = b["text"] == "Register: " + name
            continue
        if not cur:
            continue
        if b["kind"] == "text":
            t = b["text"]
            if t.startswith("Note: "):
                notes.append(t[len("Note: "):])
                last = None
            elif t.startswith("Is Now still right?"):
                now, last = [], "now"
                if t.endswith("empty."):
                    last = None
            else:
                label, _, n = t.rpartition(": ")
                out[label] = []
                last = label
        else:
            if last == "now":
                now = b["items"]
            else:
                out[last] = b["items"]
    return {"lines": out, "notes": notes, "now": now}


def nf_week(f):
    return nf_read(f.wdata())


def nf_names(f):
    """The ids that each list holds, for the cases that compare lists only."""
    r = nf_week(f)["lines"]
    return {k: [i.split(":")[0].split(" ")[0] for i in v] for k, v in r.items()}


@needs_yq
def test_nf_an_entry_open_at_the_start_done_in_the_middle_and_queued_at_the_end_is_in_neither_list(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done")
    nf_commit(nfw.repo, NF_MID)
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_END)
    got = nf_names(nfw)
    assert got["Entries closed"] == [] and got["Entries opened"] == []


@needs_yq
def test_nf_an_entry_absent_at_the_start_and_done_at_the_end_is_in_both_lists(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0002", "done", title="Opened and closed")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)["lines"]
    assert r["Entries closed"] == ["ABC-0002: Opened and closed"]
    assert r["Entries opened"] == ["ABC-0002: Opened and closed"]


@needs_yq
def test_nf_an_entry_done_at_the_start_and_queued_at_the_end_is_opened(nfw):
    nf_entry(nfw.repo, "ABC-0001", "done", title="Again")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "queued", title="Again")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)["lines"]
    assert r["Entries opened"] == ["ABC-0001: Again"] and r["Entries closed"] == []


@needs_yq
def test_nf_an_entry_open_at_the_start_and_dropped_at_the_end_is_closed(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", title="Gone")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "dropped", title="Gone")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)["lines"]
    assert r["Entries closed"] == ["ABC-0001: Gone"] and r["Entries opened"] == []


@needs_yq
def test_nf_the_counts_are_printed_with_the_labels(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done")
    nf_entry(nfw.repo, "ABC-0002", "queued")
    nf_commit(nfw.repo, NF_END)
    texts_ = [b["text"] for b in sec(nfw.wdata(), "newform") if b["kind"] == "text"]
    assert "Register: nf" in texts_ and "Entries closed: 1" in texts_ and "Entries opened: 1" in texts_


@needs_yq
def test_nf_an_entry_in_next_at_the_start_and_now_at_the_end_with_a_finished_part_is_not_ahead(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo, next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("done", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_intent(nfw.repo, now=["ABC-0001"])
    nf_commit(nfw.repo, NF_END)
    got = nf_week(nfw)["lines"]
    assert got["Work ahead of the order"] == [] and got["Parts finished"] == ["ABC-0001.1"]


@needs_yq
def test_nf_an_entry_in_next_at_both_commits_with_one_finished_task_is_ahead_with_its_part_and_no_count(nfw):
    parts = {1: ("active", [nf_task("ABC-0001", 1, 1), nf_task("ABC-0001", 1, 2)])}
    nf_entry(nfw.repo, "ABC-0001", "active", title="Early", parts=parts)
    nf_intent(nfw.repo, next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "active", title="Early", parts={1: ("active", [
        nf_task("ABC-0001", 1, 1, "x"), nf_task("ABC-0001", 1, 2)])})
    nf_commit(nfw.repo, NF_END)
    got = nf_week(nfw)["lines"]["Work ahead of the order"]
    assert got == ["ABC-0001: Early; stands: Next; parts with a task finished: ABC-0001.1"]
    assert not any(ch.isdigit() for ch in got[0].replace("ABC-0001", "").replace(".1", ""))


@needs_yq
def test_nf_a_standing_entry_with_a_finished_task_is_not_ahead(nfw):
    nf_entry(nfw.repo, "ABC-0001", "standing", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo)
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "standing", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_commit(nfw.repo, NF_END)
    assert nf_week(nfw)["lines"]["Work ahead of the order"] == []


@needs_yq
def test_nf_an_entry_that_was_standing_at_the_start_and_is_queued_at_the_end_is_ahead(nfw):
    nf_entry(nfw.repo, "ABC-0001", "standing", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo)
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "queued", title="Woke", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_commit(nfw.repo, NF_END)
    assert nf_week(nfw)["lines"]["Work ahead of the order"] == [
        "ABC-0001: Woke; stands: not listed; parts with a task finished: ABC-0001.1"]


@needs_yq
def test_nf_the_start_commit_covers_an_entry_that_closed_under_now(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo, now=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done", parts={1: ("done", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_intent(nfw.repo)
    nf_commit(nfw.repo, NF_END)
    assert nf_week(nfw)["lines"]["Work ahead of the order"] == []


@needs_yq
def test_nf_a_closed_entry_not_under_now_that_finished_work_stands_closed(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", title="Quick", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo, later=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done", title="Quick", parts={1: ("done", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_intent(nfw.repo)
    nf_commit(nfw.repo, NF_END)
    assert nf_week(nfw)["lines"]["Work ahead of the order"] == [
        "ABC-0001: Quick; stands: closed; parts finished: ABC-0001.1; parts with a task finished: ABC-0001.1"]


@needs_yq
def test_nf_an_id_in_two_groups_is_under_now_if_one_is_now_and_an_id_with_no_folder_is_skipped(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo, now=["ABC-0001", "ABC-0099"], next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Work ahead of the order"] == []
    assert r["now"] == ["ABC-0001: Title of ABC-0001 (active)"]


@needs_yq
def test_nf_with_no_order_at_the_end_commit_it_says_so_and_names_no_work_ahead(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_intent(nfw.repo, next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    (nfw.repo / "docs/register/INTENT.md").unlink()
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Work ahead of the order"] == []
    assert any("no order" in n for n in r["notes"])


@needs_yq
def test_nf_with_no_order_at_the_start_the_end_commit_alone_decides(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_intent(nfw.repo, next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_END)
    assert len(nf_week(nfw)["lines"]["Work ahead of the order"]) == 1


@needs_yq
def test_nf_an_idle_entry_with_a_started_part_prints_both(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", title="Sleeper", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_commit(nfw.repo, NF_START)
    got = nf_week(nfw)["lines"]
    assert got["Idle started entries"] == ["ABC-0001: Sleeper"]
    assert got["Idle started parts"] == ["ABC-0001.1"]


@needs_yq
def test_nf_a_blocked_entry_with_an_active_part_and_no_commit_in_14_days_prints_neither(nfw):
    nf_entry(nfw.repo, "ABC-0001", "blocked", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_commit(nfw.repo, NF_START)
    got = nf_week(nfw)["lines"]
    assert got["Idle started entries"] == [] and got["Idle started parts"] == []


@needs_yq
@pytest.mark.parametrize("status, tasks, started", [
    ("queued", [nf_task("ABC-0001", 1, 1)], False),
    ("queued", [nf_task("ABC-0001", 1, 1, "x")], True),
    ("queued", [nf_task("ABC-0001", 1, 1, "-")], False)])
def test_nf_a_queued_entry_is_started_by_a_finished_task(nfw, status, tasks, started):
    nf_entry(nfw.repo, "ABC-0001", "queued", parts={1: (status, tasks)})
    nf_commit(nfw.repo, NF_START)
    got = nf_week(nfw)["lines"]
    assert bool(got["Idle started entries"]) is started and bool(got["Idle started parts"]) is started


@needs_yq
def test_nf_a_queued_entry_is_started_by_a_part_that_is_done(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued", parts={1: ("done", [nf_task("ABC-0001", 1, 1, "-")])})
    nf_commit(nfw.repo, NF_START)
    got = nf_week(nfw)["lines"]
    assert len(got["Idle started entries"]) == 1 and got["Idle started parts"] == []


@needs_yq
@pytest.mark.parametrize("status", ["held", "standing", "done", "dropped"])
def test_nf_an_entry_that_is_held_standing_done_or_dropped_is_not_idle(nfw, status):
    nf_entry(nfw.repo, "ABC-0001", status, parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_commit(nfw.repo, NF_START)
    got = nf_week(nfw)["lines"]
    assert got["Idle started entries"] == [] and got["Idle started parts"] == []


@needs_yq
def test_nf_a_commit_to_an_entry_file_in_the_14_days_ends_its_idleness_and_a_part_file_ends_only_its_own(nfw):
    parts = {1: ("active", [nf_task("ABC-0001", 1, 1)]), 2: ("active", [nf_task("ABC-0001", 2, 1)])}
    nf_entry(nfw.repo, "ABC-0001", "active", parts=parts)
    nf_commit(nfw.repo, NF_START)
    part2 = nfw.repo / "docs/register/ABC-0001/part-2.md"
    part2.write_text(part2.read_text() + "\nnote\n")
    nf_commit(nfw.repo, "2026-12-01T12:00:00+0000")            # inside the 14 days that end at the window's end
    got = nf_week(nfw)["lines"]
    assert got["Idle started entries"] == []
    assert got["Idle started parts"] == ["ABC-0001.1"]


@needs_yq
def test_nf_the_idle_span_ends_at_the_window_end_so_a_later_commit_does_not_count(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_commit(nfw.repo, NF_START)
    note = nfw.repo / "docs/register/ABC-0001/part-1.md"
    note.write_text(note.read_text() + "\nlater\n")
    nf_commit(nfw.repo, "2026-12-09T12:00:00+0000")            # after the window's end
    assert nf_week(nfw)["lines"]["Idle started entries"] != []


@needs_yq
@pytest.mark.parametrize("when, idle", [("2026-11-23T09:00:00+0000", True),
                                        ("2026-11-23T09:00:01+0000", False)])
def test_nf_a_commit_exactly_336_hours_before_the_window_end_leaves_the_entry_idle(nfw, when, idle):
    # The window ends 2026-12-07T09:00Z. The span is `end - 336 h < commit <= end`: its start is excluded.
    nf_entry(nfw.repo, "ABC-0001", "active", title="Edge", parts={1: ("active", [nf_task("ABC-0001", 1, 1)])})
    nf_commit(nfw.repo, NF_START)
    note = nfw.repo / "docs/register/ABC-0001/part-1.md"
    note.write_text(note.read_text() + "\nnote\n")
    nf_commit(nfw.repo, when)
    got = nf_week(nfw)["lines"]
    assert (got["Idle started entries"] == ["ABC-0001: Edge"]) is idle
    assert (got["Idle started parts"] == ["ABC-0001.1"]) is idle


@needs_yq
def test_nf_an_entry_under_the_archive_is_counted_nowhere(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_intent(nfw.repo, later=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    old = nfw.repo / "docs/register/old/closed"
    old.mkdir(parents=True)
    (old / "ABC-0007-slug.md").write_text(
        "---\nid: ABC-0007\ntitle: Archived\nstatus: done\nowner: x\n---\n\n# ABC-0007\n")
    (nfw.repo / "docs/register/old/ABC-0008-slug.md").write_text(
        "---\nid: ABC-0008\ntitle: Archived open\nstatus: active\nowner: x\n---\n\n# ABC-0008\n")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Entries closed"] == [] and r["lines"]["Entries opened"] == []
    assert r["lines"]["Idle started entries"] == [] and r["notes"] == []
    assert r["now"] is None                 # a file under the archive is not a change to the register


@needs_yq
def test_nf_a_register_that_moves_to_the_new_form_in_the_window_opens_no_entry_of_the_move(nfw):
    reg = nfw.repo / "docs/register"
    reg.mkdir(parents=True)
    (reg / "ABC-0001-slug.md").write_text(
        "---\nid: ABC-0001\ntitle: Old\nstatus: active\nowner: x\n---\n\n# ABC-0001\n")
    nf_commit(nfw.repo, NF_START)
    (reg / "ABC-0001-slug.md").unlink()
    nf_entry(nfw.repo, "ABC-0010", "queued", title="From the move")
    nf_entry(nfw.repo, "ABC-0011", "active", title="Also from the move")
    nf_commit(nfw.repo, NF_MID)
    nf_entry(nfw.repo, "ABC-0012", "queued", title="New after the move")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Entries opened"] == ["ABC-0012: New after the move"]
    assert any(n.startswith("Counted from commit ") for n in r["notes"])


@needs_yq
def test_nf_a_register_that_moves_in_the_window_and_changes_nothing_after_prints_no_entries_opened(nfw):
    nf_entry(nfw.repo, "ABC-0010", "queued")
    nf_commit(nfw.repo, NF_MID)
    r = nf_week(nfw)
    assert r["lines"]["Entries opened"] == [] and r["now"] is None


@needs_yq
def test_nf_a_register_that_did_not_change_prints_no_now_group_and_one_that_did_prints_it(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active", title="Steady")
    nf_intent(nfw.repo, now=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    assert nf_week(nfw)["now"] is None
    nf_entry(nfw.repo, "ABC-0001", "active", title="Steady", parts={1: ("active", [nf_task("ABC-0001", 1, 1, "x")])})
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["now"] == ["ABC-0001: Steady (active)"]
    asks = [b["text"] for b in sec(nfw.wdata(), "newform") if b["kind"] == "text"
            and b["text"].startswith("Is Now still right?")]
    assert len(asks) == 1


@needs_yq
def test_nf_a_changed_register_with_an_empty_now_says_so(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_intent(nfw.repo, next_=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "queued", title="Renamed")
    nf_commit(nfw.repo, NF_END)
    asks = [b["text"] for b in sec(nfw.wdata(), "newform") if b["kind"] == "text"
            and b["text"].startswith("Is Now still right?")]
    assert asks == ["Is Now still right? The Now group is empty."]


@needs_yq
def test_nf_a_changed_register_with_no_order_at_the_end_commit_says_there_is_no_now_group(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_intent(nfw.repo, now=["ABC-0001"])
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "queued", title="Renamed")
    (nfw.repo / "docs/register/INTENT.md").unlink()
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["now"] is None
    assert ("The register has no order: INTENT.md is absent at the end commit, so there is no Now "
            "group to ask about.") in r["notes"]


@needs_yq
def test_nf_a_register_that_did_not_change_and_has_no_order_prints_no_now_line(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    assert not any("Now group" in n for n in nf_week(nfw)["notes"])


@needs_yq
def test_nf_a_part_that_is_done_at_the_end_and_not_at_the_start_is_finished_and_a_dropped_part_is_not(nfw):
    parts = {1: ("active", [nf_task("ABC-0001", 1, 1)]), 2: ("queued", [nf_task("ABC-0001", 2, 1)]),
             3: ("done", [nf_task("ABC-0001", 3, 1, "x")])}
    nf_entry(nfw.repo, "ABC-0001", "active", parts=parts)
    nf_commit(nfw.repo, NF_START)
    parts = {1: ("done", [nf_task("ABC-0001", 1, 1, "x")]), 2: ("dropped", [nf_task("ABC-0001", 2, 1, "-")]),
             3: ("done", [nf_task("ABC-0001", 3, 1, "x")]), 4: ("done", [nf_task("ABC-0001", 4, 1, "x")])}
    nf_entry(nfw.repo, "ABC-0001", "active", parts=parts)
    nf_commit(nfw.repo, NF_END)
    assert nf_week(nfw)["lines"]["Parts finished"] == ["ABC-0001.1", "ABC-0001.4"]


@needs_yq
def test_nf_an_entry_folder_that_vanishes_is_named_in_a_note_and_counted_nowhere(nfw):
    nf_entry(nfw.repo, "ABC-0001", "active")
    nf_entry(nfw.repo, "ABC-0002", "queued")
    nf_commit(nfw.repo, NF_START)
    shutil.rmtree(nfw.repo / "docs/register/ABC-0001")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Entries closed"] == [] and r["lines"]["Idle started entries"] == []
    assert any("ABC-0001" in n and "absent" in n for n in r["notes"])


@needs_yq
def test_nf_entry_files_in_the_old_form_beside_the_folders_are_noted_and_not_counted(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    (nfw.repo / "docs/register/ABC-0002-slug.md").write_text(
        "---\nid: ABC-0002\ntitle: Old\nstatus: done\nowner: x\n---\n\n# ABC-0002\n")
    nf_commit(nfw.repo, NF_END)
    r = nf_week(nfw)
    assert r["lines"]["Entries closed"] == [] and r["lines"]["Entries opened"] == []
    assert any("old form" in n for n in r["notes"])


@needs_yq
def test_nf_with_no_commit_at_or_before_the_window_end_a_note_says_so_and_none_of_the_six_prints(nfw):
    late = nfw.project("late", "late-canonical")
    git(late, "init", "-q", "-b", "main")
    nf_entry(late, "LAT-0001", "queued")
    nf_commit(late, "2026-12-20T12:00:00+0000")                # the window ends 2026-12-07
    r = nf_read(nfw.wdata(), "late")
    assert any(n.startswith("No commit") for n in r["notes"])
    assert "Entries closed" not in r["lines"] and r["now"] is None


@needs_yq
def test_nf_the_end_commit_is_the_last_one_dated_at_or_before_the_window_end(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done", title="Done on the end")
    nf_commit(nfw.repo, "2026-12-07T09:00:00+0000")            # at the window's end: counted
    nf_entry(nfw.repo, "ABC-0001", "queued", title="Done on the end")
    nf_commit(nfw.repo, "2026-12-07T09:00:01+0000")            # a second after: not read
    assert nf_week(nfw)["lines"]["Entries closed"] == ["ABC-0001: Done on the end"]


@needs_yq
def test_nf_the_start_commit_is_the_last_one_dated_before_the_window_start(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done")
    nf_commit(nfw.repo, "2026-12-05T08:59:59+0000")            # a second before: it is the start
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, "2026-12-05T09:00:00+0000")            # at the window's start: in the window
    r = nf_week(nfw)["lines"]
    assert r["Entries opened"] == ["ABC-0001: Title of ABC-0001"] and r["Entries closed"] == []


@needs_yq
def test_nf_uncommitted_changes_and_a_date_in_a_file_are_not_read(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0001", "done")                      # not committed
    nf_entry(nfw.repo, "ABC-0002", "queued")                    # not committed
    assert nf_week(nfw)["lines"]["Entries closed"] == []


@needs_yq
def test_nf_the_registers_heading_names_the_repository_and_a_second_register_has_its_own(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    other = nfw.project("other", "other-canonical")
    make_repo(other)
    nf_entry(other, "XYZ-0001", "queued", title="Elsewhere")
    nf_commit(other, NF_MID)
    nf_entry(other, "XYZ-0001", "done", title="Elsewhere")
    nf_commit(other, NF_END)
    d = nfw.wdata()
    assert nf_read(d, "other")["lines"]["Entries closed"] == ["XYZ-0001: Elsewhere"]
    assert nf_read(d, "nf")["lines"]["Entries closed"] == []


@needs_yq
def test_nf_the_section_keeps_a_slot_for_the_reasons_and_the_readout_lints_once_it_is_filled(nfw, tmp_path):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    p = nfw.wrun()
    assert p.returncode == 0, p.stderr
    assert "## 9. Registers in the new form" in p.stdout
    assert sec(json.loads(nfw.wrun("--json").stdout), "newform")[-1]["kind"] == "slot"
    assert lint(tmp_path, fill(p.stdout)) == (0, "", "")
    assert lint(tmp_path, p.stdout)[0] == 1


@needs_yq
def test_nf_a_title_that_looks_like_a_slot_cannot_break_the_rules(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    nf_entry(nfw.repo, "ABC-0002", "done", title="A [judge: x] title")
    nf_commit(nfw.repo, NF_END)
    p = nfw.wrun()
    assert p.returncode == 0, p.stderr
    assert "[judge: x]" not in p.stdout.partition(OPEN)[0]


@needs_yq
def test_nf_a_register_in_todays_form_prints_the_eight_sections_and_no_ninth(wk):
    d = wk.wdata()
    assert [s["id"] for s in d["sections"]] == ["share", "bought", "projects", "drivers", "waits",
                                                "provisional", "friction", "sittings"]
    assert "Registers in the new form" not in wk.wrun().stdout


@needs_yq
def test_nf_a_register_in_todays_form_with_commits_in_the_window_prints_what_it_printed(wk):
    base = wk.wrun().stdout
    a = wk.devel / "alpha"
    commit(a, "after-one", date="2026-12-06T10:00:00+0000")
    git(a, "add", "docs")
    git(a, "commit", "-qm", "register", date="2026-12-06T11:00:00+0000")
    assert wk.wrun().stdout == base


@needs_yq
def test_nf_the_week_reads_each_register_through_the_register_tool_only(nfw):
    nf_entry(nfw.repo, "ABC-0001", "queued")
    nf_commit(nfw.repo, NF_START)
    log = nfw.tmp / "register-calls.txt"
    write_script(nfw.bin, "register", 'echo "$*" >> %s\nexec %s "$@"\n' % (log, BIN / "executable_register"))
    nfw.wdata()
    calls = log.read_text().splitlines()
    assert any(" list --json" in c for c in calls) and any(" intent --json" in c for c in calls)
    assert all(c.split()[0] == "--root" for c in calls)


@needs_yq
def test_nf_friction_and_provisional_decisions_still_print_for_a_register_in_the_new_form(nfw):
    nf_entry(nfw.repo, "ABC-0001", "standing", title="Friction")
    d = nfw.repo / "docs/register/ABC-0001"
    (d / "friction.md").write_text(
        "1. [ ] 2026-12-01, 2026-12-05: the spelling check refused it.\n"
        "2. [x] 2026-12-02: the port was busy. Change nothing: it is the sandbox.\n"
        "3. [ ] 2026-12-04: The Build was slow!\n")
    (d / "history").mkdir()
    (d / "history/2026-12-06.md").write_text(
        "# ABC-0001: 2026-12-06\n\n- 10:05 chose the cache size, provisional: five minutes.\n"
        "- 11:00 something else.\n- 11:30 a Provisional line too.\n")
    (d / "history/2026-11-02.md").write_text("# ABC-0001: 2026-11-02\n\n- 10:00 provisional but old.\n")
    (nfw.repo / "docs/decisions").mkdir()
    (nfw.repo / "docs/decisions/small-1.md").write_text(
        "**ABC-DR-0031: The backup runs at 02:00.** 2026-12-06, provisional, nf-canonical. Subjects: backups.\n")
    entry(nfw.repo / "docs/register", "ABC-0050", "active", "Old form beside", history=["2026-12-06"],
          next_="nf-canonical builds it.")
    old = nfw.repo / "docs/register/ABC-0050.md"
    old.write_text(old.read_text().replace("### 2026-12-06 (10:00) — h\n\ny\n",
                                           "### 2026-12-06 (10:00) — h\n\nprovisional, from the old form.\n"))
    entry(nfw.repo / "docs/register", "ABC-0051", "standing", "Friction", next_="nf-canonical keeps it.",
          extra="cadence: weekly\nverified: 2026-12-01\n", tasks="- [ ] 2026-12-06: the lock stalled once.\n")
    beta = nfw.project("beta", "beta-canonical")
    make_repo(beta)
    nf_entry(beta, "XYZ-0001", "standing", title="Friction")
    (beta / "docs/register/XYZ-0001/friction.md").write_text("1. [ ] 2026-12-05: the build was slow\n")
    nf_commit(nfw.repo, NF_START)
    got = nfw.wdata()
    assert rows_after(got, "friction", "Happened twice and still open:") == [
        ["nf", "2026-12-01, 2026-12-05: the spelling check refused it."]]
    assert rows_after(got, "friction", "Closed with no change:") == [
        ["nf", "2026-12-02: the port was busy. Change nothing: it is the sandbox."]]
    assert rows_after(got, "friction", "The same in several seats:") == [
        ["nf", "2026-12-04: The Build was slow!"], ["beta", "2026-12-05: the build was slow"]]
    rows = [b for b in sec(got, "provisional") if b["kind"] == "table"][0]["rows"]
    assert rows == [
        ["ABC-0001: Friction", "nf", "2026-12-06", "10:05 chose the cache size, provisional: five minutes.", "-"],
        ["ABC-0001: Friction", "nf", "2026-12-06", "11:30 a Provisional line too.", "-"],
        ["ABC-0050: Old form beside", "nf", "2026-12-06", "provisional, from the old form.", "-"],
        ["backups", "nf", "2026-12-06", "ABC-DR-0031: The backup runs at 02:00", "nf-canonical"]]


@needs_yq
def test_nf_a_register_that_the_register_tool_cannot_read_is_unreadable_in_friction_and_provisional(nfw):
    nf_entry(nfw.repo, "ABC-0001", "standing", title="Friction")
    nf_commit(nfw.repo, NF_START)
    # `register list --json` fails on the working tree and works on the copies of past commits.
    write_script(nfw.bin, "register",
                 'case "$2" in %s/*) echo "register is broken" >&2; exit 2;; esac\nexec %s "$@"\n'
                 % (nfw.devel, BIN / "executable_register"))
    d = nfw.wdata()
    want = "unreadable: %s: register list --json exited 2: register is broken" % (nfw.repo / "docs/register")
    for sid in ("friction", "provisional"):
        assert {"kind": "text", "text": want} in sec(d, sid), sid


# --- usage errors -------------------------------------------------------------------------------

def test_lint_of_a_missing_file_exits_2(tmp_path):
    p = run("lint", str(tmp_path / "none.md"))
    assert p.returncode == 2 and "cannot read" in p.stderr


def test_lint_without_a_file_exits_2():
    assert run("lint").returncode == 2


if __name__ == "__main__":
    # apply-suites.py's share of the CPUs when it runs this suite beside others; alone, up to 8.
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    # tmp_path is used, so basetemp is one directory of this run's own, removed afterwards, not the
    # shared pytest-of-<user> directory under $TMPDIR.
    base = tempfile.mkdtemp(prefix="fleet-readout-basetemp-")
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)


def test_fleet_first_in_flight_joins_a_wrapped_item():
    tool = load_tool()
    text = ("# park\n\n## In flight at park\n\n1. **The inbox tool, after the next apply (base `abc`; not\n"
            "   applied yet):** read the report first.\n2. **Second.**\n")
    assert tool.parse_handoff(text)[1] == "The inbox tool, after the next apply (base `abc`; not applied yet):"



# -- the five fixes -------------------------------------------------------------------------------

@needs_yq
def test_fleet_sessions_run_with_the_readout_clock_and_drop_later_starts(ff):
    ff.data()
    assert (ff.fake / "usage-args.txt").read_text().split() == ["--sessions", "--days", "1", "--json"]
    now = int(datetime.datetime(2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc).timestamp())
    assert (ff.fake / "usage-now.txt").read_text().strip() == str(now)
    d = ff.data(now="2026-11-30T12:30:00Z")       # a past --now: the day ends there, not at the real clock
    past = int(datetime.datetime(2026, 11, 30, 12, 30, tzinfo=datetime.timezone.utc).timestamp())
    assert (ff.fake / "usage-now.txt").read_text().strip() == str(past)
    rows = table(d, "seats", 1)["rows"]
    assert [r[2] for r in rows] == ["2026-11-30T11:00Z", "2026-11-30T12:00Z"]    # the 20:00 start is after --now


@needs_yq
def test_fleet_register_status_outside_the_columns_counts_under_other(ff):
    reg_dir = ff.devel / "beta" / "docs" / "register"
    (reg_dir / "XYZ-0099.md").write_text(
        "---\nid: XYZ-0099\ntitle: odd\nstatus: weird\nowner: bob\n---\n\n# XYZ-0099\n\n## Next action\n\nx\n")
    t = table(ff.data(), "registers")
    cols = t["columns"]
    assert cols[-3:] == ["other", "total", "over roll-off"]
    row = [r for r in t["rows"] if r[1] == "beta"][0]
    assert row[cols.index("other")] == "1"
    assert sum(int(x) for x in row[2:cols.index("total")]) == int(row[cols.index("total")]) == 2


@needs_yq
def test_fleet_apply_heads_compare_by_prefix(ff):
    d = json.loads(json.dumps(APPLY_HERE))
    d["instances"]["base"]["deployed_head"] = "9f89f1c"
    ff.put_json("apply.json", d)
    ff.put("head-base", "9f89f1c4a\n")
    assert table(ff.data(), "apply")["rows"][0][5] == "current"
    d["instances"]["base"]["deployed_head"] = "9f89f1c-dirty"
    ff.put_json("apply.json", d)
    assert table(ff.data(), "apply")["rows"][0][5] == "apply pending"
    ff.put("head-base", "9f89f1c4a\n")
    d["instances"]["base"]["deployed_head"] = "9f89f1c4a-dirty"      # a prefix match must not hide it
    ff.put_json("apply.json", d)
    assert table(ff.data(), "apply")["rows"][0][5] == "apply pending"
    d["instances"]["base"]["deployed_head"] = "9f89f1d"
    ff.put_json("apply.json", d)
    assert table(ff.data(), "apply")["rows"][0][5] == "apply pending"


# -- week review fixes ----------------------------------------------------------------------------

@needs_yq
def test_week_without_fleet_decl_on_path_still_prints(wk):
    d = wk.wdata(drop=["fleet-decl"])
    waits = sec(d, "waits")
    assert any(t.startswith("unreadable: manifest") for t in unreadable(waits))
    assert waits[-1]["kind"] == "slot"
    assert sec(d, "share") and [b for b in sec(d, "bought") if b["kind"] == "table"]
    assert unreadable(sec(d, "bought"))[0].startswith("unreadable: manifest")


@needs_yq
def test_week_an_open_entry_with_a_null_status_keeps_section_5(wk):
    real = BIN / "executable_register"
    row = {"id": "ABC-0020", "status": None, "title": "No status", "next": "Jeremy decides.",
           "last_history": "2026-12-06", "owner": None}
    (wk.bin / "register").unlink()
    write_script(wk.bin, "register",
                 'case "$2" in *alpha*) echo \'%s\';; *) exec %s "$@";; esac\n' % (json.dumps([row]), real))
    d = wk.wdata()
    waits = sec(d, "waits")
    assert not [t for t in unreadable(waits) if t.startswith("unreadable: registers")]
    rows = [r for b in waits if b["kind"] == "table" for r in b["rows"]]
    assert [r[2] for r in rows if r[0].startswith("ABC-0020")] == ["-"]


@needs_yq
def test_week_a_held_entry_does_not_wait_on_the_human(wk):
    entry(wk.devel / "alpha/docs/register", "ABC-0030", "held", "Held", history=["2026-12-06"],
          next_="Jeremy decides.")
    d = wk.wdata()
    ids = [r[0].split(":")[0] for b in sec(d, "waits") if b["kind"] == "table" for r in b["rows"]]
    assert ids == ["ABC-0002", "ABC-0010"]
    assert bought(d)[1]["~/devel/alpha"]["for Jeremy"] == "2"


def _other_apply(wk, name, base_head, host="other"):
    d = {"instances": {"base": {"deployed_head": base_head, "deployed_at": "t", "source": "/x"},
                       "overlay": {"deployed_head": "bbb2222", "deployed_at": "t", "source": "/y"}}}
    if host:
        d["host"] = host
    p = wk.tmp / name
    p.write_text(json.dumps(d))
    return p


@needs_yq
def test_week_apply_files_add_a_line_per_machine_behind(wk):
    f = _other_apply(wk, "o.json", "a" * 40)
    d = wk.wdata("--apply", str(f))
    texts = [b["text"] for b in sec(d, "waits") if b["kind"] == "text"]
    assert texts[0] == ("The next full apply: base %s (deployed %s on here).\n"
                        "The next full apply: base %s (deployed %s on other)."
                        % (wk.shas[2][:9], wk.shas[1], wk.shas[2][:9], "a" * 40))


@needs_yq
def test_week_apply_files_all_agreeing_name_the_machines_read(wk):
    wk.put("head-alpha", wk.shas[1][:9] + "\n")
    wk.put_json("apply.json", {"host": "here", "instances": {
        "base": {"deployed_head": wk.shas[1], "deployed_at": "t", "source": str(wk.devel / "alpha")},
        "overlay": {"deployed_head": "bbb2222", "deployed_at": "t", "source": "/src/overlay"}}})
    f = _other_apply(wk, "nohost.json", wk.shas[1], host=None)
    d = wk.wdata("--apply", str(f))
    assert sec(d, "waits")[0] == {"kind": "text", "text":
            "Apply: every instance deployed at its source head on here, nohost.json."}


@needs_yq
def test_week_an_unreadable_apply_file_adds_a_block_and_the_rest_prints(wk):
    junk = wk.tmp / "junk.json"
    junk.write_text("not json")
    d = wk.wdata("--apply", str(junk))
    bad = [t for t in unreadable(sec(d, "waits")) if t.startswith("unreadable: apply ")]
    assert len(bad) == 1 and bad[0].startswith("unreadable: apply junk.json: ")
    assert sec(d, "waits")[0]["text"].startswith("The next full apply: base")
    assert [b for b in sec(d, "waits") if b["kind"] == "table"]


# --- trend --------------------------------------------------------------------------------------
# `trend` is the series readout: one `claude-usage-report --json` read over a range, its day rows
# summed into day, week or month buckets, priced by token type, and drawn as a table, sparklines
# and a three-panel SVG. Its data (schema fleet-readout.trend/1) is the raw series, so --from-json
# can re-render it with any --by; --json prints it as trend/2, each day priced by the base. The fixture runs 2026-11-24 (a Tuesday) to 2026-12-11 (a Friday),
# with no requests on 11-27, 12-09 and 12-10.

import calendar
import copy
import time
import xml.etree.ElementTree as ET

TREND = FIX / "trend.json"
SVGNS = "{http://www.w3.org/2000/svg}"


def trend_series():
    return json.loads(TREND.read_text(encoding="utf-8"))


OPUS, SONNET, HAIKU = "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"


def day_rec(msgs=1, out=0, read=0, w1=0, w5=0, inp=0, sub_msgs=0, sub_read=0, model=OPUS):
    """One day, every token on one model (`by_model` is that model's rows, the same as the totals)."""
    z = {"messages": 0, "input": 0, "output": 0, "cache_creation_5m": 0, "cache_creation_1h": 0,
         "cache_read": 0}
    main = {"messages": msgs, "input": inp, "output": out, "cache_creation_5m": 0,
            "cache_creation_1h": w1, "cache_read": read}
    sub = dict(z, messages=sub_msgs, cache_read=sub_read, cache_creation_5m=w5)
    return {"main": main, "subagent": sub,
            "by_model": {model: {"main": dict(main), "subagent": dict(sub)}}}


def mixed_day(**parts):
    """A day split across models: parts maps a model to (main counts, subagent counts) given as dicts
    of the counts that are not zero; the day's totals are their sums."""
    keys = ("messages", "input", "output", "cache_creation_5m", "cache_creation_1h", "cache_read")
    by_model = {m: {"main": {**dict.fromkeys(keys, 0), **main}, "subagent": {**dict.fromkeys(keys, 0), **sub}}
                for m, (main, sub) in parts.items()}
    return {**{side: {k: sum(r[side][k] for r in by_model.values()) for k in keys}
               for side in ("main", "subagent")}, "by_model": by_model}


def mini(days, start, end, wd=0):
    s = trend_series()
    s["days"] = days
    s["window"] = {"start": start, "end": end}
    s["week_starts_on"] = wd
    return s


def write_series(tmp_path, series, name="series.json"):
    f = tmp_path / name
    f.write_text(json.dumps(series), encoding="utf-8")
    return f


def trend_run(tmp_path, series, *args):
    return run("trend", "--from-json", str(write_series(tmp_path, series)), *args)


def tb(series, by):
    return load_tool().trend_buckets(series, by)


def by_label(buckets):
    return {b["label"]: b for b in buckets}


MINUTE_FIELDS = ["t", "model", "side", "messages", "input", "output", "cache_read", "cache_creation",
                 "cache_creation_5m", "cache_creation_1h"]
COST_FIELDS = ["cost_input", "cost_output", "cost_cache_read", "cost_cache_write", "cost_total",
               "unpriced_tokens"]


def minute_rows(days, split=True):
    """The report's per-minute rows for report-shaped days (each model and side with messages): the
    day's counts at 12:00 UTC, and with `split` the odd messages' output moved to a second row a
    minute later, so a day's rows are more than one and still sum to it."""
    rows = []
    for day, rec in sorted(days.items()):
        noon = calendar.timegm(time.strptime(day, "%Y-%m-%d")) + 12 * 3600
        for model, mrec in sorted(rec["by_model"].items()):
            for side in ("main", "subagent"):
                c = mrec[side]
                if not c["messages"]:
                    continue
                first = [noon, model, side] + [c[k] for k in MINUTE_FIELDS[3:]]
                if split and c["messages"] > 1:
                    second = [noon + 60, model, side, 1, 0, 1, 0, 0, 0, 0]
                    first[3] -= 1
                    first[5] -= 1
                    rows += [first, second]
                else:
                    rows.append(first)
    return sorted(rows, key=lambda r: (r[0], r[1], r[2]))


def trend3_series():
    """A valid trend/3 document: the fixture's priced series plus its minute rows (costs zero here:
    --from-json re-prices every row)."""
    s = trend2_series()
    z = lambda m: dict(m, cache_creation=m["cache_creation_5m"] + m["cache_creation_1h"])
    days = {d: {"by_model": {m: {side: z(r[side]) for side in ("main", "subagent")}
                             for m, r in v["by_model"].items()}} for d, v in s["days"].items()}
    rows = minute_rows(days)
    for r in rows:
        r.extend([0, 0, 0, 0, 0, 0])
    for d in s["days"].values():
        for r in d["by_model"].values():
            for side in ("main", "subagent"):
                r[side] = z(r[side])
        for side in ("main", "subagent"):
            d[side] = z(d[side])
    s["schema"] = "fleet-readout.trend/3"
    s["minute_fields"] = MINUTE_FIELDS + COST_FIELDS
    s["minutes"] = rows
    return s


# -- bucketing --

def test_trend_a_week_starts_on_the_reset_weekday_and_a_day_lands_in_its_week():
    # Monday 11-23 starts a week: Sunday 11-29 is its last day, Monday 11-30 opens the next.
    s = mini({"2026-11-29": day_rec(msgs=3), "2026-11-30": day_rec(msgs=5)}, "2026-11-23", "2026-12-06")
    got = {b["start"]: b["requests"] for b in tb(s, "week")}
    assert got == {"2026-11-23": 3, "2026-11-30": 5}


def test_trend_a_week_starts_on_a_non_monday_reset_weekday():
    # Wednesday (2) weeks: 12-01 is a Tuesday, so it belongs to the week of Wednesday 11-25.
    s = mini({"2026-12-01": day_rec(msgs=3), "2026-12-02": day_rec(msgs=5)}, "2026-11-25", "2026-12-08", wd=2)
    got = {b["start"]: b["requests"] for b in tb(s, "week")}
    assert got == {"2026-11-25": 3, "2026-12-02": 5}


def test_trend_a_month_boundary_splits_the_days():
    s = mini({"2026-11-30": day_rec(msgs=3), "2026-12-01": day_rec(msgs=5)}, "2026-11-01", "2026-12-31")
    got = {b["start"]: b["requests"] for b in tb(s, "month")}
    assert got == {"2026-11-01": 3, "2026-12-01": 5}


def test_trend_the_range_edges_are_marked_partial_and_a_whole_bucket_is_not():
    s = mini({"2026-11-24": day_rec(), "2026-12-01": day_rec()}, "2026-11-24", "2026-12-11")
    w = tb(s, "week")
    assert [(b["start"], b["partial"]) for b in w] == [
        ("2026-11-23", True), ("2026-11-30", False), ("2026-12-07", True)]
    # a range that starts on a week's first day and ends on its last has no partial bucket
    s = mini({"2026-11-23": day_rec()}, "2026-11-23", "2026-11-29")
    assert [b["partial"] for b in tb(s, "week")] == [False]
    m = tb(mini({}, "2026-11-01", "2026-12-31"), "month")
    assert [b["partial"] for b in m] == [False, False]
    m = tb(mini({}, "2026-11-02", "2026-12-30"), "month")
    assert [b["partial"] for b in m] == [True, True]


def test_trend_an_empty_bucket_is_kept_and_a_day_with_no_requests_is_empty():
    s = mini({"2026-11-24": day_rec(msgs=2), "2026-12-08": day_rec(msgs=0, out=9)},
             "2026-11-23", "2026-12-13")
    w = tb(s, "week")
    assert [b["start"] for b in w] == ["2026-11-23", "2026-11-30", "2026-12-07"]
    assert [b["empty"] for b in w] == [False, True, True]
    d = tb(mini({}, "2026-12-01", "2026-12-03"), "day")
    assert [(b["start"], b["empty"]) for b in d] == [
        ("2026-12-01", True), ("2026-12-02", True), ("2026-12-03", True)]


# -- cost --

def test_trend_prices_main_tokens_by_model_and_cache_write_duration():
    d = day_rec(msgs=10, inp=1_000_000, out=1_000_000, read=1_000_000, w1=1_000_000)
    c = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]["cost"]
    assert c == pytest.approx({"input": 4.0, "output": 20.0, "read": 0.20, "write": 8.0})
    d = day_rec(msgs=10, inp=1_000_000, out=1_000_000, read=1_000_000)
    d["main"]["cache_creation_5m"] = d["by_model"][OPUS]["main"]["cache_creation_5m"] = 1_000_000
    c = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]["cost"]
    assert c["write"] == pytest.approx(5.0)


def test_trend_prices_subagent_tokens_by_their_own_model():
    d = mixed_day(**{OPUS: ({}, {"messages": 1, "cache_read": 250_000}),
                     SONNET: ({}, {"messages": 3, "cache_read": 750_000})})
    c = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]["cost"]
    assert c["read"] == pytest.approx(0.25 * 0.20 + 0.75 * 0.10)


@pytest.mark.parametrize("model, inp, out, read, w5, w1", [
    ("claude-opus-5-6", 4.0, 20.0, 0.20, 5.0, 8.0),
    ("claude-sonnet-5-6", 2.0, 10.0, 0.10, 2.5, 4.0),
])
def test_trend_prices_each_5_6_model_at_its_own_row(model, inp, out, read, w5, w1):
    """1M tokens of each type, so a bucket's cost is the row itself."""
    d = day_rec(msgs=10, inp=1_000_000, out=1_000_000, read=1_000_000, w1=1_000_000, model=model)
    b = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]
    assert b["unpriced"] == 0
    assert b["cost"] == pytest.approx({"input": inp, "output": out, "read": read, "write": w1})
    d = day_rec(msgs=10, sub_msgs=1, w5=1_000_000, model=model)
    b = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]
    assert b["cost"]["write"] == pytest.approx(w5)


def week_days(mix_elsewhere):
    """The week of 2026-12-05 (a Saturday, week_starts_on 5), and the days before it: the same week
    in both, a different model mix in the earlier days when `mix_elsewhere`."""
    week = {"2026-12-05": day_rec(msgs=10, out=1_000_000, read=10_000_000, model=OPUS),
            "2026-12-06": day_rec(msgs=10, out=1_000_000, read=10_000_000, model=SONNET)}
    if not mix_elsewhere:
        return week
    return {"2026-11-28": day_rec(msgs=500, out=50_000_000, read=500_000_000, model=SONNET),
            "2026-11-29": day_rec(msgs=500, out=50_000_000, read=500_000_000, model=SONNET), **week}


def test_trend_a_buckets_cost_does_not_depend_on_the_range_it_is_viewed_in():
    alone = tb(mini(week_days(False), "2026-12-05", "2026-12-11", wd=5), "week")
    inside = tb(mini(week_days(True), "2026-11-28", "2026-12-11", wd=5), "week")
    assert [b["start"] for b in inside] == ["2026-11-28", "2026-12-05"]
    assert inside[1]["total"] == pytest.approx(alone[0]["total"])
    assert alone[0]["cost"] == pytest.approx(inside[1]["cost"])
    # Opus day: 1M out at $20 + 10M read at $0.20; Sonnet day: 1M out at $10 + 10M read at $0.10
    assert alone[0]["total"] == pytest.approx(20 + 2.0 + 10 + 1.0)


def test_trend_a_day_whose_mix_differs_is_priced_by_its_own_mix():
    steady = day_rec(msgs=10, out=1_000_000, model=OPUS)
    odd = mixed_day(**{OPUS: ({"messages": 1, "output": 250_000}, {}),
                       SONNET: ({"messages": 9, "output": 750_000}, {"messages": 2, "output": 1_000_000})})
    by_day = tb(mini({"2026-12-01": steady, "2026-12-02": odd}, "2026-12-01", "2026-12-02"), "day")
    assert by_day[0]["cost"]["output"] == pytest.approx(20.0)
    assert by_day[1]["cost"]["output"] == pytest.approx(0.25 * 20 + 0.75 * 10 + 1.0 * 10)
    both = tb(mini({"2026-12-01": steady, "2026-12-02": odd}, "2026-12-01", "2026-12-02"), "month")[0]
    assert both["cost"]["output"] == pytest.approx(20.0 + 5.0 + 7.5 + 10.0)


def test_trend_the_four_cost_segments_sum_to_the_total():
    for b in tb(trend_series(), "day") + tb(trend_series(), "week") + tb(trend_series(), "month"):
        assert b["total"] == pytest.approx(sum(b["cost"][k] for k in ("input", "output", "read", "write")))
    month = tb(trend_series(), "month")
    day = tb(trend_series(), "day")
    assert sum(b["total"] for b in month) == pytest.approx(sum(b["total"] for b in day))
    assert sum(b["total"] for b in day) > 0


def test_trend_a_model_with_no_price_is_unpriced_not_zero_and_not_another_models_price():
    d = mixed_day(**{OPUS: ({"messages": 5, "output": 500_000}, {}),
                     "claude-future-9": ({"messages": 5, "output": 500_000}, {})})
    b = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]
    assert b["cost"]["output"] == pytest.approx(10.0)         # half the output, at Opus's $20
    assert b["unpriced"] == 500_000                            # the other half is reported, not priced
    d = day_rec(msgs=10, out=1_000_000, model="claude-future-9")
    b = tb(mini({"2026-12-01": d}, "2026-12-01", "2026-12-01"), "day")[0]
    assert b["total"] == 0 and b["unpriced"] == 1_000_000


def test_trend_the_table_says_unpriced_for_a_bucket_with_unpriced_tokens(tmp_path):
    s = mini({"2026-12-01": day_rec(msgs=10, out=1_000_000, model="claude-future-9")},
             "2026-12-01", "2026-12-01")
    p = trend_run(tmp_path, s, "--by", "day")
    assert p.returncode == 0, p.stderr
    row = [ln for ln in p.stdout.splitlines() if ln.startswith("| 2026-12-01")][0]
    assert row.rstrip().endswith("| unpriced |")
    assert "claude-future-9" in p.stdout


def test_trend_without_the_duration_split_falls_back_to_the_stated_assumption(tmp_path):
    def bare(msgs):
        return {"messages": msgs, "input": 0, "output": 0, "cache_read": 0, "cache_creation": 1_000_000}
    d = {"main": bare(10), "subagent": bare(2),
         "by_model": {OPUS: {"main": bare(10), "subagent": bare(2)}}}
    s = mini({"2026-12-01": d}, "2026-12-01", "2026-12-01")
    c = tb(s, "day")[0]["cost"]
    assert c["write"] == pytest.approx(8.0 + 5.0)              # main at 1-hour, subagent at 5-minute
    p = trend_run(tmp_path, s)
    assert "1-hour" in p.stdout and "assumption" in p.stdout


def test_trend_esc_escapes_ampersand_angle_brackets_and_apostrophe():
    esc = load_tool()._esc
    assert esc("a&b<c>d'e") == "a&amp;b&lt;c&gt;d&apos;e"
    assert esc("&lt;") == "&amp;lt;"        # the ampersand goes first, so an entity is not left half-escaped


# -- the markdown --

def test_trend_golden_markdown_by_week_day_and_month(tmp_path):
    for by in ("week", "day", "month"):
        p = run("trend", "--from-json", str(TREND), "--by", by, "--svg", str(tmp_path / ("trend-%s.svg" % by)))
        assert p.returncode == 0, p.stderr
        assert p.stdout == (FIX / ("trend-%s.md" % by)).read_text(encoding="utf-8"), by


def test_trend_golden_svg_by_week_day_and_month(tmp_path):
    for by in ("week", "day", "month"):
        out = tmp_path / ("trend-%s.svg" % by)
        p = run("trend", "--from-json", str(TREND), "--by", by, "--svg", str(out))
        assert p.returncode == 0, p.stderr
        assert out.read_text(encoding="utf-8") == (FIX / ("trend-%s.svg" % by)).read_text(encoding="utf-8"), by


def test_trend_is_deterministic():
    a = run("trend", "--from-json", str(TREND))
    assert a.stdout == run("trend", "--from-json", str(TREND)).stdout


def test_trend_the_default_view_is_by_week():
    assert run("trend", "--from-json", str(TREND)).stdout == run(
        "trend", "--from-json", str(TREND), "--by", "week").stdout


def test_trend_table_keeps_empty_and_marks_partial_buckets():
    out = run("trend", "--from-json", str(TREND), "--by", "day").stdout
    row = [ln for ln in out.splitlines() if ln.startswith("| 2026-12-09")][0]
    assert "none" in row
    week = run("trend", "--from-json", str(TREND), "--by", "week").stdout
    rows = [ln for ln in week.splitlines() if ln.startswith("| 2026-")]
    assert "partial" in rows[0] and "partial" not in rows[1] and "partial" in rows[2]


def test_trend_table_has_a_column_for_each_cost_type_and_the_total():
    out = run("trend", "--from-json", str(TREND)).stdout
    head = [ln for ln in out.splitlines() if ln.startswith("| Period")][0]
    for col in ("Requests", "Cache read", "Cache write", "Output", "Input", "Cost: fresh input",
                "Cost: output", "Cost: cache read", "Cost: cache write", "Est. list cost"):
        assert col in head


def test_trend_footnotes_name_the_estimate_retention_machine_and_assumption():
    out = run("trend", "--from-json", str(TREND)).stdout
    for want in ("estimate at API list price", "not a charge", "90 days", "this machine",
                 "5-minute", "1-hour", "platform.claude.com/docs/en/about-claude/pricing"):
        assert want in out, want


def test_trend_the_image_link_uses_the_svg_file_name_and_only_with_the_flag(tmp_path):
    out = trend_run(tmp_path, trend_series(), "--svg", str(tmp_path / "sub-dir-x.svg")).stdout
    assert "](sub-dir-x.svg)" in out
    assert "](" not in run("trend", "--from-json", str(TREND)).stdout.split("| Period")[0]


def test_trend_writes_the_svg_only_when_asked(tmp_path):
    p = subprocess.run([sys.executable, str(TOOL), "trend", "--from-json", str(TREND)],
                       capture_output=True, text=True, cwd=tmp_path)
    assert p.returncode == 0 and list(tmp_path.iterdir()) == []
    p = subprocess.run([sys.executable, str(TOOL), "trend", "--from-json", str(TREND), "--svg", "c.svg"],
                       capture_output=True, text=True, cwd=tmp_path)
    assert [f.name for f in tmp_path.iterdir()] == ["c.svg"]


def test_trend_json_prints_the_series_and_from_json_round_trips_it(tmp_path):
    p = run("trend", "--from-json", str(TREND), "--json")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout)
    want = trend_series()
    assert got["schema"] == "fleet-readout.trend/2"
    assert {k: v for k, v in got.items() if k not in ("schema", "days")} == \
           {k: v for k, v in want.items() if k not in ("schema", "days")}
    assert {d: {k: v for k, v in r.items() if k != "cost"} for d, r in got["days"].items()} == want["days"]
    assert p.stdout == json.dumps(got, sort_keys=True, indent=1) + "\n"
    again = run("trend", "--from-json", str(write_series(tmp_path, got)), "--json")
    assert again.returncode == 0 and again.stdout == p.stdout, again.stderr


def test_trend_json_prices_each_day_as_its_day_bucket(tmp_path):
    # the app that reads --json never prices a token: each day's cost is the base's, the same figure
    # the day view's table sums
    got = json.loads(run("trend", "--from-json", str(TREND), "--json").stdout)["days"]
    buckets = {b["start"]: b for b in tb(trend_series(), "day")}
    assert got, "the fixture has days"
    for day, rec in got.items():
        b = buckets[day]
        c = rec["cost"]
        assert set(c) == {"input", "output", "cache_read", "cache_write", "total", "unpriced_tokens"}
        for mine, theirs in (("input", "input"), ("output", "output"), ("cache_read", "read"),
                             ("cache_write", "write")):
            assert c[mine] == round(b["cost"][theirs], 6), (day, mine)
        assert c["total"] == round(b["total"], 6) and c["unpriced_tokens"] == b["unpriced"]


def test_trend_json_counts_an_unpriced_models_tokens_and_never_prices_them(tmp_path):
    s = mini({"2026-12-01": day_rec(msgs=2, out=1000, read=5000, model="claude-other-9")},
             "2026-12-01", "2026-12-01")
    c = json.loads(trend_run(tmp_path, s, "--json").stdout)["days"]["2026-12-01"]["cost"]
    assert c["total"] == 0 and c["unpriced_tokens"] == 6000


def test_trend_from_json_reprices_and_ignores_a_files_cost(tmp_path):
    first = json.loads(run("trend", "--from-json", str(TREND), "--json").stdout)
    edited = copy.deepcopy(first)
    day = sorted(edited["days"])[0]
    edited["days"][day]["cost"]["total"] = 12345.0
    p = trend_run(tmp_path, edited, "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == first


@pytest.mark.parametrize("mutate,why", [
    (lambda s: s.update(schema="fleet-readout.trend/4"), "schema"),
    (lambda s: s.pop("days"), "days"),
    (lambda s: s.update(week_starts_on=9), "week_starts_on"),
    (lambda s: s["days"].update({"12/01": {}}), "day"),
    (lambda s: s["days"]["2026-12-01"].pop("by_model"), "by_model"),
    (lambda s: s["days"]["2026-12-01"]["by_model"].update({"claude-opus-5-5": {"main": {}}}), "subagent"),
    (lambda s: s["days"]["2026-12-01"]["by_model"]["claude-opus-5-5"]["main"].update(output=-1), "output"),
    (lambda s: s["days"]["2026-12-01"]["by_model"]["claude-opus-5-5"]["main"].update(output=1), "sums to"),
    (lambda s: s.update(models={}), "models"),
])
def test_trend_bad_data_exits_2_naming_the_fault(tmp_path, mutate, why):
    s = copy.deepcopy(trend_series())
    mutate(s)
    p = trend_run(tmp_path, s)
    assert p.returncode == 2 and why in p.stderr, p.stderr


def trend2_series():
    return json.loads(run("trend", "--from-json", str(TREND), "--json").stdout)


@pytest.mark.parametrize("mutate,why", [
    (lambda s: s["days"]["2026-12-01"].pop("cost"), "cost"),
    (lambda s: s["days"]["2026-12-01"]["cost"].update(output=-1), "cost.output"),
    (lambda s: s["days"]["2026-12-01"]["cost"].update(total="1"), "cost.total"),
    (lambda s: s["days"]["2026-12-01"]["cost"].pop("cache_read"), "cache_read"),
    (lambda s: s["days"]["2026-12-01"]["cost"].update(unpriced_tokens=1.5), "unpriced_tokens"),
])
def test_trend2_bad_cost_exits_2_naming_the_fault(tmp_path, mutate, why):
    s = trend2_series()
    mutate(s)
    p = trend_run(tmp_path, s)
    assert p.returncode == 2 and why in p.stderr, p.stderr


def test_trend1_data_has_no_cost_and_a_cost_in_it_is_refused(tmp_path):
    s = copy.deepcopy(trend_series())
    assert s["schema"] == "fleet-readout.trend/1"
    assert trend_run(tmp_path, s).returncode == 0
    s["days"]["2026-12-01"]["cost"] = trend2_series()["days"]["2026-12-01"]["cost"]
    p = trend_run(tmp_path, s)
    assert p.returncode == 2 and "cost" in p.stderr, p.stderr


def test_trend_bad_by_and_unreadable_file_exit_2(tmp_path):
    assert run("trend", "--from-json", str(TREND), "--by", "year").returncode == 2
    p = run("trend", "--from-json", str(tmp_path / "nope.json"))
    assert p.returncode == 2 and "nope.json" in p.stderr


def test_trend_help_documents_the_verb():
    out = run("--help").stdout
    for want in ("fleet-readout trend", "--by day|week|month", "--svg FILE", "TREND COLLECTION"):
        assert want in out, want


# -- the SVG --

def svg_of(series, by):
    return ET.fromstring(load_tool().trend_svg(series, by))


def cls(root, name):
    return [e for e in root.iter() if e.get("class") == name]


def lum(hexcolor):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def many_days(n):
    import datetime as dt
    start = dt.date(2026, 9, 14)
    days = {}
    for i in range(n):
        d = start + dt.timedelta(days=i)
        if i % 17 == 5:
            continue
        f = 1 + (i * 7) % 11
        days[d.isoformat()] = day_rec(msgs=100 * f, out=60_000 * f, read=20_000_000 * f,
                                      w1=300_000 * f, inp=200 * f, sub_msgs=20 * f, sub_read=8_000_000 * f, w5=100_000 * f)
    return mini(days, start.isoformat(), (start + dt.timedelta(days=n - 1)).isoformat())


@pytest.mark.parametrize("by", ["day", "week", "month"])
def test_trend_svg_is_well_formed_with_alt_text_carrying_the_totals(by):
    root = svg_of(trend_series(), by)
    assert root.tag == SVGNS + "svg" and root.get("role") == "img"
    desc = root.find(SVGNS + "desc").text
    assert root.find(SVGNS + "title").text
    b = tb(trend_series(), by)
    total = sum(x["total"] for x in b)
    assert "${:,.0f}".format(total) in desc
    assert "{:,}".format(sum(x["requests"] for x in b)) in desc


@pytest.mark.parametrize("n,by", [(7, "day"), (90, "day"), (90, "week"), (90, "month")])
def test_trend_svg_labels_fit_their_bars(n, by):
    root = svg_of(many_days(n), by)
    segs = cls(root, "seg-label")
    for t in segs:
        fs = float(t.get("font-size"))
        rect = [r for r in cls(root, "bar") if r.get("id") == t.get("data-bar")][0]
        assert len(t.text) * fs * 0.6 <= float(rect.get("width")) - 2, (t.text, rect.attrib)
        assert fs + 3 <= float(rect.get("height")), (t.text, rect.attrib)


def test_trend_svg_a_panel_whose_bars_are_too_narrow_for_labels_gets_a_key():
    root = svg_of(many_days(90), "day")
    assert not cls(root, "seg-label")
    assert len(cls(root, "key")) >= 4


def test_trend_svg_the_key_sits_clear_of_the_subtitle():
    for by, n in (("day", 18), ("day", 90), ("week", 60)):
        root = svg_of(many_days(n), by)
        sub = {p.get("data-panel"): p for p in cls(root, "subtitle")}
        keys = cls(root, "key")
        assert keys
        for pid, p in sub.items():
            end = float(p.get("x")) + _w(p.text, 12)
            ys = float(p.get("y"))
            for g in keys:
                sw = g.find(SVGNS + "rect")
                if abs(float(g.find(SVGNS + "text").get("y")) - ys) < 1:
                    assert float(sw.get("x")) > end + 8, (by, n, pid)


def _w(text, size):
    return len(text) * size * 0.6


def test_trend_svg_each_panel_axis_is_scaled_to_its_data():
    # the mockup's first defect: an axis ten times too tall left the bars small
    for by in ("day", "week", "month"):
        root = svg_of(many_days(60), by)
        for panel in cls(root, "plot"):
            top, h = float(panel.get("y")), float(panel.get("height"))
            tallest = min(float(r.get("y")) for r in cls(root, "bar")
                          if r.get("data-panel") == panel.get("id"))
            assert (top + h) - tallest >= 0.5 * h, (by, panel.get("id"))


def test_trend_svg_totals_clear_the_panel_titles_and_never_overlap_each_other():
    for by in ("day", "week", "month"):
        root = svg_of(many_days(60), by)
        sub = {p.get("data-panel"): float(p.get("y")) for p in cls(root, "subtitle")}
        for t in cls(root, "total"):
            assert float(t.get("y")) - float(t.get("font-size")) > sub[t.get("data-panel")] + 2, (by, t.attrib)
        for pid in sub:
            xs = sorted((float(t.get("x")), len(t.text) * float(t.get("font-size")) * 0.6)
                        for t in cls(root, "total") if t.get("data-panel") == pid)
            for (x1, w1), (x2, w2) in zip(xs, xs[1:]):
                assert x1 + w1 / 2 <= x2 - w2 / 2, (by, pid, x1, x2)


def test_trend_svg_axis_labels_are_thinned_not_overlapped():
    root = svg_of(many_days(90), "day")
    labels = [t for t in cls(root, "axis-label") if t.get("data-panel") == "p3"]
    assert 3 < len(labels) < 90
    xs = sorted((float(t.get("x")), len(t.text) * float(t.get("font-size")) * 0.6) for t in labels)
    for (x1, w1), (x2, w2) in zip(xs, xs[1:]):
        assert x1 + w1 / 2 <= x2 - w2 / 2
    for t in labels:
        assert 0 < float(t.get("x")) < float(root.get("width"))


def test_trend_svg_text_meets_wcag_aa_on_its_fill():
    mod = load_tool()
    for name, fill, ink in mod.TREND_SEGMENT_COLORS:
        assert contrast(fill, ink) >= 4.5, name
    assert contrast("#ffffff", mod.TREND_MUTED) >= 4.5 and contrast("#ffffff", mod.TREND_INK) >= 7


def test_trend_svg_empty_buckets_are_drawn_as_none_not_dropped():
    root = svg_of(trend_series(), "day")
    assert len(cls(root, "none")) >= 3 * 3 - 3          # three empty days, drawn in each panel
    labels = [t.text for t in cls(root, "axis-label") if t.get("data-panel") == "p1"]
    assert labels[-1] == "12-11" and len(labels) >= 9      # thinned to fit, anchored on the last day


def test_trend_svg_partial_buckets_are_marked_on_the_axis():
    labels = [t.text for t in cls(svg_of(trend_series(), "week"), "axis-label")
              if t.get("data-panel") == "p1"]
    assert labels == ["11-23*", "11-30", "12-07*"]


# -- collection --

class Trend(object):
    """`trend` collection against a fake claude-usage-report that records its argv."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.fake = tmp / "fake"
        self.fake.mkdir()
        self.home = tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / "settings.json").write_text('{"cleanupPeriodDays": 90}')
        self.history = tmp / "history.jsonl"
        # 2026-12-02 is a Wednesday: a reset at that weekday starts the weeks on Wednesday
        self.history.write_text(json.dumps({"ts": 1796000000, "seven_day_pct": 1,
                                            "seven_day_resets_at": 1796205600}) + "\n")
        write_script(self.bin, "claude-usage-report",
                     'echo "$*" >> "$FAKE/args.txt"\n'
                     'if [ -f "$FAKE/rc" ]; then echo "boom" >&2; exit "$(cat "$FAKE/rc")"; fi\n'
                     'cat "$FAKE/report.json"\n')
        self.put(self.report(minutes=True))

    def report(self, minutes=False):
        s = trend_series()
        z = lambda m: {"messages": m["messages"], "output": m["output"],
                       "cache_creation": m["cache_creation_5m"] + m["cache_creation_1h"],
                       "cache_creation_5m": m["cache_creation_5m"], "cache_creation_1h": m["cache_creation_1h"],
                       "cache_read": m["cache_read"], "input": m["input"]}
        proj = {"~/p": {"main": {}, "subagent": {}, "models": {"claude-opus-5-5": 4040,
                                                                "claude-sonnet-5-5": 120,
                                                                "claude-haiku-5-5": 20}}}
        rep = {"projects": proj,
               "days": {d: {"main": z(v["main"]), "subagent": z(v["subagent"]),
                            "by_model": {m: {"main": z(r["main"]), "subagent": z(r["subagent"])}
                                         for m, r in v["by_model"].items()}}
                        for d, v in s["days"].items()},
               "subagents": {"by_type": {}, "by_model": {}},
               "sessions": [], "window": {"description": "x"}, "limits": {}}
        if minutes:
            rep["minute_fields"] = list(MINUTE_FIELDS)
            rep["minutes"] = minute_rows(rep["days"])
        return rep

    def put(self, doc):
        (self.fake / "report.json").write_text(doc if isinstance(doc, str) else json.dumps(doc))

    def run(self, *args, history=True, tool=True, tz="UTC"):
        sysdirs = []
        for exe in ("sh", "cat"):
            d = os.path.dirname(shutil.which(exe) or "")
            if d and d not in sysdirs:
                sysdirs.append(d)
        env = {**os.environ, "FAKE": str(self.fake), "HOME": str(self.home), "TZ": tz,
               "PATH": os.pathsep.join(([str(self.bin)] if tool else []) + sysdirs)}
        env.pop("CLAUDE_USAGE_HISTORY", None)
        if history:
            env["CLAUDE_USAGE_HISTORY"] = str(self.history)
        return subprocess.run([sys.executable, str(TOOL), "trend", "--now", "2026-12-11T18:00:00Z", *args],
                              capture_output=True, text=True, env=env, cwd=self.tmp)

    def series(self, *args, **kw):
        p = self.run("--json", *args, **kw)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    def calls(self):
        f = self.fake / "args.txt"
        return f.read_text().splitlines() if f.exists() else []


@pytest.fixture
def tr(tmp_path):
    return Trend(tmp_path)


def test_trend_collects_with_one_read_over_the_whole_range(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11")
    assert tr.calls() == ["--since 2026-11-24 --until 2026-12-11 --json"]
    assert s["schema"] == "fleet-readout.trend/2"
    assert s["window"] == {"start": "2026-11-24", "end": "2026-12-11"}
    assert set(s["days"]) == set(trend_series()["days"])
    assert s["days"]["2026-12-01"]["main"]["cache_creation_1h"] == trend_series()["days"]["2026-12-01"]["main"]["cache_creation_1h"]


def test_trend_collected_days_carry_each_days_models_and_no_range_wide_share(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11")
    assert "models" not in s
    assert s["days"]["2026-12-03"]["by_model"][SONNET]["main"]["messages"] == s["days"]["2026-12-03"]["main"]["messages"]
    assert OPUS not in {m for m, r in s["days"]["2026-12-03"]["by_model"].items() if r["main"]["messages"]}


def test_trend_collected_view_renders_like_the_fixture(tr):
    p = tr.run("--from", "2026-11-24", "--to", "2026-12-11", "--by", "day")
    assert p.returncode == 0, p.stderr
    # the collected series and the fixture carry the same days, so the same table
    want = run("trend", "--from-json", str(TREND), "--by", "day").stdout
    assert [ln for ln in p.stdout.splitlines() if ln.startswith("| 2026")] == \
           [ln for ln in want.splitlines() if ln.startswith("| 2026")]


def test_trend_default_range_ends_today_and_starts_at_the_first_day_the_transcripts_hold(tr):
    s = tr.series()
    assert tr.calls() == ["--since 2026-09-13 --until 2026-12-11 --json"]       # now - 89 days: 90 days
    assert s["window"] == {"start": "2026-11-24", "end": "2026-12-11"}
    assert s["retention_days"] == 90


def test_trend_retention_comes_from_the_settings_and_defaults_to_30(tr):
    (tr.home / ".claude" / "settings.json").write_text('{"cleanupPeriodDays": 14}')
    tr.series()
    assert tr.calls()[-1] == "--since 2026-11-28 --until 2026-12-11 --json"
    (tr.home / ".claude" / "settings.json").write_text("not json")
    assert tr.series()["retention_days"] == 30
    assert tr.calls()[-1] == "--since 2026-11-12 --until 2026-12-11 --json"


def test_trend_an_explicit_from_is_not_capped_by_retention(tr):
    tr.series("--from", "2026-01-01")
    assert tr.calls() == ["--since 2026-01-01 --until 2026-12-11 --json"]


def test_trend_weeks_start_on_the_weekday_of_the_plans_reset(tr):
    s = tr.series()
    assert s["week_starts_on"] == 2 and s["week_starts_on_source"] == "history"       # Wednesday


def test_trend_weeks_start_on_monday_when_the_history_gives_no_reset(tr):
    s = tr.series(history=False)
    assert s["week_starts_on"] == 0 and s["week_starts_on_source"] == "default"
    tr.history.write_text("junk\n")
    assert tr.series()["week_starts_on"] == 0


def test_trend_to_and_now_set_the_end_in_local_days(tr):
    s = tr.series("--to", "2026-12-05T23:30:00Z")
    assert s["window"]["end"] == "2026-12-05"
    s = tr.series("--to", "2026-12-05T23:30:00Z", tz="Pacific/Auckland")             # already the 6th there
    assert s["window"]["end"] == "2026-12-06"


def test_trend_bad_range_exits_2(tr):
    for args in (["--from", "2026-12-11", "--to", "2026-12-01"], ["--from", "yesterday"]):
        p = tr.run(*args)
        assert p.returncode == 2 and "fleet-readout:" in p.stderr, args


def test_trend_a_failing_or_missing_report_exits_2(tr):
    (tr.fake / "rc").write_text("3")
    p = tr.run()
    assert p.returncode == 2 and "claude-usage-report exited 3: boom" in p.stderr
    (tr.fake / "rc").unlink()
    tr.put("not json")
    assert tr.run().returncode == 2
    p = tr.run(tool=False)
    assert p.returncode == 2 and "not on PATH" in p.stderr


def test_trend_collection_writes_no_file_but_the_svg(tr):
    before = {p for p in tr.tmp.rglob("*") if tr.fake not in p.parents}
    assert tr.run("--svg", str(tr.tmp / "out.svg")).returncode == 0
    assert {p for p in tr.tmp.rglob("*") if tr.fake not in p.parents} - before == {tr.tmp / "out.svg"}


def test_trend_from_json_refuses_a_range_flag(tmp_path):
    p = run("trend", "--from-json", str(TREND), "--from", "2026-01-01")
    assert p.returncode == 2 and "--from-json" in p.stderr


# -- per-minute rows: trend --json --minutes, schema trend/3 --

def test_trend_minutes_collects_in_one_read_with_the_flag_and_prints_trend_3(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11", "--minutes")
    assert tr.calls() == ["--since 2026-11-24 --until 2026-12-11 --json --minutes"]
    assert s["schema"] == "fleet-readout.trend/3"
    assert s["minute_fields"] == MINUTE_FIELDS + COST_FIELDS
    assert s["minutes"] and all(len(r) == 16 for r in s["minutes"])
    plain = tr.series("--from", "2026-11-24", "--to", "2026-12-11")
    assert {k: v for k, v in s.items() if k not in ("schema", "minute_fields", "minutes")} == \
           {k: v for k, v in plain.items() if k != "schema"}


def test_trend_without_minutes_stays_trend_2_and_never_asks_the_report_for_rows(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11")
    assert tr.calls() == ["--since 2026-11-24 --until 2026-12-11 --json"]
    assert s["schema"] == "fleet-readout.trend/2"
    assert "minutes" not in s and "minute_fields" not in s


def test_trend_minutes_prices_a_row_by_its_own_model_and_side(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11", "--minutes")
    cols = s["minute_fields"]
    sonnet_sub = next(r for r in s["minutes"] if r[1] == SONNET and r[2] == "subagent" and r[5] > 1000)
    row = dict(zip(cols, sonnet_sub))
    # sonnet: input 2, output 10, read 0.10, 5-minute write 2.5 (USD per million)
    want_in = round(row["input"] * 2 / 1e6, 6)
    want_out = round(row["output"] * 10 / 1e6, 6)
    want_read = round(row["cache_read"] * 0.10 / 1e6, 6)
    want_write = round((row["cache_creation_5m"] * 2.5 + row["cache_creation_1h"] * 4) / 1e6, 6)
    assert (row["cost_input"], row["cost_output"], row["cost_cache_read"], row["cost_cache_write"]) == \
           (want_in, want_out, want_read, want_write)
    assert abs(row["cost_total"] - sum(row[k] for k in COST_FIELDS[:4])) < 2e-6
    assert row["unpriced_tokens"] == 0 and row["cost_cache_write"] > 0
    opus_main = next(r for r in s["minutes"] if r[1] == OPUS and r[2] == "main" and r[5] > 1000)
    o = dict(zip(cols, opus_main))
    assert o["cost_output"] == round(o["output"] * 20 / 1e6, 6)
    assert o["cost_cache_write"] == round((o["cache_creation_5m"] * 5 + o["cache_creation_1h"] * 8) / 1e6, 6)


def test_trend_minutes_a_days_rows_price_to_the_days_cost(tr):
    s = tr.series("--from", "2026-11-24", "--to", "2026-12-11", "--minutes")
    cols = s["minute_fields"]
    for day, rec in s["days"].items():
        mine = sum(r[cols.index("cost_total")] for r in s["minutes"]
                   if time.strftime("%Y-%m-%d", time.gmtime(r[0])) == day)
        assert abs(mine - rec["cost"]["total"]) < 1e-4, day


def test_trend_minutes_a_report_whose_rows_disagree_with_its_days_is_refused(tr):
    rep = tr.report(minutes=True)
    rep["minutes"][0][1] = "claude-other-9"
    tr.put(rep)
    p = tr.run("--from", "2026-11-24", "--to", "2026-12-11", "--minutes", "--json")
    assert p.returncode == 2 and "minutes for" in p.stderr, p.stderr


def test_trend_minutes_a_32_day_range_is_refused_naming_the_cap(tr):
    p = tr.run("--from", "2026-11-10", "--to", "2026-12-11", "--minutes", "--json")      # 32 local days
    assert p.returncode == 2 and "31" in p.stderr and "--minutes" in p.stderr, p.stderr
    assert tr.calls() == []
    p = tr.run("--from", "2026-11-11", "--to", "2026-12-11", "--minutes", "--json")      # 31 local days
    assert p.returncode == 0, p.stderr


def test_trend_minutes_goes_with_json_and_not_with_from_json(tr, tmp_path):
    p = tr.run("--from", "2026-11-24", "--minutes")
    assert p.returncode == 2 and "--minutes" in p.stderr and tr.calls() == []
    p = run("trend", "--from-json", str(write_series(tmp_path, trend3_series())), "--minutes", "--json")
    assert p.returncode == 2 and "--minutes" in p.stderr and "--from-json" in p.stderr


def test_trend_minutes_keeps_only_rows_whose_local_day_is_in_the_range(tr):
    rep = tr.report(minutes=True)
    day = "2026-12-11"
    # a row at 23:59 on the last local day (Tokyo), and one a minute later, which is the next day there
    jst_2359 = calendar.timegm(time.strptime("2026-12-11 14:59", "%Y-%m-%d %H:%M"))
    rows = [[jst_2359, OPUS, "main", 1, 0, 5, 0, 0, 0, 0], [jst_2359 + 60, OPUS, "main", 1, 0, 7, 0, 0, 0, 0]]
    rep["days"] = {day: {"main": {"messages": 1, "output": 5, "input": 0, "cache_read": 0, "cache_creation": 0,
                                   "cache_creation_5m": 0, "cache_creation_1h": 0},
                         "subagent": {"messages": 0, "output": 0, "input": 0, "cache_read": 0, "cache_creation": 0,
                                      "cache_creation_5m": 0, "cache_creation_1h": 0}}}
    rep["days"][day]["by_model"] = {OPUS: {"main": dict(rep["days"][day]["main"]),
                                           "subagent": dict(rep["days"][day]["subagent"])}}
    rep["minutes"] = rows
    tr.put(rep)
    s = tr.series("--from", day, "--to", day, "--minutes", tz="Asia/Tokyo")
    assert [r[0] for r in s["minutes"]] == [jst_2359]


def test_trend_minutes_a_report_with_other_columns_is_refused(tr):
    rep = tr.report(minutes=True)
    rep["minute_fields"] = rep["minute_fields"][:-1]
    tr.put(rep)
    p = tr.run("--from", "2026-11-24", "--minutes", "--json")
    assert p.returncode == 2 and "unexpected report" in p.stderr, p.stderr


# trend/3 files, read with --from-json

def test_trend3_file_prints_trend_3_again_and_prices_from_the_table(tmp_path):
    s = trend3_series()
    p = trend_run(tmp_path, s, "--json")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout)
    assert got["schema"] == "fleet-readout.trend/3" and got["minute_fields"] == MINUTE_FIELDS + COST_FIELDS
    assert any(r[-2] > 0 for r in got["minutes"]), "re-priced: the file's zero costs are not shown"
    edited = copy.deepcopy(got)
    edited["minutes"][0][-2] = 12345.0
    edited["days"][sorted(edited["days"])[0]]["cost"]["total"] = 777.0
    again = trend_run(tmp_path, edited, "--json")
    assert again.returncode == 0 and again.stdout == p.stdout, again.stderr
    assert trend_run(tmp_path, got).stdout == run("trend", "--from-json", str(TREND)).stdout


def test_trend3_rows_price_as_the_trend_collection_prices_them(tmp_path, tr):
    from_file = json.loads(trend_run(tmp_path, trend3_series(), "--json").stdout)
    collected = tr.series("--from", "2026-11-24", "--to", "2026-12-11", "--minutes")
    assert from_file["minutes"] == collected["minutes"]


def minute_fault(mutate):
    s = trend3_series()
    mutate(s)
    return s


@pytest.mark.parametrize("mutate,why", [
    (lambda s: s["minutes"][0].__setitem__(5, s["minutes"][0][5] + 1), "output"),
    (lambda s: s["minutes"][0].__setitem__(3, s["minutes"][0][3] - 1), "messages"),
    (lambda s: s["minutes"].pop(0), "minutes for"),
    (lambda s: s["minutes"].append([s["minutes"][-1][0] + 60, OPUS, "main", 1] + [0] * 12), "minutes for"),
])
def test_trend3_rows_that_do_not_sum_to_their_day_are_refused_naming_it(tmp_path, mutate, why):
    s = minute_fault(mutate)
    p = trend_run(tmp_path, s)
    assert p.returncode == 2 and why in p.stderr, p.stderr
    row = s["minutes"][0]
    if why in ("output", "messages"):
        day = time.strftime("%Y-%m-%d", time.gmtime(row[0]))
        for part in (day, row[1], row[2]):
            assert part in p.stderr, (part, p.stderr)


@pytest.mark.parametrize("mutate,why", [
    (lambda s: s.update(schema="fleet-readout.trend/2"), "unknown key"),
    (lambda s: s.pop("minutes"), "minutes"),
    (lambda s: s.pop("minute_fields"), "minute_fields"),
    (lambda s: s.update(minute_fields=MINUTE_FIELDS), "minute_fields"),
    (lambda s: s.update(minute_fields=list(reversed(s["minute_fields"]))), "minute_fields"),
    (lambda s: s.update(minute_fields=s["minute_fields"] + ["x"]), "minute_fields"),
    (lambda s: s.update(minutes={}), "minutes must be a list"),
    (lambda s: s["minutes"][0].pop(), "must be a list of 16"),
    (lambda s: s["minutes"][0].__setitem__(0, 30 + s["minutes"][0][0]), "multiple of 60"),
    (lambda s: s["minutes"][0].__setitem__(0, -60), "multiple of 60"),
    (lambda s: s["minutes"][0].__setitem__(0, float(s["minutes"][0][0])), "multiple of 60"),
    (lambda s: s["minutes"][0].__setitem__(2, "side"), "side"),
    (lambda s: s["minutes"][0].__setitem__(1, ""), "model"),
    (lambda s: s["minutes"][0].__setitem__(4, -1), "input"),
    (lambda s: s["minutes"][0].__setitem__(10, "1"), "cost_input"),
    (lambda s: s["minutes"].reverse(), "not after"),
    (lambda s: s["minutes"].insert(1, list(s["minutes"][0])), "not after"),
])
def test_trend3_malformed_data_is_refused_naming_the_fault(tmp_path, mutate, why):
    p = trend_run(tmp_path, minute_fault(mutate))
    assert p.returncode == 2 and why in p.stderr, p.stderr


def test_trend2_with_minute_keys_is_refused(tmp_path):
    s = trend2_series()
    s["minute_fields"], s["minutes"] = MINUTE_FIELDS + COST_FIELDS, []
    p = trend_run(tmp_path, s)
    assert p.returncode == 2 and "unknown key" in p.stderr, p.stderr
    s = copy.deepcopy(trend_series())
    s["minutes"] = []
    assert trend_run(tmp_path, s).returncode == 2
