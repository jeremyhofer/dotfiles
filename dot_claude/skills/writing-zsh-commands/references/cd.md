# Section 19: `cd` and Claude Code's path check

This page holds the second half of section 19, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

LOUD, its twin: Claude Code's own path check refuses a `cd` to a glob or a variable (`cd $DIR`,
`cd */build`). It says "a cd whose target cannot be resolved". No hook of this base prints that.
Its message can name a deny rule for a folder that the command never touches.

Write no glob in a `cd`. The check cannot tell where a glob leads, so it refuses the whole call.
Use the absolute path in the command itself instead: `git -C /path/to/repo …`, or the path as an
argument.
