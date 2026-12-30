# The user settings file, the model default, repository settings and the state file

## Why a settings file is merged, never overwritten

Merging is not defensive style. A settings file can be clobbered by `printf >` or `cat >`, destroying an
accreted permission allow-list, even in a session that has just read guidance telling it to merge.
The allow-lists are the part that hurts: they are built up one grant at a time, they are not
reproducible from anywhere, and nothing warns you they are gone.

## Who changes which file

The base denies every session's file tools (Edit, Write) the files that run or are read outside the
sandbox. The launcher denies a seat three more in each repository it writes or starts in.

| File | Its source | What writes it |
| --- | --- | --- |
| `~/.claude/settings.json` | the `modify_` script, and the private layer's fragment | `chezmoi apply` |
| `~/.dotlocal/claude/`, `~/.dotlocal/hooks/`, `~/.dotlocal/zshenv`, `zprofile`, `zshrc`, `gitconfig`, `ssh/config` | the private layer | `chezmoi-overlay apply` |
| `~/.zshenv`, `~/.zprofile`, `~/.zshrc`, `~/.gitconfig`, `~/.ssh/config`, `~/.local/bin/`, `~/.local/libexec/`, `~/.claude/statusline-command.sh` | the base, or the private layer for a file of its own | the apply of that layer |
| `~/.claude/hooks/` | the private layer | `chezmoi-overlay apply` |
| `~/.claude.json`, `~/.claude/.config.json` | none | Claude Code |
| `<repo>/.claude/settings.local.json` | the file that `claudeLocalSettings` names, in the private layer | `claude-project-settings apply`, run by that layer's apply. Claude Code adds approvals itself |
| `<repo>/.claude/settings.json`, `<repo>/.mcp.json` | the repository | a person, from a terminal. In a subdirectory named by `claudeDirSettings`, `claude-project-settings apply` |

`docs/reference/sandbox-grants.md` has every denied path, and what stays open.

A session changes the source and hands over the apply where the person runs it. For a file whose source
is the repository itself, it gives the person the change to make. It reads the deployed files with the
Read tool, since an `Edit` rule can refuse a command that only reads, such as `sed -n`.

## Why `~/.claude/settings.json` is managed by a `modify_` script

The right way to manage it is as a chezmoi **`modify_` script** (`home/dot_claude/modify_settings.json.tmpl`
in the chezmoi source), not as a normal managed file.

The reason is that **Claude Code writes to this file at runtime**: `/model` writes `model`, `/config`
writes UI preferences, toggling a plugin rewrites `enabledPlugins`, and granting a permission
appends to `permissions.allow`. A normally-managed file would fight every one of those — each apply
reverting what the app just wrote, each app write showing up as drift. chezmoi's `modify_` prefix is
built for this case: the script receives the **current** file on stdin and prints the desired state,
so declared keys are enforced and everything else survives untouched.

**To make a preference apply on every machine:** add the key to the declared block of the `modify_`
script and commit, then apply. A person may first try it with `/config`; a session does not edit the
deployed file. A key that is not in that block is local to this machine and will not travel. That is
the whole gap the script exists to close.

The base's script declares only preferences true on any machine. Keys that belong to one domain
(plugins, hooks, sandbox paths, permission rules) go in that domain's fragment,
`~/.dotlocal/claude/settings-declared`, which the script runs and merges on top; its header states
the fragment's contract.

**Two keys should deliberately NOT be declared, and adding them would do real damage:**

- **`model`** — the enforced default lives in the managed layer (see "The `/model` trap" below). Declaring it here too
  would create a second source of truth for one setting, with the losing copy sitting here looking
  authoritative.
- **`permissions.allow`** — an **array**. jq's object-merge operator **replaces arrays wholesale**
  rather than unioning them, so declaring it would silently discard every permission granted since
  the file was last captured.

## The layers

The managed file is root-owned, so a session cannot quietly change it. The committed project file
holds reviewable declarations of intent. When an apply reverts a key named in the `declared` block,
that is the script doing its job.

## The `/model` trap and the enforced default

**Confirming a model pick in `/model` writes the `model` key into `~/.claude/settings.json` as the
default for every session started afterwards — not just the one it was typed in.** So one
interactive switch, made for a throwaway session, silently re-tiers every background and agent
session launched from then on, and nothing announces it. This has happened: a background session came up on
the wrong model hours after an unrelated switch.

The fix is layered, and both halves matter:

- **Enforced default** — `model` in the managed file, which outranks the user file. A `/model` write
  still happens but is outranked and inert, while `/model` still switches the running session.
  Being root-owned, that file is provisioned outside the user dotfiles, by whatever mechanism the
  machine uses for system config.
- **Per-session pinning** — every launch script passes `--model <alias>` explicitly. `--model` is
  session-scoped and never writes back, so a script states the tier it needs and is immune to
  whatever the default drifted to.

**Do not add `availableModels` to the managed file** unless a hard lock is genuinely wanted: it
constrains which models may be selected *at all*, including via `--model`, so it would make it
impossible to deliberately run a session on a different model.

Two gotchas when checking a model value: the CLI's `--model` help lists only the bare aliases, but
context-qualified forms such as `opus[1m]` are accepted — and **the CLI exits 0 even for an
unrecognized model**, so exit status is not a usable check. The rejection appears only in the output.

## The two project files

- **`.claude/settings.json`** — committed. Deliberate, project-wide, structural: hooks the project
  needs, a `worktree` policy, permissions that are a property of the project rather than of your
  machine. Being committed and reviewable is the point.
- **`.claude/settings.local.json`** — per-session permission grants accumulate there, and it gets large.

## A hook that runs your own tools

  **A hook that runs your own tools is not a project's hook,** even when it is meant only for one
  project's sessions. Committed, it would make every clone call a program its other users do not
  have, and on a machine whose settings are managed it is not where hooks are declared. Declare it
  in the user layer (the domain's fragment, `~/.dotlocal/claude/settings-declared`) and scope it in the command itself: Claude Code sets
  `CLAUDE_PROJECT_DIR` for every hook command, so the tool can exit at once anywhere else. **A
  `UserPromptSubmit` hook that exits 2 blocks the prompt**, and a user-layer one does so in every
  session; end its command with `|| true` unless blocking is its purpose, so a deployed copy older
  than the arguments it is given cannot stop work everywhere.

## `~/.claude.json`, the state file

Easy to confuse with `~/.claude/settings.json` by name alone. `~/.claude.json` is written by Claude
Code itself, continuously: the login, onboarding and notice flags, feature-flag caches, usage
counters, user-scope MCP servers, and a `projects` map keyed by path (last-session stats,
`activeWorktreeSession`, `hasTrustDialogAccepted`). Nothing manages it, and it is not in the precedence
order of the four layers. Read it for diagnosis; change behavior through a settings layer instead.

**Do not write it, by hand or by script**; accepting a prompt is preferable to risking state
corruption. The app rewrites the file while it runs, which is where that risk comes
from. The obvious edit does not work either: setting `hasTrustDialogAccepted` does not grant workspace trust.

**Workspace trust is granted only by accepting the prompt.** Since a release around 2.1.277–2.1.280,
`claude --bg` in an untrusted directory asks for trust, or exits when it cannot ask, so a
non-interactive background launch fails there with the CLI's own message. The fix is for the human owner to
run `claude` once in that directory and accept. Trust is kept per path, so a session or worktree
started from a new path needs it again. Do not build tooling around it.
