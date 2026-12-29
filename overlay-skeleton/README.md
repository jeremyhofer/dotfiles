# &lt;name&gt; overlay

Private overlay (a **second chezmoi instance**) for this domain/machine — it layers private,
non-publishable config on top of the public `dotfiles` base.

## What goes where (tiers)

- **A — generic mechanism** (e.g. `spell-capture`, the nvim spell tier): lives in the **public
  base** and arrives automatically on every `chezmoi apply`. Nothing to put here.
- **B — private-vocab** (identity `gitconfig`, `allowed_signers`, private `zshenv`, the private
  spell list): **you author these from THIS domain's own vault/records.** Fill in the `*.example`
  stubs (drop `.example`). Never copy another domain's values.
- **C — domain-specific** (`Brewfile.role`, `bootstrap.d/*`, `ssh/config`, `Devel/mani.yaml.tmpl`):
  this overlay writes its own. Fill in the stubs.

`dot_dotlocal/*` deploys to `~/.dotlocal/*` (the base's configs `Include`/read those paths).
`bootstrap.d/*.sh` run post-`chezmoi apply`, lexically, by the base's `bootstrap-mac.sh`.
`Brewfile.role` holds ONLY this domain's additions — the base Brewfile includes it (never
`instance_eval` the base from the role file; that inverted shape double-evaluates).

Every seam, with its format and an example: the base's `docs/reference/private-layer.md`.

These stubs are optional. Keep one, or delete it with everything on its line:

- `dot_dotlocal/skill-externals.yaml` and `run_onchange_after_sync-skill-externals.sh.tmpl`: skills
  installed from this domain's own repositories.
- `dot_dotlocal/claude/executable_settings-declared` and
  `run_onchange_after_merge-claude-settings.sh.tmpl`: this domain's Claude Code settings. The doctor's
  checks login-files and sending-and-running read the denies there, so a layer without them leaves both
  out in `CHECKS-LEFT-OUT`.
- `dot_dotlocal/claude/CLAUDE.md`: this domain's own rules for every Claude Code session.
- `dot_dotlocal/claude/seats/` and `dot_config/fleet-canonicals/`: only for long-running seats.
- `private_dot_local/bin/executable_ensure-keys`: it loads the commit-signing key. It is required
  while `dot_dotlocal/gitconfig` has `gpgsign = true`. If this domain doesn't sign, set that to
  `false` and delete the stub. The `signingkey` line stays either way: the doctor requires it. What it must do: `docs/reference/private-layer.md`, "The signing key:
  `ensure-keys`".

`dot_dotlocal/bootstrap.d/50-example.sh` is an example, but `overlay-doctor` requires at least one
stage there. Replace it with a stage of your own, or keep it: it only prints a line.

`Devel/mani.yaml.tmpl` holds a first organization of four long-running seats, commented out, and
`dot_dotlocal/claude/seats/duties/` a duties stub for each. Both do nothing until you take them: the
base's `docs/reference/starting-an-organization.md`.

The `run_onchange_` scripts here re-run a base mechanism when an input this layer ships changes;
keep each one whose input you keep. The worktrunk trigger also follows `dot_dotlocal/worktrunk.toml`,
which the skeleton doesn't ship and you may add.

`opt-in/` holds more, which `scaffold-overlay` does not copy. It has
a plugin installer, a trigger for per-project Claude settings, the mise trust trigger, a test-suite
gate for this repository, and `dot-githooks-pre-commit.example`. That one is a tracked
`.githooks/pre-commit` that refuses a commit leaving an input without its trigger (`overlay-doctor --triggers`). Adopt
them by hand where the machine allows it. Which trigger each input needs: the base's `docs/reference/private-layer.md`, "Triggers".

Two files at the root are for the doctor and don't deploy. `LEAK-EXAMPLES` holds made-up lines that the
leak patterns must catch or let pass. `CHECKS-LEFT-OUT` names what this layer leaves out on purpose, with a
reason: one of the doctor's four checks, or one entry of its two lists. The base's `docs/reference/private-layer.md`, "The checks every
layer gets", describes the four.

## What a login deny stops

`dot_dotlocal/claude/executable_settings-declared` denies sessions each place where a common program keeps a
login. In a sandboxed command that program acts as logged out, or fails. It also loses the settings in the
same file. This follows from what each file holds; not every program was tried.

