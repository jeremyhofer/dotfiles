# Recursive search and ignored trees

This page holds the measured table and the reasoning of section 8, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

Measured from a repo root, one string living only inside a gitignored `node_modules/`:

| command | hits |
| --- | --- |
| `grep -rl PATTERN .` (the shim) | 1 |
| `rg -l PATTERN` | 1 |
| `rg -uu -l PATTERN` | **2** |
| `command grep -rl PATTERN .` | **2** |

**"Prefer `rg`" is not a mitigation for this** — that is the trap. `rg` is preferred here for speed,
and its gitignore-awareness is genuinely useful when searching *source*; but the two tools share
this blind spot exactly, so swapping one for the other changes nothing and feels like it should.

## Why a clean result is only a claim

This is the §1 failure in a different costume — the command
succeeded, the conclusion is wrong, and an audit that concludes "absent" from it is an audit
conducted with a tool blind to its own subject.
