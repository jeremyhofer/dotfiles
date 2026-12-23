---
name: sandbox-grants
description: Use when a sandboxed Bash command is refused a write, a command or a host — "Read-only file system", "Operation not permitted", EROFS, a `<sandbox_violations>` block — and the work genuinely needs that access, and whenever setting up, adding, moving, auditing or checking sandbox grants ("set up grants", "add a grant", "grant this path", `sandbox.filesystem.allowWrite`, `sandbox.excludedCommands`, `sandbox.network.allowedDomains`, `sandbox-grants check`, a MISSING, NO DIR or INERT line, overlay-doctor's Tier G). Covers deciding which kind of grant the work needs and the smallest one, where it belongs (the base's own data file, the domain's settings fragment, one seat's launch file; repository settings files are inert under a managed admin-required sandbox), how to add it so an apply does not revert it, and how to verify it with `sandbox-grants check`.
---

# Sandbox grants: which grant, where it goes, how to check it

Claude Code runs a session's Bash commands in a sandbox that writes only the working directories and
what settings grant. A **grant** widens it: a write path (`sandbox.filesystem.allowWrite`), a
command run outside the sandbox (`sandbox.excludedCommands`) or a network host
(`sandbox.network.allowedDomains`). This skill is the procedure; the reference, with the layers in
full, is `docs/reference/sandbox-grants.md` in the dotfiles base (`~/.local/share/chezmoi`).

## 1. A refusal is a decision first

Read the refusal before reaching for a grant. Skill `claude-config-layers` §8 names which layer
refused and what is sanctioned for each signature; nothing there changes here. Write where the
session was given (`$TMPDIR`, the working directory) when that does the job. In auto mode a host the
task needs for one command goes in that command's `allowed_domains`, not in a standing grant. A
grant is for access a tool needs **every time it runs in a session**, and it widens every future
session, so it needs the person's explicit yes for that grant (§4). Never route around the refusal
while you wait.

**A commit that fails while `pre-commit` installs a hook** (`Installing environment for …`, then a host
refused) needs no grant: run `pre-commit-sandbox-sync`, then commit again. It copies the installed hooks
into the session's own folder. If the hook's version is new, a person first runs `pre-commit-rebuild
PROJECT` from a terminal.

## 2. The smallest grant that does the job

| Need | Grant | Never |
| --- | --- | --- |
| a tool keeps state outside the working directory | the tool's own state directory, `~/.local/state/<tool>` | `~`, `~/.local`, `~/.config`, `~/.claude`, a whole repository tree |
| a command must run outside the sandbox (it signals other sessions, writes a protected path) | that command and its verbs, `<command> *` | a shell or general entry point: `bash *`, `ssh *`, `sudo *`, `env *` (`claude-config-layers` §8) |
| a tool reaches a host on every run | `host` or `host:port` | a wildcard wider than the service |

Grant the **real path**, never one reached through a symlink: from Claude Code 2.1.323 the sandbox
ignores write access granted through a symlink that leads elsewhere. **On Linux, a grant for a path
that does not exist yet has no effect**, so the directory must exist (the base's apply creates every
directory it grants; a domain's grant needs its own `mkdir -p`, from an apply step or the person).

## 3. Where it goes

Work out first whether this machine's sandbox is **admin-required**: `sandbox-grants check` prints
`note: the sandbox is admin-required: …` when managed settings set
`sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`. Then
repository settings files grant nothing.

| Who needs it | Where | Admin-required sandbox |
| --- | --- | --- |
| a tool the dotfiles base ships, in any session | a row in the base's `.chezmoidata/sandbox-grants.toml` (tool, kind, value, reason, `inSession`), a change to the base | applies |
| the domain's own tools, in every session | the private layer's settings fragment, `~/.dotlocal/claude/settings-declared`, edited in that layer's SOURCE | applies |
| one long-running seat only | that seat's launch file, the fleet record's `canonicalLaunchSettings` (passed with `--settings`) | applies |
| one project, on a machine whose sandbox is not admin-required | the project's declared file (`claudeLocalSettings`, written by `claude-project-settings`) | **ignored**; use a row above |
| a deny rule | any layer, repository files included | applies |

**A write grant to another repository's `.git` also opens its `hooks/` and `config`.** Claude Code
protects those two only in the repository a session started in (measured 2026-12-05: a seat wrote
`.git/hooks` in a granted repository and was refused in its own). Where a `.git` is granted, deny
both in the same place with `Edit(...)` rules in `permissions.deny`; a deny is a permission change made
with the same consent. `check` reports those it finds that lack them.

Such a grant also lets a session create `.git/commondir`, and Git then takes config and hooks from the
folder it names. Don't deny that file while it does not exist: the sandbox holds the deny with an empty
file, and Git fails on it. That route is not closed yet, so `check` counts those repositories in one `OPEN` line,
with the sessions' own repositories that it finds (it misses some; nobody has shown that a session can create the
file in its own), and `check --all` lists them. A `commondir` that exists is `EXPOSED`, a linked worktree's record included, unless it is as Git writes it.
A grant that names only such a file is `EXPOSED` too: remove it. A `.git` entry, config or folder that `check`
cannot read is `EXPOSED`, and so is a search it had to cut off; the line says what clears it. A folder of another
user that yours cannot enter is `NOT LISTED`: no finding, but no clean result.
What `check` says about hooks, config and `commondir` is a list of what it found. It cannot show that there is
nothing else, and its `GIT PART` line says so on every run that gives a result. Don't tell a person that no other repository is exposed.
The reference page lists known ways to hide one.
The check does not cover a session that renames a whole `.git` folder and puts another in its place.

