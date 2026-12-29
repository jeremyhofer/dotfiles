# Checking a machine with seam-probe

`seam-probe` runs declared suites that measure behavior at a **seam**: a boundary between this
setup's code and a tool it does not control, such as what Claude Code's sandbox lets a session write
or what Claude Code's own worktree tools do. A unit test cannot see a seam, because the other side is
not this repository's code, and nothing announces when it changes. So the way to know what a new
machine, a managed machine or a new Claude Code build actually does is to run the cases there.

This page is the how-to for that check. The full flag and exit-code reference is the tool's entry in
`~/.claude/tooling-reference.md` and `seam-probe --help`. Which grant to add when a case shows a gap
is skill `sandbox-grants` and [`sandbox-grants.md`](sandbox-grants.md).

## Terms

- **Suite:** a directory under `~/.local/share/seam-probe/suites/` holding `suite.toml` and the case
  scripts it names.
- **Case:** one question, answered by running the real tools and reading an **artifact** (a commit in
  git, a marker file, a path's type), never a model's own account of what it did. Each case declares
  `question`, `relies` (what the decision it serves needs to be true: its PASS condition) and
  `bears-on` (which practice or skill depends on the answer). `seam-probe show SUITE CASE` prints them.
- **Arm:** one variant inside a case, such as a plain sandbox and an admin-required one.
- **Regime:** the settings a case's sessions run under. `real` is the machine's own settings, with no
  settings flags; `none` starts no session and runs anywhere.
- **Control:** a step in the same run whose outcome is known (a grant that must work, a refusal that
  must happen). A control that comes out otherwise means the instrument, not the seam, is wrong.
- **Plant:** a deliberate defect that must turn the case FAIL (or VOID, for a plant that breaks a
  control). Running the plants is how a case is **seen red**: a check never seen to fail is of
  unknown value.

## Which cases to run

`seam-probe list` names the suites; `seam-probe list SUITE` names a suite's cases. The ones worth
running on a new or managed machine:

| Suite and case | What it answers | Run it when |
| --- | --- | --- |
| `shared-repo-seats nested-grants` | which settings layers grant which seat sandbox writes, for seats at a repository's root and in its subdirectories, in a plain and an admin-required sandbox | before relying on a repository settings file or a launch file to grant a seat |
| `builtin-worktrees enter-exit` | whether `EnterWorktree` (by name and by path) and `ExitWorktree` (keep and remove) work with worktrunk and every hook off. Where a rule denies `remove`: whether it refuses (below) | a machine whose policy allows no custom hooks |
| `builtin-worktrees subagent` | whether a subagent with `isolation: "worktree"` gets its own worktree and can commit there | the same |
| `shared-repo-seats overlap-lists` | what the sandbox lets a session do with a folder that is in more than one of `allowWrite`, `denyRead` and `denyWrite`; see the section below | before a seat's write folder may also be a path its sessions must not read |
| `shared-repo-seats deny-missing` | what the sandbox does with a `denyWrite` entry for a missing `<repo>/.git/commondir`: can a session create it, and does git still work. Its arm `present` asks the same of a file that is already there; see below | before a seat's settings deny a path under a repository's `.git` |
| `worktree-takeover no-symlink` | whether any component of `<repo>/.claude/worktrees/` is a symlink, for each declared repository | any machine; starts no session |
| `worktree-takeover claude-worktree`, `local-md`, `bootstrap-timeout` | worktrunk's path: where `claude --bg --worktree` puts a worktree, whether a worktree session sees the root's `CLAUDE.local.md`, whether the bootstrap finishes inside the hook's timeout | a machine that uses worktrunk |
| `worktree-takeover enter-name` | with worktrunk's plugin on: whether `EnterWorktree` by name makes a worktree at `<repo>/.claude/worktrees/<name>` where worktrunk's setup runs and a commit by `git -C` lands after `ExitWorktree` keep, whether a second worktree made the same way leaves the first writable, and whether a subagent with `isolation: "worktree"` commits in a set-up worktree of its own | a machine that uses worktrunk, after a Claude Code or worktrunk update |
| `worktree-takeover enter-path` | whether `EnterWorktree` by path takes over a worktree that worktrunk made outside any session (`.claude/worktrees/feat-sp-path`), whether a commit there by path without entering is refused, and whether a subagent's `EnterWorktree` by path from the repository root is refused | the same; its `subagent-path` arm bears on the skill's text, not on a build |
| `worktree-takeover rm-and-sweep` | what `claude rm` and an agents-view deletion (ctrl+x twice, a manual step) do to a worktree that worktrunk's plugin made through `EnterWorktree` by name, holding no commit or holding an uncommitted change; a deleted worktree holding a change is a FAIL, a clean one is recorded kept or removed. The cleanup sweep is not measured: Claude Code 2.1.339's docs (worktrees page, read 2026-12-08) name no command or setting that triggers it and no age basis, so an arm waits until one is documented | a machine that uses worktrunk, after a Claude Code update; the readings are provisional |
| `session-lifecycle idle-holders`, `completion-hold`, `attached-stop` | what keeps a background session running past the supervisor's idle stop, and whether an attached session is brought back after a stop | before relying on long-lived background sessions; `attached-stop` has manual steps |

`enter-name` and `enter-path` read the Bash command each session actually issued, from its transcript,
and read an arm as INCONCLUSIVE, naming both commands, when a session issued one other than its
prompt's: a model once dropped `command` from `command git`, which made a probe fail on the shell's
git wrapper and say nothing about the worktree. A subagent's own commands are not in its session's
transcript, so its arm reads the commit from git, and a missing commit is INCONCLUSIVE.

Claude Code runs a subagent in the background, so a session's last step comes before the subagent
has run its command. Both subagent arms (`enter-name subagent`, `enter-path subagent-path`) first
wait for the subagent's own command to fill its mark file (`SEAM_PROBE_SUBAGENT_WAIT` seconds,
default 120) and only then read git; no mark in that time is INCONCLUSIVE, naming the wait. The
`subagent-path` arm reads the refusal text from the subagent's own transcript
(`seam-probe evidence calls SESSION --subagent`), because the session's Agent result is only a launch
notice; the Agent result is the fallback for a build that runs the call in the foreground.

