#!/usr/bin/env bash
# test-claude-worktree-hook.sh -- contract tests for the Claude Code hooks that keep a session's
# worktree operations on worktrunk, and that leave the EnterWorktree tool open everywhere.
#
# Every guard is also run as a DELIBERATELY BROKEN copy (its check removed by sed, the sed target
# asserted to exist first) and the broken copy must let the forbidden call through. A guard that is
# never seen to fail is of unknown value; keeping the broken-copy runs in the suite means an edit
# that silently weakens a guard fails here.
#
# The hook is driven with real hook-shaped JSON on stdin, with $CLAUDE_CONFIG_DIR pointed at a
# scratch user settings directory, and with a stub `wt` on PATH (the guard stands down where worktrunk is absent, which is
# itself tested).
#
# Run: sh tests/test-claude-worktree-hook.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
. "$here/git-isolate.sh"
unset CLAUDE_PROJECT_DIR   # a suite run from inside a session must not read that session's project
HOOK="$here/../private_dot_local/bin/executable_claude-worktree-hook"
[ -x "$HOOK" ] || { echo "FAIL: $HOOK is missing or not executable"; exit 1; }
command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not present"; exit 0; }

TD=${TMPDIR:-/tmp}; TD=${TD%/}
T=$(mktemp -d "$TD/test-wt-hook.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass + 1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail + 1)); }

# A stub wt, so the guard believes worktrunk is installed whatever this machine has.
mkdir -p "$T/bin" "$T/nowt"
printf '#!/bin/sh\nexit 0\n' > "$T/bin/wt"; chmod +x "$T/bin/wt"
WITH_WT="$T/bin:$PATH"
# PATH without any wt: every directory of the real PATH except those holding a wt.
NO_WT=$(printf '%s' "$PATH" | tr ':' '\n' | while IFS= read -r d; do
  [ -n "$d" ] && [ ! -x "$d/wt" ] && printf '%s:' "$d"; done)
NO_WT=${NO_WT%:}
# The real PATH may keep wt beside jq (one directory), so that PATH loses jq and the hook fails open
# for the wrong reason. This one holds links to the tools the hook needs, and no wt.
for t in jq awk cat bash env sed grep; do
  p=$(command -v "$t" 2>/dev/null) && case "$p" in /*) ln -sf "$p" "$T/nowt/$t" ;; esac
done
NO_WT="$T/nowt"

bash_payload() { jq -cn --arg c "$1" '{session_id: "s1", hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $c}, cwd: "/x"}'; }
enter_payload() { jq -cn --arg s "$1" --arg cwd "$2" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "EnterWorktree", tool_input: {name: "w"}, cwd: $cwd}'; }
start_payload() { jq -cn --arg s "$1" --arg a "$2" --arg cwd "${3:-/nonexistent}" '{session_id: $s, agent_id: $a, agent_type: "general-purpose", hook_event_name: "SubagentStart", cwd: $cwd}'; }

decision() { # empty output is how a hook allows
  [ -n "$1" ] || { echo allow; return; }
  printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecision // "allow"' 2>/dev/null || echo allow
}

# run <hook> <subcommand> <payload> [PATH]
run() { printf '%s' "$3" | PATH="${4:-$WITH_WT}" "$1" "$2" 2>"$T/err"; }

counter=0
broken() { # <sed-script> <must-exist-pattern>; sets $b to the path of a broken copy
  counter=$((counter + 1))
  grep -q -- "$2" "$HOOK" || no "broken-copy target not found in hook: $2"
  b="$T/broken-$counter"
  sed "$1" "$HOOK" > "$b"; chmod +x "$b"
  cmp -s "$HOOK" "$b" && no "broken copy is identical to the hook (sed matched nothing): $1"
}

expect_bash() { # <hook> <want: deny|allow> <command> <label>
  out=$(run "$1" bash "$(bash_payload "$3")")
  got=$(decision "$out")
  if [ "$got" = "$2" ]; then ok "$4"; else no "$4 (wanted $2, got $got) :: $3"; fi
}

echo "== Bash guard: raw git worktree add and move are refused =="
for c in \
  'git worktree add ../x -b x' \
  'git worktree move x y' \
  'git -C /some/repo worktree add .worktrees/x' \
  'git -c core.hooksPath=/dev/null worktree add y' \
  'git --git-dir=/r/.git --work-tree /r worktree add z' \
  '/usr/bin/git worktree add q' \
  'command git worktree add q' \
  'env GIT_TRACE=1 git worktree add q' \
  'cd /r && git worktree add q' \
  'ls | git worktree add q' \
  'echo "$(git worktree add q)"' \
  'x=$(git -C $(pwd) worktree add q)' \
  'bash -c "git worktree add q"' \
  'sh -ec '"'"'git worktree move q r'"'"'' \
  'eval git worktree add q' \
  'git \
  worktree add q'
do
  expect_bash "$HOOK" deny "$c" "refused: $c"
done

echo "== Bash guard: everything else is left alone =="
for c in \
  'git worktree list' \
  'git worktree list --porcelain' \
  'git -C /r worktree prune' \
  'git status' \
  'wt switch --create x' \
  'git commit -m "use git worktree add instead"' \
  'echo "git worktree add x"' \
  'rg -n "git worktree remove" docs/' \
  'git log --grep worktree' \
  "cat > f <<'EOF'
git worktree add ../x
EOF" \
  'ls # git worktree add x'
do
  expect_bash "$HOOK" allow "$c" "allowed: $c"
done

echo "== Bash guard: the refusal names the wt command to use =="
out=$(run "$HOOK" bash "$(bash_payload 'git worktree add x')")
printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecisionReason' | grep -q 'wt switch --create' \
  && ok "add names wt switch --create" || no "add reason does not name wt switch --create: $out"

echo "== Bash guard: every worktree removal is refused, bare forms included =="
# A session cannot remove a worktree: the base grants no sandbox exclusion for either removal, so the
# removal is the user's, run in their own terminal. Every spelling is refused with one message.
for c in 'git worktree remove x' 'git worktree remove "/path with space"' \
         'wt remove x' 'wt remove --no-hooks x' 'wt remove' 'wt remove --no-hooks --foreground x' \
         'wt remove --no-hooks --foreground agent-a1b2' 'wt remove --foreground x' \
         'cd /r && wt remove --no-hooks --foreground x' 'wt remove --no-hooks --foreground x 2>&1 | tail -4' \
         'for w in a b; do wt remove --no-hooks --foreground "$w"; done' 'wt remove --no-hooks --foreground $W' \
         'wt -C /r remove --no-hooks --foreground x' 'bash -c "wt remove x"' \
         'git -C "/path with space" worktree remove x' 'git --no-pager worktree remove z' \
         'true; git worktree remove q' 'sh -ec '"'"'git worktree remove q'"'"'' 'X=1 git worktree remove q' \
         'cd /r && git worktree remove x' "git worktree remove x
ls"; do
  expect_bash "$HOOK" deny "$c" "refused: $c"
done
for c in 'echo "wt remove x"' 'wt list' 'wt switch --create remove'; do
  expect_bash "$HOOK" allow "$c" "allowed: $c"
done
# `wt done` is the base's alias for `wt remove` then git-branch-gone. The hook sees only the alias's
# name, so the name itself is refused, in both spellings worktrunk accepts.
for c in 'wt done x' 'wt done' 'wt step done x' 'wt -C /r done x' 'cd /r && wt done x' \
         'wt done x 2>&1 | tail -4' 'bash -c "wt done x"' 'for b in a b; do wt done "$b"; done'; do
  expect_bash "$HOOK" deny "$c" "refused: $c"
done
for c in 'echo "wt done x"' 'wt step prune --dry-run' 'wt switch --create done' \
         'wt done --help' 'wt step done -h'; do
  expect_bash "$HOOK" allow "$c" "allowed: $c"
done
# `wt merge` and `wt step prune` remove worktrees unless told not to; `wt step relocate` moves them.
# Each has a form with global options before the subcommand; --config and --config-set take a value.
for c in 'wt merge' 'wt merge main' 'wt -C /r merge' 'wt --config /c.toml merge main' 'cd /r && wt merge --no-squash' \
         'wt step prune' 'wt -y step prune' 'wt --config-set list.full=true step prune' 'wt step prune --min-age 0' \
         'bash -c "wt step prune"' 'wt --config /c.toml remove x' 'wt -v --config /c.toml done x'; do
  expect_bash "$HOOK" deny "$c" "refused as a removal: $c"
done
for c in 'wt step relocate' 'wt step relocate x' 'wt -C /r step relocate' 'wt -y --config /c.toml step relocate x'; do
  expect_bash "$HOOK" deny "$c" "refused as a move: $c"
done
for c in 'wt merge --no-remove' 'wt merge main --no-remove' 'wt step prune --dry-run' 'wt merge --help' \
         'wt step relocate -h' 'wt step merge' 'git merge x' 'wt list --branches | grep merge' \
         'wt -C /r merge --no-remove' 'wt -y step prune --dry-run' 'wt step promote x' 'wt --config /c.toml list'; do
  expect_bash "$HOOK" allow "$c" "allowed: $c"
done
# Asking for help removes nothing, so it is not a removal (it was refused until 2026-11-24).
for c in 'wt remove --help' 'wt remove -h' 'wt remove --help 2>&1 | head -40'; do
  expect_bash "$HOOK" allow "$c" "help allowed: $c"
done
out=$(run "$HOOK" bash "$(bash_payload 'git worktree remove a; git worktree add b')")
[ "$(decision "$out")" = deny ] && ok "a line that removes and adds is refused" || no "remove masked an add: $out"
reason=$(run "$HOOK" bash "$(bash_payload 'git worktree remove x')" | jq -r '.hookSpecificOutput.permissionDecisionReason')
done_reason=$(run "$HOOK" bash "$(bash_payload 'wt done x')" | jq -r '.hookSpecificOutput.permissionDecisionReason')
[ "$done_reason" = "$reason" ] && ok "wt done gets the removal's own refusal" || no "wt done refusal differs: $done_reason"
for w in 'cannot remove a worktree' "the user's, run in their own terminal" 'worktree-removable' 'the seat you report to'; do
  case "$reason" in *"$w"*) ok "the removal refusal says: $w" ;; *) no "the removal refusal lacks \"$w\": $reason" ;; esac
done

echo "== Bash guard: stands down where worktrunk is not installed =="
out=$(run "$HOOK" bash "$(bash_payload 'git worktree add x')" "$NO_WT")
[ "$(decision "$out")" = allow ] && ok "no wt on PATH: an add is allowed (no wt command to name)" || no "refused although wt is absent: $out"
out=$(run "$HOOK" bash "$(bash_payload 'git worktree remove x')" "$NO_WT")
[ "$(decision "$out")" = deny ] && ok "no wt on PATH: a removal is still refused" || no "removal allowed where wt is absent: $out"

echo "== Bash guard RED: with the check removed, the forbidden call goes through =="
broken 's/^        add|move) printf .%s. "\$sub"; exit 0 ;;$/        add|move) ;;/' 'add|move) printf'
expect_bash "$b" allow 'git worktree add x' "broken copy (add/move match removed) allows git worktree add"
expect_bash "$b" allow 'git -C /r worktree move x y' "broken copy allows git -C worktree move"
broken 's/\*worktree\* | \*remove\* |/*worktree* |/' '*worktree\* | \*remove\* |'
expect_bash "$b" allow 'wt remove x' "broken copy (fast path without remove) lets wt remove through unscanned"
broken 's/ | \*wt\*done\* |/ |/' '| \*wt\*done\* |'
expect_bash "$b" allow 'wt done x' "broken copy (fast path without wt done) lets wt done through unscanned"
broken 's/ || u == "done" ||/ ||/' '|| u == "done" ||'
expect_bash "$b" allow 'wt done x' "broken copy (scanner without done) allows wt done"
expect_bash "$b" allow 'wt step done x' "broken copy (scanner without done) allows wt step done"
broken 's/ || u == "merge" \&\& !st//' '|| u == "merge" && !st'
expect_bash "$b" allow 'wt merge main' "broken copy (scanner without merge) allows wt merge"
broken 's/ || u == "prune" \&\& st//' '|| u == "prune" && st'
expect_bash "$b" allow 'wt step prune' "broken copy (scanner without prune) allows wt step prune"
broken 's/ || u == "relocate" \&\& st//' '|| u == "relocate" && st'
expect_bash "$b" allow 'wt step relocate' "broken copy (scanner without relocate) allows wt step relocate"
broken 's/ | \*wt\*merge\* | \*wt\*prune\* | \*wt\*relocate\*)/)/' '| \*wt\*merge\*'
expect_bash "$b" allow 'wt merge main' "broken copy (fast path without merge) lets wt merge through unscanned"
broken 's/ || u == "--config" || u == "--config-set")/)/' '|| u == "--config" || u == "--config-set")'
expect_bash "$b" allow 'wt --config /c.toml merge main' "broken copy (no value skip for --config) reads the path as the subcommand"
broken 's/^    remove) deny .*/    remove) ;;/' '^    remove) deny '
expect_bash "$b" allow 'git worktree remove x' "broken copy (removal refusal removed) allows git worktree remove"
expect_bash "$b" allow 'cd /r && wt remove --no-hooks --foreground x' "broken copy (removal refusal removed) allows wt remove"

