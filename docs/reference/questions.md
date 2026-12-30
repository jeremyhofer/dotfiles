# Questions people ask

Longer answers to the questions the [README](../../README.md) leaves open. A figure carries the
date it was read.

## What is it, and who is it for?

It configures my machines: a Linux workstation and a Mac at home, and a managed Mac at work. One
base serves all three, and each domain (home and work) adds its own private layer. A machine with
only the base still works, just without anything private.

You can apply the base as it is, and [`overlay-skeleton/`](../../overlay-skeleton/) is a starting point
for a private layer of your own, but it's only been run on my machines, with my choices.

## Why chezmoi, and why a separate private layer?

The repo moved from GNU stow to chezmoi in June 2026. Templates, scripts before and after an apply,
merging into files an app also writes, and a second chezmoi instance for the private layer are the
features this depends on. The private layer is a separate repo, so a private file is never in this
tree to be committed by accident. Base files read private data through five kinds of seam, listed in
[`architecture.md`](architecture.md), and every base file works when the private
layer supplies nothing. Decisions 3 and 4 in [`decisions.md`](decisions.md) have the
rest.

## What runs on which machine?

| | Linux | macOS |
| --- | --- | --- |
| Shell, editor, git, agent configuration, tools | yes | yes |
| Window managers (sway, i3), Xorg files | yes | skipped |
| Background services | systemd user units | LaunchAgents ([`home/private_Library/`](../../home/private_Library/)) |
| System packages | the distribution's package manager. Developed on Arch, other distributions untested | Homebrew, from the [`Brewfile`](../../home/dot_homebrew/Brewfile) through `setup/bootstrap-mac.sh` |

On a machine whose config sets `installFoundation = false`, `setup/bootstrap-mac.sh` doesn't install the
Xcode command-line tools or Homebrew, since a managed machine installs those its own way.

## What does a machine need installed?

1. chezmoi and git 2.54 or later. Git 2.54 added configured hooks, which run in every repo with no
   per-clone install. Older git ignores them without a warning, so the secret scan and leak guard
   below silently don't run.
2. `gitleaks`, `codespell` and mikefarah's `yq` for the commit hooks. A hook whose tool is missing
   refuses the commit.
3. Python 3, `uv`, and the Node version [`mise.toml`](../../mise.toml) pins for the test suites that run
   around each apply. Until these are installed, a first apply skips the suites and says so.

On a Mac, `setup/bootstrap-mac.sh` installs all of it. On Arch:

```sh
sudo pacman -S chezmoi git gitleaks codespell go-yq python uv mise
```

Arch's `yq` package is a different program. The hooks need `go-yq`.

## How are secrets and signing handled?

The base holds no secret, no identity and no hostname. Commit identity and signing come from
`~/.dotlocal/gitconfig`, which the private layer writes, and secrets stay in the private layer's own
store. Two hooks run on every commit in every repo: `secret-scan` runs gitleaks with a floor of
rules no repo config can weaken, and `leak-guard` refuses a domain's private terms (internal
hostnames, project ids, paths into private notes) outside the repos allowed to hold them, on push as
well. The guard passes everything until a domain lists its terms
([`private-layer.md`](private-layer.md#the-publish-guard)).

## Where do AI agents fit?

Claude Code sessions make most of the changes here: 808 of the 885 commits since the move to chezmoi
carry an AI co-author trailer, as of 2026-12-02. The base configures the agent from versioned files:

1. A start file: about thirty numbered rules that every session loads, in
   [`home/.chezmoitemplates/claude-start-file.md`](../../home/.chezmoitemplates/claude-start-file.md) and deployed as
   `~/.claude/CLAUDE.md`. The first is to check a claim yourself before you state it. A machine's data fills
   some lines and switches others off ([`private-layer.md`](private-layer.md#the-start-file)).
2. Skills in [`home/dot_claude/skills/`](../../home/dot_claude/skills/), about thirty procedures loaded only when a
   situation calls for one.
3. A settings merge, since Claude Code writes its own settings file at runtime.
4. Sandbox grants: each tool gets only the access it needs, with the reason written beside it
   ([`sandbox-grants.md`](sandbox-grants.md)).
5. A session fleet: long-lived sessions, one per project, that hand off to a successor when they
   park ([`fleet-sessions.md`](fleet-sessions.md)).

The shell, editor and git config work without any of it, and a machine can skip any agent skill
through chezmoi's `skipSkills` data.

## Why do tests guard every apply? Isn't that slow?

An apply rewrites a machine in use. A broken `~/.zshrc` breaks every new terminal and a broken git
hook refuses every commit in every repo. So the suites run before anything is written, and a failure
stops the apply with the live config untouched:

| When | What runs |
| --- | --- |
| every commit | the fast suites for the staged files |
| landing on `main` | every suite |
| before each apply | the fast suites and the critical slow ones. A failure refuses the apply |
| after each apply | the other slow suites, uncached, in the background. A failure raises an alert |
| nightly, where enabled | on the commit last applied there: every suite uncached, plus mutation tests and an audit of each suite's declared inputs |

Nx replays a suite from its cache when none of the files the suite reads has changed, so an apply
runs only what a change can break. On 2026-12-02, an apply of a small change on my Linux workstation
ran 9 suites, replayed 109 and passed in 22 seconds. The suites after the apply took 119 seconds.
Both figures are from that machine's apply ledger. Each machine has a time budget, and slow suites
get made faster instead of skipped ([decision
6](decisions.md#6-tests-gate-every-apply)).

## How do I try it safely, or take one piece?

1. To see what an apply would change: `chezmoi diff`.
2. On a machine that already has config: follow [`setup/README.md`](../../setup/README.md).
   `setup/chezmoi-safe-apply` lists every file an apply would overwrite, backs each one up to
   `~/.bootstrap-backups/<time>/`, shows the diff and asks before applying.
3. To take one piece: most pieces are plain files, readable without chezmoi. Copy the file, or start
   from one of the [ideas in the README](../../README.md#ideas-you-can-borrow).
   [`replacing-your-own-tooling.md`](replacing-your-own-tooling.md) covers moving
   your own tooling over one job at a time.
4. To stop using it: `chezmoi purge` removes chezmoi's own config, state and source and leaves every
   deployed file in place (`chezmoi-overlay purge` does the same for the private layer).

## What does it cost to keep up?

The main cost is drift between machines. A change pushed from one machine reaches another only when
that machine pulls and applies, and nothing tells you it hasn't. So I always apply both layers in
full on every machine, and every machine runs the pushed head. [`CHANGELOG.md`](../../CHANGELOG.md) lists
only what an adopted machine has to act on, marked **ACTION** where a private layer has to change
too. `apply-status` reads each machine's apply ledger.

## What happens when it breaks?

1. A refused apply writes nothing. Its report is kept in
   `~/.local/state/dotfiles/pre-apply-<time>.log`, and `apply-status` shows the refusal.
2. A failure after an apply calls the machine's alert hook (`~/.config/dotfiles/alert`) and is
   recorded in `~/.local/state/dotfiles/post-apply.last`.
3. To roll back, revert the change in the source and apply again.
4. A machine weeks behind shouldn't apply in one step. The `dotfiles-update` skill walks the
   changelog entries since its last apply before applying.

