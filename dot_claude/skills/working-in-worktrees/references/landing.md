# Landing it, in full

This page holds the section 'Landing it' of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

**First, which branch does this land in, and may you merge into it yourself?**

- **The target is the branch you cut from.** A worktree branched off `main` lands in `main`. A
  worktree branched off a feature branch lands back in that feature branch, never past it into
  `main`: the feature branch reaches `main` by its own route later. Name the base when you create
  the worktree (`--base <branch>`) and land into that same branch.
- **Many shared branches cannot be merged into locally at all.** Where a branch requires a reviewed
  pull request (common for `main` in a team repository), the route is: push the worktree's branch,
  open a pull request against the target, and stop. The review and the merge happen there, by the
  people allowed to do them. A direct merge and push to such a branch is either refused by the
  server or, worse, accepted and bypasses review.
- **How to know, in this order; the first that answers decides:**
  1. **The repository's context file** (`AGENTS.md`, `CLAUDE.md`), where it says how work lands.
  2. **This domain's half**, which says whether this machine's repositories use pull requests at
     all, and names any review forge by host.
  3. **Where `origin` lives** (`git remote get-url origin`). On a hosted review forge (`github.com`,
     `gitlab.com`, `bitbucket.org`, or a host the domain half names), the target takes a pull
     request. On anything else (a self-hosted forge, a network or local path, no remote at all),
     merge locally.
  4. **Still unclear: ask** before merging into a branch you did not create.

  A branch you created yourself in this stream (a feature branch, a sub-branch of it) is always
  yours to merge into.
- **When the answer is a pull request, it holds even if you cannot open one.** With no forge CLI or
  no web access, push the branch, tell the person which branch to open it from and against which
  target, and stop. Being asked to "land" the work does not change the route; merging into the
  target locally instead commits it to a history the review has not seen.

**Then land by the repository's own route**, which this domain's half names: a fast-forward into the main
branch, a merge commit, a cherry-pick of reviewed commits, or a separate integration branch with the
main branch reserved for releases. `wt merge` squashes, rebases and removes the worktree by default,
so use it only where that is the route, or with the flags that make it so. In a session, `wt merge`
takes `--no-remove`: the worktree hook refuses it without that flag, since the removal is the user's.

- **Land in a checkout of the branch the work was cut from.** For `main`, that is the main checkout of
  a standard clone, or `<repo>/main/` in a bare container. For another branch, it is a checkout that
  has that branch out. Leave the worktree you worked in first.
- **Never reach the main branch another way**: not by pushing the branch to the remote's main branch,
  and not by moving the main branch's ref from inside the worktree. Both skip the checkout that
  serves it. After the land, push the target branch (`git push <remote> <target>`).
- **Push to a public remote from the main checkout.** The pre-push publish check refuses a push from
  a worktree, with "checked out: not main".
- **Verify on the remotes**: `git ls-remote <remote> refs/heads/<branch>` on each remote names the
  new commit. Ahead/behind counts read local tracking refs, which can be stale.
- **Cite the landed commit**, the one on the target branch. A cherry-pick makes a new commit; the
  worktree branch's id does not exist on the target.
- **Refresh the target checkout's dependencies** when the landing changed a lockfile: the checkout
  someone runs the app from keeps the old packages otherwise.

To keep working in the same stream and session, go back into the same worktree and bring it level with the
target (`git merge --ff-only <target>` inside it, only where the branch is an ancestor of the target).