echo "== EnterWorktree: open everywhere, including where sessions work in place =="
# Until 2026-11-19 an `enter-worktree` subcommand refused the tool wherever the effective
# worktree.bgIsolation was "none". It is retired; a settings file not yet re-applied may still call
# it, and the hook must allow, silently.
CFG="$T/cfg"; mkdir -p "$CFG"; export CLAUDE_CONFIG_DIR="$CFG"   # the user settings file, isolated
printf '{"worktree":{"bgIsolation":"none"}}' > "$CFG/settings.json"
git init -q -b main "$T/inplace"; mkdir -p "$T/inplace/.claude"
printf '{"worktree":{"bgIsolation":"none"}}' > "$T/inplace/.claude/settings.json"
expect_enter() { # <hook> <want> <cwd> <label>
  out=$(run "$1" enter-worktree "$(enter_payload s1 "$3")")
  got=$(decision "$out")
  if [ "$got" = "$2" ] && { [ "$2" = deny ] || [ -z "$out" ]; }; then ok "$4"; else no "$4 (wanted $2, got $got) :: $out"; fi
}
expect_enter "$HOOK" allow "$T/inplace" "bgIsolation none at user and project level: EnterWorktree allowed, nothing printed"
expect_enter "$HOOK" allow "/nonexistent" "no repository at all: allowed"
echo "== EnterWorktree RED: a copy that refuses the tool again is caught =="
broken 's/^  bash | subagent-start) ;;$/  bash | enter-worktree | subagent-start) ;;/; s/^  subagent-start)$/  enter-worktree) deny "refused" ;;\n  subagent-start)/' '^  bash | subagent-start) ;;$'
expect_enter "$b" deny "$T/inplace" "broken copy (refusal restored) denies EnterWorktree, so the allow assertion would fail"

