# Catching up: why the steps are in this order

This page holds the reasons behind the order of the steps in 'Catching up a machine that is far behind'. A pointer such as "step 4" or a section name in the text means SKILL.md.

**Why the full `overlay-doctor` runs before the apply as well as after:** its cross-layer section
compares the two source trees, which are both current once pulled, so it can name a conflict before
either instance acts on it. The one met in practice is a directory both layers manage with different
attributes, for instance `private_dot_local` in the base and `dot_local` in the overlay: each apply
resets the mode the other set, and chezmoi asks to overwrite the directory on every apply. The
doctor reports it as a `CONFLICT` naming both source entries and the `git mv` that makes the overlay
agree. Fix that in the overlay repository before applying, and the prompts never start.

**Why the Brewfile comes first:** the base can start requiring a tool (`gitleaks` for the secret scan
on every commit, `yq` for the apply itself), and applying before installing it either stops the apply
or blocks every commit afterwards.

**Why the manifest check comes before the apply:** the base's commit hooks read the repository manifest
(`~/Devel/mani.yaml`) through `fleet-decl`, and refuse a commit they cannot classify. A manifest on an
older schema then shows up as refused commits rather than as one clear report. With no manifest,
`run-repo-gates` lets the commit through with one line, and the repository's gate does not run. Only
`leak-guard` still refuses, where the domain supplies patterns. Run `fleet-decl` and `overlay-doctor`
from the pulled source: a deployed `fleet-decl` is the old one until the apply.
