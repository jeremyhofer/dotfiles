# Dash-leading paths, and the `path` variable

This page holds the detail of sections 5 and 5b: a path that begins with `-`, and the real instance of `local path=…`. "§N" names the numbered section of SKILL.md of that number.

**The same trap applies to any command taking a PATH that begins with `-`**, and there it is much
quieter, because the command runs and reports something plausible rather than erroring:

```zsh
ls -A -weird-dirname          # treated as FLAGS, not a directory name
find -weird-dirname -name '*' # find reads it as an expression
ls -A ./-weird-dirname        # correct — the ./ prefix makes it unambiguously a path
```

Any directory whose name starts with `-` needs the `./` prefix (or `--` where the command supports
it). Watch for this with generated or encoded directory names, where a leading `-` is common and
not obvious from a distance. **The failure mode is the dangerous one: a count comes back `0`, which
reads as "nothing there" rather than "the command never looked."**

The symptom is a burst of `command not found` for tools that obviously exist — and if the function's
failure branch is what records results, they turn into ordinary-looking test failures rather than
anything that points at `PATH`. Real instance: a test helper took `path` as a parameter name, and
every case using that helper failed while an adjacent helper taking `fp` passed, which reads as "the
code under test is broken" rather than "the harness broke itself."

`typeset -h` can hide the tie, but relying on that is worse than renaming the variable: a reader has
to know the special-cases list to see that the code is safe.

## The code that breaks `PATH`

```zsh
f() {
  local expect=$1 path=$2       # <-- just destroyed PATH for this function
  jq -n '{}' > /dev/null        # zsh: command not found: jq
}
```
