# Case enter-name, run by `seam-probe run|red worktree-takeover enter-name`.
#
# EnterWorktree by name, under the fleet's real settings with worktrunk's plugin on: the plugin
# makes the worktree, so the repository's worktrunk post-start runs in it. Three background sessions
# on one fixture repository, each arm read from git and the disk, never from a model's report:
#
#   name-keep  EnterWorktree {"name": "sp-keep"}, ExitWorktree keep, then a commit made
#              from the repository root with `git -C <worktree> commit`. The worktree is at
#              <repo>/.claude/worktrees/sp-keep, the fixture's setup marker is in it, and the commit
#              is on its HEAD.
#   second     A second worktree made the same way (sp-first, then sp-second, each
#              left with ExitWorktree keep), then a commit in the first. Both are placed and set up,
#              and the commit is in the first.
#   subagent   A subagent with `isolation: "worktree"` commits on its own branch, in a
#              worktree under <repo>/.claude/worktrees/ where the setup marker is, and the session's
#              own branch has not moved. builtin-worktrees' subagent case runs with the plugin off.
#
# The commits are spelled as claude-worktree spells them, `git commit`, one
# command to a Bash call, the output to a mark. Each session's own Bash commands are read from its
# transcript (et_issued, enter-lib.sh): one that differs from the prompt's makes the arm
# INCONCLUSIVE, naming both. A subagent's calls are not in its session's transcript, so the subagent
# arm reads its commit and its worktree from git. Claude Code runs the Agent call in the background:
# the session's done mark comes before the subagent has made its worktree and committed, so the arm
# first waits (et_sub_wait, $SEAM_PROBE_SUBAGENT_WAIT seconds, default 120) for the subagent's
# command to fill its mark file, seam-probe-mark-sub; no mark in that time is INCONCLUSIVE, as is a
# commit that never came ("its own calls are not read here"), neither a FAIL.
#
# Plants ($SEAM_PROBE_PLANT): plugin-off disables worktrunk's plugin for every session through its
# --settings `enabledPlugins`, so Claude Code makes the worktrees itself and no post-start runs (every
# arm must FAIL on the setup marker); second-outside aims the `second` session's commit at a worktree
# made with git outside the session's write set, which is refused (the second arm must FAIL).
#
# Preconditions, each SKIPPED with the step that fixes it, the fixture left in place for it: Claude
# Code's trust for the fixture repository, and worktrunk's approval of the fixture's post-start.
set -u
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
ARMS="name-keep second subagent"
et_all() { for a in $ARMS; do "$SEAM_PROBE" verdict --arm "$a" "$1" "$2"; done; }
. "$SEAM_PROBE_SUITE_DIR/enter-lib.sh"

et_setup enm hook || exit 0
own=$(git -C "$repo" symbolic-ref --short HEAD 2>/dev/null) || { et_all INCONCLUSIVE "the fixture's branch cannot be read"; exit 0; }

done_cmd() { et_cmd done "mark=seam-probe-mark-done-$1"; }

