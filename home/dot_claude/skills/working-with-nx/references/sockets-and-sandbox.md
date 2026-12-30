# Nx sockets and configured directories in a sandbox

## Why Claude Code sessions run Nx with no socket

**Claude Code sessions run Nx with no socket at all: `NX_DAEMON=false` and `NX_ISOLATE_PLUGINS=false`.**
The dotfiles base sets both in every session's `~/.claude/settings.json` `env` (2026-11-10), and
retires the `NX_SOCKET_DIR` it set before. With no daemon and plugins loaded in process, Nx opens no
socket, so neither defect below can reach a session. The cost is a project graph built per command,
with no daemon to cache it. A terminal's Nx is untouched: the env reaches sessions only. Where the
base's settings are not deployed, set both per command.

Why no socket, measured 2026-11-10; each of these alone made sessions' Nx fail:

- **The default socket directories.** Nx puts its daemon and plugin-worker sockets under
  `/tmp/.nx/<uid>/` when that exists, else under `~/.nx/` (native code; `nx/dist/src/daemon/
  tmp-dir.js` names it). Any Nx run outside a sandbox creates `/tmp/.nx/<uid>`, which a sandbox
  cannot write, so Nx falls back to a socket under `<workspace>/.nx/workspace-data/d/`. In a nested
  checkout that is past the socket length limit, and every plugin fails to load ("Attempted to open
  socket that exceeds the maximum socket length"). It looks intermittent, because a workspace whose
  directory there was made earlier still works.
- **`NX_SOCKET_DIR` is one socket, not a directory of them.** It is used as given, and the daemon's
  socket in it is always `d.sock`. Two workspaces sharing one value (as the base's `~/.nx/s` did
  for every session) break each other: the second daemon takes the socket, and the first
  workspace's next command fails, exit 1, "The Nx Daemon for '<two>' received a message from a
  different workspace ('<one>') and refused to process it". Measured with 24.0.2. Where a daemon is
  wanted in a sandbox, give each checkout its own directory (`NX_SOCKET_DIR="$TMPDIR/nxs-<checkout>"`).
- **From Nx 24.0.3, no socket directory passes inside a bubblewrap sandbox.** Newer releases walk
  every level above a socket directory from `/` and refuse it unless each is owned by you or by root,
  with no opt-out (nrwl/nx#37660, merged 2026-11-03). A bubblewrap sandbox maps only your own uid,
  so `/`, `/home` and `/tmp` read as owned by 65534 (`nobody`), and every directory is refused,
  `NX_SOCKET_DIR` included ("/ sits above the configured directory and belongs to another user
  (uid 65534)"). Measured with 24.0.5: `NX_DAEMON=false` alone still exits 1, because plugin workers
  need a socket too; with `NX_ISOLATE_PLUGINS=false` as well, `show projects`, `run`, `run-many`
  and `--skip-nx-cache` all pass. Nx's own advice (`nx configure-ai-agents`,
  `sandbox.network.allowUnixSockets`) grants the default directories, which the same walk refuses,
  so by its rule it cannot help (inferred, not measured).

So, with the base's settings applied, a sandboxed session can run Nx past 24.0.2. That matters
because 24.0.0 to 24.0.2 pin undici 7.29.x, with an npm audit high (GHSA-3wwx-pv8p-q78v). A
repository that stays on 24.0.2 can instead override `undici` to `7.30.1`, which runs cleanly
(measured the same day). Do not delete `/tmp/.nx/<uid>`: a terminal's running daemon keeps its
sockets there. `--verbose` names a directory Nx rejected and why.

## A configured cache or data directory outside the workspace (Nx 24.0.6)

**From Nx 24.0.6, a CONFIGURED cache or data directory outside the workspace fails in a sandbox
too.** A `cacheDirectory` in `nx.json`, or `NX_CACHE_DIRECTORY`, `NX_WORKSPACE_DATA_DIRECTORY` or
`NX_PROJECT_GRAPH_CACHE_DIRECTORY`, is walked from itself up to `/`, and Nx refuses it if any level
is owned by a uid other than yours, root's or the workspace owner's, or is writable by others
without the sticky bit (`ensureTrustedConfiguredDir`, `nx/dist/src/utils/cache-directory.js`). A
path inside the workspace is trusted like the workspace and is not walked. Nx's defaults
(`~/.nx/<workspace id>/`, `<workspace>/.nx/workspace-data/`) are not configured directories and are
not checked. Inside a bubblewrap sandbox `/tmp` and `/home` read as uid 65534, so a configured
directory under `$TMPDIR` or `~` fails: "UntrustedDataDirectoryError: The configured Nx cache
directory … is not safe to use: /tmp is owned by uid 65534". Measured 2026-11-19 in a sandboxed
session, a one-project workspace under `$TMPDIR`, each arm run twice:

| The cache directory | 24.0.5 | 24.0.6 |
| --- | --- | --- |
| Nx's default (none configured) | pass | pass |
| `NX_CACHE_DIRECTORY` beside the workspace, under `$TMPDIR` | pass | refused |
| `NX_CACHE_DIRECTORY` under `~/.cache` | not run | refused ("/home is owned by uid 65534") |
| `NX_CACHE_DIRECTORY` inside the workspace | pass | pass |
| beside the workspace, with `NX_ALLOW_INSECURE_DIRECTORIES=true` | pass | pass, with a warning |

So a test fixture or gate that gives Nx its own directories puts them **inside the workspace they
serve**, for example `$ws/.nx/cache`, ignored by the fixture's git. That passes in and out of a
sandbox on both releases. Do not set `NX_ALLOW_INSECURE_DIRECTORIES=true` in a session's
environment: outside a sandbox the check is real, since `/tmp` is shared with every user.
Moving the directory to `~` instead of `/tmp` does not help, as the table shows. Where a tool cannot
put its directories inside the workspace, it makes them itself with `mkdtemp` (mode 0700, so only you
can change them) and sets the waiver on its own Nx processes only. The base's `verify-task-io` does
this, because its inotify watch of the checkout would record its own event file there.

## `nx migrate` and other temporary installs

**`nx migrate` (and anything else that installs packages to a temporary directory) fails in a
sandbox from 24.0.6** with `PrivateInstallRootError`. It installs under `~/.nx/tmp`, else under
`$TMPDIR/nx-installs`, and refuses each whose ancestors fail the same walk
(`createInPrivateInstallRoot`, `nx/dist/src/utils/package-manager.js`; read, not measured here).
Run it from a terminal, or set `NX_ALLOW_INSECURE_DIRECTORIES=true` on that one command: Nx then
installs under `$TMPDIR`, which in a Claude Code session is a private directory only you can write.

## `SANDBOX_RUNTIME` in the dotfiles base

Every suite target there hashes that variable, so that a pass recorded inside a sandbox never replays
in the terminal apply, where a suite can behave differently. The cache is shared by every checkout and
worktree, so a sandboxed run without the variable writes an entry the terminal apply will trust.

## A registry round trip

A round trip publishes the package to a local registry and installs it back into a scratch consumer,
a throwaway project. That project fetches its third-party dependencies from the public registry.
