#!/usr/bin/env python3
"""apply-suites -- run this source tree's suites through Nx: at apply, at commit and at landing.

    python3 tests/apply-suites.py pre          before the apply, the fast tier and the critical slow
                                               suites, cached; a failure aborts it
    python3 tests/apply-suites.py post         after it: start an uncached run of the other slow
                                               suites, detached
    python3 tests/apply-suites.py post --run   that run, in the foreground
    python3 tests/apply-suites.py check        the fast-tier suites the staged files map to, cached:
                                               the commit gate (the whole fast tier when nothing is staged)
    python3 tests/apply-suites.py check --all  both tiers, cached: publish-check
    python3 tests/apply-suites.py land         the changelog check, then the macOS job
                                               DOTFILES_LAND_MACOS_JOB names, if any, then both tiers,
                                               cached, without the mutant tests: the landing gate
                                               (`land.gate`)
    python3 tests/apply-suites.py nightly      every suite uncached with the mutant tests, then the
                                               input audit of every suite (Linux only), in a fresh
                                               clone of main (the user timer dotfiles-nightly-audit,
                                               or the LaunchAgent local.dotfiles.nightly-audit)
    python3 tests/apply-suites.py audit        those two runs in this tree; what `nightly` runs in its clone
    python3 tests/apply-suites.py run SUITE... the named suites, uncached, their whole output here: the
                                               way to run one by hand (`test-x.sh`, `suite-x` or `x`)
    python3 tests/apply-suites.py nested-data [ROOT]
                                               the chezmoi data files below the root `pre` refuses,
                                               one per line, under ROOT (default: this source tree); exit 1
                                               when there is one, 0 when none, 2 when it cannot
                                               answer. Tests nothing. dotfiles-apply runs it on each
                                               machine before an apply.

`pre` ORDER. The skip switch skips everything. Then the nested-data guard (refuses). Then, with chezmoi
and python3 on the hook's PATH, tests/test-chezmoi-skips-worktrees.py in its `--plain` mode, which needs
neither uv nor pytest, so a machine missing another tool (git too) still tests its chezmoi (refuses on a
failure; not run when chezmoi or python3 is missing). Then the missing-tool skip, then the suites.

chezmoi reaches `pre` and `post` through tests/pre-apply.sh (`hooks.apply.pre`) and
tests/post-apply.sh (`hooks.apply.post`), both wired in .chezmoi.toml.tmpl. chezmoi aborts the apply
when a pre hook exits non-zero (measured with chezmoi 2.74: exit 1, no target written). The commit
hook install-test-gate writes runs `check` under git-staged-run, so it judges what is staged;
setup/publish-check runs `check --all`. Set the landing gate once per clone, from a terminal:
`git config land.gate 'python3 tests/apply-suites.py land'`; `land check` then runs `land`. Name the
publish remote too (`git config dotfiles.publishRemote <name>`) and fetch it once, or the gate's
changelog check refuses. A machine whose private layer supplies a macOS job names it in the same
line, `git config land.gate 'DOTFILES_LAND_MACOS_JOB=<command> python3 tests/apply-suites.py land'`
(LAND'S JOB ON ANOTHER SYSTEM, below).

TWO TIERS. A suite that took over SLOW_SECONDS (60 s) on the workstation is declared in a `slow`
line of tests/coverage.map, a reviewed list and not a runtime guess; tools/nx/suites.js gives its
project the Nx tag `tier:slow`. `check` (the commit hook) runs the fast tier only (and of that, the changed files' suites: below): `nx run-many -t
test --exclude=tag:tier:slow`. `land`, `nightly` and `check --all` (publish-check) run both tiers,
so a slow suite is judged at every landing, and replays from the cache after `land` has run it.
`check`'s pass line says how many slow suites it left to `land`, counted by
asking Nx (`nx show projects --projects tag:tier:slow`); this script never reads the map itself.

THE APPLY'S TWO HALVES. A slow suite is also declared
`critical` in tests/coverage.map when its failure would at once stop a person or an agent from
working (the apply itself, the seats' launch and refresh). The plugin tags every slow suite NOT
declared critical `apply:post`. `pre` runs everything else, cached, before chezmoi writes: `nx
run-many -t test --exclude=tag:apply:post`, the fast tier and the critical slow suites. `post` runs
the `apply:post` suites, uncached, after the deploy (`--projects=tag:apply:post --skip-nx-cache`),
blocking nothing: a failure there is found after the deploy (post-FAIL, which alerts) instead of
refusing it. Every suite still runs uncached every night (`nightly`).

THE COMMIT RUNS ITS FILES' SUITES. With staged changes, `check` runs only the fast-tier suites that
tests/coverage.map assigns to the paths the commit changes: `nx run-many -t test --projects=<those>
--exclude=tag:tier:slow`. The paths are `git diff --cached --name-only --no-renames -z` (both sides of a
rename, deletions included), and the plugin names the suites (`node tools/nx/suites.js --suites-for
<path>...`: the suites whose lines claim a path, the `tree` suites that match it, every suite for a
`core` path); this script never reads the map. The staged list is read FIRST, from the caller's own
environment, git's variables intact: a partial commit (`git commit <path>`) stages its files in a
temporary index that only GIT_INDEX_FILE names, and hook_env() strips that variable before the suites
run, so a list read after it would be the real index's, not the commit's. A mapping that fails (node
error, unreadable output) runs the whole fast tier and says so in one line; it never passes with
nothing run. A commit whose files map to no suite runs nothing and says so. A slow suite whose own
file the commit changes (`tests/test-x.py`, project `suite-x`) runs too, and the line says so: the
fast tier alone would pass the commit with its changed tests never run. When Nx cannot list the
slow suites, that suite is left to `land`, and a line says so. With nothing staged (a
run by hand) `check` runs the whole fast tier, and `check --all` runs every suite regardless. `land`
runs every suite of both tiers, cached, so a break in a suite the commit skipped, which a cross-tool
change reaches only through the shared core, is caught at `land`.

ONE PASS CACHE: NX'S. Each suite is an Nx target (tools/nx/suites.js) whose inputs are the paths
tests/coverage.map says it reads, the shared core, the tool versions it runs through,
SANDBOX_RUNTIME, RUN_MUTANTS and DOTFILES_SUITE_SESSION. `pre` and `check` (the fast tier) run
`nx run-many -t test`: a suite whose inputs
did not change since it last passed is replayed from Nx's cache, and every suite whose inputs changed
runs. So the apply, or the commit, waits on exactly what the change can break. The working tree is
what Nx hashes, dirty edits and untracked files included, which is also what an apply deploys; under
the commit hook, git-staged-run has set the unstaged edits aside first.

THE SANDBOX IS PART OF THE KEY. A suite can pass inside a Claude Code session's sandbox and fail in a
terminal (one did: the sandbox could not write /tmp, so the leak the suite checks for could not
happen there). Claude Code sets SANDBOX_RUNTIME in a sandboxed command, and the plugin hashes it, so
a pass recorded in a sandbox never replays in a terminal, nor the reverse.

NODE COMES FROM THE REPOSITORY'S PIN. Nx is a repository dependency (package.json), run under the
Node the repository pins. The pin is `[tools] node` in mise.toml, else .nvmrc while that file still
exists; with both present they must agree, or the run is refused naming both values. A mise.toml
with no `[tools] node` leaves the pin to .nvmrc. Reading mise.toml needs tomllib (Python 3.11): under
an older python3 a repository with a mise.toml refuses the run, naming the fix. The pin is then
selected by the first of these that applies:
  * where mise is active (DOTFILES_MISE_SHIMS set and not empty, which the base exports only on a
    machine whose chezmoi data sets miseActive) and `mise` is on PATH, every Node command runs as
    `mise exec node@<pin> --`, with mise's installing and network access switched off; a version
    mise has not installed refuses the run, naming `mise install node@<pin>`;
  * with `fnm` on PATH, every Node command runs as `fnm exec --using=<pin>`; a version fnm has not
    installed refuses the run, naming `fnm install <version>`;
  * otherwise the `node` on PATH is used only if its major version is the pin's; otherwise, or
    with no node at all, the run is refused, naming the fix.
The version is never installed from here: a download on the apply path is a side effect the apply
should not have, and some machines must install through a mirror their owner configures.

THE INSTALL MUST MATCH THE LOCKFILE. node_modules/.package-lock.json is npm's record of what is
installed. It omits the root package and the optional packages for other platforms (Nx's native
binary for each OS and CPU), so it is compared by entry rather than byte for byte: every installed
entry must equal the lockfile's, and every lockfile entry that is not installed must be optional.
Residual: an optional package newly added for THIS platform alone, with no other entry changing, is
not noticed; Nx fails loudly if its native binary is missing. On a stale install (or a record that is
missing or unreadable):
  * `pre` and `post` run `npm ci --engine-strict --no-audit --no-fund`; its failure refuses the
    apply, and so does a Node outside package.json's `engines` or any installed package's;
  * `check` and `land` refuse, naming the `npm ci` to run. A commit or a landing that reaches the
    network and rewrites node_modules would be a side effect of the gate, which a sandboxed session
    may not even be allowed; refusing cannot skip a suite, and the fix is one command.

UV RUNS OFFLINE. nx_env gives Nx, and so every suite and `nightly`'s audit, UV_OFFLINE=1 (a value the
caller set stays, whatever it is), so a uv-script suite takes its packages from uv's cache and never
reaches a registry. Both `pre` and `post --run` first run tests/seed-uv-cache.py to fill that cache;
it syncs each script offline first and reaches the network only for one whose packages the cache
lacks, so a sandboxed run with a warm cache makes no network request. A seed that fails is logged
and the suites go ahead on what is cached. A
uv-script suite that fails on a package missing from that cache (uv says "was not found in the
cache", "the network was disabled" or "Request failed after") gets one line naming the seed command:
printed by `pre`, `check` and `land` with the failure, written into `post`'s log. Another failure,
or a suite that is not a uv script, gets none.

NX'S ENVIRONMENT. NX_DAEMON=false and NX_ISOLATE_PLUGINS=false, so Nx opens no socket: inside a
sandbox no socket directory passes Nx's ownership walk (from Nx 24.0.3), and plugin workers need a
socket as much as the daemon does. NX_TUI=false and --outputStyle=static, so the log is plain lines,
each task's output printed whole when it ends. NX_PARALLEL, unless the caller set it, is the CPU
count up to 8. DOTFILES_SUITE_WORKERS, unless the caller set it, is the pytest-xdist workers a suite
that runs its own may start: twice a slot's share of the CPUs (cpus / NX_PARALLEL), 2 to 8, so the
suites share one CPU budget with Nx (suite_workers). Post, which runs only the `apply:post` suites,
asks Nx how many those are and divides by that count where it is smaller than NX_PARALLEL. NX_PROFILE, unless the caller set it, is .nx/profile-<mode>.json (`pre`, `check` or
`post`; .nx/ is gitignored), removed before the run, so each mode's latest run leaves what every
suite took on disk. A passing run deletes its log, so without the profile nothing would. Each run's
profile, pass or fail, is also copied to
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nx-profiles/profile-<mode>-<utc time>.json, the
newest 30 of each mode kept, so a suite's time can be followed across applies.

CPU SECONDS PER SUITE. Each run sets SUITE_CPU_DIR (unless the caller set it) to a new directory
under $TMPDIR, where each suite's wrapper writes its wall seconds and the user and system CPU seconds
of the suite and the processes it waited for (tools/nx/suites.js, "CPU SECONDS PER SUITE"). The run
then writes them into its log, beside Nx's output, one line per suite that ran, longest first, with
the system share of its CPU, and saves them as cpu-<mode>-<utc time>.json beside the kept profiles
(the newest 30 of each mode). A suite replayed from the cache did not run and is not listed. A
system share well above a machine's usual is the mark of a cost per process launch.

THE LEDGER. Every step below also appends a line to the machine's apply ledger,
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/apply.log, through the SOURCE copy of the
apply-status tool (private_dot_local/bin/executable_apply-status, run with this Python: the first
apply that ships the tool has no installed copy), so a session that cannot watch the terminal can
read what happened. The tool owns the line format and the event names. The lines are written with
the tool's --hook flag, which reads chezmoi's own CHEZMOI and CHEZMOI_ARGS: a dry run
(`chezmoi apply -n`, `--dry-run`) is recorded as `dry-run`, and a hook script run by hand (no
CHEZMOI) as `by-hand`, each with the real event in its detail, and `apply-status` ignores both.
`post --run` records the head from BEFORE its run, not after. `pre` writes `start` first,
before any skip check, then `skipped` (with the reason) on each skip path, or `refused` (naming the
failing suites and the report) when it aborts the apply. `post` writes `deployed` before it
detaches, also on its skip paths, since the apply did deploy; `post --run` writes `post-start` as it begins (before any suite, so `apply-status` can tell a run
that is still going from one that died), then `post-pass` or
`post-FAIL` (naming the failing suites and the log) when its run ends. A ledger failure of any kind
is ignored here: it never changes a hook's exit code.

TIME BUDGETS. Two details let `apply-status` hold each apply to its time budgets (a warm pre, a
cold pre, a post, one suite). `deployed`, and a `refused` whose suites ran, end with
`pre: <n> ran, <m> replayed`, counted from the pre profile's per-task status (a status naming a
cache is a replay), so a pre with one suite or more replayed is told from a cold one. `pre` deletes
its profile first, before any skip, so a skipped pre leaves no counts rather than the last run's.
`post-pass` and `post-FAIL` carry `over 120s: <suite> <seconds>s, ...`, longest first, or
`over 120s: none`, from the post profile; with no profile they carry neither, since a missing
profile proves nothing about the suites. A breach is a finding for whoever owns these suites, never
a failure: the apply deploys and the run's result stands.

THE REPORT. `pre` and `check` keep Nx's output in a log under $TMPDIR and print one summary line on a
pass (how many suites ran, how many replayed from the cache, and the three slowest suites from the
profile), deleting the log. `post`'s ledger line names its three slowest suites too, pass or fail. On a failure they
name each failing suite, the log, and the command that re-runs one (`npx nx run <suite>:test`);
`check` also prints an excerpt of each failing suite's output: its lines that say FAIL (at most 60,
the rest counted), or its last 15 lines when none does. `land` prints Nx's output as it goes, since
`land check` shows it to whoever runs it. On a pass, `check`'s line ends with
`<n> slow suite(s) left to `land``, or says the count could not be read (the pass stands).

LAND TRUSTS THE CACHE. `land` runs `nx run-many -t test`: both tiers, each suite replayed
from Nx's cache when its inputs did not change, without RUN_MUTANTS. A tree whose commit hook
already passed replays in seconds; a suite whose inputs changed since runs. It stops at Nx's first
failure and passes through Nx's output as it goes. It does not run the uncached run, the mutant
tests (test-image-bump.py and test-fleet-canonicals-requests.py deselect them unless
RUN_MUTANTS=1) or the input audit (verify-task-io): those moved to `nightly`, so a fault only they
would show (a suite that reads a file it does not declare and replays a stale pass, a weakened
mutant test) surfaces in the next nightly alert instead of at the landing. `land` runs on any
system and needs no inotifywait: only the nightly audit traces file access.

LAND'S CHANGELOG CHECK. Before the macOS job and any suite, `land` runs `sh setup/publish-check
--changelog-only` when this tree has a setup/publish-check: every deployed file that the commits
not yet on the publish remote add, delete or rename must be named in CHANGELOG.md, the rule
publishing would refuse on after the change is already on main. It fails too when the publish
remote is not configured or its main was never fetched here: the range is then unknown. The rule
lives in this repository's gate and not in the `land` tool, which other repositories use. With
DOTFILES_SUITE_SESSION set and not empty, `land` skips this check and says so in one line: such a
run is a job that tests a commit for a landing made elsewhere, and the machine that lands runs the
check itself.

LAND'S JOB ON ANOTHER SYSTEM, WHEN THE MACHINE NAMES ONE. A machine sets
DOTFILES_LAND_MACOS_JOB to a command (split as a shell would, no shell run) that runs these suites
on macOS for a commit. After its changelog check and before any suite, `land` runs it with the head
commit as its last argument, in this tree, without that variable, its output shown as it goes. The
command must print a line `run-id: <id>`; `land` repeats the id in its verdict, so the landing's
record can name the run. `land` fails, running no suite, when the command cannot start, exits
non-zero, or exits 0 having printed no run id. Unset or empty, `land` says so in one line and runs
this machine's suites only. This base names no CI system: the command is the private layer's, and
whether a machine sets it is that machine's configuration, never a test of which machine it is.

NIGHTLY: THE FULL PROOF, OFF THE LANDING PATH. `nightly` deletes and re-clones
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nightly-audit from this checkout's integration branch
(no hooks run). It runs that clone's code outside every sandbox, so the clone is not under ~/.cache,
which sessions write; the base grants no session the state folder, and `sandbox-grants check` reports
a grant over the clone. A clone still at its old place, ~/.cache/dotfiles/nightly-audit, is removed
first. It then runs that clone's own copy of this script as `audit`: install what package-lock.json
names (`npm ci`), seed uv's cache, then two steps, both run even when the first fails:
  1. every suite uncached (`nx run-many -t test --skip-nx-cache`) with RUN_MUTANTS=1, so the suites
     that ship mutant tests run them;
  2. verify-task-io (this tree's copy, private_dot_local/bin/executable_verify-task-io) over every
     cached suite, without RUN_MUTANTS (the mutant tests read the tool their suite already
     declares): each suite run alone under an inotify watch, and every file it reads or writes that
     its declared inputs do not cover reported, so a suite that reads a file coverage.map does not
     give it cannot replay a stale pass. test-mise-installed.py is never audited: it checks the
     machine, so the plugin never caches it. It needs Linux and inotifywait (inotify-tools): on
     any other system (a Mac) this step is skipped with one line saying it is Linux only, nothing
     about inotifywait is required, and a pass is recorded with the skip in its detail. The input
     audit is the Linux machines' alone; every other step runs the same on a Mac.
  The first step also keeps the run's Nx profile (.nx/profile-nightly.json in the clone) and holds
  the `slow` declaration against it, so the list stays honest: a suite NOT declared slow that took over
  SLOW_SECONDS (60 s) fails the run (`nightly_fail`, which alerts), naming the suite, its seconds and
  "declare it slow in tests/coverage.map"; a suite declared slow that took under it is one line on
  stderr and no failure, so `test-loop-time.py`, declared for the Mac, prints that line on Linux
  (accepted, not exempted). A run with no readable profile or slow list fails: a missing measurement
  is not a pass. The list is defined by the workstation's timings, so a machine they do not describe
  sets `slowSuiteCheck = false` in its own chezmoi config's [data]: there each finding is a stderr
  line naming the setting, and no failure. Unset, or any other value, the check holds.
BESIDE OTHER WORK. A machine whose private layer deploys an executable
${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles/nightly-busy has `nightly` ask it, with no arguments,
what else is loading the machine: exit 0 with one line per item of work (busy), 1 (idle), anything
else, nothing named, no answer in 60 s or no start (cannot tell). Before the clone `nightly` asks
every 60 s while it answers busy, for at most an hour (DOTFILES_NIGHTLY_BUSY_WAIT, seconds), then
runs whether or not the machine went idle: a busy machine delays the night, never skips it. During
the run it asks every 60 s (DOTFILES_NIGHTLY_BUSY_POLL) and keeps each item named. What it saw is
appended to the status line and the alert, `waited <n> for an idle machine`, `ran beside: <items>`,
`the busy check could not tell (<why>)`, so a night that ran beside other work reads as contended,
not as the suites' own time; the slow declaration is still held against it. A hook that cannot tell
never holds the run. Without the hook `nightly` starts at once and notes nothing. This base names no
CI system: what counts as busy is the private layer's.
What it tests is the branch as landed, which no session, worktree or apply touches. It blocks nothing.
WHAT STARTS IT. The timer and the LaunchAgent start an INSTALLED copy of this script,
~/.local/libexec/dotfiles/apply-suites.py, which `chezmoi apply` writes from this file
(private_dot_local/libexec/dotfiles/executable_apply-suites.py.tmpl) and which sits outside the
checkout, where a session writes freely. The unit names the checkout to clone in
DOTFILES_NIGHTLY_SOURCE (the chezmoi source directory); `nightly` clones its integration branch and
runs the CLONE's `audit`, so the suites and the audit run as landed. Started from a checkout with the
variable unset, the checkout is the source, as before. What still runs from content a session can
write: the suites and the audit, which are the branch as landed (a session can land a commit
through `land`, and the nightly exists to catch that); the checkout's git configuration (the
integration branch name); and the machine's own alert and nightly-busy hooks under ~/.config/dotfiles.
Every outcome but a pass (a failed suite, a gap, an untrusted measurement, a missing tool, a failed
clone or install) calls the alert
hook, waiting for it, since systemd stops a service's every process when its main one exits; the
alert names where the run's output is (the unit's journal, or the agent's log on a Mac). The result
is one line in ${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nightly-audit.last (time, `pass` or
`FAIL`, the commit or the cause). On Linux the user timer dotfiles-nightly-audit runs it at 03:30 on
a machine whose owner enabled it (the unit's header says how). On a Mac the LaunchAgent
local.dotfiles.nightly-audit runs it at 05:30, deployed and loaded only where the machine's config
sets nightlyAudit = true (docs/reference/private-layer.md, the machine-data table).

SKIPS, loudly and with exit 0, for the apply only:
  * DOTFILES_SKIP_PRE_APPLY=1 (`pre`) or DOTFILES_SKIP_POST_APPLY=1 (`post`): for the apply a suite
    itself depends on, which cannot pass before that apply deploys what the suite needs;
  * a tool the suites need is not installed: on a fresh machine's first apply the tools arrive with
    or after that apply, and refusing it would leave the machine unable to bootstrap.
`check` and `land` never skip: a missing tool refuses them, naming it. The commit hook's own skip
variable is the deliberate way past it. Missing or mismatched Node is never a skip: Node is needed
only to run the suites, so a machine with the other tools and no usable Node would otherwise apply
untested every time.

A REFUSAL IS KEPT AND ANNOUNCED. `pre`'s report is moved from the temp directory into
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/pre-apply-<utc time>.log (the newest 5 are kept, apart
from the post logs), and the path printed and recorded is that one, so it survives a reboot. The
alert hook (below) is also called, with a message beginning `dotfiles pre-apply: apply REFUSED: `
that names the failing suites and the report: the refusal is the case a person is not watching.
The alert hook is started detached and never waited for, here and after a post failure.

The CHEZMOI_* variables chezmoi sets for a hook are removed first, so the suites run as they do at
commit time rather than inside chezmoi's environment. So is git configuration passed in the
environment (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT and its KEY_<n>/VALUE_<n> pairs): it is the
caller's, and every git command a suite runs would read it. In fact EVERY GIT_ variable is removed
except an allowlist that cannot select a repository (GIT_KEEP: author and committer identity,
editor, pager, ssh and prompt settings, GIT_CONFIG_NOSYSTEM), so a git variable nobody has listed yet
is dropped too. Measured: `land check` run with
land.gate given that way (the way its help names for a sandbox) failed test-land.py, whose scratch
repositories then all had that gate.

POST: THE SLOW SUITES PRE LEFT, UNCACHED, IN THE BACKGROUND. `post` returns at once and leaves
`post --run` running in its own session with every descriptor closed, because chezmoi waits for a
hook's output pipes as well as its exit. That run is `nx run-many -t test --skip-nx-cache
--projects=tag:apply:post`: it trusts no recorded pass. The fast tier and the critical suites are not
run again uncached here; on a machine that never lands a change itself, they are judged by its own
cache in `pre`, and every suite runs uncached in the workstation's `nightly`. A machine leaves suites
out of its post by listing their names under `postApplySkip` in its own chezmoi config's [data]
(read from CHEZMOI_CONFIG_FILE, which chezmoi passes its hooks, else the default path): a value the
machine sets, never a test of which machine it is. One run at a
time: an atomic mkdir of <git common dir>/post-apply.lock, holding the run's pid; a second run that
finds a live holder exits without testing, and a lock whose pid is gone is reclaimed. Its results,
under ${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/:
  post-apply-<utc time>.log   the run's full output; the newest 5 are kept
  post-apply.last             one line: time, HEAD's tree (or `dirty`), `pass` or `FAIL`, log path
  apply.log                   the ledger, shared with `pre` and the private layer's hooks
On a failure ${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles/alert, when it is an executable file, is run
with one argument naming the failing suites and the log (the same hook, with its own message, on a
`pre` refusal). This base knows no notification service; a private layer supplies the file. A
failing alert hook is ignored: the status file and the ledger hold the result.

Exit: `nightly` and `audit` 0 every suite passed uncached and every suite's inputs are declared; 1 anything else. `pre` 0 the suites passed, or skipped; 1 a suite failed or the suites could not be run (the
apply is aborted; the ledger and alert never change this). `post` 0 always. `post --run` 0 a pass
(or another run holds the lock), 1 a failure. `check` and `land` 0 a pass; 1 a failure, or the suites
could not be run.

Standard library only, and Python 3.9 syntax: macOS's command-line tools ship that python3, and a
hook may meet it first on PATH (tests/test-python39-syntax.sh checks this file).
"""
from __future__ import annotations

