#!/usr/bin/env bash
# Tests for fleet-repo -- making a repository on disk match its entry in the fleet manifest.
#
# THIS SUITE DRIVES ONLY THE COMMAND LINE. It runs `fleet-repo` as a process, against local
# repositories, and reads the result with plain git and the file system -- never a function of the
# tool -- so it survives a later rewrite of the tool in another language unchanged.
#
# WHAT IS AT RISK. The failures worth guarding look like success: a clone that fetched every one of
# thousands of branches because a declaration was not honored; a re-run that "reconciled" by
# deleting a local branch or worktree holding unpushed work; a container built in the wrong place
# because the tool resolved `path` against the directory it was run from; a `check` that reports
# clean while the disk has drifted. The arms for those are the ones that matter most.
#
# ISOLATION. HOME is a scratch directory and GIT_CONFIG_GLOBAL an empty file, so none of the
# machine's hooks, signing or identity settings reach a repository made here. Remotes are `file://`
# urls, which behave like a real transport (a plain path would let `--filter` be silently ignored).
# The mani arm runs a real `mani sync`; it is skipped, with a SKIP line, where mani is not installed.

set -u

HERE="$(cd "$(dirname "$0")/.." && pwd)"
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
TOOL="$HERE/${SOURCE_DIR}private_dot_local/bin/executable_fleet-repo"
DECL="$HERE/${SOURCE_DIR}private_dot_local/bin/executable_fleet-decl"

