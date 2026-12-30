#!/bin/sh
# test-claude-dispatch-hook.sh -- contract tests for the Claude Code hook that refuses a subagent
# dispatch which names no model, names Fable without the opt-in, or (with --order) has a prompt that
# lacks the "done when" name the list of work forms gives.
#
# The guard is also run as a DELIBERATELY BROKEN copy (its refusal removed by sed, the sed target
# asserted to exist first), and the broken copy must let the dispatch through. A guard never seen to
# fail is of unknown value; keeping the broken-copy run in the suite means an edit that silently
# weakens the guard fails here.
#
# Run: python3 tests/apply-suites.py run test-claude-dispatch-hook.sh
# run-all: serial (one case bounds the wall clock)
set -u
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
HOOK="$here/../${SOURCE_DIR}private_dot_local/bin/executable_claude-dispatch-hook"
[ -x "$HOOK" ] || { echo "FAIL: $HOOK is missing or not executable"; exit 1; }
command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not present"; exit 0; }

TD=${TMPDIR:-/tmp}; TD=${TD%/}
T=$(mktemp -d "$TD/test-dispatch-hook.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass + 1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail + 1)); }

# agent_payload <subagent_type> <model or "-" for absent> [tool_name] [agent_id] [prompt]
agent_payload() {
  jq -cn --arg t "$1" --arg m "$2" --arg tool "${3:-Agent}" --arg a "${4:-}" --arg p "${5:-p}" '
    {session_id: "s1", hook_event_name: "PreToolUse", tool_name: $tool, cwd: "/x",
     tool_input: ({description: "d", prompt: $p, subagent_type: $t}
                  + (if $m == "-" then {} else {model: $m} end))}
    + (if $a == "" then {} else {agent_id: $a, agent_type: "general-purpose"} end)'
}

decision() { # empty output is how a hook allows
  [ -n "$1" ] || { echo allow; return; }
  printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecision // "allow"' 2>/dev/null || echo allow
}

# run <hook> <payload> [args...]
run() { h=$1; p=$2; shift 2; printf '%s' "$p" | "$h" require-model "$@" 2>"$T/err"; }

expect() { # <label> <expected allow|deny> <output> <exit status>
  [ "$4" -eq 0 ] || { no "$1 (exit $4, want 0)"; return; }
  got=$(decision "$3")
  [ "$got" = "$2" ] && ok "$1" || no "$1 (got $got, want $2)"
}

echo "require-model:"
out=$(run "$HOOK" "$(agent_payload general-purpose -)"); expect "no model is refused" deny "$out" $?
reason=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecisionReason // ""')
for w in haiku sonnet opus fork; do
  case "$reason" in *"$w"*) ok "the refusal names $w" ;; *) no "the refusal names $w" ;; esac
done
out=$(run "$HOOK" "$(agent_payload general-purpose '')"); expect "an empty model is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet)"); expect "a named model passes" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload Explore opus)"); expect "a named model passes for any type" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose - Agent a123)"); expect "a subagent's own dispatch is refused too" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose - Task)"); expect "the older tool name Task is guarded" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload fork -)"); expect "a fork, which always inherits, passes" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide -)"); expect "an unlisted type without a model is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide -)" --exempt claude-code-guide,statusline-setup)
expect "--exempt lets a listed type through" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload statusline-setup -)" --exempt claude-code-guide,statusline-setup)
expect "--exempt takes a comma list" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose -)" --exempt claude-code-guide)
expect "--exempt does not widen to other types" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose - Bash)"); expect "another tool is not acted on" allow "$out" $?

echo "fable:"
unset CLAUDE_FABLE_OPTIN
out=$(run "$HOOK" "$(agent_payload general-purpose fable)"); expect "a dispatch naming fable is refused" deny "$out" $?
reason=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecisionReason // ""')
case "$reason" in *CLAUDE_FABLE_OPTIN=1*) ok "the refusal names the opt-in" ;; *) no "the refusal names the opt-in" ;; esac
out=$(run "$HOOK" "$(agent_payload general-purpose claude-fable-5-2)"); expect "a full fable model id is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose Fable)"); expect "fable in another case is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide fable)" --exempt claude-code-guide)
expect "an exempt type naming fable is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose fable Task)"); expect "fable under the older tool name Task is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload fork fable)"); expect "a fork naming fable passes (it ignores model)" allow "$out" $?
out=$(printf '%s' "$(agent_payload general-purpose fable)" | CLAUDE_FABLE_OPTIN=1 "$HOOK" require-model 2>"$T/err")
expect "with CLAUDE_FABLE_OPTIN=1 fable passes" allow "$out" $?
out=$(printf '%s' "$(agent_payload general-purpose fable)" | CLAUDE_FABLE_OPTIN=yes "$HOOK" require-model 2>"$T/err")
expect "an opt-in other than 1 does not count" deny "$out" $?
out=$(printf '%s' "$(agent_payload general-purpose -)" | CLAUDE_FABLE_OPTIN=1 "$HOOK" require-model 2>"$T/err")
expect "the opt-in does not lift the no-model refusal" deny "$out" $?

# wf_payload <script text> [scriptPath]
wf_payload() {
  jq -cn --arg s "$1" --arg p "${2:-}" '
    {session_id: "s1", hook_event_name: "PreToolUse", tool_name: "Workflow", cwd: "/x",
     tool_input: ((if $s == "" then {} else {script: $s} end)
                  + (if $p == "" then {} else {scriptPath: $p} end))}'
}
echo "workflow:"
out=$(run "$HOOK" "$(wf_payload "await agent('x', {model: 'fable'})")"); expect "a workflow script naming fable is refused" deny "$out" $?
out=$(run "$HOOK" "$(wf_payload "await agent('x', {model: 'sonnet'})")"); expect "a workflow script without fable passes" allow "$out" $?
printf "agent('x', {model: \"claude-fable-5-2\"})\n" > "$T/wf.js"
out=$(run "$HOOK" "$(wf_payload '' "$T/wf.js")"); expect "a scriptPath file naming fable is refused" deny "$out" $?
printf "agent('x', {model: 'haiku'})\n" > "$T/wf-ok.js"
out=$(run "$HOOK" "$(wf_payload '' "$T/wf-ok.js")"); expect "a scriptPath file without fable passes" allow "$out" $?
out=$(run "$HOOK" "$(wf_payload '' "$T/absent.js")"); expect "an unreadable scriptPath passes (fail open)" allow "$out" $?
out=$(printf '%s' "$(wf_payload "agent('x', {model: 'fable'})")" | CLAUDE_FABLE_OPTIN=1 "$HOOK" require-model 2>"$T/err")
expect "with the opt-in a fable workflow passes" allow "$out" $?

