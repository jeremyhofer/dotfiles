#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for register-lint's new form: entry folders and `--draft`. The good inputs are not
written here: the worked entry is built from the fenced blocks of new-form.md, and the good draft
is the example in clean-start.md. A limit that the standard in SKILL.md states is read from there.
So the pages and the check cannot drift apart unseen."""
import re
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOL = ROOT / source_path("private_dot_local") / "bin" / "executable_register-lint"
REFS = ROOT / source_path("dot_claude") / "skills" / "register-standard" / "references"
NEW_FORM = (REFS / "new-form.md").read_text()
STANDARD = (REFS.parent / "SKILL.md").read_text()
CLEAN_START = (REFS / "clean-start.md").read_text()
FENCE = re.compile(r"```markdown\n(.*?)```", re.S)


def lint(*args, cwd=None):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True,
                          cwd=cwd)


def worked_blocks():
    """{path under docs/register/ABC-0012: text} from the page's `File ...:` blocks."""
    out = {}
    for m in re.finditer(r"File `docs/register/ABC-0012/([^`]+)`:\n\n" + FENCE.pattern, NEW_FORM,
                         re.S):
        out[m.group(1)] = m.group(2)
    return out


def write_register(tmp_path, overrides=None, drop=()):
    """The worked entry, plus parts 2 and 3 as the page describes, in a temp register."""
    reg = tmp_path / "register"
    files = worked_blocks()
    files["part-2.md"] = ("# ABC-0012.2: Move the checks\n\n- **Status:** queued\n"
                          "- **Done when:** every check runs on the new runner.\n\n## Tasks\n\n"
                          "- [ ] ABC-0012.2.1 Move the first check.\n")
    files["part-3.md"] = ("# ABC-0012.3: Switch the old runner off\n\n- **Status:** queued\n"
                          "- **Done when:** the old runner is off on the build machine.\n")
    files.update(overrides or {})
    for d in drop:
        files.pop(d, None)
    for rel, text in files.items():
        f = reg / "ABC-0012" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    intent = re.search(r"`docs/register/INTENT.md`, under `## Now`:\n\n" + FENCE.pattern,
                       NEW_FORM, re.S).group(1)
    (reg / "INTENT.md").write_text("## Now\n\n" + intent + "\n## Next\n\n## Later\n")
    return reg


