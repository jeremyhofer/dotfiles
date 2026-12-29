#!/bin/sh
# Tests for tools/nx/suites.js, the Nx plugin that turns each suite into one cached project, the way
# every run of the suites reaches them (tests/apply-suites.py).
#
# Seven assertions. (1) THE GRAPH: Nx lists exactly one project per suite file in tests/; each target
# runs its suite under the interpreter the suite's shebang names, with git isolated; every target is
# cached and hashes SANDBOX_RUNTIME, RUN_MUTANTS and DOTFILES_SUITE_SESSION; a whole-tree check hashes the tracked file list
# and a leaf suite does not; a suite marked `# run-all: serial` gets `parallelism: false`, an
# unmarked one not. All read from one `nx graph`. (2) A TASK REALLY RUNS that way: in a scratch copy
# of the tree, a probe suite run through Nx sees the isolated git config, bytecode kept outside the
# checkout and stdin at /dev/null. (3) A DIFFERENTIAL: for a handful of paths, the suites Nx says
# are affected equal the suites whose map globs match the path when read in the map's own dialect
# (the plugin's globToRegExp, which the coverage check uses), so the hash and the coverage check
# cannot disagree about a suite's reach. (4) Two suite files naming one project are refused. (5) A
# map that cannot be trusted (a glob matching nothing, a line naming no suite, a line with no globs,
# a glob outside the translated subset) makes the plugin throw rather than yield a partial graph,
# each tried against the plugin directly beside a control that passes, and one through Nx to show
# that Nx fails with it.
# (6) Every suite's cache key holds the mise binary, and that input is steady across two runs and
# changed by a stand-in mise, measured by the entries Nx writes to a scratch cache directory. (7) A
# changed file outside the tree that a suite judges (the worktrunk plugin, wt, oh-my-zsh's file) is
# not replayed from the cache, nor is a pass under another folder that tests/small_env.py works out from
# an XDG variable, measured the same way.
#
# WHY `nx show projects --affected --files=<path>` FOR THE NX SIDE. It asks Nx's own task-input
# matching which projects a changed file reaches, with no git base to resolve, so it runs on any
# tree. A path must be an EXISTING tracked file.
#
# Needs node and node_modules/.bin/nx (an `npm ci` in a checkout); otherwise it SKIPs. Every run of
# the suites goes through Nx, which needs both, so the skip is only for a run of this file by hand.
set -u
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
root=$(cd "$here/.." && pwd)
plugin="$root/tools/nx/suites.js"

command -v node >/dev/null 2>&1 || { echo "SKIP: node is not installed"; exit 0; }
[ -x "$root/node_modules/.bin/nx" ] || { echo "SKIP: no node_modules/.bin/nx (run npm ci in the checkout)"; exit 0; }
command -v git >/dev/null 2>&1 && git -C "$root" rev-parse --git-dir >/dev/null 2>&1 || { echo "SKIP: not a git checkout"; exit 0; }

_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
tmp=$(mktemp -d "$_TMP/test-nx-suites.XXXXXX") || exit 1
trap 'rm -rf "$tmp"' EXIT
pass=0; fail=0
ok()  { pass=$((pass + 1)); printf '  ok    %s\n' "$1"; }
bad() { fail=$((fail + 1)); printf '  FAIL  %s\n        %s\n' "$1" "$2"; }

# No daemon, so no process outlives this run, and plugins in process, so Nx opens no socket.
NX_DAEMON=false; NX_ISOLATE_PLUGINS=false; export NX_DAEMON NX_ISOLATE_PLUGINS
# Nx loads its compiled file from the checkout, and leaves no copy of it in /tmp/.nx.
NX_SKIP_NATIVE_FILE_CACHE=true; export NX_SKIP_NATIVE_FILE_CACHE
# The outer run's cache switches are not this suite's: run under `nx --skip-nx-cache` (the nightly
# run), Nx hands every task NX_SKIP_NX_CACHE=true, and the inner runs below then wrote no cache entry,
# so the mise-input check counted none. Its runs use their own cache directory, so nothing reaches
# the outer cache either way.
unset NX_SKIP_NX_CACHE NX_DISABLE_NX_CACHE

# nxin <dir> <args>: run nx in a workspace; nxq <args>: in this checkout. Both send stdout to $tmp/out, stderr to $tmp/err, return its status.
nxin() { d=$1; shift; (cd "$d" && "$root/node_modules/.bin/nx" "$@") > "$tmp/out" 2> "$tmp/err"; }
nxq() { nxin "$root" "$@"; }
errs() { head -8 "$tmp/err"; }
# names: the JSON array of project names on stdin, one per line, sorted.
names() { tr -d '[]" ' | tr ',' '\n' | sed '/^$/d' | sort; }
proj() { printf 'suite-%s\n' "$(basename "$1" | sed 's|^test-||; s|\.sh$||; s|\.py$||')"; }

want=$(ls "$here"/test-*.sh "$here"/test-*.py | sed 's|.*/test-||; s|\.sh$||; s|\.py$||; s|^|suite-|' | sort)
nwant=$(printf '%s\n' "$want" | wc -l | tr -d ' ')

# Run by its file, this suite gets no environment from tests/small_env.py, and its Nx needs this too.
if [ "$(sh -c 'printf %s "${NX_SKIP_NATIVE_FILE_CACHE-}"')" = true ]; then ok "this suite's Nx keeps no copy of its compiled file"
else bad "this suite's Nx keeps no copy of its compiled file" "NX_SKIP_NATIVE_FILE_CACHE is not true for its child processes"; fi

echo "== the graph"
nxq graph --file="$tmp/graph.json" || { bad "nx graph" "$(errs)"; echo "FAILED: the graph could not be read"; exit 1; }
# One line per suite target: name, command, cache, parallel, hashed env vars, hashes the file list, env.
node -e '
  const nodes = require(process.argv[1]).graph.nodes;
  for (const [name, p] of Object.entries(nodes)) {
    const t = p.data.targets && p.data.targets.test;
    if (!name.startsWith("suite-") || !t) continue;
    const ins = t.inputs || [];
    const env = ins.filter((i) => i && i.env).map((i) => i.env).sort().join(",");
    const listed = ins.some((i) => i && i.runtime === "git ls-files") ? "listed" : "unlisted";
    const iso = JSON.stringify(t.options.env || {});
    console.log([name, t.options.command, String(t.cache), String(t.parallelism !== false), env, listed, iso].join("\t"));
  }' "$tmp/graph.json" > "$tmp/targets"