# The list of work forms the --order check reads, in the shape of the real one.
cat > "$T/forms.json" <<'EOF2'
{"forms": {"order": {"parts": ["Why", "Done when", "Limits", "Entry"]}}, "required": {"dispatch": "Done when"}}
EOF2
HANDING_OVER_WORK_FORMS="$T/forms.json"; export HANDING_OVER_WORK_FORMS
good="Why. x.
Done when. the thing is true.
Limits. none."
bad="Why. x. Limits. none. Entry. none."

echo "order:"
reason_of() { printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecisionReason // ""'; }
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "a prompt with no done-when is refused" deny "$out" $?
reason=$(reason_of "$out")
for w in "Done when" "Why, Done when, Limits, Entry" "handing-over-work" "4 parts"; do
  case "$reason" in *"$w"*) ok "the refusal says: $w" ;; *) no "the refusal says: $w" ;; esac
done
case "$reason" in *haiku*) no "the order-only refusal leaves out the model text" ;; *) ok "the order-only refusal leaves out the model text" ;; esac
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "$good")" --order); expect "a prompt with done-when passes" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "DONE WHEN the build is green")" --order); expect "upper case counts" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "x then dOnE wHeN y")" --order); expect "mixed case, mid-line, counts" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "")" --order); expect "an empty prompt is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "the work is done, when it is")" --order); expect "the words apart do not count" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Task '' "$bad")" --order); expect "the older tool name Task is checked too" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent a123 "$bad")" --order); expect "a subagent's own dispatch is checked too" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose - Agent '' "$bad")" --order); expect "both faults are refused" deny "$out" $?
reason=$(reason_of "$out")
for w in haiku sonnet opus "Done when" "handing-over-work"; do
  case "$reason" in *"$w"*) ok "the one refusal for both faults names $w" ;; *) no "the one refusal for both faults names $w" ;; esac
done
out=$(run "$HOOK" "$(agent_payload general-purpose - Agent '' "$good")" --order); expect "no model with done-when is refused for the model" deny "$out" $?
case "$(reason_of "$out")" in *"Done when"*) no "a prompt with done-when is not told it lacks it" ;; *) ok "a prompt with done-when is not told it lacks it" ;; esac
out=$(run "$HOOK" "$(agent_payload fork - Agent '' "$bad")" --order); expect "a fork passes without done-when" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide - Agent '' "$good")" --order --exempt claude-code-guide); expect "an exempt type with done-when and no model passes" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide - Agent '' "$bad")" --order --exempt claude-code-guide); expect "an exempt type with no model and no done-when is refused" deny "$out" $?
reason=$(reason_of "$out")
case "$reason" in *"Done when"*) ok "the exempt type is told what it lacks" ;; *) no "the exempt type is told what it lacks" ;; esac
case "$reason" in *haiku*) no "the exempt type is not told to name a model" ;; *) ok "the exempt type is not told to name a model" ;; esac
out=$(run "$HOOK" "$(agent_payload claude-code-guide sonnet Agent '' "$bad")" --order --exempt claude-code-guide); expect "an exempt type with a model and no done-when is refused" deny "$out" $?
out=$(run "$HOOK" "$(agent_payload claude-code-guide - Agent '' "$bad")" --exempt claude-code-guide); expect "without --order an exempt type passes as before" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose fable Agent '' "$bad")" --order); expect "fable with no done-when is refused" deny "$out" $?
reason=$(reason_of "$out")
for w in CLAUDE_FABLE_OPTIN=1 '"Done when"' handing-over-work; do
  case "$reason" in *"$w"*) ok "the one refusal for fable and no done-when names $w" ;; *) no "the one refusal for fable and no done-when names $w" ;; esac
done
case "$reason" in *"names no model"*) no "a fable dispatch is not told that it names no model" ;; *) ok "a fable dispatch is not told that it names no model" ;; esac
out=$(run "$HOOK" "$(agent_payload claude-code-guide fable Agent '' "$bad")" --order --exempt claude-code-guide); expect "an exempt type naming fable with no done-when is refused" deny "$out" $?
case "$(reason_of "$out")" in *CLAUDE_FABLE_OPTIN=1*'"Done when"'*) ok "and told both" ;; *) no "and told both" ;; esac
out=$(printf '%s' "$(agent_payload general-purpose fable Agent '' "$bad")" | CLAUDE_FABLE_OPTIN=1 "$HOOK" require-model --order 2>"$T/err")
expect "the opt-in lifts fable, not the order check" deny "$out" $?
case "$(reason_of "$out")" in *"Done when"*) ok "the opt-in refusal is the order one" ;; *) no "the opt-in refusal is the order one" ;; esac
out=$(printf '%s' "$(agent_payload general-purpose fable Agent '' "$good")" | CLAUDE_FABLE_OPTIN=1 "$HOOK" require-model --order 2>"$T/err")
expect "the opt-in with done-when passes" allow "$out" $?
out=$(run "$HOOK" "$(wf_payload "await agent('x', {model: 'sonnet'})")" --order); expect "a workflow script's own prompts are not checked" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Bash '' "$bad")" --order); expect "another tool is not acted on" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "$bad")"); expect "without --order a prompt with no done-when passes" allow "$out" $?
out=$(run "$HOOK" "$(agent_payload general-purpose - Agent '' "$bad")"); expect "without --order the model refusal is unchanged" deny "$out" $?
case "$(reason_of "$out")" in *"Done when"*) no "without --order the refusal does not mention done-when" ;; *) ok "without --order the refusal does not mention done-when" ;; esac

