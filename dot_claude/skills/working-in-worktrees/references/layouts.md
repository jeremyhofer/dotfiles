# Two layouts: standard clone and bare container

This page holds the section 'Two layouts' of the skill, whole, moved from SKILL.md without rewording. A pointer such as "below" or a section name in the text means the page of that name beside this one, or SKILL.md.

A repository is in one of two shapes, and four steps below depend on which. **The standard clone is
the default**; the bare container is an older layout that the tooling still supports.

| | Standard clone (default) | Bare container (older) |
| --- | --- | --- |
| On disk | `<repo>/` is an ordinary checkout on the repository's working branch; worktrees nest at `<repo>/.worktrees/<name>`, or at `<repo>/.claude/worktrees/<name>` on a machine whose dotfiles set the `claudeWorktrees` flag | `<repo>/.git/` is itself a bare repository, and every branch, the default one included, is a sibling worktree: `<repo>/main/`, `<repo>/<branch>/`. (A container made before the rename keeps the git data in `<repo>/.bare` behind a `.git` file saying `gitdir: ./.bare`; `fleet-repo check` reports it as `old-layout` and prints the conversion.) |
| How to tell | `git rev-parse --is-bare-repository` prints `false` at `<repo>/`, and `.git` holds a checkout's index | `git rev-parse --is-bare-repository` prints `true` at `<repo>/`, which has no working tree of its own |
| Where you stand to create, land and remove | the main checkout, `<repo>/` | the default branch's worktree, `<repo>/main/`. Never `<repo>/` itself: it has no working tree, so `git status` fails there and gates skip it |
| Reach another branch | `git -C <repo>/.worktrees/<branch>` (or `.claude/worktrees/<branch>`), or from inside one, `git -C ../..` (`../../..`) for the main checkout | `git -C ../<branch>` from any sibling |
| Its cost | the worktrees live inside a working tree: their directory is listed in the repository's own `.gitignore`, and tools that walk the tree (formatters, linters, `rg`, build graphs) each need it excluded, or they scan every worktree too. The checkout is load-bearing: every nested worktree's git data lives in its `.git`, so deleting or re-cloning it takes them all, unpushed branches included | every sibling sits at the container root, outside the default branch's directory, so a sandboxed session creates one with the EnterWorktree tool rather than from Bash (below); build tools that keep data at the main worktree's root put it at the container root, which a session cannot write |
| Why it is used | IDEs, build tools and worktrunk handle it natively, and a sandboxed session and its subagents can write the checkout, the nested worktrees' files and the shared `.git` (apart from `config`, `hooks/` and `worktrees/`; Inside a sandboxed Claude Code session) with no extra grant | removing any one directory, `main/` included, cannot break the others, and no branch is privileged |

`wt switch --create` places a worktree correctly in either shape once the repository's layout is
configured. `fleet-repo clone` clones a repository in the shape its manifest entry declares.
