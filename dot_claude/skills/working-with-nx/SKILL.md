---
name: working-with-nx
description: 'Use when running, configuring, profiling or timing tasks in an Nx workspace — gates with `--nxBail`, `affected`, `inputs`/`outputs`, the cache, `NX_PROFILE`, `--graph`, `parallelism`, plugins and atomized targets (`createNodes`, `@nx/playwright`, the Vitest atomizer), or Nx run inside another Nx task. Also fires on the failure signatures — "Attempted to open socket that exceeds the maximum socket length", a cache that is per checkout instead of shared, a warm run with fewer cache hits than expected, an `affected` run that skips a project whose file changed, a task graph tool that crashes or finds no dependencies, `{workspaceRoot}` refused in a command, a Playwright config Nx ignores, a one-spec run failing on coverage thresholds, a nested Nx fixture whose cache checks fail, a task replayed green from the cache after an edit to a library it imports (a stale project graph after a tsconfig path-alias change), E403 from a registry round trip in a sandbox, and `UntrustedDataDirectoryError` ("is not safe to use: /tmp is owned by uid 65534") or `PrivateInstallRootError` from Nx 24.0.6 in a sandbox. Verified against Nx 24.0.2 (some points also 23.1.1; the sandbox directory points on 24.0.5 and 24.0.6); each point says where it was read, so re-check after an upgrade.'
---

# Working with Nx

Nx is a build orchestrator: it reads a *task graph* (which target of which project runs, and what it
depends on), hashes each task's declared *inputs*, and replays a stored result from its *cache* when
the hash has been seen.

The points are verified on **Nx 24.0.2** unless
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
Read `references/cache-and-graph.md` when a checkout's Nx differs from its lockfile, or a second worktree
starts cold.

**Nx 24 keeps one cache per workspace, shared by every checkout and worktree, at `~/.nx/<workspace
id>/`** (`nx/dist/src/utils/cache-directory.js`). Two things switch the sharing off without telling you:

- A `cacheDirectory` override in `nx.json` or the environment. Do not set one.
- A `~/.nx` Nx cannot write. It falls back to a per-checkout `.nx/cache`. In an agent sandbox this
  means the sandbox must grant write access to `~/.nx`; without the grant every checkout is cold and
  nothing says why.

**Cap each workspace's cache in its own `nx.json` (`maxCacheSize`), and set no `NX_MAX_CACHE_SIZE`.**
The variable wins over every workspace's `nx.json`. Size the cap for at least 10 parallel branches:
10 times one branch's full run, and no less than `10GB` (`GB` means GiB). **Nx evicts only what its
database lists:** a cache directory without a row stays until `nx reset`.
Read `references/cache-and-graph.md` when you set or size a cap, or when the cache outgrows it.

**Claude Code sessions run Nx with no socket at all: `NX_DAEMON=false` and `NX_ISOLATE_PLUGINS=false`.**
The dotfiles base sets both in each session's `~/.claude/settings.json` `env`. Where the base's settings are not deployed, set both per command. The failures this
avoids:

- "Attempted to open socket that exceeds the maximum socket length": a fallback socket in a nested checkout.
- "The Nx Daemon for '<two>' received a message from a different workspace ('<one>') and refused to
  process it": two workspaces share one `NX_SOCKET_DIR`. Where a daemon is wanted in a sandbox (up to Nx 24.0.2), give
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
  sandbox from 24.0.6 with `PrivateInstallRootError` (read, not measured here). Run it from a terminal, or set
  `NX_ALLOW_INSECURE_DIRECTORIES=true` on that one command.

Read `references/sockets-and-sandbox.md` when Nx refuses a directory, or a tool cannot keep its
directories inside the workspace.

**The project graph is cached too, and it can go stale after a path-alias change** (`paths` in
`tsconfig.base.json`). A task then replays green after an edit to a library it imports. When a
checkout takes an alias change, by an edit, a pull, a merge or a branch switch, run this before a
gate. Run it also at the start of a CI entrypoint whose working tree persists between runs. Run it
from the workspace root:

```sh
npx nx daemon --stop   # where a daemon runs
graph_dir="${NX_WORKSPACE_DATA_DIRECTORY:-.nx/workspace-data}"
rm -f "$graph_dir/project-graph.json" "$graph_dir/file-map.json" "$graph_dir/source-maps.json"
```

Do not use `nx reset --onlyWorkspaceData` for this: it deletes the shared task cache's index, so
every checkout loses its cache hits.

Read `references/cache-and-graph.md` to check whether a checkout's graph is stale.

## 2. Inputs, outputs and `affected`

An *input* is anything whose change must invalidate the cache; an *output* is what Nx stores and
restores. An undeclared input is not an error: the task replays a stale result.

**A cached check that reads a setting outside the workspace names it as a runtime input**. Without that
input, the task replays an old pass after the setting changes. For a registry in the user's npm
config, the input is `{"runtime": "npm config get @scope:registry"}`.

**Legacy `affected` (`affected.legacy: true`) selects a project when the changed file is under its
root, or matches a `{workspaceRoot}` input declared by any of its targets.** A file that changes
the output of a task but selects nothing is a missing input. Plant a change in a file the input
list must cover before trusting a narrowed list.
Read `references/inputs-and-gates.md` when `affected` selects too little or too much.

