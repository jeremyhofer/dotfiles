#!/usr/bin/env bash
# Claude Code status line — ~/.claude/statusline-command.sh
# Shown at the bottom of the Claude Code window.
#
# Color palette: Gruvbox dark.
# Icons: Nerd Font BMP glyphs (requires a Nerd Font).

input=$(cat)

# An optional usage-state writer, if installed, persists the usage slice of this payload for hooks
# that read it. Hooks receive no usage data of their own, so this render is their only source.
# Guarded and backgrounded-free: the writer is silent and always exits 0, and if it is missing the
# status line renders exactly as before.
if [ -x "$HOME/.local/bin/claude-usage-state" ]; then
  printf '%s' "$input" | "$HOME/.local/bin/claude-usage-state" >/dev/null 2>&1 || true
fi

# Model: short display name
model=$(echo "$input" | jq -r '.model.display_name // empty')

# Working directory: the LAST TWO path segments, not the basename.
#
# A session in a worktree sits in a directory named after its branch, so a basename
# renders "main" or "feature-x" for every repository and stops identifying anything. Two
# segments name the repo as well: "repo-a/feature-x". A worktree nested in a standard
# clone (<repo>/.worktrees/<name> or <repo>/.claude/worktrees/<name>) renders the same way, with
# the worktrees directory skipped. It also
# reads better for ordinary checkouts, where "org/repo-a" beats a bare "repo-a".
#
# $HOME collapses to ~ first, so a path directly under home shows "~/Devel" rather
# than leaking the account name as a segment.
# Two-spelling helpers. This file runs on both a GNU userland and a BSD/macOS one, and a
# GNU-only spelling does not DEGRADE there -- it errors and prints nothing. So a call guarded
# with 2>/dev/null silently yields an EMPTY STRING and the caller renders something wrong
# rather than failing. GNU first, BSD second: on each platform one branch errors and the
# other answers, and the caller never knows which.
file_mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null; }
fmt_epoch()  { date -d "@$1" "+$2" 2>/dev/null || date -r "$1" "+$2" 2>/dev/null; }

path_tail() {
  local p="$1"
  case "$p" in
    "$HOME")   printf '~';     return ;;
    "$HOME"/*) p="~${p#"$HOME"}" ;;
  esac
  p="${p%/}"                                  # drop any trailing slash
  case "$p" in
    ''|'/') printf '%s' "${1:-}"; return ;;    # "" and "/" render as themselves
  esac
  local base="${p##*/}" parent="${p%/*}"
  # A worktree nested in a standard clone sits at <repo>/.worktrees/<name> or
  # <repo>/.claude/worktrees/<name>, so its second segment is ".worktrees" (or "worktrees") for every
  # worktree of every repo: show the repository in its place.
  case "$parent" in
    */.claude/worktrees) parent="${parent%/.claude/worktrees}" ;;
    */.worktrees) parent="${parent%/.worktrees}" ;;
  esac
  if [ -z "$parent" ]; then
    printf '%s' "$base"                        # single segment, e.g. "/mnt" or "~"
  else
    printf '%s/%s' "${parent##*/}" "$base"
  fi
}

cwd=$(echo "$input" | jq -r '.workspace.current_dir // .cwd // empty')
dir_name=$(path_tail "$cwd")

# Git branch
git_worktree=$(echo "$input" | jq -r '.workspace.git_worktree // empty')
if [ -n "$git_worktree" ]; then
  branch="$git_worktree"
elif [ -d "$cwd/.git" ] || git -C "$cwd" rev-parse --git-dir >/dev/null 2>&1; then
  branch=$(git --no-optional-locks -C "$cwd" symbolic-ref --short HEAD 2>/dev/null \
            || git --no-optional-locks -C "$cwd" rev-parse --short HEAD 2>/dev/null)
fi

