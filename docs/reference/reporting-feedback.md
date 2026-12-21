# Reporting feedback on this base

This page is a status list for anyone who runs this base, with or without an overlay (a private
layer of their own) on top. Answering it tells the base's owner which configuration points are
used, which behaviors work on your machine, and where the base falls short. It assumes nothing
about your setup: no employer, no managed machine, no fleet of long-running sessions. Where an item
does not apply to your setup, skip it, or answer "n/a" and name the reason.

The check is read only. Change, install, commit, push and apply nothing while you answer it. It is
safe to hand to a session on the machine, with the section "The prompt" as its instruction.

## What to leave out

The base is public; your overlay and your machine are not. Answer in the base's terms: "base point
X is unfilled" is about the base, and says nothing private.

- Report needs and gaps only. Give no values, file contents, names, paths, tool versions beyond the
  base's own, or the state of your repositories.
- For a blocked behavior, give a class and not a cause (see section B of the prompt). Which control
  blocks it stays with you.
- Give no credential detail. Say only whether the base point for one would serve.
- Rules that bind you, such as an employer's or a host's, win. Leave an item out and say so.
- Read the answer yourself and redact it before any of it leaves the machine.

## How to answer

- Answer only the items listed. Do not search for others.
- Mark each answer **seen** (read or run) or **inferred**.
- For a configuration point, use one word:
  - **filled**: you set it.
  - **default**: left at the base's default.
  - **absent**: not in the base you have applied (a point newer than your last apply).
  - **replaced**: your overlay does it another way; say in general terms what the base point lacked.
- For a behavior, use one word: **works**, **partly**, **fails** or **blocked**. A blocked behavior
  also names a class: machine policy, needs admin, missing tool, or unknown.
- Where you do not use a point or behavior, such as a feature of a fleet you do not run, answer
  "n/a" and move on.

The configuration points are documented in [`private-layer.md`](private-layer.md), and the
seat-related ones in [`setting-up-a-seat.md`](setting-up-a-seat.md).

## The prompt

```text
I want a status list for this machine against the public dotfiles base it runs. The machine may
also run an overlay of my own on top. Read only: change, install, commit, push and apply nothing.
I'll read the result and redact it before any of it leaves this machine.

Answer only for the items listed. Don't search for others. Report each in the base's terms, never
the overlay's contents: no values, file contents, names, paths, tool versions beyond the base's
own, repository state, or detail of any policy, setting or credential that binds this machine.
Where a rule limits what may leave this machine, it wins: leave the item out and say so. Where an
item doesn't apply to this setup, skip it or answer "n/a" and name the reason.

First: the base commit applied here and its date. Not the overlay's.

A. Configuration points. For each, one word: filled, default (left at the base's default), absent
(not in the applied base), or replaced (the overlay does it its own way; say in general terms what
the base point lacked).
- chezmoi data: work, personal, overlayRepo, domain, claudeWorktrees, miseActive, miseStrict,
  toolchainFloor, installFoundation, postApplySkip, skipSkills, sopsSecrets, trustCheck,
  nightlyAudit, machineSnapshot, slowSuiteCheck.
- start file: startFileGoal, startFileDecisionsDir, startFileOwnReposDir, startFileSkip,
  startFileMemoryOff, startFileImport.
- ~/.dotlocal: zshrc, gitconfig, tmux.conf, ssh/config, Brewfile.role, bootstrap.d stages,
  claude/CLAUDE.md, claude/settings-declared, skills/, fleet-canonicals/launch.env,
  context-budget, mise/miserc.extra.toml, mise/required-files, lint-tasknames/allowances.toml,
  worktrunk.toml, hooks/post-worktree-create, hooks/post-clone, git-secret-scan/,
  sandbox-route-scan/expected, local-context/.
- fleet: the repository manifest ~/Devel/mani.yaml; the fleet record's seat keys canonicalRole,
  canonicalManager, canonicalWrites, canonicalData, canonicalDuties, canonicalRegister,
  canonicalDecisions, canonicalOwnFiles.

B. Behaviors. For each: works, partly, fails, or blocked (class only: machine policy, needs admin,
missing tool, unknown).
1. The base start file loads in every session.
2. The base skills and its six agents load (builder, checker, critic, cold-reader, finder,
   researcher).
3. Commit gates run on commit through run-repo-gates, including in a repository with no fleet
   manifest entry.
4. The publish guard and the secret-leak guard refuse what they should.
5. The writing check runs after an edit.
6. The sandbox runs, and `sandbox-grants check` passes.
7. A seat starts, parks and is refreshed from its handoff with fleet-canonicals; fleet-wait wakes
   it.
8. Sessions message each other.
9. A worktree is made with wt and listed by worktree-removable.
10. mise installs the declared toolchain, and its checks pass.
11. Commits are signed.
12. claude-usage-report and the status line work.
13. If claude-context-probe exists, run it and give only its verdict lines.

C. Gaps, one line each in general terms: anything the overlay does that no point above covers, and
anything a session here had to find out that a base skill or page should have told it.

D. Friction with the base: what breaks, is slow, or is done by hand, with how often where you can
tell.

Mark each answer seen (you read or ran it) or inferred.
```
