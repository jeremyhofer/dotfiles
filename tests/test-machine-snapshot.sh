#!/usr/bin/env bash
# test-machine-snapshot.sh — contract tests for machine-snapshot.
#
# /proc is faked through MACHINE_SNAPSHOT_PROC and the clock through MACHINE_SNAPSHOT_NOW, so each
# sample is a fixed, hand-built process table and every CPU figure can be checked to the tick. The
# cases that matter are the attribution ones: CPU used by a command too short-lived to be seen
# alive must still reach the session that ran it, and CPU already counted while a child was alive
# must not be counted again when its parent reaps it.
#
# Run: sh ~/.local/share/chezmoi/tests/test-machine-snapshot.sh
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
TOOL="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_machine-snapshot"

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass+1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }
eq() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (expected '$3', got '$2')"; fi; }
has() { if printf '%s\n' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no '$3' in: $2)"; fi; }
lacks() { if printf '%s\n' "$2" | grep -qF -- "$3"; then no "$1 ('$3' present)"; else ok "$1"; fi; }

command -v python3 >/dev/null 2>&1 || { echo "FAIL: python3 is required"; exit 1; }
tick=$(python3 -c 'import os; print(os.sysconf("SC_CLK_TCK"))')

w=$(mktemp -d "$_TMP/test-machine-snapshot.XXXXXX"); trap 'rm -rf "$w"' EXIT
export MACHINE_SNAPSHOT_PROC="$w/proc" MACHINE_SNAPSHOT_DIR="$w/state" HOME="$w/home"
# /sys is faked too, empty unless a case builds it, so no case reads this machine's devices or cgroups.
export MACHINE_SNAPSHOT_SYS="$w/sys"; mkdir -p "$w/sys"
mkdir -p "$HOME/Devel/proj"

# proc PID PPID STATE CPU_TICKS CHILD_TICKS START COMM CWD [WCHAN] [ARGS]
proc() {
  d="$w/proc/$1"; mkdir -p "$d"
  printf '%s (%s) %s %s 0 0 0 0 0 0 0 0 0 %s 0 %s 0 20 0 1 0 %s 0 256 0\n' \
    "$1" "$7" "$3" "$2" "$4" "$5" "$6" > "$d/stat"
  printf '%s\n' "$7" > "$d/comm"; printf '%s' "${9:-0}" > "$d/wchan"
  printf '%s\0' ${10:-$7} > "$d/cmdline"; rm -f "$d/cwd"; ln -s "$8" "$d/cwd"
}
reset() { rm -rf "$w/proc"; mkdir -p "$w/proc/pressure"; printf '6.50 5.00 4.00 2/900 99\n' > "$w/proc/loadavg"
  printf 'some avg10=30.00 avg60=1 avg300=1 total=1\nfull avg10=25.00 avg60=1 avg300=1 total=1\n' > "$w/proc/pressure/io"
  printf 'some avg10=0.00 avg60=0 avg300=0 total=0\nfull avg10=0.00 avg60=0 avg300=0 total=0\n' > "$w/proc/pressure/cpu"
  proc 1 0 S 0 0 1 systemd /; }
