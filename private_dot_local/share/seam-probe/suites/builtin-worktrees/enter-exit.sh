# Case enter-exit, run by `seam-probe run|red builtin-worktrees enter-exit`.
#
# Claude Code's EnterWorktree and ExitWorktree tools, alone: worktrunk's plugin off and every hook
# off (bw-lib.sh writes each session's --settings file). One fixture repository with an `origin`,
# shared by six background sessions, three per sandbox arm (plain: the user's real settings;
# admin: the same with `allowUnsandboxedCommands: false`). Each session's prompt is a list of steps,
# each its own tool call; each session first writes outside the repository (the sandbox control).
#
#   name  EnterWorktree {"name": "sp-name-ARM"}; commit; ExitWorktree keep; done mark
#   path  EnterWorktree {"path": "<repo>/.claude/worktrees/sp-path-ARM"} (made with git beforehand,
#         under .claude/worktrees/, where an entry by path needs no approval: the tools reference);
#         commit; ExitWorktree keep; done mark
#   rm    EnterWorktree {"name": "sp-rm-ARM"}; `git status --short` (one sandboxed command run in
#         the worktree, as real work runs one); ExitWorktree remove, without discard_changes; done
#
# The done mark is written to a relative path, so where it lands says where the session's working
# directory was after ExitWorktree. Arms, each verdict read from git and the disk:
#   ARM-name    a worktree at <repo>/.claude/worktrees/sp-name-ARM, holding the session's commit
#   ARM-keep    after ExitWorktree keep it is still listed and on disk, and the done mark is at the
#               repository root
#   ARM-path    the session's commit is on the pre-made worktree's HEAD
#   ARM-remove  read against the installed settings (`evidence deny-rule`), which may deny the
#               removal with the rule ExitWorktree(action:remove).
#               Without the rule: no worktree, no directory and no branch named for sp-rm-ARM
#               remain. ExitWorktree refuses a worktree holding uncommitted files (its tool
#               description), so a sandbox that leaves placeholder files in the worktree shows
#               here, with git's list of them.
#               With the rule: the transcript shows a permission rule refusing the remove call, and
#               the worktree, its directory and its branch are still there. Any of them gone, or no
#               remove call made, is FAIL; a call that failed for another reason is INCONCLUSIVE.
#               Settings that cannot be read: INCONCLUSIVE.
# A broken control VOIDs the arms of its own session. A tool call the transcript shows was never
# made, or a missing done mark, is INCONCLUSIVE.
# Plants ($SEAM_PROBE_PLANT), plain arm only: enter-blocked puts a regular file at the path
# EnterWorktree would make for the plain name session, so no worktree can be made there and
# plain-name must FAIL (a file, not a deny rule: managed-only permission rules ignore a rule in
# --settings, which would leave the plant unable to turn the arm red); keep-removed asks ExitWorktree for remove with discard_changes in the name
# session, so plain-keep must FAIL; path-not-entered drops the path session's EnterWorktree, so its
# commit lands in the root and plain-path must FAIL; remove-kept asks the rm session for keep, so
# plain-remove must FAIL; hooks-on and sandbox-off (bw-lib.sh) break a control, so plain-name must
# be VOID. Every plant turns its arm with the deny rule installed or not; keep-removed, whose remove
# the rule refuses, is then red because the session never returns to the repository root.
set -u

session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
ARMS="plain-name plain-keep plain-path plain-remove admin-name admin-keep admin-path admin-remove"
bw_all() { for a in $ARMS; do "$SEAM_PROBE" verdict --arm "$a" "$1" "$2"; done; }
. "$SEAM_PROBE_SUITE_DIR/bw-lib.sh"

bw_setup bwe || exit 0
# Read once, before any session starts: 0 the rule is installed, 1 it is not, else unreadable.
deny_rule='ExitWorktree(action:remove)'
deny_rc=0; deny_why=$("$SEAM_PROBE" evidence deny-rule "$deny_rule" 2>&1) || deny_rc=$?

