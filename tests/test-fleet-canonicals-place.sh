#!/usr/bin/env bash
# Tests for `fleet-canonicals place` and `stage`: moving staged handoffs into the handoffs directory.
#
# Handoffs form a supersession chain -- each names the one it replaces -- so placing one moves a
# node in a linked list. The cases that matter are the ones a plain copy gets wrong: a predecessor
# that resolves nowhere must stop the placement rather than be reported as success, a pointer moved
# to the placed copy must keep its ORIGINAL set-at stamp (restamping it would let the freshness gate
# accept a handoff recorded after the session it is meant to describe), and the staging copy is
# never deleted, because for some handoffs it has been the only copy that ever existed.

_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -uo pipefail
# No machine-global git config, so none of its commit hooks or signing settings reach the scratch
# repositories below.
. "$(dirname "$0")/git-isolate.sh"

TOOL="$(cd "$(dirname "$0")/.." && pwd)/private_dot_local/bin/executable_fleet-canonicals"
# The fleet's Conventional Commit check: a repository whose commit path runs it refused the
# placement commit's old subject, `handoffs: place ...` (2026-12-06), so every placement commit is
# held to it here.
LINT="$(cd "$(dirname "$0")/.." && pwd)/private_dot_local/bin/executable_commit-msg-lint"
pass=0; fail=0
# Assertions test captured strings through herestrings, never a pipeline into grep -q: under
# pipefail the pipeline's status can report a successful match as a failure, depending on timing.
has() { grep -q -- "$2" <<< "$1"; }
ok()  { printf '  ok   %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; fail=$((fail+1)); }

TMP=$(mktemp -d "$_TMP/test-fleet-canonicals-place.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT

# Fresh fixture per case: a repository with one committed handoff, a staging dir, a roster.
# The handoffs directory sits one level below the searched tree, the shape a notes repository with
# other document directories beside handoffs/ takes.
setup() {
  rm -rf "$TMP/case"; mkdir -p "$TMP/case"
  R="$TMP/case/notes"; PROG="$R/program"; HO="$PROG/handoffs"
  STATE="$TMP/case/state"; STG="$STATE/handoff-staging"
  mkdir -p "$HO" "$STG" "$TMP/case/nohooks"
  git -C "$TMP/case" init -q notes
  git -C "$R" config user.name test; git -C "$R" config user.email test@example.invalid
  git -C "$R" config commit.gpgsign false; git -C "$R" config core.hooksPath "$TMP/case/nohooks"
  printf '# old\n' > "$HO/2026-09-01-0900-alpha-canonical-park.md"
  git -C "$R" add -A; git -C "$R" commit -q -m base
  printf 'alpha-canonical\nbeta-canonical\na-longer-named-project-canonical\n' > "$TMP/case/roster"
  export FLEET_STATE="$STATE" CANONICAL_ROSTER="$TMP/case/roster"
  export FLEET_HANDOFFS_DIR="$HO" FLEET_HANDOFFS_SEARCH="$PROG" FLEET_PLACE_COMMIT=true
  # The machine's own config file must not leak in; the cases that test the file write their own.
  export FLEET_CANONICALS_CONFIG="$TMP/case/no-config"
  unset FLEET_HUB FLEET_STAGE_CHECK
}
handoff() { # <file> <supersedes or ''>
  { printf '# Park\n\n'; [ -n "$2" ] && printf '**Parked.** Supersedes `%s`.\n' "$2"; printf '\nbody\n'; } > "$1"
}
commits() { git -C "$R" rev-list --count HEAD; }
lint_head() { # the latest commit's message passes commit-msg-lint; its findings go to $lint_out
  lint_out=$(git -C "$R" log -1 --format=%B | python3 "$LINT" - 2>&1)
}
first_line() { head -n 1 "$1"; }

printf '\n== places a handoff whose predecessor is committed, and repoints with the ORIGINAL stamp ==\n'
setup
A=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
# Unrelated work already in the index must not ride along in the placement commit.
printf 'unrelated\n' > "$R/other.md"; git -C "$R" add other.md
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && cmp -s "$STG/$A" "$HO/$A" \
  && ok "copies the staged file into handoffs/ verbatim" || bad "not placed" "rc=$rc: $out"
git -C "$R" ls-files --error-unmatch "program/handoffs/$A" >/dev/null 2>&1 && [ "$(commits)" = 2 ] \
  && ok "commits the placed file" || bad "no commit of the placed file" "$out"
lint_head && ok "the placement commit is a Conventional Commit" \
  || bad "the placement commit fails commit-msg-lint" "$(git -C "$R" log -1 --format=%s): $lint_out"
names=$(git -C "$R" show --name-only --format= HEAD)
has "$names" other.md \
  && bad "committed unrelated staged work" "the placement commit must hold only placed handoffs" \
  || ok "the commit holds only the placed handoff"
[ -f "$STG/$A" ] && ok "keeps the staging copy" || bad "deleted the staging copy" "it may be the only copy that ever existed"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$A" ] \
  && ok "repoints the canonical at the placed copy" || bad "pointer not moved" "$(cat "$STATE/alpha-canonical.handoff")"
ptr=$(cat "$STATE/alpha-canonical.handoff")
has "$ptr" '^# set-at 1111111111$' \
  && ok "keeps the pointer's original set-at stamp" \
  || bad "restamped the pointer" "a fresh stamp defeats the freshness gate: $ptr"

printf '\n== places a chain staged together ==\n'
setup
B=2026-09-27-1300-alpha-canonical-park.md; C=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$C" 2026-09-01-0900-alpha-canonical-park.md
handoff "$STG/$B" "$C"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$B" ] && [ -f "$HO/$C" ] \
  && ok "a predecessor placed in the same run resolves the chain" || bad "chain not placed" "rc=$rc: $out"

printf '\n== a placement of many handoffs commits each on its own, oldest first ==\n'
# One commit per file, so a repository's commit gate refusing one file cannot block the others (the
# next case); each commit passes commit-msg-lint and names its file.
setup
handoff "$STG/2026-09-27-1200-alpha-canonical-park.md" 2026-09-01-0900-alpha-canonical-park.md
handoff "$STG/2026-09-27-1300-alpha-canonical-park.md" 2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/2026-09-27-1400-alpha-canonical-park.md" 2026-09-27-1300-alpha-canonical-park.md
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
subjects=$(git -C "$R" log -3 --reverse --format=%s)
expect=$(printf 'docs(handoffs): place %s from staging\n' 2026-09-27-1200-alpha-canonical-park.md \
  2026-09-27-1300-alpha-canonical-park.md 2026-09-27-1400-alpha-canonical-park.md)
[ "$rc" -eq 0 ] && [ "$(commits)" = $((before + 3)) ] && [ "$subjects" = "$expect" ] \
  && ok "three handoffs, three commits, oldest first, each naming its file" \
  || bad "a many-file placement is not one commit per file in order" "rc=$rc: $subjects"
lint_ok=1
for i in 0 1 2; do
  git -C "$R" log -1 --skip="$i" --format=%B | python3 "$LINT" - >/dev/null 2>&1 || lint_ok=0
done
[ "$lint_ok" = 1 ] && ok "each placement commit passes commit-msg-lint" \
  || bad "a placement commit fails commit-msg-lint" "$subjects"
names=$(git -C "$R" show --name-only --format= HEAD)
[ "$names" = "program/handoffs/2026-09-27-1400-alpha-canonical-park.md" ] \
  && ok "each commit holds only its own file" || bad "a placement commit holds other files" "$names"

printf '\n== a commit the repository refuses for one handoff places the others ==\n'
# 2026-12-06 22:59: the notes repository's codespell gate refused one seat's handoff, and the single
# commit for the whole run blocked another seat's placement with it. A pre-commit hook here refuses
# any commit staging a file that holds REFUSE-ME.
setup
cat > "$TMP/case/nohooks/pre-commit" <<'HOOK'
#!/bin/sh
for f in $(git diff --cached --name-only); do
  if grep -q REFUSE-ME "$f" 2>/dev/null; then echo "test gate: $f holds REFUSE-ME" >&2; exit 1; fi
done
HOOK
chmod +x "$TMP/case/nohooks/pre-commit"
A=2026-09-27-1200-alpha-canonical-park.md; B=2026-09-27-1300-beta-canonical-park.md
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md; printf 'REFUSE-ME\n' >> "$STG/$A"
handoff "$STG/$B" ''
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
printf '%s\n# set-at 2222222222\n' "$STG/$B" > "$STATE/beta-canonical.handoff"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -f "$HO/$B" ] && [ "$(commits)" = $((before + 1)) ] \
  && git -C "$R" ls-files --error-unmatch "program/handoffs/$B" >/dev/null 2>&1 \
  && ok "the other seat's handoff is placed and committed; exit 1" || bad "a refused file blocked the other" "rc=$rc: $out"
[ ! -e "$HO/$A" ] && [ -f "$STG/$A" ] && [ -z "$(git -C "$R" diff --cached --name-only)" ] \
  && has "$out" "NOT-PLACED.*$A" && has "$out" 'test gate' \
  && ok "the refused handoff is taken back, unstaged, left in staging, and named with git's reason" \
  || bad "the refused handoff was not taken back cleanly" "rc=$rc: $out; index: $(git -C "$R" diff --cached --name-only)"
[ "$(first_line "$STATE/beta-canonical.handoff")" = "$HO/$B" ] \
  && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$STG/$A" ] \
  && ok "only the placed handoff's pointer moves" \
  || bad "pointers" "alpha: $(first_line "$STATE/alpha-canonical.handoff"); beta: $(first_line "$STATE/beta-canonical.handoff")"
# The gate's cause fixed, a later place places it.
sed -i.bak '/REFUSE-ME/d' "$STG/$A"; rm -f "$STG/$A.bak"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$A" ] \
  && ok "...and once fixed, a later place places it" || bad "later place after a refusal" "rc=$rc: $out"

printf '\n== a successor of a handoff whose commit was refused stays in staging too ==\n'
# Placing it would commit a handoff whose predecessor resolves nowhere: a broken chain.
setup
cat > "$TMP/case/nohooks/pre-commit" <<'HOOK'
#!/bin/sh
for f in $(git diff --cached --name-only); do
  if grep -q REFUSE-ME "$f" 2>/dev/null; then echo "test gate: $f holds REFUSE-ME" >&2; exit 1; fi
done
HOOK
chmod +x "$TMP/case/nohooks/pre-commit"
C=2026-09-27-1200-alpha-canonical-park.md; D=2026-09-27-1300-alpha-canonical-park.md
handoff "$STG/$C" 2026-09-01-0900-alpha-canonical-park.md; printf 'REFUSE-ME\n' >> "$STG/$C"
handoff "$STG/$D" "$C"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ ! -e "$HO/$C" ] && [ ! -e "$HO/$D" ] && [ -f "$STG/$D" ] && [ "$(commits)" = "$before" ] \
  && has "$out" "NOT-PLACED.*$D.*supersedes $C" \
  && ok "the successor is not placed, and says which predecessor held it back" \
  || bad "a successor of a refused handoff was placed" "rc=$rc: $out"

