---
name: running-the-fleet
description: Use when you are the director, or another session that coordinates the fleet, and need a tool for it. That covers seeing what every seat is doing and how full its context is, giving a seat an order, starting, refreshing or following a seat, stopping work, waiting and being woken (`fleet-wait`), the timing slot (`fleet-slot`), the load on a machine (`machine-snapshot`), the last apply (`apply-status`), usage (`claude-usage-report`), the weekly report (`fleet-readout`), and why a seat is idle. Fires on "why is this seat idle", "what are the seats doing", "start a seat", "give it an order", "who holds the slot", "what is loading the machine", "did the apply land", "how much usage is left", "write the weekly report". It names the tool for each job and what that tool does today. Each tool's `--help` has the rest.
---

# Running the fleet: the director's tools

A **seat** is a long-running named session that looks after one project. The **director** is the seat that
coordinates the others. This page is sorted by what the director needs to do. For each job it names the tool and says what
the tool does today. Read a tool's `--help` before you use it for the first time: it is the full reference, and this page
only says where to start.

A deny rule matches how a command starts, not what it does. So it denies `--help` too, as for
`dotfiles-apply --help` or `wt remove --help`. Read the help text in the tool's own file instead, as a
command by itself. For a compiled program such as `wt`, read its documentation. The deny rules stay
as they are.

Where a job has its own skill, the line points to it: `canonical-takeover` (starting and stopping a seat),
`parking-and-handoff` (following a park), `fleet-messaging` (messages and the wake-up) and `handing-over-work` (the form of an
order). Where the machine has a skill for alerts or for CI runs, use it for those.

## 1. See what every seat is doing

- `fleet-canonicals status` prints one line for each expected seat: `OK`, `MISSING`, `DUPLICATE`, `STARTING`, `UNKNOWN`
  or `off (on demand)`. A live seat's line shows how full its context is and its Claude Code build. It also shows
  `user-active Nm ago`, the age of the last prompt a human typed to it. The seat the human is in ends its line with `present Nm`, the
  presence mark's age in whole minutes (section 2). It exits 0 only when every seat is `OK` or off.
- `status` prints `handoff UNPLACED` for each staged handoff not yet placed. It prints `handoff SUPERSEDED` for one
  that a later staged handoff of the same seat will replace. That one is no second handoff to act on: `place` places
  both, oldest first.
- `fleet-canonicals list` prints every seat the fleet record declares, with what it owns and where it runs.
- From inside a sandbox the line is only as good as the session list Claude Code returns. Where it disagrees with a
  terminal, the terminal is right.
- A seat's context use comes from a snapshot that a timer writes every 15 seconds. By default a snapshot older than 45 seconds is refused.

## 2. Give a seat an order, and start, refresh or stop it

- A session in a sandbox cannot run `up`, `down`, `refresh` or `resume`. It asks, and a runner outside every sandbox
  serves the request:

  ```sh
  fleet-canonicals request <up|down|refresh|resume> <seat> --reason "<why>" [--message "<text>" | --message-file <path>]
  ```

- **A new seat's first start** is `request init`, not `request up`: `up` refuses a seat with no handoff, and a seat
  that has never launched has none. Give it the kickoff it was set up from:

  ```sh
  fleet-canonicals request init <seat> --handoff <path> --reason "<why>"
  ```

  The runner runs `init --up --handoff <path>`. The kickoff must sit inside a handoff tree, committed where it is in
  git.

- **An order at a start** goes in `--message` of `request up`, `request refresh` or `request resume`, or in a file given
  as `--message-file <path>`, which spares the shell quoting. It is for one seat and runs to at most 40 lines and 6,000
  characters; a longer one is refused, so commit the text and name its path in the order. The seat sees it above its
  handoff when it starts at `up` or `refresh`, and does it first. A result that says NOT delivered means the seat did
  not see it (it was refused, or was already running). Write it in the form of an order (skill `handing-over-work`): Why,
  Done when, Limits, Entry.