echo "== Bash guard: the add refusal names EnterWorktree, where sessions work in place too =="
bash_payload_at() { jq -cn --arg c "$1" --arg cwd "$2" '{session_id: "s1", hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {command: $c}, cwd: $cwd}'; }
add_reason() { run "$1" bash "$(bash_payload_at 'git worktree add x' "$2")" | jq -r '.hookSpecificOutput.permissionDecisionReason'; }
add_reason "$HOOK" "$T/inplace" | grep -q 'In a session, create one with the EnterWorktree tool and a name, or start a subagent with isolation' \
  && ok "work in place: the add refusal leads a session to the EnterWorktree tool" || no "the add refusal does not lead with EnterWorktree: $(add_reason "$HOOK" "$T/inplace")"
add_reason "$HOOK" "$T/inplace" | grep -q 'EnterWorktree is refused' \
  && no "the add refusal still says EnterWorktree is refused" || ok "and does not say EnterWorktree is refused"
broken 's/In a session, create one with the EnterWorktree tool and a name/In a session, ask/' 'In a session, create one with the EnterWorktree tool and a name'
add_reason "$b" "$T/inplace" | grep -q 'In a session, create one with the EnterWorktree tool and a name, or start a subagent with isolation' \
  && no "broken copy (EnterWorktree route removed) still passes" || ok "RED: a copy without the EnterWorktree route fails the first assertion"

