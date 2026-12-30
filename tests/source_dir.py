"""Where the files that chezmoi deploys sit below the checkout's top: the one name the tests use.

A test reaches such a file (a dot or private entry, a run script, a .chezmoi one) as
`ROOT / source_path("dot_x")` in Python, and in a shell suite as `"$root/${SOURCE_DIR}dot_x"` after
`SOURCE_DIR=$(python3 "$root/tests/source_dir.py")`; for a run script, the same with
`SCRIPTS_DIR` and the argument `scripts`. What stays at the top (tests/, tools/, setup/,
docs/ ...) is named as it is. The value is fixed, not read from .chezmoiroot: a test that follows the
file it tests can pass on the wrong tree. tests/test-source-paths.py refuses a typed path.
"""
import posixpath
import sys

SOURCE_DIR, SCRIPTS_DIR = "home", ".chezmoiscripts"  # the folder below the top, and the one below it that holds run scripts


def source_path(path=""):
    """PATH, as named from the source folder, as a path from the checkout's top."""
    return posixpath.join(SOURCE_DIR, SCRIPTS_DIR if path.startswith("run_") else "", path)


if __name__ == "__main__":
    # The prefix to put before a name ('' or 'folder/'); with `scripts`, the one before a run script's name.
    print(posixpath.join(SOURCE_DIR, SCRIPTS_DIR if sys.argv[1:] == ["scripts"] else "", ""))
