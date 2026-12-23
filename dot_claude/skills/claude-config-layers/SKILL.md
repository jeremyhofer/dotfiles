---
name: claude-config-layers
description: 'Use when changing ANY Claude Code setting, permission, hook, plugin toggle or model default — deciding which of the four layers a setting belongs in, adding a permission, wiring a hook, or making a preference apply on every machine. Also fires on the failure signatures: a setting that will not stick or silently reverts, a preference that works on one machine and not another, a background/agent session coming up on the wrong model, or a settings file that was overwritten instead of merged, a background session running on an old value of a Claude environment variable after an apply, a background session that will not start until the workspace trust prompt is accepted, settings for a session started in a subdirectory of a repository, or any thought of editing `~/.claude.json`; and whenever a tool call is refused — `Read-only file system`, a `<sandbox_violations>` block, `uv` saying "the network was disabled", "Permission to use … has been denied", a `PreToolUse` hook error, or auto mode declining a command. Covers the precedence order, the never-blind-overwrite rule, why the user settings file is only PARTIALLY managed, why a repository root''s `settings.local.json` is shared by every session in the repository, and which layer a refusal came from and what may be done about it.'
---

# Claude Code config: four layers, and which one a thing belongs in

## 1. The layers, highest precedence first

| Layer | Path | What belongs here |
| --- | --- | --- |
| **Managed** (root) | `/etc/claude-code/managed-settings.json` | machine-wide **enforcement**: safety hooks, the enforced model default. |
| **CLI flag** | `--model`, `--settings` | one session, deliberately different. Does **not** write anything back. |
| **Project local** | `<repo>/.claude/settings.local.json` | permission grants, per machine, gitignored. Shared: §5a. |
| **Project shared** | `<repo>/.claude/settings.json` | committed, structural, project-wide. |
| **User** | `~/.claude/settings.json` | personal preferences across all projects. |

Two consequences: **a `deny` rule at any layer wins** and no other layer
can loosen it, and **`CLAUDE.md` is context, not enforcement** — anything that must be *obeyed* rather
than merely known belongs in settings, a hook, or a managed rule, never in prose.

## 2. Never blind-overwrite

**Always `jq`-merge a settings file. Never `printf >` or `cat >` over one.**

Read `references/settings-files.md` for what a blind overwrite has destroyed.

Read, transform, write; never truncate-then-write:

```bash
tmp=$(mktemp)
jq '.permissions.allow += ["Bash(foo:*)"]' ~/.claude/settings.json > "$tmp" && mv "$tmp" ~/.claude/settings.json
```

## 3. `~/.claude/settings.json` is managed, but only PARTIALLY

It is a chezmoi **`modify_` script** (`dot_claude/modify_settings.json.tmpl`), because **Claude Code
writes to this file at runtime**. The script enforces the declared keys and keeps everything else.

**To make a preference apply on every machine:** set it locally, then
add the same key to the declared block of the `modify_` script and commit. A key not in
that block is local to this machine. Keys that belong to one domain (plugins, hooks, sandbox paths,
permission rules) go in that domain's fragment,
`~/.dotlocal/claude/settings-declared`, a script. The `modify_` script runs it and merges it on top.

**Two keys should deliberately NOT be declared:**

- **`model`** — the enforced default lives in the managed layer (see §4).
- **`permissions.allow`** — an **array**. jq's object-merge operator **replaces arrays wholesale**,
  so declaring it would silently discard every permission granted since the file was last captured.

Read `references/settings-files.md` when you change the `modify_` script or its declared block.

## 4. The `/model` trap, and how the default is enforced

**Confirming a model pick in `/model` writes the `model` key into `~/.claude/settings.json` as the
default for every session started afterwards.**

The fix is layered, and both halves matter:

- **Enforced default** — `model` in the managed file, which outranks the user file.
- **Per-session pinning** — every launch script passes `--model <alias>` explicitly. `--model` is
  session-scoped and never writes back.

**Do not add `availableModels` to the managed file** unless a hard lock is genuinely wanted.

**The CLI exits 0 even for an unrecognized model**; the rejection appears only in the output.
Read `references/settings-files.md` when a session comes up on the wrong model, or when you check a
model value.

## 5. Repo-level settings: shared vs local

