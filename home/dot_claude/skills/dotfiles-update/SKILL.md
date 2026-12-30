---
name: dotfiles-update
description: Use when pulling or updating dotfiles on a machine — after `git pull` in the chezmoi source, when catching up a machine that has been dormant, before or after `chezmoi apply` / `chezmoi-overlay apply`, or when something worked on one machine but not another after an update. Walks what to re-check, what the changelog says changed, and why an overlay can be left behind by a base update.
---

# Updating a machine's dotfiles

## The asymmetry that causes every surprise

**The base propagates automatically. The private overlay does not.**

A base update can start expecting a piece that only the overlay can supply — a renamed file, a newly
required config, a signing key. Nothing pushes that into your overlay, so the machine ends up
carrying a base that expects something its overlay never grew. It usually shows up later, as one
machine behaving differently from another for no visible reason.

That is what this walk is for.

## The walk

```sh
# 1. Where am I now? (note this BEFORE pulling)
git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short

# 2. Pull both layers
git -C ~/.local/share/chezmoi pull --ff-only    # refused? history rewritten: see 2026-10-01 in CHANGELOG-2026-10.md at origin/main
git -C ~/.local/share/chezmoi-overlay pull --ff-only     # if this machine has an overlay

# 3. Read what changed FOR YOU
#    CHANGELOG.md in the base — only the entries dated after your last apply.
#    It starts at the date its head gives. If your last apply is older, read the
#    CHANGELOG-<month>.md files beside it too, back to the month of that apply.
#    Entries marked ACTION need something done, usually in the overlay.

# 3b. If a diff or apply warns "config file template has changed", regenerate that instance's
#     config first (`chezmoi init`, `chezmoi-overlay init`): a template now reads a value the old
#     config lacks, asked for once. Skipped, the apply stops on "map has no entry for key".

# 4. See what would change, per instance — they are separate
chezmoi diff
chezmoi-overlay diff

# 5. On macOS, if the diff touches the Brewfile: install what it now declares BEFORE applying.
#    This names the pulled copy. ~/.homebrew/Brewfile is still the old list here.
f=$(chezmoi source-path ~/.homebrew/Brewfile) && brew bundle --file "$f"

# 6. Apply
chezmoi apply                             # short Claude settings fail it: still go on
chezmoi-overlay apply                     # may carry the repair
chezmoi apply ~/.claude/settings.json     # must pass

# 7. Confirm the overlay still satisfies the current standard
sh ~/.local/share/chezmoi/setup/overlay-doctor
```

Step 7 is the one people skip, and it is the one that catches the asymmetry above. `overlay-doctor`
is read-only, so running it is always safe.

The changelog is a promise the publisher checks before every publish (`setup/publish-check`): every
commit that adds, deletes or renames a deployed file has an entry. So when step 4's diff shows a new
or removed file, a new tool or a new skill that no entry since your last apply explains, that is a
defect in the base, not something to work out alone: report it to whoever maintains the base, with
the file and the commit (`git log --oneline -- <path>`).

Step 5 has its own backstop now: a `run_before_` script checks, on macOS only, that every Brewfile
formula marked `REQUIRED` (its header explains the marker) is on PATH, and refuses the apply by name
if one is not — so a skipped `brew bundle` fails at step 6 with one clear message instead of
somewhere unrelated, later. If you see that refusal, it means exactly step 5 above was skipped.

## Catching up a machine that is far behind

A machine weeks behind has several changelog entries to act on at once, and one of them can make the
apply itself refuse. Take it in this order:

