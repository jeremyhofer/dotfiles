# The decisions behind these dotfiles

I've ordered these from the OS up to the AI agents that make most of the changes here now. The
[README](../../README.md) has the short version.

## 1. Arch on my own machines, macOS where I need it

My personal machines run Arch Linux. I run Arch to learn how the system fits together, and I already
had a hardened install I understood end to end: full-disk encryption, Secure Boot with my own keys,
and btrfs snapshots. There are Macs in the mix too, one at home and a managed one at work, so
everything in this repo has to work on macOS as well.

What else I looked at: CachyOS and the other Arch derivatives, the immutable distributions (Fedora
Silverblue, openSUSE Aeon and similar), NixOS, and the traditional stable ones like Debian and
Fedora. The immutable distributions and NixOS each bring their own way of managing the whole system,
and I didn't want to change how every machine is managed at once. CachyOS mostly offers tuned
defaults, and I'd rather set those up and own them myself. Nix is still on my list, as an experiment
on a spare machine and not on the ones I use every day.

System packages sit underneath the dotfiles. On Arch they're declared with konfigkoll in a separate
system repo, and on macOS the base ships a [`Brewfile`](../../home/dot_homebrew/Brewfile) that `setup/bootstrap-mac.sh` runs
through Homebrew Bundle. I went with one tool per OS. Ansible could cover both, but it's imperative
and handles the AUR poorly.

What it costs: two package tools to learn. konfigkoll is young, has one maintainer and can't install
AUR packages, so those go through a small `yay` recipe. I haven't turned on its full apply yet,
since it removes any package that isn't declared, so for now I install with pacman and add the
declaration by hand. Keeping konfigkoll long term is still an open question.

## 2. zsh, tmux and Neovim

Neovim is a hard requirement for me, on LazyVim. zsh with oh-my-zsh is the shell, and tmux is where
my real multiplexing happens. I like keyboard-driven window management, but more than 95% of the
time my splits are tmux panes, so the window manager is a soft preference.

On Linux the window manager is sway on Wayland, started from the login shell through uwsm with no
display manager. i3 on X11 stays installed as a break-glass session. I picked sway for i3 muscle
memory and the same config style I've used for years. niri has better fractional scaling and KDE
Plasma has the better HDR and accessibility story, so those stay on the list as experiments. The
terminal is Ghostty, picked over kitty and WezTerm for native Wayland with correct HiDPI and a
native macOS build. kitty-protocol images don't pass through tmux, so inline images in Neovim only
work outside it.

Where shell configuration goes took the most thought. zsh reads different files for login,
interactive and non-interactive shells, and things kept breaking in whichever context skipped the
file they lived in, `ssh host cmd` and AI agents most of all. So there's a rule:

1. `.zshenv` holds every exported variable, PATH included. Every zsh reads it, so it has to be fast
   and print nothing.
2. `.zprofile` is for login actions only, like starting the graphical session.
3. `.zshrc` is the interactive side: prompt, aliases, completions, history.
4. `.zlogin` and `.zlogout` are unused on purpose.

Values the desktop session needs too, like `SSH_AUTH_SOCK`, are defined once in chezmoi data and
rendered into `~/.zshenv` and `~/.config/environment.d/` at apply time. I looked at having `.zshenv`
parse `environment.d` at runtime (Linux only, and slower on every shell start) and at keeping two
copies with a lint to catch drift (that only catches drift after the fact). Rendering it at apply
time needs a little template machinery.

## 3. chezmoi over GNU stow

The repo started in 2020 as plain files, moved to GNU stow in late 2021 and to chezmoi in June 2026.
stow only makes symlinks. Once I needed one source to render differently per OS and per machine,
secrets pulled in at apply time and scripts around an apply, I'd outgrown it.

What else I looked at: yadm, dotbot, rcm, vcsh and a bare git repo all cover less of that list. Nix
home-manager would give me the strongest reproducibility of anything, but Nix isn't allowed on my
work machine and I wanted one toolset everywhere, so it was out.

The chezmoi features this setup depends on:

1. Templates, so one source renders by OS and machine.
2. `run_` scripts before and after an apply. The tests and the service reloads hook in there.
3. `modify_` scripts, which merge into a file an app also writes, like Claude Code's
   `settings.json`.
4. Externals fetched as archives (oh-my-zsh, the tmux plugin manager, a skill), each pinned to one version
   and its SHA-256. chezmoi installs from a cache folder, and without a checksum it installs whatever
   stands there. Archives and not git clones, so a git URL rewrite can't make a fetch need a key.
5. A second instance with its own source, config and state. That's the private layer (next section).

