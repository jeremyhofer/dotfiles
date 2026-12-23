#!/usr/bin/env zsh
# Unit test for context-footprint. Everything the meter reads is redirected via
# $CONTEXT_FOOTPRINT_HOME / _ROOT / _STATE, so the suite measures a fixture tree and never the
# real machine -- a test that read the live ~/.claude would change its own expected numbers every
# time a skill was added.
#
# It asks the runner for the caller's TMPPREFIX (`env` line in tests/coverage.map): zsh writes a
# here-document's temporary file under it, and under /tmp without it, which an agent sandbox refuses.
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u
HERE=${0:A:h}
TOOL="$HERE/../private_dot_local/bin/executable_context-footprint"
[[ -f "$TOOL" ]] || { print "FAIL: tool not found at $TOOL"; exit 1 }

fail=0
ok()  { print "ok:   $1" }
bad() { print "FAIL: $1"; fail=1 }

T=$(mktemp -d "$_TMP/test-context-footprint.XXXXXX"); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/home/.claude/rules" "$T/home/.claude/skills/alpha" "$T/proj/.claude/skills"

# A three-deep import chain. Transitivity is the point: a real global CLAUDE.md can be 8 KB of its
# own text pointing at a 74 KB file that itself points somewhere else, so a meter that
# followed only one hop would under-report the single largest component in the system.
print -n 'AAAA\n@mid.md\n'            > "$T/home/.claude/CLAUDE.md"   # 12 bytes
print -n 'BBBBBBBB\n@deep.md\n'       > "$T/home/.claude/mid.md"      # 19 bytes
print -n 'CCCCCCCCCCCCCCCC\n'         > "$T/home/.claude/deep.md"     # 17 bytes
print -n 'RRRR\n'                     > "$T/home/.claude/rules/r.md"  # 5 bytes
print -n 'PPPPPPPP\n'                 > "$T/proj/CLAUDE.md"           # 9 bytes

cat > "$T/home/.claude/skills/alpha/SKILL.md" <<'SK'
---
name: alpha
description: hello
---
a body that must NOT be counted, because only the description is always-on
SK

slug="${T//\//-}-proj"
mkdir -p "$T/home/.claude/projects/$slug/memory"
print -n 'MMMM\n' > "$T/home/.claude/projects/$slug/memory/MEMORY.md"   # 5 bytes

# Reproduce the sandbox mask: a path that EXISTS but is not a readable directory. On the live
# machine ~/.claude/agents is a character device; here a plain file provokes the same branch.
print -n 'x' > "$T/home/.claude/agents"

run() { CONTEXT_FOOTPRINT_HOME="$T/home" CONTEXT_FOOTPRINT_ROOT="$T/proj" \
        CONTEXT_FOOTPRINT_STATE="$T/state.tsv" python3 "$TOOL" "$@" 2>&1 }

out=$(run --no-delta)
# 35 = mid.md (18) + deep.md (17). One hop alone would be 18, so this number distinguishes a
# transitive walk from a single-level one -- which is the entire claim being made.
bytes_col() { print -r -- "$1" | awk -v pat="$2" '$0 ~ pat {for(i=1;i<=NF;i++) if($i ~ /%$/) {print $(i-1); exit}}' }
imp=$(bytes_col "$out" "its @imports")
[[ "$imp" == "35" ]] && ok "@imports are resolved TRANSITIVELY (18+17=35, not 18)" \
    || bad "import chain not resolved transitively, got '$imp': $out"

# The load-bearing assertion of the whole tool: an unreadable component must not read as zero.
[[ "$out" == *"agent descriptions"*"UNREADABLE"* ]] \
    && ok "an unreadable component reports UNREADABLE, not 0" || bad "masked dir counted as 0: $out"
[[ "$out" == *"LOWER BOUND"* ]] \
    && ok "an unreadable component downgrades the total to a lower bound" || bad "no lower-bound warning: $out"

# The description is 7 bytes; the body is ~73. Asserting the exact 7 is what makes this able to
# fail -- "the body does not appear in the output" was true of a tool that printed no bodies at all.
sk=$(bytes_col "$out" "skill descriptions")
[[ "$sk" == "7" ]] && ok "only the frontmatter description is counted, not the skill body" \
    || bad "skill bytes should be 7 (description only), got '$sk'"

