# The register's new form

This page holds two things that the standard of a register in the new form refers to: the shape the check
reads, and a worked entry. The standard itself, with its 18 numbered lines, is on `SKILL.md`; a line number
on this page is a line of that standard. The clean start, the one-time move to this form, is on the page
`references/clean-start.md`.

## The shape the check reads

`register-lint` reads these files by their labels, so write each as shown. Read page
`lint-refusals.md`, the list of what it refuses, when a commit is refused.

- **`state.md`** starts with `# <id>: <title>`. Then a line for each item of line 3, the goals' item
  split into three, each starting with its label: `- **What:**`, `- **Wanted:**`, `- **Goals:**`, `- **Non-goals:**`,
  `- **Agreed:**`, `- **Status:**`, `- **Parts:**` with one sub-line per part, `- **Where it
  stands:**` and `- **Done when:**`. Goals not yet agreed are still written, and
  `Agreed:` says they are not. A `done` entry adds `- **Proof:**`, linking the history day that
  holds its proof.
- **The status** is the first word of a `Status:` line. The rest is free text, such as
  what line 7 asks of a `blocked` or `held` entry.
- **`part-<n>.md`** starts with `# <id>.<n>: <name>`, then `- **Status:**`, from the seven but
  `standing`, and
  `- **Done when:**`. Its tasks follow under `## Tasks`, one line each: `- [ ]` open, `- [x]` done,
  `- [-]` dropped, then the task's id and what to do. A done task ends with `Proof:` and where the
  proof is: a run, a commit or a history line. A dropped one ends with its date and reason, and a
  moved one with its new id. The current part is the first one `active`, or else
  the first one not `done` or `dropped`; a `held` or `blocked` part is open. The next part is the
  first open one after it. A line inside a fenced code block is not a task.
- **`history/<YYYY-MM-DD>.md`** starts with `# <id>: <date>`. Each line is `- HH:MM what changed`,
  and points to the document with the detail.
- **`INTENT.md`** has `## Now`, `## Next` and `## Later`, each kept when it is empty. Each line is
  `- <id>: <title>`. A closed entry's line is taken out in the commit that closes it.

## A worked entry

An entry part way through its first part. Parts 2 and 3 have files too: part 2, the next part, with
its tasks, and part 3 with only its "done when".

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
