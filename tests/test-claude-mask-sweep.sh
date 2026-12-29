#!/bin/sh
# test-claude-mask-sweep.sh — contract tests for claude-mask-sweep.
#
# A person may delete what it lists, so the tests that matter are the ones about what it must NOT call
# stale: a mask a running session has mounted, a real settings file, an empty file that is still writable.
# /proc is faked through CLAUDE_MASK_SWEEP_PROC, so the suite runs the same inside and outside a
# sandbox and never reads the real mount table.
#
# Run: sh ~/.local/share/chezmoi/tests/test-claude-mask-sweep.sh
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
TOOL="$(cd "$(dirname "$0")/.." && pwd)/${SOURCE_DIR}private_dot_local/bin/executable_claude-mask-sweep"

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass+1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }
eq() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (expected '$3', got '$2')"; fi; }
kept() { if [ -e "$2" ]; then ok "$1"; else no "$1 (deleted: $2)"; fi; }

if [ "$(uname -s)" != Linux ]; then
  out=$(sh "$TOOL" 2>&1); rc=$?
  eq "non-Linux: exits 0" "$rc" 0
  printf '%s\n' "$out" | grep -q 'nothing to do' && ok "non-Linux: says why" || no "non-Linux: says why"
  echo "passed $pass, failed $fail"; [ "$fail" -eq 0 ]; exit
fi

w=$(mktemp -d "$_TMP/test-claude-mask-sweep.XXXXXX"); trap 'chmod -R u+w "$w" 2>/dev/null; rm -rf "$w"' EXIT
w=$(cd -P "$w" && pwd -P)   # the tool prints real paths
home=$w/home; proj=$w/home/Devel/repo; proc=$w/proc
mkdir -p "$home/.claude" "$proj/.claude" "$proj/.git" "$proc/1" "$proc/4242" "$proc/self/ns"
ln -s 'pid:[4026531836]' "$proc/self/ns/pid"  # the machine's own process namespace; its number is the kernel's
mask() { : > "$1"; chmod 444 "$1"; }
mask "$home/.claude/loop.md"                  # stale, in ~/.claude
mask "$proj/.bashrc"                          # stale, at a project root
mask "$proj/.claude/settings.local.json"      # stale, in a project's .claude/
mask "$proj/.git/config.lock"                 # stale, in .git/
mask "$home/.claude/cowork plugins"           # stale, with a space in the name
mask "$home/.claude/ide"                      # IN USE: mounted by pid 4242 below
: > "$home/.claude/empty-but-writable"        # not a mask: has a write bit
printf '{}\n' > "$home/.claude/settings.json"; chmod 444 "$home/.claude/settings.json"  # not empty
mkdir -p "$proj/sub"; mask "$proj/sub/deep"   # outside where masks are created
echo systemd > "$proc/1/comm"
printf '25 1 0:5 / / rw - btrfs root rw\n' > "$proc/1/mountinfo"   # every process has a mount on /
printf '36 25 0:5 / %s rw - tmpfs tmpfs rw\n' "$home/.claude/ide" > "$proc/4242/mountinfo"
run() { HOME=$home CLAUDE_MASK_SWEEP_PROC=$proc sh "$TOOL" "$@" 2>&1; }

echo "== report only, by default =="
out=$(run); rc=$?
eq "exit 1 when stale masks are found" "$rc" 1
eq "reports exactly the five stale masks" "$(printf '%s\n' "$out" | grep -c '^stale ')" 5
printf '%s\n' "$out" | grep -qxF "in use   $home/.claude/ide" && ok "reports the mounted one as in use" \
  || no "reports the mounted one as in use"
for f in "$home/.claude/loop.md" "$proj/.bashrc" "$proj/.claude/settings.local.json" "$proj/.git/config.lock" "$home/.claude/cowork plugins"; do
  printf '%s\n' "$out" | grep -qxF "stale    $f" && ok "stale: ${f##*/}" || no "stale: ${f##*/}"
  kept "  and it is not deleted" "$f"
done

echo "== --remove is switched off =="
out=$(run --remove); eq "exit 2" "$?" 2
printf '%s\n' "$out" | grep -q 'switched off' && ok "says that it is switched off" || no "says that it is switched off ($out)"
eq "judges nothing" "$(printf '%s\n' "$out" | grep -c '^stale ')" 0
kept "deletes nothing" "$proj/.bashrc"
out=$(run "$proj" --remove); eq "exit 2 after a root, too" "$?" 2; kept "  and deletes nothing" "$proj/.bashrc"

echo "== --under and an explicit root =="
other=$w/elsewhere; mkdir -p "$other/.claude"; mask "$other/.claude/hooks"
out=$(run); eq "an unlisted directory is not scanned" "$(printf '%s\n' "$out" | grep -c "$other")" 0
out=$(run "$other"); printf '%s\n' "$out" | grep -qxF "stale    $other/.claude/hooks" \
  && ok "an explicit root is scanned" || no "an explicit root is scanned"
out=$(run "$w/no-such-folder"); eq "a root that does not exist is refused" "$?" 2

