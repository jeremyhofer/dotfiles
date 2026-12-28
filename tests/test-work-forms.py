#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""test-work-forms.py -- the skill page `handing-over-work` and the list its tools read agree.

The list is dot_config/handing-over-work/forms.json. The page names each form's parts in a bullet
("- **Order**, to ...: Why, Done when, ...") and defines each part in another ("- **Why**: ..."). The
decision form's parts are defined in the section that says how to put a decision to the human.
A part renamed in one of the two only would have a tool refuse a text that follows the page. The
comparison is also run on altered copies of both, which must fail: a comparison that passes
everything would pass here too.

Run: python3 tests/apply-suites.py run suite-work-forms
"""
import copy
import json
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIST = ROOT / "dot_config/handing-over-work/forms.json"
PAGE = ROOT / "dot_claude/skills/handing-over-work/SKILL.md"
AGENTS = ROOT / "dot_claude/agents"
# What each agent hands back: a form, and how many of its parts. The answer to a question is a
# report's first two parts.
HANDS_BACK = {
    "finder": ("report", 2), "researcher": ("report", 2), "builder": ("report", 4),
    "checker": ("review", 2), "critic": ("review", 2), "cold-reader": ("review", 2),
}
# The headings an agent hands back ahead of its form's parts.
EXTRA_HEADINGS = {"critic": ["Options"]}


def problems(data, page):
    """Every difference between the list and the page, as lines of text."""
    found = []
    section, decision = (page.partition("## %s\n" % title)[2].split("\n## ", 1)[0]
                         for title in ("The six forms", "Putting a decision to the human"))
    bullets = dict(re.findall(r"^- \*\*([^*]+)\*\*([^\n]*)$", section + "\n" + decision, re.M))
    named = []
    for form, spec in data["forms"].items():
        named.extend(spec["parts"])
        text = bullets.pop(form.capitalize(), None)
        if text is None:
            found.append("the page has no bullet for the form %r" % form)
            continue
        parts = text.split(": ", 1)[1].split(". ", 1)[0].rstrip(".").split(", ")
        if parts != spec["parts"]:
            found.append("%s: the page has %r, the list %r" % (form, parts, spec["parts"]))
    for part in sorted(set(named) - set(bullets)):
        found.append("the page does not define the part %r" % part)
    for extra in sorted(set(bullets) - set(named)):
        found.append("the page defines %r, which no form has" % extra)
    for where, part in data["required"].items():
        if part not in named:
            found.append("required.%s names %r, which no form has" % (where, part))
    role = data["roles"]["handoff_next"]
    if role not in data["forms"]["handoff"]["parts"]:
        found.append("roles.handoff_next names %r, which the handoff form does not have" % role)
    limit = "%d lines at most" % data["forms"]["handoff"]["max_lines"]
    if limit not in section:
        found.append("the page does not say %r" % limit)
    return found


def critic_problems(data, page, definition):
    """What differs between the names of a critic's order in the list, the page and the definition."""
    names = data.get("critic_order", {})
    want = [names.get("line", "") + ":", names.get("open"), names.get("settled")] + names.get("lists", [])
    section = page.partition("## Giving work to a subagent\n")[2].split("\n## ", 1)[0]
    rule = re.search(r"^- An order to a `critic`.*(?:\n  .*)*", section, re.M)
    quoted = re.findall(r'"([^"]+)"', " ".join(rule.group(0).split())) if rule else []
    found = [] if quoted == want else ["the page's rule quotes %r, the list has %r" % (quoted, want)]
    words = " ".join(definition.split())
    for value in want[1:3]:
        if '"%s %s' % (want[0], value) not in words:
            found.append("the critic's definition does not name %r" % ("%s %s" % (want[0], value)))
    if '"%s"' % (names.get("lists") or [""])[0] not in words:
        found.append("the critic's definition does not name the first list")
    return found


