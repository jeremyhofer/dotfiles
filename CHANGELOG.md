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

## 2026-12-29 (entering a folder runs far less that a repository names, and one race stays open; open new shells)

A repository's own config can name programs, and a sandboxed session can write such a repository. The
prompt's `git status` and the `hook-doctor` check on entering a folder ran them outside the sandbox.

- After the apply, open a new shell (`exec zsh`). A shell that stays open keeps the old behavior.
- Still open: the check on entering a folder reads the folder's config first, and its probes read it again.
  A session which changes that config during the check can still get a program run.
- The prompt asks `repo-read` for its mark of changed files. `?` stands in place of the mark where it gets
  no answer, as inside a submodule or at the root of a bare container. A filter or `core.autocrlf` can now
  show an unchanged file as changed. On a loaded machine the mark takes about half a second to appear.
- The check on entering a folder is `hook-doctor check --path <top> --quiet --on-entry`. Where the folder's
  git config holds a key outside a short list, it probes nothing and prints one `NOT-CHECKED` line.
  `hook-doctor explain NOT-CHECKED` has what to do. It says the same where git has not read the config
  in 10 seconds. A pipe elsewhere in the folder can still make the check wait.
- On entry the secret scan is probed at pre-commit and at commit-msg with every other hook on that event
  switched off. So no other commit hook can start a program of the folder there.
- That check starts from `/`, with mise's shim folders off `PATH`. A hook program that only a shim gives
  reads as missing there, and a `NOT-CHECKED` line says so.
- `repo-read changed` takes `--moved-submodules`, which reports a submodule whose commit moved. It now
  takes `core.filemode` from the repository's config file. Where a git folder has no index and `HEAD`
  names a commit, plain `changed` gives no answer. `--flags` and `--ignored` answer there as before, and
  now refuse `--moved-submodules`.

## 2026-12-29 (the base's tools know a source folder; ACTION only for a layer that has a `.chezmoiroot`, or before it gets one)

- `overlay-doctor` reads a layer in either form and gives the same lines. `skill-page-check` finds
  `.skill-page-limits` in `setup/` or at the top; with both, the one at the top is refused.
- `install-test-gate` ends with 1 on a folder inside a checkout that isn't its top. It used to install
  nothing and end with 0.
- Its hook, with `--paths`, refuses each commit while the pattern matches no tracked file in the folder
  `.chezmoiroot` names. It also refuses while that file holds a path chezmoi refuses.
- **ACTION** before a private layer moves: in its `install-test-gate` script give
  `{{ .chezmoi.workingTree }}`, and name the folder in `--paths`, as the skeleton's example does. Apply
  that before committing the move.
- `overlay-doctor` no longer reports a `run_` script's name as `exact_` or `remove_`.

## 2026-12-29 (`setup-overlay` no longer applies a private layer that is installed; nothing to do)

- **`setup-overlay` runs once more at the next apply.** On an installed machine it ends at once with
  "overlay: installed before, so it isn't applied now". To apply the layer, run `chezmoi-overlay apply`.
- **Where the layer's clone or its config is gone,** `setup-overlay` names it and gives the steps that
  bring it back.
- **`deploy-layer-fragment` runs once more too.** With `~/.dotlocal/claude/settings-declared` there, or
  `CLAUDE_SETTINGS_FRAGMENT` set, it does nothing. Else it clones the layer if the clone is gone. Where
  the layer's source holds that file for this machine, it writes a missing config and applies the layer's
  `~/.dotlocal`, and `~/Devel/mani.yaml` where none exists.
- **A broken install leaves a mark,** `~/.config/chezmoi/overlay/setup-unfinished`, and goes on at the
  next apply. If you finish such an install by hand, delete that file.
- **A record that can't be read ends the script with 1.** `chezmoi-overlay state dump` shows the fault.
- **Both scripts read `.chezmoiroot` as chezmoi does.** A path that chezmoi refuses, or one that names no
  folder, is said, and nothing is written from it.

## 2026-12-29 (`publish-check` and `suite-map` know a repository whose files lie in a folder; nothing to do)

- `setup/publish-check` and `suite-map` know a repository whose files lie below the folder that
  `.chezmoiroot` names.
- A path that only moved there, or back, needs no changelog line. A rename now needs both names.
- `publish-check` stops with 2 when its source folder misses a tracked tool or skill.
- **Nothing to do.**

## 2026-12-29 (a test holds that chezmoi's state database stops an apply in a sandbox; nothing to do)

- chezmoi opens its state database in `~/.config/chezmoi` for writing before it reads the source. The
  sandbox lets no session write there, so an apply in a sandboxed command stops before it changes a file.
- No rule is new. `tests/test-apply-database-stop.py` holds the stop, and `docs/reference/sandbox-grants.md`
  says what it needs: a running sandbox, and a database that already exists.
- **The limit:** an apply that names another database or configuration passes it.

## 2026-12-29 (`apply-status` shows the time of an apply's checks apart from the rest)

- **A new ledger event, `checked`.** The pre-apply hook writes it when its suites pass, with their
  counts.
- **Two new times, with no limit of their own.** `status` shows `start` to `checked`, and `checked`
  to the end, or says that the split isn't known. `--json` has them in each instance's `budgets` as
  `split`, with the keys `checks_seconds` and `after_checks_seconds`.
- **The time limit is as before.** It covers the whole wait, from `start` to `deployed` or `refused`.
  An apply that stops after its checks is now reported too. The exception is where the apply before
  it has no end either. The ledger then can't tell whose `checked` line it is.
- **There is nothing to do.**

## 2026-12-29 (an apply no longer asks about `~/.config/nvim/lazyvim.json`)

- **LazyVim writes that file itself, so chezmoi asked at an apply whether to overwrite it.** Its source
  is now `dot_config/nvim/create_lazyvim.json`: an apply writes it only where it is missing, and keeps
  an existing one as it is. A machine that has the file needs nothing.
- **Extras no longer travel between machines through the source.** A change to the source file reaches
  only a machine without `lazyvim.json`, and the Neovim autocmd now re-adds only `lazy-lock.json`. To
  give new machines one machine's extras, copy its file over the source file and commit that. To take
  the source's file on an existing machine, delete `~/.config/nvim/lazyvim.json` and apply.

## 2026-12-29 (`seam-probe` removes only listed names, and `python39-lint` refuses more; ACTION for your own suite, or a repository that runs `python39-lint`)

What `seam-probe` may remove:

- ACTION, only where a private layer has its own `seam-probe` suites: each case lists every repository
  it builds in `fixtures`. It lists every plain folder it makes in the new key `folders`. `fixture repo`
  and `fixture folder` refuse another name. A script removes a folder with `seam-probe fixture remove`
  or `fixture folder`, not `rm -rf`.
- Clean-up no longer acts on the run's record. It removes listed names, and stops and removes the
  sessions that `claude agents` shows as this run's. A second run of a suite is now refused.
- `session stop`, `resume`, `rm` and `term` act only on such a row. A link at the sandbox folder
  (`~/.claude-probe-sandbox`, or `SEAM_PROBE_SANDBOX`) is now refused.
- `red` and `verify` now name what an earlier run left, before they ask to start, as `run` does.
- A session whose row names a relative worktree path that leads outside the suite's folder is left,
  with the command printed.
- `claude` no longer gets the `PYTHONSAFEPATH` that the tool sets for a case script.

The case `shared-repo-seats deny-missing`. On Claude Code 2.1.355 the plant `deny-dropped-present` read
BLIND: the file held with the `denyWrite` line left out. Claude Code holds an existing
`<repo>/.git/commondir` read-only itself.

- A PASS of the arm `present` now says that it does not tell Claude Code's protection from the line.
- `commondir-changed-outside` replaces the plant. It writes other text into the file from outside the
  sandbox, so it proves the watcher and the judge, not a session.
- A command that a PreToolUse hook refused makes an arm or a reading DENIED, unless it already FAILs.
  Before, a hook that refused the delete counted as the sandbox holding the file.
- The delete attempt is `rm`, not `rm -f`, so that a guard against forced deletes does not answer for
  the sandbox.

An older Python:

- `deny-missing` and `overlap-lists` read TOML, which takes Python 3.11. The `python3` first on
  `PATH` can be older, as macOS's is, or not start. Every arm then reads SKIPPED and says why.
  Before, the case built its fixture and then read INCONCLUSIVE.
- `python39-lint` refused a top-level `import tomllib` only. It now refuses each standard module that
  Python 3.9 lacks, wherever the import runs as the file loads. An import guarded by
  `except ImportError`, `suppress(ImportError)`, `TYPE_CHECKING` or a test of `sys.version_info` passes.
- **ACTION** where a repository's own hook runs `python39-lint`: run `python39-lint --tracked` there
  once. Move each import it names into the function that uses it, or guard it.

The scripts of `attached-stop`, `deny-missing` and `overlap-lists` changed, and so did those of other
cases that rebuild a folder. A case whose script changed reads NOT-SEEN-RED until you run
`seam-probe verify SUITE CASE` again from a plain terminal. Nothing else has to be done on a machine.

## 2026-12-29 (`asks replace`: a question that a better one replaces leaves the list; nothing to do)

Nothing to do.

A seat that asked a better question could not withdraw the old one, so both stayed on the list of what waits
on the human. `asks replace <old> <new>` now closes the old one and names the new one.

- Only the seat that asked both questions may do this, or the director for any two. A disputed id is for the
  director only.
- It is refused for an id that does not exist, the same id twice, and a loop. So is an old question that is
  answered or already replaced, and a new one that is itself replaced.
- `asks list` leaves the old question out, and so do the start texts. `asks show <old>` says which question
  replaced it, who said so and when, and which one is open now.
- Each seat that asked the old question, or that it names, sees the new one under `asks list --mine`. At its
  start it is shown the answer to the new one, with a note of what that one replaces. A chain works the same way.
- `asks answer` refuses a replaced question and names the one that is open now.
- Where two sessions wrote an answer and a replacement of one question at the same moment, the answer stands.
  `asks show` says both.
- A version of `asks` from before this entry skips the new record with a warning, and still lists the old question.

## 2026-12-29 (critic: it questions the options; claude-dispatch-hook asks its order for them; nothing to do)

- The `critic` agent now lists a design's options itself before it reads the proposal. It reports them
  under the heading **Options**, before its verdict. Its report opens with **Question**: the list of
  what the question reaches, and the verdict on it.
- Where a private layer runs `claude-dispatch-hook require-model --order`, the hook now checks a
  `critic`'s order. The order needs "Options: open" with a "Read first" and a "Then open" list, or
  "Options: settled by" and a record's id or the path of a file. Words may follow "open". A line in a
  code block doesn't count, and a line in a quote block does.
- That refusal quotes the line it read and says what to write. An older list of work forms, without
  these names, skips the check. One refusal now names every fault, a refused Fable model among them.
- The hook also refuses a `critic`'s order with no line that starts "Reaches:". The line names each
  project, machine and service that the choice reaches, and each one left out with the reason, after
  the colon. A placeholder such as "TBD" doesn't count.
- The `critic` first asks if the question is the right one, and lists the reach itself.
- A page with a choice names its reach, in its head too. A reader's "too small a question" widens the
  page, or goes into the message to the human. Skill `handing-over-work` says so.
- Where the record that an order names doesn't settle the choice, the `critic` treats the options as
  open. A recommendation that changed to another option goes to a fresh `critic`.
- An architecture choice now reaches the human only after a `critic` with open options. A technical
  design or decision names its specifics. Skill `handing-over-work` and the start file say so.
- The skill's parts on automated checks moved to `dot_claude/skills/handing-over-work/references/checks.md`,
  to keep its page within the size limit. Its parts on goals pages and register reviews moved to
  `references/goals-and-reviews.md`, beside it.

## 2026-12-29 (both commit guards read what is staged a second time, at `commit-msg`; nothing to do)

- Git runs `git-secret-scan` and `leak-guard` before a repository's own commit gate. What was staged while
  that gate ran got into the commit, and neither guard had read it. Now both also read what is staged at
  `commit-msg`. Their run at `pre-commit` is unchanged.
- The entries `hook.secret-scan` and `hook.publish-guard-pre-commit` each name both events. One
  `enabled = false` switches that entry off at both. The commit message keeps its own entry,
  `hook.publish-guard-commit-msg`.
- A refusal at `commit-msg` comes after you wrote the message. It says where Git keeps the message, until
  the next commit.
- **A new refusal:** what another session stages while your editor is open is refused at `commit-msg`,
  though your commit would not hold it. Take each such file out of the index with
  `git restore --staged <file>`, then commit with the kept message:
  `git commit -e -F <the file that the refusal names>`. That is a new commit: after `--amend`, `-v` or
  `--author`, give those options again, and look at the message in the editor.
- **A second new refusal:** a merge with no conflict that is refused at `commit-msg` stays open. `git commit`
  there runs `pre-commit`, where `leak-guard` reads all that the merge brings in. It can refuse it again
  for a line that a parent holds. Run `git merge --abort`, and merge again. Before the abort, look at
  `git status` for every file that another session staged. Unstage each one, not only those that the
  refusal names: the abort deletes a staged new file and reverts a staged edit.
- Before `git restore --staged`, compare with `git diff <file>`: where the staged version differs from the
  disk, the command can drop its only copy.
- One renamed file makes `leak-guard` refuse a clean merge each time. One side renamed it, and only the
  other side holds an old finding in it. Merging again does not help. First take the line out on a
  branch.
- `git-secret-scan` names a project's allowances on every run, so a commit there now shows those lines twice.
- `git merge` with no conflict runs `commit-msg` and no `pre-commit`, so both guards now read such a merge.
  At `commit-msg` they judge only the lines that are new against every parent.
- **Still missed:** `git commit --no-verify`, `git merge --no-verify`, a plain `git rebase`, a fixup
  or squash in one, `git rebase --continue`, `git am`, and a cherry-pick or revert with no conflict.
  Git runs neither event there. A line that is staged during the gate and unstaged again before
  `commit-msg` is missed too. `commit-msg` runs after the editor closes, so that gap lasts as long as
  the editor is open.
- `hook-doctor` probes both events. It names the leak guard's second read `commit-msg/staged`.

## 2026-12-28 (`git-lockfile-lint` refuses unread configurations; ACTION for an untracked, unreadable or rule-less one, or a committed link lockfile)

lockfile-lint swallows an error in its own configuration. It then checks nothing and reports success,
so a changed lockfile went through the hook. A commit that stages a lockfile is now refused (exit 2)
when the package's configuration:

- is not tracked, or differs between the working tree and the index;
- is a link that does not lead straight to a file in the repository;
- stands beside a place cosmiconfig can read its own settings from: a `cosmiconfig` key in
  `package.json`, `package.yaml` or a `.config/config.*` file;
- is not loaded, or starts no rule.

A broken `package.json` counts as a configuration. The commit is also refused where lockfile-lint
loads a configuration that the hook does not see. A commit with no lockfile is judged as before. So
is a regular lockfile in a package with no configuration, where lockfile-lint loads none. The one
exception: a `package.json` added with `git add -N` only is refused until it is staged.

- **ACTION** for a repository whose configuration is untracked, cannot be read or starts no rule.
  A configuration is a `lockfile-lint` key in `package.json`, a `.lockfile-lintrc*` file or a
  `lockfile-lint.config.*` file. Commit it, mend it, or give it a rule, such as
  `"validateHttps": true`. A configuration that starts no rule was checking nothing.
- The hook reads lockfile-lint's debug output, as version 5.1.1 writes it. A version that writes
  none has its configuration refused.
- A file that a configuration imports is still read from the working tree.
- A configuration file whose line endings Git converts is refused. Staging it does not clear that.
- A package folder whose path holds `%` with a letter, or `%%`, has its configuration refused.
- **ACTION** for a repository whose lockfile is a committed link: commit a regular file in its
  place. A staged lockfile that is a link or a submodule is now refused (exit 2). A lockfile that
  changes from a link to a regular file is now judged. Both reach every repository, with or
  without a lockfile-lint configuration.

## 2026-12-28 (`hook-launcher` and `git-lockfile-lint` start no mise shim; ACTION for a layer that uses `hook-launcher`, or a machine with no `node` below)

Git starts the hooks in the repository, often outside any sandbox. `hook-launcher` asked the `python3`
on `PATH` whether it would start. Where that was mise's shim, it read the repository's `mise.toml`,
which a session can write, and a command in that file ran. The launcher now starts only the tool
it is given. `git-lockfile-lint` asked that shim for `node`, so it now picks a `node` itself.

- A tool whose first line is `#!/usr/bin/env python3` runs on `/usr/bin/python3 -I`.
- A tool that asks `env` for any other program is refused with exit 2. So is a tool not given by a
  full path, and one whose first line names no full path (`#!python3`).
- The line that named a fix for mise (`mise trust`, `mise install`, the SOPS key) is gone, from the
  launcher and from `git-lockfile-lint`. Neither asks mise anything.
- `git-lockfile-lint` no longer takes `node` from `PATH`. It takes the highest release that mise or
  fnm installed below your home folder. Else it takes `node` from `/opt/homebrew/bin`,
  `/usr/local/bin` or `/usr/bin`, in that order. That is not always the release your repository
  declares. lockfile-lint's `PATH` is that folder, `/usr/bin` and `/bin`.
- Every session's file tools are now denied `~/Library/Application Support/fnm` and `~/.fnm` too,
  because `git-lockfile-lint` may start a `node` from there. The other release folders were denied before.
- They are denied `~/.config/git` as well. Git reads `config` there beside `~/.gitconfig`, which was denied
  before, and a program named in either starts outside the sandbox.
- **ACTION** where a machine has `node` in none of those places. A commit of a lockfile is refused
  there. Install `node` for the machine, into `/opt/homebrew/bin`, `/usr/local/bin` or `/usr/bin`.
  That is the way with nvm, a `mise link`, a moved `MISE_DATA_DIR`, `FNM_DIR` or `XDG_DATA_HOME`,
  and with neither mise nor fnm. Where mise or fnm keeps its releases in its usual folder,
  `mise install node@lts` from your home folder, or `fnm install --lts`, works too.
- A lockfile-lint that breaks, or that reads no file, refuses the commit and says that the lockfile
  was not judged. A configuration that it cannot load is refused too: see the entry above.
- **Not covered by `git-lockfile-lint`:**
  - On a Mac, no rule covers `/opt/homebrew/bin` and `/usr/local/bin`.
  - A link that a person made to a `node`, or to a folder that holds one, is followed anywhere. Only
    a link in place of a release's own folder is skipped.
  - An old or broken mise or fnm release is taken before the machine's own `node`, and can refuse a
    good commit. Install a newer release, or remove the broken one.
  - lockfile-lint itself is the repository's code, from its `node_modules`.
- **Still started by a bare name,** and so looked up on your `PATH`:
  - `sh` in `dot_gitconfig`;
  - `git`, `codespell`, `gitleaks`, `grep`, `yq` and other programs inside the guards;
  - `python3` in the native `pre-commit` hook that `install-test-gate` writes.

  Where `python3` is a mise shim, that native hook still reads the repository's mise file.
  `run-repo-gates` also puts the repository's `node_modules/.bin` first on `PATH`.
- `setup/external-pins`, which every apply runs, also starts with `/usr/bin/python3 -I`.

**ACTION** where a hook of your private layer runs a tool through `hook-launcher`: name the tool by
its full path. Start its first line with a full path, or with `#!/usr/bin/env python3`. A Python tool
there gets the standard library and what is installed for `/usr/bin/python3`, and cannot import a
file beside it.

## 2026-12-28 (installed Python tools start with the system's Python; ACTION on Python below 3.11, or with a copied trust script)

The Python tools in `~/.local/bin` and `~/.local/share/git-secret-scan` now start with
`#!/usr/bin/python3 -I`. Before, each took the first `python3` on `PATH`. Where mise's shims come
first, that shim reads the mise file of the current folder, and a session can write that file. Five
keep their old first line for now: `alert-digest`, `claude-message-stamp-hook`,
`claude-mise-path-hook`, `claude-usage-override` and `claude-writing-hook`.

- A tool run this way no longer gets mise's `[env]` for the folder it starts in, and neither does a
  program that it starts. A private layer that relied on that sets the variable another way.
- `-I` also ignores `PYTHONPATH` and the user's own package folder. An `image-bump` descriptor can
  import the standard library and what is installed for `/usr/bin/python3`.
- `lint-tasknames` reads TOML, so it hands over to the Python 3.15 that the entry of 2026-12-25 names, where
  `/usr/bin/python3` is older than 3.11. Without it, a run that reads TOML is refused.
- On such a Python, `mise-fleet-trust` cannot check `~/.dotlocal/mise/miserc.extra.toml` for valid
  TOML, and says so.
- `comment-lint` finds docstrings with its Python's own parser. Where that is older than 3.15 and
  the 3.15 above is there, it hands over to it. It names each file that it could not parse.
- `git-lockfile-lint` takes `node` from known folders only: see the entry above.
- `overlay-doctor --machine` reports the tools' `/usr/bin/python3` apart from the `python3` on
  `PATH`.
- `hook-launcher` itself looks up nothing on `PATH`: see the entry above.
- The macOS LaunchAgents name `/usr/bin/python3 -I`. `launch-count --cost` times that Python.