pass=0; fail=0; skip=0
ok()  { printf '  ok   %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '  FAIL %s\n       %s\n' "$1" "${2:-}"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1" "$2"; fi; }

[ -f "$TOOL" ] || { printf 'fleet-repo: not found at %s\n' "$TOOL"; exit 1; }
command -v yq >/dev/null 2>&1 || { printf 'fleet-repo tests: yq absent, cannot run\n'; exit 1; }

t=${TMPDIR:-/tmp}; t=${t%/}
TMP=$(mktemp -d "$t/test-fr.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT

# fleet-repo, like mani, searches from the current directory up to / for a manifest, and no test can
# fence that search off. So a stray manifest above $TMP, such as a session's scratch file in a shared
# $TMPDIR, is found from every case below and fails the "outside any manifest" cases with a message
# that blames the code. Stop first, naming the file. All four of mani's names are checked, since the
# mani cases near the end search for them too.
d=$(dirname "$TMP")
while :; do
  for n in mani.yaml mani.yml .mani.yaml .mani.yml; do
    if [ -f "$d/$n" ]; then
      printf 'FAIL (environment, not the code): %s sits above this suite'"'"'s temporary directory, and fleet-repo and mani find it from every directory below; remove it, or set TMPDIR to a directory with no manifest above it\n' "$d/$n"
      exit 1
    fi
  done
  [ "$d" = / ] && break
  d=$(dirname "$d")
done

export HOME="$TMP/home"; mkdir -p "$HOME"
export GIT_CONFIG_GLOBAL="$TMP/gitconfig"; : > "$GIT_CONFIG_GLOBAL"
export GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t.invalid
unset FLEET_RECORD FLEET_DEVEL_ROOT XDG_CONFIG_HOME

# The tools under test by their deployed names, for the manifest's `clone:` lines and for mani.
mkdir -p "$TMP/bin"
printf '#!/bin/sh\nexec python3 "%s" "$@"\n' "$TOOL" > "$TMP/bin/fleet-repo"
# fleet-decl is Python with no shell launcher: run by `sh`, its `import` lines start ImageMagick's
# screen grabber, which waits for a click. No case reaches this shim today (fleet-repo reads the
# record in process); it is kept correct for one that does.
printf '#!/bin/sh\nexec python3 "%s" "$@"\n' "$DECL" > "$TMP/bin/fleet-decl"
chmod +x "$TMP/bin/fleet-repo" "$TMP/bin/fleet-decl"; export PATH="$TMP/bin:$PATH"
# clone and update run worktrees-subvolume (from beside fleet-repo) on Linux. A mount table naming no
# file reads to it as "not Linux", so every case does nothing there whatever filesystem TMPDIR is on;
# the subvolume arm below gives it a table of its own.
export WORKTREES_SUBVOLUME_MOUNTINFO="$TMP/no-mount-table"
# update runs its git inside bwrap / sandbox-exec, which cannot start inside a sandbox, and the cases here
# log outside the checkout. So a stand-in that contains nothing: tests/test-fleet-repo-contain.py has that.
python3 -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import contain_stand_in as s; s.install(sys.argv[2])' \
  "$HERE/tests" "$TMP/bin" || exit 1

WS="$TMP/ws"; mkdir -p "$WS"

# --- origins -------------------------------------------------------------------------------------
# A bare repository whose default branch is $2, holding one commit, as file://$TMP/$1.git.
mkorigin() {  # $1 name  $2 default
  git init -q -b "$2" "$TMP/src-$1"
  git -C "$TMP/src-$1" commit -q --allow-empty -m one
  git clone -q --bare "$TMP/src-$1" "$TMP/$1.git"
}
# More branches on a bare origin, all at its default's commit. Written into packed-refs rather than
# created one by one, so a pair differing only in case (Feature/B, feature/b) can exist even on a
# case-insensitive file system, where two loose ref files would be one.
addbranches() {  # $1 name, then branch names
  local n=$1 h; shift
  h=$(git -C "$TMP/$n.git" rev-parse HEAD)
  git -C "$TMP/$n.git" pack-refs --all
  # packed-refs is searched by bisection, so the file must stay sorted by refname.
  { printf '# pack-refs with: peeled fully-peeled sorted \n'
    { grep -v '^#' "$TMP/$n.git/packed-refs"; for b in "$@"; do printf '%s refs/heads/%s\n' "$h" "$b"; done; } \
      | LC_ALL=C sort -k2
  } > "$TMP/$n.git/packed-refs.new" && mv "$TMP/$n.git/packed-refs.new" "$TMP/$n.git/packed-refs"
}
url() { printf 'file://%s/%s.git' "$TMP" "$1"; }

mkorigin oa main;  addbranches oa develop feature release/1        # small: used with `all`
mkorigin ob main;  addbranches ob develop release/1 topic/x Feature/B feature/b   # case pair: never `all`
mkorigin os develop; addbranches os feature

# Readers of the result, in plain git.
rrefs() { git --git-dir="$1/.git" for-each-ref --format='%(refname)' refs/remotes/origin/ | grep -v '^refs/remotes/origin/HEAD$' | sed 's#^refs/remotes/origin/##' | sort | tr '\n' ' ' | sed 's/ $//'; }
lrefs() { git --git-dir="$1/.git" for-each-ref --format='%(refname:short)' refs/heads/ | sort | tr '\n' ' ' | sed 's/ $//'; }
fetchspecs() { git --git-dir="$1/.git" config --get-all remote.origin.fetch | sort | tr '\n' ' ' | sed 's/ $//'; }
upstream() { git -C "$1" rev-parse --abbrev-ref '@{u}' 2>/dev/null; }

FR() { fleet-repo "$@"; }

# --- options -------------------------------------------------------------------------------------
mkdir -p "$TMP/opts"; cd "$TMP/opts" || exit 1
FR --help > "$TMP/out" 2>&1; rc=$?
check "--help: exit 0, its own usage, nothing created" '[ "$rc" = 0 ] && grep -q "fleet-repo clone <project>" "$TMP/out" && [ -z "$(ls -A)" ]'
# This case runs the tool as `sh <file>`: it is the line-2 shell launcher's coverage. Every other case
# runs it with python3 (through the shim above), one process launch where `sh <file>` is two.
sh "$TOOL" -h > "$TMP/out" 2>&1; rc=$?
check "-h: the same" '[ "$rc" = 0 ] && grep -q "fleet-repo clone <project>" "$TMP/out"'
FR clone --help > "$TMP/out" 2>&1; rc=$?
check "clone --help: the same, nothing created" '[ "$rc" = 0 ] && grep -q "fleet-repo clone <project>" "$TMP/out" && [ -z "$(ls -A)" ]'
FR --bogus > "$TMP/out" 2>&1; rc=$?
check "an unknown option: exit 2, refused, never taken as a url, nothing created" '[ "$rc" = 2 ] && grep -q "unknown option" "$TMP/out" && [ -z "$(ls -A)" ]'
FR frobnicate > "$TMP/out" 2>&1; rc=$?
check "an unknown verb: exit 2, named" '[ "$rc" = 2 ] && grep -q "unknown verb" "$TMP/out"'
FR clone --bogus x > "$TMP/out" 2>&1; rc=$?
check "clone: an unknown option is refused too" '[ "$rc" = 2 ] && grep -q "unknown option" "$TMP/out"'
FR clone --url "$(url os)" --filter= emptyfilter > "$TMP/out" 2>&1; rc=$?
check "--filter= with no spec is refused, nothing created" '[ "$rc" = 2 ] && [ ! -e emptyfilter ]'
FR > "$TMP/out" 2>&1; rc=$?
check "no verb: usage, exit 2" '[ "$rc" = 2 ]'

# --- no manifest ---------------------------------------------------------------------------------
mkdir -p "$TMP/nomani/sub"; cd "$TMP/nomani/sub" || exit 1
FR clone ghost > "$TMP/out" 2>&1; rc=$?
check "clone outside any manifest: exit 2 and says there is no manifest, not 'no such project'" \
  '[ "$rc" = 2 ] && grep -q "no manifest" "$TMP/out" && ! grep -q "no such" "$TMP/out" && [ -z "$(ls -A "$TMP/nomani/sub")" ]'
FR check > "$TMP/out" 2>&1; rc=$?
check "check outside any manifest: exit 2" '[ "$rc" = 2 ] && grep -q "no manifest" "$TMP/out"'
FR update > "$TMP/out" 2>&1; rc=$?
check "update outside any manifest: exit 2" '[ "$rc" = 2 ] && grep -q "no manifest" "$TMP/out"'

# --- direct mode (clone --url) -------------------------------------------------------------------
cd "$TMP" || exit 1
FR clone --url "$(url os)" plain >/dev/null 2>&1; rc=$?
check "direct: exit 0" '[ "$rc" = 0 ]'
check "direct: the container's .git is the bare repository itself: a directory, core.bare, no pointer file, no .bare" \
  '[ -d plain/.git ] && [ -f plain/.git/HEAD ] && [ "$(git --git-dir=plain/.git config core.bare)" = true ] && [ ! -e plain/.bare ]'
check "direct: the default branch is read from the remote (develop), not assumed" '[ "$(git -C plain/develop branch --show-current)" = develop ] && [ ! -e plain/main ] && [ ! -e plain/master ]'
check "direct: every branch is fetched (no declaration) and only the default is a local branch" '[ "$(rrefs plain)" = "develop feature" ] && [ "$(lrefs plain)" = develop ]'
check "direct: the default tracks its remote, so a plain git pull works" '[ "$(upstream plain/develop)" = origin/develop ]'
git -C plain/develop branch --unset-upstream 2>/dev/null
FR clone --url "$(url os)" plain >/dev/null 2>&1; rc=$?
check "direct: a re-run exits 0 and repairs a default branch with no upstream" '[ "$rc" = 0 ] && [ "$(upstream plain/develop)" = origin/develop ]'
rm -rf plain/develop; git -C plain worktree prune
FR clone --url "$(url os)" plain >/dev/null 2>&1
check "direct: a re-run re-creates a missing default worktree" '[ -d plain/develop ]'
git -C plain/develop branch keepme
FR clone --url "$(url os)" plain >/dev/null 2>&1
check "direct: a re-run never deletes a local branch of the user's" 'git --git-dir=plain/.git rev-parse -q --verify refs/heads/keepme >/dev/null'
mkdir -p populated; echo keep > populated/notes.txt
FR clone --url "$(url oa)" populated > "$TMP/out" 2>&1; rc=$?
check "a non-empty directory that is not a container is refused, naming the likely cause" \
  '[ "$rc" != 0 ] && [ ! -e populated/.git ] && grep -q "path:" "$TMP/out"'
FR clone --url "$(url ob)" --branches=default dflt >/dev/null 2>&1
check "direct --branches=default: only the default branch comes down" '[ "$(rrefs dflt)" = main ]'
FR clone --url "$(url ob)" --branches=develop,topic/x lst >/dev/null 2>&1
check "direct --branches=a,b: the default plus the named branches" '[ "$(rrefs lst)" = "develop main topic/x" ]'

# --- the fetched set, one arm per form of `branches` --------------------------------------------
cd "$WS" || exit 1
cat > mani.yaml <<EOF
projects:
  fall:
    path: fall/main
    url: $(url oa)
    clone: fleet-repo clone fall
    container:
      branches: all
  fnone:
    path: fnone/main
    url: $(url oa)
    clone: fleet-repo clone fnone
  fdef:
    path: fdef/main
    url: $(url ob)
    clone: fleet-repo clone fdef
    container:
      branches: default
  flist:
    path: flist/main
    url: $(url ob)
    clone: fleet-repo clone flist
    container:
      branches: [develop, release/1]
  fcase:
    path: fcase/main
    url: $(url ob)
    clone: fleet-repo clone fcase
    container:
      branches: [feature/b]
  fwt:
    path: fwt/main
    url: $(url ob)
    clone: fleet-repo clone fwt
    container:
      branches: default
    worktrees:
      - name: topic/x
        path: ../topic-x
      - name: develop
        path: ../develop
EOF
for p in fall fnone fdef flist fcase fwt; do FR clone "$p" > "$TMP/out-$p" 2>&1; eval "rc_$p=\$?"; done
check "branches: all: every branch fetched" '[ "$rc_fall" = 0 ] && [ "$(rrefs fall)" = "develop feature main release/1" ]'
check "branches: all: the refspec is the wildcard, and only the default is a local branch" '[ "$(fetchspecs fall)" = "+refs/heads/*:refs/remotes/origin/*" ] && [ "$(lrefs fall)" = main ]'
check "no container block at all: the fleet default is all" '[ "$rc_fnone" = 0 ] && [ "$(rrefs fnone)" = "develop feature main release/1" ]'
check "branches: default: only the default branch is fetched" '[ "$rc_fdef" = 0 ] && [ "$(rrefs fdef)" = main ] && [ "$(fetchspecs fdef)" = "+refs/heads/main:refs/remotes/origin/main" ]'
check "branches: default: the default branch is still checked out with an upstream" '[ "$(git -C fdef/main branch --show-current)" = main ] && [ "$(upstream fdef/main)" = origin/main ]'
check "branches: [list]: the default plus the listed branches, nothing else" '[ "$rc_flist" = 0 ] && [ "$(rrefs flist)" = "develop main release/1" ]'
check "branches: [list]: only the default is a local branch" '[ "$(lrefs flist)" = main ]'
# The twin is looked for by listing, never by rev-parse: on a case-insensitive file system (macOS)
# rev-parse of Feature/B finds the loose ref file feature/b and reports it present.
check "case-differing branches: the declared one arrives, its case twin does not" '[ "$(rrefs fcase)" = "feature/b main" ] && ! git --git-dir=fcase/.git for-each-ref --format="%(refname)" refs/remotes/origin | grep -qx refs/remotes/origin/Feature/B'
check "case-differing branches: undeclared, neither of the pair is fetched (default)" '! git --git-dir=fdef/.git rev-parse -q --verify refs/remotes/origin/Feature/B >/dev/null && ! git --git-dir=fdef/.git rev-parse -q --verify refs/remotes/origin/feature/b >/dev/null'
check "worktrees: a branch named there is fetched although branches is default" '[ "$rc_fwt" = 0 ] && [ "$(rrefs fwt)" = "develop main topic/x" ]'
check "worktrees: each gets a worktree at its declared path, relative to path:" '[ "$(git -C fwt/topic-x branch --show-current)" = topic/x ] && [ "$(git -C fwt/develop branch --show-current)" = develop ]'
check "worktrees: each has an upstream" '[ "$(upstream fwt/topic-x)" = origin/topic/x ] && [ "$(upstream fwt/develop)" = origin/develop ]'
check "worktrees: they share the container's .git" '[ "$(cd fwt/topic-x && git rev-parse --path-format=absolute --git-common-dir)" = "$(cd fwt && pwd -P)/.git" ]'
FR clone fwt > "$TMP/out" 2>&1; rc=$?
check "worktrees: a re-run is idempotent" '[ "$rc" = 0 ] && grep -q "already present" "$TMP/out"'
git -C fwt/topic-x branch --unset-upstream; rm -rf fwt/develop; git -C fwt worktree prune
FR clone fwt > "$TMP/out" 2>&1
check "worktrees: a re-run repairs a missing upstream and re-creates a deleted worktree" '[ "$(upstream fwt/topic-x)" = origin/topic/x ] && [ "$(git -C fwt/develop branch --show-current)" = develop ]'

# Files a new worktree needs that git does not carry: the default worktree's .worktreeinclude lists
# them, and a worktree fleet-repo creates gets a copy -- the listed ones only, never other ignored
# files, and nothing at all without a list. The list itself is untracked and excluded, the shape a
# repository nobody may commit to uses. Needs wt, whose copy the tool uses.
if command -v wt >/dev/null 2>&1; then
  printf 'local.properties\n.worktreeinclude\nbuild/\n' >> fwt/.git/info/exclude
  printf 'sdk.dir=/opt/sdk\n' > fwt/main/local.properties
  mkdir -p fwt/main/build; printf 'x\n' > fwt/main/build/out
  printf 'local.properties\n' > fwt/main/.worktreeinclude
  rm -rf fwt/develop; git -C fwt worktree prune
  FR clone fwt > "$TMP/out" 2>&1; rc=$?
  check "worktreeinclude: a new worktree gets the listed file from the default worktree" \
    '[ "$rc" = 0 ] && [ "$(cat fwt/develop/local.properties 2>/dev/null)" = "sdk.dir=/opt/sdk" ]'
  check "worktreeinclude: an ignored file it does not list is not copied" '[ ! -e fwt/develop/build ]'
  check "worktreeinclude: an existing worktree is left alone" '[ ! -e fwt/topic-x/local.properties ]'
  rm -f fwt/main/.worktreeinclude; rm -rf fwt/develop; git -C fwt worktree prune
  FR clone fwt > "$TMP/out" 2>&1; rc=$?
  check "worktreeinclude: without a list nothing is copied, and nothing is said" \
    '[ "$rc" = 0 ] && [ -d fwt/develop ] && [ ! -e fwt/develop/local.properties ] && ! grep -qi worktreeinclude "$TMP/out"'
  # A failing copy warns and does not fail the clone: the worktree is still made.
  printf 'local.properties\n' > fwt/main/.worktreeinclude
  mkdir -p "$TMP/failwt"; printf '#!/bin/sh\nexit 1\n' > "$TMP/failwt/wt"; chmod +x "$TMP/failwt/wt"
  rm -rf fwt/develop; git -C fwt worktree prune
  PATH="$TMP/failwt:$PATH" FR clone fwt > "$TMP/out" 2>&1; rc=$?
  check "worktreeinclude: a failed copy is a warning, not a failed clone" \
    '[ "$rc" = 0 ] && [ -d fwt/develop ] && grep -q "could not copy the files listed" "$TMP/out"'
  rm -f fwt/main/.worktreeinclude
else
  printf '  SKIP worktreeinclude arm: wt is not installed\n'
fi

# A branch name git cannot hold is skipped by name, apart from one the remote merely lacks: each is
# reported with its own reason, the rest of the declared set still comes down, and the exit is 1.
cat > mani.yaml <<EOF
projects:
  fbadname:
    path: fbadname/main
    url: $(url ob)
    clone: fleet-repo clone fbadname
    container:
      branches: [develop, 'a..b', 'x.lock', 'gone/branch']
EOF
FR clone fbadname > "$TMP/out" 2>&1; rc=$?
check "an invalid branch name in the declared list is skipped as invalid, one that is merely absent as absent; exit 1, the rest fetched" \
  '[ "$rc" = 1 ] && grep -q "^fleet-repo: WARNING: .a\.\.b. is not a valid branch name; skipped" "$TMP/out" && grep -q "^fleet-repo: WARNING: .x\.lock. is not a valid branch name; skipped" "$TMP/out" && grep -q "^fleet-repo: WARNING: branch gone/branch is declared but does not exist on the remote; skipped" "$TMP/out" && [ "$(rrefs fbadname)" = "develop main" ]'

# A declared worktree whose branch is not on the remote is cut from the remote's default branch; its
# cases, in both layouts, are in the "a branch that is not on the remote" section below.

# --- fleet default -------------------------------------------------------------------------------
mkdir -p "$TMP/ws2"; cd "$TMP/ws2" || exit 1
cat > mani.yaml <<EOF
containerDefaults:
  branches: default
projects:
  dnone:
    path: dnone/main
    url: $(url ob)
    clone: fleet-repo clone dnone
  dover:
    path: dover/main
    url: $(url ob)
    clone: fleet-repo clone dover
    container:
      branches: [develop]
EOF
FR clone dnone >/dev/null 2>&1; FR clone dover >/dev/null 2>&1
check "containerDefaults.branches applies to an entry with no container block" '[ "$(rrefs dnone)" = main ]'
check "an entry's own branches overrides the fleet default" '[ "$(rrefs dover)" = "develop main" ]'

# --- reconcile -----------------------------------------------------------------------------------
cd "$WS" || exit 1
rec_manifest() {  # $1 = branches line, $2 = worktrees block (may be empty)
  cat > mani.yaml <<EOF
projects:
  rec:
    path: rec/main
    url: $(url ob)
    clone: fleet-repo clone rec
    container:
      branches: $1
$2
EOF
}
rec_manifest '[develop]' ''
FR clone rec >/dev/null 2>&1
check "reconcile: starting point is the default plus develop" '[ "$(rrefs rec)" = "develop main" ]'
rec_manifest '[develop, release/1, topic/x]' ''
FR clone rec > "$TMP/out" 2>&1; rc=$?
check "reconcile: branches added to the declaration are fetched on the next run" '[ "$rc" = 0 ] && [ "$(rrefs rec)" = "develop main release/1 topic/x" ] && [ "$(fetchspecs rec | tr " " "\n" | grep -c refs/heads)" = 4 ]'
# develop gets a worktree (and with it a local branch), release/1 a local branch with none, and then
# neither is declared any more. Git itself refuses to delete a branch that is checked out, so only
# the second proves the tool does not delete a local branch.
git -C rec worktree add -q ../rec-dev develop 2>/dev/null || git -C rec worktree add -q "$WS/rec/develop" develop
git --git-dir=rec/.git branch --quiet mine origin/release/1
git --git-dir=rec/.git branch --quiet release/1 origin/release/1
rec_manifest '[]' ''
FR clone rec > "$TMP/out" 2>&1; rc=$?
check "reconcile: a branch dropped from the declaration loses its refspec and remote-tracking ref" \
  '[ "$rc" = 0 ] && [ "$(rrefs rec)" = main ] && [ "$(fetchspecs rec)" = "+refs/heads/main:refs/remotes/origin/main" ]'
check "reconcile: a local branch and a worktree for a dropped branch are REPORTED" 'grep -q "kept local branch release/1" "$TMP/out" && grep -q "kept local branch develop" "$TMP/out" && grep -q "kept worktree" "$TMP/out"'
check "reconcile: ...and NOT deleted" 'git --git-dir=rec/.git rev-parse -q --verify refs/heads/release/1 >/dev/null && git --git-dir=rec/.git rev-parse -q --verify refs/heads/develop >/dev/null && [ -d "$WS/rec/develop" -o -d "$WS/rec-dev" ]'
check "reconcile: an unrelated local branch is untouched" 'git --git-dir=rec/.git rev-parse -q --verify refs/heads/mine >/dev/null'
rec_manifest 'all' ''
FR clone rec >/dev/null 2>&1
check "reconcile: moving to all replaces the per-branch refspecs with the wildcard and fetches the rest" \
  '[ "$(fetchspecs rec)" = "+refs/heads/*:refs/remotes/origin/*" ] && git --git-dir=rec/.git rev-parse -q --verify refs/remotes/origin/topic/x >/dev/null'
rec_manifest 'default' ''
FR clone rec >/dev/null 2>&1
check "reconcile: moving from all to default drops every other remote-tracking ref" '[ "$(rrefs rec)" = main ] && [ "$(fetchspecs rec)" = "+refs/heads/main:refs/remotes/origin/main" ]'

# --- filter --------------------------------------------------------------------------------------
# A big file committed long ago and since deleted stays on the server; a blobless clone never
# downloads it, yet the checkout and later pulls still work.
git init -q -b main "$TMP/src-big"
head -c 200000 /dev/urandom > "$TMP/src-big/old.bin"; git -C "$TMP/src-big" add -A; git -C "$TMP/src-big" commit -qm old
git -C "$TMP/src-big" rm -q old.bin; echo current > "$TMP/src-big/now.txt"; git -C "$TMP/src-big" add -A; git -C "$TMP/src-big" commit -qm now
git clone -q --bare "$TMP/src-big" "$TMP/big.git"; git -C "$TMP/big.git" config uploadpack.allowFilter true
cat > mani.yaml <<EOF
projects:
  filt:
    path: filt/main
    url: $(url big)
    clone: fleet-repo clone filt
    container:
      filter: blob:none
  unfilt:
    path: unfilt/main
    url: $(url big)
    clone: fleet-repo clone unfilt
EOF
FR clone filt > "$TMP/out" 2>&1; rc=$?
check "filter: a declared filter on a fresh clone: exit 0, default branch checked out" '[ "$rc" = 0 ] && [ "$(cat filt/main/now.txt 2>/dev/null)" = current ]'
nmissing=$(git -C filt/main rev-list --objects --all --missing=print 2>/dev/null | grep -c '^?' || true)
check "filter: the deleted old file was never downloaded" '[ "${nmissing:-0}" -ge 1 ]'
check "filter: the remote is recorded as the promisor, so git fetches on demand" '[ "$(git --git-dir=filt/.git config remote.origin.promisor)" = true ]'
echo more > "$TMP/src-big/now.txt"; git -C "$TMP/src-big" commit -qam more; git -C "$TMP/src-big" push -q "$TMP/big.git" main
git -C filt/main pull -q --ff-only > "$TMP/out" 2>&1
check "filter: git pull --ff-only still updates it" '[ "$(cat filt/main/now.txt)" = more ]'
FR clone unfilt >/dev/null 2>&1
cat > mani.yaml <<EOF
projects:
  unfilt:
    path: unfilt/main
    url: $(url big)
    clone: fleet-repo clone unfilt
    container:
      filter: blob:none
EOF
FR clone unfilt > "$TMP/out" 2>&1; rc=$?
check "filter: declared on an EXISTING unfiltered container: reported, not applied, exit 0" \
  '[ "$rc" = 0 ] && grep -q "not applied" "$TMP/out" && [ "$(git --git-dir=unfilt/.git config remote.origin.promisor 2>/dev/null)" != true ]'
cat > mani.yaml <<EOF
projects:
  over:
    path: over/main
    url: $(url big)
    clone: fleet-repo clone over
EOF
FR clone over --filter=blob:none >/dev/null 2>&1
check "filter: --filter= on the command line applies to a project with none declared" '[ "$(git --git-dir=over/.git config remote.origin.promisor 2>/dev/null)" = true ]'

# --- where path is resolved ----------------------------------------------------------------------
cat > mani.yaml <<EOF
projects:
  sub:
    path: deep/er/develop
    url: $(url os)
    clone: fleet-repo clone sub
EOF
mkdir -p "$WS/some/subdir"; cd "$WS/some/subdir" || exit 1
FR clone sub > "$TMP/out" 2>&1; rc=$?
check "path is resolved against the manifest's directory, not the current one (run from a subdirectory)" \
  '[ "$rc" = 0 ] && [ -d "$WS/deep/er/.git" ] && [ -d "$WS/deep/er/develop" ] && [ ! -e "$WS/some/subdir/deep" ] && [ -z "$(ls -A "$WS/some/subdir")" ]'
cd "$TMP" || exit 1
FLEET_RECORD="$WS/mani.yaml" FR clone sub > "$TMP/out" 2>&1; rc=$?
check "FLEET_RECORD names the manifest when no mani.yaml is above the current directory" '[ "$rc" = 0 ] && grep -q "already present" "$TMP/out"'

# --- which manifest file is found ----------------------------------------------------------------
# mani v0.32.1, measured 2026-11-23: the nearest directory holding any of its four names wins, and
# within one directory the order is mani.yaml, mani.yml, .mani.yaml, .mani.yml. fleet-repo must pick
# the same file, or it acts on a manifest mani is not using. Each manifest below declares the same
# project with a different path, so the directory created names the file that was read. HOME holds
# no Devel/mani.yaml, so a name the tool does not know fails with "no manifest" rather than passing.
mfile() {  # $1 file  $2 path for project `pick`
  cat > "$1" <<EOF
projects:
  pick:
    path: $2/develop
    url: $(url os)
    clone: fleet-repo clone pick
EOF
}
for n in .mani.yaml .mani.yml; do
  d="$TMP/names-only${n//./-}"; mkdir -p "$d"; cd "$d" || exit 1
  mfile "$n" "via${n//./-}"
  FR clone pick > "$TMP/out" 2>&1; rc=$?
  check "a manifest named only $n is found, as mani finds it" "[ \"\$rc\" = 0 ] && [ -d \"$d/via${n//./-}/develop\" ]"
done
d="$TMP/names-order"; mkdir -p "$d"; cd "$d" || exit 1
mfile .mani.yaml via-dot-yaml; mfile .mani.yml via-dot-yml
FR clone pick > "$TMP/out" 2>&1; rc=$?
check "in one directory .mani.yaml wins over .mani.yml, as in mani" '[ "$rc" = 0 ] && [ -d via-dot-yaml/develop ] && [ ! -e via-dot-yml ]'
d="$TMP/names-nearest"; mkdir -p "$d/child"; mfile "$d/mani.yaml" via-parent; mfile "$d/child/.mani.yml" via-child
cd "$d/child" || exit 1
FR clone pick > "$TMP/out" 2>&1; rc=$?
check "the nearest directory wins: a .mani.yml below a mani.yaml is the one read, as in mani" \
  '[ "$rc" = 0 ] && [ -d "$d/child/via-child/develop" ] && [ ! -e "$d/via-parent" ]'
d="$TMP/names-none"; mkdir -p "$d"; cd "$d" || exit 1
FR clone pick > "$TMP/out" 2>&1; rc=$?
check "no manifest anywhere: exit 2, the message names all four file names" \
  '[ "$rc" = 2 ] && grep -q "mani.yaml, mani.yml, .mani.yaml or .mani.yml" "$TMP/out"'
cd "$TMP" || exit 1

# A path naming the container: the directory above must not become a repository.
mkdir -p "$TMP/ws3"; echo keep > "$TMP/ws3/notes"; cd "$TMP/ws3" || exit 1
cat > mani.yaml <<EOF
projects:
  toplevel:
    path: c4
    url: $(url oa)
    clone: fleet-repo clone toplevel
EOF
FR clone toplevel > "$TMP/out" 2>&1; rc=$?
check "path naming the container: refused, the directory above is NOT made a repository" '[ "$rc" != 0 ] && [ ! -e "$TMP/ws3/.git" ]'
cat > mani.yaml <<EOF
projects:
  mismatch:
    path: c3/main
    url: $(url os)
    clone: fleet-repo clone mismatch
EOF
FR clone mismatch > "$TMP/out" 2>&1
check "wrong default in path: warned, and the real default is created instead" 'grep -q "default branch is develop" "$TMP/out" && [ -d c3/develop ] && [ ! -e c3/main ]'

# --- update --------------------------------------------------------------------------------------
cd "$WS" || exit 1
git init -q -b main "$TMP/src-up"; git -C "$TMP/src-up" commit -q --allow-empty -m one; git -C "$TMP/src-up" branch develop
git clone -q --bare "$TMP/src-up" "$TMP/up.git"
cat > mani.yaml <<EOF
projects:
  up:
    path: up/main
    url: $(url up)
    scope: up
    clone: fleet-repo clone up
    container:
      branches: default
    worktrees:
      - name: develop
        path: ../develop
EOF
FR clone up >/dev/null 2>&1
git clone -q "$TMP/up.git" "$TMP/pusher"
git -C "$TMP/pusher" commit -q --allow-empty -m two-main; git -C "$TMP/pusher" push -q origin main
git -C "$TMP/pusher" checkout -q develop; git -C "$TMP/pusher" commit -q --allow-empty -m two-dev; git -C "$TMP/pusher" push -q origin develop
cd "$WS/up/main" || exit 1
FR update > "$TMP/out" 2>&1; rc=$?
check "update, run inside a repository: both worktrees fast-forwarded, exit 0" \
  '[ "$rc" = 0 ] && [ "$(git -C "$WS/up/main" rev-parse HEAD)" = "$(git -C "$TMP/pusher" rev-parse origin/main)" ] && [ "$(git -C "$WS/up/develop" rev-parse HEAD)" = "$(git -C "$TMP/pusher" rev-parse origin/develop)" ]'
check "update: one line per worktree says what happened" '[ "$(grep -c "fast-forwarded" "$TMP/out")" = 2 ]'
cd "$WS" || exit 1
FR update --project up > "$TMP/out" 2>&1; rc=$?
check "update --project, nothing new: exit 0, says up to date" '[ "$rc" = 0 ] && [ "$(grep -c "already up to date" "$TMP/out")" = 2 ]'
git -C "$WS/up/develop" commit -q --allow-empty -m local-only
git -C "$TMP/pusher" commit -q --allow-empty -m three-dev; git -C "$TMP/pusher" push -q origin develop
git -C "$TMP/pusher" checkout -q main; git -C "$TMP/pusher" commit -q --allow-empty -m three-main; git -C "$TMP/pusher" push -q origin main
before_dev=$(git -C "$WS/up/develop" rev-parse HEAD)
FR update --project up > "$TMP/out" 2>&1; rc=$?
check "update: a diverged worktree is held and named, and a hold is not a failure: exit 0" '[ "$rc" = 0 ] && grep -q "up/develop: develop held: diverged, 1 ahead and 1 behind" "$TMP/out"'
check "update: ...it is left as it was, and the other worktree still moved" \
  '[ "$(git -C "$WS/up/develop" rev-parse HEAD)" = "$before_dev" ] && [ "$(git -C "$WS/up/main" rev-parse HEAD)" = "$(git -C "$TMP/pusher" rev-parse origin/main)" ]'
# A worktree on a detached HEAD has no branch to move: said, skipped, and not a failure.
git -C "$WS/up/develop" checkout -q --detach
FR update --project up > "$TMP/out" 2>&1; rc=$?
check "update: a worktree on a detached HEAD is reported and held, and the exit stays 0" \
  '[ "$rc" = 0 ] && grep -q "up/develop: held: detached HEAD" "$TMP/out" && grep -q "up/main: main already up to date" "$TMP/out"'
git -C "$WS/up/develop" checkout -q develop
cd "$TMP/nomani" || exit 1
FLEET_RECORD="$WS/mani.yaml" FR update > "$TMP/out" 2>&1; rc=$?
check "update from a directory no entry's scope contains: exit 2, says how to name one" '[ "$rc" = 2 ] && grep -q -- "--project" "$TMP/out"'

# --- update's guard --------------------------------------------------------------------------------
# update moves a checkout only when nothing in it could be lost or changed under someone: it holds one
# that is dirty, mid-operation, locked, detached, on a branch other than the declared one, or ahead
# and behind (diverged), and says why on its line. A hold is a report, never a failure (exit 0).
# Each condition is planted ALONE on a clean checkout one commit behind, seen to hold it, then
# removed and seen to let it move, so each case shows that its own condition is what held it.
GD="$TMP/guard"; mkdir -p "$GD"
git init -q -b main "$TMP/src-gd"; printf 'one\n' > "$TMP/src-gd/f"
git -C "$TMP/src-gd" add f; git -C "$TMP/src-gd" commit -q -m one; git -C "$TMP/src-gd" branch develop
git clone -q --bare "$TMP/src-gd" "$TMP/gd.git"
cat > "$GD/mani.yaml" <<EOM
projects:
  gd:
    path: gd
    url: $(url gd)
    branch: main
    worktrees:
      - name: develop
        path: .worktrees/develop
EOM
cd "$GD" || exit 1
FR clone gd >/dev/null 2>&1
git clone -q "$TMP/gd.git" "$TMP/pusher-gd"
gd_push() { git -C "$TMP/pusher-gd" checkout -q "$1" && git -C "$TMP/pusher-gd" commit -q --allow-empty -m "$2" && git -C "$TMP/pusher-gd" push -q origin "$1"; }
# Against the pusher's branch, never the tree's own @{u}: that moves only on a fetch, so a run that
# never fetched would read as current.
at_upstream() { [ "$(git -C "$1" rev-parse HEAD)" = "$(git -C "$TMP/pusher-gd" rev-parse "$2")" ]; }
gdir=$(git -C gd rev-parse --absolute-git-dir)

gd_push main dirty; before=$(git -C gd rev-parse HEAD); printf 'two\n' > gd/f
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: an uncommitted change to a tracked file holds the checkout: exit 0, not moved, said why" \
  '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: main held: uncommitted changes to tracked files (f; a stopped update may have written them), 1 behind" "$TMP/out"'
check "guard: ...and the change is still there" '[ "$(cat gd/f)" = two ]'
git -C gd add f
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: a staged change holds it too" \
  '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: main held: uncommitted changes" "$TMP/out"'
git -C gd reset -q --hard
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: ...with the change gone, it moves" '[ "$rc" = 0 ] && at_upstream gd main && grep -q "/gd: main fast-forwarded" "$TMP/out"'

# Untracked files are not a reason to hold: git refuses a fast-forward that would overwrite one.
gd_push main untracked; printf 'x\n' > gd/scratch.txt
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: an untracked file does not hold it: it moves and the file stays" \
  '[ "$rc" = 0 ] && at_upstream gd main && [ -f gd/scratch.txt ]'
rm -f gd/scratch.txt

# An operation in progress, each by the state file git leaves in the git directory. Planted as the
# file alone, so the hold cannot come from the dirty tree a real conflicted merge would also leave.
for st in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD BISECT_LOG rebase-merge rebase-apply; do
  gd_push main "op-$st"; before=$(git -C gd rev-parse HEAD)
  case $st in rebase-*) mkdir "$gdir/$st" ;; *) git -C gd rev-parse HEAD > "$gdir/$st" ;; esac
  FR update --project gd > "$TMP/out" 2>&1; rc=$?
  check "guard: $st (an operation in progress) holds it" \
    '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: main held: .* in progress ($st), 1 behind" "$TMP/out"'
  rm -rf "${gdir:?}/$st"
  FR update --project gd > "$TMP/out" 2>&1; rc=$?
  check "guard: ...with $st gone, it moves" '[ "$rc" = 0 ] && at_upstream gd main'
