#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for fleet-readout, the fixed format of the week, usage, fleet and closure readouts.

Run: python3 tests/apply-suites.py run suite-fleet-readout
 or: uv run --script tests/test-fleet-readout.py [-k <pattern>]

What is held: each verb renders its fixture data (tests/fixtures/fleet-readout/<verb>.json) to the
byte-for-byte expected markdown (<verb>.md); the output is the same on a second run; `--json` prints
the validated data; data that is wrong (the wrong verb, a missing or reordered section, an unknown
block kind or key, a required slot dropped) exits 2 with a message on stderr; a verb without
--from-json (week, usage, fleet) exits 2 and says collection is not built; `closure` collects its
data, which the closure-collection cases below hold. `lint` passes a readout whose every slot is
filled (a slot paragraph by one or more lines, an inline slot by text in place), and refuses, with
a finding naming the line, each of: an unfilled slot, a slot filled with nothing (paragraph and
inline), one changed table cell, a renamed section heading, swapped sections, a deleted row, an
extra `##` heading, edited embedded data, removed embedded data, and embedded data that is valid
JSON with its hash right but no longer valid for its verb. A `-->` inside the data cannot close the
comment. A usage error or an unreadable file exits 2.

Each case is one deliberate defect planted in an otherwise passing readout, which is how a check is
shown to be able to fail. fleet-readout runs as a subprocess, the way a user meets it."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_fleet-readout"
FIX = HERE / "fixtures" / "fleet-readout"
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


@pytest.mark.parametrize("verb", ["week", "usage", "fleet"])
def test_verb_without_data_says_collection_is_not_built(verb):
    p = run(verb)
    assert p.returncode == 2
    assert "data collection for %s is not built yet; pass --from-json" % verb in p.stderr
    assert p.stdout == ""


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

BIN = HERE.parent / "private_dot_local" / "bin"
GITENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
NOW = "2026-12-01T10:00:00Z"
needs_yq = pytest.mark.skipif(shutil.which("yq") is None, reason="fleet-decl needs yq")


def entry(reg, eid, status="ready", title="Thing", owner="bob", extra="", next_="Nothing named.",
          done="Closes when the thing ships. More.", tasks="- [ ] a\n- [ ] b\n", padding=0,
          closed=False):
    d = reg / "closed" if closed else reg
    d.mkdir(parents=True, exist_ok=True)
    dod = "### Definition of done\n\n%s\n\n" % done if done else ""
    hist = "### 2026-11-20 (09:00) — start\n\nx\n\n### 2026-11-28 (10:00) — latest\n\ny\n"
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
def test_hint_closure_review_due(fleet):
    d = collected(fleet)
    assert "closure review due" in row(d, "ABC-0001")["hint"]
    assert "closure review due" not in row(d, "ABC-0005")["hint"]       # open tasks
    assert "closure review due" not in row(d, "ABC-0002")["hint"]       # no tasks at all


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
    assert h.index("closure review due") < h.index("stale:") and "; " in h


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


# --- usage errors -------------------------------------------------------------------------------

def test_lint_of_a_missing_file_exits_2(tmp_path):
    p = run("lint", str(tmp_path / "none.md"))
    assert p.returncode == 2 and "cannot read" in p.stderr


def test_lint_without_a_file_exits_2():
    assert run("lint").returncode == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
