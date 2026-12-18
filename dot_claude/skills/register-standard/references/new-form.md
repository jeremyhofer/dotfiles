# The register's new form

This page is the standard for a register in the new form: a folder for each entry, and a file for
each part. Here it replaces `SKILL.md`, which keeps the form of a register that hasn't moved. The
clean start, the one-time move to this form, is on the page `clean-start.md` beside this one. The
register's README holds only what is true of it, such as its prefix, and doesn't repeat this page.

"The human" is the person the work is for. A private layer may name them, and name the director, the
seat that coordinates the others (`~/.dotlocal/skills/register-standard.md`). A seat is a
long-running session that keeps one project. A program manager plans its builder seats' work.

## The standard

**What a register is**

A register is the list of work that one repository tracks. A program manager's register also holds the
work of its builder seats, which have none. It is in `docs/register/`. Each piece of work in it is an entry. An entry is the size of an epic or an initiative: big enough to have several parts,
with its own statement of what done means. Anything smaller is a part or a task inside an entry. An entry is open
until it is done or dropped.

**An entry's files**

1. An entry is one folder, named by its id, such as `docs/register/ABC-0012/`. The folder never moves,
   and an id is never used again.
2. Each file in it has one job.
   - `state.md` says where the work stands now. Read it first. Open the others only when your work
     needs them.
   - `part-1.md` is part 1 of the work: its "done when" and its tasks. Each part has its own file.
   - `history/` says what changed and when, in one file for each day.
   - `specs/`, `plans/`, `research/` and `runbooks/` hold the documents.
3. Keep `state.md` to about 15 lines. Write over what is out of date, because the history keeps the
   past. It holds, in this order:
   - what the work is;
   - what the human wants from it: one sentence of theirs, with its date, and how many weeks it is
     worth to them. If they haven't spoken about it yet, say so there;
   - its goals and its non-goals, which are what the work won't do, and the date the human agreed to them.
     Until they have, say so, and build nothing for a new entry unless it is urgent. They agree once to
     these and to what done means. Work outside them goes back to them;
   - its status, and which seats work on it if more than one seat uses the register;
   - its parts, one line each: the number, the name and the status. Finished parts may share a line;
   - where it stands, and the next step;
   - "done when": what will be true at the end. Name every project and every machine the work must reach.
4. Add to the history when something changes. Say what changed, and point to the document that has the
   detail. `register log <id>` writes the date and time for you. A decision goes in a decision record,
   and the history points to it.

**Parts and tasks**

5. An entry has parts, and a part has tasks. They keep the work moving, show how it breaks down, and let a
   new session carry on. They aren't a log of what an agent did.
   - **A part** is a piece of the work that is useful when it is finished, even if the rest waits. Most
     entries have two to six. Each has its own "done when", and a status from line 7.
   - **A task** is one job that one subagent can finish and have checked in one go. Split a bigger one.
     It is one line in its part's file: its number, what to do, and whether it is open, done or dropped.
     Anything longer goes in a plan or a research note, and the line links to it.
   - **What to write down.** Write a task only when a new session would need it to carry on. Don't write
     down the steps you take to do it. Work that you finish in the same sitting needs no new task.
   - **How far ahead.** Write tasks for the current part and the next one. A later part has only its "done
     when", and anything that was put off until then.
   - **Putting something off.** Write it as a task, with the reason and a date. A note in a handoff isn't
     enough.
   - **Ticking a task.** Do it in the same commit as the work, and point to the proof. If the work is in
     another repository, or the proof comes after the commit, tick it in the next commit to the register.
   - **Too many.** At about 15 open tasks, split the part or trim it.
   - **Closing a part.** A part is done when its "done when" is true and no task in it is open. An entry
     can't close while a part is open. When a part closes, go through what is left in the entry, and drop
     what no longer matters.
6. `ABC-0012.2` is part 2 of an entry, and `ABC-0012.2.3` is task 3 of that part. Start a new entry with
   part 1. `register next <id>` gives you the next free number.
   - Use that id wherever you mention the work: in a file, a plan, a handoff or a message. Don't make up
     another label, such as "T8" or "Phase 2".
   - Never change a number or use it again. A task you drop keeps its line, with the reason. A task that
     moves to another part gets a new number there, and its old line is dropped and gives the new number.

**Status**

