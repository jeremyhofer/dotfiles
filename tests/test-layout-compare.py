#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Every target of this tree against those of the last commit with the files at the checkout's top.

chezmoi renders both trees at one place, into one empty home, on Linux and for macOS, with each switch
unset, on and off. For each target its path, type, rights and content are compared, and for a script also
when it runs. So are the lists of downloads and of removed files, and the settings that `chezmoi init`
writes. Nothing is applied.

ALLOWED lists each difference that is meant, with its reason and a digest of the changed lines, so a
second change in a listed file fails too. An entry that no longer occurs fails as well. A failure prints
the lines and the entry to write.

ITS END. This suite, with its lines in coverage.map, leaves the tree when the move into home/ has been
applied on every machine. Until then each later change of a deployed file joins ALLOWED.

A clone without the old commit fails: a comparison with nothing would pass on anything.

Run: python3 tests/apply-suites.py run suite-layout-compare
 or: uv run --script tests/test-layout-compare.py [-k <pattern>]
"""
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402
from source_dir import SCRIPTS_DIR, SOURCE_DIR, source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OLD = "1402edf5"
CHEZMOI = shutil.which("chezmoi")

BOTH, LINUX, MACOS = ("linux", "darwin"), ("linux",), ("darwin",)
SWITCHES = ("alacrittyConfig", "claudeWorktrees", "devTls", "imageBump", "machineSnapshot", "miseActive",
            "miseStrict", "nightlyAudit", "sopsSecrets", "toolchainFloor")
# What is no target, yet decides what an apply does: {the name it has here: its source}.
LISTS = {"(downloads)": source_path(".chezmoiexternal.toml.tmpl"), "(removed)": source_path(".chezmoiremove"),
         "(settings)": source_path(".chezmoi.toml.tmpl")}

PLACE = "a comment or a text names a file at its place below home/"
BREWFILE = "the Brewfile lands as ~/.homebrew/Brewfile on macOS, and its pages say so"
# {target: (systems, digest of the changed lines, reason)}
ALLOWED = {
    ".claude/settings.json":
        (BOTH, "dd37f5703bcc", "two Edit denies more, for the lists that `brew bundle` runs as code"),
    ".claude/skills/brew-and-brewfiles/SKILL.md": (BOTH, "40ff3938630c", BREWFILE),
    ".claude/skills/canonical-takeover/SKILL.md":
        (BOTH, "3cf5d304cec0", "asks Git for the checkout's top, which chezmoi's source folder no longer is"),
    ".claude/skills/claude-config-layers/SKILL.md": (BOTH, "2ed4182c6594", PLACE),
    ".claude/skills/claude-config-layers/references/settings-files.md": (BOTH, "3f88ce0048b9", PLACE),
    ".claude/skills/dotfiles-layout-and-bootstrap/SKILL.md": (BOTH, "29a85337fef3", "says where a new file goes"),
    ".claude/skills/dotfiles-update/SKILL.md": (BOTH, "8b67f8894b57", BREWFILE),
    ".claude/skills/parking-and-handoff/references/handoff-details.md":
        (BOTH, "2e0379d02b81", "asks Git for the checkout's top, which chezmoi's source folder no longer is"),
    ".claude/skills/sandbox-grants/SKILL.md": (BOTH, "bb295e16b5f9", PLACE),
    ".claude/tooling-reference.md": (BOTH, "474aadb4ddec", PLACE),
    ".config/ghostty/config": (BOTH, "048e808e1a3f", PLACE),
    ".homebrew": (MACOS, "9f656f0a8011", BREWFILE),
    ".homebrew/Brewfile": (MACOS, "0d0a727f7e4c", BREWFILE),
    ".local/bin/apply-status": (BOTH, "3e44840cf2d0", PLACE),
    ".local/bin/claude-dispatch-hook":
        (BOTH, "5ac2fc1666b6", "bounds the texts that bash cuts apart, and hands a refusal to jq on stdin"),
    ".local/bin/claude-message-stamp-hook": (BOTH, "524abf99a679", PLACE),
    ".local/bin/claude-mise-path-hook": (BOTH, "f1fb10060bf9", PLACE),
    ".local/bin/claude-project-settings": (BOTH, "61bb7e752f7c", PLACE),
    ".local/bin/image-bump":
        (BOTH, "d373feef87e2", "asks for the private layer's checkout and takes it in either form"),
    ".local/bin/launch-count": (BOTH, "519d742c82ef", PLACE),
    ".local/bin/lint-tasknames": (BOTH, "a39f1fd9eefc", "reads the deployed page, and names no checkout"),
    ".local/bin/machine-log": (BOTH, "426682c5125c", PLACE),
    ".local/bin/sandbox-grants": (BOTH, "a2f3313f0241", PLACE),
    ".local/bin/sandbox-lock": (BOTH, "9d907b8dd8e1", PLACE),
    ".local/bin/seam-probe": (BOTH, "f9446bdf382a", "takes a candidate checkout in either form"),
    ".local/bin/suite-map": (BOTH, "ffdc8800c4f9", "its source sits one folder deeper"),
    ".local/bin/worktree-removable": (BOTH, "47de59ac5db1", PLACE),
    ".local/bin/worktrees-subvolume": (BOTH, "d4e904424750", PLACE),
    ".local/libexec/dotfiles/apply-suites.py":
        (BOTH, "353d33c24e85", "finds the files that land below home/, and names each suite as it ends before an apply"),
    ".local/libexec/dotfiles/suites.cjs":
        (BOTH, "7765289b0236", "one input more, the listing of home/, and comments that name a file at its place"),
    ".local/share/dotfiles/sandbox-grants.json": (BOTH, "6aff7203a8df", PLACE),
    "announce-sandbox-lock.sh": (LINUX, "9e4d3ef1f2c8", "holds the hash of a file with a comment that names a place"),
    "check-external-pins.sh": (BOTH, "c5e354d1c016", "ends with an error where its program is missing"),
    "check-required-brew-tools.sh": (MACOS, "bceb83ee0dd6", "ends with an error where its program is missing"),
    "create-sandbox-deny-dirs.sh": (BOTH, "e2ee4cb53fe6", PLACE),
    "create-sandbox-grant-dirs.sh": (BOTH, "814af8077888", PLACE),
    "install-git-hooks.sh":
        (BOTH, "8bac23840eeb", "runs after the files, takes the checkout's top, and ends with an error without .git"),
    "reload-launchagents.sh": (MACOS, "99cd404b4586", PLACE),
}


def old_tree(root, dest):
    """The old commit's files, from the clone ROOT, in the new folder DEST."""
    held = subprocess.run(["git", "-C", str(root), "archive", OLD], capture_output=True)
    if held.returncode:
        pytest.fail(f"this clone does not hold {OLD}, the last commit with the files at the top, so nothing was "
                    "compared: fetch the whole history of main", pytrace=False)
    dest.mkdir()
    subprocess.run(["tar", "-x", "-C", str(dest)], input=held.stdout, check=True)
    return dest


