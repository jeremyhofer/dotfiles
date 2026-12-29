#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for doc-lint's invented-label check and its range report (`--label-report`).

An invented label is a made-up name for a piece of work ("Phase 2"). The check reads a closed list
of shapes (`label-shape:` lines in the repository's `.doc-lint`), reports a match in an ADDED line of
markdown, and refuses nothing. The fixture lists below are made up here: no shape list lives in
any real configuration. Each case that plants a defect has a control beside it that the check
passes, because a check that fires on a correct document gets switched off."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
DOC_LINT = HERE.parent / source_path("private_dot_local") / "bin" / "executable_doc-lint"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": str(HERE / "git-isolated.gitconfig"),
       "GIT_CONFIG_NOSYSTEM": "1"}
for _k in [k for k in ENV if k.startswith("GIT_") and k not in ("GIT_CONFIG_GLOBAL",
                                                                 "GIT_CONFIG_NOSYSTEM")]:
    del ENV[_k]

PHASE = r"Phase \d+"
TASK = r"(?<![\w-])T\d+\b"
WAVE = r"Wave \d+"
SHAPES = [PHASE, TASK, WAVE]
CAT = "[invented-label]"


def sh(r, *args):
    return subprocess.run(["git", *args], cwd=r, check=True, capture_output=True, text=True,
                          env=ENV).stdout


def config(shapes, extra=""):
    return "".join("label-shape: %s\n" % s for s in shapes) + extra


def repo(tmp_path, shapes=SHAPES, extra=""):
    r = tmp_path / "r"
    r.mkdir()
    sh(r, "init", "-q")
    (r / "docs").mkdir()
    if shapes is not None:
        (r / ".doc-lint").write_text(config(shapes, extra))
    return r


def put(r, text, name="t.md"):
    (r / "docs" / name).write_text(text)
    sh(r, "add", "-A")


def commit(r, msg="c"):
    sh(r, "commit", "-q", "-m", msg)
    return sh(r, "rev-parse", "HEAD").strip()


def lint(r, *flags):
    return subprocess.run([sys.executable, str(DOC_LINT), *flags], cwd=r, capture_output=True,
                          text=True, env=ENV)


def findings(p):
    return [l for l in p.stdout.splitlines() if l.startswith(CAT)]


def added(r, text, *flags):
    """Stage TEXT as a new file and run the added-lines check on it."""
    put(r, text)
    return lint(r, "--added-only", *flags)


# --- the check: what it reports --------------------------------------------------------------

def test_label_in_added_line_is_one_finding(tmp_path):
    p = added(repo(tmp_path), "Phase 2 shipped.\n")
    assert len(findings(p)) == 1
    f = findings(p)[0]
    assert f.startswith(CAT + " docs/t.md:1:")
    assert "`Phase 2`" in f and PHASE in f


def test_register_id_is_no_finding(tmp_path):
    p = added(repo(tmp_path), "ABC-0012.2.3 shipped, after ABC-0012.\n")
    assert findings(p) == []


@pytest.mark.parametrize("text", ["phase 2 shipped.", "PHASE 2 shipped.", "t8 shipped."])
def test_other_case_is_no_finding(tmp_path, text):
    assert findings(added(repo(tmp_path), text + "\n")) == []


def test_boundary_shape_ignores_a_longer_token_and_finds_the_bare_one(tmp_path):
    r = repo(tmp_path)
    assert findings(added(r, "ABC-T8 and XT8 and T8x shipped.\n")) == []
    assert len(findings(added(r, "T8 shipped.\n"))) == 1


def test_unchanged_line_is_no_finding(tmp_path):
    r = repo(tmp_path)
    put(r, "Phase 2 was here before.\n")
    commit(r)
    put(r, "Phase 2 was here before.\nA new, clean line.\n")
    assert findings(lint(r, "--added-only")) == []
    put(r, "Phase 2 was here before.\nA new line, Phase 3.\n")
    assert len(findings(lint(r, "--added-only"))) == 1


