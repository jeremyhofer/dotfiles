# The register's old form

This page holds the first part of the standard for a register in the old form: one file for each entry,
`docs/register/ABC-0012-<slug>.md`. It is for a register that has not moved to the new form, whose
standard is `SKILL.md`. Here are the definitions and the scope, then sections 0, 1, 3, 4, 7, 12 and 13:
the README's authority, the layout, the nine statuses, the entry body, the initiative folder, the README
template and how the standard changes. Sections 2, 6, 8, 10 and 11 are on `references/old-form-filing.md`,
and sections 5 and 9 on `references/old-form-closing.md`.

A **register** is a repository's numbered list of tracked work: one markdown file per **entry**,
under `docs/register/`, each entry an **initiative** (a piece of work with a beginning, an end, and a
state worth seeing). An entry's **id** is a prefix and a number, `ABC-0012`. This skill is the
standard a register's README is written from.

**Scope: register entries only.** The documents an initiative produces (decision records, specs,
plans, runbooks) are skill `project-documentation`'s subject, including the initiative's folder.

**A register in the new form.** Where `docs/register/` holds a folder for each entry
(`ABC-0012/state.md`), the old form's pages do not apply: open `~/.claude/skills/register-standard/SKILL.md`,
which holds the standard there. To move a register to that form, open `references/clean-start.md`.
This page and the two beside it, `references/old-form-filing.md` and `references/old-form-closing.md`,
are the form of a register that hasn't moved.

**Friction.** Open `~/.claude/skills/register-standard/references/friction.md` when you record friction
or work on a register's Friction entry.

**A private layer, if this machine has one.** If `~/.dotlocal/skills/register-standard.md` exists,
read it now. It names this machine's registers, their prefixes, and who files in each; where it
differs from the old form's pages, it wins.

## 0. The README governs, not this file

**Every register states its complete contract in its own `docs/register/README.md`, and cites
nothing outside the repository.** A reader of that repository may not be able to open this skill or
any other repository, so a pointer outward does not resolve; some repositories also run a commit
guard that refuses such pointers outright.

- **This skill is upstream**: the text a README is written from, and where a change to the
  standard is made first (§13).
- **The README governs entries in its repository.** Where the two disagree, the README wins there,
  and the disagreement is reported to whoever maintains the standard.

Nothing diffs the copies. Treat the README you are editing as the authority for its repository.

**When copying from the old form's pages, substitute the repository's own prefix** for `<PREFIX>` and `ABC`.

## 1. Layout

```
docs/register/
  README.md                  the contract, complete
  <PREFIX>-0009-slug.md      open entries
  closed/
    <PREFIX>-0001-slug.md    done and dropped entries
```

- **`docs/register/` in every repository**, one spelling, so every tool and reader looks in one
  place. A register found elsewhere has not migrated yet; that is drift, not a variant.
- **One register per repository.** Two programs in one repository share `docs/register/`,
  distinguished by prefix; one README, one `closed/`.
- **Closed entries move, never delete, and an id is never reused**, so a citation written a year
  ago still resolves.

### The finished-entry directory is `closed/`, never `archive/`

1. `closed/` names a status set that exists (`done`, `dropped`), not an action.
2. **Build tooling commonly skips any path containing `archive/`**, because an archived tree is
   frozen. A closed entry must keep being checked, so under `archive/` it silently drops out of
   every gate that skips the word, and the gates stay green while covering less.

`archive/` stays correct for frozen document trees (`docs/archive/`); the two words differ on
purpose. **Renaming the directory is not a rename alone:** any tool that enumerates, counts or
generates from it changes in the same commit, or it reports zero closed entries, which looks like
health. Grep the repository's scripts and configuration for the old word before committing.

### A limitations register folds in as `held` entries

A file of accepted gaps, each with an observable event that would revive it, is a list of things
deliberately deferred. That is status `held` with a `gate:` (the revive event), inside the one
register, not a second register.

- **`gate:` and the closure condition are different facts.** The gate is what would revive the item;
  the closure condition admits a second ending: *the limitation is resolved, or its acceptance is
  recorded as permanent*. Write that second arm as you fold, or record per entry why it is absent.
  Text where the two coincide is usually a narrowly written gate, not proof they are one field.
- **A limitation with no revive event, or one that can never fire, has no end.** It is not `held`;
  it belongs in a revisit list (things to look at, not to do). Report it rather than forcing a status.

## 3. The nine statuses

