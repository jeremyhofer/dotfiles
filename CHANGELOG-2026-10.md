# Changelog archive: 2026-10

## 2026-10-31

### The status line shows the 7-day window when the plan has no 5-hour one; plugins from a directory marketplace

- **The usage segment renders whichever rolling windows the payload carries.** On a plan whose only
  limit is the 7-day window it showed nothing; it now shows the 7-day window, with its reset as a
  weekday and time. The reload band shows the cached context depth in tokens (for example `260k`)
  when there is no 5-hour window to express it as a share of.
- **`install-claude-plugins` adds a directory-source marketplace**: a layer that pins a plugin whose
  own repository has no catalog may deploy a catalog of its own (a directory holding
  `.claude-plugin/marketplace.json`) and declare it by path. A path with no catalog fails without
  adding anything.

## 2026-10-29

### Python tools run on Python 3.9 again; `gitleaks` and `codespell` are REQUIRED (ACTION on a Mac: `brew bundle`)

- **`us-spelling-lint`, `comment-lint` and `doc-lint` crashed on Python 3.9**, the `python3` that
  macOS's command-line tools ship, at load (`TypeError: unsupported operand type(s) for |`): their
  annotations used the `X | None` form, which 3.9 evaluates. `us-spelling-lint` runs from a
  configured hook on every commit (2026-10-23 below), so in any context where 3.9 is the first
  `python3` on PATH (a GUI git client, an IDE, a launchd job) every commit in every repository was
  refused. Each now carries `from __future__ import annotations`, and their suites pass under 3.9.
  `overlay-doctor --machine` now reports which `python3` is first on PATH and its version.
- **`gitleaks` and `codespell` carry the Brewfile's `REQUIRED` marker.** Both are called by hooks that
  run on every commit and refuse when the tool is missing, which is what the marker means, so a Mac
  without them now has `chezmoi apply` refuse up front, naming `brew bundle`, instead of every commit
  refusing later. **ACTION on a Mac:** `brew bundle --file "$(chezmoi source-path)/Brewfile"` before
  applying. `overlay-doctor --machine` now lists `codespell` among the tools it assesses.
- **The `machine-snapshot` LaunchAgent (2026-10-17) is opt-in on the work domain.** It samples every
  process every 15 seconds, which on an employer's machine is the employer's call, and a refused
  `launchctl` there would fail the apply. With `domain = "work"` neither the agent nor its loader is
  deployed unless the machine's generated config has `machineSnapshot = true` in `[data]` (never
  prompted; `chezmoi init` keeps it, like `skipSkills`). Personal machines are unchanged.
- **`overlay-doctor`'s directory-conflict report names the fix**, and skill `dotfiles-update` now
  runs the full doctor BEFORE applying as well as after. A directory both layers manage with
  different attributes (the base's `private_dot_local` against an overlay's `dot_local`, say) makes
  chezmoi ask to overwrite it on every apply, as each instance resets the mode the other set. The
  report now gives both source entries and the overlay-side `git mv` that makes them agree.
- **`overlay-doctor` counts the directories an external implies (ACTION if an overlay has externals
  under a directory the base declares private).** An external makes chezmoi create every parent of
  its target, with plain attributes unless that instance's source declares the directory. An
  overlay cloning into `~/.local/share/<name>` therefore made `~/.local` 0755 against the base's
  `private_dot_local` (0700), and chezmoi asked to overwrite `~/.local` on every apply, though
  neither source tree showed a conflict. The doctor now reads each tree's `.chezmoiexternal.toml`
  (and `.toml.tmpl`) and reports such a directory with its fix: declare it in the overlay as the base
  does, `private_dot_local/.keep`. YAML and JSON externals files are not read.
- The first version of that change (`23e96bb`) did not parse under bash, so on a Mac, where `sh` is
  bash, `overlay-doctor` stopped at once with an "unexpected EOF while looking for matching" quote
  error. Fixed, and a
  new test parses every shell script in the repository under both `bash` and `sh`.
- **`overlay-doctor` honors a `.chezmoiroot`.** An overlay whose repository moves its source root into
  a subdirectory was read from the repository root, so every entry mapped to the wrong target and no
  co-owned directory or file could be found. The doctor now follows the file and says so on its
  first line.
