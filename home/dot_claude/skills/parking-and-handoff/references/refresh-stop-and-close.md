# Refresh, stop and close

Open this when you need who acts on a park, a seat's own refresh request, a launch prompt, a seat
refreshed in error, the close of the outgoing session, or a worktree that blocks a stop. Path:
`~/.claude/skills/parking-and-handoff/references/refresh-stop-and-close.md`. Headings follow the
`parking-and-handoff` page's "What follows the park" and "Closing the outgoing session".

## What follows the park

### Who acts on the line

The seat that acts on the line (the hub, or the human where no hub runs) reads it rather than
inferring from the prose. The hub does that with `fleet-canonicals follow <name>`:

- It reads the line from the seat's recorded handoff, places the handoff, requests the refresh or the
  stop the line names, and waits for the result.
- Following its own park, it queues and returns, and the hub ends its turn on a statement (skill
  `canonical-takeover`, "Requesting your own refresh or stop").
- It refuses a handoff without the line, and one the seat recorded before its live session started (it
  has not staged its park yet: `handoff --check` says the same). So the line's exact opening,
  `**What follows this park: (N)`, within the first 15 lines, is what makes a park followable.
- It refuses while the seat's handoff is being staged, and when the handoff changes after `follow`
  read it. Run `follow` again: it reads the newer one.
- It refuses when `place` prints `OLDER-IN-FORCE` for the seat: its `<name>.md` holds an older handoff.
  The seat runs the command on that line. Then run `follow` again. `--dry-run` says so too.
- A refresh is for a seat that keeps working now. Bringing a stopped seat back at its named time or
  event is the hub's, on its first sweep after it (or the human's); the handoff the seat parked with is
  still its pointer, and `up` reads it.

**The human acts on it** where nothing below applies, and "What follows" says so. For a stop, the seat
is stopped (`fleet-canonicals down <name>`, or a queued `request down` from a seat allowed to act on
others). For a refresh, normally `fleet-canonicals refresh <name>`, which pre-flights the declared
launch, stops the outgoing session, checks its row cleared, and launches the successor. It refuses
inside the target session, so the parking canonical cannot run it; the human does. The by-hand launch,
if the tool is unavailable, is in skill `canonical-takeover`.

