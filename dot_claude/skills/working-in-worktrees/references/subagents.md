# Subagents in worktrees, in full

This page holds the section 'Subagents and the sandbox' of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Giving a subagent `isolation: worktree` creates a worktree on a fresh branch for it.

- **Its base is whatever the remote has**, fetched at creation where `wt-fetch-base` is enabled.
  Push the work it builds on first (a hook warns at dispatch when the checkout has commits on no
  remote). Where no hook runs, `git log --oneline HEAD --not --remotes` lists them. Have its prompt name the expected base commit, so it can check. For a stream's
  branch: SKILL.md, A stream across sessions, rule 4.
- **It installs before any gate**, like any new worktree.
- **A builder that cannot commit keeps what it hands back outside its worktree.** One without
  signing access stages its work (`git add`) and stops; anything else the coordinator needs from it
  (a report, a log, a measurement, a generated file it was told not to stage) goes to a directory the
  dispatch names outside the worktree. Claude Code removes a subagent's worktree at hand-back when it
  judges it unchanged (the Agent tool's own description: "auto-cleaned if unchanged"), and a gitignored or never-staged output can go with it. Reported from a
  managed machine on 2026-12-11 (platform and build not recorded): such an output was deleted at
  hand-back.
- **The dispatching session owns the cleanup**: review, land, then hand the removal over.
  - A subagent's finished worktree stays in the worktree directory.
  - Once its work is landed, the person removes it in their own terminal.
  - First do the checks in Removing it.
  - Hand the removal over when a list is due (SKILL.md, Removing it, step 4).
  - A session that ends with unlanded work in a worktree it created names the branch and its commit
    in its handoff.

No session runs a removal, its subagents included.