row() { awk -F '\t' -v n="$1" '$1 == n' "$tmp/targets"; }
field() { row "$1" | cut -f "$2"; }

got=$(cut -f 1 "$tmp/targets" | sort)
if [ "$got" = "$want" ]; then ok "Nx lists exactly the $nwant suites in tests/"
else bad "project names differ from the suites in tests/" "$(printf '%s\n%s\n' "$want" "$got" | sort | uniq -u | tr '\n' ' ')"; fi
# mise moves with the package manager, so every suite's key holds the mise binary on PATH
# (tools/nx/suites.js, MISE_INPUT); whether the input does its job is held further down.
nmise=$(node -e '
  const want = require(process.argv[2]).MISE_INPUT;
  const nodes = require(process.argv[1]).graph.nodes;
  let n = 0;
  for (const [name, p] of Object.entries(nodes)) {
    const t = p.data.targets && p.data.targets.test;
    if (want && name.startsWith("suite-") && t && (t.inputs || []).some((i) => i && i.runtime === want)) n++;
  }
  console.log(String(n));' "$tmp/graph.json" "$plugin")
[ "$nmise" = "$nwant" ] && ok "all $nwant suite targets hash the mise binary" \
  || bad "suite targets hashing the mise binary" "$nmise of $nwant"

# Each suite is told its own file globs, which tests/source_copy.py limits its copy of the checkout to.
ntold=$(node -e '
  const nodes = require(process.argv[1]).graph.nodes;
  let n = 0;
  for (const [name, p] of Object.entries(nodes)) {
    const t = p.data.targets && p.data.targets.test;
    if (!name.startsWith("suite-") || !t) continue;
    const globs = (t.inputs || []).filter((i) => typeof i === "string").map((i) => i.replace("{workspaceRoot}/", ""));
    const [file, ...told] = ((t.options.env || {}).DOTFILES_SUITE_INPUTS || "").split(" ");
    if (globs.includes("tests/" + file) && told.join(" ") === globs.join(" ")) n++;
  }
  console.log(String(n));' "$tmp/graph.json")
[ "$ntold" = "$nwant" ] && ok "all $nwant suite targets are told their own file inputs" \
  || bad "suite targets told their own file inputs" "$ntold of $nwant"

# The interpreter each suite's shebang names, read here independently of the plugin. The deadline
# wrapper's perl text is the plugin's own (its behavior is held by the hang test below); the default
# and the variable's name are written here independently.
# The variables a suite asks for in the map, one a line, in the map's order.
asked() { awk -v s="$1" '{ sub(/#.*/, "") } $1 == "env" && $2 == s { for (i = 3; i <= NF; i++) print $i }' "$here/coverage.map"; }
dlperl=$(node -e 'process.stdout.write(require(process.argv[1]).DEADLINE_PERL)' "$plugin")
nbadcmd=0; ncmd=0
for t in "$here"/test-*.sh "$here"/test-*.py; do
  s=$(basename "$t")
  case $(sed -n 1p "$t") in
    *"uv run --script"*) interp="uv run --script" ;;
    *) interp=$(sed -n '1s|^#!.*[/ ]||p' "$t") ;;
  esac
  # zsh reads ~/.zshenv even non-interactively, which can put mise's shims back on PATH.
  [ "$interp" = zsh ] && interp="zsh -f"
  ncmd=$((ncmd + 1))
  asks=$(asked "$s" | sed 's/^/--ask /' | tr '\n' ' ')
  expect="GIT_CONFIG_GLOBAL=\"\$PWD/tests/git-isolated.gitconfig\" PYTHONPYCACHEPREFIX=\"\${TMPDIR:-/tmp}/suites-pycache\" exec python3 -I tests/small_env.py $asks-- perl -e '$dlperl' $s \"\${SUITE_DEADLINE_SECONDS:-900}\" $interp tests/$s < /dev/null"
  [ "$(field "$(proj "$t")" 2)" = "$expect" ] || { nbadcmd=$((nbadcmd + 1)); printf '        %s: %s\n' "$s" "$(field "$(proj "$t")" 2)"; }
done
[ "$nbadcmd" = 0 ] && ok "each of $ncmd targets runs its suite under the shebang's interpreter, git isolated" \
  || bad "targets whose command is not the suite under its shebang's interpreter" "$nbadcmd of $ncmd"
for i in sh bash "zsh -f" "uv run --script"; do
  grep -qF " $i tests/" "$tmp/targets" && ok "an interpreter in use: $i" || bad "no target runs under $i" "the check above may be running on nothing"
done

# Every suite is cached but the five no input can describe at all (tools/nx/suites.js, UNCACHED):
# test-mise-installed.py and test-mise-strict.py check this machine's mise and files under $HOME,
# test-cache-deny-rename.py measures what its kernel and bwrap do, test-fleet-repo-contain.py what
# bwrap or sandbox-exec lets git write, and test-named-commits.py judges by the history of HEAD.
# A suite that asks for a variable also hashes it, so a pass recorded without it, a skip among its
# tests perhaps, never replays where it is set.
nenv=0
for t in "$here"/test-*.sh "$here"/test-*.py; do
  s=$(basename "$t")
  hashed=$({ printf '%s\n' DOTFILES_SUITE_SESSION RUN_MUTANTS SANDBOX_RUNTIME; asked "$s"; } | LC_ALL=C sort | paste -sd, -)
  [ "$(field "$(proj "$t")" 5)" = "$hashed" ] && nenv=$((nenv + 1))
done
[ "$nenv" = "$nwant" ] && ok "all $nwant suite targets hash SANDBOX_RUNTIME, RUN_MUTANTS, DOTFILES_SUITE_SESSION and what they ask for" \
  || bad "suite targets hashing those variables" "$nenv of $nwant"
