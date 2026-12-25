# Starting an organization of seats

A seat is a long-running, named Claude Code session that looks after one project. This page takes a
new private layer from no seats to a first running one. It points to the steps and does not repeat
them.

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

1. Scaffold the layer and fill its required stubs: steps 1 to 3 of
   [Start here](private-layer.md#start-here).
2. In `Devel/mani.yaml.tmpl`, uncomment the seats block. Replace the names, paths, URLs and
   `workstation`. Delete the example entries above it that you don't use.
   - If you rename the director, set `hub`, `request-any`, `request-override`, `never-touch` and
     `slot-arbiter` to its new name in `dot_config/fleet-canonicals/config`. Use it in step 10 too.
3. In each file under `dot_dotlocal/claude/seats/duties/`, replace the lines and delete the
   `FIXME(seat-duties)` line. When you rename a seat, rename its file. In the director's file, list
   each approval that you give it, with the date.
4. In `dot_config/fleet-canonicals/config`, uncomment `handoffs`, `handoffs-search` and `hub`, and
   set `person-name`.
5. If the machine's managed settings allow only managed hooks, do this before you apply:
   - Set `claudeHooks = false` in the [machine data](private-layer.md#machine-data-chezmoi-data).
     The base then wires no hook, and the start file says what a session does instead
     ([the list](../../dot_claude/tooling-reference.md#without-claude-code-hooks)).
   - Leave your layer's own hooks out of its `settings-declared`. Name any that it declared before in
     `retiredHooks`.
6. Apply both layers: step 4 of [Start here](private-layer.md#start-here).
7. Run `sh setup/overlay-doctor` from the base checkout. Fix each `MISSING` and `PLACEHOLDER` line.
   If your layer isn't at `~/.local/share/chezmoi-overlay`, put `OVERLAY_SRC=<dir>` before the command.
8. Create each repository on your Git host. Then run `mani sync` in `~/Devel`, and create the
   handoffs folder that `handoffs` names.
9. Follow [Setting up a new machine](fleet-sessions.md#setting-up-a-new-machine). Do its steps in
   this order: steps 1 to 7, step 11, step 8.
   - Skip its step 3: your file from step 4 is the config. `place-commit` and `stage-check` are
     optional.
   - Its step 7 records each seat's first handoff. For the first seat, in a plain terminal, write a
     kickoff in your own words, commit it and record it:

     ```sh
     cat > ~/Devel/internal/coordination/handoffs/widget-canonical-kickoff.md <<'EOF'
     # Kickoff: widget-canonical
     The project: `widget`, a command-line tool that resizes images.
     Its tracked work: `docs/register/` in its repository.
     First: read its `AGENTS.md` and the open work, then propose the next step.
     EOF
     git -C ~/Devel/internal/coordination add handoffs/widget-canonical-kickoff.md
     git -C ~/Devel/internal/coordination commit -m 'docs: the kickoff of widget-canonical'
     fleet-canonicals init --handoff ~/Devel/internal/coordination/handoffs/widget-canonical-kickoff.md widget-canonical
     ```

   - Its step 11 starts the timer that takes a session snapshot every 15 seconds. `status` and `up`
     refuse to run without a snapshot from the last 45 seconds.
   - If you can't enable the timer, run `fleet-canonicals snapshot` in a plain terminal right before
     each `status` and each `up`.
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

The director comes second, then the program manager and its builder seat. Give each its first handoff
before you start it, as step 9 does for the first seat. Check each as in step 12.

```sh
fleet-canonicals up director-canonical
fleet-canonicals up platform-manager
fleet-canonicals up atlas-builder
```

## Why a plain terminal

`up`, `start` and `init --up` refuse in any sandbox, and a session that writes a new layer usually
runs in one. The refusal names `fleet-canonicals request`, the request queue. **That queue does not
work yet on a new machine:**

- its runner is off until you enable it (step 10 of the setup steps);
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
