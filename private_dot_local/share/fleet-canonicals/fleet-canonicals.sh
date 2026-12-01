#!/usr/bin/env bash
# fleet-canonicals — status, bring-up, and deduplication for the long-lived named session fleet.
#
# WHY. Named sessions are addressed by NAME, and a name resolves newest-wins. Taking one over
# therefore leaves the outgoing session alive and idle, holding nothing but a row in the sessions
# view — and nothing in that view distinguishes the stale row from the live one except a relative
# timestamp. After a few handovers the view stops answering the only question it is consulted for:
# is each expected session present exactly once? This tool answers that, launches the ones that are
# missing, and closes the duplicates a handover leaves behind.
#
# There is deliberately NO scheduler for resume-after-limit-reset: no timer, unit or cron entry a
# session arms on someone's behalf. One was built here and removed on measurement: a session resumed
# after an idle gap must rebuild its prompt cache at 2x input price, proportional to how deep the
# context is, so an installed "wait for the limit, then resume in place" systematizes the single most
# expensive thing a long session can do. What exists instead is deliberately lightweight: the verbs
# `wait-for-reset` and `resume-at` are plain foreground waits that install nothing (kill one and no
# trace survives). They wait for `--at <time>`, or for a 5-hour usage reset when this machine records
# one (see usage_reset_epoch); a weekly reset can be days away and is refused. `resume <name>` is a
# different thing: it wakes one named session, with no link to the limit. Bringing a canonical back
# after a stop is `up`, from a shallow start.
#
# THE MODEL IS THE FLEET RECORD. A canonical exists because a project in the per-repo record
# (~/Devel/mani.yaml, read only through `fleet-decl`) declares `canonical: <name>` with its
# companions -- canonicalIdentity, canonicalLaunchDir, canonicalLaunchModel, canonicalMachines, and
# optionally canonicalContext, the seat's standing-context record, see prepare_context, and
# canonicalLaunchSettings, its own Claude Code settings, see compose_settings -- and
# this machine runs it because its `hostname` is in canonicalMachines. Every launch is composed from
# those declarations; nothing per repository stores a launch. $CANONICAL_ROSTER, a file of one name
# per line, replaces the list of EXPECTED names (status, up, dedupe, down --all) and nothing else:
# a name on it that the record does not declare is refused at launch, not guessed.
#
# ON-DEMAND SEATS. Not every canonical should start on a bare `up`: some are always on, others are
# case by case. `canonicalAutostart: true|false` in the fleet record, else the config's
# `autostart-default` (true when unset), decides. The rule that makes it safe is that NOTHING which
# acts on seats without naming them may start one that is off: a bare `up` skips it, and `resume-at`
# (which runs a bare `up` after a usage reset) inherits that. Verbs that take a name (`refresh`,
# `resume`, a named `up`) act on exactly that seat, and the request queue only ever runs a verb with
# a name, so none of them can reach an unnamed optional seat. `dedupe`, `down --all`, `clean` and
# `wait-for-reset` start nothing, so they are not gated.
#
# THE DOMAIN'S OWN VALUES -- where placed handoffs go, which session places them, whether placing
# commits -- come from a config file the domain's private layer writes (see the CONFIGURATION block
# of the help), each overridable by an environment variable. With no file every value is unset and
# the verbs that need one say so; none of them falls back to a path on some particular machine.
#
# FAIL LOUD, NOT SILENT. If the sessions list cannot be obtained or does not parse, this exits 2
# rather than reporting a healthy fleet. A check that reports "all fine" because it could not look
# is worse than one that errors: it is trusted and wrong, in the direction that hides the problem.
#
# THE ENTRY POINT IS PYTHON. `fleet-canonicals` (private_dot_local/bin/executable_fleet-canonicals)
# runs the verbs it has ported in process and `exec`s this file, arguments unchanged, for the rest;
# the port moves verbs out of here a stage at a time. It sets FLEET_CANONICALS_ARGV0 to the path the
# tool was invoked as, and this file uses that where it would have used $0: its messages name that
# path, and the request queue is looked for beside it.
set -uo pipefail

AGENTS_CMD=${FLEET_AGENTS_JSON_CMD:-"claude agents --json"}
# The `claude` binary, for every call this tool makes to it: launch, row deletion (`rm`), wake
# (`attach`) and fork (`--resume`). Overridable for the same reason the agents listing is: a launch
# is the one action here that cannot be exercised for real in a test, and the composed command line
# is worth asserting rather than trusting -- a stub captures the model tier and prompt. ONE variable
# for one binary: when launches and row deletion had separate overrides, a test could stub the
# launch while `rm` still reached the real CLI.
claude_bin() { printf '%s\n' "${FLEET_CLAUDE_CMD:-claude}"; }
# The all-inclusive listing is a SEPARATE command string, not `$AGENTS_CMD --all`. The base command
# is overridable for testing and the override is a fixture reader (`cat some.json`), where appending
# a flag produces `cat some.json --all` and fails. So: when the base has been overridden, the same
# fixture answers both views; otherwise append the real flag.
if [ -n "${FLEET_AGENTS_JSON_ALL_CMD:-}" ]; then
  AGENTS_ALL_CMD=$FLEET_AGENTS_JSON_ALL_CMD
elif [ -n "${FLEET_AGENTS_JSON_CMD:-}" ]; then
  AGENTS_ALL_CMD=$AGENTS_CMD
else
  AGENTS_ALL_CMD="$AGENTS_CMD --all"
fi
FLEET_ROOT=${FLEET_ROOT:-"$HOME/Devel"}
# Handoff pointers live OUTSIDE every git repo, deliberately. A canonical's kickoff script used to
# bake its handoff path in, which meant park had to rewrite a file inside the canonical's own
# checkout -- a write a background session's isolation guard can refuse, and which then fails in
# the quietest possible way: the step is skipped, the script still launches, and it points at
# yesterday's handoff. A pointer under $XDG_STATE_HOME is subject to no guard and circumvents none.
FLEET_STATE=${FLEET_STATE:-"${XDG_STATE_HOME:-$HOME/.local/state}/fleet-canonicals"}
# Prefix under which every launched session's own temp root is created (see new_tmproot / rm_tmproot
# below). Overridable for the same reason the claude binary and AGENTS_CMD are: rm_tmproot's guard does a
# REAL filesystem check (exists, is a directory, is not a symlink) before deleting anything, and a
# test that wants to prove that guard actually protects a sibling directory needs to create and
# inspect real paths under this prefix without touching the real /tmp a production launch uses.
FLEET_TMPROOT_PREFIX=${FLEET_TMPROOT_PREFIX:-/tmp}

# Session transcripts. Read-only, and used for exactly one thing: recovering a session's TRUE start
# time, which the agents listing does not preserve across a resume. See session_true_start.
FLEET_TRANSCRIPT_DIR=${FLEET_TRANSCRIPT_DIR:-"$HOME/.claude/projects"}

die() { printf 'fleet-canonicals: %s\n' "$1" >&2; exit "${2:-2}"; }

# ---- configuration -------------------------------------------------------------
# The domain's own values, from one file in the XDG config directory, the same place the other
# per-machine tools of this kind read theirs. A domain's private layer writes it; nothing here
# writes it. One `key = value` per line; `#` starts a comment line; a leading `~/` is the home
# directory; when a key repeats, the last one wins. Each key has an environment variable that
# overrides it, so a test or a one-off run never has to edit the file.
#
#   handoffs         FLEET_HANDOFFS_DIR      directory `place` moves staged handoffs into
#   handoffs-search  FLEET_HANDOFFS_SEARCH   tree searched for a staged handoff's placed copy
#                                            (default: the handoffs directory)
#   hub              FLEET_HUB               the session that runs `place`, named in messages
#   place-commit     FLEET_PLACE_COMMIT      true: `place` commits the placed files in the git
#                                            repository holding the handoffs directory (default false)
#   stage-check      FLEET_STAGE_CHECK       an executable `stage` runs on each draft, with the
#                                            draft's path as its one argument; non-zero refuses
#
# NO DEFAULT NAMES A REAL PATH. A default pointing into one machine's notes would make every other
# machine's `status` search a tree that is not there, and `place` write into one.
FLEET_CONFIG=${FLEET_CANONICALS_CONFIG:-"${XDG_CONFIG_HOME:-$HOME/.config}/fleet-canonicals/config"}

# config_value ENVVAR KEY -- the variable when it is set and non-empty, else KEY from the file.
config_value() {
  local v="${!1:-}"
  if [ -z "$v" ] && [ -r "$FLEET_CONFIG" ]; then
    v=$(sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$FLEET_CONFIG" | tail -n 1 \
          | sed 's/[[:space:]]*$//')
  fi
  case "$v" in
    '~')   v=$HOME ;;
    '~/'*) v="$HOME/${v#\~/}" ;;
  esac
  printf '%s' "$v"
}

HANDOFFS_DIR=$(config_value FLEET_HANDOFFS_DIR handoffs)
HANDOFFS_SEARCH=$(config_value FLEET_HANDOFFS_SEARCH handoffs-search)
HANDOFFS_SEARCH=${HANDOFFS_SEARCH:-$HANDOFFS_DIR}
FLEET_HUB=$(config_value FLEET_HUB hub)
PLACE_COMMIT=$(config_value FLEET_PLACE_COMMIT place-commit)
STAGE_CHECK=$(config_value FLEET_STAGE_CHECK stage-check)
REMOTE_CONTROL=$(config_value FLEET_REMOTE_CONTROL remote-control)

# ---- the session-state snapshot -----------------------------------------------
# `fleet-canonicals snapshot`, run every 15 seconds OUTSIDE every sandbox by a timer, writes each
# seat's state (live, dead or unknown) to this file, so a reader inside a sandbox, where other
# sessions' processes are hidden and the sessions list can omit a running session, reads the state
# from where it is visible. status, up and clean read it:
#   - fresh (no older than snapshot-max-age): used, and `unknown` is reported as UNKNOWN, never MISSING;
#     a listed seat with no live process and no roster worker is `stopped`, reported LISTED-STOPPED;
#   - stale: the verb REFUSES, naming the timer, because an old snapshot reads as current;
#   - missing: the verb REFUSES too, naming how to enable the timer. Until 2026-11-17 a missing
#     snapshot fell back to the direct reads, which inside a sandbox read a live seat as MISSING
#     and invite a second launch; every machine now runs the timer, so a missing file means the
#     timer is off, not that the machine predates it.
# A seat a fresh snapshot does not list is read directly out of a sandbox, where its process is
# visible. From inside the sandbox that direct reading cannot see another session's process, so `status`
# reports such a seat UNKNOWN and `up` and `resume` refuse it, pointing at the request queue.
SNAPSHOT_FILE=${FLEET_SNAPSHOT_FILE:-"$FLEET_STATE/sessions.json"}
SNAPSHOT_MAX_AGE=$(config_value FLEET_SNAPSHOT_MAX_AGE snapshot-max-age)
SNAPSHOT_MAX_AGE=${SNAPSHOT_MAX_AGE:-45}
SNAP_USE=0
# Set to 1 only by `refresh` (which has run the handoff gate for that seat) and `init` (which has just
# written the first-launch handoff of a seat with no earlier session) around their own call of cmd_up. Assigned here so an inherited environment variable cannot skip the gate.
UP_GATE_DONE=0

# snapshot_gate VERB -- set SNAP_USE=1 for a fresh snapshot; die on a missing, unreadable or stale one.
snapshot_gate() {
  local taken age
  [ -e "$SNAPSHOT_FILE" ] || die "$1: no session snapshot ($SNAPSHOT_FILE), so a seat this session cannot see could be reported absent; refusing. Enable the snapshot timer: systemctl --user enable --now fleet-canonicals-snapshot.timer (macOS: the local.dotfiles.fleet-canonicals-snapshot LaunchAgent)"
  taken=$(jq -r '.takenAt // empty' "$SNAPSHOT_FILE" 2>/dev/null)
  case "$taken" in ''|*[!0-9]*) die "$1: the session snapshot $SNAPSHOT_FILE is unreadable; refusing rather than guessing. Check the snapshot timer (fleet-canonicals-snapshot)" ;; esac
  age=$(( $(date +%s) - taken ))
  [ "$age" -le "$SNAPSHOT_MAX_AGE" ] || die "$1: the session snapshot is ${age}s old (snapshot-max-age ${SNAPSHOT_MAX_AGE}s), so it may no longer describe the sessions; refusing. Is the snapshot timer running? systemctl --user status fleet-canonicals-snapshot.timer (macOS: launchctl print gui/\$(id -u)/local.dotfiles.fleet-canonicals-snapshot)"
  SNAP_USE=1
}

# snapshot_seat NAME -- "<state><TAB><why>" from a fresh snapshot, or nothing.
snapshot_seat() {
  [ "$SNAP_USE" = 1 ] || return 0
  jq -r --arg n "$1" '.seats[$n] // empty | [.state, .why] | @tsv' "$SNAPSHOT_FILE" 2>/dev/null
}

