# Creating one, in full

This page holds the section 'Creating one' of the skill, whole: the five steps with the fetch, the EnterWorktree and `wt switch --create` routes and their measurements. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

1. **Start from where the layout says** (`layouts.md`): the main checkout of a standard clone, or
   the default branch's worktree of a bare container. Never from inside another worktree, from a
   subdirectory, or from a bare container's root. A session that leaves a worktree returns to
   where it entered from, and if that place is gone or read-only, the next step fails.
2. **The base must be freshly fetched.** `wt switch --create` on its own branches from the LOCAL
   base and never fetches, and a push through a multi-URL remote does not update the other remotes'
   tracking refs, so an unfetched base can be weeks old. Where `wt-fetch-base` is enabled
   (`git config fetch-base.enabled true`), creation fetches the base from `origin`, falls back to the
   remotes named by `git config fetch-base.fallback`, starts the new branch at the fetched commit,
   and refuses to create anything when none of those can be reached. With no `origin` and no listed
   fallback, it goes on with no fetch and no refusal, so the base can be stale. There, and where it
   is not enabled, fetch first: `git fetch --all`.
3. **Create it from a named base.**

   *A subagent* gets one by being launched with `isolation: "worktree"`, and *a sandboxed session*
   with the EnterWorktree tool, by name. Where worktrunk's Claude Code plugin is installed, both go
   through its WorktreeCreate hook, which runs `wt switch --create` outside the sandbox, so the
   layout, the fetch and the creation hooks all apply. Without the plugin, Claude Code makes a plain
   git worktree under `.claude/worktrees/` that skips all three. **For an existing branch**, enter by
   name, then run `git switch <branch>` in the new worktree; this works as long as no other worktree
   has that branch checked out, and a branch the checkout holds is committed on in the checkout.

   EnterWorktree by name creates the worktree in the repository the session was launched in, not
   the one its shell has `cd`'d into: measured on Linux, Claude Code 2.1.346, 2026-12-11, a session
   launched in one repository and standing in another got its worktree under the launch repository's
   `.claude/worktrees/`. And a path never trusted can stop on Claude Code's workspace-trust prompt,
   which the person has to accept (seen the same day in a background session); expect that stall
   in an unattended one.

   *A person or an unsandboxed script* uses the command below. **A sandboxed session does not, in
   the repository it started in:** the sandbox holds that repository's `.git/worktrees` read-only, so
   `wt switch --create` fails with `could not create directory of '.git/worktrees/<name>': Read-only
   file system` after it has already created the branch (delete the branch with `git branch -d`). In
   another repository granted whole, it works without `~/.dotlocal/worktree-cap`.
   Measured without that file on Linux, Claude Code
   2.1.334, 2026-12-01: refused as described, and the repository's `.git/config` is read-only too, so
   the `git branch -d` warned `could not lock config file .git/config` and still deleted the branch.
   On macOS, Claude Code 2.1.319, under an administrator-required sandbox, the same command succeeded
   in a session's starting repository (2026-12-01). So without the file it may work; when it is
   refused, fall back as above.

   **With `~/.dotlocal/worktree-cap` there, no sandboxed `wt switch --create` works.**
   `worktree-cap` cannot write its claim there, so nothing is made. EnterWorktree and
   `isolation: "worktree"` create only in the session's own repository. So the session has no way of
   its own to make a worktree in another one. Ask the person, or that repository's session.

   ```sh
   wt switch --create <branch> --base <base> --no-cd -y --format=json
   ```

   The JSON names the new path. `--no-cd` keeps your shell where it is, which is what a script or an
   agent wants; `-y` skips approval prompts. Worktrunk puts the worktree where the repository's
   layout says (nested under `.worktrees/` or `.claude/worktrees/` in a standard clone, beside the
   branches in a bare container) and runs the repository's creation hooks.

   **A creation can be refused at a limit.** This applies where `~/.dotlocal/worktree-cap` is there.
   `worktree-cap` then checks `wt` and Claude Code's WorktreeCreate alike. The message names the limit.
   It also counts claims: creations still running or failed, each for 10 minutes at most.

   - Go on in an existing worktree.
   - At `packages` or `free-gib`, you may delete the ignored, rebuildable folders of a finished one.
   - At `new-per-day`, deleting folders does not help. The count resets at midnight.
   - Don't get past it with `--no-hooks`, a plain `git worktree add` or `fleet-repo`.

   The tool does not check those three. It no longer counts a worktree that was removed today.

   Claude Code's WorktreeCreate runs as a hook, outside the sandbox, so it can write the claim.

4. **Check the base you got**: `git -C <path> log -1 --format='%h %s'` names the commit you expect.
5. **Install before any gate.** Run the repository's frozen install in the new worktree (`npm ci`,
   `uv sync`, and so on, once per package root). Without it, Node resolves the parent directory's
   `node_modules`, gates silently test the wrong dependencies, and dependency work can corrupt the
   other checkout. A worktree also has no build output and no gitignored local files; anything a
   gate expects there has to be built or copied first.

## The `wt` function

**`wt` is a shell function as well as a binary, and only the function can change directory.** A
program cannot move its parent shell, so `wt switch` is a function the shell rc defines around the
binary. A non-interactive shell (a script, a CI step, `ssh host '…'`) does not read the rc, so there
`wt` is `command not found`, or the binary runs and leaves you where you were. In those contexts call
`command wt … --no-cd` and `cd` to the path yourself; `command wt list` prints each worktree's path.

