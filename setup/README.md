# Setting up (adopting) a machine with these dotfiles

This directory holds the setup tooling and this guide. Use it to bring a **new machine** — or a machine that
**already has config** (from GNU stow, hand-placed files, or a managed/IT install) — safely into this dotfiles
setup, without silently overwriting what's already there.

It's written to be reusable and to give a Claude session enough context to help drive the process.

## How the layers work

- **Base** (this repo) — public, generic config shared across every machine and domain.
- **Overlay** (optional, per-domain) — a *second, private* chezmoi instance holding machine/domain-specific and
  private config. Domains are `personal` and `work`; each domain has its own overlay repo (**your private overlay
  remote**). The overlay deploys on top of the base, so its files win where the two overlap.

The golden rule everywhere: **edit the chezmoi source, then apply — never edit the deployed `~/…` copy** (apply
overwrites it).

## The tools

| Tool | What it does |
|------|--------------|
| `setup/bootstrap-mac.sh` | macOS entry point: foundation → `brew bundle` → default Node (fnm, or `mise install` on a machine whose chezmoi config sets `miseActive = true`) → **guarded apply** → overlay bootstrap stages. Re-runnable; `sh setup/bootstrap-mac.sh node` (any of `foundation bundle node chezmoi bootstrapd`) runs only the stages named. |
| `setup/scaffold-overlay <dir>` | Create a brand-new overlay source skeleton (self-documented) to fill in. The stubs are those of the checkout the program is in; `SKEL=<dir>` names others. |
| `setup/overlay-doctor` | **Compliance audit**: checks an overlay has every required Tier-B (private-vocab) + Tier-C (domain) piece present and filled; fail-loud, read-only. Runnable from the base checkout alone. For a layer that is not at `~/.local/share/chezmoi-overlay`, set `OVERLAY_SRC=<dir>`. |
| `setup/skill-page-check [checkout]` | **Skill page limit**: refuses a `SKILL.md` over 14,000 bytes, or over its own figure in the checkout's `.skill-page-limits`. That list lies in the checkout's `setup/`, else at its top, and it only shrinks. Read-only. |
| `setup/external-pins check` | Says which pinned third-party archive (`home/.chezmoidata.yaml`) has a newer version. Every apply runs it. `bump <name>` moves a pin: it writes the version, a commit's date and the archive's checksum, and prints the page to read before you commit. |
| `setup/go-back` | **The way back after an update**: puts both sources back on the commits applied before it, and applies them. A private layer with no apply record goes to the commit of the save. Then it moves aside what only the newer version had, and restores the saved files. It runs from the copy the save step leaves in `~/dotfiles-before`, as the changelog section that names it says. It looks first, gives the machine back where an apply wrote nothing, and can be run again. |
| `setup/adopt-audit` | **Pre-apply safety check**: for every path an apply would write, flags any *differing* file already deployed there that isn't yet in source (base or overlay). It also passes `~/.dotlocal/claude/settings-declared` as it was after the overlay's last apply. It refuses where `chezmoi status` or `managed` fails. Non-zero exit = capture or repair first. |
| `setup/chezmoi-safe-apply` | **Guarded apply**: runs `adopt-audit` as a gate, backs up every would-change file, shows the diff, asks to confirm, then applies base then overlay. Then it checks that the Claude settings hold what the overlay declares. |
| `setup/brew-inventory` | Snapshot installed Homebrew formulae/casks (to seed a Brewfile). |
| `setup/publish-check` | **Pre-publish gate**: before pushing to the publish remote (`--remote`, or `git config dotfiles.publishRemote`), checks a clean `main` already on `origin`, a fast-forward, a `CHANGELOG.md` entry for every commit that adds, deletes or renames a deployed path, the tool inventory, the skill fragment list, `context-lint` and the tests (`--skip-tests`). When the source moves into a folder that `.chezmoiroot` names, or back, a path that only moved needs no entry. `--changelog-only` runs the changelog check alone, for the landing gate. It warns, without failing, when `CHANGELOG.md` is over 400 KB. Read-only; prints the push command when all pass. Exit 0 ready, 1 a check failed, 2 could not check. |

