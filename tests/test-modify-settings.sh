#!/bin/sh
# Test the modify_ script that manages ~/.claude/settings.json as a PARTIAL file: the base's own
# defaults, then an optional domain fragment's declared block, merged over whatever the live file
# holds. Pins the contract: live-only keys survive, the fragment wins over the base, declared arrays
# replace wholesale, retired hooks named by the fragment are stripped, and every failure (no jq, a
# broken fragment, unparseable input) changes as little as possible rather than writing something
# broken. The script is a chezmoi template (it reads the base's sandbox grants from
# home/.chezmoidata/sandbox-grants.toml), so each case runs a copy rendered by chezmoi: from this
# repository's source, or from a small source tree with planted grant rows.
#
# The suite runs a second time on macOS's own bash, 3.2, where /bin/bash is that and `bash` on PATH is
# another: a Mac without a bash of its own runs the merge there. OLD_BASH names another 3.2 to use.
set -u
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
HERE=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
SRC="$HERE/.."
TMP=$(mktemp -d "$_TMP/test-modify-settings.XXXXXX"); trap 'rm -rf "$TMP"' EXIT
fail=0
# chezmoi lists a placeholder-free copy of the tracked files, not the live checkout (tests/source_copy.py)
python3 "$HERE/source_copy.py" test-modify-settings.sh "$SRC" "$TMP/source" || { echo "FAIL: cannot copy the source"; exit 1; }
command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not present"; exit 0; }
command -v chezmoi >/dev/null 2>&1 || { echo "SKIP: chezmoi not present"; exit 0; }
: > "$TMP/chezmoi.toml"
render() { # <source dir> <output script>: the merge template as chezmoi renders it from that source
  chezmoi --config "$TMP/chezmoi.toml" --persistent-state "$TMP/chezmoistate.boltdb" --source "$1" \
    --destination "$TMP/home" execute-template < "$SRC/${SOURCE_DIR}dot_claude/modify_settings.json.tmpl" > "$2"
}
SCRIPT="$TMP/modify_settings.json"
render "$TMP/source" "$SCRIPT" || { echo "FAIL: the merge template does not render from this repository"; exit 1; }

frag="$TMP/settings-declared"
cat > "$frag" <<'EOF'
#!/usr/bin/env bash
cat <<JSON
{
  "declared": {
    "editorMode": "emacs",
    "sandbox": { "enabled": true, "filesystem": { "allowWrite": ["~/granted"] } },
    "hooks": { "Stop": [ { "hooks": [ { "command": "${HOME}/keep.sh", "type": "command" } ] } ] }
  },
  "retiredHooks": ["old-hook.sh"]
}
JSON
EOF
# The context cap file is pointed at a path that does not exist unless a case sets CAP, so no case
# reads this machine's own ~/.dotlocal/claude/context-cap-percent.
# HOME is a folder of the suite's own, so the sandbox lock's state under the real one is never read.
mkdir -p "$TMP/home"
run() { printf '%s' "$1" | HOME="$TMP/home" CLAUDE_SETTINGS_FRAGMENT="$2" CLAUDE_CONTEXT_CAP_FILE="${CAP:-$TMP/no-cap}" bash "$SCRIPT" 2>"$TMP/err"; }
val() { printf '%s' "$1" | jq -r "$2"; }

# A) no fragment: a fresh machine gets the base defaults only
out=$(run '' "$TMP/absent")
printf '%s' "$out" | jq -e . >/dev/null 2>&1 || { echo "FAIL: empty input must yield valid JSON"; fail=1; }
[ "$(val "$out" '.statusLine.type')" = "command" ] || { echo "FAIL: base must declare the status line"; fail=1; }
[ "$(val "$out" '.editorMode')" = "vim" ] || { echo "FAIL: base default editorMode missing"; fail=1; }
[ "$(val "$out" '.awaySummaryEnabled')" = "false" ] || { echo "FAIL: base must turn the away recap off"; fail=1; }
# The base declares its own tools' sandbox grants (home/.chezmoidata/sandbox-grants.toml) and the places
# the sandbox lock hides (.chezmoitemplates/sandbox-lock.*; tests/test-sandbox-lock.py), never the
# sandbox's policy: whether it is on is the domain's.
[ "$(val "$out" '.sandbox | del(.filesystem.allowWrite, .filesystem.denyRead, .excludedCommands) | del(.filesystem | select(. == {})) | tojson')" = "{}" ] \
  || { echo "FAIL: the base must declare only grants under sandbox: $(val "$out" '.sandbox')"; fail=1; }
val "$out" '.sandbox.filesystem.allowWrite[]' | grep -qx '~/.local/state/fleet-canonicals' \
  || { echo "FAIL: an in-session base grant must reach the merged file"; fail=1; }
# No session holds a worktree removal as an excluded command: the removal is the user's, in their own
# terminal, and the worktree hook refuses it in a session. Neither form may reach the merged file.
if val "$out" '(.sandbox.excludedCommands // [])[]' | grep -Eq '^(git worktree remove|wt remove)'; then
  echo "FAIL: the merged settings must not exclude a worktree removal from the sandbox: $(val "$out" '.sandbox.excludedCommands | tojson')"; fail=1
fi
val "$out" '.sandbox.filesystem.allowWrite[]' | grep -qx '~/.local/state/disk-audit' \
  && { echo "FAIL: a base row with inSession = false must not reach the merged file"; fail=1; }
# Nx in every Claude Code session runs with no daemon and with plugins in process, so it needs no
# socket at all: a shared NX_SOCKET_DIR let two workspaces' daemons break each other, and newer Nx
# refuses every socket directory inside a sandbox (skill working-with-nx)
[ "$(val "$out" '.env.NX_DAEMON')" = "false" ] && [ "$(val "$out" '.env.NX_ISOLATE_PLUGINS')" = "false" ] \
  || { echo "FAIL: base must set env.NX_DAEMON and env.NX_ISOLATE_PLUGINS to false"; fail=1; }
[ "$(val "$out" '.env.NX_SKIP_NATIVE_FILE_CACHE')" = "true" ] \
  || { echo "FAIL: base must set env.NX_SKIP_NATIVE_FILE_CACHE to true"; fail=1; }
[ "$(val "$out" '.env.NX_SOCKET_DIR')" = "null" ] || { echo "FAIL: base must not set env.NX_SOCKET_DIR"; fail=1; }
# ...merged into the live env, never replacing it; and a RETIRED key that an earlier apply wrote is
# removed, since the merge alone only adds and the stale value would stay on every applied machine
out=$(run '{"env":{"KEEP_ME":"1","NX_SOCKET_DIR":"/old/s"}}' "$TMP/absent")
[ "$(val "$out" '.env.KEEP_ME')" = "1" ] && [ "$(val "$out" '.env.NX_DAEMON')" = "false" ] \
  || { echo "FAIL: the Nx env must merge into the live env, keeping its other keys"; fail=1; }
