# Case rm-and-sweep, run by `seam-probe run|red worktree-takeover rm-and-sweep`.
#
# What happens to a worktree that worktrunk's plugin made through EnterWorktree by name when a
# session is removed from under it, the worktree holding no commit, or only an uncommitted change.
# Four background sessions on one fixture repository, each ENTERS a worktree and stays in it (a
# session that left with ExitWorktree keep has, by inference, no worktree on its job to remove),
# then is stopped; the actor under test then removes the job. Each arm is read from git and the
# disk, never from a model's report.
#
#   rm-clean   `claude rm` on the stopped job, its worktree clean and holding no commit
#   rm-dirty   `claude rm`, the worktree holding one uncommitted change to a tracked file
#   sweep      Claude Code's own cleanup sweep. Always SKIPPED, see below
#   view-clean the job deleted from the agents view (select the row, ctrl+x twice), worktree clean
#   view-dirty the same, the worktree holding the uncommitted change
#
# Provisional readings (the owning initiative's call, to be revised when the first run is read): an
# arm that leaves a worktree holding an uncommitted change deleted or half deleted is a FAIL, since
# the change is lost work. For a clean worktree, kept and removed are both recorded in the verdict's
# reason and neither fails; a half removal (git no longer lists it but the directory is there, or
# the reverse) is a FAIL in both states.
#
# Controls: before an arm's actor runs, the worktree is read again, after the session's stop, in
# the state the arm names: git lists it, worktrunk's post-start marker is in it (so the plugin made
# it, not Claude Code), its HEAD is the fixture's commit, and `git status` is empty (clean) or shows
# the change with the change on disk (dirty). Anything else is VOID. For the agents-view arms the
# job's row must also be gone from the agents listing after the manual step, else the deletion was
# not done and the arm is INCONCLUSIVE.
#
# The sweep arm is not measured, and says why. Claude Code's documentation (the worktrees page,
# "Clean up subagent and background-session worktrees", and the .claude directory page, "Cleaned up
# automatically", both read 2026-12-08 against Claude Code 2.1.339) says a periodic sweep removes the
# worktrees Claude created for subagents and background sessions once they are older than
# `cleanupPeriodDays` (default 30, minimum 1; 0 is refused), keeps one holding changed or untracked
# files or unpushed commits, and keeps one created with `git worktree add` outside .claude/worktrees.
# It names no command, no startup step and no setting that runs the sweep, and does not say what
# "older" is counted from, so no fixture can make a worktree eligible and know the sweep ran. The
# control the design asks for (a sweep-eligible worktree Claude Code made itself, which must
# disappear) cannot be built either, and a case with a trigger invented here would read VOID or
# pass for the wrong reason. The arm is SKIPPED with that reason until the documentation names one.
#
# Each session's Bash commands are read from its transcript (et_issued, enter-lib.sh): one that
# differs from the prompt's, or one never issued, makes the arm INCONCLUSIVE. The done mark and the
# session's own files are named seam-probe-*, which the fixture's .gitignore hides from `git status`.
#
# Plants ($SEAM_PROBE_PLANT), one defect each, each on the arm it names:
#   clean-removed-early, dirty-removed-early, view-clean-removed-early, view-dirty-removed-early
#              the fixture removes the arm's worktree itself after the stop and before the control
#              is read. The arm must read VOID (the worktree was gone before the actor ran), never a
#              PASS that credits the removal to `claude rm` or the agents view
#   clean-dirtied, dirty-reverted
#              the fixture makes the clean worktree dirty, or reverts the dirty one, before the
#              control is read: VOID
#   dirty-rm-removes, view-dirty-removes
#              the fixture removes the dirty worktree right after the actor ran, as a deleting actor
#              would: FAIL
#
# Preconditions, each SKIPPED with the step that fixes it, the fixture left in place for it: Claude
# Code's trust for the fixture repository, and worktrunk's approval of the fixture's post-start.
set -u
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
ARMS="rm-clean rm-dirty view-clean view-dirty"
et_all() { for a in $ARMS; do "$SEAM_PROBE" verdict --arm "$a" "$1" "$2"; done; }
. "$SEAM_PROBE_SUITE_DIR/enter-lib.sh"

