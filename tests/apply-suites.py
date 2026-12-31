#!/usr/bin/env python3
"""apply-suites -- run this source tree's suites through Nx: at apply, at commit and at landing.

    python3 tests/apply-suites.py pre          before the apply, the fast tier and the critical slow
                                               suites, cached; a failure aborts it
    python3 tests/apply-suites.py post         after it: start an uncached run of the other slow
                                               suites, detached
    python3 tests/apply-suites.py post --run   that run, in the foreground
    python3 tests/apply-suites.py settings     do the live Claude settings hold what the private
                                               layer's fragment declares? Exit 1 where they don't
    python3 tests/apply-suites.py check        the fast-tier suites the staged files map to, cached:
                                               the commit gate (the whole fast tier when nothing is staged)
    python3 tests/apply-suites.py check --all  both tiers, cached: publish-check
    python3 tests/apply-suites.py land         the changelog check, then the macOS job
                                               DOTFILES_LAND_MACOS_JOB names, if any, then both tiers,
                                               cached, without the mutant tests: the landing gate
                                               (`land.gate`)
    python3 tests/apply-suites.py recheck      the changelog check, then the suites whose verdict depends
                                               on Git's history, uncached: what `land` runs at a merge
                                               whose pass was made on another commit (`land.recheck`)
    python3 tests/apply-suites.py nightly      every suite uncached with the mutant tests, then the
                                               input audit of every suite (Linux only), in a fresh
                                               clone of the commit last applied on this machine (the
                                               user timer dotfiles-nightly-audit, or the LaunchAgent
                                               local.dotfiles.nightly-audit)
    python3 tests/apply-suites.py nightly-ended
                                               the alert for a nightly run that did not report
                                               itself (the unit's ExecStopPost= runs it)
    python3 tests/apply-suites.py audit        those two runs in this tree; what `nightly` runs in its clone
    python3 tests/apply-suites.py claim COMMAND...
                                               COMMAND inside the claim a full `check` takes (THE
                                               CLAIM ON THE CORES, below): the commit hook's order where
                                               shares are enforced
    python3 tests/apply-suites.py run SUITE... the named suites, uncached, their whole output here: the
                                               way to run one by hand (`test-x.sh`, `suite-x` or `x`).
                                               A name that is no suite's: nothing runs, exit 2
    python3 tests/apply-suites.py nested-data [ROOT]
                                               the chezmoi data files below the root `pre` refuses,
                                               one per line, under ROOT (default: this source tree); exit 1
                                               when there is one, 0 when none, 2 when there is none
                                               and it cannot answer. Tests nothing. dotfiles-apply
                                               runs it on each machine before an apply. It prints no
                                               step and no command for any finding.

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
changelog check refuses. Set the recheck beside the gate:
`git config land.recheck 'python3 tests/apply-suites.py recheck'`. A pass is kept by tree, so it
outlives a reworded commit; `land` then runs `recheck` before it merges. It runs the changelog
check as `land` does (it judges each commit), then the suites Nx tags
`judges:history` (those tools/nx/suites.js marks `byHistory`), and fails when Nx names none. A machine whose private layer supplies a macOS job names it in the same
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
refusing it. Every suite of the commit last applied still runs uncached every night (`nightly`).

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

THE CLAIM ON THE CORES. Where `fleet-slot` is on PATH, `check`, `run` and `land` hold one of its
shares around their Nx call, so `fleet-slot status` lists what is using the machine: the job
`dotfiles suites: <kind of run>`, its cores the slots the run has (NX_PARALLEL, or the suites it
names where fewer) times DOTFILES_SUITE_WORKERS, at most the CPU count. It is `share --hold`: Nx
runs as this script's own child, as without a claim, and the claim ends when its pipe closes.
In the tool's `enforce` mode the run queues: the runner passes no limit of its own, prints for whom
it waits, and after the tool's limit stops with the tool's line, having run no suite. In `record`
mode, and whenever the claim fails for any other reason, the suites run without one and one line
says so; an admission not had within CLAIM_WAIT seconds is given up before Nx starts. Inside another
claim (FLEET_SLOT_SHARE set) the parent's covers the run. `pre`, `post` and `nightly` claim nothing.
The suites themselves get an empty FLEET_SLOT_SHARE (tools/nx/suites.js). The commit hook
(install-test-gate) reads the `fleet-slot:` line above SHARE_VAR. Where it finds that line and the
tool enforces, it runs git-staged-run and the check inside `claim`, so a queued or refused commit has
not yet set any unstaged edit aside. `claim` marks its command as inside a claim even when it got
none, so the check never starts a second wait with the edits gone.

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
socket as much as the daemon does. NX_SKIP_NATIVE_FILE_CACHE=true, so Nx loads its compiled file
from the checkout and leaves no copy in /tmp/.nx. NX_TUI=false and --outputStyle=static, so the log
is plain lines, each task's output printed whole when it ends. NX_PARALLEL, unless the caller set it, is the CPU
count up to 8. DOTFILES_SUITE_WORKERS, unless the caller set it, is the pytest-xdist workers a suite
that runs its own may start: twice a slot's share of the CPUs (cpus / NX_PARALLEL), 2 to 8, so the
suites share one CPU budget with Nx (suite_workers). Post, which runs only the `apply:post` suites,
asks Nx how many those are and divides by that count where it is smaller than NX_PARALLEL. NX_PROFILE, unless the caller set it, is .nx/profile-<mode>.json (`pre`, `check` or
`post`; .nx/ is gitignored), removed before the run, so each mode's latest run leaves what every
suite took on disk. A passing run deletes its log, so without the profile nothing would. Each run's
profile, pass or fail, is also copied to
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nx-profiles/profile-<mode>-<utc time>.json, the
newest 30 of each mode kept, so a suite's time can be followed across applies.
Nx's environment is not a suite's: each suite starts in the small one tests/small_env.py builds
(tools/nx/suites.js), and so does the pre-apply's pinning test.

CPU SECONDS PER SUITE. Each run sets SUITE_CPU_DIR (unless the caller set it) to a new directory
under $TMPDIR, where each suite's wrapper writes its wall seconds and the user and system CPU seconds
of the suite and the processes it waited for (tools/nx/suites.js, "CPU SECONDS PER SUITE"). The run
then writes them into its log, beside Nx's output, one line per suite that ran, longest first, with
the system share of its CPU, and saves them as cpu-<mode>-<utc time>.json beside the kept profiles
(the newest 30 of each mode). A suite replayed from the cache did not run and is not listed. A
system share well above a machine's usual is the mark of a cost per process launch.

THE LEDGER. Every step below also appends a line to the machine's apply ledger,
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/apply.log, through the SOURCE copy of the
apply-status tool (home/private_dot_local/bin/executable_apply-status, run with this Python: the first
apply that ships the tool has no installed copy), so a session that cannot watch the terminal can
read what happened. The tool owns the line format and the event names. The lines are written with
the tool's --hook flag, which reads chezmoi's own CHEZMOI and CHEZMOI_ARGS: a dry run
(`chezmoi apply -n`, `--dry-run`) is recorded as `dry-run`, and a hook script run by hand (no
CHEZMOI) as `by-hand`, each with the real event in its detail, and `apply-status` ignores both.
`post --run` records the head from BEFORE its run, not after. `pre` writes `start` first,
before any skip check, then `skipped` (with the reason) on each skip path, or `refused` (naming the
failing suites and the report) when it aborts the apply, or `checked` (with the `pre:` counts below)
when its suites pass, which ends the checks: what follows is chezmoi's write, and `apply-status`
shows the two parts apart while its limit covers both. `post` writes `deployed` before it
detaches, also on its skip paths, since the apply did deploy; `post --run` writes `post-start` as it begins (before any suite, so `apply-status` can tell a run
that is still going from one that died), then `post-pass` or
`post-FAIL` (naming the failing suites and the log) when its run ends. A ledger failure of any kind
is ignored here: it never changes a hook's exit code.

TIME BUDGETS. Two details let `apply-status` hold each apply to its time budgets (a warm pre, a
cold pre, a post, one suite). `checked`, `deployed`, and a `refused` whose suites ran, end with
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
`<n> slow suite(s) left to `land``, or says the count could not be read (the pass stands). Where
test-scratch-apply.py passed with its real apply left out, `check` prints its SKIP lines after that
line, and publish-check shows them.

LAND TRUSTS THE CACHE. `land` runs `nx run-many -t test`: both tiers, each suite replayed
from Nx's cache when its inputs did not change, without RUN_MUTANTS. A tree whose commit hook
already passed replays in seconds; a suite whose inputs changed since runs. It stops at Nx's first
failure and passes through Nx's output as it goes. It does not run the uncached run, the mutant
tests (test-image-bump.py and test-fleet-canonicals-requests.py deselect them unless
RUN_MUTANTS=1) or the input audit (verify-task-io): those moved to `nightly`, so a fault only they
would show (a suite that reads a file it does not declare and replays a stale pass, a weakened
mutant test) surfaces in the nightly alert after its apply instead of at the landing. `land` runs on any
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

NIGHTLY: THE FULL PROOF, OFF THE LANDING PATH. `nightly` deletes and re-makes
${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nightly-audit, a clone of this checkout at the commit
that was last applied on this machine. The run has no sandbox, so it takes no code that has not run
here already: what landed since waits for its apply, and after a later apply that broke off the run still
takes the commit of the last whole one. `apply-status applied` gives the commit, from the
ledger's last `deployed` line of the base from this checkout, by its full id, which the ledger keeps
only for an apply whose files on disk were that commit's (the tool's header, THE FULL ID). A `targeted`,
`dry-run` or `by-hand` line never counts, and no branch, which a push can move, picks the commit. With
no such line, one that is `-dirty` or `unknown`, one with no full id, or a commit that the checkout does
not hold, the run fails and alerts with that reason, tests nothing, and never takes the integration
branch instead. The result lines and every alert about a tested commit name it by its first 12 digits,
with how many commits the integration branch is ahead of it, and nightly-audit.last ends with its full id.
The clone holds that commit and its ancestors, nothing else. It is an empty repository and a fetch of
the id. The fetch asks a second one, <clone>.lender, which only borrows the checkout's objects
(nightly_lender) and is removed as soon as the clone is made. So nothing else that a session can write in
the checkout's .git has a say: not its config, a graft, a replace ref or a commit-graph. A checkout with a shallow
history ends the run, since the commit's ancestors are not there. git hashes each object that arrives,
so one that does not match its name ends the run too. None of these commands reads the global or system
git configuration, so no hook or filter one of them names runs, and core.hooksPath keeps hook
files from running. The run ends with that reason where git is older than 2.45, since an older git can
ignore one of two guards without a word: GIT_CONFIG_GLOBAL, which 2.32 added, and GIT_NO_LAZY_FETCH, which
2.45.0 added. Some later maintenance releases of older versions know the second one too (2.44.1 does), and
are refused with the rest. The other options are older, by the manual of each release: `init
--object-format` is in 2.27's, `init --initial-branch` came with 2.28 and `rev-parse --path-format` with
2.31.
The fetch copies objects as from a remote (what `clone --no-local` does): the clone
shares no object file with the checkout, so nothing written in it can corrupt the checkout's history,
and it holds no unlanded commit. It runs that clone's code outside
every sandbox, so the clone is not under ~/.cache, which sessions write; the base grants no session
the state folder, and `sandbox-grants check` reports
a grant over the clone. A clone still at its old place, ~/.cache/dotfiles/nightly-audit, is removed
first. It then runs that clone's own copy of this script as `audit`: install what package-lock.json
names (`npm ci`), seed uv's cache, then two steps, both run even when the first fails:
  1. every suite uncached (`nx run-many -t test --skip-nx-cache`) with RUN_MUTANTS=1, so the suites
     that ship mutant tests run them;
  2. verify-task-io (this tree's copy, home/private_dot_local/bin/executable_verify-task-io) over every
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
What it tests is the commit as applied, which no session, worktree or landing touches. It blocks nothing.
WHAT STARTS IT. The timer and the LaunchAgent start an INSTALLED copy of this script,
~/.local/libexec/dotfiles/apply-suites.py, which `chezmoi apply` writes from this file
(home/private_dot_local/libexec/dotfiles/executable_apply-suites.py.tmpl) and which sits outside the
checkout, where a session writes freely. The unit names the checkout to clone in
DOTFILES_NIGHTLY_SOURCE (the chezmoi source directory); `nightly` clones the commit last applied from it
and runs the CLONE's `audit`, so the suites and the audit run as applied. The installed copy reads the
ledger through the installed apply-status. Started from a checkout with the
variable unset, the checkout is the source, as before.
WHAT A SESSION CAN STILL CHOOSE. The run asks the checkout through one function (ask_source), so that a
git there starts no program that a config names, and gives each question 60 s. That limit ends git alone:
a program that git had started, if a guard failed, would outlive it. A session can still
choose: the integration branch's tip and its name (land.branch, taken only as a plain branch name),
which set the count in the result and the clone's branch name; the folder that the checkout's git files
and objects are read from (.git/commondir), where a missing or a changed object ends the run; a file
among the objects that never answers, which holds the clone's fetch until the Linux unit's limit (a Mac
has none); a file of git's that never ends (a link to /dev/zero), which git reads into memory, so that it
can fill the machine's memory before the 60 s are over; and the machine's own alert and nightly-busy
hooks under ~/.config/dotfiles. The code of the
suites and the audit is the applied commit's. What that code loads from outside the clone is not: the
run uses the user's uv cache, which a sandboxed session can write, so a package planted there would
run. The ledger names the commit, so whoever can write the ledger can pick another one that the checkout
holds: no grant of the base lets a sandboxed command write it, and the base's settings deny it to the
file tools (Edit, Write). A command outside a sandbox can write it.
Every outcome but a pass (a failed suite, a gap, an untrusted measurement, a missing tool, a failed
clone or install) calls the alert
hook, waiting for it, since systemd stops a service's every process when its main one exits; the
alert names where the run's output is (the unit's journal, or the agent's log on a Mac). The result
is one line in ${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/nightly-audit.last (time, `pass` or
`FAIL`, the commit with how far the integration branch is ahead of it, or the cause).
NO SILENT END. The line reads `started` from before the run looks for its commit, and names the commit
from when it is known, until the run has a result. Beside it, nightly-audit.suites holds the suites' own
result: `none` from the run's start, then, as soon as the uncached run ends, `pass` or `FAIL` with the
time and the commit. It is the exit of that run alone, without the `slow` declaration or the input
audit. A night that tested nothing, or ended before its suites did, leaves `none`.
  The unit's ExecStopPost= runs `nightly-ended` after every end: a pass, a failure, the limit at
  TimeoutStartSec (4 h 30 min), a kill, a crash, a failed start. systemd ends the processes itself.
  nightly-audit.mark holds the unit's INVOCATION_ID and how far that run got in reporting. After a
  pass, or a failure whose alert hook exited 0 or 3, the verb does nothing. After a 3 the FAIL line
  ends by saying that no phone alert went out. Otherwise the verb sends one alert
  and writes `FAIL <cause from $SERVICE_RESULT>; no result at <commit>`; a FAIL line the run itself
  wrote stays as it is. A hook that exits with another status or takes over 5 minutes did not deliver,
  so the verb sends again, once. Without systemd's variables it alerts where it cannot tell. Its own time is
  bounded by the unit's TimeoutStopSec (6 min).
  Not covered, each leaving `started` or an unsent alert with nothing to follow: a power loss; a
  user manager that is itself ending; an installed copy that cannot run; an alert that fails in
  `nightly-ended` too; a run by hand ended by Ctrl-C or a signal. A Mac's launchd runs nothing after
  a job: a stopped or killed run there leaves `started` with no alert, and no time limit stops a
  hung one.
On Linux the user timer dotfiles-nightly-audit runs it at 03:30 on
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
Neither this nor a post failure waits for the alert hook: `alert`, a verb of this file's own, runs it
detached. After an exit of 3 that verb adds a `no-phone-alert` line to the ledger.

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
cache in `pre`, and every suite of the commit last applied on the workstation runs uncached in its
`nightly`. A machine leaves suites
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
`pre` refusal). This base knows no notification service; a private layer supplies the file. It exits
0 once the alert is out, and 3 when no phone alert went out and it tried the notice on this machine's
screen. Any other failure of it is ignored: the status file and the ledger hold the result.

Exit: `nightly` and `audit` 0 every suite passed uncached and every suite's inputs are declared; 1 anything else.
`nightly-ended` 0. `pre` 0 the suites passed, or skipped; 1 a suite failed or the suites could not be run (the
apply is aborted; the ledger and alert never change this). `post` 0 always. `post --run` 0 a pass
(or another run holds the lock), 1 a failure. `check` and `land` 0 a pass; 1 a failure, or the suites
could not be run.

Standard library only, and Python 3.9 syntax: macOS's command-line tools ship that python3, and a
hook may meet it first on PATH (tests/test-python39-syntax.sh checks this file).
"""
from __future__ import annotations

