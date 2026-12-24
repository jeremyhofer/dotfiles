---
name: broken-references
description: Use when a reference does not resolve and you are about to repair it — a link check or doc-lint failing on a missing file, a wikilink to a memory that no longer exists, a comment or doc naming a symbol, route, flag or page that is gone, a "see X" whose target was renamed or deleted. Also use before any bulk relink, fuzzy-match or retarget pass, and when an integrity check's count of dangling references is about to be driven to zero. Covers the two causes a broken reference has (the target was lost, or the subject it described was resolved), why they need opposite repairs, why every link checker and relink pass points at the wrong one, and how to tell them apart by checking the world the reference describes rather than the store it lives in.
---

# A broken reference is a symptom, and reconnecting it is often the wrong repair

When a reference stops resolving — a wikilink to a missing memory, a doc link to a deleted file, a
comment naming a symbol that no longer exists — the reflex is to hunt for the target and reconnect
it. That reflex is wrong often enough to need a rule, because a reference breaks for two causes that
are indistinguishable from inside the document and have OPPOSITE repairs:

1. **The target was lost.** Moved, renamed or deleted while the claim it carried is still true. The
   repair is to reconnect: retarget it, or point at wherever that claim now lives.
2. **The target's SUBJECT was resolved.** The bug was fixed, the trap designed out, the feature
   sunset. The reference dangles because the thing it described stopped existing. The repair is to
   record the resolution and stop pointing. Reconnecting here is actively harmful — it restores a
   live-looking pointer to finished work, and the next reader treats a closed item as open.

**Telling them apart means leaving the document and checking the world it describes** — the code,
the deployed config, the actual repository — not searching harder inside the store for a filename
that matches. That is the whole rule, and it is exactly what a bulk relink pass cannot do.

**Why this earns a rule rather than a habit: every mechanical remedy points the wrong way.** A link
checker reports both causes with identical wording. A bulk relink or fuzzy-match pass "fixes" case 2
by construction, because it optimizes for a resolving pointer — precisely the wrong outcome there.
And the finding count dropping to zero reads as success either way. The tooling's green state is
reached fastest by making the error this rule forbids.

**Corollary: an integrity count is not a work queue.** Each finding needs a diagnosis before it needs
a fix, and some resolve to "record that this is done" rather than to an edit that clears the finding.

**How to apply.** For each broken reference ask *"is the thing this describes still a thing?"* before
*"where did the target go?"* Verify against the artifact — grep for the symbol, check the route
exists, read the config — then either retarget it, or write the resolution in place and drop the
pointer. When dropping one, say what happened to its subject and when: a bare deletion loses the
fact that the work was completed, which is usually the only part still worth knowing.

A reference in a memory store sits in Claude's projects folder. Where the folder is closed to you,
don't change it by another route. Put the finding and the repair in your report.