- `gh` and `glab`: no call to the Git host as you.
- npm and Yarn: no private package, and no registry or proxy that `~/.npmrc` or `~/.yarnrc.yml` sets.
- Docker and Podman: no pull or push that needs a login. Docker loses its contexts too.
- `kubectl`: no cluster.
- Maven: no server login, mirror or proxy that `~/.m2/settings.xml` sets.
- Terraform: no registry login, and no provider mirror that `~/.terraformrc` sets.
- Git over HTTPS and curl: no login from `~/.git-credentials` or `~/.netrc`.
- `aws`, `gcloud`, `az` and the other cloud tools: logged out.
- Claude Code and `ant`, Anthropic's command line tool: see below.

Anthropic's [authentication page](https://code.claude.com/docs/en/authentication) names these two places:

- Claude Code's login is in `~/.claude/.credentials.json` on Linux. On macOS it is in the Keychain, or in that file
  when the Keychain rejects the write. `CLAUDE_CONFIG_DIR` moves the file.
- Anthropic profiles, with OAuth tokens, are in `~/.config/anthropic/` by default, on Linux and macOS.

The rest is inferred, also that `ant` reads those profiles:

- A `claude` or `ant` command that a session runs finds no login or profile in these two places.
- A login from an environment variable or the Keychain still works.
- The session's own Claude Code keeps its login.

Where a session needs one of them, leave that place out:

1. Delete its `denyRead` line and its `Read(...)` lines from the fragment.
2. Add a line to `CHECKS-LEFT-OUT`: `login-files ~/.npmrc`, a tab, the reason.

Every session can then read that login. The doctor prints the line each time.

## Setting up

Run both commands from the base checkout.

1. `sh setup/scaffold-overlay ~/.local/share/chezmoi-overlay` copies these stubs (renaming `.example`
   off). If the checkout is not `~/.local/share/chezmoi`, put `SKEL=<checkout>/overlay-skeleton`
   before the command.
2. Fill in every stub; each required one carries a `FIXME(overlay-doctor)` line — delete it once real.
3. Run `sh setup/overlay-doctor` — it fails loudly until every required Tier-B/C piece is present and
   filled. If this layer is not at `~/.local/share/chezmoi-overlay`, put `OVERLAY_SRC=<dir>` before it.
4. `git init`, commit, add your private remote and push, before the first apply.
5. Name the remote in `overlayRepo` and apply. On a new base, `chezmoi init --apply` asks for it. On a
   base that is already applied, set it yourself, from a terminal. It goes under `[data]` in
   `~/.config/chezmoi/chezmoi.toml`, which a session's file tools are denied. Then run
   `chezmoi apply`, `chezmoi-overlay apply` and `chezmoi apply ~/.claude/settings.json`.

After a `MISSING` or `PLACEHOLDER` line: edit the layer, commit, and apply again in that order. The
last command fails while the Claude settings lack what the layer's fragment declares.

## The leak-guard

The base wires `~/.local/bin/leak-guard` into every commit and push, and it passes everything until
this domain says what to keep out. The first two files below are stubs in `dot_dotlocal/`, and the doctor
fails until each has a pattern of this domain's own. Keep both or neither: with only one of them, the guard
refuses every commit in a strict repository. A domain with nothing to keep out deletes both, and
says so in `CHECKS-LEFT-OUT` (`leak-patterns`). The last two are yours to add:

- `git-leak-markers`: one extended regex on the first non-comment line. Identifiers that must stay
  in this domain's notes repository (its program ids, paths into that repository). Blocked in every
  repository except those the fleet record declares `leakPolicy: notes` or `internal`.
- `git-leak-sensitive`: one extended regex, matched case-insensitively. Terms that must not reach a
  public destination (hostnames, internal service names). Blocked except in `private` repositories
  and on pushes to a private destination.
- `git-leak-policy`: `private-url=<regex>` naming the push destinations that are private (anything
  else is public), `probe-marker=<token>`, a token the markers match that `hook-doctor` plants
  to prove the guard is live, and optionally `mode=warn`, under which the guard reports every
  finding and refusal but lets the commit or push through (`hook-doctor` reads it as WARN-ONLY).
  No mode line, or `mode=enforce`, refuses; any other value enforces and says so.
- `git-leak-allow` (optional): one regex matched whole-line against `<path>:<added line>`, exempting
  a known generated line from the sensitive gate.

Then declare each repository's `leakPolicy` in the manifest, apply, and run `hook-doctor check`.
