# No-messaging mode

Open this when you are in no-messaging mode (section 0 of the `fleet-messaging` page): neither
`ListAgents` nor `SendMessage` exists (an older Claude Code build, a managed machine, a restricted session).
There is no channel to a peer or hub. Nothing can be "sent". Path: `~/.claude/skills/fleet-messaging/references/no-messaging.md`.

| Messaging mode would send... | No-messaging mode does |
| --- | --- |
| Question or result for the human | Ask the human in your own session; same rule, no relay |
| Cross-project question or finding for the hub | Tell the human, plainly marked cross-project, and write it into your handoff file so the next session sees it |
| Ask of a specific peer | Write the ask in a file in the repo or a shared handoff directory that the peer's session reads, and tell the human to carry the pointer. It is a note, not a delivery: nothing says the peer will read it |
| Reply to a peer | Not applicable. If a peer's file asks for something, answer in a file next to it and tell the human |

Handoff-file rules: it must read cold (every reference resolves for a reader with none of your context), state what you need back and from whom, and name the date. Do not put it under `$TMPDIR` or the session scratch directory: those are session-lifetime, and a scratch cleanup may or may not exist on this machine, so never rely on either surviving. Put anything a successor must read in the repository (committed) or a directory you know persists.
