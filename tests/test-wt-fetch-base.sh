#!/bin/sh
# test-wt-fetch-base.sh -- a worktree created by worktrunk starts from a freshly fetched base.
#
# Drives the REAL worktrunk with the SHIPPED worktrunk config (home/dot_config/worktrunk/base.toml.tmpl,
# rendered by chezmoi with the default data, as a machine that has not set claudeWorktrees has it), so the
# hook wiring is tested along with the script: a fixture repository whose local branches and
# remote-tracking refs are stale, a "forge" remote and a "mirror" fallback that have both moved on,
# and `wt switch --create` run against it. Then the forge goes away, then the mirror too.
#
# Each guarantee is also run against a DELIBERATELY BROKEN copy of the script, put on PATH in place of
# the real one, and the broken copy must produce the stale or silent result: the fetch removed, the
# fallback removed, the refusal removed.
#
# Needs worktrunk (`wt`) and chezmoi; SKIPs without either. Run: sh tests/test-wt-fetch-base.sh
# With `--only-if-plugin`, under a HOME that holds no worktrunk plugin it prints the plugin check's SKIP
# line and stops before it copies anything of the checkout; tests/test-small-env.py runs it so.
#
# It asks the runner for the caller's HOME (`env` line in tests/coverage.map) to find the worktrunk
# plugin installed under it, whose hook one check runs. It reads that path first, copies the plugin
# into a scratch HOME, and runs everything, worktrunk and chezmoi included, under that HOME.
set -u
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
. "$here/git-isolate.sh"
SCRIPT="$here/../${SOURCE_DIR}private_dot_local/bin/executable_wt-fetch-base"
SRC=$(cd "$here/.." && pwd)
[ -x "$SCRIPT" ] || { echo "FAIL: $SCRIPT missing or not executable"; exit 1; }
command -v wt >/dev/null 2>&1 || { echo "SKIP: worktrunk (wt) not installed"; exit 0; }
command -v chezmoi >/dev/null 2>&1 || { echo "SKIP: chezmoi not installed, so the shipped base.toml cannot be rendered"; exit 0; }

TD=${TMPDIR:-/tmp}; TD=${TD%/}
T=$(mktemp -d "$TD/test-fetch-base.XXXXXX") || exit 1
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT

