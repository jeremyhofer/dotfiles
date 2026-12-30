# Passing files between sessions

Open this when you hand a peer a file, a tool or a log. Path:
`~/.claude/skills/fleet-messaging/references/passing-files.md`.

### Passing files between sessions

A session's temp directory goes away when that session ends, so a `$TMPDIR` path handed to a peer can vanish before it is read. By file kind:
- **A reusable tool:** propose it as a shared tool to whoever owns the shared tooling (the hub, unless the domain half names another seat); one passed around through scratch is a standard nobody owns.
- **Small text** (a brief, a list, a short log excerpt): inline in the message.
- **A larger one-off artifact:** a directory outside session scratch that persists long enough, per the domain half if one exists. Treat it as a hand-off, never a home; delete it once the receiver confirms and let the owner commit anything still needed.