# Context window: pre-computed % + raw token counts
used_pct=$(echo "$input" | jq -r '.context_window.used_percentage // empty')
used_tokens=$(echo "$input" | jq -r '.context_window.total_input_tokens // empty')
# The window size and the session id come from ONE jq read (tab separated), split with parameter
# expansion: this script runs on every render, and each process launch costs real CPU on a managed Mac.
ctx_ids=$(echo "$input" | jq -r '[(.context_window.context_window_size // ""), (.session_id // "")] | map(tostring) | join("\t")')
max_tokens=${ctx_ids%%$'\t'*}
session_id=${ctx_ids#*$'\t'}

# Record this session's measured context window for tools that read sessions from outside (the
# window is in no transcript): one small file per session, <state>/claude-context-window/<id>.
# Nothing here may break or slow a render, so it is silent, always succeeds, and in the steady state
# (size unchanged) launches NO process: the read is a builtin, and mkdir and mv run only when the
# value changes. The id is checked as a safe file name first; a size must be a positive integer.
record_context_window() {
  local sid=$1 size=$2 dir cur='' tmp
  case "$sid" in ''|.*|*[!0-9A-Za-z_-]*) return 0 ;; esac
  case "$size" in ''|*[!0-9]*|0*) return 0 ;; esac
  dir="${XDG_STATE_HOME:-$HOME/.local/state}/claude-context-window"
  IFS= read -r cur < "$dir/$sid" 2>/dev/null || true
  [ "$cur" = "$size" ] && return 0
  [ -d "$dir" ] || mkdir -p "$dir" || return 0
  tmp="$dir/.$sid.$$"
  if printf '%s\n' "$size" > "$tmp"; then mv -f "$tmp" "$dir/$sid" || rm -f "$tmp"; fi
  return 0
}
record_context_window "$session_id" "$max_tokens" >/dev/null 2>&1 || true

# Effort level (reasoning models only)
effort=$(echo "$input" | jq -r '.effort.level // empty')

# This session's transcript. Its mtime is the last message actually written for THIS session, which
# is the prompt cache’s real TTL clock — see cache_state().
transcript=$(echo "$input" | jq -r '.transcript_path // empty')

# Account-wide rolling limits. THIS PAYLOAD IS THE ONLY PLACE THEY APPEAR -- no hook receives them,
# which is why claude-usage-state (above) exists to persist them for the ramp-down gates. Rendering
# them here closes the other half of that gap: the numbers the gates act on are now also visible to
# the human before a gate fires, rather than only in the message that says it already has.
#
# Present only for Claude.ai subscription accounts, and only after the first API response of a
# session, so every field is optional and the whole segment is omitted when absent -- never
# rendered as 0%, which would read as "plenty left" at exactly the wrong moment.
five_pct=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
five_resets=$(echo "$input" | jq -r '.rate_limits.five_hour.resets_at // empty')
seven_pct=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
seven_resets=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')

# --- Helper: when the prompt cache goes cold -------------------------------------------------
# The reload band below says what walking away COSTS. This says WHEN that cost starts applying:
# the cache TTL is one hour, sliding, refreshed free on every read, so it expires an hour after
# this session's last request.
#
# PER SESSION, NOT GLOBAL. The cache is keyed by prompt prefix, so each session has its own entry
# and its own expiry; one session being busy does nothing for another's warmth. This line is
# rendered per session with that session's own payload, so switching agents in the TUI shows that
# agent's clock.
#
# MEASURED FROM THE TRANSCRIPT, NOT FROM NOW, and that distinction is the whole correctness of it.
# An earlier version used render time (`now + 1h`), which is only right when a render coincides
# with a request. It does not always: the status line re-renders for the session being DISPLAYED,
# so attaching to a long-idle agent would have redrawn "warm to <an hour from now>" for a cache
# that went cold hours ago -- confidently, and at exactly the moment the number is load-bearing.
# The transcript's mtime is the last time a message was actually written for THIS session, which
# is the real TTL clock and does not move when a session is merely looked at. Verified: an active
# session's transcript was 12s old while a live-but-idle one's was over five hours old.
#
# ABSOLUTE TIME, NEVER A COUNTDOWN. The status line renders on activity, not on a timer, so an
# idle session stops re-rendering entirely. A countdown would freeze at whatever it said when work
# stopped and rot into a lie -- reading "expires in 45m" an hour later. A wall-clock instant stays
# true however long the line sits frozen.
cache_state() {
  local base now target
  if [ -n "$transcript" ] && [ -f "$transcript" ]; then
    base=$(file_mtime "$transcript")
  fi
  # No transcript path (older client, or an unreadable file): fall back to render time. That is the
  # weaker signal this helper exists to avoid, so it is a fallback rather than the default.
  [ -n "${base:-}" ] || base=$(date +%s)
  now=$(date +%s)
  target=$((base + 3600))
  # Emits the WHOLE phrase, not a bare time spliced after a fixed "warm to" label -- an earlier
  # version did that and rendered "warm to cold" for an expired cache.
  if [ "$target" -le "$now" ]; then
    printf 'cold'          # already expired -- say so, rather than printing a time in the past
  else
    printf 'warm to %s' "$(fmt_epoch "$target" '%H:%M' || printf '?')"
  fi
}