- **`claude-trust-check` reads the manifest in three calls instead of two per project**
  (`fleet-decl --values <key>`, new), and `overlay-doctor` skips its Tier W trust report on the work
  domain unless `OVERLAY_DOCTOR_TRUST=1`. On a manifest of hundreds of repositories the per-project
  reads took minutes, and there most repositories never host a background session.
- **The `machine-snapshot` LaunchAgent is now `local.dotfiles.machine-snapshot`**, a label tied to no
  person. On a Mac that ran it under its old label, the next apply removes the old plist
  (`.chezmoiremove`) and the loader boots the old agent out before loading the new one, so only one
  sampler runs. Check with `launchctl list | grep machine-snapshot`: one line, the new label.
- `hook-doctor` switches the spelling hooks off during its leak-guard probes, as it already did the
  repository gates: a spelling refusal of its clean input used to read as `BLOCKED`, a broken guard.
- **ACTION for a private layer, if anything outside the layers adds Claude Code hooks:** for every hook
  event the base or a layer's settings fragment declares (the base now declares `PreToolUse` and
  `SubagentStart`, since 2026-10-10), the joined list REPLACES that event's list in
  `~/.claude/settings.json` on apply. A hook present only in the live file for those events, added by
  hand or by other tooling, is removed. Declare every such hook in the layer's fragment.
  `docs/reference/private-layer.md` now describes the join.
- Documentation corrected for adopting a work or other second-domain machine: the configured-hooks
  table in `docs/reference/architecture.md` lists the spelling hooks; `docs/reference/private-layer.md`
  lists `sandbox.excludedCommands` among the keys `claude-project-settings` accepts and three more
  checks; `docs/reference/standard-clone-changeover.md` addresses machines with a private layer, the
  global ignore file the base does point git at, the `fleet-repo` support that landed 2026-10-10,
  and a container still in the `.bare` shape (no rename needed first).

## 2026-10-25

### A private layer can set tmux options in `~/.dotlocal/tmux.conf`

`~/.tmux.conf` now runs `source-file -q ~/.dotlocal/tmux.conf` after the base's own settings and
before TPM loads the plugins, so a layer's file overrides the base's values, plugin options
included. With no such file nothing changes (`-q`). Optional; the example is in
`docs/reference/private-layer.md`, "tmux". Linux and macOS alike.

## 2026-10-23

### New commit gate: `us-spelling-lint` refuses new British spellings (ACTION: install `codespell`; decide where it applies)

Two configured git hooks in `~/.gitconfig`, `us-spelling-pre-commit` and `us-spelling-commit-msg`,
run `us-spelling-lint --hook ...`. They refuse a commit that ADDS a British spelling to a staged
markdown line, or to the commit message; existing text is never judged. They act only in a
repository the fleet manifest lists and does not tag `upstream`; with no manifest they pass, and a
manifest that exists but cannot be read makes them refuse. Like every configured hook they need git
2.54+, and an older git skips them silently.

- **ACTION:** the engine is `codespell` (in the Brewfile, `REQUIRED` from 2026-10-29). While it is
  missing, the gate refuses every commit in a listed repository (exit 2). `command -v codespell` is
  the quick test; `us-spelling-lint --all` audits a repository's existing text.
