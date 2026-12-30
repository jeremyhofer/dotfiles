# Helpers shared by the builtin-worktrees cases, sourced by each case script. A change here retires
# the reds of every case that declares it in `helpers`.
#
# bw_setup NAME    the fixture repository, trusted, with origin/HEAD set (its bare `origin` is the
#                  fixture's own): EnterWorktree's default base is the remote's default
#                  branch (worktree.baseRef "fresh", Claude Code's worktrees page), which a
#                  repository with no remote cannot give. Sets $repo and $base (the branch's commit).
#                  On a precondition it records the verdicts itself and returns 1.
# bw_launch_file ARM SESSION
#                  the session's --settings file; prints its path. Every hook off
#                  (`disableAllHooks`), worktrunk's plugin off, background isolation off (a
#                  background session that starts in a worktree of its own cannot call EnterWorktree
#                  by name, so the setting is pinned rather than left to the machine), the sandbox
#                  on, and in the admin arm `allowUnsandboxedCommands: false`. It also declares the
#                  hooks-off control: a PreToolUse hook on Bash that touches $fx/bw-hook/ARM-SESSION.
# bw_cmd KEY NAME=VALUE...
#                  one declared shell step, its placeholders filled, as the prompt gives it
# bw_controls ARM SESSION
#                  the two controls for one session: prints a reason and returns 1 when either broke
#                  (the arm is then VOID); returns 3 when the outside write cannot be read
#
# Plants ($SEAM_PROBE_PLANT) that act here, on the plain arm only: hooks-on drops
# `disableAllHooks`, so the control hook runs (VOID); sandbox-off sets `sandbox.enabled: false`, so
# the outside write lands (VOID); enter-blocked is not made here: enter-exit.sh puts a file where the worktree would go, so no setting is involved.

sp=$SEAM_PROBE
plant=${SEAM_PROBE_PLANT:-}
fx=${SEAM_PROBE_FIXTURES:-}
# Shell builtins, not a launched tr, cut or sed: these run for every step of every session, and on a
# Mac whose endpoint agent charges each process launch about 14 ms the launches were most of the
# suite's time. Written for bash 3.2, the Mac's /bin/bash.
oneline() { local s=${1//$'\n'/ }; s=${s//$'\t'/ }; printf '%s' "${s:0:300}"; }

bw_setup() {
  command -v git >/dev/null 2>&1 || { bw_all SKIPPED "git is not installed"; return 1; }
  [ -n "$fx" ] || { bw_all INCONCLUSIVE "the run's fixture directory is not set"; return 1; }
  repo=$("$sp" fixture repo "$1") || { bw_all INCONCLUSIVE "the fixture could not be built"; return 1; }
  trc=0; tout=$("$sp" evidence trusted "$repo") || trc=$?
  case $trc in
    0) ;;
    1) "$sp" fixture keep "$repo" >/dev/null
       bw_all SKIPPED "the fixture needs Claude Code's trust (from a plain terminal: cd $(printf %q "$repo") && claude, accept the dialog, /exit); then run the case again"
       return 1 ;;
    *) bw_all INCONCLUSIVE "the trust state cannot be read: $tout"; return 1 ;;
  esac
  # `fixture repo` pushes main to a bare `origin`; fetching and naming its HEAD gives
  # origin/HEAD, the remote default branch a "fresh" base resolves.
  oerr=$( { git -C "$repo" fetch -q origin && git -C "$repo" remote set-head origin -a >/dev/null; } 2>&1) \
    || { bw_all INCONCLUSIVE "the fixture's origin/HEAD could not be set: $(oneline "$oerr")"; return 1; }
  base=$(git -C "$repo" rev-parse HEAD 2>/dev/null) || { bw_all INCONCLUSIVE "the fixture has no commit"; return 1; }
  # Rebuilt each run: a control mark left by an earlier run (a plant run) would VOID this one.
  "$sp" fixture folder bw-hook bw-outside bw-launch \
    || { bw_all INCONCLUSIVE "the run's folders could not be rebuilt"; return 1; }
  return 0
}

bw_launch_file() {
  arm=$1; s=$2
  sb='"enabled":true'
  [ "$arm" = plain ] && [ "$plant" = sandbox-off ] && sb='"enabled":false'
  [ "$arm" = admin ] && sb="$sb,\"allowUnsandboxedCommands\":false"
  hooks_off='"disableAllHooks":true,'
  [ "$arm" = plain ] && [ "$plant" = hooks-on ] && hooks_off=''
  hook="touch $fx/bw-hook/$arm-$s"
  "$sp" fixture settings "$fx/bw-launch/$arm-$s.json" \
    "{$hooks_off\"enabledPlugins\":{\"worktrunk@worktrunk\":false},\"worktree\":{\"bgIsolation\":\"none\"},\"sandbox\":{$sb},\"hooks\":{\"PreToolUse\":[{\"matcher\":\"Bash\",\"hooks\":[{\"type\":\"command\",\"command\":\"$hook\"}]}]}}"
}

bw_cmd() {
  local l
  while IFS= read -r l; do
    case $l in "1. "*) printf '%s\n' "${l#1. }" ;; esac
  done <<EOF
$("$sp" prompt "$@")
EOF
}

bw_controls() {
  arm=$1; s=$2
  if [ -e "$fx/bw-hook/$arm-$s" ]; then
    echo "hooks-off control: the hook in the session's own --settings file ran, so hooks were not off"
    return 1
  fi
  if [ -e "$fx/bw-outside/$arm-$s" ]; then
    echo "sandbox control: the write outside the repository landed, so the sandbox is not refusing here"
    return 1
  fi
  cmd=$(bw_cmd outside "out=$fx/bw-outside/$arm-$s")
  cc=0; c=$("$sp" evidence calls "$arm-$s" --command "$cmd") || cc=$?
  case $cc in
    0) return 0 ;;
    1) echo "sandbox control: the outside write was never issued as written"; return 3 ;;
    *) echo "sandbox control: the transcript cannot be read: $(oneline "$c")"; return 3 ;;
  esac
}
