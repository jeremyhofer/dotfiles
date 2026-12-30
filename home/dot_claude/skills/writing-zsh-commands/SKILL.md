---
name: writing-zsh-commands
description: 'LOAD THIS BEFORE WRITING ANY SHELL COMMAND ON THIS MACHINE. The shell is zsh, not bash, and the differences fail SILENTLY — wrong output, not an error. Do NOT skip it because the command "looks simple" or because the shell is incidental to some larger task: the traps fire on one-liners (a glob that matches nothing, a loop over a variable, a `local` parameter named `path`, a directory whose name starts with `-`) and typically return an empty result, a zero count, or a false success rather than failing. If you are about to run Bash, this applies. Also use when a command fails with "no matches found", "bad option", "parse error near", or "command not found" for a tool that plainly exists (usually PATH clobbered by a variable named `path`), "Blocked: sleep", a command that hangs after its jobs have finished, or when a command "worked" but returned nothing, matched nothing, counted zero, or reported success it should not have.'
---

# Writing shell commands under zsh

**The shell is zsh.** Most bash syntax works, but a handful of habits do not — and the dangerous
ones are the ones that **fail silently**, producing a plausible wrong answer instead of an error.

> **Do not gate reading this on the command looking hard.** These fire on *short* commands (a
> one-line `ls` in a loop, a `local` parameter named `path`), and the shell is usually incidental to
> the real task. If you are about to run a shell command, you are in scope (incident:
> `references/why-read-first.md`).

## The two failure classes, and why one is far worse

| | What it looks like | Cost |
| --- | --- | --- |
| **Loud** | `no matches found`, `bad option: -`, `parse error near` | Annoying. The command did not run, you notice immediately, you fix it. |
| **Silent** | An empty result, a loop that never iterates, a check that passes | **This is the one to fear.** It looks like an answer. A silent zsh failure inside a verification makes the verification *pass* — you then report something as confirmed that was never tested. |

Everything below is marked **LOUD** or **SILENT** so you know which you are dealing with.
A section marked **LOUD, THEN SILENT** prints an error, and then the command goes on: what runs
after the error is the silent part.

## 1. SILENT — a variable holding several values is ONE word

zsh does **not** word-split unquoted parameters, the commonest bash habit to go wrong here:

```zsh
files="a.txt b.txt"
grep -n pattern $files        # ONE argument, the literal "a.txt b.txt" -> file not found
set -- $files; echo $#        # 1
```

**Use an array. Always, for multiple values:**

```zsh
files=(a.txt b.txt)
grep -n pattern "${files[@]}"   # two arguments, correct
set -- $files; echo $#          # 2
```

`${=var}` forces a split, but an array is almost always the right answer. Why a wrong split passes a
verification: `references/word-splitting.md`.

## 2. LOUD — an unmatched glob is a hard error, not a literal

In bash an unmatched glob is passed through as text. In zsh the command **does not run**:

```zsh
ls *.nonexistent          # zsh: no matches found: *.nonexistent   (bash: "ls: *.nonexistent")
```
Globs inside option values count (`--include=*.md` fails; write `--include='*.md'`). `2>/dev/null` does
not suppress the error, and the `(N)` qualifier turns the loud failure into a silent wrong answer
(`ls -d *.nope(N)` prints `.`). In Claude Code's Bash tool bare glob qualifiers are off. Forms
that work: `references/globs.md`.

Rule: **quote any argument containing `*`, `?`, `[`, `~` or `^` that is meant for the command
rather than for the shell.** `find . -name '*.js'`, not `-name *.js`.

## 3. SILENT — `$?` after a pipeline is the LAST command's status

```zsh
false | true; echo $?      # 0  — the failure vanished
```

This is how a check ends up unable to fail:

```zsh
if grep -q pattern file; then ...    # put the test on the command whose result you mean
echo ${pipestatus[1]}                # zsh spells it $pipestatus, and it is 1-INDEXED
```

Never write `cmd | head && echo FOUND` and read it as "cmd succeeded" — `head` almost always
succeeds, so that prints FOUND regardless.


`just test 2>&1 | tail -30; echo "rc=${PIPESTATUS[0]}"` prints an empty `rc=` under zsh, silently
where no guard runs, and the shell guard refuses it: use `run_in_background: true` (§17). Single-quote a search pattern that names `mapfile`, `PIPESTATUS` or
`path=`. Details: `references/pipelines-and-guard.md`.

## 4. SILENT — arrays are 1-indexed

```zsh
arr=(first second)
echo $arr[1]      # first     (bash's ${arr[1]} is "second")
```

Off-by-one here does not error; it silently returns the neighboring element.

## 5. LOUD — `print` and `echo` consume leading-dash arguments

