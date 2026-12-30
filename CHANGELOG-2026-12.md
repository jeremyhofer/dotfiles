# Changelog archive: 2026-12

This file holds only the first days of December, 2026-12-01 to 2026-12-13. Entries from 2026-12-14 on are in `CHANGELOG.md`.

## 2026-12-13 (python39-lint: a tool refusing what Python 3.9 cannot load; nothing to do)

Nothing to do. The check in `tests/test-python39-syntax.sh` (a `match` statement, an `X | Y`
annotation without `from __future__ import annotations`, a top-level `import tomllib`) is now the
deployed tool `python39-lint`, so a repository's own `.githooks/pre-commit` can run it:
`python39-lint --tracked [--exclude GLOB]...` checks every tracked file with a `#!/usr/bin/env
python3` or `#!/usr/bin/python3` shebang, and `python39-lint FILE...` the named ones. Exit 0 clean, 1
findings, 2 an unreadable file or one that does not parse. On a Python 3.12 or later runner it also
refuses an f-string replacement field holding a backslash or the f-string's own quote, which 3.11
and earlier cannot read. The base's test calls the tool and selects the same files as before.

## 2026-12-13 (a new skill: `broken-references`; verification rule 7 becomes a stub)

No action. Rule 7 of `~/.claude/standards/verification.md` (a broken reference has two causes with
opposite repairs: the target was lost, or the subject it described was resolved) moves verbatim into
a new skill, `broken-references`, which loads when a reference fails to resolve or before a bulk
relink pass. The always-on file keeps a five-line stub that states the decision and names the skill,
saving about 2 KB of every session's startup context. `corrections.md`'s pointer to rule 7 still
resolves, to the stub.

## 2026-12-12 (the `uv run --script` tools and suites require Python 3.15; ACTION where uv finds none)

**ACTION, on a machine whose uv cannot find or download a Python 3.15:** install one (where mise
manages Python, `mise install` of a global default naming 3.15). The nine base tools run through
`uv run --script` (`bing-webmaster`, `fleet-slot`, `fleet-wait`, `git-branch-gone`, `land`,
`loop-time`, `prose-lint`, `seam-probe`, `verify-task-io`) and the test suites in `tests/` now
declare `requires-python = ">=3.15"`, raised from 3.11 and 3.12. Where uv finds no 3.15 it downloads
one on the first run, which needs the network; where it may not download, the tool fails to start.
`fleet-slot` runs in the base's commit hook, which only warns when it fails. Tools that start with
`#!/usr/bin/env python3` are unchanged and still load on Python 3.9.

---

## 2026-12-12 (claude-usage-report --minutes and fleet-readout trend/3: per-minute usage rows; nothing to do)

Nothing to do. `claude-usage-report --json --minutes` adds `minute_fields` and `minutes` to the report:
one positional row per minute, model and side (main or subagent) with a message, summing to the days'
`by_model` counts. `fleet-readout trend --json --minutes` prints them as schema `fleet-readout.trend/3`,
each row priced as a day is, for a range of at most 31 days. Without `--minutes` both tools print what
they printed before.

---

## 2026-12-12 (slowSuiteCheck: a machine may turn off the nightly's slow-suite declaration check; ACTION on a slower machine)

**ACTION, on a machine whose suites run much slower than the workstation's:** add
`slowSuiteCheck = false` to the `[data]` of `~/.config/chezmoi/chezmoi.toml`. The nightly audit
fails a suite that took over 60 s uncached and that `tests/coverage.map` does not declare `slow`, and
that list is defined by the workstation's timings. Where the switch is `false`, each such suite is
reported as a line ending `(not held here: slowSuiteCheck = false in <config>)`, and the run does not
fail. Unset, the check holds as before, and the next `chezmoi init` writes `slowSuiteCheck = true`.

---

## 2026-12-12 (git-toolchain-floor: a global hook refusing a Python or Node release below the floor; ACTION to turn it on)

**ACTION, on a machine that wants the floor enforced:** add `toolchainFloor = true` to the `[data]` of
`~/.config/chezmoi/chezmoi.toml`, then apply. Without it nothing changes: the new floor file
`~/.config/fleet/toolchain.toml` is not deployed, and the new pre-commit hook `git-toolchain-floor`
(deployed everywhere, wired in `~/.gitconfig` as `hook.toolchain-floor-pre-commit`) passes every
commit when the file is absent.

Where the file is deployed, the hook refuses a commit that ADDS a declaration below `python_floor`
(3.15) or `node_floor` (26): a `requires-python`, a PEP 723 header, a `.python-version`, an
`engines.node`, a mise `[tools]` pin and the other forms its header lists. It acts only in a
repository the fleet manifest lists and tags `active` (and not `upstream`), and judges added lines
only, so existing declarations do not fail it until their line changes. A fixture path meant to
hold an older release is listed as `exclude: <path>` in `.toolchain-floor` at the repository root.
Before turning it on, `git-toolchain-floor --all` in each active repository lists what the next
edit of those lines would be refused for.

---

## 2026-12-12 (fleet-readout trend: usage by day, week or month; nothing to do)

Nothing to do. `fleet-readout` has a new verb, `trend`, that charts usage over a series of days, weeks or
months from one `claude-usage-report --json` read: a table with the estimated list-price cost split by
token type (fresh input, output, cache read, cache write), text sparklines, and with `--svg FILE` a
three-panel chart. It reads the transcript retention from `~/.claude/settings.json` (`cleanupPeriodDays`)
and the weekly reset's weekday from `$CLAUDE_USAGE_HISTORY`, and falls back to 30 days and Monday when
either is missing. `--json` prints the raw series and `--from-json` renders it again. The other verbs are
unchanged. `claude-usage-report --json` gains a key: each entry of `days` now carries `by_model` (each
model's own `main` and `subagent` totals for that day, adding up to the day's); every existing key is
unchanged.

## 2026-12-12 (a new skill: `browser-support`)

No action. A new skill, `browser-support`, holds the assessment a browser-compatibility decision
carries to the human: who is covered and who is not, as a share of global use and against the
project's browser floor, citing the dataset and its version. It defines browserslist, caniuse-lite
and Baseline's two dates (widely available is 30 months after newly available, never a first-support
date), and gives a Node snippet, run from the project's own install, that reads a feature's coverage,
its first full-support version per browser and the floor browsers lacking it.

## 2026-12-11 (ui-shot ships its Node script as a file; nothing to do)

`ui-shot` wrote its Node capture script from a here-document into a temp file, which once failed
with `cannot create temp file for here document`. The script is now the deployed file
`~/.local/share/ui-shot/capture.cjs`, found relative to the tool's own path; a missing file fails
naming the path. The script's content is unchanged. `ui-shot --help` and skill `visual-review` also
record a report from macOS (Playwright 1.58.2): inside a sandboxed session Chromium dies at launch
with `bootstrap_check_in ... Permission denied (1100)`, a Mach lookup the sandbox refuses and no grant
covers; running the project's own Playwright through a command the machine excludes from the sandbox
worked. Nothing for an adopted machine to do beyond the apply.

## 2026-12-11 (fleet-canonicals dedupe exits 1 when a duplicate stays; nothing to do)

`dedupe` exited 0 even when it closed nothing, which read as a completed dedupe. It now exits 1 when
a duplicate was found and not closed: its row would not delete (`claude rm` failed), the process
outlived the stop, or the duplicate is the session `dedupe` runs inside. Exit 0 means no duplicate
remains (a dry run is still 0); exit 2 is usage. Nothing in the repository read the old status; a
script of your own that ran `dedupe` and ignored a failure will now see it.

---

## 2026-12-11 (fleet-canonicals: prose saying "supersedes" is no longer a Supersedes line; nothing to do)

`place` and `stage` read a handoff's predecessors from a line where "Supersedes" opens the line or a
sentence and a backticked file follows it (``**Parked.** Supersedes `x.md`.``). Before, the word
anywhere in prose ("this supersedes the layout in `AGENTS.md`") made every `.md` name on that line a
predecessor, and the draft was refused as a broken chain. Nothing to do beyond the apply.

---

## 2026-12-11 (fleet-canonicals place: a seat's first park is no longer a BROKEN-CHAIN; nothing to do)

`place` now looks in `$FLEET_STATE/stub-handoffs/` as well as the handoffs-search tree, so a handoff
whose `Supersedes` line names the stub `init` (or `--stub`) wrote places cleanly; before, every new
seat's first park was reported `BROKEN-CHAIN`. A predecessor found in neither is still reported.
`--accept-broken-chain` also takes a file name (repeatable) and then accepts only that predecessor;
bare, it still accepts every gap. Nothing to do beyond the apply.

---

## 2026-12-11 (fleet-wait: --heartbeat-only; nothing to do)

New opt-in `fleet-wait --heartbeat-only`: the wait ends only at its heartbeat, so a fleet event that
does not concern a session no longer costs it a turn. The default (any event wakes it) is unchanged.

---

## 2026-12-11 (fleet-slot: a session may request and release <session>.<builder> holders; nothing to do)

Parallel builders in one session shared one queue entry, the session name, and overwrote each
other. A session may now request and release any `<session>.<suffix>` holder, so each builder names
its own (`fleet-slot request alpha.typo-lint ...`). `request` with no holder is a usage error that
says so; an explicit holder works as before.

---

## 2026-12-11 (fleet-canonicals: ad hoc sessions through the request queue; nothing to do)

