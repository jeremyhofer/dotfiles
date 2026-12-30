---
name: recording-what-you-learn
description: Use when about to save something learned for a future session — a correction from the user, a gotcha, a decision, a preference, a fact about a tool or machine, "remember this", "note that for next time" — and BEFORE writing any file into Claude Code's auto-memory store (the per-project `memory/` directory under `~/.claude`). Also fires when a `memory-placement` hook refuses a memory write. Covers why the memory store is the wrong home, where each kind of learning belongs instead, where a note goes when this session cannot write its home, and what to do about a memory that is now wrong.
---

# Recording what you learn: put it where the next session will read it

## Why not the memory store

Claude Code's auto memory saves notes to a per-project `memory/` directory under `~/.claude`.
Its own instructions encourage this, and it is the wrong home for almost everything:

- **Unversioned.** No history, no review, no diff. A wrong memory is never caught.
- **One machine.** It does not travel to a second machine, a teammate, or a fresh clone.
- **Invisible to the project.** The next session in the repository reads the repository: its
  context file, its docs, its skills. It does not look for your notes, and a store keyed to a
  different path is never loaded at all.

So a lesson saved there is usually a lesson lost. Measured on one machine: a store was cleaned out
completely, and it had six new memories three days later, every one with a better home.

## Where each kind of learning goes

First, check whether a rule that the session had loaded already covers it.

- **It does, and you or an automated check noticed the slip in the same sitting.** Correct the slip. If you can't, say so in your report. Then stop here:
  record no learning and build nothing.
- **It does, and a person or another session pointed the slip out, or it was found after that sitting.** Don't write the rule anywhere a second time. If a tool could check it, use
  step 2 below, and no other step. If none could, change a tool's output, a hook or a skill's description, so that it points to the rule at the moment when the rule applies.
- **No loaded rule covers it.** Take the first step below that fits.

The steps:

1. **It is only a fact about a tool, a machine or an incident.** Put it in the docs of the repository that owns it.
2. **A program could do the action, or check it,** today or after a small change. Put it in the tool that the work already passes through: its
   output, a warning or a refusal. If the work passes through no tool, use a hook, a lint or a test. If you build it in this sitting, you are done.
   If you don't, name it in your report as work still to do. If no loaded rule covers the learning, also take the first of steps 3 to 5 that fits.
3. **The moment that needs it is easy to recognize:** a tool's name, an error, a type of document, a release. Put it in the skill for that task, and
   name the moment in its description. If only one repository needs it, use that repository's skill for the task. If it has none, use its docs.
4. **Nothing in the work would remind a session, in one repository.** Use that repository's context file: `AGENTS.md`, or `CLAUDE.md` if it has no `AGENTS.md`.
5. **Nothing in the work would remind a session, in any repository.** Use the user's own `CLAUDE.md`. Every session pays for each line there. If the user didn't ask
   for the rule to hold everywhere, ask first.

Work still to do goes in the project's tracker, and only if the user asked for it to be tracked.

A decision record, a history line or a research note says why a rule exists. It makes no session follow the rule. So a rule also goes in one of the places above.

Two tests before writing:
- **Is it still true?** Check it against the code or config it describes before recording it.
- **Does the home already say it?** Open the home and look. If it does, record nothing.

**Write it into the home now**, in the same sitting, as a normal change to that repository. If the
repository has a commit or review process, the learning goes through it like any other change.

## When you can't write the home

The right home may need someone else's approval, or this session may be unable to write it. Then put
the note in your report or your handoff. Name its destination, and the reason you didn't write it
there. The reader of the report takes it to the destination. Don't save it in the memory store, even
for a short time. The note is done when the destination has it.

## A memory that is now wrong

A change you make can falsify something a memory says. That memory then misleads every session that
loads it. Fix it in the same sitting:

- Where the folder is open to your file tools, correct that memory.
- Where the folder is closed, don't write it by another route, such as a shell command. Put the file
  name, the false statement and the correction in your report or your handoff.

Don't create a memory to hold a correction.

## A private layer, if this machine has one

If a file named `fleet.md` sits beside this `SKILL.md`, read it now. It adds the homes that belong
to this machine's owner (their shared notes repository, their tracking rules, their other
repositories). Where it differs from the list above, it wins.
