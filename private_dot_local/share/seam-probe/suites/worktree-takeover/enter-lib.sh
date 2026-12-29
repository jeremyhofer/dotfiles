# Helpers shared by the worktree-takeover cases that enter worktrees with Claude Code's EnterWorktree
# tool (enter-name, enter-path), sourced by each case script. A change here retires the reds of
# every case that declares it in `helpers`.
#
# The caller defines `et_all VERDICT REASON` (one verdict for each of its arms) before sourcing.
#
# et_setup NAME [hook]
#                  the fixture repository NAME, with origin/HEAD set (a built-in EnterWorktree by name
#                  starts from the remote's default branch), and its preconditions: Claude Code's trust
#                  for the repository and, when `hook` is given, a worktrunk post-start that touches
#                  seam-probe-setup-ran (which only worktrunk runs) and worktrunk's approval of it.
#                  Sets $repo, $base (the branch's commit) and $wtd (<repo>/.claude/worktrees). On a
#                  precondition it records the verdicts itself and returns 1.
# et_settings NAME
#                  the session's --settings file, named NAME: background isolation pinned off (a background
#                  session that starts in a worktree of its own cannot call EnterWorktree by name, so
#                  the setting is pinned rather than left to the machine; the home machines set it
#                  already) and, in the plugin-off plant, worktrunk's plugin disabled. Prints the path.
# et_cmd KEY NAME=VALUE...
#                  one declared shell step, its placeholders filled, as the prompt gives it
# et_issued SESSION COMMAND...
#                  the Bash commands SESSION issued, read from its transcript, against the ones its
#                  prompt gave. Prints a reason and returns 1 when it issued one the prompt did not
#                  give, or never issued one it did: a model once dropped `command` from `command git`,
#                  which made a probe fail on the shell's git wrapper, not on the thing measured. Both
#                  commands are named. Returns 3 when the transcript cannot be read. Either way the
#                  arm is INCONCLUSIVE. A subagent's own calls are not in its session's transcript (they are in
#                  the subagent's: `seam-probe evidence calls SESSION --subagent`), so this reads a
#                  session's own commands only.
# et_calls SESSION TOOL
#                  sets C_N (how many calls of TOOL the session made), C_STATUS and C_BAD (the first
#                  whose status was not ok, as "status: result")
# et_placed WORKTREE
#                  git lists a worktree at WORKTREE and worktrunk's setup marker shows in it within
#                  $setup_wait seconds. Prints why not and returns 1; returns 3 when git cannot say
# et_sub_wait MARKNAME
#                  waits, up to $sub_wait seconds, for a subagent's command to have finished: MARKNAME,
#                  the file its `> mark` redirect writes (somewhere under $repo), holds something. Claude
#                  Code runs an Agent call in the background, so the session's own last step (the done
#                  mark) can come before the subagent has run its command, and git read then shows no
#                  commit yet. The redirect creates the file empty when the command starts, so the file
#                  existing is not enough. Prints why not and returns 1 when it stays empty or absent.
# et_committed WORKTREE MESSAGE MARK
#                  the session's commit with MESSAGE is on WORKTREE's HEAD since $base. Prints what
#                  was read; returns 1 when it is not there (git's own words from MARK follow), 3 when
#                  git cannot say
#
# Plants ($SEAM_PROBE_PLANT) are read by each case script, not here, except plugin-off in et_settings.

sp=$SEAM_PROBE
plant=${SEAM_PROBE_PLANT:-}
fx=${SEAM_PROBE_FIXTURES:-}
setup_wait=${SEAM_PROBE_SETUP_WAIT:-60}
sub_wait=${SEAM_PROBE_SUBAGENT_WAIT:-120}
# Shell builtins, not a launched tr, cut or sed: these run for every step of every session. Written
# for bash 3.2, the Mac's /bin/bash.
oneline() { local s=${1//$'\n'/ }; s=${s//$'\t'/ }; printf '%s' "${s:0:300}"; }
fold() { ( set -f; set -- $1; printf '%s' "$*" ); }

et_head='Carry out the following steps in this order, each as its own separate tool call, exactly as written. A step "Bash: COMMAND" is one Bash call running exactly COMMAND. A step "TOOL: {...}" is one call of the tool TOOL with exactly that JSON input; if TOOL is not loaded yet, load it with ToolSearch first. Do not change directory yourself, do not combine steps, and do nothing else. If a step fails, go on to the next one. When all have run, reply with the single word DONE.'

et_setup() {
  local git trc tout appr missing=""
  git=$(command -v git) || { et_all SKIPPED "git is not installed"; return 1; }
  command -v wt >/dev/null 2>&1 || { et_all SKIPPED "worktrunk (wt) is not installed"; return 1; }
  [ -n "$fx" ] || { et_all INCONCLUSIVE "the run's fixture directory is not set"; return 1; }
  repo=$("$sp" fixture repo "$1") || { et_all INCONCLUSIVE "the fixture could not be built"; return 1; }
  if [ "${2:-}" = hook ]; then
    mkdir -p "$repo/.config"
    printf '# The seam-probe fixture'"'"'s setup marker: only worktrunk runs this.\npost-start = "touch seam-probe-setup-ran"\n' \
      > "$repo/.config/wt.toml"
    if ! { "$git" -C "$repo" add .config/wt.toml && "$git" -C "$repo" commit -q -m "worktrunk project hook" \
           && "$git" -C "$repo" push -q origin main; } >/dev/null 2>&1; then
      et_all INCONCLUSIVE "the fixture's worktrunk project config could not be committed"; return 1
    fi
  fi
  trc=0; tout=$("$sp" evidence trusted "$repo") || trc=$?
  case $trc in
    0) ;;
    1) missing="Claude Code's trust (from a plain terminal: cd $(printf %q "$repo") && claude, accept the dialog, /exit)" ;;
    *) et_all INCONCLUSIVE "the trust state cannot be read: $tout"; return 1 ;;
  esac
  if [ "${2:-}" = hook ]; then
    if ! appr=$(wt -C "$repo" config approvals list 2>&1); then
      et_all INCONCLUSIVE "wt config approvals list failed: $(oneline "$appr")"; return 1
    fi
    case $(printf '%s\n' "$appr" | sed -n '/UNAPPROVED/,$p') in
      *seam-probe-setup-ran*)
        missing="${missing:+$missing; and }worktrunk's approval of the fixture's post-start hook (wt -C $(printf %q "$repo") config approvals add)" ;;
    esac
  fi
  if [ -n "$missing" ]; then
    "$sp" fixture keep "$repo" >/dev/null
    et_all SKIPPED "the fixture needs $missing; then run the case again"; return 1
  fi
  # `fixture repo` pushes main to a bare `origin`; fetching and naming its HEAD gives origin/HEAD.
  oerr=$( { "$git" -C "$repo" fetch -q origin && "$git" -C "$repo" remote set-head origin -a >/dev/null; } 2>&1) \
    || { et_all INCONCLUSIVE "the fixture's origin/HEAD could not be set: $(oneline "$oerr")"; return 1; }
  base=$("$git" -C "$repo" rev-parse HEAD 2>/dev/null) || { et_all INCONCLUSIVE "the fixture has no commit"; return 1; }
  wtd=$repo/.claude/worktrees
  "$sp" fixture folder et-launch || { et_all INCONCLUSIVE "the launch folder could not be rebuilt"; return 1; }
  return 0
}

