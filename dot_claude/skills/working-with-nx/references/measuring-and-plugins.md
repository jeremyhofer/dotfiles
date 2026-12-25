# Measuring Nx runs, and plugin and atomizer behavior

Nearly every trap in this skill is the same shape: Nx does exactly what is declared, the declaration
was not what the author believed, and nothing errors. The skill records what was read in the installed
source or measured, so you can act on it instead of re-deriving it.

Version caveat: Nx's internals move between majors.

## Timing a repeated edit

**A repeated identical edit times the cache, not the work.** A timing scenario that writes the same
text each sample replays the first sample's result from the second on (3.6 to 3.9 s against a real
101 s). Vary the edit per sample.

## The profile path

**`NX_PROFILE` is joined to the workspace root even when given an absolute path**
(`nx/dist/src/tasks-runner/life-cycles/task-profiling-life-cycle.js:11`). A profile written into a
path git does not ignore changes every whole-repository input and spoils the next warm run (4 cache
hits against 12). Give a relative path inside an ignored directory.

## Nested Nx in a profile

**Under nested Nx the outer process writes the profile last** (Nx 24 reads the variable in
`run-command.js`) and overwrites the inner run's per-task profile.

That the outer process overwrites the inner run's per-task profile is how the single-invocation rule
shows up when you measure.

## Splitting a cached test target

**Splitting one cached test target into per-layer targets moves the cost; it does not only cut
it.** A top-layer edit gets cheaper, since only the top layer re-runs. A bottom-layer edit can get
dearer: every layer above it re-runs, each pays the runner's own start-up (pytest, xdist, coverage),
and with `parallelism: false` they run one after another. Measured 2026-11-08 by one Python
workspace's gate after a one-line edit, against an adjacent control of the unsplit graph at 322 s:
a top-layer edit 163 s, a bottom-layer edit 422 s in sequence, 292 s with four or five workers. So
time both a top-layer and a bottom-layer edit against an adjacent control before landing a split.

## Task graph edges

**Nx 24's task graph writes each dependency edge as an object, `{id, waitFor?, inputs?}`; Nx 23
wrote the id string** (`nx/dist/src/tasks-runner/create-task-graph.js:124-166`). A tool that reads
edges as ids crashes (Python) or silently finds no dependencies (JavaScript). Read `edge.id` and
accept both shapes.

## Coverage thresholds and worker bounds

**A one-spec timing run of a suite with a global coverage threshold exits non-zero on coverage
alone.** Read the test summary, not the exit code. Measure coverage with the project's own options:
adding a `--cov=<module>` on top of a path-form `--cov` already in `addopts` produced a spurious
failure in a compiled-query library, a measurement artifact and not a defect.

**Check a lane's worker bound before crediting a change in file layout.** A lane running 1,180
test-seconds in about 409 s on 3 workers is bound by its worker count; splitting its files cannot
make it faster.

## Plugins and atomizers

A *plugin* adds targets by inferring them from config files. An *atomizer* splits one target (all
tests of a project) into one task per file.

**Plugin and graph API (Nx 24).**

- The export is `createNodes`; `createNodesV2` is deprecated.
- A static dependency edge needs a source file the *source* project owns. A project with no such
  file declares its edge as an implicit dependency instead.
- A `{workspaceRoot}` token is refused inside a `run-commands` command string.
- `tsc` copies no non-TypeScript file (CSS, JSON assets, templates). A package that ships one needs a
  target that assembles it and a check that asserts it is in the output.

**Atomizer behavior (read in 24.0.2; the stale-atom defect still held there).**

- Atomizers copy inputs inside the plugin and add no `dependsOn`, so overrides in `project.json`
  never reach the atoms. Configure atoms through `targetDefaults` glob keys.
- Every atom hashes the whole project root, so atomizing narrows nothing for an edit inside the
  project: all atoms rerun.
- The Vitest atomizer has no coverage merge; coverage per atom is not combined.
- With the defaults, an atom replays stale after a generated input (generated CSS, here) is
  regenerated. Plant a change to the generated file and confirm the atom reruns before relying on it.

**`@nx/playwright` silently ignores a config not named `playwright.config.*` that sits beside
`project.json`, and its atoms run every Playwright project.** A renamed or relocated config yields
no inferred target and no error, and an atom runs every configured browser, including one that does
not launch on the machine.

## Why these rules exist

A repository's fast-loop rules (declare inputs and outputs and believe them only once verified; one
writer per file; uncached only for a recorded reason; a gate stops at its first failure; atomize
only the critical path; one graph per gate) all rest on facts about how Nx behaves. Where this skill
and an installed Nx disagree, the installed source wins: read the file named in the point, then
correct the point.
