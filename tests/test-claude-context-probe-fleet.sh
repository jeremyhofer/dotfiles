#!/usr/bin/env bash
# Tests for `claude-context-probe --fleet`, against a stub `claude` that keeps its "sessions" in a
# state file, so nothing here starts a real background session or needs a login.
#
# The stub simulates: `--bg` (adds a row and writes a transcript under a fake HOME), `agents --json`
# (prints the rows; respawns a resumed session whose pid was killed), `rm`, `attach`, `-p` replies
# and `--version`. FAKE_MODE bends it:
#   normal      everything works
#   bgfail      `--bg` exits non-zero and creates nothing
#   nolist      `--bg` exits 0 but the session never appears in `agents --json`
#   noenv       the session's reply carries TMPDIR but not the settings-injected variable
#   rmkeeps     `rm` exits 0 but leaves the row listed
#   rmeats      `rm` removes the row and the session's transcript too
#   badword     `-p --model haiku` answers NOTOK, a reply with OK only inside a longer word
#   zombie      every session's process has exited but is not yet reaped (listed with a pid)
#   norespawn   a killed session is not brought back
#   bad1m       `-p --model opus[1m]` fails
#   noworkflow  the tool listing omits Workflow
#   exited      every listed row has state "exited"
#   noappend    a file passed with --append-system-prompt-file never reaches the session
#   appendlost  it reaches the launched session but not one resumed with --resume
#   appendneg   a session reports the codeword nothing references
#   untrusted   `--bg` refuses: "Workspace not trusted..."
# FAKE_PID=1 makes `agents --json` rows carry a pid, as on versions that list one.

_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")

PROBE="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_claude-context-probe"
pass=0; fail=0
has() { grep -q -- "$2" <<< "$1"; }
ok()  { printf '  ok   %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; fail=$((fail+1)); }

TMP=$(mktemp -d "$_TMP/test-claude-context-probe-fleet.XXXXXX") || exit 1
STATE="$TMP/state"; FHOME="$TMP/home"
# The stand-ins are children of stubs that have ended, so no shell holds their pids, and the system may
# give a recorded pid to another process. Each stand-in is a `sleep` under a name only this run has, as
# argv[0]; a pid is signaled only while it still carries that name, and not when `ps` cannot say.
export FAKE_STANDIN="ccprobe-standin:$TMP" FAKE_STANDIN_LIB="$TMP/standin.sh"
cat > "$FAKE_STANDIN_LIB" <<'EOF'
kill_standin() { case $(ps -ww -o command= -p "$1" 2>/dev/null) in "$FAKE_STANDIN "*) kill "$1" 2>/dev/null ;; esac; }
# Waits until the process just started has taken the name: until then kill_standin would pass it over.
settle() {
  local i=0 c
  while c=$(ps -ww -o command= -p "$1" 2>/dev/null) && [ "$i" -lt 500 ]; do
    case $c in "$FAKE_STANDIN "*) return ;; esac
    sleep 0.01; i=$((i+1))
  done
}
EOF
. "$FAKE_STANDIN_LIB"
# A zombie's parent (the zombie mode's stand-in for a process that never reaped its child) is killed too.
# The files are removed once read: their pids are not to be signaled twice.
reap_stub() { local p; [ -f "$STATE/rows" ] && while IFS='|' read -r _ _ pid _; do kill_standin "$pid"; done < "$STATE/rows"
  [ -f "$STATE/zparents" ] && while read -r p; do kill_standin "$p"; done < "$STATE/zparents"
  rm -f "$STATE/rows" "$STATE/zparents"; return 0; }
cleanup_stub() { reap_stub; rm -rf "$TMP"; }
trap cleanup_stub EXIT
# A trapped signal waits for the command in front to end, so the probe that is running starts no
# stand-in after the cleanup has read the files.
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