for s in suite-mise-installed suite-mise-strict; do
  [ "$(field "$s" 3)" = false ] && ok "$s runs every time (cache false)" \
    || bad "$s is cached" "its verdict depends on the machine's mise and files under HOME"
done
[ "$(field suite-cache-deny-rename 3)" = false ] && ok "suite-cache-deny-rename runs every time (cache false)" \
  || bad "suite-cache-deny-rename is cached" "a recorded skip or an older kernel's result would stand in for a run"
[ "$(field suite-fleet-repo-contain 3)" = false ] && ok "suite-fleet-repo-contain runs every time (cache false)" \
  || bad "suite-fleet-repo-contain is cached" "a recorded skip or an older bwrap's result would stand in for a run"
[ "$(field suite-named-commits 3)" = false ] && ok "suite-named-commits runs every time (cache false)" \
  || bad "suite-named-commits is cached" "a pass on another history would stand in for a run"
# `apply-suites.py recheck` runs the suites tagged as judging by history, at a landing whose pass was
# made on another commit of the same tree. The tag comes from the suite's UNCACHED entry.
history=$(node -e '
  const nodes = require(process.argv[1]).graph.nodes;
  console.log(Object.entries(nodes).filter(([, p]) => (p.data.tags || []).includes("judges:history"))
    .map(([name]) => name).sort().join(" "));' "$tmp/graph.json")
[ "$history" = suite-named-commits ] && ok "suite-named-commits alone is tagged judges:history" \
  || bad "suites tagged judges:history" "'$history'"
ncached=$(awk -F '\t' '$3 == "true"' "$tmp/targets" | wc -l | tr -d ' ')
[ "$ncached" = $((nwant - 5)) ] && ok "every other suite target is cached ($ncached)" \
  || bad "cached suite targets" "$ncached of $((nwant - 5))"
niso=$(grep -cF '"GIT_CONFIG_NOSYSTEM":"1","TEST_GIT_ISOLATED":"1","PYTEST_ADDOPTS":"-p no:cacheprovider","FORCE_COLOR":"0","NO_COLOR":"1","PY_COLORS":"0","FLEET_SLOT_STATE":"/nonexistent/fleet-slot-for-suites"' "$tmp/targets")
[ "$niso" = "$nwant" ] && ok "all $nwant suite targets get the isolating environment" || bad "suite targets with the isolating environment" "$niso of $nwant"

for s in suite-repo-hygiene suite-coverage-map suite-nx-suites suite-npm-registry; do
  [ "$(field "$s" 6)" = listed ] && ok "$s hashes the tracked file list" || bad "$s does not hash the tracked file list" "a file added or staged would replay its old verdict"
done
[ "$(field suite-hc-status 6)" = unlisted ] && ok "suite-hc-status (a leaf, the control) does not hash it" \
  || bad "suite-hc-status hashes the tracked file list" "every added file would re-run every suite"

if node -e '
  const n = require(process.argv[1]).graph.nodes.control;
  process.exit(n && n.data.targets.noop && n.data.targets.noop.executor === "nx:noop" ? 0 : 1);' "$tmp/graph.json"; then
  ok "control:noop exists and does nothing (nx:noop), for verify-task-io"
else bad "control has no nx:noop target" "verify-task-io needs one to subtract Nx's own reads"; fi

# A serial suite runs alone: the target's `parallelism: false`. The marker is found here with a
# fixed-string grep of the first 10 lines, so the plugin and this check cannot read it the same wrong
# way. The unmarked control must NOT carry it, or a plugin that marks everything passes.
nserial=0
for t in "$here"/test-*.sh "$here"/test-*.py; do
  sed -n '1,10p' "$t" | grep -qxF '# run-all: serial' || continue
  nserial=$((nserial + 1))
  n=$(proj "$t")
  [ "$(field "$n" 4)" = false ] && ok "$n is marked serial and runs alone (parallelism false)" \
    || bad "$n is marked serial but Nx may run it beside others" "no \"parallelism\":false in its target"
done
[ "$nserial" -gt 0 ] || bad "no suite is marked serial" "the check above ran on nothing"
[ "$(field suite-hc-status 4)" = true ] && ok "suite-hc-status (unmarked, the control) may run beside others" \
  || bad "suite-hc-status (unmarked, the control) runs alone" "it carries \"parallelism\":false"

# A scratch copy of the tracked tree, for what must not touch this checkout. Only the files whose
# CONTENT the plugin or Nx reads are copied: the suites, the map, the plugin, Nx's configuration and
# the core. Every other tracked path is an empty file of the same name, which is all the plugin
# needs of it (that it is tracked), so this suite reads nothing it does not hash.
ws="$tmp/ws"; mkdir -p "$ws"
copied() { case "$1" in tests/test-*|tests/coverage.map|tools/nx/suites.js|tests/small_env.py|nx.json|package.json|package-lock.json|tests/git-isolate.sh|tests/git-isolated.gitconfig) return 0 ;; esac; return 1; }
scratch_ok=1
git -C "$root" ls-files > "$tmp/tracked" || scratch_ok=0
while IFS= read -r f; do
  mkdir -p "$ws/$(dirname "$f")" || scratch_ok=0
  if copied "$f"; then cp "$root/$f" "$ws/$f" || scratch_ok=0; else : > "$ws/$f"; fi
done < "$tmp/tracked"
# Its Nx directories go under its own .nx/, which its git ignores. No `git add -A` here runs after
# Nx has written there today (removing the ignore still passes); it keeps a later one from tracking
# Nx's files, which would change what the plugin sees.
if ! { [ "$scratch_ok" = 1 ] && ln -s "$root/node_modules" "$ws/node_modules" && git -C "$ws" init -q &&
       printf '/.nx/\n' >> "$ws/.git/info/exclude" && git -C "$ws" add -A; }; then
  bad "building the scratch copy" "tar, ln or git failed"
  echo "FAILED: $fail of $((pass + fail))"; exit 1
fi
# The scratch copy is its own workspace, with its own cache: nothing it records reaches this one's.
# Both directories are INSIDE that workspace. From Nx 24.0.6, a configured cache or data directory
# outside the workspace is refused unless every directory above it is owned by you or root, and
# inside an agent sandbox /tmp reads as owned by uid 65534, so a directory beside $ws fails there.
NX_CACHE_DIRECTORY="$ws/.nx/cache"; NX_WORKSPACE_DATA_DIRECTORY="$ws/.nx/data"; export NX_CACHE_DIRECTORY NX_WORKSPACE_DATA_DIRECTORY