- **`.claude/settings.json`** — committed. Deliberate, project-wide, structural.
  **A hook that runs your own tools, even one meant for a single project's sessions, goes in the
  domain's fragment** (§3), not the project's file. It limits itself in the command: Claude Code sets
  `CLAUDE_PROJECT_DIR` for every hook command. Exit 2
  from a `UserPromptSubmit` hook blocks the prompt, so end a user-layer one with `|| true` unless
  blocking is its purpose. Read `references/settings-files.md` when you wire such a hook.
- **`.claude/settings.local.json`** — gitignored, per-machine. This is where per-session permission
  grants accumulate. **Do not promote that accretion into the committed file.**

Widening what a repo's settings *permit* is a change to what every future session may do there.
Treat it as needing explicit, fresh agreement for that specific edit — not inferred from an adjacent
instruction like "try again".

## 5a. Sessions started in a subdirectory: the root's local file is SHARED

When several sessions run in one repository, each started in its own subdirectory (Claude Code
v2.1.211 and later):

- `<repo root>/.claude/settings.local.json` is read by **every** session in the repository, wherever
  it started. A "Yes, and don't ask again" approval from **any** session is saved there as a rule.
- **A subdirectory session's own grants go only in `<directory>/.claude/settings.json`**, which the
  repository must gitignore (git commits that name by default). Never in the root's local file.
- **The root's local file holds only what every session in the repository may have.**
- `claude-project-settings apply` never removes a rule from the root's local file: a person does. In a
  directory's `settings.json`, a declared permission array replaces the live one, so a hand-added
  rule there is removed on the next apply.

**Under an admin-required sandbox none of these files grants anything** (managed
`sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`; deny
rules still apply). A seat's grants go in its `--settings` launch file (`canonicalLaunchSettings`),
and grants every seat needs go in the user settings. Skill `sandbox-grants` is the procedure.
Read `references/subdirectory-sessions.md` when a repository grant has no effect, when
`claude-project-settings check` reports drift, or before you declare a permission rule.

## 5b. `CLAUDE.md` discovery walks to the filesystem root; the other layers do not

The walk goes up to `/` with **no `.git` boundary**. A managed
install may clamp this, so on a managed machine rely on inheritance first, and keep each repo
self-contained as the fallback.
Read `references/subdirectory-sessions.md` when a parent `CLAUDE.md` does or does not reach a repo.

## 6. When a setting does not take effect

Work down this list before concluding anything is broken:

1. **Is it one of the few keys read at session start?** Most settings edits apply to running
   sessions live (permissions, hooks, the sandbox's filesystem lists). The exceptions are `model`,
   `effortLevel`, `modelSettings` and keys decided at launch such as `worktree.bgIsolation`. For
   those only, the session that wrote the file does not benefit, so restart before concluding the
   file is wrong. `CLAUDE.md`, its imports and the memory index load only at session start.

   The `env` keys: added or changed keys apply live in an ordinary running session. Before build
   2.1.329 it keeps a removed key until its next start; a background session keeps one until the
   daemon restarts (§6a).
2. **Is a higher layer overriding it?** Check managed first, then a CLI flag, then project-local.
3. **Did an apply revert it?** Only for keys named in the `declared` block.
   Change the declared value, not the deployed file.
4. **Did you edit the deployed file instead of the source?** Edits to `~/.claude/...` are overwritten
   on the next apply. Edit the chezmoi source, then apply.

## 6a. A removed Claude environment variable leaves a background session only after the daemon restarts

**Rule:** when a key is removed from a settings file's `env`, the person at the machine must
restart the Claude daemon. Then that person must launch each background session fresh. Until then,
a background session can run on the old value. Restarting the session alone does not help.

A session must not run the step itself. The stop ends every background session on the machine,
parked or not. Hand the step to the person at the machine, to run after the apply has finished. They
park each long-running session that can park. Then, at the machine, in a plain terminal outside any Claude
session and not over SSH, they run `claude daemon stop --any`.

The settings apply prints `modify_settings.json: Claude env keys removed` on stderr for the user
settings file only. A key removed from managed settings, or from a session's launch settings file
(`--settings`, `canonicalLaunchSettings`), prints no line and needs the same step by hand.
Read `references/env-removal.md` before you hand over this step (it has the fleet seat
commands), or when an `env` change prints a line.

## 7. `~/.claude.json` is the app's STATE file, not a settings layer: never write it

**Do not write it, by hand or by script.** Read it for diagnosis; change behavior through a
settings layer. **Workspace trust is granted only by accepting the prompt**: setting
`hasTrustDialogAccepted` does not grant it. Since a release around 2.1.277–2.1.280,
`claude --bg` in an untrusted directory asks for trust, or exits when it cannot ask. The human owner
runs `claude` once there and accepts. Trust is kept per path. Do not build tooling around it.
Read `references/settings-files.md` when a background session will not start for lack of trust.

## 8. A denial is a decision: name the layer, report it, do not route around it

Five things can refuse a tool call. Say which one refused,
what you were trying to do, and who can change it; then stop, unless the refusal itself names a
sanctioned next step.

| You see | Which layer | What is sanctioned |
| --- | --- | --- |
| `Read-only file system` or `Operation not permitted` on a write | the Bash sandbox's filesystem allow-list | write where the session was given (such as the working directory or `$TMPDIR`), or tell the person which path the work needs; for a path needed on every run, skill `sandbox-grants` |
| `Permission denied` or `Not a directory` writing `.vscode`, `.idea`, `.mcp.json` or a `.claude/` settings file in the working directory | the sandbox's protected-path placeholders: empty read-only files, untracked in `git status` (`.bashrc`, `.mcp.json`); never commit or delete one | build such a fixture under `$TMPDIR`; a file the checkout needs is the person's to create from a plain shell |
| a `<sandbox_violations>` block naming a host | the sandbox's network proxy | in auto mode, re-run with that host in `allowed_domains`, when the task needs it; if still refused, or outside auto mode, report |
| `uv` fails and says that "the network was disabled" | none: `UV_OFFLINE` is set for speed, so this isn't a block | for a package the project declares, run that one command as `env -u UV_OFFLINE uv ...`, with `pypi.org` and `files.pythonhosted.org` in the call's `allowed_domains` |
| a tool's own error that hides a refused fetch, such as npm's `ERESOLVE unable to resolve dependency tree` with a package `@undefined` | the sandbox's network proxy, not the dependency tree | read any `<sandbox_violations>` block first; then as the row above, with `registry.npmjs.org` |
| `sed -n` on a file under a path you may not edit is denied, though it only reads | a `permissions.deny` `Edit` rule, applied to the command | the rule guards edits: read the file with the Read tool. That tool has its own rules, and a refusal from it is final |
| `Permission to use … has been denied`, or a prompt the person declined | a `permissions.deny` rule, or the person | nothing: ask, naming the rule if you can see it |
| `PreToolUse:… hook error:` with a reason | a hook (a shell or secret guard, say) | the alternative form the reason names, when your command really is that case |
| `The user doesn't want to proceed`, or a refusal naming the risk (`Dangerous rm operation …`) | auto mode's permission check, or the person | rewrite the command so the risk is gone (§18 of `writing-zsh-commands` for `rm`), or ask |

**What routing around looks like**: the same content sent through a different
tool, another path to the same place, a broader permission requested to clear a narrow refusal.
**When you believe a refusal is a false positive,** say so and propose a fix to the check, with the
command that tripped it; the person or the check's owner decides.

A change to what a layer allows belongs in the right layer (§1)
and, for permissions and the sandbox, needs the person's explicit yes for that change.

**And a grant names a tool, never a shell.** A `sandbox.excludedCommands` entry or an allow rule
names one purpose-built command and its verbs (`ci-trigger *`, `<tool> status`), not `ssh *`,
`ssh <host> *`, `bash *` or `sudo *`. When work needs more reach than an existing tool gives, the
fix is a tested tool for that job plus a grant naming it; when a session asks for a broad grant,
design that tool before bringing the request to the person. **A remote tool is granted through a
local wrapper, not an ssh prefix.** The wrapper is the named command, runs unsandboxed, and
validates its own arguments (fixed verbs, checked operands, no passthrough).
Read `references/refusals.md` when a refusal matches no row, or before you design a grant.

---

If `~/.dotlocal/skills/claude-config-layers.md` exists, read it: it is this domain's half (where the
managed file and the settings `modify_` script live here, and the dated evidence and decisions). If it
does not, the generic content above is the whole picture.