# --- Helper: format a token count. <1k → digits, <10k → 1 decimal k,
# <1M → integer k, ≥1M → integer (or 1-decimal) M ---
fmt_tokens() {
  local n="$1"
  if [ -z "$n" ] || [ "$n" = "null" ]; then
    printf ''
  elif [ "$n" -lt 1000 ]; then
    printf '%d' "$n"
  elif [ "$n" -lt 10000 ]; then
    awk -v n="$n" 'BEGIN { printf "%.1fk", n/1000 }'
  elif [ "$n" -lt 1000000 ]; then
    awk -v n="$n" 'BEGIN { printf "%dk", n/1000 + 0.5 }'
  else
    awk -v n="$n" 'BEGIN {
      m = n/1000000
      if (m < 10) printf "%.1fM", m
      else printf "%dM", m + 0.5
    }'
  fi
}

# --- ANSI 16-color codes (the terminal maps these to its configured palette) ---
# Using ANSI codes instead of truecolor hex so the terminal resolves them through
# your [colors.normal] / [colors.bright] config — guaranteeing the same
# rendering as your oh-my-zsh prompt (which uses the same ANSI codes).
# Bold + cyan/red here = whatever bold-cyan/bold-red looks like in your prompt.
RESET=$'\033[0m'
C_DIR=$'\033[1;36m'      # bold cyan — matches prompt dir ($fg_bold[cyan])
C_BRANCH=$'\033[1;31m'   # bold red  — matches prompt branch ($fg_bold[red])
C_MODEL=$'\033[1;35m'    # bold magenta — Claude model
C_CTX_LOW=$'\033[1;32m'  # bold green — context < 25%
C_CTX_MED=$'\033[1;33m'  # bold yellow — context 25-35%
C_CTX_HIGH=$'\033[1;31m' # bold red — context 35% and up (same as branch)
C_EFFORT=$'\033[2;37m'   # dim white — effort indicator
C_DETAIL=$'\033[2;37m'   # dim white — secondary detail (token counts)
C_SEP=$'\033[37m'        # normal white (warm gray) — field separator
C_ICON=$'\033[2;37m'     # dim white — icons (quietly visible)

# --- Nerd Font icons ---
# Using bash $'\uXXXX' escape syntax so the source file stays plain ASCII
# (Claude's Write tool strips Private-Use-Area chars from literal $'...'
# strings; PUA is exactly where Nerd Font icons live, U+E000-F8FF).
# Bash decodes \uXXXX at runtime to the proper UTF-8 byte sequence.
ICON_DIR=$''        #  folder (Font Awesome)
ICON_BRANCH=$''     #  branch (Powerline)
ICON_MODEL=$''      #  microchip
ICON_CTX=$''        #  bar chart
ICON_EFFORT=$''     #  lightning bolt
ICON_RELOAD=$'\u27f3'  # ⟳ clockwise open circle arrow -- BMP, not Private Use Area,
                       # so it survives tools that strip PUA and renders without a Nerd Font.