# snapshot_newer_record NAME -- is there a pid record that may be NAME and is newer than the snapshot? Needs
# snapshot_gate. A seat started after the snapshot reads `dead` in it and a sandbox cannot see its process,
# so a launch on that reading would start a duplicate; the pid records (~/.claude/sessions, Claude Code's
# own per-process files) are readable from a sandbox. `startedAt` is epoch milliseconds, `takenAt` seconds.
#   return 0, printing "pid N, started HH:MM:SS UTC": a record names NAME with a `startedAt` after `takenAt`.
#   return 2, printing "<file>": no such record, but a file that does not parse as JSON was modified after
#             `takenAt`. A record caught mid-write for a seat started since the snapshot looks exactly
#             like this, and its name cannot be read, so it may be this seat. Callers turn it into
#             UNKNOWN or a refusal, never into "absent"; the snapshot knows nothing of it (it is newer).
#             A parseable record naming NAME wins over an unreadable one.
#   return 1: neither. An unparseable file at or before `takenAt` is skipped: the snapshot's own read of
#             the records had the same chance to see it.
snapshot_newer_record() {
  local taken f got unreadable="" mt
  [ "$SNAP_USE" = 1 ] || return 1
  taken=$(jq -r '.takenAt // empty' "$SNAPSHOT_FILE" 2>/dev/null)
  case "$taken" in ''|*[!0-9]*) return 1 ;; esac
  for f in "${FLEET_PID_RECORD_DIR:-$HOME/.claude/sessions}"/*.json; do
    [ -f "$f" ] || continue
    # One jq per record: invalid JSON makes it exit non-zero, and an empty file (a record just created)
    # prints nothing and exits 0, so it is tested in the shell. Either is the unreadable case.
    got=$(jq -r --arg n "$1" --argjson t "$taken" \
      'select(type == "object" and .name == $n and (.startedAt | type) == "number" and .startedAt > ($t * 1000))
       | "pid \(.pid // "?"), started \(.startedAt / 1000 | floor | strftime("%H:%M:%S")) UTC"' "$f" 2>/dev/null)
    if [ $? -ne 0 ] || [ ! -s "$f" ]; then
      mt=$(file_mtime "$f") || mt=""
      case "$mt" in ''|*[!0-9]*) ;; *) [ -n "$unreadable" ] || [ "$mt" -le "$taken" ] || unreadable=$(basename "$f") ;; esac
      continue
    fi
    got=${got%%$'\n'*}
    [ -n "$got" ] && { printf '%s\n' "$got"; return 0; }
  done
  [ -n "$unreadable" ] && { printf '%s\n' "$unreadable"; return 2; }
  return 1
}

# newer_clause RC -- the reason snapshot_newer_record gave (its return status), in words for a refusal.
newer_clause() {
  if [ "$1" = 2 ]; then printf 'an unreadable pid record was written after the snapshot was taken, and it may name it'
  else printf 'a pid record names it and started after the snapshot was taken'; fi
}

# in_sandbox -- success when this process runs inside the Linux sandbox, where PID 1 is bwrap and other
# sessions' processes are hidden (the queue's in_sandbox() reads the same file; macOS is not detected,
# a known gap). FLEET_PROC_ROOT redirects /proc for tests.
in_sandbox() { [ "$(cat "${FLEET_PROC_ROOT:-/proc}/1/comm" 2>/dev/null)" = bwrap ]; }

# refuse_unlisted_by_snapshot VERB NAME -- for a seat this session's sessions list omits (the caller
# has found no row and no live holder): die when the snapshot, taken outside every sandbox, reads it
# live, unknown or stopped, or dead with a pid record started after the snapshot (snapshot_newer_record,
# which also reports a newer record it could not read); return 0 for dead or absent. Needs snapshot_gate to have run. The way
# forward named is the request queue, whose runner works outside every sandbox.
refuse_unlisted_by_snapshot() {
  local verb=$1 name=$2 sst="" swhy="" newer nrc
  IFS=$'\t' read -r sst swhy <<<"$(snapshot_seat "$name")"
  case "$sst" in
    live)    die "$verb: '$name' is not in the sessions list here, but the session snapshot shows it running: $swhy
  A sandbox hides it from this session, which therefore cannot stop it. Ask the runner, which works
  outside every sandbox (if it stopped since the snapshot was taken, retry after the next one):
      fleet-canonicals request $verb $name --reason '<why>'" ;;
    unknown) die "$verb: '$name' is UNKNOWN in the session snapshot ($swhy); not stopping or starting a seat whose state cannot be read.
  Retry after the next snapshot, or ask the runner: fleet-canonicals request $verb $name --reason '<why>'" ;;
    stopped) die "$verb: '$name' is not running, but the sessions list outside this sandbox still shows it ($swhy).
  Only a $verb that can see that row can close it. Ask the runner:
      fleet-canonicals request $verb $name --reason '<why>'" ;;
    dead)    newer=$(snapshot_newer_record "$name"); nrc=$?
             if [ "$nrc" != 1 ]; then
               die "$verb: '$name' reads dead in the session snapshot, but $(newer_clause "$nrc") ($newer).
  It may be running; a sandbox cannot see its process, so this session would not know. Ask the runner,
  or retry after the next snapshot:
      fleet-canonicals request $verb $name --reason '<why>'"
             fi ;;
    '')      newer=$(snapshot_newer_record "$name"); nrc=$?
             if [ "$nrc" = 2 ]; then
               die "$verb: '$name' is not in the session snapshot, and $(newer_clause 2) ($newer).
  Retry after the next snapshot, or ask the runner: fleet-canonicals request $verb $name --reason '<why>'"
             fi ;;
  esac
}

# Context use. The snapshot records each live seat's context use (tokens in its last reply's prompt
# against its window; how it is read is in fleet-canonicals-queue, "context use"). The flag is
# graded, because the rule is: Jeremy, 2026-11-10 13:11, "proactively after context passes 50%,
# can assess when it makes sense to do a refresh, it doesn't need to be forced, but should be more
# critical as you get higher". The director's sweep applies it in bands, and `status` names them:
#   CONTEXT-WATCH     context-watch-pct (50) up to high: refresh at the next natural boundary
#   CONTEXT-HIGH      context-high-pct (65) up to critical: park at the end of the current step
#   CONTEXT-CRITICAL  context-critical-pct (80) and above: park now
# A single flag from 50% read as "refresh now" to anyone scanning the column. The flags are
# advisory: they do not change status's exit code, which reports seats that are broken, not seats
# due for a refresh.
CONTEXT_WATCH_PCT=$(config_value FLEET_CONTEXT_WATCH_PCT context-watch-pct)
CONTEXT_HIGH_PCT=$(config_value FLEET_CONTEXT_HIGH_PCT context-high-pct)
CONTEXT_CRITICAL_PCT=$(config_value FLEET_CONTEXT_CRITICAL_PCT context-critical-pct)
case "$CONTEXT_WATCH_PCT" in ''|*[!0-9]*) CONTEXT_WATCH_PCT=50 ;; esac
case "$CONTEXT_HIGH_PCT" in ''|*[!0-9]*) CONTEXT_HIGH_PCT=65 ;; esac
case "$CONTEXT_CRITICAL_PCT" in ''|*[!0-9]*) CONTEXT_CRITICAL_PCT=80 ;; esac

# snapshot_context NAME -- "  context 72.8% (728k of 1000k)[ CONTEXT-<band>]" from a fresh snapshot,
# "  context ?" for a seat with no readable figure, or nothing without a snapshot.
snapshot_context() {
  [ "$SNAP_USE" = 1 ] || return 0
  jq -r --arg n "$1" --argjson w "$CONTEXT_WATCH_PCT" --argjson h "$CONTEXT_HIGH_PCT" --argjson crit "$CONTEXT_CRITICAL_PCT" '
    .seats[$n] // empty | .context as $c
    | if ($c | type) != "object" then "  context ?"
      elif $c.overWindow == true then
        "  context \(($c.tokens / 1000) | floor)k, more than the \(($c.window / 1000) | floor)k window: set context-window"
      else "  context \($c.percent)% (\(($c.tokens / 1000) | floor)k of \(($c.window / 1000) | floor)k)"
           + (if $c.percent >= $crit then " CONTEXT-CRITICAL" elif $c.percent >= $h then " CONTEXT-HIGH"
              elif $c.percent >= $w then " CONTEXT-WATCH" else "" end)
      end' "$SNAPSHOT_FILE" 2>/dev/null
}

# snapshot_version NAME -- "  claude 2.1.319" from a fresh snapshot, the Claude Code build each of the
# seat's live processes runs, with " VERSION-DIFFERS (installed X: refresh it)" when one is not the
# build `claude --version` reports. Advisory, like the context bands: a seat keeps the build it
# started on, and two builds in one fleet can apply different sandbox rules. Nothing without a
# snapshot, or for a seat whose pid records carry no version.
snapshot_version() {
  [ "$SNAP_USE" = 1 ] || return 0
  jq -r --arg n "$1" '
    (.claudeInstalled // "") as $i
    | .seats[$n] // empty | (.claudeVersions // []) as $v
    | if ($v | length) == 0 then empty
      else "  claude " + ($v | join(","))
           + (if $i != "" and ($v | any(. != $i)) then " VERSION-DIFFERS (installed \($i): refresh it)" else "" end)
      end' "$SNAPSHOT_FILE" 2>/dev/null
}

# autostart-default: whether a seat that sets no `canonicalAutostart` starts on a bare `up`. UNSET
# MEANS TRUE, so a machine that configures nothing behaves as it always did, and a value that is
# neither true nor false is reported and also treated as true: a typo must never become a critical
# seat silently not starting. The report is made by the verbs that act on it (autostart_default_note),
# not here, because this line runs for every verb including those that never read the key.
AUTOSTART_DEFAULT=$(config_value FLEET_AUTOSTART_DEFAULT autostart-default)
AUTOSTART_DEFAULT_BAD=""
case "$AUTOSTART_DEFAULT" in
  true|false) ;;
  '') AUTOSTART_DEFAULT=true ;;
  *) AUTOSTART_DEFAULT_BAD=$AUTOSTART_DEFAULT; AUTOSTART_DEFAULT=true ;;
esac

autostart_default_note() {
  [ -z "$AUTOSTART_DEFAULT_BAD" ] \
    || printf 'note     autostart-default in %s is %s, not true or false; treating it as true\n' "$FLEET_CONFIG" "$AUTOSTART_DEFAULT_BAD" >&2
}

# autostart_effective NAME -- print true or false: does a bare `up` start this seat. The seat's own
# `canonicalAutostart` wins, then the machine's autostart-default. `fleet-decl --canonical` prints a
# declared false (exit 0) and exits 1 for an absent key, so false is not read as absent. A seat value
# other than true or false is reported and treated as true, for the same reason as the default.
autostart_effective() {
  local v
  if v=$(fleet-decl --canonical "$1" canonicalAutostart 2>/dev/null); then
    case "$v" in
      true|false) printf '%s\n' "$v"; return 0 ;;
      *) printf 'note     %-24s canonicalAutostart is %s, not true or false; treating it as true\n' "$1" "$v" >&2
         printf 'true\n'; return 0 ;;
    esac
  fi
  printf '%s\n' "$AUTOSTART_DEFAULT"
}

# remote_control_args NAME -- print `--remote-control NAME`, one word per line, when NAME launches
# with Remote Control (its manifest `canonicalRemoteControl`, else this machine's `remote-control`
# key); print nothing otherwise. The flag's name argument is optional, so it is always given: a bare
# `--remote-control` followed by the prompt would take the prompt as the name. A value other than
# true or false is reported and treated as false, so a typo never connects a session to the phone.
# Callers read the lines into an array and expand it as ${a[@]+"${a[@]}"}, which macOS's bash 3.2
# needs under `set -u` when the array is empty.
remote_control_args() {
  local v src
  if v=$(fleet-decl --canonical "$1" canonicalRemoteControl 2>/dev/null); then src="canonicalRemoteControl"
  else v=$REMOTE_CONTROL; src="remote-control in $FLEET_CONFIG"; fi
  case "$v" in
    true) printf '%s\n' --remote-control "$1" ;;
    false|'') ;;
    *) printf 'note     %-24s %s is %s, not true or false; launching without Remote Control\n' "$1" "$src" "$v" >&2 ;;
  esac
}

# run_bounded SECONDS CMD... -- run CMD, killed after SECONDS. GNU `timeout` is absent from a stock
# macOS (and `gtimeout` exists there only where coreutils was installed), and a bare `timeout` fails
# with "command not found" before the command it guards even starts. perl's alarm survives the exec
# and every macOS ships perl, so the bound stays real on both rather than being skipped.
run_bounded() {
  local secs=$1; shift
  if command -v timeout >/dev/null 2>&1; then timeout "$secs" "$@"
  elif command -v gtimeout >/dev/null 2>&1; then gtimeout "$secs" "$@"
  else perl -e 'alarm shift @ARGV; exec @ARGV or exit 127' "$secs" "$@"
  fi
}

command -v jq >/dev/null 2>&1 || die "jq is required"

usage() {
  cat <<'USAGE'
usage: fleet-canonicals <command>

WHERE TO RUN IT. up, down, refresh, dedupe, resume, resume-at and clean are the human's: run them
from a plain terminal. They create sessions under ~/.claude and signal other sessions' processes,
and they act on the list of live sessions `claude agents --json` returns. Inside a session's
sandbox that list can be wrong: on a machine whose sandbox could not reach Claude Code's session
service, every other session read as stopped, so up would launch a duplicate of each and clean
would remove live sessions' scratch roots. status, list and handoff are safe to run anywhere, but
a status taken inside a session is only as good as that list; where it disagrees with a terminal,
the terminal is right. From inside a sandbox, `request` asks for up, down, refresh or resume
instead, and `serve-requests`, run outside every sandbox, checks and runs it.

  resume <name> [--dry-run] [--fork] [--prompt TEXT]
      bring a canonical back FROM ITS OWN TRANSCRIPT, then close the row it forked from.
      Use when the session was never parked (its handoff predates the work). When it DID
      park, use `refresh` instead -- that relaunches from the fleet record and reads the
      handoff. A stopped session is woken in place (`claude attach`); --fork copies its
      transcript into a new session instead, and then closing the old row is part of this verb.

  list              every canonical the fleet record declares, with what it owns and where it
                    runs; fleet-wide, so it answers "which peer handles X" from any machine
  status            one line per expected session: OK, MISSING, DUPLICATE, STARTING (the snapshot
                    reads it dead but a pid record started after it), UNKNOWN (including, from
                    a sandbox, a seat the fresh snapshot lacks), LIVE-UNLISTED (a
                    live process holds the name though `claude agents --json` omits it, so down
                    and refresh cannot see it either), or `off (on demand)` (down, and its
                    autostart is false: the intended state, not a gap); exit 0 only if every
                    one is OK or off. A live seat's line also shows its context use and its
                    Claude Code build (`claude 2.1.319`), flagged VERSION-DIFFERS when that is
                    not the build `claude --version` reports (advisory: refresh the seat)
  up | start [--dry-run] [--stub [reason] | --force [reason]] [--all | name...]
                    launch MISSING sessions as the fleet record declares them, each behind the
                    handoff freshness gate below (compared against the seat's most recent
                    session, listed stopped or not); a seat the gate refuses is reported and
                    not launched, the others proceed, and the exit status is nonzero. With no names,
                    every missing canonical that autostarts; with names, only those, whatever
                    their autostart; --all, every missing canonical. A canonical autostarts
                    unless its `canonicalAutostart` in the fleet record, or else the config's
                    `autostart-default`, is false. Nothing that acts on seats without naming
                    them (a bare `up`, `resume-at`) starts one that does not. An unknown name
                    is refused rather than treated as "no filter", and so is a name a live
                    process holds though the sessions list omits it (a second session would
                    start). Names and --all together are refused.
  down | stop [--dry-run] [--stub [reason] | --force [reason]] <name>... | --all
                    stop the named canonical(s) and delete their rows (transcripts kept,
                    so they stay resumable). Names are required; --all must be explicit.
                    Ending the session that HOLDS a name requires a handoff recorded after
                    that session started (see the gate below).
  refresh [--dry-run] [--stub [reason] | --force [reason]] <name>
                    stop that canonical and start it again as the fleet record declares it,
                    verifying BETWEEN the halves that its row really went away. Pre-flights
                    the declared launch before stopping anything, so a name it cannot start
                    is a name it will not stop. Refuses when the target is the session you
                    are running it from. A name that is NOT running is launched rather than
                    refused -- the handoff gate still applies (run once, here; `up` skips its
                    own for this call), never a way around it.

  THE TWO ESCAPE HATCHES ARE OPPOSITES. Give at most one, and pick by asking which is wrong:
    --stub [reason]   the HANDOFF is wrong -- nothing was written for this sitting. REPLACES
                      the recorded pointer with a generated note telling the successor there
                      is no orientation to inherit. Destructive if a good handoff exists.
                      Under --dry-run it writes and records nothing.
    --force [reason]  the COMPARISON is wrong -- the recorded handoff does describe this
                      sitting. KEEPS the pointer untouched and skips the freshness check,
                      printing both timestamps and your reason. The usual cause is a session
                      that was RESUMED after it was parked (opening it from the agents view
                      does this), which rewrites its start time. That specific case is now
                      detected automatically from the transcript, so --force should be rare.
                      Also the hatch when the gate refuses a session that kept working after
                      its park (more than 40 main-thread tool calls since the handoff
                      document's date): a new park is the real answer, --force the override.
                      Also when that session's transcript cannot be read, so the calls
                      cannot be counted (the gate refuses; it does not skip the count).
                      NOT a hatch when no handoff is recorded at all: --force keeps the
                      pointer, and there is none, so only --stub (or recording one) applies.
  handoff <name> [--set <path>]
                    resolve (or record) the handoff a canonical should read next.
                    Prints the path; FAILS LOUDLY when the pointer or the file it names
                    is absent, rather than guessing a handoff. A launch reads it through
                    this pointer rather than a baked-in path, so it never goes stale.
                    --set also stamps WHEN it was recorded, which is what `refresh` and
                    `down <name>` compare against the target session's start time: a
                    handoff older than the session it replaces describes a different
                    sitting, and a successor would read it as current.
  stage <name> <content-file> [--kind park|checkpoint]
                    write a canonical's handoff into staging under the standard dated
                    name and point the canonical at it. The parking session supplies
                    WHAT and FOR WHOM; the tool picks WHERE. Refuses content that does
                    not supersede the canonical's current handoff or that the configured
                    stage-check refuses, and never overwrites.
  place [--dry-run] [--accept-broken-chain]
                    copy staged handoffs into the configured handoffs directory, commit
                    them there when place-commit is on (never push), then repoint any
                    canonical whose pointer names a staged copy, keeping its set-at stamp.
                    Run by the hub, or whichever session can write that directory.
                    Refuses a handoff whose predecessor resolves nowhere (BROKEN-CHAIN)
                    and leaves non-handoff drafts for a judgment call (NEEDS-JUDGMENT);
                    either makes the exit status 1. A staged handoff edited after its
                    placement is placed again (re-placed) when the placed copy is clean
                    and its latest commit is a placement; otherwise NEEDS-JUDGMENT. Then removes each staging copy that
                    is no longer needed: its content is in a commit of its placed copy
                    and no pointer names it. Every other staging copy stays, counted.
  dedupe [--dry-run] [<name>]
                    enforce one session per canonical name, keeping the newest: stop the
                    older process(es), then delete their rows (transcripts are kept).
                    With <name>, act on that canonical ONLY -- the rest of the fleet is
                    left alone. An unknown name is refused rather than reported as
                    "0 target(s)", which would read as clean.
  clean [--dry-run]
                    remove the scratch roots this tool made for launches whose session is
                    gone ($FLEET_TMPROOT_PREFIX/c-<short name>-XXXXXX), for machines with no
                    session-end hook to remove them. Keeps every root a running session may
                    own, every root younger than 10 minutes, and every path of another shape.
                    Exit 2, removing nothing, when the sessions list cannot be read.
  wait-for-reset [--at <time>] [--dry-run]
                    block until <time>, or without --at until the 5-hour usage window
                    resets, read from the usage cache (below) when this machine records
                    one; with no cache it says so and asks for --at. On a plan whose only
                    window is 7-day it refuses, naming the weekly reset. Launches nothing.
                    THIS IS THE ONE AN AGENT USES: run it via the Bash tool with
                    run_in_background, and the harness re-invokes the session when it
                    exits, so the session resumes itself. Prints its own PID so "verify
                    it is armed" is one check.
  resume-at [--at <time>] [--dry-run]
                    same wait, then run `up`. For when no session will be alive to wake.
                    Run it backgrounded (`fleet-canonicals resume-at &`).

  init [--up] [--dry-run] <name>
                    for a seat that has NEVER launched: `up` refuses a seat with no handoff,
                    and a first launch has none to inherit. Requires the seat fully declared
                    for this machine, with no `fleet-decl --check` finding on its project; refuses a
                    name that has a handoff pointer or a transcript under its launch directory.
                    Writes a first-launch handoff from the record, records the pointer, and with
                    --up launches. --dry-run checks and writes nothing.

  snapshot          write each seat's state (live, dead or unknown), and a live seat's context
                    use, to $FLEET_STATE/sessions.json, from the sessions list, Claude Code's
                    pid records, the daemon roster and the transcripts. Run every 15 s OUTSIDE
                    every sandbox by fleet-canonicals-snapshot.timer (macOS: the
                    local.dotfiles.fleet-canonicals-snapshot LaunchAgent), which the machine's owner
                    enables once; refuses inside a sandbox. status, up and clean use a fresh one,
                    refuse a stale one, and note a missing one.

  request <up|down|refresh|resume|init> <name> --reason TEXT [--as REQUESTER]
                    ask for a lifecycle action from INSIDE a sandbox, where the verbs above
                    cannot run. Writes one request into $FLEET_STATE/requests/; never runs
                    anything. Refuses --force and --stub, a name not declared for this machine,
                    a never-touch name, and a second request for a canonical already queued.

  follow <name> [--dry-run] [--wait SECONDS] [--as REQUESTER]
                    the hub's chain after a seat parks, as one command: read the seat's handoff
                    (first 15 lines) for its "What follows this park: (1|2|3)" line, run `place`,
                    queue refresh for (1) or down for (2) and (3), and wait (default 900 s; 0 =
                    queue and return) for the runner's result. Stops at the first failure: exit 1
                    for a refusal or a failed result, 2 for a timeout. Only a requester in
                    request-any may follow. --dry-run places nothing and queues nothing.
                    The requester is the calling session's name when it can be read, else --as.
  serve-requests [--loop [--interval SECONDS]]
                    serve the queue once, outside every sandbox (a systemd user timer or a
                    LaunchAgent runs it every minute). With --loop it serves, then serves
                    again every SECONDS (default 60) until SIGINT or SIGTERM, which end it
                    with status 0 between passes; a pass that fails is reported on stderr
                    and the loop goes on. For a machine that cannot load the LaunchAgent:
                    run it in a tmux pane. Refuses a request that is stale (10 min),
                    for a canonical with another request queued or running, from a canonical
                    acting on another (unless the requester is on request-any), a self-refresh
                    (unless allow-self-refresh), over the rate limits (3 per canonical, 10 for
                    the fleet, per hour), while requests/PAUSED exists, up/refresh/resume at 85%
                    of the 7-day window (unless exempt, or while `claude-usage-override status`
                    reports an override active), up/resume in an untrusted workspace,
                    and any verb for a name a live process holds that the sessions list omits.
                    A stop of a session that is working waits, queued, until it is idle or
                    stale. A resume of a session still listed, in any state, is served only
                    when no live pid record holds the name and the daemon roster lists no
                    worker for it, and is confirmed by a process coming back; else refused.
                    Otherwise runs the verb above (resume: `claude respawn` on its last
                    session). A result file per request and a line in
                    $FLEET_STATE/requests-audit.jsonl; no notification.

  The usage cache is ${XDG_RUNTIME_DIR:-/tmp}/claude-usage/<session>.json, one per session, with
  five_hour_resets_at and seven_day_resets_at (epoch seconds), written from the status line by a
  recorder the domain installs, if it has one. Nothing here writes it.

configuration (file, then the variable that overrides each key):
  $FLEET_CANONICALS_CONFIG, default ${XDG_CONFIG_HOME:-~/.config}/fleet-canonicals/config,
  written by the domain's private layer. One `key = value` per line, # comment lines,
  a leading ~/ is the home directory. With no file every key is unset.
  handoffs = <dir>           FLEET_HANDOFFS_DIR     where `place` puts staged handoffs; unset:
                                                    `place` refuses and `status` skips its check
  handoffs-search = <dir>    FLEET_HANDOFFS_SEARCH  tree searched for a staged handoff's placed
                                                    copy (default: the handoffs directory)
  hub = <name>               FLEET_HUB              the session that runs `place`, named by `stage`
  autostart-default = true|false FLEET_AUTOSTART_DEFAULT  whether a bare `up` starts a canonical
                                                    that sets no `canonicalAutostart` (default
                                                    true, so a machine that sets nothing starts
                                                    every one; a value other than true or false
                                                    is reported and treated as true)
  remote-control = true|false FLEET_REMOTE_CONTROL  launch, refresh and resume (--fork) with
                                                    `--remote-control <name>`, so the session is
                                                    reachable from the Claude app under its name
                                                    (default false); a canonical's manifest
                                                    `canonicalRemoteControl` overrides it
  place-commit = true|false  FLEET_PLACE_COMMIT     commit placed files in the repository holding
                                                    the handoffs directory (default false)
  the request queue's keys (no variable overrides them; defaults in brackets):
  snapshot-max-age = <secs>  [45]    a session snapshot older than this is refused (FLEET_SNAPSHOT_MAX_AGE)
  context-window = <tokens>  [200000]  a seat's context window, unless its launch model ends in [1m]
                                     (then 1000000); the snapshot's context percent is against it
  context-watch-pct = <pct>  [50]    status flags a seat CONTEXT-WATCH from this context use
  context-high-pct = <pct>   [65]    ... CONTEXT-HIGH from this
  context-critical-pct = <pct> [80]  ... CONTEXT-CRITICAL from this (FLEET_CONTEXT_WATCH_PCT,
                                     _HIGH_PCT, _CRITICAL_PCT); advisory, the exit code ignores them
  request-max-age = <secs>   [600]   a queued request older than this is refused as stale
  request-limit-canonical = <n> [3]  lifecycle actions per canonical per rolling hour
  request-limit-fleet = <n>  [auto]  lifecycle actions for the whole fleet per rolling hour; auto
                                     is max(10, 2 x the seats declared for this machine)
  request-usage-threshold = <pct> [85]  7-day usage at which up, refresh and resume are refused,
                                        unless claude-usage-override reports an override active;
                                        a request-any requester's requests are never refused for it
  request-usage-exempt = <names>  [none]  canonicals that may still be started above it
  request-any = <names>      [director-canonical]  requesters who may act on any canonical
  never-touch = <names>      [director-canonical]  canonicals the queue never acts on, any verb
  allow-self-refresh = true|false [false]  let a canonical request its own refresh
  request-idle-states = <states> [done,idle,waiting]  listing states that are not working
                             (names: space- or comma-separated; an empty value is an empty list)
  stage-check = <executable> FLEET_STAGE_CHECK      run by `stage` as `<executable> <draft>` before
                                                    staging; non-zero refuses and prints its output.
                                                    Set it to the handoffs repository's commit gates,
                                                    so a draft fails where its author still owns it

environment:
  CANONICAL_ROSTER        file of expected names, one per line (# comments ok); replaces the
                          record's list of names, not its declarations
  FLEET_RECORD            the fleet record, read by fleet-decl (default ~/Devel/mani.yaml)
  FLEET_DEVEL_ROOT        root the record's scopes are relative to, for fleet-decl (default ~/Devel)
  FLEET_ROOT              root that each canonicalLaunchDir is relative to (default ~/Devel)
  KB_ROOT                 KB root that each canonicalContext path is relative to (default: root in
                          the kb config file, ~/.config/kb/config.toml); a seat that declares
                          canonicalContext passes the record to claude with
                          --append-system-prompt-file, and is refused if the record is missing
  FLEET_STATE             handoff pointers, staging (handoff-staging/), stub handoffs and
                          per-session temp-root records (<name>.tmproot)
                          (default $XDG_STATE_HOME/fleet-canonicals, else ~/.local/state/...)
  FLEET_TMPROOT_PREFIX    directory each launch's scratch root is made in (default /tmp)
  FLEET_TRANSCRIPT_DIR    session transcripts, read-only (default ~/.claude/projects)
  FLEET_STAGE_STAMP       the date-time part of a staged handoff's name (default: now)
  FLEET_AGENTS_JSON_CMD   command producing the sessions JSON (default: claude agents --json)
  FLEET_AGENTS_JSON_ALL_CMD  the same including exited sessions (default: the above --all, or
                          the above unchanged when it was overridden)
  FLEET_CLAUDE_CMD        the claude binary, for launch, rm, attach, fork and respawn (default: claude)
  FLEET_LAUNCH_ENV        the launch fragment, KEY=VALUE lines exported into every launch, wake and
                          fork when SSH_CONNECTION is unset; a line that is not KEY=VALUE refuses
                          (default ~/.dotlocal/fleet-canonicals/launch.env; absent: nothing)
  FLEET_OS                the operating system, as `uname -s` prints it (default: uname -s). On
                          Darwin, up, refresh and resume refuse while SSH_CONNECTION is set
  FLEET_MANAGERNAME_CMD   on Darwin, a command that must print Aqua for a launch to proceed
                          (default: launchctl managername; set empty, the check is off)
  FLEET_CANONICALS_QUEUE  the request queue's script (default: fleet-canonicals-queue beside this)
  USAGE_WINDOW            5h: a 5-hour window is expected, so an empty cache is "not cached yet"
USAGE
}

# ---- inputs -----------------------------------------------------------------

agents_json() {
  local out
  out=$($AGENTS_CMD 2>/dev/null) || die "could not run: $AGENTS_CMD"
  [ -n "$out" ] || die "empty output from: $AGENTS_CMD"
  printf '%s' "$out" | jq -e 'type == "array"' >/dev/null 2>&1 \
    || die "output of '$AGENTS_CMD' is not a JSON array"
  printf '%s' "$out"
}

# agents_json_all -- the listing INCLUDING exited sessions.
#
# Deliberately separate from agents_json rather than replacing it. `status` and `up` decide whether a
# canonical is MISSING by counting its rows, so feeding them exited rows would make `up` conclude a
# dead canonical is present and never launch it. But an exited session still holds a row in the
# agents view, and clicking that row RESUMES it -- which is the clutter closing exists to remove. So
# the two views are both needed and are not interchangeable: liveness for "is it running", all for
# "what is still listed".
agents_json_all() {
  local out
  out=$($AGENTS_ALL_CMD 2>/dev/null) || die "could not run: $AGENTS_ALL_CMD"
  [ -n "$out" ] || die "empty output from: $AGENTS_ALL_CMD"
  printf '%s' "$out" | jq -e 'type == "array"' >/dev/null 2>&1 \
    || die "output of '$AGENTS_ALL_CMD' is not a JSON array"
  printf '%s' "$out"
}

# THE RECORD IS THE MANIFEST. Canonicals were previously discovered by globbing for a
# `.claude/canonical-kickoff.sh` under $FLEET_ROOT, and this file's own header used to say so:
# "kickoff scripts IS the manifest of what this machine can bring up". That is an EMERGENT
# manifest -- existence inferred from a file somebody remembered to create -- and it had already
# drifted: a declared model tier and a running one diverged with nothing surfacing the difference,
# and a retired directory could leave a second script claiming the same name.
#
# Now a canonical exists because the fleet record says so, and this machine runs it because the
# record says THAT too. Per-launch overrides become flags over a declared default rather than an
# edit to an unmanaged script.
canonical_declared() { fleet-decl --canonical "$1" canonicalLaunchDir >/dev/null 2>&1; }

# A human-readable description of where a launch would land, for dry runs and progress lines.
# This replaces printing a script path: the path was the only concrete thing the old code could
# show, and it was never what mattered.
launch_desc() {
  local d m
  d=$(fleet-decl --canonical "$1" canonicalLaunchDir 2>/dev/null) || return 1
  m=$(fleet-decl --canonical "$1" canonicalLaunchModel 2>/dev/null) || return 1
  printf '%s (%s)' "$d" "$m"
}

# ---- the seat's standing context record ---------------------------------------
# A canonical whose fleet-record entry declares `canonicalContext: <path>` has a record that
# describes the seat: a KB record, the path relative to the KB root. Every launch this tool composes
# (up, refresh through up, the fork in resume, and the request runner, which runs those verbs)
# hands it to claude with --append-system-prompt-file, so the seat starts with it whatever the
# handoff says. A seat that declares nothing launches exactly as before.
#
# A declared record that cannot be read REFUSES the launch. Launching without it would start a seat
# that looks right and knows nothing, the same reason a launch refuses a missing handoff. The
# fallback for a claude that does not offer the flag is different in kind: the record is there and
# readable, so the launch prompt names it instead, as it names the handoff.
#
# prepare_context NAME sets CTX_PATH (absolute, empty when none declared), CTX_ARGS (the flag and
# path, empty when the prompt carries the record instead) and CTX_NOTE (the prompt sentence for that
# fallback). Returns 1 with the reason on stderr when the launch must be refused.
CTX_PATH=""; CTX_ARGS=(); CTX_NOTE=""; CTX_FLAG_OFFERED=""

# kb_root -- the KB root as the kb tool resolves it: $KB_ROOT, else `root` in the kb config file.
kb_root() {
  local v=${KB_ROOT:-} cfg="${XDG_CONFIG_HOME:-$HOME/.config}/kb/config.toml"
  if [ -z "$v" ] && [ -r "$cfg" ]; then
    v=$(awk '/^[ \t]*#/ {next} /^[ \t]*\[/ {exit}
             /^[ \t]*root[ \t]*=/ {v=$0; sub(/^[ \t]*root[ \t]*=[ \t]*/,"",v); gsub(/^"|"[ \t]*$/,"",v); print v; exit}' "$cfg")
  fi
  case "$v" in
    '~/'*) v="$HOME/${v#\~/}" ;;
  esac
  printf '%s' "$v"
}

# claude_offers_context_flag -- does this claude name --append-system-prompt-file? Asked once per run.
# Two spellings count: the flag on a line of its own, and `--append-system-prompt[-file]`, the only
# form claude 2.1.322's --help uses (the flag has no line there; --bare's description names it).
# Matching the first alone sent every seat to the prompt fallback, though the flag worked when
# passed (measured 2026-11-10 with a codeword in the file and a control run without it).
claude_offers_context_flag() {
  if [ -z "$CTX_FLAG_OFFERED" ]; then
    local h
    h=$("$(claude_bin)" --help </dev/null 2>&1)
    case "$h" in
      *--append-system-prompt-file*|*'--append-system-prompt[-file]'*) CTX_FLAG_OFFERED=yes ;;
      *) CTX_FLAG_OFFERED=no ;;
    esac
  fi
  [ "$CTX_FLAG_OFFERED" = yes ]
}

