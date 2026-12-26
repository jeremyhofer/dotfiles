# Failure signatures

This page holds the failure-signature table of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

| You see | It means | Do |
| --- | --- | --- |
| `protected branch`, `GH006`, `pre-receive hook declined` or "changes must be made through a pull request" on push | the target requires a reviewed pull request | push your branch and open a pull request against the target instead |
| `fatal: '<branch>' is already used by worktree at …` | that branch is checked out elsewhere | work in that worktree, or operate the other branch through its own worktree |
| `contains modified or untracked files` on a clean worktree | sandbox placeholders | the removal is the person's, in their own terminal. Hand it over when a list is due (SKILL.md, Removing it, step 4) |
| A hook refuses `git worktree add` or `move` | worktrunk owns worktree creation here | in a session, the EnterWorktree tool by name; otherwise the `wt` command the refusal names |
| `could not create directory of '.git/worktrees/<name>': Read-only file system` from `wt switch --create` | a sandboxed session cannot write its own repository's `.git/worktrees`; the branch was created anyway | `git branch -d <name>`, then the EnterWorktree tool by name (and `git switch <branch>` in it for an existing branch); never a second clone |
| A hook refuses `git worktree remove` or `wt remove` | a session can't remove a worktree; the removal is the person's | hand it over when a list is due (SKILL.md, Removing it, step 4) |
| `could not lock config file .git/config` from `git worktree add -b <branch> … origin/<base>` or `git branch -d` | the sandbox holds the repository's `.git/config` read-only, and a branch that tracks a remote branch, or a branch deleted with its configuration, writes there (measured for `git worktree add` on macOS 2.1.319, for `git branch -d` on Linux 2.1.334) | create with `wt switch --create` or the EnterWorktree tool, as above; a `git branch -d` that only warned did delete the branch, and `git config --get-regexp <branch>` shows whether configuration was left |
| `index.lock: Read-only file system` committing in a worktree by path | Claude Code did not give the session that worktree at `.claude/worktrees/`, so its git data is outside the session's write set | enter that worktree with EnterWorktree by path, then commit (ExitWorktree with `keep` after); or create one (EnterWorktree by name), or hand the commit to a subagent; do not clone the repository again. A worktree that an earlier session made: don't write in it (SKILL.md, A stream across sessions) |
| "This session is isolated in the worktree …, but this command runs git outside it" | the session, or a subagent it started, is inside an entered worktree, and Claude Code's guard holds its git commands there | run the command after ExitWorktree, or dispatch the work before entering (Who works where) |
| `wt-fetch-base: refusing to create …: no remote could be reached` | the base could not be fetched from `origin` or any fallback | bring a remote back; do not create from the stale local base |
| `worktree-cap: refusing to create a worktree …` | a limit in `~/.dotlocal/worktree-cap` is reached; nothing was made | go on in an existing worktree, or delete the ignored, rebuildable folders of a finished one; not `--no-hooks` or a plain `git worktree add` |
| `worktree-cap: cannot write the claim …` | the creation ran inside a sandbox, or `~/.local/state/worktree-cap` is a link or not the user's | in a sandbox, use Claude Code's worktree tool, which makes one in the starting repository only. A session has no way of its own into another. Else tell the person. Do not grant the folder |
| `worktree-cap: cannot read …` or `… is not installed` | the limits file is wrong, or the tool is not on `PATH` | tell the person; the file is theirs |
| `Read-only file system` after leaving a worktree | the session is not where the layout says to stand | stop; restore any half-written files; give the person the commands |
| `could not create leading directories … Read-only file system` creating a worktree from Bash | a sandboxed command cannot write a bare container's root | create it with the EnterWorktree tool by name; a person or an unsandboxed script uses `wt switch --create` |
| A commit or ref update fails with `Read-only file system` in a bare container's worktree | the container is in the old `.bare` shape, which the sandbox's git-directory rule does not cover | convert it (`fleet-repo check` prints the commands) |
| `fatal: this operation must be run in a work tree` | you are at a bare container's root | stand in the default branch's worktree |
| A new worktree far behind | its base was never fetched (`wt-fetch-base` not enabled, `--no-hooks`, or a plain git worktree) | fetch every remote, recreate from a named base |
| Tests pass here and fail there, or pass suspiciously fast | a borrowed install, missing build output, or an ignored input | install and build in this worktree |
| `address already in use` | another worktree's server | use this worktree's ports; stop the server by its pid |
| A cherry-picked branch reads as unmerged | ancestry cannot see a cherry-pick | `git cherry -v <target> <branch>`; before a deletion, it passes over merge commits and whitespace (`references/removing.md`) |
| `wt: command not found` in a script or over SSH, or `wt switch` leaves you in the old directory | the shell function is absent; only the binary ran | `command wt … --no-cd`, then `cd` yourself |
| `git commit` exits non-zero but the commit is there | a stale lock after the commit was written | check `git log` before retrying |
