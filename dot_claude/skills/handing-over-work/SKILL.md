---
name: handing-over-work
description: Use when writing or reading an order, a plan, a report, a review or a handoff — dispatching a subagent, giving another session work, reporting what was done, reviewing someone's work, parking — and when deciding where something belongs (chat, the register entry, a committed file, a decision record) or whether work has to be checked again and by whom. Also fires when a tool refuses a text for a missing part ("no Done when", "the handoff has no part", "no proof"), and on "what format", "definition of done", "proof", "who checks this", "does this need a review". Covers the five forms with their parts, the four places, and the rule that each thing is checked once.
---

# Handing over work: forms, places and checks

This page is the one home of these rules. Another skill, agent or tool points here and does not repeat them. The names of the
parts are in `~/.config/handing-over-work/forms.json`, which the tools read.

## The five forms

Work passes between sessions in five forms. Each has these parts, as headings, in this order.

- **Order**, to a session or a subagent: Why, Done when, Limits, Entry.
- **Plan**: Why, Done when, Left out, Steps.
- **Report**: Result, Proof, Decisions made, Put off. The answer to a question needs only the first two.
- **Review**: Verdict, Faults.
- **Handoff**: What follows, Read first, Next step, Not written elsewhere.

A part means the same in every form.

- **Why**: what the work is for, with the human's own words if they spoke about it.
- **Done when**: what will be true at the end, so that someone can check it. Name each project and machine it must reach.
- **Limits**: what the work may change, and what it must leave alone.
- **Entry**: the id of the register entry the work belongs to.
- **Left out**: what the plan won't do.
- **Steps**: in order, with who does each.
- **Result**: what is true now, for each "done when".
- **Proof**: what you ran or opened, and what happened.
- **Decisions made**: each choice that the order didn't settle, and why.
- **Put off**: each thing left for later, why, and when it will be done.
- **Verdict**: "done", "not done" or "can't tell" for each "done when", and what you saw.
- **Faults**: the worst first, each with its place, what goes wrong, and how sure you are.
- **What follows**: open it with `**What follows this park: (1) refresh now.**`. (1) is refresh now, (2) stop until a named time or event, (3) stop. A seat the human is working with writes `held: the human is working live with this seat` on that line. Skill `parking-and-handoff` has the rest.
- **Read first**: the register entries to open, by id. With no register, the one committed file that holds the state.
- **Next step**: the next thing to do in each of those entries.
- **Not written elsewhere**: what no entry holds, such as a step the human is in the middle of.

If a part has nothing in it, write "none", so that the reader knows it wasn't forgotten. In an order to a subagent, plain text that
starts each part with its name is enough.

A handoff is one page, 40 lines at most. Small work needs no plan. The plan of a big piece of work points to the goals in the
entry, and doesn't copy them.

## The four places

What you write goes in one of four places.

- **Chat only**: what nobody needs later.
- **The work's register entry**: the plan, the state and the proof. If you keep no register, your report carries the proof, and the
  session that gets it writes it in the entry.
- **A file committed in the project**: anything longer than about a page. The message gives its path and the result in one line.
- **A decision record**: what later work has to follow.

A message between sessions never holds the only copy of anything that is needed later.

## One check for each thing

Each thing is checked once, by one named session, which writes down the proof. Then nobody has to check it again.

- Whoever builds it tests it, sees it working, and writes the proof.
- Whoever ordered it reads the proof, and confirms that the result is what was asked for. They don't run the tests again.
- The coordinating session, where there is one, checks that the result of a big piece of work meets the human's goals.
- The human never has to check work for correctness.

Check again only when the proof is missing, when something has changed since, or when the result looks wrong.

A fresh subagent that didn't do the work reads three things, and nothing else: a major design, a change that affects other
projects, and the end of a big piece of work. Give it the order and the work, and not your opinion of it. Fix what it finds, or
write down why not. Look yourself at each "can't tell". If a fix changed what was decided or how the thing works, it reads that
part once more. Then stop. If that read finds another such fault, the work isn't ready. Say so in your report.

The cost is known and accepted: a small mistake will sometimes get through.

## What the tools check

A tool sees that a part is there, and not that it is true. The one named check judges that.

- `fleet-canonicals stage` refuses a handoff with a part missing or empty, or with more than 40 lines. It also refuses a park with no
  "What follows this park" line that `follow` can read. A checkpoint needs no such line.
- `register-lint` refuses an active entry with no real "done when", and a closed one with no real proof, from the date that the
  register's README sets. Text that is only `none`, `TBD` or `n/a` is not real.
- `claude-dispatch-hook` refuses a dispatch whose prompt lacks the words "Done when", where the domain's settings turn that on.
  It does not see the prompts that a Workflow script starts, or a later message to a running subagent.
- `fleet-readout` shows each seat's "Next step", for a handoff that has every part.
