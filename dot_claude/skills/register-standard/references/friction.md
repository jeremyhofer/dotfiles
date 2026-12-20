# The friction standard

Open this when you record friction, work on a Friction entry, or solve a friction line. Path:
`~/.claude/skills/register-standard/references/friction.md`. The register's own README governs its
entries (skill `register-standard`, section 0, on `references/old-form.md`); a register that keeps a Friction entry names this page
in the entry's first line.

**What friction is**

Friction is anything that gets in the way of work that is right. It can be a check, a rule, a limit
on what a session may reach, a tool, an instruction that isn't clear, or the way seats work together. A
check that caught a real mistake did its job, so that isn't friction.

**Recording it**

1. Record friction when any of these is true:
   - The human had to help you past it, or says it got in their way.
   - You skipped a check on their yes.
   - It cost you more than ten minutes.
2. Each register has one entry named "Friction", with a list. In the new form the list is the entry's
   `<new id>/friction.md`, where each line keeps its number. If yours has none, add it. Put one line
   in the list as soon as you can go on with your work. If the repository has no register, or you are a
   subagent, put the line in your report. The seat that gets the report records it.
3. Say what you were doing, what got in the way, and what it cost. Quote the message you saw, without
   anything private. For example: "2026-01-15: the spelling check refused the product name
   `Colour-It` in a heading. The human had to say skip it. The message was 'colour: use color'." <!-- codespell:ignore colour -->
4. If the list already has it, add today's date to that line. Don't add a second line.

**Getting it solved**

5. The seat that looks after the check, rule or tool solves it. If that is another seat, send it your
   line. If you don't know which seat that is, send the line to the director.
6. If it has stopped someone's work, solve it now. If it hasn't, it waits until it happens a second
   time. Then solve it before you start anything new. An urgent order still goes first. In both cases, what
   the fix changes decides who has to agree first:
   - A small fix inside one project: nobody. Go ahead.
   - A bigger fix inside one project: the director, who orders it or leaves it to wait in the human's order.
   - A repair that only puts a shared tool back to what its own help or tests say it does: nobody. Go ahead.
   - Any other fix, of any size, to something that several projects use, such as developer tooling: the human. Send it to
     the director, who takes it to them, at once if it has stopped work. Change nothing before they answer.
7. Find out why the check, rule or limit exists before you change it. Then make the smallest change
   that lets the right work through. It must still stop what it was made to stop. It may be one of
   these:
   - correct what the check looks for, or repair the tool;
   - make the message say what to do instead;
   - allow one more thing, and only that;
   - reword the rule, or remove it if nothing needs stopping any more.
8. The start file says which changes need the human's yes. Giving a session more access is one, and so is
   weakening a security guard. Correcting a guard that still stops all it was made to stop is not,
   but step 6 still applies to it.
9. Tell whoever sent you the line when it is solved. Each seat ticks its own line once it has seen the
   same kind of work go through.
10. If the right answer is to change nothing, write the reason on the line and tick it. It stays
    ticked if it happens again, unless the reason no longer holds.

**When nobody here can change it**

11. Some limits belong to someone else, such as an employer, a vendor or a team. Write the human a short
    request to send to them. Say what was blocked, how often, the smallest change that would fix
    it, and what would still be protected.

**Once a week**

12. The director reads the Friction list in the register of every seat it manages. When several seats
    met the same thing, the director picks one seat to solve it. Then the director tells the human what
    was solved and what waits on them. The director also names anything that has happened twice and is
    still open, and questions each line that was closed with no change.

**The Friction entry's status**

The entry has the status `standing`. A standing entry past its review date fails the commit check, and a
friction list that blocks a commit would be friction itself, so the Friction entry carries `overdue: report`
(section 2 of the skill, on `references/old-form-filing.md`): a late review is reported, and never refuses a commit.