[ "$(val "$out" '.env.NX_SOCKET_DIR')" = "null" ] || { echo "FAIL: a live env.NX_SOCKET_DIR must be retired"; fail=1; }
# A live file with no env at all still gets the base's, and a retired key never appears.
out=$(run '{"editorMode":"vim"}' "$TMP/absent")
[ "$(val "$out" '.env | keys | join(",")')" = "CLAUDE_CODE_AUTO_COMPACT_WINDOW,NX_DAEMON,NX_ISOLATE_PLUGINS,NX_SKIP_NATIVE_FILE_CACHE" ] \
  || { echo "FAIL: a live file without env gets exactly the base env: $(val "$out" '.env')"; fail=1; }

# B) the fragment's declared block wins over the base; live-only keys survive; model is untouched
live='{"model":"opus","permissions":{"allow":["Bash(ls:*)"]},"sandbox":{"filesystem":{"allowWrite":["~/ad-hoc"],"denyWrite":["~/secret"]}}}'
out=$(run "$live" "$frag")
[ "$(val "$out" '.editorMode')" = "emacs" ] || { echo "FAIL: fragment must win over the base default"; fail=1; }
[ "$(val "$out" '.model')" = "opus" ] || { echo "FAIL: live model must survive"; fail=1; }
[ "$(val "$out" '.permissions.allow | length')" = "1" ] || { echo "FAIL: live permissions.allow must survive"; fail=1; }
[ "$(val "$out" '.sandbox.filesystem.denyWrite[0]')" = "~/secret" ] || { echo "FAIL: live-only nested key must survive"; fail=1; }
# a declared grant array REPLACES the live one, as the join of the base's grants and the
# fragment's: the ad-hoc live grant is gone, the fragment's is last, after every base grant
[ "$(printf '%s' "$out" | jq -c '.sandbox.filesystem.allowWrite | (index("~/ad-hoc"), .[-1])' | tr '\n' ' ')" = 'null "~/granted" ' ] \
  || { echo "FAIL: a declared array must replace the live one, joined after the base's grants"; fail=1; }
[ "$(val "$out" '.statusLine.type')" = "command" ] || { echo "FAIL: base keys must still apply under a fragment"; fail=1; }

# C) retired hooks named by the fragment are stripped from every event; an emptied event is dropped
live='{"hooks":{"Notification":[{"hooks":[{"command":"/x/old-hook.sh","type":"command"}]}],"Stop":[{"hooks":[{"command":"/x/old-hook.sh","type":"command"}]}]}}'
out=$(run "$live" "$frag")
[ "$(val "$out" '.hooks.Notification')" = "null" ] || { echo "FAIL: an event left empty by retirement must be dropped"; fail=1; }
printf '%s' "$out" | jq -e '[.hooks[][].hooks[].command] | any(test("old-hook"))' >/dev/null \
  && { echo "FAIL: a retired hook survived"; fail=1; }
printf '%s' "$out" | jq -e '[.hooks.Stop[].hooks[].command] | any(endswith("/keep.sh"))' >/dev/null \
  || { echo "FAIL: the fragment's own hook must be present"; fail=1; }

# D) a fragment that fails or prints non-JSON is skipped with a warning; the base still applies
bad="$TMP/bad"; printf '#!/bin/sh\necho not-json\n' > "$bad"
out=$(run '{"keep":1}' "$bad")
[ "$(val "$out" '.keep')" = "1" ] || { echo "FAIL: a broken fragment must not lose live keys"; fail=1; }
[ "$(val "$out" '.editorMode')" = "vim" ] || { echo "FAIL: a broken fragment must not block the base"; fail=1; }
grep -q 'settings fragment' "$TMP/err" || { echo "FAIL: a broken fragment must be reported on stderr"; fail=1; }

# E) unparseable live input starts from an empty object rather than corrupting it
out=$(run '{not json' "$TMP/absent")
printf '%s' "$out" | jq -e . >/dev/null 2>&1 || { echo "FAIL: unparseable input must still yield valid JSON"; fail=1; }

# G) worktree.baseRef is NOT declared: Claude Code's own default applies; a live value is left alone
out=$(run '' "$TMP/absent")
[ "$(val "$out" '.worktree.baseRef // "unset"')" = "unset" ] || { echo "FAIL: the base must not declare worktree.baseRef"; fail=1; }
out=$(run '{"worktree":{"baseRef":"head","bgIsolation":"none"}}' "$TMP/absent")
[ "$(val "$out" '.worktree.baseRef')" = "head" ] || { echo "FAIL: a live worktree.baseRef must survive"; fail=1; }