| Status | Means | Lives in |
| --- | --- | --- |
| `idea` | raised, not thought through; the only status exempt from a closure condition | `docs/register/` |
| `scoped` | understood, not committed to; also "written up, awaiting a decision" | `docs/register/` |
| `ready` | scoped and unblocked, next up | `docs/register/` |
| `active` | in flight | `docs/register/` |
| `blocked` | cannot proceed; `gate:` says what must clear | `docs/register/` |
| `held` | deliberately deferred; `gate:` says what would revive it | `docs/register/` |
| `standing` | accepted work with no end by design (§5, `references/old-form-closing.md`) | `docs/register/` |
| `done` | closure condition met; Resolution cites the evidence | `closed/` |
| `dropped` | deliberately abandoned; Resolution says why | `closed/` |

- **Status is categorical; progress is counted** by the task checklist. A `nearly-done` status ends
  up meaning whatever its last writer felt.
- **When the only thing pending is a person's decision, use `scoped`**, not `blocked` or `held`:
  both demand a `gate:` and would assert an outside dependency.

## 4. The entry body

```markdown
# <PREFIX>-0009 — Title

## Next action
One paragraph, edited in place, for a reader who knows nothing about this entry.

## Body

### Done when
The closure condition (§5, `references/old-form-closing.md`). Older entries call this section "Definition of done"; both names are read.

### Tasks
- [x] a unit of work, done
- [ ] a unit of work, outstanding

### Resolution
Empty until close. At close, a line that starts `**Proof:**`: what was run or opened, and what happened.

## History
Append-only, newest last. One dated entry per material change.

### 2026-01-20 — what changed
```

- **`## Next action` is edited in place.** An open entry must have one; one with nothing to do
  next is finished or abandoned, and should say so.
- **`### Tasks` makes progress counted, not asserted**: N of M, no weights, no estimates, so it
  cannot rot. Its history in version control is a burndown for free.
- **`### Resolution` is required to close and cites evidence**: a commit, a record, an artifact.
  Closing is a claim, and a claim needs a referent. A `done` closure carries its
  proof on a line that starts `**Proof:**` (§5, "Closing", `references/old-form-closing.md`).
- **The first History entry records the search made before filing**:
  `**Searched:** <ids checked>; none covers this because <reason>.` (§6, `references/old-form-filing.md`).
- **Durable narrative belongs in a decision record, spec or runbook**; the entry cites it.
- **A filename begins with its id**, so a rename cannot orphan it from its citations. Truncate the
  slug at a word boundary.

## 7. The initiative folder

An initiative with documents of its own gets one folder, `docs/initiatives/<ID>-<slug>/`, created
with its first document and named once in the entry's `artifacts:` as
`folder:docs/initiatives/<ID>-<slug>/`. The id in the folder name and the `folder:` pointer link the
two in both directions, so neither can drift from the other unnoticed.

- **At `done` or `dropped` the folder moves to `docs/archive/initiatives/`** and the `folder:`
  pointer is rewritten to the new path, in the same commit that closes the entry.
- **A recurring cycle that produces its own documents (a yearly plan) is a new initiative each
  time**, so each cycle closes. A recurring review that is an obligation rather than a deliverable
  is one `standing` entry (§5, `references/old-form-closing.md`).
- What goes inside the folder, its README, and the full close sequence: skill
  `project-documentation`.

## 12. The README template

Copy into `docs/register/README.md`, substitute the prefix and domain, and fill every section.

```markdown
# The <PREFIX> register

Tracked work for <domain>. One file per entry; closed entries move to `closed/`, never deleted.

This file is the complete contract for entries in this repository. It cites no document outside
the repository, deliberately.

## What earns an entry
## The id, and where it may appear
## The shape of an entry            (frontmatter table, artifacts incl. folder:, body sections)
## Status vocabulary                (all nine, and which live in closed/)
## The closure condition            (the recoverability rule and the three sentinels)
## Initiative folders               (folder:, archiving at close)
## Relations                        (the six keys, which entry holds each, never both ends)
## Filing and closing               (the Searched: line, the Proof: line,
                                     and the line
                                     `Done when and proof required from: YYYY-MM-DD`)
## What is not built, and why       (what does not enforce these rules)
## Referring to things outside this repository
```

**"What is not built" is required**: a reader assumes a gate exists unless told otherwise.

## 13. Changing the standard

- **Operative text** (wording, a recorded trap, a clarification that decides nothing): change it
  here first, then in every register's README in the same sitting.
- **A decision** (a new status, a directory name, who may file): record it in the owning
  repository's decision log, decided by the human who decides, before changing it here; otherwise
  the registers run ahead of the record that governs them.

Nothing diffs this skill against the READMEs, so a change reaches a repository only by hand.