done

gd_push main lock; before=$(git -C gd rev-parse HEAD); : > "$gdir/index.lock"
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: an index.lock holds it" \
  '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: main held: index.lock present" "$TMP/out"'
rm -f "$gdir/index.lock"
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: ...with index.lock gone, it moves" '[ "$rc" = 0 ] && at_upstream gd main'

# A branch other than the declared one: the checkout (declared by the entry's branch:) and a
# worktree (declared by its name), each on a branch that tracks the declared upstream and is behind.
git -C gd switch -q -c side --track origin/main; gd_push main other; before=$(git -C gd rev-parse HEAD)
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: the checkout on a branch other than the declared one is held" \
  '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: side held: not the declared branch main, 1 behind" "$TMP/out"'
git -C gd switch -q main; git -C gd branch -q -D side
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: ...back on main, it moves" '[ "$rc" = 0 ] && at_upstream gd main'
W=gd/.worktrees/develop
git -C "$W" switch -q -c side-dev --track origin/develop; gd_push develop other-dev; before=$(git -C "$W" rev-parse HEAD)
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: a worktree on a branch other than its declared one is held" \
  '[ "$rc" = 0 ] && [ "$(git -C "$W" rev-parse HEAD)" = "$before" ] && grep -q "/develop: side-dev held: not the declared branch develop, 1 behind" "$TMP/out"'