`fleet-canonicals request adhoc --dir <dir> --model <tier> --prompt-file <file> --reason <text>`
lets a requester in `request-any` start a background session the fleet record does not declare. The
runner refuses a folder that does not resolve, links and `..` followed, to one strictly under the
fleet root (`FLEET_ROOT`); a missing model or one outside the dispatch hook's tiers and the record's
declared models, Fable always; a prompt over 20,000 characters (it is read at request time and
carried in the request); and a launch past `request-adhoc-max` live ad hoc sessions, a new queue key
that defaults to 3 (`none` for no cap, `0` to refuse every one). The session is named
`adhoc-<requester>-<UTC time>-<4 hex>`, a prefix now reserved, so a canonical named `adhoc-...` is
refused by the queue. The audit line carries the prompt's SHA-256 and length, not its text. `down
<name>` stops one without a handoff gate when the audit records its launch, and `status` lists live
ones on `ADHOC` lines that do not change its exit status. Details: `docs/reference/fleet-sessions.md`,
"An ad hoc session". Nothing to do; a domain that wants no ad hoc sessions sets
`request-adhoc-max = 0` in `~/.config/fleet-canonicals/config`.

---

## 2026-12-11 (git-secret-scan: per-project rule allowances; nothing to do)

Beside a project's fingerprint file, a private layer may now ship
`~/.dotlocal/git-secret-scan/<project>/rule-allowances.json`: entries naming gitleaks rules, the
path globs where they are off and a reason (`docs/reference/private-layer.md`, "Rule allowances").
They apply to the floor scan only; the repository's own `.gitleaks.toml` scan is unchanged. A
malformed or too-wide entry (a missing field, "all" or a wildcard rule, a glob that could match the
whole repository, a value regex) refuses every commit in that project, naming the entry, and each
active allowance is printed on every run. A new deployed helper,
`~/.local/share/git-secret-scan/rule-allowances`, validates them, writes the run's config and
checks that the installed gitleaks scopes an allowance to its rules, refusing if it does not.
Nothing to do beyond the apply; a layer that ships no such file sees no change.

---

## 2026-12-11 (git-secret-scan: a merge is scanned only for what it adds; per-project fingerprint allowances; nothing to do)

A commit that concludes a merge (MERGE_HEAD exists) is now scanned only for lines added against
every parent, HEAD and each MERGE_HEAD entry, so merging a branch no longer re-scans, and refuses
for, findings that branch already carries. A conflict resolution is still scanned. The accepted
cost: content a parent carries that never passed the hook is not re-scanned at the merge. The work
is done by a new deployed file, `~/.local/share/git-secret-scan/merge-filter`, run through
`hook-launcher`; a merge commit is refused if it is missing or cannot decide. An ordinary commit is
scanned as before.

A private layer may now allow single findings per project, by fingerprint, in
`~/.dotlocal/git-secret-scan/<project>/gitleaksignore`, where `<project>` is the main worktree's
path relative to HOME (`docs/reference/private-layer.md`, "Secret-scan allowances"). It adds to the
repository's own `.gitleaksignore`, and each run it applies to names it. `git-secret-scan --help`
now prints its header. Nothing to do beyond the apply; a layer that supplies no file sees no change.

## 2026-12-11 (typo-lint: flat memory on huge commits, whitespace reformats, merges and translation files)

`typo-lint` read one diff of the whole commit into memory (about 500 MB for 1.2 million added lines)
and could be killed on a very large merge. It now streams the diff and feeds codespell in batches
(52 MB on the same commit). A line whose only change is whitespace is no longer an added line, so a
reindent does not surface old typos. Translation catalogs (`*.po`, `*.pot`, and `*.json` under a
`locales`, `locale` or `i18n` directory) are skipped by default, and a merge is checked only for
the lines it adds against every parent (HEAD and each merged parent; a conflict resolution is still
judged). No action needed.

## 2026-12-11 (hook-doctor reads where a disable came from and whether husky's install ran; wt-bootstrap warns; nothing to do)

Nothing to do. Pull and apply as usual.

- `hook-doctor` reports a leak-guard entry switched off with `enabled = false` in an included GLOBAL or
  system git config file as `OFF: disabled by policy in <file>`, instead of `DARK`. It is a deliberate
  machine-wide policy, so it is not counted as DARK and does not fail `check`; the same switch in a
  repository's own config (or a worktree's, or on a command line) is still `DARK`. Each event is judged
  alone. `hook-doctor explain DARK` no longer sends a reader to a repository entry that is not there,
  and `explain OFF` is new.
- `hook-doctor` reports `HUSKY-UNWIRED` for a worktree whose package.json has a `"husky":` key but
  whose git hooks directory is not husky's generated `.husky/_` (or `.husky`) and whose tracked gates
  run-repo-gates is not running: the dependency install, whose `prepare` script wires husky, has not run
  there, and git skips lint and commit-message checks without a word. `check` fails on it as it does on
  `GATES-UNWIRED`; `check --path` prints it and keeps its exit status.
- `wt-bootstrap` prints one stderr line in the same case, after its installs; its exit status is
  unchanged.
- `git-secret-scan`'s two allowances (a `gitleaks:allow` comment, a fingerprint in `.gitleaksignore`),
  the fingerprint form for a staged change and its going stale when the line moves are now in the tool's
  `tooling-reference.md` entry. No new allowance exists.

---

## 2026-12-09 (seam-probe: the subagent arms wait for the subagent; nothing to do)

Claude Code 2.1.340 runs an Agent call in the background, so a case's session finishes before its
subagent has run anything, and the Agent call's result is only a launch notice. `worktree-takeover
enter-path`'s `subagent-path` arm therefore read INCONCLUSIVE on every plant, and it and `enter-name`'s
`subagent` arm read git before the subagent's commit could exist. Both now wait for the subagent's own
command to fill its mark file (`SEAM_PROBE_SUBAGENT_WAIT`, default 120 s) and read git after it;
`subagent-path` reads the refusal from the subagent's transcript. The tool gains `seam-probe evidence
calls SESSION --subagent` (the calls in the session's subagent transcripts; exit 3 when it has none),
`seam-probe wait mark --nonempty`, and keeps 600 characters of a result, not 300. Both arms read
NOT-SEEN-RED again until `seam-probe verify worktree-takeover enter-path` and `... enter-name` run from a
plain terminal.

---

## 2026-12-08 (seam-probe's tests are three suites; ACTION for a machine whose `postApplySkip` names the seam-probe suites: add `seam-probe-takeover`)

`tests/test-seam-probe.py` was over the one-suite budget of 120 s again on the home Mac, which runs
it on 3 workers: 115 s wall on the workstation at 3 workers, against 335 s of summed test time. It
is now three suites, which run in parallel lanes. `test-seam-probe-takeover.py` takes the
enter-name, enter-path and rm-and-sweep cases (151 of the 335 seconds). `test-seam-probe.py` and
`test-seam-probe-lifecycle.py` keep the rest, and what they share stays in `tests/seam_probe_lib.py`.
Every test is kept, with the same ids: the first half's 240 are now 203 and 37, and the lifecycle
suite's 71 are unchanged.

**ACTION**, only for a machine that leaves seam-probe out of its post-apply run: `postApplySkip`
matches suite names exactly, so a list naming the first two now leaves out only those. Run
`chezmoi init` and list all three: `postApplySkip = ["seam-probe", "seam-probe-lifecycle",
"seam-probe-takeover"]` under `[data]`. Until then, that machine's post runs the takeover suite.

---

## 2026-12-08 (seam-probe: `rm-and-sweep` in `worktree-takeover`; nothing to do)

A new case measures what `claude rm` and an agents-view deletion do to a worktree that worktrunk's
plugin made through `EnterWorktree` by name, holding no commit or an uncommitted change. The agents
view arms use a manual step. The cleanup sweep is not measured: Claude Code 2.1.339's docs (worktrees
page, read 2026-12-08) name no command or setting that triggers it and no age basis, so an arm
waits until one is documented. The tool gains `seam-probe evidence listed SESSION` (is the job's row still in
the agents listing) and, for its tests, `SEAM_PROBE_MANUAL_AUTO_RUN`. The case needs its own fixture
trusted once (`seam-probe trust worktree-takeover`) and its worktrunk hook approved, and reads
NOT-SEEN-RED until `seam-probe verify worktree-takeover rm-and-sweep` runs from a plain terminal.
Nothing runs by itself.

---

## 2026-12-08 (seam-probe: `enter-name` and `enter-path` in `worktree-takeover`; nothing to do)

The suite gains two cases that start real sessions under the machine's settings with worktrunk's
plugin on: `enter-name` (`EnterWorktree` by name, `ExitWorktree` keep, a commit by `git -C` from the
repository root; a second worktree made the same way; a subagent with `isolation: "worktree"`) and
`enter-path` (a worktree made outside any session by `wt switch --create`, taken over by
`EnterWorktree` by path, a refusal control, and a subagent's refused `EnterWorktree` by path). Both
read the Bash command each session issued and call an arm INCONCLUSIVE, naming both commands, when it
differs from the prompt's. They source a new helper, `enter-lib.sh`. Their records read NOT-SEEN-RED
until `seam-probe verify worktree-takeover enter-name` and `... enter-path` run from a plain terminal;
each needs its fixture trusted once (`seam-probe trust worktree-takeover`), and `enter-name` its
worktrunk hook approved. Nothing runs by itself.

---

## 2026-12-08 (mise's strict setup, recommended and off: `miseStrict`; nothing to do)

The base now ships the five strict mise settings as a drop-in, `~/.config/mise/conf.d/30-strict.toml`
(source `dot_config/mise/conf.d/30-strict.toml`), that deploys only where the chezmoi data sets
`miseStrict = true` (with `miseActive`): `auto_install` and `not_found_system_fallback`
false, and `paranoid` with `plugins`, `provenance` and `env_files`. Where it is deployed, every apply
runs the new `tests/test-mise-strict.py`, which fails while a later drop-in has set one of them back
or one no longer refuses what it should. Without the key nothing deploys and the suite's machine
checks skip. Before turning it on, install every version the machine's projects pin and approve each
file they load with `_.file`: `docs/reference/private-layer.md`, "mise's strict setup".

---

## 2026-12-08 (`fleet-canonicals init --handoff`: a first launch from a written kickoff; nothing to do)

Nothing to do. A seat whose written kickoff was recorded with `handoff --set` before it ever ran
could start only by `up --force` from a terminal: `init` refused it for having a pointer, and the
launch gate passes a seat with no transcript only on `init`'s first-launch handoff. `init --handoff
<kickoff> <name>` now wraps that kickoff in a first-launch handoff and records it, accepting a
pointer that already names the same file and refusing one that names another. `request init <name>
--handoff <kickoff>` carries it through the queue. The gate's refusal names both, and says `--force`
works only from a terminal (`docs/reference/fleet-sessions.md`).

---

## 2026-12-08 (`image-bump` moves an image built from source; nothing to do)

Nothing to do. A descriptor with a `built` field (the tool's BUILT IMAGES section, `image-bump
--help` in the file) describes an image built from a Containerfile rather than pulled: its
release's version and source SHA-256 as `ARG` defaults, and its base images pinned by index digest.
`check` verifies the release's checksums file against a pinned OpenPGP key, moves those pins (a base
to the newest patch of its pinned minor, or to its branch tag's current digest), runs the
descriptor's build command, and gates the built image by comparing its CycloneDX SBOM, kept beside
the scan records, with the current pin's, both scanned on one trivy database. It refuses at once,
before fetching or writing anything, on a machine without the programs the build needs. Install is
manual, as for a container whose `install` kind is `manual`. Existing descriptors are unaffected.

## 2026-12-08 (macOS LaunchAgents that put mise's shims first decrypt silently without a key; nothing to do)

Nothing to do. Where `miseActive` is set, the five base LaunchAgents whose PATH starts with mise's
shims (nightly-audit, disk-audit, both fleet-canonicals agents and tmux-server) also set
`MISE_SOPS_ROPS` to `true`. An agent gets no SOPS key, and under the base's `sops.rops = false` every
shimmed command it ran printed the external sops's 22-line "Failed to get the data key" block before
going on. mise's built-in decrypter skips the file without a word. A shell or session the agent
starts that has the key sets the variable back to false itself. Each agent reloads at the apply.

---

## 2026-12-08 (a repository's kind for fleet-readout, `readoutKind`; optional, nothing to do)

Nothing to do unless your domain reads the weekly readout (`fleet-readout week`) and wants its
points split. The key is optional, and a machine that never declares it loses nothing. Such a domain
may declare `readoutKind: product` or `readoutKind: tooling` in its manifest on each repository
whose work the weekly readout should split. `fleet-readout week`'s
"what it bought" table gains two columns, feature points and tooling points, both a model like the
points beside them: a `tooling` repository's points are all tooling; a `product` repository's split
between feature and tooling in proportion to its feat+fix and tooling commit counts, with docs and
other commits counted in neither. A manifest repository without the key prints `undeclared` there,
and nothing else changes. `fleet-decl --check` refuses any other value
(`docs/reference/fleet-manifest.md`).

---

## 2026-12-08 (fleet-readout week collects its data; nothing to do)

Nothing to do. `fleet-readout week` now collects its own data and no longer needs `--from-json`. It
takes `--from`, `--to` and `--now` as `usage` does, and `--human` as `closure` does. It reads the usage
read and the usage join (`claude-usage-report --join --detail`), the apply ledger and every manifest
register, and prints the share, what the week bought per project (points by project modeled from the
priced proxy, commits by Conventional Commit type, how many of them are deployed, and the open register
entries waiting on a human), a judged paragraph per project, what drives the usage, and what waits on
the human, with the next full apply (for this machine, and for each other machine whose
`apply-status --json` output is passed with `--apply FILE`; an entry held on an event waits on no one). An open entry counts as waiting on a human only when its next
actor is a human and its last History date falls within the window's local dates (no History never
counts), so months-old entries that merely quote a person stay out. A source that fails, a missing tool included, prints an `unreadable:` line in the parts that
need it and the readout goes on; only a window error stops it. The `projects` and `waits` sections now each require a judged
paragraph. No network, no file written.

---

## 2026-12-08 (claude-usage-report --join stops counting snapshot and stash refs as commits; nothing to do)

Nothing to do. The `commits` column of `claude-usage-report --join` read `git log --all`, which includes
the captures `git-snapshot` keeps under `refs/git-snapshot/` and the stash; those are uncommitted work,
not commits, and made up most of the count in a busy window. Both ref families are now excluded; every
other ref counts as before. The rest of the output is unchanged.

---

## 2026-12-08 (fleet-readout usage collects its data; nothing to do)

Nothing to do. `fleet-readout usage` now collects its own data from `claude-usage-report --read`: the
week's points against an even pace with a projection to the limit, the modeled points per seat, the
cache-read totals and splits, the always-on prefix, subagent tiering and context sizes. The window
defaults to the week's start (from the limit history) through now; `--from`, `--to` and `--now` change
it, and the week is the one `--to` falls in (a `--from` before that week's start exits 2). A failing source prints an `unreadable:` line in each section and the readout goes on. No network,
no file written.

---

## 2026-12-08 (fleet-readout fleet collects its data; register stats gains --json; nothing to do)

Nothing to do. `fleet-readout fleet` now collects its own data: the seats (state, handoff, what
follows, first in flight) and their sessions in the last 24 hours, unmerged branches per repository,
register counts by status, the timing slot, apply state, and the weekly usage window. The branches
section leaves out repositories tagged `external` in the manifest (`--skip-tag` changes that). What needs the
network or another machine is a file the caller passes in (`--alerts`, `--apply`, `--node`); a source
that is missing or unreadable prints an `unreadable:` line in its section and the readout goes on.
`register stats --json` prints the status counts and a total as JSON; its text output is unchanged.
No network, no file written.

---

## 2026-12-08 (fleet-readout closure collects its data; register list and health gain --json; nothing to do)

Nothing to do. `fleet-readout closure` now collects its own data: it reads every repository the fleet
manifest declares that has a `docs/register` and prints the open entries by register (tasks, last
History, size, next actor, hints, and a judged verdict slot). `register list --json` and `register
health --json` print the same facts as JSON; their text output is unchanged. No network, no file written.

---

## 2026-12-07 (fleet-readout: one format for the recurring readouts; nothing to do)

Nothing to do. A new tool, `fleet-readout`, prints a readout (`week`, `usage`, `fleet`, `closure`)
as a skeleton: mechanical values filled, judged values left as `[judge: ...]` slots for the reader
to fill. `fleet-readout lint <file>` checks a filled readout against the data embedded in it. This
first step renders from `--from-json` only; each verb's data collection comes later. Python, stdlib
only; it makes no network call and writes no file.

---

## 2026-12-07 (scratch-expiring's daily notice removed; nothing to do)

Nothing to do. `scratch-expiring notify` and its daily user timer (`scratch-expiring.timer`, 08:30,
Linux) are gone: the owner wants no notice of scratch cleanup. The apply removes the two unit files
and the timer's link (`.chezmoiremove`), and `run_onchange_after_start-user-timers.sh` stops the
timer if the user manager still has it loaded. `scratch-expiring report` is unchanged, and the hub's
park step still reads it. A machine that keeps an old copy of the service gets a usage error from
the tool (exit 2), not a notice.

---

## 2026-12-07 (disk-audit lists what holds the disk, by directory, and a macOS agent records it daily; nothing to do)

`disk-audit report` gains a "Holders" section: the size of each depth-1 entry of `$HOME`, and on macOS
of `~/Library`, largest first (`du -sk -x`, a time limit per entry, a permission error marked
"partly unreadable"). On macOS it lists, and never reads, the privacy-protected folders (`~/Desktop`,
`~/Documents`, `~/Downloads`, `~/Library/Mail`, `~/Library/Messages`, `~/Library/Safari`,
`~/Library/Containers`, `~/Library/Group Containers`), so a background run raises no consent dialog. The holders are in
`record`'s JSON, and `history` names each holder's change, largest growth first, with new and
vanished ones. A new LaunchAgent, `local.dotfiles.disk-audit`, runs `disk-audit record` at 06:20 on
every Mac, loaded by `run_onchange_after_load-disk-audit-agent.sh`, as the Linux user timer does
daily; its log is `~/Library/Logs/disk-audit.log`. Records written before this have no holders, and
`history` says so rather than comparing.

---

## 2026-12-06 (two new commit hooks: file size and typos; ACTION only for a repository that already holds a large file or lets codespell skip paths)

Two configured pre-commit hooks join the global git config: `git-large-files` refuses a staged file
over a repository's size limit (500 KB by default), and `typo-lint` refuses a common misspelling on
a line a commit adds (codespell's default dictionaries). Both apply only where `us-spelling-lint`
does, a repository the fleet manifest lists and does not tag `upstream`, and nowhere on a machine
with no fleet. `typo-lint` needs `codespell` on the PATH and refuses without it, as `us-spelling-lint`
does. `hook-doctor check` now also probes both on pre-commit and reports `SIZE-GATED`, `SIZE-DARK`,
`SIZE-BLOCKED` and `SIZE-OFF`, and the same four for `TYPO-`. An exact rename of a file already
over the limit commits, since history already holds its blob; a rename that also changes it is
judged. Generated lockfiles (`package-lock.json`, `*.lock`, `pnpm-lock.yaml`) are allowed at any
size, so a repository needs no `.large-files` line for its lockfile.

**ACTION**, per repository, when its own commits meet a refusal. A repository that needs a bigger limit
or a path allowed adds `.large-files` at its root (`limit-kb: <n>`, `allow: <glob>`). A repository that
checked spelling with its own tool and keeps paths out of it names them in `skip` of a `.codespellrc`
at its root, and a word its commits legitimately use goes in `ignore-words-list` there. The hooks
reach a machine at its full apply.

---

## 2026-12-06 (a commit that stages an npm lockfile runs lockfile-lint; ACTION for a repository with an npm lockfile: add lockfile-lint as a devDependency)

A new configured hook in `~/.gitconfig`, `hook.lockfile-lint-pre-commit`, runs `git-lockfile-lint`. In
a repository the fleet manifest lists (and does not tag `upstream`), a commit that stages a
`package-lock.json` or `npm-shrinkwrap.json` is checked with lockfile-lint against the STAGED copy:
every `resolved` URL must be HTTPS and on npm or a registry named in the root, package or user
`.npmrc`, every integrity hash sha512, every package name matching its URL. A commit that stages no
lockfile is untouched, and a machine with no fleet manifest is silent.

- **ACTION**, per repository with an npm lockfile: `npm install --save-dev lockfile-lint` in each
  package that holds one. Where lockfile-lint is not installed, the commit is refused with that
  command named, because a gate that passes when its engine is missing is no gate. A package's own
  lockfile-lint configuration governs where it has one. `node` must be on PATH.
- Turn it off with `git config hook.lockfile-lint-pre-commit.enabled false`.
- `hook-doctor check` reports `LOCK-OFF` when the entry is missing and otherwise says it is
  configured; it does not probe the check, since a refusal cannot tell a live check from a
  repository without lockfile-lint installed.

This base adds lockfile-lint to its own `package.json` and lockfile.

---

## 2026-12-06 (commit-msg-lint: every fleet repository's commit subjects must be Conventional; ACTION for each fleet repository's commit messages)

A new global commit-msg hook, `commit-msg-lint`, holds every commit message in a fleet repository to
commitlint's `config-conventional` rules: `type(scope): description`, a type from `build chore ci docs
feat fix perf refactor revert style test`, a description that does not start with a capital letter and
does not end in a full stop, a first line of at most 100 characters, body and footer lines of at most
100. It is the same rule set as commitlint, re-implemented in Python so a repository with no Node
lockfile gets the same verdict as one that runs commitlint. Merge, revert, `fixup!`, `squash!` and
version-only messages pass unchecked, as in commitlint.

**ACTION**, for whoever commits in a fleet repository once this is applied: a subject that is not
Conventional is now refused at commit time. Write `docs(<area>): a description` or `chore(<tool>): a
description`; the scope is free text. A repository that declares its own commitlint configuration
(`commitlint.config.*`, `.commitlintrc*`, or a `commitlint` key in its `package.json`) is skipped here
and keeps running commitlint from its lockfile. The hook needs git 2.54 or later, like every configured
hook, and applies only where `us-spelling-lint` does: a repository the fleet manifest lists and does not
tag `upstream`. Nothing to change in the private overlay.

A repository whose owners keep a commit convention of their own opts out on its manifest entry with
`commitConvention: own` (`docs/reference/fleet-manifest.md`); `fleet-decl --check` refuses any other
value.

---

## 2026-12-06 (seam-probe's tests are two suites; ACTION for a machine whose `postApplySkip` names `seam-probe`: add `seam-probe-lifecycle`)

`tests/test-seam-probe.py` ran over the apply's one-suite budget of 120 s on a loaded machine. It is
now two suites, which run in parallel lanes. `test-seam-probe.py` keeps the declarations, verdicts,
sessions and the worktree and grant cases. `test-seam-probe-lifecycle.py` takes bootstrap-timeout,
`session term`, the session-lifecycle cases, completion-hold and attached-stop. What both use is in
`tests/seam_probe_lib.py`. Every test is kept, with the same ids, 202 and 71 of the 273.

**ACTION**, only for a machine that leaves seam-probe out of its post-apply run: `postApplySkip`
matches suite names exactly, so `["seam-probe"]` now leaves out only the first half. Run
`chezmoi init` and list both: `postApplySkip = ["seam-probe", "seam-probe-lifecycle"]` under
`[data]`. Until then, that machine's post runs the lifecycle half.

## 2026-12-05 (scratch-expiring: scratch files about to age out; new user timers now load at the apply; nothing to do)

Nothing to do. A new tool, `scratch-expiring`, lists the files in the fleet exchange and
`~/.cache/agent-scratch` that the tmpfiles rule (`~/.config/user-tmpfiles.d/claude-scratch.conf`)
deletes within two days, grouped by top-level folder; it reads the areas and their ages from that
rule file, so the two cannot disagree. On Linux a daily user timer (`scratch-expiring.timer`, 08:30)
runs `scratch-expiring notify`, which calls the overlay's alert hook (`~/.config/dotfiles/alert`) with
one line beginning `scratch: ` only when something is due. The coordinating seat reads the report at
its park (skill `parking-and-handoff`). macOS has no such rule and gets no timer.

A new apply script, `run_onchange_after_start-user-timers.sh`, runs `systemctl --user daemon-reload`
and starts each of the base's daily timers that is enabled (`disk-audit`, `machine-snapshot`,
`scratch-expiring`). Before it, a timer first deployed mid-session stayed unloaded until the next
login: `disk-audit.timer`, deployed 2026-11-30, had never run on the workstation. The first apply
carrying this starts it.

## 2026-12-05 (the request queue moves to one folder per requester; ACTION: relaunch the live seats after the apply)

A seat could write any request and name anyone as its requester. Now the requester is the folder the
request was written to, and a seat may write only its own.

- **The queue is `~/.local/state/fleet-requests/<requester>/`** (`$FLEET_REQUESTS`), no longer
  `~/.local/state/fleet-canonicals/requests/`. The audit is `fleet-requests/audit.jsonl`; the first
  runner pass copies `fleet-canonicals/requests-audit.jsonl` there, so the rate limits keep their
  history. `PAUSED` is `fleet-requests/PAUSED`. The old `requests/` directory is read by nothing; its
  files may be deleted once no request in it is still queued.
- **`fleet-canonicals` grants each seat its own folder** in the seat's `--settings` at launch, and
  denies Claude Code's file tools every other requester's folder. No settings layer grants the root.
  The runner refuses a request whose `requester` field is not its folder (check `folder`).
- **ACTION:** a seat launched before the apply has no grant for its folder, so its `request` and
  `follow` fail, saying so, until it is relaunched. After the full apply, relaunch every live seat
  from a terminal (`fleet-canonicals refresh <name>` for each, or `down` and `up`), the hub included.
- **Withdrawals:** a withdrawn request's audit line is written by the runner on its next pass. Inside
  a sandbox the hub can no longer withdraw another requester's request.

## 2026-12-05 (a Mac can run the nightly full run: `nightlyAudit`; nothing to do unless a Mac should)

The nightly run of every suite uncached with the mutant tests now runs on macOS too, behind a new
per-machine switch.

- **`nightlyAudit`** (absent is `false`): where `true`, the LaunchAgent
  `local.dotfiles.nightly-audit` deploys and is loaded (by
  `run_onchange_after_load-nightly-audit-agent.sh`), running `tests/apply-suites.py nightly` at
  05:30. To turn it on: `chezmoi init`, then `nightlyAudit = true` under `[data]`, then apply.
  A Mac that leaves it unset gets nothing new.
- **`audit` no longer refuses off Linux.** It runs the suites and the slow-suite declaration check
  as before and skips `verify-task-io` (inotify, Linux only) with one line; the pass recorded in
  `nightly-audit.last` says so. On Linux nothing changes, and a missing `inotifywait` still fails.
- **An alert names where the run's output is:** the unit's journal on Linux, or
  `~/Library/Logs/dotfiles-nightly-audit.log` on a Mac.

---

## 2026-12-05 (the request queue's human-recent hold: kept, 5 minutes, and never for a seat that parked after the prompt; nothing to do)

One behavior change in `fleet-canonicals`' request queue; nothing to do.

- **The human-recent hold is kept and narrowed.** A `down` or `refresh` of another seat waits while
  that seat's last typed prompt is under **5 minutes** old (was 15), and not at all when the seat's
  handoff pointer was recorded (its `# set-at` stamp) after that prompt: the seat parked on what its
  human last said, so `follow` carrying out the park is no longer held. A missing or unstamped pointer
  leaves the hold in place. A held request is stale after `request-max-age` plus the hold's 5 minutes.
  The help text says both; its pinned digest in the suite moved with it.

