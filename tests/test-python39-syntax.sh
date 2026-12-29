#!/bin/sh
# Test: every Python tool this repository deploys loads on Python 3.9, the python3 that macOS's
# command-line tools ship and that a hook may meet first on PATH (a GUI git client, an IDE, launchd).
# A tool that fails to load there fails every commit whose hook calls it, in every repository. The
# same holds for tests/apply-suites.py, which chezmoi's apply hooks run with the python3 on PATH, and for
# setup/overlay-doctor, which an apply's checks run, setup/skill-page-check, which it loads,
# and setup/external-pins, which every apply runs.
#
# The checking is `python39-lint` (private_dot_local/bin/executable_python39-lint), the tool any
# repository's hook can call; its header lists what it refuses and why, and tests/test-python39-lint.py
# holds each check. tests/small_env.py is checked too: it starts every suite. This test selects which of this repository's files to hand it.
#
# PY39_FILES overrides the files checked, so a known-bad copy can be run to see the test fail.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
command -v python3 >/dev/null 2>&1 || { echo "test: python3 is required" >&2; exit 1; }

if [ -n "${PY39_FILES:-}" ]; then
  files=$PY39_FILES
else
  # Both shebangs: a tool that must not resolve python3 through PATH names /usr/bin/python3.
  files=$(grep -lE '^#!/usr/bin/(env )?python3' "$here"/private_dot_local/bin/executable_* 2>/dev/null || true)
  files="$files $here/tests/apply-suites.py $here/tests/seed-uv-cache.py $here/tests/small_env.py $here/setup/overlay-doctor $here/setup/skill-page-check $here/setup/external-pins"
fi
[ -n "$files" ] || { echo "FAIL: no Python tools found to check" >&2; exit 1; }

# shellcheck disable=SC2086 # file names carry no spaces
python3 -I "$here/private_dot_local/bin/executable_python39-lint" $files
echo PASS
