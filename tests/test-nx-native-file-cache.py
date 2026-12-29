#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The installed Nx still reads NX_SKIP_NATIVE_FILE_CACHE.

Run: python3 tests/apply-suites.py run suite-nx-native-file-cache
 or: uv run --script tests/test-nx-native-file-cache.py

wt-bootstrap and the base's Claude settings set the variable, so that Nx leaves no copy of its
compiled file in /tmp/.nx. Nx does not list the variable among the ones it publishes, so a new
version may drop it without a word. This suite fails then.

It judges by behavior. A child node process loads Nx's native part through Nx's own loader, with the
variable and without it, and the suite looks for the copy. The loader's choice of copy directory is
replaced by a folder of the case, for two reasons. The default is /tmp/.nx, which a test must not
write. A configured directory is refused inside a sandbox, where / reads as another user's. Which
file is loaded, and whether a copy is made, stays the loader's own code. The child also names a
folder of the case in NX_NATIVE_FILE_CACHE_DIRECTORY, so a loader that no longer asks the replaced
function writes there or nowhere, and the case without the variable fails.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOADER = ROOT / "node_modules/nx/dist/src/native/index.js"
NAME = "NX_SKIP_NATIVE_FILE_CACHE"

# argv: the loader, the copy directory. Prints each compiled file the process has loaded.
CHILD = """
const path = require('node:path');
const [loader, copies] = process.argv.slice(1);
const location = require(path.join(path.dirname(loader), 'native-file-cache-location.js'));
if (typeof location.ensureSecureNativeFileCacheLocation !== 'function') {
  throw new Error('Nx no longer has ensureSecureNativeFileCacheLocation: update this suite');
}
location.ensureSecureNativeFileCacheLocation = () => copies;
require(loader);
for (const file of process.report.getReport().sharedObjects) {
  if (file.endsWith('.node')) console.log(file);
}
"""


class NativeFileCache(unittest.TestCase):
    def setUp(self):
        if not LOADER.is_file():
            self.fail(f"Nx is not installed ({LOADER} is missing): run `npm ci --no-audit` in {ROOT}")
        self.node = shutil.which("node")
        if not self.node:
            self.fail("node is not on PATH")
        scratch = tempfile.TemporaryDirectory(prefix="nx-native-")
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.copies = self.tmp / "copies"
        self.copies.mkdir(mode=0o700)

    def load(self, value):
        """Load the native part with the variable set to `value` (None: unset). Returns what the
        process loaded, and the names in the copy directory."""
        env = {
            "PATH": os.environ["PATH"], "HOME": str(self.tmp), "TMPDIR": str(self.tmp),
            "NX_NATIVE_FILE_CACHE_DIRECTORY": str(self.copies),
        }
        if value is not None:
            env[NAME] = value
        p = subprocess.run([self.node, "-e", CHILD, str(LOADER), str(self.copies)],
                           cwd=self.tmp, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.splitlines(), sorted(f.name for f in self.copies.iterdir())

    def test_without_the_variable_nx_loads_a_copy(self):
        # The control: without it, a loader that never copies would pass the next case.
        loaded, copies = self.load(None)
        self.assertEqual(len(copies), 1, copies)
        self.assertEqual(loaded, [str(self.copies / copies[0])])

    def test_with_the_variable_nx_makes_no_copy(self):
        loaded, copies = self.load("true")
        self.assertEqual(copies, [], f"this Nx no longer reads {NAME}: find what replaced it")
        self.assertEqual(len(loaded), 1, loaded)
        self.assertTrue(loaded[0].startswith(str(ROOT / "node_modules") + os.sep), loaded)


if __name__ == "__main__":
    unittest.main()
