# Why the messaging rules are what they are

Open this when you need the reason behind a rule on the `fleet-messaging` page. Path:
`~/.claude/skills/fleet-messaging/references/why.md`. The headings match the page's. The rules are on
the page and in the files it names; this file adds no rule.

## 1. Should this be sent at all?

Routing matters because every message costs the receiver a turn, and if their permission mode differs from yours it may also cost the human an approval click. A message to the wrong seat is noise in a session that owns none of it. A project-only question routed through the hub reaches the human later and stripped of the owning session's context.

## 2. To whom

Research inside a peer's project is asked of its canonical because an outside sweep lacks the project's context and reads whichever worktree it lands in, which may not hold the current work.

## 3. How to send (the address)

On the first message of a new exchange the name is qualified with the reference `ListAgents` shows, because a name can have recently changed hands.
