# Architecture

How this repository's configuration reaches a machine, how a private layer adds what only it can
know, and where each kind of content belongs. Read it before adding a file, a tool or a new place
for a domain to plug in.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="architecture-dark.svg">
  <img src="architecture-light.svg" alt="Two chezmoi sources apply into one home directory. The public base, published on GitHub, supplies every mechanism: shell, editor, git, Claude Code configuration, command-line tools, the session fleet and background services. Every apply passes a gate first: the fast and critical test suites run through Nx, which replays the suites a change did not touch from its cache, and a failure writes nothing. The other slow suites run after the apply. A private layer, one per domain and never published, supplies identity, secrets, hosts and the domain's own context, including its own rules, through four seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest, and environment variables. System packages are installed first, underneath both. Checks run on every commit, before a change lands, around every apply, nightly, and against the machine's own Claude Code build." width="100%">
</picture>

## Three layers

A machine is configured by three layers, each installed by its own tool:

1. **System packages**, installed first. macOS has Homebrew Bundle, which reads this repository's
   `home/dot_homebrew/Brewfile` and a domain's `~/.dotlocal/Brewfile.role`. Linux has the
   distribution's package manager. chezmoi itself is one of these packages. This repository installs no packages.
2. **The public base**, this repository: a chezmoi *source state*, the directory chezmoi renders
   into the home directory. It holds every mechanism, meaning anything true of any machine: shell
   and editor configuration, git configuration and hooks, Claude Code's global configuration, and
   the command-line tools in `~/.local/bin`.
3. **A private layer**, one per *domain*. A domain is a set of machines that share an owner's
   private content, such as the home machines or one employer's machines. The layer is a second,
   independent chezmoi instance with its own source, config, state and cache, run with
   `chezmoi-overlay`. It holds what a domain alone has: identity and signing, secrets, hosts, and
   its own context (people, projects, conventions).

**Why a second instance and not one repository with private files mixed in.** The base is
published and the private layer never is. Two sources keep that boundary physical: nothing private
can be committed here by accident, because it is not in this tree. The two instances target the
same home directory, so **one owner per target file** is the rule: a file is managed by the base or
by the private layer, never both, since the second apply would silently replace the first.
`setup/overlay-doctor` reports a target both layers manage.

**Public by default.** A file goes in the base unless it carries one of five reasons to be private:
a secret, an identity, infrastructure only that domain has, the domain's program identifiers, or
the domain's own context. A mechanism with private content is split: the mechanism comes here, and
the private part reaches it through a seam.

## Seams: how a domain plugs in

A seam is a place where a base file reads something the private layer may supply. How to configure
each one, with formats and examples, is [`private-layer.md`](private-layer.md). Every base file
works when the private layer supplies nothing, so a machine with only the base is a working,
generic machine.

