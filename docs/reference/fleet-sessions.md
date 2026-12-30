# Fleet sessions: roles, handoffs and setting up a machine

How a fleet of long-lived Claude Code sessions hands work from one session to the next, where every
file involved lives, what each session's Bash sandbox must be allowed to write, and how to set it
all up on a new machine. The tool is `fleet-canonicals` (`fleet-canonicals --help` lists every verb
and setting). The procedures it serves are skills: `parking-and-handoff` (ending a sitting),
`canonical-takeover` (launching and closing sessions), `fleet-messaging` (coordinating, with or
without cross-session messaging).

## Terms

- **Canonical:** a long-lived, named background session (`claude --bg -n <name>`) that owns one
  project. Its identity is the name, not the process: whoever holds the name inherits the project and
  anything queued to it. Names resolve newest-wins.
- **Fleet record:** the repository manifest (`~/Devel/mani.yaml`, read through `fleet-decl`) whose
  `canonical*` keys declare each canonical ([`fleet-manifest.md`](fleet-manifest.md)). A canonical
  exists because the record declares it, and runs on a machine because the record names that machine.
- **Director:** the standard coordinating seat, on every machine: the canonical that coordinates
  across projects and makes the one consolidated ask to the human (skill `fleet-messaging`'s hub),
  may request any canonical's lifecycle action, and grants the timing slot (`fleet-slot`). It is
  declared in the fleet record like any canonical. Its name is `director-canonical`, the default of
  the config keys `request-any`, `never-touch` and `slot-arbiter`; a domain that names it otherwise
  sets those keys. No tool needs it running: "Before a director runs" says what applies until then.
- **Hub:** on this page, the one canonical that can write the handoffs repository and runs `place`
  (below), named by the `hub` config key. Usually it is the director; a domain may give placing to
  another seat, and then this page's hub is the placing one. With no `hub` set, or none running, the
  human places.
- **The human:** the person who decides, approves, and runs the verbs that start and stop sessions.
- **Handoff:** a markdown file that tells a cold successor session what it needs to continue. Each
  seat has one, `<handoffs>/<seat>.md`, and a new handoff replaces it: Git history is the chain.
  Handoffs placed before that stay under their dated names, and a pointer that names one still
  resolves.
- **Pointer:** a small per-canonical file recording which handoff that canonical's next launch reads.
- **Staging:** a machine-local directory where a canonical that cannot write the handoffs repository
  leaves its handoff. **Placing** copies staged handoffs into the handoffs repository and repoints
  their pointers.
- **`$FLEET_STATE`:** the tool's state directory, default `~/.local/state/fleet-canonicals`
  (`$XDG_STATE_HOME/fleet-canonicals` where that variable is set).

## Roles

| Role | Writes | Never writes |
| --- | --- | --- |
| A canonical | its own project, its own scratch, and through the tool its pointer and staged handoffs in `$FLEET_STATE` | the handoffs repository, another project, another canonical's pointer |
| The hub | as a canonical, plus the handoffs repository (its own handoff, and placed ones) and, through `place`, the pointers of the handoffs it places | another project |
| The human | everything; also runs the session verbs (`up`, `refresh`, `down`, `dedupe`, `resume`, `clean`) from a plain terminal, and carries messages where sessions cannot message | |

**Why only the hub writes the handoffs repository.** A canonical's sandbox grants its own checkout,
not a shared one. One writer also means one session commits there, and placing is a checked step:
when placement was a hand copy, one placement left two dangling links between handoffs, one of them
on a live pointer. `place` is one checked step: it commits each handoff on its own and refuses one
that would overwrite uncommitted work.

### Before a director runs

A new machine runs sessions before its fleet record declares a director, and a declared director
may not be up yet. No tool refuses, waits on it, launches it or reports it missing on that account:

| The director's part | Until one runs |
| --- | --- |
| placing handoffs, where `hub` names it | canonicals stage as usual and each successor reads its staged copy; the human, or any session that can write the handoffs repository, runs `place`; `status`'s `handoff UNPLACED` lines are the reminder |
| granting the timing slot | with `slot-arbiter` unset and no director declared for this machine, `fleet-slot` has no arbiter and goes first come, first served: a request on a free slot takes it, and a release passes the slot to the next in the queue (recorded `first-come`); a waiting session watches `fleet-slot check`. A director that is declared but not running is still the arbiter: requests queue for it, and the human starts it (`fleet-canonicals up`) or grants from a terminal with `fleet-slot grant <holder> --as <arbiter>`. Every grant records the machine's load at that moment (`grant_load`), and `fleet-slot status` marks a slot granted under load; it is a report, never a refusal |
| requesting another canonical's lifecycle action (`request-any`) | each canonical requests its own; another's is the human's, from a terminal |
| taking cross-project asks | the session asks the human itself, marked cross-project, and writes the ask into its handoff (skill `fleet-messaging`) |

**Write the standing stops before the first launch.** Every seat's first prompt opens with the
director's `standing-stops.md` ("The standing stops"). While that file is missing, a seat is told
that the stops could not be read, and to ask the director before any work. No director has to run
for you to write it: [`starting-an-organization.md`](starting-an-organization.md) has the command.

`status` and `up` act only on what the record declares for this machine, so an undeclared director
is neither reported nor launched. Once declared, it is a canonical like any other: `status` reports
it `MISSING`, exit 1, until it is up.

## On-demand seats

A bare `up` starts every missing canonical unless the record or the config says otherwise. A seat
that should start only when someone asks sets `canonicalAutostart: false` in its fleet-record entry
(`docs/reference/fleet-manifest.md`); a machine that wants the opposite default sets
`autostart-default = false` in the config (table above) and marks each critical seat
`canonicalAutostart: true`. With neither set, every seat autostarts.

- `up` with no names starts the missing seats that autostart and prints a `skipped` line for each
  on-demand one. `up <name>...` starts the named seats whatever their key. `up --all` starts every
  missing seat. Names together with `--all` are refused.
- For a stopped seat, `status` and `up` say what to run. They run the handoff gate that `refresh`
  runs, which writes nothing.
  - It passes: `refresh`.
  - It refuses: `resume`, where there is a transcript to resume. For a seat with `canonicalMcpConfig` the
    line names `resume --fork` instead.
  - The pointer is wrong (its file is gone, or a newer handoff exists): the line names the `handoff
    --set` that records the right one.
  - It cannot make its comparison (no session start, document date or transcript): `resume`,
    `refresh --force`, or both, and when each is right.
  - In a sandbox, the command is the `request` form.
  - Outside a sandbox, a seat that the list lacks cannot be refreshed until the next snapshot. The
    line says to retry then. A `refresh` or `down` refused for such a seat says the same.
- A line that advises a request fits its reader. It asks the queue's own checks who may ask.
  - A plain terminal gets the command with `--as`.
  - A session that the runner would not take it from is told whom to ask.
  - Where no one may ask, as for a `never-touch` seat, it says that no request serves.
- `status` prints a down on-demand seat as `off (on demand)` and counts it healthy: the exit status
  and the health check read only `MISSING`, `DUPLICATE`, `LIVE-UNLISTED`, `UNKNOWN`, `LISTED-STOPPED` and
  `STARTING` as unhealthy. A live
  on-demand seat is `OK`.
- Nothing acts on seats without naming them and starts an off one: `resume-at` runs a bare `up` after
  a usage reset and so skips it (under a stop on everything it starts none, "The standing stops"); `refresh`, `resume` and every queued request take a name. `dedupe`,
  `down --all`, `clean` and `wait-for-reset` start nothing, so they are unchanged.

## The lines a seat loads

A seat whose entry in the fleet record gives it a `canonicalRole` loads a short text for that role, filled in from the
fleet record. `up`, `refresh` and `resume --fork` compose it at each launch. Claude Code takes one
`--append-system-prompt-file`, so the launcher writes one file. It holds the role's lines, then the
seat's `canonicalDuties` file. A seat's own text goes in that file, ten lines at most.

The file is `$FLEET_STATE/seat-lines/<name>.md`, not the launch's scratch root. A scratch root belongs to
one launch and goes with its session. This file is one per seat, and only that seat's next launch
replaces it, so it is still there while the session lives. A `claude` without the flag is told the
file's path in its first prompt.

The text is a data file, `~/.local/share/fleet-canonicals/seat-lines.md`; `FLEET_SEAT_LINES` names
another. It has one section for each of five roles, and the lines 5 to 7 that every role but the
director and the assistant shares. Those two have their own lines 1 to 7. The launcher fills each `<...>` from the record. It refuses the launch, naming the seat
and the key, when a value is missing or unreadable or a placeholder is left.

The `independent` role loads none of these lines and is not managed. The `assistant` role is a seat whose owner
drives its project. The owner alone orders its work. The director may set its standards, and may refresh, start or
stop it, but never orders what it builds. It has no program manager: a launch of one with a `canonicalManager` is
refused. A record where no seat has a role launches every seat as it always did. In a record with roles, `fleet-canonicals list` also shows each
seat's role, its program manager and the repositories it may write. A builder seat's line ends with
"Ask `<program manager>` for changes here". Setting up a seat: [`setting-up-a-seat.md`](setting-up-a-seat.md).

## The standing stops

Each stop is written in one place only. Both places hold above any order.

- `fleet-stop` holds a stop that a tool can obey: on everything, one repository or one tool. It has no
  cover for one seat.
- `standing-stops.md` holds the precautions, and a stop that no tool can check, such as a stop on one
  seat. It doesn't repeat what `fleet-stop` holds. Where it has to mention such a stop, it names the
  stop and no more.

A message that carries a stop is no proof that a seat has it, so the launch carries both: the stops
`fleet-stop` holds as a list, and `standing-stops.md` as it stands. The director keeps that file in
its own request folder (`$FLEET_REQUESTS/<director>/`). The director is the seat whose
`canonicalRole` is `director`.

`fleet-canonicals` reads the file at every start, refresh, resume and ad hoc launch, so a change needs
no apply. Its text opens the first prompt, above any order, handoff or task. It stands as written,
between a BEGIN and an END line. Both carry a random code drawn for that start. So neither a line of
the file nor a text below the block can end it early. A running session does not reread it: send it a
new stop by message.

The size of the file stops no start:

- Over 16,000 bytes, the output of the start has one warning line with the size. The seat is told
  nothing of it.
- The whole prompt is one argument of `claude`, of at most 131,071 bytes, the most Linux takes for one.
  Where the prompt would be longer, the file's path stands for its text. The seat is told to read all of
  the file before any other work, and the stops hold as before. The warning line says so.
- Only the first 131,072 bytes of the file are read, so a huge file does not hang a start. A longer file
  goes by its path, a blank one too: it isn't called empty. A NUL byte or a byte that is not UTF-8 past
  that point is not found.

With nothing to hold, the file says so. The prompt says that the stops could not be read when the file is:

- missing, empty or unreadable;
- not a plain file (a symbolic link, a FIFO, a folder);
- not UTF-8, or holding a NUL byte.

The notice then says what to do before any work. A seat is told to ask the director. The director's
own launch says to write the file again, and to ask the human. The launch goes on in each case.

The same notice appears, and says to ask the human, when the record names no one director: it has
other roles but no director, it has two, or it cannot be read. A record with no `canonicalRole`, or
only `independent` ones, has no director, and its launches carry nothing.

Another seat cannot write the file. Its sandbox may write only its own request folder, and its
settings deny its file tools the director's ("Requesting a lifecycle action"). A command that the
sandbox excludes runs outside that bound.

A line of a seat's `stops.jsonl` that can't be read keeps `fleet-stop check` from exiting 0, and the
runner refusing. So does a line with no `by`, or no `kind` that this version of the tool knows. The
output names the file and the line. The seat whose folder holds it mends it. Where that seat isn't
running, the human mends it by hand, since no request can start it then.

A link under a seat's folder name, whatever it leads to, has the same effect. So has a request root
that can be listed but not entered. The human mends both, since a seat's sandbox can't write the root.

When the director role moves to another seat, a stop on everything that the old director recorded
without `--told-jeremy` stops counting:

1. Before the role moves, the human ends each stop on everything (`fleet-stop list` shows them).
2. If a stop must stay on, the new director records it again after the role moves.

`fleet-stop list` and `check` name a stop on everything that isn't counted, with who recorded it.

Under a stop on everything, or while the record of stops can't be read, `resume-at` starts no seat.
It names the stop and the seats in its log, and by the alert hook (`~/.config/dotfiles/alert`) where
the machine has one. Where that hook exits 3, the log says that no phone alert went out.
`status` names those seats on a `resume-at HELD` line until they run. Ending the
stop starts nothing: start them with `fleet-canonicals up`.

While the fleet record can't be read, or `hostname` can't tell the machine's name, `status` keeps
every name on that line and says so. `resume-at` then can't tell which seats wait: its log and alert
say that, and it adds no name to the line.

## Where every file lives

| Path | Written by | Holds | Backed up |
| --- | --- | --- | --- |
| `~/.config/fleet-canonicals/config` | the private layer | the five settings below, the request queue's keys, and `fleet-slot`'s `slot-arbiter` ("Before a director runs") | with the private layer |
| `$FLEET_STATE/<name>.handoff` | `handoff --set`, `stage`, `place`, `--stub` | the pointer: the handoff's absolute path, then `# set-at <epoch seconds>` | no |
| `$FLEET_STATE/handoff-staging/YYYY-MM-DD-HHMM-<name>-park.md` (or `-checkpoint.md`) | `stage` | staged handoffs; `place` removes one only when its content is in a commit of the placed copy and no pointer or `OLDER-IN-FORCE` line names it | no |
| `$FLEET_STATE/<name>.follows` | `stage` (a park) | the draft's "What follows this park" line, replaced by each park; `status` shows it beside the seat while it is stopped | no |
| `$FLEET_STATE/stub-handoffs/YYYY-MM-DD-HHMMSS-<name>-stub.md` | `down`/`refresh --stub` | a generated "nothing to inherit" handoff; never placed | no |
| `$FLEET_STATE/<name>.launches` (`adhoc.launches` for every ad hoc session) | `up`, `start`, `init`, `refresh`, `adhoc`, `resume --fork` without `--prompt` | a SHA-256 of each launch text, the last 5 (20 for ad hoc); mode 0600; the presence mark reads it | no |
| `$FLEET_REQUESTS/<requester>/<id>.request.json` (default `~/.local/state/fleet-requests`) | `request` (written to a temp file, then renamed) | a queued lifecycle request: `id`, `time` (epoch seconds), `verb`, `name`, `reason`, `requester`. The folder is the requester: a seat may write only its own (its `--settings`, at launch), and a `requester` field naming anyone else is refused as forged | no |
| `$FLEET_REQUESTS/<requester>/<id>.running.json`, `<id>.served.json`, `<id>.cancelled.json` | `serve-requests`; `request cancel` | the same request, while its verb runs, once it is done with, or once withdrawn; removed after seven days | no |
| `$FLEET_REQUESTS/<requester>/<id>.result.json` | `serve-requests`; `request cancel` | the outcome (`done`, `failed`, `refused` or `cancelled`), the check that refused it, the verb's output; or `waiting`, with the time the wait began, while a request for a working session stays queued; removed after seven days | no |
| `$FLEET_REQUESTS/<director>/standing-stops.md` | the director | the precautions, and the stops no tool can check, that every launch's first prompt shows ("The standing stops") | no |
| `$FLEET_REQUESTS/PAUSED` | the human | while it exists, the runner refuses every request | no |
| `$FLEET_REQUESTS/<writer>/stops.jsonl` | `fleet-stop` | the stops and holds that writer started or ended, appended and never rewritten. A seat's start text lists those that are on. Under a stop on everything, or while a record or a line of one can't be read, the runner serves `down` and refuses every other verb, and `resume-at` starts no seat | no |
| `$FLEET_REQUESTS/<writer>/left.jsonl` | `leave`; the launcher, after a launch that succeeded or a `resume` that saw the woken session run | the messages that writer left. In a seat's own folder, also which messages the launcher showed the seat | no |
| `$FLEET_STATE/resume-held` | `resume-at`; `status` and each launch take names out | the seats `resume-at` did not start under a stop on everything, until they run | no |
| `$FLEET_REQUESTS/audit.jsonl` | `serve-requests` | one line per served or withdrawn request; the rate limits are counted from it. A line holds the id, verb, name and requester, never the reason (the request and its result keep that). Its id and name are never cut, and its other free-text fields are cut to 128 characters. Intake refuses an id or a name over 128. That refusal's line holds the first 128, and so does the line of a withdrawn file with such an id, or with such a name (a short-id request a seat wrote by hand). Each is marked `id_cut` or `name_cut`, with the whole text's sha256. In the root, which no seat may write, so a grant to write a request is not one to rewrite the history. Until 2026-12-05 it was `$FLEET_STATE/requests-audit.jsonl`, which the first pass copies here | no |
| `$FLEET_STATE/seat-lines/<name>.md` | each launch of a seat that has role lines or duties | the one file handed to `claude` as `--append-system-prompt-file`: role lines, then duties | no |
| `~/.local/share/fleet-canonicals/seat-lines.md` | the apply | the text of the role lines, with its `<...>` placeholders | with the dotfiles |
| `$FLEET_STATE/<name>.tmproot` | each launch | the path of that launch's scratch root | no |
| `/tmp/c-<short>-XXXXXX` (`$FLEET_TMPROOT_PREFIX`) | each launch | the session's scratch root, passed as `CLAUDE_CODE_TMPDIR`; the session's `$TMPDIR` is `<root>/claude-<uid>`. `<short>` is the name without `-canonical`, cut to 8 characters, because a longer root is silently replaced by the shared default | no |
| the `handoffs` directory | the hub, `place` | committed handoffs | with its repository |
| `~/.claude/projects/` | Claude Code | transcripts; the tool only reads them, to find a resumed session's true start | no |
| `~/.claude/` (job directories, session rows) | the `claude` CLI that the tool calls to launch (`--bg`), delete a row (`rm`) and wake (`attach`) | Claude Code's own state | no |
| `~/.local/state/fleet-exchange/` | sessions passing a file to another session | one-off hand-offs; not used by the tool. On Linux the base ages each file out after 7 days unwritten; on macOS it installs no such rule | no |

The settings in the config file, each overridable by an environment variable for one run:

| Key | Variable | Meaning | Unset |
| --- | --- | --- | --- |
| `handoffs` | `FLEET_HANDOFFS_DIR` | where `place` copies staged handoffs | `place` refuses; `status` skips its unplaced check |
| `handoffs-search` | `FLEET_HANDOFFS_SEARCH` | the tree searched for a placed copy | the `handoffs` directory |
| `handoffs-repo` | `FLEET_HANDOFFS_REPO` | the checkout that holds `handoffs`, the only one that git is asked about; only this key protects against a `.git` planted in `handoffs-search` | the nearest folder with a `.git`, from `handoffs-search` upward |
| `hub` | `FLEET_HUB` | the session that places; `stage` names it in its output | not named |
| `remote-control` | `FLEET_REMOTE_CONTROL` | `true`: `up`, `refresh` and `resume --fork` launch each canonical with `--remote-control <name>`, so it is reachable from the Claude app under its name; a canonical's manifest `canonicalRemoteControl` overrides it. A queued `resume` runs `claude respawn <id>`, which takes no other argument (Claude Code 2.1.319); whether a respawned session keeps Remote Control is unmeasured | `false`: no Remote Control |
| `autostart-default` | `FLEET_AUTOSTART_DEFAULT` | `true` or `false`: whether a bare `up` (and `resume-at`) starts a canonical whose fleet-record entry sets no `canonicalAutostart`. A value other than true or false is reported and treated as true, so a typo never keeps a critical seat down | `true`: every canonical autostarts, as before the key existed |
| `place-commit` | `FLEET_PLACE_COMMIT` | `true`: `place` commits the files it placed, and only those, in the repository holding `handoffs`; it never pushes | `false`: copies only |
| `stage-check` | `FLEET_STAGE_CHECK` | an executable `stage` runs as `<check> <draft>` before staging. `<draft>` is a private copy of the bytes to be staged, under the draft's file name. A non-zero exit refuses the draft and prints the check's output. Point it at a script that runs the handoffs repository's blocking commit gates on the draft. Then a draft that `place`'s commit would refuse is refused while its author can fix it. One that is not an executable file refuses every `stage` | no check |

The request queue's keys (no variable overrides them; names are space- or comma-separated, and a
key set to nothing is an empty list, not the default):

