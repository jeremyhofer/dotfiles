#!/bin/sh
# Test: `portability-lint` flags GNU-only shell spellings and, just as importantly, does NOT
# flag correct code.
#
# THE ASSERTIONS THAT MATTER MOST ARE THE NEGATIVE ONES. A linter is only used if it is
# trusted, and it stops being trusted the first time it rejects the right answer. Two
# false-positive classes were found by running the tool against real repos BEFORE shipping
# it, and both are pinned here:
#   - the flag-run bug: `$(date +%Y%m%d) ... $(cut -d' ' ...)` matched date-d, because the
#     pattern let `date` reach across the line into cut's unrelated -d.
#   - the multi-line two-spelling idiom: a GNU attempt on one line with the BSD `date -j -f`
#     fallback in a loop below it is CORRECT code, and was flagged when only the matching
#     line was searched for a counterpart.
#
# Run: `sh tests/test-portability-lint.sh`
#
# portability-lint: disable-file
#
# This file is FULL of deliberately-bad spellings -- they are the fixtures. Note the fix is
# the file-level escape hatch and NOT teaching the linter to skip heredoc bodies: heredocs
# elsewhere in this repo carry code that really does execute (the git hooks written by the
# run_onchange installer), and skipping them would blind the check to exactly that case.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
LINT="$here/../${SOURCE_DIR}private_dot_local/bin/executable_portability-lint"
[ -f "$LINT" ] || { echo "FAIL: base does not ship portability-lint"; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "SKIP: python3 not available"; exit 0; }
lint() { python3 "$LINT" "$@"; }

t=${TMPDIR:-/tmp}; t=${t%/}
d=$(mktemp -d "$t/pl.XXXXXX"); trap 'rm -rf "$d"' EXIT

# ---------- every rule fires, one finding each ----------
cat > "$d/dirty.sh" <<'SH'
#!/bin/sh
sed -i 's/a/b/' f
printf '%s' "$x" | sed 's/[ \t]*$//'
stat -c %Y "$f"
date -d @1 +%F
base64 -w0 f
grep -qP 'x' f
realpath -m -- "$p"
sed -E 's/;/\n/g' f
find . -printf '%p\n'
timeout 5 sleep 1
d=$(mktemp -d "${TMPDIR:-/tmp}/x.XXXXXX")
n="$(refs | wc -l)"
f() { :; }
X=1 f
w=$(mktemp -d)
SH
lint "$d/dirty.sh" >"$d/out" 2>&1 && { echo "FAIL: dirty fixture should exit 1"; exit 1; }
n=$(grep -c ':[0-9]*: \[' "$d/out" || true)
[ "$n" -eq 14 ] || { echo "FAIL: expected 14 findings, got $n"; cat "$d/out"; exit 1; }
for r in sed-in-place sed-bracket-tab sed-newline-replacement stat-c date-d base64-w grep-P \
         realpath-m find-printf timeout tmpdir-slash wc-l-quoted sh-prefix-function mktemp-no-template; do
  grep -q "\[$r\]" "$d/out" || { echo "FAIL: rule '$r' did not fire"; exit 1; }
done
echo "ok:   all 14 rules fire, one finding each"

# REGRESSION: short flags CLUSTER. Requiring the flag to be its own token was a false NEGATIVE
# that let a real macOS fail-open through undetected -- a homoglyph guard used `grep -qP`, the
# rule looked for a bare `-P`, and the linter reported the repo clean while the guard allowed
# everything on darwin. The fixture above uses `grep -qP` for exactly this reason.
grep -q '\[grep-P\]' "$d/out" || { echo "FAIL: clustered short flag -qP not detected"; exit 1; }
echo "ok:   REGRESSION a clustered short flag (-qP) is detected"