Before adding a row for a base tool, `sandbox-grants list --all` shows whether it is declared: a
row marked `not in a session` that a session does need is a classification to correct, with the
evidence, not a second grant somewhere else.

**Never** edit `~/.claude/settings.json` by hand to add a grant: the base's merge replaces each grant
array with the base's rows joined with the fragment's, so the next apply reverts it. Never write a
managed settings file; it is the administrator's. Never put a grant in a repository's root
`.claude/settings.local.json` where several seats start in that repository: every one of them reads
it, and Claude Code saves each seat's approvals there.

## 4. Adding one

1. Decide the kind, the value and the place (§2, §3). Write the reason beside it: the fragment is a
   script so a comment can sit next to each entry; a base row has a `reason` field.
2. Tell the person, in one message: the grant, the tool that needs it, why, and where it goes. A
   grant changes what every future session may do, so it waits for their explicit yes **to that
   grant**; a general go-ahead does not cover it.
3. Edit the source (the base's data file, the private layer's source, the seat's launch file), never
   a deployed copy. In the fragment, list only the domain's own grants: the merge adds the base's.
4. Apply. Whoever the domain names applies its dotfiles; where that is the person, hand them the
   command and wait.
5. Check (§5). Settings changes reach a running session without a restart, so then retry the refused
   command in a new Bash call.

## 5. Checking

`sandbox-grants check` reads the deployed copy of the base's grants (`~/.local/share/dotfiles/sandbox-grants.json`),
the settings file (`~/.claude/settings.json`, or a copy of it passed with `--settings`), the machine's
managed settings, and `.claude/settings*.json` in each seat's launch folder, in the repository root and
the Git root above it, and, for a seat in a worktree, in the main checkout. It also reads each seat's composed launch settings; one that
cannot be composed is a line, exit 2. A note names each seat with no `canonicalLaunchSettings`, whose launch
settings are not checked. Exit 0 means every grant
the base declares for a session is live. It also means no write entry or key in those files reaches a
kept-out path. No `sandbox.enabled` it can see leaves the sandbox off: the user settings, the managed settings, and the
repository files above (a repository file with it set and not `true` is a line, saying whether the managed settings make
that file inert). A rule's `/x` and a relative sandbox entry in a repository file are read against the launch folder, the
anchor Claude Code gives them, and also against the file's `.claude` folder and its parent. The Git root is the nearest
`.git` entry found walking up from the launch folder's real path, so a root found only through `GIT_DIR` or
`GIT_WORK_TREE` is not seen. A named pipe, device or socket where a file is expected is opened without blocking (`O_NONBLOCK`), refused after `fstat` and not read (exit 2), and a
sandbox placeholder (a link to `/dev/null`, an empty read-only file, an empty folder) reads as no file, with a note. It does not read `sandbox.excludedCommands` or
`sandbox.allowUnsandboxedCommands` (a command run outside the sandbox writes anywhere), the session's
working directory (a write root), managed settings' write entries, other repositories' write entries
or `--add-dir`, so it does not show that no session can write a kept-out path. It reports
too much rather than too little, except through a symlink it does not walk: one a glob with `**` matches,
or one inside a granted folder that leads into or above a kept-out path (`Edit(~/**)` with a deny of
`Edit(~/kept)` and `~/lnk` leading to `~/kept`). Each finding is one line:

| Line | Means | Do |
| --- | --- | --- |
| `MISSING` | a base grant is not in `~/.claude/settings.json` | apply the base, then re-run |
| `NO DIR` | a granted directory does not exist (Linux), so the grant does nothing | apply the base (it creates them), then re-run |
| `EXPOSED` | a write entry in a settings file it reads (`allowWrite`, an allow rule for `Edit`, `Write`, `MultiEdit` or `NotebookEdit`, an added directory) or an in-session row of the base's data equals, covers or lies inside a path a row marks `keptOut`; a file-tool rule written `/x` is read against the file's own anchor: `~/.claude/x` in the user settings, that file's folder too in a `--settings` file outside `~/.claude`, and both the `.claude` folder and its parent in a repository file; relative sandbox entries likewise. A glob with no `**` is matched against the disk too, following each symlink it matches; an `{a,b}` alternative whose walk lists more than 2000 names, or reaches a network mount, counts as reaching every kept-out path under its literal prefix. Or a form it cannot resolve: a file-tool rule with no path (every path) or a relative one (bare or `./`), `~user/x`, a relative added directory, an entry that is not a string or holds a NUL character. Or a key that opens every path: `sandbox.filesystem.default` "allow", `permissions.defaultMode` "bypassPermissions", or `sandbox.filesystem.disabled` true, or a quoted `"true"`, in any source the check reads (one line naming each). Or a repository `.claude/settings*.json` (in a seat's launch folder, the repository root or the Git root above it, or the main checkout of its worktree) whose `sandbox.enabled` is set and not `true`; the line says whether the managed settings make that file inert. A rule's `/x` and a relative sandbox entry in such a file are read against the launch folder too. Or the sandbox off. That is `sandbox.enabled` false in the last managed file that sets it, where a quoted `"false"` counts. With no managed value, it is false, missing or set but not a boolean in the settings file. A managed `true` counts only beside a user `true`, since server-managed settings or a macOS profile, which the check cannot see, can set the managed files aside | in the user settings, an `allowWrite` entry or an added directory: change it in the fragment or the base data, because the apply overwrites those arrays. A `permissions.allow` rule: also delete it from the live file, because the apply only appends there. Sandbox off: set `sandbox.enabled` to `true` in the fragment; removing a `false` leaves it unset, which is off too. In another `--settings` file, change that file itself; the apply does not write it. In a repository file, change it where that file is made. Two deny forms clear. A `sandbox.filesystem.denyWrite` entry (`~/`, `/` or `//`, or relative to the settings file's folder) clears `allowWrite` hits only. An `Edit(...)` deny in `permissions.deny` (`//x`, `~/x`, or `/x` read against the anchor of the file it is in) clears every source of that file; the settings file's denies also clear a repository file's hits. Either must be a literal path, or one ending `/**`, and lie at or above the kept-out path once that path's symlinks are resolved. Against a file-tool hit an `Edit(...)` deny counts only as written, so the kept-out path as written and its real path must each lie under a deny: one deny, or one for each name. A deny clears only an entry equal to it or broader, never one strictly inside it, nor a form it cannot resolve: narrow or rewrite those. The one exception is a file-tool rule with no path, which an `Edit(...)` deny over every kept-out path drops |
| `EXPOSED` naming another repository | a write entry reaches its `.git/hooks`, `.git/config`, a `.git/commondir` that names its own Git directory (its own line), `.git/config.worktree` (where `extensions.worktreeConfig` is on) or `core.hooksPath` folder, undenied. A seat's own repository is left out. The search goes four folders below the entry. One line for each entry, with a count of repositories | run `check --all` for each repository and its `Edit(...)` denies; add them, or narrow the grant, with the person's yes |
| `EXPOSED` for a `commondir` that names another folder, or cannot be read | Git takes config and hooks from there, whatever is denied | run no Git command in that checkout. Tell the person, who looks at the file |
| `EXPOSED` naming only a `commondir` file | a grant reaches that file and nothing else of the repository | remove the grant, with the person's yes |
| `OPEN` | a session may create the missing `.git/commondir` in the counted repositories, and so point Git at another folder's hooks and config. The route is not closed yet. No exit status changes, and the result is not clean | run `check --all` for the list. Add no deny for a `commondir` that does not exist |
| `INERT` | under an admin-required sandbox (the machine's, or a seat's own launch settings), a declared repository file holds a grant Claude Code ignores | move it to the fragment (every seat) or the seat's launch file (one seat), §3 |

