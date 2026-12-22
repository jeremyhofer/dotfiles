---
name: parking-and-handoff
description: Use when a session is stopping, pausing, handing over, or being recycled — on any pause/stop/bedtime signal, when a usage ramp-down warning or gate fires, when writing or refreshing a dated handoff, when staging, placing or recording a canonical's handoff pointer, or when arming a resume for after a usage window resets. Also fires on "park", "wrap up", "checkpoint", "hand over", "recycle this session", `fleet-canonicals stage`, `place`, `handoff --set`, `handoff --check`, `wait-for-reset`, `resume-at`, `request refresh`. Covers the park steps and the handoff; files beside it hold the rest.
---

# Parking, checkpointing and handoff

Terms: **Canonical**: a long-lived, named session that owns one project. **Hub**: the canonical that
places handoffs (the `hub` key of `fleet-canonicals`' config), usually the director, else the one the
domain's half names; where none runs, the human places. **Handoff**: a dated file that tells a cold successor what it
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

- A usage window, a break, the end of a working day: **checkpoint**, preserving the work while the
  session continues. Finish, update the tracker, commit, start nothing new, leave the session up.
  **Commit is the step that matters**: it makes any stop safe.
- A deliberate recycle or a handover: **park**, ending the session so a successor takes over. Take
  all five steps. A park at the end of the day, or at the human's word to stop, ends in a stop, not
  a refresh. Before an idle gap longer than the prompt-cache lifetime, shed context depth instead.

## The five steps

Steps 1, 1b, 2 and 3 are **unconditional**, at a checkpoint as at a park. Steps 4 and 5 are
**recycling** steps, taken only when a successor will read the handoff; step 5's closing rule holds at
every turn of a background session. Update the tracker before the commit.

1. **Finish or cleanly abort the unit in flight, fast.** Start nothing new, not even a fix a review
   just surfaced: write it as a one-line next-session item.

   **Before a park, commit each running read's brief, and each finished read's full findings, to the
   register entry's research folder.** A seat that can't write there sends both to the session that
   keeps its register.

   **Leave any worktree this session entered**: a canonical parks from its primary checkout
   (`canonicalLaunchDir`). Merge the branch if done (skill `working-in-worktrees`), or keep it and say
   so in its tracker entry; then `ExitWorktree` either way. A stream that goes on keeps one branch name
   (skill `working-in-worktrees`, "A stream across sessions"). Left undecided, the stop can fail
   (`references/refresh-stop-and-close.md`, "A worktree wedges the stop").

   **Audit what this session leaves running, decide what becomes of each, and report it**; never
   decide its fate silently. List its subagents (`ListAgents` where it exists; peers are not yours
   to stop), its background jobs, work dispatched to a peer still expected to report, and every
   watch it promised a peer (the tracker entry names each). Mark each meaningful work or residue.
   Kill residue, orphans, and anything at a natural stopping point; let meaningful work run when the
   park only protects the session against a usage limit. You may stop a subagent whose result you
   no longer need. Park only when that is safe. When a refresh or a stop follows this park, wait
   for your subagents or stop them first, because it ends them. Below the critical level, wait for one
   whose result you need. Stop the others, because the fresh session can't reach them. At the
   critical level wait for no result. Before a park, each builder commits what it has. At the critical
   level, tell each builder to commit now, wait only for that, then stop it. Where its commit fails, it
   leaves the work staged. Stop every other subagent. Name each one's order, branch and commit in the
   handoff. For work that is only staged, name the worktree too, as the place to read it from.
   **State the audit's limit:** the Bash sandbox hides other processes from `ps`, so the list is what
   the session started, not proof the machine is quiet.

   **Then audit what this session made and leaves behind:** each worktree, pushed branch and scratch
   tree outside its temporary root. Remove each once the work that needed it has landed, in this
   sitting; record one you keep or cannot remove in the tracker entry with the reason. Commands and
   the watch rule: `references/handoff-details.md`.

1b. **Sweep for loose ends and give each a durable home.** Walk the whole session: unanswered
   questions, findings, promises, "later" items, unverified claims, changes not applied on every
   machine that consumes them, replies you owe. Each goes to its tracker entry, a decision record or a
   committed file (where a project has no register, one file named under "Read first"); only what fits
   none goes under "Not written elsewhere". Add any friction you met to the Friction entry in the register
   (skill `register-standard`, `references/friction.md`). **Nothing lives only in chat.**

2. **Update the work-tracker entries you touched**, including those from step 1b.

3. **Commit everything**, then push only where the repository's push policy allows. Where it needs
   the human first, commit and stop. Push each unfinished stream's branch under the stream's name.

4. **Write or refresh a dated handoff and record it as the pointer**, when recycling or handing over.
   It is not ready until `fleet-canonicals handoff --check <name>` prints `READY`. A pause that ends
   with the same session continuing needs no handoff.

5. **Stop**, when recycling or handing over. Open no new threads. Do not `/compact` at high context
   fill; a fresh session beats it.

   **Clear the presence mark when the human ordered the park or said he is leaving.** Run
   `fleet-canonicals presence clear <your name>` before you stop. Do not clear it at the context
   gate: only his word, to park or that he is leaving, clears it. A pointer you record does not end
   the mark. What the mark is: `references/handoff-details.md`, "The presence mark".

   **Every turn of a background session ends with a statement, never a question.** Record what needs
   the human in the tracker (step 1b) and state it: "Pending your decision, recorded in <entry>: A or
   B." The record keeps the ask reachable after a stop.

## Where the handoff goes

Read the handoff you started from first (`fleet-canonicals handoff <name>`). The new one names its
basename in its first 15 lines: ``Supersedes `<basename>`.`` The hub, whose shell can write the
handoffs repository, commits the handoff there: `references/placing-and-pointers.md`.

**Any other seat stages.** Draft under `$TMPDIR`, never the shared temporary root (`/tmp/claude/`).
Run `fleet-canonicals stage <name> <draft> [--kind checkpoint]`: it copies the draft to
`$FLEET_STATE/handoff-staging/` and records the pointer. A refusal means nothing was staged: fix the
draft and stage again. `stage` refuses a `Supersedes` line that does not name the current handoff (it
prints the line to add) and, where `stage-check` is configured, a draft that fails the handoffs
repository's commit gates (a refused real word: `references/handoff-details.md`). Parking while the hub is down is fine, but `$FLEET_STATE` is backed up
nowhere, so **say in the handoff that it is still staged**.

**Never use `Write` or `Edit` to reach a repository your Bash sandbox cannot write.** The test is
whether the human intended the block, not whether the gate let you.

**Cite every decision record with its log's prefix** (`ACME-ADR-0015`, not `ADR-0015`) where the
handoffs repository cites several logs. **Type a pointer path; never resolve it with a glob.**

## Check it before calling it ready

**No seat tells the human or the hub its handoff is ready until `fleet-canonicals handoff --check
<own name>` prints `READY`.** It changes nothing. Run it as the last step before the message that
says ready, not at staging: the commonest refusal is work done after the park. `NOT READY` prints the
refusal a refresh would print and exits nonzero; answer it with a new park (a fresh `stage`, so a
fresh stamp). An addendum or a re-recorded `--set` does not move the stamp.

## What a handoff contains

### Its form

Four parts, as headings, in this order (skill `handing-over-work`), on one page of 40 lines at most.
`stage` refuses a missing or empty part, or more lines: write "none" under an empty part.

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
- The human is halfway through resetting the token.
```

### A time, not just a date

Read the clock with its own command (`date +%H:%M`) before typing the header stamp; never estimate
it. A stamp later than the staging moment dates the park before it happened. Write absolute times in
the body ("committed at 18:32", not "earlier"), and cite when another document was written. A new
file's name carries local `HHMM` after the date, as `stage` writes it.

### State goes in the entry, and nothing is deferred to another handoff

Each piece of work's state goes in its tracker entry: where it stands, the next step, any unmerged
branch, anything promised to another session, and for work in phases the plan's path and current
phase. The handoff only points to the entry. For an unmerged branch it names the branch and its
commit, and never a worktree as the place to go on. A next step that publishes, sends or deletes
names the check that shows it is still to do. **Copy nothing from the handoff you started from.** If it
still matters, put it in its entry; if it fits none, finish it, add an entry where you may, put it
under "Not written elsewhere", or drop it.

**Never send the successor to an earlier handoff**: not "the 13:17 handoff stands except where this
one updates it", not a file name of an earlier park. Only the `Supersedes` line names another handoff.

### Nothing the successor needs lives in scratch

Cite no scratch path (session scratch, an exchange folder, `$TMPDIR`) for anything the successor
needs: commit the draft, result or measurement first, and cite that. A scratch line nothing depends
on carries `scratch-ok: <why nothing depends on it>`. "Held for approval" is not a reason.

### A workaround is reported as a defect, never taught as the method

When the sitting got past a block by a route a standing rule forbids or never sanctions (a second
clone, an unsigned commit, a hand-edited deployed file), the handoff names it as a defect, with the
rule it broke and the sanctioned route; the block goes to whoever owns the rule. It never reads as
instructions to repeat.

### What follows the park

One line under "What follows", within the first 15 lines, and again in the park message to the hub.
It opens exactly `**What follows this park: (N)` and names one of three:

1. **Refresh now, to continue working.**
2. **Stop, brought back up at a named time or event** ("tomorrow morning").
3. **Stop, with no return planned.**

For example: `**What follows this park: (2) stop, brought back up tomorrow morning.**`

**A seat the human is working with live says so on the line** and in every report to the hub:
`**What follows this park: (1) refresh now, held: the human is working live with this seat.**` A prose
note does not count: the hub follows the line.

**A seat the human is in is refused a refresh or a stop while its presence mark is live**, whatever its line
says: `references/handoff-details.md`, "A held seat".

**A refresh is for a seat that keeps working now.** A park at the end of the day, or at the human's
word to stop, is (2) or (3), never (1). Where the hub acts on parks, the last action, once the handoff is recorded, is
the park message to it with the line. Where the human does, or the seat may request its own refresh:
`references/refresh-stop-and-close.md`. End that turn on a statement.

- **A seat that changes its handoff restages before it reports "parked".**
- When you act on a message after you staged, stage again before you stop.
- Send the park message after your last staging.
- When your handoff must change after the park message, tell the hub before you stage again.

## When the coordinating seat parks

Before its refresh it tells every live canonical to hold messages for it: `references/coordinating-seat.md`.

## Closing the outgoing session

Closing it is part of the handover, once the successor is confirmed up (skill `canonical-takeover`),
never before. The human runs the close from a terminal; a session names the command and does not run
it. A park with no successor has nothing to close. Never open a session's row to learn whether it is
live. Commands: `references/refresh-stop-and-close.md`.

---

If `~/.dotlocal/skills/parking-and-handoff.md` exists, read it: it is this domain's half (the hub,
the handoffs repository, the hooks, the usage plan). If not, this page and its files are the whole.