# The stub's shebang names bash by its path, found once here: `#!/usr/bin/env bash` made each of the
# suite's ~1,000 stub calls two launches (env, then bash) plus a PATH search by execve.
_bash=$(command -v bash) || { echo "FAIL: no bash on PATH"; exit 1; }
{ printf '#!%s\n' "$_bash"; cat <<'EOF'
S=$FAKE_STATE; mode=${FAKE_MODE:-normal}
. "$FAKE_STANDIN_LIB"
# Builtins wherever one does the job: this stub runs about 900 times a suite, and on a managed Mac
# each launch from a system path costs about 8 ms of security policy (/bin/mkdir, /usr/bin/touch,
# mv, wc, ps, 2026-12-05), which made the suite's launches most of its 194 s there.
[ -d "$S" ] || mkdir -p "$S"; : >> "$S/rows"; : >> "$S/log"
printf '%s\n' "$*" >> "$S/args"
pstate() { # a pid's process state (R, S, Z, ...), empty when it is gone
  st=
  if [ -r "/proc/$1/stat" ]; then
    # Linux: the first field after the parenthesized command name; read, not launched.
    read -r st < "/proc/$1/stat" 2>/dev/null; st=${st##*) }; st=${st%% *}
  else st=$(ps -o stat= -p "$1" 2>/dev/null); fi
}
alive() { # a listed pid is live when it exists and is not a zombie
  kill -0 "$1" 2>/dev/null || return 1
  local st; pstate "$1"
  case $st in Z*|'') return 1 ;; esac
}
spawn() {
  if [ "$mode" = zombie ]; then
    # a child that has exited, under a parent that never waits for it: the child stays a zombie
    local f; f=$(mktemp "$S/z.XXXXXX")
    bash -c 'true & echo $! > "$1"; echo $$ >> "$2"; exec -a "$3" sleep 60' _ "$f" "$S/zparents" "$FAKE_STANDIN" </dev/null >/dev/null 2>&1 &
    settle $!
    while [ ! -s "$f" ]; do sleep 0.01; done
    # Reported once the child has exited, not after a fixed 0.2 s: zombie mode makes one per
    # listing, so the fixed sleep was most of the suite's zombie section (14 s, 2026-12-05). Exited
    # reads Z here; under a tracer (launch-count's strace) the child is reaped and reads gone, which
    # the probe also reads as not live, so either ends the wait.
    local zp st i=0; read -r zp < "$f"
    while pstate "$zp"; case $st in Z*|'') false ;; *) [ $i -lt 200 ] ;; esac; do sleep 0.01; i=$((i+1)); done
    echo "$zp"
  else
    ( exec -a "$FAKE_STANDIN" sleep 300 ) </dev/null >/dev/null 2>&1 &
    settle $!; echo $!
  fi
}
list_rows() {
  local out="" first=1 id name pid sid cwd new="" changed=0
  while IFS='|' read -r id name pid sid cwd; do
    if [ "$mode" != norespawn ] && case $name in *-r) true ;; *) false ;; esac && ! alive "$pid"; then
      pid=$(spawn); changed=1
    fi
    new="$new$id|$name|$pid|$sid|$cwd
