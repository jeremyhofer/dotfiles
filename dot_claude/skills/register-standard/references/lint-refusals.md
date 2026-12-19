# What register-lint refuses in the new form

Read this when `register-lint` refuses a commit or a clean-start draft, or before you write a check
against it. The shape it reads is in `new-form.md` ("The shape the check reads"). Each refusal is
printed as `[kind] place: message`.

## An entry, its parts and tasks

- `heading-id`: the first line of `state.md` is not `# <id>: <name>`, or of `part-<n>.md` is not
  `# <id>.<n>: <name>`. The id is the folder's, and the number is the file's.
- `no-goals`: no `Goals:` line with text. Write them even when not yet agreed.
- `bad-status`: no `Status:` line, or a first word outside the seven (a part is never `standing`).
- `no-done-when`: an entry that is not `standing`, or a part, has no `Done when:` line with text.
- `no-parts`: an entry that is not `standing` has no `part-<n>.md`.
- `part-number`: the part numbers are not 1..n with no gap.
- `part-tasks`: a part has more than 20 open tasks (`- [ ]`). The standard's aim is about 15; the
  check refuses only above 20.
- `task-id`: a task carries no id, an id of another part or entry, or an id used twice in its part.
- `part-done-open-task`: a part is `done` while a task in it is open.
- `entry-closed-open-part`: an entry is `done` or `dropped` while a part is neither.
- `no-tasks`: the current or the next part has no task line.
- `state-long`: an open entry's `state.md` has more than 25 lines that are not blank. The
  standard's aim is about 15. Under `--draft`, an entry's section counts, with its heading.
- `no-proof`: a `done` or `dropped` entry's `state.md` has no line starting `**Proof:**` (or
  `- **Proof:**`) with a markdown link to a file under the entry's own `history/`, or the linked
  file is missing. Only an entry folder is checked for it, not a draft.
- `part-number`, also: a file `part-*.md` not named `part-<n>.md` with no leading zero, such as
  `part-01.md`. It is not read as a part.

A line inside a fenced code block is not a task, and is not counted. A `standing` entry has goals and
a status, and no `Done when:` and no parts. Its `Status:` line says how often it is looked at.

## The register

- `intent-missing`: no `INTENT.md`.
- `intent-absent`: an open entry that is not `standing` has no line under Now, Next or Later.
- `intent-unknown`: a line names an entry the register lacks, or a closed one.
- `intent-standing`: a line names a `standing` entry.
- `intent-missing`, also: `INTENT.md` lacks `## Now`, `## Next` or `## Later`.
- `intent-twice`: an entry has two lines under Now, Next and Later.
- `map-missing`: an entry of the archive `old/` with an open status has no line in `old/MAP.md`.
  A line covers it when it names the id whole, as `register show` reads the map: `ABC-0007` is not
  `ABC-00071`. The status is the entry's own frontmatter's (a folder's `Status:`), in `old/` or
  `old/closed/`; one with none is skipped.
  An archive entry is a file `<id>-<slug>.md`, or one with an `id:` line, directly in either
  folder. So is an entry folder, with its `state.md`, directly in `old/`. No other name there is
  an id.
- `id-reused`: an entry has the id of one in the archive `old/`.
- `id-integrity`: the entries and the archive carry more than one prefix.
- `active-limit`: a seat has more active entries than its limit. The limit is the fleet record's
  `canonicalActiveLimit` for that seat, two where it has none; with no record it is two for the
  register as a whole, and the check says so. An entry counts for each seat named as a whole word on
  its `Status:` line, else for the register's own seat; with no own seat it counts for none. A record
  that cannot be read fails the check.

A builder seat is found by its `canonicalRegister`, and a git worktree of the repository counts as
the main checkout.

## A clean-start draft

`--draft` applies the entry, part and task rules above except `heading-id`, `task-id`,
`part-done-open-task` and `entry-closed-open-part`, and adds:

- `no-order`: no `- <id>: <title>` line under `## Order`.
- `no-section`: an id in the order has no `## <id>: <title>` section.
- `draft-from`: a task whose last sentence is a `From <old id>` ending that is not `From <old id>,
  task <n>.` or `From <old id>, whole.`, or whose id has another prefix than the register's. The
  ending may be followed by `Proof: ...` or `Dropped <date>: ...`. `From <id>'s notes` inside a
  sentence is not an ending.
- `order-no-id`: a list line under Now, Next or Later names no id, such as work that has none
  yet. A line indented under another is a note on it, and is not read.
- `draft-heading`: a part heading outside its entry's section or with another entry's id, a part
  number given twice in a section, or an entry given two sections. The lines under it are not read.