def agent_problems(data, name, text):
    """What is wrong with one agent's file: the parts it asks for, or its own model."""
    form, count = HANDS_BACK[name]
    asked = re.findall(r"^- \*\*([^*]+)\*\*: ", text, re.M)
    want = EXTRA_HEADINGS.get(name, []) + data["forms"][form]["parts"][:count]
    found = [] if asked == want else ["%s: asks for %r, the list has %r" % (name, asked, want)]
    if not re.search(r"^model: (haiku|sonnet|opus)$", text.split("\n---\n", 1)[0], re.M):
        found.append("%s: its definition names no model" % name)
    return found


class WorkForms(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(LIST.read_text(encoding="utf-8"))
        self.page = PAGE.read_text(encoding="utf-8")

    def test_page_and_list_agree(self):
        self.assertEqual(problems(self.data, self.page), [])

    def test_a_part_renamed_in_the_list_is_found(self):
        for form in self.data["forms"]:
            data = copy.deepcopy(self.data)
            data["forms"][form]["parts"][0] = "Other"
            self.assertTrue(problems(data, self.page), form)

    def test_parts_in_another_order_are_found(self):
        self.data["forms"]["review"]["parts"].reverse()
        self.assertEqual(len(problems(self.data, self.page)), 1)

    def test_a_definition_removed_from_the_page_is_found(self):
        page = re.sub(r"^- \*\*Proof\*\*.*\n", "", self.page, flags=re.M)
        self.assertNotEqual(page, self.page)
        self.assertEqual(problems(self.data, page), ["the page does not define the part 'Proof'"])

    def test_a_decision_part_left_undefined_is_found(self):
        page = re.sub(r"^- \*\*Take first\*\*.*\n", "", self.page, flags=re.M)
        self.assertNotEqual(page, self.page)
        self.assertEqual(problems(self.data, page), ["the page does not define the part 'Take first'"])

    def test_the_description_counts_the_forms_and_fires_on_a_decision(self):
        description = re.search(r"^description: (.*)$", self.page, re.M).group(1)
        self.assertEqual(len(self.data["forms"]), 6)
        for words in ("six forms", "decision", "asking the human to decide"):
            self.assertIn(words, description)

    def test_a_required_part_that_no_form_has_is_found(self):
        self.data["required"]["dispatch"] = "Goal"
        self.assertEqual(problems(self.data, self.page), ["required.dispatch names 'Goal', which no form has"])

    def test_a_role_that_names_a_part_the_form_lacks_is_found(self):
        self.data["roles"]["handoff_next"] = "Next move"
        self.assertEqual(problems(self.data, self.page),
                         ["roles.handoff_next names 'Next move', which the handoff form does not have"])

    def test_another_length_is_found(self):
        self.data["forms"]["handoff"]["max_lines"] = 50
        self.assertEqual(len(problems(self.data, self.page)), 1)

    def test_the_names_of_a_critics_order_agree(self):
        definition = (AGENTS / "critic.md").read_text(encoding="utf-8")
        self.assertEqual(critic_problems(self.data, self.page, definition), [])
        for key in ("line", "open", "settled"):
            data = copy.deepcopy(self.data)
            data["critic_order"][key] = "Other"
            self.assertTrue(critic_problems(data, self.page, definition), key)
        for index in (0, 1):
            data = copy.deepcopy(self.data)
            data["critic_order"]["lists"][index] = "Other"
            self.assertTrue(critic_problems(data, self.page, definition), index)

    def test_each_agent_asks_for_its_form(self):
        self.assertEqual({p.stem for p in AGENTS.glob("*.md")}, set(HANDS_BACK))
        for name in HANDS_BACK:
            text = (AGENTS / (name + ".md")).read_text(encoding="utf-8")
            self.assertEqual(agent_problems(self.data, name, text), [])
            self.assertEqual(len(agent_problems(self.data, name, text.replace("- **", "- **Old ", 1))), 1)
            self.assertEqual(len(agent_problems(self.data, name, text.replace("\nmodel: ", "\nm: "))), 1)


if __name__ == "__main__":
    sys.exit(unittest.main())
