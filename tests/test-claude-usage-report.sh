#!/usr/bin/env bash
# test-claude-usage-report.sh -- contract tests for claude-usage-report.
#
# Builds fixture transcripts in a temp tree (CLAUDE_PROJECTS_DIR) and asserts exact figures. The
# cases that matter: a streamed message is written as several records with cumulative usage and must
# count once at each field's maximum; subagent transcripts count apart from the main session; a
# worktree cwd folds into its repository; and no message text ever reaches the output.
#
# Clock: CLAUDE_USAGE_NOW (epoch seconds) is "now"; 2026-10-17T12:00:00Z. TZ is pinned.
#
# Run: sh ~/.local/share/chezmoi/tests/test-claude-usage-report.sh
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
TOOL="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_claude-usage-report"

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass+1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }
eq() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (expected '$3', got '$2')"; fi; }
has() { if printf '%s\n' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no '$3' in: $2)"; fi; }
lacks() { if printf '%s\n' "$2" | grep -qF -- "$3"; then no "$1 ('$3' present)"; else ok "$1"; fi; }

command -v python3 >/dev/null 2>&1 || { echo "FAIL: python3 is required"; exit 1; }

w=$(mktemp -d "$_TMP/test-claude-usage-report.XXXXXX"); trap 'rm -rf "$w"' EXIT
export HOME="$w/home" CLAUDE_PROJECTS_DIR="$w/projects" CLAUDE_USAGE_HISTORY="$w/history.jsonl"
export CLAUDE_USAGE_NOW=1792238400 TZ=UTC
mkdir -p "$HOME" "$CLAUDE_PROJECTS_DIR"

# Fixture builder. rec FILE ID MODEL TS OUT CR IN CC [CWD] [SIDECHAIN_AGENT]
cat > "$w/mk.py" <<'PY'
import json, sys
f, mid, model, ts, out, cr, inp, cc = sys.argv[1:9]
cwd = sys.argv[9] if len(sys.argv) > 9 else ""
agent = sys.argv[10] if len(sys.argv) > 10 else ""
r = {"type": "assistant", "timestamp": ts, "sessionId": "sess1",
     "message": {"id": mid, "model": model,
                 "content": [{"type": "text", "text": "SECRETPLANT-do-not-print"}],
                 "usage": {"input_tokens": int(inp), "output_tokens": int(out),
                           "cache_creation_input_tokens": int(cc),
                           "cache_read_input_tokens": int(cr)}}}
if cwd: r["cwd"] = cwd
if agent: r["isSidechain"] = True; r["agentId"] = agent
open(f, "a").write(json.dumps(r) + "\n")
PY
rec() { python3 "$w/mk.py" "$@"; }

