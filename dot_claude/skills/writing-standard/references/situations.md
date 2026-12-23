# Direction for each kind of text a colleague reads

Read this part and the one section for the text you are writing. These are directions, not
templates: don't turn the points into headings. A team's own template always wins, and so does the
shape of its recent accepted examples.

Each section gives:

- **Reader**: who reads it, and what they do or decide after.
- **Holds**: what it must have.
- **Leave out**: what makes it longer without helping that reader.
- **Length**: a starting point, not a measured rule. The team's recent accepted examples win.
- **Ask**: what to ask the user, only where the material doesn't answer it.
- **User reads**: the whole draft, or only the lines above it.

The weak and better texts are invented. They come from a made-up print shop's software.

## Pull request description

- **Reader**: the reviewer, who decides whether to approve. Later, someone who searches the history
  for why this changed.
- **Holds**: what changes for whoever uses the code, and why now. Its place, if it is one of a series.
  What a reviewer could miss in the diff or be surprised by: a risk, a limit, an odd choice, an unrelated
  change. What was tested, what wasn't, and what a measured number doesn't show.
- **Leave out**: a file-by-file account, the ticket's text, the reviews that ran, praise for the change.
- **Length**: 3 to 8 lines. A one-line change needs one or two. Never longer than the diff.
- **Ask**: Why now? Is there a part the reviewer has to look at hardest? What wasn't tested?
- **User reads**: the lines above it. The whole draft when it changes data, access or a public interface.

Weak: "This PR introduces a robust retry mechanism to the order export. It updates `export.py`,
adds tests and improves reliability."

Better: "Retry the nightly order export 3 times when the warehouse returns a 503. It failed twice last
week, and both times someone reran it by hand. A retry can send an order twice, so the warehouse has
to ignore repeats: please check that part. Tested against a fake warehouse only."

## Review comment, and a reply to one

- **Reader**: the author of the change, who fixes it, answers, or disagrees.
- **Holds**: in a comment, the one problem, when it happens, and what would settle it. Whether it blocks
  the merge. The exact replacement, where there is one. In a reply, the answer first: done, not done
  and why, or a question.
- **Leave out**: praise as padding, what a formatter or linter catches, a second problem, and a
  history of how it was found. In a reply, thanks and a repeat of the comment.
- **Length**: 1 to 4 sentences. One comment for each problem, on its own line of the diff.
- **Ask**: Does this block the merge? Is that your opinion, or the team's rule?
- **User reads**: the lines above it. The whole draft when it disagrees with someone.

Weak: "Great work here! Just wondering if we might want to consider handling the empty case at some
point?"

Better: "`total()` divides by the number of items, so an empty basket crashes it. A basket is empty
after the last item is removed. Return 0 there? This blocks the merge for me."

Weak reply: "Good catch, thanks! You're right that this should be handled, so I've updated it."

Better reply: "Fixed: an empty basket now returns 0, with a test."

## Story

- **Reader**: whoever builds it, maybe weeks later and without the user there. The team, which
  decides its size and order.
- **Holds**: who needs what, and why. How it behaves today. The conditions that show it is done, each
  one checkable. What exists already that the builder can use. The limits, and what it doesn't cover.
  Each open question, with who can answer it.
- **Leave out**: a design the builder can choose, the epic's background, and conditions that fit every
  story, such as "tests pass".
- **Length**: 80 to 200 words. More than 6 conditions often means two stories.
- **Ask**: What can the person not do today? What is out? Is any part of the design already fixed, and
  by whom?
- **User reads**: the conditions and what is out. The rest only where the lines above it point.

Weak: "As a user, I want better search so that I can find orders easily. Done when: search is fast and
intuitive."

Better: "Support staff can find an order by its customer's phone number. Today they need the order
number, and callers often don't have it. Done when: a full number finds every order of the last 2
years; spaces and dashes don't matter; no match says so. Out: searching by part of a number."

## Epic

- **Reader**: those who decide whether to fund it and what comes first. The teams that split it into
  stories.
- **Holds**: the problem, who has it, and what it costs now. The outcome, with a number and where the
  number comes from. What is in and what is out. The largest risks, and what it needs from others.
  The decisions still open, each with who makes it and what waits for it.
