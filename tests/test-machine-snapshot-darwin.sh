#!/bin/sh
# run-all: serial
# Test: machine-snapshot on macOS, against the real kernel (it reads libproc, which cannot be faked
# the way /proc can). Runs on a Mac only; elsewhere it says so and exits 0.
#
# Why live and planted: the macOS reader decodes C structures by layout, and a wrong offset or unit
# does not fail, it yields plausible wrong numbers. So known work is planted and the figures are
# checked against it: a busy process (its own CPU), a parent whose busy child ends between two
# samples (the child's CPU must reach the parent as "reaped"), the process's working directory and
# command line, and `ps`'s independent CPU time for the same process.
set -eu
[ "$(uname -s)" = Darwin ] || { echo "skip: not macOS"; exit 0; }
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
ms=${MACHINE_SNAPSHOT_BIN:-$here/../${SOURCE_DIR}private_dot_local/bin/executable_machine-snapshot}
py=${PYTHON:-/usr/bin/python3}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/test-ms-darwin.XXXXXX")
# Stops, and waits for, those of the pids named that are running jobs of this shell, so still its own
# children. A pid that has ended may be another process's by now, and is not signaled.
stop_jobs() {
  for job in $(jobs -pr); do
    for named in "$@"; do
      if [ "$job" = "$named" ]; then kill "$job" 2>/dev/null || true; wait "$job" 2>/dev/null || true; fi
    done
  done
}
trap 'stop_jobs "${busy:-}" "${parent:-}"; rm -rf "$tmp"' EXIT
export MACHINE_SNAPSHOT_DIR="$tmp/state"
pass=0; fail=0
ok() { pass=$((pass + 1)); echo "  ok    $1"; }
bad() { fail=$((fail + 1)); echo "  FAIL  $1"; }
# A burn spends CPU time, not wall time: under the nightly's nice 10 on a loaded Mac, 3 s of wall
# time bought 2.34 s of CPU (2026-12-06), so a wall-time loop made the figure depend on the load.
burn() { "$py" -c "import time
while time.process_time() < $1: pass"; }

"$py" "$ms" record
mkdir -p "$tmp/work"
# Own CPU: 3 s of CPU in a busy loop, still alive at the second sample.
# The marker leads the script: a sample keeps the first 200 characters of a command line, and the
# Python executable's own path takes about 120 of them on a Mac.
(cd "$tmp/work" && exec "$py" -c "import time  # ms-darwin-busy-marker
while time.process_time() < 3.0: pass
open('$tmp/busy-done', 'w').close()
time.sleep(60)") &
busy=$!
# Reaped CPU: a parent shell whose child burns 2 s of CPU and ends before the second sample.
# Its TERM takes its `sleep` with it: killing the shell alone left the `sleep` running.
(trap '[ -z "${nap:-}" ] || kill "$nap" 2>/dev/null || true; exit 0' TERM
 burn 2.0; : > "$tmp/child-done"; sleep 60 & nap=$!; wait "$nap") &
parent=$!
# The second sample waits for both burns to finish (at least 5 s, at most 45), however loaded the
# machine is; a burn still running at 45 s is a failure the checks below report.
waited=0
while [ "$waited" -lt 5 ] || { [ "$waited" -lt 45 ] && ! { [ -e "$tmp/busy-done" ] && [ -e "$tmp/child-done" ]; }; }; do
  sleep 1; waited=$((waited + 1))
done
"$py" "$ms" record
ps_time=$(ps -o time= -p "$busy" | awk -F'[:.]' '{print $1 * 60 + $2 + $3 / 100}')

"$py" - "$MACHINE_SNAPSHOT_DIR/latest.json" "$busy" "$parent" "$ps_time" "$tmp/work" > "$tmp/verdicts" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
busy, parent, ps_time, work = sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5]
p, q = s["procs"].get(busy), s["procs"].get(parent)
def v(ok, msg): print(("ok " if ok else "BAD ") + msg)
v(s.get("interval") and 3 < s["interval"] < 60, f"an interval between samples ({s.get('interval')})")
v(p is not None, "the busy process is in the sample")
if p:
    v(2.4 <= p["own"] <= 3.6, f"busy process own CPU about 3 s (got {p['own']})")
    v(abs(p["own"] - ps_time) <= 0.6, f"own CPU agrees with ps ({p['own']} vs ps {ps_time})")
    v(p["cwd"].endswith("/work"), f"working directory read ({p['cwd']})")
    v("ms-darwin-busy-marker" in p["args"], "command line read")
    v(p["rss_mb"] > 0, f"resident memory read ({p['rss_mb']} MB)")
    v(p["state"] in ("R", "S"), f"state read ({p['state']})")
v(q is not None and 1.5 <= q["reaped"] <= 2.6,
  f"the ended child's CPU reached its parent as reaped (got {q and q['reaped']})")
pr = s["pressure"]
v(pr.get("memory_level") in (1, 2, 4), f"memory pressure level read ({pr.get('memory_level')})")
v("thermal_level" in pr and 0 <= pr["thermal_level"] <= 4, f"thermal level read ({pr.get('thermal_level')})")
v("swap_mb" in pr, "swap read")
v(len(s["load"]) == 3, "load read")
# The GPU, from ioreg: present on every Apple Silicon Mac, each percentage an integer 0 to 100.
g = s.get("gpu") or {}
v(all(isinstance(g.get(k), int) and 0 <= g[k] <= 100
      for k in ("device_pct", "renderer_pct", "tiler_pct")),
  f"GPU utilization read ({g or 'absent'})")
v(isinstance(g.get("recoveries"), int) and isinstance(g.get("mem_mb"), int),
  f"GPU recoveries and memory in use read ({g or 'absent'})")
PY
while IFS= read -r line; do
  case "$line" in ok\ *) ok "${line#ok }" ;; *) bad "${line#BAD }" ;; esac
