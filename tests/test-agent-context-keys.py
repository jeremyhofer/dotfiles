#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""test-agent-context-keys.py -- which agent definitions load no CLAUDE.md file.

The frontmatter key `omitClaudeMd: true` makes Claude Code start a subagent without the user's,
the project's and the local CLAUDE.md. `cold-reader` must hold it: its job is a read with no
context but the files it is given, and it holds the Read tool alone. No other agent may hold it.
`researcher` and `finder` hold Bash, and `researcher` searches the web. The user's CLAUDE.md
holds the rules on private content and on searches, so without it neither agent would hold them.

The check also runs on altered copies of the definitions, which must fail: a check that passes
everything would pass here too.

Run: python3 tests/apply-suites.py run suite-agent-context-keys
"""
import pathlib
import shutil
import tempfile
import unittest
from source_dir import source_path  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENTS = ROOT / source_path("dot_claude/agents")
KEY = "omitClaudeMd"
# The agents that must hold the key. Every other agent must not.
HOLDERS = {"cold-reader"}


def frontmatter(text):
    """The `key: value` pairs between the opening `---` line and the next, as strings."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    pairs = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return pairs
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            pairs[key.strip()] = value.strip()
    return None


def problems(agents):
    """Every agent definition under AGENTS that holds the key wrongly or lacks it, as lines."""
    found = []
    names = set()
    for path in sorted(agents.glob("*.md")):
        name = path.stem
        names.add(name)
        pairs = frontmatter(path.read_text())
        if pairs is None:
            found.append(f"{path.name}: no frontmatter between two '---' lines")
            continue
        value = pairs.get(KEY)
        if name in HOLDERS and value != "true":
            found.append(f"{path.name}: {KEY} must be `true`, is {value!r}")
        elif name not in HOLDERS and value is not None:
            found.append(f"{path.name}: holds {KEY} ({value!r}); only {sorted(HOLDERS)} may")
    for name in sorted(HOLDERS - names):
        found.append(f"{name}.md: missing, but it must hold {KEY}")
    return found


class AgentContextKeys(unittest.TestCase):
    def test_shipped_definitions(self):
        self.assertEqual(problems(AGENTS), [])

    def altered(self, name, edit):
        """The check's lines on a copy of the definitions where EDIT changed NAME's text."""
        with tempfile.TemporaryDirectory() as tmp:
            copy = pathlib.Path(tmp) / "agents"
            shutil.copytree(AGENTS, copy)
            path = copy / f"{name}.md"
            path.write_text(edit(path.read_text()))
            return problems(copy)

    def test_holder_without_key_fails(self):
        drop = lambda t: "".join(l for l in t.splitlines(True) if not l.startswith(f"{KEY}:"))
        self.assertTrue(self.altered("cold-reader", drop))

    def test_holder_with_false_fails(self):
        self.assertTrue(self.altered("cold-reader", lambda t: t.replace(f"{KEY}: true", f"{KEY}: false")))

    def test_other_agents_with_key_fail(self):
        add = lambda t: t.replace("\n---\n", f"\n{KEY}: true\n---\n", 1)
        for name in ("researcher", "finder"):
            with self.subTest(name):
                self.assertTrue(self.altered(name, add))


if __name__ == "__main__":
    unittest.main()