# ---------- mktemp-no-template: every spelling that ignores TMPDIR, and none that honors it ----------
# Measured on macOS 26.7.2: `mktemp`, `mktemp -d` and `mktemp -d -t pre` all ignore TMPDIR and make
# the file under the per-user /var/folders directory, which a sandboxed session cannot write; only an
# explicit template under "$TMPDIR" lands there. Each spelling is its own fixture line, so a rule
# that caught only `-d` would be seen to miss the others.
cat > "$d/mk.sh" <<'SH'
#!/bin/sh
a=$(mktemp)
b=$(mktemp -d) || exit 1
c=$(mktemp -d -t pre)
e="$(mktemp -q)"
SH
lint "$d/mk.sh" >"$d/out" 2>&1 || true
n=$(grep -c '\[mktemp-no-template\]' "$d/out" || true)
[ "$n" -eq 4 ] || { echo "FAIL: expected 4 mktemp-no-template findings, got $n"; cat "$d/out"; exit 1; }
echo "ok:   mktemp-no-template flags bare, -d, -t and -q spellings, one finding each"
cat > "$d/mk-ok.sh" <<'SH'
#!/bin/sh
t=${TMPDIR:-/tmp}; t=${t%/}
a=$(mktemp "$t/a.XXXXXX")
b=$(mktemp -d "$t/b.XXXXXX") || exit 1
c=$(mktemp -d "$_TMP/c.XXXXXX")
# a fresh mktemp dir is made below
for tool in sh mktemp rm; do :; done
SH
lint "$d/mk-ok.sh" >"$d/out" 2>&1 || true
grep -q '\[mktemp-no-template\]' "$d/out" \
  && { echo "FAIL: mktemp with an explicit template, or a word in a comment or list, was flagged"; cat "$d/out"; exit 1; }
echo "ok:   mktemp-no-template does not flag an explicit template, a comment, or a word in a list"

# ---------- correct code is silent ----------
cat > "$d/clean.sh" <<'SH'
#!/bin/sh
sed 's/a/b/' f > f.tmp && mv f.tmp f
printf '%s' "$x" | sed 's/[[:blank:]]*$//'
readlink -f "$f"
printf '%s\n' "$a" | xargs -r echo
t=${TMPDIR:-/tmp}; t=${t%/}; d=$(mktemp -d "$t/x.XXXXXX")
n=$(refs | wc -l)
awk 'BEGIN{ if (x ~ /[ \t]/) print }'
sed -i.bak 's/a/b/' f && rm -f f.bak
g() { :; }
( X=1 g )
y=$(X=1 g)
X=1 env | grep X
SH
lint "$d/clean.sh" >"$d/out" 2>&1 || { echo "FAIL: clean fixture flagged:"; cat "$d/out"; exit 1; }
printf '#!/usr/bin/env bash\nf() { :; }\nX=1 f\n' > "$d/bash-prefix.sh"
lint "$d/bash-prefix.sh" >"$d/out" 2>&1 || { echo "FAIL: a prefixed function call in a bash script flagged:"; cat "$d/out"; exit 1; }
echo "ok:   sed -i.bak, a subshell-scoped or external prefix, and bash scripts are NOT flagged"
echo "ok:   correct code produces no findings"
echo "ok:   readlink -f and xargs -r are NOT flagged (both work on modern macOS)"
echo "ok:   awk with [ \\t] is NOT flagged (awk handles the escape; only sed/grep do not)"

# ---------- the two-spelling idiom is the FIX and must never be a finding ----------
cat > "$d/idioms.sh" <<'SH'
#!/bin/sh
file_mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null; }
fmt_epoch()  { date -d "@$1" "+$2" 2>/dev/null || date -r "$1" "+$2" 2>/dev/null; }
b64()        { base64 -w0 "$1" 2>/dev/null || base64 "$1" 2>/dev/null; }
pgrep_re()   { grep -P "$1" "$2" 2>/dev/null || grep -E "$1" "$2"; }
ago()        { date -d "-$1 days" +%F 2>/dev/null || date -v-"$1"d +%F; }
SH
lint "$d/idioms.sh" >"$d/out" 2>&1 || { echo "FAIL: two-spelling idioms flagged:"; cat "$d/out"; exit 1; }
echo "ok:   same-line two-spelling idioms are exempt"