done < "$tmp/verdicts"

"$py" "$ms" now > "$tmp/now" 2>&1 && grep -q "memory pressure level" "$tmp/now" && grep -q "gpu device" "$tmp/now" && ok "now prints" || bad "now: $(head -3 "$tmp/now")"
"$py" "$ms" since 5 > "$tmp/since" 2>&1 && grep -q "pressure (mean" "$tmp/since" && ok "since prints" || bad "since: $(head -3 "$tmp/since")"

# tree-cpu reads the same libproc figures without recording: the parent's line carries the ended
# child's CPU as reaped centiseconds (macOS's `ps -S` does not), and its live `sleep` follows it.
tc=$("$py" "$ms" tree-cpu "$parent")
reaped=$(printf '%s\n' "$tc" | awk -v p="$parent" '$1 == p {print $3}')
if [ -n "$reaped" ] && [ "$reaped" -ge 150 ] && [ "$reaped" -le 260 ]; then
  ok "tree-cpu: the ended child's CPU is the parent's reaped figure ($reaped cs)"
else bad "tree-cpu: parent's reaped figure about 200 cs (got '${reaped}' in: $tc)"; fi
[ "$(printf '%s\n' "$tc" | wc -l | tr -d ' ')" -ge 2 ] && ok "tree-cpu: lists the parent's live child" || bad "tree-cpu: no child line in: $tc"

stop_jobs "$busy" "$parent"
# A pid that has ended may be another process's by now. The stand-in for that process is started in a
# subshell, so it is no job of this shell.
other=$(sleep 10 >/dev/null 2>&1 & echo $!)
stop_jobs "$other"; sleep 0.5
if kill -0 "$other" 2>/dev/null; then ok "the cleanup leaves a pid that is no job of this shell"; kill "$other"
else bad "the cleanup signaled a process that is no job of this shell"; fi
echo "passed $pass, failed $fail"
[ "$fail" = 0 ]
