# The clean start: moving a register to the new form

A register moves to the new form (`new-form.md`, beside this page) once, by a clean start. Its seat
doesn't convert the old entries one by one. It writes the few entries the project needs, and places
the old work in them. The human reads the draft in one sitting.

## The steps

1. Each project's seat does this for its own register, one project after another, in the order the
   program sets.
2. The seat starts from the project's goals and from what the human has said they want. From those it
   writes the few entries that the project needs, each with its goals, its parts and "done when". It
   doesn't convert the old entries one by one.
3. Then it goes through everything open in the old register, tasks included. Each item becomes a part
   or a task of a new entry, or is left out with a reason. A small old entry usually becomes a part of
   a bigger new one.
4. New entries get new numbers, which go on from the last old one. An old number is never used again.
5. The seat drafts the order: Now, Next and Later. Smaller work goes ahead of bigger work, unless the
   human's words say otherwise. Work that repeats is kept, outside the order.
6. The human sees the draft in one sitting, and corrects it. It shows them:
   - the new entries in their three groups, one line each;
   - what is left out, grouped by reason, with a count for each group;
   - by name, everything left out that is half-done, on hold or has a date;
   - for each entry in Now, its goals and "done when", which they agree to.
7. Then the seat makes the change in one commit. It sets a Git tag first, and places anything that was
   added to the old register since the draft.
   - The old register becomes an archive, `docs/register/old/`, with open and closed entries
     together. Nothing in them is rewritten but the links that the move breaks.
   - `docs/initiatives/` stays where it is, and nothing new goes into it. A new entry links to the
     documents there that it still needs.
8. `docs/register/old/MAP.md` has a line for each old entry that was open. It gives the new numbers
   that the work went to, or says that it was left out, and why. An open task that went somewhere else
   than its entry did, or was left out alone, has its own line. `register show <old id>` prints these
   lines with the old entry.
9. One word from the human brings back anything that was left out. It gets a new number, and the map
   gives it.
10. At most two entries in each register are active at the start: the first two in Now.

## The draft's form

Write the draft as one markdown file, and check it with `register-lint --draft <file>` before the
human sees it. The check reads two things, and the rest of the draft is free.

- **The order.** A heading `## Order`, with `### Now`, `### Next` and `### Later` under it. Each line
  is `- <id>: <title>`. A standing entry isn't in the order.
- **Each entry in the order**, under its own heading `## <id>: <title>`, with the labels `state.md`
  uses (`new-form.md`, "The shape the check reads"). Each part follows as `### <id>.<n>: <name>`, with
  `- **Status:**`, `- **Done when:**` and its task lines straight after them. When the change is
  made, each part becomes its `part-<n>.md`, with the tasks under `## Tasks`.
- **A task taken from the old register** ends with where it came from: `From <old id>, task <n>.`,
  or `From <old id>, whole.` The map is written from these.
- **A standing entry** isn't in the order. If it has a section, the check reads it as a standing
  entry: goals and a status, and no "done when" or parts.

The check refuses an entry in the order with no section, an entry with no goals, an entry or part with
no "done when", a status outside the seven, an entry with no part, and a current or next part with no
task. A standing entry is exempt from the "done when" and the parts. An empty group may be left out of
the draft's order. Write goals for every entry, not only those in Now: the human agrees to the others' goals later,
before work on them starts, and the entry's `Agreed:` line says so until then.

A short draft that passes:

```markdown
## Order

### Now

- ABC-0040: Tidy the project's documents

### Later

- ABC-0041: Move the build to the new runner

## ABC-0040: Tidy the project's documents

- **What:** every document says what is true now, and every link in them resolves.
- **Wanted:** *"get the docs current"* (the human, 2026-12-17). Worth one week to them.
- **Goals:** the document checks report nothing.
- **Non-goals:** no new documents.
- **Agreed:** not yet; the human agrees in the sitting, and nothing is built before.
- **Status:** active
- **Done when:** the document and context checks pass on the main branch, pushed to the forge.

### ABC-0040.1: Fix the broken links

- **Status:** active
- **Done when:** the link check reports nothing.
- [ ] ABC-0040.1.1 Fix the links the check reports today. From ABC-0007, task 3.

### ABC-0040.2: Correct what is out of date

- **Status:** queued
- **Done when:** no reference page contradicts a decision record.
- [ ] ABC-0040.2.1 Read each reference page against the decision records.

## ABC-0041: Move the build to the new runner

- **What:** the build runs on the new runner, and the old one is switched off.
- **Wanted:** the human hasn't spoken about it yet.
- **Goals:** one runner for every check.
- **Non-goals:** no new checks.
- **Agreed:** not yet; before work on it starts.
- **Status:** queued
- **Done when:** every check runs on the new runner, and the old runner is off.

### ABC-0041.1: Build on the new runner

- **Status:** queued
- **Done when:** the main branch builds on the new runner.
- [ ] ABC-0041.1.1 Build the main branch on the new runner. From ABC-0009, whole.

### ABC-0041.2: Switch the old runner off

- **Status:** queued
- **Done when:** the old runner is off on the build machine.
- [ ] ABC-0041.2.1 Switch the old runner off once every check has passed on the new one.
```
