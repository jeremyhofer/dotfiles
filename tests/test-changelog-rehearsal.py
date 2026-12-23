#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==9.1.1"]
# ///
"""The changelog's rehearsal of `fleet-canonicals place` changes nothing outside its copy.

The block is taken as it stands from the changelog, with its two placeholders filled in, and run by sh
and by zsh against a repository and a state folder built here. A listing with checksums of the
originals is the same before and after. Where the copy could lead a write out of itself, the block
stops before `place`.
"""
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "private_dot_local" / "bin" / "executable_fleet-canonicals"
SEAT = "alpha-canonical"
STAGED = f"2026-12-22-1000-{SEAT}-park.md"
FIRST = "  ```sh\n  copy=$(mktemp -d)"


def the_block():
    for log in sorted(ROOT.glob("CHANGELOG*.md")):
        text = log.read_text()
        if FIRST in text:
            body = text[text.index(FIRST):].split("\n", 1)[1].split("\n  ```", 1)[0]
            return "\n".join(line[2:] for line in body.split("\n")) + "\n"
    raise AssertionError("no changelog holds the rehearsal block")


class World:
    def __init__(self, root: Path, spaced=False):
        root = root.resolve() / ("a path" if spaced else "w")
        self.root = root
        self.bin, self.home, self.tmp = root / "bin", root / "home", root / "tmp"
        for d in (self.bin, self.home, self.tmp):
            d.mkdir(parents=True)
        tool = self.bin / "fleet-canonicals"
        tool.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(TOOL))} "$@"\n')
        tool.chmod(0o755)
        (root / "roster").write_text(SEAT + "\n")
        (root / "gitconfig").write_text("[user]\n name = t\n email = t@example.invalid\n"
                                        "[commit]\n gpgsign = false\n[init]\n defaultBranch = main\n"
                                        # A commit starts maintenance in the background, whose lock file
                                        # would come and go between two listings.
                                        "[maintenance]\n auto = false\n[gc]\n auto = 0\n")
        self.env = {"PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin", "HOME": str(self.home),
                    "TMPDIR": str(self.tmp), "XDG_CONFIG_HOME": str(self.home / "config"),
                    "XDG_STATE_HOME": str(self.home / "state-home"), "XDG_RUNTIME_DIR": str(self.tmp),
                    "GIT_CONFIG_GLOBAL": str(root / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
                    "CANONICAL_ROSTER": str(root / "roster")}
        self.repo = root / "handoffs repo"
        (self.repo / "handoffs").mkdir(parents=True)
        (self.repo / "handoffs" / f"{SEAT}.md").write_text("the earlier handoff\n")
        self.git(self.repo, "init", "-q")
        self.git(self.repo, "add", "handoffs")
        # Before the time in the staged handoff's name: a later commit that names no handoff reads as one
        # that may be newer than it.
        self.git(self.repo, "commit", "-q", "-m", "docs(handoffs): place one", "--date=2026-01-01T00:00:00Z",
                 env={"GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"})
        self.state = root / "fleet state"
        (self.state / "handoff-staging").mkdir(parents=True)
        staged = self.state / "handoff-staging" / STAGED
        staged.write_text("the new handoff\n")
        (self.state / f"{SEAT}.handoff").write_text(f"{staged}\n# set-at 1800000000\n")
        self.src, self.folder = self.repo, "handoffs"
        self.env["FLEET_STATE"] = str(self.state)
        self.kept = [self.repo, self.state]

    def git(self, where, *args, env=None):
        return subprocess.run(["git", "-C", str(where), *args], env={**self.env, **(env or {})}, check=True,
                              capture_output=True, text=True).stdout

    def linked_worktree(self):
        self.src = self.root / "linked tree"
        self.git(self.repo, "worktree", "add", "-q", "-b", "side", str(self.src))
        self.kept.append(self.src)

    def link_to_src(self):
        link = self.root / "src link"
        link.symlink_to(self.src)
        self.src = link

    def listing(self):
        """Every entry under the originals: its kind, and the checksum or the link's text."""
        out = {}
        for top in self.kept:
            for d, dirs, files in os.walk(top):
                for name in dirs + files:
                    p = os.path.join(d, name)
                    if os.path.islink(p):
                        out[p] = "link " + os.readlink(p)
                    elif os.path.isfile(p):
                        out[p] = hashlib.sha256(Path(p).read_bytes()).hexdigest()
                    else:
                        out[p] = "folder"
        return out

    def rehearse(self, shell):
        block = the_block().replace("<handoffs repository>", str(self.src))
        block = block.replace("<handoffs folder in it>", self.folder)
        script = self.root / "block"
        where = self.root / "copy-was"
        script.write_text(block + f'rc=$?\nprintf %s "$copy" > {shlex.quote(str(where))}\nexit $rc\n')
        argv = [shell, "-f", str(script)] if shell == "zsh" else [shell, str(script)]
        p = subprocess.run(argv, env=self.env, cwd=self.tmp, capture_output=True, text=True, timeout=60)
        self.copy = Path(where.read_text())
        return p


def plain(w):
    pass


def linked(w):
    w.linked_worktree()


def src_link_to_plain(w):
    w.link_to_src()


def src_link_to_linked(w):
    w.linked_worktree()
    w.link_to_src()


def state_link(w):
    link = w.root / "state link"
    link.symlink_to(w.state)
    w.env["FLEET_STATE"] = str(link)


def default_state_link(w):
    del w.env["FLEET_STATE"]
    default = Path(w.env["XDG_STATE_HOME"]) / "fleet-canonicals"
    default.parent.mkdir(parents=True)
    default.symlink_to(w.state)


SHELLS = ["sh", pytest.param("zsh", marks=pytest.mark.skipif(not shutil.which("zsh"), reason="no zsh here"))]
PLACED = [plain, linked, src_link_to_plain, src_link_to_linked, state_link, default_state_link]


@pytest.fixture
def made():
    worlds = []
    yield worlds
    for w in worlds:
        if getattr(w, "copy", None) and w.copy.name:
            shutil.rmtree(w.copy, ignore_errors=True)


@pytest.mark.parametrize("spaced", [False, True], ids=["", "spaced"])
@pytest.mark.parametrize("arrange", PLACED)
@pytest.mark.parametrize("shell", SHELLS)
def test_the_rehearsal_places_in_the_copy_and_changes_no_original(tmp_path, made, shell, arrange, spaced):
    w = World(tmp_path, spaced)
    made.append(w)
    arrange(w)
    before = w.listing()
    p = w.rehearse(shell)
    assert w.listing() == before, p.stdout + p.stderr
    assert p.returncode == 0, p.stdout + p.stderr
    assert (w.copy / "repo" / "handoffs" / f"{SEAT}.md").read_text() == "the new handoff\n"
    assert w.git(w.copy / "repo", "log", "--format=%s").count("\n") == 2
    # What the text says of the copy: its pointer still names the real staging folder, and is left so.
    assert (w.copy / "state" / f"{SEAT}.handoff").read_bytes() == (w.state / f"{SEAT}.handoff").read_bytes()


def handoffs_folder_leads_out(w, target):
    outside = w.root / "outside"
    outside.mkdir()
    w.git(outside, "init", "-q")
    w.git(outside, "commit", "-q", "--allow-empty", "-m", "one")
    w.kept.append(outside)
    shutil.rmtree(w.repo / "handoffs")
    (w.repo / "handoffs").symlink_to(outside if target is None else target(w))


def folder_link_to_another_repository(w):
    handoffs_folder_leads_out(w, None)


def folder_link_to_the_original_by_name(w):
    """An absolute link that names the original: in the copy it still leads to the original."""
    (w.repo / "real").mkdir()
    shutil.move(str(w.repo / "handoffs" / f"{SEAT}.md"), str(w.repo / "real" / f"{SEAT}.md"))
    (w.repo / "handoffs").rmdir()
    (w.repo / "handoffs").symlink_to(w.repo / "real")


def linked_git_config(w):
    real = w.root / "config kept elsewhere"
    shutil.move(str(w.repo / ".git" / "config"), str(real))
    (w.repo / ".git" / "config").symlink_to(real)
    w.kept.append(real)


def linked_staging(w):
    real = w.root / "staging kept elsewhere"
    shutil.move(str(w.state / "handoff-staging"), str(real))
    (w.state / "handoff-staging").symlink_to(real)
    w.kept.append(real)


def linked_pointer(w):
    real = w.root / "pointer kept elsewhere"
    shutil.move(str(w.state / f"{SEAT}.handoff"), str(real))
    (w.state / f"{SEAT}.handoff").symlink_to(real)


REFUSED = [folder_link_to_another_repository, folder_link_to_the_original_by_name, linked_git_config,
           linked_staging, linked_pointer]


@pytest.mark.parametrize("arrange", REFUSED)
@pytest.mark.parametrize("shell", SHELLS)
def test_the_rehearsal_stops_where_the_copy_leads_out(tmp_path, made, shell, arrange):
    w = World(tmp_path)
    made.append(w)
    arrange(w)

    def originals():
        files = {str(p): p.read_bytes() for p in w.kept if p.is_file()}
        return {**w.listing(), **files}

    before = originals()
    p = w.rehearse(shell)
    assert originals() == before, p.stdout + p.stderr
    assert p.returncode != 0 and "stopped" in p.stderr and "placed" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_the_rehearsal_stops_where_the_refs_are_kept_outside(tmp_path, made, shell):
    """No link shows this one: the repository's own config names the folder its refs are in. A Git that does
    not know the setting refuses the repository, which stops the block too."""
    w = World(tmp_path)
    made.append(w)
    refs = w.root / "refs kept elsewhere"
    refs.mkdir()
    shutil.copy(w.repo / ".git" / "HEAD", refs / "HEAD")
    shutil.copytree(w.repo / ".git" / "refs", refs / "refs")
    config = str(w.repo / ".git" / "config")
    w.git(w.root, "config", "--file", config, "core.repositoryFormatVersion", "1")
    w.git(w.root, "config", "--file", config, "extensions.refStorage", f"files://{refs}")
    w.kept.append(refs)
    before = w.listing()
    p = w.rehearse(shell)
    assert w.listing() == before, p.stdout + p.stderr
    assert p.returncode != 0 and "placed" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_the_rehearsal_takes_the_handoffs_folder_as_a_path_inside_the_repository(tmp_path, made, shell):
    w = World(tmp_path)
    made.append(w)
    w.folder = str(w.repo / "handoffs")
    before = w.listing()
    p = w.rehearse(shell)
    assert w.listing() == before and p.returncode != 0 and "placed" not in p.stdout, p.stdout + p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