**One file has one writer.** No task writes or edits another task's output. When two tasks
contribute to one file, each writes a fragment and a third task joins them.
Read `references/inputs-and-gates.md` when two tasks contribute to one file.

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
and in one it should, before trusting a derived list. Import paths are not the whole list. A helper in
another module's test directory can be reached yet sit outside the importer's inputs. A test that
reads all source as text depends on every module.
Read `references/inputs-and-gates.md` when you derive an input list from tests.

**Read `verify-task-io` findings against a single-target differential before adding an input.**
Re-audit a target reported `UNREPRODUCED` (exit 2, untrusted, never ok) alone, on a quiet
checkout, before acting on it.
Read `references/inputs-and-gates.md` for `.venv/.lock` and harness-file findings.

**Leave a target uncached only for a recorded reason.**

**A repeated identical edit times the cache, not the work.** Vary the edit per timing sample.

## 3. Running gates

A *gate* is one command that must pass before work lands (a lint, test and build run).

**One Nx invocation per gate.** Declare the targets with `dependsOn` edges and run them in one invocation.
Read `references/inputs-and-gates.md` when a shell target runs Nx inside Nx.

**`--nxBail` skips tasks not yet started; tasks already running finish** (Nx 23.1.1 and 24.0.2,
`task-orchestrator.js`). The gate exits when the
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

**`NX_PROFILE` is joined to the workspace root even when given an absolute path**
(`task-profiling-life-cycle.js:11`). A profile in a path git does not ignore changes every
whole-repository input and spoils the next warm run (fewer cache hits). Give a relative path inside
an ignored directory.

**Under nested Nx the outer process writes the profile last** (Nx 24 reads the variable in
`run-command.js`) and overwrites the inner run's per-task profile.

**Splitting one cached test target into per-layer targets moves the cost; it does not only cut
it.** Time both a top-layer and a bottom-layer edit against an adjacent control before landing a
split. Read `references/measuring-and-plugins.md` when you plan a split.

**Write `--graph=<file>` outside the workspace.** Inside it, a formatter's whole-repository check
flags the file.

**Nx 24's task graph writes each dependency edge as an object, `{id, waitFor?, inputs?}`; Nx 23
wrote the id string** (`create-task-graph.js:124-166`). A tool that reads edges as ids crashes (Python) or silently finds no
dependencies (JavaScript). Read `edge.id` and accept both shapes.

**Time one lane with `--excludeTaskDependencies`** and the lane run alone, or the time of the lanes
it depends on folds into it.

**A one-spec timing run of a suite with a global coverage threshold exits non-zero on coverage
alone.** Read the test summary, not the exit code. Measure coverage with the project's own options.

**Check a lane's worker bound before crediting a change in file layout.**
Read `references/measuring-and-plugins.md` when a coverage run or a lane's timing looks wrong.

## 5. Plugins and atomizers

A *plugin* adds targets by inferring them from config files. An *atomizer* splits one target (all
tests of a project) into one task per file. Every atom hashes the whole project root (read in
24.0.2): an edit inside the project reruns them all. Atomize only the critical path. The Vitest
atomizer has no coverage merge.

- Nx 24: the export is `createNodes`; `createNodesV2` is deprecated.
- A `{workspaceRoot}` token is refused inside a `run-commands` command string.
- `tsc` copies no non-TypeScript file. A package that ships one needs a target that assembles it
  and a check that asserts it is in the output.
- Read in 24.0.2: atomizer overrides in `project.json` never reach the atoms. Configure atoms through
  `targetDefaults` glob keys.
- With the defaults, an atom replays stale after a generated input is regenerated (still in 24.0.2).
  Plant a change to the generated file and confirm the atom reruns before relying on it.
- `@nx/playwright` silently ignores a config not named `playwright.config.*` that sits beside
  `project.json`, and its atoms run every Playwright project.

Read `references/measuring-and-plugins.md` when you write a plugin, declare a static dependency
edge, or atomize a target.

## 6. Sandboxes

**A registry round trip (publish to a local registry, install back) needs the public registry in the
command's allowed domains.** Without
it the sandbox proxy answers E403, an environment fault and not a defect in the package. In auto mode,
re-run with the registry in `allowed_domains`. If it is still refused, stop and report it.

**Never run Nx in the dotfiles base with `SANDBOX_RUNTIME` removed or changed** (`env -u
SANDBOX_RUNTIME`, `SANDBOX_RUNTIME=`). A sandboxed run without it writes a cache
entry the terminal apply will trust. If one was written, clear the cache with Nx's own
`nx reset --onlyCache` in the base, never by deleting files under `~/.nx`.
Read `references/sockets-and-sandbox.md` for why, and for what a registry round trip fetches.

For the other sandbox cases in this skill, see the cache write grant (section 1) and placeholder
dotfiles (section 3).

## Why these rules exist

Where this skill and an installed Nx disagree, the installed source wins: read the file named in the
point, then correct the point. Read `references/measuring-and-plugins.md` for the fast-loop rules
behind these points.