printf '\n== refuses a broken chain ==\n'
setup
D=2026-09-27-1400-beta-canonical-park.md
handoff "$STG/$D" 2026-09-20-0100-beta-canonical-park.md
printf '%s\n# set-at 2222222222\n' "$STG/$D" > "$STATE/beta-canonical.handoff"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'BROKEN-CHAIN.*2026-09-20-0100-beta-canonical-park.md' \
  && ok "names the predecessor that resolves nowhere, and exits non-zero" || bad "broken chain not reported" "rc=$rc: $out"
[ ! -e "$HO/$D" ] && [ "$(commits)" = "$before" ] \
  && ok "places nothing for it" || bad "placed a handoff with a dangling predecessor" "a copy that succeeded is the failure"
[ "$(first_line "$STATE/beta-canonical.handoff")" = "$STG/$D" ] \
  && ok "leaves its pointer on the staged copy" || bad "moved the pointer of an unplaced handoff" ""
out=$("$TOOL" place --accept-broken-chain 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$D" ] && has "$out" 'BROKEN-CHAIN' \
  && ok "--accept-broken-chain places it and still names the gap" || bad "override did not work" "rc=$rc: $out"

# `init` writes a first-launch stub into $FLEET_STATE/stub-handoffs, and the seat's first park names
# it as its predecessor. It is not in the handoffs tree, yet it is not a broken link.
printf '\n== a predecessor that is the first-launch stub counts as resolved ==\n'
setup
S=2026-09-26-120000-beta-canonical-stub.md
mkdir -p "$STATE/stub-handoffs"; printf '# stub\n' > "$STATE/stub-handoffs/$S"
D=2026-09-27-1400-beta-canonical-park.md
handoff "$STG/$D" "$S"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$D" ] && ! has "$out" BROKEN-CHAIN \
  && ok "a park superseding the init stub is placed" || bad "stub predecessor reported broken" "rc=$rc: $out"
setup
handoff "$STG/$D" "$S"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" "BROKEN-CHAIN.*$S" && [ ! -e "$HO/$D" ] \
  && ok "control: a predecessor found nowhere (stub folder empty) is still reported" || bad "missing stub accepted" "rc=$rc: $out"

printf '\n== --accept-broken-chain NAME accepts only that predecessor ==\n'
setup
D=2026-09-27-1400-beta-canonical-park.md; M=2026-09-20-0100-beta-canonical-park.md
handoff "$STG/$D" "$M"
out=$("$TOOL" place --accept-broken-chain 2026-09-20-0200-other-park.md 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ ! -e "$HO/$D" ] && has "$out" "BROKEN-CHAIN.*$M" \
  && ok "naming a different file does not accept the gap" || bad "wrong name accepted" "rc=$rc: $out"
out=$("$TOOL" place --accept-broken-chain "$M" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$D" ] && has "$out" 'BROKEN-CHAIN' \
  && ok "naming the missing predecessor places it and still names the gap" || bad "named acceptance failed" "rc=$rc: $out"

# The word "supersedes" inside prose is not a Supersedes line: a draft saying "this supersedes the
# layout in `AGENTS.md`" was refused for a predecessor named AGENTS.md.
printf '\n== prose that says "supersedes" is not a Supersedes line ==\n'
setup
A=2026-09-27-1200-alpha-canonical-park.md
{ printf '# Park\n\n**Parked.** Supersedes `2026-09-01-0900-alpha-canonical-park.md`.\n\n'
  printf 'The new layout supersedes the old one in `AGENTS.md` and `docs/plan.md`.\n'; } > "$STG/$A"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] && ! has "$out" BROKEN-CHAIN \
  && ok "prose mentioning supersedes and a file does not name a predecessor" || bad "prose read as a Supersedes line" "rc=$rc: $out"
setup
printf '# Park\n\nThis supersedes the layout in `AGENTS.md`.\n' > "$STG/$A"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] \
  && ok "a prose-only mention leaves no predecessor to resolve" || bad "prose-only draft refused" "rc=$rc: $out"