# Report, do not gate: over budget still exits 0 unless --check is asked for explicitly.
CONTEXT_BUDGET_TOKENS=1 run --no-delta >/dev/null; rc=$?
(( rc == 0 )) && ok "over budget still exits 0 by default (reports, never gates)" || bad "default gated: rc=$rc"
CONTEXT_BUDGET_TOKENS=1 CONTEXT_FOOTPRINT_HOME="$T/home" CONTEXT_FOOTPRINT_ROOT="$T/proj" \
  CONTEXT_FOOTPRINT_STATE="$T/state.tsv" python3 "$TOOL" --check --no-delta >/dev/null; rc=$?
(( rc == 1 )) && ok "--check exits 1 when over budget" || bad "--check did not fail over budget: rc=$rc"
CONTEXT_BUDGET_TOKENS=999999 CONTEXT_FOOTPRINT_HOME="$T/home" CONTEXT_FOOTPRINT_ROOT="$T/proj" \
  CONTEXT_FOOTPRINT_STATE="$T/state.tsv" python3 "$TOOL" --check --no-delta >/dev/null; rc=$?
(( rc == 0 )) && ok "--check exits 0 when within budget" || bad "--check failed under budget: rc=$rc"

# Delta needs two runs. The first writes state and has nothing to compare against.
rm -f "$T/state.tsv"
run >/dev/null
out=$(run)
[[ "$out" == *"Unchanged since last run"* ]] && ok "a second identical run reports unchanged" \
    || bad "delta missed an unchanged tree: $out"
print -n 'EXTRA-BYTES-HERE\n' >> "$T/proj/CLAUDE.md"
out=$(run)
[[ "$out" == *"Delta since last run: +17"* ]] && ok "delta reports the exact byte growth" \
    || bad "delta wrong after adding 17 bytes: $out"

# A skill reachable from two load paths is one skill. Double-counting it would inflate the very
# component the demote-to-a-skill argument is measured against.
ln -s "$T/home/.claude/skills/alpha" "$T/proj/.claude/skills/alpha-link"
out2=$(run --no-delta)
a=$(bytes_col "$out"  "skill descriptions")
b=$(bytes_col "$out2" "skill descriptions")
[[ "$a" == "$b" ]] && ok "a symlinked skill is counted once, not twice" \
    || bad "symlinked skill double-counted: $a then $b"

out=$(run --json --no-delta)
print -r -- "$out" | jq -e '.total_bytes and .components and .unreadable_components == 1' >/dev/null 2>&1 \
    && ok "--json emits parseable output with the unreadable count" || bad "bad json: $out"

# --- plugin-delivered context (added 2026-09-19) -------------------------------------------------
# Until this date the meter did not look under ~/.claude/plugins/cache at all, so ~14 KB of
# always-on context was missing from a TOTAL that presented itself as a measurement.

mkdir -p "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/skills/pskill" \
         "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/commands" \
         "$T/home/.claude/plugins/cache/mkt/offplug/1.0.0/skills/oskill"

cat > "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/skills/pskill/SKILL.md" <<'SK'
---
name: pskill
description: 123456789
---
body text that must not count
SK
cat > "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/commands/pcmd.md" <<'CM'
---
name: pcmd
description: 1234
---
CM
cat > "$T/home/.claude/plugins/cache/mkt/offplug/1.0.0/skills/oskill/SKILL.md" <<'SK'
---
name: oskill
description: THIS-MUST-NOT-BE-COUNTED-IT-IS-DISABLED
---
SK

cat > "$T/home/.claude/settings.json" <<'ST'
{
  "enabledPlugins": {
    "onplug@mkt": true,
    "offplug@mkt": false
  }
}
ST

out=$(run --no-delta)
ps=$(bytes_col "$out" "plugin skills")
[[ "$ps" == "11" ]] && ok "an ENABLED plugin's skill description is counted (9 chars + leading space + newline)" \
    || bad "plugin skill bytes should be 11, got '$ps': $out"
[[ "$out" != *"THIS-MUST-NOT-BE-COUNTED"* ]] && (( ps == 11 )) \
    && ok "a DISABLED plugin is not counted (cached on disk, absent from context)" \
    || bad "disabled plugin leaked into the total: $out"
pc=$(bytes_col "$out" "plugin cmds/agents")
[[ "$pc" == "6" ]] && ok "a plugin command description is counted" \
    || bad "plugin cmd bytes should be 6, got '$pc': $out"

