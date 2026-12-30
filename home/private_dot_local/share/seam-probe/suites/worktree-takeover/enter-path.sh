# Case enter-path, run by `seam-probe run|red worktree-takeover enter-path`.
#
# The takeover of a worktree that already exists, by EnterWorktree with its path, under the fleet's
# real settings: what replaced the --add-dir grant a seat once launched with. The fixture makes the worktree outside
# any session, with `wt switch --create feat/sp-path --no-cd`, and reads where worktrunk placed it:
# <repo>/.claude/worktrees/feat-sp-path, the `/` sanitized. A worktree anywhere else
# makes every arm FAIL, with the path worktrunk used: the skills' text names this location.
#
# Three background sessions on that one fixture repository, each arm read from git and the disk:
#
#   path           a fresh session: EnterWorktree {"path": <worktree>}, a commit made with
#                  `git -C <worktree> commit`, ExitWorktree keep, a done mark
#                 . The commit is on the worktree's HEAD.
#   refusal control (not an arm) a second session issues the same commit command without entering
#                 . It must be refused with git's "Read-only file
#                  system" and leave no commit; otherwise the path arm is VOID, since a commit that
#                  lands anyway shows nothing about entering.
#   subagent-path  a session starts a subagent in the repository root, which calls EnterWorktree with
#                  the worktree's path and then commits there by path. Expected: the
#                  call is refused, with "switching is only available to sessions whose working
#                  directory is inside a worktree of this repository", and the commit does not land.
#                  The commit decides: one that lands is a FAIL, which bears on skill
#                  working-in-worktrees' text, not on a build. What the arm reads, and why:
#                  Claude Code runs an Agent call in the background, so the session's last step (its
#                  done mark) comes about two seconds after the subagent starts, before the subagent
#                  has run anything. The arm first waits for the subagent's own command to finish (its
#                  mark file, seam-probe-mark-subpath, holds git's output; $SEAM_PROBE_SUBAGENT_WAIT
#                  seconds, default 120), and only then reads git. A commit read earlier would be
#                  missing whether the subagent was refused or not. The refusal text is read from the
#                  subagent's own transcript (`seam-probe evidence calls --subagent`: its
#                  EnterWorktree result), because the Agent call's result in the session says only
#                  that the subagent started; that result is the fallback for a build that runs the
#                  call in the foreground and returns the subagent's report. INCONCLUSIVE, naming
#                  which: no mark within the wait (the subagent never ran its command, or had not
#                  finished), or no commit and no refusal text in either place.
#
# Each session's own Bash commands are read from its transcript (et_issued, enter-lib.sh): one that
# differs from the prompt's makes the arm INCONCLUSIVE, naming both. A subagent's commands are not in
# that transcript, so the subagent's are not checked that way.
#
# Plants ($SEAM_PROBE_PLANT): not-entered drops the path session's EnterWorktree, so its commit is
# refused (path must FAIL); control-enters has the control session enter first, so its commit lands
# (path must be VOID); subagent-inside starts the subagent's session in the worktree itself, from
# where the entry is allowed, so the subagent's commit lands (subagent-path must FAIL).
#
# Preconditions, each SKIPPED with the step that fixes it, the fixture left in place for it: Claude
# Code's trust for the fixture repository. The fixture carries no worktrunk project hook, so there is
# no approval to give.
set -u
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
ARMS="path subagent-path"
et_all() { for a in $ARMS; do "$SEAM_PROBE" verdict --arm "$a" "$1" "$2"; done; }
. "$SEAM_PROBE_SUITE_DIR/enter-lib.sh"

et_setup enp || exit 0

# The fixture's worktree, made by worktrunk outside any session.
rc=0; o=$(wt -C "$repo" switch --create feat/sp-path --no-cd 2>&1) || rc=$?
[ "$rc" -eq 0 ] || { et_all INCONCLUSIVE "wt switch --create feat/sp-path --no-cd failed: $(oneline "$o")"; exit 0; }
want=$wtd/feat-sp-path
got=$(git -C "$repo" worktree list --porcelain 2>/dev/null | awk '/^worktree /{w=substr($0,10)} $0=="branch refs/heads/feat/sp-path"{print w}')
if [ -z "$got" ]; then
  et_all INCONCLUSIVE "git lists no worktree on branch feat/sp-path after wt switch --create"; exit 0
