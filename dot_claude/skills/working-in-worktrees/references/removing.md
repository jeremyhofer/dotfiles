# Removing it, in full

This page holds the section 'Removing it' of the skill, whole, with the scripts and the measurements, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Only when its stream is finished, its work is on the target branch, and you are not inside it.
Under a pull-request route the stream finishes when the pull request merges; keep the worktree until
then for review changes, and expect the server may already have deleted the remote branch. Run these
from where the layout says to stand.

1. **Prove the work landed.** For a merged branch, `git branch --merged <target>` lists it. For
   cherry-picked work, use `git cherry -v <target> <branch>`: a `-` line is a commit whose change is
   already on the target, a `+` line is one that is not. An ancestry check reports every
   cherry-picked branch as unlanded.

   A squash of two or more commits shows `+` lines though its work landed:
   - `worktree-removable` keeps such a branch.
   - Check the merged pull request. Then hand the removal command to the seat you report to, or with
     none to the person.
2. **Prove nothing in it exists only there**, gitignored files included:

   ```sh
   find <path> -type f -not -path '*/.git' -not -path '*/node_modules/*' | while read -r f; do
     git cat-file -e "$(git hash-object -- "$f")" 2>/dev/null || echo "ONLY HERE: $f"
   done
   ```

   Move anything it prints somewhere durable first.
3. **Prove it is clean**: `git -C <path> status --porcelain` prints nothing but the sandbox's
   placeholders (`references/sandbox-session.md`). Staged, unstaged and intent-to-add (`git add -N`) leftovers all make the
   removal refuse, and they are exactly what that refusal exists to surface. In a worktree you made,
   resolve every line by committing it to the branch, or by reviewing it and reverting it. In one
   another session left behind, revert nothing you did not write: report what is there and hand it
   to the person.
4. **Leave it, then hand the removal over.** A session that entered it leaves with ExitWorktree
   `keep`.

   Never use ExitWorktree's `remove`: it refuses inside the sandbox and does not go through
   worktrunk. A session can't remove a worktree, because the base grants no sandbox exclusion for a
   removal. A removal run sandboxed stops halfway, since `.git/worktrees` is read-only there and git
   counts an ignored placeholder as clean. `claude-worktree-hook` refuses it in every form.

   The removal is the person's, run in their own terminal. Hand over to the seat you report to, which
   your launch lines name; with none, to the person. Hand over what `worktree-removable` (read-only)
   gives when a list is due, not after each land:

   - A sandbox hides processes. There it prints NO REMOVAL COMMANDS, names what it could not check,
     and gives `worktree-removable <repo>`. Hand over that one command.
   - Outside a sandbox, it lists each removable worktree with its command. Hand over the commands.
   - Under a command, "its reflog alone holds N commits" names what the branch's removal loses. Read
     those commits (`git show <id>`), and hand the line over with the command.

   The commands it prints in the person's terminal:

   ```sh
   wt remove --no-hooks --foreground <branch> --format=json
   ```

   `<branch>` is the worktree's branch, which is usually also its directory's name; for a detached
   worktree, which has none, the command is a plain `git worktree remove <path>`. After the person
   runs it, `branch_outcome` says what happened: `deleted` means done, and a `retained_*` value says
   why the branch was kept. Without `--foreground` the removal runs in the background and its result
   goes to a log. `--no-hooks` is part of the form on purpose: the repository's removal hooks must
   not run. Never `-y`, `-D`, `-f`/`--force`, `--reap` or `rm -rf`: a refusal means something is
   still there, and forcing it loses it.

   **History: a session's own removal, before the exemption was withdrawn.** Measured on Linux, Claude Code
   2.1.346, 2026-12-11, when the base still exempted the standard form: after ExitWorktree `keep`,
   that form, run from the checkout root, removed a worktree the session had made with EnterWorktree
   by name, branch included. The session's sandbox still listed the removed path as writable
   afterward, and its next sandboxed command mounted an empty read-only directory there, so
   `ls .claude/worktrees` inside the session still shows the name; `git worktree list` is the
   reading that counts. A managed machine reported the same removal failing with `EPERM` on the
   entered worktree's `.claude/` (2026-12-11, platform and build not recorded). The base no longer
   exempts the removal, so a session does not repeat it: the person removes the worktree from their terminal.
5. **Delete the branch on every remote it reached** (`git push <remote> --delete <branch>` for each),
   then confirm with `git ls-remote`. A branch only ever local needs nothing.

If a removal is refused and you cannot see why, stop and hand it to the person, with the exact plain
command to run. Do not look for a way around the refusal.

**Before handing any removal to a person, run steps 1 to 3 yourself.** Hand over only a command
those checks say will succeed, or say what is still in the worktree; a command that will be refused
moves the investigation onto them. If a leftover genuinely has to be forced, snapshot it first
(`git-snapshot --untracked -C <path>`) and name the ref it prints alongside the command.

## Why a session cannot remove one, and a refused removal

A session can't remove a worktree: the base grants no sandbox exclusion for a removal, so one runs
sandboxed and stops halfway (`.git/worktrees` is read-only there), and `claude-worktree-hook`
refuses it. The removal is the person's, run in their own terminal.

If the person's removal is refused and you cannot see why, repeat steps 1 to 3. Then hand over
the refusal and the command they ran.