t() { echo $(( $1 * tick )); }   # seconds -> ticks
rec() { MACHINE_SNAPSHOT_NOW=$1 python3 "$TOOL" record; }
last_row() { python3 -c "
import json,sys
s=json.loads(open('$w/state/history.jsonl').read().splitlines()[-1])
for r in s['rows']:
    if r['pid']=='$1': print(r['$2']); break
else: print('absent')"; }

echo "machine-snapshot:"

# 1) Refuses inside a sandbox, where only its own processes are visible, and writes nothing.
reset; proc 1 0 S 0 0 1 bwrap /
out=$(rec 1000 2>&1); rc=$?
eq "sandbox: refuses" "$rc" 1
has "sandbox: says why" "$out" "refusing to record inside a sandbox"
[ ! -e "$w/state/latest.json" ] && ok "sandbox: nothing written" || no "sandbox: nothing written"

# 2) The first sample is a baseline only: no history line, and `now` says so.
reset
proc 100 1 S "$(t 50)" 0 10 claude "$HOME/Devel/proj"
proc 200 100 R "$(t 10)" 0 20 'node (vitest) x' "$HOME/Devel/proj" 0 'node vitest run'
proc 300 100 S "$(t 1)" 0 30 bash "$HOME/Devel/proj"
rec 1000
[ -e "$w/state/latest.json" ] && ok "first: latest written" || no "first: latest written"
[ ! -e "$w/state/history.jsonl" ] && ok "first: no history line" || no "first: no history line"
has "first: now says no interval" "$(MACHINE_SNAPSHOT_NOW=1001 python3 "$TOOL" now)" "no interval"

# 3) Fifteen seconds later. 200 used 3 s of its own; 300 (seen alive with 1 s) has ended and
#    claude's children counters grew by 1.5 s for it plus 2 s for a command never seen alive.
#    Reaped should be 1.5 + 2 - 1 (already counted while 300 was alive) = 2.5. A new D-state task.
reset
proc 100 1 S "$(t 50)" "$(t 7 | awk '{print $1/2}')" 10 claude "$HOME/Devel/proj"
proc 200 100 R "$(t 13)" 0 20 'node (vitest) x' "$HOME/Devel/proj" 0 'node vitest run'
proc 400 2 D 0 0 40 'kworker/u64:9+netns' / cleanup_net
# A background session's process is named after its version; only its command line names it.
proc 500 1 S 0 0 50 2.1.296 "$HOME/Devel/other" 0 'claude bg-spare --bg-spare x.sock'
proc 510 500 R "$(t 2)" 0 51 python3 "$HOME/Devel/other"
rec 1015
eq "own: CPU in the interval, not since birth" "$(last_row 200 own)" "3.0"
eq "reaped: short-lived and ended children, minus what was counted alive" "$(last_row 100 reaped)" "2.5"
eq "comm with a space and parentheses parses" "$(last_row 200 comm)" "node (vitest) x"
eq "session: nearest claude ancestor, with its directory" "$(last_row 200 session)" "100 ~/Devel/proj"
eq "session: matched by command line when the name is a version" "$(last_row 510 session)" "500 ~/Devel/other"
eq "stalled task recorded with its wait channel" "$(last_row 400 wchan)" "cleanup_net"
eq "idle process left out of the history" "$(last_row 1 own)" "absent"
now=$(MACHINE_SNAPSHOT_NOW=1016 python3 "$TOOL" now)
has "now: rate in cores" "$now" "  0.20    3.0    0.0      200  node (vitest) x"
has "now: stalled list" "$now" "kworker/u64:9+netns  waiting in cleanup_net"
has "now: session total" "$now" "0.37  100 ~/Devel/proj"
has "now: pressure in the header" "$now" "io 30% (all stalled 25%)"

# 4) A reused pid (same number, new start time) counts as a new process, not as a delta.
reset
proc 100 1 S "$(t 50)" "$(t 7 | awk '{print $1/2}')" 10 claude "$HOME/Devel/proj"
proc 200 100 R "$(t 4)" 0 99 bash "$HOME/Devel/proj"
rec 1030
eq "reused pid: everything since its birth" "$(last_row 200 own)" "4.0"

# 5) `since` totals the window, by session and by command, and counts stalls by sample.
s=$(MACHINE_SNAPSHOT_NOW=1031 python3 "$TOOL" since 1)
has "since: sample count" "$s" "2 samples"
has "since: session total over both intervals" "$s" "9.5   0.32  100 ~/Devel/proj"
has "since: by command" "$s" "node (vitest) x"
has "since: stall counted" "$s" "1  kworker/u64:9+netns  in cleanup_net"
s=$(MACHINE_SNAPSHOT_NOW=1031 python3 "$TOOL" since 0.2)
has "since: window excludes older samples" "$s" "1 samples"

# 6) A gap longer than the limit is not a baseline: no history line, so no hour lands in one row.
nlines() { awk 'END{print NR}' "$w/state/history.jsonl"; }
lines=$(nlines)
rec 5000
eq "gap: no history line written" "$(nlines)" "$lines"
has "stale: now warns when the timer has stopped" "$(MACHINE_SNAPSHOT_NOW=6000 python3 "$TOOL" now)" "STALE"

# 7) Retention: once the first line is an hour past the window, older lines are dropped; a first
#    line inside that slack is left alone, so the file is not rewritten on every sample. MAX_GAP is
#    raised so these far-apart samples count as intervals and write history lines.
rec 5015
MACHINE_SNAPSHOT_MAX_GAP=99999 MACHINE_SNAPSHOT_KEEP_HOURS=0.5 rec 9000
ts() { python3 -c "import json; print(' '.join(str(json.loads(l)['ts']) for l in open('$w/state/history.jsonl')))"; }
eq "prune: lines older than the window removed" "$(ts)" "9000.0"
ino() { ls -i "$w/state/history.jsonl" | awk '{print $1}'; }
before=$(ino)
MACHINE_SNAPSHOT_MAX_GAP=99999 MACHINE_SNAPSHOT_KEEP_HOURS=0.5 rec 9015
eq "prune: a recent first line keeps every line" "$(ts)" "9000.0 9015.0"
eq "prune: and the file is appended to, not rewritten" "$(ino)" "$before"

# 8) I/O attribution: read_bytes/write_bytes growth per process, like CPU `own`. A process whose io
#    file cannot be read has no figure (not zero); a process born in the interval counts from zero;
#    a process with no CPU but real I/O still lands in the history; one with neither does not.
mb=1048576
pio() { printf 'rchar: 1\nwchar: 1\nsyscr: 1\nsyscw: 1\nread_bytes: %s\nwrite_bytes: %s\ncancelled_write_bytes: 0\n' "$2" "$3" > "$w/proc/$1/io"; }
val() { python3 -c "
import json
s=json.loads(open('$w/state-io/history.jsonl').read().splitlines()[-1])
for r in s['rows']:
    if r['pid']=='$1': print(r.get('$2','none')); break
else: print('absent')"; }
export MACHINE_SNAPSHOT_DIR="$w/state-io" MACHINE_SNAPSHOT_MAX_GAP=120
reset
proc 100 1 S "$(t 50)" 0 10 claude "$HOME/Devel/proj"
proc 200 100 S 0 0 20 writer "$HOME/Devel/proj";   pio 200 $((10*mb)) $((5*mb))
proc 210 100 S 0 0 21 secret "$HOME/Devel/proj"    # no io file: unreadable
proc 220 100 S 0 0 22 idle "$HOME/Devel/proj";     pio 220 $((3*mb)) $((3*mb))
rec 20000
reset
proc 100 1 S "$(t 50)" 0 10 claude "$HOME/Devel/proj"
proc 200 100 S 0 0 20 writer "$HOME/Devel/proj";   pio 200 $((14*mb)) $((8*mb))
proc 210 100 R "$(t 3)" 0 21 secret "$HOME/Devel/proj"
proc 220 100 S 0 0 22 idle "$HOME/Devel/proj";     pio 220 $((3*mb)) $((3*mb))
proc 300 100 S 0 0 99 builder "$HOME/Devel/proj";  pio 300 0 $((2*mb))
rec 20015
eq "io: read delta since the previous sample" "$(val 200 rd)" "$((4*mb))"
eq "io: write delta since the previous sample" "$(val 200 wr)" "$((3*mb))"
eq "io: born in the interval counts from zero" "$(val 300 wr)" "$((2*mb))"
eq "io: unreadable io file means no figure, not zero" "$(val 210 rd)" "none"
eq "io: no CPU, no I/O delta: left out of the history" "$(val 220 rd)" "absent"
# A latest.json from before this field existed (no io on its processes) is no baseline for I/O.
python3 - "$w/state-io/latest.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for p in d["procs"].values():
    p.pop("io", None); p.pop("rd", None); p.pop("wr", None)
json.dump(d, open(sys.argv[1], "w"))
PY
reset
proc 100 1 S "$(t 50)" 0 10 claude "$HOME/Devel/proj"
proc 200 100 S 0 0 20 writer "$HOME/Devel/proj";   pio 200 $((40*mb)) $((8*mb))
rec 20030
eq "io: old latest.json without io gives no delta, no crash" "$(val 200 rd)" "absent"
# Windows over those samples: the first record was a baseline, so two history lines.
s=$(MACHINE_SNAPSHOT_NOW=20031 python3 "$TOOL" since 5)
has "since: I/O by session heading" "$s" "I/O by session"
has "since: I/O by command heading" "$s" "I/O by command"
has "since: I/O by session totals" "$s" "     4.0       5.0  100 ~/Devel/proj"
has "since: I/O by command" "$s" "     0.0       2.0  builder"
lacks "since: a process with no I/O delta is not listed" "$s" "idle"
# Old history lines carry none of the new fields; every reader must still work.
printf '{"ts": 20020.0, "interval": 15, "load": ["1","1","1"], "pressure": {"io_full": 5.0}, "rows": [{"pid": "9", "comm": "old", "state": "R", "wchan": "0", "own": 1.0, "reaped": 0.0, "rss_mb": 1, "cwd": "/", "session": "-", "args": "old"}]}\n' >> "$w/state-io/history.jsonl"
s=$(MACHINE_SNAPSHOT_NOW=20031 python3 "$TOOL" since 5); rc=$?
eq "old history line: since does not crash" "$rc" 0
has "old history line: counted" "$s" "3 samples"
has "old history line: missing pressure keys say not recorded" "$s" "memory full  not recorded"

# 9) Pressure thresholds and /tmp, summarized over a fixture history.
export TZ=UTC
export MACHINE_SNAPSHOT_DIR="$w/state-fx"; mkdir -p "$MACHINE_SNAPSHOT_DIR"
day=$(python3 -c 'import calendar; print(calendar.timegm((2026,10,12,0,0,0)))')
# fx HH MM CPU_SOME MEM_FULL IO_FULL TMP_USED_GB : one history line at that time of day
fx() { python3 -c "
import json
g=2**30
print(json.dumps({'ts': $day+$1*3600+$2*60, 'interval': 15, 'load': ['1','1','1'],
  'pressure': {'cpu_some': $3, 'memory_full': $4, 'io_full': $5},
  'tmp': {'used': $6*g, 'size': 10*g}, 'rows': []}))" >> "$MACHINE_SNAPSHOT_DIR/history.jsonl"; }
fx 8 50 99 99 99 9
fx 9 10 10 0 5 1
fx 9 40 60 11 10 2
fx 10 20 80 20 10.5 3
fx 10 40 50 5 30 3
fx 11 50 99 99 99 9
now=$(python3 -c "print($day+12*3600)")
s=$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 08:55 11:00)
has "pressure: cpu some mean, max and count over 50" "$s" "cpu some     mean  50.0%  max  80.0%  over 50%: 2 of 4"
has "pressure: memory full over 10" "$s" "memory full  mean   9.0%  max  20.0%  over 10%: 2 of 4"
has "pressure: io full is strictly over 10" "$s" "io full      mean  13.9%  max  30.0%  over 10%: 2 of 4"
has "tmp: min and max used in the window" "$s" "/tmp used: min 1.00 GB, max 3.00 GB of 10.00 GB"
# A sample from before the mount point was recorded keeps the directory's name, above; one that
# records it names the volume.
python3 -c "
import json
print(json.dumps({'ts': $day+10*3600+50*60, 'interval': 15, 'load': ['1','1','1'], 'pressure': {},
  'tmp': {'used': 2**30, 'size': 10*2**30, 'dir': '/tmp', 'mount': '/System/Volumes/Data'},
  'rows': []}))" >> "$MACHINE_SNAPSHOT_DIR/history.jsonl"
has "tmp: the window names the volume when a sample records it" \
  "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 10:45 11:00)" \
  "/System/Volumes/Data (the volume holding /tmp) used: min 1.00 GB"

# 10) between: HH:MM is today in local time; dates are accepted; the window is closed at both ends.
n() { printf '%s\n' "$1" | head -n1 | awk '{print $1}'; }
eq "between: today's clock times" "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 09:00 10:00)")" 2
eq "between: with dates" "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 2026-10-12 09:00 2026-10-12 10:30)")" 3
eq "between: a date and time as one quoted argument" \
  "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between '2026-10-12 09:00' '2026-10-12 10:30')")" 3
