# The incidents behind the rungs

This page holds the incidents behind rung 0, rung 0b and rung 2, moved from SKILL.md without rewording. A pointer such as "rung 0" or a section name in the text means SKILL.md.

## Rung 0: an excluded command that did not run alone

**An excluded command escapes the sandbox only when it runs ALONE**: no `;` or `&&` chain, no
  `$(…)` in its arguments, and no environment prefix (`export X=1; cmd` or `X=1 cmd`). Two instances
  of it: a chained CI-trigger command ("Network is unreachable" for
  the remote node), and `export NX_DAEMON=false; npx nx run …:serve` (served inside a network
  namespace, so the browser could not reach it, and the session concluded serving was impossible).
  The live list is `sandbox.excludedCommands` in `~/.claude/settings.json`; read it, do not guess it.

## Rung 0b: why it is rung zero

**Why this is rung zero:** one evening went to instrumenting a browser stall layer by layer (a daemon,
a helper agent, an OS service, each restarted or removed, then a stack sampler) before a search
found the identical stack in the test runner's tracker, fixed two minor releases after the pinned
version. Every measurement was correct and none was needed. Diagnose a third-party fault only once
you are on a current version and the tracker has nothing.

## Rung 2: long uptime

**Rung 2 deserves more respect than it gets.** Two separate incidents were long-uptime
degradation that presented as *"the internet is slow"* and *"the website is slow"* — one an access
point, one a server, each after roughly seven weeks up — and both were cleared by a restart. *"How long has this been up?"* is the
cheapest question on the ladder and it has the best hit rate.
