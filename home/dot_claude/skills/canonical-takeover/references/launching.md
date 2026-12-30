# What a launch runs

This page holds the whole section 'What a launch runs': the launch by hand, the pointer, launches over SSH and the model, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

`fleet-canonicals` composes every launch from the record; nothing per repository stores one. The
equivalent by hand, which is also the fallback when the tool is unavailable:

```bash
cd "$FLEET_ROOT/<canonicalLaunchDir>"
handoff=$(fleet-canonicals handoff <name>)
claude --bg -n <name> --model <canonicalLaunchModel> \
  "This session is <name>, <canonicalIdentity>. The previous session's handoff is at $handoff: read it first and resume the work it describes. Reply with one line confirming you have resumed, then begin."
```

`-n` sets the name at launch, so no rename step follows. Typed by hand, the prompt is a shell
argument: keep it to this one line. Where Remote Control is on for the canonical, the launch also
carries `--remote-control <name>` after `-n <name>`; the flag's name is optional, so it is always
given, or the prompt that follows would be taken as the name.

**No handoff path is stored in the record, and that is the point.** What changes between parks is
the handoff, and it is resolved through the pointer at launch, so a launch never quietly aims at a
path written down for an earlier sitting. A missing pointer, or one whose file is gone, launches
nothing: `up` prints `REFUSED <name>` with the reason (on `--dry-run` too), and `refresh` and `down`
refuse before stopping the session, `--force` included. Only `--stub`, which writes a new handoff,
gets past it. Read the pointer back after recording it all the same.

**On macOS, no launch over SSH.** `up`, `refresh` and `resume` refuse while `SSH_CONNECTION` is set
(`refresh` before it stops anything): an SSH login cannot read the login Keychain, and the daemon it
would start keeps that environment for every background session after it. Launch from a terminal at
the Mac, or `request` it for the request runner. A launch also exports the domain's launch fragment,
`~/.dotlocal/fleet-canonicals/launch.env`, when not over SSH; a malformed line there refuses it
(the base's `docs/reference/private-layer.md`, "Session launches").

**The model is declared, never inherited.** A launch with no `--model` inherits the account's saved
default, and running `/model` in any session and confirming the pick writes the `model` key into
`~/.claude/settings.json` for every session started afterwards. One interactive switch made for a
throwaway session would re-tier every canonical launched after it. `--model` overrides the default
for that session only, which is why the tool always passes `canonicalLaunchModel`. Change a tier
there, not with `/model`. The tier is the domain's model policy, declared per seat as `canonicalLaunchModel` in the
fleet record. Prefer an alias (`opus`, `sonnet`, a context-qualified form such as `opus[1m]`) to a dated id.
