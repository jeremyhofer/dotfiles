#!/usr/bin/env bash
# Tests for register-lint. Every case PLANTS a defect and asserts the tool reports it, or
# plants the near-miss and asserts it does not.
#
# WHY IT IS SHAPED THIS WAY: a check that has only ever been seen green is of unknown
# value. Observing a red once by hand retires that objection for one afternoon; a file of
# plants retires it for every future edit to the rules, which is when a gate is most likely
# to quietly stop working.
#
# GRANULARITY IS THE POINT, not a detail. A gate seen to reject a whole malformed entry is
# not thereby known to reject ONE malformed field inside an otherwise valid one -- and the
# second is the case that actually occurs. So the fixtures below are VALID entries with a
# single planted defect, never scaffolding that is broken all over.
#
# The case that named this tool: a register's own checker tested that the closure-condition
# heading had some text beneath it, so the literal string TODO passed clean. That exact
# string is planted below, because a tool written to prevent a specific failure should be
# able to demonstrate it prevents that failure.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
lint="$here/../private_dot_local/bin/executable_register-lint"
pass=0
fail=0

ok()  { pass=$((pass + 1)); echo "ok:   $1"; }
bad() { fail=$((fail + 1)); echo "FAIL: $1"; }

assert_has() {
  case "$3" in
    *"$2"*) ok "$1" ;;
    *) bad "$1 (expected to find: $2)" ;;
  esac
}
assert_lacks() {
  case "$3" in
    *"$2"*) bad "$1 (did NOT expect: $2)" ;;
    *) ok "$1" ;;
  esac
}

