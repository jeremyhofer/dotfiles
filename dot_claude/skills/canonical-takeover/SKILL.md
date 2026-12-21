---
name: canonical-takeover
description: Use when taking over, launching, relaunching, refreshing, resuming or closing a canonical session — running `fleet-canonicals up`/`down` (or `start`/`stop`)/`refresh`/`resume`/`dedupe`/`status`/`list`, requesting one of those from inside a sandbox (`fleet-canonicals request`, the `serve-requests` runner, a refused request's result file), declaring or changing a canonical in the fleet record (`canonical`, `canonicalLaunchModel`, `canonicalLaunchDir`, `canonicalIdentity`, `canonicalMachines`, `canonicalRemoteControl`), choosing a canonical's model, or when a canonical name resolves to the wrong session, a stale duplicate row appears in the agents view, a canonical is missing on a machine that should run it, or a session comes up on an unexpected model. Covers how a launch is composed from the record, why the model is declared rather than inherited, how a launch resolves its handoff through a pointer, the handoff freshness gate on `up`, `down` and `refresh`, the request queue's checks and who may request what, the verify-the-name-landed step, and why opening a stale row silently resumes it.
---

# Canonical takeover, launch and lifecycle

Terms used below:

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
`status` and `up` act only on what the record declares for this machine, so where it does not yet
declare a director, none is reported missing or launched; once declared, it is expected like any
canonical.

## Declaring a canonical

Each canonical's project in the record declares:

| key | meaning |
| --- | --- |
| `canonical` | the session name; unique across the record |
| `canonicalIdentity` | the phrase after "You are <name>," in the launch prompt |
| `canonicalLaunchDir` | the launch directory, relative to `FLEET_ROOT` (default `~/Devel`) |
| `canonicalLaunchModel` | the `--model` value |
| `canonicalMachines` | the machines it runs on, each as `hostname` prints it |
| `canonicalRemoteControl` | optional, `true` or `false`: launch with `--remote-control <name>`, overriding the machine's `remote-control` key in `fleet-canonicals`' config |
| `canonicalAutostart` | optional, `true` or `false`: whether a bare `up` (and `resume-at`) starts it, overriding the machine's `autostart-default` key (default `true`); `up <name>` and `up --all` start it either way, and `status` shows it down as `off (on demand)` |

`fleet-decl --check` reports a canonical declared incompletely. **"This machine" is the output of
`hostname`, matched whole and case-sensitively**, not an SSH alias or a label. Run `hostname` on the
machine before declaring it: a name that does not match makes the canonical silently unexpected
there, and `up` never launches it. A canonical's directory, name or model changes in the record,
never at a park.

## What a launch runs

`fleet-canonicals` composes every launch from the record; nothing per repository stores one. The
equivalent by hand, which is also the fallback when the tool is unavailable:

```bash
cd "$FLEET_ROOT/<canonicalLaunchDir>"
handoff=$(fleet-canonicals handoff <name>)
claude --bg -n <name> --model <canonicalLaunchModel> \
  "This session is <name>, <canonicalIdentity>. The previous session's handoff is at $handoff: read it first and resume the work it describes. Reply with one line confirming you have resumed, then begin."
```

`-n` sets the name at launch, so no rename step follows. Typed by hand, the prompt is a shell
argument: keep it to this one line. Where Remote Control is on for the canonical, the launch also
carries `--remote-control <name>` after `-n <name>`; the flag's name is optional, so it is always
given, or the prompt that follows would be taken as the name.

**No handoff path is stored in the record, and that is the point.** What changes between parks is
the handoff, and it is resolved through the pointer at launch, so a launch never quietly aims at a
path written down for an earlier sitting. A missing pointer, or one whose file is gone, launches
nothing: `up` prints `REFUSED <name>` with the reason (on `--dry-run` too), and `refresh` and `down`
refuse before stopping the session, `--force` included. Only `--stub`, which writes a new handoff,
gets past it. Read the pointer back after recording it all the same.

**On macOS, no launch over SSH.** `up`, `refresh` and `resume` refuse while `SSH_CONNECTION` is set
(`refresh` before it stops anything): an SSH login cannot read the login Keychain, and the daemon it
would start keeps that environment for every background session after it. Launch from a terminal at
the Mac, or `request` it for the request runner. A launch also exports the domain's launch fragment,
`~/.dotlocal/fleet-canonicals/launch.env`, when not over SSH; a malformed line there refuses it
(the base's `docs/reference/private-layer.md`, "Session launches").

**The model is declared, never inherited.** A launch with no `--model` inherits the account's saved
default, and running `/model` in any session and confirming the pick writes the `model` key into
`~/.claude/settings.json` for every session started afterwards. One interactive switch made for a
throwaway session would re-tier every canonical launched after it. `--model` overrides the default
for that session only, which is why the tool always passes `canonicalLaunchModel`. Change a tier
there, not with `/model`. The tier is the domain's model policy, declared per seat as `canonicalLaunchModel` in the
fleet record. Prefer an alias (`opus`, `sonnet`, a context-qualified form such as `opus[1m]`) to a dated id.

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
  Keeps the pointer and skips the check. The usual cause, a session resumed after it parked, is now
  detected from the transcript, so this should be rare. It is not the hatch when no handoff is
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

## Other lifecycle verbs

**These are the human's, run from a terminal; a session names the command and does not run it,
or, for `up`, `down`, `refresh` and `resume`, requests it** (next section).
Each acts on the list of live sessions, and inside a session's sandbox that list can be wrong: on a
machine whose sandbox could not reach the session service, every other session read as stopped, so
`up` would duplicate them and `clean` would remove their scratch roots (the base's
`docs/reference/fleet-sessions.md`, "Sandbox and permissions").

- `up [--dry-run] [name...]`: launch missing canonicals as declared. An unknown name is refused, not
  treated as "no filter".
- `down [--dry-run] <name>... | --all`: stop and delete the rows (transcripts kept, so resumable).
- `dedupe [--dry-run] [<name>]`: one session per name, keeping the newest. Exit 1 means a duplicate
  was found and not closed (its row would not delete, or it is the session running dedupe); only exit 0
  means none remain.
- `resume <name> [--dry-run] [--fork] [--prompt TEXT]`: bring a canonical back **from its own
  transcript** when it was never parked (its handoff predates the work). When it did park, use
  `refresh`, which reads the handoff. **The wake:** a stopped session is woken in place by a
  flagless `claude --bg --resume <full session UUID> "<prompt>"`, run from the directory the session
  recorded (a seat with none, or one that is gone, is refused: another directory loads another
  project's context). It continues the SAME session id with its saved launch options (model,
  `--settings`, added directories). **Any flag passed with that command starts a copy** under a new
  id that carries only the flags passed (a copy without `--model` runs without the seat's model), and
  so does a resume of a live session; so the wake passes no flag, a live seat is refused, and a new
  id coming back instead of the old one is reported as a copy and nothing is closed (exit non-zero).
  The wake is done only when the same id is listed with a process again. **`--fork`** is the
  deliberate copy: a new id, the transcript copied, carrying every option `up` passes (name, Remote
  Control, the declared model, context, a new scratch root); it closes the older rows once the copy is
  seen. A woken seat that was working in a git worktree enters it again with the `EnterWorktree`
  tool's `path` argument; the wake restores the recording directory, not the tool's worktree state.
- The scratch directories each launch creates are removed by `down`, `refresh` and `dedupe`; where
  no cleanup hook runs, `fleet-canonicals clean` sweeps the ones whose session is gone (run
  `--dry-run` first; it keeps anything it cannot prove orphaned).

## Requesting from a sandbox

Where the machine's owner has enabled the request runner (the base's
`docs/reference/fleet-sessions.md`, "Requesting a lifecycle action"), a session asks for a lifecycle
action instead of running it (the runner is a timer or LaunchAgent, or, on a Mac that cannot load
the LaunchAgent, `fleet-canonicals serve-requests --loop` in a tmux pane):

```sh
fleet-canonicals request <up|down|refresh|resume> <name> --reason '<why; the request and its result keep it, the audit line does not>'
```

It writes one file and runs nothing; the runner, outside every sandbox, checks it within a minute
and runs the plain verb, so the pre-flight and the handoff gate still apply. The outcome is in
`~/.local/state/fleet-requests/<requester>/<id>.result.json` (the path `request` prints); read it
rather than assuming success. A seat writes only its own folder there, so it requests only as itself.

- **A canonical requests only its own actions.** A request naming another canonical is refused
  unless the requester is on the config's `request-any` list (by default the director seat). Its
  own are limited too where the config's `request-own-verbs` leaves a verb out: a domain that keeps
  `refresh` and `down` with the hub has every other seat hand its park to the hub, which follows
  it. The
  requester is your session's name, read from the session; `--as` only names it where it cannot be
  read, such as a terminal, and cannot contradict it. Until a director runs, another canonical's
  action is the human's, from a terminal.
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
  it is stale. Both failures were measured on one self-refresh (2026-12-07).
- **No escape hatches.** `--force` and `--stub` are refused; a handoff the gate refuses is fixed by
  parking properly, or by the human from a terminal.
- **`resume`** runs `fleet-canonicals resume <name>` (the wake in place, above) on the canonical's
  last session, for a session that stopped without parking; `up` starts a fresh one from its
  handoff. `--message` (or `--message-file`; at most 40 lines and 6,000 characters) is accepted on it as on `up` and
  `refresh`. On `up` and `refresh` it is an order the seat sees above its handoff and does first; on `resume` it follows
  the woken session's prompt.
  A session the list still shows, in any state (an idle stop often leaves one `blocked`), is
  resumed only when no live pid record holds the name and the daemon roster
  (`~/.claude/daemon/roster.json`) lists no worker for it (the snapshot reads such a seat
  `stopped`, which the verb accepts), and the result says `done` only once the same id is listed
  with a process again; a copy under a new id is `failed`. A live process is refused, whatever its
  row says.
- Also refused: a second request for a canonical already queued, more than three actions per
  canonical (ten for the fleet) an hour, a starting verb at 85% of the 7-day window unless exempt
  or a usage override is active (`claude-usage-override status`),
  `up` or `resume` in an untrusted workspace, any verb for a name a live process holds while the
  sessions list shows no live row for it (check `live-process`: the list cannot be trusted for that
  canonical, so the human acts), and anything while `requests/PAUSED` exists.

**Never open a stale row to find out whether it is live.** Opening a listed row resumes that session,
which re-registers it under the canonical name with a rewritten start time: it then looks like a
fresh launch in `status` while carrying old context and having resolved no handoff. Compare
`fleet-canonicals status` against the id you expect, or check the transcript's size and birth time.

## Messaging

Addressing peers, what to send to whom, when not to send at all, and how to coordinate where no
cross-session messaging exists: skill `fleet-messaging`.

---

If `~/.dotlocal/skills/canonical-takeover.md` exists, read it: it is this domain's half (where the
record lives here, the machines, the model policy, and the dated incidents behind the rules). If it
does not, the generic content above is the whole picture.
