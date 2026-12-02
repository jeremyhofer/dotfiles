#!/usr/bin/env bash
# Test: `kb rename <A> <C>` renames the file + `name` and rewrites EVERY inbound forward
# edge A->C across the KB (no dangling), and `kb retire <A>` sets status:retired and
# removes inbound edges, reporting affected files. Both keep the KB lint-clean and
# regenerate the index. Run: `bash tests/test-kb-rename.sh`.
set -eu
# macOS sets TMPDIR WITH a trailing slash, so a naive "$_TMP/x.XXXXXX" yields a
# path containing "//". Harmless for file I/O and fatal the moment such a path is compared
# textually against one a tool reports back normalized. Strip it once, here.
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
KB="$here/../private_dot_local/bin/executable_kb"
[ -f "$KB" ] || { echo "FAIL: base does not ship kb"; exit 1; }
kb() { python3 "$KB" "$@"; }

# --- rename ---
d=$(mktemp -d "$_TMP/kb.XXXXXX"); trap 'rm -rf "$d"' EXIT
mk() { KB_ROOT="$d" KB_DATE=2026-07-15 kb new context "$1" >/dev/null; }
mk a; mk b
KB_ROOT="$d" kb link a --depends-on b

KB_ROOT="$d" kb rename b bee || { echo "FAIL: rename errored"; exit 1; }
[ -f "$d/context/bee.md" ] || { echo "FAIL: file not renamed to bee.md"; exit 1; }
[ -f "$d/context/b.md" ]   && { echo "FAIL: old file b.md still present"; exit 1; }
grep -q '^name: bee$' "$d/context/bee.md" || { echo "FAIL: name field not updated to bee"; exit 1; }
grep -q '^depends-on: \[bee\]' "$d/context/a.md" || { echo "FAIL: inbound edge not rewritten to bee"; exit 1; }
KB_ROOT="$d" kb lint >/dev/null 2>&1 || { echo "FAIL: KB should lint clean after rename"; exit 1; }
echo "ok:   rename moves file, updates name, rewrites inbound edges, lint clean"

# rename regenerates the index (backlinks now reference bee, not b)
grep -q '^## bee$' "$d/index/backlinks.md" || { echo "FAIL: index not regenerated for bee"; exit 1; }
grep -q '^## b$'   "$d/index/backlinks.md" && { echo "FAIL: stale backlink for old name b"; exit 1; }
echo "ok:   rename regenerates the index"

# rename onto an existing name -> refused
mk c
KB_ROOT="$d" kb rename c bee >/dev/null 2>&1 && rc=0 || rc=$?
[ "${rc:-0}" -ne 0 ] || { echo "FAIL: rename onto existing name should fail"; exit 1; }
# missing source -> refused
KB_ROOT="$d" kb rename ghost x >/dev/null 2>&1 && rc=0 || rc=$?
[ "${rc:-0}" -ne 0 ] || { echo "FAIL: rename of missing source should fail"; exit 1; }
echo "ok:   rename guards collisions and missing source"

# --- retire ---
d2=$(mktemp -d "$_TMP/kb.XXXXXX"); trap 'rm -rf "$d" "$d2"' EXIT
mk2() { KB_ROOT="$d2" KB_DATE=2026-07-15 kb new context "$1" >/dev/null; }
mk2 a; mk2 b
KB_ROOT="$d2" kb link a --depends-on b

KB_ROOT="$d2" kb retire b 2>"$d2/report" || { echo "FAIL: retire errored"; exit 1; }
grep -q '^status: retired$' "$d2/context/b.md" || { echo "FAIL: status not set to retired"; exit 1; }
grep -q '^depends-on: \[\]$' "$d2/context/a.md" || { echo "FAIL: inbound edge to retired record not removed"; exit 1; }
KB_ROOT="$d2" kb lint >/dev/null 2>&1 || { echo "FAIL: KB should lint clean after retire"; exit 1; }
echo "ok:   retire sets status, removes inbound edges, lint clean"

# retire reports the affected file (a) on stderr
grep -q 'a\.md' "$d2/report" || { echo "FAIL: retire did not report the affected file on stderr"; exit 1; }
echo "ok:   retire reports affected files"

# missing source -> refused
KB_ROOT="$d2" kb retire ghost >/dev/null 2>&1 && rc=0 || rc=$?
[ "${rc:-0}" -ne 0 ] || { echo "FAIL: retire of missing source should fail"; exit 1; }
echo "ok:   retire guards missing source"

# Rename rewrites only the records that MENTION the old name as a word. A record that merely holds
# a longer word starting with it is left byte-for-byte alone, padded list and all: rewriting it would
# normalize its frontmatter for no reason, and the commit would show an edit nobody made.
d3=$(mktemp -d "$_TMP/kb.XXXXXX"); trap 'rm -rf "$d" "$d2" "$d3"' EXIT
mk3() { KB_ROOT="$d3" KB_DATE=2026-07-15 kb new context "$1" >/dev/null; }
mk3 a; mk3 other; mk3 edgy
sed 's/^related:.*/related: [ q ,  r ]/' "$d3/context/other.md" > "$d3/o.t" && mv "$d3/o.t" "$d3/context/other.md"
printf 'aardvark\n' >> "$d3/context/other.md"
sed 's/^related:.*/related: [ a ,  r ]/' "$d3/context/edgy.md" > "$d3/e.t" && mv "$d3/e.t" "$d3/context/edgy.md"
KB_ROOT="$d3" kb rename a bee >/dev/null || { echo "FAIL: rename a bee errored"; exit 1; }
grep -qx 'related: \[ q ,  r \]' "$d3/context/other.md" || { echo "FAIL: a record holding only the word 'aardvark' was rewritten"; exit 1; }
grep -qx 'related: \[bee, r\]' "$d3/context/edgy.md" || { echo "FAIL: a padded edge list was not rewritten to 'bee, r'"; exit 1; }
echo "ok:   rename leaves a record that only holds a longer word alone, and rewrites a padded list"

echo "PASS"
