# Refusals: each layer, what is sanctioned, and why

Five things can refuse a tool call, and each is a setting someone chose. Say which one refused,
what you were trying to do, and who can change it; then stop, unless the refusal itself names a
sanctioned next step.

| You see | Which layer | What is sanctioned |
| --- | --- | --- |
| `Read-only file system` or `Operation not permitted` on a write | the Bash sandbox's filesystem allow-list (`sandbox` in a settings layer) | write where the session was given (the working directory, `$TMPDIR`), or tell the person which path the work needs; when a tool needs it on every run, skill `sandbox-grants` says which grant and where it goes |
| `Permission denied` or `Not a directory` writing `.vscode`, `.idea`, `.mcp.json` or a `.claude/` settings file in the working directory | the sandbox's protected-path placeholders: empty read-only files it mounts over those names in the session's directory, whether or not the real one exists (they also show as untracked files in `git status`). A session working in a worktree under `.claude/worktrees/` also puts them in the main checkout, under `.claude/.claude/`, while a background command of its runs (seen 2026-11-24). The same names under `$TMPDIR` are writable (measured 2026-11-10) | a fixture or tool that needs such a file builds it under `$TMPDIR`; one that must exist in the checkout is the person's to create from a plain shell |
| a `<sandbox_violations>` block naming a host | the sandbox's network proxy | in auto mode, re-run with that host in `allowed_domains`, when the task needs it; otherwise report |
| a tool's own error that hides a refused fetch, such as npm's `ERESOLVE unable to resolve dependency tree` with a package `@undefined` | the sandbox's network proxy, not the dependency tree: npm reports a version it could not fetch as `undefined`. `npm ci`, which installs from the lockfile and cache, is not affected; an install that re-resolves is (measured 2026-11-24) | as the row above: re-run with the registry (`registry.npmjs.org`) in `allowed_domains`, and read any `<sandbox_violations>` block first |
| `sed -n` on a file under a path you may not edit is denied, though it only reads | a `permissions.deny` `Edit` rule, which Claude Code can apply to a reading command. The base has such rules for `~/.local/bin`, `~/.claude/hooks`, `~/.dotlocal/claude` and others (`docs/reference/sandbox-grants.md`) | read the file with the Read tool. To change it, change its source |
| `Permission to use … has been denied`, or a prompt the person declined | a `permissions.deny` rule, or the person | nothing: ask, naming the rule if you can see it |
| `PreToolUse:… hook error:` with a reason | a hook (a shell or secret guard, say) | the alternative form the reason names, when your command really is that case |
| `The user doesn't want to proceed`, or a refusal naming the risk (`Dangerous rm operation …`) | auto mode's permission check, or the person | rewrite the command so the risk is gone (§18 of `writing-zsh-commands` for `rm`), or ask |

**What routing around looks like**, and why it is out: the same content sent through a different
tool (a `Write` where `Bash` was refused, a script file where a heredoc was refused), another path
to the same place, a broader permission requested to clear a narrow refusal. Each defeats a check
someone put there on purpose, and the refusal stops being a signal. **When you believe a refusal is
a false positive,** say so and propose a fix to the check, with the command that tripped it; the
person or the check's owner decides. A check that misfires often gets fixed; one that is quietly
dodged gets trusted while it protects nothing.

Changing what a layer allows is a settings change like any other: it belongs in the right layer (the skill page, §1)
and, for permissions and the sandbox, needs the person's explicit yes for that change.

**And a grant names a tool, never a shell.** A `sandbox.excludedCommands` entry or an allow rule
names one purpose-built command and its verbs (`ci-trigger *`, `<tool> status`), not a general
entry point such as `ssh *`, `ssh <host> *`, `bash *` or `sudo *`. A shell grant covers every
command anyone later types through it, and nobody reviews those. When work needs more reach than
an existing tool gives, the fix is a tested tool for that job plus a grant naming it; when a
session asks for a broad grant, design that tool before bringing the request to the person. **A
remote tool is granted through a local wrapper, not an ssh prefix:** ssh appends every argument
after the host to the remote command line, which the remote shell parses, so `ssh <host> <tool> *`
also matches `ssh <host> <tool> status '; <anything>'`. The wrapper is the named command, runs
unsandboxed, and validates its own arguments (fixed verbs, checked operands, no passthrough).