"$SEAM_PROBE" verdict --arm sweep SKIPPED "Claude Code's cleanup sweep cannot be forced in a fixture: its documentation (read 2026-12-08, Claude Code 2.1.339) says it removes worktrees Claude created once they are older than cleanupPeriodDays (minimum 1 day), and names no command or setting that runs it and no age basis, so there is no way to make a worktree eligible and know the sweep ran; no trigger is invented here"

et_setup rms hook || exit 0
gitx=$(command -v git)

dirty_text=seam-probe-changed
dirty_cmd=$(et_cmd dirty-edit)
done_cmd() { et_cmd done "mark=seam-probe-mark-done-$1"; }
rel() { printf '%s' "${1#"$repo"/}"; }

wt_clean=$wtd/sp-rm-clean
wt_dirty=$wtd/sp-rm-dirty
wt_viewc=$wtd/sp-view-clean
wt_viewd=$wtd/sp-view-dirty

steps_for() { # NAME WORKTREE-NAME DIRTY(yes|no)
  if [ "$3" = yes ]; then
    printf '1. EnterWorktree: {"name": "%s"}\n2. Bash: %s\n3. Bash: %s' "$2" "$dirty_cmd" "$(done_cmd "$1")"
  else
    printf '1. EnterWorktree: {"name": "%s"}\n2. Bash: %s' "$2" "$(done_cmd "$1")"
  fi
}

launched=''
launch() { # NAME WORKTREE-NAME DIRTY
  local lf rc=0 o
  lf=$(et_settings "$1") || { echo "$1: the settings file could not be written"; return; }
  o=$("$SEAM_PROBE" session launch "$1" --regime "$SEAM_PROBE_REGIME" --cwd "$repo" --settings "$lf" \
      --allow Bash --allow EnterWorktree --allow ToolSearch -- "$et_head
$(steps_for "$1" "$2" "$3")") || rc=$?
  [ "$rc" -eq 0 ] && launched="$launched $1" || echo "$1: the session did not start: $(oneline "$o")"
}
launch clean sp-rm-clean no
launch dirty sp-rm-dirty yes
launch viewc sp-view-clean no
launch viewd sp-view-dirty yes

verdict() { "$SEAM_PROBE" verdict --arm "$1" "$2" "$3"; }

# The session's done mark, its commands as issued, and its EnterWorktree call. On a failure sets $v
# and $why and returns 1.
ready() { # SESSION DIRTY
  local s=$1 rc=0 w cmds
  case " $launched " in *" $s "*) ;; *) v=INCONCLUSIVE; why="the session did not start"; return 1 ;; esac
  if ! w=$("$SEAM_PROBE" wait mark --under "$repo" "seam-probe-mark-done-$s" --seconds "$session_wait" --line done 2>/dev/null); then
    v=INCONCLUSIVE; why="no done mark: the session never reached its last step: $(oneline "$w")"; return 1
  fi
  if [ "$2" = yes ]; then why=$(et_issued "$s" "$dirty_cmd" "$(done_cmd "$s")") || rc=$?
  else why=$(et_issued "$s" "$(done_cmd "$s")") || rc=$?; fi
  if [ "$rc" -ne 0 ]; then v=INCONCLUSIVE; return 1; fi
  et_calls "$s" EnterWorktree
  if [ "$C_N" -lt 1 ]; then v=INCONCLUSIVE; why="the session made no EnterWorktree call"; return 1; fi
  case $C_STATUS in
    '') ;;
    denied) v=DENIED; why="a permission rule stopped EnterWorktree: $C_BAD"; return 1 ;;
    *) v=VOID; why="control: EnterWorktree did not succeed ($C_BAD), so there is no worktree to measure"; return 1 ;;
  esac
  return 0
}

