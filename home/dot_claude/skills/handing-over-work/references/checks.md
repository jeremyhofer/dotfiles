# Automated checks: adding one, and what the tools check

Skill `handing-over-work` points here.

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

A tool sees that a part is there, and not that it is true. The one named session that checks each thing (the skill's "One check for each thing") judges that.

- `fleet-canonicals stage` refuses a handoff with a part missing or empty, or with more than 40 lines. It also refuses a park with no
  "What follows this park" line that `fleet-canonicals follow` can read (the hub's command that acts on a park). A checkpoint needs no such line.
- `register-lint` refuses an active entry with no real "done when", and a closed one with no real proof, from the date on the register README's line
  `Done when and proof required from: YYYY-MM-DD`. Text that is only `none`, `TBD` or `n/a` is not real.
- `claude-dispatch-hook` refuses a dispatch whose prompt lacks the words "Done when", where the domain's settings turn that on.
  Where that is on, it also refuses an order to a `critic` with no line that starts "Options:", followed by "open" or "settled by". A line in a code block doesn't count.
  With "open", it asks for both lists: a line that starts "Read first" and one that starts "Then open". It doesn't read what stands under them.
  "settled by" passes on anything that looks like a record or a file name, so the `critic` opens it.
  It refuses an order to a `critic` with no line that starts "Reaches:", or with only a placeholder or nothing after it on that line.
  One refusal names every fault.
  It does not see the prompts that a Workflow script starts, or a later message to a running subagent.
- `fleet-readout` shows each seat's "Next step", for a handoff that has every part.
