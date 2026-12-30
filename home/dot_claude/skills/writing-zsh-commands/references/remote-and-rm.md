# Sections 7 and 18: running on a remote host, and `rm` on a variable path

This page holds the whole text of sections 7 and 18, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

## 7. Running commands on a remote host — heredoc, never nested quotes

```zsh
ssh host 'zsh -ls' <<'REMOTE'
cd ~/some/dir && ./do-thing
REMOTE
```

`ssh host 'zsh -c "…"'` nests three levels of quoting: local escaping breaks, and globs, `!` and
leading `=` detonate on the **remote** side. A single-quoted heredoc delimiter (`<<'REMOTE'`) means
zero local expansion, and `-ls` / `-s` read the script from stdin.

**A non-interactive shell never reads `.zshrc`**, so shell *functions and aliases do not exist over
SSH*. If something works when typed by hand but reports `command not found` remotely, that is why —
it needs to be a real script on `PATH`, not a function. The same goes for a `PATH` entry that only
`.zshrc` adds: a tool found interactively can be `command not found` over SSH (seen with `chezmoi`
over SSH to a Mac). Call it by full path, or use a login shell (`zsh -ls`) if `.zprofile` adds it.

## 18. LOUD — `rm` on a path built from a variable is refused, and should be

`rm -rf $B/build` is `rm -rf /build` the moment `B` is empty, and auto mode's permission check refuses it on sight ("Dangerous rm operation on
possibly-empty variable path"). That a variable happens to be set this time is exactly the
assumption the check exists to refuse, so do not argue with it. In order of preference:

- **Do not delete.** Give each run a fresh name and refuse one that exists
  (`[ -e "$d" ] && { echo "$d exists" >&2; exit 1; }`); let the session's scratch directory go
  with the session.
- **Name the path literally**, when it is one known directory.
- **Make an empty variable an error:** `rm -rf -- "${B:?}/${n:?}-origin.git"`. `${var:?}` stops
  the command when the variable is unset or empty.

`set -u` does not cover it: it catches an unset variable, not an empty one.

If an edit removed lines you need, look in `~/.claude/projects`. Each session's record there keeps them.
Where the folder is closed to you, don't read it by another route: say which lines are lost.