A="$CLAUDE_PROJECTS_DIR/-home-a"; B="$CLAUDE_PROJECTS_DIR/-home-b"
mkdir -p "$A/sess1/subagents" "$B"
WT="$HOME/Devel/a/.worktrees/w1/sub"
# Project A, main session: m1 streamed in 3 records, out peaks in the MIDDLE one (max, not last).
rec "$A/sess1.jsonl" m1 claude-opus 2026-10-16T10:00:00Z 10 1000 1 0 "$WT"
rec "$A/sess1.jsonl" m1 claude-opus 2026-10-16T10:00:01Z 100 2000 5 300 "$WT"
rec "$A/sess1.jsonl" m1 claude-opus 2026-10-16T10:00:02Z 50 2000 5 300 "$WT"
rec "$A/sess1.jsonl" m2 claude-sonnet 2026-10-16T11:00:00Z 20 500 2 0 "$HOME/Devel/a"
rec "$A/sess1.jsonl" syn '<synthetic>' 2026-10-16T11:30:00Z 0 0 0 0 "$HOME/Devel/a"
printf 'this is not json {{{\n{"type":"assistant","timestamp":"2026-10-16T11:40:00Z"}\n{"type":"user","message":{"content":"SECRETPLANT-user"}}\n' >> "$A/sess1.jsonl"
# Subagents of that session.
rec "$A/sess1/subagents/agent-x1.jsonl" m3 claude-sonnet 2026-10-16T10:30:00Z 7 100 0 0 "$WT" x1
rec "$A/sess1/subagents/agent-x1.jsonl" m3 claude-sonnet 2026-10-16T10:30:01Z 7 150 0 0 "$WT" x1
printf '{"agentType":"Explore","description":"SECRETPLANT-meta"}\n' > "$A/sess1/subagents/agent-x1.meta.json"
rec "$A/sess1/subagents/agent-x2.jsonl" m4 claude-haiku 2026-10-16T10:40:00Z 3 10 0 0 "$WT" x2
# Project C: a cwd below a repository root (it has a .git entry) folds up to the root.
C="$CLAUDE_PROJECTS_DIR/-home-c"; mkdir -p "$C" "$HOME/Devel/c/.git" "$HOME/Devel/c/pkg/deep"
rec "$C/s3.jsonl" c1 claude-opus 2026-10-16T09:00:00Z 5 5 0 0 "$HOME/Devel/c/pkg/deep"
rec "$C/s3.jsonl" c2 claude-opus 2026-10-16T09:01:00Z 5 5 0 0 "$HOME/Devel/c/.worktrees/x/pkg"
# A real linked worktree holds a `.git` file, so the ancestor walk alone would stop AT it.
mkdir -p "$HOME/Devel/c/.claude/worktrees/y/pkg"; printf 'gitdir: x\n' > "$HOME/Devel/c/.claude/worktrees/y/.git"
rec "$C/s3.jsonl" c3 claude-opus 2026-10-16T09:02:00Z 5 5 0 0 "$HOME/Devel/c/.claude/worktrees/y/pkg"
rec "$C/s3.jsonl" c4 claude-opus 2026-10-16T09:03:00Z 5 5 0 0 "$HOME/Devel/c/.claude/worktrees"
# Project B has no cwd (falls back to the key name): one record in window, one ten days ago.
rec "$B/s2.jsonl" b1 claude-opus 2026-10-14T20:00:00Z 1000 4000 0 0
rec "$B/s2.jsonl" b2 claude-opus 2026-10-05T10:00:00Z 9999 9999 9 9

# History: 10-16 starts at 40%, ends at 55%; 10-15 has two lines.
python3 - "$CLAUDE_USAGE_HISTORY" <<'PY'
import json, sys, calendar, time
def ep(s): return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
rows = [("2026-10-15T09:00:00Z", 10, 30), ("2026-10-15T20:00:00Z", 80, 38),
        ("2026-10-16T08:00:00Z", 20, 40), ("2026-10-16T18:00:00Z", 60, 55)]
with open(sys.argv[1], "w") as f:
    for t, five, seven in rows:
        f.write(json.dumps({"ts": ep(t), "five_hour_pct": five, "seven_day_pct": seven}) + "\n")
    f.write("garbage\n")
PY

# jq-less extraction from the JSON output: js 'python expr over d' [args...]
js() { e=$1; shift; python3 "$TOOL" --json "$@" | python3 -c "import json,sys; d=json.load(sys.stdin); print($e)"; }

echo "claude-usage-report:"

# 1) Dedup: m1 counts once at the per-field max; project A main = m1 + m2.
eq "dedup: output max, not sum or last" "$(js "d['projects']['~/Devel/a']['main']['output']")" 120
eq "dedup: cache-read" "$(js "d['projects']['~/Devel/a']['main']['cache_read']")" 2500
eq "dedup: cache-creation" "$(js "d['projects']['~/Devel/a']['main']['cache_creation']")" 300
eq "dedup: input" "$(js "d['projects']['~/Devel/a']['main']['input']")" 7
eq "dedup: messages (synthetic, no-usage skipped)" "$(js "d['projects']['~/Devel/a']['main']['messages']")" 2

