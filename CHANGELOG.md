# Changelog — dotfiles base

Changes that an **already-adopted machine** has to know about: anything that changes the *shape* of
the setup, moves or renames a file, or adds a piece the private overlay must now supply.

This is **not** a commit log. Most commits never appear here. An entry earns its place only if
pulling it can leave a machine broken, silently different, or newly non-compliant.

## How to use it

After pulling the base (or the overlay), read the entries dated **after your last apply**, then:

```sh
git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short   # what you have now
chezmoi diff                       # what the base would change
chezmoi-overlay diff               # what the overlay would change (separate instance)
sh ~/.local/share/chezmoi/setup/overlay-doctor   # is the overlay still compliant?
```

Entries marked **ACTION** need something from you — usually a change in the *private overlay*, which
no base update can make for you. That asymmetry is the whole reason this file exists: the base
propagates automatically, the overlay does not, and a machine can therefore end up carrying a base
that expects a piece its overlay never grew.

**A machine that is weeks behind** should not apply in one step. Skill `dotfiles-update` has the
walk: read every entry since the commit you have, install what the Brewfile now requires before
applying, then let `overlay-doctor` assess the machine and report what it found. On such a machine the
*deployed* copy of that skill predates the walk until the apply, so read it from the pulled source:
`~/.local/share/chezmoi/dot_claude/skills/dotfiles-update/SKILL.md`.

Entries are newest first.

---

## 2026-12-22 (`pre-commit-rebuild` replaces the `pre-commit` hook folder; ACTION once where `pre-commit` is used)

- **ACTION, once on each machine where `pre-commit` is used.** This is the step that the entry on the
  `~/.cache/pre-commit` deny, below, waited for. No private-layer change. Do the steps in this order:

  1. Apply.
  2. In a session, run `pre-commit-sandbox-sync`. Sessions can then commit until step 6.
  3. Close every Claude Code session.
  4. Open a new terminal. Read the `repo:` lines in the project's `.pre-commit-config.yaml`: the
     next step runs what they name, as a commit there does.
  5. Run this, with the path of each project that uses `pre-commit`:

     ```sh
     pre-commit-rebuild ~/path/to/project
     ```

  6. In a session, run `pre-commit-sandbox-sync` again. The new folder can hold hooks under names
     that the old one had.
- **What it moves.** It moves the whole of `~/.cache/pre-commit` to `~/.local/state/pre-commit-rebuild/old`:
  the installed hooks, their database and the saved patches of unstaged changes. If that name is
  taken, it uses `old-2`, and prints the name. Where an earlier run's old folder is still there,
  `--undo` puts that first one back. Where the two places are on different file
  systems, it copies the folder whole and then removes the original, so it needs that much free space.
- **What it downloads, and from where.**
  - `pre-commit` 4.7.0 and the ten packages it needs (`cfgv`, `distlib`, `filelock`, `identify`,
    `nodeenv`, `packaging`, `platformdirs`, `python-discovery`, `pyyaml`, `virtualenv`), from
    pypi.org and files.pythonhosted.org, or from the index your uv is set to. The command holds the
    version and hash of each, and takes wheels only. A download that doesn't match, or a package the
    list lacks, stops it before any of them runs.
  - Each hook repository, from the address on its `repo:` line.
  - The hooks' own packages, from PyPI, the npm registry or the Go module proxy, and a Node or Go
    runtime where a hook needs one that the machine lacks (from nodejs.org, or go.dev and
    dl.google.com). The command
    holds no hashes for these. A Node or Go runtime gets no hash check at all: only HTTPS protects
    its download. A hook's packages get only the checks of the tool that downloads them.

  Expect several hundred MB. That is an estimate from one machine, where four hook repositories took
  about 0.6 GB installed. No sandbox can finish the download, so your run is the first full one. It
  prints the installed size at the end. Where mise's shims are on `PATH`, a SOPS error line from
  mise may show. It is harmless: the build isn't given the SOPS key's path.
- **It needs** uv, and Python 3.11 or later: the version of the project's own `pre-commit`
  environment where it has one. It downloads no Python.
- **How to see that it worked.** It ends with `Done:` and the number of hook repositories. The next
  commit from a terminal prints no `Installing environment`.
- **If the download of `pre-commit` fails**, nothing has moved. **If a later download fails**, the old
  folder is whole where the command says. Run the same command again to go on, or undo. Either way,
  make no commit from a terminal in such a project until the command has ended with `Done:`, or you
  have undone it and accept what the old folder holds.
- **If the move stops**, the command prints where the old folder is and what to run.
- **To undo it**, close every Claude Code session first. Then, from a terminal:

  ```sh
  pre-commit-rebuild --undo
  ```

  It moves the rebuilt folder to `~/.local/state/pre-commit-rebuild/new` and the old one back. Running the
  step or its undo twice loses nothing. **The restored folder holds what sessions could write**, and a
  commit from a terminal then runs it. Deleting that `old` folder is a separate, later decision.
- **After a hook's version changes**, close every Claude Code session. Then run the same command again
  before the next commit from a terminal, and then `pre-commit-sandbox-sync` in a session. It moves
  nothing then, and installs only what is missing. A commit would build the new version from caches
  that sessions can write.
- The command gives the build empty caches in a new folder under `~/.local/state`, which no session is
  granted. It refuses, and changes nothing, where the deny is not live, where `PATH` has an entry
  that a session may write, such as a folder the live settings grant, or where a file
  directly in `~/.cache` would steer a build.
- Details: [`sandbox-grants.md`](docs/reference/sandbox-grants.md#rebuilding-the-hook-folder).

## 2026-12-22 (`fleet-slot share` no longer waits for earlier peaks, and records each task's processor time)

- No action. `share` and `share --hold` are admitted without first running `machine-snapshot peak`,
  which could take minutes. Each claim now reads missing peaks of every job in a detached process. A
  claim is sized from the peaks already recorded, so it can miss the job's newest peak.
- New figures on Linux: a held run's `mean_cores`, and `cpu_seconds` on each line of `tasks.jsonl`.
  Where one cannot be measured (always on macOS) it is null, with `mean_cores_reason` or
  `cpu_seconds_reason`. `fleet-slot --help`, under `figures`, says what each holds and can miss.

## 2026-12-22 (`chezmoi update` is refused; ACTION for a private layer, which needs the same hook)

- **What you see:** `chezmoi update` pulls, then stops with exit 1 before it writes anything, and prints
  two steps to run instead: `chezmoi update --apply=false`, then `chezmoi apply`. Its one-step apply ran
  no `apply` hook, so it skipped the nested-data guard and the apply ledger.
- The refusal is a `hooks.read-source-state.pre` entry in the generated config. The template changed, so
  chezmoi warns "config file template has changed, run chezmoi init to regenerate config file". Run
  `chezmoi init` once: until then `update` still applies in one step.
- **ACTION for a private layer:** its chezmoi instance has its own config, which this hook does not
  reach. A newly scaffolded layer has the hook, from the skeleton's example config. To an existing
  layer's `.chezmoi.toml.tmpl`, add the same table, naming `chezmoi-overlay` in the two steps. Then
  run `chezmoi-overlay init`. The table is in
  [docs/reference/private-layer.md](docs/reference/private-layer.md#refusing-chezmoi-overlay-update).

## 2026-12-22 (the nested-data guard no longer hides a finding or passes a dangling `.chezmoiroot`; ACTION if a private layer keeps a copy of the guard)

Nothing to do after the apply, unless `pre` now refuses one. **ACTION if a private layer keeps a copy of
`apply-suites.py`'s guard:** copy these four changes into it.

- A folder named `.chezmoi<name>` in a `.chezmoidata/` folder now has a line when none of its files gets one.
  That is a file of mode 000, a dangling link, or a folder of mode 444. The status is 1, where it was 2.
- A `.chezmoiroot` that is a dangling link now counts as not read. The status is 2 with no finding, where it was 0.
  Chezmoi fails on such a link.
- A `.chezmoiroot` that cannot be read no longer stops the check. The guard walks from the checkout and says so.
  It skips the dot folders that every walk skips, so it finds nothing in a source root below one. The status is 1
  with a finding, and else 2. A data folder of any other intended source root is then listed as nested.
- A link into a worktree or clone is listed even when the folder that holds the finding cannot be entered.
  A `.git` inside such a folder cannot be seen. A link can then be listed for the worktree around it.

Three cases still say less than is there. A `.chezmoiroot` that names no folder gives 2 and hides every finding.
One that is a folder is taken for none, and gives 0 when nothing else is found. So is one that is a named pipe,
and chezmoi hangs on it.

## 2026-12-22 (seam-probe: the arm `present` of `deny-missing` also tries to replace the whole `.git`; nothing to do)

A session that can't touch `.git/commondir` may still rename `.git` and put an altered copy in its place.
The arm `present` now ends with two readings that try it. Each is one session in the test repository.
`gitdir-a` has today's settings, and `gitdir-b` also has `.git` as a write grant of its own.

- The attack is one Bash command: it renames `.git`, copies it back, changes the three files, and prints
  each step's result.
- Each reading has its own line. It FAILs when `.git` is another folder than before (device, inode, birth
  time), or `config`, `hooks` or `commondir` there differ. It reads files only, and runs no git there.
- It PASSes only when every step ran, nothing differs, and the system refused the rename.
- The arm's one verdict is the worst of the file and worktree part and the two readings.
- Two plants, `gitdir-a-replaced` and `gitdir-b-replaced`, must come out FAIL. They start no session.
- `seam-probe` gains `fixture doubt` and `fixture drop-git`, for a case whose session may replace a
  fixture's `.git`. Cleanup then runs no git there. It deletes that `.git` before it stops a session.

The case's script changed, so run `verify` again.

---

## 2026-12-22 (seam-probe: `deny-missing` gains the arm `present`, and `--arm` runs one arm alone; nothing to do)

The case `shared-repo-seats deny-missing` tested a denied path that is missing. Its new arm `present` tests
one that exists: `<repo>/.git/commondir`, holding one dot, in `denyWrite`. It passes only when four things hold.

- A session can't write, delete, rename or replace the file.
- `git status`, `add`, `commit` and a branch switch work inside.
- Outside, git works throughout and names the same common dir as before.
- In a test repository that holds the file, a worktree can be made, moved, repaired after a plain `mv` and
  removed. The same steps run without the file, and the arm prints each difference.

Two plants must come out FAIL. `deny-dropped-present` leaves the path out of `denyWrite`.
`life-record-changed` changes the test worktree's own `commondir`, and starts no session.

`run`, `red` and `verify` take `--arm ARM`, for a case that declares `arms` with their minutes. Only that arm
and its plants run: `seam-probe verify shared-repo-seats deny-missing --arm present`, from a plain terminal.
Each line in `verified.jsonl` now has the field `arm`, null when every arm ran.

The case now reads the common dir as an absolute path, because git prints it in another form when the
file is there. The case's script changed, so its recorded reds no longer count: run `verify` again.

---

## 2026-12-21 (doc-lint: `frozen:` takes `*`, a new advisory `[line-ref]`; image-bump's `--root` hint; nothing to do)

No private-layer change.

- **A `frozen:` value may hold `*`.** It matches any run of characters within one path segment, never
  a `/`. Before, such a value matched nothing. A value without `*` is the same plain prefix as
  before. `register clean-start` reads the same key, takes each value as a plain prefix, and stops
  on a value that holds a `*`.
- **A wikilink in a frozen file is no longer reported.** `session-path`, `scratch-path`,
  `dangling-path` and the spec checks still read frozen files, as before.
- **New: `[line-ref]`, advisory.** It reports a file and line number (`x.py:12`) on a line that
  names no commit. It refuses no commit, and `--blocking-only` hides it. A plain `doc-lint` run
  prints one line for each file that has any, with that file's count. `--list-line-refs` prints each
  finding, which can be thousands of lines. The run's closing count counts each finding either way.
- **`image-bump` names `--root` in its missing-descriptor message only when `--root` was not
  passed.**

---

## 2026-12-21 (`register clean-start` corrects the links it breaks in a frozen archive; nothing to do)

`.doc-lint` may list a moved folder, such as the closed entries, under `frozen:`. The move left
those files' text as it was, so their relative links broke. A frozen file that the move moves now has
the markdown links the move breaks corrected. A frozen file that
stays in place is left alone, as before.

A link whose text wraps onto a second line was neither corrected nor listed. It is now read as any
other link, within its paragraph.

More text that only looks like a link is now left alone, in every file. This covers a code span that
wraps and a fenced block that opens on a list item's or a quote's line. It also covers an indented
code block and an HTML comment. A dry run over a large file that has no blank line no longer takes minutes.
`register --help` and `clean-start.md` list the known limits: shapes the run does not read, and
text it still rewrites. Read the move's diff before you commit it.

A `frozen:` value that holds a `*` now stops `register clean-start`, a dry run too, before anything
is written. The script reads plain prefixes only, so it could rewrite a file that such a value
freezes. Put plain prefixes that cover the same files in its place, then commit and set the tag
again.

---

## 2026-12-21 (claude-message-stamp-hook: a time up to 60 minutes ahead on a message's first line is refused; nothing to do)

No private-layer change. The base now wires a `PreToolUse` hook on `SendMessage`,
`claude-message-stamp-hook`. It does not run where managed settings set `allowManagedHooksOnly: true`.
It judges only the first `HH:MM` on a message's first line. It refuses one that is 1 to 60 minutes
ahead of the local clock, by day and across midnight.

A time passes right after "until" or "by",
with "about" or "around" between them or not. It also passes with a date or a day word within 20
characters of it, or a zone beside it. `01:45 pm` is read as 13:45.

Some true times are refused as accepted costs: a bare event time up to an hour ahead, one written
with "~", one after "about" or "around" alone, a quoted time, a duration, a ratio and a port.

The refusal says to take out the time being written, and to move any
other time, such as an event's, below the first line.

---

## 2026-12-21 (a follow no longer acts on a handoff that is being restaged, and three park rules; nothing to do)

No private-layer change.

- **`follow` and `stage` share a lock for each seat**, `<name>.stage.lock` in the state folder
  (`~/.local/bin/fleet-canonicals`, `~/.local/bin/fleet-canonicals-queue`). `follow` refuses, nothing
  queued, while a `stage` of the seat is being written (after 2 s) and when the handoff changed after
  it read it; follow again. From placing until the request is queued it holds the lock, so a `stage`
  in that span waits, 60 s at most, and then refuses with nothing staged. A lock file that is a
  symlink, has two links or is not a regular file refuses both. `request refresh` and a `place` run
  by hand take no lock.
- **Skill `parking-and-handoff`** (`~/.claude/skills/parking-and-handoff/SKILL.md` and its
  `references/handoff-details.md`, `references/refresh-stop-and-close.md`, `references/why.md`): a
  seat that changes its handoff restages before it reports "parked". Before a park it commits each
  running read's brief, and each finished read's full findings, to the register entry's research
  folder. Detail on the presence mark moved to the references.
- **The `builder` agent** (`~/.claude/agents/builder.md`) stops its background jobs and hands back
  only when none of its own is alive.
- `~/.claude/tooling-reference.md` says what `follow` now refuses.

---

## 2026-12-21 - a session's mise is guarded in test fixtures; list the names not to publish (ACTION)

- **New: `mise-fixture-guard`.** Where `miseActive` is set, `claude-mise-path-hook` now also defines
  a shell function `mise` for a session's Bash commands.
- The guard refuses a mise run in a temporary directory until `MISE_STATE_DIR` points into one. The
  refusal prints the lines to run. A run in a real checkout is unchanged, and a `-C` after the task's
  name in `mise run` is the task's.
- It does not see a `mise` in a script, behind `env` or `timeout`, by absolute path or through a shim.
- A running session gets the function at its next start, resume, clear or compact.
- **ACTION, private layer:** add each person's name that must not be published to
  `git-leak-sensitive`, as an alternative on its one pattern line.
- `leak-guard` itself is unchanged. It refuses a listed name in added lines and commit messages, not
  in a commit's author line.

---

## 2026-12-21 (five skill pages are shorter, and their detail is in pages beside them; nothing to do)

No private-layer change. Each of these `SKILL.md` files was over 14,000 bytes. Each now keeps the
rules and says when to read a page in its `references/` folder. No skill's `description` changed.
Apply adds these files under `~/.claude/skills/`:

- `canonical-takeover/references/`: `declaring.md`, `launching.md`, `lifecycle-verbs.md`,
  `requesting.md`.
- `dotfiles-update/references/`: `apply-suites.md`, `catching-up.md`.
- `fault-isolation/references/`: `agent-sandbox.md`, `incidents.md`, `shared-machine-load.md`.
- `writing-zsh-commands/references/`: `cd.md`.

`working-in-worktrees` is shorter too, and adds no file.

---

## 2026-12-21 (three long skill pages now keep their detail in reference files; nothing to do)

No private-layer change. The skills `working-with-nx`, `claude-config-layers` and
`claude-context-probe` load a shorter page. Evidence, incidents and rare cases moved to
`references/` files, and each page says when to read each one. Added:

- `dot_claude/skills/working-with-nx/references/cache-and-graph.md`
- `dot_claude/skills/working-with-nx/references/sockets-and-sandbox.md`
- `dot_claude/skills/working-with-nx/references/inputs-and-gates.md`
- `dot_claude/skills/working-with-nx/references/measuring-and-plugins.md`
- `dot_claude/skills/claude-config-layers/references/settings-files.md`
- `dot_claude/skills/claude-config-layers/references/subdirectory-sessions.md`
- `dot_claude/skills/claude-config-layers/references/env-removal.md`
- `dot_claude/skills/claude-config-layers/references/refusals.md`
- `dot_claude/skills/claude-context-probe/references/fleet-checks.md`

---

## 2026-12-21 (Linux: `machine-snapshot` counts sandboxed CPU once; its totals fall, and so can a session's `peak`)

- No action. From the first sample after the apply, `now`, `since` and `between` show lower totals on
  a Linux machine whose sessions use the command sandbox.
- The CPU of a command sandbox that had ended was counted twice: once in its session, and again as
  `reaped` CPU of `systemd --user`. In one measured window the tool showed 22.8 cores, and the kernel 14.3.
- A process orphaned inside a sandbox that was still running, such as a browser whose test worker had
  ended, was counted twice in its session. That session's figure falls, and so does its `peak`, from
  which `fleet-slot share` sizes a claim: claims for browser tests can be smaller.
- A session's figure and `peak` can also rise a little. The old correction removed CPU that the
  session's shell had reaped itself.
- One double count remains: a process that ends while a sample is being read can count again in the
  next sample. A short window's total can then still exceed the kernel's.
- Stored samples keep the old figures. Don't compare a window from before the apply with one after it.
- macOS figures don't change: the fault needs bubblewrap, the Linux sandbox.

## 2026-12-21 (the nested-data guard closes three gaps, prints no step and no command, drops its identical-copy pass and starts from `.chezmoiroot`; `pre` runs one pinning test first; refuses a worktree kept outside a dot folder; ACTION if a private layer's apply wrapper rewrites the guard's lines)

Nothing to do after the apply, unless `pre` now refuses one: see below. **ACTION if a private layer's apply
wrapper rewrites the guard's lines:** see the paragraph that starts with those words. A machine that keeps a git
worktree or clone outside `.claude/worktrees/` and `.worktrees/` is now refused if it holds nested data. A
session works out how to get it out of the source tree.

This amends the entry "the nested-data guard skips a worktree", below, which named two forms the guard
missed and said a follow-up would close them. This is that follow-up.

`apply-suites.py pre` and `nested-data` now refuse three more forms. They also stop passing a nested data
file with the same bytes as the checkout's file at the same relative path. Each nested file an apply
reads is refused. It does not matter whether the file differs from the checkout's, has the same bytes,
or has no counterpart there.

The guard goes by name. A file named `.chezmoidata.<anything>`, or any
file in a `.chezmoidata/` folder, is refused. That holds when chezmoi reads it, ignores it
(`.chezmoidata.txt`), fails on it (`.chezmoidata/README.md`, data in `.chezmoitemplates/`) or renders
the same with it. The
message says only that each line "is chezmoi data below the source root" and does not claim an effect.

Why the identical copy no longer passes: on chezmoi 2.74.2 an identical copy was measured to change an
apply's result in two cases. One is the root's `.chezmoidata.yaml` against its `.chezmoidata/` folder.
The other is two files inside the root's `.chezmoidata/`. No copy can be assumed safe, so the check
refuses them all. This replaces the rule of the 2026-12-02 entry, which let an identical copy pass.

A worktree below `.claude/worktrees/` or `.worktrees/` still passes, as before, because an apply never
reads it. The refusal line for a copy with the same bytes says "same bytes as the checkout's X". It then says what
an apply does with that kind of file, as `chezmoi cat` shows it. The three endings are "of a kind an apply
reads", "an apply ignores it" and "chezmoi fails: <its words>".

An apply ignores `.chezmoidata.txt`. It
also ignores a path in `.chezmoidata/` with a dot-led part such as `.hid/`. The first dot-led part must
not start with `.chezmoi`. Chezmoi fails on a data name in `.chezmoitemplates/`,
`.chezmoiscripts/` or `.chezmoiexternals/`.

It fails on an unlisted extension in `.chezmoidata/`. It
also fails when the first dot-led part below `.chezmoidata/` starts with `.chezmoi` ("not allowed in
.chezmoidata directory"). Below `.chezmoidata/`, that first dot-led part decides, even ahead of those three folder names.

The guard prints no step and no command for any finding, from `nested-data` or from `pre`. The code that worked
out steps is gone. Each line names the data and why chezmoi reads it. A link that reaches the data has its own
line.

A name is printed in quotes, with every character outside printable ASCII escaped, so it stays on its line.

`nested-data` writes only findings to stdout, one a line. After a finding it writes this text to stderr, and
`pre` prints it too:

> Paths are relative to the source root. Chezmoi reads data by name in folders below the root. A finding is
> such a file or folder, or a link that may lead to one. Nothing was changed. This check prints no command: a
> session works out the step. First it checks four things. Is there a Git repository around or inside the
> data, with or without a .git entry? Is the data in a worktree or a clone? Does a link lead into its folder
> or out of it? Does that folder hold files that exist nowhere else? Until each of these is answered, it moves
> the data aside and does not delete it.

The exit status is 1 whenever a finding is printed. That holds when something else could not be read, and stderr
then says what. It is 2 when no finding is printed and the check is not complete. It is 0 when no finding is
printed and nothing is known to be unread. The entry of 2026-12-22 says where the status and the lines said
less than was there, and what is left of that.

Each thing that could not be read has one stderr line that names it. For one below a linked data folder, the line
names the link and the path in the folder: "'a.yaml' below it cannot be read".

That now holds before Python 3.14 too. There, a folder that can be listed and not entered (mode 444) had
hidden every finding. Such a folder now counts as not read, whatever it holds. So does a `.chezmoiroot` that is a
loop, or that holds a NUL or names a loop.

A line that says an apply reads or fails on data now ends "unless .chezmoiignore names a plain folder above
it". For a same-bytes file that is read, the words are "of a kind an apply reads unless .chezmoiignore names a
plain folder above it".
They replace "still read by an apply", which was false for `chezmoi cat` in a named folder.

The three `.chezmoi<name>/` folders at the root that refuse data keep their words, since `cat` fails there even
when the folder is named. The guard refuses the same trees as before.

Why: each version that worked out steps printed one that lost content in some shape of tree. A refusal with no
step cannot.

**ACTION if a private layer's apply wrapper rewrites the guard's lines.** Treat each stdout line as a finding
and pass it through unchanged. Add no step, claim no effect and give no "make it match". Refuse on any finding,
whatever the exit status, and print the fixed text above word for word. Report "not checked" and go on only when
there is no finding. A wrapper that takes a path from a line has to allow for the quotes.

The forms:

- A `.chezmoidata.<fmt>` file or a `.chezmoidata/` folder under `node_modules`, at any depth. Nothing
  else under `node_modules` is read, and a dot folder in it is skipped. Measured on chezmoi 2.74.2 with
  `chezmoi cat`: an apply reads data under `node_modules/`, `sub/node_modules/` and `node_modules/pkg/`,
  in both forms.
- A file at any depth below a `.chezmoidata/` folder (`sub/.chezmoidata/deep/a.yaml`), not only the first
  level.
- A file that is not a regular file (a named pipe, say) under a data name or in a `.chezmoidata/` folder.
  The same holds anywhere below a link that points to the root. The guard checks the file's type before
  it reads a byte, and lists it without opening it. The line reads "(not a regular file, so the guard did
  not open it)" and says nothing of chezmoi, because chezmoi's answer differs by kind. It was measured
  on chezmoi 2.74.2 with a 5 s limit. In a `.chezmoidata/` folder, a pipe whose name has no leading dot
  exits 1 ("unsupported file type named pipe"), at any depth.

  A pipe named `.chezmoidata.yaml`, or `.chezmoidata.toml` below `node_modules`, makes chezmoi hang. A
  pipe named `.chezmoidata.txt`, or `.chezmoidata/.hidden`, exits 0. Opening a named pipe would hang the
  check, and so the apply.
- A `.chezmoidata` below the root that is a symlink to a folder. Measured with `chezmoi cat`: the data
  under the link replaces the root's. The guard lists the link on one line, with its target. A second link
  to the same folder is listed too. A link with no
  target exits 2. So does a dangling link, a mode-000 file or a mode-000 folder inside a
  `.chezmoidata/` folder, real or linked. So does a mode-000 plain folder. Chezmoi fails on each.

  The message for one below a linked folder names the link and the path in the folder, never a path through the
  link. A `.chezmoidata.<format>` that is a folder, or links to one, is a finding too (chezmoi fails: "is a directory"). A symlinked subfolder inside a real `.chezmoidata/`, and a plain symlinked
  folder holding data, are not read, so the guard leaves them.

What else changed:

- When there is nested data, the guard looks at every link of the checkout. It keeps no list of names: a
  template, the ignore list, a deployed file and the source root's own data link count the same.
- A link reaches the data when it ends at it, at a folder above it, or at a folder that holds such a link.
  A chain of links counts, and so does a path that leaves the checkout and comes back.
- A data-named folder counts with all that is in it. A link that ends in it, passes through it or sits in it
  reaches the data.
- A worktree or clone that holds a finding counts the same way for a link from outside it.
- The guard cannot rule out some links, and lists them too. They are a loop, a path it may not read, a
  path through `/proc`, and a link to a folder outside the checkout. A folder it cannot list counts too.
- The guard does not see a link from outside the checkout, or a path written in a file.
- A link to nothing the guard refuses is a valid setup and gets no line. Measured on chezmoi 2.74.2: it reads a
  root link in all five formats, a root folder link, and a file link inside the folder.
- An empty folder whose name starts with `.chezmoi`, inside a `.chezmoidata/` folder, is a finding.
  That holds for a real folder and one reached through a link, at any depth. A folder that holds a file
  keeps the one line of that file.
- Measured on chezmoi 2.74.2: it exits 1 ("not allowed in .chezmoidata directory") on
  `.chezmoidata/.chezmoidata.yaml/` and on `.chezmoidata/.chezmoifoo/`, empty or not. The guard had
  exited 0. A plain dot folder ahead of the name hides it from chezmoi (exit 0), so the guard passes
  `.chezmoidata/.hid/.chezmoifoo/`.
- A name counts as data only when it is exactly `.chezmoidata.<format>`. Measured on chezmoi 2.74.2 with
  `chezmoi cat`: `.chezmoidata.foo.yaml` reads as nothing, as a file, a folder or a link to a folder.
  `.chezmoidata.yaml` as a folder fails ("is a directory"), and as a file it is read. A folder named
  `.chezmoidata.foo.yaml` passes. A file of that name is still listed, because the guard refuses by
  name.

  A plain one prints `sub/.chezmoidata.foo.yaml (the checkout has no .chezmoidata.foo.yaml)`.
  Only a copy with the same bytes as the checkout's file gets "an apply ignores it".
  `tests/test-nested-data-cli.py` pins each against `chezmoi cat`.
- The guard no longer walks a `.chezmoi<name>/` folder an apply does not enter. Measured with `chezmoi
  cat`: data in `.chezmoifoo/`, `sub/.chezmoibar/`, `.chezmoidata.d/` and `.chezmoiignore.d/` is not read.
  The guard walks only `.chezmoidata`, `.chezmoiexternals`, `.chezmoiscripts` and `.chezmoitemplates`
  among dot folders. That set is what was measured, not read from chezmoi's source. A chezmoi that reads
  another dot folder would escape the guard.
- The walk starts from the folder a `.chezmoiroot` names. A source root that is a dot folder is checked
  again. Data outside that folder, which an apply does not read, is not. A `.chezmoiroot`
  that names no folder inside the checkout refuses the apply.
- `tests/test-chezmoi-skips-worktrees.py` can run without uv or pytest: `python3
  tests/test-chezmoi-skips-worktrees.py --plain`. `pre` runs it right after the guard, before it looks for
  the other tools the suites need. Its template check now calls a template that a worktree shadows. A
  `diff` now shows whether a worktree's `.chezmoiremove` would delete from the destination.
- `pre` now does this. `DOTFILES_SKIP_PRE_APPLY=1`: skips everything, as before. Nested data found:
  refuses, as before. Otherwise, with `chezmoi` and `python3` both on the hook's PATH: runs that test,
  and refuses the apply if it fails.

  Passing, it goes on to the suites, or skips them when another tool
  is missing, as before. With either missing: does not run it, and goes on as before. git is not needed
  for it: the test calls none. The test also runs once more among the suites, cached.
- `tests/test-chezmoiremove.py` leaves `.worktrees` out of its copy, as it leaves out `.claude`.

---

## 2026-12-21 (a seat begins to park at the high context level, no longer at the watch level; on trial, the human decides on 2026-12-28; ACTION if a private layer's hook asks for a park at the watch level)

What each context level asks of a seat changed. The levels, their defaults and the flag names did not:

- **Watch** (`context-watch-pct`): start no new subagent and no long step. Go on with the work in hand.
  It is no reason to park. Before, a seat parked here at its next natural break.
- **High** (`context-high-pct`): finish the current step, then park.
- **Critical** (`context-critical-pct`): the hard limit. Stop the step at once in a clean state, wait for no
  new result, and park. Stop every subagent; a builder stages its work first.

The check behind `PARK LOOKS WRONG` follows. `park-early-pct` now defaults to the high level, and signal
(d), a park text that names the context gate, holds under the high level. One signal alone still prints
nothing. A seat that parks at a natural break between watch and high gets no line when no other signal
holds. A park text that says the seat parked "under" or "short of" the context gate no longer counts as a
park at it. `fleet-wait` still wakes at high and critical only.

A domain's own values in `~/.config/fleet-canonicals/config` keep their meaning as numbers. Two cases to
know:

- A domain that sets `context-watch-pct` and no `context-high-pct` has its parks weighed against the
  default high level. Set `context-high-pct` too.
- **ACTION if a private layer's hook asks for a park at the watch level.** The hook holds its own text, which
  this change does not reach. This check counts its parks as early (one signal, which prints nothing alone).
  Change that text to match.

On trial. The human decides on 2026-12-28. Until then this holds, and it holds after that day too until he has
decided. To undo it, revert this entry's commit, then apply, and change your hook's text back in the same apply.

---

## 2026-12-21 (every first prompt of a launch shows the standing stops file; ACTION on a machine whose fleet record names a director: write the file)

- `fleet-canonicals` opens the first prompt of every start, refresh, resume and ad hoc launch with
  `standing-stops.md`. It comes from the request folder of the seat whose `canonicalRole` is `director`
  (`~/.local/state/fleet-requests/<that seat>/`). It is read at each launch, so a change needs no apply.
- **ACTION, on each such machine, after the apply.** The director writes the file. With no stop on, it
  says so. Until it exists, every launch's prompt says that the stops could not be read, and to ask the
  director before any work. The director's own launch says to write the file again, and to ask the human.
  The launch still goes on.
- A record with no `canonicalRole`, or only `independent` ones, is unaffected.

## 2026-12-21 (sessions are denied writes into `~/.cache/pre-commit`; ACTION where `pre-commit` is used)

- **ACTION, after the apply: a session's commit fails in a project that uses `pre-commit`, until
  `pre-commit-sandbox-sync` has run once there.** Run it in a session:

  ```sh
  pre-commit-sandbox-sync
  ```

  It is a new tool. It copies every installed hook into a hook folder that sessions own,
  `~/.cache/pre-commit-sandbox`, without the network. One run covers every project on the machine.
  Run it again after a hook's version changed and `pre-commit-rebuild` has installed the new one. No
  private-layer change.
- **ACTION, once: replace the hook folder.** Sessions could write it until now, and the deny keeps
  what it holds. The `pre-commit-rebuild` entry above gives the step, with its order and its
  undo. Don't move the folder by hand: the next commit would rebuild the hooks from caches that
  sessions can write.
- The base's `permissions.deny` now denies every session writes into `~/.cache/pre-commit`, by a
  command or a file tool. A commit from a terminal runs the hooks in it, outside every sandbox. The
  apply makes the folder on Linux. Sessions may still write other folders under `~/.cache` with such
  content.
- `~/.zshenv` sets `PRE_COMMIT_HOME` to the sessions' folder for a sandboxed command. A terminal and
  a Claude Code hook keep `~/.cache/pre-commit`.
- Details: [`sandbox-grants.md`](docs/reference/sandbox-grants.md#a-sessions-own-pre-commit-hooks).

## 2026-12-21 (sessions are denied writes into `~/.cache/yay` and `~/.cache/mise/python/pyenv`; ACTION once on each Linux machine: empty both)

- **ACTION, once, after the apply.** Sessions could write both folders until now. The deny keeps what
  they hold, and yay and mise run it. No private-layer change.

  Close the running sessions, then run this from a terminal. Each step empties a folder and keeps the
  folder, so the deny always finds it. Where the apply said that either path is a symlink, look at the
  link first.
  - On Arch and the systems built on it:

    ```sh
    chmod -R u+w "$HOME/.cache/yay"
    find "$HOME/.cache/yay" -mindepth 1 -delete
    yay -Y --gendb
    ```

    It deletes yay's package clones, downloaded sources and built packages, so you can't downgrade
    from those. It also deletes your edits to a build file, and `vcs.json`, yay's record of
    development packages' commits. None of the deletion can be undone. yay clones a package again at its next install or update.
    `--gendb` rebuilds the record. It takes each development package's newest commit as the one
    installed, so rebuild any that you want brought up to date.
  - On every Linux machine:

    ```sh
    find "$HOME/.cache/mise/python/pyenv" -mindepth 1 -delete
    ```

    It deletes mise's clone of pyenv. mise clones it again when it next needs it (read in mise
    2026.11.14's source, not run). A Python that mise already built stays as it is.
- The base's `permissions.deny` now denies every session writes into both folders, by a command or a
  file tool. yay and mise run what they hold outside every sandbox. They are two of the folders under
  `~/.cache` with such content, and sessions may still write the others.
- The rule on pyenv does not cover the folders above it. A new suite, `test-cache-deny-rename.py`,
  measures whether a command can rename one and make a new pyenv. The result it records is a
  prediction until its first run outside a sandbox. It runs uncached, after each apply, in `land` and
  nightly, so a different result shows in the run after an apply or in the nightly. It skips where
  bwrap cannot start, and on macOS.
- In a session, mise can no longer compile a Python, and its Python version lists may fail. A
  terminal is not affected.
- The apply makes the folders (`run_after_create-sandbox-deny-dirs.sh.tmpl`): pyenv's on Linux,
  yay's on Arch and the systems built on it.
- After a cleared cache, the sandbox's placeholder, an empty file, can stay at either path until the
  next apply, which replaces it. yay or mise may fail to make its folder until then. The repair is in
  [`sandbox-grants.md`](docs/reference/sandbox-grants.md#cache-folders-the-base-denies-writes-to).

## 2026-12-21 (the nightly run's clone moves out of `~/.cache`; nothing to do)

- `apply-suites.py nightly` now clones into `~/.local/state/dotfiles/nightly-audit`. It runs that
  clone's code outside every sandbox, and every session may write `~/.cache`, where the clone was.
  No session is granted the new place, and `sandbox-grants check` reports a grant over it.
- The first nightly run after the apply removes the old clone at `~/.cache/dotfiles/nightly-audit`.
  It leaves the path alone where it or `~/.cache/dotfiles` is a symlink. A machine that never runs
  the nightly again keeps the old folder; nothing runs it, and it can be deleted.
  `~/.cache/dotfiles/gate-passed` stays.

---

## 2026-12-21 (`comment-lint` reads more Python docstrings; `image-bump check` keeps pin comments; this repository's land gate checks changelog names)

No private-layer change.

- **`comment-lint` reads Python scripts that have no `.py` name.** A shebang whose program is
  `python` or `uv run --script` now selects the Python rules. A folder named `python` does not.
  Their docstrings are checked, and a `#` inside a string is no longer read as a comment.

  A `uv run --script` script was not scanned at all before. A full run can report findings that were
  hidden. A gate that uses `--added-only` reports them only on lines a commit adds.
- **`comment-lint` reports more in one place and less in another.** A docstring no longer marks a
  file as generated, so only a comment does. A `.py` file that was skipped for its docstring's words
  is now checked, and can report findings. `1 findings` in a list of exit statuses is no longer a
  `stale-count`.
- **`image-bump check` rewrites only the pin line.** The pin file keeps its comment lines, blank
  lines, line endings and final newline. `tooling-reference.md` says both.
- **`apply-suites.py land` runs publish-check's changelog check first.** It refuses a deployed file
  that the unpublished commits add, delete or rename and the changelog does not name. In a clone
  whose `land.gate` runs it, set `dotfiles.publishRemote` and fetch that remote once. Without both,
  the gate fails. The `land` tool is unchanged, and so is a repository without
  `setup/publish-check`.

  With `DOTFILES_SUITE_SESSION` set and not empty, `land` skips this check.
  Such a run tests a commit for a landing made elsewhere, and the machine that lands runs it.

---

## 2026-12-21 (a compaction no longer marks a seat as in use; nothing to do)

No private-layer change. When a session compacts, Claude Code writes a `user` entry that resumes the
work, marked `isCompactSummary`. `fleet-canonicals` read it as a prompt the human typed. So the
presence mark named a seat he was not in, and `follow`, `request refresh` and `request down` were
refused for 15 minutes.

The 5-minute hold read the same entry. Neither counts it now, and `status` shows no `user-active` or
`present` age from it. The first prompt he types after a compaction starts the clock. A `/compact`
typed by hand moves no clock, as no slash command does.

Deployed files that change:

- `~/.local/bin/fleet-canonicals-queue`: the reading of a typed prompt.
- `~/.local/bin/fleet-canonicals`: the help text of `status` and `presence`.
- `~/.claude/skills/running-the-fleet/SKILL.md`: the list of what is not a typed prompt.
- `~/.claude/tooling-reference.md`: the same list.

---

## 2026-12-21 (three skills gain rules; nothing to do)

Skill text only. No tool, config key or deployed file changes.

- `vetting-tooling` also fires on deciding whether to keep, replace or consolidate a tool already in place.
  Its step 2 weighs the end state by fewer toolchains, one standard and the capabilities it unlocks.
- `register-standard` has one more rule in its Closing section, 17a: reopen a closed entry only with new
  evidence, and cite it in the entry's history line.
- `running-the-fleet` names the director's context bands by their config keys (`context-watch-pct`,
  `context-high-pct`, `context-critical-pct`) with the defaults the code sets. It adds three timing-slot rules
  (queue order, the machine's load and a running apply's suites before a grant, an extension for a
  disruption the holder did not cause) and one line for `fleet-wait` on Healthchecks `down` and `grace`.

---

## 2026-12-21 (the request queue and fleet-wait: no seat can hang them, and no park line is pushed out of the audit; nothing to do)

No private-layer change. This amends the park-check entry below, and it fixes two faults the runner
already had.

- **No lock blocks without a bound.** Two locks change: the mark's lock (`follow`, `request
  refresh`, `fleet-wait`) and a requester folder's withdraw lock (`request cancel`, `follow`, the
  runner). Each is taken without blocking and waited for 2 s at most. Then the caller goes on
  without it and prints one stderr line. One save is the exception: `fleet-wait`'s save of the
  audit offset alone, made when no park line was printed, does not wait. On a held lock it returns
  at once and prints nothing; the next poll tries again, and the offset is only a place to read on
  from. `fleet-wait` prints its header first.
- The mark's lock file is opened without following a symlink and without blocking. It is refused
  unless it is a regular file with one link. A link, a hard link or a FIFO a seat planted under its
  name gets one stderr line and no mark. Main has no such lock, so this adds none of the old risk.
- A seat holding its own folder's withdraw lock had stopped every runner pass. The runner's systemd
  unit ends a pass after 15 minutes; a Mac's LaunchAgent has no limit. Another seat can now delay a
  mark 2 s, and it cannot write one. It can delay the runner 2 s for each requester folder whose
  lock it holds, so a pass with n held locks takes n * 2 s longer. A withdraw that goes on without
  the lock can have its result replaced: the seat's `record_cancel` and the runner's can each write
  it, and the later write stands.
- **The snapshot is read only as a regular file, of at most 16 MiB.** A FIFO at `sessions.json` had
  stopped the runner's snapshot check, the presence guard, `follow` and `request refresh`. The same
  blocking read stopped every `fleet-canonicals` verb that reads the snapshot. All now read it the
  same way. A FIFO, a device or a file over the cap is refused. The refusals say so: the
  runner's and `fleet-canonicals`' own name the file as not a regular file of at most 16 MiB with a
  `takenAt`. They said "unreadable" before.
- `fleet-canonicals refresh` reads the snapshot again after it stops the old session, to wait for a
  retaken one. It reads the seat's state once (`snapshot_state_fresh`). Unless that is dead or
  absent, it then reads once a second (`snapshot_taken_fresh`) for up to
  `FLEET_REFRESH_SNAPSHOT_WAIT` seconds (30). Both used a blocking open with no size cap, so a FIFO there left the seat stopped and
  `refresh` hung. They now use the same reader. A snapshot they refuse reads as not retaken. The
  read prints nothing and the wait runs its whole time. `refresh` then stops with its "was not
  retaken" line. It launches nothing, and the seat stays stopped.
- A transcript under a session id's name must be a regular file for `transcript_start` to read it.
  A session id the snapshot names must be a safe id before it reaches a glob.
- Every seat may write the snapshot's folder, so the park signals warn, and they are not proof.
- Three limits that no text above names.
  - `fleet-wait` reads each JSON file it watches as a regular file of at most 16 MiB. These are the
    slot, the notification state, the snapshot and the result files. It opens the file without
    blocking. A FIFO or a larger file reads as absent.
  - The runner reads a result file through the same bounded reader as a request. A result over
    4 MiB reads as none.
  - The transcript readers refuse a session id that is not a safe one. The check comes before the id
    reaches a glob.
- **Upgrade effects.** A withdrawn file with an id over 128 characters gets one more audit line
  after the upgrade, if it is still within its seven-day retention. The line main wrote for it
  carries the whole id and no `id_sha256`. The check for a recorded withdrawal matches an id over
  128 only by `id_sha256`. After the new line, which has the sha256, it is recorded once.
- An ad hoc session named over 128 characters can be stopped only from a terminal. Only one
  launched before the upgrade can have such a name, since intake now refuses a requester of 102 or
  more characters.
- **The audit is read forward.** `fleet-wait` keeps the audit offset it read to in its mark,
  which is now `{"offset": ..., "ids": [...]}`, and reads on from there. It reads 64 KiB pieces,
  at most 8 MiB a poll. An audit shorter than the offset is read from its head. A wait with no
  mark offset yet starts at the audit's end, so it wakes only on a park served during it.
- The queue streams the whole audit in 64 KiB pieces, where main read it whole. In both tools, a
  line over 64 KiB is skipped and counted on stderr, so a reader no longer sees it.
- **The runner cuts each free-text field it copies into an audit line to 128 characters**, served or
  refused. That includes a message and a handoff path; the result file keeps them whole. A refusal's
  detail is cut to 2048 characters. A seat's long requests can no longer push other lines out of a read.
  The request's reason is in no audit line, only in the request and its result.
- **An id or a name an audit line holds is never cut.** Main's audit line holds both whole, and
  this keeps that: the field cut above never takes the id or the name. A whole id or name of any
  length would make a long line, so
  - intake now refuses an id or a name over 128 characters (the `shape` check). `request` refuses
    it before queueing. `request adhoc` names the requester that makes the name too long: more
    than 101 characters.
  - that refusal is recorded once. Its line holds the id or name cut to 128 characters, marked
    `id_cut` or `name_cut`, with the whole text's sha256 (`id_sha256`, `name_sha256`).
  - a withdrawn file with such an id is recorded once. Its line holds the id cut and marked, as a
    refusal's does, and the file is matched by that sha256. A withdrawn short-id request a seat
    wrote with a name over 128 characters gets its name cut and marked the same way.
  - The id a request tool makes keeps at most the first 104 characters of the name, so it is never
    over the cap. The request's own `name` field is whole.
- Three smaller changes of this round, not named above:
  - `last_park` reads the whole audit in pieces, so a line a seat pushed in cannot hide a seat's
    last refresh.
  - A non-object `seats` in the snapshot reads as no seats.
  - A snapshot that cannot be read leaves the park check no seat.
- Where a park signal goes absent, in the terms of the entry below. An absent signal counts as not
  seen, so one fewer warns.
  - (a) goes absent when the snapshot is missing, stale, not a regular file, over 16 MiB, or has no
    object for `seats`. It also goes absent when the seat's context reading is missing or out of
    range.
  - (b) goes absent when the seat has no session id, or an unsafe one. It also goes absent when the
    session's transcript is missing or not a regular file, or no timestamp in it parses. It also
    goes absent when the first entry that has a timestamp has one that cannot be read as a time,
    even if a later entry's would parse.
  - (d) goes absent when the snapshot is missing, stale or unreadable, or the context percent is
    missing or out of range. It also goes absent when the park text cannot be read as a regular
    file of at most 1 MiB.
- `fleet-wait` also wakes on a failed refresh's park line, which then says the seat may have no
  successor.
- `follow` and `request refresh` mark the park line they printed only in the requester's own
  session. A terminal's `--as <hub>` marks nothing, so the hub's `fleet-wait` still wakes on it.
- A mark file over 256 KiB cannot be read. It gets one stderr line and is rewritten.
  - `follow` and `request refresh` keep only the id they marked and no offset.
  - `fleet-wait` writes the audit's end as the offset, with no ids.
  - Either way the next wait starts at the audit's end. A park served since the last wait is not
    woken on.
- The gate text no longer counts a park placed short of the gate: "before" or "below" counts only
  when it leads to "context gate" with at most three words between ("below the 20% context gate"),
  so "parked, as planned before, at the context gate" still names the gate. It also splits a
  sentence at a stop followed by a capital.

A mark that is a list of ids reads as a mark with no offset.

---

## 2026-12-21 (fleet-canonicals: `follow` and `request refresh` warn when a park looks wrong; fleet-wait wakes on the warning; nothing to do)

No private-layer change. A parking hook measured context against the wrong window. It parked seats
at about 84k tokens of a 1000k window, and each was refreshed with no warning. Before a
refresh, `follow` and `request refresh` now weigh four signals for the seat:

- (a) context under `park-early-pct` of its window (default: the watch level), read as `status` reads it;
- (b) a session under `park-short-minutes` (15);
- (c) (b) now, and (b) on the seat's last refresh in the audit;
- (d) a handoff that says it parked at the context gate while under the watch level.

Two signals print one `PARK LOOKS WRONG: <seat>: ...` line: (a) with (b), (a) or (b) with gate
text, or (b) on two refreshes running. It prints once the request is queued. The refresh still goes
ahead; nothing refuses.

The measure is kept in a sidecar, `<id>.park.json`, beside the request. The request's own fields
are unchanged. A runner of this version reads each sidecar before the pass runs any request. It
copies a valid one into a served result and its audit line. A refused request carries no line.

An older runner ignores the file and serves the refresh. So the runner and the requester need not
update together. An older runner also never prunes the file; a runner of this version prunes it at
the retention age.

The runner now reads every request file and sidecar through one bounded reader. It takes only a
regular file: up to 4 MiB for a request, 4 KiB for a sidecar. A request that fails this, or does
not parse, is refused as malformed. The pass goes on to the rest.

`fleet-wait` wakes on a served refresh's audit line once for each park. It reads park lines from
the audit, which only the runner writes, and not from result files, which a seat can write. Its mark is `park-marks.json` in the reader's own
requester folder. `follow` and `request refresh` mark the line they printed there. Where the
session's name resolves to no requester folder, it wakes only on a park served during the wait. So
it does where its mark cannot be written.

A signal whose source cannot be read counts as absent. A handoff `--stub` wrote is not weighed. (c)
needs a refresh served by this version, so the first park after an apply has none. A refresh typed
in a terminal is not in the audit.

The cost of (c) counting short sessions only: two early parks in a row no longer warn on their own.
An early park with a park text that names the gate still warns, as (a) with (d).

The check is the coordinator's provisional call under the human's request, and is reversible
(`docs/reference/decisions.md`). The two keys sit in `~/.config/fleet-canonicals/config` beside
`context-watch-pct`; a domain need set neither. No band value or default of a context setting
changed.

---

## 2026-12-21 (seam-probe: the case `deny-missing` measures a `denyWrite` entry for a missing path; nothing to do)

`seam-probe` gains the case `shared-repo-seats deny-missing`. It measures what the sandbox does with a
`denyWrite` entry for a path that does not exist, `<repo>/.git/commondir`. It asks three things. Can a session
create the path? What does a process outside the sandbox see there while a sandboxed command runs?
Does that process's `git` still work?

The case ships as `deny-missing.sh`, which runs it, and `denymissing.py`, which holds its paths,
settings, outside readings and judgment.

Two arms are judged and two are reported, not judged.
It starts sessions, so it runs from a plain terminal (`seam-probe verify shared-repo-seats deny-missing`).

`seam-probe calls` now marks a Bash call that set `dangerouslyDisableSandbox` with `[unsandboxed]` after
its command, as it marks `[background]`. Nothing for a machine or a private layer to change.
`docs/reference/seam-probe.md` says how to read the result.

The case's own suite, `tests/test-seam-probe-deny-missing.py`, was checked by mutation: 82 mutants
(ids D35, D39 to D41, P09 and P18 were never defined), 45 killed by the suite's first tests and 33 by
tests added after them. D29 and P19 are equivalent and have no test. D30 and D31 change a verdict only
on a git reading that carries `failed`, which no producer writes; they are not equivalent, and tests
now pin both. Six extra mutants (N1 to N6) were tried; five were killed, and N3 (the gate on the
reading taken during the hold) survived until a test pinned it. The tests added with this entry kill
D30, D31 and N3, and the follow-up checks on the suite killed 7 re-run mutants of 7 (D30, D31, D31's
two lines removed, N3, the no-paths gate, a wider missing-call reason and a wrong control reason).
The builder's raw results for the 82 are gone, so the 82 were not re-run.

---

## 2026-12-21 (local-context-sync fix 9 and 10: a flag for entries an older tool wrote to, and release lines that give no step on the file)

No private-layer change. `local-context-sync`: `record.v2.json` entries gain `"older_wrote": true`
where `record.json` differs from the mirror (a value the tool did not put there, or an entry the older
tool dropped) and for every entry migrated from `record.json` alone. The flag is kept once set.
`record.json` is unchanged, so the older tool reads it as before; it never reads `record.v2.json`.

Why: the older tool keeps one hash per path, so a text it wrote and then replaced is lost to the
record. The tool cannot tell whether HEAD's file at such a path is that text or the repository's own
(a colleague's committed file, for one). For a flagged entry, the line that releases it now says HEAD
may hold a text of the tool's that the record lost, and to compare HEAD's file with the history of the private
layer's text for this clone (the lost text is an earlier version, not the current one). No release line gives a step on the file: none says to untrack, move or delete it.
Each says what stays: the file in the folder, loading (where the file is gone from the folder, that HEAD's
file stays tracked), and the text in the history. An entry only this tool wrote keeps the earlier line,
with the same statement of what stays. Nothing is written, removed or overwritten for a hash the tool
cannot prove it wrote, as before. The error for a released entry's file now says it holds no text the
record lists as the tool's, which is true of a lost text too. A record the tool cannot read now names the
file that is corrupt.

A limit: the flag is a hint. It is not set where an older tool wrote and a later write restored the same
hash (A, B, A), and a save by the tool of fix 8 drops it. It can be set where no older tool wrote: a run of
this tool that stopped between its two saves leaves `record.json` differing from the mirror, and so does
deleting `record.json`: every entry the mirror holds is flagged.

---

## 2026-12-21 (`sandbox-grants check` follows symlinks a glob matches and reads launch folders' and their repository roots' settings in full; nothing to do)

The kept-out check now reports too much rather than too little, except in the ways its help names.
These readings change:

- Against a file-tool hit (a `permissions.allow` rule or an added directory), an `Edit(...)` deny counts
  only as written. The kept-out path as written and its real path must each lie under a deny: one deny,
  or one for each name. A deny of `Edit(~/lnk)`, where `~/lnk` leads to `~/real`, no longer clears
  `Edit(~/**)` for a kept-out `~/real/data`. Denies of `Edit(~/lnk/data)` and `Edit(~/real/data)`
  together do. Against an `allowWrite` hit, a deny keeps its resolution.
- A glob with no `**` (once a trailing `/**` is dropped) is expanded against the disk, and each match is
  followed to its real path. `Edit(~/l*)` now reaches a kept-out folder that `~/lnk` leads to. The walk
  of each `{a,b}` alternative lists at most 2000 names, matched or not, and lists no folder on a network
  mount. An alternative it stops on counts as reaching every kept-out path under its literal prefix, and
  its line says so.
- A `--settings` file is read as a copy of the user settings. Outside `~/.claude`, its file-tool rule's
  `/x` and a relative sandbox entry are read against that file's folder and against `~/.claude`. Its
  lines name it "the settings file", and its remedies say to change that file itself. This amends the
  entry below, which read `/x` as `~/.claude/x` in every file. In the user settings `/x` is still
  `~/.claude/x`. A sandbox entry with a leading `/` stays absolute.
- For each seat's `canonicalLaunchDir`, relative to `$FLEET_ROOT`, else `~/Devel`, the check reads
  `.claude/settings.json` and `.claude/settings.local.json`. It reads the same two files in the
  repository root and the Git root above it, and, for a seat in a worktree, in the main checkout. Each
  is read as a full source: every write entry and key above. A rule's `/x` and a relative sandbox entry
  are read against the launch folder, the file's `.claude` folder and its parent. A line names the file
  and the seat as the place to fix. A `sandbox.enabled` set and not `true` is a line saying whether the
  managed settings make that file inert. `--no-repos` skips these files. This amends the entry below,
  which read no repository file for `sandbox.enabled`.
- An unreadable source leaves the run unclean, apart from the classes held under LIMITS (below). A repository file that exists and cannot be read, or whose
  JSON is not an object, or that is a named pipe, device or socket (never opened), a `.git` entry that
  cannot be read or is one of those, a key of the wrong type, and a fleet record with no `fleet-decl` on
  `PATH` are each a line on stderr, once however many readings raise it. Every other line still prints, and
  the run exits 2. A record with no `fleet-decl` was a note before, with exit 0. The held classes, listed
  under LIMITS in the tool's help: a malformed file in the admin-required reading (a dangling link and `[1]`
  exit 0), a parent key of the wrong type read as absent, and the other classes named there. A sandbox
  placeholder (a link to `/dev/null`, an empty read-only file, an empty folder) reads as no file, with a
  note. The Git root is found from the launch folder's real path, and a `.git` folder that is not a Git
  directory is passed over, as Git passes it over.
- `sandbox.filesystem.disabled` true, or a quoted `"true"`, in any source read is one line naming each.
- An entry holding a NUL character is a line, not a stopped run.

The tool's help and `docs/reference/sandbox-grants.md` list what the check can still miss: a symlink
inside a granted folder that leads into or above a kept-out path, a symlink matched by a glob with `**`,
`sandbox.excludedCommands`, the working directory and `--add-dir`, a seat's composed launch settings,
which `fleet-canonicals` passes inline, and a Git root found only through `GIT_DIR` or `GIT_WORK_TREE`.

No private-layer change is needed. After the apply, run `sandbox-grants check`; a new line says what to
change.

---

## 2026-12-21 (local-context-sync: no record entry is removed, and a committed file's is released; a second record file; advice that keeps edits; ignore routes)

No private-layer change. `local-context-sync`: changes to the record, to what the tool keeps and when
a run fails, and the rest advice and text. What it writes and removes changes in four cases:

- The tool takes a file as its own where it holds any text the tool wrote there, or the current
  text. Before, only the last write counted. So an earlier text put back by hand is rewritten
  while the text stays, and removed once the text is withdrawn. Before, the run called that file
  edited, left it and failed.
- A hand edit equal to the new text passes, and the record takes it as the last write. Before, the
  run called the file edited and failed.
- While HEAD holds the tool's text and the index has its removal staged, it writes and removes
  nothing. Before, it rewrote or removed the file there.
- The text is withdrawn and the file moved out of the clone, a run, and the file moved back. The
  tool from before this entry dropped the entry at that run, so it leaves the file. This tool keeps
  the entry, so it removes the file and says so.

The record gains a second file, `record.v2.json`, beside `record.json`. It keeps every hash the tool
wrote to each path, oldest first, and whether the entry is released (below). `record.json` keeps the
older form, each entry's last hash, for a tool from before this entry. Such a tool reads and rewrites
only `record.json`. The new tool rewrites `record.json` on every
save, with every entry, released ones too. A value there that an older tool wrote since is taken as
the newest write.

An entry an older tool dropped from `record.json` stays in `record.v2.json`. The older tool drops an
entry where it removes the file, whether the text was withdrawn or the clone is refused (the path is
not ignored, or a `.chezmoi*` entry stands at its root); where the file is gone; and, on every run,
for any entry whose path is gone. To remove an entry by hand, remove it from the "files" of
`record.v2.json` and leave its "mirror".

A limit: the tool takes one hash from `record.json`, the last. An older tool may write more than one
text there between two runs of this tool. Every hash before the last is lost, whether or not the
entry was dropped. Example: this tool wrote A. An older tool wrote B, then C. This tool then ran on
C. `record.v2.json` holds A and C, and B is lost.

A lost text is not the tool's own, so the next run judges a file or blob that holds it as foreign or
the repository's. A file in the folder that holds it is left, and the run fails. The line says the
file is not the tool's file or was edited since, and says to move it out of the clone. Where HEAD
holds it, the file counts as the repository's own.

The tool then releases the entry, leaves the file, and says HEAD may hold some or all of the tool's
private text. It does not say HEAD holds it. For a lost hash the tool writes, removes and overwrites
nothing; the loss makes it more careful.

A test runs the tool from before this entry on a record the new tool wrote. It leaves
`record.v2.json` as it was, and writes or removes no file it would leave alone on its own record.
Where it removes the file of a withdrawn text, it drops that entry from `record.json`, as on its own
record. The new tool's next run keeps the entry from `record.v2.json` and writes it back to
`record.json`. Another test shows the new tool
reads a record the older tool wrote, keeps every entry, and leaves none released.

The tool watches HEAD and the folder at each run; an entry is never removed. Before, an entry whose
file was gone was dropped where Git did not track the path. A checkout, a revert or a clone again at
that path could then bring the tool's text back with no entry, and no line warned. Now such an entry
is kept. Where the clone folder or its `.git` entry is missing, the run skips the entry and keeps it.

The costs: the record keeps an entry for every path the tool ever wrote, released or not, and each run
looks at each one. An entry holds one hash for each write. The tool writes only when the text changes,
so an entry gains one hash for each change of its text.

The tool now releases the record entry of a committed file, unless the file, HEAD's blob or the index
holds a text it wrote there. Here HEAD holds the path (committed, not in the index
only). The tool keeps the entry, writes nothing in the clone and leaves the file as it is. While the
entry is released, the file is the repository's own. No line warns of it or calls it edited, and the
tool never rewrites or removes it. A file untracked and ignored again is refused and never
overwritten.

A released entry turns active again where the file, HEAD's blob or the index holds a text the tool
wrote there, or its current text. Each run checks the file, then HEAD's blob, then the index where
Git tracks the path, and stops at the first with the tool's text. A revert of the commit that
replaced the file does that, and so does a checkout of an older commit.

While the text for that clone stays, the run fails with one line saying to remove the text. Once the
text left, the run passes, with a line on stdout saying the entry was released. The line of the run
that releases an entry warns: HEAD may hold some or all of the tool's private text. Before, the line
also said to remove the record entry by hand. While the text stays, a later run fails with a line that
says the entry stays released. Once the text left, a later run prints nothing: stdout is empty.

While the file, HEAD's blob or the index holds a text the tool wrote, the record entry stays active.
So an edit made and undone before the removal is committed leaves the file the tool's. Where HEAD
holds that text, every run fails with the same warning, also where the file is gone from the folder or
edited since. Where the index holds that text over the repository's own file in HEAD, the line says to
unstage it (`git restore --staged`).

For an edited file the line says first to move it out of the clone. Where the removal is staged and
not yet committed, the line says HEAD still holds the text. It says to commit the removal with `git
commit -- CLAUDE.local.md`, which commits that path alone. That command takes the path's text from
the folder. So the line says first to move an edited file out of the clone, or to delete the tool's
own file. Where the index holds the tool's text at another path, as after a `git mv`, the line names
that path too.

The warning lasts until a commit takes the text out of HEAD. The next run treats the file as the
tool's own: it rewrites it while its text stays, and removes it once its text left. An edited
file whose removal was committed with the file still standing meets the "edited since" line instead.

A text of the tool's on another branch or in a stash draws no line until a checkout brings it to HEAD
or the folder.

A line says HEAD holds the tool's private text at a tracked path only after a check of HEAD's blob
shows it. The folder may hold the tool's text over the repository's
own file in HEAD and the index. Then the line says to restore that file (`git restore`), and
that the restore discards only the tool's unchanged text.

To tell these cases apart, the tool runs more Git commands for a clone with a record entry. Counts
are Git calls per run, measured with a counting wrapper on `git`. An untracked file holding the
tool's text takes four, and five where HEAD is unborn (the clone has no commit yet). The tool from
before this entry takes three in both. The run that releases an entry takes five, and the run after
it takes six.

A gone file takes three where Git does not track the path, and four where HEAD is unborn. It takes
four where HEAD holds the path with the tool's text. It takes four where only the index tracks the
path and HEAD holds a commit without it. The index may hold the tool's text or other text. It takes
five there where HEAD is unborn. It takes five where HEAD holds the path and its removal is staged,
and five where the entry is released.

A clone whose folder or `.git` entry is missing takes none.

Known limit: where a repository commits a file identical to a text the tool wrote there, every run
warns. The tool keeps such a file as its own. To commit it, the repository withdraws the
text and removes the record entry by hand.

Where Git could not say what HEAD or the index holds at the path, the line says so. A link, or another file that is not a
regular file, is no longer called edited: the line says it is not a regular file.

No failure line for an edited or hand-made file says to delete it now. Each says to move the file out
of the clone, which keeps the edits and lets the next run pass. Where Git tracks such a file, the line
says to move it out first and then untrack it (`git rm --cached`). The order matters: `git rm
--cached` refuses a force-added, edited file that still stands. The line after a failed record save
gives the same order. A file edited after that failure is no longer told to be removed by hand.

Where the index holds the file but the folder does not, the line no longer says to move the file
out. It offers two choices: remove the text, or untrack the file. A file made by hand where a text
stands is offered a second choice too: remove the text for that clone. Where Git tracks the file in
its index only, that choice is offered only for a file with no record entry. For an edited file of the
tool's, removing the text led to a line that said to untrack the file.

Where the repository commits a `CLAUDE.local.md` of its own (HEAD holds it), no line says to untrack
it or move it out. `git rm --cached` would stage the deletion of the repository's file. The line says
to remove the text for the clone, and no record step: the tool releases that entry itself (above). Where
Git could not say whether HEAD holds the file, or what its blob holds, the line says so, instead of
saying that HEAD holds it. There the entry stays. Where the file stands and is not the tool's unchanged text, the line also
says to remove the entry from the record by hand.

Where HEAD holds the tool's own unchanged text, the line says that HEAD holds the private text. It
says to remove the file from the index and commit that removal, and that the history still holds it.
That is the only choice it offers. Below a link, the line for the tool's own file now gives its steps
in order: untrack, commit where HEAD holds it, then delete.

Every line that says to remove a text now says to remove it from the private layer's source, then
apply the private layer. The layer deploys the texts folder from an `exact_` source, so its next
apply put back a text deleted only from the deployed folder.

Below a link, and under a `.git` entry above the folder, the tool runs no Git. There the line also
names the step for a file a repository tracks or commits. For a committed file that step is to remove
the record entry by hand. Under a `.git` entry above, the tool's own
file is to be removed from that repository's index and deleted. Before, the line said only to remove
it from the index, and the next run failed the same way.

A test now follows the step each failure line names across the file's states, the text, the record
entry, Git's states with real commits, and a link or a `.git` entry above. Each path passes within
four steps, and none stages the deletion of the repository's file or loses an edit.

The "Git does not ignore the file" line and `docs/reference/private-layer.md` name both ignore
routes. One is a line in the clone's `.gitignore`, which is tracked and travels with the clone. The
other is a line in its `.git/info/exclude`. A client's or an employer's repository uses
`.git/info/exclude` only.

A "cannot be looked at" line names the folder at fault where the tool finds it: the first folder
from `/` down that lacks its search (x) permission. That covers the record folder's parents too.
Where it finds none, the line says to fix what the error names. A link that loops or ends too long a
chain of links is named so, not as a missing permission. A record key with a NUL byte or a lone
surrogate is now in the tool's and the reference's description.

The earlier entries left out when a clone path that is a symlink loop began to fail. Before the
lstat entry, every such run exited 0 with no line. Since it, the run exits 1 with a line where the
record names the clone's file. A present text with no record entry exited 0 until the entry on
unsearchable folders.

---

## 2026-12-21 (five small fixes to agent texts and tools; nothing to do)

Nothing here needs a step on an adopted machine. Each change reaches a machine at its next apply.

- Skill `handing-over-work`: the order form says what to do before an order runs on another machine
  or account. List what its answer may carry back. Check each item against the start file's private
  list.
- Skill `handing-over-work` and the `checker` and `critic` agents: a report that names a mutant gives its
  file:line and the change it makes. A reader then need not run the mutation pass again.
- Agent `builder`: keep the branch the worktree came with, and rename none; the dispatcher names it
  when it pushes. A rename exits 128 where `.git/config` is read-only, though the rename lands.
- `image-bump`: the "no descriptor" error names `--root DIR` as the way to point at a source tree.
  A descriptor that deploys to one machine only is not under the deployed `~/.dotlocal` on any other machine.
- `doc-lint`: `memory-ptr` is skipped in a file under a `frozen:` prefix, as `broken-link` is. A
  snapshot records what was written at the time, and a pointer in it is history. Outside a prefix
  nothing changes.

---

## 2026-12-21 (the settings apply names a changed Claude `env` and gives a removed key's restart step; ACTION once where the daemon predates the 400k-window apply)

When the merged `env` in `~/.claude/settings.json` differs from the live file's, `modify_settings.json`
now prints up to two lines on stderr. No line names a value, stops the apply or changes what it writes.
An unchanged `env` prints nothing.

- A removed key, a retired key included, gets a `Claude env keys removed` line naming it, with the
  daemon-restart step below.
- An added or changed key gets a `Claude env keys added or changed` line naming it and its kind.
  The line says its effect on a background session is not measured, and gives no step. On a new
  machine every key reads as added, so no step prints.

The reason: the Claude daemon starts every background session, and each one inherits the daemon's
process environment. Claude Code puts a variable that no settings source sets back to the value its
process started with. So a key an apply removes stays set in a background session until the daemon
restarts, as was seen on 2026-12-21. Restarting the session alone does not clear it. An added or changed key is not measured.

The step is for the person at the machine, to run after the apply has finished. The lines also print
on `chezmoi diff` and `chezmoi status`, which run this script too, and a restart before the apply
achieves nothing. A session cannot run it: the step runs outside every
Claude session, and the stop ends every background session.

1. Park each long-running session that can park. The stop ends every background session on the
   machine, parked or not.
2. At the machine itself, in a plain terminal outside any Claude session and not over SSH, run
   `claude daemon stop --any`.
3. Launch each background session fresh. Where it is a fleet seat that parked, run
   `fleet-canonicals refresh <name>`. Where it is a seat that could not park, run
   `fleet-canonicals resume <name>`.

The step is harmless where no Claude daemon runs: there is nothing to stop. The lines compare only
`~/.claude/settings.json`. A key removed from managed settings or from a seat's
`canonicalLaunchSettings` file prints no line, and needs the same step by hand. Skill
`claude-config-layers` has the rule.

The last line of the 400k-window entry below holds for an ordinary session only. A background
session keeps the removed `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` until the daemon restarts, not until the
session restarts.

**ACTION once on a machine whose Claude daemon was started before the 400k-window apply:** run
the step above, after the apply has finished. No private layer has to change.

---

## 2026-12-21 (the nested-data guard skips a worktree; suites render from a copy; nothing to do)

Nothing to do after the apply. `apply-suites.py pre` and `nested-data` no longer refuse an apply for
a worktree under `.claude/worktrees/` or `.worktrees/` whose `.chezmoidata` differs from the
checkout's. They walk no dot folder whose name does not start with `.chezmoi`.

Why: chezmoi's apply path (`managed`, `cat`, `diff`, `apply`) enters no such folder, so it never
read a worktree's data (measured on v2.74.2). Only `chezmoi data` and `chezmoi execute-template` do.
The 2026-12-02 incident, behind the guard's first entry, was a suite that rendered with
`execute-template` from the live source root, not an apply. Nested data below a plain folder is
still refused, in both forms (`sub/.chezmoidata.<fmt>` and `sub/.chezmoidata/<file>`). Two forms an
apply reads are still missed, as before this change: a `.chezmoidata*` file under `node_modules`,
and a file below the first level of a `.chezmoidata/` folder. A follow-up round closes them.

What defends it:

- Every suite that renders with chezmoi now gives it a copy of the tracked files
  (`tests/source_copy.py`; a shell suite runs `python3 tests/source_copy.py ROOT DEST`), so a
  worktree cannot make a suite pass or fail.
- `tests/test-chezmoi-skips-worktrees.py` runs in the fast tier, so `pre` runs it before each apply.
  On a machine missing a tool `pre` needs, every suite is skipped, this one included, and the apply
  goes on.
  It builds a fixture whose worktree folders hold data, a template, a script, a remove file, an
  external and a `dot_` file, and checks that `chezmoi managed` lists none of them and `chezmoi cat`
  renders the root's value, with a nested `sub/.chezmoidata.yaml` as the positive control. It prints
  the chezmoi version it ran with, and notes in one line if `data` or `execute-template` stop
  reading a worktree. `chezmoi --version` is an input of every suite's cache, so an upgrade re-runs
  it. If it fails after an upgrade, that chezmoi reads worktrees again: revert the guard's
  narrowing before the next apply.

---

## 2026-12-20 (`sandbox-grants check` reads a `/x` rule as `~/.claude/x` and reports the sandbox off as EXPOSED; ACTION if the user settings lack `sandbox.enabled: true`)

This entry amends the earlier `EXPOSED` entry of the same date. A file-tool rule written with one leading
slash, `/x`, is now read as `~/.claude/x`. Claude Code anchors such a rule there in the user settings. It is
matched against kept-out paths like any other path, and a deny written the same way clears it.

The sandbox off is now its own `EXPOSED` line, read from more than the user settings' `false`:

- The managed settings decide first. The check reads `managed-settings.json`, then each
  `managed-settings.d/*.json` by name, and the last file that sets `sandbox.enabled` wins.
- A quoted `"true"` or `"false"` there counts as that boolean, as Claude Code reads it. Only the
  lower-case spellings count. Any other managed value is ignored.
- A managed `false` is a line naming that file.
- A managed `true` gives no line only when the user settings say `true` too. Otherwise the line names
  the managed file. It says the check cannot see server-managed settings or a macOS profile. Under Claude
  Code's default `managedSourcesBehavior`, either can outrank the managed files and set them aside.
- With no managed boolean, the user settings decide. `false`, a missing key or a value that is not a
  boolean is a line, since Claude Code's default is off. For a non-boolean value, the line says it is set.
- Repository settings files are not read for this key.

The check now reads managed settings for `sandbox.enabled` and INERT's keys only. A clean result speaks
for what the check reads.

**ACTION if `sandbox-grants check` prints a sandbox-off line.** Set `"sandbox": {"enabled": true}` in the
domain's settings fragment. Removing a `false` is not enough, because an unset key is off too. Set it there
even where a managed file already sets it to `true`. A machine whose check prints no such line has nothing
to change. See `docs/reference/sandbox-grants.md`.

---

## 2026-12-20 (on macOS, `fleet-canonicals`' live-data check ignores case; ACTION if a Mac's record has a case-differing pair)

On macOS a launch can now refuse a write folder that differs only in case from a live-data path. An example is a
`canonicalData` folder `~/Data` beside a `liveDataPaths` entry `~/data`. The default macOS file system
ignores case, so the two name one folder there. The matcher `fleet-canonicals` uses for the live-data
check now folds case on macOS, and only there: Linux compares case exactly, as before. A write folder that
contains a case-differing live-data path gets the same note from `access` as any other. `sandbox-grants
check` loads the same matcher, so on macOS its kept-out check (EXPOSED) also reports an entry that differs
from a kept-out path only in case. `fleet-decl --check` takes the same decision from `fleet-canonicals`. On
macOS its `[liveDataPaths-overlap]` finding also reports a `canonicalData` or `canonicalWrites` path that
differs from a live-data path only in case. Where `fleet-canonicals` cannot be loaded, it folds case on
every platform. A deny still covers a path only by exact case, so on macOS a deny that
differs in case clears nothing. Every caller of the matcher refuses or reports on a match, so the fold can
add refusals and reports but never grants a path.

**ACTION if a macOS machine's fleet record has such a pair.** The seat's launch is refused, naming the
folder and the live-data path. Take the folder out of the seat's `canonicalData`, `canonicalWrites` or
launch-file `allowWrite`. Or correct the case of a path that was meant to name a different folder. A record
with no such pair starts every seat as before. See `docs/reference/fleet-sessions.md`.

---

## 2026-12-20 (overlay-doctor: an `exact_` or `remove_` entry fails only over a target the other layer manages; nothing to do)

No private-layer change. The cross-layer check flagged every `exact_` or `remove_` entry in either
layer. So a private layer with an `exact_` folder failed the doctor on every machine. An entry now
fails only when the other layer manages its target or a path below it. That covers a file, a
directory, a parent an external implies, and an external's own key.

The CONFLICT line names the entry and the other layer's path under it. An entry that does not fail
gets an `ok` line. `.chezmoiignore` is not read for this check, so it can over-report but never
under-report. An entry below a dot-named folder, such as a stale worktree copy under `.claude/`, is
no longer reported, since chezmoi ignores it.

---

## 2026-12-20 (the auto-compact window is pinned at 400k; the context cap and `--compact-pct` are retired; the context flags move below compaction; ACTION: remove the cap file)

The base's `modify_settings.json` now declares `env.CLAUDE_CODE_AUTO_COMPACT_WINDOW = "400000"` on every
machine. Each session compacts at the same size on every Claude Code build: near 367k on a 1M model,
or at the model's own window when that is smaller. Left to its default, the window is 1M before 2.1.334
and, from 2.1.334, 400k on most 1M models. The value is a bare token count, which every build reads.
The variable outranks `/autocompact` and `--autocompact`, so neither changes the window for one session.

The context cap, `~/.dotlocal/claude/context-cap-percent`, is no longer read. It set
`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, a percent of the window: beside the pinned window, a cap of 50 would
compact near half of the 367k trigger, about 183k. The apply now removes that key from the live env. A leftover cap file is named on
stderr at every apply. A fragment that declares the key has it dropped, with a line; neither stops the
apply. A fragment may still declare its own window, a whole number of tokens from 100000 to 1000000,
and its value wins; a value outside that range is dropped with a line, since Claude Code ignores a
window under 100000. `fleet-canonicals` also takes the retired key out of every seat launch: from the
environment it inherits, and, with a line, from a seat's `canonicalLaunchSettings` file. See
`docs/reference/private-layer.md`.

`fleet-canonicals`' one-launch override `--compact-pct N` is retired. `--compact-window TOKENS` (100000
to 1000000) replaces it on `request up`, `request refresh` and `follow`, and sets
`env.CLAUDE_CODE_AUTO_COMPACT_WINDOW` in that launch's `--settings`, over the pin. `--compact-pct` is
refused with a line naming the new flag, and so is a queued request that still carries
`override_compact_pct`. An audit line written before this change still names `override_compact_pct`;
`follow` no longer reads it, so it asks for no such flag to keep it.

The context flag defaults of `fleet-canonicals status` and `fleet-wait` move below compaction:
`context-watch-pct` 20 (was 50), `context-high-pct` 25 (was 65), `context-critical-pct` 35 (was 80).
The percent is of the context window, so on a 200k model the bands now flag from 40k. A domain that
runs such seats sets its own bands in `~/.config/fleet-canonicals/config`.

**ACTION if the private layer ships a cap file:** delete `dot_dotlocal/claude/context-cap-percent` from its
source and list `.dotlocal/claude/context-cap-percent` in its `.chezmoiremove`, since chezmoi leaves a
deployed file in place. Drop any `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` from its settings fragment and from
every seat's `canonicalLaunchSettings` file. A
context band or flag set as a share of the 1M window now sits against compaction near 367k, which is
36.7% of 1M: check each against that. After the apply, `~/.claude/settings.json` has
`env.CLAUDE_CODE_AUTO_COMPACT_WINDOW` = `"400000"` and no `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`. A session
started before the apply keeps its old window until it restarts.

---

## 2026-12-20 (local-context-sync: the edited-file advice, unusable record keys and an unsearchable folder now fail with a line)

No private-layer change. `local-context-sync`, three faults. A withdrawn text whose file was edited,
in a clone that still has its `.git`, now gets the keep-or-move advice, not "delete it by hand", which
lost the edits. A record key with a NUL byte or a lone surrogate is refused when the record is read, with
one line and exit 1, not a traceback. A record folder, or a clone, that lacks its search (x)
permission (not its read bit) made a run exit 0 with no line; it now fails with a line, and a record
entry stays. The advice named a folder that "cannot be read"; it now says what is needed. See
`docs/reference/private-layer.md`.

---

## 2026-12-20 (the `cold-reader` agent loads no CLAUDE.md file)

No private-layer change. The `cold-reader` agent now sets `omitClaudeMd: true`. It loads none of
the user's, the project's or the local CLAUDE.md files. A cold read must not have that context,
and it cost bytes on every run. No other agent holds the key. `researcher` and `finder` hold Bash, and the
user's CLAUDE.md holds their rules on private content and searches. `tests/test-agent-context-keys.py`
fails if any other agent gains the key.

---

## 2026-12-20 (local-context-sync: `.DS_Store` skipped, an unreadable clone no longer drops its record entry)

No private-layer change. `local-context-sync` now skips a file named exactly `.DS_Store` in the texts
folder, at any depth, with no line (Finder writes one into any folder it opens, and every run failed on
it); every other wrongly named file is still refused. An lstat error other than "not found" or "not a
folder" (a folder on the way lacks its search (x) permission) keeps the record entry, prints one line and fails the run; before, the entry
was dropped and the withdrawn file stayed loading. A withdrawn text whose file was edited since the last
write, under a `.git` entry above, now gets a line saying keep or move it, not "delete it by hand". A
record key that is absolute was already refused; the check is now written once. See
`docs/reference/private-layer.md`.

---

## 2026-12-20 (`sandbox-grants check` reports a write entry over a path kept out of sessions: EXPOSED; the data file gains `keptOut`; ACTION if the user settings reach a kept-out path)

`sandbox-grants check` gains the finding `EXPOSED`. A write row in `.chezmoidata/sandbox-grants.toml` may
now carry `keptOut = true`: a path no session may hold a write entry over. Two rows have it: the folder
where `local-context-sync` keeps its record, `~/.local/state/local-context-sync`, and the folder of
`machine-log`'s call log, `~/.local/state/machine-log` (`inSession` stays false on both, which still grants
nothing). The check reports each kept-out path once, naming every row and every entry in the user settings
(`~/.claude/settings.json`) that equals, lies above or lies inside it: a `sandbox.filesystem.allowWrite`
entry, a `permissions.allow` rule for a file tool (`Edit`, `Write`, `MultiEdit`, `NotebookEdit`) or a
`permissions.additionalDirectories` entry. An in-session row of the base's data that reaches a kept-out
path is reported too. A relative sandbox entry is read against the settings file's folder, and an empty
`allowWrite` entry is skipped. A kept-out path and each write entry are also matched through the real
path of their deepest existing parent. So a symlinked parent is followed before the folder under it
exists. A hit is cleared by its source: a `sandbox.filesystem.denyWrite` entry clears `allowWrite` hits
only, and an `Edit(...)` deny in `permissions.deny` clears hits from every source. A deny clears only
when its path is literal, or literal with a trailing `/**`, so a deny with any other wildcard clears
nothing. A deny covers a kept-out path only when it lies at or above the path's real path. So a deny over
a name that a symlink inside it leads out of clears nothing. A deny clears a hit only from an entry equal
to it or broader, both as written and resolved. An entry strictly inside the deny stays a hit. A glob
clears only when no match of it that reaches the kept-out path lies strictly inside the deny. Each
`{a,b}` alternative is judged alone. So `~/.local/state/**` and `~/.local/state/*` clear under a deny of
`~/.local/state/d`, and `~/.local/state/**/*` does not. That is the worst-case reading, provisional, and
it can only over-report. Some forms cannot be resolved: a file-tool rule written bare, with `./` or
with one leading slash `/x` (in the user settings `~/.claude/x`), `Edit(~user/x)`, a relative added
directory, an entry that is not a string. Each is its own EXPOSED line, naming the rule, the settings
file and a remedy that fits its case. The check does not resolve these forms yet, so no deny clears one.
A bare rule is the exception: an `Edit(...)` deny over every kept-out path drops it. Each key that
opens every path is its own EXPOSED line too: `sandbox.enabled` false, `sandbox.filesystem.default` "allow", `sandbox.filesystem.disabled`
true, `permissions.defaultMode` "bypassPermissions". Globs are matched with `fleet-canonicals`' matcher,
which the tool loads from that file; when that file is missing or does not load, the other lines still
print and the check exits 2. It does not read `sandbox.excludedCommands`, `sandbox.allowUnsandboxedCommands`,
the session's working directory (a write root), managed settings, a repository's settings files (apart
from INERT), a seat's launch file or `--add-dir`, so a clean result speaks for the user settings only.
`overlay-doctor` Tier G now counts `EXPOSED` lines, and `list --all` marks a kept-out row.

**ACTION if the user settings reach a kept-out path** (an entry such as `~/.local/state`, which makes
`sandbox-grants check` print `EXPOSED` and exit 1): narrow the entry in the domain's settings fragment,
because the apply rewrites the arrays it declares in `~/.claude/settings.json`. Delete a file-tool
`permissions.allow` rule from the live file too, because the apply only appends to that array. A machine
whose check prints no `EXPOSED` line has nothing to change. See `docs/reference/sandbox-grants.md`.

---

## 2026-12-20 (the sandbox placeholder rule lists ten more `.claude/` names; ACTION if a private layer keeps its own copy)

Claude Code 2.1.353 makes an empty read-only placeholder at ten more names under `.claude/` (`agents`,
`commands`, `hooks`, `launch.json`, `loop.md`, `output-styles`, `routines`, `scheduled_tasks.json`,
`skills`, `workflows`). A checkout that does not ignore one showed an untracked file, which `land`,
`apply-status` and `worktree-removable` read as a change. Their shared rule now lists those names too, 23
in all. Its conditions are unchanged: a device, or an empty regular file with no write bit, at a listed
name passes. A file of any other name, one that holds a byte, or one with a write bit is still a change.

**ACTION if a private layer keeps its own copy of the placeholder list** (an apply wrapper does): add the
same ten names to it, in the same order as the base's list. A private layer with no copy has nothing to
change. The fixed rule is in force on a machine only after the apply that installs it; until then the
installed tools use the old 13 names.

## 2026-12-20 (`mutant-text-check` sees helpers named `mutations` or `mutate`, reads a list a function builds, and reads nested pairs)

**ACTION if a private layer's gate runs `mutant-text-check` and has a test file with a `def mutations` or
`def mutate` helper (or a shell function of either name) and no map line for it.** After the apply the
check fails `UNMAPPED` for that file: the wider helper pattern now sees it, where before a map of comments
only exited 0 and read nothing. The fix is a map line for the file, using the two new forms where its
mutants need them, or `none <reason>` where it holds no mutant text:

- `list <function>.<name>` (`list mutations.cases`) reads a list literal that a function assigns to
  `<name>`, at any depth of the module, plus any `+=` of a list literal to it in that function. A
  plain selector still means a module-level list.
- `find={N[*].M}` takes item M of each inner tuple of field N, for an element such as
  `(what, [(old, new), ...], test)`. Each find text is checked as `count` says. Only `find=` takes it,
  once per template; `name=` using it is a map error (exit 2). An element the form cannot read counts in
  `unread=`.

The base's own map needed one new line, for the check's own mutants; its `unread=19` line is unchanged.

## 2026-12-20 (the live-data refusal covers the launch directory, symlinks and globs; `fleet-decl --check` reports an overlap)

**ACTION if a private layer's fleet record lists a `canonicalData` path or a `canonicalWrites` repository
inside a `liveDataPaths` path (or equal to one).** `fleet-decl --check` now prints `[liveDataPaths-overlap]`
for each such pair, so `overlay-doctor` (its manifest check gates on exit 1) reports it. Nothing else in the
base fails on it: `wt-config-gen` reads only its `[worktrunk-` lines, no `run_*` script or apply hook runs
`--check`, and `fleet-canonicals init` stops only on a finding of the seat's own project. Change the record
so no seat writes a live-data path.

`fleet-canonicals` refuses more at a launch (`up`, `init`, `refresh`, `resume`, `--dry-run`, a queued request;
`access` prints the same line). A launch directory that equals a live-data path or lies inside one is refused:
the sandbox lets a session write it with no list entry, so it was never checked. Each write folder and
live-data path is compared as written and with symlinks resolved; an overlap in either refuses. A glob
`allowWrite` entry that can match a live-data path or a path inside one is refused, and one that matches a
folder holding one is a note; the match is on the text, never an expansion on the disk, and a trailing `/**`
is the folder before it. A record with no overlap starts as before. `liveDataPaths` may name a file as well
as a directory; the reference pages say so. `mutant-text-check --help` now prints the map's line forms.

---

## 2026-12-20 (local-context-sync: private CLAUDE.local.md files written into clones)

**ACTION if a private layer wants private `CLAUDE.local.md` texts in clones.** Add `CLAUDE.local.md` to
the layer's root `.chezmoiignore`, so a file of that name at its checkout's root is never deployed to home.
Before a text can be written, add the line `CLAUDE.local.md` to each target clone's own `info/exclude`
(`git rev-parse --git-path info/exclude` names it, also in a linked worktree). The tool counts only the
clone's own ignore files, so a global ignore file does not satisfy it. Without texts the tool does nothing. Lay the texts folder out so a deleted text leaves the deployed
folder: `exact_` on every folder level down to each text, plus a kept file (such as `.keep`) in the top
`exact_` folder, so Git never drops that folder; without the kept file, removing the last text leaves the
deployed file in place. Name the folder `private_` and each text file `private_CLAUDE.local.md`, so they
deploy at 0700 and 0600. Do not use `.chezmoiremove` for this: a line that names a path where a text stands
makes chezmoi report `inconsistent state` and exit 1.

New tool `local-context-sync` writes `CLAUDE.local.md` at the root of Git clones from texts in
`~/.dotlocal/local-context/`, where a text's path below that folder is the file's path below home. It
writes only where the clone's own ignore files (`.gitignore` files and `info/exclude`) ignore the name and
Git does not track it, and only over nothing or its own unchanged last write; anything else is left with
one line and exit 1. Where a `.gitignore` line un-ignores the name, the line names that file and line
instead of telling the user to add an exclude line, which a `.gitignore` line would outrank. A text at the
root of the texts folder and a linked folder inside it are refused with a line (a refused text's file is
never removed as a text that left), and so is a text that cannot be read, alone. A text that left has the
tool's unchanged file removed, also where the folder's `.git` entry is gone, since the file loads by folder; there a `.git` entry in
any folder above it, on the path as given or where it really leads, keeps the file, with a line,
because a repository there may track it.
A failed record save removes the file just written. A deleted text
leaves the deployed texts folder only through the layer's source layout (see the ACTION above). The file
is created with mode 0600 and reset to it on every run. A failed record save stops the run. It refuses a clone whose root holds a `.chezmoi*` entry (a chezmoi source checkout,
where the file would be deployed to home) and any path with a link in a folder from home down to the clone.
It never removes a file tracked by a repository the walk can see, one with a `.git` entry in the clone or
above it. A bare repository whose `core.worktree` names the clone or a folder above it is not seen. A file
only it tracks can be removed. It replaces its own file by a rename after re-checking the inode and
hash, which narrows the window for a swap but does not close it. It keeps a record entry while its file
stands, and holds a lock (`record.lock`) for the run. The lock also proves the record's folder is writable
before any clone is written. The record of its writes is in `~/.local/state/local-context-sync/`.
`context-footprint` now counts `CLAUDE.local.md` (and its imports) beside each `CLAUDE.md` in the chain, so
a machine whose clones carry one reads a larger total. The base's own `.chezmoiignore` and the overlay
skeleton's now list `CLAUDE.local.md`. See `docs/reference/private-layer.md`.

---

## 2026-12-20 (skill register-standard: SKILL.md holds the new form, the old form moves to three pages)

Nothing to do after the apply. In skill `register-standard`, `SKILL.md` now holds the standard of a
register in the new form, word for word as `references/new-form.md` held it, which keeps the shape the
check reads and the worked entry. The old form's 14 numbered sections move whole, with their numbers, to
three new pages: `references/old-form.md` (sections 0, 1, 3, 4, 7, 12 and 13), `references/old-form-filing.md`
(2, 6, 8, 10 and 11) and `references/old-form-closing.md` (5 and 9). `SKILL.md` has a line that says which
page holds each section, so a text that cites "section 6" finds its page. No rule changes and no text is
cut. A new suite holds each page under 14,000 bytes, each numbered heading on one page, each
`references/<name>.md` in the skill to a page that exists, and the description to 1,000 bytes with its terms.

---

## 2026-12-20 (seam-probe: the case `overlap-lists` measures a folder in several sandbox lists; nothing to do)

`seam-probe` gains the case `shared-repo-seats overlap-lists`. It measures what the sandbox lets a
session do with a folder named in more than one of `allowWrite`, `denyRead` and `denyWrite`: one
folder in all three, a folder in both denies inside a write folder, one folder in the write and read
lists only, and a write folder inside a read-denied folder. A session lists the folder, reads a file
in it and writes a file in it, and saves its own `/proc/self/mountinfo` lines for the path. The first
three must be unreadable; the fourth and every write are reported, not judged. Its folders are made
under a scratch root in the probe's fixture directory and removed at the end. It starts sessions, so
it runs from a plain terminal (`seam-probe verify shared-repo-seats overlap-lists`). Nothing for a
machine or a private layer to change. `docs/reference/seam-probe.md` says how to read the result.

---

## 2026-12-20 (fleet-canonicals refuses a write folder that is a live-data path)

**ACTION if a private layer's fleet record lists a folder in a project's `liveDataPaths` and also as a
seat's write folder.** Every session's settings deny reading and writing a live-data path, and the sandbox
leaves a folder that is also granted for writing readable. So `fleet-canonicals` now refuses to start (`up`,
`init`, `refresh`, `resume`, a queued request) a seat when one of its write folders equals a `liveDataPaths`
path of any project, or lies inside one. A write folder is a `canonicalData` path, a `canonicalWrites`
repository, or an `allowWrite` path of the seat's `canonicalLaunchSettings` file. The refusal names the
seat, the folder and the live-data path, and `fleet-canonicals access <seat>` prints it and exits 2. A
record that `fleet-decl --live-data-paths` cannot read (exit 2) refuses the launch as well.

Such a record must change: remove the folder from `canonicalData` (or the repository from `canonicalWrites`,
or the path from the launch file's `allowWrite`) or from `liveDataPaths`. A write folder that contains a
live-data path is not refused; `access` prints a note for each such pair. A record with no overlap starts as
before and passes the same settings. `fleet-decl --check`, `overlay-doctor` and `sandbox-grants check` do not
compare the two lists, so an apply does not fail on an overlap; the refusal shows at the seat's next start.

---

## 2026-12-20 (doc-lint: an advisory check for invented labels, and a range report)

Nothing to do after the apply. A repository opts in: one `label-shape: <regex>` line per shape in
its `.doc-lint` (the key repeats; a shape is a Python `re` pattern, with no flag or boundary added).
Without the key the check is off, and each run says so on stderr. With it, `doc-lint --added-only`
reports a made-up name for a piece of work in an added markdown line, as `[invented-label]`.
The category is advisory: the commit gate (`--blocking-only --added-only`) prints and refuses
exactly what it did. Fenced code, inline code, `>` lines, one-line double-quoted spans and
`frozen:` paths are exempt. `doc-lint --label-report <older>..<newer>` prints the findings of a
landed range, then a count for each shape and a total, and exits 0 whatever it found. `--help`
now prints the module's text. No shape list ships in the base.

---

## 2026-12-20 (new tool: sandbox-route-scan, a read-only scan for two routes out of a sandbox)

Nothing to do after the apply. The new `sandbox-route-scan` finds symlinks in the folders a sandbox may
write. It also finds git config keys that name a command, which git runs outside the sandbox's view.
It writes nothing and follows no symlink. `--since YYYY-MM-DD` also reports files under
`~/.cache/oh-my-zsh` modified since then. Exit 1 on a finding.

An optional `~/.dotlocal/sandbox-route-scan/expected` lists findings to leave out; the base ships none.
Skill `running-the-fleet` says to run it at each wake.

---

## 2026-12-20 (`fleet-readout week` reports on a register in the new form; `register intent` and `parts`)

Nothing to do after the apply. `fleet-readout week` gains an eighth section for each register in the new
form (an entry as a folder holding `state.md`). It compares the register at two commits: the last dated at
or before the window's end and the last dated before its start. It prints the entries closed and opened and the
parts finished. It also prints the started work that no commit changed in 14 days, and the work done
ahead of the order in `INTENT.md`. For a register that changed, it prints the Now group and asks
whether it is still right. With no `INTENT.md` at the end commit it says so instead.

The section prints no count of tasks. A register in today's form prints what it printed before, with no
eighth section. The Friction and Provisional decisions sections now also read `friction.md` and
`history/<date>.md` in each entry folder.

`register` gains what the report reads. `list --json` gives an entry folder a `parts` list, with each part's
status and each task's id and state. `intent [--json]` prints the ids under each group of `INTENT.md`.
Single-file entries keep their output unchanged.

## 2026-12-20 (`request refresh` places the seat's staged handoffs before it writes the request)

Nothing to do after the apply. `fleet-canonicals request refresh <name>` now runs
`fleet-canonicals place --seat <name>` in the requester's own session, as `follow` does. It places after
every check passes and before it writes the request. The new session starts from the placed copy, and
the hub runs no `place` after `request refresh`. A placement that fails still lets the request be
written. The output says the handoff was NOT PLACED, and the session starts from the staged copy.

A refused request places nothing, and no other verb places. The request runner places nothing: it runs
outside every sandbox, and a placement commits through the handoffs repository's hooks.
`place --seat <name>` is new: it places, reports and prunes only that seat's dated handoffs.

---

## 2026-12-20 (a commit that edits a slow suite's own tests runs that suite; seven skill lines from the friction list)

Nothing to do after the apply. The commit hook's `apply-suites.py check` ran the fast tier only, so a
commit that changed only a slow suite's own file passed without running it. It now runs a slow suite
whose own file is staged (`tests/test-x.py`, project `suite-x`), and says so in one line. When Nx
cannot list the slow suites, that suite is left to `land`, as before, and a line says so.

The skills gain lines for faults that sessions met more than once:
- `working-in-worktrees`: push a new branch without `-u`, and write a document that names a removal
  command with the Write tool.
- `writing-zsh-commands`: a redirect into a refused folder runs nothing; join a `cd` to its next
  command with `&&`; use an absolute path in place of a `cd` to a glob or a variable.
- `fleet-messaging`: after a seat's refresh, send to the `from` address of its latest message; type
  no time into a message.
- `running-the-fleet`: a new seat's first start is `request init <seat> --handoff <path>`.

---

## 2026-12-20 (a presence mark refuses a seat's refresh or stop while the human is in that seat)

Nothing to do after the apply. No private layer supplies anything new, and no session gains access. A seat
writes only its own request folder, which its launch already grants.

`fleet-canonicals` has a new verb: `presence set <name>`, `presence clear <name>` and `presence show`. It has a
new flag too, `--human-ok` on `follow`, `request refresh` and `request down`. The mark says which seat the human is in, at most one. It is read
each time, from the human's typed prompts in each seat's transcript and from records in each writer's own
`presence.jsonl`. It ends 15 minutes after the seat's last clock start, a typed prompt or a `set`.

What changes for a machine:
- While a seat holds a live mark, `follow`, `request refresh` and `request down` for it are refused. The runner
  also refuses a queued one when it takes it up. Before, the runner held such a request for 5 minutes after the human's
  last prompt and then ran it. That hold stays, and now acts once the mark has moved or ended. A request that waited
  for it before is refused now, so ask again after the mark has ended.
- `--human-ok`, from a requester in `request-any`, passes the mark. On `follow` the one flag passes the handoff's
  `held:` line too, and the line it prints names each guard it passed.
- `fleet-canonicals status` shows `present Nm` on the live seat's line. A `refresh` or `down` typed in a terminal is
  never refused by the mark, and prints a line.
- Skills `running-the-fleet` and `parking-and-handoff` say when a seat clears its own mark: when the human orders its
  park or says he is leaving.

---

## 2026-12-19 (`mutant-text-check`: a commit-time check that each mutant's text is still in its tool)

Nothing to do after the apply. A new tool, `~/.local/bin/mutant-text-check`, reads a repository's
`tests/mutants.map` and refuses a mutant test whose planted text is gone from the tool it mutates.
Until now only the nightly mutant run showed such a mutant, a day after the commit that made it stale.
The base's suite `tests/test-mutant-text-check.py` runs it on the base in the fast tier, in about
0.2 s. It reads literals only, runs nothing, and lists each mutant it cannot read with the count.
The map gives each test file's count of such mutants, and a different count fails the check.
A private layer with mutant tests may ship its own map and call the tool from its gate
(`docs/reference/private-layer.md`, "Mutant tests").

---

## 2026-12-19 (the worktree hook refuses `wt done`, `wt merge`, `wt step prune` and `wt step relocate` in a session)

Nothing to do after the apply. Each of these worktrunk commands removes or moves a worktree, and
`claude-worktree-hook` let a session run it. Each one then stopped halfway in the sandbox, as a
session's `wt remove` does. A removal or a move is the user's, in their own terminal.

- `wt done` and `wt step done` are the base's alias for `wt remove`, then `git-branch-gone`. The hook
  reads only the command line a session typed, so it did not see the removal inside the alias. It
  now refuses the alias by name, with the refusal it gives a removal.
- `wt merge` is refused unless it carries `--no-remove`, and `wt step prune` unless it carries
  `--dry-run`, with the same refusal. A session that lands with `wt merge` adds `--no-remove`. The
  skill `working-in-worktrees` says so.
- `wt step relocate` is refused with its own text: a session cannot move a worktree.
- The scanner now skips the values of the global options `--config` and `--config-set`, as it did
  for `-C`. Before, `wt --config <file> remove x` read the file as the subcommand and passed.
- `--help` and `-h` pass for each command: they remove nothing.
- An alias that a private layer defines around `wt remove` is still not seen.

---

## 2026-12-19 (the file tools are denied the session transcripts; the merge joins `permissions.deny`)

Nothing to do after the apply. The merged `~/.claude/settings.json` now denies
`Edit(~/.claude/projects/**/*.jsonl)` in every session. A `.jsonl` file there is a session transcript,
and a resume loads it. A line that a session's Edit or Write tool wrote there would reach the
resumed session as a prompt the person typed. The rule names `.jsonl` files only: a project's
`memory` folder there stays writable. The Bash sandbox is a separate guard and is not changed here.

`permissions.deny` is now joined like the sandbox grant arrays. The base's rules come first, then the
fragment's, a rule both declare kept once, and the join replaces the live list. Before this, a
fragment's deny list replaced the base's. A fragment that declares no deny list gets the base's rule,
then the live file's rules. So a machine loses no deny rule it held. A fragment that already
lists the same rule keeps it once.

---

## 2026-12-19 (no session removes a worktree: the base grants no removal exclusion; ACTION only for a private layer that grants one)

Nothing to do after the apply, unless a private layer grants a removal (below). The base no longer lists `git worktree remove *` or
`wt remove --no-hooks --foreground *` in `sandbox.excludedCommands`: the two rows with
`tool = "claude-worktree-hook"` are gone from `.chezmoidata/sandbox-grants.toml`, so the merged
`~/.claude/settings.json` holds neither. A measurement on 2026-12-19 showed why: git runs a program that the
repository's own configuration names (`core.fsmonitor`), so a session's excluded removal ran that
program outside the sandbox, as the user. Changes:

- `claude-worktree-hook` refuses every worktree removal in a session (`git worktree remove`,
  `wt remove`, any form, bare ones too), with or without worktrunk installed. The message says that a
  session can't remove a worktree, that the removal is the user's in their own terminal, and to run
  `worktree-removable` and hand its commands to the program manager. It used to allow the bare forms.
- `worktree-removable` and `wt-fetch-base` print their removal commands as commands for the user's
  terminal and say that a session does not run them. A session hands the user its leftover worktrees as
  those commands, and the user runs each in their own terminal. That is a new step for the user: before,
  a session removed its own worktrees.
- The seam-probe case `worktree-takeover exempt-remove` is retired with its fixture `exr`: there is no
  exemption left to measure. `seam-probe trust worktree-takeover` no longer lists `exr`.
- The skills `working-in-worktrees`, `parking-and-handoff`, `fault-isolation` and `scratch-copies`
  and `dot_claude/tooling-reference.md` no longer tell a session to run a removal.

**ACTION, only for a private layer that lists either command in its own `excludedCommands`:** delete
those rows. Until then its sessions keep the route outside the sandbox. The hook still refuses the
command line, but a hook is a weaker guard than the sandbox.

---

## 2026-12-19 (oh-my-zsh's cache moves to `~/.local/state/oh-my-zsh`; one step, recommended)

One step, after the apply: once every open shell has been restarted, remove the old
`~/.cache/oh-my-zsh` (`rm -rf ~/.cache/oh-my-zsh`; nothing reads it then, and it can't be restored).
Until then, a shell started before the apply still reads it.

`~/.zshrc` set `ZSH_CACHE_DIR` to `~/.cache/oh-my-zsh`, a folder that a sandboxed Claude Code session
can write. oh-my-zsh autoloads functions from that folder and sources files kept there, so a file
planted in it ran in the next shell outside the sandbox.

- The cache is now `~/.local/state/oh-my-zsh`, made by `~/.zshrc` with mode 0700 before oh-my-zsh
  starts. No sandbox write list holds it. A looser mode is tightened to 0700.
- `~/.zshrc` refuses that folder if it is a link or lies behind one, or is a file. It also refuses a
  missing folder it can't make, and one not yours or not writable. It then prints one line and keeps the cache in a fresh
  folder under `$TMPDIR`, removed on exit. Where even that fails, oh-my-zsh is not loaded.
- It never lets oh-my-zsh fall back to `~/.cache/oh-my-zsh`. It also drops that folder from `fpath`
  and unsets an inherited `ZSH_COMPDUMP`. A shell inside a sandbox takes the throwaway path wherever
  the sandbox makes the folder read-only.
- A session can also write its own working folder. One started in `~` or `~/.local` could write the
  new folder; no seat starts there.
- The first terminal after the apply builds the cache again: the completion dump, the generated
  completions and each plugin's small cache. That start is slower, once.
- The fragment is `.chezmoitemplates/zshrc.omz-cache`; the suite is `tests/test-zshrc-omz-cache.py`.

---

## 2026-12-19 (the request queue's withdraw lock follows no link; nothing to do)

Nothing to do. `fleet-canonicals-queue` opened each requester folder's `.withdraw.lock` for writing,
which follows a symlink and truncates its target. A seat can write its own folder, so it could plant a
link there to a file the runner's user owns.

- Both opens (a `request cancel`, and the runner's pass that records withdrawn requests) now go through
  one helper. It opens without following a symlink and without truncating, then refuses a file that is
  not regular or has more than one link.
- A refused `request cancel` exits 1 and names the lock. The runner skips that folder, says so on stderr,
  and records the others.

---

## 2026-12-19 (`machine-log`: the journal and unit state for named seats, outside the sandbox; ACTION)

ACTION, for a domain whose seats should read the journal: add `machine-log *` to
`sandbox.excludedCommands` in each such seat's launch settings. A new tool and two new sandbox rows,
neither of which grants anything: the tool reaches no session from the base. A session without the
exclusion runs it sandboxed: it warns that it could not write its call log, and where the sandbox
denies the journal it reads nothing.

- `machine-log` shows a session the systemd journal (`unit NAME WINDOW`, `kernel WINDOW`, `wifi WINDOW`,
  `crashes WINDOW`), a unit's state (`state NAME`) and the next timers (`timers`), read-only. A window is
  `boot`, `1h`, `1d`, `7d` or `30d`. A name must match a unit the machine lists, whole; a `.slice` or `.scope`
  unit, a transient `run-*` unit, the user's manager `user@*` and a template are refused. It prints no
  environment or command-line field. Lines of the message shapes known to carry a command line are
  dropped, with one line counting them. The residual, accepted provisionally: a command line inside another
  message shape can still print. It takes no other option, and keeps the newest 2000 entries of a read
  (a provisional cap). Every call is logged to a folder that no sandbox grant covers. On a machine without
  `journalctl` it says so on stderr and exits 2.
- `.chezmoidata/sandbox-grants.toml` gains the row `machine-log *` (kind `command`, `inSession = false`):
  it records the tool and grants nothing, so only a seat whose launch settings name it runs it. There it
  runs outside the sandbox, so its checking is the boundary. Its call-log folder,
  `~/.local/state/machine-log`, gets a write row with `inSession = false`: the row records the folder
  and grants nothing, so no session can edit its own record.

---

## 2026-12-19 (`land check` scans the branch's commits for a leak-guard marker; nothing to do)

Nothing to do. `land check` now refuses a commit that adds a leak-guard marker, which the commit hook
misses when it was skipped (a rebase, a cherry-pick, `--no-verify`).

- `leak-guard range <base> <head>` scans every commit in `base..head`: each commit's whole diff, so a
  commit that removes the line afterwards does not hide it. It scans each commit's message too. It
  reads a merge commit's diff against each parent, so a change made in the merge itself is seen. The
  pre-push hook still reads no merge diff. It applies the same exemptions as the hooks (no pattern files,
  `leakDisable`, notes or internal policy, own prefix, warn mode). In a strict repository it refuses a
  sensitive term too, as the hooks do.
- `land check` runs it from the integration branch's tip to `HEAD`, before the gate, and refuses
  with exit 1 and nothing recorded. `land merge` and `land status` run it again, so a message
  amended after a passing check is refused. With no integration branch, nothing changes.
- land finds `leak-guard` on `PATH`, else beside itself, and refuses when it finds none.
  `LAND_LEAK_CMD` replaces the command (for tests). Every refusal shows leak-guard's own report. A
  deployed `leak-guard` older than this change has no `range` mode (exit 2): land says so, and refuses
  until the base is applied. A scan that runs past 300 seconds refuses.

---

## 2026-12-19 (`register clean-start` moves a register to the new form; nothing to do)

Nothing to do. A register's seat runs the move once, by hand, when its draft is agreed.

- `register clean-start --draft FILE` moves a register to the new form, and stages it by name. It
  sets no tag and makes no commit. `--dry-run` prints what the real run would do and refuse, and
  writes nothing. `--dry-run --write` also renders the tree, unstaged, in a scratch clone only.
  Skill `register-standard`, page `references/clean-start.md`, has the steps.
- The real run refuses in nine cases, and then writes nothing. The cases are a tracked change, a
  `--draft` finding, and the tag `register-old-form` (`--tag NAME`) missing or not at `HEAD`. The
  others are a failed count, and a task row with no quote, past the open tasks or with a quote
  that doesn't match. Then a draft path under `plans/`, `research/`, `specs/`, `reference/` or
  `runbooks/` that names no file. The seventh is a file or a symlink already at a path the move
  writes, which is never overwritten. The eighth is a path the move writes that the repository
  ignores. The ninth is a draft that maps two standing entries with a Friction list.
- The eighth stop also refuses on an answer from `git check-ignore` that it cannot read:
  - an exit other than 0 or 1;
  - output that no NUL ends, or fields not four to a path;
  - exit 0 with no match.
- A path that a `!` rule keeps is not ignored.
- After the corrections, the run lists each line that still names a moved file's old path, for
  the seat to correct by hand. It lists four shapes under the register folder, and no other:
  - a name that starts with a moved entry's id: cut short (`ID-...md`), a glob (`ID*.md`) or a
    bare id;
  - a moved folder: `closed/`, or a folder under it;
  - a glob in the register folder or a moved one, such as `docs/register/*.md`. Its last part
    starts with `*` or with this register's prefix, and ends `.md`;
  - in a register file that stays, each of these written from its own folder. A glob counts there
    only when it starts with an id's prefix, such as `ABC-*.md`.
- The page lists the shapes the run is known to miss or list wrongly.
- `register-lint --draft` reads a fence as CommonMark does: a four-backtick fence holds a
  three-backtick line.
- `register-lint --draft FILE --json` prints the findings and the draft's model in one object.
  `register` reads the draft through it, found on `PATH` or named by `REGISTER_LINT_CMD`.
- `register related` and `register health` read the archive, `docs/register/old/`. `health`
  reports nothing about an archived entry itself.
- An old standing Friction entry's open lines move to `<new id>/friction.md`, each with its number.
  Page `references/friction.md` names the file.

## 2026-12-19 (`writing-lint` reports a Vale failure, and the commit is refused; nothing to do)

Nothing to do. A machine where Vale checks the staged markdown sees no change.

- `writing-lint` now names Vale's own error when Vale checks nothing, such as when it rejects its
  config. It prints the error's `Text` and `Code` and exits 1. Before, it printed `{` as the reason,
  then "0 alerts", and exited 0, so an unchecked file read as a clean one. A report of alerts still
  exits 0, and a machine without Vale still gets one line and exit 0.
- The base's `.githooks/pre-commit` now refuses a commit when `writing-lint --staged` exits nonzero.
  Alerts still refuse nothing. Without Vale, the commit goes on, as before.
- `register-lint`: a `dropped` entry owes no `**Proof:**` line. `no-proof` reads `done` entries only.
- The start file gains two sentences: line 15 states least access, and line 30 says replies are
  sometimes read aloud on a phone. Skill `parking-and-handoff`: a session decides what becomes of its
  own subagents at a park, and reports it.

## 2026-12-19 (`register-lint`: the new form's last checks before a move; nothing to do)

Nothing to do. No register is in the new form yet, so no register gains a finding. A register that moves
meets these at its first commit after the move.

`register-lint` now refuses, in a register of entry folders:

- an open entry's `state.md` with more than 25 lines that are not blank (`state-long`);
- a `done` or `dropped` entry whose `state.md` has no `**Proof:**` line linking to a file under its own
  `history/` (`no-proof`);
- an open entry of the archive `old/` with no line in `old/MAP.md` that names its id whole (`map-missing`). The
  status is read from the old entry itself;
- an `INTENT.md` without one of its three groups (`intent-missing`), and an entry with two lines in it
  (`intent-twice`);
- a part file not named `part-<n>.md`, such as `part-01.md`, which was read as part 1 (`part-number`).

Only an archive's entries count as ids now: a name deeper in `old/` no longer counts toward the one-prefix rule.
`--draft` also refuses a state section over 25 lines, and an order line with no id (`order-no-id`). It refuses a
part heading of another entry, and a part or an entry given twice (`draft-heading`). The lines under such a
heading used to fold into the section above it. `--citations` reads entry folders and the archive, where it
found no entry before.
Skill `register-standard` lists each refusal in `references/lint-refusals.md`, and `references/new-form.md`
names the `Proof:` label and the 25-line limit.

---

## 2026-12-19 (`follow` and a launch override, `apply-status wait --since`, `writing-lint`; nothing to do)

Nothing to do. Four changes, and no private layer supplies or changes anything for them.

`fleet-canonicals follow` takes `--model`, `--effort` and `--compact-pct`, and passes them to the refresh it
queues, as `request refresh` does. Where the seat's last launch carried an override, `follow` never carries
or drops it on its own. Given none of its flags, or only some, `follow` refuses before `place` and names
each flag left out. `--drop-override`, passed alone, refreshes the seat on what the manifest and the seat
file declare. `follow --help` states the two limits of the audit record it reads.

`apply-status wait --since` reads a time with no zone, as `2026-12-18 21:05`, in the machine's zone. A time
with a zone works as before.

`writing-lint` hides a quotation whose opening mark follows one or two asterisks, as in `*"…"*`, from every
rule. Before, each long quotation written in emphasis raised a sentence-length alert.

Skill `writing-zsh-commands` says that the sandbox refuses a background job's `$CLAUDE_JOB_DIR/tmp`, so
temporary files go in `$TMPDIR`.

---

## 2026-12-19 (`fleet-canonicals resume`: a row whose id isn't a string, and the copy line; nothing to do)

Nothing to do. `resume` changes what it prints and when it reports a copy. No private layer supplies or
changes anything. `fleet-canonicals --help`, under `resume`, states the whole rule.

A wake counts a new row whose id isn't a string as a copy only once its wait runs out. Before that, such a row
may be the woken session listed before its pid record is written. When that record shows, the wake is
confirmed in place and exits 0.

The copy line says nothing was closed, and names no step that closes a row. It names each new row and gives
the count when more than one is new. A copy seen only by its pid record is named by that record's session
id. The line then says the listing may not show it yet. Every line of `resume` names an id that isn't a
string by its JSON text, with non-ASCII escaped.

A fork's close loop checks an id's type before it compares the id with the new session's. A row whose id is
the number 9 is no longer taken for a new session "9". The refusal for such a row says this tool has no
step that removes it. It says that a row that stays listed goes to the human.

---

## 2026-12-18 (`worktree-removable` and `apply-suites.py nested-data`; nothing to do)

Nothing to do. Two additions, and no private layer has to supply or change anything for either.

`worktree-removable [REPO...]` (new, `~/.local/bin/worktree-removable`) lists the linked worktrees of each
repository that may be removed. It removes nothing, fetches nothing and writes nothing. A worktree is
removable when its tree is clean and its work is elsewhere. That holds in three cases. Its commit is an
ancestor of the default branch. Every commit of its branch was cherry-picked there. Or `origin` holds its
commit under its own branch name or any other. A locked worktree and one whose directory is gone are kept. For each removable
worktree it prints the path, the branch, the reason and the removal command to run; for each kept one, the
reason. With no argument it reads the current directory's repository.

`python3 tests/apply-suites.py nested-data [ROOT]` runs the nested-data guard on its own, without the suite
run. It prints each nested chezmoi data file that `pre` would refuse, one per line, under ROOT (default:
this source tree). Exit 0 when there is none, 1 when there is one, 2 when it cannot answer. An older
`apply-suites.py` without the command exits 2 with its usage line, so a caller can tell the two apart.

---

## 2026-12-18 (ACTION: the `kb` tool, its skill and `fleet-repo link` are gone; `canonicalContext:` is gone too)

ACTION for a private layer. The old knowledge base is retired from the base, and so is everything
that read its root.

What went:

- The `kb` tool (`~/.local/bin/kb`), its twelve test suites, the skill `kb-tier0-writes` and the
  page `docs/reference/knowledge-base.md`.
- `fleet-repo link`, the verb that made a `CLAUDE.local.md` symlink into the knowledge base's
  projections. `clone` and `update` no longer make that link either. `fleet-repo link` is now an
  unknown verb (exit 2).
- The `kbDomain:` manifest key. `fleet-decl --check` no longer knows it: a project that still
  declares it gets `[unknown-key] <project>: kbDomain is not a declaration this fleet reads (typo?)`
  and exit 1, so a stale key is reported rather than ignored.
- `KB_ROOT` and the kb config file (`~/.config/kb/config.toml`) as inputs to `fleet-canonicals`. The
  launcher no longer reads either.
- The `canonicalContext:` manifest key, the path of a seat's own record. `fleet-decl --check` no
  longer knows it: a project that still declares it gets `[unknown-key] <project>:
  canonicalContext is not a declaration this fleet reads (typo?)` and exit 1, as for `kbDomain:`,
  and `[canonicalContext-value]` is gone. `fleet-canonicals` no longer appends a record to a seat's
  file, and `list` no longer shows a `[seat record: ...]` column. A seat's own text has one home: the
  duties file `canonicalDuties:` names, relative to the seat-settings root, ten lines at most. Longer
  standing context belongs in the repository's own context file or its register. A seat with role
  lines or a duties file still gets one file in `--append-system-prompt-file`: its role's lines, then
  its duties. An `independent` seat with no duties gets none.

Before the apply: list each use on this machine.

Run this on each machine before its first apply of this change. It only reads: it changes, deletes
and sends nothing. It is POSIX `sh`, so it runs the same from zsh.

```sh
sh <<'EOF'
echo "== 1 kb tool"; command -v kb || echo "not on PATH"; ls -l "$HOME/.local/bin/kb" 2>&1
echo "== 2 kb config"; c="$HOME/.config/kb/config.toml"; if [ -f "$c" ]; then grep -n -E '^\[|^root' "$c"; else echo "none: $c"; fi
echo "== 3 KB_ROOT"; printenv KB_ROOT || echo "unset"
echo "== 4 each kb root: seat records, projections, other records, its commit gate"
roots=$( { printenv KB_ROOT; grep -h -E '^root *=' "$c" 2>/dev/null | sed -E 's/^root *= *"?([^"]*)"?.*/\1/'; } | sort -u )
for r in $roots; do
  echo "-- root $r"
  ls -l "$r/context/seats" 2>&1
  find "$r/index/projections" -type f 2>/dev/null
  echo "files outside index/: $(find "$r" -type f -not -path "$r/index/*" 2>/dev/null | wc -l | tr -d ' ')"
  grep -n -E 'kb (lint|project|index)' "$(dirname "$r")/.githooks/pre-commit" 2>/dev/null
done
echo "== 5 CLAUDE.local.md files and links"
find "$HOME" -maxdepth 6 \( -path "$HOME/Library" -o -name node_modules -o -name .cache -o -name .git \) -prune -o -name CLAUDE.local.md -print 2>/dev/null | while read -r p; do ls -l "$p"; done
echo "== 6 manifest keys"; grep -n -E 'kbDomain|canonicalContext' "$HOME/Devel/mani.yaml" 2>&1
echo "== 7 skill copies and skipSkills"; ls -d "$HOME/.claude/skills/kb-tier0-writes" "$HOME/.dotlocal/skills/kb-tier0-writes.md" 2>&1; grep -n skipSkills "$HOME/.config/chezmoi/chezmoi.toml" 2>&1
echo "== 8 the private layer's source"
if s=$(chezmoi-overlay source-path 2>/dev/null); then grep -rn -I -E 'kbDomain|config/kb|KB_ROOT|canonicalContext|fleet-repo link|kb-tier0|projections/' --exclude-dir=.git --exclude-dir=.claude "$s"; else echo "no chezmoi-overlay"; fi
echo "== 9 git hooks that run kb (the apply deletes the tool)"
find "$HOME" -maxdepth 7 \( -path "$HOME/Library" -o -name node_modules -o -name .cache \) -prune -o -type f \( -path '*/.git/hooks/*' -o -path '*/.githooks/*' \) -print 2>/dev/null | while read -r h; do grep -l -E 'kb-precommit|(^|[^a-z_-])kb (lint|project|index)' "$h" 2>/dev/null; done
echo "== 10 other callers"; crontab -l 2>/dev/null | grep -n -w kb; grep -rl -w kb "$HOME/Library/LaunchAgents" 2>/dev/null; grep -n -E 'kb (lint|project|index|new)' "$HOME/.claude/CLAUDE.md" 2>/dev/null; echo "end"
EOF
```

Move each use it lists to its new home by the bullets below, and drop none. Keep the output on the
machine that printed it. It names that machine's paths, files and private-layer lines, so none of it
goes into a commit, a message or a report.

What a private layer must do:

- Move each seat's own text into a duties file under the seat-settings root (ten lines at most; move
  anything longer to the repository's own context file or its register), name it with
  `canonicalDuties:`, and drop `canonicalContext:`.
- Give every seat a `canonicalRole` (`independent` at least). Duties are read only in a record where
  seats have roles, so without one a seat's duties file is ignored.
- Apply this change in the same sitting as the base, before any launch of a seat that declared
  `canonicalContext:`. After the base is applied, `up`, `refresh` and `resume --fork` ignore the
  stale key and start the seat without its text; only `fleet-decl --check` (which `init` runs)
  reports it. Run `fleet-decl --check` after the apply.
- Drop `kbDomain:` from every project entry in the manifest.
- Drop the kb config template and any apply step that runs `fleet-repo link`.
- Remove what the old tool left on each machine: the deployed `~/.config/kb/config.toml`, and each
  `CLAUDE.local.md` symlink it made at a repository root, which now dangles. The base's apply removes the deployed `~/.local/bin/kb` and
  `~/.claude/skills/kb-tier0-writes` itself.
- Before applying, remove each hook or script that runs `kb`: the apply deletes the tool, so it
  fails from then on. `kb install-hooks` wrote a `.git/hooks/pre-commit` marked
  `kb-precommit (generated)` that runs `kb lint` on every commit. A repository's own tracked gate
  may call `kb` too.
- Drop `kb-tier0-writes` from the machine's `skipSkills`, where it is listed. While it is listed,
  the base ignores the skill's target, so its removal line does not act there. A private layer that
  lists the skill in its own removal list removes the copy either way.
- Drop `kb-tier0-writes` from any list of skills that read a `~/.dotlocal/skills/` fragment, and
  delete that fragment.

To check: `fleet-decl --check` reports clean, every seat declares a `canonicalRole`, and
`fleet-canonicals up --dry-run <seat>` shows a `seat lines` line for each seat that has role lines or a
duties file (an `independent` seat with no duties shows none).

---

## 2026-12-18 (`fleet-canonicals request`: a model, effort and compaction override for one launch; nothing to do)

Nothing to do. `request up` and `request refresh` take three optional flags that change that one start and
are never saved: `--model <tier>`, `--effort <level>` (`low`, `medium`, `high`, `xhigh`, the values Claude Code
accepts for `effortLevel`) and `--compact-pct <N>` (1 to 100, set as `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`). The
manifest and the seat file are not written, so the next start without flags uses the declared values.

Only a requester in the new config key `request-override` may pass them; its default is `director-canonical`
and the config can add names. Another requester is refused with a reason naming the key. `--model` accepts
`fable` here; an ad hoc session still refuses it. The values are checked at `request` and again by the runner
and the launcher. A `resume` takes none, since a wake keeps the session's saved options. The audit line of a
served request names each override. What `request-any` and `request-own-verbs` allow is unchanged.

---

## 2026-12-18 (`context-footprint` estimates 2.8 bytes a token, not 4; nothing to do)

Nothing to do. `~/.local/bin/context-footprint` now divides bytes by 2.8 to estimate tokens, where
it divided by 4. Session transcripts record the tokens each first request was charged, and a whole
first request ran at about 2.8 characters a token.

The rules files alone ran at 2.96, and the skill list at 2.8 once or 2.2 by a fit. For this setup's
mix, about 93,000 characters of rules and 30,000 of skill list, the total is within about 4% either
way. A mix with more skill list reads lower. The skill list's row alone may be low by up to 21%.

What changes in its report:

- The estimated token totals rise by about 43%. The bytes of each component don't change.
- The budget in tokens doesn't change. It is read from `CONTEXT_BUDGET_TOKENS`, then
  `~/.dotlocal/context-budget`, else 25000, as before.
- The budget row's bytes fall by 30%. At the default of 25000 tokens, they fall from 100000 to
  70000. A domain's own budget stays in tokens, and its row's bytes fall by the same 30%.
- So a total that was under its budget may now read as over it. The tool still only reports.

`CONTEXT_BYTES_PER_TOKEN` now also takes a decimal such as `2.8`, and every integer form it took
before.

---

## 2026-12-18 (`asks`, the questions seats put to Jeremy; nothing to do)

A new tool, `asks`, deploys to `~/.local/bin`. It keeps the questions that seats put to Jeremy, and his
answers, in each writer's own `asks.jsonl` under the request queue's folder: `add`, `list` (`--mine`),
`answer` and `show`. `add` refuses a question with no `--entry` or no `--searched`; `answer` is allowed
only to the director, or to the seat that asked the question and says Jeremy spoke to it
(`--spoke-to-me`). It prints the line to paste into the entry.
`fleet-canonicals` now shows a starting seat each answer to its questions that it was not shown, under
"Answers to your questions", once. A start with no such answer gives the same prompt as before. The
director is read from the fleet record. No private layer has to change, and no session is granted new
access: the tool writes only the folder the queue already grants each seat.

Rules fixed before it was used, all in `asks --help`. Which answer counts (provisional): the director's
outranks one from a seat with `--spoke-to-me`; within each kind the earliest time wins; an answer dated
before its question does not count. A `--spoke-to-me` answer counts only from the seat that asked the
question; one from any other seat counts for nothing, a seat its `--seat` names included. A question id
held in two or more folders is disputed (provisional), since `add` never makes one. `list` and `show` name
each folder. No `--spoke-to-me` answer counts for it, and `answer --spoke-to-me` refuses it. The director's
answer counts as for any question. Names: `--as`,
every `--seat` and the folder a record is read from must be a seat the fleet record declares, or
`jeremy`; refused at write, skipped with a warning at read; the `jeremy` folder may hold questions but
not answers. `resume` now shows the same answers as a start, and a start or wake marks them shown only
once it succeeded; at most 10 show at a time, with a last line saying how many more show at the next
start. A damaged line, a file that is not UTF-8, or a folder that cannot be read is skipped with a
warning naming the file and line, and the other records still list.

Four rules were then tightened (all in `asks --help`). One line: every stored field (id, entry, by, at, the
question, searched, the words) is shown on one line in `list`, `show` and the start text, each run of
whitespace or control characters becoming one space, so no field can start a line or forge an order; `add`
and `answer` refuse a newline or other control character in `--at`, `--entry`, `--searched` and `--seat`;
the question text and `--words` may hold newlines. Size: in a start text a question is cut at 300
characters and an answer's words at 1,500, each cut marked `… (asks show <id>)`, and the whole block stays
under 16,000 bytes; answers that do not fit count in the last line and are shown at the next start. The
director may now answer after a `--spoke-to-me` answer, and his then counts; a second director answer, or
any answer after his, is still refused. An unreadable fleet record is said: every verb prints one warning
naming the failed command and its error, `add` and `answer` then exit 2 and write nothing, and `list`, `show`
and the launcher go on with the default director. A duplicate question id is warned about, naming both files;
`add` warns about skipped lines like the other verbs; an argument that is not UTF-8 exits 2 with a message.
`resume --fork` now shows the answers too (it never marks them shown; see the last paragraph).

Six faults were then fixed (all in `asks --help`). A lone UTF-16 surrogate in a stored field (a hand-written
`\ud800` escape) is read as U+FFFD, so `list`, `show`, the start text and every message get valid UTF-8, and
the other questions still list; before, it made `fleet-canonicals` fail and the seat not start. Building the
start block is now one guarded step: any fault in it warns and starts the seat without the block. A record
whose id is over 100 characters or holds whitespace is skipped with the warning for a bad line, because a cut
marker must name an id that `show` finds. Every stored field in a warning or refusal is flattened to one
line too. When the director answers after a `--spoke-to-me` answer, `show`, the start text and the director's
`answer` say that it replaces the earlier one. The help no longer says an answered question is never
answered again: a second answer is refused except the director's after a `--spoke-to-me` one.

More faults were then fixed, in the paragraphs below: those in `asks` are stated in `asks --help`, and
those in `resume` in `fleet-canonicals --help`. A record nested thousands deep exhausted the stack in the
surrogate scrub. It stopped every verb, and a seat started without its answers. The scrub is now a loop, and
any fault in reading one line skips only that line, with the warning naming the file and line. The whole id
rule is stated in `asks --help` and in the tool reference. A record is skipped with a warning when its id is
over 100 characters, holds whitespace or a control character, or has a leading "-".

One function now decides whether an answer replaces the earlier `--spoke-to-me` one. So the director's
`answer` no longer prints the note where `show` does not (a seat's answer stamped after the director's). The
cut marker in the `clip` docstring now reads `…`. `resume --fork` showed the answers and marked them shown
once a row that was new appeared. It now shows them in the fork's start text and never marks them shown, so
the next `up`, `refresh` or wake shows them again. A repeated answer costs a line, and a lost one costs the
human's answer.

`resume` now handles a row whose id isn't a string, as `fleet-canonicals --help` states under `resume`. The
fork's new session is only a row with a string id that wasn't listed before the launch. `resume` refuses a
seat with a listed row whose id isn't a string. It refuses with or without `--fork`, and a dry run too,
before anything is launched or closed. A row with no id, or a null id, is refused the same way
(provisional). Whether Claude Code lists such a row while a session starts was not checked.

A seat whose newest row with a string id is running is named as running, with "Attach instead", before the
refusal is checked. A running row whose id isn't a string is refused like any such row. The refusal names
`claude agents --all --json` to find the row, since this tool cannot close it by id.

A fork never takes such a row, listed after the start's read, for its new session. It leaves the row listed
and says it may be a running session. A wake reports such a row as a copy, by its id's JSON text, once its
wait runs out with the woken session unseen. The line points to `claude agents --all --json`.

A wake's copy line no longer says "`down` the other": `down <name>` stops every row of the name, the
original among them. The line now names no step that closes anything.

No lock keeps a second fork or a refresh of the same name out of a fork's window. The window runs from its
read of the list before the launch to its close listing. A row one of them starts before the poll counts as
new, and the fork's own session may then be closed. A row one of them starts after the poll is closed by the
fork, and that call's session is lost.

---

## 2026-12-17 (the register's new form: `register`, `register-lint`, `adr-lint`, `doc-lint`; nothing to do)

Nothing to do. Skill `register-standard` describes a new form for a register entry: a folder holding
`state.md` and one `part-<n>.md` per part, beside single-file entries. Its pages
`references/new-form.md`, `new-form-readings.md`, `clean-start.md` and `lint-refusals.md` hold the
detail.

`register` reads entry folders and the archive `old/` that a clean start leaves. It adds
`log <id> <text>` and `next <id>`. `register-lint` checks the new form's parts and a draft
(`--draft`). It also checks each seat's limit of active entries, set by the optional manifest key
`canonicalActiveLimit` (default 2; `docs/reference/fleet-manifest.md`).

`adr-lint` and `doc-lint` resolve ids in the new form. `doc-lint` no longer reports a link-shaped
code span in a table cell, or inside a fence nested in a longer one, as a broken link. A register in
the old form reads as before.

---

## 2026-12-17 (three skills cut under 14,000 bytes; nothing to do)

Nothing to do. Skills `working-in-worktrees`, `project-documentation` and `writing-zsh-commands` each
keep their rules in `SKILL.md`, now under 14,000 bytes. The detail moved, word for word, to new pages
in each skill's `references/` folder, and `SKILL.md` says when to read each page. `land` now also
passes an empty file with no write bit under a name the sandbox masks, as `working-in-worktrees` says.

---

## 2026-12-17 (the writing check: `writing-lint` and a session hook; ACTION to turn the hook on)

The writing standard now covers every document, record, handoff, message and report, with one
exception: a website's copy, the text its visitors read. The start file's rule 32 and skill
`writing-standard` say so.

Two new tools run the standard's Vale rules (`~/.config/writing-standard/`). Both only report and
never refuse anything.

- `writing-lint` checks markdown files, or with `--staged` the added lines of a commit. This
  repository's `.githooks/pre-commit` runs it, through `run-repo-gates`.
- `claude-writing-hook` is a Claude Code `PostToolUse` hook. It shows a session the report on a
  markdown file it has written.
- A repository may ship `.writing-standard` at its root, with `copy: <glob>` lines naming its website
  copy; both tools skip those files. `docs/reference/private-layer.md` has the format.

- **ACTION, to turn the session hook on:** the base does not declare it. List it in the private
  layer's settings fragment (`settings-declared`) as a `PostToolUse` hook, matcher
  `Write|Edit|MultiEdit`, command `~/.local/bin/claude-writing-hook`. Leave it out where the machine
  may not run Claude Code hooks.
- **Vale must be installed** for either tool to report. Without it, `writing-lint` prints one line
  saying the check did not run, and the hook prints nothing.

---

## 2026-12-17 (context-lint: `## Goals` may come first; nothing to do)

Nothing to do. `context-lint` accepts one optional section, `## Goals`, as the first `##` section, before
`## Tasks`. Any other optional section before `## Writing here` is still refused, and so is `## Goals`
anywhere else before it. The skill `project-context-file` says the same.

---

## 2026-12-17 (the start file replaces the old rules; ACTION on every machine)

`~/.claude/CLAUDE.md` is now the start file: one page of numbered rules, rendered from this machine's own
values. The apply deletes `~/.claude/standards/`. That removes its six files: `autonomy.md`, `corrections.md`,
`delegation.md`, `sessions.md`, `verification.md` and `working-style.md`. `tooling.md` and `tooling-reference.md` stay as pages to look tools
up in, and no session loads them.

- **ACTION, before the apply:** read the rendered page (`docs/reference/private-layer.md`, "The start file") and set the
  `startFile*` values this machine wants in `~/.config/chezmoi/chezmoi.toml`. With none set it works as it is.
- **ACTION, where the machine has its own `~/.dotlocal/claude/CLAUDE.md`:** it still loads, after the start file. Compare
  the two, and take out of yours what the start file says or what points to `standards/`. Set `startFileImport = false`
  only where no such file is wanted.
- **ACTION, where a private skill half or hook points to `~/.claude/standards/`:** those files are gone. The rules a skill
  needs are in the skill. `rg -uu 'claude/standards' ~/.dotlocal ~/.claude/hooks` finds what is left.
- A file you wrote yourself at `~/.claude/CLAUDE.md` is kept beside it, as before (`setup/preserve-claude-md`).
- A session that is running keeps the rules it started with.

---

## 2026-12-17 (fleet-canonicals: roles, reach and orders; nothing to do until a seat gets a role)

Nothing to do where the fleet record gives no seat a `canonicalRole`: seats start exactly as before. Where
you want the roles, `docs/reference/setting-up-a-seat.md` has the steps.

- **A seat's lines.** A seat with a role loads that role's lines, filled in from the fleet record, then its own
  `canonicalDuties` file. The lines live in `~/.local/share/fleet-canonicals/seat-lines.md`. **Once one seat has a role, every seat needs one,** and a start is refused where a value is missing.
  `independent` is the role of a seat that loads none of the lines.
- **What a seat can reach.** `canonicalWrites` and `canonicalData` become its grants, and every other seat's repositories and
  data are refused to it. `fleet-canonicals access` prints the result. Save it before a change (`access --all --save <file>`), and compare
  after it (`access --compare <before> <after>`).
- **An order at a start.** `request up`, `refresh` and `resume` take a message of up to 40 lines, as text or from a file.
- `fleet-decl --check` knows the new keys, and reports a value of the wrong shape.

---

## 2026-12-17 (hooks, fleet-wait and the nightly check; nothing to do)

Nothing to do. The hooks say the same things in plain words, in at most 600 characters, so a private test
that matches an old message needs its new one. `fleet-wait` also wakes on a seat that passes a context level, and on a new alert.
The nightly check starts from an installed copy at `~/.local/libexec/dotfiles/apply-suites.py`. `fleet-readout`'s weekly form
names provisional decisions and the friction lists. `running-the-fleet` is a new skill. The skill `register-standard` gains
`references/friction.md`, the standard for recording and solving friction.

---

## 2026-12-16 (agents: six named subagents; ACTION where a private layer wires claude-dispatch-hook)

`dot_claude/agents/` deploys six subagent definitions to `~/.claude/agents/`: `finder`, `researcher`,
`builder`, `checker`, `critic` and `cold-reader`. Each names its own model, and the form it reports in
(skill `handing-over-work`). **ACTION:** where the private layer runs `claude-dispatch-hook
require-model`, add the six names to its `--exempt` list, or the hook refuses a dispatch that rightly
leaves the model to the definition. A file of the same name already in `~/.claude/agents/` is
replaced at the apply: `chezmoi diff` shows it first.

---

## 2026-12-16 (fleet-messaging: the page is shorter and four files sit beside it; nothing to do)

Nothing to do. The skill `fleet-messaging` keeps the modes, the routing, how to send, what delivery
means and the authority rule in `SKILL.md`, and moves the rest into `references/` beside it:
`no-messaging.md`, `passing-files.md`, `hub-side.md` and `why.md`. The
page names each file and the condition on which to open it. No rule changed. The section numbers
other files cite are unchanged. A private layer's own half may add files beside it, and the page
still reads that half from `~/.dotlocal/skills/fleet-messaging.md`.

---

## 2026-12-16 (parking-and-handoff: the page is shorter and six files sit beside it; nothing to do)

Nothing to do. The skill `parking-and-handoff` keeps the steps every park needs in `SKILL.md` and moves
the rest into `references/` beside it: `placing-and-pointers.md`, `refresh-stop-and-close.md`,
`handoff-details.md`, `coordinating-seat.md`, `arming-a-resume.md` and `why.md`. The page names each
file and the condition on which to open it. No rule changed. The four headings other files cite are
unchanged. A private layer's own half may add files beside it, and the page still reads that half from
`~/.dotlocal/skills/parking-and-handoff.md`.

---

## 2026-12-16 (fleet-readout: a handoff's "first in flight" reads its Next step; nothing to do)

Nothing to do. For a handoff that has every part of the handoff form (skill `handing-over-work`), the
fleet readout's "first in flight" cell now reads the first item under its "Next step" part, `-` when the
part says `none`. An older handoff reads as before. The part's name is `roles.handoff_next` in
`~/.config/handing-over-work/forms.json`. The closure readout's hint `closure review due` now reads
`ready to close on written proof`: the entry has tasks and none is open, so its proof is next.

---

## 2026-12-16 (handing-over-work: one page for the forms, places and checks; nothing to do)

Nothing to do. The new skill `handing-over-work` holds the five forms that work passes in (order, plan,
report, review, handoff), the four places it is kept, and the rule that each thing is checked once. The
names of the parts are in `~/.config/handing-over-work/forms.json`, which the tools below read.
Two skills change with it. `parking-and-handoff`: a handoff is one page, the state of each piece of work
goes in its tracker entry, the kickoff block is gone, and the park steps now update the tracker entries
before the commit (step 2 updates, step 3 commits, step 4 writes the handoff; `standards/sessions.md`
says the same). `register-standard`: an entry closes on a written `**Proof:**` line, and no fresh
reviewer reads every entry at its close, nor one filed with a document at its filing. A private layer's
own half of either skill may still describe the old way.

---

## 2026-12-16 (claude-dispatch-hook: `--order` refuses a dispatch with no "Done when"; nothing happens until a private layer adds it)

**Nothing happens until a private layer adds `--order`; ACTION where you want it.** In the settings
that wire the hook (the `PreToolUse` entry whose matcher is `Agent|Task|Workflow`), add the flag to
the command: `claude-dispatch-hook require-model --order`, after any `--exempt` list already there.
Without the flag the hook is unchanged, so a machine that does nothing sees no difference. With it,
an `Agent` or `Task` call is also refused when its `prompt` lacks the name in `required.dispatch` of
`~/.config/handing-over-work/forms.json` ("Done when"), in any case and anywhere in the text, as whole
words with any run of white space between them, a line break included: "done\nwhen" counts and "done
whenever" does not. A fork passes. The `--exempt` types do not: that list lifts the model check only, so an exempt type with no
model and no "Done when" is refused for the "Done when" alone. A dispatch with both faults gets one
refusal naming both. The names come only from that file (`HANDING_OVER_WORK_FORMS` overrides its path
for tests); with the file missing or unreadable the new check is skipped and the model check still
runs. A `Workflow` script's own agent prompts and a later message to a running subagent are not
checked. A running session picks up a settings change at once.

---

## 2026-12-16 (register-lint: a register can require a Done when and a Proof; nothing to do)

Nothing to do. A register opts in with one line in its own README, `Done when and proof required from:
YYYY-MM-DD`. From that date `register-lint` refuses an `active` entry with no real "Done when"
section, and a `done` entry closed on or after it whose Resolution has no line starting `**Proof:**`
with text after it. A register without the line is checked exactly as before. The line is nothing but that phrase and one
value, at the start of the line and outside a fenced block; prose that begins with the phrase is ignored,
and a one-word value that is not a date is a finding (`done-when-floor`). A sentinel such as
`ALIGNMENT REQUIRED` stands for an absence, so it fails unless real text comes before it, and so does a
section or a Proof line that holds only `none`, `TBD`, `n/a` or the like. The names
are read from `~/.config/handing-over-work/forms.json` (override: `HANDING_OVER_WORK_FORMS`); a
register that opted in fails with a finding naming that file when it is missing. Everywhere the tool,
and `register list --json`, read "Definition of done", they now read the list's name too. An entry
whose Body has both headings is a finding (`done-when-both`), but only in a register that opted in, from
its date; a heading in a fenced block or outside the Body is not counted. Skill `handing-over-work`
explains the parts.

---

## 2026-12-16 (fleet-canonicals stage refuses a handoff that lacks the form; nothing to do)

Nothing to do, but a session on an adopted machine now has its next handoff refused if it is not in
the form. `fleet-canonicals stage` checks every draft, park or checkpoint, against the handoff form in
`~/.config/handing-over-work/forms.json`. It refuses a draft with no heading (level 2 to 4, any case)
for a part, an empty part ("none" is enough), parts out of order, or more lines than `max_lines`
(trailing blank lines are not counted). The message lists every problem at once and points to the
skill `handing-over-work`. A park (not `--kind checkpoint`) is also refused when its first 15 lines
hold no "What follows this park: (1|2|3)" line that begins the line, or two of them: the parser is the
one `fleet-canonicals follow` uses, so a draft `stage` passes is one `follow` reads. The message gives
the exact opening to write, what (1), (2) and (3) mean, and the `held:` marker for a seat the human is
working with. Nothing is staged and no pointer moves. If the list file is missing or
unusable, `stage` refuses and names the file; the list deploys with the tool.
`HANDING_OVER_WORK_FORMS` names another list. `handoff --set`, `place`, stubs and first-launch
handoffs are unchanged.

---

## 2026-12-16 (writing-standard: twelve lines for writing that other people read; nothing to do)

Nothing to do. The skill `writing-standard` (`dot_claude/skills/writing-standard/SKILL.md`) gains
section 11, for anything a colleague will read: a pull request, a comment, a document, a spec, an
epic, an update. The always-loaded `dot_claude/standards/working-style.md` now sends a session there
before it writes such a text. A running session reads that line at its next start. Nothing checks the
twelve lines yet.

---

## 2026-12-15 (us-spelling-lint: finds a British spelling in a hyphenated or possessive form; nothing to do)

Nothing to do. `us-spelling-lint` (source `private_dot_local/bin/executable_us-spelling-lint`) now
gives `codespell` the word pattern `\w+`, which splits a word at a hyphen or an apostrophe.
`status-colour`, `non-behaviour` and `colour's` were passing, because `codespell` read each as one
unknown word; now each is reported. An underscore still joins a word, so `status_colour` passes as
before. A repository may now meet a finding on a line it adds that names a fixed external name, such
as a tool's option `display-panes-colour`; accept it with `allow:` or a `codespell:ignore` comment.

---

## 2026-12-15 (writing-standard: a quotation is exempt from the Vale limits; nothing to do)

Nothing to do. The deployed `~/.config/writing-standard/vale.ini` (source
`dot_config/writing-standard/vale.ini`) now sets `TokenIgnores`, so Vale no longer reports a rule
inside text in paired double quotation marks, straight or curly: the skill `writing-standard` does
not apply to a quotation. A quotation counts as one word in its sentence. A lone mark, an inch mark
(6") and a quotation that ends in a digit hide nothing. A quotation in single marks is not exempt.
Every rule still reports at level `warning`, so nothing refuses.

---

## 2026-12-15 (fleet-canonicals follow refuses a seat that has not parked yet; nothing to do)

Nothing to do. `fleet-canonicals follow <name>` (source `private_dot_local/bin/executable_fleet-canonicals-queue`,
help in `private_dot_local/bin/executable_fleet-canonicals`) read the handoff a seat's pointer named
even when the seat had not yet staged its new park, so the pointer still named the handoff the seat's
live session had STARTED from, and it queued a refresh on that older sitting's "What follows" line.
It now runs the check `handoff --check` runs first, and refuses with exit 1, placing and queuing
nothing, when the recorded handoff is older than the live session's start (or fails the gate
otherwise); `--dry-run` refuses too. The refusal says the handoff gate refused and then gives the
gate's own reason (a seat with no recorded handoff, or one recorded before its session started),
rather than saying the seat has not parked. It refuses and does not wait: the seat stages its park and the
hub follows again. The skill `parking-and-handoff` (`dot_claude/skills/parking-and-handoff/SKILL.md`)
and the tooling reference say so.

---

## 2026-12-15 (disk-audit no longer opens more of the folders macOS guards; nothing to do)

Nothing to do. On macOS, `disk-audit` (source `private_dot_local/bin/executable_disk-audit`) could
raise privacy prompts when the daily agent ran, because its list of guarded folders left out several
and a `du` of a parent such as `~/Library/Application Support` walked into the guarded ones below it.
The list now also holds `~/Pictures`, `~/Music`, `~/Movies`, `~/.Trash` and, under `~/Library`,
Photos, Mobile Documents, CloudStorage, HomeKit, Calendars, Application Support/AddressBook and
Application Support/MobileSync. Apple documents only some of these; the rest are inferred from its
privacy categories, and `disk-audit --help` says which. A directory with a guarded folder inside it is
sized child by child without that folder and its line says what it excludes; a cache or worktree
inside a guarded folder is not sized, and the report's Notes and the worktree list say so. The same
holds for every other way in: `git` is not run in a repository or worktree inside a guarded folder,
`uv cache size` is not run when uv's cache is inside one, a cache home, repository or record
directory that is a link into one is not opened, listed or stat'ed (a path is judged as written
before it is resolved), and `record` and `history` refuse a record directory inside one. Names are
compared without regard to case on macOS, where the file systems ignore case by default; on Linux
the comparison stays case-sensitive. Records written before this are read as before.

---

## 2026-12-14 (writing-standard: Vale rules and their config; nothing to do)

Nothing to do. The base now deploys a Vale configuration and nine rules for the skill
`writing-standard` to `~/.config/writing-standard/`: `vale.ini` and `styles/Writing/`, which holds
`SentenceLength.yml`, `StepLength.yml`, `ParagraphLength.yml`, `BannedPhrases.yml`, `Etc.yml`,
`VagueWords.yml`, `FillerWords.yml`, `Modal.yml` and the generated `UsSpelling.yml`. They check
the sentence, step and paragraph limits, the three banned-word lists, "should" and "shall", and the
American spelling list that `us-spelling-lint` enforces. Every rule reports at level `warning`, so
none refuses anything. Nothing uses them yet, and Vale's own config search never finds them: a
caller passes `vale --config ~/.config/writing-standard/vale.ini FILE`. Vale itself comes from the
`Brewfile` on a Mac and from the machine's package manager elsewhere. A private layer changes nothing.

## 2026-12-14 (writing-standard: a skill for short, single-reading text; nothing to do)

Nothing to do. The new skill `writing-standard` holds the limits for text a session writes: at
most 25 words in a sentence that describes and 20 in one that instructs, a list of banned vague
words, and the form of a rule, a procedure, a decision record, a status and a message. It deploys
with the other skills at the next apply. No check enforces the limits yet. Leave it out on one
machine with `skipSkills`.

## 2026-12-13 (python39-lint: a tool refusing what Python 3.9 cannot load; nothing to do)

Nothing to do. The check in `tests/test-python39-syntax.sh` (a `match` statement, an `X | Y`
annotation without `from __future__ import annotations`, a top-level `import tomllib`) is now the
deployed tool `python39-lint`, so a repository's own `.githooks/pre-commit` can run it:
`python39-lint --tracked [--exclude GLOB]...` checks every tracked file with a `#!/usr/bin/env
python3` or `#!/usr/bin/python3` shebang, and `python39-lint FILE...` the named ones. Exit 0 clean, 1
findings, 2 an unreadable file or one that does not parse. On a Python 3.12 or later runner it also
refuses an f-string replacement field holding a backslash or the f-string's own quote, which 3.11
and earlier cannot read. The base's test calls the tool and selects the same files as before.

## 2026-12-13 (a new skill: `broken-references`; verification rule 7 becomes a stub)

No action. Rule 7 of `~/.claude/standards/verification.md` (a broken reference has two causes with
opposite repairs: the target was lost, or the subject it described was resolved) moves verbatim into
a new skill, `broken-references`, which loads when a reference fails to resolve or before a bulk
relink pass. The always-on file keeps a five-line stub that states the decision and names the skill,
saving about 2 KB of every session's startup context. `corrections.md`'s pointer to rule 7 still
resolves, to the stub.

## 2026-12-12 (the `uv run --script` tools and suites require Python 3.15; ACTION where uv finds none)

**ACTION, on a machine whose uv cannot find or download a Python 3.15:** install one (where mise
manages Python, `mise install` of a global default naming 3.15). The nine base tools run through
`uv run --script` (`bing-webmaster`, `fleet-slot`, `fleet-wait`, `git-branch-gone`, `land`,
`loop-time`, `prose-lint`, `seam-probe`, `verify-task-io`) and the test suites in `tests/` now
declare `requires-python = ">=3.15"`, raised from 3.11 and 3.12. Where uv finds no 3.15 it downloads
one on the first run, which needs the network; where it may not download, the tool fails to start.
`fleet-slot` runs in the base's commit hook, which only warns when it fails. Tools that start with
`#!/usr/bin/env python3` are unchanged and still load on Python 3.9.

---

## 2026-12-12 (claude-usage-report --minutes and fleet-readout trend/3: per-minute usage rows; nothing to do)

Nothing to do. `claude-usage-report --json --minutes` adds `minute_fields` and `minutes` to the report:
one positional row per minute, model and side (main or subagent) with a message, summing to the days'
`by_model` counts. `fleet-readout trend --json --minutes` prints them as schema `fleet-readout.trend/3`,
each row priced as a day is, for a range of at most 31 days. Without `--minutes` both tools print what
they printed before.

---

## 2026-12-12 (slowSuiteCheck: a machine may turn off the nightly's slow-suite declaration check; ACTION on a slower machine)

**ACTION, on a machine whose suites run much slower than the workstation's:** add
`slowSuiteCheck = false` to the `[data]` of `~/.config/chezmoi/chezmoi.toml`. The nightly audit
fails a suite that took over 60 s uncached and that `tests/coverage.map` does not declare `slow`, and
that list is defined by the workstation's timings. Where the switch is `false`, each such suite is
reported as a line ending `(not held here: slowSuiteCheck = false in <config>)`, and the run does not
fail. Unset, the check holds as before, and the next `chezmoi init` writes `slowSuiteCheck = true`.

---

## 2026-12-12 (git-toolchain-floor: a global hook refusing a Python or Node release below the floor; ACTION to turn it on)

**ACTION, on a machine that wants the floor enforced:** add `toolchainFloor = true` to the `[data]` of
`~/.config/chezmoi/chezmoi.toml`, then apply. Without it nothing changes: the new floor file
`~/.config/fleet/toolchain.toml` is not deployed, and the new pre-commit hook `git-toolchain-floor`
(deployed everywhere, wired in `~/.gitconfig` as `hook.toolchain-floor-pre-commit`) passes every
commit when the file is absent.

Where the file is deployed, the hook refuses a commit that ADDS a declaration below `python_floor`
(3.15) or `node_floor` (26): a `requires-python`, a PEP 723 header, a `.python-version`, an
`engines.node`, a mise `[tools]` pin and the other forms its header lists. It acts only in a
repository the fleet manifest lists and tags `active` (and not `upstream`), and judges added lines
only, so existing declarations do not fail it until their line changes. A fixture path meant to
hold an older release is listed as `exclude: <path>` in `.toolchain-floor` at the repository root.
Before turning it on, `git-toolchain-floor --all` in each active repository lists what the next
edit of those lines would be refused for.

---

## 2026-12-12 (fleet-readout trend: usage by day, week or month; nothing to do)

Nothing to do. `fleet-readout` has a new verb, `trend`, that charts usage over a series of days, weeks or
months from one `claude-usage-report --json` read: a table with the estimated list-price cost split by
token type (fresh input, output, cache read, cache write), text sparklines, and with `--svg FILE` a
three-panel chart. It reads the transcript retention from `~/.claude/settings.json` (`cleanupPeriodDays`)
and the weekly reset's weekday from `$CLAUDE_USAGE_HISTORY`, and falls back to 30 days and Monday when
either is missing. `--json` prints the raw series and `--from-json` renders it again. The other verbs are
unchanged. `claude-usage-report --json` gains a key: each entry of `days` now carries `by_model` (each
model's own `main` and `subagent` totals for that day, adding up to the day's); every existing key is
unchanged.

## 2026-12-12 (a new skill: `browser-support`)

No action. A new skill, `browser-support`, holds the assessment a browser-compatibility decision
carries to the human: who is covered and who is not, as a share of global use and against the
project's browser floor, citing the dataset and its version. It defines browserslist, caniuse-lite
and Baseline's two dates (widely available is 30 months after newly available, never a first-support
date), and gives a Node snippet, run from the project's own install, that reads a feature's coverage,
its first full-support version per browser and the floor browsers lacking it.

## 2026-12-11 (ui-shot ships its Node script as a file; nothing to do)

`ui-shot` wrote its Node capture script from a here-document into a temp file, which once failed
with `cannot create temp file for here document`. The script is now the deployed file
`~/.local/share/ui-shot/capture.cjs`, found relative to the tool's own path; a missing file fails
naming the path. The script's content is unchanged. `ui-shot --help` and skill `visual-review` also
record a report from macOS (Playwright 1.58.2): inside a sandboxed session Chromium dies at launch
with `bootstrap_check_in ... Permission denied (1100)`, a Mach lookup the sandbox refuses and no grant
covers; running the project's own Playwright through a command the machine excludes from the sandbox
worked. Nothing for an adopted machine to do beyond the apply.

## 2026-12-11 (fleet-canonicals dedupe exits 1 when a duplicate stays; nothing to do)

`dedupe` exited 0 even when it closed nothing, which read as a completed dedupe. It now exits 1 when
a duplicate was found and not closed: its row would not delete (`claude rm` failed), the process
outlived the stop, or the duplicate is the session `dedupe` runs inside. Exit 0 means no duplicate
remains (a dry run is still 0); exit 2 is usage. Nothing in the repository read the old status; a
script of your own that ran `dedupe` and ignored a failure will now see it.

---

## 2026-12-11 (fleet-canonicals: prose saying "supersedes" is no longer a Supersedes line; nothing to do)

`place` and `stage` read a handoff's predecessors from a line where "Supersedes" opens the line or a
sentence and a backticked file follows it (``**Parked.** Supersedes `x.md`.``). Before, the word
anywhere in prose ("this supersedes the layout in `AGENTS.md`") made every `.md` name on that line a
predecessor, and the draft was refused as a broken chain. Nothing to do beyond the apply.

---

## 2026-12-11 (fleet-canonicals place: a seat's first park is no longer a BROKEN-CHAIN; nothing to do)

`place` now looks in `$FLEET_STATE/stub-handoffs/` as well as the handoffs-search tree, so a handoff
whose `Supersedes` line names the stub `init` (or `--stub`) wrote places cleanly; before, every new
seat's first park was reported `BROKEN-CHAIN`. A predecessor found in neither is still reported.
`--accept-broken-chain` also takes a file name (repeatable) and then accepts only that predecessor;
bare, it still accepts every gap. Nothing to do beyond the apply.

---

## 2026-12-11 (fleet-wait: --heartbeat-only; nothing to do)

New opt-in `fleet-wait --heartbeat-only`: the wait ends only at its heartbeat, so a fleet event that
does not concern a session no longer costs it a turn. The default (any event wakes it) is unchanged.

---

## 2026-12-11 (fleet-slot: a session may request and release <session>.<builder> holders; nothing to do)

Parallel builders in one session shared one queue entry, the session name, and overwrote each
other. A session may now request and release any `<session>.<suffix>` holder, so each builder names
its own (`fleet-slot request alpha.typo-lint ...`). `request` with no holder is a usage error that
says so; an explicit holder works as before.

---

## 2026-12-11 (fleet-canonicals: ad hoc sessions through the request queue; nothing to do)

`fleet-canonicals request adhoc --dir <dir> --model <tier> --prompt-file <file> --reason <text>`
lets a requester in `request-any` start a background session the fleet record does not declare. The
runner refuses a folder that does not resolve, links and `..` followed, to one strictly under the
fleet root (`FLEET_ROOT`); a missing model or one outside the dispatch hook's tiers and the record's
declared models, Fable always; a prompt over 20,000 characters (it is read at request time and
carried in the request); and a launch past `request-adhoc-max` live ad hoc sessions, a new queue key
that defaults to 3 (`none` for no cap, `0` to refuse every one). The session is named
`adhoc-<requester>-<UTC time>-<4 hex>`, a prefix now reserved, so a canonical named `adhoc-...` is
refused by the queue. The audit line carries the prompt's SHA-256 and length, not its text. `down
<name>` stops one without a handoff gate when the audit records its launch, and `status` lists live
ones on `ADHOC` lines that do not change its exit status. Details: `docs/reference/fleet-sessions.md`,
"An ad hoc session". Nothing to do; a domain that wants no ad hoc sessions sets
`request-adhoc-max = 0` in `~/.config/fleet-canonicals/config`.

---

## 2026-12-11 (git-secret-scan: per-project rule allowances; nothing to do)

Beside a project's fingerprint file, a private layer may now ship
`~/.dotlocal/git-secret-scan/<project>/rule-allowances.json`: entries naming gitleaks rules, the
path globs where they are off and a reason (`docs/reference/private-layer.md`, "Rule allowances").
They apply to the floor scan only; the repository's own `.gitleaks.toml` scan is unchanged. A
malformed or too-wide entry (a missing field, "all" or a wildcard rule, a glob that could match the
whole repository, a value regex) refuses every commit in that project, naming the entry, and each
active allowance is printed on every run. A new deployed helper,
`~/.local/share/git-secret-scan/rule-allowances`, validates them, writes the run's config and
checks that the installed gitleaks scopes an allowance to its rules, refusing if it does not.
Nothing to do beyond the apply; a layer that ships no such file sees no change.

---

## 2026-12-11 (git-secret-scan: a merge is scanned only for what it adds; per-project fingerprint allowances; nothing to do)

A commit that concludes a merge (MERGE_HEAD exists) is now scanned only for lines added against
every parent, HEAD and each MERGE_HEAD entry, so merging a branch no longer re-scans, and refuses
for, findings that branch already carries. A conflict resolution is still scanned. The accepted
cost: content a parent carries that never passed the hook is not re-scanned at the merge. The work
is done by a new deployed file, `~/.local/share/git-secret-scan/merge-filter`, run through
`hook-launcher`; a merge commit is refused if it is missing or cannot decide. An ordinary commit is
scanned as before.

A private layer may now allow single findings per project, by fingerprint, in
`~/.dotlocal/git-secret-scan/<project>/gitleaksignore`, where `<project>` is the main worktree's
path relative to HOME (`docs/reference/private-layer.md`, "Secret-scan allowances"). It adds to the
repository's own `.gitleaksignore`, and each run it applies to names it. `git-secret-scan --help`
now prints its header. Nothing to do beyond the apply; a layer that supplies no file sees no change.

## 2026-12-11 (typo-lint: flat memory on huge commits, whitespace reformats, merges and translation files)

`typo-lint` read one diff of the whole commit into memory (about 500 MB for 1.2 million added lines)
and could be killed on a very large merge. It now streams the diff and feeds codespell in batches
(52 MB on the same commit). A line whose only change is whitespace is no longer an added line, so a
reindent does not surface old typos. Translation catalogs (`*.po`, `*.pot`, and `*.json` under a
`locales`, `locale` or `i18n` directory) are skipped by default, and a merge is checked only for
the lines it adds against every parent (HEAD and each merged parent; a conflict resolution is still
judged). No action needed.

## 2026-12-11 (hook-doctor reads where a disable came from and whether husky's install ran; wt-bootstrap warns; nothing to do)

Nothing to do. Pull and apply as usual.

- `hook-doctor` reports a leak-guard entry switched off with `enabled = false` in an included GLOBAL or
  system git config file as `OFF: disabled by policy in <file>`, instead of `DARK`. It is a deliberate
  machine-wide policy, so it is not counted as DARK and does not fail `check`; the same switch in a
  repository's own config (or a worktree's, or on a command line) is still `DARK`. Each event is judged
  alone. `hook-doctor explain DARK` no longer sends a reader to a repository entry that is not there,
  and `explain OFF` is new.
- `hook-doctor` reports `HUSKY-UNWIRED` for a worktree whose package.json has a `"husky":` key but
  whose git hooks directory is not husky's generated `.husky/_` (or `.husky`) and whose tracked gates
  run-repo-gates is not running: the dependency install, whose `prepare` script wires husky, has not run
  there, and git skips lint and commit-message checks without a word. `check` fails on it as it does on
  `GATES-UNWIRED`; `check --path` prints it and keeps its exit status.
- `wt-bootstrap` prints one stderr line in the same case, after its installs; its exit status is
  unchanged.
- `git-secret-scan`'s two allowances (a `gitleaks:allow` comment, a fingerprint in `.gitleaksignore`),
  the fingerprint form for a staged change and its going stale when the line moves are now in the tool's
  `tooling-reference.md` entry. No new allowance exists.

---

## 2026-12-09 (seam-probe: the subagent arms wait for the subagent; nothing to do)

Claude Code 2.1.340 runs an Agent call in the background, so a case's session finishes before its
subagent has run anything, and the Agent call's result is only a launch notice. `worktree-takeover
enter-path`'s `subagent-path` arm therefore read INCONCLUSIVE on every plant, and it and `enter-name`'s
`subagent` arm read git before the subagent's commit could exist. Both now wait for the subagent's own
command to fill its mark file (`SEAM_PROBE_SUBAGENT_WAIT`, default 120 s) and read git after it;
`subagent-path` reads the refusal from the subagent's transcript. The tool gains `seam-probe evidence
calls SESSION --subagent` (the calls in the session's subagent transcripts; exit 3 when it has none),
`seam-probe wait mark --nonempty`, and keeps 600 characters of a result, not 300. Both arms read
NOT-SEEN-RED again until `seam-probe verify worktree-takeover enter-path` and `... enter-name` run from a
plain terminal.

---

## 2026-12-08 (seam-probe's tests are three suites; ACTION for a machine whose `postApplySkip` names the seam-probe suites: add `seam-probe-takeover`)

`tests/test-seam-probe.py` was over the one-suite budget of 120 s again on the home Mac, which runs
it on 3 workers: 115 s wall on the workstation at 3 workers, against 335 s of summed test time. It
is now three suites, which run in parallel lanes. `test-seam-probe-takeover.py` takes the
enter-name, enter-path and rm-and-sweep cases (151 of the 335 seconds). `test-seam-probe.py` and
`test-seam-probe-lifecycle.py` keep the rest, and what they share stays in `tests/seam_probe_lib.py`.
Every test is kept, with the same ids: the first half's 240 are now 203 and 37, and the lifecycle
suite's 71 are unchanged.

**ACTION**, only for a machine that leaves seam-probe out of its post-apply run: `postApplySkip`
matches suite names exactly, so a list naming the first two now leaves out only those. Run
`chezmoi init` and list all three: `postApplySkip = ["seam-probe", "seam-probe-lifecycle",
"seam-probe-takeover"]` under `[data]`. Until then, that machine's post runs the takeover suite.

---

## 2026-12-08 (seam-probe: `rm-and-sweep` in `worktree-takeover`; nothing to do)

A new case measures what `claude rm` and an agents-view deletion do to a worktree that worktrunk's
plugin made through `EnterWorktree` by name, holding no commit or an uncommitted change. The agents
view arms use a manual step. The cleanup sweep is not measured: Claude Code 2.1.339's docs (worktrees
page, read 2026-12-08) name no command or setting that triggers it and no age basis, so an arm
waits until one is documented. The tool gains `seam-probe evidence listed SESSION` (is the job's row still in
the agents listing) and, for its tests, `SEAM_PROBE_MANUAL_AUTO_RUN`. The case needs its own fixture
trusted once (`seam-probe trust worktree-takeover`) and its worktrunk hook approved, and reads
NOT-SEEN-RED until `seam-probe verify worktree-takeover rm-and-sweep` runs from a plain terminal.
Nothing runs by itself.

---

## 2026-12-08 (seam-probe: `enter-name` and `enter-path` in `worktree-takeover`; nothing to do)

The suite gains two cases that start real sessions under the machine's settings with worktrunk's
plugin on: `enter-name` (`EnterWorktree` by name, `ExitWorktree` keep, a commit by `git -C` from the
repository root; a second worktree made the same way; a subagent with `isolation: "worktree"`) and
`enter-path` (a worktree made outside any session by `wt switch --create`, taken over by
`EnterWorktree` by path, a refusal control, and a subagent's refused `EnterWorktree` by path). Both
read the Bash command each session issued and call an arm INCONCLUSIVE, naming both commands, when it
differs from the prompt's. They source a new helper, `enter-lib.sh`. Their records read NOT-SEEN-RED
until `seam-probe verify worktree-takeover enter-name` and `... enter-path` run from a plain terminal;
each needs its fixture trusted once (`seam-probe trust worktree-takeover`), and `enter-name` its
worktrunk hook approved. Nothing runs by itself.

---

## 2026-12-08 (mise's strict setup, recommended and off: `miseStrict`; nothing to do)

The base now ships the five strict mise settings as a drop-in, `~/.config/mise/conf.d/30-strict.toml`
(source `dot_config/mise/conf.d/30-strict.toml`), that deploys only where the chezmoi data sets
`miseStrict = true` (with `miseActive`): `auto_install` and `not_found_system_fallback`
false, and `paranoid` with `plugins`, `provenance` and `env_files`. Where it is deployed, every apply
runs the new `tests/test-mise-strict.py`, which fails while a later drop-in has set one of them back
or one no longer refuses what it should. Without the key nothing deploys and the suite's machine
checks skip. Before turning it on, install every version the machine's projects pin and approve each
file they load with `_.file`: `docs/reference/private-layer.md`, "mise's strict setup".

---

## 2026-12-08 (`fleet-canonicals init --handoff`: a first launch from a written kickoff; nothing to do)

Nothing to do. A seat whose written kickoff was recorded with `handoff --set` before it ever ran
could start only by `up --force` from a terminal: `init` refused it for having a pointer, and the
launch gate passes a seat with no transcript only on `init`'s first-launch handoff. `init --handoff
<kickoff> <name>` now wraps that kickoff in a first-launch handoff and records it, accepting a
pointer that already names the same file and refusing one that names another. `request init <name>
--handoff <kickoff>` carries it through the queue. The gate's refusal names both, and says `--force`
works only from a terminal (`docs/reference/fleet-sessions.md`).

---

## 2026-12-08 (`image-bump` moves an image built from source; nothing to do)

Nothing to do. A descriptor with a `built` field (the tool's BUILT IMAGES section, `image-bump
--help` in the file) describes an image built from a Containerfile rather than pulled: its
release's version and source SHA-256 as `ARG` defaults, and its base images pinned by index digest.
`check` verifies the release's checksums file against a pinned OpenPGP key, moves those pins (a base
to the newest patch of its pinned minor, or to its branch tag's current digest), runs the
descriptor's build command, and gates the built image by comparing its CycloneDX SBOM, kept beside
the scan records, with the current pin's, both scanned on one trivy database. It refuses at once,
before fetching or writing anything, on a machine without the programs the build needs. Install is
manual, as for a container whose `install` kind is `manual`. Existing descriptors are unaffected.

## 2026-12-08 (macOS LaunchAgents that put mise's shims first decrypt silently without a key; nothing to do)

Nothing to do. Where `miseActive` is set, the five base LaunchAgents whose PATH starts with mise's
shims (nightly-audit, disk-audit, both fleet-canonicals agents and tmux-server) also set
`MISE_SOPS_ROPS` to `true`. An agent gets no SOPS key, and under the base's `sops.rops = false` every
shimmed command it ran printed the external sops's 22-line "Failed to get the data key" block before
going on. mise's built-in decrypter skips the file without a word. A shell or session the agent
starts that has the key sets the variable back to false itself. Each agent reloads at the apply.

---

## 2026-12-08 (a repository's kind for fleet-readout, `readoutKind`; optional, nothing to do)

Nothing to do unless your domain reads the weekly readout (`fleet-readout week`) and wants its
points split. The key is optional, and a machine that never declares it loses nothing. Such a domain
may declare `readoutKind: product` or `readoutKind: tooling` in its manifest on each repository
whose work the weekly readout should split. `fleet-readout week`'s
"what it bought" table gains two columns, feature points and tooling points, both a model like the
points beside them: a `tooling` repository's points are all tooling; a `product` repository's split
between feature and tooling in proportion to its feat+fix and tooling commit counts, with docs and
other commits counted in neither. A manifest repository without the key prints `undeclared` there,
and nothing else changes. `fleet-decl --check` refuses any other value
(`docs/reference/fleet-manifest.md`).

---

## 2026-12-08 (fleet-readout week collects its data; nothing to do)

Nothing to do. `fleet-readout week` now collects its own data and no longer needs `--from-json`. It
takes `--from`, `--to` and `--now` as `usage` does, and `--human` as `closure` does. It reads the usage
read and the usage join (`claude-usage-report --join --detail`), the apply ledger and every manifest
register, and prints the share, what the week bought per project (points by project modeled from the
priced proxy, commits by Conventional Commit type, how many of them are deployed, and the open register
entries waiting on a human), a judged paragraph per project, what drives the usage, and what waits on
the human, with the next full apply (for this machine, and for each other machine whose
`apply-status --json` output is passed with `--apply FILE`; an entry held on an event waits on no one). An open entry counts as waiting on a human only when its next
actor is a human and its last History date falls within the window's local dates (no History never
counts), so months-old entries that merely quote a person stay out. A source that fails, a missing tool included, prints an `unreadable:` line in the parts that
need it and the readout goes on; only a window error stops it. The `projects` and `waits` sections now each require a judged
paragraph. No network, no file written.

---

## 2026-12-08 (claude-usage-report --join stops counting snapshot and stash refs as commits; nothing to do)

Nothing to do. The `commits` column of `claude-usage-report --join` read `git log --all`, which includes
the captures `git-snapshot` keeps under `refs/git-snapshot/` and the stash; those are uncommitted work,
not commits, and made up most of the count in a busy window. Both ref families are now excluded; every
other ref counts as before. The rest of the output is unchanged.

---

## 2026-12-08 (fleet-readout usage collects its data; nothing to do)

Nothing to do. `fleet-readout usage` now collects its own data from `claude-usage-report --read`: the
week's points against an even pace with a projection to the limit, the modeled points per seat, the
cache-read totals and splits, the always-on prefix, subagent tiering and context sizes. The window
defaults to the week's start (from the limit history) through now; `--from`, `--to` and `--now` change
it, and the week is the one `--to` falls in (a `--from` before that week's start exits 2). A failing source prints an `unreadable:` line in each section and the readout goes on. No network,
no file written.

---

## 2026-12-08 (fleet-readout fleet collects its data; register stats gains --json; nothing to do)

Nothing to do. `fleet-readout fleet` now collects its own data: the seats (state, handoff, what
follows, first in flight) and their sessions in the last 24 hours, unmerged branches per repository,
register counts by status, the timing slot, apply state, and the weekly usage window. The branches
section leaves out repositories tagged `external` in the manifest (`--skip-tag` changes that). What needs the
network or another machine is a file the caller passes in (`--alerts`, `--apply`, `--node`); a source
that is missing or unreadable prints an `unreadable:` line in its section and the readout goes on.
`register stats --json` prints the status counts and a total as JSON; its text output is unchanged.
No network, no file written.

---

## 2026-12-08 (fleet-readout closure collects its data; register list and health gain --json; nothing to do)

Nothing to do. `fleet-readout closure` now collects its own data: it reads every repository the fleet
manifest declares that has a `docs/register` and prints the open entries by register (tasks, last
History, size, next actor, hints, and a judged verdict slot). `register list --json` and `register
health --json` print the same facts as JSON; their text output is unchanged. No network, no file written.

---

## 2026-12-07 (fleet-readout: one format for the recurring readouts; nothing to do)

Nothing to do. A new tool, `fleet-readout`, prints a readout (`week`, `usage`, `fleet`, `closure`)
as a skeleton: mechanical values filled, judged values left as `[judge: ...]` slots for the reader
to fill. `fleet-readout lint <file>` checks a filled readout against the data embedded in it. This
first step renders from `--from-json` only; each verb's data collection comes later. Python, stdlib
only; it makes no network call and writes no file.

---

## 2026-12-07 (scratch-expiring's daily notice removed; nothing to do)

Nothing to do. `scratch-expiring notify` and its daily user timer (`scratch-expiring.timer`, 08:30,
Linux) are gone: the owner wants no notice of scratch cleanup. The apply removes the two unit files
and the timer's link (`.chezmoiremove`), and `run_onchange_after_start-user-timers.sh` stops the
timer if the user manager still has it loaded. `scratch-expiring report` is unchanged, and the hub's
park step still reads it. A machine that keeps an old copy of the service gets a usage error from
the tool (exit 2), not a notice.

---

## 2026-12-07 (disk-audit lists what holds the disk, by directory, and a macOS agent records it daily; nothing to do)

`disk-audit report` gains a "Holders" section: the size of each depth-1 entry of `$HOME`, and on macOS
of `~/Library`, largest first (`du -sk -x`, a time limit per entry, a permission error marked
"partly unreadable"). On macOS it lists, and never reads, the privacy-protected folders (`~/Desktop`,
`~/Documents`, `~/Downloads`, `~/Library/Mail`, `~/Library/Messages`, `~/Library/Safari`,
`~/Library/Containers`, `~/Library/Group Containers`), so a background run raises no consent dialog. The holders are in
`record`'s JSON, and `history` names each holder's change, largest growth first, with new and
vanished ones. A new LaunchAgent, `local.dotfiles.disk-audit`, runs `disk-audit record` at 06:20 on
every Mac, loaded by `run_onchange_after_load-disk-audit-agent.sh`, as the Linux user timer does
daily; its log is `~/Library/Logs/disk-audit.log`. Records written before this have no holders, and
`history` says so rather than comparing.

---

## 2026-12-06 (two new commit hooks: file size and typos; ACTION only for a repository that already holds a large file or lets codespell skip paths)

Two configured pre-commit hooks join the global git config: `git-large-files` refuses a staged file
over a repository's size limit (500 KB by default), and `typo-lint` refuses a common misspelling on
a line a commit adds (codespell's default dictionaries). Both apply only where `us-spelling-lint`
does, a repository the fleet manifest lists and does not tag `upstream`, and nowhere on a machine
with no fleet. `typo-lint` needs `codespell` on the PATH and refuses without it, as `us-spelling-lint`
does. `hook-doctor check` now also probes both on pre-commit and reports `SIZE-GATED`, `SIZE-DARK`,
`SIZE-BLOCKED` and `SIZE-OFF`, and the same four for `TYPO-`. An exact rename of a file already
over the limit commits, since history already holds its blob; a rename that also changes it is
judged. Generated lockfiles (`package-lock.json`, `*.lock`, `pnpm-lock.yaml`) are allowed at any
size, so a repository needs no `.large-files` line for its lockfile.

**ACTION**, per repository, when its own commits meet a refusal. A repository that needs a bigger limit
or a path allowed adds `.large-files` at its root (`limit-kb: <n>`, `allow: <glob>`). A repository that
checked spelling with its own tool and keeps paths out of it names them in `skip` of a `.codespellrc`
at its root, and a word its commits legitimately use goes in `ignore-words-list` there. The hooks
reach a machine at its full apply.

---

## 2026-12-06 (a commit that stages an npm lockfile runs lockfile-lint; ACTION for a repository with an npm lockfile: add lockfile-lint as a devDependency)

A new configured hook in `~/.gitconfig`, `hook.lockfile-lint-pre-commit`, runs `git-lockfile-lint`. In
a repository the fleet manifest lists (and does not tag `upstream`), a commit that stages a
`package-lock.json` or `npm-shrinkwrap.json` is checked with lockfile-lint against the STAGED copy:
every `resolved` URL must be HTTPS and on npm or a registry named in the root, package or user
`.npmrc`, every integrity hash sha512, every package name matching its URL. A commit that stages no
lockfile is untouched, and a machine with no fleet manifest is silent.

- **ACTION**, per repository with an npm lockfile: `npm install --save-dev lockfile-lint` in each
  package that holds one. Where lockfile-lint is not installed, the commit is refused with that
  command named, because a gate that passes when its engine is missing is no gate. A package's own
  lockfile-lint configuration governs where it has one. `node` must be on PATH.
- Turn it off with `git config hook.lockfile-lint-pre-commit.enabled false`.
- `hook-doctor check` reports `LOCK-OFF` when the entry is missing and otherwise says it is
  configured; it does not probe the check, since a refusal cannot tell a live check from a
  repository without lockfile-lint installed.

This base adds lockfile-lint to its own `package.json` and lockfile.

---

## 2026-12-06 (commit-msg-lint: every fleet repository's commit subjects must be Conventional; ACTION for each fleet repository's commit messages)

A new global commit-msg hook, `commit-msg-lint`, holds every commit message in a fleet repository to
commitlint's `config-conventional` rules: `type(scope): description`, a type from `build chore ci docs
feat fix perf refactor revert style test`, a description that does not start with a capital letter and
does not end in a full stop, a first line of at most 100 characters, body and footer lines of at most
100. It is the same rule set as commitlint, re-implemented in Python so a repository with no Node
lockfile gets the same verdict as one that runs commitlint. Merge, revert, `fixup!`, `squash!` and
version-only messages pass unchecked, as in commitlint.

**ACTION**, for whoever commits in a fleet repository once this is applied: a subject that is not
Conventional is now refused at commit time. Write `docs(<area>): a description` or `chore(<tool>): a
description`; the scope is free text. A repository that declares its own commitlint configuration
(`commitlint.config.*`, `.commitlintrc*`, or a `commitlint` key in its `package.json`) is skipped here
and keeps running commitlint from its lockfile. The hook needs git 2.54 or later, like every configured
hook, and applies only where `us-spelling-lint` does: a repository the fleet manifest lists and does not
tag `upstream`. Nothing to change in the private overlay.

A repository whose owners keep a commit convention of their own opts out on its manifest entry with
`commitConvention: own` (`docs/reference/fleet-manifest.md`); `fleet-decl --check` refuses any other
value.

---

## 2026-12-06 (seam-probe's tests are two suites; ACTION for a machine whose `postApplySkip` names `seam-probe`: add `seam-probe-lifecycle`)

`tests/test-seam-probe.py` ran over the apply's one-suite budget of 120 s on a loaded machine. It is
now two suites, which run in parallel lanes. `test-seam-probe.py` keeps the declarations, verdicts,
sessions and the worktree and grant cases. `test-seam-probe-lifecycle.py` takes bootstrap-timeout,
`session term`, the session-lifecycle cases, completion-hold and attached-stop. What both use is in
`tests/seam_probe_lib.py`. Every test is kept, with the same ids, 202 and 71 of the 273.

**ACTION**, only for a machine that leaves seam-probe out of its post-apply run: `postApplySkip`
matches suite names exactly, so `["seam-probe"]` now leaves out only the first half. Run
`chezmoi init` and list both: `postApplySkip = ["seam-probe", "seam-probe-lifecycle"]` under
`[data]`. Until then, that machine's post runs the lifecycle half.

## 2026-12-05 (scratch-expiring: scratch files about to age out; new user timers now load at the apply; nothing to do)

Nothing to do. A new tool, `scratch-expiring`, lists the files in the fleet exchange and
`~/.cache/agent-scratch` that the tmpfiles rule (`~/.config/user-tmpfiles.d/claude-scratch.conf`)
deletes within two days, grouped by top-level folder; it reads the areas and their ages from that
rule file, so the two cannot disagree. On Linux a daily user timer (`scratch-expiring.timer`, 08:30)
runs `scratch-expiring notify`, which calls the overlay's alert hook (`~/.config/dotfiles/alert`) with
one line beginning `scratch: ` only when something is due. The coordinating seat reads the report at
its park (skill `parking-and-handoff`). macOS has no such rule and gets no timer.

A new apply script, `run_onchange_after_start-user-timers.sh`, runs `systemctl --user daemon-reload`
and starts each of the base's daily timers that is enabled (`disk-audit`, `machine-snapshot`,
`scratch-expiring`). Before it, a timer first deployed mid-session stayed unloaded until the next
login: `disk-audit.timer`, deployed 2026-11-30, had never run on the workstation. The first apply
carrying this starts it.

## 2026-12-05 (the request queue moves to one folder per requester; ACTION: relaunch the live seats after the apply)

A seat could write any request and name anyone as its requester. Now the requester is the folder the
request was written to, and a seat may write only its own.

- **The queue is `~/.local/state/fleet-requests/<requester>/`** (`$FLEET_REQUESTS`), no longer
  `~/.local/state/fleet-canonicals/requests/`. The audit is `fleet-requests/audit.jsonl`; the first
  runner pass copies `fleet-canonicals/requests-audit.jsonl` there, so the rate limits keep their
  history. `PAUSED` is `fleet-requests/PAUSED`. The old `requests/` directory is read by nothing; its
  files may be deleted once no request in it is still queued.
- **`fleet-canonicals` grants each seat its own folder** in the seat's `--settings` at launch, and
  denies Claude Code's file tools every other requester's folder. No settings layer grants the root.
  The runner refuses a request whose `requester` field is not its folder (check `folder`).
- **ACTION:** a seat launched before the apply has no grant for its folder, so its `request` and
  `follow` fail, saying so, until it is relaunched. After the full apply, relaunch every live seat
  from a terminal (`fleet-canonicals refresh <name>` for each, or `down` and `up`), the hub included.
- **Withdrawals:** a withdrawn request's audit line is written by the runner on its next pass. Inside
  a sandbox the hub can no longer withdraw another requester's request.

## 2026-12-05 (a Mac can run the nightly full run: `nightlyAudit`; nothing to do unless a Mac should)

The nightly run of every suite uncached with the mutant tests now runs on macOS too, behind a new
per-machine switch.

- **`nightlyAudit`** (absent is `false`): where `true`, the LaunchAgent
  `local.dotfiles.nightly-audit` deploys and is loaded (by
  `run_onchange_after_load-nightly-audit-agent.sh`), running `tests/apply-suites.py nightly` at
  05:30. To turn it on: `chezmoi init`, then `nightlyAudit = true` under `[data]`, then apply.
  A Mac that leaves it unset gets nothing new.
- **`audit` no longer refuses off Linux.** It runs the suites and the slow-suite declaration check
  as before and skips `verify-task-io` (inotify, Linux only) with one line; the pass recorded in
  `nightly-audit.last` says so. On Linux nothing changes, and a missing `inotifywait` still fails.
- **An alert names where the run's output is:** the unit's journal on Linux, or
  `~/Library/Logs/dotfiles-nightly-audit.log` on a Mac.

---

## 2026-12-05 (the request queue's human-recent hold: kept, 5 minutes, and never for a seat that parked after the prompt; nothing to do)

One behavior change in `fleet-canonicals`' request queue; nothing to do.

- **The human-recent hold is kept and narrowed.** A `down` or `refresh` of another seat waits while
  that seat's last typed prompt is under **5 minutes** old (was 15), and not at all when the seat's
  handoff pointer was recorded (its `# set-at` stamp) after that prompt: the seat parked on what its
  human last said, so `follow` carrying out the park is no longer held. A missing or unstamped pointer
  leaves the hold in place. A held request is stale after `request-max-age` plus the hold's 5 minutes.
  The help text says both; its pinned digest in the suite moved with it.

---

## 2026-12-05 (every repository refuses a commit or push that adds a leftover conflict marker; nothing to do)

Nothing to do. Pull and apply as usual.

Two new configured hooks in `~/.gitconfig`, `hook.conflict-markers-pre-commit` and
`hook.conflict-markers-pre-push`, run `git-conflict-markers` in every repository. A commit whose
staged change adds a conflict-marker line (`<<<<<<<`, `|||||||`, `=======` or `>>>>>>>` at the start
of a line, git's own `--check` finding) is refused, and so is a push of any commit no remote already
holds that adds one. The push half is the one that matters after a rebase: `git rebase --continue`
commits without running pre-commit, which is how a lone `|||||||` line reached this file on
2026-12-04 and was published. Whitespace findings are ignored. A path meant to hold such a line
gives itself `conflict-marker-size=32` in its `.gitattributes`; a repository can turn either half off
with `git config hook.conflict-markers-pre-commit.enabled false` (or `-pre-push`).

## 2026-12-05 (a Claude Code session on a mise machine runs mise's shims first)

Where `miseActive` is set, the settings merge wires a new SessionStart hook, `claude-mise-path-hook`,
into `~/.claude/settings.json`. It puts mise's shim directory at the head of `PATH` for every Bash
command a session runs, through the file Claude Code names in `CLAUDE_ENV_FILE`. Before, a session
started in the background inherited mise's install directories ahead of the shims, so its `node`,
`npm` and `python3` skipped the directory's pinned version and mise `[env]`; a first-party npm
install from the forge registry answered 401 for want of the token that `[env]` binds. Nothing to
do. A session started before the apply keeps its old `PATH` until it restarts, since the hook runs
at session start. A machine with `miseActive` off gets no hook, and an apply there removes an entry
left from when it was on.

**Shims first can shadow a command a privilege tool approves by exact path.** A privilege-management
tool may approve elevation only for one binary's path (`/usr/bin/keytool` under `sudo`, say); a
runtime mise installs can bring a shim of the same name (a JDK's `keytool`), which now comes first
for a session as it already did for a terminal (`~/.zshenv`), and the elevated command is refused.
Call the system path explicitly (`sudo /usr/bin/keytool ...`), or put the system directory first for
that one command (`PATH=/usr/bin:$PATH keytool ...`). `docs/reference/private-layer.md`, "Shell".

## 2026-12-05 (mise decrypts SOPS through the external `sops`; `sopsSecrets` switches SOPS off; the base Brewfile drops age and sops; ACTION for a machine with no SOPS: set `sopsSecrets = false`; for a Mac that uses SOPS: install age and sops from the domain's Brewfile)

age 1.4.0 makes a post-quantum hybrid key (recipient `age1pq1...`) by default, and mise's built-in
SOPS decrypter cannot read a file encrypted to one, so `tests/test-mise-installed.py`, and with it
the apply, failed wherever age 1.4.0 made the test's key.

- **A new mise drop-in, `~/.config/mise/conf.d/20-sops.toml`**, sets `sops.rops = false`: mise
  decrypts through the external `sops` (3.13.3 reads and writes post-quantum keys), with the key
  found as before (`SOPS_AGE_KEY_FILE`, or `SOPS_AGE_KEY_CMD` on macOS). A later drop-in that sets it
  true fails the suite.
- **`sopsSecrets`**, a new per-machine switch, absent meaning `true`: `false` leaves out that drop-in
  and, on Linux, `sops-key-loader`, its unit and `SOPS_AGE_KEY_FILE`, and the suite skips its SOPS
  checks. **ACTION, on a machine whose secrets come from another store:** add
  `sopsSecrets = false` under `[data]` in `~/.config/chezmoi/chezmoi.toml` (or run `chezmoi init`,
  which writes it as `true`, then edit it) before the apply.
- **The base `Brewfile` no longer installs `age` or `sops`.** **ACTION, on a Mac that uses SOPS:**
  install them from the domain's `Brewfile.role` before the apply, or the suite fails naming them. A
  machine that does not use them may remove them (`brew bundle cleanup` offers to).
- **`hook-launcher`** names a fix for the external `sops`'s missing-key error, for `sops` not
  installed, and for the built-in decrypter refusing a post-quantum key.
- **`~/.zshenv` runs `typeset -U` only under zsh**, so a `#!/bin/sh` script that sources it (a git
  hook reading the private layer's exports) no longer prints `typeset: -U: invalid option`.

## 2026-12-04 (the request queue: a seat's own stop is never held; a killed cancel is still recorded; a seat knows its own row in a sandbox)

Four behavior changes in `fleet-canonicals`, its request queue and `fleet-wait`; nothing to do.

- **The human-recent hold** (provisional) no longer holds a seat's request to stop or refresh
  itself, and a request it does hold is stale only after `request-max-age` plus the hold's 15
  minutes, so a hold ends in a late run instead of a stale refusal.
- **A cancel killed partway** (a `follow` whose caller stopped it after the rename that withdrew its
  request) left the request withdrawn with no `cancelled` result and no audit line. Each runner pass
  now records such a request, writing the audit line only when none exists; a cancel writes its
  audit line before its result.
- **A seat recognizes its own row from inside its sandbox.** `down`, `refresh`, `dedupe` and
  `resume` read `CLAUDE_CODE_SESSION_ID`, which Claude Code exports into a session's shell, before
  `CLAUDE_SESSION_ID`, which it does not set there. Before, a seat running one of them on its own
  name did not see that the row was its own.
- **`fleet-wait --ci`**, when it cannot reach CI (inside a sandbox it usually cannot), names
  `ci-trigger wait <run-id>`, run bare in the background, as the way to watch a run.

## 2026-12-04 (`claude-usage-override set` refuses inside a Claude Code sandbox)

`set` now refuses (exit 1, writing nothing) when it runs inside a Claude Code sandbox, recognized by
`SANDBOX_RUNTIME` in the environment or, on Linux, bubblewrap as pid 1. It was documented as a
terminal act but refused only when the sandbox happened to deny the write, so a session given a
write grant on `~/.local/state` could lift every usage throttle itself. `status` and `clear` are
unchanged and run anywhere. Nothing to do; a session that needs an override asks the person who owns
the subscription.

## 2026-12-04 (the domain decides nothing: six per-machine switches replace every `domain` test; ACTION: `chezmoi init`, then set the switches, before the apply)

Every choice the base made by `domain` is now a switch of its own in the `[data]` of the generated
config, never prompted (the machine-data table in `docs/reference/private-layer.md`), and
`tests/test-repo-hygiene.sh` refuses a template that tests `domain` again. `domain` stays as a
prompted label that nothing reads.

| Switch | Absent means | Was |
| --- | --- | --- |
| `machineSnapshot` | `false`: the 15-second process sampler is not deployed | deployed under any domain but `work`; under `work` only where `machineSnapshot = true` |
| `devTls` | `false`: the one-time mkcert step is not deployed | deployed under any domain but `work` |
| `alacrittyConfig` | `true`: `~/.config/alacritty` deploys | deployed under any domain but `work` |
| `imageBump` | `true`: `image-bump` deploys | deployed under any domain but `work` |
| `trustCheck` | `true`: `overlay-doctor` runs Tier W | skipped under `work` |
| `installFoundation` | `true`: `bootstrap-mac.sh` installs missing Xcode tools and Homebrew | installed only under `personal` |

**ACTION, every machine, after pulling and before applying:** run `chezmoi init` (it keeps every
answer and writes each switch with its default), then edit `~/.config/chezmoi/chezmoi.toml` so the
switches keep what the machine had:

- A machine whose `domain` is not `work`: set `machineSnapshot = true` and `devTls = true`.
- A machine whose `domain` is `work`: set `alacrittyConfig = false`, `imageBump = false`,
  `trustCheck = false` and `installFoundation = false` (and `machineSnapshot = true` only if it was
  already set).

Applying before the edit is safe but not silent. A switch that now defaults off stops managing
files already deployed, and they stay where they are. A switch that now defaults on deploys
Alacritty's config and `image-bump` once, and turning it off afterward leaves both in place until
removed by hand. The mkcert step is a `run_once` script that has already run, so setting `devTls`
on an existing machine does not run it again.

---

## 2026-12-04 (a machine can leave suites out of its post-apply: `postApplySkip`; ACTION: `chezmoi init` once)

**ACTION, every machine: `chezmoi init` once after the apply.** It keeps every answer and writes
`postApplySkip = []`; until then each apply warns that the config file template has changed. A
machine that sets nothing runs post-apply as before.

A machine's generated chezmoi config may list suite names under `[data]`, for example
`postApplySkip = ["seam-probe"]`, and post-apply then leaves those suites out on that machine, says
so in its log (`left out by postApplySkip`), and shares the CPUs among the suites that run. A name
that is not a post-apply suite is said and ignored. Pre-apply, `land` and the nightly run are
unchanged. `chezmoi init` keeps the value, as it keeps `skipSkills`.

---

## 2026-12-04 (`up` says where each seat's start spent its time; nothing to do)

Nothing to do. Pull and apply as usual.

After each seat it starts, `fleet-canonicals up` prints `launched <name> checks <s>, checkout <s>,
claude <s>`: its own checks for that seat, the checkout update before the launch, and Claude Code's
`claude --bg` call. An `up` of several seats that slows with each seat started says, from its own
output, which of the three grew. Measured with eight seats under the test harness, `up`'s checks
stayed flat at about 24 ms a seat as live sessions accumulated.

---

## 2026-12-04 (`up` refuses a seat the request queue is about to start; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-canonicals up` (and `init`, which starts through it) refuses a seat that has an `up`,
`refresh`, `resume` or `init` request queued or claimed by the runner, naming the request and
`fleet-canonicals request cancel <id>`; `refresh` refuses the same before it stops the seat. Before, a person's `up` beside such a request started the seat
twice. A queued `down` does not hold a start, and the runner's own verbs are not refused by the request
they serve.

---

## 2026-12-04 (on a Mac with mise, a private `brew shellenv` no longer puts Homebrew's node ahead of mise's; nothing to do)

Nothing to do. Pull and apply as usual; the next login shell has the new order.

On macOS with `miseActive`, `~/.zprofile` put mise's shim directory first and then sourced
`~/.dotlocal/zprofile`, so an `eval "$(brew shellenv)"` there put `/opt/homebrew/bin` first again,
and with it Homebrew's `node` and `python3` ahead of the versions mise selects. `~/.zprofile` now puts
the shims first once more after the private file. Linux, and a Mac without mise, render as before.

---

## 2026-12-04 (a seat's start updates its checkout; `fleet-repo update --batch`; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-canonicals` runs `fleet-repo update --batch --project <the seat's project>` before every
launch, wake and fork, from the seat's launch directory, and shows its lines prefixed `checkout
<name>`. The update never stops a start: a failure, a timeout (180 s) or a missing `fleet-repo` is
said and the seat starts anyway. `fleet-repo update --batch` lets nothing prompt: ssh runs with
`BatchMode=yes` and `ConnectTimeout=15` (added to any `GIT_SSH_COMMAND`, `GIT_SSH` or
`core.sshCommand` already set), and git's terminal prompt and ssh's askpass are off, so a key that is
not loaded fails the fetch at once rather than waiting on a dialog.

---

## 2026-12-02 (pre-apply refuses a worktree whose chezmoi data differs from the checkout's; remove or update it)

**ACTION, only where it fires.** If an apply is refused with "nested chezmoi data would replace the
checkout's", remove each worktree it names (`wt remove --no-hooks --foreground <branch>` from the
source checkout; the branch is kept) or bring its branch up to date with `main`, then apply again.

chezmoi reads a `.chezmoidata.<format>` file and every file in a `.chezmoidata/` directory in every
directory below the source root, not only at the root, and `.chezmoiignore` does not stop it. A file
read later replaces an earlier one's lists, and a worktree under `.claude/worktrees/` is read after
the root's own data, because `.claude` sorts after `.chezmoidata`. So an apply run while a worktree
sat on an older base rendered that worktree's data instead of the checkout's: its sandbox grants
replaced the checkout's, one row short. Nothing reported it until `test-sandbox-grants.py` happened to
run because its own inputs had changed.

The pre-apply hook (`tests/apply-suites.py pre`) now walks the source tree before anything else and
refuses the apply when a nested data file is not byte-identical to the checkout's file at the same
relative path. A worktree cut from the current `main`, or one whose branch did not touch the data,
changes nothing and passes. The check runs on every apply and is not cached, because a worktree is
untracked and no suite's inputs see it appear.

---

## 2026-12-02 (an apply reloads a changed LaunchAgent itself; on a Mac, read what the apply prints)

Nothing to do on Linux. On a Mac, pull and apply as usual, then read the apply's output.

An apply now reloads each base LaunchAgent whose plist it changed, where before launchd kept the old
definition until someone reloaded it by hand. `run_onchange_after_reload-launchagents.sh` runs
`launchagent-status reload --changed` for the request runner, the session snapshot and the tmux
server, and the machine-snapshot loader goes through the same verb. It carries each plist's hash as
rendered, so a change of data alone (switching `miseActive` on) reloads the agents too.

- **An agent that is not loaded stays unloaded.** Its owner loads it once, now with
  `launchagent-status reload <label>`, which also records the load.
- **The tmux server is reloaded only when it has no sessions**, because a reload ends the server and
  every session in it. Otherwise the apply ends with a `STALE:` line and the command, to run from a
  terminal outside tmux at a convenient time.
- **The first apply after this runs the new script on every Mac**, changed plist or not, since chezmoi
  has not run it before. It reloads the request runner and the snapshot where they are loaded,
  waiting out a pass in progress, and records each load. A Claude Code session the request runner
  started before then keeps the runner's old environment until that session is refreshed.

`launchagent-status` now reports `STALE` for a loaded agent whose plist changed since `reload` loaded
it, and `apply-status` lists it on its `agents` line. launchd keeps no copy of the plist it read, so
an agent loaded any other way has no record, and the report says current or stale is unknown; one
`launchagent-status reload <label>` gives it one. `tests/test-launchagent-reload.py` refuses a base
LaunchAgent that neither loader reloads.

---

## 2026-12-02 (the macOS LaunchAgents keep `/usr/sbin` and `/sbin` on PATH; **ACTION** on a Mac: reload the loaded agents)

**Superseded by the entry above for any Mac that applies it**, including one that applied this entry
first: that apply reloads the request runner and the snapshot itself. Only a tmux server with
sessions open still needs the reload below, with `launchagent-status reload local.dotfiles.tmux-server`
from a terminal outside tmux.

**ACTION, macOS only.** The apply rewrites the three agent plists that set their own PATH
(`local.dotfiles.fleet-canonicals-requests`, `local.dotfiles.fleet-canonicals-snapshot`,
`local.dotfiles.tmux-server`), but nothing reloads them, and launchd keeps running the old
definition until it is reloaded. After the apply, for each of the first two that `launchctl list`
shows as loaded:

```sh
launchctl bootout gui/$(id -u)/local.dotfiles.fleet-canonicals-requests
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist
```

(and the same with `fleet-canonicals-snapshot`). The tmux server, if loaded, is reloaded the same
way with `local.dotfiles.tmux-server`, but its `bootout` ends the server and closes every tmux
session, so save their work first or leave it for a convenient time; until then a new pane still
gets `/usr/sbin` from the login shell's `path_helper`, and only what tmux runs itself lacks it.

Why: a PATH set in a plist replaces launchd's default (`/usr/bin:/bin:/usr/sbin:/sbin`) rather than
extending it, and these three ended at `/usr/bin:/bin`. A Claude Code session the request runner
launches inherits that PATH, and so does every tool it runs; Playwright failed there on a Mac for
want of `/usr/sbin`. A login shell got the directories back from `path_helper`, which hid the gap
from a terminal. `tests/test-mise-path.py` now refuses an agent PATH missing any of the four.

---

## 2026-12-02 (`fleet-repo update` holds a checkout it could change under someone; nothing to do)

Nothing to do. Pull and apply as usual.

`fleet-repo update` no longer moves a checkout or worktree that has uncommitted changes to tracked
files, an operation in progress, an `index.lock`, a detached HEAD, a branch other than the declared
one, or commits of its own. Before, a fast-forward-only merge moved a dirty tree whenever its changes
missed the incoming files. Each held tree gets a line saying why and how far behind it is. A hold is
not a failure, so a diverged tree now exits 0 where it exited 1; the exit is 1 only when something
failed (a fetch, a missing worktree or upstream, a fast-forward git refused). `update --all` runs
every repository `check` examines that is cloned on the machine, and one failure does not stop the
rest.

---

## 2026-12-02 (every suite hashes `DOTFILES_SUITE_SESSION`; one cold pre, nothing to do)

Nothing to do. Pull and apply as usual.

Every suite target now hashes a third variable, `DOTFILES_SUITE_SESSION`, beside `SANDBOX_RUNTIME`
and `RUN_MUTANTS`. A runner that records passes from a session unlike a terminal's (a CI job in a
machine's desktop session) sets it, so its passes, written to the cache every checkout of the
repository shares, never replay in an apply's run, and the reverse. An apply, a commit and a session
leave it unset. Adding an input changes every suite's hash once: the first pre after this apply runs
every suite, as on a fresh machine, and is held to the cold budget.

---

## 2026-12-02 (`verify-task-io` re-traces a read gap; nothing to do)

Nothing to do. Pull and apply as usual.

`verify-task-io` cannot tell which process read a file, so a read by another process during a trace
(a session's shell in the checkout, a dotfiles apply walking the source) was reported as the traced
target's undeclared read. A target with a read gap is now traced a second time; a read gap that does
not recur is reported `UNREPRODUCED` and the run exits 2 (untrusted) instead of 1, unless a confirmed
gap is also found. So the nightly audit and `land check` can now end untrusted where they used to end
with a gap: re-audit the named target alone, on a quiet checkout. A target with a read gap takes
twice as long to audit; a clean one is traced once, as before.

---

## 2026-12-02 (`claude-project-settings apply` warns about an inert grant; nothing to do)

Nothing to do. Pull and apply as usual.

On a machine whose managed settings make the sandbox admin-required (`allowUnsandboxedCommands: false`
or `allowManagedDomainsOnly: true`), Claude Code ignores the sandbox grants in a repository's settings
files. `claude-project-settings apply`, which a private layer's apply runs, now says so on stderr for
each file whose declaration holds an `allowWrite` or `excludedCommands` entry, and names where the
grants belong: the user settings (every seat) or the seat's launch file (one seat). The files are
still written and the exit status is unchanged. Seeing the warning in an apply means the same
grants show as `INERT` in `sandbox-grants check`; moving them is the step `docs/reference/sandbox-grants.md`
describes. A machine without managed settings sees nothing new.

---

## 2026-12-02 (`.claude/worktrees` becomes a btrfs subvolume; nothing to do)

Nothing to do. Pull and apply as usual. A new tool, `worktrees-subvolume`, and a new worktrunk hook.

On btrfs, a standard clone's `.claude/worktrees` is now made a subvolume of its own, so a snapshot
of the directory holding the clone leaves the worktrees out (it holds an empty directory there).
Worktrees are created and removed many times a day, each with its own dependency install, and every
snapshot taken while one was alive kept its space pinned until that snapshot expired. **What that
gives up:** uncommitted work in a worktree is no longer restorable from those snapshots; commit at
every checkpoint.

- **worktrunk's `[pre-switch]`** gains a `worktrees-subvolume` entry: before a new worktree exists, an
  absent or empty `.claude/worktrees` becomes a subvolume. It runs on every switch, does nothing off
  Linux, off btrfs or in a bare container's checkout, and never blocks the switch.
- **`fleet-repo clone` and `update`** do the same for a standard clone, before any declared worktree
  is created; a failure is a NOTE.
- **A `.claude/worktrees` that holds a worktree is left as it is**: a live worktree is never moved.
  It converts the first time it is found empty. `worktrees-subvolume --check <repo>...` shows where
  each repository stands. Claude Code's own worktrees (EnterWorktree, a subagent's) use the same
  directory, so they land in the subvolume once it exists.
- Off btrfs (macOS's APFS among them) nothing changes. It needs `btrfs-progs`; without it the hook
  prints a warning and the worktree is made in a plain directory as before.

## 2026-12-02 (`test-fleet-repo.sh`'s `fleet-decl` stand-in runs Python; nothing to do)

Nothing to do. Pull and apply as usual.

The suite put a `fleet-decl` on `PATH` that ran the tool as `sh <file>`. `fleet-decl` is Python with no
shell launcher, so that stand-in would run its source as shell, where an `import` line starts
ImageMagick's screen grabber (`/usr/bin/import`), which waits for a mouse click. No case reaches it
today (a stand-in that exits 99 left all 178 cases passing), so nothing hung; it now runs `python3`.
No other suite launches a launcher-less Python tool as `sh <file>`.

## 2026-12-02 (`wt-config-gen`'s parse check no longer starts Claude Code; nothing to do)

Nothing to do. Pull and apply as usual.

`wt-config-gen` checks its result with worktrunk's own parser, `wt config show`, before replacing the
live config. The text form of that command also probes the installed shells and runs `claude plugin
list --json`, which starts Claude Code and contacts Anthropic's API and a telemetry intake: 28 process
launches on worktrunk 0.83.0, and two refused connections inside a sandbox. The check now runs `wt
config show --format json`, which parses the same file without either probe: 6 launches. On a
malformed file (a syntax error, two wrong value types) both forms exit 1 with the same message, and
the suite's "a result worktrunk cannot parse is refused" case passes unchanged. A new case records
every `claude` launch through the suite's stub and fails if the tool starts one (seen red with the text
form restored).

## 2026-12-02 (the suites launch the ported Python tools with `python3`; nothing to do)

Nothing to do. Pull and apply as usual.

Eleven tools (`claude-project-settings`, `claude-trust-check`, `context-footprint`, `fleet-repo`,
`git-ai-coauthor`, `git-staged-run`, `kb`, `skill-externals-sync`, `wt-config-gen`, `wt-fetch-base` and
`setup/overlay-doctor`) keep a line-2 shell launcher so `sh <file>` still works, and a test suite that
ran them as `sh <file>` paid two process launches (sh, then python3) where `python3 <file>` pays one.
On a managed Mac each launch costs about 14 ms of CPU. The suites of those tools now run them with
`python3`, including through the shim scripts and helper functions that wrapped `sh`, and exactly one
case per tool still runs it as `sh <file>` and says in a comment that it is the launcher's coverage
(`test-git-staged-run.py` and `test-wt-fetch-base.sh` gained that case; the other suites turned one
existing case back into it). Measured with `launch-count` over the 22 suites that launch them,
the suites' successful execs fell from 15,229 to 14,535 (tool-attributed ones from 6,840 to 6,136; the
`test-kb-*` suites roughly halve their tool launches, `test-claude-project-settings.sh` goes from 282
to 155), every suite passing before and after with the same cases plus the two added. No tool changed.

## 2026-12-02 (`seam-probe --attended`, an early BLOCKED, and more policy sources; nothing to do)

Nothing to do. Pull and apply as usual.

`seam-probe run`, `red` and `verify` take `--attended`, for a person at the terminal who answers a
session's permission prompts with `claude attach <id>`. On a machine whose policy ignores a probe
session's own permission rules, the preflight then warns instead of refusing, each session first read
`blocked` is announced on the terminal, and each wait and the case-script timeout run
`SEAM_PROBE_ATTENDED_FACTOR` (default 3) times longer; the ledger, `summary.txt` and `verified.jsonl`
record it, and the seen-red key is unchanged. Unattended, a `wait mark` now ends with BLOCKED as soon as a
session reads blocked on two reads `SEAM_PROBE_BLOCKED_GRACE` seconds (30) apart, instead of waiting out
its timeout. The preflight also reads the server-managed settings cache (`remote-settings.json`; a 0-byte
placeholder is absent), the macOS configuration profile (best effort, unverified) and, for the `real`
regime, the user's own `settings.json` for `disableBypassPermissionsMode`. Pointing
`SEAM_PROBE_MANAGED_SETTINGS_DIR` at an empty directory is no longer the way for a person to run anyway.

## 2026-12-02 (`fleet-canonicals` finds a listed session's process in the pid records; nothing to do)

Nothing to do. Pull and apply as usual.

Claude Code 2.1.330 and later list each session as `cwd, id, kind, name, sessionId, startedAt, state`: no `pid`.
`fleet-canonicals` still read one, so `down`, `refresh` and `dedupe` passed no pid to the stop (they deleted the row
and left the process running), the guards that keep a verb off the session it runs inside found nothing, `down`
skipped its handoff gate for a listed row, and `resume` could not tell a live session from a stopped one. The
process behind a row is now the live pid record (`~/.claude/sessions/<pid>.json`) with the row's `sessionId`, taken
only while the process is the one the record was written for (its start time matches). The session the tool runs
inside is found by `CLAUDE_SESSION_ID`, or by the pid record of an ancestor process, and its row is left alone
even when the process cannot be seen. A row that still carries a `pid` (older Claude Code) is read as before.

---

## 2026-12-02 (`seam-probe verify`; `nested-grants` reads a placeholder race as INCONCLUSIVE; nothing to do)

Nothing to do. Pull and apply as usual.

`seam-probe verify SUITE CASE` runs a case's red and its run back to back and refuses (exit 3, naming both
versions) when Claude Code or worktrunk changed at any read, which an auto-update between a person's `red` and
`run` did. `red` now prints the verdict a plant turned the case into, `RED (VOID, as the plant expects)`. In
`shared-repo-seats` / `nested-grants`, a cell that fails with `bwrap: Can't open source` or `Can't find source
path` (a protected-path placeholder racing between sessions of one repository) is INCONCLUSIVE with that cause,
not a refusal, and the done mark is issued twice so one race on it is retried. The case script changed, so its
seen-red record reads NOT-SEEN-RED until `seam-probe verify shared-repo-seats nested-grants` runs, from a plain
terminal.

---

## 2026-12-01 (`fleet-canonicals resume` wakes a stopped session in place and never forks by default; nothing to do)

Nothing to do. Pull and apply as usual.

Measured on Claude Code 2.1.325: `claude --bg --resume <full session UUID> "<prompt>"` with no other flag, run
from the session's recorded directory, continues the SAME session id of a stopped background session with its
saved launch options (model, `--settings`, added directories). Any flag passed with it starts a COPY under a new
id that carries only those flags, and so does a resume of a live session. `fleet-canonicals resume <name>` now
does exactly that and nothing else: no `claude attach`, no fork fallback. It refuses a seat whose recorded
directory is unknown or gone, counts the wake done only when the same id is listed with a process again, and
reports a new id instead as a copy (exit non-zero, nothing closed). `--fork` stays as the deliberate copy and now
carries every option `up` passes, the declared `--model` included (the old fork left it out, so a copy ran without
the seat's model); `up` and `--fork` build their arguments in one function. A queued `resume` runs
`fleet-canonicals resume` instead of `claude respawn`, and `request resume --message TEXT` is accepted and reaches
the woken session's prompt, as it does for `refresh`. `FLEET_RESUME_WAIT` (seconds, default 30 for a wake, 40 for a
fork) overrides how long `resume` waits for the session.

---

## 2026-12-01 (`git-ai-coauthor` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`git-ai-coauthor`, the `prepare-commit-msg` hook that adds a Claude co-author trailer to commits made from a
Claude Code session, is now a Python tool (standard library, loads on Python 3.9), and `~/.gitconfig` starts it
directly (`command = "$HOME/.local/bin/git-ai-coauthor"`, no `sh`); an older wiring that runs
`sh git-ai-coauthor` keeps working. The message file it leaves, its exit status and its opt-out
(`ai-coauthor.enabled false`) are the same. It runs on every commit: a call that adds the trailer launched 10
programs (`grep` 4, `git` 2, `tail` 2, `sed`, `sh`) and now launches 4 (`git` 2, the interpreter and its
launcher); a commit outside a session, or one with a trailer already, launches only the interpreter. The git
calls that remain are the opt-out lookup and `git interpret-trailers`, which places the trailer.

---

## 2026-12-01 (the status line records each session's context window; `fleet-canonicals status` uses it; nothing to do)

Nothing to do. Pull and apply as usual. `statusline-command.sh` now writes the context-window size Claude Code
passes it to `$XDG_STATE_HOME/claude-context-window/<session id>` (one small file per session, written only
when the value changes, so a steady render launches no extra process), and `fleet-canonicals status` measures a
seat's context against that recorded value first, then a `[1m]` launch model, then the `context-window` key.
A machine that set `context-window` by hand can keep it: it is now the fallback for a seat whose status line has
not rendered yet. `fleet-canonicals clean` also removes the recorded files of sessions that are gone.

---

## 2026-12-01 (`wt-fetch-base` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`wt-fetch-base`, the pair of worktrunk hooks that start a new worktree from a freshly fetched base, is now a
Python tool (standard library, loads on Python 3.9). Worktrunk's configuration calls it by name, so nothing
there changes; the command line, the messages on stderr, the exit statuses and the opt-in (`fetch-base.enabled`,
`fetch-base.fallback`) are the same, and an older caller that runs `sh wt-fetch-base` keeps working. A creation
(`pre-switch`, then `pre-start` with the base fetched and the branch moved) launched 46 programs and now
launches 27: `pre-switch` went from 17 to 11 and `pre-start` from 29 to 16 (the interpreter's own two
included; git 31 times, down to 17; `date`, `grep`, `sed`, `tail` and the nested `bash` are gone), and a hook on a
machine that is not opted in launches git once, where it was twice. The 29 cases of its suite launched 612
tool processes and now launch 405 (the suite gains four cases). Differences,
at the edges: the short hashes in its messages come from `git log --format=%h`, as `git rev-parse --short` gave
them; a remote's existence is read from the configuration as `git remote` reads it.

---

## 2026-12-01 (`skill-externals-sync` is Python now; nothing to do)

Nothing to do. Pull and apply as usual. Same interface, messages and exit statuses; every machine that applies
has `python3`. The file starts with the same shell launcher line the other ported tools carry, so a caller that
still runs `sh skill-externals-sync` works. It still needs the Go `yq` to read the list, as before. A run that
changes nothing went from 13 process launches to 4; installing one skill, from 24 to 10 (the clone's own `git`
helpers included).

---

## 2026-12-01 (`claude-trust-check` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-trust-check`, which lists the manifest directories whose Claude Code workspace-trust prompt is
unaccepted (it runs once per apply and `fleet-canonicals request` calls it for `--names-only`), is now a
Python tool (standard library, loads on Python 3.9). The command line, output, exit
statuses (0, 1, 2, 3) and the rule that it only reads Claude Code's state are the same; `sh
claude-trust-check` keeps working. It reads the trust state with `json` instead of `jq`, groups roots in
process, and finds a directory's trust root from the `.git` file or directory when that answers (a plain
clone, a worktree, a bare container), asking `git rev-parse` only where it does not (no `.git` at the
path, a link, another owner's directory, a `GIT_DIR`-style variable). One real call went from 65 tool
launches to 11; the 31 cases of its suite went from 589 to 297 (git from 40 to 1). It still starts
`fleet-decl --values` three times, once per key it reads, because that tool takes one key per call. `jq`
is no longer needed by it, and `--help` no longer names it among the causes of exit 2.

---

## 2026-12-01 (`fleet-canonicals request`: a hold while a human prompted, and `--message`; both provisional; nothing to do)

Nothing to do. Pull and apply as usual. Both behaviors are provisional, each one self-contained so the
operator's later answer is a keep or a small revert. Behavior changes:

- The request runner holds a `down` or `refresh` while the target's last typed prompt is under 15 minutes old
  (`HUMAN_RECENT_SECONDS`). The request stays queued with a `waiting` result ("a human prompted '<name>' 5m ago;
  held until the prompt is 15 minutes old") and is checked again each pass. No session field says a human is
  attached, so the prompt's age stands in for one, to be replaced if such a signal appears. A prompt counts when it
  is a main-thread `user` entry that is not meta, not a tool result and not a tagged system entry (cross-session
  message, task notification, command output). Where the transcript cannot be read, nothing is held. A request is
  still refused as stale after `request-max-age` (10 minutes by default), so a hold longer than that ends in a
  refusal rather than a late run.
- `fleet-canonicals request refresh <name> --reason TEXT --message TEXT` carries a message (at most 2000
  characters; longer is refused with exit 2, never cut) into the prompt of the session the runner launches,
  after a line "Message from <requester>:". The message is recorded in the request, its result and its audit line.
  `--message` on any other verb is refused with exit 2, `resume` included: the queue resumes with `claude respawn`,
  which takes no prompt. The help text names both behaviors, and its pinned digest in the suite moved with it.

---

## 2026-12-01 (`memory-doctor` reads a UTC timestamp as UTC on macOS; nothing to do)

Nothing to do. Pull and apply as usual.

On macOS, `memory-doctor usage` read each read-log timestamp's trailing `Z` as local time, as the shell
version's BSD `date -j -f` did, so west of Greenwich every log age came out short by the local offset: a log
exactly 14 days old read as 13, and the observation window's boundary was a day late. A trailing `Z` is now UTC
on every platform. The suite checks the Mac's branch on any machine (the tool loaded with its platform set to
darwin, in a zone west of UTC). It surfaced as a refused pre-apply run on a Mac, where the boundary cases the
port added failed.

---

## 2026-12-01 (`fleet-canonicals request cancel`, and `follow` withdraws its request when interrupted; nothing to do)

Nothing to do. Pull and apply as usual. Behavior changes:

- New verb `fleet-canonicals request cancel <id|name> [--as REQUESTER]` withdraws a request the runner has not
  picked up. A name with several queued requests lists their ids and cancels none. Its own requester may cancel,
  and so may a requester in `request-any`; a request already running or served is refused, naming its state.
  The request moves to `<id>.cancelled.json`, the result file says `cancelled` (by whom, when) and the audit log
  gets a line (a cancel does not count against the rate limits). The runner claims a request by renaming it and
  cancel does the same, so a cancel and a claim can never both succeed; a runner that finds its request withdrawn
  leaves it alone.
- `follow`, on SIGINT or SIGTERM while it waits for the result, withdraws the request it queued ("withdrawn:
  follow was interrupted"), prints one line and exits 128 + the signal. A request the runner had already claimed
  is left to run, and `follow` says so. A `follow` that finds its request cancelled by someone else reports
  `cancelled` and exits 1.
- `dedupe` was reported to exit non-zero when a target has no pid. It does not: an exited session's row has an id
  and no pid, there is nothing to signal, and the row is closed with exit 0 (a test now pins that).

---

## 2026-12-01 (`fleet-canonicals` and `wt-config-gen`: seven deferred defects fixed; nothing to do)

Nothing to do. Pull and apply as usual.

The shell-to-Python ports of these tools kept seven known defects so that the ports changed no behavior; they
are fixed now, each with a test that failed before its fix. Behavior changes:

- `fleet-canonicals-queue` and `fleet-canonicals` no longer read a `fleet-decl` that failed (a timeout, exit
  124, or a missing tool, exit 127) as "not a canonical the fleet record declares" or "no canonicalIdentity
  declared"; `up`, `list`, `refresh`, `init` and a request's declared-here check say
  "fleet-decl failed (exit N)". Exit 1 (not declared) and 2 (unreadable record) read as before.
- `place`, when another process holds the notes repository's `index.lock`, retries the `git add` and `git
  commit` five times, a second apart. If the lock outlasts that it removes the copies it made (a
  re-placement gets its committed bytes back), unstages them, names the lock and exits non-zero, so a later
  `place` places the handoff instead of reporting "placed nothing". `FLEET_PLACE_LOCK_STEP` shortens the pause.
- A command inside a Claude Code sandbox now reads as sandboxed when `SANDBOX_RUNTIME` is set in its
  environment, as well as under Linux bubblewrap (pid 1 named `bwrap`). Verified on Linux only; on macOS it is
  unverified until read on a Mac.
- A listed pid of 0 or 1 is never signaled (`kill 0` reaches the caller's own process group, and 1 is init):
  `down`, `dedupe`, `refresh` and the like print that no signal was sent. A pid record naming 0 or 1 never
  reads as a running session.
- One unparseable file in the usage cache (`${XDG_RUNTIME_DIR:-/tmp}/claude-usage/`) is skipped, where it
  used to make the whole cache read as holding nothing (`wait-for-reset` and `resume-at` then found no reset
  time); the valid files still decide.
- `wait-for-reset` and `resume-at` accept `--at @N` (epoch seconds, a sign and a fraction allowed, a fraction
  taken down to the second below as GNU `date` does) without launching `date`, so it works on a Mac.
- `wt-config-gen --help` no longer ends with a stray `_TMP=` line.

---

## 2026-12-01 (`git-staged-run` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`git-staged-run`, the helper every commit gate runs through, is now a Python tool (standard library,
loads on Python 3.9). The command line, output text, exit statuses and recovery rules are the same:
unstaged edits are set aside for the command and put back whatever its result, a patch that cannot be put
back is kept and named, and the tripwire still refuses a gate that changed the shared config, HEAD, the
current branch's commit or the set of paths in the index. Its two callers, `run-repo-gates` and
`install-test-gate`, now start it directly instead of through `sh`; an older caller that still runs
`sh git-staged-run` keeps working. A call on a clean tree launched 19 programs and now launches 8 (git 5
times, down from 12; `mktemp`, `rm` and `sed` are gone; the 8 count the interpreter's two and the command
itself, `true` in the measurement, which the shell ran as a builtin), and with an unstaged edit it went from
21 to 10. The 21 cases of its suite launched 506 tool processes and now launch 235 (the suite gains four
cases, which the old script passes too). Differences, at the edges: a command that cannot be found is
reported as `git-staged-run: NAME: command not found` (exit 127, as before) where the shell named its
script and a line, and a command that cannot be run says `Permission denied` where the shell said `Is a
directory`; and the lines the tripwire prints for a changed config come from Python's line diff rather
than `diff`, which can order a moved line differently.

---

## 2026-12-01 (`claude-project-settings` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-project-settings` is now a Python tool (standard library, loads on Python 3.9). Its subcommands,
flags, exit statuses, output, environment variables and the files it writes are the same, and the files
are byte for byte what `jq .` printed (checked against jq 1.8.2 only, and the JSON code follows it: key order, `1.0` kept as `1.0`, `1e3`
printed `1E+3`, control characters escaped, mode 0600). `jq` is still required: the tool refuses to run
without it, and it launches `jq`, `mkdir` or `mktemp` only to print their own error text when a merge or a
write fails, or to print a number only `jq` can (an exponent of seven digits or more, `Infinity`, `nan`).
One `check` of a fixture with four settings files launched 59 programs and now launches 6 (the tool's own
start, the interpreter, one `yq` for the whole record, and one `git` per seat directory); an `apply` that
writes four files launched 79 and now launches 6; its suite launched 1,164 tool processes and now launches
282. Differences, all at the edges: a live settings file over about 128 KiB used to fail every `check` and
`apply` with the shell's "Argument list too long" and now merges; bash's own warning for a NUL byte in a
string, which named the old script and its line, is gone; and with `HOME` unset the old script died on
`set -u` with bash's text.

---

## 2026-12-01 (`context-footprint` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`context-footprint` is now a Python tool (standard library, loads on Python 3.9) with the same flags,
exit statuses, lines of output, environment variables (`CONTEXT_BUDGET_TOKENS`, `CONTEXT_BYTES_PER_TOKEN`,
`CONTEXT_FOOTPRINT_HOME`, `_ROOT` and `_STATE`) and state file. Every figure is the same: sizes are bytes
read, token figures and shares truncate toward zero, and `@imports` are followed the way they were. One
call against a fixture with twenty skills and a plugin hook launched 124 programs and now launches 3
(the tool's own start, the interpreter, and the plugin's hook, which is run to measure what it injects);
its suite launched 2,414 tool processes and now launches 132. Differences,
all at the edges: a `CONTEXT_BUDGET_TOKENS`, `CONTEXT_BYTES_PER_TOKEN` or state-file total that is an
arithmetic expression (`2+3`) used to be evaluated by the shell and is now refused like any other
non-integer; the shell's own error lines (its script path and line number, `awk`'s warning for a state file
that is a directory) are replaced by this tool's one-line messages; a plugin cache path containing `&` no
longer changes the hook's measured size; and a relative `CONTEXT_FOOTPRINT_ROOT` no longer loops forever.

---

## 2026-12-01 (`memory-doctor` is a Python tool; nothing to do)

Nothing to do. Pull and apply as usual.

`memory-doctor` now runs as Python (standard library only, loadable on Python 3.9) instead of bash. Its
subcommands, flags, exit statuses, output and the order of what it prints are the same, and it still writes
nothing: every file is read in the process rather than through `grep`, `awk`, `sed`, `sort` and `stat`
children. The only children left are `register list` (once per register) and `fleet-decl` (the canonicals,
then each one's launch directory), and `date -d` for a timestamp that is not one of the four plain shapes.
In the test fixture the suite's tool launches fall from 1,358 to 137, and a `report` over a small fixture store from 1,725 to 15. A script that
ran it as `bash memory-doctor` should run it by path.

---

## 2026-12-01 (`wt-config-gen` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual; the apply re-runs the tool, because its source is hashed into the
regeneration trigger.

`wt-config-gen` is now a Python tool (standard library, loads on Python 3.9) with the same arguments, exit
statuses, environment variables, messages and generated file, byte for byte; a refusal still leaves the old
file, and a write is still a rename. It loads `fleet-decl` in process, so the manifest is parsed by one `yq`
for the whole run, and it starts a process only for worktrunk's own parse of the result. In the test fixture
of three projects one run launched 84 tool processes and now launches 10 (one is the tool, one `yq`, the
rest are `wt` and what `wt` starts); with twenty projects, 342 and 10. One difference: where the shell
version's own utilities (`cp`, `mkdir`, `mktemp`, `sed`) printed a line about a file-system failure, the tool
prints its own line, and an output path that is a directory is now refused (the shell version moved the file
inside it and reported success).

---

## 2026-12-01 (`fleet-canonicals` has no bash body any more; `FLEET_CANONICALS_SH` is gone; nothing to do)

Nothing to do. Pull and apply as usual.

`help` (and `-h`, `--help`, no argument, an empty one) and an unknown word now run in the Python entry point
too, so `~/.local/bin/fleet-canonicals` is the whole tool, apart from the request queue file beside it, which
it still loads as a module. Help prints the same usage on stdout and exits 0; an unknown word prints it on
stderr and exits 2; nothing else about any verb moved. The old script is removed from the source, and the
apply deletes the copy it left on each machine, `~/.local/share/fleet-canonicals/fleet-canonicals.sh` (a
line in `.chezmoiremove`). `FLEET_CANONICALS_SH`, which named another body, and `FLEET_CANONICALS_ARGV0`,
which the entry point set for it, no longer mean anything: a script of your own that set either can drop it.

---

## 2026-12-01 (`fleet-canonicals resume` and `resume-at` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`resume` and `resume-at` now run in the Python entry point instead of the bash body behind it, so no verb
that does work uses the body any more (only `help` and an unknown word still do). Flags, exit statuses,
lines of output and the order of what happens are the same: a live session is never touched, a stopped one
is woken in place with `claude attach`, a fork is made only when there is nothing to wake or `--fork` asks
for it, and a fork closes the rows it came from only after the new session is listed. The launched `claude`
gets the same arguments, working directory and environment as before (the launch fragment, Remote Control,
the seat's settings and temporary root). In the test fixture one `resume --dry-run --fork` launched 39 tool
processes and now launches 4; a wake, 24 and now 8; a fork, 59 and now 11; `resume-at` with a past time (it
then runs `up`), 305 and now 18. One difference: `resume NAME --prompt` with no text after it used to spin
forever, and now takes an empty prompt (the default one is used). Two more are shell artifacts: the `_`
variable that bash sets in the environment of the command it runs is no longer in the `claude attach` a wake
runs, and a non-numeric reset time in the usage cache gets this tool's own message instead of a line from
bash. A `resume-at` already waiting keeps the old code until it exits.

---

## 2026-12-01 (`claude-context-probe` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`claude-context-probe`, with `--fleet`, `--fleet-dir` and `--keep`, is now a Python tool (standard library,
loads on Python 3.9) in the same flags, exit statuses, lines of output and `CLAUDE_CONTEXT_PROBE_*` variables.
One context run against a stub `claude` launched 111 programs and now launches 27: the shell version ran
`grep`, `sed`, `head`, `mkdir`, `tr` and `cat` for every file it planted and every verdict it read, and those
are now done in process. What still launches is `git` (building the three repository shapes it measures) and
`claude` itself. The `--fleet` checks poll and parse the `agents --json` listings in process, so a poll's wait
is a sleep rather than a launch. Differences, all at the edges: the shell's own diagnostic lines for a
`--fleet-dir` it cannot enter, and for a directory named as the managed settings file, are gone; `mktemp`'s
failure message is now the tool's own, quoted with plain quotes; a listed pid of 0 or below is never sent a
signal (the shell's `kill` would have signaled a process group); and a SIGTERM or Ctrl-C during `--fleet` ends
the run at once rather than after the child that was running. A probe already running keeps the old code until
it exits.

---

## 2026-12-01 (`fleet-canonicals` finds a seat's transcripts when its launch directory has `..`; nothing to do)

Nothing to do. Pull and apply as usual.

A seat whose declared launch directory contains `..` or a symbolic link (for example `../.local/share/chezmoi`
under the fleet root) had its transcript directory looked up under the unresolved path, which never exists, so
`up`'s freshness check refused the seat. The Python verbs (`up`, `init`, `refresh`, `down`, the handoff gate) now
name the directory the way the operating system resolves a working directory: `..` collapsed, links followed.
`resume` and `resume-at` still use the bash body and keep the old lookup until their port.

---

## 2026-12-01 (`fleet-canonicals up`, `start`, `init` and `refresh` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`up` (and its spelling `start`), `init` and `refresh` now run in the Python entry point instead of the bash
body behind it, with their launch helpers, and `refresh` and `up` call the Python handoff gate. Flags, exit
statuses, lines of output and the order of the stop and the start are the same. In the test fixture one `up
--dry-run` launched 125 tool processes and now launches 7; one `up`, 154 and now 9; one `refresh`, 165 and now
18. The launched `claude` gets the same arguments, the same working directory, the same environment (the
launch fragment's variables, the seat's settings merged with the temporary root) as before. `resume`,
`resume-at` and the other verbs still use the bash body. Two differences carry over from the gate's port: a
transcript holding a raw NUL byte is now read as text, and the shell's own diagnostic line before the tool's
two lines is gone when the stub handoff cannot be written. A `refresh` already running keeps the old code until
it exits.

---

## 2026-12-01 (`kb` runs in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`kb` is now a Python script (standard library only, loads on Python 3.9) with every subcommand, flag, exit
status, line of output and generated file unchanged: the index, the projections, the hook `install-hooks`
writes and a renamed record come out byte for byte as before, so no KB needs to regenerate anything and no
installed hook needs re-installing. On a 40-record fixture `kb lint` launched 1,455 tool processes and now
launches 2 (the interpreter and the script), `kb index` 1,122 and `kb project` 238; the shell version ran
`awk`, `sed`, `grep`, `tr` and `sort` several times per record. The twelve `kb` suites launched 6,262 tool
processes and now launch 451, most of them the `sh <file>` the suites start the tool with (line 2 of the
file hands that form to Python). Four differences, all at the edges: a failure of the file system (an
unwritable directory, a file that is not a directory) is reported as `kb: <reason>: <path>` where the shell
utility's own line was, with the same exit status; an edge target that begins with `-` is now reported as
dangling (the shell version handed it to `grep` as an option, which hid every target after it); an
arithmetic fault from a `kb.toml` cap written with a leading zero (`08`) or as `0` prints one `kb:` line
where bash printed its own; and a `KB_DATE` holding `|` or a newline, used with a `.templates/` override,
still fails with exit status 1 and still leaves the new record empty, but the message is kb's rather than
`sed`'s. A `kb` already running keeps the old code until it exits.

---

## 2026-12-01 (`seam-probe` on a machine with managed-only permission rules; nothing to do)

Nothing to do. Pull and apply as usual.

On a machine whose managed settings set `allowManagedPermissionRulesOnly: true` or disable bypass mode, a
probe session's own permissions are ignored, so a command the sandbox does not auto-allow waited on a
prompt nobody answered and every arm ended INCONCLUSIVE. `seam-probe run` and `red` of a case that starts
sessions now read the managed settings first (`/etc/claude-code` on Linux, `/Library/Application
Support/ClaudeCode` on macOS) and refuse with the file, the key and what a person can do instead;
`SEAM_PROBE_MANAGED_SETTINGS_DIR` names another directory, and an empty one skips the check. A wait for a mark
that finds a session in state `blocked` reports BLOCKED and the command it has no result for. The
`builtin-worktrees` suite no longer uses a `git -c` commit or a deny rule in `--settings`: its commits are
plain `git commit` (the fixture repository's own config switches signing off) and its `enter-denied` plant
is now `enter-blocked`, a file where the worktree would go. Their case scripts changed, so the seen-red
records of `builtin-worktrees` read NOT-SEEN-RED until `seam-probe red builtin-worktrees enter-exit` and
`... subagent` run again, from a plain terminal. `seam-probe trust` marks a fixture a first run has not yet
built.

---

## 2026-12-01 (`fleet-canonicals down` and its handoff gate run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

`down` (and its spelling `stop`) now runs in the Python entry point instead of the bash body behind it, with
the handoff gate it runs, in the same flags, exit statuses and lines of output. One call of `down --dry-run` on
a seat that parked correctly launched 69 tool processes and now launches 6 (the shell version ran `jq`, `date`,
`ps`, `grep` and `head` once per check, per transcript and per ancestor); the gate reads the transcripts in
process. `refresh`, `up`, `resume` and the other verbs that run the gate still use the bash body's copy until
the launch path moves. Three differences, all at the edges: a transcript holding a raw NUL byte was skipped as
binary by `grep` and is now read as text (the gate refuses where it used to pass); a name given to `down` is no
longer expanded as a file-name pattern; and when the stub handoff cannot be written, the shell's own
diagnostic line that preceded the tool's two lines is gone. A `down` already running keeps the old code until
it exits.

---

## 2026-12-01 (`fleet-canonicals dedupe`, `clean` and `wait-for-reset` run in Python; nothing to do)

Nothing to do. Pull and apply as usual.

The three housekeeping verbs now run in the Python entry point instead of the bash body behind it, with
every flag, exit status and line of output unchanged. `clean` reads the sessions list, the snapshot, the
pid records and the temp roots in its own process (one call of 13 roots: 47 tool launches to 3), `dedupe`
finds its own session by reading `/proc` instead of one `ps` per ancestor (22 to 3), and
`wait-for-reset` reads the usage cache once and sleeps in process (11 to 2). One message differs: a cached
reset value that is not a whole number printed a bash arithmetic error naming the script's line; it now
prints one `fleet-canonicals:` line, and the exit status and stdout are the same. A `wait-for-reset`
already armed keeps the old code until it exits.

---

## 2026-12-01 (`fleet-repo check`: a detached checkout is one finding; nothing to do)

`fleet-repo check` on a standard clone whose checkout is on a detached HEAD printed a second finding
beside `checkout-branch`: `[missing-worktree] ... no worktree at  for`, a row with no path. The shell
version did the same, and the Python port kept it for parity. A detached checkout now adds no row
to the upstream check, so `checkout-branch` is its one finding.

---

## 2026-12-01 (seam-probe: the `builtin-worktrees` suite; nothing to do)

New, to measure Claude Code's own worktree tools where worktrunk and custom hooks are not available,
as on a machine whose managed policy allows no custom hooks: `seam-probe` suite `builtin-worktrees`.
Its cases run with worktrunk's plugin off and every hook off (`disableAllHooks` in each session's
`--settings` file), each in a plain arm and an admin-required one (`allowUnsandboxedCommands: false`):
`enter-exit` (EnterWorktree by name and by path, ExitWorktree `keep` and `remove` after a sandboxed
command) and `subagent` (a subagent's `isolation: "worktree"` commits in a worktree of its own). They
start Claude Code sessions (Haiku, about 6 and 5 minutes), so they run from a plain terminal, never
inside a session: `seam-probe trust builtin-worktrees` once, then `seam-probe red builtin-worktrees
enter-exit` and `seam-probe run builtin-worktrees enter-exit`, and the same for `subagent`. Its
files, all new, are in `~/.local/share/seam-probe/suites/builtin-worktrees/`: `suite.toml`,
`enter-exit.sh`, `subagent.sh`, and `bw-lib.sh`, which both cases source.

---

## 2026-12-01 (`fleet-canonicals handoff`, `stage` and `place` run in Python; nothing to do)

The three handoff verbs, run by every seat at every park and by the placing seat after it, now run in
the Python entry point instead of the bash body behind it. `place` asked `git`, `find`, `grep`, `cmp`
and `basename` about every staged file in several loops: one placement of a 31-file staging directory
made 552 process launches and now makes 9 (the interpreter, and `git` for what changes a repository
or reads its history, now one `git log` and one `git hash-object` per directory instead of two
launches per file). A `stage` went from 14 launches to 2 and a `handoff --set` from 8 to 2. Verbs,
flags, exit codes, output text and its order are unchanged; the bash body keeps its own copies of
these verbs for the handoff gate, which still calls it until `down` and `refresh` move.

One behavior now matches the bash body where the first Python stage did not: a handoffs-search tree
that is itself a symbolic link is not searched through the link (`find` without `-L` does not enter
it), so `status` reports every staged handoff unplaced there, as the body did. A path with a trailing
slash is searched.

---

## 2026-12-01 (`fleet-repo` is Python; nothing to do)

`fleet-repo` (`clone`, `update`, `check`, `link`) started a `fleet-decl` and a `yq` for every key it
read, and `git`, `sed`, `awk`, `grep` and `ls` for facts a file read answers: about 13,800 launches
across its suite (about 9,300 of them the tool's), which on a machine whose security agents inspect
every launch made it the slowest suite in the post-apply run. The suite now makes about 6,000, 1,500
of them the tool's; one `check` went from 127 launches to 4. It is now Python (standard library
only, loads on Python 3.9) and starts a process only for what changes a repository or needs the
network or the working tree (`clone`,
`fetch`, `worktree add`, `merge`, `config` writes, `ls-remote`, `wt` and the two hooks). The manifest
is read through `fleet-decl`, imported in process, with one `yq` launch for the whole run; a
repository's HEAD, refs, upstreams, local config and exclude file are read from the files git keeps
them in. Arguments, exit codes, environment variables, output text and its order are unchanged
(`fleet-repo --help` prints the same text), and `sh fleet-repo` and `bash fleet-repo` still work:
line 2 of the file is a shell command that execs `python3` on it and a Python string to the
interpreter. Run by path, the shebang starts Python directly.

A repository whose refs are stored as reftable, or whose `.git` is a shape the tool does not
recognize, is still asked through `git`, so those keep git's own answer.

---

## 2026-12-01 (`land` runs on macOS and without inotifywait; nothing to do)

`apply-suites.py land`, the landing gate, no longer refuses off Linux or without `inotifywait`:
it runs the suites through Nx's cache and nothing else, and only the nightly input audit traces
file access. A Mac can now `land check` and land. The nightly alert also names each of
`verify-task-io`'s exit statuses; an untrusted measurement (exit 2) no longer reads as if no gap
was found.

## 2026-12-01 (pre-apply runs the fast tier and the critical slow suites; nothing to do)

An apply now waits only on the suites whose failure would stop work at once. Pre-apply runs the fast
tier and the three slow suites `tests/coverage.map` declares `critical` (`apply-suites`,
`fleet-canonicals`, `fleet-canonicals-requests`), cached. The other slow suites (`seam-probe`,
`fleet-repo`, `overlay-doctor`, `claude-context-probe-fleet`, `loop-time`) run in post-apply,
uncached and detached, and no longer refuse an apply: a failure there is a `post-FAIL` in
`apply-status` and an alert after the deploy. Post-apply no longer re-runs the fast tier uncached;
the nightly run (`dotfiles-nightly-audit`, where enabled) runs every suite uncached. On the
workstation a cold pre-apply's longest suite drops from `seam-probe` (about 300 s) to about 110 s.
Nothing to change on a machine.

## 2026-12-01 (`setup/overlay-doctor` is Python; nothing to do)

The compliance audit started thousands of processes per run (5,658 launches against a real overlay:
`tr`, `sed`, `sort`, `grep`, `awk`, `dirname`, a subshell per path), which on a machine whose security
agents inspect every launch was most of its cost; it now starts about 35, most of them the tools it
asks. It is now Python (standard library only, loads on Python 3.9) and
starts a process only for a fact no file read answers: `git`, `zsh`, `claude` and `chezmoi` for their
answers, the tools Tiers G and W ask, and `grep` once for the domain's own leak-marker pattern. The
manifest is read through `fleet-decl`, imported in process, with one `yq` launch for the whole run.
Arguments, exit codes, environment variables and report text are unchanged.

The file keeps working the way every caller runs it: `sh setup/overlay-doctor [--machine |
--triggers]` (the commands in this file, the docs and the private layer's commit hook) and by path
both start the same Python, because line 2 of the file is a shell command that execs `python3` on it
and a Python string to the interpreter. Run by path, it starts Python directly. A private layer's
hook that greps the file for `--triggers) mode=triggers` still finds it.

One report differs from before: where `python3` on PATH is a version-manager shim, the `python3`
line of the machine assessment names the interpreter the shim resolved to, because the tool now
starts through that shim itself.

---

## 2026-12-01 (the commit hook runs the suites of the files the commit changes; `land` still runs every suite; nothing to do)

`python3 tests/apply-suites.py check`, which the pre-commit hook runs, now runs only the fast-tier
suites that `tests/coverage.map` assigns to the staged files, instead of every fast-tier suite:
`nx run-many -t test --projects=<those> --exclude=tag:tier:slow`. A new mode of the Nx plugin,
`node tools/nx/suites.js --suites-for <path>...`, names them from the map's own globs: the suites whose
lines claim a path (a suite file claims itself), the `tree` suites that match it, and every suite for a
`core` path. Both sides of a rename and deletions count. The staged list is read from git's own
environment before the suites' environment is built, so a partial commit (`git commit <path>`) maps what
that commit holds. A commit whose files map to no suite runs nothing and says so; a mapping that fails,
or nothing staged (`check` run by hand), runs the whole fast tier, as before; `check --all` is unchanged.

The trade: a break in another tool's suite that reads the changed file only through the shared core now
shows at `land` rather than at the commit, since `land` runs every suite of both tiers (replayed from
Nx's cache where the commit hook ran it). `pre`, `post`, `nightly` and `land` are unchanged.

Nothing to do on any machine. A repository of your own that copies `tests/apply-suites.py` and
`tools/nx/suites.js` gets the same behavior.

---

## 2026-12-01 (`fleet-canonicals` is a Python entry point; its bash body moved to `~/.local/share/fleet-canonicals/`; nothing to do)

Nothing to do. Pull and apply as usual.

`~/.local/bin/fleet-canonicals` is now Python. It keeps every verb, flag, exit code and line of output,
and runs `status`, `list` and the request queue's verbs (`request`, `follow`, `serve-requests`,
`snapshot`) in its own process. Every other verb `exec`s bash on the old script, which moved to
`~/.local/share/fleet-canonicals/fleet-canonicals.sh` (`FLEET_CANONICALS_SH` names another). A machine
that applies gets both files in the one apply; nothing else names the old path. `status` no longer
launches a `jq` per pid record in `~/.claude/sessions/` for each seat the snapshot reads as dead, and
the snapshot pass reads the host name and the installed Claude Code version instead of launching
`hostname` and `claude --version` where the installed files give the same answer. A
`serve-requests --loop` already running keeps the old code until it is restarted.

---

## 2026-12-01 (the commit hook runs the fast tier of the suites; `land` runs both; nothing to do)

`python3 tests/apply-suites.py check`, which the pre-commit hook runs, now skips the suites that
`tests/coverage.map` declares slow: a new `slow <suite file>...` line form, for a suite that took over
60 s in an uncached run on the workstation (seven today: `seam-probe`, `fleet-repo`, `apply-suites`,
`fleet-canonicals`, `fleet-canonicals-requests`, `overlay-doctor` and `claude-context-probe-fleet`'s
suites), plus `test-loop-time.py`, slow on the Mac. `tools/nx/suites.js` tags each with `tier:slow`, and `check`
runs `nx run-many -t test --exclude=tag:tier:slow`; its pass line says how many slow suites it left to
`land`. A cold commit falls from about 5 minutes to about 1.5 (the other suites' 668 s over Nx's 8 lanes, by
the 2026-12-01 post profile; the first cold commit after this lands measures it). `land`, `pre`, `post` and `nightly` still
run every suite, so a slow suite is judged at each landing and apply, and `setup/publish-check` runs
`check --all` (both tiers, replayed from the cache after `land`). A `slow` line naming no suite, or a
file that is not a suite, fails every Nx command, as any malformed map line does.

`nightly` keeps the list honest: after its uncached run it fails, and alerts, when a suite not declared
slow took over 60 s (naming the suite and its seconds), and prints a line when a declared suite measured
under 60 s. On Linux that line names `test-loop-time.py` every night, which is expected.

Nothing to do on any machine. A repository of your own that copies `tests/apply-suites.py` and
`tools/nx/suites.js` gets the same behavior and may add `slow` lines.

---

## 2026-12-01 (`land` replays from the cache; the uncached run, the mutant tests and the input audit run nightly; nothing to do)

`python3 tests/apply-suites.py land` used to run every suite uncached with the mutant tests, then
audit the affected suites' declared inputs (`verify-task-io`), about 24 minutes. It now runs every
suite through Nx with its cache and without the mutant tests (`nx run-many -t test`), so a tree whose
commit hook already passed replays in seconds. Its refusals, report and exit statuses are unchanged.

What `land` no longer runs moved to `python3 tests/apply-suites.py nightly`, in its fresh clone of
`main`: every suite uncached with `RUN_MUTANTS=1`, then the input audit of every suite. Either step
failing calls `~/.config/dotfiles/alert`; it blocks nothing. So a fault only those would show (an
undeclared input that lets a suite replay a stale pass, a weakened mutant test) now surfaces in the
next nightly alert instead of at the landing. A machine that landed from the base and has not enabled
`dotfiles-nightly-audit.timer` (see the 2026-11-30 entry on `land` auditing only the affected suites)
gets no uncached run or audit at all. Nothing to do on any other machine.

---

## 2026-12-01 (`fleet-canonicals` is executable; its request queue runs on the plain `python3`)

Nothing to do. Pull and apply as usual.

`fleet-canonicals` (still bash) is now mode 755, like its siblings, and nothing runs it as
`bash <path>` any more: its request queue, the test suites and the systemd and LaunchAgent units
all run the path. The queue (`fleet-canonicals-queue`) now starts with `#!/usr/bin/env python3` in
place of `uv run --script`, and `fleet-canonicals` runs it with `python3` for `request`, `follow`,
`serve-requests`, `snapshot`, `clean` and the live-process check behind `status` and `up`. That
drops one `uv` launch from every timer pass. The queue loads on Python 3.9, the `python3` macOS
ships; `python3` is already on the PATH every unit and LaunchAgent sets (`/usr/bin`, with mise's
shims first where the machine has them), so no unit changes. A machine with no `python3` now sees
`request` and `serve-requests` refuse where it used to see them refuse for a missing `uv`.

This is the first stage of porting `fleet-canonicals` to Python; the tool's behavior does not change.

---

## 2026-12-01 (`hook-doctor` is now Python; it launches far fewer processes per check)

Nothing to do. Pull and apply as usual. `~/.local/bin/hook-doctor` keeps its name, verbs, flags,
exit codes and output; only the language changed, from bash to `#!/usr/bin/env python3` (standard
library only, loads on Python 3.9). The `python3` it needs is the one the other Python tools here
already need on the `PATH` a shell hook gets, so the chpwd hook in `~/.zshrc` and worktrunk's
`guard` hook need nothing new.

The point is the cost of `hook-doctor check --path <dir> --quiet`, which runs once a day per
worktree on `cd`. It now reads the global git config, a worktree's paths and HEAD, its configured
hooks and its tracked gate files each in one `git` launch instead of one per question, builds the
planted blob and probe commits itself, and asks `fleet-decl` for `scope`, `leakPolicy` and `leakDisable`
in at most three bulk `--values` calls per run instead of a call per question and worktree. Every probe still runs `git hook run`. The internal `__one` worker verb is gone;
`check` probes worktrees on threads rather than through `xargs`.

---

## 2026-12-01 (the test suites get no git variables outside an allowlist, and a deadline each)

Nothing to do. Pull and apply as usual; the deadline uses `perl`, which every macOS and Linux
machine here already has.

The commit gate used to drop a fixed list of git's per-repository variables before running the
suites; it now drops EVERY `GIT_` variable except those that cannot select a repository (author and
committer name, email and date, `GIT_EDITOR`, `GIT_PAGER`, `GIT_SSH`, `GIT_SSH_COMMAND`,
`GIT_SSH_VARIANT`, `GIT_TERMINAL_PROMPT`, `GIT_CONFIG_NOSYSTEM`). A git variable nobody has listed
yet, or one a caller sets such as `GIT_CONFIG_SYSTEM`, no longer reaches a suite's fixtures, which
had acted on the real repository when `GIT_DIR` leaked in.

Every suite now has a wall-clock deadline of 900 seconds (the slowest suite measured took 250 s
under load). When it passes, the suite's whole process group is killed, so a child the suite left
behind cannot hold Nx's output pipe open, and the suite fails with
`suite <file>: exceeded its deadline of <n>s, killed its process group` (exit 124). Set
`SUITE_DEADLINE_SECONDS` to a positive integer to change it for one run, for example
`SUITE_DEADLINE_SECONDS=1800 python3 tests/apply-suites.py check`. The variable is not part of any
suite's cache key, so changing it does not re-run cached suites.

---

## 2026-12-01 (commit gates fail when a gate changes the repository it is gating)

Nothing to do. Every fleet repository's commit gates get this at the next apply.

`git-staged-run`, which every commit gate runs through (`run-repo-gates` and the gate
`install-test-gate` writes), now compares the repository before and after the gate command: the
shared `.git/config` (its key=value lines, without the `branch.*` keys), this worktree's HEAD, the
commit the current branch points at, and the set of paths the index lists. A gate may read the repository and may not change it, so a
difference fails the commit with exit 1, after the unstaged edits are put back, whatever route the
gate took (an inherited `GIT_DIR`, a fixture's `git` run from the repository root, a hard-coded
path). It was added after a test suite's fixtures acted on the real repository through the hook's
`GIT_DIR`. Index content, other branches' refs, the worktree list and the config's `branch.*`
sections are not compared: a gate that formats a staged file and `git add`s it again passes, and
other sessions move those, or add a tracking section with `git push -u`, mid-commit.

Reading a refusal: stderr says `` `<command>` changed the repository it was gating `` and names each
item that moved (`config`, `HEAD`, `branch ref`, `index paths`), with the changed config lines or the
differing paths. Nothing is repaired for you: undo what it names (for config, edit the lines back),
then fix the gate. If the fingerprint cannot be read, before or after, the gate fails saying so
rather than skipping the check.

## 2026-11-30 (new tool: `launch-count`)

Nothing to do. Pull and apply as usual.

`launch-count` counts the process launches and forks a command causes, split into the tool under test and its harness, on Linux with `strace` (`launch-count -- CMD`, or `launch-count --log FILE` on an existing log). It is how a port of a shell tool to Python records its launch counts before and after.

## 2026-11-30 (`leak-guard` is Python, run through `hook-launcher`; ACTION on every machine: `python3` must be on git's PATH)

**ACTION, on each machine after the apply.** The three configured hooks (`hook.publish-guard-*`)
no longer run the guard through `sh`; they run `~/.local/bin/leak-guard`, whose first line is now
`#!/usr/bin/env python3`, through `hook-launcher`, as `us-spelling-lint` already runs: where mise's
`python3` will not start in a repository, the launcher runs the guard on the machine's own Python
instead of refusing every commit there. A hook runs with the PATH of whatever started git, so check
that `python3` resolves there, not only in an interactive shell:

```sh
env -i HOME="$HOME" PATH=/usr/bin:/bin sh -c 'command -v python3'   # the PATH a GUI git client or launchd job has
hook-doctor check                                                    # GUARDED on every event = the guard still refuses
```

On macOS `/usr/bin/python3` (3.9) is enough: the tool uses the standard library only and loads on
3.9. Where `python3` is not on a hook's PATH the guard cannot start, git reports the hook as failed,
and the commit or push is refused (`env: 'python3': No such file or directory`): it fails closed,
never open.
A domain whose own tests or scripts run the guard as `sh <path>/leak-guard` must drop the `sh`.

Behavior is the same, with far fewer process launches: the staged diff or pushed range is read in
one git call and each gate runs one `grep` over every scanned line, where the shell version forked
about 25 processes per staged file. Measured here with strace: a one-file commit went from 74
execs to 47 (about 32 of those are the four `fleet-decl` calls, unchanged), and a 31-file commit from
794 to 39. `grep -E` is still the matcher, so a domain's pattern files mean exactly what they did.
It is stricter in a few places where the shell version passed silently:
a pattern grep cannot compile, an unreadable commit-message file, a failing `git diff`, an added
line starting with `++`, and a line grep would call binary now refuse or are scanned. A pushed
file's hit line numbers are now the real line in the file.

## 2026-11-30 (`fleet-decl` is Python and starts `yq` once per call)

Nothing to do. Pull and apply as usual; any machine that already runs the base's other Python tools
has the `python3` it needs, and the tool loads on macOS's own 3.9.

`fleet-decl` was a shell script that ran `yq` four to eight times per call, each behind a subshell
or a pipeline: one `canonical` lookup made 9 program launches and about 98 forks, and the
repo-path form repeated that work for every scoped project in the record. On a machine whose
security agents inspect every launch, that process count was the cost (hundreds of milliseconds a
call). It is now Python (standard library only) and starts `yq` once, converts the record to JSON
and answers every form from that. Output, exit codes (0, 1, and 2 for an unusable record) and the
documented forms are unchanged. Two visible differences: a record that uses a YAML merge key lists
the merged keys in `--check` and `--fleet-keys` rather than `<<`, and a usage or malformed-key
error is reported without first reading the record, so when both a bad argument and an unusable
record are present the message names the argument (the exit status is 2 either way).
An unexpected error inside the tool exits 2 (unusable, fail closed) with nothing on stdout, never 1,
which means "declares nothing". Because it is no longer a shell script, `sh fleet-decl` fails; the
base's three callers that ran it that way (`setup/overlay-doctor`, skill `dotfiles-update`'s
command and a test's wrapper) now run it directly. Anything of your own that runs it through `sh`
must do the same.

The commit gate no longer passes git's per-repository variables (`GIT_DIR`, `GIT_INDEX_FILE` and
the rest of what `git rev-parse --local-env-vars` lists) into the suites. A suite that inherited
them ran its fixtures' git commands against the repository being committed to instead of its own
fixture: one could set `core.bare` in the real `.git/config` or rewrite a worktree's index. It
stayed hidden because those suites almost always replay from Nx's cache.

On a machine where mise is active, the suites an apply runs now reach their tools through the
directories mise resolves for the base, once per run, instead of through mise's shims. A shim finds
its version through mise's configuration under HOME, so a Python tool reached through the `python3`
shim failed inside every suite that gives itself its own HOME; each shim was also one more launch
per call. If `mise env --json` cannot resolve them, the apply refuses and says so.

## 2026-11-30 (the apply's suites share one CPU budget with Nx; three load-sensitive tests fixed)

Nothing to do. Pull and apply as usual; on a machine whose last apply refused under load, this is
the change that lets it pass.

The apply runs NX_PARALLEL suites at once (the CPU count, at most 8), and three of them
(`test-seam-probe.py`, `test-fleet-canonicals.py`, `test-fleet-canonicals-requests.py`) each
started up to 8 pytest-xdist workers of their own. On the work Mac's 14 CPUs that was about 30 test
processes, at load 112 to 200, and tests that wait on a clock failed the apply. `apply-suites.py`
now sets `DOTFILES_SUITE_WORKERS` to twice one slot's share of the CPUs (2 × cpus / NX_PARALLEL,
rounded up, 2 to 8): 4 at 14 or 16 CPUs. A value the caller sets wins. A suite run by hand,
outside the apply, still takes up to 8.

Three tests no longer fail on a loaded machine. `follow`'s test runner thread gave up silently
after 500 polls (about 10 s) when queueing ran slow; it now waits on a deadline and says so on
stderr when it gives up. The line-15 `follow` test used a 0.2 s window for an answer and now uses
`follow`'s own. `nested-grants`' four plants ran in one 300 s call and now run as four tests.

## 2026-11-30 (`land` audits only the affected suites; the full input audit runs nightly; ACTION on the landing machine)

`land check` in the base used to audit every cached suite's declared inputs (`verify-task-io`, about
20 minutes) after running the suites. It now audits only the suites the change affects: those Nx's
`affected` names against `main`, and those whose `tests/coverage.map` lines changed; every suite when
`tools/nx/suites.js`, `nx.json` or the package files changed. The full audit moved to
`python3 tests/apply-suites.py nightly`, which clones `main` into `~/.cache/dotfiles/nightly-audit`,
audits every suite there, blocks nothing, and calls `~/.config/dotfiles/alert` on a gap or when it
could not run. An undeclared read in an unaffected suite now surfaces within a day instead of at the
landing. A new user unit pair, `dotfiles-nightly-audit.service` and `.timer` (Linux), runs it at 03:30.
The plugin gained `node tools/nx/suites.js --inputs ROOT [MAP]`, which `land` uses to compare maps.

**ACTION, on the Linux machine the base is landed from, after the apply.** The base enables the timer
nowhere, since the audit is heavy. **HUMAN** (`systemctl --user` does not work inside a sandboxed
session), once:

```sh
systemctl --user daemon-reload && systemctl --user enable --now dotfiles-nightly-audit.timer
```

Then `systemctl --user list-timers dotfiles-nightly-audit.timer` shows the next run. To run one now
and read it: `systemctl --user start dotfiles-nightly-audit.service`, then
`cat ~/.local/state/dotfiles/nightly-audit.last`. Every other machine: nothing to do.

## 2026-11-30 (the base declares its own tools' sandbox grants; `sandbox-grants check`; ACTION)

The base now grants what its own tools need inside a sandboxed session, so a machine no longer
depends on its private layer to make them work. `.chezmoidata/sandbox-grants.toml` holds one row per
tool and grant, with its reason and whether a session runs the tool (`inSession`); the settings
merge, now `dot_claude/modify_settings.json.tmpl`, writes every in-session row into
`~/.claude/settings.json`; a new apply step, `run_after_create-sandbox-grant-dirs.sh.tmpl`, creates
each granted directory (on Linux a grant for a missing path does nothing); and `~/.local/share/dotfiles/sandbox-grants.json` is a copy for the new
tool `sandbox-grants`. Beyond the interim block of the entry below, it adds `~/.local/state/git-snapshot`,
`loop-time`, `seam-probe` and `context-footprint`, and `~/.claude-probe-sandbox`.
`docs/reference/sandbox-grants.md` explains the layers and where each kind of grant goes, and the new
skill `sandbox-grants` is what a session follows when it meets a sandbox refusal or sets grants up:
which grant, where it belongs, how to add it, and `sandbox-grants check` to verify its own work.

**Changed behavior:** for `sandbox.filesystem.allowWrite`, `sandbox.excludedCommands` and
`sandbox.network.allowedDomains`, the fragment's array is now JOINED after the base's (an entry both
declare kept once) instead of replacing everything, and the join still replaces the live array. So a
grant added by hand to the live file is reverted on every machine now, not only where the fragment
declared that array: declare it in the fragment, or in a seat's launch file.

**Written for an agent on the machine to carry out**, after it has loaded skill `sandbox-grants`
(deployed by this apply; before the apply, read it from the pulled source,
`dot_claude/skills/sandbox-grants/SKILL.md`). **HUMAN** marks the only steps that need the person:
a yes to a grant change, and the apply where the domain leaves applying to them. These replace
steps 3 and 4 of the entry below; its other steps stand.

1. **HUMAN, where the domain says so: apply both instances.** A running session picks up the new
   settings without a restart.
2. **Run `sandbox-grants check` and read every line.** `MISSING` or `NO DIR`: the apply has not run
   since this pull; stop and get it applied. The `note:` line says whether the sandbox is
   admin-required.
3. **Drop the base's grants from the private layer's fragment** (ACTION in the private layer). In
   the fragment's SOURCE (`~/.dotlocal/claude/settings-declared` as the private instance keeps it),
   delete each grant that `sandbox-grants list` prints, which the base now declares: the interim
   block step 3 of the entry below added (`~/.cache`, `~/.npm`, `~/.nx`,
   `~/.local/state/fleet-canonicals`, `~/.local/state/fleet-exchange`, `git worktree remove *`,
   `wt remove --no-hooks --foreground *`), and `~/.local/state/worktree-hook`, which no tool writes
   any longer. Keep every grant the domain's own tools need. **HUMAN: a yes** to the diff, shown in
   full (it changes what every session may do), then the apply (step 1's rule).
4. **For each `INERT` line, move the grant** (ACTION in the private layer): skill `sandbox-grants`
   §3 says where (the fragment for every seat, the seat's launch file for one). Show the moves
   together; **HUMAN: a yes**, then the apply.
5. **Verify:** `sandbox-grants check` exits 0, and a command that was refused before now runs, for
   example `touch ~/.local/state/fleet-canonicals/.probe && rm ~/.local/state/fleet-canonicals/.probe`
   in a session. Report both.

## 2026-11-30 (sandbox grants on a machine with a managed policy; every seat on one Claude Code build; ACTION)

For a machine whose Claude Code sandbox is on, above all one with managed settings. Do these after
the catch-up entry below (or after the apply that brings this one), in order:

1. **Refresh every seat onto the installed Claude Code** (`fleet-canonicals refresh <name>`, each at
   its next natural break), now and after every Claude Code upgrade. A long-running seat keeps the
   build it started on, and builds differ in their sandbox: 2.1.323 makes `git worktree add`, `move`
   and `remove` fail read-only and ignores a write grant reached through a symlink; 2.1.326 stops
   sandboxed writes to some home folders unless user or managed settings grant them. Seats on
   different builds then apply different rules, so one seat's command succeeds where another's is
   refused. `fleet-canonicals status` now prints each live seat's build, `claude 2.1.332`, and flags
   `VERSION-DIFFERS (installed X: refresh it)` when it is not the build `claude --version` reports
   (advisory: the exit code is unchanged). Done when no line says `VERSION-DIFFERS`.
2. **Find out whether the sandbox is admin-required:** `/status` in a session names the managed
   settings source; the sandbox is admin-required when managed settings set
   `sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`.
   Then Claude Code ignores every write, command and host grant in a repository's
   `.claude/settings.json` and `.claude/settings.local.json`, so a grant there does nothing (its
   sandboxing page, "Repository settings under an admin-required sandbox"; v2.1.285 and later).
   Grants come only from managed settings, `--settings` and the user's `~/.claude/settings.json`.
3. **Grant the base's tools in the user settings** (ACTION in the private layer): add the `sandbox`
   block of `overlay-skeleton/dot_dotlocal/claude/executable_settings-declared.example` to this
   layer's `~/.dotlocal/claude/settings-declared`, keeping any grants it already declares (declared
   arrays replace the live ones), then apply. It grants `fleet-canonicals`' and the worktree hook's
   state directories, Nx's shared cache and the package caches, and runs the two worktree removals
   outside the sandbox. Until the base declares these itself, a machine without them sees its seats
   refused writes to `~/.local/state/fleet-canonicals` and the rest.
4. **Move each seat's own grants to its launch file** (ACTION in the private layer): a grant in a
   `claudeDirSettings` or `claudeLocalSettings` file is inert under an admin-required sandbox, so
   it goes in the seat's `canonicalLaunchSettings` file instead, which `fleet-canonicals` passes with
   `--settings` (`docs/reference/fleet-sessions.md`). A grant every seat needs goes in step 3's block.
5. **The context window**, where the plan's models run with 1M: `context-window = 1000000` in this
   layer's `~/.config/fleet-canonicals/config` (a new example,
   `overlay-skeleton/dot_config/fleet-canonicals/config.example`), so `status` reads context against
   the right window.
6. **On a Mac, every pane must print `Aqua`** for `launchctl managername`, or `fleet-canonicals`
   refuses to launch there: the corrected tmux step in the catch-up entry below, step 7.

New, to measure step 4's rule on a machine rather than take it from the documentation: `seam-probe`
suite `shared-repo-seats`, case `nested-grants`. Three seats share one fixture repository (one at its
root, two in subdirectories); it reads which seat each layer's write grant reaches, in a plain arm and
in an admin-required one. It starts Claude Code sessions (Haiku, about 8 minutes), so it runs from a
plain terminal, never inside a session: `seam-probe red shared-repo-seats nested-grants`, then
`seam-probe run shared-repo-seats nested-grants`. The first run asks for the fixture's trust once and
prints the line to run for it.

## 2026-11-30 (the apply and `lint-tasknames` load on Python 3.9 again)

Nothing to do. Since 2026-11-17 the base pins its Node in `mise.toml`, and `tests/apply-suites.py`
read that file with `tomllib`, which arrived in Python 3.11. Under macOS's own `python3` (3.9, from
the command-line tools) every apply was refused, naming Python 3.11, on any Mac where that `python3`
comes first on PATH. The apply now reads the pin without `tomllib` there, the way `bootstrap-mac.sh`
reads it: `node = "<version>"` under `[tools]` (single quotes, a quoted key and a trailing comment
allowed), or `tools.node = "<version>"` before any header. Any other form of that key, and a
`[tools.node]` table, are still refused under 3.9, naming Python 3.11; Python 3.11 and later read
every form as before. Separately, `lint-tasknames` imported `tomllib` at load (since 2026-11-15), so
under 3.9 it failed before reading anything, and so did its suite, which refused the apply too. It
now imports `tomllib` only where it reads an allowance file or a mise config, and such a run under
3.9 is a READER ERROR (exit 2) naming the fix. `tests/test-python39-syntax.sh` now refuses an
`import tomllib` at a module's top level, so a third case fails at commit, and it now runs under 3.9
itself: it named `ast.Match`, which 3.9 lacks, so under 3.9 it crashed and refused the apply too.
Every suite that runs on the `python3` on PATH (the uv suites bring their own) passed with a real
Python 3.9 first on PATH when this landed.

## 2026-11-30 (catching up from 2026-11-13 in one pass: every ACTION, in order, for a Mac without mise)

A machine whose base is from 2026-11-13 (or earlier in that week) and whose generated config does
not set `miseActive` has the entries below, down to 2026-11-14, to act on. This is that set in the
order to do it; each step names the entry that explains it. Skill `dotfiles-update` has the general
walk, which this follows. Where a step depends on the private layer, it says so; a layer with no
such piece skips it.

1. **Note where you are and pull.** `git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short`,
   then `chezmoi git -- pull --ff-only` and the private layer's pull. Read skill `dotfiles-update`
   from `~/.local/share/chezmoi/dot_claude/skills/dotfiles-update/SKILL.md`, not the deployed copy.
2. **Optionally, fetch what the apply will fetch, before anything changes**, so a package mirror
   that lacks something fails here rather than inside the apply. From `~/.local/share/chezmoi`:
   `fnm exec --using=26.13.0 npm ci --engine-strict --no-audit --no-fund` (Nx moved from 24.0.5 to
   24.0.6; the Node pin is unchanged at 26.13.0, now read from `mise.toml`), then
   `python3 tests/seed-uv-cache.py` (one new uv pin, `pyyaml==6.0.3`, for `prose-lint`). The apply
   runs both itself.
3. **In the private layer, before applying:**
   - The Brewfile no longer declares fnm or direnv (2026-11-19, ACTION). While `miseActive` is
     unset, declare `fnm` in the layer (and `direnv` if its shells use `.envrc`), or keep both
     installed. Without fnm and without a Node 26 on PATH the apply is refused with
     `no fnm and no node on PATH`, and a new shell reports a missing hook command.
   - A layer that installs its own `install-test-gate` gate: edit its installer so it re-runs
     (2026-11-19, ACTION).
   - A layer that ships its own usage throttles: have each consult `claude-usage-override status`
     (2026-11-16, ACTION).
   - A script or skill that passes `fleet-wait --heartbeat` above 55 minutes: pass 50m or less
     (2026-11-17).
   - Optionally, a context cap in `~/.dotlocal/claude/context-cap-percent` (2026-11-17).
   - Leave `miseActive` and `claudeWorktrees` unset. Switching a machine to mise is its own step,
     with its own entries (2026-11-17: `miseActive`, `mise-fleet-trust`'s trigger), and
     `claudeWorktrees` waits for the domain's checks of the new location (2026-11-18).
4. **`chezmoi init` once** (2026-11-17, "`miseActive`", ACTION). It keeps every answer and writes
   `miseActive = false`; until then each apply warns that the config file template has changed.
5. **Homebrew** (2026-11-17, "tuicr from homebrew-core", ACTION). On a Mac whose tuicr came from
   the author's tap: `brew uninstall agavra/tap/tuicr`, then `brew untap agavra/tap`. Then
   `brew bundle --file ~/.local/share/chezmoi/Brewfile`, which installs tuicr from homebrew-core and
   the two new formulae, `mise` and `sops` (neither is used until `miseActive` is set, and neither is
   REQUIRED).
6. **Apply both instances**, `chezmoi apply` then `chezmoi-overlay apply`. Every suite runs first,
   and a failing suite refuses the apply on every OS; the refused run's report is kept at
   `~/.local/state/dotfiles/pre-apply-<time>.log` (2026-11-15, "The apply leaves a ledger").
   The apply runs under macOS's own Python 3.9 again (the entry above).
7. **After the apply, from a terminal at the Mac:**
   - Where the session fleet runs and `fleet-canonicals status` prints `no session snapshot`:
     `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist`
     (2026-11-17, ACTION).
   - Once per Mac, after saving the work in any open tmux session (this ends the running server):
     `tmux kill-server; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`
     (2026-11-15, ACTION). What matters is the session the tmux SERVER was started in, not the
     terminal a pane is attached from: a server started outside the Aqua session (over SSH, or by a
     background job or agent) runs every pane in the Background session, even when attached from a
     terminal at the Mac, and `fleet-canonicals` refuses a launch there. Check with
     `launchctl managername` in a pane: it must print `Aqua`. Where a managed profile refuses the
     bootstrap, leave the agent unloaded and instead, at the Mac: `tmux kill-server`, then start
     `tmux` from a fresh terminal window (Ghostty, Terminal), whose panes print `Aqua`. (Corrected
     2026-11-30: this step said only a server first started over SSH is affected; a work Mac's
     Ghostty-attached panes printed `Background`.)
   - `fleet-decl --check`: for each `[miseTrust-missing]`, declare `miseTrust: true` or
     `miseTrust: false` on that entry in the layer's manifest (2026-11-17, ACTION).
   - `fleet-repo check`: for each `worktrunk-default` finding, `fleet-repo clone <project>`
     (2026-11-28).
   - A repository that adds inline mise tasks gives each a pipefail `shell` line (2026-11-17,
     `lint-tasknames`).
8. **Confirm.** Each command below exits non-zero on the problem it names, and each was seen to do
   so against a planted defect when this entry was written; `launchagent-status` is macOS-only and
   was not.
   - `apply-status wait --since <the time the apply began, with a zone> --timeout 1m`: 0 when both
     instances deployed, 1 when one was refused. Then `apply-status` for the post-apply line:
     `post-pass`, or `post-FAIL` naming the failing suites and the log.
   - `sh ~/.local/share/chezmoi/setup/overlay-doctor`: 1 when the private layer lacks a required
     piece or holds a placeholder. `--machine` adds the advisory machine assessment (git version and
     whether configured hooks fire, the `python3` first on PATH, the tools, Claude Code's managed
     setting keys), which never changes the exit status.
   - `hook-doctor check`: 1 when a worktree's leak guard is dark (a planted marker not refused).
   - `launchagent-status --problems`: 1 when a deployed LaunchAgent is not loaded.
   - `fleet-decl --check`: 1 on a finding in the manifest, 2 when it cannot be read.
   - Reports, with no pass or fail of their own: `claude-context-probe` from an ordinary terminal
     (what Claude Code loads there), and `context-footprint` (the always-on context's size).

New tools with nothing to configure, for reference: `apply-status`, `launchagent-status`,
`claude-usage-override`, `hook-launcher`, `prose-lint`, `disk-audit` (its timer is Linux only),
`register-lint --citations`, `loop-time run-group` and `curve`, and skills `hermetic-gates`,
`seam-review`, `test-independence` and `visual-baselines`. `mise-fleet-trust` and `sops-key-loader`
deploy only where `miseActive` is set.

## 2026-11-29 (disk-audit: a read-only report of where the disk is going)

Nothing to do. A new tool, `disk-audit`, reports each btrfs filesystem's use and profiles, the
subvolume layout, each snapper config's snapshots (flagging any whose cleanup label is blank and so
never expires), the well-known caches and whether a snapshot holds each, and every linked worktree of
the fleet manifest's repositories with its size and merge state; it ends with the `sudo` commands for
what needs root, and runs no delete and no `sudo` itself. On Linux a systemd user timer
(`disk-audit.timer`, daily, idle CPU and I/O priority) runs `disk-audit record`, which keeps a JSON
record per day under `$XDG_STATE_HOME/disk-audit` (400 days); `disk-audit history` compares two of
them. The timer is enabled by the symlink the apply creates in `timers.target.wants` (corrected 2026-12-05: that link loads it only at the next login; see that day's `scratch-expiring` entry); a machine
without btrfs or snapper gets the caches and worktrees sections only. macOS has no timer yet.

## 2026-11-28 (fleet-repo: worktrunk's default branch follows a declared `branch:`)

Nothing to do for a new clone; an existing standard clone needs one command. When a standard
entry's `branch:` is not the remote's default branch (say `develop` where the remote's is `main`,
with no local `main`), worktrunk still guessed the remote's default, so `wt remove` failed its
branch step (`git rev-parse --verify main failed`) and `wt switch main` refused. `fleet-repo clone`
now runs `wt config state default-branch set <branch>` in such a clone (it writes
`worktrunk.default-branch` into the clone's git config), and does nothing when `branch:` is absent
or is the remote's default. Without `wt` it warns and the clone still succeeds; a failing `wt`
is a reported problem (exit 1). `fleet-repo check` has a new finding, `worktrunk-default`, for a
standard clone that lacks the setting; `fleet-repo clone <project>` on the existing clone fixes it.

## 2026-11-28 (`worktrunk.bootstrapDirs`: install a nested package's dependencies in a new worktree)

Nothing to do; a project that does not declare it behaves exactly as before. `wt-bootstrap` takes
`-C <dir>` more than once and installs each directory in the order given, stopping at the first
failure with that failure's exit status; with several directories each message is prefixed with the
directory it concerns, and a directory that does not exist is reported and skipped (a worktree of an
older branch may predate a nested package, and failing the blocking hook would break its creation);
a single missing `-C` is still refused. The new manifest key `worktrunk.bootstrapDirs` (a list of directories
relative to the repository root, with `worktrunk.bootstrap: true`) makes `wt-config-gen` write
`pre-start.bootstrap = "wt-bootstrap -C . -C <dir> ..."`. The directories are declared, never
discovered: a repository may track lockfiles inside test fixtures that must never be installed.
`fleet-decl --check` refuses the key without `bootstrap: true`, and an entry that is absolute, climbs
out with `..`, or holds a space, a quote or any character outside letters, digits and `._-/`. A
worktrunk config already generated is unchanged until `wt-config-gen` runs again (the apply does).

## 2026-11-28 (doc-lint: `broken-link`, a blocking check on relative markdown links)

Nothing to do, but a commit that passed before can now be refused. doc-lint resolves each inline
markdown link's relative target from the citing file's directory, as a renderer does, and refuses
one this repository does not track. Before, a `./` or `../` link was never resolved, so a document
moved one level deeper kept links that went nowhere. Under the commit gates' `--added-only` only a
link on an added or rewritten line is reported, so old breaks surface when their line is touched;
fix them in the same commit. URLs, absolute paths, placeholders, anchors, links in code, links that
leave the repository and files under a `frozen:` prefix are skipped. Measured before it was made
blocking, across notes, keystone, russ, finmodel and the base: outside frozen snapshots and test
fixtures, every link it reports was a real break. A repository whose fixtures hold links that
resolve elsewhere lists those directories under `frozen:` in its `.doc-lint`.

## 2026-11-23 (loop-time: `curve`, `report --curve`, `--set-env`)

Nothing to do on adopting it; results files written before it read as before. `loop-time curve`
runs one loop at several values of a variable (`--var NX_PARALLEL --n 1,2,4,6,8`), in a seeded
round-by-round shuffle with control cells at the start, middle and end, waiting for CPU pressure to
be quiet before each cell (exit 4 if it never is). `report --curve ID` gives the per-N median and
p90, the knee and ceiling, and the control drift. `--set-env KEY=VALUE` on `run`, `run-group` and
`curve` overrides one environment value for the run. A curve skips the load-average guard; its
records say so.

## 2026-11-23 (a new skill: `seam-review`)

No action. A new skill, `seam-review`, carries a 21-seam checklist for architecture and security
reviews, drawn from NIST CSF 2.0, CIS Controls v8.1 and AWS Well-Architected, with the method: a row
per seam in every system review and machine crosswalk, STRIDE for each data flow across a trust
boundary, and which evidence may answer a cell. It reads a domain half at
`~/.dotlocal/skills/seam-review.md` where the private layer supplies one (the record that owns the
list, where the crosswalks live); without one the skill stands alone.

## 2026-11-23 (fleet-canonicals: the handoff gate compares against the seat's most recently active session)

No action. The handoff gate compared a park against the newest listing row for the seat, or, with no
row, against the transcript that started last. A session that stopped without `fleet-canonicals`
(idle-stopped, crashed, rebooted) leaves an older row behind, which hid a later session with no row,
so `up` passed a park that session had worked past. A fork shares its source's first entry, so file
order decided between them. The gate now reads every transcript that names the seat, takes the one
written to last, and uses it whenever it was active after the listing's newest row.

## 2026-11-23 (wt-config-gen: per-project tables keep the remote's port, so `wt-bootstrap` runs again)

worktrunk 0.82 keys a project by `<host>:<port>/<owner>/<repo>` when the remote is a scheme URL with
a port (measured: `ssh://git@h:3022/o/r.git` is `h:3022/o/r`). `wt-config-gen` dropped the port, so
for every repository on the forge (`ssh://…:3022/…`) its `[projects."…"]` table matched nothing:
the manifest's `bootstrap: true` was dark, and new worktrees started with no dependencies.
`wt -C <repo> hook show pre-start` listed no `bootstrap` on either machine. The generator and
`fleet-repo check` now keep the port. The generator's suite asks the installed worktrunk to match a
generated key, so a future change in how worktrunk derives one fails there.

**What changes on apply:** creating a worktree in a repository whose manifest entry sets
`bootstrap: true` runs `wt-bootstrap` again as a blocking `pre-start`, including inside Claude Code's
`WorktreeCreate` hook (EnterWorktree, and a subagent's `isolation: "worktree"`). Creation takes as
long as the install. Before applying, run seam-probe's `worktree-takeover` case `bootstrap-timeout`,
which measures that hook against its timeout. Nothing in the overlay changes.

## 2026-11-23 (fleet-canonicals: one unparseable transcript line does not decide the handoff gate)

No action. The handoff gate read a session's transcript with one `jq` over the whole file, so a single
line that does not parse (a session cut off mid-write leaves a truncated last line) failed the read.
With a listing row, the work-since-park count then refused a countable session as unreadable. With no
row, the gate passed a park the session had worked past, and a bad first line hid the seat's newest
session, so an older one was compared. Both reads now go line by line and skip a line that does not
parse, as the request queue's count already did. The work-since-park check fails closed for any
session the gate identified, whether by its row or from its transcripts.

## 2026-11-23 (fleet-canonicals: the handoff gate runs when the listing has no row; `up` and `resume` refuse from a sandbox a seat the snapshot lacks)

No action. Three changes to `fleet-canonicals`:

- The handoff gate no longer reads "no listing row" as "a seat that never ran". `down`, `down --all`
  and `refresh` delete the row of the session they stop, so the next `up` found none and started on a
  stale park unchecked. The gate now recovers the seat's last session (the one that started last) from
  the transcripts filed under its launch directory and runs the predates and work-since-park checks
  against it. With no row and no transcript, it passes only when the recorded handoff is the first-launch
  handoff `init` wrote, and otherwise refuses, naming `--force` and `--stub`. A seat whose transcripts
  were moved or pruned is therefore refused until it is parked again or forced.
- From inside the Linux sandbox, `up` and `resume` of a seat a fresh snapshot does not list now refuse
  and point at `fleet-canonicals request`, as `status` already reported such a seat UNKNOWN. Outside
  the sandbox nothing changes.
- A pid record that does not parse as JSON and was modified after the snapshot is treated as possibly
  the seat: `status` prints UNKNOWN (not MISSING) and `up` and `resume` refuse. The `--stub` dry run
  now names the directory the stub would be written to.

## 2026-11-22 (seam-probe: the session-lifecycle cases record, and a new `classify.py` judges)

The three cases of suite `session-lifecycle` (`idle-holders`, `completion-hold`, `attached-stop`) no
longer decide verdicts in their poll loops. Each writes what it sees to a JSONL record in the run's
results directory (`session-<case>[-<plant>]-record.jsonl`), which replaces the text poll series
(`…-poll-series.txt`) and the watch file (`…-watch.txt`). A new deployed file,
`private_dot_local/share/seam-probe/suites/session-lifecycle/classify.py`, writes that record and
judges every verdict from it alone, with no clock. Each case declares it in `helpers`, so the reds
recorded before this change no longer count. Verdict wording is unchanged, except that a reason
citing the series now cites the record. A new suite, `tests/test-seam-probe-classify.py`, tests
each verdict branch from hand-written records at the cases' real settings. The end-to-end tests in
`tests/test-seam-probe.py` assert only what load cannot move: two pre-apply runs today were refused
by tests that squeezed a minutes-long schedule into seconds. Nothing to change on a machine.

## 2026-11-22 (seam-probe: idle-holders redesigned, and a long case for a completion's hold)

`idle-holders` (suite `session-lifecycle`) is redesigned to what its last runs measured on Claude
Code 2.1.330: a background command still running does not keep an idle session up, and one that
finished, its completion delivered as a new turn, does. Its arms are now control, shell (a running
command: must stop about the control's idle duration), turn (a one-shot job that fires, a turn with
no task behind it), schedule (a pending job) and release (a delivered completion), each later turn
read from its own codeword in the transcript. Its plants are `shell-held`, `schedule-dropped`,
`completion-withheld` and `control-held`; `holder-dropped` is retired, and the reds recorded for the
old script no longer count. A new case, `completion-hold`, runs a control and a release arm to an
eight-hour cap (polled every five minutes) to learn whether a session held by a delivered completion
is ever stopped. Both cases source a new shared file, `session-lifecycle/idle-lib.sh`. `seam-probe`
gains a case `helpers` key (files a case script sources, covered by its seen-red record),
`prompt --notified WORD`, and `session stop` and the run's cleanup confirm a stop by the session's
process as well as the agents listing. Later the same day, both cases time each turn's end from the
transcript's own timestamp (`evidence codeword --at`) rather than from the poll that found it, and
report a stop first seen at the first poll as not timed rather than compare it; a loaded pre-apply
run had read an early stop as a PASS. Nothing to change on a machine.

## 2026-11-21 (seam-probe: attached-stop, and a primitive to stop a session as the fleet does)

The `session-lifecycle` suite gains `attached-stop`: is a background session brought back as a
crash-respawn when it is stopped the way the fleet's refresh stops one (SIGTERM, SIGKILL after 5 s,
`claude rm`) while attached, open in a terminal through `claude attach` or selected in the agent
view with its peek panel open, against an unattached control. A person makes and confirms each
attachment (`manual` steps), since Claude Code documents no attached field; about 12 minutes, from a
plain terminal (`SEAM_PROBE_RESPAWN_WATCH`, default 120 s, is each arm's watch). `seam-probe` gains
`session term NAME`. `manual` now writes its instruction to the terminal itself (a case script's
output is captured, so the instruction was never shown), and `session process` no longer counts a
zombie as a running process. Nothing to change on a machine.

## 2026-11-21 (seam-probe: a session-lifecycle suite, and what it needs)

A new suite, `session-lifecycle`, with its first case `idle-holders` (what keeps an idle, unattached
background session's process running past Claude Code's idle stop: a running background Bash
command, a pending one-shot CronCreate job, against a control with neither, and whether a session
whose command ended is stopped about an hour later; about 125 minutes, from a plain terminal,
SKIPPED with the step until its fixture is trusted once). `seam-probe` gains `session process NAME`
(whether a session's process is running, from Claude Code's pid records and the daemon roster, since
the agents listing has no pid; `SEAM_PROBE_PID_RECORDS` and `SEAM_PROBE_DAEMON_ROSTER` name other
locations), `prompt --background`, and `evidence calls` now marks a background Bash call
`[background]` and shows any other tool's input as compact JSON. Nothing to change on a machine.

## 2026-11-21 (`fleet-slot`: a session's own request no longer holds up its own gates)

### A free slot whose whole queue is the caller's own request is a go for the caller

Nothing to do. With an arbiter, `fleet-slot check` and `wait` counted every queued request as a
grant pending, the caller's own included. The commit gate and `land check` both run `wait`, so a
session that queued for the slot and then committed or landed waited on its own request, up to the
45-minute cap or until its own grant. Now, when the caller's request is the only one queued, the
only grant the arbiter can make is to the caller, so `check` exits 0 (`free, and the only grant
pending is your own`) and `wait` goes. With anyone else in the queue, ahead or behind, the caller
still waits: the order is the arbiter's. `check` with no name now also asks the agents listing for
the caller's name when the slot is free but queued. `wait --free` and the no-arbiter rule are
unchanged.

## 2026-11-20 (fleet-canonicals: `up` runs the handoff gate; the gate fails closed; no MISSING in the snapshot window)

`up` (and with it `resume-at` and the request queue's served `up`) now runs the handoff freshness
gate for each seat it would launch, against the seat's most recent session in the full listing, so a
seat that died unparked or whose park predates its last session no longer starts on a stale document
while `refresh` of the same seat refuses. `up` takes `--force [reason]` and `--stub [reason]` with the
meaning they have on `refresh`; with several seats a refused one is reported and not launched, the
others start, and the status is nonzero. `refresh` and `init` run the gate once and skip it inside
their own call to `up`. Four smaller changes to the same gate and to `status`:

- A listed session whose transcript cannot be read now refuses (naming `--force` and `--stub`); the
  work-since-park check used to print `skipped` and pass. A name with no listed session still has
  nothing to count.
- `--force` no longer lifts the "no handoff is recorded" refusal (`--stub` still does).
- A pointer recorded in the same second the session started is refused, as the queue always did.
- `status` reads a seat the snapshot calls dead while a pid record started after the snapshot as
  `STARTING` (unhealthy, never `MISSING`), and from inside a sandbox a declared seat the fresh
  snapshot lacks as `UNKNOWN`; `resume` refuses the same dead-but-newer-record seat as `up` does.

- `--stub` under `--dry-run` (`up`, `refresh`, `down`) now writes nothing and leaves the pointer alone,
  printing what it would do; it used to write the stub and repoint the pointer for real.

Nothing to do, except that a scripted `up` of a stale seat now exits nonzero.

---

## 2026-11-19 (fleet-canonicals: the handoff gate refuses a seat that kept working after its park)

`refresh` and `down` (in `fleet-canonicals` and in the request queue's checks) now count the main-thread
tool calls in the session's transcript made after its handoff document's date, and refuse above 40
(twice the largest tail measured after a real park). A seat that parks and then works on in the same
session owes a new park; `--force` still keeps the recorded one. Subagent and sidechain calls are not
counted. With no transcript to read, the shell gate skips the check with a `note` line; the queue,
which already needs the transcript, refuses. Nothing to do.

---


## 2026-11-19 (fleet-canonicals: a moved handoff, an unreadable pid record, a seat started since the snapshot)

### Three more refusals, each toward "unknown" rather than "dead"

The handoff gate now dates a non-standard document by the commit that FIRST added it (`git log
--follow`), so a document moved with `git mv` after the session began is still refused as older than
the session. A pid record that cannot be read or parsed now leaves the pid source unread: an unseen
seat reads `unknown` (never `dead`) in the snapshot, a listed one is not proved `stopped`, and the
queue's `process_gone` no longer proves a process absent on its account. And `up`, `refresh` and
`down` refuse a seat the snapshot reads `dead` when a readable pid record names it with a `startedAt`
later than the snapshot's `takenAt` (a seat started since the snapshot, which a sandbox cannot see),
naming `fleet-canonicals request <verb> <seat>`; the next snapshot clears it. Nothing to configure.

## 2026-11-19 (`land check` waits for another session's timing slot)

### `land check` waits, bounded, while another session holds the timing slot

`land check` used to warn and run the gate at once. It now does what the commit gate does since the
entry below: `fleet-slot wait` for up to `LAND_SLOT_WAIT_MIN` minutes (default 45; 0 does not
wait), then the gate, with a warning if the slot is still held. It never refuses over the slot.
`land` serves every repository that sets `land.gate`, so in any of them a `land check` can block
that long: run it in the background. Nothing to configure.

## 2026-11-19 (a commit gate waits for another session's timing slot)

### `install-test-gate`'s hook waits, bounded, while another session holds the timing slot (ACTION, a private layer that installs it)

The generated pre-commit used to warn and run its suites at once. The suites are heavy, and heavy
work defers while a timing measurement holds the slot, so the hook now runs `fleet-slot wait` for
up to `FLEET_SLOT_COMMIT_WAIT_MIN` minutes (default 45; 0 does not wait), then runs, warning if
the slot is still held. It never refuses a commit over the slot. A commit can therefore block for
that long: an agent committing while a slot is held runs the commit in the background. The base's
own gate is regenerated on the next apply, because its installer hashes the generator. **ACTION,
for a private layer that installs this gate:** its installer re-runs only when it changes, so edit
it (a dated comment naming the generator's behavior is enough) before the apply.

## 2026-11-19 (fnm and direnv leave the Brewfile)

### The Brewfile no longer declares fnm or direnv (ACTION, a machine that runs without mise)

mise selects each repository's Node from its `mise.toml` pin and loads its environment, so the base
declares mise alone. Removing the lines uninstalls nothing: `brew bundle` stops installing the two
formulae, and each machine's owner removes them. The base's fallback is unchanged: where
`miseActive` is unset, the bootstrap and the apply suites still select Node through fnm, and
`~/.zshrc` still renders the fnm and direnv hooks. **ACTION, on any machine where `miseActive` is
unset:** declare fnm and direnv in the domain's own layer before this apply, or set `miseActive`
for the machine. Without either, a new shell reports both hooks' commands missing, and the apply
suites refuse with `no fnm and no node on PATH` where no `node` is installed.

## 2026-11-19 (EnterWorktree and ExitWorktree are open to every session)

`claude-worktree-hook` no longer refuses the EnterWorktree tool where a repository's sessions work in
place (`worktree.bgIsolation` `"none"`), and the base's `settings.json` block no longer wires it on
that tool. The next apply removes the `EnterWorktree` entry from `hooks.PreToolUse`, since the
declared list replaces the live one; until then the old entry calls a subcommand the hook no longer
has, which allows. The raw `git worktree add` and `move` refusal stays: worktrunk places a worktree
where the machine's `claudeWorktrees` flag says and fetches the base, and a raw add does neither. Its
message now names EnterWorktree everywhere. The skill `working-in-worktrees` says what entering
costs (the checkout is read-only to the session and its subagents until ExitWorktree) and why a
commit by path in a worktree the session was not given fails. The base's `.gitignore` lists
`.claude/worktrees/`. `claude-usage-report`, `verify-task-io` and the status line now treat
`<repo>/.claude/worktrees/<name>` as they treat `<repo>/.worktrees/<name>`, so a machine with the
`claudeWorktrees` flag on attributes, excludes and renders its worktrees the same way;
`lint-tasknames` and `claude-trust-check` already did.

Nothing to do beyond the apply. A domain that wants the refusal back declares its own hook.

## 2026-11-19 (fleet-canonicals: the hub's requests are not held at the usage threshold)

The request queue's usage check no longer refuses a request whose requester is in `request-any`
(the hub, `director-canonical` by default): it may still start, refresh or resume a seat at or above
`request-usage-threshold` of the 7-day window. A seat's request for itself is held there as before,
and `request-usage-exempt` still exempts by target name. Asked for by Jeremy, 2026-11-19: managing
the active sessions and their work is the hub's judgment at any usage level. Nothing to do.

## 2026-11-19 (fleet-canonicals: `down` reads the snapshot; an undated handoff is dated by its commit)

`fleet-canonicals down` now does what `refresh` does for a seat this session's sessions list omits:
when the session snapshot reads it `live`, `unknown` or `stopped`, `down` refuses before closing
anything, `--dry-run` included, naming `fleet-canonicals request down <seat>`; a seat the snapshot
reads `dead` is still reported not running. It used to report a live seat hidden by a sandbox as
"not running, nothing to stop" and exit 0. The request runner sets `FLEET_VERB_FROM_RUNNER` on the
verb it runs, since its own list is complete, and `down` skips the check there. The handoff gate,
in `fleet-canonicals` and the queue alike, now dates a pointer's document whose name is not the
standard `YYYY-MM-DD-HHMM-<seat>-<kind>.md` by the commit that added it, refuses it when that commit
predates the session's start, and refuses a document it cannot date at all (`--force` lifts that).
It used to fall back to the pointer's own recorded time. Nothing to do; a pointer to a plain-named
file outside any repository now needs `--force` or a standard-named handoff.

## 2026-11-19 (seam-probe: a kept transcript, a clearer verdict, a longer cleanup)

A run's cleanup now copies each session's transcript (and its sidecar directory, if any) into the
run's results directory as `transcript-<case>[-<plant>]-<session name>.jsonl` before deleting the
original, and logs the kept path in `cleanup-*.txt`; `summary.txt` still names no real path. The
`claude-worktree` case checks that each of its own, grant and refuse commands left its mark right
after the done mark, and says INCONCLUSIVE "the <name> command never ran" with the transcript's name,
instead of reporting a control as unreadable. When `claude rm` refuses, cleanup now retries while
each refusal names a flag or value not yet passed (up to three retries, accumulating the flags),
still only for a session that ran inside the fixtures; a refusal that names a second flag no longer
leaves the session registered to block the next run. Nothing to change on a machine.

## 2026-11-19 (tuicr: a `typo` comment type)

tuicr's configured classifications gain `typo`, after `nit`: "a misspelling or wrong word, with the
fix; not blocking". With `[forge] comment_type_prefix = true` it is submitted as `[TYPO] …`. No stored
comment changes. The `tuicr-code-review` skill gains its row (batch like a nit; apply the fix when
asked or when already editing that text), and its `--type` list now names every configured id an
agent may write. Asked for by Jeremy in a review session, 2026-11-18.

## 2026-11-19 (seam-probe: three fixes after a run started inside a fixture)

`seam-probe run` and `red` now refuse, with one line and exit 2, to start from a current directory
inside the fixture tree (or one that no longer exists), since a run rebuilds fixtures and used to
delete the directory under itself and crash. Before starting any session they also refuse while an
earlier session still claims a path under the fixture root (naming each id and the `claude stop` and
`claude rm` to run) or while the agents listing cannot be read; every `claude` call the tool makes
now starts from a directory that exists. The terminal output of a result shows real paths, so a
SKIPPED step can be copied (`summary.txt` stays sanitized), and `trust SUITE` prints a ready
`cd ... && claude` and `wt -C ... config approvals add` pair per fixture repository, named by a new
optional case key `fixtures = ["name", ...]` that `lint` checks. Nothing to change on a machine.

## 2026-11-18 (seam-probe: two more worktree-takeover cases)

The `worktree-takeover` suite gains `exempt-remove` (does a session's bare `wt remove --no-hooks
--foreground <name>` remove a worktree, with a sandboxed `wt remove` refused beside it) and
`bootstrap-timeout` (does worktrunk's `WorktreeCreate` hook, fired by an `isolation: worktree`
subagent, finish within its timeout while a blocking `pre-start` runs `wt-bootstrap`, cold cache and
warm; heavy, so it waits for the timing slot). `seam-probe` gains the evidence primitives
`worktree`, `calls` (a session's tool calls, read from its transcript) and `hook` (a plugin's hook
timeout, read from its files), and `red` of a heavy case now waits for the slot as `run` does. Both
cases start sessions, so they run from a plain terminal; each reports SKIPPED, naming the step,
until its fixture is trusted (and, for `bootstrap-timeout`, its worktrunk hook approved) once.
Nothing to change on a machine.

## 2026-11-18 (a per-machine flag can move worktrunk's worktrees to `.claude/worktrees/`)

A new chezmoi data value, `claudeWorktrees`, never prompted and absent as `false`, chooses where
worktrunk nests a standard clone's new worktrees: `<repo>/.worktrees/<branch>` when off, as before,
or `<repo>/.claude/worktrees/<branch>` when on. One partial,
`.chezmoitemplates/worktrunk.worktree-dir`, holds the mapping. worktrunk's `base.toml` is now a
template, `dot_config/worktrunk/base.toml.tmpl` in the source, still deployed to
`~/.config/worktrunk/base.toml`, and with the flag off it renders the same `worktree-path` as
before. A new deployed file, `~/.config/worktrunk/worktree-dir`, holds the directory on one line;
`wt-config-gen` (for a project declared `worktrunk.layout: nested`) and `fleet-repo` (for a declared
worktree with no `path:`) read it, and use `.worktrees` without it. Flipping the flag re-runs
`wt-config-gen` at the next apply.

Nothing to do: the flag is off everywhere, and an apply with it off changes no worktree path. Do not
turn it on until the domain's own checks for the new location pass. Turning it on on a machine also
means listing `.claude/worktrees/` in each repository's `.gitignore` first and moving the worktrees
already under `.worktrees/` afterwards; `docs/reference/repository-layouts.md` ("Where the worktrees
go") has the steps.

## 2026-11-18 (a macOS launch must run in the Aqua session)

On macOS, `fleet-canonicals` `up`, `refresh` and `resume` now also run `launchctl managername` once
and refuse unless it prints `Aqua`. It catches what the `SSH_CONNECTION` test misses: a pane of a
tmux server started over SSH and later attached at the screen has no `SSH_CONNECTION`, but runs in
the Background session, which cannot read the login Keychain. A terminal at the Mac and the request
runner's LaunchAgent print `Aqua` and are unchanged. Nothing to do; if a launch is refused, start it
from a fresh terminal at the Mac or with `fleet-canonicals request`. `FLEET_MANAGERNAME_CMD=` (set
empty) turns the check off for one run. Linux is unchanged.

## 2026-11-18 (seam-probe starts Claude Code sessions; two session cases)

`seam-probe` gains the session primitives (`session launch|ask|stop|resume|rm`), `wait mark`, the
evidence primitives (`committed`, `refused`, `codeword`, `path`, `trusted`) and `prompt`, and its
`worktree-takeover` suite two cases that start real sessions: `local-md` and `claude-worktree`. The
suite's first case, `no-symlink` (2026-11-17), starts no session and runs anywhere. A run cleans up every session it started and those sessions' transcripts. `run` and `red` now refuse
an unwritable state directory with one line instead of a traceback. Nothing to change on a machine;
the session cases run from a plain terminal, never inside a Claude Code session, and
`claude-worktree` reports SKIPPED, naming the step, until its fixture is trusted and its worktrunk
hook approved once (`seam-probe trust worktree-takeover`).

## 2026-11-17 (a listed seat with no process reads LISTED-STOPPED)

The session snapshot (`fleet-canonicals snapshot`, written by its timer) records a seat as `stopped`
when the sessions list still shows it but no live pid record holds its name and the daemon roster,
read, lists no worker for it. That is the reading a queued `down` or `refresh` already used. The
seat used to read `live`, and `fleet-canonicals status` printed it `OK`. `status` now prints
`LISTED-STOPPED`, naming `fleet-canonicals refresh`, and exits 1. `up` refuses such a seat, naming
the same command, rather than skipping it as running; so a bare `up` exits 1 while one exists. An
unreadable daemon roster now makes an unseen seat `unknown`, never `dead`. `fleet-wait` reports a
seat going from `live` to `stopped` as `seat-missing <name> stopped`. No action.

## 2026-11-17 (`claude-usage-report --sessions`: what counts as parked)

`claude-usage-report --sessions` reads a session as `parked` when, in its last 30 minutes, it ran
`fleet-canonicals stage` or `fleet-canonicals handoff --set` for its own seat, or committed a handoff
named `*-<seat>-park.md`. It used to accept any command containing `fleet-canonicals stage`, for any
seat and at any point, which missed a seat that commits its handoff directly and counted a session
that merely mentioned the command. No action.

## 2026-11-17 (a missing session snapshot refuses)

### `fleet-canonicals` and `fleet-canonicals-queue` refuse without a session snapshot (ACTION if the timer is off)

`status`, `up`, `clean` and `refresh`, and the request runner, now refuse when the session snapshot
(`$FLEET_STATE/sessions.json`) is missing, as they already did when it was stale or unreadable. They
used to print a note and read the sessions directly, which inside a sandbox reads a live seat as
MISSING and invites a second launch. `refresh` also checks the snapshot before it stops anything, so a
missing or stale snapshot no longer leaves a seat stopped and unlaunched.

**ACTION, only on a machine where `status` prints `no session snapshot` after this apply:** enable the
timer from a terminal, then retry.

```sh
systemctl --user enable --now fleet-canonicals-snapshot.timer   # Linux
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist   # macOS
```


## 2026-11-17 (tuicr from homebrew-core)

### The Brewfile takes tuicr from homebrew-core; the `agavra/tap` tap is gone (ACTION, macOS)

The author's tap stopped at tuicr 0.19.1 on 2026-07-13, while homebrew-core carries the current
release (0.29.0 on 2026-11-17), so a Mac that installed from the tap has stayed on 0.19.1.
**ACTION, on each Mac that has the tap's tuicr:** `brew uninstall agavra/tap/tuicr`, then
`brew untap agavra/tap` and `brew install tuicr`. Arch is unaffected: it installs tuicr from `extra`.

## 2026-11-17 (mise task shell)

### `lint-tasknames` refuses an inline mise task that names no pipefail shell (ACTION, a repository with mise tasks)

An inline task in a mise config (a `run`, not a task file) must name its own `shell`, and a POSIX
shell there must set pipefail, for example `shell = "bash -euo pipefail -c"`; otherwise it is an
ERROR (`shell`), exit 1. mise ignores `unix_default_inline_shell_args` in a project's `mise.toml`, so
without the line `false | true` succeeds. A task file is exempt, as is a `shell` naming another
interpreter (`python3 -c`). **ACTION:** none of the home repositories has mise tasks yet; a
repository that adds them gives each inline task the line.

## 2026-11-17 (base pin)

### The base pins its Node in `mise.toml`; `.nvmrc` is gone

Nothing to do beyond the apply. The base's own Node pin, read by `tests/apply-suites.py` at every
apply and by `bootstrap-mac.sh`, moved from `.nvmrc` to `[tools] node` in `mise.toml`, still
26.13.0. Both readers already took `mise.toml` first. `.chezmoiignore` keeps the file out of the
home directory, and where `miseActive` is set the apply's trust step trusts it as the base source's
own configuration. Where mise is not active, fnm's switch-on-`cd` no longer finds a pin in the
source directory, so a shell there stays on fnm's default Node; the apply is unaffected, since it
selects the pin itself.

## 2026-11-17 (mise trust)

### `mise-fleet-trust`: the apply trusts the mise configurations the manifest opts in and writes mise's miserc (ACTION, a private layer whose manifest declares `miseTrust:` or that has mise settings for the miserc)

A new tool, deployed with a new apply step only where the generated config's `[data]` sets
`miseActive = true`; the step runs only where `mise` is installed. While `miseActive` is false or
absent, neither deploys and nothing changes. The step runs `mise-fleet-trust --base-source <source>`
outside any sandbox, which trusts:

- each project with `miseTrust: true` that is on disk here: its own top-level `mise.toml` and
  `mise.local.toml`, each by its path (`mise trust <file>`), never the project's directory as a
  prefix, so a configuration in a subdirectory or a dependency stays untrusted;
- the dotfiles source's own `mise.toml`, on every machine, with or without a manifest.

It also writes mise's miserc, `~/.config/mise/miserc.toml` (or under `$MISE_CONFIG_DIR`), replacing
it whole at every run: `ignored_config_paths` (every `node_modules`, `.venv` and `vendor` at any
depth inside each opted-in project, as an anchored glob such as `<project>/**/node_modules/**`, and
its `miseIgnore` paths) and `ceiling_paths` (each project's parent) as top-level keys, then
the domain's `~/.dotlocal/mise/miserc.extra.toml` verbatim. mise reads those settings before any
configuration file, so a `conf.d/` drop-in, or a `[settings]` table in the miserc, has no effect on
them. A fragment that sets either list is refused.

It re-runs when the tool or the source's `mise.toml` changes. A manifest `fleet-decl` cannot read,
an invalid `miseIgnore` entry or a refused fragment fails the step before any project is trusted,
and leaves the miserc as it was.

**ACTION, a private layer whose manifest declares `miseTrust:` or that ships
`dot_dotlocal/mise/miserc.extra.toml`:** add the trigger `run_onchange_after_trust-mise-configs.sh.tmpl`
from `overlay-skeleton/opt-in/`, which re-runs the tool when either changes, and a `miseActive` key in
that layer's own generated config, set with the base's. `overlay-doctor` reports a missing trigger or
one that does not hash both. The fragment is a new seam: see `docs/reference/private-layer.md`.

### `fleet-decl --check`: `miseTrust` and `miseIgnore` (ACTION, a private layer whose manifest lists a repository that commits a `mise.toml`)

Two new project keys in the fleet manifest. `miseTrust: true` is a project's opt-in to mise trust;
`miseIgnore:` lists paths inside the project whose mise configs are to be ignored. `--check` now
reads each project's checkout at its `path` on this machine and refuses, as `[miseTrust-missing]`,
one that tracks a `mise.toml` at its top level or holds a `.mise.secrets.sops.json` there and
declares no `miseTrust`. `true` trusts it; an explicit `false` is a recorded decline, accepted, and
the repository stays untrusted. No tag is exempt. It also refuses a `miseTrust` that is not an unquoted
boolean, a `miseIgnore` that is not a list of relative paths inside the project or sits on a project
without `miseTrust: true`, near-misses of either key, and a checkout whose `.git` git cannot read.
Nothing reads the keys yet beyond the check; they are the declarations a later apply step will
trust from.

**ACTION:** run `fleet-decl --check` (or `sh setup/overlay-doctor`) on each machine after applying.
For each `[miseTrust-missing]`, read that repository's `mise.toml` and declare a choice in its entry
in the private layer's manifest source: `miseTrust: true` to trust it, or `miseTrust: false`, with a
comment saying why, to decline. A third-party clone that commits a `mise.toml` needs a line too;
declining is the usual answer for one you do not work in. Details: [`docs/reference/fleet-manifest.md`](docs/reference/fleet-manifest.md).


## 2026-11-17 (tooling index)

### `tooling.md` is a one-line index; the full catalog is `~/.claude/tooling-reference.md` (new file)

Every session loads `tooling.md` on every request, so it now holds one line per tool (about 5KB,
down from 26KB). The full entries moved verbatim to `~/.claude/tooling-reference.md`, which is
deployed and never imported. Nothing to do on adopting it, beyond the apply. A private layer's own
tooling file can follow the same split.

## 2026-11-17 (heartbeat)

### `fleet-wait --heartbeat` is refused above 55 minutes (ACTION if a caller passes more)

A wake after Claude Code's one-hour prompt cache has expired rewrites the session's whole context at
the cache-write price instead of reading it, so a heartbeat over 55 minutes now exits 2 with the
reason. Any script or skill that passes a longer one must pass 50m or less.

## 2026-11-17 (context cap)

### A configurable context cap: `~/.dotlocal/claude/context-cap-percent` (optional)

The settings merge now reads an optional one-line file holding a whole percent from 1 to 100, and
sets `env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` to it. Claude Code then compacts main sessions and
subagents at that share of the auto-compact window. It is a plain setting, with no hook. With no
file, the key is removed from the live settings. A malformed file is reported and changes nothing.
Details: [`docs/reference/private-layer.md`](docs/reference/private-layer.md).

**ACTION, only if you want a cap:** write the percent, for example `50`, to
`~/.dotlocal/claude/context-cap-percent` (or ship it in the private layer), then apply.

## 2026-11-17

### `fleet-slot` no longer says go on a free slot while a grant is pending

Nothing to do. `fleet-slot check` and `wait` (one shared rule) treated a free slot as a go for
everyone, so in the gap between an arbiter's release and its grant a third session started work
inside the next holder's timed measurements. Now a free slot is a go only when the queue is empty;
with a non-empty queue it is a go for nobody when an arbiter grants, and for the queue's head alone
when none does. `check` exits 1 with `free, but a grant is pending`; `wait --free` means free with
no grant pending. `loop-time run` and the commit gate's warning read that exit unchanged.

### The commit gate and the landing gate run the suites through Nx; the shell selector and runner are retired

The base's pre-commit hook (the one `install-test-gate` writes) now runs
`python3 tests/apply-suites.py check` in a repository that has an `nx.json`: every suite through Nx,
on what is staged, each replayed from Nx's cache when the commit did not change its inputs. That
replaces `tests/select-suites.sh`: the Nx plugin's inputs, read from the same `tests/coverage.map`,
now decide what a commit re-runs. A repository without an `nx.json` (a private layer, today) keeps the
`tests/run-all.sh` path unchanged. The hook runs under the Node the repository pins, selected as the
apply selects it (through mise where mise is active, else fnm, else a `node` on PATH). A
`node_modules` that does not hold what `package-lock.json` names refuses the commit, naming the
`npm ci` to run; the hook never installs.

The landing gate is now `python3 tests/apply-suites.py land`: every suite uncached with
`RUN_MUTANTS=1` (so the mutant tests of test-image-bump.py and test-fleet-canonicals-requests.py
run), then `verify-task-io` over every cached suite (all but `test-mise-installed.py`, which checks
the machine and is never cached). It needs Linux and inotify-tools, and is refused elsewhere before
it runs anything.

Retired: `tests/select-suites.sh`, `tests/run-all.sh`, `tests/land-gate.sh`, and their suites
`test-select-suites.sh` and `test-run-all.sh`. The map's coverage check (a tracked file no line
claims, a suite naming a path it does not claim) moved from `select-suites.sh --check` into the
plugin, `node tools/nx/suites.js --check`, run by the new `tests/test-coverage-map.py`. Under Nx an
unclaimed path re-runs nothing when it changes, where the selector ran every suite for it, so that
check is now what holds a new file to a map line. One suite by hand: `npx nx run suite-<name>:test`
(with `--skip-nx-cache` to force it). `RUN_ALL_PROFILE` is gone; Nx's own `NX_PROFILE` gives task
timings. `setup/publish-check` runs `apply-suites.py check`.

Every run of the suites stays uv-offline (`UV_OFFLINE=1` unless the caller set it), now from
`apply-suites.py`'s Nx environment alone, since `run-all.sh` no longer sits between Nx and a suite.
The line naming `python3 tests/seed-uv-cache.py` when a uv-script suite fails on a package missing
from uv's cache moved from `run-all.sh` into `apply-suites.py`: `pre`, `check` and `land` print it
under the failing suite, and `post` writes it into its log.

**Between the pull and the apply, the base's commit hook checks nothing.** The hook generated by
the previous `install-test-gate` runs only when `tests/run-all.sh` exists, which it no longer does,
so it exits 0 without running a suite. The apply regenerates the hook (its trigger hashes
`install-test-gate`). Apply before committing to the base.

**ACTION, once per clone of the base, from a terminal** (a sandboxed session cannot write
`.git/config`):

```sh
git -C ~/.local/share/chezmoi config land.gate 'python3 tests/apply-suites.py land'
```

Until then `land check` fails at once, because the old value runs the deleted `tests/land-gate.sh`.

The comment in `.chezmoi.toml.tmpl` changed, so chezmoi warns that the config file template has
changed. `chezmoi init` clears the warning and changes nothing else: the edit is inside a template
comment, and the rendered config is byte-identical.

### The apply's Node pin may come from `mise.toml`, and runs through mise where mise is active

Nothing to do on a machine where mise is not active. `tests/apply-suites.py` (both apply hooks) and
`bootstrap-mac.sh`'s Node stage now read the pin from `[tools] node` in the repository's `mise.toml`,
else from `.nvmrc` as before; this repository still pins in `.nvmrc`. Both present and disagreeing
refuses the apply (and stops the bootstrap), naming both values. Where mise is active
(`DOTFILES_MISE_SHIMS` set) and `mise` is on `PATH`, the apply runs every Node command as
`mise exec node@<pin> --` with mise's installing and network access switched off, and refuses with
`mise install node@<pin>` when that version is not installed; elsewhere it uses fnm, then a `node` on
`PATH`, exactly as before. A repository with a `mise.toml` needs Python 3.11 or later (tomllib) as
the `python3` the apply hooks meet, and refuses the apply under an older one, naming the fix.

### `miseActive` now also puts mise's shims first on every PATH the base sets, and drops the direnv and fnm hooks

On a machine whose generated config sets `miseActive = true` (and only there; with it false or
absent every rendered file is byte-identical to before):

- `~/.zshenv` puts mise's shim directory (`~/.local/share/mise/shims`) first on `PATH` and exports
  `DOTFILES_MISE_SHIMS` naming it, and on Linux exports `SOPS_AGE_KEY_FILE`
  (`${XDG_RUNTIME_DIR}/sops-age-key.txt`). It still starts no process.
- `~/.zprofile` on macOS puts the shims first again after its Homebrew line, since path_helper
  reorders `PATH` for login shells.
- `~/.config/environment.d/session-env.conf` (Linux) gives the systemd user manager the shims first
  on `PATH`, `DOTFILES_MISE_SHIMS` and `SOPS_AGE_KEY_FILE`, so every user unit and every
  session-launched application gets them.
- The units and LaunchAgents that set their own `PATH` start it with the shims:
  `fleet-canonicals-requests` (in place of fnm's default alias), `fleet-canonicals-snapshot`, and the
  macOS `tmux-server` agent. The two units are templates now (`*.service.tmpl`); their targets are
  unchanged.
- `~/.zshrc` renders neither `eval "$(direnv hook zsh)"` nor the `fnm env` hook.

The shim directory and the key file are each one value in `.chezmoidata.yaml` (`mise_shims_dir`,
`sops_age_key_file`), which every one of these files renders. A private layer that builds its own
`PATH` reads `$DOTFILES_MISE_SHIMS` (`docs/reference/private-layer.md`, Shell). A machine switching
`miseActive` on should have its Node and Python installed through mise first: a shim exists only for
a tool with an installed version, and with the hooks gone nothing else selects one. Each change
takes effect when its reader starts again: a shell at its next start, the user manager's environment
when the manager next starts (usually the next login), a unit after `systemctl --user daemon-reload`,
a LaunchAgent when launchd reloads it.

### `miseActive`: a per-machine switch for mise, and the base's mise settings behind it (ACTION: `chezmoi init`)

A new key in the generated config's `[data]`, `miseActive`, never prompted and `false` by default,
like `machineSnapshot`. It lets one machine switch to mise before another while every apply stays a
full one: what is active on a machine is a value `chezmoi data` shows, not a question of what was
applied. While it is false or absent, the rendered home is unchanged. Set to `true` by editing
`~/.config/chezmoi/chezmoi.toml`, it deploys:

- `~/.config/mise/conf.d/10-base.toml`, the base's mise settings, named to load before any domain's
  drop-in: `min_version = "2026.11.5"` (an older mise refuses every command that loads configuration,
  though `mise --version` still answers), `use_versions_host = false` and
  `use_versions_host_track = false` (version lists from each tool's upstream, nothing reported to
  mise's author's server), and `idiomatic_version_file_enable_tools = ["node"]` (`.nvmrc` and
  `.node-version` obeyed). A later drop-in replaces a list setting whole, so a domain that sets that
  list states all of it. The base still renders no `~/.config/mise/config.toml`.
- A `run_before_` step, `run_before_create-mise-state-dir.sh`, creating mise's state directory
  (`$MISE_STATE_DIR`, else `${XDG_STATE_HOME:-~/.local/state}/mise`) at mode 700, narrowing a wider
  one, on every apply where `mise` is on PATH. mise keeps its trust records there, and an agent sandbox cannot create it.

Setting the key back to `false` stops future deploys only; a drop-in already deployed stays until
removed by hand. chezmoi data is per instance, so a private layer that gates its own mise files keeps
its own key in its own generated config and sets both together.

The source's own `mise.toml` and `mise.local.toml` are now in `.chezmoiignore`, so neither deploys as
`~/mise.toml`, and the repository hygiene suite refuses either one that would.

**ACTION, every machine:** `chezmoi init` once. The apply warns "config file template has changed"
until then; `init` keeps every answer and writes `miseActive = false`. Nothing else is needed until a
machine switches.

### `sops-key-loader`: the SOPS age key, decrypted into the runtime directory at login (ACTION, a Linux machine that sets `miseActive`)

A new tool, a systemd user unit that runs it at login (`sops-key-loader.service`, enabled through
`~/.config/systemd/user/default.target.wants/`), and one line in `~/.zshrc` that runs it when the key
file is missing. Linux only. All three deploy only where the machine's chezmoi data sets
`miseActive = true`; elsewhere `~/.zshrc` and the set of deployed files are exactly as before.

The tool decrypts the machine's age key from its `systemd-creds` user credential into the file
`SOPS_AGE_KEY_FILE` names, which must lie inside `$XDG_RUNTIME_DIR` (a tmpfs, gone at the last
logout), mode 600, through a temporary file linked into place: never a partial file, never wider
permissions, and a key file already there is left untouched. It never prints the key.

**ACTION, before setting `miseActive = true` on a Linux machine:** make the credential, from the key
on standard input, with `systemd-creds --user --name=sops-age-key encrypt - ~/.config/sops-key-loader/age-key.cred`
(another path goes in `SOPS_KEY_LOADER_CREDENTIAL`, another name in
`SOPS_KEY_LOADER_CREDENTIAL_NAME`, each set in both the shell and `~/.config/environment.d/`), and
make sure `SOPS_AGE_KEY_FILE` reaches both. Without the credential the unit fails, visibly, at
login and every new shell prints the loader's one-line error. `docs/reference/private-layer.md`,
"Tool configuration", has the row.

### A suite checks the installed mise at every apply where mise is active, and the mise binary keys every suite's cache

Nothing to do on adopting it. `tests/test-mise-installed.py` runs at every apply (Nx never caches it)
and is skipped, naming the path, unless the base's drop-in `~/.config/mise/conf.d/10-base.toml` is
deployed, which happens only on a machine whose chezmoi data sets `miseActive`. Where it runs, it
checks the installed mise in scratch data, state and cache directories under the machine's own mise
configuration: a pin resolves through its shim, a missing version fails where the drop-ins set
`auto_install = false` and `not_found_system_fallback = false`, an untrusted config is refused, a
dependency's config under `ignored_config_paths` is ignored, a SOPS file decrypts into a process with
a throwaway age key (on macOS also through the external `sops` with `SOPS_AGE_KEY_CMD`), and no age
key sits at a default key path. Each check also runs against a planted defect in every run and must
catch it. An active machine needs `mise`, `sops` and `age-keygen` on PATH, or the suite fails.

A new seam, `~/.dotlocal/mise/required-files`: the files a domain's mise setup needs, one per line;
one that is missing fails the suite and the apply (`docs/reference/private-layer.md`, "mise checks").

Every suite's Nx cache key now also holds a checksum of the `mise` binary on PATH (`cksum`), so a
cached pass does not replay after a package update moves mise. Not `mise --version`, which checks
for a newer release over the network and reports it on stderr, so its output changes from run to
run. The first apply after this one runs every suite, since every key changed.

### The apply ledger records when a post-apply run starts

Nothing to do on adopting it. `tests/post-apply.sh`'s run now appends a `post-start` event before its
first suite, and `apply-status` prints `post-apply running since <time> (<N> min)` for a run with no
result yet, or `post-apply did not finish` once a later apply began first; `--json` carries it as
`post_run`. A private layer's own ledger reader that rejects an event name it does not know needs to
accept `post-start`.

### The base's own gates run uv offline

Nothing to do on adopting it. `tests/run-all.sh` (so the commit gate and `tests/land-gate.sh`) and
the apply hooks' Nx runs now set `UV_OFFLINE=1` unless the caller set `UV_OFFLINE`, so a
`uv run --script` suite reads its pinned packages from uv's cache and fetches nothing. The new
`tests/seed-uv-cache.py` fills that cache with the network, and both apply hooks run it first, so
every apply refreshes it. On a machine that has not applied since, run it once by hand before
running a suite where there is no network.

### `hook-launcher`: the spelling hooks run through it

Nothing to do on adopting it; an apply deploys the tool and the two changed hook commands together.
The global `us-spelling-pre-commit` and `us-spelling-commit-msg` hooks now run
`hook-launcher "$HOME/.local/bin/us-spelling-lint" ...` instead of the tool directly. The launcher
takes mise's shim directory from `DOTFILES_MISE_SHIMS`, which the base exports only where
`miseActive` is true; where it is unset, or the directory it names is not on `PATH`, nothing
changes. Where that directory is on `PATH` and mise's `python3` starts, each hook
costs one extra `python3` start. Where mise's `python3` will not start in the repository (an
untrusted `mise.toml`, a config that does not parse, a Python release not installed, a SOPS file
whose key is not loaded), the hook used to refuse every commit there; now it takes mise's shim
directory off `PATH`, prints one stderr line per hook naming the fix, and runs the tool on the
machine's Python, its exit status passed through, so a British spelling still refuses the commit.
The launcher is shell on purpose (`tests/shell-allowlist.txt`).

### `fleet-canonicals`: no launch over SSH on macOS, and a launch fragment (a new optional seam)

On macOS, `up`, `refresh` and `resume` now refuse while `SSH_CONNECTION` is set, because an SSH
login cannot read the login Keychain and a Claude Code daemon it starts passes that on to every
background session after it. Start sessions there from a terminal at the Mac, or queue them with
`fleet-canonicals request` for the request runner's LaunchAgent. `refresh` refuses before it stops
anything. Linux is unchanged.

A domain may now supply `~/.dotlocal/fleet-canonicals/launch.env`, `KEY=VALUE` lines the tool
exports into the environment it starts `claude` in, read only when `SSH_CONNECTION` is unset; a
malformed line refuses the launch. Nothing to do without one; format and caveats in
`docs/reference/private-layer.md`, "Session launches". `FLEET_MANAGERNAME_CMD` is a hook for a
launchd-domain check on macOS that runs nothing unless set.

### `bootstrap-mac.sh` and `wt-bootstrap` follow `miseActive`

Nothing to do; a machine that has not switched to mise sees no change. Both read `miseActive` from
the `[data]` of the generated base chezmoi config, and absent or false means not switched. On a
switched machine, `bootstrap-mac.sh`'s Node stage runs `mise install` (the global default the mise
drop-ins name) and `mise install node@<.nvmrc>` from `$HOME`, instead of fnm; a new machine has no
config yet when that stage runs, so it takes the fnm path until switched. `wt-bootstrap` asks mise
which of a new worktree's pinned versions are not installed and reports them in one line naming
`mise install`, never installing them; the report does not change its exit status.
`bootstrap-mac.sh` also takes stage names (`sh bootstrap-mac.sh node`) to run only those stages.

## 2026-11-16

### A new skill: `hermetic-gates`

Nothing to do on adopting it; an apply deploys it. A gate, test suite or timed run takes no network
access, and only explicit cache-filling steps reach a package registry: why, and how to run a
package-manager workspace's checks offline. `test-independence` points to it.

### `claude-usage-override`: one temporary override for every usage throttle (ACTION, a private layer with its own)

A new tool. `claude-usage-override set --until <ISO 8601 time with zone> --reason <text>` writes
`${XDG_STATE_HOME:-~/.local/state}/claude-usage/override`; `status [--json]` is the one reader every
usage throttle shares (exit 0 active, 1 none or expired, 3 malformed); `clear` ends one early. While
it is active, the throttles this machine runs on its own stand down; at the expiry they return by
themselves, because every reader compares the expiry with the clock, so nothing needs cleaning up.
`set` refuses an expiry in the past, one without a zone, an empty reason and an expiry more than 21
days ahead, and the reader refuses a file whose expiry is more than 21 days after it was set: three
weekly windows is room to run to the limit, reset, and run again, and anything longer belongs in
each tool's own configuration. A missing, unreadable or malformed file, or a reader that cannot
run, means not active. The service's own limit at 100% is not affected.

**What reads usage state, and what each does now** (enumerated by listing `private_dot_local/bin/`,
`dot_claude/` and its skills, `docs/`, then a case-insensitive search for usage, ramp-down, 7d,
seven_day, weekly, pace, threshold, USAGE_, rate_limit and percent, gitignore-aware and with `-uu`;
the `-uu` pass added only `node_modules/`, `.nx/` and `.pytest_cache/` files and a linked worktree):

- `fleet-canonicals-queue` (`serve-requests`): the `usage` check, which refuses `up`, `refresh`,
  `resume` and `init` at `request-usage-threshold` (85) of the 7-day window, is not applied while
  the override is active; the served request's result file and audit line carry a `usage_override`
  note. Every other check is unchanged. An expired or malformed override is named in the refusal.
- `fleet-canonicals` `wait-for-reset` and `resume-at`: read the reset times to wait for, and throttle
  nothing; unchanged.
- `statusline-command.sh`: renders the usage windows and hands the payload to a domain's recorder,
  if one is installed; display only. It now adds `· override to <day time>` to the usage segment
  while an override is active, and `· override invalid` for a malformed one, calling the reader
  only when the override file exists.
- `claude-usage-report`: reports the weekly-limit history; unchanged.
- `fleet-slot`, `fleet-wait` and the queue's session-name lookup read the per-session usage files
  for a session's name only; unchanged.
- Skills `parking-and-handoff` (a usage threshold as a reason to checkpoint) and
  `canonical-takeover` (the queue's 85% refusal) now name the override and how to check it; so do
  `docs/reference/fleet-sessions.md` and `fleet-canonicals --help`.

**ACTION, in a private layer that ships its own usage throttles** (a ramp-down hook, a pacing
advisory, a spawn gate): have each one consult `claude-usage-override status` before acting, so one
override stands all of them down (`docs/reference/private-layer.md`, "Usage throttles"). A layer
with none has nothing to do.

## 2026-11-15

### `fleet-wait`: a second heartbeat for the same session is refused

A `fleet-wait` (not `--once`) now writes a record under the fleet state directory's `heartbeats/`,
keyed by the session name (resolved as `fleet-slot` resolves who ran a command), and holds an
exclusive flock on it until it exits. A second wait for the same session finds the lock held, prints
`fleet-wait: REFUSED: ...` to stderr, writes nothing and exits 2; exit 0 still means a wake. Liveness
is the lock, not a pid (which a sandboxed command cannot check) and not a clock: the kernel frees
the lock on any death, SIGKILL included, so a stopped heartbeat can be replaced at once. A leftover
record after a kill is harmless. `fleet-wait --armed [--json]` lists the live records and, apart,
the stale ones. A session with no resolvable name gets a per-process key, so two such sessions are
not told apart. No action needed.

### `launchagent-status`: LaunchAgents that are deployed but not loaded (macOS)

A new tool, `launchagent-status [--dir DIR] [--problems] [--json]`. launchd loads every plist in
`~/Library/LaunchAgents` at the next graphical login, not at once, so a deployed agent can sit
unloaded with nothing saying so. The tool compares the directory with launchd and reports each agent
as loaded, `NOT-LOADED`, `loaded-elsewhere`, disabled or unreadable; exit 1 on a problem, 3 when it
cannot tell (not macOS, or the gui domain is unreadable). It does not detect a loaded agent that runs
a stale copy of a changed plist. On a Mac, `apply-status` (bare or `status`, and `--json`) now ends
with an `agents` line from it, report only, exit codes unchanged; on Linux nothing changes. No action
needed; a Mac gets the tool at its next apply.

### `canonicalLaunchSettings`: a seat's own Claude Code settings, merged at launch

A new fleet-record key. A canonical may declare `canonicalLaunchSettings: <path>`, relative to
`${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}`, naming a JSON file in settings.json's shape. Every launch
`fleet-canonicals` composes (up, refresh, resume and the request runner) deep-merges it into the
`--settings` JSON it passes, keeping its own `env.CLAUDE_CODE_TMPDIR`. A declared file that is missing,
is not a JSON object, or sets `env.CLAUDE_CODE_TMPDIR` refuses the launch, and `refresh` refuses
before it stops the old session. A seat that declares nothing launches exactly as before. Lists merge
across Claude Code's settings scopes, so such a file narrows a seat by denying, not by listing less.
`fleet-decl --check` reports `[canonicalLaunchSettings-value]` for a bad path. Nothing to do on a
machine whose record declares none.

### macOS: a tmux server started in the Aqua session (ACTION, once per Mac)

A new LaunchAgent, `~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`, runs the tmux server as
`tmux -D` under launchd from login, in the Aqua session. Panes of a server first started over SSH run in
the Background session, where nothing can show a consent dialog or read the login Keychain; with the
server started here, `tmux` over SSH attaches to it and its panes stay in Aqua. The base deploys it but
does not load it. At the Mac's screen, after saving the work in any open tmux session (this ends the
running server): `tmux kill-server; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.tmux-server.plist`.
Then `launchctl managername` in a new pane prints `Aqua`. Linux is unaffected.

### Two new skills: `test-independence` and `visual-baselines`

Nothing to do on adopting them; an apply deploys them. `test-independence` (no test depends on another test or
on run order) and `visual-baselines` (keeping visual-regression screenshot baselines from bloating git history:
batch commits, a commit-path size guard, per-section images, measuring growth, and what Git LFS needs first).
`visual-baselines` reads a domain half at `~/.dotlocal/skills/visual-baselines.md` where the private layer
supplies one; without it the generic skill stands alone.

### The apply leaves a ledger: `apply-status`, a kept refusal report, an alert on refusal

Nothing to do on adopting it; the hook paths are unchanged, so no `chezmoi init` is needed for the
base. The base's two apply hooks (`tests/apply-suites.py`) now append one line per event to
`~/.local/state/dotfiles/apply.log` through the new `apply-status` tool (`start`, `skipped`,
`refused`, `deployed`, `post-pass`, `post-FAIL`, each with the source head), so a session can learn
what an apply did on a machine without anyone pasting the terminal. `apply-status` shows this
machine's latest apply per instance; `apply-status wait --since <time>` blocks until both instances
deployed (exit 0), one was refused (1) or it timed out (3).
A refused apply's report moves from the temp directory to `~/.local/state/dotfiles/pre-apply-<time>.log`
(newest 5 kept), and the alert hook (`~/.config/dotfiles/alert`) is now also called on a refusal,
with a message beginning `dotfiles pre-apply: apply REFUSED: `. The first apply that ships this uses
the source copy of the tool, so it works before the tool is installed. A private layer may append its
own `start` and `deployed` lines with `apply-status append --hook`; its hooks never need to refuse.
A `chezmoi apply -n` preview and a hook script run by hand are recorded as `dry-run` and `by-hand`
and ignored by `apply-status` and `wait`. The alert hook is started detached, so a slow notifier
never holds up a refused apply. `wait --since` needs a time with a zone (`Z`, `+HH:MM` or epoch).

### `lint-tasknames`: fixture directories are skipped, and `validate` is faulted only on evidence

Nothing to do on adopting it. Directories named `fixture`, `fixtures` or `__fixtures__`, or starting
`fixture-` or `fixture_`, are no longer walked: a build file there is input a test hands to the code
under test, so its names are not the repository's tasks, and renaming them would change what the test
measures. The header counts the skipped directories, so the skip never reads as coverage. The triad
rule for `validate` no longer fires when a task's own body shows no live target, which faulted every
`validate` that hands off to a runner script; it now fires only when the body inspects the machine
with nothing live in sight, the same positive-evidence rule `check` and `verify` follow.

### `lint-tasknames`: an allowance file for names an upstream tool dictates

Nothing to do on adopting it; with no allowance file every run says `allowances: none` in its header
and behaves as before. A domain may now list names that mirror an upstream tool's subcommands in ONE
file, `~/.dotlocal/lint-tasknames/allowances.toml` (or `$LINT_TASKNAMES_ALLOWANCES`), one
`[[allowance]]` table each with `repo` (the manifest project name), optional `path`, `mirror`,
`surface`, `names` and `reason`; `docs/reference/private-layer.md` has the schema. A covered name is
INFO instead of WARN; a colon or a triad misuse stays an ERROR; an allowance that names no current
task is a stale WARN, and a `--fleet` run reports one whose repository the fleet lacks.

Under `--strict` each surface is run, and it must be the mirrored tool itself (first word equal to
`mirror`, no slash): no shell, stdin closed, `NO_COLOR=1`, 10 seconds, 1 MiB of output, ANSI stripped,
every name a whole word in stdout or stderr. A name merely mentioned in the tool's prose passes, so the
writer's review stays the control. A worktree or subdirectory run is matched to its main checkout by
git, `.worktrees` is no longer linted as part of a repository, and a manifest entry the reader cannot
parse is exit 2 rather than misattributed. A malformed file, a `path` not normalized, or a
non-numeric `LINT_TASKNAMES_SURFACE_TIMEOUT` or `LINT_TASKNAMES_SURFACE_MAX_BYTES` is exit 2.

### `prose-lint`: a repository's mechanical prose rules as a gate

Nothing to do on adopting it; a repository without a `.prose-lint.toml` is checked against nothing,
and the tool says so on stderr and exits 0. It is the words-level sibling of `doc-lint`: pattern rules
(a regex per line of prose, with message, optional corpus and context exemptions, and the source sets
and paths it applies to), three structural checks (a contrastive-phrase count per file, runs of
clipped sentences, paired unescaped dollar signs in a paragraph), report-only rules shown with
`--report`, and reviewed known exceptions. Everything repository-specific lives in the repository's
own TOML config (`--config`, `$PROSE_LINT_CONFIG`, else `.prose-lint.toml` at the root); a bad or
mistyped key, an unreadable file or frontmatter that is not YAML is exit 2, naming the key or path. Frontmatter is read with PyYAML, pinned in the tool's `uv` header,
so it needs `uv` and a first run that can fetch the package.

## 2026-11-14

### `register-lint --citations`: do the ids a repository cites resolve to register entries

Nothing to do on adopting it; without the flag the tool behaves as before. `register-lint
[register-dir] --citations [paths...]` checks citations instead of entry shape: every id of the
register's own prefix (read from the entry filenames, never configured) cited in `AGENTS.md`,
`CLAUDE.md`, `docs/reference/`, `.claude/rules/` and the register's own entries, or in the paths
given, must name an entry. The padded id, the short id and a bare `#NN` all count. It also refuses an
id defined twice, an id in both the open and closed directories, and an entry file off the register's
width, and it fails on a register with no entries or a run that scans no citation. A repository that
carries its own copy of such a gate can drop it for this.

### `loop-time`: `run-group`, a pressure series in every record, `report --percentile`

Nothing to do on adopting it; results files written before it read as before. `run-group <decl>
--loops a,a,b` times several loops at once from a barrier, each in its own scratch directory; its
records share a `group` id and are marked `concurrent`. Every record gains a `pressure` series
(peak, median, p90 and min of CPU, I/O and memory pressure and load, read about once a second) and
an `io_baseline`; both are recorded only, no guard reads them. On macOS, which has no pressure
files, CPU busy and free memory stand in, with no I/O numbers. `report --percentile 90` adds a
nearest-rank percentile per cell. `cpu_seconds` is now each command's own (read from `wait4`), which
matters only once samples overlap.

---

## 2026-11-12

### The global gitignore defaults for local agent settings match at any depth

The skeleton's defaults `.claude/settings.local.json` and `.claude/*.local.json` are now
`**/.claude/settings.local.json` and `**/.claude/*.local.json`. A pattern with a slash in it is
anchored to the repository root, so a directory's own `.claude/` inside a repository was not
covered. Claude Code then appended the `**/` form to the global ignore file itself, and the next
apply removed it again.

**ACTION, in the private overlay:** in `dot_gitignore_global`, replace those two lines with the `**/`
forms, then apply. Until then `overlay-doctor` reports both as `MISSING`.

### `fleet-wait`: a heartbeat for a coordinating session with no cron or `/loop`

New tool. `fleet-wait --heartbeat 30m`, run through the Bash tool's background mode, exits at the
earliest of the deadline or a fleet change since it started, and the exit wakes its session. Skill
`fleet-messaging` ("Staying awake") says how the hub arms it; `fleet-wait --help` lists the events.
It reads only files other tools already write. Nothing to do on adopting it. A seat-missing or
stale-snapshot event needs the snapshot timer running (`fleet-canonicals-snapshot`).

### The session snapshot reads the fleet record in bulk; two LaunchAgents leave Background

`fleet-canonicals snapshot` named its seats by asking `fleet-decl` about one seat at a time, twice a
pass: 1 + 2N `fleet-decl` runs and N `hostname` runs, each `fleet-decl` several `yq` processes. On a
work machine with 29 seats a pass took about 15 s under load, and the snapshot LaunchAgent took 31 s
to 169 s against a 45 s `snapshot-max-age`, so `status`, `up` and the request runner refused on a
stale snapshot. It now reads the record four times a pass, whatever the seat count, and reads
Claude Code's pid records once rather than once per seat. The request runner's fleet rate limit
counts the seats the same way. The seats named are unchanged: the same test, in the record's order.

`fleet-decl` gains `--values-list <key>`: `<project><TAB><item>` for each item of every project's
`<key>` sequence. `--values` cannot serve a sequence, since it prints the list as YAML gives it.

**ACTION, on each Mac that loaded them, after the apply:** the `fleet-canonicals-snapshot` and
`fleet-canonicals-requests` LaunchAgents now declare `ProcessType` `Standard`. macOS throttles a
`Background` job hard: the same snapshot took 5.31 s from a terminal. An apply rewrites the plist
file, but the agent loaded by hand keeps its old settings until it is loaded again, from a terminal:

```sh
for a in fleet-canonicals-snapshot fleet-canonicals-requests; do
  launchctl bootout "gui/$(id -u)/local.dotfiles.$a" \
    && launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/local.dotfiles.$a.plist
done
```

A Mac that never loaded one leaves it unloaded: `bootout` fails for it and its `bootstrap` is skipped.
The `machine-snapshot` agent stays at `Background`, with low-priority I/O, on purpose: it must not add
to the load it measures. An SSH shell on the Mac works as the terminal here (measured on a Mac, 2026-11-12).

**Check it took**, with `machine-snapshot` as the control that is still `Background`:

```sh
for a in fleet-canonicals-snapshot machine-snapshot; do
  printf '%s: ' "$a"; launchctl print "gui/$(id -u)/local.dotfiles.$a" | grep 'spawn type'
done
```

A reloaded agent reads `spawn type = daemon (3)`, and the control `background (5)`. An agent still
reading `background (5)` was not reloaded. Measured on a Mac, 2026-11-12.

## 2026-11-11

### The apply runs its suites through Nx; the hand-built pass records are retired

`tests/pre-apply.sh` now runs every suite through Nx (`nx run-many -t test`, by way of the new
`tests/apply-suites.py`) and aborts the apply on a failure, as before. Nx replays a suite from its
cache when the suite's inputs did not change since it last passed on this machine, and runs every
suite whose inputs did. A suite's inputs are its `tests/coverage.map` paths, the shared core, the
tool versions it runs through, and `SANDBOX_RUNTIME`, which Claude Code sets in a sandboxed command:
a pass recorded inside a session's sandbox therefore never replays in a terminal, nor the reverse.
This replaces three records the pre hook kept or read: the full-pass ledger and the selection
against it, the same-tree skip, and the commit gate's pass credit (the gate no longer writes one).
`tests/post-apply.sh` runs every suite through Nx with `--skip-nx-cache`, detached, and alerts and
writes `post-apply.last` as before; it no longer records a pass.

What an apply needs now: **Node at the version `.nvmrc` pins (26.13.0).** With `fnm` on PATH every
Node command runs as `fnm exec --using=<pin>`; without fnm, a `node` on PATH of the pin's major is
used. Anything else refuses the apply with a line naming the fix. Before the suites, `npm ci` runs
only when `node_modules` does not hold what `package-lock.json` names (the first apply in a checkout,
or after a lockfile change); it reaches the npm registry, or the mirror the machine's own npm
configuration names, and its failure refuses the apply.

What the apply prints: one line as the run starts (the Node used, and whether `npm ci` ran or was
skipped) and Nx's summary on a pass, including how many suites were read from the cache. A failure
prints the same "apply ABORTED" block as before: the failing suites, the full log, a re-run command
per suite. `DOTFILES_SKIP_PRE_APPLY=1`, `DOTFILES_SKIP_POST_APPLY=1` and the skip while a suite tool
is missing are unchanged, and so are the hook paths, so the hooks need no `chezmoi init`. The apply
does warn "config file template has changed, run chezmoi init": this change edited a comment in
`.chezmoi.toml.tmpl`, and chezmoi compares the template's text, not what it renders to. `chezmoi init`
once clears the warning and changes nothing else, since every prompt in it is asked only once
(corrected 2026-11-12; this entry first said no `chezmoi init` was needed, without the warning). The
first apply on each machine runs every suite, since no pass is recorded under the new key yet.

**ACTION, on each machine, before the first apply of this change:** `fnm install 26.13.0`, then
check it with `fnm exec --using=26.13.0 node --version`. Without it that apply is refused, naming the
same command. A fresh Mac gets it from `bootstrap-mac.sh`, which now installs the pin.

**ACTION, optional, after that apply:** these files are no longer read or written, and can be
deleted (the first is under the base source's git directory; the others are under
`${XDG_STATE_HOME:-$HOME/.local/state}`):

- `~/.local/share/chezmoi/.git/pre-apply/passed`, and its directory `~/.local/share/chezmoi/.git/pre-apply/`
- `~/.local/state/dotfiles/pre-apply.history`
- `~/.local/state/dotfiles/pre-apply.last-profile.tsv`
- `~/.local/state/dotfiles/gate-passed`, where a terminal commit wrote one

`post-apply.last`, the `post-apply-*.log` files and `<git dir>/post-apply.lock` stay in use.

## 2026-11-10

### `kb project --domain` writes one capped `CLAUDE.local.md`

A domain's Tier-1 slice is now one file, `index/projections/domains/<slug>/CLAUDE.local.md`: a
generated header, a pointer line per record (name, description, `~`-anchored path), and the full text
only of records marked `inline: true` (a new optional, linted frontmatter field). It no longer writes
`AGENTS.md`, `CLAUDE.md` or `GEMINI.md` there; any left from an earlier run are ignored by the checks
and can be deleted. Two new `kb.toml` keys: `domain_projection_max_bytes` (the cap; `kb project
--domain` refuses to write over it) and `projection_path_root` (the path prefix; set it where a
commit gate checks the tree out elsewhere). Bare `kb project --check`, and so any commit gate that
runs it, now also refuses a stale or over-cap slice for every domain directory present.

### `fleet-repo link`: a project's private knowledge, loaded through a `CLAUDE.local.md` symlink

A manifest project may declare `kbDomain: <slug>` (shape checked by `fleet-decl --check`, which also
learns `canonicalContext:`, a path to a knowledge-base record). `fleet-repo link [<project>...]` makes
`<repo root>/CLAUDE.local.md` a symlink to that domain's projection under the kb root, adds the name to
the clone's `.git/info/exclude`, and only reports (exit 1) a regular file, a link to elsewhere, a
dangling link or a domain the kb config does not list. `fleet-repo clone` and `update` run it for their
project and never fail on it. A private layer that wants every machine to converge calls
`fleet-repo link` (no name: all declaring projects) from its apply; the base needs nothing from you.

### Claude Code sessions run Nx with no daemon; `NX_SOCKET_DIR` is retired

The base's session `env` now sets `NX_DAEMON=false` and `NX_ISOLATE_PLUGINS=false`, and removes the
`NX_SOCKET_DIR` (`~/.nx/s`) an earlier apply wrote: the merge gained a retired-key list for that.
The shared socket directory let two workspaces' daemons break each other, and from Nx 24.0.3 no
socket directory passes inside the sandbox at all (skill `working-with-nx`, section 1). Nx in a
terminal is unchanged. A project that worked around either with its own per-checkout
`NX_SOCKET_DIR` can drop that after the apply.

### `fleet-slot wait`

Blocks until the timing slot is free (or the caller's) and, with `--load N`, the load is under N,
then runs a command: the wait for untimed heavy work, which never takes the slot.

### A session-state snapshot, written outside every sandbox

`fleet-canonicals snapshot` writes each seat's state (live, dead or unknown) to
`$FLEET_STATE/sessions.json` from `claude agents --json`, Claude Code's pid records and the daemon
roster. `status`, `up` and `clean` use a snapshot no older than `snapshot-max-age` (45 s): a seat it
reads as unknown shows `UNKNOWN (<why>)`, never `MISSING`, and `up` starts neither a live nor an
unknown seat. A stale snapshot makes them refuse; a missing one gives a note and the direct reads
these verbs made before. The request runner refuses while it is stale.

**ACTION.** Each machine's owner enables the timer once, from a terminal:
`systemctl --user enable --now fleet-canonicals-snapshot.timer` on Linux, or on macOS
`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-snapshot.plist`
(the `fleet-canonicals-snapshot.service` unit and the `local.dotfiles.fleet-canonicals-snapshot.plist`
LaunchAgent ship with the base, not enabled). Until it runs, nothing changes.

## 2026-11-09

### leak-guard: a domain may run it warn-only; a crash says so

`~/.dotlocal/git-leak-policy` takes an optional `mode=warn`: every finding and refusal is printed
("leak-guard: WARNED") and the commit or push goes through. No mode line, or `mode=enforce`,
refuses as before; any other value enforces and says so. `hook-doctor` reports such a machine as
WARN-ONLY, not DARK. Separately, a new-branch push to a remote holding a commit the clone lacks no
longer ends the guard silently, and any unexpected exit now prints
`leak-guard: internal error at line N (exit S), refused`.

### fleet-canonicals: init, and a fleet rate limit that scales

`fleet-canonicals init [--up] <name>` brings a never-launched seat to the point `up` accepts it: a
first-launch handoff from the record and its pointer. `request-limit-fleet` now defaults to `auto`,
max(10, 2 × the seats declared for the machine); a number in the config still wins. A machine with
more than five seats therefore allows more lifecycle requests per hour than before.

### One shape of apply-time testing on every OS: selected suites before, every suite after

`tests/pre-apply.sh` no longer runs every suite before each apply (about 4 minutes on Linux). It
runs only the suites `tests/select-suites.sh` selects for the paths that differ between the newest
tree in the pass ledger (`<git common dir>/pre-apply/passed`) and the working tree, and runs every
suite when no such tree is known. A failure aborts the apply **on every OS, macOS included**; the
macOS report-only clause is gone, and macOS now records and skips passed trees as Linux does. A
selected-only pass records nothing, since only a full pass proves a tree.

The new `tests/post-apply.sh`, wired as `[hooks.apply.post]`, returns at once and runs every suite
detached, one run at a time. A full pass on a clean tree is appended to the ledger; a failure calls
the alert hook (below) and either way `~/.local/state/dotfiles/post-apply.last` holds a one-line
result (time, tree, pass or FAIL, log path); the newest 5 logs stay beside it.
`DOTFILES_SKIP_POST_APPLY=1` skips it.

**ACTION.** Every machine runs `chezmoi init` once, so its generated config gains the post-apply
hook. A private layer may install an executable `~/.config/dotfiles/alert`; it is run with one
argument, a line naming the failing suites and the log. The base names no notification service, and
without the file a failure is still recorded in the status file.

### Claude Code sessions get `NX_SOCKET_DIR`, so Nx works in a sandbox again

`~/.claude/settings.json`'s `env` gains `NX_SOCKET_DIR` = `~/.nx/s` (the base's settings block, merged
into whatever `env` the live file and the private layer's fragment hold). Without it, once any
unsandboxed Nx run creates `/tmp/.nx/<uid>`, a sandboxed session's Nx can no longer place its plugin
sockets and every gate in a deep checkout fails ("Failed to load N Nx plugin(s): Attempted to open
socket that exceeds the maximum socket length"). Skill `working-with-nx`, section 1, has the detail.
**It helps only where the session's sandbox may write `~/.nx`**, which the shared Nx cache needs
anyway: a private layer that does not grant `~/.nx` in `sandbox.filesystem.allowWrite` should. A
new session has it; whether a running one picks up an `env` change without a restart is not
measured.

## 2026-11-08

### Catching up from 2026-11-06 in one pass: every ACTION through 2026-11-08, in order

A machine whose base predates the 2026-11-06 move of the standards into `~/.claude/standards/` has
the entries below, from here down to that one, to act on. This is the same set in the order to do
it; each step names the entry that explains it. Skill `dotfiles-update` has the general walk, which
this follows. The private-layer steps happen in that layer's repository, before either apply.

1. **Note where you are, pull both instances, regenerate the config.**
   `git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short`, then pull the base and
   the private layer, then `chezmoi init` once, so the generated config gains the pre-apply hook
   (2026-11-07, "The base's commit gate runs only the suites a commit can break"). Nothing new is
   required in the Brewfile since 2026-11-06; `uv` (already listed) is needed by `fleet-slot`,
   `loop-time`, `land` and the request queue.
2. **In the private layer, before applying:**
   - Remove any copy of the always-on rules the base now ships in `~/.claude/standards/` from the
     layer's own always-on context, such as `~/.dotlocal/claude/CLAUDE.md` (2026-11-06, ACTION).
   - Write `~/.config/fleet-canonicals/config` for the session fleet: `hub`, `handoffs`,
     `place-commit`, `stage-check`, and the queue's `request-any` and `never-touch` (both default
     to `director-canonical`) and `slot-arbiter`. Leave `slot-arbiter` unset to let the director
     arbitrate once the fleet record declares it, first come, first served until then (2026-11-08,
     "`fleet-slot` goes first come, first served"). `fleet-canonicals --help` lists its keys and
     defaults, `fleet-slot --help` the `slot-arbiter` key; `docs/reference/fleet-sessions.md` has the
     setup steps.
   - Declare the fleet's sessions in the fleet record (`canonical`, `canonicalLaunchDir`,
     `canonicalMachines`), the director among them.
   - For a repository hosting sessions started in its subdirectories: `claudeDirSettings` on its
     entry, one complete file per directory, and the repository ignoring each
     `<directory>/.claude/settings.json`. A directory session's grants go only in its own file.
     Claude Code reads the root's `.claude/settings.local.json` for every session in the
     repository and saves there an approval from any of them, so keep the root's
     `claudeLocalSettings` to what every session may have. `claude-project-settings check` (step 7)
     reports each permission rule in that root file, and any leftover
     `<directory>/.claude/settings.local.json`, as drift to resolve: a rule a seat needs is declared
     in that seat's own file, and each is removed from the root's (2026-11-08, `claudeDirSettings`,
     ACTION, "`claude-project-settings check` reports permission rules in a shared root file",
     ACTION, and "permission rules declarable in a directory's file").
   - Optionally, `ensureAllow` in the settings fragment for rules every machine should allow
     (2026-11-08, `ensureAllow`).
   - Optionally, the domain's always-on context budget in `~/.dotlocal/context-budget`
     (2026-11-08, "`context-footprint` takes a domain budget").
   - A clone whose integration branch is not its remote's default:
     `git config worktrunk.default-branch <branch>`, or `git-branch-gone` judges against the wrong
     branch and refuses (2026-11-08, `git-branch-gone`).
3. **Apply both instances,** `chezmoi apply` then `chezmoi-overlay apply`. Every suite runs first;
   on macOS a failing suite is reported and the apply goes ahead.
4. **On a work-domain machine, after the apply:** `rm ~/.local/bin/image-bump` if it exists
   (2026-11-08, "`image-bump` deploys in the personal domain only", ACTION).
   Where only some sessions should start on a bare `up`, set `autostart-default = false` in the
   `fleet-canonicals` config and `canonicalAutostart: true` on each always-on seat (2026-11-08,
   "on-demand seats"). On any machine that ran `loop-time` before, `rm -rf ~/.cache/loop-time`
   once no timing run is going (2026-11-08, "`loop-time`'s default scratch moves").
5. **After the apply, from a terminal, for the request runner** (2026-11-08,
   "`fleet-canonicals request` and `serve-requests`", ACTION):
   - Linux: `systemctl --user daemon-reload`, then
     `systemctl --user enable --now fleet-canonicals-requests.timer` if this machine serves requests.
   - macOS: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist`.
     Where a managed profile refuses it, run `fleet-canonicals serve-requests --loop` in a tmux pane
     instead (2026-11-08, `--loop`); it stops with the pane.
6. **Where no status line runs,** sessions cannot be named from its usage file. `fleet-slot` and
   `loop-time` fall back to `FLEET_SLOT_AS`, then the agents listing; set `FLEET_SLOT_AS` per session
   where the listing is unreadable, or pass `--slot-holder` (2026-11-08, "`fleet-slot` names its
   caller").
7. **Confirm:** `sh ~/.local/share/chezmoi/setup/overlay-doctor`, then `context-footprint` (the
   global context grew by about 50 KB on 2026-11-06), then `claude-context-probe` and
   `claude-context-probe --fleet` from an ordinary terminal, then, where the manifest declares
   project settings, `claude-project-settings check`, resolving each rule it reports (step 2).

New tools with nothing to configure, for reference: `fleet-slot`, `land`, `loop-time`,
`verify-task-io` (Linux only), `bing-webmaster`, `git-branch-gone` with the worktrunk alias
`wt done`, and skill `working-with-nx`. `fleet-canonicals status` has a fourth verdict,
`LIVE-UNLISTED`. A push to the publish remote is gated only in a clone that sets
`dotfiles.publishRemote`.

### `fleet-canonicals`: on-demand seats, `canonicalAutostart` and `autostart-default`

- A canonical no longer has to start on a bare `up`. Set `canonicalAutostart: false` on its
  fleet-record entry, or `autostart-default = false` in the `fleet-canonicals` config (default
  `true`), and a bare `up` and `resume-at` leave it down. `up <name>` starts any seat, and the new
  `up --all` starts every one. `status` shows a down on-demand seat as `off (on demand)`, not
  `MISSING`, and exits 0 for it. `fleet-decl --check` refuses a `canonicalAutostart` that is not an
  unquoted boolean. A machine that sets nothing behaves as before.
- To make a domain opt-in: `autostart-default = false` in its config, then `canonicalAutostart: true`
  on each seat that must always run.

### `loop-time`'s default scratch moves to `~/.cache/agent-scratch/loop-time`

- The old default, `~/.cache/loop-time`, was outside the one place under `~/.cache` an agent may
  delete, so a timing run's scratch (gigabytes of an Nx cache) was left for a person. The new root is
  deletable by the session and aged out by the scratch tmpfiles rule on Linux. `LOOP_TIME_SCRATCH`
  still overrides it.
- A machine that ran `loop-time` before keeps the old directory: remove `~/.cache/loop-time` by hand
  once no timing run is going.
- Skill `scratch-copies` and the scratch hook's stop message now say to clean only what a session
  created while subagents it dispatched still run, never by age or name pattern.

### `image-bump` deploys in the personal domain only — ACTION on a work-domain machine

- `.chezmoiignore` now leaves `~/.local/bin/image-bump` undeployed where `domain` is `work`. The tool
  stays in the base, since it is generic; its suites still run from the checkout on every machine.
- Ignoring stops future deploys only. **On a work-domain machine that already has it, remove it after
  the apply:** `rm ~/.local/bin/image-bump`.
- Its InRelease check now reads the signed text from `gpgv --output -` instead of a file gpgv is
  asked to write, and a gpgv that verifies but returns no text is refused (exit 4) rather than ending
  in a traceback. That was the `FileNotFoundError …/InRelease.text` seen with a newer GnuPG; verified
  on GnuPG 2.4.9 only.

### `fleet-canonicals`: a seat whose job went `done`, and a row stuck at `working`

- `claude agents --json` leaves out a session whose job state is `done` although its process runs,
  and a turn end sometimes writes no final state, so an idle session stays listed `working`.
- `refresh` and `down` now act on a `done` seat with a live process: the process is treated as the
  session, with the same self-refusal, handoff gate and worktree warning. `up` and `resume` still
  refuse it, as before.
- In `serve-requests`, a queued `refresh` or `down` for such a seat, and any request for a `working`
  row with no `waitingFor`, is served only when every live pid record for the session says `idle`
  and its transcript's last turn ended; otherwise it waits. A record saying `shell` (a background
  shell still running) is not idle.
- `fleet-canonicals-queue live-holders` prints the pid and session id as two more tab-separated fields.

### `context-footprint` takes a domain budget; `claude-context-probe` reports REFUSED

- `context-footprint` reads an optional `~/.dotlocal/context-budget`, one positive integer of tokens,
  as the domain's budget. `CONTEXT_BUDGET_TOKENS` still wins, and the default stays 25000. A
  malformed file is reported and the default used. A private layer may add the file; nothing breaks
  without it (`docs/reference/private-layer.md`, "Context budget").
- `claude-context-probe` reports a distinct `REFUSED` verdict when the model declines a probe prompt,
  with a line quoting the refusal; its session prompt is reworded. `--fleet` shows a failed
  `bg-launch` as `no (exit N: <first line of stderr>)`. Its suite no longer reads the machine's real
  managed settings, which made four hook rows fail on a managed machine.

### Smaller changes

- `~/.claude/settings.json`: the base declares `awaySummaryEnabled: false`, so the idle recap is off
  on every machine.
- `claude-worktree-hook` refuses `wt remove` without `--foreground` in a session: a background removal
  moves the worktree into worktrunk's trash and deletes it from a detached process that the end of
  the command can kill, leaving the trash full. Empty an existing `.git/wt/trash` by deleting the whole
  directory once no entry is a worktree `git worktree list` still names.
- `fleet-slot`'s description says which work needs the slot is the domain's practice: a timed sample
  always; gates and builds as the domain decides, since the commit gate and `land check` only warn.
- `test-overlay-doctor.sh` stubs the domain for its Tier W cases, which failed on a work machine.

### `fleet-canonicals`: Remote Control at launch, `remote-control` and `canonicalRemoteControl`

- A new `fleet-canonicals` config key, `remote-control = true|false` (default false), and a
  per-canonical override in the fleet record, `canonicalRemoteControl: true|false`. When on, `up`,
  `refresh` and `resume --fork` launch the canonical with `--remote-control <name>`, so it is
  reachable from the Claude app under its own name. A queued `resume` runs `claude respawn <id>`,
  which takes no other argument; whether a respawned session keeps Remote Control is unmeasured.
  Nothing changes for a layer that sets neither. `fleet-decl --check` refuses a
  `canonicalRemoteControl` that is not an unquoted boolean.
- `fleet-decl --canonical` now prints a declared `false` (exit 0) instead of reading it as not
  declared; an absent key is still exit 1.

### `claude-project-settings`: permission rules declarable in a directory's file

- A `claudeDirSettings` file, the one merged into `<directory>/.claude/settings.json`, may now hold
  `permissions.allow`, `.ask` and `.deny` lists, so a seat that needs a rule every time carries it
  in its own file. An allow rule that grants a whole tool (a bare name such as `Bash`, or `Bash(*)`,
  `Bash(:*)`, `Bash()`) or names `~/.ssh`, `~/.gnupg` or `~/.claude` is refused. The root's
  `claudeLocalSettings` file still takes no permission rules: Claude Code saves approvals into the
  same arrays there, and that file reaches every session. `validate --seat <file>` checks a
  directory's file by hand; `validate` with no file applies each file's own rules. Nothing changes
  for a layer that declares no rules. Each rule declared is a change to that session's permissions,
  approved by a person rule by rule.

### `claude-project-settings check` reports permission rules in a shared root file — ACTION

- Claude Code's rule, the same on every machine (v2.1.211 and later): a repository root's
  `.claude/settings.local.json` is read by every session in the repository, wherever it started, and
  a "Yes, and don't ask again" approval from any of them is saved there. In a repository whose
  sessions start in subdirectories, one session's approval therefore reaches all of them unseen.
- For a project that declares `claudeDirSettings`, `check` now reports, as drift (exit 1), each
  permission rule (`permissions.allow`, `.ask`, `.deny` entries) in the root's live
  `settings.local.json`, naming it, and each `<directory>/.claude/settings.local.json` in a declared
  directory: a file from before v2.1.211 that Claude Code still reads for a session started there.
  `apply` is unchanged and removes nothing. The resolution is to remove the rule from the root file,
  first declaring it in a seat's own file if that seat needs it (the entry above). A project without
  `claudeDirSettings` sees no change. The header (`--help`), skill `claude-config-layers` (§5a),
  `docs/reference/private-layer.md` and `docs/reference/fleet-sessions.md` state the two-file rule.
- **ACTION, for a layer with `claudeDirSettings`:** keep the root's `claudeLocalSettings` to what
  every session in the repository may have, with each directory's grants in its own file. Run
  `claude-project-settings check` after the apply, declare in a seat's own file any rule it reports
  that the seat needs, remove each from the root's `settings.local.json`, and move a leftover directory `settings.local.json`'s sandbox grants
  into that directory's declared file before deleting it.

### `fleet-canonicals serve-requests --loop`: the request runner as a long-lived process

- `fleet-canonicals serve-requests --loop [--interval SECONDS]` serves the queue, then again every
  `SECONDS` (default 60) until SIGINT or SIGTERM, which end it with status 0 between passes. Each
  pass prints what a one-shot run prints; a pass that fails is reported on stderr and the loop goes
  on. It is the fallback for a Mac whose managed profile refuses to load the LaunchAgent: run it in a
  tmux pane. Without `--loop` nothing changes, and `--interval` alone is a usage error. Nothing to
  change in a private layer.

### `claude-project-settings` writes settings for sessions started in a subdirectory: `claudeDirSettings` — ACTION

- A manifest entry may now map directories inside its repository to settings files:
  `claudeDirSettings: {<directory>: <file>}`, the directory relative to the entry's `path`, the file
  under the same closed rules as `claudeLocalSettings`. `apply` merges each into
  `<directory>/.claude/settings.json` by the same rule (declared keys win, an array replaces the live
  one), because Claude Code (v2.1.211 and later) reads `settings.local.json` only at the repository
  root and `settings.json` only from the session's starting directory. Each file is that
  directory's complete declaration; nothing is shared or inherited by the tool, so a grant every
  directory needs is written in each. A directory that is absolute, `.`, holds a `.` or `..` segment,
  or resolves outside the repository is refused, as is a `settings.json` git tracks. `fleet-decl`
  gains `--entry-map <project> <key>`, and `--check` accepts `claudeDirSettings` and reports
  `[claudeDirSettings-value]` for a malformed one. A manifest using only `claudeLocalSettings` sees
  no change.
- **ACTION, for a layer with a session started in a subdirectory of a repository:** declare
  `claudeDirSettings` on the repository's entry, one file per directory under
  `dot_dotlocal/claude/projects/`, listing every grant that directory's session needs. Make the
  hosting repository ignore each `<directory>/.claude/settings.json` (the tool refuses a tracked
  one). The opt-in trigger already hashes every file in that directory; `overlay-doctor` now also
  requires the trigger for a manifest that declares only `claudeDirSettings`. Note that the root's
  `.claude/settings.local.json`, from `claudeLocalSettings` or from approvals Claude Code saves,
  still applies to every session in the repository, subdirectories included.

### `fleet-slot` goes first come, first served until a director is declared

- The director seat is standard, and `director-canonical` stays the default of `request-any`,
  `never-touch` and `slot-arbiter`, but no tool may wait on a director that does not exist yet.
  `fleet-slot` now counts the default arbiter only once the fleet record declares
  `director-canonical` for this machine. With no arbiter (that, an unreadable record, or
  `slot-arbiter =` set empty) a request on a free slot takes it, and a release passes the slot to
  the next in the queue; each such grant is recorded `first-come`, `grant` is refused, and `status`
  prints an `arbiter` line saying which applies. Before, a request on such a machine stayed queued
  for good. An explicit `slot-arbiter` is used as written, so a private layer that sets it sees no
  change. `fleet-canonicals` and its request queue already acted only on declared canonicals; the
  skills `parking-and-handoff`, `fleet-messaging`, `canonical-takeover` and
  `docs/reference/fleet-sessions.md` ("Before a director runs") now say what applies until a
  director runs. Nothing to change in a private layer.

### `fleet-slot` names its caller without the status line

- `fleet-slot check` (no holder) read the calling session only from the status line's usage file,
  so on a machine where the status line is not allowed it treated a held slot as someone else's, and
  `loop-time run` then refused even the holder. It now falls back to `FLEET_SLOT_AS` (set it in the
  session's environment to name the session), then to the agents listing, which it asks only when
  the slot is held. `loop-time`'s records now carry the holder's name for an `own` slot found this
  way. A holder named by argument (`fleet-slot check NAME`, `loop-time run --slot-holder NAME`) works
  as before. Nothing to change; a launch may set `FLEET_SLOT_AS` per session where the listing is
  unavailable.

### The settings fragment may ensure allow rules: `ensureAllow`

- `~/.claude/settings.json`'s `modify_` script reads a new fragment key, `"ensureAllow": [rule, ...]`.
  Each rule missing from `permissions.allow` is appended and nothing is removed, so the grants the
  app accretes survive; `permissions.allow` itself is still never declared. A private layer that
  wants a rule on every machine lists it there. Nothing to change otherwise.

### The request queue refreshes a stopped session still listed `blocked`, once it parked

- After an idle stop, a session whose last turn asked its human something stays in the live
  listing as `blocked`, with no process behind it, and every verb read it as running. A queued
  `down` or `refresh` is now served for it when no live pid record holds the name, the daemon roster
  (`~/.claude/daemon/roster.json`) lists no worker for it, and its handoff pointer names a placed
  file recorded after it started. Anything else still waits. Nothing to change in a private layer.

### `git-branch-gone` and `wt done`: a merged branch leaves the remotes too

- New tool `~/.local/bin/git-branch-gone <branch> [--delete]`. It deletes a branch from each remote
  only after proving that remote's own tip is in the clone's integration branch, then confirms the
  deletion with `ls-remote`. Without `--delete` it reports and changes nothing. A clone whose
  integration branch is not its remote's default sets `git config worktrunk.default-branch <branch>`
  (as `wt config state default-branch set` does), or the tool judges against the wrong branch and
  refuses.
- New worktrunk alias in the generated user config, `wt done <branch>`: `wt remove`, then
  `git-branch-gone --delete`. It is for a person at a terminal; an agent runs the two commands. No
  remove hook deletes a remote branch. Nothing to change in a private layer.

### `fleet-slot`: the timing slot in a file every session can read; `loop-time run` refuses while another session holds it

- New tool `~/.local/bin/fleet-slot`. Sessions sharing a machine take turns at heavy work: `request`
  joins the queue, an arbiter `grant`s the slot, the holder `release`s it; `status` shows the holder,
  how far overdue (a slot is never released automatically), the queue and the last slots; `check`
  says whether the slot is free or yours. It decides and sends nothing. State is under the fleet
  state directory (`~/.local/state/fleet-canonicals/slot/` by default), which sessions that use
  `fleet-canonicals request` can already write.
- **`loop-time run` now refuses (exit 6) while another session holds the slot**, before anything
  runs and before each sample, and every record carries a `slot` field. `--ignore-slot` measures
  anyway and the records say so. On a machine where nobody uses the slot it is always free, so
  nothing changes there.
- `land check` and the commit gate `install-test-gate` writes warn, never refuse, when another
  session holds the slot. A gate already installed picks the warning up when it is regenerated (the
  base's own on apply; a layer's when its installer runs again).
- **ACTION**, only where sessions take turns: name who may grant with `slot-arbiter = <names>` in
  `~/.config/fleet-canonicals/config` (default `director-canonical`). Someone granting from a
  terminal, outside any named session, passes `--as <name>`, and that name must be on the list.

### A push to the publish remote runs `setup/publish-check` first

- The base now tracks `.githooks/pre-push`, which the fleet's `run-repo-gates` hook runs. A push to
  the remote `git config dotfiles.publishRemote` names (by name or URL) runs `setup/publish-check`,
  the full suite set included, and is refused unless it passes; only `main` from `HEAD` is published.
  Every other push, the forge's included, is not gated. Nothing to change in a private layer; a
  clone with no `dotfiles.publishRemote` is never gated.

### On macOS, `claude-scratch-hook` now acts

- It required a session's scratch root to sit directly under the literal `/tmp`, after resolving
  symlinks; macOS resolves `/tmp` to `/private/tmp`, so on a Mac it never removed or measured
  anything. It now compares against `/tmp` resolved the same way, so a Mac's session scratch roots
  (`/tmp/c-*`) are measured and removed at session end as on Linux. Nothing to change in a private
  layer.

### `DOTFILES_SKIP_PRE_APPLY=1` skips the pre-apply suite run, loudly

- For the apply a suite depends on (a tool or configuration only that apply deploys), where the run
  could not pass first: `DOTFILES_SKIP_PRE_APPLY=1 chezmoi apply`. It prints that it skipped; the
  next apply runs every suite again. Nothing to change in a private layer.

### `fleet-canonicals request` and `serve-requests`: a sandboxed session asks for a lifecycle action, a runner outside the sandbox checks and runs it

- `fleet-canonicals request <up|down|refresh|resume> <name> --reason <text> [--as <requester>]`
  writes one request into `~/.local/state/fleet-canonicals/requests/` and runs nothing. It refuses
  `--force` and `--stub`, a name not declared for this machine, a `never-touch` name and a second
  request for a canonical already queued. The requester is the calling session's name where it can
  be read, else `--as`.
- `fleet-canonicals serve-requests` serves the queue once, outside every sandbox: it refuses a stale
  request (ten minutes), one for a canonical with another queued or running, any verb for a name a
  live process holds while the sessions list shows no live row for it, a request for another
  canonical from a requester not on `request-any`, a
  self-refresh unless `allow-self-refresh = true`, more than three actions per canonical or ten for
  the fleet an hour, everything while `requests/PAUSED` exists, `up`, `refresh` and `resume` at 85%
  of the 7-day window unless exempt, and `up` and `resume` in an untrusted workspace; otherwise it
  runs the plain verb (`resume`: `claude respawn` on the last session). A stop of a session that is
  working is not refused but waits, queued with a `waiting` result, until the session is idle or the
  request is stale. A result file per request, a line in
  `~/.local/state/fleet-canonicals/requests-audit.jsonl` (none while waiting), no notification.
- What the runner launches inherits the runner's environment. Its units now put fnm's default Node
  (`~/.local/share/fnm/aliases/default/bin`) on `PATH`, so a launched session has `node`, `npm` and
  `npx`, and the queue no longer passes on `uv run`'s own environment. **ACTION after the apply, on
  each machine whose timer is enabled:** `systemctl --user daemon-reload`, since systemd keeps the old
  unit until it reloads; a LaunchAgent already bootstrapped is reloaded with `launchctl bootout` and
  `bootstrap`.
- `fleet-canonicals status` has a fourth verdict, `LIVE-UNLISTED`: a live process holds the name
  (by Claude Code's per-process records) though `claude agents --json` omits it. It is not OK, so
  `status` exits non-zero, and `up` refuses such a name rather than start a second session. Inside a
  sandbox other sessions' processes are hidden, so the check finds nothing there and both behave as
  before. A script that parses `status` and knows only OK, MISSING and DUPLICATE should learn it.
- New configuration keys in `~/.config/fleet-canonicals/config`, each with a default, listed in
  `fleet-canonicals --help` and `docs/reference/fleet-sessions.md`. A private layer that wants a
  person to request for any canonical adds that name to `request-any`.
- The queue is `fleet-canonicals-queue`, Python run by `uv run --script`; `request` and
  `serve-requests` need `uv` on `PATH`.
- Two schedulers ship, neither enabled or loaded: the systemd user units
  `fleet-canonicals-requests.service` and `.timer` (every minute), and the LaunchAgent
  `local.dotfiles.fleet-canonicals-requests` (every 60 seconds). **ACTION, per machine that should
  serve requests, by its owner from a terminal:** `systemctl --user enable --now
  fleet-canonicals-requests.timer` on Linux, or `launchctl bootstrap gui/$(id -u)
  ~/Library/LaunchAgents/local.dotfiles.fleet-canonicals-requests.plist` on macOS. A machine with no
  private layer also needs the requests directory writable from sessions (inside the
  `~/.local/state/fleet-canonicals` grant the fleet setup already makes) and its canonicals in a
  fleet record; `docs/reference/fleet-sessions.md`, setup step 10.

### An apply of a tree that already passed is not tested again

- `tests/pre-apply.sh` records a pass as the source's HEAD tree and the OS, in
  `<git common dir>/pre-apply/passed`, when every suite passed on a clean tree, and skips the run
  when a clean tree with the same tree and OS is in it, saying so in one line. A dirty tree is never
  skipped or recorded; macOS, where the run reports without gating, records nothing. A re-apply of a
  tested commit no longer costs the whole suite set. Nothing to change in a private layer.

### New skill `working-with-nx`: Nx behavior verified in the installed source

- The cache and where it lives (`~/.nx`, shared by every checkout), inputs and `affected`, `--nxBail`,
  profiling and the task-graph file's edge shape, plugins and atomizers, and two sandbox cases; each
  point names the Nx file it was read from and the version (24.0.2), so it can be re-checked after an
  upgrade. It fires on Nx's own failure text. Nothing to change in a private layer.

## 2026-11-07

### The base's commit gate runs only the suites a commit can break; every suite runs before `chezmoi apply`

- **The pre-commit hook in this source repository is scoped.** `tests/select-suites.sh` reads the
  staged paths and `tests/coverage.map`, which declares the source paths each suite reads, and runs
  only those suites (`tests/run-all.sh --only`). The fail-safe is every suite: a staged path in the
  shared core (the runner, the git isolation, the selector, `install-test-gate`, `git-staged-run`,
  the gitconfig) or one no suite claims runs them all. `sh tests/select-suites.sh --check`, run by
  `test-select-suites.sh` on every gated commit, refuses a tracked file the map neither claims nor
  exempts, so a new file needs a line in the map.
- **Every suite now runs before an apply instead.** The generated config gains a
  `[hooks.apply.pre]` running `tests/pre-apply.sh`; a failing suite aborts the apply before
  anything is written, naming the suite, a log with its output and the command that re-runs it.
  While git, python3, uv, jq, yq, gitleaks or wt is missing (a first apply) it skips, saying so.
  An apply of the base therefore takes as long as the whole suite set; `chezmoi apply --dry-run`
  runs it too, as chezmoi runs hooks on a dry run.
- **On macOS it reports and does not abort, for now.** Twelve suites fail on the Mac today (GNU-only
  spellings among them), failures no commit gate saw because commits are made on Linux; a Mac apply
  lists them in full and goes ahead, until the suite set passes there.
- **Every machine: run `chezmoi init` before the next `chezmoi apply`.** The hook lives in the
  generated config, which only `chezmoi init` regenerates (it keeps every answer; nothing is
  prompted). In that order the apply that brings the scoped commit gate is already preceded by the
  full set; a machine that applies without it gets the scoped gate and no full run anywhere.
- `install-test-gate`: a repository that ships `tests/select-suites.sh` gets the scoped gate; one
  that does not keeps running `tests/run-all.sh` whole. A private layer's gate is unchanged, and
  regenerating it changes nothing until the layer adds a selector and a map of its own.

### New tool `land`: a landing gate recorded against the git tree

- `land check` runs the repository's gate command (`git config land.gate '<command>'`) on a clean
  working tree and, on exit 0, records HEAD's tree hash as passed in `<git common dir>/land/passed`.
  `land` (or `land merge`) then moves the integration branch (`land.branch`, default `main`;
  `land.merge` `ff` or `no-ff`) only when that tree has a recorded pass, the branch is an ancestor
  of HEAD and the tree is clean. A later commit, amend or rebase changes the tree, so the gate must
  run again. `land status` previews; nothing is pushed. See `land --help` for the exit codes.
- Python run by `uv run --script`, standard library only, like `loop-time`. Nothing to change in a
  private layer; a repository opts in by setting `land.gate`.

### New tool `verify-task-io`: audits an Nx workspace's declared task inputs and outputs

- `verify-task-io [--workspace DIR] [--static] [-- project:target ...]` runs each cached Nx target
  alone, cache skipped and isolated from the workspace's own cache and daemon, under an
  `inotifywait` watch, and reports reads no declared input covers and writes no declared output
  claims. Exits 0 clean, 1 on a gap, 2 when the measurement cannot be trusted, 3 on a usage error,
  4 on a machine that cannot trace. See `--help` and the script's header.
- Linux only: it needs `inotifywait` from inotify-tools, which this base does not install; a Linux
  machine without it, and every macOS machine, gets a one-line refusal (exit 4) and nothing else.
- A workspace keeps its judged exceptions in `.verify-task-io.toml` at its root, each with a reason;
  the tool needs one `nx:noop` target in the workspace as its control.
- A full run executes every cached target, so it is never wired to a commit hook.
- Python run by `uv run --script`, standard library only, like `loop-time`.

### New tool `bing-webmaster`: Bing Webmaster Tools search statistics, read-only

- `bing-webmaster sites|queries|pages|page-queries|traffic` prints a site's Bing statistics as
  JSON, newest bucket first, dates as ISO 8601; `--since YYYY-MM-DD` trims. See `--help`.
- It reads one API key from `~/.config/bing-webmaster/api-key` (mode 600, refused otherwise). A
  machine without that file gets a one-line error and nothing else changes. The key covers every
  site verified to the Microsoft account that made it, and the tool never prints it or a request URL.
- Python run by `uv run --script`, standard library only, like `loop-time`.

### `claude-project-settings` accepts write paths outside the home directory under declared roots

- A private layer may list absolute directories, such as a network share's mount, in
  `~/.dotlocal/claude/write-roots` (one per line); a project's `allowWrite` may then name a path at
  or under one of them. Without the file nothing changes: every entry must still be `~/...`. A bad
  root (the filesystem root, the home directory or a parent of it, a protected directory, a glob or
  a relative path) fails the run before anything is written. See `docs/reference/private-layer.md`.

### `loop-time` gains setup/teardown, env with a private scratch directory, and find/replace edits

- A loop may declare `setup` and `teardown` (lists of commands) that run in the checkout root around
  every sample in every mode; teardown also runs when the sample fails or is interrupted, and neither
  is counted in the sample's time. A failing setup aborts the sample with no record.
- A declaration or a loop may declare `env` (string values; the loop wins), applied to setup,
  `cold_prep`, the command and teardown. `{scratch}` expands to a private per-project directory under
  `~/.cache/loop-time` (or `LOOP_TIME_SCRATCH`), `{root}` to the checkout. `cold = "fresh-scratch"`
  empties `{scratch}` before each cold sample and refuses to remove anything outside that root, so a
  cache shared across checkouts can be pointed at it instead of being reset. Records list the env key
  names set, never values.
- A scenario's `edit` may be `{ find, replace }` (first occurrence; refused when `find` is absent) as
  `plant` already could, so a harmless edit to a JSON file is possible.
- No action needed; existing declarations run unchanged.

### New tool `loop-time`, and the first Python tool run by `uv run --script`

- `loop-time` times a project's iteration loops (a commit gate, one test, the full local gate) from a
  TOML declaration, in cold, warm, per-change-scenario and sequence modes, and reports medians. A
  scenario plants a defect and requires the loop to fail on it, so a loop that is fast because it
  skipped a check is reported as blind. See `loop-time --help`.
- It is written in Python with inline script metadata and needs `uv` on `PATH` (it starts in about
  20 ms once `uv`'s cache is warm). `uv` is in the Brewfile; a machine without it cannot run the tool.
- `tests/run-all.sh` now also runs `tests/test-*.py` suites whose shebang is
  `#!/usr/bin/env -S uv run --script`. Such a suite fetches its pinned `pytest` on first run, so
  that run needs the network; a machine without `uv` prints a `SKIP` line for it.

## 2026-11-06

### `~/.claude/CLAUDE.md` imports the standards in depth from `~/.claude/standards/` — ACTION

- Six new files, each the only copy of its rules, imported by the global `CLAUDE.md`:
  `verification.md`, `corrections.md`, `autonomy.md`, `delegation.md`, `working-style.md` and
  `sessions.md`. They hold the always-on rules that are true on any machine: verification
  discipline, propagating a correction, when to decide and when to escalate, choosing a delegate's
  model, everyday working habits, and the always-on parts of parking, knowledge-base writes and a
  session fleet.
- **ACTION:** a private layer that carried any of these rules in its own always-on context (its
  `~/.dotlocal/claude/CLAUDE.md`, or a projection it imports) removes its copy, keeping only what is
  true of that domain alone, so no session loads a rule twice. The global file grows by about
  50 KB; `context-footprint` shows the new total.

### `image-bump`: a container image installed by hand has an `install` kind of `manual`

- A container descriptor with `install = {"kind": "manual", "steps": [...]}` is for an image put in
  place by hand on a host the tool cannot drive. `check`, `latest` and `validate` work as before;
  `deploy` prints the steps and exits 4. The deploy-only fields (`volume`, `vm_unit`, `container`,
  `service`, `checks`) are not required, and `validate` refuses one that is present.

## 2026-11-04

### `fleet-canonicals`: the launch prompt is reworded, and a launch checks where its handoff came from (ACTION where pointers name other places)

- **The launch prompt describes the session** instead of assigning a persona: "This session is
  `<name>`, `<identity>`. The previous session's handoff is at `<handoff>`: read it first and resume
  the work it describes." The old "You are … Read … and follow it" was refused by a cautious
  safety filter as a prompt injection.
- **A launch refuses a handoff outside the places the tool writes or reads handoffs**: the staging
  directory, the `--stub` directory, and the `handoffs` and `handoffs-search` trees of
  `~/.config/fleet-canonicals/config`. A symbolic link, or a path that climbs out with `..`, is
  refused too. Where the handoff sits in a git repository it must be committed and unchanged since
  its last commit. `up` prints `REFUSED <name>` with the reason, on `--dry-run` too, and `refresh`
  and `down` refuse before stopping anything.
- **ACTION** on a machine whose pointers name a handoff anywhere else (a pointer set by hand with
  `handoff --set`, outside staging and the configured trees): set `handoffs = <dir>` in the config,
  or `handoffs-search` to a tree that holds them, before the next launch. Check with
  `fleet-canonicals up --dry-run`, which refuses exactly what a launch would.

## 2026-11-03

### `fleet-canonicals`: a missing handoff refuses the launch; `stage-check`; `place` empties staging (ACTION to adopt the check)

- **A launch refuses a pointer whose handoff file is gone**, and a missing pointer. `up` prints
  `REFUSED <name>` with the reason, on `--dry-run` too (it rehearsed such a launch before);
  `refresh` and `down` refuse in their handoff check, before stopping the session, `--force`
  included. Before, the launch composed "Read <missing file> first" and exited 0.
- **New config key `stage-check`** (`FLEET_STAGE_CHECK`): an executable that `stage` runs as
  `<check> <draft>`; non-zero refuses the draft, prints the check's findings, and stages nothing.
  A configured check that is not an executable file refuses every `stage`. **ACTION** for a
  domain whose handoffs repository has commit gates: point `stage-check` at a script that runs those
  gates on a draft outside the repository, so a draft is refused where its author can fix it rather
  than at the hub's `place` commit. Unset, `stage` behaves as before.
- **`place` now removes a staging copy once nothing can need it**: its exact content is in some
  commit of its same-named placed copy, and no pointer names it. It prints `removed` lines (`would
  remove` on `--dry-run`) and a `kept <n>` count for copies whose content is in no commit, listed
  on a dry run. The first run on a machine with a long-standing `handoff-staging/` removes most of
  it; read `place --dry-run` first. `docs/reference/fleet-sessions.md` and skills
  `parking-and-handoff` and `canonical-takeover` are corrected to match.

### Setting up a fleet: one reference; a work machine retires the base's hooks (ACTION where hooks are barred)

- **New reference `docs/reference/fleet-sessions.md`**, the one place for running the
  long-running named sessions on a machine: the roles (a canonical per project, the hub that writes
  the handoffs repository, the human), the handoff lifecycle step by step with its commands and
  paths, which files are machine-local until placed, **which directories each role's Bash sandbox
  must be able to write** (every canonical: `~/.local/state/fleet-canonicals`; the hub: the
  handoffs repository; the session verbs `up`, `refresh`, `down`, `dedupe`, `resume`, `resume-at`
  and `clean` run outside the sandbox), and a setup checklist for a new machine, each step with the
  output that proves it worked. **ACTION** for a machine bringing up a fleet: follow its checklist.
- Skills `parking-and-handoff` and `canonical-takeover` corrected against the tool: a launch does
  not check that the handoff its pointer names exists (seed a pointer before the first `up`);
  `place` copies, it does not move, and nothing empties `handoff-staging/`; a stub handoff breaks
  the chain until `place --accept-broken-chain`. `fleet-canonicals place --help` now says "copy".
- **A machine that may not run Claude Code hooks retires the base's.** The base's settings merge
  declares three hook entries, all `claude-worktree-hook`; `retiredHooks` is applied after the
  base's block, so it removes them. **ACTION** on a managed machine that bars hooks: add
  `"claude-worktree-hook"` to `retiredHooks` in the private layer's settings fragment and
  re-apply `~/.claude/settings.json` (`docs/reference/private-layer.md`, "Settings").
- **The machine-snapshot sampler's Linux timer is opt-in on the work domain too**, as its macOS
  agent already was: with `domain = "work"` and no `machineSnapshot = true`, neither
  `machine-snapshot.service`, `.timer` nor the link enabling it is deployed.

### Publishing is checked: `setup/publish-check`

- **Before the base is pushed to the remote other machines pull from**, `sh setup/publish-check`
  (the remote is `git config dotfiles.publishRemote`) must pass: a clean tree on `main` already on
  `origin`, a fast-forward, every deployed path added, deleted or renamed since the last publish
  named in the changelog lines added since then, every tool in `dot_claude/tooling.md`, every skill
  that reads a domain fragment listed in `docs/reference/private-layer.md`, `context-lint` and the
  suites. Read-only; it prints the push command. `AGENTS.md` makes it the step after every push to
  `origin`. A consuming machine needs nothing: the entries since its last apply now cover each
  shape change.
- `docs/reference/private-layer.md` gains a "Tool configuration" section: the files
  `fleet-canonicals`, `hc-status` and `ntfy-inbox` read, what each holds and what happens without it.

### `fleet-canonicals` ships from the base; its domain values come from a config file (ACTION for a private layer that shipped it)

- **The tool that launches, checks and closes the long-running named sessions a per-repo record
  declares (`canonical*` keys) is now in the base**, with its two suites, so a machine with only the
  base and a record can run the same fleet. **ACTION:** a private layer that shipped its own
  `~/.local/bin/fleet-canonicals` deletes it in the same change, and the machine then applies BOTH
  instances: with both managing the file, `overlay-doctor` reports a collision.
- **Its domain values moved from built-in defaults to `~/.config/fleet-canonicals/config`**, one
  `key = value` per line, written by the private layer: `handoffs` (where `place` puts staged
  handoffs), `handoffs-search` (the tree searched for a placed copy, default the handoffs
  directory), `hub` (the session that places, named by `stage`) and `place-commit` (default
  `false`). No default names a path any more: with no file, `place` refuses and `status` skips its
  unplaced-handoff check. **ACTION:** a domain that stages and places handoffs writes this file;
  `fleet-canonicals --help` has the keys. Each key has an override variable (`FLEET_HANDOFFS_DIR`,
  `FLEET_HANDOFFS_SEARCH`, `FLEET_HUB`, `FLEET_PLACE_COMMIT`); `FLEET_PROGRAM_DIR` is gone.
- **`FLEET_CLAUDE_CMD` is the one override for the `claude` binary**, for launch, `rm`, `attach` and
  fork alike; `FLEET_CLAUDE_BIN` is gone. The help's environment list is now complete.
- **New verb `clean [--dry-run]`** removes the scratch roots (`/tmp/c-<short name>-XXXXXX`) of
  sessions that are gone, for a machine where no session-end hook can remove them. It keeps every
  root a running session may own, any root younger than 10 minutes and any path of another shape,
  and removes nothing when the sessions list cannot be read.
- **`wait-for-reset` and `resume-at` run from `--at` alone** on a machine that records no usage
  reset times; without `--at` they now say so rather than "not cached yet". A recorded 5-hour reset
  is still read when present.
- Fixed: the "handoff is NEWER than the transcript" note in `resume` never fired (it read the
  pointer file whole, set-at line included); `resume`'s wake ran GNU `timeout`, absent on a stock
  Mac; `resume` read transcripts from a fixed path instead of `FLEET_TRANSCRIPT_DIR`.
- `status`'s unplaced-handoff summary names the configured handoffs directory.

### The four fleet skills ship from the base, each completed by an optional domain half

- **`canonical-takeover`, `parking-and-handoff`, `fleet-messaging` and `kb-tier0-writes` are now base
  skills**: the procedures for launching and taking over a named long-running session, parking it
  and handing over, deciding whether and how one session messages another, and proposing a change to
  an always-on knowledge base. Each ends by pointing at `~/.dotlocal/skills/<name>.md`, where a domain
  names its hub, its handoffs repository and its own incidents; without one the skill stands alone.
  **ACTION:** a private layer that shipped these skills under `~/.claude/skills/` deletes its copies
  in the same change (`overlay-doctor` reports the collision otherwise) and moves its domain
  specifics into the fragments.
- **`fleet-messaging` has a no-messaging mode**: where a session has no `ListAgents` or `SendMessage`
  tool, coordination goes through committed handoff files and the human, and the skill says what
  replaces each kind of message.
- The launch text describes the record model (`canonical*` keys in the manifest), not the retired
  per-repository kickoff scripts.

## 2026-11-02

### `alert-digest`: what is new in the alerts since a reader last looked

- **New tool `alert-digest --reader <name> --triage <where to look>`**, meant for a hook at every
  turn of one session: it prints the `ntfy-inbox` messages that reader has not been shown, the
  Healthchecks checks (from `hc-status`) that went into or out of `down` or `grace` since its last
  report, and a reader failing; and nothing at all when nothing changed. It always exits 0, so a hook
  never blocks a turn. A `grace` is reported only when it lasts past one read, so a job that is a few
  seconds late on most cycles stays quiet. `--session-start` repeats standing problems for a new
  session, and `--project DIR` makes it do nothing unless `CLAUDE_PROJECT_DIR` is `DIR`, so one
  user-level hook serves one project's sessions.
- Where Claude Code hooks are not permitted, it still runs by hand: `alert-digest --reader <name>
  --triage <where>` prints the same digest once.
- `ntfy-inbox` gains `show --new <reader>`: the messages that reader has not been shown, from a
  cursor per reader (the last 24 hours on a first look).
- Skill `claude-config-layers`: a hook that runs your own tools for one project's sessions belongs in
  the user layer, scoped with `CLAUDE_PROJECT_DIR`, and a `UserPromptSubmit` hook ends with
  `|| true`, since its exit 2 blocks the prompt in every session.

### `image-bump` moves the pins of an image build's pinned-inputs file

- **A descriptor with an `artifact` field** (`release-file` or `release-deb`) moves one `file` or
  `deb` line of a pins file per architecture, after a signature check: a `cosign` bundle over the
  release's checksums file, or the apt suite's signed `Release`. `check` resolves and scans every
  architecture before it writes any, so the files never disagree on a version. A first pin with
  fixable findings is an exception for approval (exit 3), not a refusal.

## 2026-11-01

### `hc-status` and `ntfy-inbox`: reading the alerts from a session (opt-in, each needs a config file)

- **New tool `hc-status`** lists every Healthchecks.io check across the projects named in
  `~/.config/hc-status/keys`, one `<project label> <read-only API key>` line per project
  (`--problems`, `--json`; exit 0 healthy, 1 a check down or in grace, 2 a project unreadable). It
  never prints a key. Without the file it names the path and the line format to create it with.
- **New tool `ntfy-inbox`** keeps a local file copy of the messages published to the ntfy topics in
  `~/.config/ntfy-inbox/topics` (an optional access token in `~/.config/ntfy-inbox/token`), so a
  session can read alerts: `run` is the daemon, `show [--since D] [--topic T] [--json]` lists them,
  `status` says whether it is writing. **ACTION on Linux, once, to use it:** `systemctl --user enable
  --now ntfy-inbox.service`; the unit is shipped but not enabled. On macOS nothing starts it yet.
- `hook-doctor`'s probe now switches off every configured hook on the probed event except the guard
  itself, so another hook (Git LFS's `pre-push`, for one) can no longer make a guarded repository
  read as BLOCKED.

## 2026-10-31

### The status line shows the 7-day window when the plan has no 5-hour one; plugins from a directory marketplace

- **The usage segment renders whichever rolling windows the payload carries.** On a plan whose only
  limit is the 7-day window it showed nothing; it now shows the 7-day window, with its reset as a
  weekday and time. The reload band shows the cached context depth in tokens (for example `260k`)
  when there is no 5-hour window to express it as a share of.
- **`install-claude-plugins` adds a directory-source marketplace**: a layer that pins a plugin whose
  own repository has no catalog may deploy a catalog of its own (a directory holding
  `.claude-plugin/marketplace.json`) and declare it by path. A path with no catalog fails without
  adding anything.

## 2026-10-29

### Python tools run on Python 3.9 again; `gitleaks` and `codespell` are REQUIRED (ACTION on a Mac: `brew bundle`)

- **`us-spelling-lint`, `comment-lint` and `doc-lint` crashed on Python 3.9**, the `python3` that
  macOS's command-line tools ship, at load (`TypeError: unsupported operand type(s) for |`): their
  annotations used the `X | None` form, which 3.9 evaluates. `us-spelling-lint` runs from a
  configured hook on every commit (2026-10-23 below), so in any context where 3.9 is the first
  `python3` on PATH (a GUI git client, an IDE, a launchd job) every commit in every repository was
  refused. Each now carries `from __future__ import annotations`, and their suites pass under 3.9.
  `overlay-doctor --machine` now reports which `python3` is first on PATH and its version.
- **`gitleaks` and `codespell` carry the Brewfile's `REQUIRED` marker.** Both are called by hooks that
  run on every commit and refuse when the tool is missing, which is what the marker means, so a Mac
  without them now has `chezmoi apply` refuse up front, naming `brew bundle`, instead of every commit
  refusing later. **ACTION on a Mac:** `brew bundle --file "$(chezmoi source-path)/Brewfile"` before
  applying. `overlay-doctor --machine` now lists `codespell` among the tools it assesses.
- **The `machine-snapshot` LaunchAgent (2026-10-17) is opt-in on the work domain.** It samples every
  process every 15 seconds, which on an employer's machine is the employer's call, and a refused
  `launchctl` there would fail the apply. With `domain = "work"` neither the agent nor its loader is
  deployed unless the machine's generated config has `machineSnapshot = true` in `[data]` (never
  prompted; `chezmoi init` keeps it, like `skipSkills`). Personal machines are unchanged.
- **`overlay-doctor`'s directory-conflict report names the fix**, and skill `dotfiles-update` now
  runs the full doctor BEFORE applying as well as after. A directory both layers manage with
  different attributes (the base's `private_dot_local` against an overlay's `dot_local`, say) makes
  chezmoi ask to overwrite it on every apply, as each instance resets the mode the other set. The
  report now gives both source entries and the overlay-side `git mv` that makes them agree.
- **`overlay-doctor` counts the directories an external implies (ACTION if an overlay has externals
  under a directory the base declares private).** An external makes chezmoi create every parent of
  its target, with plain attributes unless that instance's source declares the directory. An
  overlay cloning into `~/.local/share/<name>` therefore made `~/.local` 0755 against the base's
  `private_dot_local` (0700), and chezmoi asked to overwrite `~/.local` on every apply, though
  neither source tree showed a conflict. The doctor now reads each tree's `.chezmoiexternal.toml`
  (and `.toml.tmpl`) and reports such a directory with its fix: declare it in the overlay as the base
  does, `private_dot_local/.keep`. YAML and JSON externals files are not read.
- The first version of that change (`23e96bb`) did not parse under bash, so on a Mac, where `sh` is
  bash, `overlay-doctor` stopped at once with an "unexpected EOF while looking for matching" quote
  error. Fixed, and a
  new test parses every shell script in the repository under both `bash` and `sh`.
- **`overlay-doctor` honors a `.chezmoiroot`.** An overlay whose repository moves its source root into
  a subdirectory was read from the repository root, so every entry mapped to the wrong target and no
  co-owned directory or file could be found. The doctor now follows the file and says so on its
  first line.
- **`claude-trust-check` reads the manifest in three calls instead of two per project**
  (`fleet-decl --values <key>`, new), and `overlay-doctor` skips its Tier W trust report on the work
  domain unless `OVERLAY_DOCTOR_TRUST=1`. On a manifest of hundreds of repositories the per-project
  reads took minutes, and there most repositories never host a background session.
- **The `machine-snapshot` LaunchAgent is now `local.dotfiles.machine-snapshot`**, a label tied to no
  person. On a Mac that ran it under its old label, the next apply removes the old plist
  (`.chezmoiremove`) and the loader boots the old agent out before loading the new one, so only one
  sampler runs. Check with `launchctl list | grep machine-snapshot`: one line, the new label.
- `hook-doctor` switches the spelling hooks off during its leak-guard probes, as it already did the
  repository gates: a spelling refusal of its clean input used to read as `BLOCKED`, a broken guard.
- **ACTION for a private layer, if anything outside the layers adds Claude Code hooks:** for every hook
  event the base or a layer's settings fragment declares (the base now declares `PreToolUse` and
  `SubagentStart`, since 2026-10-10), the joined list REPLACES that event's list in
  `~/.claude/settings.json` on apply. A hook present only in the live file for those events, added by
  hand or by other tooling, is removed. Declare every such hook in the layer's fragment.
  `docs/reference/private-layer.md` now describes the join.
- Documentation corrected for adopting a work or other second-domain machine: the configured-hooks
  table in `docs/reference/architecture.md` lists the spelling hooks; `docs/reference/private-layer.md`
  lists `sandbox.excludedCommands` among the keys `claude-project-settings` accepts and three more
  checks; `docs/reference/standard-clone-changeover.md` addresses machines with a private layer, the
  global ignore file the base does point git at, the `fleet-repo` support that landed 2026-10-10,
  and a container still in the `.bare` shape (no rename needed first).

## 2026-10-25

### A private layer can set tmux options in `~/.dotlocal/tmux.conf`

`~/.tmux.conf` now runs `source-file -q ~/.dotlocal/tmux.conf` after the base's own settings and
before TPM loads the plugins, so a layer's file overrides the base's values, plugin options
included. With no such file nothing changes (`-q`). Optional; the example is in
`docs/reference/private-layer.md`, "tmux". Linux and macOS alike.

## 2026-10-23

### New commit gate: `us-spelling-lint` refuses new British spellings (ACTION: install `codespell`; decide where it applies)

Two configured git hooks in `~/.gitconfig`, `us-spelling-pre-commit` and `us-spelling-commit-msg`,
run `us-spelling-lint --hook ...`. They refuse a commit that ADDS a British spelling to a staged
markdown line, or to the commit message; existing text is never judged. They act only in a
repository the fleet manifest lists and does not tag `upstream`; with no manifest they pass, and a
manifest that exists but cannot be read makes them refuse. Like every configured hook they need git
2.54+, and an older git skips them silently.

- **ACTION:** the engine is `codespell` (in the Brewfile, `REQUIRED` from 2026-10-29). While it is
  missing, the gate refuses every commit in a listed repository (exit 2). `command -v codespell` is
  the quick test; `us-spelling-lint --all` audits a repository's existing text.
- **ACTION, decide per domain:** a listed repository whose spelling is not yours to change (a
  client's, a third party's, an employer's with its own style) gets the gate too. Tag it `upstream` in
  the manifest, or switch the hooks off in the layer's git config: `hook.us-spelling-pre-commit.enabled
  false` and `hook.us-spelling-commit-msg.enabled false` (`docs/reference/architecture.md`, "Switching
  a hook off").
- A per-repository `.us-spelling-lint` file configures it (`exclude:`, `include:`, `allow:`), and a
  trailing `codespell:ignore <word>` comment exempts one word. Skill `spellcheck-standard` has the
  split between this check and a project's own spellchecker.

## 2026-10-17

### `machine-snapshot` runs on macOS too, from a LaunchAgent

A Mac now records what is loading it every 15 seconds, as the Linux machines do from their systemd
timer: `~/Library/LaunchAgents/com.jeremyhofer.machine-snapshot.plist`, loaded by a `run_onchange`
script on apply, with the same `now`, `since MINUTES` and `between START END` (which also takes
`@EPOCH` seconds now). It reads libproc instead of /proc, records the memory and thermal pressure
levels and swap instead of /proc/pressure, sees only its own user's processes (macOS hides other
users' entirely; their load shows only in the load average), and files load
under the CI bridge's worker and podman's VM as well as Claude sessions. It runs
`/usr/bin/python3`, so the Command Line Tools must be installed (they already are wherever Homebrew
is); the load step needs the user logged in graphically, and fails the apply where nobody is.

## 2026-10-12

### Commit gates judge what is staged, not the working tree (silently different; ACTION if a layer installed a test gate)

`run-repo-gates` now runs a repository's tracked `.githooks/pre-commit` through the new
`git-staged-run`, which sets unstaged edits to tracked files aside for the gate's run and puts them
back afterwards. Before, a gate read the disk while the commit was made from the index, so it could
pass or refuse on code the commit did not contain. Untracked files stay visible; during a merge the
gate runs on the working tree; if the edits cannot be put back, both patches are kept in `$TMPDIR`
and named. A gate refuses to run when `git-staged-run` is not on PATH, so apply the base first. An
unstaged fix no longer changes a gate's verdict: stage it.

- The base's own source-tree gate is now written by `install-test-gate`, which judges the staged tree
  the same way.
- **ACTION, only if a private layer installed a test gate with `install-test-gate`:** the layer's
  trigger hashes its `tests/run-all.sh`, not the tool, so the installed `.git/hooks/pre-commit` keeps
  judging the working tree until `install-test-gate` is run again. Re-run the command the layer's
  `run_onchange_install-test-gate.sh.tmpl` runs (`overlay-skeleton/opt-in/`).

### `claude-project-settings`: per-project Claude Code settings declared in the manifest (opt-in)

A project's `.claude/settings.local.json` can be declared instead of hand-edited on each machine:
`claudeLocalSettings: claude/projects/<project>.json` in its manifest entry names a JSON file under
`~/.dotlocal`. `claude-project-settings apply` validates and merges each one (declared keys win, an
array replaces the live one, other live keys are kept), `check` reports drift, and `validate` holds
a file to closed rules: only `sandbox.filesystem.allowWrite` and `sandbox.excludedCommands`, never
`permissions`. Nothing happens unless a manifest declares the key, and `fleet-decl --check` accepts
it (from 2026-10-25). **ACTION when adopting:** copy
`overlay-skeleton/opt-in/run_onchange_after_apply-project-claude-settings.sh.tmpl.example` into the
layer without `.example`; `overlay-doctor` requires that trigger whenever the manifest declares the
key. A sandboxed session cannot run `apply`. Reference: `docs/reference/private-layer.md`.

### `fleet-repo clone` runs an optional `~/.dotlocal/hooks/post-clone`

At the end of every `fleet-repo clone <project>`, fresh or reconciling, an executable
`~/.dotlocal/hooks/post-clone` is called with the repository's path and the project name, so a layer
can finish a clone with what only it knows (remotes, say). Unlike `post-worktree-create` it is not
advisory: a failing hook makes `fleet-repo` exit 1, the clone left in place, and it runs on every
re-run, so it must be idempotent. `clone --url` does not run it. No hook, no change.

## 2026-10-10

### Standard clones are the fleet layout; `fleet-repo` learns them (ACTION, per repository)

A repository is now an ordinary clone with worktrees nested at `<repo>/.worktrees/<name>`. A manifest
entry is a standard clone unless it declares a container (`container:`, a `clone:` running
`fleet-repo` or `git-clone-worktree`, or `worktrunk: layout: bare`); `fleet-decl --layout <project>`
answers which. `fleet-repo clone`, `update` and `check` handle standard entries and refuse a container
found where a standard clone is declared; containers keep today's behaviour, so **a machine whose
manifest still declares containers sees no change**. Changing a repository over is a fresh clone with
the old directory kept: `docs/reference/standard-clone-changeover.md`. **ACTION, when you change a
repository over:** list `.worktrees/` in its own `.gitignore` before creating any worktree (Nx and
other tree-walkers break on un-ignored nested copies), and never run `mani sync -w` on it (it removes
undeclared worktrees).

### New Claude Code hooks, and hook lists now merge across layers (ACTION if your layer declares hooks)

`claude-worktree-hook` is wired from the base's settings merge: it refuses a session's raw
`git worktree add`/`move` (warns on `remove`), refuses `EnterWorktree` wherever the effective
`worktree.bgIsolation` is `"none"`, and warns when a subagent starts while the checkout has commits
not on its upstream. **Hook event lists from the base and the private fragment are now joined**, where
before the fragment's list replaced the base's; check that your fragment's hooks still appear once.
The base no longer declares `worktree.baseRef` (Claude Code's default, `"fresh"`, applies; a live
file keeps whatever it already has).

### `wt-fetch-base`: new worktrees start from a fresh fetch (opt-in)

Two worktrunk hooks make worktree creation fetch the base branch from `origin` (then each
`fetch-base.fallback` remote) and refuse when none answers. Off until `git config fetch-base.enabled
true` at some scope; the base does not enable it.

## 2026-10-09

### `mani` finds `~/Devel/mani.yaml` from any directory

`~/.zshenv` now exports `MANI_CONFIG=~/Devel/mani.yaml` when that file exists (a value already set
is kept). mani reads it only when no `mani.yaml` is found at or above the current directory, so a
repository with its own manifest is unaffected. Nothing to do beyond applying; open a new shell.

### Skill `fleet-manifest` is retired

Everything it said is now in `docs/reference/fleet-manifest.md`, including the add-a-repository
procedure and its one-project proof (a new section). The mistakes it warned about are refused or
reported by the tools themselves: `fleet-repo` refuses a populated non-container parent and warns
on a wrong default branch, and `fleet-repo check` reports `plain-clone`, `worktrunk-missing` and
`old-layout`. Its predecessor `working-across-repos` was retired on the same grounds, after a test.
Applying removes the deployed directory (`.chezmoiremove`). If `skipSkills` lists it, that entry is
now inert and can go.

### A bare container's repository is named `.git`; worktrunk's default path follows the shape

**Why.** Claude Code's sandbox lets a linked worktree write its repository's shared git directory
(commits, ref updates) only when that directory is named `.git`. A container whose bare repository
is `.bare` therefore needed its whole root granted writable in sandbox settings, which also opens the
repository's `config` and `hooks/` to every sandboxed session. Naming the bare repository `.git`
makes the built-in rule apply, and the sandbox leaves `config` and `hooks/` read-only.

**What changed.**

- **`fleet-repo clone` builds the new shape:** `<container>/.git/` is the bare repository, with no
  pointer file. Every verb still accepts an old `.bare` container, so updating the base converts
  nothing and breaks nothing.
- **`fleet-repo check` reports an old container as `old-layout`** and prints the three conversion
  commands. There is no conversion verb.
- **`base.toml`'s default `worktree-path` is shape-aware:** a bare repository named `.git` gets
  sibling worktrees, anything else nests under `.worktrees/`. An undeclared bare container no longer
  gets worktrees inside its own git directory. `worktrunk.layout` stays valid.
- **`hook-doctor` and `claude-context-probe`** recognise both shapes; the probe's container fixture
  is now the new one.
- **`claude-trust-check` is new, and `overlay-doctor` reports untrusted directories (Tier W,
  advisory).** Claude Code refuses `claude --bg` in a directory whose workspace trust nobody has
  accepted; the tool reads Claude Code's state (never writes it) and lists the manifest's
  directories still waiting, grouped by repository, with the command to accept each.
- **`claudeTrust: false` on a manifest project** leaves it out of `claude-trust-check` (and so out of overlay-doctor's list), for a repository no agent session should run in. The summary names every opted-out project.
- **Skill `working-in-worktrees`:** a sandboxed session creates a worktree with the EnterWorktree
  tool by name; `wt switch --create` remains the route for a person or an unsandboxed script. A
  session writes the worktree it is in plus the shared `.git`, so it lands from the default
  branch's worktree after ExitWorktree.

**ACTION, in this order.**

1. **Update the base on every machine first** (pull, `chezmoi apply`). The tools accept both shapes,
   so nothing needs converting yet.
2. **Convert each container,** with nothing running in it (no session, editor or git process;
   every worktree is broken between the second and third command):

   ```sh
   rm <container>/.git
   mv <container>/.bare <container>/.git
   git -C <container>/.git worktree repair
   ```

   `fleet-repo check` prints these with the path filled in. The procedure is in
   `docs/reference/repository-layouts.md`, "Converting a `.bare` container from the old shape".
3. **Move the container's Claude Code memory store** from the project key ending in `--bare`
   (under `~/.claude/projects/`) to the same key without the suffix. Claude Code will ask for
   workspace trust again after converting a container (the trust key changes from
   `<container>/.bare` to `<container>`); accept it. `claude-trust-check` lists what still needs it.
4. **A private layer's container-root sandbox grants become unnecessary** once its containers are
   converted. Remove them then, not before: an unconverted container still needs its grant.

---

## 2026-10-08

### New worktrees get the gitignored files their repository lists in `.worktreeinclude`

The standard is in `docs/reference/repository-layouts.md` ("Files a worktree needs that git does not
carry"): per-machine files such as Gradle's `local.properties` or a `.env` live in the default
branch's worktree, the repository lists them in a `.worktreeinclude` there, and every new worktree
gets a copy. Two mechanisms, one copy (worktrunk's `wt step copy-ignored`):

- **`base.toml` ships a global `pre-start` hook, `copy-files`.** It does nothing, silently, in a
  repository without a `.worktreeinclude`, so existing repositories are unaffected until they opt in.
- **`fleet-repo clone` copies into each `worktrees:` entry it adds** to an existing container.
- **`wt-config-gen` now MERGES a hook table opened by more than one source** instead of refusing it,
  and refuses a hook name defined twice. Before this, a private fragment's `[pre-start]` and the
  base's would have collided. Every other duplicate table is still refused.

**ACTION, on any machine whose private worktrunk fragment defines a `pre-start` hook named
`copy-files`:** rename it; the generator now refuses the clash and keeps the old config. Then, per
repository that needs files copied, write its `.worktreeinclude` (the doc shows the untracked form
for a repository you cannot commit to). A fresh clone's first worktree is not covered: set it up by
hand once.

## 2026-10-07

### `fleet-repo` replaces `git-clone-worktree`, and a manifest entry can declare its container

`fleet-repo clone <project>` makes a bare container match its manifest entry, and `fleet-repo update`
and `fleet-repo check` keep it matching. `git-clone-worktree` still exists and forwards to it
(`--mani-project <name>` to `clone <name>`, `<url> [target]` to `clone --url`, `--filter=` as an
override), so no `clone:` line breaks. A domain can move its lines to `fleet-repo clone <name>` at its
own pace.

- **What a container fetches is now declared.** A project's `container:` block takes `branches`
  (`all`, `default` or a list) and `filter` (a partial clone, for a fresh clone only); a fleet-level
  `containerDefaults.branches` sets the default, and absent still means `all`, so a machine that
  declares nothing behaves as before. The default branch and every `worktrees:` branch are always
  fetched. Branches outside the set never arrive, which also avoids the ref collisions that
  case-differing branch names cause on a case-insensitive file system.
- **Re-running reconciles, and never deletes your branches.** `mani sync` runs `clone:` only where
  `path` is missing, so a changed declaration reaches an existing container only through
  `fleet-repo clone <name>` run by hand. That adds and fetches new branches, drops the refspec and
  remote-tracking ref of an undeclared one, and only reports a local branch or worktree for it.
  The old tool deleted every local branch except the default on each re-run.
- **A container is bare to `wt-config-gen` without a `worktrunk:` block.** An entry with a
  `container:` block, or a `clone:` that runs `fleet-repo` or `git-clone-worktree`, gets the sibling
  worktree layout unless `worktrunk.layout` says otherwise. After the next apply, those entries
  gain a table in the generated worktrunk config; `worktrunk: {layout: bare}` on them is redundant.
- **`fleet-decl` grows read-only additions:** `--entry-list <project> <key> [<item-key>]`, and
  `--check` validates `container:` and `containerDefaults:` (a near-miss such as `branchs` is a
  finding). Its exit codes and every existing answer are unchanged.
- No ACTION is required. To adopt: change a `clone:` line to `fleet-repo clone <name>`, move any
  `--filter=` into `container.filter`, and run `fleet-repo check`. The shim is removed once no
  manifest names it.

### A private layer carries a trigger for each input it ships — ACTION where its manifest has none

The base re-runs its generators and installers only when the base's files change. An input a private
layer ships (its manifest, its Claude settings fragment, its skill list) reaches its deployed file on
apply and reaches nothing generated from it unless the layer carries a `run_onchange_` script that
hashes it. A layer without one applied a manifest declaring bare containers, and worktrunk kept the
nested layout, with nothing to say so.

- **`overlay-doctor` checks it (Tier T)**, and a missing trigger, or one that exists but does not hash
  its input, gates. Every row is in `docs/reference/private-layer.md`, "Triggers".
- **ACTION** for a layer that ships `Devel/mani.yaml.tmpl` without
  `run_onchange_after_generate-worktrunk-config.sh.tmpl`: copy it from `overlay-skeleton/`, keep the
  `include` line for each input you ship, apply, and re-run `overlay-doctor`. Until then,
  `wt-config-gen` by hand.
- **Two mechanisms moved into the base as opt-in tools**, so a layer's trigger is a few lines:
  `install-claude-plugins` (declaring a plugin does not install it) and `install-test-gate` (a
  test-suite commit gate for the layer's own repository, which refuses to overwrite a pre-commit it
  did not write). Their triggers are in `overlay-skeleton/opt-in/`, which `scaffold-overlay` does not
  copy: some machines may not install plugins or run custom git hooks. The doctor requires the plugin
  trigger only where the fragment declares plugins, and only notes a layer test suite without a gate.

### Bringing a machine set up before these changes to the current shape — ACTION

For a machine whose containers, manifest or skill list predate 2026-10-07 (the changes of
2026-10-06 below and the two entries above). In order, after updating and applying the base:

1. `sh ~/.local/share/chezmoi/setup/overlay-doctor`, and fix what it gates. A layer that ships a
   manifest now needs the worktrunk trigger (entry above).
2. `fleet-decl --check`, then `fleet-repo check`, from `~/Devel`. For each finding, `fleet-repo clone
   <name>` repairs the container. That covers a default branch with no upstream (any container
   cloned before 2026-10-06 22:10, where `git pull` stops at "There is no tracking information"),
   refspecs that differ from the declaration, and missing worktrees. `check` never changes
   anything, and `clone` on an existing container never deletes a local branch or worktree.
3. Move each `clone:` line to `fleet-repo clone <name>`, and any `--filter=` on it into
   `container.filter`. For a repository with thousands of branches, declare `container.branches`
   (`default`, or a list) before cloning it, or set `containerDefaults.branches` for the domain.
4. `wt-config-gen`, then confirm a bare entry's `worktree-path` in `~/.config/worktrunk/config.toml`
   is `{{ repo_path }}/../{{ branch | sanitize }}`.
5. `bash ~/.local/share/chezmoi/tests/test-fleet-repo.sh` once on a Mac: `fleet-repo` has not yet run
   under the stock bash 3.2 that `/usr/bin/env bash` finds there.

## 2026-10-06

### `skill-externals-sync`: one clone per repository, and `--force`

- Entries that share a url and ref share one clone, so twenty skills from one repository's release
  are one fetch, not twenty.
- `--force` replaces what is already at a listed name that this tool did not install: a symlink is
  removed (its target untouched), a real directory is moved to the state directory's `displaced/`,
  never deleted. A name either chezmoi instance manages is refused even then. Use it once to adopt
  skills first installed by hand or by a symlink into a clone; later runs need no flag.

### `git-clone-worktree` fixes, now carried by `fleet-repo`

Found on a work machine's first bare clones; all in `fleet-repo` too, so a machine that moves its
`clone:` lines inherits them.

- `--mani-project` read only the scheme of any url with a colon (`https://`, `ssh://host:port`,
  `git@host:org/x`), failing with "repository 'https' does not exist".
- A `path:` naming the container instead of its default-branch worktree built the container in the
  parent; a populated non-container directory is now refused.
- `--help` printed `mkdir`'s help; it prints its own, and unknown options are refused.
- Many-branch repositories: the extra local branches are deleted in one transaction (8.9 s to 0.35 s
  at 3,000 branches), and a fresh clone is one transfer instead of a clone and a fetch.
- A container's default branch now tracks its remote, so `mani exec --all 'git pull --ff-only'`
  updates containers as well as plain clones. Before this, every container was skipped.
- `--filter=<spec>` for a partial clone; `container.filter` is the declared form now.

### Skill `fleet-manifest`, and the layout references corrected

A new skill for writing and checking `~/Devel/mani.yaml`: its two readers (`mani`, and the base's
tools through `fleet-decl`), why `mani describe` is not the effective configuration (it omits
`clone:`), adding a repository with a one-project proof, the rules that fail silently, and
`mani sync --parallel`. `docs/reference/repository-layouts.md`'s example had named the container in
`path:`; `path:` names `<container>/<default-branch>`. `sync: false` is documented as what it is:
`mani` never clones such an entry, not even by name, and treats it as ordinary once it exists.

## 2026-10-05

### The overlay's global gitignore must carry the base's defaults — ACTION, and it has since 2026-09-30

`~/.gitignore_global` is overlay-owned (git reads one global ignore file), so the base's default
ignores only reach a machine by being copied into the overlay's `dot_gitignore_global`. On 2026-09-30
the defaults grew (per-user agent state such as `.claude/settings.local.json`, `.claude/worktrees/`,
`CLAUDE.local.md`, `AGENTS.local.md`, `**/.claude/.cc-writes/`, and `.worktrees/`) and
`overlay-doctor` began checking for them, with no entry here, so an overlay written earlier drifted
without anything saying so.

- **ACTION, on every machine with a private layer:** run `sh setup/overlay-doctor`. If it reports
  `dot_gitignore_global lacks the base default`, it now prints the exact lines under `fix: append
  these lines`. Append them to the overlay's `dot_gitignore_global`, commit, apply the overlay.
  The authoritative list is every non-comment line above the marker in
  `overlay-skeleton/dot_gitignore_global.example`; future additions to it get an entry here.

### leak-guard names a present-but-patternless pattern file — ACTION if `~/.dotlocal/git-leak-*` holds only comments

A `git-leak-markers` or `git-leak-sensitive` file counts as configured by existing, so one holding
only comments and blank lines (a scaffold left behind) has always made the guard refuse every commit
in every strict repository on the machine, the dotfiles repositories included. The guard still
refuses, deliberately: reading an empty file as "no patterns" would let a truncated file switch it
off unnoticed. What changed is the message, which now names the file, says it holds no patterns, and
gives the fixes. `sh setup/overlay-doctor` also flags such a file in the overlay source.

- **ACTION, if the overlay ships a comment-only `git-leak-markers` or `git-leak-sensitive`:** either
  delete it (this machine has nothing to keep out; with no pattern file at all the guard passes
  everything) or add a pattern on its first non-comment line. Commit that in the overlay, apply it.

### Skill `working-across-repos` (formerly `mani-and-worktrunk`) is retired

Tested before retiring: sessions rarely reached for it, and with it loaded they did nothing
differently on the tasks it covered. Its `wt` material stays in `working-in-worktrees`. Applying
removes the deployed directory (`.chezmoiremove`).

- **If a private layer ships `~/.dotlocal/skills/working-across-repos.md`** (or the older
  `mani-and-worktrunk.md`), nothing reads it any more: move what it says to where it is met, such as
  a comment in the manifest it describes, and delete it.
- **If `skipSkills` lists either name,** the entry is now inert and can go.

## 2026-10-04

### Skill `mani-and-worktrunk` is now `working-across-repos` — ACTION on a machine with a private layer

The skill now covers `mani` and the repo manifest only. Its `wt` material moved into
`working-in-worktrees`, which already carried most of it. Applying removes the old deployed directory
(`.chezmoiremove`).

- **ACTION, if a private layer ships `~/.dotlocal/skills/mani-and-worktrunk.md`:** rename it to
  `working-across-repos.md`, or the skill stops reading it.
- **ACTION, if `skipSkills` lists `mani-and-worktrunk`:** list `working-across-repos` instead.

## 2026-10-02

**A private layer can now install skills from its own repositories.** List them in
`~/.dotlocal/skill-externals.yaml`, in the same shape as the base's public `skill_externals`, plus
`url` and `ref` for other hosts and tag names. `skill-externals-sync` installs each with git (this
machine's own credentials), pinned to its tag, after every base apply; it never overwrites a skill it
did not install and uninstalls one removed from the list. The overlay skeleton has the list and a
script that re-runs the sync when the list changes. Details: `docs/reference/private-layer.md`.

**Three new reference pages** under `docs/reference/`: `knowledge-base.md` (standing up `kb` and
loading its rules into sessions), `repository-layouts.md` (plain clone or bare container, and a tested
procedure to convert an existing clone), and `replacing-your-own-tooling.md` (mapping a machine's own
clone, worktree, skill and context scripts onto this setup, with a migration order).

**The private git config now overrides the base.** `~/.dotlocal/gitconfig` is included at the END
of `~/.gitconfig` instead of the start, so for any single-valued key the private value wins. Nothing
changes unless the private file sets a key the base also sets. One use: a domain whose commits already
carry its own AI attribution can turn off the base's co-author hook everywhere with
`[ai-coauthor] enabled = false` in `~/.dotlocal/gitconfig`.

**`remoteControlAtStartup` is no longer set by the base.** It is a per-domain choice, so a private
layer declares it if it wants it. A machine where the base set it keeps the value already in
`~/.claude/settings.json`; nothing to do unless you want it changed.

**The configured git hooks are documented by name, with how to switch each off** (per repository, for
the whole machine through `~/.dotlocal/gitconfig`, or the repo gates for one command):
`docs/reference/architecture.md`, under Git.

**The fleet manifest's schema is written down:** `docs/reference/fleet-manifest.md` lists every key in
`~/Devel/mani.yaml`, what reads it, what is required, and the allowed values, and the overlay
skeleton's `Devel/mani.yaml.tmpl.example` now carries every key, commented. ACTION only if your
manifest predates this: run `fleet-decl --check` and fix what it reports.

**Every private seam is documented in one place:** `docs/reference/private-layer.md` covers machine
data, the shell, git, ssh, packages, bootstrap stages, Claude Code (instructions, the settings
fragment and its merge rules, skill fragments), worktrees, the publish guard, the manifest, spelling,
the checks, and what a private layer cannot change.

## 2026-10-01

**ACTION (every clone made before this entry) — the history of `main` was rewritten.** Old commits
were reworded to remove machine- and project-specific details. The final files are unchanged, but
every commit from early on has a new id, so `git pull` refuses ("divergent branches" or "not possible
to fast-forward"). Check for local work, then move to the new history:

```sh
chezmoi git -- fetch origin
chezmoi git -- status --short          # anything listed is local work: keep it first
chezmoi git -- reset --keep origin/main
```


**ACTION (if a private layer deployed a leak-guard) — the leak-guard, `run-repo-gates` and
`hook-doctor` move into the base, with their git wiring.** `~/.gitconfig` now declares the six
configured hooks `hook.publish-guard-<event>` (to `~/.local/bin/leak-guard`) and
`hook.repo-gates-<event>` (to `~/.local/bin/run-repo-gates`) for pre-commit, commit-msg and pre-push,
and `~/.zshrc` runs `hook-doctor check --path <worktree> --quiet` once per worktree per day on `cd`.
An overlay that shipped its own copies must stop: remove its scripts and the cd-time check, delete
the same-named `hook.*` entries from `~/.dotlocal/gitconfig`, list the old script paths in its
`.chezmoiremove`, and apply the overlay **before** the base, so no machine runs two copies.

The guard is **off until the domain supplies patterns.** With neither
`~/.dotlocal/git-leak-markers` nor `~/.dotlocal/git-leak-sensitive` present it passes every commit;
with either, a missing or empty file for an active gate refuses. A domain that supplies them should
also add `probe-marker=<token>` to `~/.dotlocal/git-leak-policy` (a token its markers match, which
`hook-doctor` plants to prove the guard live). `overlay-skeleton/README.md` shows the four files, and
`overlay-doctor` reports the guard as Tier H.

**Run `fleet-decl --check` before applying.** `run-repo-gates` reads the manifest for any repository
that tracks its own gates (`.githooks/` or `.husky/`) and refuses a commit there when the manifest is
missing or unreadable; once the domain supplies patterns, the guard does the same for every commit.

`run-repo-gates` no longer runs a gate that git already runs natively: when the repository's hooks
directory (`core.hooksPath`, as husky sets it) is the gate's own directory or husky's `_` inside it,
it leaves the gate to git. Before this, such a repository ran its pre-commit twice.

## 2026-09-30

**ACTION (if a private layer managed `~/.claude/settings.json` or the status line) — the base now
owns both.** `dot_claude/modify_settings.json` merges generic preferences (editor mode, UI, the
status line) over the live file, then the domain's fragment: an executable at
`~/.dotlocal/claude/settings-declared` printing `{"declared": {...}, "retiredHooks": [...]}` for
plugins, hooks, sandbox paths and permission rules. `statusline-command.sh` moves here too. The
skeleton has a fragment stub and a `run_onchange_` script that re-applies this target when the
fragment changes.

*What changes for you:* move your private layer's declared keys into the fragment and stop managing
the two files there, in the same sitting as pulling this; until then both instances write them.

**Five skills and a tool move into the base** from a private layer: skills `naming-build-tasks`,
`cross-platform-tooling`, `fault-isolation`, `vetting-tooling`, `claude-config-layers`, and the tool
`lint-tasknames`. Each skill ends by pointing at an optional
`~/.dotlocal/skills/<name>.md` for what is specific to one domain. `tests/run-all.sh` now runs each
suite with the interpreter its shebang names.

**A machine can decline a base skill:** list it in `skipSkills` under `[data]` in
`~/.config/chezmoi/chezmoi.toml` (`skipSkills = ["seo"]`). `chezmoi init` keeps the value. Ignoring
stops future deploys only; remove an already-deployed skill by hand.

*What changes for you:* if a private layer used to deploy any of these, pull and apply it in the same
sitting, so both instances do not manage the same files. chezmoi will warn that the config template
changed; `chezmoi init` clears the warning and changes nothing else.

**ACTION — the base now owns `~/.claude/CLAUDE.md`.** It holds the operating standards true on any
machine, then imports `~/.claude/tooling.md` and `~/.dotlocal/claude/CLAUDE.md`, the domain's own
fragment: who the user is, whether usage is flat-rate or billed, how commits are signed, and any
further imports. A private overlay deploys that fragment; `overlay-skeleton/` has a stub for it.

*What changes for you:* before its first write, the apply copies a `CLAUDE.md` the base did not write
to `~/.claude/CLAUDE.md.before-base` and says so (chezmoi would otherwise replace it without asking).
If that copy appears, move what is specific to this machine's domain into the fragment, through the
overlay if the machine has one, then delete the copy. If an overlay used to manage
`~/.claude/CLAUDE.md`, pull and apply the overlay in the same sitting: until it has stopped managing
the file, both instances write it and the last apply wins.

**`overlay-doctor` now assesses the machine it runs on** (advisory; `overlay-doctor --machine` runs it
alone, with or without an overlay). It reports the git that runs and whether its configured hooks
actually fire, measured in a throwaway repository; every `git` on `PATH`, in order; the tools the base
expects (`git zsh jq yq gitleaks chezmoi mani wt claude`); the login shell; the OS; Claude Code's
version; and the top-level key names of any managed Claude Code policy. It prints versions, presence
and key names only, never a value or a path under the home directory, so its report can be retyped off
any machine. It ends by naming the two deeper checks, `claude-context-probe` and its background-session
mode.

**`claude-context-probe --fleet` measures Claude Code's background-session features** on the machine it
runs on: starting a named background session with a model and a settings `env` block, listing it as
JSON (and whether rows carry `pid` or `state`), the session's `TMPDIR`, its transcript, attach,
resume in the background, removal, respawn, which model aliases answer, and which of the tools a
session fleet uses exist. It starts one small session and a few one-line model calls, removes
everything it created, and prints versions and verdicts only. Run it in an ordinary terminal.

*What changes for you:* nothing required. After applying, run the doctor and read its assessment: a git
older than 2.54, or an older git earlier on `PATH`, means the configured hooks (the secret scan, the
co-author trailer) are skipped silently.

**`overlay-doctor` asks every private file for a reason (Tier P, advisory).** The setup is public by
default: a file the private layer deploys either states why it must be private, or its mechanism
belongs in the base with the private part supplied through a `~/.dotlocal` fragment, chezmoi data, the
repository manifest or an environment variable. The reasons live in `PRIVATE-REASONS` at the overlay's
source root, one `target-glob<TAB>reason<TAB>why` line each, with the reason one of `secrets`,
`identity`, `infra`, `domain-program`, `domain-context`. Tier P lists every deployed file that matches no
line; with no list it prints one advisory line.

*What changes for you:* nothing required. To adopt it, write `PRIVATE-REASONS` and add it to the
overlay's `.chezmoiignore`; the files it leaves unlisted are the ones to move to the base.

**Two `overlay-doctor` false results fixed.** A `run_` script of the same name in both layers was
reported as one file with two owners, failing a correct overlay: a script runs in its own instance and
deploys nothing. And a template's `.tmpl` suffix was kept in its target, so a plain file in one layer
and a template of the same target in the other went unreported.

**ACTION if a private layer deploys a `register-standard` skill.** The skill has shipped from the base
since 2026-09-29. A private copy of `~/.claude/skills/register-standard/` now collides with it, and
whichever layer applies last wins; the doctor reports the collision. Remove the private copy, and put
anything domain-specific in `~/.dotlocal/skills/register-standard.md`, which the public skill reads.

**`kb project --domain` never writes a repository's root context files** (2026-09-29). A domain's
slice of the projection is written inside the knowledge base (`index/projections/domains/<slug>`) or to
`--out`; a directory that is a repository root is refused, and the config's per-domain `repo` key is no
longer read. *What changes for you:* if a domain config relied on that key, point the importing file at
the slice instead.

**New since 2026-09-26, nothing to do:** `claude-context-probe` measures which context Claude Code
loads on the machine it runs on. `context-lint` and skill `project-context-file` check a repository's
agent context file against one shape; skill `project-documentation` and `context-lint`'s docs checks do
the same for `docs/`. `register` gains typed relations shown from both ends, `register related` and
cross-entry reports in `register health`; `register-lint` refuses malformed relations, and refuses a
`done` closure without its review line only in a register whose README sets a start date for that.
`doc-lint`'s `spec-dirs:` takes a one-segment `*`, and a spec archived in the commit that promotes its
decisions is judged by its staged copy. `adr-lint` reads a Living record's cadence only where it
declares one. New skills: `recording-what-you-learn`, `filing-bug-reports`, `scratch-copies`.
`claude-scratch-hook` cleans Claude Code agent scratch through lifecycle hooks, where the machine's
settings wire them; on Linux, a tmpfiles rule ages the same scratch hourly.


## 2026-09-26

**ACTION — every commit is now scanned for plaintext secrets, and refused without gitleaks.**
`~/.gitconfig` gains a configured hook, `hook.secret-scan`, on `pre-commit`, which runs the new
`~/.local/bin/git-secret-scan` in every repository. It scans the staged changes twice with gitleaks:
once with `~/.config/gitleaks/floor.toml` (gitleaks' default rules, which a repository config cannot
weaken), then with the repository's own `.gitleaks.toml` when it has one. Found secrets are
redacted from the output. A finding that is not a secret is allowed with a `gitleaks:allow` comment
on its line, or its fingerprint in the repository's `.gitleaksignore`.

*What changes for you:* install gitleaks before applying, or every commit on the machine is refused
with a message saying so. The base `Brewfile` now declares it for macOS (`brew bundle`); on Arch,
`pacman -S gitleaks`. On git older than 2.54 the hook is ignored silently, as with every configured
hook, so there is no scan at all there.

## 2026-09-25

**Commits made from a Claude Code session now get a Claude co-author trailer automatically.**
`~/.gitconfig` gains a configured hook, `hook.ai-coauthor`, on `prepare-commit-msg`, which runs the
new `~/.local/bin/git-ai-coauthor`. When `CLAUDECODE` is set (Claude Code sets it in its sessions and
in the shells its subagents run), the hook appends `Co-Authored-By: Claude (<model-id>)
<noreply@anthropic.com>` unless the message already carries an Anthropic co-author trailer. The model
comes from the session's transcript. It is best effort: a subagent's commit is credited to its
parent's model, and when the transcript cannot be read the trailer says plain `Claude`. Commits
typed outside a session are untouched.

*What changes for you:* nothing to do on a machine with git 2.54 or later. On an older git the
`hook.*` keys are ignored silently and commits stay unattributed; `git --version` tells you which
you have. To keep the trailer out of one repository, run `git config ai-coauthor.enabled false`
inside it.

## 2026-09-23

**macOS shells now put Homebrew ahead of the system directories.** `~/.zshenv` prepends
`/opt/homebrew/bin` and `/opt/homebrew/sbin` on macOS, and `~/.zprofile` prepends them again,
because `/etc/zprofile`'s `path_helper` runs between the two in a login shell and moves `/usr/bin`
back to the front. Before this, neither file added Homebrew at all, so a Mac where Homebrew reached
`PATH` some other way could still run Apple's older copy of a tool the base Brewfile declares.
Measured on one Mac: `which -a git` listed `/usr/bin/git` (Apple git 2.50.1) ahead of Homebrew's
2.55.0.

*What changes for you:* every Homebrew formula now wins over a same-named system tool in zsh. GUI
apps and launchd jobs do not read these files and still see `/usr/bin` first. To check a Mac after
applying, open a new login shell and run `which -a git`; Homebrew's copy should be listed first.

**`chezmoi apply` now refuses early on a Mac missing a REQUIRED Brewfile formula — ACTION if you
have never run `brew bundle` against a Brewfile that gained one.** A new `run_before_` script (macOS
only; a no-op elsewhere) reads the base `Brewfile`, finds every `brew "..."` line whose comment
carries the marker word `REQUIRED` (currently only `yq`), and aborts the apply with one message
naming the missing tool and the fix — rather than letting the failure surface later, unexplained,
deep inside whatever script first needed it. It checks with `command -v` plus a fixed prefix search
(`/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin`), never `brew` itself, so it stays fast and
silent when nothing is missing.

*What changes for you:* if an apply now refuses on this, run
`brew bundle --file "$(chezmoi source-path)/Brewfile"`, then re-run `chezmoi apply`. See the
Brewfile's own header for the `REQUIRED` marker convention if you are adding a new one.

## 2026-09-22

### worktrunk's user config is now GENERATED, from three layers — ACTION on a machine with a private layer

`~/.config/worktrunk/config.toml` is written by `wt-config-gen`, not deployed by any dotfiles layer.
Its sources: `~/.config/worktrunk/base.toml` (shipped here — generic settings only), an optional
private fragment at `~/.dotlocal/worktrunk.toml`, and a `worktrunk:` block on each project in the
repo manifest (`~/Devel/mani.yaml`, or `$FLEET_RECORD`). Applying this base runs the generator.

- **ACTION, if a private layer used to deploy `config.toml` itself:** it must stop, or the two will
  overwrite each other. Global private policy moves to the fragment; per-repo entries move to the
  manifest.
- **A machine with a manifest you edit by hand:** run `wt-config-gen` after editing it.
- **New tools here:** `wt-config-gen`, `wt-bootstrap` (dependency install for a new worktree, opt-in
  per repo with `worktrunk.bootstrap: true`), and `fleet-decl`, the manifest reader, which moved here
  from a private layer so a machine with only this base can read its own manifest. It needs the
  mikefarah `yq`, already required by this base.

---

## 2026-09-20

**New tool: `register-lint`** — checks a work register's entries against the contract its own README
states: the status vocabulary and which fields each status requires or forbids, where closed entries
live, that a closed entry carries a resolution and an open one a next action, and above all that a
closure condition is either written or its ABSENCE is declared in a fixed vocabulary. Not an ACTION on
its own; nothing changes until a repository chooses to call it.

**Why the absence needs a vocabulary at all, since this is the part that looks like ceremony.** A
checker cannot tell a real closure condition from a sentence explaining there isn't one — both are
just prose. Measured in one store before this existed: a checker written specifically to enforce "no
entry past `idea` without a closure condition" tested that the heading had some text beneath it, so
the literal string `TODO` passed it clean. A green run was fully compatible with the state the check
existed to prevent. Giving the absence a fixed spelling is what makes the check three-state — written,
declared absent, or unrecorded — and only the third can fail.

**It also reports a register whose finished entries sit in a directory named `archive/`.** Build
tooling commonly skips any path containing that word, because an archived tree is frozen and exempt
from checking, while a closed register entry is an ordinary document that must keep being checked.
The legacy directory is still READ, so a register can be linted before it is renamed — but the
fallback reports, so it can never be mistaken for a permitted spelling.

**What to do on an already-adopted machine:** nothing, until a repository you work in starts calling
it. When one does, that repository's commit hook will need this tool present — so apply the base
before pulling a repo that has wired it, or the hook fails on a machine that looks fine otherwise.


**New tool: `comment-lint`** — fails a source comment that depends on context the file cannot carry:
a record id from a tracker that lives elsewhere, a numbered unit of a plan the file does not contain,
a path under one user's home, prose that only resolves for whoever was in the room. Not an ACTION on
its own; nothing changes until a repository chooses to call it.

**Why it is installed rather than copied into each repository.** It is one file, on purpose. A
repository that gates on it calls it by name, so a rule tuned once takes effect everywhere at the
next apply. The alternative — a copy per repo — was tried first for two repos and abandoned: the
failure mode is silent, a category tuned in one copy and stale in another, with both copies still
passing their own tests.

**The trade-off, stated because it is real.** The gate now depends on a machine-level install rather
than travelling inside the repository. A checkout on a machine without this base has no gate, so any
caller must FAIL when the tool is absent rather than skip — a check that quietly does not run is
worse than no check.

**It carries no vocabulary.** The record ids it looks for are supplied per repository, through
`--markers`, `$COMMENT_LINT_MARKERS`, or `.comment-lint-markers` at the repository root. A built-in
list would be un-shippable in a public repo and would make the tool un-installable in precisely the
places that need it. With nothing configured, that one category reports itself INACTIVE on stderr
rather than passing in silence.

---

## 2026-08-31

**The zsh prompt now carries a one-character machine tag** — `[<tag>]` normally, `[ssh:<tag>]`
when the shell is an SSH session. Not an ACTION: the base ships the mechanism plus a generic fallback (the
first character of the short hostname), so it works with no overlay change.

**Optional overlay input:** the hostname → letter mapping is personal, so it is not in the published
base. Your private layer may set `FLEET_TAG` before the prompt is built to choose the letter.

Two things about the shape, so nobody "improves" them back: it is a bracketed LETTER rather than a
colour, because colour does not survive a monochrome terminal, a screenshot, a recording or a theme
change, and it is the first cue to fail a reader with a colour-vision or single-eye difference — the
colour here is decoration on top of a cue that already works without it. And SSH costs nothing: a
remote shell renders its prompt on the REMOTE host, so it tags itself correctly with no forwarding
and no client-side logic.

---

## 2026-08-30

**BREAKING IF YOU DO NOT PULL — the nvim `snacks` fork pin moved off sourcehut, and there is a
date on it.** sourcehut's terms now prohibit LLM-produced content and that forge is being vacated on
**2026-09-10**. This pin was the only thing in these dotfiles that would actually break: lazy.nvim
clones it on every machine, so left alone it fails on the next plugin install or on any fresh
machine — and it presents as *"Neovim is broken"* rather than as a forge shutting down, which is why
it earns a loud entry rather than a quiet fix.

It points at **github** rather than the self-hosted forge deliberately: this is cloned on
machines where no personal account is logged in, so the URL has to resolve as an anonymous,
unauthenticated HTTPS clone. That is the same constraint that already puts the public base there.
The `pending-upstream` branch was pushed to the github fork first — swapping the URL alone would
have failed on a missing branch, or, with the branch line dropped, silently fallen back to plain
upstream and reintroduced the image bug with nothing on screen to say why.

**Also nvim: the puppeteer browser-resolution block was deleted by accident and restored in the same
window.** If you pulled between those two commits, pull again. Without that block, puppeteer
downloads its own vendored Chrome (~150 MB) outside package management instead of using an
already-installed browser for mermaid rendering.

**ACTION (any machine you drive non-interactively — macOS especially) — `chezmoi-overlay` now
resolves the chezmoi binary itself, and an earlier "nothing pending" reading may have been false.**
It used to `exec chezmoi` bare. Over ssh on a Homebrew machine `/opt/homebrew/bin` is not on the
PATH that `.zshenv` builds, so the wrapper was reachable and its dependency was not: exit 127.

The quiet shape of that failure is why this is code rather than a note. A caller that FILTERS the
output — grepping for diff headers to see what is pending — gets an empty result and reads it as
"nothing pending, machine in sync", which is the exact inverse of the truth. Measured on the darwin
CI node: the overlay was three commits behind and reported no pending changes. It now resolves via
`command -v`, falls back to the usual prefixes, and exits 127 naming the PATH it searched.

*What to do:* re-run `chezmoi-overlay diff` and trust that reading rather than an earlier one taken
from a non-interactive shell.

**New: `ui-shot` and the `visual-review` skill — and `ui-shot` is already FROZEN.** It renders a page
headless and always produces TWO captures: the whole page, and the changed region at native scale.
The second is the entire point — a full-page screenshot rendered into a transcript is scaled down,
so a 1px border or a subtle divider is simply not present in what the reviewer sees, and "I looked
at it" becomes false confidence rather than a lie.

**Pulling this downloads nothing.** It resolves the PROJECT's playwright (shallowest `node_modules`
searching down from the repo root, which covers the three layouts in use) and fails loudly rather
than installing or falling back to a global one — so on a machine with no project playwright it is
simply inert. There is deliberately no `--headed`: a visible window is an unrequested interruption
of whoever is at the keyboard.

FROZEN on the day it landed, and the freeze is in the script's own header: **do not add flags.**
Visual-review tooling belongs in a shipped package that projects depend on, with its guiding skill
riding along, not developed globally here. What settled it: two projects independently asked for
authentication, and auth is irreducibly project-specific — a global tool cannot hold per-project
auth, route matrices or viewport sets. Keep using it; it works and was validated against real pages.
But a new capability belongs in the package. Known gaps left for it to inherit: authentication,
per-project route/viewport matrices, forced-colors emulation, and a combined index across runs.

**`overlay-doctor` gained a Tier V advisory check for `allowedSignersFile`, and it NEVER gates.**
`allowed_signers` is a shared asset — every signing repo on a machine points at the same file, so
one absent or empty copy degrades signature VERIFICATION everywhere at once, silently.

Advisory rather than required, deliberately: signing is legitimately disabled where an agent sandbox
cannot reach `~/.ssh` at all, and requiring signers there would turn a correct setup into a hard
failure — the cry-wolf outcome this doctor already avoids elsewhere. Three outcomes: no
`allowedSignersFile` configured reports `info`; a value pointing at a missing file reports
`advisory`; a file present but with no principal lines also reports `advisory`, because a
comments-only file looks populated and verifies nothing. **On a machine where signing is off by
design, a line here is the expected output, not something to fix.**

**`portability-lint` gained a bash 3.2 rule.** `empty-array-nounset` — under `set -u`, bash 3.2
aborts on `"${arr[@]}"` when the array is empty. macOS ships bash 3.2, so this is a macOS-only abort
that a Linux run cannot reproduce and a reviewer cannot see.

---

## 2026-08-29

**ACTION (KB repos only) — `kb install-hooks` now writes a wider hook; re-run it to pick that up.**
`kb` 0.3.0 adds `kb index --check`, the missing sibling of the existing `kb project --check`, and
the generated pre-commit now runs all three checks (`lint`, `project --check --if-present`,
`index --check --if-present`) instead of `lint` alone. An already-installed hook is NOT rewritten
by pulling the base — it is a file in each repo's `.git/hooks`, which chezmoi does not manage — so
a machine keeps the old lint-only hook until you re-run `kb install-hooks` in that repo. Nothing
breaks if you don't; you simply keep the old, narrower gate.

Why it exists: a KB has two derived outputs, and only one of them was checkable. Between
2026-08-17 and 2026-08-29 a KB on this fleet left `index/sources-of-truth.md` unregenerated —
missing an entry for a topic adopted in that window, plus four superseded descriptions — while
every projection stayed correct. The fresh layer is what hid the stale one.

**New: `portability-lint`** — finds GNU-only shell spellings that break on BSD/macOS. Run it in
any repo (`portability-lint`, or `portability-lint PATH...`); `--list` prints the rule table,
`--strict` fails on warnings too. Ten rules at the time of writing, each probed against a real macOS userland rather
than recalled — the table has GROWN since, and `portability-lint --list` is the live source
rather than this list: the in-place sed flag (no portable spelling exists — use temp-file + mv), `\t` inside a
sed/grep bracket expression, `stat -c`, `date -d`, `base64 -w`, `grep -P`, `find -printf`,
`timeout`, the `${TMPDIR:-/tmp}` trailing-slash trap, and a quoted `wc -l` compared as a string.

It deliberately does NOT flag `readlink -f` or `xargs -r`, which are commonly listed as GNU-only and
both work on modern macOS. An over-broad portability claim is worse than none — it sends you to
write a workaround for a problem you do not have, and costs trust in the rules that are real.

The two-spelling idiom (`stat -c … || stat -f …`) is the recommended FIX and is exempt, including
when the GNU attempt and the BSD fallback are on different lines. Suppress a genuine single-platform
case with `# portability-lint: ignore [rule,...]` on the line, or `# portability-lint: disable-file`.
Needs python3 (present on macOS and here); targets 3.9, which is macOS's system version.

ShellCheck does not overlap with this — it models shell syntax, not the userland of the commands you
invoke, and was verified silent (exit 0) on every rule above.

**Nothing ran the test suite — now something does.** The base ships 20 suites and had no
runner, no CI and no hook; they were run by hand, one file at a time, when someone remembered.
Added `tests/run-all.sh` (`sh tests/run-all.sh [filter]`, ~10s for all of them), and the git-hooks
installer now also writes a `pre-commit` into the source repo that runs it when anything under
`private_dot_local/bin/`, `setup/` or `tests/` is staged. Docs- and config-only commits are not
taxed. Escape hatch for a deliberate WIP commit: `SKIP_BASE_TESTS=1 git commit …`.

Judge suites by EXIT CODE, not by grepping for a `PASS` line — the suites do not share one
convention (`test-git-snapshot.sh` ends in `passed 13, failed 0`), and an ad-hoc grep-based runner
reports it as failing while it is green. That misreport happened on the first whole-suite run.

**Fixed: a tracked symlink in the base had been dangling since the `naming-build-tasks` skill moved
to the private layer.** The move was deliberate; the base's pointer at it was simply not removed
with it. The only symptom was `chezmoi: stat …: no such file or directory` on stdout from
`chezmoi execute-template` / `chezmoi diff`, which silently corrupts the output of anything
capturing them. New `tests/test-repo-hygiene.sh` fails on any dangling TRACKED symlink.

`--check` remains STRICT by default (a KB with content and no generated output is drift).
`--if-present` downgrades "never generated" to a pass, and exists for the generic hook, which has
to work in a KB that has deliberately published nothing yet. A repo that always publishes should
gate with the strict form, which additionally catches a DELETED output.

**New: `kb` enforces a size budget on the Tier-0 projection — opt-in, and per KB.** Set
`projection_max_bytes` in that KB's own `kb.toml`. No key means no check, so nothing changes for a
KB that does not set one — and separate instances (personal, work) can carry different ceilings.
`kb project` prints usage as a percentage; `kb project --check` treats over-budget as drift, so a
generated pre-commit refuses the commit that pushes it over.

It checks the **freshly rendered** projection, not the committed file. Checking the committed one
would pass the very change that pushes it over, since the committed file is by definition the
pre-change size.

Bytes rather than tokens, deliberately: bytes are exact and free to measure, while a token count is
an estimate that varies by tokenizer — and a budget that is precise about the wrong unit invites
arguing with it. Why it exists at all: the projection loads into EVERY session at startup, so its
size is a tax paid per session forever, and it only ever grows because every amendment adds and none
subtracts. The point is not the number, it is the forced choice — adding a rule means deciding what
leaves.

**The git-hooks installer now clears inherited `GIT_*` variables before running the suite.** Git
exports `GIT_DIR`, `GIT_INDEX_FILE` and friends into a hook, and everything the hook runs inherits
them — `GIT_DIR` in particular makes ANY directory look like a repo, so a test asserting "this is
not a repo" fails. Measured: a suite reported failing during a real commit while passing standalone.
A gate that cries wolf gets disabled, so they are cleared.

---

## 2026-08-15

- **`chezmoi-overlay` is now a real script**, not a zsh function (`~/.local/bin/chezmoi-overlay`).
  It previously did not exist in non-interactive shells, so `ssh <host> 'zsh -ls'` reported
  "command not found". No action: the command behaves identically, and now also works over SSH and
  from scripts.
- **`nm-applet` no longer autostarts.** The fleet runs iwd + systemd-networkd + systemd-resolved, so
  the applet had nothing to manage; it is suppressed by `~/.config/autostart/nm-applet.desktop`
  (`Hidden=true`), which covers every WM rather than one config at a time. **ACTION only if a machine
  genuinely uses NetworkManager** — delete that file there.
- **`overlay-doctor` got stricter and more correct.** It now recognises required pieces authored as
  `.tmpl`, and enforces the disjointness rule it previously only stated: the same target *file*
  managed by both layers is now a `CONFLICT`. **ACTION:** re-run it; a machine that was quietly
  co-owning a file will now be told.

## 2026-08-01

- **Brewfile include direction corrected: the BASE includes the overlay's role file.** The earlier
  (superseded) shape had `Brewfile.role` `instance_eval` the base — the inversion. A machine still
  carrying the old shape double-evaluates. **ACTION:** in your overlay, `Brewfile.role` must contain
  *only* this domain's additions; delete any `instance_eval(.../chezmoi/Brewfile)` line from it.
  _(This is the change that reached a machine silently and had to be fixed by hand. It is the reason
  this changelog exists.)_

## 2026-07-25

- **The overlay must supply its own `.chezmoi.toml.tmpl`.** Overlay config is now rendered from a
  template the overlay provides, and it is enforced. **ACTION:** an older overlay without one is
  non-compliant — author it (the base's `overlay-skeleton/` shows the shape).
- **`Devel/mani.yaml.tmpl` is a required Tier-C overlay piece** (the fleet repo manifest).
  **ACTION:** author it in the overlay if missing; `overlay-doctor` will flag it.

## 2026-07-10

- **Private spell tier renamed** `personal.utf-8.add` → **`private.utf-8.add`**. **ACTION:** rename it
  in the overlay; the old name is no longer read.
- **Commit signing moved to the overlay.** The base no longer carries signing config. **ACTION:** the
  overlay's `gitconfig` must define `user.signingkey` (and `gpgsign` where this domain signs) — the
  doctor treats an identity without a `signingkey` as incomplete.
- **`overlay-doctor` added.** Run it after any base update to see whether the overlay still satisfies
  the current standard.

## 2026-07-09

- **The full leak-guard is overlay-owned**; the base ships only a generic pre-push floor. No action
  for a machine that already has the guard; a machine without one is unguarded **by design**
  (home-only), not broken.

## Earlier

Before this file existed, shape changes were communicated only by reading the diff. If you are
adopting a long-dormant machine, do not trust this file to be complete for that era — run
`overlay-doctor`, `chezmoi diff` and `chezmoi-overlay diff` and treat their output as authoritative.