ICON_WINDOW=$'\u23f1'  # \u23f1 stopwatch -- BMP, same reason as ICON_RELOAD.
SEP=$'│'              # │ box-drawing light vertical

# --- Build the line ---
parts=()

# Directory + branch
dir_seg="${C_ICON}${ICON_DIR}${RESET}  ${C_DIR}${dir_name}${RESET}"
if [ -n "$branch" ]; then
  dir_seg="${dir_seg}  ${C_ICON}${ICON_BRANCH}${RESET}  ${C_BRANCH}${branch}${RESET}"
fi
parts+=("$dir_seg")

# Model
[ -n "$model" ] && parts+=("${C_ICON}${ICON_MODEL}${RESET}  ${C_MODEL}${model}${RESET}")

# Context: " 42% · 84k/200k" with graded color on the percent
if [ -n "$used_pct" ]; then
  used_int=$(printf '%.0f' "$used_pct")
  # The steps are fleet-canonicals' high and critical defaults (25, 35): the base pins a 400k auto-compact
  # window, so a 1M session compacts near 367k, 36.7%, and never reached the old 50 and 80.
  if [ "$used_int" -lt 25 ]; then
    ctx_color="$C_CTX_LOW"
  elif [ "$used_int" -lt 35 ]; then
    ctx_color="$C_CTX_MED"
  else
    ctx_color="$C_CTX_HIGH"
  fi
  ctx_seg="${C_ICON}${ICON_CTX}${RESET}  ${ctx_color}${used_int}%${RESET}"
  # Append token detail if both numbers are available
  if [ -n "$used_tokens" ] && [ -n "$max_tokens" ] && [ "$max_tokens" != "null" ]; then
    ctx_seg="${ctx_seg} ${C_DETAIL}· $(fmt_tokens "$used_tokens")/$(fmt_tokens "$max_tokens")${RESET}"
  fi
  parts+=("$ctx_seg")
fi

# --- Rolling usage windows: "N% spent, and when it resets" ----------------------------------
# Both windows are ACCOUNT-WIDE, not per-session: a second session working in parallel spends the
# same budget. That is why they belong on screen continuously rather than only inside the
# ramp-down hook's message, which by definition arrives once the budget is already nearly gone.
#
# Which windows exist depends on the plan, so the segment renders whichever the payload carries.
# On a plan with a 5-hour window, that window is the headline and the 7-day one trails as dim
# detail. On a plan with only the 7-day window (rate_limits.five_hour arrives null), the 7-day
# window is the headline, colored and with its reset as weekday and time, because it is then the
# only limit there is. An earlier version rendered nothing at all when the 5-hour value was
# absent, which hid the one limit that still applied.
#
# Same convention as the reload band below -- the number is the payload and color is only
# reinforcement -- and the reset is plain wall-clock text, because "when can I work again" is the
# actual question and an epoch stamp does not answer it.
#
# These values DO have gates attached (ramp-down hooks read the persisted copy written at the top
# of this file). Showing them here adds no gate; it lets the human see the number a gate acts on.
#
# usage_window_seg <5h pct> <5h resets_at> <7d pct> <7d resets_at>; any may be empty or "null".
# Prints the segment, or nothing when neither window is present.
usage_window_seg() {
  local five_pct=$1 five_resets=$2 seven_pct=$3 seven_resets=$4
  local head_pct head_resets reset_fmt reset_txt seg int color
  [ "$five_pct" = null ] && five_pct=
  [ "$five_resets" = null ] && five_resets=
  [ "$seven_pct" = null ] && seven_pct=
  [ "$seven_resets" = null ] && seven_resets=
  if [ -n "$five_pct" ]; then
    head_pct=$five_pct; head_resets=$five_resets; reset_fmt='%H:%M'
  elif [ -n "$seven_pct" ]; then
    head_pct=$seven_pct; head_resets=$seven_resets; reset_fmt='%a %H:%M'
  else
    return 0
  fi
  int=$(printf '%.0f' "$head_pct")
  if [ "$int" -lt 50 ]; then
    color="$C_CTX_LOW"
  elif [ "$int" -lt 80 ]; then
    color="$C_CTX_MED"
  else
    color="$C_CTX_HIGH"
  fi
  seg="${C_ICON}${ICON_WINDOW}${RESET}  ${color}${int}%${RESET}"
  # With no 5-hour window the headline is the weekly one, labeled so it is not read as a session.
  [ -z "$five_pct" ] && seg="${seg} ${C_DETAIL}7d${RESET}"
  if [ -n "$head_resets" ]; then
    reset_txt=$(fmt_epoch "$head_resets" "$reset_fmt")
    [ -n "$reset_txt" ] && seg="${seg} ${C_DETAIL}· resets ${reset_txt}${RESET}"
  fi
  # Both present: the weekly window trails, dim, since it moves slowly.
  if [ -n "$five_pct" ] && [ -n "$seven_pct" ]; then
    seg="${seg} ${C_DETAIL}· 7d $(printf '%.0f' "$seven_pct")%${RESET}"
  fi
  printf '%s' "$seg"
}