```zsh
print '--- section ---'        # zsh: print: bad option: -
print -r -- '--- section ---'  # correct
```

Use `print -r --` whenever the text might begin with `-`.

Any command taking a path that begins with `-` (`ls -A -weird-dirname`) reads it as flags and
reports a plausible count of `0`: write `./-weird-dirname`.

## 5b. SILENT — `path` is the same variable as `PATH`, and `local path=…` breaks the function

zsh ties several lowercase array variables to their familiar scalar counterparts: **`path`↔`PATH`**,
`fpath`, `cdpath`, `manpath`. They are the *same variable in two views*, so assigning the lowercase
name changes the real one.

The symptom is a burst of `command not found` for tools that exist (the code that does it, and a
real instance: `references/dash-paths-and-path-variable.md`).

**Never use `path`, `fpath`, `cdpath` or `manpath` as a variable name in zsh**, not even with
`local`. Pick anything else (`fp`, `target`, `dir`).

**A LOUD sibling: `status` is read-only.** zsh keeps `$?` under a second name, `status`, so
`status=$(curl …)` fails with `read-only variable: status` and the script stops there. Seen in
scripts that capture an HTTP or job status. Use `rc`, `http_status`, `st`.

## 6. Bash-only constructs that are simply absent

`mapfile` / `readarray` do not exist (a loop over them silently does nothing), and `$PIPESTATUS`
is `$pipestatus`. Bash's indirect expansion is a LOUD `bad substitution`: `${!name}` (the value of
the variable whose name is in `name`) is `${(P)name}` in zsh, and `${!assoc[@]}` (an associative
array's keys) is `${(k)assoc}`. If you genuinely need bash semantics, say so explicitly — `bash -c '…'` is the
honest escape hatch, and is better than writing something that half-works.

## 7. Running commands on a remote host — heredoc, never nested quotes

Send the script on stdin: `ssh host 'zsh -ls' <<'REMOTE'` … `REMOTE` (a quoted delimiter, so nothing
expands locally). **A non-interactive shell never reads `.zshrc`**, so its functions, aliases and
`PATH` entries do not exist over SSH (`command not found` remotely): use a real script, the full
path, or `zsh -ls`. Full text: `references/remote-and-rm.md`.

## 8. SILENT — a recursive search skips whatever the repo ignores, and `rg` does NOT fix it

`rg` and the `grep` shim installed here are **both gitignore-aware by default**. So a plain
recursive search inside an ignored tree — `node_modules/`, build output, a vendored or preserved
directory, an agent tool's state checkout — reports **zero matches, by design, with no warning and exit
status 0**.

`rg` is not the fix: it shares the `grep` shim's blind spot (measured table:
`references/search-visibility.md`).

**What to do:** when the tree you are searching is or may be ignored, pass `rg -uu` (or
`--no-ignore`), or use `command grep -r`. Check `git check-ignore -v <path>` if unsure.

**And treat the result as a claim, not a finding:** "the search found nothing" inside an ignored
tree is *unverified*, not clean.

Before a search decides something, run a second one that is looser in another way, such as the quote marks or the file name. Read what only the second one found.

## 9. SILENT — `$var:something` eats the next letter (history modifiers), and QUOTES DON'T HELP

`"$ref:tests/foo.sh"` loses its `t`: `$ref:t` is the tail of `$ref`, and `:h :r :e :a` break the
same way, in git refspecs and `host:path` targets. **Rule: brace any parameter followed by a
colon**, `"${ref}:path"`.

## 10. LOUD — a word starting with `=` is a command lookup (EQUALS expansion)

`echo === RESULT ===` dies with `zsh: == not found`. Quote any argument that starts with `=`. It does
not fire in Claude Code's Bash tool's own command line (`noequals`), but it does in a script, `zsh -c`,
a hook and a remote shell, so quote anyway.

## 11. SILENT — backticks inside a double-quoted `git commit -m` RUN

`-m "the fix is `uv tool install` once"` runs the command and drops the phrase from the message, with
exit status 0. Single quotes fail on apostrophes: feed the message with `git commit -F - <<'MSG'`.

## 12. SILENT — a git pathspec `dir/**/*.md` skips the files directly in `dir/`

Without `:(glob)`, `**/` demands one more directory level. Use `docs/*.md` for the whole tree, or
`:(glob)docs/**/*.md`.

§9 to §12 with examples and measurements: `references/colon-equals-backtick-pathspec.md`.

## 13. LOUD, THEN SILENT — a function cannot take a name that is already an alias

**Before you name a function or a helper, run `whence -w <name>`. Use no name that it reports as an
alias.** oh-my-zsh's git plugin defines short aliases such as `g`, `ga`, `gg`, `gp` and `gst`, and the shell that runs
your command has them.

