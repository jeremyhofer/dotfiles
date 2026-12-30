# How you can tell it went wrong: the full list

This page holds the whole list of symptoms and the section each one points to. "§N" names the numbered section of SKILL.md of that number.

- **`no matches found: <thing>`** — an unquoted glob, often inside an option value (§2).
- **`bad option: -`** — `print`/`echo` ate your leading dash (§5).
- **A search returned nothing, and you are about to report "not present"** — check the argument
  count first (§1), then check whether the tree is gitignored (§8). This is the failure that
  corrupts conclusions rather than commands.
- **A path or ref in an error message is missing exactly one letter** (`…ests/`, `…ooks/`) — a
  colon after an unbraced variable ate it (§9).
- **A check passed that you expected to fail** — suspect the pipeline exit status (§3) before
  believing it. A gate that cannot fail proves nothing.
- **`zsh: <word> not found` where `<word>` is part of your own text** (`== not found`) — an
  argument starts with `=` (§10), in a script, `zsh -c` or a remote shell; the Bash tool's own
  command line does not expand it.
- **A commit message is missing a phrase you wrote in backticks** — command substitution ran
  inside a double-quoted `-m` (§11).
- **`command not found` only over SSH** — you are calling a shell function, or a tool whose `PATH`
  entry only `.zshrc` adds, in a non-interactive shell (§7).
- **`read-only variable: status`** — `status` is `$?` under another name (§5b).
- **`bad substitution`** on `${!…}` — bash indirect expansion; zsh spells it `${(P)…}` / `${(k)…}` (§6).
- **`defining function based on alias`** — the function name is an alias (§13).
- **After `defining function based on alias`, a program started that the command did not name** (a
  window opened, a push ran) — the call ran the alias in place of the function (§13).
- **`read-only file system: /tmp/…`** — write to `$TMPDIR` (§14).
- **`unmatched '`** — an apostrophe in prose closed a single-quoted string (§15).
- **A command that runs jobs in parallel finishes them but never prints what follows `wait`**, or a
  background task hits its time limit after its work is done — a bare `wait` (§17).
- **`Blocked: sleep …`** — wait in the background, not in the foreground (§17).
- **`Dangerous rm operation on possibly-empty variable path`** — do not delete, or guard with
  `${var:?}` (§18).
- **A `cd` refused with a message that names a deny rule**, for a folder the command never touches —
  the path check could not resolve the `cd` target. Write no glob in a `cd` (§19).
