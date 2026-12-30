# Configuring a private layer

How to configure everything this base lets a domain (a machine set: personal, work) supply for
itself. [`architecture.md`](architecture.md) explains how the layers fit and lists each seam in one
table; this page is the how-to for each: the file, what reads it and when, its format, an example,
what happens without it, and how to check it.

Everything here is optional. A machine with only the base is a working, generic machine.

## Start here

1. `sh setup/scaffold-overlay ~/.local/share/chezmoi-overlay` copies the stubs in
   [`overlay-skeleton/`](../../overlay-skeleton/) into a new private chezmoi source, renaming
   `.example` off. Its [`README.md`](../../overlay-skeleton/README.md) says which stubs are optional. It
   copies the stubs of the base checkout that it is in, wherever that is.
2. Fill in each stub. A required one carries a `FIXME(overlay-doctor)` line until it is real. Where
   the domain has nothing for `dot_dotlocal/Brewfile.role`, `dot_dotlocal/ssh/config` or
   `dot_dotlocal/zshenv.tmpl`, a file that holds only a comment is enough.
3. Run `setup/overlay-doctor` from the base checkout: it fails until every required piece is filled.
   It reads the layer at `~/.local/share/chezmoi-overlay`. For a layer anywhere else, run
   `OVERLAY_SRC=<dir> sh setup/overlay-doctor`.
   Before the first apply the seats' manifest isn't deployed, so the doctor says that it was not
   checked. Check the source from the base checkout:
   `FLEET_RECORD=<layer>/Devel/mani.yaml.tmpl python3 home/private_dot_local/bin/executable_fleet-decl --check`.
   Where the file holds a `{{` template action, render it first with `chezmoi execute-template`, and
   name the rendered copy instead.
4. Make the layer a Git repository, commit it and push it to a private remote. Do this before the
   first apply.
