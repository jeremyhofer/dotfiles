---
name: fault-isolation
description: Use when something is slow, broken, unreachable or intermittent and the layer at fault is not yet established — "X is slow", "can't reach Y", "it works from here but not there", "this worked yesterday", a timeout, a hang, a connection refused, a failed push, a performance gate that regressed with no code change. Also use when a test fails or slows only sometimes and might be the shared machine's load rather than the code. Also use before believing any single measurement that localizes a fault, and before instrumenting a misbehaving third-party tool (a browser engine, test runner, library or OS service); first check the pinned version against the latest and search its tracker for the symptom. Covers the rung order (process → host → link → LAN → WAN → remote service), the one cheap command and explicit discriminator per rung, and — most importantly — which rungs are STRUCTURALLY BLIND from which context, so a session does not produce a confident wrong answer from a place that cannot see the fault.
---

# Fault isolation

**Localize before diagnosing.** Every incident behind this skill was eventually localized by improvising
a different sequence of checks from scratch, and several were chased at the wrong layer first — for
days, in one case. The cost is never the check; it is picking the wrong layer and then explaining
evidence away.

**The deliverable of each rung is a DISCRIMINATOR, not a reading.** A number that cannot change your
mind about which layer is at fault has told you nothing, however true it is.

## 0. Before the ladder: is it the INVOCATION?

Ask this first, always, because it is the cheapest and it invalidates everything below it.

- **Was the command wrapped?** A pipe, a redirect, a `;` compound or a wrapper script can change the
  environment a command runs in. Where the agent harness keeps a list of commands excluded from its
  sandbox, that silently moves a command from unsandboxed to sandboxed, and the resulting failure
  **names the remote host**, so it reads as the host being down.
  **An excluded command escapes the sandbox only when it runs ALONE**: no `;` or `&&` chain, no
  `$(…)` in its arguments, and no environment prefix (`export X=1; cmd` or `X=1 cmd`). The live list
  is `sandbox.excludedCommands` in `~/.claude/settings.json`; read it, do not guess it. Two
  instances: `references/incidents.md`.
- **Is this the same context the claim is about?** Interactive vs non-interactive shell, login vs not,
  agent sandbox vs your terminal, user session vs a systemd unit. A `PATH` or `SSH_AUTH_SOCK` that
  exists in one does not exist in the other.
- **Is the tool the current build?** A stale deployed copy fails in ways its source cannot explain.

If any of these is unresolved, stop. You are debugging the harness, not the system.

## 0b. Before diagnosing a third-party tool: are we current, and is it already reported?

When the misbehaving thing is someone else's software (a browser engine, a test runner, a library, an
OS service), spend five minutes on this before any instrumentation:

1. **Which version is pinned, and what is the latest?** Read the lockfile, not memory.
2. **Search its issue tracker and changelog for the symptom in plain words**: the error text, the
   shape ("hangs every N navigations", "stalls exactly 10 s"), the platform version. Include closed
   issues; a fix is usually closed.
3. **If a newer release plausibly fixes it, update first and re-measure.** Updating a dependency is
   routine work, not a cost to avoid; an update that turns out unrelated has still cost less than a
   diagnosis of a bug already fixed upstream.

Diagnose a third-party fault only once you are on a current version and the tracker has nothing
(the evening that earned this: `references/incidents.md`).

**Arch's command-not-found message is not evidence the binary exists.** For a missing command it
prints the package that WOULD provide it and the path it WOULD install to (`extra/pnpm ...
/usr/bin/pnpm`), which reads like "present but not on PATH". Sessions have chased a PATH bug that
way. Settle it with `command -v <cmd>` and `ls -l <path>` before theorizing.

## The ladder

Work down. Stop at the first rung that discriminates — and record which rung answered, because that
is the finding, not the symptom.

| # | Rung | One cheap command | Discriminator — what tells you it IS or ISN'T this layer |
|---|---|---|---|
| 1 | **Process** | re-run it bare, alone, in the foreground | Behaves differently unwrapped → it was rung 0, not a fault |
| 2 | **Host** | `uptime`; `machine-log state <unit>` for each unit you suspect (a session without `machine-log` asks a seat that holds it, through the coordinator); `df -h /` `/tmp` | A unit latched `failed`, a full filesystem, or **uptime past ~30 days** — all three cause "network" symptoms |
| 3 | **Link** | `ping -c 20 <default-gateway>` | **The DISTRIBUTION, not the loss.** The incidents behind this skill ran at **0% packet loss**; the signal was baseline ~3 ms with bursts past 2000 ms. A mean hides it; a loss figure hides it completely |
| 4 | **LAN** | the same ping from a DIFFERENT host on the same segment | Both bad → LAN or uplink. One bad → that host's own link (and note wired vs wireless differ) |
| 5 | **WAN** | ping/curl something outside, from a host proven good at rung 4 | Isolates house-side from provider-side |
| 6 | **Remote service** | hit the service directly, bypassing whatever wraps it | Distinguishes "the service is down" from "our path to it is" |

**Rung 2 deserves more respect than it gets.** *"How long has this been up?"* is the cheapest
question on the ladder and it has the best hit rate (`references/incidents.md`).