| Base file or tool | Reads | When the domain supplies nothing |
| --- | --- | --- |
| `~/.zshenv`, `~/.zprofile`, `~/.zshrc` | sources `~/.dotlocal/zshenv`, `zprofile`, `zshrc` | skipped; the prompt's machine tag falls back to the host name's first letter |
| `~/.gitconfig` | includes `~/.dotlocal/gitconfig` last, so it can override any base key: identity, signing key, whether to sign, a hook switched off | git ignores a missing include; commits carry no configured identity |
| `~/.ssh/config` | `Include ~/.dotlocal/ssh/config`: hosts and keys | only the generic `Host *` defaults |
| `~/.homebrew/Brewfile` (macOS) | evaluates `~/.dotlocal/Brewfile.role` | the base packages only |
| `setup/bootstrap-mac.sh` | runs `~/.dotlocal/bootstrap.d/*.sh` in order, after the apply | reports "core only" |
| `~/.claude/CLAUDE.md` | imports `~/.dotlocal/claude/CLAUDE.md` last, unless the machine sets `startFileImport = false` | Claude Code skips the import; the start file stands alone |
| `~/.claude/settings.json` | runs `~/.dotlocal/claude/settings-declared` for the domain's keys | the base's keys only |
| Skills (`~/.dotlocal/skills/*.md`) | each reads `~/.dotlocal/skills/<skill>.md` for the domain's specifics | the generic procedure |
| `skill-externals-sync` (after every apply) | `~/.dotlocal/skill-externals.yaml`: the domain's own pinned skills, fetched with git | only the base's skills and its public pinned ones |
| `context-footprint` | `~/.dotlocal/context-budget`: the domain's token budget for the context every session loads | the default budget, 25000 |
| `local-context-sync` | `~/.dotlocal/local-context/<path below home>/CLAUDE.local.md`: the whole text of a clone's private `CLAUDE.local.md` | no file is written |
| `tests/test-mise-installed.py` (every apply, where mise is active) | `~/.dotlocal/mise/required-files`: files the domain's mise setup needs on each machine | nothing is required beyond the base's own checks |
| `git-secret-scan` (every commit) | `~/.dotlocal/git-secret-scan/<project>/gitleaksignore`: fingerprints of findings allowed in one project, every worktree of it; `rule-allowances.json` beside it: rules switched off in named paths, each with a reason | only the repository's own allowances |
| `leak-guard`, `hook-doctor` | `~/.dotlocal/git-leak-markers` and `~/.dotlocal/git-leak-sensitive`: the terms to keep out; `~/.dotlocal/git-leak-policy`: the private push destinations, the mode, a probe token; `~/.dotlocal/git-leak-allow`: narrow exemptions | the guard passes every commit; hook-doctor reports `NOT-CONFIGURED` |
| `worktree-cap` (worktrunk's `pre-switch` hook) | `~/.dotlocal/worktree-cap`: the limits on new worktrees | nothing is checked |
| `fleet-canonicals` (every launch) | `~/.dotlocal/fleet-canonicals/launch.env`: variables exported into each session it starts, read only when not over SSH | launches carry only the environment the tool was run with |
| `fleet-canonicals`, `fleet-slot` | `~/.config/fleet-canonicals/config`: handoff folders, the slot's arbiter, the request queue's keys | each key's default |
| `sandbox-grants check` | `~/.dotlocal/sandbox-grants/skip`: folders that it does not open | every granted folder is walked |
| `mise-fleet-trust` (at apply, where `miseActive` is set) | `~/.dotlocal/mise/miserc.extra.toml`: the domain's settings that mise reads only from its miserc, copied after the two lists the tool owns | the miserc holds only the two lists |
| `fleet-decl` and its callers | the repository manifest, `~/Devel/mani.yaml` (or `$FLEET_RECORD`); schema in [`fleet-manifest.md`](fleet-manifest.md) | callers that need it refuse; the others skip their per-repository step |
| `fleet-canonicals` | the manifest's `canonical` entries that name this machine | no seat runs here |
| Templates | chezmoi data: `domain`, `overlayRepo`, `dpi` (Linux), `skipSkills`, `postApplySkip`, and the switches `machineSnapshot`, `devTls`, `miseActive`, `claudeWorktrees`, `toolchainFloor`, `claudeHooks`, `alacrittyConfig`, `imageBump`, `trustCheck`, `installFoundation`, `sopsSecrets`, `slowSuiteCheck`, `nightlyAudit`, `miseStrict`. For the start file: `startFileGoal`, `startFileDecisionsDir`, `startFileOwnReposDir`, `startFileMemoryOff`, `startFileSkip`, `startFileImport` | `domain`, `overlayRepo` and `dpi` are prompted at `chezmoi init` (no template decides anything by `domain`). The rest are never prompted. Set them in the generated config. Empty by default: `skipSkills`, `postApplySkip`, `startFileSkip`, `startFileGoal`, `startFileDecisionsDir`, `startFileOwnReposDir`. False by default: `machineSnapshot`, `devTls`, `miseActive`, `claudeWorktrees`, `toolchainFloor`, `nightlyAudit`, `miseStrict`, `startFileMemoryOff`. True by default: `claudeHooks`, `alacrittyConfig`, `imageBump`, `trustCheck`, `installFoundation`, `sopsSecrets`, `slowSuiteCheck`, `startFileImport` ([private-layer.md](private-layer.md#machine-data-chezmoi-data)) |
| Many tools | an environment variable with a documented default (`CLAUDE_SETTINGS_FRAGMENT`, `HOOK_DOCTOR_*`, `MEMORY_DOCTOR_*`, `SOPS_KEY_LOADER_*`, …) | the default |

Five kinds, then. A **fragment file** is under `~/.dotlocal/`. **Chezmoi data** is in the generated
config. The **repository manifest** is read through `fleet-decl`. An **environment variable** has a
default. **A tool's own file** is under `~/.config/`.

Adding a seam means picking one of these five, so a domain's layer always
knows where to look.

## What an apply does

`.chezmoiroot` names `home/`, so chezmoi reads only what is below that folder. A name in this section
that starts with a dot, or with `run_`, is below it. The scripts are in `home/.chezmoiscripts/`.

`chezmoi apply` renders the base in three phases:

1. **Before the files** (`run_before_*`): on macOS, `setup/check-required-brew-tools` stops the
   apply if a tool marked REQUIRED in the `Brewfile` is missing. Then `setup/preserve-claude-md`
   copies a hand-kept `~/.claude/CLAUDE.md` aside to `CLAUDE.md.before-base` before the base first
   replaces it, and, where `miseActive` is set and mise is installed, mise's state directory is
   created at mode 700. The private layer's `~/.dotlocal` is also deployed here, so that the merge
   below finds its settings fragment. That needs `overlayRepo` set and no fragment deployed yet.
2. **The files**: plain files are copied, and `.tmpl` files rendered with chezmoi data.
   `home/dot_claude/modify_settings.json.tmpl` merges into `~/.claude/settings.json`, and does not replace it
   (below).

   Third-party content is oh-my-zsh, tmux's plugin manager and a pinned agent skill. It comes from
   `.chezmoiexternal.toml.tmpl` as HTTP archives, so a download never needs git or a key.
   `.chezmoidata.yaml` pins each to one version and its SHA-256
   ([`private-layer.md`](private-layer.md#third-party-archives)). chezmoi reads them all before step 1.
   So one that fails stops the apply with nothing changed.

   `.chezmoiignore` skips three things: configuration for the other system, what a machine's
   switches leave out, and the skills in `skipSkills`.
   `.chezmoiremove` deletes what was retired.
3. **After the files** (`run_after_*`, `run_once_after_*`, `run_onchange_after_*`):
   - on every apply: create each directory the base's sandbox grants name
     (`home/.chezmoidata/sandbox-grants.toml`), and install the private layer's pinned skills with
     `skill-externals-sync`;
   - on every apply too: say which third-party archive has a newer version (`setup/external-pins`);
   - once: clone and apply the private layer named by `overlayRepo`. This is skipped where there is
     none, or where the layer was installed before;
   - once, where `devTls` is set: provision the local-development TLS certificate with `mkcert`;
   - when their inputs change: regenerate worktrunk's configuration, verify the pinned skill, trust
     the opted-in mise configurations with `mise-fleet-trust` (where `miseActive` is set and mise
     is installed), and on macOS reload the `machine-snapshot` LaunchAgent (only where
     `machineSnapshot` is set) and the nightly audit's LaunchAgent (only where `nightlyAudit` is
     set), and load the daily `disk-audit` LaunchAgent (on every Mac).

`run_onchange_after_install-git-hooks.sh.tmpl` also writes this source repository's own `.git/hooks`.
The pre-commit hook runs the fast tier of the suites through Nx (`tests/apply-suites.py check`; the
suites `tests/coverage.map` declares `slow` wait for `land`), replaying from
Nx's cache each suite whose inputs (its paths in `tests/coverage.map`) the commit did not change, and
the pre-push hook is a floor against pushing a private key or the private layer's address. The
suites run around an apply through Nx too. Every one of these starts each suite in a small environment
that `tests/small_env.py` builds: a named list of the caller's variables and a `HOME` of its own. The
generated chezmoi config carries a `hooks.apply.pre` that runs `tests/pre-apply.sh` (the fast tier and the slow suites declared `critical`, replayed from Nx's cache where their inputs did not change; a failure aborts the apply) and a
`hooks.apply.post` that runs `tests/post-apply.sh` (the other slow suites, uncached, in the background; it alerts on a failure). The same hook first exits non-zero where `~/.claude/settings.json` lacks what the layer's fragment declares. It passes where `DOTFILES_LAYER_FOLLOWS=1` says that the layer's apply follows. So an apply needs the Node version the repository pins: `[tools] node` in
`mise.toml` (a `.nvmrc` beside it, if one is ever added back, must agree). It runs through
`mise exec` where mise is active (`DOTFILES_MISE_SHIMS` set) and `mise` is on `PATH`, else through
`fnm exec`, else a `node` on `PATH` of the pin's major; nothing is installed on the apply path.

Both hooks also append to the machine's apply ledger (`~/.local/state/dotfiles/apply.log`, owned by the `apply-status` tool), so a
session that cannot watch the terminal can read what happened. It shows whether an apply started, was
refused, passed its checks or deployed, and how the after-apply run ended. Its time limit for an apply
covers the whole wait, from `start` to `deployed` or `refused`. It also shows the time of the checks and
the time after them, where the ledger can tell. A private layer's own apply hooks may append to the same
file.

A `start` and a `deployed` line hold the commit's full id only where the files on disk are that
commit's. Their content decides it, not git's index. The nightly run tests the commit of the last
`deployed` line, even where an apply broke off after it.

`chezmoi update` applies without either hook, so the config also carries a
`hooks.read-source-state.pre` that refuses it and names the two steps: `chezmoi update --apply=false`,
then `chezmoi apply`. It runs at every command that reads the source state and acts only on `update`
(`CHEZMOI_COMMAND`).

The private layer is applied separately, with `chezmoi-overlay apply`, and `chezmoi apply
~/.claude/settings.json` then checks the merged settings. When a change moves a file
from one layer to the other, the `CHANGELOG.md` entry says which to apply first.

## What lands where

### Shell and editor

`~/.zshenv`, `~/.zprofile` and `~/.zshrc` are templates. Variation by OS or by purpose lives in
`home/.chezmoitemplates/<topic>.<scope>` fragments that the orchestrating template includes, so a diff
shows the scope in the file name. Neovim (LazyVim), Ghostty and the Linux window managers are
plain configuration under `home/dot_config/`, and tmux is `dot_tmux.conf`.

### Git

`~/.gitconfig` sets the shared behavior (pager, merge style, pull and push defaults) and declares
git's *configured hooks*, which run in every repository without a per-clone install (git 2.54 or
later; older git ignores them without a word):

| Hook | Event | Does |
| --- | --- | --- |
| `ai-coauthor` | prepare-commit-msg | adds a co-author trailer, naming the model when it can, to a commit made from a Claude Code session; leaves a message that already has one alone |
| `secret-scan` | pre-commit, commit-msg | gitleaks over the staged changes, with a floor no repository config can weaken. At commit-msg it reads what was staged while a repository's own gate ran. A merge is scanned only for lines new against every parent. Refuses the commit if gitleaks is missing |
| `us-spelling-pre-commit`, `us-spelling-commit-msg` | pre-commit, commit-msg | `us-spelling-lint`: refuses a commit that adds a British spelling to a staged markdown line or to the commit message; acts only in a repository the fleet manifest lists and does not tag `upstream`, passes any other; refuses when `codespell` is missing. Runs on `/usr/bin/python3`, through `hook-launcher` |
| `publish-guard-pre-commit`, `publish-guard-commit-msg`, `publish-guard-pre-push` | as named; `publish-guard-pre-commit` at commit-msg too, for what was staged while a repository's own gate ran | `leak-guard`: the domain's private terms, outside the repositories allowed them; passes everything where the domain supplies no terms |
| `repo-gates-pre-commit`, `repo-gates-commit-msg`, `repo-gates-pre-push` | as named | `run-repo-gates`: a manifest repository's own tracked `.githooks/<event>` (or `.husky/<event>`) |

`hook-doctor` reports whether each is live per worktree.

**They run alongside a repository's own hooks, never instead of them.** A repository's hook
directory (`.git/hooks`, or the `core.hooksPath` husky sets) still runs as it always has. Where that
directory is the same gate `run-repo-gates` would run, the runner steps aside, so the gate runs once.
A repository with no `.githooks/<event>` or `.husky/<event>` gets nothing from `repo-gates-*`.

**Known edge:** for a repository that has a `.githooks/<event>` or `.husky/<event>` file not already
run by husky itself, `run-repo-gates` asks the fleet manifest (`~/Devel/mani.yaml`) whether to run it.
A repository not listed there is skipped with a one-line note, and so is every repository on a machine
with no manifest. A manifest that is there and cannot be read refuses the commit
([`fleet-manifest.md`](fleet-manifest.md)).

#### Switching a hook off

Every entry above can be switched off by name with `hook.<name>.enabled = false` (git 2.54+). The
scope decides how far it reaches:

| Reach | How |
| --- | --- |
| One repository | `git config hook.<name>.enabled false`, run inside it (undo with `git config --unset hook.<name>.enabled`) |
| Every repository on the machine | in `~/.dotlocal/gitconfig`, a `[hook "<name>"]` section with `enabled = false`. The private file is included at the END of `~/.gitconfig`, so it overrides the base |
| `repo-gates-*` for one command | `HUSKY=0 git commit …` (skips `run-repo-gates` only; the guard and the scan still run) |
| `ai-coauthor`, by its own switch | `ai-coauthor.enabled = false`, per repository or in `~/.dotlocal/gitconfig` for the whole machine. A domain whose commits already carry its own AI attribution turns it off this way |

Switching off a `publish-guard-*` entry removes the domain's publish guard for that scope: do it
deliberately, and switch it back on. Measured 2026-10-02 on git 2.55: a configured hook fired when
enabled, and did not fire with `enabled = false` set in the repository or in an included file read
after it.

### Claude Code

- **`~/.claude/CLAUDE.md`** is the start file: the numbered rules every session loads, rendered from
  `home/.chezmoitemplates/claude-start-file.md` and nothing else, with a marker line that `preserve-claude-md`
  reads. A machine's chezmoi data fills and switches its lines (`startFile*`,
  [`private-layer.md`](private-layer.md#the-start-file)). It ends with one import, the machine's own
  `~/.dotlocal/claude/CLAUDE.md`, unless the machine sets `startFileImport = false`. Nothing else is
  imported: `~/.claude/tooling.md` and `tooling-reference.md` are pages to look tools up in, and what a
  task needs reaches a session through a skill or the repository's own file. Claude Code resolves
  imports at session start.
- **`~/.claude/settings.json`** is written by Claude Code itself at runtime (`/model`, `/config`,
  permission grants), so a managed copy would fight it. The `modify_` script receives the live file
  and merges in order: live, then the base's keys, then the domain's. It never declares `model`
  (an administrator's managed policy may set it) or `permissions.allow` (the app appends to it, and
  a merge would replace the whole array).
- **Skills** in `~/.claude/skills/` are procedures an agent loads by name when their trigger
  applies. A machine excludes any it does not want with `skipSkills`.
- **`~/.claude/tooling.md`** is the inventory of every tool this repository installs, one line each.
  `tests/test-tooling-inventory.sh` fails when a tool is missing from it. **`~/.claude/tooling-reference.md`**
  holds each tool's full entry. Both are pages to look things up in: no session loads them, and nothing
  imports them.
- **The status line** (`statusline-command.sh`) shows the model, directory, branch, context use and
  usage limits.

### Tools

Each tool in `home/private_dot_local/bin/` deploys to `~/.local/bin`; `tooling.md` lists them. Retiring
one takes two edits: delete the source, and add its target to `.chezmoiremove`, or the deployed copy
stays on `PATH`. Name the file there, not a directory the source still deploys into: chezmoi then refuses
the whole apply, and `tests/test-chezmoiremove.py` refuses the commit.

### Writing standard

`~/.config/writing-standard/` holds the Vale configuration (`vale.ini`) and the rules
(`styles/Writing/`) that check the skill `writing-standard`'s limits. Vale's own config search does
not reach it, so a caller passes `--config` on purpose. Every rule reports at level `warning` and
refuses nothing. `UsSpelling.yml` is generated by `tools/vale/gen-us-spelling.py`, which is not
deployed, from the word list `us-spelling-lint` enforces; `tests/test-writing-standard-vale.py` fails
when the rule and the list differ.

## The checks

| Check | When | Covers |
| --- | --- | --- |
| `tests/apply-suites.py check` | every commit here, unless only documentation changed | every suite not declared `slow` in `tests/coverage.map`, through Nx on what is staged (`check --all` adds the slow ones, as publish-check does), each replayed from Nx's cache when its inputs did not change; a tracked file no `tests/coverage.map` line claims is refused (`test-coverage-map.py`) |
| `tests/pre-apply.sh` | every `chezmoi apply` of the base, before anything is written | the fast tier and the `critical` slow suites through Nx, each replayed from Nx's cache when its inputs (its `tests/coverage.map` paths, tool versions, and whether it ran in a sandbox) did not change; a failure, or no usable Node, aborts the apply on every OS, keeps the report in `~/.local/state/dotfiles/pre-apply-<time>.log` (newest 5) and calls the alert hook; skipped, saying so, while the suites' tools are missing; writes `start`, `skipped` and `refused` to the apply ledger |
| `tests/post-apply.sh` | every `chezmoi apply` of the base, after it, detached | the slow suites not declared `critical`, through Nx, uncached; a failure calls the machine's alert hook (`~/.config/dotfiles/alert`) and is written to `~/.local/state/dotfiles/post-apply.last`; writes `deployed` (before it detaches), then `post-pass` or `post-FAIL`, to the apply ledger (`apply-status` reads it) |
| `tests/apply-suites.py land` | `land check`, before a change lands on `main` (`git config land.gate`) | first `setup/publish-check --changelog-only`, which refuses a deployed file added, deleted or renamed since the publish remote's last known `main` that the CHANGELOG does not name, or a publish remote that is unset or never fetched (skipped, with one line, when `DOTFILES_SUITE_SESSION` is set and not empty); then, where the clone's gate names one in `DOTFILES_LAND_MACOS_JOB`, a command that runs the suites on macOS for the head commit and prints its `run-id:` (the private layer's; a failure or no run id refuses the landing before any suite); then every suite through Nx, each replayed from Nx's cache when its inputs did not change (a tree whose commit hook passed replays in seconds), without the mutant tests; no uncached run and no input audit, which run nightly |
| `tests/apply-suites.py recheck` | `land`, before a merge whose recorded pass was made on another commit of the same tree (`git config land.recheck`) | the changelog check as `land` runs it, then the suites whose verdict depends on Git's history (`byHistory` in `tools/nx/suites.js`), uncached |
| `apply-suites.py nightly`, started from the copy `chezmoi apply` installs at `~/.local/libexec/dotfiles/apply-suites.py`, not from the checkout | nightly at 03:30, on a Linux machine whose owner enabled the user timer `dotfiles-nightly-audit`; at 05:30 on a Mac whose config sets `nightlyAudit`, by the LaunchAgent `local.dotfiles.nightly-audit` | in a fresh clone of the commit last applied on this machine, at `~/.local/state/dotfiles/nightly-audit` (not under `~/.cache`, which sessions write, since its code runs outside every sandbox): every suite uncached with the mutant tests (`RUN_MUTANTS=1`), then, on Linux only, `verify-task-io` over every cached suite (all but `test-mise-installed.py`): each run alone under an inotify watch, refusing a read its declared inputs do not cover (a Mac skips it and says so); blocks nothing; where the private layer deploys `~/.config/dotfiles/nightly-busy`, it first waits, at most an hour, while that hook names work loading the machine, and records what the hook names during the run (`ran beside: …`) in its result and alert; a failing suite, a gap, or a run that could not happen calls the alert hook; result in `~/.local/state/dotfiles/nightly-audit.last`. It names the commit, by 12 digits and at its end in full, and the number of commits that `main` is ahead of it. `apply-status applied` reads the commit's full id from the ledger. Where there is none, or git is older than 2.45, the run fails and tests nothing: it never takes what landed on `main` since. An older git can ignore the setting that leaves the user's git configuration out, or the one that refuses a lazy fetch. That file reads `started` until there is a result. `nightly-audit.suites` holds the suites' own, and `none` until they end. On Linux, the unit's `ExecStopPost=` alerts for a run stopped at its limit of 4 h 30 min, killed or crashed. These end with no alert: a power loss, a user manager that is itself ending, an installed copy that cannot run, an alert that fails there too, a run by hand that is interrupted, and on a Mac every run that is stopped or killed |
| `secret-scan`, `leak-guard` | every commit and push, in every repository | plaintext secrets; a domain's private terms |
| `setup/overlay-doctor` | after pulling or changing either layer | the private layer's required pieces, the four checks every layer gets (its leak patterns, its denies), its reasons to be private, both layers owning one file, the manifest's schema; `--machine` assesses git, tools and Claude Code; `--triggers` runs only the trigger check, from the source, for the layer's opt-in commit gate |
| `hook-doctor` | on entering a worktree, once a day | whether each configured hook is live there |
| `context-lint` | when editing a context file or `docs/` | `AGENTS.md`, `CLAUDE.md` and the `docs/` layout |

## How a change reaches every machine

```mermaid
flowchart LR
  edit["Edit the source"] --> commit["Commit<br/>selected suites, secret scan,<br/>leak guard"]
  commit --> log{"Must an adopted<br/>machine act?"}
  log -- yes --> entry["CHANGELOG entry,<br/>ACTION if a private<br/>layer must change"]
  log -- no --> push
  entry --> push["Push"]
  push --> pull["Each machine pulls,<br/>reads the changelog"]
  pull --> apply["chezmoi apply (the gate first)<br/>chezmoi-overlay apply<br/>chezmoi apply ~/.claude/settings.json"]
  apply --> doctor["overlay-doctor<br/>hook-doctor"]
```

The base reaches a machine on its next pull; a private layer's change reaches only its own domain.
That asymmetry is why `CHANGELOG.md` exists: a base change that needs something new from every
private layer can only ask for it there. A machine weeks behind follows the catch-up walk in skill
`dotfiles-update`.

## Bringing in a new machine

`chezmoi init --apply <this repository>` prompts for the domain and the private layer's address,
applies the base, then clones and applies the private layer. A machine that already has
configuration (hand-placed files, another manager, an administrator's install) uses the guarded
flow in `setup/README.md` instead: audit what would be overwritten, back it up, show the diff,
confirm, apply. `setup/scaffold-overlay` starts a new domain's private layer from
`overlay-skeleton/`.