class Trees:
    """The two trees under TMP. Each is rendered at the same path, so that no text differs by its place."""

    def __init__(self, tmp):
        self.tmp, self.run = tmp, tmp / "checkout"
        self.trees = {"old": old_tree(ROOT, tmp / "old"), "new": tmp / "new"}
        shutil.copytree(chezmoi_source(ROOT, __file__), self.trees["new"], symlinks=True)
        for tree in self.trees.values():
            subprocess.run(["git", "init", "-q", str(tree)], check=True)
        # A download is judged by its place in the list, not fetched: dump would ask for each.
        self.lists = {form: {} for form in self.trees}
        for form, tree in self.trees.items():
            for name, source in LISTS.items():
                file = self.source(form) / Path(source).relative_to(SOURCE_DIR)
                self.lists[form][name] = file.read_text()
                if name == "(downloads)":
                    file.unlink()
        for folder in ("home", "bin", "tmp"):
            (tmp / folder).mkdir()
        # The settings script runs both. A Mac may have jq in Homebrew's folder only.
        for name in ("python3", "jq"):
            if not (program := shutil.which(name)):
                pytest.fail(f"{name} is not installed, so nothing was compared", pytrace=False)
            (tmp / "bin" / name).symlink_to(program)
        (tmp / "bin" / "mise").write_text("#!/bin/sh\nexit 0\n")
        (tmp / "bin" / "mise").chmod(0o755)

    def source(self, form):
        return self.trees[form] / (SOURCE_DIR if (self.trees[form] / ".chezmoiroot").exists() else "")

    def chezmoi(self, system, data, *args, said=None):
        config = self.tmp / "chezmoi.json"
        config.write_text(json.dumps({"umask": 0o022, "data": {
            "dpi": "120", "domain": "personal", "overlayRepo": "", **data}}))
        done = subprocess.run(
            [CHEZMOI, "--config", str(config), "--source", str(self.run), "--destination", str(self.tmp / "home"),
             "--persistent-state", str(self.tmp / "state.db"), "--cache", str(self.tmp / "cache"),
             "--override-data", json.dumps({"chezmoi": {"os": system}}), *args],
            capture_output=True, text=True, input=said, env=self.env())
        assert done.returncode == 0, done.stderr
        return done.stdout

    def env(self):
        """Built from nothing, so no XDG_* variable of the caller's moves a target or a template's answer."""
        return {"HOME": str(self.tmp / "home"), "TMPDIR": str(self.tmp / "tmp"),
                "PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin"}

    def when(self, form):
        """{script: `before`, `after` or neither}, from the names in the source."""
        found = {}
        for path in self.source(form).rglob("run_*"):
            words = re.fullmatch(r"run_(?:once_|onchange_)?(before_|after_)?(.+?)(?:\.tmpl)?", path.name)
            found[words[2]] = words[1] or "neither"
        return found

    def targets(self, form, system, data):
        os.rename(self.trees[form], self.run)
        try:
            found = json.loads(self.chezmoi(system, data, "dump", "--format=json"))
            for name, text in self.lists[form].items():
                init = ["--init"] if name == "(settings)" else []
                found[name] = {"type": "list", "contents": self.chezmoi(system, data, "execute-template", *init, said=text)}
        finally:
            os.rename(self.run, self.trees[form])
        out, when = {}, self.when(form)
        for name, entry in found.items():
            if name == SCRIPTS_DIR:
                continue
            name = name.removeprefix(SCRIPTS_DIR + "/")
            assert name not in out, name
            entry.pop("name", None)
            if entry["type"] == "script":
                entry["when"] = when[Path(name).name]
            for place, word in ((self.run, "<checkout>"), (self.tmp, "<tmp>")):
                if "contents" in entry:
                    entry["contents"] = entry["contents"].replace(str(place), word)
            out[name] = entry
        return out


