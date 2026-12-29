# The hub's side

Open this when you are the hub: relaying a cross-project question, receiving an item, or arming the
`fleet-wait` heartbeat. Path: `~/.claude/skills/fleet-messaging/references/hub-side.md`.

## 8. The hub's side

Seats file their questions for the human with `asks add`, which refuses one with no search recorded. The hub reads them from `asks list`. It takes them to the human grouped by topic, and asks once for a question that more than one seat shares. It finishes one topic before it starts another, and tells the human when it changes topic.

It records each answer with `asks answer`, in the human's words with the time. Each seat the question names is shown the answer when it next starts. A session that stays up is told nothing: it runs `asks show <id>` at each wake and before it takes up the work that waits. When the decision is the seat's own, the hub tells the seat to decide.

When one question takes the place of another, the hub runs `asks replace <old> <new>`. The director may do this for any two questions, a disputed id among them. The old one leaves the list, and its seats are shown the answer to the new one. `asks answer` refuses a replaced question and names the one that is open now.

### Staying awake: the hub's heartbeat

An idle session does nothing until something wakes it. Where a session has neither a scheduling tool (CronCreate) nor `/loop`, the hub keeps **one** `fleet-wait` armed through its Bash tool's background mode, since a background command that exits wakes its session, idle or not:

```sh
fleet-wait --heartbeat 30m          # run with run_in_background: true
```

At each arm, start `fleet-wait` first. When its first line is out, run `fleet-canonicals status`, and act on each `handoff UNPLACED` line. `fleet-wait` takes the files present at its start as known, so it never reports them.

Keep the heartbeat at 55 minutes or under, which `fleet-wait` enforces: a wake after the main conversation's one-hour prompt cache has expired rewrites the session's whole context instead of reading it. It exits at the earliest of 30 minutes or a fleet change since it started (a request result, a slot request waiting on a free slot, a staged handoff, a live seat gone, a seat passing the high or the critical context level, new alerts or an alerts copy that stopped or can't be read, the session snapshot going stale, for the director an idle or a blocked seat, and with `--ci` the CI run), one line per reason. A slot request already waiting when it starts wakes it at once, so a request left queued on purpose wakes the hub on every re-arm until it is granted or dropped. On each wake: read its lines, sweep what they name (a heartbeat line means a routine sweep), then arm the next one. A line on a seat's context means: if that seat isn't parking, ask it to. Don't ask a seat between the watch and the high level to park, since a park starts at the high level. Exactly one at a time: arm the next only after reading the last, and stop it (TaskStop) before a park or refresh. A second one for the same session is refused (`REFUSED`, exit 2) while the first still runs, and a stopped one, even killed, frees the way at once; `fleet-wait --armed` lists what is armed. Its first line says what it watches and what it does not; read it on the first arm on a machine. Inside a sandbox `--ci` is usually unavailable, because `ci-trigger` reaches the node only when it is the whole command, so the first line says CI is not watched, and the hub runs `ci-trigger status` bare on each wake instead. Where the hub has a scheduling tool, this still replaces a hand-rolled watcher loop.

Not yet measured (2026-11-12): whether a session waiting on a background command still counts as idle for Claude Code's idle stop of an unattached session after about an hour, and whether a managed machine allows background Bash at all. A pinned session (Ctrl+T in the agents view) is exempt from the idle stop either way.
