# Setting up a seat

This page is for a session that adds or changes a seat, a long-running named session that looks after
one project. No seat loads it at its start. The keys the fleet record uses are in
[`fleet-manifest.md`](fleet-manifest.md); `fleet-decl --check` validates them.

## Adding one

1. A repository has at most one seat that writes it. If two have to, its `AGENTS.md` says which parts are whose.
2. Adding, splitting or removing a seat is Jeremy's decision. Recommend a new one when a project is big enough to
   keep a seat busy. Until then, the seat whose work is nearest looks after it, and the fleet record says so. Only
   Jeremy and the director start, refresh or stop a seat.
3. Choose the role by where the plans can live. If the repository can hold its own plans and records, use a project
   seat. If it can't, such as one that a team shares, use a builder seat with a program manager. Use a program manager
   and builder seats too when most of the work crosses several repositories.

## What the fleet record says

4. The fleet record, a file called `mani.yaml`, gives for each seat:
   - its name, its role, what it looks after, and its program manager if it has one;
   - the repositories it may write, and the data folders it looks after;
   - where it starts, on which machines, and with which model;
   - the file that holds its own duties, if it has any (line 16).
5. A data folder has one seat. If two seats claim the same one, the director asks Jeremy which it is.

## What it can reach

6. The launcher, the program that starts a seat, reads the fleet record. It lets the seat write its own
   repositories and data, and refuses any change to another seat's.
   - The seat's `canonicalWrites` and `canonicalData` folders go into the launch's allowed folders. A launch is
     refused when one of them, or the seat's launch directory, is or lies inside a `liveDataPaths` path of any
     project. That holds through a symlink too, for a glob `allowWrite` entry that can match one, and on
     macOS for paths that differ only in case. `fleet-decl --check` reports the record's own overlap as
     `[liveDataPaths-overlap]`, on macOS without regard to case too.
   - Every repository and data folder the record gives to another seat is refused, to commands and to the file tools.
   - The repository that holds the seat's own launch directory is never refused. A coordinating seat may start there.
   - `.git/hooks` and `.git/config` of each repository it writes are refused, so it can't plant a hook. So are
     those of another seat's repository that it starts in.
   - The file tools are refused `.claude/settings.json`, `.claude/settings.local.json` and `.mcp.json` of each
     repository it writes or starts in, also where the file doesn't exist yet. Such a file starts programs
     outside the sandbox. A person changes it from a terminal, or the private layer's apply writes it.
   - A folder on a network mount is refused to the file tools only. Commands have no grant to write it, and
     a sandbox list that names it would make every command wait for the server.
   - A folder that doesn't exist on this machine is skipped. A seat whose own folder lies inside a refused one is
     not started, and the message names both paths.
   - `fleet-canonicals access <seat>` prints all of it, and where each part comes from. It also prints the
     shared grants that a launch doesn't pass, so Jeremy sees the whole reach before he says yes.
   - After a change to the record, run `access --all --save` before and after it, then `access --compare <before>
     <after>`. Exit 1 means a seat gained access, and the output says what.
7. Anything more goes in the seat's launch file, which holds the settings for that seat alone. Put it in the
   settings that all seats share only when every seat needs it. Write down why it is needed. If it needed
   Jeremy's yes, add his words and the date.
8. The seat that writes the dotfiles makes these changes. The director sends it the need. If the change needs Jeremy's
   yes, he gives it in that seat's session.
9. Don't allow a command that can run any other command, such as `bash` or `python3`. Allow the exact task.
10. `sandbox-grants check` lists any access that nobody declared. Declare it as line 7 says, or remove it.
11. A change to the shared settings reaches a running seat at once. A change to the fleet record or to a launch
    file reaches a seat only when it starts. After one of those, the director refreshes the seat. Resuming would
    reopen the old session, with its old access.

## Its model, and its first order

12. A seat runs the model in the fleet record. That is Opus, unless Jeremy agreed that Sonnet suits the seat. Don't
    change it for one piece of work. Give that work to a subagent on the right model.
13. Only Jeremy allows an exception, such as the Fable model. Write down what ends it, and undo it then.
14. A start or a refresh can carry an order. The launcher puts it above the handoff, and the seat does it first.

## The dotfiles

15. One seat writes the dotfiles, and only Jeremy applies them. The shared settings refuse an apply to every
    session. If that seat can't start, the director gives Jeremy the steps to repair it.

## Where a seat is different

16. Put a difference that holds for anyone who works there in the repository's own file. Put one that holds only for the
    seat after the seat's lines, in ten lines at most. If you can't add a file to the repository, put both there.
17. A difference says how a line of the start file works there. It can't loosen the rules on blocks, Jeremy's yes,
    data, private content, installs or keys. Only a standing yes of his does that, in his words, with the date.
    Never write one for him.

## The keys the seat's lines use

| The lines say | Key |
| --- | --- |
| its role | `canonicalRole`: `director`, `program-manager`, `project`, `builder`, `assistant` or `independent` |
| its program manager | `canonicalManager`: another declared seat |
| the repositories it may write | `canonicalWrites`: project names of the record, one seat each |
| the data folders it looks after | `canonicalData`: directories, one seat each, none of them a live-data path or inside one |
| the file with its own duties | `canonicalDuties`: a path under `${FLEET_SEAT_SETTINGS_ROOT:-~/.dotlocal}` |
| a builder seat's records | `canonicalRegister` and `canonicalDecisions`: one directory each |
| what the director may write | `canonicalOwnFiles`: one line of text, for a director only |

