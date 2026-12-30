# Initiatives and subjects: the folder, the vault, closing, lookups, checks

This page holds the subsections of "Initiatives and subjects" below "Where a new document goes": the initiative folder, a subject directory, a disk-only vault for a sensitive subject, closing an initiative, the lookups table, and the checks, moved from SKILL.md without rewording. Sections of SKILL.md named in the text ("Where a new document goes", "A decision record", "Which type is it?") stay on SKILL.md; other names are pages beside this one.

### The initiative folder

```
docs/initiatives/ABC-0042-billing-refactor/
  README.md
  specs/     2026-03-02-billing-refactor-design.md
  plans/     2026-03-09-billing-refactor.md
  research/  2026-02-20-invoice-volume-baseline.md
  runbooks/  reference/  policies/  compliance/     (only those with content)
```

- **Name:** `<ID>-<slug>`, the `<ID>` being the entry's id in this repository's register. An
  initiative with no documents of its own needs no folder. Create the folder with its first
  document, and add `folder:docs/initiatives/<ID>-<slug>/` to the entry's `artifacts:`. The id and
  the pointer link folder and entry both ways, and `register-lint` checks both.
- **Only typed subdirectories** (`specs/`, `plans/`, `runbooks/`, `research/`, `reference/`,
  `policies/`, `compliance/`), created as needed; the one file directly in the folder is
  `README.md`. Entries directly under `specs/`, `plans/` and `research/` are dated,
  `YYYY-MM-DD-slug`, as at the repository-wide folders.
- **The README** says what the initiative is for in one sentence; names its register entry; names
  the subjects its outputs will go to; lists every file in the folder, grouped by type; and lists
  the decision records that belong to it. **It carries no status**: status lives only in the
  register entry, and a second copy goes stale.
- **A recurring cycle** (one quarter's review, one year's plan) is its own initiative each time,
  so each one closes.

### A subject directory

- **A `README.md`** saying what the subject covers and, if it has one, its `standing` register entry
  (recurring work with no end).
- **Typed subdirectories** once it holds more than one type of document; **flat** while it holds
  one type, its README naming that type.
- **Declared** on its own line in `## Layout` as `docs/<subject>/`, and named in `docs/README.md`.

### A sensitive subject: a disk-only vault

Material that must not enter the repository's history (notes on people you manage or review, for
instance) goes in a **vault**: a separate git repository with **no remote**, on the machine's own
disk, outside the repository's tree.

- The repository declares the subject and the vault's location in `## Layout`, one line (for example
  `` `<vault path>` — review notes; a separate repository, never copied here ``), and holds none of
  its content: no excerpts, no names from it in entries, commit messages or documents.
- Do not write that line as `docs/<name>/`: the vault is not under `docs/`, and the subject checks
  read that form.
- **A vault has no off-machine copy**, so the machine's own backup is its only protection. Its other
  rules (encryption, retention) are decided on that machine by its owner. Deciding what counts as
  sensitive is the owner's call, not an agent's.

### Closing an initiative

At `done`, in this order, then commit it all at once, because the lints refuse every half-done
state (an open entry with an archived folder, or the reverse):

1. **Check each spec's and plan's decisions are in their durable homes.** They were promoted as
   made ("A decision record"); promote any that were missed. `doc-lint` treats a spec leaving a
   spec directory as finished and refuses one still holding a `pending` decision.
2. **Move each output** (a convention, a runbook, a reference page) into the subject it serves, or
   the repository-wide folders, and **update everything that cites it**: documents, configuration,
   scripts. `git grep -nF '<old file name>'` finds them; `doc-lint`'s advisory `dangling-path`
   catches some of what is missed.
3. **Archive the folder:** `git mv docs/initiatives/<ID>-<slug> docs/archive/initiatives/`.
4. **Rewrite the entry's `folder:`** to `docs/archive/initiatives/<ID>-<slug>/`.
5. **Close the entry**: `status: done`, `closed:` dated, a Resolution naming where each output went,
   the file moved to `docs/register/closed/`.
6. **Run the lints** (below) before committing.

At `dropped`, skip step 2: archive the folder as it is.

### Lookups

| Question | Answer |
| --- | --- |
| What is in flight, and where is each one's folder? | `register list --open` |
| Everything about one initiative | `register show <ID>`: the entry, its folder's files by type, and the decision records its README names |
| Which subjects exist? | the `docs/<subject>/` lines of `## Layout` |
| What has gone quiet, or is filed in the wrong place? | `register health`: an active initiative whose folder has had no commit in 30 days, a standing entry past its cadence, a document in the repository-wide folders named by nothing (no entry, decision record or README; a file in an asset directory a README names as `<dir>/` counts as named) or by one initiative only (a candidate to move into its folder). Advisory |
| Where does a new document go? | "Where a new document goes", above |

Render a list with status in it on demand; never commit one, because a derived list nobody
regenerates is believed while wrong.

### The checks

- `context-lint` `docs-initiative`: a folder under `docs/initiatives/` without `README.md`; a README
  not naming each subdirectory and each document in them; a file in the folder other than the README; a subdirectory outside
  the typed list; a file directly in `docs/initiatives/` other than a `README.md`. `docs-dated`: an
  undated entry under an initiative's `specs/`, `plans/` or `research/`. `docs-subject`: a declared
  subject that exists without a `README.md`.
- `register-lint` `initiative-id`: a folder under `docs/initiatives/` or `docs/archive/initiatives/`
  whose name does not start with an id in the register. `initiative-folder`: a live folder its entry
  does not name as `folder:`. `initiative-place`: a closed entry's folder still live, or an open
  entry's folder archived. `artifact-path`: a `folder:` pointer that does not resolve.
- `doc-lint` reaches specs and plans inside initiatives once `.doc-lint` says
  `spec-dirs: docs/specs/ docs/plans/ docs/initiatives/*/specs/ docs/initiatives/*/plans/` (a `*`
  standing for one whole path segment).
- **Not checked:** what a subject README says, and anything in `docs/archive/`.
- **In a git work tree the checks read the index,** as a commit records it: a file written but not
  yet staged is not counted, and the output says so.