```sh
git -C ~/.local/share/chezmoi log -1 --format='%h %ad' --date=short    # note it: read the changelog back to here
git -C ~/.local/share/chezmoi pull --ff-only
# Read CHANGELOG.md from the top down to that date. List every ACTION before touching anything.
# If that date is before the start date in its head, read the CHANGELOG-<month>.md files too.
chezmoi init                                          # regenerate the generated config from the pulled templates
# macOS: install what the pulled Brewfile now requires
f=$(chezmoi source-path ~/.homebrew/Brewfile) && brew bundle --file "$f"
exec zsh -l                                           # a new login shell, so PATH changes take effect
f=$(chezmoi source-path ~/.local/bin/fleet-decl) && "$f" --check   # the manifest the git hooks read
sh ~/.local/share/chezmoi/setup/overlay-doctor --machine   # BEFORE the apply: what can this machine do?
chezmoi-overlay git pull                              # if the machine has a private layer
sh ~/.local/share/chezmoi/setup/overlay-doctor        # BEFORE the apply too: cross-layer conflicts
chezmoi diff        # read it; a long diff is expected after weeks
chezmoi apply
chezmoi-overlay diff && chezmoi-overlay apply         # if the machine has a private layer
chezmoi apply ~/.claude/settings.json                 # fails while the layer's settings are not merged
sh ~/.local/share/chezmoi/setup/overlay-doctor        # overlay compliance, then the assessment again
```

**When the changelog or an archive has a "Catching up from <date> in one pass" section** whose
starting date is LATER than the date of the commit you noted, follow it rather than assembling the
ACTION list yourself: it is written for a machine whose base predates that date, and orders the steps of every
entry from that date on, private-layer edits before the apply and the terminal steps after it.
Entries between your commit and that date are not in it, so read those first; an entry newer than
the section is still yours to read too. If your commit is at or after its starting date, your
machine already applied its early steps: skip the section and read only the entries after your
commit.

**Before the apply:** the full `overlay-doctor` can report a `CONFLICT`: fix it in the overlay
repository first. Install the Brewfile first, and run the manifest check from the pulled source.
When a step here is in doubt, the apply prompts to overwrite a directory, or commits are refused
afterwards, read `references/catching-up.md`: why the doctor runs before the apply too, and why the
Brewfile and the manifest check come first.

**If `~/.claude/CLAUDE.md.before-base` appears after the apply,** the base has replaced a hand-kept
global `CLAUDE.md`. Move what belongs to this machine's domain into `~/.dotlocal/claude/CLAUDE.md`
(through the overlay, if there is one), which the base file imports, then delete the copy. Until then
those instructions are not loaded. Without an overlay the human writes that file: a session's file
tools are denied `~/.dotlocal/claude`.

**Who runs what, when an agent is helping.** Claude Code's sandbox normally write-protects its own
configuration (`~/.claude/settings.json`, `~/.claude/CLAUDE.md` and similar), which the apply writes. So
an agent session reads the changelog, runs the read-only checks and reads the diffs. It drafts the domain
fragments in the overlay's source. The human runs `brew bundle`, both applies and the two probes in an
ordinary terminal.

**Why the assessment runs twice:** before the apply it shows what the machine brings (which git runs,
whether its configured hooks fire, which tools are missing); after, it confirms the apply changed what
it should. A git older than 2.54, or one earlier on `PATH`, skips every configured hook silently,
which looks exactly like a working machine.

**Then measure what Claude Code does here**, in an ordinary terminal rather than inside an agent
session (whose sandbox changes what can run):

```sh
claude-context-probe            # which context files, imports, rules and skills load
claude-context-probe --fleet    # background sessions, their listing, resume, settings env, models
```

**Report back** the doctor's assessment and both probes' summaries by retyping or reading them out.
They carry versions, verdicts and key names only, never paths or values from the machine, which is
what makes them safe to move off it.

## Applying: in full, on every machine, after the push

- **Apply everything, both instances, every time.** A targeted apply (`chezmoi apply <path>`) leaves
  "what is deployed here?" unanswerable, because the answer becomes a list of paths nobody kept.
  After a full apply of both instances the answer is "the pulled head", and drift cannot build up.
- **On every machine that consumes the change, together.** A change applied on the machine it was
  written on reaches the others only when someone pulls and applies there, and nothing announces
  that it has not. A dotfiles change is done when every consuming machine has applied it, not when
  it is pushed.
- **Push both repositories before handing over the apply.** Another machine applies what it pulls,
  so an unpushed commit reaches this machine and silently not the others.
- **Not while a machine is doing work.** An apply replaces scripts and config under whatever is
  running; on a machine that runs builds or jobs, check that none is in flight first.