`independent` is a seat that loads none of these lines and has no program manager. It starts with only its
duties file, if it declares one. Once any seat of the record has a role,
every seat needs one, and a launch of a seat without one is refused. The director's line 5 names the repository
that holds its launch directory, with the text of `canonicalOwnFiles`. Its approvals come from its duties file.
An `assistant` seat is one whose owner drives its project. Its lines say that Jeremy makes the creative work. The
seat builds the tooling and does the other work. It builds creative work only where he tells it to. Jeremy
alone orders its work. The director may set its standards, and may refresh, start or stop it, but never orders what
it builds. It needs `canonicalWrites`, may have `canonicalData`, and has no `canonicalManager`: a launch with one is
refused, and `fleet-decl --check` reports `[canonicalManager-role]`. Its lines are its own text, as the director's are,
so the shared lines 5 to 7 are not added. The record still needs one director, which line 5 names.
`fleet-canonicals list` shows the roles, and the launcher's `--help` names the file it writes.

## A builder seat's lines, filled in

The names are made up. Only the places that differ are shown, and the rest is as in the seat's shared lines.

- Line 1: You are `atlas-builder`, the builder seat for `atlas`. You are the expert there, and you build what your orders ask
  for. `platform-manager` is your program manager. It keeps your register in `~/work/platform/docs/register/atlas/` and your decision
  records in `~/work/platform/docs/decisions/atlas/`, where you read them.
- Line 4: You may write `atlas` and no others. Work only on a branch that you or Jeremy started.
- Line 5: Jeremy, the director and `platform-manager` give you orders. You report to `platform-manager`, whoever gave the
  order. The director is `work-director`, the seat that coordinates the others.

Its entry in the fleet record:

```yaml
  atlas:
    canonical: atlas-builder
    canonicalRole: builder
    canonicalManager: platform-manager
    canonicalWrites: [atlas]
    canonicalRegister: ~/work/platform/docs/register/atlas/
    canonicalDecisions: ~/work/platform/docs/decisions/atlas/
    canonicalDuties: claude/seats/duties/atlas-builder.md
```

## Two examples of a difference

The names, quotes and dates are made up.

- **A builder seat in a repository that a team shares:**
  - A team shares `atlas`. Follow its `CONTRIBUTING.md` on branches, reviews and who changes what. Work only on a
    branch that you or Jeremy started. Put an unrelated fix on its own branch.
  - Standing yes: you may push such a branch and open a pull request from it. Jeremy, 2026-01-15: "Push your
    branches and open the pull requests. You don't need to ask each time."
  - Every comment, and every merge, needs Jeremy's yes.
- **A dotfiles seat at work, as the limits in its line 4:** Read the public `dotfiles` repository to understand it,
  and to help with this machine's updates and upgrades. No seat on this machine writes it. If it needs a change,
  ask the director to tell Jeremy what and why.

## Amending the setup

Edit the private layer's source, never the deployed copy, then apply the layer. A running seat takes
a change to its duties or to its record entry at its next start, so the director refreshes it. The
names below are the skeleton's invented ones.

### Change one seat's duties

`widget-canonical` must run the tests before each report. Add this line to
`dot_dotlocal/claude/seats/duties/widget-canonical.md`, which holds ten lines at most:

```markdown
- Run `make test` before you report work as done.
```

### Set a difference for every seat of a domain

Put it in the layer's `dot_dotlocal/claude/CLAUDE.md`. Every session on the machine loads that file,
unless `startFileImport` is `false`:

```markdown
- Where a text of the base says Jeremy, it means Alex.
```

A value of the fleet record that every seat shares, such as the model, goes in
[`canonicalDefaults`](fleet-manifest.md#values-every-seat-shares-canonicaldefaults) instead.

### Propose a change to the lines the base ships

Don't edit the deployed `seat-lines.md`: the next apply overwrites it. Send whoever maintains the
base one item, in the form [`reporting-feedback.md`](reporting-feedback.md) gives:

- **The base item:** line 2 of the project seat's lines.
- **The need:** each change lands through a reviewed pull request.
- **What happened:** the line tells the seat to land without waiting for a yes.
- **What I expected:** a way for a domain to require a review first.
- **How often:** every change.
- **The workaround:** a line in each project seat's duties file.
- **The constraint:** machine policy.
- **Seen or inferred:** seen.

### Add, split or retire a seat

The user decides this. Save the access of every seat before and after, and compare:

```sh
fleet-canonicals access --all --save before.json
# change the record and apply the layer
fleet-canonicals access --all --save after.json
fleet-canonicals access --compare before.json after.json
```

- **Add:** declare the seat and write its duties file. Give it a first handoff (step 8 of
  [Setting up a new machine](fleet-sessions.md#setting-up-a-new-machine)). The compare exits 1 and
  names what it gained.
- **Split:** move a repository, say `tools`, from one seat's `canonicalWrites` to a new seat's. Then
  add the new seat as above.
- **Retire:** first run `fleet-canonicals down atlas-builder` in a plain terminal, while the record
  still declares it. Then delete its `canonical*` keys and its duties file. The compare shows
  `SEAT GONE`. A program manager with no builder left is refused at its launch, so retire it too or
  give it another builder.
