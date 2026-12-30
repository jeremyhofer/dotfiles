# Nx inputs, affected and gates: the cases behind the rules

## Legacy `affected`

**Legacy `affected` (`affected.legacy: true`) selects a project when the changed file is under its
root, or matches a `{workspaceRoot}` input declared by any of its targets.** Only an *undeclared*
input goes unselected, and that is the same input the cache would replay stale. So `affected` is a
second check on your declarations: a file that changes the output of a task but selects nothing is a
missing input. Legacy mode also over-selects dependents, which costs time, not correctness. (A
reading of this from source once said the opposite; the rule above was planted and seen twice. Plant
a change in a file the input list must cover before trusting a narrowed list.)

## Two writers of one file

Two writers make the cached output depend on run order, which is a correctness bug the cache hides.

## Nx inside Nx

A shell target that runs Nx inside Nx hides the real task graph from the profile, from `--graph` and
from the cache view, and every process writes the same `NX_PROFILE` file.

## A committed file that a cached task writes

**A committed file that a cached task writes is that task's output, never another target's plain
input.** A plain file input is hashed when the task graph is built, before the writer runs, so a
reader's key can describe the file's previous content. Leave the file out of the reader's plain
globs and depend on the writer, so `dependentTasksOutputFiles` hashes it after the write (measured
2026-11-08 on a generated `_redirects` file: `verify-task-io --static` found 22 such gaps with the
file left in a plain glob, 18 without it, the same 18 that predated the change).

**But an exclusion from a SHARED named input reaches every target naming that set.** A target that
names the set and does not depend on the writer silently stops hashing the file, and the static
tracer cannot see it, since that target has no dependency to compare against (the same change left
eight post-build gates with the file in no cache key). So run `nx show target inputs <target>
--check <file>` for every target that names the set, not only the tracer's findings, and give the
targets that read the file without its writer a set that still lists it.

## A project whose root holds only `project.json`

**A project whose root holds only `project.json`, its source living elsewhere in the workspace,
names its inputs as `{workspaceRoot}` paths through named inputs.** `{projectRoot}` and
`^production` both resolve to its empty directory, so they hash nothing and the target replays
stale. Its edges go in `implicitDependencies`, since there is no source under its root to infer them
from (measured 2026-11-08: six Python module projects carved out of one root project).

## An input list derived from what a test reaches

**An input list derived from what a test reaches must follow every import path the runner adds.**
In a Python workspace that means the modules on pytest's `pythonpath` (a `scripts/` directory, for
one): a test that reached a higher module through a script passed a check that followed only
imports and fixtures. Reach is not the whole list either: a helper in another module's test
directory can be reached and still sit outside the importer's inputs, and a test that reads all
source as text depends on every module. Plant a change in each module a target should not depend
on, and in one it should, before trusting a derived list.

## `verify-task-io` findings

**Read `verify-task-io` findings against a single-target differential before adding an input.**
In a run over several targets, every `uv run` writes `.venv/.lock`, which reports as a foreign write
(accept it in `.verify-task-io.toml` with its reason). Inside an agent sandbox, the session's own
harness reading the watched tree (placeholder files under `.claude/`, `.mcp.json`, an open source
file) can surface as one target's undeclared reads, and disappears when that target is traced alone
(both measured 2026-11-08). The tool now re-traces a target with a read gap once and reports a read
that does not recur as `UNREPRODUCED` (exit 2, untrusted, never ok): re-audit that target alone, on
a quiet checkout, before acting on it.

## `--nxBail`

**`--nxBail` skips tasks not yet started; tasks already running finish** (Nx 23.1.1 and 24.0.2,
`nx/dist/src/tasks-runner/task-orchestrator.js`). The gate exits when the longest running task
ends, not at the first failure. Two consequences:

- Putting cheap checks first with a `dependsOn` edge is not the remedy. Nothing consumes the edge
  (the cheap task produces nothing the expensive one reads), and it delays every focused run. Do
  cheap file-local checks in an earlier tier, such as a commit hook.
- A task with `"parallelism": false` is started only when nothing else is running
  (`tasks-schedule.js`, `canBeScheduled`), so cheap tasks drain first and `--nxBail` reports early
  around it. That is the scheduler's current behavior, not a documented guarantee; do not build on it
  without re-reading the file.