echo "== a task runs the way the graph says"
cat > "$ws/tests/test-zz-probe.sh" <<'EOF'
#!/bin/sh
# Fails, naming why, unless it runs as the plugin promises.
here=$(cd "$(dirname "$0")" && pwd)
# Paths are compared as files, not as spellings: the runner builds its values from the logical $PWD and
# TMPDIR, while `pwd` here may give the physical path (macOS: /var is /private/var).
[ "$GIT_CONFIG_GLOBAL" -ef "$here/git-isolated.gitconfig" ] || { echo "probe: GIT_CONFIG_GLOBAL=$GIT_CONFIG_GLOBAL"; exit 1; }
[ "$(git config --global user.email)" = test@example.invalid ] || { echo "probe: the isolated config is not read"; exit 1; }
[ "$GIT_CONFIG_NOSYSTEM" = 1 ] && [ "$TEST_GIT_ISOLATED" = 1 ] || { echo "probe: git isolation incomplete"; exit 1; }
[ -z "${PYTHONDONTWRITEBYTECODE:-}" ] || { echo "probe: bytecode is not written, so every suite process compiles its imports again"; exit 1; }
[ -n "$PYTHONPYCACHEPREFIX" ] && python3 -c 'import os, sys
prefix, checkout = map(os.path.realpath, sys.argv[1:])
sys.exit(os.path.commonpath([prefix, checkout]) == checkout)' "$PYTHONPYCACHEPREFIX" "$here/.." \
  || { echo "probe: bytecode is read from the checkout: $PYTHONPYCACHEPREFIX"; exit 1; }
(cd "$here" && python3 -c 'import zz_probe_mod') || { echo "probe: the probe module did not import"; exit 1; }
[ ! -e "$here/__pycache__" ] || { echo "probe: bytecode was written inside the checkout: $here/__pycache__"; exit 1; }
# Python places the bytecode by the module's absolute path, which an import from the working
# directory takes from getcwd(): the physical path. Where the temporary directory is reached through a
# symlink (macOS: /var is /private/var) that differs from `pwd`, so the check reads the physical one.
phys=$(cd "$here" && pwd -P)
ls "$PYTHONPYCACHEPREFIX$phys"/zz_probe_mod.*.pyc >/dev/null 2>&1 || { echo "probe: no bytecode under the prefix: $PYTHONPYCACHEPREFIX$phys"; exit 1; }
[ "$FORCE_COLOR" = 0 ] && [ "$PY_COLORS" = 0 ] && [ "$NO_COLOR" = 1 ] || { echo "probe: color is forced: FORCE_COLOR=$FORCE_COLOR"; exit 1; }
case "${FLEET_SLOT_STATE:-}" in /nonexistent/*) [ ! -e "$FLEET_SLOT_STATE" ] || { echo "probe: the slot state exists: $FLEET_SLOT_STATE"; exit 1; } ;;
  *) echo "probe: the machine's timing slot is reachable: FLEET_SLOT_STATE=${FLEET_SLOT_STATE:-unset}"; exit 1 ;; esac
[ ! -t 0 ] && [ -z "$(cat)" ] || { echo "probe: stdin is not empty"; exit 1; }
[ -z "${ZZ_MADE_UP+x}" ] || { echo "probe: a variable of the caller reached the suite: ZZ_MADE_UP"; exit 1; }
[ "${ZZ_ASKED:-}" = asked ] || { echo "probe: the variable the map asks for did not reach the suite: ZZ_ASKED"; exit 1; }
[ "${MISE_NO_ENV:-}" = 1 ] && [ "${TERM:-}" = dumb ] || { echo "probe: MISE_NO_ENV or TERM is not set as promised"; exit 1; }
printf '%s\n' "$HOME" > "$here/probe-home"
[ -d "$HOME" ] && touch "$HOME/left-behind" || { echo "probe: HOME is no directory it can write"; exit 1; }
echo probe-ran
EOF
printf 'X = 1\n' > "$ws/tests/zz_probe_mod.py"
printf 'test-zz-probe.sh tests/git-isolate.sh\nenv test-zz-probe.sh ZZ_ASKED\n' >> "$ws/tests/coverage.map"
git -C "$ws" add -A
if ( ZZ_MADE_UP=made-up ZZ_ASKED=asked; export ZZ_MADE_UP ZZ_ASKED
     nxin "$ws" run suite-zz-probe:test --outputStyle=static ) && grep -q probe-ran "$tmp/out"; then
  ok "a probe suite run through Nx sees isolated git, bytecode outside the checkout, no color, no timing slot, an empty stdin"
else bad "the probe suite through Nx" "$(grep '^probe:' "$tmp/out") $(grep -v '^$' "$tmp/out" | tail -5) $(errs)"; fi
# The suite's HOME was one of its own, and it is gone.
probehome=$(cat "$ws/tests/probe-home" 2>/dev/null)
[ -n "$probehome" ] && [ "$probehome" != "$HOME" ] && [ ! -e "$probehome" ] \
  && ok "the suite had a HOME of its own, removed after it passed" || bad "the suite's HOME" "it is the caller's, still there, or never written"
rm -f "$ws/tests/probe-home"

echo "== a suite past its deadline is killed with its whole process group"
# A suite that sleeps forever and leaves a background child that sleeps too (which holds Nx's output
# pipe open). Under a 10 s deadline the run must fail long before the suite's own 3000 s, name the
# suite and the deadline, and leave neither process alive. The control is a quick suite under the same
# deadline: it passes. The deadline and the bounds are generous because the elapsed time includes Nx's
# own start, which load stretches (a 3 s deadline failed under load on the work machine).
# Kills PID only while its command line holds MARK. The hanging suite's two processes carry this run's
# scratch directory as an argument.
kill_if_ours() { case $(ps -ww -o command= -p "$1" 2>/dev/null) in *"$2"*) kill -9 "$1" 2>/dev/null ;; esac; }
mark=${tmp##*/}/
# A pid read from a file may be another process's by the time it is killed: one without the mark is
# left (a TERM then ends it, 143), and one with it is killed (137).
sleep 30 & other=$!
perl -e 'sleep 30' "$tmp/own" & own=$!
n=0
while [ "$n" -lt 100 ]; do
  case "$(ps -ww -o command= -p "$other" 2>/dev/null)|$(ps -ww -o command= -p "$own" 2>/dev/null)" in
    sleep*"|perl"*) break ;; esac
  sleep 0.05; n=$((n + 1))
