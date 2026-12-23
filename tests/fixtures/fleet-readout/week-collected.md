# Weekly review readout

Window: 2026-12-05T09:00:00Z to 2026-12-07T09:00:00Z · generated 2026-12-07T09:00:00Z by fleet-readout

## 1. The share

36 points in 48.0 hours: 0% to 36% of the weekly limit.

0.75 points per hour against an even pace of 0.60 (100 points over 168 hours), 1.3 times an even pace.

36% of the weekly limit spent at 29% of the week elapsed (resets 2026-12-12T09:00:00Z).

If that rate held, the limit would be reached at 2026-12-10T22:20:00Z, 34.7 hours before the reset.

Modeled points split the window's points by each seat's share of the priced proxy: a model, not a measurement, since the limit reports one fleet-wide number.

| seat | cache read (M) | share of cache read | proxy share | modeled points |
| --- | --- | --- | --- | --- |
| b-seat | 150.0 | 37.5% | 40.0% | 14.4 |
| a-seat | 250.0 | 62.5% | 60.0% | 21.6 |

## 2. What it bought, by project

Points by project are modeled: the window's points split by each project's share of the priced proxy.

Feature and tooling points are a model too: a tooling repository's points are all tooling, and a product repository's split by its feat+fix and tooling commit counts, docs and other counted in neither.

| project | points | commits | feat+fix | tooling | docs | other | feature points | tooling points | in use / built | for Jeremy | History entries | human turns | what it bought |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ~/devel/alpha | 21.6 | 3 | 2 | 0 | 0 | 1 | 21.6 | 0.0 | 2 / 1 | 2 | 3 | 5 | [judge: ~/devel/alpha: in use, for Jeremy, built not in use, one short line each] |
| ~/devel/beta | 10.8 | 1 | own convention | own convention | own convention | own convention | undeclared | undeclared | - | 0 | 1 | 2 | [judge: ~/devel/beta: in use, for Jeremy, built not in use, one short line each] |
| ~/devel/gamma | 3.6 | 1 | 0 | 0 | 1 | 0 | 0.0 | 3.6 | - | - | 0 | 0 | [judge: ~/devel/gamma: in use, for Jeremy, built not in use, one short line each] |

## 3. Each project in a few lines

[judge: ~/devel/alpha: what its week amounted to, in a few lines]

[judge: ~/devel/beta: what its week amounted to, in a few lines]

[judge: ~/devel/gamma: what its week amounted to, in a few lines]

## 4. What drives the usage

- Totals: cache read 400.0M, cache write 20.0M, output 5.0M, 1234 requests.
- Main sessions read 75.0% of cache read and subagents 25.0%; subagents wrote 50.0% of cache write and 40.0% of output.
- The always-on prefix: 43.5% of all cache read was re-reading it (main 44.0%, subagents 42.0%).
- Median startup context: 82.6k tokens in 223 main sessions, 66.5k tokens in 356 subagent sessions.
- Subagents: 20 in all; by model, opus 6, sonnet 12, haiku 1, other 1.
- Opus share of subagent cache read: 20.0%.
- Subagent cache read by agent size: 100+ requests: 3 agents, 60.0%; under 100: 17 agents, 40.0%.
- Priced proxy (the usage tool's input-token equivalents): 90.0M in all, 1.9M per hour.

| seat | requests | average context (k tokens) | share of cache read over 200k | over 300k | peak (% of 1M) |
| --- | --- | --- | --- | --- | --- |
| b-seat | 700 | 187.1 | 49.9% | 7.1% | 40.5% |
| a-seat | 30 | 100.0 | 0.0% | 0.0% | 12.0% |

Dispatches recorded: 7 (the work log records no model tier for a dispatch; subagents by model are above).

## 5. What waits on Jeremy

The next full apply: base <c3> (deployed <c2>).

| entry | project | status | last History | the sentence that names him |
| --- | --- | --- | --- | --- |
| ABC-0002: Second | alpha | ready | 2026-12-06 | Jeremy decides the schema, then alpha-canonical builds it. |
| ABC-0010: Tenth | alpha | blocked | 2026-12-07 | jeremy to review word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word word ... |

unreadable: <TMP>/home/devel/delta/docs/register: register list --open --json exited 1: register: <TMP>/home/devel/delta/docs/register holds no entries -- check --root

[judge: correct any row the heuristic misread, and add what else waits on him that no register names]

## 6. Provisional decisions, to confirm or reverse

| topic | project | date | the decision | decided by |
| --- | --- | --- | --- | --- |
| ABC-0020: Has a call | alpha | 2026-12-06 | Built it. This seat's call, provisional: the cache is 5 minutes. | - |
| backups | alpha | 2026-12-06 | ABC-DR-0031: The backup runs at 02:00 | alpha-canonical |
| backups | alpha | 2026-12-07 | ABC-DR-0034: The logs rotate daily | alpha-canonical |

[judge: for each topic, what Jeremy is asked: confirm or reverse, in one plain line, and drop any row that decides nothing]

## 7. Friction

Happened twice and still open:

| project | the item |
| --- | --- |
| alpha | 2026-12-01, 2026-12-05: the spelling check refused `Colour-It`. |

Closed with no change:

| project | the item |
| --- | --- |
| alpha | 2026-12-02: the port was busy. Change nothing: it is the sandbox. |

The same in several seats:

| project | the item |
| --- | --- |
| alpha | 2026-12-04: The Build was slow! |
| beta | 2026-12-05: the build was slow |

[judge: what was solved, what waits on Jeremy, each fix that went ahead of his order, and the same thing two seats worded differently]

## 8. Sittings

Each sitting's context split into start, resume, work and park: median tokens and each phase's share, against the 7 days before the window. It measures the process, not whether an answer was good.

Seats: the names `fleet-decl --canonicals` prints.

| seat | week | sittings | no park | start (k) | resume (k) | work (k) | park (k) | start share | resume share | work share | park share | minutes | output (k) | subagent input | subagent output |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| total | this | 2 | 0 | 30.0 | 20.0 | 70.0 | 10.0 | 23.0% | 15.4% | 53.8% | 7.8% | 35 | 60.0 | 36.5% | 52.0% |
| total | before | 1 | 0 | - | - | - | - | - | - | - | - | - | - | - | - |
| total | change | +1 | +0 | - | - | - | - | - | - | - | - | - | - | - | - |
| a-seat | this | 2 | 0 | 30.0 | 20.0 | 70.0 | 10.0 | 23.0% | 15.4% | 53.8% | 7.8% | 35 | 60.0 | 36.5% | 52.0% |
| a-seat | before | 1 | 0 | - | - | - | - | - | - | - | - | - | - | - | - |
| a-seat | change | +1 | +0 | - | - | - | - | - | - | - | - | - | - | - | - |

Left out: 1 this week, 0 the week before (`claude-usage-report --phases` lists them with why).