prepare_context() {
  local name=$1 rel rc root
  CTX_PATH=""; CTX_ARGS=(); CTX_NOTE=""
  rel=$(fleet-decl --canonical "$name" canonicalContext 2>/dev/null); rc=$?
  [ "$rc" -eq 1 ] && return 0
  if [ "$rc" -ne 0 ]; then
    printf 'the fleet record could not be read for canonicalContext (fleet-decl exit %s)\n' "$rc" >&2
    return 1
  fi
  [ -n "$rel" ] || return 0
  case "$rel" in
    /*|..|../*|*/..|*/../*)
      printf 'canonicalContext %s must be a path inside the KB root, with no leading / or ..\n' "$rel" >&2
      return 1 ;;
  esac
  root=$(kb_root)
  if [ -z "$root" ]; then
    printf 'canonicalContext %s is declared but the KB root is not set (KB_ROOT, or root in the kb config file)\n' "$rel" >&2
    return 1
  fi
  CTX_PATH="$root/$rel"
  if [ ! -f "$CTX_PATH" ]; then
    printf "the seat record %s does not exist (canonicalContext %s under KB root %s); sync the KB checkout\n" "$CTX_PATH" "$rel" "$root" >&2
    CTX_PATH=""
    return 1
  fi
  if claude_offers_context_flag; then
    CTX_ARGS=(--append-system-prompt-file "$CTX_PATH")
  else
    CTX_NOTE="This session's seat record is at $CTX_PATH: read it first; it describes the seat."
  fi
}

# compose_settings NAME ROOT prints the JSON for --settings: the launch's env block alone when the
# seat declares no `canonicalLaunchSettings`, else that file (a path relative to
# ${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}) deep-merged with it, the launcher's CLAUDE_CODE_TMPDIR
# winning. A declared file that cannot be used REFUSES the launch (stderr reason, return 1): a seat
# launched without its sandbox and permissions looks right and is not, the same reason as
# canonicalContext. A file that sets env.CLAUDE_CODE_TMPDIR is refused too: the launcher owns it.
compose_settings() {
  local name=$1 root=$2 rel rc base file
  rel=$(fleet-decl --canonical "$name" canonicalLaunchSettings 2>/dev/null); rc=$?
  if [ "$rc" -eq 1 ]; then
    printf '{"env":{"CLAUDE_CODE_TMPDIR":"%s"}}' "$root"
    return 0
  fi
  if [ "$rc" -ne 0 ]; then
    printf 'the fleet record could not be read for canonicalLaunchSettings (fleet-decl exit %s)\n' "$rc" >&2
    return 1
  fi
  case "$rel" in
    ''|/*|'~'*|..|../*|*/..|*/../*)
      printf 'canonicalLaunchSettings %s must be a path inside the seat-settings root, with no leading / or ~ or ..\n' "$rel" >&2
      return 1 ;;
  esac
  base=${FLEET_SEAT_SETTINGS_ROOT:-$HOME/.dotlocal}
  file="$base/$rel"
  if [ ! -f "$file" ] || [ ! -r "$file" ]; then
    printf 'the seat settings file %s is missing or unreadable (canonicalLaunchSettings %s under %s)\n' "$file" "$rel" "$base" >&2
    return 1
  fi
  if ! jq -e 'type == "object"' "$file" >/dev/null 2>&1; then
    printf 'the seat settings file %s is not valid JSON with an object at the top (canonicalLaunchSettings %s)\n' "$file" "$rel" >&2
    return 1
  fi
  if jq -e '(.env | type == "object") and (.env | has("CLAUDE_CODE_TMPDIR"))' "$file" >/dev/null 2>&1; then
    printf 'the seat settings file %s sets env.CLAUDE_CODE_TMPDIR, which the launcher owns (canonicalLaunchSettings %s)\n' "$file" "$rel" >&2
    return 1
  fi
  jq -c -n --slurpfile f "$file" --arg root "$root" '$f[0] * {env:{CLAUDE_CODE_TMPDIR:$root}}' \
    || { printf 'could not merge the seat settings file %s (canonicalLaunchSettings %s)\n' "$file" "$rel" >&2; return 1; }
}

# ---- the launch environment: where a launch may start, and what it carries -----------------
# A `claude --bg` launch hands the session to Claude Code's daemon, and the daemon keeps the
# environment of whatever first started it: every later background session inherits THAT, not the
# shell that asked for it. So the context a launch runs in decides what every session after it can
# reach.
#
# ON MACOS, NOT OVER SSH. An SSH login lands in the background login session, which cannot read the
# login Keychain, so a daemon started over SSH gives every session it runs an environment without
# the Keychain, and nothing in that session says why. A launch on macOS is therefore REFUSED while
# SSH_CONNECTION is set; start it from a terminal at the Mac, or let the request runner's
# LaunchAgent start it (`request`). Linux has no such split, so the test is macOS-only. A bare
# `claude --bg` typed over SSH is not this tool's to check. SSH_CONNECTION is the stand-in, and it
# can be wrong: a tmux server started over SSH hands it to every pane, and an at-the-screen pane
# attached from an SSH client carries it.
#
# THE LAUNCH FRAGMENT. A domain whose sessions need variables a LaunchAgent does not get from a
# shell (a key command, a setting for a decrypter) writes them to $FLEET_LAUNCH_ENV, default
# ~/.dotlocal/fleet-canonicals/launch.env: one KEY=VALUE per line, blank lines and `#` lines
# ignored, the value everything after the first `=`, literally (no quotes removed, nothing
# expanded; the file is never sourced). Each is exported into the environment `claude` is started
# in, which is this process's own, so it holds whether this runs from a terminal or a LaunchAgent,
# with no plist to reload. It reaches sessions only through a daemon this launch starts: a daemon
# already running keeps its own environment (above), so a changed fragment takes effect once the
# daemon is stopped and started again by a launch. It is read only when SSH_CONNECTION is unset
# (a session started over SSH is meant to get none of it), and a line that is not KEY=VALUE refuses
# the launch rather than starting a session with half its environment. No file: nothing is
# exported. The base never writes it.
#
# THE LAUNCHD DOMAIN CHECK. `launchctl managername` prints which login session a process is in (Aqua
# at the screen, Background over SSH), which tests the Keychain condition directly rather than
# through SSH_CONNECTION, and closes one hole in that stand-in: a pane of a tmux server started over
# SSH, later attached at the screen, has no SSH_CONNECTION but is in Background. Measured on macOS
# 26 in eleven contexts (a terminal, a daemon started from one and from a LaunchAgent, each with its
# command sandboxed and not, tmux servers born each way, SSH): it printed Aqua exactly where the
# Keychain was readable and Background exactly where it was not. So on macOS, unless
# FLEET_MANAGERNAME_CMD is set, a launch runs `launchctl managername` once and proceeds only where
# it prints `Aqua`. Set it to another command to substitute one (the tests' stubs), or set it EMPTY
# to turn the check off, leaving SSH_CONNECTION alone. It runs per launch, never per shell.
FLEET_OS=${FLEET_OS:-$(uname -s 2>/dev/null)}
FLEET_LAUNCH_ENV=${FLEET_LAUNCH_ENV:-"$HOME/.dotlocal/fleet-canonicals/launch.env"}
FLEET_MANAGERNAME_CMD=${FLEET_MANAGERNAME_CMD-launchctl managername}
LAUNCH_ENV=()

over_ssh() { [ -n "${SSH_CONNECTION:-}" ]; }

# launch_refusal -- print why a launch may not start from here and return 0; return 1 when it may.
launch_refusal() {
  local got
  [ "$FLEET_OS" = Darwin ] || return 1
  if over_ssh; then
    printf 'on macOS a launch over SSH is refused (SSH_CONNECTION is set): a daemon started here cannot read the login Keychain; start it from a terminal at the Mac, or through `fleet-canonicals request`\n'
    return 0
  fi
  [ -n "$FLEET_MANAGERNAME_CMD" ] || return 1
  # Split on spaces on purpose: the variable is a command line, as FLEET_AGENTS_JSON_CMD is.
  # shellcheck disable=SC2086
  got=$(run_bounded 10 $FLEET_MANAGERNAME_CMD </dev/null 2>/dev/null | head -n1)
  [ "$got" = Aqua ] && return 1
  printf 'on macOS a launch must run in the Aqua login session; %s printed %s\n' "$FLEET_MANAGERNAME_CMD" "${got:-nothing}"
  return 0
}

# read_launch_env -- fill LAUNCH_ENV from the launch fragment. Returns 1, with the reason on stderr,
# when the fragment cannot be used; an absent fragment, or one skipped over SSH, is an empty list.
read_launch_env() {
  local line key n=0
  LAUNCH_ENV=()
  [ -e "$FLEET_LAUNCH_ENV" ] || return 0
  over_ssh && return 0
  if [ ! -f "$FLEET_LAUNCH_ENV" ] || [ ! -r "$FLEET_LAUNCH_ENV" ]; then
    printf 'the launch fragment %s is not a readable file\n' "$FLEET_LAUNCH_ENV" >&2
    return 1
  fi
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    case "$line" in ''|'#'*) continue ;; esac
    key=${line%%=*}
    if [ "$key" = "$line" ] || ! [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      printf 'the launch fragment %s line %s is not KEY=VALUE\n' "$FLEET_LAUNCH_ENV" "$n" >&2
      LAUNCH_ENV=()
      return 1
    fi
    LAUNCH_ENV+=("$line")
  done < "$FLEET_LAUNCH_ENV"
}

# apply_launch_env -- export what read_launch_env read. Called inside the subshell that starts
# `claude`, so the variables reach the launch and nothing else this tool does.
apply_launch_env() {
  local kv
  for kv in ${LAUNCH_ENV[@]+"${LAUNCH_ENV[@]}"}; do export "${kv?}"; done
}

# launch_preflight -- both checks, the reason on stdout; for the verbs that refuse before acting.
launch_preflight() {
  local why
  launch_refusal && return 1
  why=$(read_launch_env 2>&1 >/dev/null) || { printf '%s\n' "$why"; return 1; }
  return 0
}

# ---- per-launch temp root ----------------------------------------------------
# Every session this tool starts gets its OWN scratch root, passed via `--settings`'s env block
# rather than exported into the launching shell: a `claude --bg` session does NOT inherit the
# shell that started it (the background daemon is what actually execs it), so `TMPDIR=...` in this
# process's environment never reaches the session. `--settings '{"env":{"CLAUDE_CODE_TMPDIR":...}}'`
# does reach it -- measured: the session then sees TMPDIR=$root/claude-<uid>. Recorded under
# FLEET_STATE, one file per name, same convention as the handoff pointer below -- and for the same
# reason: a SINGLE, EXPLICIT record beats trying to re-derive "the current root" from the
# filesystem later, which is exactly the drift the handoff pointer comment already warns about.
#
# ONE record per name, not one per launch. A stop/refresh/dedupe that closes a session removes
# THIS record only when nothing is left running under that name -- see cleanup_tmproot_if_gone --
# so the slot always ends up describing whichever launch is the survivor, the same "newest wins"
# rule the rest of this file already applies to session rows.
tmproot_path() { printf '%s/%s.tmproot' "$FLEET_STATE" "$1"; }

# new_tmproot NAME -- create a fresh root for a launch of NAME and print it: /tmp/c-<short>-XXXXXX.
# It must stay SHORT. When CLAUDE_CODE_TMPDIR is long, Claude Code silently gives sandboxed Bash
# the shared default TMPDIR instead (documented only as "a long path"). Measured 2026-09-28: 19 and
# 28 characters kept the root, and 38 and 49 fell back. The first launch with the full name
# (/tmp/c-<name>-canonical-<timestamp>, 38) fell back, so agent scratch never reached the root.
# The short name drops "-canonical" and keeps 8 characters, so a root is at most 22. mktemp makes
# each root unique and creates it atomically. A timestamp did neither: a refresh within the same
# second reused the old path, so deleting "the old root" deleted the new one. The launch time is
# kept in the state record's mtime and the directory's own timestamps.
tmproot_short() { local s=${1%-canonical}; printf '%s' "${s:0:8}"; }
new_tmproot() { mktemp -d "$FLEET_TMPROOT_PREFIX/c-$(tmproot_short "$1")-XXXXXX"; }

# record_tmproot NAME ROOT -- the one writer of the per-name record.
record_tmproot() {
  local name=$1 root=$2
  mkdir -p "$FLEET_STATE" || return 1
  printf '%s\n' "$root" > "$(tmproot_path "$name")"
}

# rm_tmproot NAME -- delete the recorded temp root for NAME, GUARDED: only if the recorded value
# still matches the exact shape new_tmproot produces for THIS name (/tmp/c-<short>-XXXXXX,
# nothing else -- not a prefix match, not a glob over /tmp/c-<name>-*), and only if that path
# exists, is a directory, and is NOT a symlink. Anything else is left alone -- including the
# record itself, so a mismatch stays visible for debugging rather than being silently cleared.
# Callers decide WHEN it is safe to call this; this function only decides WHETHER the delete
# itself is safe once called.
rm_tmproot() {
  local name=$1 rp root
  rp=$(tmproot_path "$name")
  [ -r "$rp" ] || return 0
  root=$(head -n1 "$rp" 2>/dev/null)
  case "$root" in
    "$FLEET_TMPROOT_PREFIX/c-$(tmproot_short "$name")-"[A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9])
      ;;
    *)
      printf 'note     %-24s recorded temp root does not match the expected shape; leaving it alone: %s\n' \
        "$name" "${root:-<empty>}" >&2
      return 0
      ;;
  esac
  if [ -e "$root" ] && [ ! -L "$root" ] && [ -d "$root" ]; then
    rm -rf -- "$root"
    rm -f -- "$rp"
  elif [ ! -e "$root" ] && [ ! -L "$root" ]; then
    # The usual case on a stop or refresh: claude-scratch-hook deletes the root at SessionEnd,
    # which the stop has just triggered. Nothing to remove; clear the record so it is not stale.
    rm -f -- "$rp"
    printf 'note     %-24s recorded temp root already gone (removed at session end); record cleared: %s\n' \
      "$name" "$root" >&2
  else
    printf 'note     %-24s recorded temp root is not a directory, or is a symlink; leaving it alone: %s\n' \
      "$name" "$root" >&2
  fi
}

# cleanup_tmproot_if_gone NAME -- remove NAME's recorded root iff NO row for NAME is live right
# now. This is what makes it safe to call this after EVERY closing loop, dedupe's included: dedupe
# always leaves exactly one survivor (the newest, by construction -- see cmd_dedupe), so the
# zero-rows check never fires there in the ordinary case, and the record -- which belongs to
# whichever session launched most recently, almost always the survivor -- is left untouched. It
# only actually deletes for `stop` (which can legitimately empty a name) and for refresh's stop
# half, which calls rm_tmproot directly once its own wait loop has already confirmed zero rows.
cleanup_tmproot_if_gone() {
  local name=$1 live
  live=$(agents_json 2>/dev/null | jq --arg n "$name" '[.[]|select(.name==$n)]|length' 2>/dev/null)
  [ "$live" = "0" ] || return 0
  rm_tmproot "$name"
}

# Compose and run the launch from the declaration.
#
# The prompt is composed HERE, from one template, rather than stored per repo. The scripts each
# carried their own copy of the sentence, so the template had five homes and could drift in any of
# them; the record stores the DESCRIPTIVE PHRASE that follows the name, which is the one part that
# genuinely differs.
#
# STORING A PHRASE RATHER THAN A ONE-WORD ROLE, corrected 2026-09-22. A first pass stored a role
# and composed "You are <name>, the <role> canonical", which reads as self-referential noise --
# "you are docs-canonical, the docs domain canonical". The sentence should state the name AND the
# high-level thing that canonical oversees. Four of the five original scripts had the same
# circular shape; only one said what it was for, and that was the one worth generalizing from.
#
# THE PROMPT DESCRIBES; IT DOES NOT COMMAND, changed 2026-11-04. It read "You are <name>, <phrase>.
# Read <handoff> first and follow it." A persona line followed by an instruction to obey an unseen
# file is the shape of a prompt injection, and a work machine's safety filter refused the launch as
# unsafe content. It now states what the session is and names the handoff as the previous session's
# record of work, to be resumed. That is also the more accurate wording: the session's own rules
# still govern it, and the handoff says what was in flight, not what is permitted. One wording on
# every machine, so that home and work cannot drift apart.
#
# </dev/null is LOAD-BEARING and is kept from the scripts this replaces. The caller's loop reads
# from a names stream, so an inherited stdin is the REMAINING names -- Claude Code appends piped
# stdin to its prompt argument, so a launched canonical would start with leftover roster names
# glued onto its first message, and the read would drain the stream so every canonical after it is
# silently never started. Observed 2026-08-29.
launch_canonical() {
  local name=$1 dir model identity handoff root settings rc_args=() l
  # Checked again here, not only in the callers' pre-flights: this is the one place every launch
  # passes, so a caller that forgot its pre-flight still cannot start a session from over SSH.
  launch_refusal >/dev/null && return 1
  read_launch_env 2>/dev/null || return 1
  dir=$(fleet-decl --canonical "$name" canonicalLaunchDir 2>/dev/null)     || return 1
  model=$(fleet-decl --canonical "$name" canonicalLaunchModel 2>/dev/null) || return 1
  identity=$(fleet-decl --canonical "$name" canonicalIdentity 2>/dev/null) || return 1
  handoff=$(resolve_handoff "$name") || return 1
  prepare_context "$name" 2>/dev/null || return 1
  root=$(new_tmproot "$name")
  mkdir -p "$root" 2>/dev/null
  settings=$(compose_settings "$name" "$root" 2>/dev/null) || { rmdir "$root" 2>/dev/null; return 1; }
  record_tmproot "$name" "$root" || return 1
  while IFS= read -r l; do rc_args+=("$l"); done < <(remote_control_args "$name" </dev/null)
  ( apply_launch_env && cd "$FLEET_ROOT/$dir" \
    && exec "$(claude_bin)" --bg -n "$name" ${rc_args[@]+"${rc_args[@]}"} --model "$model" ${CTX_ARGS[@]+"${CTX_ARGS[@]}"} --settings "$settings" \
       "This session is $name, $identity. The previous session's handoff is at $handoff: read it first and resume the work it describes.${CTX_NOTE:+ $CTX_NOTE} Reply with one line confirming you have resumed, then begin." \
  ) </dev/null
}

expected_names() {
  if [ -n "${CANONICAL_ROSTER:-}" ] && [ -r "$CANONICAL_ROSTER" ]; then
    sed -e 's/#.*//' -e 's/[[:space:]]//g' "$CANONICAL_ROSTER" | grep -v '^$'
    return
  fi
  # FILTERED BY MACHINE, and this filter is why the roster is per-host rather than fleet-wide.
  # Without it every machine expects every canonical, so a host that legitimately runs none would
  # report five MISSING -- actionable in the damaging direction, because `up` launches whatever is
  # missing. The reader deliberately does not apply this filter itself; which canonicals belong
  # here is policy, and it lives with the launcher that enforces it.
  local n host
  host=$(hostname 2>/dev/null || echo unknown)
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    if fleet-decl --canonical-list "$n" canonicalMachines 2>/dev/null | grep -qxF "$host"; then
      printf '%s\n' "$n"
    fi
  done < <(fleet-decl --canonicals 2>/dev/null) | sort -u
}

# ---- rendering --------------------------------------------------------------

# GNU and BSD userland disagree on both of these, and this tool is deployed to macOS machines as
# well as Linux ones -- so the disagreement is live, not theoretical. Neither spelling
# DEGRADES on the other platform: `stat -c` and `date -d` are hard errors on darwin, so a GNU-only
# spelling does not print something slightly wrong, it prints nothing and the caller silently loses
# a value. That is how the handoff gate's mtime fallback came to refuse every unstamped pointer on
# darwin while passing every test on Linux.
file_mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null; }
fmt_epoch()  { date -d "@$1" "+$2" 2>/dev/null || date -r "$1" "+$2" 2>/dev/null; }

# Parsing a human-written time is the one case where the two implementations do not merely differ in
# spelling: GNU `date -d` accepts free-form input, while BSD `date -j -f <informat>` demands the
# format up front and has no free-form mode at all. So the BSD branch cannot be a translation of the
# GNU one -- it has to ENUMERATE the shapes accepted, which is a deliberate narrowing of the input
# language on that platform rather than a like-for-like port.
#
# Most specific first, and that ordering is load-bearing: BSD date parses greedily and will accept a
# prefix, so a loose format tried early can match part of a fuller string and silently return the
# wrong instant. A bad time still fails every branch and is refused, which is the property the
# callers depend on.
#
# Every BSD format ends in seconds, and a shorter input is PADDED to it rather than parsed with a
# shorter format, because BSD `date -j -f` fills each field its format leaves out from the CURRENT
# clock: '%Y-%m-%d %H:%M' on '2026-11-23 16:44' gave 16:44:25, then 16:44:28 three seconds later, and
# '%Y-%m-%d' alone gave the current time of day (measured on a Mac, 2026-11-23). A park stamped 16:44
# then parsed later than a pointer recorded at 16:44:10, and the stamp gate refused a genuine park.
# A time alone still takes today's date from the clock, which is what it means.
parse_time() {
  local at="$1"
  date -d "$at" +%s 2>/dev/null && return 0
  date -j -f '%Y-%m-%dT%H:%M:%S' "$at" +%s 2>/dev/null && return 0
  date -j -f '%Y-%m-%d %H:%M:%S' "$at" +%s 2>/dev/null && return 0
  date -j -f '%Y-%m-%d %H:%M:%S' "$at:00" +%s 2>/dev/null && return 0
  date -j -f '%Y-%m-%d %H:%M:%S' "$at 00:00:00" +%s 2>/dev/null && return 0
  date -j -f '%H:%M:%S' "$at" +%s 2>/dev/null && return 0
  date -j -f '%H:%M:%S' "$at:00" +%s 2>/dev/null && return 0
  return 1
}

# startedAt is epoch MILLISECONDS on the real command. Divide when the value is large enough to be
# milliseconds; print anything implausibly small verbatim rather than formatting it. Feeding a small
# fixture integer to `date` yields a 1969/1970 timestamp, which is not obviously a rendering artifact
# when read in a status column -- it looks like a session that has been running since the epoch.
fmt_started() {
  local v="$1" secs
  case "$v" in ''|*[!0-9]*) printf 'unknown'; return ;; esac
  if [ "$v" -gt 100000000000 ]; then
    secs=$(( v / 1000 ))
  elif [ "$v" -gt 1000000000 ]; then
    secs="$v"
  else
    printf 'raw:%s' "$v"; return
  fi
  fmt_epoch "$secs" '%Y-%m-%d %H:%M' || printf '%s' "$v"
}

# Name first, then the verdict word: these lines get scanned down a column and grepped by status.
report_line() {
  local name="$1" json="$2" count ids holder
  count=$(printf '%s' "$json" | jq --arg n "$name" '[.[] | select(.name == $n)] | length')
  case "$count" in
    0) local sst="" swhy="" newer nrc
       IFS=$'\t' read -r sst swhy <<<"$(snapshot_seat "$name")"
       case "$sst" in
         live)    printf '%-28s LIVE-UNLISTED (%s; the sessions list here omits it)%s\n' "$name" "$swhy" "$(snapshot_context "$name")$(snapshot_version "$name")"; return ;;
         unknown) printf '%-28s UNKNOWN (%s)\n' "$name" "$swhy"; return ;;
         # Not MISSING: `up` reads that word as absent, and a stopped seat's old row would remain.
         stopped) printf '%-28s LISTED-STOPPED (%s; refresh it: fleet-canonicals refresh %s)\n' "$name" "$swhy" "$name"; return ;;
         # A seat started after the snapshot reads dead in it, and a sandbox cannot see its process
         # (snapshot_newer_record). Not MISSING either: the pid record names it, so `up` would
         # start a duplicate. Counted unhealthy by the *STARTING* arm of cmd_status.
         # A record the tool could not parse, modified after the snapshot, may be this seat caught
         # mid-write: UNKNOWN rather than MISSING, for the same reason.
         dead)    newer=$(snapshot_newer_record "$name"); nrc=$?
                  case "$nrc" in
                    0) printf '%-28s STARTING (a pid record started after the snapshot: %s)\n' "$name" "$newer"; return ;;
                    2) printf '%-28s UNKNOWN (an unreadable pid record %s was written after the snapshot; it may name this seat)\n' "$name" "$newer"; return ;;
                  esac ;;
         # The snapshot is fresh and does not list this declared seat: from a sandbox the direct reads
         # below cannot see another session's process, so "no holder" there proves nothing and MISSING
         # would invite a second launch. Outside a sandbox the direct reads are trusted, as before.
         '') newer=$(snapshot_newer_record "$name"); nrc=$?
             if [ "$nrc" = 2 ]; then
               printf '%-28s UNKNOWN (an unreadable pid record %s was written after the snapshot; it may name this seat)\n' "$name" "$newer"; return
             fi
             if [ "$SNAP_USE" = 1 ] && in_sandbox; then
               printf '%-28s UNKNOWN (the session snapshot lacks this seat, and this session is sandboxed, so a direct read cannot see its process)\n' "$name"; return
             fi ;;
       esac
       holder=$(live_holder "$name")
       # Not "MISSING": the word is what `up` and the health check read as absent.
       if [ -n "$holder" ]; then
         printf '%-28s LIVE-UNLISTED (%s; the sessions list omits it)\n' "$name" "$holder"
       elif [ "$(autostart_effective "$name" 2>/dev/null)" = false ]; then
         # An on-demand seat that is down is the intended state, not an absence. Its own word, so
         # neither `up`'s missing-set logic nor the health check below reads it as MISSING.
         printf '%-28s off (on demand)\n' "$name"
       else
         printf '%-28s MISSING\n' "$name"
       fi ;;
    1) local sst1="" swhy1=""
       IFS=$'\t' read -r sst1 swhy1 <<<"$(snapshot_seat "$name")"
       if [ "$sst1" = stopped ]; then
         printf '%-28s LISTED-STOPPED (%s; refresh it: fleet-canonicals refresh %s)\n' "$name" "$swhy1" "$name"
         return
       fi
       printf '%-28s OK        (%s, started %s)%s\n' "$name" \
         "$(printf '%s' "$json" | jq -r --arg n "$name" '.[]|select(.name==$n)|.id')" \
         "$(fmt_started "$(printf '%s' "$json" | jq -r --arg n "$name" '.[]|select(.name==$n)|.startedAt')")" \
         "$(snapshot_context "$name")$(snapshot_version "$name")" ;;
    *) ids=$(printf '%s' "$json" | jq -r --arg n "$name" \
              '[.[]|select(.name==$n)]|sort_by(.startedAt)|reverse|.[]|"\(.id)@\(.startedAt)"' | paste -sd' ' -)
       printf '%-28s DUPLICATE: %s sessions — %s\n' "$name" "$count" "$ids" ;;
  esac
}

# ---- commands ---------------------------------------------------------------

# Staged handoffs that were never placed into the handoffs directory.
#
# WHY THIS IS A STATUS CHECK RATHER THAN SOMEONE'S JOB. A canonical whose sandbox does not grant the
# repository holding the handoffs directory cannot write its handoff there, so it writes it to the
# staging dir and points at it. CONTINUITY is fine at that moment: `handoff --set` only requires the file to exist,
# so the successor resolves the pointer and reads it with nobody else involved. What lags is
# DURABILITY: staging is machine-local and backed up nowhere, so the file survives a recycle and not
# a lost disk.
#
# Placing it is a manual step, and until this check existed NOTHING reported that it had not
# happened. The only reason the backlog surfaced on 2026-09-21 was that one canonical wrote a warning
# into its own handoff header -- prose, noticed by a human, not a check.
#
# CORRECTED 2026-09-21: this comment used to add "a draft standard requested on 2026-09-06 had sat
# unplaced for fifteen days". That was FALSE. The document in question was placed the same day it
# was written, under a different name in a different directory, and this check reported it as an
# orphan for exactly that reason -- so the motivating example was itself a false positive produced
# by the defect fixed below. The check is still worth having; its justification is the unreported
# manual step, not that one anecdote.
#
# SEARCH A TREE, NOT ONLY THE HANDOFFS DIRECTORY, where one is configured (handoffs-search). One
# staged file was legitimately placed under a research directory beside handoffs/, so a
# handoffs-only comparison reported a false orphan -- and a check that cries wolf is one people
# learn to ignore, which is worse than no check.
#
# A NAME MATCH IS NOT THE ONLY EVIDENCE OF PLACEMENT, and assuming it was is what made this check
# cry wolf for fifteen days. Placement is a judgment: the hub may rename a staged draft, or fold it
# into a differently-named standing document, and the placed copy is then unreachable by filename
# no matter how wide the search. Nothing about that is irregular -- it is the normal outcome for
# anything that is not a dated park handoff.
#
# So a staged file may ALSO declare its own disposition, and the declaration is authoritative: a
# blockquote in the first 20 lines whose first bold run is PLACED or SUPERSEDED. That is the same
# header a placing session already writes into the staging copy by convention, so this reads a
# marker that exists rather than inventing a sidecar nobody will maintain. It is deliberately a
# HUMAN-OR-AGENT ASSERTION and not an inference: the check cannot tell a renamed-and-placed file
# from a lost one, and guessing in either direction is worse than reading a statement by whoever
# actually did the placing.
# Does the file declare that it has already been placed or superseded? See the comment above for
# why a declaration counts. Bounded to the header: a mention of the word further down is prose
# about some other document, not a statement about this one.
declares_placed() {
  head -n 20 "$1" 2>/dev/null | grep -qE '^>[[:space:]]*\*\*(PLACED|SUPERSEDED)'
}

