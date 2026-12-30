#!/bin/sh
# Test: every Python tool this repository deploys loads on Python 3.9, the python3 that macOS's
# command-line tools ship and that a hook may meet first on PATH (a GUI git client, an IDE, launchd).
# A tool that fails to load there fails every commit whose hook calls it, in every repository. The
# same holds for tests/apply-suites.py, which chezmoi's apply hooks run with the python3 on PATH, and for
# setup/overlay-doctor, which an apply's checks run, setup/skill-page-check, which it loads,
# setup/external-pins, which every apply runs, and setup/go-back, which a Mac's own python3 may run.
#
# The checking is `python39-lint` (home/private_dot_local/bin/executable_python39-lint), the tool any
# repository's hook can call; its header lists what it refuses and why, and tests/test-python39-lint.py
# holds each check, and what this script hands over. tests/small_env.py is checked too: it starts every
# suite. So is tests/source_dir.py, which shell suites run with the python3 on PATH. This script selects
# which of this repository's files to hand the tool:
#   - each file below a folder that chezmoi deploys (`dot_*`, `private_*`) that is named *.py or whose
#     first line asks for the machine's python3. One that `uv run --script` starts brings its own Python;
#   - no template: chezmoi has not rendered it, so it need not parse. The one Python template only
#     includes tests/apply-suites.py, which is checked here;
#   - the files outside those folders that an apply runs, named below.
#
# PY39_FILES overrides the files checked, so a known-bad copy can be run to see the test fail.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
SCRIPTS_DIR=$(python3 "$(dirname "$0")/source_dir.py" scripts)
command -v python3 >/dev/null 2>&1 || { echo "test: python3 is required" >&2; exit 1; }
lint=$here/${SOURCE_DIR}private_dot_local/bin/executable_python39-lint

# The named exceptions: helpers that import tomllib as they load. The case script that starts each one
# first asks python3 for its version, and reports SKIPPED below 3.11 (test-seam-probe-overlap.py,
# test-seam-probe-deny-missing.py). An exception covers that one import: any other finding fails, and
# so does an exception whose file no longer needs it.
suite=${SOURCE_DIR}private_dot_local/share/seam-probe/suites/shared-repo-seats
except="$suite/overlap.py $suite/denymissing.py"

if [ -n "${PY39_FILES:-}" ]; then
  files=$PY39_FILES
else
  # Both shebangs: a tool that must not resolve python3 through PATH names /usr/bin/python3.
  # Each `case` pattern below opens with "(": bash 3.2, the Mac's sh, else ends $( ) at its ")".
  files=$(find "$here"/${SOURCE_DIR}dot_* "$here"/${SOURCE_DIR}private_* "$here"/${SCRIPTS_DIR} -name __pycache__ -prune -o -type f ! -name '*.tmpl' -print 2>/dev/null |
    while IFS= read -r f; do
      first=$(head -n 1 "$f" 2>/dev/null | LC_ALL=C tr -d '\000')
      case $first in
        ('#!/usr/bin/python3'*|'#!/usr/bin/env python3'*) ;;
        ('#!'*) continue ;;
        (*) case $f in (*.py) ;; (*) continue ;; esac ;;
      esac
      case " $except " in (*" ${f#"$here"/} "*) ;; (*) printf '%s\n' "$f" ;; esac
    done)
  [ -n "$files" ] || { echo "FAIL: no Python tools found to check" >&2; exit 1; }
  files="$files $here/tests/apply-suites.py $here/tests/seed-uv-cache.py $here/tests/small_env.py $here/tests/source_dir.py $here/setup/overlay-doctor $here/setup/skill-page-check $here/setup/external-pins $here/setup/go-back"
  for f in $except; do
    out=$(python3 -I "$lint" "$here/$f" 2>&1) || true
    # Two lines: the import, then the count.
    case $out in
      *"import of \`tomllib\`"*"1 file(s) checked, 1 problem(s)") ;;
      *) echo "FAIL: $f is a named exception for its import of tomllib alone, but the check reads:" >&2
         printf '%s\n' "$out" >&2
         exit 1 ;;
    esac
  done
fi

# shellcheck disable=SC2086 # file names carry no spaces
python3 -I "$lint" $files
echo PASS
