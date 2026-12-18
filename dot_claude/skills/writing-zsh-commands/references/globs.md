# Globs: option values, redirection, the (N) qualifier

This page holds the detail of section 2 (an unmatched glob is a hard error): globs inside option values, why `2>/dev/null` does not suppress the error, the silent `(N)` trap, and the glob forms that work in Claude Code's Bash tool, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

**This includes globs inside option values**, which is the form that catches people out, because
it does not look like a glob:

```zsh
grep -r --include=*.md pattern .     # no matches found: --include=*.md
grep -r --include='*.md' pattern .   # correct — quote it
```


**`2>/dev/null` does NOT suppress this error**, which surprises everyone the first time:

```zsh
ls -d *.nope 2>/dev/null    # STILL prints "no matches found", exit 1
```

The shell fails while expanding the glob, *before* the command and its redirections ever run — so
there is no stderr to redirect yet. In bash the same line is silent, because there the glob is
passed through and it is `ls` that complains, with its stderr duly redirected.

**And the obvious fix has a SILENT trap in it.** The `(N)` glob qualifier makes an unmatched glob
expand to nothing instead of erroring — but *nothing* means the argument disappears entirely:

```zsh
ls -d *.nope(N)     # exit 0, and prints "." — `ls -d` with no arguments lists the current dir
```

A loud failure has become a confident wrong answer. If you use `(N)`, capture into an array and
check it is non-empty before using it:

```zsh
matches=(*.nope(N))
(( ${#matches} )) || { echo "no matches"; return 1 }
```

**In Claude Code's Bash tool, bare glob qualifiers are OFF** (`nobareglobqual`), although plain zsh
and the interactive shell have them on. So `*(N)`, `*(/)` and `*(.)` do not act as qualifiers there:
they fail with `no matches found` or `bad pattern`. Measured 2026-09-26. Forms that do work in the
tool, each seen returning an empty match cleanly:

```zsh
(setopt nullglob; matches=(*.nope); print ${#matches})     # a subshell keeps the option local
(setopt extendedglob; matches=(*.nope(#qN)); print ${#matches})
```

Or list with `fd`, which has no glob semantics to trip over.