# A symlinked skill DIRECTORY. find without -L does not descend into one, so these definitions
# used to vanish silently -- not reported unreadable, simply absent. Four real skills were.
mkdir -p "$T/external/linked"
cat > "$T/external/linked/SKILL.md" <<'SK'
---
name: linked
description: 1234567
---
SK
before=$(bytes_col "$(run --no-delta)" "skill descriptions")
ln -s "$T/external/linked" "$T/home/.claude/skills/linked"
after=$(bytes_col "$(run --no-delta)" "skill descriptions")
(( after - before == 9 )) && ok "a skill behind a symlinked DIRECTORY is counted (find -L)" \
    || bad "symlinked skill dir not counted: $before -> $after (expected +9)"

# The hook-injection channel: output is computed, so it is measured by running the hook.
mkdir -p "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/hooks"
cat > "$T/home/.claude/plugins/cache/mkt/onplug/1.0.0/hooks/hooks.json" <<'HK'
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup",
        "hooks": [
          { "type": "command", "command": "printf INJECTED-12345" }
        ]
      }
    ]
  }
}
HK
out=$(run --no-delta)
hb=$(bytes_col "$out" "plugin hook injection")
[[ "$hb" == "14" ]] && ok "a plugin SessionStart hook's injected output is measured" \
    || bad "hook injection should be 14 bytes, got '$hb': $out"

# Opting out must not report zero. A zero here is a lie shaped like a measurement.
out=$(CONTEXT_FOOTPRINT_HOME="$T/home" CONTEXT_FOOTPRINT_ROOT="$T/proj" \
      CONTEXT_FOOTPRINT_STATE="$T/state.tsv" python3 "$TOOL" --no-hook-probe --no-delta 2>&1)
[[ "$out" == *"plugin hook injection"*"UNREADABLE"* || "$out" == *"not probed"* ]] \
    && ok "--no-hook-probe reports the hook channel UNMEASURED, never 0" \
    || bad "--no-hook-probe reported a hook row as zero/absent: $out"

# --- the budget: environment variable, then the domain's ~/.dotlocal/context-budget, then 25000 ----
unset CONTEXT_BUDGET_TOKENS
mkdir -p "$T/home/.dotlocal"
budget_of() { print -r -- "$1" | awk '$1 == "budget" {print $2; exit}' }
out=$(run --no-delta)
[[ "$(budget_of "$out")" == 25000 ]] && ok "no domain file: the default budget, 25000" || bad "default budget wrong: $out"

print '40000' > "$T/home/.dotlocal/context-budget"
out=$(run --no-delta)
[[ "$(budget_of "$out")" == 40000 ]] && ok "a domain's context-budget file sets the budget" || bad "domain budget not used: $out"

print '# this domain keeps its always-on context small\n\n  30000  \n' > "$T/home/.dotlocal/context-budget"
out=$(run --no-delta)
[[ "$(budget_of "$out")" == 30000 ]] && ok "comments, blank lines and padding in the domain file are ignored" || bad "commented domain file misread: $out"

out=$(CONTEXT_BUDGET_TOKENS=5000 run --no-delta)
[[ "$(budget_of "$out")" == 5000 ]] && ok "the environment variable outranks the domain file" || bad "env did not outrank file: $out"

for badval in 'lots' '0' '-5' '12k' '1 2'; do
  print -r -- "$badval" > "$T/home/.dotlocal/context-budget"
  out=$(run --no-delta)
  [[ "$out" == *"context-budget"*"not a positive integer"* && "$(budget_of "$out")" == 25000 ]] \
      && ok "malformed domain budget '$badval' is reported and the default used" \
      || bad "malformed domain budget '$badval' not handled: $out"
done
: > "$T/home/.dotlocal/context-budget"
out=$(run --no-delta)
[[ "$out" == *"context-budget"*"no value"* && "$(budget_of "$out")" == 25000 ]] \
    && ok "an empty domain file is reported and the default used" || bad "empty domain file not handled: $out"
out=$(CONTEXT_BUDGET_TOKENS=5000 run --no-delta)
[[ "$out" != *"context-budget"* ]] && ok "a malformed domain file is not read when the environment variable decides" \
    || bad "domain file consulted despite env: $out"
rm -f "$T/home/.dotlocal/context-budget"