def test_run_over_whole_files_gives_no_label_finding(tmp_path):
    r = repo(tmp_path)
    put(r, "Phase 2 shipped.\n")
    assert findings(lint(r)) == []
    assert findings(lint(r, "docs/t.md")) == []


def test_one_shape_matching_twice_gives_two_findings(tmp_path):
    assert len(findings(added(repo(tmp_path), "Wave 1 and Wave 2 went.\n"))) == 2


def test_two_shapes_on_one_span_are_two_findings(tmp_path):
    r = repo(tmp_path, [PHASE, r"Phase \d"])
    assert len(findings(added(r, "Phase 2 went.\n"))) == 2


def test_shape_value_keeps_a_colon_a_space_and_a_hash(tmp_path):
    r = repo(tmp_path, [r"Ticket: \d+ #x"])
    assert len(findings(added(r, "See Ticket: 5 #x now.\n"))) == 1


# --- the exemptions ---------------------------------------------------------------------------

EXEMPT = {
    "fenced": "```\nPhase 2\n```\n",
    "tilde fence": "~~~\nPhase 2\n~~~\n",
    "fence opener line": "```Phase 2\ncode\n```\n",
    "inline code": "Call `Phase 2` here.\n",
    "double backtick span": "Call ``Phase 2`` here.\n",
    "blockquote": "> Phase 2 said so.\n",
    "blockquote after spaces and tabs": "  \t> Phase 2 said so.\n",
    "straight quotes": 'He wrote "Phase 2" there.\n',
    "curly quotes": "He wrote \u201cPhase 2\u201d there.\n",
}


@pytest.mark.parametrize("name", sorted(EXEMPT))
def test_exemption_gives_none(tmp_path, name):
    assert findings(added(repo(tmp_path), EXEMPT[name])) == []


CONTROL = {
    "after a closed fence": "```\ncode\n```\nPhase 2 here.\n",
    "list marker then >": "- > Phase 2 said so.\n",
    "a mark with no partner": 'A stray " mark, then Phase 2.\n',
    "a lone curly closer": "A stray \u201d mark, then Phase 2.\n",
    "mixed marks do not pair": 'He wrote "Phase 2\u201d there.\n',
}


@pytest.mark.parametrize("name", sorted(CONTROL))
def test_control_beside_each_exemption_still_finds(tmp_path, name):
    assert len(findings(added(repo(tmp_path), CONTROL[name]))) == 1


def test_frozen_prefix_is_exempt_and_other_paths_are_not(tmp_path):
    r = repo(tmp_path, extra="frozen: docs/old/\n")
    (r / "docs" / "old").mkdir()
    put(r, "Phase 2 shipped.\n", "old/t.md")
    assert findings(lint(r, "--added-only")) == []
    put(r, "Phase 2 shipped.\n", "new.md")
    assert [f.split(":")[0] for f in findings(lint(r, "--added-only"))] == [CAT + " docs/new.md"]


def test_line_added_inside_a_fence_the_file_already_held(tmp_path):
    r = repo(tmp_path)
    put(r, "```\nold\n```\n")
    commit(r)
    put(r, "```\nold\nPhase 2 inside\n```\n")
    assert findings(lint(r, "--added-only")) == []


def test_label_half_inside_a_quoted_span_gives_none(tmp_path):
    r = repo(tmp_path)
    assert findings(added(r, 'He said "ab Phase" 2 there.\n')) == []
    assert findings(added(r, 'He said Phase "2" there.\n')) == []


def test_two_quoted_spans_with_a_label_between_give_one(tmp_path):
    assert len(findings(added(repo(tmp_path), 'He said "a" then Phase 2 then "b".\n'))) == 1


def test_label_that_forms_only_when_a_span_leaves_no_space_gives_none(tmp_path):
    r = repo(tmp_path)
    assert findings(added(r, "Phase`x` 2 here.\n")) == []
    assert findings(added(r, 'Phase"x" 2 here.\n')) == []
    assert findings(added(r, "Phase `x`2 here.\n")) == []