def changed(old, new):
    """The lines that say how a target differs, or [] where it doesn't."""
    if old is None or new is None:
        it = old or new
        return [f"{'gone' if new is None else 'new'}: {it['type']} {it.get('perm', 0):o}"]
    lines = [f"{key}: {old.get(key)!r} -> {new.get(key)!r}" for key in sorted(old.keys() | new.keys())
             if key != "contents" and old.get(key) != new.get(key)]
    if old.get("contents") != new.get("contents"):
        text = [(entry.get("contents") or "").splitlines(keepends=True) for entry in (old, new)]
        lines += [line.rstrip("\n") if line.endswith("\n") else line + "<no newline>"
                  for line in difflib.unified_diff(*text, n=0) if not re.match(r"---|\+\+\+|@@", line)]
    return lines


def digest(lines):
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:12]


def found(trees):
    """{(target, system): {digest: the lines}} over every setting of the switches."""
    out = {}
    for system in BOTH:
        for data in ({}, dict.fromkeys(SWITCHES, True), dict.fromkeys(SWITCHES, False)):
            old, new = (trees.targets(form, system, data) for form in ("old", "new"))
            assert len(old) > 350, f"only {len(old)} targets were rendered"
            for name in old.keys() | new.keys():
                lines = changed(old.get(name), new.get(name))
                if lines:
                    out.setdefault((name, system), {})[digest(lines)] = lines
    return out


def wrong(found, allowed):
    """What FOUND holds and ALLOWED does not, and the reverse, as lines to read."""
    out = []
    for (name, system), ways in sorted(found.items()):
        systems, known, _reason = allowed.get(name, ((), None, ""))
        out += [f"{name} ({system}) differs, digest {key}:\n    " + "\n    ".join(lines)
                for key, lines in ways.items() if system not in systems or key != known]
    out += [f"{name} ({system}) is allowed to differ, and doesn't any more: drop it" for name, entry in allowed.items()
            for system in entry[0] if (name, system) not in found]
    return out


@pytest.fixture
def trees(tmp_path):
    assert CHEZMOI, "chezmoi is not installed, so nothing was compared"
    return Trees(tmp_path)


