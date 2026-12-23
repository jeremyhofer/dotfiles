# The director's name, and before one runs

Open this when you need the director's name, or when no director is running yet. Path:
`~/.claude/skills/fleet-messaging/references/before-a-director.md`.

Every setup has a director once its fleet record declares it; its name is `director-canonical` unless the domain's `fleet-canonicals` config names another in `request-any`, `never-touch` and `slot-arbiter`. Until it is declared and running, it is absent, and "Before a director runs" below applies.

### Before a director runs

A new machine's sessions start before its director does. Until `ListAgents` (or `fleet-canonicals status`) shows the director, send nothing to it: a cross-project question or finding goes to the human in your own session, plainly marked cross-project, and into your handoff, as in no-messaging mode. Asks of a specific peer are unaffected.
