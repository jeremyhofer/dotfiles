# Other lifecycle verbs: why they are the human's, `resume`, scratch directories

This page holds the parts of the section 'Other lifecycle verbs' that are not on SKILL.md. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Each lifecycle verb acts on the list of live sessions, and inside a session's sandbox that list can be wrong: on a
machine whose sandbox could not reach the session service, every other session read as stopped, so
`up` would duplicate them and `clean` would remove their scratch roots (the base's
`docs/reference/fleet-sessions.md`, "Sandbox and permissions").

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
  Control, the declared model, context, a new scratch root). It closes the older rows once the copy
  is seen. It exits nonzero when it leaves an old session running or keeps an old row. A woken seat that was working in a git worktree enters it again with the
  `EnterWorktree` tool's `path` argument; the wake restores the recording directory, not the tool's worktree state.
- A seat with `canonicalMcpConfig` in the fleet record is never woken in place: `resume` refuses it and
  names `up` or `refresh`.
- The scratch directories each launch creates are removed by `down`, `refresh` and `dedupe`; where
  no cleanup hook runs, `fleet-canonicals clean` sweeps the ones whose session is gone (run
  `--dry-run` first; it keeps anything it cannot prove orphaned).