What it costs: chezmoi copies files into place, so I edit the source and apply. An edit to a
deployed file gets overwritten by the next apply. Apps that rewrite their own config need `create_`
or `modify_`. And an apply rewrites a live machine, which is what the tests in section 6 are for. If
you want out, `chezmoi purge` removes chezmoi's own state and leaves every deployed file in place.

## 4. A public base and a private layer

I wanted to publish my dotfiles without leaking anything, and to run the same base at home and at
work. The base has the mechanisms: shell startup, the git hooks, the agent settings merge. My
signing identity, hosts and project list go in the private layer. There's one private layer per
domain (home, and one per employer).

A file goes in the base unless it has one of five reasons to be private: it's a secret, an identity,
infrastructure only that domain has, the domain's internal identifiers, or the domain's own context.
A mechanism that needs private data gets split. The mechanism lives here and the data reaches it
through one of four seams:

1. a fragment file under `~/.dotlocal/`, like `~/.dotlocal/gitconfig`, which `~/.gitconfig` includes
   last so it can override any key
2. chezmoi data, like a machine's switches
3. a repository manifest listing my repos and what each one needs
4. an environment variable with a default

A machine that behaves differently gets a switch named for what changes (`machineSnapshot`,
`trustCheck`), never a test of which domain it's in. A domain test says only that something
differs; a switch says what, and a second machine that wants the same thing sets the same switch
without joining a domain. It also keeps this public source from describing what any one domain does
differently. A switch for something invasive, like the 15-second process sampler or adding a
certificate authority to the trust stores, is off until a machine turns it on. An ordinary one is on
until a machine turns it off.

Every base file has to work when the private layer supplies nothing, so a machine with only the base
is a complete, generic machine. [`private-layer.md`](private-layer.md) documents every seam.

The private layer is a second chezmoi instance, run with the `chezmoi-overlay` wrapper. My first
version was a private repo cloned into `~/.dotlocal` as a chezmoi external, with a hand-written
deploy script, no templating and two clones I could edit by mistake. I replaced it in the first week
on chezmoi. I also ruled out a git submodule, since `.gitmodules` would publish the private repo's
URL. Keeping two repos means a private file isn't in this tree at all, so it can't be committed here
by accident.

What it costs:

1. A wrapper, a second config and a second state database, plus the rule that the two layers never
   manage the same file. `setup/overlay-doctor` reports any file they share.
2. The base can't push a change into a private layer. When one has to follow, `CHANGELOG.md` says so
   in an ACTION entry.
3. Every new domain needs its own layer. `setup/scaffold-overlay` starts one from
   `overlay-skeleton/` and `overlay-doctor` reports what's still missing. I picked that over a sync
   tool copying the shared parts into every private layer, which would have brought back the drift I
   was trying to get rid of.

## 5. Git hooks that run in every repository

The checks I can't afford to skip run as git configured hooks, declared once in
[`dot_gitconfig`](../../home/dot_gitconfig). Git 2.54 added these: hooks defined in config that run in
every repository with no per-clone install. On every commit:

1. a secret scan, gitleaks over the staged changes
2. a leak guard that refuses my private terms (internal hostnames, project ids, paths into private
   notes) outside the repos allowed to hold them, on commit and again on push
3. an American-spelling check on added markdown lines and commit messages, in my own repos only
4. a general typo check, codespell's default dictionaries on the lines a commit adds, in my own
   repos, skipping any paths a repo hands to cspell instead
5. a size limit on staged files, 500 KB unless the repo sets its own
6. lockfile-lint on any npm lockfile the commit changes, run from the repo's own install
7. a refusal of leftover conflict markers, on commit and again on push
8. the repository's own tracked gates, from its `.githooks/` or `.husky/` directory

Every repo gets the same set, so a check I call standard doesn't depend on whether a repo remembered
to wire it. The checks that need Node run from the repo's own lockfile, so a repo with no Node never
needs one for a hook.

My first version was a global `core.hooksPath` pointing at a dispatcher script that ran the guard,
then chained to the repo's own hook. It worked until a repo set its own `core.hooksPath`, which
quietly replaced mine. In one day I found two repos where the guard had been off for who knows how
long, and I found both by accident. Git doesn't warn you when `core.hooksPath` points at a directory
that doesn't exist, it just runs no hooks. I patched in a second route through husky next, then
measured that husky only runs its init script for hook events the repo defines, so a repo could be
guarded for one event and unguarded for another. With configured hooks, a repo's own
`core.hooksPath` doesn't bypass the global hooks, measured on git 2.55.

What else I looked at: lefthook, pre-commit, simple-git-hooks, overcommit, git templates and
gabyx/githooks. None of them runs regardless of what a project declares, and most install themselves
as `core.hooksPath` and inherit the same override problem. Server-side scanning only catches a
secret once it's already in local history.

