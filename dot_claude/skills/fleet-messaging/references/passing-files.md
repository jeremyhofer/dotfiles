# Passing files between sessions

Open this when you hand a peer a file, a tool or a log. Path:
`~/.claude/skills/fleet-messaging/references/passing-files.md`.

### Passing files between sessions

A session's temp directory goes away when that session ends, so a `$TMPDIR` path handed to a peer can vanish before it is read. By file kind:
- **A reusable tool:** propose it as a shared tool to whoever owns the shared tooling (the hub, unless the domain half names another seat); one passed around through scratch is a standard nobody owns.
- **Small text** (a brief, a list, a short log excerpt): inline in the message.
- **A larger one-off artifact:** the exchange folder `~/.local/state/fleet-exchange/<from>-to-<to>/`. <!-- scratch-ok: the rule names the folder; nothing here depends on a file in it --> On Linux, nobody deletes its files by hand: `~/.config/user-tmpfiles.d/claude-scratch.conf` removes each one after seven days unwritten. On macOS nothing ages them, so the receiver deletes a file once it has copied what it needs. The folder is a hand-off, never a home. Anything a session needs after the seven days goes into a committed document first.
