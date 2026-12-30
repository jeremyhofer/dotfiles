# Tooling — public layer

A page to look tools up in. No session loads it: nothing imports it, and a skill or a repository's own
file names the tool a task needs. Shipped by the dotfiles base, so true on any machine with it, a
managed machine with no private overlay included; it never names a private tool. One line per tool:
what it is for. **Before using one, read its `--help`**, or its entry in
`~/.claude/tooling-reference.md` (flags, exit codes, state files, caveats).

**Binary names that differ from the project name.** `command -v <project-name>` is not the test.

| worktrunk → `wt` | ripgrep → `rg` | neovim → `nvim` | fd-find → `fd` |
| --- | --- | --- | --- |

**Installed by this repo.**

- Docs and repos: `adr-lint` (decision records against their declared shape) · `doc-lint` (markdown
  references a cold reader cannot resolve) · `comment-lint` (source comments and Python docstrings
  needing outside context) · `prose-lint` (a repo's mechanical voice rules) · `us-spelling-lint` (commit gate on new
  British spellings) · `writing-lint` (Vale with the writing standard's rules, report only; `--staged` for a commit gate) · `context-lint` (`AGENTS.md`/`CLAUDE.md` against the standard) ·
  `portability-lint` (GNU-only shell spellings) · `lint-tasknames` (task names against skill
  `naming-build-tasks`) · `register` (read a work register; skill `register-standard`) ·
  `register-lint` (a register against its README's contract).
- Git: `land` (the landing gate: `land check`, then `land` moves the integration branch; `land.recheck`
  names what it runs first where the pass was made on another commit) ·
  `worktree-removable` (list the linked worktrees that may be removed, read-only; it prints no removal command, since every form of removal can start a filter that the repository names) ·
  `git-branch-gone` (delete a merged, or superseded via `--into`, branch from every remote) ·
  `git-secret-scan` (gitleaks on staged changes) · `git-conflict-markers` (refuses a commit or push
  adding a leftover conflict marker) · `git-large-files` (refuses a staged file over the repo's size
  limit, or a new empty file that a sandbox left) · `typo-lint` (refuses a common misspelling on an added line) · `git-toolchain-floor` (refuses an
  added Python or Node declaration below the fleet floor) · `python39-lint` (refuses what Python 3.9
  cannot load in a tool: `match`, a bare `X | Y` annotation, an unguarded top-level import of a newer module such as `tomllib`) · `git-lockfile-lint`
  (refuses a commit staging an npm lockfile that lockfile-lint rejects; refuses where it is not
  installed) · `commit-msg-lint` (a commit message against commitlint's config-conventional rules,
  in Python, where a repository has no commitlint of its own) · `leak-guard` (refuses a domain's
  private vocabulary outside its allowed repos) · `run-repo-gates` (a repo's tracked
  `.githooks/<event>`) ·
  `git-staged-run` (run a command against what is staged) · `hook-doctor` (is leak-guard live per
  worktree) · `hook-launcher` (runs a Python tool from a git hook, and looks up no program on PATH to start it) ·
  `git-ai-coauthor` (adds the Claude co-author trailer) · `git-snapshot` (capture uncommitted work
  before a destructive command) · `git-merge-diff` (the diff a merge would introduce) ·
  `git-clone-worktree` (old name for `fleet-repo clone`).
- Worktrees and repos: `fleet-repo` (make a repo on disk match its manifest entry) · `fleet-decl`
  (read one declaration from the manifest; exit 2 = unreadable) · `mise-fleet-trust` (trust the
  mise configurations the manifest opts in; writes mise's miserc) · `wt-bootstrap` (a fresh
  worktree's frozen install; asks for a private registry's token where a domain says so) · `wt-fetch-base` (a new worktree starts from a fetched base) ·
  `wt-config-gen` (worktrunk's user config) · `worktrees-subvolume` (a clone's `.claude/worktrees` as
  a btrfs subvolume, so snapshots skip worktrees) · `worktree-cap` (refuses a new worktree once a limit
  in `~/.dotlocal/worktree-cap` is reached).
- The fleet. `fleet-canonicals`: the long-running named sessions (status, up/down, refresh,
  handoffs, the request queue, `leave` for a seat that isn't running, the presence mark: `presence set|clear|show`, `--human-ok`; every first
  prompt shows the director's standing stops file); skills
  `canonical-takeover` and `running-the-fleet`; `idle` records why a seat is idle, and
  `land waits` what a branch waits for. `fleet-canonicals-queue`: behind
  `fleet-canonicals request`. `fleet-stop`: the record of stops and holds on repositories, tools or
  everything (`start`, `end`, `hold`, `list`, `check`). `asks`: the questions seats put to the person they work for, and the
  answers (`add`, `list`, `answer`, `show`; `replace` closes a question that a better one replaces). `fleet-slot`: the timing slot, held only for timing
  measurements. `fleet-wait`: a coordinating session's heartbeat, at most 55m; the director's also names a seat that is
  idle with no reason or blocked. `machine-snapshot`:
  what is loading the machine.
- `fleet-readout`: the fixed format of the week, usage, fleet and closure readouts. It fills the
  mechanical values and leaves the judged ones as `[judge: ...]` slots; `lint` checks a finished
  readout, and `trend` charts usage by day, week or month. `unlanded` lists the pushed branches that wait to
  land, by seat, without those already integrated, and with a branch another one contains under that one.
- `repo-read`: asks git a fixed question about a checkout and runs no program that its config names
- `disk-audit`: read-only, where the disk is going, down to the size of each home directory
  (`report`, `record`, `history`). `scratch-expiring`: scratch-area files about to age out, by
  folder.
- `machine-log`: read-only, the systemd journal by unit, kernel, Wi-Fi or crashes over a fixed
  window, a unit's state, the next timers. It prints no environment or command-line field, and drops
  lines of known command-line shapes.
- `sandbox-route-scan`: read-only, symlinks in sandbox-writable folders and git config keys that
  name a command (`--since DATE`; exit 1 on a finding).
- `local-context-sync`: writes the private layer's `CLAUDE.local.md` texts into ignored clone roots
  (`--check`). The older tool keeps one hash per path in `record.json`. Of the hashes it wrote
  between two runs, only the last is kept. So the release line of an entry flagged as written to by it
  says HEAD may hold a lost text, to compare with the history of the private layer's text, and what stays; of any
  other entry, that HEAD may hold some or all of the tool's text. It gives no step on the file.
- `apply-status`: the dotfiles apply ledger (`wait --since T`; `applied DIR`, the full id last applied). `launchagent-status`: on macOS, agents
  not loaded or stale (`reload`). `chezmoi-overlay`: runs the private chezmoi instance.
- Claude Code: `claude-usage-report` (where tokens went; `--sessions` per session, `--phases` per sitting's phases) ·
  `claude-usage-override` (one temporary override of usage throttles) · `context-footprint` (bytes
  of always-on context against a budget) · `memory-doctor` (auto-memory store health) ·
  `claude-context-probe` (what Claude Code loads) · `sandbox-grants` (the base tools' sandbox
  grants; `check`: does this machine carry them) · `sandbox-lock` (the user's own terminal only: `off` takes the places the sandbox hides out of the settings, `on` puts them back, `status`; a session cannot run it) · `claude-project-settings` (writes declared repo
  and directory settings) · `claude-trust-check` (unaccepted workspace-trust prompts) ·
  `claude-mask-sweep` (stale sandbox placeholder files) · `pre-commit-sandbox-sync` (in a session,
  copy the installed `pre-commit` hooks into the session's own hook folder) · `pre-commit-rebuild` (from
  a terminal, install those hooks again from empty caches; `--undo`) · `install-claude-plugins` ·
  `claude-dispatch-hook` (refuses a dispatch naming no model, or Fable without its opt-in, or with `--order` no "Done when", or a `critic` with no "Options:" or "Reaches:") ·
  `claude-message-stamp-hook` (refuses a message when the first time on its first line is 1 to 60 minutes ahead of the clock) ·
  `claude-writing-hook` (shows a session the writing report on a markdown file it wrote) ·
  `claude-worklog-hook` (dispatch and work-note log) · `claude-worktree-hook` (worktree command
  guard) · `claude-mise-path-hook` (mise's shims first in a session) · `mise-fixture-guard` (refuses a session's mise run in a test fixture that would write the real state) · `claude-scratch-hook` (scratch-tree tidying) · `skill-externals-sync` (pinned external
  skills).
- Alerts and services: `ntfy-inbox` (local copy of ntfy alerts) · `alert-digest` (new alerts since a
  reader last looked) · `hc-status` (Healthchecks.io states) · `bing-webmaster` (Bing search
  statistics) · `image-bump` (move a digest-pinned image behind a scan gate).
- Build and test: `loop-time` (time a project's iteration loops reproducibly) · `seam-probe` (declared suites measuring tool and harness behavior no unit test reaches) · `verify-task-io`
  (does each cached Nx target declare its files) · `install-test-gate` (a test-suite commit gate) ·
  `suite-map` (is a repository's `tests/coverage.map` sound, and which suites do paths affect) ·
  `mutant-text-check` (refuses a mutant test whose planted text is gone from its tool) ·
  `launch-count` (process launches and forks a command causes, split tool and harness; Linux, needs `strace`;
  `--cost`: what one launch costs, any machine) ·
  `ui-shot` (headless render for visual review) · `sops-key-loader` (Linux: the machine's SOPS age
  key file, once per login) · `hyprlock-or-swaylock` (Linux: hypridle's screen lock, with `swaylock` when `hyprlock`
  ends without an unlock) · `nvim-healthdump` · `spell-capture`.

**Assumed third-party:** `chezmoi` (two instances) · `wt` (worktree lifecycle; `wt switch --create`
makes one) · `mani` (multi-repo sync/fan-out) · `just` · `git` with SSH-signed commits · `zsh` ·
`nvim` · `tmux` · `rg`.