- **`request refresh` places the seat's staged handoffs first** (`place --seat <seat>`, in your session), as `follow`
  does. Run no `place` after it. If the placement fails, the request is still written and its output says NOT
  PLACED. The refresh then starts from the staged copy, so place that one by hand. The runner places nothing.
- **`request refresh` weighs whether the park looks wrong**, as `follow` does (section 3). It never refuses.
- **A setting for one launch** goes in three flags of `request up` or `request refresh`.
  - `--model <tier>`: `haiku`, `sonnet`, `opus` or `fable`, or a model the record declares.
  - `--effort <level>`: `low`, `medium`, `high` or `xhigh`.
  - `--compact-window <tokens>`: the auto-compact window, 100000 to 1000000. The base pins 400000, which compacts
    near 367k. `--compact-pct` is retired and refused.

  They replace the declared values for that start and nothing is saved, so the next start without them uses the
  declared ones. Only requesters in `request-override` may pass them (the default is `director-canonical`; the
  config can add names), else the request is refused naming the key. A `resume` takes none. The audit line names each one, and holds each id and name whole. An id or a name over 128 characters is refused. Its refusal's line holds the first 128, marked `id_cut` or `name_cut`, and so does the line of a withdrawn file with such an id or a name.
- `request cancel <id|name>` withdraws a request the runner has not picked up. A second request for a seat that already
  has one queued is refused.
- The runner refuses a stale request: one older than 10 minutes, even if it waits for a busy seat. It refuses more
  actions for one seat per hour than `request-limit-canonical` allows, and a start, refresh or resume once 7-day usage passes 85%. Its result and an audit line are written for each request.
  The 85% refusal holds for every requester except those in `request-any` (the default is `director-canonical`;
  the config can add names). A request from those names is never refused for
  usage.
- A stop or a refresh of a seat waits while it works, its subagent runs or its state can't be read, or is refused
  as stale. A background command holds it too until the seat has parked, except for the seat's own request. One
  typed in a terminal waits for none of these. A request for a seat a
  human prompted in the last 5 minutes waits too, unless the seat recorded its handoff after that prompt. That hold adds
  5 minutes to the stale limit.
- `refresh` starts a seat again from its handoff, and `up` starts one that is missing. Both are behind the handoff gate: a seat
  that did not park is refused. Skill `canonical-takeover` has the sequence. Never pass `--force` or `--stub` yourself.
- While the human is actively working with a seat, ask the human before you refresh or stop that seat. Actively means the
  human typed to that seat in the last 15 minutes: its `user-active` in `fleet-canonicals status`.
