#!/bin/sh
# post-apply -- the base's chezmoi `hooks.apply.post` (.chezmoi.toml.tmpl): after an apply, run
# the slow suites that tests/coverage.map does not declare `critical` through Nx, uncached, in the
# background, and alert on a failure. The work, and its rules, are in tests/apply-suites.py; this
# file keeps the path already-generated configs name.
# Before that, as a hook, it checks that the live Claude settings hold what the private layer
# declares, and exits non-zero where they do not. With DOTFILES_LAYER_FOLLOWS=1 it says what they
# lack and passes, since the layer's apply follows (setup/chezmoi-safe-apply).
# Also runnable by hand: `sh tests/post-apply.sh` (detaches), `sh tests/post-apply.sh --run`
# (in the foreground).
#
# Its one decision: with no python3 the suites cannot run, and a fresh machine's first apply is
# where that happens, so it skips loudly with exit 0, as apply-suites.py does for its other tools.
# The settings check is skipped with them, and gets a line of its own where it would have run.
here=$(cd "$(dirname "$0")" && pwd)
if ! command -v python3 >/dev/null 2>&1; then
  printf 'dotfiles post-apply: suites SKIPPED, not installed: python3.\n' >&2
  if [ "${CHEZMOI_COMMAND:-}" = apply ] && [ -z "${CLAUDE_SETTINGS_FRAGMENT:-}" ] &&
    [ -f "$HOME/.dotlocal/claude/settings-declared" ]; then
    printf 'dotfiles post-apply: the private layer'"'"'s Claude settings were NOT CHECKED, since python3 is missing. Install it, then run `chezmoi apply ~/.claude/settings.json`, which checks them.\n' >&2
  fi
  exit 0
fi
exec python3 "$here/apply-suites.py" post "$@"