unplaced_handoffs() {
  local staging="$FLEET_STATE/handoff-staging" f base
  [ -d "$staging" ] || return 0
  # Unconfigured, or configured to a tree this machine does not have: nothing to compare against,
  # so nothing is reported. A missing tree is not evidence that every staged file is unplaced.
  [ -n "$HANDOFFS_SEARCH" ] && [ -d "$HANDOFFS_SEARCH" ] || return 0
  for f in "$staging"/*.md; do
    [ -f "$f" ] || continue
    base=$(basename "$f")
    # -quit is not GNU-only: measured on macOS 26 (BSD find), it stops at the first match there too.
    find "$HANDOFFS_SEARCH" -name "$base" -not -path '*/.git/*' -print -quit 2>/dev/null | grep -q . && continue
    declares_placed "$f" && continue
    printf '%s\n' "$base"
  done
}

# edited_after_placement -- staged handoffs whose name is already placed but whose staging copy was
# edited AFTER that placement, one "<base><TAB><placed path>" line each. Measured 2026-11-17: a seat
# edited its staged handoff after `place` had committed it and re-set its pointer to the staging
# copy; `place`, matching by name, said "nothing to place", so the committed copy kept the old text.
# An edit means all three: the content differs from the placed file, is in no commit of it, and the
# staging copy is newer than the placed file's latest commit. The last condition keeps out an old
# draft that merely differs (prune_staging counts those as "kept"); a file git does not track has
# no commit to be newer than, so it is never reported.
edited_after_placement() {
  local staging="$FLEET_STATE/handoff-staging" f base placed ct mt
  [ -d "$staging" ] && [ -n "$HANDOFFS_SEARCH" ] && [ -d "$HANDOFFS_SEARCH" ] || return 0
  for f in "$staging"/*.md; do
    [ -f "$f" ] || continue
    base=$(basename "$f")
    is_canonical_handoff "$base" "$1" || continue
    declares_placed "$f" && continue
    placed=$(find "$HANDOFFS_SEARCH" -name "$base" -not -path '*/.git/*' -print -quit 2>/dev/null)
    [ -n "$placed" ] || continue
    cmp -s "$f" "$placed" && continue
    in_placed_history "$f" "$placed" && continue
    ct=$(git -C "$(dirname "$placed")" log -1 --format=%ct -- "$(basename "$placed")" 2>/dev/null)
    mt=$(file_mtime "$f") || continue
    [ -n "$ct" ] && [ "$mt" -gt "$ct" ] || continue
    printf '%s\t%s\n' "$base" "$placed"
  done
}

cmd_list() {
  # The fleet's canonicals as the record declares them: who exists and what each owns. A session
  # resolves the roster with this when it needs it, rather than carrying a copy in always-on context;
  # a hand-kept copy drifted once and went unnoticed for three weeks. FLEET-WIDE, unlike `status`:
  # addressing a peer does not depend on which machine runs it, so no machine filter applies here.
  [ $# -eq 0 ] || { printf 'usage: fleet-canonicals list\n' >&2; return 2; }
  local names rc n id m c
  names=$(fleet-decl --canonicals 2>/dev/null); rc=$?
  if [ "$rc" -eq 2 ]; then
    printf 'fleet-canonicals: the fleet record is unreadable (fleet-decl exit 2), so no list\n' >&2
    return 2
  fi
  [ -n "$names" ] || { printf 'fleet-canonicals: the fleet record declares no canonicals\n' >&2; return 1; }
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    id=$(fleet-decl --canonical "$n" canonicalIdentity 2>/dev/null) || id='(no canonicalIdentity declared)'
    m=$(fleet-decl --canonical-list "$n" canonicalMachines 2>/dev/null | paste -sd, -)
    c=$(fleet-decl --canonical "$n" canonicalContext 2>/dev/null) || c=""
    printf '%-28s %s  [runs on: %s]%s\n' "$n" "$id" "${m:-no machine declared}" "${c:+  [seat record: $c]}"
  done <<< "$names"
}

cmd_status() {
  local json name unhealthy=0 orphan orphans=0
  snapshot_gate status
  json=$(agents_json)
  autostart_default_note
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    line=$(report_line "$name" "$json")
    printf '%s\n' "$line"
    case "$line" in *MISSING*|*DUPLICATE*|*LIVE-UNLISTED*|*UNKNOWN*|*LISTED-STOPPED*|*STARTING*) unhealthy=1 ;; esac
  done < <(expected_names)
  while IFS= read -r orphan; do
    [ -n "$orphan" ] || continue
    orphans=$((orphans + 1))
    printf 'handoff UNPLACED  %s\n' "$orphan"
  done < <(unplaced_handoffs)
  if [ "$orphans" -gt 0 ]; then
    printf 'handoff UNPLACED  %d staged handoff(s) are machine-local only -- place them in %s\n' \
      "$orphans" "$HANDOFFS_DIR"
    unhealthy=1
  fi
  return "$unhealthy"
}

cmd_up() {
  local json name count script why holder started=0 refused=0 dry=0 failed=0 rc=0
  # `up` starts real, long-lived sessions, so it needs a way to be exercised that does not. Without
  # this the only way to test bring-up is to perform it.
  #
  # Parse properly and REFUSE anything unrecognized. The earlier `[ "$1" = --dry-run ]` form meant a
  # stray argument silently disabled the dry run and launched for real -- `up foo --dry-run` started
  # a live canonical. For a verb whose entire job is starting long-lived sessions, a typo must not be
  # the difference between a rehearsal and a launch.
  local wanted="" all=0 stub_set=0 stub_text="" force_set=0 force_text="" ua_all="" gate_out grc
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      --all) all=1; shift ;;
      --stub)    stub_set=1
                 case "${2:-}" in ''|-*) stub_text="" ;; *) stub_text=$2; shift ;; esac
                 shift ;;
      --force)   force_set=1
                 case "${2:-}" in ''|-*) force_text="" ;; *) force_text=$2; shift ;; esac
                 shift ;;
      -*) die "up: unknown option '$1' (usage: up [--dry-run] [--stub [reason] | --force [reason]] [--all | name...])" ;;
      *)
        # A NAME, not a filter that silently matches nothing. Resolve it now and refuse a typo:
        # treating an unrecognized word as "no filter" is how `up foo --dry-run` once launched the
        # whole fleet for real, and a name argument re-opens exactly that surface.
        canonical_declared "$1" \
          || die "up: '$1' is not a canonical declared for this machine (known: $(expected_names | tr '\n' ' '))"
        wanted="$wanted $1"
        shift ;;
    esac
  done
  [ -z "$wanted" ] || [ "$all" = "0" ] || die "up: give names or --all, not both"
  [ "$stub_set" = "1" ] && [ "$force_set" = "1" ] \
    && die "up: --stub and --force are opposites, not a pair.
  --stub REPLACES the recorded handoff with a generated 'nothing to inherit' note.
  --force KEEPS the recorded handoff and skips the freshness comparison.
  Pick the one that matches which of the two is actually wrong."
  snapshot_gate up
  json=$(agents_json)
  autostart_default_note
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    # With names given, consider only those; bare `up` considers every missing seat that autostarts.
    if [ -n "$wanted" ]; then
      case " $wanted " in *" $name "*) ;; *) continue ;; esac
    fi
    count=$(printf '%s' "$json" | jq --arg n "$name" '[.[]|select(.name==$n)]|length')
    if [ "$count" != "0" ]; then
      # Listed is not running: say so when the snapshot shows the listed seat stopped, rather than
      # skip it as though it were up.
      local lst="" lwhy=""
      IFS=$'\t' read -r lst lwhy <<<"$(snapshot_seat "$name")"
      [ "$lst" = stopped ] && printf 'REFUSED %-24s the sessions list still shows it, but it is not running (%s); a start would leave its old row beside the new one. Use: fleet-canonicals refresh %s\n' "$name" "$lwhy" "$name" >&2 && refused=1
      continue
    fi
    # An on-demand seat is started only when named or under --all. This is the one gate every
    # unnamed path shares: resume-at after a usage reset calls this verb bare, so it inherits it.
    # It sits after the live-session check so a seat that is already running is never reported as
    # skipped.
    if [ -z "$wanted" ] && [ "$all" = "0" ] && [ "$(autostart_effective "$name")" = false ]; then
      printf 'skipped %-24s on demand (autostart is false); name it, or use --all\n' "$name"
      continue
    fi
    # The snapshot sees from outside the sandbox: a seat it shows running, or cannot read, is not
    # started from here.
    local sst="" swhy="" newer="" nrc
    IFS=$'\t' read -r sst swhy <<<"$(snapshot_seat "$name")"
    case "$sst" in
      live)    printf 'REFUSED %-24s the session snapshot shows it running though the sessions list here omits it: %s\n' "$name" "$swhy" >&2
               refused=1; continue ;;
      unknown) printf 'REFUSED %-24s UNKNOWN in the session snapshot (%s); not starting a seat whose state cannot be read\n' "$name" "$swhy" >&2
               refused=1; continue ;;
      stopped) printf 'REFUSED %-24s the sessions list still shows it, but it is not running (%s); a start would leave its old row beside the new one. Use: fleet-canonicals refresh %s\n' "$name" "$swhy" "$name" >&2
               refused=1; continue ;;
      dead)    newer=$(snapshot_newer_record "$name"); nrc=$?
               if [ "$nrc" != 1 ]; then
                 printf 'REFUSED %-24s reads dead in the session snapshot, but %s (%s); it may be running. Retry after the next snapshot, or ask the runner: fleet-canonicals request up %s --reason '"'"'<why>'"'"'\n' "$name" "$(newer_clause "$nrc")" "$newer" "$name" >&2
                 refused=1; continue
               fi ;;
      # The snapshot is fresh and does not list this declared seat. From a sandbox another session's
      # process is hidden, so the direct reading below ("no holder") proves nothing and would start a
      # duplicate of a seat that is running; `status` reports the same seat UNKNOWN. A record the tool
      # cannot parse, modified since the snapshot, may be that seat caught mid-write.
      '')      newer=$(snapshot_newer_record "$name"); nrc=$?
               if [ "$nrc" = 2 ]; then
                 printf 'REFUSED %-24s not in the session snapshot, and %s (%s); not starting a seat whose state cannot be read. Retry after the next snapshot, or ask the runner: fleet-canonicals request up %s --reason '"'"'<why>'"'"'\n' "$name" "$(newer_clause 2)" "$newer" "$name" >&2
                 refused=1; continue
               fi
               if in_sandbox; then
                 printf 'REFUSED %-24s the session snapshot lacks this seat, and this session is sandboxed, so a direct read cannot see its process; not starting a seat whose state cannot be read. Ask the runner, which works outside every sandbox: fleet-canonicals request up %s --reason '"'"'<why>'"'"'\n' "$name" "$name" >&2
                 refused=1; continue
               fi ;;
    esac
    holder=$(live_holder "$name")
    if [ -n "$holder" ]; then
      printf 'REFUSED %-24s a live process holds the name though the sessions list omits it: %s\n' "$name" "$holder" >&2
      refused=1
      continue
    fi
    # Where this runs, and the launch fragment: before the dry-run branch, so a rehearsal refuses
    # what the real launch would.
    if ! why=$(launch_preflight); then
      printf 'REFUSED %-24s %s\n' "$name" "$why" >&2
      refused=1
      continue
    fi
    if ! script=$(launch_desc "$name"); then
      # Deliberately refuse rather than synthesize a launch. The declaration carries the working
      # directory, the model tier and the role; a guessed launch would start a session that looks
      # right and knows nothing.
      printf 'REFUSED %-24s not fully declared in the fleet record\n' "$name" >&2
      refused=1
      continue
    fi
    # The handoff is checked HERE, before the dry-run branch, so a rehearsal refuses what the real
    # launch would. launch_canonical checks it again; this one is for the message and the dry run.
    if ! why=$(resolve_handoff "$name" 2>&1 >/dev/null); then
      printf 'REFUSED %-24s %s\n' "$name" "$why" >&2
      read_pointer "$name" >/dev/null 2>&1 || handoff_next_step "$name" >&2
      refused=1
      continue
    fi
    # THE HANDOFF FRESHNESS GATE, as `refresh` and `down` run it, and fed the FULL listing: a stopped
    # row still names the session that last ran, so the comparison is made against it rather than
    # skipped for want of a live row. A seat with no row at all has its last session recovered from its
    # transcripts, and a seat shown never to have run passes on init's first-launch handoff. Before the dry-run branch, so a rehearsal refuses what
    # the real launch would. Each seat is gated in a subshell: a refusal (the gate dies) is reported
    # for that seat and the others proceed, with a nonzero status at the end. `refresh` and `init`
    # have set UP_GATE_DONE (refresh already ran the gate for its seat; init has no earlier session), so it is not run twice
    # and a `refresh --force` is not undone here.
    if [ "${UP_GATE_DONE:-0}" != 1 ]; then
      [ -n "$ua_all" ] || ua_all=$(agents_json_all) || { refused=1; continue; }
      gate_out=$(handoff_gate "$name" "$ua_all" "$stub_set" "$stub_text" up "$force_set" "$force_text" "$dry" 2>&1); grc=$?
      if [ "$grc" -ne 0 ]; then
        printf 'REFUSED %-24s the handoff freshness gate\n%s\n' "$name" "$gate_out" >&2
        refused=1
        continue
      fi
      printf '%s\n' "$gate_out"
    fi
    if ! why=$(prepare_context "$name" 2>&1); then
      printf 'REFUSED %-24s %s\n' "$name" "$why" >&2
      refused=1
      continue
    fi
    if ! why=$(compose_settings "$name" /unused 2>&1 >/dev/null); then
      printf 'REFUSED %-24s %s\n' "$name" "$why" >&2
      refused=1
      continue
    fi
    if [ "$dry" = "1" ]; then
      printf 'would start %-20s %s\n' "$name" "$script"
      prepare_context "$name" 2>/dev/null
      [ -z "$CTX_PATH" ] || printf '  seat record %s\n' "$CTX_PATH"
      read_launch_env 2>/dev/null
      [ -z "${LAUNCH_ENV[*]+x}" ] || printf '  launch env %s (%s variables)\n' "$FLEET_LAUNCH_ENV" "${#LAUNCH_ENV[@]}"
      started=$((started + 1))
      continue
    fi
    # RE-CHECK THE HOLDER at the last moment before launching. The check above ran before the
    # declaration and handoff reads, and a session resumed from the agents view in between holds the
    # name by the time the launch runs; launching then starts a second session under it. Re-reading
    # the pid records here NARROWS that window to the time `launch_canonical` takes to start; it does
    # NOT close it. Nothing here can lock the agents view out, so a resume landing inside the launch
    # itself still races.
    holder=$(live_holder "$name")
    if [ -n "$holder" ]; then
      printf 'REFUSED %-24s a live process took the name while up was checking: %s\n' "$name" "$holder" >&2
      refused=1
      continue
    fi
    printf 'starting %-23s %s\n' "$name" "$script"
    # </dev/null is LOAD-BEARING. This loop reads from `< <(expected_names)`, so the body's stdin is
    # the REMAINING names stream, and the launched `claude` inherits it.
    # Claude Code appends piped stdin to its prompt argument, so without this redirect the launched
    # canonical starts with the leftover roster names glued onto its launch prompt, and the read
    # DRAINS the stream so every canonical after it is never started while `up` still reports
    # success. Observed 2026-08-29: three consecutive sessions of one canonical came up with the
    # stray name of the one canonical sorting after it appended to their first message.
    # The launch's EXIT STATUS is the only evidence the session actually started.
    # This used to increment unconditionally, so a failed launch still printed
    # "started 1" and `up` still returned 0 -- the false-green shape the fleet has a
    # standing rule about, produced by our own runner. Measured 2026-09-01: a launch died
    # with `EROFS: read-only file system, mkdir '~/.claude/jobs/<id>'` (a sandboxed
    # session cannot create the job directory) and `up` reported success anyway.
    launch_canonical "$name"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      printf 'FAILED  %-24s launch exited %s\n' "$name" "$rc" >&2
      failed=1
      continue
    fi
    started=$((started + 1))
  done < <(expected_names)
  printf 'started %s\n' "$started"
  return $(( refused | failed ))
}

# self_pid_from_json JSON -- the pid of the session this command is running inside, if it is listed.
# Never signal it: its own row is a legitimate target the moment a name matches, and killing it
# mid-run would look exactly like a crash.
self_pid_from_json() {
  local _json=$1 _p _listed

  # Preferred: the harness tells us which session we are.
  if [ -n "${CLAUDE_SESSION_ID:-}" ]; then
    _p=$(printf '%s' "$_json" | jq -r --arg s "$CLAUDE_SESSION_ID" \
           '.[]|select(.sessionId == $s)|.pid // empty' | head -n1)
    [ -z "$_p" ] || { printf '%s\n' "$_p"; return 0; }
  fi

  # Fallback, and in practice the path that actually runs: CLAUDE_SESSION_ID is NOT exported into
  # the environment a session's own shell commands see, so the guard above silently resolved to
  # nothing every time it was invoked the way it is really invoked -- a guard that had never fired.
  # The session process is an ANCESTOR of whatever shell is running this, so walk up and match
  # against the listed pids. Verified: a session listed at pid N is reachable from $$ via ppid.
  _listed=$(printf '%s' "$_json" | jq -r '.[]|.pid // empty')
  [ -n "$_listed" ] || return 0
  _p=$$
  while [ -n "$_p" ] && [ "$_p" -gt 1 ] 2>/dev/null; do
    case "
$_listed
" in *"
$_p
"*) printf '%s\n' "$_p"; return 0 ;; esac
    _p=$(ps -o ppid= -p "$_p" 2>/dev/null | tr -d ' ')
  done
  return 0
}

# close_one NAME PID ID DRY VERB -- stop a session's process, then delete its row.
#
# BOTH halves are required, and that was measured rather than assumed: a TERMed session leaves the
# default `claude agents --json` listing but REMAINS in `--all` as a `done` row, so the agents view
# still has something to click -- the exact clutter closing is meant to remove. `claude rm <id>`
# deletes the row and keeps the transcript, so the session stays deliberately resumable: deleting is
# not destroying. It is also the safer of the two deletion paths, preserving a Claude-created
# worktree that holds uncommitted changes where agent-view deletion discards one.
#
# Shared by `dedupe` and `stop` so there is exactly one implementation of "close a session".
close_one() {
  local name=$1 pid=$2 id=$3 dry=$4 verb=${5:-close} ving=${6:-closing}
  if [ "$dry" = "1" ]; then
    printf 'would %s %-21s pid %s (id %s)\n' "$verb" "$name" "$pid" "$id"
    return 0
  fi
  printf '%-8s %-24s pid %s (id %s)\n' "$ving" "$name" "${pid:-none}" "$id"
  # An EXITED session has a row but no live process. Signaling is a no-op there; the row deletion
  # below is the whole point, so an absent pid must not skip it.
  [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null || true
  for _ in 1 2 3 4 5; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then
    printf '  did not exit on TERM after 5s; sending KILL\n'
    kill -KILL "$pid" 2>/dev/null || true
  fi
  if [ -n "$id" ]; then
    # </dev/null for the same reason as the launch in cmd_up: close_one runs inside loops fed by
    # `<<< "$rows"` and `< <(expected_names)`, so anything here that reads stdin eats the rows that
    # have not been closed yet.
    "$(claude_bin)" rm "$id" </dev/null >/dev/null 2>&1 \
      || printf '  could not delete row %s; it will still be listed under --all\n' "$id"
  fi
}

cmd_dedupe() {
  local dry=0 json name pids self_pid targets=0 only=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      -*) die "dedupe: unknown option '$1' (usage: dedupe [--dry-run] [<name>])" ;;
      *)
        [ -n "$only" ] && die "dedupe: one canonical name at a time (got '$only' and '$1')"
        only="$1"; shift ;;
    esac
  done

  # A name that is not on the roster is REFUSED, not silently skipped. Without this a typo walks
  # the same path as a clean fleet -- zero eligible names, "0 target(s)", exit 0 -- and the caller
  # reads a no-op as a completed dedupe. Same failure shape the `read` placeholder guard below
  # exists to prevent, one layer up.
  if [ -n "$only" ]; then
    expected_names | grep -qxF -- "$only" || die \
      "dedupe: '$only' is not a canonical name; expected one of: $(expected_names | paste -sd' ' -)"
  fi

  json=$(agents_json_all)
  self_pid=$(self_pid_from_json "$json")

  while IFS= read -r name; do
    [ -n "$name" ] || continue
    # Only names that are BOTH expected and duplicated are eligible; sort newest-first and drop the
    # head, so the survivor is the one whose name would resolve anyway.
    pids=$(printf '%s' "$json" | jq -r --arg n "$name" \
            '[.[]|select(.name==$n)] | select(length > 1) | sort_by(.startedAt) | reverse
             | .[1:] | .[] | "\(.pid // "-") \(.id)"')
    [ -n "$pids" ] || continue
    while IFS=' ' read -r pid id; do
      # id, not pid, is the guard: an exited row has no pid and is precisely what needs deleting.
      # The pid arrives as a literal "-" placeholder rather than an empty field, because `read`
      # collapses a leading empty field and would otherwise put the ID into $pid and leave $id empty
      # -- silently skipping exactly the rows this is here to close.
      [ -n "$id" ] || continue
      [ "$pid" = "-" ] && pid=""
      if [ -n "$self_pid" ] && [ "$pid" = "$self_pid" ]; then
        printf 'skip     %-24s pid %s is this session\n' "$name" "$pid"
        continue
      fi
      targets=$((targets + 1))
      close_one "$name" "$pid" "$id" "$dry" close closing
    done <<< "$pids"
    # See cleanup_tmproot_if_gone: this only ever deletes when the row(s) just closed were the
    # LAST ones for $name, which dedupe -- by construction -- never leaves. Included anyway so the
    # rare case (a survivor that was never launched through this tool, so its root is untracked
    # and the stale record belongs to an already-gone duplicate) still gets cleaned up.
    [ "$dry" = "1" ] || cleanup_tmproot_if_gone "$name"
  done < <(if [ -n "$only" ]; then printf '%s\n' "$only"; else expected_names; fi)
  printf '%s target(s)\n' "$targets"
}


# ---- clean: scratch roots whose session is gone ------------------------------
# Every launch gets a root under $FLEET_TMPROOT_PREFIX (see new_tmproot), and `down`, `refresh` and
# `dedupe` remove the RECORDED one when a name is left with no session. Three kinds escape that and
# stay forever on a machine with no session-end hook to delete them: the root of a session that
# ended without either verb (a crash, a restart of the daemon), the root a fork's predecessor used
# once the fork overwrote the name's record, and a recorded root that `rm_tmproot` declined. This
# removes those.
#
# WHAT A RUNNING SESSION OWNS cannot be read from it: the root reaches the session through
# `--settings`, so it is in no process environment. So ownership is decided from the sessions
# listing, Claude Code's own pid records, and the per-name root record this tool keeps, and every
# case those cannot settle KEEPS:
#   - a running session is one the live listing shows, OR a live process whose pid record names the
#     canonical: the listing leaves out a job whose state reads `done` or `failed` while its process
#     still runs (measured: on one machine every running seat read `failed`, and before this check
#     clean removed all of their roots);
#   - no running session under the name(s) a root's shape belongs to: the root is removable;
#   - exactly one, whose recorded root was written no later than it started: that root is its, and
#     only that one is kept (a record written after the session started may be another launch's);
#   - one with no usable record, or more than one (duplicates, each with a root): keep them all;
#   - a live process the listing omits: keep them all, since its start time is in no listing row.
# The pid-record check sees nothing inside the Linux sandbox, where /proc shows only the sandbox's
# own processes (measured: 8 there, while other seats' roots under /tmp stay visible), and cannot
# run without the queue script and python3. Either way every unlisted seat would read as gone, so clean
# refuses rather than guess.
# A root younger than CLEAN_MIN_AGE is kept whatever the listing says, because a launch records its
# root and creates it BEFORE its session appears in the listing. And only an exact
# c-<short name>-XXXXXX directory for a declared canonical is ever a candidate: not a symlink, not a
# file, not a near-miss of the shape, and not anything a canonical this record does not declare made.
CLEAN_MIN_AGE=600

# clean_keep_for SHORT JSON NAMES UNLISTED -- which roots of this short name a running session may
# own: prints `none`, `all`, `live` (a live process the listing omits holds the name), or the one
# root path to keep. UNLISTED is the newline-separated names a live pid record holds.
clean_keep_for() {
  local short=$1 json=$2 names=$3 unlisted=$4 n live="" count rp root started rec_m
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    [ "$(tmproot_short "$n")" = "$short" ] || continue
    count=$(printf '%s' "$json" | jq --arg n "$n" '[.[]|select(.name==$n)]|length')
    if [ "$count" = "0" ]; then
      printf '%s\n' "$unlisted" | grep -qxF -- "$n" || continue
      count=live
    fi
    live="$live$n:$count"$'\n'
  done <<< "$names"
  live=$(grep -v '^$' <<< "$live")
  [ -n "$live" ] || { printf 'none\n'; return; }
  # More than one name sharing the short, or more than one session under one name: each may own a
  # root of this shape, and nothing records which is whose.
  [ "$(printf '%s\n' "$live" | wc -l | tr -d '[:space:]')" = 1 ] || { printf 'all\n'; return; }
  n=${live%%:*}; count=${live##*:}
  [ "$count" = live ] && { printf 'live\n'; return; }
  [ "$count" = 1 ] || { printf 'all\n'; return; }
  rp=$(tmproot_path "$n")
  [ -r "$rp" ] || { printf 'all\n'; return; }
  root=$(head -n 1 "$rp" 2>/dev/null)
  [ -n "$root" ] && [ -d "$root" ] || { printf 'all\n'; return; }
  started=$(to_secs "$(holder_field "$json" "$n" startedAt)") || { printf 'all\n'; return; }
  rec_m=$(file_mtime "$rp") || { printf 'all\n'; return; }
  # A launch writes the record moments before it starts the session; a record written well AFTER
  # the session started belongs to some later launch, and this session's own root is unknown.
  [ "$rec_m" -le $(( started + 120 )) ] || { printf 'all\n'; return; }
  printf '%s\n' "$root"
}

cmd_clean() {
  local dry=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      *) die "clean: unknown argument '$1' (usage: clean [--dry-run])" ;;
    esac
  done
  local json names shorts now d base s owner keep mt n rp removed=0 failed=0
  # Fail closed: agents_json exits 2 when the listing cannot be read, before anything is removed.
  # An unreadable listing is not an empty fleet, and reading it as one would remove every root.
  json=$(agents_json) || exit 2
  names=$(all_canonical_names) || die "clean: the canonical names could not be read (fleet-decl exit $?)"
  [ -n "$names" ] || die "clean: no canonical names declared -- cannot tell this tool's roots from anything else"
  shorts=$(while IFS= read -r n; do [ -n "$n" ] && printf '%s\n' "$(tmproot_short "$n")"; done <<< "$names" | sort -u)
  # Seats the live listing omits while their process runs (see the header above). Fail closed.
  if [ "$(cat "${FLEET_PROC_ROOT:-/proc}/1/comm" 2>/dev/null)" = bwrap ]; then
    printf 'clean: refusing to run inside a sandbox: other sessions'"'"' processes are hidden\n' >&2
    printf '  from here, so every seat the sessions list omits would read as gone. Run it from a plain terminal.\n' >&2
    exit 2
  fi
  local q unlisted
  q=$(queue_script) || { printf 'clean: fleet-canonicals-queue is not installed beside %s, so live processes the sessions list omits cannot be found; removing nothing\n' "${FLEET_CANONICALS_ARGV0:-$0}" >&2; exit 2; }
  command -v python3 >/dev/null 2>&1 || { printf 'clean: python3 is required to find live processes the sessions list omits; removing nothing\n' >&2; exit 2; }
  # shellcheck disable=SC2086 # canonical names hold no whitespace; one argument each
  unlisted=$(python3 "$q" live-holders $names 2>/dev/null) \
    || { printf 'clean: the live-process check failed; removing nothing\n' >&2; exit 2; }
  unlisted=$(printf '%s\n' "$unlisted" | cut -f 1 | sort -u)
  # A fresh snapshot adds every seat it shows live or cannot read: either may own a root.
  snapshot_gate clean
  if [ "$SNAP_USE" = 1 ]; then
    unlisted=$( { printf '%s\n' "$unlisted"
                  jq -r '.seats | to_entries[] | select(.value.state != "dead") | .key' "$SNAPSHOT_FILE" 2>/dev/null
                } | grep -v '^$' | sort -u)
  fi
  now=$(date +%s)
  for d in "$FLEET_TMPROOT_PREFIX"/c-*; do
    [ -e "$d" ] || [ -L "$d" ] || continue
    base=${d##*/}
    owner=""
    while IFS= read -r s; do
      [ -n "$s" ] || continue
      case "$base" in
        "c-$s-"[A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9]) owner=$s; break ;;
      esac
    done <<< "$shorts"
    if [ -z "$owner" ]; then
      printf 'keep     %s  (not the shape of a root made for a declared canonical)\n' "$d"; continue
    fi
    if [ -L "$d" ] || [ ! -d "$d" ]; then
      printf 'keep     %s  (not a real directory)\n' "$d"; continue
    fi
    # The caller's own root, whatever the records say.
    if [ "${CLAUDE_CODE_TMPDIR:-}" = "$d" ] || case "${TMPDIR:-}/" in "$d"/*) true ;; *) false ;; esac; then
      printf 'keep     %s  (this session'"'"'s own root)\n' "$d"; continue
    fi
    keep=$(clean_keep_for "$owner" "$json" "$names" "$unlisted")
    case "$keep" in
      all)  printf 'keep     %s  (a running session under that name may own it)\n' "$d"; continue ;;
      live) printf 'keep     %s  (a live process holds the name, though the sessions list omits it)\n' "$d"; continue ;;
      none) ;;
      *)    if [ "$keep" = "$d" ]; then
              printf 'keep     %s  (the running session'"'"'s recorded root)\n' "$d"; continue
            fi ;;
    esac
    mt=$(file_mtime "$d") || mt=""
    if [ -z "$mt" ] || [ $(( now - mt )) -lt "$CLEAN_MIN_AGE" ]; then
      printf 'keep     %s  (younger than %ss, or its age is unknown; a launch may be starting)\n' "$d" "$CLEAN_MIN_AGE"
      continue
    fi
    if [ "$dry" = "1" ]; then
      printf 'would remove %s\n' "$d"; removed=$((removed + 1)); continue
    fi
    if rm -rf -- "$d" 2>/dev/null && [ ! -e "$d" ]; then
      printf 'removed  %s\n' "$d"; removed=$((removed + 1))
      # A record that named this root now names nothing; clear it so `down` does not report it.
      while IFS= read -r n; do
        [ -n "$n" ] || continue
        rp=$(tmproot_path "$n")
        [ -r "$rp" ] && [ "$(head -n 1 "$rp" 2>/dev/null)" = "$d" ] && rm -f -- "$rp"
      done <<< "$names"
    else
      printf 'FAILED   %s  (could not remove it)\n' "$d" >&2; failed=1
    fi
  done
  if [ "$dry" = "1" ]; then printf '%s root(s) would be removed\n' "$removed"
  else printf '%s root(s) removed\n' "$removed"; fi
  return "$failed"
}

# Newest reset stamp, for one window, across this machine's cached status-line payloads.
# usage_reset_epoch <key>: five_hour_resets_at (the default) or seven_day_resets_at.
#
# WHY THIS SOURCE. The status line is the only surface Claude Code hands rate-limit data to; no hook
# receives any of it. A status-line recorder, where a domain installs one, persists that slice per
# session, so this reads a real reported value rather than guessing a wall-clock time or assuming
# five hours from some event. Newest wins, because a fresher payload reflects the current window.
# The source is OPTIONAL: a machine without a recorder has no cache, and the waiting verbs then run
# from --at alone (see no_reset_die).
usage_cache_dir() { printf '%s/claude-usage' "${XDG_RUNTIME_DIR:-/tmp}"; }

# Is there any reset source at all? Distinguishes "this machine records no usage" (ask for --at)
# from "it records usage but has no 5-hour value" (a 7-day-only plan, or not cached yet).
usage_cache_present() {
  local f
  for f in "$(usage_cache_dir)"/*.json; do [ -f "$f" ] && return 0; done
  return 1
}

usage_reset_epoch() {
  local key="${1:-five_hour_resets_at}"
  local dir; dir=$(usage_cache_dir)
  [ -d "$dir" ] || return 1
  find "$dir" -maxdepth 1 -name '*.json' -type f -print0 2>/dev/null \
    | xargs -0 -r jq -r --arg k "$key" '.[$k] // empty' 2>/dev/null \
    | sort -n | tail -1
}

# Resolve the epoch to wait for. Shared by both waiting verbs so they cannot drift apart in how
# they read the clock. Prints the epoch, or nothing and returns 1 -- the CALLER dies, because `die`
# inside a command substitution exits only the subshell and would otherwise be silently swallowed.
reset_target() {
  local at="${1:-}"
  if [ -n "$at" ]; then
    parse_time "$at" || return 1
  else
    usage_reset_epoch
  fi
}

# Called when no 5-hour reset is cached and no --at was given. With no cache at all the machine
# simply records no usage, and --at is the whole interface. On a plan whose only rolling limit
# is the 7-day window the payload's five_hour is null, so "nothing cached" is not a gap to fill by
# waiting: a resume-after-reset means waiting until the weekly boundary, which can be days off, and
# that is not what these verbs are for. Say so, with the weekly reset time, rather than reporting
# "no reset time cached" as if a later retry would help. USAGE_WINDOW=5h declares that a 5-hour
# window is expected, so the plain "not cached yet" message applies there.
no_reset_die() {
  local verb="$1" weekly
  usage_cache_present \
    || die "$verb: no usage reset time is recorded on this machine (nothing in $(usage_cache_dir)/*.json, which a status-line recorder writes where one is installed). Pass --at '<time>' to wait until a time of your choosing"
  if [ "${USAGE_WINDOW:-auto}" != 5h ]; then
    weekly=$(usage_reset_epoch seven_day_resets_at)
    if [ -n "$weekly" ]; then
      die "$verb: this plan has no 5-hour window (the weekly one resets $(fmt_epoch "$weekly" '%a %Y-%m-%d %H:%M %Z')); a resume-after-reset is not meaningful on a 7-day-only plan. Pass --at '<time>' to wait for a time of your choosing, or set USAGE_WINDOW=5h if a 5-hour window is expected"
    fi
  fi
  die "$verb: no reset time cached yet -- pass --at '<time>' instead"
}

# Seconds to wait, from a target epoch. Wakes slightly AFTER the reported reset rather than exactly
# on it: the stamp is the boundary itself, and a boundary is the one moment a launch can still be
# refused. Never negative -- a target already in the past means "go now", not "sleep forever".
reset_delay() {
  local target="$1" grace="$2" now delay
  now=$(date +%s)
  delay=$(( target - now + grace ))
  [ "$delay" -gt 0 ] || delay=0
  printf '%s\n' "$delay"
}

# wait-for-reset -- block until the usage window resets, then exit. It launches nothing.
#
# THIS IS THE IN-SESSION FORM, and the one an agent should reach for. A live session runs it with
# the Bash tool's run_in_background, and the harness re-invokes that session when it exits. The
# session therefore resumes ITSELF: no scheduler, no second session, no handoff, nothing to clean
# up afterwards.
#
# It exists as a verb rather than as a one-liner in a written rule for one reason: the one-liner is
# where the variation was. Every session that improvised it recomputed the delay by hand from a
# time it had to work out first, which is both the fiddly part and the part with no feedback if it
# is wrong. One command, no arguments, nothing to compute.
#
# It prints its own PID on the first line so that "verify it is actually armed before saying it is"
# is a single check rather than a hunt through the process table.
cmd_wait_for_reset() {
  local dry=0 at='' grace=60

  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1 ;;
      --at)      shift; at="${1:-}" ;;
      *)         die "wait-for-reset: unknown argument '$1'" ;;
    esac
    shift
  done

  local target delay
  # No --at and no cache directory at all fails inside reset_target too; that is "nothing cached",
  # not an unparseable time, so it takes the same path as an empty result.
  target=$(reset_target "$at") \
    || { [ -z "$at" ] && no_reset_die wait-for-reset; die "wait-for-reset: could not parse time '$at'"; }
  [ -n "$target" ] || no_reset_die wait-for-reset
  delay=$(reset_delay "$target" "$grace")

  printf 'wait-for-reset: ARMED pid %s -- window resets %s, waking %ss later, in %dm\n' \
    "$$" "$(fmt_epoch "$target" '%H:%M %Z')" "$grace" "$(( delay / 60 ))"

  if [ "$dry" = "1" ]; then
    printf 'wait-for-reset: dry run -- not sleeping\n'
    return 0
  fi

  sleep "$delay"
  printf 'wait-for-reset: reset passed at %s -- resume work\n' "$(date '+%H:%M %Z')"
}

# resume-at -- wait until the usage window resets, then launch whatever is missing and autostarts.
# A seat that is off (see ON-DEMAND SEATS) stays down: this is an unnamed path.
#
# THE OUT-OF-SESSION FORM: use it when nothing will be alive to wake up. Same wait as
# wait-for-reset, followed by `up`. It installs nothing and schedules nothing; kill it and no trace
# survives, which is what distinguishes it from the timer-based approach that was rejected.
cmd_resume_at() {
  local dry=0 at='' grace=60

  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1 ;;
      --at)      shift; at="${1:-}" ;;
      *)         die "resume-at: unknown argument '$1'" ;;
    esac
    shift
  done

  local target delay
  # No --at and no cache directory at all fails inside reset_target too; that is "nothing cached",
  # not an unparseable time, so it takes the same path as an empty result.
  target=$(reset_target "$at") \
    || { [ -z "$at" ] && no_reset_die resume-at; die "resume-at: could not parse time '$at'"; }
  [ -n "$target" ] || no_reset_die resume-at
  delay=$(reset_delay "$target" "$grace")

  printf 'resume-at: window resets %s; waking %ss after that, in %dm\n' \
    "$(fmt_epoch "$target" '%H:%M %Z')" "$grace" "$(( delay / 60 ))"

  if [ "$dry" = "1" ]; then
    printf 'resume-at: dry run -- not sleeping, not launching\n'
    return 0
  fi

  sleep "$delay"
  printf 'resume-at: reset passed at %s; launching\n' "$(date '+%H:%M %Z')"
  cmd_up
}


# ---- handoff pointer ---------------------------------------------------------
# Deliberately explicit rather than derived. Resolving "the newest handoff for this canonical"
# from the filesystem was measured and killed: two handoffs for one canonical shared a date and
# lexical sort picked the wrong one; mtime picked the right one only on this machine and would be
# wrong on a fresh clone; and most handoff filenames carry no canonical name at all.
#
# The freshness gate (handoff_gate) does read file names, but only to REFUSE, never to choose: it
# looks at names matching the standard `stage` shape exactly (date, HHMM, this seat's literal name,
# park or checkpoint), and a name that does not match is ignored, so the measured failures above
# cannot recur through it. The pointer stays whatever the operator recorded.

pointer_path() { printf '%s/%s.handoff' "$FLEET_STATE" "$1"; }

# handoff_next_step NAME -- for a refusal that found NO pointer: the command that records one. It
# SUGGESTS and never sets, for the reason above: a file name is weak evidence of which handoff a
# seat should read. A file is named only when exactly one handoff in the staging or handoffs
# directory carries NAME in its file name, and then as a candidate to check; with none or several,
# the choice is the operator's.
handoff_next_step() {
  local n=$1 d c count=0 one="" where=""
  for d in "$FLEET_STATE/handoff-staging" "$HANDOFFS_DIR"; do
    [ -n "$d" ] && [ -d "$d" ] || continue
    where="$where $d"
    for c in "$d"/*-"$n"-*.md; do
      [ -f "$c" ] || continue
      count=$((count + 1)); one=$c
    done
  done
  if [ "$count" = 1 ]; then
    printf '  Next step, if this is the handoff for its last sitting (the only file naming %s):\n' "$n"
    printf '      fleet-canonicals handoff %s --set %s\n' "$n" "$one"
  else
    printf '  Next step: record the handoff it should read, then retry:\n'
    printf '      fleet-canonicals handoff %s --set <path-to-handoff>\n' "$n"
    if [ "$count" = 0 ]; then
      printf '  (none carries %s in its file name in:%s)\n' "$n" "${where:- no handoff directory}"
    else
      printf '  (%s handoff files carry %s in their names in:%s; choose the one for its last sitting)\n' \
        "$count" "$n" "$where"
    fi
  fi
}

# ONE reader for the recorded pointer, used by the `handoff` verb and by the launcher.
#
# The launcher used to get this by re-invoking `"$0" handoff "$name"`, which was wrong in a way
# that only showed up outside production: `$0` here is the chezmoi SOURCE file, which is not
# executable, so every launch failed with "Permission denied" the moment the tool was exercised
# from the source tree rather than the deployed copy. It worked deployed, which is the worst
# version of a bug -- correct everywhere except where it is tested.
#
# Extracted rather than copied: two readers of the same pointer format is the drift this file
# already avoids for the agents listing and the record.
read_pointer() {
  local ptr target
  ptr=$(pointer_path "$1")
  [ -r "$ptr" ] || return 1
  target=$(sed -e 's/#.*//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$ptr" | grep -v '^$' | head -n1)
  [ -n "$target" ] || return 1
  printf '%s' "$target"
}

