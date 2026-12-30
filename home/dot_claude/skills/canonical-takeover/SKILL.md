---
name: canonical-takeover
description: Use when taking over, launching, relaunching, refreshing, resuming or closing a canonical session — running `fleet-canonicals up`/`down` (or `start`/`stop`)/`refresh`/`resume`/`dedupe`/`status`/`list`, requesting one of those from inside a sandbox (`fleet-canonicals request`, the `serve-requests` runner, a refused request's result file), declaring or changing a canonical in the fleet record (`canonical`, `canonicalLaunchModel`, `canonicalLaunchDir`, `canonicalIdentity`, `canonicalMachines`, `canonicalRemoteControl`), choosing a canonical's model, or when a canonical name resolves to the wrong session, a stale duplicate row appears in the agents view, a canonical is missing on a machine that should run it, or a session comes up on an unexpected model. Covers how a launch is composed from the record, why the model is declared rather than inherited, how a launch resolves its handoff through a pointer, the handoff freshness gate on `up`, `down` and `refresh`, the request queue's checks and who may request what, the verify-the-name-landed step, and why opening a stale row silently resumes it.
---

# Canonical takeover, launch and lifecycle

Terms:

- **Canonical:** a long-lived, named Claude Code background session (`claude --bg`) that owns one
  project. Its identity is its **name**, not a process: whoever holds the name inherits the project,
  its authority, and anything queued to it.
- **Fleet record:** the per-repository manifest (a `mani.yaml`, default `~/Devel/mani.yaml`,
  overridden by `FLEET_RECORD`) whose `canonical*` keys declare each canonical. Base `fleet-decl`
  reads it; `fleet-canonicals` launches from it.
- **Handoff and pointer:** the dated file a successor reads first, and the per-canonical record of
  which one that is. Skill `parking-and-handoff` covers writing and recording them.
- **Director:** the standard seat that coordinates across projects (skill `fleet-messaging`'s
  hub), declared in the record like any canonical. Its name is `director-canonical` unless the
  `fleet-canonicals` config names another in `request-any`, `never-touch` and `slot-arbiter`.
  **The human:** the person who decides.

Which canonicals exist is resolved when needed, never carried as a list that can drift:
`fleet-canonicals list` (every declared canonical, what it owns, where it runs) and
`fleet-canonicals status` (one line per canonical expected on this machine; exit 0 only if all are
up). `CANONICAL_ROSTER`, when set, names a file of expected names that overrides the record's.
`status` and `up` act only on what the record declares for this machine, so an undeclared director
is neither reported missing nor launched. Once declared, it is expected like any canonical.

## Declaring a canonical

When you declare a canonical or change one in the record, read `references/declaring.md`: the
`canonical*` keys and what each sets.
**"This machine" is the output of `hostname`, matched whole and case-sensitively.** Run `hostname`
on the machine before declaring it: a name that does not match makes the canonical silently
unexpected there, and `up` never launches it. A canonical's directory, name or model changes in the
record, never at a park.

## What a launch runs

`fleet-canonicals` composes every launch from the record; nothing per repository stores one. The
handoff path is resolved through the pointer at launch. A missing pointer, or one whose file is
gone, launches nothing: `up` prints `REFUSED <name>` with the reason (on `--dry-run` too), and
`refresh` and `down` refuse before stopping the session, `--force` included. Only `--stub`, which
writes a new handoff, gets past it. Read the pointer back after recording it all the same.

**On macOS, no launch over SSH.** `up`, `refresh` and `resume` refuse while `SSH_CONNECTION` is set.
Launch from a terminal at the Mac, or `request` it.

**The model is declared, never inherited.** Change a canonical's tier in its `canonicalLaunchModel`,
not with `/model`.

When the tool is unavailable, when a launch fails or comes up on an unexpected model, or before
choosing a model, read `references/launching.md`: the launch by hand, Remote Control, the SSH
refusal, `launch.env` and the model rules.

## Takeover procedure

1. **The outgoing session parks**, with a handoff that says what follows (skill
   `parking-and-handoff`). Step 2 is for a handoff that asks for a refresh.
2. **The human runs `fleet-canonicals refresh <name>`**, from a plain terminal, another session or
   the agents view. A session runs it only outside its Bash sandbox: a launch creates a job
   directory under `~/.claude` that sandboxed Bash cannot write (`docs/reference/fleet-sessions.md`
   in the base's checkout, `chezmoi source-path`, section "Sandbox and permissions"). It pre-flights
   the declared launch before stopping anything (a name it cannot start is a name it will not stop),
   stops the outgoing session, verifies between the halves that its row really went away, then
   launches. That check is what prevents the stale duplicate row a bare launch leaves behind. A name that is not running is simply launched.

   **From inside a sandbox, request it instead** (below, "Requesting from a sandbox"), where the
   machine runs the request runner: the runner is such a terminal, outside every sandbox.

   **It refuses inside the target session.** Run there, it would die at the stop, the relaunch
   would never run, and the harness would respawn the killed worker with `--resume`: the same
   session back, start time rewritten, reporting OK, having refreshed nothing. So the outgoing
   canonical cannot refresh itself. A request for its own refresh is refused too, until the domain
   sets `allow-self-refresh = true` after measuring that the runner's refresh replaces the session
   rather than racing the harness's crash-respawn. Where it is set, the request is queued and the
   turn ended at once, on a statement (below, "Requesting your own refresh or stop").
3. **Names resolve newest-wins**, so the new session takes over the address and inherits anything
   queued to it.
4. **The new session verifies it holds the name before acting under it**: `ListAgents` where
   cross-session tools exist, otherwise `fleet-canonicals status` or `claude agents --json`. Inside
   a sandbox that cannot reach Claude Code's session service, both of those can show the session
   missing while it runs; where they do, ask the human to confirm from a terminal rather than
   concluding the launch failed.
5. **The outgoing session is closed once the successor is confirmed**, not before; `refresh` does
   this itself, and `dedupe <name>` clears a leftover (skill `parking-and-handoff`, "Closing the
   outgoing session").

**Fallback:** `/rename <name>` turns a session already running (one not launched with `-n`) into a
canonical, with the same newest-wins addressing and the same verify step.

## The handoff freshness gate

`down <name>` and `refresh <name>` refuse to end the session holding a name, and `up` refuses to
start a seat (compared against its most recent session, listed stopped or not), unless its pointer
was recorded **after that session started** (a pointer recorded in the very second it started does
not count). With several seats, `up` reports the refused one, starts the others and exits nonzero;
`refresh` runs the gate once and passes its own `--force`/`--stub` through to the launch. A pointer older than the session it replaces cannot
describe that session's work, and the successor would read it as current. Two escape hatches, which
are opposites; give at most one:

- `--stub [reason]`: the **handoff** is wrong, nothing was written for this sitting. Replaces the
  pointer with a generated "nothing to inherit" note. Destructive if a good handoff exists.
- `--force [reason]`: the **comparison** is wrong, the recorded handoff does describe this sitting.
  Keeps the pointer and skips the check. The usual cause, a session resumed after it parked, is
  detected from the transcript. It is not the hatch when no handoff is
  recorded at all: with no pointer there is nothing to keep, so `--stub` (or recording one) applies.

**`fleet-canonicals handoff --check <name>` runs this gate alone**: read-only (no hatches; nothing
written, stopped or started), from any seat's sandbox (a seat the sessions list omits is found
through its transcripts), `READY` and exit 0 or `NOT READY` with the refusal a refresh would print.
A sandboxed `refresh --dry-run` cannot stand in for it: it stops at "not in the sessions list here"
first. Before handing the human a refresh, the hub runs it on that seat and hands over only on
`READY` (skill `parking-and-handoff`, "Check it before calling it ready").

The gate also refuses a session that **kept working after its park**: more than 40 main-thread tool
calls in its transcript after the pointer's document date (subagent and sidechain calls do not count).
A seat that kept working after a park or checkpoint owes a new park; `--force` keeps the recorded one.
When a listed session's transcript cannot be read the calls cannot be counted, and the gate refuses
(naming `--force` and `--stub`) rather than skipping the count.

The gate goes by times, not by the text, so `READY` can cover an old handoff.
`fleet-canonicals --help`, under `handoff --check`, names the gaps.

`up` updates the seat's checkout before this gate, and not again before the launch. Another seat's
update can still move the checkout that holds this seat's handoff, before the session reads it.

`refresh` has a hole. It runs this gate, stops the old session, and only then updates the checkout,
with no second check. So the update can bring in handoff text that nobody checked. For a seat that is
running, `down` and then `up` checks after the update. For a seat that is not, `up` does.

## Other lifecycle verbs

**These are the human's, run from a terminal; a session names the command and does not run it,
or, for `up`, `down`, `refresh` and `resume`, requests it** (next section).
Each acts on the list of live sessions, and inside a session's sandbox that list can be wrong
(`references/lifecycle-verbs.md`).

- `up [--dry-run] [name...]`: launch missing canonicals as declared. In a sandbox it refuses before
  it acts, unless `--dry-run`: request it. A bare `up` skips a seat with autostart off
  (`canonicalAutostart`; shown `off (on demand)`). An unknown name is refused, not treated as "no
  filter".
- In a sandbox, a seat that the list omits reads `OK (from the session snapshot; ...)` when a fresh
  snapshot shows it live in one listed row. That row's own process must run it. It runs: do not
  start or delete it.
  `LIVE-UNLISTED` also means that it runs. `blocked 12m, no reason recorded` claims no open prompt.
- The request runner alerts once when it saw no usable snapshot for 10 minutes.
- For a stopped seat, `status` and `up` name what to run, by the handoff gate. It may be `refresh`,
  `resume`, or the `handoff --set` that corrects the pointer. Run the command as the line gives it.
  Outside a sandbox, a seat that the list lacks gets "retry after the next snapshot" for a refresh.
- A `refresh` with no recorded handoff names `resume`, or `init --up` for a seat that never ran.
- `down [--dry-run] <name>... | --all`: stop and delete the rows (transcripts kept, so resumable).
  `down`, `refresh`, `dedupe` and `resume --fork` refuse in a sandbox unless `--dry-run`.
- **A closing verb keeps a row whose session may still run.** It keeps it for any of these:
  - a process that refuses the signal, or outlives TERM and KILL;
  - a live process that holds the name or runs the session;
  - an unreadable pid record, where the request queue's script is installed;
  - a daemon roster that lists the session in an entry that is not stale. Stale means that nothing in
    it is a session's live process; the old parent, seen before the stop, does not count. After a
    stop, such another entry has until 5.5 seconds after the signal to go. The daemon starts a
    session again about 10 seconds after its process ended unless its row is deleted first.
- The line for a kept row says what was seen and what to do. Run the `claude rm` it names only once
  you have seen that the session does not run.
- `refresh` refuses before any signal where a live process is listed and the roster cannot be read,
  or the row has no session id. Where it signaled and did not start the seat, run the command on its
  last line. A `--force` there is for a person at a terminal, while the seat has not run since.
- With `--stub`, the recorded handoff changes only once the seat is stopped. A stub that cannot be
  written is refused before any stop.
- A row kept for a live holder stays while that process runs. It may be a working seat, so do not
  stop it to clear the row.
- `dedupe [--dry-run] [<name>]`: one session per name, keeping the newest. Exit 1 means a duplicate
  was found and not closed. Its process may still run, its row would not delete, or it is the session
  running dedupe. Only exit 0 means none remain.
- `resume <name> [--dry-run] [--fork] [--prompt TEXT]`: bring a canonical back **from its own
  transcript** when it was never parked (its handoff predates the work). When it did park, use
  `refresh`, which reads the handoff. **Any flag passed with a `claude --bg --resume` wake starts a
  copy.** Before you resume one, read `references/lifecycle-verbs.md`: the wake in place, `--fork`,
  and re-entering a worktree.
- `down`, `refresh` and `dedupe` remove a launch's scratch directories. Where no cleanup hook runs,
  `fleet-canonicals clean` sweeps the orphaned ones (`--dry-run` first).

## Requesting from a sandbox

Where the machine's owner has enabled the request runner (a timer or LaunchAgent, or
`fleet-canonicals serve-requests --loop`), a session asks for a lifecycle action instead of running it:

```sh
fleet-canonicals request <up|down|refresh|resume> <name> --reason '<why; the request and its result keep it, the audit line does not>'
```

It writes one file and runs nothing; the runner checks it within a minute, and the pre-flight and
the handoff gate still apply. The outcome is in
`~/.local/state/fleet-requests/<requester>/<id>.result.json` (the path `request` prints); read it
rather than assuming success. If no result appears, read `references/requesting.md`.

- **A canonical requests only its own actions.** A request naming another canonical is refused
  unless the requester is on the config's `request-any` list (by default the director seat). The
  config's `request-own-verbs` can limit its own too. Its own `refresh` is refused unless
  `allow-self-refresh` is set: ask a `request-any` seat. A line that advises a request says whom to
  ask where the runner would not take it from you.
- **Some names are never touched.** A canonical on `never-touch` (by default the director seat) is
  refused at `request` for every verb: its lifecycle is the human's.
- **It will not stop work in flight.** A `down` or `refresh` of a session whose listed state is
  working, or whose last transcript turn has not ended, stays queued (its result file says
  `waiting`) and is served once the turn ends, so a park's own request waits for it; after ten
  minutes it is refused as stale, and you resubmit.
- **Requesting your own refresh or stop: queue it, then end the turn on a statement.** Never wait
  on your own request: waiting keeps your session working, so the request is never served and goes
  stale. `request` returns at once, and so does `follow <your own name>`, whatever `--wait` says.
  Then end the turn without asking anything: a turn that ends on a question leaves the session
  listed `blocked`, which is not among `request-idle-states` by default, so the request waits until
  it is stale.
- **No escape hatches.** `--force` and `--stub` are refused; a handoff the gate refuses is fixed by
  parking properly, or by the human from a terminal.
- **Also refused:** a second request for a queued canonical, too many actions in an hour, and
  `requests/PAUSED`. `up` or `resume` is refused for an untrusted workspace or a live process with
  no live row. A starting verb (`up`, `refresh`, `resume`) is refused at high 7-day usage, unless
  exempt; `down` is not. When a request is refused, or before you request a `resume` or send a
  `--message`, read `references/requesting.md`.

**Never open a stale row to find out whether it is live.** Opening a listed row resumes that session,
which re-registers it under the canonical name with a rewritten start time: it then looks like a
fresh launch in `status` while carrying old context and having resolved no handoff. Compare
`fleet-canonicals status` against the id you expect, or check the transcript's size and birth time.

## Messaging

Who to message and when not to: skill `fleet-messaging`, with or without cross-session tools.

---

If `~/.dotlocal/skills/canonical-takeover.md` exists, read it: it is this domain's half (where the
record lives here, the machines, the model policy, and the dated incidents behind the rules). If it
does not, the generic content above is the whole picture.
