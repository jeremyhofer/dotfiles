# Arming a resume after a usage window resets

Open this when you arm a resume. Path:
`~/.claude/skills/parking-and-handoff/references/arming-a-resume.md`.

Whether a session may arm one without asking is the domain's call; the domain half says. The mechanics
are decided by one question: will a session still be alive to wake up?

- **A live session that will continue (the normal case):** `fleet-canonicals wait-for-reset`, run
  through the Bash tool with `run_in_background: true`. It blocks until the window resets and exits;
  the harness re-invokes the session on exit, so the session resumes itself. It launches nothing and
  leaves nothing to clean up.
- **No session will be alive:** `fleet-canonicals resume-at &`, the same wait followed by `up`. Run
  it from a terminal. Inside a sandbox it refuses before it waits. There, ask the human to run it.
  `fleet-canonicals request up <seat> --reason '<why>'` only starts one seat now.

Both read the reset time from a cached status-line payload, the only place Claude Code reports rate
limits, where this machine has a status line that caches it. They wait for a **5-hour** window only:
on a plan whose only rolling limit is the 7-day window they refuse and name the weekly reset, since a
weekly reset can be days off and is a pause to wait out or a session to end, not a timer to set.
**`--at '<time>'` waits for a time you choose** and is the form to use when no reset time is cached or
the plan has no 5-hour window. `--dry-run` reports without waiting.

**Do not hand-roll a `sleep` instead.** Resolving the reset time, converting it to a delay and getting
the sign right is the fiddly part, and a wrong delay fails silently, indistinguishable from a correct
arm.

1. **Never call a trigger armed until it is seen running.** `wait-for-reset` prints `ARMED pid <n>`
   first; confirm the line appeared and the process is alive. A trigger reported but never armed is
   worse than none, because it is relied on.
2. **State what was armed in one line:** the mechanism and the fire time.
3. **Then go idle.** Arming is the whole task. Fixing something noticed in passing spends the window
   the trigger exists to protect, at the moment the account has least to give. Anything found is a
   one-line note for after the reset.
