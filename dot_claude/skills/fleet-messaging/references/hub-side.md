# The hub's side

Open this when you are the hub: relaying a cross-project question, receiving an item, or arming the
`fleet-wait` heartbeat. Path: `~/.claude/skills/fleet-messaging/references/hub-side.md`.

## 6. The hub's side

When the hub relays a cross-project question it asks the human once, groups what it brings by topic, finishes one topic before it starts another and tells the human when it changes topic, and returns the answer to every canonical that needed it. When a seat sends the hub a question for the human about its own project, the hub checks it and takes it to the human the same way. It sends the question back when it has no `Searched:` line, and tells the seat to decide when the decision is the seat's own.

### Staying awake: the hub's heartbeat

An idle session does nothing until something wakes it. Where a session has neither a scheduling tool (CronCreate) nor `/loop`, the hub keeps **one** `fleet-wait` armed through its Bash tool's background mode, since a background command that exits wakes its session, idle or not:

```sh
fleet-wait --heartbeat 30m          # run with run_in_background: true
```

Keep the heartbeat at 55 minutes or under, which `fleet-wait` enforces: a wake after the main conversation's one-hour prompt cache has expired rewrites the session's whole context instead of reading it. It exits at the earliest of 30 minutes or a fleet change since it started (a request result, a slot request waiting on a free slot, a staged handoff, a live seat gone, a seat passing the high or the critical context level, new alerts or an alerts copy that stopped or can't be read, the session snapshot going stale, and with `--ci` the CI run), one line per reason. A slot request already waiting when it starts wakes it at once, so a request left queued on purpose wakes the hub on every re-arm until it is granted or dropped. On each wake: read its lines, sweep what they name (a heartbeat line means a routine sweep), then arm the next one. A line on a seat's context means: if that seat isn't parking, ask it to. Don't ask a seat between the watch and the high level to park, since a park starts at the high level. Exactly one at a time: arm the next only after reading the last, and stop it (TaskStop) before a park or refresh. A second one for the same session is refused (`REFUSED`, exit 2) while the first still runs, and a stopped one, even killed, frees the way at once; `fleet-wait --armed` lists what is armed. Its first line says what it watches and what it does not; read it on the first arm on a machine. Inside a sandbox `--ci` is usually unavailable, because `ci-trigger` reaches the node only when it is the whole command, so the first line says CI is not watched, and the hub runs `ci-trigger status` bare on each wake instead. Where the hub has a scheduling tool, this still replaces a hand-rolled watcher loop.

Not yet measured (2026-11-12): whether a session waiting on a background command still counts as idle for Claude Code's idle stop of an unattached session after about an hour, and whether a managed machine allows background Bash at all. A pinned session (Ctrl+T in the agents view) is exempt from the idle stop either way.
