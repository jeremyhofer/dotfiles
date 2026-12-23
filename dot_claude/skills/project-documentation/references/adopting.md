# Adopting this in an existing notes repository

This page holds the whole section "Adopting this in an existing notes repository", steps 0 to 5 and what to leave for later, moved from SKILL.md without rewording. Sections of SKILL.md named in the text ("Where a new document goes", "A decision record", "Which type is it?") stay on SKILL.md; other names are pages beside this one.

## Adopting this in an existing notes repository

For a repository of notes and working documents (several pieces of work in flight, some standing
areas, material sorted however it grew) moving to this layout. Everything here runs offline with
the tools this skill names. Work on a clean tree, and commit at each step so any one can be reverted.

**0. Check the tools and read the repository.** `command -v register register-lint context-lint
doc-lint` prints four paths. Read the repository's own context file and README first; they may
already declare things this procedure would otherwise guess at.

**1. Inventory, before moving anything.** List what exists: `git ls-files | cut -d/ -f1 | sort |
uniq -c` for the top level, then each directory's contents. Put every directory and loose document
in one class:

| Class | Test | Goes to |
| --- | --- | --- |
| initiative | live work that will finish (a refactor, a ticket-tracker cleanup, one review cycle) | `docs/initiatives/<ID>-<slug>/` (step 4) |
| subject | a standing area with no end (a team, a system you own, career notes) | `docs/<subject>/` (step 3) |
| sensitive subject | material that must not be in this repository's history | a vault (step 3) |
| repository-wide | shared by several, or about the whole repository (org chart, architecture) | `docs/<type>/` |
| finished | work that ended before adoption | `docs/archive/`, not sorted further |
| not a document | tool configuration, data a tool owns | stays where it is |
| unsettled | purpose unclear | stays where it is, listed for the owner |

**Show the inventory to the repository's owner and take their corrections before step 2.** Which
work is live, which is finished, and what is sensitive are theirs to say, and every move after this
rewrites paths.

**2. Build the frame.** In one commit:
- `AGENTS.md` with a `## Layout` section, and `CLAUDE.md` importing it (skill
  `project-context-file`).
- `docs/README.md`, one line per entry under `docs/`.
- `docs/register/README.md` from the template in skill `register-standard` (`references/old-form.md`, section 12), with a prefix: short,
  uppercase, and unused here (`git grep -nE '\bABC-[0-9]'` finds nothing).
- `.doc-lint` with `spec-dirs: docs/specs/ docs/plans/ docs/initiatives/*/specs/
  docs/initiatives/*/plans/`.
- Any top-level `adr/`, `specs/`, `plans/`, `runbooks/`, `research/`, `reference/` or `archive/`
  moved under `docs/` with `git mv`.

**3. Subjects.** For each: `git mv` its material into `docs/<subject>/` (typed subdirectories if it
holds more than one type), write its `README.md`, add a `docs/<subject>/` line to `## Layout` and a
line to `docs/README.md`.
For a sensitive subject, make a vault instead: `git init` a directory outside this repository's
tree, move the material there with plain `mv`, commit it there, and add one `## Layout` line naming
the subject and the vault's location (not in the `docs/<name>/` form). **If the material was ever
committed here, it is still in this repository's history.** Tell the owner; rewriting history is
their decision and not part of this procedure.

**4. Register entries, then folders, one initiative per commit.** For each initiative the owner
confirmed:
1. Search the register first (`register list --match '<topic>'`), then allocate with
   `register next` and write the entry (skill `register-standard`): status, a closure condition or
   sentinel, a Next action. The first entry is `<PREFIX>-0001` by hand: on an empty register every
   `register` command stops with "holds no entries".
2. `mkdir -p docs/initiatives/<ID>-<slug>/<type>` and `git mv` each document into its type
   subdirectory. **Find which entry owns a document in the entries' bodies as well as their
   `artifacts:` lines.** Many repositories record ownership in prose ("the plan for this is
   `plans/...`") and never list it under `artifacts:`, so a search of `artifacts:` alone files
   those documents under the wrong initiative, or under none. Give an undated spec, plan or research note the date it was first committed:
   `git log --diff-filter=A --follow --format=%as -- <file> | tail -1`.
3. Write the folder's `README.md` (purpose, entry, subjects, every file by type, its decision
   records) and add `folder:docs/initiatives/<ID>-<slug>/` to the entry's `artifacts:`.
4. Rewrite every citation of each moved file so it resolves: `git grep -nF '<old path>'`, and for
   bare file names `git grep -nF '<file name>'`, across documents, configuration and scripts. Then
   confirm with a search of a different shape, `rg -uu -g '!.git' -F '<old path>'`, before calling
   it done: one query's empty result is not proof. **A code comment never cites an initiative
   folder**, even where a document did: the folder's name carries an entry id, which `comment-lint`
   refuses in code, and the folder moves to `docs/archive/initiatives/` at close. Describe the thing in its own terms
   in the comment, and let the folder's `README.md` point at the code instead.
5. Run the lints (step 5) and commit.

**5. Lints, seen red.** Run `context-lint`, `register-lint docs/register` and `doc-lint` until
green, and read `register health`. Then plant one defect per check and watch it fail before relying
on it: delete a folder's `README.md` (`docs-initiative`); rename a folder so it does not start with
an id (`initiative-id`); remove an entry's `folder:` line (`initiative-folder`); add an undated file
under an initiative's `research/` (`docs-dated`). Revert each and watch it pass. Then wire the three
into the repository's pre-commit hook, naming the register path explicitly.

**Leave for later**, and say so in the handover rather than doing it: the `unsettled` material;
sorting finished work into initiatives (it stays in `docs/archive/`); `register health`'s list of
documents named by nothing, worked down over time; history rewrites; entries for standing subjects,
unless the owner asks for them.