setup
printf '# Park\n\nThe plan supersedes `docs/old-plan.md` in two places.\n' > "$STG/$A"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] && ! has "$out" BROKEN-CHAIN \
  && ok "mid-sentence 'supersedes \`x.md\`' is prose, not a Supersedes line" || bad "mid-sentence supersedes read as a predecessor" "rc=$rc: $out"
setup
{ printf '# Park\n\n- supersedes `2026-09-20-0100-beta-canonical-park.md`\n'; } > "$STG/$A"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" "BROKEN-CHAIN.*2026-09-20-0100-beta" \
  && ok "control: a Supersedes line (list item form) is still read" || bad "real Supersedes line not read" "rc=$rc: $out"

# The successor of a refused handoff must be refused too: its predecessor is staged in this run, so a
# single pass that reaches the successor FIRST counts it resolved and places it, then drops the
# predecessor. The successor's name sorts first here on purpose; in chain order a single pass
# happens to get it right, which is how a test with realistic names passed against a one-pass loop.
printf '\n== a successor of a refused handoff is refused too ==\n'
setup
E=2026-09-27-1300-beta-canonical-park.md
handoff "$STG/$D" 2026-09-20-0100-beta-canonical-park.md
handoff "$STG/$E" "$D"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ ! -e "$HO/$D" ] && [ ! -e "$HO/$E" ] && has "$out" "BROKEN-CHAIN.*$E" \
  && ok "refuses the whole broken chain, naming each link" || bad "placed a successor whose predecessor was refused" "rc=$rc: $out"