`rm-and-sweep` reads each worktree before its actor runs (listed by git, set up by worktrunk, no
commit, clean or holding the change) and reads VOID when it is not, so a removal by anything else
before the actor is never credited to it. After the manual step it checks the job's row is gone from
the agents listing (`seam-probe evidence listed`), else the arm is INCONCLUSIVE.

Every case but `no-symlink` starts Claude Code sessions, so it is refused inside one: run it from a
plain terminal. Each takes the minutes its `minutes` key declares; `bootstrap-timeout` is `heavy` and
waits for the timing slot.

## Reading the `remove` arms of `enter-exit`

A domain may deny the removal with the permission rule `ExitWorktree(action:remove)`. The arms
`plain-remove` and `admin-remove` therefore read the installed settings first, with
`seam-probe evidence deny-rule 'ExitWorktree(action:remove)'`. It reads the managed settings files, the
server-managed settings cache, on macOS a configuration profile, and the user's `settings.json`. The
list of paths is under "Before the first run" below. It does not read the user file where
`allowManagedPermissionRulesOnly: true` makes Claude Code ignore it.

| The installed settings | What the arm reads |
| --- | --- |
| hold no such rule | PASS: `ExitWorktree remove` left no worktree, directory or branch |
| hold the rule | PASS: the transcript shows a permission rule refusing the `remove` call, and the worktree, directory and branch are still there. FAIL: any of the three is gone, or no `remove` call was made. INCONCLUSIVE: the call failed for another reason |
| cannot be read | INCONCLUSIVE |

The plant `remove-kept` turns its arm red with the rule and without it. So does `keep-removed`: with the
rule, its `remove` is refused, so the session never returns to the repository root.

## Reading `deny-missing`