**Or the park hands it to the hub.** Where the domain's `request-own-verbs` leaves out `refresh` and
`down` (`fleet-canonicals`' config), a seat outside `request-any` may not request its own refresh or
stop: the queue refuses it at `request`. Its park's last action is `stage`, which sends nothing. The hub's
`fleet-wait` prints `event staged <file>`, and that is how the hub learns of the park. Send it a message
only where it doesn't run `fleet-wait`. The hub follows the "What follows this park"
line (`fleet-canonicals follow <name>`), and "What follows" says the hub does. Only a seat on `request-any`, the hub itself, requests
its own, as the next paragraph says.

**Or the park requests it.** Where the machine runs the request runner and the domain has enabled
self-refresh (`allow-self-refresh = true` in `fleet-canonicals`' config, set only once a test showed
the runner's refresh replaces the session), the park's last action, after the handoff is recorded, is
`fleet-canonicals request refresh <own name> --reason 'parked: <handoff>'`. The runner waits for the
turn to end, so the request cannot cut the park short, and refreshes it within a few minutes; "What
follows" then says so instead of asking the human. The turn that makes the request ends with a
statement like every other turn: a closing question leaves the session marked `blocked`, and nothing
the human can answer later is left to reach. Until self-refresh is enabled the runner refuses that
request (check `self-refresh` in its result file), and the human runs `refresh`. Skill
`canonical-takeover`, "Requesting from a sandbox", has the rules.

### A seat refreshed when it should have stopped

It is stopped, but the stop is refused: the gate on `down` wants a handoff recorded after the session it
ends started, and the fresh session has none. The fresh session itself re-records the handoff it read
(`fleet-canonicals handoff <name> --set <the same path>`), which is accurate only because it has done
nothing but read it, and only that session knows it has done nothing; then the stop goes through. Or
the human runs `down --force` from a terminal. No other session re-records a seat's pointer for it: the
gate exists so that the holder of the sitting attests that a handoff describes it. The request queue
does not take `--force` either, and that is not a gap to fill: it cannot tell who wrote a request, so
escape hatches stay the operator's, from a terminal.

### The launch prompt

It is thin: which canonical this is, and the handoff to read first. The launch composes it itself from
the fleet record:

```
This session is <name>, <canonicalIdentity>. The previous session's handoff is at <handoff>: read it first and resume the work it describes. Reply with one line confirming you have resumed, then begin.
```

It describes the session and names the handoff as a record of work to resume, rather than saying "you
are" and "follow it": a persona line followed by an instruction to obey a file is the shape a cautious
safety filter refuses as a prompt injection, and one did on a work machine (2026-11-04). Write a
by-hand kickoff prompt in the same form.

Task-specific detail (which sitting this is, which tracker to read next) belongs in the handoff, which
the successor reads anyway. Operating preferences never ride in a prompt: they reach a new session
through the always-on context layers. **Needing a preference spelled out in a kickoff prompt is the
signal that it belongs in those layers.** And on a by-hand launch, a long prompt is a shell argument,
with quoting, newline and truncation hazards that produce a session started from a mangled instruction
and no sign of it.

## Closing the outgoing session

A canonical's name resolves to its newest session, so a takeover leaves the outgoing session alive and
idle, still holding a row in the sessions view (`claude agents`). After a few handovers the view stops
answering the one question it is consulted for: is each canonical present exactly once. Closing the
outgoing session is part of the handover, not tidying afterwards.

- **When:** once the successor is confirmed up (skill `canonical-takeover`, the verify-the-name step),
  not before; closing first risks having no live canonical if the launch fails. A session cannot close
  itself as its own final act, so a park with no successor (a usage ramp-down) has nothing to close.
- **How, and who:** the human runs it, from a terminal; a session names the command and does not run
  it. A lifecycle verb on ANOTHER canonical is requested, not run, from a sandbox, and only by a
  requester the config allows to act on others (skill `canonical-takeover`, "Requesting from a
  sandbox"); a session may request its own `down`.
  - `fleet-canonicals dedupe [--dry-run] [<name>]` closes every session for a name except the newest.
    It never signals the session it runs inside. It exits 1 when it found a duplicate and did not close
    it, so exit 0 means none remain. The duplicate's process may still run, its row would not delete,
    or it is that session.
  - `fleet-canonicals down <name>` closes a canonical outright.
  - Both act on the list of live sessions, which inside a session's sandbox can be wrong (the base's
    `docs/reference/fleet-sessions.md`, "Sandbox and permissions"). Both stop the process and then
    delete the row with `claude rm <id>`, only once the process is shown to have ended.
- **Why delete, not just stop:** a stopped session leaves `claude agents --json` but stays in `--all`
  as a `done` row, and opening that row resumes it. A resumed session re-registers under the canonical
  name with its start time rewritten, so it looks like a fresh launch while carrying days of stale
  context and having resolved no handoff. If you are unsure whether a row is live or old, **do not
  open it to find out**; check `fleet-canonicals status` against the id you expect.
- **Deleting is reversible:** `claude rm` leaves the transcript on disk, and `claude --resume` (or
  `/resume`, whose picker includes deleted sessions) brings it back.
- **The worktree hazard:** deleting a row from the agents view removes a worktree Claude created for
  that session, uncommitted changes included. `claude rm` keeps such a worktree when it holds
  uncommitted changes, and both keep one with unpushed commits, one locked by a running session, or one
  you created. Step 3 commits before this point, which is what makes it safe; do not reorder.

### A worktree wedges the stop

A session still inside a worktree it entered **cannot be stopped at all**. The exit path tries to
remove that worktree, the worktree is locked while a session holds it, and the failed removal fails the
whole stop. A `refresh` then starts the successor but cannot end the old session, leaving two live rows
for one name, and `dedupe` hits the same wall.

The fix is at park time (step 1: merge or keep, then `ExitWorktree`), because by the time the stop
fails, the session that could have decided is the one that cannot be closed. If you are already in this
state: commit or merge what is in the worktree, `ExitWorktree` (keeping it) from the stuck session if
it still responds, and only then stop the row. Never force-remove the worktree to make the stop
succeed; that discards what the lock was protecting.