def sub(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


def draft_example():
    return FENCE.findall(CLEAN_START.split("A short draft that passes:")[1])[0]


def write_draft(tmp_path, text):
    f = tmp_path / "draft.md"
    f.write_text(text)
    return str(f)


# ---- folder form -------------------------------------------------------------------------

def test_worked_entry_passes(tmp_path):
    blocks = worked_blocks()
    assert set(blocks) == {"state.md", "part-1.md", "history/2026-12-13.md"}
    r = lint(str(write_register(tmp_path)))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 entry folder" in r.stderr


STATE = worked_blocks()["state.md"]
PART1 = worked_blocks()["part-1.md"]

FOLDER_CASES = {
    "no-goals-missing": ("no-goals", {"state.md": re.sub(r"- \*\*Goals:\*\*.*\n", "", STATE)}, ()),
    "no-goals-empty": ("no-goals", {"state.md": re.sub(r"- \*\*Goals:\*\*.*\n", "- **Goals:**\n",
                                                         STATE)}, ()),
    "entry-no-done-when": ("no-done-when", {"state.md": sub(STATE, "- **Done when:**",
                                                              "- **Finished:**")}, ()),
    "entry-empty-done-when": ("no-done-when", {"state.md": re.sub(
        r"- \*\*Done when:\*\*.*\n.*\n", "- **Done when:**\n", STATE)}, ()),
    "part-no-done-when": ("no-done-when", {"part-1.md": sub(PART1, "- **Done when:**", "- **X:**")},
                          ()),
    "entry-bad-status": ("bad-status", {"state.md": sub(STATE, "- **Status:** active",
                                                         "- **Status:** open")}, ()),
    "entry-missing-status": ("bad-status", {"state.md": sub(STATE, "- **Status:** active\n", "")},
                             ()),
    "part-bad-status": ("bad-status", {"part-1.md": sub(PART1, "- **Status:** active",
                                                         "- **Status:** wip")}, ()),
    "part-missing-status": ("bad-status", {"part-1.md": sub(PART1, "- **Status:** active\n", "")},
                            ()),
    "no-parts": ("no-parts", {}, ("part-1.md", "part-2.md", "part-3.md")),
    "current-no-task": ("no-tasks", {"part-1.md": PART1.split("## Tasks")[0]}, ()),
    "next-no-task": ("no-tasks", {"part-2.md": sub(
        "# ABC-0012.2: x\n\n- **Status:** queued\n- **Done when:** y\n", "y", "y")}, ()),
}


@pytest.mark.parametrize("name", sorted(FOLDER_CASES))
def test_folder_rule_refused(tmp_path, name):
    kind, overrides, drop = FOLDER_CASES[name]
    r = lint(str(write_register(tmp_path, overrides, drop)))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "[%s] ABC-0012" % kind in r.stdout, r.stdout



def test_closed_worked_entry_with_the_pages_proof_label_passes(tmp_path):
    # The label the page names for a done entry's proof is the one the check reads.
    shape = NEW_FORM.split("## The shape the check reads")[1].split("## A worked entry")[0]
    label = re.search(r"A `done` entry adds `(- \*\*Proof:\*\*)`", shape).group(1)
    done = {"state.md": sub(STATE, "- **Status:** active", "- **Status:** done")}
    for n in (1, 2, 3):
        done["part-%d.md" % n] = "# ABC-0012.%d: p\n\n- **Status:** done\n- **Done when:** d.\n" % n
    r = lint(str(write_register(tmp_path, done)))
    assert r.returncode == 1 and "[no-proof] ABC-0012/state.md" in r.stdout, r.stdout
    done["state.md"] += "%s [2026-12-13](history/2026-12-13.md)\n" % label
    reg = write_register(tmp_path / "b", done)
    (reg / "INTENT.md").write_text("## Now\n\n## Next\n\n## Later\n")  # a closed entry has no line
    r = lint(str(reg))
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_page_states_the_state_limit_the_check_uses(tmp_path):
    assert "the check refuses above 25" in STANDARD
    long = STATE + "".join("- **Note %d:** n.\n" % k for k in range(25))
    r = lint(str(write_register(tmp_path, {"state.md": long})))
    assert r.returncode == 1 and "[state-long] ABC-0012/state.md" in r.stdout, r.stdout

def test_task_marks_all_count(tmp_path):
    p1 = PART1.split("## Tasks")[0] + "## Tasks\n\n- [-] ABC-0012.1.1 dropped one.\n"
    assert lint(str(write_register(tmp_path, {"part-1.md": p1}))).returncode == 0


def test_current_part_is_first_active_else_first_open(tmp_path):
    # Part 1 done, so part 2 is current and part 3 is next: part 3 needs a task, part 1 does not.
    done1 = sub(PART1, "- **Status:** active", "- **Status:** done").split("## Tasks")[0]
    r = lint(str(write_register(tmp_path, {"part-1.md": done1})))
    assert r.returncode == 1 and "[no-tasks] ABC-0012/part-3.md" in r.stdout, r.stdout
    assert "part-1.md" not in r.stdout


def test_status_first_word_and_free_text(tmp_path):
    st = sub(STATE, "- **Status:** active",
             "- **Status:** active, since 2026-12-15; the human's answer starts it")
    assert lint(str(write_register(tmp_path, {"state.md": st}))).returncode == 0


def test_part_standing_refused_entry_standing_not(tmp_path):
    p1 = sub(PART1, "- **Status:** active", "- **Status:** standing")
    r = lint(str(write_register(tmp_path, {"part-1.md": p1})))
    assert r.returncode == 1 and "[bad-status] ABC-0012/part-1.md" in r.stdout, r.stdout


def test_blocked_part_is_open_so_current(tmp_path):
    # Part 1 blocked (open, no task) and nothing active: part 1 is current and needs a task.
    p1 = sub(PART1, "- **Status:** active", "- **Status:** blocked on the human").split(
        "## Tasks")[0]
    r = lint(str(write_register(tmp_path, {"part-1.md": p1})))
    assert "[no-tasks] ABC-0012/part-1.md" in r.stdout, r.stdout


def test_draft_part_standing_refused(tmp_path):
    text = sub(DRAFT, "### ABC-0040.2: Correct what is out of date\n\n- **Status:** queued",
               "### ABC-0040.2: Correct what is out of date\n\n- **Status:** standing")
    r = lint("--draft", write_draft(tmp_path, text))
    assert r.returncode == 1 and "[bad-status] ABC-0040.2" in r.stdout, r.stdout


def test_draft_standing_without_goals_refused(tmp_path):
    text = DRAFT + "\n## ABC-0042: Friction\n\n- **Status:** standing, weekly.\n"
    r = lint("--draft", write_draft(tmp_path, text))
    assert r.returncode == 1 and "[no-goals] ABC-0042" in r.stdout, r.stdout


def test_later_part_needs_no_task(tmp_path):
    p4 = "# ABC-0012.4: Later\n\n- **Status:** queued\n- **Done when:** later.\n"
    r = lint(str(write_register(tmp_path, {"part-4.md": p4})))
    assert r.returncode == 0, r.stdout


def test_standing_entry_exempt(tmp_path):
    state = ("# ABC-0013: Friction\n\n- **Goals:** keep friction visible.\n"
             "- **Status:** standing, looked at weekly.\n")
    reg = write_register(tmp_path)
    (reg / "ABC-0013").mkdir()
    (reg / "ABC-0013" / "state.md").write_text(state)
    r = lint(str(reg))
    assert r.returncode == 0, r.stdout


def test_old_and_closed_folders_not_read(tmp_path):
    reg = write_register(tmp_path)
    for name in ("old", "closed"):
        (reg / name / "ABC-0001").mkdir(parents=True)
        (reg / name / "ABC-0001" / "state.md").write_text("junk\n")
    assert lint(str(reg)).returncode == 0


def test_register_without_folders_still_old_form(tmp_path):
    reg = tmp_path / "r"
    reg.mkdir()
    r = lint(str(reg))
    assert r.returncode == 0 and "holds no entries" in r.stderr


# ---- draft form --------------------------------------------------------------------------

def test_example_draft_passes(tmp_path):
    r = lint("--draft", write_draft(tmp_path, draft_example()))
    assert r.returncode == 0, r.stdout + r.stderr


DRAFT = draft_example()


def d_state_drop(label):
    return re.sub(r"- \*\*%s:\*\*.*\n" % label, "", DRAFT, count=1)


DRAFT_CASES = {
    "no-goals-missing": ("no-goals", d_state_drop("Goals")),
    "no-goals-empty": ("no-goals", re.sub(r"- \*\*Goals:\*\*.*\n", "- **Goals:**\n", DRAFT,
                                           count=1)),
    "entry-no-done-when": ("no-done-when", sub(DRAFT, "- **Done when:** the document and context "
                                               "checks pass on the main branch, pushed to the "
                                               "forge.\n", "")),
    "part-no-done-when": ("no-done-when", sub(DRAFT, "- **Done when:** the link check reports "
                                              "nothing.\n", "")),
    "bad-status": ("bad-status", sub(DRAFT, "- **Status:** active\n- **Done when:** the document",
                                     "- **Status:** open\n- **Done when:** the document")),
    "missing-status": ("bad-status", sub(DRAFT, "- **Status:** active\n- **Done when:** the doc",
                                         "- **Done when:** the doc")),
    "part-bad-status": ("bad-status", sub(DRAFT, "### ABC-0040.2: Correct what is out of date\n\n"
                                          "- **Status:** queued", "### ABC-0040.2: Correct what is "
                                          "out of date\n\n- **Status:** soon")),
    "no-parts": ("no-parts", re.sub(r"### ABC-0041\.1.*", "", sub(
        DRAFT, "### ABC-0041.2: Switch the old runner off", "ABC-0041.2 Switch"), flags=re.S)),
    "current-no-task": ("no-tasks", sub(
        DRAFT, "- [ ] ABC-0040.1.1 Fix the links the check reports today. From ABC-0007, task 3.\n",
        "")),
    "next-no-task": ("no-tasks", sub(
        DRAFT, "- [ ] ABC-0040.2.1 Read each reference page against the decision records.\n", "")),
    "no-section": ("no-section", DRAFT.split("## ABC-0041:")[0]),
    "no-ids": ("no-order", "## Order\n\n### Now\n\nnothing yet\n"),
    "no-order-at-all": ("no-order", "# A draft\n\nWords.\n"),
}


@pytest.mark.parametrize("name", sorted(DRAFT_CASES))
def test_draft_rule_refused(tmp_path, name):
    kind, text = DRAFT_CASES[name]
    r = lint("--draft", write_draft(tmp_path, text))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "[%s]" % kind in r.stdout, r.stdout


def test_draft_findings_name_ids(tmp_path):
    r = lint("--draft", write_draft(tmp_path, DRAFT_CASES["no-section"][1]))
    assert "[no-section] ABC-0041: " in r.stdout
    assert "no goals, no done when and no parts" in r.stdout


def test_draft_standing_section_exempt(tmp_path):
    text = DRAFT + ("\n## ABC-0042: Friction\n\n- **Goals:** keep it visible.\n"
                    "- **Status:** standing, weekly.\n")
    assert lint("--draft", write_draft(tmp_path, text)).returncode == 0


def test_draft_missing_file(tmp_path):
    assert lint("--draft", str(tmp_path / "nope.md")).returncode == 1


def test_real_shaped_draft_refused(tmp_path):
    text = """# Register draft

## Order

**Now**

- ABC-0050: Fix the build
- ABC-0051: Tidy the documents

**Next**

- ABC-0052: Move the runner

**Later**

- ABC-0053: Retire the old tool
- ABC-0054: Review the backups

## ABC-0050: Fix the build

- **Goals:** the build is green on the main branch.
- **Status:** active
- **Done when:** the build is green for a week.

Parts:

1. Find the failing step
2. Fix it
3. Watch it for a week
"""
    r = lint("--draft", write_draft(tmp_path, text))
    assert r.returncode == 1
    for eid in ("ABC-0051", "ABC-0052", "ABC-0053", "ABC-0054"):
        assert "[no-section] %s:" % eid in r.stdout, r.stdout
    assert "[no-parts] ABC-0050:" in r.stdout
    assert r.stdout.count("[no-section]") == 4


# ---- the old lint does not see any of it ---------------------------------------------------

def test_main_branch_lint_passes_what_new_one_refuses(tmp_path):
    shown = subprocess.run(["git", "-C", str(ROOT), "show",
                            "origin/main:private_dot_local/bin/executable_register-lint"],
                           capture_output=True, text=True)
    if shown.returncode != 0:
        pytest.skip("origin/main is not available in this checkout")
    old = tmp_path / "old-register-lint"
    old.write_text(shown.stdout)
    if "--draft" in shown.stdout:
        pytest.skip("origin/main already has the new form")
    reg = write_register(tmp_path / "bad", {"state.md": re.sub(r"- \*\*Goals:\*\*.*\n", "",
                                                                  STATE)})
    before = subprocess.run([sys.executable, str(old), str(reg)], capture_output=True, text=True)
    assert before.returncode == 0, before.stdout + before.stderr
    assert lint(str(reg)).returncode == 1
    draft = write_draft(tmp_path, DRAFT_CASES["no-goals-missing"][1])
    d = subprocess.run([sys.executable, str(old), "--draft", draft], capture_output=True, text=True)
    assert d.returncode == 2 and "unrecognized arguments" in d.stderr
    print("old lint on bad folder register: exit", before.returncode, repr(before.stderr))
    print("old lint --draft: exit", d.returncode, repr(d.stderr.strip().splitlines()[-1]))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-s", *sys.argv[1:]]))
