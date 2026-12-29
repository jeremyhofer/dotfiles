# The fleet manifest: `~/Devel/mani.yaml`

One file per domain, written by that domain's private layer (the home and work repository sets are
separate, so each writes its own whole file). It does two jobs at once:

- **`mani` reads it** to clone and sync the domain's repositories into `~/Devel`. `mani sync
  --parallel` (4 at once; `--forks N` for more) clones several at a time, custom `clone:` commands
  included; stay serial for repositories that prompt for credentials. `mani describe` shows only some
  of mani's own keys (not `clone:`), so it is not a view of what an entry declares: read a key with
  `fleet-decl`. `mani` looks for a `mani.yaml` at or above the current directory; `~/.zshenv`
  exports `MANI_CONFIG=~/Devel/mani.yaml` when that file exists, which mani uses only when the
  search finds nothing, so `mani` works from anywhere and a repository's own `mani.yaml` still wins.
- **The base's tools read declarations about each repository from it**, always through `fleet-decl`,
  so that every tool resolves a path to the same entry.

`FLEET_RECORD` points the tools at another file (tests use this). Validate with:

```sh
fleet-decl --check      # prints findings; exit 0 clean, 1 findings, 2 the file is unusable
```

`overlay-doctor` runs the same check on the private layer's copy. Keys this page does not list are
allowed (other tools may read the file), except near-misses of the `leak*`, `canonical*`, `container*`, `claude*`,
`mise*` and `worktrunk` names below, which `--check` refuses as probable typos.

## What reading it means for a missing or broken file

`fleet-decl` exits 1 for "this repository declares nothing" and 2 for "the manifest cannot be read".
A tool that enforces something treats 2 as a refusal, never as "nothing declared". `leak-guard`
refuses the commit. So does `run-repo-gates`, when a repository has a gate it would have to classify.

`fleet-decl` itself also exits 2 for an ABSENT file, so each tool that must tell the two apart looks
for the file first. `run-repo-gates` reads nothing at the manifest's path as "nothing declared". It
does not run the gate, says so in one line, and lets the commit or push through. This holds with or
without `fleet-decl`. A folder or a link with no target at that path is not absence, and it refuses.

## Project keys

Each entry is `projects.<name>`. The name is the key other tools use (`fleet-decl --entry <name>`).

### `mani`'s own

| Key | Value | Notes |
| --- | --- | --- |
| `path` | path relative to `~/Devel` | where `mani sync` puts the clone, and where `mani` tasks run. For a standard clone, the repository root. For a bare container, the DEFAULT-BRANCH WORKTREE (`<container>/<default-branch>`), never the container ([`repository-layouts.md`](repository-layouts.md)). Required by `mani` |
| `url` | the clone URL | `mani sync` sets `origin` from it. Required by `mani` |
| `tags` | list | `mani` selects by tag (`mani sync --tags active`). Two tags also change what the base's tools do (below) |
| `env` | map | exported to `mani` tasks for that project |
| `clone` | a command | replaces `mani`'s own clone. A standard clone needs none: `mani`'s own clone and `fleet-repo clone <name>` run the same `git clone`. `fleet-repo clone <name>` here declares a bare container (`git-clone-worktree --mani-project <name>` still works, as a forwarding shim); leaving it out of an entry meant to be bare makes it a standard clone, silently. `mani` runs it only where `path` does not exist yet, so a later change to the declaration reaches an existing container through `fleet-repo clone <name>` run by hand (it reconciles), never through `mani sync` |
| `branch` | a branch name | the branch a standard clone's checkout is on: `mani sync` and `fleet-repo clone` both clone with `git clone --branch <branch>`. Absent: the remote's default branch. Also what `fleet-repo check` compares the checkout against (`checkout-branch`), and what makes a standard entry part of a no-argument `fleet-repo check` |
| `single_branch` | `true` | a standard clone fetches only its `branch` (`git clone --single-branch`), for a very large repository; `fleet-repo` adds a fetch refspec for each `worktrees:` branch on top. `fleet-decl` reads `false` as absent |
| `worktrees` | list of `{name, path}` | durable worktrees; `path` is relative to the project's `path`: `.worktrees/<name>` in a standard clone, `../<name>` beside a bare container's default branch. A standard clone's worktree with no `path` goes under the directory `~/.config/worktrunk/worktree-dir` names (`.worktrees`, or `.claude/worktrees` where the chezmoi flag `claudeWorktrees` is on; see the repository-layouts reference). Each `name` is a branch, and `fleet-repo clone` fetches it and creates the worktree with an upstream. A `name` the remote does not have is cut from the remote's default branch ([below](#a-worktree-branch-that-is-not-on-the-remote)). `mani sync` creates them too where no `clone:` replaces its own, but (mani 0.32.1, measured) on a NEW branch named after the directory, from the checkout's commit, so let `fleet-repo clone <name>` make them |
| `sync` | `false` | `mani sync` never clones it, not even when named (`mani sync <name>`); clone it by hand if a machine wants it. Once it exists on disk it is an ordinary project: `mani exec --all`, `mani run` and `mani list` include it, and `fleet-decl` reads its declarations either way |

Top-level `tasks:` are `mani` tasks (`mani run <task>`). `lint-tasknames` checks their names against
the shared task vocabulary.

### Tags the base's tools act on

| Tag | Meaning | Effect |
| --- | --- | --- |
| `upstream` | somebody else's repository, cloned to read or build | no `leakPolicy` needed; `run-repo-gates` does not run its tracked hooks; `hook-doctor` and `lint-tasknames` skip it |
| `external` | lives under `~/Devel/external/`, including our own packaging repositories | not the same as `upstream`: an `external` repository we author keeps its gates |

Every other tag is the domain's own vocabulary and only selects.

### The fleet's declarations

| Key | Value | Read by | Required |
| --- | --- | --- | --- |
| `scope` | a path prefix, relative to `~/Devel` or absolute | `fleet-decl`: resolves a repository path to this entry by the LONGEST matching scope, so nested repositories resolve to the inner one. A scope that does not exist on this machine is skipped | for any entry a per-repository tool must find. An entry without one is never matched to a path |
| `leakPolicy` | `strict`, `private`, `notes` or `internal` | `leak-guard`, `hook-doctor` | yes, unless tagged `upstream` or fleet-only (see below). `fleet-decl --check` reports `[policy-missing]` |
| `leakPrefix` | comma-separated identifier prefixes | `leak-guard` | no. The repository's own program prefix(es): markers carrying one of them are allowed in this repository |
| `leakDisable` | `true` | `leak-guard`, `hook-doctor` | no. Turns the publish guard off for this repository entirely; prefer a wider `leakPolicy` |
| `container.branches` | `all`, `default` or a list of branch names | `fleet-repo` | no. Which branches a bare container fetches, beyond the default branch and every `worktrees:` name (always fetched). Absent: `containerDefaults.branches`, else `all` |
| `container.filter` | a git `--filter` spec, e.g. `blob:none` | `fleet-repo` | no. A partial clone: every commit and tree, file contents only on demand. Applies to a FRESH clone only; on an existing unfiltered container it is reported, not applied |
| `worktrunk.layout` | `bare` or `nested` | `wt-config-gen` | no. Where `wt` puts worktrees: siblings of a bare clone, or under `<repo>/.worktrees/` (`<repo>/.claude/worktrees/` where the chezmoi flag `claudeWorktrees` is on, read from `~/.config/worktrunk/worktree-dir`). Without it, the default in `base.toml` chooses by the repository's shape: a bare repository named `.git` gets siblings, anything else nests |
| `worktrunk.bootstrap` | `true` or `false` | `wt-config-gen` | no. Whether a new worktree installs its dependencies (`wt-bootstrap`) |
| `worktrunk.bootstrapDirs` | list of directories relative to the repository root, e.g. `[frontend, tools/ui]` | `wt-config-gen` (the hook becomes `wt-bootstrap -C . -C frontend -C tools/ui`); read with `fleet-decl --entry-list <project> worktrunk.bootstrapDirs` | no. Nested packages whose own lockfiles a new worktree installs after the root's, in the order listed. Declared rather than discovered, because a repository may track lockfiles in test fixtures that must never be installed. Only with `worktrunk.bootstrap: true`. `--check` reports `[worktrunk-value]` for an entry that is absolute, has a `.`, `..` or empty component, holds a character outside letters, digits and `._-/` (a space or quote is refused, never quoted), or is listed twice; and for an empty list, a value that is not a list, or the key without `bootstrap: true` |
| `claudeTrust` | `false` | `claude-trust-check` | no. `false` leaves the project, and its launch directory, out of the workspace-trust check: for a repository no agent session should run in (a secrets store, a third-party clone kept for reading). Any other value, or none, is checked; `--check` refuses a value that is not an unquoted boolean, since `"false"` or `no` is a string in YAML 1.2 |
| `claudeLocalSettings` | a settings file, relative to `~/.dotlocal` or absolute | `claude-project-settings` | no. Merged into the repository root's `.claude/settings.local.json`. Claude Code reads that file at the repository root for a session started anywhere in the repository, subdirectories included, so its grants reach every session there: beside `claudeDirSettings`, keep it to what every session may have; `check` reports a permission rule a session saved there ([`private-layer.md`](private-layer.md#the-repository-manifest)) |
| `claudeDirSettings` | a map of `<directory>: <settings file>`, the directory relative to `path` | `claude-project-settings` | no. For a session started in a subdirectory (a `canonicalLaunchDir` inside the repository): each file is merged into `<directory>/.claude/settings.json`, the only project settings file Claude Code reads from the session's starting directory. Each file is that directory's complete declaration; nothing is shared between directories. A key that is absolute, is `.` (the root is `claudeLocalSettings`), has a `.` or `..` segment, or resolves outside the repository is refused, and so is a `settings.json` git tracks, so the repository must ignore it. `--check` reports `[claudeDirSettings-value]` for a value that is not a map of non-empty strings |
| `liveDataPaths` | list of paths (a directory or a file), each absolute or `~/`-relative, narrower than `/` or `~`, with no `.` or `..` component and no glob | `fleet-decl --live-data-paths`, which a private layer's settings turn into protection for every session | no. Paths holding real, non-reproducible data (a live database, a state file). The home layer makes each a sandbox write-deny and an `Edit` deny for every session, so no agent command or file tool can write or delete it; commands run outside the sandbox (excluded commands, hooks, a terminal) are not covered. `fleet-decl --check` reports `[liveDataPaths-value]`, and `[liveDataPaths-overlap]` for each `canonicalData` path or `canonicalWrites` repository path (the project's `path`, as `fleet-canonicals` resolves it) that equals a live-data path or lies inside one, compared as places and again with symlinks resolved where both exist, and on macOS without regard to case, as `fleet-canonicals` decides it (it does not read a launch file's `allowWrite`, the launch directory or a glob); `fleet-canonicals` refuses to start a seat when one of its write folders (a `canonicalData` path, a `canonicalWrites` repository, an `allowWrite` path of its launch file, its launch directory) equals a live-data path or lies inside one, as written or with symlinks resolved, or when a glob `allowWrite` entry can match one (matched as text; a trailing `/**` is the folder before it), because the sandbox leaves a folder that is granted for writing and denied for reading and writing readable, and when `--live-data-paths` exits 2. A write folder that contains a live-data path is not refused (a note); `--live-data-paths` fails closed (exit 2) on any invalid entry rather than listing the rest |
| `miseTrust` | `true` or `false`, unquoted | `fleet-decl --check`, and `mise-fleet-trust`, which the apply runs where chezmoi data sets `miseActive`: it trusts each opted-in project's own `mise.toml` and `mise.local.toml`, each by its path, never the directory as a prefix | yes, for a repository whose checkout at `path` tracks a `mise.toml` at its top level (`git ls-files`) or holds a `.mise.secrets.sops.json` there: `true` trusts it; `false` is a recorded decline, and the repository stays untrusted, so its pins and `[env]` fail every shim run that has no terminal to approve them. Default deny, declared per repository, with no tag exempt: a third-party clone you do not work in gets `false` and a comment saying why. `--check` reports `[miseTrust-missing]` for such a checkout with no `miseTrust`, `[miseTrust-value]` for a value that is not an unquoted boolean, and `[miseTrust-unreadable]` for a checkout whose `.git` git cannot read. The checkout is looked at on this machine only, at `path` (relative to `~/Devel`, or absolute); one not on disk here is skipped, so run `--check` on each machine. A `mise.toml` below the top level does not count |
| `miseIgnore` | list of paths inside the project, relative to `path`: no absolute or `~` path, no `.`, `..` or empty component, no glob | `fleet-decl --check`, and `mise-fleet-trust`, which joins each onto the project's directory in `ignored_config_paths` in mise's miserc (`miserc.toml` in mise's configuration directory), the only configuration file mise honors that list from | no. Directories whose mise configs mise skips (a vendored tree, a fixture holding a `mise.toml`), beside the dependency directories (`node_modules`, `.venv`, `vendor`, at any depth in the project) the tool lists by itself. Read only on a project with `miseTrust: true`. `--check` reports `[miseIgnore-value]` for a value that is not a list, an entry of the wrong shape, or a list on a project without `miseTrust: true` |
| `commitConvention` | `own` | `commit-msg-lint`, in the same `fleet-decl --decls` call as `tags` | no. The repository's owners keep a commit-message convention of their own, so the fleet's Conventional Commits hook skips it. Absent, the hook applies. `fleet-decl --check` reports `[commitConvention-value]` for any other value, and `[unknown-key]` for a near-miss of the name |
| `readoutKind` | `product` or `tooling` | `fleet-readout week`, in its own `fleet-decl --values readoutKind` call | no. What the repository's work is for, in the weekly readout's model of points: `tooling` (the fleet's machinery: a notes repository, the dotfiles, infrastructure) gives all its points to tooling; `product` splits them between feature and tooling by its commits' Conventional Commit types (feat and fix against the tooling types; docs and the rest in neither). Absent, the readout prints `undeclared` in those two cells. Declared, never inferred from a name. `fleet-decl --check` reports `[readoutKind-value]` for any other value, and `[unknown-key]` for a near-miss of the name |
| `canonicalLaunchSettings` | a path to a JSON file of Claude Code settings: relative to `${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`, ending in `.json`, with no `..` or `.` component and no glob | `fleet-canonicals`, which deep-merges the file into the `--settings` it passes at every launch, its own `env.CLAUDE_CODE_TMPDIR` winning; read with `fleet-decl --canonical <name> canonicalLaunchSettings` | no. A seat's own sandbox and permission settings. A declared file that is missing, not a JSON object, or sets `env.CLAUDE_CODE_TMPDIR` refuses the launch. `fleet-decl --check` reports `[canonicalLaunchSettings-value]` for a path that is absolute, `~`-relative, climbs out, is globbed or does not end in `.json` |
| `canonical` | a session name | `fleet-canonicals` (the session launcher); `memory-doctor` | no. Declares the project's long-running agent session |
| `canonicalIdentity` | text | the session launcher | yes when `canonical` is set |
| `canonicalLaunchDir` | a path | the session launcher; `memory-doctor` | yes when `canonical` is set |
| `canonicalLaunchModel` | a model id | the session launcher | yes when `canonical` is set; `canonicalDefaults` may supply it |
| `canonicalRemoteControl` | `true` or `false` | the session launcher | no. Overrides the machine's `remote-control` key in `fleet-canonicals`' config for this canonical: when true, `up`, `refresh` and `resume --fork` launch it with `--remote-control <name>`, reachable from the Claude app under its name |
| `canonicalBgIsolation` | `none` or `worktree` | the session launcher | no. The `worktree.bgIsolation` of the seat's launch settings, so two seats of one repository can differ. `none` lets the session edit the working copy. `worktree`, Claude Code's default, makes it enter a worktree first. `up`, `refresh` and `resume --fork` pass it, over the value in the seat's launch file. A differing file value gets a line on stderr, and the file's other `worktree` keys stay. A plain `resume` wakes a session with its saved options. Another value, or a record that can't be read, refuses the launch. `fleet-decl --check` reports `[canonicalBgIsolation-value]`. An empty string is refused too. A YAML null (`null`, `~` or nothing) means not set |
| `canonicalMcpConfig` | an absolute path under `/usr/local/lib/`, or `claude/seats/<name>.json` relative to `${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`. Neither has a `.`, `..` or empty part, or a symbolic link on it (below that root, for the second). The second has no glob | `fleet-canonicals`. `up`, `refresh` and `resume --fork` pass it as `--mcp-config <absolute path>`, right before `--settings`. Read it with `fleet-decl --canonical <name> canonicalMcpConfig` | no. The MCP server file of this one seat. Another value, a null too, is `[canonicalMcpConfig-value]` in `fleet-decl --check`. The key's read then exits 2, which refuses the start. A link is judged on the parts of the path that exist on the machine that reads it. So a file that is not installed passes the record, and the launch refuses it. The launch wants a file it can read, in JSON, with an `mcpServers` object. For a file under `/usr/local/lib/` it also wants the file and every folder above it root's, none writable by group or others. `resume` never wakes such a seat in place. `canonicalDefaults` supplies no such key. See [`fleet-sessions.md`](fleet-sessions.md#a-seats-own-mcp-server) |
| `canonicalAutostart` | `true` or `false`, unquoted (`fleet-decl --check` refuses anything else) | the session launcher | no. Whether a bare `up` starts this canonical (and so `resume-at`, which runs a bare `up` after a usage reset). `false` makes it an on-demand seat: it starts only when named (`up <name>`, `refresh`, `resume`, a queued request) or under `up --all`, and `status` shows it down as `off (on demand)`, not `MISSING`. Unset, the machine's `autostart-default` in `fleet-canonicals`' config applies, and with that unset too the canonical autostarts |
| `canonicalMachines` | list of hostnames, each exactly as `hostname` prints it on that machine (a whole, case-sensitive match; not an alias or a free label) | the session launcher | yes when `canonical` is set; `canonicalDefaults` may supply it. A machine expects, and launches, only the canonicals that list its `hostname`, so a name that does not match leaves the canonical unexpected there, silently |
| `canonicalRole` | `director`, `program-manager`, `project`, `builder`, `assistant` or `independent` | the session launcher, which picks the seat's opening lines by it | no. The seat's role. `independent` is a seat that loads none of the role lines and is not managed: it has no `canonicalManager` (`[canonicalManager-role]`) and starts with only its `canonicalDuties` file, if it declares one. `assistant` is a seat whose owner drives its project. The owner alone orders its work. The director may set its standards, and may refresh, start or stop it. The director never orders what it builds. Its lines are its own, so the shared lines are not added. It needs `canonicalWrites`. Like `independent`, it has no `canonicalManager` (`[canonicalManager-role]`), and a launch with a manager is refused. In a record where no seat has a role, every seat starts as it always did; once any seat has one, a launch of a seat without one is refused. `fleet-decl --check` reports `[canonicalRole-value]` for any other value |
| `canonicalManager` | a seat name | the session launcher | no. The seat's program manager, which must be another declared seat (`[canonicalManager-seat]`). Required for a builder seat |
| `canonicalWrites` | list of project names of this record | the session launcher, which lets the seat write each one's directory and refuses the rest of the record's repositories and data (`fleet-canonicals access` prints the result; [`fleet-sessions.md`](fleet-sessions.md)) | no. The repositories the seat may write. A repository is written by at most one seat: `--check` reports `[canonicalWrites-claimed]` for one that two seats list, and `[canonicalWrites-value]` for a name that is no project of the record |
| `canonicalData` | list of directories, each absolute or `~/`-relative, narrower than `/` or `~`, with no `.` or `..` component and no glob | the session launcher, which lets the seat write each and refuses the other seats' (`fleet-canonicals access`) | no. The data folders the seat looks after. A folder has one seat (`[canonicalData-claimed]`, `[canonicalData-value]`). **It must not be, or lie inside, a `liveDataPaths` path of any project**: `--check` reports `[liveDataPaths-overlap]`, and a launch whose write folder does is refused (see `liveDataPaths`) |
| `canonicalDuties` | a path to a markdown file: relative to `${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`, ending in `.md`, with no `..` or `.` component and no glob | the session launcher, which puts the file after the seat's role lines in the one file it hands claude (a record where no seat has a role ignores the key) | no. The seat's own duties, in ten lines at most. Longer standing context belongs in the repository's own context file or its register. A declared file that is missing or unreadable refuses the launch. `--check` reports `[canonicalDuties-value]` for a path of another shape |
| `canonicalOwnFiles` | one line of text | the session launcher, which names it in the director's line 5, beside the repository that holds the director's launch directory | no. What the director may write, in words ("entries in a piece of work's history, and its own lists"). Only a director has it (`[canonicalOwnFiles-role]`), a director must declare it (`[canonicalRole-incomplete]`), and a value that is not one non-empty line is `[canonicalOwnFiles-value]` |
| `canonicalActiveLimit` | a positive integer, unquoted | `register-lint`, through `fleet-decl --canonical <name> canonicalActiveLimit` | no. On the project that declares a seat: how many `active` entries that seat may hold in a register. A seat with none has 2. `fleet-decl --check` reports `[canonicalActiveLimit-value]` for anything but a positive integer |
| `canonicalRegister`, `canonicalDecisions` | one directory each, absolute or `~/`-relative, by the same rules as `canonicalData` | the session launcher, which names them in a builder seat's first line | no. Where a builder seat's register and decision records are kept. Only a builder seat has them (`[canonicalRegister-role]`, `[canonicalDecisions-role]`), and a builder seat must declare both and a manager (`[canonicalRole-incomplete]`) |

**The layout is declared, and `fleet-decl --layout <name>` reads it.** An entry is a bare container
when it has a `container:` block, a `clone:` command that runs `fleet-repo` (or its older name
`git-clone-worktree`) as a command word, or `worktrunk.layout: bare`; any other entry is a standard
clone. `fleet-repo`, `wt-config-gen` and `fleet-repo check` all ask this one reader, so the layout is
stated once and no two tools can disagree about it. A bare entry gets sibling worktrees from
`wt-config-gen` unless `worktrunk.layout` says otherwise. `fleet-decl --check` validates the
`container:` block: `branches` must be `all`, `default` or a list of non-empty strings, `filter` a
non-empty string, and a near-miss of either key (`branchs`) is reported as `[container-key]`.

A container's bare repository is named `.git`. One made before that keeps it in `.bare` behind a
pointer file; every `fleet-repo` verb accepts both, `fleet-repo check` reports the old one as
`old-layout` and prints the conversion
([`repository-layouts.md`](repository-layouts.md#converting-a-bare-container-from-the-old-shape)).

```yaml
containerDefaults:            # fleet level; absent means every entry's branches is all
  branches: default
projects:
  ios:
    path: work/ios/develop    # <container>/<default-branch>
    url: git@github.com:org/ios.git
    clone: fleet-repo clone ios
    worktrees:
      - name: main
        path: ../main
    container:
      branches: default       # all | default | [names]
      filter: blob:none
```

What each form fetches: `all`, every branch; `default`, the remote's default branch only; a list,
the default plus those names; and in every case the `worktrees:` branches. The set is written into
the container as fetch refspecs, so a later `git fetch` or `git pull` stays inside it. That is also
what keeps branch names differing only in case (`Feature/x`, `feature/x`) from colliding on a
case-insensitive file system: an undeclared one is never fetched. Changing the declaration and
running `fleet-repo clone <name>` again reconciles an existing container: it adds and fetches new
branches, drops the refspec and remote-tracking ref of a branch no longer declared, and only
REPORTS a local branch or worktree for it, since either may hold unpushed work.

`fleet-repo check` compares the declaration with the disk (exit 0 clean, 1 drift, 2 manifest
unusable). With no project named, it examines every bare entry and every standard entry that
declares `branch:`. So a machine whose manifest declares no standard entries sees no change.

`fleet-repo update` fast-forwards a repository's worktrees, holding any it could change under someone.
With `--all` it does every repository cloned here. It takes the remote's address from `url`, not from
the checkout's `origin`. It runs no hook or filter of the checkout's own, so it holds a checkout that
needs one. It also holds a partial clone (`container.filter`) and Git LFS with a `file://` or path
`url`.

Its git can write only the checkout (`bwrap` or `sandbox-exec`), so inside a session's sandbox it
holds every checkout. Its `PATH` has no mise shim folder, so a program that exists only as a shim
isn't found. It follows no symbolic link inside the checkout: a declared worktree behind one is not
updated, with exit 1. Where that tool is missing, or cannot start outside a sandbox, it also exits 1.
`fleet-repo --help` has the details.

`fleet-repo update` on an entry with no `url` is an error (exit 2). With `--skip-no-url`, which a
session launch passes, it is one line and exit 0: there is nothing to update from.

#### A worktree branch that is not on the remote

In either layout, `fleet-repo clone` cuts such a branch from the remote's default branch, at the
commit the remote has now. One line names the branch and the base. It pushes nothing. The branch's
upstream is its own name, which the remote does not have yet. A plain `git pull` in it therefore
stops instead of merging the default branch, and a plain push goes to its own name or is refused.

Run `fleet-repo clone <name>` again after the first push. A clone that fetches a set of branches
then fetches this one too.

Until the push, `fleet-repo update` says the branch is "not pushed yet", which is not a failure
(exit 0). `clone` marks the branch it cuts with `branch.<name>.fleetrepounpushed`. `update` says this
only for a marked branch that the remote says it lacks. `clone` removes the mark once it sees the
branch on the remote, and `update` once the branch has its upstream. Any other branch with no
upstream is still reported, with exit 1. Where its configured upstream is its own name and the remote
lacks it, `update` says that the branch is gone from the remote.

A push followed by a deletion on the remote, with neither `clone` nor `update` between them, can
leave no trace of the push. `update` then still says "not pushed yet", and `clone` does not warn.

On a bare container that fetches a set, `clone` warns and exits 1 for a declared branch that is gone
from the remote. This holds where it has a local branch and is not unpushed. `clone` keeps that
branch.

`fleet-repo check` on a bare container says "not pushed yet" for a marked branch, and counts no drift
for its upstream. `check` is offline, so it goes by the mark and does not ask the remote. Where that
container fetches a set, `check` still reports the refspec as missing.

`clone` creates nothing and says why in three cases: it cannot ask the remote, the remote's HEAD
names no branch, or a fetch fails.

### Adding a repository, and proving it

**As a standard clone**, the fleet layout:

1. **Write the entry** with `path:` the repository root, `scope:` the same, and `branch:` the branch
   its checkout should be on; no `clone:`. Where a chezmoi instance deploys the manifest, edit that
   source and apply.
2. **Validate:** `fleet-decl --check`, and `fleet-decl --layout <name>` prints `standard`.
3. **Prove it on that one project:**

   ```sh
   mani sync <name>                                        # or: fleet-repo clone <name>
   git -C <path> rev-parse --is-bare-repository            # false
   git -C <path> branch --show-current                     # the declared branch
   fleet-repo check <name>                                 # exit 0
   ```

   Then add `.worktrees/` to the repository's `.gitignore` if it is not there yet, and
   `.claude/worktrees/` too if this machine has, or will turn on, the `claudeWorktrees` flag.

**As a bare container**, on a machine that still uses them:

1. **Find the default branch**, which differs between repositories:
   `git ls-remote --symref <url> HEAD` (first line: `ref: refs/heads/<default>  HEAD`).
2. **Write the entry** with `path: <container>/<default-branch>` (the worktree; the container is its
   parent) and `clone: fleet-repo clone <name>`.
3. **Validate:** `fleet-decl --check`, and `fleet-decl --layout <name>` prints `bare`.
4. **Prove it on that one project** before syncing the rest:

   ```sh
   mani sync <name>
   git -C <container>/.git rev-parse --is-bare-repository          # true
   git -C <container>/<default-branch> rev-parse --git-common-dir  # ends in <container>/.git
   fleet-repo check <name>                                         # exit 0
   ```

A ✓ from `mani sync` is not the proof for a container, because three mistakes also tick: leaving out
`clone:` (a standard clone, with `worktrees:` nested inside it), naming the container in `path:` (the
container is built one level up), and adding `clone:` to an entry whose `path` already holds a clone
(`mani` runs `clone:` only where `path` is missing, so nothing changes). A wrong default branch in
`path:` warns "manifest expects the worktree at" and marks the project ✕; fix `path:` and re-sync. A
hand edit of the manifest does not run `wt-config-gen`, so new worktrees nest until it runs;
`fleet-repo check` reports that as `worktrunk-missing`.

**What `leakPolicy` allows.** The publish guard keeps two classes of the domain's private vocabulary
out of repositories, from files the private layer supplies under `~/.dotlocal/`: **markers**
(`git-leak-markers`: program identifiers such as a register entry's id, and pointers into the
domain's notes) and **sensitive terms** (`git-leak-sensitive`).

| `leakPolicy` | Markers | Sensitive terms |
| --- | --- | --- |
| `strict` (also the default when absent) | blocked, except the repository's own `leakPrefix` | blocked |
| `private` | blocked, except its own `leakPrefix` | allowed in commits; still blocked on a push to a destination the domain has not declared private (`git-leak-policy`) |
| `notes` | allowed | allowed |
| `internal` | allowed | allowed |

A domain that supplies neither pattern file has no guard: every commit passes and `leakPolicy`
governs nothing.

A record that declares none of the seat keys is valid: the keys are optional, so a machine that
gives its seats no role keeps working. Setting up a seat with them is
[`setting-up-a-seat.md`](setting-up-a-seat.md).

**Fleet-only entries.** An entry with no `scope` that declares a `canonical*` key or `worktrunk`
settings is exempt from `leakPolicy`: no path resolves to it, so a policy would govern nothing.

## Fleet-level keys

| Key | Value | Read by |
| --- | --- | --- |
| `containerDefaults.branches` | `all`, `default` or a list | `fleet-repo`: the `container.branches` of every entry that sets none; absent means `all` (a domain with very large repositories sets `default`) |
| `remoteConvention.remotes.<name>` | `{from: url | env.<VAR>, required: bool}` | a domain's own remote-setup tool, if it has one (`fleet-decl --fleet-keys remoteConvention.remotes`) |
| `remoteConvention.fanout` | `{name, fetch, push: [remotes]}` | the same: one remote that fetches from one and pushes to several |
| `remoteConvention.retire` | list of remote names | the same: removed from every managed repository wherever found |
| `canonicalDefaults` | a map of seat keys | `fleet-decl`, so every tool that reads the record through it |

### Values every seat shares: `canonicalDefaults`

A top-level `canonicalDefaults:` map holds values that each seat would otherwise repeat. A project that
declares `canonical` takes each value that its own entry doesn't hold, with limits for three keys. `canonicalManager` goes to no director,
program-manager, assistant or independent seat, nor to the manager itself. `canonicalRegister` and `canonicalDecisions`
go to builder seats only.

```yaml
canonicalDefaults:
  canonicalLaunchModel: claude-opus-5-6
  canonicalMachines: [workstation]
  canonicalManager: platform-manager
```

- A project without `canonical` takes nothing.
- A key that the entry holds wins, whatever its value. A list is replaced, never joined.
- A seat opts out with a YAML null (`null`, `~` or nothing after the colon). The key is then not set, and no
  default is taken. A required key (model, machines) that is null is reported as missing.
- The block takes `canonicalLaunchModel`, `canonicalMachines`, `canonicalRemoteControl`,
  `canonicalAutostart`, `canonicalBgIsolation`, `canonicalManager`, `canonicalRegister`,
  `canonicalDecisions` and `canonicalActiveLimit`.
- Every other key is left out, and `fleet-decl --check` reports `[canonicalDefaults-key]`. `canonical`,
  `canonicalIdentity` and `canonicalLaunchDir` name one seat. `canonicalRole`, `canonicalWrites`,
  `canonicalData`, `canonicalLaunchSettings`, `canonicalMcpConfig`, `canonicalDuties` and `canonicalOwnFiles` say what a seat is
  or may reach, so each seat states them itself.
- A default `canonicalManager` changes what a project seat is told. Its start lines then name that manager
  as one who gives it orders, and as the one it reports to. A seat with no role takes the key too.
- A default `canonicalBgIsolation: none` applies to every seat that takes it. Each of those sessions may then
  edit its working copy without a worktree, and `access` does not print the value.
- `--check` checks each value as it checks a seat's own. A default that no seat's role may take is reported as
  `[canonicalDefaults-unused]`, with the reason. One that every seat overrides or opts out of is no finding. A required key that the block supplies is no finding.
- A block that is not a map supplies nothing, and `--check` reports `[canonicalDefaults-value]`.

`mani` ignores the block. A tool that reads the YAML itself, without `fleet-decl`, does not see the values.

## A starting point

`overlay-skeleton/Devel/mani.yaml.tmpl.example` carries the keys that a first set of repositories
and seats needs, for a new domain to fill in. Run `fleet-decl --check` after writing it.
