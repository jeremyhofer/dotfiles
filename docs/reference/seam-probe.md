# Checking a machine with seam-probe

`seam-probe` runs declared suites that measure behavior at a **seam**: a boundary between this
setup's code and a tool it does not control, such as what Claude Code's sandbox lets a session write
or what Claude Code's own worktree tools do. A unit test cannot see a seam, because the other side is
not this repository's code, and nothing announces when it changes. So the way to know what a new
machine, a managed machine or a new Claude Code build actually does is to run the cases there.

This page is the how-to for that check. The full flag and exit-code reference is the tool's entry in
`~/.claude/tooling-reference.md` and `seam-probe --help`. Which grant to add when a case shows a gap
is skill `sandbox-grants` and [`sandbox-grants.md`](sandbox-grants.md).

## Terms

- **Suite:** a directory under `~/.local/share/seam-probe/suites/` holding `suite.toml` and the case
  scripts it names.
- **Case:** one question, answered by running the real tools and reading an **artifact** (a commit in
  git, a marker file, a path's type), never a model's own account of what it did. Each case declares
  `question`, `relies` (what the decision it serves needs to be true: its PASS condition) and
  `bears-on` (which practice or skill depends on the answer). `seam-probe show SUITE CASE` prints them.
- **Arm:** one variant inside a case, such as a plain sandbox and an admin-required one.
- **Regime:** the settings a case's sessions run under. `real` is the machine's own settings, with no
  settings flags; `none` starts no session and runs anywhere.
- **Control:** a step in the same run whose outcome is known (a grant that must work, a refusal that
  must happen). A control that comes out otherwise means the instrument, not the seam, is wrong.
- **Plant:** a deliberate defect that must turn the case FAIL (or VOID, for a plant that breaks a
  control). Running the plants is how a case is **seen red**: a check never seen to fail is of
  unknown value.

## Which cases to run

`seam-probe list` names the suites; `seam-probe list SUITE` names a suite's cases. The ones worth
running on a new or managed machine:

| Suite and case | What it answers | Run it when |
| --- | --- | --- |
| `shared-repo-seats nested-grants` | which settings layers grant which seat sandbox writes, for seats at a repository's root and in its subdirectories, in a plain and an admin-required sandbox | before relying on a repository settings file or a launch file to grant a seat |
| `builtin-worktrees enter-exit` | whether `EnterWorktree` (by name and by path) and `ExitWorktree` (keep and remove) work with worktrunk and every hook off | a machine whose policy allows no custom hooks |
| `builtin-worktrees subagent` | whether a subagent with `isolation: "worktree"` gets its own worktree and can commit there | the same |
| `worktree-takeover no-symlink` | whether any component of `<repo>/.claude/worktrees/` is a symlink, for each declared repository | any machine; starts no session |
| `worktree-takeover exempt-remove` | whether a session's `wt remove --no-hooks --foreground <name>` removes a worktree under the sandbox exemption | a machine whose settings carry that exemption |
| `worktree-takeover claude-worktree`, `local-md`, `bootstrap-timeout` | worktrunk's path: where `claude --bg --worktree` puts a worktree, whether a worktree session sees the root's `CLAUDE.local.md`, whether the bootstrap finishes inside the hook's timeout | a machine that uses worktrunk |
| `session-lifecycle idle-holders`, `completion-hold`, `attached-stop` | what keeps a background session running past the supervisor's idle stop, and whether an attached session is brought back after a stop | before relying on long-lived background sessions; `attached-stop` has manual steps |

Every case but `no-symlink` starts Claude Code sessions, so it is refused inside one: run it from a
plain terminal. Each takes the minutes its `minutes` key declares; `bootstrap-timeout` is `heavy` and
waits for the timing slot.

## Before the first run: the trust prep

A fixture repository needs Claude Code's workspace trust, and worktrunk's hook approval where a case
uses worktrunk, before a session can work in it. Neither can be granted by a script. Run, once per
machine and suite:

```sh
seam-probe trust SUITE
```

It prints, for each fixture the suite declares, a `cd PATH && claude` (accept the trust dialog, then
`/exit`) and a `wt -C PATH config approvals add`. A fixture a first run has not built yet is marked;
run the case once, then `trust` again. A case that finds its fixture untrusted reads SKIPPED and says
which command to run.

A machine whose managed settings set `allowManagedPermissionRulesOnly: true` or disable bypass mode
ignores a session's own permission rules, so its sessions wait on prompts nobody answers. There
`run` and `red` refuse before starting anything (exit 2), naming the file and key; such a machine is
measured only attended, a person answering through `claude attach`.

## Running a case

```sh
seam-probe verify SUITE CASE
```

`verify` runs the red of every plant and then the case itself, back to back, which is the run a
result can be cited from. It reads Claude Code's and worktrunk's versions at the start, before the
red, after it and after the run, and refuses (exit 3) if either changed: a red seen on one build says
nothing about another, since a patch release changes sandbox behavior. It ends VERIFIED, with a line
in `~/.local/state/seam-probe/SUITE/verified.jsonl`, or NOT VERIFIED with the reason.

`seam-probe run SUITE [CASE...]` runs cases without their red; a PASS whose plants have no red
recorded for the current case script, versions and regime reads NOT-SEEN-RED (exit 4), not PASS.
`seam-probe red SUITE CASE [--plant ID]...` runs plants alone, to re-run one that came out wrong.

Results land in `~/.local/state/seam-probe/SUITE/`; `summary.txt` there carries no paths, user or
host names, so it can be shared from a managed machine. Fixtures live only under
`~/.claude-probe-sandbox/seams/SUITE/` and are removed after each case, and every session a run
starts is stopped and removed at its end and on Ctrl-C.

## Reading the verdicts

Each arm ends with one verdict; the case's exit code is the worst of them.

| Verdict | Exit | Means | Do |
| --- | --- | --- | --- |
| PASS | 0 | the artifact shows what `relies` needs | nothing; cite the VERIFIED line |
| FAIL | 1 | the artifact shows otherwise: **a gap** (below) | read `bears-on`, then fix or record it |
| VOID | 3 | a control came out wrong, so the instrument cannot be trusted this run | find out why the control failed; the seam was not measured |
| INCONCLUSIVE | 3 | the evidence could not be read: a missing mark, a step the session never made, a placeholder race between sessions | re-run; a repeat is worth reporting with the case's output |
| REFUSED | 3 | the model declined the prompt | re-run; not a result |
| BLIND / NOT-SEEN-RED | 4 | a plant came out PASS, or a PASS was never seen red | the case cannot detect its failure here; fix the case before trusting any PASS from it |
| DENIED | 5 | a permission rule stopped the step under test itself | a rule on this machine stands in front of the seam; read which one |
| SKIPPED | 6 | a precondition is missing (a tool not installed, a fixture untrusted) | the line names it |

Exits 3 to 6 are about the instrument, never about the seam. Only PASS and FAIL are results.

## Reading a gap

A FAIL means this machine does not do what some practice relies on. `seam-probe show SUITE CASE`
names the practice in `bears-on`. Three readings, in order:

1. **A grant is missing.** Most gaps in the sandbox suites are a write a seat needs and no layer
   grants. Skill `sandbox-grants` says which layer holds which grant; after adding it, run
   `sandbox-grants check`, then `verify` the case again: the check proves the settings carry the
   grant, only the case proves the command now works.
2. **The machine's policy forbids it.** An admin-required sandbox, or managed rules, can make a
   practice impossible on that machine (for example worktrunk's hooks under `allowManagedHooksOnly`).
   Then the practice needs its fallback on that machine, which is what the `builtin-worktrees` suite
   measures; record the gap where that machine's setup is described rather than trying to grant past
   the policy.
3. **Claude Code changed.** A case that passed on an earlier build and fails on this one is a behavior
   change. Check the release notes for the build `verify` recorded, and report it if it is a defect.

## When to run it again

After each Claude Code upgrade, on each machine, for the cases whose `bears-on` you rely on: a run's
reds and VERIFIED lines are keyed to the exact build. And after a change to a case script or a helper
it sources, which retires that case's recorded reds.