# --- the arithmetic, the guards and the interface, each asserted to the exact number ----------------
# Added with the Python port. The port had to match the shell version number for number, so each case
# here passes against that version too. A case that only the new code could pass would measure the
# port, not the tool. Four kinds of case are the exception. Three came with the divisor of 2.8:
#   - a case whose figure rests on the default divisor;
#   - a case that sets a decimal divisor (1.1, 2.8.1);
#   - the `--help` case that names CONTEXT_BYTES_PER_TOKEN, its two forms and its default.
# The fourth came with `da804e7`, after the port: the three cases that count a project CLAUDE.md's
# own @imports. The shell version divided by 4, read only integers and named no divisor in its help,
# and these cases fail against it. So they measure the later changes, not the port.
F="$T/fx2"; mkdir -p "$F/home/.claude" "$F/proj"
frun() { CONTEXT_FOOTPRINT_HOME="$F/home" CONTEXT_FOOTPRINT_ROOT="$F/proj" \
         CONTEXT_FOOTPRINT_STATE="$F/state.tsv" python3 "$TOOL" "$@" 2>&1 }
frc()  { CONTEXT_FOOTPRINT_HOME="$F/home" CONTEXT_FOOTPRINT_ROOT="$F/proj" \
         CONTEXT_FOOTPRINT_STATE="$F/state.tsv" python3 "$TOOL" "$@" >/dev/null 2>&1; print -r -- $? }
print -n 'aaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"           # 10 bytes
rm -f "$F/state.tsv"

# Token figures truncate toward zero, at the default of 2.8 bytes a token: 10 bytes is 3 tokens, not 4.
out=$(CONTEXT_BUDGET_TOKENS=100 frun --no-delta)
[[ "$out" == *"est. tokens"*"~3  (estimate at 2.8 bytes/token)"* ]] \
    && ok "the token estimate truncates at the default (10 bytes / 2.8 = 3)" || bad "token estimate not truncated: $out"
# A budget of 1 token is 2 bytes (2.8 truncated); over by 8 bytes is 2 tokens (8 / 2.8 = 2.86), not 3.
out=$(CONTEXT_BUDGET_TOKENS=1 frun --no-delta)
[[ "$out" == *"OVER BUDGET by ~2 tokens."* ]] \
    && ok "the over-budget figure truncates ((10-2)/2.8 = 2)" || bad "over-budget figure wrong: $out"
[[ "$out" == *"budget"*" 1  (~2 bytes)"* ]] \
    && ok "the budget's bytes truncate at the default (1 x 2.8 = 2, not 3)" || bad "budget bytes not truncated: $out"
# A budget of 4 tokens is 11 bytes (11.2 truncated); 1 byte of headroom is 0 tokens.
[[ "$(CONTEXT_BUDGET_TOKENS=4 frun --no-delta)" == *"Within budget: ~0 tokens of headroom."* ]] \
    && ok "the headroom figure truncates ((11-10)/2.8 = 0)" || bad "headroom figure wrong"
# The divisor is exact, not a float: 45 tokens at 2.8 is 126 bytes, where 45 * 2.8 in floating point is
# 125.99999999999999 and truncates to 125.
out=$(CONTEXT_BUDGET_TOKENS=45 frun --no-delta)
[[ "$out" == *"budget"*"45  (~126 bytes)"* ]] \
    && ok "the budget in bytes is exact at the default (45 x 2.8 = 126, not 125)" || bad "budget bytes not exact: $out"

# CONTEXT_BYTES_PER_TOKEN takes a decimal, exactly (33 / 1.1 in floating point is 29.999999999999996),
# and still takes every integer literal the shell read, as it read it: 010 is octal 8, not 10.
print -n 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"   # 33 bytes
out=$(CONTEXT_BYTES_PER_TOKEN=1.1 CONTEXT_BUDGET_TOKENS=100 frun --no-delta)
[[ "$out" == *"est. tokens"*"~30  (estimate at 1.1 bytes/token)"* ]] \
    && ok "a decimal divisor is read exactly and printed as written (33 / 1.1 = 30)" || bad "decimal divisor wrong: $out"
out=$(CONTEXT_BYTES_PER_TOKEN=4 CONTEXT_BUDGET_TOKENS=100 frun --no-delta)
[[ "$out" == *"est. tokens"*"~8  (estimate at 4 bytes/token)"* ]] \
    && ok "an integer divisor still works (33 / 4 = 8)" || bad "integer divisor wrong: $out"
out=$(CONTEXT_BYTES_PER_TOKEN=010 CONTEXT_BUDGET_TOKENS=100 frun --no-delta)
[[ "$out" == *"est. tokens"*"~4  (estimate at 010 bytes/token)"* ]] \
    && ok "a leading-zero divisor is still octal (33 / 010 = 33 / 8 = 4)" || bad "octal divisor wrong: $out"
