# dotfiles: the public base

The public base layer of Jeremy Hofer's chezmoi dotfiles: generic mechanisms that every machine,
home or work, deploys unmodified, while each domain's private layer supplies its own content. It is
published on GitHub, so nothing private lands here, in a file or a commit message: no secrets, no
hostnames or remote URLs, no private repository names or paths, no decision-record or ticket ids, no
details of how any one machine is set up.

## Tasks

No task runner beyond Nx; the commands are plain.

- The suites run through Nx (`tools/nx/suites.js` makes each one a cached target), always by way
  of `tests/apply-suites.py`, whose header has the rules (the Node the repository pins, and why a
  stale `node_modules` refuses rather than installs at commit). Node is the pin in `mise.toml`
  (`[tools] node`), run through mise where mise is active (`DOTFILES_MISE_SHIMS` set), else
  through fnm, else a `node` on PATH of the pin's major:
  - `python3 tests/apply-suites.py check`: the fast tier, every suite not declared `slow` in
    `tests/coverage.map` (those that took over 60 s on the workstation), each replayed from Nx's
    cache when its inputs did not change. The pre-commit hook runs this on what is staged; the slow
    tier waits for `land`, except a slow suite whose own file is staged. `check --all` runs both tiers, as `setup/publish-check` does.
  - Each suite starts in a small environment (`tests/small_env.py`): a named list of the caller's
    variables, a new `HOME` removed afterwards, and none of mise's configured variables. It gets
    another only by an `env <suite file> NAME...` line in `tests/coverage.map`, with the reason in its
    code. A name that stands for one path under the home is set for it (`PATHS` in `small_env.py`).
    So a hand override (`..._TOOL=`, `..._REGEN=1`) reaches a suite only when its file is run
    directly, not through the runner.
  - `python3 tests/apply-suites.py run <suite>...` (`test-x.sh`, `suite-x` or `x`): one suite or a
    few, uncached, with their whole output. A name that is no suite's refuses the whole run.
    Not `npx nx run` or a bare `sh tests/test-x.sh`: both
    take the caller's `PATH`, and where mise's shims come first (every Claude Code session on a
    machine with `miseActive`), a suite that links a tool from `PATH` into its fixture reaches the
    shim, which fails under the fixture's `HOME`. A suite asserting on CPU time or a wall-clock bound
    declares `# run-all: serial` among its first lines and runs alone.
  - Around `chezmoi apply`: the fast tier and the `critical` slow suites before it, cached
    (`tests/pre-apply.sh`), and the other slow suites after it, uncached (`tests/post-apply.sh`). Both also append to the apply ledger through `apply-status`
    (`~/.local/state/dotfiles/apply.log`), which a session reads instead of the terminal.
  - The landing lane, `python3 tests/apply-suites.py land`: every suite, cached and without the slow
    mutant tests, so a tree whose commit hook passed replays in seconds; Linux only. The uncached run
    of every suite with the mutant tests (`RUN_MUTANTS=1`; test-image-bump.py and
    test-fleet-canonicals-requests.py), then the `verify-task-io` input audit of every suite, run
    nightly instead (`apply-suites.py nightly`, the user timer `dotfiles-nightly-audit`, alerting on a failure of either, or a
    run stopped or killed), so a fault only they show surfaces in the nightly alert after its apply.
    That run tests the commit last applied on its machine, never what landed since. Set the gate once per clone, from a terminal:
    `git config land.gate 'python3 tests/apply-suites.py land'`; then `land check` runs it and
    `land` merges only a tree that passed. It first runs publish-check's changelog check, so an
    unnamed file is refused before `main` moves; set `dotfiles.publishRemote` and fetch it once. With
    `DOTFILES_SUITE_SESSION` set, a job testing for a landing elsewhere, `land` skips it.
    Set `git config land.recheck 'python3 tests/apply-suites.py recheck'` beside the gate: `land`
    runs it before a merge whose pass was made on another commit of the same tree.
  - Where `fleet-slot` is on `PATH`, `check`, `run` and `land` claim their cores with it (job
    `dotfiles suites: <kind>`, listed by `fleet-slot status`); an apply claims nothing. Where the
    tool enforces shares they queue, and after its limit run nothing: run the command again.
  - Every run of the suites is uv-offline: `apply-suites.py` gives Nx `UV_OFFLINE=1` unless the
    caller set it, so a `uv run --script` suite takes its pinned packages from uv's cache and a
    sandbox without network passes. `python3 tests/seed-uv-cache.py` fills that cache (the one step
    that may reach the network, and only for a script whose packages the cache lacks; both apply
    hooks run it first); a uv suite that fails for a missing package gets a line naming it.
  - A new file needs a line in `tests/coverage.map` (a suite's input, or `exempt`): a path no line
    claims re-runs nothing when it changes, so `test-coverage-map.py` refuses it.
  - A suite's line says every file it reads. A copy of the checkout from `tests/source_copy.py`
    holds only those files, so one it needs and does not declare is missing.
- `chezmoi diff`, then `chezmoi apply`: deploy this source to the machine. The private layer is a
  second instance: `chezmoi-overlay diff`, `chezmoi-overlay apply`.
- `sh setup/overlay-doctor`: is this machine's private layer complete and disjoint from the base;
  `--machine` assesses the machine itself.
- `context-lint`: this file and `docs/`.

## Layout

- `docs/` follows the standard layout; `docs/README.md` indexes it.
- `home/` holds all that chezmoi reads, and `.chezmoiroot` names it. It deploys to `~` under chezmoi's
  source-state names (`dot_`, `private_`, `executable_`, `.tmpl`, `modify_`); `chezmoi target-path
  <source>` gives a file's target. A file outside `home/` never lands.
- `home/.chezmoiscripts/`: the `run_*` scripts of an apply.
- `dot_claude/skills/` at the top: six links that `.claude/skills/` leads through, and nothing else.
- `loops/`: `loop-time` declarations of workloads that run from this checkout (not deployed); a
  declaration's `root` is relative to the file, so it runs on any machine that has a clone, and
  `tests/test-loop-declarations.py` checks every suite it names still exists.
- `setup/`: adoption and audit tools, run from the checkout before anything is applied.
- `overlay-skeleton/`: what a new private layer is scaffolded from.
- `home/.chezmoitemplates/`: fragments composed into templates, named `<topic>.<scope>`.

## Deeper context

- `docs/reference/architecture.md`: read before adding a file, a tool or a seam. How the layers
  fit, how content reaches a machine, and where each kind of content belongs.
- `docs/reference/private-layer.md`: read before configuring anything a private layer supplies,
  including skills installed from the domain's own repositories (`skill-externals-sync`).
- `docs/reference/fleet-manifest.md`: read before editing or validating a `mani.yaml`.
- `docs/reference/fleet-sessions.md`: read before setting up, changing or debugging the session
  fleet's handoffs or its sandbox entries.
- `docs/reference/replacing-your-own-tooling.md`: read before migrating a machine that has its own
  clone, worktree, skill or context tooling; it links `repository-layouts.md`.
- `CHANGELOG.md`: read before a change an adopted machine must act on. Its head explains the ACTION
  convention and lists the monthly archives of older entries.
- `setup/README.md`: read before bringing a new or already-configured machine into this setup.
- Skills: `dotfiles-layout-and-bootstrap` (which layer a file belongs in), `dotfiles-update`
  (catching a machine up; after a pull, read it from this checkout at
  `home/dot_claude/skills/dotfiles-update/SKILL.md`, because the deployed skill of the same name outranks
  the project copy and is as old as the last apply), `overlay-doctor` (the private layer's checks), `cross-platform-tooling`
  (any script that runs on both Linux and macOS).

## Rules

- **Work in a worktree; keep each source checkout on `main`, clean.** `chezmoi apply` deploys the working tree as it
  stands, so a branch or an uncommitted edit in the base's or the private layer's checkout ships half-done. A
  private layer's apply wrapper may refuse such a checkout, and one behind `origin/main`.
- **Describe the general case.** A domain's leak guard refuses only the terms that domain lists, so
  write every comment, document and commit message as if read by a stranger: what the thing does and
  why, with no machine, person, project or private document named.
- **Mechanism here, content by seam.** A domain's content reaches a base file only through a seam:
  a `~/.dotlocal/` fragment the base file includes or imports, chezmoi data, the repository manifest
  read by `fleet-decl`, or an environment variable with a default. A base file works when the domain
  supplies nothing.
- **One owner per target.** The base and a private layer never manage the same file. Run
  `sh setup/overlay-doctor` after adding a target; it reports a collision with the layer it can see.
- **Edit the source, never the deployed copy**; the next apply overwrites it.
- **New tools and suites are Python, not shell.** `tests/test-no-new-shell.py` refuses a shell script under `home/private_dot_local/bin/` or `tests/` that is not on `tests/shell-allowlist.txt`; a port deletes its line there.
- **A test makes no new program file, unless the file itself is what it tests.** macOS checks each one
  at its first run, one at a time. `tests/stand_in.py` has the form to use and its exceptions.
- **A change an adopted machine must act on gets a `CHANGELOG.md` entry**, marked ACTION when a
  private layer has to change, in the same commit. A change that adds a seam (a config file a tool
  reads, a skill that reads a domain fragment) also updates `docs/reference/private-layer.md`. A new
  tool gets its one-line entry in `home/dot_claude/tooling.md` and its full entry in
  `home/dot_claude/tooling-reference.md`. Both are pages to look tools up in, loaded by no session. Other
  machines catch up only from what these say.
- **Publish when a change lands, through the check.** Push to `origin` first; then, in the same
  sitting, `sh setup/publish-check` (the publish remote is `git config dotfiles.publishRemote`) and
  the push it prints. The check fails until the changelog covers every commit since the last publish
  that adds, deletes or renames a deployed file, every tool is in `tooling.md`, every
  fragment-reading skill is listed in `private-layer.md`, and the suites pass. A machine that pulls
  from the publish remote reads the entries since its last apply (skill `dotfiles-update`), so a
  change published without its entry reaches that machine unexplained.
- **Vary by file, not by inline conditional.** Per-OS content, or content a named per-machine switch
  turns on or off, goes in `home/.chezmoiignore` or a `<topic>.<scope>` fragment. A diff then shows the
  scope in the file name. Never a test of `domain` (`docs/reference/decisions.md`).

## Writing here

**Prose voice: technical.** Pass `--voice technical` to `avoid-ai-writing`.