# usage_override_mark -> " · override to <day time>" while `claude-usage-override` reports a usage
# override active, " · override invalid" for a malformed one, nothing otherwise, so the human can see
# that the usage throttles are standing down. The reader is the one judge; the file test before it
# only spares a machine with no override a process per render. If the two ever disagreed on the
# path, the mark would be missing, which touches no throttle.
usage_override_mark() {
  local f="${CLAUDE_USAGE_OVERRIDE_FILE:-${XDG_STATE_HOME:-$HOME/.local/state}/claude-usage/override}"
  local cmd="${CLAUDE_USAGE_OVERRIDE_CMD:-$HOME/.local/bin/claude-usage-override}"
  local out rc ep when
  [ -f "$f" ] && [ -x "$cmd" ] || return 0
  out=$("$cmd" status --json 2>/dev/null) && rc=0 || rc=$?
  case "$rc" in
    0) ep=$(printf '%s' "$out" | jq -r '.until_epoch // empty' 2>/dev/null)
       case "$ep" in ''|*[!0-9]*) when='' ;; *) when=$(fmt_epoch "$ep" '%a %H:%M') ;; esac
       printf ' %s· override%s%s' "$C_DETAIL" "${when:+ to $when}" "$RESET" ;;
    3) printf ' %s· override invalid%s' "$C_DETAIL" "$RESET" ;;
  esac
}

win_seg=$(usage_window_seg "$five_pct" "$five_resets" "$seven_pct" "$seven_resets")
[ -n "$win_seg" ] && win_seg="${win_seg}$(usage_override_mark)"
[ -n "$win_seg" ] && parts+=("$win_seg")

