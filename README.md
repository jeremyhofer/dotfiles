# dotfiles

**One public base for every machine I use, home or work. Each domain plugs in only what is its own.**

Jeremy Hofer's dotfiles, managed with [chezmoi](https://www.chezmoi.io): shell, editor, git, the
configuration of an AI coding agent (Claude Code), and about seventy command-line tools, written so
they work on any machine. This repository is the public half. Identity, secrets, hosts and private
context live in a separate private layer that plugs into this one and is never published.

![managed with chezmoi](https://img.shields.io/badge/managed%20with-chezmoi-4B91E2)
![Linux and macOS](https://img.shields.io/badge/runs%20on-Linux%20%C2%B7%20macOS-555)
![tests on every commit](https://img.shields.io/badge/tests-on%20every%20commit-2DA44E)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/reference/architecture-dark.svg">
  <img src="docs/reference/architecture-light.svg" alt="Two chezmoi sources apply into one home directory. The public base supplies every mechanism: shell, editor, git, Claude Code configuration and tools. A private layer, one per domain and never published, supplies identity, secrets, hosts and its own context through four seams: fragment files under ~/.dotlocal, chezmoi data, the repository manifest and environment variables. System packages are installed first, underneath both, and checks run on every commit and on each machine." width="100%">
</picture>

## Read this first: it is opinionated, and that is fine

Most of this setup is one person's choices, and you should not adopt it whole. It assumes Arch Linux
and macOS, zsh, Neovim, tmux, git 2.54 or later, and a way of working in which several long-lived AI
agent sessions run side by side, each owning one project. Those choices are mine. They are not
recommendations.

Underneath the choices are ideas that work in any setup, and each can be taken on its own. They are
listed in [Ideas you can take without the rest](#ideas-you-can-take-without-the-rest). The rest of
this page answers the questions people ask when they first see the repository.

**Where it is going:** I would like the base to become more generic, plug-and-play and configurable,
so that someone else could adopt it with their own choices instead of mine. Some of its tools, such
as the agent-session tooling, may also become separate projects. That is the direction I intend to
take it. It is not yet a plan, and nothing here depends on it happening.

## Terms used on this page

| Term | Meaning |
| --- | --- |
| **chezmoi** | A dotfiles manager. You keep a *source state* (this repository) and run `chezmoi apply`, which renders it into your home directory: copying plain files, filling in templates and running scripts. |
| **apply** | One `chezmoi apply`: the moment the source state becomes the live configuration of a machine. |
| **base** | This repository: everything that is true on any machine. |
| **domain** | A set of machines that share one owner's private content, such as my home machines or one employer's machines. |
| **private layer** (also *overlay*) | A second, separate chezmoi instance holding one domain's private content. Run with `chezmoi-overlay`, a wrapper this base ships. |
| **seam** | A place where a base file reads something the private layer may supply. There are four kinds (below). |
| **Claude Code** | Anthropic's command-line AI coding agent. Its global configuration lives in `~/.claude/`. |
| **skill** | A procedure in a markdown file that the agent loads by name only when the situation calls for it, so it costs no context until then. |
| **canonical session** | A long-lived, named agent session that owns one project and hands off to a successor when it ends. A set of them is the *fleet*. |
| **Tier-0** | The always-on rules that every agent session loads at start. Each costs context in every session, so the set is kept small and on a byte budget. |
| **Nx** | A build system. Here it runs each test suite as a cached task, so a suite whose inputs did not change is replayed instead of re-run. |

## Questions people ask

### What is it, and who is it for?

It configures my machines: two at home (an Arch Linux machine and a Mac) and a managed Mac at work.
One base serves all three. Each domain (home and work) adds its own private layer. A machine with
only the base is a complete, generic machine. A machine with a private layer becomes one of mine.

It is for me first. For anyone else it is a working example to borrow from. A stranger can apply
the base as it is, and [`overlay-skeleton/`](overlay-skeleton/) is a starting point for a private
layer of their own, but I have not tested it with anyone's preferences but mine.

### Why chezmoi?

The repository began in 2020 as plain files linked into place with GNU stow. It moved to chezmoi in
June 2026. These are the chezmoi features the setup depends on:

- **Templates**, so one source renders differently by operating system and machine;
- **scripts that run before and after an apply** (`run_*`), which run the tests and reload services;
- **`modify_` scripts**, which merge into a file an application also writes, instead of replacing it;
- **externals**: third-party content fetched as pinned archives;
- and **a second instance** with its own source, configuration and state, which is what makes the
  private layer a separate repository instead of a folder of ignored files.

### Why a public base and a separate private layer?

A dotfiles repository that mixes generic and personal content either stays private or leaks. This
one splits the two along a single rule: **mechanism here, content there.** How the shell starts, how
git hooks run and how the agent's settings are merged go in the base. Who signs commits, which
hosts exist and what my projects are go in the private layer.

Two repositories keep that boundary physical. A private file cannot be committed here by accident,
because it is not in this tree. The two instances write into the same home directory, so each file
has exactly one owner, and `setup/overlay-doctor` reports a file that both layers manage.

A file goes in the base unless it has one of five reasons to be private: a secret, an identity,
infrastructure only that domain has, the domain's internal identifiers, or the domain's own context.
A mechanism that needs private data is split: the mechanism comes here, and the data reaches it
through a seam. There are four kinds of seam: a fragment file under `~/.dotlocal/` (for example,
`~/.gitconfig` includes `~/.dotlocal/gitconfig` last, so the private layer can override any key),
chezmoi data, a repository manifest, and an environment variable with a default. Every base file
still works when the private layer supplies nothing.
[`docs/reference/architecture.md`](docs/reference/architecture.md) lists every seam.

### What runs on which machine?

| | Linux | macOS |
| --- | --- | --- |
| Shell, editor, git, agent configuration, tools | yes | yes |
| Window managers (sway, Hyprland, i3), Xorg files | yes | skipped |
| Background services | systemd user units | LaunchAgents ([`private_Library/`](private_Library/)) |
| System packages | the distribution's package manager; developed on Arch, other distributions untested | Homebrew, from the [`Brewfile`](Brewfile) through `bootstrap-mac.sh` |

The domain changes some behavior too. On a `work` machine, `bootstrap-mac.sh` does not install the
Xcode command-line tools or Homebrew, because a managed machine installs those its own way.

### What does a machine need installed?

- **chezmoi and git 2.54 or later.** Git 2.54 added *configured hooks*: hooks declared in
  `~/.gitconfig` that run in every repository without a per-clone install. Older git ignores them
  without a warning, so on an older git the secret scan and leak guard below silently do not run.
- **`gitleaks`, `codespell` and `yq`**, for the commit hooks. A hook whose tool is missing refuses
  the commit instead of passing it unchecked.
- **Python 3, `uv`, and the Node version [`mise.toml`](mise.toml) pins** (through mise or fnm), for
  the test suites that run around each apply. Until these are installed, a first apply skips the
  suites and says so.

On a Mac, `bootstrap-mac.sh` installs all of it. On Linux, install them from the distribution.

### How are secrets and signing handled, and what never lands here?

The base holds no secret, no identity and no hostname. Each of those comes from the private layer:

- **Commit identity and signing** come from `~/.dotlocal/gitconfig`, which the private layer writes.
  With no private layer, commits carry no configured identity.
- **Secrets** stay in the private layer's own store. The base supplies only mechanisms that read
  them: `sops-key-loader`, for example, loads a machine's SOPS decryption key on Linux from a
  credential that the owner encrypted on that machine.
- **Two hooks run on every commit, in every repository:**
  - `secret-scan` runs gitleaks over the staged changes, with a floor of rules that no repository's
    own configuration can weaken.
  - `leak-guard` refuses the domain's private terms (internal hostnames, project identifiers,
    paths into private notes) outside the repositories allowed to hold them. It runs on push as
    well. This repository's own pre-push hook also refuses a private key or the private layer's
    address. The guard passes everything until a domain lists its terms
    ([`docs/reference/private-layer.md`](docs/reference/private-layer.md#the-publish-guard)).

### Where do AI agents fit?

Most changes here are now made by Claude Code sessions working with me: 808 of the 882 commits since
the move to chezmoi carry an AI co-author trailer. The base configures the agent the same way it
configures the shell:

- **Operating standards** ([`dot_claude/CLAUDE.md.tmpl`](dot_claude/CLAUDE.md.tmpl)): rules every
  session loads, with the reasoning and the incident behind each one in
  [`dot_claude/standards/`](dot_claude/standards/). The first rule is *verify before asserting*: a
  passing check counts as evidence only after it has been seen to fail on a deliberate defect.
- **Skills** ([`dot_claude/skills/`](dot_claude/skills/), about thirty): procedures such as fault
  isolation, worktree handling and parking a session, loaded only when needed.
- **A settings merge** ([`dot_claude/modify_settings.json.tmpl`](dot_claude/modify_settings.json.tmpl)).
  Claude Code writes its own settings file at runtime, so the base merges its keys into the live file
  instead of replacing it.
- **Sandbox grants**: each base tool that a sandboxed agent session runs gets only the access it
  needs, with the reason recorded beside it
  ([`docs/reference/sandbox-grants.md`](docs/reference/sandbox-grants.md)).
- **A session fleet** (`fleet-canonicals`): canonical sessions, one per project, plus a director
  session that coordinates them. Each writes a handoff when it stops, so its successor starts with
  full context ([`docs/reference/fleet-sessions.md`](docs/reference/fleet-sessions.md)).
- **Always-on context on a budget.** Everything loaded into every session costs tokens on every
  request, so `context-footprint` measures it against a budget, and each tool's always-on entry is
  one line in [`dot_claude/tooling.md`](dot_claude/tooling.md), with its full entry read only on
  demand.

None of this is needed to use the shell, editor or git configuration. A machine that skips an agent
skill lists it in chezmoi's `skipSkills` data.

### Why do tests guard every apply? Isn't that slow?

An apply rewrites a machine that is in use. A broken `~/.zshrc` breaks every new terminal, and a
broken git hook refuses every commit in every repository. So the suites run before anything is
written, and a failure stops the apply with the live configuration untouched:

| When | What runs |
| --- | --- |
| every commit to this repository | the fast suites, for what the commit touches |
| before a change lands on `main` | every suite |
| every apply, before writing | every suite; a failure refuses the apply |
| every apply, after writing | every suite again, uncached and in the background; a failure raises an alert |
| nightly, where enabled | every suite uncached, plus mutation tests and an audit of each suite's declared inputs |

Nx keeps this affordable: it replays a suite from its cache when none of the files the suite reads
has changed, so an apply re-runs only the suites a change affects. Two applies on my Linux machine
on 2026-12-02, from its apply ledger: one where all 118 suites had to run took 79 seconds before
writing, and one for a small change ran 9 suites, replayed the other 109, and took 22 seconds. The
after-apply run does not block; it takes about 2 minutes there, and has taken over ten minutes on
the managed work Mac.

[`tests/coverage.map`](tests/coverage.map) maps every tracked file to the suites that cover it, and
a file that no line claims is refused at commit.

### How do I try it safely, or take one piece?

- **To read before running anything:** `chezmoi diff` shows exactly what an apply would change.
- **On a machine that already has configuration:** use the guarded flow in
  [`setup/README.md`](setup/README.md). `setup/chezmoi-safe-apply` lists every file an apply would
  overwrite, backs each one up to `~/.bootstrap-backups/<time>/`, shows the diff and asks before
  applying.
- **To take one piece:** most pieces are plain files, readable without chezmoi. Copy the file, or
  start from the idea in the next section. For a migration of your own tooling one job at a time,
  see [`docs/reference/replacing-your-own-tooling.md`](docs/reference/replacing-your-own-tooling.md).
- **To stop using it:** `chezmoi purge` removes chezmoi's own configuration, state and source, and
  leaves every deployed file in place as an ordinary file (`chezmoi-overlay purge` does the same for
  the private layer).

### What does it cost to keep up?

The real cost is drift between machines, not editing. A change pushed from one machine reaches
another only when that machine pulls and applies, and nothing announces that it has not. Three
habits address that:

- **I apply both layers in full, on every machine, every time,** so "what is deployed where" has
  one answer: the pushed head. A targeted apply of a few files leaves that question unanswerable.
- **[`CHANGELOG.md`](CHANGELOG.md) is not a commit log.** It lists only what an adopted machine has
  to act on, and marks **ACTION** where a private layer must change too, because the base propagates
  on its own and a private layer does not.
- **`apply-status`** reads each machine's apply ledger: whether the last apply was refused or
  deployed, and how the run after it ended.

### Isn't this over-engineered?

For most people, yes, and the opinionated parts above are the place to stop. Much of it was added
after a specific failure, and the standards record the incident beside the rule (the "Measured"
notes in [`dot_claude/standards/`](dot_claude/standards/)). The setup assumes one person running
several machines and several AI agents at once. In that situation, an unnoticed leak or a silently
broken machine costs more than the checks do.

### What happens when it breaks?

- **A refused apply** writes nothing. Its report is kept in
  `~/.local/state/dotfiles/pre-apply-<time>.log`, and `apply-status` shows the refusal.
- **An after-apply failure** calls the machine's alert hook (`~/.config/dotfiles/alert`) and is
  recorded in `~/.local/state/dotfiles/post-apply.last`.
- **To roll back,** revert the change in the source and apply again; the source is a git repository.
- **A machine weeks behind** should not apply in one step: the `dotfiles-update` skill walks the
  changelog entries since its last apply first.

## Ideas you can take without the rest

| Idea | What it solves | Where it lives |
| --- | --- | --- |
| **A public base and a private layer** as two separate repositories | publishing your configuration without leaking it | [`architecture.md`](docs/reference/architecture.md), [`overlay-skeleton/`](overlay-skeleton/) |
| **Four kinds of seam** and a rule that every base file works without them | a private layer always knows where to plug in | [`private-layer.md`](docs/reference/private-layer.md) |
| **Tests that gate every apply**, cached so they stay fast | a broken change never reaches the live machine | [`tests/`](tests/), `tests/pre-apply.sh` |
| **A leak guard** for your own private vocabulary, on every commit and push | internal names and identifiers staying out of public repositories | `private_dot_local/bin/executable_leak-guard` |
| **Git hooks configured once**, in `~/.gitconfig`, running in every repository | a secret scan that cannot be forgotten on a fresh clone | [`dot_gitconfig`](dot_gitconfig) |
| **Agent standards kept as versioned files**, each rule with its reason | agent behavior that is reviewable, diffable and the same on every machine | [`dot_claude/`](dot_claude/) |
| **Merging into a file an application also writes** | managing settings without fighting the app | [`dot_claude/modify_settings.json.tmpl`](dot_claude/modify_settings.json.tmpl) |
| **Tested tools in place of runbooks**: a procedure done a second time becomes a tool | steps that are never skipped or done differently on another machine | [`dot_claude/standards/working-style.md`](dot_claude/standards/working-style.md) |
| **A changelog of actions, not commits** | a machine that knows what it must do after a pull | [`CHANGELOG.md`](CHANGELOG.md) |
| **A list of shell scripts that only shrinks** | a gradual move to one language without a big rewrite: a new tool is Python, and `tests/test-no-new-shell.py` refuses a shell script not on the list | [`tests/shell-allowlist.txt`](tests/shell-allowlist.txt) |

## What's inside

| | |
| --- | --- |
| 🐚 **Shell** | zsh with oh-my-zsh, tmux, and a prompt that tags which machine you are on; Ghostty, and sway, Hyprland or i3 on Linux |
| ✏️ **Editor** | Neovim on LazyVim, with diagram, PDF and LaTeX rendering |
| 🌿 **Git** | delta, shared defaults, and hooks that run in every repository: a secret scan, the leak guard, an American-spelling check, a repository's own tracked gates, and a co-author trailer for commits an AI agent made |
| 🤖 **Claude Code** | the operating standards, the settings merge, sandbox grants for the base's own tools, a status line, and about thirty skills |
| 🧰 **Tools** | about seventy: linters for docs, comments, decision records, agent context files and work registers; doctors for a machine's private layer, its git hooks and its agent memory; a knowledge-base CLI; worktree and checkout helpers; the session-fleet launcher; and instruments that time iteration loops (`loop-time`) and check what a Claude Code build actually does (`seam-probe`). The full list is [`dot_claude/tooling.md`](dot_claude/tooling.md) |
| ✅ **Tests** | a suite per tool and script, run through Nx at the five points in the table above |

Most tools are Python 3: the standard library alone, or a `uv run --script` with pinned
dependencies. The rest, mostly hooks and thin wrappers, are shell.

## Getting started

**A fresh machine:**

```sh
chezmoi init --apply jeremyhofer/dotfiles
```

chezmoi asks for the domain (`personal` or `work`) and the private layer's address (leave it blank
for none), applies the base, then clones and applies the private layer.

**A machine that already has configuration:** follow [`setup/README.md`](setup/README.md).

**Starting your own private layer:** `sh setup/scaffold-overlay <dir>` copies
[`overlay-skeleton/`](overlay-skeleton/) with a stub for every piece, and `sh setup/overlay-doctor`
reports what is still missing.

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
dot_*  private_dot_local/   deployed to ~ (chezmoi source-state names); the tools are private_dot_local/bin/
private_Library/            macOS LaunchAgents for the base's background services
run_*                       steps chezmoi runs before and after writing the files
.chezmoitemplates/          shared template fragments, named <topic>.<scope>
.chezmoidata/               data the templates read, such as the base's sandbox grants
docs/                       architecture and reference
setup/                      adoption and audit tools, run from the checkout
overlay-skeleton/           what a new private layer starts from
tests/                      the suites; tests/apply-suites.py runs them, tests/coverage.map maps them
tools/nx/  nx.json          how Nx turns each suite into a cached task
mise.toml  package.json     the Node pin, and Nx
loops/                      workloads that loop-time measures from this checkout
```

**Further reading:** [`docs/README.md`](docs/README.md) indexes every reference page: the private
layer's seams, the session fleet, the repository manifest, sandbox grants, the knowledge base and
repository layouts. Working on the repository itself, as a person or an agent:
[`AGENTS.md`](AGENTS.md) has the rules, the commands and where to read first.
