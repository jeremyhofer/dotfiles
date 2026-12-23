# Changelog archive: 2026-11

## 2026-11-30 (new tool: `launch-count`)

Nothing to do. Pull and apply as usual.

`launch-count` counts the process launches and forks a command causes, split into the tool under test and its harness, on Linux with `strace` (`launch-count -- CMD`, or `launch-count --log FILE` on an existing log). It is how a port of a shell tool to Python records its launch counts before and after.

## 2026-11-30 (`leak-guard` is Python, run through `hook-launcher`; ACTION on every machine: `python3` must be on git's PATH)

**ACTION, on each machine after the apply.** The three configured hooks (`hook.publish-guard-*`)
no longer run the guard through `sh`; they run `~/.local/bin/leak-guard`, whose first line is now
`#!/usr/bin/env python3`, through `hook-launcher`, as `us-spelling-lint` already runs: where mise's
`python3` will not start in a repository, the launcher runs the guard on the machine's own Python
instead of refusing every commit there. A hook runs with the PATH of whatever started git, so check
that `python3` resolves there, not only in an interactive shell:

```sh
env -i HOME="$HOME" PATH=/usr/bin:/bin sh -c 'command -v python3'   # the PATH a GUI git client or launchd job has
hook-doctor check                                                    # GUARDED on every event = the guard still refuses
```

On macOS `/usr/bin/python3` (3.9) is enough: the tool uses the standard library only and loads on
3.9. Where `python3` is not on a hook's PATH the guard cannot start, git reports the hook as failed,
and the commit or push is refused (`env: 'python3': No such file or directory`): it fails closed,
never open.
A domain whose own tests or scripts run the guard as `sh <path>/leak-guard` must drop the `sh`.

Behavior is the same, with far fewer process launches: the staged diff or pushed range is read in
one git call and each gate runs one `grep` over every scanned line, where the shell version forked
about 25 processes per staged file. Measured here with strace: a one-file commit went from 74
execs to 47 (about 32 of those are the four `fleet-decl` calls, unchanged), and a 31-file commit from
794 to 39. `grep -E` is still the matcher, so a domain's pattern files mean exactly what they did.
It is stricter in a few places where the shell version passed silently:
a pattern grep cannot compile, an unreadable commit-message file, a failing `git diff`, an added
line starting with `++`, and a line grep would call binary now refuse or are scanned. A pushed
file's hit line numbers are now the real line in the file.

## 2026-11-30 (`fleet-decl` is Python and starts `yq` once per call)

Nothing to do. Pull and apply as usual; any machine that already runs the base's other Python tools
has the `python3` it needs, and the tool loads on macOS's own 3.9.

`fleet-decl` was a shell script that ran `yq` four to eight times per call, each behind a subshell
or a pipeline: one `canonical` lookup made 9 program launches and about 98 forks, and the
repo-path form repeated that work for every scoped project in the record. On a machine whose
security agents inspect every launch, that process count was the cost (hundreds of milliseconds a
call). It is now Python (standard library only) and starts `yq` once, converts the record to JSON
and answers every form from that. Output, exit codes (0, 1, and 2 for an unusable record) and the
documented forms are unchanged. Two visible differences: a record that uses a YAML merge key lists
the merged keys in `--check` and `--fleet-keys` rather than `<<`, and a usage or malformed-key
error is reported without first reading the record, so when both a bad argument and an unusable
record are present the message names the argument (the exit status is 2 either way).
An unexpected error inside the tool exits 2 (unusable, fail closed) with nothing on stdout, never 1,
which means "declares nothing". Because it is no longer a shell script, `sh fleet-decl` fails; the
base's three callers that ran it that way (`setup/overlay-doctor`, skill `dotfiles-update`'s
command and a test's wrapper) now run it directly. Anything of your own that runs it through `sh`
must do the same.

The commit gate no longer passes git's per-repository variables (`GIT_DIR`, `GIT_INDEX_FILE` and
the rest of what `git rev-parse --local-env-vars` lists) into the suites. A suite that inherited
them ran its fixtures' git commands against the repository being committed to instead of its own
fixture: one could set `core.bare` in the real `.git/config` or rewrite a worktree's index. It
stayed hidden because those suites almost always replay from Nx's cache.

On a machine where mise is active, the suites an apply runs now reach their tools through the
directories mise resolves for the base, once per run, instead of through mise's shims. A shim finds
its version through mise's configuration under HOME, so a Python tool reached through the `python3`
shim failed inside every suite that gives itself its own HOME; each shim was also one more launch
per call. If `mise env --json` cannot resolve them, the apply refuses and says so.

## 2026-11-30 (the apply's suites share one CPU budget with Nx; three load-sensitive tests fixed)

Nothing to do. Pull and apply as usual; on a machine whose last apply refused under load, this is
the change that lets it pass.

The apply runs NX_PARALLEL suites at once (the CPU count, at most 8), and three of them
(`test-seam-probe.py`, `test-fleet-canonicals.py`, `test-fleet-canonicals-requests.py`) each
started up to 8 pytest-xdist workers of their own. On the work Mac's 14 CPUs that was about 30 test
processes, at load 112 to 200, and tests that wait on a clock failed the apply. `apply-suites.py`
now sets `DOTFILES_SUITE_WORKERS` to twice one slot's share of the CPUs (2 × cpus / NX_PARALLEL,
rounded up, 2 to 8): 4 at 14 or 16 CPUs. A value the caller sets wins. A suite run by hand,
outside the apply, still takes up to 8.

Three tests no longer fail on a loaded machine. `follow`'s test runner thread gave up silently
after 500 polls (about 10 s) when queueing ran slow; it now waits on a deadline and says so on
stderr when it gives up. The line-15 `follow` test used a 0.2 s window for an answer and now uses
`follow`'s own. `nested-grants`' four plants ran in one 300 s call and now run as four tests.

## 2026-11-30 (`land` audits only the affected suites; the full input audit runs nightly; ACTION on the landing machine)

`land check` in the base used to audit every cached suite's declared inputs (`verify-task-io`, about
20 minutes) after running the suites. It now audits only the suites the change affects: those Nx's
`affected` names against `main`, and those whose `tests/coverage.map` lines changed; every suite when
`tools/nx/suites.js`, `nx.json` or the package files changed. The full audit moved to
`python3 tests/apply-suites.py nightly`, which clones `main` into `~/.cache/dotfiles/nightly-audit`,
audits every suite there, blocks nothing, and calls `~/.config/dotfiles/alert` on a gap or when it
could not run. An undeclared read in an unaffected suite now surfaces within a day instead of at the
landing. A new user unit pair, `dotfiles-nightly-audit.service` and `.timer` (Linux), runs it at 03:30.
The plugin gained `node tools/nx/suites.js --inputs ROOT [MAP]`, which `land` uses to compare maps.

**ACTION, on the Linux machine the base is landed from, after the apply.** The base enables the timer
nowhere, since the audit is heavy. **HUMAN** (`systemctl --user` does not work inside a sandboxed
session), once:

```sh
systemctl --user daemon-reload && systemctl --user enable --now dotfiles-nightly-audit.timer
```

Then `systemctl --user list-timers dotfiles-nightly-audit.timer` shows the next run. To run one now
and read it: `systemctl --user start dotfiles-nightly-audit.service`, then
`cat ~/.local/state/dotfiles/nightly-audit.last`. Every other machine: nothing to do.

## 2026-11-30 (the base declares its own tools' sandbox grants; `sandbox-grants check`; ACTION)

The base now grants what its own tools need inside a sandboxed session, so a machine no longer
depends on its private layer to make them work. `.chezmoidata/sandbox-grants.toml` holds one row per
tool and grant, with its reason and whether a session runs the tool (`inSession`); the settings
merge, now `dot_claude/modify_settings.json.tmpl`, writes every in-session row into
`~/.claude/settings.json`; a new apply step, `run_after_create-sandbox-grant-dirs.sh.tmpl`, creates
each granted directory (on Linux a grant for a missing path does nothing); and `~/.local/share/dotfiles/sandbox-grants.json` is a copy for the new
tool `sandbox-grants`. Beyond the interim block of the entry below, it adds `~/.local/state/git-snapshot`,
`loop-time`, `seam-probe` and `context-footprint`, and `~/.claude-probe-sandbox`.
`docs/reference/sandbox-grants.md` explains the layers and where each kind of grant goes, and the new
skill `sandbox-grants` is what a session follows when it meets a sandbox refusal or sets grants up:
which grant, where it belongs, how to add it, and `sandbox-grants check` to verify its own work.

**Changed behavior:** for `sandbox.filesystem.allowWrite`, `sandbox.excludedCommands` and
`sandbox.network.allowedDomains`, the fragment's array is now JOINED after the base's (an entry both
declare kept once) instead of replacing everything, and the join still replaces the live array. So a
grant added by hand to the live file is reverted on every machine now, not only where the fragment
declared that array: declare it in the fragment, or in a seat's launch file.

**Written for an agent on the machine to carry out**, after it has loaded skill `sandbox-grants`
(deployed by this apply; before the apply, read it from the pulled source,
`dot_claude/skills/sandbox-grants/SKILL.md`). **HUMAN** marks the only steps that need the person:
a yes to a grant change, and the apply where the domain leaves applying to them. These replace
steps 3 and 4 of the entry below; its other steps stand.

1. **HUMAN, where the domain says so: apply both instances.** A running session picks up the new
   settings without a restart.
2. **Run `sandbox-grants check` and read every line.** `MISSING` or `NO DIR`: the apply has not run
   since this pull; stop and get it applied. The `note:` line says whether the sandbox is
   admin-required.
3. **Drop the base's grants from the private layer's fragment** (ACTION in the private layer). In
   the fragment's SOURCE (`~/.dotlocal/claude/settings-declared` as the private instance keeps it),
   delete each grant that `sandbox-grants list` prints, which the base now declares: the interim
   block step 3 of the entry below added (`~/.cache`, `~/.npm`, `~/.nx`,
   `~/.local/state/fleet-canonicals`, `~/.local/state/fleet-exchange`, `git worktree remove *`,
   `wt remove --no-hooks --foreground *`), and `~/.local/state/worktree-hook`, which no tool writes
   any longer. Keep every grant the domain's own tools need. **HUMAN: a yes** to the diff, shown in
   full (it changes what every session may do), then the apply (step 1's rule).
4. **For each `INERT` line, move the grant** (ACTION in the private layer): skill `sandbox-grants`
   §3 says where (the fragment for every seat, the seat's launch file for one). Show the moves
   together; **HUMAN: a yes**, then the apply.
5. **Verify:** `sandbox-grants check` exits 0, and a command that was refused before now runs, for
   example `touch ~/.local/state/fleet-canonicals/.probe && rm ~/.local/state/fleet-canonicals/.probe`
   in a session. Report both.

## 2026-11-30 (sandbox grants on a machine with a managed policy; every seat on one Claude Code build; ACTION)

For a machine whose Claude Code sandbox is on, above all one with managed settings. Do these after
the catch-up entry below (or after the apply that brings this one), in order:

1. **Refresh every seat onto the installed Claude Code** (`fleet-canonicals refresh <name>`, each at
   its next natural break), now and after every Claude Code upgrade. A long-running seat keeps the
   build it started on, and builds differ in their sandbox: 2.1.323 makes `git worktree add`, `move`
   and `remove` fail read-only and ignores a write grant reached through a symlink; 2.1.326 stops
   sandboxed writes to some home folders unless user or managed settings grant them. Seats on
   different builds then apply different rules, so one seat's command succeeds where another's is
   refused. `fleet-canonicals status` now prints each live seat's build, `claude 2.1.332`, and flags
   `VERSION-DIFFERS (installed X: refresh it)` when it is not the build `claude --version` reports
   (advisory: the exit code is unchanged). Done when no line says `VERSION-DIFFERS`.
2. **Find out whether the sandbox is admin-required:** `/status` in a session names the managed
   settings source; the sandbox is admin-required when managed settings set
   `sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`.
   Then Claude Code ignores every write, command and host grant in a repository's
   `.claude/settings.json` and `.claude/settings.local.json`, so a grant there does nothing (its
   sandboxing page, "Repository settings under an admin-required sandbox"; v2.1.285 and later).
   Grants come only from managed settings, `--settings` and the user's `~/.claude/settings.json`.
3. **Grant the base's tools in the user settings** (ACTION in the private layer): add the `sandbox`
   block of `overlay-skeleton/dot_dotlocal/claude/executable_settings-declared.example` to this
   layer's `~/.dotlocal/claude/settings-declared`, keeping any grants it already declares (declared
   arrays replace the live ones), then apply. It grants `fleet-canonicals`' and the worktree hook's
   state directories, Nx's shared cache and the package caches, and runs the two worktree removals
   outside the sandbox. Until the base declares these itself, a machine without them sees its seats
   refused writes to `~/.local/state/fleet-canonicals` and the rest.
4. **Move each seat's own grants to its launch file** (ACTION in the private layer): a grant in a
   `claudeDirSettings` or `claudeLocalSettings` file is inert under an admin-required sandbox, so
   it goes in the seat's `canonicalLaunchSettings` file instead, which `fleet-canonicals` passes with
   `--settings` (`docs/reference/fleet-sessions.md`). A grant every seat needs goes in step 3's block.
5. **The context window**, where the plan's models run with 1M: `context-window = 1000000` in this
   layer's `~/.config/fleet-canonicals/config` (a new example,
   `overlay-skeleton/dot_config/fleet-canonicals/config.example`), so `status` reads context against
   the right window.
6. **On a Mac, every pane must print `Aqua`** for `launchctl managername`, or `fleet-canonicals`
   refuses to launch there: the corrected tmux step in the catch-up entry below, step 7.

New, to measure step 4's rule on a machine rather than take it from the documentation: `seam-probe`
suite `shared-repo-seats`, case `nested-grants`. Three seats share one fixture repository (one at its
root, two in subdirectories); it reads which seat each layer's write grant reaches, in a plain arm and
in an admin-required one. It starts Claude Code sessions (Haiku, about 8 minutes), so it runs from a
plain terminal, never inside a session: `seam-probe red shared-repo-seats nested-grants`, then
`seam-probe run shared-repo-seats nested-grants`. The first run asks for the fixture's trust once and
prints the line to run for it.

## 2026-11-30 (the apply and `lint-tasknames` load on Python 3.9 again)

Nothing to do. Since 2026-11-17 the base pins its Node in `mise.toml`, and `tests/apply-suites.py`
read that file with `tomllib`, which arrived in Python 3.11. Under macOS's own `python3` (3.9, from
the command-line tools) every apply was refused, naming Python 3.11, on any Mac where that `python3`
comes first on PATH. The apply now reads the pin without `tomllib` there, the way `bootstrap-mac.sh`
reads it: `node = "<version>"` under `[tools]` (single quotes, a quoted key and a trailing comment
allowed), or `tools.node = "<version>"` before any header. Any other form of that key, and a
`[tools.node]` table, are still refused under 3.9, naming Python 3.11; Python 3.11 and later read
every form as before. Separately, `lint-tasknames` imported `tomllib` at load (since 2026-11-15), so
under 3.9 it failed before reading anything, and so did its suite, which refused the apply too. It
now imports `tomllib` only where it reads an allowance file or a mise config, and such a run under
3.9 is a READER ERROR (exit 2) naming the fix. `tests/test-python39-syntax.sh` now refuses an
`import tomllib` at a module's top level, so a third case fails at commit, and it now runs under 3.9
itself: it named `ast.Match`, which 3.9 lacks, so under 3.9 it crashed and refused the apply too.
Every suite that runs on the `python3` on PATH (the uv suites bring their own) passed with a real
Python 3.9 first on PATH when this landed.

## 2026-11-30 (catching up from 2026-11-13 in one pass: every ACTION, in order, for a Mac without mise)

A machine whose base is from 2026-11-13 (or earlier in that week) and whose generated config does
not set `miseActive` has the entries below, down to 2026-11-14, to act on. This is that set in the
order to do it; each step names the entry that explains it. Skill `dotfiles-update` has the general
walk, which this follows. Where a step depends on the private layer, it says so; a layer with no
such piece skips it.

1. **Note where you are and pull.** `git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short`,
   then `chezmoi git -- pull --ff-only` and the private layer's pull. Read skill `dotfiles-update`
   from `~/.local/share/chezmoi/dot_claude/skills/dotfiles-update/SKILL.md`, not the deployed copy.
2. **Optionally, fetch what the apply will fetch, before anything changes**, so a package mirror
   that lacks something fails here rather than inside the apply. From `~/.local/share/chezmoi`:
   `fnm exec --using=26.13.0 npm ci --engine-strict --no-audit --no-fund` (Nx moved from 24.0.5 to
   24.0.6; the Node pin is unchanged at 26.13.0, now read from `mise.toml`), then
   `python3 tests/seed-uv-cache.py` (one new uv pin, `pyyaml==6.0.3`, for `prose-lint`). The apply
   runs both itself.