# Measured 2026-11-21 from a sandboxed session: `wt switch --create` in the repository
# the session started in fails at `.git/worktrees` (read-only there) after creating the branch, and
# an entered worktree can be moved onto an existing branch with `git switch`.
echo "== Bash guard: the add refusal says why wt switch --create fails in a session, and how to reach an existing branch =="
add_reason "$HOOK" "$T/inplace" | grep -qF '.git/worktrees is read-only, so it fails after it creates the branch' \
  && ok "the add refusal says wt switch --create fails in the session's own repository" || no "the add refusal does not say why wt switch --create fails in a session: $(add_reason "$HOOK" "$T/inplace")"
broken 's/is read-only, so it fails after it creates the branch/is writable/' 'is read-only, so it fails after it creates the branch'
add_reason "$b" "$T/inplace" | grep -qF '.git/worktrees is read-only, so it fails after it creates the branch' \
  && no "broken copy (sandbox sentence weakened) still passes" || ok "RED: a copy without the sandbox sentence fails that assertion"
add_reason "$HOOK" "$T/inplace" | grep -qF 'enter by name, then run git switch <branch> in the new worktree' \
  && ok "the add refusal says how a session reaches an existing branch" || no "the add refusal does not say how to reach an existing branch: $(add_reason "$HOOK" "$T/inplace")"
