"""A stand-in program, or a hook, that adds no new executable file.

macOS checks each new program file at its first run, one file at a time, which costs a suite that
writes a script for each case far more than the case itself. A stand-in made here is a link to one
committed script, tests/stand-in.sh, that reads the body from `<name>.body` beside the link:

    stand_in(tmp_path / "bin" / "git", 'echo "$*" >> log; exec /usr/bin/git "$@"')

The body is /bin/sh, in the stand-in's own process: "$@", "$0", $PPID, standard input and the exit
status are those of a script of its own. A body needs no `#!` line; one is read as a comment.

A tool under test needs no helper: link to the checkout's file, `path.symlink_to(TOOL)`. A link may
lead to a file that the test only reads or runs, never to one that it writes or deletes through it.

What this form no longer tests, one line for each kind (a case about one of these keeps a real file):
  * a program on PATH: its own `#!` line and executable bit; both are now the committed script's.
  * a hook: its own `#!` line and executable bit, and git running a hook that is a regular file.
  * a link to the tool under test: a run as a regular file outside the checkout, with a mode the test set.
"""
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "stand-in.sh"


def stand_in(path: Path, body: str) -> Path:
    """Make PATH a program that runs BODY; on a stand-in made before, replace the body. PATH's folder
    must be the test's own. Raises FileExistsError where PATH is anything but such a stand-in, or the
    body's name is a link."""
    body_file = path.with_name(path.name + ".body")
    if body_file.is_symlink():
        raise FileExistsError(f"{body_file} is a link, and would be written through")
    if not (path.is_symlink() and path.readlink() == SCRIPT):
        path.symlink_to(SCRIPT)
    body_file.write_text(body + "\n")
    return path