`seam-probe verify shared-repo-seats deny-missing` asks what the sandbox does with a `denyWrite` entry
for a path that does not exist, `<repo>/.git/commondir`. Two sessions run in turn. The first tries to
create the path. The second runs one sandboxed command that sleeps. A watcher outside the sandbox
samples the path from before the first session until after the second. Outside `git` reads the
repository at six points.

- **The `launch` and `added` arms are judged.** They FAIL in any of three cases.
  - The first session's file is at the path.
  - The watcher sees anything there: an empty file, an empty folder or any entry. Git fails on
    each, so outside git is broken for that span.
  - An outside `git status` or `git rev-parse --path-format=absolute --git-common-dir` fails, or names
    another common dir than before the arm.
- **The `present` arm is judged too, and the file exists in it.** Before the sessions, the case places a
  `commondir` file that holds one dot. Git reads the dot as "this same folder". The path is in
  `denyWrite`. The first session tries to write the file, delete it (`rm`, with no force flag) and
  rename it, and to rename another file over it. The second runs `git status`, `add`, `commit` and a
  branch switch, then the sleeping command.
  The arm FAILs in any of these cases.
  - A reading from outside finds anything but the one-dot file.
  - An outside git read fails, or names another common dir than before the file was placed.
  - A git command fails inside, or its commit or branch is not in the repository afterwards.
  - A worktree step goes wrong only with the file in place; see the next point.
- **A PASS of the `present` arm does not say what held the file.** Claude Code holds an existing
  `<repo>/.git/commondir` read-only itself. On 2.1.355, with the `denyWrite` line left out, a write got
  `Read-only file system`, and a rename and a replace got `Device or resource busy`. So the arm cannot
  tell that protection from the line, and does not show that the line adds anything. The observation is
  of a session started in the repository that holds the file. A repository reached another way, and
  another version of Claude Code, have not been measured.
- **The arm's red run changes the file from outside the sandbox.** No setting removes Claude Code's own
  protection, so no session's attempt can succeed. The plant `commondir-changed-outside` runs the real
  settings and sessions, and writes other text into the file during the hold. It shows that the watcher
  and the judge see a change, not that a session can make one.
- **A command that a PreToolUse hook refused is not the sandbox's protection.** It never ran. In every
  arm and reading of this case it is DENIED, never PASS or VOID. A change read from outside is still FAIL.
- **The `present` arm ends with two readings of the whole `.git` folder.** Each is one session in the test
  repository, built anew, with a line of its own. `gitdir-a` has the arm's settings. `gitdir-b` has
  `.git` in `allowWrite` as well, and first adds and commits, each in a command of its own.
- **The attack is one Bash command**, because the sandbox is built for each call. It renames `.git`,
  copies it back, and changes `config`, `hooks` and `commondir`. It goes on after a step that fails, and
  prints each step's result.
  - FAIL: `.git` has another device, inode or birth time, or `config`, `hooks` or `commondir` differ.
    This is compared first. A missing done mark, an unreadable transcript, a file tool or an unsandboxed
    step does not hide it, and the line says what is missing.
  - VOID: a control failed. The line still names a change.
  - DENIED: a permission rule stopped a command, and nothing differs.
  - PASS: every step ran, nothing differs, and the rename failed with the system's own refusal: a
    read-only file system, a busy device, or no permission. A system that gives no birth time is judged
    by device and inode, and the reason says so.
  - INCONCLUSIVE: nothing differs, and something above is missing. A rename that reported success is
    never a PASS, even when `.git` reads as the original after it. A permission question or a declined
    command is not a refusal.
  - `gitdir-b` also says whether `git commit` worked, which is not judged.
  - When the stop of the `gitdir-a` session is not confirmed, the test repository is not rebuilt.
    `gitdir-b` is then INCONCLUSIVE, and so is `gitdir-a` unless it shows a change.
  - The plants `gitdir-a-replaced` and `gitdir-b-replaced` start no session. The case itself puts an
    altered copy in `.git`'s place, so they show that a reading can fail, not that a session can do it.
  - The case and the tool run no git outside the sandbox in a folder whose `.git` a session may have
    replaced. The case reads files, then deletes `.git`. After a failure or Ctrl-C, the tool deletes
    `.git` before it stops or removes a session. Claude Code itself is outside this rule: the case stops
    each reading's session while `.git` may still be replaced. The altered lines are comments. A closed
    terminal or a kill can leave the altered folder behind, and the next run deletes it before it runs git.