| Key | Default | Meaning |
| --- | --- | --- |
| `request-max-age` | `600` | seconds after which a queued request is refused as stale |
| `request-limit-canonical` | `3` | lifecycle actions (run, whether they succeeded or failed) per canonical in a rolling hour |
| `request-limit-fleet` | `auto` | the same, for every canonical together; `auto` is max(10, 2 × the seats the record declares for this machine), so one refresh round plus one recovery per seat fits |
| `request-usage-threshold` | `85` | the 7-day usage percent at which `up`, `refresh`, `resume` and `init` are refused, unless a usage override is active (`claude-usage-override`) |
| `request-usage-exempt` | none | canonicals that may still be started above the threshold (a `request-any` requester's requests are never held by it) |
| `request-any` | `director-canonical` | requesters who may request any canonical's action; everyone else, only their own |
| `never-touch` | `director-canonical` | canonicals the queue never acts on, for any verb, whoever asks; refused at `request` too |
| `allow-self-refresh` | `false` | `true` lets a canonical request its own `refresh` (see "Requesting a lifecycle action") |
| `request-own-verbs` | `up down refresh resume init` | the verbs a canonical outside `request-any` may request for itself; one left out is refused at `request` and by the runner, so only a `request-any` requester may ask it for that seat (see "Letting a coordinating seat refresh itself") |
| `request-idle-states` | `done,idle,waiting` | the `claude agents --json` states that do not count as working; any other state refuses a stop |
| `request-adhoc-max` | `3` | ad hoc sessions (`request adhoc`, below) live at once; the next is refused at it. `none` or empty sets no cap; `0` refuses every one |

## Why an idle session stops

Claude Code's background-session daemon retires a session that has sat idle for about 60 minutes.
The daemon log, `~/.claude/daemon.log`, records each one as a line like
`[bg] bg retire <session-id>: idle-prompt, idle 60m`. Find them with
`rg -n 'bg retire' ~/.claude/daemon.log`.

Measured 2026-12-11 on one workstation, Claude Code 2.1.346: the log holds 466 such lines, from
2026-09-02 to 2026-12-08. Every figure below is that log's, not a documented guarantee.

- **The threshold** is 60 minutes. Every retirement that logs minutes shows 60 to 118, and 60 or 61
  in nearly all of them. A figure in hours (up to 70h) appears when the daemon had not been running
  to act earlier, such as across a sleep.
- **The reason** after the id is one of three: `idle-prompt` (183 lines, a session waiting at its
  prompt), `settled` (235, a session whose job had finished) and `stale-spare` (48, a spare
  session). The line that follows is usually `bg settled <id> (done)`, after which the session is
  listed `done`.
- **What exempts a session is not known.** The log has no line naming an exemption (no `attached`,
  `pinned` or `keep` wording), and the retired set cannot be compared with the sessions that
  survived. Unverified: that attaching to a session, or recent input, resets the clock.
- **Pinning is untried.** `claude --help` and `claude agents --help` (2.1.346) show no pin option.
  It is reported, and was not tried here, that `Ctrl+T` in `claude agents` pins a session. Nothing
  in this repository depends on it. A keep-alive in the fleet tooling is not built (see "Requesting
  a lifecycle action").

A retired session's process is gone and its in-flight context with it. The fleet tooling sees a
session listed `done`, or left `blocked` with no process behind it, and `resume` brings it back
from its transcript, not from what it was holding. So a seat's handoff must be current at every
checkpoint, not only at a planned park: the handoff is the one thing a retirement leaves intact
("The handoff lifecycle", next).

## The handoff lifecycle

**Why a pointer, not "the newest file".** Deriving the newest handoff from the disk was tried and
failed: two handoffs sharing a date sorted wrong, modification time was right only on the machine
that wrote them, and most file names carry no canonical's name. A path written into a launch script
inside the checkout failed worse: the update was a write a sandbox can refuse, and the launch then
quietly read the previous handoff. The pointer sits outside every repository and is set
explicitly. Its `set-at` stamp also lets `down` and `refresh` refuse to end a session whose
recorded handoff is older than the session, since that handoff cannot describe its work.
`handoff --check <name>` runs that gate alone, read-only and from inside a sandbox, so a seat can
confirm its handoff passes before calling it ready (skill `parking-and-handoff`).

**A seat that has never launched has no handoff to point at**, so `up` refuses it like any other
seat without one. `fleet-canonicals init <name>` is the way in: it requires the seat fully declared
for this machine with no `fleet-decl --check` finding on its project, refuses a name that has a pointer or a
transcript under its launch directory (a seat that has run has a real handoff somewhere, and a
generated one would hide it), then writes a first-launch handoff from the record into the stub
directory, records the pointer, and with `--up` launches.

A `refresh` of a seat with no recorded handoff is refused, and never starts it. The refusal names
`resume` for a seat that has run: the listing shows it, or a transcript names it. Else it names
`init --up`.

A seat set up from a written kickoff, recorded with `handoff --set` before its first launch, has a
pointer, so plain `init` refuses it, and the launch gate passes a seat with no transcript only on
the first-launch handoff `init` writes. `init --handoff <kickoff> <name>` is the way in for that
seat: the kickoff must be a file a launch could name (inside a handoff tree, and committed where it
sits in git), a pointer already naming that same file is accepted, and the first-launch handoff
tells the successor to read the kickoff first. A pointer naming any other file is still refused.
From inside a sandbox, `request init <name> --handoff <kickoff>` carries the path to the runner;
`up --force` would also start the seat, but only from a terminal, since the queue refuses it.

### What a seat can reach: `access`

The record's `canonicalWrites` (project names) and `canonicalData` (directories) become part of a seat's
launch settings. Claude Code merges lists across settings layers, so a launch can't shrink a shared grant
by listing less. Only a deny subtracts, and a deny beats every allow. The sandbox binds Bash only; the `Edit`
and `Write` tools ignore it and need a `permissions.deny` rule. So a launch does this for seat S:

- It adds each folder S writes to `permissions.additionalDirectories` and `sandbox.filesystem.allowWrite`. The
  launch directory needs no entry. A folder that does not exist on this machine is left out of both.
- It refuses each repository and data folder the record gives to another seat in two lists:
  `sandbox.filesystem.denyWrite` (for Bash) and `permissions.deny` as `Edit(//abs/path/**)` (for the file tools).
  A missing path stays in the `Edit` denies only, since the sandbox makes a placeholder for a path it denies.
  So does a path on a network mount (read from `/proc/self/mounts` and `/etc/fstab`). Claude Code looks up
  each listed folder before each command, so a server that is away would hold up every seat. No list lets a
  command write such a path. Where a folder S writes holds it, it stays in both lists.
- It never refuses the repository that holds S's own launch directory, because a coordinating seat may start in
  another seat's repository.
- In each repository S writes it refuses `.git/hooks` and `.git/config` the same two ways. It does this also for
  a launch directory that is itself listed, since that changes nothing else. It does it too for a repository
  that another seat may write and that holds S's launch directory. A repository that no seat lists gets no
  such refusal, even when S starts in it.
- It refuses the file tools `.claude/settings.json`, `.claude/settings.local.json` and `.mcp.json`, from which
  Claude Code starts programs outside the sandbox. The rules cover each repository S writes, S's launch
  directory and the repository that holds it, so a coordinating seat gets them too. They hold where the file
  does not exist yet, since making it is the risk. A person changes such a file from a terminal, or the
  private layer's apply writes it ([`sandbox-grants.md`](sandbox-grants.md#files-that-start-outside-the-sandbox)).
- It refuses the launch, naming both paths, when a refusal would close a folder S writes, or S's own launch
  directory.
- It refuses the launch, naming S, the write folder and the live-data path, when a folder S writes (a
  `canonicalData` path, a `canonicalWrites` repository, an `allowWrite` path of its launch file, or its launch
  directory, which needs no entry) equals a `liveDataPaths` path of any project or lies inside one. Every session's settings deny reading and writing a
  live-data path, and the sandbox leaves a folder that is also granted for writing readable. Paths are compared
  as places (`~` expanded; a trailing slash, `.` or `..` changes nothing), as written and with every symlink
  resolved where the path exists; an overlap in either counts. On macOS a path also matches one that differs
  from it only in case, since its file system ignores case by default. Linux compares case exactly. A glob `allowWrite` entry is matched as text
  against the live-data path and its ancestors, never expanded on the disk, and refused when it can match a
  live-data path or one inside it (a trailing `/**` is the folder before it). It also refuses when
  `fleet-decl --live-data-paths` cannot read the record (exit 2); exit 1, none declared, refuses nothing. A write
  folder or glob that contains a live-data path is not refused, and `access` prints a note for each such pair.
  `fleet-decl --check` reports a `canonicalData` or `canonicalWrites` overlap as `[liveDataPaths-overlap]`, on
  macOS without regard to case too, taking that decision from `fleet-canonicals`. Every
  verb that starts a seat (`up`, `init`, `refresh`, `resume`, a queued request) comes through this one check.
- It appends all of this to the seat's launch file and the request-queue grants, and replaces nothing. A record in
  which no seat declares either key gives the settings it gave before.

A record's top-level `canonicalDefaults:` map supplies values that a seat's entry leaves out, the launch
model and the machines among them. A default manager goes to no director, program-manager, assistant or
independent seat, nor to the manager itself. Default register and decision records go to builder seats only. A project
seat that takes a default manager is told that the manager gives it orders. A YAML null in the seat's entry
opts it out. A default `canonicalBgIsolation: none` applies to every seat that takes it. The keys the map
takes are in [`fleet-manifest.md`](fleet-manifest.md#values-every-seat-shares-canonicaldefaults). `access`
and every launch read the entry with them.

A seat's `canonicalBgIsolation` (`none` or `worktree`) goes into the same settings as
`worktree.bgIsolation`, over the launch file's value; the file's other `worktree` keys stay. It is no grant, so
`access` does not print it, but `access` refuses a value that a launch would refuse. A dry run prints it:
`fleet-canonicals up --dry-run <name>` has a line `background isolation` where the record sets one.

`fleet-canonicals access <name>` prints this for any declared seat, from the same function the launch uses:
the writable folders, what is refused in each way, the commands outside the sandbox, the network hosts and the
allow rules, each with its source (the record, the seat's launch file, the queue, or the launcher). It then shows
apart what a launch does not pass: the grants in `~/.claude/settings.json` (`FLEET_USER_SETTINGS` moves it) and
in the launch directory's and its repository root's `.claude/settings.local.json` and `.claude/settings.json`.
`init --dry-run <name>` prints the same first, even for a seat it then refuses because the seat has run before.

`access --all --save <file>` writes every declared seat's access, shared grants included, as JSON. The file
carries `version` 2 and the home folder its `~` means. A version 1 file, from the earlier `--save`, is still read.

`access --compare <before> <after> [--verbose]` compares each seat's whole reach: what its launch passes, the
settings files of its launch directory and repository, and the shared user settings, taken together. It prints
the gains first, one line for each place or rule, each with where it comes from. The rules it applies:

- **Moves.** A grant that only moved between those sources is no gain. Moves are counted in one line.
- **Places.** Paths are compared as places. `~`, an absolute path, `//x` and a trailing slash are the same
  place. A folder inside one the seat could already write adds nothing. A folder that widens to its parent is a gain.
- **Refusals in force.** A deny beats an allow in every source. A sandbox folder (`allowWrite`) that a refusal
  covers is shown as "granted, and refused by <source>" and is no gain. When the refusal goes away, the write
  it uncovers is a gain.
- **Two powers.** Commands through the sandbox (`allowWrite`) and the file tools without asking (an added
  directory, or an `Edit` or `Write` allow rule) are gained apart. A seat whose commands could write a folder
  and whose file tools now may edit it gets one small line that says so.
- **Refusals that go away.** One is a gain only when something in the new reach covers its place, or the file
  tools could reach it. One that moved between sources, or that a wider refusal now covers, is neither.
- **Counts.** Refusals added and grants dropped are counted for each seat in one line. `--verbose` lists them.
- **Doubt.** A glob, an unanchored rule or anything else it cannot place is reported as a gain.

A new command, host or allow rule is a gain, and so is a deny rule that went away. A new seat is a gain, and a
gone seat is shown. A gain from the shared user settings alone that reaches every seat is printed once, first.
It exits 1 when anything gained, 0 when nothing did, and 2 when a file can't be read or has a version it does
not know. Run it before and after a change to the record, a launch file or the shared settings.

**What it cannot see:** the managed settings an administrator sets, the sandbox's built-in write allowances, hooks,
plugins and environment variables, a rule added in a running session, and the settings files of directories other
than the launch directory and its repository root.

### The hub's own handoff

1. Read the current pointer: `fleet-canonicals handoff <hub>` prints the file the hub started from.
2. Write `<handoffs>/<hub>.md`, replacing the one before, with a header stamp (`**Parked <date> <time>
   <zone>.**`) and the "What follows this park" line.
3. Commit it in the handoffs repository; push as that repository's policy allows. Git keeps the
   one it replaced.
4. Record it: `fleet-canonicals handoff <hub> --set <handoffs>/<hub>.md`. Type the path; `--set`
   checks only that the file exists, so a glob that matches several records the wrong one silently.
5. Read it back: `fleet-canonicals handoff <hub>` must print that path.
6. The human runs `fleet-canonicals refresh <hub>` from a terminal. `refresh` refuses inside the
   session it would stop, because the stop would kill the command before its relaunch.

### A peer's handoff

1. Read the current pointer: `fleet-canonicals handoff <name>`.
2. Write a draft anywhere the session can write, normally `$TMPDIR/handoff.md`, with the header
   stamp. Say in it that the handoff is staged and not yet placed.
3. Stage it: `fleet-canonicals stage <name> "$TMPDIR/handoff.md"` (add `--kind checkpoint` for a
   checkpoint). The tool copies it to `$FLEET_STATE/handoff-staging/<stamp>-<name>-park.md`, points
   `<name>` at that copy with a fresh `set-at`, and prints `staged`, `pointer` and `place it with`
   lines. It never overwrites a staged file, and asks for no line naming the handoff it replaces.
   It refuses a draft that is not in the handoff form, listing every problem at once: each part named in `forms.handoff.parts` must be a
   heading of level 2 to 4 (any case, not inside a fenced block), in that order, with something
   under it ("none" will do), and the draft may have at most `forms.handoff.max_lines` lines,
   trailing blank lines not counted. A park (not `--kind checkpoint`) must also carry a
   "What follows this park: (1|2|3)" line that begins a line in its first 15 lines, read by the parser
   `follow` uses; `stage` records that line in `$FLEET_STATE/<name>.follows`, and `status` shows
   it beside the seat while it is stopped (`[follows: back at 06:00]`, `[follows: on Jeremy]` or
   `[follows: on <event>]`; a refresh shows nothing). The names and the limit come from
   `~/.config/handing-over-work/forms.json` (`HANDING_OVER_WORK_FORMS` names another); a list that is
   missing or unusable refuses every `stage`, naming the file. The skill `handing-over-work`
   explains the form. When `stage-check` is configured it runs that
   check on the draft first and refuses on a non-zero exit, printing the check's findings: fix the
   draft and stage again. Nothing is staged and no pointer moves on a refusal. The draft can then
   be discarded. While it writes, `stage` holds the seat's stage lock
   (`$FLEET_STATE/<name>.stage.lock`), and `follow` takes it before it places and keeps it until its
   request is queued. `follow` waits 2 s for the lock, then refuses: a newer handoff may change what
   it must check, so it runs again from the start rather than wait. It also reads the handoff again
   before and after placing, and refuses when it changed. `stage` waits 60 s for the lock, then
   refuses with nothing staged. A lock file that is a symlink, has two links or is not a regular
   file refuses both. `request refresh` and a `place` run by hand take no lock.

   **`stage`, `handoff --set` and `place` follow no planted link.** Every seat can write
   `$FLEET_STATE`, so any of them can leave a symbolic link there. The three commands follow none
   below `$FLEET_STATE`, at a handoff's name in the handoffs tree, or at the draft. `stage <name>
   /dev/stdin` is the exception: it reads its own input. They also refuse a hard link at a pointer or
   at a staged or stub handoff. `place` also refuses one at a seat's `<name>.md`.
   `stage` and `handoff --set` name the path, write nothing and exit non-zero. A link at
   `$FLEET_STATE/<name>.follows` stops no `stage`. It stages, and notes that it did not record what
   follows the park. Each file is written under a temporary name and renamed into place. Links at or
   above `$FLEET_STATE` and the handoffs directory are your own setup, and are followed.

   `place` stops one seat at a link at its pointer or its staged handoff. It does the same for a link
   at its `<name>.md` or its dated name in the handoffs tree. It prints NOT-PLACED for that seat,
   places the others and exits 1. It passes over a link
   that is no seat's handoff, also with exit 1. Under `--seat`, another seat's link does not stop it.
   A staged handoff can wait to be placed or re-placed. A link in the stub folder can have its
   name. Then none of that seat's handoffs is placed, so no older one ends up in force. The line
   names the link and the command that moves it away. Under `--seat`, only a link named as that
   seat's stub handoff counts.
   A linked staging or stub folder stops the whole run. The `stage-check` runs on a private copy of
   the bytes that get staged.
4. Where the hub acts on parks, it runs `fleet-canonicals follow <name>`. `follow` places the
   handoff, then requests a `refresh` for (1) or a `down` for (2) and (3). Where the human acts on
   them, the human runs `fleet-canonicals refresh <name>`. The successor then reads the staged copy:
   placing is not a prerequisite for continuity. `follow` queues nothing when `place` prints
   `OLDER-IN-FORCE` for that seat. Run the command on that line, then follow again.
5. A handoff that `follow` did not place is placed later, on **the same machine**: the hub runs `fleet-canonicals place --dry-run`, then `place`.
   It copies each staged handoff of a declared canonical into `handoffs` as `<name>.md`, replacing
   the one before, commits each on its own when `place-commit` is on, and repoints every pointer
   that named the staging copy at that file, keeping its `set-at` (a fresh stamp would let the next
   `refresh` accept a handoff that does not describe the successor's work).

   Every run also looks at the pointers it did not move itself, even a run that places nothing.

   - A pointer moves to `<name>.md` when its staged copy's text is or was in that file.
   - A pointer at a copy marked `SUPERSEDED` moves there too. With no `<name>.md` it stays.
   - `OLDER-IN-FORCE`: `<name>.md` holds an older handoff than a staged copy. The pointer stays.
     A copy that the line names is kept in staging.
   - `NOT-REPOINTED`: the pointer stays. `<name>.md` has changes in no commit, or is not there.
     The line also shows where the pointer moved meanwhile, or its lock was held.
   - `BY-HAND`: the copy's text is in the tree under its dated name, or the copy is marked `PLACED`.
     Its text never was in `<name>.md`. The pointer stays. `status` shows this line too.

   Each of the last three sets exit status 1 and says what to do. A park and a checkpoint of one
   seat from the same minute are placed in the order they were written.

   `place`, `stage` and `handoff --set` write a pointer under the seat's stage lock. A link planted
   as the lock file refuses each of them. Look at it (`ls -li`) and remove the link.

   It reports
   `NOT-PLACED` for a handoff the repository's commit gate refused, or whose `<name>.md` has
   uncommitted changes or is untracked, and for every later handoff of the same seat staged beside it, and
   `NEEDS-JUDGMENT` for a staged file that is not a canonical's dated handoff; either leaves exit
   status 1, and the file in staging. A handoff placed under its dated name before there was one
   file for each seat stays there; a staged copy of it edited since (content in no commit of the
   placed copy, and the staging copy newer than that copy's latest commit) is placed again over
   it, `re-placed`, when the placed copy has no uncommitted change and its latest commit is a
   placement; otherwise it is `NEEDS-JUDGMENT`, for the hub to merge.
   Last, on every run, it removes each staging copy that nothing can need: one whose exact content
   is in a commit of its placed copy (`<name>.md` or the dated file; any commit, so a file that was
   replaced or amended later still counts) and that no pointer and no `OLDER-IN-FORCE` line names. It prints `removed` per file (`would remove` on a dry run)
   and one `kept <n>` line for copies whose content is in no commit, which a dry run lists one by
   one. Those hold text the handoffs repository never received, usually edits a canonical made to
   its staged handoff after it was placed; the hub judges them.

`place` reads only this machine's `$FLEET_STATE`. A canonical on a machine where the hub does not
run is placed by whoever can write a clone of the handoffs repository there, usually the human.

### A seat's own MCP server

A seat's `canonicalMcpConfig` names one MCP server file. `up`, `refresh` and `resume --fork` pass it to that
seat alone as `--mcp-config <path>`, right before `--settings`. `--mcp-config` takes more than one value, and the
next option ends its list. A seat without the key starts as before.

The value has one of two forms:

- **A file of root's**, such as `/usr/local/lib/example-server/server.json`. Only root can change it. So it
  suits a server that reads a secret of its own.
- **A file of the private layer's**, `claude/seats/<name>.json`, relative to the seat-settings root
  (`${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`), such as `claude/seats/example-mcp.json`. An apply can write it.
  It is the user's own file, so whoever can write that folder chooses what the seat runs. The seat's launch
  settings come from there under the same condition.

A launch refuses either file, naming it and the reason, when:

- the file is missing or is not a regular file;
- the file can't be read, is not valid JSON, or has no `mcpServers` that is an object.

It refuses root's file also when:

- the file, or a folder above it up to `/`, is not root's;
- one of them can be written by group or others;
- one of them is a symbolic link.

It refuses the private layer's file also when:

- the value has any other shape, or a `..`;
- the file, or a folder above it below the seat-settings root, is a symbolic link. The root itself may be one;
- the seat-settings root is not an absolute path;
- a string in the file holds half a surrogate pair, as for `canonicalLaunchSettings`.

Its owner and mode are not looked at. `canonicalLaunchSettings` has the same checks without the one for links:
that key follows a link.

The message names the file and the fault, and quotes none of its content, since such a file can hold a token.

**A server with no program.** A failed install can leave the file in place with no program behind it. So each
server that runs a `command` is looked at. `type` alone decides which: a server whose `type` is there and
isn't `stdio` is not checked, and nothing is said of it. A `url` changes nothing.

- A `command` that is a full path must name a file that can run: not missing, not a folder, with execute
  permission. A link that points at itself and a name too long for the system are no such file.
  A `command` that is a bare name, a relative path or absent is left alone.
- Where that file starts with `#!` and a full path, that path must name a file that can run too. So for
  `#!/usr/bin/env <name>` only `env` is checked, and `<name>` is not looked for.
- Only that first `#!` path is looked at. So a script whose interpreter is itself a broken script still passes.
- A path that exists only on another machine is missing here, and `refresh` refuses it as missing.

Some servers are not checked, since a refusal needs proof that a file cannot run:

- the `command` holds `${`: the text in the file is not the path that is run;
- the look at the `command` or at the interpreter is not allowed, or fails in a way that proves nothing;
- the `command` file can't be read, so its first line is unknown.

`refresh`, its dry run and every start say so in one line for each such server, and go on. A sandbox can show a
file that it hides as missing, so a dry run there can refuse where the real run goes on.

- `refresh` refuses before it stops a running session, whose tools may work. A session runs when its row's
  process, or another live process of that session, is one that the stop would signal. A dry run says the same.
  A dry run inside a sandbox cannot see other sessions' processes. It takes a listed session as running, unless
  the session snapshot reads the seat stopped.
- The refusal names two ways on: repair the install, or start the seat without that server with `down` and then
  `up`. `--force` does not pass it. The refusal also names each server that was not checked, with the same
  line as a start prints.
- Between the two, wait until `fleet-canonicals status` no longer shows the seat running: its line reads
  `MISSING` or `off (on demand)`. Until the session snapshot is taken again it still says that the seat runs,
  and `up` refuses.
- The two commands that the refusal shows repeat the caller's `--force` or `--stub`, quoted for a shell.
- Every start goes on, with one line for each such server: `up`, `init --up`, `resume-at`, `resume --fork`, and a
  `refresh` of a seat with no running session.

The line names the server, its `command` and, where that is at fault, the interpreter. It quotes nothing else of
either file. A name or path that holds a character that does not print is written escaped.

The first look comes before anything is stopped or started. `refresh` leaves the running seat as it is, and
`init --up` writes no handoff. A record that can't be read, or a bad value of the key, refuses the start too.
The file is looked at again right before `claude` starts, after the checkout's update. A refusal there starts
nothing, though a `refresh` has stopped the old session by then. A dry run inside a sandbox cannot see who owns
root's files. It says so, checks the rest, and accepts no other owner as root's. `access` does not print the key.

**What stays open.** `claude` gets the path, not the content, and reads the file after the last look. Claude
Code may read it again when it restarts that session by itself, which was not measured, and no look comes before
that. Whoever can write the file or its folder in between chooses what the seat runs. For root's file that is
root. For the private layer's file it is the user and every process that writes as the user.

**Such a seat is never woken in place.** A wake passes no flag, so it would not pass the server. `resume`
refuses and names the start. That is `up` for a seat that the sessions list does not show, else `refresh`,
which closes the listed row and runs `up`. Where no handoff covers the last sitting, `resume --fork`, from a
terminal, copies the session with its server. A queued `resume` ends as failed, with the same lines. This rule
binds this tool alone. It cannot stop Claude Code from resuming a session itself, as when a stopped row is
opened in the agents view.

Add the key to a seat only when its file is installed, and start the seat with `up` or `refresh` the first
time.

### The checkout a seat starts on

Every launch of a seat, wake and fork runs
`fleet-repo update --batch --project <the seat's project> --skip-no-url`
once, so the seat starts on the current tree. It runs from `/`, which no session can write, and names
the seat's launch directory with `--from`. It never uses the folder of whoever typed the command. `FLEET_RECORD` names the record that `fleet-canonicals` read, so
`fleet-repo` takes no other one. When the launch directory does not exist, `--from` names the
deepest folder on the way to it from `FLEET_ROOT`. A declared folder may hold `..` and lie outside
`FLEET_ROOT`. A `checkout <name>` line says which folder. Nothing is updated in three cases: no
launch directory is declared, the record cannot be read, or `FLEET_ROOT` is no folder. The line
says which.

`up`, `init --up`, `resume-at` and the request queue's `up` and `init` run it **before** the handoff
check, and not again before the launch. An update after the check could bring an older handoff back
into a checkout that holds the handoffs.

The limit: another seat's update can move the checkout that holds this seat's handoff, between the
check and the moment the session reads it. So a seat does not always start from the checked text.

`refresh` is different, and has a hole. It checks the handoff, stops the old session, and only then
updates, before the launch, with no second check. So its update can bring in handoff text that
nobody checked. For a seat that is running, `down`, a wait until `status` no longer shows it running, and then
`up` checks after the update. For a seat that is not, `up` does.

One case differs. Where the declared launch folder is missing, `refresh` runs the update first: before
it reads the sessions, checks the handoff or stops anything. It does not update again at the launch. It then
asks again what the launch needs, as `up` does. A folder that is still missing is refused: no session
is stopped or started, and no handoff is written. `--dry-run` updates nothing and says that the folder
is missing.

- `up` updates each seat that it is about to start. A seat that it skips gets no update (running, on
  demand, unknown in the snapshot, held by a process, queued). Nor does one that it can already see
  to be refused or held. That is a seat with no handoff pointer, a pointer to a missing file, or a
  stop that `resume-at` obeys.
- After its update, `up` checks what the launch needs. That is: the seat is still declared for this
  machine. Its identity, launch folder, model and duties file are there, as are its settings and the
  launch fragment.
- `init --up` checks the same needs after its update. It writes no handoff for a seat that fails them
  or that is listed as running. It can still refuse after it has written one. That happens when a
  live process holds the name, the snapshot says unknown or is stale, or a start is queued.
- `--dry-run` updates nothing and says that it checked the text as it is before an update.
- `handoff --check` updates nothing either, so `up` can refuse a text that it passed.

The update only fast-forwards. It holds a tree that is dirty,
mid-operation, locked, detached, on another branch or diverged, and its lines (prefixed
`checkout <name>`) say why. `--batch` means nothing can prompt: the request queue's service has no
one to answer one, so a key that is not loaded fails the fetch at once. The update never stops a
start by itself. A failure, a timeout (180 s) or a missing `fleet-repo` is said, and the start goes
on. A machine whose `bwrap` or `sandbox-exec` is missing or cannot start is such a failure. A project whose entry has no `url` is skipped in one line, which is not a failure.
So is a branch that `fleet-repo clone` cut and nobody has pushed yet.
`FLEET_REPO_CMD` names another program.

### What the successor reads

A launch resolves the pointer and composes the first prompt from the record: `This session is <name>,
<canonicalIdentity>. The previous session's handoff is at <handoff>: read it first and resume the
work it describes. Reply with one line confirming you have resumed, then begin.` The path is fixed at launch, so a successor started before `place` reads the
staging copy. `place` keeps that copy while any pointer names the handoff, which is until the
successor parks a newer one.

A launch refuses a pointer whose file is gone, and a missing pointer, before anything starts:
`up` prints `REFUSED <name> handoff for <name> points at a missing file: <path>` (or `no handoff
recorded`), on a dry run too, and `refresh` and `down` refuse in their handoff check, before
stopping the session, even with `--force`. `--stub` writes a new handoff and is not refused.

A launch also refuses a handoff from anywhere but the staging directory, the `--stub` directory or
the configured `handoffs` and `handoffs-search` trees, a symbolic link, and a path that climbs out
of those with `..`. Where the handoff sits in a git repository it must be committed and unchanged
since its last commit, so a successor reads what passed that repository's gates. A staged copy is
in no repository and gets the location check alone: requiring a commit would make every relaunch
wait on the hub's `place`.

### What is machine-local until placed

Everything in `$FLEET_STATE`: pointers, staged handoffs and stubs, on one disk and in no backup.
A staged handoff survives a session recycle, not a lost disk. So a park whose handoff is staged
says so in the handoff itself, and the hub's sitting includes placing. `fleet-canonicals status`
prints a `handoff UNPLACED` line for each staged handoff that is in no commit of `<name>.md` in
`handoffs` and has no same-named copy in `handoffs-search` (or a `> **PLACED**` or `> **SUPERSEDED**` blockquote in its first 20 lines,
written by whoever placed it under another name), and exits 1 while any remain.

### Stubs

`init`, and `down` or `refresh` with `--stub`, point the canonical at a stub in
`$FLEET_STATE/stub-handoffs/`. Stubs are never placed. The seat's first staged handoff replaces
nothing in `handoffs`, and needs no line naming the stub.

## Sandbox and permissions

Claude Code's Bash sandbox lets a command write little beyond the session's working directory and
its scratch root, plus the paths a settings file adds under `sandbox.filesystem.allowWrite`. Every
path below is derived from the tool's defaults; where `XDG_STATE_HOME` or a `FLEET_*` variable
moves one, the entry moves with it.

| Role | Must write (why) | Must not need | Reads |
| --- | --- | --- | --- |
| Every canonical | `~/.local/state/fleet-canonicals` (`stage` and `handoff --set` write staging and the pointer); its own checkout (the working directory, granted already); its scratch root `/tmp/c-…` (granted already as `$TMPDIR`) | the handoffs repository; other projects; anything under `~/.claude`; `/tmp` beyond its own root | the config file; the fleet record; `$FLEET_STATE` |
| The hub, in addition | the handoffs repository, working tree and `.git` (its own handoff, `place`'s copy and commit; no entry needed when that repository is its working directory), plus whatever that repository's commit hooks write | | `handoffs-search`; `$FLEET_STATE/handoff-staging/` |
| Sessions that pass files (messaging mode only) | `~/.local/state/fleet-exchange` | | the same directory |
| The human's terminal | not sandboxed: `~/.claude` (the `claude` CLI's job directories and rows), `/tmp/c-…` roots (made at launch, removed by `down`, `refresh`, `dedupe`, `clean`), `$FLEET_STATE` (`.tmproot` records, stubs) | | `~/.claude/projects` (transcripts) |

**The session verbs run outside the sandbox.** A launch must create a job directory under
`~/.claude`, which Claude Code keeps unwritable from sandboxed Bash even when `~/.claude` is
granted; a sandboxed `up` once failed with `EROFS` there. Stopping a session signals another
session's process, which a sandboxed shell may not be able to see. So `up`, `refresh`, `down`,
`dedupe`, `resume`, `resume-at` and `clean` run from a plain terminal or from a session that runs the
command outside its sandbox. Do not grant `~/.claude` to make them fit.

Some of them refuse inside a sandbox, before they act:

- `clean`, inside the Linux sandbox (below).
- `down`, `refresh`, `dedupe` and `resume --fork`, under any sandbox. A sandbox with its own process
  list answers "no such process" for a process outside it. A running session would read as ended and
  lose its row. `--dry-run` runs.
- `up`, `start` and `init --up`, under any sandbox. They name `fleet-canonicals request`.
  `up --dry-run` runs, given a session snapshot at most 45 seconds old (the `snapshot-max-age`
  key). `snapshot` refuses inside a sandbox, so a dry run there can't take its own. The timer or a
  terminal takes it.
- `resume-at`, under any sandbox, before it waits. Run it from a terminal. `request up <seat>` only
  starts one seat now.

A session inside its sandbox requests `up`, `down`, `refresh` or `resume` through the queue instead
(below). `status`, `list`, `handoff`, `stage` and `place` run inside it.

**Inside a sandbox, the list of live sessions can be wrong, and every session verb trusts it.** The
tool reads `claude agents --json` (active sessions) and, for some checks, `--all` (stopped ones
too). Measured on a macOS work machine, 2026-11-04, whose sandbox `allowUnixSockets` names only
specific sockets: in the human's terminal the list was complete and current, while inside a
session the active list was empty, or held only one session started by hand, and `--all` listed
the others with stale states (`failed` where the terminal said `done`). The likely cause, not
confirmed, is that the sandbox cannot reach the session service's socket, under
`/private/tmp/cc-daemon-*` there, and the CLI falls back to judging liveness itself.

**A sandbox that reaches the socket still gets an incomplete list.** The active list leaves out any
job whose state reads `done` or `failed` while its process runs, from a terminal as well. A terminal
finds those processes through Claude Code's pid records (`status` reports them `LIVE-UNLISTED`; `up`
refuses them). Inside the Linux sandbox `/proc` shows only the sandbox's own processes, so that
check finds nothing, while other seats' roots under `/tmp` stay visible. Measured on a Linux
workstation whose sandbox allows every socket, 2026-11-09 00:04, inside a session, with two seats
`done` and running and four `working`, each verb in its `--dry-run` form:

| Verb, run inside the sandbox | What it did |
| --- | --- |
| `status` | reported the four `working` seats `OK` and the two `done` ones `MISSING` |
| `up --dry-run` | would have started a second session for each of the two |
| `dedupe --dry-run`, `down --dry-run <a done seat>` | found nothing to close (`not running`) |
| `clean --dry-run`, before it learned the pid-record check | would have removed a `done` seat's root, while keeping every listed one's |
| `clean`, since | refuses: other sessions' processes are hidden from the sandbox |

A refusal or a dry run changes nothing; none of the verbs was run for real.

A closing verb deletes a row only once its process is gone, a zombie, or another's by its start
time. A process that refuses the signal, or lives on after TERM and KILL, keeps its row. The line
names the pid to look at. In a sandbox it says to close it from a terminal, and for `down` and
`refresh` also names the request queue. `refresh` then starts nothing. `resume --fork` then exits nonzero.

Every process of the session is stopped before its row goes. A row is also kept while a live process
holds the seat's name, under any session id or none, or while a pid record cannot be read. `dedupe`
passes over a process under the session id of another listed row of the name. With `--stub`, `down`
and `refresh` replace the recorded handoff only once the seat is stopped. A live process of the row's own
session keeps the row too, under any name, and is looked for again after the stop.

After a stop, the daemon roster is asked for the row's session:

- It does not list the session, or there is no roster: nothing is waited for.
- It lists the session, in a stale entry (below): nothing is waited for, and the row is deleted.
- It lists the session in any other entry. The verb waits for the entry to go until 5.5 seconds after
  the first signal. A live pid that cannot be told from the worker is taken as the worker's.
- The entry stays, or the roster cannot be read: the row is kept. The line says that the process
  ended, and names `claude rm <id>`. For `refresh` it also says that a second one works once the
  roster has cleared.

An entry names two processes. `replPid`, started at `replProcStart`, is the session's own, the one
its pid record names. `pid`, started at `procStart`, is the parent that holds its terminal. The
entry is judged by `replPid`, and by `pid` where there is no `replPid`, as at a cold start. The
process has ended when no process has the number, or it is a zombie. With a `/proc`, it has also
ended when the entry's start time differs: another program then holds the number. A start time that
cannot be read as one shows nothing. The entry also holds the session's secrets. No output prints
more of it than the session id and pid facts.

An entry is stale only when nothing it names is a session's live process. The judged process has
ended. A `pid` beside a `replPid` has ended too, or is the old parent. The old parent is the one the
entry named before the first signal, while the session ran, with `pid`, `procStart`, `replPid` and
`attempt` all unchanged. The parent can outlive its session by up to about 5 seconds. Where no entry was
read before a stop, as for a row already dead, a live parent keeps the row until it ends.

Measured (Claude Code 2.1.358): the daemon starts a session again 10.0 to 10.1 seconds after its
process ended, under the same session id. That was 10.3 to 12.5 seconds after the signal. It does
not where `claude rm` has deleted its row first. Its first entry then has the new `pid`, the old
`replPid` and a higher `attempt`, for under half a second. So a live parent not seen before keeps
the row. Nothing bounds how long a stop takes. After a wait, or a stop that took longer than
5.5 seconds, both sources are read once more. The pid records come first, then the roster, last
before `claude rm`. A kept row is one the daemon may start again, so look before you delete it.

Where the roster listed the session and then let it go, one line says so. It gives the seconds
waited and whether the entry named a pid.

`refresh` looks before it sends a signal. Where a live process is listed, it refuses and stops
nothing in two cases. The roster exists but cannot be read, after a moment's wait for a half-written
file. Or the roster exists and the row has no session id. `down` and `dedupe` stop the process in
both cases, and keep the row.

Where `refresh` signaled a process and did not start the seat, its last line is the command that
starts it. That holds too when TERM, HUP or INT ends the verb after the first signal; it then exits
nonzero. Run the command once the cause named above it has cleared. From a terminal it is the same
`refresh`. Where the request queue's runner ran it, it is a `request refresh`, in the requester's
name, with the same launch override. A message the first request carried is not repeated. The result
of such a request ends with a line that says so, after the command.

The handoff check may no longer find the stopped session. Its row is gone, and no transcript is under
the launch folder, as for a seat that worked in a worktree. A plain `refresh` would then be refused.
The last line is `refresh <name> --force`, which keeps the handoff that passed the check before the
stop. No request carries `--force`, so a person runs it. Run it only while the seat has not run since.
Where the session listing cannot be read at that moment, the last line is the plain `refresh`.

A pid record that cannot be read is read again for a moment. It is looked for before anything is
stopped. A process that only the estimate from `startedAt` calls another program's keeps the row, and
the line says that this is a doubt. With `--stub`, a stub that cannot be written is refused before
any stop. `refresh --stub` also refuses a live holder that has no session id.

A row for which no process is found is not proof that it ended. Nor is a listed pid that was gone
before the stop. Such a row is deleted only when both hold:

- Each pid record was read. A record of a process that is gone may be passed over.
- The daemon roster, where there is one, was read and lists no worker for the session.

A row kept for the roster names `claude rm <id>`, to run once you have seen that the session does not
run. A row kept for an unreadable pid record says what to do with the file. A row kept for a live
holder says to run the verb again once that process has ended by itself.

A closing verb cannot see these:

- A session with no pid record, on a machine with no daemon roster.
- A process whose record names another seat or none, under another session id.
- An unreadable pid record, where the request queue's script is missing.
- A process that starts after the last look and before `claude rm` has finished.

`dedupe` exit codes, so that a zero is safe to read as done:

- 0: no duplicate remains, or the run was a dry run.
- 1: it found a duplicate and did not close it. Its process may still run, its row would not delete,
  or it is the session `dedupe` runs inside, which is never closed.
- 2: a usage error, or a run in a sandbox.

So the verbs in the paragraph above stay the human's, run from a terminal, and a session's own
`status` is a hint, never a finding: where it disagrees with the terminal, the terminal is right.

### The session-state snapshot

**On a machine that runs the snapshot timer, a sandboxed `status` reads the terminal's view.**
`fleet-canonicals snapshot`, run every 15 seconds outside every sandbox by
`fleet-canonicals-snapshot.timer` (macOS: the `local.dotfiles.fleet-canonicals-snapshot`
LaunchAgent), merges `claude agents --json`, Claude Code's pid records in `~/.claude/sessions/`
(each pid checked against the process table) and the daemon roster `~/.claude/daemon/roster.json`
into `$FLEET_STATE/sessions.json`. Each seat declared for the machine is `live` (any source shows it
running), `dead` (every source was read and none shows it) or `unknown` (none shows it and a source
that could have could not be read). Every field of those Claude Code files is read as optional:
they are undocumented, and a field missing on an older version reads as no evidence, not as dead.
The verb refuses inside a sandbox, where it would report hidden sessions as dead.

**A run has a limit.** A hung run would hold the timer. So a run past `snapshot-run-limit` (240
seconds) is ended with every process in its process group. It leaves the old snapshot, prints one line
and exits 1. The limit is above the slowest run on record, 169 seconds under macOS's `Background`
throttle on a machine with 29 seats. The same run took 5.31 seconds from a terminal. The run ends
itself 5 seconds after the limit where its parent was killed outright. A program that leaves the group
to run as a daemon is not ended by the run. Under the Linux unit, systemd ends what is left when the
unit's run ends, and ends a run at 300 seconds. A run that a signal ends prints one line naming it.

**A snapshot that stops is reported** by the request runner, a job of its own, at each pass. A usable
snapshot is one that `status` and `up` accept: at most `snapshot-max-age` old. One dated more than 10
minutes ahead of the clock is not usable either. Once no pass saw a usable one for 10 minutes, one
message goes out for the outage. So the pass that follows a wake sends nothing. It goes to the alert
hook (`~/.config/dotfiles/alert`); without a hook the runner's log has the line.

The hook runs beside the queue and is ended after 30 seconds. An exit of 3 means that no phone alert
went out and that the hook tried the notice on this machine's screen. The log says so, and the outage
counts as told. A run that exits with any other status but 0, or does not finish, is a failed try. After three failed tries the hook is tried once an hour until it works. A run
that did not finish may have sent its message, so an outage may alert twice. The next usable snapshot
ends the outage.

Two passes more than 5 minutes apart do not add up, since the machine may have slept in between. With
`--loop` the figure is the interval and 5 minutes. So a machine that runs one-shot passes further apart
than that reports nothing, and neither does a machine that runs no request runner. The mark is
`$FLEET_STATE/snapshot-watch.json`, which every seat may write, so it is no more proof than the
snapshot.

`status`, `up` and `clean` use a snapshot no older than `snapshot-max-age` (45 seconds): a live seat
the listing omits reads `LIVE-UNLISTED`, an unknown one `UNKNOWN (<why>)` and never `MISSING`, and
`up` refuses to start either. A sandbox's list omits seats that run. So there a live seat reads
`OK (from the session snapshot; ...)` instead, where the snapshot shows it in one listed row
(`listed: true`, `rows: 1`). One process must run it, of that row's own session (`rowProcess: true`). A
snapshot dated ahead of the clock never reads `OK` this way. In any other case, and outside a
sandbox, the seat stays `LIVE-UNLISTED`. `up`, `down` and `refresh` go by the snapshot's state. So
both words name a running seat to them. A seat it reads dead while a pid record started after the snapshot reads
`STARTING`, and from inside a sandbox a declared seat the fresh snapshot lacks reads `UNKNOWN`, since the
direct reads there cannot see other sessions' processes. A missing, unreadable or stale snapshot makes
them refuse with exit 2, naming the timer and `fleet-canonicals snapshot`. The request runner refuses
every request then too, and refuses starting a seat it reads as `unknown`.

`up` also refuses a seat the request queue is about to start: an `up`, `refresh`, `resume` or `init`
request for it that is queued or that the runner has claimed. Its line names the request and the
`fleet-canonicals request cancel <id>` that withdraws it; otherwise the seat would start twice, once
from each. `init` starts through `up` and refuses the same way; `refresh` refuses before it stops
anything, since its relaunch would refuse and leave the seat stopped. The runner's own verbs skip the
check, since the request they serve is the one it would find.

**Activity.** For each live seat the snapshot records `activity` and `activitySince`. They rest on
each process's pid record, the last turn of its transcript and its subagent transcripts. No queued request
rests on them: the runner's checks are under "Requesting a lifecycle action", below. `status` ends the
seat's line with both, such as `idle 34m`. The first row that matches a process wins:

| The process | Activity |
|---|---|
| no process record of a running process names the seat | `unknown` |
| `idle`, with no transcript and no subagent transcript: it has run no turn | `unknown`, with no cause named |
| any status but `waiting`, `busy`, `shell` and `idle`, or none | `unknown` |
| a subagent transcript that cannot be read | `unknown` |
| `waiting` | `blocked` (a permission prompt or an open question); `waitingFor` is kept as one short line, and without one `status` says `no reason recorded` |
| `busy`, `idle` or `shell`, with a missing or unreadable transcript, or a newest line that cannot be parsed or is longer than 512 KB | `unknown` |
| `busy`, the turn ended | `tasks`: a subagent of the seat still runs |
| `busy`, the turn not ended | `working` |
| `idle` or `shell`, the turn ended, or not ended and its last line over 120 seconds old (interrupted, refused or cut off) | `shell`: `tasks`, since its background command still runs. `idle`: `tasks` beside an unfinished subagent, else `idle` |
| `idle` or `shell`, the turn not ended and its last line with no readable time | `unknown` |
| `idle` or `shell`, the turn otherwise not ended | `working`: a turn has begun and the record lags |

Where the activity is `unknown`, `status` shows `activity ?` with the cause in parentheses; a seat that has
run no turn has none. The cause names a folder under the transcripts root that cannot be read, where that
folder could hold the session's transcript or subagent transcripts. Such a folder changes nothing for a
session whose transcript was found elsewhere. The snapshot splits a transcript into lines at `\n` only,
since a JSON string may hold U+2028, U+2029 or U+0085. It takes no earlier line in place of a newest line
that it cannot parse. The snapshot passes over the line of a typed local command (`rowSource` `local`, no
`turnOrigin`, not `isMeta`). It also passes over a note: a `user` line marked `isMeta` or
`queueTranscriptOnly` that names no `turnOrigin` and no `turnCompanion`. The runner's stop checks pass over
neither.

A subagent transcript counts as unfinished when it was written in the last 15 minutes and does not show
that it finished. A finished one ends with a reply that ended its turn or handed its report back, and its
newest line can be parsed. Only entry
types, stop reasons, tool names, ids and file times are read. Measured on Claude Code 2.1.357, a record
said `busy` while a subagent ran a background command of its own.

Of two live processes of one seat the busiest counts: `working`, `blocked`, `tasks`, then `idle`. With one
`unknown` and none `working`, the seat is `unknown`. A seat that reads `idle` turns `unknown` while
some pid record cannot be read. An unread source never reads as idle. The activity passes over such a record
when no process has its number, or none can have it (ten digits or more). It also does so when the number
was reused: its process started after the file was last written. A record nested too deep to parse counts as
unreadable in the snapshot. A queued request whose check reads it is refused, so it stops nothing. Two
record files that give one `pid` count as two processes, so the busier shows.

A `down` or `refresh` typed in a terminal first prints a `tasks` line for each seat whose process record
says `shell`, whatever its turn does. It does the same for each seat whose activity is `tasks`. It then goes on.

A spell is one session, one activity and one `statusUpdatedAt`, which the snapshot keeps as
`statusTime`. `activitySince` is carried while the session and the activity stay the same and that time
has not moved on. So a restart of the timer resets nothing. A new session starts a new spell. So does a
record time that has moved on, as after a turn that no pass saw. A time in the future is cut to now. `busy` covers
both a turn and the tasks after it. So where the activity changed under an unchanged record time, the
spell starts at the snapshot that saw the change. A pass that cannot read the seat keeps the last spell in
`lastRead`, so one spell stays one spell.

`workingSince` keeps when the session's last `working` spell began, or a time before work that no pass
saw. `activitySessionId` names the session all of this is about. A turn shorter than the timer's interval
can go unseen. Its record time still shows that it happened. Like the rest of the
snapshot, the activity is advisory. Measured on Claude Code 2.1.357: with only a subagent running, the
record stayed `busy` for at least 112 seconds after the turn ended. `workingSince` is never later than
the spell's real start. Where the record's time cannot date the start, it is the time of the last snapshot
that read the seat. An `idle` or `shell` record's time never dates that start by itself. A record's time
can move on during a turn already seen. The earlier time then counts, which is not after the start. A
`shell` record whose turn is quiet for over 120 seconds reads `tasks`; when the turn writes again under the
same record, `workingSince` stays. The runner's own stop checks do not apply the 120-second rule.

**Why a seat is idle.** A seat that stops with nothing of its own running records why, with
`fleet-canonicals idle set` (its `--help` has the refusals and the events). The record is
`idle.jsonl` in the seat's own request folder, and the folder says whose it is. `status` shows
`idle 34m: waits for <...>, look again 06:00` while it counts, and `idle 34m, NO REASON` otherwise. It
stops counting when its time passes, its event happens, the seat begins a spell of work after it,
another session holds the name, or the seat clears it. `land waits` records what a branch waits for in
`waits.jsonl` beside it. That file holds one JSON object a line, and the last for a `repo` and `branch`
counts. A `wait` line holds `repo` (the repository's common Git folder), `url` (origin's address, without a user name),
`branch` (without `refs/heads/`), `for`, `written` and `lookAgain` (epoch seconds); a `clear` line ends
it, and ends only a wait from the same folder. Both records are advisory: no permission rests on them.

**Who is told.** `idle-wake-seats` names the seats. The wait of such a seat ends with a line for each
of these:

- a seat idle for `idle-wake-minutes` with no reason that counts;
- a reason whose time has passed or whose event has happened, while its seat is still idle;
- a seat blocked for `blocked-wake-minutes`.

The wait's first line says `idle seats NOT all watched` while the snapshot could not read the pid records.
It says the same while a seat's `unknown` activity has a cause, and it names each.

Each spell wakes it once, and once more when its reason ends. It says nothing of the waiting seat or the
seat that holds the presence mark. Nor does it of a seat under a stop on everything or on its own
repository. It reads the snapshot and the reasons, and starts, stops, orders and messages nothing.
`fleet-wait --help` has the rules and where the marks are kept.

| key | default | |
|---|---|---|
| `idle-wake-seats` | the director: each seat with `canonicalRole: director`, else `director-canonical` | the seats whose wait says these lines; empty names nobody |
| `idle-wake-minutes` | `20` | how long a seat is idle with no reason before the line |
| `blocked-wake-minutes` | `5` | how long a seat is blocked before the line |

**The branches that wait.** `fleet-readout unlanded` lists them by seat. A line is a branch on a
repository's `origin` that is not on its default branch. It has the commit, its age, and what `land waits`
recorded, or `NO REASON`. A branch that another waiting branch of the repository contains prints indented
under that one. A seat with more than `unlanded-limit` of the other branches (default 2) is marked. A branch
`land` recorded as landed, a branch that `git-branch-gone`'s tests find integrated into the default branch,
and a repository tagged `upstream` are left out. It reads the local copies of the remotes and says when each
was last fetched. A seat's count line names each copy it rests on that was fetched over 24 hours ago, or
never. It fetches nothing and writes to no repository. Its `--help` has the rules.

**Context use.** For each live seat the snapshot also records `context`: the prompt size of the
seat's last main-thread reply, read from its transcript (`input_tokens` + `cache_read_input_tokens` +
`cache_creation_input_tokens` of that entry's `message.usage`), against its context window, as
`tokens`, `window`, `windowSource`, `percent`, `sessionId` and `at`. The transcript records only the
bare model id, so the window comes from, in order: the value the session's own status line recorded
(`windowSource` `measured`: the base's `statusline-command.sh` writes the real window size Claude Code hands
it to `$XDG_STATE_HOME/claude-context-window/<session id>`, one small file per session); else the seat's
declared `canonicalLaunchModel`, where one ending in `[1m]` is 1,000,000 tokens (`model`); else the config key
`context-window`, 200,000 by default (`config`). The last two are the fallback for a seat whose status line
has not rendered yet or a machine without the base's status line. A plain alias's window depends on the plan
(on 2026-11-10 a seat launched as plain `opus` reached 291k tokens with no compaction), which is why the
measured value is preferred. A prompt larger than the window proves the value wrong, so it records no percent
and `status` prints `context 291k, more than the 200k window: set context-window` (or, when the window was
measured, `... : the status line recorded it, so it may be stale: render it again`) rather than a false flag.
`fleet-canonicals clean` also removes the recorded files of sessions that are gone. `status` appends
`context 25.3% (253k of 1000k)` to a seat's line, `context ?` when no figure can be read, and a
graded flag: `CONTEXT-WATCH` from `context-watch-pct` (20), `CONTEXT-HIGH` from `context-high-pct`
(25), `CONTEXT-CRITICAL` from `context-critical-pct` (35). The defaults sit below compaction: the
base pins a 400k auto-compact window, so a 1M session compacts near 367k, 36.7% of its window. The
percent is of the context window, so on a 200k model the same bands flag from 40k. On a 1M model the
critical level, 350k, leaves about 17k before compaction, so a seat flagged critical parks at once. A domain sets its
own bands in the config. The bands assume the status line still records the 1M model window under the
pin, not the 400k compaction window; read one pinned session's recorded window after an apply to
confirm it.

What each level asks of a seat follows. On trial. The human decides on 2026-12-28. Until then this holds, and
it holds after that day too until he has decided.

- **Watch:** start no new subagent and no long step. Go on with the work in hand. It is no reason to
  park.
- **High:** finish the current step, then park.
- **Critical:** the hard limit. Stop the step at once in a clean state, wait for no new result, and park.
  Stop every subagent; a builder commits its work first, or stages it where the commit fails.

Before 2026-12-21 a seat parked from the watch level, at its next natural break. The director's sweep
acts on the words of the three levels above. `fleet-wait` wakes at high and critical only, since watch
asks for no park. The flags are advisory: they do not change `status`'s exit code.

A park can be wrong: a parking hook that reads the wrong window parks a seat far below the high
level, where a park starts. So before a refresh, `follow` and `request refresh` weigh four signals for the seat:

- (a) its context at park is under `park-early-pct` of its window (default: the high level),
  read from the same snapshot and window as `status`;
- (b) its session lasted under `park-short-minutes` (15), from its transcript's first entry to its
  last reply;
- (c) (b) holds now and held on the seat's last refresh the runner served, read from its audit
  line. A last refresh with no measure means no (c). A refresh typed in a terminal is not in the
  audit;
- (d) its handoff says it parked at the context gate, while the snapshot puts it under
  `context-high-pct`.

Two signals print one line, for example
`PARK LOOKS WRONG: <seat>: (a) 84k of 1000k, under 25%; (d) the park text names the context gate`.
(c) holds only with (b), and (d) only under the high level. So the line prints for (a) with (b),
for (a) or (b) with gate text, or for (b) on two refreshes running. A seat that parks at a natural
break between watch and high gives (a) alone when no other signal holds, and (a) alone prints nothing. It prints at enqueue, once the
request is queued. A request refused before then prints none. A request the runner refuses has
printed it, and its result and audit line carry none.

The measure is kept in `<id>.park.json` beside the request, never in the request. A runner not yet
updated then serves the refresh and ignores the file. It never prunes the file either, so one stays
until a runner of this version prunes it at the retention age. A runner of this version reads each
sidecar before any request in the pass runs. It reads a regular file of at most 4 KiB, and any other
counts as none. It copies a valid one into a served or failed result and its audit line; a refused
request carries no line. A request file goes through the same bounded reader. One that is not a regular
file, is over 4 MiB or does not parse is refused as malformed, and the pass goes on. The refresh
goes ahead.

`fleet-wait` reads park lines from the audit, which only the runner writes, never from result
files, which each seat writes in its own folder. It wakes once for each park, on a served or a
failed refresh. A failed one's line says the seat may have no successor. It reads the audit forward
from the offset in its mark, in 64 KiB pieces. So lines added after a park cannot push it out of the
read. The runner cuts each free-text field it copies into an audit line to 128 characters, so a seat's
long requests cannot make long lines either. It never cuts the id or the name: a request whose id or name
is over 128 characters is refused (the `shape` check), and a withdrawn file with such an id is recorded once;
either line (and a withdrawn file's line for such a name) holds the first 128 characters, marked `id_cut` or `name_cut`, with the whole text's sha256. An
id the tools make keeps the name's first 104 characters at most, so it is never over 128. A line over 64 KiB is skipped, and the count goes to stderr.

The mark of what it has seen is `park-marks.json` in the reader's own requester folder. It holds
the audit offset read to and the request ids woken on. It is written after the line prints, under an flock
that `follow` and `request refresh` take too. Any seat that can read the folder can hold that lock.
So each takes it without blocking, waits 2 s at most, then writes without it and says so. Another
seat can delay a mark that long and cannot write one. `follow` and `request refresh` mark the line
they printed only when they run in the requester's own session; a terminal's `--as` marks nothing.
A wait wakes only on a park served during it when the mark has no offset yet. It does the same
where the session's name resolves to no requester folder, or its mark cannot be written.

The snapshot sits in the state folder, which every seat may write. So a seat can forge or suppress a
signal: the signals warn, and they are not proof. The snapshot is read only as a regular file, so a
FIFO there hangs nothing. Its session id must be a safe id before it reaches a glob. A source
that cannot be read leaves its signal absent, and a fault in the check leaves every signal absent. A stale snapshot leaves (a), (b) and (d) absent. A seat with no
recorded park has no (c). A handoff that `--stub` wrote is not weighed.
`FLEET_PARK_EARLY_PCT` and `FLEET_PARK_SHORT_MINUTES` override the two keys.

`status` also appends a live seat's Claude Code build, `claude 2.1.319`, read from the `version`
field of each of its processes' records in `~/.claude/sessions/` (undocumented, read as the rest of
those records are), and `VERSION-DIFFERS (installed 2.1.332: refresh it)` when it is not the build
`claude --version` reports. A long-running seat keeps the build it started on, so after an upgrade
seats sharing a machine, or a repository, can apply different sandbox rules: one seat's command
succeeds where another's is refused. Refresh every seat after an upgrade. Like the context flags,
this one is advisory.

`refresh` stops the seat and then waits for a snapshot taken after the stop, up to 30 seconds
(`FLEET_REFRESH_SNAPSHOT_WAIT`), before its `up`. The snapshot current at the stop still lists the
stopped process, and `up` would refuse on it; on 2026-11-10 that left a refreshed seat down. The
wait is skipped when there is no snapshot or it already shows the seat dead. If no new snapshot
arrives, `refresh` refuses, names the timer, and leaves the seat stopped for `up` once it has run.

### Requesting a lifecycle action

**A session requests `up`, `down`, `refresh`, `resume` or `init` instead of running it.** A
requested `init` runs `init --up`, and only a `request-any` requester can ask for it, since the seat
has no session of its own to ask with.
`fleet-canonicals request <verb> <name> --reason <text>` writes one file into the requester's own
folder, `$FLEET_REQUESTS/<requester>/`, the one folder of the queue a seat may write (the table
above); it runs nothing.
`fleet-canonicals serve-requests`, started every minute outside every sandbox by a systemd user
timer (Linux) or a LaunchAgent (macOS), reads the queue and runs the plain verb, so the verb's own
pre-flight and handoff gate still apply, and a request is served within about two minutes. It reads
the sessions list from outside the sandbox, where the list is reliable. `resume` runs
`fleet-canonicals resume` on the canonical's last session: a flagless `claude --bg --resume <uuid>`
from the session's recorded directory, which continues the same session id. It refuses a seat with
`canonicalMcpConfig` ("A seat's own MCP server").

The runner cannot tell who wrote a file; a request records who it claims to be from (the calling
session's name, read from `CLAUDE_CODE_SESSION_ID` and the status-line usage file, else `--as`), so
the checks bound what any request can do, and every outcome is in a result file and the audit log.
No notification is sent. The runner refuses, in this order, a request that:

- is malformed (a field missing, extra or blank, a `time` that is not an integer, an `id` that is not
  its file name), names a verb other than the six (`up`, `down`, `refresh`, `resume`, `init`, `adhoc`), or
  carries an option such as `--force` or `--stub`;
- arrives while `requests/PAUSED` exists, or is older than `request-max-age`;
- arrives under a stop on everything, or while the record of stops can't be read (`fleet-stop list`), unless its verb is
  `down`. A `down` only ends work, so it is served, and its result says which of the two it passed. Its handoff check stays;
- names a canonical on `never-touch`, or one the fleet record does not declare for this machine (an
  `adhoc-` name is checked instead as "An ad hoc session" below says);
- names a canonical other than its requester, from a requester not on `request-any` (an ad hoc
  session's launch or stop, from anyone not on it);
- names its own requester, from a requester not on `request-any`, with a verb
  `request-own-verbs` leaves out (`request` refuses it first, and nothing is queued);
- is an `adhoc` launch whose folder, model or count breaks a bound in "An ad hoc session" below;
- asks a canonical's own `refresh`, unless `allow-self-refresh = true`. A session that runs
  `refresh` on itself is killed at the stop, and the harness crash-respawns the same session with
  `--resume`, reporting OK and refreshed nothing (measured 2026-08-29). A runner outside the
  session does win that race: its refresh replaced the session twice on 2026-12-07, on Claude Code
  2.1.337 (below, "Letting a coordinating seat refresh itself");
- shares its canonical with an older request in the same pass or one marked running (a runner that
  died mid-verb leaves one; remove it by hand);
- would exceed `request-limit-canonical` or `request-limit-fleet` in the past hour;
- is `up`, `refresh`, `resume` or `init` while the `seven_day_pct` of the newest file in
  `$XDG_RUNTIME_DIR/claude-usage/*.json` (by its `written_at`, else its mtime) is at or above
  `request-usage-threshold`, the canonical is not exempt, and the requester is not in `request-any`
  (the hub manages the active sessions at any usage level; Jeremy, 2026-11-19) (a file whose `seven_day_resets_at` has
  passed is skipped; with no files, usage is not checked). The newest, not the highest: a stopped
  session's file keeps the figure it last saw, including one from before a reset, and no usage override is active. `claude-usage-override status` is the reader: while
  it reports active, a start the threshold would have refused is served, and its result file and
  audit line carry a `usage_override` note naming the window it ran into. Every other check still
  applies. An expired or malformed override is not applied, and the refusal says which;
- is `up`, `resume` or `init` where `claude-trust-check` reports the canonical's project untrusted, or
  cannot read the trust state;
- names a canonical with no live row in `claude agents --json` while a live process holds the name:
  a Claude Code pid record under `~/.claude/sessions/` names it and its pid is running (on Linux,
  the same process, by the record's `procStart` against `/proc/<pid>/stat`). Measured 2026-11-08:
  a canonical resumed after an idle retirement ("Why an idle session stops") ran idle while the
  listing had its job as `done`, so `up` would have started a second session and `resume` respawned
  a running one. `up` and `resume` stay refused. A `down` or `refresh` waits instead of being refused, unless every
  live pid record for the name says `idle` and the session's transcript shows its last turn ended;
  then the process is treated as the session (see below), and a transcript that cannot be read
  refuses;
- is `down` or `refresh` while the session's listing or transcript cannot be read; or is `resume`
  while the session is running. For `resume`, running means a process: a live pid record holds the
  name, or the daemon roster lists a worker for the session, or the roster cannot be read. A
  session still listed with no process behind it, in any state (an idle retirement often leaves one
  `blocked`), is resumed, and the result says `done` only once the same session id is listed with a
  process again (a copy under a new id is `failed`, and nothing is closed).

**A request for a working session waits** rather than being refused: when the only check that
fails is that the session's listed state is not in `request-idle-states` or its transcript's last
turn has not ended, the request stays queued, its result file says `waiting`, and each pass checks
it again from the start. It is served once the session is idle, or refused as stale at
`request-max-age`, naming the wait. A waiting pass writes no audit line, so it does not count
against the rate limits. This is what lets a session request its own refresh: it is working when
it writes the request, and the runner serves a new request within seconds of the session going
idle. So the session must go idle: it ends its turn right after queueing, and on a statement, since
a turn that ends on a question leaves it listed `blocked`, which is not among
`request-idle-states`' defaults, and the request waits until it is stale. For the same reason a
session never waits on its own request: `follow` of the calling session's own name queues and
returns, whatever `--wait` says, because a follow waiting on the result keeps its session working
until the request is refused as stale (both measured on one self-refresh, 2026-12-07).

**Letting a coordinating seat refresh itself.** The defaults refuse it twice over: `never-touch`
names the default hub seat, so the queue never acts on it, and `allow-self-refresh` is `false`, so
no seat's request for its own refresh is served. A domain that wants its hub to manage its own
refresh sets both in `~/.config/fleet-canonicals/config`: `never-touch =` with the seat left out
(empty, if nothing else belongs there), and `allow-self-refresh = true`. The guard that keeps this
to the seat itself is the queue's per-seat folders: a seat's sandbox may write only its own folder,
and the runner takes the requester from the folder. What makes it safe was measured on 2026-12-07,
on Claude Code 2.1.337: the runner, outside the session, stopped it and launched a successor that
read its handoff, twice, rather than losing to the harness's crash-respawn of the same session. The
seat then parks, runs `fleet-canonicals follow <its own name>` (or `request refresh <its own name>
--reason <text>`), and ends its turn on a statement.

**Keeping every other seat's refresh and stop with the hub.** `allow-self-refresh = true` lets any
seat request its own refresh, not only the hub. A domain that wants one mediator to end every seat's
sitting sets `request-own-verbs` without `refresh` and `down` (for example `up resume init`): a seat
outside `request-any` is then refused its own refresh or stop, at `request` and by the runner, and
hands its park to the hub, which follows it. The hub, being on `request-any`, keeps its own. Loops a
seat could start by itself (park, refresh, park) then need the hub to take part in every turn of
them, which is why a domain that sets this may set the rate limits so high they never bind.

**A `down` or `refresh` of a seat a human prompted recently waits too** (kept by Jeremy on
2026-12-05, narrowed, at 5 minutes). The session record carries no sign that a human is attached, so
the age of the seat's last typed prompt in its transcript stands in for one: while that prompt is
under 5 minutes old (`HUMAN_RECENT_SECONDS` in `fleet-canonicals-queue`), the request stays queued
with a `waiting` result naming the age. Two requests are never held, because the seat has already
decided, usually on its human's word to park: a seat's request to stop or refresh itself, and any
request for a seat whose handoff pointer was recorded (its `# set-at` stamp) after that last typed
prompt, which is what `follow` carries out. A pointer that is missing, unstamped, or stamped in or
before the prompt's second leaves the hold in place. A held request goes stale only after
`request-max-age` plus the hold's 5 minutes, so a hold ends in a late run, not a stale refusal. Where
the session or its transcript cannot be found or opened, nothing is held on this account. Where the
transcript opens and then fails to read, the request is refused.

**A `down` or `refresh` of the seat a human is in is refused: the presence mark.** The hold above is
a fallback. The mark says which seat the human is in now, at most one. It is read each time, and stored
as no single value.

The mark has two sources. One is the human's last typed prompt in each seat's transcript, the reading
`status` shows as `user-active`. The other is the `set` and `clear` records that each writer appends to
its own `<request root>/<writer>/presence.jsonl`. The writer is the folder, never a field, as for a
request. So a seat's own-folder grant is all it needs, and no session gains access.

A launch text is not a prompt. It is the first prompt that `up`, `start`, `init`, `refresh`, `adhoc`
or `resume --fork` passes, and neither the mark nor the hold above counts it. The tool knows it by a
record. Before the launch it writes a SHA-256 of the whole prompt to `$FLEET_STATE/<name>.launches`.
A text with one character added or changed has another digest, so it counts as typed. Some texts have
no record:

- the text of a `resume` that wakes a session, and a `resume --prompt`, which count as typed;
- a launch whose record could not be written, which counts as typed, and the tool says so in one line.

One rule is older and stays. A launch prompt or an ad hoc opening with no stops above it is skipped by
its opening, whatever follows it. Any seat can write `$FLEET_STATE`, so the record is read only for a
text that opens as a launch text does. A session that can write `$FLEET_STATE` can still hide a typed
message that opens like a launch text, by recording that message's digest.

The record is read and written under a lock on `$FLEET_STATE`, so two launches at once both keep their
digest. After 5 seconds the launch writes without the lock, and one of the two digests can then be
lost: that launch text counts as typed. Only the first 64 KiB of a record are read.

The line Claude Code writes for an interrupted turn
(`[Request interrupted by user]`) is not a prompt either, unless typed text stands beside it.

A compaction's resume turn is not a prompt. Claude Code writes it as a `user` entry marked
`isCompactSummary`, and neither the mark nor the hold above counts it. So a compaction moves no clock,
and the first prompt he types after it starts one. A `/compact` typed by hand moves no clock either,
as no slash command counts.

A seat's clock starts at a typed prompt or an accepted `set`. The mark is the seat whose clock started
last. It ends 15 minutes after that start, or at a `clear` after it. The reader ignores each of these,
and `presence show` names it:

- a record in a seat's folder that names another seat (only a `request-any` folder may);
- every self-`set` after the first since the human's last prompt to that seat, whoever wrote the line;
- a record dated ahead of the reader's own clock;
- a `presence.jsonl` that is a link or not a regular file.

Where one seat's transcript opens and then fails to read, its typed prompts do not count, and the other
seats are read as before. The runner refuses a `down` or `refresh` of that seat.

`--human-ok` and a seat's own request do not pass that refusal. A person can still stop the seat from a
terminal with `fleet-canonicals down <name>`. `presence show` names each such seat.

Two shapes of line may be a prompt and cannot be read. One is a `user` line whose `message` is no object.
The other is a line with the word `user` that is nested too deep to parse. Such a line in any seat's
transcript, with no later typed prompt, refuses every queued `down` and `refresh`, whichever seat it is
for. The result names the transcript. The other requests are served. That holds until someone types to that
seat, or its session is replaced from a terminal.

An error in the check or the serving of one request ends that request only. The runner serves the rest.

- Before the claim, the request is refused. Its result gives the error, which names a file where one is the
  cause.
- When the verb itself raises, the request is `failed`, and it is never run a second time. Its
  `<id>.running.json` stays, so requests for the same name are refused. Look at `fleet-canonicals status`,
  then remove that file by hand.
- Where a result or a rename fails, the audit still has the true outcome. The pass serves the rest and then
  ends with an error that names each such request.

An error that no single request caused ends the pass, and the requests not served yet stay queued. These are
the queue folder, the sessions list, the audit, a program that cannot be started, and a machine with no files
or room left.

While a seat holds a live mark, `follow`, `request refresh` and `request down` for it are refused, with
nothing queued. The runner refuses the same at take-up, whenever the request was queued. None is held to
run when the mark ends. A seat's own request passes its own mark, unless the human typed to that seat
after the request was queued. `--human-ok` from a `request-any` requester passes the mark, and passes
`follow`'s `held:` line too. The hold above still acts, once the mark has moved to another seat or been
cleared.

A handoff pointer does not end the mark, since a park at a seat's context gate looks the same as one the
human ordered. So the seat clears its own mark when he orders the park or says he is leaving. Each
machine has its own mark: a prompt to a seat on another machine moves nothing here.

**An `up`, `refresh` or `resume` may carry a message, an order**: `fleet-canonicals request up
<name> --message <text>`, or `--message-file <path>` to read the text from a file when the request
is made (giving both is refused). It is for one seat and runs to at most 40 lines and 6,000
characters. Either limit refuses the request, at `request` and again in the runner, and nothing is
cut: commit a longer text and name its path in the message. At `up` and `refresh` the order stands
above the sentence that names the handoff, opens with a line naming the requester, and the prompt
says to do it first and then go on with the handoff. With no message the prompt is unchanged. A
`resume` wakes a session with no handoff sentence, so its message follows the wake's prompt, after a
line naming the requester. An order that cannot be delivered (the start is refused or fails, or the
seat is already running) is reported in the request's result as NOT delivered. It is recorded in the
request and its result; the audit line keeps its first 128 characters, as it does every free-text field it
copies from a request (the id and the name are the two it never cuts).

**An ad hoc session** is a background session the fleet record does not declare, started through
the queue for a one-off task: `fleet-canonicals request adhoc --dir <dir> --model <tier>
--prompt-file <file> --reason <text>`. With no declaration to bound it, each bound is a check, made
at `request` and again by the runner, which is the one that counts because the request file is its
requester's to write:

- Only a requester in `request-any` may ask (check `requester`).
- `--dir` must resolve, every link and `..` followed, to a directory strictly under the fleet root
  (`FLEET_ROOT`, default `~/Devel`, the root each `canonicalLaunchDir` is relative to), never the
  root itself. `request` stores the resolved path; the runner refuses a stored path that does not
  resolve to itself, so a link cannot be swapped in after the check (check `adhoc`).
- `--model` is required and has no default. It must be one of the tiers the subagent dispatch hook
  names (`haiku`, `sonnet`, `opus`) or a model the fleet record declares for a canonical; a name
  containing Fable is refused (check `adhoc`).
- The prompt is read from the file when the request is written and carried in it, so a file changed
  afterwards does not change the launch: at most 20,000 characters, refused above that, never
  truncated (check `shape`).
- The session is named `adhoc-<requester>-<UTC time>-<4 hex>`. The `adhoc-` prefix is reserved: a
  launch whose name is not that shape, names another requester, or is declared in the fleet record
  is refused (check `declared`).
- At most `request-adhoc-max` (3) run at once, counting live listing rows and live pid records under
  the prefix and the launches earlier in the same pass (check `adhoc-cap`).

The runner launches it with `fleet-canonicals adhoc`, a verb that refuses unless the runner started
it and checks the same things again, through the same launch code `up` uses: `claude --bg -n <name>
--model <tier> --settings <s> <prompt>` from the folder, with a scratch root of its own. The prompt is
a line naming the session and its requester, then the task; that kickoff is not counted as a typed
prompt by the human-recent hold. The settings give it no request folder, so it cannot use the queue,
and deny its file tools the whole queue directory. The result file and the audit line name the
requester, the folder, the model, the name (whole: a name over 128 characters is refused, which a
requester name over 101 characters would make, and `request adhoc` says so), and the prompt's
`prompt_sha256` and `prompt_chars`, not its text: the audit is never pruned and every seat can read it, while the served request file keeps
the text for the seven days a served file is kept.

It is stopped with `fleet-canonicals request down <name>` (from a `request-any` requester only) or
`fleet-canonicals down <name>` from a terminal. An `adhoc-` name is accepted for `down` only when the
audit records the queue launching it; the audit sits in the queue's root, which no seat can write, so
a session merely named so does not pass. For such a session `down` skips the handoff gate, which
protects a successor's handoff and an ad hoc session has neither. A stop of one that is working waits,
as any stop does. No other verb acts on one. `status` lists each live session under the prefix on an
`ADHOC` line, marked `(not launched by the request queue)` when the audit does not record it; these
lines do not change its exit status. `clean` leaves its scratch root alone, since the root is not
the shape of a declared canonical's; `down` removes it.

**A session listed `blocked` with no `waitingFor` is treated as idle only on evidence that it
parked.** Claude Code's agent view gives that state to a session whose last turn asked its human
something, and it keeps a stopped session listed that way after an idle retirement. A `down` or
`refresh` is served for one in two cases. First, a live process whose own pid record says `idle`, with a
handoff pointer set after the session started. Second, a session that is provably stopped, which
means no live pid record holds the name and the daemon's roster (`~/.claude/daemon/roster.json`,
`FLEET_DAEMON_ROSTER`) lists no worker for it, with a handoff pointer naming a placed file
(under `handoffs-search`, else `handoffs`) set after it started. Anything else waits: a busy
record, a roster worker, an unreadable roster, a pointer that is older than the session or names a
staged draft, or a real `waitingFor`. Pid records and the roster are both undocumented files.
A change to the pid records' format would make them read as "no live process", leaving the roster
as the only guard. A roster that cannot be read waits.

**A `working` row with no `waitingFor` is treated as idle only on two signals.** A turn end
sometimes writes no final job state, so the listing keeps saying `working` for an idle session
(seen for over an hour). A `down` or `refresh` is served for one when every live pid record for
its session says exactly `idle` (`shell` means a background shell still runs, `busy` a turn) and
its transcript's last turn ended. With no record, any other status or a turn in progress, the
request waits, and the reason says which signal failed.

**A seat whose job went `done` while its process lives.** The live listing omits a `done` job
(`claude agents --json --all` keeps it), so there is no row to stop. Run from a terminal,
`fleet-canonicals refresh` and `down` treat the live process, found through its pid record, as
the session: the same self-refusal, handoff gate and worktree warning apply, then the process is
stopped and its job removed, and `refresh` launches as declared. The output carries a `note` line
saying the seat was unlisted because its job is done.

A keep-alive, which would hold a canonical up against an idle retirement ("Why an idle session
stops"), is not built; the runner has the check's place for it and no hold can exist yet.

**Where the entries go.** The base declares the fleet's own two, `~/.local/state/fleet-canonicals`
and `~/.local/state/fleet-exchange`, in its sandbox grants (`home/.chezmoidata/sandbox-grants.toml`).
Every apply merges them into the user settings, `~/.claude/settings.json`, which cover every session.
`sandbox-grants check` says whether a machine has them ([`sandbox-grants.md`](sandbox-grants.md)).
What remains is the domain's, as `~/...` paths in its settings fragment, which the merge joins with
the base's: the hub adds its handoffs repository (`"~/Devel/coordination"`) if that is not its working
directory:

```json
{ "sandbox": { "filesystem": { "allowWrite": ["~/Devel/coordination"] } } }
```

A grant for one session alone goes in that seat's launch file (`canonicalLaunchSettings`, passed with
`--settings`), which applies to it only, on every machine. A project's `.claude/settings.local.json`
(`claudeLocalSettings`) and a subdirectory's `.claude/settings.json` (`claudeDirSettings`) also grant,
**except where managed settings make the sandbox admin-required**, where Claude Code ignores every
grant in them. Where several canonicals start in subdirectories of one repository, the root's
`settings.local.json` is shared by all of them, and Claude Code saves there an approval from any of
them: keep the root's to what every session may have, and run `claude-project-settings check`, which
reports a permission rule saved there as drift (skill `claude-config-layers`, §5a). Managed settings
outrank every other layer, and if they refuse an entry, the canonicals there cannot stage and the
human runs `stage` for them.

If the handoffs repository signs its commits and the sandbox blocks Unix sockets, the hub's `place`
cannot reach the signing agent; allow that socket or run `place` from a terminal.

## Setting up a new machine

Each step says what output proves it worked. Do them in order: a later step's check depends on an
earlier one.

1. **Prerequisites.** The base applied (`fleet-canonicals` and `fleet-decl` on `PATH`), `jq`, and a
   Claude Code with background sessions. Check: `claude agents --json` prints a JSON array.
2. **Declare the canonicals in the record.** Each project entry that has one sets these keys:
   - `canonical`, `canonicalIdentity` and `canonicalLaunchDir` (relative to `~/Devel`);
   - `canonicalLaunchModel` and `canonicalMachines`, which
     [`canonicalDefaults`](fleet-manifest.md#values-every-seat-shares-canonicaldefaults) may give to
     every seat;
   - for a seat with a role, `canonicalRole` and the keys that role needs
     ([`setting-up-a-seat.md`](setting-up-a-seat.md)). A first set to copy:
     [`starting-an-organization.md`](starting-an-organization.md).

   Run `hostname` on this machine first. List exactly what it prints. The match is whole and
   case-sensitive, and a mismatch makes the canonical silently unexpected here.
   On macOS, compare it with `scutil --get HostName`; if that is unset, `hostname` can change with
   the network. **The model is declared** because a launch with no `--model` takes the account's
   saved default, which one `/model` pick in any session rewrites for every later launch. Check:
   `fleet-decl --check` exits 0, and `fleet-canonicals list` shows `[runs on: <this hostname>]` for
   each.
3. **Write the config file** (the private layer deploys it; on a machine without one, by hand):

   ```ini
   # ~/.config/fleet-canonicals/config
   handoffs = ~/Devel/coordination/handoffs
   handoffs-search = ~/Devel/coordination
   hub = director-canonical
   place-commit = true
   # your name, as seats write it in a wait
   person-name = Alex
   # optional: the handoffs repository's gates, run on each draft at `stage`
   stage-check = ~/Devel/coordination/tools/check-handoff-draft
   ```

   `place-commit = true` requires `handoffs` to be inside a git repository. Check:
   `fleet-canonicals place --dry-run` prints `nothing to place` or `would place` lines. `no
   handoffs directory is configured`, `no handoffs directory at` or `is not inside a git repository`
   names the key that is wrong. With `stage-check` set, run the check by hand on a copy of a
   handoff with one defect planted that the handoffs repository's commit gates refuse: it must exit
   non-zero naming the defect, and exit 0 on the unaltered handoff.
4. **The sandbox entries.** The base's apply grants the fleet's state directories ("Where the entries
   go", above; `sandbox-grants check` prints no `MISSING` and no `NO DIR` line once it has); the domain adds
   the rest of the table, such as the hub's handoffs repository. Don't take exit 0 as the proof: a git hooks
   finding makes the check exit 1 on a correct machine. Check, in a session started after the change:
   `touch ~/.local/state/fleet-canonicals/.probe && rm ~/.local/state/fleet-canonicals/.probe`
   succeeds. If the base isn't applied yet, run it once before the change too, after `mkdir -p ~/.local/state/fleet-canonicals`
   from a terminal: it should fail there with `Read-only file system` or `Operation not permitted`,
   which is what shows the check can tell the two apart.
5. **Optionally, add the domain's halves of the skills** at `~/.dotlocal/skills/<skill>.md` for
   `parking-and-handoff`, `canonical-takeover` and `fleet-messaging`: the hub's
   name, the handoffs repository, whether messaging exists, who places on this machine and when.
   Each completes its skill and does not restate it. Check: the skill's last section names the file,
   and a session that loads the skill quotes it.
6. **Accept workspace trust** in each `canonicalLaunchDir` by starting `claude` there once
   interactively; Claude Code refuses a background launch in an untrusted directory. Check:
   `claude-trust-check` exits 0 (1 lists what is still untrusted; 3 means the state is unknown).
7. **Enable the session-state snapshot** ("The session-state snapshot"), from a terminal:
   - Linux: `systemctl --user enable --now fleet-canonicals-snapshot.timer`. Check:
     `jq .takenAtIso ~/.local/state/fleet-canonicals/sessions.json` moves every 15 seconds.
   - macOS: `launchagent-status reload local.dotfiles.fleet-canonicals-snapshot`, which loads it and
     records the load, so an apply that changes the plist reloads it.
     Check the same file; output goes to `~/Library/Logs/fleet-canonicals-snapshot.log`.
   - Where neither can be enabled: run `fleet-canonicals snapshot` from a terminal right before each
     command that needs one, from the next step on.
8. **Seed each canonical's first handoff**, since a launch needs a pointer to a file that exists.

   - Write a short kickoff: what the project is, and where its tracked state lives.
   - Put it in the `handoffs` tree, committed where that tree is in Git.
   - For a seat that has never run, run `fleet-canonicals init --handoff <path> <name>`: after
     `handoff --set` alone, its launch is refused.

   Check that `fleet-canonicals handoff <name>` prints a path under `stub-handoffs/`, and that
   `fleet-canonicals up --dry-run <name>` prints `would start`, not `REFUSED`.
9. **First `status`.** It needs the session snapshot of step 7.
   Check: one `<name> MISSING` line per canonical declared for this machine (a
   canonical set not to autostart reads `off (on demand)` and does not count), exit 1. A canonical with no line has a `canonicalMachines` that does not match `hostname`; exit 2
   (`could not run: claude agents --json`) is step 1.
10. **First `up`,** from a terminal. `fleet-canonicals up --dry-run` prints `would start <name>
   <dir> (<model>)` for each. Its last line is `would start <n>`. A `REFUSED` line is an incomplete declaration or a missing handoff
   (step 8), and says which. Then `fleet-canonicals up` prints `starting` lines and `started <n>`
   and exits 0; a `FAILED <name> launch exited <n>` line is the launch itself failing, often a
   sandboxed `up` (see "Sandbox and permissions"). Check: `fleet-canonicals status`
   shows `OK (<id>, started <time>)` for each, and each session's first reply confirms takeover.
11. **Optionally, enable the request runner** ("Requesting a lifecycle action"), from a terminal; it
    needs `uv` on `PATH`. Its queue is `~/.local/state/fleet-requests`, which no settings layer
    grants: `fleet-canonicals` grants each seat its own folder in the seat's `--settings` when it
    launches the seat, so a seat started some other way cannot request. Its canonicals must be declared in a fleet record
    for this machine (step 2): the runner acts on nothing else. Then:
    - Linux: `systemctl --user enable --now fleet-canonicals-requests.timer`. Check:
      `systemctl --user list-timers fleet-canonicals-requests.timer` shows a next run within a
      minute, and `journalctl --user -u fleet-canonicals-requests.service` shows a pass.
    - macOS: `launchagent-status reload local.dotfiles.fleet-canonicals-requests`, which loads it and
      records the load, so an apply that later changes the plist reloads it.
      Check: `launchctl print gui/$(id -u)/local.dotfiles.fleet-canonicals-requests` shows
      `run interval = 60 seconds`; its output goes to `~/Library/Logs/fleet-canonicals-requests.log`.
    - Where the LaunchAgent cannot be loaded (a managed Mac may refuse it): run
      `fleet-canonicals serve-requests --loop` in a tmux pane outside every sandbox. It serves the
      queue, then again every 60 seconds (`--interval SECONDS` changes that) until `Ctrl-C` or
      SIGTERM, which end it with status 0 between passes. A pass that fails is reported on stderr
      and the loop goes on. It does not survive a reboot or a closed pane; it is a fallback.

    Then prove a refusal from inside a session: `fleet-canonicals request up <a name declared for
    another machine> --reason probe --as <name>` must exit 1 naming the machine, and a request for
    a canonical that is running and working must come back refused with check `working` in its
    result file. Pause the runner with `touch ~/.local/state/fleet-requests/PAUSED`;
    disable it with `systemctl --user disable --now fleet-canonicals-requests.timer` or `launchctl
    bootout gui/$(id -u)/local.dotfiles.fleet-canonicals-requests`.

### Where hooks or messaging are absent

- **No scratch-cleanup hook:** nothing removes a session's `/tmp/c-…` root when the session ends
  outside `down`, `refresh` or `dedupe` (a crash, a daemon restart, a fork), and on macOS the base
  installs no rule that ages them. Run `fleet-canonicals clean --dry-run`, then
  `fleet-canonicals clean`, from a terminal now and then. It keeps any root a running session may
  own, any root younger than 10 minutes, and anything not of the exact shape, and exits 2 without
  removing anything when it cannot read the sessions list.
- **No ramp-down hook:** nothing interrupts a session at a usage threshold; the human calls the
  park (skill `parking-and-handoff`). Where a domain does install one, it should read
  `claude-usage-override status` as the queue does, so one override stands down every throttle.
- **No messaging:** coordination goes through handoff files and the human (skill `fleet-messaging`,
  no-messaging mode). Nobody tells the hub a handoff is staged: the human asks it to place, and
  `status`'s `handoff UNPLACED` lines are the reminder.
