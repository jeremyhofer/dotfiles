# A removed Claude environment variable and the Claude daemon

## What a running session does with `env` keys

The `env` keys: in an ordinary running session, added or changed keys apply live. Before build
2.1.329, such a session keeps a removed key until its next start. A background session keeps a
removed key until the Claude daemon restarts (the next section).

## The removed key and the daemon

**Rule:** when a key is removed from a settings file's `env`, the person at the machine must
restart the Claude daemon. Then that person must launch each background session fresh. Until then,
a background session can run on the old value.

The long-running Claude daemon starts every background session, and each one inherits the daemon's
process environment. Claude Code puts a variable that no settings source sets back to the value its
process started with. So a session launched after the removal still gets the old value from a daemon
started before it. Restarting the session alone does not help: its next start inherits the same
daemon. A session launched before the daemon restart keeps the old value until it is launched again.

This was seen on 2026-12-21. An apply removed `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, but a daemon started
earlier kept it at 50. Every background session then compacted near 190k tokens instead of near 367k.

An added or changed key is different: a settings source sets it. An added or changed key is not measured.

A session must not run the step itself. The step runs outside every Claude session, and the stop
ends every background session. Hand the step to the person at the machine, to run after the apply
has finished. The lines below also print on `chezmoi diff` and `chezmoi status`, and a restart
before the apply achieves nothing. The step:

1. Park each long-running session that can park. The stop ends every background session on the
   machine, parked or not.
2. At the machine itself, in a plain terminal outside any Claude session and not over SSH, run
   `claude daemon stop --any`.
3. Launch each background session fresh. Where it is a fleet seat that parked, run
   `fleet-canonicals refresh <name>`. Where it is a seat that could not park, run
   `fleet-canonicals resume <name>`.

The settings apply prints this step. It compares only the user settings file it writes,
`~/.claude/settings.json`. When a key leaves that file's `env`, the merge prints one
`modify_settings.json: Claude env keys removed` line on stderr, naming the keys and giving the step.
When a key is added or changed, one `modify_settings.json: Claude env keys added or changed` line
prints with no step: its effect on a background session is not measured. On a new machine every
key reads as added, so no step prints. No line names a value, and no line stops the apply.

An `env` change in managed settings, or in a session's own launch settings file (`--settings`, a
seat's `canonicalLaunchSettings`), prints no line. A key removed there needs the same step by hand.
