---
name: working-in-worktrees
description: Use when deciding whether to work in a git worktree, and whenever creating, entering, landing, cleaning up or removing one — `wt switch --create`, `git worktree add`, the EnterWorktree or ExitWorktree tools, giving a subagent worktree isolation, merging, cherry-picking or opening a pull request for a finished branch, deleting it on the remotes, or a worktree left behind. Also fires on the failure signatures — "is already used by worktree", "contains modified or untracked files", "Read-only file system" after leaving a worktree, a new worktree that starts weeks behind, tests that pass in one worktree and fail in another, a port already in use by another worktree, a cherry-picked branch that still reads as unmerged, a hook refusing a raw `git worktree` command, and a commit refused with "Read-only file system" on `index.lock` in a worktree the session did not create. Covers when a worktree is warranted, one per stream of work, going on with a stream in a new session, a named fresh base, a frozen install before any gate, landing into the branch it was cut from, by a local merge or a pull request as the repository, the domain or the host of `origin` decides, removing only what is provably elsewhere, and how this differs inside a sandboxed Claude Code session from a plain shell with no hooks.
---

# Working in worktrees

A git *worktree* is a second working directory attached to the same repository, with its own branch
checked out. Several branches can then be open at once without stashing, and two writers (an agent
and a person, or two agents) do not edit the same files under each other. This skill is the
procedure for the whole life of one: whether to make it, making it, working in it, landing it and
removing it.

**Every worktree operation goes through worktrunk (`wt`)**: `wt switch --create` to create,
`wt switch` to move between them. Removal is the person's, in their own terminal (Removing it). Worktrunk places a worktree where the
repository's layout says, and runs the creation hooks (among them, where enabled, the fetch of the base). Read state with `wt list`, or `git worktree list` where a tool needs its
porcelain output. Where this setup's Claude Code hooks are installed, a session's raw
`git worktree add` or `move` is refused with the `wt` command to use instead, and every removal
(`git worktree remove`, `wt remove`, in any form) is refused (Removing it, step 4). Tooling that
manages worktrees itself (a clone tool, a CI runner) keeps calling git directly.

**`wt` is a shell function as well as a binary, and only the function can change directory.** In a
script or over SSH, call `command wt … --no-cd` and `cd` yourself (`references/creating.md`).

**Read this domain's half too:** `~/.dotlocal/skills/working-in-worktrees.md`, if it exists, lists
each repository's layout, landing branch, install steps and ports.

## Pages beside this one

