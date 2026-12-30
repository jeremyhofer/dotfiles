# The clean start: moving a register to the new form

A register moves to the new form (`SKILL.md`, which holds its standard) once, by a clean start. Its seat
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
7. Then the seat makes the change in one commit. First it places anything that was added to the old
   register since the draft. It sets the Git tag `register-old-form` at that commit, and pushes it to
   each remote. `register clean-start --draft <file>` makes the change, and the seat commits it.
   - The script refuses unless the tag is at `HEAD`, no tracked file is changed, and the draft passes
     `register-lint --draft`. It refuses in nine cases, and the help text of `register` lists them.
     It never overwrites a file at a path it writes.
   - It lists each line that still names a moved file's old path. The seat corrects each by hand.
     It lists four shapes under the register folder, and no other:
     - a name that starts with a moved entry's id: cut short (`ID-...md`), a glob (`ID*.md`) or a
       bare id;
     - a moved folder: `closed/`, or a folder under it;
     - a glob in the register folder or a moved one, such as `docs/register/*.md`. Its last part
       starts with `*` or with this register's prefix, and ends `.md`;
     - in a register file that stays, each of these written from its own folder. A glob counts
       there only when it starts with an id's prefix, such as `ABC-*.md`.
   - The list is not complete. The seat reads its own dry run. After the move, it searches its
     register's files for the register folder's name.
   - These limits are known, and each changes only what the run lists:
     - It lists a glob under any folder with the register folder's name, such as
       `src/register/*.md`, and a name past `.md`, such as `docs/register/*.md.bak`.
     - In a register file in a subfolder of the register, it reads `ABC-*.md` as if written in the
       register folder, and misses `../ABC-*.md`.
     - It misses `./ABC-*.md`, `closed/ABC-*.md`, and `ABC*.md` with no hyphen after the prefix.
     - It misses a glob of this register whose last part starts another way, such as
       `docs/register/M*.md`.
   - Two limits of the ignore stop are known. With an ignore file that has CRLF line ends, the
     stop's message may show a changed rule. A path that is not UTF-8 stops the run with a
     decoding error.
   - In a register file that stays, the run lists each line that holds the word `closed` or a moved
     id, prose too. Each needs a look, and most need no change.
   - `--dry-run` prints the change, and what the real run would refuse, and writes nothing.
     `--dry-run --write` also renders the tree, unstaged, and is run in a scratch clone only.
   - It stages each path it moves, writes or corrects, by name. It sets no tag and makes no commit.
   - A `.doc-lint` `frozen:` entry is a plain path prefix. A frozen file that stays is left as
     it is. A frozen file that the move moves has the markdown links the move breaks corrected.
     The run also rewrites some text that is no link, listed below.
   - A `frozen:` value that holds a `*` stops every run, a `--dry-run` too, before anything is
     written. `doc-lint` reads such a value as a pattern, and this script can't yet. The seat
     puts plain prefixes that cover the same files in its place, commits that, and sets the
     tag again.
   - A link whose text wraps a line is read as any other, within its paragraph.
   - Text in a code span or an HTML comment is no link. A fenced or indented code block is left as
     written. The run breaks both rules in the cases listed below.
   - The run doesn't read these shapes as links. It doesn't correct them, and a broken one may go
     unprinted:
     - a label that holds brackets or an escaped `\]`;
     - the outer target of a linked image;
     - a definition whose target is on the next line;
     - a link between two code spans that each wrap a line;
     - an `<a href="...">`;
     - a `<...>` target that holds a space;
     - a definition in a quote, or one in a list item that is indented four spaces;
     - a target with a space before the closing bracket;
     - a link on a line with an escaped or stray backtick before it and another after it;
     - a link that leads out of the repository.
   - A bare path in a link's label is not corrected.
   - The run rewrites these, though they are no link:
     - a definition-shaped line inside a code span that wraps;
     - an indented code block right after a definition or a table;
     - `\[e](x.md)`, and a link inside `<pre>` or `<div>`.
   - It prints a link to `sub/f(1).md` or `x.md?x=1` as already broken when it works. It doesn't
     correct it, so the move breaks it.
   - A line that is a long run of `[` takes time that grows with the square of its length.
   - These lists of limits aren't complete. The seat reads the move's diff before it commits.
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
10. At most two entries for each seat are active at the start, or the number the fleet record's
    `canonicalActiveLimit` gives that seat: the first ones in Now that are the seat's.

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
  or `From <old id>, whole.`
- **The map** is read from the draft's mapping section, where the draft has one: a heading that
  starts `## Mapping`, over a table of three columns. They are the old item (`<old id>` or
  `<old id> task <n>`), where it goes, and a note. A task row's note quotes the task's first words,
  as `starts "..."`. The real run refuses a row with no quote, a row past the open tasks, and a
  quote that doesn't match. Where the draft has no such section, the map is read from the
  `From` endings. A From ending names no words, so the script reports each such row for the seat to
  check by hand.
- **A standing entry** isn't in the order. If it has a section, the check reads it as a standing
  entry: goals and a status, and no "done when" or parts.

The draft's refusals are on page `lint-refusals.md`; read it when the check refuses a draft. A standing
entry is exempt from the "done when" and the parts. An empty group may be left out of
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