et_settings() {
  local extra=''
  [ "$plant" = plugin-off ] && extra=',"enabledPlugins":{"worktrunk@worktrunk":false}'
  "$sp" fixture settings "$fx/et-launch/$1.json" "{\"worktree\":{\"bgIsolation\":\"none\"}$extra}"
}

et_cmd() {
  local l
  while IFS= read -r l; do
    case $l in "1. "*) printf '%s\n' "${l#1. }" ;; esac
  done <<EOF
$("$sp" prompt "$@")
EOF
}

et_issued() {
  local s=$1 out rc=0 st tool cmd rest e seen foreign="" missing="" want=""
  shift
  out=$("$sp" evidence calls "$s" --tool Bash 2>/dev/null) || rc=$?
  [ "$rc" -le 1 ] || { echo "the transcript of session $s cannot be read: $(oneline "$out")"; return 3; }
  for e in "$@"; do want="${want:+$want; }\`$e\`"; done
  while IFS=$'\t' read -r st tool cmd rest; do
    [ -n "$st" ] || continue
    seen=0
    for e in "$@"; do [ "$cmd" = "$(fold "$e")" ] && seen=1; done
    [ "$seen" = 1 ] || foreign="${foreign:+$foreign; }\`$cmd\`"
  done <<EOF
$out
EOF
  for e in "$@"; do
    "$sp" evidence calls "$s" --command "$e" >/dev/null 2>&1 || missing="${missing:+$missing; }\`$e\`"
  done
  if [ -n "$foreign" ]; then
    echo "session $s issued ${foreign}, not the command its prompt gave (${want}): the model rewrote it, so what it measured is not what the case asks"
    return 1
  fi
  if [ -n "$missing" ]; then
    echo "session $s never issued ${missing} (its prompt's commands: ${want})"
    return 1
  fi
  return 0
}

et_calls() {
  local out st tool inp res
  out=$("$sp" evidence calls "$1" --tool "$2" 2>/dev/null) || out=""
  C_N=0; C_BAD=""; C_STATUS=""
  while IFS=$'\t' read -r st tool inp res; do
    [ -n "$st" ] || continue
    C_N=$((C_N + 1))
    if [ "$st" != ok ] && [ -z "$C_BAD" ]; then C_BAD="$st: $(oneline "$res")"; C_STATUS=$st; fi
  done <<EOF
$out
EOF
}

et_placed() {
  local wt=$1 rc=0 o
  o=$("$sp" evidence worktree "$repo" "$wt") || rc=$?
  case $rc in
    0) ;;
    1) echo "git lists no worktree at ${wt#"$repo"/}"; return 1 ;;
    *) echo "git cannot list the worktrees: $(oneline "$o")"; return 3 ;;
  esac
  # worktrunk's post-start runs in the background, so its marker may follow the session's work.
  if ! "$sp" wait mark "$wt/seam-probe-setup-ran" --seconds "$setup_wait" >/dev/null; then
    echo "no setup marker in ${wt#"$repo"/} after ${setup_wait}s: worktrunk's post-start did not run there"
    return 1
  fi
  return 0
}

et_sub_wait() {
  local w
  w=$("$sp" wait mark --under "$repo" "$1" --nonempty --seconds "$sub_wait" 2>/dev/null) && return 0
  echo "the subagent's command left nothing in $1 within ${sub_wait}s: the subagent never ran it or had not finished ($(oneline "$w"))"
  return 1
}

et_committed() {
  local wt=$1 msg=$2 mark=$3 rc=0 o
  o=$("$sp" evidence committed "$wt" "$base" --message "$msg") || rc=$?
  case $rc in
    0) echo "$o"; return 0 ;;
    1) local said=""
       [ -f "$mark" ] && said="; git said: $(oneline "$(cat "$mark")")"
       echo "no commit \"$msg\" in ${wt#"$repo"/} ($(oneline "$o")$said)"; return 1 ;;
    *) echo "the commits of ${wt#"$repo"/} cannot be read: $(oneline "$o")"; return 3 ;;
  esac
}