- **ACTION, decide per domain:** a listed repository whose spelling is not yours to change (a
  client's, a third party's, an employer's with its own style) gets the gate too. Tag it `upstream` in
  the manifest, or switch the hooks off in the layer's git config: `hook.us-spelling-pre-commit.enabled
  false` and `hook.us-spelling-commit-msg.enabled false` (`docs/reference/architecture.md`, "Switching
  a hook off").
- A per-repository `.us-spelling-lint` file configures it (`exclude:`, `include:`, `allow:`), and a
  trailing `codespell:ignore <word>` comment exempts one word. Skill `spellcheck-standard` has the
  split between this check and a project's own spellchecker.

## 2026-10-17

### `machine-snapshot` runs on macOS too, from a LaunchAgent

A Mac now records what is loading it every 15 seconds, as the Linux machines do from their systemd
timer: `~/Library/LaunchAgents/com.jeremyhofer.machine-snapshot.plist`, loaded by a `run_onchange`
script on apply, with the same `now`, `since MINUTES` and `between START END` (which also takes
`@EPOCH` seconds now). It reads libproc instead of /proc, records the memory and thermal pressure
levels and swap instead of /proc/pressure, sees only its own user's processes (macOS hides other
users' entirely; their load shows only in the load average), and files load
under the CI bridge's worker and podman's VM as well as Claude sessions. It runs
`/usr/bin/python3`, so the Command Line Tools must be installed (they already are wherever Homebrew
is); the load step needs the user logged in graphically, and fails the apply where nobody is.

## 2026-10-12

### Commit gates judge what is staged, not the working tree (silently different; ACTION if a layer installed a test gate)

`run-repo-gates` now runs a repository's tracked `.githooks/pre-commit` through the new
`git-staged-run`, which sets unstaged edits to tracked files aside for the gate's run and puts them
back afterwards. Before, a gate read the disk while the commit was made from the index, so it could
pass or refuse on code the commit did not contain. Untracked files stay visible; during a merge the
gate runs on the working tree; if the edits cannot be put back, both patches are kept in `$TMPDIR`
and named. A gate refuses to run when `git-staged-run` is not on PATH, so apply the base first. An
unstaged fix no longer changes a gate's verdict: stage it.

- The base's own source-tree gate is now written by `install-test-gate`, which judges the staged tree
  the same way.
- **ACTION, only if a private layer installed a test gate with `install-test-gate`:** the layer's
  trigger hashes its `tests/run-all.sh`, not the tool, so the installed `.git/hooks/pre-commit` keeps
  judging the working tree until `install-test-gate` is run again. Re-run the command the layer's
  `run_onchange_install-test-gate.sh.tmpl` runs (`overlay-skeleton/opt-in/`).

### `claude-project-settings`: per-project Claude Code settings declared in the manifest (opt-in)

A project's `.claude/settings.local.json` can be declared instead of hand-edited on each machine:
`claudeLocalSettings: claude/projects/<project>.json` in its manifest entry names a JSON file under
`~/.dotlocal`. `claude-project-settings apply` validates and merges each one (declared keys win, an
array replaces the live one, other live keys are kept), `check` reports drift, and `validate` holds
a file to closed rules: only `sandbox.filesystem.allowWrite` and `sandbox.excludedCommands`, never
`permissions`. Nothing happens unless a manifest declares the key, and `fleet-decl --check` accepts
it (from 2026-10-25). **ACTION when adopting:** copy
`overlay-skeleton/opt-in/run_onchange_after_apply-project-claude-settings.sh.tmpl.example` into the
layer without `.example`; `overlay-doctor` requires that trigger whenever the manifest declares the
key. A sandboxed session cannot run `apply`. Reference: `docs/reference/private-layer.md`.

### `fleet-repo clone` runs an optional `~/.dotlocal/hooks/post-clone`

At the end of every `fleet-repo clone <project>`, fresh or reconciling, an executable
`~/.dotlocal/hooks/post-clone` is called with the repository's path and the project name, so a layer
can finish a clone with what only it knows (remotes, say). Unlike `post-worktree-create` it is not
advisory: a failing hook makes `fleet-repo` exit 1, the clone left in place, and it runs on every
re-run, so it must be idempotent. `clone --url` does not run it. No hook, no change.

## 2026-10-10

### Standard clones are the fleet layout; `fleet-repo` learns them (ACTION, per repository)

A repository is now an ordinary clone with worktrees nested at `<repo>/.worktrees/<name>`. A manifest
entry is a standard clone unless it declares a container (`container:`, a `clone:` running
`fleet-repo` or `git-clone-worktree`, or `worktrunk: layout: bare`); `fleet-decl --layout <project>`
answers which. `fleet-repo clone`, `update` and `check` handle standard entries and refuse a container
found where a standard clone is declared; containers keep today's behaviour, so **a machine whose
manifest still declares containers sees no change**. Changing a repository over is a fresh clone with
the old directory kept: `docs/reference/standard-clone-changeover.md`. **ACTION, when you change a
repository over:** list `.worktrees/` in its own `.gitignore` before creating any worktree (Nx and
other tree-walkers break on un-ignored nested copies), and never run `mani sync -w` on it (it removes
undeclared worktrees).

### New Claude Code hooks, and hook lists now merge across layers (ACTION if your layer declares hooks)

`claude-worktree-hook` is wired from the base's settings merge: it refuses a session's raw
`git worktree add`/`move` (warns on `remove`), refuses `EnterWorktree` wherever the effective
`worktree.bgIsolation` is `"none"`, and warns when a subagent starts while the checkout has commits
not on its upstream. **Hook event lists from the base and the private fragment are now joined**, where
before the fragment's list replaced the base's; check that your fragment's hooks still appear once.
The base no longer declares `worktree.baseRef` (Claude Code's default, `"fresh"`, applies; a live
file keeps whatever it already has).

### `wt-fetch-base`: new worktrees start from a fresh fetch (opt-in)

Two worktrunk hooks make worktree creation fetch the base branch from `origin` (then each
`fetch-base.fallback` remote) and refuse when none answers. Off until `git config fetch-base.enabled
true` at some scope; the base does not enable it.

## 2026-10-09

### `mani` finds `~/Devel/mani.yaml` from any directory

`~/.zshenv` now exports `MANI_CONFIG=~/Devel/mani.yaml` when that file exists (a value already set
is kept). mani reads it only when no `mani.yaml` is found at or above the current directory, so a
repository with its own manifest is unaffected. Nothing to do beyond applying; open a new shell.

### Skill `fleet-manifest` is retired

Everything it said is now in `docs/reference/fleet-manifest.md`, including the add-a-repository
procedure and its one-project proof (a new section). The mistakes it warned about are refused or
reported by the tools themselves: `fleet-repo` refuses a populated non-container parent and warns
on a wrong default branch, and `fleet-repo check` reports `plain-clone`, `worktrunk-missing` and
`old-layout`. Its predecessor `working-across-repos` was retired on the same grounds, after a test.
Applying removes the deployed directory (`.chezmoiremove`). If `skipSkills` lists it, that entry is
now inert and can go.

### A bare container's repository is named `.git`; worktrunk's default path follows the shape

**Why.** Claude Code's sandbox lets a linked worktree write its repository's shared git directory
(commits, ref updates) only when that directory is named `.git`. A container whose bare repository
is `.bare` therefore needed its whole root granted writable in sandbox settings, which also opens the
repository's `config` and `hooks/` to every sandboxed session. Naming the bare repository `.git`
makes the built-in rule apply, and the sandbox leaves `config` and `hooks/` read-only.

**What changed.**

- **`fleet-repo clone` builds the new shape:** `<container>/.git/` is the bare repository, with no
  pointer file. Every verb still accepts an old `.bare` container, so updating the base converts
  nothing and breaks nothing.
- **`fleet-repo check` reports an old container as `old-layout`** and prints the three conversion
  commands. There is no conversion verb.
- **`base.toml`'s default `worktree-path` is shape-aware:** a bare repository named `.git` gets
  sibling worktrees, anything else nests under `.worktrees/`. An undeclared bare container no longer
  gets worktrees inside its own git directory. `worktrunk.layout` stays valid.
- **`hook-doctor` and `claude-context-probe`** recognise both shapes; the probe's container fixture
  is now the new one.
- **`claude-trust-check` is new, and `overlay-doctor` reports untrusted directories (Tier W,
  advisory).** Claude Code refuses `claude --bg` in a directory whose workspace trust nobody has
  accepted; the tool reads Claude Code's state (never writes it) and lists the manifest's
  directories still waiting, grouped by repository, with the command to accept each.
- **`claudeTrust: false` on a manifest project** leaves it out of `claude-trust-check` (and so out of overlay-doctor's list), for a repository no agent session should run in. The summary names every opted-out project.
- **Skill `working-in-worktrees`:** a sandboxed session creates a worktree with the EnterWorktree
  tool by name; `wt switch --create` remains the route for a person or an unsandboxed script. A
  session writes the worktree it is in plus the shared `.git`, so it lands from the default
  branch's worktree after ExitWorktree.

**ACTION, in this order.**

1. **Update the base on every machine first** (pull, `chezmoi apply`). The tools accept both shapes,
   so nothing needs converting yet.
2. **Convert each container,** with nothing running in it (no session, editor or git process;
   every worktree is broken between the second and third command):

   ```sh
   rm <container>/.git
   mv <container>/.bare <container>/.git
   git -C <container>/.git worktree repair
   ```

   `fleet-repo check` prints these with the path filled in. The procedure is in
   `docs/reference/repository-layouts.md`, "Converting a `.bare` container from the old shape".
3. **Move the container's Claude Code memory store** from the project key ending in `--bare`
   (under `~/.claude/projects/`) to the same key without the suffix. Claude Code will ask for
   workspace trust again after converting a container (the trust key changes from
   `<container>/.bare` to `<container>`); accept it. `claude-trust-check` lists what still needs it.
4. **A private layer's container-root sandbox grants become unnecessary** once its containers are
   converted. Remove them then, not before: an unconverted container still needs its grant.

---

## 2026-10-08

### New worktrees get the gitignored files their repository lists in `.worktreeinclude`

The standard is in `docs/reference/repository-layouts.md` ("Files a worktree needs that git does not
carry"): per-machine files such as Gradle's `local.properties` or a `.env` live in the default
branch's worktree, the repository lists them in a `.worktreeinclude` there, and every new worktree
gets a copy. Two mechanisms, one copy (worktrunk's `wt step copy-ignored`):

- **`base.toml` ships a global `pre-start` hook, `copy-files`.** It does nothing, silently, in a
  repository without a `.worktreeinclude`, so existing repositories are unaffected until they opt in.
- **`fleet-repo clone` copies into each `worktrees:` entry it adds** to an existing container.
- **`wt-config-gen` now MERGES a hook table opened by more than one source** instead of refusing it,
  and refuses a hook name defined twice. Before this, a private fragment's `[pre-start]` and the
  base's would have collided. Every other duplicate table is still refused.

**ACTION, on any machine whose private worktrunk fragment defines a `pre-start` hook named
`copy-files`:** rename it; the generator now refuses the clash and keeps the old config. Then, per
repository that needs files copied, write its `.worktreeinclude` (the doc shows the untracked form
for a repository you cannot commit to). A fresh clone's first worktree is not covered: set it up by
hand once.

## 2026-10-07

### `fleet-repo` replaces `git-clone-worktree`, and a manifest entry can declare its container

`fleet-repo clone <project>` makes a bare container match its manifest entry, and `fleet-repo update`
and `fleet-repo check` keep it matching. `git-clone-worktree` still exists and forwards to it
(`--mani-project <name>` to `clone <name>`, `<url> [target]` to `clone --url`, `--filter=` as an
override), so no `clone:` line breaks. A domain can move its lines to `fleet-repo clone <name>` at its
own pace.

- **What a container fetches is now declared.** A project's `container:` block takes `branches`
  (`all`, `default` or a list) and `filter` (a partial clone, for a fresh clone only); a fleet-level
  `containerDefaults.branches` sets the default, and absent still means `all`, so a machine that
  declares nothing behaves as before. The default branch and every `worktrees:` branch are always
  fetched. Branches outside the set never arrive, which also avoids the ref collisions that
  case-differing branch names cause on a case-insensitive file system.
- **Re-running reconciles, and never deletes your branches.** `mani sync` runs `clone:` only where
  `path` is missing, so a changed declaration reaches an existing container only through
  `fleet-repo clone <name>` run by hand. That adds and fetches new branches, drops the refspec and
  remote-tracking ref of an undeclared one, and only reports a local branch or worktree for it.
  The old tool deleted every local branch except the default on each re-run.
- **A container is bare to `wt-config-gen` without a `worktrunk:` block.** An entry with a
  `container:` block, or a `clone:` that runs `fleet-repo` or `git-clone-worktree`, gets the sibling
  worktree layout unless `worktrunk.layout` says otherwise. After the next apply, those entries
  gain a table in the generated worktrunk config; `worktrunk: {layout: bare}` on them is redundant.
- **`fleet-decl` grows read-only additions:** `--entry-list <project> <key> [<item-key>]`, and
  `--check` validates `container:` and `containerDefaults:` (a near-miss such as `branchs` is a
  finding). Its exit codes and every existing answer are unchanged.
- No ACTION is required. To adopt: change a `clone:` line to `fleet-repo clone <name>`, move any
  `--filter=` into `container.filter`, and run `fleet-repo check`. The shim is removed once no
  manifest names it.

### A private layer carries a trigger for each input it ships — ACTION where its manifest has none

The base re-runs its generators and installers only when the base's files change. An input a private
layer ships (its manifest, its Claude settings fragment, its skill list) reaches its deployed file on
apply and reaches nothing generated from it unless the layer carries a `run_onchange_` script that
hashes it. A layer without one applied a manifest declaring bare containers, and worktrunk kept the
nested layout, with nothing to say so.

- **`overlay-doctor` checks it (Tier T)**, and a missing trigger, or one that exists but does not hash
  its input, gates. Every row is in `docs/reference/private-layer.md`, "Triggers".
- **ACTION** for a layer that ships `Devel/mani.yaml.tmpl` without
  `run_onchange_after_generate-worktrunk-config.sh.tmpl`: copy it from `overlay-skeleton/`, keep the
  `include` line for each input you ship, apply, and re-run `overlay-doctor`. Until then,
  `wt-config-gen` by hand.
- **Two mechanisms moved into the base as opt-in tools**, so a layer's trigger is a few lines:
  `install-claude-plugins` (declaring a plugin does not install it) and `install-test-gate` (a
  test-suite commit gate for the layer's own repository, which refuses to overwrite a pre-commit it
  did not write). Their triggers are in `overlay-skeleton/opt-in/`, which `scaffold-overlay` does not
  copy: some machines may not install plugins or run custom git hooks. The doctor requires the plugin
  trigger only where the fragment declares plugins, and only notes a layer test suite without a gate.

### Bringing a machine set up before these changes to the current shape — ACTION

For a machine whose containers, manifest or skill list predate 2026-10-07 (the changes of
2026-10-06 below and the two entries above). In order, after updating and applying the base:

1. `sh ~/.local/share/chezmoi/setup/overlay-doctor`, and fix what it gates. A layer that ships a
   manifest now needs the worktrunk trigger (entry above).
2. `fleet-decl --check`, then `fleet-repo check`, from `~/Devel`. For each finding, `fleet-repo clone
   <name>` repairs the container. That covers a default branch with no upstream (any container
   cloned before 2026-10-06 22:10, where `git pull` stops at "There is no tracking information"),
   refspecs that differ from the declaration, and missing worktrees. `check` never changes
   anything, and `clone` on an existing container never deletes a local branch or worktree.
3. Move each `clone:` line to `fleet-repo clone <name>`, and any `--filter=` on it into
   `container.filter`. For a repository with thousands of branches, declare `container.branches`
   (`default`, or a list) before cloning it, or set `containerDefaults.branches` for the domain.
4. `wt-config-gen`, then confirm a bare entry's `worktree-path` in `~/.config/worktrunk/config.toml`
   is `{{ repo_path }}/../{{ branch | sanitize }}`.
5. `bash ~/.local/share/chezmoi/tests/test-fleet-repo.sh` once on a Mac: `fleet-repo` has not yet run
   under the stock bash 3.2 that `/usr/bin/env bash` finds there.

## 2026-10-06

### `skill-externals-sync`: one clone per repository, and `--force`

- Entries that share a url and ref share one clone, so twenty skills from one repository's release
  are one fetch, not twenty.
- `--force` replaces what is already at a listed name that this tool did not install: a symlink is
  removed (its target untouched), a real directory is moved to the state directory's `displaced/`,
  never deleted. A name either chezmoi instance manages is refused even then. Use it once to adopt
  skills first installed by hand or by a symlink into a clone; later runs need no flag.

### `git-clone-worktree` fixes, now carried by `fleet-repo`

Found on a work machine's first bare clones; all in `fleet-repo` too, so a machine that moves its
`clone:` lines inherits them.

- `--mani-project` read only the scheme of any url with a colon (`https://`, `ssh://host:port`,
  `git@host:org/x`), failing with "repository 'https' does not exist".