"
    [ $first -eq 1 ] || out="$out,"; first=0
    # The default rows carry exactly the keys measured on Claude Code 2.1.285 (no pid); FAKE_PID=1
    # adds one, for versions that list it.
    extra=""; [ "${FAKE_PID:-0}" = 1 ] && extra="\"pid\":$pid,"
    state=working; [ "$mode" = exited ] && state=exited
    out="$out{\"cwd\":\"$cwd\",\"id\":\"$id\",\"kind\":\"background\",${extra}\"name\":\"$name\",\"sessionId\":\"$sid\",\"startedAt\":\"2026-01-01T00:00:00Z\",\"state\":\"$state\"}"
  done < "$S/rows"
  # Rewritten (whole, then renamed into place) only when a respawn changed a pid.
  if [ $changed -eq 1 ]; then printf '%s' "$new" > "$S/rows.new"; mv "$S/rows.new" "$S/rows"; fi
  printf '[%s]\n' "$out"
}
case "${1:-}" in
  --version) echo "9.9.9 (Claude Code)" ;;
  agents) list_rows ;;
  rm)
    printf 'rm %s\n' "$2" >> "$S/log"
    while IFS='|' read -r id name pid sid cwd; do
      if [ "$id" = "$2" ] || [ "$name" = "$2" ]; then
        kill_standin "$pid"
        [ "$mode" = rmkeeps ] && printf '%s|%s|%s|%s|%s\n' "$id" "$name" "$pid" "$sid" "$cwd" >> "$S/rows.new"
        [ "$mode" = rmeats ] && rm -f "$FAKE_HOME/.claude/projects/proj/$sid.jsonl"
      else
        printf '%s|%s|%s|%s|%s\n' "$id" "$name" "$pid" "$sid" "$cwd" >> "$S/rows.new"
      fi
    done < "$S/rows"
    : >> "$S/rows.new"; mv "$S/rows.new" "$S/rows" ;;
  attach) printf 'attach %s\n' "$2" >> "$S/log"; sleep 60 ;;
  --bg)
    [ "$mode" = bgfail ] && { echo "launch failed" >&2; exit 1; }
    [ "$mode" = untrusted ] && { echo "Workspace not trusted. Run \`claude\` in $PWD once and accept the trust prompt, then retry." >&2; exit 1; }
    name=""; sid=""; settings=""; prompt=""; ap=""
    shift
    while [ $# -gt 0 ]; do
      case "$1" in
        -n) name=$2; shift 2 ;; --resume) sid=$2; shift 2 ;; --settings) settings=$2; shift 2 ;;
        --append-system-prompt-file) ap=$2; shift 2 ;;
        --model|--allowedTools) shift 2 ;; --) prompt=$2; break ;; *) prompt=$1; shift ;;
      esac
    done
    [ "$mode" = nolist ] && exit 0
    n=1; while IFS= read -r _; do n=$((n+1)); done < "$S/log"
    id="id$n"; newsid="sid$n"; pid=$(spawn)
    printf '%s|%s|%s|%s|%s\n' "$id" "$name" "$pid" "$newsid" "$PWD" >> "$S/rows"
    printf '%s|%s\n' "$name" "$PWD" >> "$S/cwds"
    printf 'created %s\n' "$id" >> "$S/log"
    sub=projects
    mkdir -p "$FAKE_HOME/.claude/$sub/proj"
    t="$FAKE_HOME/.claude/$sub/proj/$newsid.jsonl"
    printf '{"type":"user","message":"%s"}\n' "$prompt" > "$t"
    # The appended file, as the session sees it: given at launch, or carried over by a resume.
    if [ -n "$ap" ]; then printf '%s\n' "$ap" > "$S/append-$newsid"
    elif [ -n "$sid" ] && [ -f "$S/append-$sid" ] && [ "$mode" != appendlost ]; then cp "$S/append-$sid" "$S/append-$newsid"; fi
    case "$prompt" in
      *CCPROBE-LIST*)
        words=$(grep -o 'CCPROBE-[A-Z]*-[0-9]*' CLAUDE.md 2>/dev/null)
        [ -f "$S/append-$newsid" ] && [ "$mode" != noappend ] && words="$words $(grep -o 'CCPROBE-[A-Z]*-[0-9]*' "$(cat "$S/append-$newsid")")"
        [ "$mode" = appendneg ] && words="$words $(grep -o 'CCPROBE-[A-Z]*-[0-9]*' unreferenced.md)"
        printf '{"type":"assistant","message":"CCPROBE-LIST: %s"}\n' "$(echo $words)" >> "$t" ;;
      *'single word OK'*) printf '{"type":"assistant","message":"OK"}\n' >> "$t" ;;
    esac
    case "$prompt" in *printenv*)
      nonce=$(sed -n 's/.*"CCPROBE_ENV":"\([^"]*\)".*/\1/p' <<< "$settings")
      td=$(sed -n 's/.*"CLAUDE_CODE_TMPDIR":"\([^"]*\)".*/\1/p' <<< "$settings")
      if [ "$mode" = noenv ]; then reply="CCPROBE-FLEET: $td/claude-1000"; else reply="CCPROBE-FLEET: $nonce $td/claude-1000"; fi
      printf '{"type":"assistant","message":"%s"}\n' "$reply" >> "$t" ;;
    esac ;;
  -p)
    prompt=""; model=""
    while [ $# -gt 0 ]; do case "$1" in --model) model=$2; shift 2 ;; -p|--no-session-persistence) shift ;; --max-turns) shift 2 ;; *) prompt=$1; shift ;; esac; done
    case "$prompt" in
      *tools*) if [ "$mode" = noworkflow ]; then echo "Bash, Read, Agent, EnterWorktree, SendMessage, ListAgents"; else echo "Bash, Read, Agent, Workflow, EnterWorktree, SendMessage, ListAgents"; fi ;;
      *) [ "$mode" = bad1m ] && [ "$model" = 'opus[1m]' ] && { echo "model unavailable" >&2; exit 1; }
         [ "$mode" = badword ] && [ "$model" = haiku ] && { echo NOTOK; exit 0; }; echo OK ;;
    esac ;;
  *) exit 64 ;;
