## Correction propagation

### The rule

Correcting a claim is not finished when the body that states it is fixed. It is finished when
**every place that restates or DEPENDS ON that claim is corrected in the same edit**: frontmatter
descriptions, index lines, portfolio rows, tables of contents, README command lists, handoffs, and
same-document cross-references. A body fix that leaves its own index line asserting the old claim
is not a completed correction; it is a narrower instance of the drift the fix was meant to remove.

### The one principle underneath all of it

**The body OWNS the claim; every other layer derives from it or points at it.**

### The layers

The chain is multi-hop, and propagation is checked across the whole chain, not just the next link
downstream of whatever you happen to be editing.

| # | Layer | Relation |
| --- | --- | --- |
| 1 | the body | **owns** the claim |
| 2 | embedded summary: frontmatter `description:`, header comment, doc-string | restates |
| 3 | index line, portfolio row, TOC, README command list | restates |
| 4 | **handoffs**, outside the store entirely | restates |
| 5 | same-document cross-reference: "as described below", "the cleanup pass", "see §" | **depends**, does not restate |
| 6 | **the per-project memory store**, `~/.claude/projects/<key>/memory/` | restates |

**The author of a correction is the WORST-placed person to notice its derived layer is stale:** they
hold the corrected version in mind, so the edit feels finished. So the check is mechanical or it is
prompted from outside; "remember to propagate" is the one form that has never worked.

**Layer 6 needs a different trigger, because a sweep cannot reach it.** So the trigger is **the
COMMIT: when a commit closes, fixes or removes something a memory asserts, amend that memory in the
same sitting.** Not at a later audit: nothing schedules one, and nothing propagates a commit into a
store.

**And when reading any memory that asserts an ABSENCE** ("nothing in the repo says…", "no gate
covers this", "not adopted", "not merged"), **re-verify the absence against the artifact before
relying on it.**

**How to apply.** After editing any file that has a summary or pointer entry anywhere, grep every
layer between the edit and the outermost index for the claim just changed, **in the same edit**,
not as a follow-up. Include the handoffs directory, not just the store. When a handoff carries a
*conditional* instruction ("if X is fixed, correct that memory"), treat the condition firing as an
edit to that handoff. Where handoffs are reached through a recorded pointer, re-record the pointer
after editing a handoff's content; a stale pointer time is a separate failure, and a launch guard
that checks it will refuse.

### The check runs in BOTH directions, and the reverse one is worse to skip

Correcting a body means propagating outward to every restatement. Correcting a restatement means
opening the file it points at and checking the body agrees.

The actionable core: editing an index line either propagates a fix already made upstream (benign)
or papers over an upstream defect never fixed (malignant), **and you cannot tell which from the
index alone.** That inability, not symmetry as a principle, is what makes the reverse check
mandatory every time a restatement is touched.

### Layer 5 in full: a body can go stale against ITSELF

Layers 2-4 restate a claim they do not own, so they contradict it when it changes. A
cross-reference does the opposite: it asserts nothing about the claim's content, so it breaks when
the target section changes **shape** rather than its facts.

**The rule: when a section changes SHAPE, grep the same document for references TO it**
(`below|above|the .* pass|described|see §`) and check each hit still describes what it now points
at, in the same edit. **In practice this is found by reading, not grepping**, which is worth saying
plainly rather than pretending a mechanical check exists; the searchable half is knowing to look,
and that one grep is cheap and bounded.

### Before rewriting a value, ask whether this document OWNS it or QUOTES it

Determine whether the document **owns** the path, identifier or figure you are about to correct, or
merely **quotes** it from another artifact. Do not correct a quoted value: verify the artifact
instead, and record what it actually now contains.

The reverse check above, one layer out: there, a derivative must not be corrected
without checking its source; here, a quotation must not be corrected at all, because its
correctness is a fact about someone else's artifact. Diagnosing which repair a broken reference
needs at all is rule 7 of `~/.claude/standards/verification.md`.

### RE-OPENING a closed item is a claim, and needs evidence exactly as closing one did

Everything above assumes a correction fails to travel outward. The reverse happens too: an item
that was **correctly closed** gets re-opened by a downstream document, each hop adding confidence
and none adding evidence.

**How to apply.** When a document treats an item as open and an earlier document closed it, the
burden is on the **re-opening**: name what changed. If nothing did, restore the closure and state
which document supersedes which. Softening a closure without evidence is an edit, not a hedge.