echo "order, whole words:"
# runl <list file> <payload> [args...]: the hook with another list of work forms.
runl() { l=$1; p=$2; shift 2; printf '%s' "$p" | HANDING_OVER_WORK_FORMS="$l" "$HOOK" require-model "$@" 2>"$T/err"; }
# The name counts as whole words with any run of white space between them; a substring does not.
# A prompt that contains a newline is built with printf, since agent_payload takes it as one argument.
nl='
'
for p in "Done${nl}when it is true" "done $nl  when it is true" "Done	when it is true" "done   when" "**Done when**: x" "_Done when_: x" "__Done when__: x" "Done when." "(done when)" \
         "not yet done whenever; Done when the suite is green" "done$(printf '\302\240')when" "x${nl}${nl}DONE${nl}WHEN"; do
  out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "$p")" --order); expect "whole words pass: $(printf '%s' "$p" | tr '\n\t' '~T')" allow "$out" $?
done
for p in "when you are done whenever" "the work is undone when it breaks" "Done-when" "done_when" "done when_x" "x_done when" "done${nl}whenever" "Done wherever" "done, when" "xdone when" "done when2"; do
  out=$(run "$HOOK" "$(agent_payload general-purpose sonnet Agent '' "$p")" --order); expect "not whole words, refused: $(printf '%s' "$p" | tr '\n\t' '~T')" deny "$out" $?
done
# A name with characters a pattern treats as special is matched as written.
cat > "$T/meta.json" <<'EOF2'
{"forms": {"order": {"parts": ["Aim", "Is it done?"]}}, "required": {"dispatch": "Is it done? (yes)"}}
EOF2
out=$(runl "$T/meta.json" "$(agent_payload general-purpose sonnet Agent '' "Is it   done? (YES) then")" --order); expect "a name with ? and parentheses is matched as written" allow "$out" $?
out=$(runl "$T/meta.json" "$(agent_payload general-purpose sonnet Agent '' "Is it done yes")" --order); expect "and not as a pattern" deny "$out" $?
# One jq process for the check, as before: the whole-word match is built inside the one that reads the prompt.
mkdir -p "$T/shim"; realjq=$(command -v jq)
printf '#!/bin/sh\necho x >> "%s/jqcalls"\nexec "%s" "$@"\n' "$T" "$realjq" > "$T/shim/jq"; chmod +x "$T/shim/jq"
: > "$T/jqcalls"
out=$(printf '%s' "$(agent_payload general-purpose sonnet Agent '' "Done${nl}when it is true")" | PATH="$T/shim:$PATH" "$HOOK" require-model --order 2>"$T/err")
n=$(wc -l < "$T/jqcalls" | tr -d ' ')
[ "$n" -le 3 ] && ok "a passing order dispatch starts at most 3 jq processes (it started $n)" || no "a passing order dispatch started $n jq processes"