printf '\n== leaves a non-handoff draft for a judgment call ==\n'
setup
handoff "$STG/2026-09-27-notes-memory-placement-pass.md" ''
handoff "$STG/2026-09-27-1500-gamma-unknown-park.md" ''
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'NEEDS-JUDGMENT.*notes-memory-placement-pass' && has "$out" 'NEEDS-JUDGMENT.*gamma-unknown' \
  && ok "reports files that are not a declared canonical's dated handoff, exit non-zero" || bad "draft not reported" "rc=$rc: $out"
listing=$(ls "$HO")
[ "$listing" = 2026-09-01-0900-alpha-canonical-park.md ] && ok "places neither" || bad "placed a draft" "$listing"

printf '\n== --dry-run changes nothing ==\n'
setup
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
before=$(commits); ptr_before=$(cat "$STATE/alpha-canonical.handoff")
out=$("$TOOL" place --dry-run 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" "would place.*$A" && [ ! -e "$HO/$A" ] && [ "$(commits)" = "$before" ] \
  && [ "$(cat "$STATE/alpha-canonical.handoff")" = "$ptr_before" ] \
  && ok "reports the plan and touches nothing" || bad "dry run acted or was silent" "rc=$rc: $out"

printf '\n== nothing staged ==\n'
setup
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'nothing to place' && ok "says so, exit 0" || bad "wrong empty-case report" "rc=$rc: $out"

# ==================================================================================================
# `stage`: the parking canonical supplies content and its own name; the tool picks the path.
printf '\n== stage names the file, records the pointer, and hands off to place ==\n'
setup
SRC="$TMP/case/draft.md"; handoff "$SRC" 2026-09-01-0900-alpha-canonical-park.md
printf '%s\n# set-at 1000000000\n' "$HO/2026-09-01-0900-alpha-canonical-park.md" > "$STATE/alpha-canonical.handoff"
out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
staged=$(find "$STG" -name '*-alpha-canonical-park.md')
sbase=$(basename "$staged")
case "$sbase" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9]-alpha-canonical-park.md) named=1 ;; *) named=0 ;; esac
[ "$rc" -eq 0 ] && [ "$named" -eq 1 ] && cmp -s "$SRC" "$staged" \
  && ok "writes the content into staging under the dated canonical name" || bad "stage did not write the file" "rc=$rc: $out"
ptr=$(cat "$STATE/alpha-canonical.handoff")
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$staged" ] && ! has "$ptr" 'set-at 1000000000' \
  && ok "points the canonical at it with a fresh stamp (a genuine new recording)" || bad "pointer not recorded" "$ptr"
stamp=$(sed -n 's/^# set-at //p' "$STATE/alpha-canonical.handoff")
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$sbase" ] && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$sbase" ] \
  && has "$(cat "$STATE/alpha-canonical.handoff")" "set-at $stamp" \
  && ok "place then moves it and keeps the stamp stage recorded" || bad "stage -> place did not chain" "rc=$rc: $out"

printf '\n== stage refuses what would break the chain or the fleet ==\n'
setup
printf '%s\n# set-at 1000000000\n' "$HO/2026-09-01-0900-alpha-canonical-park.md" > "$STATE/alpha-canonical.handoff"
handoff "$TMP/case/nochain.md" ''
out=$("$TOOL" stage alpha-canonical "$TMP/case/nochain.md" 2>&1); rc=$?
staged=$(find "$STG" -name '*.md')
[ "$rc" -ne 0 ] && [ -z "$staged" ] && has "$out" '2026-09-01-0900-alpha-canonical-park.md' \
  && ok "refuses content that does not supersede the current pointer, naming the file to cite" \
  || bad "staged a handoff that breaks the chain" "rc=$rc: $out"
