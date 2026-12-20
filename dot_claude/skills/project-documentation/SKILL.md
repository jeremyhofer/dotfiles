---
name: project-documentation
description: Use when writing, filing, reviewing or moving any document in a project repository's `docs/` tree (a decision record, spec, plan, runbook, research note, reference page or policy), or deciding its type, the initiative or subject it serves, or where it goes. Also fires when `context-lint` reports a `docs-*` finding (`docs-index`, `docs-layout`, `docs-dated`, `docs-retired`, `docs-outside`, `docs-nested`, `docs-initiative`, `docs-subject`) or `register-lint` an `initiative-*` one, on "write an ADR", "where does this doc go", "close this initiative", "declare a subject", "reorganize a notes repo", `docs/initiatives/`, `register show`, `register health`. Covers the `docs/` layout and index, initiatives and subjects (PARA's Projects and Areas), the initiative folder, the close sequence, the lookups, each document type, the decision record's shape and review, a disk-only vault for a sensitive subject, and adopting all of it in an existing notes repository. A register entry is skill `register-standard`.
---

# Project documentation: one layout, and what each document type is for

A document is placed on two axes: **which piece of work or standing area it serves** (an initiative,
a subject, or the repository as a whole), and **what type it is** (spec, runbook, …), which picks the
subdirectory. Both apply to every repository that keeps a `docs/` tree, notes repositories included.

## The layout

```
docs/
  README.md      the index: one line per subdirectory and per loose document
  adr/           decision records, numbered; one log per repository
  register/      tracked work, one file per entry; finished ones in register/closed/
  initiatives/   one folder per open initiative: <ID>-<slug>/, typed subdirectories inside
  <subject>/     one directory per subject, declared in AGENTS.md's `## Layout`, with a README
  specs/         designs for a build in progress         YYYY-MM-DD-slug.md
  plans/         execution plans for a build in progress  YYYY-MM-DD-slug.md
  runbooks/      repeatable procedures, kept current      undated
  research/      investigations, frozen once written      YYYY-MM-DD-slug.md
  reference/     the project's manual: architecture, commands, code style, testing, procedures
  policies/      governing policies           compliance/  compliance dossiers and control maps
  archive/       finished work: archive/specs/, archive/plans/, archive/initiatives/, and other
                 finished documents
```

The type directories directly under `docs/` (`specs/` through `compliance/`) are the
**repository-wide type folders**: they hold what several initiatives or subjects share, or what
concerns the whole repository (an organization chart, an architecture overview, the codebase's
manual).

- **Create a directory only when it has content.**
- **The index is required** wherever `docs/` exists. It names every subdirectory and every document
  loose at `docs/` root, and says what each holds. A loose document is fine once the index names it;
  move it into its type's directory when that is clearly better.
- **A subject directory is declared** on its own line in the context file's `## Layout` as
  `docs/<subject>/`. That declaration is what makes it part of the layout rather than drift.
- **More layout rules**, in `references/layout-rules.md`: every document of a type lives under
  `docs/`; a `docs/` tree below the root only for a publishable package; retired names
  (`docs/claude/`, `docs/agents/`, `superpowers`) stay retired; moving a document means updating
  everything that cites it; what `context-lint` checks (`docs-index`, `docs-layout`, `docs-dated`,
  `docs-retired`, `docs-outside`, `docs-nested`); a live document cites the archive for provenance,
  never for knowledge.

## Initiatives and subjects: where a document belongs

The method is **PARA**, Tiago Forte's (<https://fortelabs.com/blog/para/>), which sorts material by
how actionable it is: *Projects* are short-term efforts with a goal, *Areas* are parts of work or
life needing ongoing attention, *Archives* hold what is no longer active. The categories are PARA's;
the names are this layout's, because the register already calls a piece of work an initiative.

- **An initiative** is PARA's Project: a piece of work with one register entry that closes (skill
  `register-standard`). Its documents live in `docs/initiatives/<ID>-<slug>/`.
- **A subject** is PARA's Area: a standing area with no end (a team's on-call, a tax domain, a
  person's career). Its documents live in `docs/<subject>/`.
- **Archives** are `docs/archive/`; a closed initiative's folder moves there whole.

### Where a new document goes

1. **Does it serve exactly one open initiative?** File it in that initiative's folder, under its
   type. If the work has no register entry, it is not yet an initiative; filing one is a decision
   with its own tests (skill `register-standard`, "Who may file", `references/old-form-filing.md`), so go to step 2.
2. **Does it serve exactly one subject?** File it in `docs/<subject>/`.
3. **Otherwise** (it serves several, or the whole repository) file it in the repository-wide type
   folder.
4. **Then its type** (the table under "Which type is it?") picks the subdirectory and whether the
   name is dated.

**Never inside a folder:** decision records and register entries. A repository keeps one `docs/adr/`
and one `docs/register/`, so every decision and every piece of tracked work has one place to look.
An initiative's README lists the records that belong to it instead.

### Beside this page

- `references/initiatives.md`: you create or close an initiative folder, declare a subject directory
  or a disk-only vault for a sensitive subject, use `register show`/`register health`, or read a
  `docs-initiative`, `docs-subject` or `initiative-*` finding.
