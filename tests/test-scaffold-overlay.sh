#!/bin/sh
# Test: scaffold-overlay writes the renamed, self-documented skeleton into a new dir.
set -eu
# macOS sets TMPDIR WITH a trailing slash, so a naive "$_TMP/x.XXXXXX" yields a
# path containing "//". Harmless for file I/O and fatal the moment such a path is compared
# textually against one a tool reports back normalized. Strip it once, here.
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
script="$here/../setup/scaffold-overlay"
tmp=$(mktemp -d "$_TMP/test-scaffold-overlay.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
SKEL="$here/../overlay-skeleton" sh "$script" "$tmp/new-overlay"
[ -f "$tmp/new-overlay/.chezmoiignore" ]                     || { echo "FAIL: .chezmoiignore"; exit 1; }
[ -f "$tmp/new-overlay/dot_dotlocal/ssh/config" ]            || { echo "FAIL: ssh/config"; exit 1; }
[ -f "$tmp/new-overlay/dot_dotlocal/Brewfile.role" ]         || { echo "FAIL: Brewfile.role"; exit 1; }
[ -f "$tmp/new-overlay/dot_dotlocal/bootstrap.d/50-example.sh" ] || { echo "FAIL: bootstrap.d stage"; exit 1; }
[ -f "$tmp/new-overlay/README.md" ]                          || { echo "FAIL: README"; exit 1; }
grep -q "trusted: true" "$tmp/new-overlay/dot_dotlocal/Brewfile.role" || { echo "FAIL: tap-trust guidance missing"; exit 1; }
grep -q "IdentitiesOnly" "$tmp/new-overlay/dot_dotlocal/ssh/config"     || { echo "FAIL: ssh example missing"; exit 1; }
# The REQUIRED trigger lands (a scaffolded layer ships a manifest), and the OPT-IN ones do not: a
# machine that may not install plugins or run custom git hooks must not get them by scaffolding.
[ -f "$tmp/new-overlay/run_onchange_after_generate-worktrunk-config.sh.tmpl" ] || { echo "FAIL: worktrunk trigger missing"; exit 1; }
for o in run_onchange_after_install-claude-plugins.sh.tmpl run_onchange_install-test-gate.sh.tmpl; do
  [ ! -e "$tmp/new-overlay/$o" ] || { echo "FAIL: opt-in $o activated by scaffolding"; exit 1; }
done
[ ! -e "$tmp/new-overlay/opt-in" ] || { echo "FAIL: the opt-in directory was copied"; exit 1; }
# refuses a non-empty dest
if SKEL="$here/../overlay-skeleton" sh "$script" "$tmp/new-overlay" 2>/dev/null; then echo "FAIL: should refuse non-empty"; exit 1; fi
# Tier-B/C shaped stubs land (overlay-doctor's required set):
[ -f "$tmp/new-overlay/dot_dotlocal/gitconfig" ]                    || { echo "FAIL: gitconfig stub"; exit 1; }
[ -f "$tmp/new-overlay/dot_dotlocal/allowed_signers" ]             || { echo "FAIL: allowed_signers stub"; exit 1; }
[ -f "$tmp/new-overlay/dot_dotlocal/zshenv.tmpl" ]                 || { echo "FAIL: zshenv.tmpl stub"; exit 1; }
[ -f "$tmp/new-overlay/dot_config/nvim/spell/private.utf-8.add" ]  || { echo "FAIL: private spell stub"; exit 1; }
grep -q 'FIXME(overlay-doctor)' "$tmp/new-overlay/dot_dotlocal/gitconfig" || { echo "FAIL: gitconfig missing FIXME sentinel"; exit 1; }
# The files that the doctor's four checks read come with it.
for f in dot_dotlocal/git-leak-markers dot_dotlocal/git-leak-sensitive LEAK-EXAMPLES CHECKS-LEFT-OUT; do
  [ -f "$tmp/new-overlay/$f" ] || { echo "FAIL: $f stub"; exit 1; }
done
echo "ok:   Tier-B/C stubs land, with the files that the four checks read"
# Without SKEL the stubs are those of the checkout the program is in, wherever that is.
mkdir -p "$tmp/elsewhere/setup" "$tmp/elsewhere/overlay-skeleton" "$tmp/home/.local/share/chezmoi/overlay-skeleton"
cp "$script" "$tmp/elsewhere/setup/"
: > "$tmp/elsewhere/overlay-skeleton/own"
: > "$tmp/home/.local/share/chezmoi/overlay-skeleton/other"
HOME="$tmp/home" sh "$tmp/elsewhere/setup/scaffold-overlay" "$tmp/by-place" >/dev/null || { echo "FAIL: no stubs found by its own place"; exit 1; }
[ "$(ls "$tmp/by-place")" = own ] || { echo "FAIL: the stubs are not its own checkout's: $(ls "$tmp/by-place")"; exit 1; }
echo "PASS"
