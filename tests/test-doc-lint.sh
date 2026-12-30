#!/bin/sh
# Tests for doc-lint. Every case PLANTS a defect and asserts it is reported, or plants the
# near-miss and asserts it is not. The near-misses carry as much weight as the defects: a
# lint that fires on a correct document gets switched off, after which it guards nothing.
#
# The case that shaped the config design: a bare `ADR-0009` is AMBIGUOUS in a repository that
# cites several decision logs and CORRECT in a project citing its own. So the owner-prefix
# checks run only where the repository's config declares its owners.
set -eu
# No machine-global git config, so none of its commit hooks fire in the scratch repositories.
. "$(dirname "$0")/git-isolate.sh"

here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
lint="$here/../${SOURCE_DIR}private_dot_local/bin/executable_doc-lint"
pass=0
fail=0
ok()  { pass=$((pass + 1)); echo "ok:   $1"; }
bad() { fail=$((fail + 1)); echo "FAIL: $1"; }
assert_has()   { case "$3" in *"$2"*) ok "$1" ;; *) bad "$1 (expected: $2)" ;; esac; }
assert_lacks() { case "$3" in *"$2"*) bad "$1 (did NOT expect: $2)" ;; *) ok "$1" ;; esac; }

_t=${TMPDIR:-/tmp}; _t=${_t%/}
tmp=$(mktemp -d "$_t/doc-lint-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

repo() {  # $1 name -> a fresh repo with docs/ tracked
  r="$tmp/$1"; mkdir -p "$r/docs"; git -C "$r" init -q
  echo "# real" > "$r/docs/real.md"
  echo "$r"
}
put() {   # $1 repo  $2 text -> write docs/t.md and stage it
  printf '%s\n' "$2" > "$1/docs/t.md"; git -C "$1" add -A
}
run() { (cd "$1" && python3 "$lint" 2>&1) || true; }

# --- universal checks, no config ---------------------------------------------------------
r=$(repo plain)
put "$r" "See [[some-memory-slug]] for why."
assert_has "a wikilink is reported" "[wikilink]" "$(run "$r")"
put "$r" "As recorded (memory some-slug-name), this holds."
assert_has "a parenthesized memory pointer is reported" "[memory-ptr]" "$(run "$r")"
put "$r" "The memory \`some-slug-name\` says so."
assert_has "a bare memory pointer is reported" "[memory-ptr]" "$(run "$r")"
put "$r" "Grounded in (memory: \`colon-form-slug\`) here."
assert_has "a (memory: \`slug\`) pointer is reported" "colon-form-slug" "$(run "$r")"
put "$r" "- **Memories:** \`bold-first-slug\`, \`second-slug\` and \`third-slug\`."
out=$(run "$r")
assert_has "a bold Memories: list's first item is reported" "bold-first-slug" "$out"
assert_has "a list's second item is reported" "second-slug" "$out"
assert_has "a list's third item is reported" "third-slug" "$out"
put "$r" "Memories \`only-slug\` shaped this; see also \`docs/real.md\`."
assert_lacks "a later code span that is not a list item is not a memory" "real.md" "$(run "$r")"
put "$r" "**Detection is now automatic rather than a memory:** \`some-tool\` runs it."
assert_lacks "the word memory ending a bold phrase is not a pointer" "some-tool" "$(run "$r")"
put "$r" "Syntax is \`[[slug-name]]\` and \`(memory a-b)\`, quoted."
assert_lacks "a quoted form is a mention, not a use" "[memory-ptr]" "$(run "$r")"
assert_lacks "a quoted wikilink is a mention, not a use" "[wikilink]" "$(run "$r")"
put "$r" "Read \`docs/missing.md\` next."
assert_has "an untracked path in a tracked directory is reported" "[dangling-path]" "$(run "$r")"
put "$r" "Read \`docs/real.md\` next."
assert_lacks "a tracked path is not reported" "[dangling-path]" "$(run "$r")"
put "$r" "See \`docs/real.md:32-37\` for the range."
assert_lacks "a line-range suffix is not part of the path" "[dangling-path]" "$(run "$r")"
put "$r" "See \`docs/real.md:89-106,143-196\` for both blocks."
assert_lacks "a comma list of lines and ranges is not part of the path" "[dangling-path]" "$(run "$r")"
put "$r" "See \`docs/missing.md:1,2,3-4\` for the lines."
assert_has "a missing path with a line list is still reported" "[dangling-path]" "$(run "$r")"
put "$r" "Run \`docs/real.md check\` to verify."
assert_lacks "a command argument in the span is not part of the path" "[dangling-path]" "$(run "$r")"
put "$r" "Run \`docs/missing.md check\` to verify."
assert_has "a missing path followed by an argument is still reported" "[dangling-path]" "$(run "$r")"
assert_has "no config is SAID, not implied to be full coverage" "no config found" "$(run "$r")"

# --- broken-link: a relative markdown link resolved from the citing file's directory ----------
# A renderer resolves `](x)` against the file's own directory, so that is what is checked. The
# defect that motivated it: a document moved one level deeper keeps `../` links that now miss.
r=$(repo links)
mkdir -p "$r/docs/sub"; echo "# deep" > "$r/docs/sub/deep.md"; git -C "$r" add -A
put "$r" "See [the guide](missing.md)."
out=$(run "$r")
assert_has "a link to an untracked sibling is reported" "[broken-link] docs/t.md:1" "$out"
assert_has "the message names where the link resolved" "docs/missing.md" "$out"
assert_has "the message ends by saying where to look to tell a moved target from a finished one" \
  "drop the link. To tell which, check the code, the deployed setting or the repository it describes." "$out"
put "$r" "See [the runbook](../gone/a.md)."
assert_has "a ../ link to an untracked path is reported" "[broken-link]" "$(run "$r")"
put "$r" "See [the guide](real.md), [deep](sub/deep.md) and [up](../docs/real.md)."
assert_lacks "links that resolve from the file's directory are not reported" "[broken-link]" "$(run "$r")"
put "$r" "See [a section](./real.md#why) and [here](#anchor) and [dir](sub/) and [up](../docs/)."
assert_lacks "an anchor, a fragment and a tracked directory are not reported" "[broken-link]" "$(run "$r")"
put "$r" "See [site](https://example.com/missing.md), [mail](mailto:a@b.c) and [abs](/etc/missing.md)."
assert_lacks "a URL, a scheme and an absolute path are not reported" "[broken-link]" "$(run "$r")"
put "$r" "See [another repo](../../elsewhere/x.md)."
assert_lacks "a link that leaves the repository is not reported (another index)" "[broken-link]" "$(run "$r")"
put "$r" "The syntax is \`[x](missing.md)\`, quoted."
assert_lacks "a link inside a code span is a mention" "[broken-link]" "$(run "$r")"
printf '%s\n' '```' '[x](missing.md)' '```' > "$r/docs/t.md"; git -C "$r" add -A
assert_lacks "a link inside a fenced block is a mention" "[broken-link]" "$(run "$r")"
put "$r" "See [the record](<slug>.md) and [entry](NN-x.md)."
assert_lacks "a placeholder target is not reported" "[broken-link]" "$(run "$r")"
put "$r" "See [rooted](docs/real.md)."
assert_lacks "a bare target that resolves from the repository root is not a broken link" "[broken-link]" "$(run "$r")"
put "$r" "See [rooted](docs/missing.md)."
out=$(run "$r")
assert_has "a bare target that resolves from neither place is reported" "[broken-link]" "$out"
assert_lacks "a broken link is not also reported as a dangling path" "[dangling-path]" "$out"
put "$r" "See [the guide](missing.md)."
out=$( (cd "$r" && python3 "$lint" --blocking-only >/dev/null 2>&1) && echo rc=0 || echo rc=1)
assert_has "a broken link is blocking" "rc=1" "$out"
printf 'frozen: docs/\n' > "$r/.doc-lint"
assert_lacks "a broken link under a frozen prefix is not reported" "[broken-link]" "$(run "$r")"
rm "$r/.doc-lint"
git -C "$r" commit -qm base --no-verify
printf '%s\n' "See [the guide](missing.md)." "New: [other](also-missing.md)." > "$r/docs/t.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_has "under --added-only a broken link on an added line is reported" "also-missing.md" "$out"
assert_lacks "under --added-only an unchanged line's broken link is not" "docs/missing.md" "$out"

# --- the owner-prefix checks are config-gated --------------------------------------------
put "$r" "Per ADR-0009, and per 0009 D1."
out=$(run "$r")
assert_lacks "without adr-owners a bare ADR is correct (a project citing itself)" "[bare-adr]" "$out"
assert_lacks "without adr-owners a bare number+decision is not reported" "[bare-adr-decision]" "$out"

r=$(repo owners)
printf 'adr-owners: ABC XYZ\nid-prefixes: ABC\nfrozen: docs/archive/\n' > "$r/.doc-lint"
put "$r" "Per ADR-0009, per ADR 0010, and per 0011 D1."
out=$(run "$r")
assert_has "with adr-owners a bare ADR is reported" "[bare-adr]" "$out"
assert_has "the space form is the same defect" "ADR 0010" "$out"
assert_has "a bare number+decision is reported" "[bare-adr-decision]" "$out"
assert_has "the fix names the configured owners" "ABC-ADR-" "$out"
put "$r" "Per ABC-ADR-0009 and XYZ-ADR-0010 D1, quoting \`ADR-0011\`."
out=$(run "$r")
assert_lacks "a prefixed citation passes" "[bare-adr]" "$out"
assert_lacks "a prefixed citation with a decision passes" "[bare-adr-decision]" "$out"
put "$r" "Covered by ABC-11/12/13."
assert_has "id shorthand is reported" "[id-shorthand]" "$(run "$r")"
put "$r" "Covered by ABC-11, 2026-09-04."
assert_lacks "an id followed by a date is not shorthand" "[id-shorthand]" "$(run "$r")"
mkdir -p "$r/docs/archive"; echo "Per ADR-0009." > "$r/docs/archive/old.md"; git -C "$r" add -A
assert_lacks "a frozen path is exempt from the reference-form checks" "archive/old.md" "$(run "$r")"

# --- session-path is config-supplied, and bare-in-prose only ------------------------------
r=$(repo sess)
printf 'session-path: /agent-state/(?!<)([A-Za-z0-9-]+)\n' > "$r/.doc-lint"
put "$r" "It lived in /agent-state/some-machine-slug until then."
assert_has "a bare configured session path is reported" "[session-path]" "$(run "$r")"
put "$r" "Run \`ls /agent-state/some-machine-slug\` to see it."
assert_lacks "a code-formatted session path is an operand, not a defect" "[session-path]" "$(run "$r")"

# --- scratch-path: nothing may depend on an area that is cleaned automatically ------------
# Unlike session-path it fires inside code spans and fenced blocks, because a code-formatted
# pointer to a draft in scratch is the common shape of the defect. The marker is the only way
# past it, and only with a reason.
r=$(repo scratch)
mkdir -p "$r/docs/adr"
printf 'scratch-path: \\.cache/agent-scratch|\\.local/state/fleet-exchange\nscratch-defines: docs/adr/0001-scratch.md docs/defs/\n' > "$r/.doc-lint"
put "$r" "The draft is in ~/.cache/agent-scratch/review/note.md for now."
assert_has "a scratch path in prose is reported" "[scratch-path]" "$(run "$r")"
put "$r" "The draft is in \`~/.local/state/fleet-exchange/x/draft.md\`."
assert_has "a code-formatted scratch path is reported, unlike session-path" "[scratch-path]" "$(run "$r")"
put "$r" "$(printf 'Read it:\n\n```sh\ncat ~/.cache/agent-scratch/run/out.txt\n```')"
assert_has "a scratch path inside a fenced block is reported" "[scratch-path]" "$(run "$r")"
put "$r" "Runs wrote to \`~/.cache/agent-scratch/loop/\`. <!-- scratch-ok: the command's output directory; nothing reads it later -->"
assert_lacks "a marked line with a reason passes" "[scratch-path]" "$(run "$r")"
put "$r" "$(printf '```sh\nloop-time run x  # scratch-ok: writes ~/.cache/agent-scratch/loop-time, read by nothing later\n```')"
assert_lacks "a marker in a fenced block's comment passes" "[scratch-path]" "$(run "$r")"
put "$r" "The draft is at \`~/.cache/agent-scratch/d.md\`. <!-- scratch-ok: -->"
out=$(run "$r")
assert_has "a marker with no reason is refused" "[scratch-path]" "$out"
assert_has "the refusal says the reason is missing" "no reason" "$out"
put "$r" "The draft is at \`~/.cache/agent-scratch/d.md\`. scratch-ok:"
assert_has "a bare marker at the end of a line is refused" "no reason" "$(run "$r")"
put "$r" "Scratch is cleaned after three days; the agent-scratch area is for working files."
assert_lacks "naming the area without its path is not a citation" "[scratch-path]" "$(run "$r")"
echo "Areas: ~/.cache/agent-scratch/ and ~/.local/state/fleet-exchange/." > "$r/docs/adr/0001-scratch.md"
mkdir -p "$r/docs/defs"; echo "Also ~/.cache/agent-scratch/." > "$r/docs/defs/a.md"
git -C "$r" add -A
put "$r" "Plain text."
out=$(run "$r")
assert_lacks "a file named in scratch-defines is exempt" "0001-scratch.md" "$out"
assert_lacks "a prefix in scratch-defines exempts what is under it" "defs/a.md" "$out"
echo "Also ~/.cache/agent-scratch/." > "$r/docs/adr/0002-other.md"; git -C "$r" add -A
assert_has "a file beside a defined one is still checked" "0002-other.md" "$(run "$r")"
git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m base
printf 'Also ~/.cache/agent-scratch/.\nA new clean line.\n' > "$r/docs/adr/0002-other.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/adr/0002-other.md 2>&1) || true)
assert_lacks "--added-only ignores an inherited scratch citation" "[scratch-path]" "$out"
printf 'Also ~/.cache/agent-scratch/.\nNow see ~/.local/state/fleet-exchange/a/b.md.\n' > "$r/docs/adr/0002-other.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/adr/0002-other.md 2>&1) || true)
assert_has "--added-only reports an added scratch citation" "0002-other.md:2" "$out"
r2=$(repo noscratch)
put "$r2" "The draft is in ~/.cache/agent-scratch/x.md."
out=$(run "$r2")
assert_lacks "without scratch-path the check does not run" "[scratch-path]" "$out"
assert_has "with no scratch-path, doc-lint says the scratch check is off" "scratch check is off" "$out"
printf 'scratch-paths: x\n' > "$r2/.doc-lint"
assert_has "a mistyped scratch- key is reported" "scratch-paths" "$(run "$r2")"

# --- ledger sections: a memory named in a ledger of absorbed memories is an identifier ------
r=$(repo ledger)
printf 'ledger-sections: Provenance\n' > "$r/.doc-lint"
put "$r" "$(printf '## Rule\n\nBody text.\n\n### Provenance\n\nAbsorbs: memory `some-old-slug`.\n\n#### Sub\n\nAlso memory `another-slug`.\n\n### After\n\nSee memory `later-slug`.')"
out=$(run "$r")
assert_lacks "a memory named in a ledger section is not reported" "some-old-slug" "$out"
assert_lacks "a ledger's sub-heading stays inside the ledger" "another-slug" "$out"
assert_has "the ledger ends at the next heading of its level" "later-slug" "$out"
r=$(repo noledger)
put "$r" "$(printf '### Provenance\n\nAbsorbs: memory `some-old-slug`.')"
assert_has "without ledger-sections the same line is reported" "some-old-slug" "$(run "$r")"

# --- the ratchet: only added lines block ---------------------------------------------------
r=$(repo ratchet)
printf 'adr-owners: ABC\n' > "$r/.doc-lint"
printf 'Old line citing ADR-0001.\n' > "$r/docs/t.md"
git -C "$r" add -A && git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m base
printf 'Old line citing ADR-0001.\nNew clean line.\n' > "$r/docs/t.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/t.md 2>&1) || true)
assert_lacks "--added-only ignores an inherited defect on an untouched line" "[bare-adr]" "$out"
printf 'Old line citing ADR-0001.\nNew line citing ADR-0002.\n' > "$r/docs/t.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/t.md 2>&1) || true)
assert_has "--added-only reports a defect on an added line" "ADR-0002" "$out"
(cd "$r" && python3 "$lint" --added-only --blocking-only docs/t.md >/dev/null 2>&1) \
  && bad "a blocking finding exits non-zero" || ok "a blocking finding exits non-zero"

# --- spec decisions: a spec or plan names a durable home for each decision ----------------
# Enabled by spec-dirs:. Covers documents dated on or after spec-cutover:, reads the WHOLE staged
# document (a status change can finish a spec without touching its decisions), and treats a
# document moved out of spec-dirs, or deleted, as finished.
r=$(repo specs)
mkdir -p "$r/docs/specs" "$r/docs/adr" "$r/docs/register"
printf 'spec-dirs: docs/specs/\nspec-cutover: 2026-10-01\nown-prefix: ABC\nadr-dir: docs/adr/\nregister-dir: docs/register/\n' > "$r/.doc-lint"
echo "# A decision" > "$r/docs/adr/0007-a-decision.md"
echo "# A thing" > "$r/docs/register/ABC-0012-a-thing.md"
echo "# Guide" > "$r/docs/guide.md"
git -C "$r" add -A
git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m base
spec() {  # $1 filename  $2 content -> write docs/specs/$1, stage it, run the staged check on it
  printf '%s\n' "$2" > "$r/docs/specs/$1"; git -C "$r" add -A
  (cd "$r" && python3 "$lint" --added-only --blocking-only "docs/specs/$1" 2>&1) || true
}
unstage() { git -C "$r" rm -q --cached -r docs/specs >/dev/null 2>&1 || true; rm -rf "$r/docs/specs"; mkdir -p "$r/docs/specs"; }
body() {  # $1 status line  $2 decisions section body
  printf '# A spec\n\n%s\n\n## Goal\n\nText.\n\n## Decisions\n\n%s\n' "$1" "$2"
}
GOOD='- Use the own log — ADR-0007
- Cite another owner — XYZ-ADR-0003
- Track it — ABC-0012
- Write it down — docs/guide.md
- Share a helper — other:lib/x.sh
- Not yet placed — pending
- Not taken — dropped'

out=$(spec 2026-10-02-a.md "$(printf '# A spec\n\nStatus: draft\n\n## Goal\n\nText.\n')")
assert_has "a spec with no Decisions section is refused" "[spec-decisions]" "$out"
out=$(spec 2026-10-02-a.md "$(printf '# A spec\n\n## Decisions\n\nNone.\n')")
assert_has "a spec with no status line is refused" "[spec-status]" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' "$GOOD")")
assert_lacks "every home form is accepted in an open spec" "[spec-" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- Own log, missing — ADR-0099')")
assert_has "an own ADR id that does not resolve is refused" "ADR-0099" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- Own register, missing — ABC-0099')")
assert_has "an own register id that does not resolve is refused" "ABC-0099" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- A path, missing — docs/nope.md')")
assert_has "a path home that is not tracked is refused" "docs/nope.md" "$out"
echo "# other" > "$r/docs/specs/2026-10-03-other.md"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- Another spec — docs/specs/2026-10-03-other.md')")
assert_has "a spec cannot be a decision's home" "[spec-decisions]" "$out"
unstage
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- Decided somewhere — TBD')")
assert_has "a home that fits no form is refused" "TBD" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' '- A decision with no home at all')")
assert_has "an entry with no home is refused" "[spec-decisions]" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' 'None.')")
assert_lacks "a section holding only None. is accepted" "[spec-" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: draft' "$(printf 'None.\n- But also this — dropped')")")
assert_has "None. alongside an entry is refused" "[spec-decisions]" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: executed 2026-10-04' "$GOOD")")
assert_has "a finished spec holding pending is refused" "[spec-pending]" "$out"
out=$(spec 2026-10-02-a.md "$(body 'Status: executed 2026-10-04' '- Not taken — dropped')")
assert_lacks "a finished spec with no pending home is accepted" "[spec-" "$out"
for st in '- **Status:** Executed, merged' '**Status**: abandoned' '> **Status (2026-10-05):** superseded' 'Status: ✅ executed'; do
  out=$(spec 2026-10-02-a.md "$(body "$st" '- Still open — pending')")
  assert_has "status markup '$st' reads as finished" "[spec-pending]" "$out"
done
out=$(spec 2026-10-02-a.md "$(body '**Status:** executing now' '- Still open — pending')")
assert_lacks "a status word that only starts like a finished one is not finished" "[spec-pending]" "$out"
unstage
out=$(spec 2026-09-01-old.md "$(printf '# Old spec\n\nNo section at all.\n')")
assert_lacks "a spec dated before the cutover is not checked" "[spec-" "$out"
unstage
printf '# Notes\n' > "$r/docs/specs/README.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only docs/specs/README.md 2>&1) || true)
assert_has "an undated file in spec-dirs is reported as advisory" "[spec-undated]" "$out"
unstage

# The whole document is read: finishing a spec by editing only its status line still refuses the
# pending entry on a line the commit does not touch.
printf '%s\n' "$(body 'Status: draft' '- Still open — pending')" > "$r/docs/specs/2026-10-06-b.md"
git -C "$r" add -A && git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m b
printf '%s\n' "$(body 'Status: executed' '- Still open — pending')" > "$r/docs/specs/2026-10-06-b.md"; git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/specs/2026-10-06-b.md 2>&1) || true)
assert_has "--added-only still refuses pending on an untouched line once finished" "[spec-pending]" "$out"
git -C "$r" checkout -q HEAD -- docs/specs/2026-10-06-b.md