# H) the base wires its own worktree hooks; hook events are UNIONED across the base and the fragment
# (each layer's entries kept), so a fragment declaring the same event does not drop the base's.
cmds() { printf '%s' "$1" | jq -r --arg e "$2" '[.hooks[$e][]?.hooks[]?.command] | join("\n")'; }
out=$(run '' "$TMP/absent")
for pair in 'PreToolUse:claude-worktree-hook bash' 'SubagentStart:claude-worktree-hook subagent-start'; do
  ev=${pair%%:*}; want=${pair#*:}
  cmds "$out" "$ev" | grep -q "$want\$" || { echo "FAIL: base must wire '$want' on $ev"; fail=1; }
done
for ev in SubagentStop SessionStart; do
  cmds "$out" "$ev" | grep -q 'claude-worktree-hook' && { echo "FAIL: the base must not wire claude-worktree-hook on $ev"; fail=1; }
done
# EnterWorktree and ExitWorktree are open to every session (since 2026-11-19): the base wires no hook on
# either tool, and an apply drops the `enter-worktree` refusal a live file still holds from before,
# because the declared PreToolUse list replaces the live one.
no_enter_hook() { # <settings json> <label>
  n=$(printf '%s' "$1" | jq '[.hooks.PreToolUse[]? | select((.matcher // "" | test("EnterWorktree|ExitWorktree")) or any(.hooks[]?; (.command // "") | endswith("enter-worktree")))] | length')
  [ "$n" = 0 ] || { echo "FAIL: $2: $n PreToolUse entries still guard EnterWorktree or ExitWorktree"; fail=1; }
}
no_enter_hook "$out" "the base's own block"
old_live='{"hooks":{"PreToolUse":[{"matcher":"EnterWorktree","hooks":[{"command":"${HOME}/.local/bin/claude-worktree-hook enter-worktree","type":"command"}]}]}}'
no_enter_hook "$(run "$old_live" "$TMP/absent")" "a live file wired before 2026-11-19, after the apply"
[ "$(printf '%s' "$out" | jq -r '[.hooks.PreToolUse[]? | select(.hooks[0].command | endswith("hook bash")) | .matcher][0]')" = "Bash" ] \
  || { echo "FAIL: the git worktree guard must match the Bash tool"; fail=1; }
union_frag="$TMP/union-frag"
cat > "$union_frag" <<'EOF'
#!/usr/bin/env bash
cat <<JSON
{"declared": {"hooks": {"SubagentStart": [ { "hooks": [ { "command": "/x/domain-start.sh", "type": "command" } ] } ]}}}
JSON
EOF
live='{"hooks":{"SubagentStart":[{"hooks":[{"command":"/x/hand-added.sh","type":"command"}]}],"Elicitation":[{"hooks":[{"command":"/x/live-only.sh","type":"command"}]}]}}'
out=$(run "$live" "$union_frag")
cmds "$out" SubagentStart | grep -q 'claude-worktree-hook subagent-start$' || { echo "FAIL: the fragment's SubagentStart dropped the base's"; fail=1; }
cmds "$out" SubagentStart | grep -q '/x/domain-start.sh' || { echo "FAIL: the fragment's SubagentStart entry missing"; fail=1; }
cmds "$out" SubagentStart | grep -q 'hand-added' && { echo "FAIL: a hand-added entry in a declared event must be replaced"; fail=1; }
cmds "$out" Elicitation | grep -q 'live-only' || { echo "FAIL: a live-only hook event must survive"; fail=1; }
again=$(run "$out" "$union_frag")
[ "$(printf '%s' "$again" | jq -S -c .)" = "$(printf '%s' "$out" | jq -S -c .)" ] || { echo "FAIL: a second apply must change nothing"; fail=1; }
dup_frag="$TMP/dup-frag"
printf '#!/usr/bin/env bash\ncat <<JSON\n{"declared": {"hooks": {"SubagentStart": [ { "hooks": [ { "command": "${HOME}/.local/bin/claude-worktree-hook subagent-start", "type": "command" } ] } ]}}}\nJSON\n' > "$dup_frag"
out=$(run '' "$dup_frag")
[ "$(printf '%s' "$out" | jq '[.hooks.SubagentStart[]?] | length')" = "1" ] || { echo "FAIL: an entry declared by both layers must appear once"; fail=1; }

# G) ensureAllow: each rule missing from permissions.allow is appended; every live grant survives,
#    in order, and a rule already present is not duplicated
ens_frag="$TMP/ens-frag"
printf '#!/usr/bin/env bash\ncat <<JSON\n{"declared": {}, "ensureAllow": ["Bash(tool-a:*)", "Bash(ls:*)"]}\nJSON\n' > "$ens_frag"
live='{"permissions":{"allow":["Bash(ls:*)","Bash(cat:*)"],"deny":["Bash(rm:*)"]}}'
out=$(run "$live" "$ens_frag")
[ "$(printf '%s' "$out" | jq -c '.permissions.allow')" = '["Bash(ls:*)","Bash(cat:*)","Bash(tool-a:*)"]' ] \
  || { echo "FAIL: ensureAllow must append only missing rules and keep live ones in order (got: $(printf '%s' "$out" | jq -c '.permissions.allow'))"; fail=1; }
[ "$(val "$out" '.permissions.deny | index("Bash(rm:*)") != null')" = "true" ] || { echo "FAIL: ensureAllow must not touch deny"; fail=1; }
out=$(run '' "$ens_frag")
[ "$(printf '%s' "$out" | jq -c '.permissions.allow')" = '["Bash(tool-a:*)","Bash(ls:*)"]' ] \
  || { echo "FAIL: ensureAllow on a fresh machine must create the list"; fail=1; }
again=$(run "$out" "$ens_frag")
[ "$(printf '%s' "$again" | jq -S -c .)" = "$(printf '%s' "$out" | jq -S -c .)" ] || { echo "FAIL: ensureAllow applied twice must change nothing"; fail=1; }

# G) the auto-compact window: the base pins env.CLAUDE_CODE_AUTO_COMPACT_WINDOW at a bare 400000 (read
# by every build; a suffix needs 2.1.304) over any live value, so every machine compacts near 367k.
# The context cap is retired: a live CLAUDE_AUTOCOMPACT_PCT_OVERRIDE is removed, since beside the
# pinned window it would be a percent of 400k; a leftover cap file, valid or not, is named on stderr
# and sets nothing; a fragment that declares the percent has it dropped, with a line; a fragment may
# still declare its own window, and the later wins.
out=$(run '{"env":{"CLAUDE_CODE_AUTO_COMPACT_WINDOW":"1000000","KEEP_ME":"1"}}' "$TMP/absent")
[ "$(printf '%s' "$out" | jq -c '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = '"400000"' ] && [ "$(val "$out" '.env.KEEP_ME')" = "1" ] \
  || { echo "FAIL: the base must pin env.CLAUDE_CODE_AUTO_COMPACT_WINDOW at \"400000\" over a live value, keeping other env: $(val "$out" '.env')"; fail=1; }
[ -z "$(grep -v '^modify_settings.json: Claude env keys ' "$TMP/err")" ] \
  || { echo "FAIL: with no cap file and no fragment, the merge must print nothing on stderr but the env lines (section M): $(cat "$TMP/err")"; fail=1; }
out=$(run '{"env":{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"40","KEEP_ME":"1"}}' "$TMP/absent")
[ "$(val "$out" '.env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE')" = "null" ] && [ "$(val "$out" '.env.KEEP_ME')" = "1" ] \
  || { echo "FAIL: a live CLAUDE_AUTOCOMPACT_PCT_OVERRIDE must be removed: $(val "$out" '.env')"; fail=1; }
printf ' 50\n' > "$TMP/cap50"
for capf in "$TMP/cap50" "$TMP/capbad"; do
  printf 'abc\n' > "$TMP/capbad"
  out=$(CAP="$capf" run '{"env":{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"40"}}' "$TMP/absent")
  [ "$(val "$out" '.env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE')" = "null" ] && [ "$(val "$out" '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = "400000" ] \
    || { echo "FAIL: a cap file ($capf) must set no percent and leave the window pinned: $(val "$out" '.env')"; fail=1; }
  grep -q "context-cap file $capf is no longer read" "$TMP/err" \
    || { echo "FAIL: a leftover cap file ($capf) must be named on stderr: $(cat "$TMP/err")"; fail=1; }
done
pct_frag="$TMP/pct-frag"
cat > "$pct_frag" <<'EOF2'
#!/usr/bin/env bash
echo '{"declared": {"env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "36", "DOMAIN_KEY": "1"}}}'
EOF2
out=$(run '{"env":{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"36"}}' "$pct_frag")
[ "$(val "$out" '.env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE')" = "null" ] && [ "$(val "$out" '.env.DOMAIN_KEY')" = "1" ] \
  || { echo "FAIL: a fragment's CLAUDE_AUTOCOMPACT_PCT_OVERRIDE must be dropped, its other env kept: $(val "$out" '.env')"; fail=1; }
grep -q 'declares env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE' "$TMP/err" \
  || { echo "FAIL: a fragment's dropped percent must be named on stderr: $(cat "$TMP/err")"; fail=1; }
for badenv in '"x"' 'null' '[1]'; do
  printf '#!/usr/bin/env bash\necho %s\n' "'{\"declared\": {\"env\": $badenv}}'" > "$TMP/badenv-frag"
  out=$(run '{"env":{"KEEP_ME":"1"}}' "$TMP/badenv-frag")
  [ "$(printf '%s' "$out" | jq -c '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = '"400000"' ] && [ "$(val "$out" '.env.KEEP_ME')" = "1" ] \
    || { echo "FAIL: a fragment env of $badenv must be dropped and the base env stand: $(val "$out" '.env')"; fail=1; }
  grep -q 'declares an env that is not an object' "$TMP/err" || { echo "FAIL: a fragment env of $badenv must be named on stderr"; fail=1; }
done
for badwin in '400000' 'null' '"400k"' '""' '"50"' '"0"' '"99999"' '"1000001"'; do
  printf '#!/usr/bin/env bash\necho %s\n' "'{\"declared\": {\"env\": {\"CLAUDE_CODE_AUTO_COMPACT_WINDOW\": $badwin}}}'" > "$TMP/badwin-frag"
  out=$(run '{}' "$TMP/badwin-frag")
  [ "$(printf '%s' "$out" | jq -c '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = '"400000"' ] \
    || { echo "FAIL: a fragment window of $badwin must be dropped and the base window stand: $(val "$out" '.env')"; fail=1; }
  grep -q 'is not a whole number of tokens from 100000 to 1000000' "$TMP/err" || { echo "FAIL: a fragment window of $badwin must be named on stderr"; fail=1; }
done
ln -s "$TMP/nowhere" "$TMP/cap-dangling"
out=$(CAP="$TMP/cap-dangling" run '{}' "$TMP/absent")
grep -q "context-cap file $TMP/cap-dangling is no longer read" "$TMP/err" || { echo "FAIL: a dangling cap-file link must be named on stderr"; fail=1; }
win_frag="$TMP/win-frag"
cat > "$win_frag" <<'EOF2'
#!/usr/bin/env bash
echo '{"declared": {"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000"}}}'
EOF2
out=$(run '{}' "$win_frag")
[ "$(printf '%s' "$out" | jq -c '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = '"200000"' ] \
  || { echo "FAIL: a fragment's own window must win over the base's: $(val "$out" '.env')"; fail=1; }

# M) the env-change lines. A background session inherits the Claude daemon's process environment, and
# Claude Code puts a variable no settings source sets back to the value its process started with, so
# a key an apply REMOVES stays set in a background session until the daemon restarts. A removed key
# (a retired one included) prints a line naming it with the stop step; an added or changed key
# prints a line naming it with no stop step; a mix prints both lines, the step on the removed line
# only. No line prints a value, which can be private; an unchanged env and a failed merge print
# none; and the lines never alter the merged output.
envline() { grep '^modify_settings.json: Claude env keys ' "$TMP/err"; }
rmline() { grep '^modify_settings.json: Claude env keys removed ' "$TMP/err"; }
chline() { grep '^modify_settings.json: Claude env keys added or changed ' "$TMP/err"; }
stop_step='claude daemon stop --any'
steady=$(run '' "$TMP/absent")
steady_env=$(printf '%s' "$steady" | jq -c .env)
with_env() { printf '%s' "$steady" | jq -c --argjson e "$1" '.env = $e'; }
# Removed only: a key removed by the base's retired list (retired_env) counts as removed.
out=$(run "$(with_env "$(printf '%s' "$steady_env" | jq -c '. + {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "private-pct-50"}')")" "$TMP/absent"); rc=$?
line=$(rmline)
[ "$rc" = 0 ] && [ "$(envline | grep -c .)" = 1 ] && [ -n "$line" ] \
  || { echo "FAIL: a removed env key alone must print exactly one line, the removed line, and not stop the apply (rc=$rc): $(cat "$TMP/err")"; fail=1; }
printf '%s' "$line" | grep -q 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE removed' \
  || { echo "FAIL: the removed line must name a retired key as removed: $line"; fail=1; }
printf '%s' "$line" | grep -q 'private-pct-50' && { echo "FAIL: the removed line must print no value: $line"; fail=1; }
removed_step_phrases() { # <line>: the removed line must carry every part of the stop step
  for phrase in 'a background session keeps a removed key from the Claude daemon'"'"'s environment until the daemon restarts' \
                'a session launched before the restart keeps it until it is launched again' \
                'the stop ends every background session on this machine' \
                'so first park each long-running session that can park' \
                'so run the rest only after the apply has finished' \
                'at this machine itself, in a plain terminal outside any Claude session and not over SSH' \
                "run \`$stop_step\`" 'then launch each background session fresh' \
                'a fleet seat that parked with `fleet-canonicals refresh <name>`' \
                'one that could not park with `fleet-canonicals resume <name>`'; do
    printf '%s' "$1" | grep -qF "$phrase" || { echo "FAIL: the removed line must say '$phrase': $1"; fail=1; }
  done
}
removed_step_phrases "$line"
# A fragment's retiredEnv key counts as removed too.
printf '#!/usr/bin/env bash\necho %s\n' "'{\"declared\": {}, \"retiredEnv\": [\"OLD_A\"]}'" > "$TMP/renv-m-frag"
out=$(run "$(with_env "$(printf '%s' "$steady_env" | jq -c '. + {"OLD_A": "private-old-a"}')")" "$TMP/renv-m-frag")
line=$(rmline)
printf '%s' "$line" | grep -q 'OLD_A removed' && ! printf '%s' "$line" | grep -q 'private-old-a' \
  && printf '%s' "$line" | grep -qF "$stop_step" \
  || { echo "FAIL: a key the fragment retires must be named on the removed line, with the step and no value: $(cat "$TMP/err")"; fail=1; }
added_or_changed_only() { # <case>: one line, the added-or-changed line, with no stop step
  [ "$(envline | grep -c .)" = 1 ] && [ -n "$(chline)" ] && [ -z "$(rmline)" ] \
    || { echo "FAIL: $1 must print exactly one line, the added-or-changed line: $(cat "$TMP/err")"; fail=1; }
  chline | grep -qF 'not measured for a background session' \
    || { echo "FAIL: $1: the line must say it is not measured for a background session: $(cat "$TMP/err")"; fail=1; }
  chline | grep -qF 'has the new value' \
    && { echo "FAIL: $1: the line must not claim a background session has the new value: $(cat "$TMP/err")"; fail=1; }
  # The key list in the parentheses is names and kinds only, so no value (added or changed) can be in it.
  chline | sed 's/^[^(]*(\([^)]*\)).*$/\1/' | grep -Eq '^[A-Za-z0-9_?]+ (added|changed)(, [A-Za-z0-9_?]+ (added|changed))*$' \
    || { echo "FAIL: $1: the key list must hold only 'NAME added|changed' entries, no value: $(cat "$TMP/err")"; fail=1; }
  grep -qF -e "$stop_step" -e 'fleet-canonicals' -e 'park' "$TMP/err" \
    && { echo "FAIL: $1 must print no stop step: $(cat "$TMP/err")"; fail=1; }
}
# Changed only: named as changed, neither value printed, no stop step.
out=$(run "$(with_env "$(printf '%s' "$steady_env" | jq -c '.CLAUDE_CODE_AUTO_COMPACT_WINDOW = "123456"')")" "$TMP/absent")
chline | grep -q 'CLAUDE_CODE_AUTO_COMPACT_WINDOW changed' \
  || { echo "FAIL: a changed env value must be named as changed: $(cat "$TMP/err")"; fail=1; }
grep -Eq '123456|400000' "$TMP/err" && { echo "FAIL: the changed line must print neither value: $(cat "$TMP/err")"; fail=1; }
added_or_changed_only 'a changed key alone'
# Added only: named as added, no stop step.
out=$(run "$(with_env "$(printf '%s' "$steady_env" | jq -c 'del(.NX_ISOLATE_PLUGINS)')")" "$TMP/absent")
chline | grep -q 'NX_ISOLATE_PLUGINS added' \
  || { echo "FAIL: an added env key must be named as added: $(cat "$TMP/err")"; fail=1; }
added_or_changed_only 'an added key alone'
# A new machine: an empty live file reads every key as added, so no stop step prints.
out=$(run '' "$TMP/absent")
chline | grep -q 'CLAUDE_CODE_AUTO_COMPACT_WINDOW added' \
  || { echo "FAIL: on an empty live file every key must read as added: $(cat "$TMP/err")"; fail=1; }
added_or_changed_only 'an empty live file'
grep -qF '=400000' "$TMP/err" && { echo "FAIL: an added key's value must not print: $(cat "$TMP/err")"; fail=1; }
# A mix: two lines, every key named, the stop step on the removed line only.
out=$(run "$(with_env '{"NX_DAEMON":"true","GONE_KEY":"x","CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"50","CLAUDE_CODE_AUTO_COMPACT_WINDOW":"400000"}')" "$TMP/absent")
line=$(rmline); other=$(chline)
{ [ "$(grep -c '^modify_settings.json: ' "$TMP/err")" = 2 ] \
  && printf '%s' "$line" | grep -q 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE removed' \
  && printf '%s' "$other" | grep -q 'NX_DAEMON changed' && printf '%s' "$other" | grep -q 'NX_ISOLATE_PLUGINS added' \
  && ! grep -q 'GONE_KEY' "$TMP/err"; } \
  || { echo "FAIL: a mix must print the removed line and the added-or-changed line, naming each key the merge changes and no live-only key: $(cat "$TMP/err")"; fail=1; }
removed_step_phrases "$line"
grep 'NX_DAEMON changed' "$TMP/err" | grep -qF -e "$stop_step" -e 'fleet-canonicals' -e 'park' \
  && { echo "FAIL: in a mix, the line naming the changed and added keys must carry no stop step: $(cat "$TMP/err")"; fail=1; }
[ "$(grep -cF "$stop_step" "$TMP/err")" = 1 ] || { echo "FAIL: in a mix, the stop step must print once: $(cat "$TMP/err")"; fail=1; }
# A failed merge (a live file that parses but is not an object) still fails, and prints no env line.
out=$(run '[1,2]' "$TMP/absent"); rc=$?
[ "$rc" = 5 ] || { echo "FAIL: a merge over a live [1,2] must exit with jq's own 5, got $rc"; fail=1; }
[ -z "$(envline)" ] || { echo "FAIL: a failed merge must print no env line: $(cat "$TMP/err")"; fail=1; }
# The merge fails after printing the first document: the guard on the merge's status is the only
# thing that keeps the env lines off (without it the first document's env reads as changed).
out=$(run '{"env":{"A":"1"}}[1]' "$TMP/absent"); rc=$?
[ "$rc" = 5 ] || { echo "FAIL: a merge over a live {env}[1] must exit with jq's own 5, got $rc"; fail=1; }
[ -z "$(envline)" ] || { echo "FAIL: a merge that fails after its first document must print no env line: $(cat "$TMP/err")"; fail=1; }
# Two documents: only the first is read, so the second one's lack of env is no false removal.
out=$(run '{"env":{"A":"1"}}{"b":2}' "$TMP/absent"); rc=$?
rmline | grep -q 'A removed' && { echo "FAIL: a live file of two documents must give no false 'A removed': $(cat "$TMP/err")"; fail=1; }
# A live file over one argument's cap (128 KiB on Linux) still gets its line, whether the bulk is
# outside env or in it, and a key name with a newline in it still gives one line.
big=$(with_env "$(printf '%s' "$steady_env" | jq -c '. + {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}')" \
  | jq -c '.permissions.allow = [range(4000) | "Bash(a-long-granted-command-number-\(.):*)"]')
out=$(run "$big" "$TMP/absent")
rmline | grep -q 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE removed' \
  || { echo "FAIL: a live file of $(printf '%s' "$big" | wc -c) bytes must still get the removed line: $(cat "$TMP/err")"; fail=1; }
bigenv=$(printf '%s' "$steady" | jq -c '.env += {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50", "BULK": ([range(20000) | "0123456789"] | join(""))}')
out=$(run "$bigenv" "$TMP/absent")
rmline | grep -q 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE removed' \
  || { echo "FAIL: a live env of $(printf '%s' "$bigenv" | jq -c .env | wc -c) bytes must still get the removed line: $(cat "$TMP/err")"; fail=1; }
cat > "$TMP/nlkey-frag" <<'EOF'
#!/usr/bin/env bash
echo '{"declared": {}, "retiredEnv": ["X\nY"]}'
EOF
out=$(run "$(with_env "$(printf '%s' "$steady_env" | jq -c '. + {"X\nY": "1"}')")" "$TMP/nlkey-frag")
rmline | grep -q 'X?Y removed' || { echo "FAIL: a key name with a newline must be named with ? for it: $(cat "$TMP/err")"; fail=1; }
[ "$(wc -l < "$TMP/err" | tr -d ' ')" = 1 ] || { echo "FAIL: a key name with a newline must still give one line: $(cat "$TMP/err")"; fail=1; }
# No change: nothing on stderr, so no stop step.
out=$(run "$steady" "$TMP/absent")
[ -z "$(envline)" ] && [ ! -s "$TMP/err" ] || { echo "FAIL: an unchanged env must print nothing on stderr: $(cat "$TMP/err")"; fail=1; }
grep -qF "$stop_step" "$TMP/err" && { echo "FAIL: an unchanged env must print no stop step"; fail=1; }
out=$(run "$(printf '%s' "$steady" | jq -c '.editorMode = "emacs"')" "$TMP/absent")
[ -z "$(envline)" ] || { echo "FAIL: a change outside env must print no env line: $(cat "$TMP/err")"; fail=1; }
# The merged output is the same with and without the lines: the run that prints them and the second
# run, which does not, write the same bytes, trailing newline included, and nothing but JSON.
live_m=$(with_env '{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"50","NX_DAEMON":"true"}')
first=$(run "$live_m" "$TMP/absent"; printf x); first=${first%x}
[ -n "$(envline)" ] || { echo "FAIL: the first run must print an env line"; fail=1; }
second=$(run "${first%
}" "$TMP/absent"; printf x); second=${second%x}
[ -z "$(envline)" ] || { echo "FAIL: the second run must print no env line: $(cat "$TMP/err")"; fail=1; }
[ "$first" = "$second" ] || { echo "FAIL: the merged output must be the same with and without the env lines"; fail=1; }
nl='
'
[ "$first" = "$(printf '%s' "$first" | jq -S .)$nl" ] || { echo "FAIL: the merged output must be the JSON alone, ending in one newline"; fail=1; }

# I) retiredEnv: the fragment names env keys an earlier apply wrote and no layer declares any longer;
# each is removed from the live env, since the merge alone only adds. Others survive, a non-string
# entry is ignored, and a key some layer still declares is kept: retiring is cleanup of stale keys,
# so a fragment cannot strip the base's own env (NX_DAEMON or the window).
renv_frag="$TMP/renv-frag"
cat > "$renv_frag" <<'EOF'
#!/usr/bin/env bash
cat <<JSON
{"declared": {"env": {"STILL_DECLARED": "1"}},
 "retiredEnv": ["OLD_A", "OLD_B", "STILL_DECLARED", "NX_DAEMON", "CLAUDE_CODE_AUTO_COMPACT_WINDOW", 7]}
JSON
EOF
live='{"env":{"OLD_A":"1","OLD_B":"x","KEEP_ME":"1","NX_DAEMON":"true"}}'
out=$(run "$live" "$renv_frag")
[ "$(val "$out" '.env | keys | join(",")')" = "CLAUDE_CODE_AUTO_COMPACT_WINDOW,KEEP_ME,NX_DAEMON,NX_ISOLATE_PLUGINS,NX_SKIP_NATIVE_FILE_CACHE,STILL_DECLARED" ] \
  || { echo "FAIL: retiredEnv must remove exactly the stale keys no layer declares: $(val "$out" '.env')"; fail=1; }
[ "$(val "$out" '.env.NX_DAEMON')" = "false" ] && [ "$(val "$out" '.env.CLAUDE_CODE_AUTO_COMPACT_WINDOW')" = "400000" ] \
  || { echo "FAIL: a retired key that a layer declares keeps its declared value: $(val "$out" '.env')"; fail=1; }
again=$(run "$out" "$renv_frag")
[ "$(printf '%s' "$again" | jq -S -c .)" = "$(printf '%s' "$out" | jq -S -c .)" ] || { echo "FAIL: retiredEnv applied twice must change nothing"; fail=1; }
# The base's own retired key is still removed alongside the fragment's.
out=$(run '{"env":{"NX_SOCKET_DIR":"/s","OLD_A":"1"}}' "$renv_frag")
[ "$(val "$out" '.env.NX_SOCKET_DIR // "gone"')" = "gone" ] && [ "$(val "$out" '.env.OLD_A // "gone"')" = "gone" ] \
  || { echo "FAIL: the base's and the fragment's retired keys must both be removed: $(val "$out" '.env')"; fail=1; }
# A fragment with no retiredEnv removes nothing beyond the base's own list.
out=$(run '{"env":{"OLD_A":"1"}}' "$frag")
[ "$(val "$out" '.env.OLD_A')" = "1" ] || { echo "FAIL: without retiredEnv a live key must survive"; fail=1; }

# J) the base's sandbox grants, from planted rows: an in-session row of each kind reaches its array
# and a row with inSession = false does not; the fragment's array for the same key is JOINED after
# the base's (an entry both declare kept once), never replacing it; the join still replaces the live
# array, so a grant added by hand is reverted; and a second apply changes nothing.
plant() { # <name> <toml rows>: a source tree holding only those grant rows; prints the rendered script
  mkdir -p "$TMP/$1/.chezmoidata" "$TMP/$1/.chezmoitemplates"; cp "$SRC"/${SOURCE_DIR}.chezmoitemplates/sandbox-lock.* "$TMP/$1/.chezmoitemplates/"; printf '%s\n' "$2" > "$TMP/$1/.chezmoidata/sandbox-grants.toml"
  render "$TMP/$1" "$TMP/$1.sh" 2>"$TMP/render-err" || { echo "FAIL: $1 does not render: $(cat "$TMP/render-err")" >&2; fail=1; }
  printf '%s' "$TMP/$1.sh"
}
row() { # <tool> <kind> <value> <inSession>
  printf '[[sandboxGrants]]\ntool = "%s"\nkind = "%s"\nvalue = "%s"\nreason = "planted"\ninSession = %s\n' "$1" "$2" "$3" "$4"
}
rows=$(row t-in write '~/.local/state/t-in' true; row t-out write '~/.local/state/t-out' false
       row t-cmd command 'tool-x *' true; row t-host host 'example.test:443' true; row t-dup write '~/shared' true)
planted=$(plant planted "$rows")
runp() { printf '%s' "$1" | HOME="$TMP/home" CLAUDE_SETTINGS_FRAGMENT="$2" CLAUDE_CONTEXT_CAP_FILE="$TMP/no-cap" bash "$planted" 2>"$TMP/err"; }
out=$(runp '' "$TMP/absent")
[ "$(printf '%s' "$out" | jq -c '[.sandbox.filesystem.allowWrite, .sandbox.excludedCommands, .sandbox.network.allowedDomains]')" \
  = '[["~/.local/state/t-in","~/shared"],["tool-x *"],["example.test:443"]]' ] \
  || { echo "FAIL: in-session rows must reach their arrays and others must not: $(printf '%s' "$out" | jq -c .sandbox)"; fail=1; }
gfrag="$TMP/grant-frag"
cat > "$gfrag" <<'EOF'
#!/usr/bin/env bash
cat <<JSON
{"declared": {"sandbox": {"enabled": true, "filesystem": {"allowWrite": ["~/shared", "~/domain-only"]},
  "excludedCommands": ["domain-cmd *"]}}}
JSON
EOF
out=$(runp '{"sandbox":{"filesystem":{"allowWrite":["~/hand-added"]},"network":{"allowedDomains":["live.test"]}}}' "$gfrag")
[ "$(printf '%s' "$out" | jq -c '[.sandbox.filesystem.allowWrite, .sandbox.excludedCommands, .sandbox.network.allowedDomains, .sandbox.enabled]')" \
  = '[["~/.local/state/t-in","~/shared","~/domain-only"],["tool-x *","domain-cmd *"],["example.test:443"],true]' ] \
  || { echo "FAIL: the base's and the fragment's grants must be joined, base first, once each, replacing the live arrays: $(printf '%s' "$out" | jq -c .sandbox)"; fail=1; }
again=$(runp "$out" "$gfrag")
[ "$(printf '%s' "$again" | jq -S -c .)" = "$(printf '%s' "$out" | jq -S -c .)" ] || { echo "FAIL: the grant join applied twice must change nothing"; fail=1; }
# No grant rows at all (the data file absent): the merge declares no grant, and a live grant survives.
empty=$(plant nogrants '')
out=$(printf '%s' '{"sandbox":{"filesystem":{"allowWrite":["~/live"]}}}' | HOME="$TMP/home" CLAUDE_SETTINGS_FRAGMENT="$TMP/absent" CLAUDE_CONTEXT_CAP_FILE="$TMP/no-cap" bash "$empty" 2>"$TMP/err")
[ "$(printf '%s' "$out" | jq -c '.sandbox.filesystem.allowWrite')" = '["~/live"]' ] \
  || { echo "FAIL: with no grant rows a live grant must survive: $(printf '%s' "$out" | jq -c .sandbox)"; fail=1; }

# L) permissions.deny: the base declares that no session's file tools write a transcript under
# ~/.claude/projects (a forged line there would reach a resumed session as a typed prompt); a
# session's memory folder there stays writable, so every base rule under that folder names .jsonl
# files only. It then denies four cache folders, the settings file and the sandbox lock's state
# (tests/test-sandbox-lock.py), and what starts outside the sandbox and the apply ledger's folder
# (tests/test-cache-denies.py, on both systems); $base_deny is the base's list in its order. The fragment's deny
# list is JOINED after the base's, a rule both declare kept once, and the join replaces the live
# list, as the grant arrays do. A fragment that declares no deny list leaves the base's rules in
# place and keeps the live list's rules after them, so a machine whose fragment declares none loses
# no rule it held before. A second apply changes nothing.
transcripts='Edit(~/.claude/projects/**/*.jsonl)'
# every base rule, as the list reads in JSON (test-cache-denies.py says why the cache folders are there)
base_deny="\"$transcripts\",\"Edit(~/.cache/yay)\",\"Edit(~/.cache/yay/**)\",\"Edit(~/.cache/mise/python/pyenv)\",\"Edit(~/.cache/mise/python/pyenv/**)\",\"Edit(~/.cache/pre-commit)\",\"Edit(~/.cache/pre-commit/**)\",\"Edit(~/.cache/chezmoi)\",\"Edit(~/.cache/chezmoi/**)\",\"Edit(~/.claude/settings.json)\",\"Edit(~/.local/state/sandbox-lock)\",\"Edit(~/.local/state/sandbox-lock/**)\""
for p in '.zshenv' '.zshrc' '.dotlocal/zshenv' '.dotlocal/zshrc' \
         '.dotlocal/claude/**' '.dotlocal/hooks/**' '.claude/shell-snapshots/**' '.claude/session-env/**' \
         '.claude/rm-guard/**' '.claude/hooks/**' '.claude/statusline-command.sh' '.claude/plugins/**' \
         '.config/chezmoi/**' '.local/bin/**' '.local/share/mise/**' '.config/mise/**' \
         '.oh-my-zsh/**' '.local/state/oh-my-zsh/**' '.local/state/dotfiles' '.local/state/dotfiles/**' '.config/systemd/user/**' 'Library/LaunchAgents/**' \
         '.local/libexec/**' '.local/share/claude/versions/**' '.local/share/git-secret-scan/**' \
         '.local/share/uv-tools/**' '.local/share/pipx/**' '.claude.json' '.claude/.config.json' \
         '.gitconfig' '.dotlocal/gitconfig' '.zprofile' '.dotlocal/zprofile' '.ssh/config' \
         '.dotlocal/ssh/config' '.config/autostart/**' '.config/environment.d/**' '.config/sway/**' '.config/i3/**' '.local/share/fnm/**' \
         'Library/Application Support/fnm/**' '.fnm/**' '.config/git/**' '.homebrew/**' '.dotlocal/Brewfile.role'; do
  base_deny="$base_deny,\"Edit(~/$p)\""
done
out=$(run '' "$TMP/absent")
[ "$(printf '%s' "$out" | jq -c '.permissions.deny')" = "[$base_deny]" ] \
  || { echo "FAIL: with no fragment the base must deny the file tools the transcripts: $(printf '%s' "$out" | jq -c '.permissions')"; fail=1; }
printf '%s' "$out" | jq -r '.permissions.deny[]?' | grep -F '/.claude/projects' | grep -vq '\.jsonl)$' \
  && { echo "FAIL: a base rule under ~/.claude/projects must name .jsonl files only, so the memory folder stays writable"; fail=1; }
dfrag="$TMP/deny-frag"
cat > "$dfrag" <<'EOF'
#!/usr/bin/env bash
cat <<JSON
{"declared": {"permissions": {"deny": ["Edit(~/.local/state/domain-only/**)", "Edit(~/.claude/projects/**/*.jsonl)"]}}}
JSON
EOF
out=$(run '{"permissions":{"allow":["Bash(ls:*)"],"deny":["Bash(hand-added:*)"]}}' "$dfrag")
[ "$(printf '%s' "$out" | jq -c '.permissions.deny')" = "[$base_deny,\"Edit(~/.local/state/domain-only/**)\"]" ] \
  || { echo "FAIL: the base's and the fragment's deny rules must be joined, base first, once each, replacing the live list: $(printf '%s' "$out" | jq -c '.permissions.deny')"; fail=1; }
[ "$(printf '%s' "$out" | jq -c '.permissions.allow')" = '["Bash(ls:*)"]' ] || { echo "FAIL: the deny join must leave permissions.allow alone"; fail=1; }
again=$(run "$out" "$dfrag")
[ "$(printf '%s' "$again" | jq -S -c .)" = "$(printf '%s' "$out" | jq -S -c .)" ] || { echo "FAIL: the deny join applied twice must change nothing"; fail=1; }
for f in "$frag" "$TMP/absent"; do
  out=$(run "{\"permissions\":{\"deny\":[\"Bash(hand-added:*)\",\"$transcripts\"]}}" "$f")
  [ "$(printf '%s' "$out" | jq -c '.permissions.deny')" = "[$base_deny,\"Bash(hand-added:*)\"]" ] \
    || { echo "FAIL: a fragment ($f) with no deny list must leave the base's rules in place and keep the live ones: $(printf '%s' "$out" | jq -c '.permissions.deny')"; fail=1; }
done

# K) a malformed row refuses the merge: exit 1, nothing on stdout, and stderr naming the data file and
# the row. Each plant breaks one field of an otherwise valid row.
n=0
for bad in "$(row t write '~/ok' '"yes"')" "$(row t bogus '~/ok' true)" "$(row t write '/abs/path' true)" \
           "$(row t write '~/a/../b' true)" "$(row t write '~/glob*' true)" "$(row t command 'no-star' true)" \
           "$(row t host 'has space' true)" "$(row '' write '~/ok' true)" \
           "$(printf '[[sandboxGrants]]\ntool = "t"\nkind = "write"\nvalue = "~/ok"\ninSession = true\n')"; do
  n=$((n + 1))
  script=$(plant "bad$n" "$bad")
  out=$(printf '{"keep":1}' | CLAUDE_SETTINGS_FRAGMENT="$TMP/absent" CLAUDE_CONTEXT_CAP_FILE="$TMP/no-cap" bash "$script" 2>"$TMP/err"); rc=$?
  { [ "$rc" = 1 ] && [ -z "$out" ] && grep -q 'sandbox-grants.toml: .*malformed row' "$TMP/err"; } \
    || { echo "FAIL: malformed row $n must refuse the merge (rc=$rc, stdout '$out', stderr: $(cat "$TMP/err"))"; fail=1; }
done

# I) the shims-first SessionStart hook (claude-mise-path-hook) is wired only where the per-machine
# switch miseActive is set, with the shim directory rendered from mise_shims_dir; where it is off, an
# apply removes the entry a live file still carries from when it was on, and leaves other
# SessionStart entries alone.
render_with() { # <toml [data] body> <output script>
  printf '[data]\n%s\n' "$1" > "$TMP/chezmoi-$$.toml"
  chezmoi --config "$TMP/chezmoi-$$.toml" --persistent-state "$TMP/chezmoistate-$$.boltdb" --source "$TMP/source" \
    --destination "$TMP/home" execute-template < "$SRC/${SOURCE_DIR}dot_claude/modify_settings.json.tmpl" > "$2"
}
runs() { printf '%s' "$2" | CLAUDE_SETTINGS_FRAGMENT="$TMP/absent" CLAUDE_CONTEXT_CAP_FILE="$TMP/no-cap" HOME=/h bash "$1" 2>"$TMP/err"; }
shims_cmd='/h/.local/bin/claude-mise-path-hook --shims /h/.local/share/mise/shims'
render_with 'miseActive = true' "$TMP/ms-on" || { echo "FAIL: the template does not render with miseActive = true"; fail=1; }
render_with 'miseActive = false' "$TMP/ms-off" || { echo "FAIL: the template does not render with miseActive = false"; fail=1; }
out=$(runs "$TMP/ms-on" '')
[ "$(cmds "$out" SessionStart)" = "$shims_cmd" ] \
  || { echo "FAIL: with miseActive the base must wire '$shims_cmd' on SessionStart (got: $(cmds "$out" SessionStart))"; fail=1; }
cmds "$out" PreToolUse | grep -q 'claude-worktree-hook bash$' || { echo "FAIL: with miseActive the base's other hooks must stay wired"; fail=1; }
for script in "$TMP/ms-off" "$SCRIPT"; do
  out=$(runs "$script" '')
  cmds "$out" SessionStart | grep -q 'claude-mise-path-hook' && { echo "FAIL: without miseActive ($script) the shims hook must not be wired"; fail=1; }
  live_on=$(printf '{"hooks":{"SessionStart":[{"hooks":[{"command":"%s","type":"command"}]},{"hooks":[{"command":"/x/other-start.sh","type":"command"}]}]}}' "$shims_cmd")
  out=$(runs "$script" "$live_on")
  cmds "$out" SessionStart | grep -q 'claude-mise-path-hook' && { echo "FAIL: without miseActive ($script) an apply must remove a live shims hook"; fail=1; }
  cmds "$out" SessionStart | grep -q '/x/other-start.sh' || { echo "FAIL: without miseActive ($script) another live SessionStart hook must survive"; fail=1; }
done

# F) no jq on PATH: byte-identical passthrough
nojq="$TMP/nojq"; mkdir -p "$nojq"
for t in bash cat printf; do p=$(command -v "$t") && ln -s "$p" "$nojq/$t"; done
in='{"a":1}'
out=$(printf '%s' "$in" | PATH="$nojq" CLAUDE_SETTINGS_FRAGMENT="$frag" "$nojq/bash" "$SCRIPT")
[ "$out" = "$in" ] || { echo "FAIL: without jq the input must pass through byte-identical (got: $out)"; fail=1; }

# G) the same suite on bash 3.2 (header). Its folder of one link goes first on PATH, so the merge, the
# fragments and case F take that bash.
old=${OLD_BASH:-/bin/bash}
major() { "$1" -c 'echo "${BASH_VERSINFO[0]}"' 2>/dev/null; }
if [ -z "${ON_OLD_BASH:-}" ] && [ "$(major "$old")" = 3 ] && [ "$(major bash)" != 3 ]; then
  mkdir "$TMP/old-bash" && ln -s "$old" "$TMP/old-bash/bash" || { echo "FAIL: cannot link $old"; exit 1; }
  ON_OLD_BASH=1 PATH="$TMP/old-bash:$PATH" sh "$HERE/test-modify-settings.sh" > "$TMP/old-bash.out" 2>&1
  rc=$?
  sed 's/^/bash 3.2: /' "$TMP/old-bash.out"
  [ "$rc" -eq 0 ] || { echo "FAIL: the suite fails on $old, bash 3.2"; fail=1; }
fi

[ "$fail" -eq 0 ] && echo PASS
exit "$fail"