---

## 2026-12-05 (every repository refuses a commit or push that adds a leftover conflict marker; nothing to do)

Nothing to do. Pull and apply as usual.

Two new configured hooks in `~/.gitconfig`, `hook.conflict-markers-pre-commit` and
`hook.conflict-markers-pre-push`, run `git-conflict-markers` in every repository. A commit whose
staged change adds a conflict-marker line (`<<<<<<<`, `|||||||`, `=======` or `>>>>>>>` at the start
of a line, git's own `--check` finding) is refused, and so is a push of any commit no remote already
holds that adds one. The push half is the one that matters after a rebase: `git rebase --continue`
commits without running pre-commit, which is how a lone `|||||||` line reached this file on
2026-12-04 and was published. Whitespace findings are ignored. A path meant to hold such a line
gives itself `conflict-marker-size=32` in its `.gitattributes`; a repository can turn either half off
with `git config hook.conflict-markers-pre-commit.enabled false` (or `-pre-push`).

## 2026-12-05 (a Claude Code session on a mise machine runs mise's shims first)

Where `miseActive` is set, the settings merge wires a new SessionStart hook, `claude-mise-path-hook`,
into `~/.claude/settings.json`. It puts mise's shim directory at the head of `PATH` for every Bash
command a session runs, through the file Claude Code names in `CLAUDE_ENV_FILE`. Before, a session
started in the background inherited mise's install directories ahead of the shims, so its `node`,
`npm` and `python3` skipped the directory's pinned version and mise `[env]`; a first-party npm
install from the forge registry answered 401 for want of the token that `[env]` binds. Nothing to
do. A session started before the apply keeps its old `PATH` until it restarts, since the hook runs
at session start. A machine with `miseActive` off gets no hook, and an apply there removes an entry
left from when it was on.

**Shims first can shadow a command a privilege tool approves by exact path.** A privilege-management
tool may approve elevation only for one binary's path (`/usr/bin/keytool` under `sudo`, say); a
runtime mise installs can bring a shim of the same name (a JDK's `keytool`), which now comes first
for a session as it already did for a terminal (`~/.zshenv`), and the elevated command is refused.
Call the system path explicitly (`sudo /usr/bin/keytool ...`), or put the system directory first for
that one command (`PATH=/usr/bin:$PATH keytool ...`). `docs/reference/private-layer.md`, "Shell".

## 2026-12-05 (mise decrypts SOPS through the external `sops`; `sopsSecrets` switches SOPS off; the base Brewfile drops age and sops; ACTION for a machine with no SOPS: set `sopsSecrets = false`; for a Mac that uses SOPS: install age and sops from the domain's Brewfile)

age 1.4.0 makes a post-quantum hybrid key (recipient `age1pq1...`) by default, and mise's built-in
SOPS decrypter cannot read a file encrypted to one, so `tests/test-mise-installed.py`, and with it
the apply, failed wherever age 1.4.0 made the test's key.

- **A new mise drop-in, `~/.config/mise/conf.d/20-sops.toml`**, sets `sops.rops = false`: mise
  decrypts through the external `sops` (3.13.3 reads and writes post-quantum keys), with the key
  found as before (`SOPS_AGE_KEY_FILE`, or `SOPS_AGE_KEY_CMD` on macOS). A later drop-in that sets it
  true fails the suite.
- **`sopsSecrets`**, a new per-machine switch, absent meaning `true`: `false` leaves out that drop-in
  and, on Linux, `sops-key-loader`, its unit and `SOPS_AGE_KEY_FILE`, and the suite skips its SOPS
  checks. **ACTION, on a machine whose secrets come from another store:** add
  `sopsSecrets = false` under `[data]` in `~/.config/chezmoi/chezmoi.toml` (or run `chezmoi init`,
  which writes it as `true`, then edit it) before the apply.
- **The base `Brewfile` no longer installs `age` or `sops`.** **ACTION, on a Mac that uses SOPS:**
  install them from the domain's `Brewfile.role` before the apply, or the suite fails naming them. A
  machine that does not use them may remove them (`brew bundle cleanup` offers to).
- **`hook-launcher`** names a fix for the external `sops`'s missing-key error, for `sops` not
  installed, and for the built-in decrypter refusing a post-quantum key.
- **`~/.zshenv` runs `typeset -U` only under zsh**, so a `#!/bin/sh` script that sources it (a git
  hook reading the private layer's exports) no longer prints `typeset: -U: invalid option`.

## 2026-12-04 (the request queue: a seat's own stop is never held; a killed cancel is still recorded; a seat knows its own row in a sandbox)

Four behavior changes in `fleet-canonicals`, its request queue and `fleet-wait`; nothing to do.

- **The human-recent hold** (provisional) no longer holds a seat's request to stop or refresh
  itself, and a request it does hold is stale only after `request-max-age` plus the hold's 15
  minutes, so a hold ends in a late run instead of a stale refusal.
- **A cancel killed partway** (a `follow` whose caller stopped it after the rename that withdrew its
  request) left the request withdrawn with no `cancelled` result and no audit line. Each runner pass
  now records such a request, writing the audit line only when none exists; a cancel writes its
  audit line before its result.
- **A seat recognizes its own row from inside its sandbox.** `down`, `refresh`, `dedupe` and
  `resume` read `CLAUDE_CODE_SESSION_ID`, which Claude Code exports into a session's shell, before
  `CLAUDE_SESSION_ID`, which it does not set there. Before, a seat running one of them on its own
  name did not see that the row was its own.
- **`fleet-wait --ci`**, when it cannot reach CI (inside a sandbox it usually cannot), names
  `ci-trigger wait <run-id>`, run bare in the background, as the way to watch a run.

## 2026-12-04 (`claude-usage-override set` refuses inside a Claude Code sandbox)

`set` now refuses (exit 1, writing nothing) when it runs inside a Claude Code sandbox, recognized by
`SANDBOX_RUNTIME` in the environment or, on Linux, bubblewrap as pid 1. It was documented as a
terminal act but refused only when the sandbox happened to deny the write, so a session given a
write grant on `~/.local/state` could lift every usage throttle itself. `status` and `clear` are
unchanged and run anywhere. Nothing to do; a session that needs an override asks the person who owns
the subscription.

## 2026-12-04 (the domain decides nothing: six per-machine switches replace every `domain` test; ACTION: `chezmoi init`, then set the switches, before the apply)

Every choice the base made by `domain` is now a switch of its own in the `[data]` of the generated
config, never prompted (the machine-data table in `docs/reference/private-layer.md`), and
`tests/test-repo-hygiene.sh` refuses a template that tests `domain` again. `domain` stays as a
prompted label that nothing reads.

| Switch | Absent means | Was |
| --- | --- | --- |
| `machineSnapshot` | `false`: the 15-second process sampler is not deployed | deployed under any domain but `work`; under `work` only where `machineSnapshot = true` |
| `devTls` | `false`: the one-time mkcert step is not deployed | deployed under any domain but `work` |
| `alacrittyConfig` | `true`: `~/.config/alacritty` deploys | deployed under any domain but `work` |
| `imageBump` | `true`: `image-bump` deploys | deployed under any domain but `work` |
| `trustCheck` | `true`: `overlay-doctor` runs Tier W | skipped under `work` |
| `installFoundation` | `true`: `bootstrap-mac.sh` installs missing Xcode tools and Homebrew | installed only under `personal` |

**ACTION, every machine, after pulling and before applying:** run `chezmoi init` (it keeps every
answer and writes each switch with its default), then edit `~/.config/chezmoi/chezmoi.toml` so the
switches keep what the machine had:

- A machine whose `domain` is not `work`: set `machineSnapshot = true` and `devTls = true`.
- A machine whose `domain` is `work`: set `alacrittyConfig = false`, `imageBump = false`,
  `trustCheck = false` and `installFoundation = false` (and `machineSnapshot = true` only if it was
  already set).

Applying before the edit is safe but not silent. A switch that now defaults off stops managing
files already deployed, and they stay where they are. A switch that now defaults on deploys
Alacritty's config and `image-bump` once, and turning it off afterward leaves both in place until
removed by hand. The mkcert step is a `run_once` script that has already run, so setting `devTls`
on an existing machine does not run it again.

---

## 2026-12-04 (a machine can leave suites out of its post-apply: `postApplySkip`; ACTION: `chezmoi init` once)

**ACTION, every machine: `chezmoi init` once after the apply.** It keeps every answer and writes
`postApplySkip = []`; until then each apply warns that the config file template has changed. A
machine that sets nothing runs post-apply as before.

A machine's generated chezmoi config may list suite names under `[data]`, for example
`postApplySkip = ["seam-probe"]`, and post-apply then leaves those suites out on that machine, says
so in its log (`left out by postApplySkip`), and shares the CPUs among the suites that run. A name
that is not a post-apply suite is said and ignored. Pre-apply, `land` and the nightly run are
unchanged. `chezmoi init` keeps the value, as it keeps `skipSkills`.

---

## 2026-12-04 (`up` says where each seat's start spent its time; nothing to do)

Nothing to do. Pull and apply as usual.

After each seat it starts, `fleet-canonicals up` prints `launched <name> checks <s>, checkout <s>,
claude <s>`: its own checks for that seat, the checkout update before the launch, and Claude Code's
`claude --bg` call. An `up` of several seats that slows with each seat started says, from its own
output, which of the three grew. Measured with eight seats under the test harness, `up`'s checks
stayed flat at about 24 ms a seat as live sessions accumulated.

---

## 2026-12-04 (`up` refuses a seat the request queue is about to start; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-canonicals up` (and `init`, which starts through it) refuses a seat that has an `up`,
`refresh`, `resume` or `init` request queued or claimed by the runner, naming the request and
`fleet-canonicals request cancel <id>`; `refresh` refuses the same before it stops the seat. Before, a person's `up` beside such a request started the seat
twice. A queued `down` does not hold a start, and the runner's own verbs are not refused by the request
they serve.

---

## 2026-12-04 (on a Mac with mise, a private `brew shellenv` no longer puts Homebrew's node ahead of mise's; nothing to do)

Nothing to do. Pull and apply as usual; the next login shell has the new order.

On macOS with `miseActive`, `~/.zprofile` put mise's shim directory first and then sourced
`~/.dotlocal/zprofile`, so an `eval "$(brew shellenv)"` there put `/opt/homebrew/bin` first again,
and with it Homebrew's `node` and `python3` ahead of the versions mise selects. `~/.zprofile` now puts
the shims first once more after the private file. Linux, and a Mac without mise, render as before.

---

## 2026-12-04 (a seat's start updates its checkout; `fleet-repo update --batch`; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-canonicals` runs `fleet-repo update --batch --project <the seat's project>` before every
launch, wake and fork, from the seat's launch directory, and shows its lines prefixed `checkout
<name>`. The update never stops a start: a failure, a timeout (180 s) or a missing `fleet-repo` is
said and the seat starts anyway. `fleet-repo update --batch` lets nothing prompt: ssh runs with
`BatchMode=yes` and `ConnectTimeout=15` (added to any `GIT_SSH_COMMAND`, `GIT_SSH` or
`core.sshCommand` already set), and git's terminal prompt and ssh's askpass are off, so a key that is
not loaded fails the fetch at once rather than waiting on a dialog.

---

## 2026-12-02 (pre-apply refuses a worktree whose chezmoi data differs from the checkout's; remove or update it)

**ACTION, only where it fires.** If an apply is refused with "nested chezmoi data would replace the
checkout's", remove each worktree it names (`wt remove --no-hooks --foreground <branch>` from the
source checkout; the branch is kept) or bring its branch up to date with `main`, then apply again.

chezmoi reads a `.chezmoidata.<format>` file and every file in a `.chezmoidata/` directory in every
directory below the source root, not only at the root, and `.chezmoiignore` does not stop it. A file
read later replaces an earlier one's lists, and a worktree under `.claude/worktrees/` is read after
the root's own data, because `.claude` sorts after `.chezmoidata`. So an apply run while a worktree
sat on an older base rendered that worktree's data instead of the checkout's: its sandbox grants
replaced the checkout's, one row short. Nothing reported it until `test-sandbox-grants.py` happened to
run because its own inputs had changed.

The pre-apply hook (`tests/apply-suites.py pre`) now walks the source tree before anything else and
refuses the apply when a nested data file is not byte-identical to the checkout's file at the same
relative path. A worktree cut from the current `main`, or one whose branch did not touch the data,
changes nothing and passes. The check runs on every apply and is not cached, because a worktree is
untracked and no suite's inputs see it appear.

---

## 2026-12-02 (an apply reloads a changed LaunchAgent itself; on a Mac, read what the apply prints)

Nothing to do on Linux. On a Mac, pull and apply as usual, then read the apply's output.

An apply now reloads each base LaunchAgent whose plist it changed, where before launchd kept the old
definition until someone reloaded it by hand. `run_onchange_after_reload-launchagents.sh` runs
`launchagent-status reload --changed` for the request runner, the session snapshot and the tmux
server, and the machine-snapshot loader goes through the same verb. It carries each plist's hash as
rendered, so a change of data alone (switching `miseActive` on) reloads the agents too.

- **An agent that is not loaded stays unloaded.** Its owner loads it once, now with
  `launchagent-status reload <label>`, which also records the load.
- **The tmux server is reloaded only when it has no sessions**, because a reload ends the server and
  every session in it. Otherwise the apply ends with a `STALE:` line and the command, to run from a
  terminal outside tmux at a convenient time.
- **The first apply after this runs the new script on every Mac**, changed plist or not, since chezmoi
  has not run it before. It reloads the request runner and the snapshot where they are loaded,
  waiting out a pass in progress, and records each load. A Claude Code session the request runner
  started before then keeps the runner's old environment until that session is refreshed.

`launchagent-status` now reports `STALE` for a loaded agent whose plist changed since `reload` loaded
it, and `apply-status` lists it on its `agents` line. launchd keeps no copy of the plist it read, so
an agent loaded any other way has no record, and the report says current or stale is unknown; one
`launchagent-status reload <label>` gives it one. `tests/test-launchagent-reload.py` refuses a base
LaunchAgent that neither loader reloads.

---

## 2026-12-02 (the macOS LaunchAgents keep `/usr/sbin` and `/sbin` on PATH; **ACTION** on a Mac: reload the loaded agents)

**Superseded by the entry above for any Mac that applies it**, including one that applied this entry
first: that apply reloads the request runner and the snapshot itself. Only a tmux server with
sessions open still needs the reload below, with `launchagent-status reload local.dotfiles.tmux-server`
from a terminal outside tmux.

**ACTION, macOS only.** The apply rewrites the three agent plists that set their own PATH
(`local.dotfiles.fleet-canonicals-requests`, `local.dotfiles.fleet-canonicals-snapshot`,
`local.dotfiles.tmux-server`), but nothing reloads them, and launchd keeps running the old
definition until it is reloaded. After the apply, for each of the first two that `launchctl list`
shows as loaded:

```sh
launchctl bootout gui/$(id -u)/local.dotfiles.fleet-canonicals-requests
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist
```

(and the same with `fleet-canonicals-snapshot`). The tmux server, if loaded, is reloaded the same
way with `local.dotfiles.tmux-server`, but its `bootout` ends the server and closes every tmux
session, so save their work first or leave it for a convenient time; until then a new pane still
gets `/usr/sbin` from the login shell's `path_helper`, and only what tmux runs itself lacks it.

Why: a PATH set in a plist replaces launchd's default (`/usr/bin:/bin:/usr/sbin:/sbin`) rather than
extending it, and these three ended at `/usr/bin:/bin`. A Claude Code session the request runner
launches inherits that PATH, and so does every tool it runs; Playwright failed there on a Mac for
want of `/usr/sbin`. A login shell got the directories back from `path_helper`, which hid the gap
from a terminal. `tests/test-mise-path.py` now refuses an agent PATH missing any of the four.

---

## 2026-12-02 (`fleet-repo update` holds a checkout it could change under someone; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-repo update` no longer moves a checkout or worktree that has uncommitted changes to tracked
files, an operation in progress, an `index.lock`, a detached HEAD, a branch other than the declared
one, or commits of its own. Before, a fast-forward-only merge moved a dirty tree whenever its changes
missed the incoming files. Each held tree gets a line saying why and how far behind it is. A hold is
not a failure, so a diverged tree now exits 0 where it exited 1; the exit is 1 only when something
failed (a fetch, a missing worktree or upstream, a fast-forward git refused). `update --all` runs
every repository `check` examines that is cloned on the machine, and one failure does not stop the
rest.

---

## 2026-12-02 (every suite hashes `DOTFILES_SUITE_SESSION`; one cold pre, nothing to do)

Nothing to do. Pull and apply as usual.

Every suite target now hashes a third variable, `DOTFILES_SUITE_SESSION`, beside `SANDBOX_RUNTIME`
and `RUN_MUTANTS`. A runner that records passes from a session unlike a terminal's (a CI job in a
machine's desktop session) sets it, so its passes, written to the cache every checkout of the
repository shares, never replay in an apply's run, and the reverse. An apply, a commit and a session
leave it unset. Adding an input changes every suite's hash once: the first pre after this apply runs
every suite, as on a fresh machine, and is held to the cold budget.

---

## 2026-12-02 (`verify-task-io` re-traces a read gap; nothing to do)

Nothing to do. Pull and apply as usual.

`verify-task-io` cannot tell which process read a file, so a read by another process during a trace
(a session's shell in the checkout, a dotfiles apply walking the source) was reported as the traced
target's undeclared read. A target with a read gap is now traced a second time; a read gap that does
not recur is reported `UNREPRODUCED` and the run exits 2 (untrusted) instead of 1, unless a confirmed
gap is also found. So the nightly audit and `land check` can now end untrusted where they used to end
with a gap: re-audit the named target alone, on a quiet checkout. A target with a read gap takes
twice as long to audit; a clean one is traced once, as before.

---

## 2026-12-02 (`claude-project-settings apply` warns about an inert grant; nothing to do)

Nothing to do. Pull and apply as usual.

On a machine whose managed settings make the sandbox admin-required (`allowUnsandboxedCommands: false`
or `allowManagedDomainsOnly: true`), Claude Code ignores the sandbox grants in a repository's settings
files. `claude-project-settings apply`, which a private layer's apply runs, now says so on stderr for
each file whose declaration holds an `allowWrite` or `excludedCommands` entry, and names where the
grants belong: the user settings (every seat) or the seat's launch file (one seat). The files are
still written and the exit status is unchanged. Seeing the warning in an apply means the same
grants show as `INERT` in `sandbox-grants check`; moving them is the step `docs/reference/sandbox-grants.md`
describes. A machine without managed settings sees nothing new.

---

## 2026-12-02 (`.claude/worktrees` becomes a btrfs subvolume; nothing to do)

Nothing to do. Pull and apply as usual. A new tool, `worktrees-subvolume`, and a new worktrunk hook.

On btrfs, a standard clone's `.claude/worktrees` is now made a subvolume of its own, so a snapshot
of the directory holding the clone leaves the worktrees out (it holds an empty directory there).
Worktrees are created and removed many times a day, each with its own dependency install, and every
snapshot taken while one was alive kept its space pinned until that snapshot expired. **What that
gives up:** uncommitted work in a worktree is no longer restorable from those snapshots; commit at
every checkpoint.

- **worktrunk's `[pre-switch]`** gains a `worktrees-subvolume` entry: before a new worktree exists, an
  absent or empty `.claude/worktrees` becomes a subvolume. It runs on every switch, does nothing off
  Linux, off btrfs or in a bare container's checkout, and never blocks the switch.
- **`fleet-repo clone` and `update`** do the same for a standard clone, before any declared worktree
  is created; a failure is a NOTE.
- **A `.claude/worktrees` that holds a worktree is left as it is**: a live worktree is never moved.
  It converts the first time it is found empty. `worktrees-subvolume --check <repo>...` shows where
  each repository stands. Claude Code's own worktrees (EnterWorktree, a subagent's) use the same
  directory, so they land in the subvolume once it exists.
- Off btrfs (macOS's APFS among them) nothing changes. It needs `btrfs-progs`; without it the hook
  prints a warning and the worktree is made in a plain directory as before.

## 2026-12-02 (`test-fleet-repo.sh`'s `fleet-decl` stand-in runs Python; nothing to do)

Nothing to do. Pull and apply as usual.

The suite put a `fleet-decl` on `PATH` that ran the tool as `sh <file>`. `fleet-decl` is Python with no
shell launcher, so that stand-in would run its source as shell, where an `import` line starts
ImageMagick's screen grabber (`/usr/bin/import`), which waits for a mouse click. No case reaches it
today (a stand-in that exits 99 left all 178 cases passing), so nothing hung; it now runs `python3`.
No other suite launches a launcher-less Python tool as `sh <file>`.

## 2026-12-02 (`wt-config-gen`'s parse check no longer starts Claude Code; nothing to do)

Nothing to do. Pull and apply as usual.

`wt-config-gen` checks its result with worktrunk's own parser, `wt config show`, before replacing the
live config. The text form of that command also probes the installed shells and runs `claude plugin
list --json`, which starts Claude Code and contacts Anthropic's API and a telemetry intake: 28 process
launches on worktrunk 0.83.0, and two refused connections inside a sandbox. The check now runs `wt
config show --format json`, which parses the same file without either probe: 6 launches. On a
malformed file (a syntax error, two wrong value types) both forms exit 1 with the same message, and
the suite's "a result worktrunk cannot parse is refused" case passes unchanged. A new case records
every `claude` launch through the suite's stub and fails if the tool starts one (seen red with the text
form restored).

## 2026-12-02 (the suites launch the ported Python tools with `python3`; nothing to do)

Nothing to do. Pull and apply as usual.

Eleven tools (`claude-project-settings`, `claude-trust-check`, `context-footprint`, `fleet-repo`,
`git-ai-coauthor`, `git-staged-run`, `kb`, `skill-externals-sync`, `wt-config-gen`, `wt-fetch-base` and
`setup/overlay-doctor`) keep a line-2 shell launcher so `sh <file>` still works, and a test suite that
ran them as `sh <file>` paid two process launches (sh, then python3) where `python3 <file>` pays one.
On a managed Mac each launch costs about 14 ms of CPU. The suites of those tools now run them with
`python3`, including through the shim scripts and helper functions that wrapped `sh`, and exactly one
case per tool still runs it as `sh <file>` and says in a comment that it is the launcher's coverage
(`test-git-staged-run.py` and `test-wt-fetch-base.sh` gained that case; the other suites turned one
existing case back into it). Measured with `launch-count` over the 22 suites that launch them,
the suites' successful execs fell from 15,229 to 14,535 (tool-attributed ones from 6,840 to 6,136; the
`test-kb-*` suites roughly halve their tool launches, `test-claude-project-settings.sh` goes from 282
to 155), every suite passing before and after with the same cases plus the two added. No tool changed.

## 2026-12-02 (`seam-probe --attended`, an early BLOCKED, and more policy sources; nothing to do)

Nothing to do. Pull and apply as usual.

`seam-probe run`, `red` and `verify` take `--attended`, for a person at the terminal who answers a
session's permission prompts with `claude attach <id>`. On a machine whose policy ignores a probe
session's own permission rules, the preflight then warns instead of refusing, each session first read
`blocked` is announced on the terminal, and each wait and the case-script timeout run
`SEAM_PROBE_ATTENDED_FACTOR` (default 3) times longer; the ledger, `summary.txt` and `verified.jsonl`
record it, and the seen-red key is unchanged. Unattended, a `wait mark` now ends with BLOCKED as soon as a
session reads blocked on two reads `SEAM_PROBE_BLOCKED_GRACE` seconds (30) apart, instead of waiting out
its timeout. The preflight also reads the server-managed settings cache (`remote-settings.json`; a 0-byte
placeholder is absent), the macOS configuration profile (best effort, unverified) and, for the `real`
regime, the user's own `settings.json` for `disableBypassPermissionsMode`. Pointing
`SEAM_PROBE_MANAGED_SETTINGS_DIR` at an empty directory is no longer the way for a person to run anyway.

## 2026-12-02 (`fleet-canonicals` finds a listed session's process in the pid records; nothing to do)

Nothing to do. Pull and apply as usual.

Claude Code 2.1.330 and later list each session as `cwd, id, kind, name, sessionId, startedAt, state`: no `pid`.
`fleet-canonicals` still read one, so `down`, `refresh` and `dedupe` passed no pid to the stop (they deleted the row
and left the process running), the guards that keep a verb off the session it runs inside found nothing, `down`
skipped its handoff gate for a listed row, and `resume` could not tell a live session from a stopped one. The
process behind a row is now the live pid record (`~/.claude/sessions/<pid>.json`) with the row's `sessionId`, taken
only while the process is the one the record was written for (its start time matches). The session the tool runs
inside is found by `CLAUDE_SESSION_ID`, or by the pid record of an ancestor process, and its row is left alone
even when the process cannot be seen. A row that still carries a `pid` (older Claude Code) is read as before.

---

## 2026-12-02 (`seam-probe verify`; `nested-grants` reads a placeholder race as INCONCLUSIVE; nothing to do)

Nothing to do. Pull and apply as usual.

`seam-probe verify SUITE CASE` runs a case's red and its run back to back and refuses (exit 3, naming both
versions) when Claude Code or worktrunk changed at any read, which an auto-update between a person's `red` and
`run` did. `red` now prints the verdict a plant turned the case into, `RED (VOID, as the plant expects)`. In
`shared-repo-seats` / `nested-grants`, a cell that fails with `bwrap: Can't open source` or `Can't find source
path` (a protected-path placeholder racing between sessions of one repository) is INCONCLUSIVE with that cause,
not a refusal, and the done mark is issued twice so one race on it is retried. The case script changed, so its
seen-red record reads NOT-SEEN-RED until `seam-probe verify shared-repo-seats nested-grants` runs, from a plain
terminal.

---

## 2026-12-01 (`fleet-canonicals resume` wakes a stopped session in place and never forks by default; nothing to do)

Nothing to do. Pull and apply as usual.

Measured on Claude Code 2.1.325: `claude --bg --resume <full session UUID> "<prompt>"` with no other flag, run
from the session's recorded directory, continues the SAME session id of a stopped background session with its
saved launch options (model, `--settings`, added directories). Any flag passed with it starts a COPY under a new
id that carries only those flags, and so does a resume of a live session. `fleet-canonicals resume <name>` now
does exactly that and nothing else: no `claude attach`, no fork fallback. It refuses a seat whose recorded
directory is unknown or gone, counts the wake done only when the same id is listed with a process again, and
reports a new id instead as a copy (exit non-zero, nothing closed). `--fork` stays as the deliberate copy and now
carries every option `up` passes, the declared `--model` included (the old fork left it out, so a copy ran without
the seat's model); `up` and `--fork` build their arguments in one function. A queued `resume` runs
`fleet-canonicals resume` instead of `claude respawn`, and `request resume --message TEXT` is accepted and reaches
the woken session's prompt, as it does for `refresh`. `FLEET_RESUME_WAIT` (seconds, default 30 for a wake, 40 for a
fork) overrides how long `resume` waits for the session.

---

## 2026-12-01 (`git-ai-coauthor` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`git-ai-coauthor`, the `prepare-commit-msg` hook that adds a Claude co-author trailer to commits made from a
Claude Code session, is now a Python tool (standard library, loads on Python 3.9), and `~/.gitconfig` starts it
directly (`command = "$HOME/.local/bin/git-ai-coauthor"`, no `sh`); an older wiring that runs
`sh git-ai-coauthor` keeps working. The message file it leaves, its exit status and its opt-out
(`ai-coauthor.enabled false`) are the same. It runs on every commit: a call that adds the trailer launched 10
programs (`grep` 4, `git` 2, `tail` 2, `sed`, `sh`) and now launches 4 (`git` 2, the interpreter and its
launcher); a commit outside a session, or one with a trailer already, launches only the interpreter. The git
calls that remain are the opt-out lookup and `git interpret-trailers`, which places the trailer.

---

## 2026-12-01 (the status line records each session's context window; `fleet-canonicals status` uses it; nothing to do)

Nothing to do. Pull and apply as usual. `statusline-command.sh` now writes the context-window size Claude Code
passes it to `$XDG_STATE_HOME/claude-context-window/<session id>` (one small file per session, written only
when the value changes, so a steady render launches no extra process), and `fleet-canonicals status` measures a
seat's context against that recorded value first, then a `[1m]` launch model, then the `context-window` key.
A machine that set `context-window` by hand can keep it: it is now the fallback for a seat whose status line has
not rendered yet. `fleet-canonicals clean` also removes the recorded files of sessions that are gone.

---

## 2026-12-01 (`wt-fetch-base` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`wt-fetch-base`, the pair of worktrunk hooks that start a new worktree from a freshly fetched base, is now a
Python tool (standard library, loads on Python 3.9). Worktrunk's configuration calls it by name, so nothing
there changes; the command line, the messages on stderr, the exit statuses and the opt-in (`fetch-base.enabled`,
`fetch-base.fallback`) are the same, and an older caller that runs `sh wt-fetch-base` keeps working. A creation
(`pre-switch`, then `pre-start` with the base fetched and the branch moved) launched 46 programs and now
launches 27: `pre-switch` went from 17 to 11 and `pre-start` from 29 to 16 (the interpreter's own two
included; git 31 times, down to 17; `date`, `grep`, `sed`, `tail` and the nested `bash` are gone), and a hook on a
machine that is not opted in launches git once, where it was twice. The 29 cases of its suite launched 612
tool processes and now launch 405 (the suite gains four cases). Differences,
at the edges: the short hashes in its messages come from `git log --format=%h`, as `git rev-parse --short` gave
them; a remote's existence is read from the configuration as `git remote` reads it.

---

## 2026-12-01 (`skill-externals-sync` is Python now; nothing to do)

Nothing to do. Pull and apply as usual. Same interface, messages and exit statuses; every machine that applies
has `python3`. The file starts with the same shell launcher line the other ported tools carry, so a caller that
still runs `sh skill-externals-sync` works. It still needs the Go `yq` to read the list, as before. A run that
changes nothing went from 13 process launches to 4; installing one skill, from 24 to 10 (the clone's own `git`
helpers included).

---

## 2026-12-01 (`claude-trust-check` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-trust-check`, which lists the manifest directories whose Claude Code workspace-trust prompt is
unaccepted (it runs once per apply and `fleet-canonicals request` calls it for `--names-only`), is now a
Python tool (standard library, loads on Python 3.9). The command line, output, exit
statuses (0, 1, 2, 3) and the rule that it only reads Claude Code's state are the same; `sh
claude-trust-check` keeps working. It reads the trust state with `json` instead of `jq`, groups roots in
process, and finds a directory's trust root from the `.git` file or directory when that answers (a plain
clone, a worktree, a bare container), asking `git rev-parse` only where it does not (no `.git` at the
path, a link, another owner's directory, a `GIT_DIR`-style variable). One real call went from 65 tool
launches to 11; the 31 cases of its suite went from 589 to 297 (git from 40 to 1). It still starts
`fleet-decl --values` three times, once per key it reads, because that tool takes one key per call. `jq`
is no longer needed by it, and `--help` no longer names it among the causes of exit 2.

---

## 2026-12-01 (`fleet-canonicals request`: a hold while a human prompted, and `--message`; both provisional; nothing to do)

Nothing to do. Pull and apply as usual. Both behaviors are provisional, each one self-contained so the
operator's later answer is a keep or a small revert. Behavior changes:

- The request runner holds a `down` or `refresh` while the target's last typed prompt is under 15 minutes old
  (`HUMAN_RECENT_SECONDS`). The request stays queued with a `waiting` result ("a human prompted '<name>' 5m ago;
  held until the prompt is 15 minutes old") and is checked again each pass. No session field says a human is
  attached, so the prompt's age stands in for one, to be replaced if such a signal appears. A prompt counts when it
  is a main-thread `user` entry that is not meta, not a tool result and not a tagged system entry (cross-session
  message, task notification, command output). Where the transcript cannot be read, nothing is held. A request is
  still refused as stale after `request-max-age` (10 minutes by default), so a hold longer than that ends in a
  refusal rather than a late run.
- `fleet-canonicals request refresh <name> --reason TEXT --message TEXT` carries a message (at most 2000
  characters; longer is refused with exit 2, never cut) into the prompt of the session the runner launches,
  after a line "Message from <requester>:". The message is recorded in the request, its result and its audit line.
  `--message` on any other verb is refused with exit 2, `resume` included: the queue resumes with `claude respawn`,
  which takes no prompt. The help text names both behaviors, and its pinned digest in the suite moved with it.

---

## 2026-12-01 (`memory-doctor` reads a UTC timestamp as UTC on macOS; nothing to do)

Nothing to do. Pull and apply as usual.

On macOS, `memory-doctor usage` read each read-log timestamp's trailing `Z` as local time, as the shell
version's BSD `date -j -f` did, so west of Greenwich every log age came out short by the local offset: a log
exactly 14 days old read as 13, and the observation window's boundary was a day late. A trailing `Z` is now UTC
on every platform. The suite checks the Mac's branch on any machine (the tool loaded with its platform set to
darwin, in a zone west of UTC). It surfaced as a refused pre-apply run on a Mac, where the boundary cases the
port added failed.

---

## 2026-12-01 (`fleet-canonicals request cancel`, and `follow` withdraws its request when interrupted; nothing to do)

Nothing to do. Pull and apply as usual. Behavior changes:

- New verb `fleet-canonicals request cancel <id|name> [--as REQUESTER]` withdraws a request the runner has not
  picked up. A name with several queued requests lists their ids and cancels none. Its own requester may cancel,
  and so may a requester in `request-any`; a request already running or served is refused, naming its state.
  The request moves to `<id>.cancelled.json`, the result file says `cancelled` (by whom, when) and the audit log
  gets a line (a cancel does not count against the rate limits). The runner claims a request by renaming it and
  cancel does the same, so a cancel and a claim can never both succeed; a runner that finds its request withdrawn
  leaves it alone.
- `follow`, on SIGINT or SIGTERM while it waits for the result, withdraws the request it queued ("withdrawn:
  follow was interrupted"), prints one line and exits 128 + the signal. A request the runner had already claimed
  is left to run, and `follow` says so. A `follow` that finds its request cancelled by someone else reports
  `cancelled` and exits 1.
- `dedupe` was reported to exit non-zero when a target has no pid. It does not: an exited session's row has an id
  and no pid, there is nothing to signal, and the row is closed with exit 0 (a test now pins that).

---

## 2026-12-01 (`fleet-canonicals` and `wt-config-gen`: seven deferred defects fixed; nothing to do)

Nothing to do. Pull and apply as usual.

The shell-to-Python ports of these tools kept seven known defects so that the ports changed no behavior; they
are fixed now, each with a test that failed before its fix. Behavior changes:

- `fleet-canonicals-queue` and `fleet-canonicals` no longer read a `fleet-decl` that failed (a timeout, exit
  124, or a missing tool, exit 127) as "not a canonical the fleet record declares" or "no canonicalIdentity
  declared"; `up`, `list`, `refresh`, `init` and a request's declared-here check say
  "fleet-decl failed (exit N)". Exit 1 (not declared) and 2 (unreadable record) read as before.
- `place`, when another process holds the notes repository's `index.lock`, retries the `git add` and `git
  commit` five times, a second apart. If the lock outlasts that it removes the copies it made (a
  re-placement gets its committed bytes back), unstages them, names the lock and exits non-zero, so a later
  `place` places the handoff instead of reporting "placed nothing". `FLEET_PLACE_LOCK_STEP` shortens the pause.
- A command inside a Claude Code sandbox now reads as sandboxed when `SANDBOX_RUNTIME` is set in its
  environment, as well as under Linux bubblewrap (pid 1 named `bwrap`). Verified on Linux only; on macOS it is
  unverified until read on a Mac.
- A listed pid of 0 or 1 is never signaled (`kill 0` reaches the caller's own process group, and 1 is init):
  `down`, `dedupe`, `refresh` and the like print that no signal was sent. A pid record naming 0 or 1 never
  reads as a running session.
- One unparseable file in the usage cache (`${XDG_RUNTIME_DIR:-/tmp}/claude-usage/`) is skipped, where it
  used to make the whole cache read as holding nothing (`wait-for-reset` and `resume-at` then found no reset
  time); the valid files still decide.
- `wait-for-reset` and `resume-at` accept `--at @N` (epoch seconds, a sign and a fraction allowed, a fraction
  taken down to the second below as GNU `date` does) without launching `date`, so it works on a Mac.
- `wt-config-gen --help` no longer ends with a stray `_TMP=` line.

---

## 2026-12-01 (`git-staged-run` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`git-staged-run`, the helper every commit gate runs through, is now a Python tool (standard library,
loads on Python 3.9). The command line, output text, exit statuses and recovery rules are the same:
unstaged edits are set aside for the command and put back whatever its result, a patch that cannot be put
back is kept and named, and the tripwire still refuses a gate that changed the shared config, HEAD, the
current branch's commit or the set of paths in the index. Its two callers, `run-repo-gates` and
`install-test-gate`, now start it directly instead of through `sh`; an older caller that still runs
`sh git-staged-run` keeps working. A call on a clean tree launched 19 programs and now launches 8 (git 5
times, down from 12; `mktemp`, `rm` and `sed` are gone; the 8 count the interpreter's two and the command
itself, `true` in the measurement, which the shell ran as a builtin), and with an unstaged edit it went from
21 to 10. The 21 cases of its suite launched 506 tool processes and now launch 235 (the suite gains four
cases, which the old script passes too). Differences, at the edges: a command that cannot be found is
reported as `git-staged-run: NAME: command not found` (exit 127, as before) where the shell named its
script and a line, and a command that cannot be run says `Permission denied` where the shell said `Is a
directory`; and the lines the tripwire prints for a changed config come from Python's line diff rather
than `diff`, which can order a moved line differently.

---

## 2026-12-01 (`claude-project-settings` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-project-settings` is now a Python tool (standard library, loads on Python 3.9). Its subcommands,
flags, exit statuses, output, environment variables and the files it writes are the same, and the files
are byte for byte what `jq .` printed (checked against jq 1.8.2 only, and the JSON code follows it: key order, `1.0` kept as `1.0`, `1e3`
printed `1E+3`, control characters escaped, mode 0600). `jq` is still required: the tool refuses to run
without it, and it launches `jq`, `mkdir` or `mktemp` only to print their own error text when a merge or a
write fails, or to print a number only `jq` can (an exponent of seven digits or more, `Infinity`, `nan`).
One `check` of a fixture with four settings files launched 59 programs and now launches 6 (the tool's own
start, the interpreter, one `yq` for the whole record, and one `git` per seat directory); an `apply` that
writes four files launched 79 and now launches 6; its suite launched 1,164 tool processes and now launches
282. Differences, all at the edges: a live settings file over about 128 KiB used to fail every `check` and
`apply` with the shell's "Argument list too long" and now merges; bash's own warning for a NUL byte in a
string, which named the old script and its line, is gone; and with `HOME` unset the old script died on
`set -u` with bash's text.

---

## 2026-12-01 (`context-footprint` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`context-footprint` is now a Python tool (standard library, loads on Python 3.9) with the same flags,
exit statuses, lines of output, environment variables (`CONTEXT_BUDGET_TOKENS`, `CONTEXT_BYTES_PER_TOKEN`,
`CONTEXT_FOOTPRINT_HOME`, `_ROOT` and `_STATE`) and state file. Every figure is the same: sizes are bytes
read, token figures and shares truncate toward zero, and `@imports` are followed the way they were. One
call against a fixture with twenty skills and a plugin hook launched 124 programs and now launches 3
(the tool's own start, the interpreter, and the plugin's hook, which is run to measure what it injects);
its suite launched 2,414 tool processes and now launches 132. Differences,
all at the edges: a `CONTEXT_BUDGET_TOKENS`, `CONTEXT_BYTES_PER_TOKEN` or state-file total that is an
arithmetic expression (`2+3`) used to be evaluated by the shell and is now refused like any other
non-integer; the shell's own error lines (its script path and line number, `awk`'s warning for a state file
that is a directory) are replaced by this tool's one-line messages; a plugin cache path containing `&` no
longer changes the hook's measured size; and a relative `CONTEXT_FOOTPRINT_ROOT` no longer loops forever.