# Moving a spec out of spec-dirs, or deleting it, finishes it.
mkdir -p "$r/docs/archive"; git -C "$r" mv docs/specs/2026-10-06-b.md docs/archive/2026-10-06-b.md
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only docs/archive/2026-10-06-b.md 2>&1) || true)
assert_has "moving a spec holding pending out of spec-dirs is refused" "[spec-pending]" "$out"
git -C "$r" reset -q --hard HEAD
git -C "$r" rm -q docs/specs/2026-10-06-b.md
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_has "deleting a spec holding pending is refused" "[spec-pending]" "$out"
git -C "$r" reset -q --hard HEAD

# A `*` as one whole path segment of a spec-dirs value matches exactly one segment, so the check
# reaches an initiative folder's specs/ without reaching its research/ sibling. A value without
# `*` keeps its plain prefix meaning.
r=$(repo pat)
printf 'spec-dirs: docs/initiatives/*/specs/ docs/specs/\n' > "$r/.doc-lint"
echo "# Guide" > "$r/docs/guide.md"
git -C "$r" add -A
git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m base
pat() {  # $1 path under docs/  $2 content -> write it, stage it, run the staged check on it
  mkdir -p "$r/docs/$(dirname "$1")"; printf '%s\n' "$2" > "$r/docs/$1"; git -C "$r" add -A
  (cd "$r" && python3 "$lint" --added-only --blocking-only "docs/$1" 2>&1) || true
}
NODEC=$(printf '# A spec\n\nStatus: draft\n\n## Goal\n\nText.\n')
I=initiatives/ABC-0001-x
out=$(pat $I/specs/2026-10-02-a.md "$NODEC")
assert_has "a spec without Decisions inside a matched initiative folder is refused" "[spec-decisions]" "$out"
out=$(pat $I/specs/2026-10-02-a.md "$(body 'Status: draft' '- Open — pending')")
assert_lacks "a well-formed spec in a matched folder is accepted" "[spec-" "$out"
out=$(pat $I/research/2026-10-02-r.md "$NODEC")
assert_lacks "a research note in the sibling research/ directory is not checked" "[spec-" "$out"
out=$(pat $I/deep/specs/2026-10-02-d.md "$NODEC")
assert_lacks "a directory two segments deep does not match a one-segment star" "[spec-" "$out"
out=$(pat initiatives/specs/2026-10-02-z.md "$NODEC")
assert_lacks "the star does not match zero segments" "[spec-" "$out"
out=$(pat specs/2026-10-02-p.md "$NODEC")
assert_has "a plain prefix in the same config keeps its meaning" "[spec-decisions]" "$out"
out=$(pat $I/specs/sub/2026-10-02-s.md "$NODEC")
assert_has "a matched folder is searched recursively, as a plain prefix is" "[spec-decisions]" "$out"
git -C "$r" reset -q --hard HEAD; git -C "$r" clean -qfd
# A finished spec moved from a matched folder to docs/archive/ is refused while it holds pending.
mkdir -p "$r/docs/$I/specs" "$r/docs/$I/research" "$r/docs/archive/$I/specs"
printf '%s\n' "$(body 'Status: executed' '- Still open — pending')" > "$r/docs/$I/specs/2026-10-06-b.md"
git -C "$r" add -A && git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m b
mkdir -p "$r/docs/archive/$I/specs"
git -C "$r" mv "docs/$I/specs/2026-10-06-b.md" "docs/archive/$I/specs/2026-10-06-b.md"
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_has "moving a spec holding pending from a matched folder to docs/archive/ is refused" "[spec-pending]" "$out"
git -C "$r" reset -q --hard HEAD
# The same move with every decision homed is accepted.
printf '%s\n' "$(body 'Status: executed' '- Not taken — dropped')" > "$r/docs/$I/specs/2026-10-06-b.md"
git -C "$r" add -A && git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m c
mkdir -p "$r/docs/archive/$I/specs"
git -C "$r" mv "docs/$I/specs/2026-10-06-b.md" "docs/archive/$I/specs/2026-10-06-b.md"
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_lacks "archiving a finished spec with every decision homed is accepted" "[spec-" "$out"
git -C "$r" reset -q --hard HEAD
# Promoting and archiving in ONE commit, as an initiative's close sequence prescribes: the check reads
# the STAGED copy at its new path, not the pre-change copy at the old one. It read the old one until
# the first real initiative close was refused for decisions the staged copy had already promoted.
printf '%s\n' "$(body 'Status: executed' '- Still open — pending')" > "$r/docs/$I/specs/2026-10-06-b.md"
git -C "$r" add -A && git -C "$r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m d
printf '%s\n' "$(body 'Status: executed' '- Now placed — docs/guide.md')" > "$r/docs/$I/specs/2026-10-06-b.md"
git -C "$r" add -A; mkdir -p "$r/docs/archive/$I/specs"
git -C "$r" mv "docs/$I/specs/2026-10-06-b.md" "docs/archive/$I/specs/2026-10-06-b.md"
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_lacks "promoting and archiving in one commit is accepted" "[spec-pending]" "$out"
git -C "$r" reset -q --hard HEAD
# The near miss: moved in the same commit, but the staged copy still holds pending.
printf '%s\n' "$(body 'Status: executed' '- Still open — pending
- Now placed — docs/guide.md')" > "$r/docs/$I/specs/2026-10-06-b.md"
git -C "$r" add -A; mkdir -p "$r/docs/archive/$I/specs"
git -C "$r" mv "docs/$I/specs/2026-10-06-b.md" "docs/archive/$I/specs/2026-10-06-b.md"
out=$( (cd "$r" && python3 "$lint" --added-only --blocking-only 2>&1) || true)
assert_has "an edited, moved spec whose staged copy still holds pending is refused" "[spec-pending]" "$out"
git -C "$r" reset -q --hard HEAD