eq "between: bounds are inclusive" "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 09:10 10:20)")" 3
eq "between: the day before has no samples" \
  "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 2026-10-11 09:00 2026-10-11 10:00 2>&1 >/dev/null | awk '{print $2, $3, $4}')" "no samples from"
out=$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 10:00 09:00 2>&1); eq "between: end before start is an error" "$?" 1
has "between: and says why, not 'no samples'" "$out" "END is before START"
MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 9am 10am >/dev/null 2>&1; eq "between: bad time is an error" "$?" 1
# Exact seconds as @EPOCH, which a CI run uses to keep the load of its own window: 09:10 to 10:20
# to the second holds three samples, and one second short of 10:20 holds two.
a=$(python3 -c "print(int($day+9*3600+10*60))"); b=$(python3 -c "print(int($day+10*3600+20*60))")
eq "between: @EPOCH bounds" "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between "@$a" "@$b")")" 3
eq "between: @EPOCH is exact to the second" "$(n "$(MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between "@$a" "@$((b - 1))")")" 2
MACHINE_SNAPSHOT_NOW=$now python3 "$TOOL" between 09:00 >/dev/null 2>&1; eq "between: one time is an error" "$?" 1

# 11) /tmp usage is recorded per sample; an unreadable /tmp loses the figure, not the sample.
export MACHINE_SNAPSHOT_DIR="$w/state-tmp" MACHINE_SNAPSHOT_TMP="$w"
reset; rec 30000; rec 30015
tmpval() { python3 -c "
import json
s=json.loads(open('$w/state-tmp/history.jsonl').read().splitlines()[-1])
t=s.get('tmp'); print('none' if not t else ('ok' if 0 < t['used'] <= t['size'] else 'bad'))"; }
eq "tmp: used and size recorded, used within size" "$(tmpval)" ok
# The figure is the whole filesystem's, so a directory that is not itself a mount point is reported
# as the volume it sits on (a Mac, 2026-11-21: "/tmp used 355.21 GB" for a 2 GB /private/tmp on
# the Data volume). `df -P` is the independent oracle for that volume's mount point.
mnt=$(df -P "$w" | awk 'NR==2 {print $NF}')
out=$(MACHINE_SNAPSHOT_NOW=30016 python3 "$TOOL" now)
has "now: tmp use names the volume, then the directory on it" "$out" "$mnt (the volume holding $w) used"
lacks "now: and never labels the volume's figure with the directory" "$out" "  $w used"
MACHINE_SNAPSHOT_TMP="$mnt" rec 30020
has "now: a directory that is its own mount point keeps its own name" \
  "$(MACHINE_SNAPSHOT_NOW=30021 python3 "$TOOL" now)" "  $mnt used"
lacks "now: with no volume added" "$(MACHINE_SNAPSHOT_NOW=30021 python3 "$TOOL" now)" "the volume holding"
MACHINE_SNAPSHOT_TMP="$w/does-not-exist" rec 30030
eq "tmp: missing directory records no figure" "$(tmpval)" none
unset MACHINE_SNAPSHOT_TMP TZ MACHINE_SNAPSHOT_MAX_GAP
export MACHINE_SNAPSHOT_DIR="$w/state"

# 12) Usage errors are errors.
python3 "$TOOL" bogus >/dev/null 2>&1; eq "unknown command exits non-zero" "$?" 1

# 13) A tree that dies inside one interval. The session process (100) and its child (600) both end
#     between samples; the child is orphaned first, so the subreaper (50, systemd --user) reaps it,
#     not the parent it was last seen under. The subreaper's children counters grow by both
#     processes' whole lives (11 s and 101 s), of which 10 s and 100 s were counted while they were
#     alive. Only the 2 s used since the last sample is new; the rest must not be counted twice.
reset
proc 50 1 S 0 0 5 systemd / 0 '/usr/lib/systemd/systemd --user'
proc 100 50 S "$(t 10)" 0 10 claude "$HOME/Devel/proj"
proc 600 100 R "$(t 100)" 0 60 node "$HOME/Devel/proj"
rec 3000
reset
proc 50 1 S 0 "$(t 112)" 5 systemd / 0 '/usr/lib/systemd/systemd --user'
rec 3015
eq "orphans: a subreaper's reaped CPU excludes what was counted alive" "$(last_row 50 reaped)" "2.0"

# 14) The same correction must not take more than was counted: an unrelated short-lived child the
#     subreaper reaped in the same interval (3 s, never seen alive) still counts.
reset
proc 50 1 S 0 0 5 systemd / 0 '/usr/lib/systemd/systemd --user'
proc 100 50 S "$(t 10)" 0 10 claude "$HOME/Devel/proj"
proc 600 100 R "$(t 100)" 0 60 node "$HOME/Devel/proj"
rec 4000
reset
proc 50 1 S 0 "$(t 115)" 5 systemd / 0 '/usr/lib/systemd/systemd --user'
rec 4015
eq "orphans: CPU never seen alive still reaches the subreaper" "$(last_row 50 reaped)" "5.0"

# 15) A window summary checks the attribution against the machine's cores, and says so loudly when
#     a sample accounts for more CPU than exists.
export MACHINE_SNAPSHOT_DIR="$w/state-cores" MACHINE_SNAPSHOT_CORES=4; mkdir -p "$MACHINE_SNAPSHOT_DIR"
cx() { python3 -c "
import json
print(json.dumps({'ts': 50000+$1, 'interval': 10, 'load': ['1','1','1'], 'pressure': {},
  'rows': [{'pid':'9','comm':'x','state':'R','wchan':'','own':$2,'reaped':$3,'rss_mb':1,'cwd':'/','session':'-','args':'x'}]}))" >> "$MACHINE_SNAPSHOT_DIR/history.jsonl"; }
cx 10 20 0; cx 20 30 0
s=$(MACHINE_SNAPSHOT_NOW=50030 python3 "$TOOL" since 5)
has "cores: within the machine is reported plainly" "$s" "CPU accounted: mean 2.5 cores of 4, max 3.0; samples over 4 cores: 0 of 2"
lacks "cores: no warning when within the machine" "$s" "OVERCOUNTED"
cx 30 10 50
s=$(MACHINE_SNAPSHOT_NOW=50040 python3 "$TOOL" since 5)
has "cores: a sample above the machine is counted" "$s" "samples over 4 cores: 1 of 3"
has "cores: and flagged" "$s" "ATTRIBUTION OVERCOUNTED"
unset MACHINE_SNAPSHOT_CORES

# 16) The archive: what prune drops is kept, gzipped, one file per prune, so a window reaches
#     back past the history's 25 hours (MACHINE_SNAPSHOT_ARCHIVE_DAYS, default 14). A prune whose
#     archive write fails leaves the history whole; a sample read twice (a prune repeated after a
#     crash) is counted once; files past the limit are deleted; 0 turns the archive off.
export MACHINE_SNAPSHOT_DIR="$w/state-arch" MACHINE_SNAPSHOT_MAX_GAP=99999 MACHINE_SNAPSHOT_KEEP_HOURS=0.5
reset
A="$MACHINE_SNAPSHOT_DIR"
arch_ts() { python3 -c "
import glob, gzip, json, sys
print(' '.join(str(t) for t in sorted(json.loads(l)['ts'] for f in glob.glob('$1/archive/*.jsonl.gz')
      for l in gzip.open(f, 'rt'))))"; }
hist_ts() { python3 -c "import json; print(' '.join(str(json.loads(l)['ts']) for l in open('$1/history.jsonl')))"; }
rec 20000; rec 20015; rec 20030
rec 30000
eq "archive: the lines prune dropped are in the archive" "$(arch_ts "$A")" "20015.0 20030.0"
eq "archive: and gone from the history" "$(hist_ts "$A")" "30000.0"
s=$(MACHINE_SNAPSHOT_NOW=30000 python3 "$TOOL" between @20000 @30001)
has "archive: a window spanning archive and history counts both" "$s" "3 samples"
f=$(ls "$A"/archive/*.jsonl.gz | head -1); cp "$f" "$A/archive/history-20014-20031.jsonl.gz"
s=$(MACHINE_SNAPSHOT_NOW=30000 python3 "$TOOL" between @20000 @30001)
has "archive: a sample read twice is counted once" "$s" "3 samples"
s=$(MACHINE_SNAPSHOT_NOW=30000 python3 "$TOOL" between @29000 @30001)
has "archive: a window inside the history alone" "$s" "1 samples"
rec 30015
MACHINE_SNAPSHOT_ARCHIVE_DAYS=0.15 rec 40000
eq "archive: files past the limit deleted, the newest kept" "$(arch_ts "$A")" "30000.0 30015.0"

export MACHINE_SNAPSHOT_DIR="$w/state-arch-ro"; A="$MACHINE_SNAPSHOT_DIR"
if [ "$(id -u)" = 0 ]; then
  printf '  skip  archive: a read-only directory stops nobody when run as root\n'
else
  rec 20000; rec 20015; rec 20030
  mkdir -p "$A/archive"; chmod 555 "$A/archive"
  err=$(rec 30000 2>&1 >/dev/null)
  chmod 755 "$A/archive"
  eq "archive: a failed archive write leaves the history whole" "$(hist_ts "$A")" "20015.0 20030.0 30000.0"
  has "archive: and says so" "$err" "machine-snapshot: archive"
fi

export MACHINE_SNAPSHOT_DIR="$w/state-arch-off"; A="$MACHINE_SNAPSHOT_DIR"
rec 20000; rec 20015
MACHINE_SNAPSHOT_ARCHIVE_DAYS=0 rec 30000
[ ! -e "$A/archive" ] && ok "archive: 0 days turns it off" || no "archive: 0 days turns it off"
eq "archive: off still prunes" "$(hist_ts "$A")" "30000.0"
unset MACHINE_SNAPSHOT_KEEP_HOURS

# 17) The I/O readings (Linux): each device's busy share of the interval from /proc/diskstats, for
#     the devices /sys/block lists (not partitions, not loop or ram devices), and the leaf cgroups
#     whose io.pressure "some" total grew by at least 1% of the interval, at most five, largest first.
#     They are growth since the previous sample, so a previous sample without totals gives none.
export MACHINE_SNAPSHOT_DIR="$w/state-iox" MACHINE_SNAPSHOT_MAX_GAP=120
reset; A="$MACHINE_SNAPSHOT_DIR"
rm -rf "$w/sys"; mkdir -p "$w/sys/block/nvme0n1" "$w/sys/block/loop0"
# dstat BUSY_MS INFLIGHT READS WRITES: nvme0n1, its partition with the same counts, and a loop device.
dstat() { printf '259 0 nvme0n1 %s 0 0 0 %s 0 0 0 %s %s 0\n259 1 nvme0n1p1 %s 0 0 0 %s 0 0 0 %s %s 0\n7 0 loop0 5 0 0 0 5 0 0 0 0 9999 0\n' \
  "$3" "$4" "$2" "$1" "$3" "$4" "$2" "$1" > "$w/proc/diskstats"; }
# cgp PATH SOME_US FULL_US
cgp() { d="$w/sys/fs/cgroup/$1"; mkdir -p "$d"
  printf 'some avg10=0.00 avg60=0.00 avg300=0.00 total=%s\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=%s\n' "$2" "$3" > "$d/io.pressure"; }
field() { python3 -c "
import json
s=json.loads(open('$A/history.jsonl').read().splitlines()[-1])
print(json.dumps(s.get('$1', 'absent'), sort_keys=True))"; }
dstat 1000 0 100 100
cgp user.slice 0 0; cgp user.slice/app.scope 0 0; cgp user.slice/quiet.scope 0 0; cgp system.slice 0 0
for i in 1 2 3 4 5 6; do cgp many.slice/l$i.scope 0 0; done; cgp many.slice 0 0
rec 1000
dstat 1150 2 110 130
cgp user.slice 9000000 8000000; cgp user.slice/app.scope 9000000 7500000; cgp user.slice/quiet.scope 100000 0
rec 1015
eq "io: a device's busy share, counted once, without loop devices" "$(field disk)" \
  '{"nvme0n1": {"busy_pct": 1.0, "inflight": 2, "rd": 10, "wr": 30}}'
eq "io: the stalled leaf cgroup, not its parent, and not one under 1%" "$(field io_cgroups)" \
  '[{"cg": "user.slice/app.scope", "full_ms": 7500.0, "some_ms": 9000.0}]'
for i in 1 2 3 4 5 6; do cgp many.slice/l$i.scope $((i * 1000000)) 0; done; cgp many.slice 6000000 0
rec 1030
eq "io: at most five cgroups, largest first" \
  "$(field io_cgroups | python3 -c 'import json,sys; print(" ".join(c["cg"].split("/")[-1] for c in json.load(sys.stdin)))')" \
  "l6.scope l5.scope l4.scope l3.scope l2.scope"
s=$(MACHINE_SNAPSHOT_NOW=1030 python3 "$TOOL" since 5)
has "io: a window summary shows the device's busy share" "$s" "nvme0n1"
has "io: and the cgroups that held the I/O stall" "$s" "user.slice/app.scope"
python3 -c "
import json; p='$A/latest.json'; d=json.load(open(p)); d.pop('io_totals', None); json.dump(d, open(p, 'w'))"
dstat 99999 0 900 900; cgp user.slice/app.scope 99000000 0
rec 1045
eq "io: a previous sample without totals gives no growth" "$(field disk) $(field io_cgroups)" '"absent" "absent"'
rm -rf "$w/sys"; mkdir -p "$w/sys"

# 18) The GPU readings (macOS): `ioreg -r -d 1 -c IOAccelerator -a` lists each GPU as a plist dict
#     whose PerformanceStatistics carry the driver's utilization figures and a count of GPU
#     recoveries since boot. $MACHINE_SNAPSHOT_IOREG names a file that stands in for ioreg's output,
#     so the parsing and the window summary are tested here; tests/test-machine-snapshot-darwin.sh
#     reads the real ioreg. The fixture keeps the shape read on an M4 Mac on 2026-11-28: other keys
#     beside the statistics, and percentages as integers.
export MACHINE_SNAPSHOT_DIR="$w/state-gpu" MACHINE_SNAPSHOT_IOREG="$w/ioreg.plist"
reset; A="$MACHINE_SNAPSHOT_DIR"
# ioreg_fx DEVICE RENDERER TILER INUSE_BYTES RECOVERIES
ioreg_fx() { python3 -c "
import plistlib, sys
st = {'Alloc system memory': 3049291776, 'Device Utilization %': $1, 'Renderer Utilization %': $2,
      'Tiler Utilization %': $3, 'In use system memory': $4, 'recoveryCount': $5, 'SplitSceneCount': 0}
gpu = {'IOClass': 'AGXAcceleratorG16G', 'AGCInfo': {'fBusyCount': 0}, 'PerformanceStatistics': st}
sys.stdout.buffer.write(plistlib.dumps([gpu]))" > "$MACHINE_SNAPSHOT_IOREG"; }
ioreg_fx 0 0 0 13369344 0
rec 1000
ioreg_fx 41 37 12 268435456 2
rec 1015
eq "gpu: the driver's utilization, memory in use and recoveries are recorded" "$(field gpu)" \
  '{"device_pct": 41, "mem_mb": 256, "recoveries": 2, "renderer_pct": 37, "tiler_pct": 12}'
has "gpu: now shows it" "$(MACHINE_SNAPSHOT_NOW=1016 python3 "$TOOL" now)" "gpu device 41%"
printf 'not a plist' > "$MACHINE_SNAPSHOT_IOREG"
rec 1030
eq "gpu: unreadable output loses the figure, not the sample" "$(field gpu) $(hist_ts "$A")" \
  '"absent" 1015.0 1030.0'
ioreg_fx 95 90 20 268435456 3
rec 1045
s=$(MACHINE_SNAPSHOT_NOW=1046 python3 "$TOOL" since 5)
has "gpu: a window summary gives the mean, max and samples over 80%" "$s" \
  "device       mean  68.0%  max  95.0%  over 80%: 1 of 2"
has "gpu: and the recoveries within the window, not since boot" "$s" "GPU recoveries in the window: 1"
# A reboot restarts the count: 3, then 0 after the reboot, then 1 is one recovery, not -2.
ioreg_fx 10 10 10 268435456 0; rec 1060
ioreg_fx 10 10 10 268435456 1; rec 1075
has "gpu: a reboot inside the window counts from zero" \
  "$(MACHINE_SNAPSHOT_NOW=1076 python3 "$TOOL" between @1044 @1076)" "GPU recoveries in the window: 1"
unset MACHINE_SNAPSHOT_IOREG
lacks "gpu: a window with no GPU figure prints no GPU table" \
  "$(MACHINE_SNAPSHOT_NOW=1031 python3 "$TOOL" between @1029 @1031)" "GPU"

# 19) The leaf I/O reading: per sample, the largest "full" share among the recorded leaf cgroups
#     that --io-exclude does not match (default: Ghostty's scopes, whose io_uring loop reads as
#     stalled at idle), with its mean, max and samples over 10%. A sample with no such leaf reads 0.
export MACHINE_SNAPSHOT_DIR="$w/state-leaf"; reset; A="$MACHINE_SNAPSHOT_DIR"; mkdir -p "$A"
G=user.slice/app.slice/app-graphical.slice/app-sway-ghostty-1.scope
# lx TS 'CG:FULL_MS ...' : one 10-second history line whose io_cgroups hold those leaves
lx() { python3 -c "
import json, sys
cgs = [{'cg': c.rsplit(':', 1)[0], 'some_ms': float(c.rsplit(':', 1)[1]), 'full_ms': float(c.rsplit(':', 1)[1])}
       for c in sys.argv[2].split()]
print(json.dumps({'ts': 70000 + int(sys.argv[1]), 'interval': 10, 'load': ['1', '1', '1'], 'pressure': {},
  'disk': {'nvme0n1': {'busy_pct': 1.0, 'inflight': 0, 'rd': 0, 'wr': 0}}, 'io_cgroups': cgs, 'rows': []}))" "$1" "$2" \
  >> "$A/history.jsonl"; }
lx 10 "$G:6000 user.slice/a.scope:2000 user.slice/b.scope:1500"
lx 20 "$G:6000"
lx 30 "$G:6000 user.slice/a.scope:500"
s=$(MACHINE_SNAPSHOT_NOW=70030 python3 "$TOOL" since 5)
has "leaf io: Ghostty left out by default, the largest other leaf, 0 where none" "$s" \
  "largest leaf outside the excluded cgroups: mean   8.3%  max  20.0%  over 10%: 1 of 3"
has "leaf io: the default is named" "$s" "excluded: */app-*-ghostty-*.scope"
has "leaf io: the table marks the cgroup left out" "$s" "app-sway-ghostty-1.scope  (excluded)"
lacks "leaf io: and only that one" "$s" "a.scope  (excluded)"
s=$(MACHINE_SNAPSHOT_NOW=70030 python3 "$TOOL" since 5 --io-exclude '')
has "leaf io: '' excludes nothing" "$s" \
  "largest leaf outside the excluded cgroups: mean  60.0%  max  60.0%  over 10%: 3 of 3"
has "leaf io: and says so" "$s" "excluded: none"
s=$(MACHINE_SNAPSHOT_NOW=70030 python3 "$TOOL" between @70000 --io-exclude '*/a.scope' @70030)
has "leaf io: a glob replaces the default, on between too" "$s" \
  "largest leaf outside the excluded cgroups: mean  60.0%  max  60.0%  over 10%: 3 of 3"
s=$(MACHINE_SNAPSHOT_NOW=70030 python3 "$TOOL" since 5 --io-exclude '*/a.scope' --io-exclude '*ghostty*')
has "leaf io: repeated globs all apply" "$s" "mean   5.0%  max  15.0%  over 10%: 1 of 3"
err=$(MACHINE_SNAPSHOT_NOW=70030 python3 "$TOOL" since 5 --io-exclude 2>&1 >/dev/null)
has "leaf io: --io-exclude without a glob is an error" "$err" "--io-exclude takes a glob"

# 20) `peak`: the largest one-minute mean of one session's CPU over a window, in cores. The session's
#     CPU per sample is own + reaped of the rows whose session label names its pid, leaving out the
#     claude process's own row; a sample is capped at --cap cores before it is averaged; the mean is
#     of the sample and the three before it in the window (fewer when fewer exist).
# pk DIR TS 'PID:OWN:REAPED:LABEL ...' : one 10-second history line whose rows are those (LABEL has no spaces
#     here: `_` stands for the space inside a label such as `12_~/p`)
pk() { python3 -c "
import json, sys
rows = []
for r in sys.argv[3].split():
    pid, own, reaped, label = r.split(':', 3)
    rows.append({'pid': pid, 'comm': 'x', 'state': 'R', 'wchan': '', 'own': float(own), 'reaped': float(reaped),
                 'rss_mb': 1, 'cwd': '~/p', 'session': label.replace('_', ' '), 'args': 'x'})
print(json.dumps({'ts': int(sys.argv[2]), 'interval': 10, 'load': ['1', '1', '1'], 'pressure': {}, 'rows': rows}))" \
  "$1" "$2" "$3" >> "$1/history.jsonl"; }
peak() { MACHINE_SNAPSHOT_NOW=9999 python3 "$TOOL" peak "$@"; }
pj() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(d['peak_cores'], d['samples'])" "$1"; }
fresh() { export MACHINE_SNAPSHOT_DIR="$w/state-peak-$1"; mkdir -p "$MACHINE_SNAPSHOT_DIR"; P="$MACHINE_SNAPSHOT_DIR"; }

fresh a   # the session's own process is left out; its children count, own and reaped
pk "$P" 100 '12:50:0:12_~/p 40:10:5:12_~/p'
eq "peak: the claude process's own row is excluded; (10 + 5) / 10 s = 1.5 cores" \
  "$(pj "$(peak --session-pid 12 --from 0 --to 1000)")" "1.5 1"

fresh b   # pid 12 is not pid 123, in either label shape
pk "$P" 100 '40:30:0:123_~/q 41:10:0:12_~/p 42:5:0:run.sh_12_~/p 43:90:0:1_~/r 44:90:0:112_~/s'
eq "peak: a label for pid 123 (or 1, or 112) does not match pid 12; an anchor-prefixed label does" \
  "$(pj "$(peak --session-pid 12 --from 0 --to 1000)")" "1.5 1"

fresh c   # a sample over the cap is capped before it is averaged: (4 + 0 + 0 + 0) / 4, not (10 + 0 + 0 + 0) / 4
pk "$P" 100 '40:0:0:12_~/p'
pk "$P" 110 '40:0:0:12_~/p'
pk "$P" 120 '40:0:0:12_~/p'
pk "$P" 130 '40:100:0:12_~/p'
eq "peak: capped at --cap 4 before the mean" "$(pj "$(peak --session-pid 12 --from 0 --to 1000 --cap 4)")" "1.0 4"
eq "peak: a larger cap lets the sample through" "$(pj "$(peak --session-pid 12 --from 0 --to 1000 --cap 20)")" "2.5 4"

fresh d   # the one-minute mean, not the largest sample: one 4-core sample among seven
for i in 1 2 3 4 5 6 7; do
  [ "$i" = 4 ] && pk "$P" "$((100 + i * 10))" '40:40:0:12_~/p' || pk "$P" "$((100 + i * 10))" '40:0:0:12_~/p'
done
eq "peak: the mean of four samples, not the largest one" \
  "$(pj "$(peak --session-pid 12 --from 0 --to 1000 --cap 8)")" "1.0 7"

fresh e   # fewer than four samples: the mean of those there; and only samples inside the window
pk "$P" 100 '40:20:0:12_~/p'
pk "$P" 110 '40:40:0:12_~/p'
pk "$P" 500 '40:900:0:12_~/p'
eq "peak: two samples in the window average over two; one outside is left out" \
  "$(pj "$(peak --session-pid 12 --from 0 --to 200 --cap 8)")" "3.0 2"
eq "peak: a window holding no sample reports null and 0 samples" \
  "$(pj "$(peak --session-pid 12 --from 600 --to 700)")" "None 0"
eq "peak: a sample with none of the session's rows is zero cores, not absent" \
  "$(pj "$(peak --session-pid 99 --from 0 --to 200)")" "0.0 2"
err=$(peak --session-pid 12 --from 0 2>&1 >/dev/null); rc=$?
eq "peak: --to is required" "$rc" 1
has "peak: and says so" "$err" "usage: machine-snapshot peak"

# tree-cpu PID: one "pid own reaped" line per live process in PID's tree, in centiseconds, read
# straight from the process table (no state directory, no sample history). A caller that samples a
# tree twice sees a child that started and ended between its samples as growth in its parent's
# reaped figure, which `ps` cannot show (procps ignores `S`; macOS's `ps -S` adds nothing).
reset
proc 500 1 S "$(t 2)" "$(t 7)" 10 zsh /
proc 510 500 S "$(t 1)" 0 20 nx /
proc 520 510 R "$(t 3)" "$(t 1)" 30 node /
proc 530 1 R "$(t 9)" 0 40 other /
proc 540 1 S 0 0 50 bwrap /       # tree-cpu reads, it does not record: a sandbox does not refuse it
tc=$(python3 "$TOOL" tree-cpu 500); rc=$?
eq "tree-cpu: exit 0" "$rc" 0
eq "tree-cpu: the root, then its tree breadth-first, own and reaped in centiseconds" \
  "$(printf '%s\n' "$tc" | tr '\n' ';')" "500 200 700;510 100 0;520 300 100;"
lacks "tree-cpu: a process outside the tree is not listed" "$tc" "530 "
eq "tree-cpu: a root that is not running lists nothing, exit 0" \
  "$(python3 "$TOOL" tree-cpu 999; echo "rc=$?")" "rc=0"
err=$(python3 "$TOOL" tree-cpu 2>&1 >/dev/null); rc=$?
eq "tree-cpu: a pid is required" "$rc" 1
has "tree-cpu: and says so" "$err" "usage: machine-snapshot tree-cpu PID"

# 21) A sandboxed tree ends: bwrap's monitor exits without waiting for its init, so systemd --user
#     reaps the init with everything it reaped, and the shell above gets the monitor alone. 10 s were
#     counted while the node was alive; systemd's counter grows by 12, so 2 s are new. The shell
#     also reaped 4 s of an ordinary command, which must stay with it, and so in the session's peak.
# sandbox_tree: the table with the sandbox running
sandbox_tree() {
  reset
  proc 50 1 S 0 0 5 systemd / 0 '/usr/lib/systemd/systemd --user'
  proc 100 50 S "$(t 5)" 0 10 claude "$HOME/Devel/proj"
  proc 200 100 S 0 0 20 zsh "$HOME/Devel/proj"
  proc 300 200 S 0 0 30 bwrap "$HOME/Devel/proj"
  proc 301 300 S 0 0 30 bwrap "$HOME/Devel/proj"
  proc 400 301 R "$(t 10)" 0 40 node "$HOME/Devel/proj"
}
export MACHINE_SNAPSHOT_DIR="$w/state"; rm -rf "$w/state"
sandbox_tree; rec 5000
reset
proc 50 1 S 0 "$(t 12)" 5 systemd / 0 '/usr/lib/systemd/systemd --user'
proc 100 50 S "$(t 5)" 0 10 claude "$HOME/Devel/proj"
proc 200 100 S 0 "$(t 4)" 20 zsh "$HOME/Devel/proj"
rec 5015
eq "sandbox: systemd --user's reaped CPU excludes the ended tree" "$(last_row 50 reaped)" "2.0"
eq "sandbox: the shell above keeps what it reaped itself" "$(last_row 200 reaped)" "4.0"
eq "sandbox: peak counts the shell's 4 s, and none of systemd's" \
  "$(pj "$(peak --session-pid 100 --from 5001 --to 5015 --cap 16)")" "0.267 1"
# The shell and claude ended with it: still systemd --user.
rm -rf "$w/state"; sandbox_tree; rec 5000
reset
proc 50 1 S 0 "$(t 17)" 5 systemd / 0 '/usr/lib/systemd/systemd --user'
rec 5015
eq "sandbox: the whole session ended too, and every second counted is subtracted once" \
  "$(last_row 50 reaped)" "2.0"
# No systemd between the sandbox and pid 1: pid 1 reaps it, whatever its name.
rm -rf "$w/state"; sandbox_tree
proc 1 0 S 0 0 1 init /; proc 50 1 S 0 0 5 login /
rec 5000
reset
proc 1 0 S 0 "$(t 12)" 1 init /; proc 50 1 S 0 0 5 login /
proc 100 50 S "$(t 5)" 0 10 claude "$HOME/Devel/proj"
rec 5015
eq "sandbox: with no systemd ancestor, pid 1 is charged" "$(last_row 1 reaped)" "2.0"

# 22) An orphan inside a sandbox that is still running: a test runner's worker ends and leaves its
#     browser, which the sandbox's living init reaps when it ends, not the runner above the worker.
# orphan_tree: a session, its sandbox's monitor and init, the runner, the worker (1 s), the browser (10 s)
orphan_tree() {
  reset
  proc 50 1 S 0 0 5 systemd / 0 '/usr/lib/systemd/systemd --user'
  proc 100 50 S "$(t 5)" 0 10 claude "$HOME/Devel/proj"
  proc 300 100 S 0 0 30 bwrap "$HOME/Devel/proj"
  proc 301 300 S 0 0 30 bwrap "$HOME/Devel/proj"
  proc 400 301 S "$(t 3)" 0 40 node "$HOME/Devel/proj"
  proc 410 400 S "$(t 1)" 0 41 node "$HOME/Devel/proj"
  proc 420 410 R "$(t 10)" 0 42 browser "$HOME/Devel/proj"
}
# orphan_end INIT_REAPED RUNNER_REAPED: the worker and the browser have ended; the runner used 2 s more
orphan_end() {
  orphan_tree; rm -rf "$w/proc/410" "$w/proc/420"
  proc 301 300 S 0 "$1" 30 bwrap "$HOME/Devel/proj"
  proc 400 301 S "$(t 5)" "$2" 40 node "$HOME/Devel/proj"
}
rm -rf "$w/state"; orphan_tree; rec 5000
orphan_end "$(t 12)" "$(t 1)"; rec 5015
eq "orphan: the living init's reaped CPU excludes what was counted alive" "$(last_row 301 reaped)" "2.0"
eq "orphan: the runner's own CPU is untouched" "$(last_row 400 own)" "2.0"
eq "orphan: peak counts the runner's 2 s and the init's 2 new ones, (2 + 2) / 15 s" \
  "$(pj "$(peak --session-pid 100 --from 5001 --to 5015 --cap 16)")" "0.267 1"
# No orphan: the worker waited for its browser, so the runner's counter took it all, and the init's
# 4 s of other work stay whole.
rm -rf "$w/state"; orphan_tree; rec 5000
orphan_end "$(t 4)" "$(t 11)"; rec 5015
eq "orphan: with none, the init keeps what it reaped" "$(last_row 301 reaped)" "4.0"
# More credit than the init's counter grew by (it was read before it reaped): nothing goes below zero,
# and the living runner keeps its own CPU.
rm -rf "$w/state"; orphan_tree; rec 5000
orphan_end "$(t 3)" 0; rec 5015
eq "orphan: an init read too early shows no reaped CPU, never a negative figure" "$(last_row 301 reaped)" "absent"
eq "orphan: the session never falls below its living processes' own CPU" \
  "$(pj "$(peak --session-pid 100 --from 5001 --to 5015 --cap 16)")" "0.133 1"
# Outside a sandbox, systemd --user reaps the orphan.
rm -rf "$w/state"
orphan_tree; proc 300 100 S 0 0 30 zsh "$HOME/Devel/proj"; proc 301 300 S 0 0 30 zsh "$HOME/Devel/proj"
rec 5000
orphan_end 0 "$(t 1)"; proc 300 100 S 0 0 30 zsh "$HOME/Devel/proj"; proc 301 300 S 0 0 30 zsh "$HOME/Devel/proj"
proc 50 1 S 0 "$(t 12)" 5 systemd / 0 '/usr/lib/systemd/systemd --user'
rec 5015
eq "orphan: outside a sandbox, systemd --user's figure excludes it" "$(last_row 50 reaped)" "2.0"

echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
