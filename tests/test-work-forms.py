#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""test-work-forms.py -- the skill page `handing-over-work` and the list its tools read agree.

The list is home/dot_config/handing-over-work/forms.json. The page names each form's parts in a bullet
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
from source_dir import source_path  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIST = ROOT / source_path("dot_config/handing-over-work/forms.json")
PAGE = ROOT / source_path("dot_claude/skills/handing-over-work/SKILL.md")
AGENTS = ROOT / source_path("dot_claude/agents")
CHECKS = PAGE.parent / "references/checks.md"
# What each agent hands back: a form, and how many of its parts. The answer to a question is a
# report's first two parts.
HANDS_BACK = {
    "finder": ("report", 2), "researcher": ("report", 2), "builder": ("report", 4),
    "checker": ("review", 2), "critic": ("review", 2), "cold-reader": ("review", 2),
}
# The headings an agent hands back ahead of its form's parts.
EXTRA_HEADINGS = {"critic": ["Question", "Options"]}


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
    reach = '"%s:"' % names.get("reach")
    if '- An order to a `critic` has a line that starts %s.' % reach not in section:
        found.append("the page has no rule for a critic's order line %s" % reach)
    return found


def section_of(page, title):
    """The text under one heading of the page, each run of white space one space."""
    return " ".join(page.partition("## %s\n" % title)[2].split("\n## ", 1)[0].split())


def says(text, *words):
    """Whether one sentence, bullet or step of the text holds every word, in any case."""
    return any(all(w.lower() in piece.lower() for w in words)
               for piece in re.split(r"(?<=[.?!]) |(?<=[.?!]\*\*) |\n", text))


def critic_rule_problems(definition):
    """Which rules of the critic's own steps its definition no longer holds, not their wording."""
    found = []
    # A step is its numbered line and the indented lines under it.
    steps = [" ".join(t.split()) for t in re.findall(r"^\d+\. (.*(?:\n[ \t]+\S.*)*)", definition, re.M)]
    def step(*words):
        return next((i for i, t in enumerate(steps) if all(w in t.lower() for w in words)), None)
    question = step("question is the right one", "before you open the proposal")
    read, own, proposal = step("read first"), step("your own list"), step("open", "proposal", "compare")
    if question is None or read is None or not question < read:
        found.append("the question is not judged before the reading")
    for name, words in (("the human's own words", ("human's own words", "quote them whole")),
                        ("the reach", ("project", "machine", "service", "from the code", "mani.yaml",
                                       "not from the order")),
                        ("no list", ("neither list", "had none")),
                        ("each one marked", ("in the question", "left out", "with the reason")),
                        ("a later one", ("comes later", "only if the human said so")),
                        ("a narrow question", ("less than the human asked", "too narrow", "before anything else"))):
        if step(*words) is None:
            found.append("step 0 does not hold: %s" % name)
    if None in (read, own, proposal) or not read < own < proposal:
        found.append("the steps do not read, then list, then open the proposal")
    if read is not None and "don't open" not in steps[read].lower():
        found.append("the first reading does not keep the proposal shut")
    for name, words in (("the earlier words", ("decision records", "earlier")),
                        ("the strongest other", ("strongest", "other")),
                        ("what lasts", ("more data", "key")),
                        ("the citations", ("cites", "false"))):
        if step(*words) is None:
            found.append("no step for %s" % name)
    flat = "\n".join(definition.split("\n"))
    for name, words in (("the report lists the reach", ("**question**", "list from step 0", "reason")),
                        ("the verdict on the question", ("verdict", "only", '"right"', '"too narrow"')),
                        ("neither is open", ("neither", "open")),
                        ("what holds", ("holds", "beats every")),
                        ("settled and built", ("if it does", "build only")),
                        ("not settled is open", ("doesn't", "treat", "options as open")),
                        ("the verdict says so", ("say so", "verdict")),
                        ("the question with settled options", ("step 0", "settled options"))):
        if not says(flat, *words):
            found.append("the definition does not hold the rule: %s" % name)
    return found