git -C "$W" switch -q develop; git -C "$W" branch -q -D side-dev
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: ...back on develop, it moves" '[ "$rc" = 0 ] && at_upstream "$W" develop'

# Commits of its own: ahead alone is said and left; ahead and behind is held as diverged.
git -C gd commit -q --allow-empty -m local
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: a checkout ahead and not behind: exit 0, says how far ahead" \
  '[ "$rc" = 0 ] && grep -q "/gd: main already up to date, 1 ahead of its upstream" "$TMP/out"'
gd_push main diverge; before=$(git -C gd rev-parse HEAD)
FR update --project gd > "$TMP/out" 2>&1; rc=$?
check "guard: ahead and behind is held as diverged" \
  '[ "$rc" = 0 ] && [ "$(git -C gd rev-parse HEAD)" = "$before" ] && grep -q "/gd: main held: diverged, 1 ahead and 1 behind" "$TMP/out"'
git -C gd reset -q --hard '@{u}'

# --all: every declared repository cloned on this machine, in turn; one that cannot fetch is named
# and does not stop the rest (it sorts first, so a pass that stopped at it would leave gd behind),
# and one not cloned here is said and skipped.
git init -q -b main "$TMP/src-broken"; git -C "$TMP/src-broken" commit -q --allow-empty -m one
git clone -q --bare "$TMP/src-broken" "$TMP/broken.git"
cat >> "$GD/mani.yaml" <<EOM
  broken:
    path: broken
    url: $(url broken)
    branch: main
  absent:
    path: absent
    url: $(url absent)
    branch: main
EOM
FR clone broken >/dev/null 2>&1
# update takes the remote's address from the record, so the record is what names a place that is not there
sed -i.bak "s#url: $(url broken)\$#url: file://$TMP/nowhere.git#" "$GD/mani.yaml" && rm "$GD/mani.yaml.bak"
gd_push main all
cd "$TMP/nomani" || exit 1
FLEET_RECORD="$GD/mani.yaml" FR update --all > "$TMP/out" 2>&1; rc=$?
check "update --all: a repository that cannot fetch is named, nothing in it moves, and the exit is 1" \
  '[ "$rc" = 1 ] && grep -q "^broken: fetch failed" "$TMP/out"'
check "update --all: ...the others are still updated" 'at_upstream "$GD/gd" main'
check "update --all: a declared repository not cloned here is said and skipped" 'grep -q "^absent: not cloned here" "$TMP/out"'
FLEET_RECORD="$GD/mani.yaml" FR update --all --project gd > "$TMP/out" 2>&1; rc=$?
check "update --all with --project: refused, exit 2" '[ "$rc" = 2 ]'

# --batch: nothing the run starts may prompt, since a timer or a seat's start has no one to answer.
# A stub ssh records what git ran it with, and the environment it ran in.
unset GIT_SSH_COMMAND GIT_SSH
mkdir -p "$TMP/sshstub"
cat > "$TMP/sshstub/ssh" <<'EOS'
#!/bin/sh
printf '%s|%s|%s\n' "${GIT_TERMINAL_PROMPT-unset}" "${SSH_ASKPASS_REQUIRE-unset}" "$*" >> "$SSHLOG"
exit 255
EOS
chmod +x "$TMP/sshstub/ssh"
cd "$GD" || exit 1
cp mani.yaml "$TMP/gd-mani.yaml"
sed -i.bak "s#url: $(url gd)\$#url: ssh://git@forge.invalid/gd.git#" mani.yaml && rm mani.yaml.bak
: > "$TMP/ssh.log"
SSHLOG="$TMP/ssh.log" PATH="$TMP/sshstub:$PATH" FR update --batch --project gd > "$TMP/out" 2>&1; rc=$?
check "update --batch: ssh runs with BatchMode=yes, so it never asks for a passphrase" 'grep -q "BatchMode=yes" "$TMP/ssh.log"'
check "update --batch: ...git's terminal prompt and ssh's askpass are off" 'grep -q "^0|never|" "$TMP/ssh.log"'
check "update --batch: ...and the failed fetch is said, exit 1" '[ "$rc" = 1 ] && grep -q "^gd: fetch failed" "$TMP/out"'
: > "$TMP/ssh.log"
SSHLOG="$TMP/ssh.log" PATH="$TMP/sshstub:$PATH" FR update --project gd > "$TMP/out" 2>&1
check "update without --batch: ssh runs as configured, no BatchMode added" '[ -s "$TMP/ssh.log" ] && ! grep -q "BatchMode" "$TMP/ssh.log"'
: > "$TMP/ssh.log"
SSHLOG="$TMP/ssh.log" GIT_SSH_COMMAND="$TMP/sshstub/ssh -p 2222" FR update --batch --project gd > "$TMP/out" 2>&1
check "update --batch: a GIT_SSH_COMMAND already set is kept, with BatchMode added to it" \
  'grep -q -- "-p 2222 -o BatchMode=yes" "$TMP/ssh.log"'
cp "$TMP/gd-mani.yaml" mani.yaml
cd "$WS" || exit 1

# --- check ---------------------------------------------------------------------------------------
cd "$WS" || exit 1
chk_manifest() {  # $1 = the project's url
  cat > mani.yaml <<EOF
projects:
  chk:
    path: chk/main
    url: $1
    clone: fleet-repo clone chk
    container:
      branches: [develop]
    worktrees:
      - name: develop
        path: ../develop
EOF
}
chk_manifest "$(url ob)"
FR clone chk >/dev/null 2>&1
FR check > "$TMP/out" 2>&1; rc=$?
check "check: a container that matches its declaration exits 0" '[ "$rc" = 0 ] && grep -q "match their declarations" "$TMP/out"'
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check <project>: the same, by name" '[ "$rc" = 0 ]'

git -C chk/develop branch --unset-upstream
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: a missing upstream is drift (exit 1, named)" '[ "$rc" = 1 ] && grep -q "^\[no-upstream\] chk" "$TMP/out"'
FR clone chk >/dev/null 2>&1

mv chk/develop chk/develop.away
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: a missing worktree is drift" '[ "$rc" = 1 ] && grep -q "^\[missing-worktree\] chk" "$TMP/out"'
mv chk/develop.away chk/develop

git --git-dir=chk/.git remote set-branches --add origin topic/x
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: refspecs that differ from the declared set are drift, naming the difference" '[ "$rc" = 1 ] && grep -q "^\[refspec-drift\] chk" "$TMP/out" && grep -q "topic/x" "$TMP/out"'
git --git-dir=chk/.git config --fixed-value --unset-all remote.origin.fetch "+refs/heads/topic/x:refs/remotes/origin/topic/x"
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: and clean again once the refspec is removed" '[ "$rc" = 0 ]'

# An OLD-shape container (the git data in .bare behind a `gitdir: ./.bare` pointer file) must keep
# working through every verb, so a machine can update the base before it converts anything. The
# fixture is the new container turned back into the old shape by hand.
toold() {  # $1 container, then its worktree directories
  local c=$1; shift
  mv "$c/.git" "$c/.bare"; printf 'gitdir: ./.bare\n' > "$c/.git"
  git --git-dir="$c/.bare" worktree repair "$@" >/dev/null 2>&1
}
toold chk chk/main chk/develop
check "old shape (fixture): .bare is the repository and .git is the pointer file" \
  '[ -f chk/.git ] && [ "$(cat chk/.git)" = "gitdir: ./.bare" ] && [ -f chk/.bare/HEAD ]'
FR check chk > "$TMP/out" 2>&1; rc=$?
check "old shape: check reports old-layout (exit 1) and nothing else" \
  '[ "$rc" = 1 ] && grep -q "^\[old-layout\] chk" "$TMP/out" && [ "$(grep -c "^\[" "$TMP/out")" = 1 ]'
check "old shape: check prints the three conversion commands for THIS container, and says to run them with nothing using it" \
  'grep -Eq "^    rm .*/chk/\.git$" "$TMP/out" && grep -Eq "^    mv .*/chk/\.bare .*/chk/\.git$" "$TMP/out" && grep -Eq "^    git -C .*/chk/\.git worktree repair$" "$TMP/out" && grep -q "nothing running" "$TMP/out" && grep -q "memory store" "$TMP/out" && grep -q "folder is closed" "$TMP/out"'
git -C chk/develop branch --unset-upstream
FR clone chk > "$TMP/out" 2>&1; rc=$?
check "old shape: clone reconciles it in place (exit 0, upstream repaired) and does not convert it" \
  '[ "$rc" = 0 ] && [ "$(upstream chk/develop)" = origin/develop ] && [ -f chk/.git ] && [ -d chk/.bare ]'
git clone -q "$TMP/ob.git" "$TMP/pusher-ob"
git -C "$TMP/pusher-ob" checkout -q develop; git -C "$TMP/pusher-ob" commit -q --allow-empty -m old-shape-dev; git -C "$TMP/pusher-ob" push -q origin develop
FR update --project chk > "$TMP/out" 2>&1; rc=$?
check "old shape: update fast-forwards a worktree (exit 0)" \
  '[ "$rc" = 0 ] && grep -q "chk/develop: develop fast-forwarded" "$TMP/out" && [ "$(git -C chk/develop rev-parse HEAD)" = "$(git -C "$TMP/pusher-ob" rev-parse HEAD)" ]'
FR check chk > "$TMP/out" 2>&1
grep -E '^    (rm|mv|git -C) ' "$TMP/out" | sed 's/^    //' > "$TMP/convert.sh"
check "old shape: the printed commands are exactly three" '[ "$(awk "END{print NR}" "$TMP/convert.sh")" = 3 ]'
sh "$TMP/convert.sh" >/dev/null 2>&1; rc=$?
FR check chk > "$TMP/out" 2>&1; rc2=$?
check "old shape: running the printed commands converts it: check is clean, worktrees work, no .bare left" \
  '[ "$rc" = 0 ] && [ "$rc2" = 0 ] && [ ! -e chk/.bare ] && [ -d chk/.git ] && git -C chk/develop status >/dev/null 2>&1 && git -C chk/main status >/dev/null 2>&1'

mkdir -p "$HOME/.config/worktrunk"; printf '[projects."other.example/org/else"]\n' > "$HOME/.config/worktrunk/config.toml"
chk_manifest https://code.example.org/org/chk.git
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: a container the generated worktrunk config has no table for is drift" '[ "$rc" = 1 ] && grep -q "^\[worktrunk-missing\] chk" "$TMP/out"'
printf '[projects."code.example.org/org/chk"]\n' >> "$HOME/.config/worktrunk/config.toml"
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: ...and clean once wt-config-gen has written one" '[ "$rc" = 0 ]'
# worktrunk keeps a scheme URL's port in its key (0.82), so a table keyed without it matches nothing.
chk_manifest ssh://git@code.example.org:3022/org/chk.git
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: a port URL whose table is keyed without the port is drift" '[ "$rc" = 1 ] && grep -q "^\[worktrunk-missing\] chk: .*code.example.org:3022/org/chk" "$TMP/out"'
printf '[projects."code.example.org:3022/org/chk"]\n' >> "$HOME/.config/worktrunk/config.toml"
FR check chk > "$TMP/out" 2>&1; rc=$?
check "check: ...and clean with the port in the key" '[ "$rc" = 0 ]'
rm -rf "$HOME/.config"
chk_manifest "$(url ob)"

mkdir -p plainone/main; git init -q -b main plainone/main
cat > mani.yaml <<EOF
projects:
  nocont:
    path: nocont/main
    url: $(url os)
    clone: fleet-repo clone nocont
  plainone:
    path: plainone/main
    url: $(url os)
    container:
      branches: default
  skipped:
    path: skipped/main
    url: $(url os)
    sync: false
    container:
      branches: default
  notacontainer:
    path: notacontainer
    url: $(url os)
    clone: git clone $(url os) notacontainer
EOF
FR check > "$TMP/out" 2>&1; rc=$?
check "check: nothing on disk where a container is declared is drift" '[ "$rc" = 1 ] && grep -q "^\[no-container\] nocont" "$TMP/out"'
check "check: a plain clone where a container is declared is drift" 'grep -q "^\[plain-clone\] plainone" "$TMP/out"'
check "check: an entry with sync: false is not drift; an entry declaring no container is not examined" '! grep -q skipped "$TMP/out" && ! grep -q notacontainer "$TMP/out"'
printf 'projects: [\n' > mani.yaml
FR check > "$TMP/out" 2>&1; rc=$?
check "check: an unreadable manifest is exit 2, never 'clean'" '[ "$rc" = 2 ] && ! grep -q "match their declarations" "$TMP/out"'
FR clone anything > "$TMP/out" 2>&1; rc=$?
check "clone: an unreadable manifest is exit 2 as well" '[ "$rc" = 2 ]'

