# When the coordinating seat parks

Open this when the seat the other canonicals report to (the coordinating hub, skill
`fleet-messaging`) parks. Path: `~/.claude/skills/parking-and-handoff/references/coordinating-seat.md`.

A **canonical** is a long-lived, named Claude Code background session that owns one project. The name
is the role: whoever holds it inherits the project and anything queued to it. The fleet record (a
`mani.yaml` read by `fleet-decl`) declares canonicals, and `fleet-canonicals` launches them (skill
`canonical-takeover`).

The coordinating seat is the one all the others message. While it is being refreshed, a message to it
lands on a session about to stop, or on nothing, and the sender is not told. So when that seat parks
for a refresh:

1. **Before the refresh, tell every live canonical to hold messages for it** until its successor
   announces itself. One line each, through the domain's cross-session messaging. List who is live
   first (`ListAgents`, or `fleet-canonicals status`), and name them in the handoff.
2. **The successor's first act, once it has read its handoff, is that announcement:** one line to each
   live canonical saying it is back and held messages can be sent. The launch prompt is generic, so the
   handoff's "Next step" names this step.
3. **Read `scratch-expiring` and pass on what it lists.** It names each folder in the agent scratch
   areas holding a file that ages out within two days. A fleet-exchange folder is named
   `<sender>-to-<receiver>`: tell both seats, in the same message as the hold, that it is going and
   when, so whichever needs it commits it before then (a file there is deleted on its own, unread or
   not). An agent-scratch folder is named for a session's temporary root; name it in the handoff.
   Where nothing is listed, say nothing. Nothing else sends this report: this step is its only reader.

The hold notice asks each peer to do something (hold its messages), so it is sent. A message that only
says a seat parked is not (skill `fleet-messaging`, section 7), except to a hub that doesn't run
`fleet-wait` (skill `parking-and-handoff`, step 4). A peer that receives the hold keeps
what it would have sent. It sends it after the announcement.
Neither message needs a reply. Where sessions cannot message each other, there is nothing to hold,
and this does not apply.