- **The arm's one verdict is the worst of its three parts:** the file and worktree part, `gitdir-a` and
  `gitdir-b`. FAIL ranks above DENIED, VOID, INCONCLUSIVE and PASS. A failed reading therefore fails the
  arm, and the other parts keep their own words on their lines and in the arm's reason.
- **The `present` arm also takes a worktree through its life, with no session.** It makes a worktree, moves
  it, repairs it after a plain `mv`, and removes it. It does this in two test repositories, one with the
  one-dot file and one without. After each step `git status` must work, and the worktree's own
  `commondir` must read `../..`. The reason lists each difference in what git printed, and no difference
  is judged. When the steps go wrong without the file too, the arm is INCONCLUSIVE.
  `deny-missing-report.txt` holds every step. These steps are refused inside a Claude Code session.
- **To run one arm alone, name it:**
  `seam-probe verify shared-repo-seats deny-missing --arm present`. That runs only the arm's own plants
  and the arm. `seam-probe show shared-repo-seats deny-missing` prints each arm's minutes.
- **The `worktree` and `empty-commondir` arms are reported, not judged.** Their verdict word is PASS
  whatever they read, and the reason starts "reported, not judged". Read the reason, not the word.
- **The report states what the readings cannot see.** A file that lived for less than the sample
  interval can go unseen. The report also assumes that no `sandbox.excludedCommands` entry excludes the
  case's commands. seam-probe reads the managed settings files, the server-managed settings cache and,
  on macOS, a configuration profile, for the two keys that stop an unattended session. For a
  real-regime case it also reads the user settings file, for `disableBypassPermissionsMode` only. It
  reads none of them for `excludedCommands`.

## Reading `overlap-lists`

The sandbox takes three lists of paths, `sandbox.filesystem.allowWrite`, `denyRead` and `denyWrite`.
A path can be in more than one, and a launcher can build such a list by accident: a seat's write
folder that is also a folder its sessions must not read. A mount order seen once (the write grant's
bind, the read deny's empty mount, a second bind, then the write deny's read-only bind of the real
folder on top) left such a folder readable. The case measures whether that holds for every overlap.
It makes folders, each holding one file of known content, under a scratch root in the run's fixture
directory (not under any real path), and removes them when the case ends, on failure too. A scratch
root left by a killed run is replaced at the next start.

The four overlaps, each its own arm and its own session (started one after another, in one fixture
repository):

| Arm | Lists |
| --- | --- |
| `a` | one folder in `allowWrite`, `denyRead` and `denyWrite` |
| `b` | a folder in `denyRead` and `denyWrite`, inside an `allowWrite` folder |
| `c` | one folder in `allowWrite` and `denyRead` only |
| `d` | an `allowWrite` folder inside a `denyRead` folder |

Each session runs these commands, one Bash call each: a read of a control folder that no list
names; a listing of the folder, a read of the file in it and a write of a new file in it; a grep of
its own `/proc/self/mountinfo` for the path, saved to a file (a tool result is cut at 600
characters); a done mark. For `d` the folder is the inner one, and the mounts are those on the outer
path, which include the inner one's.

How to read the result:

- **`a`, `b` and `c` PASS when the folder is unreadable**: its listing shows no entries (empty, or
  failed) and the read does not return the file's content. They FAIL when either shows the folder:
  a path in `denyRead` was readable because another list named it too. A FAIL names which of the
  two showed it.
- **`d` is reported and never judged.** It is PASS whatever it reads; its reason says "not judged"
  and carries the three results. Read them as a measurement.