# --- standard clones -----------------------------------------------------------------------------
# The fleet layout: an ordinary clone at `path`, checked out on the branch mani's `branch:` key names,
# with worktrees nested at <path>/.worktrees/<name>. An entry is standard unless it declares a
# container (`fleet-decl --layout`). `dom/` stands for a domain directory such as internal/, which
# always holds other things already; the half-changed-entry arm depends on that.
mkorigin st main; addbranches st develop feature
mkorigin su main; addbranches su develop
SW="$TMP/std"; mkdir -p "$SW/dom"; echo keep > "$SW/dom/README"; cd "$SW" || exit 1
cat > mani.yaml <<EOF
projects:
  sfresh:
    path: dom/sfresh
    url: $(url st)
    branch: main
  sdev:
    path: dom/sdev
    url: $(url st)
    branch: develop
  snob:
    path: dom/snob
    url: $(url st)
  snowt:
    path: dom/snowt
    url: $(url st)
    branch: develop
  sfailwt:
    path: dom/sfailwt
    url: $(url st)
    branch: develop
  ssingle:
    path: dom/ssingle
    url: $(url st)
    branch: develop
    single_branch: true
  swt:
    path: dom/swt
    url: $(url st)
    branch: main
    worktrees:
      - name: feature
        path: .worktrees/feature
  scont:
    path: dom/scont
    url: $(url st)
    branch: main
    worktrees:
      - name: feature
        path: .worktrees/feature
  shalf:
    path: dom/shalf
    url: $(url st)
    branch: main
    clone: fleet-repo clone shalf
  supd:
    path: dom/supd
    url: $(url su)
    branch: main
    worktrees:
      - name: develop
        path: .worktrees/develop
EOF
FR clone sfresh > "$TMP/out" 2>&1; rc=$?
check "standard: a fresh clone is ordinary: .git a directory, not bare, on the declared branch with an upstream, nothing made beside it" \
  '[ "$rc" = 0 ] && [ -d dom/sfresh/.git ] && [ "$(git -C dom/sfresh rev-parse --is-bare-repository)" = false ] && [ "$(git -C dom/sfresh branch --show-current)" = main ] && [ "$(upstream dom/sfresh)" = origin/main ] && [ "$(ls -A dom | LC_ALL=C sort | tr "\n" " ")" = "README sfresh " ]'
FR clone sdev > "$TMP/out" 2>&1; rc=$?
check "standard: branch: develop is honored where the remote's default is main" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/sdev branch --show-current)" = develop ] && [ "$(upstream dom/sdev)" = origin/develop ]'
# worktrunk finds its default branch by guessing (a local main, else the remote's), so a checkout on
# a branch other than the remote's default, with no local copy of the default, leaves it expecting a
# branch that is not there. The tool pins the declared branch in the clone's own git config
# (`wt config state default-branch set`), and only then.
wtdef() { git -C "$1" config --get worktrunk.default-branch 2>/dev/null; }
if command -v wt >/dev/null 2>&1; then
  check "standard: a declared branch that is not the remote's default is set as worktrunk's default branch" \
    '[ "$(wtdef dom/sdev)" = develop ]'
  check "standard: ...a single-branch clone too, whose origin/HEAD does not exist to be read" \
    '! git -C dom/ssingle symbolic-ref -q refs/remotes/origin/HEAD >/dev/null 2>&1 && FR clone ssingle >/dev/null 2>&1 && [ "$(wtdef dom/ssingle)" = develop ]'
  check "standard: a declared branch equal to the remote's default sets nothing" '[ -z "$(wtdef dom/sfresh)" ]'
  FR clone snob > "$TMP/out" 2>&1; rc=$?
  check "standard: no branch: declared sets nothing" '[ "$rc" = 0 ] && [ -z "$(wtdef dom/snob)" ]'
  # wt hidden: a PATH holding every tool on this one but wt, the first of each name winning as on
  # PATH. Linked by one python3: a shell loop made one `ln` launch per executable, 3,693 here and
  # about 30 s on a managed Mac that charges about 8 ms per launch from a system path (2026-12-05).
  mkdir -p "$TMP/nowt"
  python3 -I - "$TMP/nowt" <<'NOWT'
import os, sys
out = sys.argv[1]
for d in os.environ.get("PATH", "").split(os.pathsep):
    try:
        names = sorted(os.listdir(d)) if d else []
    except OSError:
        continue
    for n in names:
        f, t = os.path.join(d, n), os.path.join(out, n)
        if n == "wt" or n.startswith(".") or os.path.lexists(t):
            continue
        if os.access(f, os.X_OK):
            os.symlink(f, t)
NOWT
  PATH="$TMP/nowt" FR clone snowt > "$TMP/out" 2>&1; rc=$?
  check "standard: wt not installed: the clone still succeeds (exit 0), warns, and sets nothing" \
    '! PATH="$TMP/nowt" command -v wt >/dev/null && [ "$rc" = 0 ] && [ -d dom/snowt/.git ] && grep -qi "wt is not installed" "$TMP/out" && [ -z "$(wtdef dom/snowt)" ]'
  mkdir -p "$TMP/failwt2"; printf '#!/bin/sh\nexit 1\n' > "$TMP/failwt2/wt"; chmod +x "$TMP/failwt2/wt"
  PATH="$TMP/failwt2:$PATH" FR clone sfailwt > "$TMP/out" 2>&1; rc=$?
  check "standard: wt failing is a reported problem (exit 1) and the clone is still in place" \
    '[ "$rc" = 1 ] && [ -d dom/sfailwt/.git ] && grep -q "WARNING: .*default-branch" "$TMP/out"'
else
  printf '  SKIP worktrunk default-branch arm: wt is not installed\n'
fi
FR clone swt > "$TMP/out" 2>&1; rc=$?
check "standard: a declared worktree is NESTED at <path>/.worktrees/<name>, on its branch, with an upstream, sharing <path>/.git" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/swt/.worktrees/feature branch --show-current)" = feature ] && [ "$(upstream dom/swt/.worktrees/feature)" = origin/feature ] && [ "$(cd dom/swt/.worktrees/feature && git rev-parse --path-format=absolute --git-common-dir)" = "$(cd dom/swt && pwd -P)/.git" ] && [ ! -e dom/.worktrees ]'

# The checkout is whatever its owner left it on: a re-run reports a branch that differs from the
# declaration and never switches it, because a switch could carry or strand someone's work.
git -C dom/sfresh checkout -q develop
git -C dom/sfresh branch --unset-upstream main
FR clone sfresh > "$TMP/out" 2>&1; rc=$?
check "standard: a re-run on a checkout someone switched: exit 0, the mismatch reported, NOT switched back" \
  '[ "$rc" = 0 ] && grep -q "is on develop" "$TMP/out" && [ "$(git -C dom/sfresh branch --show-current)" = develop ]'
check "standard: ...and the removed upstream of the declared branch is repaired" \
  '[ "$(git -C dom/sfresh rev-parse --abbrev-ref main@{u} 2>/dev/null)" = origin/main ]'

# A bare container where a standard clone is declared is refused UNTOUCHED: changing it over is a
# deliberate, documented procedure, never something a re-run does on the way past.
FR clone --url "$(url st)" dom/scont >/dev/null 2>&1
snap() { (cd "$1" && ls -A | LC_ALL=C sort; git --git-dir=.git for-each-ref --format='%(refname) %(objectname) %(upstream)'; git --git-dir=.git config --list --local); }
before=$(snap dom/scont)
FR clone scont > "$TMP/out" 2>&1; rc=$?
check "standard: a bare container at a standard entry's path: exit 1, named as a bare container" \
  '[ "$rc" = 1 ] && grep -q "bare container" "$TMP/out" && grep -q "dom/scont" "$TMP/out"'
check "standard: ...its listing, refs and config are exactly as before" '[ "$(snap dom/scont)" = "$before" ]'

# Half a manifest change: the repository root already in path:, the container's clone: still there.
# It reads as a container, whose directory is path's parent, a domain directory that already holds
# files, so nothing is made anywhere.
before=$(ls -A dom | LC_ALL=C sort)
FR clone shalf > "$TMP/out" 2>&1; rc=$?
check "standard: a half-changed entry (root path:, container clone: kept) is refused and nothing is created" \
  '[ "$rc" = 1 ] && [ ! -e dom/shalf ] && [ ! -e dom/.git ] && [ "$(ls -A dom | LC_ALL=C sort)" = "$before" ] && grep -q "half" "$TMP/out"'

FR clone supd >/dev/null 2>&1
git clone -q "$TMP/su.git" "$TMP/pusher-su"
git -C "$TMP/pusher-su" commit -q --allow-empty -m su-main; git -C "$TMP/pusher-su" push -q origin main
git -C "$TMP/pusher-su" checkout -q develop; git -C "$TMP/pusher-su" commit -q --allow-empty -m su-dev; git -C "$TMP/pusher-su" push -q origin develop
FR update --project supd > "$TMP/out" 2>&1; rc=$?
check "standard: update fast-forwards the checkout and its nested worktree" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/supd rev-parse HEAD)" = "$(git -C "$TMP/pusher-su" rev-parse origin/main)" ] && [ "$(git -C dom/supd/.worktrees/develop rev-parse HEAD)" = "$(git -C "$TMP/pusher-su" rev-parse origin/develop)" ]'
git clone -q "$TMP/st.git" "$TMP/pusher-st"
git -C "$TMP/pusher-st" commit -q --allow-empty -m st-main; git -C "$TMP/pusher-st" push -q origin main
before=$(git --git-dir=dom/scont/.git rev-parse refs/remotes/origin/main)
FR update --project scont > "$TMP/out" 2>&1; rc=$?
check "standard: update on a bare container where a standard clone is declared: exit 1, bare-container, nothing fetched" \
  '[ "$rc" = 1 ] && grep -q "bare-container" "$TMP/out" && [ "$(git --git-dir=dom/scont/.git rev-parse refs/remotes/origin/main)" = "$before" ]'

# A declared worktree with no path goes where worktrunk would put it: under the directory named by
# the one-line file ~/.config/worktrunk/worktree-dir (rendered by the dotfiles from the
# claudeWorktrees flag), else .worktrees, the flag-off value. FLEET_REPO_WORKTREE_DIR_FILE names
# another file. A declared path wins over the file; a file that does not name a plain relative
# directory is a refusal (exit 2) before anything is made.
SN="$TMP/stdnopath"; mkdir -p "$SN/dom"; cd "$SN" || exit 1
{ printf 'projects:\n'
  for n in uoff uon uenv uabs ubad; do
    printf '  %s:\n    path: dom/%s\n    url: %s\n    branch: main\n    worktrees:\n      - name: feature\n' "$n" "$n" "$(url st)"
  done
  printf '  udecl:\n    path: dom/udecl\n    url: %s\n    branch: main\n    worktrees:\n      - name: feature\n        path: .worktrees/feature\n' "$(url st)"
} > mani.yaml
wdfile="$HOME/.config/worktrunk/worktree-dir"; mkdir -p "$HOME/.config/worktrunk"; rm -f "$wdfile"
FR clone uoff > "$TMP/out" 2>&1; rc=$?
check "no path, no worktree-dir file: the worktree nests at <path>/.worktrees/<name>" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/uoff/.worktrees/feature branch --show-current)" = feature ] && [ ! -e dom/uoff/.claude ]'
printf '.claude/worktrees\n' > "$wdfile"
FR clone uon > "$TMP/out" 2>&1; rc=$?
check "no path, worktree-dir .claude/worktrees: the worktree nests at <path>/.claude/worktrees/<name>" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/uon/.claude/worktrees/feature branch --show-current)" = feature ] && [ ! -e dom/uon/.worktrees ]'
FR clone udecl > "$TMP/out" 2>&1; rc=$?
check "a declared path wins over worktree-dir" \
  '[ "$rc" = 0 ] && [ "$(git -C dom/udecl/.worktrees/feature branch --show-current)" = feature ] && [ ! -e dom/udecl/.claude ]'
rm -f "$wdfile"; printf '.claude/worktrees\n' > "$TMP/wd-on"
FLEET_REPO_WORKTREE_DIR_FILE="$TMP/wd-on" FR clone uenv > "$TMP/out" 2>&1; rc=$?
check "FLEET_REPO_WORKTREE_DIR_FILE names the file read" \
  '[ "$rc" = 0 ] && [ -d dom/uenv/.claude/worktrees/feature ] && [ ! -e dom/uenv/.worktrees ]'
printf '.claude/worktrees\n' > "$wdfile"
FLEET_REPO_WORKTREE_DIR_FILE="$TMP/wd-absent" FR clone uabs > "$TMP/out" 2>&1; rc=$?
check "the named file absent: .worktrees, whatever the default file says" \
  '[ "$rc" = 0 ] && [ -d dom/uabs/.worktrees/feature ] && [ ! -e dom/uabs/.claude ]'
printf '../outside\n' > "$wdfile"
FR clone ubad > "$TMP/out" 2>&1; rc=$?
check "a worktree-dir that is not a plain relative directory: exit 2, named, nothing made" \
  '[ "$rc" = 2 ] && grep -q "worktree-dir" "$TMP/out" && [ ! -e dom/ubad ] && [ ! -e dom/outside ]'
rm -f "$wdfile"