# Inside a git hook, git exports GIT_DIR and GIT_INDEX_FILE. Point them at a DIFFERENT repository:
# the linted repository must still be answered by its own index.
other="$tmp/otherrepo"; mkdir -p "$other"; git -C "$other" init -q; echo x > "$other/x.md"; git -C "$other" add -A
printf '%s\n' "$NODEC" > "$r/docs/$I/specs/2026-10-07-h.md"; git -C "$r" add -A
out=$( (cd "$r" && GIT_DIR="$other/.git" GIT_INDEX_FILE="$other/.git/index" python3 "$lint" --added-only --blocking-only "docs/$I/specs/2026-10-07-h.md" 2>&1) || true)
assert_has "with another repository's GIT_DIR exported, the linted repository is still read" "[spec-decisions]" "$out"
out=$( (cd "$r" && GIT_DIR=.git GIT_INDEX_FILE=.git/index python3 "$lint" --added-only --blocking-only "docs/$I/specs/2026-10-07-h.md" 2>&1) || true)
assert_has "with the linted repository's own GIT_DIR exported, as in its own hook, it is still read" "[spec-decisions]" "$out"
git -C "$r" reset -q --hard HEAD; git -C "$r" clean -qfd

# Configuration: off is said aloud, and a mistyped key is not silently ignored.
r2=$(repo nospec)
put "$r2" "Plain text."
assert_has "with no spec-dirs, doc-lint says the spec check is off" "spec check is off" "$(run "$r2")"
printf 'spec-dir: docs/specs/\n' > "$r2/.doc-lint"
assert_has "a mistyped spec- key is reported" "spec-dir" "$(run "$r2")"

