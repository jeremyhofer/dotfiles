# Sandbox grants

How a tool shipped by this base gets the access it needs inside a sandboxed Claude Code session, on
every machine, and how to tell whether a machine has it. Read before adding a tool that keeps state,
before granting a session anything, and after a Claude Code upgrade. Skill `sandbox-grants` is the
procedure a session follows when it meets a refusal or sets grants up; this page is its reference.

## Terms

- **Sandbox.** Claude Code runs each Bash command a session issues inside an OS sandbox (bubblewrap on
  Linux, Seatbelt on macOS) that may write only the session's working directories and what settings
  grant. A command outside that set is refused, often as `Read-only file system`.
- **Grant.** A settings entry that widens the sandbox. Three kinds matter here:
  `sandbox.filesystem.allowWrite` (a path the sandbox may write), `sandbox.excludedCommands` (a
  command that runs outside the sandbox altogether) and `sandbox.network.allowedDomains` (a host the
  sandbox may reach).
- **Layer.** One of the files Claude Code merges into a session's settings: managed (root-owned, set by
  an administrator: `/etc/claude-code/managed-settings.json` and `managed-settings.d/*.json` on Linux,
  `/Library/Application Support/ClaudeCode/` on macOS), the `--settings` file given at launch, the
  user's `~/.claude/settings.json`, and a repository's `.claude/settings.json` and
  `.claude/settings.local.json`. Grant lists from every layer are combined.
- **Admin-required sandbox.** One whose escape hatch an administrator has closed: managed settings (or
  a `--settings` file) set `sandbox.allowUnsandboxedCommands: false`, or managed settings set
  `sandbox.network.allowManagedDomainsOnly: true`. The same `false` in the user's own file does not
  make it admin-required.
- **Seat.** A long-running named session that `fleet-canonicals` launches
  ([`fleet-sessions.md`](fleet-sessions.md)).

## Which layers can grant