def page_rule_problems(page, checks):
    """Which rules on an architecture choice and on the checks the skill's pages no longer hold."""
    found = []
    check = section_of(page, "Putting a decision to the human")
    once = section_of(page, "One check for each thing")
    subagent = section_of(page, "Giving work to a subagent")
    rules = [(check, "a critic reads a choice first", ("architecture choice", "critic", "options: open")),
             (check, "the cold-reader after it", ("cold-reader", "after that")),
             (check, "the strongest other is named", ("strongest other", "against")),
             (check, "a chat message too", ("chat message", "too")),
             (check, "an unread view says so", ("asks for your view", "first thought")),
             (check, "a changed option is a new design", ("another option", "new design", "fresh `critic`")),
             (check, "once more counts one recommendation", ("once more, then stop", "one recommendation")),
             (check, "a second change goes back", ("second time", "isn't ready")),
             (check, "with both reports", ("whoever ordered", "both reports")),
             (once, "the review of a choice", ("choice between architectures", "decision record")),
             (once, "a message with a choice", ("message", "architecture choice", "cold-reader")),
             (check, "a scope fault widens the page or is said", ("too small", "widen the page", "message to the human")),
             (check, "a line for another session isn't enough", ("another session", "isn't enough")),
             (check, "not covered too", ("same holds", "not covered")),
             (check, "the reach before the options", ("before you draw options", "each project", "record")),
             (check, "a page that covers fewer says so", ("covers fewer", "first lines", "left out")),
             (check, "the head of a page", ("head of a page", "**Reaches:**")),
             (subagent, "what a critic's Reaches line names", ("names each project", "left out", "reason"))]
    for text, name, words in rules:
        if not says(text, *words):
            found.append("the skill does not hold the rule: %s" % name)
    meaning = next((t for t in re.split(r"(?<=\.) ", check) if "means:" in t and "rchitecture choice" in t), "")
    for area in ("data", "keys", "secrets", "reach", "depends", "deployed", "backed up", "restored"):
        if area not in meaning:
            found.append("the meaning of an architecture choice does not name %r" % area)
    if "`references/goals-and-reviews.md`" not in check:
        found.append("the skill does not point at references/goals-and-reviews.md")
    if "`references/checks.md`" not in section_of(page, "Automated checks"):
        found.append("the skill does not point at references/checks.md")
    tools = " ".join(checks.split())
    for name, words in (("see a check fail", ("see", "check fail once")),
                        ("when a check runs", ("60 seconds", "commit")),
                        ("the handoff", ("fleet-canonicals stage", "refuses")),
                        ("the register", ("register-lint", "refuses")),
                        ("the dispatch", ("claude-dispatch-hook", "done when")),
                        ("the critic's order", ("refuses", "critic", "options:")),
                        ("an open order", ("open", "both lists")),
                        ("a settled order", ("settled by", "record", "file name")),
                        ("an order's reach", ("refuses", "critic", "reaches:"))):
        if not says(tools, *words):
            found.append("references/checks.md does not hold: %s" % name)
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
        for key in ("line", "open", "settled", "reach"):
            data = copy.deepcopy(self.data)
            data["critic_order"][key] = "Other"
            self.assertTrue(critic_problems(data, self.page, definition), key)
        for index in (0, 1):
            data = copy.deepcopy(self.data)
            data["critic_order"]["lists"][index] = "Other"
            self.assertTrue(critic_problems(data, self.page, definition), index)

    def test_the_rules_of_the_critics_steps(self):
        definition = (AGENTS / "critic.md").read_text(encoding="utf-8")
        self.assertEqual(critic_rule_problems(definition), [])
        for words in ("Read first", "Don't open the proposal", "strongest", "more data", "beats", "verdict",
                      "right one", "own words", "mani.yaml", "had none", "settled options too",
                      "before you open the proposal", "quote them whole", "not from the order", "left out",
                      "comes later", "too narrow", "before anything else", "list from step 0",
                      'only "right"'):
            self.assertTrue(critic_rule_problems(definition.replace(words, "x")), words)
        swapped = re.sub(r"^1\. ", "8. ", definition, flags=re.M)
        lines = swapped.split("\n")
        first = next(i for i, t in enumerate(lines) if t.startswith("8. "))
        last = next(i for i, t in enumerate(lines) if t.startswith("7. "))
        lines.insert(last, lines.pop(first))
        self.assertTrue(critic_rule_problems("\n".join(lines)), "reading after the proposal")

    def test_the_rules_of_the_skills_pages(self):
        checks = CHECKS.read_text(encoding="utf-8")
        self.assertEqual(page_rule_problems(self.page, checks), [])
        for words in ("Options: open", "strongest other", "new design", "one recommendation", "both reports",
                      "choice between architectures", "secrets", "`references/checks.md`",
                      "widen the page", "isn't enough", "not covered", "Before you draw options", "covers fewer",
                      "**Reaches:**", "names each project", "`references/goals-and-reviews.md`"):
            page = self.page.replace(words, "x")
            self.assertNotEqual(page, self.page, words)
            self.assertTrue(page_rule_problems(page, checks), words)
        for words in ("check fail once", "claude-dispatch-hook", "both lists", "file name"):
            broken = checks.replace(words, "x")
            self.assertNotEqual(broken, checks, words)
            self.assertTrue(page_rule_problems(self.page, broken), words)
        self.assertTrue(page_rule_problems(self.page, ""))

    def test_the_critics_report_opens_with_the_question(self):
        text = (AGENTS / "critic.md").read_text(encoding="utf-8")
        swapped = re.sub(r"^(- \*\*Question\*\*: .*\n)(- \*\*Options\*\*: .*\n)", r"\2\1", text, flags=re.M)
        self.assertNotEqual(swapped, text)
        self.assertEqual(len(agent_problems(self.data, "critic", swapped)), 1)

    def test_each_agent_asks_for_its_form(self):
        self.assertEqual({p.stem for p in AGENTS.glob("*.md")}, set(HANDS_BACK))
        for name in HANDS_BACK:
            text = (AGENTS / (name + ".md")).read_text(encoding="utf-8")
            self.assertEqual(agent_problems(self.data, name, text), [])
            self.assertEqual(len(agent_problems(self.data, name, text.replace("- **", "- **Old ", 1))), 1)
            self.assertEqual(len(agent_problems(self.data, name, text.replace("\nmodel: ", "\nm: "))), 1)


if __name__ == "__main__":
    sys.exit(unittest.main())