out=$("$TOOL" stage no-such-canonical "$TMP/case/nochain.md" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'no-such-canonical' \
  && ok "refuses a name that is not a declared canonical" || bad "staged for an unknown canonical" "rc=$rc: $out"
# The timestamp is pinned so the overwrite case cannot flake across a minute boundary.
export FLEET_STAGE_STAMP=2026-09-27-1600
rm -f "$STATE/beta-canonical.handoff"; handoff "$TMP/case/first.md" ''
out=$("$TOOL" stage beta-canonical "$TMP/case/first.md" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a canonical with no pointer yet starts a chain without citing one" || bad "first handoff refused" "rc=$rc: $out"
# The second call cites the first as its predecessor, so the chain check passes and only the
# overwrite guard can refuse it. Without that, the chain check refused it and the case proved nothing.
handoff "$TMP/case/second.md" 2026-09-27-1600-beta-canonical-park.md
out=$("$TOOL" stage beta-canonical "$TMP/case/second.md" 2>&1); rc=$?
n=$(find "$STG" -name '*-beta-canonical-park.md' | wc -l | tr -d '[:space:]')
[ "$rc" -ne 0 ] && [ "$n" = 1 ] && has "$out" 'already exists' \
  && ok "refuses to overwrite a staged handoff with the same name" || bad "overwrote a staged handoff" "rc=$rc n=$n: $out"
unset FLEET_STAGE_STAMP

# ==================================================================================================
# Configuration. The handoffs directory, the searched tree, the hub and whether `place` commits are
# a domain's own values, so they come from a config file the domain's private layer writes, and
# each can be overridden by an environment variable. These cases exercise the file and the switch.

printf '\n== place-commit off: copies and repoints, commits nothing ==\n'
setup
export FLEET_PLACE_COMMIT=false
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && cmp -s "$STG/$A" "$HO/$A" && [ "$(commits)" = "$before" ] \
  && ok "copies the handoff and makes no commit" || bad "commit-off placement wrong" "rc=$rc: $out"
has "$out" 'not committed' && ok "says it did not commit" || bad "silent about the missing commit" "$out"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$A" ] && has "$(cat "$STATE/alpha-canonical.handoff")" '^# set-at 1111111111$' \
  && ok "still repoints, keeping the original stamp" || bad "pointer not moved without a commit" "$(cat "$STATE/alpha-canonical.handoff")"
export FLEET_PLACE_COMMIT=true

printf '\n== the config file supplies every value when no variable is set ==\n'
setup
unset FLEET_HANDOFFS_DIR FLEET_HANDOFFS_SEARCH FLEET_PLACE_COMMIT
CFG="$TMP/case/config"
printf '# a comment\n\nhandoffs = %s\nhandoffs-search = %s\nhub = hub-canonical\nplace-commit = true\n' "$HO" "$PROG" > "$CFG"
export FLEET_CANONICALS_CONFIG="$CFG"
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] && [ "$(commits)" = 2 ] \
  && ok "places into the configured directory and commits as configured" || bad "config file not read by place" "rc=$rc: $out"
SRC="$TMP/case/draft.md"; handoff "$SRC" ''
rm -f "$STATE/beta-canonical.handoff"
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'hub-canonical' \
  && ok "stage names the configured hub as the session that places it" || bad "stage did not name the hub" "rc=$rc: $out"
help=$("$TOOL" --help 2>&1)
has "$help" 'FLEET_CANONICALS_CONFIG' && has "$help" 'FLEET_HANDOFFS_DIR' && has "$help" 'FLEET_CLAUDE_CMD' \
  && ok "the help documents the config file and its overrides" || bad "help omits the configuration" "$help"

printf '\n== a variable overrides the config file ==\n'
setup
mkdir -p "$TMP/case/elsewhere"
printf 'handoffs = %s\nhandoffs-search = %s\nplace-commit = true\n' "$TMP/case/elsewhere" "$TMP/case/elsewhere" > "$TMP/case/config"
export FLEET_CANONICALS_CONFIG="$TMP/case/config"
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$A" ] && [ ! -e "$TMP/case/elsewhere/$A" ] \
  && ok "FLEET_HANDOFFS_DIR wins over the file's handoffs" || bad "the file overrode the variable" "rc=$rc: $out"

printf '\n== nothing configured ==\n'
setup
unset FLEET_HANDOFFS_DIR FLEET_HANDOFFS_SEARCH FLEET_PLACE_COMMIT
handoff "$STG/$A" 2026-09-01-0900-alpha-canonical-park.md
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'no handoffs directory is configured' && has "$out" 'FLEET_HANDOFFS_DIR' \
  && ok "place refuses, naming how to configure the directory" || bad "unconfigured place did not refuse clearly" "rc=$rc: $out"
SRC="$TMP/case/draft.md"; handoff "$SRC" ''
rm -f "$STATE/beta-canonical.handoff"
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ! has "$out" 'systems canonical' \
  && ok "stage with no hub configured names no hub" || bad "stage named a hub nobody configured" "rc=$rc: $out"

# `stage` runs the handoffs repository's own check on the draft, so a peer fixes its draft while it
# is still its own. Without it the hub met the gates' refusals at `place`, and the backlog grew
# silently for nine days (33 handoffs, 2026-10-25 to 2026-11-03).
printf '\n== stage runs the configured check on the draft ==\n'
setup
CHK="$TMP/case/check"
printf '#!/bin/sh\nprintf "%%s\\n" "$1" > "%s"\ngrep -q BADWORD "$1" && { echo "draft.md:3: BADWORD ==> fixed"; exit 1; }\nexit 0\n' "$TMP/case/checked" > "$CHK"
chmod +x "$CHK"
export FLEET_STAGE_CHECK="$CHK"
SRC="$TMP/case/draft.md"; handoff "$SRC" ''; printf 'a BADWORD in it\n' >> "$SRC"
rm -f "$STATE/beta-canonical.handoff"
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
staged=$(find "$STG" -name '*-beta-canonical-*.md')
[ "$rc" -ne 0 ] && [ -z "$staged" ] && [ ! -e "$STATE/beta-canonical.handoff" ] \
  && ok "refuses a draft the check fails, staging nothing and recording no pointer" \
  || bad "staged a draft its check refused" "rc=$rc: $out"
has "$out" 'BADWORD ==> fixed' && has "$out" "$CHK" \
  && ok "prints the check's own findings and names the check" || bad "the refusal hides what failed" "$out"
[ "$(cat "$TMP/case/checked" 2>/dev/null)" = "$SRC" ] \
  && ok "hands the check the draft's path" || bad "the check was not given the draft" "$(cat "$TMP/case/checked" 2>/dev/null)"
handoff "$SRC" ''
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -n "$(find "$STG" -name '*-beta-canonical-*.md')" ] \
  && ok "stages a draft the check passes" || bad "refused a clean draft" "rc=$rc: $out"
