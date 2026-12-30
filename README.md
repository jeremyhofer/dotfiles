# dotfiles

**One public base for every machine I use, home or work. Each domain plugs in only what is its own.**

My dotfiles, managed with [chezmoi](https://www.chezmoi.io). This repository is the public half:
shell, editor, git, Claude Code and about seventy command-line tools, written so they work on any
machine. Identity, secrets, hosts and each domain's own context live in a separate private layer
that plugs into this one, and never appear here.

![managed with chezmoi](https://img.shields.io/badge/managed%20with-chezmoi-4B91E2)
![Linux and macOS](https://img.shields.io/badge/runs%20on-Linux%20%C2%B7%20macOS-555)
![tests on every commit](https://img.shields.io/badge/tests-on%20every%20commit-2DA44E)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/reference/architecture-dark.svg">
  <img src="docs/reference/architecture-light.svg" alt="Two chezmoi sources apply into one home directory. The public base, published on GitHub, supplies every mechanism: shell, editor, git, Claude Code configuration, command-line tools, the session fleet and background services. Every apply passes a gate first: the fast and critical test suites run through Nx, which replays the suites a change did not touch from its cache, and a failure writes nothing. The other slow suites run after the apply. A private layer, one per domain and never published, supplies identity, secrets, hosts and the domain's own context, including its own rules, through four seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest, and environment variables. System packages are installed first, underneath both. Checks run on every commit, before a change lands, around every apply, nightly, and against the machine's own Claude Code build." width="100%">
</picture>

## The idea

A dotfiles repository that mixes the generic with the personal either stays private or leaks.
This one splits them along a single line: **mechanism here, content there.** Anything true of any
machine (how the shell starts, how git hooks run, how Claude Code's settings are merged) lives in
this public base. Anything only one domain has (who signs commits, which hosts exist, which projects
are private) lives in that domain's private layer, a second chezmoi instance that plugs into the base
through four seams: fragment files under `~/.dotlocal/`, chezmoi data, a repository manifest, and
environment variables.

A machine with only this repository is a complete, generic machine. Add a private layer and it
becomes yours. [The architecture page](docs/reference/architecture.md) has the whole picture.

## Highlights

- **Tests gate every apply.** The fast suites and the critical slow ones run before chezmoi writes
  anything, and a failure leaves the live config untouched. Nx replays every suite a change can't
  affect, so an apply runs only what that change could break.
- **Hooks in every repository.** Git's configured hooks run a secret scan and a leak guard for each
  domain's private terms in every clone, fresh ones included, with nothing to install per repository.
- **AI agents under written standards.** Claude Code's rules, skills, settings and sandbox grants are
  versioned files here, the same on every machine.
- **Linux and macOS from one source.** systemd user units on Linux, LaunchAgents on macOS, and the
  same shell, editor, git and tools on both.

## Opinions

The setup assumes these choices. You can still take pieces of it, starting from [Ideas you can
borrow](#ideas-you-can-borrow).

1. Linux on my own machines, Arch specifically, and macOS where I need it.
2. zsh, tmux and Neovim. tmux panes are my real tiling, so the window manager matters less.
3. chezmoi over stow: one source renders per OS and per machine, with scripts around every apply.
4. Open source first, self-hosted where I can, with as little vendor lock-in as possible.
5. A public base with the mechanisms and a private layer with the content.
6. Tests gate every apply.
7. Tools instead of runbooks: anything done a second time becomes a tested tool.
8. mise for runtimes and Python for tools, with no new shell scripts.
9. AI agents work under written, versioned standards.

[`decisions.md`](docs/reference/decisions.md) has the reasoning behind each, what else I looked at,
what each one costs, and the choices I reversed.

## What's inside

| Area | What you get |
| --- | --- |
| Shell | zsh with oh-my-zsh, tmux, and a prompt that tags which machine you're on. Ghostty, and sway or i3 on Linux |
| Editor | Neovim on LazyVim, with diagram, PDF and LaTeX rendering |
| Git | delta, shared defaults, and hooks that run in every repository: a secret scan, the leak guard, an American-spelling check, a repository's own tracked gates, and a co-author trailer for commits an AI agent made |
| Claude Code | a start file of numbered rules that every session loads, a settings merge that coexists with the app writing the same file, sandbox grants for the base's own tools, a status line, and about thirty skills loaded on demand |
| Tools | about seventy. Linters for docs, comments, decision records, agent context files and work registers. Doctors for a machine's private layer, git hooks and agent memory. Worktree and checkout helpers. The full list is [`home/dot_claude/tooling.md`](home/dot_claude/tooling.md) |
| Tests | a suite per tool and script, run on every commit that touches one and around every apply |

Most tools are Python 3, standard library only, and none starts through `uv`, whose cache a
sandboxed session can write. The rest, mostly hooks and thin wrappers, are shell scripts on a list that only
shrinks.

## Requirements

- chezmoi, and git 2.54 or later. Older git ignores configured hooks without a warning, so the
  secret scan and leak guard would silently not run.
- `gitleaks`, `codespell` and mikefarah's `yq` for the commit hooks. A hook whose tool is missing
  refuses the commit.
- Python 3, `uv`, and the Node version [`mise.toml`](mise.toml) pins, for the test suites. Until
  they are installed, an apply skips the suites and says so.

On a Mac, `sh setup/bootstrap-mac.sh` installs the rest from the [`Brewfile`](home/dot_homebrew/Brewfile), and Python 3 is the
system's own `python3`. On Arch:

```sh
sudo pacman -S chezmoi git gitleaks codespell go-yq python uv mise
```

Arch's `yq` package is a different program. The hooks need `go-yq`. Other Linux distributions
should work but are untested.

## Getting started

**A fresh machine:**

```sh
chezmoi init --apply jeremyhofer/dotfiles
```

chezmoi asks for the domain (`personal` or `work`) and the private layer's address (leave it blank
for none), applies the base, then clones and applies the private layer.

**A machine that already has configuration:** follow [`setup/README.md`](setup/README.md).
`setup/chezmoi-safe-apply` lists every file an apply would overwrite, backs each one up, shows the
diff and asks before changing anything.

**Starting your own private layer:** `sh setup/scaffold-overlay <dir>` copies
[`overlay-skeleton/`](overlay-skeleton/) with a stub for every piece, and `sh setup/overlay-doctor`
reports what is still missing. For a layer that is not at `~/.local/share/chezmoi-overlay`, set
`OVERLAY_SRC=<dir>` for the second.

## Keeping a machine current

```sh
chezmoi git -- pull --ff-only
chezmoi diff && chezmoi apply
chezmoi-overlay git -- pull --ff-only
chezmoi-overlay diff && chezmoi-overlay apply
chezmoi apply ~/.claude/settings.json
```

The last command fails while `~/.claude/settings.json` lacks what the private layer declares. Where
`chezmoi apply` fails for that reason alone, go on: the layer's apply may carry the repair.

Before applying, read [`CHANGELOG.md`](CHANGELOG.md) from the top down to your last update. It
lists only what an adopted machine has to know, and marks **ACTION** where a private layer has to
change too, because the base propagates on its own and a private layer does not. Its head gives the
date it starts at. If your last update is older, read the monthly archive files it lists too.

If an apply is refused, nothing was written: the report is in
`~/.local/state/dotfiles/pre-apply-<time>.log`, and `apply-status` shows the refusal. To roll back
a change, revert it in the source and apply again.

## Ideas you can borrow

Most pieces are plain files you can read and copy without chezmoi.

| Idea | What it solves | Where it lives |
| --- | --- | --- |
| A public base and a private layer as two repositories | publishing your config without leaking it | [`architecture.md`](docs/reference/architecture.md), [`overlay-skeleton/`](overlay-skeleton/) |
| Tests that gate every apply, cached so they stay fast | a broken change is refused before it's written | [`tests/`](tests/), `tests/pre-apply.sh` |
| Git hooks configured once in `~/.gitconfig` | a secret scan in every repository, fresh clones included | [`home/dot_gitconfig`](home/dot_gitconfig) |
| A leak guard for your own private vocabulary | internal names and ids staying out of public repositories | `home/private_dot_local/bin/executable_leak-guard` |
| Merging into a file an app also writes | keeping your keys in a file the app rewrites at runtime | [`home/dot_claude/modify_settings.json.tmpl`](home/dot_claude/modify_settings.json.tmpl) |
| Agent rules as one versioned start file, filled and switched per machine by data | the same agent rules on every machine | [`home/.chezmoitemplates/claude-start-file.md`](home/.chezmoitemplates/claude-start-file.md) |
| A changelog of actions, not commits | a machine that knows what it has to do after a pull | [`CHANGELOG.md`](CHANGELOG.md) |

[`replacing-your-own-tooling.md`](docs/reference/replacing-your-own-tooling.md) covers moving your
own tooling over one job at a time.

## Documentation

- [Architecture](docs/reference/architecture.md): the layers, the seams, what an apply does and the
  checks around it.
- [Decisions](docs/reference/decisions.md): the reasoning behind each opinion above.
- [Questions people ask](docs/reference/questions.md): longer answers on platforms, secrets, agents,
  testing and upkeep.
- [The private layer](docs/reference/private-layer.md): every seam a private layer configures, with
  examples.
- [`docs/README.md`](docs/README.md) indexes every reference page.

## Repository map

```text
home/                         all that chezmoi reads and deploys to ~, named by .chezmoiroot
home/dot_*                    dotfiles, under chezmoi's source-state names
home/private_dot_local/bin/   the tools
home/private_Library/         macOS LaunchAgents for the base's background services
home/dot_homebrew/Brewfile    the macOS package list
home/.chezmoiscripts/         steps chezmoi runs before and after writing the files
home/.chezmoitemplates/       shared template fragments, named <topic>.<scope>
home/.chezmoidata/            data the templates read, such as the base's sandbox grants
docs/                         architecture, reference, and the decisions behind the setup
setup/                        adoption and audit tools, run from the checkout
overlay-skeleton/             what a new private layer starts from
tests/                        the suites, tests/apply-suites.py runs them, tests/coverage.map maps them
tools/nx/  nx.json            how Nx turns each suite into a cached task
mise.toml  package.json       the Node pin, and Nx
loops/                        workloads for timing the edit-and-test loop (loop-time)
```

## Built with

[chezmoi](https://www.chezmoi.io), [oh-my-zsh](https://ohmyz.sh), [tmux](https://github.com/tmux/tmux),
[LazyVim](https://www.lazyvim.org), [delta](https://github.com/dandavison/delta),
[gitleaks](https://github.com/gitleaks/gitleaks), [mise](https://mise.jdx.dev),
[uv](https://docs.astral.sh/uv/), [Nx](https://nx.dev) and [worktrunk](https://worktrunk.dev).

## Working on it

Start with [`AGENTS.md`](AGENTS.md): the rules, the commands, and where to read first.