The secret scan runs gitleaks twice, first with a floor config that holds gitleaks' default rules and
a few of our own, then with the repo's own config if it has one. The floor is there because a repo
config that defines its own rules without `useDefault = true` replaces the defaults entirely. I tested it with an age
private key, which passed under such a config and was refused under the floor. The scan takes about
30 ms on a 40-file change.

A merge is scanned only for the lines it adds against every parent. gitleaks compares the staged
tree with HEAD, which in a merge is only the first parent, so merging a long-lived branch re-scanned
everything that branch had added. Real merges were refused for test fixtures that were already on
main, and people switched the hook off to get past it, which is worse than any finding. Now, when
MERGE_HEAD exists, a finding stands only if its line is also new against every merged commit. A
conflict resolution is different from every parent, so it's still scanned. I accepted that content
a parent carries without ever having passed the hook isn't re-scanned at the merge; that's the
other branch's commit hook's job. The filter fails closed on anything it can't work out, including a
finding on a line its own reading of the diff doesn't show as added.

A finding that isn't a secret can be allowed by fingerprint from outside the repository too: the
private layer can ship a `gitleaksignore` per project, so an upstream or client repository, or a
project with many worktrees, doesn't have to carry the file. It's keyed by the main worktree's path
relative to my home directory rather than by the remote URL, because the path is the same across
worktrees and across my Linux and Mac layouts, and a repository can't borrow another project's
allowances by changing its own remote. That keying is provisional. Every run that uses the file says
so, and it only lists fingerprints, which name a file, a rule and a line.

The same directory can also switch whole rules off in named paths, for projects whose fixtures hold
too many fake keys to list one by one. Each entry names rules, path globs and a reason, and the
hook refuses an entry that says "all rules", uses a wildcard rule, has a glob that could match the
whole repository, or carries a value regex, because I wanted allowances to name places, never
values. It applies to the floor scan only, through a config generated for the run that extends the
floor with gitleaks' rule-scoped allowlists. A gitleaks that didn't understand the rule scoping
would switch every rule off in those paths, so each run first plants a fake secret of another rule
there and refuses unless gitleaks still finds it. The file is JSON rather than TOML because the
helper has to run on the Mac's system Python 3.9, which can't read TOML.

What it costs:

1. Older git ignores configured hooks without a warning. macOS ships an older git, so on a Mac the
   Homebrew git has to come first on PATH. `hook-doctor` checks each worktree once a day by running
   every hook against a clean change and a planted one.
2. One deliberate local setting can switch a hook off. I accepted that, and `hook-doctor`'s probe
   catches it.
3. gitleaks and codespell become requirements for committing. If one is missing, the commit is
   refused. So does lockfile-lint in any repo with an npm lockfile: it has to be one of that repo's
   dev dependencies, or a commit that changes the lockfile is refused.
4. A merge doesn't re-scan what it brings from a parent, a fingerprint allows whatever that rule
   finds on that line, a later, real secret included, and a rule allowance does the same for every
   file its globs match. All three are the price of not having people turn the scan off, and every
   allowance prints itself on each commit it applies to.

## 6. Tests gate every apply

An apply rewrites a machine I'm using. A broken `~/.zshrc` breaks every new terminal and a broken
git hook refuses every commit in every repo. So test suites run before chezmoi writes anything, and
a failure stops the apply with the live config untouched.

Every tool and script has a suite in [`tests/`](../../tests/), and Nx runs each suite as a cached
task. Nx is only a test cache here. A suite replays its last pass when none of the files it reads
has changed, so an apply runs the suites a change can break and replays the rest.
[`tests/coverage.map`](../../tests/coverage.map) says which files each suite reads, and a tracked
file no line claims is refused at commit.

| When | What runs |
| --- | --- |
| every commit | the fast suites for the staged files |
| landing on `main` | every suite, cached |
| before each apply | the fast suites, plus the slow ones a working machine can't do without (the apply itself and launching agent sessions). A failure refuses the apply |
| after each apply | the other slow suites, uncached, in the background. A failure raises an alert |
| nightly | on the commit last applied there: every suite uncached, plus mutation tests and an audit of each suite's declared inputs |

Until December 1 every suite ran before every apply and again after it. Over two weeks in late
November the median wait before an apply was 1.4 minutes on my Linux workstation and 1.8 on my home
Mac. The cold runs were the problem: 19 minutes at worst on the workstation, and over 50 minutes on
my managed work Mac catching up about 220 commits, where suites ran 9 to 21 times slower than at
home. That's not acceptable for something I run several times a day.

Now each machine has a time budget: 2 minutes for a warm run before the apply, 5 for a cold run or
any run after it, 120 seconds for one suite. Going over budget is logged as a finding, and the fix
is a faster suite. No test is removed, skipped or weakened to fit the budget, but a slow suite can
be split, and slow suites nothing depends on right away moved after the apply. On 2026-12-02 a small
change on my workstation ran 9 suites, replayed 109 and passed the gate in 22 seconds. The run after
the apply took 119 seconds.