# --- .claude/worktrees as a btrfs subvolume ----------------------------------------------------
# A mount table calling this suite's directory btrfs, and a stub `btrfs` that logs its arguments,
# whether the declared worktree existed yet, and makes the directory (a plain one: so the tool
# reports that the create did not give a subvolume, which fleet-repo must take as a NOTE).
if [ "$(uname -s)" = Linux ]; then
  SV="$TMP/subvol"; mkdir -p "$SV/dom" "$SV/bin"; cd "$SV" || exit 1
  realtmp=$(cd "$TMP" && pwd -P)
  printf '1 0 0:1 / / rw - tmpfs none rw\n2 1 0:2 / %s rw - btrfs /dev/x rw\n' "$realtmp" > "$SV/mountinfo"
  printf '#!/bin/sh\nd=$3; w=no; [ -e "$d/feature" ] && w=yes\nprintf "%%s %%s worktree-existed=%%s\\n" "$1" "$d" "$w" >> "%s/btrfs.log"\nmkdir "$d"\n' "$SV" > "$SV/bin/btrfs"
  chmod +x "$SV/bin/btrfs"
  printf 'projects:\n  usv:\n    path: dom/usv\n    url: %s\n    branch: main\n    worktrees:\n      - name: feature\n        path: .claude/worktrees/feature\n' "$(url st)" > mani.yaml
  WORKTREES_SUBVOLUME_MOUNTINFO="$SV/mountinfo" PATH="$SV/bin:$PATH" FR clone usv > "$TMP/out" 2>&1; rc=$?
  check "clone: .claude/worktrees goes through worktrees-subvolume before the declared worktree is made" \
    '[ "$rc" = 0 ] && grep -qx "subvolume $realtmp/subvol/dom/usv/.claude/worktrees worktree-existed=no" "$SV/btrfs.log" && [ -d dom/usv/.claude/worktrees/feature ]'
  check "clone: a create that gave no subvolume is a NOTE, not a failure" \
    'grep -q "NOTE: .*\.claude/worktrees is not a subvolume" "$TMP/out"'
  : > "$SV/btrfs.log"
  WORKTREES_SUBVOLUME_MOUNTINFO="$SV/mountinfo" PATH="$SV/bin:$PATH" FR update --project usv > "$TMP/out" 2>&1; rc=$?
  check "update: a .claude/worktrees holding a worktree is left alone (no create)" \
    '[ "$rc" = 0 ] && [ ! -s "$SV/btrfs.log" ] && [ -d dom/usv/.claude/worktrees/feature ]'
  git -C dom/usv worktree remove dom/usv/.claude/worktrees/feature 2>/dev/null || git -C dom/usv worktree remove "$SV/dom/usv/.claude/worktrees/feature"
  WORKTREES_SUBVOLUME_MOUNTINFO="$SV/mountinfo" PATH="$SV/bin:$PATH" FR update --project usv > "$TMP/out" 2>&1; rc=$?
  check "update: an empty .claude/worktrees goes through worktrees-subvolume" \
    'grep -q "^subvolume .*/dom/usv/.claude/worktrees worktree-existed=no" "$SV/btrfs.log"'
  FR clone usv > "$TMP/out" 2>&1; rc=$?
  check "with no btrfs in the mount table nothing is created and nothing said" \
    '[ "$rc" = 0 ] && ! grep -q "worktrees-subvolume\|NOTE: .*subvolume" "$TMP/out"'
else
  echo "SKIP: the .claude/worktrees subvolume arm (fleet-repo starts worktrees-subvolume on Linux only)"
fi

# --- the post-clone hook ------------------------------------------------------------------------
# ~/.dotlocal/hooks/post-clone <absolute-repository-path> <project> runs after a manifest entry is
# cloned or reconciled, in either layout, so a private layer can finish the clone (its remotes)
# without this public tool naming private tooling. Unlike post-worktree-create it is NOT advisory: a
# failed hook leaves the clone incomplete, so it is a problem and the exit is 1. `clone --url` has
# no entry to hand over and does not run it.
cd "$SW" || exit 1
cat >> mani.yaml <<EOF
  shook:
    path: dom/shook
    url: $(url st)
    branch: main
  bhook:
    path: dom/bhook/main
    url: $(url st)
    container:
      branches: [main]
EOF
mkdir -p "$HOME/.dotlocal/hooks"
cat > "$HOME/.dotlocal/hooks/post-clone" <<EOF
#!/bin/sh
printf '%s|%s\n' "\$1" "\$2" >> "$TMP/hook.log"
exit "\${HOOK_RC:-0}"
EOF
chmod +x "$HOME/.dotlocal/hooks/post-clone"
: > "$TMP/hook.log"
FR clone shook > "$TMP/out" 2>&1; rc=$?
check "post-clone: a fresh standard clone runs the hook once, with the absolute path and the project" \
  '[ "$rc" = 0 ] && [ "$(cat "$TMP/hook.log")" = "$SW/dom/shook|shook" ]'
: > "$TMP/hook.log"
FR clone shook > "$TMP/out" 2>&1; rc=$?
check "post-clone: a re-run on the existing clone runs it again (the hook must be idempotent)" \
  '[ "$rc" = 0 ] && [ "$(cat "$TMP/hook.log")" = "$SW/dom/shook|shook" ]'
: > "$TMP/hook.log"
FR clone bhook > "$TMP/out" 2>&1; rc=$?
check "post-clone: a bare container runs it with the container's path" \
  '[ "$rc" = 0 ] && [ "$(cat "$TMP/hook.log")" = "$SW/dom/bhook|bhook" ]'
: > "$TMP/hook.log"
HOOK_RC=3 FR clone shook > "$TMP/out" 2>&1; rc=$?
check "post-clone: a failing hook is a problem: exit 1, a warning naming the hook, the clone left in place" \
  '[ "$rc" = 1 ] && grep -q "post-clone" "$TMP/out" && [ -d dom/shook/.git ]'
: > "$TMP/hook.log"
FR clone --url "$(url st)" "$TMP/byurl" > "$TMP/out" 2>&1; rc=$?
check "post-clone: clone --url does not run it" '[ "$rc" = 0 ] && [ ! -s "$TMP/hook.log" ]'
rm -f "$HOME/.dotlocal/hooks/post-clone"