# --- line-ref: a file and line number with no commit on the line ------------------------------
r=$(repo lineref)
mkdir -p "$r/bin"; echo "x" > "$r/bin/tool"
for cited in 'See `docs/real.md:32` for it.' 'See docs/real.md:32-37 in prose.' \
    'The lines are `src/thing.py:147,177`.' 'In `bin/tool:5`.' 'In `other-repo:src/thing.py:147`.' \
    'At `Makefile:12`.' '`thing.py:147` was defaced.' 'Read `thing.py:147` on 2026-12-21.' \
    'Compare `https://example.com/a` with `thing.py:147`.'; do
  put "$r" "$cited"
  assert_has "a file:line with no commit is reported: $cited" "[line-ref]" "$(run "$r")"
done
for fine in 'They are `thing.py:177` at `abc1234`.' 'See `abc1234:src/thing.py:147`.' \
    'At commit 1234567, `thing.py:12` read so.' 'See `thing.py:12@abc1234d`.' \
    'It failed at 14:57, and again at 2026-12-21T09:05:00.' 'It listens on `localhost:8080`.' \
    'Reach `example.com:443` or `10.0.0.1:22` or `db.example.org:22`.' \
    'See http://localhost:3000/a.py:12 or `https://forge.example/o/r/a.py:12`.' \
    'The image is `nginx:1.25` on `node:22`.' 'The form is `<file>.py:12`.'; do
  put "$r" "$fine"
  assert_lacks "not a line reference without a commit: $fine" "[line-ref]" "$(run "$r")"
