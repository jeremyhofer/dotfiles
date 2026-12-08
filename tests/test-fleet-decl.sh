#!/usr/bin/env bash
# Tests for fleet-decl -- the single reader of per-repo fleet declarations.
#
# WHAT IS ACTUALLY AT RISK, which is what these weight toward. Two enforcement tools will depend
# on this program's answers, one of them on the commit path. The dangerous outcome is not a wrong
# value -- that is visible -- it is a program that returns "nothing declared" when it actually
# could not read the record, because a guard consuming that answer silently downgrades itself to
# its default for every repo at once. So the exit-2 arms matter more than the happy path, and the
# suite asserts the DISTINCTION between 1 and 2 rather than just non-zero.
#
# The longest-match arm exists because scopes nest, and first-match would make the answer depend
# on the order somebody happened to write the record in.

_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}   # explicit mktemp templates: macOS mktemp ignores TMPDIR
set -u

HERE="$(cd "$(dirname "$0")/.." && pwd)"
TOOL="$HERE/private_dot_local/bin/executable_fleet-decl"

pass=0; fail=0
ok()  { printf '  ok   %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '  FAIL %s\n       %s\n' "$1" "${2:-}"; fail=$((fail+1)); }

[ -x "$TOOL" ] || { printf 'fleet-decl: not executable at %s\n' "$TOOL"; exit 1; }
command -v yq >/dev/null 2>&1 || { printf 'fleet-decl tests: yq absent, cannot run\n'; exit 1; }

TMP=$(mktemp -d "$_TMP/test-fleet-decl.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT
ROOT="$TMP/Devel"; mkdir -p "$ROOT"
REC="$TMP/rec.yaml"

# The fixture creates real directories because resolution NORMALIZES paths before comparing them,
# and normalizing resolves symlinks and `..` against the filesystem. That is not an implementation
# detail to work around: a scope that is not checked out on this machine genuinely cannot contain
# the repo you are standing in, so "skipped" is the right answer and the fixture must be able to
# express both cases.
mkdir -p "$ROOT/internal/alpha/nested/deeper" "$ROOT/internal/alpha/some-worktree" \
         "$ROOT/internal/plain" "$ROOT/somewhere/unknown"
# A scope reached from OUTSIDE the manifest's own directory, which is how the two chezmoi sources
# are addressed. Joined naively this is "<root>/../outside/thing" -- the right location and the
# wrong string, sharing no prefix with the resolved path, so the repo would silently resolve to
# nothing and fall back to the default.
mkdir -p "$TMP/outside/thing/wt"

cat > "$REC" <<'YAML'
projects:
  alpha:
    path: internal/alpha
    scope: internal/alpha
    leakPrefix: ALPHA
    leakPolicy: private
    url: ssh://forge/alpha.git
    env:
      MIRROR_URL: /mirror/alpha.git
  nested:
    path: internal/alpha/nested
    scope: internal/alpha/nested
    leakPolicy: strict
  withcanon:
    scope: internal/withcanon
    leakPolicy: private
    canonical: demo-canonical
    canonicalIdentity: "the canonical session for demo"
    canonicalLaunchDir: internal/withcanon
    canonicalLaunchModel: fable
    canonicalRemoteControl: false
    canonicalAutostart: false
    canonicalMachines: [hostA, hostB]
  plain:
    path: internal/plain
    scope: internal/plain
    leakPolicy: notes
  outside:
    path: ../outside/thing
    scope: ../outside/thing
    leakPolicy: internal
  upstreamish:
    path: external/thing
    tags: [upstream]
YAML

run() { FLEET_RECORD="$REC" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$@"; }

# --- resolution -------------------------------------------------------------------------------
out=$(run "$ROOT/internal/alpha" leakPrefix 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "ALPHA" ] && ok "reads a declared value" || bad "reads a declared value" "rc=$rc out=$out"

out=$(run "$ROOT/internal/alpha/some-worktree" leakPolicy 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "private" ] \
  && ok "a worktree beneath the scope resolves to the repo" || bad "worktree resolution" "rc=$rc out=$out"

# THE ARM THAT ORDER-DEPENDENCE WOULD BREAK: nested scopes, longest wins.
out=$(run "$ROOT/internal/alpha/nested" leakPolicy 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "strict" ] \
  && ok "a nested scope wins over its parent (longest match)" || bad "longest match" "rc=$rc out=$out"

out=$(run "$ROOT/internal/alpha/nested/deeper" leakPolicy 2>/dev/null); rc=$?
[ "$out" = "strict" ] && ok "a path under the nested scope still resolves to it" || bad "nested depth" "out=$out"

# A DOTTED KEY reaches a nested declaration. Remote URLs live under env:, and a reader that could
# only see top-level keys would force every consumer back to deriving them.
out=$(run "$ROOT/internal/alpha" env.MIRROR_URL 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "/mirror/alpha.git" ] && ok "a dotted key reads a nested value" || bad "dotted key" "rc=$rc out=$out"

out=$(run "$ROOT/internal/alpha" env.MISSING >/dev/null 2>&1; echo $?)
[ "$out" = "1" ] && ok "an absent nested key is exit 1" || bad "absent nested key" "rc=$out"

# A key is interpolated into the query unquoted so its dots separate a path; anything that is not
# an identifier path is refused rather than reaching the query language.
run "$ROOT/internal/alpha" 'x") | .. | ("y' >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "a non-identifier key is refused" || bad "key validation" "rc=$rc"

# STDOUT MUST BE EMPTY WHEN NOTHING IS DECLARED. The reader prints `null` for an absent key, and
# a caller that trusts stdout would write that word into a real config as though it were a value.
out=$(run "$ROOT/internal/plain" leakPrefix 2>/dev/null || true)
[ -z "$out" ] && ok "an absent key prints NOTHING, not the word null" || bad "absent key polluted stdout" "out=[$out]"

out=$(run --fleet nosuch.key 2>/dev/null || true)
[ -z "$out" ] && ok "an absent fleet key prints NOTHING" || bad "absent fleet key polluted stdout" "out=[$out]"

# CANONICAL-KEYED LOOKUPS: the inverse index. A launcher asks "which project declares this name",
# which is the opposite direction from every other read here.
out=$(run --canonicals 2>/dev/null | tr '\n' ' ')
[ "$out" = "demo-canonical " ] && ok "--canonicals lists declared canonicals" || bad "--canonicals" "out=[$out]"
out=$(run --canonical demo-canonical canonicalLaunchModel 2>/dev/null)
[ "$out" = "fable" ] && ok "--canonical reads a key by canonical name" || bad "--canonical" "out=[$out]"
out=$(run --canonical demo-canonical canonicalRemoteControl 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "false" ] && ok "--canonical prints a declared false, exit 0 (not read as absent)" \
  || bad "--canonical false" "rc=$rc out=[$out]"
run --canonical demo-canonical canonicalNoSuchKey >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "--canonical on an undeclared key is still exit 1" || bad "--canonical absent key" "rc=$rc"
out=$(run --canonical-list demo-canonical canonicalMachines 2>/dev/null | tr '\n' ' ')
[ "$out" = "hostA hostB " ] && ok "--canonical-list yields one machine per line" || bad "--canonical-list" "out=[$out]"
out=$(run --canonical demo-canonical canonicalAutostart 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "false" ] && ok "--canonical reads a declared canonicalAutostart: false as false, not absent" \
  || bad "--canonical canonicalAutostart false" "rc=$rc out=[$out]"
run --canonical no-such-canonical canonicalLaunchDir >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "an unknown canonical name is exit 1" || bad "unknown canonical" "rc=$rc"

# THE OUT-OF-ROOT ARM: a scope that leaves the manifest's directory must still resolve.
out=$(run "$TMP/outside/thing/wt" leakPolicy 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "internal" ] \
  && ok "a scope OUTSIDE the manifest root resolves" || bad "out-of-root scope" "rc=$rc out=$out"

# A declared scope with no checkout here is skipped rather than matching by string luck.
cat > "$TMP/ghost.yaml" <<YAML
projects:
  ghost:
    scope: internal/never-cloned
    leakPolicy: private
YAML
FLEET_RECORD="$TMP/ghost.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$ROOT/internal/alpha" leakPolicy >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "a scope not checked out here is skipped, not matched" || bad "ghost scope" "rc=$rc"

# AN ABSOLUTE SCOPE, which the manifest reference allows. Joined onto the root it becomes
# "<root>//abs/path", a directory that does not exist, so the repo was skipped as not checked out
# and resolved to nothing. A record on a machine whose repositories sit outside ~/Devel declares
# them this way.
mkdir -p "$TMP/elsewhere/repo/wt"
cat > "$TMP/abs.yaml" <<YAML
projects:
  absolute:
    scope: $TMP/elsewhere/repo
    leakPolicy: private
YAML
out=$(FLEET_RECORD="$TMP/abs.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$TMP/elsewhere/repo/wt" leakPolicy 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "private" ] \
  && ok "an absolute scope resolves, not joined onto the root" || bad "absolute scope" "rc=$rc out=$out"

# --- the 1-vs-2 distinction, which is the point -------------------------------------------------
run "$ROOT/somewhere/unknown" leakPolicy >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "an unknown repo is exit 1 (no declaration), not 2" || bad "unknown repo rc" "rc=$rc"

run "$ROOT/internal/plain" leakPrefix >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "a known repo missing the key is exit 1" || bad "missing key rc" "rc=$rc"

FLEET_RECORD="$TMP/does-not-exist.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$ROOT/internal/alpha" leakPolicy >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "a MISSING record is exit 2, never 1" || bad "missing record rc" "rc=$rc"

printf 'projects: [this is not a map\n' > "$TMP/broken.yaml"
FLEET_RECORD="$TMP/broken.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$ROOT/internal/alpha" leakPolicy >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "an UNPARSEABLE record is exit 2, never 1" || bad "unparseable record rc" "rc=$rc"

# No yq on PATH must also be exit 2. Resolve the interpreter first: emptying PATH hides the `env`
# in the shebang, which fails 127 and looks exactly like the tool not failing closed. The tool is
# Python, so the interpreter is python3 (a shell reading it would fail with 2 for the wrong reason).
PY_ABS=$(command -v python3)
PATH="$TMP" FLEET_RECORD="$REC" FLEET_DEVEL_ROOT="$ROOT" "$PY_ABS" "$TOOL" "$ROOT/internal/alpha" leakPolicy >/dev/null 2>$TMP/noyq.err; rc=$?
grep -q 'yq is not installed' "$TMP/noyq.err" || rc=99
[ "$rc" -eq 2 ] && ok "no yq on PATH is exit 2" || bad "no yq rc" "rc=$rc"

# --- --project --------------------------------------------------------------------------------
out=$(run --project "$ROOT/internal/alpha/some-worktree" 2>/dev/null)
[ "$out" = "alpha" ] && ok "--project names the record key" || bad "--project" "out=$out"

# A caller path that does not exist cannot be resolved, and that is exit 1 rather than 2: it is a
# statement about that path, not about the record. Fail-closed for a guard either way.
run "$ROOT/internal/alpha/no-such-worktree" leakPolicy >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "a non-existent caller path is exit 1" || bad "non-existent caller path" "rc=$rc"

# A standard clone nests its worktrees at <repo>/.worktrees/<name>, so a session standing in one
# must resolve to the repository's entry through the same scope as the checkout itself.
mkdir -p "$ROOT/internal/std/.worktrees/x/src"
cat > "$TMP/std.yaml" <<'YAML'
projects:
  std:
    path: internal/std
    scope: internal/std
    branch: main
    leakPolicy: private
YAML
out=$(FLEET_RECORD="$TMP/std.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --project "$ROOT/internal/std/.worktrees/x/src" 2>/dev/null); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "std" ] \
  && ok "--project: a path inside a nested .worktrees/ worktree resolves to its repository" \
  || bad "--project nested worktree" "rc=$rc out=[$out]"

# --- --layout: bare container or standard clone, read from the DECLARATION, never from the disk
# (cloning has nothing on disk to inspect yet, and `fleet-repo check` exists to compare the two). Any
# one of three clauses declares a bare container; every other entry is a standard clone. Each clause
# has a fixture that carries it alone, so dropping one clause from the reader turns exactly its arm red.
cat > "$TMP/layout.yaml" <<'YAML'
projects:
  byblock:
    path: c/byblock/main
    container:
      branches: default
  byemptyblock:
    path: c/byemptyblock/main
    container: {}
  byclone:
    path: c/byclone/main
    clone: fleet-repo clone byclone
  bypathclone:
    clone: /opt/bin/fleet-repo clone bypathclone
  bylegacy:
    clone: git-clone-worktree --mani-project bylegacy
  bywt:
    worktrunk:
      layout: bare
  plain:
    path: internal/plain
    branch: main
  ordinaryclone:
    clone: git clone https://x.example/o/r.git r
  mentions:
    clone: echo not-fleet-repo-really
  wtnested:
    worktrunk:
      layout: nested
  nullblock:
    container:
YAML
lay() { FLEET_RECORD="$TMP/layout.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --layout "$@"; }
while IFS='|' read -r p want label; do
  out=$(lay "$p" 2>/dev/null); rc=$?
  [ "$rc" -eq 0 ] && [ "$out" = "$want" ] && ok "--layout: $label -> $want" || bad "--layout: $label" "rc=$rc out=[$out] want=$want"
done <<'CASES'
byblock|bare|a container: block
byemptyblock|bare|an empty container: {} block
byclone|bare|a clone: that runs fleet-repo
bypathclone|bare|a clone: that runs fleet-repo by an absolute path
bylegacy|bare|a clone: that runs git-clone-worktree (the old name)
bywt|bare|worktrunk.layout: bare alone
plain|standard|no container clause at all
ordinaryclone|standard|a clone: that runs plain git clone
mentions|standard|a clone: that only CONTAINS the word (echo not-fleet-repo-really)
wtnested|standard|worktrunk.layout: nested
nullblock|standard|a container: key with no value
CASES
out=$(lay no-such-project 2>/dev/null); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--layout: an undeclared project is exit 1 with nothing printed" || bad "--layout undeclared" "rc=$rc out=[$out]"
FLEET_RECORD="$TMP/broken.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --layout byblock >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "--layout: an unreadable record is exit 2, never a layout" || bad "--layout unreadable" "rc=$rc"
lay 'x") | .. | ("y' >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "--layout: a project name that is not a manifest key is refused (exit 2)" || bad "--layout name validation" "rc=$rc"
lay >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "--layout with no project: usage, exit 2" || bad "--layout usage" "rc=$rc"

# --- --check ----------------------------------------------------------------------------------
run --check >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && ok "--check is clean on a well-formed record" || bad "--check clean" "rc=$rc"

# An upstream clone is somebody else's repo, mirrored not authored, so it is exempt from the
# policy requirement -- but ONLY via the tag, never by having no declarations at all.
cat > "$TMP/untagged.yaml" <<'YAML'
projects:
  stray:
    path: external/stray
YAML
FLEET_RECORD="$TMP/untagged.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "an UNTAGGED project still needs a policy" || bad "untagged exemption leaked" "rc=$rc"

cat > "$TMP/missing-policy.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
YAML
out=$(FLEET_RECORD="$TMP/missing-policy.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"policy-missing"* ]] \
  && ok "--check fails a project with no leakPolicy" || bad "--check policy-missing" "rc=$rc $out"

# A FLEET-ONLY project: it declares a canonical session (or worktrunk settings) and no scope, so
# the leak guard can never resolve a path to it and a policy would govern nothing. Exempt -- but only
# that shape: the untagged path-only project above still needs one.
cat > "$TMP/fleet-only.yaml" <<'YAML'
projects:
  hub:
    path: internal/hub
    canonical: hub-canonical
    canonicalIdentity: hub
    canonicalLaunchDir: internal/hub
    canonicalLaunchModel: opus
    canonicalMachines: [one]
YAML
out=$(FLEET_RECORD="$TMP/fleet-only.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "--check exempts a scope-less project that declares only fleet keys" || bad "--check fleet-only" "rc=$rc $out"
cat > "$TMP/fleet-scoped.yaml" <<'YAML'
projects:
  hub:
    scope: internal/hub
    canonical: hub-canonical
    canonicalIdentity: hub
    canonicalLaunchDir: internal/hub
    canonicalLaunchModel: opus
    canonicalMachines: [one]
YAML
out=$(FLEET_RECORD="$TMP/fleet-scoped.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"policy-missing"* ]] \
  && ok "--check still requires a policy once the project declares a scope" || bad "--check fleet-scoped" "rc=$rc $out"

# THE TYPO ARM. The record silently ignores unknown keys, so a near-miss spelling is invisible to
# every other reader and the guard quietly uses its default. Nothing but this check sees it.
cat > "$TMP/typo.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    leakPolcy: private
YAML
out=$(FLEET_RECORD="$TMP/typo.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"unknown-key"* ]] \
  && ok "--check catches a near-miss key spelling" || bad "--check typo" "rc=$rc $out"

cat > "$TMP/half-canonical.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    canonical: alpha-canonical
YAML
out=$(FLEET_RECORD="$TMP/half-canonical.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"canonical-incomplete"* ]] \
  && ok "--check fails a canonical missing its companions" || bad "--check canonical" "rc=$rc $out"

# --- --projects-with / --entry: the enumeration a GENERATOR needs. Everything above answers a
# question about one path or one canonical; a tool that writes config for every project that
# declares something must ask the inverse, and must still tell "none declare it" (1) from "cannot
# read the record" (2).
cat > "$TMP/wt.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    url: ssh://git@forge.example:3022/team/alpha.git
    worktrunk:
      layout: bare
      bootstrap: true
  beta:
    scope: internal/beta
    leakPolicy: private
YAML
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --projects-with worktrunk 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "alpha" ] && ok "--projects-with lists only declaring projects" || bad "--projects-with" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --projects-with nosuchkey 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--projects-with: none declaring is exit 1, empty" || bad "--projects-with none" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --projects-with worktrunk 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--projects-with: unreadable record is exit 2" || bad "--projects-with unreadable" "rc=$rc"
# --values: one key of every project in one parse, a declared false printed as `false`.
cat > "$TMP/vals.yaml" <<'YAML'
projects:
  alpha:
    path: internal/alpha
    claudeTrust: false
  beta:
    path: internal/beta
  gamma:
    claudeTrust: true
YAML
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values path 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'alpha\tinternal/alpha\nbeta\tinternal/beta')" ] && ok "--values: name and value of every declaring project" || bad "--values path" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values claudeTrust 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'alpha\tfalse\ngamma\ttrue')" ] && ok "--values: a declared false prints as false" || bad "--values claudeTrust" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values nosuchkey 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--values: none declaring is exit 1, empty" || bad "--values none" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values path 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--values: unreadable record is exit 2" || bad "--values unreadable" "rc=$rc"
# --values-keyed: several keys in one parse. Each line is the key, a tab, and one line of what
# `--values <key>` prints for it, keys in the order given, so a caller reads several keys with one
# launch and parses each key's lines exactly as before. Derived from --values itself, so the two
# cannot drift apart unseen.
cat >> "$TMP/vals.yaml" <<'YAML'
  delta:
    env:
      A: one
      B: two
YAML
expect_keyed() {  # the expected output: every line of `--values K`, for each K in turn, prefixed K<tab>
  for k in "$@"; do
    FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values "$k" 2>/dev/null |
      while IFS= read -r line; do printf '%s\t%s\n' "$k" "$line"; done
  done
}
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed path claudeTrust 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'path\talpha\tinternal/alpha\npath\tbeta\tinternal/beta\nclaudeTrust\talpha\tfalse\nclaudeTrust\tgamma\ttrue')" ] &&
  ok "--values-keyed: each key's rows in the order given, the key first" || bad "--values-keyed path claudeTrust" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed claudeTrust nosuchkey path env 2>&1); rc=$?
exp=$(expect_keyed claudeTrust nosuchkey path env)
[ "$rc" -eq 0 ] && [ -n "$exp" ] && [ "$out" = "$exp" ] && printf '%s\n' "$out" | grep -q '^env	' &&
  ok "--values-keyed: equals --values per key, a key nobody declares adds nothing, a map value's every line carries its key" ||
  bad "--values-keyed vs --values" "rc=$rc out=$out exp=$exp"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed path 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(expect_keyed path)" ] && ok "--values-keyed: one key works too" || bad "--values-keyed one key" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed nosuchkey alsonot 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--values-keyed: none declaring any key is exit 1, empty" || bad "--values-keyed none" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed path claudeTrust 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--values-keyed: unreadable record is exit 2" || bad "--values-keyed unreadable" "rc=$rc"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed path 'bad key' 2>/dev/null); rc=$?
[ "$rc" -eq 2 ] && [ -z "$out" ] && ok "--values-keyed: one bad key refuses the whole call, printing nothing" || bad "--values-keyed bad key" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/vals.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-keyed 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--values-keyed: no key is a usage error" || bad "--values-keyed no key" "rc=$rc"
# --decls: several keys of ONE repo in one launch, for leak-guard's commit path. Each key's lines
# are exactly what `<repo-path> <key>` prints, the key and a tab first; the expectation is derived
# from that form, so the two cannot drift apart unseen.
expect_decls() {  # <repo-path> <key>...
  r=$1; shift
  for k in "$@"; do
    v=$(run "$r" "$k" 2>/dev/null) || continue
    printf '%s\n' "$v" | while IFS= read -r l; do printf '%s\t%s\n' "$k" "$l"; done
  done
}
w="$ROOT/internal/alpha/some-worktree"
out=$(run --decls "$w" leakDisable leakPolicy leakPrefix env nosuchkey 2>&1); rc=$?
exp=$(expect_decls "$w" leakDisable leakPolicy leakPrefix env nosuchkey)
[ "$rc" -eq 0 ] && [ -n "$exp" ] && [ "$out" = "$exp" ] && printf '%s\n' "$out" | grep -q '^env	' &&
  ! printf '%s\n' "$out" | grep -q '^leakDisable' &&
  ok "--decls: equals the single-key form per key, an undeclared key adds nothing, a map's every line carries its key" ||
  bad "--decls vs <repo-path> <key>" "rc=$rc out=$out exp=$exp"
# A value of more than one line (a map of two keys): every line carries its key, as the
# single-key form's lines are what follows it.
cat > "$TMP/decls.yaml" <<'YAML'
projects:
  multi:
    path: internal/plain
    scope: internal/plain
    leakPolicy: notes
    env:
      A: one
      B: two
YAML
out=$(FLEET_RECORD="$TMP/decls.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --decls "$ROOT/internal/plain" env leakPolicy 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'env\tA: one\nenv\tB: two\nleakPolicy\tnotes')" ] &&
  ok "--decls: each line of a multi-line value carries its key" || bad "--decls multi-line" "rc=$rc out=$out"
out=$(run --decls "$ROOT/internal/alpha/nested/deeper" leakPolicy leakPrefix 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'leakPolicy\tstrict')" ] &&
  ok "--decls: the repo resolves to its longest scope, as the single-key form does" || bad "--decls nested" "rc=$rc out=$out"
out=$(run --decls "$ROOT/somewhere/unknown" leakPolicy 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--decls: a repo in no project is exit 1, empty" || bad "--decls no project" "rc=$rc out=$out"
out=$(run --decls "$w" nosuchkey alsonot 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--decls: no key declared is exit 1, empty" || bad "--decls none declared" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --decls "$w" leakPolicy 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--decls: unreadable record is exit 2" || bad "--decls unreadable" "rc=$rc"
out=$(run --decls "$w" leakPolicy 'bad key' 2>/dev/null); rc=$?
[ "$rc" -eq 2 ] && [ -z "$out" ] && ok "--decls: one bad key refuses the whole call, printing nothing" || bad "--decls bad key" "rc=$rc out=$out"
out=$(run --decls "$w" 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--decls: no key is a usage error" || bad "--decls no key" "rc=$rc"
# --values-list: one line per item of every project's sequence, flow-style and block-style alike.
cat > "$TMP/lists.yaml" <<'YAML'
projects:
  flow:
    canonicalMachines: [hostA, hostB]
  block:
    canonicalMachines:
      - hostC
      - hostD
  scalar:
    canonicalMachines: hostE
  empty:
    canonicalMachines: []
  mapped:
    canonicalMachines: {k: hostF}
  none:
    path: internal/none
YAML
out=$(FLEET_RECORD="$TMP/lists.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-list canonicalMachines 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'flow\thostA\nflow\thostB\nblock\thostC\nblock\thostD')" ] && ok "--values-list: one line per item, flow and block lists alike, a scalar, a map and an empty list skipped" || bad "--values-list canonicalMachines" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/lists.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-list path 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--values-list: no project with a sequence is exit 1, empty" || bad "--values-list none" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-list canonicalMachines 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--values-list: unreadable record is exit 2" || bad "--values-list unreadable" "rc=$rc"
out=$(FLEET_RECORD="$TMP/lists.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --values-list 'bad key' 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--values-list: a key that is not an identifier path is exit 2" || bad "--values-list bad key" "rc=$rc"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry alpha worktrunk.layout 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "bare" ] && ok "--entry reads a nested key by project name" || bad "--entry" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry beta url 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry: absent key is exit 1 with EMPTY stdout, never 'null'" || bad "--entry absent" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry nosuch url 2>&1); rc=$?
[ "$rc" -eq 1 ] && ok "--entry: unknown project is exit 1" || bad "--entry unknown project" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry 'alpha"x' url 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry: a project name that could escape the query is refused" || bad "--entry injection" "rc=$rc"
out=$(FLEET_RECORD="$TMP/wt.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts a valid worktrunk block" || bad "--check worktrunk valid" "rc=$rc $out"

# The worktrunk block is read by a GENERATOR, which would otherwise have to decide what to do with a
# value it does not understand. Rejecting it here is the one place it can be caught for every caller.
for bad_block in 'layout: sideways' 'bootstrap: maybe' 'bootsrap: true'; do
  cat > "$TMP/wt-bad.yaml" <<YAML
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    worktrunk:
      $bad_block
YAML
  out=$(FLEET_RECORD="$TMP/wt-bad.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
  [ "$rc" -eq 1 ] && [[ "$out" == *"worktrunk"* ]] && ok "--check rejects worktrunk '$bad_block'" || bad "--check worktrunk '$bad_block'" "rc=$rc $out"
done

# worktrunk.bootstrapDirs: the extra directories a new worktree installs after the root, DECLARED
# (never discovered). Meaningful only with bootstrap: true, and each must be a plain relative path:
# wt-config-gen writes them into a TOML string, so a character that would need quoting is refused
# here rather than escaped there.
bd_check() {  # $1 label, $2 the worktrunk block body (lines under `worktrunk:`), $3 expected rc
  cat > "$TMP/wt-bd.yaml" <<YAML
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    worktrunk:
$2
YAML
  out=$(FLEET_RECORD="$TMP/wt-bd.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
  if [ "$rc" -eq "$3" ] && { [ "$3" -eq 0 ] || [[ "$out" == *"[worktrunk-value]"*"bootstrapDirs"* ]]; }; then ok "$1"; else bad "$1" "rc=$rc out=$out"; fi
}
bd_check "--check accepts bootstrapDirs as a flow list with bootstrap: true" "      bootstrap: true
      bootstrapDirs: [frontend, tools/ui]" 0
bd_check "--check accepts bootstrapDirs as a block list with bootstrap: true" "      bootstrap: true
      bootstrapDirs:
        - frontend
        - tools/ui" 0
bd_check "--check refuses bootstrapDirs with bootstrap: false" "      bootstrap: false
      bootstrapDirs: [frontend]" 1
bd_check "--check refuses bootstrapDirs with no bootstrap key" "      layout: bare
      bootstrapDirs: [frontend]" 1
bd_check "--check refuses an absolute bootstrapDirs entry" "      bootstrap: true
      bootstrapDirs: [/etc]" 1
bd_check "--check refuses a bootstrapDirs entry with .." "      bootstrap: true
      bootstrapDirs: [../x]" 1
bd_check "--check refuses a .. segment inside a bootstrapDirs entry" "      bootstrap: true
      bootstrapDirs: [a/../b]" 1
bd_check "--check refuses . as a bootstrapDirs entry (the root is always installed)" "      bootstrap: true
      bootstrapDirs: [.]" 1
bd_check "--check refuses a bootstrapDirs entry with a space" "      bootstrap: true
      bootstrapDirs: ['my dir']" 1
bd_check "--check refuses a bootstrapDirs entry with a quote" "      bootstrap: true
      bootstrapDirs: ['a\"b']" 1
bd_check "--check refuses an empty bootstrapDirs entry" "      bootstrap: true
      bootstrapDirs: ['']" 1
bd_check "--check refuses a non-string bootstrapDirs entry" "      bootstrap: true
      bootstrapDirs: [12]" 1
bd_check "--check refuses bootstrapDirs that is not a list" "      bootstrap: true
      bootstrapDirs: frontend" 1
bd_check "--check refuses an empty bootstrapDirs list" "      bootstrap: true
      bootstrapDirs: []" 1
bd_check "--check refuses a duplicate bootstrapDirs entry" "      bootstrap: true
      bootstrapDirs: [frontend, frontend]" 1
bd_check "setup for --entry-list" "      bootstrap: true
      bootstrapDirs: [frontend, tools/ui]" 0
out=$(FLEET_RECORD="$TMP/wt-bd.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry-list alpha worktrunk.bootstrapDirs 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "frontend
tools/ui" ] && ok "--entry-list reads worktrunk.bootstrapDirs, one per line, in order" || bad "--entry-list bootstrapDirs" "rc=$rc out=$out"

# --- --entry-list: the items of a sequence under a project, one per line. With a third argument,
# the sequence holds maps and that key is read from each item. The reader is for tools that clone
# or update a repository from its entry, so the arms that matter are the ones that keep parallel
# reads aligned (an item lacking the key yields an EMPTY line, not a skipped one) and the exit codes.
cat > "$TMP/list.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    tags: [work, active]
    worktrees:
      - name: main
        path: ../main
      - name: nopath
      - name: dev
        path: ../dev
  beta:
    scope: internal/beta
    leakPolicy: private
    tags: []
YAML
EL() { FLEET_RECORD="$TMP/list.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$@"; }
out=$(EL --entry-list alpha tags 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "work
active" ] && ok "--entry-list: a sequence of scalars, one per line" || bad "--entry-list scalars" "rc=$rc out=$out"
out=$(EL --entry-list alpha worktrees name 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "main
nopath
dev" ] && ok "--entry-list: a key read from each item of a list of maps" || bad "--entry-list item key" "rc=$rc out=$out"
out=$(EL --entry-list alpha worktrees path 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "../main

../dev" ] && ok "--entry-list: an item lacking the key is an EMPTY line, so parallel reads stay aligned" || bad "--entry-list alignment" "rc=$rc out=$out"
out=$(EL --entry-list beta worktrees name 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-list: an absent key is exit 1, empty stdout" || bad "--entry-list absent" "rc=$rc out=$out"
out=$(EL --entry-list beta tags 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-list: an empty sequence is exit 1, empty stdout" || bad "--entry-list empty" "rc=$rc out=$out"
out=$(EL --entry-list alpha scope 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-list: a scalar is not a sequence, exit 1" || bad "--entry-list scalar" "rc=$rc out=$out"
out=$(EL --entry-list nosuch tags 2>&1); rc=$?
[ "$rc" -eq 1 ] && ok "--entry-list: an unknown project is exit 1" || bad "--entry-list unknown project" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry-list alpha tags 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-list: an unreadable record is exit 2" || bad "--entry-list unreadable" "rc=$rc"
out=$(EL --entry-list 'alpha"x' tags 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-list: a project name that could escape the query is refused" || bad "--entry-list injection (project)" "rc=$rc"
out=$(EL --entry-list alpha worktrees 'name|x' 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-list: an item key that could escape the query is refused" || bad "--entry-list injection (item key)" "rc=$rc"
out=$(EL --entry-list alpha 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-list: a missing key argument is a usage error, exit 2" || bad "--entry-list usage" "rc=$rc"

# --- --entry-map: the pairs of a map under a project, <key><TAB><value> one per line, for a tool
# whose declaration is keyed by something other than an identifier (a directory path, which a dotted
# key path cannot address).
cat > "$TMP/map.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    tags: [work]
    dirs:
      seats/one: one.json
      "seats/two words": two.json
  beta:
    scope: internal/beta
    leakPolicy: private
    dirs: {}
YAML
EM() { FLEET_RECORD="$TMP/map.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" "$@"; }
out=$(EM --entry-map alpha dirs 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "$(printf 'seats/one\tone.json\nseats/two words\ttwo.json')" ] \
  && ok "--entry-map: one <key><TAB><value> line per pair, keys that are paths kept whole" || bad "--entry-map pairs" "rc=$rc out=$out"
out=$(EM --entry-map beta dirs 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-map: an empty map is exit 1, empty stdout" || bad "--entry-map empty" "rc=$rc out=$out"
out=$(EM --entry-map alpha tags 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-map: a sequence is not a map, exit 1" || bad "--entry-map sequence" "rc=$rc out=$out"
out=$(EM --entry-map alpha nosuch 2>&1); rc=$?
[ "$rc" -eq 1 ] && [ -z "$out" ] && ok "--entry-map: an absent key is exit 1, empty stdout" || bad "--entry-map absent" "rc=$rc out=$out"
out=$(FLEET_RECORD="$TMP/nope.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry-map alpha dirs 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-map: an unreadable record is exit 2" || bad "--entry-map unreadable" "rc=$rc"
out=$(EM --entry-map 'alpha"x' dirs 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-map: a project name that could escape the query is refused" || bad "--entry-map injection" "rc=$rc"
out=$(EM --entry-map alpha 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "--entry-map: a missing key argument is a usage error, exit 2" || bad "--entry-map usage" "rc=$rc"

# --- --check on the container declaration. `container:` says how a bare container is cloned and
# kept (fleet-repo reads it), and `containerDefaults:` is the fleet-wide default. A value the cloner
# does not understand must be refused where every caller passes through, as for worktrunk above, and
# a near-miss key name is otherwise silently ignored: `branchs: default` would mean "all".
cont_check() {  # $1 = project-level lines (indented under `container:` already), $2 = fleet lines
  { [ -n "${2:-}" ] && printf '%s\n' "$2"
    printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n%s\n' "$1"
  } > "$TMP/cont.yaml"
  FLEET_RECORD="$TMP/cont.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1
}
out=$(cont_check '    commitConvention: own'); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts commitConvention: own" || bad "--check commitConvention own" "rc=$rc $out"
for kind in product tooling; do
  out=$(cont_check "    readoutKind: $kind"); rc=$?
  [ "$rc" -eq 0 ] && ok "--check accepts readoutKind: $kind" || bad "--check readoutKind $kind" "rc=$rc $out"
done
for good in '    container:
      branches: all' '    container:
      branches: default' '    container:
      branches: [main, develop, release/1.0]
      filter: blob:none' '    container:
      filter: blob:none' '    container: {}' '    claudeTrust: false' '    claudeTrust: true' '    canonicalRemoteControl: true' '    canonicalRemoteControl: false' '    canonicalAutostart: true' '    canonicalAutostart: false' '    claudeLocalSettings: claude/projects/alpha.json' '    claudeDirSettings:
      seats/one: claude/projects/alpha-one.json'; do
  out=$(cont_check "$good"); rc=$?
  [ "$rc" -eq 0 ] && ok "--check accepts a container block: $(printf '%s' "$good" | tr -s ' \n' ' ')" || bad "--check container valid" "rc=$rc $out :: $good"
done
out=$(cont_check '    container:
      branches: default' 'containerDefaults:
  branches: default'); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts containerDefaults.branches: default" || bad "--check containerDefaults valid" "rc=$rc $out"
out=$(cont_check '    scope2: x' 'containerDefaults:
  branches: [main, develop]'); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts containerDefaults.branches as a list" || bad "--check containerDefaults list" "rc=$rc $out"
while IFS='|' read -r label block fleet want; do
  block=$(printf '%b' "$block"); fleet=$(printf '%b' "$fleet")
  [ "$fleet" = - ] && fleet=""
  out=$(cont_check "$block" "$fleet"); rc=$?
  [ "$rc" -eq 1 ] && [[ "$out" == *"$want"* ]] && ok "--check refuses $label" || bad "--check $label" "rc=$rc want=$want out=$out"
done <<'CASES'
an unknown branches word|    container:\n      branches: some|-|[container-value] alpha: container.branches
branches containing a non-string|    container:\n      branches: [main, [x]]|-|[container-value] alpha: container.branches
branches containing an empty name|    container:\n      branches: [main, ""]|-|[container-value] alpha: container.branches
a mistyped container key|    container:\n      branchs: default|-|[container-key] alpha: container.branchs
a non-string filter|    container:\n      filter: [blob:none]|-|[container-value] alpha: container.filter
an empty filter|    container:\n      filter: ""|-|[container-value] alpha: container.filter
a container that is not a map|    container: all|-|[container-value] alpha: container must be a map
a near-miss of the container key|    containers:\n      branches: all|-|[unknown-key] alpha: containers
a bad fleet default|    scope2: x|containerDefaults:\n  branches: some|[containerDefaults-value] containerDefaults.branches
a mistyped fleet default key|    scope2: x|containerDefaults:\n  branchs: default|[containerDefaults-key] containerDefaults.branchs
a near-miss of containerDefaults|    scope2: x|containerDefault:\n  branches: default|[unknown-key] fleet: containerDefault
a lower-case claudeTrust|    claudetrust: false|-|[unknown-key] alpha: claudetrust
a snake-case claudeTrust|    claude_trust: false|-|[unknown-key] alpha: claude_trust
a capitalized claudeTrust|    ClaudeTrust: false|-|[unknown-key] alpha: ClaudeTrust
a lower-case claudeLocalSettings|    claudelocalsettings: x.json|-|[unknown-key] alpha: claudelocalsettings
a near-miss of claudeLocalSettings|    claudeLocalSetting: x.json|-|[unknown-key] alpha: claudeLocalSetting
a near-miss of claudeDirSettings|    claudeDirSetting:\n      seats/one: x.json|-|[unknown-key] alpha: claudeDirSetting
claudeDirSettings that is not a map|    claudeDirSettings: x.json|-|[claudeDirSettings-value] alpha: claudeDirSettings must be a map
a claudeDirSettings value that is not a file name|    claudeDirSettings:\n      seats/one: [x.json]|-|[claudeDirSettings-value] alpha: claudeDirSettings.seats/one
an empty claudeDirSettings value|    claudeDirSettings:\n      seats/one: ""|-|[claudeDirSettings-value] alpha: claudeDirSettings.seats/one
a quoted claudeTrust false|    claudeTrust: "false"|-|[claudeTrust-value] alpha: claudeTrust
claudeTrust: no, a string in YAML 1.2|    claudeTrust: no|-|[claudeTrust-value] alpha: claudeTrust
a quoted canonicalRemoteControl true|    canonicalRemoteControl: "true"|-|[canonicalRemoteControl-value] alpha: canonicalRemoteControl
canonicalRemoteControl: yes, a string in YAML 1.2|    canonicalRemoteControl: yes|-|[canonicalRemoteControl-value] alpha: canonicalRemoteControl
a quoted canonicalAutostart|    canonicalAutostart: "false"|-|[canonicalAutostart-value] alpha: canonicalAutostart
canonicalAutostart: maybe, a string|    canonicalAutostart: maybe|-|[canonicalAutostart-value] alpha: canonicalAutostart
canonicalAutostart: no, a string in YAML 1.2|    canonicalAutostart: no|-|[canonicalAutostart-value] alpha: canonicalAutostart
a near-miss of canonicalAutostart|    canonicalAutostar: false|-|[unknown-key] alpha: canonicalAutostar
a near-miss of canonicalRemoteControl|    canonicalRemotecontrol: true|-|[unknown-key] alpha: canonicalRemotecontrol
a near-miss of commitConvention|    commitConventions: own|-|[unknown-key] alpha: commitConventions
a lower-case commitConvention|    commitconvention: own|-|[unknown-key] alpha: commitconvention
a commitConvention value it does not read|    commitConvention: mine|-|[commitConvention-value] alpha: commitConvention
a commitConvention that is not a string|    commitConvention: [own]|-|[commitConvention-value] alpha: commitConvention
a near-miss of readoutKind|    readoutKinds: tooling|-|[unknown-key] alpha: readoutKinds
a lower-case readoutKind|    readoutkind: tooling|-|[unknown-key] alpha: readoutkind
a readoutKind value it does not read|    readoutKind: feature|-|[readoutKind-value] alpha: readoutKind
a capitalized readoutKind value|    readoutKind: Tooling|-|[readoutKind-value] alpha: readoutKind
a readoutKind that is not a string|    readoutKind: [product]|-|[readoutKind-value] alpha: readoutKind
CASES

# liveDataPaths: directories that hold real, non-reproducible data, which every session's sandbox is
# denied writing (a test that ran a real purge script deleted a live database, 2026-11-07). A project
# may declare several. Each must be absolute or ~/-relative and name something narrower than a root,
# because a deny on a whole tree would break every session. --live-data-paths fails CLOSED: a
# guard that silently skipped an invalid entry would leave that data unprotected with nothing said.
cat > "$TMP/live.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    liveDataPaths: ["~/.local/share/alpha/db", "/srv/alpha/state"]
  beta:
    scope: internal/beta
    leakPolicy: private
    liveDataPaths: ["~/.local/share/alpha/db", "~/beta-data"]
  gamma:
    scope: internal/gamma
    leakPolicy: private
YAML
out=$(FLEET_RECORD="$TMP/live.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts liveDataPaths lists of absolute and ~/ paths" || bad "--check on valid liveDataPaths" "rc=$rc $out"
out=$(HOME=/h FLEET_RECORD="$TMP/live.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --live-data-paths 2>&1); rc=$?
want=$(printf '%s\n' /h/.local/share/alpha/db /h/beta-data /srv/alpha/state)
[ "$rc" -eq 0 ] && [ "$out" = "$want" ] \
  && ok "--live-data-paths: every project's paths, ~/ expanded, sorted, each once" || bad "--live-data-paths listing" "rc=$rc out=[$out]"
cat > "$TMP/live-none.yaml" <<'YAML'
projects:
  gamma:
    scope: internal/gamma
    leakPolicy: private
YAML
FLEET_RECORD="$TMP/live-none.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --live-data-paths >/dev/null 2>&1; rc=$?
[ "$rc" -eq 1 ] && ok "--live-data-paths exits 1 when nothing is declared" || bad "--live-data-paths none" "rc=$rc"
FLEET_RECORD="$TMP/broken.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --live-data-paths >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "--live-data-paths exits 2 on an unreadable record" || bad "--live-data-paths unreadable" "rc=$rc"
while IFS='|' read -r label value finding; do
  printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n    liveDataPaths: %s\n' "$value" > "$TMP/live-bad.yaml"
  out=$(FLEET_RECORD="$TMP/live-bad.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
  [ "$rc" -eq 1 ] && [[ "$out" == *"$finding"* ]] && ok "--check refuses liveDataPaths: $label" || bad "--check liveDataPaths: $label" "rc=$rc $out"
  out=$(FLEET_RECORD="$TMP/live-bad.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --live-data-paths 2>&1); rc=$?
  [ "$rc" -eq 2 ] && ok "--live-data-paths fails closed on: $label" || bad "--live-data-paths on $label" "rc=$rc out=[$out]"
done <<'CASES'
a string, not a list|"~/data"|[liveDataPaths-value] alpha: liveDataPaths must be a list
an empty entry|[""]|[liveDataPaths-value] alpha: liveDataPaths entry
a relative path|["data/db"]|[liveDataPaths-value] alpha: liveDataPaths entry
the root|["/"]|[liveDataPaths-value] alpha: liveDataPaths entry
the home directory|["~"]|[liveDataPaths-value] alpha: liveDataPaths entry
the home directory with a slash|["~/"]|[liveDataPaths-value] alpha: liveDataPaths entry
a parent reference|["~/x/../y"]|[liveDataPaths-value] alpha: liveDataPaths entry
a glob|["~/data/*"]|[liveDataPaths-value] alpha: liveDataPaths entry
a number|[42]|[liveDataPaths-value] alpha: liveDataPaths entry
CASES
printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n    liveDatapaths: ["~/x"]\n' > "$TMP/live-typo.yaml"
out=$(FLEET_RECORD="$TMP/live-typo.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"[unknown-key] alpha: liveDatapaths"* ]] && ok "--check flags a near-miss of liveDataPaths" || bad "liveDataPaths typo" "rc=$rc $out"

# kbDomain and canonicalContext: the keys that deliver a project's private knowledge to its sessions.
# kbDomain names one knowledge-base domain; fleet-decl cannot know the kb config's domain list, so it
# checks the SHAPE only (the linker checks membership). canonicalContext is a path to a KB record
# under the KB root, so it must be relative, end in .md, and be free of `..`, `.` and globs.
cat > "$TMP/kb.yaml" <<'YAML'
projects:
  alpha:
    scope: internal/alpha
    leakPolicy: private
    kbDomain: alpha-2
    canonical: alpha-canonical
    canonicalIdentity: the alpha seat
    canonicalLaunchDir: internal/alpha
    canonicalLaunchModel: m
    canonicalMachines: [h]
    canonicalContext: context/seats/alpha-canonical.md
    canonicalLaunchSettings: seats/alpha-canonical.json
  beta:
    scope: internal/beta
    leakPolicy: private
YAML
out=$(FLEET_RECORD="$TMP/kb.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "--check accepts a kbDomain slug and a canonicalContext path" || bad "--check on valid kb keys" "rc=$rc $out"
out=$(FLEET_RECORD="$TMP/kb.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --entry alpha kbDomain 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = alpha-2 ] && ok "--entry reads kbDomain" || bad "--entry kbDomain" "rc=$rc out=[$out]"
out=$(FLEET_RECORD="$TMP/kb.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --canonical alpha-canonical canonicalContext 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = context/seats/alpha-canonical.md ] && ok "--canonical reads canonicalContext" || bad "--canonical canonicalContext" "rc=$rc out=[$out]"
out=$(FLEET_RECORD="$TMP/kb.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --projects-with kbDomain 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = alpha ] && ok "--projects-with kbDomain lists the declaring projects" || bad "--projects-with kbDomain" "rc=$rc out=[$out]"
out=$(FLEET_RECORD="$TMP/kb.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --canonical alpha-canonical canonicalLaunchSettings 2>&1); rc=$?
[ "$rc" -eq 0 ] && [ "$out" = seats/alpha-canonical.json ] && ok "--canonical reads canonicalLaunchSettings" || bad "--canonical canonicalLaunchSettings" "rc=$rc out=[$out]"
while IFS='|' read -r label key value finding; do
  printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n    %s: %s\n' "$key" "$value" > "$TMP/kb-bad.yaml"
  out=$(FLEET_RECORD="$TMP/kb-bad.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
  [ "$rc" -eq 1 ] && [[ "$out" == *"$finding"* ]] && ok "--check refuses $key: $label" || bad "--check $key: $label" "rc=$rc $out"
done <<'CASES'
an uppercase letter|kbDomain|Alpha|[kbDomain-value] alpha: kbDomain
an underscore|kbDomain|alpha_x|[kbDomain-value] alpha: kbDomain
a slash|kbDomain|a/b|[kbDomain-value] alpha: kbDomain
an empty string|kbDomain|""|[kbDomain-value] alpha: kbDomain
a list|kbDomain|[alpha]|[kbDomain-value] alpha: kbDomain
a number|kbDomain|42|[kbDomain-value] alpha: kbDomain
an absolute path|canonicalContext|/etc/x.md|[canonicalContext-value] alpha: canonicalContext
a home path|canonicalContext|"~/x.md"|[canonicalContext-value] alpha: canonicalContext
a parent reference|canonicalContext|a/../b.md|[canonicalContext-value] alpha: canonicalContext
a dot component|canonicalContext|a/./b.md|[canonicalContext-value] alpha: canonicalContext
a glob|canonicalContext|a/*.md|[canonicalContext-value] alpha: canonicalContext
no .md ending|canonicalContext|a/b.txt|[canonicalContext-value] alpha: canonicalContext
an empty string|canonicalContext|""|[canonicalContext-value] alpha: canonicalContext
a list|canonicalContext|[a.md]|[canonicalContext-value] alpha: canonicalContext
an absolute path|canonicalLaunchSettings|/etc/x.json|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
a home path|canonicalLaunchSettings|"~/x.json"|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
a parent reference|canonicalLaunchSettings|a/../b.json|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
a dot component|canonicalLaunchSettings|a/./b.json|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
a glob|canonicalLaunchSettings|a/*.json|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
no .json ending|canonicalLaunchSettings|a/b.md|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
an empty string|canonicalLaunchSettings|""|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
a list|canonicalLaunchSettings|[a.json]|[canonicalLaunchSettings-value] alpha: canonicalLaunchSettings
CASES
printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n    kbDomains: x\n' > "$TMP/kb-typo.yaml"
out=$(FLEET_RECORD="$TMP/kb-typo.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"[unknown-key] alpha: kbDomains"* ]] && ok "--check flags a near-miss of kbDomain" || bad "kbDomain typo" "rc=$rc $out"

# miseTrust and miseIgnore: a project's opt-in to mise trust, and the paths inside it whose mise
# configs are ignored. A repository that COMMITS a mise.toml at its top level, or holds a SOPS
# secrets file there, must declare miseTrust: true trusts it, an explicit false records a decline,
# and a missing key is refused, because an undeclared one fails every shim run that has no terminal
# to approve it, and nothing else says why. The facts are read from
# the checkout at the entry's `path`, so the fixtures are real git repositories. Exported git
# variables are cleared first: inside a hook they name the repository being committed, and the
# fixture setup below would write to it.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
mkrepo() { mkdir -p "$1" && git -C "$1" init -q >/dev/null 2>&1; }
mkrepo "$ROOT/m/tracked";   : > "$ROOT/m/tracked/mise.toml";   git -C "$ROOT/m/tracked" add mise.toml
mkrepo "$ROOT/m/untracked"; : > "$ROOT/m/untracked/mise.toml"
mkrepo "$ROOT/m/nested";    mkdir -p "$ROOT/m/nested/sub"; : > "$ROOT/m/nested/sub/mise.toml"; git -C "$ROOT/m/nested" add sub/mise.toml
mkrepo "$ROOT/m/secrets";   : > "$ROOT/m/secrets/.mise.secrets.sops.json"
mkrepo "$ROOT/m/clean"
mkdir -p "$ROOT/m/broken";  printf 'gitdir: %s/no-such-gitdir\n' "$TMP" > "$ROOT/m/broken/.git"
: > "$ROOT/m/broken/mise.toml"
mkrepo "$TMP/other-repo"    # tracks nothing: the exported-GIT_DIR case below points at it
mise_check() {   # <path> <extra entry lines, \n-separated>: runs --check, sets out and rc
  printf 'projects:\n  alpha:\n    path: %s\n    scope: %s\n    leakPolicy: private\n' "$1" "$1" > "$TMP/mise.yaml"
  [ -z "$2" ] || printf '%b\n' "$2" >> "$TMP/mise.yaml"
  out=$(FLEET_RECORD="$TMP/mise.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
}
while IFS='|' read -r label repo extra want; do
  [ "$extra" = - ] && extra=""
  mise_check "$repo" "$extra"
  if [ "$want" = clean ]; then
    [ "$rc" -eq 0 ] && ok "--check accepts $label" || bad "--check $label" "rc=$rc out=$out"
  else
    [ "$rc" -eq 1 ] && [[ "$out" == *"$want"* ]] && ok "--check refuses $label" || bad "--check $label" "rc=$rc want=$want out=$out"
  fi
done <<'CASES'
a tracked mise.toml with no miseTrust|m/tracked|-|[miseTrust-missing] alpha: m/tracked tracks mise.toml
a tracked mise.toml with miseTrust false, a recorded decline|m/tracked|    miseTrust: false|clean
a tracked mise.toml with miseTrust true|m/tracked|    miseTrust: true|clean
an untracked mise.toml with no miseTrust|m/untracked|-|clean
a mise.toml tracked below the top level with no miseTrust|m/nested|-|clean
a secrets file with no miseTrust|m/secrets|-|[miseTrust-missing] alpha: m/secrets holds .mise.secrets.sops.json
a secrets file with miseTrust true|m/secrets|    miseTrust: true|clean
a secrets file with miseTrust false, a recorded decline|m/secrets|    miseTrust: false|clean
a checkout with neither, and no miseTrust|m/clean|-|clean
a checkout not on this machine|m/absent|-|clean
a checkout whose .git cannot be read|m/broken|-|[miseTrust-unreadable] alpha: m/broken
a quoted miseTrust|m/clean|    miseTrust: "true"|[miseTrust-value] alpha: miseTrust
miseTrust: yes, a string in YAML 1.2|m/clean|    miseTrust: yes|[miseTrust-value] alpha: miseTrust
a quoted miseTrust over a tracked mise.toml|m/tracked|    miseTrust: "true"|[miseTrust-missing] alpha: m/tracked
a valid miseIgnore|m/tracked|    miseTrust: true\n    miseIgnore: [test/fixtures, tools/vendor/x]|clean
miseIgnore without miseTrust true|m/clean|    miseIgnore: [test/fixtures]|[miseIgnore-value] alpha: miseIgnore is read only
miseIgnore that is not a list|m/clean|    miseTrust: true\n    miseIgnore: test/fixtures|[miseIgnore-value] alpha: miseIgnore must be a list
an absolute miseIgnore path|m/clean|    miseTrust: true\n    miseIgnore: [/etc/x]|[miseIgnore-value] alpha: miseIgnore entry '/etc/x'
a home-relative miseIgnore path|m/clean|    miseTrust: true\n    miseIgnore: ["~/x"]|[miseIgnore-value] alpha: miseIgnore entry '~/x'
a miseIgnore path climbing out|m/clean|    miseTrust: true\n    miseIgnore: [../other]|[miseIgnore-value] alpha: miseIgnore entry '../other'
a miseIgnore path with an inner ..|m/clean|    miseTrust: true\n    miseIgnore: [a/../../b]|[miseIgnore-value] alpha: miseIgnore entry 'a/../../b'
a miseIgnore path that is the project itself|m/clean|    miseTrust: true\n    miseIgnore: [.]|[miseIgnore-value] alpha: miseIgnore entry '.'
an empty miseIgnore path|m/clean|    miseTrust: true\n    miseIgnore: [""]|[miseIgnore-value] alpha: miseIgnore entry ''
a globbed miseIgnore path|m/clean|    miseTrust: true\n    miseIgnore: ["fixtures/*"]|[miseIgnore-value] alpha: miseIgnore entry 'fixtures/*'
a miseIgnore entry that is a number|m/clean|    miseTrust: true\n    miseIgnore: [42]|[miseIgnore-value] alpha: miseIgnore entry '42'
a near-miss of miseTrust|m/clean|    misetrust: true|[unknown-key] alpha: misetrust
a capitalized miseIgnore|m/clean|    MiseIgnore: [x]|[unknown-key] alpha: MiseIgnore
a near-miss of miseIgnore|m/clean|    miseIgnored: [x]|[unknown-key] alpha: miseIgnored
CASES
# Inside a git hook git exports GIT_DIR. Pointed at another repository, an unguarded ls-files reads
# THAT index, finds no mise.toml and reports the checkout clean.
mise_check m/tracked ""
out=$(GIT_DIR="$TMP/other-repo/.git" GIT_INDEX_FILE="$TMP/other-repo/.git/index" \
      FLEET_RECORD="$TMP/mise.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"[miseTrust-missing] alpha: m/tracked"* ]] \
  && ok "--check reads the checkout's own index with another repository's GIT_DIR exported" \
  || bad "--check under an exported GIT_DIR" "rc=$rc out=$out"
# An absolute `path` is used as written, not joined onto the Devel root.
printf 'projects:\n  alpha:\n    path: %s\n    leakPolicy: private\n' "$ROOT/m/tracked" > "$TMP/mise-abs.yaml"
out=$(FLEET_RECORD="$TMP/mise-abs.yaml" FLEET_DEVEL_ROOT="$TMP/elsewhere" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 1 ] && [[ "$out" == *"[miseTrust-missing] alpha:"* ]] \
  && ok "--check finds a checkout named by an absolute path" || bad "--check absolute path" "rc=$rc out=$out"
# An entry with no `path` (a fleet-only one) still has its keys read correctly: an empty field in
# the tab-separated rows the check reads must not shift the fields after it.
printf 'projects:\n  hub:\n    canonical: hub-c\n    canonicalIdentity: hub\n    canonicalLaunchDir: x\n    canonicalLaunchModel: m\n    canonicalMachines: [h]\n    miseTrust: true\n    miseIgnore: [fixtures]\n' > "$TMP/mise-nopath.yaml"
out=$(FLEET_RECORD="$TMP/mise-nopath.yaml" FLEET_DEVEL_ROOT="$ROOT" "$TOOL" --check 2>&1); rc=$?
[ "$rc" -eq 0 ] && ok "--check reads miseTrust and miseIgnore on an entry with no path" || bad "--check mise keys without a path" "rc=$rc out=$out"

# A defect inside the tool must read as "unusable" (exit 2, fail closed), never as "declares
# nothing" (exit 1), which a guard would take as permission, and must print nothing on stdout. The
# defect is planted by loading the tool as a module and making its dispatcher raise.
out=$(python3 - "$TOOL" 2>"$TMP/crash.err" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("fleet_decl_under_test", sys.argv[1])
spec = importlib.util.spec_from_loader("fleet_decl_under_test", loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)
def planted(argv):
    m.emit("partial\n")
    raise RuntimeError("planted defect")
m.run = planted
sys.argv = ["fleet-decl", "--canonicals"]
m.main()
PY
); rc=$?
[ "$rc" -eq 2 ] && [ -z "$out" ] && grep -q 'fleet-decl: internal error' "$TMP/crash.err" &&
  ok "an internal error is exit 2 with nothing on stdout" ||
  bad "internal error" "rc=$rc out=$out err=$(cat "$TMP/crash.err")"

# --help: every form the dispatch accepts is named, and help needs neither the record nor yq. The
# list of forms is read from the dispatch itself, so a form added without a help line fails here.
mkdir -p "$TMP/onlypy" && ln -s "$(command -v python3)" "$TMP/onlypy/python3"
for h in --help -h; do
  out=$(PATH="$TMP/onlypy" FLEET_RECORD="$TMP/nope.yaml" "$TOOL" "$h" 2>"$TMP/help.err"); rc=$?
  [ "$rc" -eq 0 ] && [ ! -s "$TMP/help.err" ] && printf '%s\n' "$out" | grep -q 'fleet-decl <repo-path> <key>' &&
    printf '%s\n' "$out" | grep -q 'exit 2' &&
    ok "$h: exit 0 on stdout, with no record and no yq" || bad "$h" "rc=$rc err=$(cat "$TMP/help.err") out=$out"
done
forms=$(grep -oE '^ *(el)?if a == "--[a-z-]+"' "$TOOL" | grep -oE -- '--[a-z-]+')
[ "$(printf '%s\n' "$forms" | wc -l)" -ge 16 ] || bad "--help: the dispatch's forms could not be read" "forms=$forms"
help=$(FLEET_RECORD="$TMP/nope.yaml" "$TOOL" --help 2>/dev/null)
missing=""
for f in $forms; do
  printf '%s\n' "$help" | grep -qE -- "fleet-decl $f( |\$)" || missing="$missing $f"
done
[ -z "$missing" ] && ok "--help: names every form the dispatch accepts" || bad "--help: forms missing" "$missing"
out=$(FLEET_RECORD="$TMP/vals.yaml" "$TOOL" --values 2>&1); rc=$?
[ "$rc" -eq 2 ] && printf '%s\n' "$out" | grep -q -- '--help' && ok "a usage error points at --help" || bad "usage points at --help" "rc=$rc out=$out"

printf '\nfleet-decl: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
