# Subagents in worktrees, in full

This page holds the section 'Subagents in worktrees' of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Giving a subagent `isolation: worktree` creates a worktree on a fresh branch for it.

- **Its base is whatever the remote has**, fetched at creation where `wt-fetch-base` is enabled.
  Push the work it builds on first (a hook warns at dispatch when the checkout has commits on no
  remote), and have its prompt name the expected base commit, so it can check.
- **It installs before any gate**, like any new worktree.
- **A builder that cannot commit keeps what it hands back outside its worktree.** One without
  signing access stages its work (`git add`) and stops; anything else the coordinator needs from it
  (a report, a log, a measurement, a generated file it was told not to stage) goes to a directory the
  dispatch names outside the worktree. Claude Code removes a subagent's worktree at hand-back when it
  judges it unchanged (the Agent tool's own description: "auto-cleaned if unchanged"), and a gitignored or never-staged output can go with it. Reported from a
  managed machine on 2026-12-11 (platform and build not recorded): such an output was deleted at
  hand-back.
- **The dispatching session owns the cleanup**: review, land, then remove, as above. A subagent's
  finished worktree is left behind in the worktree directory; once its work is landed, the removal is
  the person's, in their own terminal: after the checks in Removing it, run `worktree-removable` and
  hand its commands to your program manager. A session that ends with unlanded
  work in a worktree it created names the branch and its commit in its handoff.

No session runs a removal, its subagents included.