done
put "$r" '```
thing.py:147: error
```'
assert_lacks "a file:line in a fenced block is not reported" "[line-ref]" "$(run "$r")"
put "$r" 'See `thing.py:147`.'
assert_lacks "line-ref is advisory" "[line-ref]" "$( (cd "$r" && python3 "$lint" --blocking-only 2>&1) || true)"
if (cd "$r" && python3 "$lint" >/dev/null 2>&1); then ok "line-ref alone exits 0"; else bad "line-ref alone exits 0"; fi
printf 'frozen: docs/\n' > "$r/.doc-lint"
assert_lacks "a frozen file's file:line is not reported" "[line-ref]" "$(run "$r")"

# The Brewfile at its place below the source folder: a cited line of it, and a link that still leads to
# the checkout's top.
r=$(repo brewfile)
list="${SOURCE_DIR}dot_homebrew/Brewfile"
put "$r" "See \`$list:12\`."
assert_has "a cited line of the Brewfile is reported" "[line-ref]" "$(run "$r")"
mkdir -p "$r/$(dirname "$list")"; cp "$here/../$list" "$r/$list"
put "$r" "See [the list](../$list) and [the old one](../Brewfile)."
out=$(run "$r")
assert_has "a link to the Brewfile's old place is reported" "link \`../Brewfile\`" "$out"
assert_lacks "a link to the Brewfile's place is not reported" "link \`../$list\`" "$out"

# A plain run prints one line for each file, with its count; --list-line-refs prints each finding.
r=$(repo lineref-count)
printf '%s\n' 'See `a.py:1`.' > "$r/docs/one.md"
printf '%s\n' 'See `b.py:2`.' 'See `c.py:3`.' 'Both `d.py:4` and `e.py:5`.' > "$r/docs/many.md"
git -C "$r" add -A
out=$( (cd "$r" && python3 "$lint" 2>"$tmp/err") ) && rc=0 || rc=$?
err=$(cat "$tmp/err")
assert_has "a plain run exits 0 on line-ref alone" "rc=0" "rc=$rc"
assert_has "a plain run prints one line for each file, with its count" \
  "$(printf '%s\n' '[line-ref] docs/many.md: 4 line references with no commit' \
                   '[line-ref] docs/one.md: 1 line reference with no commit')" "$out"
assert_has "a plain run prints no other line-ref line" "lines=2" \
  "lines=$(printf '%s\n' "$out" | grep -c .)"
assert_has "the total counts each finding" "0 blocking, 5 advisory" "$err"
assert_has "a plain run names the flag once" "mentions=1" \
  "mentions=$(printf '%s\n%s\n' "$out" "$err" | grep -c -e '--list-line-refs')"

out=$( (cd "$r" && python3 "$lint" --list-line-refs 2>"$tmp/err") ) && rc=0 || rc=$?
err=$(cat "$tmp/err")
assert_has "--list-line-refs exits 0 on line-ref alone" "rc=0" "rc=$rc"
assert_has "--list-line-refs prints each finding with its line and message" \
  '[line-ref] docs/many.md:2: `c.py:3` cites a line with no commit, and lines move' "$out"
assert_has "--list-line-refs prints the one-finding file's finding" \
  '[line-ref] docs/one.md:1: `a.py:1` cites a line with no commit' "$out"
assert_has "--list-line-refs prints a line for each finding" "lines=5" \
  "lines=$(printf '%s\n' "$out" | grep -c '^\[line-ref\] docs/[a-z]*\.md:[0-9]')"
assert_lacks "--list-line-refs prints no count line" "with no commit" "$(printf '%s\n' "$out" | grep -v ':[0-9]')"
assert_has "the total is the same under the flag" "0 blocking, 5 advisory" "$err"
assert_lacks "the flag is not named when it was given" "--list-line-refs" "$out$err"

printf '%s\n' 'See [gone](gone.md) and `a.py:1`.' > "$r/docs/one.md"; git -C "$r" add -A
for flags in '--blocking-only' '--blocking-only --list-line-refs'; do
  # shellcheck disable=SC2086
  out=$( (cd "$r" && python3 "$lint" $flags 2>&1) ) && rc=0 || rc=$?
  assert_has "$flags keeps the blocking finding" "[broken-link] docs/one.md:1" "$out"
  assert_has "$flags exits 1 on a blocking finding" "rc=1" "rc=$rc"
  assert_lacks "$flags hides every line-ref" "[line-ref]" "$out"
  assert_lacks "$flags does not name the flag" "--list-line-refs" "$out"
done
assert_has "--help names the flag" "--list-line-refs" "$(python3 "$lint" --help)"

echo ""
echo "passed: $pass   failed: $fail"
[ "$fail" -eq 0 ]
