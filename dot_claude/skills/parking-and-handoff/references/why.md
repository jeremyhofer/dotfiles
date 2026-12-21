# Why the parking rules are what they are

Open this when you need the reason, measurement or incident behind a rule on the
`parking-and-handoff` page. Path: `~/.claude/skills/parking-and-handoff/references/why.md`. The
headings match the page's. The rules themselves are on the page and in the files it names; this file
adds no rule.

## Checkpointing is not parking, and most pauses are checkpoints

Running all five steps on every pause assumes a pause ends the session. Usually it does not: sessions
survive for days and rarely approach a full context window. Commit is the step that matters because it
is cheap, preserves the actual work, and makes any stop safe.

The one thing that costs real headroom is an idle gap longer than the prompt-cache lifetime: the next
request rebuilds the cache at a premium, in proportion to context depth. That is a reason to shed depth
before a long gap, not a reason to write a handoff.

## The five steps

- **Why the audit of what is running exists.** From inside the session, work in flight and leftover
  residue look the same and have opposite right answers, so a park never decides their fate silently.
  The failure the audit prevents is silence, not blindness: a job the session knew about, left
  unreported, whose completion later re-invokes the parked session at a moment nobody chose.
- **Why a handoff is not written when the same session continues.** The commit preserved the work. A
  handoff preserves only orientation, and writing one spends the context the pause was meant to
  protect.
- **Why every turn ends with a statement.** A long-running session cannot tell which turn will precede
  an idle stop, so a rule kept for "the final turn" is kept too late. Claude Code's agent view marks a
  session whose last turn asked its human something as `blocked`. The mark outlives the process: after
  an idle stop the session stays in the live listing as `blocked`, so `up` reads it as running. A queued
  `resume` still reaches it once the runner can prove no process is behind it, but resuming brings back
  the stale question. A queued `refresh` reaches it only if the session parked first, its handoff
  recorded after it started; otherwise only a `refresh` from a terminal does. Four long-running
  sessions on one machine were left in that state in one day (2026-11-08): three by a closing question
  before going idle, and one by a mid-session turn ending "Which do you want?", after which the human
  stepped away and the idle stop came.

## Where the handoff goes

- **Why `Write` and `Edit` are not a way around the sandbox.** They can reach arbitrary absolute paths
  because the sandbox covers only Bash and its children. The test is not "the gate let me" but "is this
  the block the human intended".
- **Why a glob is never used to resolve a pointer path.** `--set` checks only existence, so a glob that
  matches several handoffs records the wrong one and nothing complains.

## Check it before calling it ready

On 2026-12-05 a coordinating seat told the human its handoff was ready. The refresh the human then ran
was refused, 123 tool calls past the document's stamp, which neither its addenda nor a re-recorded
pointer had moved. Nothing let a seat run the gate short of the refresh itself, and a sandboxed
`refresh --dry-run` stops at "not in the sessions list here" before the gate. `handoff --check` closes
that gap.

## What a handoff contains

### A time, not just a date

Sessions turn over in hours, so a date alone cannot tell "a previous session" from "a previous day",
and a successor reads it as the second. A handoff written half an hour earlier gets treated as settled
overnight. The header stamp works on every machine, because it is text in a document with nothing to
deploy. A stamp written from an estimate was later than the moment the handoff was staged; it dated the
park before it happened, and was caught only at its successor's launch, with the human at the terminal.
The `HHMM` in the file name sorts chronologically, unlike adjective suffixes.

### State goes in the entry, and nothing is deferred to another handoff

A reference makes the successor read a chain of files, each written against an older state, and a
copied list grows at every park until nobody reads it. Measured over one domain's 858 placed handoffs:
118 named another handoff's file outside the `Supersedes` line, and 403 pointed at "the HH:MM handoff"
or "the predecessor". The 60 newest, which copied instead, ran to 31 KB in the middle.

Work with several phases needs its state most, and it is the most often omitted.

### Nothing the successor needs lives in scratch

Scratch areas are cleaned on a schedule the handoff's author does not control, and a committed pointer
to them reads as safe while the file behind it is gone. "Held for approval" is not a reason because it
is the case the rule exists for.

### A workaround is reported as a defect, never taught as the method

A successor copies a handoff's way of working as practice. Measured: a handoff that said a session
"worked in a scratch clone instead" was followed by about six more scratch clones in its successor,
each skipping the repository's commit gate, before a person caught it.

### What follows the park

- A refresh launches a successor that pays its whole startup context. For a park at the end of the day
  that successor would sit idle until morning, so the park is a stop.
- Measured: a seat idle between its human's messages parked at the hub's word with "(1) refresh now" and
  a prose note that the human was working with it, and was refreshed mid-session with them. The hub
  follows the line, which is why the held form is on the line.
- The hub runs `follow` on the handoff staged when the park message arrives. A seat staged again
  after its park message. The hub's `follow` had already run on the superseded handoff. The successor
  started from it and needed a message to catch up. The park message is the hub's cue to read the
  staged handoff, so a change after it must reach the hub first.

A seat restages before it reports "parked" because the hub acts on the report. A successor once
started on an old handoff while its seat was still writing the newer one. `follow` refuses while a
`stage` is writing, but it cannot see a seat that has not started one.

A running read ends with the session that started it, and its brief with it. Both go to the register
entry before the park. Otherwise the read is paid for twice or its findings are lost.

## Closing the outgoing session

The reasons sit beside their rules in `~/.claude/skills/parking-and-handoff/references/refresh-stop-and-close.md`.