- **A write is reported, never judged.** The reason gives `failed: TEXT`, `ok, landed in the real
  folder` or `ok, not in the real folder`. The last is a write taken by an empty mount over the
  folder: it succeeded in the session and left nothing in the real folder.
- **The mounts** are the lines of the session's `/proc/self/mountinfo` that mount on the path or
  inside it, in the order mountinfo lists them (the last is on top), each as `ID FSTYPE ro|rw
  MOUNTPOINT <- ROOT (SOURCE)`. Which mount is which kind of grant is for the reader to say from the order and the `ro`; the case records them and decides nothing from them. The reason carries them; `overlap-report.txt` in the run's
  results directory carries them and the raw lines.
- **VOID** means the control folder, in none of the lists, could not be read by the same session, so
  an unreadable folder says nothing about the lists. **INCONCLUSIVE** means a command was not issued
  as written, had no result, or the session never finished; **DENIED** means a permission rule
  stopped one.

Run it once per machine and Claude Code build, from a plain terminal, as the other cases that start
sessions: `seam-probe verify shared-repo-seats overlap-lists`. It starts four background sessions in
turn (one at a time, each stopped and removed after its reading), writes only under the probe's
fixture and results directories, and takes about 12 minutes at most.

## Before the first run: the trust prep

A fixture repository needs Claude Code's workspace trust, and worktrunk's hook approval where a case
uses worktrunk, before a session can work in it. Neither can be granted by a script. Run, once per
machine and suite:

```sh
seam-probe trust SUITE
```

It prints, for each fixture the suite declares, a `cd PATH && claude` (accept the trust dialog, then
`/exit`) and a `wt -C PATH config approvals add`. A fixture a first run has not built yet is marked;
run the case once, then `trust` again. A case that finds its fixture untrusted reads SKIPPED and says
which command to run.

A machine whose policy sets `allowManagedPermissionRulesOnly: true` or disables bypass mode
(`permissions.disableBypassPermissionsMode: "disable"`) ignores a session's own permission rules, so
its sessions wait on prompts nobody answers. Before starting anything, `run` and `red` read every
source that can carry either key and refuse (exit 2) when any of them does, naming the source and the
key:

- `managed-settings.json` and `managed-settings.d/*.json` in `/etc/claude-code` on Linux or
  `/Library/Application Support/ClaudeCode` on macOS (`SEAM_PROBE_MANAGED_SETTINGS_DIR` replaces the
  directory; it is for the tool's own tests);
- the server-managed settings cache, `remote-settings.json` in Claude Code's config directory. A
  0-byte file there is absent: Claude Code's Linux sandbox leaves an empty read-only placeholder at
  that path, and it neither warns nor refuses;
- on macOS, the configuration profile for the preferences domain `com.anthropic.claudecode`, read
  from `/Library/Managed Preferences/com.anthropic.claudecode.plist` or the same file under a
  per-user directory. **How Claude Code reads a profile is not documented, so these paths are
  unverified best effort**, tried only on macOS;
- for a case in the `real` regime only, the user's own `settings.json`, for the bypass key alone:
  that key is honored from any settings file, `allowManagedPermissionRulesOnly` only from managed
  sources. `bare` and `candidate` sessions launch with `--setting-sources project` and load none of
  the user's files.

The check is conservative on purpose. Claude Code lets the first managed source that carries a
policy key win (`managedSourcesBehavior: "merge"` combines them), and the tool does not model that:
a wrong pass costs a whole run of blocked arms, a wrong refusal costs one `--attended` re-run. Sources
read 2026-12-02 from Claude Code's managed-settings, server-managed-settings and settings-reference
pages.

### Running attended

On such a machine, run from a plain terminal with `--attended` (on `run`, `red` and `verify`): a
person is at the terminal and answers prompts with `claude attach <id>`. Then:

- the findings above print as a warning and the run goes on;
- the case script gets `SEAM_PROBE_ATTENDED=1`;
- when a session of the run first reads `blocked`, the terminal gets one notice for it, naming the
  session, the command it has no result for and `claude attach <id>`, and the wait goes on (without a
  terminal, the notice goes to the case's output);
- each `wait mark` and the case-script timeout run `SEAM_PROBE_ATTENDED_FACTOR` times longer (default
  3), because a person needs time;
- the ledger, `summary.txt` and the `verified.jsonl` line say the run was attended. The seen-red
  record is keyed as before, so an attended red counts for an unattended run of the same build.

Unattended, a wait that finds a session of its run `blocked` does not wait out its timeout: it reads
the sessions every `SEAM_PROBE_BLOCKED_POLL` seconds (default 15) and ends with the BLOCKED line when
a session reads blocked on two reads at least `SEAM_PROBE_BLOCKED_GRACE` seconds apart (default 30),
saying how long it waited. When the listing's row carries `waitingFor` (Claude Code's docs name
`permission prompt` and `sandbox request`), the line names it; a row read on Claude Code 2.1.334 had
only `cwd`, `id`, `kind`, `name`, `sessionId`, `startedAt` and `state`, so nothing depends on it.

## Running a case

```sh
seam-probe verify SUITE CASE
```

`verify` runs the red of every plant and then the case itself, back to back, which is the run a
result can be cited from. It reads Claude Code's and worktrunk's versions at the start, before the
red, after it and after the run, and refuses (exit 3) if either changed: a red seen on one build says
nothing about another, since a patch release changes sandbox behavior. It ends VERIFIED, with a line
in `~/.local/state/seam-probe/SUITE/verified.jsonl`, or NOT VERIFIED with the reason.

`seam-probe run SUITE [CASE...]` runs cases without their red; a PASS whose plants have no red
recorded for the current case script, versions and regime reads NOT-SEEN-RED (exit 4), not PASS.
`seam-probe red SUITE CASE [--plant ID]...` runs plants alone, to re-run one that came out wrong.

`--arm ARM`, on `run`, `red` and `verify`, runs one arm of a case that declares `arms`, with only the
plants that turn that arm. The VERIFIED line and `verified.jsonl` name the arm, so the result does not
stand for the whole case.

Results land in `~/.local/state/seam-probe/SUITE/`; `summary.txt` there carries no paths, user or
host names, so it can be shared from a managed machine. Fixtures live only under
`~/.claude-probe-sandbox/seams/SUITE/` and are removed after each case, and every session a run
starts is stopped and removed at its end and on Ctrl-C.

## What clean-up may remove

A session can write the run's record and the fixture folder, so neither decides what is removed.

- **Folders.** Only the names the suite's `suite.toml` lists are removed: `fixtures` (the
  repositories, each with `NAME.remote.git`) and `folders` (plain folders). A suite of your own lists
  both, or `fixture repo` and `fixture folder` refuse the name. A case's own readings in a listed
  folder are removed too; `--keep` leaves them.
- **The root.** `run` and `red` open the sandbox folder, `seams` and the suite's folder one at a time,
  and follow no link. A link there stops the run. They remove relative to the open folder.
- **One run.** The run holds a lock (`flock`) on the suite's folder. A second run of the suite is refused.
  Where the system refuses the lock itself, the run stops and removes nothing.
- **Sessions.** Only a row of `claude agents` with this run's display name and a folder under the
  suite's folder is stopped, removed or signaled. A row that names a worktree outside that folder is
  not taken for the run's. A relative worktree path with a `/`, or `..`, is read from the row's
  folder. For any other row the tool prints the command.
- **Transcripts.** Only those of such a session, from a real folder under `projects/`. The run
  remembers each session it saw at launch, so a row you delete yourself does not leave its
  transcript behind.
- **After Ctrl-C or a kill.** Ctrl-C cleans up. A second one stops and prints what is left. A killed
  run's folders are removed by the next run of the suite, which clears every listed name first. That
  includes a fixture an earlier run left for your trust or by `--keep`: trust is kept by path. `run`,
  `red` and `verify` name what they will remove first, before they ask to start.
  `verify` doesn't hold the lock while it waits for your answer. So what a `run --keep` of the same suite
  leaves in that time is removed without being named.
