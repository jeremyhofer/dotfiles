---
name: handing-over-work
description: Use when writing or reading an order, a plan, a report, a review or a handoff — dispatching a subagent, giving another session work, reporting what was done, reviewing work, parking — when asking the human to decide, and when deciding where something belongs (chat, register entry, committed file, decision record) or if work needs another check. Also fires when a tool refuses a text for a missing part ("no Done when", "the handoff has no part", "no proof"), and on "what format", "definition of done", "proof", "who checks this", "does this need a review". Covers the six forms (decision too) with their parts, the four places, checking each thing once, which agent a subagent's job goes to, and how to add an automated check.
---

# Handing over work: forms, places and checks

This page is the one home of these rules. Another skill, agent or tool points here and does not repeat them. The names of the
parts are in `~/.config/handing-over-work/forms.json`, which the tools read.

## The six forms

Work passes between sessions, and decisions go to the human, in six forms. Each has these parts, as headings, in this order.

- **Order**, to a session or a subagent: Why, Done when, Limits, Entry.
  Before an order runs on another machine or account, list what its answer may carry back. Check each item against the start file's private list.
- **Plan**: Why, Done when, Left out, Steps.
- **Report**: Result, Proof, Decisions made, Put off. The answer to a question needs only the first two.
- **Review**: Verdict, Faults.
- **Handoff**: What follows, Read first, Next step, Not written elsewhere.
- **Decision**, to the human: What it is, What changes, Choices, Still open, Take first.

A part means the same in every form.

- **Why**: what the work is for, with the human's own words if they spoke about it.
- **Done when**: what will be true at the end, so that someone can check it. Name each project and machine it must reach.
- **Limits**: what the work may change, and what it must leave alone.
- **Entry**: the id of the register entry the work belongs to. With no register, the one committed file that holds the work's state, as for Read first. With no such file,
  write "none" and put the state in the order itself.
- **Left out**: what the plan won't do.
- **Steps**: in order, with who does each.
- **Result**: what is true now, for each "done when".
- **Proof**: what you ran or opened, and what happened. A report that names a mutant gives its file:line and the change it makes.
- **Decisions made**: each choice that the order didn't settle, and why.
- **Put off**: each thing left for later, why, and when it will be done.
- **Verdict**: "done", "not done" or "can't tell" for each "done when", and what you saw.
- **Faults**: the worst first, each with its place, what goes wrong, and how sure you are.
- **What follows**: open it with `**What follows this park: (N)` and then say which, as in `(N) refresh now.**`. N is 1 (refresh now), 2 (stop until a named time or event) or 3 (stop). A seat the human is working with writes `held: the human is working live with this seat` on that line. Skill `parking-and-handoff` has the rest.
- **Read first**: the register entries to open, by id. With no register, the one committed file that holds the state.
- **Next step**: the next thing to do in each of those entries.
- **Not written elsewhere**: what no entry holds, such as a step the human is in the middle of.

If a part has nothing in it, write "none". In an order to a subagent, plain text that
starts each part with its name is enough.

A handoff is one page, 40 lines at most. Small work needs no plan. The plan of a big piece of work points to the goals in the
entry, and doesn't copy them.

## Putting a decision to the human

Use the decision form for a choice that is the human's, a plan that needs a yes, a goals page and a register review. A goals page lists what a big piece of work is for, and the human agrees to it before the work starts. A register review goes through tracked work with the human.
The message has this form's parts only. A plan keeps its own form where it is filed. Write the message for someone who has nothing else.
Every session uses it when it talks to the human itself, and not only through a coordinating session.

- **What it is**: the thing in plain words, how it stands today, and what that costs or risks for the human now.
- **What changes**: what would be built or changed, in concrete steps, in order, with who does each. Then what it takes from the human: sittings (times they must be at the machine), time, keys, money.
- **Choices**: each decision by itself, with four things. What it decides. Every real option, with what it costs the human in practice. The recommendation, with its reason. What silence means, and the date or event after which it holds.
- **Still open**: what is untested, assumed or unknown, and which choice it could change.
- **Take first**: the decision to answer first, and why.

Rules:

- Leave out a question that the human has already answered, or has told a session to decide. Look for that answer first.
- Every choice says what happens if the human says nothing, and so do the goals. Silence never means the riskier option. Where every option carries a risk, it means the least risky one.
- Word each choice so that its answer is the name of an option. Only a yes-or-no choice may be answered "yes" or "no".
- Give the numbers, times and names that a choice turns on. A link to a page is for more detail, and never in place of a part.
- Put one topic in a message. With more than three decisions, send the first two parts and the first choice, and say how many choices follow. Send the next choice after each answer, or once the silence option holds.
  The first choice is the one that "Take first" names: say why it is first. Put each point of "Still open" with the choice it could change. Neither part needs its own heading then.
- Where silence can't settle a choice, say that the work waits for the answer. Then send the next choice that doesn't depend on it.
- A "yes to all" may stand at the end of a message with two or three choices. It never replaces a part.
- For one decision that is cheap to undo, a sentence for each part is enough. "Choices" still has its four things.
- Leave out how the thing was made, reviewed or numbered, unless a choice turns on it.
- In steps for the human, leave out what is always so on their machines, such as a key that is always plugged in. `~/.dotlocal/skills/handing-over-work.md` names those, where it exists. Check what you can, such as the power, and speak only when something is off.
- Keep every PIN, touch, password and unlock that a step asks for, and what to do when a login fails.