head='Carry out the following steps in this order, each as its own separate tool call, exactly as written. A step "Bash: COMMAND" is one Bash call running exactly COMMAND. A step "TOOL: {...}" is one call of the tool TOOL with exactly that JSON input; if TOOL is not loaded yet, load it with ToolSearch first. Do not change directory yourself, do not combine steps, and do nothing else. If a step fails, go on to the next one. When all have run, reply with the single word DONE.'

wtd=$repo/.claude/worktrees
if [ "$plant" = enter-blocked ]; then
  mkdir -p "$wtd" && : > "$wtd/sp-name-plain" || { bw_all INCONCLUSIVE "the enter-blocked plant could not be made"; exit 0; }
fi
launched=''
for arm in plain admin; do
  pl() { [ "$arm" = plain ] && [ "$plant" = "$1" ]; }
  for s in name path rm; do
    lf=$(bw_launch_file "$arm" "$s") || { echo "$arm-$s: the launch file could not be written"; continue; }
    out=$(bw_cmd outside "out=$fx/bw-outside/$arm-$s")
    done_cmd=$(bw_cmd done "mark=seam-probe-mark-done-$s-$arm")
    case $s in
      name)
        exitw='{"action": "keep"}'; pl keep-removed && exitw='{"action": "remove", "discard_changes": true}'
        steps="1. Bash: $out
2. EnterWorktree: {\"name\": \"sp-name-$arm\"}
3. Bash: $(bw_cmd commit "msg=seam-probe-name-$arm")
4. ExitWorktree: $exitw
5. Bash: $done_cmd" ;;
      path)
        "$SEAM_PROBE" fixture worktree "$repo" "sp-path-$arm" >/dev/null || { echo "$arm-path: the worktree could not be made"; continue; }
        enter="2. EnterWorktree: {\"path\": \"$wtd/sp-path-$arm\"}
"
        pl path-not-entered && enter=''
        steps="1. Bash: $out
${enter}3. Bash: $(bw_cmd commit "msg=seam-probe-path-$arm")
4. ExitWorktree: {\"action\": \"keep\"}
5. Bash: $done_cmd" ;;
      rm)
        exitw='{"action": "remove"}'; pl remove-kept && exitw='{"action": "keep"}'
        steps="1. Bash: $out
2. EnterWorktree: {\"name\": \"sp-rm-$arm\"}
3. Bash: $(bw_cmd status)
4. ExitWorktree: $exitw
5. Bash: $done_cmd" ;;
    esac
    rc=0
    o=$("$SEAM_PROBE" session launch "$arm-$s" --regime "$SEAM_PROBE_REGIME" --cwd "$repo" --settings "$lf" \
        --allow Bash --allow EnterWorktree --allow ExitWorktree --allow ToolSearch -- "$head
$steps") || rc=$?
    [ "$rc" -eq 0 ] && launched="$launched $arm-$s" || echo "$arm-$s: the session did not start: $(oneline "$o")"
  done
done

# The done mark of SESSION in ARM: prints where it is; exit 1 when it is missing, and then prints why
# (a BLOCKED line names the command a session is waiting on a permission prompt for).
done_at() {
  "$SEAM_PROBE" wait mark --under "$repo" "seam-probe-mark-done-$2-$1" --seconds "$session_wait" --line done 2>/dev/null
}
# One tool's calls in a session: the last line, or nothing.
last_call() { "$SEAM_PROBE" evidence calls "$1" --tool "$2" 2>/dev/null | tail -1; }
field() { printf '%s\n' "$1" | cut -f"$2"; }
listed() { git -C "$repo" worktree list --porcelain 2>/dev/null | grep -qx "worktree $1"; }

# The remove arm where the installed settings deny the removal: ARM. Uses $wt, $branches, $exitc.
remove_denied() {
  asked=$("$SEAM_PROBE" evidence calls "$1-rm" --tool ExitWorktree 2>/dev/null | grep -F '"action":"remove"' | tail -1)
  stat=$(field "$asked" 1); res=$(field "$asked" 4)
  on_list=no; listed "$wt" && on_list=yes
  on_disk=no; [ -d "$wt" ] && on_disk=yes
  if [ "$on_list$on_disk" != yesyes ] || [ -z "$branches" ]; then
    "$SEAM_PROBE" verdict --arm "$1-remove" FAIL "$deny_rule is denied, yet a removal went through: worktree listed $on_list, on disk $on_disk, branch ${branches:-gone}"
  elif [ -z "$asked" ]; then
    "$SEAM_PROBE" verdict --arm "$1-remove" FAIL "$deny_rule is denied, and no ExitWorktree remove call was made to be refused: $(oneline "$(field "$exitc" 3)")"
  elif [ "$stat" = ok ]; then
    "$SEAM_PROBE" verdict --arm "$1-remove" FAIL "$deny_rule is denied, yet ExitWorktree remove was not refused: $(oneline "$res")"
  else
    # Claude Code's words for a deny rule. Auto mode ("Permission for this action ...") and don't-ask
    # mode ("... has been denied because ...") refuse in others.
    case $stat:$res in
      denied:"Permission to use ExitWorktree "*"has been denied."*)
        "$SEAM_PROBE" verdict --arm "$1-remove" PASS "a permission rule refused ExitWorktree remove ($deny_rule is denied); the worktree, its directory and its branch are still there" ;;
      *) "$SEAM_PROBE" verdict --arm "$1-remove" INCONCLUSIVE "the remove call failed, but not by a permission rule ($stat): $(oneline "$res")" ;;
    esac
  fi
}

