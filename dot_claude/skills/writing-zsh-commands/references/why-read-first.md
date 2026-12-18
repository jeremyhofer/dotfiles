# Why every shell command is in scope

This page holds the incident paragraph under the opening of SKILL.md, moved from SKILL.md without rewording. "§N" names the numbered section of SKILL.md of that number.

> **Do not gate reading this on the command looking hard.** The trap is that these fire on
> *short* commands — a one-line `ls` in a loop, a `local` parameter that happens to be named
> `path` — and the shell is usually incidental to whatever you were actually doing, so it never
> gets classified as "shell work" at all. That is the observed failure mode, not a hypothetical
> one: a session hit three of the traps below in a single sitting while treating each command as
> plumbing in service of some other goal, and diagnosed each one individually afterwards instead of
> recognizing the class. **Two of the three were already documented here.** If you are about to run
> a shell command, you are in scope.