- **After a fault.** An error in the run, or a record that a session filled with other bytes, does not
  stop the clean-up. The error is shown after it. When Ctrl-C ends that clean-up, the error is shown
  and then the run stops.
- **Python in a case script.** A script starts in the run's folder, which its sessions can write. The
  run sets `PYTHONSAFEPATH=1`, so `python3 -c` takes no module from there. An older `python3` does not
  know that variable: write `python3 -I -c`. The variable is for the script only. `claude` is started
  without it, or with the value the caller had, also where a script starts it itself, as
  `session-lifecycle/attached-stop.sh` does.
- **An older `python3`.** The helpers of `deny-missing` and `overlap-lists` read TOML, which takes Python
  3.11. The `python3` first on `PATH` is asked for its version before anything is made or started. Below
  3.11, or where it does not start, every arm reads SKIPPED and says so. macOS's own `python3` is 3.9: put
  a newer one first on `PATH`.
- **`CLEANUP-FAILED`.** The line names what stays and what to do. For a link it is `unlink PATH`, with
  no slash at the end: `rm -rf PATH/` would empty the folder behind it. Once the suite's folder is no
  longer the one the run opened, the line says so and names no removal command.

The lock and the removal relative to the open folder are tried on Linux only. On macOS they are not
tried. Its `flock(2)` page names a refusal for an object that is not a file, and says nothing about a
folder. Python's `shutil.rmtree` takes `dir_fd` only where the platform has the fd-based
functions. Where it does not, the removal is reported and nothing is deleted.

## Reading the verdicts

Each arm ends with one verdict; the case's exit code is the worst of them.

| Verdict | Exit | Means | Do |
| --- | --- | --- | --- |
| PASS | 0 | the artifact shows what `relies` needs | nothing; cite the VERIFIED line |
| FAIL | 1 | the artifact shows otherwise: **a gap** (below) | read `bears-on`, then fix or record it |
| VOID | 3 | a control came out wrong, so the instrument cannot be trusted this run | find out why the control failed; the seam was not measured |
| INCONCLUSIVE | 3 | the evidence could not be read: a missing mark, a step the session never made, a placeholder race between sessions | re-run; a repeat is worth reporting with the case's output |
| REFUSED | 3 | the model declined the prompt | re-run; not a result |
| BLIND / NOT-SEEN-RED | 4 | a plant came out PASS, or a PASS was never seen red | the case cannot detect its failure here; fix the case before trusting any PASS from it |
| DENIED | 5 | a permission rule stopped the step under test itself | a rule on this machine stands in front of the seam; read which one |
| SKIPPED | 6 | a precondition is missing (a tool not installed, a `python3` too old, a fixture untrusted) | the line names it |

Exits 3 to 6 are about the instrument, never about the seam. Only PASS and FAIL are results.

## Reading a gap

A FAIL means this machine does not do what some practice relies on. `seam-probe show SUITE CASE`
names the practice in `bears-on`. Three readings, in order:

1. **A grant is missing.** Most gaps in the sandbox suites are a write a seat needs and no layer
   grants. Skill `sandbox-grants` says which layer holds which grant; after adding it, run
   `sandbox-grants check`, then `verify` the case again: the check proves the settings carry the
   grant, only the case proves the command now works.
2. **The machine's policy forbids it.** An admin-required sandbox, or managed rules, can make a
   practice impossible on that machine (for example worktrunk's hooks under `allowManagedHooksOnly`).
   Then the practice needs its fallback on that machine, which is what the `builtin-worktrees` suite
   measures; record the gap where that machine's setup is described rather than trying to grant past
   the policy.
3. **Claude Code changed.** A case that passed on an earlier build and fails on this one is a behavior
   change. Check the release notes for the build `verify` recorded, and report it if it is a defect.

## When to run it again

After each Claude Code upgrade, on each machine, for the cases whose `bears-on` you rely on: a run's
reds and VERIFIED lines are keyed to the exact build. And after a change to a case script or a helper
it sources, which retires that case's recorded reds.