`setup/bootstrap-mac.sh` calls `chezmoi-safe-apply` for you. You can also run the `setup/` scripts directly from this
checkout **before** anything is applied (they're plain scripts here on purpose).

## Prerequisites (foundation) — per-machine switch

`setup/bootstrap-mac.sh`'s foundation step reads `installFoundation` from the `[data]` of
`~/.config/chezmoi/chezmoi.toml`:

- **absent or `true`** (and on a new machine with no config yet) — installs Xcode Command Line Tools and Homebrew
  via the standard public methods.
- **`false`** — does **not** install them. If missing, it stops and tells you to install CLT + Homebrew **via the
  managed/bespoke method for that machine**, then re-run. (Managed machines install these their own way; bootstrap
  only verifies they're present.) On a new managed machine, write the file yourself, from a
  terminal, with `[data]` and `installFoundation = false` before the first run; `chezmoi init` keeps the value.

## The ordered flow

Run `sh setup/bootstrap-mac.sh`. It does step 1, then the guarded apply's gate stops it until the overlay is ready.
Do steps 2–3, then re-run and it proceeds. Steps 2–3 need your judgment (and are where a Claude session helps).

1. **Foundation** — `sh setup/bootstrap-mac.sh` (installs/verifies CLT + Homebrew, or only verifies them where
   the machine sets `installFoundation = false`; runs `brew bundle`, sets a default Node). No `$HOME` config is touched yet.
2. **Scaffold the overlay** *(only if this domain has no overlay yet)* —
   `sh setup/scaffold-overlay ~/.local/share/chezmoi-overlay`, then fill in the skeleton. `git init` it, add
   **your private overlay remote**, commit and push. Give the base that remote as `overlayRepo`, with the right
   `domain`. The base's apply then writes the overlay's own chezmoi config
   ([where and what](../docs/reference/private-layer.md#the-second-instances-config)). *(If the overlay
   already exists — e.g. cloned from your remote — skip this and just ensure it's present.)*
3. **Populate the overlay** — capture each piece of pre-existing, machine/domain-specific or private config into
   the overlay source (generic, shareable config belongs in the base instead — but that's upstream, changed rarely).
   Use `chezmoi --source ~/.local/share/chezmoi-overlay … add <path>` (or your overlay wrapper) to capture a
   deployed file's **content** into the overlay. Template anything that differs per machine,
   on a named switch in that machine's chezmoi config, never a test of `domain`.
   Run `setup/adopt-audit` as you go to see what's still uncaptured.
4. **Audit** — `sh setup/adopt-audit`. It must pass (nothing uncaptured) before the apply. This is also the gate
   inside step 5, so a clean audit here means the apply won't stop.
5. **Guarded apply** — re-run `sh setup/bootstrap-mac.sh`, or `sh setup/chezmoi-safe-apply` directly. It gates on
   `adopt-audit` and **backs up** every file it will change to `~/.bootstrap-backups/<timestamp>/`. Then it shows
   the diff, asks to confirm, and applies the base, then the overlay.
6. **Verify** — open a fresh shell; confirm the expected config is in place and overlay overrides landed where you
   expect. Spot-check the things you migrated.
7. **Cleanup** — once verified, decommission the old setup (e.g. remove the stow symlinks / retire `~/.dotfiles`),
   and prune the backup dir. Do this **last** — never before the apply is verified.

## Upgrading an existing overlay to the current standard

An overlay created earlier can lack pieces added since. Bring it current without re-scaffolding:

1. **Pull the base** and apply it — the generic mechanism (Tier A, e.g. `spell-capture`) arrives
   automatically; there is nothing to hand-copy.
2. **Run the audit:** `sh setup/overlay-doctor`. It lists every MISSING or PLACEHOLDER required
   piece (Tier B private-vocab, Tier C domain-specific).
3. **Provision what it flags** from THIS domain's own vault/records — author the file (the skeleton
   under `overlay-skeleton/` shows each one's shape), delete its `FIXME(overlay-doctor)` line, and
   `chezmoi --source <overlay> … add`/commit it. Never copy another domain's private values.
4. **Re-run** `overlay-doctor` until it reports `compliant`.

The leak-guard ships in the base and passes everything until a domain supplies its own pattern files; the
overlay skeleton's README shows how. `overlay-doctor` fails without them, unless the layer leaves that check
out with a reason. It is one of four such checks: `docs/reference/private-layer.md`, "The checks every layer
gets". `login-places` and `outside-denies`, in this folder, are the lists that two of them read, to copy from.

## Safety guarantees

- **Nothing uncaptured is silently lost.** The guarded apply hard-stops if a file it would overwrite isn't already
  captured in source, and backs up everything it does change before changing it. One exception: the
  overlay's Claude settings fragment, `~/.dotlocal/claude/settings-declared`, as it was after the overlay's
  last apply. That doesn't cover a fragment whose source is a `create_` or `modify_` file.
- **It refuses when it can't look.** A failing `chezmoi status` or `managed`, for either layer, stops the
  gate and the backup list, and they say which. A private layer that isn't cloned yet isn't looked at.
- **You always see the change first.** The diff + confirm step means no surprise overwrites.
- **It's re-runnable.** Every tool here is idempotent; re-running after fixing what the gate flagged just continues.

## The gate and Claude's settings file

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

## Notes for a Claude session helping with this

- Work through the steps **in order**; the human decides, for each pre-existing config, whether it belongs in the
  base (generic) or the overlay (machine/domain-specific or private), and how it's templated/gated.
- Never bypass the `adopt-audit` gate to force an apply — capturing the flagged files first is the whole point.
- Keep everything you write to the **base** publish-safe: no private hosts, keys, stores, remote URLs, employer or
  machine names. Machine/domain-specific and private content goes in the **overlay**, not here.
