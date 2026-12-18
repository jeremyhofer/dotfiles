# Section 1: forcing a split, and why a false negative here is dangerous

This page holds the end of section 1, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

If you genuinely must split a string, `${=var}` forces it — but an array is almost always the
right answer instead.

**Why this one deserves real fear:** a `grep` over what you *think* is four files but is actually
one non-existent filename returns "no match", which reads exactly like "the thing you searched for
isn't there." That is a **false negative in a verification**, and it is indistinguishable from a
genuine clean result unless you check the argument count.