7. An entry has one of these.
   - `queued`: nobody is working on it now. It may have been started.
   - `active`: a seat is working on it. It stays active from one session to the next.
   - `blocked`: it waits on a person, a seat, another entry, a machine or a date. Say which, since when,
     and what starts it again. If it waits on the human, name the question in `asks`, and say what their answer holds up. When the wait ends, set it to
     `active` if you have room, or to `queued`.
   - `held`: put aside on purpose. Say what would bring it back. When that happens, set it to `queued`.
   - `standing`: it repeats and never ends, such as the list of friction. Say how often it is looked at.
   - `done`: it meets its statement of what done means.
   - `dropped`: closed without being done. Say why. Setting it back to `queued` opens it again.

**What to work on**

8. `docs/register/INTENT.md` holds the human's order, in three groups: Now, Next and Later. Each line is
   one entry. Every open entry is in it, except a standing one. Only the human changes the order, or a seat
   on their word. A new entry goes at the end of Later. When they or the director orders you to work on an
   entry, do that first. The director orders work ahead of the human's order only when it is urgent. The order
   in the file stays as it is.
9. Finish what is started before you start something new. A register has at most two active entries,
   and a blocked one doesn't count. Work to close one of them at a time. The human sets that number. When
   you take another, take the highest one in the file that is yours and isn't blocked or held. Friction may
   go first where line 6 of the friction standard (page `friction.md`) allows it.
10. Inside a part, do the smaller tasks first, unless a bigger one has to come before them.
11. Only the human or the director can call work urgent. When urgent work comes in, or the human changes the
    order, leave the current entry clean. Write in `state.md` where it stopped and what comes next. Set it
    to `queued`. Then start the other work. If the urgent work has no entry and is too big to finish now,
    add one. If the human says it is urgent, put it at the top of Now. Otherwise add it as line 8 says, and
    work on it.
12. When an entry will need more weeks than it was worth to the human, don't cut the work to fit. Write the
    reason in `state.md`, and tell the director, the seat that coordinates the others. Go on working.
    The human then says whether to continue, change it or hold it.

**Adding work**

13. A seat adds entries to its own register without asking. In a repository with no seat, any session
    may. First run `register list --match <word>`, which also finds closed and archived entries. If one fits, add to
    it. If none fits and the work is small enough to finish now, do it. It needs no entry.
14. Don't add an entry to get out of work that is yours to do now. If you do put something off, write it
    as a task, as line 5 says.
15. When you finish a piece of work, question what your subagents put off. Go through it once, and ask why
    it wasn't done now. Have each item done now, keep it as a task with a date, or drop it. List what you put off
    yourself in your report. Whoever gets the report questions it the same way. When you do a procedure by hand for
    the second time, build a tested tool for it, or add that as a task.
16. Not every suggestion is worth doing. Drop one when the human's stated goals show that they don't want
    it. If their goals don't say, ask.

**Closing**

17. Before you set an entry to `done`, go through its "done when", for every project and machine it names.
    Each item in it needs its proof: what was run or opened, and what happened. Write it in the history, and link
    to it from `state.md`. If the proof is
    there and nothing has changed since, don't run it again. If anything is left, the entry stays open. If
    a machine can't be checked yet, the entry is `blocked` until it can. The skill `handing-over-work` says
    when the end of a big piece of work also gets a fresh reader.

**Once a week**

18. For each register it manages, the director tells the human how many entries closed, how many opened, and
    which parts were finished. It gives no count of tasks. The director names each entry and each part that
    was started, isn't blocked, held or standing, and hasn't changed for two weeks. The director also names any work that went ahead of their order, its own orders
    included, and says why. For each register that changed, the director asks them whether Now is still
    right. `fleet-readout` prints all of this but the reasons. No report says how long an entry took.

## How to read five lines

Each answers a question that a cold read of the standard raised. The standard's text stays as it is.

- **Line 11, "the top of Now".** It doesn't break line 8 or line 9. It applies only when the human
  calls the work urgent, so the human is the one who changes the order. The limit of two holds,
  because line 11 sets the current entry to `queued` first.
- **Line 7, `asks`.** `asks` is a tool that holds the questions for the human, each naming its entry.
  Where it isn't installed yet, write the question in the entry's `state.md`.
- **Lines 3 and 12, "weeks it is worth".** It is the human's own estimate. The seat compares it with
  the calendar weeks since the entry first went `active`. It is a check for the seat, not a figure
  in the weekly report of line 18.
