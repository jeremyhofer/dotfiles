# Placing handoffs and recording pointers

Open this when you are the hub, or you place, repair or re-stamp a pointer. Path:
`~/.claude/skills/parking-and-handoff/references/placing-and-pointers.md`. Headings follow the
`parking-and-handoff` page's "Where the handoff goes" and "Check it before calling it ready".

## Where the handoff goes

- **Until a hub runs, or where no `hub` is set,** parking is unchanged and the human places. A domain that
  gives placing to another seat than the director names that seat in its half.
- **If you are the hub** (your shell can write the handoffs repository), write
  `<handoffs>/<name>.md` there (it replaces the one before; Git keeps that), commit it, and record it:
  `fleet-canonicals handoff <name> --set <path>`.
- **Placing** copies each seat's newest staged handoff into the handoffs directory as `<name>.md`,
  replacing the one before, and commits it on its own there when
  `place-commit` is on (it never pushes): `fleet-canonicals place --dry-run`, then `place`, run by the
  hub, or on a machine where no hub runs, by whoever can write the repository there. It reads only
  this machine's staging.
  - `follow` places before it queues a refresh or a stop. `request refresh` runs `place --seat <name>`
    in the requester's session before it writes the request, so a hub runs no `place` after it.
  - `--seat <name>` places only that seat's dated handoffs, and reports and prunes only those.
  - It never places an older staged handoff. `place` and `status` name the older ones, which stay in
    staging. "Newest" is by the stamp in the name, and counts the handoff in force. A staged copy
    marked `> **SUPERSEDED**` or `> **PLACED**` is left out.
  - A newest one that the repository's gates refuse leaves the file and the pointer as they were
    (`NOT-PLACED`). Handoffs placed earlier under dated names stay where they are, and a pointer that
    names one still resolves.
  - It never replaces text that is in no commit and in no staged copy (`NOT-PLACED`). Run the command
    the line gives, which keeps the text aside, then `place` again.
  - Where the last commit of `<name>.md` names no handoff and is newer than the staged one, it cannot
    tell which is newer (`NEEDS-JUDGMENT`), and the start gate refuses the seat. Read both.
  - If the staged one is newer, run the `--over` command the line gives. Do not use `stage`.
  - If the file is newer, mark the staged copies the line names with `> **SUPERSEDED**`. Then run its
    `handoff --set` command, if it gives one.
  - `--dry-run` gives the same verdicts and exit status. A commit gate, a hook or a held lock can
    still refuse the real run.
  - It leaves files that are not a canonical's dated handoff for a judgment call (`NEEDS-JUDGMENT`).
  - It repoints each pointer that named the staged copy at `<name>.md`.
  - It then removes each staging copy whose content is in a commit of its placed copy and that no
    pointer names. It keeps, and counts, the rest; `--dry-run` says why for each.
  - With `place-commit` on, the next `place` places an edited staged handoff again, as one more
    commit of `<name>.md`. **So prefer not to edit a staged handoff once it is placed;** if you must,
    tell the hub, and point your pointer at the staging copy only until it is placed.
- **Placement is durability, not continuity, so the hub is not a prerequisite for parking.** `--set`
  only checks that the target exists. A canonical parking while the hub is down or busy leaves its
  pointer on the staging copy and parks normally; the successor resolves it and reads it. What lags is
  only the committed copy, and `$FLEET_STATE` is machine-local and backed up nowhere, so the handoff
  says it is still staged. `fleet-canonicals status` lists a seat's newest as `handoff UNPLACED` until
  it is placed, and names the older ones on a `handoff SUPERSEDED` line.
- **A stub is never placed.** After `init`, or `down` or `refresh` with `--stub`, the pointer names a
  generated stub under `$FLEET_STATE/stub-handoffs/`. The next handoff needs no line naming it.
- **Do not use `Write` or `Edit` to reach a repository your Bash sandbox cannot write.** Those tools
  can reach arbitrary absolute paths, because the sandbox covers only Bash and its children; that is
  exactly why using them to get around it is wrong.
- **Decision-record prefixes:** a bare id in a staged draft holds up every other handoff in the same
  `place` run. Where the repository declares `adr-owners:`, the hub adds the author's prefix to the
  staging copy only after checking each number is in that log (the domain half says how it is done).

## Recording the pointer

The pointer is `$FLEET_STATE/<name>.handoff`: the handoff's absolute path, then a `# set-at <epoch>`
line. It lives **outside every git repository**, so a session whose guard refuses writes to its own
checkout can still record it. With no pointer, or one whose file is gone, a launch starts nothing:
`up` prints `REFUSED <name>` with the reason, on `--dry-run` too, and `refresh` refuses before
stopping anything. Read it back all the same.

- **Type the path. Never resolve it with a glob.** `--set` checks only existence, so a glob matching
  several handoffs records the wrong one and nothing complains. Then read it back with
  `fleet-canonicals handoff <name>` and confirm it is the file you meant.
- **After placement, the pointer must name the placed path with its original `# set-at` stamp.**
  `place` does this. Do not repoint by hand with `--set`, which restamps it: `down` and `refresh`
  compare the stamp to the holder session's start time, so a fresh stamp tells them a successor
  parked when it has not, and the next refresh recycles it with no handoff describing its work.
- **Re-set after editing your own handoff's content.** That is a new recording, so the fresh stamp
  is correct. The gate compares the stamp, not the file, with the session's start, so a handoff
  edited by a session that started after it was recorded still reads as older than that session,
  and the next relaunch is refused.

## Check it before calling it ready

`fleet-canonicals handoff --check <own name>` runs the freshness gate that `refresh`, `down` and `up`
run, and nothing else: it writes, stops and starts nothing. It runs from a seat's sandbox, where the
sessions list omits other seats, by finding the seat's last session through its transcripts.

- A refusal for work after the park is answered with a new park (a fresh `stage`, so a fresh stamp).
  An addendum appended to the handoff, or the same file re-recorded with `--set`, does not move the
  document's stamp, and the gate counts the main-thread tool calls after that stamp (more than 40
  refuses).
- **The hub runs it on every seat before handing the human a refresh**, and hands over only the seats
  that read `READY`; a seat that does not is told to park again. The hub's own handoff is checked the
  same way before it says it may be refreshed.
