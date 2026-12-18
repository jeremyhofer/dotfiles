# The layout rules

This page holds the layout rules that follow the first three on SKILL.md (create a directory only with content, the index, declared subjects): every document of a type under `docs/`, nested `docs/` trees, retired names, moving a document, what `context-lint` checks, and citing the archive, moved from SKILL.md without rewording. Sections of SKILL.md named in the text ("Where a new document goes", "A decision record", "Which type is it?") stay on SKILL.md; other names are pages beside this one.

- **Every document of a type lives under `docs/`.** A top-level `adr/`, `specs/`, `plans/`,
  `runbooks/`, `research/`, `reference/`, `evidence/`, `handoffs/` or `archive/` moves into it
  (evidence is research; handoffs are archive). So does a notes repository's own material: its
  standing areas become subjects and its pieces of work initiatives. Tool configuration, and
  content a build consumes (a site's source pages), are not documents and stay where they are.
- **A `docs/` tree below the root belongs only to a publishable package**, one whose
  `package.json` does not set `"private": true`: a monorepo package may ship its own docs. A
  single-project repository keeps every document in the root `docs/`.
- **Retired names stay retired.** No `docs/claude/` or `docs/agents/` (the project's manual is
  `docs/reference/`, and people read it too) and no `superpowers` directory anywhere (specs and
  plans are `docs/specs/` and `docs/plans/`). Declaring one in `## Layout` does not make it allowed.
- **Moving a document means updating everything that cites it**: other documents, configuration,
  gates and scripts, and archived documents too. Rewrite a path so it resolves; leave what an
  archived document says happened as it was written.
- `context-lint` checks all of this: the index (`docs-index`), that every subdirectory is standard
  or declared (`docs-layout`), that dated types carry dates (`docs-dated`), retired names
  (`docs-retired`), document directories outside `docs/` (`docs-outside`), `docs/` trees outside
  publishable packages (`docs-nested`), and the initiative and subject shapes below. It reads the
  git index, so an untracked leftover on disk does not count. Nothing inside `docs/archive/` is
  checked.
- **A live document may cite the archive for provenance, never for knowledge.** Pointing at an
  archived spec for where a decision came from, or for the evidence behind it, is fine. A citation
  that sends the reader there to learn how something works now, or what to do, means the knowledge
  was never promoted: write it into a decision record, a runbook, a reference page or the register,
  and keep the archived path only as its source. The test is whether the live document still reads
  completely if the archive is never opened. No check reads this; it is judged by reading.