---

## 2026-12-01 (`memory-doctor` is a Python tool; nothing to do)

Nothing to do. Pull and apply as usual.

`memory-doctor` now runs as Python (standard library only, loadable on Python 3.9) instead of bash. Its
subcommands, flags, exit statuses, output and the order of what it prints are the same, and it still writes
nothing: every file is read in the process rather than through `grep`, `awk`, `sed`, `sort` and `stat`
children. The only children left are `register list` (once per register) and `fleet-decl` (the canonicals,
then each one's launch directory), and `date -d` for a timestamp that is not one of the four plain shapes.
In the test fixture the suite's tool launches fall from 1,358 to 137, and a `report` over a small fixture store from 1,725 to 15. A script that
ran it as `bash memory-doctor` should run it by path.

---

## 2026-12-01 (`wt-config-gen` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual; the apply re-runs the tool, because its source is hashed into the
regeneration trigger.

`wt-config-gen` is now a Python tool (standard library, loads on Python 3.9) with the same arguments, exit
statuses, environment variables, messages and generated file, byte for byte; a refusal still leaves the old
file, and a write is still a rename. It loads `fleet-decl` in process, so the manifest is parsed by one `yq`
for the whole run, and it starts a process only for worktrunk's own parse of the result. In the test fixture
of three projects one run launched 84 tool processes and now launches 10 (one is the tool, one `yq`, the
rest are `wt` and what `wt` starts); with twenty projects, 342 and 10. One difference: where the shell
version's own utilities (`cp`, `mkdir`, `mktemp`, `sed`) printed a line about a file-system failure, the tool
prints its own line, and an output path that is a directory is now refused (the shell version moved the file
inside it and reported success).

---

## 2026-12-01 (`fleet-canonicals` has no bash body any more; `FLEET_CANONICALS_SH` is gone; nothing to do)

Nothing to do. Pull and apply as usual.

`help` (and `-h`, `--help`, no argument, an empty one) and an unknown word now run in the Python entry point
too, so `~/.local/bin/fleet-canonicals` is the whole tool, apart from the request queue file beside it, which
it still loads as a module. Help prints the same usage on stdout and exits 0; an unknown word prints it on
stderr and exits 2; nothing else about any verb moved. The old script is removed from the source, and the
apply deletes the copy it left on each machine, `~/.local/share/fleet-canonicals/fleet-canonicals.sh` (a
line in `.chezmoiremove`). `FLEET_CANONICALS_SH`, which named another body, and `FLEET_CANONICALS_ARGV0`,
which the entry point set for it, no longer mean anything: a script of your own that set either can drop it.

---

## 2026-12-01 (`fleet-canonicals resume` and `resume-at` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`resume` and `resume-at` now run in the Python entry point instead of the bash body behind it, so no verb
that does work uses the body any more (only `help` and an unknown word still do). Flags, exit statuses,
lines of output and the order of what happens are the same: a live session is never touched, a stopped one
is woken in place with `claude attach`, a fork is made only when there is nothing to wake or `--fork` asks
for it, and a fork closes the rows it came from only after the new session is listed. The launched `claude`
gets the same arguments, working directory and environment as before (the launch fragment, Remote Control,
the seat's settings and temporary root). In the test fixture one `resume --dry-run --fork` launched 39 tool
processes and now launches 4; a wake, 24 and now 8; a fork, 59 and now 11; `resume-at` with a past time (it
then runs `up`), 305 and now 18. One difference: `resume NAME --prompt` with no text after it used to spin
forever, and now takes an empty prompt (the default one is used). Two more are shell artifacts: the `_`
variable that bash sets in the environment of the command it runs is no longer in the `claude attach` a wake
runs, and a non-numeric reset time in the usage cache gets this tool's own message instead of a line from
bash. A `resume-at` already waiting keeps the old code until it exits.

---

## 2026-12-01 (`claude-context-probe` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-context-probe`, with `--fleet`, `--fleet-dir` and `--keep`, is now a Python tool (standard library,
loads on Python 3.9) in the same flags, exit statuses, lines of output and `CLAUDE_CONTEXT_PROBE_*` variables.
One context run against a stub `claude` launched 111 programs and now launches 27: the shell version ran
`grep`, `sed`, `head`, `mkdir`, `tr` and `cat` for every file it planted and every verdict it read, and those
are now done in process. What still launches is `git` (building the three repository shapes it measures) and
`claude` itself. The `--fleet` checks poll and parse the `agents --json` listings in process, so a poll's wait
is a sleep rather than a launch. Differences, all at the edges: the shell's own diagnostic lines for a
`--fleet-dir` it cannot enter, and for a directory named as the managed settings file, are gone; `mktemp`'s
failure message is now the tool's own, quoted with plain quotes; a listed pid of 0 or below is never sent a
signal (the shell's `kill` would have signaled a process group); and a SIGTERM or Ctrl-C during `--fleet` ends
the run at once rather than after the child that was running. A probe already running keeps the old code until
it exits.

---

## 2026-12-01 (`fleet-canonicals` finds a seat's transcripts when its launch directory has `..`; nothing to do)

Nothing to do. Pull and apply as usual.

A seat whose declared launch directory contains `..` or a symbolic link (for example `../.local/share/chezmoi`
under the fleet root) had its transcript directory looked up under the unresolved path, which never exists, so
`up`'s freshness check refused the seat. The Python verbs (`up`, `init`, `refresh`, `down`, the handoff gate) now
name the directory the way the operating system resolves a working directory: `..` collapsed, links followed.
`resume` and `resume-at` still use the bash body and keep the old lookup until their port.

---

## 2026-12-01 (`fleet-canonicals up`, `start`, `init` and `refresh` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`up` (and its spelling `start`), `init` and `refresh` now run in the Python entry point instead of the bash
body behind it, with their launch helpers, and `refresh` and `up` call the Python handoff gate. Flags, exit
statuses, lines of output and the order of the stop and the start are the same. In the test fixture one `up
--dry-run` launched 125 tool processes and now launches 7; one `up`, 154 and now 9; one `refresh`, 165 and now
18. The launched `claude` gets the same arguments, the same working directory, the same environment (the
launch fragment's variables, the seat's settings merged with the temporary root) as before. `resume`,
`resume-at` and the other verbs still use the bash body. Two differences carry over from the gate's port: a
transcript holding a raw NUL byte is now read as text, and the shell's own diagnostic line before the tool's
two lines is gone when the stub handoff cannot be written. A `refresh` already running keeps the old code until
it exits.

---

## 2026-12-01 (`kb` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`kb` is now a Python script (standard library only, loads on Python 3.9) with every subcommand, flag, exit
status, line of output and generated file unchanged: the index, the projections, the hook `install-hooks`
writes and a renamed record come out byte for byte as before, so no KB needs to regenerate anything and no
installed hook needs re-installing. On a 40-record fixture `kb lint` launched 1,455 tool processes and now
launches 2 (the interpreter and the script), `kb index` 1,122 and `kb project` 238; the shell version ran
`awk`, `sed`, `grep`, `tr` and `sort` several times per record. The twelve `kb` suites launched 6,262 tool
processes and now launch 451, most of them the `sh <file>` the suites start the tool with (line 2 of the
file hands that form to Python). Four differences, all at the edges: a failure of the file system (an
unwritable directory, a file that is not a directory) is reported as `kb: <reason>: <path>` where the shell
utility's own line was, with the same exit status; an edge target that begins with `-` is now reported as
dangling (the shell version handed it to `grep` as an option, which hid every target after it); an
arithmetic fault from a `kb.toml` cap written with a leading zero (`08`) or as `0` prints one `kb:` line
where bash printed its own; and a `KB_DATE` holding `|` or a newline, used with a `.templates/` override,
still fails with exit status 1 and still leaves the new record empty, but the message is kb's rather than
`sed`'s. A `kb` already running keeps the old code until it exits.

---

## 2026-12-01 (`seam-probe` on a machine with managed-only permission rules; nothing to do)

Nothing to do. Pull and apply as usual.

On a machine whose managed settings set `allowManagedPermissionRulesOnly: true` or disable bypass mode, a
probe session's own permissions are ignored, so a command the sandbox does not auto-allow waited on a
prompt nobody answered and every arm ended INCONCLUSIVE. `seam-probe run` and `red` of a case that starts
sessions now read the managed settings first (`/etc/claude-code` on Linux, `/Library/Application
Support/ClaudeCode` on macOS) and refuse with the file, the key and what a person can do instead;
`SEAM_PROBE_MANAGED_SETTINGS_DIR` names another directory, and an empty one skips the check. A wait for a mark
that finds a session in state `blocked` reports BLOCKED and the command it has no result for. The
`builtin-worktrees` suite no longer uses a `git -c` commit or a deny rule in `--settings`: its commits are
plain `git commit` (the fixture repository's own config switches signing off) and its `enter-denied` plant
is now `enter-blocked`, a file where the worktree would go. Their case scripts changed, so the seen-red
records of `builtin-worktrees` read NOT-SEEN-RED until `seam-probe red builtin-worktrees enter-exit` and
`... subagent` run again, from a plain terminal. `seam-probe trust` marks a fixture a first run has not yet
built.

---

## 2026-12-01 (`fleet-canonicals down` and its handoff gate run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`down` (and its spelling `stop`) now runs in the Python entry point instead of the bash body behind it, with
the handoff gate it runs, in the same flags, exit statuses and lines of output. One call of `down --dry-run` on
a seat that parked correctly launched 69 tool processes and now launches 6 (the shell version ran `jq`, `date`,
`ps`, `grep` and `head` once per check, per transcript and per ancestor); the gate reads the transcripts in
process. `refresh`, `up`, `resume` and the other verbs that run the gate still use the bash body's copy until
the launch path moves. Three differences, all at the edges: a transcript holding a raw NUL byte was skipped as
binary by `grep` and is now read as text (the gate refuses where it used to pass); a name given to `down` is no
longer expanded as a file-name pattern; and when the stub handoff cannot be written, the shell's own
diagnostic line that preceded the tool's two lines is gone. A `down` already running keeps the old code until
it exits.

---

## 2026-12-01 (`fleet-canonicals dedupe`, `clean` and `wait-for-reset` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

The three housekeeping verbs now run in the Python entry point instead of the bash body behind it, with
every flag, exit status and line of output unchanged. `clean` reads the sessions list, the snapshot, the
pid records and the temp roots in its own process (one call of 13 roots: 47 tool launches to 3), `dedupe`
finds its own session by reading `/proc` instead of one `ps` per ancestor (22 to 3), and
`wait-for-reset` reads the usage cache once and sleeps in process (11 to 2). One message differs: a cached
reset value that is not a whole number printed a bash arithmetic error naming the script's line; it now
prints one `fleet-canonicals:` line, and the exit status and stdout are the same. A `wait-for-reset`
already armed keeps the old code until it exits.

---

## 2026-12-01 (`fleet-repo check`: a detached checkout is one finding; nothing to do)

`fleet-repo check` on a standard clone whose checkout is on a detached HEAD printed a second finding
beside `checkout-branch`: `[missing-worktree] ... no worktree at  for`, a row with no path. The shell
version did the same, and the Python port kept it for parity. A detached checkout now adds no row
to the upstream check, so `checkout-branch` is its one finding.

---

## 2026-12-01 (seam-probe: the `builtin-worktrees` suite; nothing to do)

New, to measure Claude Code's own worktree tools where worktrunk and custom hooks are not available,
as on a machine whose managed policy allows no custom hooks: `seam-probe` suite `builtin-worktrees`.
Its cases run with worktrunk's plugin off and every hook off (`disableAllHooks` in each session's
`--settings` file), each in a plain arm and an admin-required one (`allowUnsandboxedCommands: false`):
`enter-exit` (EnterWorktree by name and by path, ExitWorktree `keep` and `remove` after a sandboxed
command) and `subagent` (a subagent's `isolation: "worktree"` commits in a worktree of its own). They
start Claude Code sessions (Haiku, about 6 and 5 minutes), so they run from a plain terminal, never
inside a session: `seam-probe trust builtin-worktrees` once, then `seam-probe red builtin-worktrees
enter-exit` and `seam-probe run builtin-worktrees enter-exit`, and the same for `subagent`. Its
files, all new, are in `~/.local/share/seam-probe/suites/builtin-worktrees/`: `suite.toml`,
`enter-exit.sh`, `subagent.sh`, and `bw-lib.sh`, which both cases source.

---

## 2026-12-01 (`fleet-canonicals handoff`, `stage` and `place` run in Python; nothing to do)

The three handoff verbs, run by every seat at every park and by the placing seat after it, now run in
the Python entry point instead of the bash body behind it. `place` asked `git`, `find`, `grep`, `cmp`
and `basename` about every staged file in several loops: one placement of a 31-file staging directory
made 552 process launches and now makes 9 (the interpreter, and `git` for what changes a repository
or reads its history, now one `git log` and one `git hash-object` per directory instead of two
launches per file). A `stage` went from 14 launches to 2 and a `handoff --set` from 8 to 2. Verbs,
flags, exit codes, output text and its order are unchanged; the bash body keeps its own copies of
these verbs for the handoff gate, which still calls it until `down` and `refresh` move.

One behavior now matches the bash body where the first Python stage did not: a handoffs-search tree
that is itself a symbolic link is not searched through the link (`find` without `-L` does not enter
it), so `status` reports every staged handoff unplaced there, as the body did. A path with a trailing
slash is searched.

---

## 2026-12-01 (`fleet-repo` is Python; nothing to do)

`fleet-repo` (`clone`, `update`, `check`, `link`) started a `fleet-decl` and a `yq` for every key it
read, and `git`, `sed`, `awk`, `grep` and `ls` for facts a file read answers: about 13,800 launches
across its suite (about 9,300 of them the tool's), which on a machine whose security agents inspect
every launch made it the slowest suite in the post-apply run. The suite now makes about 6,000, 1,500
of them the tool's; one `check` went from 127 launches to 4. It is now Python (standard library
only, loads on Python 3.9) and starts a process only for what changes a repository or needs the
network or the working tree (`clone`,
`fetch`, `worktree add`, `merge`, `config` writes, `ls-remote`, `wt` and the two hooks). The manifest
is read through `fleet-decl`, imported in process, with one `yq` launch for the whole run; a
repository's HEAD, refs, upstreams, local config and exclude file are read from the files git keeps
them in. Arguments, exit codes, environment variables, output text and its order are unchanged
(`fleet-repo --help` prints the same text), and `sh fleet-repo` and `bash fleet-repo` still work:
line 2 of the file is a shell command that execs `python3` on it and a Python string to the
interpreter. Run by path, the shebang starts Python directly.

A repository whose refs are stored as reftable, or whose `.git` is a shape the tool does not
recognize, is still asked through `git`, so those keep git's own answer.

---

## 2026-12-01 (`land` runs on macOS and without inotifywait; nothing to do)

`apply-suites.py land`, the landing gate, no longer refuses off Linux or without `inotifywait`:
it runs the suites through Nx's cache and nothing else, and only the nightly input audit traces
file access. A Mac can now `land check` and land. The nightly alert also names each of
`verify-task-io`'s exit statuses; an untrusted measurement (exit 2) no longer reads as if no gap
was found.

## 2026-12-01 (pre-apply runs the fast tier and the critical slow suites; nothing to do)

An apply now waits only on the suites whose failure would stop work at once. Pre-apply runs the fast
tier and the three slow suites `tests/coverage.map` declares `critical` (`apply-suites`,
`fleet-canonicals`, `fleet-canonicals-requests`), cached. The other slow suites (`seam-probe`,
`fleet-repo`, `overlay-doctor`, `claude-context-probe-fleet`, `loop-time`) run in post-apply,
uncached and detached, and no longer refuse an apply: a failure there is a `post-FAIL` in
`apply-status` and an alert after the deploy. Post-apply no longer re-runs the fast tier uncached;
the nightly run (`dotfiles-nightly-audit`, where enabled) runs every suite uncached. On the
workstation a cold pre-apply's longest suite drops from `seam-probe` (about 300 s) to about 110 s.
Nothing to change on a machine.

## 2026-12-01 (`setup/overlay-doctor` is Python; nothing to do)

The compliance audit started thousands of processes per run (5,658 launches against a real overlay:
`tr`, `sed`, `sort`, `grep`, `awk`, `dirname`, a subshell per path), which on a machine whose security
agents inspect every launch was most of its cost; it now starts about 35, most of them the tools it
asks. It is now Python (standard library only, loads on Python 3.9) and
starts a process only for a fact no file read answers: `git`, `zsh`, `claude` and `chezmoi` for their
answers, the tools Tiers G and W ask, and `grep` once for the domain's own leak-marker pattern. The
manifest is read through `fleet-decl`, imported in process, with one `yq` launch for the whole run.
Arguments, exit codes, environment variables and report text are unchanged.

The file keeps working the way every caller runs it: `sh setup/overlay-doctor [--machine |
--triggers]` (the commands in this file, the docs and the private layer's commit hook) and by path
both start the same Python, because line 2 of the file is a shell command that execs `python3` on it
and a Python string to the interpreter. Run by path, it starts Python directly. A private layer's
hook that greps the file for `--triggers) mode=triggers` still finds it.

One report differs from before: where `python3` on PATH is a version-manager shim, the `python3`
line of the machine assessment names the interpreter the shim resolved to, because the tool now
starts through that shim itself.

---

## 2026-12-01 (the commit hook runs the suites of the files the commit changes; `land` still runs every suite; nothing to do)

`python3 tests/apply-suites.py check`, which the pre-commit hook runs, now runs only the fast-tier
suites that `tests/coverage.map` assigns to the staged files, instead of every fast-tier suite:
`nx run-many -t test --projects=<those> --exclude=tag:tier:slow`. A new mode of the Nx plugin,
`node tools/nx/suites.js --suites-for <path>...`, names them from the map's own globs: the suites whose
lines claim a path (a suite file claims itself), the `tree` suites that match it, and every suite for a
`core` path. Both sides of a rename and deletions count. The staged list is read from git's own
environment before the suites' environment is built, so a partial commit (`git commit <path>`) maps what
that commit holds. A commit whose files map to no suite runs nothing and says so; a mapping that fails,
or nothing staged (`check` run by hand), runs the whole fast tier, as before; `check --all` is unchanged.

The trade: a break in another tool's suite that reads the changed file only through the shared core now
shows at `land` rather than at the commit, since `land` runs every suite of both tiers (replayed from
Nx's cache where the commit hook ran it). `pre`, `post`, `nightly` and `land` are unchanged.

Nothing to do on any machine. A repository of your own that copies `tests/apply-suites.py` and
`tools/nx/suites.js` gets the same behavior.

---

## 2026-12-01 (`fleet-canonicals` is a Python entry point; its bash body moved to `~/.local/share/fleet-canonicals/`; nothing to do)

Nothing to do. Pull and apply as usual.

`~/.local/bin/fleet-canonicals` is now Python. It keeps every verb, flag, exit code and line of output,
and runs `status`, `list` and the request queue's verbs (`request`, `follow`, `serve-requests`,
`snapshot`) in its own process. Every other verb `exec`s bash on the old script, which moved to
`~/.local/share/fleet-canonicals/fleet-canonicals.sh` (`FLEET_CANONICALS_SH` names another). A machine
that applies gets both files in the one apply; nothing else names the old path. `status` no longer
launches a `jq` per pid record in `~/.claude/sessions/` for each seat the snapshot reads as dead, and
the snapshot pass reads the host name and the installed Claude Code version instead of launching
`hostname` and `claude --version` where the installed files give the same answer. A
`serve-requests --loop` already running keeps the old code until it is restarted.

---

## 2026-12-01 (the commit hook runs the fast tier of the suites; `land` runs both; nothing to do)

`python3 tests/apply-suites.py check`, which the pre-commit hook runs, now skips the suites that
`tests/coverage.map` declares slow: a new `slow <suite file>...` line form, for a suite that took over
60 s in an uncached run on the workstation (seven today: `seam-probe`, `fleet-repo`, `apply-suites`,
`fleet-canonicals`, `fleet-canonicals-requests`, `overlay-doctor` and `claude-context-probe-fleet`'s
suites), plus `test-loop-time.py`, slow on the Mac. `tools/nx/suites.js` tags each with `tier:slow`, and `check`
runs `nx run-many -t test --exclude=tag:tier:slow`; its pass line says how many slow suites it left to
`land`. A cold commit falls from about 5 minutes to about 1.5 (the other suites' 668 s over Nx's 8 lanes, by
the 2026-12-01 post profile; the first cold commit after this lands measures it). `land`, `pre`, `post` and `nightly` still
run every suite, so a slow suite is judged at each landing and apply, and `setup/publish-check` runs
`check --all` (both tiers, replayed from the cache after `land`). A `slow` line naming no suite, or a
file that is not a suite, fails every Nx command, as any malformed map line does.

`nightly` keeps the list honest: after its uncached run it fails, and alerts, when a suite not declared
slow took over 60 s (naming the suite and its seconds), and prints a line when a declared suite measured
under 60 s. On Linux that line names `test-loop-time.py` every night, which is expected.

Nothing to do on any machine. A repository of your own that copies `tests/apply-suites.py` and
`tools/nx/suites.js` gets the same behavior and may add `slow` lines.

---

## 2026-12-01 (`land` replays from the cache; the uncached run, the mutant tests and the input audit run nightly; nothing to do)

`python3 tests/apply-suites.py land` used to run every suite uncached with the mutant tests, then
audit the affected suites' declared inputs (`verify-task-io`), about 24 minutes. It now runs every
suite through Nx with its cache and without the mutant tests (`nx run-many -t test`), so a tree whose
commit hook already passed replays in seconds. Its refusals, report and exit statuses are unchanged.

What `land` no longer runs moved to `python3 tests/apply-suites.py nightly`, in its fresh clone of
`main`: every suite uncached with `RUN_MUTANTS=1`, then the input audit of every suite. Either step
failing calls `~/.config/dotfiles/alert`; it blocks nothing. So a fault only those would show (an
undeclared input that lets a suite replay a stale pass, a weakened mutant test) now surfaces in the
next nightly alert instead of at the landing. A machine that landed from the base and has not enabled
`dotfiles-nightly-audit.timer` (see the 2026-11-30 entry on `land` auditing only the affected suites)
gets no uncached run or audit at all. Nothing to do on any other machine.

---

## 2026-12-01 (`fleet-canonicals` is executable; its request queue runs on the plain `python3`)

Nothing to do. Pull and apply as usual.

`fleet-canonicals` (still bash) is now mode 755, like its siblings, and nothing runs it as
`bash <path>` any more: its request queue, the test suites and the systemd and LaunchAgent units
all run the path. The queue (`fleet-canonicals-queue`) now starts with `#!/usr/bin/env python3` in
place of `uv run --script`, and `fleet-canonicals` runs it with `python3` for `request`, `follow`,
`serve-requests`, `snapshot`, `clean` and the live-process check behind `status` and `up`. That
drops one `uv` launch from every timer pass. The queue loads on Python 3.9, the `python3` macOS
ships; `python3` is already on the PATH every unit and LaunchAgent sets (`/usr/bin`, with mise's
shims first where the machine has them), so no unit changes. A machine with no `python3` now sees
`request` and `serve-requests` refuse where it used to see them refuse for a missing `uv`.

This is the first stage of porting `fleet-canonicals` to Python; the tool's behavior does not change.

---

## 2026-12-01 (`hook-doctor` is now Python; it launches far fewer processes per check)

Nothing to do. Pull and apply as usual. `~/.local/bin/hook-doctor` keeps its name, verbs, flags,
exit codes and output; only the language changed, from bash to `#!/usr/bin/env python3` (standard
library only, loads on Python 3.9). The `python3` it needs is the one the other Python tools here
already need on the `PATH` a shell hook gets, so the chpwd hook in `~/.zshrc` and worktrunk's
`guard` hook need nothing new.

The point is the cost of `hook-doctor check --path <dir> --quiet`, which runs once a day per
worktree on `cd`. It now reads the global git config, a worktree's paths and HEAD, its configured
hooks and its tracked gate files each in one `git` launch instead of one per question, builds the
planted blob and probe commits itself, and asks `fleet-decl` for `scope`, `leakPolicy` and `leakDisable`
in at most three bulk `--values` calls per run instead of a call per question and worktree. Every probe still runs `git hook run`. The internal `__one` worker verb is gone;
`check` probes worktrees on threads rather than through `xargs`.

---

## 2026-12-01 (the test suites get no git variables outside an allowlist, and a deadline each)

Nothing to do. Pull and apply as usual; the deadline uses `perl`, which every macOS and Linux
machine here already has.

The commit gate used to drop a fixed list of git's per-repository variables before running the
suites; it now drops EVERY `GIT_` variable except those that cannot select a repository (author and
committer name, email and date, `GIT_EDITOR`, `GIT_PAGER`, `GIT_SSH`, `GIT_SSH_COMMAND`,
`GIT_SSH_VARIANT`, `GIT_TERMINAL_PROMPT`, `GIT_CONFIG_NOSYSTEM`). A git variable nobody has listed
yet, or one a caller sets such as `GIT_CONFIG_SYSTEM`, no longer reaches a suite's fixtures, which
had acted on the real repository when `GIT_DIR` leaked in.

Every suite now has a wall-clock deadline of 900 seconds (the slowest suite measured took 250 s
under load). When it passes, the suite's whole process group is killed, so a child the suite left
behind cannot hold Nx's output pipe open, and the suite fails with
`suite <file>: exceeded its deadline of <n>s, killed its process group` (exit 124). Set
`SUITE_DEADLINE_SECONDS` to a positive integer to change it for one run, for example
`SUITE_DEADLINE_SECONDS=1800 python3 tests/apply-suites.py check`. The variable is not part of any
suite's cache key, so changing it does not re-run cached suites.

---

## 2026-12-01 (commit gates fail when a gate changes the repository it is gating)

Nothing to do. Every fleet repository's commit gates get this at the next apply.

`git-staged-run`, which every commit gate runs through (`run-repo-gates` and the gate
`install-test-gate` writes), now compares the repository before and after the gate command: the
shared `.git/config` (its key=value lines, without the `branch.*` keys), this worktree's HEAD, the
commit the current branch points at, and the set of paths the index lists. A gate may read the repository and may not change it, so a
difference fails the commit with exit 1, after the unstaged edits are put back, whatever route the
gate took (an inherited `GIT_DIR`, a fixture's `git` run from the repository root, a hard-coded
path). It was added after a test suite's fixtures acted on the real repository through the hook's
`GIT_DIR`. Index content, other branches' refs, the worktree list and the config's `branch.*`
sections are not compared: a gate that formats a staged file and `git add`s it again passes, and
other sessions move those, or add a tracking section with `git push -u`, mid-commit.

Reading a refusal: stderr says `` `<command>` changed the repository it was gating `` and names each
item that moved (`config`, `HEAD`, `branch ref`, `index paths`), with the changed config lines or the
differing paths. Nothing is repaired for you: undo what it names (for config, edit the lines back),
then fix the gate. If the fingerprint cannot be read, before or after, the gate fails saying so
rather than skipping the check.