- A `path:` naming the container instead of its default-branch worktree built the container in the
  parent; a populated non-container directory is now refused.
- `--help` printed `mkdir`'s help; it prints its own, and unknown options are refused.
- Many-branch repositories: the extra local branches are deleted in one transaction (8.9 s to 0.35 s
  at 3,000 branches), and a fresh clone is one transfer instead of a clone and a fetch.
- A container's default branch now tracks its remote, so `mani exec --all 'git pull --ff-only'`
  updates containers as well as plain clones. Before this, every container was skipped.
- `--filter=<spec>` for a partial clone; `container.filter` is the declared form now.

### Skill `fleet-manifest`, and the layout references corrected

A new skill for writing and checking `~/Devel/mani.yaml`: its two readers (`mani`, and the base's
tools through `fleet-decl`), why `mani describe` is not the effective configuration (it omits
`clone:`), adding a repository with a one-project proof, the rules that fail silently, and
`mani sync --parallel`. `docs/reference/repository-layouts.md`'s example had named the container in
`path:`; `path:` names `<container>/<default-branch>`. `sync: false` is documented as what it is:
`mani` never clones such an entry, not even by name, and treats it as ordinary once it exists.

## 2026-10-05

### The overlay's global gitignore must carry the base's defaults — ACTION, and it has since 2026-09-30