done
kill_if_ours "$other" "$mark"; kill "$other" 2>/dev/null; wait "$other" 2>/dev/null
[ $? -eq 143 ] && ok "the cleanup leaves a pid that is another process now" || bad "the cleanup killed a process it did not start" "$other"
kill_if_ours "$own" "$mark"; wait "$own" 2>/dev/null
[ $? -eq 137 ] && ok "...and kills one of this run" || bad "the cleanup left a process of this run" "$own"
cat > "$ws/tests/test-zz-hang.sh" <<'EOF'
#!/bin/sh
here=$(cd "$(dirname "$0")" && pwd)
[ "$#" -gt 0 ] || exec sh "$0" "$here/leader-mark"
perl -e 'sleep 3000' "$here/child-mark" &
echo $! > "$here/child.pid"
echo $$ > "$here/leader.pid"
printf '%s\n' "$HOME" > "$here/hang-home"
while :; do sleep 1000; done
EOF
printf '#!/bin/sh\nexit 0\n' > "$ws/tests/test-zz-quick.sh"
printf 'test-zz-hang.sh tests/git-isolate.sh\ntest-zz-quick.sh tests/git-isolate.sh\n' >> "$ws/tests/coverage.map"
git -C "$ws" add -A
if ( SUITE_DEADLINE_SECONDS=10 nxin "$ws" run suite-zz-quick:test --skip-nx-cache --outputStyle=static ); then
  ok "a quick suite passes under a 10 s deadline (control)"
else bad "a quick suite under a 10 s deadline" "$(errs)"; fi
# Run in the background under a 90 s watchdog, so a deadline that does not fire fails this check
# instead of hanging the suite.
t0=$(date +%s)
( SUITE_DEADLINE_SECONDS=10 nxin "$ws" run suite-zz-hang:test --skip-nx-cache --outputStyle=static ) &
nxpid=$!
n=0
while kill -0 "$nxpid" 2>/dev/null && [ "$n" -lt 90 ]; do sleep 1; n=$((n + 1)); done
if kill -0 "$nxpid" 2>/dev/null; then kill "$nxpid" 2>/dev/null; wait "$nxpid" 2>/dev/null; rc=0; echo "the watchdog stopped the run: the deadline did not fire" >> "$tmp/err"
else wait "$nxpid"; rc=$?; fi
el=$(( $(date +%s) - t0 ))
[ "$rc" -ne 0 ] && [ "$el" -lt 60 ] && ok "a hanging suite fails within its deadline (rc $rc, ${el}s)" \
  || bad "a hanging suite fails within its deadline" "rc=$rc after ${el}s: $(errs)"
grep -qF 'suite test-zz-hang.sh: exceeded its deadline of 10s' "$tmp/out" "$tmp/err" \
  && ok "the failure names the suite and the deadline" || bad "the failure names the suite and the deadline" "$(tail -5 "$tmp/out")"
alive=""
for f in child leader; do
  pid=$(cat "$ws/tests/$f.pid" 2>/dev/null)
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && alive="$alive $f($pid)"
done
[ -s "$ws/tests/child.pid" ] || alive="$alive (the suite never started)"
[ -z "$alive" ] && ok "neither the suite nor its background child survives" \
  || { bad "no process of the suite survives" "alive:$alive"; for f in child leader; do kill_if_ours "$(cat "$ws/tests/$f.pid" 2>/dev/null)" "$mark"; done; }
hanghome=$(cat "$ws/tests/hang-home" 2>/dev/null)
[ -n "$hanghome" ] && [ "$hanghome" != "$HOME" ] && [ ! -e "$hanghome" ] \
  && ok "the HOME of a suite past its deadline is removed" || bad "the HOME of a suite past its deadline" "it is the caller's, still there, or never written"
rm -f "$ws/tests/hang-home" "$ws/tests/test-zz-hang.sh" "$ws/tests/test-zz-quick.sh" "$ws/tests/child.pid" "$ws/tests/leader.pid"
grep -vE '^(test-zz-hang.sh|test-zz-quick.sh) ' "$ws/tests/coverage.map" > "$tmp/map.ws" && cp "$tmp/map.ws" "$ws/tests/coverage.map"
git -C "$ws" add -A

echo "== a signal that arrives after the suite has ended kills nothing"
# The CPU file is a FIFO nobody reads, so the wrapper stays in its write after it has reaped the suite.
# A pid cannot be made to be reused on demand: the suite's straggler stands for whatever holds the
# group's number then. Both processes are this check's own.
d="$tmp/late"; mkdir -p "$d/cpu"; mkfifo "$d/cpu/s"
SUITE_CPU_DIR="$d/cpu" perl -e "$dlperl" s 60 sh -c 'sleep 30 >/dev/null 2>&1 & echo $! > "$1/straggler"; echo $$ > "$1/leader"' _ "$d" &
wrapper=$!
n=0
while { [ ! -s "$d/leader" ] || kill -0 "$(cat "$d/leader")" 2>/dev/null; } && [ "$n" -lt 30 ]; do sleep 1; n=$((n + 1)); done
sleep 1
kill -TERM "$wrapper" 2>/dev/null
wait "$wrapper"; rc=$?
straggler=$(cat "$d/straggler" 2>/dev/null)
sleep 1
if [ -n "$straggler" ] && kill -0 "$straggler" 2>/dev/null && [ "$rc" -eq 130 ]; then
  ok "the wrapper signals no group once its suite is reaped"; kill "$straggler"
else bad "a signal after the suite ended" "rc=$rc, the process in its group (${straggler:-none}) is gone or the status changed"; fi