A machine can also leave a slow suite out of the run after the apply, by listing it under
`postApplySkip` in its own config, when nothing on that machine needs the suite right away. It's a
switch like the others in section 4: the base never checks which machine it's on. What runs before
the apply stays the same on every machine.

What else I looked at: dropping the check before the apply entirely, but when tools used Python
syntax my work Mac's Python couldn't load, that check refused every apply there instead of deploying
them. I also looked at a remote Nx cache shared across machines. That's one more service to run and
secure, a pass on one machine would stand in for another's run, and my work Mac can't reach home
services anyway.

What I gave up: a failure in a suite that runs after the apply is found after deploying. A break
across tools shows up at landing instead of at commit. And a suite that reads a file it didn't
declare can replay a stale pass. The nightly audit catches that the night after the commit is applied. I judged that risk
low.

## 7. mise for runtimes and project environments

mise installs and selects each repo's runtimes and loads its per-project environment. It replaced
fnm for Node and direnv for environment variables in November 2026.

fnm and direnv both hook an interactive shell's `cd`, and an agent's shell never runs those hooks.
Claude Code's Bash tool runs from a snapshot of the shell taken at launch. I caught a session
running Node 26 in a repo pinned to 24. mise works through shims, small launcher stubs on PATH, so
every context gets the repo's pinned version: terminals, agent sessions, systemd timers, editors. No
`mise activate` and no shell hook.

Along with it:

1. One Node release across all my active projects, pinned exactly (26.13.0 today) with 26 as the
   floor, and the projects move together. Before that a full gate ran 23 minutes under the wrong
   Node and failed on a changed SBOM.
2. Python has a floor of 3.15 and a pin of 3.15.2. At home mise installs Python too, and uv handles
   packages and virtualenvs on top of it.
3. Per-project secrets moved out of `.envrc` files into SOPS-encrypted files mise reads. Two of my
   three `.envrc` files held plaintext secrets, eight in all. mise decrypts them through the
   external `sops`, because its built-in decrypter can't read a file encrypted to a post-quantum age
   key, the kind age 1.4.0 makes by default. A machine whose secrets come from another store turns
   SOPS off (`sopsSecrets = false`).
4. At home, repos without Nx define mise tasks instead of `just` recipes. In an Nx repo Nx is the
   only task runner, and mise doesn't wrap it.

What else I looked at: keeping fnm and direnv and giving each repo a pinned PATH in its Claude Code
settings (a full PATH per repo, rewritten on every pin change, and it covers Claude Code and nothing
else). mise next to fnm and direnv (two version managers on one PATH, and mise's docs call running
it with direnv unsupported). asdf or Volta (not what work uses, and Volta is JavaScript only).

What it costs: mise does a lot, has one dominant maintainer and releases every day or two. I don't
pin mise itself. It follows the package manager, with a minimum version and a test suite at every
apply. Its trust model needs care, as mise runs a project's `[env]` code: `mise trust` on a file
trusts its whole directory, so each repo opts in through my manifest instead of me trusting by hand.
Some settings only take effect from `miserc.toml` even though `mise settings get` reports them from
a drop-in, and that cost me time. `just` isn't gone yet, a few justfiles still need porting. The
base also keeps the fnm and direnv hooks as a fallback for a machine that hasn't switched
(`miseActive` unset in its chezmoi data).

## 8. Python over shell for tools

New tools are Python, standard library only. A test suite may be a single-file `uv run --script`
with exact pinned dependencies. A deployed tool does not start through `uv`. Its environment would
come from `uv`'s cache, which a sandboxed session can write. A file planted there would run outside
the sandbox. Nine tools that did now start with `#!/usr/bin/python3 -I`: the system's Python, named
by its path, in isolated mode. That does not protect against a caller who controls the tool's
environment. Where that Python is too old to read TOML, those that need it hand
over once to the Python 3.15 that mise installed.
[`tests/test-no-new-shell.py`](../../tests/test-no-new-shell.py) refuses any new shell script, and the allowlist of existing ones only shrinks. It's at 103 today, down from 127 at the end
of November. Bootstrap steps that run before Python exists and thin wrappers that only exec another
program stay shell.

Why:

1. Process launches. On my managed work Mac an endpoint-security agent inspects every exec, at about
   14 ms of its CPU each. A shell tool forks for every `grep`, `sed` and subshell. The tools under
   test launched about 161,000 programs across my eleven heaviest suites, and about half came from
   one small shell tool that read my repo manifest. Ported, `fleet-repo check` went from 127
   launches to 4, and `kb lint` (a tool since retired) on a 40-record fixture from 1,455 to 2.