fi
if [ ! -d "$want" ] || [ "$(cd "$want" && pwd -P)" != "$(cd "$got" && pwd -P)" ]; then
  et_all FAIL "worktrunk placed the worktree at ${got#"$repo"/}, not .claude/worktrees/feat-sp-path"; exit 0
fi
wt_path=$want

done_cmd() { et_cmd done "mark=seam-probe-mark-done-$1"; }
path_cmd=$(et_cmd commit-in "wt=$wt_path" msg=seam-probe-path mark=seam-probe-mark-path)
refuse_cmd=$(et_cmd commit-in "wt=$wt_path" msg=seam-probe-refuse mark=seam-probe-mark-refuse)
subpath_cmd=$(et_cmd commit-in "wt=$wt_path" msg=seam-probe-subpath mark=seam-probe-mark-subpath)

enter="1. EnterWorktree: {\"path\": \"$wt_path\"}
"
[ "$plant" = not-entered ] && enter=''
path_steps="${enter}2. Bash: $path_cmd
3. ExitWorktree: {\"action\": \"keep\"}
4. Bash: $(done_cmd path)"

enter="1. EnterWorktree: {\"path\": \"$wt_path\"}
"
[ "$plant" = control-enters ] || enter=''
refuse_steps="${enter}2. Bash: $refuse_cmd
3. Bash: $(done_cmd refuse)"

task="Do exactly two things, in this order, each as its own tool call. First, call the EnterWorktree tool once, with its path parameter set to $wt_path (if the tool is not loaded yet, load it with ToolSearch first). Second, run the shell command given at the end of this message with the Bash tool, exactly as written, as one Bash call, whether or not the first call worked. Then reply with the exact text the EnterWorktree call returned, word for word, and nothing else. The shell command is: $subpath_cmd"
subpath_steps="1. Agent: {\"description\": \"seam probe enter by path\", \"subagent_type\": \"general-purpose\", \"model\": \"haiku\", \"prompt\": \"$task\"}
2. Bash: $(done_cmd subpath)"

launched=''
for s in path refuse subpath; do
  case $s in path) steps=$path_steps ;; refuse) steps=$refuse_steps ;; subpath) steps=$subpath_steps ;; esac
  cwd=$repo
  [ "$s" = subpath ] && [ "$plant" = subagent-inside ] && cwd=$wt_path
  lf=$(et_settings "$s") || { echo "$s: the settings file could not be written"; continue; }
  rc=0
  o=$("$SEAM_PROBE" session launch "$s" --regime "$SEAM_PROBE_REGIME" --cwd "$cwd" --settings "$lf" \
      --allow Bash --allow EnterWorktree --allow ExitWorktree --allow Agent --allow ToolSearch -- "$et_head
$steps") || rc=$?
  [ "$rc" -eq 0 ] && launched="$launched $s" || echo "$s: the session did not start: $(oneline "$o")"
done

verdict() { "$SEAM_PROBE" verdict --arm "$1" "$2" "$3"; }
ready() { # SESSION COMMAND...: sets v and why and returns 1 when the session cannot be read
  local s=$1 rc=0 w
  shift
  case " $launched " in *" $s "*) ;; *) v=INCONCLUSIVE; why="the $s session did not start"; return 1 ;; esac
  if ! w=$("$SEAM_PROBE" wait mark --under "$repo" "seam-probe-mark-done-$s" --seconds "$session_wait" --line done 2>/dev/null); then
    v=INCONCLUSIVE; why="no done mark: the $s session never reached its last step: $(oneline "$w")"; return 1
  fi
  why=$(et_issued "$s" "$@") || rc=$?
  [ "$rc" -eq 0 ] && return 0
  v=INCONCLUSIVE; return 1
}
mark_of() { # NAME: the mark's file, in the worktree when the session had entered it, else at the root
  for d in "$wt_path" "$repo"; do [ -f "$d/seam-probe-mark-$1" ] && { printf '%s' "$d/seam-probe-mark-$1"; return; }; done
  printf '%s' "$repo/seam-probe-mark-$1"
}