Exit 2 means an input is unreadable; its message names the file. It also means the kept-out check could
not run, because `fleet-canonicals` is missing or does not load; the other lines print first. `sh setup/overlay-doctor`
runs the same check as advisory Tier G and prints the count.

A `NOT CHECKED` line names a folder that the domain lists in `~/.dotlocal/sandbox-grants/skip`. The check
opened, listed and statted nothing in it, so a grant that reaches it is not shown clean. Do not look into
the folder to fill the gap. A folder that no session may look into goes in that file before anyone runs
`check`: one absolute or `~/` path a line, no pattern. Where a line says that no such folder exists, check the
spelling: a mistyped folder is walked.

A passing check does not prove the refused command now works: retry it.

**Measure it where the documentation is not enough.** Which layer grants what to which seat, and
whether Claude Code's own worktree tools work under a machine's policy, are measured by `seam-probe`
cases run from a plain terminal (`seam-probe verify shared-repo-seats nested-grants`, the
`builtin-worktrees` suite). Which cases to run on a new or managed machine, the trust prep, the
verdicts and how to read a FAIL as a missing grant, a policy limit or a Claude Code change:
`docs/reference/seam-probe.md` in the dotfiles base.

## 6. After a Claude Code upgrade

Refresh every long-running seat. A running session keeps the build it started on, and builds differ
in what their sandbox allows (2.1.323 made `git worktree add`, `move` and `remove` read-only and
ignores symlinked grants; 2.1.326 stops writes to some home folders unless granted), so seats on
mixed builds meet different refusals for the same command. `fleet-canonicals status` flags
`VERSION-DIFFERS` for a seat not on the installed build.