# resolve_handoff NAME -- the handoff a LAUNCH may name: the pointer's target, only when that file
# exists. read_pointer stays unchecked because `place` and `stage` need the recorded text even when
# it is wrong; everything that composes "Read <handoff> first" goes through this instead. Before it
# existed, a pointer whose file had gone launched a successor told to read a file that was not
# there, with exit 0. The reason goes to stderr, in the words `handoff` uses for the same states.
resolve_handoff() {
  local target
  if ! target=$(read_pointer "$1"); then
    printf 'no handoff recorded for %s (expected %s)\n' "$1" "$(pointer_path "$1")" >&2
    return 1
  fi
  if [ ! -e "$target" ]; then
    printf 'handoff for %s points at a missing file: %s\n' "$1" "$target" >&2
    return 1
  fi
  local why
  if why=$(handoff_problem "$target"); then
    printf 'handoff for %s %s\n' "$1" "$why" >&2
    return 1
  fi
  printf '%s' "$target"
}

# handoff_problem FILE -- print why a launch must not name FILE, and succeed; fail when it may.
#
# A launch tells its successor to read one file and resume the work it describes, so that file must
# be a handoff the fleet's own tooling put in place, not whatever a pointer happens to name: a
# wrong pointer, a half-written draft, a document edited after it was written. Two checks:
#   - LOCATION: the file is inside the staging directory, the directory `--stub` writes to, or a
#     configured handoffs tree (`handoffs`, `handoffs-search`), compared after resolving its
#     directory physically, so a `..` or a
#     symlinked directory cannot climb out, and the file is not itself a symbolic link.
#   - PROVENANCE, where the file sits in a git repository: committed, and unchanged since its last
#     commit, so what the successor reads is what passed that repository's commit gates.
# A staged copy is not in git and gets the location check alone. Requiring a commit for it would
# make every relaunch wait on the hub's `place`, so one stalled hub would stall the fleet.
handoff_problem() {
  local f=$1 d base phys root r inside="" roots=""
  if [ -L "$f" ]; then printf 'is a symbolic link: %s' "$f"; return 0; fi
  d=$(cd "$(dirname "$f")" 2>/dev/null && pwd -P) \
    || { printf 'is in a directory that cannot be read: %s' "$f"; return 0; }
  base=$(basename "$f"); phys="$d/$base"
  for root in "$FLEET_STATE/handoff-staging" "$(stub_dir)" "$HANDOFFS_DIR" "$HANDOFFS_SEARCH"; do
    [ -n "$root" ] && [ -d "$root" ] || continue
    r=$(cd "$root" 2>/dev/null && pwd -P) || continue
    roots="$roots $r"
    case "$phys" in "$r"/*) inside=1 ;; esac
  done
  if [ -z "$inside" ]; then
    printf 'is outside the handoff directories: %s (allowed:%s). Record a handoff with `stage`, or name its tree with `handoffs` in %s' \
      "$phys" "${roots:- none exist}" "$FLEET_CONFIG"
    return 0
  fi
  git -C "$d" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 1
  if [ -z "$(git -C "$d" log -1 --format=%H -- "$base" 2>/dev/null)" ]; then
    printf 'is in a git repository but not committed: %s' "$phys"; return 0
  fi
  if ! git -C "$d" diff --quiet HEAD -- "$base" 2>/dev/null; then
    printf 'has changed since its last commit: %s' "$phys"; return 0
  fi
  return 1
}

# launch_transcript_dir NAME -- where Claude Code files the transcripts of NAME's sessions:
# $FLEET_TRANSCRIPT_DIR/<the launch directory, every character but letters and digits made `-`>/.
# Printed whether or not it exists; fails only when the record declares no launch directory.
launch_transcript_dir() {
  local dir key
  dir=$(fleet-decl --canonical "$1" canonicalLaunchDir 2>/dev/null) || return 1
  key=$(printf '%s' "$FLEET_ROOT/$dir" | sed 's/[^A-Za-z0-9]/-/g')
  printf '%s/%s\n' "$FLEET_TRANSCRIPT_DIR" "$key"
}

# transcripts_under_launch_dir NAME -- the first transcript under NAME's launch directory that
# records NAME as its session name (as its LAST name: see transcript_last_name_is), or nothing. A named session writes an `agent-name` entry carrying
# its name. Only that one directory is read: the whole transcript tree is gigabytes, and a seat that
# ever launched through this tool also has a pointer, which `init` checks first.
transcripts_under_launch_dir() {
  local name=$1 d f
  d=$(launch_transcript_dir "$name") || return 0
  [ -d "$d" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    transcript_last_name_is "$f" "$name" && { printf '%s\n' "$f"; return 0; }
  done < <(grep -lF "\"agentName\":\"$name\"" "$d"/*.jsonl 2>/dev/null)
  return 0
}

# transcript_last_name_is FILE NAME -- succeed when the LAST `agentName` entry in FILE is NAME. A fork
# copies its source's history, the source's `agent-name` entries included, and then records its own
# new name; a file merely CONTAINING the seat's name can therefore be a fork renamed to something
# else, and would stand in for the seat's session. The last entry is the name the session ended under.
# The cheap `grep -lF` over the directory stays the prefilter; this reads only the files it hit.
transcript_last_name_is() {
  local last
  last=$(grep -o '"agentName":"[^"]*"' "$1" 2>/dev/null | tail -n1)
  [ "$last" = "\"agentName\":\"$2\"" ]
}

# transcript_last_epoch FILE -- the epoch of a transcript's LAST timestamped entry, or fail: when the
# session was last active. Read from the file's tail (the last 200 lines), line by line as
# transcript_start_epoch reads, so a truncated last line is skipped rather than ending the read.
transcript_last_epoch() {
  local last
  last=$(tail -n 200 "$1" 2>/dev/null | jq -R -r 'fromjson? | objects | select(.timestamp) | .timestamp' 2>/dev/null | tail -n1)
  [ -n "$last" ] || return 1
  iso_to_epoch "$last"
}

# last_session_from_transcripts NAME -- the seat's MOST RECENTLY ACTIVE session, from the transcripts
# under its launch directory that record NAME: print "<session id><TAB><start epoch><TAB><last epoch>"
# for the one whose last timestamped entry is latest, or fail when none is found. Ties go to the later
# start, then the later id, so the choice never rests on glob order.
#
# Why activity, not the start. A fork copies its source's history with the original timestamps, so
# the two share a first entry and a start cannot tell them apart; a session woken in place appends to
# a transcript that began before another session did. The session the park must describe is the one
# that worked last. Why the transcripts at all: `close_one` deletes a stopped session's listing row,
# and a session that stopped another way (idle-stopped, crashed, rebooted) leaves an older row behind,
# so the listing can name neither the last session nor any. A transcript whose dates cannot be read
# is skipped, and so is one whose LAST `agentName` entry is not NAME (a fork renamed away from the
# seat copies the seat's name and would otherwise stand in for it).
last_session_from_transcripts() {
  local name=$1 d f s l id best="" best_s=0 best_l=0 best_id=""
  d=$(launch_transcript_dir "$name") || return 1
  [ -d "$d" ] || return 1
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    transcript_last_name_is "$f" "$name" || continue
    s=$(transcript_start_epoch "$f") || continue
    l=$(transcript_last_epoch "$f") || l=$s
    id=$(basename "$f" .jsonl)
    if [ -z "$best" ] || [ "$l" -gt "$best_l" ] \
       || { [ "$l" -eq "$best_l" ] && { [ "$s" -gt "$best_s" ] || { [ "$s" -eq "$best_s" ] && [[ "$id" > "$best_id" ]]; }; }; }; then
      best=$f; best_s=$s; best_l=$l; best_id=$id
    fi
  done < <(grep -lF "\"agentName\":\"$name\"" "$d"/*.jsonl 2>/dev/null)
  [ -n "$best" ] || return 1
  printf '%s\t%s\t%s\n' "$best_id" "$best_s" "$best_l"
}

# write_first_launch_handoff NAME -- a dated handoff for a seat's FIRST launch, written where stubs
# go (so the handoff gate accepts its location), built from the record alone. It says outright that
# there is nothing to inherit, as a stub does, and adds what the record declares the seat to be.
write_first_launch_handoff() {
  local name=$1 dir file v
  dir=$(stub_dir)
  mkdir -p "$dir" || { printf 'cannot create %s\n' "$dir" >&2; return 1; }
  file="$dir/$(date +%Y-%m-%d-%H%M%S)-$name-first-launch.md"
  {
    printf '# Handoff -- %s, FIRST LAUNCH (%s)\n\n' "$name" "$(date '+%Y-%m-%d %H:%M %Z')"
    printf 'Generated by `fleet-canonicals init`. **This seat has never run: there is nothing to\n'
    printf 'inherit**, and no earlier session or handoff describes work it did.\n\n'
    printf '## What the fleet record declares\n\n'
    for v in canonicalIdentity canonicalLaunchDir canonicalLaunchModel; do
      printf -- '- %s: %s\n' "$v" "$(fleet-decl --canonical "$name" "$v" 2>/dev/null || printf 'not declared')"
    done
    printf -- '- canonicalMachines: %s\n\n' \
      "$(fleet-decl --canonical-list "$name" canonicalMachines 2>/dev/null | tr '\n' ' ' | sed 's/ $//')"
    printf '## What a successor should do\n\n'
    printf 'Read the project'"'"'s own context file and tracked state (its register, issues or board),\n'
    printf 'then pick up where the operator directs. Park with a real handoff before this session ends.\n'
  } > "$file" || { printf 'cannot write %s\n' "$file" >&2; return 1; }
  printf '%s\n' "$file"
}

# cmd_init [--up] [--dry-run] NAME -- make a never-launched seat launchable. `up` refuses a seat with
# no handoff, which is right for every seat that has run and wrong for one that never has: there is
# no park to point at. This writes the one handoff a first launch can honestly have, from the record,
# and refuses wherever the seat may have run before, since a generated handoff would then hide the
# real one.
cmd_init() {
  local name="" up=0 dry=0 chk crc proj mine ptr t file
  while [ $# -gt 0 ]; do
    case "$1" in
      --up) up=1; shift ;;
      --dry-run) dry=1; shift ;;
      -*) die "init: unknown option '$1' (usage: init [--up] [--dry-run] <name>)" ;;
      *) [ -z "$name" ] || die "init: one name at a time"; name=$1; shift ;;
    esac
  done
  [ -n "$name" ] || die "init: need a canonical name"
  expected_names | grep -qxF "$name" \
    || die "init: '$name' is not a canonical declared for this machine (known: $(expected_names | tr '\n' ' '))"
  # THE SEAT'S OWN DECLARATION, by `fleet-decl --check`'s findings on its project. Not the whole
  # record's: on a machine with many seats, an unrelated seat's gap would otherwise block every first
  # launch. An unreadable record (exit 2) refuses outright.
  proj=$(fleet-decl --values canonical 2>/dev/null | awk -F '\t' -v n="$name" '$2 == n { print $1; exit }')
  [ -n "$proj" ] || die "init: no project in the fleet record declares canonical '$name'"
  chk=$(fleet-decl --check 2>&1); crc=$?
  [ "$crc" -ne 2 ] || die "init: the fleet record is unreadable (fleet-decl --check exit 2)"
  mine=$(printf '%s\n' "$chk" | grep -F "] $proj: " || true)
  [ -z "$mine" ] || die "init: '$name' is not completely declared (fleet-decl --check, project $proj):
$mine"
  launch_desc "$name" >/dev/null || die "init: '$name' is not fully declared in the fleet record"
  ptr=$(pointer_path "$name")
  [ ! -e "$ptr" ] || die "init: '$name' already has a handoff pointer ($ptr), so it is not a first launch.
  Use: fleet-canonicals up $name   (or record its handoff with: fleet-canonicals handoff $name --set <path>)"
  t=$(transcripts_under_launch_dir "$name")
  [ -z "$t" ] || die "init: '$name' has a session transcript, so it has run before: $t
  Write or find its real handoff, then: fleet-canonicals handoff $name --set <path>"
  if [ "$dry" = 1 ]; then
    printf 'would init %-21s first-launch handoff in %s\n' "$name" "$(stub_dir)"
    [ "$up" = 0 ] || printf 'would start %-20s %s\n' "$name" "$(launch_desc "$name")"
    return 0
  fi
  file=$(write_first_launch_handoff "$name") || die "init: could not write the first-launch handoff"
  cmd_handoff "$name" --set "$file" >/dev/null || die "init: could not record the pointer to $file"
  printf 'init     %-23s %s\n' "$name" "$file"
  [ "$up" = 0 ] || UP_GATE_DONE=1 cmd_up "$name"
}

cmd_handoff() {
  local name="" set_to=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --set) set_to=${2:-}; [ -n "$set_to" ] || die "handoff --set needs a path"; shift 2 ;;
      -*)    die "handoff: unknown option $1" ;;
      *)     [ -z "$name" ] || die "handoff: unexpected argument $1"; name=$1; shift ;;
    esac
  done
  [ -n "$name" ] || die "handoff: need a canonical name"

  local ptr; ptr=$(pointer_path "$name")

  if [ -n "$set_to" ]; then
    # Refuse to record a pointer to something that is not there. A pointer written at park time
    # and never resolvable is the same silent-staleness failure in a new place.
    [ -e "$set_to" ] || die "handoff --set: no such file: $set_to"
    local abs; abs=$(cd "$(dirname "$set_to")" 2>/dev/null && printf '%s/%s' "$PWD" "$(basename "$set_to")") \
      || die "handoff --set: cannot resolve $set_to"
    mkdir -p "$FLEET_STATE" || die "handoff --set: cannot create $FLEET_STATE"
    # The set-at stamp is what the freshness gate compares against a session's startedAt. Written
    # as a #-comment because the pointer reader already strips those, so an older pointer without
    # one stays readable and a newer one gains the stamp without a format migration.
    { printf '%s\n' "$abs"; printf '# set-at %s\n' "$(date +%s)"; } > "$ptr" \
      || die "handoff --set: cannot write $ptr"
    printf '%s\n' "$abs"
    return 0
  fi

  [ -r "$ptr" ] || die "no handoff recorded for '$name' (expected $ptr).
  Record one with: fleet-canonicals handoff $name --set <path>"
  local target; target=$(read_pointer "$name")
  [ -n "$target" ] || die "handoff pointer for '$name' is empty: $ptr"
  [ -e "$target" ] || die "handoff for '$name' points at a missing file: $target
  (recorded in $ptr)"
  printf '%s\n' "$target"
}

# ---- placing staged handoffs --------------------------------------------------
#
# A canonical that cannot write the handoffs directory parks into the staging dir, and the hub --
# the session that can write it, named by the `hub` config key -- places the file later. Done by hand, placement was a COPY, and a copy is the wrong model: handoffs
# form a supersession chain (each names the one it replaces), so placing one moves a node in a linked
# list. Measured 2026-09-19: one hand placement repaired one backward hop and left two dangling, one
# of them on a canonical's live pointer target, and three of that canonical's six handoffs had never
# existed in the handoffs repository at all. So this verb:
#   - places only a declared canonical's dated handoff; anything else is a judgment call, reported;
#   - refuses a handoff whose predecessor resolves nowhere, since a copy that "succeeded" with a
#     dangling backward hop is the failure being prevented (--accept-broken-chain places it anyway,
#     still naming the gap, for a chain known to be broken in history);
#   - removes a staging copy only when it can no longer be needed (prune_staging, below): for some
#     handoffs the staging copy has been the only copy that ever existed;
#   - when place-commit is on, commits only the placed files, so unrelated work in the index does
#     not ride along; off, it copies and leaves committing to whoever owns that directory;
#   - repoints any canonical whose pointer names the staged copy, KEEPING the pointer's set-at. A
#     fresh stamp would date the pointer after the successor session started, and the freshness gate
#     would then accept it at the next refresh as if it described that session's work.

# Every declared canonical, not only this machine's: a handoff is recognized by whose it is, and a
# canonical that runs elsewhere still parks handoffs someone places here.
all_canonical_names() {
  if [ -n "${CANONICAL_ROSTER:-}" ] && [ -r "$CANONICAL_ROSTER" ]; then
    sed -e 's/#.*//' -e 's/[[:space:]]//g' "$CANONICAL_ROSTER" | grep -v '^$'
    return 0
  fi
  fleet-decl --canonicals
}

is_canonical_handoff() { # <basename> <newline-separated canonical names>
  local n
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    case "$1" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9]-"$n"-*.md) return 0 ;; esac
  done <<< "$2"
  return 1
}

# The handoffs a file says it supersedes: backticked *.md names on a "Supersedes" line in its header.
# That is the convention every park handoff follows; a handoff naming none starts its own chain.
predecessors() {
  head -n 15 "$1" 2>/dev/null | grep -i 'supersedes' | grep -oE '`[^`]+\.md`' | tr -d '`' | sed 's|.*/||' | sort -u
}

in_list() { grep -qxF -- "$1" <<< "$2"; }