out=$(CONTEXT_BYTES_PER_TOKEN=2.8.1 frun --no-delta); rc=$?
[[ $rc == 1 && "$out" == *"context-footprint: 2.8.1: not a number of bytes per token: an integer, or a decimal such as 2.8"* ]] \
    && ok "a malformed decimal divisor is named, with the forms it takes, and exits 1" || bad "malformed divisor (rc=$rc): $out"
# These cases set 1.1 bytes a token, and they test one of two things.
#   - Truncation against rounding: the budget's bytes (6 x 1.1 is 6.6, 38 x 1.1 is 41.8) and the
#     headroom (2 / 1.1 is 1.8). A float gives the exact figure in each, so they don't test that.
#     The negative delta at 1.1, further down, is of this kind too.
#   - Float against exact: the over-budget figure, since (39 - 6) / 1.1 in floating point is
#     29.999999999999996.
# 2.8 as a float is just under 2.8. So at 2.8 a float truncates low only in multiplication, as
# 45 x 2.8 is 125.99999999999999 (the case above), and never in division. 1.1 as a float is just
# over 1.1, so the reverse holds: only division comes out low.
print -n 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"   # 39 bytes
out=$(CONTEXT_BYTES_PER_TOKEN=1.1 CONTEXT_BUDGET_TOKENS=6 frun --no-delta)
[[ "$out" == *"budget"*" 6  (~6 bytes)"* ]] \
    && ok "the budget's bytes truncate at 1.1 (6 x 1.1 = 6.6 is 6, not 7)" || bad "budget bytes at 1.1 wrong: $out"
[[ "$out" == *"OVER BUDGET by ~30 tokens."* ]] \
    && ok "the over-budget figure is exact at 1.1 ((39-6)/1.1 = 30; a float gives 29)" || bad "over-budget at 1.1 wrong: $out"
out=$(CONTEXT_BYTES_PER_TOKEN=1.1 CONTEXT_BUDGET_TOKENS=38 frun --no-delta)
[[ "$out" == *"budget"*" 38  (~41 bytes)"* && "$out" == *"Within budget: ~1 tokens of headroom."* ]] \
    && ok "the headroom truncates at 1.1 (38 x 1.1 = 41.8 is 41; (41-39)/1.1 = 1.8 is 1, not 2)" \
    || bad "headroom at 1.1 wrong: $out"
print -n 'aaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"           # back to 10 bytes

# The boundary of --check: equal to the budget is not over it.
(( $(CONTEXT_BYTES_PER_TOKEN=1 CONTEXT_BUDGET_TOKENS=10 frc --check --no-delta) == 0 )) \
    && ok "--check: a total equal to the budget is within it" || bad "--check failed at exactly the budget"
(( $(CONTEXT_BYTES_PER_TOKEN=1 CONTEXT_BUDGET_TOKENS=9 frc --check --no-delta) == 1 )) \
    && ok "--check: a total one byte over the budget fails" || bad "--check passed one byte over the budget"

# Shares are whole percents truncated, not rounded: 10 of 30 bytes is 33%, 20 of 30 is 66%.
print -n 'PPPPPPPPPPPPPPPPPPP\n' > "$F/proj/CLAUDE.md"          # 20 bytes
out=$(frun --no-delta)
[[ "$out" == *"global CLAUDE.md"*" 33%"* && "$out" == *"project CLAUDE.md"*" 66%"* ]] \
    && ok "shares are truncated whole percents (33% and 66%, not 33% and 67%)" || bad "share figures wrong: $out"
rm -f "$F/proj/CLAUDE.md"

# A delta toward zero truncates: 15 fewer bytes is -5 tokens (-15 / 2.8 = -5.36), not -6.
print -n 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"                  # 30 bytes
rm -f "$F/state.tsv"; frun >/dev/null
print -n 'aaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"                  # 15 bytes
out=$(frun)
[[ "$out" == *"Delta since last run: -15 bytes (~-5 tokens)."* ]] \
    && ok "a negative delta truncates toward zero (-15 bytes is -5 tokens, not -6)" || bad "negative delta wrong: $out"