def test_two_line_quotation_is_not_exempt(tmp_path):
    p = added(repo(tmp_path), "He said \u201cfirst words\nPhase 2 here\u201d and left.\n")
    assert [f.split(":")[1] for f in findings(p)] == ["2"]


# --- advisory: the commit gate does not change --------------------------------------------------

def test_commit_gate_output_and_exit_code_do_not_change(tmp_path):
    r = repo(tmp_path)
    broken = "See [[some-slug]] and %s next.\n"
    put(r, broken % "Phase 2")
    with_label = lint(r, "--blocking-only", "--added-only")
    put(r, broken % "plain")
    without = lint(r, "--blocking-only", "--added-only")
    assert with_label.returncode == without.returncode == 1
    assert with_label.stdout == without.stdout and "[wikilink]" in with_label.stdout
    assert with_label.stderr.replace("2 blocking", "") == without.stderr.replace("2 blocking", "")
    put(r, "Only Phase 2 here.\n")
    gate = lint(r, "--blocking-only", "--added-only")
    assert (gate.returncode, gate.stdout) == (0, "")


def test_added_only_without_blocking_only_prints_it_and_exits_zero(tmp_path):
    p = added(repo(tmp_path), "Phase 2 here.\n")
    assert p.returncode == 0 and len(findings(p)) == 1


# --- config: off, mistyped, bad shape ----------------------------------------------------------

def test_no_key_says_the_check_is_off_on_every_run_and_finds_nothing(tmp_path):
    r = repo(tmp_path, shapes=None)
    put(r, "Phase 2 here.\n")
    for flags in ((), ("--added-only",), ("--blocking-only", "--added-only")):
        p = lint(r, *flags)
        assert "label check is off" in p.stderr and "label-shape:" in p.stderr
        assert findings(p) == []


def test_key_present_prints_no_off_line(tmp_path):
    assert "label check is off" not in added(repo(tmp_path), "x\n").stderr


@pytest.mark.parametrize("key", ["label-shapes", "label", "label-shap"])
def test_mistyped_key_is_warned_about(tmp_path, key):
    r = repo(tmp_path, shapes=None)
    (r / ".doc-lint").write_text("%s: Phase \\d+\n" % key)
    p = added(r, "Phase 2\n")
    assert "unknown config key %s:" % key in p.stderr and "label-shape" in p.stderr
    assert findings(p) == []


def test_unrelated_key_is_not_warned_about(tmp_path):
    r = repo(tmp_path, extra="lexicon: x\n")
    assert "unknown config key lexicon" not in added(r, "x\n").stderr


BAD = ["(", "", "x*", "(?=Phase)|"]


@pytest.mark.parametrize("bad", BAD)
def test_bad_shape_is_named_skipped_and_leaves_the_gate_alone(tmp_path, bad):
    r = repo(tmp_path, [bad, PHASE])
    put(r, "See [[some-slug]] and Phase 2 next.\n")
    p = lint(r, "--added-only")
    assert "bad label-shape" in p.stderr and ("`%s`" % bad) in p.stderr
    assert len(findings(p)) == 1 and PHASE in findings(p)[0]
    gate = lint(r, "--blocking-only", "--added-only")
    assert gate.returncode == 1 and "[wikilink]" in gate.stdout and findings(gate) == []
    put(r, "Only Phase 2 here.\n")
    assert lint(r, "--blocking-only", "--added-only").returncode == 0


def test_lookahead_only_shape_passes_the_empty_text_test(tmp_path):
    r = repo(tmp_path, [r"(?=Phase)"])
    assert "bad label-shape" not in added(r, "x\n").stderr


# --- range mode ---------------------------------------------------------------------------------

