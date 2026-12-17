---
name: parking-and-handoff
description: Use when a session is stopping, pausing, handing over, or being recycled — on any pause/stop/bedtime signal, when a usage ramp-down warning or gate fires, when writing or refreshing a dated handoff, when staging, placing or recording a canonical's handoff pointer, or when arming a resume for after a usage window resets. Also fires on "park", "wrap up", "checkpoint", "hand over", "recycle this session", `fleet-canonicals stage`, `place`, `handoff --set`, `handoff --check`, `wait-for-reset`, `resume-at`, `request refresh`. Covers the five park steps and which two are conditional, the audit of subagents and background jobs a park must enumerate and ask about rather than silently kill or silently abandon, the audit of what the session made (worktrees, pushed branches, scratch) and removes once landed, why most pauses are checkpoints rather than parks, where the handoff file goes and how the pointer is recorded, the `handoff --check` a seat (and the hub, for every seat) runs before calling a handoff ready, closing the outgoing session, why every turn of a background session ends with a statement rather than a question, what the coordinating seat tells its peers before its own refresh, the handoff's four parts and its timestamp, the line every park carries saying what follows it (refresh now, stop until a named time, or stop) and how a seat refreshed when it should have stopped is stopped, why a handoff cites no scratch path for anything its successor needs (the `scratch-ok:` marker), and why live work goes in its register entry, with the handoff only pointing there and never to an earlier handoff, which it names only on its `Supersedes` line.
---

# Parking, checkpointing and handoff

Terms used below:

- **Canonical:** a long-lived, named Claude Code background session that owns one project. The name
  is the role: whoever holds it inherits the project and anything queued to it. Canonicals are
  declared in the fleet record (a `mani.yaml` read by `fleet-decl`) and launched by
  `fleet-canonicals`; skill `canonical-takeover` covers the launch side.
