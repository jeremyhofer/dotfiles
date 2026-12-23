# Drafting feedback on this base

This page guides you in drafting a feedback document about using this base. It holds whether or
not you run an overlay, a private layer of your own, on top. The document is for whoever designs
and builds the base next. It says what worked and what fell short, and where a seam is missing or
too narrow. A seam is a point where a private layer plugs its own content into a base file. This
page asks nothing more of you: what you do with the document is your choice.

The page assumes nothing about your setup: no employer, no managed machine, no long-running
sessions. Where a part does not apply to your setup, leave it out of the document. A session on
your machine can follow this page, with section "A prompt for a session" as its instruction.

## Keep it generic

The base is public; your overlay and your machine are not. Write in the base's terms: "the base
has no seam for X" is about the base, and says nothing private.

- Name base items only: a seam, a tool, a skill, a page or a behavior, as this repository names it.
- Leave out every value, file content, name, path, host, account and credential.
- Leave out your employer's or client's tools, rules and settings. Name only the class of a
  constraint: machine policy, needs admin, missing tool, or unknown.
- Leave out the state of your own repositories and the names of private projects.
- Where a rule that binds you limits what you may write, that rule wins. Leave the item out.
- Read the finished document yourself, and redact it before any of it leaves the machine.

## How to put it together

Write one short section for each part below, in this order. Skip a part that has nothing in it.

1. **The setup, in base terms.** The base commit you applied and its date. The operating system.
   Whether an overlay runs on top. The parts of the base you use, by the names this repository
   gives them.
2. **What works.** One line for each base item that did its job, so a change to the base keeps it.
3. **What falls short.** One item for each fault or gap, in the form the next section gives.
4. **Seams and opportunities.** Where your overlay or your sessions did something no base seam
   covers. Where a base default was wrong for you. Where a session had to find out something that no
   base skill or page told it.
5. **Friction.** What breaks, is slow, or is done by hand, with how often.

Mark each statement **seen** (you read or ran it) or **inferred**.

## What makes an item useful to build from

Give each item in parts 3 to 5 these fields. A builder can act on an item that has them all.

- **The base item.** Its name as this repository's documents give it, with the page that
  documents it.
- **The need.** What you were trying to do, in one line.
- **What happened.** The error or the behavior, by class. A quoted base error message helps.
- **What you expected.** The result you needed instead.
- **How often, and what it cost.** Every apply, every session, once; minutes lost, or a step done
  by hand.
- **The workaround.** What you did instead, in general terms.
- **The constraint.** What a fix must respect on your setup, by class only.
- **Seen or inferred.**

An item without "the need" cannot be ranked. An item without "the constraint" can produce a fix
that fails on your machine.

## Where the seams are

Each line names a seam or a group of them, and the page that documents it. Read the page's
section before you report a gap, so the item names what exists.

- Machine data, the start file, the shell, Git, tmux, SSH and packages:
  [`private-layer.md`](private-layer.md), its sections of the same names.
- Claude Code instructions, settings, skills, and skills from other repositories:
  [`private-layer.md`](private-layer.md), section "Claude Code".
- Tool configuration, session launches, the context budget, mise and worktree hooks:
  [`private-layer.md`](private-layer.md), the section for each.
- The secret-scan allowances, the publish guard and the writing check:
  [`private-layer.md`](private-layer.md), the section for each.
- What a private layer cannot change: [`private-layer.md`](private-layer.md), its last section.
- How the layers fit, and where each kind of content belongs:
  [`architecture.md`](architecture.md), section "Seams: how a domain plugs in".
- The repository manifest: [`fleet-manifest.md`](fleet-manifest.md).
- Long-running sessions, their handoffs and their sandbox entries:
  [`fleet-sessions.md`](fleet-sessions.md) and [`setting-up-a-seat.md`](setting-up-a-seat.md).
- Sandbox grants: [`sandbox-grants.md`](sandbox-grants.md).
- Clone, worktree, skill and context tools of your own:
  [`replacing-your-own-tooling.md`](replacing-your-own-tooling.md).

Opportunities often sit where these pages stop.

Examples:

- a fragment the base does not include;
- a default you had to override;
- a check with no allowance for your case;
- a tool that assumes a machine like the base owner's.

## A prompt for a session

```text
Draft a feedback document about this machine's use of the public dotfiles base. Follow the base's
page docs/reference/reporting-feedback.md. Read only: change, install, commit, push and apply
nothing.

Write in the base's terms. Leave out every value, file content, name, path, host, account,
credential, employer or client detail, and the state of any repository. Name a constraint by class
only: machine policy, needs admin, missing tool, or unknown. Where a rule limits what may leave
this machine, it wins: leave the item out.

Give the parts in the page's order: the setup in base terms, what works, what falls short, seams
and opportunities, friction. Give each item in the last three parts the page's fields. Mark each
statement seen or inferred. Before you name a seam as missing, read the page that documents it.

Write the document to a file I name, or show it to me. I'll read and redact it before any of it
leaves this machine.
```