import errno
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
REQUIRED = ("git", "python3", "uv", "jq", "yq", "gitleaks", "wt")
TARGET = "test"
KEEP_LOGS = 5
PROFILE_DIR = ".nx"   # gitignored; each mode's latest Nx profile is kept there
KEEP_PROFILES = 30   # dated copies of each mode's profile, under the state directory
SLOW_SECONDS = 60   # a suite over this on the workstation is declared `slow` in tests/coverage.map
SLOW_TAG = "tier:slow"   # the Nx tag tools/nx/suites.js gives each declared suite
SLOW_EXCLUDE = "--exclude=tag:" + SLOW_TAG   # run-many without the slow tier: the commit hook's run
POST_TAG = "apply:post"   # the slow suites not declared critical in tests/coverage.map
PRE_EXCLUDE = "--exclude=tag:" + POST_TAG   # pre-apply: the fast tier and the critical slow suites
POST_ONLY = "--projects=tag:" + POST_TAG    # post-apply: the slow suites pre left to it
SUITE_BUDGET = 120   # seconds; a post suite longer than this is named in its ledger line
NIGHTLY_BUSY_WAIT = 3600   # seconds `nightly` waits for the busy hook to answer idle (DOTFILES_NIGHTLY_BUSY_WAIT)
NIGHTLY_BUSY_POLL = 60     # seconds between its asks, before and during the run (DOTFILES_NIGHTLY_BUSY_POLL)
NIGHTLY_BUSY_TIMEOUT = 60  # seconds one ask may take (DOTFILES_NIGHTLY_BUSY_TIMEOUT)
LEDGER_TOOL = SRC / "private_dot_local" / "bin" / "executable_apply-status"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Refused(Exception):
    """The suites cannot be run; the message names why and the fix."""


def say(tag: str, msg: str) -> None:
    print(f"dotfiles {tag}: {msg}", file=sys.stderr, flush=True)


# EVERY GIT_ VARIABLE IS DROPPED EXCEPT THESE. git sets some for a hook (GIT_DIR, GIT_PREFIX, and
# GIT_INDEX_FILE for a partial commit), and a suite that inherits one runs its fixtures' git commands
# against the repository being committed to: on 2026-12-01 a fixture's `git init` set core.bare in
# the real .git/config and another rewrote a worktree's index. The first fix named the variables
# `git rev-parse --local-env-vars` lists; a list of what to drop misses the variable git adds next
# (or one a caller sets, such as GIT_CONFIG_SYSTEM), so this is the inverse: the names below are the
# ones that cannot select a repository, and an unlisted future variable is dropped without anyone
# having listed it. GIT_CONFIG_GLOBAL is not kept: the suites' command sets it per suite itself
# (tools/nx/suites.js). GIT_CONFIG_NOSYSTEM is kept: it only turns the system config off.
GIT_KEEP = frozenset((
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE",
    "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE",
    "GIT_EDITOR", "GIT_PAGER", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT",
    "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM"))


def hook_env() -> dict:
    """The caller's environment without chezmoi's variables and without every git variable outside
    GIT_KEEP, so no suite reads the hook's repository instead of its own fixture."""
    return {k: v for k, v in os.environ.items()
            if not k.startswith("CHEZMOI")
            and not (k.startswith("GIT_") and k not in GIT_KEEP)}


def ledger(event: str, detail: str = "", head: str = "") -> None:
    """Append one ledger line through the source copy of apply-status. Never raises, never changes
    a hook's exit code: a ledger that cannot be written costs a line on stderr and nothing else.
    `--hook` makes the tool read chezmoi's own CHEZMOI and CHEZMOI_ARGS (so this runs with the
    whole environment, not hook_env's): a dry run or a hand run is recorded as such, not as an apply."""
    cmd = [sys.executable, str(LEDGER_TOOL), "append", "--source", str(SRC), "--hook"]
    if head:
        cmd += ["--head", head]
    try:
        subprocess.run(cmd + ["base", event, detail], env=dict(os.environ), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, timeout=120)
    except Exception as e:  # noqa: BLE001 -- a ledger problem must never abort an apply
        say("apply-status", f"the ledger line {event!r} was not written ({e})")