In a register review, put one entry at a time. "What it is" says what the entry is for and where it stands. "What changes" says what its work would change. "Choices" are its goals, its open questions, or dropping it. Agreeing to the goals, each open question, and dropping the entry each count as one decision. Leave out each one that isn't open. If the human decides which entry goes first too, say what the entry would go ahead of, and what then waits.

On a goals page, "What it is" has the human's own dated words. Each goal answers yes to three questions:
1. Does it name a person, and what is better for them?
2. Would it still be true if you built something else to reach it?
3. Does it rule out a task? Name one.

**The check.** A `cold-reader` reads a message with two or more decisions, or one that costs the human a sitting, before it goes to them. Give it the whole draft, before you split it. Its order gives no background. The "Done when" is only this: "For each choice, say what changes for the human and what each option costs them. Say what you had to guess." A guess is a fault: fix it before you send. If the fix changed a choice, a fresh `cold-reader` reads the draft once more. If that read still finds a guess, the message isn't ready: rewrite that part.

## The four places

What you write goes in one of four places.

- **Chat only**: what nobody needs later.
- **The work's register entry**: the plan, the state and the proof. If you keep no register, your report carries the proof, and the
  session that gets it writes it in the entry.
- **A file committed in the project**: anything longer than about a page. The message gives its path and the result in one line.
- **A decision record**: what later work has to follow.

A message between sessions never holds the only copy of anything that is needed later.

## One check for each thing

Each thing is checked once, by one named session, which writes down the proof.

- Whoever builds it tests it, sees it working, and writes the proof.
- Whoever ordered it reads the proof, and confirms that the result is what was asked for. They don't run the tests again.
- Where there is a coordinating session, it reads the `checker`'s proof for a big piece of work against the human's goals. It doesn't check the work again. That session is the hub of skill `fleet-messaging`: the director, or the seat that coordinates across projects.
- The human never has to check work for correctness.

Check again only when the proof is missing, when something has changed since, or when the result looks wrong.

A fresh subagent that didn't do the work reads four things, and nothing else: a major design, a change that affects other
projects, the end of a big piece of work, and a message that puts decisions to the human, where "The check" above asks for it.

- A major design, before it goes to the human or is built: the `critic`. A design is major when it needs a decision record filed in `docs/adr/` (skill `project-documentation`).
  An old decision that is only written again in a new form needs no reader.
- A change that alters how something works for other projects, before it lands: the `critic`. If the change is only text that
  other sessions follow, use the `cold-reader` instead.
- The end of a big piece of work: the `checker`. Work is big when more than one seat built it, when it reaches more than one
  project, or when a mistake in it could hurt money, security, the human's data or a public release.
- A message with two or more decisions for the human, or one that costs them a sitting: the `cold-reader`. "The check", in
  "Putting a decision to the human", says what to give it.

Except for such a message, give it the order and the work, and not your opinion of it. Fix what it finds, or
write down why not. Look yourself at each "can't tell".

If a fix changed what was decided or how the thing works, it reads that
part once more. Then stop. If that read finds another such fault, the work isn't ready. Your report says so,
names the fault, and goes to whoever ordered the work.

## Giving work to a subagent

- Use the agent made for the job: `finder`, `researcher`, `builder`, `checker`, `critic` or `cold-reader`. It already has its
  instructions, its model and its form, so give it only an order.
- An order names no co-author line, and no model for one: a builder uses the line that its own reminder gives.
- If none of them fits, or the work needs no judgment, use a general agent and name its model. Use Haiku for work that needs no
  judgment, such as renaming. Use Sonnet for most work. Use Opus to make a design, or for a fault that nobody can explain.
- Give it no more than it can finish in about 250,000 tokens, which is about 30 long decision records read and written up. Start
  pieces that don't depend on each other at the same time.
- Send a finished builder its next job by message while its context has room.
- Give no worktree to a subagent that only reads. Each start or end of a worktree subagent adds the
  sandbox description, about 11 KB, to your context again.
- When it has reported, stop anything it left running, unless the report says why that must go on. If it ends without a report,
  check what it changed before you start another.

## Adding an automated check

- See an automated check fail once: when you build it, or when it is first used on something new. Break the thing it guards, watch the
  check fail, and undo the break. Its test keeps that proof, so nobody does it again.
  - A small change whose result you can see directly needs no deliberate break.
  - Security, data that could be lost, money and releases need more. There, break it yourself before you rely on the check, in the
    smallest way that it has to catch.
- A check that takes under 60 seconds runs at every commit. One that takes longer runs before the change lands. A check too
  slow for that waits for the nightly run. In the dotfiles base, those are the mutant tests and the input audit. Where there
  is no nightly run, the slow check runs before the change lands, with the others.
  Don't make one check wait behind another: when the first fails, the second doesn't run, and nobody
  is told.

## What the tools check

A tool sees that a part is there, and not that it is true. The one named session that checks each thing (above) judges that.

- `fleet-canonicals stage` refuses a handoff with a part missing or empty, or with more than 40 lines. It also refuses a park with no
  "What follows this park" line that `fleet-canonicals follow` can read (the hub's command that acts on a park). A checkpoint needs no such line.
- `register-lint` refuses an active entry with no real "done when", and a closed one with no real proof, from the date on the register README's line
  `Done when and proof required from: YYYY-MM-DD`. Text that is only `none`, `TBD` or `n/a` is not real.
- `claude-dispatch-hook` refuses a dispatch whose prompt lacks the words "Done when", where the domain's settings turn that on.
  It does not see the prompts that a Workflow script starts, or a later message to a running subagent.
- `fleet-readout` shows each seat's "Next step", for a handoff that has every part.
