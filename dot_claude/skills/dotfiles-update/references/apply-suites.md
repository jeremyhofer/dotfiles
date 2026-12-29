# The suites an apply runs, and the apply ledger

This page holds the rest of the bullet on the suites that run around an apply, from 'Things that will bite'. A pointer such as "step 4" or a section name in the text means SKILL.md.

The pre-apply hook runs the fast tier and the `critical` slow suites before the apply; the
post-apply hook runs the other slow suites after it, uncached, in the background. Before the apply,
a suite whose inputs did not change since it
  last passed on this machine, in the same context (a terminal, or a Claude Code sandbox), replays
  from Nx's cache, so an apply waits only on the suites the change reaches; the first apply after a
  tool upgrade runs every one of those. It needs the Node the repository pins (`[tools] node` in
  `mise.toml`; a `.nvmrc` beside it must agree), and refuses the apply without it, naming
  the install: `mise install node@<version>` where mise is active (`DOTFILES_MISE_SHIMS` set) and
  `mise` is on `PATH`, else `fnm install <version>`. A failing suite
  before the apply aborts it before anything is written and names the suite, its log and the re-run
  command: fix the source, or stop and report, rather than look for a way past it. The report is kept in
  `~/.local/state/dotfiles/pre-apply-<time>.log` and the alert hook is called. The pre-apply and
  post-apply hooks also append to the machine's apply ledger, `~/.local/state/dotfiles/apply.log`: `apply-status` shows
  the latest apply per instance (and whether this machine's source checkout is ahead of the deployed
  head, a local comparison, not against the pushed head). The pre-apply hook writes a `checked` line
  when its suites pass. The time limit still covers the whole wait, to `deployed` or `refused`.
  `apply-status` also shows the time to `checked` and the time after it, with no limit on either part.
  Where it can't tell, it says that the split isn't known. `apply-status wait --since <time>`
  blocks until both instances deployed (exit 0; `--instances base` on a machine with no overlay), one
  was refused and not retried (1) or it timed out (3). The time takes a zone (`Z` or `+HH:MM`), or
  none, read in the machine's zone (`'2026-12-18 21:05'`), or is epoch seconds; anything else is exit 2. A `chezmoi apply -n` preview,
  an apply naming targets (the private layer's settings merge runs one inside the overlay's apply)
  and a hook script run by hand are recorded as `dry-run`, `targeted` and `by-hand` and ignored. It reads only
  the local file. `apply-status applied <source>` prints the full id of the commit of the last whole apply
  from that checkout. The nightly run tests that commit. Where the ledger has none, the command says why. For another machine run `ssh <host> apply-status wait --since <time>` as the whole
  command. A machine whose config
  predates these hooks needs `chezmoi init` once; until then its apply runs no suite.

## An external that fails

Each third-party archive is pinned to a version and its SHA-256. chezmoi reads every archive before it
writes a file or runs a script. So a failed download or a wrong sum changes nothing. The base's
`docs/reference/private-layer.md`, "Third-party archives", has the messages and how to move a pin.

### The history

The historical worst case — the global
  HTTPS→SSH git rewrite turning external refreshes into key-requiring fetches that failed on any
  machine dormant past the refresh period — is gone as of 2026-08-16: every external is now
  `type = "archive"` (chezmoi's own HTTP download, git never invoked, no key needed). If an
  external failure mentions SSH or access rights, the machine is running a pre-archive config —
  pull the base first.