# At 2.8, -15 bytes rounds to -5 as well, so this case sets 1.1: -15 / 1.1 = -13.6 is -13, where rounding gives -14.
print -n 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"                  # 30 bytes
rm -f "$F/state.tsv"; frun >/dev/null
print -n 'aaaaaaaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"                  # 15 bytes
out=$(CONTEXT_BYTES_PER_TOKEN=1.1 frun)
[[ "$out" == *"Delta since last run: -15 bytes (~-13 tokens)."* ]] \
    && ok "a negative delta truncates toward zero at 1.1 (-15 bytes is -13 tokens, not -14)" || bad "negative delta at 1.1 wrong: $out"

# An import cycle terminates and counts the files on its path once: mid.md (14) + CLAUDE.md (13) = 27.
print -n 'AAAA\n@mid.md\n'  > "$F/home/.claude/CLAUDE.md"
print -n 'BB\n@CLAUDE.md\n' > "$F/home/.claude/mid.md"
out=$(frun --no-delta)
[[ "$(bytes_col "$out" "its @imports")" == "27" ]] \
    && ok "an import cycle stops at the file already on its path (14+13=27)" || bad "cycle miscounted: $out"
# A file imported from two places is loaded twice, so it counts twice.
print -n 'AAAA\n@mid.md\n@mid.md\n' > "$F/home/.claude/CLAUDE.md"
print -n 'BBBBBBBB\n'              > "$F/home/.claude/mid.md"
out=$(frun --no-delta)
[[ "$(bytes_col "$out" "its @imports")" == "18" ]] \
    && ok "a file imported twice counts twice (9+9=18)" || bad "repeat import miscounted: $out"

# Sizes are bytes: two-byte e-acute and three-byte euro sign.
print -n 'é€\n' > "$F/home/.claude/CLAUDE.md"
out=$(frun --no-delta)
[[ "$(bytes_col "$out" "global CLAUDE.md")" == "6" ]] \
    && ok "a multibyte character is several bytes (e-acute + euro + newline = 6)" || bad "multibyte size wrong: $out"

# A multi-line description counts each continuation line and its newline.
print -n 'aaaaaaaaa\n' > "$F/home/.claude/CLAUDE.md"
mkdir -p "$F/home/.claude/skills/multi"
print -n -- '---\ndescription: ab\n  cd\nnext: x\n---\n' > "$F/home/.claude/skills/multi/SKILL.md"
out=$(frun --no-delta)
[[ "$(bytes_col "$out" "skill descriptions")" == "9" ]] \
    && ok "a description continued on the next line counts both lines (4+5=9)" || bad "continued description miscounted: $out"

# The interface: --help, an unknown argument, and an environment that cannot be used.
# This case runs the tool as `sh <file>`: it is the line-2 shell launcher's coverage. Every other
# case runs it with python3, which is one process launch where `sh <file>` is two.
out=$(sh "$TOOL" --help 2>&1); rc=$?
[[ $rc == 0 && "$out" == "context-footprint "*" measure the always-on context a Claude session carries before it does any work."* \
   && "$out" == *"IT REPORTS, IT DOES NOT GATE"* && "$out" == *"Usage: context-footprint [--json] [--check] [--no-delta] [--no-hook-probe]"* \
   && "$out" == *"--no-hook-probe  do not execute plugin SessionStart hooks"* ]] \
    && ok "--help prints the header text and the usage, and exits 0" || bad "--help wrong (rc=$rc): $out"
[[ "$out" == *"bytes per token  CONTEXT_BYTES_PER_TOKEN, an integer or a decimal such as 2.8,"*"else 2.8: the rate every token figure is estimated at."* ]] \
    && ok "--help names CONTEXT_BYTES_PER_TOKEN, its two forms and its default" || bad "--help lacks the divisor: $out"
out=$(python3 "$TOOL" --bogus 2>&1); rc=$?
[[ $rc == 2 && "$out" == "context-footprint: unknown argument '--bogus' (see --help)" ]] \
    && ok "an unknown argument exits 2 with the one-line message" || bad "unknown argument handled wrong (rc=$rc): $out"
out=$(frun --json --no-delta)
print -r -- "$out" | jq -e '.total_bytes == 19 and ([.components[].bytes | select(. >= 0)] | add) == 19' >/dev/null 2>&1 \
    && ok "--json total is the sum of the component bytes (10 + 9)" || bad "json total wrong: $out"