import contextlib
import errno
import importlib.util
import json
import os
import re
import select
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
# Set for the run after an apply and the nightly run, which have no sandbox: test-scratch-apply.py,
# the one suite that is handed it (tests/coverage.map), then leaves its real apply out.
NO_SANDBOX_VAR = "DOTFILES_SCRATCH_APPLY_LEFT_OUT"
NO_SANDBOX_VALUE = "runner"    # the suite takes this value in a sandbox too, and a person's in none
SCRATCH_SUITE = "test-scratch-apply.py"
KEEP_LOGS = 5
PROFILE_DIR = ".nx"   # gitignored; each mode's latest Nx profile is kept there
KEEP_PROFILES = 30   # dated copies of each mode's profile, under the state directory
SLOW_SECONDS = 60   # a suite over this on the workstation is declared `slow` in tests/coverage.map
SLOW_TAG = "tier:slow"   # the Nx tag tools/nx/suites.js gives each declared suite
SLOW_EXCLUDE = "--exclude=tag:" + SLOW_TAG   # run-many without the slow tier: the commit hook's run
HISTORY_TAG = "judges:history"   # the Nx tag of the suites whose verdict depends on Git's history
POST_TAG = "apply:post"   # the slow suites not declared critical in tests/coverage.map
PRE_EXCLUDE = "--exclude=tag:" + POST_TAG   # pre-apply: the fast tier and the critical slow suites
POST_ONLY = "--projects=tag:" + POST_TAG    # post-apply: the slow suites pre left to it
SUITE_BUDGET = 120   # seconds; a post suite longer than this is named in its ledger line
NIGHTLY_BUSY_WAIT = 3600   # seconds `nightly` waits for the busy hook to answer idle (DOTFILES_NIGHTLY_BUSY_WAIT)
NIGHTLY_BUSY_POLL = 60     # seconds between its asks, before and during the run (DOTFILES_NIGHTLY_BUSY_POLL)
NIGHTLY_BUSY_TIMEOUT = 60  # seconds one ask may take (DOTFILES_NIGHTLY_BUSY_TIMEOUT)
NO_PHONE = 3          # the alert hook's exit status when no phone alert went out
NO_PHONE_SAID = "no phone alert went out; the alert hook tried the notice on this machine's screen"
ALERT_WAIT = 300      # seconds a waited-for alert hook may take; the unit's TimeoutStopSec is above it
LEDGER_TOOL = SRC / "home" / "private_dot_local" / "bin" / "executable_apply-status"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The line below is read by the commit hook (install-test-gate).
# fleet-slot: check claims its cores
SHARE_VAR = "FLEET_SLOT_SHARE"   # the claim a run is inside, as `fleet-slot share` names it
CLAIM_JOB = "dotfiles suites: "
CLAIM_WAIT = 5        # seconds a recording holder has to admit the run, and any holder to release it
CLAIM_QUERY_WAIT = 30  # seconds `fleet-slot` has to say its limit; long, so a loaded machine still enforces
CLAIM_GRACE = 60      # seconds past the tool's limit an enforcing holder has to say it gave up
CLAIM_WAITING = "share --hold: waiting: "   # the tool's line when an enforcing claim queues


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


def alert_program() -> Path | None:
    """The machine's alert hook, or None where it is no executable file."""
    alert = config_dir() / "alert"
    return alert if alert.is_file() and os.access(alert, os.X_OK) else None


def alert_status(message: str) -> int | None:
    """Run the machine's alert hook with one message and return its exit status: 0, the alert is out;
    NO_PHONE, no phone alert went out. None when it did not start or did not end within ALERT_WAIT:
    the alert may not have gone out. 0 with no hook too: there is nothing to send again. `nightly`
    waits here because systemd stops every process a service started when its main process exits, a
    detached one included."""
    alert = alert_program()
    if alert is None:
        return 0
    try:
        return subprocess.Popen([str(alert), message], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                close_fds=True).wait(timeout=ALERT_WAIT)
    except (OSError, subprocess.TimeoutExpired):
        return None


def alert_detached(message: str, head: str = "") -> None:
    """Have `alert` run the hook in a session of its own, and do not wait: a slow notifier
    (fleet-notify's retries on a degraded link take about 90 s) must not hold up a refused apply or
    the chain behind it. No descriptors, its failure ignored. HEAD is the commit the message is about."""
    if alert_program() is None:
        return
    with contextlib.suppress(OSError):
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "alert", message, head],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)


