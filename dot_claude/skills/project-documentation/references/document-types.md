# Spec, plan, runbook, research note, reference page

This page holds the sections for each document type other than the decision record, moved from SKILL.md without rewording. Sections of SKILL.md named in the text ("Where a new document goes", "A decision record", "Which type is it?") stay on SKILL.md; other names are pages beside this one.

## A spec

A status line, and a `## Decisions` list naming where each decision will live once made: a record,
a runbook, the project's docs, or `pending`. A spec is never a decision's permanent home: promote
each decision to its home in the sitting it is made (see "A decision record"), so the list points
at the record rather than holding the decision. When the spec is finished, move it to
`archive/specs/`; a spec in an
initiative folder stays there and is archived with the folder. A spec that
commissions a check makes "seen failing on a planted defect" its acceptance criterion.

## A plan

The execution steps for one build, each small enough to verify. Moves to `archive/plans/` when
executed, or with its initiative's folder.

## A runbook

Followed by hand on a live system, so ground every step: read the system's own notes and the live
system first, check each command against the tool's help, and say which steps were verified and
which inferred. Where a record and the machine disagree, the machine wins. Hand it over in chunks
verified with the person running it.

## A research note

Dated, cited, and frozen once written: every source with a link and the date it was fetched,
anything not verified marked **unverified**. A newer note supersedes it; the old one stays.

## A reference page

The project's manual, in `docs/reference/`, for a person or an agent: architecture, the command
catalog, code style, testing, a release or drafting workflow. Each page the context file's
`## Deeper context` points at is named there with the situation that calls for it ("read before
cutting a release"); that pointer is how a session finds it on demand. A dated audit is research,
and a migration plan is a plan, even when an agent wrote them: file them by type.
Skill `project-context-file` covers the always-loaded half of a project's context.
