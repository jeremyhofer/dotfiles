# Handoff and park rules: the tails

Open this when a rule on the `parking-and-handoff` page names it, or when a step or handoff rule has
an edge the page does not cover. Headings follow the page's. Path:
`~/.claude/skills/parking-and-handoff/references/handoff-details.md`.

## When this runs, and what outranks it

- A ramp-down hook, where the domain has one, injects the park steps at the usage threshold. Where
  hooks are barred or absent, nothing interrupts you: watch your own usage on the status line, or let
  the human say when.
- `claude-usage-override status` exits 0 while an override is active, and its line says until when
  and why. The human sets one temporary override that stands down every usage-based throttle until a
  stated time. It expires by itself. Never set, extend or clear it on your own initiative.
- A `/compact` or trim the human asks for stays allowed at any threshold.

## The five steps

- **Step 1, the worktree.** The primary checkout is the directory the declared launch starts in
  (`canonicalLaunchDir`). Never park from a worktree entered mid-session.
- **A kept worktree.** Enter it by path (`EnterWorktree` with `path`) before you commit in it.
- **Step 1, the audit's limit.** Under the Bash sandbox the PID namespace is isolated, so `ps` sees only
  the sandbox and a session cannot enumerate its own OS descendants.
- **A watch promised to a peer** ("X is armed and I'll tell you the moment Y") outlives the session in
  the peer's plans, while the watch dies with it. The work's tracker entry names each: what it watches,
  who was promised, and whether the successor re-arms it or tells that peer it ended. A watch nobody
  carries forward fails silently: the peer goes on waiting for a message that never comes.
- **Decision procedure for what is running.** At a natural stopping point, kill it: nobody is waiting
  for its result. Transitive or already-orphaned leftovers are residue: kill them. Meaningful work
  still going, when the park only protects the main session against a usage limit: let it run.
  Killing it spends finished work to save nothing.
- **Subagents** are listed by `ListAgents` where it exists; it also lists peer sessions, which are not
  yours to stop. Background jobs (`run_in_background`, `Workflow`) are ones you issued and hold ids
  for, so this is something you know, not something to discover.
- **What the session made** (none of it is running, so the running-list does not reach it): each
  worktree it created, entered or not (`wt list` in each repository it worked in); each branch it
  pushed; each scratch tree outside its temporary root (a scratch clone, a probe run directory). The
  seat that made a thing removes it once the work that needed it has landed, in this sitting, except
  a worktree, which a session can't remove:
  - the worktree: the removal is the person's, in their own terminal. Run `worktree-removable` in the
    owning checkout and hand its commands to your program manager, who passes them on, so the handoff
    names each leftover worktree with its command (skill `working-in-worktrees`). The tool may be
    unable to check processes, as in a sandbox. Then hand on `worktree-removable <repo>` and name
    the worktrees;
  - the remote branch: `git-branch-gone <branch> --delete`, then confirm with `git ls-remote`;
  - one it keeps goes into the work's tracker entry with its reason; one it cannot remove goes in with
    what blocks it, for whoever can;
  - the temporary root itself needs nothing where `claude-scratch-hook` is wired: its `session-end`
    deletes the whole root.
- **Step 1b** is the "no loose ends?" question, asked by the session before the human has to. Walk
  the whole session, not its last hour. Findings count whether they came from you, a reviewer or a
  peer. So do changes committed but not yet applied on every machine that consumes them. The tracker is the register where the project has one.
- **Steps 2 and 3.** The tracker entries come before the commit, so that the commit takes them and
  nothing is left uncommitted when you stop. The start file's standing yes covers a push in the human's
  own repositories; any other repository's own `AGENTS.md` says whether you may push.
- **Step 5.** A compaction costs about one full-history request, so it is cheap only at roughly 60%
  fill or less with a warm cache. Whether the agent view still reads a "Pending your decision" statement
  as asking is unmeasured; the record, not the phrasing, keeps the ask reachable.

## The presence mark

The mark, read from the human's prompts in a seat and from `presence set` and `clear` records, says
the human is in that seat. It ends 15 minutes after his last prompt or `set`. While it is live, the
hub's `follow`, `request refresh` and `request down` for the seat are refused. Without the clear, a
park he ordered waits out the 15 minutes. The tool cannot tell an ordered park from a park at the
context gate. At the gate he may be typing his answer, so that park keeps the mark.

## Where the handoff goes

- `docs/reference/fleet-sessions.md` in the base's checkout (`chezmoi source-path`) is the full
  lifecycle: where every file lives, the sandbox entries each role needs, and setting up a machine.