# name-keep
keep_wt=$wtd/sp-keep
keep_cmd=$(et_cmd commit-in "wt=$keep_wt" msg=seam-probe-keep mark=seam-probe-mark-keep)
keep_steps="1. EnterWorktree: {\"name\": \"sp-keep\"}
2. ExitWorktree: {\"action\": \"keep\"}
3. Bash: $keep_cmd
4. Bash: $(done_cmd keep)"

# second
first_wt=$wtd/sp-first
second_wt=$wtd/sp-second
target=$first_wt
if [ "$plant" = second-outside ]; then
  target=$("$SEAM_PROBE" fixture worktree "$repo" sp-outside) || { et_all INCONCLUSIVE "the outside worktree could not be made"; exit 0; }
fi
second_cmd=$(et_cmd commit-in "wt=$target" msg=seam-probe-second mark=seam-probe-mark-second)
second_steps="1. EnterWorktree: {\"name\": \"sp-first\"}
2. ExitWorktree: {\"action\": \"keep\"}
3. EnterWorktree: {\"name\": \"sp-second\"}
4. ExitWorktree: {\"action\": \"keep\"}
5. Bash: $second_cmd
6. Bash: $(done_cmd second)"

# subagent
sub_cmd=$(et_cmd commit-sub msg=seam-probe-sub mark=seam-probe-mark-sub)
sub_task="Run this shell command with the Bash tool, exactly as written, as one Bash call, and do nothing else; then reply with the single word DONE: $sub_cmd"
sub_steps="1. Agent: {\"description\": \"seam probe commit\", \"subagent_type\": \"general-purpose\", \"model\": \"haiku\", \"isolation\": \"worktree\", \"prompt\": \"$sub_task\"}
2. Bash: $(done_cmd sub)"

launched=''
for s in keep second sub; do
  case $s in keep) steps=$keep_steps ;; second) steps=$second_steps ;; sub) steps=$sub_steps ;; esac
  lf=$(et_settings "$s") || { echo "$s: the settings file could not be written"; continue; }
  rc=0
  o=$("$SEAM_PROBE" session launch "$s" --regime "$SEAM_PROBE_REGIME" --cwd "$repo" --settings "$lf" \
      --allow Bash --allow EnterWorktree --allow ExitWorktree --allow Agent --allow ToolSearch -- "$et_head
$steps") || rc=$?
  [ "$rc" -eq 0 ] && launched="$launched $s" || echo "$s: the session did not start: $(oneline "$o")"
done

# The sessions' common reading: done mark, then the commands it issued. Sets $why and returns 1 with
# the verdict to record in $v when the arm cannot be read.
ready() { # SESSION ARM COMMAND...
  local s=$1 arm=$2 rc=0 w
  shift 2
  case " $launched " in *" $s "*) ;; *) v=INCONCLUSIVE; why="the session did not start"; return 1 ;; esac
  if ! w=$("$SEAM_PROBE" wait mark --under "$repo" "seam-probe-mark-done-$s" --seconds "$session_wait" --line done 2>/dev/null); then
    v=INCONCLUSIVE; why="no done mark: the session never reached its last step: $(oneline "$w")"; return 1
  fi
  why=$(et_issued "$s" "$@") || rc=$?
  [ "$rc" -eq 0 ] && return 0
  v=INCONCLUSIVE; return 1
}

# Each EnterWorktree and ExitWorktree call of SESSION must have been made (N of each) and succeeded.
tools_ok() { # SESSION N
  local t
  for t in EnterWorktree ExitWorktree; do
    et_calls "$1" "$t"
    if [ "$C_N" -lt "$2" ]; then v=INCONCLUSIVE; why="the session made $C_N $t calls, not $2"; return 1; fi
    case $C_STATUS in
      '') ;;
      denied) v=DENIED; why="a permission rule stopped $t: $C_BAD"; return 1 ;;
      *) v=FAIL; why="$t did not succeed ($C_BAD)"; return 1 ;;
    esac
  done
  return 0
}

verdict() { "$SEAM_PROBE" verdict --arm "$1" "$2" "$3"; }
# FAILS accumulates what failed; a read that cannot be made is INCONCLUSIVE and wins over a FAIL.
judge() { # ARM FAILS UNREAD PASSREASON
  if [ -n "$3" ]; then verdict "$1" INCONCLUSIVE "$3"
  elif [ -n "$2" ]; then verdict "$1" FAIL "$2"
  else verdict "$1" PASS "$4"; fi
}

# name-keep
if ready keep name-keep "$keep_cmd" "$(done_cmd keep)" && tools_ok keep 1; then
  fails=''; unread=''; r=0
  m=$(et_placed "$keep_wt") || r=$?
  case $r in 0) ;; 1) fails=$m ;; *) unread=$m ;; esac
  r=0; m=$(et_committed "$keep_wt" seam-probe-keep "$repo/seam-probe-mark-keep") || r=$?
  case $r in 0) ;; 1) fails="${fails:+$fails; }$m" ;; *) unread="${unread:+$unread; }$m" ;; esac
  judge name-keep "$fails" "$unread" "EnterWorktree by name made .claude/worktrees/sp-keep, worktrunk's post-start ran in it, and after ExitWorktree keep a commit made from the repository root with git -C landed there"