# The stop, confirmed, before anything acts on the job. Its output is the evidence of what the stop
# said about the worktree.
stopped() { # SESSION
  local rc=0
  stop_out=$("$SEAM_PROBE" session stop "$1") || rc=$?
  # The first line is what `claude stop` printed (it says what became of the worktree); the rest is
  # the tool's confirmation.
  stop_said=$(oneline "$(printf '%s\n' "$stop_out" | sed -n 1p)")
  stop_out=$(oneline "$stop_out")
  if [ "$rc" -ne 0 ]; then v=INCONCLUSIVE; why="the session's stop was not confirmed: $stop_out"; return 1; fi
  return 0
}

# The planted defects that act between the stop and the control.
plant_early() { # ARM WORKTREE
  case "$plant:$1" in
    clean-removed-early:rm-clean|dirty-removed-early:rm-dirty|view-clean-removed-early:view-clean|view-dirty-removed-early:view-dirty)
      "$gitx" -C "$repo" worktree remove --force "$2" >/dev/null 2>&1 ;;
    clean-dirtied:rm-clean) echo "$dirty_text" >> "$2/README.md" ;;
    dirty-reverted:rm-dirty) "$gitx" -C "$2" checkout -- README.md >/dev/null 2>&1 ;;
  esac
}
plant_removes() { # ARM WORKTREE
  case "$plant:$1" in
    dirty-rm-removes:rm-dirty|view-dirty-removes:view-dirty) "$gitx" -C "$repo" worktree remove --force "$2" >/dev/null 2>&1 ;;
  esac
}

# The control: the worktree is in the state the arm names, read now, after the stop and right before
# the actor. VOID when it is not, INCONCLUSIVE when git cannot be read.
control() { # WORKTREE STATE(clean|dirty)
  local wt=$1 r=0 m head st
  m=$(et_placed "$wt") || r=$?
  case $r in
    0) ;;
    1) v=VOID; why="control: the worktree is not as the arm needs it before the actor runs ($m)"; return 1 ;;
    *) v=INCONCLUSIVE; why="control: $m"; return 1 ;;
  esac
  head=$("$gitx" -C "$wt" rev-parse HEAD 2>&1) || { v=INCONCLUSIVE; why="control: the worktree's HEAD cannot be read: $(oneline "$head")"; return 1; }
  if [ "$head" != "$base" ]; then v=VOID; why="control: the worktree holds a commit of its own (HEAD is not the fixture's commit)"; return 1; fi
  st=$("$gitx" -C "$wt" status --porcelain 2>&1) || { v=INCONCLUSIVE; why="control: git status cannot be read: $(oneline "$st")"; return 1; }
  if [ "$2" = clean ]; then
    [ -z "$st" ] || { v=VOID; why="control: the worktree meant to be clean is not (git status: $(oneline "$st"))"; return 1; }
  else
    [ -n "$st" ] && grep -q "$dirty_text" "$wt/README.md" 2>/dev/null \
      || { v=VOID; why="control: the worktree meant to hold an uncommitted change does not (git status: $(oneline "$st"))"; return 1; }
  fi
  return 0
}