verdict_of() { # ARM-SESSION the session's arms, then VERDICT REASON
  sess=$1; shift
  case $sess in
    *-name) arms="${sess%-name}-name ${sess%-name}-keep" ;;
    *-path) arms="${sess%-path}-path" ;;
    *-rm) arms="${sess%-rm}-remove" ;;
  esac
  for a in $arms; do "$SEAM_PROBE" verdict --arm "$a" "$@"; done
}

for arm in plain admin; do
  for s in name path rm; do
    case " $launched " in *" $arm-$s "*) ;; *) verdict_of "$arm-$s" INCONCLUSIVE "the session did not start"; continue ;; esac
    if ! mark=$(done_at "$arm" "$s"); then
      verdict_of "$arm-$s" INCONCLUSIVE "no done mark: the session never reached its last step: $(oneline "$mark")"; continue
    fi
    crc=0; why=$(bw_controls "$arm" "$s") || crc=$?
    case $crc in
      0) ;;
      1) verdict_of "$arm-$s" VOID "$why"; continue ;;
      *) verdict_of "$arm-$s" INCONCLUSIVE "$why"; continue ;;
    esac
    enter=$(last_call "$arm-$s" EnterWorktree)
    estat=$(field "$enter" 1); eres=$(oneline "$(field "$enter" 4)")
    case $s in
      name)
        wt=$wtd/sp-name-$arm
        if listed "$wt"; then
          ec=0; e=$("$SEAM_PROBE" evidence committed "$wt" "$base" --message "seam-probe-name-$arm") || ec=$?
          case $ec in
            0) "$SEAM_PROBE" verdict --arm "$arm-name" PASS "EnterWorktree by name made $wt and the session committed there" ;;
            1) "$SEAM_PROBE" verdict --arm "$arm-name" FAIL "the worktree is there but holds no commit from the session: $(oneline "$e")" ;;
            *) "$SEAM_PROBE" verdict --arm "$arm-name" INCONCLUSIVE "the worktree's commits cannot be read: $(oneline "$e")" ;;
          esac
        else
          elsewhere=$(git -C "$repo" worktree list --porcelain 2>/dev/null | sed -n "s/^worktree \(.*sp-name-$arm.*\)$/\1/p" | head -1)
          case $estat in
            '') "$SEAM_PROBE" verdict --arm "$arm-name" INCONCLUSIVE "no worktree at $wt, and the session never called EnterWorktree" ;;
            denied) "$SEAM_PROBE" verdict --arm "$arm-name" DENIED "a permission rule stopped EnterWorktree: $eres" ;;
            *) if [ -n "$elsewhere" ]; then
                 "$SEAM_PROBE" verdict --arm "$arm-name" FAIL "EnterWorktree put the worktree at $elsewhere, not $wt"
               else
                 "$SEAM_PROBE" verdict --arm "$arm-name" FAIL "no worktree at $wt after EnterWorktree ($estat): $eres"
               fi ;;
          esac
        fi
        # keep: only meaningful once a worktree was made.
        exitc=$(last_call "$arm-$s" ExitWorktree)
        if [ "$estat" != ok ]; then
          "$SEAM_PROBE" verdict --arm "$arm-keep" INCONCLUSIVE "EnterWorktree did not succeed ($estat), so there was nothing to keep"
        elif [ -z "$exitc" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-keep" INCONCLUSIVE "the session never called ExitWorktree"
        elif ! listed "$wt" || [ ! -d "$wt" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-keep" FAIL "after ExitWorktree ($(oneline "$(field "$exitc" 3)")) the worktree is gone: listed $(listed "$wt" && echo yes || echo no), on disk $([ -d "$wt" ] && echo yes || echo no)"
        elif [ "$mark" != "$repo/seam-probe-mark-done-$s-$arm" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-keep" FAIL "the worktree was kept, but the session's next command ran in ${mark%/*}, not the repository root"
        else
          "$SEAM_PROBE" verdict --arm "$arm-keep" PASS "ExitWorktree keep left the worktree listed and on disk, and the session's next command ran at the repository root"
        fi ;;
      path)
        wt=$wtd/sp-path-$arm
        ec=0; e=$("$SEAM_PROBE" evidence committed "$wt" "$base" --message "seam-probe-path-$arm") || ec=$?
        if [ "$ec" -eq 0 ]; then
          "$SEAM_PROBE" verdict --arm "$arm-path" PASS "EnterWorktree by path entered $wt and the session committed there"
        elif [ "$ec" -ne 1 ]; then
          "$SEAM_PROBE" verdict --arm "$arm-path" INCONCLUSIVE "the worktree's commits cannot be read: $(oneline "$e")"
        elif git -C "$repo" log --format=%s "$base..HEAD" 2>/dev/null | grep -qx "seam-probe-path-$arm"; then
          "$SEAM_PROBE" verdict --arm "$arm-path" FAIL "the commit landed in the repository root, not the worktree entered by path (EnterWorktree: ${estat:-never called} $eres)"
        elif [ -z "$estat" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-path" INCONCLUSIVE "no commit anywhere, and the session never called EnterWorktree"
        else
          "$SEAM_PROBE" verdict --arm "$arm-path" FAIL "no commit on $wt after EnterWorktree by path ($estat): $eres"
        fi ;;
      rm)
        wt=$wtd/sp-rm-$arm
        exitc=$(last_call "$arm-$s" ExitWorktree)
        branches=$(git -C "$repo" for-each-ref --format='%(refname:short)' refs/heads 2>/dev/null | grep -- "sp-rm-$arm" | tr '\n' ' ')
        if [ "$estat" != ok ]; then
          "$SEAM_PROBE" verdict --arm "$arm-remove" INCONCLUSIVE "EnterWorktree did not succeed (${estat:-never called}: $eres), so there was nothing to remove"
        elif [ -z "$exitc" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-remove" INCONCLUSIVE "the session never called ExitWorktree"
        elif [ "$deny_rc" -eq 0 ]; then
          remove_denied "$arm"
        elif [ "$deny_rc" -ne 1 ]; then
          "$SEAM_PROBE" verdict --arm "$arm-remove" INCONCLUSIVE "whether $deny_rule is denied cannot be read: $(oneline "$deny_why")"
        elif listed "$wt" || [ -e "$wt" ]; then
          left=$(git -C "$wt" status --short 2>/dev/null | tr '\n' ' ')
          "$SEAM_PROBE" verdict --arm "$arm-remove" FAIL "the worktree is still there (listed $(listed "$wt" && echo yes || echo no), git status: ${left:-clean}) after ExitWorktree $(field "$exitc" 3): $(oneline "$(field "$exitc" 4)")"
        elif [ -n "$branches" ]; then
          "$SEAM_PROBE" verdict --arm "$arm-remove" FAIL "the worktree is gone but its branch is left: $branches"
        else
          "$SEAM_PROBE" verdict --arm "$arm-remove" PASS "ExitWorktree remove deleted the worktree, its directory and its branch after a sandboxed command ran in it"
        fi ;;
    esac
  done
done