`~/.gitignore_global` is overlay-owned (git reads one global ignore file), so the base's default
ignores only reach a machine by being copied into the overlay's `dot_gitignore_global`. On 2026-09-30
the defaults grew (per-user agent state such as `.claude/settings.local.json`, `.claude/worktrees/`,
`CLAUDE.local.md`, `AGENTS.local.md`, `**/.claude/.cc-writes/`, and `.worktrees/`) and
`overlay-doctor` began checking for them, with no entry here, so an overlay written earlier drifted
without anything saying so.

- **ACTION, on every machine with a private layer:** run `sh setup/overlay-doctor`. If it reports
  `dot_gitignore_global lacks the base default`, it now prints the exact lines under `fix: append
  these lines`. Append them to the overlay's `dot_gitignore_global`, commit, apply the overlay.
  The authoritative list is every non-comment line above the marker in
  `overlay-skeleton/dot_gitignore_global.example`; future additions to it get an entry here.

### leak-guard names a present-but-patternless pattern file — ACTION if `~/.dotlocal/git-leak-*` holds only comments

A `git-leak-markers` or `git-leak-sensitive` file counts as configured by existing, so one holding
only comments and blank lines (a scaffold left behind) has always made the guard refuse every commit
in every strict repository on the machine, the dotfiles repositories included. The guard still
refuses, deliberately: reading an empty file as "no patterns" would let a truncated file switch it
off unnoticed. What changed is the message, which now names the file, says it holds no patterns, and
gives the fixes. `sh setup/overlay-doctor` also flags such a file in the overlay source.