# A project CLAUDE.md's own @imports load too (notes' CLAUDE.md is the one line `@AGENTS.md`), so a
# meter that sized only the file itself read 11 bytes where the session received about 6 KB. The
# chain is two deep, so a single hop (36) is distinguishable from the transitive sum (36+17=53).
print -n '@AGENTS.md\n'                        > "$F/proj/CLAUDE.md"   # 11 bytes
print -n 'XXXXXXXXXXXXXXXXXXXXXXXXXXXXX\n@d.md\n' > "$F/proj/AGENTS.md"   # 36 bytes
print -n 'DDDDDDDDDDDDDDDD\n'                  > "$F/proj/d.md"        # 17 bytes
out=$(frun --no-delta)
pimp=$(print -r -- "$out" | awk '/project CLAUDE.md/ {p=1; next} p && /its @imports/ {for(i=1;i<=NF;i++) if($i ~ /%$/) {print $(i-1); exit}} {p=0}')
[[ "$pimp" == "53" ]] \
    && ok "a project CLAUDE.md's @imports are counted, transitively (36+17=53), on the row after it" \
    || bad "project @imports not counted, got '$pimp': $out"
[[ "$out" == *"its @imports"*"from ~"*"/proj/CLAUDE.md"* || "$out" == *"its @imports"*"from $F/proj/CLAUDE.md"* ]] \
    && ok "the project imports row names the file that imports them" || bad "project imports row unnamed: $out"
out=$(frun --json --no-delta)
print -r -- "$out" | jq -e '([.components[].bytes | select(. >= 0)] | add) == .total_bytes and any(.components[]; .bytes == 53)' >/dev/null 2>&1 \
    && ok "--json carries the project's imports as a component, in the total" || bad "json without project imports: $out"
rm -f "$F/proj/CLAUDE.md" "$F/proj/AGENTS.md" "$F/proj/d.md"

# CLAUDE.local.md sits beside CLAUDE.md and loads after it, with its own @imports, in every folder of
# the chain. A meter that skipped it read a session's private rules as zero bytes.
print -n 'PPPP\n'                  > "$F/proj/CLAUDE.md"         # 5 bytes
print -n 'LLLLLLLL\n@l.md\n'       > "$F/proj/CLAUDE.local.md"   # 15 bytes
print -n 'IIIIIIIII\n'             > "$F/proj/l.md"              # 10 bytes
out=$(frun --no-delta)
[[ "$out" == *"project CLAUDE.local.md"*"proj/CLAUDE.local.md"* ]] \
    && ok "a project CLAUDE.local.md has its own row" || bad "CLAUDE.local.md not listed: $out"
lb=$(print -r -- "$out" | awk '/project CLAUDE.local.md/ {for(i=1;i<=NF;i++) if($i ~ /%$/) {print $(i-1); exit}}')
li=$(print -r -- "$out" | awk '/project CLAUDE.local.md/ {p=1; next} p && /its @imports/ {for(i=1;i<=NF;i++) if($i ~ /%$/) {print $(i-1); exit}} {p=0}')
[[ "$lb" == "15" && "$li" == "10" ]] \
    && ok "CLAUDE.local.md's bytes (15) and its @imports (10) are counted" || bad "local bytes '$lb' imports '$li': $out"
out=$(frun --json --no-delta)
print -r -- "$out" | jq -e '([.components[].bytes | select(. >= 0)] | add) == .total_bytes and any(.components[]; .bytes == 15)' >/dev/null 2>&1 \
    && ok "--json carries CLAUDE.local.md as a component, in the total" || bad "json without CLAUDE.local.md: $out"
rm -f "$F/proj/CLAUDE.md" "$F/proj/CLAUDE.local.md" "$F/proj/l.md"

# --- the skill listing as delivered (added 2026-12-11) ------------------------------------------
# Claude Code sends ONE budgeted skill listing, not every installed description: past the budget it
# drops descriptions (never names), least-used skills first. The meter read the installed
# descriptions (45.9 KB) where a session carried 30 KB, so the listing a session's transcript
# recorded is the measurement and the installed sum is an upper bound. The fixture is a transcript
# under a scratch HOME; a $TMPDIR path is resolved with realpath first (macOS /var is a link).
L="$(realpath "$T")/lst"; mkdir -p "$L/home/.claude/skills/alpha" "$L/proj"
print -n -- '---\ndescription: hello\n---\n' > "$L/home/.claude/skills/alpha/SKILL.md"   # 7 bytes installed
lslug="${L//\//-}-proj"; ltdir="$L/home/.claude/projects/$lslug"; mkdir -p "$ltdir"
lrun() { CONTEXT_FOOTPRINT_HOME="$L/home" CONTEXT_FOOTPRINT_ROOT="$L/proj" \
         CONTEXT_FOOTPRINT_STATE="$L/state.tsv" python3 "$TOOL" "$@" 2>&1 }

