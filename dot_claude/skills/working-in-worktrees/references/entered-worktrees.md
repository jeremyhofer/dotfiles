# Who works where, in full

This page holds the section 'Who works where' of the skill, whole: the owning session, EnterWorktree and ExitWorktree, subagents inside an entered worktree, and committing in another branch's worktree by path, with every measurement, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Where one long-running session owns a repository, and subagents or a person work beside it:

- **The owning session works in the checkout itself.** It does not move into a worktree to do its own
  work.
- **Parallel work that writes goes to subagents in their own worktrees**, each launched with
  `isolation: "worktree"`.
- **A session may enter a worktree with the EnterWorktree tool**, by name to create one or by path
  to enter one that exists, and leaves it with ExitWorktree. No hook here refuses either tool. What
  entering costs is a behavior, not a block: a session and its subagents share one write set, and
  while the session is inside a worktree that write set is the worktree, so the checkout it left is
  read-only to it, and to its subagents, until it calls ExitWorktree. So land into the checkout
  only after leaving, and:
  - **Never enter, leave or switch worktrees while a subagent of the session runs.** The change
    moves the running subagent's write set under it, mid-task: the files it was writing turn
    read-only to it, so its next write or commit fails partway through the unit. Reported from a managed machine on
    2026-12-11 (platform and build not recorded): an overnight unit of work was lost this way. Wait
    for every subagent's report first, or give the work to subagents with worktrees of their own.
  - **A subagent started inside an entered worktree is held to it**, like the session. Claude Code's
    own guard refuses any git command that names another checkout ("This session is isolated in
    the worktree …, but this command runs git outside it"), and a write outside fails `Read-only
    file system`; reads by plain path (`ls`, `cat`) still run. Measured on Linux, Claude Code
    2.1.346, 2026-12-11, for the session and for a subagent it started with no isolation of its own.
    So a delegate that must run git in the checkout is dispatched before entering or after leaving.
    This setup's own hook refuses no such call (`claude-worktree-hook` reads only worktree
    commands). A managed machine reported the guard refusing every Bash call of such a subagent;
    that was not reproduced here.
- **Give EnterWorktree an absolute path.** The tool reads a relative path against the worktree the
  session is in, not against the main checkout. A relative path from inside a worktree also raises a
  permission prompt, and a background session's prompt is answered only in the terminal. Claude Code's
  documentation says EnterWorktree always asks for a path outside the repository's
  `.claude/worktrees/`, and that no permission rule stops the prompt. Measurement: below.
- **EnterWorktree refuses a worktree that is already the session's working directory**, and a bare `cd`
  into it makes it so. `cd` back to the main checkout first, then call EnterWorktree with the absolute
  path.
- **By path, a session reads and edits another branch's worktree without moving**:
  `git -C <worktree> …`, `(cd <worktree> && …)` in a subshell (a bare `cd`, even inside one command,
  moves the session's own directory), and edits to files under it. A COMMIT there can fail with
  `index.lock: Read-only file system`: the sandbox opens a worktree's git data only to a session
  Claude Code gave that worktree (one it created with EnterWorktree, one it entered with EnterWorktree
  by path, a subagent's own, or one passed at launch with `--add-dir`), and only at
  `.claude/worktrees/`. That a subagent's own worktree under `.worktrees/` is refused the same way was
  written on 2026-11-19 with no measurement, platform or build recorded: treat it as unverified until
  `seam-probe verify builtin-worktrees subagent` reads it on the machine in question. To
  commit on another branch where worktrees go to `.claude/worktrees/`, enter that worktree with
  EnterWorktree by path, which is the cheapest fix, or create one with EnterWorktree by name, or hand
  the work to a subagent launched with `isolation: "worktree"`. Measured 2026-11-26 in a sandboxed
  session: a commit in a worktree an earlier session had created was refused with `index.lock`, and
  the same commit, signed, went through after EnterWorktree by path (Linux; the build was not
  recorded). On macOS, Claude Code 2.1.319, under a sandbox the machine's administrator requires,
  commits succeeded under both `.worktrees/` and `.claude/worktrees/` (measured 2026-12-01; whether in
  a worktree Claude Code had given the session was not recorded). On Linux, Claude Code 2.1.337, a
  session committed in a worktree it had made itself with `wt switch --create` from Bash, under
  `.claude/worktrees/`, with no EnterWorktree (measured 2026-12-04; that session's sandbox could write
  the whole checkout, its directory being one the session was launched with). Which of platform,
  build, managed settings and launch directories makes the difference is not yet separated: try the
  commit, and on `index.lock` use the fixes above. Never clone the repository a second time to get around it: a clone is a full copy with
  nothing tracking it. A worktree that an earlier session made is the exception to these fixes: never
  write in it (SKILL.md, A stream across sessions). (A shared clone pinned at one commit, only to gate or measure it and never to
  commit in, is a different tool: skill `scratch-copies`.)
- **It pushes before it dispatches.** A subagent's worktree starts from the base as fetched from the
  remote, so commits only in the checkout are not in it. Where hooks run, one warns at dispatch when
  the checkout has commits on no remote; `git log --oneline HEAD --not --remotes` lists them.
- **A person works in a worktree through `wt switch`**, never in a checkout a session owns.

## Measurement: relative against absolute path

Claude Code 2.1.353, Linux, 2026-12-20. One session made four EnterWorktree calls by path.

1. From the main checkout, the relative path `.claude/worktrees/<name>`: it entered, and the result
   came 0.08 seconds after the call.
2. From inside another worktree, the same relative path: it raised a permission prompt. The prompt
   was turned down after about 8 minutes.
3. The same call again: a prompt, answered after about 3 minutes. The call then failed. The tool read
   the path against the worktree the session was in, where that folder does not exist.
4. The absolute path of the same worktree, twice: each entered, with the result within 0.2 seconds of
   the call.

No screen was seen. The times show the absence of a prompt. A result within 0.2 seconds leaves no
time for an answer. A call that raised a prompt took minutes.