# 2) Subagent split, spawn count, project fold.
eq "split: subagent output" "$(js "d['projects']['~/Devel/a']['subagent']['output']")" 10
eq "split: subagent cache-read (max of cumulative)" "$(js "d['projects']['~/Devel/a']['subagent']['cache_read']")" 160
eq "split: subagent messages" "$(js "d['projects']['~/Devel/a']['subagent']['messages']")" 2
eq "split: distinct subagents" "$(js "d['projects']['~/Devel/a']['subagents_spawned']")" 2
eq "fold: worktree cwd merged into repo (one project row for A)" "$(js "sorted(d['projects'])")" "['-home-b', '~/Devel/a', '~/Devel/c']"
eq "fold: subdirectory and worktree both reach the .git root" "$(js "d['projects']['~/Devel/c']['main']['messages']")" 4
eq "fold: model mix" "$(js "d['projects']['~/Devel/a']['models']")" "{'claude-haiku': 1, 'claude-opus': 1, 'claude-sonnet': 2}"
eq "fallback: no cwd uses key name" "$(js "d['projects']['-home-b']['main']['output']")" 1000

# 3) Windows.
eq "window: default 7 days excludes the 10-day-old record" "$(js "d['projects']['-home-b']['main']['messages']")" 1
eq "window: --days 30 includes it" "$(js "d['projects']['-home-b']['main']['messages']" --days 30)" 2
eq "window: --since 2026-10-15 drops B" "$(js "sorted(d['projects'])" --since 2026-10-15)" "['~/Devel/a', '~/Devel/c']"
eq "window: --since 2026-10-14 keeps B" "$(js "sorted(d['projects'])" --since 2026-10-14)" "['-home-b', '~/Devel/a', '~/Devel/c']"

# 4) Days, local time.
eq "days: UTC buckets" "$(js "sorted(d['days'])")" "['2026-10-14', '2026-10-16']"
eq "days: UTC totals for 10-16 (main out)" "$(js "d['days']['2026-10-16']['main']['output']")" 140
eq "days: local time (Tokyo moves B to 10-15)" "$(TZ=Asia/Tokyo js "sorted(d['days'])")" "['2026-10-15', '2026-10-16']"

eq "days: by_model rows sum to each day's main and subagent totals" "$(js "all(sum(m[side][k] for m in v['by_model'].values()) == v[side][k] for v in d['days'].values() for side in ('main', 'subagent') for k in v[side])")" True
eq "days: by_model carries the right model (opus main output on 10-16, all projects)" "$(js "d['days']['2026-10-16']['by_model']['claude-opus']['main']['output']")" 120
eq "days: by_model keeps a model's other side empty (opus has no subagent output)" "$(js "d['days']['2026-10-16']['by_model']['claude-opus']['subagent']['output']")" 0
eq "days: by_model haiku subagent output" "$(js "d['days']['2026-10-16']['by_model']['claude-haiku']['subagent']['output']")" 3
eq "days: by_model subagent model (sonnet subagent output on 10-16)" "$(js "d['days']['2026-10-16']['by_model']['claude-sonnet']['subagent']['output']")" 7

# 5) Subagent groups.
eq "types: Explore from meta.json" "$(js "d['subagents']['by_type']['Explore']['count']")" 1
eq "types: missing meta is unknown" "$(js "d['subagents']['by_type']['unknown']['count']")" 1
eq "types: tokens per type" "$(js "d['subagents']['by_type']['Explore']['output']")" 7
eq "types: by model" "$(js "d['subagents']['by_model']['claude-haiku']['output']")" 3

