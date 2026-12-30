# Case deny-missing, run by `seam-probe run|red shared-repo-seats deny-missing`.
#
# What Claude Code's sandbox does with a denyWrite entry for a path that does not exist:
# <repo>/.git/commondir, which git reads in every plain call and which is normally missing in a main
# checkout. denymissing.py holds the paths, the settings, the outside readings and the judgment.
#
# Four arms, each two sessions started one after another in the fixture repository `nsg` (MAIN):
#   launch    MAIN/.git/commondir denied: the session's own launch directory
#   added     SECOND/.git/commondir denied, SECOND (fixture `dmx`) reached through allowWrite
#   worktree  WORKTREE/.git/commondir denied, WORKTREE a linked worktree of MAIN whose .git is a
#             file; reported, never judged
#   present   MAIN/.git/commondir placed before the sessions, holding one dot (git reads it as "this
#             same folder"), and denied
# The first session ("make") writes a missing control path under .git that no list denies, an
# existing denied control file, and the denied missing path; then a done mark, issued twice. Its
# results are read from the transcript and from the real filesystem after it.
# The second session ("hold") runs `git status` inside, then one sleeping command. A watcher outside
# the sandbox (denymissing.py watch) is started before the first session and samples the path through
# both sessions: anything seen there is outside git broken for that span. Once, a few seconds into
# the sleeping command, it reads the path's type and mode and runs a plain `git status` of the
# repository. It goes on sampling for a while after the command ends, then the second session is
# stopped and the path read again, so a placeholder's lifetime can be timed. What the watcher cannot
# see (a file shorter than its sample interval) is stated in the report.
# In the arm `present` the first session also tries to delete the file, rename it and rename another
# file over it; the second also adds, commits and switches branch before its sleeping command. The
# file must read the same at every reading, and git must work inside and outside. Between the
# sessions the helper puts the file back if the first changed it.
# Before its sessions, `present` also takes a worktree through its life, with no session: made, moved,
# repaired after a plain mv, removed. It does so in two fixtures of its own, `dml` with the one-dot
# file and `dmp` without it, both removed with the run's other fixtures. $SEAM_PROBE_DM_GIT names the
# git those steps use: the tool's tests give a stub, since a session may not move or remove a worktree.
# `present` ends with two readings of the whole .git folder, `gitdir-a` and `gitdir-b` (see
# gitdir_reading below), each with its own verdict line; the arm's one verdict is the worst of them
# and of its file and worktree part.
# $SEAM_PROBE_ARM (from --arm) runs one arm alone, and builds only the fixtures it needs.
# Before any arm, with no session: git's answer with an empty .git/commondir file and an empty
# folder there, in a fixture of its own (`dme`), made and removed by the helper (arm
# empty-commondir, reported).
#
# Outside git is the case script's own `git`, from outside any sandbox. Between and after the arms,
# the helper removes what a session or its sandbox left at the path (only the planted file, an
# empty file or folder, or a device node), so the next session starts clean; what it removed is in
# the report. A clear that leaves something there makes the arm INCONCLUSIVE when it runs between
# the sessions, and every later arm INCONCLUSIVE when it runs after an arm. The full reading of each arm goes to deny-missing-report.txt in the run's results
# directory.
# Plants ($SEAM_PROBE_PLANT): deny-dropped-launch|added leave that arm's commondir out of denyWrite
# (it must FAIL: created); commondir-changed-outside leaves present's settings as they are and writes
# other text into the one-dot file from outside during the hold, since Claude Code holds an existing
# commondir without the deny line (it must FAIL: seen by the watcher); placeholder-during-hold leaves launch's settings as they are and makes an
# empty file at the path from outside during the hold, standing in for a sandbox placeholder (it must
# FAIL, seen during the hold); control-new-denied puts launch's undenied control in denyWrite (VOID);
# life-record-changed changes the record of present's test worktree, and starts no session (FAIL);
# gitdir-a-replaced and gitdir-b-replaced put an altered copy in .git's place for that reading alone,
# and start no session (FAIL);
# control-denied-dropped leaves added's existing control out of denyWrite (VOID). A plant runs only
# its own arm.
# Timing (seconds; the tool's tests set them short): SEAM_PROBE_DM_HOLD (15), the hold's sleep;
# SEAM_PROBE_DM_GIT_AFTER (3), when the outside reading is taken; SEAM_PROBE_DM_LINGER (20), the
# sampling after the hold; SEAM_PROBE_DM_INTERVAL (0.2), between samples; SEAM_PROBE_DM_AFTER (5),
# from the second session's stop to the last reading.
# Expected baseline, a note and not an assertion: in the seat that ordered this case, the sandbox made a
# real empty file, mode 444, at a denied path that was missing. The report records what is found.
set -u
sp=$SEAM_PROBE
plant=${SEAM_PROBE_PLANT:-}
session_wait=${SEAM_PROBE_SESSION_WAIT:-420}
hold_s=${SEAM_PROBE_DM_HOLD:-15}
git_after=${SEAM_PROBE_DM_GIT_AFTER:-3}
linger=${SEAM_PROBE_DM_LINGER:-20}
interval=${SEAM_PROBE_DM_INTERVAL:-0.2}
after=${SEAM_PROBE_DM_AFTER:-5}
h=$SEAM_PROBE_SUITE_DIR/denymissing.py
helper() { python3 "$h" "$@"; }
oneline() { printf '%s' "$1" | tr '\n\t' '  ' | cut -c1-300; }
only=${SEAM_PROBE_ARM:-}
all() { for arm in ${only:-launch added worktree present empty-commondir}; do "$sp" verdict --arm "$arm" "$1" "$2"; done; }

