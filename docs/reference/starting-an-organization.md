# Starting an organization of seats

This page takes a new private layer from no seats to a first running one. It points to the steps and
does not repeat them.

- **Base:** this public repository, which supplies the tools.
- **Private layer:** your own repository, which `chezmoi-overlay` applies over the base.
- **Seat:** a long-running, named Claude Code session that looks after one project. The other pages
  also call it a canonical.
- **Handoff:** the file that a seat's next session starts from.

## What you need first

- The base cloned to `~/.local/share/chezmoi`. On a new machine,
  `git clone https://github.com/jeremyhofer/dotfiles.git ~/.local/share/chezmoi` clones it and applies
  nothing.
- The tools under [Requirements](../../README.md#requirements), and three more: `jq`, `mani` and
  Claude Code.
- A machine that already has configuration: read [`setup/README.md`](../../setup/README.md) before you
  apply anything.

## Which seats, and in what order

The skeleton's fleet record
([`mani.yaml.tmpl.example`](../../overlay-skeleton/Devel/mani.yaml.tmpl.example)) holds four seats
under invented names. They are commented out, so a layer that does nothing gets none. Start them in
this order:

1. `widget-canonical`, a project seat. It plans and builds one project, and it is useful alone.
2. `director-canonical`, the director. It coordinates the seats and places their handoffs.
3. `platform-manager`, a program manager, then `atlas-builder`, its builder seat. Add this pair for
   a repository that can't hold its own plans, such as one that a team shares.

- Declare the director with your first seat, even if you don't start it yet. Every seat's start text
  names it, and a launch is refused while the record has no director.
- Keep or delete the pair together. Each one's launch is refused without the other.
- To choose a role for another project, read [`setting-up-a-seat.md`](setting-up-a-seat.md).

## From an empty layer to the first seat

1. Scaffold the layer at `~/.local/share/chezmoi-overlay`, fill its required stubs. Commit and push
   it: steps 1 to 4 of [Start here](private-layer.md#start-here). Don't apply yet.
   - Git takes your name and email from this layer, once it is applied. Until then, name them in each
     commit: `git -c user.name='Your Name' -c user.email=you@example.com commit`.
2. In `Devel/mani.yaml.tmpl`, uncomment the seats block. Replace the names, paths, URLs and
   `workstation`. Delete the example entries above it that you don't use.
   - If you rename the director, set `hub`, `request-any`, `request-override`, `never-touch` and
     `slot-arbiter` to its new name in `dot_config/fleet-canonicals/config`. Each key names the seat
     that may do one thing; `request-override`, for one, may ask for another model. Use the new name in
     step 10 too. Where you set `idle-wake-seats` or `request-usage-exempt`, change the name there too.
   - When you rename any seat, change its `canonical`, its `canonicalDuties` path, and each
     `canonicalManager` that names it. `canonicalWrites`, `canonicalRegister` and `canonicalDecisions`
     carry a project's name, not a seat's: change them when you rename the project.
3. In each file under `dot_dotlocal/claude/seats/duties/`, replace the lines and delete the
   `FIXME(seat-duties)` line. When you rename a seat, rename its file. In the director's file, list
   each approval that you give it, with the date.
4. In `dot_config/fleet-canonicals/config`, uncomment `handoffs`, `handoffs-search`, `handoffs-repo`
   and `hub`, and set `person-name`.
5. An administrator's managed settings may allow only managed hooks. That is the key
   `allowManagedHooksOnly` in `/etc/claude-code/managed-settings.json`, or on macOS in
   `/Library/Application Support/ClaudeCode/managed-settings.json`. If it is `true`, do this before
   you apply:
   - Set `claudeHooks = false` in the [machine data](private-layer.md#machine-data-chezmoi-data).
     On a new base that file isn't there yet: run `chezmoi init`, without `--apply`. It asks its
     questions, writes the file and applies nothing. Then edit the file. In step 6, run `chezmoi apply`
     in place of `chezmoi init --apply`.
     The base then wires no hook, and the start file says what a session does instead
     ([the list](../../home/dot_claude/tooling-reference.md#without-claude-code-hooks)).
   - Leave your layer's own hooks out of its `settings-declared`. Name any that it declared before in
     `retiredHooks`, the fragment's list of hooks to remove.
6. Commit and push what you changed. Then apply both layers: step 5 of
   [Start here](private-layer.md#start-here).
7. Run `sh setup/overlay-doctor` from the base checkout. Fix each `MISSING` and `PLACEHOLDER` line
   in the layer. Commit, and apply again. Run `chezmoi apply`, then `chezmoi-overlay apply`. Then run
   `chezmoi apply ~/.claude/settings.json`. It fails while the settings lack something.
   If your layer isn't at `~/.local/share/chezmoi-overlay`, put `OVERLAY_SRC=<dir>` before the command.
8. Create each repository on your Git host. A new, empty one needs a first commit, pushed. Do that
   before its seat starts. A README is enough, since a session's worktrees are cut from a commit. Then run
   `mani sync` in `~/Devel`, and create the handoffs folder that `handoffs` names.
9. Follow [Setting up a new machine](fleet-sessions.md#setting-up-a-new-machine). Do them in order.
   - Skip its step 3: your file from step 4 is the config. `place-commit` and `stage-check` are
     optional.
   - Skip its step 10, the first `up`: steps 10 and 11 of this page take its place.
   - Its step 7 starts the timer that takes a session snapshot every 15 seconds. `status` and `up`
     refuse to run without a snapshot from the last 45 seconds. If you can't enable the timer, run
     `fleet-canonicals snapshot` in a plain terminal right before each `status` and each `up`.
   - Its step 8 records each seat's first handoff. Where your layer signs commits, load the key first
     with `ensure-keys` ([the signing key](private-layer.md#the-signing-key-ensure-keys)).
   - For the first seat, in a plain terminal, write a kickoff in your own words, commit it and record
     it. Name only what exists; a project that has an `AGENTS.md` or tracked work can name those.

     ```sh
     cat > ~/Devel/internal/coordination/handoffs/widget-canonical-kickoff.md <<'EOF'
     # Kickoff: widget-canonical
     The project: `widget`, a command-line tool that resizes images.
     Its repository is new: a README, and no tracked work yet.
     First: ask me what the tool has to do, then propose the first step.
     EOF
     git -C ~/Devel/internal/coordination add handoffs/widget-canonical-kickoff.md
     git -C ~/Devel/internal/coordination commit -m 'docs: the kickoff of widget-canonical'
     fleet-canonicals init --handoff ~/Devel/internal/coordination/handoffs/widget-canonical-kickoff.md widget-canonical
     ```

10. In a plain terminal, write the director's standing stops. Without this file, a seat is told
    to ask the director before any work.

    ```sh
    mkdir -p ~/.local/state/fleet-requests/director-canonical
    echo 'No stop holds.' > ~/.local/state/fleet-requests/director-canonical/standing-stops.md
    ```

11. In the same terminal, start the first seat by name. A bare `up` would start every declared seat.

    ```sh
    fleet-canonicals up --dry-run widget-canonical
    fleet-canonicals up widget-canonical
    ```

    The first command ends with `would start 1`. The second prints `starting` and `started 1`.
12. Check that `fleet-canonicals status` shows `OK` for the seat. Open it with `claude attach <id>`,
    with the id that `status` shows. Its first reply confirms that it took over.

## Start the other seats

The director comes second, then the program manager and its builder seat. Write and commit a kickoff
for each, as step 9 does for the first:

- The director: which seats the record declares, and where the handoffs folder is.
- The program manager: the repository it plans for, and that `atlas-builder` builds it.
- The builder seat: the repository it builds, and that it takes its orders from `platform-manager`.

Then record each and start it:

```sh
cd ~/Devel/internal/coordination/handoffs
fleet-canonicals init --handoff "$PWD/director-canonical-kickoff.md" director-canonical
fleet-canonicals up director-canonical
fleet-canonicals init --handoff "$PWD/platform-manager-kickoff.md" platform-manager
fleet-canonicals up platform-manager
fleet-canonicals init --handoff "$PWD/atlas-builder-kickoff.md" atlas-builder
fleet-canonicals up atlas-builder
```

Check each as in step 12.

## Why a plain terminal

`up` (`start` is another name for it) and `init --up` refuse in any sandbox, and a session that writes a new layer usually
runs in one. The refusal names `fleet-canonicals request`, the request queue. **That queue does not
work yet on a new machine:**

- its runner is off until you enable it
  ([step 11 of the machine steps](fleet-sessions.md#setting-up-a-new-machine));
- a session gets its folder in the queue only when `fleet-canonicals` launches it.

So the session hands you the command, and you run it.

## Before the director runs

The first seat can work before the director runs.
[Before a director runs](fleet-sessions.md#before-a-director-runs) says who does its part. A director
that is declared and stopped still holds the timing slot: requests for it queue until you start the
director or grant them.

## Text that still names the base's owner

The base still calls the user by its owner's name, Jeremy. Your seats will read it.

- **Text:** the start file, the seat lines, [`setting-up-a-seat.md`](setting-up-a-seat.md), the
  skill `parking-and-handoff`, and messages of `asks`, `fleet-stop`, `fleet-readout` and
  `fleet-canonicals`.
- **Fixed in code:** the user's folder `jeremy` in the request queue, the option `--told-jeremy` of
  `fleet-stop`, and the words `on Jeremy` in `fleet-canonicals status`.

`git grep -il jeremy` in the base checkout lists every file. The key `person-name` changes none of
this text. It changes only what `fleet-canonicals idle set` and `land waits` print: they refuse a
wait that names you without saying what it waits for.

To tell your seats who is meant, use the second example under
[Amending the setup](setting-up-a-seat.md#amending-the-setup).