3. **In the private layer, before applying:**
   - The Brewfile no longer declares fnm or direnv (2026-11-19, ACTION). While `miseActive` is
     unset, declare `fnm` in the layer (and `direnv` if its shells use `.envrc`), or keep both
     installed. Without fnm and without a Node 26 on PATH the apply is refused with
     `no fnm and no node on PATH`, and a new shell reports a missing hook command.
   - A layer that installs its own `install-test-gate` gate: edit its installer so it re-runs
     (2026-11-19, ACTION).
   - A layer that ships its own usage throttles: have each consult `claude-usage-override status`
     (2026-11-16, ACTION).
   - A script or skill that passes `fleet-wait --heartbeat` above 55 minutes: pass 50m or less
     (2026-11-17).
   - Optionally, a context cap in `~/.dotlocal/claude/context-cap-percent` (2026-11-17).
   - Leave `miseActive` and `claudeWorktrees` unset. Switching a machine to mise is its own step,
     with its own entries (2026-11-17: `miseActive`, `mise-fleet-trust`'s trigger), and
     `claudeWorktrees` waits for the domain's checks of the new location (2026-11-18).
4. **`chezmoi init` once** (2026-11-17, "`miseActive`", ACTION). It keeps every answer and writes
   `miseActive = false`; until then each apply warns that the config file template has changed.
5. **Homebrew** (2026-11-17, "tuicr from homebrew-core", ACTION). On a Mac whose tuicr came from
   the author's tap: `brew uninstall agavra/tap/tuicr`, then `brew untap agavra/tap`. Then
   `brew bundle --file ~/.local/share/chezmoi/Brewfile`, which installs tuicr from homebrew-core and
   the two new formulae, `mise` and `sops` (neither is used until `miseActive` is set, and neither is
   REQUIRED).
6. **Apply both instances**, `chezmoi apply` then `chezmoi-overlay apply`. Every suite runs first,
   and a failing suite refuses the apply on every OS; the refused run's report is kept at
   `~/.local/state/dotfiles/pre-apply-<time>.log` (2026-11-15, "The apply leaves a ledger").
   The apply runs under macOS's own Python 3.9 again (the entry above).
7. **After the apply, from a terminal at the Mac:**
   - Where the session fleet runs and `fleet-canonicals status` prints `no session snapshot`:
     `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist`
     (2026-11-17, ACTION).
   - Once per Mac, after saving the work in any open tmux session (this ends the running server):
     `tmux kill-server; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`
     (2026-11-15, ACTION). What matters is the session the tmux SERVER was started in, not the
     terminal a pane is attached from: a server started outside the Aqua session (over SSH, or by a
     background job or agent) runs every pane in the Background session, even when attached from a
     terminal at the Mac, and `fleet-canonicals` refuses a launch there. Check with
     `launchctl managername` in a pane: it must print `Aqua`. Where a managed profile refuses the
     bootstrap, leave the agent unloaded and instead, at the Mac: `tmux kill-server`, then start
     `tmux` from a fresh terminal window (Ghostty, Terminal), whose panes print `Aqua`. (Corrected
     2026-11-30: this step said only a server first started over SSH is affected; a work Mac's
     Ghostty-attached panes printed `Background`.)
   - `fleet-decl --check`: for each `[miseTrust-missing]`, declare `miseTrust: true` or
     `miseTrust: false` on that entry in the layer's manifest (2026-11-17, ACTION).
   - `fleet-repo check`: for each `worktrunk-default` finding, `fleet-repo clone <project>`
     (2026-11-28).
   - A repository that adds inline mise tasks gives each a pipefail `shell` line (2026-11-17,
     `lint-tasknames`).
8. **Confirm.** Each command below exits non-zero on the problem it names, and each was seen to do
   so against a planted defect when this entry was written; `launchagent-status` is macOS-only and
   was not.
   - `apply-status wait --since <the time the apply began, with a zone> --timeout 1m`: 0 when both
     instances deployed, 1 when one was refused. Then `apply-status` for the post-apply line:
     `post-pass`, or `post-FAIL` naming the failing suites and the log.
   - `sh ~/.local/share/chezmoi/setup/overlay-doctor`: 1 when the private layer lacks a required
     piece or holds a placeholder. `--machine` adds the advisory machine assessment (git version and
     whether configured hooks fire, the `python3` first on PATH, the tools, Claude Code's managed
     setting keys), which never changes the exit status.
   - `hook-doctor check`: 1 when a worktree's leak guard is dark (a planted marker not refused).
   - `launchagent-status --problems`: 1 when a deployed LaunchAgent is not loaded.
   - `fleet-decl --check`: 1 on a finding in the manifest, 2 when it cannot be read.
   - Reports, with no pass or fail of their own: `claude-context-probe` from an ordinary terminal
     (what Claude Code loads there), and `context-footprint` (the always-on context's size).

New tools with nothing to configure, for reference: `apply-status`, `launchagent-status`,
`claude-usage-override`, `hook-launcher`, `prose-lint`, `disk-audit` (its timer is Linux only),
`register-lint --citations`, `loop-time run-group` and `curve`, and skills `hermetic-gates`,
`seam-review`, `test-independence` and `visual-baselines`. `mise-fleet-trust` and `sops-key-loader`
deploy only where `miseActive` is set.

## 2026-11-29 (disk-audit: a read-only report of where the disk is going)

Nothing to do. A new tool, `disk-audit`, reports each btrfs filesystem's use and profiles, the
subvolume layout, each snapper config's snapshots (flagging any whose cleanup label is blank and so
never expires), the well-known caches and whether a snapshot holds each, and every linked worktree of
the fleet manifest's repositories with its size and merge state; it ends with the `sudo` commands for
what needs root, and runs no delete and no `sudo` itself. On Linux a systemd user timer
(`disk-audit.timer`, daily, idle CPU and I/O priority) runs `disk-audit record`, which keeps a JSON
record per day under `$XDG_STATE_HOME/disk-audit` (400 days); `disk-audit history` compares two of
them. The timer is enabled by the symlink the apply creates in `timers.target.wants` (corrected 2026-12-05: that link loads it only at the next login; see that day's `scratch-expiring` entry); a machine
without btrfs or snapper gets the caches and worktrees sections only. macOS has no timer yet.

## 2026-11-28 (fleet-repo: worktrunk's default branch follows a declared `branch:`)

Nothing to do for a new clone; an existing standard clone needs one command. When a standard
entry's `branch:` is not the remote's default branch (say `develop` where the remote's is `main`,
with no local `main`), worktrunk still guessed the remote's default, so `wt remove` failed its
branch step (`git rev-parse --verify main failed`) and `wt switch main` refused. `fleet-repo clone`
now runs `wt config state default-branch set <branch>` in such a clone (it writes
`worktrunk.default-branch` into the clone's git config), and does nothing when `branch:` is absent
or is the remote's default. Without `wt` it warns and the clone still succeeds; a failing `wt`
is a reported problem (exit 1). `fleet-repo check` has a new finding, `worktrunk-default`, for a
standard clone that lacks the setting; `fleet-repo clone <project>` on the existing clone fixes it.

## 2026-11-28 (`worktrunk.bootstrapDirs`: install a nested package's dependencies in a new worktree)

Nothing to do; a project that does not declare it behaves exactly as before. `wt-bootstrap` takes
`-C <dir>` more than once and installs each directory in the order given, stopping at the first
failure with that failure's exit status; with several directories each message is prefixed with the
directory it concerns, and a directory that does not exist is reported and skipped (a worktree of an
older branch may predate a nested package, and failing the blocking hook would break its creation);
a single missing `-C` is still refused. The new manifest key `worktrunk.bootstrapDirs` (a list of directories
relative to the repository root, with `worktrunk.bootstrap: true`) makes `wt-config-gen` write
`pre-start.bootstrap = "wt-bootstrap -C . -C <dir> ..."`. The directories are declared, never
discovered: a repository may track lockfiles inside test fixtures that must never be installed.
`fleet-decl --check` refuses the key without `bootstrap: true`, and an entry that is absolute, climbs
out with `..`, or holds a space, a quote or any character outside letters, digits and `._-/`. A
worktrunk config already generated is unchanged until `wt-config-gen` runs again (the apply does).

## 2026-11-28 (doc-lint: `broken-link`, a blocking check on relative markdown links)

Nothing to do, but a commit that passed before can now be refused. doc-lint resolves each inline
markdown link's relative target from the citing file's directory, as a renderer does, and refuses
one this repository does not track. Before, a `./` or `../` link was never resolved, so a document
moved one level deeper kept links that went nowhere. Under the commit gates' `--added-only` only a
link on an added or rewritten line is reported, so old breaks surface when their line is touched;
fix them in the same commit. URLs, absolute paths, placeholders, anchors, links in code, links that
leave the repository and files under a `frozen:` prefix are skipped. Measured before it was made
blocking, across notes, keystone, russ, finmodel and the base: outside frozen snapshots and test
fixtures, every link it reports was a real break. A repository whose fixtures hold links that
resolve elsewhere lists those directories under `frozen:` in its `.doc-lint`.

## 2026-11-23 (loop-time: `curve`, `report --curve`, `--set-env`)

Nothing to do on adopting it; results files written before it read as before. `loop-time curve`
runs one loop at several values of a variable (`--var NX_PARALLEL --n 1,2,4,6,8`), in a seeded
round-by-round shuffle with control cells at the start, middle and end, waiting for CPU pressure to
be quiet before each cell (exit 4 if it never is). `report --curve ID` gives the per-N median and
p90, the knee and ceiling, and the control drift. `--set-env KEY=VALUE` on `run`, `run-group` and
`curve` overrides one environment value for the run. A curve skips the load-average guard; its
records say so.

## 2026-11-23 (a new skill: `seam-review`)

No action. A new skill, `seam-review`, carries a 21-seam checklist for architecture and security
reviews, drawn from NIST CSF 2.0, CIS Controls v8.1 and AWS Well-Architected, with the method: a row
per seam in every system review and machine crosswalk, STRIDE for each data flow across a trust
boundary, and which evidence may answer a cell. It reads a domain half at
`~/.dotlocal/skills/seam-review.md` where the private layer supplies one (the record that owns the
list, where the crosswalks live); without one the skill stands alone.

## 2026-11-23 (fleet-canonicals: the handoff gate compares against the seat's most recently active session)

No action. The handoff gate compared a park against the newest listing row for the seat, or, with no
row, against the transcript that started last. A session that stopped without `fleet-canonicals`
(idle-stopped, crashed, rebooted) leaves an older row behind, which hid a later session with no row,
so `up` passed a park that session had worked past. A fork shares its source's first entry, so file
order decided between them. The gate now reads every transcript that names the seat, takes the one
written to last, and uses it whenever it was active after the listing's newest row.

## 2026-11-23 (wt-config-gen: per-project tables keep the remote's port, so `wt-bootstrap` runs again)

worktrunk 0.82 keys a project by `<host>:<port>/<owner>/<repo>` when the remote is a scheme URL with
a port (measured: `ssh://git@h:3022/o/r.git` is `h:3022/o/r`). `wt-config-gen` dropped the port, so
for every repository on the forge (`ssh://…:3022/…`) its `[projects."…"]` table matched nothing:
the manifest's `bootstrap: true` was dark, and new worktrees started with no dependencies.
`wt -C <repo> hook show pre-start` listed no `bootstrap` on either machine. The generator and
`fleet-repo check` now keep the port. The generator's suite asks the installed worktrunk to match a
generated key, so a future change in how worktrunk derives one fails there.

**What changes on apply:** creating a worktree in a repository whose manifest entry sets
`bootstrap: true` runs `wt-bootstrap` again as a blocking `pre-start`, including inside Claude Code's
`WorktreeCreate` hook (EnterWorktree, and a subagent's `isolation: "worktree"`). Creation takes as
long as the install. Before applying, run seam-probe's `worktree-takeover` case `bootstrap-timeout`,
which measures that hook against its timeout. Nothing in the overlay changes.

## 2026-11-23 (fleet-canonicals: one unparseable transcript line does not decide the handoff gate)

No action. The handoff gate read a session's transcript with one `jq` over the whole file, so a single
line that does not parse (a session cut off mid-write leaves a truncated last line) failed the read.
With a listing row, the work-since-park count then refused a countable session as unreadable. With no
row, the gate passed a park the session had worked past, and a bad first line hid the seat's newest
session, so an older one was compared. Both reads now go line by line and skip a line that does not
parse, as the request queue's count already did. The work-since-park check fails closed for any
session the gate identified, whether by its row or from its transcripts.

## 2026-11-23 (fleet-canonicals: the handoff gate runs when the listing has no row; `up` and `resume` refuse from a sandbox a seat the snapshot lacks)

No action. Three changes to `fleet-canonicals`:

- The handoff gate no longer reads "no listing row" as "a seat that never ran". `down`, `down --all`
  and `refresh` delete the row of the session they stop, so the next `up` found none and started on a
  stale park unchecked. The gate now recovers the seat's last session (the one that started last) from
  the transcripts filed under its launch directory and runs the predates and work-since-park checks
  against it. With no row and no transcript, it passes only when the recorded handoff is the first-launch
  handoff `init` wrote, and otherwise refuses, naming `--force` and `--stub`. A seat whose transcripts
  were moved or pruned is therefore refused until it is parked again or forced.
- From inside the Linux sandbox, `up` and `resume` of a seat a fresh snapshot does not list now refuse
  and point at `fleet-canonicals request`, as `status` already reported such a seat UNKNOWN. Outside
  the sandbox nothing changes.
- A pid record that does not parse as JSON and was modified after the snapshot is treated as possibly
  the seat: `status` prints UNKNOWN (not MISSING) and `up` and `resume` refuse. The `--stub` dry run
  now names the directory the stub would be written to.

## 2026-11-22 (seam-probe: the session-lifecycle cases record, and a new `classify.py` judges)

The three cases of suite `session-lifecycle` (`idle-holders`, `completion-hold`, `attached-stop`) no
longer decide verdicts in their poll loops. Each writes what it sees to a JSONL record in the run's
results directory (`session-<case>[-<plant>]-record.jsonl`), which replaces the text poll series
(`…-poll-series.txt`) and the watch file (`…-watch.txt`). A new deployed file,
`private_dot_local/share/seam-probe/suites/session-lifecycle/classify.py`, writes that record and
judges every verdict from it alone, with no clock. Each case declares it in `helpers`, so the reds
recorded before this change no longer count. Verdict wording is unchanged, except that a reason
citing the series now cites the record. A new suite, `tests/test-seam-probe-classify.py`, tests
each verdict branch from hand-written records at the cases' real settings. The end-to-end tests in
`tests/test-seam-probe.py` assert only what load cannot move: two pre-apply runs today were refused
by tests that squeezed a minutes-long schedule into seconds. Nothing to change on a machine.

## 2026-11-22 (seam-probe: idle-holders redesigned, and a long case for a completion's hold)

`idle-holders` (suite `session-lifecycle`) is redesigned to what its last runs measured on Claude
Code 2.1.330: a background command still running does not keep an idle session up, and one that
finished, its completion delivered as a new turn, does. Its arms are now control, shell (a running
command: must stop about the control's idle duration), turn (a one-shot job that fires, a turn with
no task behind it), schedule (a pending job) and release (a delivered completion), each later turn
read from its own codeword in the transcript. Its plants are `shell-held`, `schedule-dropped`,
`completion-withheld` and `control-held`; `holder-dropped` is retired, and the reds recorded for the
old script no longer count. A new case, `completion-hold`, runs a control and a release arm to an
eight-hour cap (polled every five minutes) to learn whether a session held by a delivered completion
is ever stopped. Both cases source a new shared file, `session-lifecycle/idle-lib.sh`. `seam-probe`
gains a case `helpers` key (files a case script sources, covered by its seen-red record),
`prompt --notified WORD`, and `session stop` and the run's cleanup confirm a stop by the session's
process as well as the agents listing. Later the same day, both cases time each turn's end from the
transcript's own timestamp (`evidence codeword --at`) rather than from the poll that found it, and
report a stop first seen at the first poll as not timed rather than compare it; a loaded pre-apply
run had read an early stop as a PASS. Nothing to change on a machine.

## 2026-11-21 (seam-probe: attached-stop, and a primitive to stop a session as the fleet does)

The `session-lifecycle` suite gains `attached-stop`: is a background session brought back as a
crash-respawn when it is stopped the way the fleet's refresh stops one (SIGTERM, SIGKILL after 5 s,
`claude rm`) while attached, open in a terminal through `claude attach` or selected in the agent
view with its peek panel open, against an unattached control. A person makes and confirms each
attachment (`manual` steps), since Claude Code documents no attached field; about 12 minutes, from a
plain terminal (`SEAM_PROBE_RESPAWN_WATCH`, default 120 s, is each arm's watch). `seam-probe` gains
`session term NAME`. `manual` now writes its instruction to the terminal itself (a case script's
output is captured, so the instruction was never shown), and `session process` no longer counts a
zombie as a running process. Nothing to change on a machine.

## 2026-11-21 (seam-probe: a session-lifecycle suite, and what it needs)

A new suite, `session-lifecycle`, with its first case `idle-holders` (what keeps an idle, unattached
background session's process running past Claude Code's idle stop: a running background Bash
command, a pending one-shot CronCreate job, against a control with neither, and whether a session
whose command ended is stopped about an hour later; about 125 minutes, from a plain terminal,
SKIPPED with the step until its fixture is trusted once). `seam-probe` gains `session process NAME`
(whether a session's process is running, from Claude Code's pid records and the daemon roster, since
the agents listing has no pid; `SEAM_PROBE_PID_RECORDS` and `SEAM_PROBE_DAEMON_ROSTER` name other
locations), `prompt --background`, and `evidence calls` now marks a background Bash call
`[background]` and shows any other tool's input as compact JSON. Nothing to change on a machine.

## 2026-11-21 (`fleet-slot`: a session's own request no longer holds up its own gates)

### A free slot whose whole queue is the caller's own request is a go for the caller

Nothing to do. With an arbiter, `fleet-slot check` and `wait` counted every queued request as a
grant pending, the caller's own included. The commit gate and `land check` both run `wait`, so a
session that queued for the slot and then committed or landed waited on its own request, up to the
45-minute cap or until its own grant. Now, when the caller's request is the only one queued, the
only grant the arbiter can make is to the caller, so `check` exits 0 (`free, and the only grant
pending is your own`) and `wait` goes. With anyone else in the queue, ahead or behind, the caller
still waits: the order is the arbiter's. `check` with no name now also asks the agents listing for
the caller's name when the slot is free but queued. `wait --free` and the no-arbiter rule are
unchanged.

## 2026-11-20 (fleet-canonicals: `up` runs the handoff gate; the gate fails closed; no MISSING in the snapshot window)

`up` (and with it `resume-at` and the request queue's served `up`) now runs the handoff freshness
gate for each seat it would launch, against the seat's most recent session in the full listing, so a
seat that died unparked or whose park predates its last session no longer starts on a stale document
while `refresh` of the same seat refuses. `up` takes `--force [reason]` and `--stub [reason]` with the
meaning they have on `refresh`; with several seats a refused one is reported and not launched, the
others start, and the status is nonzero. `refresh` and `init` run the gate once and skip it inside
their own call to `up`. Four smaller changes to the same gate and to `status`:

- A listed session whose transcript cannot be read now refuses (naming `--force` and `--stub`); the
  work-since-park check used to print `skipped` and pass. A name with no listed session still has
  nothing to count.
- `--force` no longer lifts the "no handoff is recorded" refusal (`--stub` still does).
- A pointer recorded in the same second the session started is refused, as the queue always did.
- `status` reads a seat the snapshot calls dead while a pid record started after the snapshot as
  `STARTING` (unhealthy, never `MISSING`), and from inside a sandbox a declared seat the fresh
  snapshot lacks as `UNKNOWN`; `resume` refuses the same dead-but-newer-record seat as `up` does.

- `--stub` under `--dry-run` (`up`, `refresh`, `down`) now writes nothing and leaves the pointer alone,
  printing what it would do; it used to write the stub and repoint the pointer for real.

Nothing to do, except that a scripted `up` of a stale seat now exits nonzero.

---

## 2026-11-19 (fleet-canonicals: the handoff gate refuses a seat that kept working after its park)

`refresh` and `down` (in `fleet-canonicals` and in the request queue's checks) now count the main-thread
tool calls in the session's transcript made after its handoff document's date, and refuse above 40
(twice the largest tail measured after a real park). A seat that parks and then works on in the same
session owes a new park; `--force` still keeps the recorded one. Subagent and sidechain calls are not
counted. With no transcript to read, the shell gate skips the check with a `note` line; the queue,
which already needs the transcript, refuses. Nothing to do.

---


## 2026-11-19 (fleet-canonicals: a moved handoff, an unreadable pid record, a seat started since the snapshot)

### Three more refusals, each toward "unknown" rather than "dead"

The handoff gate now dates a non-standard document by the commit that FIRST added it (`git log
--follow`), so a document moved with `git mv` after the session began is still refused as older than
the session. A pid record that cannot be read or parsed now leaves the pid source unread: an unseen
seat reads `unknown` (never `dead`) in the snapshot, a listed one is not proved `stopped`, and the
queue's `process_gone` no longer proves a process absent on its account. And `up`, `refresh` and
`down` refuse a seat the snapshot reads `dead` when a readable pid record names it with a `startedAt`
later than the snapshot's `takenAt` (a seat started since the snapshot, which a sandbox cannot see),
naming `fleet-canonicals request <verb> <seat>`; the next snapshot clears it. Nothing to configure.

## 2026-11-19 (`land check` waits for another session's timing slot)

### `land check` waits, bounded, while another session holds the timing slot

`land check` used to warn and run the gate at once. It now does what the commit gate does since the
entry below: `fleet-slot wait` for up to `LAND_SLOT_WAIT_MIN` minutes (default 45; 0 does not
wait), then the gate, with a warning if the slot is still held. It never refuses over the slot.
`land` serves every repository that sets `land.gate`, so in any of them a `land check` can block
that long: run it in the background. Nothing to configure.

## 2026-11-19 (a commit gate waits for another session's timing slot)

### `install-test-gate`'s hook waits, bounded, while another session holds the timing slot (ACTION, a private layer that installs it)

The generated pre-commit used to warn and run its suites at once. The suites are heavy, and heavy
work defers while a timing measurement holds the slot, so the hook now runs `fleet-slot wait` for
up to `FLEET_SLOT_COMMIT_WAIT_MIN` minutes (default 45; 0 does not wait), then runs, warning if
the slot is still held. It never refuses a commit over the slot. A commit can therefore block for
that long: an agent committing while a slot is held runs the commit in the background. The base's
own gate is regenerated on the next apply, because its installer hashes the generator. **ACTION,
for a private layer that installs this gate:** its installer re-runs only when it changes, so edit
it (a dated comment naming the generator's behavior is enough) before the apply.

## 2026-11-19 (fnm and direnv leave the Brewfile)

### The Brewfile no longer declares fnm or direnv (ACTION, a machine that runs without mise)

mise selects each repository's Node from its `mise.toml` pin and loads its environment, so the base
declares mise alone. Removing the lines uninstalls nothing: `brew bundle` stops installing the two
formulae, and each machine's owner removes them. The base's fallback is unchanged: where
`miseActive` is unset, the bootstrap and the apply suites still select Node through fnm, and
`~/.zshrc` still renders the fnm and direnv hooks. **ACTION, on any machine where `miseActive` is
unset:** declare fnm and direnv in the domain's own layer before this apply, or set `miseActive`
for the machine. Without either, a new shell reports both hooks' commands missing, and the apply
suites refuse with `no fnm and no node on PATH` where no `node` is installed.

## 2026-11-19 (EnterWorktree and ExitWorktree are open to every session)

`claude-worktree-hook` no longer refuses the EnterWorktree tool where a repository's sessions work in
place (`worktree.bgIsolation` `"none"`), and the base's `settings.json` block no longer wires it on
that tool. The next apply removes the `EnterWorktree` entry from `hooks.PreToolUse`, since the
declared list replaces the live one; until then the old entry calls a subcommand the hook no longer
has, which allows. The raw `git worktree add` and `move` refusal stays: worktrunk places a worktree
where the machine's `claudeWorktrees` flag says and fetches the base, and a raw add does neither. Its
message now names EnterWorktree everywhere. The skill `working-in-worktrees` says what entering
costs (the checkout is read-only to the session and its subagents until ExitWorktree) and why a
commit by path in a worktree the session was not given fails. The base's `.gitignore` lists
`.claude/worktrees/`. `claude-usage-report`, `verify-task-io` and the status line now treat
`<repo>/.claude/worktrees/<name>` as they treat `<repo>/.worktrees/<name>`, so a machine with the
`claudeWorktrees` flag on attributes, excludes and renders its worktrees the same way;
`lint-tasknames` and `claude-trust-check` already did.

Nothing to do beyond the apply. A domain that wants the refusal back declares its own hook.

## 2026-11-19 (fleet-canonicals: the hub's requests are not held at the usage threshold)

The request queue's usage check no longer refuses a request whose requester is in `request-any`
(the hub, `director-canonical` by default): it may still start, refresh or resume a seat at or above
`request-usage-threshold` of the 7-day window. A seat's request for itself is held there as before,
and `request-usage-exempt` still exempts by target name. Asked for by Jeremy, 2026-11-19: managing
the active sessions and their work is the hub's judgment at any usage level. Nothing to do.

## 2026-11-19 (fleet-canonicals: `down` reads the snapshot; an undated handoff is dated by its commit)

`fleet-canonicals down` now does what `refresh` does for a seat this session's sessions list omits:
when the session snapshot reads it `live`, `unknown` or `stopped`, `down` refuses before closing
anything, `--dry-run` included, naming `fleet-canonicals request down <seat>`; a seat the snapshot
reads `dead` is still reported not running. It used to report a live seat hidden by a sandbox as
"not running, nothing to stop" and exit 0. The request runner sets `FLEET_VERB_FROM_RUNNER` on the
verb it runs, since its own list is complete, and `down` skips the check there. The handoff gate,
in `fleet-canonicals` and the queue alike, now dates a pointer's document whose name is not the
standard `YYYY-MM-DD-HHMM-<seat>-<kind>.md` by the commit that added it, refuses it when that commit
predates the session's start, and refuses a document it cannot date at all (`--force` lifts that).
It used to fall back to the pointer's own recorded time. Nothing to do; a pointer to a plain-named
file outside any repository now needs `--force` or a standard-named handoff.

## 2026-11-19 (seam-probe: a kept transcript, a clearer verdict, a longer cleanup)

A run's cleanup now copies each session's transcript (and its sidecar directory, if any) into the
run's results directory as `transcript-<case>[-<plant>]-<session name>.jsonl` before deleting the
original, and logs the kept path in `cleanup-*.txt`; `summary.txt` still names no real path. The
`claude-worktree` case checks that each of its own, grant and refuse commands left its mark right
after the done mark, and says INCONCLUSIVE "the <name> command never ran" with the transcript's name,
instead of reporting a control as unreadable. When `claude rm` refuses, cleanup now retries while
each refusal names a flag or value not yet passed (up to three retries, accumulating the flags),
still only for a session that ran inside the fixtures; a refusal that names a second flag no longer
leaves the session registered to block the next run. Nothing to change on a machine.

## 2026-11-19 (tuicr: a `typo` comment type)

tuicr's configured classifications gain `typo`, after `nit`: "a misspelling or wrong word, with the
fix; not blocking". With `[forge] comment_type_prefix = true` it is submitted as `[TYPO] …`. No stored
comment changes. The `tuicr-code-review` skill gains its row (batch like a nit; apply the fix when
asked or when already editing that text), and its `--type` list now names every configured id an
agent may write. Asked for by Jeremy in a review session, 2026-11-18.

## 2026-11-19 (seam-probe: three fixes after a run started inside a fixture)

`seam-probe run` and `red` now refuse, with one line and exit 2, to start from a current directory
inside the fixture tree (or one that no longer exists), since a run rebuilds fixtures and used to
delete the directory under itself and crash. Before starting any session they also refuse while an
earlier session still claims a path under the fixture root (naming each id and the `claude stop` and
`claude rm` to run) or while the agents listing cannot be read; every `claude` call the tool makes
now starts from a directory that exists. The terminal output of a result shows real paths, so a
SKIPPED step can be copied (`summary.txt` stays sanitized), and `trust SUITE` prints a ready
`cd ... && claude` and `wt -C ... config approvals add` pair per fixture repository, named by a new
optional case key `fixtures = ["name", ...]` that `lint` checks. Nothing to change on a machine.

## 2026-11-18 (seam-probe: two more worktree-takeover cases)

The `worktree-takeover` suite gains `exempt-remove` (does a session's bare `wt remove --no-hooks
--foreground <name>` remove a worktree, with a sandboxed `wt remove` refused beside it) and
`bootstrap-timeout` (does worktrunk's `WorktreeCreate` hook, fired by an `isolation: worktree`
subagent, finish within its timeout while a blocking `pre-start` runs `wt-bootstrap`, cold cache and
warm; heavy, so it waits for the timing slot). `seam-probe` gains the evidence primitives
`worktree`, `calls` (a session's tool calls, read from its transcript) and `hook` (a plugin's hook
timeout, read from its files), and `red` of a heavy case now waits for the slot as `run` does. Both
cases start sessions, so they run from a plain terminal; each reports SKIPPED, naming the step,
until its fixture is trusted (and, for `bootstrap-timeout`, its worktrunk hook approved) once.
Nothing to change on a machine.

## 2026-11-18 (a per-machine flag can move worktrunk's worktrees to `.claude/worktrees/`)

A new chezmoi data value, `claudeWorktrees`, never prompted and absent as `false`, chooses where
worktrunk nests a standard clone's new worktrees: `<repo>/.worktrees/<branch>` when off, as before,
or `<repo>/.claude/worktrees/<branch>` when on. One partial,
`.chezmoitemplates/worktrunk.worktree-dir`, holds the mapping. worktrunk's `base.toml` is now a
template, `dot_config/worktrunk/base.toml.tmpl` in the source, still deployed to
`~/.config/worktrunk/base.toml`, and with the flag off it renders the same `worktree-path` as
before. A new deployed file, `~/.config/worktrunk/worktree-dir`, holds the directory on one line;
`wt-config-gen` (for a project declared `worktrunk.layout: nested`) and `fleet-repo` (for a declared
worktree with no `path:`) read it, and use `.worktrees` without it. Flipping the flag re-runs
`wt-config-gen` at the next apply.

Nothing to do: the flag is off everywhere, and an apply with it off changes no worktree path. Do not
turn it on until the domain's own checks for the new location pass. Turning it on on a machine also
means listing `.claude/worktrees/` in each repository's `.gitignore` first and moving the worktrees
already under `.worktrees/` afterwards; `docs/reference/repository-layouts.md` ("Where the worktrees
go") has the steps.

## 2026-11-18 (a macOS launch must run in the Aqua session)

On macOS, `fleet-canonicals` `up`, `refresh` and `resume` now also run `launchctl managername` once
and refuse unless it prints `Aqua`. It catches what the `SSH_CONNECTION` test misses: a pane of a
tmux server started over SSH and later attached at the screen has no `SSH_CONNECTION`, but runs in
the Background session, which cannot read the login Keychain. A terminal at the Mac and the request
runner's LaunchAgent print `Aqua` and are unchanged. Nothing to do; if a launch is refused, start it
from a fresh terminal at the Mac or with `fleet-canonicals request`. `FLEET_MANAGERNAME_CMD=` (set
empty) turns the check off for one run. Linux is unchanged.

## 2026-11-18 (seam-probe starts Claude Code sessions; two session cases)

`seam-probe` gains the session primitives (`session launch|ask|stop|resume|rm`), `wait mark`, the
evidence primitives (`committed`, `refused`, `codeword`, `path`, `trusted`) and `prompt`, and its
`worktree-takeover` suite two cases that start real sessions: `local-md` and `claude-worktree`. The
suite's first case, `no-symlink` (2026-11-17), starts no session and runs anywhere. A run cleans up every session it started and those sessions' transcripts. `run` and `red` now refuse
an unwritable state directory with one line instead of a traceback. Nothing to change on a machine;
the session cases run from a plain terminal, never inside a Claude Code session, and
`claude-worktree` reports SKIPPED, naming the step, until its fixture is trusted and its worktrunk
hook approved once (`seam-probe trust worktree-takeover`).

## 2026-11-17 (a listed seat with no process reads LISTED-STOPPED)

The session snapshot (`fleet-canonicals snapshot`, written by its timer) records a seat as `stopped`
when the sessions list still shows it but no live pid record holds its name and the daemon roster,
read, lists no worker for it. That is the reading a queued `down` or `refresh` already used. The
seat used to read `live`, and `fleet-canonicals status` printed it `OK`. `status` now prints
`LISTED-STOPPED`, naming `fleet-canonicals refresh`, and exits 1. `up` refuses such a seat, naming
the same command, rather than skipping it as running; so a bare `up` exits 1 while one exists. An
unreadable daemon roster now makes an unseen seat `unknown`, never `dead`. `fleet-wait` reports a
seat going from `live` to `stopped` as `seat-missing <name> stopped`. No action.

## 2026-11-17 (`claude-usage-report --sessions`: what counts as parked)

`claude-usage-report --sessions` reads a session as `parked` when, in its last 30 minutes, it ran
`fleet-canonicals stage` or `fleet-canonicals handoff --set` for its own seat, or committed a handoff
named `*-<seat>-park.md`. It used to accept any command containing `fleet-canonicals stage`, for any
seat and at any point, which missed a seat that commits its handoff directly and counted a session
that merely mentioned the command. No action.

## 2026-11-17 (a missing session snapshot refuses)

### `fleet-canonicals` and `fleet-canonicals-queue` refuse without a session snapshot (ACTION if the timer is off)

`status`, `up`, `clean` and `refresh`, and the request runner, now refuse when the session snapshot
(`$FLEET_STATE/sessions.json`) is missing, as they already did when it was stale or unreadable. They
used to print a note and read the sessions directly, which inside a sandbox reads a live seat as
MISSING and invites a second launch. `refresh` also checks the snapshot before it stops anything, so a
missing or stale snapshot no longer leaves a seat stopped and unlaunched.

**ACTION, only on a machine where `status` prints `no session snapshot` after this apply:** enable the
timer from a terminal, then retry.

```sh
systemctl --user enable --now fleet-canonicals-snapshot.timer   # Linux
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist   # macOS
```


## 2026-11-17 (tuicr from homebrew-core)

### The Brewfile takes tuicr from homebrew-core; the `agavra/tap` tap is gone (ACTION, macOS)

The author's tap stopped at tuicr 0.19.1 on 2026-07-13, while homebrew-core carries the current
release (0.29.0 on 2026-11-17), so a Mac that installed from the tap has stayed on 0.19.1.
**ACTION, on each Mac that has the tap's tuicr:** `brew uninstall agavra/tap/tuicr`, then
`brew untap agavra/tap` and `brew install tuicr`. Arch is unaffected: it installs tuicr from `extra`.

## 2026-11-17 (mise task shell)

### `lint-tasknames` refuses an inline mise task that names no pipefail shell (ACTION, a repository with mise tasks)

An inline task in a mise config (a `run`, not a task file) must name its own `shell`, and a POSIX
shell there must set pipefail, for example `shell = "bash -euo pipefail -c"`; otherwise it is an
ERROR (`shell`), exit 1. mise ignores `unix_default_inline_shell_args` in a project's `mise.toml`, so
without the line `false | true` succeeds. A task file is exempt, as is a `shell` naming another
interpreter (`python3 -c`). **ACTION:** none of the home repositories has mise tasks yet; a
repository that adds them gives each inline task the line.

## 2026-11-17 (base pin)

### The base pins its Node in `mise.toml`; `.nvmrc` is gone

Nothing to do beyond the apply. The base's own Node pin, read by `tests/apply-suites.py` at every
apply and by `bootstrap-mac.sh`, moved from `.nvmrc` to `[tools] node` in `mise.toml`, still
26.13.0. Both readers already took `mise.toml` first. `.chezmoiignore` keeps the file out of the
home directory, and where `miseActive` is set the apply's trust step trusts it as the base source's
own configuration. Where mise is not active, fnm's switch-on-`cd` no longer finds a pin in the
source directory, so a shell there stays on fnm's default Node; the apply is unaffected, since it
selects the pin itself.

## 2026-11-17 (mise trust)

### `mise-fleet-trust`: the apply trusts the mise configurations the manifest opts in and writes mise's miserc (ACTION, a private layer whose manifest declares `miseTrust:` or that has mise settings for the miserc)

A new tool, deployed with a new apply step only where the generated config's `[data]` sets
`miseActive = true`; the step runs only where `mise` is installed. While `miseActive` is false or
absent, neither deploys and nothing changes. The step runs `mise-fleet-trust --base-source <source>`
outside any sandbox, which trusts:

- each project with `miseTrust: true` that is on disk here: its own top-level `mise.toml` and
  `mise.local.toml`, each by its path (`mise trust <file>`), never the project's directory as a
  prefix, so a configuration in a subdirectory or a dependency stays untrusted;
- the dotfiles source's own `mise.toml`, on every machine, with or without a manifest.

It also writes mise's miserc, `~/.config/mise/miserc.toml` (or under `$MISE_CONFIG_DIR`), replacing
it whole at every run: `ignored_config_paths` (every `node_modules`, `.venv` and `vendor` at any
depth inside each opted-in project, as an anchored glob such as `<project>/**/node_modules/**`, and
its `miseIgnore` paths) and `ceiling_paths` (each project's parent) as top-level keys, then
the domain's `~/.dotlocal/mise/miserc.extra.toml` verbatim. mise reads those settings before any
configuration file, so a `conf.d/` drop-in, or a `[settings]` table in the miserc, has no effect on
them. A fragment that sets either list is refused.

It re-runs when the tool or the source's `mise.toml` changes. A manifest `fleet-decl` cannot read,
an invalid `miseIgnore` entry or a refused fragment fails the step before any project is trusted,
and leaves the miserc as it was.

**ACTION, a private layer whose manifest declares `miseTrust:` or that ships
`dot_dotlocal/mise/miserc.extra.toml`:** add the trigger `run_onchange_after_trust-mise-configs.sh.tmpl`
from `overlay-skeleton/opt-in/`, which re-runs the tool when either changes, and a `miseActive` key in
that layer's own generated config, set with the base's. `overlay-doctor` reports a missing trigger or
one that does not hash both. The fragment is a new seam: see `docs/reference/private-layer.md`.

### `fleet-decl --check`: `miseTrust` and `miseIgnore` (ACTION, a private layer whose manifest lists a repository that commits a `mise.toml`)

Two new project keys in the fleet manifest. `miseTrust: true` is a project's opt-in to mise trust;
`miseIgnore:` lists paths inside the project whose mise configs are to be ignored. `--check` now
reads each project's checkout at its `path` on this machine and refuses, as `[miseTrust-missing]`,
one that tracks a `mise.toml` at its top level or holds a `.mise.secrets.sops.json` there and
declares no `miseTrust`. `true` trusts it; an explicit `false` is a recorded decline, accepted, and
the repository stays untrusted. No tag is exempt. It also refuses a `miseTrust` that is not an unquoted
boolean, a `miseIgnore` that is not a list of relative paths inside the project or sits on a project
without `miseTrust: true`, near-misses of either key, and a checkout whose `.git` git cannot read.
Nothing reads the keys yet beyond the check; they are the declarations a later apply step will
trust from.

**ACTION:** run `fleet-decl --check` (or `sh setup/overlay-doctor`) on each machine after applying.
For each `[miseTrust-missing]`, read that repository's `mise.toml` and declare a choice in its entry
in the private layer's manifest source: `miseTrust: true` to trust it, or `miseTrust: false`, with a
comment saying why, to decline. A third-party clone that commits a `mise.toml` needs a line too;
declining is the usual answer for one you do not work in. Details: [`docs/reference/fleet-manifest.md`](docs/reference/fleet-manifest.md).


## 2026-11-17 (tooling index)

### `tooling.md` is a one-line index; the full catalog is `~/.claude/tooling-reference.md` (new file)

Every session loads `tooling.md` on every request, so it now holds one line per tool (about 5KB,
down from 26KB). The full entries moved verbatim to `~/.claude/tooling-reference.md`, which is
deployed and never imported. Nothing to do on adopting it, beyond the apply. A private layer's own
tooling file can follow the same split.

## 2026-11-17 (heartbeat)

### `fleet-wait --heartbeat` is refused above 55 minutes (ACTION if a caller passes more)

A wake after Claude Code's one-hour prompt cache has expired rewrites the session's whole context at
the cache-write price instead of reading it, so a heartbeat over 55 minutes now exits 2 with the
reason. Any script or skill that passes a longer one must pass 50m or less.

## 2026-11-17 (context cap)

### A configurable context cap: `~/.dotlocal/claude/context-cap-percent` (optional)

The settings merge now reads an optional one-line file holding a whole percent from 1 to 100, and
sets `env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` to it. Claude Code then compacts main sessions and
subagents at that share of the auto-compact window. It is a plain setting, with no hook. With no
file, the key is removed from the live settings. A malformed file is reported and changes nothing.
Details: [`docs/reference/private-layer.md`](docs/reference/private-layer.md).

**ACTION, only if you want a cap:** write the percent, for example `50`, to
`~/.dotlocal/claude/context-cap-percent` (or ship it in the private layer), then apply.

## 2026-11-17

### `fleet-slot` no longer says go on a free slot while a grant is pending

Nothing to do. `fleet-slot check` and `wait` (one shared rule) treated a free slot as a go for
everyone, so in the gap between an arbiter's release and its grant a third session started work
inside the next holder's timed measurements. Now a free slot is a go only when the queue is empty;
with a non-empty queue it is a go for nobody when an arbiter grants, and for the queue's head alone
when none does. `check` exits 1 with `free, but a grant is pending`; `wait --free` means free with
no grant pending. `loop-time run` and the commit gate's warning read that exit unchanged.

### The commit gate and the landing gate run the suites through Nx; the shell selector and runner are retired

The base's pre-commit hook (the one `install-test-gate` writes) now runs
`python3 tests/apply-suites.py check` in a repository that has an `nx.json`: every suite through Nx,
on what is staged, each replayed from Nx's cache when the commit did not change its inputs. That
replaces `tests/select-suites.sh`: the Nx plugin's inputs, read from the same `tests/coverage.map`,
now decide what a commit re-runs. A repository without an `nx.json` (a private layer, today) keeps the
`tests/run-all.sh` path unchanged. The hook runs under the Node the repository pins, selected as the
apply selects it (through mise where mise is active, else fnm, else a `node` on PATH). A
`node_modules` that does not hold what `package-lock.json` names refuses the commit, naming the
`npm ci` to run; the hook never installs.

The landing gate is now `python3 tests/apply-suites.py land`: every suite uncached with
`RUN_MUTANTS=1` (so the mutant tests of test-image-bump.py and test-fleet-canonicals-requests.py
run), then `verify-task-io` over every cached suite (all but `test-mise-installed.py`, which checks
the machine and is never cached). It needs Linux and inotify-tools, and is refused elsewhere before
it runs anything.

Retired: `tests/select-suites.sh`, `tests/run-all.sh`, `tests/land-gate.sh`, and their suites
`test-select-suites.sh` and `test-run-all.sh`. The map's coverage check (a tracked file no line
claims, a suite naming a path it does not claim) moved from `select-suites.sh --check` into the
plugin, `node tools/nx/suites.js --check`, run by the new `tests/test-coverage-map.py`. Under Nx an
unclaimed path re-runs nothing when it changes, where the selector ran every suite for it, so that
check is now what holds a new file to a map line. One suite by hand: `npx nx run suite-<name>:test`
(with `--skip-nx-cache` to force it). `RUN_ALL_PROFILE` is gone; Nx's own `NX_PROFILE` gives task
timings. `setup/publish-check` runs `apply-suites.py check`.

Every run of the suites stays uv-offline (`UV_OFFLINE=1` unless the caller set it), now from
`apply-suites.py`'s Nx environment alone, since `run-all.sh` no longer sits between Nx and a suite.
The line naming `python3 tests/seed-uv-cache.py` when a uv-script suite fails on a package missing
from uv's cache moved from `run-all.sh` into `apply-suites.py`: `pre`, `check` and `land` print it
under the failing suite, and `post` writes it into its log.

**Between the pull and the apply, the base's commit hook checks nothing.** The hook generated by
the previous `install-test-gate` runs only when `tests/run-all.sh` exists, which it no longer does,
so it exits 0 without running a suite. The apply regenerates the hook (its trigger hashes
`install-test-gate`). Apply before committing to the base.

**ACTION, once per clone of the base, from a terminal** (a sandboxed session cannot write
`.git/config`):

```sh
git -C ~/.local/share/chezmoi config land.gate 'python3 tests/apply-suites.py land'
```

Until then `land check` fails at once, because the old value runs the deleted `tests/land-gate.sh`.

The comment in `.chezmoi.toml.tmpl` changed, so chezmoi warns that the config file template has
changed. `chezmoi init` clears the warning and changes nothing else: the edit is inside a template
comment, and the rendered config is byte-identical.

### The apply's Node pin may come from `mise.toml`, and runs through mise where mise is active

Nothing to do on a machine where mise is not active. `tests/apply-suites.py` (both apply hooks) and
`bootstrap-mac.sh`'s Node stage now read the pin from `[tools] node` in the repository's `mise.toml`,
else from `.nvmrc` as before; this repository still pins in `.nvmrc`. Both present and disagreeing
refuses the apply (and stops the bootstrap), naming both values. Where mise is active
(`DOTFILES_MISE_SHIMS` set) and `mise` is on `PATH`, the apply runs every Node command as
`mise exec node@<pin> --` with mise's installing and network access switched off, and refuses with
`mise install node@<pin>` when that version is not installed; elsewhere it uses fnm, then a `node` on
`PATH`, exactly as before. A repository with a `mise.toml` needs Python 3.11 or later (tomllib) as
the `python3` the apply hooks meet, and refuses the apply under an older one, naming the fix.

### `miseActive` now also puts mise's shims first on every PATH the base sets, and drops the direnv and fnm hooks

On a machine whose generated config sets `miseActive = true` (and only there; with it false or
absent every rendered file is byte-identical to before):

- `~/.zshenv` puts mise's shim directory (`~/.local/share/mise/shims`) first on `PATH` and exports
  `DOTFILES_MISE_SHIMS` naming it, and on Linux exports `SOPS_AGE_KEY_FILE`
  (`${XDG_RUNTIME_DIR}/sops-age-key.txt`). It still starts no process.
- `~/.zprofile` on macOS puts the shims first again after its Homebrew line, since path_helper
  reorders `PATH` for login shells.
- `~/.config/environment.d/session-env.conf` (Linux) gives the systemd user manager the shims first
  on `PATH`, `DOTFILES_MISE_SHIMS` and `SOPS_AGE_KEY_FILE`, so every user unit and every
  session-launched application gets them.
- The units and LaunchAgents that set their own `PATH` start it with the shims:
  `fleet-canonicals-requests` (in place of fnm's default alias), `fleet-canonicals-snapshot`, and the
  macOS `tmux-server` agent. The two units are templates now (`*.service.tmpl`); their targets are
  unchanged.
- `~/.zshrc` renders neither `eval "$(direnv hook zsh)"` nor the `fnm env` hook.

The shim directory and the key file are each one value in `.chezmoidata.yaml` (`mise_shims_dir`,
`sops_age_key_file`), which every one of these files renders. A private layer that builds its own
`PATH` reads `$DOTFILES_MISE_SHIMS` (`docs/reference/private-layer.md`, Shell). A machine switching
`miseActive` on should have its Node and Python installed through mise first: a shim exists only for
a tool with an installed version, and with the hooks gone nothing else selects one. Each change
takes effect when its reader starts again: a shell at its next start, the user manager's environment
when the manager next starts (usually the next login), a unit after `systemctl --user daemon-reload`,
a LaunchAgent when launchd reloads it.

### `miseActive`: a per-machine switch for mise, and the base's mise settings behind it (ACTION: `chezmoi init`)

A new key in the generated config's `[data]`, `miseActive`, never prompted and `false` by default,
like `machineSnapshot`. It lets one machine switch to mise before another while every apply stays a
full one: what is active on a machine is a value `chezmoi data` shows, not a question of what was
applied. While it is false or absent, the rendered home is unchanged. Set to `true` by editing
`~/.config/chezmoi/chezmoi.toml`, it deploys:

- `~/.config/mise/conf.d/10-base.toml`, the base's mise settings, named to load before any domain's
  drop-in: `min_version = "2026.11.5"` (an older mise refuses every command that loads configuration,
  though `mise --version` still answers), `use_versions_host = false` and
  `use_versions_host_track = false` (version lists from each tool's upstream, nothing reported to
  mise's author's server), and `idiomatic_version_file_enable_tools = ["node"]` (`.nvmrc` and
  `.node-version` obeyed). A later drop-in replaces a list setting whole, so a domain that sets that
  list states all of it. The base still renders no `~/.config/mise/config.toml`.
- A `run_before_` step, `run_before_create-mise-state-dir.sh`, creating mise's state directory
  (`$MISE_STATE_DIR`, else `${XDG_STATE_HOME:-~/.local/state}/mise`) at mode 700, narrowing a wider
  one, on every apply where `mise` is on PATH. mise keeps its trust records there, and an agent sandbox cannot create it.

Setting the key back to `false` stops future deploys only; a drop-in already deployed stays until
removed by hand. chezmoi data is per instance, so a private layer that gates its own mise files keeps
its own key in its own generated config and sets both together.

The source's own `mise.toml` and `mise.local.toml` are now in `.chezmoiignore`, so neither deploys as
`~/mise.toml`, and the repository hygiene suite refuses either one that would.

**ACTION, every machine:** `chezmoi init` once. The apply warns "config file template has changed"
until then; `init` keeps every answer and writes `miseActive = false`. Nothing else is needed until a
machine switches.

### `sops-key-loader`: the SOPS age key, decrypted into the runtime directory at login (ACTION, a Linux machine that sets `miseActive`)

A new tool, a systemd user unit that runs it at login (`sops-key-loader.service`, enabled through
`~/.config/systemd/user/default.target.wants/`), and one line in `~/.zshrc` that runs it when the key
file is missing. Linux only. All three deploy only where the machine's chezmoi data sets
`miseActive = true`; elsewhere `~/.zshrc` and the set of deployed files are exactly as before.

The tool decrypts the machine's age key from its `systemd-creds` user credential into the file
`SOPS_AGE_KEY_FILE` names, which must lie inside `$XDG_RUNTIME_DIR` (a tmpfs, gone at the last
logout), mode 600, through a temporary file linked into place: never a partial file, never wider
permissions, and a key file already there is left untouched. It never prints the key.

**ACTION, before setting `miseActive = true` on a Linux machine:** make the credential, from the key
on standard input, with `systemd-creds --user --name=sops-age-key encrypt - ~/.config/sops-key-loader/age-key.cred`
(another path goes in `SOPS_KEY_LOADER_CREDENTIAL`, another name in
`SOPS_KEY_LOADER_CREDENTIAL_NAME`, each set in both the shell and `~/.config/environment.d/`), and
make sure `SOPS_AGE_KEY_FILE` reaches both. Without the credential the unit fails, visibly, at
login and every new shell prints the loader's one-line error. `docs/reference/private-layer.md`,
"Tool configuration", has the row.

### A suite checks the installed mise at every apply where mise is active, and the mise binary keys every suite's cache

Nothing to do on adopting it. `tests/test-mise-installed.py` runs at every apply (Nx never caches it)
and is skipped, naming the path, unless the base's drop-in `~/.config/mise/conf.d/10-base.toml` is
deployed, which happens only on a machine whose chezmoi data sets `miseActive`. Where it runs, it
checks the installed mise in scratch data, state and cache directories under the machine's own mise
configuration: a pin resolves through its shim, a missing version fails where the drop-ins set
`auto_install = false` and `not_found_system_fallback = false`, an untrusted config is refused, a
dependency's config under `ignored_config_paths` is ignored, a SOPS file decrypts into a process with
a throwaway age key (on macOS also through the external `sops` with `SOPS_AGE_KEY_CMD`), and no age
key sits at a default key path. Each check also runs against a planted defect in every run and must
catch it. An active machine needs `mise`, `sops` and `age-keygen` on PATH, or the suite fails.

A new seam, `~/.dotlocal/mise/required-files`: the files a domain's mise setup needs, one per line;
one that is missing fails the suite and the apply (`docs/reference/private-layer.md`, "mise checks").

Every suite's Nx cache key now also holds a checksum of the `mise` binary on PATH (`cksum`), so a
cached pass does not replay after a package update moves mise. Not `mise --version`, which checks
for a newer release over the network and reports it on stderr, so its output changes from run to
run. The first apply after this one runs every suite, since every key changed.

### The apply ledger records when a post-apply run starts

Nothing to do on adopting it. `tests/post-apply.sh`'s run now appends a `post-start` event before its
first suite, and `apply-status` prints `post-apply running since <time> (<N> min)` for a run with no
result yet, or `post-apply did not finish` once a later apply began first; `--json` carries it as
`post_run`. A private layer's own ledger reader that rejects an event name it does not know needs to
accept `post-start`.

### The base's own gates run uv offline

Nothing to do on adopting it. `tests/run-all.sh` (so the commit gate and `tests/land-gate.sh`) and
the apply hooks' Nx runs now set `UV_OFFLINE=1` unless the caller set `UV_OFFLINE`, so a
`uv run --script` suite reads its pinned packages from uv's cache and fetches nothing. The new
`tests/seed-uv-cache.py` fills that cache with the network, and both apply hooks run it first, so
every apply refreshes it. On a machine that has not applied since, run it once by hand before
running a suite where there is no network.

### `hook-launcher`: the spelling hooks run through it

Nothing to do on adopting it; an apply deploys the tool and the two changed hook commands together.
The global `us-spelling-pre-commit` and `us-spelling-commit-msg` hooks now run
`hook-launcher "$HOME/.local/bin/us-spelling-lint" ...` instead of the tool directly. The launcher
takes mise's shim directory from `DOTFILES_MISE_SHIMS`, which the base exports only where
`miseActive` is true; where it is unset, or the directory it names is not on `PATH`, nothing
changes. Where that directory is on `PATH` and mise's `python3` starts, each hook
costs one extra `python3` start. Where mise's `python3` will not start in the repository (an
untrusted `mise.toml`, a config that does not parse, a Python release not installed, a SOPS file
whose key is not loaded), the hook used to refuse every commit there; now it takes mise's shim
directory off `PATH`, prints one stderr line per hook naming the fix, and runs the tool on the
machine's Python, its exit status passed through, so a British spelling still refuses the commit.
The launcher is shell on purpose (`tests/shell-allowlist.txt`).

### `fleet-canonicals`: no launch over SSH on macOS, and a launch fragment (a new optional seam)

On macOS, `up`, `refresh` and `resume` now refuse while `SSH_CONNECTION` is set, because an SSH
login cannot read the login Keychain and a Claude Code daemon it starts passes that on to every
background session after it. Start sessions there from a terminal at the Mac, or queue them with
`fleet-canonicals request` for the request runner's LaunchAgent. `refresh` refuses before it stops
anything. Linux is unchanged.

A domain may now supply `~/.dotlocal/fleet-canonicals/launch.env`, `KEY=VALUE` lines the tool
exports into the environment it starts `claude` in, read only when `SSH_CONNECTION` is unset; a
malformed line refuses the launch. Nothing to do without one; format and caveats in
`docs/reference/private-layer.md`, "Session launches". `FLEET_MANAGERNAME_CMD` is a hook for a
launchd-domain check on macOS that runs nothing unless set.

### `bootstrap-mac.sh` and `wt-bootstrap` follow `miseActive`

Nothing to do; a machine that has not switched to mise sees no change. Both read `miseActive` from
the `[data]` of the generated base chezmoi config, and absent or false means not switched. On a
switched machine, `bootstrap-mac.sh`'s Node stage runs `mise install` (the global default the mise
drop-ins name) and `mise install node@<.nvmrc>` from `$HOME`, instead of fnm; a new machine has no
config yet when that stage runs, so it takes the fnm path until switched. `wt-bootstrap` asks mise
which of a new worktree's pinned versions are not installed and reports them in one line naming
`mise install`, never installing them; the report does not change its exit status.
`bootstrap-mac.sh` also takes stage names (`sh bootstrap-mac.sh node`) to run only those stages.

## 2026-11-16

### A new skill: `hermetic-gates`

Nothing to do on adopting it; an apply deploys it. A gate, test suite or timed run takes no network
access, and only explicit cache-filling steps reach a package registry: why, and how to run a
package-manager workspace's checks offline. `test-independence` points to it.

### `claude-usage-override`: one temporary override for every usage throttle (ACTION, a private layer with its own)

A new tool. `claude-usage-override set --until <ISO 8601 time with zone> --reason <text>` writes
`${XDG_STATE_HOME:-~/.local/state}/claude-usage/override`; `status [--json]` is the one reader every
usage throttle shares (exit 0 active, 1 none or expired, 3 malformed); `clear` ends one early. While
it is active, the throttles this machine runs on its own stand down; at the expiry they return by
themselves, because every reader compares the expiry with the clock, so nothing needs cleaning up.
`set` refuses an expiry in the past, one without a zone, an empty reason and an expiry more than 21
days ahead, and the reader refuses a file whose expiry is more than 21 days after it was set: three
weekly windows is room to run to the limit, reset, and run again, and anything longer belongs in
each tool's own configuration. A missing, unreadable or malformed file, or a reader that cannot
run, means not active. The service's own limit at 100% is not affected.

**What reads usage state, and what each does now** (enumerated by listing `private_dot_local/bin/`,
`dot_claude/` and its skills, `docs/`, then a case-insensitive search for usage, ramp-down, 7d,
seven_day, weekly, pace, threshold, USAGE_, rate_limit and percent, gitignore-aware and with `-uu`;
the `-uu` pass added only `node_modules/`, `.nx/` and `.pytest_cache/` files and a linked worktree):

- `fleet-canonicals-queue` (`serve-requests`): the `usage` check, which refuses `up`, `refresh`,
  `resume` and `init` at `request-usage-threshold` (85) of the 7-day window, is not applied while
  the override is active; the served request's result file and audit line carry a `usage_override`
  note. Every other check is unchanged. An expired or malformed override is named in the refusal.
- `fleet-canonicals` `wait-for-reset` and `resume-at`: read the reset times to wait for, and throttle
  nothing; unchanged.
- `statusline-command.sh`: renders the usage windows and hands the payload to a domain's recorder,
  if one is installed; display only. It now adds `· override to <day time>` to the usage segment
  while an override is active, and `· override invalid` for a malformed one, calling the reader
  only when the override file exists.
- `claude-usage-report`: reports the weekly-limit history; unchanged.
- `fleet-slot`, `fleet-wait` and the queue's session-name lookup read the per-session usage files
  for a session's name only; unchanged.
- Skills `parking-and-handoff` (a usage threshold as a reason to checkpoint) and
  `canonical-takeover` (the queue's 85% refusal) now name the override and how to check it; so do
  `docs/reference/fleet-sessions.md` and `fleet-canonicals --help`.

**ACTION, in a private layer that ships its own usage throttles** (a ramp-down hook, a pacing
advisory, a spawn gate): have each one consult `claude-usage-override status` before acting, so one
override stands all of them down (`docs/reference/private-layer.md`, "Usage throttles"). A layer
with none has nothing to do.

## 2026-11-15

### `fleet-wait`: a second heartbeat for the same session is refused

A `fleet-wait` (not `--once`) now writes a record under the fleet state directory's `heartbeats/`,
keyed by the session name (resolved as `fleet-slot` resolves who ran a command), and holds an
exclusive flock on it until it exits. A second wait for the same session finds the lock held, prints
`fleet-wait: REFUSED: ...` to stderr, writes nothing and exits 2; exit 0 still means a wake. Liveness
is the lock, not a pid (which a sandboxed command cannot check) and not a clock: the kernel frees
the lock on any death, SIGKILL included, so a stopped heartbeat can be replaced at once. A leftover
record after a kill is harmless. `fleet-wait --armed [--json]` lists the live records and, apart,
the stale ones. A session with no resolvable name gets a per-process key, so two such sessions are
not told apart. No action needed.

### `launchagent-status`: LaunchAgents that are deployed but not loaded (macOS)

A new tool, `launchagent-status [--dir DIR] [--problems] [--json]`. launchd loads every plist in
`~/Library/LaunchAgents` at the next graphical login, not at once, so a deployed agent can sit
unloaded with nothing saying so. The tool compares the directory with launchd and reports each agent
as loaded, `NOT-LOADED`, `loaded-elsewhere`, disabled or unreadable; exit 1 on a problem, 3 when it
cannot tell (not macOS, or the gui domain is unreadable). It does not detect a loaded agent that runs
a stale copy of a changed plist. On a Mac, `apply-status` (bare or `status`, and `--json`) now ends
with an `agents` line from it, report only, exit codes unchanged; on Linux nothing changes. No action
needed; a Mac gets the tool at its next apply.

### `canonicalLaunchSettings`: a seat's own Claude Code settings, merged at launch

A new fleet-record key. A canonical may declare `canonicalLaunchSettings: <path>`, relative to
`${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`, naming a JSON file in settings.json's shape. Every launch
`fleet-canonicals` composes (up, refresh, resume and the request runner) deep-merges it into the
`--settings` JSON it passes, keeping its own `env.CLAUDE_CODE_TMPDIR`. A declared file that is missing,
is not a JSON object, or sets `env.CLAUDE_CODE_TMPDIR` refuses the launch, and `refresh` refuses
before it stops the old session. A seat that declares nothing launches exactly as before. Lists merge
across Claude Code's settings scopes, so such a file narrows a seat by denying, not by listing less.
`fleet-decl --check` reports `[canonicalLaunchSettings-value]` for a bad path. Nothing to do on a
machine whose record declares none.

### macOS: a tmux server started in the Aqua session (ACTION, once per Mac)

A new LaunchAgent, `~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`, runs the tmux server as
`tmux -D` under launchd from login, in the Aqua session. Panes of a server first started over SSH run in
the Background session, where nothing can show a consent dialog or read the login Keychain; with the
server started here, `tmux` over SSH attaches to it and its panes stay in Aqua. The base deploys it but
does not load it. At the Mac's screen, after saving the work in any open tmux session (this ends the
running server): `tmux kill-server; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`.
Then `launchctl managername` in a new pane prints `Aqua`. Linux is unaffected.

### Two new skills: `test-independence` and `visual-baselines`

Nothing to do on adopting them; an apply deploys them. `test-independence` (no test depends on another test or
on run order) and `visual-baselines` (keeping visual-regression screenshot baselines from bloating git history:
batch commits, a commit-path size guard, per-section images, measuring growth, and what Git LFS needs first).
`visual-baselines` reads a domain half at `~/.dotlocal/skills/visual-baselines.md` where the private layer
supplies one; without it the generic skill stands alone.

### The apply leaves a ledger: `apply-status`, a kept refusal report, an alert on refusal

Nothing to do on adopting it; the hook paths are unchanged, so no `chezmoi init` is needed for the
base. The base's two apply hooks (`tests/apply-suites.py`) now append one line per event to
`~/.local/state/dotfiles/apply.log` through the new `apply-status` tool (`start`, `skipped`,
`refused`, `deployed`, `post-pass`, `post-FAIL`, each with the source head), so a session can learn
what an apply did on a machine without anyone pasting the terminal. `apply-status` shows this
machine's latest apply per instance; `apply-status wait --since <time>` blocks until both instances
deployed (exit 0), one was refused (1) or it timed out (3).
A refused apply's report moves from the temp directory to `~/.local/state/dotfiles/pre-apply-<time>.log`
(newest 5 kept), and the alert hook (`~/.config/dotfiles/alert`) is now also called on a refusal,
with a message beginning `dotfiles pre-apply: apply REFUSED: `. The first apply that ships this uses
the source copy of the tool, so it works before the tool is installed. A private layer may append its
own `start` and `deployed` lines with `apply-status append --hook`; its hooks never need to refuse.
A `chezmoi apply -n` preview and a hook script run by hand are recorded as `dry-run` and `by-hand`
and ignored by `apply-status` and `wait`. The alert hook is started detached, so a slow notifier
never holds up a refused apply. `wait --since` needs a time with a zone (`Z`, `+HH:MM` or epoch).

### `lint-tasknames`: fixture directories are skipped, and `validate` is faulted only on evidence

Nothing to do on adopting it. Directories named `fixture`, `fixtures` or `__fixtures__`, or starting
`fixture-` or `fixture_`, are no longer walked: a build file there is input a test hands to the code
under test, so its names are not the repository's tasks, and renaming them would change what the test
measures. The header counts the skipped directories, so the skip never reads as coverage. The triad
rule for `validate` no longer fires when a task's own body shows no live target, which faulted every
`validate` that hands off to a runner script; it now fires only when the body inspects the machine
with nothing live in sight, the same positive-evidence rule `check` and `verify` follow.

### `lint-tasknames`: an allowance file for names an upstream tool dictates

Nothing to do on adopting it; with no allowance file every run says `allowances: none` in its header
and behaves as before. A domain may now list names that mirror an upstream tool's subcommands in ONE
file, `~/.dotlocal/lint-tasknames/allowances.toml` (or `$LINT_TASKNAMES_ALLOWANCES`), one
`[[allowance]]` table each with `repo` (the manifest project name), optional `path`, `mirror`,
`surface`, `names` and `reason`; `docs/reference/private-layer.md` has the schema. A covered name is
INFO instead of WARN; a colon or a triad misuse stays an ERROR; an allowance that names no current
task is a stale WARN, and a `--fleet` run reports one whose repository the fleet lacks.

Under `--strict` each surface is run, and it must be the mirrored tool itself (first word equal to
`mirror`, no slash): no shell, stdin closed, `NO_COLOR=1`, 10 seconds, 1 MiB of output, ANSI stripped,
every name a whole word in stdout or stderr. A name merely mentioned in the tool's prose passes, so the
writer's review stays the control. A worktree or subdirectory run is matched to its main checkout by
git, `.worktrees` is no longer linted as part of a repository, and a manifest entry the reader cannot
parse is exit 2 rather than misattributed. A malformed file, a `path` not normalized, or a
non-numeric `LINT_TASKNAMES_SURFACE_TIMEOUT` or `LINT_TASKNAMES_SURFACE_MAX_BYTES` is exit 2.

### `prose-lint`: a repository's mechanical prose rules as a gate

Nothing to do on adopting it; a repository without a `.prose-lint.toml` is checked against nothing,
and the tool says so on stderr and exits 0. It is the words-level sibling of `doc-lint`: pattern rules
(a regex per line of prose, with message, optional corpus and context exemptions, and the source sets
and paths it applies to), three structural checks (a contrastive-phrase count per file, runs of
clipped sentences, paired unescaped dollar signs in a paragraph), report-only rules shown with
`--report`, and reviewed known exceptions. Everything repository-specific lives in the repository's
own TOML config (`--config`, `$PROSE_LINT_CONFIG`, else `.prose-lint.toml` at the root); a bad or
mistyped key, an unreadable file or frontmatter that is not YAML is exit 2, naming the key or path. Frontmatter is read with PyYAML, pinned in the tool's `uv` header,
so it needs `uv` and a first run that can fetch the package.

## 2026-11-14

### `register-lint --citations`: do the ids a repository cites resolve to register entries

Nothing to do on adopting it; without the flag the tool behaves as before. `register-lint
[register-dir] --citations [paths...]` checks citations instead of entry shape: every id of the
register's own prefix (read from the entry filenames, never configured) cited in `AGENTS.md`,
`CLAUDE.md`, `docs/reference/`, `.claude/rules/` and the register's own entries, or in the paths
given, must name an entry. The padded id, the short id and a bare `#NN` all count. It also refuses an
id defined twice, an id in both the open and closed directories, and an entry file off the register's
width, and it fails on a register with no entries or a run that scans no citation. A repository that
carries its own copy of such a gate can drop it for this.

### `loop-time`: `run-group`, a pressure series in every record, `report --percentile`

Nothing to do on adopting it; results files written before it read as before. `run-group <decl>
--loops a,a,b` times several loops at once from a barrier, each in its own scratch directory; its
records share a `group` id and are marked `concurrent`. Every record gains a `pressure` series
(peak, median, p90 and min of CPU, I/O and memory pressure and load, read about once a second) and
an `io_baseline`; both are recorded only, no guard reads them. On macOS, which has no pressure
files, CPU busy and free memory stand in, with no I/O numbers. `report --percentile 90` adds a
nearest-rank percentile per cell. `cpu_seconds` is now each command's own (read from `wait4`), which
matters only once samples overlap.

---

## 2026-11-12

### The global gitignore defaults for local agent settings match at any depth

The skeleton's defaults `.claude/settings.local.json` and `.claude/*.local.json` are now
`**/.claude/settings.local.json` and `**/.claude/*.local.json`. A pattern with a slash in it is
anchored to the repository root, so a directory's own `.claude/` inside a repository was not
covered. Claude Code then appended the `**/` form to the global ignore file itself, and the next
apply removed it again.

**ACTION, in the private overlay:** in `dot_gitignore_global`, replace those two lines with the `**/`
forms, then apply. Until then `overlay-doctor` reports both as `MISSING`.

### `fleet-wait`: a heartbeat for a coordinating session with no cron or `/loop`

New tool. `fleet-wait --heartbeat 30m`, run through the Bash tool's background mode, exits at the
earliest of the deadline or a fleet change since it started, and the exit wakes its session. Skill
`fleet-messaging` ("Staying awake") says how the hub arms it; `fleet-wait --help` lists the events.
It reads only files other tools already write. Nothing to do on adopting it. A seat-missing or
stale-snapshot event needs the snapshot timer running (`fleet-canonicals-snapshot`).

### The session snapshot reads the fleet record in bulk; two LaunchAgents leave Background

`fleet-canonicals snapshot` named its seats by asking `fleet-decl` about one seat at a time, twice a
pass: 1 + 2N `fleet-decl` runs and N `hostname` runs, each `fleet-decl` several `yq` processes. On a
work machine with 29 seats a pass took about 15 s under load, and the snapshot LaunchAgent took 31 s
to 169 s against a 45 s `snapshot-max-age`, so `status`, `up` and the request runner refused on a
stale snapshot. It now reads the record four times a pass, whatever the seat count, and reads
Claude Code's pid records once rather than once per seat. The request runner's fleet rate limit
counts the seats the same way. The seats named are unchanged: the same test, in the record's order.

`fleet-decl` gains `--values-list <key>`: `<project><TAB><item>` for each item of every project's
`<key>` sequence. `--values` cannot serve a sequence, since it prints the list as YAML gives it.

**ACTION, on each Mac that loaded them, after the apply:** the `fleet-canonicals-snapshot` and
`fleet-canonicals-requests` LaunchAgents now declare `ProcessType` `Standard`. macOS throttles a
`Background` job hard: the same snapshot took 5.31 s from a terminal. An apply rewrites the plist
file, but the agent loaded by hand keeps its old settings until it is loaded again, from a terminal:

```sh
for a in fleet-canonicals-snapshot fleet-canonicals-requests; do
  launchctl bootout "gui/$(id -u)/local.dotfiles.$a" \
    && launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/local.dotfiles.$a.plist
done
```

A Mac that never loaded one leaves it unloaded: `bootout` fails for it and its `bootstrap` is skipped.
The `machine-snapshot` agent stays at `Background`, with low-priority I/O, on purpose: it must not add
to the load it measures. An SSH shell on the Mac works as the terminal here (measured on a Mac, 2026-11-12).

**Check it took**, with `machine-snapshot` as the control that is still `Background`:

```sh
for a in fleet-canonicals-snapshot machine-snapshot; do
  printf '%s: ' "$a"; launchctl print "gui/$(id -u)/local.dotfiles.$a" | grep 'spawn type'
done
```

A reloaded agent reads `spawn type = daemon (3)`, and the control `background (5)`. An agent still
reading `background (5)` was not reloaded. Measured on a Mac, 2026-11-12.

## 2026-11-11

### The apply runs its suites through Nx; the hand-built pass records are retired

`tests/pre-apply.sh` now runs every suite through Nx (`nx run-many -t test`, by way of the new
`tests/apply-suites.py`) and aborts the apply on a failure, as before. Nx replays a suite from its
cache when the suite's inputs did not change since it last passed on this machine, and runs every
suite whose inputs did. A suite's inputs are its `tests/coverage.map` paths, the shared core, the
tool versions it runs through, and `SANDBOX_RUNTIME`, which Claude Code sets in a sandboxed command:
a pass recorded inside a session's sandbox therefore never replays in a terminal, nor the reverse.
This replaces three records the pre hook kept or read: the full-pass ledger and the selection
against it, the same-tree skip, and the commit gate's pass credit (the gate no longer writes one).
`tests/post-apply.sh` runs every suite through Nx with `--skip-nx-cache`, detached, and alerts and
writes `post-apply.last` as before; it no longer records a pass.

What an apply needs now: **Node at the version `.nvmrc` pins (26.13.0).** With `fnm` on PATH every
Node command runs as `fnm exec --using=<pin>`; without fnm, a `node` on PATH of the pin's major is
used. Anything else refuses the apply with a line naming the fix. Before the suites, `npm ci` runs
only when `node_modules` does not hold what `package-lock.json` names (the first apply in a checkout,
or after a lockfile change); it reaches the npm registry, or the mirror the machine's own npm
configuration names, and its failure refuses the apply.

What the apply prints: one line as the run starts (the Node used, and whether `npm ci` ran or was
skipped) and Nx's summary on a pass, including how many suites were read from the cache. A failure
prints the same "apply ABORTED" block as before: the failing suites, the full log, a re-run command
per suite. `DOTFILES_SKIP_PRE_APPLY=1`, `DOTFILES_SKIP_POST_APPLY=1` and the skip while a suite tool
is missing are unchanged, and so are the hook paths, so the hooks need no `chezmoi init`. The apply
does warn "config file template has changed, run chezmoi init": this change edited a comment in
`.chezmoi.toml.tmpl`, and chezmoi compares the template's text, not what it renders to. `chezmoi init`
once clears the warning and changes nothing else, since every prompt in it is asked only once
(corrected 2026-11-12; this entry first said no `chezmoi init` was needed, without the warning). The
first apply on each machine runs every suite, since no pass is recorded under the new key yet.

**ACTION, on each machine, before the first apply of this change:** `fnm install 26.13.0`, then
check it with `fnm exec --using=26.13.0 node --version`. Without it that apply is refused, naming the
same command. A fresh Mac gets it from `bootstrap-mac.sh`, which now installs the pin.

**ACTION, optional, after that apply:** these files are no longer read or written, and can be
deleted (the first is under the base source's git directory; the others are under
`${XDG_STATE_HOME:-$HOME/.local/state}`):

- `~/.local/share/chezmoi/.git/pre-apply/passed`, and its directory `~/.local/share/chezmoi/.git/pre-apply/`
- `~/.local/state/dotfiles/pre-apply.history`
- `~/.local/state/dotfiles/pre-apply.last-profile.tsv`
- `~/.local/state/dotfiles/gate-passed`, where a terminal commit wrote one

`post-apply.last`, the `post-apply-*.log` files and `<git dir>/post-apply.lock` stay in use.

## 2026-11-10

### `kb project --domain` writes one capped `CLAUDE.local.md`

A domain's Tier-1 slice is now one file, `index/projections/domains/<slug>/CLAUDE.local.md`: a
generated header, a pointer line per record (name, description, `~`-anchored path), and the full text
only of records marked `inline: true` (a new optional, linted frontmatter field). It no longer writes
`AGENTS.md`, `CLAUDE.md` or `GEMINI.md` there; any left from an earlier run are ignored by the checks
and can be deleted. Two new `kb.toml` keys: `domain_projection_max_bytes` (the cap; `kb project
--domain` refuses to write over it) and `projection_path_root` (the path prefix; set it where a
commit gate checks the tree out elsewhere). Bare `kb project --check`, and so any commit gate that
runs it, now also refuses a stale or over-cap slice for every domain directory present.

### `fleet-repo link`: a project's private knowledge, loaded through a `CLAUDE.local.md` symlink

A manifest project may declare `kbDomain: <slug>` (shape checked by `fleet-decl --check`, which also
learns `canonicalContext:`, a path to a knowledge-base record). `fleet-repo link [<project>...]` makes
`<repo root>/CLAUDE.local.md` a symlink to that domain's projection under the kb root, adds the name to
the clone's `.git/info/exclude`, and only reports (exit 1) a regular file, a link to elsewhere, a
dangling link or a domain the kb config does not list. `fleet-repo clone` and `update` run it for their
project and never fail on it. A private layer that wants every machine to converge calls
`fleet-repo link` (no name: all declaring projects) from its apply; the base needs nothing from you.

### Claude Code sessions run Nx with no daemon; `NX_SOCKET_DIR` is retired

The base's session `env` now sets `NX_DAEMON=false` and `NX_ISOLATE_PLUGINS=false`, and removes the
`NX_SOCKET_DIR` (`~/.nx/s`) an earlier apply wrote: the merge gained a retired-key list for that.
The shared socket directory let two workspaces' daemons break each other, and from Nx 24.0.3 no
socket directory passes inside the sandbox at all (skill `working-with-nx`, section 1). Nx in a
terminal is unchanged. A project that worked around either with its own per-checkout
`NX_SOCKET_DIR` can drop that after the apply.

### `fleet-slot wait`

Blocks until the timing slot is free (or the caller's) and, with `--load N`, the load is under N,
then runs a command: the wait for untimed heavy work, which never takes the slot.

### A session-state snapshot, written outside every sandbox

`fleet-canonicals snapshot` writes each seat's state (live, dead or unknown) to
`$FLEET_STATE/sessions.json` from `claude agents --json`, Claude Code's pid records and the daemon
roster. `status`, `up` and `clean` use a snapshot no older than `snapshot-max-age` (45 s): a seat it
reads as unknown shows `UNKNOWN (<why>)`, never `MISSING`, and `up` starts neither a live nor an
unknown seat. A stale snapshot makes them refuse; a missing one gives a note and the direct reads
these verbs made before. The request runner refuses while it is stale.

**ACTION.** Each machine's owner enables the timer once, from a terminal:
`systemctl --user enable --now fleet-canonicals-snapshot.timer` on Linux, or on macOS
`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist`
(the `fleet-canonicals-snapshot.service` unit and the `local.dotfiles.fleet-canonicals-snapshot.plist`
LaunchAgent ship with the base, not enabled). Until it runs, nothing changes.

## 2026-11-09

### leak-guard: a domain may run it warn-only; a crash says so

`~/.dotlocal/git-leak-policy` takes an optional `mode=warn`: every finding and refusal is printed
("leak-guard: WARNED") and the commit or push goes through. No mode line, or `mode=enforce`,
refuses as before; any other value enforces and says so. `hook-doctor` reports such a machine as
WARN-ONLY, not DARK. Separately, a new-branch push to a remote holding a commit the clone lacks no
longer ends the guard silently, and any unexpected exit now prints
`leak-guard: internal error at line N (exit S), refused`.

### fleet-canonicals: init, and a fleet rate limit that scales

`fleet-canonicals init [--up] <name>` brings a never-launched seat to the point `up` accepts it: a
first-launch handoff from the record and its pointer. `request-limit-fleet` now defaults to `auto`,
max(10, 2 × the seats declared for the machine); a number in the config still wins. A machine with
more than five seats therefore allows more lifecycle requests per hour than before.

### One shape of apply-time testing on every OS: selected suites before, every suite after

`tests/pre-apply.sh` no longer runs every suite before each apply (about 4 minutes on Linux). It
runs only the suites `tests/select-suites.sh` selects for the paths that differ between the newest
tree in the pass ledger (`<git common dir>/pre-apply/passed`) and the working tree, and runs every
suite when no such tree is known. A failure aborts the apply **on every OS, macOS included**; the
macOS report-only clause is gone, and macOS now records and skips passed trees as Linux does. A
selected-only pass records nothing, since only a full pass proves a tree.

The new `tests/post-apply.sh`, wired as `[hooks.apply.post]`, returns at once and runs every suite
detached, one run at a time. A full pass on a clean tree is appended to the ledger; a failure calls
the alert hook (below) and either way `~/.local/state/dotfiles/post-apply.last` holds a one-line
result (time, tree, pass or FAIL, log path); the newest 5 logs stay beside it.
`DOTFILES_SKIP_POST_APPLY=1` skips it.

**ACTION.** Every machine runs `chezmoi init` once, so its generated config gains the post-apply
hook. A private layer may install an executable `~/.config/dotfiles/alert`; it is run with one
argument, a line naming the failing suites and the log. The base names no notification service, and
without the file a failure is still recorded in the status file.

### Claude Code sessions get `NX_SOCKET_DIR`, so Nx works in a sandbox again

`~/.claude/settings.json`'s `env` gains `NX_SOCKET_DIR` = `~/.nx/s` (the base's settings block, merged
into whatever `env` the live file and the private layer's fragment hold). Without it, once any
unsandboxed Nx run creates `/tmp/.nx/<uid>`, a sandboxed session's Nx can no longer place its plugin
sockets and every gate in a deep checkout fails ("Failed to load N Nx plugin(s): Attempted to open
socket that exceeds the maximum socket length"). Skill `working-with-nx`, section 1, has the detail.
**It helps only where the session's sandbox may write `~/.nx`**, which the shared Nx cache needs
anyway: a private layer that does not grant `~/.nx` in `sandbox.filesystem.allowWrite` should. A
new session has it; whether a running one picks up an `env` change without a restart is not
measured.

## 2026-11-08

### Catching up from 2026-11-06 in one pass: every ACTION through 2026-11-08, in order

A machine whose base predates the 2026-11-06 move of the standards into `~/.claude/standards/` has
the entries below, from here down to that one, to act on. This is the same set in the order to do
it; each step names the entry that explains it. Skill `dotfiles-update` has the general walk, which
this follows. The private-layer steps happen in that layer's repository, before either apply.

1. **Note where you are, pull both instances, regenerate the config.**
   `git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short`, then pull the base and
   the private layer, then `chezmoi init` once, so the generated config gains the pre-apply hook
   (2026-11-07, "The base's commit gate runs only the suites a commit can break"). Nothing new is
   required in the Brewfile since 2026-11-06; `uv` (already listed) is needed by `fleet-slot`,
   `loop-time`, `land` and the request queue.
2. **In the private layer, before applying:**
   - Remove any copy of the always-on rules the base now ships in `~/.claude/standards/` from the
     layer's own always-on context, such as `~/.dotlocal/claude/CLAUDE.md` (2026-11-06, ACTION).
   - Write `~/.config/fleet-canonicals/config` for the session fleet: `hub`, `handoffs`,
     `place-commit`, `stage-check`, and the queue's `request-any` and `never-touch` (both default
     to `director-canonical`) and `slot-arbiter`. Leave `slot-arbiter` unset to let the director
     arbitrate once the fleet record declares it, first come, first served until then (2026-11-08,
     "`fleet-slot` goes first come, first served"). `fleet-canonicals --help` lists its keys and
     defaults, `fleet-slot --help` the `slot-arbiter` key; `docs/reference/fleet-sessions.md` has the
     setup steps.
   - Declare the fleet's sessions in the fleet record (`canonical`, `canonicalLaunchDir`,
     `canonicalMachines`), the director among them.
   - For a repository hosting sessions started in its subdirectories: `claudeDirSettings` on its
     entry, one complete file per directory, and the repository ignoring each
     `<directory>/.claude/settings.json`. A directory session's grants go only in its own file.
     Claude Code reads the root's `.claude/settings.local.json` for every session in the
     repository and saves there an approval from any of them, so keep the root's
     `claudeLocalSettings` to what every session may have. `claude-project-settings check` (step 7)
     reports each permission rule in that root file, and any leftover
     `<directory>/.claude/settings.local.json`, as drift to resolve: a rule a seat needs is declared
     in that seat's own file, and each is removed from the root's (2026-11-08, `claudeDirSettings`,
     ACTION, "`claude-project-settings check` reports permission rules in a shared root file",
     ACTION, and "permission rules declarable in a directory's file").
   - Optionally, `ensureAllow` in the settings fragment for rules every machine should allow
     (2026-11-08, `ensureAllow`).
   - Optionally, the domain's always-on context budget in `~/.dotlocal/context-budget`
     (2026-11-08, "`context-footprint` takes a domain budget").
   - A clone whose integration branch is not its remote's default:
     `git config worktrunk.default-branch <branch>`, or `git-branch-gone` judges against the wrong
     branch and refuses (2026-11-08, `git-branch-gone`).
3. **Apply both instances,** `chezmoi apply` then `chezmoi-overlay apply`. Every suite runs first;
   on macOS a failing suite is reported and the apply goes ahead.
4. **On a work-domain machine, after the apply:** `rm ~/.local/bin/image-bump` if it exists
   (2026-11-08, "`image-bump` deploys in the personal domain only", ACTION).
   Where only some sessions should start on a bare `up`, set `autostart-default = false` in the
   `fleet-canonicals` config and `canonicalAutostart: true` on each always-on seat (2026-11-08,
   "on-demand seats"). On any machine that ran `loop-time` before, `rm -rf ~/.cache/loop-time`
   once no timing run is going (2026-11-08, "`loop-time`'s default scratch moves").
5. **After the apply, from a terminal, for the request runner** (2026-11-08,
   "`fleet-canonicals request` and `serve-requests`", ACTION):
   - Linux: `systemctl --user daemon-reload`, then
     `systemctl --user enable --now fleet-canonicals-requests.timer` if this machine serves requests.
   - macOS: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist`.
     Where a managed profile refuses it, run `fleet-canonicals serve-requests --loop` in a tmux pane
     instead (2026-11-08, `--loop`); it stops with the pane.
6. **Where no status line runs,** sessions cannot be named from its usage file. `fleet-slot` and
   `loop-time` fall back to `FLEET_SLOT_AS`, then the agents listing; set `FLEET_SLOT_AS` per session
   where the listing is unreadable, or pass `--slot-holder` (2026-11-08, "`fleet-slot` names its
   caller").
7. **Confirm:** `sh ~/.local/share/chezmoi/setup/overlay-doctor`, then `context-footprint` (the
   global context grew by about 50 KB on 2026-11-06), then `claude-context-probe` and
   `claude-context-probe --fleet` from an ordinary terminal, then, where the manifest declares
   project settings, `claude-project-settings check`, resolving each rule it reports (step 2).

New tools with nothing to configure, for reference: `fleet-slot`, `land`, `loop-time`,
`verify-task-io` (Linux only), `bing-webmaster`, `git-branch-gone` with the worktrunk alias
`wt done`, and skill `working-with-nx`. `fleet-canonicals status` has a fourth verdict,
`LIVE-UNLISTED`. A push to the publish remote is gated only in a clone that sets
`dotfiles.publishRemote`.

### `fleet-canonicals`: on-demand seats, `canonicalAutostart` and `autostart-default`

- A canonical no longer has to start on a bare `up`. Set `canonicalAutostart: false` on its
  fleet-record entry, or `autostart-default = false` in the `fleet-canonicals` config (default
  `true`), and a bare `up` and `resume-at` leave it down. `up <name>` starts any seat, and the new
  `up --all` starts every one. `status` shows a down on-demand seat as `off (on demand)`, not
  `MISSING`, and exits 0 for it. `fleet-decl --check` refuses a `canonicalAutostart` that is not an
  unquoted boolean. A machine that sets nothing behaves as before.
- To make a domain opt-in: `autostart-default = false` in its config, then `canonicalAutostart: true`
  on each seat that must always run.

### `loop-time`'s default scratch moves to `~/.cache/agent-scratch/loop-time`

- The old default, `~/.cache/loop-time`, was outside the one place under `~/.cache` an agent may
  delete, so a timing run's scratch (gigabytes of an Nx cache) was left for a person. The new root is
  deletable by the session and aged out by the scratch tmpfiles rule on Linux. `LOOP_TIME_SCRATCH`
  still overrides it.
- A machine that ran `loop-time` before keeps the old directory: remove `~/.cache/loop-time` by hand
  once no timing run is going.
- Skill `scratch-copies` and the scratch hook's stop message now say to clean only what a session
  created while subagents it dispatched still run, never by age or name pattern.

### `image-bump` deploys in the personal domain only — ACTION on a work-domain machine

- `.chezmoiignore` now leaves `~/.local/bin/image-bump` undeployed where `domain` is `work`. The tool
  stays in the base, since it is generic; its suites still run from the checkout on every machine.
- Ignoring stops future deploys only. **On a work-domain machine that already has it, remove it after
  the apply:** `rm ~/.local/bin/image-bump`.
- Its InRelease check now reads the signed text from `gpgv --output -` instead of a file gpgv is
  asked to write, and a gpgv that verifies but returns no text is refused (exit 4) rather than ending
  in a traceback. That was the `FileNotFoundError …/InRelease.text` seen with a newer GnuPG; verified
  on GnuPG 2.4.9 only.

### `fleet-canonicals`: a seat whose job went `done`, and a row stuck at `working`

- `claude agents --json` leaves out a session whose job state is `done` although its process runs,
  and a turn end sometimes writes no final state, so an idle session stays listed `working`.
- `refresh` and `down` now act on a `done` seat with a live process: the process is treated as the
  session, with the same self-refusal, handoff gate and worktree warning. `up` and `resume` still
  refuse it, as before.
- In `serve-requests`, a queued `refresh` or `down` for such a seat, and any request for a `working`
  row with no `waitingFor`, is served only when every live pid record for the session says `idle`
  and its transcript's last turn ended; otherwise it waits. A record saying `shell` (a background
  shell still running) is not idle.
- `fleet-canonicals-queue live-holders` prints the pid and session id as two more tab-separated fields.

### `context-footprint` takes a domain budget; `claude-context-probe` reports REFUSED

- `context-footprint` reads an optional `~/.dotlocal/context-budget`, one positive integer of tokens,
  as the domain's budget. `CONTEXT_BUDGET_TOKENS` still wins, and the default stays 25000. A
  malformed file is reported and the default used. A private layer may add the file; nothing breaks
  without it (`docs/reference/private-layer.md`, "Context budget").
- `claude-context-probe` reports a distinct `REFUSED` verdict when the model declines a probe prompt,
  with a line quoting the refusal; its session prompt is reworded. `--fleet` shows a failed
  `bg-launch` as `no (exit N: <first line of stderr>)`. Its suite no longer reads the machine's real
  managed settings, which made four hook rows fail on a managed machine.

### Smaller changes

- `~/.claude/settings.json`: the base declares `awaySummaryEnabled: false`, so the idle recap is off
  on every machine.
- `claude-worktree-hook` refuses `wt remove` without `--foreground` in a session: a background removal
  moves the worktree into worktrunk's trash and deletes it from a detached process that the end of
  the command can kill, leaving the trash full. Empty an existing `.git/wt/trash` by deleting the whole
  directory once no entry is a worktree `git worktree list` still names.
- `fleet-slot`'s description says which work needs the slot is the domain's practice: a timed sample
  always; gates and builds as the domain decides, since the commit gate and `land check` only warn.
- `test-overlay-doctor.sh` stubs the domain for its Tier W cases, which failed on a work machine.

### `fleet-canonicals`: Remote Control at launch, `remote-control` and `canonicalRemoteControl`

- A new `fleet-canonicals` config key, `remote-control = true|false` (default false), and a
  per-canonical override in the fleet record, `canonicalRemoteControl: true|false`. When on, `up`,
  `refresh` and `resume --fork` launch the canonical with `--remote-control <name>`, so it is
  reachable from the Claude app under its own name. A queued `resume` runs `claude respawn <id>`,
  which takes no other argument; whether a respawned session keeps Remote Control is unmeasured.
  Nothing changes for a layer that sets neither. `fleet-decl --check` refuses a
  `canonicalRemoteControl` that is not an unquoted boolean.
- `fleet-decl --canonical` now prints a declared `false` (exit 0) instead of reading it as not
  declared; an absent key is still exit 1.

### `claude-project-settings`: permission rules declarable in a directory's file

- A `claudeDirSettings` file, the one merged into `<directory>/.claude/settings.json`, may now hold
  `permissions.allow`, `.ask` and `.deny` lists, so a seat that needs a rule every time carries it
  in its own file. An allow rule that grants a whole tool (a bare name such as `Bash`, or `Bash(*)`,
  `Bash(:*)`, `Bash()`) or names `~/.ssh`, `~/.gnupg` or `~/.claude` is refused. The root's
  `claudeLocalSettings` file still takes no permission rules: Claude Code saves approvals into the
  same arrays there, and that file reaches every session. `validate --seat <file>` checks a
  directory's file by hand; `validate` with no file applies each file's own rules. Nothing changes
  for a layer that declares no rules. Each rule declared is a change to that session's permissions,
  approved by a person rule by rule.

### `claude-project-settings check` reports permission rules in a shared root file — ACTION

- Claude Code's rule, the same on every machine (v2.1.211 and later): a repository root's
  `.claude/settings.local.json` is read by every session in the repository, wherever it started, and
  a "Yes, and don't ask again" approval from any of them is saved there. In a repository whose
  sessions start in subdirectories, one session's approval therefore reaches all of them unseen.
- For a project that declares `claudeDirSettings`, `check` now reports, as drift (exit 1), each
  permission rule (`permissions.allow`, `.ask`, `.deny` entries) in the root's live
  `settings.local.json`, naming it, and each `<directory>/.claude/settings.local.json` in a declared
  directory: a file from before v2.1.211 that Claude Code still reads for a session started there.
  `apply` is unchanged and removes nothing. The resolution is to remove the rule from the root file,
  first declaring it in a seat's own file if that seat needs it (the entry above). A project without
  `claudeDirSettings` sees no change. The header (`--help`), skill `claude-config-layers` (§5a),
  `docs/reference/private-layer.md` and `docs/reference/fleet-sessions.md` state the two-file rule.
- **ACTION, for a layer with `claudeDirSettings`:** keep the root's `claudeLocalSettings` to what
  every session in the repository may have, with each directory's grants in its own file. Run
  `claude-project-settings check` after the apply, declare in a seat's own file any rule it reports
  that the seat needs, remove each from the root's `settings.local.json`, and move a leftover directory `settings.local.json`'s sandbox grants
  into that directory's declared file before deleting it.

### `fleet-canonicals serve-requests --loop`: the request runner as a long-lived process

- `fleet-canonicals serve-requests --loop [--interval SECONDS]` serves the queue, then again every
  `SECONDS` (default 60) until SIGINT or SIGTERM, which end it with status 0 between passes. Each
  pass prints what a one-shot run prints; a pass that fails is reported on stderr and the loop goes
  on. It is the fallback for a Mac whose managed profile refuses to load the LaunchAgent: run it in a
  tmux pane. Without `--loop` nothing changes, and `--interval` alone is a usage error. Nothing to
  change in a private layer.

### `claude-project-settings` writes settings for sessions started in a subdirectory: `claudeDirSettings` — ACTION

- A manifest entry may now map directories inside its repository to settings files:
  `claudeDirSettings: {<directory>: <file>}`, the directory relative to the entry's `path`, the file
  under the same closed rules as `claudeLocalSettings`. `apply` merges each into
  `<directory>/.claude/settings.json` by the same rule (declared keys win, an array replaces the live
  one), because Claude Code (v2.1.211 and later) reads `settings.local.json` only at the repository
  root and `settings.json` only from the session's starting directory. Each file is that
  directory's complete declaration; nothing is shared or inherited by the tool, so a grant every
  directory needs is written in each. A directory that is absolute, `.`, holds a `.` or `..` segment,
  or resolves outside the repository is refused, as is a `settings.json` git tracks. `fleet-decl`
  gains `--entry-map <project> <key>`, and `--check` accepts `claudeDirSettings` and reports
  `[claudeDirSettings-value]` for a malformed one. A manifest using only `claudeLocalSettings` sees
  no change.
- **ACTION, for a layer with a session started in a subdirectory of a repository:** declare
  `claudeDirSettings` on the repository's entry, one file per directory under
  `dot_dotlocal/claude/projects/`, listing every grant that directory's session needs. Make the
  hosting repository ignore each `<directory>/.claude/settings.json` (the tool refuses a tracked
  one). The opt-in trigger already hashes every file in that directory; `overlay-doctor` now also
  requires the trigger for a manifest that declares only `claudeDirSettings`. Note that the root's
  `.claude/settings.local.json`, from `claudeLocalSettings` or from approvals Claude Code saves,
  still applies to every session in the repository, subdirectories included.

### `fleet-slot` goes first come, first served until a director is declared

- The director seat is standard, and `director-canonical` stays the default of `request-any`,
  `never-touch` and `slot-arbiter`, but no tool may wait on a director that does not exist yet.
  `fleet-slot` now counts the default arbiter only once the fleet record declares
  `director-canonical` for this machine. With no arbiter (that, an unreadable record, or
  `slot-arbiter =` set empty) a request on a free slot takes it, and a release passes the slot to
  the next in the queue; each such grant is recorded `first-come`, `grant` is refused, and `status`
  prints an `arbiter` line saying which applies. Before, a request on such a machine stayed queued
  for good. An explicit `slot-arbiter` is used as written, so a private layer that sets it sees no
  change. `fleet-canonicals` and its request queue already acted only on declared canonicals; the
  skills `parking-and-handoff`, `fleet-messaging`, `canonical-takeover` and
  `docs/reference/fleet-sessions.md` ("Before a director runs") now say what applies until a
  director runs. Nothing to change in a private layer.

### `fleet-slot` names its caller without the status line

- `fleet-slot check` (no holder) read the calling session only from the status line's usage file,
  so on a machine where the status line is not allowed it treated a held slot as someone else's, and
  `loop-time run` then refused even the holder. It now falls back to `FLEET_SLOT_AS` (set it in the
  session's environment to name the session), then to the agents listing, which it asks only when
  the slot is held. `loop-time`'s records now carry the holder's name for an `own` slot found this
  way. A holder named by argument (`fleet-slot check NAME`, `loop-time run --slot-holder NAME`) works
  as before. Nothing to change; a launch may set `FLEET_SLOT_AS` per session where the listing is
  unavailable.

### The settings fragment may ensure allow rules: `ensureAllow`

- `~/.claude/settings.json`'s `modify_` script reads a new fragment key, `"ensureAllow": [rule, ...]`.
  Each rule missing from `permissions.allow` is appended and nothing is removed, so the grants the
  app accretes survive; `permissions.allow` itself is still never declared. A private layer that
  wants a rule on every machine lists it there. Nothing to change otherwise.

### The request queue refreshes a stopped session still listed `blocked`, once it parked

- After an idle stop, a session whose last turn asked its human something stays in the live
  listing as `blocked`, with no process behind it, and every verb read it as running. A queued
  `down` or `refresh` is now served for it when no live pid record holds the name, the daemon roster
  (`~/.claude/daemon/roster.json`) lists no worker for it, and its handoff pointer names a placed
  file recorded after it started. Anything else still waits. Nothing to change in a private layer.

### `git-branch-gone` and `wt done`: a merged branch leaves the remotes too

- New tool `~/.local/bin/git-branch-gone <branch> [--delete]`. It deletes a branch from each remote
  only after proving that remote's own tip is in the clone's integration branch, then confirms the
  deletion with `ls-remote`. Without `--delete` it reports and changes nothing. A clone whose
  integration branch is not its remote's default sets `git config worktrunk.default-branch <branch>`
  (as `wt config state default-branch set` does), or the tool judges against the wrong branch and
  refuses.
- New worktrunk alias in the generated user config, `wt done <branch>`: `wt remove`, then
  `git-branch-gone --delete`. It is for a person at a terminal; an agent runs the two commands. No
  remove hook deletes a remote branch. Nothing to change in a private layer.

### `fleet-slot`: the timing slot in a file every session can read; `loop-time run` refuses while another session holds it

- New tool `~/.local/bin/fleet-slot`. Sessions sharing a machine take turns at heavy work: `request`
  joins the queue, an arbiter `grant`s the slot, the holder `release`s it; `status` shows the holder,
  how far overdue (a slot is never released automatically), the queue and the last slots; `check`
  says whether the slot is free or yours. It decides and sends nothing. State is under the fleet
  state directory (`~/.local/state/fleet-canonicals/slot/` by default), which sessions that use
  `fleet-canonicals request` can already write.
- **`loop-time run` now refuses (exit 6) while another session holds the slot**, before anything
  runs and before each sample, and every record carries a `slot` field. `--ignore-slot` measures
  anyway and the records say so. On a machine where nobody uses the slot it is always free, so
  nothing changes there.
- `land check` and the commit gate `install-test-gate` writes warn, never refuse, when another
  session holds the slot. A gate already installed picks the warning up when it is regenerated (the
  base's own on apply; a layer's when its installer runs again).
- **ACTION**, only where sessions take turns: name who may grant with `slot-arbiter = <names>` in
  `~/.config/fleet-canonicals/config` (default `director-canonical`). Someone granting from a
  terminal, outside any named session, passes `--as <name>`, and that name must be on the list.

### A push to the publish remote runs `setup/publish-check` first

- The base now tracks `.githooks/pre-push`, which the fleet's `run-repo-gates` hook runs. A push to
  the remote `git config dotfiles.publishRemote` names (by name or URL) runs `setup/publish-check`,
  the full suite set included, and is refused unless it passes; only `main` from `HEAD` is published.
  Every other push, the forge's included, is not gated. Nothing to change in a private layer; a
  clone with no `dotfiles.publishRemote` is never gated.

### On macOS, `claude-scratch-hook` now acts

- It required a session's scratch root to sit directly under the literal `/tmp`, after resolving
  symlinks; macOS resolves `/tmp` to `/private/tmp`, so on a Mac it never removed or measured
  anything. It now compares against `/tmp` resolved the same way, so a Mac's session scratch roots
  (`/tmp/c-*`) are measured and removed at session end as on Linux. Nothing to change in a private
  layer.

### `DOTFILES_SKIP_PRE_APPLY=1` skips the pre-apply suite run, loudly

- For the apply a suite depends on (a tool or configuration only that apply deploys), where the run
  could not pass first: `DOTFILES_SKIP_PRE_APPLY=1 chezmoi apply`. It prints that it skipped; the
  next apply runs every suite again. Nothing to change in a private layer.

### `fleet-canonicals request` and `serve-requests`: a sandboxed session asks for a lifecycle action, a runner outside the sandbox checks and runs it

- `fleet-canonicals request <up|down|refresh|resume> <name> --reason <text> [--as <requester>]`
  writes one request into `~/.local/state/fleet-canonicals/requests/` and runs nothing. It refuses
  `--force` and `--stub`, a name not declared for this machine, a `never-touch` name and a second
  request for a canonical already queued. The requester is the calling session's name where it can
  be read, else `--as`.
- `fleet-canonicals serve-requests` serves the queue once, outside every sandbox: it refuses a stale
  request (ten minutes), one for a canonical with another queued or running, any verb for a name a
  live process holds while the sessions list shows no live row for it, a request for another
  canonical from a requester not on `request-any`, a
  self-refresh unless `allow-self-refresh = true`, more than three actions per canonical or ten for
  the fleet an hour, everything while `requests/PAUSED` exists, `up`, `refresh` and `resume` at 85%
  of the 7-day window unless exempt, and `up` and `resume` in an untrusted workspace; otherwise it
  runs the plain verb (`resume`: `claude respawn` on the last session). A stop of a session that is
  working is not refused but waits, queued with a `waiting` result, until the session is idle or the
  request is stale. A result file per request, a line in
  `~/.local/state/fleet-canonicals/requests-audit.jsonl` (none while waiting), no notification.
- What the runner launches inherits the runner's environment. Its units now put fnm's default Node
  (`~/.local/share/fnm/aliases/default/bin`) on `PATH`, so a launched session has `node`, `npm` and
  `npx`, and the queue no longer passes on `uv run`'s own environment. **ACTION after the apply, on
  each machine whose timer is enabled:** `systemctl --user daemon-reload`, since systemd keeps the old
  unit until it reloads; a LaunchAgent already bootstrapped is reloaded with `launchctl bootout` and
  `bootstrap`.
- `fleet-canonicals status` has a fourth verdict, `LIVE-UNLISTED`: a live process holds the name
  (by Claude Code's per-process records) though `claude agents --json` omits it. It is not OK, so
  `status` exits non-zero, and `up` refuses such a name rather than start a second session. Inside a
  sandbox other sessions' processes are hidden, so the check finds nothing there and both behave as
  before. A script that parses `status` and knows only OK, MISSING and DUPLICATE should learn it.
- New configuration keys in `~/.config/fleet-canonicals/config`, each with a default, listed in
  `fleet-canonicals --help` and `docs/reference/fleet-sessions.md`. A private layer that wants a
  person to request for any canonical adds that name to `request-any`.
- The queue is `fleet-canonicals-queue`, Python run by `uv run --script`; `request` and
  `serve-requests` need `uv` on `PATH`.
- Two schedulers ship, neither enabled or loaded: the systemd user units
  `fleet-canonicals-requests.service` and `.timer` (every minute), and the LaunchAgent
  `local.dotfiles.fleet-canonicals-requests` (every 60 seconds). **ACTION, per machine that should
  serve requests, by its owner from a terminal:** `systemctl --user enable --now
  fleet-canonicals-requests.timer` on Linux, or `launchctl bootstrap gui/$(id -u)
  ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist` on macOS. A machine with no
  private layer also needs the requests directory writable from sessions (inside the
  `~/.local/state/fleet-canonicals` grant the fleet setup already makes) and its canonicals in a
  fleet record; `docs/reference/fleet-sessions.md`, setup step 10.

### An apply of a tree that already passed is not tested again

- `tests/pre-apply.sh` records a pass as the source's HEAD tree and the OS, in
  `<git common dir>/pre-apply/passed`, when every suite passed on a clean tree, and skips the run
  when a clean tree with the same tree and OS is in it, saying so in one line. A dirty tree is never
  skipped or recorded; macOS, where the run reports without gating, records nothing. A re-apply of a
  tested commit no longer costs the whole suite set. Nothing to change in a private layer.

### New skill `working-with-nx`: Nx behavior verified in the installed source

- The cache and where it lives (`~/.nx`, shared by every checkout), inputs and `affected`, `--nxBail`,
  profiling and the task-graph file's edge shape, plugins and atomizers, and two sandbox cases; each
  point names the Nx file it was read from and the version (24.0.2), so it can be re-checked after an
  upgrade. It fires on Nx's own failure text. Nothing to change in a private layer.

## 2026-11-07

### The base's commit gate runs only the suites a commit can break; every suite runs before `chezmoi apply`

- **The pre-commit hook in this source repository is scoped.** `tests/select-suites.sh` reads the
  staged paths and `tests/coverage.map`, which declares the source paths each suite reads, and runs
  only those suites (`tests/run-all.sh --only`). The fail-safe is every suite: a staged path in the
  shared core (the runner, the git isolation, the selector, `install-test-gate`, `git-staged-run`,
  the gitconfig) or one no suite claims runs them all. `sh tests/select-suites.sh --check`, run by
  `test-select-suites.sh` on every gated commit, refuses a tracked file the map neither claims nor
  exempts, so a new file needs a line in the map.
- **Every suite now runs before an apply instead.** The generated config gains a
  `[hooks.apply.pre]` running `tests/pre-apply.sh`; a failing suite aborts the apply before
  anything is written, naming the suite, a log with its output and the command that re-runs it.
  While git, python3, uv, jq, yq, gitleaks or wt is missing (a first apply) it skips, saying so.
  An apply of the base therefore takes as long as the whole suite set; `chezmoi apply --dry-run`
  runs it too, as chezmoi runs hooks on a dry run.
- **On macOS it reports and does not abort, for now.** Twelve suites fail on the Mac today (GNU-only
  spellings among them), failures no commit gate saw because commits are made on Linux; a Mac apply
  lists them in full and goes ahead, until the suite set passes there.
- **Every machine: run `chezmoi init` before the next `chezmoi apply`.** The hook lives in the
  generated config, which only `chezmoi init` regenerates (it keeps every answer; nothing is
  prompted). In that order the apply that brings the scoped commit gate is already preceded by the
  full set; a machine that applies without it gets the scoped gate and no full run anywhere.
- `install-test-gate`: a repository that ships `tests/select-suites.sh` gets the scoped gate; one
  that does not keeps running `tests/run-all.sh` whole. A private layer's gate is unchanged, and
  regenerating it changes nothing until the layer adds a selector and a map of its own.

### New tool `land`: a landing gate recorded against the git tree

- `land check` runs the repository's gate command (`git config land.gate '<command>'`) on a clean
  working tree and, on exit 0, records HEAD's tree hash as passed in `<git common dir>/land/passed`.
  `land` (or `land merge`) then moves the integration branch (`land.branch`, default `main`;
  `land.merge` `ff` or `no-ff`) only when that tree has a recorded pass, the branch is an ancestor
  of HEAD and the tree is clean. A later commit, amend or rebase changes the tree, so the gate must
  run again. `land status` previews; nothing is pushed. See `land --help` for the exit codes.
- Python run by `uv run --script`, standard library only, like `loop-time`. Nothing to change in a
  private layer; a repository opts in by setting `land.gate`.

### New tool `verify-task-io`: audits an Nx workspace's declared task inputs and outputs

- `verify-task-io [--workspace DIR] [--static] [-- project:target ...]` runs each cached Nx target
  alone, cache skipped and isolated from the workspace's own cache and daemon, under an
  `inotifywait` watch, and reports reads no declared input covers and writes no declared output
  claims. Exits 0 clean, 1 on a gap, 2 when the measurement cannot be trusted, 3 on a usage error,
  4 on a machine that cannot trace. See `--help` and the script's header.
- Linux only: it needs `inotifywait` from inotify-tools, which this base does not install; a Linux
  machine without it, and every macOS machine, gets a one-line refusal (exit 4) and nothing else.
- A workspace keeps its judged exceptions in `.verify-task-io.toml` at its root, each with a reason;
  the tool needs one `nx:noop` target in the workspace as its control.
- A full run executes every cached target, so it is never wired to a commit hook.
- Python run by `uv run --script`, standard library only, like `loop-time`.

### New tool `bing-webmaster`: Bing Webmaster Tools search statistics, read-only

- `bing-webmaster sites|queries|pages|page-queries|traffic` prints a site's Bing statistics as
  JSON, newest bucket first, dates as ISO 8601; `--since YYYY-MM-DD` trims. See `--help`.
- It reads one API key from `~/.config/bing-webmaster/api-key` (mode 600, refused otherwise). A
  machine without that file gets a one-line error and nothing else changes. The key covers every
  site verified to the Microsoft account that made it, and the tool never prints it or a request URL.
- Python run by `uv run --script`, standard library only, like `loop-time`.

### `claude-project-settings` accepts write paths outside the home directory under declared roots

- A private layer may list absolute directories, such as a network share's mount, in
  `~/.dotlocal/claude/write-roots` (one per line); a project's `allowWrite` may then name a path at
  or under one of them. Without the file nothing changes: every entry must still be `~/...`. A bad
  root (the filesystem root, the home directory or a parent of it, a protected directory, a glob or
  a relative path) fails the run before anything is written. See `docs/reference/private-layer.md`.

### `loop-time` gains setup/teardown, env with a private scratch directory, and find/replace edits

- A loop may declare `setup` and `teardown` (lists of commands) that run in the checkout root around
  every sample in every mode; teardown also runs when the sample fails or is interrupted, and neither
  is counted in the sample's time. A failing setup aborts the sample with no record.
- A declaration or a loop may declare `env` (string values; the loop wins), applied to setup,
  `cold_prep`, the command and teardown. `{scratch}` expands to a private per-project directory under
  `~/.cache/loop-time` (or `LOOP_TIME_SCRATCH`), `{root}` to the checkout. `cold = "fresh-scratch"`
  empties `{scratch}` before each cold sample and refuses to remove anything outside that root, so a
  cache shared across checkouts can be pointed at it instead of being reset. Records list the env key
  names set, never values.
- A scenario's `edit` may be `{ find, replace }` (first occurrence; refused when `find` is absent) as
  `plant` already could, so a harmless edit to a JSON file is possible.
- No action needed; existing declarations run unchanged.

### New tool `loop-time`, and the first Python tool run by `uv run --script`

- `loop-time` times a project's iteration loops (a commit gate, one test, the full local gate) from a
  TOML declaration, in cold, warm, per-change-scenario and sequence modes, and reports medians. A
  scenario plants a defect and requires the loop to fail on it, so a loop that is fast because it
  skipped a check is reported as blind. See `loop-time --help`.
- It is written in Python with inline script metadata and needs `uv` on `PATH` (it starts in about
  20 ms once `uv`'s cache is warm). `uv` is in the Brewfile; a machine without it cannot run the tool.
- `tests/run-all.sh` now also runs `tests/test-*.py` suites whose shebang is
  `#!/usr/bin/env -S uv run --script`. Such a suite fetches its pinned `pytest` on first run, so
  that run needs the network; a machine without `uv` prints a `SKIP` line for it.

## 2026-11-06

### `~/.claude/CLAUDE.md` imports the standards in depth from `~/.claude/standards/` — ACTION

- Six new files, each the only copy of its rules, imported by the global `CLAUDE.md`:
  `verification.md`, `corrections.md`, `autonomy.md`, `delegation.md`, `working-style.md` and
  `sessions.md`. They hold the always-on rules that are true on any machine: verification
  discipline, propagating a correction, when to decide and when to escalate, choosing a delegate's
  model, everyday working habits, and the always-on parts of parking, knowledge-base writes and a
  session fleet.
- **ACTION:** a private layer that carried any of these rules in its own always-on context (its
  `~/.dotlocal/claude/CLAUDE.md`, or a projection it imports) removes its copy, keeping only what is
  true of that domain alone, so no session loads a rule twice. The global file grows by about
  50 KB; `context-footprint` shows the new total.

### `image-bump`: a container image installed by hand has an `install` kind of `manual`

- A container descriptor with `install = {"kind": "manual", "steps": [...]}` is for an image put in
  place by hand on a host the tool cannot drive. `check`, `latest` and `validate` work as before;
  `deploy` prints the steps and exits 4. The deploy-only fields (`volume`, `vm_unit`, `container`,
  `service`, `checks`) are not required, and `validate` refuses one that is present.

## 2026-11-04

### `fleet-canonicals`: the launch prompt is reworded, and a launch checks where its handoff came from (ACTION where pointers name other places)

- **The launch prompt describes the session** instead of assigning a persona: "This session is
  `<name>`, `<identity>`. The previous session's handoff is at `<handoff>`: read it first and resume
  the work it describes." The old "You are … Read … and follow it" was refused by a cautious
  safety filter as a prompt injection.
- **A launch refuses a handoff outside the places the tool writes or reads handoffs**: the staging
  directory, the `--stub` directory, and the `handoffs` and `handoffs-search` trees of
  `~/.config/fleet-canonicals/config`. A symbolic link, or a path that climbs out with `..`, is
  refused too. Where the handoff sits in a git repository it must be committed and unchanged since
  its last commit. `up` prints `REFUSED <name>` with the reason, on `--dry-run` too, and `refresh`
  and `down` refuse before stopping anything.
- **ACTION** on a machine whose pointers name a handoff anywhere else (a pointer set by hand with
  `handoff --set`, outside staging and the configured trees): set `handoffs = <dir>` in the config,
  or `handoffs-search` to a tree that holds them, before the next launch. Check with
  `fleet-canonicals up --dry-run`, which refuses exactly what a launch would.

## 2026-11-03

### `fleet-canonicals`: a missing handoff refuses the launch; `stage-check`; `place` empties staging (ACTION to adopt the check)

- **A launch refuses a pointer whose handoff file is gone**, and a missing pointer. `up` prints
  `REFUSED <name>` with the reason, on `--dry-run` too (it rehearsed such a launch before);
  `refresh` and `down` refuse in their handoff check, before stopping the session, `--force`
  included. Before, the launch composed "Read <missing file> first" and exited 0.
- **New config key `stage-check`** (`FLEET_STAGE_CHECK`): an executable that `stage` runs as
  `<check> <draft>`; non-zero refuses the draft, prints the check's findings, and stages nothing.
  A configured check that is not an executable file refuses every `stage`. **ACTION** for a
  domain whose handoffs repository has commit gates: point `stage-check` at a script that runs those
  gates on a draft outside the repository, so a draft is refused where its author can fix it rather
  than at the hub's `place` commit. Unset, `stage` behaves as before.
- **`place` now removes a staging copy once nothing can need it**: its exact content is in some
  commit of its same-named placed copy, and no pointer names it. It prints `removed` lines (`would
  remove` on `--dry-run`) and a `kept <n>` count for copies whose content is in no commit, listed
  on a dry run. The first run on a machine with a long-standing `handoff-staging/` removes most of
  it; read `place --dry-run` first. `docs/reference/fleet-sessions.md` and skills
  `parking-and-handoff` and `canonical-takeover` are corrected to match.

### Setting up a fleet: one reference; a work machine retires the base's hooks (ACTION where hooks are barred)

- **New reference `docs/reference/fleet-sessions.md`**, the one place for running the
  long-running named sessions on a machine: the roles (a canonical per project, the hub that writes
  the handoffs repository, the human), the handoff lifecycle step by step with its commands and
  paths, which files are machine-local until placed, **which directories each role's Bash sandbox
  must be able to write** (every canonical: `~/.local/state/fleet-canonicals`; the hub: the
  handoffs repository; the session verbs `up`, `refresh`, `down`, `dedupe`, `resume`, `resume-at`
  and `clean` run outside the sandbox), and a setup checklist for a new machine, each step with the
  output that proves it worked. **ACTION** for a machine bringing up a fleet: follow its checklist.
- Skills `parking-and-handoff` and `canonical-takeover` corrected against the tool: a launch does
  not check that the handoff its pointer names exists (seed a pointer before the first `up`);
  `place` copies, it does not move, and nothing empties `handoff-staging/`; a stub handoff breaks
  the chain until `place --accept-broken-chain`. `fleet-canonicals place --help` now says "copy".
- **A machine that may not run Claude Code hooks retires the base's.** The base's settings merge
  declares three hook entries, all `claude-worktree-hook`; `retiredHooks` is applied after the
  base's block, so it removes them. **ACTION** on a managed machine that bars hooks: add
  `"claude-worktree-hook"` to `retiredHooks` in the private layer's settings fragment and
  re-apply `~/.claude/settings.json` (`docs/reference/private-layer.md`, "Settings").
- **The machine-snapshot sampler's Linux timer is opt-in on the work domain too**, as its macOS
  agent already was: with `domain = "work"` and no `machineSnapshot = true`, neither
  `machine-snapshot.service`, `.timer` nor the link enabling it is deployed.

### Publishing is checked: `setup/publish-check`

- **Before the base is pushed to the remote other machines pull from**, `sh setup/publish-check`
  (the remote is `git config dotfiles.publishRemote`) must pass: a clean tree on `main` already on
  `origin`, a fast-forward, every deployed path added, deleted or renamed since the last publish
  named in the changelog lines added since then, every tool in `dot_claude/tooling.md`, every skill
  that reads a domain fragment listed in `docs/reference/private-layer.md`, `context-lint` and the
  suites. Read-only; it prints the push command. `AGENTS.md` makes it the step after every push to
  `origin`. A consuming machine needs nothing: the entries since its last apply now cover each
  shape change.
- `docs/reference/private-layer.md` gains a "Tool configuration" section: the files
  `fleet-canonicals`, `hc-status` and `ntfy-inbox` read, what each holds and what happens without it.

### `fleet-canonicals` ships from the base; its domain values come from a config file (ACTION for a private layer that shipped it)

- **The tool that launches, checks and closes the long-running named sessions a per-repo record
  declares (`canonical*` keys) is now in the base**, with its two suites, so a machine with only the
  base and a record can run the same fleet. **ACTION:** a private layer that shipped its own
  `~/.local/bin/fleet-canonicals` deletes it in the same change, and the machine then applies BOTH
  instances: with both managing the file, `overlay-doctor` reports a collision.
- **Its domain values moved from built-in defaults to `~/.config/fleet-canonicals/config`**, one
  `key = value` per line, written by the private layer: `handoffs` (where `place` puts staged
  handoffs), `handoffs-search` (the tree searched for a placed copy, default the handoffs
  directory), `hub` (the session that places, named by `stage`) and `place-commit` (default
  `false`). No default names a path any more: with no file, `place` refuses and `status` skips its
  unplaced-handoff check. **ACTION:** a domain that stages and places handoffs writes this file;
  `fleet-canonicals --help` has the keys. Each key has an override variable (`FLEET_HANDOFFS_DIR`,
  `FLEET_HANDOFFS_SEARCH`, `FLEET_HUB`, `FLEET_PLACE_COMMIT`); `FLEET_PROGRAM_DIR` is gone.
- **`FLEET_CLAUDE_CMD` is the one override for the `claude` binary**, for launch, `rm`, `attach` and
  fork alike; `FLEET_CLAUDE_BIN` is gone. The help's environment list is now complete.
- **New verb `clean [--dry-run]`** removes the scratch roots (`/tmp/c-<short name>-XXXXXX`) of
  sessions that are gone, for a machine where no session-end hook can remove them. It keeps every
  root a running session may own, any root younger than 10 minutes and any path of another shape,
  and removes nothing when the sessions list cannot be read.
- **`wait-for-reset` and `resume-at` run from `--at` alone** on a machine that records no usage
  reset times; without `--at` they now say so rather than "not cached yet". A recorded 5-hour reset
  is still read when present.
- Fixed: the "handoff is NEWER than the transcript" note in `resume` never fired (it read the
  pointer file whole, set-at line included); `resume`'s wake ran GNU `timeout`, absent on a stock
  Mac; `resume` read transcripts from a fixed path instead of `FLEET_TRANSCRIPT_DIR`.
- `status`'s unplaced-handoff summary names the configured handoffs directory.

### The four fleet skills ship from the base, each completed by an optional domain half

- **`canonical-takeover`, `parking-and-handoff`, `fleet-messaging` and `kb-tier0-writes` are now base
  skills**: the procedures for launching and taking over a named long-running session, parking it
  and handing over, deciding whether and how one session messages another, and proposing a change to
  an always-on knowledge base. Each ends by pointing at `~/.dotlocal/skills/<name>.md`, where a domain
  names its hub, its handoffs repository and its own incidents; without one the skill stands alone.
  **ACTION:** a private layer that shipped these skills under `~/.claude/skills/` deletes its copies
  in the same change (`overlay-doctor` reports the collision otherwise) and moves its domain
  specifics into the fragments.
- **`fleet-messaging` has a no-messaging mode**: where a session has no `ListAgents` or `SendMessage`
  tool, coordination goes through committed handoff files and the human, and the skill says what
  replaces each kind of message.
- The launch text describes the record model (`canonical*` keys in the manifest), not the retired
  per-repository kickoff scripts.

## 2026-11-02

### `alert-digest`: what is new in the alerts since a reader last looked

- **New tool `alert-digest --reader <name> --triage <where to look>`**, meant for a hook at every
  turn of one session: it prints the `ntfy-inbox` messages that reader has not been shown, the
  Healthchecks checks (from `hc-status`) that went into or out of `down` or `grace` since its last
  report, and a reader failing; and nothing at all when nothing changed. It always exits 0, so a hook
  never blocks a turn. A `grace` is reported only when it lasts past one read, so a job that is a few
  seconds late on most cycles stays quiet. `--session-start` repeats standing problems for a new
  session, and `--project DIR` makes it do nothing unless `CLAUDE_PROJECT_DIR` is `DIR`, so one
  user-level hook serves one project's sessions.
- Where Claude Code hooks are not permitted, it still runs by hand: `alert-digest --reader <name>
  --triage <where>` prints the same digest once.
- `ntfy-inbox` gains `show --new <reader>`: the messages that reader has not been shown, from a
  cursor per reader (the last 24 hours on a first look).
- Skill `claude-config-layers`: a hook that runs your own tools for one project's sessions belongs in
  the user layer, scoped with `CLAUDE_PROJECT_DIR`, and a `UserPromptSubmit` hook ends with
  `|| true`, since its exit 2 blocks the prompt in every session.

### `image-bump` moves the pins of an image build's pinned-inputs file

- **A descriptor with an `artifact` field** (`release-file` or `release-deb`) moves one `file` or
  `deb` line of a pins file per architecture, after a signature check: a `cosign` bundle over the
  release's checksums file, or the apt suite's signed `Release`. `check` resolves and scans every
  architecture before it writes any, so the files never disagree on a version. A first pin with
  fixable findings is an exception for approval (exit 3), not a refusal.

## 2026-11-01

### `hc-status` and `ntfy-inbox`: reading the alerts from a session (opt-in, each needs a config file)

- **New tool `hc-status`** lists every Healthchecks.io check across the projects named in
  `~/.config/hc-status/keys`, one `<project label> <read-only API key>` line per project
  (`--problems`, `--json`; exit 0 healthy, 1 a check down or in grace, 2 a project unreadable). It
  never prints a key. Without the file it names the path and the line format to create it with.
- **New tool `ntfy-inbox`** keeps a local file copy of the messages published to the ntfy topics in
  `~/.config/ntfy-inbox/topics` (an optional access token in `~/.config/ntfy-inbox/token`), so a
  session can read alerts: `run` is the daemon, `show [--since D] [--topic T] [--json]` lists them,
  `status` says whether it is writing. **ACTION on Linux, once, to use it:** `systemctl --user enable
  --now ntfy-inbox.service`; the unit is shipped but not enabled. On macOS nothing starts it yet.
- `hook-doctor`'s probe now switches off every configured hook on the probed event except the guard
  itself, so another hook (Git LFS's `pre-push`, for one) can no longer make a guarded repository
  read as BLOCKED.