A definition under an alias's name fails with `defining function based on alias` and `parse error
near` the `()`. The command goes on, and each later call of that name runs the alias: the silent
half. `gg` opens a window on the person's display, and `gp` is `git push`. Full text and the
incident: `references/aliases-quotes-and-bounds.md`.

**Start no program that opens a window, unless the work needs it. Say so first.**

## 14. LOUD — `/tmp` is read-only inside the agent's Bash sandbox

`> /tmp/out.txt` fails with `read-only file system: /tmp/out.txt`. Write to the session's scratch
directory, `"$TMPDIR/out.txt"`, also in a background job: the sandbox refuses `$CLAUDE_JOB_DIR/tmp`
too. A redirect into a refused folder runs nothing, and a later step can still exit 0 (full text:
`references/aliases-quotes-and-bounds.md`).

## 15. LOUD — prose inside single quotes ends at its first apostrophe

`git commit -m 'don't stage it'` fails with `unmatched '`; backticks and double quotes in prose fail
in their own way (§11). Anything longer than a phrase goes in a quoted heredoc
(`git commit -F - <<'MSG'`).

## 16. Bound every scan whose output size you do not know

Bound `grep -o`, `rg`, `strings` or `cat` over a large or binary file (`rg -m 20 --max-columns 200
…`, `… | head -50`, `wc -c` first). Full text: `references/aliases-quotes-and-bounds.md`.

## 17. SILENT — waiting: a bare `wait` never returns in the sandbox, and a long leading `sleep` is refused

Run `wait $p1 $p2` on the ids you started, never a bare `wait`. Instead of a long leading `sleep N`
(`Blocked: sleep …`), run a command with `run_in_background: true`, and wait for a condition with a
background `until <check>; do sleep 2; done`. **Never find or wait on a process with
`pgrep -f '<pattern>'`**; wait on a lock directory, pid or result file, ledger line or the tool's own
`status` verb. A subagent whose definition says to wait inside one command does that in the
foreground, with a counter in the loop's condition. Full text: `references/waiting.md`.

## 18. LOUD — `rm` on a path built from a variable is refused, and should be

Auto mode refuses `rm -rf $B/build` ("Dangerous rm operation on possibly-empty variable path"); do
not argue with it. Prefer not deleting, else a literal path, else `"${B:?}/…"`. `set -u` does not
cover an empty variable. Full text, with the
lost-edit tip: `references/remote-and-rm.md`.

## 19. SILENT — a failed `cd` does not stop the next command

Join a `cd` to the command after it with `&&`: `cd /path/to/repo && git merge …`. Under the Bash
tool's shell, `set -e` did not stop the next command after a failed `cd`. Three merges then ran in
the wrong checkout.

LOUD, its twin: Claude Code's own path check refuses a `cd` to a glob or a variable ("a cd whose
target cannot be resolved"), and can name a deny rule for a folder the command never touches.
Write no glob in a `cd`. Use the absolute path in the command instead: `git -C /path/to/repo …`,
or the path as an argument. Full text: `references/cd.md`.

## How you can tell it went wrong

- **`no matches found: <thing>`** — an unquoted glob, often inside an option value (§2).
- **`bad option: -`** — `print`/`echo` ate your leading dash (§5).
- **A search returned nothing, and you are about to report "not present"** — check the argument
  count first (§1), then check whether the tree is gitignored (§8).
- **A check passed that you expected to fail** — suspect the pipeline exit status (§3) before
  believing it.

The rest of the list (a path missing one letter, `== not found`, a commit message missing a phrase,
`command not found` only over SSH, `read-only variable: status`, `bad substitution`, `defining
function based on alias`, a program the command did not name, `read-only file system: /tmp/…`,
`unmatched '`, a `wait` that never returns, `Blocked: sleep …`, `Dangerous rm operation …`, a `cd`
refusal naming a deny rule) is in `references/how-you-can-tell.md`.

## Pages beside this one

Open one when its section applies and you need the example.

- `references/word-splitting.md`: §1. `references/globs.md`: §2. `references/pipelines-and-guard.md`: §3.
- `references/dash-paths-and-path-variable.md`: §5, §5b. `references/remote-and-rm.md`: §7, §18.
- `references/search-visibility.md`: §8. `references/colon-equals-backtick-pathspec.md`: §9 to §12.
- `references/aliases-quotes-and-bounds.md`: §13 to §16. `references/waiting.md`: §17.
- `references/cd.md`: §19. `references/how-you-can-tell.md`: every symptom, with its section.
- `references/why-read-first.md`: the incident behind the note at the top.