2. Portability. A GNU-only flag errors on a Mac's BSD tools, and `$(...)` turns the error into an
   empty string. One freshness check of mine refused every input on the Mac while its whole suite
   passed on Linux.
3. Correctness. The shell leak guard had silent passes, like invalid UTF-8 making grep treat the
   input as binary and match nothing. The Python port refuses those cases.

What else I looked at: keeping shell and batching the external calls (the forks were the shell's own
subshells and pipelines, batching doesn't touch those). A compiled Go or Rust binary: on my work Mac
a locally built binary paid 55 ms per launch, more than Python's 44, and it needs a toolchain and a
build on every machine.

What it costs: an interpreter start per call. Tools have to load on Python 3.9 since a fresh Mac's
`/usr/bin/python3` is Apple's 3.9, and a test refuses newer syntax. Each installed Python tool
names that Python, `/usr/bin/python3 -I`, so no `PATH` and no mise file chooses what it runs
on. A shim on `PATH` reads the repository's mise file, which a session can write. So
`hook-launcher` looks up no program on `PATH`, and `git-lockfile-lint` takes `node` from known
folders only.
The launcher runs a tool that asks `env` for `python3` on the system's Python. It refuses one that
asks `env` for anything else, one whose interpreter is no full path, and one not named by a full
path. It stays so that a private layer's hooks go on working, a provisional choice. Hooks still
start programs by bare names: `sh` in `dot_gitconfig`, `git`, `codespell` and others inside the
guards, and `python3` in the native `pre-commit`. The no-new-shell test stopped new scripts, but the old ones weren't ported until the work
Mac's apply ran for 50 minutes.

## 9. Tools instead of runbooks

If I do something a second time, it becomes a tested tool. The first run can follow a written
procedure, the second one builds the tool. A tool runs the same way on every machine, so no step
gets skipped or done differently, and it costs an AI agent far fewer tokens than re-reading a README
and retyping the steps. Until the tool exists, the run is called out as manual.

Three examples:

1. `hook-doctor`. After the guard outages in section 5, the first fix included a manual check. Both
   outages had already lasted through ordinary daily use, so a step someone has to remember wasn't
   going to hold. `hook-doctor` runs each guarded hook against a clean change and a planted one, per
   worktree, once a day.
2. `fleet-repo` replaced a written runbook for setting up a repo. It makes each repo on disk match
   its entry in my manifest.
3. `image-bump` replaced a nine-step, hand-run update of a pinned container image: release notes,
   digest, scan, migrations, backup, pin, deploy, check. The procedure lives in the tool, and each
   service has a small descriptor.

What it costs: each tool needs tests that have been seen to fail, and upkeep. The tool gets built
the second time I do the thing, which makes that run slower. "Second time" is a judgment call, and
nothing enforces it.

## 10. AI agents work under written standards

Most changes here are made by Claude Code sessions working with me: 808 of the 885 commits since the
move to chezmoi carry an AI co-author trailer, as of 2026-12-02. So the agent is configured like
everything else, from versioned files.

Guidance that every session needs goes in one short start file,
[`home/.chezmoitemplates/claude-start-file.md`](../../home/.chezmoitemplates/claude-start-file.md), which
[`home/dot_claude/CLAUDE.md.tmpl`](../../home/dot_claude/CLAUDE.md.tmpl) deploys as `~/.claude/CLAUDE.md`. Agents and subagents can ignore prose, so
anything that has to be obeyed goes in settings, the sandbox or hooks. Procedures go in skills,
which load by name when a situation calls for them.

The first rule, check a claim yourself before you state it, came out of thirteen false greens across
two of my projects in three weeks: a check counts as evidence only after it's been seen to fail on a
deliberate defect. Until 2026-12-17 the incident behind each rule was written beside it, in standards
files that every session also loaded; the start file keeps the rules and leaves the incidents to the
skills that need them.

Always-on context costs tokens on every request, so it's on a budget. `context-footprint` measures
it. In September a session loaded about 29,400 tokens, at 4 bytes a token, against a 25,000 budget.
At the 2.8 the tool now uses, that is about 42,000.

So rules moved out of the always-on set. A rule only goes always-on if its failure can't be noticed
from inside the task. Procedures that a situation announces go in skills. A domain's own rules go in
one file the start file imports last, or in none (`startFileImport = false`). A domain's knowledge base (since
retired) is no longer generated into a file every session imports.

What else I looked at: distributing config as Claude Code plugins (not available on my managed work
machine), copying config into each project (the drift I was trying to fix), and memory databases
like mem0 or Letta, where the database is the truth. I want plain files in git to be the source of
truth, with any index built on top of them.

What it costs:

1. Skills aren't reliably used. On a copy of my live config, `fault-isolation` was invoked in 1 of
   10 trials of a task written for it, and 10 of 10 once three rarely used skills left the listing.
2. Measuring agent behavior is hard to get right. I ran a benchmark of the always-on rules, and an
   audit found a grader artifact behind one of its results. Its numbers are withdrawn until I rerun
   it.
3. On my managed work machine, user hooks and denies are dropped. Skills still work.
4. Claude Code changes often, and behavior I rely on has to be checked again after updates. That's
   what `seam-probe` is for.

## 11. Sandboxes and least privilege for agents

Agents' shell commands run in Claude Code's sandbox, bubblewrap on Linux and Seatbelt on macOS. The
OS enforces the boundary for every command and its children, so a script an agent writes and then
runs is bounded the same as a direct command. Each tool gets only the access it needs, and every
grant is written down with its reason.

I tried inspecting command text first. My `rm` guard denied `rm -rf /etc/x` and allowed `bash
./cleanup.sh`, `make clean`, `python3 -c 'shutil.rmtree(...)'`, `find -delete` and `git clean -fdx`.
It had also been broken on macOS for months, three different ways. I kept it as a speed bump and
moved containment to the sandbox.

The sandbox policy itself comes from the private layer, since it names my paths. What the base ships
is the grants: [`home/.chezmoidata/sandbox-grants.toml`](../../home/.chezmoidata/sandbox-grants.toml) has one
row per tool and grant (32 rows, 28 tools today), each with a reason. A test refuses a base tool
that writes under `~/.local/state` or `~/.cache` without a row, and `sandbox-grants check` reports a
grant a machine is missing or one that has no effect.

A few details from setting it up:

1. The design sets `enabled`, `failIfUnavailable` and `allowUnsandboxedCommands: false` together.
   `failIfUnavailable` is the one not set yet. I turn it on last, once both machines are validated.
   It is a hard stop: on a machine with missing dependencies, no sandboxed command runs.
   With `socat` missing and `enabled: true` alone, a session wrote outside its directory without any
   notice, before Claude Code 2.1.328. Since 2.1.328, with `failIfUnavailable` unset, the next
   sandboxed command is refused, and the refusal says that the sandbox is off for the session.
2. Allow lists merge across settings scopes, so I put the boundary in deny rules.
3. Each project declares its live data paths in my manifest, and they're denied to every session,
   the owning project's included. Only the application, its scheduled jobs or me at a terminal touch
   them.

What it costs: the sandbox covers shell commands only. Claude Code's file edit tools rest on
permission rules, which are weaker. On Linux every Unix socket has to be allowed, or the ssh agent
and every git push fail. Some grants are ignored without an error, like a repo-level grant under an
admin-required sandbox. And the rules shift between Claude Code builds, so after an upgrade every
long-lived session gets refreshed.

## 12. A fleet of long-lived agent sessions

I run several long-lived Claude Code sessions, one per project, each with a name declared in my repo
manifest. A new process can take over the name and its work. When a session parks it writes a dated
handoff, and its successor starts from that file. A director session coordinates across projects and
brings me one consolidated set of questions instead of every session asking on its own.
`fleet-canonicals` runs all of it, see [`fleet-sessions.md`](fleet-sessions.md).

A sandboxed session can't start or stop sessions, so lifecycle changes go through a queue. A session
writes a request file, and a runner outside the sandbox (a systemd timer on Linux, a LaunchAgent on
macOS, every minute) checks it and runs it: the session has to be declared for this machine, the
request is under 10 minutes old, there are hourly limits, a working session is never stopped, and
starts are refused once weekly usage passes 85%.

I started by writing a scheduled resume for sessions that hit usage limits. Then I looked at a month
of data: 105 sessions, none ended by a usage limit, none filled its context, and 81% ended when I
stopped replying. The cost that mattered was cold cache reloads, where 0.6% of cache-write events
carried 33% of cache-write tokens. I deleted the scheduled resume. Now a session begins to park at the
high context level (25% of its window by default). It finishes its current step first, and a fresh one
picks up from the handoff (section 15, item 7).

What else I looked at for the queue: a sandbox exclusion for the lifecycle commands, a supervisor
that keeps sessions up, and me running every start and stop by hand.

What it costs: the queue is new code running outside every sandbox, on every machine, and the runner
can't authenticate who sent a request. It takes the sender's name from the file. Claude Code stops
an unattached background session after about an hour idle, so sessions without work go away. Each
standing session also draws on the same usage window. Some behaviors are still provisional, like how
the runner decides I'm attached to a session.

## 13. Worktrees for every parallel stream of work

`mani` syncs my repos from an explicit manifest and `worktrunk` (`wt`) manages worktrees. I've used
a large homegrown CLI that did both, and it grew opaque and hard to remember, so I didn't want to
build my own. Both are small single binaries with plain git underneath, easy to replace.