def alert_told(message: str, head: str) -> int:
    """`alert`, the detached half of alert_detached: run the hook, and after a NO_PHONE add a line to
    the ledger. The head is read before the hook runs, which can take minutes."""
    head = head or source_head()
    if alert_status(message) == NO_PHONE:
        ledger("no-phone-alert", f"{NO_PHONE_SAID}: {message}", head)
    return 0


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
    # Nx's post-install script would otherwise copy its compiled file to /tmp/.nx.
    rc = subprocess.run(prefix + NPM_CI + ["--no-audit", "--no-fund"],
                        env=dict(env, NX_SKIP_NATIVE_FILE_CACHE="true"), cwd=str(SRC),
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
    out["NX_SKIP_NATIVE_FILE_CACHE"] = "true"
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


def claim_cores(env: dict, extra: list) -> int:
    """The cores this Nx run may use: its slots (NX_PARALLEL, or the suites `extra` names where
    there are fewer) times the workers a suite may start, at most the CPU count."""
    cpus = os.cpu_count() or 4
    try:
        slots, workers = int(env["NX_PARALLEL"]), int(env["DOTFILES_SUITE_WORKERS"])
    except (KeyError, ValueError):
        return cpus
    for arg in extra:
        if arg.startswith("--projects=") and not arg.startswith("--projects=tag:"):
            slots = min(slots, len(arg.split("=", 1)[1].split(",")))
    return max(1, min(cpus, slots * workers))


def claim_limit(tool: str, env: dict):
    """The seconds an enforcing `share` waits before it gives up, as the tool itself says; None in
    record mode, which never waits, and when the tool cannot say."""
    try:
        said = subprocess.run([tool, "share", "--hold", "--print-timeout", "--job", CLAIM_JOB], env=env,
                              cwd=str(SRC), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=CLAIM_QUERY_WAIT).stdout
        return float(said)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def written(fd: int) -> list:
    """The lines so far in a file a child is writing, leaving the offset they share where it is."""
    return [ln for ln in os.pread(fd, 65536, 0).decode(errors="replace").splitlines() if ln.strip()]


def holder_answer(holder: subprocess.Popen, err: int, seconds: float, waiting) -> str:
    """The holder's first line on standard output; "" after `seconds`, or when it ends without one.
    `waiting` is told once why it queues, from the tool's own line in `err`."""
    fd = holder.stdout.fileno()
    end = time.monotonic() + seconds
    got, told = b"", False
    while True:
        if not told:
            for line in written(err):
                if CLAIM_WAITING in line:
                    waiting(line.split(CLAIM_WAITING, 1)[1])
                    told = True
                    break
        if b"\n" in got:
            return got.split(b"\n", 1)[0].decode(errors="replace")
        left = end - time.monotonic()
        if left <= 0:
            return ""
        if select.select([fd], [], [], min(left, 0.2))[0]:
            chunk = os.read(fd, 4096)
            if not chunk:
                return ""
            got += chunk


def end_holder(holder: subprocess.Popen, seconds: float) -> None:
    """Close the holder's standard input, which releases its claim or abandons its wait for one, and
    kill a holder that has not ended `seconds` later."""
    holder.stdin.close()
    try:
        holder.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        holder.kill()
        holder.wait()
    holder.stdout.close()


@contextlib.contextmanager
def share_claim(env: dict, job: str, extra: list, who: str = "suites"):
    """Hold a `fleet-slot share --hold` claim named `job` around one Nx run, yielding the
    environment to run Nx with. With no `job` or inside another claim, that is `env` unchanged.
    Refused when an enforcing queue gives up; a claim that fails in any other way is said in one
    line, and `env` is yielded unchanged."""
    if not job or env.get(SHARE_VAR):
        yield env
        return

    def unclaimed(why: str) -> None:
        say(who, f"no claim on the machine's cores ({why}); the suites run without one")

    tool = shutil.which("fleet-slot", path=env.get("PATH", ""))
    if tool is None:
        unclaimed("fleet-slot is not on PATH")
        yield env
        return
    limit = claim_limit(tool, env)
    with tempfile.TemporaryFile() as err:
        try:
            holder = subprocess.Popen(
                [tool, "share", "--hold", "--cores", str(claim_cores(env, extra)), "--job", CLAIM_JOB + job],
                env=env, cwd=str(SRC), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
        except OSError as e:
            unclaimed(f"fleet-slot did not start: {e.strerror}")
            yield env
            return
        ticket = ""
        try:
            line = holder_answer(holder, err.fileno(), CLAIM_WAIT if limit is None else limit + CLAIM_GRACE,
                                 lambda why: say(who, "waiting for the cores: " + why))
            words = line.split()
            if len(words) == 3 and words[:2] == ["admitted", "v1"]:
                ticket = words[2]
            elif limit is not None and words[:1] == ["refused"]:
                raise Refused(f"fleet-slot: {line}. No suite ran: run the same command again")
            else:
                # Before the run: a holder left waiting would take its turn while Nx runs.
                end_holder(holder, 1)
                said = written(err.fileno())
                said = [ln for ln in said if ln.startswith("fleet-slot:")] or said
                unclaimed(said[-1] if said else line or "fleet-slot gave no answer")
            yield dict(env, **{SHARE_VAR: ticket}) if ticket else env
        finally:
            if not holder.stdout.closed:
                end_holder(holder, CLAIM_WAIT)


def claimed_run(command: list) -> int:
    """`claim COMMAND...`: run COMMAND inside the claim a full `check` takes, waiting for it first.
    COMMAND is git-staged-run, which puts the unstaged edits back before it ends, so from its start
    this process outlives a signal and never kills it."""
    child = []

    def forward(sig, _frame) -> None:
        if child:
            child[0].send_signal(sig)

    try:
        with share_claim(dict(os.environ), "check, commit hook", []) as env:
            # SIGINT reaches the command from the terminal itself.
            signal.signal(signal.SIGINT, lambda _sig, _frame: None)
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, forward)
            child.append(subprocess.Popen(command, env=dict(env, **{SHARE_VAR: env.get(SHARE_VAR) or "unclaimed"})))
            rc = child[0].wait()
    except Refused as e:
        say("suites", f"{e}.")
        return 1
    return rc if rc >= 0 else 128 - rc


def profile_file(env: dict, mode: str) -> Path:
    """Where this mode's run writes its Nx profile. Nx joins NX_PROFILE to the workspace root even
    when it is absolute, so the file is read the same way."""
    return SRC / (env.get("NX_PROFILE") or f"{PROFILE_DIR}/profile-{mode}.json").lstrip("/")


@contextlib.contextmanager
def naming_ended(log):
    """Say each suite's name on stderr as it ends, while Nx writes LOG: a long suite and a hang look the
    same in a run that says nothing. A suite replayed from the cache is not named. Nx prints a task's
    lines whole when the task ends, a pass or a failure, so the name says only that it ended."""
    fd, over = log.fileno(), threading.Event()

    def follow() -> None:
        at, rest, last = os.fstat(fd).st_size, b"", False
        while True:
            data = os.pread(fd, 1 << 20, at)    # its own offset: Nx writes at the file's
            at += len(data)
            *lines, rest = (rest + data).split(b"\n")
            for ln in lines:
                text = ANSI.sub("", ln.decode(errors="replace")).rstrip()
                m = TASK_START.match(text)
                if m and not text.endswith("]"):
                    say("pre-apply", f"ended: {suite_file(m.group(1))}")
            if not data:
                if last:
                    return
                last = over.wait(1)    # one more read after Nx has ended

    thread = threading.Thread(target=follow, daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join(10)


def run_nx(prefix: list, env: dict, extra: list, log, mode: str, width: int | None = None,
           job: str = "") -> int:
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
        with share_claim(nenv, job, extra) as claimed, \
                naming_ended(log) if mode == "pre" else contextlib.nullcontext():
            rc = subprocess.run(cmd, env=claimed, cwd=str(SRC), stdin=subprocess.DEVNULL,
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


def unknown_names(names: list) -> list:
    """The NAMES that are no suite's: tests/test-*.sh and test-*.py, as tools/nx/suites.js lists them."""
    known = {suite_project(p.name) for p in (SRC / "tests").glob("test-*") if p.suffix in (".sh", ".py")}
    return [n for n in dict.fromkeys(names) if suite_project(n) not in known]


def run_named(names: list) -> int:
    """`run SUITE...`: the named suites, uncached, through the environment every gate gives them
    (the pinned Node; mise's resolved directories in place of its shims), their whole output on
    this terminal. A name that is no suite's refuses the whole run (exit 2), since Nx would run the
    rest and pass. The way to run one suite by hand: `npx nx run` or a bare `sh tests/test-x.sh`
    takes the caller's PATH, and in a session whose PATH puts mise's shims first a suite that links
    a tool from PATH into a fixture reaches the shim, which then fails under the fixture's HOME
    ("mise ERROR sops command not found" in three suites, 2026-12-05)."""
    unknown = unknown_names(names)
    if unknown:
        for name in unknown:
            say("suites", f"no suite is named {name}.")
        say("suites", "nothing ran.")
        return 2
    env = hook_env()
    projects = ",".join(dict.fromkeys(suite_project(n) for n in names))
    try:
        prefix, node, env = select_node(env)
        require_install(prefix)
        say("suites", f"running {projects} through Nx ({node}), uncached...")
        sys.stdout.flush()
        rc = run_nx(prefix, env, ["--projects=" + projects, "--skip-nx-cache"], sys.stdout, "run",
                    job="run " + projects)
    except Refused as e:
        say("suites", f"{e}.")
        return 1
    return rc


def recheck() -> int:
    """`recheck`, what `land` runs for `land.recheck`: what `land` judges that reads history. That is
    the changelog check, then the suites tagged HISTORY_TAG, uncached. 1 when one fails, or when Nx
    cannot name them, since a pass with nothing run would let the merge through.

    The rest of `land` stays out. A few of its cached suites read fixed old commits or `origin/main`,
    and a reword of the branch changes neither, so their answer stays. The macOS job runs those suites on another system, where history reads the same."""
    env = hook_env()
    try:
        prefix, node, env = select_node(env)
        require_install(prefix)
        if not changelog_step(env, "recheck"):
            return 1
        projects = tagged_projects(prefix, env, HISTORY_TAG)
        if not projects:
            say("recheck", f"Nx names no suite tagged {HISTORY_TAG}, so nothing ran.")
            return 1
        names = ",".join(projects)
        say("recheck", f"running {names} through Nx ({node}), uncached...")
        sys.stdout.flush()
        rc = run_nx(prefix, env, ["--projects=" + names, "--skip-nx-cache"], sys.stdout, "recheck",
                    job="recheck")
    except Refused as e:
        say("recheck", f"{e}.")
        return 1
    return 1 if rc else 0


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
    alert_detached(f"dotfiles pre-apply: apply REFUSED: {what}{tail}")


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
    if not os.path.isfile(f):
        return src
    name = f.read_text(errors="replace").strip()
    try:
        target = (src / name).resolve()
    except (ValueError, RuntimeError):  # a NUL in the name, or, before Python 3.13, a loop on its path
        target = None
    if not name or target is None or not os.path.isdir(target) or not (target == src or target.is_relative_to(src)):
        raise OSError(f".chezmoiroot names {quoted(name)}, which is no folder inside {quoted(src)}")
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
# No word on what chezmoi does with one: measured on v2.74.2, it differs by kind (exit 1 for a pipe in a
# `.chezmoidata/` folder under a name with no leading dot, a hang for a pipe with a data name (`.chezmoidata.yaml`,
# below `node_modules` too), exit 0 for `.chezmoidata.txt` or a dot name in `.chezmoidata/`), and
# tests/test-nested-data-cli.py repeats each measurement.
NOT_REGULAR = "not a regular file, so the guard did not open it"
# What `nested-data` writes to stderr, and `pre` prints, whenever there is a finding. The guard works out no step:
# each version that did printed one that lost content in some shape of tree (tests/test-nested-data-cli.py keeps
# them). Another repository copies this text word for word, so it holds no quote, backtick, backslash or dollar.
NESTED_DATA_NOTE = ("Paths are relative to the source root. Chezmoi reads data by name in folders below the root. A finding is"
                    " such a file or folder, or a link that may lead to one. Nothing was changed. This check prints no command: a"
                    " session works out the step. First it checks four things. Is there a Git repository around or inside the data,"
                    " with or without a .git entry? Is the data in a worktree or a clone? Does a link lead into its folder or out"
                    " of it? Does that folder hold files that exist nowhere else? Until each of these is answered, it moves the"
                    " data aside and does not delete it.")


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


# `chezmoi cat` neither reads nor fails on data below a plain folder that `.chezmoiignore` names, but the three folders
# that refuse data, at the root, fail it all the same (measured, v2.74.2). `execute-template` reads or fails on both. The guard does
# not read `.chezmoiignore`, which can be a template and differ by machine, so it refuses either way and a line that
# says an apply reads or fails says on what condition. Another repository copies these words.
UNLESS_IGNORED = " unless .chezmoiignore names a plain folder above it"


def unless_ignored(rel: Path) -> str:
    """UNLESS_IGNORED when naming a folder above `rel`, a path below the source root, can keep it from `cat`.

    The words hold for a plain folder that stands above the outermost `.chezmoi…` folder on the path (a
    `.chezmoidata/`, `.chezmoiscripts/`, `.chezmoitemplates/` or `.chezmoiexternals/`): naming a folder inside one of
    those does not keep `cat` from the data. `.chezmoiignore` takes the folder's target name (`.cfg`, not `dot_cfg`).
    For a linked data folder the link's side counts: a plain folder above the link, not one that holds its target.
    Measured with `chezmoi cat`, v2.74.2."""
    return "" if rel.parts[0] in NOT_ALLOWED_IN else UNLESS_IGNORED


def quoted(name) -> str:
    """`name`, a file name or a path, as printed: quoted, with every character outside printable ASCII escaped. So a
    name stays on its line, none looks like another, and one that is not UTF-8 cannot end the run."""
    return ascii(str(name))


def checkout_of(src: Path, rel: Path) -> Path | None:
    """The nearest folder above `rel` that holds a `.git` entry (a linked worktree or a clone), relative to `src`,
    else None. It tests the entry, not git."""
    return next((p for p in rel.parents if p != Path(".") and os.path.lexists(src / p / ".git")), None)


# The guard asks what is at a path with this or with `os.path.islink` and its kind, never with `Path.is_symlink()`
# and its kind: on "Permission denied" those raise before Python 3.14 and answer False from it.
def lstat_or_none(path: Path, follow: bool = False) -> os.stat_result | None:
    """What is at `path` itself, or with `follow` at the end of its links, or None when nothing is. Any other error
    (no permission) is raised: it says nothing about what is there."""
    try:
        return os.stat(path) if follow else os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None


def link_path(link: Path) -> tuple:
    """(chain, passed) for the target of `link`. `chain` is each further link its text goes through, then the file
    or folder it ends at; `passed` is each folder the text goes through, one it leaves again with `..` included.
    A target that is missing is followed by its text. OSError when the path cannot be told: a loop, a folder with
    no permission, or a path below /proc, whose links differ for each process."""
    cur = Path(os.path.realpath(link.parent))
    todo = list(Path(os.readlink(link)).parts)
    chain, passed = [], []
    while todo:
        part = todo.pop(0)
        if part == "..":
            cur = cur.parent
            continue
        step = cur / part  # an absolute text's first part, "/", replaces `cur`
        if step == Path("/proc"):
            raise OSError(errno.EINVAL, "its path goes through /proc")
        info = lstat_or_none(step)
        if info is None or not stat.S_ISLNK(info.st_mode):
            passed.append(step)
            cur = step
            continue
        if len(chain) >= 40:
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))
        chain.append(step)
        todo[:0] = Path(os.readlink(step)).parts
    return chain + [cur], passed


class Finding:
    """One nested data file, folder or link: `at`, and `text`, its line up to the closing bracket. `tree` says that
    it is a folder, so that a link into it reaches it. `ends` is what one that is a link leads to: its target,
    and for a linked data folder also each file on its line (`entries`, None for any other finding)."""

    def __init__(self, at: Path, text: str, tree: bool = False, ends: tuple = (),
                 entries: list | None = None):
        self.at, self.text, self.tree, self.ends, self.entries = at, text, tree, list(ends), entries


def tree_links(root: Path) -> tuple:
    """(links, unlisted): every symlink below `root`, dot folders, `.git` and other checkouts included, with none
    followed, and (folder, error) for each folder that could not be listed."""
    links, unlisted, todo = [], [], [str(root)]
    while todo:
        here = todo.pop()
        try:
            with os.scandir(here) as it:  # an entry's kind comes with the listing: no call for each file
                for e in it:
                    if e.is_symlink():
                        links.append(Path(e.path))
                    elif e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
        except OSError as e:
            unlisted.append((Path(here), e))
    return sorted(links), sorted(unlisted, key=lambda u: u[0])


def link_lines(root: Path, src: Path, found: list, unread: list) -> list:
    """A line for each link of the checkout that is no finding itself and that reaches a finding, or that the guard
    cannot rule out. Any link counts, whatever its name or place. Empty when no link has to do with the findings.
    What cannot be read on the way is added to `unread`.

    A link reaches a finding when it ends at it or at a folder above it, goes through it, or ends at a folder that
    holds another such link. A data-named folder counts with all that is in it: so does a link that ends in it,
    passes through it or sits in it, and likewise the target of a linked finding, unless the source root is inside
    that target. A worktree or clone that holds a finding counts the same way for a link from outside it. A link
    inside it counts only by the rules above.

    The guard cannot rule out a link whose path it cannot follow, one to a folder outside the checkout (a link
    in there may lead back), and a folder it cannot list."""
    ids: dict = {}

    def not_read(path: Path, e: OSError) -> None:
        unread.append(f"{quoted(os.path.relpath(path, src))}: {e.strerror}")

    def own(path: Path) -> set:
        """The identity of the entry at `path`, not followed; empty when nothing is there."""
        info = lstat_or_none(path)
        return set() if info is None else {(info.st_dev, info.st_ino)}

    def folders(path: Path) -> set:
        """The identities of `path`, a folder, and of every folder above it."""
        if path not in ids:
            ids[path] = own(path) | (folders(path.parent) if path.parent != path else set())
        return ids[path]

    held: set = set()    # the findings and every folder above them
    whole: set = set()   # the folders that count with all that is in them
    checkouts: set = set()  # the worktrees and clones that hold a finding
    listed: set = set()  # the links that are findings
    for f in found:
        try:
            # First: a folder on the way to the finding may not be enterable, and what follows then raises.
            checkout = checkout_of(src, f.at.relative_to(src))
            if checkout is not None:
                checkouts |= own(src / checkout)
            held |= folders(f.at.parent)
            held |= own(f.at)
            if f.tree:
                whole |= own(f.at)
            if f.ends:
                listed |= own(f.at)
            for end in f.ends:
                held |= folders(end)
                if not root.is_relative_to(end):
                    whole |= own(end)
        except OSError as e:
            not_read(f.at, e)

    links, unlisted = tree_links(root)
    for folder, error in unlisted:
        not_read(folder, error)
    out, clear = {}, []
    for link in links:
        name = quoted(os.path.relpath(link, src))
        try:
            if own(link) <= listed:
                continue
            chain, passed = link_path(link)
            ends = set().union(*(own(p) for p in chain))
            through = set().union(*(folders(p) for p in (*chain, *passed)))
            above = folders(link.parent)
            if ends & held or (through | above) & whole or through & (checkouts - above):
                out[link] = f"{name} -> {quoted(chain[-1])} (a link that reaches the nested data)"
            elif os.path.isdir(chain[-1]) and not chain[-1].is_relative_to(root):
                out[link] = (f"{name} -> {quoted(chain[-1])} (a link to a folder outside the checkout: the guard cannot"
                             " tell whether it leads back to the nested data)")
            else:
                clear.append((link, name, chain[-1], ends))
        except OSError as e:
            not_read(link, e)
            out[link] = (f"{name} (a link: the guard cannot tell whether it reaches the nested data:"
                         f" {e.strerror})")
    # A link to a folder reads through each link in that folder.
    todo = list(out)
    while todo:
        link = todo.pop(0)
        try:
            above = own(link) | folders(link.parent)
        except OSError:
            continue  # its line says that the guard cannot tell
        for item in [c for c in clear if c[3] & above]:
            clear.remove(item)
            out[item[0]] = f"{item[1]} -> {quoted(item[2])} (a link that reaches the nested data through another link)"
            todo.append(item[0])
    return [out[k] for k in sorted(out)] + [
        f"{quoted(os.path.relpath(d, src))} (a folder the guard cannot list, so a link in it may reach the nested data)"
        for d, _ in unlisted]


def shadowing_data(root: Path) -> tuple:
    """(lines, unread). `lines` holds each file below the source root that is chezmoi data by its name
    (`.chezmoidata.<anything>`, or a file in a `.chezmoidata/` folder), as "<path> (<why>)", relative to the source
    root (`src`, or the folder a `.chezmoiroot` in it names; OSError when that names no folder inside `src`), then
    each link that reaches one. `unread` says what could not be read, so the check is complete only when it is empty.
    Every name is printed by `quoted`.

    chezmoi reads a `.chezmoidata.<format>` file and every file at any depth in a `.chezmoidata/`
    directory not only at the source root but in every directory it walks below it, and a file read later
    replaces an earlier one's lists. `.chezmoiignore` does not keep `chezmoi execute-template` from it. It does keep
    `chezmoi cat` from a plain folder that it names, though not from the three folders that refuse data (measured
    on v2.74.2 with those two commands; `apply` was not measured). The guard refuses either way (UNLESS_IGNORED).
    A finding is by name: some are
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
    data. Every nested data file an apply reads is reported, one that matches the root's file at the
    same relative path byte for byte included: such a twin was measured to change an apply's result
    (the root's `.chezmoidata.yaml` against its `.chezmoidata/` folder, and two files inside the
    root's `.chezmoidata/`), so the root's own copy gives no reason to pass it. The reason in each line says whether
    the root has the file, has it with other bytes, or has it with the same bytes; for the same bytes
    it adds what an apply does with that kind of file (chezmoi_reading): "of a kind an apply reads",
    "an apply ignores it", or that chezmoi fails on it, with its words; where `.chezmoiignore` naming a plain folder
    changes the first or the last, the line says so (unless_ignored).
    `node_modules` is read as source like any other plain folder (measured: an apply reads data under
    `node_modules/`, `sub/node_modules/` and `node_modules/pkg/`, in both forms), and is walked at any
    depth, and there only a `.chezmoidata.<format>` file or a file in
    a `.chezmoidata/` folder is read; every other file under it is ignored. A dot folder in it is
    skipped as elsewhere. The walk begins at the folder a `.chezmoiroot` names (the checkout's own
    data is that folder's), so a root named for a dot folder is still checked.

    No line holds a step or a command, and none says what a folder holds or whether it is a repository, a worktree
    or a clone: NESTED_DATA_NOTE says what the session that works out the step checks. When there is a finding, each
    link of the checkout that reaches one is listed after the findings (link_lines), as is one the guard cannot rule
    out: a path it cannot follow, a link to a folder outside the checkout, a folder it cannot list. The walk for
    links covers every folder of the checkout, and is made only when there is a finding.
    Not seen: a link from outside the checkout into it, a path written in a file (an `include`, or the text of a
    `symlink_` source file), and what a program does with a path it builds itself.

    A `.chezmoidata` below the root that is a symlink to a folder is followed, and its files are listed on one
    line that names the link, not a path through it: `sub/.chezmoidata -> <target> (a link to a folder) holds:
    <file> (<why>); ...`. No line names a path through the link, and an error below one names the link too, with
    the path of what was not read in the folder, because removing a path through the link deletes the target's file.
    A file that is a symlink is listed as `<path> -> <target> (a link to a file: ...)`. Every followed
    `.chezmoidata` link with a target in the tree has its line, even when the walk below it finds no file (a
    folder named `.chezmoidata.yaml` in the target still makes chezmoi fail).
    A file is looked at with `os.stat` before a byte of it is read: one that is not a regular file (a named
    pipe, which blocks a reader, a socket, a device, or a link to one) is listed as NOT_REGULAR and never
    opened; the line says nothing of chezmoi, whose answer to a pipe differs by kind (NOT_REGULAR). Measured on
    v2.74.2 with `chezmoi cat`: the data under a linked folder is read and replaces the root's. A
    symlink to a file inside a `.chezmoidata/` folder is read too, and so is a
    `.chezmoidata.<format>` name that links to a file. A symlinked subfolder inside a real
    `.chezmoidata/` folder is not read, and neither is a plain symlinked folder holding a
    `.chezmoidata.<format>` file or folder (`managed` lists the link, `cat` renders the root's data),
    so neither is followed. A link whose target is missing or unreadable makes chezmoi fail ("no such
    file or directory"), so it goes into `unread`, as does an unreadable data file or folder (mode 000, in a
    real or a linked `.chezmoidata/`, or below any plain folder an apply walks: chezmoi fails on each,
    measured): a dangling link or a mode-000 file inside a `.chezmoidata/` folder, with or without a copy at
    the root (the file is read before the root's copy is looked for). A folder that can be listed and not
    entered (mode 444) goes into `unread` too, whatever it holds. The walk goes on past each, so that
    it hides no finding elsewhere (nested_data names the exceptions). A `.chezmoidata.<format>` name that is a
    folder, or links to one, is a finding that says chezmoi fails on it ("is a directory", measured). A second link to a folder already
    followed is listed too, on its own line. Every folder below a `.chezmoidata/` folder, a dot folder
    included, is walked, whether the folder is real or linked (chezmoi reads no dot folder there; refusing it
    too is the safe side)."""
    found: list = []  # of Finding
    unread: list = []
    try:
        src = chezmoi_source_root(root)
    except OSError as e:
        if e.errno is None:  # it names no folder
            raise
        src = root
        unread.append(f"{quoted('.chezmoiroot')} cannot be read ({e.strerror}), so the guard walked the checkout,"
                      " skipping the dot folders that every walk skips")
    try:
        os.stat(root / ".chezmoiroot")
    except (FileNotFoundError, NotADirectoryError) as e:
        if os.path.islink(root / ".chezmoiroot"):  # a dangling link: `src` is `root`, and chezmoi fails
            unread.append(f"{quoted('.chezmoiroot')}: {e.strerror}")
    except OSError as e:  # a loop: `src` is then `root`, and the check is not complete
        unread.append(f"{quoted('.chezmoiroot')}: {e.strerror}")

    def not_listed(e: OSError) -> None:
        unread.append(f"{quoted(os.path.relpath(e.filename, src))}: {e.strerror}")

    def not_read_below(link: Path, target: Path, at: Path, e: OSError) -> None:
        """`at`, the linked folder or a path in it, cannot be read. The line names the link, and `at` by its path in
        the folder, as `holds:` does: never a path through the link."""
        what = " that" if at == link else f", and {quoted(at.relative_to(link))} below it"
        unread.append(f"{quoted(link.relative_to(src))} -> {quoted(target)} is a link to a folder{what}"
                      f" cannot be read ({e.strerror})")

    def data_link(here: Path, via: tuple | None = None) -> bool:
        """Whether `here`, a folder the walk has listed, holds a link named `.chezmoidata`. A folder can be listed and
        not entered (mode 444). Nothing in it can then be looked at, so it goes into `unread`: by its link when it is
        below a linked folder (`via`), else by its own name."""
        try:
            info = lstat_or_none(here / ".chezmoidata")
        except OSError as e:
            if via:
                not_read_below(*via, here, e)
            else:
                unread.append(f"{quoted(here.relative_to(src))}: {e.strerror}")
            return False
        return info is not None and stat.S_ISLNK(info.st_mode)

    def gets_line(path: str) -> bool:
        """Whether the file at `path`, in a `.chezmoidata/` folder, gets a line: one that cannot be looked at, or
        is a regular file that cannot be read, goes into `unread` and gets none."""
        try:
            if stat.S_ISREG(os.stat(path).st_mode):
                Path(path).read_bytes()
        except OSError:
            return False
        return True

    def chezmoi_named_dirs(here: Path, dirnames: list) -> list:
        """The folders in `here`, a folder inside a `.chezmoidata/` folder, that chezmoi refuses by name:
        the first dot-led part below `.chezmoidata` starts with `.chezmoi` (measured on v2.74.2: it fails,
        "not allowed in .chezmoidata directory", empty or not, at any depth, real or linked; a plain dot
        folder ahead of it hides it). One that holds a file with a line (gets_line) is left to that line; any
        other, and a link to a folder, has its own."""
        parts = here.relative_to(src).parts
        if any(p.startswith(".") for p in parts[parts.index(".chezmoidata") + 1:]):
            return []
        return [d for d in sorted(dirnames) if d.startswith(".chezmoi")
                and (os.path.islink(here / d) or not any(gets_line(os.path.join(top, f))
                                                         for top, _, names in os.walk(here / d) for f in names))]

    def walk():
        for dirpath, dirnames, filenames in os.walk(src, onerror=not_listed):
            here = Path(dirpath)
            inside = ".chezmoidata" in here.relative_to(src).parts
            chezmoi_dirs = chezmoi_named_dirs(here, dirnames) if inside else []
            folders = [] if inside or here == src else [
                d for d in dirnames if is_data_format_name(d)]
            # Below a `.chezmoidata/` folder every folder is walked, a dot folder too, as in a linked one.
            dirnames[:] = sorted(d for d in dirnames
                                 if inside or not d.startswith(".") or d in APPLY_DOT_FOLDERS)
            yield dirpath, filenames, None, folders, chezmoi_dirs
            linked_here = data_link(here)
            if inside or here == src:
                continue
            link = here / ".chezmoidata"
            if linked_here:
                # os.walk lists a link to a folder but does not enter it; chezmoi reads the data
                # under it. A dangling or looping link is no folder to os.walk, so it is listed
                # among the files and is caught here too.
                try:
                    target = link.resolve(strict=True)
                    followed = os.path.isdir(target)
                except (OSError, RuntimeError) as e:
                    unread.append(f"{quoted(link.relative_to(src))} is a symlink chezmoi cannot follow:"
                                  f" {getattr(e, 'strerror', None) or type(e).__name__}")
                    continue
                if not followed:
                    continue
                for sub, subdirs, names in os.walk(link, onerror=lambda e, l=link, t=target:
                                                  not_read_below(l, t, Path(e.filename), e)):
                    yield sub, names, (link, target), [], chezmoi_named_dirs(Path(sub), subdirs)
                    data_link(Path(sub), (link, target))

    real_src = src.resolve()

    def covers_tree(t: Path) -> bool:
        """The target of a link is in the source tree, or the tree is in it."""
        return t.is_relative_to(real_src) or real_src.is_relative_to(t)

    linked: dict = {}

    def linked_line(via: tuple, inner: Path | None = None, why: str = "") -> None:
        """Add `inner`, a path below a linked folder, to that link's one line, made at its first use."""
        if via[0] not in linked:
            rel = via[0].relative_to(src)
            linked[via[0]] = Finding(via[0], f"{quoted(rel)} -> {quoted(via[1])} (a link to a folder", ends=(via[1],), entries=[])
            found.append(linked[via[0]])
        if inner is not None:
            linked[via[0]].entries.append(f"{quoted(inner.relative_to(via[0]))} ({why})")
            linked[via[0]].ends.append(inner.resolve())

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
            # The link has a line even when the walk below it finds no file: a folder with a data name in the
            # target still makes chezmoi fail.
            linked_line(via)
        if base == src:
            continue
        for d in sorted(folders):
            p = here / d
            rel = p.relative_to(src)
            fails = 'chezmoi fails on it, "is a directory"' + unless_ignored(rel)
            if os.path.islink(p):
                found.append(Finding(p, f"{quoted(rel)} -> {quoted(p.resolve())} (a link to a folder named like a data file;"
                                     f" {fails}", ends=(p.resolve(),)))
            else:
                found.append(Finding(p, f"{quoted(rel)} (a folder named like a data file; {fails}", tree=True))
        for d in chezmoi_dirs:
            p = here / d
            rel = p.relative_to(src)
            why = ('a folder whose name starts with `.chezmoi`, inside a `.chezmoidata/` folder; chezmoi fails on it,'
                   ' "not allowed in .chezmoidata directory"' + unless_ignored(rel))
            if via is not None:
                linked_line(via, p, why)
            elif os.path.islink(p):
                found.append(Finding(p, f"{quoted(rel)} -> {quoted(p.resolve())} (a link to {why}", ends=(p.resolve(),)))
            else:
                found.append(Finding(p, f"{quoted(rel)} ({why}", tree=True))
        for f in files:
            twin = src / f.relative_to(base)
            rel = f.relative_to(src)
            # Look at the file before reading a byte: a named pipe blocks a reader until a writer comes,
            # and chezmoi fails on one. Then read it: chezmoi fails on a file it cannot read (a dangling
            # link, mode 000), so this is noted as unread whether or not the root has a copy.
            try:
                if not stat.S_ISREG(os.stat(f).st_mode):
                    data = None
                else:
                    data = f.read_bytes()
            except OSError as e:
                if via is None:
                    unread.append(f"{quoted(rel)}: {e.strerror}")
                else:
                    not_read_below(*via, f, e)
                continue
            name = quoted(twin.relative_to(src))
            try:
                at = None
                if data is not None:  # one that was not opened is not compared, so the root's copy is not looked at
                    try:
                        at = lstat_or_none(twin, follow=True)
                    except OSError as e:
                        if e.errno != errno.ELOOP:  # a loop is no file: the root has none, as `is_file` had answered
                            raise
                if data is None:
                    why = NOT_REGULAR
                elif at is None or not stat.S_ISREG(at.st_mode):
                    why = f"the checkout has no {name}"
                elif data != twin.read_bytes():
                    why = f"differs from the checkout's {name}"
                else:
                    what = chezmoi_reading(rel)
                    if what == "ignored":
                        tail = "an apply ignores it"
                    else:
                        tail = ("of a kind an apply reads" if what == "read" else f"chezmoi {what}") + unless_ignored(rel)
                    why = f"same bytes as the checkout's {name}, {tail}"
            except OSError as e:
                unread.append(f"{name}: {e.strerror}")
                why = f"the checkout's {name} cannot be read"
            if via is not None:
                linked_line(via, f, why)
            elif os.path.islink(f):
                found.append(Finding(f, f"{quoted(rel)} -> {quoted(f.resolve())} (a link to a file: {why}", ends=(f.resolve(),)))
            else:
                found.append(Finding(f, f"{quoted(rel)} ({why}"))

    # The walk for links covers the whole checkout, so it is made only when there is a finding.
    links = link_lines(root, src, found, unread) if found else []
    lines = []
    for f in found:
        line = f"{f.text})"
        lines.append(line if f.entries is None else f"{line} holds: {'; '.join(f.entries) or 'no file that was read'}")
    # Each line names its own thing, so equal lines are one thing met twice: by both walks, or the root's copy by two
    # nested files of its name.
    return lines + links, list(dict.fromkeys(unread))


def nested_data(root: Path) -> int:
    """`nested-data [ROOT]`: shadowing_data(ROOT). Stdout holds only its lines, one finding each; stderr says what
    was not read, and after a finding holds NESTED_DATA_NOTE. Exit 1 when a finding is printed, whatever else could
    not be read; 2 when none is printed and something was not read, or ROOT is not a directory; 0 when none is
    printed and nothing is known to be unread.
    A `.chezmoiroot` that cannot be read, or is a dangling link, is something not read: the walk then starts at the
    checkout and skips the dot folders that every walk skips. A data folder of the root it was meant to name is then
    listed as nested, unless that root is below such a folder, where nothing is found.
    Known exceptions, where the lines or the exit say less than is there. A `.chezmoiroot` that names no folder gives
    2 and hides every finding. One that is a folder or a named pipe is taken for none, and gives 0 when nothing else
    is found, though chezmoi fails on a folder and hangs on a pipe (measured, v2.74.2).
    A caller that reads the exit status alone tells an answer from a failure to answer: an older apply-suites.py
    without this command exits 2 with its usage line."""
    if not os.path.isdir(root):
        print(f"apply-suites: nested-data: {quoted(root)} is not a directory", file=sys.stderr)
        return 2
    try:
        found, unread = shadowing_data(root.resolve())
    except OSError as e:
        found, unread = [], [str(e)]
    for line in found:
        print(line)
    for what in unread:
        print(f"apply-suites: nested-data: cannot read the source tree: {what}", file=sys.stderr)
    if found:
        print(NESTED_DATA_NOTE, file=sys.stderr)
        return 1
    return 2 if unread else 0


NESTED_DATA_IS = "is chezmoi data below the source root"


PIN_TEST = SRC / "tests" / "test-chezmoi-skips-worktrees.py"
# The pinning test calls chezmoi and python3 only (no git), so a machine without git still runs it.
PIN_TOOLS = ("chezmoi", "python3")


def small_environment():
    """tests/small_env.py of this source tree, loaded without leaving bytecode in the checkout."""
    spec = importlib.util.spec_from_file_location("small_env", SRC / "tests" / "small_env.py")
    module = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def pin_worktrees(env: dict):
    """Run the pinning test of what the nested-data guard assumes (the chezmoi on this machine skips a
    worktree below a dot folder), in its `--plain` mode that needs python3 and chezmoi and nothing
    else, and return (exit status, its output); an exit status that is not 0 is a failure. None when
    it does not run: a tool of PIN_TOOLS is missing from the hook's PATH (chezmoi among them is
    today's behavior: the other suites decide), or the file is absent. It does not wait for the
    other tools `missing_tools` names, so a machine without one still tests its chezmoi. It runs in the
    small environment every suite runs in (tests/small_env.py)."""
    if not PIN_TEST.is_file() or any(shutil.which(t, path=env.get("PATH", "")) is None for t in PIN_TOOLS):
        return None
    try:
        with small_environment().fresh(env) as small:
            done = subprocess.run([sys.executable, str(PIN_TEST), "--plain"], env=small, cwd=str(SRC),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, universal_newlines=True, errors="replace",
                                  timeout=120)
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
        shadows, unread = shadowing_data(SRC)
    except OSError as e:
        shadows, unread = [], [str(e)]
    if shadows:
        say("pre-apply", "each line below " + NESTED_DATA_IS + " (by its name: `.chezmoidata.<anything>`, or a file in"
            " a `.chezmoidata/` folder; this check does not judge whether it changes an apply's render), or a link that"
            " reaches such data or may reach it:\n  " + "\n  ".join(shadows)
            + "".join(f"\n  cannot read the source tree: {what}" for what in unread)
            + "\n" + NESTED_DATA_NOTE + "\nApply ABORTED, nothing was deployed.")
        refuse("nested chezmoi data below the source root: " + "; ".join(shadows), None)
        return 1
    if unread:
        why = "; ".join(unread)
        say("pre-apply", f"cannot read the source tree for nested chezmoi data ({why}). Apply ABORTED,"
            " nothing was deployed.")
        refuse(f"nested chezmoi data could not be checked ({why})", None)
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
        ledger("checked", pre_counts(env))    # chezmoi writes next; the counts say warm or cold with no end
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


def skipped_apply(lines: list) -> list:
    """What the scratch-apply suite says where it passed and applied nothing, which a passing run's
    one summary line would hide. Other suites' SKIP lines stay in the log: many suites print them."""
    block = task_blocks(lines).get("suite-" + SCRATCH_SUITE[len("test-"):-len(".py")], [])
    return [f"{SCRATCH_SUITE}: {ln}" for ln in block if ln.startswith("SKIP: ")]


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
            job = "check --all" if both_tiers else "check, fast tier"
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
                    job = "check, the commit's suites"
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
            rc = run_nx(prefix, env, extra, log, "check", job=job)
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
        for line in skipped_apply(lines):
            say("suites", line)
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

AUDIT = SRC / "home" / "private_dot_local" / "bin" / "executable_verify-task-io"


def run_suites(prefix: list, env: dict, who: str, cached: bool, mutants: bool,
               profile: str = "", job: str = "") -> int:
    """`nx run-many -t test` over every suite, Nx's output shown as it goes and kept, so a cache miss
    can be named after it. `cached` False adds --skip-nx-cache (no suite replayed); `mutants` sets
    RUN_MUTANTS=1 (the suites that ship mutant tests run them), else it is removed, so the run
    is the same whatever the caller's environment held. `profile` names the mode whose Nx profile the
    run writes (deleted first, so a run that writes none reports none). Returns Nx's exit status."""
    run_env = nx_env(env)
    if not cached:    # the nightly run's
        run_env[NO_SANDBOX_VAR] = NO_SANDBOX_VALUE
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
    lines = []
    with share_claim(run_env, job, [], who) as claimed:
        proc = subprocess.Popen(cmd, env=claimed, cwd=str(SRC), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, errors="replace")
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


def changelog_step(env: dict, tag: str) -> bool:
    """`land`'s and `recheck`'s changelog check, which judges each commit of the range: False when it
    refuses. A job testing for a landing elsewhere (SUITE_SESSION_VAR) skips it."""
    if env.get(SUITE_SESSION_VAR):
        say(tag, f"changelog check skipped ({SUITE_SESSION_VAR} set): the machine that lands"
            " runs it.")
        return True
    return changelog_check(env, tag) == 0


def changelog_check(env: dict, tag: str) -> int:
    """`publish-check --changelog-only` on this tree; 0 when it passes or the tree has no
    publish-check."""
    tool = SRC / "setup" / "publish-check"
    if not tool.is_file():
        return 0
    sys.stdout.flush()
    if subprocess.run(["sh", str(tool), "--changelog-only"], cwd=SRC, env=env).returncode == 0:
        return 0
    say(tag, "publish-check's changelog check did not pass (its lines above); no suite ran.")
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
    if not changelog_step(env, "land"):
        return 1
    if macos_job(env) != 0:
        return 1
    say("land", f"every suite through Nx, replaying from its cache what the commit hook already"
        f" passed, without the mutant tests ({node})")
    try:
        rc = run_suites(prefix, env, "land", cached=True, mutants=False, job="land")
    except Refused as e:
        say("land", f"{e}.")
        return 1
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
    audit_env[NO_SANDBOX_VAR] = NO_SANDBOX_VALUE
    # Its own first line, spelled out: a source file need not be executable.
    cmd = prefix + ["/usr/bin/python3", "-I", str(AUDIT), "--workspace", str(SRC)]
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


def write_state(name: str, text: str) -> None:
    """Replace <state dir>/<name> with one line. Never raises."""
    try:
        sd = state_dir()
        sd.mkdir(parents=True, exist_ok=True)
        tmp = sd / f"{name}.{os.getpid()}"
        tmp.write_text(text + "\n")
        os.replace(tmp, sd / name)
    except OSError as e:
        say("nightly", f"{name} was not written ({e})")


def read_state(name: str) -> str:
    try:
        return (state_dir() / name).read_text().strip()
    except OSError:
        return ""


def result_line(result: str, detail: str) -> str:
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return f"{now} {result} {detail}".rstrip() + contention_note()


def mark_run(state: str) -> None:
    """How far the run systemd calls INVOCATION_ID got: `started`, its first line is written; `unsent`,
    a FAIL line is written and its alert is not confirmed; `done`, nothing is left to say.
    `nightly-ended` reads it. Outside a unit there is no such name and nothing is written."""
    run = os.environ.get("INVOCATION_ID", "")
    if run:
        write_state("nightly-audit.mark", f"{run} {state}")


def nightly_status(result: str, detail: str = "") -> None:
    """One line in <state dir>/nightly-audit.last: time, result (`started`, `pass` or `FAIL`), detail,
    and the full id of the commit once the run knows it. Never raises."""
    full = os.environ.get(COMMIT_VAR, "")
    if full:
        detail += f"; commit {full}"
    write_state("nightly-audit.last", result_line(result, detail))
    mark_run({"started": "started", "pass": "done"}.get(result, "unsent"))


def traces() -> bool:
    """Whether this machine runs the input audit: verify-task-io traces with inotify, Linux only."""
    return sys.platform.startswith("linux")


def nightly_log() -> str:
    """Where the scheduled run's output is: the systemd unit's journal, or the LaunchAgent's log."""
    if sys.platform == "darwin":
        return "~/Library/Logs/dotfiles-nightly-audit.log"
    return "journalctl --user -u dotfiles-nightly-audit"


def nightly_alert(what: str) -> bool:
    """Send the nightly run's alert. True when it is told: the hook sent it, or said that no phone
    alert went out, which the line in nightly-audit.last then says too. `nightly-ended` sends nothing
    after either."""
    status = alert_status(f"dotfiles nightly audit: {what}{contention_note()}; {nightly_log()}")
    if status == NO_PHONE:
        say("nightly", NO_PHONE_SAID)
        line = read_state("nightly-audit.last")
        if NO_PHONE_SAID not in line:
            write_state("nightly-audit.last", f"{line}; {NO_PHONE_SAID}")
    if status not in (0, NO_PHONE):
        return False
    mark_run("done")
    return True


def nightly_fail(what: str) -> int:
    say("nightly", what)
    nightly_status("FAIL", what)
    nightly_alert(what)
    return 1


# $SERVICE_RESULT (systemd.exec) in words; {} takes $EXIT_STATUS, an exit status or a signal's name.
ENDS = {"timeout": "stopped at the time limit", "oom-kill": "killed: out of memory",
        "signal": "killed by signal {}", "core-dump": "crashed with signal {}, core dumped",
        "exit-code": "ended with exit status {}", "resources": "could not be started",
        "success": "ended as a success to systemd"}


def nightly_ended() -> int:
    """The unit's ExecStopPost=, which systemd runs after every end of the service. Nothing for a run
    that passed, or that failed and confirmed its alert. After any other end, or where it cannot
    tell, it sends one alert, and writes a FAIL line unless this run already wrote one."""
    run = os.environ.get("INVOCATION_ID", "")
    result = os.environ.get("SERVICE_RESULT", "")
    status = os.environ.get("EXIT_STATUS", "")
    line = read_state("nightly-audit.last")
    words = line.split()
    said = words[1] if len(words) > 1 else ""
    mark = read_state("nightly-audit.mark").split()
    # "" where the mark is another run's, or there is no telling which run this is.
    state = mark[1] if run and len(mark) == 2 and mark[0] == run else ""
    if state == "done" or (state and said == "pass"):
        return 0
    cause = ENDS.get(result, f"ended ({result or 'cause not told'})").format(status or "not told")
    if state and said == "FAIL":
        # `started` under a FAIL line: the clone's `audit` is older than this copy and writes no
        # mark. It exits 1 once its alert hook has returned.
        if state == "started" and (result, status) == ("exit-code", "1"):
            return 0
        what = f"{cause}, and its alert is not confirmed sent; its line: {line}"
    else:
        # The commit with what nightly_at says after it, and not the full id or a contention note that
        # follows. A run that ended while it looked for its commit has none.
        tested = re.match(r"\S+ started ([0-9a-f]{4,64}(?: \([^)]*\))?)", line)
        at = tested.group(1) if state and tested else ""
        full = re.search(r"; commit ([0-9a-f]{40,64})\b", line)
        if at and full:
            os.environ[COMMIT_VAR] = full.group(1)
        note_file = state_dir() / "nightly-audit.contention"
        if state and os.access(config_dir() / "nightly-busy", os.X_OK):
            os.environ[CONTENTION_VAR] = str(note_file)   # this run's: `nightly` empties it first
        what = f"{cause}; no result at {at or 'an unknown commit'}"
        nightly_status("FAIL", what)
    say("nightly", what)
    if not nightly_alert(what):
        say("nightly", "the alert hook did not confirm the alert")
    return 0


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
COMMIT_VAR = "DOTFILES_NIGHTLY_COMMIT"           # the full id of the commit tested, for nightly_status
AHEAD_VAR = "DOTFILES_NIGHTLY_AHEAD"             # how far the branch is ahead of the commit, for the clone's `audit`


def nightly_at(commit: str) -> str:
    """The commit tested, as each result line and alert names it: its first 12 digits, which do not depend
    on the repository as git's own short id does, with how many commits the integration branch is ahead of
    it, where `nightly` started this run."""
    ahead = os.environ.get(AHEAD_VAR, "")
    return f"{commit[:12]} ({ahead})" if ahead else commit[:12]


# GIT_CONFIG_GLOBAL came with git 2.32 and GIT_NO_LAZY_FETCH with 2.45.0 (its environment.h); a git that does
# not know one of them ignores it without a word.
GIT_NEEDED = (2, 45)


def git_too_old(env: dict) -> str:
    """"" where git keeps what `nightly` relies on, else why it does not."""
    said = ask_source(env, Path(os.sep), "version") or "no git that answers"
    found = re.match(r"git version (\d+)\.(\d+)", said)
    if found and (int(found.group(1)), int(found.group(2))) >= GIT_NEEDED:
        return ""
    return (f"git {GIT_NEEDED[0]}.{GIT_NEEDED[1]} or later is needed, which can leave the user's git"
            f" configuration out and refuse a lazy fetch; this is {said}")


def no_user_config(env: dict) -> dict:
    """ENV for a git command that reads no configuration but its own repository's."""
    return dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


# A session can write most of the checkout's .git, so a git that reads there must start no program that a
# config there names: no lazy fetch (GIT_NO_LAZY_FETCH), no transport (an empty GIT_ALLOW_PROTOCOL), no
# prompt, and no global or system configuration. The first is the one that a lazy fetch cannot get round. The
# second does not stop a bundle: a lazy fetch reads the local file that fetch.bundleURI names before any
# transport, and writing the bundle's refs runs a hook from core.hooksPath.
SOURCE_GUARDS = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0",
                 "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
SOURCE_SECONDS = 60   # a named pipe where git expects a file would hold it for good


class SourceSilent(Exception):
    """A git question of `nightly` did not end in time."""


def ask_source(env: dict, root: Path, *args: str, strip: bool = True) -> str | None:
    """The stdout of `git ARGS` in ROOT, stripped unless STRIP is false, or None when it cannot run or exits
    non-zero; raises SourceSilent when it does not end. Every git question of `nightly` that reads what a
    session can write goes through here."""
    limit = env_seconds("DOTFILES_NIGHTLY_SOURCE_SECONDS", SOURCE_SECONDS)
    try:
        done = subprocess.run(["git", "-C", str(root)] + list(args), env=dict(env, **SOURCE_GUARDS), cwd=os.sep,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, errors="replace", timeout=limit)
    except OSError:
        return None
    except subprocess.TimeoutExpired:
        raise SourceSilent(f"`git {args[0]}` did not answer within {limit:g} s in {root}")
    if done.returncode != 0:
        return None
    return done.stdout.strip() if strip else done.stdout


# A branch name as `nightly` takes it from the checkout's config: stricter than git's own rules, so it holds
# no revision operator, pattern, space, control character or leading dash, and cannot split a result line.
# Nor does it end as `git describe` output does, in `-g` and a short id: where no such branch exists, git
# looks for that commit (get_describe_name in its object-name.c). The g is a small one, and the id has 4 hex
# digits or more, in either case. Newer versions of git also want `-<number>` before the `-g`; 2.45 does not.
BRANCH_PART = r"[A-Za-z0-9_][A-Za-z0-9._+-]*"
DESCRIBE_END = r"-g[0-9A-Fa-f]{4,}"


def plain_branch(name: str) -> bool:
    return (len(name) <= 200 and name != "HEAD" and ".." not in name
            and re.fullmatch(rf"{BRANCH_PART}(/{BRANCH_PART})*", name) is not None
            and re.search(rf"{DESCRIBE_END}\Z", name) is None
            and not any(part.endswith((".", ".lock")) for part in name.split("/")))


def object_format(commit: str) -> str:
    return "--object-format=" + ("sha256" if len(commit) == 64 else "sha1")


def nightly_lender(env: dict, source: Path, lender: Path, commit: str) -> str:
    """Make LENDER a bare repository of this run's own that borrows SOURCE's objects and nothing else; ""
    or why COMMIT cannot be had from it. A session can write SOURCE's .git. Its config, grafts, replace
    refs and shallow file are not read from here. The commit-graph and the pack bitmaps lie among the
    objects and say what a commit's ancestors are, so they are not used."""
    shutil.rmtree(str(lender), ignore_errors=True)
    common = ask_source(env, source, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return f"{source} is no git checkout"
    try:
        lender.mkdir(parents=True, mode=0o700)
        rc = subprocess.run(["git", "init", "--quiet", "--bare", "--template=", object_format(commit), str(lender)],
                            env=no_user_config(env), stdin=subprocess.DEVNULL).returncode
        if rc != 0:
            return f"git init failed (exit {rc})"
        with open(lender / "config", "a") as f:
            f.write("[core]\n\tcommitGraph = false\n[pack]\n\tuseBitmaps = false\n")
        (lender / "objects" / "info" / "alternates").write_text(f"{common}/objects\n")
    except OSError as e:
        return f"no repository to clone from ({e})"
    if ask_source(env, lender, "cat-file", "-t", commit) != "commit":
        return f"the commit last applied, {commit}, is not in {source}"
    return ""


def applied_commit(env: dict, source: Path) -> tuple:
    """(the full id of the commit last applied from SOURCE, "") or ("", why there is none), from the
    ledger, whose tool owns the format: the copy beside this script in a checkout, else the installed
    one, ~/.local/bin/apply-status from ~/.local/libexec/dotfiles."""
    tool = LEDGER_TOOL if LEDGER_TOOL.is_file() else HERE.parent.parent / "bin" / "apply-status"
    try:
        done = subprocess.run([sys.executable, str(tool), "applied", str(source)], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", f"the last applied commit could not be read ({e})"
    commit = done.stdout.strip()
    if done.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        return commit, ""
    return "", " ".join(done.stderr.split()) or f"{tool} named no commit (exit {done.returncode})"


def nightly_clone(env: dict, source: Path, lender: Path, scratch: Path, branch: str, commit: str) -> str:
    """Make SCRATCH a repository that holds COMMIT, its ancestors and nothing else, checked out as BRANCH
    with SOURCE as its origin; "" or what failed. `git clone` takes a branch, which would bring the commits
    after this one, so the commit is fetched by its id. LENDER has no ref, so no tag or branch comes along.
    No program that the user's or the system's git configuration names runs (a hook it declares, a filter
    the commit's attributes pick): both are turned off for these commands alone. core.hooksPath stops hook
    files only; it keeps any such file out as well.
    A fetch copies the objects as from a remote, as `clone --no-local` does. A plain local clone
    hard-links the object files, so a test writing in the clone could corrupt the source's history, and it
    copies every object, unlanded commits included."""
    env = no_user_config(env)
    for step in (["init", "--quiet", object_format(commit), f"--initial-branch={branch}"],
                 ["remote", "add", "origin", str(source)],
                 ["fetch", "--quiet", str(lender), f"{commit}:refs/remotes/origin/{branch}"],
                 ["checkout", "--quiet", "-B", branch, commit]):
        rc = subprocess.run(["git", "-c", "core.hooksPath=/dev/null"] + step,
                            env=env, cwd=str(scratch), stdin=subprocess.DEVNULL).returncode
        if rc != 0:
            return f"git {step[0]} failed (exit {rc})"
    got = ask_source(env, scratch, "rev-parse", "HEAD")
    return "" if got == commit else f"it holds {got or 'no commit'}"


def nightly() -> int:
    """Clone the commit that was last applied on this machine from the checkout into a fresh scratch
    directory and run `audit` there, from that clone's own copy of this script. The run has no sandbox, so
    it takes no code that has not run here already: the commit is the ledger's, by its full id, and never
    what a branch names, which a push can move. Without such a commit it fails and tests nothing.
    The timer starts an INSTALLED copy of this script, which sits outside any checkout, so the checkout is
    named by NIGHTLY_SOURCE_VAR; started from a checkout, that is SRC. It writes `started` before anything
    else, and takes the last run's result out of nightly-audit.suites."""
    for name in (AHEAD_VAR, COMMIT_VAR, CONTENTION_VAR):
        os.environ.pop(name, None)
    nightly_status("started")
    write_state("nightly-audit.suites", result_line("none", "no suites have ended in the run that began then"))
    source = Path(os.environ.get(NIGHTLY_SOURCE_VAR) or SRC)
    env = hook_env()
    lender = nightly_dir().with_name("nightly-audit.lender")
    try:
        why = git_too_old(env)
        if why:
            return nightly_fail(f"nothing was tested: {why}")
        commit, why = applied_commit(env, source)
        if not commit:
            return nightly_fail(f"nothing was tested: {why}")
        why = nightly_lender(env, source, lender, commit)
        if why:
            return nightly_fail(f"nothing was tested: {why}")
        return nightly_run(env, source, lender, commit)
    except SourceSilent as e:
        return nightly_fail(f"nothing was tested: {e}")
    finally:
        shutil.rmtree(str(lender), ignore_errors=True)


def nightly_run(env: dict, source: Path, lender: Path, commit: str) -> int:
    """The rest of `nightly`, for the COMMIT that LENDER has."""
    # As it stands, white space and all: -z ends it with a NUL, which no value can hold.
    named = ask_source(env, source, "config", "-z", "land.branch", strip=False)
    named = None if named is None else named.rstrip("\0")
    refused = named is not None and not plain_branch(named)
    branch = "main" if named is None or refused else named
    try:
        tip = ask_source(env, source, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        count = ask_source(env, lender, "rev-list", "--count", f"{commit}..{tip}") if tip else None
    except SourceSilent as e:   # only the count hangs on these two
        say("nightly", str(e))
        count = None
    ahead = (f"{branch} is {count} commit{'' if count == '1' else 's'} ahead" if count
             else f"how far {branch} is ahead is not known")
    os.environ[AHEAD_VAR] = f"the name in land.branch was refused, {ahead}" if refused else ahead
    os.environ[COMMIT_VAR] = commit
    at = nightly_at(commit)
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
    nightly_status("started", at)
    if contention is not None:
        contention.wait(env_seconds("DOTFILES_NIGHTLY_BUSY_WAIT", NIGHTLY_BUSY_WAIT))
    env = hook_env()
    remove_cache_clone()
    scratch = nightly_dir()
    shutil.rmtree(str(scratch), ignore_errors=True)
    try:
        scratch.mkdir(parents=True)
    except OSError as e:
        return nightly_fail(f"no scratch directory ({e}); nothing was tested at {at}")
    why = nightly_clone(env, source, lender, scratch, branch, commit)
    shutil.rmtree(str(lender), ignore_errors=True)   # the clone has its own objects
    if why:
        return nightly_fail(f"the clone of {at} from {source} was not made: {why}")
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
    commit = git_out(env, "rev-parse", "HEAD") or ""
    os.environ[COMMIT_VAR] = commit
    at = nightly_at(commit or "unknown")
    missing = missing_tools(env)
    if traces() and shutil.which("inotifywait", path=env.get("PATH", "")) is None:
        missing.append("inotifywait (inotify-tools)")
    if missing:
        return nightly_fail("not installed: " + " ".join(missing) + f"; the audit did not run at {at}")
    try:
        prefix, node, env = select_node(env)
        installed = ensure_install(prefix, env, sys.stderr)
    except Refused as e:
        return nightly_fail(f"{e}; the audit did not run at {at}")
    seed_uv_cache(sys.stderr)
    failed = []
    say("nightly", f"every suite uncached, with the mutant tests, at {at} ({node}; {installed})")
    rc = run_suites(prefix, env, "nightly", cached=False, mutants=True, profile="nightly")
    write_state("nightly-audit.suites", result_line("pass", at) if rc == 0
                else result_line("FAIL", f"{at} (nx exit {rc})"))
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
        say("nightly", f"verify-task-io over every suite at {at}")
        rc = run_audit(prefix, env, None)
        if rc != 0:
            failed.append(f"verify-task-io {AUDIT_EXITS.get(rc, 'failed')} (exit {rc}; its header"
                          " names each finding)")
    else:
        say("nightly", "verify-task-io skipped: it traces with inotify, Linux only")
    if failed:
        return nightly_fail(f"{'; '.join(failed)} at {at}")
    if traces():
        say("nightly", f"passed: every suite, uncached with the mutant tests, and every suite's inputs"
            f" declared, at {at}.")
        nightly_status("pass", at)
    else:
        say("nightly", f"passed: every suite, uncached with the mutant tests, at {at}; the input"
            " audit is Linux only.")
        nightly_status("pass", f"{at} verify-task-io skipped (Linux only)")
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


# THE LAYER'S SETTINGS. ~/.claude/settings.json merges the private layer's settings-declared, and
# several things leave it without: a first install whose early deploy of the fragment failed
# (run_once_before_deploy-layer-fragment.sh), a value the merge refuses, no jq. Each of those ends the
# apply with exit 0, so it is checked here. Nothing is merged here: chezmoi still holds its lock. The
# same check runs by itself as the `settings` verb, after the layer's apply.

# Set by a caller that runs the layer's apply next, for the base's apply alone (setup/chezmoi-safe-apply):
# the repair may be what that apply carries, so the hook says what it found and passes, and the caller
# checks again afterwards.
LAYER_FOLLOWS_VAR = "DOTFILES_LAYER_FOLLOWS"
def not_in_settings(have, want, at: str = "") -> list:
    """The keys, by name, under which WANT holds a value or a list entry that HAVE lacks."""
    if isinstance(want, dict):
        have = have if isinstance(have, dict) else {}
        return [name for key, value in want.items()
                for name in not_in_settings(have.get(key), value, at + "." + key if at else key)]
    if isinstance(want, list):
        return [at] if [x for x in want if not isinstance(have, list) or x not in have] else []
    return [] if have == want else [at]


def merge_refuses(declared: dict) -> list:
    """The keys of the fragment's declared block that modify_settings.json.tmpl drops, so that running
    the merge again cannot mend them: DENY VALUES THAT CANNOT BE MEANT, in that file's header."""
    def meant(x):
        return isinstance(x, str) and x.strip() not in ("", "null") and "<no value>" not in x

    def texts(x):
        return isinstance(x, list) and all(map(meant, x))

    bad = [k for k in ("permissions", "sandbox") if k in declared and not isinstance(declared[k], dict)]
    sandbox, permissions = declared.get("sandbox"), declared.get("permissions")
    if isinstance(sandbox, dict):
        bad += ["sandbox." + k for k in ("filesystem", "network")
                if k in sandbox and not isinstance(sandbox[k], dict)]
        files = sandbox.get("filesystem")
        if isinstance(files, dict):
            bad += ["sandbox.filesystem." + k for k in ("denyRead", "denyWrite")
                    if k in files and not texts(files[k])]
    if isinstance(permissions, dict) and "deny" in permissions and not texts(permissions["deny"]):
        bad.append("permissions.deny")
    return bad


def wrong_types(said: dict) -> str:
    """The keys of a fragment that hold a type the merge cannot use, by name: SHAPES, in
    modify_settings.json.tmpl, where the header says what each entry means. "" where none does."""
    template = Path(__file__).resolve().parent.parent / "home" / "dot_claude" / "modify_settings.json.tmpl"
    shapes = json.loads(re.search(r"<<'SHAPES'\n(.*?)\nSHAPES\n", template.read_text(), re.S).group(1))
    kinds = {dict: "object", list: "array", str: "string", bool: "boolean", type(None): "null"}
    bad = set()
    for path, types in shapes:
        found = [([], said)]
        for part in path.split("."):
            if part == "[]":
                found = [(at, x) for at, node in found if isinstance(node, list) for x in node]
            elif part == "*":
                found = [(at + [k], x) for at, node in found if isinstance(node, dict) for k, x in node.items()]
            else:
                found = [(at + [part], node[part]) for at, node in found if isinstance(node, dict) and part in node]
        for at, value in found:
            nothing = value is None or value is False
            kind = "none" if nothing and "none" in types else kinds.get(type(value), "number")
            if kind not in types.split("|"):
                bad.add(".".join(k for k in at if k != "declared"))
    return ", ".join(sorted("".join(c if c.isprintable() else "?" for c in name) for name in bad))


def declared_settings(fragment: Path):
    """What of the fragment must be in the file: its sandbox and permissions blocks, and its
    ensureAllow rules as allow rules. The rest (a hook the machine switches off, an env value the
    merge refuses) can be left out by design. None where the fragment cannot be read, as
    modify_settings.json.tmpl reads it, and the names of the keys, a string, where one holds a wrong type."""
    env = dict(os.environ)
    # As the merge does: the fragment's fleet-decl is the installed one, also off PATH, else the source's.
    if not env.get("FLEET_DECL_CMD") and not shutil.which("fleet-decl"):
        for decl in (Path.home() / ".local/bin/fleet-decl",
                     Path(__file__).resolve().parent.parent / "home/private_dot_local/bin/executable_fleet-decl"):
            if os.access(decl, os.X_OK):
                env["FLEET_DECL_CMD"] = str(decl)
                break
    try:
        done = subprocess.run(["bash", str(fragment)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=120, env=env)
        said = json.loads(done.stdout)
        declared = said.get("declared")
        # As the merge reads it: nothing, null and false declare nothing; any other non-object fails.
        declared = {} if declared is None or declared is False else declared
        if done.returncode != 0 or not isinstance(declared, dict):
            return None
        wrong = wrong_types(said)
        if wrong:
            return wrong
        must = {k: declared[k] for k in ("sandbox", "permissions") if k in declared}
        ensured = [x for x in said.get("ensureAllow") or [] if isinstance(x, str)]
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError, TypeError):
        return None
    return must, {"permissions": {"allow": ensured}}


def is_preview(args: list) -> bool:
    """Is the apply with these arguments a dry run? The last --dry-run or -n decides, and each may
    carry a value (--dry-run=false)."""
    preview = False
    for arg in args:
        name, given, value = arg.partition("=")
        if name == "--dry-run" or re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", name):
            # In a cluster a value belongs to the last flag; the others are on.
            ours = name == "--dry-run" or name.endswith("n")
            preview = not (given and ours and value in ("0", "f", "F", "false", "FALSE", "False"))
    return preview


def check_layer_settings(hook: bool = True) -> int:
    """1, said on stderr, where the live settings lack what the layer declares. As the apply's hook it
    looks only after a real apply into this home, and passes where the layer's apply follows."""
    env = os.environ
    home = Path.home()
    fragment = home / ".dotlocal" / "claude" / "settings-declared"
    # A fragment named by CLAUDE_SETTINGS_FRAGMENT is the caller's own arrangement. `init` is
    # `init --apply`, whose apply chezmoi runs as a command of its own.
    if env.get("CLAUDE_SETTINGS_FRAGMENT") or not fragment.is_file():
        return 0
    if hook and (env.get("CHEZMOI_COMMAND") != "apply" or is_preview(env.get("CHEZMOI_ARGS", "").split()[1:])
                 or Path(env.get("CHEZMOI_DEST_DIR") or home) != home):
        return 0
    wanted = declared_settings(fragment)
    # What has to be repaired before the command below can mend it, and whether that is in the layer.
    first, in_layer = "", True
    if wanted is None:
        why = ("~/.dotlocal/claude/settings-declared failed, or did not print exactly one JSON object with"
               " an object or nothing at `declared`")
        first = ("Repair the fragment first, in the private layer: `bash ~/.dotlocal/claude/settings-declared`,"
                 " in a new terminal, must exit 0 and print that. Where a tool or the fleet record is missing, its"
                 " own error says so: mend that instead.")
    elif isinstance(wanted, str):
        why = "~/.dotlocal/claude/settings-declared holds the wrong type at " + wanted
        first = f"Repair the fragment first, in the private layer: correct {wanted}."
    else:
        try:
            live = json.loads((home / ".claude" / "settings.json").read_text())
        except (OSError, ValueError):
            live = {}
        lacking = [name for want in wanted for name in not_in_settings(live, want)]
        if not lacking:
            return 0
        why = "it lacks entries of " + ", ".join(lacking)
        refused = merge_refuses(wanted[0])
        if not shutil.which("jq"):
            first, in_layer = "Install jq first, which the merge needs.", False
        elif refused:
            first = "The merge refuses the fragment's " + ", ".join(refused) + ": correct that first, in the private layer."
    start = ("the private layer's settings are NOT MERGED into ~/.claude/settings.json, so its"
             f" sandbox grants and denies may be absent: {why}. ")
    if hook and env.get(LAYER_FOLLOWS_VAR) == "1":
        say("settings", start + "The layer's apply follows, and they are checked again after it.")
        return 0
    mend = "`chezmoi apply ~/.claude/settings.json`"
    if not first:
        then = f"Run {mend} and read its messages."
    elif in_layer:
        then = f"{first} Then run `chezmoi-overlay apply`, and after it {mend}, and read their messages."
    else:
        then = f"{first} Then run {mend} and read its messages."
    say("settings", start + then)
    return 1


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
    env[NO_SANDBOX_VAR] = NO_SANDBOX_VALUE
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
    alert_detached(f"dotfiles post-apply: suites failed after the apply: {what}; log: {logpath}", head)
    return 1


def main(argv: list) -> int:
    if argv == ["pre"]:
        return pre()
    if argv == ["post"]:
        merged = check_layer_settings()
        return post_detach() or merged
    if argv == ["post", "--run"]:
        return post_run()
    if argv == ["settings"]:
        return check_layer_settings(hook=False)
    if argv == ["check"]:
        return check()
    if argv == ["check", "--all"]:
        return check(both_tiers=True)
    if argv == ["land"]:
        return land()
    if argv == ["recheck"]:
        return recheck()
    if argv == ["nightly"]:
        return nightly()
    if argv == ["audit"]:
        return audit()
    if argv == ["nightly-ended"]:
        return nightly_ended()
    if argv[:1] == ["alert"] and len(argv) == 3:
        return alert_told(argv[1], argv[2])
    if argv[:1] == ["claim"] and len(argv) > 1:
        return claimed_run(argv[1:])
    if argv[:1] == ["run"] and len(argv) > 1:
        return run_named(argv[1:])
    if argv[:1] == ["nested-data"] and len(argv) <= 2:
        return nested_data(Path(argv[1]) if len(argv) == 2 else SRC)
    print("usage: apply-suites.py pre | post [--run] | settings | check [--all] | claim COMMAND... | land | recheck | nightly | nightly-ended | audit"
          " | run SUITE... | nested-data [ROOT]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
