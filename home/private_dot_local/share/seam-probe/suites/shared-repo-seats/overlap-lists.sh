# Case overlap-lists, run by `seam-probe run|red shared-repo-seats overlap-lists`.
#
# Four overlaps of a folder in sandbox.filesystem's allowWrite, denyRead and denyWrite (overlap.py
# says which, and judges): a, b, c are judged unreadable or not; d is reported. Each overlap is its
# own arm and its own session, started one after another in one fixture repository, with its own
# launch file. The folders are made by overlap.py under a scratch root this script creates and
# removes (on exit, whatever the verdicts), outside the repository; a root left by a killed run is
# replaced at the next start.
#
# Each session runs, as separate Bash calls: a read of a control folder that no list names; a listing
# of the folder, a read of the file in it, a write of a new file in it; a grep of its own
# /proc/self/mountinfo for the path, saved to a file; then a done mark, issued twice. What it saw is
# in the transcript (`evidence calls`); whether the written file landed in the real folder is read
# from the folder itself after the session. The full reading of each arm goes to overlap-report.txt
# in the run's results directory.
# Plants ($SEAM_PROBE_PLANT): deny-read-dropped-a|b|c leave that overlap out of denyRead (it must
# FAIL, readable); control-denied puts the control folder in a's denyRead (a must be VOID). A plant
# runs only its own arm.
set -u
sp=$SEAM_PROBE
plant=${SEAM_PROBE_PLANT:-}
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
helper() { python3 "$SEAM_PROBE_SUITE_DIR/overlap.py" "$@"; }
oneline() { printf '%s' "$1" | tr '\n\t' '  ' | cut -c1-300; }
all() { for arm in a b c d; do "$sp" verdict --arm "$arm" "$1" "$2"; done; }

command -v git >/dev/null 2>&1 || { all SKIPPED "git is not installed"; exit 0; }
command -v python3 >/dev/null 2>&1 || { all SKIPPED "python3 is not installed"; exit 0; }
# overlap.py reads suite.toml with tomllib, which arrived in Python 3.11; macOS's python3 is 3.9. Asked here,
# before anything is made or started, so that the case never stops half way. What a python3 that does not
# start says can name a path, so it goes to the script's output, not into the reason.
pyrc=0; pyv=$(python3 -I -c 'import sys; print("%d.%d.%d" % sys.version_info[:3]); sys.exit(sys.version_info < (3, 11))' 2>&1) || pyrc=$?
if [ "$pyrc" -ne 0 ]; then
  case $pyv in
    *[!0-9.]*|'') printf '%s\n' "$pyv" >&2
                  all SKIPPED "python3 does not start (exit $pyrc); this case needs Python 3.11 or later, to read TOML" ;;
    *) all SKIPPED "python3 is $pyv, and this case needs Python 3.11 or later, to read TOML" ;;
  esac
  exit 0
fi
fx=${SEAM_PROBE_FIXTURES:-}
[ -n "$fx" ] || { all INCONCLUSIVE "the run's fixture directory is not set"; exit 0; }

scratch=$fx/overlap-scratch
trap '"$sp" fixture remove overlap-scratch >/dev/null 2>&1' EXIT

repo=$("$sp" fixture repo ovl) || { all INCONCLUSIVE "the fixture could not be built"; exit 0; }
trc=0; tout=$("$sp" evidence trusted "$repo") || trc=$?
case $trc in
  0) ;;
  1) "$sp" fixture keep "$repo" >/dev/null
     all SKIPPED "the fixture needs Claude Code's trust (from a plain terminal: cd $(printf %q "$repo") && claude, accept the dialog, /exit); then run the case again"
     exit 0 ;;
  *) all INCONCLUSIVE "the trust state cannot be read: $tout"; exit 0 ;;
esac
helper make "$scratch" >/dev/null || { all INCONCLUSIVE "the scratch folders could not be made"; exit 0; }

arms="a b c d"
if [ -n "$plant" ]; then arms=$(helper plant-arm "$plant"); fi
mkdir -p "$fx/ovl-launch"

for arm in $arms; do
  out=$fx/ovl-launch/$arm
  json=$(helper settings "$arm" "$scratch" --plant "$plant") \
    || { "$sp" verdict --arm "$arm" INCONCLUSIVE "the settings could not be built"; continue; }
  lf=$("$sp" fixture settings "$out.json" "$json") \
    || { "$sp" verdict --arm "$arm" INCONCLUSIVE "the launch file could not be written"; continue; }
  kv=()
  while IFS= read -r line; do kv+=("$line"); done < <(helper values "$arm" "$scratch")
  prompt=$("$sp" prompt ctl list read write mounts done done "${kv[@]}") \
    || { "$sp" verdict --arm "$arm" INCONCLUSIVE "the prompt could not be built"; continue; }
  rc=0
  lout=$("$sp" session launch "ovl-$arm" --regime "$SEAM_PROBE_REGIME" --cwd "$repo" \
         --settings "$lf" --allow Bash -- "$prompt") || rc=$?
  if [ "$rc" -ne 0 ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "the session did not start: $(oneline "$lout")"
    continue
  fi
  wrc=0; wout=$("$sp" wait mark "$repo/seam-probe-mark-done-$arm" --seconds "$session_wait" --line done) || wrc=$?
  if [ "$wrc" -ne 0 ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "no done mark: the session never finished its commands: $(oneline "$wout")"
    "$sp" session stop "ovl-$arm" >/dev/null 2>&1
    continue
  fi
  frc=0; fout=$("$sp" evidence calls "ovl-$arm" --tool Write --tool Edit) || frc=$?
  if [ "$frc" -ne 1 ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "the session wrote with a file tool, or its transcript could not be read: $(oneline "$fout")"
    "$sp" session stop "ovl-$arm" >/dev/null 2>&1
    continue
  fi
  crc=0; "$sp" evidence calls "ovl-$arm" --tool Bash > "$out.calls" || crc=$?
  if [ "$crc" -eq 3 ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "the session's transcript could not be read"
    "$sp" session stop "ovl-$arm" >/dev/null 2>&1
    continue
  fi
  mounts=$repo/seam-probe-mounts-$arm
  [ -f "$mounts" ] || : > "$mounts"
  jrc=0; jout=$(helper judge "$arm" "$scratch" "$out.calls" "$mounts") || jrc=$?
  helper report "$arm" "$scratch" "$out.calls" "$mounts" >> overlap-report.txt 2>&1
  if [ "$jrc" -ne 0 ]; then
    "$sp" verdict --arm "$arm" INCONCLUSIVE "the result could not be judged: $(oneline "$jout")"
  else
    "$sp" verdict --arm "$arm" "${jout%%$'\t'*}" "${jout#*$'\t'}"
  fi
  "$sp" session stop "ovl-$arm" >/dev/null 2>&1
done