cmd_place() {
  local dry=0 accept=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1 ;;
      --accept-broken-chain) accept=1 ;;
      *) die "place: unknown argument $1" ;;
    esac
    shift
  done

  local staging="$FLEET_STATE/handoff-staging" prog dest repo="" names commit
  [ -n "$HANDOFFS_DIR" ] || die "place: no handoffs directory is configured.
  Set \`handoffs = <dir>\` in $FLEET_CONFIG, or FLEET_HANDOFFS_DIR for one run."
  dest=$HANDOFFS_DIR
  prog=$HANDOFFS_SEARCH
  [ -d "$dest" ] || die "place: no handoffs directory at $dest"
  dest=$(cd "$dest" && pwd) || die "place: cannot resolve $dest"
  [ -d "$prog" ] || die "place: the handoffs-search tree $prog does not exist"
  case "$PLACE_COMMIT" in
    true|yes|on|1) commit=1 ;;
    false|no|off|0|'') commit=0 ;;
    *) die "place: place-commit must be true or false, not '$PLACE_COMMIT'" ;;
  esac
  # The repository is the one that holds the handoffs directory: a placed file can only be
  # committed where it lives, so there is nothing separate to configure.
  if [ "$commit" -eq 1 ]; then
    repo=$(git -C "$dest" rev-parse --show-toplevel 2>/dev/null) \
      || die "place: place-commit is on, but $dest is not inside a git repository"
  fi
  names=$(all_canonical_names) || die "place: the canonical names could not be read (fleet-decl exit $?)"
  [ -n "$names" ] || die "place: no canonical names declared -- cannot tell a handoff from a draft"

  local base cands="" judgment="" left=0
  while IFS= read -r base; do
    [ -n "$base" ] || continue
    if is_canonical_handoff "$base" "$names"; then cands="$cands$base"$'\n'; else judgment="$judgment$base"$'\n'; fi
  done < <(unplaced_handoffs)

  # A staged handoff edited after its placement is placed again, over the placed copy, only when
  # nothing written since in the repository would be lost: the placed copy is in the handoffs
  # directory, has no uncommitted change, and its latest commit is a placement. Otherwise it is
  # reported for the hub to merge by hand.
  local replacing="" placed subj destp
  if [ "$commit" -eq 1 ]; then
    while IFS=$'\t' read -r base placed; do
      [ -n "$base" ] || continue
      destp=$(cd "$(dirname "$placed")" 2>/dev/null && pwd)
      subj=$(git -C "$repo" log -1 --format='%h %s' -- "$placed" 2>/dev/null)
      if [ "$destp" != "$dest" ]; then
        printf 'NEEDS-JUDGMENT  %s  (edited in staging after placement, but placed outside %s: %s)\n' "$base" "$dest" "$placed"
        left=1
      elif ! git -C "$repo" diff --quiet HEAD -- "$placed" 2>/dev/null; then
        printf 'NEEDS-JUDGMENT  %s  (edited in staging after placement, and the placed copy has uncommitted changes)\n' "$base"
        left=1
      else
        case "${subj#* }" in
          "handoffs: place "*|"handoffs: re-place "*) replacing="$replacing$base"$'\n' ;;
          *) printf 'NEEDS-JUDGMENT  %s  (edited in staging after placement, and the placed copy was changed since, in %s; diff the two and merge by hand)\n' "$base" "$subj"
             left=1 ;;
        esac
      fi
    done < <(edited_after_placement "$names")
    cands="$cands$replacing"
  fi
  if [ -z "$cands" ] && [ -z "$judgment" ]; then
    [ "$left" -eq 1 ] || printf 'nothing to place: every staged handoff is already in %s\n' "$prog"
    prune_staging "$dry"
    return "$left"
  fi

  while IFS= read -r base; do
    [ -n "$base" ] || continue
    printf 'NEEDS-JUDGMENT  %s  (not a declared canonical'"'"'s dated handoff; place it by hand)\n' "$base"
    left=1
  done <<< "$judgment"

  # Resolve the chain to a fixpoint. A predecessor counts as resolved if it is anywhere in the
  # handoffs-search tree, or is being placed in this same run -- so removing one broken handoff can break a
  # successor that leaned on it, which is why this loops until nothing changes.
  local set="$cands" changed=1 p hit missing reported=""
  while [ "$changed" -eq 1 ]; do
    changed=0
    while IFS= read -r base; do
      [ -n "$base" ] || continue
      missing=""
      while IFS= read -r p; do
        [ -n "$p" ] || continue
        in_list "$p" "$set" && continue
        hit=$(find "$prog" -name "$p" -not -path '*/.git/*' -print -quit 2>/dev/null)
        [ -n "$hit" ] || missing="$missing $p"
      done < <(predecessors "$staging/$base")
      [ -n "$missing" ] || continue
      if ! in_list "$base" "$reported"; then
        printf 'BROKEN-CHAIN    %s  supersedes%s, which resolves nowhere in %s\n' "$base" "$missing" "$prog"
        reported="$reported$base"$'\n'
      fi
      if [ "$accept" -eq 0 ]; then
        set=$(grep -vxF -- "$base" <<< "$set")$'\n'
        left=1; changed=1
      fi
    done <<< "$set"
  done

  local placing; placing=$(grep -v '^$' <<< "$set")
  if [ -z "$placing" ]; then
    printf 'placed nothing\n'
    prune_staging "$dry"
    return "$left"
  fi

  local staging_abs ptr pname target stamp
  staging_abs=$(cd "$staging" && pwd -P)
  if [ "$dry" -eq 1 ]; then
    while IFS= read -r base; do
      if in_list "$base" "$replacing"; then printf 'would re-place  %s -> %s/  (edited in staging after placement)\n' "$base" "$dest"
      else printf 'would place     %s -> %s/\n' "$base" "$dest"; fi
    done <<< "$placing"
    prune_staging "$dry"
    return "$left"
  fi

  local paths=()
  while IFS= read -r base; do
    cp "$staging/$base" "$dest/$base" || die "place: could not copy $base into $dest"
    paths+=("$dest/$base")
    if in_list "$base" "$replacing"; then printf 're-placed       %s  (edited in staging after placement)\n' "$base"
    else printf 'placed          %s\n' "$base"; fi
  done <<< "$placing"
  # Never empty here (placing is non-empty), but bash 3.2 aborts on an empty "${arr[@]}" under set -u.
  [ "${#paths[@]}" -gt 0 ] || die "place: nothing was copied"
  if [ "$commit" -eq 1 ]; then
    git -C "$repo" add -- "${paths[@]}" || die "place: git add failed; the files are copied but not committed"
    # Paths on the commit line: only these files are committed, whatever else is in the index.
    local fresh again subject
    fresh=$(while IFS= read -r base; do in_list "$base" "$replacing" || printf '%s ' "$base"; done <<< "$placing")
    again=$(while IFS= read -r base; do in_list "$base" "$replacing" && printf '%s ' "$base"; done <<< "$placing")
    # Each subject starts "handoffs: place " or "handoffs: re-place ", which is how a later run
    # knows the placed copy's latest commit was a placement.
    if [ -n "$fresh" ] && [ -n "$again" ]; then subject="handoffs: place ${fresh% } and re-place ${again% } from staging"
    elif [ -n "$fresh" ]; then subject="handoffs: place ${fresh% } from staging"
    else subject="handoffs: re-place ${again% } from staging (edited after placement)"; fi
    git -C "$repo" commit -q -m "$subject" -- "${paths[@]}" \
      || die "place: commit failed; the files are copied and staged but NOT committed, and no pointer was moved"
    printf 'committed       %s in %s (not pushed)\n' "$(git -C "$repo" rev-parse --short HEAD)" "$repo"
  else
    printf 'not committed   place-commit is off; committing %s is up to whoever owns it\n' "$dest"
  fi

  for ptr in "$FLEET_STATE"/*.handoff; do
    [ -f "$ptr" ] || continue
    pname=$(basename "$ptr" .handoff)
    target=$(read_pointer "$pname") || continue
    base=$(basename "$target")
    in_list "$base" "$placing" || continue
    [ "$(cd "$(dirname "$target")" 2>/dev/null && pwd -P)" = "$staging_abs" ] || continue
    stamp=$(handoff_set_at "$pname") || stamp=""
    { printf '%s\n' "$dest/$base"; [ -n "$stamp" ] && printf '# set-at %s\n' "$stamp"; } > "$ptr" \
      || die "place: could not rewrite the pointer $ptr"
    printf 'repointed       %s -> %s (set-at kept)\n' "$pname" "$dest/$base"
  done
  prune_staging "$dry"
  return "$left"
}

# in_placed_history STAGED PLACED -- is STAGED's exact content in some commit of PLACED's file?
# Any commit, not only the latest: a placed handoff is often amended after placing (a PLACED
# note, an id corrected), and the staging copy then matches the commit that placed it. A file git
# does not track has no history, so it is never "in" one.
in_placed_history() {
  local dir blob
  dir=$(dirname "$2")
  blob=$(git -C "$dir" hash-object -- "$1" 2>/dev/null) || return 1
  git -C "$dir" log --no-abbrev --raw --format= -- "$(basename "$2")" 2>/dev/null \
    | awk -v b="$blob" '$4 == b { found = 1 } END { exit !found }'
}

# prune_staging DRY -- remove the staging copies nothing can need any more, and say what stays.
#
# The staging directory only grew: `place` copied out and left every copy, so 199 had accumulated
# by 2026-11-03, and the copies stopped meaning "waiting to be placed". A copy is removed only when
# BOTH hold:
#   - its exact content is in a commit of the same-named placed copy, so git holds it. Not "the
#     placed copy exists": 64 of those 199 differed from their placed copy, and one held content
#     no commit had ever recorded.
#   - no pointer names that handoff, by staging path or placed path. A session launched before
#     `place` was told to read the STAGING path and may read it again; once its canonical's pointer
#     names a newer handoff, that session has parked, and nothing will be launched onto this one.
# Everything else stays: unplaced drafts, the current handoffs, and copies whose content is in no
# commit, which are counted here and listed on a dry run, for the hub to judge.
prune_staging() {
  local dry=$1 staging="$FLEET_STATE/handoff-staging" f base placed ptr named="" kept=0 t
  [ -d "$staging" ] || return 0
  for ptr in "$FLEET_STATE"/*.handoff; do
    [ -f "$ptr" ] || continue
    t=$(read_pointer "$(basename "$ptr" .handoff)") && named="$named$(basename "$t")"$'\n'
  done
  for f in "$staging"/*.md; do
    [ -f "$f" ] || continue
    base=$(basename "$f")
    placed=$(find "$HANDOFFS_SEARCH" -name "$base" -not -path '*/.git/*' -print -quit 2>/dev/null)
    [ -n "$placed" ] || continue
    in_list "$base" "$named" && continue
    if ! in_placed_history "$f" "$placed"; then
      kept=$((kept + 1))
      [ "$dry" -eq 1 ] && printf 'kept            %s  (content in no commit of %s)\n' "$base" "$placed"
      continue
    fi
    if [ "$dry" -eq 1 ]; then
      printf 'would remove    %s  (committed in %s)\n' "$base" "$placed"
    elif rm -f -- "$f"; then
      printf 'removed         %s  (committed in %s)\n' "$base" "$placed"
    else
      printf 'note            could not remove %s\n' "$f" >&2
    fi
  done
  if [ "$kept" -gt 0 ] && [ "$dry" -eq 0 ]; then
    printf 'kept %d staging cop%s whose content is in no commit of the placed file (place --dry-run lists them)\n' \
      "$kept" "$([ "$kept" -eq 1 ] && echo y || echo ies)"
  fi
  return 0
}

# ---- staging a handoff -------------------------------------------------------
#
# The parking half of placement. A canonical supplies its handoff's content and its own name; the
# tool picks the file name and location and records the pointer, so no parking session ever decides
# WHERE a handoff lives. That decision used to be each canonical's judgment, made at the end of a
# sitting, and it went wrong in both directions: one canonical wrote its handoffs into its own repo
# for three successions, and 17 staged files sat unplaced for three weeks.
#
# It also checks the chain at the source: the new handoff must name, on a Supersedes line, the file
# the canonical's pointer names now -- the handoff its session started from. A handoff that does not
# is refused before it exists, which is cheaper than `place` refusing it later.
cmd_stage() {
  local kind=park name="" src=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --kind) kind=${2:-}; [ -n "$kind" ] || die "stage: --kind needs a value"; shift 2 ;;
      -*)     die "stage: unknown option $1" ;;
      *)      if [ -z "$name" ]; then name=$1; elif [ -z "$src" ]; then src=$1; else die "stage: unexpected argument $1"; fi; shift ;;
    esac
  done
  [ -n "$name" ] && [ -n "$src" ] || die "stage: usage: fleet-canonicals stage <canonical> <content-file> [--kind park|checkpoint]"
  case "$kind" in park|checkpoint) ;; *) die "stage: --kind must be park or checkpoint, not $kind" ;; esac
  local names; names=$(all_canonical_names) || die "stage: the canonical names could not be read"
  in_list "$name" "$names" || die "stage: $name is not a declared canonical"
  [ -f "$src" ] || die "stage: no such file: $src"

  local prev; prev=$(read_pointer "$name") || prev=""
  if [ -n "$prev" ]; then
    in_list "$(basename "$prev")" "$(predecessors "$src")" || die "stage: $src does not supersede $name's current handoff.
  Add this line near the top of it:  Supersedes \`$(basename "$prev")\`."
  fi

  # THE HANDOFFS REPOSITORY'S GATES, RUN NOW. `place` commits there, and its commit hooks refuse
  # what they refuse; met at `place`, a refusal lands on the hub, holds every handoff staged with
  # it, and moves no pointer, so the backlog grows with nothing said (33 handoffs over nine days
  # before anyone looked). Run here, the refusal reaches the session that wrote the draft, while
  # the draft is still its own to fix. A configured check that cannot run refuses too: a gate that
  # silently does not run reads exactly like a clean draft.
  if [ -n "$STAGE_CHECK" ]; then
    [ -f "$STAGE_CHECK" ] && [ -x "$STAGE_CHECK" ] \
      || die "stage: the configured stage-check is not an executable file: $STAGE_CHECK
  Nothing was staged. Fix stage-check in $FLEET_CONFIG (or FLEET_STAGE_CHECK) and stage again."
    local check_out check_rc=0
    check_out=$("$STAGE_CHECK" "$src" 2>&1 </dev/null) || check_rc=$?
    if [ "$check_rc" -ne 0 ]; then
      printf '%s\n' "$check_out" >&2
      die "stage: the handoffs repository's check refused $src (exit $check_rc from $STAGE_CHECK).
  Nothing was staged and no pointer moved. Fix the draft as reported above and stage again."
    fi
  fi

  local staging="$FLEET_STATE/handoff-staging" stamp dest
  mkdir -p "$staging" || die "stage: cannot create $staging"
  stamp=${FLEET_STAGE_STAMP:-$(date +%Y-%m-%d-%H%M)}
  dest="$staging/$stamp-$name-$kind.md"
  [ -e "$dest" ] && die "stage: $dest already exists; refusing to overwrite a staged handoff"
  cp "$src" "$dest" || die "stage: could not write $dest"
  cmd_handoff "$name" --set "$dest" >/dev/null
  printf 'staged          %s\npointer         %s -> it\nplace it with   fleet-canonicals place%s\n' \
    "$dest" "$name" "${FLEET_HUB:+ (run by $FLEET_HUB)}"
}

# ---- handoff freshness gate --------------------------------------------------
#
# WHY A GATE AT ALL. The pointer mechanism guarantees a canonical resolves SOME handoff, and fails
# loudly when it resolves none. What it cannot notice is the case that actually happens: a pointer
# that resolves perfectly, to a handoff describing a DIFFERENT sitting. The successor then starts
# confident and oriented to work that is a day old, and nothing in the launch path looks wrong --
# the same silent-staleness failure the pointer was built to kill, moved one level up.
#
# THE TEST IS A COMPARISON, NOT AN AGE. "Is the handoff recent enough?" has no correct threshold and
# would need tuning forever. "Was this handoff recorded AFTER the session it is meant to describe
# started?" has exactly one answer per case, needs no tuning, and is precisely the property wanted:
# a pointer older than the session it replaces cannot possibly describe that session's work.
#
# WHERE set-at COMES FROM. `handoff --set` records it as a comment line in the pointer file. The
# pointer reader already strips #-comments, so this is backward compatible by construction rather
# than by care. For a pointer written before this existed, fall back to the file's mtime -- correct
# for every pointer this fleet currently holds, none of which has been copied or restored.

handoff_set_at() {
  local ptr stamp
  ptr=$(pointer_path "$1")
  [ -r "$ptr" ] || return 1
  stamp=$(sed -n 's/^#[[:space:]]*set-at[[:space:]]\{1,\}\([0-9]\{1,\}\).*/\1/p' "$ptr" | head -n1)
  if [ -n "$stamp" ]; then printf '%s\n' "$stamp"; return 0; fi
  file_mtime "$ptr" || return 1
}

# The session that HOLDS a name is the newest one carrying it -- names resolve newest-wins, so that
# is the one an address actually reaches, and the only one whose orientation matters. An older row
# with the same name was already superseded; demanding a handoff from it would be ceremony.
holder_field() {
  printf '%s' "$1" | jq -r --arg n "$2" --arg f "$3" \
    '[.[]|select(.name==$n)]|sort_by(.startedAt)|reverse|.[0][$f] // empty'
}

# startedAt is epoch MILLISECONDS (see fmt_started); set-at is epoch SECONDS. Comparing the two
# unconverted makes every handoff look ~1000x older than its session, so the gate would refuse
# everything -- and a guard that refuses unconditionally is as useless as one that never fires,
# while being far more annoying to work around.
to_secs() {
  local v="${1:-}"
  case "$v" in ''|*[!0-9]*) return 1 ;; esac
  if [ "$v" -gt 100000000000 ]; then printf '%s\n' "$(( v / 1000 ))"; else printf '%s\n' "$v"; fi
}

# ISO-8601 (as written into a transcript: 2026-09-06T23:05:42.123Z) -> epoch seconds. Both
# spellings, for the same reason file_mtime carries both: `date -d` is a hard ERROR on darwin and
# `date -j` is a hard error on GNU, so a one-spelling helper does not degrade, it returns nothing
# and its caller silently loses the value. Fractional seconds are stripped first -- BSD date will
# not parse them and GNU does not need them.
iso_to_epoch() {
  local iso="${1:-}" trimmed
  [ -n "$iso" ] || return 1
  trimmed=${iso%%.*}; trimmed=${trimmed%Z}
  date -u -d "$iso" +%s 2>/dev/null && return 0
  date -j -u -f '%Y-%m-%dT%H:%M:%S' "$trimmed" +%s 2>/dev/null && return 0
  return 1
}

# session_transcript_file SESSION_ID -- print the path of the session's main transcript
# (<FLEET_TRANSCRIPT_DIR>/<project-key>/<sessionId>.jsonl) and return 0; return 1 when none can be
# found or read. maxdepth 2 keeps the search out of <sessionId>/subagents/, whose transcripts are
# another thread's work and must never stand in for the session's own.
session_transcript_file() {
  local sid="${1:-}" f
  [ -n "$sid" ] || return 1
  [ -d "$FLEET_TRANSCRIPT_DIR" ] || return 1
  f=$(find "$FLEET_TRANSCRIPT_DIR" -maxdepth 2 -type f -name "$sid.jsonl" 2>/dev/null | head -n1)
  [ -n "$f" ] && [ -r "$f" ] || return 1
  printf '%s\n' "$f"
}

# The session's TRUE start, read from its transcript rather than from the agents listing.
#
# WHY NOT startedAt. A RESUMED session keeps its id, its transcript and its whole prior context,
# but its `startedAt` is rewritten to the resume time. This tool already documents that as measured
# (see the self-refresh block: 09:52 before, 12:17 after, one row). The freshness gate compares the
# handoff against startedAt, so a resume makes a PERFECTLY GOOD handoff look like it predates the
# session -- and the gate refuses a park that was done correctly. Measured 2026-09-07: the operator
# clicked into a parked canonical from the agents view, which resumed it, and `refresh`
# then refused a handoff recorded the previous evening at 19:05.
#
# The transcript does not move. Resuming APPENDS to the same <sessionId>.jsonl, so its first
# timestamped entry is the moment the session really began, whatever the listing now says.
# Verified on the same incident: the resumed session's transcript gained no entry at all from the
# click, while its startedAt moved by ~11 hours.
#
# Fails quietly (returns 1) rather than dying: an unreadable transcript must fall back to startedAt,
# never break the gate. A gate that cannot run is worse than one calibrated slightly wrong.
session_true_start() {
  local f
  f=$(session_transcript_file "${1:-}") || return 1
  transcript_start_epoch "$f"
}

# transcript_start_epoch FILE -- the epoch of a transcript's first timestamped entry, or fail.
# Read line by line (-R, fromjson?): a line that does not parse is skipped, never the end of the read,
# so a bad first line cannot make a session's start unreadable and hide it from
# last_session_from_transcripts.
transcript_start_epoch() {
  local first
  first=$(jq -R -r 'fromjson? | objects | select(.timestamp) | .timestamp' "$1" 2>/dev/null | head -n1)
  [ -n "$first" ] || return 1
  iso_to_epoch "$first"
}

stub_dir() { printf '%s/stub-handoffs\n' "$FLEET_STATE"; }

# A stub is a REAL handoff, not a bypass. The escape hatch still produces a dated file the successor
# reads, so there is never a canonical whose pointer predates its own sitting: the hole the gate
# exists to close stays closed even when there is genuinely nothing to say. It also states outright
# that there is no orientation to inherit, which is the thing a successor most needs to be told and
# is exactly what a stale handoff fails to say.
write_stub_handoff() {
  local name="$1" reason="$2" dir file
  dir=$(stub_dir)
  mkdir -p "$dir" || { printf 'cannot create %s\n' "$dir" >&2; return 1; }
  file="$dir/$(date +%Y-%m-%d-%H%M%S)-$name-stub.md"
  {
    printf '# Handoff -- %s, STUB (%s)\n\n' "$name" "$(date '+%Y-%m-%d %H:%M %Z')"
    printf 'Generated by `fleet-canonicals --stub`. **No substantive handoff was written for the\n'
    printf 'sitting that ended here**, deliberately: the operator chose a stub rather than leave the\n'
    printf 'previous handoff to be re-read as though it described this sitting.\n\n'
    printf '**Reason given:** %s\n\n' "${reason:-none given}"
    printf '## What a successor should do\n\n'
    printf 'There is no orientation to inherit from the previous session. Do not go looking for one,\n'
    printf 'and do not treat an older handoff elsewhere as describing recent work -- it does not.\n'
    printf 'Read the project'"'"'s tracked state (its register, issues or board) for where things\n'
    printf 'stand, then pick up where the operator directs.\n'
  } > "$file" || { printf 'cannot write %s\n' "$file" >&2; return 1; }
  printf '%s\n' "$file"
}

# std_handoff_epoch FILE NAME -- when FILE's basename is exactly the standard staged-handoff name
# for seat NAME (YYYY-MM-DD-HHMM-NAME-park.md or -checkpoint.md), print its stamp as epoch seconds
# (local time, minute precision) and return 0; return 1 for any other name. NAME is compared as a
# literal string, never as a pattern, so `x-life-canonical` does not match `life-canonical`.
std_handoff_epoch() {
  local base rest stamp
  base=${1##*/}
  case "$base" in
    *-park.md)       rest=${base%-park.md} ;;
    *-checkpoint.md) rest=${base%-checkpoint.md} ;;
    *) return 1 ;;
  esac
  stamp=${rest:0:15}
  [ "${rest:15}" = "-$2" ] || return 1
  [[ "$stamp" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}$ ]] || return 1
  parse_time "${stamp:0:10} ${stamp:11:2}:${stamp:13:2}"
}

# added_epoch FILE -- the commit time (epoch seconds) of the commit that ADDED FILE in its git
# repository; return 1 when it cannot be read that way (not in a repository, not committed, git
# fails). The date of a document whose name carries none: never the pointer's own time. --follow, so
# a document moved with `git mv` is dated by the commit that first added it, not by the move.
added_epoch() {
  local d base ct
  d=$(cd "$(dirname "$1")" 2>/dev/null && pwd -P) || return 1
  base=$(basename "$1")
  ct=$(git -C "$d" log --follow --diff-filter=A --format=%ct -1 -- "$base" 2>/dev/null) || return 1
  case "$ct" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$ct"
}

# newest_standard_handoff NAME -- "<epoch> <path>" of the newest standard-named handoff for NAME in
# the staging and handoffs directories (top level only); return 1 when there is none.
newest_standard_handoff() {
  local n=$1 d f e best="" best_e=0
  for d in "$FLEET_STATE/handoff-staging" "$HANDOFFS_DIR"; do
    [ -n "$d" ] && [ -d "$d" ] || continue
    for f in "$d"/*.md; do
      [ -f "$f" ] || continue
      e=$(std_handoff_epoch "$f" "$n") || continue
      if [ -z "$best" ] || [ "$e" -gt "$best_e" ]; then best=$f; best_e=$e; fi
    done
  done
  [ -n "$best" ] || return 1
  printf '%s %s\n' "$best_e" "$best"
}

# WORK_SINCE_PARK_MAX -- the most main-thread tool calls a session may have made after its handoff
# document's date before the gate refuses: a seat that kept working after its park owes a new one.
# 40 is twice the largest tail measured after a real park (19 calls, the closing steps of a park
# itself: placing the file, recording the pointer, a last commit).
WORK_SINCE_PARK_MAX=40

# tool_calls_after FILE EPOCH -- print the number of DISTINCT main-thread tool calls in transcript
# FILE whose entry is timestamped after EPOCH; return 1 when it cannot be counted. One jq pass.
# Distinct tool_use ids, not lines: one assistant message can be split across several lines, each
# repeating the message's content blocks. Sidechain entries (isSidechain true) are another thread's
# work. Timestamps are UTC ISO 8601 with fractional seconds, stripped for fromdateiso8601; an entry
# whose timestamp cannot be parsed counts as epoch 0, so it is never counted as after. Read line by
# line (-R, fromjson?), as the queue's tool_calls_after reads: a line that does not parse (a session
# cut off mid-write leaves a truncated last line) is skipped and the rest are counted. Parsed whole,
# one such line failed the count, refusing a countable session or, with no listing row, passing one.
tool_calls_after() {
  local n
  n=$(jq -R -n --argjson e "$2" '
    [ inputs | fromjson?
      | select(type == "object" and .type == "assistant" and .isSidechain != true)
      | (try (.timestamp | sub("\\.[0-9]+"; "") | fromdateiso8601) catch 0) as $t
      | select($t > $e)
      | .message.content? | arrays | .[] | select(type == "object" and .type == "tool_use") | .id ]
    | unique | length' "$1" 2>/dev/null) || return 1
  case "$n" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$n"
}

# handoff_gate NAME JSON STUB_SET STUB_TEXT VERB FORCE_SET FORCE_TEXT DRY
#   -- returns 0 to proceed, dies when it refuses.
#
# DRY is 0 or 1, passed explicitly by every caller (never read from the caller's `dry` by dynamic
# scope). Under DRY=1 the gate still judges and refuses exactly as it would, but `--stub` writes no
# file and records no pointer: it prints what it would do. A rehearsal must change nothing.
#
# Scope is deliberate and narrow (the operator's call, 2026-08-28): it fires when ending a session
# that HOLDS its canonical name, and not for `dedupe`, not for `down --all`, and not for a
# superseded row. Those three are takeover and ramp-down paths where the replacement already exists
# or no successor is coming, so a refusal there would wedge the very procedures the gate serves.
handoff_gate() {
  local name="$1" json="$2" stub_set="$3" stub_text="$4" verb="$5"
  local force_set="${6:-0}" force_text="${7:-}" dry="${8:-0}"
  local started started_s set_at set_at_s ptr_target stub_file now sid true_s
  local started_min tgt_e tgt_label floor_e newest newest_e newest_p std_stamp

  started=$(holder_field "$json" "$name" startedAt)
  started_s=$(to_secs "$started") || started_s=""

  # PREFER THE TRANSCRIPT'S START over the listing's. They agree for every session that has not
  # been resumed; when they disagree the listing is the one that moved, and using it makes the gate
  # refuse a correctly-parked canonical. Say so when it happens rather than silently substituting:
  # "you resumed this session" is the single most useful thing to tell an operator here, and a
  # substitution nobody sees is how a gate quietly stops measuring what its comment claims.
  sid=$(holder_field "$json" "$name" sessionId)
  if true_s=$(session_true_start "$sid"); then
    if [ -n "$started_s" ] && [ "$true_s" -lt "$started_s" ]; then
      printf 'note     %-24s resumed: listing says %s, transcript says %s -- using the transcript\n' \
        "$name" "$(fmt_epoch "$started_s" '%Y-%m-%d %H:%M')" "$(fmt_epoch "$true_s" '%Y-%m-%d %H:%M')"
    fi
    started_s=$true_s
  fi

  # A RECORDED POINTER WHOSE FILE IS GONE IS NO HANDOFF, under either hatch but --stub (which writes
  # a new one). Checked before --force, because --force vouches for the comparison, not for the
  # file's existence; and here, before refresh's stop half, so the refusal leaves the session
  # running. `up` makes the same check for itself.
  if [ "$stub_set" != "1" ] && read_pointer "$name" >/dev/null; then
    ptr_target=$(resolve_handoff "$name" 2>&1 >/dev/null) \
      || die "$verb: the $ptr_target
  Record the handoff that exists, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>"
  fi

  # NO RECORDED HANDOFF IS REFUSED BEFORE --force IS CONSIDERED. --force vouches for the comparison,
  # and with no pointer there is nothing to compare, so it cannot be the hatch here: it would launch
  # the successor blind. --stub is the hatch (it writes the handoff), so it is exempt.
  set_at=$(handoff_set_at "$name") || set_at=""
  set_at_s=$(to_secs "${set_at:-}") || set_at_s=""

  if [ "$stub_set" != "1" ] && [ -z "$set_at_s" ]; then
    die "$verb: no handoff is recorded for '$name', so its successor would start with no orientation.
  Park properly, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or state outright that there is nothing to hand over:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'
  --force is NOT the hatch for this one. It keeps the recorded handoff and skips the freshness
  comparison -- but there is no recorded handoff here, so it would launch the successor blind.
  --force is for when a GOOD handoff exists and only the comparison is wrong."
  fi

  # --force is the OPERATOR'S JUDGMENT, and it is deliberately not the same escape hatch as
  # --stub. --stub REPLACES the recorded handoff with a generated one that says there is nothing to
  # inherit; that is right when no handoff was written, and destructive when a good one exists,
  # because the successor then reads "no orientation to inherit" instead of the real park document.
  # --force leaves the pointer exactly as it is and says out loud what it skipped. Use it when the
  # gate is wrong about the session, not when the handoff is wrong about the work.
  if [ "$force_set" = "1" ]; then
    set_at=$(handoff_set_at "$name") || set_at=""
    set_at_s=$(to_secs "${set_at:-}") || set_at_s=""
    printf 'FORCED   %-24s freshness gate skipped by the operator\n' "$name"
    if [ -n "$set_at_s" ]; then
      printf '         handoff recorded   %s\n' "$(fmt_epoch "$set_at_s" '%Y-%m-%d %H:%M')"
    else
      printf '         handoff recorded   NONE -- the successor will start with no orientation\n'
    fi
    [ -n "$started_s" ] && printf '         session started    %s\n' "$(fmt_epoch "$started_s" '%Y-%m-%d %H:%M')"
    printf '         reason given       %s\n' "${force_text:-none given}"
    ptr_target=$(cmd_handoff "$name" 2>/dev/null) \
      && [ -n "$ptr_target" ] && printf '         pointer LEFT AS-IS %s\n' "$ptr_target"
    return 0
  fi

  if [ "$stub_set" = "1" ] && [ "$dry" = "1" ]; then
    printf 'handoff  %-24s would write a stub handoff in %s and record it (dry run)\n' "$name" "$(stub_dir)"
    return 0
  fi
  if [ "$stub_set" = "1" ]; then
    stub_file=$(write_stub_handoff "$name" "$stub_text") \
      || die "$verb: could not write the stub handoff"
    cmd_handoff "$name" --set "$stub_file" >/dev/null \
      || die "$verb: wrote the stub handoff but could not record the pointer to it"
    printf 'handoff  %-24s stub written and recorded\n' "$name"
    printf '         %s\n' "$stub_file"
    return 0
  fi


  # NO LISTING ROW IS NOT "NO SESSION". `close_one` deletes the row of a session it stops, so after
  # `down`, `down --all` or `refresh` the next `up` finds none, though a session ran and parked. The
  # seat's last session is then recovered from its transcripts (last_session_from_transcripts) and
  # every check below runs against it. Only a seat shown never to have run passes without one: no
  # transcript names it AND the recorded pointer is the first-launch handoff `init` wrote
  # (<stub dir>/<date>-<name>-first-launch.md, write_first_launch_handoff). Anything else is refused,
  # because "no row and no transcript" is also what a seat whose transcripts were moved looks like.
  #
  # A ROW IS NOT "THE LAST SESSION" EITHER. The newest row for the name is the newest session the
  # listing still holds, and a session that stopped without close_one leaves an older row behind
  # while a later session's row is gone. So with a row, the transcripts are read too, and a session
  # active after the row's session (or, when the row's transcript cannot be found, after the row's
  # start) is the one compared against.
  local last tdir t_sid t_start t_last row_last tfile
  if [ -n "$(holder_field "$json" "$name" name)" ]; then
    if last=$(last_session_from_transcripts "$name"); then
      IFS=$'\t' read -r t_sid t_start t_last <<<"$last"
      if [ "$t_sid" != "$sid" ]; then
        row_last=""
        tfile=$(session_transcript_file "$sid") && row_last=$(transcript_last_epoch "$tfile")
        [ -n "$row_last" ] || row_last=${started_s:-0}
        if [ "$t_last" -gt "$row_last" ]; then
          printf 'note     %-24s the listing'"'"'s newest row is session %s, but session %s was active later (last entry %s); using it\n' \
            "$name" "${sid:-(none)}" "$t_sid" "$(fmt_epoch "$t_last" '%Y-%m-%d %H:%M')"
          sid=$t_sid; started_s=$t_start
        fi
      fi
    fi
  else
    if last=$(last_session_from_transcripts "$name"); then
      IFS=$'\t' read -r sid started_s t_last <<<"$last"
      printf 'note     %-24s the listing has no row for this name; session start taken from the transcript of session %s (%s)\n' \
        "$name" "$sid" "$(fmt_epoch "$started_s" '%Y-%m-%d %H:%M')"
    else
      ptr_target=$(read_pointer "$name") || ptr_target=""
      case "$ptr_target" in
        "$(stub_dir)"/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]-"$name"-first-launch.md) ;;
        *) tdir=$(launch_transcript_dir "$name") || tdir="(no launch directory is declared for it)"
           die "$verb: the listing has no row for '$name', and no transcript naming it was found, so its last session
  cannot be found and the handoff recorded for it cannot be compared against that session.
      looked for         a transcript recording \"agentName\":\"$name\" in $tdir
      recorded handoff   ${ptr_target:-none}
  A seat that never ran passes only on the first-launch handoff 'fleet-canonicals init' writes, and
  the recorded one is not that. If the seat HAS run, its transcripts are missing or elsewhere.
  Park properly, then retry once the session can be found:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and the comparison cannot be made, keep the pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'" ;;
      esac
    fi
  fi

  # A row exists but gave no start, and no transcript was found either.
  if [ -z "$started_s" ] && [ -n "$(holder_field "$json" "$name" name)" ]; then
    die "$verb: the start of '$name''s session is not known (the listing has no startedAt and no
  transcript was found), so the handoff recorded for it cannot be compared against the session.
  Park properly, then retry once the session's start can be read:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and only the comparison cannot be made,
  keep the pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
  fi

  if [ -n "$started_s" ] && [ "$set_at_s" -le "$started_s" ]; then
    die "$verb: the handoff recorded for '$name' PREDATES the session it would replace.
      handoff recorded   $(fmt_epoch "$set_at_s" '%Y-%m-%d %H:%M')
      session started    $(fmt_epoch "$started_s" '%Y-%m-%d %H:%M')
  So it describes an earlier sitting, and the successor would read it as current -- confidently
  oriented to work that is not this session's.
  Park properly, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and it is this comparison that is wrong -- the usual cause is
  a session that was resumed after it was parked, which rewrites its start time -- keep the pointer
  and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
  fi

  ptr_target=$(read_pointer "$name") || ptr_target=""
  started_min=$(( ${started_s:-0} - ${started_s:-0} % 60 ))
  tgt_e=""; tgt_label='document stamped   '; std_stamp=0
  if tgt_e=$(std_handoff_epoch "$ptr_target" "$name"); then
    floor_e=$tgt_e; std_stamp=1
  else
    # A name with no standard stamp is dated by the commit that added the file. The pointer's own
    # time is NOT a date for the document: a pointer recorded after the start can name an old file.
    # When the comparison cannot be made (no known start) nothing is dated, as before.
    floor_e=$(( set_at_s - set_at_s % 60 ))
    tgt_label='document committed '
    if [ -n "$started_s" ] && ! tgt_e=$(added_epoch "$ptr_target"); then
      die "$verb: the handoff recorded for '$name' names a document whose date cannot be read.
      document           $ptr_target
  Its name carries no standard stamp (YYYY-MM-DD-HHMM-$name-park.md), and no commit that added it
  could be found (not in a git repository, not committed, or git failed), so it cannot be dated
  against the session's start. The pointer's own time is not used instead: it says when the pointer
  was recorded, not when the document was written.
  Park properly, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD, keep the pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
    fi
  fi
  # A STAMP LATER THAN THE POINTER IS REFUSED. `stage` records the pointer right after it stamps, so a
  # genuine park's stamp minute is never after the pointer's set-at. A later stamp (FLEET_STAGE_STAMP
  # set wrong, a hand-named file) puts the document's date past the session's work, and then both the
  # newer-handoff check and the work-since-park count see nothing. Standard names only: a plain name
  # is dated by its commit, and its floor is deliberately the pointer's own minute.
  if [ "$std_stamp" = 1 ] && [ "$tgt_e" -gt "$set_at_s" ]; then
    die "$verb: the handoff recorded for '$name' is STAMPED AFTER the pointer was recorded.
      document           $ptr_target
      document stamped   $(fmt_epoch "$tgt_e" '%Y-%m-%d %H:%M')
      handoff recorded   $(fmt_epoch "$set_at_s" '%Y-%m-%d %H:%M')
  \`stage\` records the pointer right after it stamps, so a genuine park is never stamped later than
  its pointer. A later stamp dates the document past the session's work, which would switch off the
  checks for a newer handoff and for work since the park.
  Park properly (stage a fresh one), then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and the stamp is what is wrong, keep the pointer
  and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
  fi
  if [ -n "$started_s" ] && [ -n "$tgt_e" ] && [ "$tgt_e" -lt "$started_min" ]; then
    die "$verb: the handoff recorded for '$name' names a document written BEFORE the session started.
      document           $ptr_target
      $tgt_label$(fmt_epoch "$tgt_e" '%Y-%m-%d %H:%M')
      session started    $(fmt_epoch "$started_min" '%Y-%m-%d %H:%M')
  The pointer was recorded after the start, but it names a superseded document, so the successor
  would read an earlier sitting's park as current.
  Park properly, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD (a resumed session rewrites its start
  time), keep the pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
  fi
  if newest=$(newest_standard_handoff "$name"); then
    newest_e=${newest%% *}; newest_p=${newest#* }
    if [ "${newest_p##*/}" != "${ptr_target##*/}" ] && [ "$newest_e" -gt "$floor_e" ]; then
      die "$verb: a NEWER handoff exists for '$name' than the one recorded.
      recorded           $ptr_target
      newer              $newest_p  (stamped $(fmt_epoch "$newest_e" '%Y-%m-%d %H:%M'))
  The recorded pointer would hand the successor an older document than the newest one written.
  If the newer one is the park for this sitting, record it, then retry:
      fleet-canonicals handoff $name --set $newest_p
  Or, if the RECORDED HANDOFF IS GOOD and the newer file is not for this
  sitting, keep the pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
    fi
  fi


  # WORK SINCE THE PARK. A seat can park, then keep working for hours in the same session; its
  # pointer still names that park, every comparison above passes, and the successor reads a stale
  # park as current. Needs a document date and the transcript (the listing has no tool calls); a
  # session whose transcript cannot be read is REFUSED (a count that cannot be made is not a pass).
  # A name with no listing row has its last session recovered from its transcripts above; one with
  # none (a seat shown to have never run) has nothing to count.
  if [ -n "$tgt_e" ]; then
    local tfile calls
    if tfile=$(session_transcript_file "$sid") && calls=$(tool_calls_after "$tfile" "$tgt_e"); then
      if [ "$calls" -gt "$WORK_SINCE_PARK_MAX" ]; then
        die "$verb: '$name' kept working after the handoff it recorded.
      document           $ptr_target
      $tgt_label$(fmt_epoch "$tgt_e" '%Y-%m-%d %H:%M')
      tool calls since   $calls  (the limit is $WORK_SINCE_PARK_MAX)
  The pointer names a park or checkpoint the session has worked well past, so the successor would
  read an old orientation as current. A seat that kept working after a park or checkpoint owes a
  new park.
  Park properly, then retry:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and the work since is not worth a new park, keep the
  pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
      fi
    elif [ -n "$sid" ] || [ -n "$(holder_field "$json" "$name" name)" ]; then
      # FAILS CLOSED. A session that was identified, by its listing row or from its transcripts when
      # the row is gone, and whose transcript cannot be counted, cannot be shown not to have worked
      # past its park; "skipped" read as a pass, and the successor then inherits an orientation nobody
      # measured. Keyed on the session found, not on the row: with no row the session came from its
      # transcripts above, and a count that then fails is the same unknown. Only a seat shown never to
      # have run (no row, no transcript) has no session to count, and falls to the note.
      die "$verb: the work '$name' did after its recorded handoff cannot be counted: no readable transcript for session ${sid:-(none)}.
      document           $ptr_target
      $tgt_label$(fmt_epoch "$tgt_e" '%Y-%m-%d %H:%M')
  Without the transcript the check that the session did not keep working past this park cannot be made.
  Park properly, then retry once the transcript can be read:
      fleet-canonicals handoff $name --set <path-to-handoff>
  Or, if the RECORDED HANDOFF IS GOOD and the transcript is the thing that is missing, keep the
  pointer and say so:
      fleet-canonicals $verb $name --force 'why the recorded handoff still describes this sitting'
  Only if there is genuinely nothing to hand over, REPLACING the recorded handoff with a stub:
      fleet-canonicals $verb $name --stub 'why there is nothing to hand over'"
    else
      printf 'note     %-24s work-since-park check skipped: no session for this name to count\n' "$name"
    fi
  fi

  now=$(date +%s)
  printf 'handoff  %-24s recorded %s (%dm ago)\n' \
    "$name" "$(fmt_epoch "$set_at_s" '%Y-%m-%d %H:%M')" "$(( (now - set_at_s) / 60 ))"
  ptr_target=$(cmd_handoff "$name" 2>/dev/null) \
    && [ -n "$ptr_target" ] && printf '         %s\n' "$ptr_target"
  return 0
}

# A session sitting in a LINKED WORKTREE cannot always be stopped, and the failure is silent until
# it is not. MEASURED on one canonical 2026-09-07: the session had entered a worktree and never
# left it, `refresh` started a successor but the stop half did not take, and closing the old row
# from the agent view then failed outright -- the exit path tries to remove the worktree the
# session occupies, that worktree is locked while a session holds it, and the removal it cannot do
# is treated as a failure of the whole stop. The fleet was left with two live rows under one name.
#
# This warns rather than refuses, deliberately. Being in a worktree is legitimate; being in one AT
# PARK TIME is the mistake, and by the time this runs the park has already happened. A refusal here
# would block the operator from clearing exactly the state they are trying to clear. Skill
# `parking-and-handoff` carries the rule that prevents it (leave the worktree in park step 1).
warn_if_worktree() {
  local name="$1" json="$2" cwd gd cd_common
  cwd=$(holder_field "$json" "$name" cwd)
  [ -n "$cwd" ] && [ -d "$cwd" ] || return 0
  gd=$(git -C "$cwd" rev-parse --absolute-git-dir 2>/dev/null) || return 0
  cd_common=$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 0
  [ "$gd" = "$cd_common" ] && return 0
  printf 'WARNING  %-24s is sitting in a linked worktree, not its primary checkout\n' "$name"
  printf '         %s\n' "$cwd"
  printf '         Stopping it may FAIL on worktree removal and leave the row live (measured\n'
  printf '         2026-09-07). If it does: resolve the worktree first -- commit or merge what is\n'
  printf '         in it and ExitWorktree from that session -- then stop the row. Never force-remove\n'
  printf '         the worktree to make the stop succeed.\n'
}

# ---- refresh -----------------------------------------------------------------
# stop + up as ONE verb, because the hand-run pair has a silent failure the combined form can rule
# out: `up` launches only a name with zero live rows, so when the stop half does not take, `up`
# declines and the pair reports "0 target(s)" then "started 0" -- exit 0, nothing done, and
# indistinguishable from success unless both bodies are read. That is the reported-status trap in
# a status that belongs to the wrong command, reachable here by composition rather than by piping.
#
# THREE THINGS IT DOES THAT THE PAIR CANNOT:
#   1. Pre-flights the declared launch BEFORE stopping anything -- never stop what cannot be started.
#   2. Waits for the row to actually disappear between the halves, rather than assuming it did.
#   3. Refuses when the target is the session it runs inside, instead of silently skipping it.
#
# NO SELF-REFRESH. This refusal was originally reasoned rather than measured; it has since been
# MEASURED, and the reasoning turned out to be right for a milder reason than the real one.
#
# THE EXPERIMENT (2026-08-29). A temporary `--force-self` flag was added, used once from inside the
# hub canonical, and removed again. The log ends mid-verb:
#
#     stopping <hub>-canonical          pid 1147222 (id e7c0548f)
#     <nothing further>
#
# TERM reached the session, the session is an ANCESTOR of this command, and the command died with
# it -- before `claude rm`, before the wait loop, before the relaunch. So the successor never ran,
# exactly as predicted.
#
# WHAT WAS NOT PREDICTED, and is the actual reason this stays refused: the harness treats the
# killed worker as a CRASH and respawns it with `--resume`. The fleet is therefore never left
# empty -- it is left with something worse. The SAME session comes back, same id, full prior
# context, having never run its kickoff script and never read its handoff, and its `startedAt` is
# rewritten to the respawn time. Measured: 09:52 before, 12:17 after, one row, `status` reporting
# OK throughout.
#
# So the honest failure description is not "a fleet with no canonical and no visible error". It is
# "a canonical that LOOKS freshly refreshed, reports OK, and is the unrefreshed session it was
# before". That is the same false-healthy state a resumed session produces, and it is harder to
# notice than an empty fleet, because nothing is missing.
#
# Consequence for anyone tempted to build the self case: a detached supervisor (setsid, outside the
# dying process group) is necessary but NOT sufficient -- it also has to prevent the harness's own
# crash-respawn from racing the intended relaunch. Until that is designed, this stays refused, and
# `--force-self` is deliberately gone rather than left as an escape hatch.
cmd_refresh() {
  local dry=0 stub_set=0 stub_text="" name="" json script self_pid rows pid id waited live holder
  local force_set=0 force_text="" gate_json
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      --stub)    stub_set=1
                 case "${2:-}" in ''|-*) stub_text="" ;; *) stub_text=$2; shift ;; esac
                 shift ;;
      --force)   force_set=1
                 case "${2:-}" in ''|-*) force_text="" ;; *) force_text=$2; shift ;; esac
                 shift ;;
      -*)        die "refresh: unknown option '$1' (usage: refresh [--dry-run] [--stub [reason] | --force [reason]] <name>)" ;;
      *)         [ -z "$name" ] || die "refresh: one name at a time (got '$name' and '$1')"
                 name=$1; shift ;;
    esac
  done
  [ -n "$name" ] \
    || die "refresh: need a canonical name (usage: refresh [--dry-run] [--stub [reason] | --force [reason]] <name>)"
  [ "$stub_set" = "1" ] && [ "$force_set" = "1" ] \
    && die "refresh: --stub and --force are opposites, not a pair.
  --stub REPLACES the recorded handoff with a generated 'nothing to inherit' note.
  --force KEEPS the recorded handoff and skips the freshness comparison.
  Pick the one that matches which of the two is actually wrong."

  # (1) Pre-flight, and it is what makes the verb safe to reach for: if the name cannot be
  # launched, nothing is stopped and the fleet is exactly as it was.
  script=$(launch_desc "$name") \
    || die "refresh: '$name' is not a canonical declared for this machine (known: $(expected_names | tr '\n' ' '))
  Refusing to stop a session this machine has no way to start again."
  # A seat record that cannot be read would refuse the relaunch after the stop; refuse before it.
  if ! why=$(prepare_context "$name" 2>&1); then
    die "refresh: $why
  Refusing to stop a session whose successor cannot be launched."
  fi
  if ! why=$(compose_settings "$name" /unused 2>&1 >/dev/null); then
    die "refresh: $why
  Refusing to stop a session whose successor cannot be launched."
  fi
  if ! why=$(launch_preflight); then
    die "refresh: $why
  Refusing to stop a session whose successor cannot be launched."
  fi
  # The relaunch (`up`) refuses a missing, unreadable or stale snapshot; refuse on one here,
  # before the stop, rather than stop the seat and then refuse to start it again.
  snapshot_gate refresh

  json=$(agents_json)
  rows=$(printf '%s' "$json" | jq -r --arg n "$name" '[.[]|select(.name==$n)]|.[]|"\(.pid) \(.id)"')
  gate_json=$json

  # A seat whose job reads `done` or `failed` is left out of the live listing while its process still runs
  # (measured: an idle session resumed after the supervisor's idle stop). With no live row, `up`
  # would refuse because that process holds the name, and nothing else could stop it, so the
  # process is the session here: the guards below and close_one apply to its pid and job id. The
  # gate and the worktree check read the full listing, which still has the job's row.
  if [ -z "$rows" ]; then
    rows=$(live_holder_ids "$name")
    if [ -n "$rows" ]; then
      printf 'note     %-24s not in the sessions list (its job reads done or failed); its live process (pid %s) is the session\n' \
        "$name" "${rows%% *}"
      gate_json=$(agents_json_all)
      json=$(printf '[{"pid":%s}]' "${rows%% *}")
    fi
  fi

  # (2) NOT RUNNING IS NOT AN ERROR. It is the ordinary state of a canonical the morning after it
  # parked, and the old refusal ("use `up` instead") made the operator retype the whole command to
  # reach a launch this verb was already going to perform two steps later. Fall through to it.
  #
  # WHAT MUST NOT FALL THROUGH WITH IT IS THE GATE, and that is the whole reason this branch is
  # written out rather than delegating to `up`. `refresh`'s contract is that the successor reads a
  # handoff; that is exactly as binding when the predecessor already exited as when this verb stops
  # it -- arguably more, because nobody watched it go. `up` had NO gate at all until it gained its
  # own (it now runs the gate for each seat it launches), so the path an operator actually took when
  # bounced ran WEAKER than this one. The old refusal did not protect the gate; it routed around it.
  # Since `up` gates too, this branch runs the gate itself (it holds the --stub/--force the operator
  # gave) and calls `up` with UP_GATE_DONE set, so the gate runs once and a --force is not undone.
  #
  # The gate is fed `agents_json_all` here, NOT `json`. The full listing still shows a session that
  # stopped on its own, and `holder_field` takes the most recent by startedAt, so the freshness
  # COMPARISON runs against the session that actually parked. A row `close_one` deleted (`claude rm`)
  # is not in it; the gate then recovers that session from the seat's transcripts (see handoff_gate). A canonical that died unparked, leaving a handoff older than its last session, is
  # still refused here exactly as it would be if it were running.
  if [ -z "$rows" ]; then
    # "Not in the sessions list here" is not "not running": a sandbox hides other sessions from the
    # list and their processes from live_holder_ids. The snapshot sees from outside it, so read it
    # BEFORE the note and the gate. Without this a dry run printed "not running ... would start" for
    # a live seat while the real run's `up` refused it: the rehearsal must refuse
    # what the real run would. A seat the snapshot lists in any state but dead is one only a refresh
    # outside the sandbox can stop or close, which is what the request queue's runner is.
    refuse_unlisted_by_snapshot refresh "$name"
    printf 'note     %-24s not running -- nothing to stop; launching it as declared\n' "$name"
    handoff_gate "$name" "$(agents_json_all)" "$stub_set" "$stub_text" refresh "$force_set" "$force_text" "$dry"
    if [ "$dry" = "1" ]; then
      printf 'would start %-20s %s\n' "$name" "$script"
      printf 'refresh: dry run -- nothing to stop, nothing started\n'
      return 0
    fi
    UP_GATE_DONE=1 cmd_up "$name"
    return
  fi

  # (3) Self-refusal runs BEFORE the gate: no point demanding a handoff for an operation that is
  # about to be refused anyway.
  self_pid=$(self_pid_from_json "$json")
  if [ -n "$self_pid" ]; then
    while IFS=' ' read -r pid id; do
      [ "$pid" = "$self_pid" ] || continue
      die "refresh: '$name' is the session this is running inside (pid $self_pid).
  Refusing: stopping it would kill the process that has to launch its successor -- MEASURED
  2026-08-29: the verb dies at the stop, the relaunch never runs, and the harness respawns the
  killed worker with --resume, so the SAME session returns with its startedAt rewritten and
  reports OK. Nothing looks wrong, and nothing was refreshed.
  Run it from another session, from the agents view, or from a plain terminal."
    done <<< "$rows"
  fi

  handoff_gate "$name" "$gate_json" "$stub_set" "$stub_text" refresh "$force_set" "$force_text" "$dry"
  warn_if_worktree "$name" "$gate_json"

  while IFS=' ' read -r pid id; do
    [ -n "$pid" ] || continue
    close_one "$name" "$pid" "$id" "$dry" refresh stopping
  done <<< "$rows"

  if [ "$dry" = "1" ]; then
    printf 'would start %-20s %s\n' "$name" "$script"
    printf 'refresh: dry run -- nothing stopped, nothing started\n'
    return 0
  fi

  # (2) Do not assume the stop took. `claude rm` can lag the process exit, and `up` treats ANY live
  # row as "already running" and declines -- which is exactly how the hand-run pair fails silently.
  # Wait for the row to go, and refuse loudly rather than launching a duplicate if it does not.
  # The same for the process itself: the launch below refuses a name a live process still holds
  # (live_holder), and a stopped session can outlive its row by a moment while it exits.
  waited=0
  live=1
  holder=""
  while [ "$waited" -lt 15 ]; do
    json=$(agents_json)
    live=$(printf '%s' "$json" | jq --arg n "$name" '[.[]|select(.name==$n)]|length')
    holder=""
    [ "$live" = "0" ] && holder=$(live_holder "$name")
    [ "$live" = "0" ] && [ -z "$holder" ] && break
    sleep 1
    waited=$((waited + 1))
  done
  [ "$live" = "0" ] \
    || die "refresh: '$name' still has a live row after ${waited}s; NOT launching a second one.
  Check 'fleet-canonicals status' and clear it before retrying."
  [ -z "$holder" ] \
    || die "refresh: '$name' was stopped but a live process still holds the name after ${waited}s
  ($holder); NOT launching a second one. Check 'fleet-canonicals status' before retrying."

  # WAIT FOR A SESSION SNAPSHOT TAKEN AFTER THE STOP. The snapshot current at this moment was taken
  # up to one timer interval ago, while the old session was still running, so it lists the process
  # just stopped and `up` refuses on it ("the session snapshot shows it running"). Measured
  # 2026-11-10 06:49: refresh stopped pid 11281, `up` refused on a snapshot up to 15 s old, and the
  # seat was left down until someone ran `up` by hand. This waits for the snapshot to be RETAKEN
  # rather than treating the stopped pid as dead: the stop was confirmed from where refresh runs,
  # and inside a sandbox that view cannot see other sessions' processes, which is the reason the
  # snapshot exists. A snapshot taken after the stop that still shows the seat running is a real
  # refusal, and `up` makes it. Skipped when the snapshot already shows the seat dead or absent (a
  # missing snapshot was refused before the stop).
  local stopped_at snap_state snap_wait taken
  stopped_at=$(date +%s)
  snap_wait=${FLEET_REFRESH_SNAPSHOT_WAIT:-30}
  if [ -e "$SNAPSHOT_FILE" ]; then
    snap_state=$(jq -r --arg n "$name" '.seats[$n].state // "absent"' "$SNAPSHOT_FILE" 2>/dev/null)
    if [ "$snap_state" != dead ] && [ "$snap_state" != absent ]; then
      waited=0
      while :; do
        taken=$(jq -r '.takenAt // empty' "$SNAPSHOT_FILE" 2>/dev/null)
        case "$taken" in ''|*[!0-9]*) taken=0 ;; esac
        [ "$taken" -gt "$stopped_at" ] && break
        [ "$waited" -ge "$snap_wait" ] && die "refresh: '$name' is stopped, but the session snapshot was not retaken within ${snap_wait}s of the stop,
  and the one there predates the stop, so it still lists the stopped session; NOT launching on it.
  Is the snapshot timer running? systemctl --user status fleet-canonicals-snapshot.timer
  (macOS: launchctl print gui/\$(id -u)/local.dotfiles.fleet-canonicals-snapshot)
  Once it has run: fleet-canonicals up $name"
        sleep 1
        waited=$((waited + 1))
      done
      printf 'note     %-24s waited %ss for a session snapshot taken after the stop\n' "$name" "$waited"
    fi
  fi

  # The OLD session's root, and ONLY the old one: this runs after the wait loop above has already
  # confirmed zero live rows for $name, and strictly BEFORE cmd_up below writes a fresh record for
  # the session it is about to start. Calling rm_tmproot directly here (rather than going through
  # cleanup_tmproot_if_gone) reuses that already-confirmed zero-rows result instead of re-querying.
  rm_tmproot "$name"

  UP_GATE_DONE=1 cmd_up "$name"
}

# ---- down --------------------------------------------------------------------
# Names are REQUIRED. There is deliberately no bare `down` that closes everything: `up` with no
# arguments is safe because the worst case is a session too many, while `down` with no arguments
# would end every canonical on the machine, and that asymmetry should show up in the interface
# rather than in a warning nobody reads. `--all` says it out loud when it is genuinely wanted.
cmd_down() {
  local dry=0 all=0 wanted="" json self_pid targets=0 rows name pid id
  local stub_set=0 stub_text="" holder_pid gate_json unl
  local force_set=0 force_text=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      --all)     all=1; shift ;;
      --stub)    stub_set=1
                 case "${2:-}" in ''|-*) stub_text="" ;; *) stub_text=$2; shift ;; esac
                 shift ;;
      --force)   force_set=1
                 case "${2:-}" in ''|-*) force_text="" ;; *) force_text=$2; shift ;; esac
                 shift ;;
      -*)        die "down: unknown option '$1' (usage: down [--dry-run] [--stub [reason] | --force [reason]] <name>... | down [--dry-run] --all)" ;;
      *)         wanted="$wanted $1"; shift ;;
    esac
  done
  [ -n "$wanted" ] || [ "$all" = "1" ] \
    || die "down: need a canonical name, or --all to stop every one (usage: down [--dry-run] <name>... | down [--dry-run] --all)"
  [ -z "$wanted" ] || [ "$all" = "0" ] \
    || die "down: give names or --all, not both"

  json=$(agents_json)
  self_pid=$(self_pid_from_json "$json")

  # Resolve against LIVE sessions rather than the expected roster: a name may be running without a
  # declaration (a renamed session), and stopping it is still legitimate. The cost is that a typo
  # cannot be distinguished from an already-stopped canonical, so BOTH are reported rather than
  # passing silently -- a stop that says nothing is indistinguishable from one that did nothing.
  if [ "$all" = "1" ]; then
    wanted=$(expected_names | tr '\n' ' ')
  fi

  # A seat this session's list omits is not necessarily stopped: a sandbox hides other sessions from
  # the list and their processes from live_holder_ids, and the snapshot sees from outside. Read it
  # for every such seat BEFORE anything is closed, so a refusal leaves the fleet as it was, and a
  # dry run refuses what the real run would. A seat the snapshot reads dead is simply not running.
  # The request runner works outside every sandbox, so its list is complete and the refusal's premise
  # does not hold: it sets FLEET_VERB_FROM_RUNNER, and a down it serves for a seat the list omits
  # proceeds as before (the runner is where a stop of an UNKNOWN seat is meant to happen).
  local snap_checked=0
  for name in $wanted; do
    [ -z "${FLEET_VERB_FROM_RUNNER:-}" ] || break
    printf '%s' "$json" | jq -e --arg n "$name" 'any(.[]; .name==$n)' >/dev/null && continue
    [ -z "$(live_holder_ids "$name")" ] || continue
    [ "$snap_checked" = 1 ] || { snapshot_gate down; snap_checked=1; }
    refuse_unlisted_by_snapshot down "$name"
  done

  # Handoff gate, as a PRE-PASS over every named target before anything is closed. Gating inside
  # the close loop would let the first name be stopped and a later one refused, leaving the fleet
  # half-changed by a command that reported failure -- the worst of both outcomes.
  #
  # THREE EXEMPTIONS, each deliberate. `--all` is the ramp-down path: no successor is coming, so
  # there is nothing to hand over to. A row that is not its name's HOLDER is a superseded duplicate
  # that was already replaced. And this session's own row is skipped below regardless, so gating it
  # would only produce a refusal for an operation that never happens.
  if [ "$all" = "0" ]; then
    for name in $wanted; do
      holder_pid=$(holder_field "$json" "$name" pid)
      gate_json=$json
      if [ -z "$holder_pid" ]; then
        # No live row: a process whose job went `done` is the session (see cmd_refresh).
        holder_pid=$(live_holder_ids "$name"); holder_pid=${holder_pid%% *}
        [ -n "$holder_pid" ] || continue
        is_self_pid "$holder_pid" && continue
        gate_json=$(agents_json_all)
      fi
      if [ -n "$self_pid" ] && [ "$holder_pid" = "$self_pid" ]; then continue; fi
      handoff_gate "$name" "$gate_json" "$stub_set" "$stub_text" down "$force_set" "$force_text" "$dry"
      warn_if_worktree "$name" "$gate_json"
    done
  fi

  for name in $wanted; do
    rows=$(printf '%s' "$json" | jq -r --arg n "$name" '[.[]|select(.name==$n)]|.[]|"\(.pid) \(.id)"')
    # Report rather than pass silently. With --all a not-running canonical is unremarkable, but a
    # NAMED one that is not running is either a typo or a wrong assumption, and a stop that prints
    # nothing is indistinguishable from one that did nothing.
    unl=0
    if [ -z "$rows" ]; then
      rows=$(live_holder_ids "$name")
      if [ -n "$rows" ]; then
        unl=1
        printf 'note     %-24s not in the sessions list (its job reads done or failed); its live process (pid %s) is the session\n' \
          "$name" "${rows%% *}"
      else
        [ "$all" = "1" ] || printf 'not running %-20s nothing to stop\n' "$name"
        continue
      fi
    fi
    while IFS=' ' read -r pid id; do
      [ -n "$pid" ] || continue
      if { [ -n "$self_pid" ] && [ "$pid" = "$self_pid" ]; } || { [ "$unl" = "1" ] && is_self_pid "$pid"; }; then
        printf 'skip     %-24s pid %s is this session\n' "$name" "$pid"
        continue
      fi
      targets=$((targets + 1))
      close_one "$name" "$pid" "$id" "$dry" stop stopping
    done <<< "$rows"
    # `down` is the verb that can legitimately empty a name entirely, so this is where
    # cleanup_tmproot_if_gone's zero-rows check actually fires in the ordinary case. Self-skipped
    # rows are covered by the same check: if this session skipped its own row, that row is still
    # live and the guard correctly leaves the record alone.
    [ "$dry" = "1" ] || cleanup_tmproot_if_gone "$name"
  done
  printf '%s target(s)\n' "$targets"
}

# transcript_uuid_for PREFIX -- expand a listed 8-char session id into the full UUID `--resume` needs.
#
# `claude agents --json` reports `.id` as an 8-char PREFIX, while `--resume` requires the whole UUID.
# Passing the prefix does not error usefully: it starts a session that takes the name and then dies
# without writing a transcript, which looks like a launch that worked until you go looking for it.
# The full UUID is the transcript filename, so resolve it from disk rather than from the listing.
transcript_uuid_for() {
  local prefix=$1 f
  [ -n "$prefix" ] || return 1
  f=$(find "$FLEET_TRANSCRIPT_DIR" -maxdepth 2 -name "${prefix}*.jsonl" 2>/dev/null | head -n1)
  [ -n "$f" ] || return 1
  basename "$f" .jsonl
}

# cmd_resume NAME [--dry-run] [--prompt TEXT] -- bring a canonical back FROM ITS OWN TRANSCRIPT,
# then close the row it forked from.
#
# WHY THIS EXISTS ALONGSIDE `refresh`, because the two are not interchangeable:
#   refresh  relaunches as declared, so the successor reads the HANDOFF. Correct when
#            the outgoing session PARKED -- the handoff is then current and is the orientation.
#   resume   forks from the transcript, so the successor carries the session's ACTUAL context.
#            Correct when the session was never parked and its handoff predates the work, where
#            relaunching would orient the successor to a stale file and silently discard the day.
#
# The header of this script says there is deliberately no resume verb, on the measurement that
# resuming after an idle gap rebuilds the prompt cache at 2x input price. That reasoning stands and
# is why this is not the default -- but it assumed the alternative was equivalent. For an UNPARKED
# session it is not: relaunching loses context that no handoff contains, which costs more than the
# cache does.
#
# RESUME FORKS; IT DOES NOT RESTART. Measured 2026-08-29: resuming produced a new session id and a
# new transcript beside the old one, and the original row stayed listed. So every resume leaves a
# duplicate unless something closes it -- which is why closing is part of this verb rather than a
# separate step someone remembers. Order matters and is the opposite of `refresh`: launch and VERIFY
# first, close second, because the old transcript is this verb's input.
# WAKING BEATS FORKING, and that is the whole point of this command's shape.
#
# `claude attach <id>` resumes a background session IN PLACE -- same session id, same transcript,
# appended to. It works on a STOPPED session too: it prints "Waking session <id>..." and the
# session comes back with a new pid and its history intact. Measured 2026-08-30.
#
# `claude --bg -n <name> --resume <uuid>` always FORKS -- new session id, history copied into a
# new transcript, and the old row left behind. Measured the same day, for a source session both
# running and stopped; `--bg` is what causes it, not `--resume`. Plain `-p --resume` on a stopped
# session appends in place. The fleet's transcript store carries 4 fork groups and ~1.9 MB of
# duplicated history from this.
#
# Worth knowing because the CLI is asymmetric here: `-p --resume` against a RUNNING session
# refuses, and names `claude attach` as the fix. Under `--bg` the identical precondition silently
# forks instead. One path explains, the other quietly branches.
#
# So: wake first, fork only when there is nothing to wake, and never fork silently.
cmd_resume() {
  local name="" dry=0 prompt="" json old_id old_pid uuid new_id waited
  local force_fork=0 all_json row_id row_pid row_state
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) dry=1; shift ;;
      --fork)    force_fork=1; shift ;;
      --prompt)  prompt=${2:-}; shift 2 ;;
      -*) die "resume: unknown option '$1' (usage: resume <name> [--dry-run] [--fork] [--prompt TEXT])" ;;
      *)  [ -z "$name" ] || die "resume: one name at a time (got '$name' and '$1')"
          name=$1; shift ;;
    esac
  done
  [ -n "$name" ] || die "resume: a canonical name is required (usage: resume <name> [--dry-run])"

  # A sandboxed session's `kill -0` cannot see another session's process, so the snapshot (taken
  # outside every sandbox) is the second liveness signal: either one saying live refuses, before
  # anything is woken or forked, and --dry-run included.
  snapshot_gate resume
  local rst="" rwhy="" rnewer="" rnrc
  IFS=$'\t' read -r rst rwhy <<<"$(snapshot_seat "$name")"
  case "$rst" in
    live)    printf 'REFUSED %-24s the session snapshot shows it running: %s; nothing to resume (attach to it instead; if it stopped since the snapshot was taken, retry after the next one)\n' "$name" "$rwhy" >&2
             return 1 ;;
    unknown) printf 'REFUSED %-24s UNKNOWN in the session snapshot (%s); not waking or forking a seat whose state cannot be read\n' "$name" "$rwhy" >&2
             return 1 ;;
    dead)    rnewer=$(snapshot_newer_record "$name"); rnrc=$?
             if [ "$rnrc" != 1 ]; then
               printf 'REFUSED %-24s reads dead in the session snapshot, but %s (%s); it may be running, and waking or forking it would start a second session. Retry after the next snapshot, or ask the runner: fleet-canonicals request resume %s --reason '"'"'<why>'"'"'\n' "$name" "$(newer_clause "$rnrc")" "$rnewer" "$name" >&2
               return 1
             fi ;;
    '')      # Absent from a fresh snapshot: out of a sandbox the direct reads below are trusted; from
             # inside one they cannot see another session's process, so waking or forking on them could
             # start a second session beside a running one. A record that cannot be parsed, modified
             # since the snapshot, may be this seat caught mid-write.
             rnewer=$(snapshot_newer_record "$name"); rnrc=$?
             if [ "$rnrc" = 2 ]; then
               printf 'REFUSED %-24s not in the session snapshot, and %s (%s); not waking or forking a seat whose state cannot be read. Retry after the next snapshot, or ask the runner: fleet-canonicals request resume %s --reason '"'"'<why>'"'"'\n' "$name" "$(newer_clause 2)" "$rnewer" "$name" >&2
               return 1
             fi
             if in_sandbox; then
               printf 'REFUSED %-24s the session snapshot lacks this seat, and this session is sandboxed, so a direct read cannot see its process; not waking or forking a seat whose state cannot be read. Ask the runner, which works outside every sandbox: fleet-canonicals request resume %s --reason '"'"'<why>'"'"'\n' "$name" "$name" >&2
               return 1
             fi ;;
  esac

  # --- Prefer waking the existing session over forking a copy of it. ------------------------
  # `--all` so a STOPPED session is visible: those are exactly the ones worth waking, and the
  # default listing drops them (pid null, absent entirely from the live view).
  {
    all_json=$(agents_json_all)
    row_id=$(printf '%s' "$all_json" | jq -r --arg n "$name" \
              '[.[]|select(.name==$n)] | sort_by(.startedAt) | reverse | .[0].id // empty')
    if [ -n "$row_id" ]; then
      row_pid=$(printf '%s' "$all_json" | jq -r --arg i "$row_id" '.[]|select(.id==$i)|.pid // empty' | head -n1)
      if [ -n "$row_pid" ] && kill -0 "$row_pid" 2>/dev/null; then
        # REFUSED UNCONDITIONALLY, including under --fork. A fork of a LIVE session is seeded from
        # a transcript that is still being written, so the copy is of an arbitrary mid-write moment
        # and the two diverge from a point neither of them records. The original code already
        # refused this for the session it was running INSIDE, for exactly that reason; the reason
        # does not depend on which live session it is.
        #
        # Made a refusal outright on 2026-08-30, at the operator's request: there is no scenario
        # that wants a current session branched. There is a real escape hatch below -- stop it
        # first, then fork -- so nothing is actually prevented, only made deliberate.
        local self_now; self_now=$(self_pid_from_json "$all_json")
        if [ -n "$self_now" ] && [ "$row_pid" = "$self_now" ]; then
          printf 'refuse   %-24s that is THIS session (pid %s)\n' "$name" "$row_pid"
        else
          printf 'live     %-24s id %s is already running (pid %s)\n' "$name" "$row_id" "$row_pid"
        fi
        printf '  Nothing to resume. Attach instead -- in place, no copy, nothing lost:\n'
        printf '    claude attach %s\n' "$row_id"
        if [ "$force_fork" = "1" ]; then
          printf '  --fork is REFUSED on a live session: the copy would be seeded from a transcript\n'
          printf '  still being written. To branch deliberately: `fleet-canonicals down %s` first,\n' "$name"
          printf '  then `resume %s --fork`.\n' "$name"
          return 1
        fi
        return 0
      fi
      # Waking and forking both start a session, so both pass the launch environment's checks;
      # the live branch above starts nothing and is left alone. Every path past this point that
      # starts a session goes through here: with no row, the fork path below refuses.
      why=$(launch_preflight) || die "resume: $why"
      read_launch_env 2>/dev/null
      # Present but stopped: wake it in place. No new session id, no duplicated transcript.
      if [ "$force_fork" = "1" ]; then
        : # stopped + --fork: a deliberate branch from a settled transcript. Fall through.
      else
      if [ "$dry" = "1" ]; then
        printf 'would wake %-22s id %s in place (no fork, no row to close)\n' "$name" "$row_id"
        return 0
      fi
      printf 'waking   %-24s id %s (in place -- same session, same transcript)\n' "$name" "$row_id"
      # attach opens a TUI. Detaching from it leaves the session running -- that is documented and
      # measured. A bounded run is enough to trigger the wake; the terminal side is discarded.
      # In a subshell with the launch fragment exported: a wake can start the daemon too.
      ( apply_launch_env; run_bounded 20 "$(claude_bin)" attach "$row_id" ) </dev/null >/dev/null 2>&1 || true
      waited=0
      while [ "$waited" -lt 30 ]; do
        sleep 2; waited=$((waited + 2))
        row_pid=$(agents_json | jq -r --arg i "$row_id" '.[]|select(.id==$i)|.pid // empty' | head -n1)
        [ -n "$row_pid" ] && break
      done
      if [ -n "$row_pid" ]; then
        printf 'up       %-24s id %s pid %s (woken, NOT forked)\n' "$name" "$row_id" "$row_pid"
        return 0
      fi
      printf 'note     %-24s wake did not bring it back within %ss -- falling back to a fork\n' "$name" "$waited"
      fi
    fi
  }
  # --- Fall through: fork. Announced, never silent. -----------------------------------------

  # `--all`, not the live listing. A STOPPED session is exactly what someone reaches for `--fork`
  # to branch from, and the live view drops those entirely -- the same blind spot `dedupe` had,
  # where the command could not see the rows it existed to act on. `--all` is a superset, so the
  # self-pid check below is unaffected.
  json=$(agents_json_all)
  # Newest row for this name is what we fork from; older ones are what we close afterwards.
  old_id=$(printf '%s' "$json" | jq -r --arg n "$name" \
            '[.[]|select(.name==$n)] | sort_by(.startedAt) | reverse | .[0].id // empty')
  [ -n "$old_id" ] || die "resume: no session listed for '$name' -- nothing to resume. Use \`up\` to launch it as the fleet record declares it."

  old_pid=$(printf '%s' "$json" | jq -r --arg i "$old_id" '.[]|select(.id==$i)|.pid // empty' | head -n1)
  # Never resume the session this is running inside: the fork would be seeded from a transcript that
  # is still being written, and closing the original would kill the caller mid-run.
  local self_pid; self_pid=$(self_pid_from_json "$json")
  if [ -n "$self_pid" ] && [ "$old_pid" = "$self_pid" ]; then
    die "resume: refusing to resume the session this is running inside. Run it from another session or a plain terminal."
  fi

  uuid=$(transcript_uuid_for "$old_id") \
    || die "resume: no transcript found for '$name' (id $old_id) -- cannot resume without one."

  # If a handoff is NEWER than the transcript, the session parked and `refresh` is the right verb.
  # Advisory, not a block: the caller may know the handoff is stale anyway.
  # read_pointer, never the raw file: a pointer recorded by `handoff --set` carries a second
  # `# set-at N` line, and the whole file read as a path names no file, so this note never fired.
  local target t_m h_m
  if target=$(read_pointer "$name"); then
    t_m=$(file_mtime "$(find "$FLEET_TRANSCRIPT_DIR" -maxdepth 2 -name "${uuid}.jsonl" 2>/dev/null | head -n1)")
    [ -n "$target" ] && [ -f "$target" ] && h_m=$(file_mtime "$target")
    if [ -n "${h_m:-}" ] && [ -n "${t_m:-}" ] && [ "$h_m" -gt "$t_m" ] 2>/dev/null; then
      printf 'note     %-24s handoff is NEWER than the transcript -- this session looks parked; `refresh` reads the handoff, `resume` ignores it\n' "$name"
    fi
  fi

  prepare_context "$name" 2>/dev/null || { why=$(prepare_context "$name" 2>&1); die "resume: $why"; }
  why=$(compose_settings "$name" /unused 2>&1 >/dev/null) || die "resume: $why"
  [ -n "$prompt" ] || prompt="Resumed by fleet-canonicals. Your handoff may be stale -- rely on your own context. Confirm in one line what you were working on before this resume."
  [ -z "$CTX_NOTE" ] || prompt="$prompt $CTX_NOTE"

  if [ "$dry" = "1" ]; then
    printf 'would resume %-20s from %s\n' "$name" "$uuid"
    # Enumerate EVERY row that would be closed, not just the one being forked from. A canonical that
    # has already been resumed by hand carries more than one stale row, and a dry run that names one
    # of them understates what the real run does -- which is the one thing a dry run must not do.
    agents_json_all | jq -r --arg n "$name" \
      '[.[]|select(.name==$n)] | sort_by(.startedAt) | reverse | .[] | "  would close id \(.id) pid \(.pid // "none")"'
    printf '  (the resumed session becomes newest; every row above is then closed)\n'
    return 0
  fi

  printf 'forking  %-24s from %s -- this creates a NEW session id and copies the transcript;\n' "$name" "$uuid"
  printf '         the old row is closed below. `claude attach <id>` would have been in-place.\n'

  # This is a real launch too, so it gets its own temp root exactly like launch_canonical's -- see
  # that comment for why the flag is --settings rather than exported TMPDIR. This OVERWRITES the
  # .tmproot record for $name. The row being forked FROM is closed below, but its own root (if any)
  # is not cleaned up here: resume forks rather than replaces, so whatever eventually closes that
  # old row for good (a later stop/refresh/dedupe) is what would find and remove it -- and since
  # this overwrite already moved the one record slot for $name onto the NEW root, that old root has
  # no record left pointing at it. Same single-slot limitation the handoff pointer already has.
  local root settings
  root=$(new_tmproot "$name")
  mkdir -p "$root" 2>/dev/null
  settings=$(compose_settings "$name" "$root" 2>&1) || die "resume: $settings"
  record_tmproot "$name" "$root" || die "resume: could not record temp root for '$name'"
  local rc_args=() l
  while IFS= read -r l; do rc_args+=("$l"); done < <(remote_control_args "$name" </dev/null)

  # </dev/null for the same reason as the launch in cmd_up: Claude Code appends piped stdin to the
  # prompt, and this may be called from a loop whose stdin is a name stream.
  # LAUNCH FROM THE ORIGINAL SESSION'S CWD, not the caller's. A forked session inherits the cwd of
  # whatever invoked it, and cwd is what selects the project: its CLAUDE.md, its memory store, its
  # repo. Forking a canonical from the wrong directory brings it up reading another project's
  # context and writing another project's memory, while still holding the right NAME -- which is
  # about the most confusing failure available here.
  #
  # Measured 2026-08-30: a fork run from ~/Devel put its transcript in the ~/Devel project dir
  # rather than the source session's, silently.
  local src_cwd
  src_cwd=$(printf '%s' "$json" | jq -r --arg i "$old_id" '.[]|select(.id==$i)|.cwd // empty' | head -n1)
  if [ -n "$src_cwd" ] && [ -d "$src_cwd" ]; then
    ( apply_launch_env && cd "$src_cwd" && "$(claude_bin)" --bg -n "$name" ${rc_args[@]+"${rc_args[@]}"} --resume "$uuid" --settings "$settings" ${CTX_ARGS[@]+"${CTX_ARGS[@]}"} "$prompt" </dev/null >/dev/null 2>&1 ) \
      || die "resume: launch failed for '$name' (from $src_cwd)"
  else
    printf 'note     %-24s source cwd unknown or gone (%s) -- launching from %s\n' \
      "$name" "${src_cwd:-none}" "$(pwd)"
    ( apply_launch_env && "$(claude_bin)" --bg -n "$name" ${rc_args[@]+"${rc_args[@]}"} --resume "$uuid" --settings "$settings" ${CTX_ARGS[@]+"${CTX_ARGS[@]}"} "$prompt" </dev/null >/dev/null 2>&1 ) \
      || die "resume: launch failed for '$name'"
  fi

  # VERIFY BEFORE CLOSING ANYTHING. A launch that reported success but produced no new session would
  # otherwise be followed by closing the only session there was.
  waited=0
  while [ "$waited" -lt 40 ]; do
    sleep 2; waited=$((waited + 2))
    new_id=$(agents_json | jq -r --arg n "$name" --arg o "$old_id" \
              '[.[]|select(.name==$n)|select(.id != $o)] | sort_by(.startedAt) | reverse | .[0].id // empty')
    [ -n "$new_id" ] && break
  done
  [ -n "$new_id" ] || die "resume: launched '$name' but no new session appeared within ${waited}s -- NOT closing the old row."
  printf 'up       %-24s id %s (was %s)\n' "$name" "$new_id" "$old_id"

  # Close every row for this name except the newest -- the same newest-wins rule dedupe applies.
  local rows
  rows=$(agents_json_all | jq -r --arg n "$name" \
          '[.[]|select(.name==$n)] | sort_by(.startedAt) | reverse | .[1:] | .[] | "\(.pid // "-") \(.id)"')
  while IFS=' ' read -r pid id; do
    [ -n "$id" ] || continue
    [ "$pid" = "-" ] && pid=""
    if [ -n "$self_pid" ] && [ "$pid" = "$self_pid" ]; then
      printf 'skip     %-24s pid %s is this session\n' "$name" "$pid"; continue
    fi
    close_one "$name" "$pid" "$id" 0 close closing
  done <<< "$rows"
}