5. Name that remote in `overlayRepo` ([Machine data](#machine-data-chezmoi-data)), and apply:
   - On a new base, which has no `~/.config/chezmoi/chezmoi.toml`, run `chezmoi init --apply`. It asks
     for the address, applies the base, then applies the layer.
   - On a base that is already applied, set `overlayRepo` under `[data]` in that file. Then run
     `chezmoi apply`, then `chezmoi-overlay apply`, then `chezmoi apply ~/.claude/settings.json`
     (`setup/chezmoi-safe-apply` does all three, with a diff and a confirmation).

After a `MISSING` or `PLACEHOLDER` line from the doctor: edit the layer, commit, and apply again with
`chezmoi apply`, then `chezmoi-overlay apply`, then `chezmoi apply ~/.claude/settings.json`.

Files under the private source's `dot_dotlocal/` deploy to `~/.dotlocal/`, which is where the base
looks. Edit the private source and apply; never edit `~/.dotlocal/` directly, or the next apply
overwrites it.

The gate of `setup/chezmoi-safe-apply`, `setup/adopt-audit`, refuses to overwrite a deployed file that
no source produces. It passes one more, `~/.dotlocal/claude/settings-declared`. That must be a regular
file whose bytes are what the layer's chezmoi records it had after the layer's last apply. That lets a
repaired fragment replace the broken one.

The gate still refuses a changed byte, a link, a file reached
through a linked folder, and a file with no readable record. It refuses a fragment whose source is a
`create_` or `modify_` file, where chezmoi records a hand edit as its own. It compares contents, not
modes.

Where `chezmoi status` or `chezmoi managed` fails for the base or the layer, the gate and
`setup/chezmoi-safe-apply` refuse and say which.

**On a machine in use** the gate often refuses `~/.claude/settings.json`, since a session writes to it
and nothing sorts that write into a layer.

1. Save a copy of the live file. The command prints the copy's name.

   ```sh
   copy=$(mktemp ~/.claude/settings.json.before-apply.XXXXXX) && cp -p ~/.claude/settings.json "$copy" && echo "$copy"
   ```

2. Read what the apply changes.

   ```sh
   chezmoi diff ~/.claude/settings.json
   ```

3. The apply removes an entry that you added by hand to a list that a layer declares. To keep such an
   entry, first write it into a layer. A whole key that no layer declares stays.
4. Rewrite the file.

   ```sh
   chezmoi apply ~/.claude/settings.json
   ```

   While a broken fragment is deployed it ends with exit 1, as expected.
5. Run `setup/chezmoi-safe-apply` again.

### The second instance's config

`chezmoi-overlay` runs chezmoi with the private source and a config of its own,
`~/.config/chezmoi/overlay/chezmoi.toml`. You don't write that file. The base's apply does, in
`run_once_after_setup-overlay.sh`, when `overlayRepo` is set. On a new machine that script does three steps:

1. clones `overlayRepo` to `~/.local/share/chezmoi-overlay`, unless a Git repository is there already.
   So commit and push the layer before the base's apply, or create it at that path;
2. writes the config where there is none. `chezmoi init` renders the layer's own `.chezmoi.toml.tmpl`;
3. applies the private layer.

Step 2 reads that template from the layer's source folder: the one that `.chezmoiroot` names, else the
top. Both this script and `run_once_before_deploy-layer-fragment.sh` read that file as chezmoi does. The
whole file, without the space at its ends, is one path. Where chezmoi refuses that path (empty, absolute, or
with `..`), or the path names no folder, neither script writes a config or applies anything. Each says why.
This script then ends with 1.

chezmoi runs the script again whenever its text changes. It then looks at what the machine has:

- **The layer was installed before.** chezmoi's record of the layer names a script, or a file outside
  `~/.dotlocal` other than `~/Devel/mani.yaml`. The script applies nothing, says so, and ends with 0.
  To apply the layer, run `chezmoi-overlay apply`.
- **An install began and didn't finish.** The file `~/.config/chezmoi/overlay/setup-unfinished` marks
  that. The script goes on with the install at the next `chezmoi apply`, and removes the mark when the
  layer's apply has ended well. If you finish such an install by hand, delete that file. Else the next
  `chezmoi apply` applies the layer once more.
- **The record can't be read.** The script changes nothing and ends with 1, so the base's apply fails.
  `chezmoi-overlay state dump` shows the fault.

If both the first `chezmoi apply` and a `chezmoi-overlay apply` of your own broke before the script ran,
it takes the layer for installed. `chezmoi-overlay apply` finishes that install.

Before the base writes a file, `run_once_before_deploy-layer-fragment.sh` deploys the layer's
`~/.dotlocal`, so that the base's Claude settings merge the layer's fragment at once. It acts where
the layer's source holds a fragment that isn't deployed. It does step 1, and step 2 only where the
layer has no config yet: a config that exists is used as it is. It deploys with `--exclude=scripts`,
so no `run_` script of the layer runs there.

The same step writes the layer's fleet record, `~/Devel/mani.yaml`, where none exists. So a fragment
can ask `fleet-decl` for a fact of the record on a first install too. It calls
`"${FLEET_DECL_CMD:-fleet-decl}"`: while none is installed, the merge sets that variable to the source's
own copy. An installed one wins over it, and a value that you set yourself wins over both. `fleet-decl`
reads the record with mikefarah's `yq`, so install that before the first apply (it is in the `Brewfile`).
**The fragment must itself exit non-zero where `fleet-decl` gives no answer** (an exit status other than 0
or 1). Then the settings aren't merged, and the apply says so and doesn't exit 0. A fragment that ignores the
status prints a deny list without that fact, and nothing reports it.

A record that is there already is used as it is. Where the layer's apply then replaces it, run
`chezmoi apply ~/.claude/settings.json` once more, so that the settings follow the new one.

A template or a `modify_` script under `dot_dotlocal/` is
still evaluated. Where the layer holds no fragment, it writes no config and applies nothing.
The layer's `hooks.apply.pre` and `.post` apply hooks run in that early step, before the base's tools
exist. So a hook of the layer must pass where a tool of the base is missing.

A first install prints one line that is expected, from the layer's trigger:
`merge-claude-settings: re-applying ~/.claude/settings.json failed`. The script says so before it.

Every `chezmoi apply`, even of one other file, exits non-zero while `~/.claude/settings.json` lacks
what the fragment declares. The message says the settings are `NOT MERGED` and names what is missing.
`chezmoi apply ~/.claude/settings.json` mends it. On a machine in use, that apply removes an entry
added by hand to a list that a layer declares. First take the steps at "On a machine in use", above.

Where that command alone can't, the message says what to repair first. It can be a fragment that
fails or prints no object. It can be a key of the wrong type, which the message names, or a value that
the merge refuses. It can be a missing `jq`.

A repair in the layer takes `chezmoi-overlay apply` and then the settings apply. A dry run is not
checked.

With no `python3` the settings aren't checked. The apply then says so in one line, and exits
as it would have.

The base's apply therefore fails while a broken fragment is deployed, even once the layer's source is
repaired. `setup/chezmoi-safe-apply` handles that. It sets `DOTFILES_LAYER_FOLLOWS=1` for the base's
apply alone, so the check says what it found and passes. After the layer's apply it runs
`python3 tests/apply-suites.py settings`, which makes the same check. Where that fails, it runs
`chezmoi apply ~/.claude/settings.json` once and checks again, and exits with that result. A command
of your own that runs both applies does the same.

From the skeleton's template the config is this, for a home folder `/home/alex`, with the skeleton's
hook between the two parts ([Refusing `chezmoi-overlay update`](#refusing-chezmoi-overlay-update)):

```toml
sourceDir = "/home/alex/.local/share/chezmoi-overlay"
destDir   = "/home/alex"

[data]
```

`[data]` holds only the values that the layer's own templates read, and may be empty. `domain` and
`overlayRepo` go in the base's config (next section), not in this one.

## Machine data (chezmoi `[data]`)

Set once by `chezmoi init` and kept in `~/.config/chezmoi/chezmoi.toml`. A person changes a value by
editing that file from a terminal, then applies. A Claude Code session's file tools are denied it,
because it names programs that each apply runs.

| Key | Values | Effect |
| --- | --- | --- |
| `domain` | `personal` or `work` | a label, prompted at `chezmoi init`; no base file decides anything by it (`tests/test-repo-hygiene.sh` refuses a template that does) |
| `overlayRepo` | git URL of the private source | where `chezmoi-overlay` clones it from |
| `skipSkills` | list of base skill names | those skills are not deployed on this machine (an already-deployed one stays until removed by hand) |
| `postApplySkip` | list of suite names, exact (`seam-probe` for `tests/test-seam-probe.py`; the other three seam-probe suites are `seam-probe-lifecycle`, `seam-probe-takeover` and `seam-probe-deny-missing`), never prompted; absent is empty | post-apply leaves those suites out on this machine, says so in its log, and shares the CPUs among the suites that run; a name that is not a post-apply suite is said and ignored. Pre-apply, `land` and the nightly run still run them |
| `dpi` | number, Linux only | X11 `.Xresources` |
| `miseActive` | `true` or `false`, never prompted; absent is `false` | the base's mise settings drop-in (`~/.config/mise/conf.d/10-base.toml`) deploys, and each apply creates mise's state directory at mode 700 where `mise` is installed; mise's shim directory goes first on `PATH` in `~/.zshenv`, `~/.zprofile` (macOS), `~/.config/environment.d` (Linux) and each base unit and LaunchAgent that sets `PATH`, `SOPS_AGE_KEY_FILE` is set on Linux (unless `sopsSecrets` is `false`), and `~/.zshrc` drops the direnv and fnm hooks (see Shell); it switches one machine to mise before another while every apply stays a full one |
| `machineSnapshot` | `true` or `false`, never prompted; absent is `false` | the `machine-snapshot` sampler, which records every process every 15 seconds, deploys and is loaded: the macOS LaunchAgent and its loader, or the Linux timer, its unit and the link that enables it |
| `nightlyAudit` | `true` or `false`, never prompted; absent is `false`; acts on macOS only | the nightly full run of the base's suites (`tests/apply-suites.py nightly`: every suite uncached with the mutant tests, in a fresh clone of the commit last applied on this machine) deploys and is loaded as the LaunchAgent `local.dotfiles.nightly-audit`, at 05:30, logging to `~/Library/Logs/dotfiles-nightly-audit.log`; it alerts on a failure and records its result in `~/.local/state/dotfiles/nightly-audit.last`. A Mac has no alert for a run that is stopped or killed: that line stays `started`. The input audit (`verify-task-io`) is Linux only and is skipped there, saying so. A Linux machine runs the same run through the user timer `dotfiles-nightly-audit`, which its owner enables by hand |
| `toolchainFloor` | `true` or `false`, never prompted; absent is `false` | the toolchain floor file `~/.config/fleet/toolchain.toml` (`python_floor`, `node_floor`) deploys, which turns on the refusal of the `git-toolchain-floor` pre-commit hook in each repository the fleet manifest lists and tags `active`; without the file the hook passes every commit. Off by default because a refused commit blocks work on a machine whose projects keep a toolchain of their own |
| `devTls` | `true` or `false`, never prompted; absent is `false` | the one-time apply step that adds mkcert's CA to the system and browser trust stores and writes a `localhost` certificate deploys |
| `alacrittyConfig` | `true` or `false`, never prompted; absent is `true` | Alacritty's config (`~/.config/alacritty`) deploys; `false` leaves it out |
| `imageBump` | `true` or `false`, never prompted; absent is `true` | the `image-bump` tool deploys; `false` leaves it out |
| `trustCheck` | `true` or `false`, never prompted; absent is `true` | `overlay-doctor` runs Tier W, the list of manifest directories whose Claude Code workspace trust nobody has accepted; `false` skips it unless `OVERLAY_DOCTOR_TRUST=1` is set |
| `installFoundation` | `true` or `false`, never prompted; absent is `true` | `setup/bootstrap-mac.sh` installs missing Xcode command-line tools and Homebrew. `false` makes it say what is missing and stop, for a managed machine that installs them its own way |
| `sopsSecrets` | `true` or `false`, never prompted; absent is `true`; acts only where `miseActive` is `true` | mise loads SOPS-encrypted files with an age key: the base's SOPS drop-in (`~/.config/mise/conf.d/20-sops.toml`, which has mise decrypt through the external `sops`) deploys, and on Linux so do `sops-key-loader`, its login unit and `SOPS_AGE_KEY_FILE`. `false`, for a machine whose secrets come from another store, leaves all of them out, and `tests/test-mise-installed.py` skips its SOPS checks there. The base installs neither `age` nor `sops`; a domain that uses them installs them (its `Brewfile.role`, or the system package set) |
| `slowSuiteCheck` | `true` or `false`, never prompted; absent is `true` | the nightly audit (`tests/apply-suites.py nightly`) fails a suite that took over 60 s uncached and that `tests/coverage.map` does not declare `slow`. The list is defined by the workstation's timings, so `false`, for a machine they do not describe, reports each such suite as a line naming this setting and fails nothing |
| `miseStrict` | `true` or `false`, never prompted; absent is `false`; acts only where `miseActive` is `true` | the base's strict mise setup (`~/.config/mise/conf.d/30-strict.toml`: a missing version fails, no system fallback, three paranoid categories) deploys, and `tests/test-mise-strict.py` checks at every apply that it is on and behaves. The base recommends it and turns it on nowhere; see [mise's strict setup](#mises-strict-setup) |
| `claudeWorktrees` | `true` or `false`, never prompted; absent is `false` | where worktrunk nests a standard clone's new worktrees: `<repo>/.claude/worktrees/<branch>` when `true`, else `<repo>/.worktrees/<branch>`. It sets the default in `~/.config/worktrunk/base.toml` and the one-line `~/.config/worktrunk/worktree-dir` that `wt-config-gen` and `fleet-repo` read, and a change to it re-runs `wt-config-gen` at the apply. Off by default; what turning it on involves (each repository's `.gitignore`, the machine's own check, moving existing worktrees) is in [repository-layouts.md](repository-layouts.md#where-the-worktrees-go) |
| `claudeHooks` | `true` or `false`, never prompted; absent is `true` | the settings merge wires the base's Claude Code hooks. `false` is for a machine whose managed settings allow only managed hooks. Claude Code ignores every personal hook there. The merge then wires none, and takes out those an earlier apply left. The start file says what a session does in their place. `overlay-doctor` prints the route for each (`home/dot_claude/tooling-reference.md`, "Without Claude Code hooks"). A private layer's own hooks are its to leave out. The doctor names each one still wired, or counts those whose command shows no program |
| `startFileSkip` | list of line numbers, 1 to 33, never prompted; absent is empty | those lines leave the start file on this machine; see [The start file](#the-start-file) |
| `startFileGoal` | one or two sentences, never prompted; absent is empty | replaces line 4 of the start file, which says how the user wants to be worked with |
| `startFileDecisionsDir` | a folder, never prompted; absent is empty | line 3 of the start file also sends a session to the decision records there, which cover every project |
| `startFileOwnReposDir` | a folder, never prompted; absent is empty | line 14 of the start file loads, and names this folder as the one that holds the user's own repositories |
| `startFileMemoryOff` | `true` or `false`, never prompted; absent is `false` | line 33 of the start file loads. Set it where Claude Code's own memory is turned off |
| `startFileImport` | `true` or `false`, never prompted; absent is `true` | the start file ends with an import of this machine's own rules, `~/.dotlocal/claude/CLAUDE.md`; `false` leaves the import out |

```toml
[data]
    domain = "work"
    overlayRepo = "https://git.example.com/me/dotfiles-overlay.git"
    skipSkills = ["brew-and-brewfiles"]
```

**A behavior that differs between machines gets a key of its own here, never a test of `domain`.**
The key is named for what it does, documented in the table above, and settable on any machine, as
`skipSkills`, `postApplySkip` and `miseActive` are. Two reasons: a key says what changes where a
`domain` test says only that something does, so neither the public source nor its data reveals what
one domain does differently; and a second machine that wants the same behavior sets the same key
instead of joining a domain. A switch that leaves something out (a default-true one) is read with
chezmoi's `hasKey`, never sprig's `default`, which treats `false` as empty and would turn it back on.

## The start file

`home/.chezmoitemplates/claude-start-file.md` holds the 33 numbered rules every Claude Code session loads.
`home/dot_claude/CLAUDE.md.tmpl` includes it and nothing else, so it is `~/.claude/CLAUDE.md` on every machine, after a
one-line marker that `setup/preserve-claude-md` reads. Nothing else is imported except the machine's own file
(below). The base ships no standards files and no tool list that a session loads: `~/.claude/tooling.md` and
`tooling-reference.md` are pages to look tools up in.

Every machine gets the same text, except for what its own data sets:

- **Two lines need a value before they load.** Line 14 is a standing yes to commit and push, so it stays out until
  `startFileOwnReposDir` names the folder it covers. Line 33 stays out until `startFileMemoryOff` is `true`.
- **Two lines change with a value.** Line 3 gains a sentence from `startFileDecisionsDir`. Line 4 is replaced by
  `startFileGoal`.
- **A machine with no hooks gets a short block.** Where `claudeHooks` is `false`, an unnumbered block
  before the import says what a session does where a base hook would have refused it.
- **The machine's own rules load last,** by an import of `~/.dotlocal/claude/CLAUDE.md`. Claude Code skips an import
  whose file is missing. The import stays unless `startFileImport` is `false`, so that an update can't drop a
  machine's rules unseen. Set it to `false` only where no such file is wanted.
- **Any line can be switched off** with `startFileSkip`. The numbers are fixed, because some lines name
  others: 17 names 18, and 18 names 15. So a line that is off leaves a gap, and a line that names it still does.
  Line 6 only makes sense after line 5, so switch those two together. A heading goes when every line under it is off. A number that no line has fails the apply.

To see a machine's own version, from the source checkout:

```sh
chezmoi execute-template '{{ template "claude-start-file.md" . }}'
```

A machine with its own line 4, and two lines off:

```toml
    startFileGoal = "Give the result first, then the reason."
    startFileSkip = [7, 28]
```

## Shell

The base's zsh files source a private file at the end of each stage, if it exists.

| File | Sourced by | Put here |
| --- | --- | --- |
| `~/.dotlocal/zshenv` | `~/.zshenv`, every zsh (scripts, ssh, GUI-launched shells) | environment variables and `PATH` additions the domain needs everywhere |
| `~/.dotlocal/zprofile` | `~/.zprofile`, login shells only | login-time actions |
| `~/.dotlocal/zshrc` | `~/.zshrc`, interactive shells, after oh-my-zsh and the base's tools load | aliases, functions, completions, and `FLEET_TAG` |

Where `miseActive` is true, `~/.zshenv` puts mise's shim directory first on `PATH` and exports
`DOTFILES_MISE_SHIMS`, its absolute path, before it sources `~/.dotlocal/zshenv`. A private script or
agent that builds its own `PATH` starts it with `$DOTFILES_MISE_SHIMS` rather than writing the path;
a private `zshenv` must not prepend a directory holding `node` or `python3` ahead of it. On macOS
`~/.zprofile` puts the shims first again after sourcing `~/.dotlocal/zprofile`, so a private
`eval "$(brew shellenv)"` there cannot put Homebrew's `node` ahead of them; a private `zshenv` gets no
such correction. A Claude Code session gets the same order from the base's SessionStart hook,
`claude-mise-path-hook`, whatever `PATH` it inherited. Where `claudeHooks` is `false`, no hook does
that or what the next paragraphs say, and a session keeps the `PATH` it inherited.

In such a session, `mise` is a shell function that the same hook defines. It runs
`mise-fixture-guard`, which refuses a mise run that would write a test fixture into the machine's own
mise state.

- A fixture run is one whose directory is temporary: `/tmp`, `/var/tmp`, `$TMPDIR` or
  `~/.cache/agent-scratch`.
- There, `MISE_STATE_DIR` must point into a temporary directory. The refusal prints the `export` line
  to run, and the `mise trust` line for a config that mise then calls untrusted.
- A run in a real checkout is never refused.
- A `-C` or `--cd` of mise's own names the run's directory. One after the task's name in `mise run`
  belongs to the task, and the guard does not read it.
- The guard sees only a `mise` that the Bash command itself calls. It misses one in a script, behind
  `env` or `timeout`, by absolute path or through a shim.
- It has no seam and no switch of its own; `claudeHooks = false` leaves the function undefined.

**Shims first can shadow a binary a privilege tool approves by exact path.** A privilege-management
tool may approve elevation only for one binary's path, such as `/usr/bin/keytool` under `sudo`. A
runtime mise installs can bring a shim of the same name (a JDK brings `keytool`), and with the shims
first a bare `keytool` is the shim, so the elevated command is refused. Name the system path
(`sudo /usr/bin/keytool ...`), or put the system directory first for that one command
(`PATH=/usr/bin:$PATH keytool ...`). `overlay-doctor --machine` lists, by name, every shim that
shadows an executable in `/usr/bin` or `/bin` on the machine it runs on. Two more consequences of
the order: mise's `[env]` reaches only a process started through a shim, so a script run directly
(`./gradlew`) gets the shims on its `PATH` but not the directory's mise environment; and a sandbox
or allowlist that matches a command by its first word sees `mise exec -- npm`, `npx` and a bare
`npm` as three different commands.

On Linux, unless `sopsSecrets` is `false`, the base also exports `SOPS_AGE_KEY_FILE`, a file inside
`$XDG_RUNTIME_DIR`, to shells and, through `~/.config/environment.d`, to user units; on macOS the
base sets no key variable, and a domain sets its own. Both values are base data (`mise_shims_dir`, `sops_age_key_file` in `.chezmoidata.yaml`),
not machine data.

`FLEET_TAG` is the short machine marker at the head of the prompt (`[w]`, or `[ssh:w]` over ssh).
Without it the prompt uses the host name's first letter.

```zsh
# ~/.dotlocal/zshrc
case ${HOST%%.*} in
  my-laptop) FLEET_TAG=L ;;
esac
alias k=kubectl
```

Not changeable from here: the oh-my-zsh plugin list (oh-my-zsh has already loaded), and the
variables the base also renders for the desktop session (`session_env` in `.chezmoidata.yaml`).

## Git

`~/.gitconfig` includes `~/.dotlocal/gitconfig` as its LAST line, so a private value overrides the
base's for any single-valued key. The private file carries the domain's identity and anything it
needs different.

```ini
# ~/.dotlocal/gitconfig
[user]
    name = Your Name
    email = you@example.com
    signingkey = ~/.ssh/id_ed25519.pub
[commit]
    gpgsign = true            # with gpg.format = ssh from the base: commits signed with that key
[ai-coauthor]
    enabled = false           # this domain adds its own AI attribution
```

`~/.dotlocal/allowed_signers` (stub in the skeleton) lets `git log --show-signature` verify the
domain's signatures. The commit hooks, and how to switch any of them off from this file, are in
[`architecture.md`](architecture.md#switching-a-hook-off).

### The signing key: `ensure-keys`

A commit that Git signs with an SSH key needs that key at once. If the key has a passphrase that
no one is there to type, the commit fails. It works when the ssh agent already holds the key. `ensure-keys` is
the domain's own script that loads it. The skeleton has a stub,
`private_dot_local/bin/executable_ensure-keys`, which deploys to `~/.local/bin/ensure-keys`.

- **When it is needed:** `overlay-doctor` requires it, filled, where `dot_dotlocal/gitconfig` has
  `gpgsign = true`.
- **On a domain that doesn't sign:** set `gpgsign = false` there, and delete the stub.
- **A layer for a signing and a non-signing machine** keeps the stub. That is one with
  `dot_dotlocal/gitconfig.tmpl`, which the doctor reads too: a literal `gpgsign = true` there requires it.
- **What runs it:** nothing in the base. Run it yourself before you commit, or from a login file of
  the layer. The doctor checks only that the file is there and has no `FIXME` line. So the next three
  points are what the stub does, and no tool enforces them.
- **What it does:** it loads the signing key into the agent, and does nothing when the key is loaded.
- **What it returns:** exit 0 when the key is in the agent, and another status when it is not.
- **What it prints:** nothing on standard output, so that a program that reads a command's output
  never reads a line of this script.

**Making the key** is a step for you, the person who owns the machine. No session runs it.

1. Run `ssh-keygen -t ed25519 -f ~/.ssh/<name> -C you@example.com`, and give it a passphrase.
2. In `dot_dotlocal/gitconfig`, set `signingkey = ~/.ssh/<name>.pub`. In the `ensure-keys` stub, set
   `key` to `$HOME/.ssh/<name>`.
3. Write `dot_dotlocal/allowed_signers` from the public key. Each line is your Git email, then the first
   two fields of `~/.ssh/<name>.pub`: `you@example.com ssh-ed25519 AAAA...`.

The stub uses `ssh-add`, which asks for the passphrase. Replace that where the key comes from a vault
or a hardware device. The key stays usable until the agent ends or the key is removed, and
`ssh-add -t <seconds>` limits that. To check it, run `~/.local/bin/ensure-keys && ssh-add -l`: the
list shows the key.

## tmux

`~/.tmux.conf` reads `~/.dotlocal/tmux.conf`, if it exists, after its own settings and before TPM
loads the plugins. A private value therefore overrides the base's, and that includes plugin options
such as tmux-continuum's.

```tmux
# ~/.dotlocal/tmux.conf
set -g @continuum-restore 'off'   # this domain builds its starting session itself
```

On Linux with Wayland, install `wl-clipboard`: tmux gives each copy to its `wl-copy`. Ghostty there
refuses a copy that a program makes through the terminal (OSC 52), so without `wl-copy` a copy made in
tmux doesn't leave it.

## SSH

`~/.ssh/config` starts with `Include ~/.dotlocal/ssh/config`. ssh takes the FIRST value it finds for
each option, so the private file's hosts and settings win over the base's `Host *` defaults.

```sshconfig
# ~/.dotlocal/ssh/config
Host build
    HostName build.internal.example.com
    User me
```

## Packages (macOS)

The base `Brewfile` evaluates `~/.dotlocal/Brewfile.role` if it exists, so one `brew bundle`
installs both and `brew bundle cleanup` sees the union. The role file only ADDS: it uses the same
Brewfile syntax and must never evaluate the base itself.

```ruby
# ~/.dotlocal/Brewfile.role
brew "awscli"
cask "slack"
```

## Bootstrap stages

`setup/bootstrap-mac.sh` runs every `~/.dotlocal/bootstrap.d/*.sh` in lexical order after the apply. Name
them with a number prefix (`20-mount.sh`, `60-services.sh`). Each runs under `sh`; the base prints
"core only" when the directory is absent.

## Refusing `chezmoi-overlay update`

`update` pulls and applies in one command, and runs no `apply` hook. The base refuses `chezmoi update`
through a hook in its own generated config, which the private layer's instance does not read. A newly
scaffolded layer's `.chezmoi.toml.tmpl` has the table below already. Add it to an older layer's
`.chezmoi.toml.tmpl`, then run `chezmoi-overlay init`:

```toml
[hooks.read-source-state.pre]
    command = "/bin/sh"
    args = ["-c", '''
[ "${CHEZMOI_COMMAND-}" = update ] || exit 0
echo 'chezmoi-overlay update is refused: its apply skips the apply hooks. Nothing was applied. Run these two:' >&2
echo '  chezmoi-overlay update --apply=false' >&2
echo '  chezmoi-overlay apply' >&2
exit 1
''']
```

The hook runs at every command that reads the source state, `diff` and `cat` included. Keep it
inline. A checkout older than the config may lack a script, and a failing hook stops the command.

## Claude Code

### Instructions: `~/.dotlocal/claude/CLAUDE.md`

The base's `~/.claude/CLAUDE.md` is the start file, and it imports this file last, so the domain adds who
the user is, its machines, and its own rules. Claude Code skips a missing import. Every session loads
this file, so keep it short and leave out what the start file, a skill or a repository's own file already
says. A machine that wants no such file sets `startFileImport = false`, and the import is gone from its
`~/.claude/CLAUDE.md`. A machine that keeps the file, such as one with an employer's rules in it, checks it
against the start file before it takes an update.

### Auto-compact window: the base pins it; the context cap is retired

The base's `modify_settings.json` declares `env.CLAUDE_CODE_AUTO_COMPACT_WINDOW = "400000"` for every
machine. Each session then compacts at the same size on every Claude Code build: near 367k on a 1M
model, or at the model's own window when that is smaller.
- Without it, the window is 1M before Claude Code 2.1.334 and, from 2.1.334, 400k on most 1M models.
- The variable outranks the `autoCompactWindow` setting, `/autocompact` and `--autocompact`. Neither
  command can change the window for one session; a subagent's own `autoCompactWindow` may lower it.
- The 367k figure is documented for the auto setting at 400k. The same trigger for the pinned value
  is inferred.
- A domain that needs another window declares the key in its settings fragment (below), as a string
  of digits from 100000 to 1000000, and the fragment's value wins. A gateway that stops at 200k is one
  such case. A value outside that range is dropped with a line on stderr: Claude Code ignores a
  window under 100000 and falls back to its build's default.

The old context cap, `~/.dotlocal/claude/context-cap-percent`, is no longer read. It set
`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, a percent of the window, so beside the pinned 400k window a cap of
50 would compact near half of the 367k trigger, about 183k.
- The base removes `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` from the live env at every apply. A background
  session keeps it until the Claude daemon restarts and the session is launched again (below, the
  env-change lines). Before build 2.1.329, an ordinary session (not a background one) keeps it
  until it restarts.
- A leftover cap file (or `$CLAUDE_CONTEXT_CAP_FILE`) is named on stderr at every apply until it is
  gone. Delete it from the private layer's source, and list its target in that layer's
  `.chezmoiremove`: chezmoi leaves a deployed file in place when its source goes.
- A fragment that declares `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` has the key dropped, with a line on
  stderr.
- `fleet-canonicals` takes the key out of every seat launch. It drops a copy inherited from the
  environment of a session started under the old settings. It drops one in a seat's
  `canonicalLaunchSettings` file with a line, since `--settings` outranks the user settings.

### The env-change lines: a removed `env` key needs a daemon restart

A background session inherits the process environment of the Claude daemon that started it. Claude
Code puts a variable that no settings source sets back to the value its process started with. So a
key an apply removes stays set in a background session until the daemon restarts and the session
is launched fresh. This was seen on 2026-12-21. An added or changed key is not measured.

When the merged `env` differs from the live file's, the merge prints up to two lines on stderr. No
line names a value, and no line stops the apply or changes what it writes.

- `modify_settings.json: Claude env keys removed (...)` names each removed key, a retired key
  included, and gives the step below.
- `modify_settings.json: Claude env keys added or changed (...)` names each added or changed key
  and its kind. It says that is not measured for a background session, and gives
  no step. On a new machine every key reads as added, so no step prints.

The step is for the person at the machine, to run after the apply has finished. The lines also print
on `chezmoi diff` and `chezmoi status`, which run this script too, and a restart before the apply
achieves nothing. A session cannot run it: the step runs outside every Claude session, and the stop
ends every background session.

1. Park each long-running session that can park. The stop ends every background session on the
   machine, parked or not.
2. At the machine itself, in a plain terminal outside any Claude session and not over SSH, run
   `claude daemon stop --any`.
3. Launch each background session fresh. Where it is a fleet seat that parked, run
   `fleet-canonicals refresh <name>`. Where it is a seat that could not park, run
   `fleet-canonicals resume <name>`.

A session launched before the restart keeps the old value until it is launched again. The lines
compare only `~/.claude/settings.json`. A key removed from managed settings, or from a seat's
`canonicalLaunchSettings` file, prints no line and needs the same step by hand. Skill
`claude-config-layers` has the rule.

### Settings: `~/.dotlocal/claude/settings-declared`

An EXECUTABLE that prints one JSON object. The base's `modify_settings.json` merges its own block,
then this object's `declared` keys, over the live `~/.claude/settings.json`; the later wins, and
every key neither declares is left as the app wrote it. A script rather than a JSON file so a reason
can sit beside each entry. `CLAUDE_SETTINGS_FRAGMENT` points at another path.

```bash
#!/usr/bin/env bash
cat <<'EOF'
{
  "declared": {
    "env": { "HTTPS_PROXY": "http://proxy.example.com:8080" },
    "sandbox": { "enabled": true }
  },
  "retiredHooks": [],
  "retiredEnv": []
}
EOF
```

Rules the merge imposes:

- **Arrays replace.** A declared array overwrites the live one, which is right for lists the app
  never writes (sandbox paths, hooks).
- **The three sandbox grant arrays are joined with the base's.** The base declares the grants its
  own tools need (`home/.chezmoidata/sandbox-grants.toml`). The arrays are `sandbox.filesystem.allowWrite`,
  `sandbox.excludedCommands` and `sandbox.network.allowedDomains`. The merge joins the base's entries
  and the fragment's, base first, and keeps an entry that both declare once. The join replaces the
  live array. So list only this domain's own grants here, never the base's. A grant added by hand to the
  live file is reverted on the next apply ([`sandbox-grants.md`](sandbox-grants.md)). `sandbox-grants
  check` reports as `EXPOSED` a write entry here that reaches a path marked `keptOut` in
  `home/.chezmoidata/sandbox-grants.toml`. Narrow it here. Delete a file-tool allow rule, such as
  `Edit(...)` or `Write(...)`, from the live file as well, because the apply only appends to it. A
  person does that from a terminal: every session is denied that file.
- **`permissions.deny` is joined with the base's.** The base denies the file tools every `.jsonl`
  file under `~/.claude/projects`, the session transcripts, which a resume loads. It also denies
  every session writes to four of the folders under `~/.cache` whose content runs outside the sandbox
  ([`sandbox-grants.md`](sandbox-grants.md#cache-folders-the-base-denies-writes-to)).
  It denies them `~/.claude/settings.json`, `~/.local/state/sandbox-lock` (the sandbox lock's state) and `~/.local/state/dotfiles` (the apply ledger) too.
  And it denies them files that start outside the sandbox: of `~/.dotlocal`, `claude`, `hooks`, `zshenv`,
  `zprofile`, `zshrc`, `gitconfig` and `ssh/config`, among others
  ([`sandbox-grants.md`](sandbox-grants.md#files-that-start-outside-the-sandbox)). So a session edits this
  fragment in the layer's source, and the layer's apply deploys it. Write each
  rule as `Edit(...)`: Claude Code matches no `Write(<path>)` rule, and `Edit` covers the Write tool.
  The merge joins the base's rules and the fragment's, base first, a rule both declare kept once, and
  the join replaces the live list. So list only this domain's own rules here. A fragment that declares no
  deny list gets the base's rules followed by the live file's, so no rule a machine held is lost.
- **A deny value that cannot be meant is dropped.** `sandbox.filesystem.denyRead`,
  `sandbox.filesystem.denyWrite` and `permissions.deny` count only as a list of text entries, none of
  them blank, `null` or `<no value>`, and `sandbox` and `sandbox.filesystem` never as `null`. Any other
  value is dropped with one line on stderr that names the key, and the live denies stand. An empty list
  `[]` removes a list's live entries.
  A fragment that needs a path inside one of the lock's folders declares it in
  `sandbox.filesystem.allowRead`, or in the managed settings where they set
  `allowManagedReadPathsOnly`. Name the path itself. An `allowRead` entry that is one of the places,
  or a folder above one, counts as cancelling the lock there. `sandbox-lock status` says so.
  A listed socket has no quiet exception: it is one of the places. Two listed paths are links
  (`io.systemd.Shutdown` to `io.systemd.Login`, `io.systemd.MachineImage` to `io.systemd.Machine`).
  The sandbox re-opens a socket only for an `allowRead` entry that names it exactly. A folder above it
  does not. Both this and the next sentence are by the public source of sandbox-runtime 0.0.74, not tried. Re-opening either target takes an
  entry for the target and one for its link, because the mask through the link lands on the target.
  `status` answers `cancelled` for a folder above a socket, or for one of the two names, all the same.
  The lock needs a sandbox that is on. `status` also names `sandbox.enabled` false, or set in neither
  the user nor the managed settings. It names a value that is neither true nor false. A quoted
  `"true"` or `"false"` in the managed settings counts as that boolean. It also names
  `sandbox.filesystem.disabled` true or a quoted `"true"`. It does not read a project's or
  a launch's own settings, and one of those may turn the sandbox on.
- **`sandbox.filesystem.denyRead` is joined with the base's too.** The base hides folders and system
  service sockets from every sandboxed command (the sandbox lock), listed as data in
  `home/.chezmoitemplates/sandbox-lock.linux`. A listed socket that does not exist when a command starts is
  skipped (seen on Claude Code 2.1.357, Linux). One that appears or is made again during a command may
  not be hidden from it (by the public source of sandbox-runtime 0.0.74, not tried).
  A fragment's own `denyRead` joins that list, base first, an entry both declare kept once. The join
  replaces the live array. List only this domain's own entries (live data, snapshots), never the base's.
  A fragment that fails, or that declares no `denyRead` list, gets the base's entries followed by the
  live file's. So no path the domain had hidden opens. A fragment that stops declaring the list
  therefore hides its old paths until each is deleted from the live file.
  A fragment can no longer drop a base entry by declaring a list. The person takes the lock out with
  `sandbox-lock off`; an apply after that leaves the base's entries out and keeps the fragment's.
  macOS has none of the base's entries.
- **Never declare `permissions.allow`** (the app appends to it as permissions are granted; declaring
  it would discard them) **or `model`** (an enforced default belongs in the machine's managed
  settings).
- **`ensureAllow`** lists permission rules every machine of the domain should allow. Each one
  missing from `permissions.allow` is appended; nothing there is removed or reordered, so the
  app's own grants survive. Dropping a rule from the list does not remove it from a live file.
- **Hook lists are joined, then replace the live list.** For every hook event that the base or the
  fragment declares, the two lists are joined. The base declares `PreToolUse` and `SubagentStart`,
  and no event where `claudeHooks` is `false`. The join puts the
  base first and keeps a duplicate entry once. The result REPLACES that event's list in
  `~/.claude/settings.json`. A hook a machine has only in its live file for such an event, added by
  hand or by other tooling, is removed on the next apply, so a layer must declare in its fragment
  every hook it relies on for those events. An event neither declares is left as the live file has it.
- **`retiredHooks`** lists hook script names to remove from every event: the merge can only add, so
  a hook dropped from `declared` would otherwise keep firing. It is applied after the base's block,
  so it also removes a base hook that it names. **A machine that may not run Claude Code hooks** (a
  managed work machine) sets `claudeHooks = false` in its chezmoi data instead. That covers every
  base hook. Its fragment declares no hook, and lists in `retiredHooks` each one it declared before.
  That matters because an event that no layer declares is left as the live file has it.
- **`retiredEnv`** lists `env` keys to remove from the live file, for a key the fragment once
  declared and has dropped: the merge can only add, so a dropped key would otherwise stay set on
  every machine an earlier apply reached. A key that a layer still declares (the base, the
  fragment) is kept with its declared value, so this list cannot strip
  the base's own `env`. A background session keeps a removed key until the Claude daemon restarts
  and the session is launched fresh. Its own next start inherits the daemon's old environment. The
  apply prints the step (the env-change lines, above).
- Managed settings (`/etc/claude-code/managed-settings.json`, or the macOS equivalent) outrank this
  file; a key they enforce cannot be changed from here.
- **No fragment stops the merge.** A fragment can't be used where it fails, or prints anything but
  exactly one JSON object. Nor can it where a key has a type that the merge can't use, or where the
  merge fails with it. The types are listed at `SHAPES` in `home/dot_claude/modify_settings.json.tmpl`: the
  hooks, the lists of allow rules and sandbox grants, `ensureAllow`, `retiredHooks` and `retiredEnv`.
  Such a fragment is skipped with a warning that names the key, never a value; the base's
  block still applies. The live grant arrays, denies and hooks stay, joined with the base's. One kind
  of live hook gives way: one that runs a program that the base hooks in the same event. The base's
  own hooks stand there, and stderr names the event and program of a removed hook that differs. While
  the fragment fails, its own `retiredHooks` list isn't applied.

The base's apply runs this fragment, so after the private layer changes it, re-apply the base's
target: `chezmoi apply ~/.claude/settings.json`.

### Usage throttles: read `claude-usage-override`

A hook or tool the private layer ships that slows down, advises or refuses work as usage climbs
should consult `claude-usage-override status` before acting, as the base's request queue does: exit
0 means a temporary override is active, and the throttle stands down until the time the line names.
Any other exit, or a reader that cannot run, means not active. The file it reads,
`${XDG_STATE_HOME:-~/.local/state}/claude-usage/override`, is set by the person who owns the
subscription with `claude-usage-override set`; a private layer supplies nothing for it.

### Skills: `~/.dotlocal/skills/<skill>.md`

Some base skills end by pointing at a fragment with this domain's specifics (its hosts, layout,
incidents). Currently: `brew-and-brewfiles`, `canonical-takeover`, `claude-config-layers`,
`cross-platform-tooling`, `dotfiles-layout-and-bootstrap`, `dotfiles-update`, `fault-isolation`,
`fleet-messaging`, `handing-over-work`, `naming-build-tasks`, `overlay-doctor`,
`parking-and-handoff`,
`register-standard`, `seam-review`, `spellcheck-standard`, `vetting-tooling`, `visual-baselines`,
`working-in-worktrees`. A missing
fragment means the generic skill stands alone. Write it as plain
markdown that completes the skill; do not restate it. Leave a skill out on one machine with
`skipSkills`.

### Skill pages have a limit: `.skill-page-limits`

A `SKILL.md` loads whole each time its skill opens, so the base refuses one over 14,000 bytes, front
matter included. A layer can hold its own pages to the same rule, from its commit hook or a test:

```sh
b=$(chezmoi git -- rev-parse --show-toplevel) && python3 "$b/setup/skill-page-check" <the layer's checkout>
```

The tool reads every `SKILL.md` in the checkout's index. It exits 0 when each one is within its
limit, 1 with a line for each finding, and 2 when it cannot check the folder. It measures the files
in the working tree, and a template as written. Name the checkout by its root.

A page that is already longer goes in `setup/.skill-page-limits`, one line `<path> <bytes>` each, the path
from the checkout's root. That figure is then its limit. The file may also lie at the checkout's root. With a file in both, the one in `setup/` counts, and the other is refused.
The list only shrinks. A line is refused when its page is gone or within 14,000 bytes. A figure above
its page's size is refused until it is lowered. chezmoi deploys no file whose name starts with a dot, so
the list needs no ignore line.

### Skills from other repositories

A skill can be installed from a repository rather than written here, pinned to a tag so it cannot
change unreviewed. There are two lists, one per layer, and they work the same way:

| List | Fetched by | Holds |
| --- | --- | --- |
| `skill_externals` in the base's `.chezmoidata.yaml` | chezmoi, as a release archive from public GitHub, held to the row's `sha256` and checked by `run_onchange_after_verify-skill-externals.sh` | public third-party skills every machine gets |
| `~/.dotlocal/skill-externals.yaml` | `skill-externals-sync`, with plain git and this machine's own credentials | the domain's own skills, private repositories included |

The private list uses the same fields, without `sha256`. It also takes `url` and `ref`, for a repository
that is not on GitHub or a tag not named `v<version>`:

```yaml
skill_externals:
  - name: team-runbook              # must equal SKILL.md's `name:`; also the directory name
    repo: my-org/team-skills        # -> https://github.com/my-org/team-skills.git
    version: "1.4.0"                # -> tag v1.4.0; checked against SKILL.md's `version:` if present
    subtree: skills/team-runbook    # the directory holding SKILL.md ("" for the repository root)
  - name: other-skill
    url: https://git.example.com/team/other.git
    ref: release-2026-09
    subtree: ""
```

What `skill-externals-sync` does, per entry:

- installs the subtree into `~/.claude/skills/<name>`, staged and swapped so a session never sees a
  half-copied skill, and records it in `~/.local/state/skill-externals/installed.tsv`;
- does not fetch again while the recorded url and ref match, so it costs no network on an ordinary
  apply;
- refuses, keeping whatever was installed before: a name that is not a plain skill name, a subtree
  outside the repository, a fetched tree with no `SKILL.md` at the subtree's root, a frontmatter
  `name` that differs from the entry, a frontmatter `version` that contradicts the pin, and any
  existing `~/.claude/skills/<name>` it did not install (a base skill or a public external is never
  overwritten);
- uninstalls a skill removed from the list, and only skills it recorded;
- treats an unreadable list as an error and changes nothing, rather than as an empty list.

One failed entry never stops the others or fails the apply. It runs after every base apply; because
the private layer applies after the base, the overlay also re-runs it when its list changes
(`run_onchange_after_sync-skill-externals.sh.tmpl` in the skeleton). Run it by hand with
`skill-externals-sync`, and `skill-externals-sync --status` lists what it installed.

### Third-party archives

An apply of the base downloads four archives: oh-my-zsh, its nx-completion plugin, tmux's plugin
manager, and the public skill above. `.chezmoidata.yaml` pins each to one version and to the SHA-256 of
its archive (`external_archives` and `skill_externals`). chezmoi installs no archive that differs,
whether the download or the copy in its cache changed. A pin that names a branch, or has no whole
checksum, stops the apply before it writes anything.

**When a checksum fails, or chezmoi can't use its cache.** The apply from a terminal stops with exit status 1
and one of these lines:

```text
chezmoi: .oh-my-zsh: SHA256 mismatch: expected <the pin's sum>, got <another sum>
chezmoi: rename <a temporary file> <a path in ~/.cache/chezmoi/external>: file exists
chezmoi: mkdir <home>/.cache/chezmoi/external: file exists
chezmoi: open <a path in ~/.cache/chezmoi/external>: permission denied
```

No target was changed, and no apply script ran. `chezmoi diff` and `status` stop the same way. In a session,
a refused write to that folder is the deny and no sign
([`sandbox-grants.md`](sandbox-grants.md#chezmois-folder)).

**Each line can mean that something changed chezmoi's cache, `~/.cache/chezmoi`.** Report it to the machine's
owner first. The other causes of a mismatch are a wrong sum in the source, and another archive from the
server.

Then move the cache aside from a terminal, and run the same apply again. It downloads each archive afresh:

```sh
mv ~/.cache/chezmoi ~/.cache/chezmoi-refused-$(date +%s)
```

This deletes nothing. The moved folder is the evidence. It holds the private layer's cache too, so that
layer's next apply also downloads its archives again. To undo it, move the new `~/.cache/chezmoi` away and
give the old folder its name back.

Keep the target in `~/.cache`. That folder can be a filesystem of its own. A move out of it then copies the
files and deletes them after, and it fails halfway where a folder can't be written. But sessions can write in
`~/.cache`, so they could change the evidence. Let somebody look at it before other sessions go on.

- **The apply works:** the sum in the source is right, and the server sends the right archive now. The fault
  was in the cache. Something changed it, or the server sent another archive earlier.
- **It says "SHA256 mismatch" again:** no cache is the cause. Either the sum in the source is wrong, or the
  server sends another archive than the one that was pinned. Never change the sum to make it pass. First
  compare the archive with a Git checkout of the pinned version.

**When a download fails,** as without a network, the apply also stops before it changes anything. `file exists`
or `permission denied` with a path in `~/.cache/chezmoi` is no failed download: see above.
`--exclude=externals` doesn't get past it. An archive that is in the cache is not downloaded again.

**When a newer version is out.** Each apply prints a line for each pin that is behind, with the page that
compares the two versions. A skill's release shows at once, when it is newer than the pin. A commit shows
when it is 30 days or more newer than the pinned one. A busy branch has a new commit at almost every
apply. To move a pin, in a checkout of the base:

```sh
python3 setup/external-pins bump oh-my-zsh
```

It downloads the newest version and writes the version, a commit's date and the checksum. Read the page it
prints before you commit. For a skill, read the new skill text too.

**A layer with a `.chezmoiexternal` file of its own** gives each entry a fixed version and a
`checksum.sha256`. The base checks only its own entries.

## Tool configuration: `~/.config/<tool>/`

Some base tools read a per-machine file that only the domain can write, because it names the
domain's paths, sessions or credentials. Each tool works, or says plainly what it lacks, when its
file is absent. The private layer deploys the files that hold no secret; a file holding a key is
written by the owner (`chmod 600`) and never committed.

| File | Read by | Holds | Without it |
| --- | --- | --- | --- |
| `~/.config/dotfiles/alert` | `tests/apply-suites.py`, `fleet-canonicals resume-at` and `serve-requests` (a session snapshot that stopped; ended after 30 s) | an executable, run with one argument, the message: it tells the machine's owner. It exits 0 once the alert is out. It exits 3 when no phone alert went out and it tried the notice on this machine's screen. The caller's log then says so, and the caller doesn't call it again. The nightly run waits up to 5 minutes for it. Any other exit or a longer run is not delivered, and on Linux `nightly-ended` then calls it again | nothing is sent; the log or status file still holds the result |
| `~/.config/dotfiles/nightly-busy` | `tests/apply-suites.py nightly` | an executable, run with no arguments: what else is loading the machine, one line per item of work and exit 0 (busy), or exit 1 (idle); anything else is "cannot tell" and never holds the run. The nightly run waits, at most an hour, while it answers busy, and records what it names during the run in `nightly-audit.last` and the alert | the nightly run starts at once and notes nothing |
| `~/.config/fleet-canonicals/config` | `fleet-canonicals`, `fleet-slot` | `key = value` lines: `slot-arbiter` (`fleet-slot`: who may grant the timing slot, a list; unset, `director-canonical` once the fleet record declares it for this machine; empty, or unset with no director declared, means no arbiter: first come, first served), `unlanded-limit` (`fleet-readout unlanded`: a seat with more branches waiting to land, not counting those another one contains, is marked; default 2), `handoffs` (where `place` puts staged handoffs), `handoffs-search` (the tree searched for a placed copy), `handoffs-repo` (the checkout that holds the handoffs; set it, since only the key protects against a repository planted in `handoffs-search`), `hub` (the session that places), `place-commit` (`true` commits placed handoffs in the repository holding the directory), `autostart-default` (`true` or `false`: whether a bare `up` starts a canonical whose fleet-record entry sets no `canonicalAutostart`; unset means `true`, so a machine that sets nothing starts every one), `remote-control` (`true` launches every canonical with `--remote-control <name>`; a canonical's `canonicalRemoteControl` overrides it), `stage-check` (an executable `stage` runs on each draft; non-zero refuses it), and the request queue's keys, among them `request-any` (requesters who may request any canonical's action), `person-name` (the human's name, and a layer must set it for `idle set` and `land waits` to refuse `waits on <name>`: they refuse a wait that names it with fewer than two other words; unset, no name is taken for the human's), `idle-wake-seats` (the seats whose `fleet-wait` names idle and blocked seats; unset, the director; empty, none), `idle-wake-minutes` (20) and `blocked-wake-minutes` (5), `never-touch` (canonicals the queue never acts on; by default the hub seat) and `allow-self-refresh` (`true` serves a seat's request for its own refresh; by default `false`), all listed with their defaults in `fleet-sessions.md` ("Letting a coordinating seat refresh itself" sets the last two) | sessions launch and close as usual; `place` refuses and `status` skips its unplaced-handoff check |
| `~/.config/fleet-machine/profile.toml` (or `$FLEET_MACHINE_PROFILE`) | `loop-time curve` | what is true of this one machine for timing measurements, as TOML with `schema = 1`: `[guards]` (`locks`, directories with a pid file, and `queues`, directories of waiting work, each `{ name, path }`; a held guard keeps a curve's quiet wait going, and one still held at its timeout ends it, exit 4), `[power] keep-awake` (macOS: run under `caffeinate -i`) and `[figures."PROJECT/LOOP"]` (`knee`, `ceiling`, `curve`, `base`: measured figures; `loop-time report --curve ID --profile-stanza` prints the table, to be committed to the layer's source, never written on the machine). Resources such as CPU count are read live, never stored. `loop-time --help` has the schema | `curve` uses the machine's resources alone; a profile with an unknown key or a missing field exits 2 naming it |
| `~/.config/hc-status/keys` | `hc-status`, `alert-digest` | one `<project label> <read-only API key>` line per Healthchecks project; a secret, owner-written | `hc-status` names the path and format and lists nothing |
| `~/.config/ntfy-inbox/topics`, `~/.config/ntfy-inbox/token` | `ntfy-inbox`, `alert-digest` | the topics to keep, one per line (an optional `server https://host` line replaces `ntfy.sh`); an optional access token, a secret, refused unless `chmod 600` | `ntfy-inbox` refuses to run, naming the path to create |
| `~/.config/sops-key-loader/age-key.cred` (or `$SOPS_KEY_LOADER_CREDENTIAL`) | `sops-key-loader`, on Linux where chezmoi data sets `miseActive = true` and not `sopsSecrets = false` | the machine's SOPS age key as a `systemd-creds` user credential, made by the owner with `systemd-creds --user --name=sops-age-key encrypt - <path>` (another name goes in `$SOPS_KEY_LOADER_CREDENTIAL_NAME`); a secret, never committed. The key is decrypted to the file `SOPS_AGE_KEY_FILE` names, which must lie inside `$XDG_RUNTIME_DIR`, so that variable must reach both the shell and the systemd user environment | the loader exits 1 naming the path, and no key file exists |

`fleet-canonicals` also reads the repository manifest's `canonical*` keys (see "The repository
manifest" below), which say which sessions exist and which machines run them. Each key of its config
has an environment variable that overrides it for one run (`fleet-canonicals --help`). `alert-digest`
is meant for a Claude Code hook the private layer declares in its settings fragment; where hooks are
not permitted it can be run by hand.

Where the manifest gives a seat `canonicalRole: director`, every launch's first prompt shows
`standing-stops.md` from that seat's request folder. Where the text is too long for the prompt, the
prompt gives its path. No layer deploys the file: the director writes it (`fleet-sessions.md`, "The
standing stops").

## Session launches: `~/.dotlocal/fleet-canonicals/launch.env`

A session `fleet-canonicals` starts is handed to Claude Code's background daemon, which keeps the
environment of whatever first started it. When the request runner's LaunchAgent starts it, that
environment has no shell behind it, so a variable the domain's `zshenv` sets never reaches the
sessions. A domain that needs variables in every launched session (a key command, a setting for a
decrypter) lists them in this fragment, and `fleet-canonicals` exports them into the environment it
starts `claude` in, for `up`, `refresh` and `resume` (its wake and its fork alike). The tool reads
the file at each launch, so there is no plist to reload, whether it runs from a terminal or from
the LaunchAgent. The variables reach sessions through the daemon, though: a launch that starts the
daemon gives it these variables, while a daemon already running keeps the environment it started
with, so a change reaches sessions once the daemon has been stopped and a launch has started it again.

```text
# ~/.dotlocal/fleet-canonicals/launch.env
EXAMPLE_KEY_CMD=/usr/bin/some-reader --item example
EXAMPLE_SETTING=false
```

One `KEY=VALUE` per line; blank lines and lines starting with `#` are ignored. The key is a shell
variable name; the value is everything after the first `=`, taken literally: the file is never
sourced, so quotes stay in the value and nothing is expanded. A line of any other shape refuses the
launch, naming the file and the line, rather than starting a session with part of its environment.
The file is read only when `SSH_CONNECTION` is unset, so a launch from an SSH login gets none of
it. On macOS such a launch is refused outright: an SSH login cannot read the login Keychain, and a
daemon it started would pass that on to every session after it. A macOS launch is also refused
unless `launchctl managername` prints `Aqua`, which catches a tmux pane in the Background session
that carries no `SSH_CONNECTION` (`FLEET_MANAGERNAME_CMD=`, set empty, turns that check off for one
run). `FLEET_LAUNCH_ENV` names another
file for one run. Without the file nothing is exported and launches are unchanged. The base never
writes it. `fleet-canonicals up --dry-run` names the file and how many variables it would export.

## A seat's MCP server file: `canonicalMcpConfig`

A domain may give one seat a tool server of its own. It names the server's file in that seat's entry of the fleet
record. The base writes neither. The file has one of two places:

```yaml
canonicalMcpConfig: claude/seats/example-mcp.json               # ~/.dotlocal/claude/seats/example-mcp.json
canonicalMcpConfig: /usr/local/lib/example-server/server.json   # installed as root
```

- **`claude/seats/<name>.json`** is the private layer's own file, under `~/.dotlocal`
  (`FLEET_SEAT_SETTINGS_ROOT` names another root), so an apply puts it there. It must be a regular file, with no
  symbolic link on it below that root. Whoever can write it chooses what the seat runs, as with the seat's launch
  settings in the same folder.
- **A path under `/usr/local/lib/`** is for a file only root may change, such as a server that reads a secret of
  its own. The file and every folder above it must be root's, not writable by group or others, and no symbolic
  link. The domain installs it as root.

Either file must be readable JSON with an `mcpServers` object. Install the file first, then add the line: a start
without the file is refused. A `fleet-decl` older than the first form refuses it, so apply the base before a
record uses it. Start the seat with `up` or `refresh` the first time. `fleet-sessions.md` ("A seat's own MCP
server") has the rules. The file is what Claude Code's `--mcp-config` reads. It must hold no secret, since the
seat can read it.

## Context budget: `~/.dotlocal/context-budget`

`context-footprint` measures the context a Claude Code session loads before it does any work and compares it
with a token budget. The base's default is 25000; a domain with a different target declares it in
`~/.dotlocal/context-budget`, a fragment file like the others in this page, because the number is
the domain's policy rather than a path or a credential (which is what `~/.config/<tool>/` holds).

The file holds one positive integer of tokens. Blank lines and `#` comments are ignored.

```text
# ~/.dotlocal/context-budget
40000
```

Precedence, highest first: the environment variable `CONTEXT_BUDGET_TOKENS` (for one run), the file,
the default. A file that is empty, or whose first value is not a positive integer, is reported on
stderr and the default is used; the tool does not guess. Without the file the default applies.
Check it with `context-footprint --no-delta`: the `budget` row shows the value in force.

## mise's miserc: `~/.dotlocal/mise/miserc.extra.toml`

mise reads a few settings before any configuration file, so it honors them only from its "miserc",
`miserc.toml` in its configuration directory (`$MISE_CONFIG_DIR`, else `$XDG_CONFIG_HOME/mise`), as
top-level keys, or from the environment; set in a `conf.d/` drop-in, or under `[settings]`, they are
reported by `mise settings get` and do nothing. Where chezmoi data sets `miseActive`, the base's
`mise-fleet-trust` writes that file at every apply: `ignored_config_paths` and `ceiling_paths`, built
from the repository manifest's `miseTrust` projects, then this fragment, copied verbatim. A fragment
that sets either list is refused (the apply step exits 2 and the old file stays), because the tool
owns them; ignore more paths through a project's `miseIgnore:` instead. Without the fragment the
miserc holds the two lists only. The file's changes reach the miserc through the trigger below
("Triggers").

```toml
# ~/.dotlocal/mise/miserc.extra.toml
override_tool_versions_filenames = ["none"]
```

## A private registry's token: `~/.dotlocal/wt-bootstrap/registry-env`

For a domain where only a command run with a named mise environment (`MISE_ENV=<name>`, which loads
mise's `config.<name>.toml`) gets a package registry's read token. `wt-bootstrap`, which installs a
new worktree's dependencies, then asks for it, for the installs that need it. The path is
`$WT_BOOTSTRAP_REGISTRY_ENV`, else the file above. One entry per line, three fields separated by
spaces or tabs; blank lines and `#` comments are ignored:

```text
# <mise environment> <registry host> <token variable>
example registry.example.test EXAMPLE_REGISTRY_TOKEN
```

Without the file, or with no entry, nothing changes. Any other line stops `wt-bootstrap` with a
message, before anything installs: a wrong number of fields, an environment name outside letters,
digits, `.`, `_` and `-`, a host that is not a bare host name, or a name no variable can have.

**Which install is asked for.** The one whose own lockfile holds a URL on the host, as `://host/` or
`://host:port/` (letter case ignored): `package-lock.json` (or `npm-shrinkwrap.json`),
`pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `uv.lock`. Only that install gets `MISE_ENV`, added to the
caller's own if set. A lockfile that matches entries of two environments is refused. Two cases are
not detected, and such an install runs as it would without the file:

- a binary `bun.lockb`, which is said in one line;
- a lockfile that records no URL for a registry's packages: yarn berry records none, and pnpm omits a
  tarball URL of the registry's standard form. Nothing is said.

**What it needs.** The install runs as mise's shim by its full path (`$DOTFILES_MISE_SHIMS`, else
`${MISE_DATA_DIR:-~/.local/share/mise}/shims`), because a plain command gets no environment inside a
program that mise started. Before it, the variable must be non-empty: already so in the caller, or so
under `mise -C / x`. The check therefore reads mise's global configuration only, so keep
`config.<name>.toml` there, not in a project or a parent directory of one. A missing shim, a missing
`mise` or no value stops the run, nothing installed. mise's own message is not shown by the check,
because it can quote a line of the token file. The value is never read into the script.

**The token is inherited.** Everything the install starts gets it, a dependency's install scripts
included. That is accepted for now.

## Task-name allowances: `~/.dotlocal/lint-tasknames/allowances.toml`

`lint-tasknames` warns about a task name outside the shared vocabulary. A domain that has a project
whose names an upstream tool dictates (a wrapper whose recipes copy the wrapped tool's subcommands)
lists them here, so they show as INFO instead of WARN. The path is `$LINT_TASKNAMES_ALLOWANCES`, else
the file above; with neither there are no allowances, and the run header says so. A path named by the
variable that does not exist is exit 2. The file is one place for the whole set, so a reader sees every
allowance with one `cat`; a project's repository carries none.

```toml
# ~/.dotlocal/lint-tasknames/allowances.toml
[[allowance]]
repo    = "example-project"        # the manifest's project name: the same on every machine
path    = "tools/justfile"         # optional: the build file the names live in, relative to the repository
mirror  = "example-tool"           # the upstream tool whose subcommands the names copy
surface = "example-tool --help"    # the mirrored tool itself, from PATH, printing every claimed name
names   = ["apply", "diff"]        # non-empty
reason  = "the recipes wrap example-tool one for one"
```

Unknown keys, a missing or empty `surface`, empty `names` and a wrong type are exit 2, naming the
allowance and the key: an allowance with nothing to run is refused by construction. So is a `surface`
whose first word contains a slash (a repository's own script cannot vouch for its own names) or is not
equal to `mirror` (the build tool being linted cannot verify itself), and a `path` that is absolute,
holds `..` or is not normalized (`./x`, `a//b`, a trailing slash). `path` is the build file's real
on-disk name, from a directory listing; for Nx it is always `nx.json`, because Nx has no build file
per project.

An allowance never lowers an ERROR (a colon, a misused `check`/`verify`/`validate`). One that names no
current task is reported as stale at WARN, so it fails only under `--strict`; the stale check is
skipped when a reader errored or the run started in a subdirectory, because the task list is then
incomplete. A `--fleet` run also reports an allowance whose repository the fleet lacks (not in the
manifest, tagged `upstream` or missing on disk) as a stale WARN, and `--strict` makes it fail.

Under `--strict`, and only then, each allowance for the repository being linted has its `surface`
run in that repository's top directory: no shell, stdin closed, `NO_COLOR=1`, a 10 second timeout and a
1 MiB cap on output, the process group killed at either. ANSI escapes are stripped, and every claimed
name must appear in stdout or stderr as a whole word (`apply` does not match `apply-yolo`). A name
missing, a nonzero exit, a timeout, an overrun or a missing command is an ERROR naming the allowance;
the header says `surfaces run (--strict)`, or `surfaces NOT run` without it. **The residual:** a name
that merely appears in the tool's prose passes, so the surface proves the tool exists and mentions
the name, not that it is a subcommand. The writer's review of each allowance remains the control.
`LINT_TASKNAMES_SURFACE_TIMEOUT` and `LINT_TASKNAMES_SURFACE_MAX_BYTES` override the bounds (a value
that is not a positive number is exit 2).

A repository is identified by its manifest project name (`mani.yaml`, the key under `projects:`),
looked up from the manifest at `$LINT_TASKNAMES_MANIFEST` (exit 2 if it names a missing file), else
`~/Devel/mani.yaml`, or the one named to `--fleet`. The run's repository is its git top level, and a
linked worktree is matched through its main checkout, so a worktree or a subdirectory gets the same
allowances as the checkout; worktree directories (`.worktrees`, `.claude/worktrees`) are never
linted as part of the main checkout. A repository with no manifest entry, a manifest that cannot be
read, or two keys sharing its path gets no allowances, and the header says which. An entry the
manifest reader cannot parse is exit 2, naming the line, rather than being attributed to a neighbor.

## mise checks: `~/.dotlocal/mise/required-files`

Where mise is active (the base's drop-in `~/.config/mise/conf.d/10-base.toml` is deployed, which the
`miseActive` data value decides), every apply runs `tests/test-mise-installed.py`: the installed mise
resolves a pin, refuses an untrusted config and ignores a dependency's config, and no age key sits at
a default key path. Where the base's SOPS drop-in is also deployed (`sopsSecrets`), mise decrypts
through the external `sops`, and a SOPS file encrypted to a throwaway post-quantum key decrypts. A domain whose machines need files
of their own for mise to work (an encrypted file its drop-in loads, say) lists them here, and the
suite fails, and with it the apply, while one is missing.

The file holds one path per line, absolute or starting `~/`. Blank lines and `#` comments are
ignored.

```text
# ~/.dotlocal/mise/required-files
~/.config/example/token.sops.json
```

A listed path that is missing or not a regular file fails the suite, naming the line; so does a
relative path, which names no one file. Without the file nothing is required. Where mise is not
active the whole suite is skipped, the list included.

## mise's strict setup

The base recommends five mise settings and turns none of them on: each domain decides for its own
machines, because each one makes something fail that otherwise works. A domain turns all five on
with one chezmoi data value, `miseStrict = true` (with `miseActive`), which deploys the base's drop-in
`~/.config/mise/conf.d/30-strict.toml`. Each setting, what it refuses, and why it is worth the
friction:

| Setting | With it on | Without it |
| --- | --- | --- |
| `auto_install = false` | a version is installed only by an explicit `mise install` | running a command whose pinned version is missing downloads and installs it, as a side effect, from wherever the tool's backend points |
| `not_found_system_fallback = false` | a pinned version that is not installed fails the command, naming the version | the command runs the next program of that name on `PATH`, a different version, silently |
| `paranoid`: `plugins` | installing a community plugin (`asdf:<name>`) is refused | community plugins, which run their own install scripts, install like vetted ones |
| `paranoid`: `provenance` | each install re-runs the backend's provenance checks (attestations, signatures) instead of trusting `mise.lock`'s record, and an install it cannot verify fails | an install mise cannot verify goes unchecked |
| `paranoid`: `env_files` | a file that `_.file` or `_.source` loads into the environment must be approved (`mise trust <file>`), and the approval is tied to its contents, so an edit undoes it | trusting a project's `mise.toml` trusts whatever its loaded files say, now and after any later edit |

`paranoid` is read only from global configuration (a file in mise's configuration directory counts;
a project's `mise.toml` does not, and mise warns that it ignores it there). Its fourth category,
`config`, which approves every configuration file by its contents, stays off: trust is granted per
project, as exact files.

**Before turning it on**, on each machine: run `mise install` in every project that pins a tool, so
nothing the projects need is missing on the first run; and approve each file a project loads with
`_.file` (`mise trust <file>`), in the same step as whatever writes that file. A tool that writes
such a file approves it in the same run, or every command in that project fails until someone does.

**The check.** Where the drop-in is deployed, every apply runs `tests/test-mise-strict.py`, and it
fails, and with it the apply, when a later drop-in of the domain's has set one of the five back, or
when one no longer behaves: a missing version must fail without falling back, an unapproved or edited
env file must be refused, and a community plugin must be refused. `provenance` is checked as a value
only, since it acts during a networked install. Each check runs beside a plant that must make it
fail. Run it by hand with `python3 tests/apply-suites.py run suite-mise-strict`. A domain that wants
fewer than all five does not turn `miseStrict` on, and sets the ones it wants in its own drop-in.

How a project's secrets reach its commands through mise, from either store a domain keeps them in:
[project-secrets.md](project-secrets.md).

## Worktrees

### `~/.dotlocal/worktrunk.toml`

`wt-config-gen` builds worktrunk's only config file from three sources: the base's `base.toml`, this
fragment, and each project's `worktrunk:` block in the manifest. Two rules, both checked: only
`base.toml` may hold top-level keys, so the fragment holds TABLES only; and no two sources may open
the same table, except a hook table (`[pre-start]`, `[post-switch]`, ...), which the generator merges
into one, refusing a hook name both sources define. The base ships one global hook,
`pre-start.copy-files` ([repository-layouts.md](repository-layouts.md#files-a-worktree-needs-that-git-does-not-carry)),
so that name is taken. The generated file is overwritten on every run; edit the sources. `WT_GEN_FRAGMENT`
points at another path.

**This layer must carry the trigger that re-runs `wt-config-gen`** when the manifest or this fragment
changes: [Triggers](#triggers-re-running-the-bases-mechanisms).

### `~/.dotlocal/worktree-cap`

The limits on new worktrees, in one line:

```text
packages=5 new-per-day=5 free-gib=150
```

`worktree-cap`, in worktrunk's `pre-switch` hook, refuses to create a worktree once a number is
reached. Nothing is made: no folder and no branch. The cap guards against accidents: it counts what
Git's own records say, and a session that alters them can make the count untrue.

- `packages`: the repository's linked worktrees that hold installed packages, which is a real,
  non-empty `node_modules`, `.venv` or `venv` directly in the worktree. A symbolic link does not
  count, and neither does the default branch's worktree. A worktree made less than 10 minutes ago
  counts whether or not it holds packages yet. So a batch of creations can't pass the limit while
  earlier installs still run. In a reftable repository Git's records do not say which branch a
  worktree is on, so the default branch's worktree counts there too.
- `new-per-day`: the linked worktrees made since local midnight.
- `free-gib`: the free space the filesystem that would hold the new worktree must still have.

A switch to an existing worktree always goes through. A new worktree for an existing branch counts as
a new one. A key left out sets no limit. Blank lines and lines that start with `#` are skipped.
Without the file, nothing is checked and nothing printed. A file that can't be read this way, or is
over 4096 characters long, refuses every creation and names itself.

Creations started at the same time are counted too. Each one leaves a claim until its worktree
exists, for 10 minutes at most. So a creation which then fails, such as `wt switch` to a branch that
does not exist, can count against the limits for that long. It never refuses a second try under the
same name. A claim dated ahead of the clock has ended. In a reftable repository a claim ends only when
the new worktree's `pre-start` hook runs, or after 10 minutes. Until then one creation counts twice.

A refusal gives the number of claims it counted. It lists the counted worktrees and the folders to delete
only where `packages` or `free-gib` is reached. `new-per-day` resets at midnight.

The claims are in `~/.local/state/worktree-cap/`, one file for each repository. The base lists the
folder for no sandboxed session to write. Do not add it to such a list. So a `wt` that creates a
worktree inside a sandbox is refused. It is also refused where the folder is a link or belongs to
another user.

The tool does not cover `wt switch --no-hooks`, a plain `git worktree add` or `fleet-repo`. It no
longer counts a worktree that was removed today. An install that first puts packages into a worktree
more than 10 minutes old is counted only from then on. It checks the free space of the repository's
own worktree folder, so a `worktree-path` or `--path` on another filesystem is not looked at.

### `~/.dotlocal/hooks/post-worktree-create`

`fleet-repo clone` (and so its old name `git-clone-worktree`) runs it, if it is executable, with the new worktree's absolute path. Advisory
only: its exit status is ignored, so it can report but never block a worktree's creation.

### `~/.dotlocal/hooks/post-clone`

`fleet-repo clone <project>` runs it, if it is executable, at the end of every run, fresh or
reconciling, in either layout, with the repository's absolute path (a standard clone's root, or a
bare container's directory) and the project's name. It is where this layer finishes a clone the base
cannot finish without naming private tooling, such as wiring the remotes the domain's convention
declares. It runs on every re-run, so it must be idempotent. **Not advisory:** a failing hook makes
`fleet-repo` exit 1, with the clone left in place. `clone --url` does not run it.

## Secret-scan allowances: `~/.dotlocal/git-secret-scan/<project>/`

`git-secret-scan`, the pre-commit and commit-msg hook in every repository, allows a finding that is not a secret
in two places the repository holds: a `gitleaks:allow` comment on the line, or the finding's
fingerprint in the repository's `.gitleaksignore`. A project that cannot carry that file (an
upstream clone, a client's repository, many worktrees of one) gets its allowances from the private
layer instead, one directory per project:

```text
# ~/.dotlocal/git-secret-scan/Devel/example-project/gitleaksignore
# fixtures copied from the vendor's documentation
tests/fixtures/sample.env:generic-api-key:3
```

The file is gitleaks' own `.gitleaksignore` format: one fingerprint per line, `#` comments. The
hook passes it to gitleaks with `--gitleaks-ignore-path` on both of its scans, and prints
`git-secret-scan: also allowing the fingerprints listed in <file>` on every run it applies to, so an
allowance is never silent. It adds to the repository's own `.gitleaksignore` and never replaces it:
measured on gitleaks 8.30.1, a scan given `-i <file>` still reads the scanned directory's
`.gitleaksignore`, from any working directory, and a path that does not exist is ignored. Only
fingerprints go in this file; a rule switched off for a path goes in `rule-allowances.json`, below.

**The key** (`<project>` above) is the path of the project's main worktree relative to `HOME`:
the repository's common git directory (`git rev-parse --git-common-dir`) without its final `/.git`,
both it and `HOME` resolved through symlinks. Every linked worktree shares that directory, so one
file covers all of them with no change to the repository. A main worktree outside `HOME` has no
file. This is a provisional choice over the `origin` remote's URL, for three reasons: it needs no
remote and no extra process (one `git rev-parse` call reads it with the other paths the hook needs);
a repository cannot claim another project's allowances by setting its own `remote.origin.url`; and
a path relative to `HOME` is the same on a Linux and a macOS machine laid out alike, so the private
layer can ship one file for both. The cost: moving or renaming the main checkout orphans its file,
which then allows nothing, so the scan refuses instead of passing. `lint-tasknames` keys its
allowances by the manifest's project name instead; the hook does not read the manifest, because it
runs on every commit in every repository, including ones the manifest does not list.

**What a fingerprint matches, measured on gitleaks 8.30.1.** A staged scan
(`gitleaks git --pre-commit --staged`) has no commit, so its fingerprints are `path:rule:line`,
not the `commit:path:rule:line` of a history scan, and gitleaks matches the three-part form. The
line number is part of it: inserting one line above the finding moves it to `line + 1`, and the
fingerprint stops matching. It does not name the secret: a different value later placed on the same
line of the same file, for the same rule, is still allowed. `--baseline-path` was the alternative
considered and is no better on either count: a baseline made from a redacted report stopped
matching after the same one-line drift, and also passed a different secret on the listed line. It
costs more besides: a JSON report to maintain instead of one line per finding, and a baseline written
without `--redact` stores the secret itself.

Without the file nothing changes: the repository's own allowances are the only ones. To check one,
stage the finding in any worktree of the project and run `git-secret-scan` there: the line naming the
file appears, and the listed finding no longer refuses.

### Rule allowances: `rule-allowances.json`

A fingerprint allows one finding on one line. Where a project holds many findings of one kind in
one place (sample keys in test fixtures, documented example tokens), the same directory may hold
`rule-allowances.json`: a JSON list of entries, each switching named gitleaks rules off in named
paths, for a stated reason.

```json
[
  {
    "rules": ["generic-api-key"],
    "paths": ["tests/fixtures/**", "docs/examples/*.md"],
    "reason": "sample keys copied from the vendor's documentation"
  }
]
```

JSON, not TOML, because the helper that reads it is a basic tool that must run on Python 3.9, which
has no TOML parser. Each entry needs all three keys and no others. `rules` is a non-empty list of
gitleaks rule ids (`gitleaks git --pre-commit --staged --verbose` prints a finding's `RuleID`);
`paths` a non-empty list of globs relative to the repository, where `*` is any run of characters
but `/`, `**` a whole segment matching any number of directories, `?` one character but `/`, and
everything else literal, so a glob matches a path whole; `reason` a non-empty string.

The hook refuses the commit, naming the entry, when an entry:

- lacks `rules`, `paths` or `reason`, or has one empty;
- names `all` (or `any`, `every`, `default`) or a rule id holding a wildcard;
- has a glob that could match the whole repository: one with no character but `*`, `?`, `/` and
  `.` (`*`, `**`, `**/*`, `**/*.*`, `.`, empty), an absolute one, one with an empty, `.` or `..`
  segment, `**` inside a segment, or `[`, `{`, `\` or `|`;
- carries any other key, a value regex (`regex`, `regexes`, `stopwords` and the like) above all:
  an allowance names rules and places, never values.

A file that is not a non-empty JSON list is refused too; to allow nothing, delete it.

**What it does.** The helper `~/.local/share/git-secret-scan/rule-allowances` writes, for that run
only, a config under `$TMPDIR` that extends the floor (`[extend] path = "<floor.toml>"`) and adds one
`[[allowlists]]` per entry with `targetRules` (the rules) and `paths` (each glob as an anchored
regular expression). The FLOOR scan uses it in place of the floor. The scan with the repository's own
`.gitleaks.toml` is unchanged, so a repository config that extends gitleaks' defaults
(`useDefault = true`) still finds the allowed rule there; such a repository has to allow its findings
in its own config. Every run the file applies to prints each active allowance on stderr, one line
each: `git-secret-scan: allowing rule <rules> in <paths> for <project>: <reason>`.

**One value can match two rules.** gitleaks reports every rule that matches. Measured on 8.30.1: an
age identity written after `key=` is found by both `age-secret-key` and
`generic-api-key`, so an allowance naming only the first still refuses it. Name every rule the
findings carry.

**The probe, and older gitleaks.** gitleaks 8.30.1 drops only the named rules' findings in those
paths: measured, the same rule outside the path and another rule inside it are both still found. A
gitleaks that ignored `targetRules` but read `paths` would switch EVERY rule off there. So before the
config is used, the helper plants, at a path each glob matches in a scratch directory, a fake secret
of a rule the entry does not name, runs `gitleaks dir` with the config, and refuses the allowances
unless each planted secret is still found. A planted path the floor itself skips (gitleaks' defaults
ignore images, lockfiles and the like everywhere) proves nothing and is not counted. A gitleaks that
ignores the whole `[[allowlists]]` table allows nothing; the probe passes and the scan refuses the
findings the allowance was meant for, which is safe. Which gitleaks releases behave which way was
**not measured**: only 8.30.1 was available. The probe was seen to refuse against a wrapper that
strips `targetRules` from the config, standing in for such a release. It costs one more gitleaks run
per commit, only where the file exists.

**Residual.** The checks stop the whole-repository shapes, not every broad one: `**/*.json` passes,
and so would a glob that happens to match most of a repository. The printed line and the `reason`
are what make a broad allowance visible; review the file as you would the code it exempts.

## The publish guard

`leak-guard` runs on every commit and push and passes everything until the domain says what to keep
out. Its four files under `~/.dotlocal/` (`git-leak-markers`, `git-leak-sensitive`,
`git-leak-policy`, `git-leak-allow`) are described in the
[skeleton README](../../overlay-skeleton/README.md#the-leak-guard). The skeleton has stubs for the first
two, and `overlay-doctor` fails a layer that has no pattern (check `leak-patterns`, under
[The checks every layer gets](#the-checks-every-layer-gets)). In short:

- **Markers** are identifiers that belong only in the domain's notes repository: its program ids
  (a register entry such as `ABC-0012`) and paths into that repository. Blocked everywhere except
  repositories whose manifest entry says `leakPolicy: notes` or `internal`.
- **Sensitive terms** are words that must not reach a public destination: internal hostnames,
  service names. Matched case-insensitively. Allowed in `private`, `notes` and `internal`
  repositories' commits; a `private` repository still cannot push them to a destination
  `git-leak-policy` does not declare private. Blocked everywhere else.

A person's name that must not be published is a sensitive term: add it as one more alternative, such
as `\bGiven Family\b`. The guard refuses it in an added line and in a commit message, at commit and
at a push to a public destination. It does not scan a commit's author line, or a line a commit leaves
unchanged. A changed line counts as added, so do not list a name the public repository already
carries. With no list, the guard says nothing about names.

Each pattern file holds ONE extended regex on its first non-comment line; put alternatives in it
with `|`. Write made-up lines for it in the layer's `LEAK-EXAMPLES`, which `overlay-doctor` runs through
the real guard. To try one line by hand:

```sh
printf 'a line that mentions build.internal.example.com\n' \
  | grep -Ei "$(grep -vE '^[[:space:]]*(#|$)' ~/.dotlocal/git-leak-sensitive | head -1)"
```

Then declare every repository's `leakPolicy` in the manifest and run `hook-doctor check`, which plants
the `probe-marker=` token from `git-leak-policy` to prove the guard refuses it.

## The repository manifest

`~/Devel/mani.yaml`, the domain's repository set and the declarations about each repository:
[`fleet-manifest.md`](fleet-manifest.md).

A seat's own text is its duties file: the file `canonicalDuties:` names, relative to the seat-settings
root, ten lines at most; longer standing context belongs in the repository's own context file or its
register. The base reads no notes-tool config (the old `kb` config under `~/.config/kb/`, with its `root`)
and no `KB_ROOT`, and it has no key for a seat's own record, no `kbDomain:` key and no `fleet-repo link` verb: a
layer that still carries any of them drops them (the changelog entry of 2026-12-18).

A project's own Claude Code settings, such as the extra directories its sessions may write, live in
one plain JSON file per project, in settings.json's own shape, which the project's entry points at:
`claudeLocalSettings: claude/projects/<project>.json`, relative to `~/.dotlocal`. Document each grant
beside the files (a README), not in them. `claude-project-settings validate` checks a file against
closed rules: only three keys may be declared, plus permission rules in a directory's file (below).
`sandbox.filesystem.allowWrite` takes `~/...` paths with
no globs, no `.` or `..` segments, and nothing under `~/.ssh`, `~/.gnupg` or `~/.claude`. A path
outside the home directory, such as a network share's mount, is accepted only at or under a root
the layer declares in `claude/write-roots`, relative to `~/.dotlocal`: one absolute directory per
line, `#` comments allowed. A root that is the filesystem root, the home directory or a parent of
it, under a protected directory, or not a plain absolute path fails every run, so a mistaken file
cannot widen what every project may be granted.
`sandbox.filesystem.denyWrite` takes the paths the sandbox may not write even where a grant covers
them, written `~/...` or absolute, with no globs, no `.` or `..` segments and no doubled slash; the
home, protected-directory and write-root rules do not apply, because a deny only narrows. Its use:
Claude Code protects `.git/hooks` and `.git/config` only in the repository a session starts in, so a
grant to write another repository's `.git` opens both, and the file that grants it denies them:

```json
{"sandbox": {"filesystem": {"allowWrite": ["~/Devel/other/.git"],
                            "denyWrite": ["~/Devel/other/.git/hooks", "~/Devel/other/.git/config"]}}}
```

A deny is a permission change like a grant, made with the same consent.
`sandbox.excludedCommands`, the commands that run outside the sandbox in that project, takes entries of
exactly the form `<command> *` (one plain command name, a space, a star), never a shell, interpreter
or wrapper, since excluding one would take every command written through it out of the sandbox.
Run it in the layer's commit gate. `apply` validates, then merges each file into the project's
`.claude/settings.local.json`: declared keys win, an array replaces the live one, every other key is kept. `check` reports drift.
The layer runs `apply` through its trigger (below); a sandboxed session cannot, because the sandbox
protects these files. A seat's file tools are denied them too, so it changes the declared file in the
layer's source.

**A session started in a subdirectory of a repository** (several long-running sessions sharing one
repository, each in its own directory) needs its settings in a different file. Claude Code
(v2.1.211 and later) reads `.claude/settings.local.json` at the repository ROOT for a session
started anywhere in the repository, and `.claude/settings.json` only from the session's starting
directory. So the entry maps each such directory, relative to the project's `path`, to its own file
under the same rules:

```yaml
claudeDirSettings:
  seats/review: claude/projects/<project>-review.json
```

`apply` merges each into `<directory>/.claude/settings.json` by the same rule. Each file is the
directory's complete declaration: the tool shares nothing between directories, so a grant every
directory needs is written in each file. Because `settings.json` is a name git commits by default,
the hosting repository must ignore `<directory>/.claude/settings.json`; the tool refuses one git
tracks. It also refuses a directory that is absolute, is the root (`.`), has a `.` or `..` segment,
or resolves outside the repository through a symlink, and skips one not on this machine.

**Under an admin-required sandbox these files grant nothing.** Where managed settings set
`sandbox.allowUnsandboxedCommands: false` or `sandbox.network.allowManagedDomainsOnly: true`, Claude
Code ignores every write, command and host grant (`allowWrite`, `excludedCommands`,
`allowedDomains`, `Edit(...)` allows, `additionalDirectories`) in a repository's
`.claude/settings.json` and `.claude/settings.local.json`; their deny rules still apply (Claude
Code's sandboxing page, "Repository settings under an admin-required sandbox", v2.1.285 and later).
On such a machine a seat's grants go in its launch file (`canonicalLaunchSettings`, passed with
`--settings`) and grants every seat needs in the user settings fragment; `claudeLocalSettings` and
`claudeDirSettings` remain for deny and permission rules. The 2026-11-30 entry
("sandbox grants on a machine with a managed policy") in
[`CHANGELOG-2026-11.md`](../../CHANGELOG-2026-11.md) has the steps.
[`sandbox-grants.md`](sandbox-grants.md) has the layers in full, and `sandbox-grants check` reports each such grant as `INERT` on a machine whose
sandbox is admin-required.

**The root's `settings.local.json` is shared.** Claude Code reads it for every session in the
repository and saves there a "Yes, and don't ask again" approval from any of them, so a rule one
session saves applies to all. This is Claude Code's rule, the same on every machine. So a
directory's grants go only in its own declared file, and the root's `claudeLocalSettings` holds only
what every session in the repository may have. In a project that declares `claudeDirSettings`,
`check` reports as drift every permission rule in the root's live `settings.local.json`, and any
`<directory>/.claude/settings.local.json` left over from before v2.1.211 (Claude Code still reads
one). A person resolves both from a terminal, since a seat's file tools are denied these files.
Resolve the first by declaring a rule a seat needs in that seat's own `claudeDirSettings` file and
removing each rule from the root's file; `apply` never removes one. A directory's file may hold
`permissions.allow`, `.ask` and `.deny` lists (`validate --seat` checks one by hand); an allow rule
that grants a whole tool (`Bash`, `Bash(*)`) or names a protected directory is refused, and the
root's file may hold none, because Claude Code saves approvals into the same arrays there. Each rule
declared is still a change to that session's permissions, approved by a person rule by rule.
Resolve the second by moving its sandbox grants into
the directory's declared file and deleting it. Skill `claude-config-layers` (§5a) has the rule, and
its `references/subdirectory-sessions.md` has the file table.

## The writing check: `.writing-standard` and the PostToolUse hook

The writing standard's limits ship as Vale rules (`~/.config/writing-standard/`). Two callers run
them, and each has a seam. Both only report; neither refuses anything.

- **`.writing-standard`, supplied by a repository.** A file at a repository's root that marks
  website copy, which the standard does not govern. `key: value` lines and `#` comments; the one key
  is `copy: <glob>`, repeatable. A glob is relative to the repository root and may use `**`; a glob
  without a slash matches the file name at any depth. `writing-lint` (and so the hook and a commit
  gate that runs `writing-lint --staged`) skips a file that matches. An unknown key is an error that
  names the line, so a mistyped key cannot switch the check off. With no such file nothing is skipped.
  The base's own `.githooks/pre-commit` runs `writing-lint --staged`; a repository that wants the
  same ships its own `.githooks/pre-commit` (run by `run-repo-gates`).
- **`claude-writing-hook`, declared by the private layer.** The base does not wire it. A layer that
  wants the report shown to a session right after it writes markdown lists it in its settings
  fragment (`settings-declared`, above) as a `PostToolUse` hook with matcher `Write|Edit|MultiEdit`
  and command `~/.local/bin/claude-writing-hook`. The base declares no `PostToolUse` hook, so the
  layer's list is the whole list for that event. On a machine that may not run Claude Code hooks,
  leave it out.

`WRITING_LINT_CONFIG` overrides the Vale config path (the suites use it). Without Vale installed,
`writing-lint` prints one line saying the check did not run, and the hook prints nothing.

## Mutant tests: `tests/mutants.map`

A mutant test replaces one piece of a tool's text in a copy and expects a suite to fail against it.
`mutant-text-check` reads a repository's `tests/mutants.map` and refuses a mutant whose text is gone
from its tool, without running a suite or a tool. Its `--help` has the line forms.

- **Supplied by a repository.** A private layer that keeps mutant tests ships its own map, and runs
  `mutant-text-check --root <its checkout>` from its own gate.
- **The scan.** A `*.py` or `*.sh` beside the map that defines a mutant helper needs a line, a form
  or `none <reason>`. A missing line fails the check. A helper is a function whose name holds
  `mutant`, or is `mutations` or `mutate` (a `test_` function never is), or a module-level `MUTANTS =`.
- **A list a function builds.** `list <function>.<name>` (`list mutations.cases`) reads a list
  literal assigned to `<name>` inside any `def` of that name, at any depth of the module, and any
  `+=` of a list literal to it there. A plain selector still means a module-level list.
- **A nested list of pairs.** `find={N[*].M}` takes item M of each inner tuple of field N, so an
  element `(what, [(old, new), ...], test)` gives one find text per pair, each checked as `count`
  says and named in a `STALE` or `AMBIGUOUS` line. Only `find=` takes it, once per template. An
  element the form cannot read (a nested field that is not a literal list, or an inner item too short)
  counts in `unread=`.
- **The unread count.** A line's `unread=N` counts the mutants the check cannot read, such as
  helper-built ones. A test file whose count differs from its lines' sum fails the check.
- **With no map** the check exits 2. A repository without mutant tests does not run it.

## Spelling (Neovim)

nvim's spell files are `~/.config/nvim/spell/private.utf-8.add` (the domain's words) and
`shared.utf-8.add` (the base's). `zg` adds a word to the private list, and `spell-capture` copies it
back into the private source so the next apply keeps it. The skeleton has a stub.

## Triggers: re-running the base's mechanisms

The base re-runs its generators and installers when ITS inputs change. An input this layer ships
reaches its deployed file on apply, and reaches what is generated from it only if the layer carries a
`run_onchange_` script whose rendered text changes with that input; an
`{{ include "<input>" | sha256sum }}` comment does that. A missing trigger is silent: the input is
applied and nothing downstream moves. `overlay-doctor` (Tier T) checks each row below.

| The layer ships | It carries | Example | |
| --- | --- | --- | --- |
| `Devel/mani.yaml.tmpl` (and `dot_dotlocal/worktrunk.toml`) | `run_onchange_after_generate-worktrunk-config.sh.tmpl`, hashing both | `overlay-skeleton/` | required |
| `dot_dotlocal/claude/executable_settings-declared` | `run_onchange_after_merge-claude-settings.sh.tmpl`, hashing it | `overlay-skeleton/` | required |
| the same fragment, declaring plugins | `run_onchange_after_install-claude-plugins.sh.tmpl`, calling the base's `install-claude-plugins` | `overlay-skeleton/opt-in/` | opt-in |
| `Devel/mani.yaml.tmpl`, declaring `claudeLocalSettings:` or `claudeDirSettings:`, and the files they point at | `run_onchange_after_apply-project-claude-settings.sh.tmpl`, hashing the manifest and every project file, and calling the base's `claude-project-settings` | `overlay-skeleton/opt-in/` | opt-in |
| `dot_dotlocal/skill-externals.yaml` | `run_onchange_after_sync-skill-externals.sh.tmpl`, hashing it | `overlay-skeleton/` | required |
| `Devel/mani.yaml.tmpl` declaring `miseTrust:`, or `dot_dotlocal/mise/miserc.extra.toml` | `run_onchange_after_trust-mise-configs.sh.tmpl`, hashing both and calling the base's `mise-fleet-trust`, rendered empty until the layer's own `miseActive` is true (chezmoi data is per instance, so set it with the base's) | `overlay-skeleton/opt-in/` | opt-in |
| `tests/commit-gate`, or `tests/run-all.sh`, or an `nx.json` with `tests/apply-suites.py` to run the suites through Nx | `run_onchange_install-test-gate.sh.tmpl`, calling the base's `install-test-gate` | `overlay-skeleton/opt-in/` | opt-in |

**A layer whose source files lie in a folder.** A `.chezmoiroot` file at the checkout's top can name a
folder, such as `home`, for all that chezmoi reads. The doctor judges such a layer by the same rules:

- It reads the layer's files from that folder, and finds a script beside them or in `.chezmoiscripts/`.
- `PRIVATE-REASONS`, `CHECKS-LEFT-OUT`, `LEAK-EXAMPLES` and `tests/` stay at the checkout's top.
- The doctor and the commit gate read `.chezmoiroot` as chezmoi does. The whole file, without the space
  at its ends, is one path. An empty one, an absolute one and one with `..` are refused.
- `.chezmoiignore` names a script in `.chezmoiscripts/` with that folder, such as `.chezmoiscripts/x.sh`.

The commit gate needs two things from the layer's `install-test-gate` script, and the skeleton's example
has both:

- It gives the checkout's top, `{{ .chezmoi.workingTree }}`. For a folder inside the checkout,
  `install-test-gate` ends with 1 and installs nothing.
- Its `--paths` pattern names the folder. While the pattern matches no tracked file there, the hook
  refuses each commit.

**What the commit gate runs.** An executable `tests/commit-gate`, run alone when the layer has one,
may run less than every suite; keep the full run in the layer's land gate. A `commit-gate` that cannot
run is said in one line and the full run takes its place; with no full run, the commit is refused.
The gate can keep its own `tests/coverage.map` (the form is in the base's). It runs `suite-map check`
first, then `suite-map suites-for -- <path>...` for the changed paths, and runs every suite on any
status but 0, from either command. The map should claim itself in a `core` line
(`core tests/coverage.map`), so that a change to it runs every suite: a commit that deletes a file
together with its line cannot be judged otherwise. Its suites are those git's index lists, so add a
new one before its line passes. `check` does not find a suite that reads a file at
the root or in `tests/` without claiming it. Without `commit-gate`, the hook runs the suites as the
table says.

**The paths a commit gate reads.** The hook clears git's variables, so a plain `git diff --cached`
shows the repository's index, which is not what `git commit -a` or `git commit <path>` commits. The
hook names the commit's index in `TEST_GATE_INDEX_FILE`, and the reading line is
`GIT_INDEX_FILE="$TEST_GATE_INDEX_FILE" git diff --cached --name-only --no-renames -z`. Unset (a run
by hand), the gate reads the normal index. Set to a file it cannot read, the gate runs every suite;
git reads a missing index as an empty one, so the gate checks the file first. `suite-map` reads the
variable itself. The gate's suites inherit it, so a gate unsets it for a suite that runs `suite-map`
on another repository. This does all three:

```python
import os, subprocess
def staged_paths():  # the commit's paths; None means run every suite
    env = dict(os.environ)
    index = env.pop("TEST_GATE_INDEX_FILE", None)
    if index is not None:
        if not (os.path.isfile(index) and os.access(index, os.R_OK)): return None
        env["GIT_INDEX_FILE"] = index
    done = subprocess.run("git diff --cached --name-only --no-renames -z".split(), env=env, capture_output=True)
    return None if done.returncode else [os.fsdecode(p) for p in done.stdout.split(b"\0") if p]
```

**Opt-in means the layer adds the trigger itself.** `setup/scaffold-overlay` copies the skeleton but
not `opt-in/`, because a plugin installer and a commit gate (which writes a custom git hook into the
layer's own repository) are what some machines may not run. The logic of both lives in the base, so
a layer's trigger is a few lines that say where its inputs are.

**A missing trigger is caught at commit only where the layer opts in.** `overlay-doctor --triggers`
runs Tier T alone. It reads the layer's source and nothing deployed, so its answer does not depend
on the machine's last apply, and it exits 1 on a missing or non-hashing trigger. The opt-in
`overlay-skeleton/opt-in/dot-githooks-pre-commit.example`, copied to `.githooks/pre-commit` in the
layer's repository, runs it on every commit through `run-repo-gates`. Without it nothing runs Tier T
unasked: until 2026-11-18 the doctor would have reported a missing mise trigger, and nobody ran
it while a generated mise config went stale on two machines.

**A trigger that includes a missing file stops the apply,** because chezmoi can't render it.
`overlay-doctor` reports each `run_` template whose `include` or `includeTemplate` names a file the
layer doesn't have. It leaves alone an include inside an `if`, `with` or `range` block. It also leaves
a path built from data, and a template that `.chezmoiignore` keeps from deploying. For a file that may
be absent, put the include inside an `if stat` block, as the skeleton's worktrunk trigger does for
`dot_dotlocal/worktrunk.toml`.

## Reasons to stay private: `PRIVATE-REASONS`

A file that the layer deploys either needs to be private, or could move to the base. The optional file
`PRIVATE-REASONS`, at the root of the layer's checkout, records why each one is private. One line for
each file or group of files: the path, the reason and a note, with a tab between them.

```text
# path under the home folder	reason	why
.dotlocal/gitconfig	identity	name and signing key
.dotlocal/ssh/*	infra	the hosts of this domain
Devel/mani.yaml	domain-program	the list of projects
```

- The path is where the file deploys, relative to the home folder, without `.tmpl`. `*` matches any
  characters, `/` included. The first line that matches a file counts.
- A `run_` script deploys nowhere. Write its source name without `.tmpl`, such as
  `run_onchange_after_*`, under the deployed form of its folder. Leave out `.chezmoiscripts/`.
- The reason is one of `secrets`, `identity`, `infra`, `domain-program` and `domain-context`.
- A line that starts with `#` is a comment. End the last line with a newline, or it is not read.
- List `PRIVATE-REASONS` in the layer's `.chezmoiignore`, so that it doesn't deploy. The skeleton's
  has it.

`overlay-doctor` (Tier P) prints `UNREASONED` for a file that no line matches, and `BADREASON` for
another reason. Both are advice and never fail the run.

## Sandbox route scan: `~/.dotlocal/sandbox-route-scan/expected`

`sandbox-route-scan` looks for symlinks in sandbox-writable folders and for git config keys that name a
command. A domain that knows some hits are benign lists them, so a run prints only what is new.

| File | Read by | Without it |
| --- | --- | --- |
| `~/.dotlocal/sandbox-route-scan/expected` (or the file named by `--expected` or `SANDBOX_ROUTE_SCAN_EXPECTED`) | `sandbox-route-scan` | every hit is a finding; the base ships no list |

Each line is a finding line copied whole from the tool's output. A finding whose line is on the list prints
nothing and is counted in the summary. A changed value is a different line, so it is a finding again. Blank
lines and lines starting with `#` are ignored. A file named by the option or the variable that does not exist
is a usage error; a missing default file is not.

## Folders `sandbox-grants check` does not open: `~/.dotlocal/sandbox-grants/skip`

`sandbox-grants check` walks the folders that write grants cover, to find Git repositories in them. A
domain with a folder that no session may look into lists it here. `overlay-doctor` runs the same
check, so it holds there too. The base names no folder.

The file and what reads it:

| File | Read by | Without it |
| --- | --- | --- |
| `~/.dotlocal/sandbox-grants/skip` | `sandbox-grants check` | every granted folder is walked |

The file holds one folder per line, absolute or starting `~/`. Blank lines and lines starting with `#`
are ignored.

```text
# ~/.dotlocal/sandbox-grants/skip
~/.cache/example-vault
```

A line holds one path:

- no `*`, `?`, `[` or `{`, and no `}` at its end;
- no `.` or `..` component;
- no `#`, so a comment goes on its own line;
- no whitespace, comma or semicolon followed by `/` or `~/`, which reads as a second path.

A line that breaks this is exit 2 before anything is walked. So is a file that exists and cannot be read,
or a link that leads nowhere at any part of the file's path.
No option or variable points the tool at another file.

`check` opens, lists and stats nothing in a listed folder, also when a link or another grant leads
there. It prints one `NOT CHECKED` line for each folder on every run. That line says so where no such folder
exists on the machine.
[`sandbox-grants.md`](sandbox-grants.md#folders-the-check-does-not-open) has the limits.

## Private rules for one clone: `~/.dotlocal/local-context/`

Claude Code loads `CLAUDE.local.md` at a repository's root after `CLAUDE.md`, for every session in the
repository and its subagents. A repository that cannot hold private rules in a tracked file (a shared
one, a client's, a public one) gets them this way. chezmoi must not manage a path inside a clone, so the
private layer holds each file's whole text and `local-context-sync` writes it into the clone, through a
guard.

```text
# ~/.dotlocal/local-context/Devel/example/repo/CLAUDE.local.md  ->  ~/Devel/example/repo/CLAUDE.local.md
Never push this repository's branches to a remote other than origin.
```

A text's path below the folder is its file's path below the home folder. No record lists the texts. A
file named exactly `.DS_Store` (Finder adds one to a folder it opens), at any depth, is skipped with no
line. A text with any other file name, a text that is not a regular file, a text of more than ten lines, a text
at the folder's own root (it would map to `~/CLAUDE.local.md`, which loads in every session under home)
and a linked folder inside the folder are refused with a line, and the run fails. A refused text is not
a text that left: its file, and every file below a refused linked folder, stays as it was.
`local-context-sync --check [FOLDER]` runs those tests (name, regular file, readable, ten lines, not at the
folder's root, not below a linked folder) and writes nothing.

`local-context-sync` runs no git itself: it asks `repo-read`, which reads no config of the clone. That
program knows an ordinary checkout and a linked worktree only. It refuses a submodule, a clone made
with `--separate-git-dir` and a `.git` that is a link. There nothing is written or removed, and the run
fails with one line that names the folder. The line gives the way out: remove the text for that folder, or
make it an ordinary clone. Where the record names the file, removing the text also takes removing that entry.

Three refusals have a step of their own, and the line gives it. They are a linked `info/exclude`, a
worktree moved by hand, and a `~/.local/state/repo-read` that `repo-read` does not trust. Once a question about a
clone runs out of time, the run asks no more about that clone, and goes on to the next one.

`local-context-sync` writes a file only where the folder is the root of a Git clone, no folder from home
down to it is a link, the root holds no entry whose name starts `.chezmoi`, `git check-ignore` says the
clone's own ignore files ignore the path, and nothing stands there but a text the tool wrote,
unchanged (a content hash in its record, a regular file, never a link). Only the clone's `.gitignore`
files and its `info/exclude` count. The check runs with no global or per-user ignore file, because a Git
run under another HOME would not see one and would list the file as untracked. Each clone needs the line
`CLAUDE.local.md` added once, by one of two routes; the tool never edits an ignore file. Route one is
the clone's own `.gitignore`: the line is tracked and travels with the clone to every machine. Route
two is the clone's `info/exclude` (`git rev-parse --git-path info/exclude`, which names the real file in
a linked worktree): the line stays on one machine. The seat that looks after the clone picks one. A
client's or an employer's repository uses `info/exclude` only, because a tracked `.gitignore` line
would show that owner a file it never asked for. The failure line names both routes. Where the clone's own
`.gitignore` files un-ignore the name (`*.md` then `!CLAUDE.local.md`), an `info/exclude` line changes
nothing, because a `.gitignore` line outranks it; the failure line then names the file and line that
un-ignores it, and the fix is to remove or change that line. Either route keeps the file out of Git
only. A packaging tool that reads `.gitignore` alone, such as npm, can still pick up a file kept out by
`info/exclude`. A container build context reads neither, so it can pick the file up by either route.

A `.chezmoi*` entry marks a chezmoi source checkout, where a `CLAUDE.local.md` would be deployed to the
home folder and read by every session, so the tool refuses it. A link above the clone could lead a text
for one path into another clone, so it is refused too. Where the folder is not a clone, a text for it writes
nothing and prints nothing; a text that left is handled there too, as below. Each of these fails the run, with one line naming the clone: a path Git does not
ignore, a file Git tracks, a foreign file (made by hand, edited since the last write, or a link), a
refused path and a Git failure. Each leaves the file, with one exception: where the path is not ignored
or the clone holds a `.chezmoi*` entry, the tool's own unchanged file is removed first. It never removes a file tracked by a repository the walk can see,
one with a `.git` entry in the clone or above it. A bare repository whose `core.worktree` names the clone
or a folder above it has no such entry. The walk does not see it, and a file only it tracks can be
removed. Where a repository it sees tracks the
tool's own unchanged file, the file stays, its record entry stays, and the line says the index holds the
tool's private text. A text that leaves the folder has the tool's unchanged file removed, also where the
folder's Git entry is gone, because Claude Code loads the file by folder, Git or not. There a `.git`
entry (a folder or a file, valid or not) in any folder above it, up to `/`, on the path as given or on the
path it really leads to, keeps the file, with one line,
and the run fails, because a repository there may track it. Where a regular file there is not a text
the tool wrote, the line says it was edited since the last write. It says to move the file out of the
clone to keep it. For a link, or another file that is not a regular file, the line says so and never calls it
edited.

No line for an edited file says to delete it, and the step each such line names lets the next run
pass. This holds below a link and where Git tracks the edited file. There the line says to move the
file out first and then untrack it (`git rm --cached`). The order matters: `git rm --cached` refuses a
force-added, edited file that still stands. Where the repository commits a `CLAUDE.local.md` of its
own (HEAD holds it), the line never says to untrack the file or move it out. `git rm --cached` would
stage the deletion of the repository's file.

The tool releases the record entry of a committed file, unless the file, HEAD's blob or the index
holds a text it wrote there. Here HEAD holds the path
(committed, not in the index only). The tool keeps the entry, with every hash it wrote there. It
writes nothing in the clone and leaves the file as it is. While the entry is released, the file is the
repository's own. No line warns of it or calls it edited, and the tool never rewrites or removes it.

If Git then stops tracking it and ignores it again, the tool refuses the file and never overwrites it.

While the text for that clone stays, the run fails with one line: remove the text. Once the text
left, the run passes, with one line on stdout saying the entry was released. The line of the run that
releases an entry warns: HEAD may hold some or all of the tool's private text.

A released entry turns active again where the file, HEAD's blob or the index holds a text the tool
wrote there, or its current text. A revert of the commit that replaced the file does that, and so does
a checkout of an older commit. To tell, each run while the entry is released checks the file, then
HEAD's blob, then the index (only where Git tracks the path), and stops at the first that holds one.

While the file, HEAD's blob or the index holds a text the tool wrote, the file stays the tool's, and
its record entry stays active. Where HEAD holds that text, every run fails with one line, whether the
text stays or left: HEAD holds the tool's private text. The line says to remove the file from the index
and commit that removal, since the history still holds it. Where the file was edited since, it says
first to move the file out of the clone, which keeps the edits.

Where the index holds that text over
the repository's own file in HEAD, the line says to unstage it (`git restore --staged`). Where the
folder holds that text over the repository's own file in HEAD and the index, the line says to restore
that file (`git restore`). No line says HEAD holds the tool's text before a check of HEAD's blob
shows it.

Where the removal is staged and not yet committed, the line says HEAD still holds the text. It says to
commit the removal with `git commit -- CLAUDE.local.md`, which commits that path alone. That command
takes the path's text from the folder. So the line says first to move an edited file out of the
clone, or to delete the tool's own file. A run after the commit writes it again while the text stays. Where
the index holds the tool's text at another path, as after a `git mv`, the line names that path too.

After that commit the next run treats the file as the tool's own again. It rewrites the file while the
text stays, and removes it once the text left. An edited file whose removal was committed while it
stood meets the "edited since" line, which says to move it out of the clone.

The tool watches HEAD and the folder at each run; an entry is never removed. A text of the tool's on
another branch or in a stash draws no line until a checkout brings it to HEAD or the folder.

Known limit: where a repository commits a file identical to a text the tool wrote there, every run
warns. The tool keeps such a file as its own. To commit it, the repository withdraws the
text and removes the record entry by hand.

Where Git could not say what HEAD or the index holds at the path, the line says so. Where the record names a standing file other than the tool's unchanged text,
that line also says to remove the entry by hand.

A file made by hand where a text stands is offered two choices: move it out, or remove the text.
Where Git tracks such a file in its index only, the second choice is offered only for a file with no
record entry. An edited file of the tool's keeps its entry, so once its
text left, the line would say to untrack it.

A line that says to remove a text says to remove it from the private layer's source, then apply the
private layer. The layer deploys the texts folder from an `exact_` source (below), so its next apply
puts back a text deleted only from the deployed folder. Where the tool runs no Git (below a link, or
under a `.git` entry above the folder), the line also names the step for a file a repository tracks
or commits. For a committed file that step is to remove the record entry by hand, because no Git run
shows the tool that HEAD holds it. Under a `.git` entry above, the tool's own file is to be removed from that repository's
index and deleted, since `git rm --cached` alone leaves it standing there.

A test follows the step each failure line names across these cases: the file absent, the tool's text,
edited or made by hand; the text present or removed; a record entry or none; Git ignoring the file,
holding it in the index only, committing it in HEAD, tracking it while the folder lacks it, or not
ignoring it; and a link or a `.git` entry above. Each path passes within four steps. None stages the
deletion of the repository's own file, moves it, or loses an edit.

The tool looks for a `.git` entry above the folder itself: Git skips a corrupt `.git` and walks on, so asking Git would read a corrupt repository that tracks the file
as none. The cost: a stale file inside a clone stays until a hand removes it.

A record entry whose file is gone (lstat says not found, or not a folder on the way) is kept. So a
checkout, a revert or a clone again at the path that brings a text of the tool's back is caught. Where
the clone folder or its `.git` entry is missing, or a link is on the way, the run skips the entry.

Lstat can fail otherwise:
a folder on the way lacks its search (x) permission (the read bit does not give it), or is a link that
loops or ends too long a chain of links. Then the entry is kept, one line names the path, and the run
fails. Where the tool finds it, the line names the first such folder on the way down from `/`; where it
finds none, the line says to fix what the error names. It calls a loop or too long a chain of links by
that name, not a missing permission. The same holds for a
text whose clone cannot be looked at. It holds for the record's own folder and the folders above it too.
A record key that holds a NUL byte or a lone surrogate is refused as a corrupt
record, with one line. A text that cannot be read is refused alone, and its
file stays. One clone's failure does not stop the others. A failure of the tool's own record is different: a record save that
fails stops the run, because no later write could be recorded.

A text that leaves the folder leaves only when its file is gone from the deployed folder, and chezmoi
does not delete a target whose source was deleted. A layer that deploys the folder makes the removal
happen with one route: `exact_` on every folder level from the texts folder down to each text, plus a
kept file in the top `exact_` folder.

```text
# source in the private layer, deploying to ~/.dotlocal/local-context/Devel/example/repo/CLAUDE.local.md
dot_dotlocal/exact_private_local-context/.keep
dot_dotlocal/exact_private_local-context/exact_Devel/exact_example/exact_repo/private_CLAUDE.local.md
```

`exact_` does not pass to subfolders, so a level without it keeps a deleted text. Git keeps no empty
folder, so without the kept file (chezmoi ignores a source file that starts with a dot, so `.keep`
deploys nothing) removing the last text drops the top source folder, chezmoi stops managing the target
folder, and the deployed file stays. Name the folder `private_` (mode 0700) and each text file
`private_CLAUDE.local.md` (mode 0600), because the folder's name alone does not set a file's mode.
Do not use `.chezmoiremove` for this: a line that names a path where a text stands makes chezmoi report
`inconsistent state` and exit 1, so a text that returns to a removed path fails every apply until
someone deletes the line. Checked with chezmoi 2.74.2 and `chezmoi status` against a scratch source and
destination: `exact_` on the top folder alone reported nothing for a deleted text two folders down;
`exact_` on every level plus `.keep` reported the deleted text's folder for removal, also for the last
text; with no `.keep`, nothing was reported for the last text. `exact_private_` on the top folder and
`private_` on the text file reported only the deleted text. No `chezmoi apply` was run.

The tool replaces its own file by a rename of a temporary file from the clone's Git folder. It checks
that the path still holds the inode and hash it read, and unlinks only the inode it hashed. A file
swapped in between is left and fails the run. These checks narrow the window for a swap between the check
and the write; they do not close it. A record entry whose file stands is kept while its clone is
absent, so the file is still the tool's when the clone returns. An lstat error but not found or not a folder, such as a clone
folder that cannot be read, prints one line naming the clone and the error. The run then fails. A record whose shape is wrong, or whose key is
absolute, holds an empty, `.` or `..` component or does not end in `/CLAUDE.local.md`, is refused and
nothing is done.

A run holds `record.lock` in the record's folder, and a second run waits up to 30 seconds, then fails.
`LOCAL_CONTEXT_SYNC_LOCK_WAIT` overrides the wait; a value that is not a finite number of 0 or more is a
usage error (exit 2). With the lock held, the tool creates and removes a probe file in the folder, and
replaces both record files by their own content. So a folder that cannot be written stops the run with one
line before any clone is written. If a record save fails during the run, the run stops with one line that
names the record's folder and the fault: the tool removes the file it just wrote (a file the record does
not name would read as foreign on the next run) unless Git tracks it by then, and writes no later clone.
The clones handled before keep their file and their record entry. A record that holds the key
`CLAUDE.local.md` is refused like any key that is not a text path below home, with the key named. The tool
keeps its own file at mode 0600 and resets a looser mode on every run, once the hash proves the file is
its own.

Known limits. A clone whose Git folder is on another filesystem than its root cannot have its file
rewritten, because the rename fails; the run fails with a line and leaves the file. Chezmoi detection
reads only the `.chezmoi*` names at the clone's root.

The record is two files in `${XDG_STATE_HOME:-~/.local/state}/local-context-sync`.
`record.v2.json` maps each path to every hash the tool wrote there, oldest first, whether its
entry is released, and `older_wrote: true` where `record.json` differed from the mirror (a changed value, or an entry
an older tool dropped; set once, kept; an entry migrated from `record.json` alone has it). The tool writes only when the text changes, so an entry gains one hash for each
change of its text. No entry is ever removed, released or not. The tool takes a file as its own where its hash is one of these, or that of
the current text.

`record.json` keeps the older form, each entry's last
hash, for a tool from before release, which reads only that file. The tool rewrites it on every save,
with every entry. `record.v2.json` keeps a copy of what it last wrote there (`mirror`). A value in
`record.json` that differs was written by an older tool since, and is taken as the newest write.

An older tool drops an entry from `record.json` where it removes the file (a withdrawn text's, or a
refused clone's: the path is not ignored, or a `.chezmoi*` entry stands at its root), where the file is
gone, and on every run for any entry whose path is gone. `record.v2.json` keeps it, and the next run
writes it back.

A limit: the older tool keeps one hash per path in `record.json`, so the tool sees only the last. An older tool may write more than one
text there between two runs of this tool. Every hash before the last is lost, whether or not the
entry was dropped. Example: this tool wrote A. An older tool wrote B, then C. This tool then ran on
C. `record.v2.json` holds A and C, and B is lost.

The flag is a hint, not proof. It is not set where an older tool wrote and a later write restored the same
hash (A, B, A). A save by a tool of fix 8 drops it. It can be set where no older tool wrote: a run of this
tool that stopped between its two saves leaves `record.json` differing from the mirror, and so does
deleting `record.json`: every entry the mirror holds is flagged.

A lost text is not the tool's own, so the next run judges a file or blob that holds it as foreign or
the repository's. A file in the folder that holds it is left, and the run fails. The line says the
file is not the tool's file or was edited since, and says to move it out of the clone. Where HEAD
holds it, the file counts as the repository's own.

The tool then releases the entry, leaves the file, and says HEAD may hold some or all of the tool's
private text. For an entry flagged `older_wrote` it says instead that HEAD may hold a text of the
tool's that the record lost, and to compare HEAD's file with the history of the private layer's text for this clone.
It can say only "may": the older tool keeps one hash per path, so no record says whether HEAD's file is
a lost text or the repository's own. No such line gives a step on the file. Each says what stays: the
file in the folder, loading (where the file is gone from the folder, that HEAD's file stays tracked),
and the text in the history. For a lost hash the tool writes, removes and overwrites
nothing; the loss makes it more careful.

To remove an entry by hand, remove it from the `files` of `record.v2.json` and leave `mirror`.

For a clone with a record entry, the tool runs more Git commands. Counts are Git calls per run,
measured with a counting wrapper on `git`. An untracked file holding the tool's text takes four, and
five where HEAD is unborn (the clone has no commit yet). The tool from before release takes three in
both. The run that releases an entry takes five, and the run after it takes six.

A gone file takes three where Git does not track the path, and four where HEAD is unborn. It takes
four where HEAD holds the path with the tool's text. It takes four where only the index tracks the
path and HEAD holds a commit without it. The index may hold the tool's text or other text. It takes
five there where HEAD is unborn. It takes five where HEAD holds the path and its removal is staged,
and five where the entry is released.

A clone whose folder or `.git` entry is missing takes none. The record keeps an entry for every path
the tool ever wrote, so these counts apply to each.

No grant in the base's rows or the user settings covers it today, and no check enforces that. A grant
of a folder above it would let a session mark its own edit as the tool's. A session started in the record's
folder or a folder above it can write it, through the write grant every session has on its own start
folder. One started in the home folder can write every clone and the texts as well, so the record guards
nothing against it. One started in `~/.local`, `~/.local/state` or the record's own folder cannot write
the texts or a clone outside that folder, but it can set a recorded hash to that of a hand-edited file, and so make the
tool overwrite or remove that file. No guard closes this.

A layer that wants the feature adds its texts and an apply step that runs `local-context-sync`, after
the apply and on a machine that has the clones. The base ships no texts and never runs the tool by
itself; without texts the tool does nothing. Check it with `local-context-sync --check` before
applying.

## Checking it

| Check | Run | Tells you |
| --- | --- | --- |
| `setup/overlay-doctor` | from the base checkout, after changing either layer | required private pieces present and filled, the trigger for every input the layer ships (Tier T), every private file has a recorded reason, no file owned by both layers, the manifest's schema |
| the same run, its four checks | from the base checkout, after changing the leak patterns, the Claude settings fragment or a base update | the leak patterns work, no deny is lost in the merge, and no listed login place or way to send is open ([below](#the-checks-every-layer-gets)) |
| `setup/overlay-doctor --triggers` | on every commit to the layer, where it opts in (above) | Tier T alone, from the source: each input the layer ships has a trigger that hashes it (exit 1 if not) |
| `setup/skill-page-check <checkout>` | from the layer's commit hook or a test | each skill page is within its limit, and the list only shrinks |
| `setup/overlay-doctor --machine` | on a machine | git, tools and Claude Code on that machine |
| `fleet-decl --check` | after editing the manifest | the manifest's declarations |
| `claude-project-settings validate`, then `check` | before committing a project settings file, then after an apply | `validate`: the files obey the closed rules above; `check`: the live `.claude/settings.local.json` of each declaring project, and `<directory>/.claude/settings.json` of each declared directory, matches its file, and, in a project with directories, the root file holds no permission rule and no directory holds a leftover `settings.local.json` (exit 1 on drift) |
| `fleet-repo check` | after editing the manifest or changing a clone | each repository on disk matches its manifest entry's layout (exit 1 on drift) |
| `claude-trust-check` | on a new machine, before launching background sessions | which manifest directories still need Claude Code's workspace-trust prompt accepted (exit 3: state unknown) |
| `hook-doctor check` | after configuring the guard | each configured git hook is live, and the guard refuses a planted marker |
| `chezmoi diff`, `chezmoi-overlay diff` | before applying | what an apply would change |

### The checks every layer gets

**The rule.** A check that any private layer needs lives in the base, and the skeleton brings the files that
it reads. The layer holds only its own content: its patterns, its paths, its names. A check of one domain's
own content stays in that domain's layer.

`setup/overlay-doctor` makes four such checks. Each one fails the run:

| Check | Fails when | Reads in the layer |
| --- | --- | --- |
| `leak-patterns` | one of the two pattern files holds no pattern, or more than one line of it. A pattern catches no line of `LEAK-EXAMPLES`. The real `leak-guard` judges a made-up line otherwise than the layer says | `dot_dotlocal/git-leak-markers`, `git-leak-sensitive`, `git-leak-allow`; `LEAK-EXAMPLES` |
| `settings-merge` | the settings fragment can't be used, or a deny of the base or the fragment is missing after the base's real merge | `dot_dotlocal/claude/settings-declared` |
| `login-files` | a place listed in the base's `setup/login-places` exists on this machine, and the merged settings don't deny it, or open it again. They don't keep commands in the sandbox | the same fragment |
| `sending-and-running` | a deny listed in the base's `setup/outside-denies` is not in the merged settings | the same fragment |

- They read the two source trees, and render with this machine's chezmoi data.
- The merge starts from an empty settings file. So the checks judge what the two layers declare, not what this
  machine ends up with.
- **Four things they don't read,** and a `NOT READ` line of the doctor says so:
  - The live `~/.claude/settings.json`: the real merge keeps what stands there, such as an `allowRead` that
    opens a login place again;
  - managed settings, which can cancel the layer's denies: with `allowManagedPermissionRulesOnly`, only the
    managed permission rules count;
  - a project's own settings, `.claude/settings.json` and `.claude/settings.local.json`;
  - a seat's launch settings. A project's or a seat's settings can add an `allowRead`.
- **The checks write in the scratch folder only, but they run the layer's settings fragment,** as an apply does:
  - its `$HOME` is an empty scratch folder, so a file that it reads there is missing;
  - a path that it prints under `$HOME` counts as one under the real home;
  - `yq`, `jq`, `git`, `bash` or `grep` gets the real home where a mise shim starts it;
  - what the fragment writes at a full path is written.
- **`LEAK-EXAMPLES`**, at the layer's root: one line each, `catch` or `pass`, a tab, a made-up line. It needs
  at least one of each, and a `catch` line for each of the two patterns. Put `[+]` inside a term, and the
  doctor takes it out before the run. Without it, `leak-guard` refuses the commit of this file in a strict
  repository. The doctor names a line that goes the wrong way by its number, and never prints its text.
- **The two lists** are to copy. The base denies none of it itself, since the layer decides.
- **What counts as a login deny.** A place needs two entries. For commands: the path, or a folder above it, in
  `sandbox.filesystem.denyRead`. For the file tools: a `Read(...)` rule in `permissions.deny`. A folder needs
  `Read(~/x)` and `Read(~/x/**)`; one `/**` rule on a folder above covers both. A rule with another `*` in it
  isn't counted. An entry for a file that ends in `/` or `/**` isn't counted either, in both lists.
- **How a path in the sandbox's lists is read:** a relative one starts at `~/.claude`. The doctor follows each
  `..` and each link. So a deny of a folder doesn't count for a file that a link in it leads out to.
- **Case:** on macOS an `allowRead` is compared without regard to case, since the file system there ignores it by
  default. A deny in another case than the list's isn't counted, on both systems.
- **Write `~/` or `//` in a `Read(...)` rule.** `Read(/home/x/...)` isn't counted, since one slash there doesn't
  start an absolute path. In the sandbox's lists one slash is right. For `Read(/.credentials.json)`, write
  `Read(~/.claude/.credentials.json)`.
- The doctor asks only whether a login place exists. It opens and lists none.
- **What cancels a login deny** is red too:
  - an `allowRead` entry on the place, inside it, or on any folder above it, such as `~`;
  - an `allowRead` pattern that can reach one of these three. In doubt it can;
  - any `allowRead` entry with a backslash, whatever it names;
  - `sandbox.enabled` that is anything but `true`, or `sandbox.filesystem.disabled`;
  - `sandbox.excludedCommands` with a `*` alone.
- **Any other `excludedCommands` entry is `NOT CHECKED`.** Those commands run outside the sandbox, where no
  `denyRead` holds, so `cat *` there opens every login. The doctor names them, and its last line says that
  this part was not checked. Read the list yourself.
- **`sandbox.allowUnsandboxedCommands` is `NOT CHECKED` too, unless it is `false`.** A session may then ask to run
  a command outside the sandbox. The skeleton doesn't declare it, so a new layer gets this line. Declare `false` to
  close that way.
- **Three reds that a sound layer can get,** and what to write instead:
  - `~/.claude/*` in `allowRead` opens the login file there, also beside an exact deny. Name each path that a
    command needs, such as `~/.claude/skills`.
  - A folder above a login place in `allowRead`, such as `~/.config`: name the folders inside it that a command needs.
  - `sandbox.enabled` missing, because another settings file turns the sandbox on: declare `true` in the fragment
    too. It can't be left out alone. A layer without a sandbox leaves out the whole of `login-files`.
- **The doctor is stricter than `sandbox-lock status`** about an `allowRead`. `sandbox-lock` passes over a relative
  path, a pattern other than `/*` or `/**` at the end, and a path inside a place.
- **What it still misses:**
  - A link that a pattern matches isn't followed. With `~/l*` in `allowRead` and a link `~/lnk` to a login place, the
    doctor says nothing.
  - A `Read(...)` rule is compared as written. Where a login file is a link, the doctor doesn't ask for a `Read`
    deny of the file that it leads to. Add that deny in the layer.
  - Not known: whether Claude Code reads a `..` after a link as the doctor does, from the folder that the link leads to.
- **A login deny stops its program** in a sandboxed command: `gh`, npm, Docker and `kubectl` act as logged out,
  or fail. What each one loses, and how to leave one out with a reason:
  [the skeleton's README](../../overlay-skeleton/README.md#what-a-login-deny-stops).
- **A rule with a `*` isn't enough,** for any listed deny: `Remote*` doesn't count for `RemoteTrigger`. Nobody
  has yet seen such a pattern refuse a call. So for each listed mail or calendar rule the layer has the pattern
  and the exact name, for each account's server. The doctor always asks for the plain server,
  `mcp__claude_ai_Gmail`. It takes the others from the layer's own exact rules, and says which it found. It
  can't know an account that no rule names.
- **What the lists leave out.** They name default places only, so a login that a variable such as
  `XDG_CONFIG_HOME` or `CLAUDE_CONFIG_DIR` moves is not looked for. `CLAUDE_CONFIG_DIR` moves Claude Code's own login
  file. Deny the new place in the layer. The head of `setup/login-places` names the programs left out on
  purpose, with the reason, and the places that aren't confirmed.
- **`~/.ssh` and `~/.gnupg` are off the list,** because Git needs files in them: the host list, the public
  keys and the signing setup. A deny of the whole folder would stop fetches and signed commits. So the layer
  decides file by file. The check therefore doesn't cover the private keys in those folders: a green
  `login-files` says nothing about them. Deny them in the layer.
- **The layer's own repository isn't `strict`.** It holds the private patterns, so `leak-patterns` fails where
  the fleet record declares it `leakPolicy: strict`. Declare it `internal` or `private`.
- **`CHECKS-LEFT-OUT`**, at the layer's root, says no: one line each, the check's name, a tab, the reason. The
  doctor prints that line and doesn't fail for that check. For the last two checks, a line can leave out one
  entry of the list, and every other entry is still checked: `login-files ~/.npmrc`, a tab, the reason. A line
  without a reason, with an unknown name, or for an entry that isn't in the list fails the run. A fragment that can't be used fails it while any of the last three checks is wanted.
- What a check can't look at is named in the run's last line after `NOT CHECKED`, and doesn't fail it. Examples:
  `chezmoi`, `jq` or `yq` is missing, chezmoi can't render a template, or a pattern file is encrypted.
- List `LEAK-EXAMPLES` and `CHECKS-LEFT-OUT` in the layer's `.chezmoiignore`, so that they don't deploy. The
  skeleton's has them.

### Seeing each point at work

The checks above say whether a layer is complete. These say whether the base reads each of 21
configuration points on this machine. The 21 are a choice, not every point that the base reads.
[`architecture.md`](architecture.md#seams-how-a-domain-plugs-in) lists the rest.

Each check is of one kind:

- **A command:** one read-only command.
- **A small try:** commands that write only in a temporary folder that they make, then delete it.
- **A session:** a question to a new Claude Code session.

Each check reads what is deployed, so apply both layers first. Run it in a terminal outside the
sandbox. The examples are invented. Where an entry says **private**, don't paste its output anywhere
public.

#### The blocks to paste

The 15 commands, in four blocks. A block judges nothing: compare each output with its entry below. A
name with nothing under it means that the command printed nothing. A block is private when one of
its entries is.

The output of this block is private.

```sh
echo '## startFileGoal'
grep '^4\. ' ~/.claude/CLAUDE.md
echo '## startFileDecisionsDir'
grep -A1 'Then search the ones that cover every project' ~/.claude/CLAUDE.md
echo '## startFileOwnReposDir'
grep -A3 '^14\. ' ~/.claude/CLAUDE.md
echo '## startFileMemoryOff'
grep '^33\. ' ~/.claude/CLAUDE.md
echo '## startFileSkip'
echo $(grep -o '^[0-9]*\.' ~/.claude/CLAUDE.md)
echo '## startFileImport'
grep -c '^@.*/\.dotlocal/claude/CLAUDE\.md$' ~/.claude/CLAUDE.md
```

The output of this block is private.

```sh
echo '## skipSkills'
chezmoi ignored | grep '^\.claude/skills/'
echo '## claudeWorktrees'
cat ~/.config/worktrunk/worktree-dir
echo
echo '## settings-declared'
bash ~/.dotlocal/claude/settings-declared | jq --slurpfile live ~/.claude/settings.json '(.declared // {}) as $d | $live[0] | contains($d)'
echo '## context-budget'
context-footprint | grep -E '^ +budget'
```

The output of this block is private.

```sh
echo '## fleet-canonicals/config'
fleet-slot status | grep '^arbiter'
echo '## canonical entries'
fleet-canonicals list | grep -E "runs on:[^]]*$(hostname)"
echo '## launch.env'
fleet-canonicals up --dry-run
```

The last command stands here without a seat's name, so it covers only the seats that start by themselves.

The output of this block is private.

```sh
echo '## skill-externals.yaml'
skill-externals-sync --status
echo '## sandbox-grants/skip'
sandbox-grants check | grep '^NOT CHECKED'
```

#### `startFileGoal`

- **Without it:** line 4 of the start file is the base's own sentence. Here a line, with its number,
  is a numbered rule of the start file.
- **Check (a command):** `grep '^4\. ' ~/.claude/CLAUDE.md`. **Private.**
- **Works:** line 4 is your sentence, such as `4. Give the result first, then the reason.`
- **Empty:** line 4 begins the base's sentence, about wanting to understand the decisions.
- **Shows nothing:** where `startFileSkip` holds 4, with or without a goal.

#### `startFileDecisionsDir`

- **Without it:** line 3 sends a session to the repository's own decision records only.
- **Check (a command):** `grep -A1 'Then search the ones that cover every project' ~/.claude/CLAUDE.md`.
  **Private.**
- **Works:** that sentence, and your folder on the next line.
- **Empty:** nothing.
- **Shows nothing:** where `startFileSkip` holds 3.

#### `startFileOwnReposDir`

- **Without it:** line 14, a standing yes to commit and push, is not in the start file.
- **Check (a command):** `grep -A3 '^14\. ' ~/.claude/CLAUDE.md`. **Private.**
- **Works:** line 14, with your folder at its end.
- **Empty:** nothing.
- **Shows nothing:** where `startFileSkip` holds 14.

#### `startFileMemoryOff`

- **Without it:** line 33 is not in the start file.
- **Check (a command):** `grep '^33\. ' ~/.claude/CLAUDE.md`.
- **Works:** the first line of line 33.
- **Empty** (absent or `false`): nothing.
- **Shows nothing:** where `startFileSkip` holds 33.

#### `startFileSkip`

- **Without it:** every line that loads by default is there: 1 to 32, without 14.
- **Check (a command):** `echo $(grep -o '^[0-9]*\.' ~/.claude/CLAUDE.md)`.
- **Works:** the numbers, without the ones you list. With `[7, 28]`, no `7.` and no `28.`.
- **Empty:** every number but `14.` and `33.`, which their own keys add.
- **Shows nothing:** for 14 or 33 where their keys are unset, since both are off already.

#### `startFileImport`

- **Without it:** the start file ends with the import of `~/.dotlocal/claude/CLAUDE.md`.
- **Check (a command):** `grep -c '^@.*/\.dotlocal/claude/CLAUDE\.md$' ~/.claude/CLAUDE.md`.
- **Works** (`false`): `0`.
- **Empty** (absent, or `true`): `1`.
- **Shows nothing:** where no apply wrote `~/.claude/CLAUDE.md`. Then `grep` reports a missing file.

#### `skipSkills`

- **Without it:** every skill of the base deploys.
- **Check (a command):** `chezmoi ignored | grep '^\.claude/skills/'`. It reads the config, and needs
  chezmoi's cache of the base's downloads, or the network.
- **Works:** a line for each skill that you list, such as `.claude/skills/brew-and-brewfiles`.
- **Empty:** nothing.
- **Shows nothing:** about a skill that an earlier apply deployed. It stays until you remove it by
  hand.

#### `claudeWorktrees`

- **Without it:** worktrunk nests new worktrees under `.worktrees`.
- **Check (a command):** `cat ~/.config/worktrunk/worktree-dir`.
- **Works** (`true`): `.claude/worktrees`.
- **Empty:** `.worktrees`.
- **Shows nothing:** about worktrees that already exist, or a repository with its own layout.

#### `~/.dotlocal/claude/CLAUDE.md`

- **Without it:** Claude Code skips the import, and the start file stands alone.
- **Check (a session):** start a new session and ask: "Quote the first heading of the file
  `~/.dotlocal/claude/CLAUDE.md` as it was loaded into your context. Open no file." **Private.**
- **Works:** it quotes your heading.
- **Empty:** it says that no such file was loaded. The empty case is not tried.
- **Shows nothing:** where `startFileImport` is `false`, in a session that started before the apply,
  and for a file with no heading.

#### `~/.dotlocal/claude/settings-declared`

- **Without it:** `~/.claude/settings.json` gets the base's keys only.
- **Check (a command):**
  `bash ~/.dotlocal/claude/settings-declared | jq --slurpfile live ~/.claude/settings.json '(.declared // {}) as $d | $live[0] | contains($d)'`.
  It runs your fragment. **Private**, since an error can print what the fragment holds.
- **Works:** `true`: the live file holds every key and value that the fragment declares. `false` or an
  error means that the last apply did not merge it, or that something changed the file since.
- **Empty** (no fragment): `bash` reports a missing file, and no `true` follows.
- **Shows nothing:** for a fragment with no `declared` key, which answers `true` whatever the file
  holds. It does not read `CLAUDE_SETTINGS_FRAGMENT`; name that file in the command instead.

#### `~/.dotlocal/fleet-canonicals/launch.env`

- **Without it:** a launch carries only the environment the tool was run with.
- **Check (a command):** `fleet-canonicals up --dry-run <name>`, for a
  [seat](fleet-sessions.md#terms) (a named, long-running session) that is not running.
  `fleet-canonicals list` gives the names. **Private.**
- **First:** the command needs a fresh session snapshot, the file that records which seats run. A timer
  writes it. Where the command says that there is none, or that it is old, run
  `fleet-canonicals snapshot`, which writes that file, then the check again.
- **Works:** under a `would start` line, `launch env <path> (2 variables)`.
- **Empty:** the `would start` line has no `launch env` line under it.
- **Shows nothing:**
  - for a seat that is running, which gives `started 0` and no `would start` line. Where every seat
    runs, the check can't show it now. Don't stop one for it: run it when a seat is down;
  - without a name, for a seat whose `canonicalAutostart` is `false`;
  - for a seat it refuses, such as one with no handoff, or with a session newer than its handoff;
  - inside the sandbox, or over SSH, where the file is not read.

#### `~/.dotlocal/sandbox-grants/skip`

- **Without it:** `sandbox-grants check` walks every granted folder.
- **Check (a command):** `sandbox-grants check | grep '^NOT CHECKED'`. **Private.**
- **Works:** one `NOT CHECKED` line for each folder that you list.
- **Empty:** nothing.
- **Shows nothing:** where the check stops first, with a message and exit 2: a line it refuses, or no
  `~/.claude/settings.json`. The message still shows, since `grep` reads only the standard output.

#### `~/.dotlocal/skill-externals.yaml`

- **Without it:** only the base's skills and its public pinned ones install.
- **Check (a command):** `skill-externals-sync --status`. **Private.**
- **Works:** one line for each skill installed from your list: name, ref, commit and URL. It lists no
  skill of the base.
- **Empty:** `skill-externals: nothing installed`.
- **Shows nothing:** about the list itself, since it prints the record of installs. `nothing installed`
  can also mean that the list was never synced, or that each install failed. `skill-externals-sync`
  syncs the deployed list, as every apply does: it installs what the list names, removes what the list
  dropped, and names each failure.

#### `~/.dotlocal/context-budget`

- **Without it:** the budget is 25000 tokens.
- **Check (a command):** `context-footprint | grep -E '^ +budget'`.
- **Works:** your number, such as `budget  18000`.
- **Empty:** `budget  25000`.
- **Shows nothing:** where your number is 25000, where `CONTEXT_BUDGET_TOKENS` is set, or where the
  file holds no positive integer. The last uses 25000 and prints a warning, which still shows, since
  `grep` reads only the standard output.

#### The four leak files

The four entries below are small tries, and share these conditions:

- With neither `git-leak-markers` nor `git-leak-sensitive`, the guard passes everything.
- At your own commits, a commit can pass whatever the files hold. That is so with `mode=warn` in
  `git-leak-policy`, and where the [manifest](fleet-manifest.md) says `leakPolicy: notes` or `internal`,
  or `leakDisable`.
- Where the manifest says `leakPolicy: private`, a commit is not checked for sensitive terms.
- So each try uses a new repository that no manifest lists, which gets the strictest treatment.
- With `mode=warn`, a try still names what it found, prints `WARNED` and ends with `exit 0`.
- The guard refuses every try where the manifest is unreadable.

In each block, put your own values in place of the invented ones. A value that your file doesn't match
gets no `marker:` or `sensitive:` line. The try then ends `exit 0`, or, where the other pattern file is
missing, refuses with `FAIL-CLOSED` for that file. **The output is private**, since it names the term.

A pasted term stays in your shell's history, so first run `unset HISTFILE` in a new terminal, and close
it after the tries.

#### `~/.dotlocal/git-leak-markers`

- **Without it:** no marker is refused.
- **Check (a small try).** Use a marker that your pattern matches:

  ```sh
  t=$(mktemp -d)
  git init -q "$t"
  echo 'see ABC-0012' > "$t/message"
  (cd "$t" && ~/.local/bin/leak-guard commit-msg message); echo "exit $?"
  rm -rf "$t"
  ```

- **Works:** `marker: ABC-0012`, then `BLOCKED` and `exit 1`. With no `git-leak-sensitive`, a
  `FAIL-CLOSED` line for that file comes first.
- **Empty** (no file): `exit 0` alone, where there is no `git-leak-sensitive` either. Where there is
  one, `FAIL-CLOSED`, `git-leak-markers is missing` and `exit 1`.
- **No pattern** (only comments or blank lines): `FAIL-CLOSED`, `holds no patterns` and `exit 1`, with
  or without `git-leak-sensitive`.

#### `~/.dotlocal/git-leak-sensitive`

- **Without it:** no sensitive term is refused.
- **Check (a small try).** Use a term that your pattern matches:

  ```sh
  t=$(mktemp -d)
  git init -q "$t"
  echo 'see build.internal.example.com' > "$t/message"
  (cd "$t" && ~/.local/bin/leak-guard commit-msg message); echo "exit $?"
  rm -rf "$t"
  ```

- **Works:** `sensitive: build.internal.example.com`, then `BLOCKED` and `exit 1`. With no
  `git-leak-markers`, a `FAIL-CLOSED` line for that file comes first.
- **Empty** (no file): `exit 0` alone, where there is no `git-leak-markers` either. Where there is one,
  `FAIL-CLOSED`, `git-leak-sensitive is missing` and `exit 1`.
- **No pattern** (only comments or blank lines): `FAIL-CLOSED`, `holds no patterns` and `exit 1`, with
  or without `git-leak-markers`.

#### `~/.dotlocal/git-leak-policy`

- **Without it:** every push destination counts as public, and the guard refuses what it finds.
- **Check (a small try).** Use a sensitive term, then a URL that your `private-url` does not match and
  one that it does. `private-url` is an extended regex. The try makes one unsigned commit in the
  temporary repository, and contacts no server:

  ```sh
  t=$(mktemp -d)
  git init -q "$t"
  tree=$(git -C "$t" mktree < /dev/null)
  c=$(git -C "$t" -c user.name=try -c user.email=try@example.com commit-tree -m 'see build.internal.example.com' "$tree")
  for url in 'https://public.example.org/me/notes.git' 'ssh://git@git.example.com/me/notes.git'; do
    echo "== $url"
    (cd "$t" && echo "refs/heads/main $c refs/heads/main 0000000000000000000000000000000000000000" | ~/.local/bin/leak-guard pre-push origin "$url"); echo "exit $?"
  done
  rm -rf "$t"
  ```

- **Works:** under the first URL, `sensitive: build.internal.example.com`, `BLOCKED` and `exit 1`.
  Under the second, `exit 0` alone: that URL is private, so the term may go there.
- **Empty:** both URLs are refused, as they are when `private-url` matches neither.
- **Shows nothing:** where the first URL gets no `sensitive:` line, so the second `exit 0` proves
  nothing. That is so where your pattern doesn't match the term, where `git-leak-sensitive` is missing,
  and where `private-url` matches both URLs. Where `git-leak-markers` is missing and
  `git-leak-sensitive` exists, both URLs are refused. With `mode=warn`, the first URL ends `WARNED` and
  `exit 0`, and the try still works.

#### `~/.dotlocal/git-leak-allow`

- **Without it:** a sensitive term is refused in every file.
- **Check (a small try).** A rule is an extended regex that must match the whole of `<path>:<line>`. Use a
  line that your rule allows, a second path where it allows it, and a first path where it doesn't. The
  line must hold a sensitive term and no marker:

  ```sh
  t=$(mktemp -d)
  git init -q "$t"
  line='"resolved": "https://build.internal.example.com/a.tgz"'
  for f in 'web/other.json' 'web/package-lock.json'; do
    echo "== $f"
    mkdir -p "$t/$(dirname "$f")"
    printf '%s\n' "$line" > "$t/$f"
    git -C "$t" add -f "$f"
    (cd "$t" && ~/.local/bin/leak-guard pre-commit); echo "exit $?"
    git -C "$t" rm -qf --cached "$f"
  done
  rm -rf "$t"
  ```

- **Works:** under the first path, `sensitive: build.internal.example.com`, `BLOCKED` and `exit 1`.
  Under the second, `exit 0` alone.
- **Empty:** both paths are refused, as they are when no rule matches.
- **Shows nothing:** where the first path gets no `sensitive:` line, so the second `exit 0` proves
  nothing. A path under `node_modules`, `vendor` or `third_party` is never read, whatever the rule
  says. Where `git-leak-markers` or `git-leak-sensitive` is missing and the other exists, the second
  path is refused too.

#### `~/.config/fleet-canonicals/config`

- **Without it:** each key has its default. No handoff is placed, and the slot has its default
  [arbiter](fleet-sessions.md#before-a-director-runs), the seat that grants it.
- **Check (a command):** `fleet-slot status | grep '^arbiter'`. **Private.**
- **Works:** `arbiter` and the names that your `slot-arbiter` lists.
- **Empty:** `arbiter  none`, with the reason, or `director-canonical` where the manifest declares that
  seat for this machine.
- **Shows nothing:** for a file that sets no `slot-arbiter`, and where `slot-arbiter` names what the
  default would. `FLEET_CANONICALS_CONFIG` points the tool at another file.

#### `~/.dotlocal/skills/*.md`

- **Without it:** each skill's generic text stands alone.
- **Check (a session):** ask a new session, about one skill that you wrote a file for: "Open the skill
  `overlay-doctor`, then quote the first heading of this machine's file for it." **Private.**
- **Works:** it quotes your heading.
- **Empty:** ask about a skill with no such file. It says that the file does not exist.
- **Shows nothing:** about your other files, so ask about each one. A skill in `skipSkills` is not
  there to open.

#### `canonical` entries

- **Without it:** no seat runs on this machine.
- **Check (a command):** `fleet-canonicals list | grep -E "runs on:[^]]*$(hostname)"`. **Private.**
- **Works:** one line for each seat whose `canonicalMachines` names this machine.
- **Empty:** nothing. A manifest with no seat at all prints `the fleet record declares no canonicals`,
  which still shows, since `grep` reads only the standard output.
- **Shows nothing:** where the manifest is missing or unreadable, which prints an error. A host name
  that is part of another one matches that one too. A misspelled name in `canonicalMachines` prints
  nothing here.

## What a private layer cannot change

Fixed in the base on purpose, because they are the same on every machine: the oh-my-zsh plugin list,
the tmux plugins, the secret-scan floor (`~/.config/gitleaks/floor.toml`; a repository may add its
own `.gitleaks.toml`, and the private layer may allow findings by fingerprint or by rule and path, above), and Brewfile removals (the role file only adds). A domain that needs one of
these changed proposes it to the base.