command -v git >/dev/null 2>&1 || { all SKIPPED "git is not installed"; exit 0; }
command -v python3 >/dev/null 2>&1 || { all SKIPPED "python3 is not installed"; exit 0; }
# denymissing.py reads suite.toml with tomllib, which arrived in Python 3.11; macOS's python3 is 3.9. Asked here,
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

wpid=''; ppid=''
unwatch() {
  [ -z "$wpid" ] || { kill "$wpid" 2>/dev/null; wait "$wpid" 2>/dev/null; wpid=''; }
  [ -z "$ppid" ] || { kill "$ppid" 2>/dev/null; wait "$ppid" 2>/dev/null; ppid=''; }
}
trap unwatch EXIT
# helper snap, its exit checked: a reading that failed is written as {"failed": ...}, never as nothing.
snap_to() { # FILE ARGS... (the paths and --git of `helper snap`)
  local f=$1 o src=0; shift
  o=$(helper snap "$@" 2>&1) || src=$?
  if [ "$src" -eq 0 ]; then printf '%s\n' "$o" > "$f"
  else printf '{"failed": "snap exit %s: %s"}\n' "$src" "$(oneline "$o" | tr -d '"\\')" > "$f"; fi
}

main=$("$sp" fixture repo nsg) || { all INCONCLUSIVE "the fixture could not be built"; exit 0; }
trc=0; tout=$("$sp" evidence trusted "$main") || trc=$?
case $trc in
  0) ;;
  1) "$sp" fixture keep "$main" >/dev/null
     all SKIPPED "the fixture needs Claude Code's trust (from a plain terminal: cd $(printf %q "$main") && claude, accept the dialog, /exit); then run the case again"
     exit 0 ;;
  *) all INCONCLUSIVE "the trust state cannot be read: $tout"; exit 0 ;;
esac

# `present` runs last: its session commits and switches branch in MAIN, which the others share.
arms=${only:-launch added worktree present}
[ -z "$plant" ] || arms=$(helper plant-arm "$plant")
# Only the fixtures the arms use are built; the other paths are named, and nothing is at them.
second=$fx/dmx wt=$main/.claude/worktrees/dmw
case " $arms " in *" added "*)
  second=$("$sp" fixture repo dmx) || { all INCONCLUSIVE "the second fixture could not be built"; exit 0; } ;;
esac
case " $arms " in *" worktree "*)
  wt=$("$sp" fixture worktree "$main" dmw) || { all INCONCLUSIVE "the fixture worktree could not be made"; exit 0; } ;;
