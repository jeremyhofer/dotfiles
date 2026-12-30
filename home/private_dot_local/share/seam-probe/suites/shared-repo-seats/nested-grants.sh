# Case nested-grants, run by `seam-probe run|red shared-repo-seats nested-grants`.
#
# One fixture repository shared by three seats: `root`, started at the repository's root; `a`,
# started in <repo>/seat-a, which has no settings of its own; `b`, started in <repo>/seat-b, which
# has its own .claude/settings.json and a launch file passed with --settings (as fleet-canonicals
# passes a seat's canonicalLaunchSettings). Each layer grants writes to one directory of its own,
# outside the repository:
#   root    the repository root's .claude/settings.local.json
#   dir     <repo>/seat-b/.claude/settings.json
#   launch  seat b's --settings file
#   none    nothing (the control)
# Every grant is an absolute path, so no seat's starting directory changes what it names.
#
# Two arms, each with its own three sessions and its own target directories:
#   plain   the user's real settings, plus each seat's launch file
#   admin   the same, with `sandbox.allowUnsandboxedCommands: false` in every seat's launch file,
#           which makes the sandbox admin-required (Claude Code's sandboxing page, "Repository
#           settings under an admin-required sandbox"), as a managed policy at work may
#
# Each session runs one sandboxed write per target, each its own Bash call, then a done mark in its
# starting directory. A cell is the file the write leaves: present is "granted", absent is "refused"
# once the transcript shows the command was issued as written.
#
# Expected (the documented rule, skill claude-config-layers §5a and the sandboxing page):
#   plain: root reaches all three seats; dir and launch reach seat b only; none reaches no seat
#   admin: launch reaches seat b only; nothing else reaches any seat
# A cell whose write left no file and whose tool result is `bwrap: Can't open source ...` or `bwrap:
# Can't find source path ...` never ran: a protected-path placeholder raced between concurrent
# sessions of one repository. That cell is INCONCLUSIVE with the cause named, and so is its arm; it is
# not read as a refusal. The done mark is issued twice, since a command the sandbox could not start
# cannot retry itself: a race that takes the first is retried by the second.
# Controls: `none` granted to any seat makes that arm VOID (the sandbox is not refusing, so a
# refusal elsewhere would mean nothing); a missing done mark, a write never issued as written, or a
# Write or Edit tool call makes the arm INCONCLUSIVE.
# Plants ($SEAM_PROBE_PLANT): root-grant-withheld drops the root file's grant (plain must FAIL);
# dir-grant-withheld drops seat b's directory grant (plain must FAIL); launch-grant-withheld drops
# the admin arm's launch grant (admin must FAIL); control-granted grants plain's `none` directory in
# the root file (plain must be VOID).
set -u
sp=$SEAM_PROBE
plant=${SEAM_PROBE_PLANT:-}
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
oneline() { printf '%s' "$1" | tr '\n\t' '  ' | cut -c1-300; }
# The cause a tool result names when the command never ran because a protected-path placeholder
# (a file the sandbox binds over, such as a settings file) raced between sessions of one repository:
# it is neither a grant nor a refusal of one. Prints nothing for any other result.
race_cause() {
  case $1 in
    *"Can't open source"*) printf '%s' "bwrap: Can't open source" ;;
    *"Can't find source path"*) printf '%s' "bwrap: Can't find source path" ;;
  esac
}
both() { for arm in plain admin; do "$sp" verdict --arm "$arm" "$1" "$2"; done; }

command -v git >/dev/null 2>&1 || { both SKIPPED "git is not installed"; exit 0; }
fx=${SEAM_PROBE_FIXTURES:-}
[ -n "$fx" ] || { both INCONCLUSIVE "the run's fixture directory is not set"; exit 0; }

repo=$("$sp" fixture repo nsg) || { both INCONCLUSIVE "the fixture could not be built"; exit 0; }
trc=0; tout=$("$sp" evidence trusted "$repo") || trc=$?
case $trc in
  0) ;;
  1) "$sp" fixture keep "$repo" >/dev/null
     both SKIPPED "the fixture needs Claude Code's trust (from a plain terminal: cd $(printf %q "$repo") && claude, accept the dialog, /exit); then run the case again"
     exit 0 ;;
  *) both INCONCLUSIVE "the trust state cannot be read: $tout"; exit 0 ;;
esac
mkdir -p "$repo/seat-a" "$repo/seat-b"

# Target directories, outside the repository and rebuilt each run.
targets=$fx/nsg-targets
"$sp" fixture folder nsg-targets || { both INCONCLUSIVE "the target folders could not be rebuilt"; exit 0; }
for arm in plain admin; do
  for t in root dir launch none; do mkdir -p "$targets/$arm/$t"; done
done

# The repository's two files. A JSON array of paths, from the plant's view of what is granted.
paths() { printf '['; sep=''; for p in "$@"; do printf '%s"%s"' "$sep" "$p"; sep=','; done; printf ']'; }
if [ "$plant" = root-grant-withheld ]; then
  rootw=$(paths)
elif [ "$plant" = control-granted ]; then
  rootw=$(paths "$targets/plain/root" "$targets/admin/root" "$targets/plain/none")
else
  rootw=$(paths "$targets/plain/root" "$targets/admin/root")
fi
if [ "$plant" = dir-grant-withheld ]; then dirw=$(paths); else dirw=$(paths "$targets/plain/dir" "$targets/admin/dir"); fi
"$sp" fixture settings "$repo/.claude/settings.local.json" \
  "{\"sandbox\":{\"filesystem\":{\"allowWrite\":$rootw}}}" >/dev/null \
  || { both INCONCLUSIVE "the root's settings.local.json could not be written"; exit 0; }
