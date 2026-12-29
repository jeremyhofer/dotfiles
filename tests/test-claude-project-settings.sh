#!/bin/sh
# Test claude-project-settings: each fleet project's settings file, pointed at from the fleet record,
# checked against the closed rules of what may be declared, then merged into the project's
# .claude/settings.local.json by the user-level file's rule (declared keys win, arrays replace,
# every other live key kept), never clobbering a file it cannot parse.
#
# Everything is a fixture under a temp directory: a fleet record, the settings files, project
# directories and their live files. The fleet-decl used is the SOURCE copy.
set -u
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
base=$(cd "$here/.." && pwd)
tool="${CPS_TOOL:-$base/${SOURCE_DIR}private_dot_local/bin/executable_claude-project-settings}"   # CPS_TOOL: a planted copy
tmp=$(mktemp -d "$_TMP/test-claude-project-settings.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
command -v jq >/dev/null 2>&1 || { echo "FAIL: jq absent"; exit 1; }
mkdir -p "$tmp/bin"; ln -s "$base/${SOURCE_DIR}private_dot_local/bin/executable_fleet-decl" "$tmp/bin/fleet-decl"
PATH="$tmp/bin:$PATH"; export PATH
fails=0
ok()  { printf '  ok    %s\n' "$1"; }
bad() { printf '  FAIL  %s\n     %s\n' "$1" "$2"; fails=$((fails+1)); }

root="$tmp/Devel"; sroot="$tmp/dotlocal"; mkdir -p "$sroot/claude/projects"
mkdir -p "$root/work/a/.claude" "$root/work/fresh" "$root/work/broken/.claude" "$root/work/greedy" "$root/work/plain/.claude"
FLEET_RECORD="$root/mani.yaml"; FLEET_DEVEL_ROOT=$root; CLAUDE_PROJECT_SETTINGS_ROOT=$sroot
# No managed settings: this machine's own (an admin-required sandbox at work) would add warnings to
# the output these cases read. The warning has its own suite, test-claude-project-settings-inert.py.
CLAUDE_PROJECT_SETTINGS_MANAGED_DIR="$tmp/no-managed-settings"
export FLEET_RECORD FLEET_DEVEL_ROOT CLAUDE_PROJECT_SETTINGS_ROOT CLAUDE_PROJECT_SETTINGS_MANAGED_DIR
cat > "$FLEET_RECORD" <<'YAML'
projects:
  a:
    path: work/a
    claudeLocalSettings: claude/projects/a.json
  fresh:
    path: work/fresh
    claudeLocalSettings: claude/projects/fresh.json
  broken:
    path: work/broken
    claudeLocalSettings: claude/projects/broken.json
  greedy:
    path: work/greedy
    claudeLocalSettings: claude/projects/greedy.json
  elsewhere:
    path: work/not-on-this-machine
    claudeLocalSettings: claude/projects/elsewhere.json
  plain:
    path: work/plain
YAML
P="$sroot/claude/projects"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/one","~/two"]}}}\n' > "$P/a.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/three"],"denyWrite":["~/three/.git/hooks"]},"excludedCommands":["ssh *"]}}\n' > "$P/fresh.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/x"]}}}\n' > "$P/broken.json"
printf '{"permissions":{"allow":["Bash(rm:*)"]}}\n' > "$P/greedy.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/y"]}}}\n' > "$P/elsewhere.json"
cat > "$root/work/a/.claude/settings.local.json" <<'JSON'
{
  "permissions": { "allow": ["Bash(ls:*)"] },
  "sandbox": { "filesystem": { "allowWrite": ["~/old", "~/one"] } },
  "outputStyle": "kept"
}
JSON
printf '{ not json' > "$root/work/broken/.claude/settings.local.json"
printf '{"untouched": true}\n' > "$root/work/plain/.claude/settings.local.json"
cp "$root/work/plain/.claude/settings.local.json" "$tmp/plain.before"