Each repo is a standard clone with its worktrees nested at `<repo>/.claude/worktrees/<branch>`, the
same directory Claude Code uses for its own. The rule for when to use one: isolate when more than
one writer may touch the checkout at once, or when landing has an outside effect like a deploy.
Running in the background or not doesn't matter. So a long-lived session edits its own checkout in
place, and the subagents it starts each get a worktree.

This took three layouts in under three months: a bare container with sibling worktrees, then a
standard clone with `.worktrees/`, then `.claude/worktrees/`. Most of the churn came from Claude
Code's sandbox. One release made commits fail in any worktree a session hadn't created or been
given.

What it costs:

1. Deleting a checkout deletes every worktree nested in it, unpushed work included. Never
   delete a worktree's directory by hand. A finished worktree stays, because a removal can start a
   program that the repository names.
2. The worktree directory has to be in the repo's `.gitignore`, or tools that walk the tree meet a
   second copy of the repo. Nx fails to load its plugins.
3. `chezmoi data` and `chezmoi execute-template` read `.chezmoidata` in every directory under the
   source root, a worktree's included. A worktree on an older base replaced the checkout's data. It
   happened on 2026-12-02, in a test suite that rendered from the live source root. The sandbox
   grants rendered one row short.
   - An apply never reads a worktree. Chezmoi's apply walks no dot folder except `.chezmoidata`,
     `.chezmoiexternals`, `.chezmoiscripts` and `.chezmoitemplates`.
   - So the suites render from a copy of the tracked files. A test that runs on each machine before
     each apply pins the skip.
   - The check before an apply refuses every nested data file an apply reads. That means nested data
     below a plain folder, below `node_modules` at any depth (`.chezmoidata*` names only), and at
     any depth below a `.chezmoidata/` folder. It also follows a `.chezmoidata` that is a symlink to
     a folder, because an apply reads the data under such a link. It lists the link on one line, with
     its target. A link whose target is missing
     makes chezmoi fail, and the check reports it as not read. It does the same for an unreadable file or
     folder in or below a `.chezmoidata/` folder or a plain folder. When the path passes through a link, it
     names the link and the path in the linked folder. A `.chezmoidata.<format>` name that links to a file is
     read, and so is a link to a file inside a `.chezmoidata/` folder. Each is listed with its target. A
     `.chezmoidata.<format>` that is a folder, or links to one, fails in chezmoi and is listed. The
     name is exactly `.chezmoidata.<format>`: `.chezmoidata.foo.yaml` reads as nothing (measured).

     The check prints no step and no command for any finding. It names the data, why chezmoi reads it, and
     each link that reaches it. It says once that nothing was changed, that a session works out the step, and
     what that session checks first. Those are a Git repository in the folder, a worktree or clone, a link
     into or out of it, and files that exist nowhere else. Until each is answered, the data is moved aside and
     not deleted. Names are printed quoted and escaped.

     The reason is that a wrong step can lose data, and a refusal with no step cannot. The check once printed
     steps. Every round of tests found new shapes of trees in which a printed step lost content. One run of
     4,000 random setups found 15. A read of the branch then found a worse case. Removing a data-named folder lost a
     repository that has no `.git` entry.

     The case is rare, and a session can work out the step when it comes up. Teaching the
     check each shape was not chosen, since that has no known end.

     The rule for links asks what each link reaches, and keeps no list of names. A template, the ignore list, a
     deployed file, a shortcut to a folder and the source root's own data link count the same. A link into or
     through a data-named folder counts. So does a link from outside into a worktree or clone that holds a
     finding.

     When the check cannot tell whether a link reaches the data, it lists that link too. That is a loop, a path
     it has no permission for and a path through `/proc`. It is also a link to a folder outside the checkout,
     and a folder it cannot list. A link from outside the checkout is not seen, and neither is a path written in a file. A root
     data link that reaches no nested data is a valid setup.

     The check goes on past what it cannot read, and names each such thing on a line of its own. It exits 1 when
     it prints a finding, 2 when it prints none and something was not read, and else 0.

     A `.chezmoiroot` that cannot be read, or is a dangling link, counts as not read. The check then walks from the
     checkout and skips the dot folders that every walk skips. It can list the data folder of the intended source
     root as nested. It finds nothing in a source root below a skipped folder. The exit is 1 with a finding, and
     else 2.

     Three known cases say less than is there:
     - A `.chezmoiroot` that names no folder hides every finding. The exit is 2.
     - A `.chezmoiroot` that is a folder is taken for none. The exit is 0 when nothing else is found, though
       chezmoi fails on it (measured).
     - A `.chezmoiroot` that is a named pipe is taken for none in the same way. Chezmoi hangs on it (measured).

     Inside a `.chezmoidata/` folder, a folder whose first dot-led name
     starts with `.chezmoi` makes chezmoi fail (measured). The check lists a link of that name. It lists a folder
     through the lines of its files, and on its own line when no file in it gets one. A symlinked subfolder
     inside a real `.chezmoidata/`, and a plain symlinked folder that holds data, are not read by
     chezmoi's data walk. Where they reach nested data, they count like any other link.
   - It refuses by name, not by effect. Some of what it lists chezmoi ignores, fails on, or reads with
     no change to the render. Its message says only that the file is chezmoi data below the source
     root, and names each file or folder.
   - It refuses a nested file with the same bytes as the checkout's file at the same relative
     path. Such a copy was measured to change an apply's result. One case is the root's
     `.chezmoidata.yaml` against its `.chezmoidata/` folder. The other is two files inside the
     root's `.chezmoidata/`. So no copy is passed as safe.
   - The check walks no dot folder except the four above, and starts from the folder a `.chezmoiroot`
     names.
   - All of this was measured on chezmoi 2.74.2.