_t=${TMPDIR:-/tmp}; _t=${_t%/}   # macOS sets TMPDIR WITH a trailing slash
tmp=$(mktemp -d "$_t/register-lint-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

# A VALID entry, parameterized. Everything planted below is a one-field change to this.
#   $1 dir  $2 id  $3 status  $4 extra frontmatter  $5 closure-condition body
#   $6 verified date (default: today)   $7 next action (default: present; empty to omit)
entry() {
  mkdir -p "$1"
  {
    echo "---"
    echo "id: $2"
    echo "title: A tracked thing"
    echo "status: $3"
    [ -n "$4" ] && echo "$4"
    echo "owner: jeremy"
    echo "verified: ${6:-$(date +%Y-%m-%d)}"
    echo "---"
    echo ""
    echo "# $2 — A tracked thing"
    echo ""
    echo "## Next action"
    [ $# -ge 7 ] && [ -z "$7" ] || echo "${7:-Somebody does the next thing.}"
    echo ""
    echo "## Body"
    echo ""
    echo "### Definition of done"
    echo "$5"
    echo ""
    echo "### Tasks"
    echo "- [ ] a unit of work"
    echo ""
    echo "### Resolution"
    echo ""
    echo "## History"
    echo "### 2026-01-01 — raised"
  } > "$1/$2-a-tracked-thing.md"
}

run() { python3 "$lint" "$1" --quiet 2>&1 || true; }

# --- the control: a wholly valid register reports nothing -----------------------------
# Without this every "reports X" case below is satisfiable by a tool that reports X always.
r="$tmp/clean"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
out=$(run "$r")
assert_lacks "a valid register is clean" "[" "$out"
python3 "$lint" "$r" --quiet >/dev/null 2>&1 && ok "valid register exits 0" || bad "valid register exits 0"

# --- closure condition: the three states ---------------------------------------------
r="$tmp/empty"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" ""
assert_has "an EMPTY condition on an open entry is reported" "[closure-condition]" "$(run "$r")"

r="$tmp/todo"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "TODO"
assert_has "the literal TODO does not pass as a condition" "[undeclared-absence]" "$(run "$r")"

r="$tmp/prose"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "*Not recorded in the source register, and deliberately not invented here.*"
assert_has "prose asserting an absence is reported" "[undeclared-absence]" "$(run "$r")"

r="$tmp/declared"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "TRIAGE REQUIRED
Nobody has examined whether one is recoverable."
out=$(run "$r")
assert_lacks "a DECLARED absence does not block" "[closure-condition]" "$out"
assert_lacks "a declared absence is not also an undeclared one" "[undeclared-absence]" "$out"
assert_has "a declared absence is counted as debt" "[triage-debt]" "$out"

# A sentinel wrapped in markdown emphasis must still be a sentinel. An anchored match walks past
# the asterisks, finds nothing, and the entry reads as holding a REAL condition -- so two characters
# silently convert "a decision is owed" into "settled", with every surface green. Found by the third
# migration, whose four entries all used the bolded form because it is the natural markdown.
for form in '**ALIGNMENT REQUIRED.**' '_ALIGNMENT REQUIRED_' '> ALIGNMENT REQUIRED' '`ALIGNMENT REQUIRED`'; do
  r="$tmp/emph$(printf '%s' "$form" | cksum | tr -d ' ')"; mkdir -p "$r/closed"
  entry "$r" "ABC-01" "scoped" "" "$form
The remainder needs a decision nobody has made."
  out=$(run "$r")
  assert_has "decorated sentinel still counts: $form" "[alignment-owed]" "$out"
  assert_lacks "and does not read as a written condition: $form" "[closure-condition]" "$out"
done

# PARTIAL recovery: a real condition, then a sentinel for the remainder. The rule is that
# the entry KEEPS the recovered half, so this must not be read as an absence.
r="$tmp/partial"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "Raw captures stay out of version control. That half is binding.

ALIGNMENT REQUIRED
The rest needs a decision nobody has made."
out=$(run "$r")
assert_lacks "a PARTIALLY recovered condition does not block" "[closure-condition]" "$out"
assert_has "the remainder is counted as owed" "[alignment-owed]" "$out"

# `idea` is the one exempt status, and the exemption is what makes raising a thing cheap.
r="$tmp/idea"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "idea" "" ""
assert_lacks "an empty condition at idea is exempt" "[closure-condition]" "$(run "$r")"

r="$tmp/mismatch"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "NONE REQUIRED"
assert_has "the exempt sentinel off idea is reported" "[sentinel-mismatch]" "$(run "$r")"

# A template that was copied and never filled in must not read as written.
r="$tmp/placeholder"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "<!-- One statement of the closure condition. -->"
assert_has "an unfilled template comment is not a condition" "[closure-condition]" "$(run "$r")"

# REGRESSION GUARD, and it is the reason the heuristic is allowed to exist at all: a phrase in
# it must never appear in a sentence that AFFIRMS a condition. The contract's own idiom is
# "recovered from what is known, not invented here" -- an earlier pattern matched "not invented"
# and fired on exactly that, so a correct entry had to be reworded to get past the gate. A lint
# that degrades the prose it governs is worse than no lint.
r="$tmp/idiom"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "Recovered from decisions already recorded, not invented here: the
runtime is in genuine daily use."
assert_lacks "the contract's own idiom does not trip the heuristic" "[undeclared-absence]" "$(run "$r")"

# The other half of that guard: dropping the branch must not have lost the case it was added for.
r="$tmp/migrated"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "*Not recorded in the source register, and deliberately not invented here.*"
assert_has "the real migrated-absence prose is still caught" "[undeclared-absence]" "$(run "$r")"

# A register must be able to carry an auxiliary document — a mapping table, a cookbook, a charter.
# Excluding only README by name made every other file an entry, so each was linted as malformed and
# counted in the census. An entry is identified by frontmatter carrying an id, not by its filename.
r="$tmp/auxdoc"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
printf '# Migration map\n\n| old | new |\n| --- | --- |\n| OLD-04 | ABC-13 |\n' > "$r/MIGRATION-MAP.md"
out=$(run "$r")
assert_lacks "an auxiliary document is not linted as an entry" "MIGRATION-MAP" "$out"
python3 "$lint" "$r" 2>&1 | grep -q '1 entries' \
  && ok "and is not counted in the census" || bad "and is not counted in the census"

# But a genuine entry with a WRONG filename must still be caught — which is why the discriminator
# is content and not a filename pattern. A pattern would have skipped this silently.
r="$tmp/auxmisnamed"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
mv "$r/ABC-01-a-tracked-thing.md" "$r/notes-about-the-thing.md"
assert_has "a misnamed real entry is still caught" "[filename]" "$(run "$r")"

# TODO and FIXME are absence vocabulary AND ordinary code tokens. An entry whose SUBJECT is those
# markers holds a genuine condition; inline code is MENTION, not use.
r="$tmp/codeident"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" 'Every `it.todo` placeholder is replaced with a real assertion.'
assert_lacks "a code identifier is not read as an absence" "[undeclared-absence]" "$(run "$r")"

# ...but the bare word still is.
r="$tmp/bareword"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "TODO"
assert_has "the bare placeholder is still caught" "[undeclared-absence]" "$(run "$r")"

# --- conditional fields ---------------------------------------------------------------
r="$tmp/gate-missing"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "blocked" "" "The thing is finished."
assert_has "blocked without a gate is reported" "[conditional-field]" "$(run "$r")"

r="$tmp/gate-stray"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "gate: waiting on nothing" "The thing is finished."
assert_has "a stray gate is reported" "[conditional-field]" "$(run "$r")"

# The two rules the contract stated and the lint did not enforce, found by the second migration.
# A stray BLANK conditional field is the case the checks above structurally cannot see: an empty
# value is falsy, so every check that asked "is it set?" said no.
r="$tmp/blankgate"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "gate:" "The thing is measurably finished."
out=$(run "$r")
assert_has "a present-but-EMPTY key is reported" "[empty-field]" "$out"
assert_lacks "and it is not miscategorized as a stray value" "must not carry a 'gate'" "$out"

# A '#' in an unquoted list value starts a YAML comment, so the value truncates silently. The
# frontmatter parser skips list items by design, which is why this check reads the raw block.
# The false positive this check shipped with for ten minutes: a key whose value is a BLOCK list
# on the following lines reads as empty when the key line is looked at alone. That is correct YAML
# and is what the contract's own template shows, so every real register tripped it.
r="$tmp/blockvalue"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "artifacts:
  - repo:somewhere" "The thing is measurably finished."
assert_lacks "a key with a BLOCK value is not empty" "[empty-field]" "$(run "$r")"

# The rule is about the SEPARATOR, not the character. Verified against a real YAML parser
# rather than from memory: `- roadmap:#42` loads as the literal string 'roadmap:#42' and is
# perfectly safe, while `- roadmap: #42` loads as {'roadmap': None}. A check that flagged the
# first was reporting a defect that does not exist -- and the cost of that is an author quoting
# things to satisfy a lint, which is the same failure the absence heuristic was corrected for.
r="$tmp/hashartifact"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "artifacts:
  - roadmap: #42" "The thing is measurably finished."
assert_has "an unquoted # after a space in a list value is reported" "[yaml-truncation]" "$(run "$r")"

r="$tmp/hashnospace"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "artifacts:
  - roadmap:#42" "The thing is measurably finished."
assert_lacks "a # with no space before it is NOT reported" "[yaml-truncation]" "$(run "$r")"

r="$tmp/hashquoted"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "artifacts:
  - 'roadmap: #42'" "The thing is measurably finished."
assert_lacks "a QUOTED # is accepted" "[yaml-truncation]" "$(run "$r")"

# The case this check was extended for: a SCALAR field, where the file stays intact and valid
# and the loss shows up only in whatever reads the value. Two real gate: fields truncated this
# way and every entry check passed on them.
r="$tmp/hashscalar"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: shakedown of the spare boxes (2012 minis / #6 PC) proves viable" "The thing is measurably finished."
assert_has "an unquoted # in a SCALAR value is reported" "[yaml-truncation]" "$(run "$r")"

r="$tmp/hashscalarquoted"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: 'shakedown of the spare boxes (2012 minis / #6 PC) proves viable'" "The thing is measurably finished."
assert_lacks "a QUOTED scalar # is accepted" "[yaml-truncation]" "$(run "$r")"

r="$tmp/hashcomment"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "# a real comment line is not a value" "The thing is measurably finished."
assert_lacks "a comment LINE is not reported as a truncated value" "[yaml-truncation]" "$(run "$r")"

# --- values a real YAML parser rejects outright -----------------------------------------
# Found by a consumer that read a store with a strict parser: four titles passed this lint and
# failed the parse, three opening with a backtick and one containing ': '.
r="$tmp/yamlbacktick"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" 'gate: `parseToSrgb` stops clamping' "The thing is measurably finished."
assert_has "a value opening with a backtick is reported" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamlcolon"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: variance: investigate, then re-ratchet" "The thing is measurably finished."
assert_has "a value containing ': ' is reported" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamlat"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "artifacts:
  - @scope/package review" "The thing is measurably finished."
assert_has "a LIST value opening with a reserved indicator is reported" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamlquoted"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: '\`parseToSrgb\` stops clamping: then decide'" "The thing is measurably finished."
assert_lacks "a QUOTED value with both is accepted" "[yaml-invalid]" "$(run "$r")"

# A quote inside a quoted value closes it early; a parser then rejects the text after it. Found
# 2026-12-07: seven gates of the shape below passed this lint.
r="$tmp/yamlsq"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: 'Jo's hold, no revival condition'" "The thing is measurably finished."
assert_has "a lone quote inside a single-quoted value is reported" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamlsqok"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: 'Jo''s hold, no revival condition'" "The thing is measurably finished."
assert_lacks "a doubled quote inside a single-quoted value is accepted" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamldq"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" 'gate: "the "real" hold"' "The thing is measurably finished."
assert_has "a bare double quote inside a double-quoted value is reported" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamldqok"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" 'gate: "the \"real\" hold"' "The thing is measurably finished."
assert_lacks "an escaped double quote inside a double-quoted value is accepted" "[yaml-invalid]" "$(run "$r")"

r="$tmp/yamlurl"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "held" "gate: the release at 12:30 on https://example.invalid/x lands" "The thing is measurably finished."
assert_lacks "a colon with no space after it is NOT reported" "[yaml-invalid]" "$(run "$r")"


# --- artifact pointers: path-shaped ones must resolve ---------------------------------
# The repository root is found by walking up to `.git`, so these fixtures create one. Without
# it the check is SKIPPED rather than run against a guessed root -- the last case asserts that,
# because a check that silently resolves paths against the wrong base would report every
# pointer in a register as broken.
r="$tmp/repo/docs/register"; mkdir -p "$r/closed" "$tmp/repo/.git" "$tmp/repo/docs/adr"
: > "$tmp/repo/docs/adr/0001-a-decision.md"
entry "$r" "ABC-01" "active" "artifacts:
  - adr:docs/adr/0001-a-decision.md" "The thing is measurably finished."
assert_lacks "a resolving artifact path is accepted" "[artifact-path]" "$(run "$r")"

entry "$r" "ABC-01" "active" "artifacts:
  - adr:docs/adr/9999-not-here.md" "The thing is measurably finished."
assert_has "a path-shaped artifact that does not resolve is reported" "[artifact-path]" "$(run "$r")"

entry "$r" "ABC-01" "active" "artifacts:
  - skill:register-standard" "The thing is measurably finished."
assert_lacks "a bare token artifact is not treated as a path" "[artifact-path]" "$(run "$r")"

r2="$tmp/norepo/docs/register"; mkdir -p "$r2/closed"
entry "$r2" "ABC-01" "active" "artifacts:
  - adr:docs/adr/9999-not-here.md" "The thing is measurably finished."
assert_lacks "outside a repository the path check is SKIPPED, not failed" "[artifact-path]" "$(run "$r2")"

# --- initiative folders: id, naming entry, and place ----------------------------------
# A folder under docs/initiatives/ belongs to an OPEN entry that names it as `folder:`; a finished
# one is under docs/archive/initiatives/. Each refusal has one planted defect, and each has a near
# miss that must pass. An archived tree is named and placed, never opened.
mkrepo() { rm -rf "$1"; mkdir -p "$1/docs/register/closed" "$1/.git"; }
run_r() { python3 "$lint" "$1/docs/register" --quiet 2>&1 || true; }

f="$tmp/f-good"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-01-thing"
entry "$f/docs/register" "ABC-01" "active" "artifacts:
  - folder:docs/initiatives/ABC-01-thing/" "The thing is measurably finished."
out=$(run_r "$f")
assert_lacks "an open entry with its folder in place is clean" "[" "$out"

f="$tmp/f-noid"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-99-ghost"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_has "a folder named for an id this register lacks is reported" "[initiative-id]" "$(run_r "$f")"

f="$tmp/f-noprefix"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/just-a-name"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_has "a folder with no id at the start of its name is reported" "[initiative-id]" "$(run_r "$f")"

# A dot-directory is not an initiative folder. The Claude Code Bash sandbox leaves a `.claude/`
# placeholder in any directory a sandboxed shell used as its cwd, and it cannot be removed while
# that session lives; it blocked a commit this way (2026-10-02).
f="$tmp/f-dotdir"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/.claude"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_lacks "a dot-directory under docs/initiatives/ is not an initiative folder" "[initiative-id]" "$(run_r "$f")"

f="$tmp/f-unnamed"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-01-thing"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_has "a folder its entry does not name is reported" "[initiative-folder]" "$(run_r "$f")"

f="$tmp/f-otherfolder"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-01-thing" "$f/docs/initiatives/ABC-01-other"
entry "$f/docs/register" "ABC-01" "active" "artifacts:
  - folder:docs/initiatives/ABC-01-other/" "The thing is measurably finished."
out=$(run_r "$f")
assert_has "the folder the entry does NOT name is reported" "ABC-01-thing" "$out"
assert_lacks "and the one it names is not" "ABC-01-other/" "$out"

f="$tmp/f-donelive"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-01-thing"
entry "$f/docs/register/closed" "ABC-01" "done" "closed: 2026-01-02
artifacts:
  - folder:docs/initiatives/ABC-01-thing/" "The thing is finished."
sed -i.bak 's/^### Resolution$/### Resolution\nIt shipped./' "$f/docs/register/closed/ABC-01-a-tracked-thing.md"; rm -f "$f/docs/register/closed/"*.bak
assert_has "a done entry whose folder is still live is reported" "[initiative-place]" "$(run_r "$f")"

f="$tmp/f-droplive"; mkrepo "$f"; mkdir -p "$f/docs/initiatives/ABC-01-thing"
entry "$f/docs/register/closed" "ABC-01" "dropped" "closed: 2026-01-02
artifacts:
  - folder:docs/initiatives/ABC-01-thing/" "The thing is finished."
sed -i.bak 's/^### Resolution$/### Resolution\nDropped./' "$f/docs/register/closed/ABC-01-a-tracked-thing.md"; rm -f "$f/docs/register/closed/"*.bak
assert_has "a dropped entry whose folder is still live is reported" "[initiative-place]" "$(run_r "$f")"

f="$tmp/f-openarchived"; mkrepo "$f"; mkdir -p "$f/docs/archive/initiatives/ABC-01-thing"
entry "$f/docs/register" "ABC-01" "active" "artifacts:
  - folder:docs/archive/initiatives/ABC-01-thing/" "The thing is measurably finished."
assert_has "an open entry whose folder is archived is reported" "[initiative-place]" "$(run_r "$f")"

f="$tmp/f-donearch"; mkrepo "$f"; mkdir -p "$f/docs/archive/initiatives/ABC-01-thing"
entry "$f/docs/register/closed" "ABC-01" "done" "closed: 2026-01-02
artifacts:
  - folder:docs/archive/initiatives/ABC-01-thing/" "The thing is finished."
sed -i.bak 's/^### Resolution$/### Resolution\nIt shipped./' "$f/docs/register/closed/ABC-01-a-tracked-thing.md"; rm -f "$f/docs/register/closed/"*.bak
assert_lacks "a done entry archived correctly is clean" "[" "$(run_r "$f")"

# Archived trees are frozen: their NAME and PLACE are read, their contents never. A malformed
# interior (no README, a stray file, an undated spec) must not be reported.
mkdir -p "$f/docs/archive/initiatives/ABC-01-thing/specs" "$f/docs/archive/initiatives/ABC-01-thing/weird-dir"
: > "$f/docs/archive/initiatives/ABC-01-thing/stray.md"; : > "$f/docs/archive/initiatives/ABC-01-thing/specs/undated.md"
assert_lacks "an archived folder's malformed CONTENTS are not inspected" "[" "$(run_r "$f")"

# An archived folder with an unknown id is still refused: its name is read.
f="$tmp/f-archghost"; mkrepo "$f"; mkdir -p "$f/docs/archive/initiatives/ABC-77-ghost"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_has "an archived folder for an unknown id is reported" "[initiative-id]" "$(run_r "$f")"

# Files beside the folders (an index, a note) are not folders and are left alone.
f="$tmp/f-file"; mkrepo "$f"; mkdir -p "$f/docs/initiatives"; : > "$f/docs/initiatives/README.md"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_lacks "a file directly under docs/initiatives is not a folder" "[" "$(run_r "$f")"

# No initiatives directory at all: nothing new is checked (a repository not yet converted).
f="$tmp/f-none"; mkrepo "$f"
entry "$f/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
assert_lacks "a repository without docs/initiatives is unaffected" "[" "$(run_r "$f")"

# INSIDE A GIT HOOK, git exports GIT_DIR and GIT_INDEX_FILE. The result must be about the fixture,
# not about whichever repository the hook belongs to. A snapshot directory has no .git of its own;
# the root is then the parent of docs/.
other="$tmp/other-repo"; mkdir -p "$other"; git init -q "$other"
snap="$tmp/f-snap"; rm -rf "$snap"; mkdir -p "$snap/docs/register/closed" "$snap/docs/initiatives/ABC-99-ghost"
entry "$snap/docs/register" "ABC-01" "active" "" "The thing is measurably finished."
hookout=$(GIT_DIR="$other/.git" GIT_INDEX_FILE="$other/.git/index" python3 "$lint" "$snap/docs/register" --quiet 2>&1 || true)
assert_has "in a hook environment a snapshot is judged on its own folders" "[initiative-id]" "$hookout"
hookout=$(GIT_DIR="$other/.git" GIT_INDEX_FILE="$other/.git/index" run_r "$tmp/f-good")
assert_lacks "in a hook environment a clean repository stays clean" "[" "$hookout"

# --- staleness: advisory, and it never blocks -----------------------------------------
run_at() { python3 "$lint" "$1" --quiet --today "$2" 2>&1 || true; }

r="$tmp/stale"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished." "2026-01-01"
assert_has "an active entry past its budget is reported" "[stale-entry]" "$(run_at "$r" 2026-09-22)"
python3 "$lint" "$r" --quiet --today 2026-09-22 >/dev/null 2>&1 \
  && ok "a stale entry does NOT block" || bad "a stale entry does NOT block"

entry "$r" "ABC-01" "active" "" "The thing is measurably finished." "2026-09-15"
assert_lacks "an active entry inside its budget is not reported" "[stale-entry]" "$(run_at "$r" 2026-09-22)"

entry "$r" "ABC-01" "idea" "" "NONE REQUIRED" "2024-01-01"
assert_lacks "an idea is exempt from staleness however old" "[stale-entry]" "$(run_at "$r" 2026-09-22)"

entry "$r" "ABC-01" "active" "" "The thing is measurably finished." "2027-01-01"
assert_has "a verified date in the FUTURE is reported" "[stale-entry]" "$(run_at "$r" 2026-09-22)"

# --- standing: an obligation, not an exemption ----------------------------------------
r="$tmp/standing-nocadence"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "" "Re-verified continuously."
assert_has "standing without a cadence is reported" "[conditional-field]" "$(run "$r")"

r="$tmp/standing-ok"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: quarterly" "Advisories are reviewed and applied."
assert_lacks "standing WITH a cadence is accepted" "[conditional-field]" "$(run "$r")"

# The check that makes the cadence mean something. Without it, declaring one is decorative.
r="$tmp/standing-stale"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: weekly" "Advisories are reviewed and applied." "2026-01-01"
assert_has "a standing entry past its own cadence is reported" "[standing-stale]" "$(run "$r")"

# --- location, resolution, next action -------------------------------------------------
r="$tmp/loc"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "done" "" "The thing is finished."
assert_has "a closed status outside closed/ is reported" "[location]" "$(run "$r")"

r="$tmp/res"; mkdir -p "$r/closed"
entry "$r/closed" "ABC-01" "done" "closed: 2026-01-02" "The thing is finished."
assert_has "a closed entry with no resolution is reported" "[resolution]" "$(run "$r")"

r="$tmp/nextaction"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is finished." "" ""
assert_has "an open entry with no next action is reported" "[next-action]" "$(run "$r")"

# --- identity ---------------------------------------------------------------------------
r="$tmp/fname"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is finished."
mv "$r/ABC-01-a-tracked-thing.md" "$r/renamed-by-somebody.md"
assert_has "a filename not starting with its id is reported" "[filename]" "$(run "$r")"

r="$tmp/mixed"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is finished."
entry "$r" "XYZ-02" "active" "" "The other thing is finished."
assert_has "two prefixes in one register are reported" "[id-integrity]" "$(run "$r")"

r="$tmp/widths"; mkdir -p "$r/closed"
entry "$r" "ABC-0001" "active" "" "The thing is finished."
entry "$r/closed" "ABC-12" "done" "closed: $(date +%Y-%m-%d)" "The thing is finished."
out=$(run "$r")
assert_has "mixed id widths are reported" "mixed width" "$out"
assert_has "mixed width names the odd one out" "ABC-12" "$out"
r="$tmp/onewidth"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is finished."
entry "$r" "ABC-02" "active" "" "The thing is finished."
assert_lacks "a register of one (short) width is not reported" "mixed width" "$(run "$r")"

r="$tmp/badstatus"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "nearly-done" "" "The thing is finished."
assert_has "a status outside the vocabulary is reported" "[status-vocabulary]" "$(run "$r")"

# --- the directory name, and why it is not configurable ---------------------------------
r="$tmp/legacy"; mkdir -p "$r/archive"
entry "$r" "ABC-01" "active" "" "The thing is finished."
out=$(run "$r")
assert_has "the legacy finished-entry name is reported" "[not-renamed]" "$out"
# It is still READ, so a register can be linted before it is renamed -- but the fallback
# can never be mistaken for a permitted spelling, because it reports.
entry "$r/archive" "ABC-02" "done" "closed: 2026-01-02" "The thing is finished."
assert_has "entries in the legacy directory are still checked" "[resolution]" "$(run "$r")"

# --- relations: each blocking kind planted, each with a near miss ------------------------
# A scalar and a block list are both read, because existing registers use the first and the
# contract allows the second.
r="$tmp/rel-ok"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "supersedes: GAP-41" "The thing is measurably finished."
entry "$r" "ABC-03" "active" "relates:
  - ABC-01
  - ABC-02" "The thing is measurably finished."
entry "$r/closed" "ABC-04" "dropped" "closed: 2026-01-02
duplicates: ABC-01" "The thing is measurably finished."
out=$(run "$r")
assert_lacks "scalar, list and foreign-prefix relations to real entries are clean" "[relation" "$out"

r="$tmp/rel-unknown"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-99" "The thing is measurably finished."
assert_has "a relation to an id of this prefix that is no entry is reported" "[relation-unknown]" "$(run "$r")"
r="$tmp/rel-unknown-list"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "part-of:
  - ABC-02
  - ABC-99" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "" "The thing is measurably finished."
assert_has "an unknown id inside a block list is reported" "ABC-99" "$(run "$r")"
r="$tmp/rel-closed-target"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "split-from: ABC-02" "The thing is measurably finished."
entry "$r/closed" "ABC-02" "dropped" "closed: 2026-01-02" "The thing is measurably finished."
assert_lacks "a relation to a CLOSED entry resolves" "[relation-unknown]" "$(run "$r")"

r="$tmp/rel-self"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "relates: ABC-01" "The thing is measurably finished."
assert_has "an entry naming itself is reported" "[relation-self]" "$(run "$r")"

r="$tmp/rel-both"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "blocks: ABC-01" "The thing is measurably finished."
out=$(run "$r")
assert_has "the same key on both ends is reported" "[relation-both-ends]" "$out"
r="$tmp/rel-both-relates"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "relates: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "relates:
  - ABC-01" "The thing is measurably finished."
assert_has "relates on both ends, one scalar and one list, is reported" "[relation-both-ends]" "$(run "$r")"
r="$tmp/rel-both-miss"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "relates: ABC-01" "The thing is measurably finished."
assert_lacks "different keys on the two ends are not both-ends" "[relation-both-ends]" "$(run "$r")"

r="$tmp/rel-cycle"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "blocks: ABC-03" "The thing is measurably finished."
entry "$r" "ABC-03" "active" "blocks: ABC-01" "The thing is measurably finished."
out=$(run "$r")
assert_has "a three-entry blocks cycle is reported" "[relation-cycle]" "$out"
assert_has "the cycle names its members" "ABC-01, ABC-02, ABC-03" "$out"
n=$(printf '%s\n' "$out" | grep -c '\[relation-cycle\]' || true)
[ "$n" -eq 1 ] && ok "a cycle is reported once, not once per member" || bad "a cycle is reported once ($n reports)"
r="$tmp/rel-chain"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "blocks: ABC-02" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "blocks: ABC-03" "The thing is measurably finished."
entry "$r" "ABC-03" "active" "" "The thing is measurably finished."
assert_lacks "a chain of blocks with no way back is not a cycle" "[relation-cycle]" "$(run "$r")"

r="$tmp/rel-dup"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
entry "$r" "ABC-02" "active" "duplicates: ABC-01" "The thing is measurably finished."
assert_has "duplicates on an entry that is not dropped is reported" "[relation-duplicate-status]" "$(run "$r")"
r="$tmp/rel-dup-ok"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
entry "$r/closed" "ABC-02" "dropped" "closed: 2026-01-02
duplicates: ABC-01" "The thing is measurably finished."
assert_lacks "duplicates on a dropped entry is accepted" "[relation-duplicate-status]" "$(run "$r")"

# Inside a git hook git exports GIT_DIR and GIT_INDEX_FILE, which point at the hook's own
# repository; the verdict must be about the register given.
other="$tmp/rel-other-repo"; mkdir -p "$other"; git init -q "$other"
r="$tmp/rel-hook"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "relates: ABC-01" "The thing is measurably finished."
hookout=$(GIT_DIR="$other/.git" GIT_INDEX_FILE="$other/.git/index" python3 "$lint" "$r" --quiet 2>&1 || true)
assert_has "in a hook environment a relation defect is still refused" "[relation-self]" "$hookout"
GIT_DIR="$other/.git" GIT_INDEX_FILE="$other/.git/index" python3 "$lint" "$r" --quiet >/dev/null 2>&1 \
  && bad "in a hook environment the refusal still exits non-zero" || ok "in a hook environment the refusal still exits non-zero"

# --- closure review: a register opts in by a README line ---------------------------------
# closed_entry DIR ID HISTORY-DATE RESOLUTION-TEXT
closed_entry() {
  mkdir -p "$1/closed"
  {
    echo "---"; echo "id: $2"; echo "title: A tracked thing"; echo "status: done"
    echo "closed: $3"; echo "owner: jeremy"; echo "verified: $3"; echo "---"; echo ""
    echo "# $2 — A tracked thing"; echo ""; echo "### Resolution"; echo "$4"; echo ""
    echo "## History"; echo "### 2026-01-01 — raised"; echo "### $3 — closed"
  } > "$1/closed/$2-a-tracked-thing.md"
}
r="$tmp/cr-none"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
closed_entry "$r" "ABC-02" "2026-09-01" "It is finished."
printf '# Register\n\nNo floor here.\n' > "$r/README.md"
assert_lacks "with no floor line in the README nothing is checked" "[closure-review]" "$(run "$r")"

r="$tmp/cr-missing"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
closed_entry "$r" "ABC-02" "2026-09-01" "It is finished."
printf '# Register\n\nClosure review required from: 2026-08-01\n' > "$r/README.md"
assert_has "a done entry closed after the floor with no review line is reported" "[closure-review]" "$(run "$r")"

r="$tmp/cr-met"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
closed_entry "$r" "ABC-02" "2026-09-01" "It is finished.
**Closure review:** 2026-09-01, met."
printf '# Register\n\nClosure review required from: 2026-08-01\n' > "$r/README.md"
assert_lacks "a done entry closed after the floor WITH the review line is clean" "[closure-review]" "$(run "$r")"

# The closing date is `closed:`, the field the contract requires on every closed entry -- not a
# History heading or `verified:`, which say when something was written, not when it closed.
r="$tmp/cr-field"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
closed_entry "$r" "ABC-02" "2026-07-01" "It is finished."
sed 's/^closed: 2026-07-01$/closed: 2026-09-01/' "$r/closed/ABC-02-a-tracked-thing.md" > "$r/tmp.md"
mv "$r/tmp.md" "$r/closed/ABC-02-a-tracked-thing.md"
printf '# Register\n\nClosure review required from: 2026-08-01\n' > "$r/README.md"
assert_has "the closing date is read from closed:, not from History or verified:" "[closure-review]" "$(run "$r")"

r="$tmp/cr-before"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
closed_entry "$r" "ABC-02" "2026-07-01" "It is finished."
printf '# Register\n\nClosure review required from: 2026-08-01\n' > "$r/README.md"
assert_lacks "an entry closed before the floor is not asked for a review" "[closure-review]" "$(run "$r")"

r="$tmp/cr-dropped"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "" "The thing is measurably finished."
entry "$r/closed" "ABC-02" "dropped" "closed: 2026-09-01" "Dropped, superseded."
printf '# Register\n\nClosure review required from: 2026-08-01\n' > "$r/README.md"
assert_lacks "a dropped entry needs no closure review" "[closure-review]" "$(run "$r")"

# --- cadence: fortnightly, and `overdue: report` on standing only ------------------------
r="$tmp/fortnight"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: fortnightly" "Reviewed." "$(date -d '-10 days' +%Y-%m-%d 2>/dev/null || date -v-10d +%Y-%m-%d)"
out=$(run "$r")
assert_lacks "fortnightly is a cadence, and ten days is inside it" "[" "$out"
entry "$r" "ABC-01" "standing" "cadence: fortnightly" "Reviewed." "$(date -d '-20 days' +%Y-%m-%d 2>/dev/null || date -v-20d +%Y-%m-%d)"
assert_has "twenty days is past a fortnightly cadence" "[standing-stale]" "$(run "$r")"

r="$tmp/overdue"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: weekly
overdue: report" "Reviewed." "2026-01-01"
out=$(run "$r")
assert_has "an overdue standing entry that asks to report is advisory" "[standing-overdue]" "$out"
assert_lacks "and is no longer the blocking kind" "[standing-stale]" "$out"
python3 "$lint" "$r" --quiet >/dev/null 2>&1 && ok "standing-overdue does not block" || bad "standing-overdue does not block"
r="$tmp/overdue-fresh"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: weekly
overdue: report" "Reviewed."
assert_lacks "overdue: report on a fresh standing entry is clean" "[" "$(run "$r")"
r="$tmp/overdue-active"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "active" "overdue: report" "The thing is measurably finished."
assert_has "overdue on a status other than standing is refused" "[conditional-field]" "$(run "$r")"
r="$tmp/overdue-value"; mkdir -p "$r/closed"
entry "$r" "ABC-01" "standing" "cadence: weekly
overdue: block" "Reviewed."
assert_has "an overdue value other than report is refused" "[conditional-field]" "$(run "$r")"

# --- citation mode: `--citations` -----------------------------------------------------
# Ported from a consumer site's own gate, with its hard-coded prefix replaced by the one the
# register's entry files carry. Fixtures use ABC- for that reason; a second prefix proves the
# derivation rather than a constant.
# crepo NAME [path content]...  -> a throwaway repo root; its register is $tmp/NAME/docs/register
crepo() {
  _n="$1"; shift
  mkdir -p "$tmp/$_n"
  while [ $# -ge 2 ]; do
    mkdir -p "$(dirname "$tmp/$_n/$1")"
    printf '%s\n' "$2" > "$tmp/$_n/$1"
    shift 2
  done
}
cite() { python3 "$lint" "$tmp/$1/docs/register" --citations ${2:+"$2"} 2>&1 || true; }
cite_rc() { python3 "$lint" "$tmp/$1/docs/register" --citations >/dev/null 2>&1; echo $?; }
E1="docs/register/ABC-0001-first.md"; E1T="# first"
E2="docs/register/closed/ABC-0002-second.md"; E2T="# second"

crepo c-pass "$E1" "$E1T" "$E2" "$E2T" AGENTS.md "See ABC-0001, the old ABC-2, and the pre-register #1." \
  docs/reference/x.md "Closed work lives in ABC-0002."
out=$(cite c-pass)
assert_has "citations: every spelling that resolves passes, with the census" \
  "OK -- 2 entries (1 open, 1 closed), 4 citations across 4 files, all resolve." "$out"
[ "$(cite_rc c-pass)" = 0 ] && ok "citations: a resolving register exits 0" || bad "citations: a resolving register exits 0"

crepo c-missing "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "Tracked as ABC-0099."
out=$(cite c-missing)
assert_has "citations: a citation of a missing entry names the file and the id" \
  "[citation-integrity] CLAUDE.md: cites ABC-0099, which is not a register entry" "$out"
assert_has "citations: and the finding count is stated" "1 finding(s)" "$out"
[ "$(cite_rc c-missing)" = 1 ] && ok "citations: a dangling citation exits 1" || bad "citations: a dangling citation exits 1"

crepo c-hex "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "color #123 and #1234 and #123456 and #12345678, item #50, real #2."
out=$(cite c-hex)
assert_has "citations: a bare #NN counts only when it could be one (hex lengths and past-the-register skipped)" "1 citations" "$out"
assert_lacks "citations: and none of those is a finding" "[citation-integrity]" "$out"

crepo c-hexrange "$E1" "$E1T" docs/register/ABC-0999-high.md x CLAUDE.md "color #123 and #abc, real #1."
out=$(cite c-hexrange)
assert_lacks "citations: a hex-length #NN is skipped even inside the allocated range" "[citation-integrity]" "$out"

crepo c-pattern "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "grep ABC-0*45 and see ABC-0001 and docs/ABC-77 and x#9."
out=$(cite c-pattern)
assert_has "citations: a search pattern, a path segment and x#9 are not citations" "1 citations" "$out"
assert_lacks "citations: and none of those is a finding either" "[citation-integrity]" "$out"

crepo c-code "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "Real ABC-0001, planted \`ABC-0998\` and \`\`ABC-0997\`\` quoted."
out=$(cite c-code)
assert_lacks "citations: an id inside an inline code span is not a citation" "ABC-0998" "$out"
assert_lacks "citations: nor one inside a double-backtick span" "ABC-0997" "$out"
assert_has "citations: and only the id outside backticks is counted" "1 citations" "$out"

crepo c-fence "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "Real ABC-0001.
\`\`\`
planted ABC-0996
\`\`\`
~~~
planted ABC-0995
~~~"
out=$(cite c-fence)
assert_lacks "citations: an id inside a fenced block is not a citation" "ABC-0996" "$out"
assert_lacks "citations: nor one inside a tilde fence" "ABC-0995" "$out"

crepo c-outside "$E1" "$E1T" "$E2" "$E2T" CLAUDE.md "Quoted \`ABC-0994\` but cited ABC-0994 too."
out=$(cite c-outside)
assert_has "citations: the same missing id outside backticks is still reported" "cites ABC-0994, which is not a register entry" "$out"

crepo c-width "$E1" "$E1T" "$E2" "$E2T" docs/register/ABC-3-short.md x AGENTS.md "ABC-0001"
assert_has "citations: an entry file not at the register's width is refused, with the rename" \
  "[id-width] docs/register/ABC-3-short.md: entry ids are 4 digits -- rename it ABC-0003-..." "$(cite c-width)"

crepo c-dup "$E1" "$E1T" "$E2" "$E2T" docs/register/ABC-0001-again.md x AGENTS.md "ABC-0001"
out=$(cite c-dup)
case "$out" in
  *"[id-uniqueness] ABC-0001 defined twice in docs/register: ABC-0001-"*) ok "citations: an id defined twice in one directory is refused" ;;
  *) bad "citations: an id defined twice in one directory is refused" ;;
esac

crepo c-both "$E1" "$E1T" "$E2" "$E2T" docs/register/closed/ABC-0001-closed-copy.md x AGENTS.md "ABC-0001"
assert_has "citations: an id in both the open and the closed directory is refused" \
  "[id-uniqueness] ABC-0001 exists in both the open and closed directories" "$(cite c-both)"

crepo c-none AGENTS.md "ABC-0001"
mkdir -p "$tmp/c-none/docs/register"
out=$(cite c-none)
assert_has "citations: no entries at all fails rather than passing vacuously" "found no register entries at all" "$out"
[ "$(cite_rc c-none)" = 1 ] && ok "citations: and exits 1" || bad "citations: and exits 1"

crepo c-zero "$E1" "# no cites"
out=$(cite c-zero)
assert_has "citations: scanning zero citations fails rather than passing vacuously" \
  "scanned zero citations across 1 files" "$out"

crepo c-scope "$E1" "cites ABC-0009" "$E2" "$E2T" docs/reference/a.md "cites ABC-0008" \
  .claude/rules/r.md "cites ABC-0007" docs/reference/ignored.txt "cites ABC-0006"
out=$(cite c-scope)
assert_has "citations: reference pages are scanned" "docs/reference/a.md: cites ABC-0008" "$out"
assert_has "citations: rules are scanned" ".claude/rules/r.md: cites ABC-0007" "$out"
assert_has "citations: the register's own entries are scanned" "docs/register/ABC-0001-first.md: cites ABC-0009" "$out"
assert_lacks "citations: a non-markdown file is not scanned" "ABC-0006" "$out"

# Beyond the port: the prefix is derived, an explicit path replaces the defaults, a missing
# path is refused, and a store with two prefixes is reported rather than guessed at.
crepo c-prefix docs/register/XYZ-0001-first.md "# first" AGENTS.md "XYZ-0001 and ABC-0099 and XYZ-0005."
out=$(cite c-prefix)
assert_has "citations: the prefix comes from the register, not a constant" "cites XYZ-0005, which is not a register entry" "$out"
assert_lacks "citations: a foreign id is not this register's to resolve" "ABC-0099" "$out"

crepo c-two docs/register/XYZ-0001-first.md "# first" docs/register/ABC-0002-second.md "# second" AGENTS.md "XYZ-0001"
assert_has "citations: two prefixes in one register are reported" "[id-integrity]" "$(cite c-two)"

crepo c-paths "$E1" "$E1T" "$E2" "$E2T" AGENTS.md "ABC-0001" notes.md "stale ABC-0042"
out=$(cite c-paths "$tmp/c-paths/notes.md")
assert_has "citations: an explicit path is checked" "notes.md: cites ABC-0042" "$out"
out=$(cite c-paths)
assert_lacks "citations: and without it the defaults do not reach notes.md" "ABC-0042" "$out"
out=$(cite c-paths "$tmp/c-paths/gone.md")
assert_has "citations: an explicit path that does not exist is refused" "[citation-source]" "$out"

# --- absent register is not an error ----------------------------------------------------
python3 "$lint" "$tmp/does-not-exist" --quiet >/dev/null 2>&1 \
  && ok "an absent register exits 0" || bad "an absent register exits 0"

echo ""
echo "passed: $pass   failed: $fail"
[ "$fail" -eq 0 ]
