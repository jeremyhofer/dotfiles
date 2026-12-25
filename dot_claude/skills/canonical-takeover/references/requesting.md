# Requesting from a sandbox, in full

This page holds the parts of the section 'Requesting from a sandbox' that SKILL.md gives in short form or not at all. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

## The runner

Where the machine's owner has enabled the request runner (the base's
`docs/reference/fleet-sessions.md`, "Requesting a lifecycle action"), a session asks for a lifecycle
action instead of running it (the runner is a timer or LaunchAgent, or, on a Mac that cannot load
the LaunchAgent, `fleet-canonicals serve-requests --loop` in a tmux pane).

`fleet-canonicals request` writes one file and runs nothing; the runner, outside every sandbox, checks it within a minute
and runs the plain verb, so the pre-flight and the handoff gate still apply. The outcome is in
`~/.local/state/fleet-requests/<requester>/<id>.result.json` (the path `request` prints); read it
rather than assuming success. A seat writes only its own folder there, so it requests only as itself.

If no result file appears within a few minutes, check that the runner runs: its timer or
LaunchAgent, or the `--loop` pane.

## Who may request what

- **A canonical requests only its own actions.** A request naming another canonical is refused
  unless the requester is on the config's `request-any` list (by default the director seat). Its
  own are limited too where the config's `request-own-verbs` leaves a verb out: a domain that keeps
  `refresh` and `down` with the hub has every other seat hand its park to the hub, which follows
  it. The
  requester is your session's name, read from the session; `--as` only names it where it cannot be
  read, such as a terminal, and cannot contradict it. Until a director runs, another canonical's
  action is the human's, from a terminal.

## The self-refresh measurement

Both failures (a session that waits on its own request, and a turn that ends on a question) were
measured on one self-refresh (2026-12-07).

## `resume`, `--message` and the other refusals

- **`resume`** runs `fleet-canonicals resume <name>` (the wake in place, `lifecycle-verbs.md`) on the canonical's
  last session, for a session that stopped without parking; `up` starts a fresh one from its
  handoff. A queued `resume` of a seat with `canonicalMcpConfig` fails and names the request to make instead.
  `--message` (or `--message-file`; at most 40 lines and 6,000 characters) is accepted on it as on `up` and
  `refresh`. On `up` and `refresh` it is an order the seat sees above its handoff and does first; on `resume` it follows
  the woken session's prompt.
  A session the list still shows, in any state (an idle stop often leaves one `blocked`), is
  resumed only when no live pid record holds the name and the daemon roster
  (`~/.claude/daemon/roster.json`) lists no worker for it (the snapshot reads such a seat
  `stopped`, which the verb accepts), and the result says `done` only once the same id is listed
  with a process again; a copy under a new id is `failed`. A live process is refused, whatever its
  row says.
- Also refused, at the default limits:
  - a second request for a canonical already queued;
  - an action past three per canonical an hour, or past the fleet's limit (the larger of 10 and
    twice the seats declared for this machine);
  - a starting verb (`up`, `refresh`, `resume`) at 85% of the 7-day window. A canonical on
    `request-usage-exempt`, a requester on `request-any` and an active usage override
    (`claude-usage-override status`) pass it;
  - `up` or `resume` in an untrusted workspace;
  - `up` or `resume` for a name a live process holds while the sessions list shows no live row for
    it (check `live-process`: the list cannot be trusted for that canonical, so the human acts). A
    `down` or `refresh` waits instead, until the process reads idle and its last turn has ended. It
    is refused if the transcript cannot be read;
  - anything while `requests/PAUSED` exists.