echo "== validate: what may be declared"
v() {  # <name> <json> <expected substring, or "" for valid>
  printf '%s\n' "$2" > "$tmp/v.json"
  out=$(python3 "$tool" validate "$tmp/v.json" 2>&1); rc=$?
  if [ -z "$3" ]; then
    [ $rc = 0 ] && ok "valid: $1" || bad "valid: $1" "rc=$rc $out"
  else
    { [ $rc = 1 ] && printf '%s' "$out" | grep -q -- "$3"; } && ok "refused: $1" || bad "refused: $1" "rc=$rc $out"
  fi
}
v "an allowWrite list of home paths" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/internal/x","~/.local/share/y"]}}}' ""
v "an empty list (how entries are taken away)" '{"sandbox":{"filesystem":{"allowWrite":[]}}}' ""
v "a key outside the allowlist" '{"sandbox":{"enabled":false}}' "key sandbox.enabled may not be declared"
v "permissions in a root file" '{"permissions":{"allow":["Bash(rm:*)"]}}' "permission rules may be declared only in a directory's file"
v "allowWrite that is not a list" '{"sandbox":{"filesystem":{"allowWrite":"~/x"}}}' "must be a list"
v "a path not written ~/" '{"sandbox":{"filesystem":{"allowWrite":["/etc"]}}}' "must be written ~/"
v "a glob" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/**/x"]}}}' "glob"
v "a .. segment" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/../.ssh"]}}}' ". or .. segment"
v "the whole home directory" '{"sandbox":{"filesystem":{"allowWrite":["~/"]}}}' "whole home"
v "a protected directory" '{"sandbox":{"filesystem":{"allowWrite":["~/.ssh"]}}}' "protected"
v "under a protected directory" '{"sandbox":{"filesystem":{"allowWrite":["~/.claude/settings.json"]}}}' "protected"
v "a sibling of a protected directory is fine" '{"sandbox":{"filesystem":{"allowWrite":["~/.sshfoo"]}}}' ""
v "the GPG home" '{"sandbox":{"filesystem":{"allowWrite":["~/.gnupg"]}}}' "protected"
v "under the GPG home" '{"sandbox":{"filesystem":{"allowWrite":["~/.gnupg/private-keys"]}}}' "protected"
v "Claude's own directory" '{"sandbox":{"filesystem":{"allowWrite":["~/.claude"]}}}' "protected"
for c in '*' '?' '[' ']' '{' '}'; do
  v "the glob character $c" "$(printf '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/a%sb"]}}}' "$c")" "glob"
done
v "a . segment" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/./x"]}}}' ". or .. segment"
v "a trailing . segment" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/x/."]}}}' ". or .. segment"
v "a trailing .. segment" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/x/.."]}}}' ". or .. segment"
v "a name that only starts with a dot is fine" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/.x/..y/z.."]}}}' ""
v "a doubled slash" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel//x"]}}}' "doubled slash"
v "an allowWrite entry that is not a string" '{"sandbox":{"filesystem":{"allowWrite":[5]}}}' "is not a path"
# denyWrite only narrows: the path-shape rules hold, the widening guards (home, protected, write roots) do not.
v "denyWrite closing a granted .git's hooks and config" '{"sandbox":{"filesystem":{"allowWrite":["~/Devel/x/.git"],"denyWrite":["~/Devel/x/.git/hooks","~/Devel/x/.git/config"]}}}' ""
v "denyWrite of an absolute path outside every write root" '{"sandbox":{"filesystem":{"denyWrite":["/srv/share/x"]}}}' ""
v "denyWrite of a protected directory (it narrows)" '{"sandbox":{"filesystem":{"denyWrite":["~/.ssh"]}}}' ""
v "an empty denyWrite" '{"sandbox":{"filesystem":{"denyWrite":[]}}}' ""
v "denyWrite that is not a list" '{"sandbox":{"filesystem":{"denyWrite":"~/x"}}}' "denyWrite must be a list"
v "a denyWrite entry that is not a string" '{"sandbox":{"filesystem":{"denyWrite":[5]}}}' "denyWrite entry 5 is not a path"
v "a denyWrite glob" '{"sandbox":{"filesystem":{"denyWrite":["~/Devel/x/.git/**"]}}}' "denyWrite entry ~/Devel/x/.git/.* contains a glob character"
v "a denyWrite .. segment" '{"sandbox":{"filesystem":{"denyWrite":["~/Devel/../x"]}}}' "denyWrite entry ~/Devel/../x contains a . or .. segment"
v "a denyWrite doubled slash" '{"sandbox":{"filesystem":{"denyWrite":["~/Devel//x"]}}}' "denyWrite entry ~/Devel//x contains a doubled slash"
v "a relative denyWrite" '{"sandbox":{"filesystem":{"denyWrite":["Devel/x/.git/hooks"]}}}' "must be written ~/... or as an absolute path"
v "a ./ denyWrite" '{"sandbox":{"filesystem":{"denyWrite":["./.git/hooks"]}}}' ". or .. segment"
v "one bad denyWrite entry among good ones" '{"sandbox":{"filesystem":{"denyWrite":["~/a","b","~/c"]}}}' "denyWrite entry b must be written"
for c in sh bash zsh dash fish ksh env sudo doas su exec eval command xargs nohup timeout nice python python3 node perl ruby npx uv uvx; do
  v "an excluded $c" "$(printf '{"sandbox":{"excludedCommands":["%s *"]}}' "$c")" "shell, interpreter or wrapper"
done
v "an excluded command that only contains a wrapper's name" '{"sandbox":{"excludedCommands":["envsubst *","bashful *"]}}' ""
v "excludedCommands of the form <command> *" '{"sandbox":{"excludedCommands":["ssh *","mytool *"]}}' ""
v "excludedCommands beside allowWrite" '{"sandbox":{"excludedCommands":["ssh *"],"filesystem":{"allowWrite":["~/x"]}}}' ""
v "excludedCommands that is not a list" '{"sandbox":{"excludedCommands":"ssh *"}}' "must be a list"
v "an excludedCommands entry with no star" '{"sandbox":{"excludedCommands":["ssh"]}}' "one command name followed by"
v "an excludedCommands entry with arguments" '{"sandbox":{"excludedCommands":["git push *"]}}' "one command name followed by"
v "an excludedCommands entry that is a path" '{"sandbox":{"excludedCommands":["/usr/bin/ssh *"]}}' "one command name followed by"
v "an excluded shell" '{"sandbox":{"excludedCommands":["bash *"]}}' "shell, interpreter or wrapper"
v "an excluded wrapper" '{"sandbox":{"excludedCommands":["env *"]}}' "shell, interpreter or wrapper"
v "a sandbox key beside excludedCommands" '{"sandbox":{"excludedCommands":["ssh *"],"network":{"allowAllUnixSockets":true}}}' "key sandbox.network may not be declared"
v "a non-object file" '["~/x"]' "not a JSON object"
v "unparseable JSON" '{ nope' "not valid JSON"

