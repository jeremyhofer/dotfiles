# dotfiles

My dotfiles for every machine I use, at home and at work, managed with
[chezmoi](https://www.chezmoi.io). They cover the shell, editor, git, the configuration of the AI
coding agent I work with (Claude Code), and about seventy command-line tools. This repo is the
public half. Identity, secrets, hosts and anything that belongs to one home or one employer live in
a private layer that plugs into it and is never published.

![managed with chezmoi](https://img.shields.io/badge/managed%20with-chezmoi-4B91E2)
![Linux and macOS](https://img.shields.io/badge/runs%20on-Linux%20%C2%B7%20macOS-555)
![tests on every commit](https://img.shields.io/badge/tests-on%20every%20commit-2DA44E)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/reference/architecture-dark.svg">
  <img src="docs/reference/architecture-light.svg" alt="Two chezmoi sources apply into one home directory. The public base, published on GitHub, supplies every mechanism: shell, editor, git, Claude Code configuration, command-line tools, the session fleet and background services. Every apply passes a gate first: the fast and critical test suites run through Nx, which replays the suites a change did not touch from its cache, and a failure writes nothing. The other slow suites run after the apply. A private layer, one per domain and never published, supplies identity, secrets, hosts and the domain's own context, including its knowledge base rules, through four seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest, and environment variables. System packages are installed first, underneath both. Checks run on every commit, before a change lands, around every apply, nightly, and against the machine's own Claude Code build." width="100%">
</picture>

## This setup is opinionated

The choices below are mine and the whole setup assumes them. You can still take pieces, see [Ideas
you can take without the rest](#ideas-you-can-take-without-the-rest). The main opinions:

1. Linux on my own machines, and Arch specifically. I run Arch to learn how the system fits
   together. macOS is supported where I need it.
2. zsh, tmux and Neovim. tmux panes are my real tiling, so the window manager matters less.
3. chezmoi over stow. One source has to render per OS and per machine, with scripts around every
   apply.
4. Open source first, self-hosted where I can, with as little vendor lock-in as possible.
5. A public base and a private layer. The base has the mechanisms, the private layer has my
   identity, secrets and hosts, and the base works without it.
6. Tests gate every apply. Suites run before chezmoi writes anything, and a failure stops the apply.
7. Tools instead of runbooks. If I do something a second time, it becomes a tested tool.
8. mise for runtimes, Python for tools. One pinned runtime per repo in every context, and no new
   shell scripts.
9. AI agents under written standards. They make most of the changes here, so their rules are
   versioned files like everything else.

The reasoning behind each one, what else I looked at and what each costs are in
[`docs/reference/decisions.md`](docs/reference/decisions.md), along with the choices I reversed.

## Questions people ask

### What is it, and who is it for?

It configures my machines: a Linux workstation and a Mac at home, and a managed Mac at work. One
base serves all three, and each domain (home and work) adds its own private layer. A machine with
only the base still works, just without anything private.

You can apply the base as it is, and [`overlay-skeleton/`](overlay-skeleton/) is a starting point
for a private layer of your own, but it's only been run on my machines, with my choices.

### Why chezmoi, and why a separate private layer?

The repo moved from GNU stow to chezmoi in June 2026. Templates, scripts before and after an apply,
merging into files an app also writes, and a second chezmoi instance for the private layer are the
features this depends on. The private layer is a separate repo, so a private file is never in this
tree to be committed by accident. Base files read private data through four kinds of seam, listed in
[`architecture.md`](docs/reference/architecture.md), and every base file works when the private
layer supplies nothing. Decisions 3 and 4 in [`decisions.md`](docs/reference/decisions.md) have the
rest.

### What runs on which machine?

| | Linux | macOS |
| --- | --- | --- |
| Shell, editor, git, agent configuration, tools | yes | yes |
| Window managers (sway, i3), Xorg files | yes | skipped |
| Background services | systemd user units | LaunchAgents ([`private_Library/`](private_Library/)) |
| System packages | the distribution's package manager. Developed on Arch, other distributions untested | Homebrew, from the [`Brewfile`](Brewfile) through `bootstrap-mac.sh` |

On a machine whose config sets `installFoundation = false`, `bootstrap-mac.sh` doesn't install the
Xcode command-line tools or Homebrew, since a managed machine installs those its own way.

### What does a machine need installed?

1. chezmoi and git 2.54 or later. Git 2.54 added configured hooks, which run in every repo with no
   per-clone install. Older git ignores them without a warning, so the secret scan and leak guard
   below silently don't run.
2. `gitleaks`, `codespell` and mikefarah's `yq` for the commit hooks. A hook whose tool is missing
   refuses the commit.
3. Python 3, `uv`, and the Node version [`mise.toml`](mise.toml) pins for the test suites that run
   around each apply. Until these are installed, a first apply skips the suites and says so.

On a Mac, `bootstrap-mac.sh` installs all of it. On Arch:

```sh
sudo pacman -S chezmoi git gitleaks codespell go-yq python uv mise
```

Arch's `yq` package is a different program. The hooks need `go-yq`.

### How are secrets and signing handled?

The base holds no secret, no identity and no hostname. Commit identity and signing come from
`~/.dotlocal/gitconfig`, which the private layer writes, and secrets stay in the private layer's own
store. Two hooks run on every commit in every repo: `secret-scan` runs gitleaks with a floor of
rules no repo config can weaken, and `leak-guard` refuses a domain's private terms (internal
hostnames, project ids, paths into private notes) outside the repos allowed to hold them, on push as
well. The guard passes everything until a domain lists its terms
([`private-layer.md`](docs/reference/private-layer.md#the-publish-guard)).

### Where do AI agents fit?

Claude Code sessions make most of the changes here: 808 of the 885 commits since the move to chezmoi
carry an AI co-author trailer, as of 2026-12-02. The base configures the agent from versioned files:

1. Standards in [`dot_claude/CLAUDE.md.tmpl`](dot_claude/CLAUDE.md.tmpl), with the incident behind
   each rule in [`dot_claude/standards/`](dot_claude/standards/). The first is to verify before
   asserting: a passing check counts as evidence only after it's been seen to fail.
2. Skills in [`dot_claude/skills/`](dot_claude/skills/), about thirty procedures loaded only when a
   situation calls for one.
3. A settings merge, since Claude Code writes its own settings file at runtime.
4. Sandbox grants: each tool gets only the access it needs, with the reason written beside it
   ([`sandbox-grants.md`](docs/reference/sandbox-grants.md)).
5. A session fleet: long-lived sessions, one per project, that hand off to a successor when they
   park ([`fleet-sessions.md`](docs/reference/fleet-sessions.md)).

The shell, editor and git config work without any of it, and a machine can skip any agent skill
through chezmoi's `skipSkills` data.

### Why do tests guard every apply? Isn't that slow?

An apply rewrites a machine in use. A broken `~/.zshrc` breaks every new terminal and a broken git
hook refuses every commit in every repo. So the suites run before anything is written, and a failure
stops the apply with the live config untouched:

| When | What runs |
| --- | --- |
| every commit | the fast suites for the staged files |
| landing on `main` | every suite |
| before each apply | the fast suites and the critical slow ones. A failure refuses the apply |
| after each apply | the other slow suites, uncached, in the background. A failure raises an alert |
| nightly, where enabled | every suite uncached, plus mutation tests and an audit of each suite's declared inputs |

Nx replays a suite from its cache when none of the files the suite reads has changed, so an apply
runs only what a change can break. On 2026-12-02, an apply of a small change on my Linux workstation
ran 9 suites, replayed 109 and passed in 22 seconds. The suites after the apply took 119 seconds.
Both figures are from that machine's apply ledger. Each machine has a time budget, and slow suites
get made faster instead of skipped ([decision
6](docs/reference/decisions.md#6-tests-gate-every-apply)).

### How do I try it safely, or take one piece?

1. To see what an apply would change: `chezmoi diff`.
2. On a machine that already has config: follow [`setup/README.md`](setup/README.md).
   `setup/chezmoi-safe-apply` lists every file an apply would overwrite, backs each one up to
   `~/.bootstrap-backups/<time>/`, shows the diff and asks before applying.
3. To take one piece: most pieces are plain files, readable without chezmoi. Copy the file, or start
   from the idea in the table below.
   [`replacing-your-own-tooling.md`](docs/reference/replacing-your-own-tooling.md) covers moving
   your own tooling over one job at a time.
4. To stop using it: `chezmoi purge` removes chezmoi's own config, state and source and leaves every
   deployed file in place (`chezmoi-overlay purge` does the same for the private layer).

### What does it cost to keep up?

The main cost is drift between machines. A change pushed from one machine reaches another only when
that machine pulls and applies, and nothing tells you it hasn't. So I always apply both layers in
full on every machine, and every machine runs the pushed head. [`CHANGELOG.md`](CHANGELOG.md) lists
only what an adopted machine has to act on, marked **ACTION** where a private layer has to change
too. `apply-status` reads each machine's apply ledger.

### Isn't this over-engineered?

For a single machine, yes. It assumes one person running several machines and several AI agents at
once, and most pieces were added after a specific failure. The standards record the incident beside
each rule.

### What happens when it breaks?

1. A refused apply writes nothing. Its report is kept in
   `~/.local/state/dotfiles/pre-apply-<time>.log`, and `apply-status` shows the refusal.
2. A failure after an apply calls the machine's alert hook (`~/.config/dotfiles/alert`) and is
   recorded in `~/.local/state/dotfiles/post-apply.last`.
3. To roll back, revert the change in the source and apply again.
4. A machine weeks behind shouldn't apply in one step. The `dotfiles-update` skill walks the
   changelog entries since its last apply before applying.

## Ideas you can take without the rest

| Idea | What it solves | Where it lives |
| --- | --- | --- |
| A public base and a private layer as two separate repos | publishing your config without leaking it | [`architecture.md`](docs/reference/architecture.md), [`overlay-skeleton/`](overlay-skeleton/) |
| Four kinds of seam, and every base file works without them | a fixed set of places a private layer plugs in | [`private-layer.md`](docs/reference/private-layer.md) |
| Tests that gate every apply, cached so they stay fast | a broken change is refused before it's written | [`tests/`](tests/), `tests/pre-apply.sh` |
| A leak guard for your own private vocabulary, on every commit and push | internal names and ids staying out of public repos | `private_dot_local/bin/executable_leak-guard` |
| Git hooks configured once in `~/.gitconfig`, running in every repo | a secret scan in every repo, fresh clones included | [`dot_gitconfig`](dot_gitconfig) |
| Agent standards as versioned files, each rule with its reason | agent rules in version control, the same on every machine | [`dot_claude/`](dot_claude/) |
| Merging into a file an app also writes | keeping your keys in a file the app rewrites at runtime | [`dot_claude/modify_settings.json.tmpl`](dot_claude/modify_settings.json.tmpl) |
| Tested tools in place of runbooks | steps that are never skipped or done differently on another machine | [`dot_claude/standards/working-style.md`](dot_claude/standards/working-style.md) |
| A changelog of actions, not commits | a machine that knows what it has to do after a pull | [`CHANGELOG.md`](CHANGELOG.md) |
| A list of shell scripts that only shrinks | moving to one language without a big rewrite: `tests/test-no-new-shell.py` refuses a shell script not on the list | [`tests/shell-allowlist.txt`](tests/shell-allowlist.txt) |

## What's inside

| | |
| --- | --- |
| Shell | zsh with oh-my-zsh, tmux, and a prompt that tags which machine you're on. Ghostty, and sway or i3 on Linux |
| Editor | Neovim on LazyVim, with diagram, PDF and LaTeX rendering |
| Git | delta, shared defaults, and hooks that run in every repo: a secret scan, the leak guard, an American-spelling check, a repo's own tracked gates, and a co-author trailer for commits an AI agent made |
| Claude Code | the operating standards, the settings merge, sandbox grants for the base's own tools, a status line, and about thirty skills |
| Tools | about seventy: linters for docs, comments, decision records, agent context files and work registers, doctors for a machine's private layer, its git hooks and its agent memory, a knowledge-base CLI, worktree and checkout helpers, the session-fleet launcher, and instruments that time iteration loops (`loop-time`) and check what a Claude Code build does (`seam-probe`). The full list is [`dot_claude/tooling.md`](dot_claude/tooling.md) |
| Tests | a suite per tool and script, run through Nx at the five points in the table above |

Most tools are Python 3, standard library only or a `uv run --script` with pinned dependencies. The
rest, mostly hooks and thin wrappers, are shell.

## Getting started

A fresh machine:

```sh
chezmoi init --apply jeremyhofer/dotfiles
```

chezmoi asks for the domain (`personal` or `work`) and the private layer's address (leave it blank
for none), applies the base, then clones and applies the private layer.

A machine that already has config: follow [`setup/README.md`](setup/README.md).

Your own private layer: `sh setup/scaffold-overlay <dir>` copies
[`overlay-skeleton/`](overlay-skeleton/) with a stub for every piece, and `sh setup/overlay-doctor`
reports what's still missing.

## Keeping a machine current

```sh
git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short   # what you have now
chezmoi git -- pull --ff-only
chezmoi diff && chezmoi apply
chezmoi-overlay diff && chezmoi-overlay apply
```

Before applying, read [`CHANGELOG.md`](CHANGELOG.md) from the top down to the date of the commit you
had, and do every **ACTION** it names.

## Repository map

```text
dot_*  private_dot_local/   deployed to ~ (chezmoi source-state names), the tools in private_dot_local/bin/
private_Library/            macOS LaunchAgents for the base's background services
run_*                       steps chezmoi runs before and after writing the files
.chezmoitemplates/          shared template fragments, named <topic>.<scope>
.chezmoidata/               data the templates read, such as the base's sandbox grants
docs/                       architecture, reference, and the decisions behind the setup
setup/                      adoption and audit tools, run from the checkout
overlay-skeleton/           what a new private layer starts from
tests/                      the suites, tests/apply-suites.py runs them, tests/coverage.map maps them
tools/nx/  nx.json          how Nx turns each suite into a cached task
mise.toml  package.json     the Node pin, and Nx
loops/                      workloads that loop-time measures from this checkout
```

[`docs/README.md`](docs/README.md) indexes every reference page. Working on the repo itself, as a
person or an agent: [`AGENTS.md`](AGENTS.md) has the rules, the commands and where to read first.
