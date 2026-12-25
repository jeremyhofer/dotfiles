# Removing it, in full

This page holds the section 'Removing it' of the skill, whole, with the scripts and the measurements, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Only when its work is on the target branch, you are not inside it, and no session will write in it
again. No session will once its stream is finished, or after you park. A park does not free a worktree whose branch holds work
that isn't on the target.
Under a pull-request route the stream finishes when the pull request merges; keep the worktree until
then for review changes, and expect the server may already have deleted the remote branch. Run these
from where the layout says to stand.

1. **Prove the work landed.** For a merged branch, `git branch --merged <target>` lists it. For
   cherry-picked work, use `git cherry -v <target> <branch>`: a `-` line is a commit whose change is
   already on the target, a `+` line is one that is not. An ancestry check reports every
   cherry-picked branch as unlanded.

   `-` lines alone do not prove it. `git cherry` passes over merge commits and over whitespace:
   - `git rev-list --merges <target>..<branch>` must print nothing. A merge commit it prints can hold
     a conflict's resolution or an edit that `git cherry` never reads. A person decides.
   - A `-` commit can differ from the target's in whitespace alone, such as indentation.
     `worktree-removable` compares with whitespace counting (`git patch-id --verbatim`). Where it keeps
     the branch, do not delete it on `git cherry`'s word.

   A squash of two or more commits shows `+` lines though its work landed:
   - `worktree-removable` keeps such a branch, so its list never names it.
   - Check the merged pull request. Then, when a list is due, name the branch and the pull request
     to the same seat or person.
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

   A domain may also deny the call with the permission rule `ExitWorktree(action:remove)`. Claude
   Code then refuses it before anything is removed. `keep` is not affected.

   The removal is the person's, run in their own terminal. SKILL.md, Removing it, step 4, says when a
   removal list is due, what to hand over and to whom. What `worktree-removable` (read-only) prints:

   - A sandbox hides processes. There it prints NO REMOVAL COMMANDS, names what it could not check,
     and gives `worktree-removable <repo>`.
   - Outside a sandbox, it lists each removable worktree. It prints no removal command.
   - Under a removable worktree, "its reflog alone holds N commits" names what the branch's removal loses. Read
     those commits (`git show <id>`), and send the line with `worktree-removable <repo>`.

   It prints no command because no form of removal is safe there.
   `git worktree remove` and
   `wt remove` first read the worktree's status with the repository's config. A session can name a
   filter in that config at any time, and the removal starts it as the person. No option turns
   filters off. A form that skips that reading forces the removal, and is never used.

   The forms a person can type are `wt remove --no-hooks --foreground <branch>`, or a plain
   `git worktree remove <path>` for a detached worktree. Both carry that risk, so whether to run one
   is the person's decision. After `wt remove --format=json`, `branch_outcome` says what happened:
   `deleted` means done, and a `retained_*` value says why the branch was kept. Without
   `--foreground` the removal runs in the background and its result goes to a log. `--no-hooks`
   stops the repository's removal hooks in worktrunk. Never `-y`, `-D`, `-f`/`--force`, `--reap` or
   `rm -rf`: a refusal means something is still there, and forcing it loses it.

   **History: a session's own removal, before the exemption was withdrawn.** Measured on Linux, Claude Code
   2.1.346, 2026-12-11, when the base still exempted the standard form: after ExitWorktree `keep`,
   that form, run from the checkout root, removed a worktree the session had made with EnterWorktree
   by name, branch included. The session's sandbox still listed the removed path as writable
   afterward, and its next sandboxed command mounted an empty read-only directory there, so
   `ls .claude/worktrees` inside the session still shows the name; `git worktree list` is the
   reading that counts. A managed machine reported the same removal failing with `EPERM` on the
   entered worktree's `.claude/` (2026-12-11, platform and build not recorded). The base no longer
   exempts the removal, so a session does not repeat it: the person removes the worktree from their terminal.
5. **Delete the branch on every remote it reached.** Do it only with the human's yes, or once Git
   reads it as merged: `git-branch-gone <branch> --delete`. It deletes only a tip that it finds
   integrated, and confirms with `git ls-remote`. Where it isn't installed, or it refuses, the deletion
   is the person's call.
   A branch only ever local needs nothing.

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