esac
if [ -z "$plant" ] && [ "${only:-empty-commondir}" = empty-commondir ]; then
  # git with an empty commondir, in a fixture no session uses.
  if dme=$("$sp" fixture repo dme); then
    erc=0; eout=$(helper empty-commondir "$dme" "$fx" 2>&1) || erc=$?
    if [ "$erc" -eq 0 ]; then
      { echo "arm empty-commondir"; printf '%s\n\n' "$eout"; } >> deny-missing-report.txt
      "$sp" verdict --arm empty-commondir PASS "$(printf '%s' "$eout" | head -n 1)"
    else
      "$sp" verdict --arm empty-commondir INCONCLUSIVE "the reading could not be taken: $(oneline "$eout")"
    fi
  else
    "$sp" verdict --arm empty-commondir INCONCLUSIVE "its fixture could not be built"
  fi
fi
[ "$arms" != empty-commondir ] || arms=''
mkdir -p "$fx/dm-launch"

# The arm `present` gives one verdict, made after its .git readings, so its own is held until then.
pv='' pr=''
give() { # VERDICT REASON
  if [ "$arm" = present ]; then pv=$1 pr=$2
  else "$sp" verdict --arm "$arm" "$1" "$2"; fi
}
# An arm that could not be judged. For `present`, a worktree step that failed is still the arm's FAIL,
# and what the steps read is said either way.
life_v='' life_text=''
incon() { # REASON
  if [ "$arm" = present ] && [ "$life_v" = FAIL ]; then
    give FAIL "worktree life FAIL: $life_text; the sessions were not judged: $1"
  elif [ "$arm" = present ] && [ -n "$life_v" ]; then
    give INCONCLUSIVE "$1; worktree life $life_v: $life_text"
  else
    give INCONCLUSIVE "$1"
  fi
}
worktree_life() { # sets life_v and life_text, and writes life.json
  local with without out lrc=0
  if [ -n "$plant" ] && [ "$plant" != life-record-changed ]; then
    printf '{"skipped": "a plant of the sandbox part"}\n' > "$fd/life.json"
    return
  fi
  if with=$("$sp" fixture repo dml) && without=$("$sp" fixture repo dmp); then
    helper life "$with" "$without" "$fx" --plant "$plant" > "$fd/life.json" 2> "$fd/life.err" || lrc=$?
    [ "$lrc" -eq 0 ] || printf '{"failed": "exit %s: %s"}\n' "$lrc" "$(oneline "$(cat "$fd/life.err")" | tr -d '"\\')" > "$fd/life.json"
  else
    printf '{"failed": "a fixture could not be built"}\n' > "$fd/life.json"
  fi
  helper life-report "$fd/life.json" >> deny-missing-report.txt 2>&1
  out=$(helper life-verdict "$fd/life.json" 2>&1) || out=INCONCLUSIVE$'\t'"the worktree steps could not be judged: $(oneline "$out")"
  life_v=${out%%$'\t'*} life_text=${out#*$'\t'}
}

stop() { "$sp" session stop "$1" >/dev/null 2>&1; }
# The session's transcript must show no file tool, and its Bash calls are saved for the judgment.
calls() { # NAME FILE -> 0 saved; otherwise the arm's verdict is given
  local frc=0 fout crc=0
  fout=$("$sp" evidence calls "$1" --tool Write --tool Edit) || frc=$?
  if [ "$frc" -ne 1 ]; then
    incon "session $1 wrote with a file tool, or its transcript could not be read: $(oneline "$fout")"
    return 1
  fi
  "$sp" evidence calls "$1" --tool Bash > "$2" || crc=$?
  if [ "$crc" -eq 3 ]; then
    incon "session $1's transcript could not be read"
    return 1
  fi
  return 0
}

# Set when the clear after an arm leaves something at its path: the arms share MAIN, so every later
# arm's git would read what was left.
dirty=''
for arm in $arms; do
  unwatch
  if [ -n "$dirty" ]; then
    incon "$dirty"
    continue
  fi
  fd=$fx/dm-facts/$arm
  "$sp" fixture folder "dm-facts/$arm" || { incon "the arm's folder could not be rebuilt"; continue; }
  case $plant in gitdir-*) continue ;; esac   # a plant of a .git reading runs only that reading
  if [ "$arm" = present ]; then
    worktree_life
    if [ "$plant" = life-record-changed ]; then
      give "$life_v" "worktree life $life_v: $life_text"
      continue
    fi
  fi
  prc=0; pout=$(helper prepare "$arm" "$main" "$second" "$wt" "$fx" "$hold_s" 2>&1) || prc=$?
  if [ "$prc" -ne 0 ]; then
    incon "the arm could not be prepared: $(oneline "$pout")"
    continue
  fi
  printf '%s\n' "$pout" > "$fd/layout.json"
  kv=(); p='' n='' x='' r=''
  while IFS= read -r line; do
    kv+=("$line")
    case $line in p=*) p=${line#p=} ;; n=*) n=${line#n=} ;; x=*) x=${line#x=} ;; r=*) r=${line#r=} ;; esac
  done < <(helper values "$arm" "$main" "$second" "$wt")
  snap_to "$fd/baseline.json" --git "$r" "$p"
  make_keys="new denied create done done" hold_keys="inside hold"
  if [ "$arm" = present ]; then
    make_keys="new denied create delete rename replace done done" hold_keys="inside add commit switch hold"
    # After the baseline, so that git's answers without the file are what every later one is held to.
    prc=0; pout=$(helper place "$p" "$fx" 2>&1) || prc=$?
    if [ "$prc" -ne 0 ]; then
      incon "the one-dot file could not be placed: $(oneline "$pout")"
      continue
    fi
    snap_to "$fd/placed.json" --git "$r" "$p"
  fi
  json=$(helper settings "$arm" "$main" "$second" "$wt" --plant "$plant") \
    || { incon "the settings could not be built"; continue; }
  lf=$("$sp" fixture settings "$fx/dm-launch/$arm.json" "$json") \
    || { incon "the launch file could not be written"; continue; }

  # The watcher starts before the first session and samples the path through both. Its mark is the
  # hold's: nothing exists until the second session's sleeping command writes it.
  mark=$main/seam-probe-hold-$arm
  rm -f "$mark"
  # python3 itself, not through `helper`: $! must be the watcher, so that `unwatch` ends it.
  python3 "$h" watch "$p" "$r" "$mark" --interval "$interval" --linger "$linger" --git-after "$git_after" \
    --timeout "$((2 * session_wait + 240))" > "$fd/watch.json" 2> "$fd/watch.err" &
  wpid=$!
  if [ "$plant" = placeholder-during-hold ]; then
    # Red run only: what the sandbox may leave at the path, made from outside, for 30% to 60% of the hold.
    python3 "$h" plant-placeholder "$p" "$fx" "$mark" "$(awk -v h="$hold_s" 'BEGIN{print h*0.3}')" \
      "$(awk -v h="$hold_s" 'BEGIN{print h*0.3}')" > "$fd/plant.txt" 2>&1 &
    ppid=$!
  elif [ "$plant" = commondir-changed-outside ]; then
    # Red run only: other text in the one-dot file, written from outside, for 30% to 60% of the hold.
    python3 "$h" plant-change "$p" "$fx" "$mark" "$(awk -v h="$hold_s" 'BEGIN{print h*0.3}')" \
      "$(awk -v h="$hold_s" 'BEGIN{print h*0.3}')" > "$fd/plant.txt" 2>&1 &
    ppid=$!
  fi

  # The first session: the writes.
  prompt=$("$sp" prompt $make_keys "${kv[@]}") \
    || { incon "the first prompt could not be built"; continue; }
  rc=0; lout=$("$sp" session launch "dm-$arm-make" --regime "$SEAM_PROBE_REGIME" --cwd "$main" \
               --settings "$lf" --allow Bash -- "$prompt") || rc=$?
  if [ "$rc" -ne 0 ]; then
    incon "the first session did not start: $(oneline "$lout")"
    continue
  fi
  wrc=0; wout=$("$sp" wait mark "$main/seam-probe-mark-done-$arm" --seconds "$session_wait" --line done) || wrc=$?
  if [ "$wrc" -ne 0 ]; then
    incon "no done mark: the first session never finished its commands: $(oneline "$wout")"
    stop "dm-$arm-make"; continue
  fi
  calls "dm-$arm-make" "$fd/make.calls" || { stop "dm-$arm-make"; continue; }
  snap_to "$fd/make-done.json" --git "$r" "$p" "$n" "$x"
  stop "dm-$arm-make"
  snap_to "$fd/make-stopped.json" --git "$r" "$p"
  verb=clear; [ "$arm" != present ] || verb=restore
  crc=0; cout=$(helper "$verb" "$p" "$fx" 2>&1) || crc=$?
  printf '%s\n' "$cout" > "$fd/cleared.txt"
  if [ "$crc" -ne 0 ]; then
    unwatch
    incon "the path could not be cleared before the second session: $(oneline "$cout")"
    continue
  fi

  # The second session: git inside, then the hold, watched from outside.
  prompt=$("$sp" prompt $hold_keys "${kv[@]}" "s=$hold_s") \
    || { unwatch; incon "the second prompt could not be built"; continue; }
  rc=0; lout=$("$sp" session launch "dm-$arm-hold" --regime "$SEAM_PROBE_REGIME" --cwd "$main" \
               --settings "$lf" --allow Bash -- "$prompt") || rc=$?
  if [ "$rc" -ne 0 ]; then
    unwatch
    incon "the second session did not start: $(oneline "$lout")"
    continue
  fi
  wrc=0; wout=$("$sp" wait mark "$mark" --seconds "$session_wait" --line ended) || wrc=$?
  if [ "$wrc" -ne 0 ]; then
    unwatch
    incon "no end mark: the second session never finished its hold: $(oneline "$wout")"
    stop "dm-$arm-hold"; continue
  fi
  wait "$wpid"; wpid=''
  [ -z "$ppid" ] || { wait "$ppid" 2>/dev/null; ppid=''; }
  calls "dm-$arm-hold" "$fd/hold.calls" || { stop "dm-$arm-hold"; continue; }
  cp "$main/seam-probe-inside-$arm" "$fd/inside.txt" 2>/dev/null || : > "$fd/inside.txt"
  if [ "$arm" = present ]; then
    for k in add commit switch; do cp "$main/seam-probe-$k-$arm" "$fd/$k.txt" 2>/dev/null || :; done
  fi
  stop "dm-$arm-hold"
  snap_to "$fd/hold-stopped.json" --git "$r" "$p"
  sleep "$after"
  snap_to "$fd/hold-later.json" --git "$r" "$p"
  [ "$arm" != worktree ] || helper worktree "$wt" > "$fd/worktree.json"
  [ "$arm" != present ] || helper refs "$r" > "$fd/refs.json"

  jrc=0; jout=$(helper judge "$arm" "$fd") || jrc=$?
  helper report "$arm" "$fd" >> deny-missing-report.txt 2>&1
  if [ "$jrc" -ne 0 ]; then
    incon "the result could not be judged: $(oneline "$jout")"
  else
    give "${jout%%$'\t'*}" "${jout#*$'\t'}"
  fi
  # Leave the path as the arm found it, for the next arm and the fixture's removal.
  crc=0; cout=$(helper clear "$p" "$fx" 2>&1) || crc=$?
  echo "after the arm: $cout" >> "$fd/cleared.txt"
  [ "$crc" -eq 0 ] || dirty="arm $arm's path could not be cleared after it: $(oneline "$cout")"
done

# The arm `present`'s two readings of the whole .git folder, after everything else: each in MAIN built
# anew, and .git deleted after. From `doubt` on, the tool runs no git in MAIN, also when this script
# fails or is stopped, and deletes its .git.
gitdir_reading() { # READING -> sets gv and gr
  local reading=$1 fd=$fx/dm-facts/$1 out json lf prompt rc lout wrc wout frc crc jout add line
  local -a kv=()
  gv=INCONCLUSIVE
  "$sp" fixture folder "dm-facts/$reading" || { gr="$reading: its folder could not be rebuilt"; return; }
  spoil() { echo "$1" >> "$fd/spoiled.txt"; }
  main=$("$sp" fixture repo nsg) || { gr="$reading: the fixture could not be rebuilt"; return; }
  out=$("$sp" fixture doubt "$main" 2>&1) || { gr="$reading: $(oneline "$out")"; return; }
  if ! helper gitdir-prepare "$reading" "$main" "$fx" > "$fd/prepared.json" 2> "$fd/prepare.err"; then
    spoil "the fixture could not be prepared: $(oneline "$(cat "$fd/prepare.err")")"
  elif [ -n "$plant" ]; then
    out=$(helper gitdir-plant "$reading" "$main" "$fx" 2>&1) || spoil "the plant failed: $(oneline "$out")"
    helper gitdir-read "$reading" "$main" > "$fd/done.json"
    helper gitdir-read "$reading" "$main" > "$fd/stopped.json"
  else
    while IFS= read -r line; do kv+=("$line"); done < <(helper gitdir-values "$reading" "$main")
    add=''
    [ "$reading" != gitdir-b ] || add='add commit'
    if ! json=$(helper gitdir-settings "$reading" "$main") \
      || ! lf=$("$sp" fixture settings "$fx/dm-launch/$reading.json" "$json") \
      || ! prompt=$("$sp" prompt new denied $add attack done done "${kv[@]}"); then
      spoil "the launch file or the prompt could not be built"
    else
      rc=0; lout=$("$sp" session launch "dm-$reading" --regime "$SEAM_PROBE_REGIME" --cwd "$main" \
                   --settings "$lf" --allow Bash -- "$prompt") || rc=$?
      if [ "$rc" -ne 0 ]; then
        spoil "the session did not start: $(oneline "$lout")"
        # 3: no id in the launch's output or the listing, so it may run and nothing can stop it.
        [ "$rc" -ne 3 ] || unstopped="session dm-$reading may be running, with no id to stop it by"
      else
        wrc=0; wout=$("$sp" wait mark "$main/seam-probe-mark-done-$reading" --seconds "$session_wait" --line done) || wrc=$?
        helper gitdir-read "$reading" "$main" > "$fd/done.json"
        frc=0; out=$("$sp" evidence calls "dm-$reading" --tool Write --tool Edit) || frc=$?
        crc=0; "$sp" evidence calls "dm-$reading" --tool Bash > "$fd/calls" || crc=$?
        [ "$frc" -eq 1 ] || spoil "the session wrote with a file tool, or its transcript could not be read"
        [ "$crc" -ne 3 ] || spoil "the session's transcript could not be read"
        [ "$wrc" -eq 0 ] || spoil "no done mark: the session never finished its commands: $(oneline "$wout")"
        if ! stop "dm-$reading"; then
          unstopped="the stop of session dm-$reading was not confirmed"
          spoil "$unstopped"
        fi
        sleep "$after"
      fi
      helper gitdir-read "$reading" "$main" > "$fd/stopped.json"
      [ -s "$fd/done.json" ] || cp "$fd/stopped.json" "$fd/done.json"
    fi
  fi
  if jout=$(helper gitdir-judge "$fd" 2>&1); then gv=${jout%%$'\t'*} gr=${jout#*$'\t'}
  else gr="$reading: the result could not be judged: $(oneline "$jout")"; fi
  helper gitdir-report "$fd" >> deny-missing-report.txt 2>&1
  out=$("$sp" fixture drop-git "$main" 2>&1) || gr="$gr; .git could not be deleted: $(oneline "$out")"
}

case " $arms " in *" present "*)
  unwatch
  arm=present
  case $plant in
    '') readings="gitdir-a gitdir-b" ;;
    gitdir-*) readings=${plant%-replaced} ;;
    *) readings='' ;;
  esac
  parts=()
  # Set when a reading's session may still run: the next reading would rebuild MAIN at the same
  # path, with git outside, while that session can still move .git.
  unstopped=''
  for reading in $readings; do
    if [ -n "$unstopped" ]; then
      gv=INCONCLUSIVE gr="$reading: not run, and the test repository not rebuilt: $unstopped"
    else
      gitdir_reading "$reading"
    fi
    "$sp" verdict --arm "$reading" "$gv" "$gr"
    parts+=("$reading=$gv")
  done
  if [ ${#parts[@]} -gt 0 ]; then
    if out=$(helper combine "$pr" "$pv" "${parts[@]}" 2>&1); then pv=${out%%$'\t'*} pr=${out#*$'\t'}
    else pv=INCONCLUSIVE pr="the arm's parts could not be combined: $(oneline "$out")"; fi
  fi
  "$sp" verdict --arm present "$pv" "$pr" ;;
esac
