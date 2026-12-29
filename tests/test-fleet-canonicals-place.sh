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
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
# No machine-global git config, so none of its commit hooks or signing settings reach the scratch
# repositories below.
. "$(dirname "$0")/git-isolate.sh"

TOOL="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_fleet-canonicals"
export FLEET_HELP_TEXT="${TOOL%/bin/*}/share/fleet-canonicals/help.txt"
# The fleet's Conventional Commit check: a repository whose commit path runs it refused the
# placement commit's old subject, `handoffs: place ...` (2026-12-06), so every placement commit is
# held to it here.
LINT="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_commit-msg-lint"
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
  AO="$HO/alpha-canonical.md"; BO="$HO/beta-canonical.md"   # a seat's one file in the handoffs directory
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

printf '\n== places a handoff as the seat'"'"'s one file, and repoints with the ORIGINAL stamp ==\n'
setup
A=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$A" ''
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
# Unrelated work already in the index must not ride along in the placement commit.
printf 'unrelated\n' > "$R/other.md"; git -C "$R" add other.md
cp "$STG/$A" "$TMP/case/first.orig"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && cmp -s "$TMP/case/first.orig" "$AO" && [ ! -e "$HO/$A" ] \
  && ok "copies the staged file into handoffs/ verbatim, as <seat>.md and not under its dated name" || bad "not placed" "rc=$rc: $out"
git -C "$R" ls-files --error-unmatch "program/handoffs/alpha-canonical.md" >/dev/null 2>&1 && [ "$(commits)" = 2 ] \
  && ok "commits the placed file" || bad "no commit of the placed file" "$out"
lint_head && ok "the placement commit is a Conventional Commit" \
  || bad "the placement commit fails commit-msg-lint" "$(git -C "$R" log -1 --format=%s): $lint_out"
names=$(git -C "$R" show --name-only --format= HEAD)
has "$names" other.md \
  && bad "committed unrelated staged work" "the placement commit must hold only placed handoffs" \
  || ok "the commit holds only the placed handoff"
[ -f "$HO/2026-09-01-0900-alpha-canonical-park.md" ] && ok "an old dated handoff stays where it is" || bad "touched an old dated handoff" ""
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$AO" ] \
  && ok "repoints the canonical at the seat's one file" || bad "pointer not moved" "$(cat "$STATE/alpha-canonical.handoff")"
ptr=$(cat "$STATE/alpha-canonical.handoff")
has "$ptr" '^# set-at 1111111111$' \
  && ok "keeps the pointer's original set-at stamp" \
  || bad "restamped the pointer" "a fresh stamp defeats the freshness gate: $ptr"

printf '\n== a second park replaces the file, and Git keeps the first ==\n'
B=2026-09-28-0900-alpha-canonical-park.md
handoff "$STG/$B" ''; printf 'second park\n' >> "$STG/$B"
cp "$STG/$B" "$TMP/case/second.orig"
printf '%s\n# set-at 3333333333\n' "$STG/$B" > "$STATE/alpha-canonical.handoff"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && cmp -s "$TMP/case/second.orig" "$AO" && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$AO" ] \
  && has "$(cat "$STATE/alpha-canonical.handoff")" 'set-at 3333333333' \
  && ok "the file now holds the second park, and the pointer still names it with its stamp" || bad "not replaced" "rc=$rc: $out"
[ "$(git -C "$R" rev-list --count HEAD -- program/handoffs/alpha-canonical.md)" = 2 ] \
  && git -C "$R" show HEAD~1:program/handoffs/alpha-canonical.md | cmp -s - "$TMP/case/first.orig" \
  && ok "the first park is in the file's history" || bad "history lost" "$(git -C "$R" log --oneline)"
# Placing took the staging copies that are in the file's history; another place has nothing to do.
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ ! -e "$STG/$A" ] && [ ! -e "$STG/$B" ] && has "$out" 'nothing to place' && grep -q 'second park' "$AO" \
  && ok "staging copies whose content is in the file's history are removed, and the file is not touched" || bad "staging not pruned" "$(ls "$STG")"

printf '\n== several parks staged together are placed oldest first, one commit each ==\n'
setup
handoff "$STG/2026-09-27-1200-alpha-canonical-park.md" ''; printf 'one\n' >> "$STG/2026-09-27-1200-alpha-canonical-park.md"
handoff "$STG/2026-09-27-1300-alpha-canonical-park.md" ''; printf 'two\n' >> "$STG/2026-09-27-1300-alpha-canonical-park.md"
handoff "$STG/2026-09-27-1400-alpha-canonical-park.md" ''; printf 'three\n' >> "$STG/2026-09-27-1400-alpha-canonical-park.md"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
subjects=$(git -C "$R" log -3 --reverse --format=%s)
expect=$(printf 'docs(handoffs): place %s from staging\n' 2026-09-27-1200-alpha-canonical-park.md \
  2026-09-27-1300-alpha-canonical-park.md 2026-09-27-1400-alpha-canonical-park.md)
[ "$rc" -eq 0 ] && [ "$(commits)" = $((before + 3)) ] && [ "$subjects" = "$expect" ] \
  && ok "three parks, three commits, oldest first, each naming its staged file" \
  || bad "a many-file placement is not one commit per file in order" "rc=$rc: $subjects"
lint_ok=1
for i in 0 1 2; do
  git -C "$R" log -1 --skip="$i" --format=%B | python3 "$LINT" - >/dev/null 2>&1 || lint_ok=0
done
[ "$lint_ok" = 1 ] && ok "each placement commit passes commit-msg-lint" \
  || bad "a placement commit fails commit-msg-lint" "$subjects"