setup
export FLEET_STAGE_CHECK="$TMP/case/no-such-check"
SRC="$TMP/case/draft.md"; handoff "$SRC" ''
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ -z "$(find "$STG" -name '*.md')" ] && has "$out" 'no-such-check' \
  && ok "a configured check that cannot run refuses, rather than staging unchecked" \
  || bad "skipped a configured check it could not run" "rc=$rc: $out"
setup
printf '#!/bin/sh\nexit 1\n' > "$TMP/case/check"; chmod +x "$TMP/case/check"
printf 'stage-check = %s\n' "$TMP/case/check" > "$TMP/case/config"
export FLEET_CANONICALS_CONFIG="$TMP/case/config"
SRC="$TMP/case/draft.md"; handoff "$SRC" ''
out=$("$TOOL" stage beta-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ -z "$(find "$STG" -name '*.md')" ] \
  && ok "reads stage-check from the config file" || bad "the config file's stage-check was not run" "rc=$rc: $out"

# `place` removes a staging copy once nothing can need it, and only then. 199 had accumulated in
# staging on 2026-11-03, 64 of them differing from their placed copy because the placed copy was
# edited later; one held content no commit had ever recorded.
printf '\n== place removes staging copies that are committed and no pointer names ==\n'
setup
OLD=2026-09-20-1200-alpha-canonical-park.md; NEW=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$OLD" 2026-09-01-0900-alpha-canonical-park.md
cp "$STG/$OLD" "$HO/$OLD"; git -C "$R" add -A; git -C "$R" commit -q -m "place old"
handoff "$STG/$NEW" "$OLD"
cp "$STG/$NEW" "$HO/$NEW"; git -C "$R" add -A; git -C "$R" commit -q -m "place new"
printf '%s\n# set-at 1111111111\n' "$HO/$NEW" > "$STATE/alpha-canonical.handoff"
out=$("$TOOL" place --dry-run 2>&1); rc=$?
[ -f "$STG/$OLD" ] && has "$out" "would remove    $OLD" \
  && ok "--dry-run lists a removable staging copy and removes nothing" || bad "dry run wrong" "rc=$rc: $out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ ! -e "$STG/$OLD" ] && has "$out" "removed         $OLD" \
  && ok "removes a committed, superseded staging copy, even when there is nothing to place" \
  || bad "kept a copy nothing needs" "rc=$rc: $out"
[ -f "$STG/$NEW" ] \
  && ok "keeps the copy a pointer still names (a running successor may read it there)" \
  || bad "removed the staging copy of the current handoff" "$out"
setup
handoff "$STG/$OLD" 2026-09-01-0900-alpha-canonical-park.md
cp "$STG/$OLD" "$HO/$OLD"; git -C "$R" add -A; git -C "$R" commit -q -m "place old"
printf '\n> amended after placing\n' >> "$HO/$OLD"; git -C "$R" commit -q -am "amend old"
out=$("$TOOL" place 2>&1); rc=$?
[ ! -e "$STG/$OLD" ] \
  && ok "removes a copy that matches an EARLIER commit of the placed file" || bad "kept a copy git history holds" "$out"