esac
EOF
} > "$TMP/claude"
chmod +x "$TMP/claude"
export CLAUDE_CONTEXT_PROBE_CLAUDE="$TMP/claude" FAKE_STATE="$STATE" FAKE_HOME="$FHOME"
# The stub answers at once, so a 1 s window polled every 0.1 s finds every row a working stub makes,
# and a failure case waits 1 s, not 3 polled once a second. No case reads what `attach` does (the
# verdict asks only whether the row outlives it), so the attach step waits for nothing.
export CLAUDE_CONTEXT_PROBE_FLEET_WAIT=1 CLAUDE_CONTEXT_PROBE_FLEET_POLL=0.1 CLAUDE_CONTEXT_PROBE_FLEET_ATTACH_WAIT=0
# Session temp dirs go under the suite's own scratch, which a sandbox can write; the default (/tmp)
# is checked once, below, where it can be written.
mkdir -p "$TMP/s"; export CLAUDE_CONTEXT_PROBE_SESSION_TMP_PARENT="$TMP/s"

run() { reap_stub; rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"; FAKE_MODE=$1 HOME="$FHOME" "$PROBE" --fleet 2>/dev/null; }
# Every session the stub created must have had `rm` called on it.
cleaned() {
  local id
  for id in $(sed -n 's/^created //p' "$STATE/log" 2>/dev/null); do
    grep -qx "rm $id" "$STATE/log" || return 1
  done
  return 0
}
row() { has "$1" "^  $2  *$3"; }

printf '\n== all-green stub (rows carry a pid) ==\n'
out=$(FAKE_PID=1 run normal); rc=$?
[ "$rc" -eq 0 ] && ok "exit status 0" || bad "green run exit status" "rc=$rc: $out"
has "$out" '^claude-context-probe --fleet: Claude Code 9.9.9' && ok "header names the tool, version" || bad "header" "$out"
has "$out" '^run with: claude-context-probe --fleet$' && ok "closing line names the command" || bad "closing line" "$out"
for r in bg-launch agents-json agents-pid agents-state settings-env tmpdir transcript attach resume-bg rm respawn; do
  row "$out" "$r" yes && ok "$r yes" || bad "$r not yes" "$out"
done
for m in haiku sonnet opus 'opus\[1m\]'; do
  row "$out" "model $m" yes && ok "model $m yes" || bad "model $m not yes" "$out"
done
for t in Agent Workflow EnterWorktree SendMessage ListAgents; do
  row "$out" "tool $t" present && ok "tool $t present" || bad "tool $t" "$out"
done
row "$out" 'tool Bash' 'present (run_in_background' && ok "Bash reported as present only" || bad "Bash row" "$out"
nonce=$(sed -n 's/.*"CCPROBE_ENV":"\([^"]*\)".*/\1/p' "$STATE/args" | head -n 1)
[ -n "$nonce" ] && ok "the stub saw a nonce in --settings" || bad "no nonce reached the stub" "$(cat "$STATE/args")"
tdir=$(sed -n 's/.*"CLAUDE_CODE_TMPDIR":"\([^"]*\)".*/\1/p' "$STATE/args" | head -n 1)
{ [ -n "$nonce" ] && has "$out" "$nonce"; } && bad "the nonce leaked into the output" "$out" || ok "no nonce in the output"
{ [ -n "$tdir" ] && has "$out" "$tdir"; } && bad "the tempdir leaked into the output" "$out" || ok "no tempdir in the output"
has "$out" "$TMP" && bad "a machine path leaked into the output" "$out" || ok "no path in the output"
has "$out" 'ccprobe-fleet' && bad "the session name leaked into the output" "$out" || ok "no session name in the output"
cleaned && ok "rm was called for every session created" || bad "a session was not removed" "$(cat "$STATE/log")"
[ -n "$tdir" ] && [ ! -e "$tdir" ] && ok "the temp dir is gone" || bad "temp dir left behind" "$tdir"
grep -q -- '--tools' "$STATE/args" && bad "--fleet ran a context session" || ok "--fleet runs only fleet checks"
grep -q -- '--bg -n ccprobe-fleet-' "$STATE/args" && ok "the session is named ccprobe-fleet-<nonce>" || bad "session name" "$(cat "$STATE/args")"

printf '\n== the probe plumbing ==\n'
rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"
err=$(FAKE_MODE=normal HOME="$FHOME" "$PROBE" --fleet 2>&1 >/dev/null)
has "$err" 'BrokenPipe' && bad "a listing helper wrote into a closed pipe" "$err" || ok "no broken-pipe noise on stderr"
# CLAUDE_CODE_TMPDIR longer than about 30 characters silently falls back to the default TMPDIR
# (measured 2026-09-28, fleet-canonicals' new_tmproot), which made the tmpdir row read `no` on a
# real run (2026-11-10, 2.1.322) when the probe's own path was 41 characters.
if ( d=$(mktemp -d /tmp/c-ccpt-XXXXXX 2>/dev/null) && rmdir "$d" ); then
  rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"
  FAKE_MODE=normal HOME="$FHOME" env -u CLAUDE_CONTEXT_PROBE_SESSION_TMP_PARENT "$PROBE" --fleet >/dev/null 2>&1
  td=$(sed -n 's/.*"CLAUDE_CODE_TMPDIR":"\([^"]*\)".*/\1/p' "$STATE/args" | head -n 1)
  [ -n "$td" ] && [ "${#td}" -le 22 ] && ok "the session temp dir is short enough to be honored (${#td} chars)" || bad "session temp dir too long" "${#td}: $td"
  [ -n "$td" ] && [ ! -e "$td" ] && ok "...and it is removed" || bad "session temp dir left behind" "$td"
else
  printf '  skip the session temp dir length: /tmp cannot be written here (an agent sandbox)\n'
fi

printf '\n== an appended system-prompt file ==\n'
out=$(run normal)
row "$out" append-launch yes && row "$out" append-resume yes && ok "append-launch and append-resume yes when the file reaches both" || bad "append rows on a green stub" "$out"
grep -q -- '--append-system-prompt-file' "$STATE/args" && ok "the launch passes the file" || bad "no append flag" "$(cat "$STATE/args")"
grep -- '--resume' "$STATE/args" | grep -q -- '--append-system-prompt-file' && bad "a resume passed the file again" "$(cat "$STATE/args")" || ok "the resume does not pass the file again"
cleaned && ok "every append session removed" || bad "an append session left behind" "$(cat "$STATE/log")"
out=$(run noappend); rc=$?
row "$out" append-launch no && row "$out" append-resume no && [ "$rc" -ne 0 ] && ok "a file that never arrives reads no, exit non-zero" || bad "noappend" "rc=$rc: $out"
out=$(run appendlost)
row "$out" append-launch yes && row "$out" append-resume no && ok "a file lost on resume: launch yes, resume no" || bad "appendlost" "$out"
out=$(run appendneg)
row "$out" append-launch 'INVALID' && ok "the unreferenced codeword makes the row INVALID" || bad "appendneg" "$out"
out=$(run untrusted)
row "$out" bg-launch 'no (exit 1: Workspace not trusted' && has "$out" '^note: the background launch was refused for an untrusted workspace' \
  && ok "an untrusted workspace is named, with the --fleet-dir way out" || bad "untrusted" "$out"
row "$out" append-launch 'INCONCLUSIVE' && ok "the append rows are INCONCLUSIVE when nothing can launch" || bad "append rows without a launch" "$out"
fd="$TMP/trusted"; mkdir -p "$fd"; rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"
out=$(FAKE_MODE=normal HOME="$FHOME" "$PROBE" --fleet --fleet-dir "$fd" 2>/dev/null)
grep -q "^.*|$fd/ccprobe-fleet-" "$STATE/cwds" 2>/dev/null && ok "--fleet-dir starts the sessions inside DIR" || bad "--fleet-dir cwd" "$(cat "$STATE/cwds" 2>/dev/null)"
[ -z "$(ls -A "$fd")" ] && ok "--fleet-dir leaves DIR empty afterwards" || bad "--fleet-dir left files" "$(ls -A "$fd")"
has "$out" "$fd" && bad "--fleet-dir's path leaked into the output" "$out" || ok "no --fleet-dir path in the output"

printf '\n== rows as measured on 2.1.285: no pid ==\n'
out=$(run normal); rc=$?
row "$out" agents-json yes && ok "agents-json yes without a pid" || bad "agents-json needs no pid" "$out"
row "$out" agents-pid no && ok "agents-pid no" || bad "agents-pid" "$out"
row "$out" agents-state yes && ok "agents-state yes" || bad "agents-state" "$out"
row "$out" respawn 'INCONCLUSIVE (no pid to kill on this version)' && ok "respawn INCONCLUSIVE with no pid" || bad "respawn without pid" "$out"
for r in bg-launch settings-env tmpdir transcript attach resume-bg rm; do
  row "$out" "$r" yes && ok "$r yes without a pid" || bad "$r not yes without a pid" "$out"
done
[ "$rc" -eq 0 ] && ok "a version with no pid is not a failure: exit 0 when every other row is yes" || bad "exit status without a pid" "rc=$rc"
cleaned && ok "cleanup" || bad "cleanup" "$(cat "$STATE/log")"

printf '\n== rows that carry a pid ==\n'
out=$(FAKE_PID=1 run normal)
row "$out" agents-pid yes && row "$out" agents-state yes && ok "agents-pid yes when rows carry a pid" || bad "agents-pid with pid" "$out"

printf '\n== rows whose state says exited ==\n'
out=$(run exited)
row "$out" attach no && row "$out" resume-bg no && ok "an exited state is not live" || bad "exited state read as live" "$out"

printf '\n== --bg fails ==\n'
out=$(run bgfail); rc=$?
[ "$rc" -ne 0 ] && row "$out" bg-launch no && ok "bg-launch no, non-zero exit" || bad "bgfail" "rc=$rc: $out"
row "$out" bg-launch 'no (exit 1: launch failed)' && ok "bg-launch carries the exit code and the first line of stderr" || bad "bg-launch cause missing" "$out"
for r in agents-json agents-pid agents-state settings-env tmpdir transcript attach resume-bg rm respawn; do
  row "$out" "$r" 'INCONCLUSIVE (' && ok "$r INCONCLUSIVE" || bad "$r not INCONCLUSIVE" "$out"
done
row "$out" 'model haiku' yes && ok "independent rows still run" || bad "model row skipped" "$out"
cleaned && ok "cleanup after a failed launch" || bad "cleanup" "$(cat "$STATE/log")"

printf '\n== the session never lists ==\n'
out=$(run nolist); rc=$?
[ "$rc" -ne 0 ] && row "$out" bg-launch yes && row "$out" agents-json no && ok "agents-json no" || bad "nolist" "rc=$rc: $out"
row "$out" settings-env 'INCONCLUSIVE (' && ok "dependents INCONCLUSIVE" || bad "dependents" "$out"
grep -q '^rm ccprobe-fleet-' "$STATE/log" && ok "an unlisted session is removed by name" || bad "no rm by name" "$(cat "$STATE/log")"
# CLAUDE_CONTEXT_PROBE_FLEET_POLL sets how often a window polls; it is counted, not timed. This run
# listed 74 times at 0.1 s and 20 at the default 1 s (2026-12-05), whatever the load: a window's
# tries are a count. Over 40 says the interval was honored.
n_list=$(grep -c '^agents' "$STATE/args")
[ "$n_list" -gt 40 ] && ok "a 0.1 s poll interval polls ten times a second ($n_list listings)" \
  || bad "the poll interval was not honored" "$n_list listings, against about 74 at 0.1 s and 20 at 1 s"

printf '\n== the env is not delivered ==\n'
out=$(run noenv); rc=$?
row "$out" settings-env no && row "$out" tmpdir yes && ok "settings-env no, tmpdir still yes" || bad "noenv" "$out"
cleaned && ok "cleanup" || bad "cleanup" "$(cat "$STATE/log")"

printf '\n== rm leaves the row ==\n'
out=$(run rmkeeps); rc=$?
row "$out" rm no && ok "rm no" || bad "rmkeeps" "$out"

printf '\n== a killed session does not come back ==\n'
out=$(FAKE_PID=1 run norespawn); rc=$?
row "$out" respawn no && row "$out" rm yes && ok "respawn no" || bad "norespawn" "$out"
cleaned && ok "cleanup" || bad "cleanup" "$(cat "$STATE/log")"

printf '\n== rm takes the transcript with it ==\n'
out=$(run rmeats)
row "$out" rm no && ok "rm reads no when the transcript did not stay" || bad "rmeats" "$out"

printf '\n== a model whose reply holds OK only inside a longer word ==\n'
out=$(run badword)
row "$out" 'model haiku' no && row "$out" 'model sonnet' yes && ok "NOTOK is not an OK" || bad "badword" "$out"

printf '\n== the probe removes its own sessions'"'"' transcripts ==\n'
out=$(run normal)
[ -z "$(ls -A "$FHOME/.claude/projects/proj" 2>/dev/null)" ] && ok "no transcript is left behind" || bad "transcripts left behind" "$(ls -A "$FHOME/.claude/projects/proj")"

printf '\n== a listed process that has exited but is not reaped ==\n'
out=$(FAKE_PID=1 run zombie)
row "$out" attach no && ok "a zombie is not a live session" || bad "zombie read as live" "$out"
reap_stub

printf '\n== one model fails, one tool is missing ==\n'
out=$(run bad1m)
row "$out" 'model opus\[1m\]' no && row "$out" 'model opus' yes && ok "only the failing alias reads no" || bad "bad1m" "$out"
out=$(run noworkflow)
row "$out" 'tool Workflow' absent && row "$out" 'tool Agent' present && ok "an absent tool reads absent" || bad "noworkflow" "$out"

printf '\n== the respawn kill reads the process start time again ==\n'
# A pid cannot be made to change hands on demand: the probe runs in this process with a stand-in for its
# start-time read, and a recorder notes the SIGTERM its own code sends (to the stub's `sleep`).
terms() { # terms MODE: the SIGTERMs the probe sent, with a start time that is the same or differs each read
  reap_stub; rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"
  FAKE_PID=1 FAKE_MODE=normal HOME="$FHOME" python3 - "$PROBE" "$1" 2>/dev/null <<'PY'
import contextlib, importlib.machinery, importlib.util, io, itertools, os, signal, sys
loader = importlib.machinery.SourceFileLoader("probe", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("probe", loader))
sys.modules["probe"] = mod
loader.exec_module(mod)
sent = []
class Recorder:
    def __getattr__(self, name):
        return getattr(os, name)
    def kill(self, pid, sig):
        if sig == signal.SIGTERM:
            sent.append(pid)
        os.kill(pid, sig)
mod.os = Recorder()
count = itertools.count()
mod.proc_start = (lambda pid: "1") if sys.argv[2] == "same" else (lambda pid: str(next(count)))
with contextlib.redirect_stdout(io.StringIO()):
    mod.main(["--fleet"])
print(len(sent))
PY
}
n=$(terms same); [ "$n" = 1 ] && ok "the same process is sent the TERM" || bad "no TERM to an unchanged process" "sent: $n"
n=$(terms changed); [ "$n" = 0 ] && ok "a pid whose start time changed gets no signal" || bad "a changed pid was signaled" "sent: $n"
# The `ps` reading, which macOS takes, reached here by naming a proc directory that is not there.
read_ps=$(python3 - "$PROBE" "$TMP/no-proc" 2>&1 <<'PY'
import importlib.machinery, importlib.util, os, re, sys
loader = importlib.machinery.SourceFileLoader("probe", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("probe", loader))
sys.modules["probe"] = mod
loader.exec_module(mod)
first = mod.proc_start(os.getpid(), sys.argv[2])
dated = bool(re.fullmatch(r"\w{3} \w{3} +\d+ \d\d:\d\d:\d\d \d{4}", first))
print("ok" if dated and first == mod.proc_start(os.getpid(), sys.argv[2]) else "got %r" % first)
PY
)
[ "$read_ps" = ok ] && ok "ps gives one start time for one process where there is no proc" || bad "the ps reading of a start time" "$read_ps"
reap_stub

printf '\n== --help and --keep ==\n'
out=$("$PROBE" --help 2>&1)
has "$out" "fleet" && ok "--help documents --fleet" || bad "help" "$out"
rm -rf "$STATE" "$FHOME"; mkdir -p "$FHOME"
out=$(FAKE_MODE=normal HOME="$FHOME" "$PROBE" --fleet --keep 2>/dev/null)
kept=$(sed -n 's/^kept: //p' <<< "$out")
[ -n "$kept" ] && [ -d "$kept" ] && ok "--fleet --keep leaves the temp dir and prints it" || bad "keep" "$out"
rm -rf "$kept"
cleaned && ok "sessions are still removed with --keep" || bad "cleanup with --keep" "$(cat "$STATE/log")"

printf '\n== a recorded pid that now names another process is left alone ==\n'
# The pids in the stub's files outlive the stand-ins, so the system may give one to any process. Each
# case records a process this shell started, which is no stand-in, and cleans up.
running_job() { local p; for p in $(jobs -pr); do [ "$p" = "$1" ] && return 0; done; return 1; }
# Ends the process $1, a job of this shell; true when nothing but this KILL had signaled it.
spared() { running_job "$1" && kill -9 "$1" 2>/dev/null; wait "$1" 2>/dev/null; [ $? -eq 137 ]; }
# Starts that process, in $other, and waits until it is `sleep`: before the exec it is still a copy of
# this shell, whose own handlers would take a TERM.
unrelated() {
  local i=0
  sleep 30 </dev/null >/dev/null 2>&1 & other=$!
  while [ "$i" -lt 500 ]; do
    case $(ps -ww -o command= -p "$other" 2>/dev/null) in sleep\ *) return ;; esac
    sleep 0.01; i=$((i+1))
  done
}
rm -rf "$STATE" "$FHOME"; mkdir -p "$STATE" "$FHOME"
unrelated
printf 'idx|n|%s|s|d\n' "$other" > "$STATE/rows"
FAKE_MODE=normal "$TMP/claude" rm idx
spared "$other" && ok "the stub's rm leaves it running" || bad "the stub's rm signaled a process it did not start"
unrelated
printf 'idx|n|%s|s|d\n' "$other" > "$STATE/rows"
reap_stub
spared "$other" && ok "the cleanup leaves a row's pid running" || bad "the cleanup signaled a row's pid it did not start"
unrelated
echo "$other" > "$STATE/zparents"
reap_stub
spared "$other" && ok "the cleanup leaves a zombie parent's pid running" || bad "the cleanup signaled a parent it did not start"
# The control: a stand-in the stub did start is stopped.
rm -rf "$STATE" "$FHOME"; mkdir -p "$STATE" "$FHOME"
FAKE_MODE=normal HOME="$FHOME" "$TMP/claude" --bg -n ccprobe-fleet-x -- hi
IFS='|' read -r _ _ standin _ < "$STATE/rows"
kill -0 "$standin" 2>/dev/null; up=$?
reap_stub
i=0; while kill -0 "$standin" 2>/dev/null && [ "$i" -lt 500 ]; do sleep 0.01; i=$((i+1)); done
[ "$up" -eq 0 ] && ! kill -0 "$standin" 2>/dev/null && ok "the cleanup stops a stand-in the stub started" || bad "a stand-in survived the cleanup" "up=$up pid=$standin"

printf '\n== no stand-in outlives the suite ==\n'
reap_stub
# A stand-in's line starts with the name; awk's own line only carries it in an argument.
left() { ps -ww -A -o command= | awk -v n="$FAKE_STANDIN " 'index($0, n) == 1 { c++ } END { print c + 0 }'; }
i=0; while [ "$(left)" != 0 ] && [ "$i" -lt 100 ]; do sleep 0.05; i=$((i+1)); done
[ "$(left)" = 0 ] && ok "every stand-in was stopped" || bad "stand-ins left running" "$(left)"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
