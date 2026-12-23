# Working in one, in full

This page holds the section 'Working in one' of the skill, whole, including the three port rules, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

- **Run every gate inside the worktree**, never two at once in the same one: they share build output
  and collide.
- **Use the worktree's own ports.** A fixed or shared port lets a server from another checkout
  answer, and a test then passes against the wrong build. Three rules close that:
  - **Every server a test, gate, tool or agent starts takes a port derived from its checkout's root
    path** and a purpose unique among the servers that can run at once there (name the lane where
    several do: `site:e2e-chromium`, `site:e2e-firefox`). Treat the main checkout and a CI run
    directory as checkouts too; classify none as exempt. Derive through the one helper the
    repository or domain ships, never a hash of your own, so every caller gets the same number.
  - **Reuse is off and the bind is strict.** A test runner never adopts a server it did not start
    (Playwright's `reuseExistingServer: false`), and a taken port fails the start (`--strictPort`
    or the tool's equivalent) rather than moving to another one.
  - **A fixed port is only for a person's own session or a program configured to reach it**, listed
    in the repository's documentation and in the domain's table, unique across the domain and
    outside the derived range. A server an agent or tool starts never takes one, even for the same
    target; no test connects to one; and no server sits on a tool's default port by omission
    (Angular's 4200, Vite's 5173).

  Stop a server by its process id, never with `pkill -f <pattern>`: the pattern is in `pkill`'s own
  command line, so it kills itself.
- **Gitignored inputs are invisible.** A linter or cache that skips ignored paths can go quiet in a
  worktree without failing. When a gate passes suspiciously fast, check that it saw the files.
- **A shared build cache replays other worktrees' results.** When worktrees share a task cache, a
  gate in one can report green from tasks that ran in another, which is sound only if the inputs are
  identical. For a run that has to prove something, read which tasks executed and which were
  replayed, or bypass the cache for it.
- **Stage explicit paths.** `git add -A` in a shared checkout sweeps up whatever else is uncommitted.
- **Read the command's own output, not a pipeline's status.** `<tests> | tail` reports `tail`'s
  status, which hides a failure.

## Do you need one: the original wording

This is the text SKILL.md condenses in its "Do you need one?" section.

## Do you need one?

Work in a worktree when **either** holds:

- **More than one writer may touch the checkout at once**: parallel agents, fanned-out subagents, or
  a person editing it while you work.
- **Landing has an outside consequence**: the branch must be reviewed, gated or released before it
  reaches the shared branch.

Otherwise work in the checkout directly. Whether the session is in the background or interactive is
not the test.

**One worktree per stream of work, not one per change.** A stream is one tracked item or one thing
asked for. Land from it as often as the work needs and remove it once, when the stream is finished.
Many short-lived worktrees for one stream each leave a removal behind, and removal is often a
person's job (below). A stream that never ends, such as a daily log, keeps one standing worktree, and
says so.

**Reading or comparing code is not a stream.** Review a branch with `git diff <base>...<branch>`,
`git log -p` or `git show`, not by staging its diff onto a detached checkout. A worktree made only
to run or compare an older commit holds no edits. Its removal is handed over in the sitting that
made it.
