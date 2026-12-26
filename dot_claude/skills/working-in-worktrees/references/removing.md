# Removing it, in full

This page holds the section 'Removing it' of the skill in full, with the scripts and the reasons. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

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
   - `worktree-removable` keeps such a branch.
   - Check the merged pull request: it shows that the work landed.
2. **Prove nothing in it exists only there**, gitignored files included:

   ```sh
   find <path> -type f -not -path '*/.git' -not -path '*/node_modules/*' | while read -r f; do
     git cat-file -e "$(git hash-object -- "$f")" 2>/dev/null || echo "ONLY HERE: $f"
   done
   ```

   Move anything it prints somewhere durable first.
3. **Prove it is clean**: `git -C <path> status --porcelain` prints nothing but the sandbox's
   placeholders (`references/sandbox-session.md`). Staged, unstaged and intent-to-add
   (`git add -N`) leftovers are all work that may exist only there. In a worktree you made,
   resolve every line. Commit it to the branch, or review it and revert it. In one
   another session left behind, revert nothing you did not write. Report what is there and hand it
   to the person.
4. **Delete the rebuilt folders, and keep the worktree in place.** A session removes no worktree, and
   hands no one a removal. No removal is safe yet (Why no removal is run, below).

   A session that entered it exits with ExitWorktree `keep`. Never use ExitWorktree's `remove`: it
   refuses inside the sandbox and does not go through worktrunk. A domain may also deny the call with
   the permission rule `ExitWorktree(action:remove)`. Claude Code then refuses it before anything is
   removed. `keep` is not affected.

   Delete only ignored folders that a tool rebuilds, such as `node_modules`, a virtual environment or
   build output. Check each folder first. This exits 0 for an ignored one:

   ```sh
   git -C <path> check-ignore -q <folder>
   ```

   If it exits 1, delete nothing there. A link can exit 1 where the folder would not: a pattern with a
   trailing slash, such as `node_modules/`, matches no link.

   Then tell a link from a real folder. This exits 0 for a link:

   ```sh
   [ -L <path>/<folder> ]
   ```

   Delete a link itself, never its target. `rm` with no trailing slash deletes only the link:

   ```sh
   rm <path>/<folder>
   ```

   Delete a real folder by its name in full, as here:

   ```sh
   rm -rf <path>/node_modules
   ```

   If the sandbox refuses a deletion, as it can in a worktree that an earlier session made, force
   nothing. Name the worktree in the handoff.

   Keep the worktree in place. Never delete its directory by hand.

   `worktree-removable` (read-only) helps with steps 1 to 3. It prints no removal command.

   - A sandbox hides processes, so there it names what it could not check.
   - "its reflog alone holds N commits" names commits that only that branch's reflog holds. Read
     them (`git show <id>`) as work that may exist only there.

   A path that was removed while a session listed it as writable shows as an empty folder in that
   session. `git worktree list` is the reading that counts.
5. **Delete the branch on every remote it reached.** Do it only with the human's yes, or once Git
   reads it as merged: `git-branch-gone <branch> --delete`. It deletes only a tip that it finds
   integrated, and confirms with `git ls-remote`. Where it isn't installed, or it refuses, the deletion
   is the person's call.
   A branch only ever local needs nothing.

## Why no removal is run

A finished worktree stays where it is until the base has a safe route.

- `git worktree remove` and `wt remove` first read the worktree's status with the repository's
  config. A session can name a filter in that config at any time, and the removal starts it with the
  access of whoever runs it. No option turns filters off. A form that skips that reading forces the
  removal.
- In a trial, both started programs planted in a fixture's repository. With hooks, fetch and the file
  watcher off, a planted filter still ran. Both also removed a worktree that had got a new commit.
- A session's removal also stops halfway: `.git/worktrees` is read-only in the sandbox, and the base
  grants no exclusion. Where hooks run, `claude-worktree-hook` refuses it in every form.