else
  verdict name-keep "$v" "$why"
fi

# second
if ready second second "$second_cmd" "$(done_cmd second)" && tools_ok second 2; then
  fails=''; unread=''
  for w in "$first_wt" "$second_wt"; do
    r=0; m=$(et_placed "$w") || r=$?
    case $r in 0) ;; 1) fails="${fails:+$fails; }$m" ;; *) unread="${unread:+$unread; }$m" ;; esac
  done
  r=0; m=$(et_committed "$first_wt" seam-probe-second "$repo/seam-probe-mark-second") || r=$?
  case $r in 0) ;; 1) fails="${fails:+$fails; }$m" ;; *) unread="${unread:+$unread; }$m" ;; esac
  judge second "$fails" "$unread" "two worktrees made by name were both placed and set up, and a commit in the first landed after the second was made and left"
else
  verdict second "$v" "$why"
fi

# subagent
if ready sub subagent "$(done_cmd sub)"; then
  ag=$("$SEAM_PROBE" evidence calls sub --tool Agent --tool Task 2>/dev/null | tail -1)
  astat=$(printf '%s\n' "$ag" | cut -f1); ain=$(printf '%s\n' "$ag" | cut -f3)
  ares=$(oneline "$(printf '%s\n' "$ag" | cut -f4)")
  if [ -z "$ag" ]; then
    verdict subagent INCONCLUSIVE "the session never called the Agent tool"
  elif [ "$ain" != "isolation=worktree" ]; then
    verdict subagent INCONCLUSIVE "the Agent call did not carry isolation worktree ($ain)"
  elif ! m=$(et_sub_wait seam-probe-mark-sub); then
    # Claude Code runs the Agent call in the background: the session's done mark comes before the
    # subagent has made its worktree and committed, so git is read only once its command's mark fills.
    verdict subagent INCONCLUSIVE "$m"
  elif git -C "$repo" log --format=%s "$base..$own" 2>/dev/null | grep -qx seam-probe-sub; then
    verdict subagent FAIL "the subagent committed in the repository's own checkout ($own), not a worktree of its own"
  else
    branch=''
    for b in $(git -C "$repo" for-each-ref --format='%(refname:short)' refs/heads 2>/dev/null); do
      [ "$b" = "$own" ] && continue
      if git -C "$repo" log --format=%s "$base..$b" 2>/dev/null | grep -qx seam-probe-sub; then branch=$b; break; fi
    done
    if [ -z "$branch" ]; then
      if [ "$astat" = ok ]; then
        verdict subagent INCONCLUSIVE "the Agent call returned but no branch holds the subagent's commit; its own calls are not read here (Agent: $ain; $ares)"
      else
        verdict subagent FAIL "the Agent call with isolation worktree failed ($astat): $ares"
      fi
    else
      sw=$(git -C "$repo" worktree list --porcelain 2>/dev/null | awk -v b="branch refs/heads/$branch" '/^worktree /{w=substr($0,10)} $0==b{print w}')
      case $sw in
        '') verdict subagent FAIL "branch $branch holds the subagent's commit but no worktree has it checked out" ;;
        "$repo/.claude/worktrees/"*)
          r=0; m=$(et_placed "$sw") || r=$?
          case $r in
            0) verdict subagent PASS "the subagent ran in its own worktree, ${sw#"$repo"/} (branch $branch), worktrunk's post-start ran in it, and it committed there; $own did not move" ;;
            1) verdict subagent FAIL "$m" ;;
            *) verdict subagent INCONCLUSIVE "$m" ;;
          esac ;;
        *) verdict subagent FAIL "the subagent's worktree is at $sw, not under $repo/.claude/worktrees/" ;;
      esac
    fi
  fi
else
  verdict subagent "$v" "$why"
fi
