---
name: working-with-nx
description: 'Use when running, configuring, profiling or timing tasks in an Nx workspace — gates with `--nxBail`, `affected`, `inputs`/`outputs`, the cache, `NX_PROFILE`, `--graph`, `parallelism`, plugins and atomized targets (`createNodes`, `@nx/playwright`, the Vitest atomizer), or Nx run inside another Nx task. Also fires on the failure signatures — "Attempted to open socket that exceeds the maximum socket length", a cache that is per checkout instead of shared, a warm run with fewer cache hits than expected, an `affected` run that skips a project whose file changed, a task graph tool that crashes or finds no dependencies, `{workspaceRoot}` refused in a command, a Playwright config Nx ignores, a one-spec run failing on coverage thresholds, a nested Nx fixture whose cache checks fail, a task replayed green from the cache after an edit to a library it imports (a stale project graph after a tsconfig path-alias change), E403 from a registry round trip in a sandbox, and `UntrustedDataDirectoryError` ("is not safe to use: /tmp is owned by uid 65534") or `PrivateInstallRootError` from Nx 24.0.6 in a sandbox. Verified against Nx 24.0.2 (some points also 23.1.1; the sandbox directory points on 24.0.5 and 24.0.6); each point says where it was read, so re-check after an upgrade.'
---

# Working with Nx

Nx is a build orchestrator: it reads a *task graph* (which target of which project runs, and what it
depends on), hashes each task's declared *inputs*, and replays a stored result from its *cache* when
the hash has been seen. Nearly every trap below is the same shape: Nx does exactly what is declared,
the declaration was not what the author believed, and nothing errors. This skill records what was
read in the installed source or measured, so you can act on it instead of re-deriving it.

Version caveat: Nx's internals move between majors. The points are verified on **Nx 24.0.2** unless
a line says otherwise. Before believing any of them, check which Nx is actually installed (first
section). Paths like `nx/dist/src/...` are inside `node_modules/nx`; read the file, not this skill,
when the answer matters.

## 1. The cache and where it lives

**Check the installed Nx against the lockfile first.**

```sh
node -p "require('./node_modules/nx/package.json').version"
```

A checkout whose `node_modules` predates a lockfile bump runs the old Nx and shows the old
behavior. Any "Nx does X" claim made from a stale install is a claim about the wrong version.
Read `references/cache-and-graph.md` when a checkout's Nx differs from its lockfile.

**Nx 24 keeps one cache per workspace, shared by every checkout and worktree, at `~/.nx/<workspace
id>/`** (`nx/dist/src/utils/cache-directory.js`). A second worktree of the same repository therefore
starts warm. Two things switch the sharing off without telling you:

- A `cacheDirectory` override in `nx.json` or the environment. Do not set one; the shared default is
  the point.
- A `~/.nx` Nx cannot write. It falls back to a per-checkout `.nx/cache`. In an agent sandbox this
  means the sandbox must grant write access to `~/.nx`; without the grant every checkout is cold and
  nothing says why.

**Cap each workspace's cache in its own `nx.json` (`maxCacheSize`), and set no `NX_MAX_CACHE_SIZE`.**
The variable wins over every workspace's `nx.json`. Size the cap for at least 10 parallel branches:
10 times one branch's full run, and no less than `10GB` (`GB` means GiB). **Nx evicts only what its
database lists:** a cache directory without a row stays until `nx reset`.
Read `references/cache-and-graph.md` when you set or size a cap, or when the cache outgrows it.

**Claude Code sessions run Nx with no socket at all: `NX_DAEMON=false` and `NX_ISOLATE_PLUGINS=false`.**
The dotfiles base sets both in each session's `~/.claude/settings.json` `env`. A terminal's Nx is
untouched. Where the base's settings are not deployed, set both per command. The failures this
avoids:

- "Attempted to open socket that exceeds the maximum socket length": a fallback socket in a nested checkout.
- "The Nx Daemon for '<two>' received a message from a different workspace ('<one>') and refused to
  process it": two workspaces share one `NX_SOCKET_DIR`. Where a daemon is wanted in a sandbox, give
  each checkout its own directory (`NX_SOCKET_DIR="$TMPDIR/nxs-<checkout>"`).
- From Nx 24.0.3, "/ sits above the configured directory and belongs to another user (uid 65534)":
  no socket directory passes inside a bubblewrap sandbox.