broken 's/then run git switch <branch> in/then work in/' 'then run git switch <branch> in'
add_reason "$b" "$T/inplace" | grep -qF 'enter by name, then run git switch <branch> in the new worktree' \
  && no "broken copy (existing-branch route removed) still passes" || ok "RED: a copy without the existing-branch route fails that assertion"
move_reason() { run "$1" bash "$(bash_payload_at 'git worktree move x y' "$2")" | jq -r '.hookSpecificOutput.permissionDecisionReason'; }
move_reason "$HOOK" "$T/inplace" | grep -qF 'the EnterWorktree tool in a session' \
  && ok "the move refusal names the EnterWorktree tool for a session" || no "the move refusal does not name EnterWorktree: $(move_reason "$HOOK" "$T/inplace")"

echo "== the texts the hook shows: read back whole, within 600 characters =="
text_is() { # <label> <want> <got>
  if [ "$2" = "$3" ] && [ "${#3}" -le 600 ]; then ok "$1 (${#3} characters)"; else no "$1: $3"; fi
}
reason_of() { run "$HOOK" bash "$(bash_payload "$1")" | jq -r '.hookSpecificOutput.permissionDecisionReason'; }
text_is "removal" "Refused: a session cannot remove a worktree. The removal is the user's, run in their own terminal. When a removal list is due (skill working-in-worktrees, Removing it), hand the seat you report to the one command worktree-removable <repo> for the user to run: in a sandbox it prints no removal commands. Do not retry in another form." "$(reason_of 'cd /r && wt remove --no-hooks --foreground x')"
text_is "raw add" 'Refused: raw git worktree add. worktrunk (wt) creates worktrees here.

