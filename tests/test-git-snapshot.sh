#!/usr/bin/env bash
# test-git-snapshot.sh — contract tests for the git-snapshot safety net.
#
# The point of the tool is that work survives a destructive command, so the tests do the
# destructive thing for real and then assert the content comes BACK. Asserting only that a
# ref was created would pass on a snapshot that captured nothing.
#
# Run: bash ~/.local/share/chezmoi/tests/test-git-snapshot.sh
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -uo pipefail
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
# No machine-global git config, so none of its commit hooks fire in the scratch repositories.
. "$(dirname "$0")/git-isolate.sh"

SNAP="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_git-snapshot"

# Isolate the state dir the tool archives into. Without this the suite wrote untracked-file
# archives into the REAL $HOME/.local/state/git-snapshot of whoever ran it -- a test mutating the
# machine it is testing on, and the only suite here that did. It also made the result depend on
# ambient write access to $HOME rather than on the tool: under a sandbox that does not grant that
# path, `mkdir -p` failed, the archive was never written, and the suite reported a defect in
# git-snapshot that did not exist.
XDG_STATE_HOME=$(mktemp -d "$_TMP/test-git-snapshot.XXXXXX")
export XDG_STATE_HOME
trap 'rm -rf "$XDG_STATE_HOME"' EXIT

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass+1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }
eq() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (expected '$3', got '$2')"; fi; }

newrepo() {
  local r; r=$(mktemp -d "$_TMP/test-git-snapshot.XXXXXX")
  git -C "$r" init -q .
  printf 'v1\n' > "$r/a.txt"; git -C "$r" add a.txt
  git -C "$r" -c commit.gpgsign=false commit -qm init
  echo "$r"
}
refs() { git -C "$1" for-each-ref --format='%(refname)' refs/git-snapshot/; }
# nrefs REPO -- count refs. NOT `wc -l` compared to a bare number: BSD/macOS wc PADS its
# output with leading spaces, so "0" != "       0" and the assertion fails on the Mac
# while passing on Linux. tr strips it on both.
nrefs() { refs "$1" | wc -l | tr -d "[:space:]"; }

echo "== tracked changes survive a real discard =="
r=$(newrepo)
printf 'PRECIOUS\n' > "$r/a.txt"
python3 "$SNAP" -C "$r" >/dev/null 2>&1
git -C "$r" checkout -- a.txt                       # the destructive command, for real
eq "file was actually discarded" "$(cat "$r/a.txt")" "v1"
ref=$(refs "$r" | head -1)
eq "content is recoverable from the snapshot" "$(git -C "$r" show "$ref":a.txt)" "PRECIOUS"
rm -rf "$r"

echo "== the worktree and index are NOT disturbed by taking a snapshot =="
# `git stash push` would itself revert the tree; `stash create` must not. If this regressed,
# the tool would be causing the very loss it prevents.
r=$(newrepo)
printf 'STILL HERE\n' > "$r/a.txt"
printf 'staged\n' > "$r/b.txt"; git -C "$r" add b.txt
python3 "$SNAP" -C "$r" >/dev/null 2>&1
eq "worktree unchanged" "$(cat "$r/a.txt")" "STILL HERE"
eq "index unchanged" "$(git -C "$r" diff --cached --name-only)" "b.txt"
rm -rf "$r"

echo "== clean tree is a silent no-op =="
r=$(newrepo)
out=$(python3 "$SNAP" -C "$r" --untracked 2>&1); rc=$?
eq "exit 0" "$rc" "0"
eq "no output" "$out" ""
eq "no ref created" "$(nrefs "$r")" "0"
rm -rf "$r"

echo "== untracked files survive git clean -fd =="
r=$(newrepo)
printf 'untracked precious\n' > "$r/u.txt"
python3 "$SNAP" -C "$r" --untracked >/dev/null 2>&1
git -C "$r" clean -fdq
eq "untracked file was actually removed" "$([ -e "$r/u.txt" ] && echo present || echo gone)" "gone"
arc=$(ls -d "${XDG_STATE_HOME:-$HOME/.local/state}"/git-snapshot/"$(basename "$r")"/*/ 2>/dev/null | tail -1)
eq "recoverable from the archive" "$(tar -xOf "$arc/untracked.tar" u.txt 2>/dev/null)" "untracked precious"
rm -rf "$r" "${XDG_STATE_HOME:-$HOME/.local/state}/git-snapshot/$(basename "$r")"

echo "== untracked files are NOT archived unless asked =="
r=$(newrepo)
printf 'x\n' > "$r/u.txt"
python3 "$SNAP" -C "$r" >/dev/null 2>&1
eq "no archive dir" "$([ -d "${XDG_STATE_HOME:-$HOME/.local/state}/git-snapshot/$(basename "$r")" ] && echo yes || echo no)" "no"
rm -rf "$r"

echo "== two snapshots in the same second do not overwrite each other =="
r=$(newrepo)
printf 'first\n' > "$r/a.txt";  python3 "$SNAP" -C "$r" >/dev/null 2>&1
printf 'second\n' > "$r/a.txt"; python3 "$SNAP" -C "$r" >/dev/null 2>&1
eq "two distinct refs" "$(nrefs "$r")" "2"
rm -rf "$r"

echo "== an intent-to-add entry does not stop the snapshot =="
# `git add -N` leaves an index entry `git stash create` refuses ("not uptodate. Cannot merge"),
# and a session's leftover worktree is exactly where one sits before a forced removal.
r=$(newrepo)
printf 'EDITED\n' > "$r/a.txt"
printf 'NEW\n' > "$r/n.txt"; git -C "$r" add -N n.txt
python3 "$SNAP" -C "$r" >/dev/null 2>&1
eq "exit 0" "$?" "0"
ref=$(refs "$r" | head -1)
eq "the tracked edit is in it" "$(git -C "$r" show "$ref":a.txt 2>/dev/null)" "EDITED"
eq "the intent-to-add file is in it" "$(git -C "$r" show "$ref":n.txt 2>/dev/null)" "NEW"
eq "the intent-to-add entry is still in the index" "$(git -C "$r" diff --name-only --diff-filter=A)" "n.txt"
rm -rf "$r"

echo "== escape hatch and non-repo =="
r=$(newrepo)
printf 'dirty\n' > "$r/a.txt"
GIT_SNAPSHOT_SKIP=1 python3 "$SNAP" -C "$r" >/dev/null 2>&1
eq "GIT_SNAPSHOT_SKIP=1 makes no ref" "$(nrefs "$r")" "0"
rm -rf "$r"
d=$(mktemp -d "$_TMP/test-git-snapshot.XXXXXX")
python3 "$SNAP" -C "$d" >/dev/null 2>&1
eq "outside a repo exits 0" "$?" "0"
rm -rf "$d"

echo
printf 'passed %d, failed %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