# ---------- REGRESSION: multi-line two-spelling idiom ----------
cat > "$d/multiline.sh" <<'SH'
#!/bin/sh
parse_time() {
  at="$1"
  date -d "$at" +%s 2>/dev/null && return 0
  for f in '%Y-%m-%dT%H:%M:%S' '%Y-%m-%d'; do
    date -j -f "$f" "$at" +%s 2>/dev/null && return 0
  done
  return 1
}
SH
lint "$d/multiline.sh" >"$d/out" 2>&1 || { echo "FAIL: multi-line two-spelling idiom flagged:"; cat "$d/out"; exit 1; }
echo "ok:   REGRESSION multi-line two-spelling idiom is exempt"

# ---------- REGRESSION: a flag belonging to a DIFFERENT command on the same line ----------
cat > "$d/flagrun.sh" <<'SH'
#!/bin/sh
echo "$(date +%Y%m%d) $(cut -d' ' -f1-2 < "$f")"
printf '%s' "$(date +%s)" | cut -c 1-4
SH
lint "$d/flagrun.sh" >"$d/out" 2>&1 || { echo "FAIL: cut's -d was attributed to date:"; cat "$d/out"; exit 1; }
echo "ok:   REGRESSION a later command's flag is not attributed to an earlier one"

# ---------- suppression ----------
cat > "$d/sup.sh" <<'SH'
#!/bin/sh
stat -c %Y "$f"   # portability-lint: ignore stat-c
date -d @1 +%F    # portability-lint: ignore
grep -P 'x' f     # portability-lint: ignore stat-c
SH
lint "$d/sup.sh" >"$d/out" 2>&1 && { echo "FAIL: sup fixture should still exit 1 (grep-P)"; exit 1; }
n=$(grep -c ':[0-9]*: \[' "$d/out" || true)
[ "$n" -eq 1 ] || { echo "FAIL: expected exactly 1 unsuppressed finding, got $n"; cat "$d/out"; exit 1; }
grep -q '\[grep-P\]' "$d/out" || { echo "FAIL: naming the WRONG rule must not suppress"; exit 1; }
echo "ok:   suppression is per-rule; naming the wrong rule does not suppress"

# a comment line cannot execute, so it is not a finding
printf '#!/bin/sh\n# stat -c %%Y f\n' > "$d/comment.sh"
lint "$d/comment.sh" >/dev/null 2>&1 || { echo "FAIL: a commented-out GNU-ism was flagged"; exit 1; }
echo "ok:   commented-out code is not flagged"

# ---------- the base's own shipped tools, and its suites, are clean of ERRORS ----------
# Warnings are not gated yet: the ${TMPDIR:-/tmp} idiom is still present in many files and is
# latent rather than broken. Errors are gated, because every one of them is a real break. The
# suites are gated too: on 2026-11-08 twelve of them failed on macOS, never seen by a commit gate
# that runs on Linux, and the spellings behind most of them are rules here.
lint --errors-only "$here/../${SOURCE_DIR}private_dot_local/bin" "$here/../setup" "$here" >"$d/out" 2>&1 \
  || { echo "FAIL: the base's own tools or suites have portability ERRORS:"; cat "$d/out"; exit 1; }
echo "ok:   the base's shipped tools and its suites are free of portability errors"

# ---------- empty-array-nounset: the rule's precision IS the rule ----------
# bash 3.2 (still /bin/bash on macOS) aborts on "${arr[@]}" when arr is EMPTY and `set -u` is on;
# bash 4.4+ expands it to nothing. The defect this was written for -- a git hook that built an
# optional-flag array -- therefore passed every Linux run and denied every discarding git op on
# the Mac, with the abort producing no stderr, so the hook reported only "Details: none".
#
# The first draft of this rule matched the DECLARATION (arr=()) and fired on 5 things, 4 of them
# not defects: three zsh scripts (zsh has no such quirk) and one bash script that correctly tests
# ${#arr[@]} first -- the COUNT of an empty array is fine on 3.2, only the value expansion is not.
# An ERROR wrong four times in five gets suppressed wholesale, so the negative cases below are as
# load-bearing as the positive one and must stay.
d2="$d/eanu"; mkdir -p "$d2"

