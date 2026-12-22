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
  # The list of the handoff's parts is a fixture with names of its own, so a case passes only when
  # `stage` reads the names from the file it is pointed at.
  FORMS="$TMP/case/forms.json"
  printf '{"forms": {"handoff": {"parts": ["First part", "Second part", "Third part"], "max_lines": 20}}}\n' > "$FORMS"
  export HANDING_OVER_WORK_FORMS="$FORMS"
}
# A handoff in the form of the fixture list: each part a heading with a line under it.
# The line a park carries so that `follow` can read what follows it (the form of it: skill parking-and-handoff).
FOLLOWLINE='**What follows this park: (1) refresh now.**'
handoff() { # <file> <supersedes or ''>
  { printf '# Park\n\n'; [ -n "$2" ] && printf '**Parked.** Supersedes `%s`.\n' "$2"
    printf '%s\n' "$FOLLOWLINE"
    printf '\n## First part\nbody\n\n## Second part\nbody\n\n## Third part\nbody\n'; } > "$1"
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
printf '#!/bin/sh\nprintf "%%s\\n" "$1" > "%s"\ncp "$1" "%s"\ngrep -q BADWORD "$1" && { echo "draft.md:3: BADWORD ==> fixed"; exit 1; }\nexit 0\n' "$TMP/case/checked" "$TMP/case/seen" > "$CHK"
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
given=$(cat "$TMP/case/checked" 2>/dev/null)
[ "$given" != "$SRC" ] && [ "${given##*/}" = "${SRC##*/}" ] && [ ! -e "$given" ] && cmp -s "$TMP/case/seen" "$SRC" \
  && ok "hands the check a copy of the draft, under its name, and removes it" \
  || bad "the check was not given a copy of the draft" "$given"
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

# `stage` refuses a draft that lacks the form the list names, so its author fixes it while the draft
# is still theirs. Each refusal case differs from a good draft by one defect.
BP=2026-09-01-0900-alpha-canonical-park.md
prep() { # a fresh world, the pointer on a placed handoff, and the draft's path in $SRC
  setup
  SRC="$TMP/case/draft.md"; PTR="$STATE/alpha-canonical.handoff"
  printf '%s\n# set-at 1000000000\n' "$HO/$BP" > "$PTR"
}
sec() { printf '\n%s %s\n' "$1" "$2"; [ -n "${3:-}" ] && printf '%s\n' "$3"; return 0; }
draft() { # <section text>...: the draft in $SRC, naming its predecessor
  { printf '# Park\n\nSupersedes `%s`.\n' "$BP"; [ -z "$FOLLOWLINE" ] || printf '%s\n' "$FOLLOWLINE"
    for t in "$@"; do printf '%s\n' "$t"; done; } > "$SRC"
}
longtail() { for i in $(seq 1 30); do echo "line $i"; done; }
# Start from the same state each time, so a draft wrongly staged cannot change the next case.
reset() { rm -f "${STG:?}"/*; printf '%s\n# set-at 1000000000\n' "$HO/$BP" > "$PTR"; }
# The draft in $SRC must be refused, with the text $2 in the message, nothing staged and the pointer as it was.
refused() { # <label> <text> [stage options]
  reset
  out=$("$TOOL" stage alpha-canonical "$SRC" "${@:3}" 2>&1); rc=$?
  [ "$rc" -ne 0 ] && [ -z "$(find "$STG" -name '*.md')" ] && [ "$(cat "$PTR")" = "$(printf '%s\n# set-at 1000000000' "$HO/$BP")" ] \
    && has "$out" "$2" && ok "$1" || bad "$1" "rc=$rc: $out"
}
prep
good1=$(sec '##' 'First part' 'x'); good2=$(sec '##' 'Second part' 'x'); good3=$(sec '##' 'Third part' 'x')

printf '\n== stage refuses a draft that is not in the handoff form ==\n'
draft "$good1" "$good3"
refused "a missing part is refused, and named" 'Second part'
draft "$good1" "$good2" "$(sec '##' 'Third part')"
refused "an empty section is refused, and named" 'Third part'
draft "$good1" "$good2" "$(sec '##' 'Third part' '   ')"
refused "a section of blank lines is empty" 'Third part'
draft "$good3" "$good2" "$good1"
refused "parts out of order are refused" 'order'
draft "$good1" "$good2" "$good3" "$(longtail)"
refused "a draft over the line limit is refused, giving its count and the limit" 'has 43 lines'
has "$out" 'at most 20' && ok "and the limit" || bad "the limit is not stated" "$out"
draft "$good1" "$good2" "$(sec '#' 'Third part' 'x')"
refused "a part at heading level 1 does not count" 'Third part'
draft "$good1" "$good2" "$(sec '#####' 'Third part' 'x')"
refused "a part at heading level 5 does not count" 'Third part'
draft "$good1" "$good2" "$(sec '##' 'Third parts' 'x')"
refused "a heading that only starts with the part's name does not count" 'Third part'
draft "$good1" "$good2" "$(sec '##' 'Third part: x' 'x')"
refused "a heading with more words than the part's name does not count" 'Third part'
draft "$good1" "$good2" '```' "$(sec '##' 'Third part' 'x')" '```'
refused "a part heading inside a fenced code block does not count" 'Third part'
draft "$good1" "$good2" '~~~~' "$(sec '##' 'Third part' 'x')" '~~~' "$(sec '##' 'Third part' 'x')" '~~~~'
refused "a shorter fence inside a longer one does not close it" 'Third part'
refused "a checkpoint is checked as well as a park" 'Third part' --kind checkpoint
# A section ends at the next heading of its own level or higher, so a part's only content cannot be a sibling heading.
draft "$good1" "$good2" "$(sec '##' 'Third part')" "$(sec '##' 'Another' 'x')"
refused "a part followed straight away by another heading is empty" 'Third part'
# Every problem is reported in one message.
draft "$(sec '##' 'First part')" "$good3" "$(longtail)"
out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'First part' && has "$out" 'Second part' && has "$out" 'has 3[0-9] lines' && has "$out" 'handing-over-work' \
  && ok "reports an empty part, a missing part and the line count together" || bad "reported only some of the problems" "rc=$rc: $out"

printf '\n== stage accepts a draft in the handoff form ==\n'
prep; draft "$good1" "$good2" "$good3"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -n "$(find "$STG" -name '*-alpha-canonical-park.md')" ] \
  && ok "stages a draft that has every part in order" || bad "refused a draft in the form" "rc=$rc: $out"
prep
draft "$(sec '###' 'FIRST PART' 'x')" "$(sec '####' 'second part' 'x')" "$(sec '##' 'Third part' 'none')" "$(sec '##' 'An extra heading' 'y')" "$(sec '###' 'A subheading' 'z')" \
  "$(longtail | head -1)" "$(printf '\n\n\n\n\n\n\n\n\n\n\n\n')"
printf '   \n\t\n' >> "$SRC"
reset; out=$(FLEET_STAGE_STAMP=2026-09-28-1000 "$TOOL" stage alpha-canonical "$SRC" --kind checkpoint 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$STG/2026-09-28-1000-alpha-canonical-checkpoint.md" ] \
  && ok "accepts levels 3 and 4, any case, a section of only none, other headings, and trailing blank lines past the limit" \
  || bad "refused a draft in the form" "rc=$rc: $out"
prep
draft "$good1" "$(sec '##' 'Second part')" "$(sec '###' 'A subsection' 'only this')" "$good3"
out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a part whose content is a subsection under a deeper heading is not empty" || bad "refused a part holding a subsection" "rc=$rc: $out"
prep
{ printf '# Park\n\nSupersedes `%s`.\n%s\n' "$BP" "$FOLLOWLINE"; sec '##' 'First part' 'x'; sec '##' 'Second part' 'x'; printf '\n```\n'; sec '##' 'Third part' 'in a fence'; printf '```\n'; sec '##' 'Third part' 'x'; } > "$SRC"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a fenced heading is skipped and the real one after it counts" || bad "refused a draft with a fenced example" "rc=$rc: $out"
prep
{ printf '# Park\n\nSupersedes `%s`.\n%s\n' "$BP" "$FOLLOWLINE"; sec '##' 'First part' 'x'; printf '\n```\n## Second part\n```\n'; sec '##' 'Second part' 'x'; sec '##' 'Third part' 'x'; } > "$SRC"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$(cat "$STG"/*alpha-canonical-park.md)" 'Second part' && ok "a fence inside a part's section is content, and does not end it" || bad "refused a fence inside a section" "rc=$rc: $out"

printf '\n== stage refuses a park whose "What follows this park" line follow could not read ==\n'
# The line is read by the parser `follow` uses, so each case is one `follow` would refuse too.
prep
printf '{"forms": {"handoff": {"parts": ["First part", "Second part", "Third part"], "max_lines": 60}}}\n' > "$FORMS"
FOLLOWLINE=
draft "$good1" "$good2" "$good3"
refused "a park with no line is refused, naming the line" 'What follows this park'
has "$out" '\*\*What follows this park: (1) refresh now\.\*\*' && ok "and the exact opening to write" || bad "the opening is not given" "$out"
has "$out" '(1) is refresh now' && has "$out" '(2) is stop, brought back' && has "$out" '(3) is stop, with no return' \
  && ok "and what (1), (2) and (3) mean" || bad "the meanings are not given" "$out"
has "$out" 'held: the human is working live with this seat' && ok "and the held: marker for a seat the human is working with" || bad "the held: marker is not given" "$out"
FOLLOWLINE='**What follows this park: (1) refresh now.**'
draft "$good1" "$good2" "$good3"
# Line 15 is the last that counts: ten filler lines before the line, plus the title and Supersedes lines.
filler() { for i in $(seq 1 "$1"); do printf 'filler %s\n' "$i"; done; }
{ printf '# Park\n\nSupersedes `%s`.\n' "$BP"; filler 11; printf '%s\n' "$FOLLOWLINE"; for t in "$good1" "$good2" "$good3"; do printf '%s\n' "$t"; done; } > "$SRC"
sed -n 15p "$SRC" | grep -q 'What follows this park' || bad "the fixture's line is not on line 15" "$(sed -n 15p "$SRC")"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "control: the line on line 15 is read" || bad "a line on line 15 was refused" "rc=$rc: $out"
{ printf '# Park\n\nSupersedes `%s`.\n' "$BP"; filler 12; printf '%s\n' "$FOLLOWLINE"; for t in "$good1" "$good2" "$good3"; do printf '%s\n' "$t"; done; } > "$SRC"
sed -n 16p "$SRC" | grep -q 'What follows this park' || bad "the fixture's line is not on line 16" "$(sed -n 16p "$SRC")"
refused "a line on line 16, past the limit, is refused" 'first 15 lines'
FOLLOWLINE='- **What follows this park: (1) refresh now.**'
draft "$good1" "$good2" "$good3"
refused "a line that is a list item is refused" 'What follows this park'
FOLLOWLINE='**What follows this park: (4) refresh now.**'
draft "$good1" "$good2" "$good3"
refused "a number that is not 1, 2 or 3 is refused" 'What follows this park'
FOLLOWLINE='**What follows this park: (1) refresh now.**
**What follows this park: (2) stop, brought back tomorrow.**'
draft "$good1" "$good2" "$good3"
refused "two lines are refused, because follow cannot tell which to obey" 'more than one'
FOLLOWLINE=
draft "$good1" "$good3"
refused "a missing part and a missing line are listed together" 'Second part'
has "$out" 'What follows this park' && ok "... with the line problem beside the part problem" || bad "the line problem is not listed" "$out"
draft "$good1" "$good2" "$good3"
reset; out=$(FLEET_STAGE_STAMP=2026-09-28-1010 "$TOOL" stage alpha-canonical "$SRC" --kind checkpoint 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$STG/2026-09-28-1010-alpha-canonical-checkpoint.md" ] && ok "a checkpoint needs no such line" || bad "a checkpoint was refused for the line" "rc=$rc: $out"
FOLLOWLINE='**What follows this park: (2) stop, brought back tomorrow morning, held: the human is working live with this seat.**'
draft "$good1" "$good2" "$good3"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a line carrying held: is read, since stage checks the form of the line and not its meaning" || bad "a line with held: was refused" "rc=$rc: $out"
! has "$out" 'warning' && ok "... and gives no warning, since the line itself holds the seat" || bad "a held line was warned of" "$out"

printf '\n== stage warns of a held marker below the "What follows this park" line ==\n'
# `follow` reads the hold only on that line, so a marker on the next line holds nothing.
for below in 'held: the human is working live with this seat.' 'Jeremy is working live with this seat.'; do
  FOLLOWLINE="**What follows this park: (1) refresh now.**
$below"
  prep; draft "$good1" "$good2" "$good3"
  reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
  [ "$rc" -eq 0 ] && [ -n "$(find "$STG" -name '*.md')" ] && ok "a marker below the line is staged, not refused ($below)" || bad "a marker below the line was refused" "rc=$rc: $out"
  has "$out" 'warning  stage: line 5 says the seat is held' && has "$out" "$below" && has "$out" 'Move the marker onto that line' \
    && ok "... with a warning naming the line, quoting it, and saying to move it" || bad "no warning for a marker below the line" "$out"
done
FOLLOWLINE='**What follows this park: (1) refresh now.**
Jeremy is not working live with this seat tonight.'
prep; draft "$good1" "$good2" "$good3"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ! has "$out" 'warning' && ok "a line below saying the human is not working live gives no warning" || bad "a negated line was warned of" "rc=$rc: $out"
FOLLOWLINE='**What follows this park: (1) refresh now.**'
prep
printf '{"forms": {"handoff": {"parts": ["First part", "Second part", "Third part"], "max_lines": 60}}}\n' > "$FORMS"
{ printf '# Park\n\nSupersedes `%s`.\n%s\n' "$BP" "$FOLLOWLINE"; filler 11; printf 'held: the human is working live with this seat.\n'; for t in "$good1" "$good2" "$good3"; do printf '%s\n' "$t"; done; } > "$SRC"
sed -n 16p "$SRC" | grep -q '^held:' || bad "the fixture's marker is not on line 16" "$(sed -n 16p "$SRC")"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ! has "$out" 'warning' && ok "a marker past the first 15 lines gives no warning" || bad "a marker on line 16 was warned of" "rc=$rc: $out"
FOLLOWLINE='**What follows this park: (1) refresh now.**'
# Without the file that reads the line, the check cannot run, and a check that does not run must refuse.
prep; draft "$good1" "$good2" "$good3"
reset; out=$(FLEET_CANONICALS_QUEUE="$TMP/case/no-such-queue" "$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ -z "$(find "$STG" -name '*.md')" ] && has "$out" 'cannot be checked' \
  && ok "with the queue file that reads the line missing, a park is refused, and nothing staged" || bad "the check was skipped without its parser" "rc=$rc: $out"

printf '\n== stage reads the names and the limit only from the list ==\n'
prep; draft "$good1" "$good2" "$good3"
printf '{"forms": {"handoff": {"parts": ["First part", "Second part", "Third part"], "max_lines": 5}}}\n' > "$FORMS"
refused "a smaller limit in the list refuses the same draft" 'at most 5'
printf '{"forms": {"handoff": {"parts": ["Alpha", "Beta"], "max_lines": 20}, "order": {"parts": ["Why"]}}}\n' > "$FORMS"
refused "other names in the list are the ones required" 'Alpha'
has "$out" 'Beta' && ok "and each is named" || bad "the second name is missing" "$out"
for broken in '' 'not json' '[]' '{"forms": {}}' '{"forms": {"handoff": {"parts": []}}}' '{"forms": {"handoff": {"parts": ["a"]}}}' \
  '{"forms": {"handoff": {"parts": ["a"], "max_lines": "ten"}}}' '{"forms": {"handoff": {"parts": [1], "max_lines": 9}}}' \
  '{"forms": {"handoff": {"parts": ["a"], "max_lines": 0}}}'; do
  printf '%s' "$broken" > "$FORMS"
  refused "a list that cannot be used (${broken:-empty file}) refuses, naming the file" "$FORMS"
done
export HANDING_OVER_WORK_FORMS="$TMP/case/no-such-list.json"
refused "a missing list refuses, naming the file it needs, and moves no pointer" 'no-such-list.json'
has "$out" 'handing-over-work' && ok "and the skill" || bad "no pointer to the skill" "$out"
# The unreadable case is not reachable when the tests run as root, so it is skipped there.
if [ "$(id -u)" -ne 0 ]; then
  printf '{}' > "$TMP/case/locked.json"; chmod 000 "$TMP/case/locked.json"; export HANDING_OVER_WORK_FORMS="$TMP/case/locked.json"
  refused "a list that cannot be read refuses, naming the file" 'locked.json'
  chmod 600 "$TMP/case/locked.json"
fi
# With no variable, the list is where the tool's other config is: under XDG_CONFIG_HOME, else ~/.config.
unset HANDING_OVER_WORK_FORMS
mkdir -p "$TMP/case/xdg/handing-over-work"
printf '{"forms": {"handoff": {"parts": ["First part", "Second part", "Third part"], "max_lines": 20}}}\n' > "$TMP/case/xdg/handing-over-work/forms.json"
reset; out=$(XDG_CONFIG_HOME="$TMP/case/xdg" "$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "with no variable, the list is read from the config directory" || bad "default list path not read" "rc=$rc: $out"
prep; draft "$good1" "$good2" "$good3"; unset HANDING_OVER_WORK_FORMS
reset; out=$(XDG_CONFIG_HOME="$TMP/case/empty-xdg" "$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'empty-xdg/handing-over-work/forms.json' && ok "with no list there, it refuses naming the default path" || bad "default path not named" "rc=$rc: $out"
reset; out=$(env -u XDG_CONFIG_HOME HOME="$TMP/case/empty-home" "$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'empty-home/.config/handing-over-work/forms.json' && ok "and under the home directory when XDG_CONFIG_HOME is unset" || bad "home default not named" "rc=$rc: $out"

printf '\n== stage with the shipped list ==\n'
prep
export HANDING_OVER_WORK_FORMS="$(cd "$(dirname "$0")/.." && pwd)/dot_config/handing-over-work/forms.json"
handoff "$SRC" "$BP"
refused "a draft without the shipped list's parts is refused, naming the first" 'What follows'
{ printf '# Park\n\nSupersedes `%s`.\n%s\n' "$BP" "$FOLLOWLINE"; for p in 'What follows' 'Read first' 'Next step' 'Not written elsewhere'; do sec '##' "$p" x; done; } > "$SRC"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a draft with the shipped list's four parts is staged" || bad "the shipped list refused a good draft" "rc=$rc: $out"

printf '\n== the form check runs after the canonical check and before the configured check ==\n'
prep
draft
out=$("$TOOL" stage no-such-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'not a declared canonical' && ok "an unknown canonical is refused first" || bad "form check ran before the canonical check" "rc=$rc: $out"
out=$("$TOOL" stage alpha-canonical "$TMP/case/no-such-draft.md" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'no such file' && ok "a missing draft file is refused first" || bad "no file message" "rc=$rc: $out"
printf '#!/bin/sh\ntouch "%s"\n' "$TMP/case/check-ran" > "$TMP/case/check"; chmod +x "$TMP/case/check"
export FLEET_STAGE_CHECK="$TMP/case/check"
refused "a draft without the form is refused ..." 'First part'
[ ! -e "$TMP/case/check-ran" ] && ok "... before the configured check runs" || bad "the configured check ran first"
draft "$good1" "$good2" "$good3"
reset; out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -e "$TMP/case/check-ran" ] && ok "a draft in the form goes on to the configured check" || bad "the configured check did not run" "rc=$rc: $out"

printf '\n== the help says stage checks the form ==\n'
help=$("$TOOL" --help 2>&1)
has "$help" 'HANDING_OVER_WORK_FORMS' && has "$help" 'handing-over-work' && ok "the help names the list, its variable and the skill" || bad "help omits the form check" "$help"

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

printf '\n== place --seat places that seat'"'"'s staged handoffs and no other file ==\n'
# `request refresh` runs `place --seat <name>` before it writes the request, so a refresh moves only the
# refreshed seat's handoffs. A declared name that extends the seat's own (alpha-canonical-extra) is
# another seat, not a handoff of alpha-canonical's.
setup
printf 'alpha-canonical\nalpha-canonical-extra\nbeta-canonical\n' > "$TMP/case/roster"
S1=2026-09-27-1200-alpha-canonical-park.md; S2=2026-09-27-1300-alpha-canonical-checkpoint.md
SX=2026-09-27-1200-alpha-canonical-extra-park.md; SB=2026-09-27-1200-beta-canonical-park.md
handoff "$STG/$S1" 2026-09-01-0900-alpha-canonical-park.md
handoff "$STG/$S2" "$S1"
handoff "$STG/$SX" ''; handoff "$STG/$SB" ''
printf 'a draft\n' > "$STG/notes-draft.md"
printf '%s\n# set-at 1111111111\n' "$STG/$S2" > "$STATE/alpha-canonical.handoff"
printf '%s\n# set-at 1111111112\n' "$STG/$SB" > "$STATE/beta-canonical.handoff"
before=$(commits)
out=$("$TOOL" place --seat alpha-canonical 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/$S1" ] && [ -f "$HO/$S2" ] && [ "$(commits)" = $((before + 2)) ] \
  && ok "places the seat's two staged handoffs, in order" || bad "the seat's handoffs were not placed" "rc=$rc: $out"
[ ! -e "$HO/$SX" ] && [ ! -e "$HO/$SB" ] && ! has "$out" 'NEEDS-JUDGMENT' \
  && ok "leaves another seat's handoff, a longer name's and a draft alone, unreported" \
  || bad "place --seat touched or reported another file" "$out"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/$S2" ] \
  && [ "$(first_line "$STATE/beta-canonical.handoff")" = "$STG/$SB" ] \
  && ok "repoints the seat, and no other" || bad "pointers" "$(cat "$STATE"/*.handoff)"
before=$(commits)
out=$("$TOOL" place --seat gamma-canonical 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'gamma-canonical' && [ "$(commits)" = "$before" ] && [ ! -e "$HO/$SB" ] \
  && ok "refuses a seat that is not declared, placing nothing" || bad "an undeclared seat" "rc=$rc: $out"
out=$("$TOOL" place --seat 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" '--seat' && ok "refuses --seat with no name" || bad "--seat with no name" "rc=$rc: $out"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