- **While an apply runs, leave its source checkout alone until post-apply reports.** The base's
  after-apply suites (`tests/post-apply.sh`) run detached, from the live source checkout, not from
  a frozen copy. A landing that moves that checkout's `main` while they run swaps files under the
  suites and mixes two heads into one result. So on the applying machine, a landing waits for the
  ledger's `post-pass` or `post-FAIL` (`apply-status`), not for `deployed`. A push waits only until
  every other applying machine has pulled, because each one applies its own checkout, not the
  remote. A run of `publish-check` from the source checkout is the same case: it runs the suites
  there too, so nothing lands in that checkout until it ends.

## Things that will bite

- **`chezmoi update` is refused**, after its pull, because its apply runs no `apply` hook. Run
  `chezmoi update --apply=false`, then `chezmoi apply`. A machine whose config predates the refusal
  needs `chezmoi init` once.
- **`chezmoi apply` does not apply the overlay.** Two instances, two commands. A clean `chezmoi diff`
  says nothing about the overlay.
- **The base's apply runs test suites through Nx, before and after.** The pre-apply hook
  (`tests/pre-apply.sh`, the generated config's `hooks.apply.pre`) runs the fast tier and the
  `critical` slow suites, `--dry-run` included. The post-apply hook runs the other slow suites after
  the apply, uncached. Before the apply, a suite replays from cache when its inputs did not change
  since it last passed on this machine in the same context (a terminal, or a sandbox). The apply is
  refused without the Node the repository pins (`[tools] node` in `mise.toml`), naming the install
  command. A failing suite before the apply aborts it with nothing written, and names the suite, its
  log and the re-run command: fix the source, or stop and report, rather than look for a way past it.
  `apply-status` shows the latest apply per instance. `apply-status wait --since <time>` returns 0
  when both instances deployed, 1 when one was refused and not retried, and 3 on a timeout. On a
  machine with no overlay, pass `--instances base`. A machine whose config predates the hooks needs
  `chezmoi init` once; until then its apply runs no suite. For the cache, the report log,
  `apply-status`'s time formats, or another machine's ledger, read `references/apply-suites.md`.
- **A failing external stops the whole apply, before it changes anything.** `--exclude=externals` doesn't
  get past it.
- **On "SHA256 mismatch", or `file exists` or `permission denied` in `~/.cache/chezmoi`, report first:**
  something may have changed that cache. Then, from a terminal, run
  `mv ~/.cache/chezmoi ~/.cache/chezmoi-refused-$(date +%s)` and the same apply. If it fails again, stop:
  never change the pin's sum to pass.
- **In a session, `chezmoi diff` can fail to write `~/.cache/chezmoi`:** add `--cache "$TMPDIR/chezmoi-cache"`.
  For the rest, and an error that names SSH, read `references/apply-suites.md`.
- **Never edit the deployed file to "fix" an update.** Edit the source and re-apply, or the next
  apply silently reverts you.
- **A machine that has been dormant a long time** should not trust the changelog to be complete for
  that era. Run the doctor and both diffs and believe those instead.

## After updating

Open a **fresh shell** before judging whether something is broken — shell config only takes effect in
a new one, and half the "the update broke X" reports are a stale shell.

If a change did not take, check in this order: (1) did you apply the right instance, (2) is the file
managed at all (`chezmoi managed | grep <name>`, then the overlay's), (3) is it ignored on this
machine by a capability flag, (4) did you edit the deployed copy by mistake.

## Recording a change for others

If **you** make a change that will require action on another machine — a rename, a moved file, a new
required overlay piece — add an entry to `CHANGELOG.md` in the base, marked **ACTION**, in the same
commit. It is the only channel another machine has; a machine cannot infer from a diff what it was
supposed to do about it.

Keep `CHANGELOG.md` small:

- When it passes 400 KB, move the oldest whole months into their `CHANGELOG-<year>-<month>.md` files.
- When only the present month and the last month are left, move the oldest whole days into their
  month's archive.
- When you move entries, change the start date and the list of archives in its head.

## Machine-specific detail

If `~/.dotlocal/skills/dotfiles-update.md` exists, read it for this domain's specifics — where the
sources and remotes are, and what this machine's update actually involves.
