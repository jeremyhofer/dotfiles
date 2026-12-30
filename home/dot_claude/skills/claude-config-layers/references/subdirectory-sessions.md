# Sessions in a subdirectory, admin-required sandboxes and `CLAUDE.md` discovery

## The root's local file is shared

When several sessions run in one repository, each started in its own subdirectory, each reads two
project files. This is Claude Code's rule (v2.1.211 and later), the same on every machine:

| File | Read by | Claude Code writes it |
| --- | --- | --- |
| `<repo root>/.claude/settings.local.json` | **every** session in the repository, wherever it started | yes: a "Yes, and don't ask again" approval from **any** session is saved here as a rule |
| `<starting directory>/.claude/settings.json` | only a session started in that directory | no |
| `<starting directory>/.claude/settings.local.json` | a session started there, when a file from before v2.1.211 is left over | no |

So an approval one session saves lands in the root's local file and from then on applies to every
session in the repository, with nothing announcing it. Hence:

- **A subdirectory session's own grants go only in `<directory>/.claude/settings.json`**, which the
  repository must gitignore (git commits that name by default). Never in the root's local file.
- **The root's local file holds only what every session in the repository may have.**
- **Where a private layer manages these with `claude-project-settings`** (`claudeDirSettings` per
  directory, `claudeLocalSettings` for the root), `claude-project-settings check` reports, as
  drift, every permission rule (`permissions.allow`, `.ask`, `.deny`) found in the root's local file,
  and any leftover `<directory>/.claude/settings.local.json`. To resolve: a rule a seat keeps
  needing is declared in that seat's own `claudeDirSettings` file, and every rule is removed from
  the root's local file; move a leftover file's sandbox grants into the directory's declared file,
  then delete it. Permission rules are declarable only in a directory's file: an allow of a whole
  tool (`Bash`, `Bash(*)`) or of a protected directory is refused, and the root's file takes none,
  since Claude Code saves approvals into those arrays. `apply` never removes a rule from the root's
  local file. Removal is the person's edit, from a terminal: a seat's file tools are denied that file.
  So is the choice to declare one, rule by rule. In a
  directory's file, a declared permission array replaces the live one, so a rule added there by hand is
  removed on the next apply.

A repository whose only session starts at its root has one reader of that file, and none of this
applies.

## Under an admin-required sandbox

**Under an admin-required sandbox none of these files grants anything.** Where managed settings set
`sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`, Claude
Code ignores the write, command and host grants in both repository files (deny rules still apply), so
a seat's grants go in its `--settings` launch file (`canonicalLaunchSettings`) and grants every seat
needs in the user settings. Skill `sandbox-grants` is the procedure for adding and checking one.
`docs/reference/sandbox-grants.md` in the dotfiles base has the layers,
the grants the base declares for its own tools (merged into the user settings by every apply) and
how a domain adds its own; `sandbox-grants check` reports a missing grant, and each repository grant
that is inert on a machine whose sandbox is admin-required. `seam-probe` suite `shared-repo-seats`
measures the rule on a machine.

## `CLAUDE.md` discovery

Measured on core Claude Code with a two-file marker test: `CLAUDE.md` loading walks from
the working directory up to `/` with **no `.git` boundary**, for the main session and subagents
alike, so a `CLAUDE.md` in a parent directory reaches every repo nested below it. What IS scoped to the project:
auto-memory (keyed on the git common dir), settings and permissions (no downward inheritance), and
skills, agents and commands (they do not walk parents). A managed install may clamp this
(managed `claudeMdExcludes`, a policy hook, a sandbox read-deny), so on a managed machine rely on
inheritance first and keep each repo self-contained as the fallback.