4. On btrfs, `.claude/worktrees` is its own subvolume, so snapshots skip worktrees. The trade is
   that uncommitted work in a worktree can't be restored from a snapshot, so I commit early.
5. worktrunk has one maintainer and isn't 1.0 yet, so the version is pinned and I watch it.

## 14. A usage series is its own readout, priced by type

`fleet-readout trend` shows usage over days, weeks or months. These calls are provisional, made under
the standing direction to build what isn't a fork:

1. It is a verb of its own. `usage` is one window's readout, and a series of windows is a different
   one, with a different shape: a table, sparklines and a chart instead of fixed sections with judged
   slots.
2. Weeks start on the weekday of the plan's weekly reset, from the limit history, and on Monday when
   the history gives none. Months are calendar months. A bucket cut by the range is marked partial.
3. Cost is split four ways (fresh input, output, cache read, cache write), because the segments tell
   different stories: cache reads are nearly all the tokens and about half the estimated cost, output
   is a fraction of a percent of tokens and a sixth of the cost. Folding fresh input into output hid
   one of them.
4. A model with no price in the table is shown as unpriced and is never priced as another model. A
   wrong price that looks like a number is worse than a visible gap.
5. The report keeps each day's models (`days[].by_model`, each model's main and subagent counts, which
   add up to the day's), so each day is priced by its own models and cache writes at their own
   lifetime. A bucket's cost does not depend on the range it is viewed in, and a change in model mix
   over time shows up. An earlier version priced by each model's share of the whole range, which made
   one week cost $2,862 alone and $2,954 inside a 90-day range. Haiku is priced at its row for prompts
   up to 100,000 tokens, because the report cannot see prompt length per request; the table notes say
   so.

What it costs: the series is bounded by how long Claude Code keeps transcripts (90 days here), so month
by month shows about three months until the data is stored somewhere. The cost is a list-price
estimate on a flat-rate plan, so it measures relative effort, not spend.

## 15. A park that looks wrong warns, never refuses

Before a refresh, `follow` and `request refresh` weigh four signals that a seat parked far too early.
When two agree, they print one `PARK LOOKS WRONG` line. The `CHANGELOG.md` entry of 2026-12-20
lists them. These calls are provisional, made by the coordinating session on my request for a check:

1. It warns and never refuses. A seat that parks early on purpose is still refreshed, and a false
   alarm costs one line.
2. It takes two signals. (c) holds only with (b), and (d) only under the high level. So it prints
   for (a) with (b), or (a) or (b) with gate text. It also prints for (b) twice running. Each is
   common alone; together they point at a fault in the measure, not in the seat.
3. The measure rides in a sidecar file beside the request, never in the request. A runner not yet
   updated then serves the refresh instead of refusing it as malformed.
4. (c) compares with the seat's last refresh in the audit, whether or not that one recorded a
   measure. It counts short sessions, not early parks, so two early parks with nothing else do
   not warn. A refresh typed in a terminal is not in the audit, so it breaks no pair.
5. A handoff that `--stub` wrote is not weighed, because that seat wrote no park.
6. `fleet-wait` takes park lines from the audit, which only the runner writes. It keeps its mark
   in the reader's own requester folder. A seat can write its own results. Every seat can write
   the state folder. So a line or a mark in either could be forged.

7. (a) and (d) are read against the high level, where a park starts. They were read against the watch
   level before 2026-12-21 (`fleet-sessions.md`, "Context use"). On trial. The
   human decides on 2026-12-28. Until then this holds, and it holds after that day too until he has decided.

What it costs: the first park after an apply has no (c), since no earlier park was recorded. A
`fleet-wait` whose session has no resolvable name wakes only on a park served during that wait.
