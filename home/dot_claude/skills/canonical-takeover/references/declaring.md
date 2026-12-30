# Declaring a canonical

This page holds the whole section 'Declaring a canonical': the table of `canonical*` keys and the rules under it, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

Each canonical's project in the record declares:

| key | meaning |
| --- | --- |
| `canonical` | the session name; unique across the record |
| `canonicalIdentity` | the phrase after "You are <name>," in the launch prompt |
| `canonicalLaunchDir` | the launch directory, relative to `FLEET_ROOT` (default `~/Devel`) |
| `canonicalLaunchModel` | the `--model` value |
| `canonicalMachines` | the machines it runs on, each as `hostname` prints it |
| `canonicalRemoteControl` | optional, `true` or `false`: launch with `--remote-control <name>`, overriding the machine's `remote-control` key in `fleet-canonicals`' config |
| `canonicalRole` | `director`, `program-manager`, `project`, `builder`, `assistant` or `independent`: picks the seat's opening lines. The owner alone orders the work of an `assistant` seat. The director may set its standards, and may refresh, start or stop it |
| `canonicalBgIsolation` | optional, `none` or `worktree`: the `worktree.bgIsolation` of the seat's launch settings, over its launch file's value; any other value refuses the launch |
| `canonicalAutostart` | optional, `true` or `false`: whether a bare `up` (and `resume-at`) starts it, overriding the machine's `autostart-default` key (default `true`); `up <name>` and `up --all` start it either way, and `status` shows it down as `off (on demand)` |

A top-level `canonicalDefaults:` map in the record supplies what a canonical's entry leaves out. It takes
`canonicalLaunchModel`, `canonicalMachines`, `canonicalRemoteControl`, `canonicalAutostart`,
`canonicalBgIsolation`, `canonicalManager`, `canonicalRegister`, `canonicalDecisions` and
`canonicalActiveLimit`. A key that the entry holds wins. `canonicalManager` goes to no director, program
manager, assistant or independent seat, nor to the manager itself. The register and decision records go only to a
builder seat.

A project seat that takes a default manager is told that the manager gives it orders. A YAML
null in the seat's entry opts it out: not set, and no default. A default `canonicalBgIsolation: none`
applies to every seat that takes it.

`fleet-decl --check` reports a canonical declared incompletely. **"This machine" is the output of
`hostname`, matched whole and case-sensitively**, not an SSH alias or a label. Run `hostname` on the
machine before declaring it: a name that does not match makes the canonical silently unexpected
there, and `up` never launches it. A canonical's directory, name or model changes in the record,
never at a park.
