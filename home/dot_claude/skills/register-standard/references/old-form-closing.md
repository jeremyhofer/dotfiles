# The register's old form: the closure condition and the lint

This page holds sections 5 and 9 of the standard for a register in the old form: the closure condition,
with the standing entry and the proof at closing, and the enforcement by `register-lint`. It is for a
register that has not moved to the new form, whose standard is `SKILL.md`. Sections 0, 1, 3, 4, 7, 12 and
13 are on `references/old-form.md`, and sections 2, 6, 8, 10 and 11 on `references/old-form-filing.md`.

## 5. The closure condition

**Written on the way in, not on the way out.** An entry may not leave `idea` without one. Most
arguments about whether something is finished are about a condition nobody wrote down, and while
the work is still hypothetical is the only time it can be written honestly.

### Recoverable, not invented

- **Write one wherever it can be recovered** from what is already known (the entry's words, its
  title, the repository's state, an earlier decision) without making a design decision.
- **Where writing one would settle something unsettled, do not**: that preempts the design.
- **Test outcome against mechanism first.** A condition says what done looks like, never how.
  *"Transactions arrive with no manual capture step"* decides nothing about which provider, so an
  entry with an undecided tool usually still has a recoverable outcome.
- **Unrecoverable means the outcome itself is unchosen**: the work is undesigned, or the entry is
  two threads under one id and needs splitting first.
- **Recovery is often partial.** State the recovered half as binding and mark only the remainder.
- **Recoverability is judged per moment.** Re-test a sentinel when the entry changes shape (split,
  decomposed, a decision landed); a sentinel records a judgment nothing else re-examines.

**Blocked and unwritable are independent.** An entry can be fully gated and perfectly defined:
use `blocked` with a `gate:` and a real condition. Do not park it at `idea` because it cannot start
(that buys the exemption for the wrong reason), and do not give it a sentinel because it is blocked.

### The three sentinels

The section is never blank. When no condition can be written, one of these stands **on its own
line**, followed by what is known, what is not, and why; the second half names the conversation
that has to happen.

| Sentinel | Means | Who owes the next move |
| --- | --- | --- |
| `NONE REQUIRED` | status is `idea`; no condition is owed | nobody |
| `ALIGNMENT REQUIRED` | writing one would decide something undecided | the human who decides |
| `TRIAGE REQUIRED` | inherited without one and not yet examined | whoever maintains the register |

- **Three, not two, because the owners differ.** Folding triage into alignment queues work for the
  decider that needs only a maintainer's half-hour, diluting the one signal that means a person is
  genuinely needed.
- **`TRIAGE REQUIRED` is for a register inherited and set aside**, typically a migration done under
  an instruction not to triage. Whoever is dispositioning entries is looking, so their answer is a
  condition, a partial one, or `ALIGNMENT REQUIRED`, never `TRIAGE REQUIRED`.
- A blank section and an unwritable one look identical; the sentinel is the difference, and it
  greps: `grep -rln '^\(NONE\|ALIGNMENT\|TRIAGE\) REQUIRED' docs/register --include='*.md'`.

### `standing`: work with no end

In place of a closure condition, a `standing` entry states: (1) **what is re-verified**, concretely
enough for someone else to do it; (2) **the cadence**, also in `cadence:`; (3) **the de-standing
trigger**, which always includes *the re-verification stopped happening*. Without all three it is
`active` wearing a label. A `standing` entry whose `verified:` is older than its cadence is stale,
and the lint refuses it, unless it carries `overdue: report` (below).

`standing` is for perpetual *doing*. Perpetual *looking* ("re-check on each major release") belongs
in a revisit list. Report standing entries apart from closing work: a burndown that counts items
that never burn down is not read.

### The cross-project review: one `standing` entry

Where several registers' work weaves together, keep **one `standing` entry** whose re-verification is
the review, in the register that holds the list of registers. Each cycle:

1. Run `register health` over every register this machine holds.
2. Resolve the findings in its own register: type the relations the reports list, close what is done,
   re-verify what went quiet.
3. Send each finding in another register to whoever authors that register. **Never edit another
   project's register from here**: only its own maintainer authors it.
4. File nothing new except through §6's two tests (`references/old-form-filing.md`).
5. Record in the entry's History what was reconciled, and re-set `verified:`.

It carries **`overdue: report`**: a late review is reported by `register health` and as a lint
advisory, and never blocks a commit, because stopping every commit in the register over one missed
cycle costs more than the lateness does. No other entry takes `overdue:`, except the Friction entry (`references/friction.md`). The cadence is the
register's choice; `weekly` suits a busy team's register, `fortnightly` a personal fleet's.

### Closing: the proof is written once

Before an entry moves to `closed/` as `done`, go through its "Done when", for every project and machine
it names. Write in the Resolution a line that starts `**Proof:**`: what was run or opened, and what
happened. Where the proof is already written and nothing has changed since, don't run it again. If
anything is left, the entry stays open, and the gap becomes its next action. A `dropped` entry needs
only its reason.

No fresh reviewer reads every entry at its close. Skill `handing-over-work`, "One check for each thing",
names the three things that get one; the end of a big piece of work is the third. A register whose README
still has the line `Closure review required from: YYYY-MM-DD` keeps that older check until its
maintainer takes the line out.

## 9. Enforcement: `register-lint`

`register-lint [docs/register]` runs on the **commit path** (a pre-commit hook), not in a build
lane: a gate inside a lane goes dark whenever an earlier step fails, and nothing reports that it
did not run.

**Blocking:** `closure-condition`, `undeclared-absence` (prose like "TBD" or "not recorded" with no
sentinel; a heuristic), `sentinel-mismatch`, `conditional-field`, `empty-field`, `yaml-truncation`,
`yaml-invalid`, `artifact-path`, `initiative-id` (a folder under `docs/initiatives/` or
`docs/archive/initiatives/` whose name does not start with an id in this register),
`initiative-folder` (a live folder its entry does not name as `folder:`), `initiative-place` (a live
folder for a closed entry, or an archived one for an open entry), `status-vocabulary`, `location`,
`resolution`, `next-action`, `filename`, `id-integrity`, `required-field`, `date-format`,
`standing-stale`, `not-renamed` (finished entries under `archive/`); for relations,
`relation-unknown` (an id with this register's prefix that is no entry in it), `relation-self`,
`relation-both-ends`, `relation-cycle` (a cycle of `blocks:`), `relation-duplicate-status` (a
`duplicates:` entry that is not `dropped`); and `closure-review`, a `done` entry closed on or after the
README's line `Closure review required from: YYYY-MM-DD` whose Resolution lacks the review line. No
such line, no check: a register opts in on a date of its own, and no entry closed before it is asked
for a review it could not have had. Beside it, `done-when` and `proof` (an `active` entry with no real
"Done when", and a `done` entry with no `**Proof:**` line with real text after it) start from the README's
line `Done when and proof required from: YYYY-MM-DD`, in the same way. Text that is only `none`, `TBD` or
`n/a` is not real. The line is nothing but that phrase and one value; prose that begins so is ignored, and
`done-when-both` (a Body holding both headings) fires only from the same date.
**Advisory:** `triage-debt`, `alignment-owed`, `stale-entry` (an `active` entry unverified for 30
days, `ready`/`scoped`/`blocked`/`held` for 90), `standing-overdue` (the `overdue: report` entry past
its cadence). The prefix is derived from the entries, never
configured.

**What it cannot check:** whether a condition is a good one, whether the tasks reflect the work,
whether an entry should exist, or who filed it. The README's "What is not built" section says so.

**Believe it only after seeing it red.**
1. Reach a green baseline first. On a register with findings outstanding, a planted defect is
   indistinguishable from the existing red, and the exercise proves nothing.
2. Plant a defect at the granularity you are claiming (one bad field, not a whole broken entry),
   watch the lint fail, revert, watch it pass.

A checker that tested only "the heading has text under it" once passed the literal string `TODO`;
that is why the sentinel vocabulary exists.

**Wiring it:**
- **Name the register path in the hook.** An absent register is "nothing to check" and exits 0, so
  a hook pointed at the wrong path is permanently green. Confirm the entry count it prints.
- **Scope it to the pre-commit stage**, so it runs once per commit.
- **A commit that moves the register updates the hook in the same commit.**

**Moving or folding a register breaks things outside it.** Relative links in moved content resolve
one level short; repair each by resolving it against the new location, not by assuming a uniform
depth shift. Before retiring an old register file, enumerate every tracked file citing it, and
prefer a redirect to a deletion.

**Tooling is a size question.** Below roughly twenty open entries, `register list` is enough; the
README says which regime the register is in. A migration that crosses the threshold does not make a
new aggregate tool due in the same commit.