# check on standard entries: one fixture per finding, each producing exactly that one finding.
SC="$TMP/stdchk"; mkdir -p "$SC/dom"; cd "$SC" || exit 1
std_entry() {  # $1 name, then extra lines
  local n=$1; shift
  printf '  %s:\n    path: dom/%s\n    url: %s\n    branch: main\n' "$n" "$n" "$(url st)"
  for l in "$@"; do printf '    %s\n' "$l"; done
}
{ printf 'projects:\n'
  std_entry cclean 'worktrees:' '  - name: feature' '    path: .worktrees/feature'
  std_entry cnone; std_entry ccont; std_entry cfiles; std_entry cbranch; std_entry cup
  std_entry cwt 'worktrees:' '  - name: feature' '    path: .worktrees/feature'
} > mani.yaml
for p in cclean cbranch cup cwt; do FR clone "$p" >/dev/null 2>&1; done
git clone -q "$(url st)" dom/cwtb
printf '  cwtb:\n    path: dom/cwtb\n    url: https://code.example.org/org/cwtb.git\n    branch: main\n' >> mani.yaml
FR clone --url "$(url st)" dom/ccont >/dev/null 2>&1
mkdir -p dom/cfiles; echo x > dom/cfiles/notes
git -C dom/cbranch checkout -q develop
git -C dom/cup branch --unset-upstream main
rm -rf dom/cwt/.worktrees/feature; git -C dom/cwt worktree prune
FR check cclean > "$TMP/out" 2>&1; rc=$?
check "check, standard: a clone matching its declaration, worktree included, is clean" '[ "$rc" = 0 ] && ! grep -q "^\[" "$TMP/out"'
mkdir -p "$HOME/.config/worktrunk"
printf '[projects."code.example.org/org/cwtb"]\nworktree-path = "{{ repo_path }}/../{{ branch | sanitize }}"\n' > "$HOME/.config/worktrunk/config.toml"
for pf in cnone:no-checkout ccont:bare-container cfiles:not-a-clone cbranch:checkout-branch cup:no-upstream cwt:missing-worktree cwtb:worktrunk-bare; do
  p=${pf%%:*}; f=${pf#*:}
  FR check "$p" > "$TMP/out" 2>&1; rc=$?
  check "check, standard: $f -- exit 1 and exactly that one finding" \
    '[ "$rc" = 1 ] && [ "$(grep -c "^\[" "$TMP/out")" = 1 ] && grep -q "^\[$f\] $p: " "$TMP/out"'
done
# The worktrunk default branch: a clone on a declared branch that is not the remote's default is
# drift until it is pinned. Made with plain git, so nothing pinned it.
git clone -q --branch develop "$(url st)" dom/cdef
git clone -q --branch develop "$(url st)" dom/cdefok
git -C dom/cdefok config worktrunk.default-branch develop
printf '  cdef:\n    path: dom/cdef\n    url: %s\n    branch: develop\n  cdefok:\n    path: dom/cdefok\n    url: %s\n    branch: develop\n' "$(url st)" "$(url st)" >> mani.yaml
FR check cdef > "$TMP/out" 2>&1; rc=$?
check "check, standard: worktrunk-default -- exit 1, exactly that one finding, the fix command in it" \
  '[ "$rc" = 1 ] && [ "$(grep -c "^\[" "$TMP/out")" = 1 ] && grep -q "^\[worktrunk-default\] cdef: .*config state default-branch set develop" "$TMP/out"'
FR check cdefok > "$TMP/out" 2>&1; rc=$?
check "check, standard: ...clean once it is pinned" '[ "$rc" = 0 ] && ! grep -q "^\[" "$TMP/out"'
rm -rf "$HOME/.config"
# A branch someone made in the checkout and never pushed has nothing to track yet: its missing
# upstream is not drift, since `fleet-repo clone` could not repair it.
git -C dom/cbranch checkout -q -b localonly
FR check cbranch > "$TMP/out" 2>&1; rc=$?
check "check, standard: a local-only branch in the checkout is checkout-branch, not no-upstream" \
  '[ "$rc" = 1 ] && [ "$(grep -c "^\[" "$TMP/out")" = 1 ] && grep -q "^\[checkout-branch\] cbranch: " "$TMP/out"'
# A checkout on a detached HEAD has no branch whose upstream could be judged: the one finding is
# checkout-branch, with no missing-worktree row for a worktree with no path.
git -C dom/cbranch checkout -q --detach
FR check cbranch > "$TMP/out" 2>&1; rc=$?
check "check, standard: a detached checkout is checkout-branch alone, not also missing-worktree" \
  '[ "$rc" = 1 ] && [ "$(grep -c "^\[" "$TMP/out")" = 1 ] && grep -q "^\[checkout-branch\] cbranch: .*a detached HEAD" "$TMP/out"'

# check with no project: every bare entry as before, plus every entry that declares `branch:` and
# reads as standard; an entry with sync: false is this machine's choice not to keep it, and one with
# neither a container nor a branch: is not examined (a machine whose manifest declares no standard
# entries sees no change).
SE="$TMP/stdenum"; mkdir -p "$SE"; cd "$SE" || exit 1
cat > mani.yaml <<EOF
projects:
  bareone:
    path: b1/main
    url: $(url st)
    clone: fleet-repo clone bareone
  stdone:
    path: dom/stdone
    url: $(url st)
    branch: main
  stdskip:
    path: dom/stdskip
    url: $(url st)
    branch: main
    sync: false
  plainnobranch:
    path: dom/plainnobranch
    url: $(url st)
EOF
FR check > "$TMP/out" 2>&1; rc=$?
check "check, no project: a standard entry is examined alongside the bare ones" \
  '[ "$rc" = 1 ] && grep -q "^\[no-checkout\] stdone" "$TMP/out" && grep -q "^\[no-container\] bareone" "$TMP/out"'
check "check, no project: sync: false is skipped, and an entry with no branch: and no container is not examined" \
  '! grep -q stdskip "$TMP/out" && ! grep -q plainnobranch "$TMP/out"'

# --- as mani's clone: command --------------------------------------------------------------------
if ! command -v mani >/dev/null 2>&1; then
  printf '  SKIP the mani arm: mani is not installed\n'; skip=1
else
  mkdir -p "$TMP/mws"; cd "$TMP/mws" || exit 1
  cat > mani.yaml <<EOF
projects:
  viamani:
    path: m1/develop
    url: $(url os)
    scope: m1
    clone: fleet-repo clone viamani
    container:
      branches: default
    worktrees:
      - name: feature
        path: ../feature
EOF
  NO_COLOR=1 mani sync viamani > "$TMP/out" 2>&1
  check "mani sync: a clone: line calling fleet-repo gives a bare container with the declared worktree" \
    '[ -d m1/.git ] && [ ! -e m1/.bare ] && [ -d m1/develop ] && [ "$(git -C m1/feature branch --show-current)" = feature ]'
  check "mani sync: only the declared set was fetched" '[ "$(rrefs m1)" = "develop feature" ]'
  check "mani sync: the worktrees have upstreams" '[ "$(upstream m1/develop)" = origin/develop ] && [ "$(upstream m1/feature)" = origin/feature ]'
  rm -rf m1/feature; git -C m1 worktree prune; NO_COLOR=1 mani sync viamani > "$TMP/out" 2>&1
  check "mani sync: a re-sync restores a deleted worktree" '[ -d m1/feature ]'
  NO_COLOR=1 mani exec --all --parallel 'fleet-repo update' > "$TMP/out" 2>&1
  check "mani exec ... 'fleet-repo update' runs in a project's path and resolves it" 'grep -q "already up to date" "$TMP/out" || grep -q "fast-forwarded" "$TMP/out"'

  # One standard entry, cloned once by mani itself and once by fleet-repo: both readers of the same
  # declaration must reach the same checkout, so either may make a machine's copy.
  for d in a b; do
    mkdir -p "$TMP/mstd/$d"
    cat > "$TMP/mstd/$d/mani.yaml" <<EOF
projects:
  same:
    path: same
    url: $(url st)
    branch: develop
    single_branch: true
EOF
  done
  (cd "$TMP/mstd/a" && NO_COLOR=1 mani sync same >/dev/null 2>&1)
  (cd "$TMP/mstd/b" && FR clone same >/dev/null 2>&1)
  check "mani sync and fleet-repo clone of one standard entry: the same branch, upstream and fetch refspecs" \
    '[ -d "$TMP/mstd/a/same/.git" ] && [ "$(git -C "$TMP/mstd/a/same" branch --show-current)" = develop ] && [ "$(git -C "$TMP/mstd/b/same" branch --show-current)" = develop ] && [ "$(upstream "$TMP/mstd/a/same")" = "$(upstream "$TMP/mstd/b/same")" ] && [ "$(fetchspecs "$TMP/mstd/a/same")" = "$(fetchspecs "$TMP/mstd/b/same")" ]'
fi

# --- update --skip-no-url: what a session launch passes -------------------------------------------
NU="$TMP/nourl"; mkdir -p "$NU/dom/bare-of-url"; cd "$NU" || exit 1
cat > mani.yaml <<EOF
projects:
  nourl:
    path: dom/bare-of-url
  emptyurl:
    path: dom/bare-of-url
    url: ""
EOF
for p in nourl emptyurl; do
  FR update --batch --project "$p" --skip-no-url > "$TMP/out" 2>&1; rc=$?
  check "update --skip-no-url, $p: one line says it is skipped, and exit 0" \
    '[ "$rc" = 0 ] && [ "$(wc -l < "$TMP/out" | tr -d " ")" = 1 ] && grep -q "^$p: no url .*skipped" "$TMP/out"'
  FR update --project "$p" > "$TMP/out" 2>&1; rc=$?
  check "update by hand, $p: still the error and exit 2" '[ "$rc" = 2 ] && grep -q "no url" "$TMP/out"'
  FR update --batch --project "$p" > "$TMP/out" 2>&1; rc=$?
  check "update --batch without the option, $p: still the error and exit 2" '[ "$rc" = 2 ] && grep -q "no url" "$TMP/out"'
done
FR update --skip-no-url --project ghost > "$TMP/out" 2>&1; rc=$?
check "update --skip-no-url: a project the record does not have is still an error, exit 2" \
  '[ "$rc" = 2 ] && grep -q "no such project" "$TMP/out"'
mkorigin nu main
cat >> mani.yaml <<EOF
  hasurl:
    path: dom/hasurl
    url: $(url nu)
    branch: main
EOF
FR clone hasurl >/dev/null 2>&1
FR update --batch --project hasurl > "$TMP/out.without" 2>&1; rc=$?
FR update --batch --project hasurl --skip-no-url > "$TMP/out" 2>&1; rc2=$?
check "update --skip-no-url: an entry with a url is updated exactly as without the option" \
  '[ "$rc" = 0 ] && [ "$rc2" = 0 ] && cmp -s "$TMP/out" "$TMP/out.without" && grep -q "already up to date" "$TMP/out"'

# --- a branch that is not on the remote -----------------------------------------------------------
# The declared worktree is cut from the remote's default branch, as the remote names it now, with no
# upstream and nothing pushed. Each arm gets an origin of its own, so no arm sees another's pushes.
NB="$TMP/nb"; mkdir -p "$NB"; cd "$NB" || exit 1
rsha() { git --git-dir="$TMP/$1.git" rev-parse -q --verify "refs/heads/$2" 2>/dev/null; }
advance() {  # $1 origin, $2 branch: one new commit on the origin
  rm -rf "$TMP/adv"; git clone -q "$(url "$1")" "$TMP/adv"
  git -C "$TMP/adv" checkout -q "$2" && git -C "$TMP/adv" commit -q --allow-empty -m more && git -C "$TMP/adv" push -q origin "$2"
}
# The branch's upstream is its own name, which the remote does not have yet. With none at all, git's
# plain pull in a clone that fetches one branch merges that branch, the default one.
own_upstream() { [ "$(git -C "$1" config --get "branch.$2.remote")" = origin ] && [ "$(git -C "$1" config --get "branch.$2.merge")" = "refs/heads/$2" ]; }
pull_stops() {  # $1 origin, $2 worktree, $3 default: the default moves on, then a plain pull must not take it
  local h; advance "$1" "$3"; h=$(git -C "$2" rev-parse HEAD)
  ! git -C "$2" pull -q --no-rebase --no-edit >/dev/null 2>&1 && [ "$(git -C "$2" rev-parse HEAD)" = "$h" ]
}
nb_std() {  # $1 project/origin name, $2 extra entry line (may be empty), then worktree branches
  local n=$1 extra=$2 b; shift 2
  printf 'projects:\n  %s:\n    path: %s\n    url: %s\n    branch: main\n%s\n    worktrees:\n' "$n" "$n" "$(url "$n")" "$extra" > mani.yaml
  for b in "$@"; do printf '      - name: %s\n        path: .worktrees/%s\n' "$b" "$b" >> mani.yaml; done
}
nb_bare() {  # $1 project/origin name, $2 branches: value, then worktree branches
  local n=$1 set=$2 b; shift 2
  printf 'projects:\n  %s:\n    path: %s/main\n    url: %s\n    clone: fleet-repo clone %s\n    container:\n      branches: %s\n    worktrees:\n' "$n" "$n" "$(url "$n")" "$n" "$set" > mani.yaml
  for b in "$@"; do printf '      - name: %s\n        path: ../%s\n' "$b" "$b" >> mani.yaml; done
}

# standard
mkorigin ns main; nb_std ns "" fresh
FR clone ns > "$TMP/out" 2>&1; rc=$?
check "standard: a branch not on the remote gets its worktree, exit 0" \
  '[ "$rc" = 0 ] && [ "$(git -C ns/.worktrees/fresh branch --show-current)" = fresh ]'
check "standard: ...one line names the branch and the base" \
  '[ "$(grep -c "not on the remote" "$TMP/out")" = 1 ] && grep -q "branch fresh is not on the remote; cut from the remote.s default branch main" "$TMP/out"'
check "standard: ...cut at the default branch's commit" '[ "$(git -C ns/.worktrees/fresh rev-parse HEAD)" = "$(rsha ns main)" ]'
check "standard: ...nothing is pushed" '[ -z "$(rsha ns fresh)" ]'
check "standard: ...and its upstream is its own name, never the default branch" 'own_upstream ns/.worktrees/fresh fresh'
check "standard: ...so a plain pull takes nothing from the default branch" 'pull_stops ns ns/.worktrees/fresh main'
before=$(rsha ns main)
git -C ns/.worktrees/fresh commit -q --allow-empty -m work
git -C ns/.worktrees/fresh -c push.default=upstream push -q >/dev/null 2>&1
check "standard: a plain push under push.default=upstream leaves the default branch alone" \
  '[ "$(rsha ns main)" = "$before" ]'
git -C ns/.worktrees/fresh push -q >/dev/null 2>&1
check "standard: a plain push makes the branch's own remote branch" \
  '[ "$(rsha ns main)" = "$before" ] && [ -n "$(rsha ns fresh)" ]'
FR clone ns > "$TMP/out" 2>&1; rc=$?
check "standard: a re-run cuts nothing again, exit 0" '[ "$rc" = 0 ] && ! grep -q "cut from" "$TMP/out"'

# the base is the default branch the remote has now, not the declared one and not an older copy
mkorigin nbase develop; addbranches nbase main; nb_std nbase "" fresh
FR clone nbase >/dev/null 2>&1
advance nbase develop
nb_std nbase "" fresh later
FR clone nbase > "$TMP/out" 2>&1; rc=$?
check "standard: the base is the remote's default branch (not the declared one), at its commit now" \
  '[ "$rc" = 0 ] && grep -q "default branch develop" "$TMP/out" && [ "$(git -C nbase/.worktrees/later rev-parse HEAD)" = "$(rsha nbase develop)" ] && [ "$(rsha nbase develop)" != "$(rsha nbase main)" ]'

# standard, single_branch: no refspec for the missing branch, so later fetches still work
mkorigin n1 develop; addbranches n1 main; nb_std n1 "    single_branch: true" fresh
FR clone n1 > "$TMP/out" 2>&1; rc=$?
check "standard single_branch: the worktree is cut from the default branch, which the clone did not have" \
  '[ "$rc" = 0 ] && [ "$(git -C n1/.worktrees/fresh rev-parse HEAD)" = "$(rsha n1 develop)" ] && own_upstream n1/.worktrees/fresh fresh'
check "standard single_branch: ...and a plain pull takes nothing from the default branch" 'pull_stops n1 n1/.worktrees/fresh develop'
check "standard single_branch: ...and a later fetch still works" \
  'git -C n1 fetch -q origin 2>/dev/null && ! git -C n1 config --get-all remote.origin.fetch | grep -q fresh'
git -C n1/.worktrees/fresh push -q origin fresh >/dev/null 2>&1
FR clone n1 > "$TMP/out" 2>&1; rc=$?
check "standard single_branch: after the branch is pushed, a re-run fetches it and sets its upstream" \
  '[ "$rc" = 0 ] && [ "$(upstream n1/.worktrees/fresh)" = origin/fresh ]'
# a refspec for a missing branch, as an earlier run left it, stops every fetch
mkorigin n2 main; nb_std n2 "    single_branch: true" fresh
git clone -q --single-branch --branch main "$(url n2)" n2
git -C n2 remote set-branches --add origin fresh
FR clone n2 > "$TMP/out" 2>&1; rc=$?
check "standard single_branch: a refspec left for the missing branch is removed, and fetch works again" \
  '[ "$rc" = 0 ] && [ -d n2/.worktrees/fresh ] && git -C n2 fetch -q origin 2>/dev/null'

# standard: the refusals
mkorigin nh main; nb_std nh ""
FR clone nh >/dev/null 2>&1
git --git-dir="$TMP/nh.git" symbolic-ref HEAD refs/heads/gone
nb_std nh "" fresh
FR clone nh > "$TMP/out" 2>&1; rc=$?
check "standard: the remote's default branch cannot be read: refused with the reason, exit 1, no branch" \
  '[ "$rc" = 1 ] && grep -q "default branch cannot be read" "$TMP/out" && [ ! -e nh/.worktrees/fresh ] && ! git -C nh rev-parse -q --verify refs/heads/fresh >/dev/null'
mkorigin nx main; nb_std nx ""
FR clone nx >/dev/null 2>&1
git -C nx remote set-url origin "file://$TMP/nowhere.git"
nb_std nx "" fresh
FR clone nx > "$TMP/out" 2>&1; rc=$?
check "standard: an unreachable remote is not read as a missing branch: refused, exit 1, no branch" \
  '[ "$rc" = 1 ] && grep -q "cannot ask the remote" "$TMP/out" && ! grep -q "cut from" "$TMP/out" && ! git -C nx rev-parse -q --verify refs/heads/fresh >/dev/null'
# a git whose fetch fails while ls-remote still answers
mkdir -p "$TMP/nofetch"
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = fetch ] && exit 128; done\nPATH="%s" exec git "$@"\n' "$PATH" > "$TMP/nofetch/git"
chmod +x "$TMP/nofetch/git"
mkorigin nf main; addbranches nf there; nb_std nf "    single_branch: true"
FR clone nf >/dev/null 2>&1
nb_std nf "    single_branch: true" there fresh
PATH="$TMP/nofetch:$PATH" FR clone nf > "$TMP/out" 2>&1; rc=$?
check "standard: a failed fetch of a branch the remote has does not cut it anew" \
  '[ "$rc" = 1 ] && grep -q "branch there is on the remote but was not fetched" "$TMP/out" && ! git -C nf rev-parse -q --verify refs/heads/there >/dev/null'
check "standard: ...and a failed fetch of the default branch cuts nothing" \
  '! git -C nf rev-parse -q --verify refs/heads/fresh >/dev/null && ! grep -q "cut from" "$TMP/out"'

# bare
for form in default all '[main]'; do
  case $form in default) o=bd ;; all) o=ba ;; *) o=bl ;; esac
  mkorigin "$o" main; nb_bare "$o" "$form" fresh
  FR clone "$o" > "$TMP/out" 2>&1; rc=$?
  check "bare, branches $form: a branch not on the remote gets its worktree, one line, exit 0" \
    '[ "$rc" = 0 ] && [ "$(git -C $o/fresh branch --show-current)" = fresh ] && [ "$(grep -c "not on the remote" "$TMP/out")" = 1 ] && grep -q "branch fresh is not on the remote; cut from the remote.s default branch main" "$TMP/out" && ! grep -q WARNING "$TMP/out"'
  check "bare, branches $form: ...at the default's commit, its own upstream, nothing pushed, fetch works" \
    '[ "$(git -C $o/fresh rev-parse HEAD)" = "$(rsha $o main)" ] && own_upstream $o/fresh fresh && [ -z "$(rsha $o fresh)" ] && git -C $o/fresh fetch -q origin 2>/dev/null'
  FR clone "$o" > "$TMP/out" 2>&1; rc=$?
  check "bare, branches $form: ...a re-run before any push is clean, exit 0" '[ "$rc" = 0 ] && ! grep -q WARNING "$TMP/out" && ! grep -q "cut from" "$TMP/out"'
done
for o in bd ba bl; do
  check "bare $o: a plain pull takes nothing from the default branch" 'pull_stops $o $o/fresh main'
  before=$(rsha $o main)
  git -C $o/fresh commit -q --allow-empty -m work
  git -C $o/fresh -c push.default=upstream push -q >/dev/null 2>&1
  check "bare $o: a plain push under push.default=upstream makes its own remote branch, not the default" \
    '[ "$(rsha $o main)" = "$before" ] && [ -n "$(rsha $o fresh)" ]'