# 6) Sessions: top by cache-read + output, subagents included.
eq "sessions: ranked by cache-read + output" "$(js "[s['session'] for s in d['sessions']]")" "['s2', 'sess1', 's3']"
eq "sessions: rank figure includes subagents" "$(js "d['sessions'][1]['cache_read_plus_output']")" 2790
eq "sessions: subagent count" "$(js "d['sessions'][1]['subagents']")" 2
eq "sessions: first timestamp" "$(js "d['sessions'][1]['first']")" 2026-10-16T10:00:00Z
eq "sessions: last timestamp" "$(js "d['sessions'][1]['last']")" 2026-10-16T11:00:00Z
eq "sessions: model mix" "$(js "d['sessions'][1]['models']")" "{'claude-haiku': 1, 'claude-opus': 1, 'claude-sonnet': 2}"
eq "sessions: all listed (under 10)" "$(js "len(d['sessions'])")" 3

# 7) History.
eq "history: first seven-day on 10-16" "$(js "d['limits']['2026-10-16']['seven_day_first']")" 40
eq "history: last seven-day on 10-16" "$(js "d['limits']['2026-10-16']['seven_day_last']")" 55
eq "history: delta" "$(js "d['limits']['2026-10-16']['seven_day_delta']")" 15
eq "history: max five-hour on 10-15" "$(js "d['limits']['2026-10-15']['five_hour_max']")" 80
rm -f "$CLAUDE_USAGE_HISTORY"
eq "history absent: json null" "$(js "d['limits']")" None
out=$(python3 "$TOOL"); rc=$?
eq "history absent: exit 0" "$rc" 0
has "history absent: one-line note" "$out" "no usage history"

# 8) Human output.
has "human: project row" "$out" "~/Devel/a"
has "human: thousands separator" "$out" "2,500"
has "human: explains cache-read" "$out" "cache-read"
has "human: states the blind spot" "$out" "price"
lacks "human: no transcript text" "$out" "SECRETPLANT"
all=$(python3 "$TOOL" --days 30; python3 "$TOOL" --json --days 30)
lacks "no text anywhere (json too, meta description too)" "$all" "SECRETPLANT"

# 8b) Cache-write TTL split: message.usage.cache_creation carries ephemeral_5m/1h counts. A message
# without that object falls back by side (main -> 1h, subagent -> 5m). Own tree, so section 1-7 figures hold.
T="$w/ttl"; mkdir -p "$T/-home-t/sess9/subagents"
cat > "$w/mk-ttl.py" <<'PY'
import json, sys
f, mid, model, cc, five, one = sys.argv[1:7]
agent = sys.argv[7] if len(sys.argv) > 7 else ""
u = {"input_tokens": 0, "output_tokens": 1, "cache_read_input_tokens": 0,
     "cache_creation_input_tokens": int(cc)}
if five != "-":
    u["cache_creation"] = {"ephemeral_5m_input_tokens": int(five), "ephemeral_1h_input_tokens": int(one)}
r = {"type": "assistant", "timestamp": "2026-10-16T10:00:00Z", "sessionId": "sess9", "cwd": "/w/t",
     "message": {"id": mid, "model": model, "usage": u}}