Do not delete `/tmp/.nx/<uid>`: a terminal's running daemon keeps its sockets there. `--verbose`
names a directory Nx rejected and why. Read `references/sockets-and-sandbox.md` when Nx fails on a
socket, when you want a daemon in a sandbox, or when a repository pins Nx 24.0.0 to 24.0.2
(an npm audit high in `undici`).

**From Nx 24.0.6, a CONFIGURED cache or data directory outside the workspace fails in a sandbox
too** ("UntrustedDataDirectoryError … is not safe to use: /tmp is owned by uid 65534").

- A test fixture or gate that gives Nx its own directories puts them **inside the workspace they
  serve**, for example `$ws/.nx/cache`, ignored by the fixture's git.
- Do not set `NX_ALLOW_INSECURE_DIRECTORIES=true` in a session's environment.
- `nx migrate`, and anything else that installs packages to a temporary directory, fails in a
  sandbox with `PrivateInstallRootError`. Run it from a terminal, or set
  `NX_ALLOW_INSECURE_DIRECTORIES=true` on that one command.

Read `references/sockets-and-sandbox.md` when Nx refuses a directory, or a tool cannot keep its
directories inside the workspace.

**The project graph is cached too, and it can go stale after a path-alias change** (`paths` in
`tsconfig.base.json`). A task then replays green after an edit to a library it imports. Run this
before a gate in any checkout that takes an alias change, by a commit or a pull, and at the start of
a CI entrypoint whose working tree persists between runs:

```sh
npx nx reset --onlyWorkspaceData
```

Read `references/cache-and-graph.md` to check whether a checkout's graph is stale.

## 2. Inputs, outputs and `affected`

An *input* is anything whose change must invalidate the cache; an *output* is what Nx stores and
restores. An undeclared input is not an error: the task replays a stale result.

**Legacy `affected` (`affected.legacy: true`) selects a project when the changed file is under its
root, or matches a `{workspaceRoot}` input declared by any of its targets.** A file that changes
the output of a task but selects nothing is a missing input. Plant a change in a file the input
list must cover before trusting a narrowed list.
Read `references/inputs-and-gates.md` when `affected` selects too little or too much.

**One file has one writer.** No task writes or edits another task's output. When two tasks
contribute to one file, each writes a fragment and a third task joins them. Two writers make the
cached output depend on run order, which is a correctness bug the cache hides.

**A committed file that a cached task writes is that task's output, never another target's plain
input.** Leave the file out of the reader's plain globs and depend on the writer, so
`dependentTasksOutputFiles` hashes it after the write. **An exclusion from a SHARED named input
reaches every target naming that set.** Run `nx show target inputs <target> --check <file>` for
every target that names the set, and give the targets that read the file without its writer a set
that still lists it.
Read `references/inputs-and-gates.md` when a task writes a committed file that another target reads.

**A project whose root holds only `project.json`, its source living elsewhere in the workspace,
names its inputs as `{workspaceRoot}` paths through named inputs**, and its edges go in
`implicitDependencies`. `{projectRoot}` and `^production` hash nothing there.
Read `references/inputs-and-gates.md` when you carve such a project out.