printf '#!/usr/bin/env bash\nset -eu\ne=()\n[ -n "${1:-}" ] && e=(--x)\nprintf "%%s" "${e[@]}"\n' > "$d2/unguarded.sh"
lint "$d2/unguarded.sh" >"$d/out" 2>&1 || true   # lint exits non-zero ON a finding; `set -e` would abort here
grep -q '\[empty-array-nounset\]' "$d/out" \
  || { echo "FAIL: an unguarded empty-array expansion in bash under set -u was NOT flagged"; cat "$d/out"; exit 1; }
echo "ok:   flags an unguarded empty-array expansion (bash + set -u)"

printf '#!/usr/bin/env bash\nset -eu\ne=()\n[ "${#e[@]}" -gt 0 ] || exit 0\nprintf "%%s" "${e[@]}"\n' > "$d2/guarded.sh"
lint "$d2/guarded.sh" >"$d/out" 2>&1 || true
grep -q '\[empty-array-nounset\]' "$d/out" \
  && { echo "FAIL: a ${#arr[@]}-guarded expansion was flagged; the count IS safe on bash 3.2"; cat "$d/out"; exit 1; }
echo "ok:   does not flag an expansion already guarded by a count test"

printf '#!/bin/zsh\nset -eu\ne=()\nprintf "%%s" "${e[@]}"\n' > "$d2/z.sh"
lint "$d2/z.sh" >"$d/out" 2>&1 || true
grep -q '\[empty-array-nounset\]' "$d/out" \
  && { echo "FAIL: a zsh script was flagged; zsh has no empty-array nounset quirk"; cat "$d/out"; exit 1; }
echo "ok:   does not flag zsh"

# The `${v[@]+"${v[@]}"}` form is one of the three fixes this rule's own text prescribes, and it
# CONTAINS the literal the rule matches -- so the inner expansion tripped it and the linter rejected
# its own remedy. Safe because the `+` alternate is substituted only when the array is non-empty, so
# the inner word is never evaluated in the case that aborts bash 3.2.
printf '#!/usr/bin/env bash\nset -eu\ne=()\nprintf "%%s" ${e[@]+"${e[@]}"}\n' > "$d2/plus-guarded.sh"
lint "$d2/plus-guarded.sh" >"$d/out" 2>&1 || true
grep -q '\[empty-array-nounset\]' "$d/out" \
  && { echo "FAIL: flagged the guarded + form, which the rule's own fix text recommends"; cat "$d/out"; exit 1; }
echo "ok:   does not flag the guarded \${arr[@]+...} form it prescribes"

# GRANULARITY. That exemption is per-OCCURRENCE, not per-file: a script that guards one expansion
# and leaves another bare must still be flagged for the bare one. Asserting only the negative case
# above would pass under a file-wide exemption, which would silently blind the rule to every
# unguarded use in any file that happened to contain one guarded use.
printf '#!/usr/bin/env bash\nset -eu\ne=()\nprintf "%%s" ${e[@]+"${e[@]}"}\nprintf "%%s" "${e[@]}"\n' > "$d2/mixed.sh"
lint "$d2/mixed.sh" >"$d/out" 2>&1 || true
grep -q '\[empty-array-nounset\]' "$d/out" \
  || { echo "FAIL: a bare expansion went unflagged because a guarded one appeared earlier"; cat "$d/out"; exit 1; }
echo "ok:   still flags a bare expansion in a file that also has a guarded one"

printf '#!/usr/bin/env bash\ne=()\nprintf "%%s" "${e[@]}"\n' > "$d2/nounset-off.sh"
lint "$d2/nounset-off.sh" >"$d/out" 2>&1 || true
grep -q '\[empty-array-nounset\]' "$d/out" \
  && { echo "FAIL: a bash script WITHOUT set -u was flagged"; cat "$d/out"; exit 1; }
echo "ok:   does not flag bash without set -u"

echo "PASS"