**ACTION** where `/usr/bin/python3 --version` is older than 3.11 and you run `lint-tasknames`: check
that `~/.local/share/mise/installs/python/3.15/bin/python3` exists, else run
`mise install python@3.15` from a terminal.

**ACTION** where your private layer copied
`overlay-skeleton/opt-in/run_onchange_after_trust-mise-configs.sh.tmpl.example`: change your copy.
It takes `python3` from `PATH` where `/usr/bin/python3` is missing. Replace its two `py=` lines and
`exec "$py" "$tool"` with `exec "$tool"`.

## 2026-12-28 (the nightly run tests the commit last applied, never what landed since; it needs git 2.45)

This is for a machine that runs `apply-suites.py nightly`, by the Linux timer or the LaunchAgent.

- The run has no sandbox. It took whatever `main` held, so landed code ran on the machine before any
  apply. It now takes only the commit of the last whole apply there. An apply that broke off since then
  leaves that older commit as the one tested.
- **Still open:** the run uses your uv cache, which a sandboxed session can write. A package planted
  there would run.
- `land.branch` in the checkout counts only as a plain branch name. White space around it is refused. So is
  an ending like `-g1a2b3c4`, which git can read as a commit's short id. Any other value counts as `main`, and
  the result says that it was refused. A `land.branch` set only in your global git configuration is not
  read by this run.
- **Check `git --version` on such a machine.** Below 2.45 the run fails, says so in its alert and tests
  nothing. An older git ignores a setting that it doesn't know, without a word. Git 2.32 added the one that
  leaves the user's git configuration out. Git 2.45.0 added the one that refuses a lazy fetch, without which
  a config in the checkout could start a program in the run.
- The apply ledger holds that commit. A `start` and a `deployed` line can now have an eighth column, the
  commit's full id. A `start` can have a ninth, the chezmoi process of its apply, so that two applies at
  once don't mix. Older lines stay readable. The new `apply-status applied <checkout>` prints the id.
- The id is recorded only where the files on disk are the commit's. The new `repo-read holds <checkout> <id>`
  hashes them and trusts neither git's index nor a file time. A submodule, or a file that git converts at
  checkout, counts as different. A source with one of these never gets an id.
- A run with no such commit fails, alerts with the reason and tests nothing.
- **When to apply again:** when that alert says that the last apply recorded no full id, had uncommitted
  changes, or could not name its commit. `apply-status applied <checkout>` says it too. Commit or undo what differs,
  then run the whole `chezmoi apply` and leave the checkout alone while it runs. An apply of named files
  doesn't count. If nothing went wrong, the apply that installs this is enough: its hooks run from the
  checkout and already record the id.
- Every session's file tools (Edit, Write) are denied `~/.local/state/dotfiles`, the ledger's folder. A
  sandboxed command could not write there before either. Read the ledger with `apply-status`.
- `nightly-audit.last`, `nightly-audit.suites` and the alert name the commit tested by its first 12 digits,
  and the number of commits that `main` is ahead of it. `nightly-audit.last` ends with the full id.
- `nightly-audit.suites` reads `none` from the start of a run until its suites end. A night that tested
  nothing no longer leaves the `pass` of an earlier one. A script that reads the file has to know the word.
- The clone holds that commit and its ancestors only, and shares no object file with the checkout. A
  plain local clone hard-links those files, so a test that wrote in the clone could corrupt the
  checkout's history. The clone takes its own disk space.
- The commands that make the clone read no global or system git configuration. A filter or a hook that
  one of them declares does not run.

## 2026-12-28 (an apply installs no third-party archive that differs from its pin; ACTION if your layer has a `.chezmoiexternal` file)

- **ACTION, only for a private layer with a `.chezmoiexternal` file of its own.** Give each entry a fixed
  version and a `checksum.sha256`. Until then, that layer's apply installs whatever stands in
  `~/.cache/chezmoi/overlay/external`, which every session could write before this apply. With the sum,
  the layer's next apply refuses a changed archive there.
- An apply installs oh-my-zsh, nx-completion, tmux's plugin manager and a skill from `~/.cache/chezmoi`.
  Sessions could write that folder, and none of the four had a checksum. Three of them followed a branch.
  Now each is pinned to one version and its SHA-256 in `.chezmoidata.yaml`. The first apply downloads the three
  again, so it must reach `github.com` and `codeload.github.com`.
- **Compare before that apply, from a terminal.** This downloads the pinned archives into a new folder, changes
  nothing in your home, and lists each file that differs from its pin:

  ```sh
  chezmoi status --cache "$(mktemp -d)" ~/.oh-my-zsh ~/.oh-my-zsh/custom/plugins/nx-completion \
    ~/.tmux/plugins/tpm ~/.claude/skills/avoid-ai-writing
  ```

  - ` M`: chezmoi itself installed the file, from another version or from a changed archive. The apply
    replaces it with no message, so look at it before. Where the version moved, each file that differs
    between the two versions has such a line.
  - `MM`: something changed the file after chezmoi wrote it. The apply asks "has changed since chezmoi last
    wrote it". With "skip", the changed file stays and the apply exits 0. With no terminal, the apply exits 1
    and the file stays.
- **If an apply stops with "SHA256 mismatch"**, or with `file exists` or `permission denied` and a path in
  `~/.cache/chezmoi`, no target was changed. Something may have changed chezmoi's cache, so report it first.
  Then run `mv ~/.cache/chezmoi ~/.cache/chezmoi-refused-$(date +%s)` from a terminal, and the same apply
  again. If the mismatch comes back, never change the pin's sum: `docs/reference/private-layer.md`,
  "Third-party archives", says what to do.
- **`--exclude=externals` never got past a failed download.** Skill `dotfiles-update` and an entry below said
  that it did. Both are corrected.
- The three that followed a branch are no longer fetched again each week. Each apply prints a line for each
  pin that is behind, or "not checked" where GitHub doesn't answer (`run_after_check-external-pins.sh`). A
  commit counts as behind when one is out that is 30 days or more newer.
  `python3 setup/external-pins bump <name>` moves a pin.
- Every session is denied writes into `~/.cache/chezmoi`, by a command or a file tool. `chezmoi diff` and
  `status` still work there. After a pin moved they need `--cache "$TMPDIR/chezmoi-cache"` until the next apply.

## 2026-12-28 (a commit's checks run again when what is staged changes, `git-staged-run`)

- **The checks may run twice.** When what is staged changes while a commit's gate runs, the gate runs
  once more on the new staged state. The change may be the gate's own fix or another session's
  `git add`. Before, such a change went into the commit unjudged.
- The terminal names each file that changed, and says that it is now part of the commit. The commit is
  refused if the second run fails, or if what is staged changes again during it. The message says which.
- **Run again on its own result, a gate must change nothing.** Check each gate of yours that stages a
  fix. A formatter that leaves a formatted file alone is not affected. A gate that stages something new
  on every run, such as a timestamp, is now refused each time.
- **A less plain case: a gate that reads the staged diff, or that a file was moved.** Both are still
  there in the second run, so it can repeat its fix on text that is already fixed, and get it wrong. It
  has to look at the file's present text first.
- Only that gate runs again. A hook that ran before it, such as a secret scan, does not judge what was
  staged meanwhile. `git-staged-run --help` lists what else the tool cannot see.
- A path added to the index, or dropped from it, is still refused at once.
- **A change that was undone is kept in the copy**, even when it is the same text as your own edit.
  The message names its file. The exception is a file that another session writes while the
  change is read. It can be missing from the names and the printed commands. Read
  `rewrite.patch` whole.
- A gate that writes the same text on every run, into a file with that text unstaged, leaves a copy
  and a message each time. Delete old copies when you have looked:
  `git for-each-ref refs/git-staged-run`.
- The copy is removed only when every edit is known to be back. Where an edit is not known to be
  back, the copy stays, the message names it with its commands, and the exit is not 0. A git call
  that fails or is cut off is not by itself such a case. Another call may still put every edit back.
- A signal (HUP, INT, TERM) from the first copy to the last check now refuses the commit, after the
  edits are put back. A Ctrl-C or a timeout's SIGTERM no longer cuts off the git calls that set the
  edits aside and put them back. SIGKILL cannot be caught, and SIGQUIT is not:
  `git-staged-run --help`, under A KILLED RUN, says how to find the copy and put it back.

## 2026-12-27 (the file tools are denied what starts outside the sandbox; nothing to do)

- A sandboxed command could never write the files that a shell, a hook or Claude Code itself reads at its
  start. The file tools (Edit, Write) could, and one changed file there runs code outside the sandbox. The
  base's `permissions.deny` now has rules for these, on Linux and macOS. **The list is not complete.**
  - the shell: `~/.zshenv`, `~/.zprofile`, `~/.zshrc`, `~/.oh-my-zsh`, `~/.local/state/oh-my-zsh`;
  - git and ssh: `~/.gitconfig`, `~/.ssh/config`, `~/.local/share/git-secret-scan`;
  - the private layer's part: `~/.dotlocal/zshenv`, `zprofile`, `zshrc`, `gitconfig`, `ssh/config`,
    `claude` and `hooks`, all in `~/.dotlocal`;
  - Claude Code: `shell-snapshots`, `session-env`, `rm-guard`, `hooks`, `plugins` and
    `statusline-command.sh`, all in `~/.claude`, with `~/.claude.json`, `~/.claude/.config.json` and
    `~/.local/share/claude/versions`;
  - programs and their settings: `~/.local/bin`, `~/.local/libexec`, `~/.local/share/mise`,
    `~/.local/share/uv-tools`, `~/.local/share/pipx`, `~/.local/share/fnm`,
    `~/.config/mise`, `~/.config/chezmoi`;
  - what starts at a login or on a timer: `~/.config/systemd/user`, `~/Library/LaunchAgents`, and in
    `~/.config`, `autostart`, `environment.d`, `sway` and `i3`.
- **Still open to the file tools:** `~/.claude/skills` and `~/.claude/agents`. So are a repository's three
  start files (below) in a subfolder of it, and every session that is no seat.
  `docs/reference/sandbox-grants.md`, "What stays open", has the rest.
- A seat may start inside a repository that another seat may write. It is now denied that repository's
  `.git/hooks` and `.git/config` too. So a sandboxed command there can't change its Git config.
- `fleet-canonicals` denies each seat's file tools `.claude/settings.json`, `.claude/settings.local.json`
  and `.mcp.json`, also where the file does not exist yet. The rules cover each repository the seat writes
  or starts in. A record in which no seat declares `canonicalWrites` or `canonicalData` adds none. A seat
  gets them at its next start.
- **What differs in a session:** it changes the source, and an apply writes the file. A person changes a
  repository's own `.claude/settings.json` or `.mcp.json` from a terminal. A sandboxed merge or checkout
  that has to replace one of the three files fails, so do that one from a terminal too.
- **Read these files with the Read tool.** A rule can refuse a command that only reads, such as `sed -n` on
  a file in `~/.local/bin`.
- A private layer has nothing to change for the rules to work. If its own texts tell a session to edit one
  of these files, correct them. `docs/reference/sandbox-grants.md`, "Files that start outside the sandbox",
  says who changes each.

## 2026-12-27 (`recording-what-you-learn` places a learning by a new procedure; nothing to do)

Nothing to do. In skill `recording-what-you-learn`, a list replaces the table of where each kind of
learning goes. It first asks whether a rule the session had loaded already covers the learning. If none
does, the reader takes the first step that fits: the docs, a tool, a skill, a repository's context
file or the user's `CLAUDE.md`. A reader whose tool step is not built in that sitting also
takes the first of the last three steps that fits.

## 2026-12-27 (a new seat role `assistant`; use it only once this base is applied)

`canonicalRole` takes a new value, `assistant`: a seat whose owner drives its project.

- A record may use the role only once this base is applied. An older launcher refuses an unknown role, so
  the seat does not start.
- The owner alone orders such a seat's work. The director may set its standards, and may refresh, start or
  stop it, but never orders what it builds.
- `seat-lines.md` has a new `@@ assistant` section, with its own lines 1 to 7. The shared lines are not added.
- `fleet-canonicals` fills it from `canonicalWrites`, `canonicalData` and the one director. A launch of an
  assistant seat with no `canonicalWrites`, or with a `canonicalManager`, is refused.
- An assistant seat takes no default `canonicalManager` from `canonicalDefaults`. `fleet-decl --check`
  reports `[canonicalManager-role]` for one that its own entry declares.
- An existing record is unchanged: no seat of it has the new role, and `independent` still loads no lines.

## 2026-12-27 (the brightness keys run `brightnessctl`; ACTION before the apply)

**ACTION:** the sway and i3 brightness keys now run `brightnessctl` in place of `light`.

1. Install `brightnessctl` before the apply. Without it, the keys do nothing.
2. Reload the window manager after the apply.
3. Then `light` may be removed.

## 2026-12-27 (`handing-over-work` reads a domain fragment; nothing to do)

Nothing to do. Skill `handing-over-work` now leaves out of the human's steps what is always so on their
machines. A private layer may name those things in `~/.dotlocal/skills/handing-over-work.md`.

## 2026-12-27 (`land` can recheck at the merge when its pass was made on another commit)

- `land` records a pass by the tree alone. A reworded or rebased commit with the same tree keeps it,
  though a check that reads history can then answer otherwise. A new Git setting, `land.recheck`,
  names a command for such checks. The shell runs it as it runs `land.gate`, but `land` doesn't wait
  for the timing slot first. `land merge` runs it when no pass of the tree was made on the commit
  that lands, or the pass names none. A failure lands nothing.
- `land status` says when it would run. `land check` now records the commit that HEAD was when the
  gate started. When HEAD moved meanwhile, the pass names no commit, so the recheck runs for it.
  Without the setting, `land` otherwise behaves as before.
- This repository's command is `python3 tests/apply-suites.py recheck`: the changelog check, then
  the suites whose verdict depends on Git's history, uncached. To use it, set it once in the base's
  clone, from a terminal:
  `git -C ~/.local/share/chezmoi config land.recheck 'python3 tests/apply-suites.py recheck'`.
  Set it after the apply that brings the new `land`.
- A branch cut before this change has no `recheck` command, so the recheck fails there. A new
  `land check` on its HEAD is enough. It needs no rebase.

## 2026-12-27 (a first install merges a settings fragment that asks the fleet record; ACTION if your fragment calls `fleet-decl`)

- **A first install left the private layer's Claude settings out, its denies too, where the fragment asks
  `fleet-decl` for a fact of the fleet record.** The settings are written before `~/.local/bin` and before
  the record, so the fragment got no answer. The apply said so and did not exit 0. A layer named later,
  on an applied base, met the same where it had no record yet. A machine whose layer is applied did not.
- The step before the base's files now also writes the layer's `~/Devel/mani.yaml`, only where none
  exists. While no `fleet-decl` is installed, the merge gives the fragment the source's own one, in
  `$FLEET_DECL_CMD`. An installed one wins over it, also where `~/.local/bin` is not on `PATH` yet.
- ACTION, only where your layer's settings fragment calls `fleet-decl`: call it as
  `"${FLEET_DECL_CMD:-fleet-decl}"`. A plain `fleet-decl` still fails a first install. `fleet-decl` needs
  mikefarah's `yq`, so install that before a first apply.
- "Going back" in the catch-up section below names the 7 files that chezmoi asks about, and the command
  that answers for them alone. The three apply commands were rehearsed on Linux, in a scratch home with a
  made-up layer.
- `tests/test-scratch-apply.py --by-hand` on macOS no longer fails when macOS starts or ends an agent of
  its own, `com.apple.*`, during the run.

## 2026-12-27 (overlay-doctor makes four checks on every private layer; ACTION: your layer needs new files)

`sh setup/overlay-doctor` now fails a layer whose guards are empty. The four checks are `leak-patterns`,
`settings-merge`, `login-files` and `sending-and-running`. What each one reads:
`docs/reference/private-layer.md`, "The checks every layer gets". An apply changes nothing for you.

ACTION, in a layer that exists already. The stubs are in `overlay-skeleton/`, with `.example` at the end:

1. Give `dot_dotlocal/git-leak-markers` and `dot_dotlocal/git-leak-sensitive` a pattern each, on one line. With
   only one of the two, `leak-guard` refuses every commit in a strict repository.
2. Add `LEAK-EXAMPLES` at the layer's root. It holds made-up lines that your patterns must catch, and some that
   they must let pass. Each of the two patterns must catch one.
3. Run the doctor. For each `login files` and `sending and running elsewhere` line, add the entries that it
   names to `dot_dotlocal/claude/settings-declared`. The lists to copy are `setup/login-places` and
   `setup/outside-denies`. A mail or calendar rule with a `*` needs exact names too: one for each account's
   server. The plain server's name is always needed. Write a path in a `Read(...)` rule with `~/` or `//`. The layer must
   declare `"enabled": true` under `sandbox`.
4. If your fleet record declares the layer's own repository `leakPolicy: strict`, change that to `internal` or
   `private`.
5. To leave a check out on purpose, add `CHECKS-LEFT-OUT` at the layer's root. Write the check, a tab and the
   reason. One login place or one rule: `login-files ~/.npmrc`, a tab, the reason.
6. Name `LEAK-EXAMPLES` and `CHECKS-LEFT-OUT` in the layer's `.chezmoiignore`, so that they don't deploy.

**An `allowRead` entry that can reach a login place, or a folder above one, is red.** Name the folders that a
command needs instead. `docs/reference/private-layer.md` says how to rewrite such an entry.

**A `NOT CHECKED` line on `sandbox.allowUnsandboxedCommands` stands** until the layer declares
`"allowUnsandboxedCommands": false` under `sandbox`. It fails nothing.

**A login deny stops its program in a sandboxed command.** The program acts as logged out, or fails, and loses
the settings in the same file. This follows from what each file holds; not every program was tried.

- `gh` and `glab`: no call to the Git host as you.
- npm and Yarn: no private package, and no registry or proxy that `~/.npmrc` or `~/.yarnrc.yml` sets.
- Docker and Podman: no pull or push that needs a login. Docker loses its contexts too.
- `kubectl`: no cluster.
- Maven: no server login, mirror or proxy that `~/.m2/settings.xml` sets.
- Terraform: no registry login, and no provider mirror that `~/.terraformrc` sets.
- Git over HTTPS and curl: no login from `~/.git-credentials` or `~/.netrc`.
- `aws`, `gcloud`, `az` and the other cloud tools: logged out.
- `claude` and `ant`: inferred, no login or profile from `~/.claude/.credentials.json` or `~/.config/anthropic/`.
  `overlay-skeleton/README.md`, "What a login deny stops", says what Anthropic's page says about these two.

Where a session needs one of them, don't deny that place, and leave it out as in step 5. Every session can
then read that login.

The four checks don't read managed settings, the live `~/.claude/settings.json`, a project's settings or a seat's
launch settings, and the doctor says so.

## 2026-12-27 (an alert that reached no phone is said in the logs; ACTION if your private layer has an alert hook)

`~/.config/dotfiles/alert` may now exit 3: no phone alert went out, and the hook tried the notice on this
machine's screen. Each caller then says so in its log, counts the alert as told and doesn't call the hook again:

- the nightly run, at the end of its line in `~/.local/state/dotfiles/nightly-audit.last`;
- a refused apply and a failed run after an apply, on a new `no-phone-alert` line that `apply-status` shows;
- `fleet-canonicals resume-at`, and the request runner's report of a session snapshot that stopped.

An exit of 0, or with any other status, means what it did.

ACTION: if your hook ends with 0 although its push failed, let it exit 3 there. Apply this base first: an
older one takes a 3 for a failure and calls the hook a second time.

## 2026-12-27 (the sandbox lock hides 6 more places; nothing to do)

systemd 263 opened new sockets that any user can connect to. The sandbox lock now hides these from every
sandboxed command too, so its list holds 34 places on Linux:

- `/run/systemd/io.systemd.VarlinkMonitor`, which gives a live copy of the messages on systemd's local
  sockets. A sealed value that a user service opens is among them, in clear text.
- `/run/systemd/io.systemd.CryptEnroll`, `/run/systemd/io.systemd.Timedate` and
  `/run/systemd/io.systemd.PTYBroker`.
- The folders `/run/systemd/report` and `/run/systemd/resolve.hook`, with every socket in them.

What you see: after the apply, a new session finds each of the places that exists as a device file or an
empty folder. `sandbox-lock off` takes all 34 out.

## 2026-12-26 (the secret scan names a Healthchecks ping key; nothing to do unless you allowed one)

A commit is refused for a line that gives `HC_PING_KEY` a value of 22 characters by a common assignment, and
for an `hc-ping.com` address that holds such a key. gitleaks' own rules let a key through when it holds a word
such as `vpn`, or repeats many characters. The rule's comment in `~/.config/gitleaks/floor.toml` names the
forms that it doesn't find. A line that reads the key from elsewhere still commits, and so does an address with
a check's UUID. A stand-in of exactly 22 characters is refused: give it another length, or a `gitleaks:allow`
comment.

To do only if you allowed such a line as `generic-api-key`: the floor now reports it as `healthchecks-ping-key`
or `healthchecks-ping-address`. In `.gitleaksignore`, add the fingerprint with the new name, and keep the old
one, since the scan with the repository's own `.gitleaks.toml` still reports that. In `rule-allowances.json`,
which acts on the floor alone, change the name.

## 2026-12-26 (a commit refuses a new empty file that a sandbox left; nothing to do)

