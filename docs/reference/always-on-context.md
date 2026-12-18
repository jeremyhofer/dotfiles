# What always-on context must tell Claude, and what it no longer needs to

Every Claude Code session loads its always-on context before it reads the task: the global
`CLAUDE.md` and everything it imports, the project's `CLAUDE.md` or `AGENTS.md` and their imports,
the memory index, and the skill listing. All of it is paid for on every request, and an instruction
that the model or the harness already supplies costs those bytes and dilutes the instructions that
matter. This page records the outcome of trimming that context on one setup, in two lists:

1. **What no longer needs to be said**, because something else already says it or the model already
   does it. Each entry gives its reason, the evidence, and the Claude Code version it was checked on,
   so it can be re-checked after an upgrade.
2. **What still must be said**, because the failure it prevents gives the session no signal from
   inside the task.

The lists are kept as trims land. They are written so they apply to any machine with this base, so
the same audit can be run elsewhere.

**Dated record.** The rows below name the standards files and the tool list as they were when each trim
landed. Those files were retired on 2026-12-17: `~/.claude/CLAUDE.md` is now the start file, and nothing
imports the tool lists. A row stays as the history of what was cut and why.

## The test

A rule earns a place in always-on context only if **its failure is invisible from inside the task**:
the session gets no error, no tool refusal and no prompt telling it that it is going wrong (an index
left stale behind a corrected page, a check never seen to fail, a search that silently matched
nothing). A rule whose need shows from inside the task (a tool's error, a command's refusal, a task
type that announces itself) belongs where that situation reaches it: a skill, a tool's own help, a
repository's docs. At most a one-line pointer stays, and only when the existence of that path is
itself invisible.

Two more limits:

- **Content moves into a skill only once that skill is shown to load** when the situation arises (a
  reached-for test on the real configuration, not an argument).
- **A skill whose description is not in the listing cannot be reached by description.** Claude Code
  builds one skill listing capped at about 1% of the context window (each entry at most 1,536
  characters). Over the cap it drops the descriptions of the least-used skills and lists them by name
  only. A new skill starts with no use, so on a full listing it starts name-only: moving content into
  a new skill can make it unreachable. Read the delivered listing (the `skill_listing` attachment in a
  session transcript) before planning a move. Source: code.claude.com `docs/en/skills.md` and
  `settings-reference.md`, read 2026-12-11; measured on Claude Code 2.1.346.

## 1. What no longer needs to be said

Classes: **HARNESS**, Claude Code's own prompt or tool text already says it; **TOOL**, a tool or MCP
server delivers it to the session itself; **DUP**, another always-on file already says it, so one
copy is enough; **LISTING**, a skill description nobody uses, taking listing room from one that is;
**EVIDENCE**, the incident narrative beside a rule, removed after a removal probe found the rule
followed as well without it. **SKILL**, a situational rule cut to a stub pointing at the skill
that carries it, after a reached-for test showed sessions reach that skill with the stub, and fail
to when every pointer to it is cut.