- `references/adopting.md`: you move an existing notes repository to this layout.
- `references/document-types.md`: you write a spec, plan, runbook, research note or reference page.
- `references/layout-rules.md`: the rest of the layout rules, and what `context-lint` checks.

## Which type is it?

| It is… | Type | Lifetime |
| --- | --- | --- |
| a decision, and the options it rejected | decision record, `adr/NNNN-slug.md` | immutable once accepted |
| the design for a build | spec | scaffolding: archived when built |
| the steps to execute a build | plan | scaffolding: archived when executed |
| a from-scratch procedure a person follows on a live system | runbook | living, kept current |
| a cited investigation | research note | frozen; a newer note supersedes it |
| how the project works, looked up when needed (architecture, commands, testing, a workflow, what exists and what is switched on) | reference page, `reference/` | living |
| a rule the project is governed by, or its compliance evidence | policy, `policies/` or `compliance/` | living, versioned |
| the state of a piece of work | register entry (skill `register-standard`) | living |

**Status lives only in the register.** Never narrate what is in flight into a context file, a
README, a record or a spec.

**What the system does today is a reference page, not status.** The register holds the state of
*work*; the state of the *system* (which capabilities exist, which are switched on, and for which
data) is how the project works, so it is written as current state in `reference/`, on a page of
its own or in the architecture page. It carries no per-plan status or commit hashes: git and the
closed register entries keep that history. An index of executed plans is not this page, and an
archived document is never its home.

## A decision record

**Shape:** a title that states the decision; a short header (status, date, deciders, tags); then
`## Context`, `## Considered Options`, `## Decision` with numbered `### D1 — …` decisions,
`## Consequences`, `## Pros & Cons of the Options`, `## Judgment`, `## Notes / References`.
Statuses: Proposed, Accepted, Rejected, Deferred, Superseded (by a named record).

**What each section is for.** A record can have the right headings and still be wrong. The rules:
1. **A decision is an imperative.** `### D2` says what the project will do, as an instruction to
   someone who was not there. If its first sentence is a finding ("X turns out to…"), it belongs
   in Context.
2. **Context opens with the problem, in numbers.** What is wrong, and how big.
3. **Evidence lives in Context, worked examples in Notes, and a decision carries neither.**
4. **Name the real category; never coin one.** If nothing existing names what you are governing,
   the scope is probably wrong.
5. **An outside claim carries a resolvable link and a date**, fetched, never recalled. Characterize
   a statistic (its subject, its sample) rather than quoting it bare.
6. **Cite, do not import.** If a claim changes, which file must be edited? If not this one, cite it.
7. **A record that resolves or contradicts an older one amends the older one in the same change.**

**`## Judgment`** names the grounding behind each decision (a document, a measurement, a stated
direction), then every place a decision departs from a recommendation the record itself cites, and
why. "None" is a valid answer when stated plainly.

**Pros and cons per option** are the part worth re-reading: why the rejected options lost.

**Written in the sitting the decision is made**, provisional ones included (status Proposed), not
at an initiative's close: the sessions in between read the record, not the chat. A spec's
Decisions list, a register History entry, a code comment or a commit message points at the record
and is never the decision's only home. A numbered decision log kept as decisions are made (one
file, an entry per decision with its date and status) satisfies this where a project already keeps
one; it is not converted into separate records.

**Immutable once accepted.** Correct it with a dated entry in an `## Amendment log` at the foot (what
was wrong, what is true, why, what changed in the decision), or supersede it with a new record.

**The fresh-eyes review, before it reaches the decider.** Dispatch three reviewers in parallel, each
in a fresh context, not in your own: one checks it against every other record on the subject
(conflicts, material imported, older records it resolves); one checks it for a cold reader (every
reference resolves, every figure re-measured, no coined term); one reads it as a hostile editor
against the seven rules. Fix what they find, raise to the decider what disputes the decision itself,
and record the review in a `## Review` section.

## A spec, plan, runbook, research note, reference page

Details of each are in `references/document-types.md`. In short: a spec carries a status line and a
`## Decisions` list pointing at each decision's home, and is archived when built; a plan is the
execution steps for one build, archived when executed; a runbook is followed by hand on a live
system, so every step is grounded and marked verified or inferred; a research note is dated, cited
and frozen; a reference page is the project's manual in `docs/reference/`.

## Every type

- **Written for a cold reader:** every reference resolves for someone with none of the session's
  context. `doc-lint` catches part of it.
- **No volatile figures** that an edit elsewhere will make false; name the command that measures it.
- **A check is evidence only once it has been seen to fail** on a planted defect, then pass.
- **Cite a commit by its hash where the claim is about an exact state** (what was measured, built, decided or
  fixed). A hash is the one pointer that cannot silently come to mean something else; a path, a date or "the
  current script" drifts. A hash breaks only when history is rewritten, so keep rewrites rare and deliberate
  (prefer forward-only fixes), and when one is done, commit `git filter-repo`'s old-to-new map
  (`.git/filter-repo/commit-map`) beside the repository's documents in the same sitting, so every old citation
  still resolves. Pages that describe current state (reference, architecture) cite no hashes, as above.

## Adopting this in an existing notes repository

Steps 0 to 5 are in `references/adopting.md`. In short: check the tools, take an inventory and show
it to the owner before moving anything, build the frame, move subjects, then one initiative per
commit, then run the lints and see each check fail on a planted defect.