Each section keeps the rule and names its page where there is detail. Two more:
`references/failure-signatures.md` (an error or refusal: meaning, action) and
`references/sandbox-session.md` (a sandboxed session's write set, placeholders, removal).

## Two layouts

The **standard clone is the default**: `<repo>/` is an ordinary checkout and worktrees nest at
`<repo>/.worktrees/<name>`, or at `<repo>/.claude/worktrees/<name>` where the dotfiles set the
`claudeWorktrees` flag. The **bare container** is older but still supported: `<repo>/.git/` is a
bare repository and every branch, `main` included, is a sibling worktree (`<repo>/main/`). Tell them
apart with `git rev-parse --is-bare-repository` at `<repo>/` (`false`: standard; `true`: bare). Stand
in the main checkout (standard) or the default branch's worktree (bare) to create and remove,
never at a bare container's root, which has no working tree. Side by side: `references/layouts.md`.

## Who works where

Where one long-running session owns a repository, and subagents or a person work beside it:

- **The owning session works in the checkout itself.** Parallel work that writes goes to
  subagents, each launched with `isolation: "worktree"`.
- **A session may enter a worktree with the EnterWorktree tool** (by name to create, by path to enter
  one that exists) and leaves it with ExitWorktree. While it is inside, its write set is that
  worktree, so the checkout it left is read-only to it and to its subagents until ExitWorktree. Land
  into the checkout only after leaving.
  - **Give EnterWorktree an absolute path.** It reads a relative path against the worktree the
    session is in, and from inside a worktree that raises a permission prompt
    (`references/entered-worktrees.md`).
  - **EnterWorktree refuses a worktree that is already the session's working directory**, and a bare `cd`
    into it makes it so. `cd` back to the main checkout first, then call EnterWorktree with the absolute
    path.
  - **Never enter, leave or switch worktrees while a subagent of the session runs**: its next write
    or commit fails. Wait for every report first.
  - **A subagent started inside an entered worktree is held to it**: a delegate that must run git
    in the checkout reports before you enter, or starts after you leave.
- **By path, a session reads and edits another branch's worktree without moving** (`git -C
  <worktree> …`; a bare `cd` moves the session). When a COMMIT there fails with `index.lock:
  Read-only file system`, enter that worktree with EnterWorktree by path. The other fixes and the
  measurements: `references/entered-worktrees.md`. Never clone the repository a second time to get
  around it. A worktree that an earlier session made is the exception: never write in it (A stream
  across sessions).
- **It pushes before it dispatches.** A subagent's worktree starts from the base as fetched from the
  remote, so commits only in the checkout are not in it. A hook warns at dispatch when the checkout
  has commits on no remote.
- **A person works in a worktree through `wt switch`**, never in a session's checkout.

## Do you need one?

Work in a worktree when **either** holds:

- **More than one writer may touch the checkout at once**: parallel agents, fanned-out subagents, or
  a person editing it while you work.
- **Landing has an outside consequence**: the branch must be reviewed, gated or released before it
  reaches the shared branch.

Otherwise work in the checkout directly (background or interactive is not the test).

**One worktree per stream of work, not one per change.** A stream is one tracked item or one thing
asked for. Land from it as often as the work needs. Many short-lived worktrees each leave a removal
behind, often a person's job. A new session does not write in an earlier session's worktree (A stream
across sessions).

A stream that never ends, such as a daily log, has no standing worktree in a sandboxed session. Each
session makes its own: from the stream's branch when that holds work that hasn't landed, and otherwise
from the target branch, freshly fetched. The old one goes on the removal list once its work is on the
target (Removing it, step 4). A person, or a session with no sandbox, may keep a standing one.

**Reading or comparing code is not a stream.** Review a branch with `git diff <base>...<branch>`,
`git log -p` or `git show`. A worktree made only to run an older commit goes on the removal list
(Removing it, step 4).

## A stream across sessions

A session can't write a worktree that an earlier session made. A stream that outlasts a session goes
on by its branch:

1. A stream has one branch name on `origin`, and keeps it until it lands. Rule 4 has the one
   exception.
2. Before a park, each builder (a subagent that writes) commits what it has. The owning session
   pushes each unfinished branch under the stream's name, where the repository's push policy allows.
3. The handoff names the branch and its commit. It does not name the worktree as the place to go on.
4. The next session never writes in the old worktree. One new builder starts from the stream's
   branch, and pushes back to the same name: `git push origin HEAD:<stream>`.
   - Its worktree starts from the remote's base. So its first steps are `git fetch`, then
     `git merge --ff-only origin/<stream>`. When that can't fast-forward, it moves its own new, empty
     branch there: `git reset --keep origin/<stream>`. Where the push was not allowed, it uses the
     local commit id in place of `origin/<stream>`.
   - Work that is only staged is not on the branch. A person or session that can commit in the old
     worktree commits it, and pushes it to `<stream>` or records its commit id. Otherwise the next builder reads it as a patch and applies it in its own:
     `git -C <old worktree> diff --cached --binary | git apply --index`.
   - When that push is refused after a rebase, push to `<stream>-2`, and name `<stream>` in the
     report.
   - Delete `<stream>` only as Removing it, step 5, allows.
5. One builder does all the rounds of one stream in one session. Continue it by message.
6. Where the repository has a `land` gate, a builder runs `land check` in its own worktree before it
   hands back. The next session runs it again only when the target branch has moved.
7. An old worktree goes on the removal list only when its work is on the target branch.
   `worktree-removable` has the other conditions (Removing it).

## Creating one

1. **Start from where the layout says**: the main checkout, or the bare container's default-branch
   worktree. Never from inside another worktree, a subdirectory or a bare container's root.
2. **The base must be freshly fetched.** `wt switch --create` alone branches from the LOCAL base and
   never fetches. Where `wt-fetch-base` is enabled (`git config fetch-base.enabled true`), creation
   fetches from `origin`, falling back to the remotes listed in `git config fetch-base.fallback`, and
   refuses when none of those can be reached. With no `origin` and no listed fallback it neither
   fetches nor refuses, so the base can be stale (`references/creating.md`). There, and where it
   is not enabled, run `git fetch --all` first.
3. **Create it from a named base.** *A subagent*: `isolation: "worktree"`. *A sandboxed session*: the
   EnterWorktree tool, by name (for an existing branch, enter by name, then `git switch <branch>`).
   *A person or an unsandboxed script*:

   ```sh
   wt switch --create <branch> --base <base> --no-cd -y --format=json
   ```

   A sandboxed session does not run this in the repository it started in: it fails after creating
   the branch (`references/creating.md`).
4. **Check the base you got**: `git -C <path> log -1 --format='%h %s'` names the commit you expect.
5. **Install before any gate.** Run the repository's frozen install in the new worktree (`npm ci`,
   `uv sync`, once per package root), or Node resolves the parent's `node_modules` and gates test
   the wrong dependencies. A worktree has no build output and no gitignored local files either.

## Working in one

- **Run every gate inside the worktree**, never two at once in the same one: they share build output.
- **Use the worktree's own ports**: a port derived from the checkout's root path through the one
  helper the repository ships, reuse off, bind strict; a fixed port only for a person's own session.
  Stop a server by its process id, never `pkill -f <pattern>`. The three rules: `references/working.md`.
- **Gitignored inputs are invisible**; a gate that passes suspiciously fast may not have seen files.
- **A shared build cache replays other worktrees' results**: to prove something, read which tasks ran.
- **Stage explicit paths**, never `git add -A`. Read a command's own output, not a pipeline's status
  (`<tests> | tail` reports `tail`'s).

## Landing it

**The target is the branch you cut from**: a worktree off `main` lands in `main`; one off a feature
branch lands back in that branch, never past it. Name it at creation (`--base <branch>`).

**May you merge into it yourself?** The first of these that answers decides:

1. The repository's context file (`AGENTS.md`, `CLAUDE.md`), where it says how work lands.
2. This domain's half, which says whether repositories here use pull requests and names any review
   forge by host.
3. Where `origin` lives (`git remote get-url origin`): on a hosted review forge (`github.com`,
   `gitlab.com`, `bitbucket.org`, or a host the domain half names) the target takes a pull request;
   anywhere else (self-hosted forge, local path, no remote) merge locally.
4. Still unclear: ask before merging into a branch you did not create.

A branch you created in this stream is yours to merge into. **When the answer is a pull request, it
holds even if you cannot open one**: push the branch, say which branch to open it from and against
which target, and stop (`references/landing.md`). A direct merge and push to such a branch is refused
or bypasses review (`protected branch`, `GH006`, `pre-receive hook declined`).

**Then land by the repository's own route** (fast-forward, merge commit, cherry-pick, integration
branch). `wt merge` squashes, rebases and removes the worktree: only where that is the route. In a
session, `wt merge` takes `--no-remove`: the worktree hook refuses it without that flag.

- **Land in a checkout of the branch you cut from**, after leaving your worktree.
- **Never push your work branch to the remote's main**, or move main's ref. Push the landed target.
- **Push to a public remote from the main checkout.** The pre-push publish check refuses a push from
  a worktree, with "checked out: not main".
- **Verify on the remotes**: `git ls-remote <remote> refs/heads/<branch>` on each (ahead/behind
  counts can be stale).
- **Cite the landed commit** on the target; a cherry-pick makes a new commit.
- **Refresh the target checkout's dependencies** when the landing changed a lockfile.

To go on in the same session, re-enter the worktree. If its branch is an ancestor of the target, `git merge --ff-only <target>`.

## Removing it

Only when its work is on the target, you are not inside it, and no session will write in it again.
No session will once its stream is finished (under a pull request route, when it merges). None will
after you park. A park does not
free a worktree whose branch holds work that isn't on the target. Stand where the layout says.

1. **Prove the work landed**: `git branch --merged <target>`; for cherry-picked work
   `git cherry -v <target> <branch>` (`-` already on the target, `+` not). Ancestry reports every
   cherry-pick as unlanded. `git cherry` passes over merge commits and whitespace, so `-` lines alone
   prove nothing: `references/removing.md`. A squash: the same page.
2. **Prove nothing exists only there**, gitignored files included (the `find` script is in
   `references/removing.md`); move what it prints somewhere durable.
3. **Prove it is clean**: `git -C <path> status --porcelain` prints nothing but sandbox placeholders.
   Resolve every line in a worktree you made; in another session's, revert nothing you did not write.
4. **Leave it (ExitWorktree `keep`, never its `remove`), then hand the removal over.** A session
   can't remove a worktree: `claude-worktree-hook` refuses it (why: `references/removing.md`).
   A domain may also deny ExitWorktree's `remove` with the permission rule
   `ExitWorktree(action:remove)`.
   The removal is the person's, run in their own terminal.

   **A removal list is due at a park, when a worktree that the seat made, in this session or an
   earlier one, has its work on the target branch.**
   - The seat then hands the one command, `worktree-removable <repo>`, to the seat (long-running
     session) it reports to. Its launch lines name it; with none, it hands the command to the person.
   - It does so once for each repository, and doesn't send it again while the last one hasn't been run.
     Its register entry says that it sent the command, and for which worktrees; a successor reads it there.
     The command counts as run when the person says so, or when `git worktree list` no longer shows
     one of them. What is left then goes on the next list.
   - Not at each land, because seats land many times a day. "An earlier one" too, because a worktree
     often lands after the session that made it has ended.
   - A sandbox prints no removal. Outside one, run the tool (read-only) first, and send its "reflog
     alone holds" lines with the command (`references/removing.md`).

   The command is `wt remove --no-hooks --foreground <branch>`,
   or `git worktree remove <path>` for a worktree with no branch. Never `-y`, `-D`,
   `-f`/`--force` or `--reap`. `rm -rf` is only for scratch under `$TMPDIR` (skill `scratch-copies`).
5. **Delete the branch on every remote it reached.** Do it only with the human's yes, or once Git
   reads it as merged: `git-branch-gone <branch> --delete`. It deletes only a tip that it finds
   integrated, and confirms with `git ls-remote`. Where it isn't installed, or it refuses, the deletion
   is the person's call.

If the person's removal is refused, or a leftover must be forced, read `references/removing.md`
first: the forced removal is the person's too, after `git-snapshot --untracked -C <path>`.

## Subagents and the sandbox

A subagent's `isolation: worktree` base is whatever the remote has: push first and name the expected
base commit in its prompt. It installs before any gate. A builder that cannot commit stages its work
and keeps everything else outside its worktree. The dispatching session owns the cleanup: review,
land, then hand the removal over (Removing it, step 4). Stage by name; leave placeholders untracked.
See `references/subagents.md` and `references/sandbox-session.md`.
