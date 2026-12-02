# dotfiles

**One public base for every machine I use, home or work. Each domain plugs in only what is its own.**

Jeremy Hofer's dotfiles, managed with [chezmoi](https://www.chezmoi.io). This repository is the
public half: shell, editor, git, Claude Code and a set of command-line tools, written so they work
on any machine. Identity, secrets, hosts and each domain's own context live in a separate private
layer that plugs into this one, and never appear here.

![managed with chezmoi](https://img.shields.io/badge/managed%20with-chezmoi-4B91E2)
![Linux and macOS](https://img.shields.io/badge/runs%20on-Linux%20%C2%B7%20macOS-555)
![tests on every commit](https://img.shields.io/badge/tests-on%20every%20commit-2DA44E)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/reference/architecture-dark.svg">
  <img src="docs/reference/architecture-light.svg" alt="Two chezmoi sources apply into one home directory. The public base supplies every mechanism: shell, editor, git, Claude Code configuration and tools. A private layer, one per domain and never published, supplies identity, secrets, hosts and its own context through four seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest and environment variables. System packages are installed first, underneath both, and checks run on every commit and on each machine." width="100%">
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

## What's inside

| | |
| --- | --- |
| 🐚 **Shell** | zsh with oh-my-zsh, tmux, and a prompt that tags which machine you are on; Ghostty, and sway, Hyprland or i3 on Linux |
| ✏️ **Editor** | Neovim on LazyVim, with diagram, PDF and LaTeX rendering |
| 🌿 **Git** | delta, sensible defaults, and hooks that run in every repository without a per-clone install: a secret scan, a leak guard for each domain's private terms, an American-spelling check, a repository's own tracked gates, and a co-author trailer for commits an AI agent made |
| 🤖 **Claude Code** | global operating standards with the rules behind them, a settings merge that coexists with the app writing the same file, sandbox grants for the base's own tools, a status line, and a library of agent skills loaded on demand |
| 🧰 **Tools** | about 70: linters for docs, comments, decision records, agent context files and work registers; doctors for a machine's private layer, its git hooks and its memory store; a knowledge-base CLI; worktree and checkout-currency helpers; a launcher for a fleet of long-lived agent sessions; and instruments that time iteration loops and probe what a Claude Code build actually does. The full list is [`dot_claude/tooling.md`](dot_claude/tooling.md) |
| ✅ **Tests** | a suite per tool and script, run through Nx and replayed from its cache when nothing a suite reads changed: the fast tier on every commit, every suite before a change lands and around each apply, and, where a machine enables it, an uncached audit nightly |

Most tools are Python 3: the standard library alone, or a `uv run --script` with pinned
dependencies. The rest, mostly hooks and thin wrappers, are shell and are listed in
`tests/shell-allowlist.txt`, a list that only shrinks: a new tool or suite is Python, and
`tests/test-no-new-shell.py` refuses a shell script the list does not name.

## Getting started

**What a machine needs:** chezmoi and git (2.54 or later, for hooks configured in `~/.gitconfig`).
The commit hooks also need `gitleaks`, `codespell` and `yq`, and refuse a commit rather than pass
it without them. The suites that guard each apply need Python 3, `uv`, and the Node
version [`mise.toml`](mise.toml) pins, run through mise or fnm; a first apply skips them, saying so,
until they are installed. On a Mac, `bootstrap-mac.sh` installs all of it from the
[`Brewfile`](Brewfile); on Linux, the distribution's packages provide it.

**A fresh machine:**

```sh
chezmoi init --apply jeremyhofer/dotfiles
```

chezmoi asks for the domain and the private layer's address (leave it blank for none), applies the
base, then clones and applies the private layer.

**A machine that already has configuration:** follow [`setup/README.md`](setup/README.md). It
audits what an apply would overwrite, backs it up, shows the diff and asks before changing anything.

**Starting your own private layer:** `sh setup/scaffold-overlay <dir>` copies
[`overlay-skeleton/`](overlay-skeleton/) with a stub for every piece, and `sh setup/overlay-doctor`
reports what is still missing.

## Keeping a machine current

```sh
chezmoi git -- pull --ff-only
chezmoi diff && chezmoi apply
chezmoi-overlay diff && chezmoi-overlay apply
```

Before applying, read [`CHANGELOG.md`](CHANGELOG.md) from the top down to your last update. It
lists only what an adopted machine has to know, and marks **ACTION** where a private layer has to
change too, because the base propagates on its own and a private layer does not.

Every apply of the base runs the suites first and refuses on a failure, then runs them again,
uncached, in the background once the files are written. `apply-status` reads the machine's apply
ledger: whether the last apply was refused, deployed, and how the run after it ended.

## Repository map

```text
dot_*  private_dot_local/   deployed to ~ (chezmoi source-state names); the tools are private_dot_local/bin/
private_Library/            macOS LaunchAgents for the base's background services
run_*                       steps chezmoi runs before and after writing the files
.chezmoitemplates/          shared template fragments, named <topic>.<scope>
.chezmoidata/               data the templates read, such as the base's sandbox grants
docs/                       architecture and reference
setup/                      adoption and audit tools, run from the checkout
overlay-skeleton/           what a new private layer starts from
tests/                      the suites; tests/apply-suites.py runs them, tests/coverage.map maps them
tools/nx/  nx.json          how Nx turns each suite into a cached target
mise.toml  package.json     the Node pin, and Nx
loops/                      loop-time declarations of workloads run from this checkout
```

Working on the repository itself, as a person or an agent: [`AGENTS.md`](AGENTS.md) has the rules,
the commands and where to read first.