if agent: r["isSidechain"] = True; r["agentId"] = agent
open(f, "a").write(json.dumps(r) + "\n")
PY
ttl() { python3 "$w/mk-ttl.py" "$@"; }
# main m1 streamed: the 5m count peaks in the last record (max, not sum); m2 has no breakdown.
ttl "$T/-home-t/sess9.jsonl" m1 claude-opus 300 300 0
ttl "$T/-home-t/sess9.jsonl" m1 claude-opus 1000 1000 0
ttl "$T/-home-t/sess9.jsonl" m2 claude-opus 500 - -
ttl "$T/-home-t/sess9/subagents/agent-a.jsonl" s1 claude-sonnet 200 - - a
ttl "$T/-home-t/sess9/subagents/agent-b.jsonl" s2 claude-sonnet 400 0 400 b
jt() { e=$1; shift; CLAUDE_PROJECTS_DIR="$T" python3 "$TOOL" --json "$@" | python3 -c "import json,sys; d=json.load(sys.stdin); print($e)"; }
eq "ttl: main message with a 5m breakdown counts as 5m" "$(jt "d['projects']['/w/t']['main']['cache_creation_5m']")" 1000
eq "ttl: main message without breakdown falls back to 1h" "$(jt "d['projects']['/w/t']['main']['cache_creation_1h']")" 500
eq "ttl: streamed split counts once at the maximum" "$(jt "d['projects']['/w/t']['main']['cache_creation']")" 1500
eq "ttl: subagent without breakdown falls back to 5m" "$(jt "d['projects']['/w/t']['subagent']['cache_creation_5m']")" 200
eq "ttl: subagent with a 1h breakdown counts as 1h" "$(jt "d['projects']['/w/t']['subagent']['cache_creation_1h']")" 400
eq "ttl: split sums to the total (days)" "$(jt "(lambda x: x['cache_creation_5m'] + x['cache_creation_1h'] == x['cache_creation'])(d['days']['2026-10-16']['main'])")" True
eq "ttl: split in days, subagents" "$(jt "d['days']['2026-10-16']['subagent']['cache_creation_5m'], d['days']['2026-10-16']['subagent']['cache_creation_1h']")" "200 400"
eq "ttl: split in subagents by_model" "$(jt "(lambda g: (g['cache_creation_5m'], g['cache_creation_1h'], g['cache_creation']))(d['subagents']['by_model']['claude-sonnet'])")" "(200, 400, 600)"