echo "== a mask in use is never called stale, however the root is written =="
used=$other/.claude/used; mask "$used"; ln -s "$other" "$w/link"
mkdir -p "$other/deep/.git" "$other/deep/.claude"; mask "$other/deep/.claude/used"
printf '37 25 0:5 / %s rw - tmpfs tmpfs rw\n' "$used" "$other/deep/.claude/used" > "$proc/4242/mountinfo"
# in_use NAME FILE OUTPUT -- listed as in use by its real path, and no line calls a file of its name stale
in_use() {
  if printf '%s\n' "$3" | grep -qxF "in use   $2" && ! printf '%s\n' "$3" | grep -q "^stale .*/${2##*/}\$"; then ok "$1"
  else no "$1 ($3)"; fi
}
in_use "the root is ." "$used" "$(cd "$other" && run .)"
in_use "the root ends in a slash" "$used" "$(run "$other/")"
in_use "the root is a link" "$used" "$(run "$w/link")"
in_use "--under is a link" "$other/deep/.claude/used" "$(run --under "$w/link")"
in_use "--under is relative" "$other/deep/.claude/used" "$(cd "$w" && run --under elsewhere)"
in_use "the root starts with two slashes" "$used" "$(run "/$other")"
in_use "the root is . in such a folder" "$used" "$(cd "/$other" && run .)"
in_use "--under starts with two slashes" "$other/deep/.claude/used" "$(run --under "/$other")"
in_use "the root has .. and doubled slashes inside" "$used" "$(run "$w//elsewhere/./deep/../")"
mask "$home/.claude/ide2"; printf '38 25 0:5 / %s rw - tmpfs tmpfs rw\n' "$home/.claude/ide" "$home/.claude/ide2" >> "$proc/4242/mountinfo"
in_use "HOME starts with two slashes" "$home/.claude/ide2" "$(HOME=/$home CLAUDE_MASK_SWEEP_PROC=$proc sh "$TOOL" 2>&1)"
mkdir "$w/link
z"; in_use "a line break in the root's name, whose first line is a link" "$used" "$(run "$w/link
z")"
odd="$other/b\\s	t"; mkdir -p "$odd/.claude"; mask "$odd/.claude/used"
printf '39 25 0:5 / %s rw - tmpfs tmpfs rw\n' "$other/b\\134s\\011t/.claude/used" >> "$proc/4242/mountinfo"
in_use "the folder's name holds a backslash and a tab" "$odd/.claude/used" "$(run "$odd")"

echo "== a mask that a command mounts during the sweep is in use =="
late=$other/.claude/late; mask "$late"; mkdir "$w/bin"
cat > "$w/bin/find" <<SHIM
#!/bin/sh
printf '37 25 0:5 / %s rw - tmpfs tmpfs rw\\n' "$late" > "$proc/4242/mountinfo"
exec $(command -v find) "\$@"
SHIM
chmod +x "$w/bin/find"
in_use "the mounts are read after the files are listed" "$late" "$(PATH=$w/bin:$PATH run "$other")"

echo "== a look at the mounts that fails judges nothing =="
mkdir "$w/bin2"
failed() {  # failed NAME STATUS OUTPUT
  eq "exit 2 when $1" "$2" 2; eq "  and it calls nothing stale" "$(printf '%s\n' "$3" | grep -c '^stale ')" 0
}
cat > "$w/bin2/sort" <<SHIM
#!/bin/sh
# Only the look at the mounts fails: its input has the mount on /.
$(command -v sort) "\$@" > "$w/sorted"; cat "$w/sorted"
! grep -qxF / "$w/sorted"
SHIM
chmod +x "$w/bin2/sort"; : > "$proc/4242/mountinfo"
out=$(PATH=$w/bin2:$PATH run "$other"); failed "sort fails" "$?" "$out"
printf '#!/bin/sh\necho /; exit 2\n' > "$w/bin2/awk"; chmod +x "$w/bin2/awk"; rm "$w/bin2/sort"
out=$(PATH=$w/bin2:$PATH run "$other"); failed "awk reads only a part" "$?" "$out"
mv "$proc/1/mountinfo" "$w/pid1-mounts"
out=$(run "$other"); failed "no mount is seen at all" "$?" "$out"
mv "$w/pid1-mounts" "$proc/1/mountinfo"

echo "== refuses where it cannot see every process =="
printf '36 25 0:5 / %s rw - tmpfs tmpfs rw\n' /elsewhere > "$proc/4242/mountinfo"
refuses() {
  out=$(run "$other"); rc=$?
  failed "$1" "$rc" "$out"
}
echo bwrap > "$proc/1/comm"; refuses "process 1 is bwrap"
: > "$proc/1/comm"; refuses "process 1 has no name"
rm "$proc/1/comm"; refuses "process 1 can't be read"
echo systemd > "$proc/1/comm"
ln -sfn 'pid:[4026533514]' "$proc/self/ns/pid"; refuses "it is in another process namespace"
rm "$proc/self/ns/pid"; refuses "its own process namespace can't be read"
ln -s 'pid:[4026531836]' "$proc/self/ns/pid"
out=$(run "$other"); printf '%s\n' "$out" | grep -qxF "stale    $late" \
  && ok "control: it calls that mask stale once it sees them all" || no "control: it calls that mask stale ($out)"

echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