In a session, create one with the EnterWorktree tool and a name, or start a subagent with isolation "worktree". For an existing branch, enter by name, then run git switch <branch> in the new worktree. Do not run wt switch --create in a sandbox where the session started: .git/worktrees is read-only, so it fails after it creates the branch. With ~/.dotlocal/worktree-cap it is refused in every repository; a person runs wt switch --create <branch> --base <base> --no-cd. Never clone twice. git worktree list stays allowed.' "$(reason_of 'git worktree add x')"
text_is "relocate" "Refused: a session cannot move a worktree. wt step relocate is the user's, run in their own terminal. Do not retry in another form." "$(reason_of 'wt step relocate')"
text_is "raw move" 'Refused: raw git worktree move. worktrunk (the wt command) has no move command. Create the new worktree: use the EnterWorktree tool in a session, or wt switch --create <branch> outside the sandbox. Carry the work across by committing it. Removing the old worktree is for the user, in their own terminal. git worktree list stays allowed.' "$(reason_of 'git worktree move x y')"
echo "== SubagentStart warns about commits not on any remote =="
command -v git >/dev/null 2>&1 || { echo "SKIP: git not present"; exit 1; }
R="$T/repo"
git init -q --bare "$T/remote.git"
git init -q -b main "$R"
git -C "$R" -c user.email=t@t -c user.name=t commit -q --allow-empty -m c1
git -C "$R" remote add origin "$T/remote.git"
git -C "$R" push -q -u origin main 2>/dev/null
out=$(run "$HOOK" subagent-start "$(start_payload s9 a1 "$R")")
[ -z "$out" ] && ok "pushed checkout: quiet" || no "warned on a pushed checkout: $out"
git -C "$R" -c user.email=t@t -c user.name=t commit -q --allow-empty -m c2
git -C "$R" -c user.email=t@t -c user.name=t commit -q --allow-empty -m c3
out=$(run "$HOOK" subagent-start "$(start_payload s9 a2 "$R")")
printf '%s' "$out" | jq -r '.systemMessage // empty' | grep -q '2 commit' \
  && ok "two unpushed commits: warns, naming the count" || no "no warning for unpushed commits: $out"
text_is "unpushed text, to the person" "Push before you start a subagent. This checkout has 2 commits on main that no remote has. A subagent in its own worktree starts from the remote base and does not have them." "$(printf '%s' "$out" | jq -r '.systemMessage')"
text_is "unpushed text, to the subagent" "Your parent session's checkout has 2 commits on main that no remote has. If you work in your own worktree, it starts from the remote base and does not have them. If your task needs them, say so in your report. Don't recreate them." "$(printf '%s' "$out" | jq -r '.hookSpecificOutput.additionalContext')"
printf '%s' "$out" | jq -e '.hookSpecificOutput.permissionDecision' >/dev/null 2>&1 \
  && no "the warning must not block" || ok "the warning does not block"
CLAUDE_PROJECT_DIR="$R" run "$HOOK" subagent-start "$(start_payload s9 a3 /nonexistent)" > "$T/o"
grep -q '2 commit' "$T/o" && ok "reads the project dir when the hook's cwd is elsewhere" || no "project dir not used: $(cat "$T/o")"
git -C "$R" checkout -q -b local-only
out=$(run "$HOOK" subagent-start "$(start_payload s9 a4 "$R")")
[ -z "$out" ] && ok "no upstream: quiet" || no "warned with no upstream: $out"
broken 's/^  git -C "\$dir" rev-parse --abbrev-ref --symbolic-full-name .@{u}. >\/dev\/null 2>&1 || return 0$/  :/' "symbolic-full-name '@{u}'"
out=$(run "$b" subagent-start "$(start_payload s9 a5 "$R")")
[ -n "$out" ] && ok "RED: broken copy (upstream check removed) warns with no upstream" || no "broken copy stayed quiet"
git -C "$R" checkout -q main
broken 's/^  \[ "\$ahead" -gt 0 \] 2>\/dev\/null || return 0$/  return 0/' '\[ "\$ahead" -gt 0 \] 2>/dev/null || return 0'
out=$(run "$b" subagent-start "$(start_payload s9 a6 "$R")")
[ -z "$out" ] && ok "RED: broken copy (count check short-circuited) misses the unpushed commits" || no "broken copy still warned"

echo "== Fail open: no jq means the hook does nothing and never errors =="
mkdir -p "$T/nojq"
for t in sh bash cat printf mkdir rm ls dirname basename tr awk sed grep find wc git date; do
  p=$(command -v "$t" 2>/dev/null) && ln -sf "$p" "$T/nojq/$t"
done
ln -sf "$T/bin/wt" "$T/nojq/wt"
out=$(printf '%s' "$(bash_payload 'git worktree add x')" | PATH="$T/nojq" "$HOOK" bash 2>&1); rc=$?
[ "$rc" = 0 ] && [ -z "$out" ] && ok "no jq: exit 0, silent" || no "no jq: rc=$rc out=$out"

printf '\npassed %s, failed %s\n' "$pass" "$fail"
[ "$fail" -eq 0 ] && echo PASS
[ "$fail" -eq 0 ]