# ---- the lifecycle request queue ------------------------------------------------
# `request` writes a request for up, down, refresh or resume into $FLEET_STATE/requests/, which a
# sandboxed session can write; `serve-requests`, run once a minute outside every sandbox by a
# systemd user timer or a LaunchAgent, checks each request and runs the verb above. Both live in
# fleet-canonicals-queue, a Python script beside this one: its checks are the queue's containment,
# and they are easier to state and test there than in bash. The verbs it runs are these, so their
# own pre-flights and gates still apply. See that file's header.
queue_script() {
  local here q
  here=$(cd "$(dirname "${FLEET_CANONICALS_ARGV0:-$0}")" && pwd)
  q=${FLEET_CANONICALS_QUEUE:-}
  if [ -z "$q" ]; then
    for q in "$here/fleet-canonicals-queue" "$here/executable_fleet-canonicals-queue" ""; do
      [ -z "$q" ] || [ -f "$q" ] && break
    done
  fi
  [ -n "$q" ] && [ -f "$q" ] && printf '%s' "$q"
}
exec_queue() {
  local q
  q=$(queue_script) || die "the request queue (fleet-canonicals-queue) is not installed beside ${FLEET_CANONICALS_ARGV0:-$0}"
  command -v python3 >/dev/null 2>&1 || die "python3 is required for request and serve-requests (they run fleet-canonicals-queue)"
  exec python3 "$q" "$@"
}

