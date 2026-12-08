# Fleet status readout

Window: 2026-11-30T10:00:00Z to 2026-12-01T10:00:00Z · generated 2026-12-01T10:00:00Z by fleet-readout

## Seats

| seat | state | handoff | what follows | first in flight |
| --- | --- | --- | --- | --- |
| alpha-canonical | LIVE (working) [judge x] context 20% | 2026-12-01-0900-alpha-park.md | (1) refresh now. | Land the thing |
| beta-canonical | MISSING | - | - | - |

3 sessions in the window

Sessions per seat: alpha-canonical 2, beta-canonical 1

| seat | session | start | end | ctx@1 | ctx@end |
| --- | --- | --- | --- | --- | --- |
| alpha-canonical | aaaaaaaa | 2026-11-30T11:00Z | 2026-11-30T12:00Z | 82000 | - |
| alpha-canonical | aaaaaaaa | 2026-11-30T20:00Z | 2026-11-30T21:00Z | 81000 | 150000 |
| beta-canonical | bbbbbbbb | 2026-11-30T12:00Z | 2026-11-30T13:30Z | 80000 | 120000 |

## Unmerged branches

3 unmerged branches in 2 repositories

| repository | branch | tip date | last fetch |
| --- | --- | --- | --- |
| alpha | feat | 2026-11-25 | 2026-11-30T12:34Z |
| alpha | origin/feat-r | 2026-11-25 | 2026-11-30T12:34Z |
| beta | side | 2026-11-20 | never |

## Registers

| register | project | active | ready | blocked | held | standing | scoped | idea | done | dropped | other | total | over roll-off |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ABC | alpha | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 3 | 1 |
| XYZ | beta | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 0 |

## The timing slot

- Holder: free
- Queue: empty

## Alerts

| check | status | last ping |
| --- | --- | --- |
| fleet: backup | down | 2026-11-29T03:00:00+00:00 |

## Apply state

| machine | instance | deployed head | deployed at | source head here | state |
| --- | --- | --- | --- | --- | --- |
| here | base | aaa1111 | 2026-11-30T01:00:00Z | aaa1111 | current |
| here | overlay | bbb2222 | 2026-11-30T01:00:05Z | ccc3333 | apply pending |
| other | base | aaa1111 | 2026-11-30T02:00:00Z | aaa1111 | current |
| other | overlay | zzz9999 | 2026-11-30T02:00:05Z | ccc3333 | apply pending |

## The usage window

55% of the weekly limit spent, 57% of the week elapsed (resets 2026-12-04T10:00:00Z)

## The CI node

node-status.txt:

- uptime 3 days
- link ok

[judge: node holds announced by the coordinating seat, or "none known"]

## For Jeremy, in order

[judge: each action item for the human, in order: what, when it is due (now or after a named event), and the record holding the recommendation]

## The usage plan

[judge: which seats run to the reset, which stop, and why]