# --- Reload band: what walking away right now costs ------------------------
# The prompt cache is a sliding window refreshed for free on every read, so continuous work never
# pays. Crossing an idle gap longer than the cache TTL rebuilds the whole context at 2x input
# price, once, in proportion to how deep the session is. That -- not context fill and not quota --
# is the only thing about a long session that costs real money.
#
# The cost is expressed against whichever rate limit the plan has:
#   with a 5-hour window:  reload % of a 5-hour window ~= depth / rate
#   with no 5-hour window: the cached context depth in tokens (e.g. "260k"). There is then no
#     5-hour window for a percentage to be a share OF, so "% of a window" would mean nothing; the
#     depth is what is being rebuilt, and it is the figure to act on.
#   rate: Fable 5 50k · Opus 5 100k · Sonnet 5 167k · Haiku 4.5 500k
#   < 5% green (ignore) · 5-10% amber (shed depth only at a natural boundary) · >= 10% red
# The band does not depend on which form is shown: both use the same thresholds at each model's
# rate, which in tokens is 5% = 5 x rate and 10% = 10 x rate (Opus 500k and 1M, Fable 250k and
# 500k, Sonnet 835k and 1.67M, Haiku 2.5M and 5M). Switching plans therefore moves the units and
# leaves the color where it was.
#
# THE FIGURE IS THE PAYLOAD; COLOR IS REINFORCEMENT ONLY. The band word is printed as text
# for exactly that reason: a color-only signal cannot be read by someone with limited color
# vision, and cannot be verified by anyone from a screenshot or a copied line.
#
# NOTHING GATES ON THIS VALUE. No hook blocks, no auto-park, no injected instruction. It is
# ambient exposure -- it cannot know whether the user is about to walk away, and a gate calibrated
# from a single observation would manufacture confidence it has not earned.
#
# Matched on the model FAMILY, so "Opus 5 (1M context)" resolves like "Opus 5". An unrecognized
# model renders "n/a" rather than borrowing another model's rate: a wrong number here is worse
# than no number, because it reads exactly as authoritative as a right one.
#
# reload_seg <model> <input tokens> <5h pct, empty/"null" when the plan has no 5-hour window>
#            <cache state text>; prints the segment.
reload_seg() {
  local model=$1 tokens=$2 five=$3 cache=$4 rate reload_pct band band_color shown k
  [ "$five" = null ] && five=
  case "$(printf '%s' "$model" | tr '[:upper:]' '[:lower:]')" in
    *fable*)  rate=50000  ;;
    *opus*)   rate=100000 ;;
    *sonnet*) rate=167000 ;;
    *haiku*)  rate=500000 ;;
    *)        rate=       ;;
  esac
  if [ -z "$rate" ] || [ -z "$tokens" ] || [ "$tokens" = null ]; then
    printf '%s' "${C_ICON}${ICON_RELOAD}${RESET}  ${C_DETAIL}n/a · ${cache}${RESET}"
    return 0
  fi
  if [ -n "$five" ]; then
    reload_pct=$(awk -v d="$tokens" -v r="$rate" 'BEGIN { printf "%.1f", d/r }')
    shown="${reload_pct}%"
  else
    # Whole thousands, and the band is derived from the figure AS SHOWN, for the reason below.
    k=$(awk -v d="$tokens" 'BEGIN { printf "%.0f", d/1000 }')
    # Four decimals, not one: the figure shown is the token count, so the band should turn at the
    # token count the thresholds name (Opus 500k), not at the nearest 0.1% of it.
    reload_pct=$(awk -v k="$k" -v r="$rate" 'BEGIN { printf "%.4f", k*1000/r }')
    if [ "$k" -ge 1000 ]; then
      shown=$(awk -v k="$k" 'BEGIN { printf "%.1fM", k/1000 }')
    else
      shown="${k}k"
    fi
  fi
  # Band is derived from the SAME rounded value that is displayed, so the word can never
  # contradict the number on screen. The cost is deliberate: 4.99% renders "5.0% amber" rather
  # than "5.0% green" -- a reader can only act on what they can actually see, and a word that
  # disagrees with the number beside it is worse than half a percent of imprecision.
  band=$(awk -v p="$reload_pct" 'BEGIN { print (p < 5) ? "green" : (p < 10) ? "amber" : "red" }')
  case "$band" in
    green) band_color="$C_CTX_LOW"  ;;
    amber) band_color="$C_CTX_MED"  ;;
    *)     band_color="$C_CTX_HIGH" ;;
  esac
  printf '%s' "${C_ICON}${ICON_RELOAD}${RESET}  ${band_color}${shown}${RESET} ${C_DETAIL}${band} · ${cache}${RESET}"
}

parts+=("$(reload_seg "$model" "$used_tokens" "$five_pct" "$(cache_state)")")

# Effort (reasoning models only)
[ -n "$effort" ] && parts+=("${C_ICON}${ICON_EFFORT}${RESET}  ${C_EFFORT}${effort}${RESET}")

# Join with subtle separator
printf '%s' "${parts[0]}"
for part in "${parts[@]:1}"; do
  printf '  %s%s%s  %s' "$C_SEP" "$SEP" "$RESET" "$part"
done
printf '\n'