- **ACTION, if the overlay ships a comment-only `git-leak-markers` or `git-leak-sensitive`:** either
  delete it (this machine has nothing to keep out; with no pattern file at all the guard passes
  everything) or add a pattern on its first non-comment line. Commit that in the overlay, apply it.

### Skill `working-across-repos` (formerly `mani-and-worktrunk`) is retired

Tested before retiring: sessions rarely reached for it, and with it loaded they did nothing
differently on the tasks it covered. Its `wt` material stays in `working-in-worktrees`. Applying
removes the deployed directory (`.chezmoiremove`).

- **If a private layer ships `~/.dotlocal/skills/working-across-repos.md`** (or the older
  `mani-and-worktrunk.md`), nothing reads it any more: move what it says to where it is met, such as
  a comment in the manifest it describes, and delete it.
- **If `skipSkills` lists either name,** the entry is now inert and can go.

## 2026-10-04

### Skill `mani-and-worktrunk` is now `working-across-repos` — ACTION on a machine with a private layer

The skill now covers `mani` and the repo manifest only. Its `wt` material moved into
`working-in-worktrees`, which already carried most of it. Applying removes the old deployed directory
(`.chezmoiremove`).

- **ACTION, if a private layer ships `~/.dotlocal/skills/mani-and-worktrunk.md`:** rename it to
  `working-across-repos.md`, or the skill stops reading it.
