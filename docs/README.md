# docs

- [`reference/`](reference/): how the repository works. [`architecture.md`](reference/architecture.md)
  covers the three layers, the seams a private layer plugs into, what an apply does, what lands
  where, the checks and how a change reaches every machine. The diagram is in two variants,
  `architecture-light.svg` and `architecture-dark.svg`, generated from one layout by
  `architecture-diagram.py` (run it from the repository root after editing the layout, and commit
  the script and both SVGs together). [`decisions.md`](reference/decisions.md) is the reasoning
  behind the setup: each choice, what else was considered, what it costs, and where it was
  reversed. [`questions.md`](reference/questions.md) answers the questions the README leaves
  open: who the setup is for, what runs where, secrets, agents, the apply tests, trying it safely,
  upkeep and recovery.
  [`fleet-manifest.md`](reference/fleet-manifest.md) is the schema of `~/Devel/mani.yaml`: every key,
  what reads it, what is required, and how to validate it.
  [`setting-up-a-seat.md`](reference/setting-up-a-seat.md): adding, splitting or removing a
  long-running seat: choosing its role, what the fleet record says about it, what it can reach, its
  model and first order, and where it differs from the shared lines, with filled-in examples.
  [`starting-an-organization.md`](reference/starting-an-organization.md): from a new private layer
  to a first running seat, with the skeleton's four seats to copy.
  [`private-layer.md`](reference/private-layer.md) is the how-to for every seam a private layer
  configures: the file, its format, an example, what happens without it, and how to check it.
  [`fleet-sessions.md`](reference/fleet-sessions.md): the long-lived session fleet's roles, the
  handoff lifecycle step by step, where every file lives, what each session's Bash sandbox must
  write, and setting up a new machine.
  [`sandbox-grants.md`](reference/sandbox-grants.md): which settings layers can grant a sandboxed
  session access, the grants the base declares for its own tools, a domain's and one seat's grants,
  and checking a machine with `sandbox-grants check`.
  [`project-secrets.md`](reference/project-secrets.md): one pattern for a project's secrets through
  mise, from an encrypted file or the operating system's keychain.
  [`seam-probe.md`](reference/seam-probe.md): checking what a machine and its Claude Code build
  actually do at the seams the setup relies on: which `seam-probe` cases to run, the trust prep,
  `verify`, reading each verdict, and what a gap means.
  [`repository-layouts.md`](reference/repository-layouts.md):
  standard clone (the fleet layout) or bare container, declaring each, the files a new worktree is
  given, and changing a container over.
  [`standard-clone-changeover.md`](reference/standard-clone-changeover.md): the procedure for
  changing one repository from a bare container to a standard clone: an inventory of what a fresh
  clone would lack, the changeover, restoring from the inventory, worktrees and IDEs, verifying, and
  when the old directory may go.
  [`always-on-context.md`](reference/always-on-context.md): what always-on context must still tell
  Claude and what it no longer needs to, each removal with its evidence and the Claude Code version
  it was checked on, for running the same trim on another machine.
  [`replacing-your-own-tooling.md`](reference/replacing-your-own-tooling.md): mapping a machine's own
  clone, worktree, skill and context scripts onto this setup, and an order to migrate in.
  [`reporting-feedback.md`](reference/reporting-feedback.md): how to draft a feedback document
  about using this base, with or without an overlay: its parts, the fields that make an item useful
  to build from, where each seam is documented, and what to leave out.
  [`writing-for-colleagues.md`](reference/writing-for-colleagues.md): setting up a Claude Code session
  to draft what colleagues read (pull requests, stories, epics, design docs, documentation, updates),
  what to give it, and how to review many drafts with little effort.