Nothing to do after the apply. While a command runs, Claude Code's sandbox leaves empty files such as
`.mcp.json` or `.bashrc` in a checkout, and `git add -A` staged them.

- `git-large-files` refuses a new empty file under one of those names, at any depth, and prints the command that
  takes it out of the commit. A file with content passes. `allow: <glob>` in `.large-files` lets an empty one
  through. So does a merge of a branch that holds it, but not `merge --squash` or a cherry-pick.
- `land` still refuses an untracked empty file of such a name that can be written. Its refusal now says that the
  file is most likely a leftover, and may be deleted once no session that started in that checkout, or works in
  or below it, is running a command.
- When the checkout of the integration branch is dirty, `land` now names the files there, and `land status` says
  so too.

## 2026-12-26 (`claude-mask-sweep` could delete a file in use: `--remove` is switched off)

Until the apply, don't run it with `--remove`. After it, the tool lists the stale files and deletes nothing.

- `--remove` is refused with exit 2. A command that starts during the sweep can mount over a file that was just
  listed as stale, and deleting that file breaks the command. It stays off until there is a run at each boot,
  before any session starts. Leave the stale files where they are, too, while a session is working.
- The tool was meant to refuse inside a sandbox, and it ran in one that shows an empty `/proc/1`. There it saw
  only its own command's mounts, so a file in use elsewhere read as stale. Disregard any report that a session
  made. It now refuses unless process 1 has a name and it is in the machine's own process namespace.
- A folder written with `.`, a doubled slash or a slash at its end, or reached through a link, never matched a
  mount, so files in use there read as stale. A folder is now resolved to its real path, and one that can't be
  entered is refused.
- When the mounts can't be read, or only in part, it stops with exit 2. It used to go on as if nothing were
  mounted.

## 2026-12-26 (`leak-guard` reads places in a push that it passed over; nothing to do)

Nothing to do after the apply. A push is now refused for a listed word in these places too:

- a line that a merge commit itself adds, new against every side. A line that a merge moves counts too;
- the name and message of an annotated tag, also of a signed one that a merge took in, and a file or a
  folder that a tag points at in a commit's place;
- a text file that git calls binary: by a `binary` or `-diff` attribute, by a setting, or because its older
  version was. The guard now looks at the content itself, and passes over a file with a NUL among its first
  8000 bytes, unless the `diff` attribute marks it as text. Where git cannot show which lines are new,
  every line of the file counts, old ones too. The commit hook does the same;
- a commit that `git replace` or a grafts file hides in this clone.

The fallback push hook in the base's own clone reads each pushed commit, where it read only the newest one.
It reads files marked `binary` too. It misses one case: a line that only a merge commit adds and another
commit removes, in a file that git calls binary for another reason. A git too old to know
`GIT_ATTR_SOURCE` misses such a line in a file marked `binary` too.

The first push of a new branch reads the whole history, which takes some seconds. It is refused for a key
anywhere in it, one that is published already too.

The commit hook no longer reads what a `textconv` setting makes of a file, such as the text of a word
processor's document. It reads the file itself, as a push always did.

## 2026-12-26 (`leak-guard` refuses a push that it cannot read; nothing to do)

Nothing to do after the apply. Two kinds of push that went out unscanned no longer do.

- A forced push over a remote commit that this clone lacks was not scanned at all. It is now scanned as a
  new branch is: every commit that the remote is not known to hold. If it names a word that is on the
  remote already, run the `git fetch` that the message gives, and push again. Then only what the push adds is scanned.
- A push, or a `leak-guard range` (which `land check` runs), whose commits git cannot list or read is
  refused. The message names the git call that failed, and gives git's own words. Its step makes a fresh
  clone, and lends that clone's objects to the same command in the old one.
- For a new branch, the guard asks the place that the push goes to what it holds already. It used to ask
  the place that the remote fetches from. When a Git setting (`url.<base>.insteadOf`) swaps the push
  address for another one, neither is asked: the whole history is scanned. A refusal then names the setting.
- The fallback push hook in the base's own clone never searched for private keys: git took the pattern for
  an option, and the hook hid the error. It searches now, and refuses a push when git could not search a file.
  An older push from a clone with no `leak-guard` patterns was not searched for keys.

## 2026-12-26 (one request that cannot be judged holds only itself; nothing to do)

Nothing to do after the apply. The request runner reads the new code on its next pass.

- An error in the check or the serving of one request ended the runner's whole pass, so every seat's
  requests behind it waited. Now that request alone is refused, and its result gives the error.
- A request whose verb raises is `failed` and keeps its `<id>.running.json`. As before, other requests for
  that name are refused until a person has looked and removed the file.
- The runner's pass ends with an error, after it has served the queue, where a result could not be written.
- A `down` or `refresh` that such an error stopped before is still stopped, and it is now refused at once.
  A transcript line that may be a prompt and cannot be read still refuses these two for every seat.

## 2026-12-26 (`wt-fetch-base` keeps its record outside the repository; nothing to do)

- A repair: `wt-fetch-base`, worktrunk's hooks that fetch a new worktree's base, wrote a small file in
  the repository's Git folder. A link planted there could send that write into another file. The
  record is now in `~/.local/state/wt-fetch-base/`, a folder that no sandboxed session is granted, and
  no link there is followed. An old `.git/wt-fetch-base.last` is no longer read; you can leave it.
- The hooks write no file of their own in the Git folder, and their fetches no longer write
  `.git/FETCH_HEAD`. What Git itself writes there (logs, refs, objects) is not covered.
- `fleet-readout` took a copy's last fetch from that file alone. It now also reads the record the
  hooks keep of a fetch from `origin`, and takes the newer time. A hook run inside a sandbox keeps no
  record.

## 2026-12-26 (a cap on new worktrees, off until you write `~/.dotlocal/worktree-cap`)

- A new tool, `worktree-cap`, runs in worktrunk's `pre-switch` hook. It refuses a new worktree, with
  nothing made, once a limit is reached. The limits are worktrees with installed packages, worktrees
  made since midnight and free space. A worktree made less than 10 minutes ago counts as one with
  packages, since they may still be on the way. A switch to an existing worktree is never refused.
- In a reftable repository Git's records do not say which branch a worktree is on. So the default
  branch's worktree counts too, and one creation counts twice until its `pre-start` hook runs.