# No transcript at all: the installed sum stays in the total, and the row says so.
out=$(lrun --no-delta)
[[ "$out" == *"skill listing"*"no transcript"* && "$out" == *"installed descriptions"* ]] \
    && ok "no transcript: the listing row says the total used the installed descriptions" \
    || bad "no-transcript fallback not stated: $out"
jout=$(lrun --json --no-delta)
print -r -- "$jout" | jq -e '.skill_listing.basis == "installed" and .skill_listing.source == null and .total_bytes == 7' >/dev/null 2>&1 \
    && ok "no transcript: --json basis is installed, source null, total is the installed sum (7)" \
    || bad "no-transcript json wrong: $jout"

# A transcript whose session never recorded a listing: same fallback, a different reason.
print -r -- '{"type":"user","message":"hi"}' > "$ltdir/old.jsonl"
out=$(lrun --no-delta)
[[ "$out" == *"skill listing"*"no skill_listing"* && "$out" == *"installed descriptions"* ]] \
    && ok "a transcript without the attachment falls back and names the reason" \
    || bad "attachment-less transcript not handled: $out"
jout=$(lrun --json --no-delta)
print -r -- "$jout" | jq -e '.skill_listing.basis == "installed" and .total_bytes == 7' >/dev/null 2>&1 \
    && ok "a transcript without the attachment: --json total is still the installed sum" \
    || bad "attachment-less json wrong: $jout"

# A listing with 3 described and 2 name-only entries; the bytes are those of the content string.
# The newest transcript wins, and a later non-initial listing is not the initial one.
listing=$(print -rn -- '- alpha: does a thing
- ns:beta: another thing: with a colon
- gamma
- anthropic-skills:delta
- epsilon: fifth')
nbytes=$(print -rn -- "$listing" | wc -c | tr -d ' ')
jq -nc '{type:"attachment",attachment:{type:"skill_listing",content:"- other: not initial",skillCount:1,names:["other"],isInitial:false}}' > "$ltdir/new.jsonl"
jq -nc --arg c "$listing" '{type:"attachment",attachment:{type:"skill_listing",content:$c,skillCount:5,names:["alpha","ns:beta","gamma","anthropic-skills:delta","epsilon"],isInitial:true}}' >> "$ltdir/new.jsonl"
touch -t 202001010000 "$ltdir/old.jsonl"
out=$(lrun --no-delta)
tot=$(print -r -- "$out" | awk '$1=="TOTAL"{print $2}')
[[ "$tot" == "$nbytes" ]] && ok "the TOTAL counts the listing bytes ($nbytes) in place of the installed rows" \
    || bad "total should be the listing's $nbytes, got '$tot': $out"
[[ "$out" == *"skill listing"*"5 skills"*"2 name-only"* ]] \
    && ok "the listing row reports the skill count and the name-only count" || bad "listing row wrong: $out"
[[ "$out" == *"2 skill(s)"*"no description"* ]] \
    && ok "a name-only line says those skills carry no description into the session" || bad "no name-only line: $out"
jout=$(lrun --json --no-delta)
print -r -- "$jout" | jq -e --argjson n "$nbytes" '.skill_listing.basis == "listing" and .skill_listing.bytes == $n and .skill_listing.skills == 5 and .skill_listing.name_only == 2 and .skill_listing.name_only_names == ["gamma","anthropic-skills:delta"] and (.skill_listing.source | endswith("/new.jsonl")) and .total_bytes == $n' >/dev/null 2>&1 \
    && ok "--json carries bytes, count, name-only count and names, source and basis" \
    || bad "listing json wrong: $jout"
print -r -- "$jout" | jq -e '([.components[] | select(.counted) | .bytes | select(. >= 0)] | add) == .total_bytes' >/dev/null 2>&1 \
    && ok "--json marks the installed rows uncounted, so the counted components sum to the total" \
    || bad "json counted flags wrong: $jout"
[[ "$out" == *"skill descriptions (installed)"* ]] \
    && ok "the installed sum is labeled as installed" || bad "installed row not relabeled: $out"

(( fail )) && { print "FAILURES"; exit 1 }
print "ALL PASS"