def history(tmp_path, shapes=SHAPES):
    """Four commits: a clean base; one adding two labelled lines; one removing a line and adding another label; one moving the file."""
    r = repo(tmp_path, shapes)
    put(r, "# Doc\n\nClean start.\n")
    c1 = commit(r)
    put(r, "# Doc\n\nClean start.\nPhase 2 shipped.\nWave 1 shipped.\n")
    c2 = commit(r)
    put(r, "# Doc\n\nClean start.\nPhase 2 shipped.\nThen T9 went.\n")
    c3 = commit(r)
    sh(r, "mv", "docs/t.md", "docs/u.md")
    c4 = commit(r)
    return r, c1, c2, c3, c4


def report(r, rng, *extra):
    return lint(r, "--label-report", rng, *extra)


def counts(p):
    return [l for l in p.stdout.splitlines() if not l.startswith("[")]


def test_range_report_prints_findings_counts_and_total(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    p = report(r, "%s..%s" % (c1, c3))
    assert p.returncode == 0
    lines = p.stdout.splitlines()
    assert lines[0].startswith(CAT + " docs/t.md:4:") and "`Phase 2`" in lines[0]
    assert lines[1].startswith(CAT + " docs/t.md:5:") and "`T9`" in lines[1]
    assert len(findings(p)) == 2
    assert counts(p) == ["1\t" + PHASE, "1\t" + TASK, "0\t" + WAVE, "2\ttotal"]


def test_label_added_then_removed_inside_the_range_prints_nothing(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, [WAVE])
    p = report(r, "%s..%s" % (c1, c3))
    assert findings(p) == [] and counts(p) == ["0\t" + WAVE, "0\ttotal"]
    # Control: the same label stands when the range ends before its removal.
    assert len(findings(report(r, "%s..%s" % (c1, c2)))) == 1


def test_staged_and_working_tree_labels_print_nothing(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    rng = "%s..%s" % (c1, c4)
    before = report(r, rng).stdout
    put(r, "# Doc\n\nStaged Phase 7 here.\n", "u.md")
    assert report(r, rng).stdout == before
    (r / "docs" / "u.md").write_text("# Doc\n\nWorking Phase 8 here.\n")
    put(r, "Staged Phase 9 here.\n", "new.md")
    (r / "docs" / "u.md").write_text("Working Phase 8 here.\n")
    out = report(r, rng).stdout
    assert out == before and "Phase 7" not in out and "Phase 8" not in out


def test_moved_file_with_no_changed_line_prints_nothing(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    p = report(r, "%s..%s" % (c3, c4))
    assert findings(p) == [] and counts(p)[-1] == "0\ttotal"
    # Control: from before the label was added, the file at its new name does carry it.
    assert any("docs/u.md" in f for f in findings(report(r, "%s..%s" % (c1, c4))))


def test_deleted_file_gives_none(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    sh(r, "rm", "-q", "docs/u.md")
    c5 = commit(r)
    assert findings(report(r, "%s..%s" % (c1, c5))) == []


def test_shape_gained_after_the_newer_commit_judges_the_range(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, shapes=None)
    p = report(r, "%s..%s" % (c1, c4))
    assert "label check is off" in p.stderr and p.stdout == "" and p.returncode == 0
    (r / ".doc-lint").write_text(config([PHASE]))
    p = report(r, "%s..%s" % (c1, c4))
    assert len(findings(p)) == 1 and counts(p) == ["1\t" + PHASE, "1\ttotal"]


def test_config_flag_chooses_the_list(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, shapes=None)
    other = tmp_path / "other.cfg"
    other.write_text(config([WAVE]))
    p = report(r, "%s..%s" % (c1, c2), "--config", str(other))
    assert counts(p) == ["1\t" + WAVE, "1\ttotal"]


def test_count_lines_follow_the_lists_order_and_the_total_is_their_sum(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, [WAVE, TASK, PHASE])
    p = report(r, "%s..%s" % (c1, c2))
    assert counts(p) == ["1\t" + WAVE, "0\t" + TASK, "1\t" + PHASE, "2\ttotal"]


def test_count_of_a_shape_matching_twice(tmp_path):
    r = repo(tmp_path, [WAVE])
    put(r, "x\n")
    c1 = commit(r)
    put(r, "Wave 1 and Wave 2.\n")
    c2 = commit(r)
    assert counts(report(r, "%s..%s" % (c1, c2))) == ["2\t" + WAVE, "2\ttotal"]


def test_range_with_no_key_prints_the_off_line_and_exits_zero(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, shapes=None)
    p = report(r, "%s..%s" % (c1, c4))
    assert p.returncode == 0 and p.stdout == ""
    assert "label check is off" in p.stderr


def test_range_mode_respects_exemptions(tmp_path):
    r = repo(tmp_path)
    put(r, "x\n")
    c1 = commit(r)
    put(r, "x\n> Phase 2 quoted\n`Wave 1`\nreal Phase 3\n")
    c2 = commit(r)
    p = report(r, "%s..%s" % (c1, c2))
    assert len(findings(p)) == 1 and "Phase 3" in findings(p)[0]


def test_range_names_may_be_relative_refs(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    p = report(r, "HEAD~3..HEAD~2")
    assert p.returncode == 0 and len(findings(p)) == 2 and counts(p)[-1] == "2\ttotal"


@pytest.mark.parametrize("rng", ["a...b", "HEAD", "HEAD~1..", "..HEAD", "a..b..c", "HEAD~1....HEAD",
                                 "", "-x..HEAD", "HEAD..-x"])
def test_refused_range_exits_nonzero_with_no_report(tmp_path, rng):
    r, *_ = history(tmp_path)
    p = report(r, rng)
    assert p.returncode != 0 and p.stdout == "" and "label-report" in p.stderr


def test_three_dot_range_is_refused_even_between_real_commits(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    p = report(r, "%s...%s" % (c1, c4))
    assert p.returncode != 0 and p.stdout == ""


def test_unknown_commit_exits_nonzero_with_no_report(tmp_path):
    r, c1, *_ = history(tmp_path)
    for rng in ("%s..nosuchref" % c1, "nosuchref..%s" % c1):
        p = report(r, rng)
        assert p.returncode != 0 and p.stdout == "" and "nosuchref" in p.stderr


def test_unknown_commit_is_a_fault_even_with_no_key(tmp_path):
    r, *_ = history(tmp_path, shapes=None)
    assert report(r, "nosuchref..HEAD").returncode != 0


def test_bad_shape_stops_the_range_mode(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path, [PHASE, "("])
    p = report(r, "%s..%s" % (c1, c4))
    assert p.returncode != 0 and p.stdout == "" and "bad label-shape" in p.stderr


@pytest.mark.parametrize("flag", ["--added-only", "--blocking-only"])
def test_range_flag_refuses_the_other_flags(tmp_path, flag):
    r, c1, c2, c3, c4 = history(tmp_path)
    p = report(r, "%s..%s" % (c1, c4), flag)
    assert p.returncode != 0 and p.stdout == ""


def test_range_flag_without_a_value_is_refused(tmp_path):
    r, *_ = history(tmp_path)
    p = lint(r, "--label-report")
    assert p.returncode != 0 and p.stdout == ""


def test_exit_zero_with_findings(tmp_path):
    r, c1, c2, c3, c4 = history(tmp_path)
    assert report(r, "%s..%s" % (c1, c4)).returncode == 0


def test_help_names_the_key_the_exemptions_and_the_range_mode(tmp_path):
    out = lint(repo(tmp_path), "--help").stdout
    for word in ("label-shape:", "invented-label", "--label-report <older>..<newer>", "frozen:",
                 "quoted span", "fenced block", "inline code span", "two-dot", "one `<count>TAB<shape>`"):
        assert word in out, word


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-s", *sys.argv[1:]]))