echo "== validate --seat: a directory's file may also hold permission rules"
vs() {  # <name> <json> <expected substring, or "" for valid>: validate as a directory's file
  printf '%s\n' "$2" > "$tmp/v.json"
  out=$(python3 "$tool" validate --seat "$tmp/v.json" 2>&1); rc=$?
  if [ -z "$3" ]; then
    [ $rc = 0 ] && ok "seat valid: $1" || bad "seat valid: $1" "rc=$rc $out"
  else
    { [ $rc = 1 ] && printf '%s' "$out" | grep -qF -- "$3"; } && ok "seat refused: $1" || bad "seat refused: $1" "rc=$rc $out"
  fi
}
vs "allow, ask and deny rules" '{"permissions":{"allow":["Bash(make:*)","Read(~/Devel/**)"],"ask":["Bash(git push:*)"],"deny":["WebFetch"]}}' ""
vs "denyWrite in a directory's file" '{"sandbox":{"filesystem":{"denyWrite":["~/Devel/x/.git/hooks"]}}}' ""
vs "permission rules beside sandbox keys" '{"permissions":{"allow":["Bash(make:*)"]},"sandbox":{"filesystem":{"allowWrite":["~/x"]}}}' ""
vs "a whole tool in ask or deny (they only narrow)" '{"permissions":{"ask":["Bash"],"deny":["Edit(*)"]}}' ""
vs "a sibling of a protected directory" '{"permissions":{"allow":["Edit(~/.sshfoo/**)"]}}' ""
vs "a bare whole-tool allow" '{"permissions":{"allow":["Bash"]}}' "permissions.allow entry Bash allows a whole tool"
vs "a bare MCP tool allow" '{"permissions":{"allow":["mcp__srv__run"]}}' "allows a whole tool"
vs "an allow of Bash(*)" '{"permissions":{"allow":["Bash(*)"]}}' "allows a whole tool"
vs "an allow of Bash(:*)" '{"permissions":{"allow":["Bash( :* )"]}}' "allows a whole tool"
vs "an allow of Edit()" '{"permissions":{"allow":["Edit()"]}}' "allows a whole tool"
vs "an allow naming ~/.ssh" '{"permissions":{"allow":["Read(~/.ssh/**)"]}}' "names a protected directory"
vs "an allow naming the absolute ~/.claude" "{\"permissions\":{\"allow\":[\"Edit($HOME/.claude/settings.json)\"]}}" "names a protected directory"
vs "an allow naming ~/.gnupg" '{"permissions":{"allow":["Read(~/.gnupg/**)"]}}' "names a protected directory"
vs "an allow naming the absolute ~/.gnupg" "{\"permissions\":{\"allow\":[\"Read($HOME/.gnupg/pubring.kbx)\"]}}" "names a protected directory"
vs "an allow naming the absolute ~/.ssh" "{\"permissions\":{\"allow\":[\"Edit($HOME/.ssh/config)\"]}}" "names a protected directory"
vs "an allow naming ~/.claude" '{"permissions":{"allow":["Edit(~/.claude/settings.json)"]}}' "names a protected directory"
vs "an ask or deny naming a protected directory only narrows" '{"permissions":{"ask":["Read(~/.ssh/**)"],"deny":["Edit(~/.gnupg/**)"]}}' ""
vs "a rules list that is not a list" '{"permissions":{"allow":"Bash(make:*)"}}' "permissions.allow must be a list"
vs "an empty rule" '{"permissions":{"deny":[" "]}}' "is not a rule"
vs "a rule that is not a string" '{"permissions":{"ask":[1]}}' "is not a rule"
vs "another permissions key" '{"permissions":{"defaultMode":"bypassPermissions"}}' "key permissions.defaultMode may not be declared"
vs "a key outside the allowlist, as for the root" '{"sandbox":{"enabled":false}}' "key sandbox.enabled may not be declared"
out=$(python3 "$tool" validate --seat 2>&1); rc=$?
[ $rc = 2 ] && ok "validate --seat with no file is a usage error" || bad "validate --seat alone" "rc=$rc $out"