def test_every_target_is_what_it_was_but_for_the_listed_ones(trees):
    assert not (said := wrong(found(trees), ALLOWED)), "\n".join(said)


def test_each_allowed_difference_has_its_reason():
    assert ALLOWED and all(set(systems) <= set(BOTH) and systems and reason for systems, _digest, reason in ALLOWED.values())


def test_no_unit_and_no_agent_is_allowed_to_differ():
    """The way back reloads none, so it would leave the changed one running."""
    assert not [name for name in ALLOWED if name.startswith((".config/systemd/", "Library/LaunchAgents/"))]


def test_every_switch_is_compared():
    text = (ROOT / source_path(".chezmoiignore")).read_text()
    read = set(re.findall(r'(?:get|hasKey) \. "(\w+)"', text)) - {"skipSkills"}
    assert read and read <= set(SWITCHES)


# --- the comparison sees a fault ------------------------------------------------------------------

def spoil_right(home):
    tool = home / "private_dot_local/bin/executable_land"
    tool.rename(tool.with_name("land"))


def spoil_text(home):
    with open(home / "dot_gitconfig", "a") as file:
        file.write("# a line more\n")


def spoil_listed_text(home):
    with open(next((home / "dot_config/ghostty").glob("config*")), "a") as file:
        file.write("# a line more\n")


def spoil_order(home):
    script = next((home / SCRIPTS_DIR).glob("run_onchange_after_install-git-hooks*"))
    script.rename(script.with_name(script.name.replace("after_", "before_")))


@pytest.mark.parametrize("spoil, name, said", [
    (spoil_right, ".local/bin/land", "perm: 493 -> 420"),
    (spoil_text, ".gitconfig", "+# a line more"),
    (spoil_listed_text, ".config/ghostty/config", "+# a line more"),
    (lambda home: (home / "dot_gitconfig").unlink(), ".gitconfig", "gone: file 644"),
    (lambda home: (home / "dot_stray").write_text("x"), ".stray", "new: file 644"),
    (spoil_order, "install-git-hooks.sh", "before_"),
], ids=["a changed right", "a changed text", "a changed text in a listed file", "a missing file", "a file more",
        "a script at another time"])
def test_a_planted_fault_is_named(trees, spoil, name, said):
    spoil(trees.source("new"))
    lines = wrong(found(trees), ALLOWED)
    assert {line.split(" ")[0] for line in lines} == {name}, lines
    assert all(said in line for line in lines), lines


def test_an_allowed_difference_that_no_longer_occurs_fails():
    allowed = {"a": (BOTH, "1", "why"), "b": (LINUX, "2", "why")}
    seen = {("a", "linux"): {"1": ["-x"]}, ("b", "linux"): {"2": ["-y"]}}
    assert wrong(seen, allowed) == ["a (darwin) is allowed to differ, and doesn't any more: drop it"]


def test_jq_is_found_where_the_machine_has_it(tmp_path, monkeypatch):
    """The settings script needs it, and a Mac may have it in Homebrew's folder only."""
    own = tmp_path / "opt" / "jq"
    own.parent.mkdir()
    own.write_text("#!/bin/sh\necho own\n")
    own.chmod(0o755)
    monkeypatch.setenv("PATH", f"{own.parent}:{os.environ['PATH']}")
    made = Trees(tmp_path)
    assert shutil.which("jq", path=made.env()["PATH"]) == str(tmp_path / "bin" / "jq")
    assert os.path.realpath(tmp_path / "bin" / "jq") == os.path.realpath(own)


@pytest.mark.parametrize("name", ["jq", "python3"])
def test_a_missing_program_is_named(tmp_path, monkeypatch, name):
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda asked, *rest, **more: None if asked == name else which(asked, *rest, **more))
    with pytest.raises(pytest.fail.Exception, match=f"{name} is not installed"):
        Trees(tmp_path)


def test_a_clone_without_the_old_commit_fails(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path / "clone")], check=True)
    with pytest.raises(pytest.fail.Exception, match="does not hold"):
        old_tree(tmp_path / "clone", tmp_path / "old")


def test_no_variable_of_the_callers_reaches_chezmoi(trees, monkeypatch):
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(name, "/nowhere")
    assert sorted(trees.env()) == ["HOME", "PATH", "TMPDIR"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