**An input list derived from what a test reaches must follow every import path the runner adds**
(in Python, pytest's `pythonpath`). Plant a change in each module a target should not depend on,
and in one it should, before trusting a derived list.
Read `references/inputs-and-gates.md` when you derive an input list from tests.

**Read `verify-task-io` findings against a single-target differential before adding an input.**
Re-audit a target reported `UNREPRODUCED` (exit 2, untrusted, never ok) alone, on a quiet
checkout, before acting on it.
Read `references/inputs-and-gates.md` for `.venv/.lock` and harness-file findings.

**A repeated identical edit times the cache, not the work.** Vary the edit per timing sample.

## 3. Running gates

A *gate* is one command that must pass before work lands (a lint, test and build run).

**One Nx invocation per gate.** A shell target that runs Nx inside Nx hides the real task graph from
the profile, from `--graph` and from the cache view, and every process writes the same `NX_PROFILE`
file. Declare the targets with `dependsOn` edges and run them in one invocation.

**`--nxBail` skips tasks not yet started; tasks already running finish.** The gate exits when the
longest running task ends, not at the first failure. Do cheap file-local checks in an earlier tier,
such as a commit hook, not behind a `dependsOn` edge.
Read `references/inputs-and-gates.md` when you order a gate's tasks or set `"parallelism": false`.

**A test that runs Nx inside an Nx task must drop the outer `NX_` environment.** Under
`--skip-nx-cache` Nx exports `NX_SKIP_NX_CACHE=true` to every task (`task-env.js:143`). A test that
runs a nested Nx workspace (a fixture) inherits it, so the fixture's own cache checks fail with no
defect. Strip those variables from the child's environment.

**Inside an agent sandbox, gitignored dotfiles in a main checkout can be the sandbox's empty
read-only placeholders** (a `.mcp.json`, a file under `.claude/`). Tools that parse them or read
every file fail ("Permission denied", a parse error on an empty file). Run such a gate from a
worktree, where the files are real or absent.

## 4. Profiling and measuring
**`NX_PROFILE` is joined to the workspace root even when given an absolute path.** Give a relative
path inside an ignored directory.

**Under nested Nx the outer process writes the profile last** (Nx 24 reads the variable in
`run-command.js`) and overwrites the inner run's per-task profile. This is how the single-invocation
rule shows up when you measure.

**Splitting one cached test target into per-layer targets moves the cost; it does not only cut
it.** Time both a top-layer and a bottom-layer edit against an adjacent control before landing a
split. Read `references/measuring-and-plugins.md` when you plan a split.

**Write `--graph=<file>` outside the workspace.** Inside it, a formatter's whole-repository check
flags the file.

**Nx 24's task graph writes each dependency edge as an object, `{id, waitFor?, inputs?}`; Nx 23
wrote the id string.** A tool that reads edges as ids crashes (Python) or silently finds no
dependencies (JavaScript). Read `edge.id` and accept both shapes.

**Time one lane with `--excludeTaskDependencies`** and the lane run alone, or the time of the lanes
it depends on folds into it.

**A one-spec timing run of a suite with a global coverage threshold exits non-zero on coverage
alone.** Read the test summary, not the exit code. Measure coverage with the project's own options.
**Check a lane's worker bound before crediting a change in file layout.**
Read `references/measuring-and-plugins.md` when a coverage run or a lane's timing looks wrong.

## 5. Plugins and atomizers

A *plugin* adds targets by inferring them from config files. An *atomizer* splits one target (all
tests of a project) into one task per file, so a change reruns only the affected atoms.

- The export is `createNodes`; `createNodesV2` is deprecated.
- A `{workspaceRoot}` token is refused inside a `run-commands` command string.
- `tsc` copies no non-TypeScript file. A package that ships one needs a target that assembles it
  and a check that asserts it is in the output.
- Atomizer overrides in `project.json` never reach the atoms. Configure atoms through
  `targetDefaults` glob keys.
- Plant a change to a generated input and confirm the atom reruns before relying on it: by default
  an atom replays stale.
- `@nx/playwright` silently ignores a config not named `playwright.config.*` that sits beside
  `project.json`, and its atoms run every Playwright project.

Read `references/measuring-and-plugins.md` when you write a plugin, declare a static dependency
edge, or atomize a target.

## 6. Sandboxes

**A registry round trip (publish to a local registry, install back) needs the public registry in the
command's allowed domains.** The scratch consumer fetches third-party dependencies from it. Without
the grant the sandbox proxy answers E403. That is an environment fault, not a defect in the package:
stop and report the missing grant instead of retrying or routing around the proxy.

**Never run Nx in the dotfiles base with `SANDBOX_RUNTIME` removed or changed** (`env -u
SANDBOX_RUNTIME`, `SANDBOX_RUNTIME=`). Every suite target there hashes that variable, so that a pass
recorded inside a sandbox never replays in the terminal apply, where a suite can behave differently.
The cache is shared by every checkout and worktree, so a sandboxed run without the variable writes
an entry the terminal apply will trust. If one was written, clear the cache with Nx's own
`nx reset --onlyCache` in the base, never by deleting files under `~/.nx`.

For the other sandbox cases in this skill, see the cache write grant (section 1) and placeholder
dotfiles (section 3).

## Why these rules exist

Where this skill and an installed Nx disagree, the installed source wins: read the file named in the
point, then correct the point. Read `references/measuring-and-plugins.md` for the fast-loop rules
behind these points.