- **Line 9, "the highest one in the file".** The first line from the top: Now, then Next, then Later.
- **Line 3, "build nothing for a new entry".** It doesn't conflict with line 10 of the clean start,
  which makes the first two entries in Now active. At the clean start the sitting agrees the goals of
  the entries in Now, so those two have agreed goals when they go active.

## The shape the check reads

`register-lint` reads these files by their labels, so write each label as shown.

- **`state.md`** starts with `# <id>: <title>`. Then a line for each item of line 3, the goals' item
  split into three, each starting with its label: `- **What:**`, `- **Wanted:**`, `- **Goals:**`, `- **Non-goals:**`,
  `- **Agreed:**`, `- **Status:**`, `- **Parts:**` with one sub-line per part, `- **Where it
  stands:**` and `- **Done when:**`. `register-lint` refuses an entry with no goals, none for
  `Done when:`, or a status outside the seven. Goals not yet agreed are still written, and
  `Agreed:` says they are not. A new entry's id comes from `register next`, with no id.
- **The status** is the first word of a `Status:` line. The rest of the line is free: whom a
  `blocked` entry waits on and since when, what would bring a `held` one back, why one was
  `dropped`, how often a `standing` one is looked at.
- **`part-<n>.md`** starts with `# <id>.<n>: <name>`, then `- **Status:**`, from the seven but
  `standing`, and
  `- **Done when:**`. Its tasks follow under `## Tasks`, one line each: `- [ ]` open, `- [x]` done,
  `- [-]` dropped, then the task's id and what to do. A done task ends with `Proof:` and where the
  proof is: a run, a commit or a history line. A dropped one ends with its date and reason, and a
  moved one with its new id. `register-lint` refuses a part with no `Done when:`, and a current or
  next part with no task. The current part is the first one `active`, or else the first one not
  `done` or `dropped`; a `held` or `blocked` part is open. The next part is the first open one
  after it.
- **`history/<YYYY-MM-DD>.md`** starts with `# <id>: <date>`. Each line is `- HH:MM what changed`,
  and points to the document with the detail.
- **`INTENT.md`** has `## Now`, `## Next` and `## Later`, each kept when it is empty. Each line is
  `- <id>: <title>`. A closed entry's line is taken out in the commit that closes it.
- **A `standing` entry** has goals and a status, and no `Done when:` and no parts. Its `Status:`
  line says how often it is looked at. It isn't in `INTENT.md`.

## A worked entry

An entry part way through its first part. Parts 2 and 3 have files too: part 2, the next part, with
its tasks, and part 3 with its "done when" and no tasks yet.

File `docs/register/ABC-0012/state.md`:

```markdown
# ABC-0012: Run the project's checks on the new build runner

- **What:** the build and every check move to the new runner, and the old runner is switched off.
- **Wanted:** *"one runner, not two"* (the human, 2026-12-10). Worth two weeks to them.
- **Goals:** every check runs on the new runner; a full run takes under ten minutes.
- **Non-goals:** no new checks; the deploy step stays as it is.
- **Agreed:** the goals, the non-goals and "done when", by the human on 2026-12-11.
- **Status:** active
- **Parts:**
  - ABC-0012.1 Build on the new runner: active
  - ABC-0012.2 Move the checks: queued
  - ABC-0012.3 Switch the old runner off: queued
- **Where it stands:** the build runs on the new runner; its cache does not yet. Next: ABC-0012.1.2.
- **Done when:** every check of the project's main branch runs on the new runner, and the old
  runner is off on the build machine.
```

File `docs/register/ABC-0012/part-1.md`:

```markdown
# ABC-0012.1: Build on the new runner

- **Status:** active
- **Done when:** the main branch builds on the new runner, with its cache, in under ten minutes.

## Tasks

- [x] ABC-0012.1.1 Build the main branch on the new runner. Proof: run 412 passed.
- [ ] ABC-0012.1.2 Give the runner a cache, as `plans/2026-12-12-runner-cache.md` says.
- [-] ABC-0012.1.3 Pin the runner's image. Dropped 2026-12-13: the image is pinned already.
```

File `docs/register/ABC-0012/history/2026-12-13.md`:

```markdown
# ABC-0012: 2026-12-13

- 10:05 ABC-0012.1.1 done: the main branch builds on the new runner (run 412).
- 15:40 ABC-0012.1.3 dropped: the image is pinned already.
```

Its line in `docs/register/INTENT.md`, under `## Now`:

```markdown
- ABC-0012: Run the project's checks on the new build runner
```
