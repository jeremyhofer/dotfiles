# Sections 13 to 16: alias names, /tmp, apostrophes in prose, bounding scans

This page holds the whole text of sections 13, 14, 15 and 16. Sections 14 to 16 moved from SKILL.md without rewording; section 13 holds more than SKILL.md's. "§N" names the numbered section of SKILL.md of that number.

## 13. LOUD, THEN SILENT — a function cannot take a name that is already an alias

Before you name a function or a helper, run `whence -w <name>`. Use no name that it reports as an
alias. oh-my-zsh's git plugin defines short aliases such as `g`, `ga`, `gg`, `gp` and `gst`, and the shell that runs
your command has them.

zsh expands the alias before it sees the `()`, so the definition itself is a syntax error. The
`function g { … }` form does define the function, but loses at call time, because the alias is
expanded first.

The error is not the end of it. The command goes on, and each call of that name after it runs
the alias, with the arguments meant for your function. `gg` is `git gui citool`, which opens a window on
the person's display. `gp` is `git push`, so the same slip can push.

The incident, 2026-12-20. A review subagent wrote its helpers to a file, `h.sh`, and sourced it from
the Bash tool's command line. Line 6 defined `g() { env … git … "$@"; }`. zsh printed:

```text
./h.sh:6: defining function based on alias `g'
./h.sh:6: parse error near `()'
```

The command went on: its next lines ran and printed their results.
The subagent renamed the helper `gg`, which is also an alias (`gg='git gui citool'`), and got the same
two lines. Its next line, `gg -C $H/w/repo init -q`, then ran the alias, `git gui citool`, with the helper's
arguments. A Git GUI error window opened on the person's display, and the call ran past its
120-second limit and went to the background.

Not measured: whether a definition stops the rest of the command in another form. The other forms
are a definition on the command line itself, and one in a script run with `zsh` or `zsh -c`. The
incident shows one form, a sourced file, where it did not stop. Do not test it by defining a function
under an alias's name; check the name first.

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

## 14, continued: a background job's folder, and a redirect that runs nothing

`> /tmp/out.txt` fails with `read-only file system: /tmp/out.txt`. The sandbox gives each session a
writable scratch directory in `$TMPDIR`; write there (`"$TMPDIR/out.txt"`), and pass it to tools that
take a temp-directory flag. The most frequent trap here, and avoidable. A background job's launch
text may name `$CLAUDE_JOB_DIR/tmp`; the sandbox refuses that folder too, so use `$TMPDIR` there.
A redirect into a refused folder fails before its command starts, so `cmd > "$CLAUDE_JOB_DIR/tmp/log"`
runs nothing at all. A step after it on the same line can still exit 0, so the run reads as a pass.