# 8c) Per-minute rows (--minutes): own tree. A message is dated by its own timestamp, floored to the
# minute; rows are one per (minute, model, side), sorted, and sum to the days' by_model figures.
M="$w/minutes"; mkdir -p "$M/-home-m/sess5/subagents"
MF="$M/-home-m/sess5.jsonl"
rec "$MF" a1 claude-opus 2026-10-16T10:00:10Z 1 10 2 3 /w/m
rec "$MF" a2 claude-opus 2026-10-16T10:00:50Z 4 20 0 0 /w/m
rec "$MF" a3 claude-opus 2026-10-16T10:01:00Z 8 40 0 0 /w/m
rec "$MF" a4 claude-sonnet 2026-10-16T10:00:20Z 16 80 0 0 /w/m
rec "$M/-home-m/sess5/subagents/agent-q.jsonl" a5 claude-opus 2026-10-16T10:00:30Z 32 160 0 0 /w/m q
rec "$MF" a6 claude-opus 2026-10-16T14:59:59Z 64 320 0 0 /w/m
rec "$MF" a7 claude-opus 2026-10-16T15:00:00Z 128 640 0 0 /w/m
jm() { e=$1; shift; CLAUDE_PROJECTS_DIR="$M" python3 "$TOOL" --json --since 2026-10-01 "$@" | python3 -c "import json,sys; d=json.load(sys.stdin); print($e)"; }
eq "minutes: the columns" "$(jm "d['minute_fields']" --minutes)" "['t', 'model', 'side', 'messages', 'input', 'output', 'cache_read', 'cache_creation', 'cache_creation_5m', 'cache_creation_1h']"
eq "minutes: one row per minute, model and side, sorted by t, model, side" "$(jm "[(r[0] % 86400 // 60, r[1][7:], r[2], r[3]) for r in d['minutes']][:5]" --minutes)" "[(600, 'opus', 'main', 2), (600, 'opus', 'subagent', 1), (600, 'sonnet', 'main', 1), (601, 'opus', 'main', 1), (899, 'opus', 'main', 1)]"
eq "minutes: two messages in one minute sum (output)" "$(jm "d['minutes'][0][5]" --minutes)" 5
eq "minutes: cache-write columns of that row" "$(jm "d['minutes'][0][7:]" --minutes)" "[3, 0, 3]"
eq "minutes: t is a multiple of 60" "$(jm "all(r[0] % 60 == 0 for r in d['minutes'])" --minutes)" True
eq "minutes: without --minutes there are no minute keys" "$(jm "sorted(k for k in d if 'minute' in k)")" "[]"
with=$(CLAUDE_PROJECTS_DIR="$M" python3 "$TOOL" --json --since 2026-10-01 --minutes | python3 -c "import json,sys; d=json.load(sys.stdin); del d['minutes'], d['minute_fields']; print(json.dumps(d, indent=1))")
without=$(CLAUDE_PROJECTS_DIR="$M" python3 "$TOOL" --json --since 2026-10-01 | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps(d, indent=1))")
eq "minutes: minus its two keys the report is the one without --minutes" "$with" "$without"
cat > "$w/sum.py" <<'PY'
import json, sys, time
d = json.load(sys.stdin)
counts = ["messages", "input", "output", "cache_read", "cache_creation", "cache_creation_5m", "cache_creation_1h"]
got = {}
for r in d["minutes"]:
    day = time.strftime("%Y-%m-%d", time.localtime(r[0]))
    for k, v in zip(counts, r[3:]):
        got[(day, r[1], r[2], k)] = got.get((day, r[1], r[2], k), 0) + v
want = {(day, m, s, k): mm[s][k] for day, v in d["days"].items() for m, mm in v["by_model"].items()
        for s in ("main", "subagent") for k in counts}
print({k: v for k, v in got.items() if v} == {k: v for k, v in want.items() if v})
PY
sumcheck() { CLAUDE_PROJECTS_DIR="$M" python3 "$TOOL" --json --since 2026-10-01 --minutes | python3 "$w/sum.py"; }
eq "minutes: rows sum to each day's by_model counts (UTC)" "$(sumcheck)" True
eq "minutes: rows sum to each day's by_model counts (Tokyo)" "$(TZ=Asia/Tokyo sumcheck)" True
# 23:59:59 Tokyo is 14:59:59Z: it floors to 14:59 and stays on Tokyo's 10-16; 00:00:00 on the 17th is a1's neighbor a7.
eq "minutes: 23:59:59 local floors into its own minute and day" "$(TZ=Asia/Tokyo jm "[(r[0], __import__('time').strftime('%Y-%m-%d %H:%M', __import__('time').localtime(r[0]))) for r in d['minutes'] if r[0] >= 1792162740]" --minutes)" "[(1792162740, '2026-10-16 23:59'), (1792162800, '2026-10-17 00:00')]"
eq "minutes: the 23:59:59 message is not in the next day's output sum" "$(TZ=Asia/Tokyo jm "sum(r[5] for r in d['minutes'] if __import__('time').strftime('%Y-%m-%d', __import__('time').localtime(r[0])) == '2026-10-17')" --minutes)" 128
for bad in "--minutes" "--read --from 2026-10-16T00:00 --to 2026-10-17T00:00 --json --minutes" "--join --from 2026-10-16T00:00 --to 2026-10-17T00:00 --json --minutes" "--sessions --json --minutes"; do
  err=$(CLAUDE_PROJECTS_DIR="$M" python3 "$TOOL" $bad 2>&1 >/dev/null); rc=$?
  eq "minutes: refused with '$bad' (exit)" "$rc" 2
  has "minutes: refused with '$bad' (names the flag)" "$err" "--minutes"
done

# 9) Robustness and usage.
eq "malformed lines do not fail the run" "$(python3 "$TOOL" >/dev/null 2>&1; echo $?)" 0
python3 "$TOOL" --bogus >/dev/null 2>&1; eq "bad flag exits 2" "$?" 2
CLAUDE_PROJECTS_DIR="$w/nothing" python3 "$TOOL" >/dev/null 2>&1; eq "missing root exits 0" "$?" 0

echo
echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ] && echo PASS
[ "$fail" -eq 0 ]