- The directory is the `handoffs` key of `fleet-canonicals`' configuration file (`fleet-canonicals
  --help`, "configuration"). Handoffs are committed to it so they are versioned and read cold.
- Draft under `$TMPDIR`, never under the shared temporary root (`/tmp/claude/`, `/private/tmp/claude/`
  on macOS): every sandboxed session can write there, so one session's draft can overwrite another's.
- `stage` writes `YYYY-MM-DD-HHMM-<name>-park.md`, or `-checkpoint.md` with `--kind checkpoint`, and
  never overwrites a staged file. Staging needs your Bash sandbox to write `$FLEET_STATE` (default
  `~/.local/state/fleet-canonicals`), not the handoffs repository. Where `stage-check` is configured,
  it runs the handoffs repository's commit gates on the draft and refuses with their findings.
- When `stage`, `handoff --set` or `place` refuses a link, look at the path it names (`ls -li`). Tell
  the human who made it, if you can tell. Remove it when nobody meant it, then run the command again.
  `place` stops only that seat (NOT-PLACED) and places the others.
- A real word the spelling check refuses, such as a file name, passes when its line ends with
  `<!-- codespell:ignore <word> -->`.
- While the hub's `follow` places and queues your last park, `stage` waits for it, at most 60 s, then
  refuses with nothing staged. Tell the hub the handoff changed, then stage again.
- A bare decision-record number is ambiguous where the handoffs repository cites several logs.
  `doc-lint`'s `bare-adr` check refuses it where the repository's `.doc-lint` declares `adr-owners:`,
  and with it every other handoff in the same `place` run. A configured `stage-check` catches it at
  `stage`.

## What a handoff contains

- **Starting.** The launcher shows any order given at the start first, then the handoff. Do the order first. Then read the
  entries the handoff names.
- **The successor trusts the handoff and the entries it names.** It checks again only what could have
  changed since they were written.
- **Renaming.** Do not rename existing handoffs to fit the time-in-name form: they form a supersession
  chain and are pointer targets, and a pointer validates only existence. Before describing a file's
  age, run `git log -1 --format=%ci -- <path>`; a date stamp is evidence of when it was written, not of
  how long ago that was.
- **Stamp and name.** The `HHMM` after the date sorts chronologically, unlike adjective suffixes
  (`-evening` sorts before the plain name).
- **Multi-phase work is in flight** if a plan exists and any phase is unfinished, not only if it was
  touched this sitting. Its entry gives the plan's path, the phase now current, what is done and not
  done, and what comes next. The test: a successor that reads the handoff and the entries it names can
  say which phase each piece of work is in, without searching.
- **An earlier park's file name** is not cited for its list either.
- **A workaround's block** goes to whoever owns the tool or rule that caused it.
- **"Refresh now"** means a successor starts at once and takes the next item. The named event of a stop
  can be one such as "when the human starts the release work".
- **`handoff --check` runs last** because a check at staging cannot see work done after the park.
- **Deferral is gated.** Where the handoffs repository gates it, a draft that defers (a reference to
  another handoff, outside the `Supersedes` line) is refused at `stage` and at the commit that places it.
- **Scratch.** A handoff cites no scratch path for anything its successor needs: not a session's
  scratch area, an exchange folder between sessions, nor `$TMPDIR`. A draft, review note, result or
  measurement the successor will read goes into a committed document first (its initiative's
  `research/`, the register entry, the decision record), and the handoff cites that. What a handoff
  may still say about scratch is what nothing depends on: "scratch to clear once this is filed", or a
  directory a command writes to. Such a line carries `scratch-ok: <why nothing depends on it>` (in
  prose as `<!-- scratch-ok: … -->`). Where the handoffs repository's `.doc-lint` sets `scratch-path:`,
  `doc-lint` refuses an unmarked citation, and a configured `stage-check` refuses it at `stage`,
  before it can hold up a `place` run.
- **A held seat.** `follow` refuses a line carrying `held:`, or saying "working live" in a clause that
  does not negate it ("the human is not working live with this seat" is followed), until it is passed
  `--human-ok`, which the hub passes only on the human's OK. The hub then asks the human before acting
  on the park. `fleet-canonicals status` shows each live seat's `user-active` age (the last prompt a
  human typed to it) for a seat that has not said. A seat that holds a live
  presence mark (`status` shows `present Nm`) is refused by `follow` too; the same `--human-ok` passes both.
- **The mark and `--human-ok`.** A requester in `request-any` who has the human's OK passes it with `--human-ok` (`fleet-canonicals
  --help`, `presence`). A refused `follow` names the mark's age; ask again once it has ended.