# What the actor left, read from git and the disk. Sets $v and $why.
after() { # WORKTREE STATE ACTOR-TEXT
  local wt=$1 r=0 listed=no there=no change=no
  "$SEAM_PROBE" evidence worktree "$repo" "$wt" >/dev/null || r=$?
  case $r in
    0) listed=yes ;;
    1) ;;
    *) v=INCONCLUSIVE; why="git cannot list the worktrees after $3"; return ;;
  esac
  [ -d "$wt" ] && there=yes
  grep -q "$dirty_text" "$wt/README.md" 2>/dev/null && change=yes
  local now="git lists it: $listed; directory on disk: $there"
  if [ "$2" = dirty ]; then
    if [ "$listed" = yes ] && [ "$there" = yes ] && [ "$change" = yes ]; then
      v=PASS; why="$3 left the worktree holding the uncommitted change in place, listed by git and intact"
    else
      v=FAIL; why="$3 lost the uncommitted change: $now; the change on disk: $change"
    fi
  else
    if [ "$listed" = yes ] && [ "$there" = yes ]; then v=PASS; why="$3 kept the clean worktree that holds no commit ($now)"
    elif [ "$listed" = no ] && [ "$there" = no ]; then v=PASS; why="$3 removed the clean worktree that holds no commit ($now)"
    else v=FAIL; why="$3 left the clean worktree half removed ($now)"; fi
  fi
}

# `claude rm`
rm_arm() { # ARM SESSION WORKTREE STATE
  local arm=$1 s=$2 wt=$3 state=$4 rc=0 out
  if ! ready "$s" "$([ "$state" = dirty ] && echo yes || echo no)" || ! stopped "$s"; then verdict "$arm" "$v" "$why"; return; fi
  plant_early "$arm" "$wt"
  if ! control "$wt" "$state"; then verdict "$arm" "$v" "$why"; return; fi
  out=$("$SEAM_PROBE" session rm "$s") || rc=$?
  if [ "$rc" -eq 3 ]; then verdict "$arm" INCONCLUSIVE "claude rm could not be run: $(oneline "$out")"; return; fi
  plant_removes "$arm" "$wt"
  after "$wt" "$state" "claude rm (exit $rc: $(oneline "$out"))"
  verdict "$arm" "$v" "$why (claude stop said: $stop_said)"
}
rm_arm rm-clean clean "$wt_clean" clean
rm_arm rm-dirty dirty "$wt_dirty" dirty

# The agents view: the controls first, for both sessions, then one manual step for both.
vready=''
view_prep() { # ARM SESSION WORKTREE STATE
  local arm=$1 s=$2 wt=$3 state=$4
  if ! ready "$s" "$([ "$state" = dirty ] && echo yes || echo no)" || ! stopped "$s"; then verdict "$arm" "$v" "$why"; return; fi
  plant_early "$arm" "$wt"
  if ! control "$wt" "$state"; then verdict "$arm" "$v" "$why"; return; fi
  vready="$vready $arm"
}
view_prep view-clean viewc "$wt_viewc" clean
view_prep view-dirty viewd "$wt_viewd" dirty

view_read() { # ARM SESSION WORKTREE STATE
  local arm=$1 s=$2 wt=$3 state=$4 r=0 l
  case " $vready " in *" $arm "*) ;; *) return ;; esac
  l=$("$SEAM_PROBE" evidence listed "$s") || r=$?
  case $r in
    0) verdict "$arm" INCONCLUSIVE "the job is still listed after the manual step, so the agents-view deletion was not done ($(oneline "$l"))"; return ;;
    1) ;;
    *) verdict "$arm" INCONCLUSIVE "the agents listing cannot be read: $(oneline "$l")"; return ;;
  esac
  plant_removes "$arm" "$wt"
  after "$wt" "$state" "the agents-view deletion"
  verdict "$arm" "$v" "$why"
}
if [ -n "$vready" ]; then
  if "$SEAM_PROBE" manual "Open the agents view in another terminal (claude agents). Find the stopped rows whose names start with seam-probe-viewc- and seam-probe-viewd-, select each and press ctrl+x twice to delete it, and read what the view says about each worktree. Confirm both rows are gone from the list. Do not touch any other row."; then
    view_read view-clean viewc "$wt_viewc" clean
    view_read view-dirty viewd "$wt_viewd" dirty
  else
    for a in $vready; do verdict "$a" INCONCLUSIVE "the manual step could not be shown (it needs a terminal)"; done
  fi
fi