names=$(git -C "$R" show --name-only --format= HEAD)
[ "$names" = "program/handoffs/alpha-canonical.md" ] && grep -q three "$AO" \
  && ok "each commit holds only the seat's file, and the last park is what it holds" || bad "a placement commit holds other files" "$names"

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
handoff "$STG/$A" ''; printf 'REFUSE-ME\n' >> "$STG/$A"
handoff "$STG/$B" ''
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
printf '%s\n# set-at 2222222222\n' "$STG/$B" > "$STATE/beta-canonical.handoff"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -f "$BO" ] && [ "$(commits)" = $((before + 1)) ] \
  && git -C "$R" ls-files --error-unmatch "program/handoffs/beta-canonical.md" >/dev/null 2>&1 \
  && ok "the other seat's handoff is placed and committed; exit 1" || bad "a refused file blocked the other" "rc=$rc: $out"
[ ! -e "$AO" ] && [ -f "$STG/$A" ] && [ -z "$(git -C "$R" diff --cached --name-only)" ] \
  && has "$out" "NOT-PLACED.*$A" && has "$out" 'test gate' \
  && ok "the refused handoff is taken back, unstaged, left in staging, and named with git's reason" \
  || bad "the refused handoff was not taken back cleanly" "rc=$rc: $out; index: $(git -C "$R" diff --cached --name-only)"
[ "$(first_line "$STATE/beta-canonical.handoff")" = "$BO" ] \
  && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$STG/$A" ] \
  && ok "only the placed handoff's pointer moves" \
  || bad "pointers" "alpha: $(first_line "$STATE/alpha-canonical.handoff"); beta: $(first_line "$STATE/beta-canonical.handoff")"
# The gate's cause fixed, a later place places it.
sed -i.bak '/REFUSE-ME/d' "$STG/$A"; rm -f "${STG:?}/${A:?}.bak"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$AO" ] && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$AO" ] \
  && ok "...and once fixed, a later place places it" || bad "later place after a refusal" "rc=$rc: $out"

printf '\n== a later park of a seat whose earlier park was refused stays in staging too ==\n'
# Placed alone, it would be replaced by the earlier park at the next place.
setup
cat > "$TMP/case/nohooks/pre-commit" <<'HOOK'
#!/bin/sh
for f in $(git diff --cached --name-only); do
  if grep -q REFUSE-ME "$f" 2>/dev/null; then echo "test gate: $f holds REFUSE-ME" >&2; exit 1; fi
done
HOOK
chmod +x "$TMP/case/nohooks/pre-commit"
C=2026-09-27-1200-alpha-canonical-park.md; D=2026-09-27-1300-alpha-canonical-park.md
handoff "$STG/$C" ''; printf 'REFUSE-ME\n' >> "$STG/$C"
handoff "$STG/$D" ''
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ ! -e "$AO" ] && [ -f "$STG/$D" ] && [ "$(commits)" = "$before" ] \
  && has "$out" "NOT-PLACED.*$D.*earlier handoff of alpha-canonical, $C" \
  && ok "the later park is not placed, and says which earlier one held it back" \
  || bad "a later park of a refused one was placed" "rc=$rc: $out"

printf '\n== the chain is Git history: no Supersedes line, no BROKEN-CHAIN ==\n'
setup
D=2026-09-27-1400-beta-canonical-park.md
handoff "$STG/$D" 2026-09-20-0100-beta-canonical-park.md      # names a file nowhere
printf '%s\n# set-at 2222222222\n' "$STG/$D" > "$STATE/beta-canonical.handoff"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$BO" ] && ! has "$out" 'BROKEN-CHAIN' \
  && ok "a Supersedes line naming a missing file no longer holds a placement back" || bad "dangling Supersedes refused" "rc=$rc: $out"
setup
handoff "$STG/$D" ''
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$BO" ] \
  && ok "a handoff with no Supersedes line is placed" || bad "no Supersedes line refused" "rc=$rc: $out"