# live_holder <name> -> a live process that holds the name according to Claude Code's per-process
# records, or nothing. Measured 2026-11-08: a canonical resumed after the supervisor's idle stop ran
# idle while `claude agents --json` had its job as `done` and left it out, so `status` read it
# MISSING and `up` would have started a second session under the name. The queue's check reads
# those records (see fleet-canonicals-queue, live_pid_records). Inside a sandbox other sessions'
# processes are hidden, so this finds nothing there and the verbs behave as they did before it;
# with no queue or no python3 it also finds nothing.
live_holder() {
  local q
  q=$(queue_script) || return 0
  command -v python3 >/dev/null 2>&1 || return 0
  python3 "$q" live-holders "$1" 2>/dev/null | head -n 1 | cut -f 2
}

# live_holder_ids <name> -> "<pid> <job id>" for the live process live_holder found, or nothing. The
# job id is the first 8 characters of the process's session id, which is what the agents view and
# `claude rm` call a job. Needed because such a process has no row in the live listing to read them
# from: its job reads `done` or `failed`, and the listing leaves those out.
live_holder_ids() {
  local q
  q=$(queue_script) || return 0
  command -v python3 >/dev/null 2>&1 || return 0
  python3 "$q" live-holders "$1" 2>/dev/null | head -n 1 \
    | awk -F '\t' '$3 != "" && $4 != "" { print $3, substr($4, 1, 8) }'
}

# is_self_pid <pid> -> success when this command runs inside that process. self_pid_from_json only
# knows the pids a listing shows, so a process the live listing omits is checked through a listing
# of just that pid.
is_self_pid() {
  [ "$(self_pid_from_json "[{\"pid\":$1}]")" = "$1" ]
}

case "${1:-}" in
  request|follow|serve-requests) exec_queue "$@" ;;
  list)      shift; cmd_list "$@" ;;
  status)    shift; cmd_status "$@" ;;
  down|stop) shift; cmd_down "$@" ;;   # both spellings, deliberately: up/down and start/stop
  refresh)   shift; cmd_refresh "$@" ;;
  resume)    shift; cmd_resume "$@" ;;
  up|start)  shift; cmd_up "$@" ;;
  handoff)   shift; cmd_handoff "$@" ;;
  init)      shift; cmd_init "$@" ;;
  snapshot)  exec_queue "$@" ;;
  place)           shift; cmd_place "$@" ;;
  stage)           shift; cmd_stage "$@" ;;
  dedupe)          shift; cmd_dedupe "$@" ;;
  clean)           shift; cmd_clean "$@" ;;
  wait-for-reset)  shift; cmd_wait_for_reset "$@" ;;
  resume-at)       shift; cmd_resume_at "$@" ;;
  -h|--help|help|'') usage ;;
  *) usage >&2; exit 2 ;;
esac