- It checks nothing until `~/.dotlocal/worktree-cap` holds a line such as
  `packages=5 new-per-day=5 free-gib=150`
  ([the format](docs/reference/private-layer.md#dotlocalworktree-cap)). Write that line, in your
  private layer, on each machine where you want the cap. The apply regenerates worktrunk's config.
- Its claims are in `~/.local/state/worktree-cap/`, which no sandboxed session is granted, so a
  creation inside a sandbox is refused.
- The cap guards against accidents. A session that alters its own Git records can make its count
  untrue.
- Not covered: `wt switch --no-hooks`, a plain `git worktree add`, and `fleet-repo`. A worktree
  removed today is no longer counted.
- A switch to a worktree with a detached HEAD no longer fails in the `fetch-base` hook.

## 2026-12-26 (the nightly run of the suites never ends silently; nothing to do)

Nothing to do after the apply, which reloads the user manager.

- The limit of `dotfiles-nightly-audit.service` is now 4 h 30 min, from 3 h.
- The unit's `ExecStopPost=` reports a run that was stopped, killed or crashed: a `FAIL` line in
  `~/.local/state/dotfiles/nightly-audit.last`, and an alert. The line reads `started` until then.
- On Linux, when the alert hook exits non-zero in the nightly run, the unit calls it a second time.
- The suites' own result is in `nightly-audit.suites`, beside that file.
- A Mac has nothing that runs after the job: a stopped or killed run there leaves `started`, with no
  alert. So does a run by hand that Ctrl-C ends.

## 2026-12-26 (no size of the standing stops file stops a start; nothing to do)

Nothing to do after the apply. `fleet-canonicals` reads the file at each start.

- A `standing-stops.md` over 16,000 bytes was not shown: every first prompt said that the stops could not
  be read. It is now shown whole, and the output of the start has one warning line with the size.
- A prompt is one argument of at most 131,071 bytes. Where it would be longer, it names the file's
  path. It tells the session to read all of the file before any other work.
- A missing, empty, unreadable or non-plain file, and one that is not UTF-8 or holds a NUL byte, is said
  in the prompt as before.

## 2026-12-25 (a seat's MCP server file may come from the private layer; nothing to do without the key)

- `canonicalMcpConfig` also takes `claude/seats/<name>.json`, relative to `~/.dotlocal`, such as
  `claude/seats/example-mcp.json`. An apply can write that file, so it needs no root step. `up`, `refresh` and
  `resume --fork` pass it as before. The file must be readable JSON with an `mcpServers` object, with no symbolic
  link on it below `~/.dotlocal`. Its owner and mode are not checked. A path under `/usr/local/lib/` keeps its
  rule.
- **Apply the base before a private layer's record uses the new form.** An older `fleet-decl` refuses the line.
- A server file is now looked at again right before `claude` starts. A refusal there leaves a `refresh` with its
  old session stopped.
- A server with no program is now named. Its `command` is a full path to no file that can run. Or that file
  starts with `#!` and a full path that names none. For `/usr/bin/env NAME`, only `env` is checked. A link
  that loops and a name too long name no file.
- `refresh` refuses such a server before it stops a running session. It names two ways on: repair the install,
  or `down`, a wait until `status` no longer shows the seat running, and then `up`. It also names each server
  that was not checked. Every start says a server with no program in one line and starts the seat.
- A server whose `type` is there and isn't `stdio` is not checked. A `url` changes nothing.
- A `command` is also not checked when it holds `${` or can't be read. The same holds when a look at it or at
  its interpreter is not allowed. `refresh` and every start say so and go on.

## 2026-12-25 (nine tools start with the system's Python, not through `uv`; ACTION before the apply)

`bing-webmaster`, `fleet-slot`, `fleet-wait`, `git-branch-gone`, `land`, `loop-time`, `prose-lint`,
`seam-probe` and `verify-task-io` now start with `#!/usr/bin/python3 -I`. Before, `uv` built their
Python environment under its cache folder, which a sandboxed session can write, and `PATH` chose
`uv`. A file planted there ran outside the sandbox. So:

- They need `/usr/bin/python3`, at version 3.9 at least.
- `loop-time`, `prose-lint`, `seam-probe` and `verify-task-io` read TOML, which takes Python 3.11.
  On an older `/usr/bin/python3` (macOS ships 3.9) each hands over once to
  `~/.local/share/mise/installs/python/3.15/bin/python3`. Where that file is missing, it names the
  path and does nothing.
- `prose-lint` no longer uses PyYAML. It reads frontmatter with mikefarah's `yq` at `/usr/bin/yq`,
  else `/opt/homebrew/bin/yq`, else `/usr/local/bin/yq`. A `yq` found only on `PATH` is not used.
  YAML is now read as `yq` reads it. For example, `yes`, `no`, `on`, `off` and a date stay
  strings. A block that holds `.nan` or `.inf` is refused.
- The command that `fleet-slot`, `loop-time`, `land` or `verify-task-io` runs gets the caller's own
  `PATH`, unchanged.

**ACTION**, before the apply, so that no tool stops working between the apply and the step.

1. Run `/usr/bin/python3 --version`. Where it is older than 3.11, check that
   `~/.local/share/mise/installs/python/3.15/bin/python3` exists. If it does not, run
   `mise install python@3.15` from a terminal.
2. Where you run `prose-lint`, check that one of the three `yq` paths above exists. Run the first
   one there with `--version`. The answer must name mikefarah. `prose-lint` uses the first one
   only. Another program called `yq` there is refused, even with mikefarah's at another of the paths.
   Where none exists, install mikefarah's `yq` (`yq` in Homebrew, `go-yq` on Arch).

A machine that has no `mise`, and whose `/usr/bin/python3` is older than 3.11, can't do step 1. No
variable or option names another Python, and a `MISE_DATA_DIR` that puts mise's installs elsewhere
does not count. There, these refuse and do nothing, `verify-task-io` with exit status 3 and the others
with 2:

- `loop-time`: `plan`, `run`, `run-group`, `compare` and `curve`. `report` still works.
- `seam-probe`: `list`, `show`, `lint`, `trust`, `run`, `red`, `verify` and `prompt`, each of which
  reads a suite file.
- `prose-lint`: every run that finds a config file. With none, it still says that nothing was checked.
- `verify-task-io`: a Linux workspace that has a `.verify-task-io.toml`. On macOS it refuses in any
  case, because it is Linux only.

`bing-webmaster`, `fleet-slot`, `fleet-wait`, `git-branch-gone` and `land` read no TOML and do not
need Python 3.15.

## 2026-12-25 (`adr-lint` counts "Accepted, D1 to D9" as accepted)

- A record with a status such as "Accepted, D1 to D9" or "Living, D1 to D3" was not counted as
  decided. `adr-lint` asked it for no review and no tracking entry.
- It now does. A run with `--review-floor` or `--floor` can refuse a record that passed before. Add
  what the finding names to that record.
- A "Living, D1 to D3" record now also gets the advisory Living contract findings.

## 2026-12-25 (Nx keeps no copy of its compiled file in /tmp for each worktree)

- A package install in a new worktree left a copy of Nx's compiled file, about 27 MiB, in
  `/tmp/.nx`. Each new worktree added one, so `/tmp` could reach its limit.
- `wt-bootstrap` now gives each install `NX_SKIP_NATIVE_FILE_CACHE=true`, and the base's Claude
  settings declare it in each session's `env`. Nx then loads the file from the checkout.
- An ordinary running session takes the added `env` key without a restart. What a background session
  does with an added key is not measured.
- This entry asks for no deletion. How long an existing copy stays depends on how that system
  cleans `/tmp`.

## 2026-12-25 (no skill or message hands over a worktree removal; a finished worktree stays)

Nothing to do after the apply. Leave a finished worktree where it is. Don't run a removal command for it, and
don't delete its directory by hand.

- A removal can start a program that the repository's config names, with your access. No safe route exists yet.
- To free space, delete the ignored folders that a tool rebuilds, such as `node_modules`. Check each with
  `git check-ignore` first. Where one is a link, delete the link, never its target.
- A session no longer builds a removal list. The skills `working-in-worktrees`, `scratch-copies` and
  `parking-and-handoff` say what it does instead.
- `wt-fetch-base` no longer prints a removal command when it cannot fetch the base of a new worktree. The
  worktree stays, and you create one under a new branch name once a remote can be reached.
- `claude-worktree-hook` refuses the same commands. Its refusal of a removal now says that the worktree
  stays, and why, and hands the removal to nobody.
- `worktree-removable` says of a missing worktree that its folder is gone or was moved, and no longer names
  `git worktree prune`. Pruning can lose the work of a worktree that was only moved.
- The alias `wt done` is unchanged.

## 2026-12-25 (`worktree-removable` prints no removal command, and runs nothing that a repository names; nothing to do)

Nothing to do. An apply deploys `worktree-removable` and `repo-read` together, and the first needs the second.

- **No removal command is printed.** `git worktree remove` and `wt remove` first read the worktree's status
  with the repository's config, and can start a filter that it names. No option turns filters off. The list
  still says which worktrees the rules would allow to go, each with a line that says why it has no command.
- The tool asks through `repo-read`, which reads no config, hook or filter of the repository. Where
  `repo-read` can't answer, the worktree is kept with the reason. That is so for a bare-container layout and
  for a reftable repository, which it listed before.
- A worktree whose index holds a submodule is now kept.
- A file now reads as changed where only a setting or filter of the repository made it unchanged.
  Examples are `core.autocrlf` and Git LFS.
- `repo-read` has new questions: `changed --flags`, `changed --ignored` and `reflog DIR REF`.
  `changed --each-file` also says on stderr when the index holds a submodule.

## 2026-12-25 (ACTION after the apply: see each configuration point at work)

The reference page for a private layer has a new part,
[Seeing each point at work](docs/reference/private-layer.md#seeing-each-point-at-work). It gives one
check for each of 21 configuration points of the base. Each says what the check shows when the point
works and when it is empty.

**ACTION**, after the apply, on each adopted machine: run the four blocks and the small tries of that
part. Ask a new session its two questions. Compare each result with its entry. Some outputs are
private, and the part says which.

## 2026-12-25 (a first install merges the layer's Claude settings, and each apply checks them; ACTION for your own command that runs both applies)

- `chezmoi init` on a Linux machine with no config stopped at `map has no entry for key "dpi"`. It no
  longer does.
- A first install left the layer's sandbox settings, grants and denies out of
  `~/.claude/settings.json`, and exited 0. The layer's `~/.dotlocal` is now deployed before the base's
  files, by `run_once_before_deploy-layer-fragment.sh`. A first install prints one expected line:
  `merge-claude-settings: re-applying ~/.claude/settings.json failed`. The script says so before it.
- That script runs once on an adopted machine. It does nothing where the fragment is deployed, or
  where the layer holds none. It keeps an overlay config that exists, and runs no `run_` script of
  the layer.
- **Every `chezmoi apply`, even of one other file, now exits non-zero** while the live settings lack
  what the fragment declares. That is part of its `sandbox`, `permissions` or `ensureAllow`, or all of
  it where the merge can't use the fragment. The message says
  `the private layer's settings are NOT MERGED`.

- Run `chezmoi apply ~/.claude/settings.json` and read what it says. Where that command alone can't
  mend it, the message says what to repair first. It can be a fragment that fails, a key of the wrong
  type, a value that the merge refuses, or a missing `jq`.
  After a repair in the layer, run `chezmoi-overlay apply` and then the settings apply.
  On a machine in use, that apply removes an entry added by hand to a list that a layer declares.
  First take the steps at "On a machine in use" in `docs/reference/private-layer.md`.
- **No fragment stops the settings merge any more.** One that the merge can't use is skipped as a
  failing one is. The live grants, denies and hooks stay, and the line names the key. That covers a
  string at `ensureAllow` or `hooks`, and a value that would have replaced live grants without an error.
  A deny value that can't be checked no longer refuses the merge.
- `setup/adopt-audit` and `setup/chezmoi-safe-apply` refuse where `chezmoi status` or `managed` fails,
  for either layer. On a machine in use, the gate can refuse `~/.claude/settings.json`. It then says to
  save a copy of the file, read `chezmoi diff ~/.claude/settings.json`, and run
  `chezmoi apply ~/.claude/settings.json`. That apply removes an entry added by hand to a list that a
  layer declares. Exit 1 is expected while a broken fragment is deployed. Then run
  `setup/chezmoi-safe-apply` again.
- The layer's apply hooks run in the early deploy, before the base's tools exist.

- With no `python3` nothing is checked. The apply says so in one line, and its exit status stays as
  it was.
- The routes that apply both layers now end with `chezmoi apply ~/.claude/settings.json`.
  `setup/chezmoi-safe-apply` carries a repaired fragment through in one run.
- So that it can, the gate `setup/adopt-audit` now passes `~/.dotlocal/claude/settings-declared` where
  its bytes are what was there after the layer's last apply. It still refuses a changed byte, a link, a
  file reached through a linked folder, and a file with no readable record. It refuses a fragment whose
  source is a `create_` or `modify_` file. It compares contents, not modes, as before.
- ACTION if a command of your own runs both applies. A broken fragment fails the base's apply before
  the layer's apply can bring the repair. Do what `setup/chezmoi-safe-apply` does. Run the
  base's apply as `DOTFILES_LAYER_FOLLOWS=1 chezmoi apply`, then the layer's. Then run
  `python3 "$(chezmoi source-path)/tests/apply-suites.py" settings`. Where that fails, run
  `chezmoi apply ~/.claude/settings.json`, run the check again, and exit with its status.

## 2026-12-25 (`overlay-doctor` reports a trigger that includes a missing file, and `fleet-canonicals up` words four lines anew; ACTION where the doctor says so, and for a script that reads `up --dry-run`)

- **`overlay-doctor` has a new `MISSING` line:** `<trigger> includes <file>, which this layer does not
  have`. chezmoi can't render such a trigger, so the apply stops there. `--triggers`, and a commit gate
  that runs it, fail on it too. It leaves alone an include inside an `if`, `with` or `range` block. It
  also leaves a path built from data, and a template that `.chezmoiignore` keeps from deploying.
- ACTION if it names one of your triggers: add the file, or delete the line that includes it. The
  skeleton's worktrunk and mise triggers now read `none` for an optional file that is absent.
- `overlay-doctor` also reports an `ensure-keys` that still has its `FIXME(overlay-doctor)` line, where
  `gpgsign = true`. The skeleton now ships a stub, and `docs/reference/private-layer.md` says what the
  script does. One that you wrote yourself still passes. The doctor reads `gitconfig.tmpl` too.
- **`fleet-canonicals up --dry-run` ends with `would start <n>`,** not `started <n>`. It ends with
  `started 0` when nothing would start. ACTION if a script of yours reads that line: change it.
- A dry run of `up`, `refresh` or `init --up` prints `background isolation <value>` where the record sets
  `canonicalBgIsolation`.
- The refusal for a missing or old session snapshot names `fleet-canonicals snapshot`, beside the timer.
- The refusal for a seat with no handoff also names `init --handoff <kickoff> <name>`, unless the seat has
  a transcript.

## 2026-12-25

### Catching up from 2026-12-14 in one pass

#### The words used here

- **Seat:** a long-running named Claude session that `fleet-canonicals` starts. **Fleet record:** the file `~/Devel/mani.yaml`, which lists the projects and their seats. A machine may have neither.
- **Private layer:** this machine's own dotfiles repository, applied by `chezmoi-overlay`. **Settings fragment:** its script `~/.dotlocal/claude/settings-declared`, which adds to the Claude settings.
- **Handoff:** what a seat writes for its next session. `fleet-canonicals stage` checks it, `place` commits it, and `refresh` starts the next session on it.
- **`asks`:** the tool that keeps the seats' questions to the user, and the answers.
- **`kb`:** the old knowledge tool. The new base has removed it.
- **Role and duties file:** what the fleet record says a seat is, and a short file of that seat's own duties. The **director** is the role of the seat that coordinates the others.

#### Part 1. Look, and change nothing

The session runs steps 2, 3 and 6. The user does steps 1, 4 and 5. The output can name private paths, so it stays on that machine.

1. **Ask the user first: is there a folder that sessions must not look into?** Step 3 searches the projects, and step 5 the home folder, so wait for the answer. A path under `denyRead` in step 2's output is one too.
2. Run this block. It reads fixed places only.

   ```sh
   sh <<'EOF'
   b="$HOME/.local/share/chezmoi"
   apple=yes; if [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then apple=; fi
   may() { [ -n "$apple" ] || [ "$(command -v "$1")" != /usr/bin/python3 ] || { echo "python3 not started: no Apple command line tools"; return 1; }; }
   echo "== 1 the last apply of each layer"; "$HOME/.local/bin/apply-status" | grep -E 'deployed head|^(base|overlay)'
   echo "== 2 the administrator's rules: files"
   d="/Library/Application Support/ClaudeCode"; k='{allowManagedHooksOnly, allowManagedPermissionRulesOnly, managedSourcesBehavior, sandbox}'
   for f in "$d/managed-settings.json" "$d/managed-settings.d"/*.json; do [ -f "$f" ] && { echo "$f"; jq "$k" "$f"; }; done
   echo "== 2 the administrator's rules: a profile"
   for x in allowManagedHooksOnly allowManagedPermissionRulesOnly managedSourcesBehavior sandbox; do printf '%s: ' "$x"; defaults read com.anthropic.claudecode "$x" 2>/dev/null || echo "not set"; done
   echo "== 3 what the private layer deploys"; o=$(chezmoi-overlay source-path 2>/dev/null) && chezmoi-overlay managed || echo "no private layer"
   echo "== 4 retired names in it"
   [ -z "$o" ] || grep -rnIE --exclude-dir=.git --exclude-dir=.claude --exclude-dir=node_modules 'kbDomain|canonicalContext|config/kb|KB_ROOT|fleet-repo link|kb-tier0|claude-dispatch-hook|promote--|claude/standards|Supersedes|worktree remove|wt remove|AUTOCOMPACT|context-cap-percent|apply-suites|scheduled_tasks|git-leak-sensitive|commit-gate' "$o"
   echo "== 5 what its settings fragment declares"; grep -nE 'denyRead|"?deny"?:|excludedCommands|"?sandbox"?:|hooks|park' "$HOME/.dotlocal/claude/settings-declared" 2>/dev/null || echo "none"
   echo "== 6 the fleet record"; grep -nE 'canonical(Role|Data|Writes|Context|Duties)?:|kbDomain|liveDataPaths' "$HOME/Devel/mani.yaml" 2>/dev/null || echo "no fleet record at ~/Devel/mani.yaml, or no seat in it"
   echo "== 7 the fleet config"; grep -vE '^[[:space:]]*(#|$)' "$HOME/.config/fleet-canonicals/config" 2>/dev/null || echo "none"
   echo "== 8 the nested-data guard, from the pulled source"; may python3 && { python3 "$b/tests/apply-suites.py" nested-data; echo "exit $?, and 0 with no line above is clean"; }
   echo "== 9 tools"; for t in uv python3 vale jq yq; do printf '%s: ' "$t"; command -v "$t" || echo "missing"; done; may python3 && python3 --version
   echo "== 10 the system's Python, Git, and the nightly test"; if [ -n "$apple" ]; then /usr/bin/python3 --version; else echo "/usr/bin/python3 not started: no Apple command line tools"; fi; git --version; grep -n nightlyAudit "$HOME/.config/chezmoi/chezmoi.toml" 2>/dev/null || echo "nightlyAudit: not set"
   echo "== 11 download lists of the layer's own"; [ -z "$o" ] || find "$o" -name '.chezmoiexternal*' -not -path '*/.git/*' -not -path '*/.claude/*' -not -path '*/node_modules/*'
   echo "== 12 hooks that use hook-launcher"; [ -z "$o" ] || grep -rnI --exclude-dir=.git --exclude-dir=.claude --exclude-dir=node_modules hook-launcher "$o"
   echo "== 13 fleet-decl in the settings fragment"; grep -n fleet-decl "$HOME/.dotlocal/claude/settings-declared" 2>/dev/null
   echo "== 14 a copied trust script"; [ -z "$o" ] || grep -rnIF --exclude-dir=.git --exclude-dir=.claude --exclude-dir=node_modules 'exec "$py" "$tool"' "$o"
   echo "== 15 the alert hook"; ls "$HOME/.config/dotfiles/alert" 2>/dev/null
   echo "== 16 commands of the layer that apply it"; [ -z "$o" ] || grep -rnIE --exclude-dir=.git --exclude-dir=.claude --exclude-dir=node_modules 'chezmoi-overlay([[:space:]]+[^|;&[:space:]]+)*[[:space:]]+apply' "$o"
   echo "== 17 login places that are here, names only"
   grep -v '^#' "$b/setup/login-places" | while IFS="$(printf '\t')" read -r p n; do [ -n "$p" ] && [ -e "$HOME${p#"~"}" ] && echo "$p ($n)"; done
   EOF
   ```

   - Under 1, "deployed head" is the commit to note, for each layer. The base's checkout is already newer, so its `git log` doesn't show it.
   - This section fits a base whose deployed head is a commit dated before 2026-12-14. `git -C ~/.local/share/chezmoi show -s --format=%cs COMMIT` prints that date, with the deployed head in place of `COMMIT`. First read any entries between that commit and 2026-12-14. If the commit is dated 2026-12-14 or after it, skip this section and read the entries after your commit.
   - Under 8, a line names a worktree or clone that holds chezmoi data. The apply is refused until it has moved.
   - Under 9, Python must be 3.11 or newer for the `pre-commit` rebuild. The new Brewfile brings `uv` and Vale.
   - Headings 10 to 17 ask what the newer entries need, and each command there only reads. `--version` prints a version. `grep` and `find` read the layer's source, two deployed files and the pulled list of login places. `ls` and `[ -e ]` ask only whether a path is there. From 11 on, nothing under a heading means that none was found.
   - On a Mac without Apple's command line tools, `/usr/bin/python3` opens an install window. So the block doesn't start it there, and says so. `xcode-select --install` installs them, and the user decides that.
   - Under 10, a `/usr/bin/python3` older than 3.11 calls for the install of part 3, step 4. Only where `nightlyAudit = true`: the nightly test needs Git 2.45. Below that it tests nothing and alerts (2026-12-28, "the nightly run tests the commit last applied"). `git --version` shows it.
3. Search the projects, in the folder that holds them. Set `root` to it. Give each kept-out folder as a full path in `skip1` and `skip2`, or leave them empty. For a third, add one more `-o -path` with its path.

   ```sh
   sh <<'EOF'
   root="$HOME/Devel"; skip1=""; skip2=""
   look() { find "$root" -maxdepth 5 \( -name node_modules -o -name .git -o -name .nx -o -name dist -o -name worktrees -o -name .worktrees -o -path "${skip1:-/none}" -o -path "${skip2:-/none}" \) -prune -o -type f "$@"; }
   echo "== projects that use pre-commit"; look -name .pre-commit-config.yaml -print
   echo "== scripts that run the old Nx reset"
   look \( -name '*.sh' -o -name '*.json' -o -name '*.y*ml' -o -name '*.toml' -o -name justfile -o -name Makefile \) -exec grep -lF 'nx reset --onlyWorkspaceData' {} +
   echo "end"
   EOF
   ```

   It looks five folders deep and only in the file types named. A script in another place isn't found.
4. Ask the user to type `/status` in a session, and to read out the line "Setting sources". It names the managed source in force: `(remote)`, `(plist)`, `(file)`, `(drop-ins)` or `(file + drop-ins)`. By default only the highest one counts, in that order. Rules that come from a server, `(remote)`, don't show in step 2. For those, ask the user, or the administrator, for the two `allowManaged…Only` keys.
   - `allowManagedHooksOnly` true: no personal hook runs. Part 2 then sets `claudeHooks` to false.
   - `allowManagedPermissionRulesOnly` true: the user's own allow, ask and deny rules don't count, the base's deny rules among them. Skip part 3, step 10.
5. Ask the user to run the `kb` listing of the entry of 2026-12-18, in their own terminal. It searches the home folder and prints private paths. If there is a kept-out folder, add it to that script's `-prune` lists first.
6. Read `git -C ~/.local/share/chezmoi log --oneline -- CHANGELOG.md`, and each entry that stands above this section in the file. The newest is at the top. Add each ACTION to the list.
7. Report what the user decides and what blocks. Report which steps of parts 2 to 4 don't apply here, each with its reason.

#### Part 2. Prepare, in the private layer

Where there is no private layer, do step 1 and go to part 3.

1. **Before anything changes, the user saves what Git can't give back,** in a terminal. Right: the last line is "saved".

   ```sh
   keep=~/dotfiles-before; mkdir -m 700 "$keep" && ( cd ~ && : > "$keep/list" &&
     for f in .claude/settings.json .claude/agents .config/chezmoi/chezmoi.toml .config/chezmoi/overlay/chezmoi.toml .config/fleet-canonicals/config .config/kb/config.toml Devel/mani.yaml; do
       if [ -e "$f" ]; then printf '%s\n' "$f" >> "$keep/list"; fi
     done
     tar -cf "$keep/files.tar" -T "$keep/list" &&
     cp -p ~/.local/share/chezmoi/CHANGELOG.md "$keep/" && ~/.local/bin/apply-status > "$keep/apply-status.txt" ) && echo saved
   ```

   - If the folder exists already and "saved" was printed for it, go on. The first copy is the good one, so don't save again.
   - If the folder exists and "saved" never printed, give the folder another name and run the block again.
2. Make a branch in the private layer's checkout, `~/.local/share/chezmoi-overlay`. Make only the changes that part 1's output calls for:
   - **A folder is kept out:** the skip file for the grants check, one path on a line (2026-12-22, "sandbox-grants check skips the folders a domain lists").
   - **`kbDomain`, `canonicalContext`, `KB_ROOT` or `fleet-repo link` under 3, 4 or 6:** the seats move off `kb`, and each gets a role and a duties file (2026-12-18). `canonicalDefaults:` may hold the values that all seats share.
   - **`claude/standards` under 4, or a private `~/.dotlocal/claude/CLAUDE.md`:** take out what the start file, the base's rules for every session, says already (2026-12-17). Note its `startFile*` values for part 3, step 3.
   - **Always:** the refusal of `chezmoi-overlay update` in the layer's config template (2026-12-22).
   - **Denies, `worktree remove`, `wt remove` or `AUTOCOMPACT` under 4 or 5:** the fragment keeps only its own denies. It loses each row for removing a worktree, and the old compaction key and `context-cap-percent` file (2026-12-22, 12-19 and 12-20).
   - **Only managed hooks run (part 1, step 4):** the layer leaves out its own hooks. The switch `claudeHooks` itself is set in part 3, step 3 (2026-12-25, the entry on `claudeHooks`).
   - **Personal hooks run, and `promote--`, `park` or `claude-dispatch-hook` shows under 4 or 5:** the hook changes of 2026-12-16, 12-17, 12-21 and 12-24.
   - **`apply-suites` or `scheduled_tasks` under 4:** the layer has its own apply wrapper. Bring its data guard and its list of placeholder names to the base's current text, once (2026-12-20, 12-21 and 12-22).
   - **Seats keep handoffs (under 7):** `handoffs-repo` and `person-name` in the fleet config (2026-12-23 and 12-24). `Supersedes` leaves the private skill text (2026-12-22).
   - **Seats are to refresh themselves, with no other seat to do it:** `allow-self-refresh = true` in the fleet config. Leave `never-touch =` empty there if a seat has the director's role. **Only the user decides this, since it lets a session do more than before.** Ask for a typed yes. Without it, the user runs each refresh in a terminal.
   - **`git-leak-sensitive` under 4:** each person's name that must not be published (2026-12-21).
   - **`commit-gate` under 4:** the gate's installer runs again (2026-12-22).
   - **A private package registry needs a token:** the file `registry-env` (2026-12-22).
   - **Only where there is a private layer (heading 3): the doctor's four checks** (2026-12-27, "overlay-doctor makes four checks on every private layer"). `setup/overlay-doctor` now fails a layer whose guards are empty. Do the six steps of that entry in this branch. Where no folder is kept out, `sh ~/.local/share/chezmoi/setup/overlay-doctor` shows what is missing, and changes nothing. Where a folder is kept out, don't run it yet: part 3, step 9 does. Fill the lists by hand in `dot_dotlocal/claude/settings-declared`, with `"enabled": true` under `sandbox`:
     - For each place under heading 17 that the user denies, add the path to `sandbox.filesystem.denyRead`. Add `Read(<path>)` to `permissions.deny`, and for a folder `Read(<path>/**)` too. Write the path with `~/`, with no `/` at its end.
     - Add each rule of `~/.local/share/chezmoi/setup/outside-denies` to `permissions.deny`. For a rule with `*`, add the exact name for each account's server too.
   - **Only where there is a private layer: the user decides which logins a session may read.** Heading 17 lists the login places on this machine. For each, the user picks one of two. Deny it, or leave it out with a reason in `CHECKS-LEFT-OUT`, and then every session can read it. A denied login stops its program in a sandboxed command. The program acts as logged out, or fails, and loses the settings in the same file:
     - `gh` and `glab`: no call to the Git host as the user.
     - npm and Yarn: no private package, and no registry or proxy that `~/.npmrc` or `~/.yarnrc.yml` sets.
     - Docker and Podman: no pull or push that needs a login. Docker loses its contexts too.
     - `kubectl`: no cluster.
     - Maven: no server login, mirror or proxy that `~/.m2/settings.xml` sets.
     - Terraform: no registry login, and no provider mirror that `~/.terraformrc` sets.
     - Git over HTTPS and curl: no login from `~/.git-credentials` or `~/.netrc`.
     - `aws`, `gcloud`, `az` and the other cloud tools: logged out.
     - `claude` and `ant`: no login or profile from their files (inferred, not tried). On a Mac, the login of `claude` is normally in the Keychain, which this doesn't close.
     - Each other program on the list: logged out.

     A deny gives less than it may seem:
     - Heading 17 looks at a fixed list. It leaves out `~/.ssh`, `~/.gnupg`, the macOS Keychain, Safari, Opera, and the settings of pip, Gradle, NuGet and Bundler. The head of `setup/login-places` names the rest. Unless the layer denies such a place itself, every session may read it.
     - Where only managed permission rules count (part 1, step 4), a `Read(...)` rule is ignored, so a deny doesn't stop the file tools. Only the administrator can.
     - A command named in `sandbox.excludedCommands` runs outside the sandbox, and can read each login. Heading 5 shows the layer's, and the base may name more. The doctor prints the whole list.
   - **Only where heading 11 names a file:** give each entry there a fixed version and a `checksum.sha256` (2026-12-28, "an apply installs no third-party archive that differs from its pin").
   - **Only where heading 12 shows a hook:** name the tool there by its full path. Its first line names a full path, or is `#!/usr/bin/env python3` (2026-12-28, "`hook-launcher` and `git-lockfile-lint` start no mise shim").
   - **Only where heading 13 shows a plain `fleet-decl` call:** write it as `"${FLEET_DECL_CMD:-fleet-decl}"` (2026-12-27, the entry on a first install).
   - **Only where heading 14 shows a line:** in that copy of the trust script, replace the two `py=` lines and `exec "$py" "$tool"` with `exec "$tool"` (2026-12-28, "installed Python tools start with the system's Python").
   - **Only where heading 15 names a hook that ends with 0 after a failed push:** let it exit 3 there (2026-12-27, "an alert that reached no phone"). The new base must be applied first, since an older one calls such a hook twice. Where the layer doesn't deploy the hook, the user changes it after part 3, step 7.
   - **Only where a command of the user's own runs both applies** (heading 16 shows the layer's). Ask about one kept elsewhere. A broken settings fragment now fails the base's apply first. The command runs `DOTFILES_LAYER_FOLLOWS=1 chezmoi apply`, then `chezmoi-overlay apply`, then `python3 "$(chezmoi source-path)/tests/apply-suites.py" settings`. Where that check fails, it runs `chezmoi apply ~/.claude/settings.json`, then the check again, and exits with its status (2026-12-25, the entry on a first install).
3. Show the user the whole diff. When the user says yes, commit it, and fast-forward the layer's `main` to it. Part 3 applies `main`.

#### Part 3. The apply

The user runs each command, in a terminal and not in a session. The session gives one step at a time.

1. Park or close every other session. An apply replaces tools that they use.
2. Pull the base once more: `git -C ~/.local/share/chezmoi pull --ff-only`. If it brings a new changelog entry marked ACTION, read that first.
3. Make both configs again: `chezmoi init`, then `chezmoi-overlay init`. Put the `startFile*` values, and `claudeHooks = false` where only managed hooks run, under `[data]` in `~/.config/chezmoi/chezmoi.toml`. Then run `chezmoi init` once more. Right: the file keeps the values.
4. `brew bundle --file ~/.local/share/chezmoi/Brewfile`. Right: it ends with "complete". Then open a new terminal.

   **Only where `/usr/bin/python3 --version` is older than 3.11** (part 1, heading 10): install mise's Python 3.15 now, before the apply. Without it, the new tools that read TOML refuse to run after the apply (2026-12-25, "nine tools start with the system's Python"). Right: the last line is the path of that Python. If `ls` finds nothing, as where `mise` is missing, stop and report it.

   ```sh
   py="$HOME/.local/share/mise/installs/python/3.15/bin/python3"
   [ -x "$py" ] || ( cd ~ && mise install python@3.15 )
   ls "$py"
   ```
5. Only if a folder is kept out: make the folder of the skip file, with this block. Then run `chezmoi-overlay apply ~/.dotlocal/sandbox-grants/skip`, for that one file. Until steps 7 and 8 are done, run neither `sandbox-grants check` nor `overlay-doctor` without `--machine`. The tools installed until then would open the folder.

   ```sh
   mkdir -p ~/.dotlocal/sandbox-grants
   ```
6. Check from the pulled source:

   ```sh
   ~/.local/share/chezmoi/private_dot_local/bin/executable_fleet-decl --check
   sh ~/.local/share/chezmoi/setup/overlay-doctor --machine
   ```

   Right: the first says "record is clean", or that there is no record. The second prints no `CONFLICT`. Only if no folder is kept out, run this too:

   ```sh
   sh ~/.local/share/chezmoi/setup/overlay-doctor; echo "exit $?"
   ```

   Right: it ends with "exit 0". The four checks print `MISSING`, not `CONFLICT`. Mend each `MISSING`, `PLACEHOLDER` and `CONFLICT` line in the private layer before the apply.

   Both commands read the deployed `~/Devel/mani.yaml`, which only step 8 replaces. Where the layer deploys that record, some findings may stand until step 8. These are `[…]` lines of the first command. They are also `MISSING manifest:` lines of the doctor, which then ends with "exit 1".
7. First compare the four downloads that the apply pins (2026-12-28, "an apply installs no third-party archive that differs from its pin"). This needs GitHub. It downloads into a new folder, and changes nothing in the home folder:

   ```sh
   chezmoi status --cache "$(mktemp -d)" ~/.oh-my-zsh ~/.oh-my-zsh/custom/plugins/nx-completion \
     ~/.tmux/plugins/tpm ~/.claude/skills/avoid-ai-writing
   ```

   No output means that nothing differs. A line that starts ` M` is unchanged since chezmoi wrote it, and the apply updates it. Expect such lines here. ` A` is new, and ` D` is a file that the apply removes. `MM` and `DA` were changed or deleted since chezmoi wrote them: look at those, and at each ` D`. Copy what is the user's own into `~/dotfiles-before`.

   Then `chezmoi diff`, then `chezmoi apply`. In the diff, look for a file of the user's own that would be replaced. If there is one, here or in step 8's diff, copy it into `~/dotfiles-before` before the apply. Right: `apply-status` says `deployed` for `base`. The suites run after that, and `apply-status` says `post-pass` once they have passed. If the apply stops with "SHA256 mismatch", or with `file exists` or `permission denied` on a path in `~/.cache/chezmoi`, no target was changed. Report it first. Then run `mv ~/.cache/chezmoi ~/.cache/chezmoi-refused-$(date +%s)`, and the same apply. If it fails again, stop.
8. `chezmoi-overlay diff`, then `chezmoi-overlay apply`. Right: `deployed` for `overlay`. Then run `chezmoi apply ~/.claude/settings.json`, and read what it says. Right: it ends with exit 0. Then run `fleet-decl --check` again, where there is a fleet record. Right: it says "record is clean".
9. `sh ~/.local/share/chezmoi/setup/overlay-doctor`. Right: exit 0, with no `MISSING`, `PLACEHOLDER` or `CONFLICT` line. Where a folder is kept out, this is the first run of the four checks. For a finding, mend it in the layer, commit to its `main`, and repeat steps 8 and 9.
10. Only where a project uses `pre-commit`: the rebuild of its hook folder, in the order of the entry of 2026-12-22. It downloads about 0.6 GB. **Skip it where part 1, step 4 showed `allowManagedPermissionRulesOnly` true.** The base's deny rules don't count there, so the tool would report a protection that isn't there. The rebuild needs every session closed, the one that guides these steps too. The user then does step 11 alone.
11. Restart the Claude daemon, at the machine and not over SSH: `claude daemon stop --any`. Then start a session in `~/.local/share/chezmoi`, and paste:

   ```text
   Read CHANGELOG.md, the section "Catching up from 2026-12-14 in one pass". Parts 1 to 3 are done. Do part 4.
   ```

#### Part 4. The check

The session reports each as works, doesn't work, or can't tell.

1. The user runs `claude-context-probe`, and then `claude-context-probe --fleet`, in a terminal. Right: the start file, the skills and the settings load. Where only managed hooks run, a hook that didn't run is right.
2. `sandbox-grants check`. Right: no finding. A change to a grant is the user's to say.
3. The `kb` listing once more. Right: no use is left.
4. One commit in a repository of the user's own. Right: its checks run and it goes through, also where there is no fleet record.
5. One seat starts, stages a handoff, is placed, and is refreshed. Right: the next session names that handoff, and the commit's message names the seat. Where `allow-self-refresh` is on, the seat asks for this refresh itself. Leave it open in no terminal then: what happens to an open one is not measured. If the old session comes back instead of a new one, turn the setting off.
6. One seat asks a question with `asks add`. The user answers in that session. Right: `asks show` gives the answer back.
7. Each configuration point of the private layer is seen at work (2026-12-25, "see each configuration point at work"). The user follows the part "Seeing each point at work" of `~/.local/share/chezmoi/docs/reference/private-layer.md`. It has four blocks to run in a terminal, some small tries, and two questions for a new session. Compare each result with its entry there. Some output is private, and that part says which.

#### Going back

The user runs each command, steps 1 to 6 in one terminal, with every Claude session closed. A session can't: it may not write the settings file. Read this from `~/dotfiles-before/CHANGELOG.md`, since step 3 takes the newer changelog away.

When to go back, and when not:

- If the apply was refused before it wrote anything, there is nothing to take back. Mend what it names.
- If it stopped at a download, nothing was changed. Run it again once GitHub can be reached. `--exclude=externals` doesn't get past it. For "SHA256 mismatch" or a path in `~/.cache/chezmoi`, see part 3, step 7.
- If one piece is broken, propose to switch it off, and report it.
- If commits, sessions or the shell don't work, go back.

An apply of the old commit is not enough. It leaves 112 new files on a Mac, and one more for each of `nightlyAudit` and `miseActive` that is on. In `~/.claude/settings.json` it leaves the base's fixed compaction window of 400,000 tokens, and it can leave the 55 new deny rules. Two faults follow: a session can't commit in a project that uses `pre-commit`, and an old `context-cap-percent` makes sessions compact too early.

So the steps are:

1. If `pre-commit-rebuild` ran, undo it first: `pre-commit-rebuild --undo`. The hook folder from before then stands again, with whatever sessions could write in it.
2. List what the new version manages, in both layers. Right: it prints "listed". If it doesn't, stop. **Where there is no private layer,** leave out each command in these steps that names `overlay`. Give `sort` only the `.base` file.

   ```sh
   keep=~/dotfiles-before
   chezmoi managed --include=files,symlinks > "$keep/new.base" &&
     chezmoi-overlay managed --include=files,symlinks > "$keep/new.overlay" &&
     LC_ALL=C sort "$keep/new.base" "$keep/new.overlay" > "$keep/new" && echo listed
   ```

3. Put both sources on the commits that `~/dotfiles-before/apply-status.txt` gives as "deployed head", and the saved configs back. Type each commit in place of the word in capitals.

   ```sh
   git -C ~/.local/share/chezmoi switch --detach BASE_HEAD
   git -C ~/.local/share/chezmoi-overlay switch --detach OVERLAY_HEAD
   tar -C ~ -xpf "$keep/files.tar"
   ```

   If Git refuses because of uncommitted changes, stop and commit them on a branch first.
4. Apply the old version, in both layers. A warning that the config file template has changed is expected. Look first: `ls -A ~/.claude/standards ~/.claude/skills/kb-tier0-writes` must find no file, since the new version deleted them. If it finds one before the first command below has run, it was made since: move it into `~/dotfiles-before`. Then:

   ```sh
   chezmoi apply --force ~/.claude/standards ~/.claude/skills/kb-tier0-writes
   chezmoi apply
   chezmoi-overlay apply
   ```

   The first command brings back 7 files that the new version had deleted: `SKILL.md` of the skill `kb-tier0-writes`, and in `~/.claude/standards` the files `autonomy.md`, `corrections.md`, `delegation.md`, `sessions.md`, `verification.md` and `working-style.md`. Without it, `chezmoi apply` stops at each of them and asks, as "has changed since chezmoi last wrote it". `--force` answers for every changed file that its command covers, so give it these two paths only. If it says "not managed", the old version is from before that folder: leave that path out, and run it again.

   If the second or third command asks about another file, leave the question open. If that file exists, copy it first, in a second terminal. Type its path from the home folder in place of the words in capitals, and keep the quotes:

   ```sh
   f="PATH FROM HOME"
   ( cd ~ && mkdir -p "dotfiles-before/asked/$(dirname "$f")" && cp -pR "$f" "dotfiles-before/asked/$f" ) && echo copied
   ```

   Right: it prints "copied". Only then answer `overwrite`. If it doesn't, stop, and answer `quit`.
5. List what the old version manages, and move aside what only the new one had. Nothing is deleted: each file goes to `~/dotfiles-before/leftover-files`, under its own path. To undo it, move it back.

   ```sh
   chezmoi managed --include=files,symlinks > "$keep/old.base" &&
     chezmoi-overlay managed --include=files,symlinks > "$keep/old.overlay" &&
     LC_ALL=C sort "$keep/old.base" "$keep/old.overlay" > "$keep/old" && echo listed &&
     LC_ALL=C comm -23 "$keep/new" "$keep/old" > "$keep/leftover" && wc -l "$keep/leftover"
   ```

   **If it doesn't print "listed", stop here.** A short list would move files that belong. Read `leftover`: it must name no file that the user made. Then:

   ```sh
   while IFS= read -r f; do
     if [ -e ~/"$f" ] || [ -L ~/"$f" ]; then
       mkdir -p "$keep/leftover-files/$(dirname "$f")" && mv ~/"$f" "$keep/leftover-files/$f"
     fi
   done < "$keep/leftover"
   ```
6. Last, put the saved files back once more, since the apply merged into the settings again. If you repeat step 5, repeat this one after it.

   ```sh
   tar -C ~ -xpf "$keep/files.tar"
   ```

   It replaces the files that `~/dotfiles-before/list` names. Those are the Claude settings, the agents, both configs, the fleet config and record, and the `kb` config. Each edit made to one of them since the save is lost, a granted permission included.
7. Restart the Claude daemon, at the machine and not over SSH: `claude daemon stop --any`. Then open a new terminal.
8. Start each seat. The old tool may refuse a handoff that the new one placed. It dates that file by its first commit. If it does, record the file again: `fleet-canonicals handoff <seat> --set <its handoff file>`.
9. Check: one commit in a repository of the user's own, one session, and `apply-status`.

What stays, and does no harm: empty folders of the new version, the packages from the Brewfile, and the new tools' records under `~/.local/state`. The answers in `asks` stay there too, and the old version can't read them.

To try again on another day: `git switch main` in both sources, give `~/dotfiles-before` another name, and start from part 1.

## 2026-12-25 (ACTION on a machine whose managed settings allow only managed hooks: set `claudeHooks = false`)

- Claude Code ignores every personal hook there. A new switch in the chezmoi data, `claudeHooks`,
  tells the base so. It is true unless a machine sets it false, and nothing changes where it is unset.
- With it false, the settings merge wires no base hook and takes out those an earlier apply left. The
  start file gains a short block on what a session does in their place. `overlay-doctor` prints the
  route for each hook. It names each hook still wired, or counts those whose command shows no program.
- ACTION there: add `claudeHooks = false` under `[data]` in `~/.config/chezmoi/chezmoi.toml`, then
  apply. The private layer's fragment declares no hook on that machine, and lists in `retiredHooks`
  each one it declared before.
- `overlay-doctor` also says so where the managed settings allow only managed hooks and the switch
  is not false.

## 2026-12-25 (a first set of seats to copy; nothing to do)

- `overlay-skeleton/` now holds four long-running seats under invented names, commented out, and a
  duties stub for each. `docs/reference/starting-an-organization.md` takes a new private layer to a
  first running seat. An existing layer changes nothing.
- `overlay-doctor` now reports a duties file that a seat declares and that still holds the
  skeleton's `FIXME(seat-duties)` mark.
- Step 7 of "Setting up a new machine" was wrong for a seat that has never run: it needs
  `fleet-canonicals init --handoff`, not `handoff --set`.

## 2026-12-25 (`fleet-canonicals place` moves a pointer that was left on an older handoff; nothing to do)

- `place` now looks at every seat's pointer, also when it places nothing. A pointer at a staged copy that
  an earlier run committed, or that is marked `SUPERSEDED`, moves to `<name>.md`.
- `place` can now exit 1 where it exited 0: `BY-HAND`, `OLDER-IN-FORCE` and `NOT-REPOINTED` lines name a
  seat, and say what to do. `status` shows `handoff BY-HAND` and exits nonzero for it.
- `follow` queues nothing when `place` prints `OLDER-IN-FORCE` for the seat it follows.
- Of a park and a checkpoint staged in the same minute, the one staged last now stays in force.
- `handoff --set` now takes the seat's stage lock. It waits while a `stage` or a `follow` holds it,
  then writes nothing and exits nonzero.

## 2026-12-25 (`run-repo-gates` lets a commit through where there is no fleet manifest; nothing to do)

- With nothing at the manifest's path (`$FLEET_RECORD`, else `~/Devel/mani.yaml`), a repository's
  tracked gate is no longer a refusal. The gate does not run, one line says so, and the commit or push
  goes on. This holds with or without `fleet-decl`.
- A manifest that is there and cannot be read still refuses. That covers a file that does not parse
  or may not be read, a folder, and a link with no target. A missing or wrong `yq` refuses too.
- A machine that relied on the refusal to notice a lost manifest now gets only that line. So does one
  with a mistyped `FLEET_RECORD`: a path with nothing at it lets the commit through.

## 2026-12-25 (a skill page over 14,000 bytes is refused in the base; nothing to do)

- A commit or a landing in the base now fails when a `SKILL.md` is over 14,000 bytes. The long pages
  there have their own figure in `.skill-page-limits`, which only shrinks.
- Nothing checks a private layer's pages yet. It can run the same rule on its own checkout
  (`docs/reference/private-layer.md`, "Skill pages have a limit").

## 2026-12-25 (`git-snapshot` runs nothing that a repository names, and refuses where it cannot do that; nothing to do)

- `git-snapshot` no longer runs a filter, hook, fsmonitor, pager or fetch that a repository or a submodule names.
  It reads a checkout as `repo-read` does. It is now Python and needs `repo-read` beside it and `/usr/bin/python3`.
- It now ends with an error in some places where it saved, or said nothing, before. The command that it guards
  then does not run. The places are these:
  - inside a submodule;
  - in another checkout that `repo-read` refuses, such as a worktree of a bare repository or a linked `.git`;
  - in a folder shaped like a git folder;
  - with staged files in a repository that has no commit yet, and with a branch that cannot be read. Both
    ended with exit 0 and no word before;
  - where a tracked folder is a symbolic link now;
  - with a link at `info/exclude` or `info/attributes`;
  - with a `core.worktree` or a `GIT_DIR` that names something else;
  - with git 2.54, where there is a ref to write;
  - where the save could leave the repository. Nothing is saved there. That is so for:
    - a link at `objects`, `objects/info`, `objects/pack` or a two-letter folder in `objects`;
    - an `extensions.refStorage` other than `files` or `reftable`;
    - a link at `refs`, `packed-refs`, `logs`, `logs/HEAD`, `reftable`, `reftable/tables.list` or below
      `refs/git-snapshot`;
    - a `reftable/tables.list` that cannot be read, or holds a line that is no bare file name;
    - a `HEAD` that names a ref under `refs/git-snapshot/`, directly or through symbolic refs.
  - where the ref's `.lock` file exists, or git does not read the new ref back.
- One gap is left. These looks come before the write, so a program that runs at the same moment can plant a
  link after them. New objects can then land behind it, though the save ends in an error. With `reftable`
  storage, git's write of the ref can follow such a link, or a `tables.list` changed then.
- With files storage, `git-snapshot` writes the ref's file itself, and syncs it and its folder to the disk. It
  ignores `core.sharedRepository` there and for the snapshot's objects.
- `GIT_SNAPSHOT_SKIP=1` runs the guarded command without a snapshot.
- A file with a clean filter, such as one in Git LFS, is saved with its full content. So a snapshot of it takes
  the file's size in the repository's object folder. Where a filter changes what it gets, as an encrypting one
  does, `checkout <ref> -- <path>` and `stash apply` give back wrong content. `git show <ref>:<path>` gives the
  bytes as git stores them, before a filter.
- Where git itself converts a file (`eol`, `working-tree-encoding`, `ident`), those are not the bytes that were
  on disk. There, without a filter, `checkout <ref> -- <path>` gives the right line ends and encoding. With a
  filter and such a conversion together, neither command gives it back exactly.
- Two things are not saved, with exit 0 and no word of them. One is a change to a file marked
  `git update-index --assume-unchanged`. The other is an edit inside a submodule, which `git reset --hard`
  discards where `submodule.recurse` is on.
- In a merge conflict, a staged version that differs from the file is not in the snapshot either.
- No copy of untracked files replaces another. No link below `git-snapshot/` in the state folder is
  followed: a link there ends in an error.
- A snapshot's author is `git-snapshot`. `--untracked` covers the whole checkout from a subfolder too.
- Where git would use another ignore file than your global one, as when the repository's own config sets
  `core.excludesFile`, neither of the two counts. A file that only one of them names is saved.

## 2026-12-24 (a seat may start with an MCP server file of its own; nothing to do without the key)

- The fleet record takes `canonicalMcpConfig` on a seat's project: one server file, under `/usr/local/lib/`,
  such as `/usr/local/lib/example-server/server.json`. The entry of 2026-12-25 above adds a second place.
  `up`, `refresh` and `resume --fork` pass it as `--mcp-config`, right before `--settings`. A seat
  without the key starts as before.
- **A seat's line may land only when its file is installed.** A file under `/usr/local/lib/`, and every folder
  above it, must be root's, not writable by group or others, and no symbolic link. The file must be readable
  JSON with an `mcpServers` object. Else the start is refused, and `refresh` refuses before it stops the seat.
- **The first start with the key is an `up`** (or a `refresh`, which closes the old session first). A wake
  keeps the old session's options.
- `resume` never wakes a seat with the key in place. It refuses and names the command to run.
- `resume`, the wake in place included, now reads the record. While the record can't be read, it wakes no seat.

## 2026-12-24 (`fleet-repo update` runs nothing that a checkout's config or hooks name; some checkouts are now held)

- `update`'s git runs from a private folder, never from the checkout's own config. A session launch
  runs it. `clone` and `check` are as before.
- Each git of `update`, with what it starts, can write only the checkout and that folder. A linked
  worktree's can also write the main checkout's `.git`. It needs a `bwrap` that has `--bind-fd` on Linux, and
  `sandbox-exec` on macOS. Where neither starts, such as inside a session's sandbox, every checkout is
  held with a line that says why. Where the tool is missing, or cannot start outside a sandbox, `update`
  also exits 1. A seat still starts, and says that the update failed.
- `update`'s git, and all it starts, runs without mise's shim folder on its `PATH`. Empty, relative and
  in-checkout entries go too. A program that exists only as a shim isn't found: the update that needs
  it fails with git's error, and exit 1. On any machine, this covers a
  global or system-wide git config that names such a program: a filter, a credential helper or a hook.
  The same holds for an entry with a link on its way inside the checkout.
- `update`'s git gets `/bin/sh` as `SHELL`, and no `ZDOTDIR`, `ENV` or `BASH_ENV`. So the shell that
  ssh starts for a `Match exec` adds no shim. A zsh script, or a line that calls zsh, still reads
  `~/.zshenv` and finds the shims.
- `update` also exits 1 when a filter does not run or `git status` fails, and shows git's error. It shows
  what a merge that succeeds writes, such as a configured hook's warning.
- After a filter that isn't `required` did not run, the branch has moved and the files stay unfiltered.
  The next update says `already up to date`. Run the command that the line names: it filters them again.
- `update` itself writes nothing in a checkout: git or a small contained command does. A declared
  worktree inside the checkout with a symbolic link on its way is not updated, with exit 1. Declare its
  real path.
- `tests/test-fleet-repo-contain.py` is never cached, and fails where the tool cannot start outside a
  sandbox. A Linux machine needs `bwrap` installed, or its apply stops at this suite.
- A program that git starts, such as a global filter, can write nowhere else either. ssh runs with
  `ControlMaster=no`, and only warns when it cannot add to `known_hosts`.
- A held or refused tree's line names the files in the way. A tree whose `HEAD` changed during the
  fetch is held. So is a `.lfsconfig` with a `file://` address or a path. `pruneTags` in a
  checkout's config no longer counts.
- `fleet-canonicals` starts `fleet-repo update` from `/` and names the launch folder with `--from`.
- The remote's address is now the manifest's `url`. A changed `origin` in a checkout, and
  `core.sshCommand`, `url` rewrites or a credential helper set in it, no longer count for `update`.
  Set them in your global config or the manifest.
- A checkout is held if an update needs a hook of its own. So is one with a filter or hook that only
  its own config sets. It gets one line, and nothing is fetched or merged. Update it with `git pull`.
  Git LFS's hooks count only where a `.gitattributes` marks a path `lockable`.
- A partial clone, such as a `container.filter` one, is held too.
- No hook of a checkout or of a hooks folder runs after an update, a global `core.hooksPath` included.
  A `hook.<name>.command` in your global config does run. No submodule is fetched, and no automatic
  gc or maintenance runs.
- A checkout that uses Git LFS with a `file://` or path remote is held. So is one whose config has
  `include` or `includeIf`.
- `fleet-repo` now needs `repo-read` beside it; the base deploys both.

## 2026-12-24 (a settings fragment that prints two JSON values counts as failed; nothing to do)

- A private settings fragment must print exactly one JSON object. Before, one that printed `[]` and then
  `{}` counted as working, and the base's grants replaced the live ones. Two objects stopped the merge.
  Both now count as a failed fragment: the live grants, denies and hooks stay, and stderr names it.

## 2026-12-24 (a settings fragment that is not read keeps the live grants and hooks, and `sandbox-lock status` sees a quoted `"true"`; nothing to do)

- An apply keeps the live grants when a settings fragment fails or prints no JSON object. Those are
  `sandbox.filesystem.allowWrite`, `sandbox.excludedCommands` and `sandbox.network.allowedDomains`.
  Before, the base's grants replaced them. The live entries are now joined with the base's, and the
  line on stderr names the fragment.
- Its live hooks stay too, joined with the base's. Before, each event that the base declares got the
  base's list only.
- One rule narrows that. A live hook goes when the base hooks the same program in the same event.
  So an old form does not run beside the new one. The program is the first word that is no
  `NAME=value`, by its last path part. A hook of your own for that program is then missing until the
  fragment works. stderr names its event and program.
- `sandbox-lock status` no longer answers `in` where `sandbox.filesystem.disabled` is a quoted `"true"`,
  in the user or the managed settings. A managed value that is neither a boolean nor a quoted one no
  longer lifts the user's.

## 2026-12-24 (`fleet-canonicals refresh` updates before it stops a seat whose launch folder is missing; nothing to do)

- `refresh` of a seat whose declared launch folder is missing now runs the checkout update before the
  handoff check and before any stop. A folder that stays missing is refused, and no session is stopped
  or started. Before, the session was stopped and its successor then failed to launch.
- The update names the fleet record that `fleet-canonicals` read to `fleet-repo`, in `FLEET_RECORD`.
  A second `mani.yaml` near the launch folder no longer redirects it.
- A record that cannot be read, and a `FLEET_ROOT` that is no folder, are named as such in the
  `checkout` line.

## 2026-12-24 (the settings merge keeps live values under a bad block, and `sandbox-lock status` reads `sandbox.enabled` strictly; nothing to do)

- A fragment whose `permissions`, `sandbox`, `sandbox.filesystem` or `sandbox.network` is not an object
  now has that block dropped, with a line on stderr that names it. The live values stand, and the rest
  of the fragment applies. Before, a `null` removed live values and a string failed the merge.
- `sandbox-lock status` no longer answers `in` where `sandbox.enabled` is neither true nor false, such as
  `null` or a quoted `"true"`. A quoted `"true"` or `"false"` in the managed settings counts as that
  boolean, as Claude Code reads it.
- Skill `writing-zsh-commands` has a rule: start no program that opens a window, unless the work needs
  it, and say so first.

## 2026-12-24 (`local-context-sync` asks `repo-read` and runs no git itself)

No private-layer change. An apply starts `local-context-sync` outside a sandbox, and it ran git in clones
whose config a sandboxed session can write. It now asks `repo-read name`, a new question for one file at
the top of a checkout. In an ordinary checkout and a linked worktree it decides and prints as before.

It now refuses a submodule, a clone made with `--separate-git-dir` and a `.git` that is a link. There
it writes and removes nothing, names the folder in one line, and fails the run. Remove the text for such
a clone from the private layer, or make it an ordinary clone. The line says when the record needs an edit.

A linked `info/exclude` and a worktree moved by hand fail the run too, and the line gives the step that
mends each, such as `git worktree repair`. A clone where git does not answer in time gets one question and
one line, and the run goes on to the next clone.

## 2026-12-24 (`repo-read` asks git for the tools that run outside the sandbox; ACTION)

A repository's own config can name a program, and git runs it. `fleet-canonicals`, its request runner,
`disk-audit`, `claude-usage-report`, `apply-status` and `claude-project-settings` run outside the sandbox
and called git in folders that a session can write. They now ask the new `repo-read`, which reads no config
of the repository. Some other tools still call git there; `tests/test-git-outside-sandbox.py` names them.

One is `fleet-repo`, which the request runner starts for `up`, `refresh` and `resume`. Its `status` now
runs with `core.fsmonitor=false`. Its other calls still read the checkout's config.

- A handoff is looked up in one checkout only. With another `.git` between that checkout and the file, the
  file is refused, and `place` copies nothing. Look at that `.git`, and remove it if nobody needs it.
- `claude-project-settings` writes no directory's `settings.json` where `repo-read` cannot say whether git
  tracks it, as in a submodule.
- `repo-read` makes its private git folder in `/run/user/<uid>`, else in `~/.local/state/repo-read`, a new
  folder that no session may be granted. A link, another user's folder or one open to others is refused.
- A file in the staging or the stub folder is accepted by its place and dated by its name. No git runs there.
- The request runner dates a file by git only in a handoffs folder.

**ACTION:** set `handoffs-repo` in `~/.config/fleet-canonicals/config` to the checkout that holds your
handoffs. Without it the nearest `.git` from `handoffs-search` upward counts, also one planted there.
Where the handoffs folder and `handoffs-search` lie in different repositories, set the key before the next
start of a seat. Without it the launch gate, the request runner and `place` refuse the handoffs.

## 2026-12-24 (Ghostty on Linux no longer takes copies from programs; tmux uses `wl-copy`; ACTION)

**ACTION, on a Linux machine with Wayland:** install `wl-clipboard`, if `command -v wl-copy` finds
nothing. After the apply, reload tmux (prefix, then `r`) and Ghostty's configuration (Ctrl+Shift+comma).

On sway, a copy that a program made through Ghostty (OSC 52) could make that Ghostty paste its own old
text from then on. Ghostty now has `clipboard-write = deny` on Linux. Where `wl-copy` exists, tmux hands it
each copy: from copy mode, a mouse drag, and a program's OSC 52. macOS does not change.

**What stops working:** a copy by OSC 52 in a Ghostty window without tmux, for example from a program
over SSH. Selecting with the mouse and Ctrl+Shift+C still work.

## 2026-12-24 (`swaylock` takes over when `hyprlock` ends without an unlock; ACTION)

**ACTION, after the apply, on a Linux desktop that runs hypridle:** log out and in again. A running
`hypridle` keeps the `lock_cmd` it started with. `swaylock` and its PAM file must be installed; without
them a failed `hyprlock` leaves the screen with no locker, and the journal says so.

A `hyprlock` that crashed on a locked screen left no program that could unlock it. `hypridle`'s
`lock_cmd` now names a script of the base, `~/.local/bin/hyprlock-or-swaylock`. It starts `hyprlock`,
and starts `swaylock -c 000000` when `hyprlock` ends without saying `Unlocked, exiting!`. `lock_cmd` also
starts `swaylock` itself when the script cannot run. A second lock
screen right after an unlock means a new `hyprlock` changed those words. The suite
`suite-hyprlock-or-swaylock` checks the installed program for them.

## 2026-12-24 (a note no longer goes into Claude Code's memory store; ACTION)

Skill `recording-what-you-learn` no longer sends a `promote--<slug>.md` note to the memory store. A
session that can't write the right home puts the note in its report or its handoff, with the
destination and the reason. `memory-doctor`, `fleet-repo` and two other skills now say what to do
where a domain's settings close Claude's projects folder to the file tools.

**ACTION:** if your private layer has a hook on memory writes, remove `promote--` from its refusal
text and from what it lets through. Take each `promote--*.md` file already in a store to its
destination. Do both before a permission rule denies the store to the file tools.

## 2026-12-24 (`fleet-slot` recorded `mean_cores` 0.0 for held runs; don't use those figures)

- **Don't use the `mean_cores` of a held run** (`share-end` with `hold` true) recorded before this
  change reached the machine. The tool measured its own launcher, `uv`, which uses no processor time,
  so the figure reads 0.0 or close to it whatever the run used. Peaks and task figures are not
  affected, and nor is a `share` that runs its command itself.
- Held runs now record the mean of the program that holds the claim. Where that process cannot be
  shown, the figure is null with `mean_cores_reason`. No action.

## 2026-12-24 (`wt-bootstrap` runs `npm ci --no-audit`; nothing to do)

`npm ci` sends the names and versions of the installed packages, private ones included, to the
registry's audit endpoint. `wt-bootstrap` runs it in every new worktree, so it now passes
`--no-audit` and that request is not sent. This covers the plain route and the one with a mise
environment. The line it prints names the flag. pnpm's route is unchanged:
`pnpm install --frozen-lockfile` has no audit step. To get a report, run `npm audit`.

## 2026-12-23 (`fleet-canonicals`: what `status` says of a seat, and a snapshot that hangs or stops; ACTION on Linux where the snapshot timer runs)

**ACTION, on Linux where `fleet-canonicals-snapshot.timer` is enabled:** after the apply, run
`systemctl --user daemon-reload`, or log in again. Until then systemd ends a snapshot run after 30
seconds. On macOS there is nothing to do.

- In a sandbox, a live seat that the sessions list omits now reads `OK (from the session snapshot;
  ...)` when the snapshot shows one listed row of the name. That row's own process must run it. It
  read `LIVE-UNLISTED` and `status` exited 1.
- `status` prints the version and context fields of the snapshot without control characters.
- A blocked seat with no recorded reason now reads `blocked 12m, no reason recorded`.
- A `snapshot` run past `snapshot-run-limit` (240 seconds) ends itself and keeps the old snapshot.
  A run that a signal ends says so.
- The request runner now reports when it saw no usable snapshot (at most `snapshot-max-age` old) for
  10 minutes, once per outage. The report goes through `~/.config/dotfiles/alert` where a machine has
  that hook. A hook that fails or hangs is tried three times, then hourly.

## 2026-12-23 (`fleet-canonicals`: the help is a data file; nothing to do)

Nothing to do.

- New deployed file `~/.local/share/fleet-canonicals/help.txt`, the text `fleet-canonicals help`
  prints. `FLEET_HELP_TEXT` names another. Without the file, help prints one line that names the path
  and fails. Every other verb works as before.

## 2026-12-23 (`fleet-canonicals`: the roster is asked after a stop; `--stub` refuses earlier; nothing to do)

Nothing to do.

- After a stop, a closing verb asks the daemon roster for the session. An entry is stale when nothing
  in it is a session's live process: the row is deleted at once. A live parent counts as the old one
  only where the entry named it, unchanged, before the stop.
- Any other entry has until 5.5 seconds after the signal to go; else the row is kept. The daemon
  starts a session again about 10 seconds after its process ended unless its row is deleted first.
- A dead seat whose entry is stale can be refreshed. An entry in doubt still keeps the row, as does a
  start time that cannot be read as one.
- One line says when the roster listed the session and then let it go.
- `refresh` refuses before it stops anything where the roster cannot be read, or a row with a live
  process has no session id.
- A `refresh` that stops a seat and does not start it ends with the command that does, also when
  TERM, HUP or INT ends it. Where the handoff check can no longer find the stopped session, that
  command is `refresh --force`, for a terminal.
- `refresh --stub` no longer writes the stub and then refuses over a holder with no session id.
- A stub that cannot be written is refused before any process is stopped.
- A half-written pid record is read again, and seen before the stop. The output says when a process
  ended but its row was kept.
- The line for a live holder says what ends that state. A holder that is only in doubt is not called
  live.
- A refused `resume` printed a command with `fleet-canonicals` twice. It now runs.
- One limit stands: where the request queue's script is missing, an unreadable pid record keeps no
  row.

## 2026-12-23 (`fleet-canonicals`: advice that runs for its reader; two more reasons to keep a row; nothing to do)

Nothing to do.

- A line that advises a request now fits its reader. A plain terminal gets `--as`. A session that the
  runner would not take it from is told whom to ask. Where no one may ask, the line says so.
- Outside a sandbox, a refused `refresh` or `down` of an unlisted seat no longer names a request.
  The runner would refuse it or find nothing. The line says to retry after the next snapshot.
- A row that lists a dead pid is now kept while the daemon roster lists its session.
- A row is also kept when its session has a live process as `claude rm` would run.
- A kept row's line names a way out: `claude rm`, or what to do with an unreadable pid record.

## 2026-12-23 (`fleet-canonicals`: a live process that holds a seat's name keeps its row; nothing to do)

Nothing to do.

`down` and `refresh` deleted a row while a live process held the seat's name under another session id.
They now keep it, as `dedupe` does for a process that no other listed row accounts for. `down --stub`
and `refresh --stub` replaced the recorded handoff before the stop. They now do so only once the seat
is stopped.

## 2026-12-23 (`fleet-canonicals`: a row is kept unless its session is shown to have ended; nothing to do)

Nothing to do.

A row with no process found was deleted, though a half-written or unreadable pid record, or the daemon
roster, could show the session running. It is now kept, and the line names what was not read. Every
process of a session is stopped before its row goes. `resume --fork` exits nonzero when an old session
or row is left.

## 2026-12-23 (`fleet-canonicals`: what a stopped seat is told to run; `up` and `resume-at` refuse in any sandbox)

To do: run `resume-at` from a terminal. A session that armed it from inside its sandbox no longer can.
It can ask its human, or use `wait-for-reset`, which starts no seat.

- `status` and `up` told a stopped seat to `refresh` even where the handoff check would refuse it.
  They now name `resume` then, where there is a transcript. Where the pointer is wrong they name the
  `handoff --set` that corrects it, and in a sandbox the `request` form. Where the check cannot tell,
  they name `resume`, `refresh --force`, or both.
- A `refresh` with no recorded handoff now also names `resume`, or `init --up` for a seat that never
  ran.
- `up`, `start`, `init --up` and `resume-at` now refuse inside a sandbox before they act, and name
  `fleet-canonicals request`. Before, `up` refused only a seat that the session snapshot lacked.
  `--dry-run` still runs.

## 2026-12-23 (`fleet-canonicals`: a session that may still run keeps its row; closing verbs refuse in a sandbox; nothing to do)

Nothing to do.

A process that refused the signal read as ended, and its row was deleted while it ran. So did a
process that outlived TERM and KILL. Both now keep the row, and the line says where to close it from.

`down`, `refresh`, `dedupe` and `resume --fork` now refuse inside a sandbox, unless `--dry-run`. A
sandbox cannot see another session's process, so a running one read as ended. Run them from a
terminal, or for `down` and `refresh` use `fleet-canonicals request`.

## 2026-12-23 (the sandbox lock also hides 24 sockets of system services under `/run`; ACTION)

**ACTION, before the apply:** check whether a tool of yours reaches one of these sockets from inside a
sandbox. Such a tool stops. Commands that run outside the sandbox are not affected. Linux only.

The sandbox lock hid four folders. It now also hides these sockets, so the list holds 28 places:

- under `/run/systemd`: `io.systemd.` `AskPassword`, `Credentials`, `FactoryReset`, `Hostname`,
  `Import`, `Login`, `ManagedOOM`, `Manager`, `sysext`, `SysInstall`, `SysUpdate`, and the link
  `Shutdown` (to `Login`);
- also there: `resolve/io.systemd.Resolve` and `.Resolve.Monitor`, `userdb/io.systemd.DynamicUser`,
  `machine/io.systemd.Machine` and the link `MachineImage` (to `Machine`),
  `io.systemd.StorageProvider/block` and `/fs`, `netif/io.systemd.Network`;
- outside it: `/run/polkit/agent-helper.socket`, `/run/cups/cups.sock`, `/run/avahi-daemon/socket`,
  `/run/seatd.sock`.

Inside a sandbox, printing through CUPS stops, and so does local network discovery through Avahi. So
do `systemd-creds` run as a user, and name lookups through `systemd-resolved`'s socket. A direct
lookup of a public or `.local` name fails in a sandbox. systemd's dynamic users are not found there.
Both are by reading, not tried.

**`bwrap` 0.5.0 or newer.** A link and its target put two masks on one socket (by the public source of
sandbox-runtime 0.0.74, not tried). `bwrap` 0.4.x would refuse the second (by reading its source).

- **Limits.** A socket that does not exist when a command starts is skipped, and the command runs
  (seen on Claude Code 2.1.357, Linux). One that appears during a command stays reachable by it (by
  the public source of sandbox-runtime 0.0.74, not tried). One that its service deletes and makes again
  may not be hidden from a command that is already running; not measured.
- **An exception.** Declare the socket's exact path in `declared.sandbox.filesystem.allowRead` of the
  domain's settings fragment, or in the managed settings where they set `allowManagedReadPathsOnly`.
  A folder above it does not re-open it. `Login` or `Machine` needs its link declared too
  (`Shutdown`, `MachineImage`). Both are by the public source of sandbox-runtime 0.0.74, not tried.

  `sandbox-lock status` then answers `cancelled`, and `fleet-canonicals status` reports the lock as
  not in effect. There is no exception that keeps them quiet.
- **An `allowRead` you already have** on a folder above a socket, such as `/run/systemd`, re-opens no
  socket. That is by the public source of sandbox-runtime 0.0.74, not tried. `sandbox-lock status` still
  answers `cancelled` for it: remove or narrow it.
- **After the apply.** `sandbox-lock status` answers `in`. An answer of `partial 4/28` means that the
  apply did not rewrite the settings: check `jq` and apply again. With the lock out (`sandbox-lock
  off`), the apply leaves all 28 out.

## 2026-12-23 (the fleet record: `canonicalDefaults:` holds what seats share; nothing to do)

Nothing to do.

The fleet record may hold a top-level `canonicalDefaults:` map. A project that declares `canonical`
takes each value that its own entry doesn't hold, with limits for three keys. A default manager goes
to no director, program-manager or independent seat, nor to the manager itself. Default register and
decision records go to builder seats only.

A project seat that takes a default manager is told that
the manager gives it orders. A YAML null in a seat's entry opts it out. A default
`canonicalBgIsolation: none` applies to every seat that takes it.

`fleet-decl` resolves the map, so every tool that reads the record through it sees the same value.
`--check` reports a default that no seat's role may take. The fleet manifest page lists the keys the map takes.
A record without the map reads as before.

## 2026-12-23 (the fleet record: a seat may set `canonicalBgIsolation`; nothing to do)

Nothing to do.

A seat's entry may set `canonicalBgIsolation`, to `none` or `worktree`. `fleet-canonicals` puts it in
the launch settings as `worktree.bgIsolation`, over the value of the seat's launch file. So two
seats of one repository can differ. A YAML null means not set. Another value refuses the launch, and
`fleet-decl --check` reports it. A seat without the key launches as before.

## 2026-12-23 (`fleet-canonicals`: `up` updates the checkout before the handoff check, not after it; nothing to do)

Nothing to do.

A seat whose checkout holds the handoffs could start from text that nobody had checked. The update
ran after the check, and could bring a revert of the handoff in. `up`, `init --up` and `resume-at`
now update once, then check.

After that update they also check what the launch needs. `init --up` exits nonzero for a seat that it
does not start. A seat with no handoff file gets no update. Nor does one under a stop that
`resume-at` obeys. `--dry-run` updates nothing and says so.

One limit stays. Another seat's update can move the checkout that holds a seat's handoff, between
the check and the moment the session reads it. So a seat does not always start from the checked
text.

`refresh` is unchanged and has a hole. It checks, stops the old session, and only then updates, with
no second check. So its update can bring in handoff text that nobody checked. For a seat that is
running, `down` and then `up` checks after the update. For a seat that is not, `up` does.

A start by `up` or `init --up` whose update fails now prints `the start goes on` where it printed
`launching anyway`.

## 2026-12-23 (`asks`: a seat's `--spoke-to-me` answer is a report to every other seat, not a yes; nothing to do)

Nothing to do.

A seat may record the human's answer to its own question with `--spoke-to-me`. Another seat that the question
named was shown those words as his own, on that seat's word alone, and could take them for his yes.

- To the seat that recorded it, the answer prints as before.
- Every other seat reads "<seat> reports that Jeremy said", with the words and the time, at its start. The next
  line says that this is information and not his yes, and that a seat which needs a yes asks the director.
- `asks show` prints the same to every reader but the recording seat's own session, and where it cannot tell who
  reads. `asks list` shows only open questions, so it prints no answer.
- The director's answers, and the note about a replaced answer, print as before. Who may answer is unchanged.

## 2026-12-23 (`asks`: every copy of a question id that two folders hold counts for who is involved; nothing to do)

Nothing to do.

A copy of a seat's question, hand-written into another folder with an earlier time, hid the director's answer
from the seat that asked. That seat's `asks list --mine` also dropped the question. Every copy of such a
disputed id now counts.

- A seat that wrote a copy, or that a copy names with `--seat`, sees the question under `asks list --mine`.
  At its next start it is shown an answer it has not seen.
- Until the director answers, each such seat's start text lists the question under "Disputed questions". It
  says that no `--spoke-to-me` answer counts.
- A start text shows no copy's text or entry, since which copy is real cannot be told. It shows the id, each
  folder that holds it, the answer once there is one, and the `asks show <id>` to run.
- A start text never shows a disputed id that `asks add` could not have made. An answered one shows with
  the folders in place of the id. An open one is only counted, with a pointer to `asks list`.
- At most 10 disputed questions show in one start. The last line counts the rest.
- `asks list` and `asks show` name every folder that holds the id as the asker. Their question line is the
  earliest copy's, which may be the hand-written one. The `list` line says to read every copy, and
  `asks show` prints each copy's writer and text.
- One start reads the record once for both blocks, so each warning prints once.
- Who may answer is unchanged: only the director may answer a disputed id.

## 2026-12-23 (writing that colleagues read: a page to point a session to, and direction for each kind; nothing to do)

Nothing to do.

- `docs/reference/writing-for-colleagues.md` is new. It sets a Claude Code session up to draft pull request
  descriptions, stories, epics, design docs, documentation and updates, on a machine that hasn't applied
  this version too. Its rules file, `~/.claude/rules/drafts.md`, is written only by the page's own block. No
  apply writes it.
- Skill `writing-standard` has a new page, `references/situations.md`: who reads each kind of text, what it
  must hold, what to leave out and how long it is. Section 11 of the skill points to it.

## 2026-12-23 (`git-branch-gone` and `worktree-removable` refuse more; nothing to do)

Nothing to do. An apply deploys both tools together, and `git-branch-gone` needs `worktree-removable`
beside it. With an older, empty or broken one, `git-branch-gone` and `fleet-readout unlanded` exit 2 and
say so.

- **The `git cherry` test**, in both tools, now counts only where more holds. The branch has no merge commit
  that the integration branch lacks. Each patch id is on the integration branch as often as the branch has
  it, when whitespace counts. A committed submodule move counts though Git is told to ignore the submodule,
  and a patch that holds a NUL byte proves nothing. Before, `--delete` could delete a conflict's resolution,
  an edit made in a merge, a change of indentation, or a submodule move. The same patch at another place in
  the file still counts.
- **The merge-tree test** does not count where a merge driver could hide an edit. That is a clone whose
  Git configuration, at any level, sets `merge.<name>.driver` or `merge.default`. It is also a branch for
  which a changed or added path has `merge=union`. It runs with `merge.renormalize` off and rename
  detection on, with Git's default rename limit. Before, a merge could hide a line the
  branch deleted or an edit it made. Where the integration branch renamed and rewrote a file that the
  branch deleted, the deletion can still be lost.
- **Equal trees.** A branch whose remote tip holds the same tree as the integration branch is integrated,
  whatever merge driver is set. As with the merge-tree test, only what the tip holds counts: a branch whose
  work was reverted on it is integrated.
- **Grafts and replace refs.** Neither tool reads them, so neither can make an unlanded branch look landed.
- **The deletion.** `git-branch-gone` refuses a remote whose push URLs differ from the one URL its tip is
  read from, such as a fan-out remote. It refuses a remote branch that is a symbolic ref, and names the
  branch it points to; before, deleting one deleted that branch. A server too old for protocol
  version 2 does not say that a branch is one, so there it is not seen. It deletes only the tip it judged,
  so a commit pushed meanwhile stays, and it sends no tags.
- **Runs.** Two `git-branch-gone` runs at once no longer share temporary refs. It answers the same from a
  subfolder.
- **Refusals** name the merge commit, setting or path, and leave the deletion to a person.
  `worktree-removable` names a merge commit too in the reason it keeps a worktree.
- **`fleet-readout unlanded`** (below) runs the same tests, so it lists a branch that they do not find integrated.
- **A known limit of `worktree-removable`**, now in its `--help`: a submodule that Git is told to ignore can
  hold edits, new commits or untracked files that it does not see.

## 2026-12-23 (a seat's idleness is seen, explained and reported, and so is a branch that waits; ACTION for a private layer with a `fleet-canonicals` config)

**ACTION, for a private layer that ships `~/.config/fleet-canonicals/config`:** add `person-name = <the
name that seats write for you>`. Without it, `idle set` and `land waits` accept `waits on <your name>` as a
whole reason. Nothing else is needed: the snapshot's timer records the new keys once the apply has run.

- **Activity.** Each live seat's line in `fleet-canonicals status` ends with `working`, `tasks`, `blocked`
  or `idle` and for how long. `activity ?` with a cause means a source could not be read, and names it.
  Examples: a half-written last line, a folder that cannot be read, no process record for the seat. A bare
  `activity ?` is a seat that has run no turn. A turn that ended
  with no end mark (interrupted, refused or cut off) reads as ended after 2 minutes.
- **Spells.** A turn that no snapshot saw still starts a new spell. The activity is advisory, and the exit
  status is unchanged.
- **Tasks.** A seat is in `tasks` when its turn has ended and its own subagent or background command still
  runs.
- **`down` and `refresh`.** A queued one goes ahead as before, apart from the unreadable transcript below.
  From a terminal, both first name each seat that runs work of its own, which they end. That is a seat whose
  process record says `shell` (a background command). It is also one whose turn has ended while its subagent
  still runs. A subagent is not named while the newest line of the seat's transcript is half-written.
- **Unreadable transcripts.** A transcript that opens and then fails to read no longer ends the runner's pass
  for every seat. A queued `down` or `refresh` of that seat is refused, and a person can still stop it from a
  terminal. A line that may be a prompt and has an odd shape still ends the pass, so it stops nothing.
- **Unread activity.** `status` shows `activity ?` with its cause, and `fleet-wait` says `idle seats NOT all
  watched`, also for a seat with no process record. The activity passes over the unreadable pid record of a process that no longer runs.
- **A FIFO** under a transcript's name no longer hangs a reader. It reads as unreadable. A FIFO under a pid
  record's name no longer hangs the snapshot.
- **Reasons.** `fleet-canonicals idle set|clear|list` records why a seat is idle, and `status` ends an idle
  seat's line with the reason that counts, or `NO REASON`. `land waits <branch> --for TEXT --look-again
  TIME` records what a branch waits for, and `--clear` ends the wait of the folder that runs it.
- **The wake.** `idle-wake-seats` names who is told, by default the director. Their `fleet-wait` also ends
  for a seat idle for `idle-wake-minutes` (20) with no reason. It ends for an idle seat whose reason is
  over, and for a seat blocked for `blocked-wake-minutes` (5). Each spell wakes it once, and once more when
  its reason ends, and its first line says whether idle seats can be read now; `fleet-wait --help` has the rules.
- **The list.** `fleet-readout unlanded` lists, by seat, the branches on each repository's `origin` that are
  not on its default branch, with what each waits for. It leaves out, and counts, a branch that
  `git-branch-gone`'s tests find integrated. A branch that another waiting branch contains prints under that
  one and does not count toward `unlanded-limit`. A seat's count line names each copy of a remote that was
  fetched over 24 hours ago, or never.
- **The texts.** The last step of a waiting seat's lines, and skill `running-the-fleet`, name these commands.
- **Optional keys** in `~/.config/fleet-canonicals/config`: `unlanded-limit` (2) and the three `*-wake-*`
  keys. `person-name` is the ACTION above.

**Older entries.** This file starts at 2026-12-01. Older entries are in one file for each month,
beside this one:

- [`CHANGELOG-2026-11.md`](CHANGELOG-2026-11.md)
- [`CHANGELOG-2026-10.md`](CHANGELOG-2026-10.md)
- [`CHANGELOG-2026-09.md`](CHANGELOG-2026-09.md)
- [`CHANGELOG-2026-08.md`](CHANGELOG-2026-08.md)
- [`CHANGELOG-2026-07.md`](CHANGELOG-2026-07.md)

If your last apply was before 2026-12-01, read the archives too, back to the month of that apply. An
entry that names another entry "below" can mean one in an archive.

**Keeping this file small.**

- When this file passes 400 KB, move the oldest whole months into their archive files.
- When only the present month and the last month are left, move the oldest whole days into their
  month's archive.
- When you move entries, change the start date and the list above.

---

## 2026-12-23 (this repository's suites run in a small environment)

The suites of this repository, which `chezmoi apply` runs too, now start in a small environment that
`tests/small_env.py` builds. A failing suite can print its environment, and your session's may hold
secrets. Most machines need nothing.

- A suite gets a named list of your variables and a new, empty `HOME`. It gets another variable only
  by an `env` line in `tests/coverage.map`. A variable set by hand (`..._TOOL=`, `..._REGEN=1`) reaches
  a suite only when you run its file directly.
- **Where uv reads a private package index**: a suite gets your uv config file and index variables,
  but not one whose address holds a user name, a password, or a part after `?` or `#`. The run names
  each one it withholds. A suite may then fail for a package that uv looks up under another index. Keep
  the login out of the address: give the index a name (`UV_INDEX=corp=<address>`), and the login in
  `UV_INDEX_CORP_USERNAME` and `UV_INDEX_CORP_PASSWORD`. An index set by `UV_INDEX_URL` has no name, so
  uv does not use those two for it and the index answers 401.
- A suite that skips for want of an asked path names the variable it needs.
- The first run after this change replays no recorded pass, so it takes longer.
- `env-copy-lint`, a check that refused a test that takes the whole environment, was added and taken
  out again before this publish. No machine has it, so nothing needs doing.

## 2026-12-23 (skills and agents: a seat says why it is idle, and a stream keeps one branch; nothing to do)

Nothing to do.

- `running-the-fleet` gains the section "Why is this seat idle?": the steps a seat takes before it goes idle, the
  reason it gives, and the director's check of it. `fleet-messaging` and `parking-and-handoff` point to it.
- A stream of work keeps one branch name across sessions. A builder commits before a park, and the handoff names the
  branch and commit. An order may name the stream's branch, and then the `builder` agent pushes it.
- The `builder`, `checker` and `critic` agents each keep scratch files in their own folder.
- The worktree, parking and fleet skills say when a removal list is due, how to follow a seat and how a hold for an
  apply is announced. Smaller fixes are in the config, context-file, scratch, Nx, shell and handing-over skills.
- The entry on the sandbox lock has a check that asks tmux whether its server is gone. If it says
  `server exited unexpectedly`, run the check again.

## 2026-12-22 (`worktree-removable` lists fewer worktrees; a sandboxed session gets no command; nothing to do)

Nothing to do. `worktree-removable` listed worktrees that still held work.

- **In use.** It keeps a worktree where a live process has its working folder or an open file, and
  one that is locked. It keeps one that contains another worktree, and one with a rebase, bisect,
  merge, cherry-pick or revert under way.
- **Sandbox.** A sandbox hides processes. There the tool prints NO REMOVAL COMMANDS and why, names
  the worktrees it could not check, and gives the command for your own terminal. An empty list there
  does not mean that there is nothing to remove. A session hands you that one command, when a list is
  due (skill `working-in-worktrees`, "Removing it").
- **Pushed only.** A branch that is on a remote and not on the default branch is kept. So is a
  branch whose two or more commits were squashed into one, and one with a merge commit that the
  default branch lacks.
- **No commit yet.** A worktree with no commit of its own is kept under "no commit yet", with its
  age. For a branch, the evidence is its reflog or `land`'s new record. A commit older than the
  worktree, or older than the branch's last reset, does not count.
- **Detached.** A detached worktree is kept when its HEAD reflog holds a commit that the default
  branch lacks. So is a worktree on a branch, when that commit is in no branch's reflog either.
- **`land`** adds each branch it lands to `landed`, beside its `passed` ledger in the repository's
  Git folder. It writes through no link and waits on no FIFO there; the land stands, and it says so.
- **Ignored files.** A worktree that holds an ignored file or folder is kept, and the line names it.
  Rebuilt ones such as `node_modules`, `.nx` and `__pycache__` don't count. An ignored folder
  with no file in it keeps nothing.
- **Hidden edits.** So is one with a file marked assume-unchanged, or a skip-worktree file that is
  there. A sparse checkout is judged as before.
- **Whitespace.** A commit that differs from the default branch only in whitespace is not landed.
- **Other cases kept.** Two worktrees on one branch, and a copied branch with no commit of its
  own. A missing or unreadable HEAD reflog, and a worktree that a process names by another path.
- **Lost with the branch.** Under a removal command, one line names the commits that only the
  branch's reflog holds, such as ones reset away. Read it before you remove.
- **Git variables.** `GIT_DIR` and its kin in your environment no longer steer the checks.
- **No answer.** A stat that does not come back, as on a dead network mount, is waited for a short
  time. Then the worktree is kept, and the line says why.
- **`land` with git variables.** Under a hook's `GIT_DIR`, a merge could move nothing and still be
  reported and recorded as landed. `land` now refuses when the branch does not hold `HEAD`.
- **The removal refusal** of `claude-worktree-hook` now asks a session for that one command.

## 2026-12-22 (`stage`, `handoff --set` and `place` refuse planted links; nothing to do)

Nothing to do, unless you link something inside the `fleet-canonicals` state folder yourself. A state
folder that is a link, or that sits under one, still works, and so does a linked handoffs directory.

These three commands now follow no symbolic link at a path they write or read below the state folder.
They follow none at a handoff's name in the handoffs tree or at the draft either. They also refuse a hard link at a pointer
or at a staged or stub handoff, and `place` refuses one at a seat's `<seat>.md`. `stage` and
`handoff --set` name the path and write nothing. `place` stops only the seat that the link belongs to,
passes over a link that is no handoff, and exits 1. A link at `<seat>.follows` stops no `stage`, which
says that it did not record what follows the park.

Before, a link that another session left there
could carry a write, or publish a file, outside the folder.

A link in the stub folder can have the name of a staged handoff that waits to be placed or
re-placed. Then none of that seat's handoffs is placed. The line names the link and the command
that moves it away. Under `--seat`, only a link named as that seat's stub handoff counts. The
NOT-PLACED line of a stopped seat says that a staged copy already committed can still be removed.

The `stage-check` now gets a private copy of the draft, under the draft's file name. A check
that reads files beside the draft no longer finds them.

`fleet-canonicals --help`, under `place`, has the rule for links.

## 2026-12-22 (a launch text no longer sets the presence mark; nothing to do)

Nothing to do. `fleet-canonicals` no longer counts two texts as typed by a person, in the presence
mark, in the 5-minute hold or in `status`:

- the first prompt that `up`, `start`, `init`, `refresh`, `adhoc` or `resume --fork` passes, known by
  a SHA-256 recorded in the state folder before the launch. At most 64 KiB of that record are read.
  A lock on the folder keeps two launches at once from losing a digest;
- the line Claude Code writes for an interrupted turn, `[Request interrupted by user]`.

So a seat newly launched or interrupted no longer refuses `follow` for 15 minutes on that
account. The text of a `resume` that wakes a session still counts. So does a launch text with one
character added, and one launched before this change under standing stops.

## 2026-12-22 (one handoff file for each seat, `fleet-stop`, and the handing-over skills; ACTION where the handoffs repository gates its commits, where private skill text names `Supersedes` or a dated handoff name, and where a director's `standing-stops.md` holds what `fleet-stop` now holds)

`place` now writes a seat's handoff to `<handoffs>/<seat>.md`, replacing the one before, and commits it. Git history is the
chain, so no handoff names the one it replaces. The pointer file keeps its `set-at` stamp and names that path.

- `stage` no longer asks for a `Supersedes` line, and `place` no longer reports `BROKEN-CHAIN`; `place --accept-broken-chain` is
  removed. A later handoff of a seat whose earlier one was refused stays in staging (`NOT-PLACED`), so an older park doesn't
  replace a newer one in that run. `status` marks an unplaced handoff `SUPERSEDED` when a later one of the same seat is staged too.
  Every other check of `stage` stays, and `place --seat` still places one seat's handoffs.
- Handoffs placed earlier keep their dated names, and a pointer that names one still resolves. Nothing is renamed or deleted.
- The freshness gate (`up`, `down`, `refresh`, `follow`) dates `<seat>.md` by the staged name in its placement commit, else
  by a staged copy with the same content, else by its latest commit, never by the commit that first added the file.
  A newer handoff placed as `<seat>.md` refuses a pointer at an older one. With `place-commit` off, `place` no longer
  places an older staged handoff over a newer one. One case is left: an older handoff can replace a newer one after a
  commit made by hand with `place-commit` off, once it is turned on. Git keeps both.
- `place` and the follows record never write through a link: `place` leaves such a `<seat>.md` or pointer as it is and says
  so, and `status` reads no follows record that is a link or a special file.
- With `place-commit` on, `place` leaves a `<seat>.md` that Git does not track as it is, and says so. With it off, `place`
  replaces the file, uncommitted text included.
- `stage` records a park's "What follows this park" line in `$FLEET_STATE/<seat>.follows`. `fleet-canonicals status` adds
  `[follows: back at 06:00]`, `[follows: on Jeremy]` or `[follows: on <event>]` to a stopped seat. A refresh shows nothing.
- **ACTION, where the handoffs repository gates its commits:** the gate now sees a changed file where it saw a new one. A check that
  refuses a handoff for a `Supersedes` line, or only reads files that were added, needs the new shape. A dry run of `place`
  commits nothing, so it can't show what the gate refuses. To see that before the first real run, stage a handoff. Then run a
  real `place` in copies of the repository and of `$FLEET_STATE`, with `place-commit` on:

  ```sh
  copy=$(mktemp -d) && copy=$(CDPATH= cd -- "$copy" >/dev/null && pwd -P) &&
    unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY &&
    src="<handoffs repository>" &&
    folder="<handoffs folder in it>" &&
    src=$(CDPATH= cd -- "$src" >/dev/null && pwd -P) &&
    state=${FLEET_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/fleet-canonicals} &&
    state=$(CDPATH= cd -- "$state" >/dev/null && pwd -P) &&
    common=$(git -C "$src" rev-parse --path-format=absolute --git-common-dir) &&
    common=$(CDPATH= cd -- "$common" >/dev/null && pwd -P) &&
    own=$(git -C "$src" rev-parse --absolute-git-dir) &&
    mkdir "$copy/repo" "$copy/state" &&
    cp -a "$src/." "$copy/repo" &&
    cp -a "$state/." "$copy/state" &&
    rm -rf "$copy/repo/.git" &&
    mkdir "$copy/repo/.git" &&
    cp -a "$common/." "$copy/repo/.git" &&
    links=$(find "$copy/state" "$copy/repo/.git" -path "$copy/repo/.git/hooks" -prune -o -type l -print) &&
    { [ -z "$links" ] || { printf 'stopped: a write could follow a link:\n%s\n' "$links" >&2; false; }; } &&
    { case "$(git config --file "$copy/repo/.git/config" --get extensions.refStorage)" in *:*) false ;; esac ||
      { echo 'stopped: the repository keeps its refs in another folder' >&2; false; }; } &&
    cp "$own/HEAD" "$own/index" "$copy/repo/.git/" &&
    rm -rf "$copy/repo/.git/worktrees" "$copy/repo/.git/config.worktree" &&
    { [ ! -f "$own/config.worktree" ] || cp "$own/config.worktree" "$copy/repo/.git/"; } &&
    git config --file "$copy/repo/.git/config" core.bare false &&
    { git config --file "$copy/repo/.git/config" --unset core.worktree || [ $? = 5 ]; } &&
    { [ ! -f "$copy/repo/.git/config.worktree" ] ||
      git config --file "$copy/repo/.git/config.worktree" --unset core.worktree || [ $? = 5 ]; } &&
    dest=$(CDPATH= cd -- "$copy/repo/$folder" >/dev/null && pwd -P) &&
    { case "$dest/" in "$copy/repo/"*) true ;; *) false ;; esac &&
      [ "$(git -C "$dest" rev-parse --absolute-git-dir)" = "$copy/repo/.git" ] &&
      [ "$(git -C "$dest" rev-parse --show-toplevel)" = "$copy/repo" ] ||
      { printf 'stopped: the handoffs folder leads out of the copy: %s\n' "$dest" >&2; false; }; } &&
    FLEET_STATE="$copy/state" FLEET_HANDOFFS_DIR="$dest" FLEET_HANDOFFS_SEARCH="$copy/repo" \
      FLEET_PLACE_COMMIT=true fleet-canonicals place
  ```

  Fill in the repository as a full path with no `~`, and the handoffs folder as a path inside it, such as
  `docs/handoffs`. The block follows a link to the repository or to `$FLEET_STATE`. It stops before `place`
  where a link in the copied state, in the copy's `.git` outside `hooks`, or in the handoffs folder's path
  could lead a write out of the copy. It also stops where `extensions.refStorage` names another folder for the
  refs. A linked `hooks` folder is allowed. The repository's hooks run on the commit, and the block doesn't confine what they write. A
  pointer in the copied state still names the real staging folder. `place` leaves that pointer and the
  staged copy as they are, and writes nothing through it.

- **ACTION, where private skill text tells a seat to write a `Supersedes` line or a dated handoff name:** take it out.

A new tool, `fleet-stop`, deploys to `~/.local/bin`. It keeps the record of the holds, and of the stops a tool can obey (`start`,
`end`, `hold`, `list`, `check`), in each seat's own `stops.jsonl` under the request queue's folder, and reads the queue's
`PAUSED` file as a stop on everything without touching it. A seat's start text lists the stops and holds that are on.
Under a stop on everything, or while the record of stops can't be read, the request runner serves `down` and refuses every
other verb. `down` only ends work, so its result says which of the two it passed. Its handoff check stays, and a `PAUSED`
file still refuses it.
The CI trigger doesn't check the record yet. `fleet-stop` reads and appends only a regular file with one link, of at most 16 MiB, and follows no link.
A stop started with `--asked-by <seat>` may be ended by that seat too.
`start` and `hold` print the seats that run, for whoever starts the stop to send its message to.

Each stop is now written in one place only, and both places hold above any order. `fleet-stop` holds a stop that a tool can
obey: on everything, one repository or one tool. `standing-stops.md` holds the precautions, and a stop that no tool can
check, such as a stop on one seat. **ACTION, on a machine with a director:** take out of that file what `fleet-stop` holds; a
line that has to mention such a stop names it and no more. The fleet tools' help, the start text, skill `running-the-fleet` and
`fleet-sessions.md` say so.

Skills `fleet-messaging` and `parking-and-handoff` carry the accepted text on handing work over:

- `fleet-messaging` gains "Giving a seat an order" and "Messages between seats", with four new pages in its `references/`.
  "If the seat isn't running, send your message to the director" is gone.
- `parking-and-handoff`: a park decides what becomes of what it leaves running, and doesn't ask first. It stops leftovers.
  Before a refresh or a stop, it waits for its subagents or stops them. The handoff is written in `$TMPDIR` and
  staged; a start reads the order, then the messages left, then the handoff.
- The hub arms `fleet-wait` first and reads `fleet-canonicals status` after it: a park staged between two waits wakes
  neither. Skill `running-the-fleet` says so too, in `fleet-messaging`'s `hub-side.md` words.

A stop that is on never reads as clear, and a few more faults are fixed:

- `fleet-stop`: an id that two folders hold is disputed. Each record of it is judged alone, and a stop that any of them records
  stays on. A line that can't be read is named: `check` then never exits 0, and the runner and `resume-at` treat the record as
  unread. The output names the file and the line. The seat whose folder holds it mends it, or the person the fleet works for,
  by hand, where that seat isn't running. A new record starts on its own line after a torn one.
- When the director role moves to another seat, end each stop on everything first, or have the new director record it again
  after. One that no longer counts is named by `list` and `check`, with who recorded it and why.
- `fleet-stop check` exits 2 where `FLEET_REQUESTS` names a folder that isn't there, and after any unexpected error. On a
  machine with no record it exits 0 and says so. The runner refuses where there is a record and `fleet-stop` isn't installed.
- The director that `fleet-stop` knows is the seat the fleet record gives the role `director`, so a director with another name
  than the default is read from the record. No variable names it. `start --covers repo:<name>` warns for a name the
  record doesn't know.
- An ad hoc session is shown the stops too.
- `resume-at` starts no seat while a stop on everything is on, or while the record of stops can't be read. It says which in its
  log, and by the alert hook (`~/.config/dotfiles/alert`) where the machine has one. `status` names the seats until they run.
  Nothing starts them when the stop ends. While the fleet record can't be read, or the machine's name can't be told,
  `status` keeps every name and says so. `resume-at` then says that it can't read which seats wait, and adds no name for
  `status`.
- A line of the record of stops with no `by`, or no `kind` that this version of `fleet-stop` knows, is one that can't be
  read. So are any link under a seat's folder name, and a request folder that can be listed but not entered.
  The person the fleet works for mends both by hand. A hold whose `until` is `true` or `false` can't be
  read either.
- A stop on a repository or a tool covers its name in any capitals.
- The text of a `PAUSED` file shows as text, and `fleet-stop list --json` works while the queue is paused.
- `place` recognizes a placed handoff with any name it accepts, so it no longer blocks the seat's newer ones.
- `claude-usage-report` counts a commit of `<handoffs>/<seat>.md` as that seat's park.
- A seat that is declared on two machines shares one `<seat>.md`, and its newest commit wins.
- Three rules are settled, each in the skill named:
  1. One check and one read (`handing-over-work`): the `checker` checks big work, and the hub reads only its proof.
  2. Background session (`parking-and-handoff`, `fleet-messaging`): one started with `claude --bg`. Each turn ends on a
     statement, except one that answers the human's own prompt.
  3. Nightly tier (`handing-over-work`): a check too slow to run before landing waits for the nightly run. Where there is
     none, it runs before landing.
- `fleet-canonicals leave <seat> (--message TEXT | --message-file PATH)` leaves a message, at most 40 lines, for a seat
  that isn't running. Its next `up`, `refresh` or `resume` shows it once, under "Messages left for you". It refuses a seat
  the fleet record doesn't declare for this machine, and warns about one that runs. Records are in each sender's
  `left.jsonl` under the request queue's folder.

## 2026-12-22 (`wt-bootstrap` asks for a private registry's token; ACTION for a layer with such a registry)

**ACTION, for a private layer whose machines give a package registry's token only to a command run
with a named mise environment:** ship `dot_dotlocal/wt-bootstrap/registry-env`, one line per registry,
`<mise environment> <registry host> <token variable>`. Without it, `wt-bootstrap` runs a plain
install, which fails with E401 in a new worktree once the token is no longer in every program's
environment. `docs/reference/private-layer.md` has the form and what is not detected. Keep
`config.<name>.toml` in mise's global configuration directory.

With the file, the install whose lockfile names the host runs through mise's shim with that
environment. It stops, with nothing installed, when the shim is missing or the variable gets no value.
Everything that install starts inherits the token, a dependency's install scripts included. Without
the file, nothing changes.

## 2026-12-22 (sandbox-grants check skips the folders a domain lists; ACTION where a domain has a private one)

- **ACTION, before the apply, where a machine holds a folder that sessions may not look into.** The private
  layer adds it to `dot_dotlocal/sandbox-grants/skip`. That deploys to `~/.dotlocal/sandbox-grants/skip`.
  It takes one absolute or `~/` path a line, with no pattern. The format is in
  [`docs/reference/private-layer.md`](docs/reference/private-layer.md#folders-sandbox-grants-check-does-not-open-dotlocalsandbox-grantsskip).
  - A line is refused when it holds a `#`, ends in a `}` or has a `.` or `..` part. A comment goes on its own
    line: a trailing comment stops the check with exit 2.
  - Deploy that file with the private layer's apply first.
  - Do not run `sandbox-grants check` or `overlay-doctor` on that machine until both are applied.
  - A domain with no such folder does nothing.
- `check` walks the folders that write grants cover. It now opens, lists and stats nothing in a listed
  folder, also when a link or another grant leads there, and prints a `NOT CHECKED` line for it on every run.
- A line that is not one path, or a list that cannot be read, is exit 2 before anything is walked. A link
  that leads nowhere, at any part of the list's path, counts as unreadable.
- A listed folder that does not exist says so on its line. A managed settings file that lies in or links into a
  listed folder is exit 2.
- `overlay-doctor`'s Tier G line counts the folders not checked.

Deployed files: `private_dot_local/bin/executable_sandbox-grants`,
`dot_claude/skills/sandbox-grants/SKILL.md`, `dot_claude/tooling-reference.md`.

## 2026-12-22 (sandbox-grants check: grants that reach another repository's git hooks, and each seat's launch settings; read each new line before you act)

No private-layer change. `check` can now report lines on a machine that was clean before, and exit 1 or 2.
Adding a deny, or removing or narrowing a grant, needs the person's yes.

- **A write entry that reaches another repository's `.git/hooks`, `.git/config`,
  `.git/config.worktree` (with `extensions.worktreeConfig` on) or `core.hooksPath` folder is `EXPOSED`**,
  unless a deny covers it. A plain `check` prints one line for each such grant, with
  the count of repositories it exposes and, if short, one of them. `check --all` prints one line for each
  grant and repository, with the deny that would close it. The exit status is the same both ways.
  The tool changes no setting. Search limits are in `docs/reference/sandbox-grants.md`.
- **A missing `.git/commondir` that a session may create is one `OPEN` line in all**, with the count of
  repositories. Such a write can point Git at another folder's hooks and config, and that route is not closed
  yet. `check --all` lists the repositories. The `OPEN` line changes no exit status, and no summary beside it
  calls the result clean, in `check` or in `overlay-doctor`. Don't deny a `.git/commondir` that does not
  exist: the sandbox's placeholder there breaks Git.
- **What `check` says about hooks, config and `commondir` is a list of what it found**, and no proof that there
  is nothing else. A `GIT PART` line says so on every run that gives a result. Known gaps are listed in
  `docs/reference/sandbox-grants.md`.
- **A `commondir` that exists is `EXPOSED`**, a linked worktree's record included. One that names its own Git
  directory clears with a deny. Any other one stays whatever is denied: run no Git command in that checkout, and
  have a person look at the file. A record that names its repository, as Git writes it, is no finding.
- **A grant that names only `commondir` files is `EXPOSED`** unless a deny covers them. Remove the grant.
- **The `OPEN` line counts the sessions' own repositories that the check finds.** It misses some, as the list of
  known gaps says. Nobody has shown that a session can create the file in its own.
- **Every folder or file named `.git` counts as a repository**, and nothing found ends the search below it. A
  `.git` entry, config or folder that `check` cannot read is `EXPOSED`, and so is a search it had to cut off.
  The line says what clears it. Another user's folder that yours cannot enter is a `NOT LISTED` line: no finding,
  exit status unchanged, and no clean summary.
- **A shared `core.hooksPath` folder stays a target** where `config.worktree` names another for the main
  checkout, since linked worktrees still use the shared one.
- Not covered: a session that renames a whole `.git` folder and puts another in its place. That route is not
  measured.
- **Each seat's composed launch settings are checked**, for a seat with `canonicalLaunchSettings`,
  under the same rules as the settings files. A seat that cannot be composed is a line, exit 2. A seat
  with no `canonicalLaunchSettings` is not checked there: one note line names each, with no change of
  exit status.
- A seat whose launch settings set `sandbox.allowUnsandboxedCommands` to `false` now gets `INERT` lines
  for the repository files it reads.
- A launch folder's repository file is now read even when no grant row is kept out of sessions.

Deployed files: `private_dot_local/bin/executable_sandbox-grants`,
`dot_claude/skills/sandbox-grants/SKILL.md`, `dot_claude/tooling-reference.md`.

## 2026-12-22 (a session launch skips a project with no url, and `fleet-repo clone` makes a worktree whose branch is not on the remote; nothing to do)

No private-layer change.

- `fleet-repo update` takes `--skip-no-url`. An entry with no `url` is then one line and exit 0. The
  launch's checkout step passes it, so a launch no longer warns for such a project. Without the
  option the entry is still an error (exit 2).
- `fleet-repo clone`, in both layouts, cuts a declared worktree's branch from the remote's default
  branch when the remote does not have it. It says so in one line and pushes nothing. Before, it
  refused, and a `single_branch` clone was left with a fetch refspec that failed every fetch. A
  re-run removes such a refspec.
- The new branch's upstream is its own name, so a plain `git pull` in it stops. Run `clone` again
  after the first push. Until then `update` says the branch is "not pushed yet" and exits 0, so a
  launch does not warn. `clone` marks the branch in the repository's git config
  (`branch.<name>.fleetrepounpushed`). `clone` removes the mark once it sees the branch on the
  remote, and `update` once the upstream is there.
- `check` on a bare container says "not pushed yet" too, from the mark alone because it is offline.
  It still reports refspec drift where the container fetches a set.
- `update` now says that a branch is "gone from the remote" (exit 1). Its configured upstream is
  its own name, the remote lacks it, and it is not unpushed. Before, `update` said it had no upstream
  and that `clone` repairs it.
- On a bare container, `clone` still warns and exits 1 for a declared branch with a local branch
  that is gone from the remote. It no longer calls a declared branch "no longer declared" or says to delete it.
- A branch is cut only when `ls-remote` answers without it. An unreachable remote, a failed fetch or
  a remote HEAD that names no branch creates nothing and says why.
- Deployed files changed: `private_dot_local/bin/executable_fleet-repo`,
  `private_dot_local/bin/executable_fleet-canonicals`, `dot_claude/tooling-reference.md`.

## 2026-12-22 (the suite runs claim their cores with `fleet-slot share`; nothing to do)

Nothing to do. `check`, the commit hook, `run` and `land` hold a `fleet-slot share` claim where the
tool is on `PATH`, and say so in one line where they cannot. With `share-mode = enforce` in the fleet
configuration they queue behind other claims and a held timing slot. After the tool's limit of an
hour they stop without running a suite.

One hook changes too: the one `install-test-gate` writes, where `tests/apply-suites.py` says its check
claims its cores. In enforce mode it takes that claim before it sets any unstaged edit aside, in place
of its own slot wait. A `tests/commit-gate` there runs inside that claim too.

## 2026-12-22 (a repository's own commit gate, and `suite-map`; ACTION only to use `tests/commit-gate`)

`suite-map` is new (`~/.local/bin/suite-map`, with its parser at
`~/.local/libexec/dotfiles/suites.cjs`). It reads a repository's `tests/coverage.map`: `check [ROOT]`,
and `suites-for [--root ROOT] PATH...`. It needs Node, and no Nx.

The commit hook `install-test-gate` writes now runs a repository's `tests/commit-gate` when that is an
executable file, and otherwise what it ran before. Nothing changes for a repository without one. One
that cannot run is said in one line, or refuses the commit where there is nothing else to run. The
gate reads the commit's paths through `TEST_GATE_INDEX_FILE`
(`docs/reference/private-layer.md` has the form).

**An installed hook gets this only when it is written again.** The base's own hook is rewritten by
the next `chezmoi apply`. A private layer's `run_onchange_install-test-gate.sh.tmpl` runs again only
when its own text changes.

**ACTION, only for a private layer that adds `tests/commit-gate`:** apply the base first. Then change
a line of that trigger, a comment will do, and run `chezmoi-overlay apply`. Until then its hook runs
every suite, as before.

## 2026-12-22 (`fleet-canonicals` leaves a session in doubt alone, and `down`, `refresh` and `resume` fail; nothing to do)

Nothing to do. A process id is reused once its process has ended, so `fleet-canonicals` now asks
whose process it is before it signals one. Where `/proc` holds the start time a pid record names, the
two are compared. Elsewhere (macOS, or a record with none), a process that started more than 5 s
after the session did is taken not to be it.

- **A session in doubt** is one the sessions list shows while only that estimate disowns its process.
  Nothing is signaled, its row and temp root stay, and one line names `ps -p <pid>` and `claude rm <id>`.
  `down` exits 1 (it still stops the other rows), and `refresh` and `resume` change nothing and fail.
  A queued request for it therefore reads as failed.
- **A leftover record** whose pid another process now holds, with no listed row, no longer holds the
  name: `down` exits 0, and `up` and `refresh` start the seat.
- **`down` exits 1** when a session may still run. It exits 0, and says so, when the session stopped
  and only `claude rm` failed.

## 2026-12-22 (a stale Nx project graph: delete three files, do not reset, `working-with-nx`; ACTION)

ACTION, for a repository whose own script or CI entrypoint runs `nx reset --onlyWorkspaceData`:
replace that command with the step below. The reset also deletes the shared task cache's index, so
every checkout of the repository loses its cache hits (measured under Nx 24.0.6).

```sh
npx nx daemon --stop   # where a daemon runs
graph_dir="${NX_WORKSPACE_DATA_DIRECTORY:-.nx/workspace-data}"
rm -f "$graph_dir/project-graph.json" "$graph_dir/file-map.json" "$graph_dir/source-maps.json"
```

Run it from the workspace root. The skill `working-with-nx` gave the reset before this change.

## 2026-12-22 (`claude-usage-report --phases`, and a Sittings section in the weekly readout; nothing to do)

Nothing to do. `claude-usage-report --phases` splits each session into start, resume, work and park, and
prints the figures in total and by seat, with `--against FROM TO` for a second window. Seats are the names
`fleet-decl --canonicals` prints, else every named session. `fleet-readout week` gains an eighth section,
`Sittings`, against the 7 days before its window. The section for registers in the new form is now the
ninth. Weekly readout data saved before this change has no `sittings` section, so `lint` refuses it.

## 2026-12-22 (an edit made during a commit is kept, `git-staged-run`)

- **A conflict undoes less.** When a file changes while a commit's checks run and conflicts with your
  unstaged edits, only that file is undone, not every file that changed. The message names it, says
  to tell the other session if one made the edit, and prints the commands that show the copy, put the
  change back and delete the ref.
- **A copy is kept in the repository.** Before anything changes, the unstaged edits are committed
  under `refs/git-staged-run/`, in place of patch files under `$TMPDIR`. A clean run removes the ref.
  A conflict or a killed run leaves it, and nothing removes it later:
  `git for-each-ref refs/git-staged-run`. The copy can hold text nobody reviewed. A plain push does
  not send it; `git push --mirror` does.
- If the copy can't be written, the commit is refused and nothing is changed.
- **A `wt` marker no longer refuses a commit.** A change to `worktrunk.state.*` keys in `.git/config` while the
  checks run is left alone, as one to `branch.*` keys was. Any other key still refuses the commit, and so does a
  multi-line value whose later line only looks like one of those keys.

## 2026-12-22 (the sandbox lock and its way back, `sandbox-lock`; ACTION)

ACTION, for a domain whose fragment declares `sandbox.filesystem.denyRead` or `permissions.deny`: list
only the domain's own entries. The merge now joins the fragment's `denyRead` to the base's list, base
first, each entry once. A fragment that fails, or declares no `denyRead`, gets the base's entries
followed by the live file's, so no path it had hidden opens. The base's `permissions.deny` gains three
`Edit` rules, on `~/.claude/settings.json` and `~/.local/state/sandbox-lock`, after the cache folders'. A domain suite that compares a whole array must expect the base's entries first. See
`docs/reference/private-layer.md`.

ACTION, for a machine that needs a path inside one of the four places: declare the exception before the
apply that brings the lock. Without it a sandboxed command can't reach the path. Signing comes first: an
agent socket in the runtime folder, such as `ssh-agent.socket` where the base points `SSH_AUTH_SOCK`,
is hidden, and then no session can sign a commit or push. The base also reads
`claude-usage` there (the context figures). The seam is `sandbox.filesystem.allowRead`: in the private
layer's fragment, as `declared.sandbox.filesystem.allowRead`. Where the machine's managed settings set
`sandbox.filesystem.allowManagedReadPathsOnly`, only their own `allowRead` counts, so put it there.

- **The lock.** `~/.claude/settings.json` gains `sandbox.filesystem.denyRead` entries. They hide four
  places from every sandboxed command: the user's runtime folder (the numeric user id comes from the machine), the X11
  socket folder, the ssh-agent socket folder and the system bus folder. Paths the managed settings
  re-open stay readable. The places are data, one per line in `.chezmoitemplates/sandbox-lock.linux`.
  The `.darwin` twin is empty, so macOS hides none. A tool that reaches one of these places from a
  sandboxed command fails. A tool that needs the user's service manager asks `machine-log`, the base's
  read-only tool for the journal and unit state.
- **A broken deny value keeps the live denies.** A fragment's `sandbox.filesystem.denyRead`,
  `sandbox.filesystem.denyWrite` or `permissions.deny` counts only as a list of text entries. No
  entry may be blank, `null` or `<no value>`. `sandbox` and `sandbox.filesystem` never count as `null`. Any other
  value is dropped, one line on stderr names the key and what to do, and the live denies stand. An empty
  list `[]` still removes a list's denies.
- **A live settings file that is not valid JSON** is still merged as empty. One line on stderr now says
  that its denies can't be read and are not carried over.
- **The way back, `sandbox-lock`.** Run it in your own terminal. `sandbox-lock off` writes
  `~/.local/state/sandbox-lock/state`, removes the entries from the live settings, and appends a dated
  line to the log beside it. `sandbox-lock on` puts the entries back first, then deletes the state file
  and appends a line. So a run that stops half way leaves the settings no more open than the state file
  says, and running it again finishes. `status` says which it is. An apply after `off` leaves
  the lock out, and only `on` brings it back. A missing, empty, unreadable or malformed state file means
  the lock is in, and so does a symlink or a hard-linked one. A session cannot run it: it refuses
  under `CLAUDECODE`, when process 1 is `bwrap`, and on Linux when `/proc/1/comm` cannot be read. No
  sandbox grant covers its folder or the settings file, and the base denies the file tools both.
  Where your own terminal gets that last refusal, the machine hides process 1 (a `/proc` mounted with
  `hidepid`): make /proc/1/comm readable, then run it again. A run whose log write failed is finished
  the same way, and the second run adds the missing line. Each new state file and settings file is
  written beside the old one, read back and then renamed. A write that is cut short, on a full disk for
  one, leaves both files as they were. The run then exits 1 and says so.
- **Running sessions.** Whether a running session takes up this change is not verified, so treat
  running sessions as affected. That holds for the apply, `off` and `on`.
- **`in` means checked.** `sandbox-lock status --porcelain` answers `in` only when the settings hold
  every entry and nothing cancels them. It answers `partial <n>/<total>` when they lack one. It answers
  `none` when the machine's list names no place (macOS), and `unchecked` when it cannot read a file. It
  answers `cancelled <cause>` when `sandbox.enabled` is false, `sandbox.filesystem.disabled` is true, or
  an `allowRead` path is one of the places or a folder above one. It answers the same when neither the
  live nor the managed settings set `sandbox.enabled`, because Claude Code's default is off. It reads
  those two, not a project's or a launch's own settings. One of those may turn the sandbox on. An
  `allowRead` path inside a place, as the exceptions above, stays `in`.
  The apply's message says `IN` only on `in`; on a machine with no `jq` it says `NOT CONFIRMED`.
- **The state folder.** The apply makes `~/.local/state/sandbox-lock`
  (`run_after_create-sandbox-deny-dirs.sh.tmpl`), because a sandbox can leave an empty file where a
  denied path is missing. The tool also replaces such a file itself.
- `fleet-canonicals status` prints `sandbox lock: OUT since <date>` and the command `sandbox-lock on`
  while the lock is out, and exits 1. It does the same, as `NOT WHOLE`, `NOT IN EFFECT` or
  `NOT CHECKED`, when the settings lack an entry, cancel one, or cannot be checked. A tool that gives no
  answer is `NOT CHECKED` on a machine whose deployed list names a place. It stops no launch, refresh or
  queue run.
- `TMUX_TMPDIR` is set to the runtime folder (the `session_env` list in `.chezmoidata.yaml`), so tmux's socket sits inside a hidden
  place.
- **ACTION: end the old tmux server.** A server started before the apply keeps its old socket in
  `/tmp`, which the lock does not hide, so a session can still command it. `tmux kill-server` in a new
  shell is not enough: the new shell looks in the new folder, finds no server there and leaves the old
  one running. Ending the server ends every session in it, so save the work in each first. Then, in a
  terminal outside tmux, end it by its old socket and check that it is gone:

  ```sh
  tmux -S /tmp/tmux-$(id -u)/default kill-server
  tmux -S /tmp/tmux-$(id -u)/default ls
  ```

  The second command must fail with one of two answers, and both are good. `no server running on` and
  that socket: the server is gone. `error connecting to` and that socket, with
  `(No such file or directory)`: there is no socket there. A server started with `-L` or
  `-S` has another socket: `ls /tmp/tmux-$(id -u)/` lists the `-L` ones.
- The hints that named `systemctl --user` (`fleet-canonicals`, `fleet-canonicals-queue`, `ntfy-inbox`)
  and skill `fault-isolation` now name `machine-log state <unit>`. They add that a session without
  `machine-log` asks a seat that holds it, through the coordinator.
- A new script, `run_onchange_after_announce-sandbox-lock.sh.tmpl`, prints, after the apply that first deploys or changes the lock's
  list, that the lock is in (or that it is not confirmed) and the command `sandbox-lock off`.

---

## 2026-12-22 (older changelog entries move to monthly archive files; read them if your last apply was before 2026-12-01)

- **What moved.** The entries of July to November 2026 are now in `CHANGELOG-2026-07.md` to
  `CHANGELOG-2026-11.md`, beside this file. Their text is unchanged. This file starts at 2026-12-01.
- **If your last apply was before 2026-12-01**, read the archives back to the month of that apply.
  The section "Catching up from 2026-11-06 in one pass" is in `CHANGELOG-2026-11.md`.
- **Nothing else to do.** The archives do not deploy.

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