setup
handoff "$STG/$OLD" 2026-09-01-0900-alpha-canonical-park.md
cp "$STG/$OLD" "$HO/$OLD"; git -C "$R" add -A; git -C "$R" commit -q -m "place old"
printf 'edited in staging after placing\n' >> "$STG/$OLD"
out=$("$TOOL" place 2>&1); rc=$?
[ -f "$STG/$OLD" ] && has "$out" 'kept 1 ' \
  && ok "keeps a copy whose content no commit holds, and counts it" || bad "removed the only copy of some content" "rc=$rc: $out"
setup
handoff "$STG/$OLD" 2026-09-01-0900-alpha-canonical-park.md
cp "$STG/$OLD" "$HO/$OLD"
out=$("$TOOL" place 2>&1); rc=$?
[ -f "$STG/$OLD" ] \
  && ok "keeps a copy whose placed file was never committed" || bad "removed a copy git does not hold" "$out"

printf '\n== a staged handoff edited after it was placed ==\n'
# Measured 2026-11-17: a seat edited its staged handoff after `place` had committed it, and re-set its
# pointer to the staging copy. `place` said "nothing to place" (the name was already placed), so the
# committed copy kept the old text and the pointer kept naming staging, until the hub fixed it by hand.
E=2026-09-28-1200-alpha-canonical-park.md
placed_at() { # place $E through the tool, its commit dated $1
  handoff "$STG/$E" 2026-09-01-0900-alpha-canonical-park.md
  GIT_COMMITTER_DATE="$1" GIT_AUTHOR_DATE="$1" "$TOOL" place >/dev/null 2>&1
}
setup
placed_at "2026-01-01T00:00:00Z"
printf 'edited after placing\n' >> "$STG/$E"
printf '%s\n# set-at 1222222222\n' "$STG/$E" > "$STATE/alpha-canonical.handoff"
before=$(commits)
out=$("$TOOL" place --dry-run 2>&1); rc=$?
has "$out" "would re-place  $E" && ! grep -q 'edited after placing' "$HO/$E" \
  && ok "--dry-run names the re-placement and changes nothing" || bad "dry run wrong" "rc=$rc: $out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && cmp -s "$STG/$E" "$HO/$E" && [ "$(commits)" -eq $((before + 1)) ] \
  && has "$(git -C "$R" log -1 --format=%s)" "re-place $E" && has "$out" "re-placed       $E" \
  && ok "re-places a staged copy edited after its placement, in one commit" || bad "not re-placed" "rc=$rc: $out"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$E" ] && has "$(cat "$STATE/alpha-canonical.handoff")" 'set-at 1222222222' \
  && ok "repoints a pointer naming the staging copy, keeping its set-at" || bad "pointer not repointed" "$(cat "$STATE/alpha-canonical.handoff")"
# A placement committed before 2026-12-06 has the old subject, `handoffs: place ...`; it is still
# a placement, so its staged copy edited since is re-placed, not left for a hand merge.
setup
placed_at "2026-01-01T00:00:00Z"
GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" git -C "$R" commit -q --amend -m "handoffs: place $E from staging"
printf 'edited after placing\n' >> "$STG/$E"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -q 'edited after placing' "$HO/$E" \
  && ok "a placement under the old subject still counts as a placement" || bad "old-subject placement not recognized" "rc=$rc: $out"
lint_head && ok "the re-placement commit is a Conventional Commit" \
  || bad "the re-placement commit fails commit-msg-lint" "$(git -C "$R" log -1 --format=%s): $lint_out"
# Seat names run long (keystone-groove-canonical's handoffs are 49 characters, exactly at the old
# limit), and the body line naming a re-placed file must still fit commitlint's 100-character line
# limit. Reported from the work machine 2026-12-08: a re-placement's commit was refused there and the
# handoff stayed unplaced. A 56-character name is the case.
setup
K=2026-09-28-1200-a-longer-named-project-canonical-park.md
handoff "$STG/$K" 2026-09-01-0900-alpha-canonical-park.md
GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" GIT_AUTHOR_DATE="2026-01-01T00:00:00Z" "$TOOL" place >/dev/null 2>&1
printf 'edited after placing\n' >> "$STG/$K"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -q 'edited after placing' "$HO/$K" && lint_head \
  && ok "a re-placement with a real-length seat name is a Conventional Commit" \
  || bad "a long-name re-placement fails commit-msg-lint" "rc=$rc: $out $lint_out"
setup
placed_at "2026-01-01T00:00:00Z"
printf '\n> amended in the repository\n' >> "$HO/$E"; GIT_COMMITTER_DATE=2026-01-02T00:00:00Z git -C "$R" commit -q -am "amend the placed copy"
printf 'edited after placing\n' >> "$STG/$E"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" "NEEDS-JUDGMENT  $E" && grep -q 'amended in the repository' "$HO/$E" && ! grep -q 'edited after placing' "$HO/$E" \
  && ok "leaves a placed copy amended since its placement, and says so" || bad "overwrote an amended placed copy" "rc=$rc: $out"