- **The presence mark** says which seat the human is in now, at most one. The tool reads it each time and stores no
  value. A prompt to the director moves the mark there, as the director is a seat for it. `status` shows a live mark as
  `present Nm`. `fleet-canonicals presence show` prints it, each clock start it read and each record it ignored.
  - It reads the human's typed prompts in each seat's transcript. It also reads the `set` and `clear` records that
    each requester appends to its own folder under the request root. A message from another session, a launch text,
    the line an interrupted turn writes and a compaction's resume turn are not typed prompts. The text of a
    `resume` that wakes a session still counts. Its clock starts at a typed prompt or a `set`. The mark
    ends 15 minutes after that start, or at a `clear` after it.
  - While a seat holds a live mark, `follow`, `request refresh` and `request down` for it are refused, and nothing is
    queued. The message names the seat and the mark's age. Ask again when it has ended. The runner refuses the same
    when it takes a request up, whenever it was queued, and holds none to run when the mark ends. Its 5-minute hold for
    a recent prompt stays, and acts once the mark has moved or ended.
  - `--human-ok` on those three commands passes it, from a requester in `request-any`, on the human's own word. It
    passes the handoff's `held:` line as well, and the line it prints says which it passed: the handoff line, the mark,
    or both. A `refresh` or `down` typed in a plain terminal is never refused by the mark, and prints a line.
  - **Set it when you send the human to a seat:** `fleet-canonicals presence set <seat>` (a requester in `request-any` may
    set any seat's). The tool cannot see a prompt he is typing and has not sent, so this covers the gap. A seat sets or
    clears only its own mark, and sets it once for each prompt of his. It clears it when he orders its park or says he
    leaves (skill `parking-and-handoff`). A seat's own request passes its own mark unless he typed to it after the request
    was queued.
- A seat with `canonicalAutostart: false` is not started by a bare `up`. Name it.

## 3. Follow a seat that is parking

- `fleet-canonicals follow <seat>` reads the seat's handoff for its "What follows this park" line, places the handoff,
  and queues a refresh for (1) or a stop for (2) and (3). A seat has parked when its newest staged handoff has a "What follows this park"
  line that `follow` can read; `status` alone doesn't show it. `follow <seat> --dry-run` checks that and queues nothing.
  `follow` refuses a seat that has not parked yet, and a seat whose line
  says the human is working live with it. It also refuses a seat that holds a live presence mark (section 2). Pass `--human-ok` only on
  the human's own word: it passes both.
- `follow` waits for the request's result, up to 900 s by default. A seat still working after 10 minutes gets the
  request refused as stale: follow again once it is idle. If `follow` itself times out, the request stays queued, and the
  runner serves or refuses it later. The default wait is longer than a command's 120-second limit, so run `follow` with `run_in_background: true`.
- `follow` takes `--model`, `--effort` and `--compact-window` for the refresh, as `request refresh` does. Where the
  seat's last launch carried such an override and you give none, it refuses and names the flags that keep it.
  It refuses a partial set too, and names each flag left out. To refresh on the declared values, pass
  `--drop-override` alone.
- `follow` takes `--message TEXT` or `--message-file PATH` for the refresh, as `request refresh` does. The new
  session's prompt carries it, at most 40 lines and 6,000 characters. A stop line refuses it.
- A seat's `stage` runs the configured `stage-check`, so a draft the handoffs repository would refuse at `place` is
  not staged. The refusal names the word and the line. A real word that the spelling check refuses, such as a file
  name, passes when its line ends with `<!-- codespell:ignore <word> -->`. The seat cannot edit the word list.
- `fleet-canonicals handoff --check <seat>` prints `READY` or the refusal a refresh would print. It changes nothing.
- **Before a refresh, `follow` weighs whether the park looks wrong.** It reads four signals for the seat:
  - (a) its context is under `park-early-pct` of its window (default: the high level), from the snapshot `status` reads;
  - (b) its session lasted under `park-short-minutes` (15);
  - (c) (b) holds, and held on the seat's last refresh in the audit (a refresh typed in a terminal is not there);
  - (d) its handoff says it parked at the context gate, under the high level.

  Two signals print `PARK LOOKS WRONG: <seat>: <each signal>`: (a) with (b), (a) or (b) with gate text, or (b) on two
  refreshes running. The refresh goes ahead. A served or failed refresh's audit line carries the line, and
  `fleet-wait` wakes on it once; after a failed refresh the line says the seat may have no successor. The signals warn,
  and they are not proof: every seat may write the snapshot they read. When you see it, read the seat's handoff and its
  context. A parking hook that reads the wrong window parks every seat early, so check the hook before the next
  park. A signal whose source cannot be read counts as absent.
- Skill `parking-and-handoff` has the rest.

## 4. Stop work, and end a stop

Write each stop in one place only. Both places hold above any order.

- `fleet-stop` holds a stop that a tool can obey: on everything, one repository or one tool. It has no cover for
  one seat.
- `standing-stops.md`, the coordinating session's file that opens every first prompt, holds the precautions, and a
  stop that no tool can check, such as a stop on one seat.
- Don't repeat in `standing-stops.md` what `fleet-stop` holds. Where you have to mention such a stop, name it and
  no more.

`fleet-stop start` records a stop, and `fleet-stop hold` a hold on a tool until a set time. Its help has the rules.

Name what to stop (one repository, one tool or everything) and why. Where a seat asked you for the stop, pass
`--asked-by <seat>`, so that it may end it too. Both verbs print the seats that run. The tool sends nothing. A seat that
starts during the stop is shown it.

For a stop in either record, one on a single seat included, send a message to each running seat that it reaches.

Tell the human at once. The exception is a smaller stop that a seat can fix itself, such as a broken shared tool: list that
one in the weekly report. A seat or tool that the stop does not reach keeps working.

**Who may end a stop.** Only the human ends a stop that covers every seat. The seat that asked for a smaller one may end it,
and so may the director, if it started it. The seat that looks after a shared tool may end its own hold.

- A stop or hold in `fleet-stop`: take its id from `fleet-stop list`, then run `fleet-stop end <id>`. A hold also ends by
  itself at its time. The human ends the `PAUSED` file's stop by removing the file.
- A stop in `standing-stops.md`: the director takes its line out, on the word of someone who may end it.

**Before the director role moves to another seat,** have the human end each stop on everything, or have the new director
record it again after. A stop on everything from the old director stops counting, unless it says the human was told.
`fleet-stop list` names one that isn't counted.

**A line of the record that can't be read** keeps the runner refusing. The output names the file and the line. The seat
whose folder holds it mends it. Where that seat isn't running, the human mends it by hand.

`fleet-canonicals resume-at` starts no seat under a stop on everything. After you end that stop, start the seats that
`fleet-canonicals status` names on its `resume-at HELD` line.

**A hold for a dotfiles apply** is announced ahead.

- The director sends it as a message to each running seat, at least 30 minutes before its start time. It says in a
  second message when the hold ends: once the apply's suites have ended too. It is not a `fleet-stop hold`.
  Until then it also stands in `standing-stops.md`, for a seat that starts during the hold.
- From the notice, a seat starts no builder that can't finish before the hold.
- A seat's running builders commit on their branches before the hold starts, or stage where the commit fails.
- Every suite of the private dotfiles repository runs against the base commit about to be applied, before the hold
  starts. The apply waits for that run to pass.
- A hold for a security fault or lost data starts at once.

## 5. Wait, and be woken

- A session that has no scheduling tool arms one `fleet-wait` through its Bash tool's background mode, since a background
  command that exits wakes its session:

  ```sh
  fleet-wait --heartbeat 30m
  ```

  Run it with `run_in_background: true`. The heartbeat is 55 minutes at most, because a wake after Claude Code's
  one-hour prompt cache has expired rewrites the whole context.
- At each arm, start `fleet-wait` first. When its first line is out, run `fleet-canonicals status`, and act on each
  `handoff UNPLACED` line. `fleet-wait` takes the files present at its start as known, so it never reports them.
- It exits at the earliest of the deadline or a change in the fleet, one line for each reason: a request result, a timing-slot
  request waiting on a free slot, a staged handoff, a seat that was live and is gone, a seat that passed the high or the critical context level, new
  alerts, an alerts copy that stopped or can't be read, a snapshot gone stale, and with `--ci` a CI run.
  It also exits on a park that looks wrong (section 3), once for each park. Its first line says what it watches and
  what it does not.
- The director's wait also exits for a seat idle 20 minutes with no reason, or blocked 5, and when an idle seat's
  reason ends. `idle-wake-seats` names who is told.
- A line that says a seat is at a percent of its context means the seat passed the high or the critical level. If it
  isn't parking, ask it to. `fleet-wait` is silent at the watch level, which is no reason to park.
- **The director's context bands** are three keys in the fleet-canonicals config. They are percents of a seat's
  context window. `fleet-canonicals status` flags each band. `fleet-wait` reports a seat that passes the high
  or the critical one.
  - `context-watch-pct` (default 20), the watch level: the seat starts no new subagent and no long step, and goes on
    with the work in hand. It is no reason to park, so don't ask the seat to. Send it no work that needs a new
    subagent or a long step.
  - `context-high-pct` (default 25), the high level: a park starts here. A waiting seat, one with no step and no needed
    subagent running, parks and refreshes now. A working seat finishes its current step, then parks, never mid-run.
  - `context-critical-pct` (default 35), the critical level, is the hard limit. Get a seat parked before it reaches
    this level. A seat at this level stops its step at once in a clean state, waits for no new result, and parks. If the
    human is working in the seat now, ask first. Stop every subagent; a builder commits its work first, or stages it
    where the commit fails.
  - Never refresh a seat with live delegates, since a refresh ends them. A requested one waits for them (section 2).
    When such a seat nears its context maximum, tell the human to run `/compact` in it.
  - A private layer may set its own values for these keys. The defaults hold where it sets none.
- On each wake, read its lines, sweep what they name, then arm the next one. Keep one armed at a time, and stop it
  (`TaskStop`) before you park or refresh. `fleet-wait --armed` lists what is armed.
- On each wake, also run `sandbox-route-scan --since <date>` bare, with the date of your last scan. It reads only. A finding
  means stop your own work and tell the human (a seat tells the director). Do not remove or change what it names.
- A Healthchecks check going `down` reaches the alerts copy through ntfy and wakes the wait. A check in `grace`
  sends no notification, so run `hc-status --problems` on each wake.
- `--heartbeat-only` wakes only at the deadline, for a session that other sessions' traffic should not cost a turn.
- Skill `fleet-messaging` has the hub's side of waking.

## Why is this seat idle?

Don't ask only whether a seat has work. Ask why it is idle, and whether it has nothing at all that it may work on.

A seat takes the steps before it goes idle. The director checks its reason at each wake, and before each report to the
human that calls a seat idle. When the reason doesn't hold, the director runs the steps. It thinks them through for that
seat, lifts what step 2 allows and orders the seat to do the rest. It never lands, builds or drafts in the seat's
project itself.

Section 5's context levels come first. At a level where a waiting seat parks, the seat parks and gives
its reason in its handoff.

1. **Land first.** What has the seat built and not landed, and what does each branch wait for?
   `fleet-readout unlanded` lists the pushed branches. Record a wait with
   `land waits <branch> --for "<what>" --look-again <time>`. Split off the part that
   waits for nobody, and land it as its repository or launch lines rule. Where that rule wants the director's word, ask
   for it and name the branch: that is the usual wait. The director looks first at the branches that wait on the
   director's word. It answers all of them in one message.
2. **Test the wait.** Who set it (the human, a rule, a date or the director), and does it still stand? The seat reports a
   wait whose reason or date has passed to whoever set it. Only the director lifts one, only its own, and only once that
   reason or date has passed. A wait set only to keep a planned sequence is no reason. Never lift a security stop, a wait
   that protects data or one the human set.
3. **Resequence.** Can the work behind the wait be built on a branch, or cut loose from it? Can one step of the human's
   free more if it comes earlier?
4. **Start the next agreed piece:** one already in the register's order (`INTENT.md`), the next first. A stream is
   work with its own branch. While two or more of the seat's branches wait to land, start no new stream. Take work that
   needs no new branch: a review, a design, a measurement or a fix on those branches.
5. **Prepare.** Draft the goals page or the decision that frees the most work. A goals page puts a big piece of work's aims
   to the human. At most three pages for each project wait for the human. Where three already wait, draft none.
6. **Only then is it idle.** Give a reason with four parts: the task, what it waits for, what was tried, and when to look
   again. Record it with `fleet-canonicals idle set --task --waits-for --tried --look-again`. "Waits on the human"
   alone is no reason: name the act, the question or the page that is waited for. If what it waits for can't come
   before the next morning, park with line (2) and name the return. Section 3 has the stop that follows.

A seat that stays up records the reason with that command. A seat that parks writes it in its handoff, below the line
that opens "What follows this park". The rules for that line are under the heading "What follows the park" in skill
`parking-and-handoff`. The director reads a recorded reason in `fleet-canonicals status`, or the handoff. Where it
finds no reason, it asks the idle seat.

## 6. The timing slot, and the load on a machine

- **The timing slot is held only for a timing measurement**: a timed loop, a performance sample, or any run whose
  number depends on a quiet machine. Checks, tests, builds and browser runs take no slot and run in parallel.
- `fleet-slot status` shows the holder, the queue, the last slots and the machine's load. A grant made under load says
  `GRANTED-UNDER-LOAD`.
- `fleet-slot request <holder> --minutes N --what TEXT` joins the queue. `release <holder>` ends a slot or withdraws a request.
  `grant <holder>` is for arbiters only; `fleet-slot status` names them.
- While a timing run holds the slot, heavy work that is not timed runs `fleet-slot wait -- COMMAND`: it waits for a free slot and
  a quiet machine, and never takes the slot. Reading, writing and planning never wait.
- `machine-snapshot now` shows what is loading the machine: the busiest processes, stalled tasks and sessions.
  `machine-snapshot since MINUTES` and `machine-snapshot between START END` give totals over a window. It only reads.
- Grant the slot in queue order, unless the human has set a priority.
- Before a grant, read `machine-snapshot now`. A dotfiles apply's suites keep running after the apply reports done:
  `tests/post-apply.sh` detaches them, so `apply-status` shows `post-pass` or `post-FAIL` when they end. Do not
  grant a timing run while they run.
- Give a holder an extension for a disruption it did not cause.
- **A node hold.** The director announces a hold on the CI node. Until the director releases it, seats fire nothing on
  the CI node. A hold covers a dotfiles apply on the CI node's machine with its post-apply suites, and a timing
  measurement that needs a quiet node. A queue cannot keep a window idle, and an apply during a run swaps scripts
  under a live build.

## 7. Alerts, CI runs and the last apply

- `ntfy-inbox` is the local copy of the alerts, `alert-digest` shows what is new since a reader last looked, and
  `hc-status` shows the monitored checks. A machine's own skill says what each alert asks of a session.
- `apply-status` prints this machine's dotfiles applies: the time, the instance, the event and the head. `apply-status wait
  --since <time>` blocks until each instance has a `deployed` or one is `refused`, or for 30 minutes; the apply's later
  suites may still run then. Do not hand over an apply while a machine runs a CI build.

## 8. Usage and the weekly report

- `claude-usage-report` shows where tokens went, by project, day, model and subagent. `--sessions` gives one row for each
  session, with its context, for judging when a seat should refresh. It prints counts and never transcript text.
- `fleet-readout <week|usage|fleet|closure|trend>` prints the fixed form of a readout. Each mechanical value is filled. Each
  judged value is a slot, `[judge: <what to write>]`, that you fill. `fleet-readout lint READOUT.md` checks the finished
  readout against its form. Run the verb, fill every slot, then lint.
- `fleet-readout unlanded` lists each seat's pushed branches that wait to land, and what each waits for. A branch
  already integrated into the default branch is left out. A branch another one contains is indented under it and
  does not count toward the seat's limit. It has no slots and no lint.

`fleet-readout week` has a `Sittings` section: how each seat's sittings split into start, resume, work and park, against
the week before (`claude-usage-report --phases`). It adds a ninth section for each register in the new form (an entry as a folder with `state.md`). It
compares the register at two commits: the last dated at or before the window's end, and the last dated before its start. It
prints the entries closed and opened, each with its title, and the parts finished, by id. It prints the started entries and
parts that no commit has changed in 14 days, by name only. It prints each entry outside the Now group of `INTENT.md`, not
standing, with a part or task finished in the week. For a register that changed, it prints its Now group and asks whether
Now is still right.

The section prints no count of tasks and no reason. You write the reasons for work ahead of the order, in its slot. A
register in today's form prints as before, with no eighth section. The Friction and provisional sections read both forms.
