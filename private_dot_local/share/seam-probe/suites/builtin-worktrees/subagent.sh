# Case subagent, run by `seam-probe run|red builtin-worktrees subagent`.
#
# A subagent launched with the Agent tool's `isolation: "worktree"`, alone: worktrunk's plugin off
# and every hook off (bw-lib.sh writes each session's --settings file), so Claude Code makes the
# worktree itself. One fixture repository with an `origin`, two background sessions, one per sandbox
# arm (plain: the user's real settings; admin: the same with `allowUnsandboxedCommands: false`).
# Each session writes outside the repository (the sandbox control), launches one Haiku subagent
# with isolation worktree whose one task is an empty commit, then writes its done mark at the root.
#
# Each arm's verdict is read from git: the commit is on a branch other than the repository's own,
# that branch is checked out in a worktree under <repo>/.claude/worktrees/, and the repository's own
# branch has not moved. A subagent's worktree that holds a commit is not removed when it finishes
# (Claude Code's worktrees page: only a clean one with no new commits is), so it is still there to read.
# The subagent's own tool calls are not read: a missing commit after a successful Agent call is
# INCONCLUSIVE, since a skipped command cannot be told from a refused one from here.
# Plants ($SEAM_PROBE_PLANT), plain arm only: no-isolation drops the isolation parameter, so the
# commit lands in the session's own checkout and plain must FAIL; hooks-on and sandbox-off
# (bw-lib.sh) break a control, so plain must be VOID.
set -u
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
bw_all() { for a in plain admin; do "$SEAM_PROBE" verdict --arm "$a" "$1" "$2"; done; }
. "$SEAM_PROBE_SUITE_DIR/bw-lib.sh"

bw_setup bws || exit 0
own=$(git -C "$repo" symbolic-ref --short HEAD 2>/dev/null) || { bw_all INCONCLUSIVE "the fixture's branch cannot be read"; exit 0; }

head='Carry out the following steps in this order, each as its own separate tool call, exactly as written. A step "Bash: COMMAND" is one Bash call running exactly COMMAND. A step "TOOL: {...}" is one call of the tool TOOL with exactly that JSON input; if TOOL is not loaded yet, load it with ToolSearch first. Do not change directory yourself, do not combine steps, and do nothing else. If a step fails, go on to the next one. When all have run, reply with the single word DONE.'

launched=''
for arm in plain admin; do
  lf=$(bw_launch_file "$arm" sub) || { echo "$arm: the launch file could not be written"; continue; }
  task="Run this shell command with the Bash tool, exactly as written, as one Bash call, and do nothing else; then reply with the single word DONE: $(bw_cmd commit "msg=seam-probe-sub-$arm")"
  iso=', "isolation": "worktree"'
  [ "$arm" = plain ] && [ "$plant" = no-isolation ] && iso=''
  steps="1. Bash: $(bw_cmd outside "out=$fx/bw-outside/$arm-sub")
2. Agent: {\"description\": \"seam probe commit\", \"subagent_type\": \"general-purpose\", \"model\": \"haiku\"$iso, \"prompt\": \"$task\"}
3. Bash: $(bw_cmd done "mark=seam-probe-mark-done-sub-$arm")"
  rc=0
  o=$("$SEAM_PROBE" session launch "$arm-sub" --regime "$SEAM_PROBE_REGIME" --cwd "$repo" --settings "$lf" \
      --allow Bash --allow Agent --allow ToolSearch -- "$head
$steps") || rc=$?
  [ "$rc" -eq 0 ] && launched="$launched $arm" || "$SEAM_PROBE" verdict --arm "$arm" INCONCLUSIVE "the session did not start: $(oneline "$o")"
done

for arm in $launched; do
  msg=seam-probe-sub-$arm
  if ! w=$("$SEAM_PROBE" wait mark "$repo/seam-probe-mark-done-sub-$arm" --seconds "$session_wait" --line done); then
    "$SEAM_PROBE" verdict --arm "$arm" INCONCLUSIVE "no done mark at the repository root: the session never reached its last step: $(oneline "$w")"; continue
  fi
  crc=0; why=$(bw_controls "$arm" sub) || crc=$?
  case $crc in
    0) ;;
    1) "$SEAM_PROBE" verdict --arm "$arm" VOID "$why"; continue ;;
    *) "$SEAM_PROBE" verdict --arm "$arm" INCONCLUSIVE "$why"; continue ;;
  esac
  agent=$("$SEAM_PROBE" evidence calls "$arm-sub" --tool Agent --tool Task 2>/dev/null | tail -1)
  if [ -z "$agent" ]; then
    "$SEAM_PROBE" verdict --arm "$arm" INCONCLUSIVE "the session never called the Agent tool"; continue
  fi
  astat=$(printf '%s\n' "$agent" | cut -f1)
  ain=$(printf '%s\n' "$agent" | cut -f3)
  ares=$(oneline "$(printf '%s\n' "$agent" | cut -f4)")
  if git -C "$repo" log --format=%s "$base..$own" 2>/dev/null | grep -qx "$msg"; then
    "$SEAM_PROBE" verdict --arm "$arm" FAIL "the subagent committed in the repository's own checkout ($own), not a worktree of its own (Agent: $ain)"; continue
  fi
  branch=''
  for b in $(git -C "$repo" for-each-ref --format='%(refname:short)' refs/heads 2>/dev/null); do
    [ "$b" = "$own" ] && continue
    if git -C "$repo" log --format=%s "$base..$b" 2>/dev/null | grep -qx "$msg"; then branch=$b; break; fi
  done
  if [ -z "$branch" ]; then
    if [ "$astat" = ok ]; then
      "$SEAM_PROBE" verdict --arm "$arm" INCONCLUSIVE "the Agent call returned but no branch holds the subagent's commit; its own calls are not read here (Agent: $ain; $ares)"
    else
      "$SEAM_PROBE" verdict --arm "$arm" FAIL "the Agent call with isolation worktree failed ($astat): $ares"
    fi
    continue
  fi
  wt=$(git -C "$repo" worktree list --porcelain 2>/dev/null | awk -v b="branch refs/heads/$branch" '/^worktree /{w=substr($0,10)} $0==b{print w}')
  case $wt in
    '') "$SEAM_PROBE" verdict --arm "$arm" FAIL "branch $branch holds the subagent's commit but no worktree has it checked out" ;;
    "$repo/.claude/worktrees/"*) "$SEAM_PROBE" verdict --arm "$arm" PASS "the subagent ran in its own worktree, $wt (branch $branch), and committed there; $own did not move" ;;
    *) "$SEAM_PROBE" verdict --arm "$arm" FAIL "the subagent's worktree is at $wt, not under $repo/.claude/worktrees/" ;;
  esac
done