def source_head() -> str:
    """The head string the ledger would record now ("" when the tool cannot say)."""
    try:
        out = subprocess.run([sys.executable, str(LEDGER_TOOL), "head", str(SRC)], env=hook_env(),
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True, timeout=60)
    except Exception:  # noqa: BLE001
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def config_dir() -> Path:
    """Where the machine's hooks are: <XDG config>/dotfiles."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "dotfiles"


def alert_hook(message: str, wait: bool = False) -> None:
    """Start the machine's alert hook with one message, when it is an executable file, and do not
    wait for it: a slow notifier (fleet-notify's retries on a degraded link take about 90 s) must not
    hold up a refused apply or the chain behind it. Detached, no descriptors, its failure ignored.
    `wait` waits for it (up to 5 minutes) instead: `nightly` runs as a systemd service, and systemd
    stops every process a service started when its main process exits, a detached one included."""
    alert = config_dir() / "alert"
    if alert.is_file() and os.access(alert, os.X_OK):
        try:
            proc = subprocess.Popen([str(alert), message], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True, close_fds=True)
            if wait:
                proc.wait(timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            pass


def missing_tools(env: dict) -> list:
    return [t for t in REQUIRED if shutil.which(t, path=env.get("PATH", "")) is None]


def version_parts(text: str) -> list:
    return re.findall(r"\d+", text)


def capture(cmd: list, env: dict) -> str | None:
    """A command's stripped stdout, or None when it cannot run or exits non-zero."""
    try:
        out = subprocess.run(cmd, env=env, cwd=str(SRC), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def pin_value(value, where: str) -> str:
    """A pin as written, checked to be a version number, without a leading `v`."""
    if not isinstance(value, str):
        raise Refused(f"{where} holds {value!r}, not a version number")
    want = value.strip()
    want = want[1:] if want.startswith("v") else want
    if not re.fullmatch(r"\d+(\.\d+){0,2}", want):
        raise Refused(f"{where} holds {want!r}, not a version number")
    return want


_TOML_KEY = r"""(?:node|"node"|'node')"""
_TOML_TOOLS_NODE = re.compile(r"""\s*(?:tools\.)?""" + _TOML_KEY + r"""\s*=\s*(.*)$""")
_TOML_STRING = re.compile(r"""("([^"\\]*)"|'([^']*)')\s*(#.*)?$""")


def toml_node_pin_narrow(text: str, toml_path: Path):
    """The `[tools] node` pin of a mise.toml, for a python3 without tomllib (macOS's own 3.9).
    It takes what bootstrap-mac.sh's shell reader takes, the way a pin is written: `node = "<v>"`
    (single quotes, a quoted key and a trailing comment allowed) under a [tools] header, or
    `tools.node = "<v>"` before any header. Any other value of that key, and a [tools.node] table,
    are refused rather than guessed at, naming Python 3.11, whose tomllib reads every form."""
    fix = "Put Python 3.11 or later first on PATH, or write the pin as node = \"<version>\" under [tools]"
    why = f"{toml_path} is read without tomllib under this python3 ({sys.version.split()[0]})"
    table = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            table = line[1:].split("]", 1)[0].strip()
            if table in ("tools.node", 'tools."node"'):
                raise Refused(f"{why}, which cannot take a [tools.node] table. {fix}")
            continue
        m = _TOML_TOOLS_NODE.fullmatch(line)
        # `node` under [tools], or the dotted `tools.node` before any header; nothing else.
        if not m or (table, line.startswith("tools.")) not in (("tools", False), ("", True)):
            continue
        s = _TOML_STRING.fullmatch(m.group(1).strip())
        if not s:
            raise Refused(f"{why}, which cannot take its [tools] node line: {line}. {fix}")
        value = s.group(2) if s.group(2) is not None else s.group(3)
        try:
            return pin_value(value, "mise.toml's [tools] node")
        except Refused as e:
            raise Refused(f"{e}. {fix}")
    return None


def node_pin() -> tuple:
    """(pin, file): the Node version the repository pins, and the name of the file it came from.
    mise.toml's `[tools] node` first, .nvmrc while it still exists; both present must agree."""
    toml_path, nvmrc_path = SRC / "mise.toml", SRC / ".nvmrc"
    from_toml = None
    if toml_path.exists():
        try:
            text = toml_path.read_text()
        except OSError as e:
            raise Refused(f"{toml_path} cannot be read ({e}), so the Node the suites run under is unknown")
        try:
            import tomllib  # Python 3.11; imported here so a repository without mise.toml needs none
        except ImportError:
            tomllib = None
        if tomllib is None:
            from_toml = toml_node_pin_narrow(text, toml_path)
        else:
            try:
                data = tomllib.loads(text)
            except ValueError as e:
                raise Refused(f"{toml_path} cannot be read ({e}), so the Node the suites run under is unknown")
            tools = data.get("tools")
            if isinstance(tools, dict) and "node" in tools:
                from_toml = pin_value(tools["node"], "mise.toml's [tools] node")
    from_nvmrc = None
    if nvmrc_path.exists():
        try:
            from_nvmrc = pin_value(nvmrc_path.read_text(), ".nvmrc")
        except OSError:
            raise Refused(f"no readable {nvmrc_path}, so the Node the suites run under is unknown")
    if from_toml is not None and from_nvmrc is not None and from_toml != from_nvmrc:
        raise Refused(f"mise.toml pins Node {from_toml} but .nvmrc pins {from_nvmrc}, so the Node the "
                      f"suites run under is ambiguous. Make them agree, or delete .nvmrc, then apply again")
    if from_toml is not None:
        return from_toml, "mise.toml"
    if from_nvmrc is not None:
        return from_nvmrc, ".nvmrc"
    raise Refused(f"neither {toml_path} ([tools] node) nor {nvmrc_path} pins Node, so the Node the "
                  f"suites run under is unknown")


# Every mise command run from here: nothing installed, nothing fetched. Without them `mise exec`
# installs a missing version first (its exec_auto_install setting), and may ask the network which
# versions exist. They reach the suites too, where nothing should install either.
MISE_NO_INSTALL = {"MISE_EXEC_AUTO_INSTALL": "false", "MISE_AUTO_INSTALL": "false",
                   "MISE_NOT_FOUND_AUTO_INSTALL": "false", "MISE_OFFLINE": "1"}


def select_node(env: dict) -> tuple:
    """(prefix, description, env): the argv prefix that runs a Node command under the pinned
    version, what it is, and the environment to run it with."""
    want, source = node_pin()
    wanted = want.split(".")
    path = env.get("PATH", "")
    mise = shutil.which("mise", path=path) if env.get("DOTFILES_MISE_SHIMS") else None
    if mise:
        menv = dict(env, **MISE_NO_INSTALL)
        prefix = [mise, "exec", f"node@{want}", "--"]
        got = capture(prefix + ["node", "--version"], menv)
        # With installing off, mise runs a node from PATH for a version it lacks (with a warning),
        # so the version is checked, not only the exit status.
        if got is None or version_parts(got)[: len(wanted)] != wanted:
            raise Refused(f"Node {want} ({source}) is not installed in mise. Install it with "
                          f"`mise install node@{want}`, then apply again")
        return prefix, f"Node {got} via mise", menv
    fnm = shutil.which("fnm", path=path)
    if fnm:
        prefix = [fnm, "exec", f"--using={want}", "--"]
        got = capture(prefix + ["node", "--version"], env)
        if got is None or version_parts(got)[: len(wanted)] != wanted:
            raise Refused(f"Node {want} ({source}) is not installed in fnm. Install it with "
                          f"`fnm install {want}`, then apply again")
        return prefix, f"Node {got} via fnm", env
    node = shutil.which("node", path=path)
    if node is None:
        raise Refused(f"no fnm and no node on PATH. Set `miseActive` for this machine (the "
                      f"Brewfile installs mise), or install fnm from this domain's own layer and "
                      f"run `fnm install {want}`, then apply again")
    got = capture([node, "--version"], env) or "an unreadable version"
    if version_parts(got)[:1] != wanted[:1]:
        raise Refused(f"the node on PATH ({node}) is {got}, but {source} pins {want}, major "
                      f"{wanted[0]}. Install fnm and run `fnm install {want}`, or put Node "
                      f"{wanted[0]} first on PATH, then apply again")
    return [], f"Node {got} from PATH (no fnm)", env


# `--engine-strict` turns npm's warning about a Node or npm outside a package's `engines` range into
# a refusal, for package.json's own range and for every installed dependency's. It is a flag here
# rather than a line in a tracked `.npmrc`, which tests/test-npm-registry.py refuses: npm settings
# belong to the machine, and this is the one install the apply runs.
NPM_CI = ["npm", "ci", "--engine-strict"]


def install_is_current(src: Path) -> tuple:
    """(True, "") when node_modules holds what package-lock.json names; else (False, why)."""
    try:
        lock = json.loads((src / "package-lock.json").read_text())["packages"]
    except (OSError, ValueError, KeyError, TypeError):
        return False, "package-lock.json cannot be read"
    try:
        have = json.loads((src / "node_modules" / ".package-lock.json").read_text())["packages"]
    except (OSError, ValueError, KeyError, TypeError):
        return False, "nothing is installed (no readable node_modules/.package-lock.json)"
    for name, entry in have.items():
        if lock.get(name) != entry:
            return False, f"{name} differs from package-lock.json"
    for name, entry in lock.items():
        if name and name not in have and not (isinstance(entry, dict) and entry.get("optional")):
            return False, f"{name} is not installed"
    return True, ""


def ensure_install(prefix: list, env: dict, log) -> str:
    current, why = install_is_current(SRC)
    if current:
        return "node_modules current, npm ci skipped"
    log.write(f"apply-suites: npm ci, because {why}\n")
    log.flush()
    rc = subprocess.run(prefix + NPM_CI + ["--no-audit", "--no-fund"], env=env, cwd=str(SRC),
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        raise Refused(f"npm ci failed (exit {rc}), so Nx cannot run; its output is in the log below")
    return f"npm ci ran: {why}"


def seed_uv_cache(log) -> None:
    """Fill uv's cache for every uv-script suite (tests/seed-uv-cache.py, with the network): the
    suites then run offline. A failed seed is written to the log and goes no further, since a
    machine that is offline today may hold what the suites need already, and a suite that finds a
    package missing fails naming the seed command."""
    seed = HERE / "seed-uv-cache.py"
    log.write(f"apply-suites: {seed.name}\n")
    log.flush()
    try:
        rc = subprocess.run([sys.executable, str(seed), "--root", str(SRC)], stdin=subprocess.DEVNULL,
                            stdout=log, stderr=subprocess.STDOUT, env=hook_env(), timeout=1800).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        log.write(f"apply-suites: uv cache seeding did not run ({e})\n")
        return
    if rc != 0:
        log.write(f"apply-suites: uv cache seeding failed (exit {rc}); the suites go ahead on what is cached\n")
    log.flush()


def nx_env(env: dict, width: int | None = None) -> dict:
    """Nx's environment. `width` is how many suites the run holds, where the caller knows it: a run
    with fewer suites than NX_PARALLEL's slots shares the CPUs among the suites it has."""
    out = dict(env)
    out["NX_DAEMON"] = "false"
    out["NX_ISOLATE_PLUGINS"] = "false"
    out["NX_TUI"] = "false"
    # The suites run offline against uv's cache (tests/seed-uv-cache.py fills it); a UV_OFFLINE the
    # caller set is kept.
    out.setdefault("UV_OFFLINE", "1")
    if not out.get("NX_PARALLEL"):
        out["NX_PARALLEL"] = str(min(os.cpu_count() or 4, 8))
    if not out.get("DOTFILES_SUITE_WORKERS"):
        slots = int(out["NX_PARALLEL"])
        if width:
            slots = min(slots, width)
        out["DOTFILES_SUITE_WORKERS"] = str(suite_workers(os.cpu_count() or 4, slots))
    return without_mise_shims(out)


def without_mise_shims(env: dict) -> dict:
    """`env` with mise's shims directory replaced on PATH by the directories mise resolves for this
    tree, once per Nx run. A shim finds its tool's version through mise's configuration under HOME,
    and many suites isolate HOME, so a tool reached through a shim (a Python tool through the
    python3 shim) failed only inside those suites; each shim is also one more launch per call.
    Only PATH is taken: mise's environment can carry a repository's secrets, which no suite needs.
    Unchanged where mise is not active, its shims are not on PATH, or no mise is."""
    shims = env.get("DOTFILES_MISE_SHIMS")
    parts = env.get("PATH", "").split(os.pathsep)
    if not shims or os.path.normpath(shims) not in {os.path.normpath(p) for p in parts if p}:
        return env
    mise = shutil.which("mise", path=env.get("PATH", ""))
    if mise is None:
        return env
    out = capture([mise, "env", "--json"], dict(env, **MISE_NO_INSTALL))
    try:
        resolved = json.loads(out or "").get("PATH") or ""
    except (ValueError, AttributeError):
        resolved = ""
    if not resolved:
        # The output can hold secrets, so it is not quoted.
        raise Refused("`mise env --json` gave no PATH here, so the suites would reach their tools "
                      "through mise's shims, which fail under a suite's own HOME")
    keep = [p for p in resolved.split(os.pathsep) if p and os.path.normpath(p) != os.path.normpath(shims)]
    return dict(env, PATH=os.pathsep.join(keep))


def suite_workers(cpus: int, parallel: int) -> int:
    """The pytest-xdist workers each suite that runs its own may start: twice one Nx slot's share of
    the CPUs, since those workers spend most of their time waiting on fakes' caps and polls, at
    least 2 and at most 8. Each such suite once started min(8, cpus) workers on top of Nx's
    NX_PARALLEL suites, so on the work Mac's 14 CPUs three of them ran 24 workers beside 5 other
    suites, at load 112 to 200, and load-sensitive tests failed the apply (2026-11-30)."""
    return min(8, max(2, -(-2 * cpus // max(1, parallel))))


def profile_file(env: dict, mode: str) -> Path:
    """Where this mode's run writes its Nx profile. Nx joins NX_PROFILE to the workspace root even
    when it is absolute, so the file is read the same way."""
    return SRC / (env.get("NX_PROFILE") or f"{PROFILE_DIR}/profile-{mode}.json").lstrip("/")


def run_nx(prefix: list, env: dict, extra: list, log, mode: str, width: int | None = None) -> int:
    nx = SRC / "node_modules" / ".bin" / "nx"
    if not nx.exists():
        raise Refused(f"{nx} is missing after the install, so Nx cannot run")
    cmd = prefix + [str(nx), "run-many", "-t", TARGET, "--outputStyle=static"] + extra
    log.write("apply-suites: " + " ".join(cmd) + "\n")
    nenv = nx_env(env, width)
    # The budget the suites ran under, so a report from another machine says it without that
    # machine's source being read.
    log.write(f"apply-suites: NX_PARALLEL={nenv['NX_PARALLEL']} "
              f"DOTFILES_SUITE_WORKERS={nenv['DOTFILES_SUITE_WORKERS']} cpus={os.cpu_count()}\n")
    log.flush()
    if not nenv.get("NX_PROFILE"):
        nenv["NX_PROFILE"] = f"{PROFILE_DIR}/profile-{mode}.json"
        # A run that ends before Nx writes its profile must not report the last run's suites.
        profile_file(nenv, mode).unlink(missing_ok=True)
    own_cpu_dir = not nenv.get("SUITE_CPU_DIR")
    if own_cpu_dir:
        nenv["SUITE_CPU_DIR"] = tempfile.mkdtemp(prefix="suite-cpu-")
    try:
        rc = subprocess.run(cmd, env=nenv, cwd=str(SRC), stdin=subprocess.DEVNULL,
                            stdout=log, stderr=subprocess.STDOUT).returncode
        cpu = read_cpu(Path(nenv["SUITE_CPU_DIR"]))
    finally:
        if own_cpu_dir:
            shutil.rmtree(nenv["SUITE_CPU_DIR"], ignore_errors=True)
    lines = cpu_lines(cpu)
    if lines:
        log.write("".join(ln + "\n" for ln in lines))
        log.flush()
    keep_profile(nenv, mode, cpu)
    return rc


def read_cpu(d: Path) -> dict:
    """{suite file: (wall, user, system)} from the lines the suites' wrapper wrote into d; a file that
    does not hold three numbers is skipped. Never raises."""
    out = {}
    try:
        files = sorted(d.iterdir())
    except OSError:
        return out
    for f in files:
        try:
            parts = f.read_text().split()
            if len(parts) == 3:
                out[f.name] = tuple(float(x) for x in parts)
        except (OSError, ValueError):
            continue
    return out


def cpu_lines(cpu: dict) -> list:
    """The log's CPU report: a heading, one line per suite, longest first, and a total. [] when no
    suite ran."""
    if not cpu:
        return []
    width = max(len(n) for n in cpu)
    lines = ["apply-suites: seconds per suite that ran: wall, user CPU, system CPU, system share of CPU"]
    for name, (w, u, sy) in sorted(cpu.items(), key=lambda kv: (-kv[1][0], kv[0])):
        share = f"{100 * sy / (u + sy):3.0f}%" if u + sy > 0 else "   -"
        lines.append(f"apply-suites:   {name:<{width}} {w:8.1f} {u:8.1f} {sy:8.1f} {share}")
    tu = sum(v[1] for v in cpu.values())
    ts = sum(v[2] for v in cpu.values())
    share = f"{100 * ts / (tu + ts):3.0f}%" if tu + ts > 0 else "   -"
    lines.append(f"apply-suites:   {'total CPU':<{width}} {'':8} {tu:8.1f} {ts:8.1f} {share}")
    return lines


def keep_profile(env: dict, mode: str, cpu: dict | None = None) -> None:
    """Copy this mode's profile into the state directory as profile-<mode>-<utc time>.json, keeping
    the newest KEEP_PROFILES of that mode: the next run of the mode replaces the one in .nx/. Where
    suites ran, save their CPU seconds beside it as cpu-<mode>-<utc time>.json, kept the same way.
    Does nothing for a file the run did not make; never raises, so it cannot change a run's result."""
    src = profile_file(env, mode)
    d = state_dir() / "nx-profiles"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    try:
        if src.is_file():
            d.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(src), str(d / f"profile-{mode}-{stamp}.json"))
            for old in sorted(d.glob(f"profile-{mode}-*.json"), reverse=True)[KEEP_PROFILES:]:
                old.unlink()
        if cpu:
            d.mkdir(parents=True, exist_ok=True)
            doc = {"mode": mode, "suites": {n: {"wall": w, "user": u, "system": sy}
                                            for n, (w, u, sy) in sorted(cpu.items())}}
            (d / f"cpu-{mode}-{stamp}.json").write_text(json.dumps(doc, indent=1) + "\n")
            for old in sorted(d.glob(f"cpu-{mode}-*.json"), reverse=True)[KEEP_PROFILES:]:
                old.unlink()
    except OSError:
        return


def slowest(env: dict, mode: str, n: int = 3) -> str:
    """The n longest suites of this mode's last run, from its Nx profile, as "slowest: <project>
    <seconds>s, ..."; "" when the profile is missing or cannot be read. Never raises."""
    try:
        events = json.loads(profile_file(env, mode).read_text())
        tasks = [e for e in events if isinstance(e, dict) and e.get("ph") == "X"]
        tasks.sort(key=lambda e: -float(e.get("dur", 0)))
        top = [f"{str(e['name']).split(':')[0]} {float(e['dur']) / 1e6:.0f}s" for e in tasks[:n]]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return ""
    return "slowest: " + ", ".join(top) if top else ""


def with_slowest(text: str, env: dict, mode: str) -> str:
    tail = slowest(env, mode)
    return f"{text}; {tail}" if tail else text


def profile_tasks(env: dict, mode: str):
    """The task events of this mode's last profile, or None when it is missing or cannot be read."""
    try:
        events = json.loads(profile_file(env, mode).read_text())
        return [e for e in events if isinstance(e, dict) and e.get("ph") == "X"]
    except (OSError, ValueError, TypeError):
        return None


def pre_counts(env: dict) -> str:
    """"pre: <n> ran, <m> replayed" from the pre profile's per-task status, so apply-status can tell
    a warm pre (one suite or more replayed) from a cold one; "" with no profile. Never raises."""
    tasks = profile_tasks(env, "pre")
    if tasks is None:
        return ""
    try:
        status = [str((e.get("args") or {}).get("status", "")) for e in tasks]
    except AttributeError:
        return ""
    ran = sum(1 for st in status if st in ("success", "failure"))
    replayed = sum(1 for st in status if "cache" in st)
    return f"pre: {ran} ran, {replayed} replayed"


def over_budget(env: dict) -> str:
    """"over 120s: <project> <seconds>s, ..." longest first, or "over 120s: none", from the post
    profile; "" with no profile, so a missing profile is never read as every suite within budget."""
    tasks = profile_tasks(env, "post")
    if tasks is None:
        return ""
    try:
        slow = sorted(((float(e["dur"]) / 1e6, str(e["name"]).split(":")[0]) for e in tasks),
                      reverse=True)
    except (KeyError, ValueError, TypeError):
        return ""
    over = [f"{name} {secs:.0f}s" for secs, name in slow if secs > SUITE_BUDGET]
    return f"over {SUITE_BUDGET}s: " + (", ".join(over) or "none")


def post_detail(text: str, env: dict) -> str:
    tail = over_budget(env)
    return with_slowest(f"{text}; {tail}" if tail else text, env, "post")


def read_log(path: Path) -> list:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    return [ANSI.sub("", line).rstrip() for line in text.splitlines()]


def nx_summary(lines: list) -> str:
    keep = [ln.strip() for ln in lines
            if "Successfully ran target" in ln or "read the output from the cache" in ln]
    return " ".join(keep) or (lines[-1].strip() if lines else "")


TASK_START = re.compile(r"^> nx run (\S+):" + TARGET + r"\b")
FAILED_TASK = re.compile(r"^\s*-\s+(\S+):" + TARGET + r"\b")


def task_blocks(lines: list) -> dict:
    """Each task's output, by project: static output prints a task's lines whole when it ends, after
    a `> nx run <project>:test` line and the `> <command>` line Nx echoes."""
    blocks, current = {}, None
    for ln in lines:
        m = TASK_START.match(ln)
        if m:
            current = m.group(1)
            blocks[current] = []
            continue
        if current is None:
            continue
        if ln.startswith(" NX   "):
            current = None
            continue
        if not any(x.strip() for x in blocks[current]) and ln.startswith("> "):
            continue
        blocks[current].append(ln)
    return blocks


def suite_file(project: str) -> str:
    """The suite file a `suite-<name>` project runs, or the project name when no file matches."""
    if project.startswith("suite-"):
        for ext in (".sh", ".py"):
            name = "test-" + project[len("suite-"):] + ext
            if (HERE / name).exists():
                return name
    return project


def failures(lines: list) -> list:
    """The projects Nx lists as failed, in its order."""
    out = []
    for ln in lines:
        m = FAILED_TASK.match(ln)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def excerpt(block: list) -> list:
    """A failing suite's lines that say FAIL (at most 60, the rest counted), or its last 15."""
    said = [ln for ln in block if "FAIL" in ln]
    if not said:
        return [ln for ln in block if ln.strip()][-15:]
    if len(said) > 60:
        return said[:60] + [f"... {len(said) - 60} more FAIL lines not shown"]
    return said


UV_CACHE_MISS = re.compile(r"was not found in the cache|network was disabled|Request failed after")


def is_uv_suite(name: str) -> bool:
    try:
        with open(HERE / name, errors="replace") as f:
            return "uv run --script" in f.readline()
    except OSError:
        return False


def cache_misses(lines: list, failed: list) -> dict:
    """{project: the line naming the seed command}, for each failed uv-script suite whose output
    says a package was missing from uv's cache."""
    blocks = task_blocks(lines)
    out = {}
    for project in failed:
        name = suite_file(project)
        if is_uv_suite(name) and any(UV_CACHE_MISS.search(ln) for ln in blocks.get(project, [])):
            out[project] = (f"uv has no cached package for {name}; fill the cache with: "
                            f"python3 tests/seed-uv-cache.py (needs the network)")
    return out


def rerun_hint(project: str) -> str:
    return f"python3 tests/apply-suites.py run {project}"


def suite_project(name: str) -> str:
    """The Nx project for a suite named as `tests/test-x.sh`, `test-x.py`, `suite-x` or `x`."""
    n = name.rsplit("/", 1)[-1]
    if n.startswith("suite-"):
        return n
    if n.startswith("test-"):
        n = n[len("test-"):]
    for ext in (".sh", ".py", ".zsh"):
        if n.endswith(ext):
            n = n[: -len(ext)]
            break
    return "suite-" + n


def run_named(names: list) -> int:
    """`run SUITE...`: the named suites, uncached, through the environment every gate gives them
    (the pinned Node; mise's resolved directories in place of its shims), their whole output on
    this terminal. The way to run one suite by hand: `npx nx run` or a bare `sh tests/test-x.sh`
    takes the caller's PATH, and in a session whose PATH puts mise's shims first a suite that links
    a tool from PATH into a fixture reaches the shim, which then fails under the fixture's HOME
    ("mise ERROR sops command not found" in three suites, 2026-12-05)."""
    env = hook_env()
    projects = ",".join(dict.fromkeys(suite_project(n) for n in names))
    try:
        prefix, node, env = select_node(env)
        require_install(prefix)
        say("suites", f"running {projects} through Nx ({node}), uncached...")
        sys.stdout.flush()
        rc = run_nx(prefix, env, ["--projects=" + projects, "--skip-nx-cache"], sys.stdout, "run")
    except Refused as e:
        say("suites", f"{e}.")
        return 1
    return rc


def open_log(tag: str):
    tmp = os.environ.get("TMPDIR") or "/tmp"
    fd, name = tempfile.mkstemp(prefix=f"dotfiles-{tag}.", dir=tmp)
    return os.fdopen(fd, "w"), Path(name)


def require_install(prefix: list) -> None:
    """Refuse a gate whose node_modules does not hold what package-lock.json names."""
    current, why = install_is_current(SRC)
    if not current:
        cmd = " ".join(prefix + NPM_CI)
        raise Refused(f"node_modules does not hold what package-lock.json names ({why}). Install "
                      f"it with `{cmd}` in {SRC}, then run this again")


# --- pre -------------------------------------------------------------------------------------------

def keep_report(logpath: Path) -> Path:
    """Move a refusal's report from the temp directory into the state directory, keeping the newest
    KEEP_LOGS; the path to quote. The report stays where it is when it cannot be moved."""
    sd = state_dir()
    dest = sd / ("pre-apply-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + ".log")
    try:
        sd.mkdir(parents=True, exist_ok=True)
        shutil.move(str(logpath), str(dest))
        for old in sorted(sd.glob("pre-apply-*.log"), reverse=True)[KEEP_LOGS:]:
            old.unlink()
    except OSError:
        return logpath if logpath.exists() else dest
    return dest


def refuse(what: str, report: Path | None, counts: str = "") -> None:
    """Record a refusal in the ledger and announce it through the alert hook."""
    tail = f"; report: {report}" if report else ""
    ledger("refused", f"{what}{tail}" + (f"; {counts}" if counts else ""))
    alert_hook(f"dotfiles pre-apply: apply REFUSED: {what}{tail}")


def slow_projects(prefix: list, env: dict):
    """The projects declared slow, as Nx reports them (`nx show projects --projects tag:tier:slow`),
    or None when Nx cannot say. The map is read by the plugin alone; this asks it."""
    return tagged_projects(prefix, env, SLOW_TAG)


def tagged_projects(prefix: list, env: dict, tag: str):
    """The projects carrying `tag`, as Nx reports them, or None when Nx cannot say."""
    nx = SRC / "node_modules" / ".bin" / "nx"
    cmd = prefix + [str(nx), "show", "projects", "--projects", "tag:" + tag, "--json"]
    try:
        done = subprocess.run(cmd, env=nx_env(env), cwd=str(SRC), stdin=subprocess.DEVNULL,
                              capture_output=True, universal_newlines=True, errors="replace")
        if done.returncode != 0:
            return None
        found = json.loads(done.stdout)
    except (OSError, ValueError):
        return None
    if not isinstance(found, list) or not all(isinstance(p, str) for p in found):
        return None
    return found


# The dot folders an apply walks. Measured on chezmoi 2.74.2 in a fixture with `chezmoi cat`: data
# below `.chezmoi<other>/` (`.chezmoifoo`, `.chezmoidata.d`, `.chezmoiignore.d`, `.chezmoiroot.d`,
# `.chezmoi`) is not read, nor is data below any other dot folder; the four below are walked.
# `.chezmoiexternals`, `.chezmoiscripts` and `.chezmoitemplates` refuse a data file in them ("not
# allowed in ... directory"), and `.chezmoidata` is the data folder itself.
APPLY_DOT_FOLDERS = (".chezmoidata", ".chezmoiexternals", ".chezmoiscripts", ".chezmoitemplates")


def chezmoi_source_root(src: Path) -> Path:
    """The folder chezmoi reads as the source: `src`, or the one a `.chezmoiroot` file in it names
    (measured: `chezmoi source-path` and the data read follow it, a dot folder included, and data
    outside it is not read). OSError when the file cannot be read or names no folder inside `src`."""
    f = src / ".chezmoiroot"
    if not f.is_file():
        return src
    name = f.read_text(errors="replace").strip()
    target = (src / name).resolve()
    if not name or not target.is_dir() or not (target == src or target.is_relative_to(src)):
        raise OSError(f".chezmoiroot names {name!r}, which is no folder inside {src}")
    return target


DATA_FORMATS = (".json", ".jsonc", ".toml", ".yaml", ".yml")


def is_data_format_name(name: str) -> bool:
    """True for exactly `.chezmoidata.<format>` (`.chezmoidata.yaml`). Measured on chezmoi 2.74.2 with
    `chezmoi cat`: `.chezmoidata.foo.yaml`, `.chezmoidata.foo.bar.yaml` and `.chezmoidata.yaml.bak` are
    read as nothing, whether a file or a folder, so only the whole name before the one extension
    decides (a `Path.suffix` test alone takes the last extension and misses that)."""
    p = Path(name)
    return p.stem == ".chezmoidata" and p.suffix in DATA_FORMATS
NOT_ALLOWED_IN = (".chezmoiexternals", ".chezmoiscripts", ".chezmoitemplates")
RERUN_AFTER_UNLINK = "Re-run after the unlink: the folder it points to may hold findings of its own."
RERUN_AFTER_UNLINK_FILE = "Re-run after the unlink: the file it points to is a finding of its own."
RERUN_AFTER_UNLINK_DIR = "Re-run after the unlink: the folder it points to is a finding of its own."
# No word on what chezmoi does with one: measured on v2.74.2, it differs by kind (exit 1 for a pipe in a
# `.chezmoidata/` folder under a name with no leading dot, a hang for a pipe with a data name (`.chezmoidata.yaml`,
# below `node_modules` too), exit 0 for `.chezmoidata.txt` or a dot name in `.chezmoidata/`), and
# tests/test-nested-data-cli.py repeats each measurement.
NOT_REGULAR = "not a regular file, so the guard did not open it"
UNLINK_HOW = ("remove the link itself with `unlink %s`, never its target and never with a trailing slash"
              " (`rm -r` on a path with one follows the link and empties the folder it points to)")


def chezmoi_reading(rel: Path) -> str:
    """What an apply does with a data-named file, by its path below the source root: `read`, `ignored`,
    or `fails: <chezmoi's words>`. Measured on chezmoi 2.74.2 with `chezmoi cat` (tests/test-nested-data-cli.py
    repeats each measurement against the chezmoi on the machine): a data name below `.chezmoiexternals/`,
    `.chezmoiscripts/` or `.chezmoitemplates/` fails ("not allowed in <folder> directory"), a `.chezmoidata/`
    folder below one of the three included; below a `.chezmoidata/` folder that is below none of them, the first
    part that starts with a dot decides: one that starts with `.chezmoi` fails ("not allowed in .chezmoidata
    directory"), any other dot-led part (`.hid/`) makes chezmoi skip
    the whole path, `.chezmoi*` names below it included, and a path with no dot-led part and an unlisted
    extension fails ("unknown format"); a file named exactly `.chezmoidata.<ext>` is read for
    a listed extension and ignored for any other name (`.chezmoidata.txt`, `.chezmoidata.yaml.bak`,
    `.chezmoidata.foo.yaml`: is_data_format_name)."""
    parts = rel.parts
    data_at = parts.index(".chezmoidata") if ".chezmoidata" in parts else len(parts)
    for p in parts[:data_at]:
        if p in NOT_ALLOWED_IN:
            return f"fails: not allowed in {p} directory"
    if data_at < len(parts):
        below = parts[data_at + 1:]
        dotted = next((p for p in below if p.startswith(".")), None)
        if dotted is not None:
            return "fails: not allowed in .chezmoidata directory" if dotted.startswith(".chezmoi") else "ignored"
        return "read" if Path(below[-1]).suffix in DATA_FORMATS else "fails: unknown format"
    return "read" if is_data_format_name(parts[-1]) else "ignored"


WORKTREE_MOVE = ("that folder has to leave the source tree, and moving it is the user's to do, in a terminal"
                 " of their own (`git worktree move`); do not move it yourself and do not delete files from it")
CLONE_MOVE = ("move the clone's folder out of the source tree: the user's to do, in a terminal of their own,"
              " with an ordinary move of the folder and no git command (git refuses to move a main working tree);"
              " do not move it yourself and do not delete files from it")


def checkout_note(src: Path, rel: Path) -> str:
    """"; it sits in a git worktree or clone at <folder>: ..." for a finding below a folder that holds a
    `.git` entry (a linked worktree has a `.git` file, a clone a `.git` folder), else "". A worktree is
    moved with `git worktree move`; git refuses that for a clone, whose folder is moved as a plain folder.
    It tests the entry, not git, so a machine without git gets the note too."""
    for parent in rel.parents:
        if parent != Path(".") and os.path.lexists(src / parent / ".git"):
            how = WORKTREE_MOVE if (src / parent / ".git").is_file() else CLONE_MOVE
            return f"; it sits in a git worktree or clone at {parent}: {how}"
    return ""


def link_step(src: Path, rel: Path) -> str:
    """The unlink step of a link's line, or "" for a link inside another checkout: there the checkout's own
    note (checkout_note) is the whole step, since an unlink would edit a branch's files the note forbids."""
    return "" if checkout_note(src, rel) else UNLINK_HOW % shlex.quote(str(rel))


def rerun_text(src: Path, rel: Path, text: str) -> str:
    """A re-run note names the step it follows: the unlink, or, inside another checkout, the move."""
    return text.replace("the unlink", "the move") if checkout_note(src, rel) else text


def identity(path: Path, follow: bool = True) -> tuple:
    """(device, inode) of what is at `path`, or with `follow` false of the entry itself. Two spellings of
    one file (another case, on a filesystem that ignores it) give one identity."""
    s = os.stat(path) if follow else os.lstat(path)
    return (s.st_dev, s.st_ino)


def link_path(link: Path) -> list:
    """What the target of `link` covers: each further link its text goes through, then the file or folder it
    ends at, each as a path whose folders are no links. A chain's middle link and a link inside the path are
    in it, so removing one of them is held back like removing the end."""
    cur = Path(os.path.realpath(link.parent))
    todo = list(Path(os.readlink(link)).parts)
    covered = []
    while todo:
        part = todo.pop(0)
        if part == "..":
            cur = cur.parent
            continue
        step = cur / part  # an absolute text's first part, "/", replaces `cur`
        if not os.path.islink(step):
            cur = step
            continue
        if len(covered) >= 40:
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), str(link))
        covered.append(step)
        todo[:0] = Path(os.readlink(step)).parts
    return covered + [cur]


class Finding:
    """One line of the guard's output. `at` is what the line's step acts on; `tree` says the step removes a
    folder with what is in it; `links` are the links the line stands for, whose targets it holds back.
    `root` marks a link whose line waits until it holds another finding back: the source root's own data
    (root_data_links), or with `outside` any other link that reaches nested data (outside_links). `read`
    says that something can read through it."""

    def __init__(self, at: Path, text: str = "", tree: bool = False, links: tuple = (),
                 root: bool = False, read: bool = False, outside: bool = False):
        self.at, self.text, self.tree, self.links = at, text, tree, list(links)
        self.root, self.read, self.outside = root, read, outside


def root_data_links(src: Path) -> list:
    """[(link, read)] for each symlink that is the source root's own data: `.chezmoidata.<format>`, a
    `.chezmoidata` folder, and every link inside that folder, real or linked. `read` is false where
    chezmoi reads no data through the link (measured on v2.74.2): a format name that leads to a folder
    (it fails), `.chezmoidata` that leads to a file, and inside the folder a link to a folder or a
    dot-led path. A link with no target that can be reached is left out: it covers nothing."""
    out = []
    data = src / ".chezmoidata"
    for p in sorted(src.iterdir()):
        if p.is_symlink() and (p == data or is_data_format_name(p.name)) and os.path.exists(p):
            out.append((p, p.is_dir() == (p == data)))
    # A folder that holds the source is not walked: its link holds the whole tree already.
    if data.is_dir() and not Path(os.path.realpath(src)).is_relative_to(os.path.realpath(data)):
        def raise_it(e: OSError) -> None:
            raise e

        for dirpath, dirnames, filenames in os.walk(data, onerror=raise_it):
            dirnames.sort()
            for name in sorted(dirnames + filenames):
                p = Path(dirpath) / name
                if p.is_symlink() and os.path.exists(p):
                    out.append((p, not p.is_dir() and chezmoi_reading(p.relative_to(src)) == "read"))
    return out


def tree_entries(root: Path) -> tuple:
    """(links, files) of every folder below `root`, dot folders, `.git` and other checkouts included, with no
    link followed. `files` is [(folder, names)]. A folder that cannot be listed is passed over: the walk of
    what an apply reads fails on its own for one that matters."""
    links, files, todo = [], [], [str(root)]
    while todo:
        here = todo.pop()
        try:
            with os.scandir(here) as it:  # an entry's kind comes with the listing: no call for each file
                entries = list(it)
        except OSError:
            continue
        names = []
        for e in entries:
            if e.is_symlink():
                links.append(Path(e.path))
            if e.is_dir(follow_symlinks=False):
                todo.append(e.path)
            else:
                names.append(e.name)
        files.append((here, names))
    return sorted(links), files


def reached(chain: list) -> tuple:
    """(identities of what a link_path covers, identities of every folder above those)."""
    return ({identity(p, False) for p in chain}, {identity(a) for p in chain for a in p.parents})


def covers(reach: tuple, finding: Finding, ids: set) -> bool:
    """Whether a link with that `reached` holds the finding: it reaches it or a folder above it (`ids`), or
    the finding's step removes a folder that the link reaches into."""
    own = identity(finding.at, False)
    return bool(reach[0] & ids) or (finding.tree and own in reach[1])


def finding_ids(finding: Finding, known: dict) -> set:
    """The identities of the finding and of every folder above it."""
    folder = finding.at.parent
    if folder not in known:
        known[folder] = {identity(a) for a in (folder, *folder.parents)}
    return known[folder] | {identity(finding.at, False)}


def outside_links(links: list, found: list) -> list:
    """A Finding for each link of the checkout that reaches nested data and is no finding itself. Any link
    counts, whatever its name or place: a template, the ignore list, a script, a deployed file, a shortcut to a
    folder. A link with no target that can be reached (a loop, a dangling one) reaches nothing."""
    own = {identity(k, False) for f in found for k in f.links}
    known: dict = {}
    targets = [(f, finding_ids(f, known)) for f in found if not f.root]
    out = []
    for link in links:
        if not os.path.exists(link) or identity(link, False) in own:
            continue
        reach = reached(link_path(link))
        if any(covers(reach, f, ids) for f, ids in targets):
            out.append(Finding(link, links=[link], root=True, read=True, outside=True))
    return out


def data_part(name: str) -> bool:
    return name == ".chezmoidata" or name.startswith(".chezmoidata.")


def data_items(end: Path, found: list) -> list:
    """The outermost data-named file or folder of each finding below `end`."""
    items = []
    for f in found:
        if f.root or not f.at.is_relative_to(end):
            continue
        parts = f.at.relative_to(end).parts
        at = next((i for i, p in enumerate(parts) if data_part(p)), None)
        if at is not None and end.joinpath(*parts[:at + 1]) not in items:
            items.append(end.joinpath(*parts[:at + 1]))
    return items


def data_folder(src: Path, end: Path) -> bool:
    """Whether `end` is a data-named folder below the source root, or a folder inside one."""
    real = Path(os.path.realpath(src))
    return end.is_relative_to(real) and any(data_part(p) for p in end.relative_to(real).parts)


def rename_line(src: Path, root: Path, finding: Finding, end: Path, head: str, items: list, chains: list) -> str:
    """The line of a link to a folder that holds more than data. A copy of the folder would copy the data
    names with it, so the step renames each data file or folder to a dot name, which no apply reads, and says
    what to repair. It waits while a link to a file, or one that is a finding, reaches the same data: that
    link's line comes first, since a rename would leave it without a target."""
    link = finding.at
    rel = os.path.relpath(link, src)
    for item in items:
        note = checkout_note(root, item.relative_to(root)) if item.is_relative_to(root) else ""
        if note:
            return head + note + ")"
    blockers, others = [], []
    for other, f, chain in chains:
        inside = next((i for i in items if other.is_relative_to(i)), None)
        last = chain[-1]
        if other == link or not any(p.is_relative_to(i) or p == last and last.is_dir() and i.is_relative_to(last)
                                    for p in chain for i in items if i != inside):
            continue
        # Another link to such a folder waits for nothing: two of them would wait for each other.
        to_repoint = inside is not None or f.outside and last.is_dir() and not data_folder(src, last)
        (others if to_repoint else blockers).append(os.path.relpath(other, src))
    if blockers:
        return head + f". Do the lines of these links first, then run again: {', '.join(sorted(blockers))})"
    renames = []
    for item in items:
        new = item.parent / (".kept-" + item.name.lstrip("."))
        while os.path.lexists(new):
            new = new.parent / (new.name + "-2")
        renames.append((item, new))
    step = " && ".join(f"mv -- {shlex.quote(os.path.relpath(a, src))} {shlex.quote(os.path.relpath(b, src))}"
                       for a, b in renames)
    repair = ", ".join(f"{rel}/{a.relative_to(end)} is then {rel}/{b.relative_to(end)}" for a, b in renames)
    also = f". Repoint {', '.join(sorted(others))} too, which reached the same data" if others else ""
    return head + (". It reaches a folder that holds more than data, so nothing is copied. To end this, give the"
                   f" data a name that chezmoi does not read: `{step}`. Then repair what reads it through this"
                   f" link: {repair}{also})")


def root_link_line(src: Path, root: Path, finding: Finding, chain: list, found: list, chains: list) -> str:
    """The line of a root data link, or of another link from outside the data (Finding.outside), that holds
    something back: the link, its target, and the one step that ends it. `chain` is its link_path, `chains`
    [(link, finding, link_path)] of every link the guard knows, and `root` the checkout. The step moves the
    target into the link's place only where that takes data alone and leaves no known link dangling;
    otherwise it copies, and the old files are listed by the runs after it. rename_line is the step for a link
    to a folder that holds more than data. Each link's name is relative to the source root."""
    real_src = Path(os.path.realpath(src))
    link, end = finding.at, chain[-1]
    rel = os.path.relpath(link, src)
    name = shlex.quote(rel)
    what = "reaches nested data" if finding.outside else "is data of the source root itself"
    head = f"{rel} -> {end} (a link that {what}: keep its target, remove nothing at or below it"
    note = checkout_note(root, link.relative_to(root)) if finding.outside else ""
    if note:
        return head + note + ")"
    above = Path(os.path.realpath(link.parent)).is_relative_to(end)
    stray = finding.outside and link.is_relative_to(src) and any(data_part(p) for p in link.relative_to(src).parts)
    special = finding.outside and not (end.is_dir() or end.is_file())
    if not finding.read or above or special or stray:
        why = ("It sits inside nested data itself" if stray
               else "It points at a folder it sits in" if finding.outside and above
               else "Its target is no regular file or folder" if special else "chezmoi reads no data through it")
        own = identity(link, False)
        through = sorted(os.path.relpath(other, src) for other, f, c in chains
                         if f.root and other != link and any(identity(p, False) == own for p in c[:-1]))
        if through:
            return head + f". Other links go through it: do their lines first, then run again: {', '.join(through)})"
        return head + f" while the link is there. {why}, so {UNLINK_HOW % name})"
    if finding.outside and end.is_dir():
        if data_folder(src, end):
            # A copy would copy those names into the link's place, and both would be listed as stray data.
            if any(data_part(n) for _, ds, fs in os.walk(end) for n in ds + fs):
                return head + (". It reaches data that holds data-named files of its own, so no step is safe to"
                               " print: copy what you need and repoint the link by hand)")
        elif data_items(end, found):
            return rename_line(src, root, finding, end, head, data_items(end, found), chains)
    head += ". "

    def moves() -> bool:
        direct_in_tree = len(chain) == 1 and end.is_relative_to(real_src)
        if not direct_in_tree or not Path(os.path.realpath(link.parent)).is_relative_to(real_src):
            return False
        inner = end.relative_to(real_src)
        if checkout_note(src, inner / "x"):
            return False
        if any(p.is_relative_to(end) or end.is_relative_to(p)
               for other, _, c in chains if other != link for p in c):
            return False
        # A file that gets here is a finding itself or sits in a folder that is one. A folder has to be a data
        # folder, since any other may hold more than data, and hold no link, which a move could break.
        return not end.is_dir() or end.name == ".chezmoidata" and not any(
            os.path.islink(os.path.join(d, n)) for d, ds, fs in os.walk(end) for n in ds + fs)

    if moves():
        target = shlex.quote(str(end.relative_to(real_src)))
        return head + f"To end this, move the target to where the link is: `unlink {name} && mv -- {target} {name}`)"
    spare = rel + ".copy"
    while os.path.lexists(src / spare):
        spare += ".copy"
    copy = shlex.quote(spare)
    return head + (f"To end this, put a copy where the link is: `cp -RL {name} {copy} && unlink {name}"
                   f" && mv -- {copy} {name}`. Then run again: the old files can be listed, and {rel} then holds"
                   " a copy of their data)")


def with_copies(src: Path, root: Path, printed: list, found: list, files: list) -> dict:
    """{finding: path} for each printed plain file whose bytes a file outside the nested data also holds, so
    that its line can say the data stays there; a copy step leaves such a file. The root's own data is named
    before any other. A file in a `.git` folder, another checkout or `node_modules` is not named: none of them
    is the checkout's to keep."""
    wanted = {}
    for f in printed:
        if not f.links and not f.tree and not f.root and f.at.is_file() and f.at.stat().st_size:
            wanted.setdefault(f.at.stat().st_size, []).append(f)
    if not wanted:
        return {}
    listed = {identity(f.at, False) for f in found if not f.root}
    real_src = Path(os.path.realpath(src))
    out: dict = {}
    candidates = []
    for here, names in files:
        folder = Path(here)
        parts = folder.relative_to(root).parts
        if ".git" in parts or "node_modules" in parts or (parts and checkout_note(root, Path(*parts, "x"))):
            continue
        inner = folder.relative_to(real_src).parts if folder.is_relative_to(real_src) else ()
        for n in names:
            path = (*inner, n)
            at = next((i for i, p in enumerate(path) if data_part(p)), None)
            if at in (None, 0):  # not data by name, or the root's own
                candidates.append((at is None, os.path.relpath(folder / n, src), folder / n))
    for _, rel, path in sorted(candidates):
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size not in wanted or identity(path) in listed:
                continue
            data = path.read_bytes()
            for f in wanted[info.st_size]:
                if f not in out and f.at.read_bytes() == data:
                    out[f] = rel
        except OSError:
            continue  # a file that cannot be read is not one to promise
    return out


def printed_findings(found: list) -> list:
    """The findings to print: the one hold-back rule. Every link a line stands for holds its target
    (link_path), a file or a folder. A finding at or below a held target, or whose step removes a folder
    with a held target in it, is left to a later run, so that no line tells the reader to touch what another
    line calls "never its target". Links that hold each other (a link to a folder above it, or two into each
    other's folders) would leave no line at all, so they are printed together unless a link outside their
    circle holds one of them: a link's step is its `unlink`, which removes no file. So something is always
    printed while anything is held. A root data link or a link from outside the data (Finding.root) is a
    line only while it holds some other finding back: it then holds that finding in every case, since
    removing it loses what is read through the link, and it waits only for a link that is neither. Returns
    [(finding, chain)], chain the link_path of a single link."""
    chains = [[link_path(k) for k in f.links] for f in found]
    reach = [reached([p for c in cs for p in c]) for cs in chains]
    known: dict = {}
    holders = []
    for j, f in enumerate(found):
        ids = finding_ids(f, known)
        # A link that goes through a root link (data or outside) does not wait for it: its `unlink` takes nothing that
        # the root link does not reach by itself, and the root link's step could leave it without a target.
        own = identity(f.at, False) if f.links and not f.tree and not f.root else None
        holders.append({i for i, h in enumerate(reach) if i != j and covers(h, f, ids)
                        and not (found[i].root and own and identity(found[i].at, False)
                                 in {identity(p, False) for c in chains[j] for p in c})})

    roots = {j for j, f in enumerate(found) if f.root}
    others = [j for j in range(len(found)) if j not in roots]
    root_held = {j for j in others if holders[j] & roots}

    def all_holders(j: int) -> set:
        seen, todo = set(), [j]
        while todo:
            for i in holders[todo.pop()] - roots - seen:
                seen.add(i)
                todo.append(i)
        return seen

    closure = {i: all_holders(i) for i in others if found[i].links}
    useful = {r for r in roots if any(r in holders[j] for j in others)}
    printed = {r for r in useful if holders[r] - roots <= root_held}
    for j in others:
        if j not in root_held and (all(j in closure[i] for i in closure[j]) if found[j].links else not holders[j]):
            printed.add(j)
    if others and not printed:  # never exit 0 over a finding, nor exit 1 with no line
        printed = useful or set(others)
    return [(f, chains[j][0] if chains[j] else []) for j, f in enumerate(found) if j in printed]


def shadowing_data(root: Path) -> list:
    """Each file below the source root that is chezmoi data by its name (`.chezmoidata.<anything>`, or a
    file in a `.chezmoidata/` folder), as "<path> (<why>)", relative to the source root (`src`, or the folder a `.chezmoiroot` in it
    names; OSError when that names no folder inside `src`).

    chezmoi reads a `.chezmoidata.<format>` file and every file at any depth in a `.chezmoidata/`
    directory not only at the source root but in every directory it walks below it, .chezmoiignore
    notwithstanding, and a file read later replaces an earlier one's lists. A finding is by name: some are
    ignored by chezmoi (`.chezmoidata.txt`, a dot file in `.chezmoidata/` whose first dot-led part does not start with `.chezmoi`; one that does makes chezmoi fail), some make it fail first (a
    `README.md` in `.chezmoidata/`, a data file in `.chezmoitemplates/`), some leave the render as it
    was (an empty file); the guard refuses all, and claims no effect in the part of a line that
    every kind shares. An apply walks no dot
    folder except `.chezmoidata`, `.chezmoiexternals`, `.chezmoiscripts` and `.chezmoitemplates`
    (APPLY_DOT_FOLDERS: the set measured on v2.74.2, not read from chezmoi's source, and pinned for
    worktrees by tests/test-chezmoi-skips-worktrees.py), so a worktree under `.claude/worktrees/` or
    `.worktrees/` is never read by an apply (`managed`, `cat`, `diff`, `apply`) and is not walked here, nor is an
    unknown `.chezmoi<name>/` folder. `chezmoi data` and `chezmoi execute-template` DO read a
    worktree: that is how, on 2026-12-02 (commit fecd173), a suite that rendered from the live source
    root got the grants of a worktree on an older base in place of the checkout's. Those suites now
    render from a copy of the tracked files (tests/source_copy.py), which holds no worktree. Two live
    readers of a worktree's data are left in the base. setup/overlay-doctor's trust_check_wanted()
    reads `chezmoi data` for `trustCheck`; that key is config data no `.chezmoidata` sets, and the
    check it gates is advisory. docs/reference/private-layer.md shows a hand-run `chezmoi
    execute-template` of the start file from the checkout; its output takes a differing worktree's
    data. Every nested data file an apply reads is reported, in this run or in a later one (printed_findings),
    one that matches the root's file at the same relative path byte for byte included: such a twin was
    measured to change an apply's result
    (the root's `.chezmoidata.yaml` against its `.chezmoidata/` folder, and two files inside the
    root's `.chezmoidata/`), so the root's own copy gives no reason to pass it. The reason in each line says whether
    the root has the file, has it with other bytes, or has it with the same bytes; for the same bytes
    it adds what an apply does with that kind of file (chezmoi_reading): "still read by an apply",
    "an apply ignores it", or that chezmoi fails on it, with its words.
    `node_modules` is read as source like any other plain folder (measured: an apply reads data under
    `node_modules/`, `sub/node_modules/` and `node_modules/pkg/`, in both forms), and is walked at any
    depth, and there only a `.chezmoidata.<format>` file or a file in
    a `.chezmoidata/` folder is read; every other file under it is ignored. A dot folder in it is
    skipped as elsewhere. The walk begins at the folder a `.chezmoiroot` names (the checkout's own
    data is that folder's), so a root named for a dot folder is still checked.

    A finding below a folder that holds a `.git` entry (a linked worktree, or a clone) says so and says
    that folder has to leave the source tree and that no file in it is to be deleted (checkout_note). A
    worktree is moved with `git worktree move`, in a terminal of the user's own; git refuses that for a
    clone, so a clone's line says to move the clone's folder as a plain folder, with no git command.

    A link inside a git worktree or clone gets the checkout's step (checkout_note) and no unlink: removing
    the link would edit a branch's files that step says not to touch (link_step).

    A link is removed with `unlink <path>`, and its line prints that command (UNLINK_HOW): `rm -r
    <link>/` with a trailing slash follows the link and empties the folder it points to (measured with
    GNU rm 9.12: "Not a directory", the target emptied, the link left; the test pins it on Linux). A
    `.chezmoidata` below the root that is a symlink to a folder is followed, and its files are
    listed on one line that names the link, not a path through it: `sub/.chezmoidata -> <target> (a
    link to a folder: ...) holds: <file> (<why>); ...`. No line names a path through the link, and an
    error below one (OSError, exit 2) names the link too, never the file below it, because removing a
    path through the link deletes the target's file. A file that is a symlink is listed as `<path> ->
    <target> (a link to a file ...)` when it is found in the source tree, and as an unmarked entry of the link's
    line when it is below a linked folder (the link's `unlink` covers it). One rule holds back a link's target
    (printed_findings), for every link a line stands for: a `.chezmoidata` link, a data-named link, a
    `.chezmoi*` link in a data folder, each link a `holds:` list covers, and the source root's own data
    link (root_data_links: the `.chezmoidata.<format>` file, the `.chezmoidata/` folder, a link inside
    it). The last has a line only while it holds a finding back (root_link_line). So has any other link of
    the checkout that reaches nested data, whatever its name or place (outside_links): the walk for those,
    every folder included, is made only when there is a finding. A link from outside the checkout is not
    seen, and neither is a path written in a file. A line for a file whose bytes another file outside the
    nested data holds names that file (with_copies).
    The target may be a file or a
    folder, inside the source tree or above it, and it covers each further link the link's text goes through
    (link_path). No finding at or below a held target is printed, nor a folder whose removal would take one:
    printed beside the link's line they would tell the reader to remove what that line calls "never its target".
    The run after the unlink lists them. The link's line says to run again when its target is a finding of its
    own (RERUN_AFTER_UNLINK_FILE, RERUN_AFTER_UNLINK_DIR) or a folder that may hold one (RERUN_AFTER_UNLINK).
    Every followed `.chezmoidata` link with a target in the tree has its line, even when the walk below it finds
    no file (a folder named `.chezmoidata.yaml` in the target still makes chezmoi fail). The link wins because
    its `unlink` is the one step that cannot touch the target. Links that hold each other are printed together.
    A file is looked at with `os.stat` before a byte of it is read: one that is not a regular file (a named
    pipe, which blocks a reader, a socket, a device, or a link to one) is listed as NOT_REGULAR and never
    opened; the line says nothing of chezmoi, whose answer to a pipe differs by kind (NOT_REGULAR). Measured on
    v2.74.2 with `chezmoi cat`: the data under a linked folder is read and replaces the root's. A
    symlink to a file inside a `.chezmoidata/` folder is read too, and so is a
    `.chezmoidata.<format>` name that links to a file. A symlinked subfolder inside a real
    `.chezmoidata/` folder is not read, and neither is a plain symlinked folder holding a
    `.chezmoidata.<format>` file or folder (`managed` lists the link, `cat` renders the root's data),
    so neither is followed. A link whose target is missing or unreadable makes chezmoi fail ("no such
    file or directory"), so the guard raises OSError for it and `nested-data` exits 2, as it does for
    an unreadable data file or folder (mode 000, in a real or a linked `.chezmoidata/`, or below any
    plain folder an apply walks: chezmoi fails on each, measured): a dangling link or a mode-000 file
    inside a `.chezmoidata/` folder, with or without a copy at the root (the file is read before the
    root's copy is looked for). A `.chezmoidata.<format>` name that is a folder, or links to one, is a
    finding that says chezmoi fails on it ("is a directory", measured). Exit 2 means "could not
    check", and `pre` refuses on it as on a finding, so the stricter code costs nothing and matches
    that chezmoi fails there. A second link to a folder already followed is listed too, on its own
    line. Every folder below a `.chezmoidata/` folder, a dot folder included, is walked, whether the
    folder is real or linked (chezmoi reads no dot folder there; refusing it too is the safe side)."""
    src = chezmoi_source_root(root)
    found: list = []  # of Finding

    def raise_it(e: OSError) -> None:
        raise e

    def raise_for(link: Path, target: Path, e: OSError) -> None:
        """An error below a linked folder names the link, never a path through it."""
        rel = link.relative_to(src)
        note = checkout_note(src, rel)
        step = note or (f". Remove no path below the link: `unlink {shlex.quote(str(rel))}`"
                        " removes the link itself and leaves the folder it points to")
        raise OSError(f"{rel} -> {target} is a link to a folder, and something below it"
                      f" cannot be read ({e.strerror}){step}") from None

    def chezmoi_named_dirs(here: Path, dirnames: list) -> list:
        """The folders in `here`, a folder inside a `.chezmoidata/` folder, that chezmoi refuses by name:
        the first dot-led part below `.chezmoidata` starts with `.chezmoi` (measured on v2.74.2: it fails,
        "not allowed in .chezmoidata directory", empty or not, at any depth, real or linked; a plain dot
        folder ahead of it hides it). One that holds a file is left to that file's line; one that holds
        none, and a link to a folder, has only its own."""
        parts = here.relative_to(src).parts
        if any(p.startswith(".") for p in parts[parts.index(".chezmoidata") + 1:]):
            return []
        return [d for d in sorted(dirnames) if d.startswith(".chezmoi")
                and ((here / d).is_symlink() or not any(f for _, _, f in os.walk(here / d)))]

    def walk():
        for dirpath, dirnames, filenames in os.walk(src, onerror=raise_it):
            here = Path(dirpath)
            inside = ".chezmoidata" in here.relative_to(src).parts
            chezmoi_dirs = chezmoi_named_dirs(here, dirnames) if inside else []
            folders = [] if inside or here == src else [
                d for d in dirnames if is_data_format_name(d)]
            # Below a `.chezmoidata/` folder every folder is walked, a dot folder too, as in a linked one.
            dirnames[:] = sorted(d for d in dirnames
                                 if inside or not d.startswith(".") or d in APPLY_DOT_FOLDERS)
            yield dirpath, filenames, None, folders, chezmoi_dirs
            if inside or here == src:
                continue
            link = here / ".chezmoidata"
            if link.is_symlink():
                # os.walk lists a link to a folder but does not enter it; chezmoi reads the data
                # under it. A dangling or looping link is no folder to os.walk, so it is listed
                # among the files and is caught here too.
                try:
                    target = link.resolve(strict=True)
                except (OSError, RuntimeError) as e:
                    raise OSError(f"{link.relative_to(src)} is a symlink chezmoi cannot follow: {e}")
                if not target.is_dir():
                    continue
                for sub, subdirs, names in os.walk(link, onerror=lambda e, l=link, t=target: raise_for(l, t, e)):
                    yield sub, names, (link, target), [], chezmoi_named_dirs(Path(sub), subdirs)

    real_src = src.resolve()

    def covers_tree(t: Path) -> bool:
        """The target of a link is in the source tree, or the tree is in it."""
        return t.is_relative_to(real_src) or real_src.is_relative_to(t)

    linked = {}

    def link_entry(via) -> list:
        """The entries of the one line of a linked folder, made at its first use."""
        if via[0] not in linked:
            linked[via[0]] = (Finding(via[0], links=[via[0]]), via[1], [])
            found.append(linked[via[0]][0])
        return linked[via[0]]

    for dirpath, filenames, via, folders, chezmoi_dirs in walk():
        here = Path(dirpath)
        parts = here.relative_to(src).parts
        if ".chezmoidata" in parts:
            # Every file at any depth in the outermost `.chezmoidata/` folder counts.
            base = src.joinpath(*parts[:parts.index(".chezmoidata")])
            files = [here / f for f in sorted(filenames)]
        else:
            base = here
            files = [here / f for f in sorted(filenames) if f.startswith(".chezmoidata.")]
        if via is not None and covers_tree(via[1]):
            # Its target is held back, so the link has a line even when the walk below it finds no file.
            link_entry(via)
        if base == src:
            continue
        for d in sorted(folders):
            p = here / d
            rel = p.relative_to(src)
            note = checkout_note(src, rel)
            if p.is_symlink():
                step = f": {link_step(src, rel)}" if not note else ""
                found.append(Finding(p, f"{rel} -> {p.resolve()} (a link to a folder named like a data file;"
                                     f" chezmoi fails on it, \"is a directory\"{step}{note}", links=[p]))
            else:
                found.append(Finding(p, f"{rel} (a folder named like a data file; chezmoi fails on it,"
                                     f" \"is a directory\"{note})", tree=True))
        for d in chezmoi_dirs:
            p = here / d
            rel = p.relative_to(src)
            why = ('a folder whose name starts with `.chezmoi`, inside a `.chezmoidata/` folder; chezmoi fails on it,'
                   ' "not allowed in .chezmoidata directory"')
            if via is not None:
                line, _, entries = link_entry(via)
                entries.append(f"{p.relative_to(via[0])} ({why})")
                if p.is_symlink():
                    line.links.append(p)
            elif p.is_symlink():
                note = checkout_note(src, rel)
                step = f": {link_step(src, rel)}" if not note else ""
                found.append(Finding(p, f"{rel} -> {p.resolve()} (a link to {why}{step}{note}", links=[p]))
            else:
                found.append(Finding(p, f"{rel} ({why}{checkout_note(src, rel)})", tree=True))
        for f in files:
            twin = src / f.relative_to(base)
            rel = f.relative_to(src)
            # Look at the file before reading a byte: a named pipe blocks a reader until a writer comes,
            # and chezmoi fails on one. Then read it: chezmoi fails on a file it cannot read (a dangling
            # link, mode 000), so this raises OSError whether or not the root has a copy, and `nested-data`
            # exits 2.
            try:
                if not stat.S_ISREG(os.stat(f).st_mode):
                    data = None
                else:
                    data = f.read_bytes()
            except OSError as e:
                if via is None:
                    raise
                raise_for(via[0], via[1], e)
            if data is None:
                why = NOT_REGULAR
            elif not twin.is_file():
                why = f"the checkout has no {twin.relative_to(src)}"
            elif data != twin.read_bytes():
                why = f"differs from the checkout's {twin.relative_to(src)}"
            else:
                what = chezmoi_reading(rel)
                tail = {"read": "still read by an apply", "ignored": "an apply ignores it"}.get(what, f"chezmoi {what}")
                why = f"same bytes as the checkout's {twin.relative_to(src)}, {tail}"
            if via is None and f.is_symlink():
                step = link_step(src, rel)
                found.append(Finding(f, f"{rel} -> {f.resolve()} (a link to a file: {step + '; ' if step else ''}"
                                     f"{why}{checkout_note(src, rel)}", links=[f]))
            elif via is None:
                found.append(Finding(f, f"{rel} ({why}{checkout_note(src, rel)})"))
            else:
                line, _, entries = link_entry(via)
                entries.append(f"{f.relative_to(via[0])} ({why})")
                if f.is_symlink():
                    line.links.append(f)

    of_a_link_line = {line: (link, target, entries) for link, (line, target, entries) in linked.items()}
    own_entries = {identity(f.at, False) for f in found}
    found += [Finding(p, links=[p], root=True, read=read) for p, read in root_data_links(src)]
    # The whole checkout is walked only when there is something a link could reach.
    links, files = tree_entries(root) if own_entries else ([], [])
    found += outside_links(links, found)
    printed = printed_findings(found)
    chains = [(k, f, link_path(k)) for f in found for k in f.links]
    copies = with_copies(src, root, [f for f, _ in printed], found, files)
    lines = []
    for finding, chain in printed:
        if finding.root:
            lines.append(root_link_line(src, root, finding, chain, found, chains))
            continue
        rel = finding.at.relative_to(src)
        if finding in copies:
            opening = f"{rel} ("
            lines.append(f"{opening}{copies[finding]} holds a copy of this data; {finding.text[len(opening):]}")
        elif finding in of_a_link_line:
            _, target, entries = of_a_link_line[finding]
            step = link_step(src, rel)
            rerun = f". {rerun_text(src, rel, RERUN_AFTER_UNLINK)}" if covers_tree(target) else ""
            lines.append(f"{rel} -> {target} (a link to a folder{': ' + step if step else ''}"
                         f"{checkout_note(src, rel)}{rerun}) holds: " + ("; ".join(entries) or "nothing of its own"))
        elif finding.links:
            end = chain[-1]
            if any(identity(p, False) in own_entries for p in chain):
                rerun = RERUN_AFTER_UNLINK_DIR if end.is_dir() else RERUN_AFTER_UNLINK_FILE
            else:
                rerun = RERUN_AFTER_UNLINK if end.is_dir() and covers_tree(end) else ""
            lines.append(finding.text + (f". {rerun_text(src, rel, rerun)}" if rerun else "") + ")")
        else:
            lines.append(finding.text)
    return lines


def nested_data(root: Path) -> int:
    """`nested-data [ROOT]`: shadowing_data(ROOT), one finding per line on stdout. Exit 1 when there
    is one, 0 when none, 2 when ROOT is not a directory or a file under it cannot be read. A caller
    that reads the exit status alone (dotfiles-apply, over SSH) tells an answer from a failure to
    answer: an older apply-suites.py without this command exits 2 with its usage line."""
    if not root.is_dir():
        print(f"apply-suites: nested-data: {root} is not a directory", file=sys.stderr)
        return 2
    try:
        found = shadowing_data(root.resolve())
    except OSError as e:
        print(f"apply-suites: nested-data: cannot read the source tree: {e}", file=sys.stderr)
        return 2
    for line in found:
        print(line)
    return 1 if found else 0


NESTED_DATA_IS = "is chezmoi data below the source root"


PIN_TEST = SRC / "tests" / "test-chezmoi-skips-worktrees.py"
# The pinning test calls chezmoi and python3 only (no git), so a machine without git still runs it.
PIN_TOOLS = ("chezmoi", "python3")


def pin_worktrees(env: dict):
    """Run the pinning test of what the nested-data guard assumes (the chezmoi on this machine skips a
    worktree below a dot folder), in its `--plain` mode that needs python3 and chezmoi and nothing
    else, and return (exit status, its output); an exit status that is not 0 is a failure. None when
    it does not run: a tool of PIN_TOOLS is missing from the hook's PATH (chezmoi among them is
    today's behavior: the other suites decide), or the file is absent. It does not wait for the
    other tools `missing_tools` names, so a machine without one still tests its chezmoi."""
    if not PIN_TEST.is_file() or any(shutil.which(t, path=env.get("PATH", "")) is None for t in PIN_TOOLS):
        return None
    try:
        done = subprocess.run([sys.executable, str(PIN_TEST), "--plain"], env=env, cwd=str(SRC),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"the pinning test could not run: {e}"
    return done.returncode, done.stdout


def pre() -> int:
    ledger("start")
    # `post` reports this apply's counts from the pre profile; a pre that skips must leave none.
    profile_file(hook_env(), "pre").unlink(missing_ok=True)
    if os.environ.get("DOTFILES_SKIP_PRE_APPLY") == "1":
        say("pre-apply", "SKIPPED by DOTFILES_SKIP_PRE_APPLY=1; the apply goes ahead untested.")
        ledger("skipped", "DOTFILES_SKIP_PRE_APPLY=1")
        return 0
    try:
        shadows = shadowing_data(SRC)
    except OSError as e:
        say("pre-apply", f"cannot read the source tree for nested chezmoi data ({e}). Apply ABORTED,"
            " nothing was deployed.")
        refuse(f"nested chezmoi data could not be checked ({e})", None)
        return 1
    if shadows:
        say("pre-apply", "each line below " + NESTED_DATA_IS + " (by its name: `.chezmoidata.<anything>`, or a file"
            " in a `.chezmoidata/` folder; this check does not judge whether it changes an apply's render):\n  "
            + "\n  ".join(shadows)
            + "\n  Paths are relative to the source root. A line that says it sits in a git worktree or clone:"
            " that folder has to leave the source tree, and moving it is the user's to do, in a terminal of their"
            " own (a worktree: `git worktree move`; a clone: move the clone's folder as a plain folder, with no"
            " git command), so do not move it and do not delete files from it. A line `path -> target` names a link:"
            " run the `unlink` command it prints, never `rm -r` on the path with a trailing slash and never"
            " anything on the target. A link line for data of the source root itself: run the step it prints, which"
            " may move or copy the target, and remove nothing by hand. A link line holds back what its target"
            " covers, so run the check again after that step. Every other line: remove the file it names, or the folder if"
            " it calls it a folder, nothing more. A folder may hold files of its own, so look in it first. A copy of the"
            " checkout's own data counts too."
            " Apply ABORTED, nothing was deployed.")
        refuse("nested chezmoi data below the source root: " + "; ".join(shadows), None)
        return 1
    env = hook_env()
    pinned = pin_worktrees(env)
    if pinned is not None:
        if pinned[0] != 0:
            say("pre-apply", "this chezmoi no longer skips what the nested-data guard assumes it skips"
                " (tests/test-chezmoi-skips-worktrees.py failed). Apply ABORTED, nothing was deployed:\n  "
                + "\n  ".join(pinned[1].splitlines()[-15:]))
            refuse("chezmoi no longer skips worktrees (tests/test-chezmoi-skips-worktrees.py failed)", None)
            return 1
        say("pre-apply", (pinned[1].strip().splitlines() or ["chezmoi skips worktrees"])[-1])
    missing = missing_tools(env)
    if missing:
        say("pre-apply", "suites SKIPPED, not installed: " + " ".join(missing)
            + ". The apply goes ahead untested;\n  install them (the Brewfile, or the distribution"
            " packages) and the next apply runs the suites.")
        ledger("skipped", "suites tools not installed: " + " ".join(missing))
        return 0
    try:
        log, logpath = open_log("pre-apply")
    except OSError:
        say("pre-apply", "no temp file for the log; apply refused")
        refuse("none ran (no temp file for the log)", None)
        return 1
    with log:
        try:
            prefix, node, env = select_node(env)
            installed = ensure_install(prefix, env, log)
            seed_uv_cache(log)
            say("pre-apply", f"running the fast tier and the critical slow suites through Nx ({node};"
                f" {installed}); a suite whose inputs are unchanged replays from Nx's cache, and the"
                " other slow suites run after the apply...")
            rc = run_nx(prefix, env, [PRE_EXCLUDE], log, "pre")
        except Refused as e:
            log.write(f"apply-suites: refused: {e}\n")
            log.flush()
            logpath = keep_report(logpath)
            say("pre-apply", f"{e}.\n  Apply ABORTED, nothing was deployed. Setup output: {logpath}")
            refuse(f"none ran ({e})", logpath)
            return 1
    lines = read_log(logpath)
    if rc == 0:
        say("pre-apply", with_slowest(nx_summary(lines), env, "pre"))
        logpath.unlink()
        return 0
    failed = failures(lines)
    logpath = keep_report(logpath)
    print("", file=sys.stderr)
    say("pre-apply", "a suite failed -- apply ABORTED, nothing was deployed:")
    misses = cache_misses(lines, failed)
    for project in failed:
        print(f"  FAIL   {suite_file(project)}", file=sys.stderr)
        if project in misses:
            print(f"         {misses[project]}", file=sys.stderr)
    if not failed:
        for ln in lines[-15:]:
            print("  " + ln, file=sys.stderr)
    print(f"\n  why, in full: {logpath}", file=sys.stderr)
    for project in failed:
        print(f"  re-run one:   {rerun_hint(project)}", file=sys.stderr)
    refuse("suites failed: " + (", ".join(suite_file(p) for p in failed) or "none named, see the report"),
           logpath, pre_counts(env))
    return 1


# --- check: the commit gate and publish-check -------------------------------------------------------

def staged_paths():
    """The paths the commit changes, from the CALLER's environment (git's variables intact, so a
    partial commit's temporary index is the one read): both sides of a rename and deletions included.
    [] when nothing is staged; None when git cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(SRC), "diff", "--cached", "--name-only", "--no-renames", "-z"],
                              env=dict(os.environ), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True, errors="replace")
    except OSError:
        return None
    if done.returncode != 0:
        return None
    return [p for p in done.stdout.split("\0") if p]


SUITE_PROJECT = re.compile(r"^suite-[A-Za-z0-9_.-]+$")


def mapped_projects(prefix: list, env: dict, paths: list):
    """The projects the map assigns to `paths`, as the plugin names them, or None when it cannot say
    (a node error, a refused map, output that is not a list of project names)."""
    cmd = prefix + ["node", str(SRC / "tools" / "nx" / "suites.js"), "--suites-for"] + paths
    try:
        done = subprocess.run(cmd, env=env, cwd=str(SRC), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                              errors="replace")
    except OSError:
        return None
    if done.returncode != 0:
        return None
    names = done.stdout.split("\n")
    if names and names[-1] == "":
        names.pop()
    if not all(SUITE_PROJECT.match(n) for n in names):
        return None
    return names


OWN_SUITE_FILE = re.compile(r"^tests/test-([A-Za-z0-9_.-]+)\.(?:sh|py)$")


def own_suites(paths: list) -> list:
    """The projects whose own suite file is among `paths` (`tests/test-x.py` is `suite-x`, as the
    plugin names it). A commit that changes a slow suite's own file runs that suite: the fast tier
    alone would pass the commit with the changed tests never run."""
    return [m.expand(r"suite-\1") for m in map(OWN_SUITE_FILE.match, paths) if m]


def check(both_tiers: bool = False) -> int:
    """The commit gate: the fast-tier suites the staged files map to (the whole fast tier with
    nothing staged), each replayed from Nx's cache when its inputs did not change. `both_tiers`
    (`check --all`) runs every suite, as publish-check does: after `land` the slow ones replay from
    the cache, so it costs nothing there."""
    staged = None if both_tiers else staged_paths()   # BEFORE hook_env() strips GIT_INDEX_FILE
    env = hook_env()
    mapped = None
    missing = missing_tools(env)
    if missing:
        say("suites", "not installed: " + " ".join(missing) + ", which the suites need; refused."
            " Install them (the Brewfile, or the distribution packages).")
        return 1
    try:
        log, logpath = open_log("suites")
    except OSError:
        say("suites", "no temp file for the log; refused")
        return 1
    with log:
        try:
            prefix, node, env = select_node(env)
            require_install(prefix)
            which = "every suite" if both_tiers else "the fast tier"
            extra = [] if both_tiers else [SLOW_EXCLUDE]
            if staged is None and not both_tiers:
                say("suites", "git could not list the staged files; running the whole fast tier")
            elif staged:
                mapped = mapped_projects(prefix, env, staged)
                if mapped is None:
                    say("suites", "the map could not name the suites for the staged files;"
                        " running the whole fast tier")
                elif not mapped:
                    say("suites", f"the commit's {len(staged)} file(s) map to no suite; nothing to run")
                    log.close()
                    logpath.unlink()
                    return 0
                else:
                    which = f"the {len(mapped)} suite(s) the commit's files map to"
                    extra = ["--projects=" + ",".join(mapped), SLOW_EXCLUDE]
                    own = own_suites(staged)
                    if own:
                        declared = slow_projects(prefix, env)
                        if declared is None:
                            say("suites", "could not tell which suites are slow; a slow suite whose own"
                                " file the commit changes is left to `land`")
                        else:
                            ran = sorted(p for p in own if p in declared)
                            if ran:
                                fast = [p for p in mapped if p not in declared]
                                extra = ["--projects=" + ",".join(fast + ran)]
                                say("suites", "also running the slow suite(s) whose own file the commit"
                                    " changes: " + ", ".join(suite_file(p) for p in ran))
            say("suites", f"running {which} through Nx ({node}); a suite whose inputs are"
                " unchanged replays from Nx's cache, and output shows only if one fails...")
            rc = run_nx(prefix, env, extra, log, "check")
            slow = None if both_tiers or rc != 0 else slow_projects(prefix, env)
        except Refused as e:
            say("suites", f"{e}.")
            log.close()
            logpath.unlink()
            return 1
    lines = read_log(logpath)
    if rc == 0:
        text = with_slowest(nx_summary(lines), env, "check")
        if not both_tiers:
            if mapped:
                text += f"; the commit's files mapped to {len(mapped)} suite(s)"
            text += ("; " + (f"{len(slow)} slow suite(s) left to `land`" if slow is not None
                             else "the slow suites left to `land` could not be counted"))
        say("suites", text)
        logpath.unlink()
        return 0
    failed = failures(lines)
    blocks = task_blocks(lines)
    print("", file=sys.stderr)
    say("suites", "a suite failed:")
    misses = cache_misses(lines, failed)
    for project in failed:
        print(f"  FAIL   {suite_file(project)}", file=sys.stderr)
        for ln in excerpt(blocks.get(project, [])):
            print("         | " + ln, file=sys.stderr)
        if project in misses:
            print(f"         {misses[project]}", file=sys.stderr)
    if not failed:
        for ln in lines[-15:]:
            print("  " + ln, file=sys.stderr)
    print(f"\n  why, in full: {logpath}", file=sys.stderr)
    for project in failed:
        print(f"  re-run one:   {rerun_hint(project)}", file=sys.stderr)
    return 1


# --- land: the landing gate --------------------------------------------------------------------------

AUDIT = SRC / "private_dot_local" / "bin" / "executable_verify-task-io"


def run_suites(prefix: list, env: dict, who: str, cached: bool, mutants: bool,
               profile: str = "") -> int:
    """`nx run-many -t test` over every suite, Nx's output shown as it goes and kept, so a cache miss
    can be named after it. `cached` False adds --skip-nx-cache (no suite replayed); `mutants` sets
    RUN_MUTANTS=1 (the suites that ship mutant tests run them), else it is removed, so the run
    is the same whatever the caller's environment held. `profile` names the mode whose Nx profile the
    run writes (deleted first, so a run that writes none reports none). Returns Nx's exit status."""
    run_env = nx_env(env)
    if profile:
        if not run_env.get("NX_PROFILE"):   # a profile path the caller set is kept, as run_nx keeps it
            run_env["NX_PROFILE"] = f"{PROFILE_DIR}/profile-{profile}.json"
        profile_file(run_env, profile).unlink(missing_ok=True)
    if mutants:
        run_env["RUN_MUTANTS"] = "1"
    else:
        run_env.pop("RUN_MUTANTS", None)
    nx = SRC / "node_modules" / ".bin" / "nx"
    cmd = prefix + [str(nx), "run-many", "-t", TARGET] + ([] if cached else ["--skip-nx-cache"]) \
        + ["--outputStyle=static"]
    proc = subprocess.Popen(cmd, env=run_env, cwd=str(SRC), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                            errors="replace")
    lines = []
    for ln in proc.stdout:
        sys.stdout.write(ln)
        sys.stdout.flush()
        lines.append(ANSI.sub("", ln).rstrip())
    rc = proc.wait()
    if rc != 0:
        for hint in cache_misses(lines, failures(lines)).values():
            say(who, hint)
    return rc


MACOS_JOB_VAR = "DOTFILES_LAND_MACOS_JOB"
RUN_ID = re.compile(r"^run-id:\s*(\S+)\s*$")
SUITE_SESSION_VAR = "DOTFILES_SUITE_SESSION"


def macos_job(env: dict) -> int:
    """`land`'s step before the suites: the command the machine names in DOTFILES_LAND_MACOS_JOB,
    run with the head commit as its last argument, its output shown as it goes. It must print a `run-id: <id>`
    line; the id is repeated in the verdict so the landing's record can name the run. Returns 0 when
    no job is named or the job passed and named its run, else 1."""
    value = env.get(MACOS_JOB_VAR, "").strip()
    if not value:
        say("land", f"no macOS job named ({MACOS_JOB_VAR} unset); this machine's suites only.")
        return 0
    head = git_out(env, "rev-parse", "HEAD")
    if not head:
        say("land", "cannot read the head commit, so the macOS job cannot be started.")
        return 1
    cmd = shlex.split(value) + [head]
    say("land", f"the macOS job before the suites: {value} {head[:12]}")
    job_env = {k: v for k, v in env.items() if k != MACOS_JOB_VAR}
    try:
        proc = subprocess.Popen(cmd, env=job_env, cwd=str(SRC), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, errors="replace")
    except OSError as e:
        say("land", f"the macOS job cannot run ({cmd[0]}: {e.strerror}).")
        return 1
    run_id = ""
    for ln in proc.stdout:
        sys.stdout.write(ln)
        sys.stdout.flush()
        m = RUN_ID.match(ANSI.sub("", ln).strip())
        if m:
            run_id = m.group(1)
    rc = proc.wait()
    if rc != 0:
        say("land", f"the macOS job failed (exit {rc}, run {run_id or 'not named'}).")
        return 1
    if not run_id:
        say("land", "the macOS job exited 0 but printed no run id (`run-id: <id>`): a pass the"
            " landing's record cannot name is not counted.")
        return 1
    say("land", f"the macOS job passed: run {run_id}.")
    return 0


def changelog_check(env: dict) -> int:
    """`publish-check --changelog-only` on this tree; 0 when it passes or the tree has no
    publish-check."""
    tool = SRC / "setup" / "publish-check"
    if not tool.is_file():
        return 0
    sys.stdout.flush()
    if subprocess.run(["sh", str(tool), "--changelog-only"], cwd=SRC, env=env).returncode == 0:
        return 0
    say("land", "publish-check's changelog check did not pass (its lines above); no suite ran.")
    return 1


def land() -> int:
    env = hook_env()
    missing = missing_tools(env)
    if missing:
        say("land", "not installed: " + " ".join(missing) + "; refused before running anything.")
        return 1
    try:
        prefix, node, env = select_node(env)
        require_install(prefix)
    except Refused as e:
        say("land", f"{e}.")
        return 1
    if env.get(SUITE_SESSION_VAR):
        say("land", f"changelog check skipped ({SUITE_SESSION_VAR} set): the machine that lands"
            " runs it.")
    elif changelog_check(env) != 0:
        return 1
    if macos_job(env) != 0:
        return 1
    say("land", f"every suite through Nx, replaying from its cache what the commit hook already"
        f" passed, without the mutant tests ({node})")
    rc = run_suites(prefix, env, "land", cached=True, mutants=False)
    if rc != 0:
        say("land", f"the suites failed (nx exit {rc}).")
        return 1
    say("land", "passed: every suite. The uncached run, the mutant tests and the input audit run in"
        " `nightly`.")
    return 0


# verify-task-io's exit statuses, as its --help states them. An untrusted measurement (2) can come
# with gaps printed beside it, so its words do not say "no gap".
AUDIT_EXITS = {
    1: "found a gap",
    2: "could not trust its measurement (any gap it printed may still be real)",
    3: "was refused as a usage error",
    4: "cannot trace on this machine (not Linux, or no inotifywait)",
}


def run_audit(prefix: list, env: dict, targets) -> int:
    """verify-task-io over `targets` (project:target names), or over every cached target for None.
    Without RUN_MUTANTS: the mutant tests read the tool their suite already declares."""
    audit_env = nx_env(env)
    audit_env.pop("RUN_MUTANTS", None)
    cmd = prefix + ["uv", "run", "--script", str(AUDIT), "--workspace", str(SRC)]
    if targets:
        cmd += ["--"] + targets
    return subprocess.run(cmd, env=audit_env, cwd=str(SRC), stdin=subprocess.DEVNULL).returncode


# --- nightly: the full proof, off the landing path ---------------------------------------------------

def nightly_dir() -> Path:
    return state_dir() / "nightly-audit"


def remove_cache_clone() -> None:
    """Removes the clone `nightly` used to keep under the cache. A session can write the cache, so a
    link at either of the last two names is left alone rather than followed."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    old = Path(base) / "dotfiles" / "nightly-audit"
    if not old.parent.is_symlink() and not old.is_symlink():
        shutil.rmtree(str(old), ignore_errors=True)


def nightly_status(result: str, detail: str) -> None:
    """One line in <state dir>/nightly-audit.last: time, result, detail. Never raises."""
    try:
        sd = state_dir()
        sd.mkdir(parents=True, exist_ok=True)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        tmp = sd / f"nightly-audit.last.{os.getpid()}"
        tmp.write_text(f"{now} {result} {detail}{contention_note()}\n")
        os.replace(tmp, sd / "nightly-audit.last")
    except OSError as e:
        say("nightly", f"the status file was not written ({e})")


def traces() -> bool:
    """Whether this machine runs the input audit: verify-task-io traces with inotify, Linux only."""
    return sys.platform.startswith("linux")


def nightly_log() -> str:
    """Where the scheduled run's output is: the systemd unit's journal, or the LaunchAgent's log."""
    if sys.platform == "darwin":
        return "~/Library/Logs/dotfiles-nightly-audit.log"
    return "journalctl --user -u dotfiles-nightly-audit"


def nightly_fail(what: str) -> int:
    say("nightly", what)
    nightly_status("FAIL", what)
    alert_hook(f"dotfiles nightly audit: {what}{contention_note()}; {nightly_log()}", wait=True)
    return 1


# The note's file: `nightly` names it in its own environment and so in the clone's `audit`, which
# reads it when it writes the status line and the alert, at the end of the run.
CONTENTION_VAR = "DOTFILES_NIGHTLY_CONTENTION"


def contention_note() -> str:
    """"; <what else loaded the machine around this run>", or "" (none, or not run by `nightly`)."""
    path = os.environ.get(CONTENTION_VAR)
    if not path:
        return ""
    try:
        text = Path(path).read_text().strip()
    except OSError:
        return ""
    return f"; {text}" if text else ""


def env_seconds(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value >= 0 else default


def span(seconds: float) -> str:
    return f"{seconds:.0f}s" if seconds < 120 else f"{seconds / 60:.0f}m"


class Contention:
    """What else loaded the machine around `nightly`'s run, as the machine's nightly-busy hook names
    it: a bounded wait for an idle machine before the run, and a watch during it. What it saw is
    the note contention_note() appends to the status line and the alert, so a night run beside other
    work reads as contended rather than as the suites' own time."""

    def __init__(self, hook: Path, env: dict, note_file: Path):
        self.hook, self.env, self.note_file = hook, env, note_file
        self.poll = env_seconds("DOTFILES_NIGHTLY_BUSY_POLL", NIGHTLY_BUSY_POLL)
        self.timeout = env_seconds("DOTFILES_NIGHTLY_BUSY_TIMEOUT", NIGHTLY_BUSY_TIMEOUT)
        self.waited = 0.0
        self.beside = []
        self.problem = ""
        self.stopping = threading.Event()
        self.thread = None

    def ask(self) -> list:
        """What the hook names as loading the machine; [] when it answers idle or cannot tell (the
        first reason it could not is kept, and said)."""
        why = ""
        try:
            out = subprocess.run([str(self.hook)], env=self.env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 universal_newlines=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            why = f"no answer in {span(self.timeout)}"
        except OSError as e:
            why = f"it did not start ({e})"
        else:
            items = [line.strip() for line in out.stdout.splitlines() if line.strip()]
            if out.returncode == 1:
                return []
            if out.returncode == 0 and items:
                return items
            why = f"exit {out.returncode}" + (", naming nothing" if out.returncode == 0 else "")
        if not self.problem:
            self.problem = f"the busy check could not tell ({why})"
            say("nightly", f"{self.problem}: {self.hook}")
            self.write()
        return []

    def note(self) -> str:
        parts = []
        if self.waited:
            parts.append(f"waited {span(self.waited)} for an idle machine")
        if self.beside:
            parts.append("ran beside: " + ", ".join(self.beside))
        if self.problem:
            parts.append(self.problem)
        return "; ".join(parts)

    def write(self) -> None:
        try:
            tmp = self.note_file.with_name(f"{self.note_file.name}.{os.getpid()}")
            tmp.write_text(self.note() + "\n")
            os.replace(tmp, self.note_file)
        except OSError as e:
            say("nightly", f"the contention note was not written ({e})")

    def add(self, items: list) -> None:
        new = [i for i in items if i not in self.beside]
        if new:
            self.beside.extend(new)
            self.write()

    def wait(self, bound: float) -> None:
        """Ask until the hook answers idle or `bound` seconds pass; then the run starts either way."""
        start = time.monotonic()
        items = self.ask()
        if not items:
            return
        say("nightly", f"the machine is busy ({', '.join(items)}); waiting up to {span(bound)} for it"
            " to be idle")
        while items:
            left = bound - (time.monotonic() - start)
            if left <= 0:
                self.waited = time.monotonic() - start
                say("nightly", f"still busy after {span(self.waited)} ({', '.join(items)}); running"
                    " anyway")
                self.add(items)
                self.write()
                return
            time.sleep(min(self.poll, left))
            items = self.ask()
        self.waited = time.monotonic() - start
        if self.problem:
            say("nightly", f"starting after {span(self.waited)}, not knowing whether the machine is idle")
            self.write()
            return
        self.waited = time.monotonic() - start
        say("nightly", f"idle after {span(self.waited)}; starting")
        self.write()

    def watch(self) -> None:
        """Ask every poll until end(), adding what the hook names."""
        def loop() -> None:
            while not self.stopping.wait(self.poll):
                self.add(self.ask())
        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()

    def end(self) -> None:
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(timeout=self.timeout + 5)
        if self.beside:
            say("nightly", "ran beside: " + ", ".join(self.beside))


NIGHTLY_SOURCE_VAR = "DOTFILES_NIGHTLY_SOURCE"   # the checkout `nightly` clones, named by the unit that starts it


def nightly() -> int:
    """Clone the integration branch into a fresh scratch directory and run `audit` there, from that
    clone's own copy of this script: what is audited is the branch as landed, untouched by any
    session, worktree or apply. The timer starts an INSTALLED copy of this script, which sits outside
    any checkout, so the checkout is named by NIGHTLY_SOURCE_VAR; started from a checkout, that is SRC."""
    source = Path(os.environ.get(NIGHTLY_SOURCE_VAR) or SRC)
    hook = config_dir() / "nightly-busy"
    contention = None
    if hook.is_file() and os.access(hook, os.X_OK):
        note_file = state_dir() / "nightly-audit.contention"
        try:
            note_file.parent.mkdir(parents=True, exist_ok=True)
            note_file.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            say("nightly", f"the contention note cannot be kept ({e})")
        os.environ[CONTENTION_VAR] = str(note_file)
        contention = Contention(hook, hook_env(), note_file)
        contention.wait(env_seconds("DOTFILES_NIGHTLY_BUSY_WAIT", NIGHTLY_BUSY_WAIT))
    env = hook_env()
    branch = git_out(env, "config", "land.branch", root=source) or "main"
    remove_cache_clone()
    scratch = nightly_dir()
    shutil.rmtree(str(scratch), ignore_errors=True)
    try:
        scratch.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return nightly_fail(f"no scratch directory ({e})")
    # No hooks: a global core.hooksPath would otherwise run its post-checkout hook in the clone.
    rc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "clone", "--quiet", "--branch",
                         branch, "--single-branch", str(source), str(scratch)],
                        env=env, stdin=subprocess.DEVNULL).returncode
    if rc != 0:
        return nightly_fail(f"git clone of {branch} from {source} failed (exit {rc})")
    if contention is not None:
        contention.watch()
    env.pop(NIGHTLY_SOURCE_VAR, None)   # the clone's `audit` works on the clone, never on the source
    try:
        return subprocess.run([sys.executable, str(scratch / "tests" / "apply-suites.py"), "audit"],
                              env=env, cwd=str(scratch), stdin=subprocess.DEVNULL).returncode
    finally:
        if contention is not None:
            contention.end()


def declaration_findings(prefix: list, env: dict, mode: str):
    """Hold tests/coverage.map's `slow` lines against the uncached run's profile: (failures, notes).
    A suite NOT declared slow that took over SLOW_SECONDS fails; a suite declared slow that took
    under it is a note only (the declaration may be right on another machine). No profile, or a
    slow list Nx cannot give, is a failure: a missing measurement proves nothing."""
    tasks = profile_tasks(env, mode)
    slow = slow_projects(prefix, env)
    if tasks is None or slow is None:
        return ["the slow-suite declaration could not be checked (no readable profile or slow list)"], []
    took = {}
    for e in tasks:
        try:
            took[str(e["name"]).split(":")[0]] = float(e["dur"]) / 1e6
        except (KeyError, ValueError, TypeError):
            continue
    failures_ = [f"{name} took {secs:.0f}s uncached, over {SLOW_SECONDS}s: declare it slow in"
                 " tests/coverage.map" for name, secs in sorted(took.items(), key=lambda kv: -kv[1])
                 if secs > SLOW_SECONDS and name not in slow]
    notes = [f"{name} is declared slow but took {took[name]:.0f}s uncached, under {SLOW_SECONDS}s"
             for name in slow if name in took and took[name] <= SLOW_SECONDS]
    return failures_, notes


def audit() -> int:
    """Every suite uncached with the mutant tests, then verify-task-io over every cached suite, in
    this tree, installing what Nx needs first. Both steps run whatever the first one found; every
    outcome but a pass alerts. Run by `nightly` in its clone. Off Linux the second step is skipped,
    saying so, and the pass records the skip."""
    env = hook_env()
    head = git_out(env, "rev-parse", "--short", "HEAD") or "unknown"
    missing = missing_tools(env)
    if traces() and shutil.which("inotifywait", path=env.get("PATH", "")) is None:
        missing.append("inotifywait (inotify-tools)")
    if missing:
        return nightly_fail("not installed: " + " ".join(missing) + "; the audit did not run")
    try:
        prefix, node, env = select_node(env)
        installed = ensure_install(prefix, env, sys.stderr)
    except Refused as e:
        return nightly_fail(f"{e}; the audit did not run")
    seed_uv_cache(sys.stderr)
    failed = []
    say("nightly", f"every suite uncached, with the mutant tests, at {head} ({node}; {installed})")
    rc = run_suites(prefix, env, "nightly", cached=False, mutants=True, profile="nightly")
    if rc != 0:
        failed.append(f"the suites failed uncached with the mutant tests (nx exit {rc})")
    bad, notes = declaration_findings(prefix, env, "nightly")
    slow_check, config = machine_slow_check()
    if not slow_check and bad:
        # The measurement is still reported; only the failure is this machine's to switch off.
        notes = [f"{b} (not held here: {SLOW_CHECK_KEY} = false in {config})" for b in bad] + notes
        bad = []
    for note in notes:
        say("nightly", note)
    failed.extend(bad)
    if traces():
        say("nightly", f"verify-task-io over every suite at {head}")
        rc = run_audit(prefix, env, None)
        if rc != 0:
            failed.append(f"verify-task-io {AUDIT_EXITS.get(rc, 'failed')} (exit {rc}; its header"
                          " names each finding)")
    else:
        say("nightly", "verify-task-io skipped: it traces with inotify, Linux only")
    if failed:
        return nightly_fail(f"{'; '.join(failed)} at {head}")
    if traces():
        say("nightly", f"passed: every suite, uncached with the mutant tests, and every suite's inputs"
            f" declared, at {head}.")
        nightly_status("pass", head)
    else:
        say("nightly", f"passed: every suite, uncached with the mutant tests, at {head}; the input"
            " audit is Linux only.")
        nightly_status("pass", f"{head} verify-task-io skipped (Linux only)")
    return 0


# --- post ------------------------------------------------------------------------------------------

def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "dotfiles"


def git_out(env: dict, *args: str, root: Path | None = None) -> str | None:
    return capture(["git", "-C", str(root or SRC)] + list(args), env)


def lock_path(env: dict) -> Path:
    common = git_out(env, "rev-parse", "--git-common-dir")
    if not common:
        return state_dir() / "post-apply.lock"
    p = Path(common)
    return (p if p.is_absolute() else SRC / p) / "post-apply.lock"


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def take_lock(lock: Path) -> bool:
    """The run's lock, reclaimed once from a holder whose pid is gone; a pid not yet written is held."""
    for attempt in (1, 2):
        try:
            lock.mkdir()
        except FileExistsError:
            try:
                holder = int((lock / "pid").read_text().strip())
            except (OSError, ValueError):
                return False
            if attempt == 2 or pid_alive(holder):
                return False
            shutil.rmtree(lock, ignore_errors=True)
            continue
        except OSError:
            return False
        (lock / "pid").write_text(f"{os.getpid()}\n")
        return True
    return False


def clean_tree(env: dict) -> str:
    status = git_out(env, "status", "--porcelain")
    if status is None or status != "":
        return ""
    return git_out(env, "rev-parse", "HEAD^{tree}") or ""


POST_SKIP_KEY = "postApplySkip"   # [data] key in a machine's chezmoi config: suites post leaves out
SLOW_CHECK_KEY = "slowSuiteCheck"   # [data] key: does nightly hold the `slow` declaration as a failure


def machine_config_path() -> str:
    """The machine's chezmoi config: the one chezmoi passes its hooks (CHEZMOI_CONFIG_FILE), else the
    default path, for a run by hand or by the nightly job."""
    return os.environ.get("CHEZMOI_CONFIG_FILE") or str(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "chezmoi" / "chezmoi.toml")


def machine_data(key: str, kind: type):
    """One [data] value of this machine's own chezmoi config, and the file read: (value, path). A
    machine sets the value by editing its generated config; nothing here asks which machine or
    domain this is. A missing or unreadable config, no such key, or a value not of `kind` (list or
    bool) gives None. Without tomllib (Python before 3.11) the line is read as the generated config
    writes it: a list of strings on one line, or a bare true or false."""
    path = machine_config_path()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, path
    try:
        import tomllib
    except ImportError:
        if kind is list:
            m = re.search(r"^\s*" + key + r"\s*=\s*\[([^\]]*)\]", text, re.M)
            return (re.findall(r'"([^"]+)"', m.group(1)) if m else None), path
        m = re.search(r"^\s*" + key + r"\s*=\s*(true|false)\s*(#.*)?$", text, re.M)
        return ((m.group(1) == "true") if m else None), path
    try:
        data = tomllib.loads(text).get("data")
    except ValueError:
        return None, path
    value = data.get(key) if isinstance(data, dict) else None
    return (value if isinstance(value, kind) else None), path


def machine_post_skip() -> tuple:
    """The suite names this machine's config lists under [data] postApplySkip, and the config file
    read. No list leaves out nothing."""
    names, path = machine_data(POST_SKIP_KEY, list)
    return [n for n in names or [] if isinstance(n, str) and n], path


def machine_slow_check() -> tuple:
    """Whether nightly fails an undeclared suite over SLOW_SECONDS on this machine, and the config
    file read. On unless the machine's config sets [data] slowSuiteCheck = false: the `slow` list is
    defined by the workstation's timings, so a machine whose timings it does not describe turns the
    check off by its own value, never by a test of which machine it is."""
    on, path = machine_data(SLOW_CHECK_KEY, bool)
    return on is not False, path


def post_detach() -> int:
    ledger("deployed", pre_counts(hook_env()))
    if os.environ.get("DOTFILES_SKIP_POST_APPLY") == "1":
        say("post-apply", "SKIPPED by DOTFILES_SKIP_POST_APPLY=1; the suites do not run after this apply.")
        return 0
    missing = missing_tools(hook_env())
    if missing:
        say("post-apply", "suites SKIPPED, not installed: " + " ".join(missing)
            + ". Install them and the next apply runs the suites.")
        return 0
    say("post-apply", "running the slow suites pre-apply left (Nx tag apply:post) in the background,"
        " uncached; last result in the status file post-apply.last")
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "post", "--run"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True, cwd=str(SRC))
    return 0


def post_run() -> int:
    env = hook_env()
    sd = state_dir()
    sd.mkdir(parents=True, exist_ok=True)
    lock = lock_path(env)
    if not take_lock(lock):
        return 0

    def stop(_sig, _frame):
        raise SystemExit(1)

    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        return post_body(env, sd)
    finally:
        shutil.rmtree(lock, ignore_errors=True)


def post_body(env: dict, sd: Path) -> int:
    tree = clean_tree(env)
    head = source_head()
    ledger("post-start", "", head)
    logpath = sd / ("post-apply-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + ".log")
    with open(logpath, "w") as log:
        try:
            prefix, node, env = select_node(env)
            log.write(f"apply-suites: {node}; {ensure_install(prefix, env, log)}\n")
            seed_uv_cache(log)
            # Post runs only its own suites, usually fewer than Nx's slots: the CPUs are shared
            # among the suites it has (None, when Nx cannot list them, keeps the slots' share).
            posts = tagged_projects(prefix, env, POST_TAG)
            # The suites this machine's config leaves out (postApplySkip): excluded from the run
            # and from the count the CPUs are shared among. A name that is not a post suite here is
            # said and ignored, so a typo does not read as a suite left out.
            skip, cfgpath = machine_post_skip()
            left = []
            for name in skip:
                if posts is not None and "suite-" + name not in posts:
                    log.write(f"apply-suites: {POST_SKIP_KEY} in {cfgpath} names {name}, which is not a"
                              " post-apply suite here; nothing is left out for it\n")
                elif "suite-" + name not in left:
                    left.append("suite-" + name)
            args = ["--skip-nx-cache", POST_ONLY]
            if left:
                log.write(f"apply-suites: left out by {POST_SKIP_KEY} in {cfgpath}: "
                          + ", ".join(n[len("suite-"):] for n in left) + "\n")
                args.append("--exclude=" + ",".join(left))
            share = len(posts) - len(left) if posts else None
            rc = run_nx(prefix, env, args, log, "post", share if share else None)
            refusal = ""
        except Refused as e:
            log.write(f"apply-suites: refused: {e}\n")
            rc, refusal = 1, str(e)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    logs = sorted(sd.glob("post-apply-*.log"), reverse=True)
    for old in logs[KEEP_LOGS:]:
        old.unlink()
    result = "pass" if rc == 0 else "FAIL"
    tmp = sd / f"post-apply.last.{os.getpid()}"
    tmp.write_text(f"{now} {tree or 'dirty'} {result} {logpath}\n")
    os.replace(tmp, sd / "post-apply.last")
    if rc == 0:
        ledger("post-pass", post_detail(f"log: {logpath}", env), head)
        return 0
    lines = read_log(logpath)
    misses = cache_misses(lines, failures(lines))
    if misses:
        with open(logpath, "a") as log:
            for hint in misses.values():
                log.write(hint + "\n")
    suites = [suite_file(p) for p in failures(lines)]
    what = ", ".join(suites) or (f"none ran ({refusal})" if refusal else "unknown")
    ledger("post-FAIL", post_detail(f"suites: {what}; log: {logpath}", env), head)
    alert_hook(f"dotfiles post-apply: suites failed after the apply: {what}; log: {logpath}")
    return 1


def main(argv: list) -> int:
    if argv == ["pre"]:
        return pre()
    if argv == ["post"]:
        return post_detach()
    if argv == ["post", "--run"]:
        return post_run()
    if argv == ["check"]:
        return check()
    if argv == ["check", "--all"]:
        return check(both_tiers=True)
    if argv == ["land"]:
        return land()
    if argv == ["nightly"]:
        return nightly()
    if argv == ["audit"]:
        return audit()
    if argv[:1] == ["run"] and len(argv) > 1:
        return run_named(argv[1:])
    if argv[:1] == ["nested-data"] and len(argv) <= 2:
        return nested_data(Path(argv[1]) if len(argv) == 2 else SRC)
    print("usage: apply-suites.py pre | post [--run] | check [--all] | land | nightly | audit"
          " | run SUITE... | nested-data [ROOT]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