done
mkorigin bh main; nb_bare bh default
FR clone bh >/dev/null 2>&1
git --git-dir="$TMP/bh.git" symbolic-ref HEAD refs/heads/gone
nb_bare bh default fresh
FR clone bh > "$TMP/out" 2>&1; rc=$?
check "bare: the remote's default branch cannot be read: refused with the reason, exit 1, no branch" \
  '[ "$rc" = 1 ] && grep -q "default branch cannot be read" "$TMP/out" && [ ! -e bh/fresh ] && ! git --git-dir=bh/.git rev-parse -q --verify refs/heads/fresh >/dev/null'
mkorigin bf main; nb_bare bf all
FR clone bf >/dev/null 2>&1
nb_bare bf all fresh
PATH="$TMP/nofetch:$PATH" FR clone bf > "$TMP/out" 2>&1; rc=$?
check "bare: a failed fetch of an existing container cuts nothing" \
  '[ "$rc" != 0 ] && ! git --git-dir=bf/.git rev-parse -q --verify refs/heads/fresh >/dev/null && ! grep -q "cut from" "$TMP/out"'

# update, on a branch clone cut and nobody pushed yet: a normal state, so one line that says so and
# exit 0, since a session launch warns on any other exit. A branch that lost its upstream keeps the
# repair line and exit 1.
upd() { FR update --batch --project "$1" --skip-no-url > "$TMP/out" 2>&1; rc=$?; }
unpushed_line() { grep -q "$1: $2 not pushed yet" "$TMP/out" && ! grep -q -e "repairs" -e "no upstream" "$TMP/out"; }
lost_line() { grep -q "$1: $2 has no upstream, skipped (fleet-repo clone $3 repairs it)" "$TMP/out" && ! grep -q "not pushed" "$TMP/out"; }
gone_line() { grep -q "$1: $2 is gone from the remote, skipped" "$TMP/out" && ! grep -q -e "not pushed" -e "repairs" "$TMP/out"; }
# check on a bare container, which is offline, goes by the mark `clone` left
chk_unpushed() { grep -q "^$1: branch $2 not pushed yet .*does not ask the remote" "$TMP/out" && ! grep -q "no-upstream" "$TMP/out"; }
chk_lost() { grep -q "^\[no-upstream\] $1: branch $2 has no upstream (fleet-repo clone $1 repairs it)" "$TMP/out" && ! grep -q "not pushed" "$TMP/out"; }
for o in us u1 ubd uba; do
  case $o in
    us) mkorigin $o main; nb_std $o "" fresh; w=$o/.worktrees/fresh; gd=$o ;;
    u1) mkorigin $o main; nb_std $o "    single_branch: true" fresh; w=$o/.worktrees/fresh; gd=$o ;;
    ubd) mkorigin $o main; nb_bare $o default fresh; w=$o/fresh; gd=$o ;;
    uba) mkorigin $o main; nb_bare $o all fresh; w=$o/fresh; gd=$o ;;
  esac
  FR clone $o >/dev/null 2>&1
  upd $o
  check "update $o: a branch cut and never pushed is 'not pushed yet', exit 0" '[ "$rc" = 0 ] && unpushed_line $w fresh'
  case $o in
    ubd)
      FR check $o > "$TMP/out" 2>&1; rc=$?
      check "check $o: a branch cut and never pushed is 'not pushed yet', not a missing upstream" \
        'chk_unpushed $o fresh' ;;
    uba)
      FR check $o > "$TMP/out" 2>&1; rc=$?
      check "check $o: a branch cut and never pushed is 'not pushed yet', and no drift" \
        '[ "$rc" = 0 ] && chk_unpushed $o fresh && ! grep -q "^\[" "$TMP/out"' ;;
  esac
  # pushed: a clone that fetches a set without it has no tracking ref until clone runs again
  git -C $w commit -q --allow-empty -m work; git -C $w push -q origin fresh >/dev/null 2>&1
  case $o in
    u1|ubd)
      upd $o
      check "update $o: pushed but not fetched is no longer 'not pushed yet': the repair line, exit 1" \
        '[ "$rc" = 1 ] && lost_line $w fresh $o'
      FR clone $o >/dev/null 2>&1 ;;
  esac
  upd $o
  check "update $o: after the push it is updated like any branch" '[ "$rc" = 0 ] && grep -q "$w: fresh already up to date" "$TMP/out"'
  # only where every branch is fetched: elsewhere the branch's own refspec fails the whole fetch
  case $o in
    us|uba)
      git --git-dir="$TMP/$o.git" update-ref -d refs/heads/fresh
      git --git-dir=$gd/.git update-ref -d refs/remotes/origin/fresh
      upd $o
      check "update $o: a pushed branch whose remote branch is gone is said to be gone, exit 1" \
        '[ "$rc" = 1 ] && gone_line $w fresh'
      if [ $o = uba ]; then
        FR check $o > "$TMP/out" 2>&1; rc=$?
        check "check $o: ...and check reports the missing upstream, exit 1" '[ "$rc" = 1 ] && chk_lost $o fresh'
      fi ;;
  esac
done
for o in ul ulb; do
  mkorigin $o main
  if [ $o = ul ]; then nb_std $o "" fresh; w=$o/.worktrees/fresh; else nb_bare $o default fresh; w=$o/fresh; fi
  FR clone $o >/dev/null 2>&1
  git -C $w branch --unset-upstream
  upd $o
  check "update $o: a cut branch whose upstream was unset gets the repair line, exit 1" '[ "$rc" = 1 ] && lost_line $w fresh $o'
  if [ $o = ulb ]; then
    FR check $o > "$TMP/out" 2>&1; rc=$?
    check "check $o: a cut branch whose upstream was unset is still a missing upstream, exit 1" '[ "$rc" = 1 ] && chk_lost $o fresh'
  fi
done

# a remote that cannot be asked is not read as a branch nobody pushed
mkdir -p "$TMP/nols"
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-remote ] && exit 128; done\nPATH="%s" exec git "$@"\n' "$PATH" > "$TMP/nols/git"
chmod +x "$TMP/nols/git"
mkorigin uq main; nb_std uq "" fresh
FR clone uq >/dev/null 2>&1
PATH="$TMP/nols:$PATH" FR update --batch --project uq > "$TMP/out" 2>&1; rc=$?
check "update: a failed ls-remote is not read as 'not pushed yet': the repair line, exit 1" \
  '[ "$rc" = 1 ] && lost_line uq/.worktrees/fresh fresh uq'

# push, clone, then the remote branch is deleted: clone saw it on the remote, so update never calls it
# unpushed again. ss: a hand fetch --prune. sp: fetch.prune. su: pushed by url, which leaves no
# tracking ref for clone to see. ap: a bare container that fetches all, with fetch.prune.
marked() { git -C "$1" config --get branch.fresh.fleetrepounpushed >/dev/null; }
for o in ss sp su ap; do
  mkorigin $o main
  if [ $o = ap ]; then nb_bare $o all fresh; w=$o/fresh; else nb_std $o "" fresh; w=$o/.worktrees/fresh; fi
  FR clone $o >/dev/null 2>&1
  case $o in sp|ap) git -C $w config fetch.prune true ;; esac
  git -C $w commit -q --allow-empty -m work
  if [ $o = su ]; then git -C $w push -q "$(url $o)" fresh >/dev/null 2>&1; else git -C $w push -q origin fresh >/dev/null 2>&1; fi
  FR clone $o > "$TMP/out" 2>&1; rc=$?
  check "clone $o: once the branch is on the remote the unpushed mark is cleared" '[ "$rc" = 0 ] && ! marked $w && [ "$(upstream $w)" = origin/fresh ]'
  git --git-dir="$TMP/$o.git" update-ref -d refs/heads/fresh
  [ $o = ss ] && git -C $w fetch -q --prune origin
  [ $o = su ] && git -C $w fetch -q --prune origin
  upd $o
  check "update $o: push, clone, deletion on the remote: the branch is gone, not 'not pushed yet'" '[ "$rc" = 1 ] && gone_line $w fresh'
done

# a declared branch that is gone from the remote, in a bare container that fetches a set: clone warns
# and exits 1, and says nothing that would have its local branch, maybe holding unpushed work, deleted.
# gc: cut here, pushed, then clone. gh: cut here, pushed, fetched by hand. gn: on the remote already,
# so never cut here.
warns_gone() {
  [ "$rc" = 1 ] && grep -q "^fleet-repo: WARNING: branch fresh is declared but does not exist on the remote" "$TMP/out" &&
    ! grep -q -e "no longer declared" -e "branch -D" -e "remove with" "$TMP/out"
}
for form in default '[main]'; do
  for k in gc gh gn; do
    case $form in default) o=${k}d ;; *) o=${k}l ;; esac
    mkorigin $o main; nb_bare $o "$form" fresh; w=$o/fresh
    [ $k = gn ] && addbranches $o fresh
    FR clone $o >/dev/null 2>&1
    if [ $k != gn ]; then
      git -C $w commit -q --allow-empty -m work; git -C $w push -q origin fresh >/dev/null 2>&1
      if [ $k = gc ]; then FR clone $o >/dev/null 2>&1; else git -C $w fetch -q origin +refs/heads/fresh:refs/remotes/origin/fresh; fi
    fi
    git -C $w commit -q --allow-empty -m unpushed; kept=$(git -C $w rev-parse HEAD)
    git --git-dir="$TMP/$o.git" update-ref -d refs/heads/fresh
    FR clone $o > "$TMP/out" 2>&1; rc=$?
    check "clone $o (branches $form): a declared branch gone from the remote warns, exit 1, no offer to delete it" warns_gone
    check "clone $o: ...and says which tracking ref it dropped" \
      'grep -q "dropped the remote-tracking ref(s) of declared branch(es) the remote no longer has: fresh\$" "$TMP/out"'
    FR clone $o > "$TMP/out" 2>&1; rc=$?
    check "clone $o: ...and so does the next run" warns_gone
    check "clone $o: ...the local branch and its commit are kept" '[ "$(git -C $w rev-parse HEAD)" = "$kept" ]'
    upd $o
    check "update $o: ...and update says the branch is gone" '[ "$rc" = 1 ] && gone_line $w fresh'
  done
done

# update --all passes --skip-no-url on to each entry
mkdir -p "$TMP/nourl-all/x"; cd "$TMP/nourl-all" || exit 1
printf 'projects:\n  allnourl:\n    path: x\n    branch: main\n' > mani.yaml
FR update --all --skip-no-url > "$TMP/out" 2>&1; rc=$?
check "update --all --skip-no-url: an entry with no url is the skip line, exit 0" \
  '[ "$rc" = 0 ] && grep -q "^allnourl: no url .*skipped" "$TMP/out"'
FR update --all > "$TMP/out" 2>&1; rc=$?
check "update --all without the option: the same entry is still a problem, exit 1" '[ "$rc" = 1 ]'
cd "$NB" || exit 1

# a record without the case: branches the remote has are tracked as before, and nothing new is said
mkorigin nk main; addbranches nk there; nb_std nk "" there
FR clone nk > "$TMP/out" 2>&1; rc=$?
check "a declared branch the remote has: tracked as before, exit 0, nothing about a missing branch" \
  '[ "$rc" = 0 ] && [ "$(upstream nk/.worktrees/there)" = origin/there ] && ! grep -q -e "not on the remote" -e "cut from" -e WARNING "$TMP/out"'
cd "$TMP" || exit 1

# --- link: retired ------------------------------------------------------------------------------
# The verb that linked a CLAUDE.local.md into a notes checkout is gone: it is an unknown verb, the usage
# no longer describes it, and clone and update make no link, whatever a record's stale key says.
LK="$TMP/lk"; mkdir -p "$LK/dom"; cd "$LK" || exit 1
cat > mani.yaml <<EOF
projects:
  lkcl:
    path: dom/lkcl
    url: $(url st)
    branch: main
    kbDomain: alpha
  lkup:
    path: dom/lkup
    url: $(url st)
    branch: main
    kbDomain: beta
EOF
FR link > "$TMP/out" 2>&1; rc=$?
check "link: no longer a verb: exit 2, named as unknown" '[ "$rc" = 2 ] && grep -q "unknown verb" "$TMP/out"'
FR --help > "$TMP/out" 2>&1; rc=$?
check "--help: no link verb, no CLAUDE.local.md, no knowledge-base text" \
  '[ "$rc" = 0 ] && ! grep -qi -e "fleet-repo link" -e "CLAUDE.local" -e "kbDomain" -e "knowledge" "$TMP/out"'
FR clone lkcl > "$TMP/out" 2>&1; rc=$?
check "clone: a record that still declares the retired key gets the clone and no link: exit 0" \
  '[ "$rc" = 0 ] && [ -d dom/lkcl/.git ] && [ ! -e dom/lkcl/CLAUDE.local.md ] && [ ! -L dom/lkcl/CLAUDE.local.md ] && ! grep -qi "link" "$TMP/out"'
git clone -q "$(url st)" dom/lkup
FR update --project lkup > "$TMP/out" 2>&1; rc=$?
check "update: makes no link either: exit 0" '[ "$rc" = 0 ] && [ ! -L dom/lkup/CLAUDE.local.md ] && ! grep -qi "link" "$TMP/out"'
cd "$TMP" || exit 1

printf 'passed: %s   failed: %s%s\n' "$pass" "$fail" "$( [ "$skip" = 1 ] && printf '   (mani arm skipped)')"
[ "$fail" -eq 0 ]
