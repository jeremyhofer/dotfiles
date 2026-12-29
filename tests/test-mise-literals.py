#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""What tests/test-mise-path.py holds that needs the whole source, so any change to the tree re-runs
this and not that suite:

* The shim directory and the key file name are each written once in the source: no template carries
  either literal.
* The root .chezmoiignore is the source's only ignore file. test-mise-path.py gives chezmoi the files
  it declares and no others; a second ignore file would decide what deploys without reaching it.

Run: python3 tests/apply-suites.py run mise-literals
"""
import subprocess
import unittest
from pathlib import Path
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def listed() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert out, "git listed nothing, so this check would see nothing"
    return out


class WholeSource(unittest.TestCase):
    def test_no_template_repeats_either_literal(self):
        """One value, one place: the literals live in .chezmoidata.yaml only, so each consumer
        renders from it rather than holding a copy."""
        offenders = []
        for rel in listed():
            if rel == source_path(".chezmoidata.yaml") or rel.startswith(("tests/", "docs/")) or rel.endswith(".md"):
                continue
            p = ROOT / rel
            if not p.is_file() or p.is_symlink():
                continue
            try:
                text = p.read_text()
            except UnicodeDecodeError:
                continue
            if "mise/shims" in text or "sops-age-key.txt" in text:
                offenders.append(rel)
        self.assertFalse(offenders, f"the shim directory or key file written outside the data: {offenders}")

    def test_the_root_ignore_file_is_the_only_one(self):
        found = [rel for rel in listed() if Path(rel).name in (".chezmoiignore", ".chezmoiignore.tmpl")]
        self.assertEqual(found, [source_path(".chezmoiignore")])


if __name__ == "__main__":
    unittest.main()
