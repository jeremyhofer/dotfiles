# The Nx cache cap, a stale install and a stale project graph

Nx behavior here was read or measured on the versions each paragraph names.

## A stale install

A checkout whose `node_modules` predates a lockfile bump runs the old Nx and shows the old
behavior: one checkout ran 23.1.1 under a lockfile at 24.0.0 and kept a per-checkout cache until
`npm ci` ran. Any "Nx does X" claim made from a stale install is a claim about the wrong version.

## One cache for every worktree

Nx 24 keeps one cache per workspace, at `~/.nx/<workspace id>/`, so a second worktree of the same
repository starts warm.

A `cacheDirectory` override switches the sharing off. Do not set one; the shared default is the
point.

A `~/.nx` that Nx cannot write switches it off too: Nx falls back to a per-checkout `.nx/cache`
(`nx/dist/src/utils/cache-directory.js`, read in 24.0.6). In an agent sandbox, grant write access
to `~/.nx`.

## The cache cap

**Cap each workspace's cache in its own `nx.json` (`maxCacheSize`), and set no `NX_MAX_CACHE_SIZE`.**
Without either, Nx 24.0.6 allows a tenth of the disk per workspace (86.7 GiB on a 867G disk). The
variable wins over every workspace's `nx.json` (`resolveMaxCacheSize`, `tasks-runner/cache.js`), so
setting it anywhere silently overrides each repository's own choice. A committed line reaches every
Nx run on every machine, CI and launchd jobs included. Size it for at least 10 parallel branches,
each with its own results: 10 times one branch's full run (the largest cached entry per project,
target and configuration, summed from the `cache_outputs` and `task_details` tables of
`~/.nx/<id>/databases/*.db`), and no less than `10GB`. `GB` means GiB. Eviction, read from the
native binary's SQL: entries unused for 7 days go first, then the least recently used, 100 at a
time, while the total is over the cap. **Nx evicts only what its database lists:** cache
directories left without a row (2,338 of them, 974 MiB, in one workspace after its database was
replaced) stay until `nx reset` (measured 2026-12-05).

## A stale project graph after a path-alias change

**The project graph is cached too, and it can go stale after a path-alias change.** Besides the task
cache, Nx keeps the project graph it builds, the per-file import edges included, in the checkout's
`.nx/workspace-data/`. Measured twice in one workspace on 2026-11-09 under Nx 24.0.2: after a change
to the TypeScript path aliases (`paths` in `tsconfig.base.json`), the cached graph kept stale edges,
the second time on `main` after a plain fast-forward. Two projects lost their edge to a library they
both import. A task hash built on that graph leaves the library out, so a later edit to the library
replays those projects' tasks green from the cache: the same silent stale replay as an undeclared
input, with every declaration correct. It does not happen every time, and no upstream issue was found
that matches it exactly.

**The cure is to delete the three files that hold the cached graph.** Run this from the workspace
root. Where `NX_WORKSPACE_DATA_DIRECTORY` is set, the files are in that directory.

```sh
npx nx daemon --stop   # where a daemon runs
rm -f .nx/workspace-data/project-graph.json .nx/workspace-data/file-map.json .nx/workspace-data/source-maps.json
```

Until the cause is known, run it before a gate in any checkout that takes an alias change, by a
commit or a pull. Run it also at the start of a CI entrypoint whose working tree persists between
runs. The next command rebuilds the graph. To see whether a checkout is affected, compare
`nx graph --file=<out>.json` before and after the deletion for an edge you know exists.

**Do not use `nx reset --onlyWorkspaceData` for this.** It deletes the checkout's
`.nx/workspace-data/` and also `~/.nx/<workspace id>/databases/`, the index of the shared task cache
(`cleanupWorkspaceData` in `nx/dist/src/command-line/reset/reset.js`, read in 24.0.5 and 24.0.6).
The cached outputs in `cache/` stay, but Nx no longer finds them.

Measured on 2026-12-22 under Nx 24.0.6, daemon off, on two clones of one workspace that share
`~/.nx/<workspace id>/`:

- After the reset in one clone, the other clone, never reset, went from a cache hit to a miss.
- A false edge planted in `file-map.json` showed in `nx graph`. After deleting the three files, the
  edge was gone and both clones still got their cache hits.
- The deletion also worked with `NX_WORKSPACE_DATA_DIRECTORY` set to a directory inside the checkout.
- `NX_CACHE_PROJECT_GRAPH=false` is not a cure. It gives a right graph for that one command, but
  neither reads nor rewrites the stored graph, so the next plain run was stale again.

Not measured:

- The deletion on a graph gone stale from a real alias change. The planted edge stands in for it.
- The daemon. From reading the code, `--onlyWorkspaceData` does not stop it, and a running daemon
  holds its graph in memory. So stop it before you delete the files.