# The installed plugin, found under the caller's HOME before HOME moves.
plugin_hooks=""
no_plugin="  SKIP  no worktrunk Claude Code plugin under HOME/.claude/plugins (HOME is what this suite asks for)"
for h in "${HOME:-/nonexistent}"/.claude/plugins/cache/worktrunk/worktrunk/*/hooks/hooks.json; do
  [ -f "$h" ] && plugin_hooks=$h
done
proot=""
if [ -n "$plugin_hooks" ]; then
  proot="$T/home/.claude/plugins/cache/worktrunk/worktrunk/plugin"
  mkdir -p "$proot" && cp -R "$(dirname "$(dirname "$plugin_hooks")")/." "$proot" \
    || { echo "FAIL: cannot copy the installed plugin"; exit 1; }
  plugin_hooks="$proot/hooks/hooks.json"
fi
if [ "${1:-}" = --only-if-plugin ] && [ -z "$plugin_hooks" ]; then echo "$no_plugin"; exit 0; fi
mkdir -p "$T/home"
HOME="$T/home"; export HOME
unset XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME XDG_STATE_HOME
# chezmoi lists a placeholder-free copy of the tracked files, not the live checkout (tests/source_copy.py)
python3 "$here/source_copy.py" test-wt-fetch-base.sh "$SRC" "$T/source" || { echo "FAIL: cannot copy the source"; exit 1; }

# The shipped base.toml, rendered against a scratch chezmoi config and state, never the machine's.
CONF="$T/base.toml"
printf 'sourceDir = "%s"\n[data]\n' "$SRC" > "$T/chezmoi.toml"
chezmoi --config "$T/chezmoi.toml" --source "$T/source" --persistent-state "$T/chezmoi.db" \
  execute-template < "$SRC/${SOURCE_DIR}dot_config/worktrunk/base.toml.tmpl" > "$CONF" \
  || { echo "FAIL: the shipped base.toml.tmpl does not render"; exit 1; }

pass=0; fail=0
ok() { printf '  ok    %s\n' "$1"; pass=$((pass + 1)); }
no() { printf '  FAIL  %s\n' "$1"; fail=$((fail + 1)); }

mkdir -p "$T/bin"
# `wt config show` runs `claude plugin list --json`, which contacts Anthropic's API and a telemetry
# intake. A stub that fails keeps this suite off the network; worktrunk treats it as no plugin.
printf '#!/bin/sh\nexit 1\n' > "$T/bin/claude"; chmod +x "$T/bin/claude"
use_script() { ln -sf "$1" "$T/bin/wt-fetch-base"; }
use_script "$SCRIPT"
PATH="$T/bin:$PATH"; export PATH

commit() { git -C "$1" commit -q --allow-empty -m "$2"; }

# fixture <dir>: forge.git and mirror.git both one commit ahead on main and rel; the clone's local
# main and rel and its origin/* refs all stale. Opted in, with the mirror as the fallback.
fixture() {
  F=$1; mkdir -p "$F"
  git init -q -b main "$F/seed"; commit "$F/seed" c1
  git -C "$F/seed" branch rel
  git clone -q --bare "$F/seed" "$F/forge.git"
  git clone -q --bare "$F/seed" "$F/mirror.git"
  git clone -q "$F/forge.git" "$F/clone"
  git -C "$F/clone" remote add mirror "$F/mirror.git"
  git -C "$F/clone" fetch -q mirror
  git -C "$F/clone" branch -q rel origin/rel
  git -C "$F/clone" config fetch-base.enabled true
  git -C "$F/clone" config fetch-base.fallback mirror
  # One push reaching both remotes, as a multi-URL remote does: the clone fetches none of it.
  git clone -q "$F/forge.git" "$F/pusher"
  git -C "$F/pusher" remote add mirror "$F/mirror.git"
  commit "$F/pusher" main-c2
  git -C "$F/pusher" checkout -q -b rel origin/rel; commit "$F/pusher" rel-c2
  for r in origin mirror; do git -C "$F/pusher" push -q "$r" main rel 2>/dev/null; done
}
tip() { git --git-dir="$1" rev-parse "refs/heads/$2"; }
at() { git -C "$1" rev-parse "refs/heads/$2" 2>/dev/null; }
create() { # <clone> <branch> [wt switch args...] ; stderr kept in $T/err
  c=$1; b=$2; shift 2
  (cd "$c" && wt -y --config "$CONF" switch --create "$b" --no-cd "$@") >/dev/null 2>"$T/err"
}

case ${HOME:-} in
  "$T"/*) ok "every check runs under a scratch HOME" ;;
  *) no "the checks run under a HOME outside the fixtures" ;;
esac

echo "== creation fetches the base =="
fixture "$T/a"; C="$T/a/clone"
create "$C" w-default && [ "$(at "$C" w-default)" = "$(tip "$T/a/forge.git" main)" ] \
  && ok "default base: starts at the forge's main" || no "default base stale or failed: $(cat "$T/err")"
create "$C" w-rel --base rel && [ "$(at "$C" w-rel)" = "$(tip "$T/a/forge.git" rel)" ] \
  && ok "non-default local base (stale local rel and origin/rel): starts at the forge's rel" || no "rel base stale: $(cat "$T/err")"
create "$C" w-orel --base origin/rel && [ "$(at "$C" w-orel)" = "$(tip "$T/a/forge.git" rel)" ] \
  && ok "remote-qualified base origin/rel: starts at the forge's rel" || no "origin/rel base stale: $(cat "$T/err")"
[ "$(at "$C" main)" != "$(tip "$T/a/forge.git" main)" ] \
  && ok "the checkout's own main is not touched" || no "the local main was moved"

echo "== forge unreachable: the fallback remote =="
fixture "$T/b"; C="$T/b/clone"
commit "$T/b/pusher" mirror-only; git -C "$T/b/pusher" push -q mirror main 2>/dev/null
mv "$T/b/forge.git" "$T/b/forge.down"
create "$C" w-mirror && [ "$(at "$C" w-mirror)" = "$(tip "$T/b/mirror.git" main)" ] \
  && ok "starts at the mirror's main" || no "fallback not used: $(cat "$T/err")"
grep -q 'fetched from mirror' "$T/err" && ok "says it fell back" || no "fallback not reported: $(cat "$T/err")"

echo "== both unreachable: loud refusal, nothing created =="
mv "$T/b/mirror.git" "$T/b/mirror.down"
if create "$C" w-none; then no "creation succeeded with no remote reachable"; else ok "wt exits non-zero"; fi
grep -q 'refusing to create' "$T/err" && ok "says why" || no "no reason given: $(cat "$T/err")"
git -C "$C" show-ref --verify --quiet refs/heads/w-none && no "branch w-none was created" || ok "no branch created"
[ -e "$C/.worktrees/w-none" ] && no "worktree directory created" || ok "no worktree created"
(cd "$C" && wt -y --config "$CONF" switch rel --no-cd) >/dev/null 2>"$T/err" \
  && ok "an existing branch still switches offline" || no "existing branch refused offline: $(cat "$T/err")"

echo "== not opted in: unchanged behavior =="
git -C "$C" config --unset fetch-base.enabled
create "$C" w-off && [ "$(at "$C" w-off)" = "$(at "$C" main)" ] \
  && ok "without fetch-base.enabled, created from the local base, offline" || no "opt-out not honored: $(cat "$T/err")"

echo "== bases the remote does not have, and a local base ahead of it =="
fixture "$T/c"; C="$T/c/clone"
git -C "$C" branch loc main; commit "$C" local-ahead
create "$C" w-loc --base loc && [ "$(at "$C" w-loc)" = "$(at "$C" loc)" ] \
  && ok "a local-only base is used as given" || no "local-only base mishandled: $(cat "$T/err")"
grep -q "not on origin" "$T/err" && ok "with a note" || no "no note for a local-only base: $(cat "$T/err")"
create "$C" w-ahead && [ "$(at "$C" w-ahead)" = "$(tip "$T/c/forge.git" main)" ] \
  && ok "a local base with unpushed commits: starts at the forge's main" || no "ahead base: $(cat "$T/err")"
grep -q "1 commit(s) not on origin" "$T/err" && ok "and names the commits it lacks" || no "unpushed commits not reported: $(cat "$T/err")"

echo "== Claude Code's WorktreeCreate, through worktrunk's plugin, takes the same path =="
# The plugin's own hook command, run verbatim from its installed hooks.json, as Claude Code runs it.
if [ -z "$plugin_hooks" ]; then
  echo "$no_plugin"
elif ! command -v jq >/dev/null 2>&1; then
  echo "  SKIP  jq is not installed here"
else
  pcmd=$(jq -r '.hooks.WorktreeCreate[0].hooks[0].command' "$plugin_hooks")
  plugin_create() { # <clone> <name>
    printf '{"name":"%s"}' "$2" | CLAUDE_PROJECT_DIR=$1 CLAUDE_PLUGIN_ROOT=$proot \
      WORKTRUNK_CONFIG_PATH=$CONF sh -c "$pcmd" 2>"$T/err"
  }
  fixture "$T/p"; C="$T/p/clone"
  p=$(plugin_create "$C" w-plugin) && [ "$(at "$C" w-plugin)" = "$(tip "$T/p/forge.git" main)" ] \
    && ok "plugin WorktreeCreate: starts at the forge's main ($p)" || no "plugin path stale or failed: $(cat "$T/err")"
  mv "$T/p/forge.git" "$T/p/forge.down"; mv "$T/p/mirror.git" "$T/p/mirror.down"
  plugin_create "$C" w-plugin-none >/dev/null && no "plugin path created with no remote reachable" \
    || ok "plugin WorktreeCreate fails with no remote reachable"
  git -C "$C" show-ref --verify --quiet refs/heads/w-plugin-none && no "plugin path left a branch" || ok "and leaves nothing behind"

  # A refusal of worktree-cap, beside a fetch-base that succeeds, reaches the caller with its reason.
  # Its limits file is in a home of its own, so no later case sees a limit.
  mv "$T/p/forge.down" "$T/p/forge.git"
  ln -sf "$here/../${SOURCE_DIR}private_dot_local/bin/executable_worktree-cap" "$T/bin/worktree-cap"
  mkdir -p "$T/caphome/.dotlocal"; printf 'new-per-day=0\n' > "$T/caphome/.dotlocal/worktree-cap"
  (HOME="$T/caphome"; export HOME; plugin_create "$C" w-plugin-capped) >/dev/null \
    && no "plugin path created over a worktree-cap limit" || ok "plugin WorktreeCreate fails over a worktree-cap limit"
  grep -q 'worktree-cap: refusing' "$T/err" && grep -q 'new-per-day=0' "$T/err" \
    && ok "and the reason reaches the caller" || no "no reason from worktree-cap: $(cat "$T/err")"
  git -C "$C" show-ref --verify --quiet refs/heads/w-plugin-capped && no "the cap left a branch" || ok "and no branch is made"
  [ -e "$C/.worktrees/w-plugin-capped" ] && no "the cap left a folder" || ok "and no folder"
fi

echo "== the script missing from PATH =="
fixture "$T/m"; C="$T/m/clone"
rm -f "$T/bin/wt-fetch-base"
# Drop every PATH directory that holds a deployed copy, so "missing" is true on an applied machine too.
saved_path=$PATH
PATH=$(printf '%s\n' "$PATH" | tr ':' '\n' | while IFS= read -r d; do
  [ -n "$d" ] && [ ! -e "$d/wt-fetch-base" ] && printf '%s:' "$d"; done); PATH=${PATH%:}
create "$C" w-missing && no "opted in, script missing: creation went ahead from the local base" \
  || { grep -q 'not installed' "$T/err" && ok "opted in, script missing: creation refused, saying why" || no "refused without the reason: $(cat "$T/err")"; }
sed 's/; elif \[ \\"$(git config --bool fetch-base.enabled)\\" = true \]; then echo .fetch-base is enabled but wt-fetch-base is not installed. >&2; exit 1//' "$CONF" > "$T/broken.toml"
cmp -s "$CONF" "$T/broken.toml" && no "broken config identical to the shipped one (sed matched nothing)"
(cd "$C" && wt -y --config "$T/broken.toml" switch --create w-missing2 --no-cd) >/dev/null 2>&1 \
  && ok "RED: with the missing-script clause removed, creation goes ahead from the stale base" || no "broken config still refused"
git -C "$C" config --unset fetch-base.enabled
create "$C" w-missing3 && ok "not opted in, script missing: creation unchanged" || no "not opted in, yet refused: $(cat "$T/err")"
PATH=$saved_path
use_script "$SCRIPT"

echo "== the dependency install sees the fetched tree, not the stale one =="
# wt-config-gen wires wt-bootstrap as a PER-PROJECT pre-start hook. Measured on worktrunk 0.79:
# entries of one hook table run concurrently, and a per-project table runs only after the global one
# (which holds fetch-base) has finished. That ordering is what keeps an install off the stale
# lockfile; this pins it, with a stub install that records the lockfile it saw.
GEN="$here/../${SOURCE_DIR}private_dot_local/bin/executable_wt-config-gen"
grep -qF 'pre-start.bootstrap = "wt-bootstrap"\n' "$GEN" \
  && ok "wt-config-gen still emits bootstrap as a per-project pre-start entry" \
  || no "wt-config-gen no longer emits bootstrap as assumed here; re-check the ordering"
fixture "$T/o"; C="$T/o/clone"
printf 'fresh\n' > "$T/o/pusher/package-lock.json"
git -C "$T/o/pusher" checkout -q main; git -C "$T/o/pusher" add package-lock.json
git -C "$T/o/pusher" commit -q -m lock; git -C "$T/o/pusher" push -q origin main 2>/dev/null
# STUB_LAG holds the install back that many seconds before it reads, as a loaded machine does.
printf '#!/bin/sh\nsleep "${STUB_LAG:-0}"\nb=$(git symbolic-ref --short HEAD)\ncat package-lock.json > "%s/saw-$b" 2>/dev/null || echo none > "%s/saw-$b"\n' "$T" "$T" > "$T/bin/wt-bootstrap"
chmod +x "$T/bin/wt-bootstrap"
id=$(cd "$C" && wt config show 2>/dev/null | sed -n 's/.*Identifier: //p' | head -n 1)
{ cat "$CONF"; printf '\n[projects."%s"]\npre-start.bootstrap = "wt-bootstrap"\n' "$id"; } > "$T/ordered.toml"
(cd "$C" && wt -y --config "$T/ordered.toml" switch --create w-ord --no-cd) >/dev/null 2>"$T/err"
[ "$(cat "$T/saw-w-ord" 2>/dev/null)" = fresh ] && ok "install (per-project hook) saw the fetched lockfile" \
  || no "install saw '$(cat "$T/saw-w-ord" 2>/dev/null)' instead of the fetched lockfile: $(cat "$T/err")"
# RED: the same install moved into the global table, beside fetch-base, races it and loses.
sed '/^fetch-base = "{% if base is defined %}/a\
bootstrap = "wt-bootstrap"' "$CONF" > "$T/unordered.toml"
grep -q '^bootstrap = "wt-bootstrap"' "$T/unordered.toml" || no "red config: insertion failed"
# The two entries of one table start together; which reads the tree first is the scheduler's call,
# and under load the install lost (measured 2026-11-30). So the pre-start fetch is held until the
# install has recorded what it saw (at most 60 s), and the install is held back 1 s: the order is
# then the gate's, whatever the load. Were the entries run one after another, the fetch would wait
# out the 60 s, the install would see the fetched tree, and this check would fail, as it should.
printf '#!/bin/sh\n[ "$1" = pre-start ] && { i=0; while [ ! -e "%s/saw-w-unord" ] && [ "$i" -lt 600 ]; do sleep 0.1; i=$((i + 1)); done; }\nexec "%s" "$@"\n' "$T" "$SCRIPT" > "$T/gated-fetch-base"
chmod +x "$T/gated-fetch-base"; use_script "$T/gated-fetch-base"
(cd "$C" && STUB_LAG=1 wt -y --config "$T/unordered.toml" switch --create w-unord --no-cd) >/dev/null 2>&1
use_script "$SCRIPT"
[ "$(cat "$T/saw-w-unord" 2>/dev/null)" = none ] && ok "RED: install in the same table saw the stale tree (no lockfile)" \
  || no "red: install in the same table saw '$(cat "$T/saw-w-unord" 2>/dev/null)'"
rm -f "$T/bin/wt-bootstrap"

counter=0
broken() { # <sed-script> <must-exist-fixed-string>
  counter=$((counter + 1))
  grep -qF -- "$2" "$SCRIPT" || { echo "  FAIL  broken-copy target not found: $2" >&2; fail=$((fail + 1)); }
  sed "$1" "$SCRIPT" > "$T/broken-$counter"; chmod +x "$T/broken-$counter"
  cmp -s "$SCRIPT" "$T/broken-$counter" && no "broken copy is identical to the script (sed matched nothing): $1"
  use_script "$T/broken-$counter"
}

echo "== no remote once the worktree exists: the message hands over no removal =="
fixture "$T/s"; C="$T/s/clone"
create "$C" w-kept || no "fixture creation failed: $(cat "$T/err")"
mv "$T/s/forge.git" "$T/s/forge.down"; mv "$T/s/mirror.git" "$T/s/mirror.down"
(cd "$C/.worktrees/w-kept" && "$SCRIPT" pre-start main) >/dev/null 2>"$T/err"; rc=$?
[ "$rc" = 1 ] && grep -q "could not fetch 'main'" "$T/err" && ok "says what is wrong" || no "no refusal (rc=$rc): $(cat "$T/err")"
grep -q "Its worktree stays" "$T/err" && ok "says the worktree stays" || no "does not say the worktree stays: $(cat "$T/err")"
grep -q "under a new branch name" "$T/err" && ok "says how to go on" || no "no way to go on: $(cat "$T/err")"
grep -Eq 'worktree remove|wt remove' "$T/err" && no "hands over a removal command: $(cat "$T/err")" || ok "prints no removal command"

echo "== RED: each guarantee fails when its code is removed =="
fixture "$T/r1"; C="$T/r1/clone"
broken 's/git("reset", "--hard", "--quiet", fetched)\[0\] != 0/False/' 'git("reset", "--hard", "--quiet", fetched)[0] != 0'
create "$C" w --base rel; [ "$(at "$C" w)" != "$(tip "$T/r1/forge.git" rel)" ] \
  && ok "move to the fetched commit removed: the rel base is stale" || no "broken copy still fresh"
fixture "$T/r2"; C="$T/r2/clone"
broken 's/^FETCH = ("fetch", "--quiet", "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance")$/FETCH = ("rev-parse", "--git-dir", "--")/' 'FETCH = ("fetch", "--quiet", "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance")'
create "$C" w --base origin/rel; [ "$(at "$C" w)" != "$(tip "$T/r2/forge.git" rel)" ] \
  && ok "fetches removed: the origin/rel base is stale" || no "broken copy still fresh"
fixture "$T/r3"; C="$T/r3/clone"; mv "$T/r3/forge.git" "$T/r3/forge.down"
broken 's/^    for f in fallbacks:$/    for f in []:/' '    for f in fallbacks:'
create "$C" w && no "fallback removed, yet creation succeeded with the forge down" || ok "fallback removed: creation fails with the forge down"
fixture "$T/r4"; C="$T/r4/clone"; mv "$T/r4/forge.git" "$T/r4/forge.down"; mv "$T/r4/mirror.git" "$T/r4/mirror.down"
broken 's/^    die("refusing to create/    return; die("refusing to create/' '    die("refusing to create'
create "$C" w; [ "$(at "$C" w)" = "$(at "$C" main)" ] \
  && ok "refusal removed: created silently from the unfetched base" || no "broken copy did not create stale: $(cat "$T/err")"
use_script "$SCRIPT"

# ---- ADDED with the Python port: cases for what the port reads itself instead of asking git ----
echo "== the port's own reads: usage, a boolean spelled yes, branches in packed-refs =="
"$SCRIPT" bogus >/dev/null 2>"$T/err"; rc=$?
[ "$rc" = 2 ] && grep -q '^wt-fetch-base: usage: ' "$T/err" \
  && ok "an unknown mode: usage on stderr, exit 2" || no "usage/exit wrong (rc=$rc): $(cat "$T/err")"
# This case runs the tool as `sh <file>`: it is the line-2 shell launcher's coverage. Every other case
# runs it through the symlink on PATH (the shebang), as worktrunk's hook does.
sh "$SCRIPT" bogus >/dev/null 2>"$T/err"; rc=$?
[ "$rc" = 2 ] && grep -q '^wt-fetch-base: usage: ' "$T/err" \
  && ok "run as 'sh <file>' (the line-2 launcher): usage on stderr, exit 2" || no "launcher run wrong (rc=$rc): $(cat "$T/err")"
fixture "$T/y"; C="$T/y/clone"; git -C "$C" config fetch-base.enabled yes
create "$C" w-yes && [ "$(at "$C" w-yes)" = "$(tip "$T/y/forge.git" main)" ] \
  && ok "fetch-base.enabled = yes counts as opted in (git's boolean spellings)" || no "yes not honored: $(cat "$T/err")"
fixture "$T/k"; C="$T/k/clone"; git -C "$C" pack-refs --all --prune
[ -e "$C/.git/refs/heads/rel" ] && no "pack-refs left a loose rel" || ok "fixture: the local branches are in packed-refs only"
create "$C" w-packed --base rel && [ "$(at "$C" w-packed)" = "$(tip "$T/k/forge.git" rel)" ] \
  && ok "a base that is a packed local branch: starts at the forge's rel" || no "packed base mishandled: $(cat "$T/err")"
# ---- end of the added block ----

echo "== the marker is in a folder of its own under the home, and no link is followed =="
STATE="$HOME/.local/state/wt-fetch-base"
# The file for one repository: the hash of its common Git folder's real path.
state_of() {
  python3 -c 'import hashlib, os, sys; print(hashlib.sha256(os.fsencode(os.path.realpath(sys.argv[1]))).hexdigest())' "$1/.git"
}
outside="$T/precious"
kept() { [ "$(cat "$outside")" = "keep me" ] && ok "$1: the outside file keeps its content" || no "$1: the outside file was written: $(cat "$outside")"; }
fresh_at_forge() { [ "$(at "$C" "$2")" = "$(tip "$1/forge.git" main)" ] && ok "$3: the base is still fetched" || no "$3: $(cat "$T/err")"; }

fixture "$T/s"; C="$T/s/clone"; printf 'keep me\n' > "$outside"
ln -s "$outside" "$C/.git/wt-fetch-base.last"
create "$C" w-oldlink; fresh_at_forge "$T/s" w-oldlink "a link at the old place"
kept "a link at the old place"
f="$STATE/$(state_of "$C")"
case $(cat "$f" 2>/dev/null) in "origin "*) ok "the marker is written there" ;; *) no "no marker at its place" ;; esac
python3 -c 'import os, sys; sys.exit(os.stat(sys.argv[1]).st_mode & 0o777 != 0o700)' "$STATE" \
  && ok "the folder has mode 0700" || no "the folder's mode is not 0700"

rm -f "$f"; ln -s "$outside" "$f"
create "$C" w-filelink; fresh_at_forge "$T/s" w-filelink "a link as the marker"
kept "a link as the marker"
rm -f "$f"; ln -s "$T/dangling" "$f"
create "$C" w-dangling; [ ! -e "$T/dangling" ] && ok "a dangling link as the marker: nothing is made at its end" || no "a file was made through a dangling link"

mv "$STATE" "$STATE.real"; mkdir "$T/elsewhere"; printf 'keep me\n' > "$T/elsewhere/$(state_of "$C")"
ln -s "$T/elsewhere" "$STATE"
create "$C" w-folderlink; fresh_at_forge "$T/s" w-folderlink "a link as the folder"
outside="$T/elsewhere/$(state_of "$C")"; kept "a link as the folder"
rm -f "$STATE"; mv "$STATE.real" "$STATE"

# Where the folder cannot be written, as inside a sandbox: no marker, and none in the Git folder. The old
# marker is no longer read either: one that names the mirror, which has a commit of its own, is ignored.
fixture "$T/u"; C="$T/u/clone"
git -C "$T/u/pusher" checkout -q main; commit "$T/u/pusher" mirror-only; git -C "$T/u/pusher" push -q mirror main 2>/dev/null
[ "$(tip "$T/u/mirror.git" main)" != "$(tip "$T/u/forge.git" main)" ] && ok "fixture: the mirror differs from the forge" || no "fixture: the mirror does not differ"
printf 'mirror %s\n' "$(date +%s)" > "$C/.git/wt-fetch-base.last"; cp "$C/.git/wt-fetch-base.last" "$T/oldmarker"
chmod 500 "$STATE"
if [ "$(id -u)" = 0 ]; then
  echo "  SKIP  root writes through the mode"
else
  create "$C" w-ro; fresh_at_forge "$T/u" w-ro "a folder that cannot be written"
  [ ! -e "$STATE/$(state_of "$C")" ] && ok "and no marker is written" || no "a marker was written"
  cmp -s "$T/oldmarker" "$C/.git/wt-fetch-base.last" && ok "and the Git folder's old file is left as it was" \
    || no "the Git folder was written"
  rm -f "$C/.git/wt-fetch-base.last"
  create "$C" w-ro2; [ ! -e "$C/.git/wt-fetch-base.last" ] && ok "nor is one made there" || no "fell back to the Git folder"
fi
chmod 700 "$STATE"

echo "== the fetch writes no .git/FETCH_HEAD, where git would follow a link =="
fixture "$T/h"; C="$T/h/clone"; outside="$T/precious"; printf 'keep me\n' > "$outside"
rm -f "$C/.git/FETCH_HEAD"; ln -s "$outside" "$C/.git/FETCH_HEAD"
create "$C" w-fetchhead; fresh_at_forge "$T/h" w-fetchhead "a link at .git/FETCH_HEAD"
kept "a link at .git/FETCH_HEAD"

echo "== no git of this tool runs the repository's fsmonitor program =="
fixture "$T/n"; C="$T/n/clone"; N="$T/n/linked"
printf '#!/bin/sh\ntouch "%s/fsmonitor-ran"\nexit 1\n' "$T" > "$T/fsmonitor"; chmod +x "$T/fsmonitor"
git -C "$C" worktree add -q -b w-fsm "$N" main
git -C "$C" config core.fsmonitor "$T/fsmonitor"
git -C "$N" status --porcelain >/dev/null 2>&1
[ -e "$T/fsmonitor-ran" ] && ok "fixture: a plain git status runs the program" || no "fixture: the program is not run"
rm -f "$T/fsmonitor-ran"
fsm_hooks() { (cd "$C" && "$1" pre-switch w-fsm-new) 2>"$T/err" && (cd "$N" && "$1" pre-start main) 2>>"$T/err"; }
fsm_hooks "$SCRIPT" && [ "$(at "$C" w-fsm)" = "$(tip "$T/n/forge.git" main)" ] \
  && ok "both hooks run, and the branch is moved" || no "the hooks did not do their work: $(cat "$T/err")"
[ ! -e "$T/fsmonitor-ran" ] && ok "and the program did not run" || no "the repository's fsmonitor program ran"
git -C "$N" -c core.fsmonitor=false reset -q --hard main
sed 's/^SAFE = .*/SAFE = ()/' "$SCRIPT" > "$T/broken-fsm"; chmod +x "$T/broken-fsm"
cmp -s "$SCRIPT" "$T/broken-fsm" && no "broken copy is identical to the script (sed matched nothing): SAFE"
fsm_hooks "$T/broken-fsm"
[ -e "$T/fsmonitor-ran" ] && ok "RED: without core.fsmonitor=false the program runs" || no "broken copy did not run the program"

