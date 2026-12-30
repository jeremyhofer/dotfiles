# The register's old form: filing and finding

This page holds sections 2, 6, 8, 10 and 11 of the standard for a register in the old form: the
frontmatter and the relations, who may file, the lookups, referring to things outside the repository, and
the query traps. It is for a register that has not moved to the new form, whose standard is `SKILL.md`.
Sections 0, 1, 3, 4, 7, 12 and 13 are on `references/old-form.md`, and sections 5 and 9 on
`references/old-form-closing.md`.

## 2. Frontmatter: the state, and the only part tooling parses

```yaml
---
id: <PREFIX>-0009
title: One line, a noun phrase
status: scoped
gate:                # iff status is blocked or held
cadence:             # iff status is standing
overdue: report      # only on the one standing review entry (§5, `references/old-form-closing.md`)
owner: <who decides>
verified: 2026-01-20 # when someone last confirmed this entry true
closed:              # iff status is done or dropped
artifacts:
  - adr:ADR-0008
  - folder:docs/initiatives/<PREFIX>-0009-slug/
part-of: <PREFIX>-0002   # relations: §2, "Relations"
---
```

| Field | Required | Meaning |
| --- | --- | --- |
| `id` | yes | `<PREFIX>-NNNN`. Never reused, never renumbered. |
| `title` | yes | One line. |
| `status` | yes | One of the nine in §3 (`references/old-form.md`). |
| `gate` | iff `blocked` / `held` | What must happen before it can move. |
| `cadence` | iff `standing` | `weekly`, `fortnightly`, `monthly`, `quarterly`, `biannual` or `annual`. |
| `overdue` | only on `standing` | `report` is its only value: past its cadence, the entry is reported instead of refused (§5, `references/old-form-closing.md`). Only the review entry and the Friction entry carry it. |
| `owner` | yes | Who decides. |
| `verified` | yes | When someone last confirmed the entry true, `YYYY-MM-DD`. |
| `closed` | iff `done` / `dropped` | When it closed. |
| `artifacts` | no | A YAML list of `kind:value` pointers into this repository (below). |
| `part-of`, `blocks`, `duplicates`, `split-from`, `supersedes`, `relates` | no | Relations to other entries, one id or a list (below). |

**Artifacts.** `adr:` takes an id; `spec:`, `plan:`, `runbook:`, `research:` and `repo:` take a
value; `folder:` names the entry's initiative folder, `docs/initiatives/<ID>-<slug>/` (§7, `references/old-form.md`). A value
containing `/` is a path, resolved from the repository root; one that does not resolve is refused,
because a pointer that looks followable and is not is worse than none.

- **Omit a key that does not apply; never write it blank.** Blank and absent would otherwise mean
  the same, and a blank conditional field evades every check asking whether it is set.
- **A conditional field on the wrong status is a lie about why something is stuck**: a `gate:` on
  an `active` entry asserts a dependency that does not exist.
- **`verified` and `closed` are separate on purpose**: when it closed, and when someone last
  confirmed the write-up, are different questions.
- **Quote any value containing `#`**, list item or scalar. Unquoted, YAML reads a comment and the
  value truncates while the file still parses. Quote a value starting with a backtick, `@`, `&`,
  `*`, `!` or a bracket, or holding `: `, for the same reason.

### Relations: stated once, typed, read from both ends

Entries relate constantly: one is part of another, waits on another, repeats another. Written as prose
in a body, a relation is visible from one end only and no tool can follow it. So a relation is a
frontmatter key, **written on one entry only**; the other end is derived by `register show` (§8).

| Key | Written on | Says | The other end reads |
| --- | --- | --- | --- |
| `part-of:` | the child | this is a piece of that initiative | children |
| `blocks:` | the entry that must finish first | that one cannot finish before this | blocked by |
| `duplicates:` | the entry closing `dropped` | this repeats that one, which carries the work | duplicated by |
| `split-from:` | the newer entry | this was separated out of that one | split into |
| `supersedes:` | the newer entry | this replaces that one | superseded by |
| `relates:` | the later-filed entry | the two bear on each other, nothing stronger | relates |

- **One id, or a block list**: `blocks: ABC-0012`, or `blocks:` followed by `  - ABC-0012` lines. Never
  an inline `[a, b]` list, which the lint refuses as invalid YAML.
- **Never write a relation on both ends.** Two copies of one fact disagree the first time only one is
  edited, and the far end is often an entry you should not be editing. The lint refuses it.
- **A `gate:` stays prose.** When the gate is another entry, also write `blocks:` on that entry, so the
  gate shows from both sides; `register health` reports a gate and a relation that disagree.
- **Type a relation when you next edit the entry that should hold it.** Do not convert a register's
  prose mentions in bulk: most sit in closed entries nobody will read again, and `register health
  --mentions` lists what is left for the periodic review (§5, `references/old-form-closing.md`) to work down.
