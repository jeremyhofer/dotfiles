---
name: parking-and-handoff
description: Use when a session is stopping, pausing, handing over, or being recycled — on any pause/stop/bedtime signal, when a usage ramp-down warning or gate fires, when writing or refreshing a handoff, when staging, placing or recording a canonical's handoff pointer, or when arming a resume for after a usage window resets. Also fires on "park", "wrap up", "checkpoint", "hand over", "recycle this session", `fleet-canonicals stage`, `place`, `handoff --set`, `handoff --check`, `wait-for-reset`, `resume-at`, `request refresh`. Covers the park steps and the handoff; files beside it hold the rest.
---

# Parking, checkpointing and handoff

Terms: **Canonical**: a long-lived, named session that owns one project. **Hub**: the canonical that
places handoffs (the `hub` key of `fleet-canonicals`' config), usually the director, else the one the
domain's half names; where none runs, the human places. **Domain's half**: the file
`~/.dotlocal/skills/parking-and-handoff.md`, this skill's private part; without it this skill is whole.
**Handoffs directory** (`<handoffs>` below): the `handoffs` key of `fleet-canonicals`' config, the
repository that holds each seat's handoff. **`$FLEET_STATE`**: where `fleet-canonicals` keeps pointers
and staging (default `~/.local/state/fleet-canonicals`). **Tracker**: the work register where the
project has one (skill `register-standard`). Without one, it is the committed file that holds the
work's state, which the handoff names under "Read first". "The register" and "tracker entry" mean it. **Handoff**: a dated file that tells a cold successor what it
needs. **Pointer**: the record of the handoff the next launch reads (`fleet-canonicals handoff <name>`
prints it, `--set <path>` records it). **The human**: the person who decides; only they approve.

Open a file only on its condition. Each is under `~/.claude/skills/parking-and-handoff/`.

- `references/placing-and-pointers.md`: you are the hub, or you place or repair a pointer.
- `references/refresh-stop-and-close.md`: who acts on your park, a refresh request, a launch
  prompt, closing the session, a worktree that blocks a stop.
- `references/handoff-details.md`: the tail of a step or handoff rule.
- `references/coordinating-seat.md`: the seat the other canonicals report to parks.
- `references/arming-a-resume.md`: you arm a resume after a usage window resets.
- `references/why.md`: the reason or incident behind a rule.

## When this runs, and what outranks it

A pause, stop or end-of-day signal from the human, or a usage threshold. **A usage
threshold does not apply while a usage override is active** (`claude-usage-override status` exits 0):
it is no reason to checkpoint, slow down or park, though the service's 100% limit still stops work.
Never set, extend or clear one on your own initiative.

The context gate is the hook that tells a session how full its context is. **A park at the context gate starts
at the high context level** (`context-high-pct`), once the current step is finished. The watch level is no reason
to park. At the critical level, stop the step at once in a clean state, wait for no new result, and park. If the
human is working in the seat now, ask first. Stop every subagent, as step 1 says.

**A pause outranks everything else the session is doing**, including autonomous defaults, escalation
and being exhaustive. The rule is "never
impede wrapping up", not "never compact": a `/compact` or trim the human asks for stays allowed.

## Checkpointing is not parking, and most pauses are checkpoints

- A usage window, a break, the end of a working day with the session left up: **checkpoint**,
  preserving the work while the session continues. Finish, update the tracker, commit, start nothing new, leave the session up.
  **Commit is the step that matters**: it makes any stop safe.
- A deliberate recycle or a handover: **park**, ending the session so a successor takes over. Take
  all five steps. A park at the end of the day (the session is to end), or at the human's word to stop,
  ends in a stop, not a refresh. Before an idle gap longer than the prompt-cache lifetime (one hour on
  a subscription), shed context depth instead.

## The five steps

Steps 1, 1b, 2 and 3 are **unconditional**, at a checkpoint as at a park. Steps 4 and 5 are
**recycling** steps, taken only when a successor will read the handoff; step 5's closing rule holds at
every turn of a background session. Update the tracker before the commit.

1. **Finish or cleanly abort the unit in flight, fast.** Start nothing new, not even a fix a review
   just surfaced: write it as a one-line next-session item.

   **Before a park, commit each running read's brief, and each finished read's full findings, to the
   register entry's research folder.** A seat that can't write there sends both to the session that
   keeps its register.

   **Audit what this session leaves running, decide what becomes of each, and report it**; never
   decide its fate silently. List its subagents (`ListAgents` where it exists; peers are not yours
   to stop), its background jobs, work dispatched to a peer still expected to report, and every
   watch it promised a peer (the tracker entry names each). Mark each meaningful work or residue.
   Kill residue, orphans, and anything at a natural stopping point. You may stop a subagent whose
   result you no longer need. A park ends your session so that a fresh one can go on; a checkpoint,
   where the session stays up, does not. A refresh or a stop that follows a park ends every subagent,
   builders included, so wait for them or stop them first. Let meaningful work run on only at a
   checkpoint. Park only when ending the session loses no running work.

   Below the critical level, wait for a subagent whose result you need. At the critical level wait
   for no result. Before you stop a builder, needed or not, have it commit what it has. Where the
   commit fails, it stages the work. At the critical level, tell it to commit now and wait only for
   that. Stop every subagent you don't wait for and can't let run.

   Name each one's order, branch and commit in the handoff. For work that is only staged, name the
   worktree too (skill `working-in-worktrees`, "A stream across sessions"). Before the park, commit
   what a builder left outside its worktree (a report, a log). Or put its content in the register
   entry or the handoff. **State the audit's limit:** the Bash sandbox hides other processes from
   `ps`, so the list is what the session started, not proof the machine is quiet.

   **Then, with no subagent still running, leave any worktree this session entered**: a canonical
   parks from its primary checkout (the directory its declared launch starts in, `canonicalLaunchDir`
   in the fleet record). Run `ExitWorktree` with `keep`. Then merge the branch if done (skill
   `working-in-worktrees`), or keep it and say so in its tracker entry. A stream that goes on keeps one branch
   name (same skill, "A stream across sessions"). Left undecided, the stop can fail
   (`references/refresh-stop-and-close.md`, "A worktree wedges the stop").

   **Then audit what this session made and leaves behind:** each worktree, pushed branch and scratch
   tree outside its temporary root. Remove each branch and scratch tree once the work that needed it has
   landed, in this sitting. A session can't remove a worktree: hand the removal over, as
   `references/handoff-details.md` says. Record one you keep or cannot remove in the tracker entry with the reason. Commands and
   the watch rule: `references/handoff-details.md`.

1b. **Sweep for loose ends and give each a durable home.** Walk the whole session: unanswered
   questions, findings, promises, "later" items, unverified claims, changes not applied on every
   machine that consumes them, replies you owe. Each goes to its tracker entry, a decision record or a
   committed file. Where a project has no register, that file is the one named under "Read first". Only
   what fits none goes under "Not written elsewhere". One exception: a reply a peer is blocked on is
   sent now, before the park ends, since a reply is not new work. Add any friction you met to the Friction entry in the register
   (skill `register-standard`, `references/friction.md`). **Nothing lives only in chat.**

2. **Update the tracker entries you touched**, including those from step 1b.

3. **Commit everything**, then push only where the repository's push policy allows. Where it needs
   the human first, commit and do not push; a park still takes steps 4 and 5. Where the policy
   allows the push, push each unfinished stream's branch under the stream's name.

4. **Write or refresh the handoff and record it as the pointer**, when recycling or handing over.
   It is not ready until `fleet-canonicals handoff --check <name>` prints `READY`. A pause that ends
   with the same session continuing needs no handoff.

5. **Stop**, when recycling or handing over. Open no new threads. Do not `/compact` at high context
   fill; a fresh session beats it.

   **Clear the presence mark when the human ordered the park or said he is leaving.** Run
   `fleet-canonicals presence clear <your name>` before `stage`: `stage` wakes the hub, and a live mark refuses its `follow`. Do not clear it at the context
   gate: only his word, to park or that he is leaving, clears it. A pointer you record does not end
   the mark. What the mark is: `references/handoff-details.md`, "The presence mark".

   **Every turn of a background session ends with a statement, never a question.** A background
   session is one started with `claude --bg`, as every seat is. The one exception is a turn that
   answers the human's own prompt in that session: there, ask them directly. Record what needs
   the human in the tracker (step 1b) and state it: "Pending your decision, recorded in <entry>: A or
   B." The record keeps the ask reachable after a stop. Where `asks` exists, put the question there
   too, with `asks add` (skill `fleet-messaging`, section 7).

## Where the handoff goes

Each seat has one handoff file, `<handoffs>/<name>.md`. A new handoff replaces it, and Git keeps the old one. Nothing else points to a handoff. The hub, whose shell can write the handoffs repository, commits the
handoff there: `references/placing-and-pointers.md`.

**Any other seat stages.** Write the handoff in `$TMPDIR`, never the shared temporary root (`/tmp/claude/`),
and run `fleet-canonicals stage <seat> <file> [--kind checkpoint]`. Write no "What follows this park" line in a
checkpoint: `follow` would take it for a park. `stage` sends nothing. The hub learns of a park from
`fleet-wait`, which prints `event staged <file>` for a file staged while it waits. Send the hub a message only where it
doesn't run `fleet-wait`. To tell, run `fleet-wait --armed`: the hub runs it when the hub's name is listed under `armed:`.
When you can't tell, send the message. Run the check below, then end your turn. `stage` copies the draft to
`$FLEET_STATE/handoff-staging/` and records the pointer. A refusal means nothing was staged: fix the
draft and stage again. Where `stage-check` is configured (a check the domain sets, run on the draft at `stage`), `stage`
refuses a draft that fails the handoffs repository's commit gates (a refused real word: `references/handoff-details.md`). It
records the draft's "What follows this park" line, and `fleet-canonicals status` shows it beside the seat while it is
stopped: `back at 06:00`, `on Jeremy` or `on <event>`. Parking while the hub is down is fine, but `$FLEET_STATE` is backed up
nowhere, so **say in the handoff that it is still staged**.

**Never use `Write` or `Edit` to reach a repository your Bash sandbox cannot write.** A block holds for every
route to the same action: a sandbox refusal, a deny rule, a hook. Don't do the blocked action another way,
even when another tool lets it through. Leave that step undone and name the block in the handoff.

**Cite every decision record with its log's prefix** (`ACME-ADR-0015`, not `ADR-0015`) where the
handoffs repository cites several logs. **Type a pointer path; never resolve it with a glob.**

## When you start

The launcher shows you any order first, then the messages left for you, then the handoff. If a message cancels or changes the order, follow the message. Otherwise do the order first. Then read the entries that the handoff names (`fleet-canonicals handoff <name>` prints it). Trust the handoff, and check again only what could have changed since it was written.

## Check it before calling it ready

**A handoff is not ready until `fleet-canonicals handoff --check <own name>` prints `READY`.** It
changes nothing. Run it last, after `presence clear` (step 5), `stage` and any work done since, then end your turn. Where you
tell the human yourself that the park is ready, run it first. The commonest refusal is work
done after the park. `NOT READY` prints the
refusal a refresh would print and exits nonzero; answer it with a new park (a fresh `stage`, so a
fresh stamp). An addendum or a re-recorded `--set` does not move the stamp.

## What a handoff contains

### Its form

Four parts, as headings, in this order (skill `handing-over-work`), on one page of 40 lines at most.
`stage` refuses a missing or empty part, or more lines: write "none" under an empty part.

```
# project-a-canonical park, 2026-01-14 (20:14)

**Parked 2026-01-14 20:14 EST.**

## What follows
**What follows this park: (1) refresh now.** The hub acts on it.

## Read first
- ABC-0012, its Next action and its last History entry.

## Next step
- ABC-0012: run the migration on the second machine.

## Not written elsewhere
- The human is halfway through resetting the token.
```

### Stamp, scratch and workarounds

Read the clock with its own command (`date +%H:%M`) before typing the header stamp; never estimate it. For an unmerged branch, name the branch and its commit, never a worktree as the place to go on. A next step that publishes, sends or deletes names the check that shows it is still to do. Cite no scratch path for anything the successor needs: commit the draft, result or measurement first. Name a workaround past a block as a defect, never as the method. Full rules: `references/handoff-details.md`, "Stamp, scratch and workarounds".

### What follows the park

One line under "What follows", within the first 15 lines.
It opens exactly `**What follows this park: (N)` and names one of three:

1. **Refresh now, to continue working.**
2. **Stop, brought back up at a named time or event** ("tomorrow morning").
3. **Stop, with no return planned.**

For example: `**What follows this park: (2) stop, brought back up tomorrow morning.**`

**A seat that stops because it is idle gives its reason below this line.** Skill `running-the-fleet`, "Why is this
seat idle?", has the steps to take first and the reason's parts.

**A seat the human is working with live says so on the line, whichever of the three it names.** Say it
too in each message to the hub that reports the park or says it is ready: `**What follows this park: (1) refresh now, held: the human is working
live with this seat.**` A prose note does not count: the hub follows the line.

**A seat the human is in is refused a refresh or a stop while its presence mark is live**, whatever its line
says: `references/handoff-details.md`, "A held seat".

**A refresh is for a seat that keeps working now.** A park at the end of the day, or at the human's
word to stop, is (2) or (3), never (1). Where the hub acts on parks, `stage` sends nothing: the hub's
`fleet-wait` prints `event staged <file>`. Where the human acts on them, or the seat may request its own refresh, open
`references/refresh-stop-and-close.md`. End that turn on a statement.

**Before your own `request refresh` or `request down`, end each subagent or let it finish.** The request waits for an
unfinished subagent, your own included, and goes stale. If it did, send it again once no subagent runs.

- **A seat that changes its handoff restages before it reports "parked".**
- Stage after your last work. A handoff that must change is staged again.
- When you act on a message after you staged, stage again before you stop.
- Where the hub doesn't run `fleet-wait` (the test is under "Where the handoff goes"), send it a message that says you
  parked, after your last staging.
- When your handoff must change after the hub has your park, by your message or its `fleet-wait`, tell the hub before
  you stage again.

## When the coordinating seat parks

Before its refresh it tells every live canonical to hold messages for it: `references/coordinating-seat.md`.
That hold notice asks each peer to act, so it is sent. It is not a park message. It does not say the park is done.

## Closing the outgoing session

Closing it is part of the handover, once the successor is confirmed up (skill `canonical-takeover`),
never before. The human runs the close from a terminal; a session names the command and does not run
it. A park with no successor has nothing to close. Never open a session's row to learn whether it is
live. Commands: `references/refresh-stop-and-close.md`.

---

If `~/.dotlocal/skills/parking-and-handoff.md` exists, read it: it is this domain's half (the hub,
the handoffs repository, the hooks, the usage plan). If not, this page and its files are the whole.
