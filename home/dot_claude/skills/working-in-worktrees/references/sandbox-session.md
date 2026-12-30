# Inside a sandboxed Claude Code session, in full

This page holds the section 'Inside a sandboxed Claude Code session' of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

These are properties of Claude Code's sandbox and its worktree tools, not of git. A plain shell, or a
machine where Claude Code's hooks are not available, has none of them.

- **Entering and leaving.** Open to every session (Who works where). The EnterWorktree tool with a
  *path* enters an existing worktree; with a *name* it creates a new one (Creating one, step 3). Without worktrunk's plugin, EnterWorktree by
  name still works and makes a plain git worktree; `wt switch --create` then entering by path works
  only where the session can write `.git/worktrees`, which is never in the repository it started
  in. With `~/.dotlocal/worktree-cap` there, it is refused in every repository. So the session has no
  way of its own to make a worktree in another one. ExitWorktree with `keep` returns the session to where
  it entered from; its `remove` is never used (Removing it, step 4).
- **A session writes the directory it stands in, plus the repository's `.git`**, except `config`,
  `hooks/` and `worktrees/` there, which stay read-only (inside `worktrees/`, only the entries of
  the worktrees Claude Code gave it are writable); its subagents share that write set live. In a standard
  clone a session started in the checkout can therefore write the checkout's files and those of
  every nested worktree, but commit only in the checkout and in the worktrees Claude Code gave it
  (Who works where); the per-worktree git data of the others is read-only to it. After EnterWorktree it writes only the worktree it
  entered: the checkout it left becomes read-only, for its subagents too, until ExitWorktree. The consequence for landing: a session lands from the checkout of the target after
  ExitWorktree, never into it from a worktree. A fast-forward run from the wrong place fails with
  `Read-only file system`, sometimes after writing part of the change under a writable
  subdirectory: check `git status` and restore those files. So in neither shape does a session
  create a worktree of its own repository from Bash: in a standard clone `.git/worktrees` refuses
  it, and in a bare container the default branch's directory is itself a worktree, so a sibling
  cannot be created there either (`could not create leading directories … Read-only file system`).
  Use EnterWorktree by name, or a subagent with `isolation: "worktree"`.
- **Push a new branch with `git push origin <branch>`, without `-u`.** `.git/config` is read-only,
  so `-u` pushes the branch and then fails to write its upstream key. `git branch -d` warns the same
  way, because it cannot drop the branch's section from `.git/config`. The branch is deleted all the
  same. Leave the section; it does no harm.
- **Protected paths show as untracked files.** The sandbox mounts empty placeholders over paths it
  protects (settings files, shell profiles and similar), and git lists them as untracked. A session
  killed mid-command leaves them on disk as real empty files, outside any sandbox; from a normal
  shell, `claude-mask-sweep` lists those. It deletes nothing, and nor should you while a session is working:
  a command that starts meanwhile can lose its file.
- **Do not add a placeholder to `.gitignore`.** The sandbox's own rules forbid staging, committing,
  deleting, moving or ignoring one. Leave them untracked and work around them: stage by name, never
  `git add -A`, which refuses a device placeholder or commits a stale empty file. `land` passes a
  placeholder of either form, a device file or an empty unwritable file with a masked name, and
  refuses other untracked files. A whole-tree linter or formatter (`prettier .`, `ruff format
  --check`, a spell checker) opens them
  and fails, typically `Permission denied`: give it the file list from `git ls-files`, or have it
  skip files that are not regular. Some repositories listed placeholders in `.gitignore` before
  this rule; the next bullet is what that listing costs.
- **An ignored placeholder hides from a clean check.** Git counts an ignored path as clean. So a
  removal in the sandbox would pass its clean check, and stop halfway at a placeholder that it can't
  delete. No removal is run anywhere, in the sandbox or outside it. The base grants no exclusion for
  one. Where hooks run, `claude-worktree-hook` refuses every form, ExitWorktree's `remove` included.
  The worktree stays (SKILL.md, Removing it, step 4).
- **`worktree-removable` cannot see processes from a sandbox**, so it cannot say there which
  worktrees are free.
- **Use the Write tool for a text that names a removal command to tell people not to run it.**
  Where hooks run, `claude-worktree-hook` reads a Bash command's text. So it refuses a heredoc or an
  `echo` that holds `wt remove` or `git worktree remove`, as if that ran the removal. The Write and Edit tools pass no
  command text through the hook.
- **Do not follow Claude Code's own sandbox note on removal.** Its always-on text says `git worktree
  remove` fails in the sandbox and to give the person the command. Give no one that command: it is
  not safe outside the sandbox either (`references/removing.md`).
- **Inside a worktree Claude Code gave the session, its isolation guard refuses compound
  commands**, whatever `worktree.bgIsolation` says: that key decides only whether a session must
  enter a worktree before writing, not what the guard does once it has. It applies to a session
  after EnterWorktree and to a subagent launched with `isolation: "worktree"`, and refuses with
  "…is too complex to verify that it stays inside the worktree" or "…names git in a form too
  complex to verify". It needs no git command to fire: a `cd $DIR && …`, a heredoc, a loop or a
  variable in a path is enough. Measured across the home machines' transcripts on 2026-11-22: about
  1,300 refusals on Claude Code 2.1.302 to 2.1.330, about half of them in commands that never named git. Run plain,
  separate commands with literal paths, and name a path with `git -C <path>` rather than relying on
  the current directory, which can drift after leaving.
- **Each command has its own network namespace**, so a server started in one command cannot be
  reached from the next. Start the server and the client in the same command.