| Layer | Plain sandbox | Admin-required sandbox |
| --- | --- | --- |
| managed settings | grants | grants |
| `--settings` (a seat's launch file, `canonicalLaunchSettings`) | grants | grants |
| user `~/.claude/settings.json` (this base's merge and the domain's fragment) | grants | grants |
| repository `.claude/settings.json`, `.claude/settings.local.json` | grants | **ignored**: write, command and host grants and `permissions.additionalDirectories`; deny rules still apply |

The right column is Claude Code's sandboxing page, "Repository settings under an admin-required
sandbox" (2.1.285 and later; from 2.1.282 only `excludedCommands` was ignored). It is why this base
declares its grants in the user settings and never in a repository file: on a machine whose
administrator requires the sandbox, a repository file's grants do nothing, without any error.

**On Linux, a write grant for a path that does not exist yet has no effect.** Create the directory
first; the apply does that for every grant the base declares.

## The base's own grants

`home/.chezmoidata/sandbox-grants.toml` holds one row per tool and grant:

```toml
[[sandboxGrants]]
tool = "git-snapshot"
kind = "write"                         # write, command or host
value = "~/.local/state/git-snapshot"  # a ~/ path; `<command> *`; host or host:port
reason = "A session captures uncommitted work here before a destructive command."
inSession = true
```

`inSession` is the classification that matters: `true` when a session runs the tool in its sandboxed
Bash and the tool then needs the grant; `false` when only a hook (hooks run outside the sandbox), a
timer, a user service, the apply or a person at a terminal writes there. A `false` row grants
nothing; it records that the tool was looked at. `tests/test-sandbox-grants.py` refuses a base tool
that names a directory under `~/.local/state` or `~/.cache` with no row, so a new stateful tool is
classified in the commit that adds it.

A write row with `inSession = false` may also carry `keptOut = true`.
It marks a path that no session may hold a write entry over, such as a tool's record of itself.
Eight rows carry it:

- the record of `local-context-sync`;
- the call log of `machine-log`;
- the clone of the nightly run (`~/.local/state/dotfiles/nightly-audit`), whose code runs outside every sandbox;
- the state folders of `pre-commit-rebuild` and of `sandbox-lock`;
- the folder where `repo-read` makes its private git folder;
- the state folders of `wt-fetch-base` and of `worktree-cap`, which their hooks write outside the sandbox.

`sandbox-grants check` reports only rows with `keptOut` (`EXPOSED`, below); a row without the field
is never reported, whatever its `inSession`. The field is optional and is carried into the JSON copy.

The apply turns the rows into three things:

1. `home/dot_claude/modify_settings.json.tmpl` merges every in-session row into its array in
   `~/.claude/settings.json`.
2. `run_after_create-sandbox-grant-dirs.sh.tmpl` creates each in-session write directory.
3. `~/.local/share/dotfiles/sandbox-grants.json`, a copy of the rows, is what `sandbox-grants check`
   reads.

A malformed row (a missing field, an unknown kind, a write path outside `~/` in letters, digits and
`. _ / -`, or holding `..`) refuses the merge and fails the apply step that creates directories, so it
is caught at the first apply, and by the suites before a commit.

## Cache folders the base denies writes to

The base grants every session `~/.cache`. Some folders under it hold programs that run later outside
every sandbox, or that an apply installs. The base's `permissions.deny` denies every session writes into
four of the folders:

| Folder | What runs from it |
| :- | :- |
| `~/.cache/yay` | yay's package build clones: Git, and each package's build file, at the next update |
| `~/.cache/mise/python/pyenv` | mise's clone of pyenv, run when it lists or compiles Python versions |
| `~/.cache/pre-commit` | the hooks the `pre-commit` tool installed, at the next commit from a terminal |
| `~/.cache/chezmoi` | the archives that an apply installs, oh-my-zsh among them, for the base and for the private layer |

Each has the rules `Edit(~/<folder>)` and `Edit(~/<folder>/**)`. Claude Code adds them to the
sandbox's `denyWrite`, so they hold for commands as for the file tools. There a trailing `/**` is the
folder itself. A file tool reads the rules as gitignore patterns, where `/**` matches only what the
folder holds, so the bare rule covers the name.

A deny on a folder does not cover the folders above it. On Linux, pyenv's rule is a read-only mount
inside the writable `~/.cache`. So a command may be able to rename `~/.cache/mise` or
`~/.cache/mise/python`, and then make a new `pyenv` at the old path.

`tests/test-cache-deny-rename.py`
measures that rename on scratch mounts. Its recorded result is that the rename works. Runs outside a
session measured that on Linux on 2026-12-27 and 2026-12-28. It fails on a machine that measures otherwise.
It skips in a session's sandbox, so run it from a terminal:

```sh
python3 tests/apply-suites.py run cache-deny-rename
```

In a session, what writes pyenv's clone fails: compiling a Python, and probably mise's listing of
Python versions (`mise ls-remote python`, `mise latest python`, `mise outdated`; read in mise's
source, not run). From a terminal they work as before.

On Linux the sandbox holds a deny for a missing path with a placeholder, an empty file, which a
killed command can leave on disk. So `run_after_create-sandbox-deny-dirs.sh.tmpl` makes the folders
on each apply and replaces an empty file left there. It makes pyenv's and pre-commit's on every
Linux machine, chezmoi's too, and yay's on Arch and the systems built on it. It makes `~/.local/state/sandbox-lock`,
the folder of `sandbox-lock`, for the same reason, and `~/.local/state/dotfiles`. After a cleared cache the placeholder
can come back until the next apply. yay, mise, pre-commit or chezmoi may then fail to make its folder.

This runs the apply's folder step alone, from a terminal. It touches only those paths, and it removes
nothing but an empty file there:

```sh
b=$(chezmoi git -- rev-parse --show-toplevel) &&
  chezmoi execute-template < "$b/home/.chezmoiscripts/run_after_create-sandbox-deny-dirs.sh.tmpl" | sh
```

macOS rules a path by name and needs no folder. mise keeps its cache under `~/Library/Caches`
there, so the pyenv rule does not cover its clone on a Mac.

### chezmoi's folder

The deny is on `~/.cache/chezmoi` and not only on `external`, where the archives are. A command could
otherwise rename the folder above `external` and make a new one. The private layer's cache, `overlay`,
lies in it too, and an apply of that layer installs from there.

Whether a command can still rename a folder above this one depends on the system:

- **Linux:** `~/.cache` is a mount of its own in a session's sandbox, as its list of mounts shows. The deny
  makes `~/.cache/chezmoi` another. No folder lies between the two, and the kernel refuses to rename a mount
  point. `tests/test-cache-deny-rename.py` tries both renames on scratch mounts, but only where bwrap starts,
  so not in a session. That case has not run there yet. It is a prediction until its first run after an apply
  or in the nightly.
- **macOS:** the sandbox makes no mounts, so that reason doesn't hold there. Nobody has measured whether a
  command can rename `~/.cache` and put another `chezmoi` in a new one.

So the deny is only the second guard, on both systems. The first is the checksum of each pin
([`private-layer.md`](private-layer.md#third-party-archives)): chezmoi refuses an archive that differs,
whoever wrote it.

`chezmoi diff`, `chezmoi status`, `chezmoi-overlay diff` and `chezmoi-overlay status` work in a session
while the cache holds each archive. They write nothing there. After a pin moved, and until the next
apply, the cache lacks the new archive. The command then fails with `mkdir` or `open`, a path in
`~/.cache/chezmoi`, and "read-only file system" or "permission denied". Give it a cache of its own:

```sh
chezmoi diff --cache "$TMPDIR/chezmoi-cache"
```

That downloads each archive, so the session must reach `github.com` and `codeload.github.com`.
`--exclude=externals` and `--refresh-externals=never` don't help: chezmoi reads every archive first.

### Files that start outside the sandbox

A shell, a hook, git or ssh reads some files at its start and runs what they hold, outside every sandbox.
So do Claude Code, mise, chezmoi, a unit and a login. No grant of the base lets a command write them. The file tools
(Edit, Write) are not bound by the sandbox, so the base's `permissions.deny` holds an `Edit(...)` rule for
each file in this table. The list is not complete: [what stays open](#what-stays-open).

| Denied to every session's file tools | Who changes it |
| :- | :- |
| `~/.zshenv`, `~/.zshrc`, `~/.zprofile`, `~/.gitconfig`, `~/.ssh/config`, `~/.claude/statusline-command.sh`, `~/.local/share/git-secret-scan/` | the base's source, then `chezmoi apply` |
| `~/.dotlocal/zshenv`, `~/.dotlocal/zshrc`, `~/.dotlocal/claude/`, `~/.dotlocal/hooks/`, `~/.dotlocal/zprofile`, `~/.dotlocal/gitconfig`, `~/.dotlocal/ssh/config`, `~/.claude/hooks/` | the private layer's source, then `chezmoi-overlay apply` |
| `~/.local/bin/`, `~/.local/libexec/`, `~/.config/sway/`, `~/.config/i3/`, `~/.config/autostart/`, `~/.config/environment.d/`, `~/.config/mise/`, `~/.config/systemd/user/`, `~/Library/LaunchAgents/` | the source of the layer that has the file, then that layer's apply |
| `~/.homebrew/`, whose `Brewfile` Homebrew runs as Ruby code (macOS) | the base's source, then `chezmoi apply` |
| `~/.dotlocal/Brewfile.role`, which that `Brewfile` runs too | the private layer's source, then `chezmoi-overlay apply` |
| `~/.config/chezmoi/` | `chezmoi init`, or a person from a terminal. chezmoi's state database here is what stops an apply in a sandbox. That needs a running sandbox and an existing database. An apply that names another database or configuration passes it, limited only by the folders it may write. `tests/test-apply-database-stop.py` holds the stop. |
| `~/.config/git/`, whose `config` git reads beside `~/.gitconfig` | a person from a terminal |
| `~/.claude/plugins/`, `~/.local/share/claude/versions/`, `~/.local/share/uv-tools/`, `~/.local/share/pipx/`, `~/.local/share/fnm/`, `~/Library/Application Support/fnm/`, `~/.fnm/`, `~/.local/share/mise/`, `~/.oh-my-zsh/`, `~/.local/state/oh-my-zsh/` | the tool itself, run by an apply or by a person |
| `~/.claude/shell-snapshots/`, `~/.claude/session-env/`, `~/.claude/rm-guard/`, `~/.claude.json`, `~/.claude/.config.json` | Claude Code and its hooks only |

Of `~/.dotlocal` only the parts that run are listed, because sessions read the private halves of the
skills there.

`fleet-canonicals` adds three rules for each seat, for `.claude/settings.json`,
`.claude/settings.local.json` and `.mcp.json`. They hold in each repository that the seat writes or
starts in ([`fleet-sessions.md`](fleet-sessions.md#what-a-seat-can-reach-access)).

#### The apply ledger's folder

`~/.local/state/dotfiles` has the rules `Edit(~/.local/state/dotfiles)` and `Edit(~/.local/state/dotfiles/**)`.
The ledger in it, `apply.log`, names the commit of the last whole apply on the machine. The nightly run starts that
commit's suites outside every sandbox. A line changed there could pick another commit that the checkout holds.

- **What the rules bind.** The file tools, and commands in a sandbox. No grant of the base let a sandboxed
  command write there before, so for commands nothing changes.
- **What they don't bind.** A command outside a sandbox, on Linux and on macOS. The apply's hooks and the
  nightly run write there that way.
- **What a session doesn't keep.** `tests/apply-suites.py` copies each run's Nx profile and CPU seconds to
  `nx-profiles` in that folder. A sandbox refuses that write for a `check` or a
  `run` that a session starts. The script goes on without a word, and no copy is kept. The latest profile stays in the
  checkout's `.nx/`.
- **How to read it.** Use `apply-status`, or the Read tool for a log.

#### What stays open

The file tools can still write these, among others that nobody has found yet:

- **`~/.claude/skills/` and `~/.claude/agents/`.**
- **A denied name written in another case on a Mac**, such as `~/.ZSHENV`. The file system there ignores
  case by default, so it names the same file. Nobody has tried whether the rule refuses it. A real session
  needs a login, so the suites can't try it.
- **The three files above in a subfolder of a repository.** The seat rules name the repository's root and
  the launch directory.
- **A repository's files, for a session that is no seat.** It has only the rules of the shared settings.
- **A folder that is only on the `PATH` of a hook, or of a unit that sets none.** A test reads the commands
  and the `PATH` that the base's units and LaunchAgents set, not those. Find such a folder by hand.
- **Homebrew's folder `/opt/homebrew`, and `/usr/local/bin`, on a Mac.** Both lie outside the home folder.
  Where their owner can write them, the file tools can too. No rule covers either.
- **`.git/hooks` and `.git/config` of the repository a seat starts in, when no seat's record lists it.**
  Claude Code itself protects them for the folder a session starts in, for commands.
- **A linked worktree's own copies are not covered.** The rules name the checkout, so a file tool can still
  write the three files in a worktree of it, unless the seat starts there.
- **A record in which no seat declares `canonicalWrites` or `canonicalData` adds none of the seat rules.** A
  seat started from such a record has only the rules of the shared settings.

**Read these files with the Read tool.** An `Edit` rule can refuse a command that only reads, such as
`sed -n` on a file in `~/.local/bin`.

Claude Code adds each rule to the sandbox's `denyWrite`:

- For the paths under the home folder that changes nothing. They lie outside every write grant.
- In a repository, a sandboxed merge, checkout or rebase that has to replace one of the three files
  fails. `land` sees it first and refuses. Do such a merge from a terminal. This was so before the
  rules in the folder a session starts in, where Claude Code protects these names itself. Files that
  it left behind show the same for added directories.
- A command outside the sandbox, a hook and an MCP server are not bound.

### A session's own pre-commit hooks

`pre-commit` writes to its folder on most commits: a saved patch when a file has unstaged changes, a
lock, a new hook. So a sandboxed command gets a hook folder of its own: `~/.zshenv` sets
`PRE_COMMIT_HOME` to `~/.cache/pre-commit-sandbox` for it. Sessions can write that folder, so nothing
outside a sandbox may use it:

- `~/.zshenv` sets the variable only where Claude Code's marker for a sandboxed command,
  `SANDBOX_RUNTIME`, is set. Claude Code's documentation does not name the marker. On Linux, process
  1 must agree too: outside a sandbox it reads as the init system. On a Mac the marker is not yet
  confirmed. Without it, a session's commit fails there and no terminal is exposed.
- The settings' `env` block cannot hold it. Claude Code puts those values in its own environment, so
  hooks and MCP servers, which run outside the sandbox, would get them.

The folder starts empty, and installing a hook there needs hosts that a session may not reach
(`pypi.org`, `proxy.golang.org`, `nodejs.org` and others). `pre-commit-sandbox-sync` fills it instead,
from the installed hooks in `~/.cache/pre-commit`, with every path in a text file or a symlink
rewritten. It needs no network. The copy can be large, about 1.8 GB on one machine: it takes every
hook version installed there, and the tool removes none. Run it in a session:

- when a commit fails while pre-commit installs a hook;
- after a hook's version changed, once `pre-commit-rebuild` in a terminal has installed the new one.

### Rebuilding the hook folder

A person runs `pre-commit-rebuild PROJECT...` from a terminal, with every session closed. Use it once
after the deny arrives, because sessions could write the folder until then. Use it again when a
hook's version changes. A commit or `pre-commit install-hooks` would build the hook from caches that
sessions can write, and run programs from them outside every sandbox.

A build has three ways in for a program that a session wrote. The command closes each:

- **Caches.** The build reads virtualenv's (pip comes from it), Go's, npm's and mise's. Where it
  downloads, it reads uv's and pip's too. Each gets an empty folder under `~/.local/state/pre-commit-rebuild`, deleted at
  the end. `XDG_CACHE_HOME` alone would do on Linux for all but npm's. The command also sets each
  tool's own variable, for macOS.
- **Configuration above the hook folder.** pip asks `rustc` for its version, and rustup then reads a
  `rust-toolchain.toml` in any folder above the build, `~/.cache` among them. Such a file can name a
  program to run. mise and Go look for theirs in the same way. The command refuses while one is there.
- **The project's own `pre-commit`.** It sits in the project's environment, where a session may write.
  The command downloads its own copy with uv: the versions and hashes it holds, wheels only, checked
  before the old folder moves. A change of version makes that list again, as the comment above it says.

It trusts the project's `.pre-commit-config.yaml`, your own configuration files and the programs on
`PATH`, and refuses a `PATH` entry that a session may write, the live `allowWrite` folders among them.
A commit from a terminal still runs the project's own `pre-commit`.

A build gets no SOPS key path. It runs with `MISE_SOPS_STRICT=false`, so that a mise shim goes on where
mise's settings hold a file it can't decrypt. The command holds no hashes for what the hooks download,
and a Node or Go runtime gets no hash check at all.

## A domain's own grants

A private layer grants what only its own tools need in its settings fragment,
`~/.dotlocal/claude/settings-declared` ([`private-layer.md`](private-layer.md)). For the three grant
arrays the merge **joins** the base's rows and the fragment's list, base first, an entry both declare
kept once, and the join replaces the live array. So a fragment lists only its own grants, never the
base's, and a grant added by hand to the live file is reverted on the next apply: declare it instead.

## A grant for one seat

Several seats may share one repository, one at its root and others started in subdirectories. Claude
Code reads the root's `.claude/settings.local.json` in every one of them and saves every seat's "don't
ask again" approvals there, and a relative grant in it anchors at each seat's own starting directory.
So a grant one seat alone needs goes in **that seat's launch file**, the fleet record's
`canonicalLaunchSettings`, which `fleet-canonicals` passes with `--settings`: it applies to that seat
alone, and it still grants under an admin-required sandbox. A grant every seat needs goes in the
domain's fragment. Repository files keep their place for deny rules, and for grants on a machine
whose sandbox is not admin-required.

This rests on Claude Code's documentation. `seam-probe` suite `shared-repo-seats`, case
`nested-grants`, measures it on a machine, in a plain arm and an admin-required one; it starts Claude
Code sessions, so it runs from a plain terminal: `seam-probe verify shared-repo-seats nested-grants`
runs the red of each plant and then the case, and refuses if Claude Code updates between them. A cell
that fails with a `bwrap` "Can't open source" or "Can't find source path" is a placeholder race between
sessions, not a refusal, and reads INCONCLUSIVE. Until it has run on a machine, the rule there
is the documentation's. Running the probe as a machine check, and reading its verdicts, is
[`seam-probe.md`](seam-probe.md).

## A write grant over a live-data path

A project's `liveDataPaths` become a `denyRead` and a `denyWrite` in every session's settings. A folder
that a seat's launch also lists in `allowWrite` (a `canonicalData` path, a `canonicalWrites` repository, or
an `allowWrite` of its launch file) then has all three, and the sandbox leaves it readable, not closed.
So `fleet-canonicals` refuses to start a seat with such a folder, whether the folder equals the live-data
path or lies inside it, and names the seat, the folder and the path. The launch directory counts as a
write folder: the sandbox lets a session write it with no list entry, so a launch directory that equals a
live-data path or lies inside one is refused too, with or without `canonicalWrites` or `canonicalData`. Each
write folder and live-data path is compared twice, as written and with every symlink resolved
(`os.path.realpath`, which reads no file content); an overlap in either counts, and a path that does not
exist is compared as written only. On macOS, whose file system ignores case by default, a component also
matches one that differs from it only in case. So a folder `Data` is refused over a live-data path
`data`. Linux compares case exactly. The fold only adds matches. A glob entry in `allowWrite` is matched as text, component by component,
against the live-data path and its ancestors (`*`, `?`, `[...]` and `{a,b}` within a component, `**` across
components), never by expanding it on the disk. It is refused when it can match a live-data path or a path
inside one, and noted when it matches a folder that holds one. A trailing `/**` is read as the folder before
it, as the sandbox does on Linux, where no other wildcard works in a write list. A write folder that contains a
live-data path is not refused: the live-data path inside it is an empty mount, and `access` notes it. A
record that `fleet-decl --live-data-paths` cannot read refuses the launch. `fleet-decl --check` reports the
overlap of a record's own `canonicalData` and `canonicalWrites` paths as `[liveDataPaths-overlap]`. On macOS
it compares them without regard to case. It does not read a launch file's `allowWrite`, the launch directory
or a glob. `sandbox-grants check` and `overlay-doctor` do not compare the two lists, so those show at the
next start of the seat.

## Checking a machine

```sh
sandbox-grants check    # exit 0 nothing found in what it read, which is no proof there is nothing; 1 findings; 2 an input unreadable
sandbox-grants list --all
```

`check` prints one line per finding:

- `MISSING`: an in-session grant is not in `~/.claude/settings.json`. Apply the base.
- `NO DIR` (Linux): a granted directory does not exist, so its grant does nothing. Apply the base.
- `EXPOSED`: a row marked `keptOut = true` (a write path) is reached by a write entry in a settings
  source the check reads, or a key opens every path. The sources are the settings file
  (`~/.claude/settings.json`, or the `--settings` file, read as a copy of the user settings and named
  "the settings file" when it lies elsewhere) and each launch folder's repository files (below). One line for
  each path, naming every row that names it and every entry that reaches it; an entry reaches the path
  when it equals it, lies above it (`~/.local/state` over `~/.local/state/local-context-sync`) or lies
  inside it (a file, or `~/.local/state/local-context-sync/*`). The entries read are
  `sandbox.filesystem.allowWrite`, `permissions.allow` rules for a file tool (`Edit(...)`, `Write(...)`,
  `MultiEdit(...)`, `NotebookEdit(...)`, the list `fleet-canonicals` keeps as `FILE_TOOLS`) and
  `permissions.additionalDirectories`, all of which Claude Code uses as write roots. An in-session write
  row of the base's data that reaches a kept-out path is reported too, before the apply and after it,
  because a path cannot be both granted to sessions and kept out of them. A sandbox entry written relative
  is relative to the settings file's folder (`~/.claude` for the user settings); `~/` is home; `/x` and
  `//x` are absolute. A file-tool rule reads them differently: `//x` is absolute, and `/x` is relative to
  the settings file's folder. Claude Code's permissions page says that in the user settings `/x` is
  `~/.claude/x`. So the check reads it there, and clears or reports it like any `~/` rule. In a file
  passed with `--settings`, `/x` may be under that file's own folder.

  So a `--settings` file outside `~/.claude` is read against both folders: its file-tool `/x` rules, and its relative sandbox
  entries, for which the docs do not say which folder applies. A hit in any reading is reported, and a
  deny clears only where it clears in every reading. A sandbox entry with a leading `/` stays absolute.
  The line names the rule with each path it resolved to, such as
  `"Edit(/data/**)" (resolves to ~/x/seats/data/**, or ~/.claude/data/**)`. An empty `allowWrite` entry
  names no path and is skipped. A glob is matched component by component with `fleet-canonicals`' matcher
  (`*`, `?`, `[...]`, `{a,b}` within a component, `**` across components; a trailing `/**` is the folder
  before it, as on Linux), so `~/.local/state/claude-*` does not reach `~/.local/state/local-context-sync`
  and `~/.local/state/*` does. On macOS, whose file system ignores case by default, the matcher also
  matches a component that differs only in case. So `~/.LOCAL/state` reaches `~/.local/state/d` there.
  Linux compares case exactly. Whether a deny covers a path is compared by exact case, so on macOS a deny
  that differs from the path in case clears nothing. Both sides are compared as written and with symlinks resolved. A kept-out
  path and a write entry are also compared through the real path of their deepest existing parent. For a
  glob, that is the parent of its literal prefix. So a symlinked `~/.local/state` is followed before the folder under it
  exists. A glob with no `**` (once a trailing `/**` is dropped) is also expanded against the disk, one
  component at a time, and each match is followed to its real path. So `Edit(~/l*)` reaches a kept-out
  folder that a symlink `~/lnk` leads to. Only a match whose real path differs from it adds a form. The
  walk of each `{a,b}` alternative of a pattern lists at most 2000 names: every name in each folder it
  lists, matched or not. It lists no folder on a network mount (`fleet-canonicals`' `network_mounts`,
  read from the mount tables, never from the mounts). An alternative the walk stops on is too wide to
  expand. It counts as reaching every kept-out path under its literal prefix, no deny clears it, and its
  line says so. The tool loads the matcher from the `fleet-canonicals` file
  next to it (or on `PATH`), and does not copy it.

  **What clears a path, by the source of the hit.** A `sandbox.filesystem.denyWrite` entry clears the
  `allowWrite` hits only. The file tools (Edit, Write, MultiEdit, NotebookEdit) obey permission rules,
  not `denyWrite`. So a file-tool allow rule or an added directory still reaches the path. An
  `Edit(...)` deny rule in `permissions.deny` clears the hits from every source, because Claude Code
  also merges it into `denyWrite`. Only an `Edit(...)` deny clears: Claude Code applies an Edit rule to
  every tool that edits files. So a deny for `Write`, `MultiEdit` or `NotebookEdit` alone leaves the
  other tools open and clears nothing.

  An Edit deny is written as `Edit(//abs/path/**)` or `Edit(~/path)`. A deny's path must be literal,
  or literal with only a trailing `/**` (the same folder). On Linux no other wildcard works in
  `denyWrite`, so `~/.local/state/local-*` clears nothing.

  Against an `allowWrite` hit, a deny covers a kept-out path when the deny, as written or resolved, is at
  or above the path's real path, as the sandbox resolves it. So a deny written through a symlink's real
  path clears too. A deny over a name that a symlink inside it leads out of clears nothing, because a
  write through that name lands outside the deny.

  Against a file-tool hit (an allow rule or an added directory), an `Edit(...)` deny counts only as
  written. Claude Code's permissions page says a deny applies when either the requested or the resolved
  path matches, and an allow needs both. A write may be requested by either name of the path. So the
  kept-out path as written and its real path must each lie at or under a written deny: one deny, or one
  for each name. A deny of `Edit(~/lnk)`, where `~/lnk` leads to `~/real`, does not clear `Edit(~/**)`
  for a kept-out `~/real/data`. Denies of `Edit(~/lnk/data)` and `Edit(~/real/data)` together do. Nor does
  `Edit(~/real)` clear a rule that reaches `~/real/data` only through `~/lnk`, such as `Edit(~/lnk/**)`.
  By that page the deny matches such a write's resolved path, so counting a deny only as written
  over-reports.

  A deny clears a hit only from an entry equal to the deny or broader than it. An entry strictly inside
  the deny stays a hit: `denyWrite` of `~/.local/state` does not clear an `allowWrite` of
  `~/.local/state/local-context-sync`. This is the worst-case reading, and it is provisional. Claude Code's
  permissions page says an allow rule cannot carve an exception out of a deny rule. This check does not
  rely on that for writes: if Claude Code honors an allow inside a deny, the entry opens the path. To
  clear such a line, remove or narrow the entry.

  The entry must lie at or above the deny both as written and resolved. Under a deny of `~/a/b/up`,
  where `~/a/b/up` is a symlink to `~/a`, the entry `~/a/b` stays a hit.

  A glob is cleared only when no match of it that reaches the kept-out path lies strictly inside the
  deny. Each `{a,b}` alternative that reaches the path is judged alone. Under a deny of `~/.local/state/d`:

  - `~/.local/state/**` clears. A trailing `/**` grants the folder before it, which is above the deny.
  - `~/.local/state/*` clears. Its only match that reaches a path under the deny is the deny itself.
  - `~/.local/state/**/*`, `~/.local/state/**/d*` and `~/.local/state/d/*` stay hits. Each can match a
    path inside `~/.local/state/d`.
  - `~/.local/state/{d,d/data}` stays a hit for a kept-out `~/.local/state/d/data`, because its
    alternative `d/data` lies inside the deny.

  **Unresolved forms.** These cannot be resolved here:

  - a file-tool rule written bare or with `./`, and a relative added directory (both depend on the
    working directory);
  - a bare `Edit` or `Write` (every path);
  - an `Edit(~user/x)` or sandbox entry naming another user's home;
  - an entry that is not a string;
  - an entry that holds a NUL character, which names no path.

  Each is reported as its own `EXPOSED` line, naming the rule, the settings file it lives in and the reason. None is passed as
  safe. The check does not resolve these forms yet. It treats each as unplaced, so no deny clears it.

  A bare rule is the exception. It allows every path, so it is broader than any deny, and an `Edit(...)`
  deny over every kept-out path drops it. The remedy the line prints fits its case:

  - a bare rule: narrow it to a `~/` or `//` path, remove it, or add that `Edit(...)` deny;
  - an entry that is not a string: remove it, or replace it with a path string;
  - any other form: write it as a `~/` or `//` path, or as `/x` for a path under `~/.claude`.

  **Keys that open every path.** When a `keptOut` row exists, each of these in a source read is its own
  `EXPOSED` line, whatever else clears: `sandbox.filesystem.default` set to `"allow"`, and
  `permissions.defaultMode` set to `"bypassPermissions"`. `sandbox.filesystem.disabled` true is one line
  that names every source read that sets it: the settings file, a managed file and a launch folder's
  repository file. A quoted `"true"` counts in each. While it is set, every kept-out path counts as reached.

  **Sandbox off.** `sandbox.enabled` is read from the managed settings first, the same files that decide
  admin-required. Of these, the last that sets a boolean is the one read. A quoted `"true"` or `"false"`
  counts as that boolean, as Claude Code reads it. Only these lower-case spellings count, since Claude
  Code's page names no other. Any other managed value is ignored.

  Managed `false` gives an `EXPOSED` line naming that file. Managed `true` gives no line only when the
  settings file says `true` too. Otherwise it is a line naming the managed file, because the check cannot see
  every managed source. Under Claude Code's default `managedSourcesBehavior`, `"first-wins"`,
  server-managed settings and a macOS profile outrank the managed files. If either holds any policy key,
  Claude Code sets the files aside, and the user settings decide unless that source sets the key. The line
  says that the check cannot see those two sources.

  With no managed boolean, the settings file decides. `false` is a line. A missing value is a line too,
  because Claude Code's default is off. So is a value that is set but not a boolean, such as `"false"`,
  and the line says it is set. The remedy is to set the key to `true`, not to remove it.

  **Launch folders.** A repository settings file outranks the user settings. So for each seat with a
  `canonicalLaunchDir` in the fleet record, the check reads that folder's `.claude/settings.json` and
  `.claude/settings.local.json`. The folder is relative to `$FLEET_ROOT`, else `~/Devel`, as
  `fleet-canonicals` reads it. The check reads the same two files in three more places:

  - the repository root above the folder, the project's `path` in the record;
  - each Git root above the folder: every folder that holds a `.git` entry, the home folder left out above the
    nearest, so that an entry planted below a root does not hide it;
  - the main checkout, where such a `.git` is a file naming a linked worktree.

  Claude Code's settings page says a session started in a subfolder reads the root's
  `settings.local.json`, and a session in a worktree reads the main checkout's. The check reads both files
  in each place, an over-report.

  Each of these files is a source like the settings file. Every entry and key above is read in it. A
  rule's `/x` and a relative sandbox entry are read against three anchors: the launch folder, the file's
  `.claude` folder and its parent. The settings page anchors them at the session's primary working
  directory, the launch folder, and the other two keep the earlier readings. A line names the file and
  the seat as the place to fix. The file's
  own denies clear its hits, and so do the settings file's denies that hold in every reading. Its denies
  never clear the settings file's hits, which reach every session. Under an admin-required sandbox a
  repository file's sandbox entries and added directories are ignored, but this check still reports them
  (an over-report).

  A `sandbox.enabled` that is present and not `true` is an `EXPOSED` line naming the file and the seat:
  `false`, a quoted `"true"`, or any other value. The line says whether the managed settings make that
  file inert. A managed `true` outranks it, but this check cannot see server-managed settings or a macOS
  profile, so the line stays. Claude Code's sandbox-admin-config page, section "Limit how a repository
  can loosen Bash sandboxing", sets aside a repository's `sandbox.enabled` false under an admin-required
  sandbox only where the managed settings also set `sandbox.enabled` to `true`.

  When the kept-out check reads a source, each of these is a line on stderr naming it:

  - a file that exists and cannot be read, or whose JSON is not an object;
  - a named pipe, device or socket;
  - a `.git` entry that cannot be read;
  - a failed `fleet-decl` call, or a fleet record with no `fleet-decl` on `PATH`.

  A key of the wrong type, such as an `allowWrite` that is a string, stops the reading of that file only.
  The rest is still read and printed, and the exit status is 2.

  Two cases leave the run clean. A sandbox placeholder reads as no file, with a note. The exit status is
  0, or 1 with findings. The INERT reading of a declared file that no launch folder holds passes over a
  dangling link and a file holding `[1]`: exit 0, with empty stderr. `--no-repos`, or no
  fleet record, skips these files with a note.

  **Limits.** The check reports too much rather than too little, except in these ways:

  - A symlink inside a granted folder that leads into or above a kept-out path. With `Edit(~/**)` and a
    deny of `Edit(~/kept)`, the hit on a kept-out `~/kept/sub` is cleared. A write to `~/lnk/sub`, where
    `~/lnk` leads to `~/kept`, still reaches it.
  - A symlink matched by a glob with `**` (other than a trailing `/**`), which is not expanded against
    the disk.
  - `sandbox.excludedCommands`: a command run outside the sandbox can write any path.
  - The session's working directory and `--add-dir`, each a write root.
  - A Git root found only through `GIT_DIR` or `GIT_WORK_TREE`. The check finds a Git root by its `.git`
    entry, walking up from the launch folder's real path; it ignores `GIT_CEILING_DIRECTORIES` and a file
    system boundary.
  - Four classes known and not fixed. A malformed repository file in the INERT reading: a dangling link and a
    file holding `[1]` each exit 0, an `allowWrite` that is a number stops the run with a `TypeError`, and one
    that is a string is read one character at a time. A parent key of the wrong type (`"sandbox": "x"`) is
    read as absent with no line, and a key of the wrong type hides every other grant of its source. A deny
    through a symlink is compared as written for a file-tool hit and as written and resolved for an
    `allowWrite` hit; the example above does not square with that, so a hit cleared through a link is
    unverified. A seat launched in a subfolder of a linked worktree has the main checkout's file read against
    the launch folder, with no check that Claude Code anchors it there; a worktree of a bare repository (a
    `commondir` that is not `<main>/.git`) has no main checkout to read.

  **Fixing a line.** A hit from `allowWrite` or an added directory in the user settings: change it where the settings are made,
  the domain's settings fragment or the base's data file, because the apply overwrites the arrays it
  declares in `~/.claude/settings.json`. A `permissions.allow` rule: a person also
  deletes it from the live file, in a terminal (and
  from the fragment's `ensureAllow` if it is listed), because the apply only appends to
  `permissions.allow` and never removes a rule. In another `--settings` file, the line says to change that
  file itself, which the apply does not write. In a repository file, it says to change the entry where that
  file is made. An in-session row of the base's data: change the row in
  `home/.chezmoidata/sandbox-grants.toml`.

  What the check reads, exactly: the settings file, the managed admin-required keys,
  `sandbox.enabled` and `sandbox.filesystem.disabled`, the repository files of each launch folder and of
  the places above it named under Launch folders, each seat's composed launch settings, and the base's own rows. What it does not read: `sandbox.excludedCommands` and `sandbox.allowUnsandboxedCommands` in the
  settings file (a command run outside the sandbox can write any path the user can), the session's working
  directory (a write root of every session), managed settings beyond those keys, any other repository
  settings file's write entries (except for `INERT`), `--add-dir`, a
  symlink named under Limits, and any other source of a write root. A clean result speaks
  for what is read only; a note under `check` repeats this. For the git part it shows only that nothing was found. `overlay-doctor` counts an `EXPOSED` line with the others. `list --all` marks a `keptOut` row. When `fleet-canonicals`
  is missing or does not load, the other lines still print, then a line on stderr says the kept-out check
  could not run, and the exit status is 2.
- `EXPOSED`, git hooks and config: a write entry reaches one of these in another repository:

  - `.git/hooks`;
  - `.git/config`;
  - a `.git/commondir` or a worktree record's `commondir` (below): Git takes its config and hooks from the folder
    that the file names;
  - `.git/config.worktree`, where `extensions.worktreeConfig` is on;
  - the folder that `core.hooksPath` names.

  **This part is a list of what the check found, and no proof that there is nothing else.** It copies Git's
  rules, and a session can change what it reads. Every run of `check` that gives a result says so on a `GIT PART` line, with findings
  or without, and `overlay-doctor` says so on its Tier G line. See **Known gaps** below.

  A hook, or a command named in the config, runs for whoever next runs git there, outside any sandbox.
  Claude Code protects `.git/hooks` and `.git/config` only in the repository a session started in.

  It applies to every write entry of every source above, with or without a `keptOut` row, and clears by the
  same deny rules. A grant with each of them denied has no line of its own. Any the check finds left out is
  reported. There is one line
  for each entry, with the count of repositories and, if its path is short, one of them. `check --all` prints
  one line for each entry and repository, with what it reaches and the `Edit(...)` deny that would close it.
  An entry inside the hooks folder has no such deny, so the line says to narrow it.

  **The `commondir` file.** A write of `.git/commondir` can point Git at another folder's hooks and config.
  A file that exists is unusual and a sign of trouble. A linked worktree's record has one too
  (`.git/worktrees/<name>/commondir`), and the check reads it whether or not a grant reaches that worktree's
  checkout. Each is read one way: a plain file only, no link followed, 4096 bytes at most, and only the line ends
  stripped, as Git strips them.

  - A record that names the repository above it, as Git writes it, is no finding.
  - A file that names its own Git directory (a dot, or a path to it with no `..` after a name) is `EXPOSED`, on a
    line of its own, until a deny covers it.
  - Any other one is `EXPOSED` whatever is denied, one line for each. So is one that is not a plain
    file or cannot be read. The line says where the file points. Run no Git command in that checkout, and have a
    person look at the file.
  - All of this holds for a session's own repository too, where the check finds it.

  A grant that names only `commondir` files, a record's included, reaches them, no `HEAD` beside them and no other
  target of the repository. A grant of a whole record folder reaches its `HEAD`, so it is a wider grant. It is `EXPOSED` unless a deny covers them, whether the files are there or not: remove the grant.

  Where a repository's file is missing, or a record names its repository, and a wider grant reaches it, the route
  is not closed yet. Don't deny a `.git/commondir` that does not exist: the sandbox holds a deny of a missing path
  with an empty file, and Git fails on an empty `commondir`. So such a file that no deny clears is in no `EXPOSED`
  line:

  - each run prints one `OPEN` line in all, with the count of repositories and the reason;
  - the count holds the sessions' own repositories that the check finds. It misses some, as **Known gaps** says. A
    session may be able to write one's `commondir`; nobody has shown that it can create the file there;
  - `check --all` lists the repositories under it;
  - the line changes no exit status;
  - no summary beside it calls the result clean, in `check` or in `overlay-doctor`.

  Once the route is closed, each repository is a finding again. `fleet-canonicals` denies only the hooks and
  config of a repository that a seat writes, so each such repository is in the count.

  The tool
  adds no deny and removes no grant. The label and exit status are those of the kept-out finding, so
  `overlay-doctor` counts these too.

  **Another repository.** For a seat's composed settings and a repository settings file, the repository of the
  launch folder is the session's own. In a linked worktree that is the main repository's Git directory. It is
  left out only when every seat that reads the source shares it. The nearest `.git` at or above the launch folder
  decides. It exempts where it is a Git directory with a `HEAD`, or a file or link whose target lies in that folder
  or names it back (a worktree's `gitdir` file, a submodule's `core.worktree`). Any other is reported; **Known gaps** below says what this does not stop. The user settings reach sessions started
  anywhere, so for them every repository is another.

  **Repositories found.** At or above the literal start of the entry, and up to four folders below it:

  - every folder or file named `.git`, whatever is in it, a link that leads nowhere included;
  - every folder that looks like a bare repository: a `HEAD`, whatever it is, beside `objects` and `refs` folders
    or a `commondir`;
  - the folder a `.git` file names, the repository above a worktree's record and the folder a `commondir` names;
  - the folders under a Git directory's `modules/`, which get the four anew.

  Each project the fleet record names counts at any depth. Nothing found ends the search below it.

  What the check cannot read is a finding (`EXPOSED`, cleared by no deny): a `.git` entry, a config or a
  `worktrees/` folder that cannot be read, a folder under a grant that cannot be listed, and a search cut off after
  2000000 names, which names the folder it started in. The line says what clears it: make the thing readable, remove
  or narrow the grant, or name the folder in `~/.dotlocal/sandbox-grants/skip`.

  A folder that belongs to another user, and that yours cannot enter, is a `NOT LISTED` line instead. No session
  that runs as you can write in it, so it is no finding and changes no exit status. The summary beside it is not
  clean, in `check` or in `overlay-doctor`. The same two things clear it: narrow the grant, or name the folder.

  The search follows no symlink below the folder it starts at, and lists no network mount.

  **Known gaps** of the git part. The list is not complete:

  - a session can plant a `.git` in its launch folder, or a `gitdir` file, so that another repository counts as
    its own;
  - a folder whose mode hides what is in it, and a grant that is itself a link into a Git folder;
  - a seat's own repository, where the seat has no settings source, or its launch folder holds a planted `.git`;
  - a `core.hooksPath` folder outside its repository, reached by a grant that does not itself lead to that
    repository (one repository is enough), and a config that starts with a byte-order mark;
  - a repository deeper than the search goes that neither the record names nor a `.git` file leads to, one a
    symlink in a granted folder leads to, a network mount, and the submodules below such a depth;
  - a grant that names `HEAD` beside `commondir` is counted in the `OPEN` line, not reported as naming only that
    file;
  - a `core.hooksPath` set outside the repository's own config (the user's Git configuration, or an include), a
    `.git` file that a grant lets a session rewrite, and the `config.worktree` of a linked worktree;
  - a session that renames a whole `.git` folder and puts another in its place. That route is not measured.

  **What is printed.** Every character that is not printable, in anything read from a file or a file name, is
  written as an escape, newlines and bytes that are not UTF-8 included, so a line is always one line.

- **Composed launch settings.** For each seat with a `canonicalLaunchSettings`, the check calls
  `fleet-canonicals`' `compose_settings` and reads the result: the launch file, the record's reach and the
  request queue's grants. Every rule above applies to it, and a line names "the composed launch settings of
  seat X" and the launch file, or says that the launcher added the entry. A rule's `/x` and a relative sandbox
  entry are read against the launch folder and `~/.claude`. A seat whose settings cannot be composed is a line
  on stderr, and the run exits 2.

  A seat with no `canonicalLaunchSettings` is not composed, and one note line
  names each such seat as not checked. `--no-repos` composes nothing and names no seat.

- `INERT`: the sandbox is admin-required and a repository settings file the fleet record declares
  (`claudeLocalSettings`, `claudeDirSettings`) holds a grant, which Claude Code ignores. Move it to the
  fragment (every seat) or the seat's launch file (one seat).

`sh setup/overlay-doctor` runs it as an advisory tier and prints the count.

### Folders the check does not open

The domain lists folders in `~/.dotlocal/sandbox-grants/skip`
([format](private-layer.md#folders-sandbox-grants-check-does-not-open-dotlocalsandbox-grantsskip)).
`check` opens, lists and stats nothing in them. That holds for each way into one:

- the folder's own path, or a grant above it or inside it;
- a symlink that leads into it;
- a `.git` file or a setting that names a place in it;
- the folder's real path, where the folder or a parent of it is a link.

To tell a link, the check reads the folder's own name without following it. A listed folder that does not
exist says so on its line, so that a mistyped name shows. It changes no exit status.

A managed settings file that lies in a listed folder, or is a link into one, is exit 2.

Each folder is a `NOT CHECKED` line on every run, before the other lines. It is no finding and changes
no exit status. The clean summary counts the folders not checked. Each git line of a grant
that reaches one names it, because its count of repositories may be short. `overlay-doctor` adds the
count of folders to its Tier G line.

A listed folder changes what other lines can show:

- A repository settings file in a listed folder reads as absent.
- A repository settings file that is a link into one is a line on stderr, and the run exits 2.
- A seat's composed launch settings can omit a grant. The launcher makes some grants only for a folder
  it finds. It does not find one that is listed or lies in a listed one.
- No `NO DIR` line is printed for a row in one.

Limits: a bind mount of a listed folder elsewhere is not told apart. `fleet-decl`, which the check
starts to read the fleet record, is not held by the list.

A seat whose own composed launch settings set `sandbox.allowUnsandboxedCommands` to `false` is
admin-required too, unless the managed settings set it `true`. Then each grant in a declared repository file
in its launch folder, or above it, is an `INERT` line naming the seat.

`claude-project-settings apply`, which writes those repository files, says the same at the moment it
writes them: on an admin-required machine it warns on stderr, one line per file whose declaration
holds an `allowWrite` or `excludedCommands` entry, then one line naming the managed setting and where
the grants belong. It still writes the file and its exit status is unchanged, because the same
declaration grants on every machine whose sandbox is not admin-required. Both tools read the managed
settings by the same rule, and a suite holds them to the same answer.

## After a Claude Code upgrade

Refresh every seat (`fleet-canonicals refresh <name>`). A running seat keeps the build it started on,
and builds differ in what their sandbox allows, so seats on mixed builds apply different rules: one
seat's command succeeds where another's is refused. `fleet-canonicals status` flags
`VERSION-DIFFERS` for a seat not on the installed build.