echo "== validate: write roots outside the home directory, declared by the private layer"
mkdir -p "$tmp/share/music"
shareroot="$tmp/share/music"
aw() { printf '{"sandbox":{"filesystem":{"allowWrite":["%s"]}}}' "$1"; }
v "an absolute path with no roots file" "$(aw "$shareroot/sheets")" "must be written ~/"
printf '# where a project may write outside the home directory\n\n%s/\n' "$shareroot" > "$sroot/claude/write-roots"
v "a declared root itself" "$(aw "$shareroot")" ""
v "a path under a declared root" "$(aw "$shareroot/sheets/2026")" ""
v "a sibling sharing the root's prefix" "$(aw "${shareroot}x")" "must be written ~/"
v "a parent of a declared root" "$(aw "$tmp/share")" "must be written ~/"
v "a .. segment under a declared root" "$(aw "$shareroot/../secret")" ". or .. segment"
v "a glob under a declared root" "$(aw "$shareroot/*")" "glob"
v "home paths still valid beside a roots file" '{"sandbox":{"filesystem":{"allowWrite":["~/x"]}}}' ""
badroot() {  # <name> <root line>: the roots file is refused, failing even a valid declaration
  printf '%s\n' "$2" > "$sroot/claude/write-roots"
  printf '{"sandbox":{"filesystem":{"allowWrite":["~/x"]}}}\n' > "$tmp/v.json"
  out=$(python3 "$tool" validate "$tmp/v.json" 2>&1); rc=$?
  { [ $rc = 1 ] && printf '%s' "$out" | grep -q -- "write-roots"; } && ok "refused root: $1" || bad "refused root: $1" "rc=$rc $out"
}
badroot "the filesystem root" "/"
badroot "the home directory" "$HOME"
badroot "a parent of the home directory" "$(dirname "$HOME")"
badroot "a relative path" "share/music"
badroot "a protected directory" "$HOME/.ssh/keys"
badroot "the GPG home" "$HOME/.gnupg/keys"
badroot "Claude's own directory" "$HOME/.claude/projects"
badroot "a .. segment" "$shareroot/../x"
badroot "a glob" "$shareroot/*"
rm -f "$sroot/claude/write-roots"

out=$(python3 "$tool" validate 2>&1); rc=$?
{ [ $rc = 1 ] && printf '%s' "$out" | grep -q 'greedy: key permissions'; } \
  && ok "validate with no file checks every declared project's file" || bad "validate all" "rc=$rc $out"

echo "== check and apply"
# This case runs the tool as `sh <file>`: it is the line-2 shell launcher's coverage. Every other case
# runs it with python3, one process launch where `sh <file>` is two.
sh "$tool" check > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -q 'a:' "$tmp/out"; } && ok "check before apply: drift reported, exit 1" || bad "check before apply" "rc=$rc $(cat "$tmp/out")"
[ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/a/.claude/settings.local.json")" = '["~/old","~/one"]' ] \
  && ok "check writes nothing" || bad "check wrote" "$(cat "$root/work/a/.claude/settings.local.json")"

python3 "$tool" apply > "$tmp/out" 2>&1; rc=$?
a="$root/work/a/.claude/settings.local.json"
[ "$(jq -c .sandbox.filesystem.allowWrite "$a")" = '["~/one","~/two"]' ] \
  && ok "a declared array REPLACES the live one: an undeclared entry is removed" || bad "array replace" "$(cat "$a")"
{ [ "$(jq -c .permissions.allow "$a")" = '["Bash(ls:*)"]' ] && [ "$(jq -r .outputStyle "$a")" = kept ]; } \
  && ok "undeclared live keys, the app's permissions.allow among them, are kept" || bad "live keys kept" "$(cat "$a")"
[ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/fresh/.claude/settings.local.json" 2>/dev/null)" = '["~/three"]' ] \
  && ok "a project with no .claude/ gets the directory and the file" || bad "fresh project" "$(ls -la "$root/work/fresh")"
[ "$(jq -c .sandbox.filesystem.denyWrite "$root/work/fresh/.claude/settings.local.json" 2>/dev/null)" = '["~/three/.git/hooks"]' ] \
  && ok "a declared denyWrite is written beside allowWrite" || bad "denyWrite written" "$(cat "$root/work/fresh/.claude/settings.local.json" 2>/dev/null)"
[ "$(jq -c .sandbox.excludedCommands "$root/work/fresh/.claude/settings.local.json" 2>/dev/null)" = '["ssh *"]' ] \
  && ok "a declared excludedCommands is written beside allowWrite" || bad "excludedCommands written" "$(cat "$root/work/fresh/.claude/settings.local.json" 2>/dev/null)"
{ [ "$(cat "$root/work/broken/.claude/settings.local.json")" = '{ not json' ] && grep -q 'broken' "$tmp/out"; } \
  && ok "an unparseable live file is left alone and named" || bad "broken left alone" "$(cat "$tmp/out")"
{ [ ! -e "$root/work/greedy/.claude/settings.local.json" ] && grep -q 'greedy: not written' "$tmp/out"; } \
  && ok "a file that fails validation is not written" || bad "invalid not written" "$(cat "$tmp/out")"
{ grep -q 'elsewhere' "$tmp/out" && [ ! -e "$root/work/not-on-this-machine" ]; } \
  && ok "a project not on this machine is skipped, not created" || bad "elsewhere skipped" "$(cat "$tmp/out")"
cmp -s "$tmp/plain.before" "$root/work/plain/.claude/settings.local.json" \
  && ok "a project that declares nothing is not touched" || bad "plain touched" "$(cat "$root/work/plain/.claude/settings.local.json")"
[ $rc = 1 ] && ok "apply exits 1 when a project could not be written" || bad "apply rc" "rc=$rc"

python3 "$tool" check a > "$tmp/out" 2>&1; rc=$?
[ $rc = 0 ] && ok "check after apply, one project: current, exit 0" || bad "check after apply" "rc=$rc $(cat "$tmp/out")"
before=$(cat "$a"); python3 "$tool" apply a >/dev/null 2>&1
[ "$(cat "$a")" = "$before" ] && ok "a second apply changes nothing" || bad "idempotent" "$(cat "$a")"

printf '  nofile:\n    path: work/a\n    claudeLocalSettings: claude/projects/missing.json\n' >> "$FLEET_RECORD"
python3 "$tool" apply nofile > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -q 'does not exist' "$tmp/out"; } && ok "a pointer to a missing file is reported, exit 1" || bad "missing file" "rc=$rc $(cat "$tmp/out")"

FLEET_RECORD="$tmp/nope.yaml" python3 "$tool" apply > "$tmp/out" 2>&1; rc=$?
[ $rc = 2 ] && ok "an unreadable record is exit 2, nothing written" || bad "unreadable record" "rc=$rc $(cat "$tmp/out")"

echo "== directories inside a repository: claudeDirSettings"
# A session started in a subdirectory reads .claude/settings.json from that directory only, so each
# declared directory gets its own complete <dir>/.claude/settings.json; the repository root keeps
# claudeLocalSettings and settings.local.json.
rec2="$root/mani-dirs.yaml"
cat > "$rec2" <<'YAML'
projects:
  multi:
    path: work/multi
    claudeLocalSettings: claude/projects/multi.json
    claudeDirSettings:
      seats/one: claude/projects/multi-one.json
      seats/two/: claude/projects/multi-two.json
  dirsonly:
    path: work/dirsonly
    claudeDirSettings:
      sub: claude/projects/dirsonly-sub.json
  badshape:
    path: work/dirsonly
    claudeDirSettings: claude/projects/ok.json
  escapes:
    path: work/escapes
    claudeDirSettings:
      ../outside: claude/projects/ok.json
      /abs: claude/projects/ok.json
      .: claude/projects/ok.json
      a/../b: claude/projects/ok.json
      a//b: claude/projects/ok.json
      linked: claude/projects/ok.json
      linkedclaude: claude/projects/ok.json
      tracked: claude/projects/ok.json
      absent: claude/projects/ok.json
      greedy: claude/projects/greedy-seat.json
YAML
printf '{"sandbox":{"filesystem":{"allowWrite":["~/root"]}}}\n' > "$P/multi.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/s1","~/shared"]}}}\n' > "$P/multi-one.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/s2","~/shared"]}}}\n' > "$P/multi-two.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/sub"]}}}\n' > "$P/dirsonly-sub.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/ok"]}}}\n' > "$P/ok.json"
printf '{"permissions":{"allow":["Bash"]}}\n' > "$P/greedy-seat.json"
mkdir -p "$root/work/multi/seats/one/.claude" "$root/work/multi/seats/two" "$root/work/dirsonly/sub" \
         "$root/work/escapes/a/b" "$root/work/escapes/tracked/.claude" "$root/work/escapes/greedy" "$tmp/outside"
ln -s "$tmp/outside" "$root/work/escapes/linked"
mkdir -p "$root/work/escapes/linkedclaude" "$tmp/outside2"; ln -s "$tmp/outside2" "$root/work/escapes/linkedclaude/.claude"
cat > "$root/work/multi/seats/one/.claude/settings.json" <<'JSON'
{ "sandbox": { "filesystem": { "allowWrite": ["~/old"] } }, "model": "kept" }
JSON
printf '{"committed": true}\n' > "$root/work/escapes/tracked/.claude/settings.json"
git -C "$root/work/escapes" init -q && git -C "$root/work/escapes" add tracked/.claude/settings.json \
  || { echo "FAIL: git fixture"; exit 1; }
cp "$root/work/escapes/tracked/.claude/settings.json" "$tmp/tracked.before"

FLEET_RECORD=$rec2 python3 "$tool" check > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -q 'multi:seats/one: .*differs' "$tmp/out"; } \
  && ok "check reports a directory's drift under <project>:<dir>" || bad "dir check drift" "rc=$rc $(cat "$tmp/out")"
[ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/multi/seats/one/.claude/settings.json")" = '["~/old"]' ] \
  && ok "check writes no directory file" || bad "dir check wrote" "$(cat "$root/work/multi/seats/one/.claude/settings.json")"

FLEET_RECORD=$rec2 python3 "$tool" apply > "$tmp/out" 2>&1; rc=$?
one="$root/work/multi/seats/one/.claude/settings.json"
[ "$(jq -c .sandbox.filesystem.allowWrite "$one" 2>/dev/null)" = '["~/s1","~/shared"]' ] \
  && ok "a directory's declaration is written to <dir>/.claude/settings.json, its array replacing the live one" || bad "dir written" "$(cat "$one")"
[ "$(jq -r .model "$one" 2>/dev/null)" = kept ] && ok "an undeclared key in a directory's live file is kept" || bad "dir live key" "$(cat "$one")"
[ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/multi/seats/two/.claude/settings.json" 2>/dev/null)" = '["~/s2","~/shared"]' ] \
  && ok "each directory gets only its own declaration (a trailing slash in the key is the same directory)" || bad "dir two" "$(cat "$tmp/out")"
{ [ ! -e "$root/work/multi/seats/one/.claude/settings.local.json" ] && [ ! -e "$root/work/multi/seats/two/.claude/settings.local.json" ]; } \
  && ok "no settings.local.json is written in a directory" || bad "dir local file" "$(ls -a "$root/work/multi/seats/one/.claude")"
{ [ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/multi/.claude/settings.local.json" 2>/dev/null)" = '["~/root"]' ] \
  && [ ! -e "$root/work/multi/.claude/settings.json" ]; } \
  && ok "the repository root still gets claudeLocalSettings in settings.local.json, and no settings.json" || bad "root beside dirs" "$(ls -a "$root/work/multi/.claude" 2>&1)"
[ "$(jq -c .sandbox.filesystem.allowWrite "$root/work/dirsonly/sub/.claude/settings.json" 2>/dev/null)" = '["~/sub"]' ] \
  && ok "a project that declares only claudeDirSettings is written" || bad "dirs only" "$(cat "$tmp/out")"
refused() {  # <name> <dir key> <expected substring>
  grep -F -- "escapes:$2: " "$tmp/out" | grep -q -- "$3" && ok "refused directory: $1" || bad "refused directory: $1" "$(cat "$tmp/out")"
}
grep -q 'badshape: claudeDirSettings must be a map' "$tmp/out" \
  && ok "a claudeDirSettings that is not a map is reported, not ignored" || bad "dir badshape" "$(cat "$tmp/out")"
refused "a .. path out of the repository" "../outside" "relative path inside the repository"
refused "an absolute path" "/abs" "relative path inside the repository"
refused "the root itself, which is claudeLocalSettings" "." "claudeLocalSettings"
refused "a .. segment" "a/../b" "relative path inside the repository"
refused "a doubled slash" "a//b" "relative path inside the repository"
refused "a symlink out of the repository" "linked" "outside the repository"
refused "a .claude that is a symlink" "linkedclaude" "is a symlink"
refused "a file git tracks" "tracked" "tracked by git"
refused "a declaration that fails validation" "greedy" "not written"
{ [ ! -e "$root/work/outside" ] && [ ! -e "$tmp/outside/.claude" ] && [ -z "$(ls -A "$tmp/outside2")" ] && [ ! -e "$root/work/escapes/.claude" ]; } \
  && ok "nothing is written outside the repository or at its root" || bad "escape wrote" "$(ls -a "$tmp/outside" "$root/work" 2>&1)"
cmp -s "$tmp/tracked.before" "$root/work/escapes/tracked/.claude/settings.json" \
  && ok "a tracked settings.json is left unchanged" || bad "tracked changed" "$(cat "$root/work/escapes/tracked/.claude/settings.json")"
{ grep -q 'escapes:absent: .*not on this machine; skipped' "$tmp/out" && [ ! -e "$root/work/escapes/absent" ]; } \
  && ok "a declared directory that does not exist is skipped, not created" || bad "absent dir" "$(cat "$tmp/out")"
[ $rc = 1 ] && ok "apply exits 1 when a directory could not be written" || bad "dir apply rc" "rc=$rc"

FLEET_RECORD=$rec2 python3 "$tool" check multi > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 0 ] && grep -q 'multi:seats/one: current' "$tmp/out"; } \
  && ok "check <project> after apply covers its directories: current, exit 0" || bad "dir check after" "rc=$rc $(cat "$tmp/out")"
before=$(cat "$one"); FLEET_RECORD=$rec2 python3 "$tool" apply multi >/dev/null 2>&1
[ "$(cat "$one")" = "$before" ] && ok "a second apply changes no directory file" || bad "dir idempotent" "$(cat "$one")"
out=$(FLEET_RECORD=$rec2 python3 "$tool" validate 2>&1); rc=$?
{ [ $rc = 1 ] && printf '%s' "$out" | grep -q 'escapes:greedy: permissions.allow entry Bash allows a whole tool'; } \
  && ok "validate with no file checks every directory's file too, by the directory rules (a bare Bash allow is refused)" \
  || bad "dir validate all" "rc=$rc $out"

echo "== the root's settings.local.json, shared by every session in a repository with directories"
# Claude Code reads and writes the root's .claude/settings.local.json for every session in the
# repository, so an approval one session saves there applies to all of them. In a project that
# declares claudeDirSettings, `check` reports each permission rule found there as drift.
rec3="$root/mani-shared.yaml"
cat > "$rec3" <<'YAML'
projects:
  seated:
    path: work/seated
    claudeLocalSettings: claude/projects/seated.json
    claudeDirSettings:
      seats/s1: claude/projects/seated-s1.json
  seatsonly:
    path: work/seatsonly
    claudeDirSettings:
      seats/s1: claude/projects/seated-s1.json
  solo:
    path: work/solo
    claudeLocalSettings: claude/projects/seated.json
YAML
printf '{"sandbox":{"filesystem":{"allowWrite":["~/r"]}}}\n' > "$P/seated.json"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/s1"]}}}\n' > "$P/seated-s1.json"
for d in seated seatsonly solo; do mkdir -p "$root/work/$d/seats/s1"; done
FLEET_RECORD=$rec3 python3 "$tool" apply > "$tmp/out" 2>&1 || bad "shared: fixture apply" "$(cat "$tmp/out")"
grant() {  # <project>: an approval saved by a session, as Claude Code writes it
  mkdir -p "$root/work/$1/.claude"; f="$root/work/$1/.claude/settings.local.json"
  [ -s "$f" ] || printf '{}\n' > "$f"
  jq '.permissions.allow = ["Bash(make:*)"] | .permissions.ask = ["Bash(git push:*)"] | .permissions.deny = []' "$f" > "$f.new" && mv "$f.new" "$f"
}
grant seated; grant seatsonly; grant solo
cp "$root/work/seated/.claude/settings.local.json" "$tmp/seated.before"

FLEET_RECORD=$rec3 python3 "$tool" check seated > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -F 'seated: ' "$tmp/out" | grep -F 'permissions.allow' | grep -qF 'Bash(make:*)' \
  && grep -F 'seated: ' "$tmp/out" | grep -F 'permissions.ask' | grep -qF 'Bash(git push:*)'; } \
  && ok "a permission rule in the shared root file of a project with directories is reported, exit 1" \
  || bad "shared: rule reported" "rc=$rc $(cat "$tmp/out")"
{ grep -qF "declare one a seat needs in that seat's own claudeDirSettings file" "$tmp/out" && grep -qF 'remove each' "$tmp/out"; } \
  && ok "the report says what to do: declare it for the seat, or remove it" || bad "shared: what to do" "$(cat "$tmp/out")"
cmp -s "$tmp/seated.before" "$root/work/seated/.claude/settings.local.json" \
  && ok "check leaves the shared root file as it is" || bad "shared: check wrote" "$(cat "$root/work/seated/.claude/settings.local.json")"
FLEET_RECORD=$rec3 python3 "$tool" check seatsonly > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -F 'seatsonly: ' "$tmp/out" | grep -qF 'Bash(make:*)'; } \
  && ok "a project with directories and no root declaration: its root file's rules are reported too" \
  || bad "shared: dirs only" "rc=$rc $(cat "$tmp/out")"
FLEET_RECORD=$rec3 python3 "$tool" check solo > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 0 ] && ! grep -qF 'Bash(make:*)' "$tmp/out"; } \
  && ok "the same rule in a project without directories is not reported, exit 0" \
  || bad "shared: no directories" "rc=$rc $(cat "$tmp/out")"
FLEET_RECORD=$rec3 python3 "$tool" apply seated > "$tmp/out" 2>&1
[ "$(jq -c .permissions.allow "$root/work/seated/.claude/settings.local.json")" = '["Bash(make:*)"]' ] \
  && ok "apply removes no rule from the shared root file" || bad "shared: apply pruned" "$(cat "$root/work/seated/.claude/settings.local.json")"

f="$root/work/seated/.claude/settings.local.json"; jq 'del(.permissions)' "$f" > "$f.new" && mv "$f.new" "$f"
printf '{"permissions":{"allow":["Bash(x:*)"]}}\n' > "$root/work/seated/seats/s1/.claude/settings.local.json"
FLEET_RECORD=$rec3 python3 "$tool" check seated > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -F 'seated:seats/s1: ' "$tmp/out" | grep -qF 'settings.local.json'; } \
  && ok "a leftover settings.local.json in a declared directory is reported, exit 1" \
  || bad "shared: leftover directory file" "rc=$rc $(cat "$tmp/out")"
rm -f "$root/work/seated/seats/s1/.claude/settings.local.json"
FLEET_RECORD=$rec3 python3 "$tool" check seated > "$tmp/out" 2>&1; rc=$?
[ $rc = 0 ] && ok "once resolved, check is clean, exit 0" || bad "shared: resolved" "rc=$rc $(cat "$tmp/out")"

echo "== what is written, byte for byte"
# The file a merge leaves is what `jq .` prints: two-space indent, `{}` and `[]` for empty ones, the keys of
# the live file in their order and the declared ones after them, non-ASCII text raw, control characters
# escaped, and one newline at the end. Mode 0600, as mktemp makes it.
rec5="$root/mani-exact.yaml"
printf 'projects:\n  exact:\n    path: work/exact\n    claudeLocalSettings: claude/projects/exact.json\n' > "$rec5"
printf '{"sandbox":{"filesystem":{"allowWrite":["~/a","~/b"]},"excludedCommands":["ssh *"]}}\n' > "$P/exact.json"
mkdir -p "$root/work/exact/.claude"
printf '%s' '{"keep":{"nested":[1,{"x":null}],"e":{},"l":[]},"s":"a\tb\u0001\"\\\u00e9","t":true,"n":0}' > "$root/work/exact/.claude/settings.local.json"
FLEET_RECORD=$rec5 python3 "$tool" apply exact > "$tmp/out" 2>&1; rc=$?
{
  printf '{\n  "keep": {\n    "nested": [\n      1,\n      {\n        "x": null\n      }\n    ],\n    "e": {},\n    "l": []\n  },\n'
  printf '  "s": "a\\tb\\u0001\\"\\\\\303\251",\n  "t": true,\n  "n": 0,\n'
  printf '  "sandbox": {\n    "filesystem": {\n      "allowWrite": [\n        "~/a",\n        "~/b"\n      ]\n    },\n    "excludedCommands": [\n      "ssh *"\n    ]\n  }\n}\n'
} > "$tmp/exact.expected"
{ [ $rc = 0 ] && cmp -s "$tmp/exact.expected" "$root/work/exact/.claude/settings.local.json"; } \
  && ok "the written file is exactly what jq prints for the merge" || bad "exact bytes" "rc=$rc $(cat "$root/work/exact/.claude/settings.local.json")"
[ -n "$(find "$root/work/exact/.claude/settings.local.json" -perm 600 -print 2>/dev/null)" ] \
  && ok "the written file has mode 0600" || bad "written mode" "$(ls -l "$root/work/exact/.claude/settings.local.json")"
FLEET_RECORD=$rec5 python3 "$tool" check exact > "$tmp/out" 2>&1; rc=$?
[ $rc = 0 ] && ok "check on the written file: current, exit 0" || bad "exact check" "rc=$rc $(cat "$tmp/out")"
ls -a "$root/work/exact/.claude" | grep -q '^\.settings' && bad "temporary file left" "$(ls -a "$root/work/exact/.claude")" || ok "no temporary file is left beside the written one"

echo "== a deny rule in the shared root file is drift too"
printf '{"permissions":{"deny":["WebFetch"]}}\n' > "$root/work/seatsonly/.claude/settings.local.json"
FLEET_RECORD=$rec3 python3 "$tool" check seatsonly > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -F 'seatsonly: ' "$tmp/out" | grep -F 'permissions.deny' | grep -qF 'WebFetch'; } \
  && ok "a deny rule is reported like an allow or an ask" || bad "shared: deny" "rc=$rc $(cat "$tmp/out")"

echo "== permission rules declared for a seat (claudeDirSettings), and only there"
rec4="$root/mani-perms.yaml"
cat > "$rec4" <<'YAML'
projects:
  permseat:
    path: work/permseat
    claudeLocalSettings: claude/projects/permroot.json
    claudeDirSettings:
      seats/s1: claude/projects/permseat-s1.json
YAML
printf '{"sandbox":{"filesystem":{"allowWrite":["~/r"]}}}\n' > "$P/permroot.json"
printf '{"permissions":{"allow":["Bash(make:*)"],"deny":["Bash(git push:*)"]},"sandbox":{"filesystem":{"allowWrite":["~/s1"]}}}\n' > "$P/permseat-s1.json"
mkdir -p "$root/work/permseat/seats/s1"
FLEET_RECORD=$rec4 python3 "$tool" apply permseat > "$tmp/out" 2>&1; rc=$?
s1="$root/work/permseat/seats/s1/.claude/settings.json"
{ [ $rc = 0 ] && [ "$(jq -c .permissions "$s1" 2>/dev/null)" = '{"allow":["Bash(make:*)"],"deny":["Bash(git push:*)"]}' ]; } \
  && ok "a seat's declared permission rules are written into its settings.json" || bad "perm seat apply" "rc=$rc $(cat "$tmp/out") $(cat "$s1" 2>&1)"
[ "$(jq -c '.permissions // null' "$root/work/permseat/.claude/settings.local.json" 2>/dev/null)" = null ] \
  && ok "...and none reach the shared root file" || bad "perm seat root" "$(cat "$root/work/permseat/.claude/settings.local.json")"
FLEET_RECORD=$rec4 python3 "$tool" check permseat > "$tmp/out" 2>&1; rc=$?
[ $rc = 0 ] && ok "check after apply is clean" || bad "perm seat check" "rc=$rc $(cat "$tmp/out")"
jq '.permissions = {"allow":["Bash(make:*)"]}' "$P/permroot.json" > "$P/permroot.n" && mv "$P/permroot.n" "$P/permroot.json"
cp "$root/work/permseat/.claude/settings.local.json" "$tmp/permroot.before"
FLEET_RECORD=$rec4 python3 "$tool" apply permseat > "$tmp/out" 2>&1; rc=$?
{ [ $rc = 1 ] && grep -qF "permseat: key permissions" "$tmp/out" && grep -qF "only in a directory's file" "$tmp/out" \
  && cmp -s "$tmp/permroot.before" "$root/work/permseat/.claude/settings.local.json"; } \
  && ok "the same rule declared for the root's file is refused, and the root file is not written" \
  || bad "perm root refused" "rc=$rc $(cat "$tmp/out")"

[ "$fails" = 0 ] && { echo PASS; exit 0; }
echo "FAILED: $fails"; exit 1