- **Hub:** in this skill, the canonical that places handoffs: it can write the repository handoffs
  are committed to, and the `hub` key of `fleet-canonicals`' config names it. Usually it is the
  director, the standard seat that coordinates across projects (skill `fleet-messaging`'s hub); a
  domain that gives placing to another seat names it in its half. Until the hub runs, or where no
  `hub` is set, parking is unchanged and the human places ("Where the handoff goes").
- **Handoff:** a dated markdown file that tells a cold successor session what it needs to continue.
- **Pointer:** the per-canonical record of which handoff the next launch reads.
  `fleet-canonicals handoff <name>` prints it; `--set <path>` records it.
- **Park:** ending a session so a successor takes over. **Checkpoint:** preserving the work while the
  same session continues. Most pauses are checkpoints (see below).
- **The human:** the person who decides. Only they approve.

## When this runs, and what outranks it

A pause, stop or end-of-day signal from the human, or a usage threshold. Where the domain has a
ramp-down hook, it injects these steps at the threshold. Where hooks are barred or absent, nothing
will interrupt you: watch your own usage on the status line, or let the human say when.

**A usage threshold does not apply while a usage override is active.** The human can set one
temporary override that stands down every usage-based throttle until a stated time: check it with
`claude-usage-override status` (exit 0 active, and the line says until when and why). While it is
active, a usage threshold is not a reason to checkpoint, slow down or park; the service's own limit
at 100% still stops work, and a pause from the human still outranks everything. It expires by
itself; never set, extend or clear it on your own initiative.

**A pause outranks everything else the session is doing**: autonomous defaults, escalation, being
exhaustive. If your domain's always-on rules give a fuller precedence order, that order is
canonical. The rule is "never impede wrapping up", not "never compact": a `/compact` or trim the
human asks for stays allowed at any threshold.

## The five steps

Steps 1, 1b, 2 and 3 are **unconditional**: they apply at a checkpoint as much as at a park. Steps 4
and 5 are **recycling** steps, taken only when a successor will actually read the handoff, except
step 5's closing rule (end on a statement), which holds at every turn of a background session.
The tracker entries are updated before the commit, so that the commit takes them and nothing is left
uncommitted when you stop.

1. **Finish or cleanly abort the unit in flight, fast.** Start nothing new, not even a fix a review
   just surfaced; write it down as a one-line next-session item instead.

   **Leave any worktree this session entered.** A canonical parks from its primary checkout, the
   directory its declared launch starts in (`canonicalLaunchDir`), never from a worktree it entered
   mid-session. Decide the worktree's fate now: merge it if the branch is done (skill
   `working-in-worktrees`), or keep it and say so in its work-tracker entry, then `ExitWorktree` either way.
   Left undecided, the stop makes the decision and can fail doing it (see "A worktree wedges the
   stop" below).

   **Audit what this session leaves running, report it, and ask.** From inside the session, work in
   flight and leftover residue look the same and have opposite right answers, so a park never
   decides their fate silently. List, briefly:

   - **Subagents this session spawned.** Where `ListAgents` exists it lists them, along with peer
     sessions, which are not yours to stop.
   - **Background jobs this session started** (`run_in_background`, `Workflow`). You issued them and
     hold their ids, so this is something you know, not something to discover.
   - **Work dispatched to a peer** that is still expected to report back.
   - **Every watch this session promised a peer it would keep** ("X is armed and I'll tell you the
     moment Y"). The promise outlives the session in the peer's plans, while the watch itself dies
     with the session. So the work's tracker entry names each one: what it watches, who was promised, and whether
     the successor re-arms it or tells that peer it has ended. A watch nobody carries forward fails
     silently, because the peer goes on waiting for a message that will never come.

   Mark each as meaningful work or residue, and ask. The decision procedure:

   - At a natural stopping point, kill it: nobody is waiting for its result.
   - Transitive or already-orphaned leftovers are residue: kill them.
   - Meaningful work still going, when the park only protects the main session against a usage
     limit: let it run. Killing it spends finished work to save nothing.

   **State the audit's limit.** Under the Bash sandbox the PID namespace is isolated, so `ps` sees
   only the sandbox and a session cannot enumerate its own OS descendants. The list is what the
   session started, not proof that the machine is quiet; say so. The failure this step prevents is
   silence, not blindness: a job the session knew about, left unreported, whose completion later
   re-invokes the parked session at a moment nobody chose.

   **Then audit what this session made and is leaving behind**, which the list above does not reach,
   because none of it is running: each worktree it created, entered or not (`wt list` in each
   repository it worked in); each branch it pushed; each scratch tree outside its temporary root (a
   scratch clone, a probe run directory). The seat that made a thing removes it once the work that
   needed it has landed, in this sitting: the worktree with the bare
   `wt remove --no-hooks --foreground <branch>` from the owning checkout (skill
   `working-in-worktrees`), the remote branch with `git-branch-gone <branch> --delete` (the base's
   `~/.claude/standards/sessions.md`). One it keeps goes into the work's tracker entry with its reason.
   One it cannot remove goes in with what blocks it, for whoever can. The temporary root itself needs
   nothing where `claude-scratch-hook` is wired, since its `session-end` deletes the whole root.

1b. **Sweep for loose ends and give each a durable home.** Walk the whole session, not its last
   hour: unanswered questions, findings from you, a reviewer or a peer, promises made, "later"
   items, unverified claims, changes committed but not yet applied on every machine that consumes
   them, replies you owe. Each goes to its entry in the work tracker, a decision record or a committed
   file. Where a project has no register, keep the state in one file committed in that project, and
   name it under "Read first". Only what fits none of these goes under the handoff's "Not written
   elsewhere". **Nothing lives only in chat**, because the successor never sees the chat. This sweep
   is the "no loose ends?" question, asked by the session before the human has to.

2. **Update the work-tracker entries you touched**, including the loose ends step 1b placed there,
   before the commit.

3. **Commit everything**, then push only where that repository's push policy allows (your domain's
   always-on rules or the repository's context file say which). Where the policy needs the human
   first, commit and stop there.

4. **Write or refresh a dated handoff, then record it as the pointer** (when recycling or handing
   over). See "Where the handoff goes" and "What a handoff contains" below; it is not ready until
   `fleet-canonicals handoff --check <name>` passes ("Check it before calling it ready"). A pause that ends with
   the same session continuing does not need one: the commit preserved the work, a handoff preserves
   only orientation, and writing one spends the context the pause was meant to protect.

5. **Stop** (when recycling or handing over). Open no new threads. Do not `/compact` at high context
   fill: a compaction costs about one full-history request and is cheap only at roughly 60% fill or
   less with a warm cache. At high fill, a fresh session beats compacting.

   **Every turn of a background session ends with a statement, never a question**, not only the last
   one before a park. A long-running session cannot tell which turn will precede an idle stop, so a
   rule kept for "the final turn" is kept too late. Anything that needs the human is recorded where
   it lasts, in the project's work tracker (step 1b), and the message
   says what is pending and where, as a statement: "Pending your decision, recorded in <entry>: A or
   B." Whether the agent view still reads that as asking is unmeasured; the record, not the
   phrasing, is what keeps the ask reachable after a stop. **Why:** Claude Code's agent view marks a
   session whose last turn asked its human something as `blocked`. The mark outlives the process:
   after an idle stop the session stays in the live listing as `blocked`, so `up` reads it as
   running. A queued `resume` still reaches it once the runner can prove no process is behind it,
   but resuming brings back the stale question. A queued `refresh` reaches it only if the session
   parked first, its handoff recorded after it started; otherwise only a `refresh` from a terminal
   does. Four long-running sessions on one machine were left in that state in one day (2026-11-08):
   three by a closing question before going idle, and one by a mid-session turn ending "Which do you
   want?", after which the human stepped away and the idle stop came.

## Checkpointing is not parking, and most pauses are checkpoints

Running all five steps on every pause assumes a pause ends the session. Usually it does not:
sessions survive for days and rarely approach a full context window. **Commit is the step that
matters**; it is cheap, preserves the actual work, and makes any stop safe.

- A usage window, a break, the end of a working day: **checkpoint**. Finish, update the
  tracker, commit, start nothing new, leave the session up.
- A deliberate recycle or a handover: **park**. All five steps, because a successor will read the
  handoff. A park at the end of the day, or at the human's word to stop, is followed by a stop, not
  a refresh ("What follows the park", below).

The one thing that costs real headroom is an **idle gap longer than the prompt-cache lifetime**: the
next request rebuilds the cache at a premium, in proportion to context depth. That is a reason to
shed depth before a long gap, not a reason to write a handoff.

## Where the handoff goes

Handoffs are committed to a handoffs directory in one repository, so they are versioned and read
cold. The directory is the `handoffs` key of `fleet-canonicals`' configuration file
(`fleet-canonicals --help`, "configuration"). `docs/reference/fleet-sessions.md` in the base's
checkout (`chezmoi source-path`) is the full lifecycle, where every file lives, the sandbox entries
each role needs, and setting up a machine; this section is the part a parking session acts on.

First read the handoff you started from: `fleet-canonicals handoff <name>`. The new handoff names
its basename on a line in its first 15 lines, ``Supersedes `<basename>`.``, which keeps the chain
intact.

- **If you are the hub** (your shell can write the handoffs repository), write
  `<handoffs>/YYYY-MM-DD-HHMM-<name>-park.md` there, commit it, and record it:
  `fleet-canonicals handoff <name> --set <path>`.
- **Otherwise, stage it.** Write the draft under `$TMPDIR` (the tool copies it), never under the
  sandbox's shared temporary root (`/tmp/claude/`, `/private/tmp/claude/` on macOS): every
  sandboxed session can write there, so one session's draft can overwrite another's. Then
  `fleet-canonicals stage <name> <draft> [--kind checkpoint]`. It copies the draft to
  `$FLEET_STATE/handoff-staging/YYYY-MM-DD-HHMM-<name>-park.md` (or `-checkpoint.md`) and records the
  pointer, so you never choose a path. It refuses a draft whose `Supersedes` line does not name the
  current handoff, printing the line to add, and never overwrites a staged file. Where the domain
  configures `stage-check`, it also runs the handoffs repository's commit gates on the draft and
  refuses with their findings: fix the draft and stage again, since nothing was staged. Staging needs your
  Bash sandbox to write `$FLEET_STATE` (default `~/.local/state/fleet-canonicals`), not the
  handoffs repository.
- **Placing** copies staged handoffs into the handoffs directory, and commits them there when
  `place-commit` is on (it never pushes): `fleet-canonicals place --dry-run`, then `place`, run by
  the hub, or on a machine where no hub runs, by whoever can write the repository there. It reads
  only this machine's staging. It places a handoff only when its predecessor is in the
  `handoffs-search` tree or placed in the same run (otherwise `BROKEN-CHAIN`), leaves files that are
  not a canonical's dated handoff for a judgment call (`NEEDS-JUDGMENT`), and repoints each pointer
  that named the staged copy. Then it removes each staging copy whose content is in a commit of its
  placed copy and that no pointer names; it keeps, and counts, any whose content is in no commit.
  An edit to a staged handoff after it was placed is placed again at the next `place`, unless the
  placed copy was changed in the repository since, which leaves it for the hub to merge by hand
  (`NEEDS-JUDGMENT`). **So prefer not to edit a staged handoff once it is placed;** if you must,
  tell the hub, and point your pointer at the staging copy only until it is re-placed.

**Placement is durability, not continuity, so the hub is not a prerequisite for parking.** `--set`
only checks that the target exists. A canonical parking while the hub is down or busy leaves its
pointer on the staging copy and parks normally; the successor resolves it and reads it. What lags is
only the committed copy, and `$FLEET_STATE` is machine-local and backed up nowhere, so **say in the
handoff that it is still staged**. `fleet-canonicals status` lists each one as `handoff UNPLACED`
until it is placed.

**A stub is a resolved predecessor.** After `init`, or `down` or `refresh` with `--stub`, the pointer
names a generated stub under `$FLEET_STATE/stub-handoffs/`, which is never placed. The next handoff
names the stub as its predecessor, and `place` finds it there, so it is not a `BROKEN-CHAIN`. A
predecessor found nowhere still is; the hub places it with `place --accept-broken-chain <file>.md`
(naming only that missing file) once the dry run shows it is the only gap.

**Do not use `Write` or `Edit` to reach a repository your Bash sandbox cannot write.** Those tools
can reach arbitrary absolute paths, because the sandbox covers only Bash and its children; that is
exactly why using them to get around it is wrong. The test is not "the gate let me" but "is this
the block the human intended".

**Cite every decision record with its log's prefix** (`ACME-ADR-0015`, not `ADR-0015`) when the
handoffs repository cites several decision logs. A bare number is ambiguous there; `doc-lint`'s
`bare-adr` check refuses it where the repository's `.doc-lint` declares `adr-owners:`, and with it
every other handoff in the same `place` run. A configured `stage-check` catches it at `stage`.

### Recording the pointer

The pointer is `$FLEET_STATE/<name>.handoff`: the handoff's absolute path, then a `# set-at <epoch>`
line. It lives **outside every git repository**, so a session whose guard refuses writes to its own
checkout can still record it. With no pointer, or one whose file is gone, a launch starts nothing:
`up` prints `REFUSED <name>` with the reason, on `--dry-run` too, and `refresh` refuses before
stopping anything. Read it back all the same.

- **Type the path. Never resolve it with a glob.** `--set` checks only existence, so a glob matching
  several handoffs records the wrong one and nothing complains. Then read it back with
  `fleet-canonicals handoff <name>` and confirm it is the file you meant.
- **After placement, the pointer must name the placed path with its original `# set-at` stamp.**
  `place` does this. Do not repoint by hand with `--set`, which restamps it: `down` and `refresh`
  compare the stamp to the holder session's start time, so a fresh stamp tells them a successor
  parked when it has not, and the next refresh recycles it with no handoff describing its work.
- **Re-set after editing your own handoff's content.** That is a new recording, so the fresh stamp
  is correct. The gate compares the stamp, not the file, with the session's start, so a handoff
  edited by a session that started after it was recorded still reads as older than that session,
  and the next relaunch is refused.

### Check it before calling it ready

**No seat tells the human or the hub that its handoff is ready until `fleet-canonicals handoff
--check <own name>` prints `READY`.** The check runs the freshness gate that `refresh`, `down` and
`up` run, and nothing else: it writes, stops and starts nothing, and it runs from a seat's sandbox,
where the sessions list omits other seats, by finding the seat's last session through its
transcripts. `NOT READY` prints the refusal the refresh would print and exits nonzero.

- **Run it as the last step before the message that says ready**, not at staging: the commonest
  refusal is work done after the park, which a check at staging cannot see. A refusal for work after
  the park is answered with a new park (a fresh `stage`, so a fresh stamp). An addendum appended to
  the handoff, or the same file re-recorded with `--set`, does not move the document's stamp, and
  the gate counts the main-thread tool calls after that stamp (more than 40 refuses).
- **The hub runs it on every seat before handing the human a refresh**, and hands over only the
  seats that read `READY`; a seat that does not is told to park again. The hub's own handoff is
  checked the same way before it says it may be refreshed.

**Why:** on 2026-12-05 a coordinating seat told the human its handoff was ready; the refresh the human
then ran was refused, 123 tool calls past the document's stamp, which neither its addenda nor a
re-recorded pointer had moved. Nothing let a seat run the gate short of the refresh itself, and a
sandboxed `refresh --dry-run` stops at "not in the sessions list here" before the gate.

## What a handoff contains

### Its form

A handoff has the four parts that skill `handing-over-work` gives it, as headings, in this order. It is
one page, 40 lines at most. `fleet-canonicals stage` refuses one with a part missing or empty, or with
more lines. Write "none" under a part that has nothing in it.

```
# project-a-canonical park, 2026-01-14 (20:14)

**Parked 2026-01-14 20:14 EST.**
Supersedes `2026-01-14-0930-project-a-canonical-park.md`.

## What follows
**What follows this park: (1) refresh now.** The hub acts on it.

## Read first
- ABC-0012, its Next action and its last History entry.

## Next step
- ABC-0012: run the migration on the second machine.

## Not written elsewhere
- The human is halfway through resetting the token, and will say when it is done.
```

The successor trusts the handoff and the entries it names. It checks again only what could have changed
since they were written.

### A time, not just a date

Sessions turn over in hours, so a date alone cannot tell "a previous session" from "a previous
day", and a successor reads it as the second. A handoff written half an hour earlier gets treated as
settled overnight.

1. **A header stamp** near the top, before anything else: `**Parked 2026-01-14 20:14 EST.**` It
   works on every machine, because it is text in a document with nothing to deploy. Write it from
   the clock, read by a command of its own (`date +%H:%M`) before the stamp is typed, never from
   an estimate of when the park will be done. A stamp later than the moment the handoff is staged
   dates the park before it happened; one written that way was caught only at its successor's
   launch, with the human at the terminal.
2. **A time in the file name** of a new handoff, four-digit local `HHMM` after the date:
   `2026-01-14-2014-project-a-canonical-park.md`. It sorts chronologically, unlike adjective
   suffixes (`-evening` sorts before the plain name). `stage` names files this way already.
3. **Absolute times in the body**: "committed at 18:32", not "earlier". When citing another
   document, cite when it was written.

Do not rename existing handoffs to fit: they form a supersession chain and are pointer targets, and
a pointer validates only existence. Before describing a file's age, run
`git log -1 --format=%ci -- <path>`; a date stamp is evidence of when it was written, not of how
long ago that was.

### State goes in the entry, and nothing is deferred to another handoff

The state of each piece of work goes in its work-tracker entry: where it stands, the next step, any
branch that isn't merged, and anything promised to another session. The handoff only points to the
entry. **Don't copy anything from the handoff you started from.** If it still matters, put it in the
entry it belongs to. If it belongs to no entry, finish it, add an entry for it where you may, put it
under "Not written elsewhere", or drop it.

**Never send the successor to an earlier handoff**: not "the 13:17 handoff stands except where this one
updates it", not a file name of an earlier park cited for its list. The `Supersedes` line is the one
place another handoff is named, because the supersession chain needs it.

**Why:** a reference makes the successor read a chain of files, each written against an older
state, and a copied list grows at every park until nobody reads it. Measured over one domain's 858 placed
handoffs: 118 named another handoff's file outside the `Supersedes` line, and 403 pointed at "the HH:MM
handoff" or "the predecessor". The 60 newest, which copied instead, ran to 31 KB in the middle. Where
the handoffs repository gates this, a draft that defers is refused at `stage` and at the commit that
places it.

**Work with several phases needs its state most, and it is the most often omitted.** Its entry gives the
plan's path, the phase now current, what is done and not done, and what comes next. Work is in flight if
a plan exists and any phase is unfinished, not only if it was touched this sitting. **The test:** a
successor that reads the handoff and the entries it names can say which phase each piece of work is in,
without searching.

### Nothing the successor needs lives in scratch

A handoff cites no scratch path for anything its successor needs: not a session's scratch area, an
exchange folder between sessions, nor `$TMPDIR`. Those are cleaned on a schedule the handoff's
author does not control, and a committed pointer to them reads as safe while the file behind it is
gone. A draft, review note, result or measurement the successor will read goes into a committed
document first (its initiative's `research/`, the register entry, the decision record), and the
handoff cites that.

What a handoff may still say about scratch is what nothing depends on: "scratch to clear once this
is filed", or a directory a command writes to. Such a line carries the acknowledgment marker
`scratch-ok: <why nothing depends on it>` (in prose as `<!-- scratch-ok: … -->`). "Held for
approval" is not a reason: it is the case the rule exists for. Where the handoffs repository's
`.doc-lint` sets `scratch-path:`, `doc-lint` refuses an unmarked citation, and a configured
`stage-check` refuses it at `stage`, before it can hold up a `place` run.

### A workaround is reported as a defect, never taught as the method

A successor copies a handoff's way of working as practice. So when the sitting got past a block
by a route a standing rule forbids or never sanctions (a second clone of a repository, an unsigned
commit, a hand-edited deployed file), the handoff names it as a defect, with the rule it broke and
the sanctioned route, and the block goes to whoever owns the tool or rule that caused it. It never
reads as instructions to repeat. Measured: a handoff that said a session "worked in a scratch clone
instead" was followed by about six more scratch clones in its successor, each skipping the
repository's commit gate, before a person caught it.

### What follows the park

A park handoff says what happens to the seat after it, and when, in one line under "What follows"
(within the file's first 15 lines) and again in the park message to the hub. The
line names one of three:

1. **Refresh now, to continue working.** A successor starts at once and takes the next item.
2. **Stop, brought back up at a named time or event:** "tomorrow morning", "when the human starts
   the release work".
3. **Stop, with no return planned.**

For example: `**What follows this park: (2) stop, brought back up tomorrow morning.**`

**A seat the human is working with live says so on the line**, and in every report to the hub:
`**What follows this park: (1) refresh now, held: the human is working live with this seat.**` The
hub then asks the human before acting on the park, and `follow` refuses a line carrying `held:` or
saying "working live" in a clause that does not negate it ("Jeremy is not working live with this
seat" is followed) until it is passed `--human-ok`, which the hub passes only on the human's OK. A prose note further
down is not enough: the hub follows the line. `fleet-canonicals status` shows each live seat's
`user-active` age (the last prompt a human typed to it) for a seat that has not said. Measured: a seat
idle between its human's messages parked at the hub's word with "(1) refresh now" and a prose note
that the human was working with it, and was refreshed mid-session with them.

The seat that acts on the line (the hub, or the human where no hub runs) reads it rather than
inferring from the prose. The hub does that with `fleet-canonicals follow <name>`: it reads the
line from the seat's recorded handoff, places the handoff, requests the refresh or the stop the line
names, and waits for the result; following its own park, it queues and returns, and the hub ends
its turn on a statement (skill `canonical-takeover`, "Requesting your own refresh or stop"). It
refuses a handoff without the line, and one the seat recorded before its live session started (it has
not staged its park yet: `handoff --check` says the same), so the line's exact opening,
`**What follows this park: (N)`, within the first 15 lines, is what makes a park followable.
**A refresh is for a seat that will keep working now.** A park at the end
of the day, or at the human's word to stop, is (2) or (3), never (1): a refresh then launches a
successor that pays its whole startup context and sits idle until morning. Bringing a stopped seat
back at its named time or event is the hub's, on its first sweep after it (or the human's); the
handoff the seat parked with is still its pointer, and `up` reads it.

**A seat refreshed when it should have stopped** is stopped, but the stop is refused: the gate on
`down` wants a handoff recorded after the session it ends started, and the fresh session has none.
The fresh session itself re-records the handoff it read (`fleet-canonicals handoff <name> --set
<the same path>`), which is accurate only because it has done nothing but read it, and only that
session knows it has done nothing; then the stop goes through. Or the human runs `down --force` from
a terminal. No other session re-records a seat's pointer for it: the gate exists so that the holder
of the sitting attests that a handoff describes it. The request queue does not take `--force`
either, and that is not a gap to fill: it cannot tell who wrote a request, so escape hatches stay
the operator's, from a terminal.

### Who acts on it, and the launch prompt

**The human acts on it** where nothing below applies, and "What follows" says so. For a stop, the
seat is stopped (`fleet-canonicals down <name>`, or a queued `request down` from a seat allowed to
act on others). For a refresh, normally `fleet-canonicals refresh <name>`, which
pre-flights the declared launch, stops the outgoing session, checks its row cleared, and launches
the successor. It refuses inside the target session, so the parking canonical cannot run it; the
human does. The by-hand launch, if the tool is unavailable, is in skill `canonical-takeover`.

**Or the park hands it to the hub.** Where the domain's `request-own-verbs` leaves out `refresh`
and `down` (`fleet-canonicals`' config), a seat outside `request-any` may not request its own
refresh or stop: the queue refuses it at `request`. Its park's last action, after the handoff is
recorded, is the park message to the hub, with the "what follows" line; the hub follows it
(`fleet-canonicals follow <name>`), and "What follows" says the hub does. Only a seat on
`request-any`, the hub itself, requests its own, as the next paragraph says.

**Or the park requests it.** Where the machine runs the request runner and the domain has enabled
self-refresh (`allow-self-refresh = true` in `fleet-canonicals`' config, set only once a test showed
the runner's refresh replaces the session), the park's last action, after the handoff is recorded,
is `fleet-canonicals request refresh <own name> --reason 'parked: <handoff>'`. The runner waits for
the turn to end, so the request cannot cut the park short, and refreshes it within a few minutes;
"What follows" then says so instead of asking the human. The turn that makes the request ends
with a statement like every other turn (step 5): a closing question leaves the session marked
`blocked`, and nothing the human can answer later is left to reach. Until self-refresh is enabled
the runner refuses that request (check `self-refresh` in its result file), and the human runs
`refresh`. Skill `canonical-takeover`, "Requesting from a sandbox", has the rules.

**The launch prompt** is thin: which canonical this is, and the handoff to read first. The launch
composes it itself from the fleet record:

```
This session is <name>, <canonicalIdentity>. The previous session's handoff is at <handoff>: read it first and resume the work it describes. Reply with one line confirming you have resumed, then begin.
```

It describes the session and names the handoff as a record of work to resume, rather than saying
"you are" and "follow it": a persona line followed by an instruction to obey a file is the shape a
cautious safety filter refuses as a prompt injection, and one did on a work machine (2026-11-04).
Write a by-hand kickoff prompt in the same form.

Task-specific detail (which sitting this is, which tracker to read next) belongs in the handoff,
which the successor reads anyway. Operating preferences never ride in a prompt: they reach a new
session through the always-on context layers. **Needing a preference spelled out in a kickoff
prompt is the signal that it belongs in those layers.** And on a by-hand launch, a long prompt is a
shell argument, with quoting, newline and truncation hazards that produce a session started from a
mangled instruction and no sign of it.

## When the coordinating seat parks

The seat the other canonicals report to (the coordinating hub, skill `fleet-messaging`) is the one
they all message. While it is being refreshed, a message to it lands on a session about to stop, or
on nothing, and the sender is not told. So when that seat parks for a refresh:

1. **Before the refresh, tell every live canonical to hold messages for it** until its successor
   announces itself. One line each, through the domain's cross-session messaging; list who is live
   first (`ListAgents`, or `fleet-canonicals status`), and name them in the handoff.
2. **The successor's first act, once it has read its handoff, is that announcement:** one line to
   each live canonical saying it is back and held messages can be sent. The launch prompt is generic,
   so the handoff's "Next step" names this step.

3. **Read `scratch-expiring` and pass on what it lists.** It names each folder in the agent
   scratch areas holding a file that ages out within two days. A fleet-exchange folder is named
   `<sender>-to-<receiver>`: tell both seats, in the same message as the hold, that it is going and
   when, so whichever needs it commits it before then (a file there is deleted on its own, unread or
   not). An agent-scratch folder is named for a session's temporary root; name it in the handoff.
   Where nothing is listed, say nothing. Nothing else sends this report: this step is its only reader.

A peer that receives the hold keeps what it would have sent and sends it after the announcement.
Neither message needs a reply. Where sessions cannot message each other, there is nothing to hold,
and this does not apply.

## Closing the outgoing session

A canonical's name resolves to its newest session, so a takeover leaves the outgoing session alive
and idle, still holding a row in the sessions view (`claude agents`). After a few handovers the view
stops answering the one question it is consulted for: is each canonical present exactly once.
Closing the outgoing session is part of the handover, not tidying afterwards.

- **When:** once the successor is confirmed up (skill `canonical-takeover`, the verify-the-name
  step), not before; closing first risks having no live canonical if the launch fails. A session
  cannot close itself as its own final act, so a park with no successor (a usage ramp-down) has
  nothing to close.
- **How, and who:** the human runs it, from a terminal; a session names the command and does not run
  it. A lifecycle verb on ANOTHER canonical is requested, not run, from a sandbox, and only by a
  requester the config allows to act on others (skill `canonical-takeover`, "Requesting from a
  sandbox"); a session may request its own `down`. `fleet-canonicals dedupe [--dry-run] [<name>]`
  closes every session for a name except the newest and never signals the session it runs inside;
  it exits 1 when a duplicate was found and not closed (a row that would not delete, or that session
  itself), so exit 0 means none remain.
  `fleet-canonicals down <name>` closes a canonical outright. Both act on the list of live sessions,
  which inside a session's sandbox can be wrong (the base's `docs/reference/fleet-sessions.md`,
  "Sandbox and permissions"). Both stop the process and then delete the row with `claude rm <id>`.
- **Why delete, not just stop:** a stopped session leaves `claude agents --json` but stays in
  `--all` as a `done` row, and opening that row resumes it. A resumed session re-registers under the
  canonical name with its start time rewritten, so it looks like a fresh launch while carrying days
  of stale context and having resolved no handoff. If you are unsure whether a row is live or old,
  **do not open it to find out**; check `fleet-canonicals status` against the id you expect.
- **Deleting is reversible:** `claude rm` leaves the transcript on disk, and `claude --resume`
  (or `/resume`, whose picker includes deleted sessions) brings it back.
- **The worktree hazard:** deleting a row from the agents view removes a worktree Claude created
  for that session, uncommitted changes included. `claude rm` keeps such a worktree when it holds
  uncommitted changes, and both keep one with unpushed commits, one locked by a running session, or
  one you created. Step 3 commits before this point, which is what makes it safe; do not reorder.

### A worktree wedges the stop

The opposite failure: a session still inside a worktree it entered **cannot be stopped at all**.
The exit path tries to remove that worktree, the worktree is locked while a session holds it, and
the failed removal fails the whole stop. A `refresh` then starts the successor but cannot end the
old session, leaving two live rows for one name, and `dedupe` hits the same wall.

The fix is at park time (step 1: merge or keep, then `ExitWorktree`), because by the time the stop
fails, the session that could have decided is the one that cannot be closed. If you are already in
this state: commit or merge what is in the worktree, `ExitWorktree` (keeping it) from the stuck
session if it still responds, and only then stop the row. Never force-remove the worktree to make
the stop succeed; that discards what the lock was protecting.

## Arming a resume after a usage window resets

Whether a session may arm one without asking is the domain's call; the domain half says. The
mechanics, decided by one question, will a session still be alive to wake up?

- **A live session that will continue (the normal case):** `fleet-canonicals wait-for-reset`, run
  through the Bash tool with `run_in_background: true`. It blocks until the window resets and
  exits; the harness re-invokes the session on exit, so the session resumes itself. It launches
  nothing and leaves nothing to clean up.
- **No session will be alive:** `fleet-canonicals resume-at &`, the same wait followed by `up`.

Both read the reset time from a cached status-line payload, the only place Claude Code reports rate
limits, where this machine has a status line that caches it. They wait for a **5-hour** window only:
on a plan whose only rolling limit is the 7-day window they refuse and name the weekly reset, since a
weekly reset can be days off and is a pause to wait out or a session to end, not a timer to set.
**`--at '<time>'` waits for a time you choose** and is the form to use when no reset time is cached
or the plan has no 5-hour window. `--dry-run` reports without waiting.

**Do not hand-roll a `sleep` instead.** Resolving the reset time, converting it to a delay and
getting the sign right is the fiddly part, and a wrong delay fails silently, indistinguishable from
a correct arm.

1. **Never call a trigger armed until it is seen running.** `wait-for-reset` prints `ARMED pid <n>`
   first; confirm the line appeared and the process is alive. A trigger reported but never armed is
   worse than none, because it is relied on.
2. **State what was armed in one line:** the mechanism and the fire time.
3. **Then go idle.** Arming is the whole task. Fixing something noticed in passing spends the window
   the trigger exists to protect, at the moment the account has least to give. Anything found is a
   one-line note for after the reset.

---

If `~/.dotlocal/skills/parking-and-handoff.md` exists, read it: it is this domain's half (the hub's
name, the handoffs repository and directory, the hooks that fire this procedure, the usage plan and
whether arming a resume needs permission, and the dated incidents behind the rules). If it does not,
the generic content above is the whole picture.
