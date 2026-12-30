#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The claudeWorktrees data flag has one reader: no template other than the partial
home/.chezmoitemplates/worktrunk.worktree-dir (and the config template, which declares it) reads it, so
the mapping from the flag to a directory exists once. tests/test-wt-config-gen.sh holds what the
partial renders; this search is apart from it because it reads every template in the source,
wherever one is, so any change to the tree re-runs it.

Run: python3 tests/apply-suites.py run claude-worktrees-flag-readers
"""
import re
import subprocess
import unittest
from pathlib import Path
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
READ = re.compile(rb'\.claudeWorktrees|"claudeWorktrees"')
READERS = [source_path(".chezmoi.toml.tmpl"), source_path(".chezmoitemplates/worktrunk.worktree-dir")]


class FlagReaders(unittest.TestCase):
    def test_only_the_partial_reads_the_flag_and_the_config_template_declares_it(self):
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
                                 "--exclude-standard", "--", "*.tmpl", source_path(".chezmoitemplates/*")],
                                capture_output=True, check=True).stdout.decode().split("\0")
        found = sorted({rel for rel in listed
                        if rel and (ROOT / rel).is_file() and READ.search((ROOT / rel).read_bytes())})
        self.assertEqual(found, READERS)


if __name__ == "__main__":
    unittest.main()
