# Agent-sandbox facts, in full

This page holds the facts about the agent sandbox that SKILL.md gives in short form. A pointer such as "rung 0" or a section name in the text means SKILL.md.

- **The sandbox bind-mounts `/dev/null` over masked config paths in a repo** (`.bashrc`,
  `.gitconfig`, `.claude/agents`, and about twenty more), so `git status --porcelain` lists them as
  untracked on a clean tree. Each reads as a character device (`ls -l` shows `c`) or an empty
  read-only file. `git add -A` fails on a device with rc=128 and stages an empty file, so stage
  explicit paths; a dirty-tree check must use `-uno`. Do not
  "clean them up" from inside a session: on disk each is an empty read-only placeholder that the
  sandbox creates for one command and deletes after it, and removing one another session is using
  breaks that session's next command. A session killed mid-command leaves its placeholders behind
  for good; `claude-mask-sweep` lists those from a terminal, and deletes nothing, since a command can start at any
  moment and use one. `test -w` calls such a path writable (mode 666), so it cannot
  detect the mask.
- **`fatal: Unable to create '.../index.lock': Read-only file system` is not the signing lock.** It comes
  through the same `git` wrapper and reads like a key failure, but unlocking does nothing: the
  repository's git directory is outside what this session may write. A sandboxed session writes the
  directory it stands in plus its own repository's `.git` (except `config` and `hooks/`), shared live
  with its subagents. So the cause is one of: the session has entered a worktree and is writing the
  checkout it left; the repository is not the one the session was started in; or the repository keeps
  its git data somewhere not named `.git`. Run the command from a session started in that repository,
  or leave the worktree first. Do not reach for an `allowWrite` grant: it opens that repository's git
  config and hooks to every session on the machine, and it is permission config, which needs explicit
  consent from whoever owns the settings.
- **A command listed in `sandbox.excludedCommands` (for example `nx serve`) runs in the host network**,
  so a human browser reaches it; a sandboxed call still cannot. The per-call PID namespace also recycles
  small PIDs, so an uncleanly killed Nx task can leave a stale row that makes the next run report
  "Recursive task invocation detected". Clear it when no Nx is running:
  `sqlite3 .nx/workspace-data/*-v3.db "delete from task_invocations;"`.
- **A path can be read-only to the shell but not to the harness.** Where the sandbox denies shell
  writes to a directory, the `Edit`/`Write` tools may still succeed on the same files. So any
  shell-based writer (a hook, a maintenance script, a heredoc append) fails there, and one that
  swallows errors (`2>/dev/null`, `|| true`) fails silently and records nothing.
