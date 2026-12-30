# `claude-context-probe --fleet`: each row, and what a background session needs

A row reads `yes`, `no`, or `INCONCLUSIVE (reason)`. But the `tool` rows read `present`, `absent` or
`INCONCLUSIVE (session failed)`, and the `append-` rows can read `INVALID (...)`. The summary
carries no paths, names or values, so it can be retyped. Every session it started is removed, even on failure, along with its
transcripts and temp dir (`--keep` keeps only the temp dir).

| Row | `yes` means |
| --- | --- |
| `bg-launch` | `claude --bg -n <name> --model haiku --settings ...` started a session and exited 0 |
| `agents-json` | `claude agents --json` lists it with an id, name, session id and cwd. Measured on 2.1.285, a row has exactly `cwd id kind name sessionId startedAt state` (state seen: `working`, `blocked`) |
| `agents-pid`, `agents-state` | informational: rows carry a `pid`, rows carry a `state`. 2.1.285 has no `pid`; a tool that keys liveness on it needs to know. Liveness in the rows below uses `pid` when present, else `state` (any value other than an exited or completed one counts as live) |
| `settings-env` | an env var set through `--settings` reached the session's shell |
| `tmpdir` | `CLAUDE_CODE_TMPDIR` from `--settings` decided the session's `TMPDIR` |
| `transcript` | the session's `.jsonl` transcript exists under the Claude config dir's `projects` folder |
| `attach` | `claude attach` ran and killing it left the session listed and live |
| `resume-bg` | `--bg --resume <session id>` started a second, listed session |
| `rm` | `claude rm` removed the row and left the transcript |
| `respawn` | after its process was killed, a session with the same name came back on a new pid; `INCONCLUSIVE` where rows carry no pid |
| `model <alias>` | `claude -p --model <alias>` answered, for `haiku`, `sonnet`, `opus`, `opus[1m]` |
| `append-launch` | a session launched with `--append-system-prompt-file` reported the file's codeword. Positive control: the working directory's `CLAUDE.md`; negative: a file nothing references (`INVALID` if seen) |
| `append-resume` | a session launched with the file, after one turn, then continued with `--bg --resume` WITHOUT passing it again, still reported the codeword: the file is part of the session, not only of its first launch |
| `tool <name>` | `present` or `absent` from the session's own list of tool names, for `Agent`, `Workflow`, `EnterWorktree`, `SendMessage`, `ListAgents`; `Bash` is reported present only, since `run_in_background` is a parameter of it that a name list cannot show. Each reads `INCONCLUSIVE (session failed)` when that session exits non-zero |

**A background session refuses an untrusted workspace** ("Workspace not trusted", seen on 2.1.322),
and the temp directory is never trusted, so there `bg-launch` reads `no` and a note names the way
out: `--fleet-dir DIR` starts the sessions in a fresh directory inside DIR and removes it after.
DIR must sit inside a project whose trust prompt was accepted, and the directory the probe makes
there has no `.git` of its own: a nested repository does not inherit its parent's trust. From
inside an agent sandbox, `--bg` cannot start at all (it cannot create `~/.claude/jobs/<id>`), so
the fleet checks need a terminal.

A `no` on `bg-launch` makes the rows that need a session `INCONCLUSIVE`; it reads
`no (exit N: <first line of the launch's stderr>)`, so the cause shows before anyone guesses at it. The exit status is
non-zero unless every row before `tool` is `yes`, apart from the two informational `agents-` rows
and a `respawn` that reads `INCONCLUSIVE (no pid ...)`.