| What was removed | Class | Evidence | Checked on |
| --- | --- | --- | --- |
| How the Bash tool's background mode works (a backgrounded command keeps running across turns and wakes the session when it exits; no `&` needed). Kept: why to prefer it over a hand-written `> file 2>&1; echo $?` chain, which matches no allowlist entry | HARNESS | The Bash tool's own description carries the mechanics verbatim | 2.1.346, 2026-12-11 |
| A project's generated tool block (here Nx's, written into `CLAUDE.md` between marker comments): that the tool's MCP server exists | TOOL | The MCP server's own instructions reach every session that loads it | 2.1.346, 2026-12-11 |
| The same block: run the tool through the package manager | DUP | The project's `AGENTS.md` already names the entry point | 2.1.346, 2026-12-11 |
| The same block: where a plugin's notes live, and the docs tool's usage list | DUP | Needed only when writing a plugin, which the tool's own plugin skill covers | 2.1.346, 2026-12-11 |
| Project files restating a global rule (research a question needs without asking first; a check never seen to fail proves nothing) | DUP | The global layer states each rule, and every session in the project loads it | 2.1.346, 2026-12-11 |
| A second full copy of a rule kept in two always-on files (cited checks; the pause rule's precedence; spelling at commit; a procedure done twice gets a tool; who writes the dotfiles; the signing rule). One file owns the rule, the other keeps a pointer or nothing | DUP | Both copies load into every session; the owning copy was kept whole | 2.1.346, 2026-12-11 |
| Descriptions of bundled skills nobody on these machines invokes, set to name-only with the `skillOverrides` setting: `claude-api`, `claude-approvals`, `dataviz`, `eval-builder`, `fewer-permission-prompts`, `keybindings-help`, `loop`, `plugin-authoring`, `run`, `schedule`, `simplify`, `update-config`, `workflow-authoring` | LISTING | Invocations across every transcript on the workstation: at most 4 each, most 0. The listing stays at its cap; the room went to ten skills that had been name-only. Kept with a description: skills whose description carries a guardrail (e.g. "never call it yourself", "only when asked"), which a bare name drops | 2.1.346, 2026-12-11 |
| `standards/corrections.md`'s incident narratives and its "why the obvious check misses it" explanations (9,488 bytes to 5,309). Kept: every rule, the six-layer table's layers and relations, each "How to apply", and one clause saying why the author of a correction misses its stale copy | EVIDENCE | A removal probe on a no-shell copy of the reverse-direction scenario, 10 runs per arm, graded from the page's end state: body corrected 0 of 10 without the file, 10 of 10 with it, 9 of 10 with the stripped file (two-sided p = 1 against the full file; the one miss did the reverse check and asked before editing). Ten runs exclude only a large loss, and the scenario reaches only the reverse check and layer 2, not the rules beside most of the removed text | 2.1.346, 2026-12-12 |
| The mechanics of deleting a merged branch on every remote (why the remote ref survives a worktree's removal; why an ahead/behind count misleads), in `standards/sessions.md` and the home knowledge base's rule on its remotes. Kept: the rule (every remote, the same sitting, confirmed with `git ls-remote`, never an ahead/behind count) and a pointer to skill `working-in-worktrees` | SKILL | Should-fire cases naming neither the skill nor its triggers, 3 runs each: the skill reached in 9 of 9 trials with the stubs, and in 3 of 9 with its description detuned and every always-on pointer to it cut (one-sided Fisher p = 0.0045) | 2.1.346, 2026-12-12 |

Re-check an entry when Claude Code changes the text it rests on: a HARNESS entry when the tool
description changes, a LISTING entry when the listing's cap or ordering changes. The generated
block may return if the tool's `configure-ai-agents` command is run again; remove it again.

**Caveat on the LISTING row:** the invocation counts are one person's machines. Another machine
that uses these skills should keep their descriptions; the setting belongs in that machine's own
settings layer, not a shared one.

## 2. What still must be said

Each of these fails with no signal from inside the task. They are kept on that argument, not on a
measurement that the model fails without them: only a removal probe would show that, and one has
been run, on the correction rule alone (every session missed the stale page without the rule, none
with it; the EVIDENCE row above).

- **Verify before asserting, with the cheapest check that could falsify the claim**, and never relay
  another agent's claim unchecked. A wrong claim reads exactly like a right one.
- **A check counts only once it has been seen to fail** on a deliberate defect, at the granularity
  claimed, then pass after the revert. A check that cannot fail still prints green.
- **A probe run in a different context than the claim** (another shell, login state, sandbox) proves
  nothing; check that the control can see the failure at all.
- **Enumerate by listing, not by a guessed pattern**; an anchored pattern under-matches at exit 0.
  Searches that honor `.gitignore` return nothing, silently, inside ignored trees.
- **Re-measure a control next to the treatment**, not against an earlier run on a machine that may
  have drifted.
- **A check reachable only inside a build lane goes dark** when an unrelated earlier step fails; put
  cheap structural checks on the commit path.
- **Read the artifact, not its author's summary of it**; the author's summary drops what an outside
  reader looks for.
- **A correction is finished only when every restatement is corrected in the same edit**: summaries,
  index lines, handoffs, memories. The stale copy is usually the one read first.
- **A broken reference has two causes with opposite repairs** (the target moved, or its subject was
  finished); a bulk relink fixes the second one wrongly.
- **Decide routine choices and proceed; escalate only on the named triggers**; a guardrail's refusal
  is a decision, not an obstacle to route around; an environment fault is a stop.
- **A pause does not authorize killing work already running**; commit is the one unconditional step.
- **A delegate's prompt must carry the quality bar** (teach, define terms), and a delegate's work
  ends with its report, background jobs included.
- **Treat a terse reply in async chat as possibly answering an earlier message**: ask when ambiguous.
- **Never fall back to an unsigned commit** in a repository that requires signing.
- **Facts the session cannot discover**: who the user is and what they want, which machines exist,
  which tools are installed and their binary names, which sessions own what, where the knowledge
  base lives.

## 3. Not yet decided

- **Incident narratives** ("Measured: ..." paragraphs and dated quotes beside a rule): kept until a
  removal probe shows the rule is followed as well without them, then removed without a further
  decision. The setup's standards say the measurement is given with each rule because the evidence
  is why the rule exists. `corrections.md`'s went on such a probe (the EVIDENCE row); every other
  file's are still in place.
- **Situational rules** (register filing, settings-change timing, knowledge-base writing, worktree
  removal): candidates to move into the skill each one fires with, once that skill passes a
  reached-for test and still carries a description in the listing. Deleting a merged branch moved
  (the SKILL row). For register filing and knowledge-base writing the test cannot decide: sessions
  reached both skills from their names alone, with every pointer cut, so it was never seen to fail.
- **Possibly harness-supplied guidance** (keep replies brief; follow the brainstorm, spec, plan and
  test-first flows): a removal test is owed, since the harness text is not fully visible from a
  session.
