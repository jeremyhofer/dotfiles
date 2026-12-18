# Sections 9 to 12: colon after a variable, `=word`, backticks in a commit message, git pathspec

This page holds the whole text of sections 9, 10, 11 and 12, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

## 9. SILENT — `$var:something` eats the next letter (history modifiers), and QUOTES DON'T HELP

zsh applies **history modifiers** to an unbraced parameter expansion. `$ref:t` means "the tail of
`$ref`" — so writing a colon-separated argument built from a variable silently loses a character:

```
ref=22cc96be
echo "$ref:tests/foo.sh"     # -> 22cc96beests/foo.sh    the `t` is GONE
echo "${ref}:tests/foo.sh"   # -> 22cc96be:tests/foo.sh  correct
```

**Two things make this worse than it looks:**

- **Double quotes do NOT protect you.** This is the opposite of the usual instinct, and it is why
  the bug survives review — the line already looks quoted-and-safe.
- **It is not only `:t`.** `:h` `:r` `:e` `:a` and others are all modifiers, so `$ref:hooks/…`,
  `$ref:README`, `$ref:etc/…` and `$ref:api/…` break the same way, each eating its first letter.

**Where it actually bites:** `git` refspecs, which are colon-separated by design.
`git show "$ref:tests/x"` reads a path that does not exist; `git show` then fails with a message
about the mangled path, which reads like the file is missing rather than like a quoting bug.
`HEAD:tests/x` is fine because it is a literal — the trap needs a VARIABLE on the left.

**Rule: brace any parameter followed by a colon.** `"${ref}:path"`, always. If you are writing a
refspec, a `host:path` scp target, or anything else colon-delimited from a variable, the braces are
not optional style.

## 10. LOUD — a word starting with `=` is a command lookup (EQUALS expansion)

zsh expands `=word` to the full path of the command `word`, the same as `$(which word)`. So a
banner or separator that starts with `=` runs a lookup and fails:

```
echo === RESULT ===        # -> zsh: == not found     (the whole command dies)
echo "=== RESULT ==="      # correct: quoted
print -r -- '=== RESULT ==='
```

It is loud, which is the good news. The bad news is that it tends to sit in the middle of a long
compound command, so everything before it ran and everything after it did not. Quote any argument
that starts with `=`.

**Where it does not fire: a command typed into Claude Code's Bash tool.** Measured on Claude Code
2.1.328 (2026-11-19): the tool's shell runs with `noequals` (`setopt` lists it), so `echo ====` and
`[ a == a ]` work there. Every other zsh still expands `=word`: a script, `zsh -c '…'` and
`zsh -fc '…'` typed into the same tool (both measured failing with `=== not found`), a hook, and a
shell on a remote host. So the rule stands for anything that is not the tool's own command line,
and quoting costs nothing there either, which keeps a command correct when it is pasted into a
script or a Claude Code release changes the option.

## 11. SILENT — backticks inside a double-quoted `git commit -m` RUN

Inside double quotes, `` `...` `` is command substitution in every POSIX shell, zsh included. A
commit message that cites code the usual markdown way, `-m "the fix is `uv tool install` once"`,
runs `uv tool install` and pastes its output (usually nothing) into the message. There is no error
and the exit status is 0; the message just silently loses the phrase. It is the sharpest of these
traps because it is found after the push, when fixing it needs a history rewrite.

Single-quoting `-m` is not the fix, because prose contains apostrophes. Feed the message on stdin
from a quoted heredoc instead:

```
git commit -F - <<'MSG'
subject line

The fix is `uv tool install` once from an unsandboxed shell.
MSG
```

The quoted delimiter (`<<'MSG'`) turns off every expansion inside, backticks and `$` alike.

## 12. SILENT — a git pathspec `dir/**/*.md` skips the files directly in `dir/`

Not zsh, but it fails the same way: a subset at exit 0. Without the `:(glob)` magic, git matches a
pathspec with `fnmatch` where `*` already crosses `/`, so `**/` demands one MORE directory level and
the top-level files drop out:

```
git ls-files -- 'docs/**/*.md'          # docs/sub/deep.md          (docs/top.md MISSING)
git ls-files -- 'docs/*.md'             # docs/sub/deep.md docs/top.md
git ls-files -- ':(glob)docs/**/*.md'   # docs/sub/deep.md docs/top.md
```

Use `docs/*.md` for the whole tree, or `:(glob)` when you want `**` to mean what it means in zsh.
A gate that enumerated with the first form once judged zero top-level documents and passed.