- **ACTION, if `skipSkills` lists `mani-and-worktrunk`:** list `working-across-repos` instead.

## 2026-10-02

**A private layer can now install skills from its own repositories.** List them in
`~/.dotlocal/skill-externals.yaml`, in the same shape as the base's public `skill_externals`, plus
`url` and `ref` for other hosts and tag names. `skill-externals-sync` installs each with git (this
machine's own credentials), pinned to its tag, after every base apply; it never overwrites a skill it
did not install and uninstalls one removed from the list. The overlay skeleton has the list and a
script that re-runs the sync when the list changes. Details: `docs/reference/private-layer.md`.

**Three new reference pages** under `docs/reference/`: `knowledge-base.md` (standing up `kb` and
loading its rules into sessions), `repository-layouts.md` (plain clone or bare container, and a tested
procedure to convert an existing clone), and `replacing-your-own-tooling.md` (mapping a machine's own
clone, worktree, skill and context scripts onto this setup, with a migration order).

**The private git config now overrides the base.** `~/.dotlocal/gitconfig` is included at the END
of `~/.gitconfig` instead of the start, so for any single-valued key the private value wins. Nothing
changes unless the private file sets a key the base also sets. One use: a domain whose commits already
carry its own AI attribution can turn off the base's co-author hook everywhere with
`[ai-coauthor] enabled = false` in `~/.dotlocal/gitconfig`.

**`remoteControlAtStartup` is no longer set by the base.** It is a per-domain choice, so a private
layer declares it if it wants it. A machine where the base set it keeps the value already in
`~/.claude/settings.json`; nothing to do unless you want it changed.

**The configured git hooks are documented by name, with how to switch each off** (per repository, for
the whole machine through `~/.dotlocal/gitconfig`, or the repo gates for one command):
`docs/reference/architecture.md`, under Git.

**The fleet manifest's schema is written down:** `docs/reference/fleet-manifest.md` lists every key in
`~/Devel/mani.yaml`, what reads it, what is required, and the allowed values, and the overlay
skeleton's `Devel/mani.yaml.tmpl.example` now carries every key, commented. ACTION only if your
manifest predates this: run `fleet-decl --check` and fix what it reports.

**Every private seam is documented in one place:** `docs/reference/private-layer.md` covers machine
data, the shell, git, ssh, packages, bootstrap stages, Claude Code (instructions, the settings
fragment and its merge rules, skill fragments), worktrees, the publish guard, the manifest, spelling,
the checks, and what a private layer cannot change.

## 2026-10-01

**ACTION (every clone made before this entry) — the history of `main` was rewritten.** Old commits
were reworded to remove machine- and project-specific details. The final files are unchanged, but
every commit from early on has a new id, so `git pull` refuses ("divergent branches" or "not possible
to fast-forward"). Check for local work, then move to the new history:

```sh
chezmoi git -- fetch origin
chezmoi git -- status --short          # anything listed is local work: keep it first
chezmoi git -- reset --keep origin/main
```


**ACTION (if a private layer deployed a leak-guard) — the leak-guard, `run-repo-gates` and
`hook-doctor` move into the base, with their git wiring.** `~/.gitconfig` now declares the six
configured hooks `hook.publish-guard-<event>` (to `~/.local/bin/leak-guard`) and
`hook.repo-gates-<event>` (to `~/.local/bin/run-repo-gates`) for pre-commit, commit-msg and pre-push,
and `~/.zshrc` runs `hook-doctor check --path <worktree> --quiet` once per worktree per day on `cd`.
An overlay that shipped its own copies must stop: remove its scripts and the cd-time check, delete
the same-named `hook.*` entries from `~/.dotlocal/gitconfig`, list the old script paths in its
`.chezmoiremove`, and apply the overlay **before** the base, so no machine runs two copies.

The guard is **off until the domain supplies patterns.** With neither
`~/.dotlocal/git-leak-markers` nor `~/.dotlocal/git-leak-sensitive` present it passes every commit;
with either, a missing or empty file for an active gate refuses. A domain that supplies them should
also add `probe-marker=<token>` to `~/.dotlocal/git-leak-policy` (a token its markers match, which
`hook-doctor` plants to prove the guard live). `overlay-skeleton/README.md` shows the four files, and
`overlay-doctor` reports the guard as Tier H.

**Run `fleet-decl --check` before applying.** `run-repo-gates` reads the manifest for any repository
that tracks its own gates (`.githooks/` or `.husky/`) and refuses a commit there when the manifest is
missing or unreadable; once the domain supplies patterns, the guard does the same for every commit.
(Since 2026-12-25 `run-repo-gates` no longer refuses for a missing manifest: see `CHANGELOG.md`.)

`run-repo-gates` no longer runs a gate that git already runs natively: when the repository's hooks
directory (`core.hooksPath`, as husky sets it) is the gate's own directory or husky's `_` inside it,
it leaves the gate to git. Before this, such a repository ran its pre-commit twice.