out=$("$TOOL" place --accept-broken-chain 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'unknown argument' \
  && ok "--accept-broken-chain is gone" || bad "retired option still accepted" "rc=$rc: $out"

printf '\n== a pointer that names an old dated handoff still resolves ==\n'
setup
printf '%s\n# set-at 1000000000\n' "$HO/2026-09-01-0900-alpha-canonical-park.md" > "$STATE/alpha-canonical.handoff"
out=$("$TOOL" handoff alpha-canonical 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$HO/2026-09-01-0900-alpha-canonical-park.md" ] \
  && ok "handoff prints the dated file" || bad "dated pointer did not resolve" "rc=$rc: $out"
handoff "$STG/$A" ''
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$HO/2026-09-01-0900-alpha-canonical-park.md" ] \
  && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/2026-09-01-0900-alpha-canonical-park.md" ] \
  && ok "placing a staged park leaves the dated file, and the pointer of a seat that did not stage it, alone" || bad "dated pointer disturbed" "rc=$rc: $out"

printf '\n== a placed copy with uncommitted changes is not overwritten ==\n'
setup
handoff "$STG/$A" ''
printf 'x\n' > "$AO"; git -C "$R" add "$AO"; git -C "$R" commit -q -m 'docs(handoffs): earlier'
printf 'hand edit\n' >> "$AO"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" 'NOT-PLACED.*uncommitted changes' && grep -q 'hand edit' "$AO" && [ -f "$STG/$A" ] \
  && ok "refused, the edit kept, the staged copy kept" || bad "overwrote uncommitted work" "rc=$rc: $out"

printf '\n== an untracked file at the placed name is not overwritten ==\n'
setup
handoff "$STG/$A" ''
printf 'hand-written\n' > "$AO"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" 'NOT-PLACED.*is in no commit' && grep -q 'hand-written' "$AO" && [ -f "$STG/$A" ] \
  && ok "refused, the untracked text kept, the staged copy kept" || bad "overwrote an untracked file" "rc=$rc: $out"
cp "$STG/$A" "$AO"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && git -C "$R" ls-files --error-unmatch -- "$AO" >/dev/null 2>&1 \
  && ok "what an interrupted run left there is placed and committed" || bad "stuck on its own copy" "rc=$rc: $out"
setup
handoff "$STG/$A" ''; printf 'the older one\n' >> "$STG/$A"
NEWER=2099-01-01-0000-alpha-canonical-park.md
handoff "$STG/$NEWER" ''; printf 'the newer one\n' >> "$STG/$NEWER"
cp "$STG/$NEWER" "$AO"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -q 'the newer one' "$AO" && git -C "$R" diff --quiet HEAD -- "$AO" \
  && [ "$(git -C "$R" log --format=%h -- "$AO" | wc -l)" -eq 2 ] \
  && ok "placements made with place-commit off are committed in order once it is on" || bad "stuck on, or reordered, its own placements" "rc=$rc: $out"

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
A=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$A" ''
printf '%s\n# set-at 1111111111\n' "$STG/$A" > "$STATE/alpha-canonical.handoff"
before=$(commits); ptr_before=$(cat "$STATE/alpha-canonical.handoff")
out=$("$TOOL" place --dry-run 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" "would place.*$A.*alpha-canonical.md" && [ ! -e "$AO" ] && [ "$(commits)" = "$before" ] \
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
[ "$rc" -eq 0 ] && cmp -s "$SRC" "$AO" && [ "$(first_line "$STATE/alpha-canonical.handoff")" = "$AO" ] \
  && has "$(cat "$STATE/alpha-canonical.handoff")" "set-at $stamp" \
  && ok "place then moves it to <seat>.md and keeps the stamp stage recorded" || bad "stage -> place did not chain" "rc=$rc: $out"

printf '\n== stage records what follows the park (status shows it: test-fleet-canonicals.py) ==\n'
setup
printf 'alpha-canonical\n' > "$TMP/case/roster"; export CANONICAL_ROSTER="$TMP/case/roster"
SRC="$TMP/case/draft.md"
{ printf '# Park\n\n**What follows this park: (2) stop, back at 06:00.**\n\n## First part\nbody\n\n## Second part\nbody\n\n## Third part\nbody\n'; } > "$SRC"
out=$("$TOOL" stage alpha-canonical "$SRC" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$(cat "$STATE/alpha-canonical.follows" 2>/dev/null)" = '**What follows this park: (2) stop, back at 06:00.**' ] \
  && ok "a park leaves the seat's follow line in <seat>.follows" || bad "follow line not recorded" "rc=$rc: $out"
handoff "$TMP/case/ref.md" ''
"$TOOL" stage alpha-canonical "$TMP/case/ref.md" --kind checkpoint >/dev/null 2>&1
[ "$(cat "$STATE/alpha-canonical.follows" 2>/dev/null)" = '**What follows this park: (2) stop, back at 06:00.**' ] \
  && ok "a checkpoint leaves the record alone" || bad "checkpoint rewrote the record" "$(cat "$STATE/alpha-canonical.follows")"
sed -i.bak 's/(2) stop, back at 06:00/(3) stop, no return planned/' "$SRC"; rm -f "${SRC:?}.bak"
FLEET_STAGE_STAMP=2026-09-30-0700 "$TOOL" stage alpha-canonical "$SRC" >/dev/null 2>&1
[ "$(cat "$STATE/alpha-canonical.follows")" = '**What follows this park: (3) stop, no return planned.**' ] \
  && ok "the next park replaces the record" || bad "record not replaced" "$(cat "$STATE/alpha-canonical.follows")"
printf '# Park\n\n## First part\nx\n\n## Second part\nx\n\n## Third part\nx\n' > "$TMP/case/nofollow.md"
out=$(FLEET_STAGE_STAMP=2026-09-30-0800 "$TOOL" stage alpha-canonical "$TMP/case/nofollow.md" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'What follows this park' \
  && ok "a park with no follow line is still refused (the other checks stay)" || bad "follow check dropped" "rc=$rc: $out"

printf '\n== stage asks for no Supersedes line, and refuses what would break the fleet ==\n'
setup
printf '%s\n# set-at 1000000000\n' "$HO/2026-09-01-0900-alpha-canonical-park.md" > "$STATE/alpha-canonical.handoff"
handoff "$TMP/case/nochain.md" ''
out=$("$TOOL" stage alpha-canonical "$TMP/case/nochain.md" 2>&1); rc=$?
staged=$(find "$STG" -name '*.md')
[ "$rc" -eq 0 ] && [ -n "$staged" ] && ! grep -qi supersede <<< "$out" \
  && ok "stages a park that names no predecessor, over a pointer at an old dated handoff" \
  || bad "stage still asks for a Supersedes line" "rc=$rc: $out"
rm -f "${STG:?}"/*.md
out=$("$TOOL" stage no-such-canonical "$TMP/case/nochain.md" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'no-such-canonical' \
  && ok "refuses a name that is not a declared canonical" || bad "staged for an unknown canonical" "rc=$rc: $out"
# The timestamp is pinned so the overwrite case cannot flake across a minute boundary.
export FLEET_STAGE_STAMP=2026-09-27-1600
rm -f "$STATE/beta-canonical.handoff"; handoff "$TMP/case/first.md" ''
out=$("$TOOL" stage beta-canonical "$TMP/case/first.md" 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "a canonical with no pointer yet stages" || bad "first handoff refused" "rc=$rc: $out"
handoff "$TMP/case/second.md" ''
printf 'other\n' >> "$TMP/case/second.md"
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
[ "$rc" -eq 0 ] && cmp -s "$STG/$A" "$AO" && [ "$(commits)" = "$before" ] \
  && ok "copies the handoff and makes no commit" || bad "commit-off placement wrong" "rc=$rc: $out"
has "$out" 'not committed' && ok "says it did not commit" || bad "silent about the missing commit" "$out"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$AO" ] && has "$(cat "$STATE/alpha-canonical.handoff")" '^# set-at 1111111111$' \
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
[ "$rc" -eq 0 ] && [ -f "$AO" ] && [ "$(commits)" = 2 ] \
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
[ "$rc" -eq 0 ] && [ -f "$AO" ] && [ ! -e "$TMP/case/elsewhere/$A" ] \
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
export HANDING_OVER_WORK_FORMS="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}dot_config/handing-over-work/forms.json"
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
# Since there is one file for each seat, `place` no longer writes a dated name; a handoff placed that way
# before (and edited in staging since) is built by hand here, committed as a placement was.
placed_at() { # a dated placement of $E, its commit dated $1
  handoff "$STG/$E" ''
  cp "$STG/$E" "$HO/$E"; git -C "$R" add "$HO/$E"
  GIT_COMMITTER_DATE="$1" GIT_AUTHOR_DATE="$1" git -C "$R" commit -q -m "docs(handoffs): place $E from staging" -- "$HO/$E"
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
handoff "$STG/$K" ''
cp "$STG/$K" "$HO/$K"; git -C "$R" add "$HO/$K"
GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" GIT_AUTHOR_DATE="2026-01-01T00:00:00Z" git -C "$R" commit -q -m "docs(handoffs): place $K from staging" -- "$HO/$K"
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
[ "$rc" -eq 0 ] && [ -f "$AO" ] && [ "$(commits)" = 2 ] && has "$out" "committed" \
  && ok "a lock held for two tries is waited out: placed and committed" || bad "did not retry a held lock" "rc=$rc: $out"

lockcase; lockshim commit 99
before=$(commits)
out=$(PATH="$TMP/case/shim:$PATH" "$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'index.lock' && [ ! -e "$AO" ] && [ -f "$STG/$L" ] && [ "$(commits)" = "$before" ] \
  && ok "a lock that outlasts the retries exits non-zero, names it, and removes the copy it made" \
  || bad "lock outlasted the retries" "rc=$rc: $out"
[ -z "$(git -C "$R" diff --cached --name-only)" ] && ok "...and leaves nothing staged" \
  || bad "left the copy staged" "$(git -C "$R" diff --cached --name-only)"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$STG/$L" ] && ok "...and the pointer where it was" \
  || bad "moved the pointer of a handoff it rolled back" ""
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$AO" ] && ! has "$out" 'placed nothing' && [ "$(commits)" = $((before + 1)) ] \
  && ok "a later place, lock gone, places it" || bad "a later place did not place it" "rc=$rc: $out"

# A real lock file, held from the start: git itself refuses the `add`.
lockcase; : > "$R/.git/index.lock"
before=$(commits)
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'index.lock' && [ ! -e "$AO" ] && [ -f "$R/.git/index.lock" ] \
  && ok "a real held lock: exit non-zero, the copy removed, the other session's lock left alone" \
  || bad "real held lock" "rc=$rc: $out"
rm -f "$R/.git/index.lock"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ -f "$AO" ] && [ "$(commits)" = $((before + 1)) ] \
  && ok "...and a later place places it" || bad "later place after a real lock" "rc=$rc: $out"

# A placement that cannot commit restores the file it replaced, not just removes the new copy.
lockcase; E2=2026-09-28-1300-alpha-canonical-park.md
printf 'earlier park\n' > "$AO"; git -C "$R" add "$AO"; git -C "$R" commit -q -m 'docs(handoffs): earlier park'
handoff "$STG/$E2" ''
lockshim commit 99
out=$(PATH="$TMP/case/shim:$PATH" "$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ "$(cat "$AO")" = 'earlier park' ] && [ -z "$(git -C "$R" diff --cached --name-only)" ] \
  && [ -z "$(git -C "$R" status --porcelain -- "$AO")" ] \
  && ok "a rolled-back placement restores the file it replaced" || bad "placement rollback" "rc=$rc: $out"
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
[ "$rc" -eq 0 ] && has "$out" "placed .*$S1" && has "$(git -C "$R" log -1 --format=%B -- program/handoffs/alpha-canonical.md)" "placed: $S2" && [ "$(commits)" = $((before + 2)) ] \
  && ok "places the seat's two staged handoffs, in order" || bad "the seat's handoffs were not placed" "rc=$rc: $out"
[ ! -e "$HO/alpha-canonical-extra.md" ] && [ ! -e "$HO/beta-canonical.md" ] && ! has "$out" 'NEEDS-JUDGMENT' \
  && ok "leaves another seat's handoff, a longer name's and a draft alone, unreported" \
  || bad "place --seat touched or reported another file" "$out"
[ "$(first_line "$STATE/alpha-canonical.handoff")" = "$HO/alpha-canonical.md" ] \
  && [ "$(first_line "$STATE/beta-canonical.handoff")" = "$STG/$SB" ] \
  && ok "repoints the seat, and no other" || bad "pointers" "$(cat "$STATE"/*.handoff)"
before=$(commits)
out=$("$TOOL" place --seat gamma-canonical 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'gamma-canonical' && [ "$(commits)" = "$before" ] && [ ! -e "$HO/$SB" ] \
  && ok "refuses a seat that is not declared, placing nothing" || bad "an undeclared seat" "rc=$rc: $out"
out=$("$TOOL" place --seat 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" '--seat' && ok "refuses --seat with no name" || bad "--seat with no name" "rc=$rc: $out"

printf '\n== a placement prunes the placed copies of every seat it placed ==\n'
setup
P1=2026-09-27-1200-alpha-canonical-park.md; P2=2026-09-27-1200-beta-canonical-park.md
handoff "$STG/$P1" ''; handoff "$STG/$P2" ''
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ ! -e "$STG/$P1" ] && [ ! -e "$STG/$P2" ] \
  && ok "both seats' staging copies are removed" || bad "a seat's staging copy was left" "rc=$rc: $out; $(ls "$STG")"

printf '\n== with place-commit off, an older staged park is never placed over the newer ==\n'
setup
export FLEET_PLACE_COMMIT=false
P1=2026-09-27-1200-alpha-canonical-park.md; P2=2026-09-27-1300-alpha-canonical-park.md
handoff "$STG/$P1" ''; printf 'first\n' >> "$STG/$P1"
"$TOOL" place >/dev/null 2>&1
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'nothing to place' \
  && ok "a placed, uncommitted handoff is not placed again" || bad "placed again" "rc=$rc: $out"
handoff "$STG/$P2" ''; printf 'second\n' >> "$STG/$P2"
"$TOOL" place >/dev/null 2>&1
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'nothing to place' && grep -q second "$AO" && ! grep -q first "$AO" \
  && ok "the file keeps the newer park" || bad "the older park came back" "rc=$rc: $out; $(cat "$AO")"
# Its owner commits the file, so the newer park is in Git's history and the older one is not.
git -C "$R" add -- "$AO"; git -C "$R" commit -q -m 'docs(handoffs): place by hand'
"$TOOL" place >/dev/null 2>&1
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -q second "$AO" && ! grep -q first "$AO" \
  && ok "after the owner commits it, the older park still stays out" || bad "the older park came back" "rc=$rc: $out; $(cat "$AO")"
export FLEET_PLACE_COMMIT=true

printf '\n== a link planted as the seat'"'"'s file is never written through ==\n'
for kind in symbolic hard; do
  setup
  P1=2026-09-27-1200-alpha-canonical-park.md
  handoff "$STG/$P1" ''
  printf 'keep\n' > "$TMP/case/victim"
  if [ "$kind" = symbolic ]; then ln -s "$TMP/case/victim" "$AO"; else ln "$TMP/case/victim" "$AO"; fi
  out=$("$TOOL" place 2>&1); rc=$?
  [ "$rc" -eq 1 ] && [ "$(cat "$TMP/case/victim")" = keep ] && [ -f "$STG/$P1" ] && has "$out" "NOT-PLACED .*$P1" \
    && ok "a $kind link at <seat>.md is left alone and the handoff stays staged" || bad "wrote through a $kind link" "rc=$rc: $out"
done

printf '\n== a link planted as a pointer is never written through by place ==\n'
setup
P1=2026-09-27-1200-alpha-canonical-park.md
handoff "$STG/$P1" ''
printf '%s\n# set-at 1111111111\n' "$STG/$P1" > "$TMP/case/victim"; cp "$TMP/case/victim" "$TMP/case/victim.orig"
ln -s "$TMP/case/victim" "$STATE/alpha-canonical.handoff"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -ne 0 ] && cmp -s "$TMP/case/victim" "$TMP/case/victim.orig" && has "$out" 'could not rewrite the pointer' \
  && ok "place leaves the link's target alone and says so" || bad "wrote through the pointer link" "rc=$rc: $out; $(cat "$TMP/case/victim")"
[ ! -e "$AO" ] && [ "$(commits)" = 1 ] && [ -f "$STG/$P1" ] \
  && ok "...and refuses before anything is written: no placed file, no commit" \
  || bad "placed a handoff whose pointer it could not rewrite" "rc=$rc: $out"

printf '\n== a link planted as the follows record is never written through ==\n'
setup
printf 'keep\n' > "$TMP/case/victim"
ln -s "$TMP/case/victim" "$STATE/alpha-canonical.follows"
handoff "$TMP/case/draft.md" ''
out=$("$TOOL" stage alpha-canonical "$TMP/case/draft.md" 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$(cat "$TMP/case/victim")" = keep ] && has "$out" 'could not record what follows' \
  && ok "stage leaves the link's target alone and says so" || bad "wrote through the follows link" "rc=$rc: $out; $(cat "$TMP/case/victim")"

# ==================================================================================================
# A pointer that `place` did not just place: a run that was cut off, a copy superseded or committed by
# hand, two handoffs of one minute, and a seat's file that went back to an older handoff.
O=2026-12-20-1000-alpha-canonical-park.md; N=2026-12-21-1000-alpha-canonical-park.md
P=; SET='# set-at 1111111111'
fresh() { setup; P="$STATE/alpha-canonical.handoff"; export FLEET_REQUESTS="$TMP/case/requests"; }
put() { handoff "$STG/$1" ''; printf '%s\n' "$2" >> "$STG/$1"; }   # a handoff reaches staging without `stage`
point() { printf '%s\n%s\n' "$1" "$SET" > "$P"; }
moved() { [ "$(first_line "$P")" = "$AO" ] && grep -qx "$SET" "$P"; }
# A `place` that is killed right after its commit, by a hook of the repository.
killed_place() {
  cat > "$TMP/case/nohooks/post-commit" <<'HOOK'
#!/bin/sh
t=$(ps -o ppid= -p "$PPID" | tr -d ' ')
case $(ps -o command= -p "$t") in *executable_fleet-canonicals*) kill -KILL "$t" ;; esac
HOOK
  chmod +x "$TMP/case/nohooks/post-commit"
  "$TOOL" place >/dev/null 2>&1; killed=$?
  rm -f "$TMP/case/nohooks/post-commit"
  [ "$killed" -eq 137 ] && [ -f "$AO" ] && [ "$(first_line "$P")" != "$AO" ] \
    || bad "fixture: the first place was not cut off after its commit" "rc=$killed"
}

printf '\n== the pointer leaves a staged copy that an earlier run committed ==\n'
fresh; put "$O" older; point "$STG/$O"; killed_place; put "$N" newer
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && moved && grep -qx newer "$AO" \
  && ok "with a newer one to place, the pointer moves to <seat>.md and keeps its set-at" || bad "pointer stayed on the older handoff" "rc=$rc: $out; $(cat "$P")"
fresh; put "$O" older; point "$STG/$O"; killed_place
out=$("$TOOL" place --dry-run 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'would repoint *alpha-canonical' && [ "$(first_line "$P")" = "$STG/$O" ] \
  && ok "--dry-run names the move and makes none" || bad "dry run" "rc=$rc: $out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && moved && has "$out" 'nothing to place' && grep -qx older "$AO" \
  && ok "it moves when there is nothing to place" || bad "not moved with nothing to place" "rc=$rc: $out"
fresh; put "$O" older; point "$STG/$O"; killed_place; printf 'a draft\n' > "$STG/notes-draft.md"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && moved && has "$out" 'placed nothing' \
  && ok "and when the run places nothing" || bad "not moved when nothing was placed" "rc=$rc: $out"
fresh; put "$O" older; point "$STG/$O"; killed_place
printf '> amended in the repository\n' >> "$AO"; git -C "$R" commit -q -am 'amend the placed handoff'
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && moved && ok "and to a <seat>.md amended and committed since" || bad "amended file not taken" "rc=$rc: $out"
fresh; put "$O" older; point "$STG/$O"; killed_place; printf 'not committed\n' >> "$AO"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/$O" ] && has "$out" 'NOT-REPOINTED *alpha-canonical' \
  && ok "but not to a <seat>.md with changes in no commit, which a launch refuses" || bad "moved to an uncommitted file" "rc=$rc: $out"

printf '\n== the pointer leaves a staged copy marked SUPERSEDED ==\n'
fresh; put "$O" older; point "$STG/$O"
sed -i.bak '1i\
> **SUPERSEDED** by a later park.
' "$STG/$O"; rm -f "${STG:?}/${O:?}.bak"; put "$N" newer
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && moved && grep -qx newer "$AO" \
  && ok "it moves to <seat>.md, which holds the newer one" || bad "pointer stayed on a superseded copy" "rc=$rc: $out; $(cat "$P")"

printf '\n== a staged copy committed by hand keeps the pointer, and is named ==\n'
fresh; put "$O" older; point "$STG/$O"
cp "$STG/$O" "$HO/$O"; git -C "$R" add "$HO/$O"; git -C "$R" commit -q -m 'docs(handoffs): by hand'
put "$N" newer
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/$O" ] && has "$out" "BY-HAND *alpha-canonical .*$P" \
  && has "$out" "handoff alpha-canonical --set $HO/$O" && has "$out" "handoff alpha-canonical --set $AO" \
  && ok "place names the seat, the pointer and the ways out, and moves nothing" || bad "a by-hand copy was not reported" "rc=$rc: $out"
mkdir -p "$TMP/case/home"
printf '{"version": 1, "takenAt": %s, "seats": {}}\n' "$(date +%s)" > "$TMP/case/sessions.json"
seat_status() {
  HOME="$TMP/case/home" XDG_STATE_HOME="$TMP/case/xdg-state" XDG_CONFIG_HOME="$TMP/case/xdg-config" XDG_RUNTIME_DIR="$TMP/case/run" \
    FLEET_SNAPSHOT_FILE="$TMP/case/sessions.json" FLEET_AGENTS_JSON_CMD='echo []' FLEET_CLAUDE_CMD=false \
    FLEET_PID_RECORD_DIR="$TMP/case/pids" FLEET_TRANSCRIPT_DIR="$TMP/case/transcripts" FLEET_JOBS_DIR="$TMP/case/jobs" \
    FLEET_DAEMON_ROSTER="$TMP/case/daemon.json" "$TOOL" status 2>&1
}
out=$(seat_status); rc=$?
[ "$rc" -ne 0 ] && has "$out" "handoff BY-HAND *alpha-canonical .*$P" && has "$out" "handoff alpha-canonical --set $HO/$O" \
  && ok "status says the same" || bad "status does not report it" "rc=$rc: $out"
"$TOOL" handoff alpha-canonical --set "$AO" >/dev/null 2>&1
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && ! has "$out" 'BY-HAND' && ! has "$(seat_status)" 'BY-HAND' \
  && ok "once the pointer is recorded again, neither says it" || bad "the report stayed" "rc=$rc: $out"

printf '\n== of two handoffs staged in one minute, the one staged last stays in force ==\n'
# By name the checkpoint comes first, so the park was placed over it.
both() { # <first kind> <second kind>
  handoff "$TMP/case/first.md" ''; printf 'staged first\n' >> "$TMP/case/first.md"
  handoff "$TMP/case/second.md" ''; printf 'staged second\n' >> "$TMP/case/second.md"
  FLEET_STAGE_STAMP=2026-12-21-1000 "$TOOL" stage alpha-canonical "$TMP/case/first.md" --kind "$1" >/dev/null 2>&1
  sleep 1
  FLEET_STAGE_STAMP=2026-12-21-1000 "$TOOL" stage alpha-canonical "$TMP/case/second.md" --kind "$2" >/dev/null 2>&1
}
for kinds in 'park checkpoint' 'checkpoint park'; do
  fresh; both ${kinds% *} ${kinds#* }
  out=$("$TOOL" place 2>&1); rc=$?
  [ "$rc" -eq 0 ] && cmp -s "$TMP/case/second.md" "$AO" && [ "$(first_line "$P")" = "$AO" ] \
    && [ "$(git -C "$R" rev-list --count HEAD -- "$AO")" -eq 2 ] \
    && ok "a $kinds: both are committed, and <seat>.md holds the second" || bad "$kinds: the first one stayed in force" "rc=$rc: $out; $(tail -n 1 "$AO")"
done
fresh; export FLEET_PLACE_COMMIT=false; both park checkpoint
"$TOOL" place >/dev/null 2>&1
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'nothing to place' && cmp -s "$TMP/case/second.md" "$AO" \
  && ok "with place-commit off, the earlier park is not placed over it again" || bad "the park came back" "rc=$rc: $out; $(tail -n 1 "$AO")"
export FLEET_PLACE_COMMIT=true

printf '\n== place compares what <seat>.md holds, not only the name the pointer has ==\n'
# The newer handoff was placed, and an older one is placed after it: the pointer names <seat>.md all along.
fresh; put "$N" newer; point "$STG/$N"; "$TOOL" place >/dev/null 2>&1
put "$N" newer; put "$O" older
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" "OLDER-IN-FORCE *alpha-canonical .*$AO holds an older handoff than $STG/$N" && [ -f "$STG/$N" ] \
  && ok "it names both files, exits 1 and keeps the newer staged copy" || bad "an older handoff is in force and unsaid" "rc=$rc: $out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" 'OLDER-IN-FORCE' && ok "and says it again at the next run" || bad "said once only" "rc=$rc: $out"
# The command the line gives, run as a seat would: with no write access to the handoffs repository.
way=$(grep 'OLDER-IN-FORCE' <<< "$out" | sed 's/.*own sandbox: `\([^`]*\)`.*/\1/')
chmod -R a-w "$R"
said=$( fleet-canonicals() { "$TOOL" "$@"; }; export TMPDIR="$TMP/case" FLEET_STAGE_STAMP=2026-12-22-1000; eval "$way" 2>&1 ); staged_rc=$?
chmod -R u+w "$R"
[ "$staged_rc" -eq 0 ] && ok "the way out runs with the handoffs repository read-only" || bad "the way out fails" "rc=$staged_rc: $way: $said"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -qx newer "$AO" && ! has "$out" 'OLDER-IN-FORCE' \
  && ok "the way out it gives puts the newer one in force" || bad "the way out does not work" "rc=$rc: $out"
fresh; put "$N" newer; point "$STG/$N"; "$TOOL" place >/dev/null 2>&1
put "$N" newer; put "$O" older
out=$("$TOOL" place --dry-run 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" "OLDER-IN-FORCE *alpha-canonical .*would hold an older handoff than $STG/$N" && grep -qx newer "$AO" \
  && ok "--dry-run says what the file would then hold, and changes nothing" || bad "dry run is silent on it" "rc=$rc: $out"
fresh; put "$N" newer; point "$STG/$N"; killed_place; put "$O" older
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/$N" ] && has "$out" "OLDER-IN-FORCE *alpha-canonical .*$AO holds an older handoff than $STG/$N" \
  && ok "a pointer on the newer staged copy is not moved back to an older <seat>.md" || bad "moved back, or unsaid" "rc=$rc: $out; $(cat "$P")"

printf '\n== a pointer that moved while it was judged is left, and the older file gets no new set-at ==\n'
# The race, forced: the other writer runs between `place`'s judgment of the pointer and its write.
cat > "$TMP/place-race.py" <<'PY'
import importlib.machinery, importlib.util, subprocess, sys
tool = sys.argv[1]
sys.argv[0] = tool      # the tool finds its queue file, and so the stage lock, beside this name
loader = importlib.machinery.SourceFileLoader("fc", tool)
fc = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc", loader))
loader.exec_module(fc)
assert fc.queue_module() is not None, "no queue file, so no lock"
judge = fc.judge_pointer
def judged_then_written(*args):
    said = judge(*args)
    subprocess.run([tool] + sys.argv[2:], check=True, stdout=subprocess.DEVNULL)
    return said
fc.judge_pointer = judged_then_written
sys.exit(fc.cmd_place([]))
PY
RACE="$TMP/place-race.py"
fresh; put "$O" older; point "$STG/$O"; killed_place; handoff "$TMP/case/later.md" ''
out=$(python3 "$RACE" "$TOOL" handoff alpha-canonical --set "$TMP/case/later.md" 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$TMP/case/later.md" ] && has "$out" 'NOT-REPOINTED *alpha-canonical .*changed' \
  && ok "a handoff --set in the gap keeps its pointer, and place says so" || bad "--set lost its pointer" "rc=$rc: $out; $(cat "$P")"
fresh; put "$O" older; point "$STG/$O"; killed_place; handoff "$TMP/case/later.md" ''
out=$(FLEET_STAGE_STAMP=2026-12-22-1000 python3 "$RACE" "$TOOL" stage alpha-canonical "$TMP/case/later.md" 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/2026-12-22-1000-alpha-canonical-park.md" ] && has "$out" 'NOT-REPOINTED *alpha-canonical' \
  && ok "and so does a stage" || bad "stage lost its pointer" "rc=$rc: $out; $(cat "$P")"
rm -f "$RACE"

printf '\n== a place between a stage'\''s new copy and its pointer keeps the newer text in force ==\n'
# `stage` holds the seat's lock, has renamed the new copy into staging and has not written the pointer yet.
cat > "$TMP/stage-race.py" <<'PY'
import importlib.machinery, importlib.util, subprocess, sys
tool = sys.argv[1]
sys.argv[0] = tool
loader = importlib.machinery.SourceFileLoader("fc", tool)
fc = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc", loader))
loader.exec_module(fc)
assert fc.queue_module() is not None, "no queue file, so no lock"
write = fc.write_pointer
def placed_then_written(name, text):
    subprocess.run([tool, "place"])
    return write(name, text)
fc.write_pointer = placed_then_written
sys.exit(fc.cmd_stage(sys.argv[2:]))
PY
fresh; handoff "$TMP/case/first.md" ''; printf 'staged first\n' >> "$TMP/case/first.md"
handoff "$TMP/case/second.md" ''; printf 'staged second\n' >> "$TMP/case/second.md"
FLEET_STAGE_STAMP=2026-12-21-1000 "$TOOL" stage alpha-canonical "$TMP/case/first.md" >/dev/null 2>&1
out=$(FLEET_STAGE_STAMP=2026-12-22-1000 python3 "$TMP/stage-race.py" "$TOOL" alpha-canonical "$TMP/case/second.md" 2>&1); rc=$?
[ "$rc" -eq 0 ] && has "$out" 'NOT-REPOINTED *alpha-canonical .*stage lock' && cmp -s "$TMP/case/second.md" "$AO" \
  && [ "$(first_line "$P")" = "$STG/2026-12-22-1000-alpha-canonical-park.md" ] \
  && ok "<seat>.md ends at the newer one, and the pointer names the new copy" || bad "the older text is in force" "rc=$rc: $out; $(tail -n 1 "$AO"); $(cat "$P")"
rm -f "$TMP/stage-race.py"

printf '\n== a link planted as the lock file is named, with what to do ==\n'
fresh; put "$O" older; point "$STG/$O"; killed_place; : > "$TMP/case/other"; ln -sf "$TMP/case/other" "$STATE/alpha-canonical.stage.lock"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" 'NOT-REPOINTED *alpha-canonical .*symlink.*remove the link' \
  && ok "place says to look at it and remove the link" || bad "place only says to run again" "rc=$rc: $out"
out=$("$TOOL" handoff alpha-canonical --set "$AO" 2>&1); rc=$?
[ "$rc" -ne 0 ] && has "$out" 'symlink.*remove the link' \
  && ok "handoff --set says the same" || bad "--set does not say it" "rc=$rc: $out"

printf '\n== the pointer is checked and written under the seat'\''s stage lock ==\n'
# <mode> <tool args...>: run the tool while the seat's stage lock is held here. "given": the held
# descriptor is handed down, as `follow` does. "other": a second open of the lock file is handed down.
cat > "$TMP/hold-lock.py" <<'PY'
import fcntl, os, subprocess, sys
state, mode, tool = sys.argv[1], sys.argv[2], sys.argv[3]
path = state + "/alpha-canonical.stage.lock"
held = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
fcntl.flock(held, fcntl.LOCK_EX)
env, fds = dict(os.environ, FLEET_STAGE_LOCK_WAIT="0.5"), ()
if mode != "held":
    fd = held if mode == "given" else os.open(path, os.O_WRONLY)
    env["FLEET_STAGE_LOCK_FD"], fds = "alpha-canonical:%d" % fd, (fd,)
sys.exit(subprocess.run([tool] + sys.argv[4:], env=env, pass_fds=fds).returncode)
PY
HOLD="$TMP/hold-lock.py"
for mode in held other; do
  fresh; put "$O" older; point "$STG/$O"; killed_place
  out=$(python3 "$HOLD" "$STATE" $mode "$TOOL" place 2>&1); rc=$?
  [ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/$O" ] && has "$out" 'NOT-REPOINTED *alpha-canonical .*stage lock' \
    && ok "place leaves the pointer while the lock is held ($mode), and says so" || bad "$mode: moved past the lock" "rc=$rc: $out"
done
handoff "$TMP/case/later.md" ''
out=$(python3 "$HOLD" "$STATE" held "$TOOL" handoff alpha-canonical --set "$TMP/case/later.md" 2>&1); rc=$?
[ "$rc" -ne 0 ] && [ "$(first_line "$P")" = "$STG/$O" ] && has "$out" 'Nothing was written' \
  && ok "handoff --set waits for the lock, then writes nothing" || bad "--set wrote past the lock" "rc=$rc: $out"
out=$(python3 "$HOLD" "$STATE" given "$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && moved && ok "a place that is handed the held lock moves the pointer" || bad "the handed lock is not used" "rc=$rc: $out"
rm -f "$HOLD"

printf '\n== the way out of OLDER-IN-FORCE works for a copy marked SUPERSEDED ==\n'
mark() { { printf '> **SUPERSEDED** by a later park.\n'; cat "$STG/$1"; } > "$TMP/case/marked" && cp "$TMP/case/marked" "$STG/$1"; }
take_way() { # <tag> <output>: run the command the line gives, as the seat would
  way=$(grep "$1" <<< "$2" | sed 's/.*own sandbox: `\([^`]*\)`.*/\1/')
  ( fleet-canonicals() { "$TOOL" "$@"; }; export TMPDIR="$TMP/case" FLEET_STAGE_STAMP=2026-12-22-1000; eval "$way" ) >/dev/null 2>&1
}
fresh; put "$O" older; "$TOOL" place >/dev/null 2>&1; put "$N" newer; mark "$N"; point "$STG/$N"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" 'OLDER-IN-FORCE *alpha-canonical' || bad "fixture: no OLDER-IN-FORCE" "rc=$rc: $out"
take_way 'OLDER-IN-FORCE' "$out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -qx newer "$AO" && [ "$(first_line "$P")" = "$AO" ] && ! has "$out" 'OLDER-IN-FORCE' \
  && ok "the next place is clean, and <seat>.md holds the newer text" || bad "the line comes back" "rc=$rc: $out"

printf '\n== BY-HAND says only what is known ==\n'
fresh; put "$O" older; point "$STG/$O"; cp "$STG/$O" "$HO/$O"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && has "$out" "BY-HAND *alpha-canonical .*$HO/$O" && ! has "$out" 'committed as' && ! has "$out" 'by hand' \
  && ok "a copy in no commit is not called committed" || bad "claims a commit" "rc=$rc: $out"

printf '\n== a pointer at a SUPERSEDED copy with no <seat>.md stays, and is named ==\n'
fresh; put "$O" older; mark "$O"; point "$STG/$O"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ "$(first_line "$P")" = "$STG/$O" ] && has "$out" "NOT-REPOINTED *alpha-canonical .*$P .*SUPERSEDED" \
  && ok "place says so and moves nothing" || bad "silent" "rc=$rc: $out"
take_way 'NOT-REPOINTED' "$out"
out=$("$TOOL" place 2>&1); rc=$?
[ "$rc" -eq 0 ] && grep -qx older "$AO" && [ "$(first_line "$P")" = "$AO" ] \
  && ok "the way out it gives works" || bad "the way out does not work" "rc=$rc: $out"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