- **Across registers**, a relation names the other entry by its prefixed id, and only in a repository
  whose publish guard accepts another register's ids (§10). `register show` resolves the prefix
  through the machine's repository manifest when there is one; a renamed register declares its old
  prefix beside its new one there, and ids under either are matched by number.

**A migrated entry keeps its old `verified:` date and gains `migrated: <date>`.** Resetting
`verified` to the move date manufactures fresh verification out of a file move and hides real age.

## 6. Who may file

The session that keeps a register adds entries to it without asking. In a repository that no
long-running session keeps, any session may. A finding still needs no entry to be useful: if it is
small enough to finish now, do it. Never add an entry to put off work that is yours to do now.

**Two tests, each able to fail alone:**

1. **Does an entry already cover it?** Search before authoring, every time. Where a related entry
   exists, extend it: two entries for one concern split its history, and neither knows about the
   other.
   `register related <words>` searches every entry, open and closed, by title, body and
   `artifacts:`, most matches first. **Record the search** in the new entry's first History entry:
   `**Searched:** <ids checked>; none covers this because <reason>.` A search nobody can see did not
   visibly happen, and the duplicates this test exists for were each one search away.
2. **Is it an initiative?** A beginning, an end, a state worth seeing. A finding, defect or task is
   content inside one (its checklist or history). If you cannot honestly write a closure condition
   and a task list, it is not an entry. Chores are not entries; a recurring obligation someone must
   keep doing is a `standing` entry (§5, `references/old-form-closing.md`), not a new entry each time.

**Allocate the id with `register next`.** It reads every id numerically, `closed/` included, and
keeps the register's width. A new register's first id is written by hand (`<PREFIX>-0001`, padded
to the width you want kept): with no entries, every `register` command stops with "holds no
entries". Never read the highest id off a listing: a lexical sort puts `99` after `100`, and
sessions have double-allocated that way.

Who may file in a given repository is a rule held by reading; no tool distinguishes one author from
another. The README says who, and says that nothing enforces it.

## 8. Lookups

All take `--root <dir>`, default `docs/register`, so run them from the repository root.

| Question | Command |
| --- | --- |
| What is open, and where is each one's folder? | `register list --open` (`--status active`, `--match <regex>`, `--long` adds gates) |
| Everything about one entry | `register show <ID>`: the entry, its relations from both ends with each other entry's status, then its folder's files by type subdirectory and the decision records its README names |
| Does an entry already cover this? | `register related <words>`: every entry, open and closed, by matches in title, body and `artifacts:` |
| Counts by status | `register stats` |
| What has gone quiet or unclaimed? | `register health`: an `active` entry whose folder has no commit in 30 days, a `standing` entry past its cadence, a document in the repository-wide type folders named by nothing or by one initiative only; and across entries: a body mention with no typed relation (`untyped-mention`, a count; `--mentions` lists them), a `gate:` naming a closed entry (`gate-closed`) or one that does not list it under `blocks:` (`gate-untyped`), an open child of a closed parent (`child-of-closed`), a foreign id that does not resolve (`unresolved-foreign`). Advisory; always exits 0 |
| The next free id | `register next` |
| A browsable table | `register index --write <path>`, on demand; never commit one, since a derived file nobody regenerates is believed while wrong |

## 10. Referring to things outside the repository

- **Never cite another repository's ids or paths in an entry**, with one exception below. A pointer
  the reader cannot open looks like it resolves. Write the reasoning into the entry and cite nothing.
- **The exception: a typed relation in the register that coordinates the others** (the one holding
  the cross-project review, §5, `references/old-form-closing.md`), where the repository's publish guard accepts other registers' ids.
  Relations between projects live there, and a project register relates only among its own entries.
- **If the repository has a publish or leak guard, run it before declaring a migration done.**
  Content written for months without that boundary in mind is exactly what a move drags across it.
  Record a guard refusal inside the entry it affected.
- **Let the guard decide what is publishable**: stage the text and run it. Earlier occurrences are
  evidence about the past, and reading its pattern file can mislead where exemptions apply after
  matching.
- **A bare `ADR-NNNN` is this repository's own decision log.** Where two logs both number from
  0001, open both candidates and let a date or heading settle which is meant.
- **Never write a bare number** (`#36`); write the full id or a qualified form.

## 11. Query traps

- **The README matches itself**: its template lists every status, so `grep 'status: active'`
  returns it. Anchor with `^` and scope to the id pattern, or use `register list`.
- **An unmatched glob is an error in zsh**, so `grep … docs/register/ABC-*.md` fails exactly when
  every entry is closed. Use `grep -r … --include=`.
- **Anything that counts `*.md` in the directory counts the README as an entry**, silently. Exclude
  it by name.
- **Cross-check a completeness claim ("the old id appears nowhere") with a second command of a
  different shape.** A pipeline has been seen returning empty on a pattern plainly present.

A query is tested in the state where it returns nothing, and a count against a number found
another way.