echo "== an ALRM that arrives after the suite has ended kills nothing"
# As above, held in the CPU write; opening the FIFO read-write then lets the wrapper go on.
d="$tmp/late-alrm"; mkdir -p "$d/cpu"; mkfifo "$d/cpu/s"
SUITE_CPU_DIR="$d/cpu" perl -e "$dlperl" s 60 sh -c 'sleep 30 >/dev/null 2>&1 & echo $! > "$1/straggler"; echo $$ > "$1/leader"' _ "$d" 2>"$d/err" &
wrapper=$!
n=0
while { [ ! -s "$d/leader" ] || kill -0 "$(cat "$d/leader")" 2>/dev/null; } && [ "$n" -lt 30 ]; do sleep 1; n=$((n + 1)); done
sleep 1
kill -ALRM "$wrapper" 2>/dev/null
sleep 1
exec 3<>"$d/cpu/s"
wait "$wrapper"; rc=$?
exec 3>&-
straggler=$(cat "$d/straggler" 2>/dev/null)
if [ -n "$straggler" ] && kill -0 "$straggler" 2>/dev/null && [ "$rc" -eq 0 ] && ! grep -q 'exceeded its deadline' "$d/err"; then
  ok "no deadline is reported and no group signaled once the suite is reaped"; kill "$straggler"
else bad "an ALRM after the suite ended" "rc=$rc, process in its group: ${straggler:-none}, $(cat "$d/err")"; fi

echo "== a suite's wall and CPU seconds are written where SUITE_CPU_DIR names, and are not in its hash"
# The CPU is spent in a grandchild, so the figure is shown to include what the suite waited for. A
# second run naming another directory replays from the cache, so it writes nothing there: the
# variable is not part of the suite's hash.
cat > "$ws/tests/test-zz-burn.sh" <<'EOF'
#!/bin/sh
sh -c 'perl -e "\$i = 0; \$i++ while \$i < 2e7"'
EOF
printf 'test-zz-burn.sh tests/git-isolate.sh\n' >> "$ws/tests/coverage.map"
git -C "$ws" add -A
cpu1="$tmp/cpu1"; cpu2="$tmp/cpu2"; mkdir -p "$cpu1" "$cpu2"
if SUITE_CPU_DIR="$cpu1" nxin "$ws" run suite-zz-burn:test --outputStyle=static && [ -s "$cpu1/test-zz-burn.sh" ]; then
  read -r w u sy < "$cpu1/test-zz-burn.sh"
  if awk -v w="$w" -v u="$u" -v s="$sy" 'BEGIN { exit !(u + s >= 0.1 && w >= 0.1 && s >= 0) }'; then
    ok "the suite's line holds its wall and its grandchild's CPU seconds ($w $u $sy)"
  else bad "the suite's CPU line" "wall $w user $u system $sy"; fi
else bad "a suite run with SUITE_CPU_DIR writes its line" "$(ls -la "$cpu1") $(errs)"; fi
if SUITE_CPU_DIR="$cpu2" nxin "$ws" run suite-zz-burn:test --outputStyle=static && grep -q 'cache' "$tmp/out" && [ ! -e "$cpu2/test-zz-burn.sh" ]; then
  ok "a run naming another directory replays from the cache and writes nothing there"
else bad "SUITE_CPU_DIR is not in the hash" "$(ls "$cpu2") $(tail -5 "$tmp/out")"; fi
rm -f "$ws/tests/test-zz-burn.sh"
grep -vE '^test-zz-burn.sh ' "$ws/tests/coverage.map" > "$tmp/map.ws" && cp "$tmp/map.ws" "$ws/tests/coverage.map"
git -C "$ws" add -A

