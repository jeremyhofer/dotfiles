# Sections 13 to 16: alias names, /tmp, apostrophes in prose, bounding scans

This page holds the whole text of sections 13, 14, 15 and 16, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

## 13. LOUD — a function cannot take a name that is already an alias

```zsh
g() { git status; }     # with `alias g=…` loaded:
# defining function based on alias `g'
# parse error near `()'
```

zsh expands the alias before it sees the `()`, so the definition itself is a syntax error. Even the
`function g { … }` form, which does define it, loses at call time, because the alias is expanded
first. Pick a name that is not an alias; `whence -w <name>` says what a name currently is. Seen in
test fixtures that used short helper names like `g`.

## 15. LOUD — prose inside single quotes ends at its first apostrophe

`git commit -m 'don't stage it'` fails with `unmatched '`, because the apostrophe closes the string.
Backticks and double quotes in prose do the same inside their own quoting (§11). Anything longer
than a phrase goes in a quoted heredoc, which does no expansion at all:

```zsh
git commit -F - <<'MSG'
Don't stage it: the `build/` output is regenerated.
MSG
```

## 16. Bound every scan whose output size you do not know

`grep -o`, `rg`, `strings` or `cat` over a large or binary file can print megabytes into the session,
which costs context and can bury the one line you wanted. Bound it before running it:
`rg -m 20 --max-columns 200 …`, `… | head -50`, `wc -c` first when unsure. For a file you will query
more than once, extract once to a text file and search that.

## 14. LOUD — `/tmp` is read-only inside the agent's Bash sandbox

`> /tmp/out.txt` fails with `read-only file system: /tmp/out.txt`. The sandbox gives each session a
writable scratch directory in `$TMPDIR`; write there (`"$TMPDIR/out.txt"`), and pass it to tools that
take a temp-directory flag. The most frequent trap in this list, and entirely avoidable.