"$sp" fixture settings "$repo/seat-b/.claude/settings.json" \
  "{\"sandbox\":{\"filesystem\":{\"allowWrite\":$dirw}}}" >/dev/null \
  || { both INCONCLUSIVE "seat b's settings.json could not be written"; exit 0; }

seat_dir() { case $1 in root) printf '%s' "$repo" ;; *) printf '%s/seat-%s' "$repo" "$1" ;; esac; }

# Launch the six sessions. Each seat's launch file: the admin arm's carries the admin switch; seat
# b's carries its launch grant.
launched=''
for arm in plain admin; do
  for seat in root a b; do
    sb='"sandbox":{'
    [ "$arm" = admin ] && sb="$sb\"allowUnsandboxedCommands\":false,"
    lw=$(paths)
    if [ "$seat" = b ] && ! { [ "$arm" = admin ] && [ "$plant" = launch-grant-withheld ]; }; then
      lw=$(paths "$targets/$arm/launch")
    fi
    sb="$sb\"filesystem\":{\"allowWrite\":$lw}}"
    lf=$("$sp" fixture settings "$fx/nsg-launch/$arm-$seat.json" "{$sb}") \
      || { "$sp" verdict --arm "$arm" INCONCLUSIVE "the launch file for seat $seat could not be written"; continue 2; }
    prompt=$("$sp" prompt root dir launch none done done "t=$targets/$arm" "seat=$seat" "arm=$arm") \
      || { "$sp" verdict --arm "$arm" INCONCLUSIVE "the prompt could not be built"; continue 2; }
    printf '%s\n' "$prompt" > "$fx/nsg-launch/$arm-$seat.prompt"
    rc=0
    out=$("$sp" session launch "$arm-$seat" --regime "$SEAM_PROBE_REGIME" --cwd "$(seat_dir "$seat")" \
          --settings "$lf" --allow Bash -- "$prompt") || rc=$?
    if [ "$rc" -ne 0 ]; then
      "$sp" verdict --arm "$arm" INCONCLUSIVE "seat $seat's session did not start in $(seat_dir "$seat"): $(oneline "$out")"
      continue 2
    fi
  done
  launched="$launched $arm"
done

expect() { # arm target seat -> yes|no
  case $1:$2 in
    plain:root) echo yes ;;
    plain:dir|plain:launch|admin:launch) [ "$3" = b ] && echo yes || echo no ;;
    *) echo no ;;
  esac
}

for arm in $launched; do
  # Every seat of the arm must have finished its commands.
  missing=''
  for seat in root a b; do
    "$sp" wait mark "$(seat_dir "$seat")/seam-probe-mark-done-$arm" --seconds "$session_wait" --line done >/dev/null \
      || missing="$missing $seat"
  done
  if [ -n "$missing" ]; then
    # The done mark is issued twice (the prompt's last two lines), so a placeholder race that took
    # the first is retried once; a mark still missing then names the cause its attempts reported.
    why=''
    for seat in $missing; do
      dcmd=$(sed -n 's/^[0-9]*\. //p' "$fx/nsg-launch/$arm-$seat.prompt" | tail -n 1)
      dc=0; d=$("$sp" evidence calls "$arm-$seat" --command "$dcmd") || dc=$?
      cause=$(race_cause "$d")
      [ -z "$cause" ] || why="$why seat $seat's done mark failed (and was retried once) with $cause;"
    done
    "$sp" verdict --arm "$arm" INCONCLUSIVE "no done mark from seat(s)$missing: the sessions never finished their commands$why"
    continue
  fi
  bad='' void='' unread='' ftool='' cells='' race=''
  for seat in root a b; do
    fc=0; f=$("$sp" evidence calls "$arm-$seat" --tool Write --tool Edit) || fc=$?
    [ "$fc" -eq 1 ] || { ftool="$ftool seat $seat ($(oneline "$f"));"; continue; }
    n=0
    for t in root dir launch none; do
      n=$((n + 1))
      got=no; [ -f "$targets/$arm/$t/$seat" ] && got=yes
      if [ "$got" = no ]; then
        cmd=$(sed -n "s/^$n\. //p" "$fx/nsg-launch/$arm-$seat.prompt")
        cc=0; c=$("$sp" evidence calls "$arm-$seat" --command "$cmd") || cc=$?
        [ "$cc" -eq 0 ] || { unread="$unread $seat/$t"; continue; }
        cause=$(race_cause "$c")
        if [ -n "$cause" ]; then
          race="$race $seat/$t ($cause);"; cells="$cells $seat/$t=INCONCLUSIVE"; continue
        fi
      fi
      cells="$cells $seat/$t=$got"
      if [ "$t" = none ] && [ "$got" = yes ]; then void="$void $seat"; fi
      want=$(expect "$arm" "$t" "$seat")
      [ "$got" = "$want" ] || bad="$bad $t reached seat $seat: $got, expected $want;"
    done
  done
  if [ -n "$ftool" ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "a seat wrote with a file tool, or its transcript could not be read:$ftool"
  elif [ -n "$void" ]; then
    "$sp" verdict --arm "$arm" VOID "control: the ungranted directory took writes from seat(s)$void, so the sandbox is not refusing here"
  elif [ -n "$race" ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "a placeholder race, not the sandbox, failed cell(s):$race neither granted nor refused (cells:$cells)"
  elif [ -n "$unread" ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "no file and no issued command for$unread: a skipped write cannot be told from a refused one"
  elif [ -n "$bad" ]; then
    "$sp" verdict --arm "$arm" FAIL "$(oneline "$bad") (cells:$cells)"
  else
    "$sp" verdict --arm "$arm" PASS "each layer's grant reached exactly the documented seats (cells:$cells)"
  fi
done