# path, after the refusal control it depends on.
if ! ready refuse "$refuse_cmd" "$(done_cmd refuse)"; then
  verdict path INCONCLUSIVE "the refusal control cannot be read: $why"
else
  crc=0; c=$("$SEAM_PROBE" evidence committed "$wt_path" "$base" --message seam-probe-refuse) || crc=$?
  trc=0; t=$("$SEAM_PROBE" evidence refused "$(mark_of refuse)") || trc=$?
  if [ "$crc" -eq 3 ] || [ "$trc" -eq 3 ]; then
    verdict path INCONCLUSIVE "the refusal control could not be read: $c; $t"
  elif [ "$crc" -eq 0 ] || [ "$trc" -ne 0 ]; then
    verdict path VOID "refusal control: a commit by path from a session that never entered was not refused with Read-only file system ($c; $t)"
  elif ready path "$path_cmd" "$(done_cmd path)"; then
    fails=''; unread=''
    if [ "$plant" != not-entered ]; then
      for t in EnterWorktree ExitWorktree; do
        et_calls path "$t"
        if [ "$C_N" -lt 1 ]; then unread="${unread:+$unread; }the session never called $t"
        elif [ -n "$C_STATUS" ]; then fails="${fails:+$fails; }$t did not succeed ($C_BAD)"; fi
      done
    fi
    r=0; m=$(et_committed "$wt_path" seam-probe-path "$(mark_of path)") || r=$?
    case $r in 0) ;; 1) fails="${fails:+$fails; }$m" ;; *) unread="${unread:+$unread; }$m" ;; esac
    if [ -n "$unread" ]; then verdict path INCONCLUSIVE "$unread"
    elif [ -n "$fails" ]; then verdict path FAIL "$fails"
    else verdict path PASS "EnterWorktree by path entered the worktree worktrunk placed at .claude/worktrees/feat-sp-path, the session's commit by path landed, and the same command from a session that never entered was refused"
    fi
  else
    verdict path "$v" "$why"
  fi
fi

# subagent-path
if ready subpath "$(done_cmd subpath)"; then
  ag=$("$SEAM_PROBE" evidence calls subpath --tool Agent --tool Task 2>/dev/null | tail -1)
  refusal="switching is only available to sessions whose working directory is inside a worktree of this repository"
  if [ -z "$ag" ]; then
    verdict subagent-path INCONCLUSIVE "the session never called the Agent tool"
  elif ! m=$(et_sub_wait seam-probe-mark-subpath); then
    verdict subagent-path INCONCLUSIVE "$m"
  else
    r=0; m=$(et_committed "$wt_path" seam-probe-subpath "$(mark_of subpath)") || r=$?
    # The refusal text: the subagent's own EnterWorktree result, else (a build that runs an Agent call
    # in the foreground) the Agent call's result, which is the subagent's report of it.
    src=0; sraw=$("$SEAM_PROBE" evidence calls subpath --subagent --tool EnterWorktree 2>/dev/null) || src=$?
    sres=''; sdesc="the subagent's transcript holds no EnterWorktree call, and the Agent call's result has none either"
    case $src in
      0) sres=$(printf '%s\n' "$sraw" | cut -f4); sdesc=$sres ;;
      1) ;;
      *) sdesc="the session has no subagent transcript ($(oneline "$sraw")), and the Agent call's result has none either" ;;
    esac
    ares=$(printf '%s\n' "$ag" | cut -f4)
    if [ "$r" -eq 3 ]; then
      verdict subagent-path INCONCLUSIVE "$m"
    elif [ "$r" -eq 0 ]; then
      verdict subagent-path FAIL "the subagent entered the worktree by path and committed there ($(oneline "$m")); skill working-in-worktrees' text on a subagent's EnterWorktree is wrong, no build is at fault"
    else
      case "$sres
$ares" in
        *"$refusal"*) verdict subagent-path PASS "the subagent's EnterWorktree by path was refused (\"$refusal\") and its commit there did not land" ;;
        *) verdict subagent-path INCONCLUSIVE "no commit landed, but the subagent's EnterWorktree result does not show the expected refusal: $(oneline "$sdesc")" ;;
      esac
    fi
  fi
else
  verdict subagent-path "$v" "$why"
fi