setup
placed_at "2026-01-01T00:00:00Z"
printf 'uncommitted edit\n' >> "$HO/$E"
printf 'edited after placing\n' >> "$STG/$E"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" "NEEDS-JUDGMENT  $E" && grep -q 'uncommitted edit' "$HO/$E" \
  && ok "leaves a placed copy with uncommitted changes, and says so" || bad "overwrote uncommitted work" "rc=$rc: $out"
setup
placed_at "2030-01-01T00:00:00Z"
printf 'an old draft\n' >> "$STG/$E"
touch -t 202901010000 "$STG/$E"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'nothing to place' && ! grep -q 'an old draft' "$HO/$E" \
  && ok "a staging copy older than its placement is a stale draft, not an edit" || bad "re-placed a stale draft" "rc=$rc: $out"

# Another session holds the repository's index.lock. Measured: the copy was left uncommitted and the next
# `place` said "placed nothing". The tool retries for a few seconds, and if the lock outlasts that it takes
# back exactly what it did, so a later `place` still has the handoff to place.
# A `git` shim ahead of the real one fails the named subcommand the way a held lock does, a counted number
# of times (a file holds the count); `real` is the git the shim hands everything else to.
printf '\n== a held index.lock: retried, and rolled back when it outlasts the retries ==\n'
REALGIT=$(command -v git)
lockshim() { # <subcommand> <failures>
  mkdir -p "$TMP/case/shim"
  printf '%s\n' "$2" > "$TMP/case/shim/left"
  cat > "$TMP/case/shim/git" <<SHIM
#!/bin/sh
for a in "\$@"; do
  if [ "\$a" = "$1" ]; then
    n=\$(cat "$TMP/case/shim/left")
    if [ "\$n" -gt 0 ]; then
      printf '%s\n' \$((n - 1)) > "$TMP/case/shim/left"
      echo "fatal: Unable to create '$R/.git/index.lock': File exists." >&2
      exit 128
    fi
    break
  fi
done
exec "$REALGIT" "\$@"
SHIM
  chmod +x "$TMP/case/shim/git"
}
L=2026-09-29-1000-alpha-canonical-park.md
lockcase() { setup; handoff "$STG/$L" 2026-09-01-0900-alpha-canonical-park.md
  printf '%s\n# set-at 3333333333\n' "$STG/$L" > "$STATE/alpha-canonical.handoff"
  export FLEET_PLACE_LOCK_STEP=0.01; }

lockcase; lockshim commit 2
out=$(PATH="$TMP/case/shim:$PATH" "$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$L" ] && [ "$(commits)" = 2 ] && has "$out" "committed" \
  && ok "a lock held for two tries is waited out: placed and committed" || bad "did not retry a held lock" "rc=$rc: $out"

lockcase; lockshim commit 99
before=$(commits)
out=$(PATH="$TMP/case/shim:$PATH" "$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'index.lock' && [ ! -e "$HO/$L" ] && [ -f "$STG/$L" ] && [ "$(commits)" = "$before" ] \
  && ok "a lock that outlasts the retries exits non-zero, names it, and removes the copy it made" \
  || bad "lock outlasted the retries" "rc=$rc: $out"
[ -z "$(git -C "$R" diff --cached --name-only)" ] && ok "...and leaves nothing staged" \
  || bad "left the copy staged" "$(git -C "$R" diff --cached --name-only)"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$STG/$L" ] && ok "...and the pointer where it was" \
  || bad "moved the pointer of a handoff it rolled back" ""
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$L" ] && ! has "$out" 'placed nothing' && [ "$(commits)" = $((before + 1)) ] \
  && ok "a later place, lock gone, places it" || bad "a later place did not place it" "rc=$rc: $out"

# A real lock file, held from the start: git itself refuses the `add`.
lockcase; : > "$R/.git/index.lock"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'index.lock' && [ ! -e "$HO/$L" ] && [ -f "$R/.git/index.lock" ] \
  && ok "a real held lock: exit non-zero, the copy removed, the other session's lock left alone" \
  || bad "real held lock" "rc=$rc: $out"
rm -f "$R/.git/index.lock"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$L" ] && [ "$(commits)" = $((before + 1)) ] \
  && ok "...and a later place places it" || bad "later place after a real lock" "rc=$rc: $out"

# A re-placement that cannot commit restores the committed copy, not just removes the new one.
lockcase; E2=2026-09-28-1300-alpha-canonical-park.md
handoff "$STG/$E2" 2026-09-01-0900-alpha-canonical-park.md
GIT_COMMITTER_DATE=2026-01-01T00:00:00Z GIT_AUTHOR_DATE=2026-01-01T00:00:00Z "$TOOL" place >/dev/null 2>&1
printf 'edited after placing\n' >> "$STG/$E2"
lockshim commit 99
before_text=$(cat "$HO/$E2")
out=$(PATH="$TMP/case/shim:$PATH" "$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ "$(cat "$HO/$E2")" = "$before_text" ] && [ -z "$(git -C "$R" diff --cached --name-only)" ] \
  && ok "a rolled-back re-placement restores the committed copy" || bad "re-placement rollback" "rc=$rc: $out"
unset FLEET_PLACE_LOCK_STEP

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
