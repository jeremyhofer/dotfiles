# How to send a message

Open this before the first message of an exchange. Path:
`~/.claude/skills/fleet-messaging/references/how-to-send.md`. These are the bullets of section 3 of the page.

- **Find the address with `ListAgents`.** The name is the address. On the first message of a new exchange, qualify the name with the reference `ListAgents` shows now. A name can pass to a new session at a refresh. The exchange's next messages may use the bare name.
- **To reply, copy the incoming message's `from` as your `to`.**
- **Make the first line self-contained.** The receiving human sees only the first line until they expand it. Say what this is, what you need back, and whether it blocks anything.
- **Send the text itself.** An `@path` attaches nothing on the receiving side.
- **If you need nothing back, say "No reply needed".**