echo "order list:"
cat > "$T/other.json" <<'EOF2'
{"forms": {"order": {"parts": ["Aim", "Acceptance"]}}, "required": {"dispatch": "Acceptance"}}
EOF2
out=$(runl "$T/other.json" "$(agent_payload general-purpose sonnet Agent '' "Done when it works")" --order); expect "the name comes from the list: the old name no longer counts" deny "$out" $?
case "$(reason_of "$out")" in *'"Acceptance"'*"Aim, Acceptance"*) ok "the refusal takes name and parts from the list" ;; *) no "the refusal takes name and parts from the list" ;; esac
out=$(runl "$T/other.json" "$(agent_payload general-purpose sonnet Agent '' "the ACCEPTANCE test is x")" --order); expect "the name from the list passes in any case" allow "$out" $?
out=$(runl "$T/absent.json" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "a missing list skips the order check" allow "$out" $?
out=$(runl "$T/absent.json" "$(agent_payload general-purpose - Agent '' "$bad")" --order); expect "a missing list leaves the model check" deny "$out" $?
case "$(reason_of "$out")" in *"Done when"*) no "a missing list leaves out the order text" ;; *) ok "a missing list leaves out the order text" ;; esac
printf 'not json' > "$T/bad.json"
out=$(runl "$T/bad.json" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "an unreadable list skips the order check" allow "$out" $?
out=$(runl "$T/bad.json" "$(agent_payload general-purpose - Agent '' "$bad")" --order); expect "an unreadable list leaves the model check" deny "$out" $?
printf '{"forms": {"order": {"parts": ["Why"]}}}' > "$T/noreq.json"
out=$(runl "$T/noreq.json" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "a list with no required.dispatch skips the order check" allow "$out" $?
printf '{"required": {"dispatch": "Done when"}}' > "$T/noparts.json"
out=$(runl "$T/noparts.json" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "a list with no order parts skips the order check" allow "$out" $?
: > "$T/empty.json"
out=$(runl "$T/empty.json" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "an empty list skips the order check" allow "$out" $?

echo "order to a critic:"
# The names of the critic's lines, in the shape of the real list.
cat > "$T/critic.json" <<'EOF2'
{"forms": {"order": {"parts": ["Why", "Done when", "Limits", "Entry"]}}, "required": {"dispatch": "Done when"},
 "critic_order": {"line": "Options", "open": "open", "settled": "settled by", "lists": ["Read first", "Then open"], "reach": "Reaches"}}
EOF2
# critic_run <prompt> [type] [list]: an order with a "Done when", then the lines under test.
critic_run() {
  runl "${3:-$T/critic.json}" "$(agent_payload "${2:-critic}" opus Agent '' "Done when. read.
Reaches: the one project.
$1")" --order
}
lists="Read first: the goal and the code.
Then open: the proposal."
while IFS='|' read -r label want line; do
  out=$(critic_run "$(printf '%b' "$line")"); expect "critic: $label" "$want" "$out" $?
done <<'EOF2'
no Options line|deny|Read first: a.\nThen open: b.
Options inside a line does not count|deny|The Options: settled by ADR-0007.
open, without either list|deny|Options: open
open, without "Then open"|deny|Options: open\nRead first: the code.
open, without "Read first"|deny|Options: open\nThen open: the proposal.
open, the list names inside a sentence|deny|Options: open\nI read first, and then open it.
settled by nothing|deny|Options: settled by
settled by words alone|deny|Options: settled by the team, last week.
settled by a placeholder|deny|Options: settled by <record>
settled by, the record on the next line|deny|Options: settled by\nADR-0007
another value|deny|Options: two of them
an empty value|deny|Options:\nRead first: a.\nThen open: b.
a value that only begins with open|deny|Options: opened\nRead first: a.\nThen open: b.
open with more words|allow|Options: open to a second look\nRead first: a.\nThen open: b.
open with more words, no lists|deny|Options: open to a second look
open with a clause, and both lists|allow|Options: open (the host too), see below\nRead first: a.\nThen open: b.
a word that only starts with open|deny|Options: opening it later\nRead first: a.\nThen open: b.
open and both lists|allow|Options: open\nRead first: the goal.\nThen open: the proposal.
bold marks, list marks and any case|allow|- **options:** OPEN.\n- **READ FIRST**\n  - the code\n2. __Then open__ (last):\n  - the proposal
bold around the name only|allow|**Options**: open\n## Read first\n- a\n## Then open\n- b
open in quotes|allow|* Options: "open"\nRead first: a.\nThen open: b.
a carriage return ends a line|allow|Options: open\r\nRead first: a.\r\nThen open: b.\r
settled by a record id|allow|Options: settled by ADR-0007, point 5.
settled by an id with a prefix|allow|**Options:** settled by ABC-ADR-0008.
settled by a numbered record|allow|Options: Settled by record 12.
settled by a path|allow|Options: settled by docs/adr/storage.md
settled by a path from home|allow|1. Options: settled by `~/notes/storage.md`, point 2.
settled by n/a|deny|Options: settled by n/a
settled by and/or|deny|Options: settled by the owner and/or the team
settled by an encoding name|deny|Options: settled by UTF-8
settled by a path placeholder|deny|Options: settled by <record/path>
settled by a folder, no file|deny|Options: settled by docs/adr/
settled by an abbreviation|deny|Options: settled by habit, e.g. ours
settled by a version number|deny|Options: settled by release/1.2
settled by an id in lower case|allow|Options: settled by abc-0042
settled by an id of another prefix|allow|Options: settled by ABC-0042, point 2.
settled by a file of any extension|allow|Options: settled by notes.html.
settled by a file with a line number|allow|Options: settled by (docs/storage.md:14)
settled by a markdown link|allow|Options: settled by [the record](docs/storage.md#why)
settled by a record word and a number|allow|Options: settled by ADR 7
settled by an unpadded record id|allow|Options: settled by adr-7
a sentence that holds the words later|deny|Options: not settled by ADR-0007
the words run on|deny|Options: settled byADR-0007
a comma after open|allow|Options: open,\nRead first: a.\nThen open: b.
a semicolon after open|allow|Options: open;\nRead first: a.\nThen open: b.
the line as a heading|allow|## Options: open\nRead first: a.\nThen open: b.
the line in backticks|allow|`Options: open`\nRead first: a.\nThen open: b.
a space before the colon|allow|Options : open\nRead first: a.\nThen open: b.
the lists under numbered headings|allow|Options: open\n### 1. Read first\n- a\n### 2) Then open\n- b
a list name that only begins the word|deny|Options: open\nRead firstly the code.\nThen open: b.
a fence line itself is not read|deny|```Options: settled by ADR-0007\n```
only a code block holds the line|deny|```\nOptions: settled by ADR-0007\n```
only a tilde block holds the line|deny|~~~text\nOptions: settled by ADR-0007\n~~~
a block that a shorter fence does not close|deny|````\n```\nOptions: settled by ADR-0007\n````
a block that the other fence does not close|deny|```\n~~~\nOptions: settled by ADR-0007\n```
a block that is never closed|deny|```\nOptions: settled by ADR-0007
only an indented block holds the line|deny|text\n\n    Options: settled by ADR-0007
a code block before the line does not count|allow|```\nOptions: two of them\n```\nOptions: settled by ADR-0007
backticks on one line open no block|allow|```x```\nOptions: settled by ADR-0007
the lists only in a code block|deny|Options: open\n```\nRead first: a.\nThen open: b.\n```
the first of two lines counts|deny|Options: two of them\nOptions: settled by ADR-0007
a fence with words after it closes nothing|deny|```\n``` text\nOptions: settled by ADR-0007\n```
an indented line with no blank line above|allow|text\n    Options: settled by ADR-0007
the second line of an indented block|deny|text\n\n    code\n    Options: settled by ADR-0007
an indented list item is no code|allow|text\n\n    - Options: settled by ADR-0007
an indented block between carriage returns|deny|text\r\n\r\n    Options: settled by ADR-0007\r
settled by a source file under a folder|allow|Options: settled by src/store.c
settled by a file name|allow|Options: settled by 0007-storage.md
settled by a web address of a file|allow|Options: settled by https://example.org/notes/0007.md
settled by a web address with a port|allow|Options: settled by <https://example.org:8443/adr/0007.md#why>
settled by a record folder and a number|allow|Options: settled by docs/adr/0007
settled by a decisions folder and a number|allow|Options: settled by notes/decisions/0007, point 2.
settled by an id of three digits|allow|Options: settled by ABC-123
settled by an id of two digits|deny|Options: settled by ABC-12
settled, with a comma|allow|Options: settled, by docs/storage.md
settled, with a comma and nothing named|deny|Options: settled, by the team
the line in a quote block|allow|> Options: settled by ADR-0007
the line in a nested quote block|allow|> > - **Options:** settled by ADR-0007
open and both lists, all quoted|allow|> Options: open\n> Read first: a.\n> ## Then open\n> - b
the line after a bullet sign|allow|\0342\0200\0242 Options: settled by ADR-0007
open and both lists after bullet signs|allow|\0342\0200\0242 Options: open\n\0342\0200\0242 Read first: a.\n\0342\0200\0242 Then open: b.
a fenced block in a quote block|deny|> ```\n> Options: settled by ADR-0007\n> ```
an indented block in a quote block|deny|> text\n>\n>     Options: settled by ADR-0007
a quoted fence ends with its quote|allow|> ```\n> code\nOptions: settled by ADR-0007
a quote mark inside a block closes nothing|deny|```\n> ```\nOptions: settled by ADR-0007\n```
EOF2
out=$(critic_run "x"); reason=$(reason_of "$out")
for w in "Options: open" "Options: settled by" "Read first" "Then open" handing-over-work; do
  case "$reason" in *"$w"*) ok "the critic refusal says: $w" ;; *) no "the critic refusal says: $w" ;; esac
done
for p in "Options: open" "Options: settled by someone" "Options: maybe"; do
  reason=$(reason_of "$(critic_run "$p")")
  case "$reason" in *"Write"*) [ "${#reason}" -le 600 ] && ok "the refusal for '$p' says what to write (${#reason} characters)" || no "the refusal for '$p' is ${#reason} characters" ;; *) no "the refusal for '$p' says what to write: $reason" ;; esac
done
reason=$(reason_of "$(critic_run "x
  Options: two of them")")
case "$reason" in *'reads "Options: two of them"'*) ok "the refusal quotes the line it read" ;; *) no "the refusal quotes the line it read: $reason" ;; esac
reason=$(reason_of "$(critic_run "Options: settled by C:\\x	y")")
case "$reason" in *'settled by C: x y'*) ok "the quoted line holds no tab or backslash escape" ;; *) no "the quoted line holds no tab or backslash escape: $reason" ;; esac
long=$(printf 'Options: maybe %0500d' 0); reason=$(reason_of "$(critic_run "$long")")
[ "${#reason}" -le 600 ] && ok "a long line is quoted short (${#reason} characters)" || no "a long line makes a refusal of ${#reason} characters"
reason=$(reason_of "$(critic_run "x")")
case "$reason" in *'has no line that starts "Options:"'*) ok "the refusal says that there is no line" ;; *) no "the refusal says that there is no line: $reason" ;; esac
out=$(runl "$T/critic.json" "$(agent_payload critic - Agent '' "nothing")" --order); expect "critic: every fault is one refusal" deny "$out" $?
reason=$(reason_of "$out")
for w in haiku "Done when" "Options: open" "Reaches: <"; do
  case "$reason" in *"$w"*) ok "the one refusal names $w" ;; *) no "the one refusal names $w" ;; esac
done
out=$(runl "$T/critic.json" "$(agent_payload critic opus Task '' "Done when. read.")" --order); expect "critic: the older tool name Task is checked" deny "$out" $?
out=$(runl "$T/critic.json" "$(agent_payload critic - Agent '' "Done when. read.")" --order --exempt critic); expect "critic: --exempt does not lift it" deny "$out" $?
out=$(runl "$T/critic.json" "$(agent_payload critic opus Agent '' "Done when. read.")"); expect "critic: without --order it passes as before" allow "$out" $?
out=$(critic_run "x" checker); expect "another agent type needs no Options line" allow "$out" $?
out=$(critic_run "x" general-purpose); expect "a general agent needs no Options line" allow "$out" $?
out=$(critic_run "x" fork); expect "a fork needs no Options line" allow "$out" $?
out=$(critic_run "x" critic "$T/forms.json"); expect "an older list without the names skips the check" allow "$out" $?
for bad_names in '{"line": "Options"}' '{"line": 1, "open": "open", "settled": "settled by", "lists": ["a", "b"]}' '{"line": "Options", "open": "open", "settled": "settled by", "lists": "a"}' '{"line": "Options", "open": "open", "settled": "settled by", "lists": []}' '"text"' '{"line": " ", "open": "open", "settled": "settled by", "lists": ["a", "b"]}'; do
  jq -c --argjson c "$bad_names" '.critic_order = $c' "$T/critic.json" > "$T/half.json"
  out=$(critic_run "x" critic "$T/half.json"); expect "unusable names skip the check: $bad_names" allow "$out" $?
  out=$(runl "$T/half.json" "$(agent_payload critic opus Agent '' "$bad")" --order); expect "and leave the done-when check: $bad_names" deny "$out" $?
done
real="$here/../${SOURCE_DIR}dot_config/handing-over-work/forms.json"
out=$(critic_run "x" critic "$real"); expect "the repository's own list refuses an order with no Options line" deny "$out" $?
out=$(critic_run "Options: open
$lists" critic "$real"); expect "the repository's own list passes a right order" allow "$out" $?
# The same processes for every type: the list's jq and the input's.
for t in general-purpose critic; do
  : > "$T/jqcalls"
  out=$(printf '%s' "$(agent_payload "$t" opus Agent '' "Done when
Options: settled by ADR-1
Reaches: the one project.")" | HANDING_OVER_WORK_FORMS="$T/critic.json" PATH="$T/shim:$PATH" "$HOOK" require-model --order 2>"$T/err")
  n=$(wc -l < "$T/jqcalls" | tr -d ' ')
  [ "$n" -eq 3 ] && ok "a passing $t order starts 3 jq processes" || no "a passing $t order started $n jq processes"
done

echo "order to a critic, the line Reaches:"
# reach_run <lines> [type] [list]: an order whose "Options:" line is right, then the lines under test.
reach_run() {
  runl "${3:-$T/critic.json}" "$(agent_payload "${2:-critic}" opus Agent '' "Done when. read.
Options: settled by ADR-0007
$1")" --order
}
while IFS='|' read -r label want line; do
  out=$(reach_run "$(printf '%b' "$line")"); expect "critic: $label" "$want" "$out" $?
done <<'EOF2'
no Reaches line|deny|x
Reaches inside a line does not count|deny|It Reaches: all of them.
an empty Reaches value|deny|Reaches:
a Reaches value of marks alone|deny|**Reaches:**  ` `
a Reaches value of punctuation alone|deny|Reaches: ...
a Reaches value on the next line|deny|Reaches:\n- the one project
an empty value between carriage returns|deny|Reaches: \r
Reaches only in a code block|deny|```\nReaches: the one project\n```
Reaches only in an indented block|deny|text\n\n    Reaches: the one project
the first Reaches line counts|deny|Reaches:\nReaches: the one project
a Reaches line|allow|Reaches: the one project
the head of a page as it stands|allow|- **Reaches:** the one project; left out: none
Reaches in any case, as a heading|allow|## REACHES : the one project
Reaches in backticks|allow|`Reaches: the one project`
a code block before Reaches does not count|allow|```\nReaches:\n```\nReaches: the one project
Reaches in a quote block|allow|> Reaches: the one project
Reaches after a bullet sign|allow|\0342\0200\0242 Reaches: the one project
Reaches as TBD|deny|Reaches: TBD
Reaches as TODO, with a stop|deny|Reaches: todo.
Reaches as n/a|deny|Reaches: N/A
Reaches as none, in bold|deny|**Reaches:** **none**.
Reaches as unknown|deny|Reaches: Unknown
Reaches as see below|deny|Reaches: See below.
Reaches as the template unchanged|deny|Reaches: <each project, machine and service that the choice reaches, and each one left out with the reason>
Reaches as the template in backticks|deny|`Reaches: <Each project, machine and service that the choice reaches, and each one left out with the reason>.`
a value that only begins with none|allow|Reaches: none of the other projects; dotfiles only
a name that holds a placeholder|allow|Reaches: the todo service
EOF2
for p in "Reaches:" "Reaches: TBD"; do
  reason=$(reason_of "$(reach_run "$p")")
  case "$reason" in *'names nothing after the colon'*'on that same line'*) ok "the refusal for '$p' says where the names go" ;; *) no "the refusal for '$p' says where the names go: $reason" ;; esac
done
addline='Reaches: <each project, machine and service that the choice reaches, and each one left out with the reason>'
for p in "x" "Reaches:"; do
  reason=$(reason_of "$(reach_run "$p")")
  case "$reason" in *"\"$addline\""*) ok "the refusal for '$p' gives the line to add" ;; *) no "the refusal for '$p' gives the line to add: $reason" ;; esac
  case "$reason" in *'Options'*) no "the refusal for '$p' leaves Options out: $reason" ;; *) ok "the refusal for '$p' leaves Options out" ;; esac
  [ "${#reason}" -le 600 ] && ok "and is ${#reason} characters" || no "and is ${#reason} characters"
done
reason=$(reason_of "$(reach_run "**Reaches:**")")
case "$reason" in *'reads "**Reaches:**", which names nothing'*) ok "an empty value is quoted" ;; *) no "an empty value is quoted: $reason" ;; esac
reason=$(reason_of "$(runl "$T/critic.json" "$(agent_payload critic opus Agent '' "Done when. read.")" --order)")
case "$reason" in *'no line that starts "Options:"'*'no line that starts "Reaches:"'*"\"$addline\""*) ok "one refusal names both lines" ;; *) no "one refusal names both lines: $reason" ;; esac
[ "$(printf '%s' "$reason" | grep -o 'This order to a critic' | wc -l)" -eq 1 ] && ok "in one text" || no "in one text: $reason"
out=$(runl "$T/critic.json" "$(agent_payload checker opus Agent '' "Done when. read.")" --order); expect "another agent type needs no Reaches line" allow "$out" $?
for bad_reach in 'del(.critic_order.reach)' '.critic_order.reach = 1' '.critic_order.reach = " "'; do
  jq -c "$bad_reach" "$T/critic.json" > "$T/noreach.json"
  out=$(reach_run "x" critic "$T/noreach.json"); expect "no usable name skips the Reaches check: $bad_reach" allow "$out" $?
  out=$(runl "$T/noreach.json" "$(agent_payload critic opus Agent '' "Done when. read.")" --order); expect "and leaves the Options check: $bad_reach" deny "$out" $?
done
out=$(reach_run "x" critic "$real"); expect "the repository's own list refuses an order with no Reaches line" deny "$out" $?

echo "a large order:"
# 1 MB of short lines. A count that grows by the square of the lines takes over 40 s here.
{ printf 'Done when. x.\n'; awk 'BEGIN { for (i = 0; i < 28000; i++) print "a line of ordinary text in an order" }'; printf 'Options: maybe\n'; } > "$T/big.txt"
jq -cn --rawfile p "$T/big.txt" '{tool_name: "Agent", tool_input: {subagent_type: "critic", model: "opus", prompt: $p}}' > "$T/big.json"
start=$(date +%s)
out=$(HANDING_OVER_WORK_FORMS="$T/critic.json" "$HOOK" require-model --order < "$T/big.json" 2>"$T/err"); status=$?
took=$(($(date +%s) - start))
expect "a 1 MB order is judged" deny "$out" $status
[ "$took" -le 15 ] && ok "a 1 MB order takes ${took} s" || no "a 1 MB order took ${took} s, want 15 or less"

echo "large lines:"
# big_run <label> <allow|deny> <awk program that prints the lines under the "Done when">
big_run() {
  { printf 'Done when. x.\n'; awk "BEGIN { $3 }"; } > "$T/big.txt"
  jq -cn --rawfile p "$T/big.txt" '{tool_name: "Agent", tool_input: {subagent_type: "critic", model: "opus", prompt: $p}}' > "$T/big.json"
  start=$(date +%s)
  out=$(HANDING_OVER_WORK_FORMS="$T/critic.json" "$HOOK" require-model --order < "$T/big.json" 2>"$T/err"); status=$?
  took=$(($(date +%s) - start))
  expect "$1 is judged" "$2" "$out" $status
  [ "$took" -le 15 ] && ok "$1 takes ${took} s" || no "$1 took ${took} s, want 15 or less"
}
big_run 'a 200 KB "settled by" line' allow 'printf "Reaches: x\nOptions: settled by ADR-0007 "; for (i = 0; i < 40000; i++) printf "a.b. "; print ""'
big_run 'a record far down a long line, which is cut off,' deny 'printf "Reaches: x\nOptions: settled by "; for (i = 0; i < 40000; i++) printf "word "; print "ADR-0007"'
big_run 'a long line with its record near the end' allow 'printf "Reaches: x\nOptions: settled by "; for (i = 0; i < 1500; i++) printf "word "; print "ADR-0007"'
big_run 'a 200 KB line of tabs' deny 'print ""; for (i = 0; i < 200000; i++) printf "\t"; printf "\nOptions: maybe"; for (i = 0; i < 200000; i++) printf "\t"; print "x"'
big_run '7 MB of lines of 100 characters' deny 'for (i = 0; i < 70000; i++) printf "%099d\n", i; print "Options: maybe"'
big_run '1 MB of lines with colons before "Options:"' deny 'for (i = 0; i < 37000; i++) print "a line: of text in an order"; print "Options: maybe"'

echo "trouble in the list file never skips the model check:"
: > "$T/l-empty.json"
printf '%s\n%s\n' "$(cat "$T/critic.json")" "$(cat "$T/critic.json")" > "$T/l-two.json"
jq -c '.critic_order.line = ("x" * 200000)' "$T/critic.json" > "$T/l-huge.json"
printf '[1]' > "$T/l-array.json"
for l in l-empty l-two l-huge l-array; do
  out=$(runl "$T/$l.json" "$(agent_payload critic - Agent '' "nothing")" --order); expect "$l: no model is still refused" deny "$out" $?
  case "$(reason_of "$out")" in *haiku*) ok "$l: the refusal is the model one" ;; *) no "$l: the refusal is the model one" ;; esac
  out=$(runl "$T/$l.json" "$(agent_payload critic fable Agent '' "nothing")" --order); expect "$l: fable is still refused" deny "$out" $?
done

echo "long names and long input:"
# Linux takes at most 128 KB as one argument. The sizes under that reach the slow paths there too.
# payload <file> <jq filter over {type, model, prompt}>: an order to a critic with no model.
payload() {
  jq -cn '{type: "critic", model: null, prompt: "nothing"} | '"$2"' | {tool_name: "Agent",
    tool_input: ({subagent_type: .type, prompt: .prompt} + (if .model == null then {} else {model: .model} end))}' > "$1"
}
# timed <label> <allow|deny> <list> <payload file>: judged, within 5 s, and any refusal stays short.
timed() {
  start=$(date +%s)
  out=$(HANDING_OVER_WORK_FORMS="$3" "$HOOK" require-model --order < "$4" 2>"$T/err"); status=$?
  took=$(($(date +%s) - start))
  expect "$1" "$2" "$out" $status
  [ "$took" -le 5 ] && ok "$1: takes ${took} s" || no "$1: took ${took} s, want 5 or less"
  reason=$(reason_of "$out")
  [ "${#reason}" -le 2000 ] && ok "$1: ${#reason} characters" || no "$1: a refusal of ${#reason} characters"
}
says() { case "$reason" in *"$2"*) ok "$1: says $2" ;; *) no "$1: does not say $2" ;; esac; }
silent() { case "$reason" in *"$2"*) no "$1: says $2" ;; *) ok "$1: does not say $2" ;; esac; }
payload "$T/p-none.json" '.'
payload "$T/p-fable.json" '.model = "fable"'
for n in 100 5000 30000 100000 200000; do
  jq -c --argjson n "$n" '.critic_order.line = ("x" * $n)' "$T/critic.json" > "$T/l-name.json"
  timed "a line name of $n, no model" deny "$T/l-name.json" "$T/p-none.json"; says "a line name of $n, no model" haiku
  timed "a line name of $n, fable" deny "$T/l-name.json" "$T/p-fable.json"; says "a line name of $n, fable" CLAUDE_FABLE_OPTIN=1
done
# A name over the limit skips the checks that use it, and no other.
for f in '.required.dispatch' '.critic_order.line' '.critic_order.open' '.critic_order.settled' '.critic_order.lists[0]' '.critic_order.reach' '.forms.order.parts[0]'; do
  jq -c "$f"' = ("x" * 100000)' "$T/critic.json" > "$T/l-name.json"
  timed "a long $f, no model" deny "$T/l-name.json" "$T/p-none.json"
  says "a long $f, no model" haiku
  case "$f" in
    .required*) silent "a long $f" "Done when"; says "a long $f" 'no line that starts "Options:"' ;;
    .critic_order.reach) says "a long $f" 'no line that starts "Options:"'; says "a long $f" 'Done when'; silent "a long $f" 'Reaches' ;;
    .critic_order*) says "a long $f" 'Done when'; silent "a long $f" 'This order to a critic' ;;
    .forms*) says "a long $f" 'it has no "Done when"'; says "a long $f" 'no line that starts "Options:"' ;;
  esac
done
# 100 characters is the longest name that is used.
jq -c '.required.dispatch = ("x" * 100)' "$T/critic.json" > "$T/l-name.json"
timed "a name of 100" deny "$T/l-name.json" "$T/p-none.json"; says "a name of 100" 'it has no "xxxx'
jq -c '.required.dispatch = ("x" * 101)' "$T/critic.json" > "$T/l-name.json"
timed "a name of 101" deny "$T/l-name.json" "$T/p-none.json"; silent "a name of 101" 'it has no "xxxx'
jq -c '.forms.order.parts = [range(30000) | "p"]' "$T/critic.json" > "$T/l-name.json"
timed "30000 parts" deny "$T/l-name.json" "$T/p-none.json"; says "30000 parts" '30000 parts'
for n in 100000 200000; do
  payload "$T/p.json" ".type = (\"x\" * $n)"
  timed "a type of $n, no model" deny "$T/critic.json" "$T/p.json"; says "a type of $n, no model" haiku
  payload "$T/p.json" ".type = (\"x\" * $n) | .model = \"fable\""
  timed "a type of $n, fable" deny "$T/critic.json" "$T/p.json"; says "a type of $n, fable" CLAUDE_FABLE_OPTIN=1
  payload "$T/p.json" ".type = \"general-purpose\" | .model = (\"x\" * $n + \"FaBlE\")"
  timed "a model of $n that ends in fable" deny "$T/critic.json" "$T/p.json"; says "a model of $n that ends in fable" CLAUDE_FABLE_OPTIN=1
  payload "$T/p.json" ".type = \"general-purpose\" | .model = (\"x\" * $n) | .prompt = \"Done when. x.\""
  timed "a model of $n without fable" allow "$T/critic.json" "$T/p.json"
done

# Every refusal above is short, so deny is also run alone, with a text that no argument could hold.
# printf, not echo: sh on macOS expands a backslash in echo's text.
{ sed -n '/^deny() {$/,/^}$/p' "$HOOK"; printf '%s\n' 'deny "$(head -c 200000 /dev/zero | tr "\0" x)"'; } > "$T/deny.sh"
out=$(bash "$T/deny.sh" 2>"$T/err"); expect "deny refuses with a text of 200000 characters" deny "$out" $?
n=$(printf '%s' "$out" | jq '.hookSpecificOutput.permissionDecisionReason | length')
[ "$n" = 200000 ] && ok "and gives the whole text" || no "and gives ${n:-none} characters of it"

echo "trouble inside the critic's check:"
# A copy whose check raises an error: the critic's lines go unjudged, and every other check still runs.
boom="$T/boom"; sed 's/def fault($prompt):/def fault($prompt): error("boom") |/' "$HOOK" > "$boom"; chmod +x "$boom"
cmp -s "$HOOK" "$boom" && no "the copy with an error is identical to the hook (sed matched nothing)"
out=$(HANDING_OVER_WORK_FORMS="$T/critic.json" run "$boom" "$(agent_payload critic opus Agent '' "Done when. read.")" --order); expect "it lets the critic's lines through" allow "$out" $?
out=$(HANDING_OVER_WORK_FORMS="$T/critic.json" run "$boom" "$(agent_payload critic opus Agent '' "$bad")" --order); expect "and still refuses an order with no done-when" deny "$out" $?

echo "jq of any version:"
# An older jq refuses a keyword as the name of a variable, and then every check here lapses.
kw='and|as|break|catch|def|elif|else|end|foreach|if|import|include|label|module|or|reduce|then|try|__loc__'
found=$(grep -v '^[[:space:]]*#' "$HOOK" | grep -nE '\$('"$kw"')([^A-Za-z0-9_]|$)')
[ -z "$found" ] && ok "no jq variable is named by a keyword" || no "a variable is named by a keyword: $found"

echo "the texts: read back whole, within 600 characters:"
text_is() { # <label> <want> <got>
  if [ "$2" = "$3" ] && [ "${#3}" -le 600 ]; then ok "$1 (${#3} characters)"; else no "$1: $3"; fi
}
unset CLAUDE_FABLE_OPTIN
text_is "no model" 'Refused: this subagent names no model, so it would inherit yours. Start it again with model set to the cheapest tier that does the task well:
  - haiku: mechanical sweeps, rote edits, listing and format changes.
  - sonnet: standard search, build or code work with a clear spec.
  - opus: design that needs judgment, adversarial checks, or debugging with an unclear cause.

To use opus, name it. A fork (subagent_type "fork") inherits your model and needs no model.' "$(reason_of "$(run "$HOOK" "$(agent_payload general-purpose -)")")"
text_is "a dispatch naming fable" 'Refused: this dispatch names the model "fable-x". The Fable model is not used for delegation here unless the person who started this session set CLAUDE_FABLE_OPTIN=1. It is not set.

Start the task again on the cheapest of haiku, sonnet or opus that does it well. If you want Fable, ask the person at the keyboard. Only they can set the opt-in, when they start the session.' "$(reason_of "$(run "$HOOK" "$(agent_payload general-purpose fable-x)")")"
text_is "a workflow naming fable" "Refused: this workflow's script mentions the Fable model. Fable is not used for delegation here unless the person who started this session set CLAUDE_FABLE_OPTIN=1. It is not set.

Run the workflow again on the cheapest of haiku, sonnet or opus that does the task well. If you want Fable, ask the person at the keyboard. Only they can set the opt-in, when they start the session." "$(reason_of "$(printf '%s' '{"tool_name":"Workflow","tool_input":{"script":"agent({model: \"fable\"})"}}' | "$HOOK" require-model)")"

echo "fail open:"
out=$(printf 'not json' | "$HOOK" require-model 2>"$T/err"); expect "unreadable input allows" allow "$out" $?
out=$(printf '' | "$HOOK" require-model 2>"$T/err"); expect "empty input allows" allow "$out" $?
out=$(printf '%s' "$(agent_payload general-purpose -)" | "$HOOK" 2>"$T/err"); expect "no subcommand does nothing" allow "$out" $?
out=$(printf '%s' "$(agent_payload general-purpose -)" | "$HOOK" bogus 2>"$T/err"); expect "an unknown subcommand does nothing" allow "$out" $?
mkdir -p "$T/nojq"   # a PATH with what the hook needs to start, and no jq
for c in bash cat; do ln -s "$(command -v $c)" "$T/nojq/$c"; done
out=$(printf '%s' "$(agent_payload general-purpose -)" | PATH="$T/nojq" "$HOOK" require-model 2>"$T/err")
expect "without jq it allows" allow "$out" $?

echo "broken copy (the guard must be load-bearing):"
grep -q 'deny "' "$HOOK" || no "broken-copy target not found in hook: deny \""
grep -q '&& deny "\$reason"' "$HOOK" || no 'broken-copy target not found in hook: && deny "$reason"'
b="$T/broken"; sed -e 's/^\([[:space:]]*\)deny "/\1: "/' -e 's/&& deny "\$reason"/\&\& : "$reason"/' "$HOOK" > "$b"; chmod +x "$b"
cmp -s "$HOOK" "$b" && no "broken copy is identical to the hook (sed matched nothing)"
out=$(run "$b" "$(agent_payload general-purpose -)"); expect "with the refusal removed, no model passes" allow "$out" $?
grep -q '\*fable\*) reason="' "$HOOK" || no "broken-copy target not found in hook: *fable*) reason=\""
b2="$T/broken-fable"; sed 's/\*fable\*) reason="/*fable*) : "/' "$HOOK" > "$b2"; chmod +x "$b2"
cmp -s "$HOOK" "$b2" && no "fable broken copy is identical to the hook (sed matched nothing)"
out=$(run "$b2" "$(agent_payload general-purpose fable)"); expect "with the fable refusal removed, fable passes" allow "$out" $?
out=$(run "$b2" "$(agent_payload general-purpose -)"); expect "removing the fable refusal leaves the no-model one" deny "$out" $?
b3="$T/broken-wf"; sed 's/grep -qi fable/false/' "$HOOK" > "$b3"; chmod +x "$b3"
cmp -s "$HOOK" "$b3" && no "workflow broken copy is identical to the hook (sed matched nothing)"
out=$(run "$b3" "$(wf_payload "agent('x', {model: 'fable'})")"); expect "with the script check removed, a fable workflow passes" allow "$out" $?

grep -q '"\$has" = 0' "$HOOK" || no 'broken-copy target not found in hook: "$has" = 0'
b4="$T/broken-order"; sed 's/"\$has" = 0/"$has" = never/' "$HOOK" > "$b4"; chmod +x "$b4"
cmp -s "$HOOK" "$b4" && no "order broken copy is identical to the hook (sed matched nothing)"
out=$(run "$b4" "$(agent_payload general-purpose sonnet Agent '' "$bad")" --order); expect "with the order refusal removed, no done-when passes" allow "$out" $?
out=$(run "$b4" "$(agent_payload general-purpose - Agent '' "$bad")" --order); expect "removing the order refusal leaves the model one" deny "$out" $?

grep -q '\[ -n "\$fault" \]' "$HOOK" || no 'broken-copy target not found in hook: [ -n "$fault" ]'
b5="$T/broken-critic"; sed 's/\[ -n "\$fault" \]/false/' "$HOOK" > "$b5"; chmod +x "$b5"
cmp -s "$HOOK" "$b5" && no "critic broken copy is identical to the hook (sed matched nothing)"
out=$(printf '%s' "$(agent_payload critic opus Agent '' "Done when.")" | HANDING_OVER_WORK_FORMS="$T/critic.json" "$b5" require-model --order 2>"$T/err"); expect "with the critic refusal removed, no Options line passes" allow "$out" $?

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