**A test that fails or slows only sometimes may be the machine, not the code.** On a machine several
sessions share, read what was loading it at the time of the run before treating the failure as a code
defect: `machine-snapshot since MINUTES` where it is installed (CPU by session and command, pressure,
stalled tasks, 24 hours of history and 14 days of archive behind it, read by `between`; on macOS the memory and thermal pressure levels instead of
/proc/pressure, and no stalled tasks), else the load average and `/proc/pressure/{cpu,memory}` now. Re-run on a quiet machine. A failure that passes there, with CPU pressure "some" above 50% or
memory "full" above 10% when it failed, is load-induced. Report it, with the time, the command and the
snapshot reading, to whoever coordinates the shared machine (on a fleet with a systems hub, that
session), within the day, while it can still change what runs next; the samples stay readable for 14 days.

**Two kinds of run produce this load: browser end-to-end lanes, and test runners whose layers
each size their parallelism as if they ran alone.** The symptom is the same for both: a TIMEOUT,
not an assertion failure, with tests failing at their limit with milliseconds to spare, or a
helper that polls a fixed number of times giving up silently and failing with a message about
something else.

- **Browser lanes:** each runs real browsers, so two or more at once, from different sessions,
  can push a shared machine far past its core count.
- **Stacked parallelism:** count the workers every layer starts, and the process launches, before
  concluding that load is not the cause; "it is only shell suites" does not rule it out.

The measurements for both: `references/shared-machine-load.md`.

Before starting a browser-heavy or wide-parallel run on a shared machine, read the load first, and
follow the domain's rule for when one may start.

## Which rungs are BLIND from where you are standing

This is the part that cannot be automated and the reason this is a skill rather than a tool. A rung
you cannot observe from your context does not return "fine" — it returns nothing, or it returns a
fact about your probe. Both read as "fine".

| Context | Can answer | CANNOT answer, and will mislead you |
|---|---|---|
| Agent Bash sandbox | rungs 0-2 for the local box | **Rungs 3-6: there is no route at all.** `ping`/`ssh` fail identically to a dead host. The PID namespace is also isolated, so `ps` cannot see the real process tree |
| SSH into a box | most rungs for THAT box | Anything needing a GUI session — a consent dialog, a keychain prompt — is invisible, not absent |
| A systemd unit / scheduled job | what its own environment provides | The user's `PATH`, agent socket and session are absent unless explicitly set. A row that answers by hand can ERROR here for that reason alone |
| A check running ON the box | the box's current state | **"The box was never up."** A local check cannot observe its own absence — that needs an external dead-man's switch |

**Agent-sandbox facts that masquerade as facts about the machine:**

- **Each Bash call gets its own network namespace.** A server started in one call keeps running,
  but its socket is unreachable from the next call: `curl` returns 000 and `ss` shows nothing while
  `pgrep` still finds the process. Serve and probe inside ONE call. Comparing
  `readlink /proc/self/ns/net` across calls is a false negative, because namespace ids are inode
  numbers and get recycled; only behavior discriminates. Before blaming the sandbox, check the
  bind address with `ss -ltn`: a dev server bound to `[::1]` only answers on `localhost`, not
  `127.0.0.1`, even unsandboxed. Also: `pkill -f 'pattern'` matches its own command line and kills
  the calling shell; use the bracket trick, `pkill -f '[h]ttp.server 8765'`.
- **Untracked config paths in a clean tree are the sandbox's masks** (character devices or empty
  read-only files, such as `.bashrc` and `.gitconfig`). `git add -A` fails on a device with rc=128,
  and stages an empty file. Stage explicit paths, check a dirty tree with `-uno`, and do not "clean
  them up" from inside a session.
- **`fatal: Unable to create '.../index.lock': Read-only file system` is not the signing lock.** The
  git directory is outside what this session may write. Do not reach for an `allowWrite` grant.
- **A command listed in `sandbox.excludedCommands` (for example `nx serve`) runs in the host
  network**, so a human's browser reaches it; a sandboxed call still cannot.
- **A path can be read-only to the shell but not to the harness**: `Edit`/`Write` may succeed where
  a shell writer fails, silently if it swallows errors.

When the symptom is one of the last four, read `references/agent-sandbox.md`: the causes and the
fixes, including "Recursive task invocation detected" from a stale Nx row.

**So: before reporting "I found nothing", ask whether you could have seen it from here.** State the
limit rather than implying the stronger claim.

## Standing traps, each earned

- **0% loss is not a healthy link.** See rung 3. Loss is the wrong statistic for this failure mode.
- **A post-restart green is not a controlled comparison.** The machine state changed between the arms.
  It establishes *not present right now*, never *fixed*. If a reboot cleared it, the mechanism is still
  unidentified — say so.
- **Before you call a fix proven, run the old and the new version again, one right after the other.**
- **A probe that cannot reproduce the failure has not exonerated anything.** Establish the probe CAN
  detect the failure mode before believing a negative — ideally by making it fail on purpose.
- **A tool one version behind fails in ways its source cannot explain.** Check the deployed artifact
  matches its declaration before debugging its behavior.
- **Stop at the named exception.** When a diagnosis has a standing rule in the operator's own
  instructions (a cause already settled by policy), follow the rule instead of investigating. Rediscovering a settled
  cause is noise, and the rule exists because it was rediscovered too many times.

## Related skills — do not restate them here

- A command that behaves differently than written: **`writing-zsh-commands`**.
- A tool that works on one machine and not the other: **`cross-platform-tooling`**.

---

If `~/.dotlocal/skills/fault-isolation.md` exists, read it: it is this domain's half (the hosts and
links the ladder runs over, the dated incidents, and the related skills specific to this domain). If
it does not, the generic content above is the whole picture.
