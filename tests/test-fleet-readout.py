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
--from-json exits 2 and says collection is not built. `lint` passes a readout whose every slot is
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
import re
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


@pytest.mark.parametrize("verb", VERBS)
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


# --- usage errors -------------------------------------------------------------------------------

def test_lint_of_a_missing_file_exits_2(tmp_path):
    p = run("lint", str(tmp_path / "none.md"))
    assert p.returncode == 2 and "cannot read" in p.stderr


def test_lint_without_a_file_exits_2():
    assert run("lint").returncode == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