- **Leave out**: a list of tasks as the goal, the design, and dates nobody agreed to.
- **Length**: one page, 300 to 500 words. The detail goes in the stories.
- **Ask**: What is different for whom when it is finished? What have you decided not to do? Who can
  say no to it?
- **User reads**: the whole draft. It commits people.

Weak: "Modernize the returns experience to delight customers and drive efficiency across the
business."

Better: "Customers can return a print without calling us. Returns cause 4 of every 10 support calls
(November's call log). Goal: under 1 in 10 by June. In: damaged and wrong prints. Out: refunds to
gift cards. Open: who pays for the return label. Finance decides."

## Design doc

- **Reader**: the engineers who approve or challenge it. Later, whoever changes the system and asks
  why it is so.
- **Holds**: the decision wanted, and by when, at the top. The problem with its real numbers and
  limits. The choice, in enough detail to find its faults. Each serious alternative, and the fact that ruled
  it out. What gets worse and how it fails. How it is rolled out and undone, with what must be true
  before each step that is hard to undo. Each open question, with its owner and what it holds up.
- **Leave out**: a lesson on known technology, pasted schemas and code, alternatives nobody
  considered, and debates that are settled.
- **Length**: 1 to 3 pages for one decision. If nobody could disagree with it, write no design doc.
- **Ask**: Which choice do you expect a fight over? Which options did you drop, and why? What can't
  change? What would be hard to undo?
- **User reads**: the whole draft. Its reasons are the user's own.

Weak: "We evaluated several options and chose a queue, since it is scalable, resilient and an industry
best practice."

Better: "Decision wanted by Friday: put print jobs in a queue. Today the web server waits for the
printer, and at 40 jobs a minute it stops answering. More servers would only move that limit. The cost:
a job can now be printed twice, so each one gets an id that the printer checks."

## Documentation: a how-to

- **Reader**: someone in the middle of the task, often in a hurry, who does the steps.
- **Holds**: what they'll have at the end, and what they need first. Numbered steps, one action each, with the
  exact command. What they see when a risky step worked. How to undo it. A warning before the step it
  is about.
- **Leave out**: how the system works, its history, and other ways to do the same.
- **Length**: as many steps as there are actions. More than 12 steps often means two tasks, or a script.
- **Ask**: What access does the reader have? Where do people get stuck? Has anyone run these steps?
- **User reads**: the steps that change or delete something. Running them once is better than reading
  them twice.

Weak: "Make sure your environment is properly configured, then restart the service as needed."

Better: "1. Stop the printer: `shopctl stop`. It prints `stopped`. 2. Empty the queue:
`shopctl clear`. This deletes waiting jobs, and they can't be brought back."

## Documentation: reference

- **Reader**: someone who looks up one fact and leaves.
- **Holds**: every item, in one order, each with the same parts: name, what it does, type, default,
  limits, and what happens on an error. One short example where the use isn't plain.
- **Leave out**: reasons, advice, steps, and anything that is generated from the code.
- **Length**: complete, with one or two lines for each item.
- **Ask**: Which version does it describe? Where is the true source of these values?
- **User reads**: the lines above it. The session checks each value against the code.

Weak: "`timeout`: Sets the timeout. Adjust as appropriate for your use case."

Better: "`timeout`: seconds to wait for the printer. Whole number, 1 to 300, default 30. After that the
job goes back in the queue."

## Status update, or a message to another team

- **Reader**: someone who doesn't follow this work, and reads it on a phone between other things. They
  act, plan around it, or stop worrying.
- **Holds**: in the first line, what changed for them or what you need, from whom and by when. Then the
  state against the last date given, what is at risk, and the next date. One link to the detail.
- **Leave out**: a list of activities, names of internal parts they don't know, effort, and good news
  that hides a delay.
- **Length**: 2 to 6 sentences. One ask in a message.
- **Ask**: Who has to do something? What did they hear last? May this date be promised?
- **User reads**: the whole draft. It is short, and it speaks for the user or the team.

Weak: "Quick update! The team has made great progress on the migration and we're nearly there. A few
items remain."

Better: "The move to the new address service slips from March 3 to March 10. You need to do nothing
before then. The old service stays up until April. The cause: 2% of addresses fail the new check, and we're
fixing those by hand. Next update: March 6."

## Another kind of text

Decide these before you write: who reads it, what they do after, and what they can't find elsewhere.
Put what you need from them first. Read three recent accepted examples, and match their length.