echo "== the differential: Nx's reach against the map's own dialect"
# Chosen to cover each way a path can reach a suite: a leaf tool with one suite (plus the
# whole-tree checks), a shared-core file, a tool two suites claim, a path only a `tree` glob (and an
# exemption) matches, a suite file that claims itself, a dot file, and a path nested under a
# directory that a one-level `*` glob (tests/*.sh) must not reach, added to the scratch copy.
mkdir -p "$ws/tests/nested" && : > "$ws/tests/nested/x.sh" && printf 'exempt tests/nested/**\n' >> "$ws/tests/coverage.map" && git -C "$ws" add -A
for p in ${SOURCE_DIR}private_dot_local/bin/executable_hc-status \
         tests/git-isolate.sh \
         ${SOURCE_DIR}private_dot_local/bin/executable_git-clone-worktree \
         setup/chezmoi-safe-apply \
         tests/test-fleet-decl.sh \
         ${SOURCE_DIR}.chezmoiignore \
         tests/nested/x.sh; do
  # The map and Nx also agree on a path that names no file, as one below a wrong source folder does.
  case $p in ${SOURCE_DIR}private_dot_local/*|${SOURCE_DIR}.chezmoiignore)
    [ -e "$ws/$p" ] || bad "$p: below the source folder" "no such file" ;;
  esac
  expect=$(node -e '
    const pl = require(process.argv[1]); const p = process.argv[3];
    const { suites, entries } = pl.readMap(process.argv[2]);
    const hit = new Set(entries.filter((e) => e.kind === "core" && e.re.test(p)).length ? suites : []);
    for (const e of entries) if ((e.kind === "suite" || e.kind === "tree") && e.re.test(p)) hit.add(e.owner);
    if (suites.includes(p.replace(/^tests\//, ""))) hit.add(p.replace(/^tests\//, ""));
    console.log([...hit].map(pl.projectName).sort().join("\n"));' "$plugin" "$ws" "$p" | sort)
  if nxin "$ws" show projects --affected --files="$p"; then
    have=$(names < "$tmp/out")
    if [ "$have" = "$expect" ]; then ok "$p: Nx and the map agree ($(printf '%s\n' "$expect" | sed '/^$/d' | wc -l | tr -d ' ') suites)"
    else bad "$p: Nx and the map disagree" "only one side has: $(printf '%s\n%s\n' "$expect" "$have" | sort | uniq -u | tr '\n' ' ')"; fi
  else
    bad "$p: nx show projects --affected" "$(errs)"
  fi
done

echo "== two suite files naming one project are refused"
# `test-fleet-decl.sh` and `test-fleet-decl.py` are both `suite-fleet-decl`: the second used to replace the first silently,
# and a port passes through exactly that state.
cp "$ws/tests/coverage.map" "$tmp/map.before"
printf '#!/usr/bin/env -S uv run --script\n' > "$ws/tests/test-fleet-decl.py"
printf 'test-fleet-decl.py tests/git-isolate.sh\n' >> "$ws/tests/coverage.map"
if node -e 'require(process.argv[1]).buildProjects(process.argv[2])' "$plugin" "$ws" 2> "$tmp/err"; then
  bad "two suite files naming one project are refused" "the plugin accepted test-fleet-decl.sh and test-fleet-decl.py"
elif grep -qF 'test-fleet-decl.py and test-fleet-decl.sh both name the project suite-fleet-decl' "$tmp/err" \
     || grep -qF 'test-fleet-decl.sh and test-fleet-decl.py both name the project suite-fleet-decl' "$tmp/err"; then
  ok "two suite files naming one project are refused, naming both"
else bad "two suite files naming one project are refused" "failed, but not naming both: $(errs)"; fi
rm -f "$ws/tests/test-fleet-decl.py"; cp "$tmp/map.before" "$ws/tests/coverage.map"

echo "== the mise input: steady across runs, changed by another mise"
# Measured where it acts: Nx's cache directory names each entry by its task's hash, so a run that adds
# no entry hashed what the run before it did. A probe suite in the scratch copy runs three times: twice
# under this PATH (one entry between them: the input is steady), then with a stand-in mise first on
# PATH printing another version (a second entry: the input changed). The runs use their own cache
# directory and scratch mise directories, so a mise the input runs writes nothing of the machine's.
# Without mise installed the first two runs still hold; the third then compares a mise against none.
printf '#!/bin/sh\nexit 0\n' > "$ws/tests/test-zz-hash-probe.sh"
printf 'test-zz-hash-probe.sh tests/git-isolate.sh\n' >> "$ws/tests/coverage.map"
git -C "$ws" add -A
mkdir -p "$ws/.nx/hashcache" "$tmp/stub" "$tmp/mise/config" "$tmp/mise/data" "$tmp/mise/state" "$tmp/mise/cache"
printf '#!/bin/sh\necho "1999.1.1 stand-in"\n' > "$tmp/stub/mise"; chmod +x "$tmp/stub/mise"
hashes() { ls "$ws/.nx/hashcache" | grep -E '^[0-9]+$' | sort | tr '\n' ' '; }
hprobe() { # $1: a directory put first on PATH, or ""
  (NX_CACHE_DIRECTORY="$ws/.nx/hashcache" NX_CACHE_PROJECT_GRAPH=false \
   MISE_CONFIG_DIR="$tmp/mise/config" MISE_DATA_DIR="$tmp/mise/data" \
   MISE_STATE_DIR="$tmp/mise/state" MISE_CACHE_DIR="$tmp/mise/cache" \
   PATH="${1:+$1:}$PATH"
   export NX_CACHE_DIRECTORY NX_CACHE_PROJECT_GRAPH MISE_CONFIG_DIR MISE_DATA_DIR MISE_STATE_DIR MISE_CACHE_DIR PATH
   nxin "$ws" run suite-zz-hash-probe:test --outputStyle=static)
}
if hprobe "" && h1=$(hashes) && hprobe "" && h2=$(hashes) && hprobe "$tmp/stub" && h3=$(hashes); then
  n1=$(printf '%s' "$h1" | wc -w | tr -d ' '); n2=$(printf '%s' "$h2" | wc -w | tr -d ' ')
  n3=$(printf '%s' "$h3" | wc -w | tr -d ' ')
  if [ "$n1" = 1 ] && [ "$h2" = "$h1" ]; then ok "two runs under one mise hash alike ($h1)"
  else bad "two runs under one mise hashed differently" "after run 1: $h1; after run 2: $h2"; fi
  if [ "$n3" = $((n2 + 1)) ]; then ok "a stand-in mise printing another version changes the hash"
  else bad "a stand-in mise printing another version did not add one new hash" "after run 2: $h2; after run 3: $h3"; fi
else bad "the hash probe suite ran" "$(errs)"; fi
rm -f "$ws/tests/test-zz-hash-probe.sh"
grep -v '^test-zz-hash-probe.sh ' "$ws/tests/coverage.map" > "$tmp/map.ws" && cp "$tmp/map.ws" "$ws/tests/coverage.map"
git -C "$ws" add -A

echo "== files outside the tree that a suite judges: a changed one is not replayed"
# Two suites judge files no glob can name (the installed worktrunk plugin and wt; oh-my-zsh's file).
# Each is stood in here by a suite that only passes, run under a made-up home, so a run that adds no
# cache entry would have replayed the pass recorded before the file changed.
ohome="$tmp/outside-home"
omz="$ohome/.oh-my-zsh/oh-my-zsh.sh"
hook="$ohome/.claude/plugins/cache/worktrunk/worktrunk/1/hooks/hooks.json"
mkdir -p "$(dirname "$omz")" "$(dirname "$hook")" "$tmp/wtstub"
echo one > "$omz"; echo one > "$hook"
printf '#!/bin/sh\nexit 0\n' > "$tmp/wtstub/wt"; chmod +x "$tmp/wtstub/wt"
cp "$ws/tests/test-wt-fetch-base.sh" "$tmp/keep.wt"; cp "$ws/tests/test-zshrc-omz-cache.py" "$tmp/keep.omz"
printf '#!/bin/sh\nexit 0\n' > "$ws/tests/test-wt-fetch-base.sh"
printf '#!/bin/sh\nexit 0\n' > "$ws/tests/test-zshrc-omz-cache.py"
git -C "$ws" add -A
# entries <project>: run it, then count the entries in its own cache directory.
entries() {
  (HOME=$ohome PATH="$tmp/wtstub:$PATH"; export HOME PATH; unset ZSHRC_SUITE_OMZ_FILE
   NX_CACHE_DIRECTORY="$ws/.nx/out-$1" NX_CACHE_PROJECT_GRAPH=false
   MISE_CONFIG_DIR="$tmp/mise/config" MISE_DATA_DIR="$tmp/mise/data"
   MISE_STATE_DIR="$tmp/mise/state" MISE_CACHE_DIR="$tmp/mise/cache"
   export NX_CACHE_DIRECTORY NX_CACHE_PROJECT_GRAPH MISE_CONFIG_DIR MISE_DATA_DIR MISE_STATE_DIR MISE_CACHE_DIR
   nxin "$ws" run "$1:test" --outputStyle=static) || return 1
  ls "$ws/.nx/out-$1" | grep -cE '^[0-9]+$'
}
# step <project> <count> <label>
step() {
  got=$(entries "$1")
  if [ "$got" = "$2" ]; then ok "$1: $3"; else bad "$1: $3" "cache entries: ${got:-none}, wanted $2; $(errs)"; fi
}
step suite-wt-fetch-base 1 "a first run records its pass"
step suite-wt-fetch-base 1 "with nothing changed the pass is replayed"
echo two > "$hook"
step suite-wt-fetch-base 2 "a changed plugin file is not replayed"
printf '#!/bin/sh\nexit 0 # another\n' > "$tmp/wtstub/wt"
step suite-wt-fetch-base 3 "another wt is not replayed"
# A version folder that is a link: the suite follows it, so the hash has to as well.
vdir="$ohome/.claude/plugins/cache/worktrunk/worktrunk/1"
mv "$vdir" "$ohome/plugin-kept" && ln -s "$ohome/plugin-kept" "$vdir"
echo three > "$hook"
step suite-wt-fetch-base 4 "a plugin file changed behind a link is not replayed"
echo four > "$hook"
step suite-wt-fetch-base 5 "nor is the next change there"
step suite-zshrc-omz-cache 1 "a first run records its pass"
step suite-zshrc-omz-cache 1 "with nothing changed the pass is replayed"
echo two > "$omz"
step suite-zshrc-omz-cache 2 "a changed oh-my-zsh file is not replayed"
cp "$tmp/keep.wt" "$ws/tests/test-wt-fetch-base.sh"; cp "$tmp/keep.omz" "$ws/tests/test-zshrc-omz-cache.py"
# Two suites get a folder that small_env.py works out from an XDG variable, else from the home. The
# key holds the folder, so another one runs the suite and the default spelled out does not.
for pair in "worktrees-subvolume XDG_CACHE_HOME .cache" "fleet-canonicals XDG_STATE_HOME .local/state"; do
  set -- $pair
  cp "$ws/tests/test-$1.py" "$tmp/keep.xdg"
  printf '#!/bin/sh\nexit 0\n' > "$ws/tests/test-$1.py"
  git -C "$ws" add -A
  unset "$2"
  step "suite-$1" 1 "a first run records its pass"
  export "$2=$ohome/$3"
  step "suite-$1" 1 "$2 naming the default folder replays it"
  export "$2=$ohome/elsewhere"
  step "suite-$1" 2 "$2 naming another folder does not"
  unset "$2"
  cp "$tmp/keep.xdg" "$ws/tests/test-$1.py"
done
git -C "$ws" add -A

echo "== a map the plugin cannot trust makes it throw"
# The plugin reads NX_SUITES_MAP_FOR_TESTS in place of the real map. The control is the unchanged
# map through the same override: it must pass, or the failures below prove nothing about the defect.
trymap() { # $1 label, $2 line appended to a copy of the real map ("" for the control), $3 expected message
  cp "$here/coverage.map" "$tmp/map"
  [ -z "$2" ] || printf '%s\n' "$2" >> "$tmp/map"
  NX_SUITES_MAP_FOR_TESTS="$tmp/map" node -e 'require(process.argv[1]).buildProjects(process.argv[2])' "$plugin" "$root" 2> "$tmp/err"; rc=$?
  if [ -z "$2" ]; then
    [ "$rc" -eq 0 ] && ok "$1" || bad "$1" "$(errs)"
  elif [ "$rc" -eq 0 ]; then
    bad "$1" "the plugin accepted a map with: $2"
  elif grep -qF -- "$3" "$tmp/err"; then ok "$1"
  else bad "$1" "failed, but without '$3': $(errs)"; fi
}
trymap "the unchanged map passes through the override (control)" "" ""
trymap "a glob that matches no tracked file is refused" "test-fleet-decl.sh no/such/file" "matches no tracked file"
trymap "a line naming no suite is refused" "test-nope.sh tests/git-isolate.sh" "names no suite"
trymap "a line with no globs is refused" "test-fleet-decl.sh" "a line with no globs"
trymap "a tree line with no globs is refused" "tree test-fleet-decl.sh" "a line with no globs"
trymap "a glob outside the translated subset is refused" "test-fleet-decl.sh tests/test-fleet-dec[l].sh" "outside the subset"
trymap "an env line naming no suite is refused" "env test-nope.sh ZZ_ASKED" "names no suite"
trymap "an env line with no names is refused" "env test-fleet-decl.sh" "an env line with no names"
trymap "an env line with something that is no variable name is refused" "env test-fleet-decl.sh tests/x" "not a variable name"
trymap "** away from the end of a glob is refused" "test-fleet-decl.sh private_dot_local/**/executable_fleet-decl" "uses **"
# And through Nx, in the scratch copy: the plugin's throw fails the Nx command, with its message,
# rather than leaving a partial graph. Nx's project-graph cache is off so a cached good graph cannot
# mask the bad map.
cp "$ws/tests/coverage.map" "$tmp/map"; printf 'test-fleet-decl.sh no/such/file\n' >> "$tmp/map"
if NX_CACHE_PROJECT_GRAPH=false NX_SUITES_MAP_FOR_TESTS="$tmp/map" nxin "$ws" show projects; then
  bad "Nx fails on a map the plugin refuses" "nx show projects succeeded"
elif grep -qF 'matches no tracked file' "$tmp/err"; then ok "Nx fails on a map the plugin refuses, with the plugin's message"
else bad "Nx fails on a map the plugin refuses" "failed, but without the plugin's message: $(errs)"; fi

echo
if [ "$fail" -eq 0 ]; then echo "PASS ($pass checks)"; exit 0; fi
echo "FAILED: $fail of $((pass + fail))"
exit 1