echo "== a reftable repository, where a worktree's HEAD file is a stub =="
fixture "$T/t"; C="$T/t/clone"
if git -C "$C" refs migrate --ref-format=reftable 2>"$T/err"; then
  create "$C" w-table && [ "$(at "$C" w-table)" = "$(tip "$T/t/forge.git" main)" ] \
    && ok "starts at the forge's main" || no "reftable: base stale or failed: $(cat "$T/err")"
  grep -q "'w-table' starts at" "$T/err" && ! grep -q invalid "$T/err" \
    && ok "and the message names the branch" || no "reftable: the branch is not named: $(cat "$T/err")"
else
  echo "  SKIP  this git cannot make a reftable repository: $(cat "$T/err")"
fi

echo "== a marker that is no file, and a folder of another user's =="
fixture "$T/f"; C="$T/f/clone"; f="$STATE/$(state_of "$C")"
mkfifo "$f"; create "$C" w-fifo; fresh_at_forge "$T/f" w-fifo "a FIFO as the marker"
[ -p "$f" ] && ok "and it is left as it is" || no "the FIFO was replaced"
rm -f "$f"; mkdir "$f"; create "$C" w-dir; fresh_at_forge "$T/f" w-dir "a folder as the marker"
rmdir "$f"
# A FIFO that holds a line reads like the marker, so only the check for a regular file refuses it.
python3 -B -c '
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("tool", sys.argv[1])
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("tool", loader))
loader.exec_module(tool)
os.mkfifo(sys.argv[3])
held = os.open(sys.argv[3], os.O_RDWR | os.O_NONBLOCK)
os.write(held, b"mirror 1\n")
try:
    tool.open_marker(sys.argv[2])
except OSError:
    sys.exit(0)
sys.exit(1)
' "$SCRIPT" "$C/.git" "$f" && ok "a FIFO that holds a line is not read as the marker" || no "a FIFO was read as the marker"
rm -f "$f"
# Without root: the tool is loaded and told that it runs as another user.
python3 -B -c '
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("tool", sys.argv[1])
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("tool", loader))
loader.exec_module(tool)
owner = os.getuid()
tool.os.getuid = lambda: owner + 1
try:
    tool.open_marker(sys.argv[2], create=True)
except PermissionError:
    sys.exit(0)
sys.exit(1)
' "$SCRIPT" "$C/.git" && ok "a folder of another user is refused" || no "a folder of another user was used"

printf '\npassed %s, failed %s\n' "$pass" "$fail"
[ "$fail" -eq 0 ] && echo PASS
[ "$fail" -eq 0 ]
