#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The folder chezmoi reads, which .chezmoiroot names, and what depends on where it is.

* What sits directly below the folder is on a list. The folder is read on disk, so a file that git
  ignores or does not track counts too: chezmoi deploys it all the same.
* What sits at the checkout's top is on a list too, so that a file meant to land is not left there,
  where chezmoi no longer reads it.
* The scripts that would run are, for each switch, those of the time before the files moved into the
  folder. .chezmoiignore names a script by its place, so a line that misses it switches the script on
  without a word.
* Each script runs as often as it is meant to: once, at a change of its text, or always.
* What mise and Python leave in the folder never lands, and the nightly run is given the checkout's top.
* Git ignores below the folder what it ignored beside the same files before, and no list at the top names an
  old place.
* The Brewfile lands on macOS only, with the bytes of the checkout's copy.
* The generated configuration names the apply hooks at the checkout's top, and a failing one stops the
  apply.
* The hook installer writes both Git hooks from a checkout whose files are in the folder. It ends with an
  error where there is no `.git`.

Run: python3 tests/apply-suites.py run suite-source-root
 or: uv run --script tests/test-source-root.py [-k <pattern>]

All but the first and the tests of the two maps need chezmoi, and skip where it is not installed.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import PLACEHOLDER_NAMES, chezmoi_source, listed, matcher, placeholder  # noqa: E402
from source_dir import SCRIPTS_DIR, SOURCE_DIR, source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")
needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")

# --- what may sit directly below the folder ------------------------------------------------------

# One string, as these are names in a listing and no path to a file.
ENTRIES = set("""
    .chezmoi.toml.tmpl .chezmoidata .chezmoidata.yaml .chezmoiexternal.toml.tmpl .chezmoiignore .chezmoiremove
    .chezmoiscripts .chezmoitemplates dot_Xresources.tmpl dot_claude dot_config dot_editorconfig dot_gitconfig
    dot_homebrew dot_ssh dot_tmux.conf dot_xbindkeysrc dot_xinitrc dot_zprofile.tmpl dot_zshenv.tmpl dot_zshrc.tmpl
    private_Library private_dot_local
""".split())


def stand_in(folder, name):
    """Is NAME in FOLDER a sandbox's placeholder? A device of any name; an empty file that nobody may
    write, at a protected name; or a folder at a protected name, or above one, that holds nothing else."""
    if placeholder(folder, name):
        return True
    path = folder / name
    if path.is_symlink() or not path.is_dir():
        return False
    if not any(p == name or p.startswith(name + "/") or name.startswith(p + "/") for p in PLACEHOLDER_NAMES):
        return False
    return all(stand_in(folder, f"{name}/{inner}") for inner in os.listdir(path))


def strangers(folder):
    return sorted(n for n in os.listdir(folder) if n not in ENTRIES and not stand_in(folder, n))


def test_only_known_entries_sit_below_the_source_folder():
    found = strangers(ROOT / SOURCE_DIR)
    assert not found, (f"{SOURCE_DIR}/ holds {found}. chezmoi would deploy each into the home folder, tracked or not. "
                       "The repository's own files stay at the checkout's top; a new file to deploy joins ENTRIES.")


def test_no_known_entry_is_gone():
    gone = sorted(n for n in ENTRIES if not (ROOT / SOURCE_DIR / n).exists())
    assert not gone, f"ENTRIES names {gone}, which {SOURCE_DIR}/ no longer holds: drop each"


def test_chezmoiroot_names_the_folder_the_tests_use():
    assert (ROOT / ".chezmoiroot").read_text().strip() == SOURCE_DIR


@pytest.mark.parametrize("ignored", [False, True], ids=["untracked", "ignored"])
@pytest.mark.parametrize("stray", ["docs/x", "README.md", "mise.toml", ".mcp.json", ".vscode/settings.json"])
def test_a_stray_entry_is_refused(tmp_path, stray, ignored):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    path = tmp_path / SOURCE_DIR / stray
    path.parent.mkdir(parents=True)
    path.write_text("x\n")
    if ignored:
        (tmp_path / ".gitignore").write_text(f"{SOURCE_DIR}/{stray}\n")
    asked = subprocess.run(["git", "-C", str(tmp_path), "check-ignore", "-q", f"{SOURCE_DIR}/{stray}"])
    assert (asked.returncode == 0) == ignored
    assert strangers(tmp_path / SOURCE_DIR) == [stray.split("/")[0]]


def test_a_placeholder_passes_by_what_it_is(tmp_path):
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    (tmp_path / ".vscode").mkdir()
    for name in (".bashrc", ".mcp.json", ".claude/settings.json"):
        (tmp_path / name).touch()
        (tmp_path / name).chmod(0o444)
    assert strangers(tmp_path) == []
    # Not placeholders: a name that no sandbox masks, a file one may write, a folder with a file in it.
    (tmp_path / "docs").mkdir()
    (tmp_path / ".other").touch(mode=0o444)
    (tmp_path / ".bashrc").chmod(0o644)
    (tmp_path / ".claude" / "note").write_text("x")
    assert strangers(tmp_path) == [".bashrc", ".claude", ".other", "docs"]


# --- what may sit at the top ---------------------------------------------------------------------

TOP = set("""
    .chezmoiroot .claude .codespellrc .githooks .gitignore .us-spelling-lint
    .verify-task-io.toml AGENTS.md CHANGELOG.md CLAUDE.md README.md docs loops
    mise.toml nx.json overlay-skeleton package-lock.json package.json setup tests tools
""".split()) | {SOURCE_DIR}
# The tracked links in .claude/skills/ reach their pages through these. Each is excused while it is a link.
LINKS = {source_path("dot_claude/skills").removeprefix(SOURCE_DIR + "/") + "/" + name for name in (
    "brew-and-brewfiles", "dotfiles-layout-and-bootstrap", "dotfiles-update", "overlay-doctor",
    "tuicr-code-review", "writing-zsh-commands")}


# A name that chezmoi reads as a source name, of a file or a folder: one of its attribute prefixes, a name
# of its own, or a template's ending. tests/test-source-paths.py knows most of the prefixes too (LANDS).
FORM = re.compile(r"(?:after|before|create|dot|empty|encrypted|exact|executable|external|literal|modify|once|onchange|"
                  r"private|readonly|remove|run|symlink)_.+|\.chezmoi.*|.+\.(?:tmpl|literal)")
# What has such a name and is not this source's own: {path, or folder with a slash: why}.
NOT_OURS = {
    ".chezmoiroot": "chezmoi reads it at the checkout's top, and nowhere else",
    "overlay-skeleton/": "the files of a new private layer, which scaffold-overlay copies into another checkout",
}


def misplaced(top):
    """The tracked, and the untracked but not ignored, files of the checkout TOP that sit outside the source
    folder and have a name that chezmoi reads, at any depth, or whose first part no list knows."""
    found = []
    for path in listed(top):
        first = path.split("/")[0]
        if first == SOURCE_DIR or not os.path.lexists(top / path) or placeholder(top, path):
            continue
        if path in LINKS and (top / path).is_symlink():
            continue
        named = any(map(FORM.fullmatch, path.split("/"))) and not any(
            path == own or own.endswith("/") and path.startswith(own) for own in NOT_OURS)
        if named or first not in TOP and not re.fullmatch(r"CHANGELOG-\d{4}-\d\d\.md", path):
            found.append(path)
    return found


def test_nothing_to_deploy_is_left_outside_the_source_folder():
    found = misplaced(ROOT)
    assert not found, (f"{found}: chezmoi reads only {SOURCE_DIR}/. Move a file to deploy there; the name of a "
                       "new file or folder of the repository's own joins TOP. One in chezmoi's form that is not "
                       "this source's own joins NOT_OURS, with the reason.")


def test_no_excuse_is_left_over():
    files = listed(ROOT)
    for own in NOT_OURS:
        assert any((p == own or own.endswith("/") and p.startswith(own)) and any(map(FORM.fullmatch, p.split("/")))
                   for p in files), f"NOT_OURS names {own}, which holds no such file any more: drop it"


@pytest.mark.parametrize("stray", ["dot_new", "run_after_new.sh", "private_dot_new/bin/x", "new/dot_x", "new/plain",
                                   "docs/dot_x", "setup/executable_x", "tests/new/private_x/y", "tools/x.tmpl",
                                   "docs/.chezmoiignore", ".chezmoidata/x.toml", "setup/.chezmoiroot", "tests/external_x/y",
                                   "setup/literal_x", "tools/x.literal", ".githooks/encrypted_x", "loops/readonly_x",
                                   *(f"{Path(sorted(LINKS)[0]).parent}/{name}" for name in ("seventh", "overlay-doctor"))])
def test_a_file_left_outside_the_source_folder_is_refused(tmp_path, stray):
    git(tmp_path, "init", "-q")
    for link in LINKS - {stray}:
        (tmp_path / link).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / link).symlink_to("../../x")
    assert misplaced(tmp_path) == []
    (tmp_path / stray).parent.mkdir(parents=True, exist_ok=True)
    if stray.endswith("seventh"):
        (tmp_path / stray).symlink_to("../../x")
    else:
        (tmp_path / stray).write_text("x")
    assert misplaced(tmp_path) == [stray]


@pytest.mark.skipif(not stat.S_ISCHR(os.stat("/dev/null").st_mode), reason="no device to look at")
def test_a_device_is_a_placeholder():
    assert stand_in(Path("/dev"), "null")


# --- each line of the maps names a file ----------------------------------------------------------

@pytest.mark.parametrize("name", ["coverage.map", "mutants.map"])
def test_every_path_of_a_map_matches_a_tracked_file(name):
    """The plugin refuses such a line of coverage.map as well; nothing else does for mutants.map."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
    tracked = listed.stdout.decode().split("\0")
    lost = []
    seen = 0
    for number, line in enumerate((ROOT / "tests" / name).read_text().splitlines(), 1):
        words = re.split(r"\s#", line)[0].split()
        if not words or line.startswith("#") or words[0] in ("slow", "critical", "env"):
            continue
        if name == "mutants.map":
            globs = words[:2]
        else:
            globs = words[1:] if words[0] in ("core", "exempt") else words[2:] if words[0] in ("tree", "refs") else words[1:]
        for glob in globs:
            seen += 1
            if not any(map(matcher([glob]), tracked)):
                lost.append(f"{name}:{number}: {glob}")
    assert seen, f"{name} holds no path, so nothing was judged"
    assert not lost, f"no tracked file matches: {lost}"


# --- the scripts that would run, for each switch -------------------------------------------------

# Made with this suite's own scripts() from commit 1402edf5, the last with the files at the top.
ALWAYS = {
    "linux": {"announce-sandbox-lock.sh", "check-external-pins.sh", "check-required-brew-tools.sh",
              "create-sandbox-deny-dirs.sh", "create-sandbox-grant-dirs.sh", "deploy-layer-fragment.sh",
              "generate-worktrunk-config.sh", "install-git-hooks.sh", "preserve-claude-md.sh", "setup-overlay.sh",
              "start-user-timers.sh", "sync-skill-externals.sh", "verify-skill-externals.sh"},
    "darwin": {"check-external-pins.sh", "check-required-brew-tools.sh", "create-sandbox-deny-dirs.sh",
               "create-sandbox-grant-dirs.sh", "deploy-layer-fragment.sh", "generate-worktrunk-config.sh",
               "install-git-hooks.sh", "load-disk-audit-agent.sh", "preserve-claude-md.sh",
               "reload-launchagents.sh", "setup-overlay.sh", "sync-skill-externals.sh",
               "verify-skill-externals.sh"},
}
# What a switch adds when it is on: {switch: {system: scripts}}. A switch with no entry adds nothing.
ADDS = {
    "devTls": {"linux": {"setup-dev-tls.sh"}, "darwin": {"setup-dev-tls.sh"}},
    "machineSnapshot": {"darwin": {"load-machine-snapshot-agent.sh"}},
    "nightlyAudit": {"darwin": {"load-nightly-audit-agent.sh"}},
    "miseActive": dict.fromkeys(("linux", "darwin"), {"create-mise-state-dir.sh", "trust-mise-configs.sh"}),
}
SWITCHES = ("alacrittyConfig", "claudeWorktrees", "devTls", "imageBump", "machineSnapshot", "miseActive",
            "miseStrict", "nightlyAudit", "sopsSecrets", "toolchainFloor")


def chezmoi(tmp, tree, data, *args, system=None, mise=False):
    """Run chezmoi on TREE in a home of its own, with no program on PATH but, where asked, a `mise`."""
    for folder in ("home", "bin"):
        (tmp / folder).mkdir(exist_ok=True)
    tool = tmp / "bin" / "mise"
    tool.unlink(missing_ok=True)
    if mise:
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
    config = tmp / "chezmoi.json"
    config.write_text(json.dumps({"data": {"dpi": "120", "domain": "personal", "overlayRepo": "", **data}}))
    over = ["--override-data", json.dumps({"chezmoi": {"os": system}})] if system else []
    return subprocess.run(
        [CHEZMOI, "--config", str(config), "--source", str(tree), "--destination", str(tmp / "home"),
         "--persistent-state", str(tmp / "state.db"), "--cache", str(tmp / "cache"), *over, *args],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
        env={"HOME": str(tmp / "home"), "PATH": str(tmp / "bin")})


@pytest.fixture
def tree(tmp_path):
    """A copy of this source without its downloads, which no script's place depends on."""
    copy = tmp_path / "source"
    shutil.copytree(chezmoi_source(ROOT, __file__), copy, symlinks=True)
    (copy / source_path(".chezmoiexternal.toml.tmpl")).unlink(missing_ok=True)
    return copy


def scripts(tmp, tree, system, data, mise):
    done = chezmoi(tmp, tree, data, "dump", "--format=json", "--include=scripts", system=system, mise=mise)
    assert done.returncode == 0, done.stderr
    found = [n.removeprefix(SCRIPTS_DIR + "/") for n, e in json.loads(done.stdout).items() if e["type"] == "script"]
    assert len(found) == len(set(found)), found
    return set(found)


def wrong_scripts(tmp, tree, system, mise):
    """{(switch, value): (scripts that would run too, scripts that would not)} against the lists above."""
    wrong = {}
    for switch, value in [(None, None)] + [(s, v) for s in SWITCHES for v in (True, False)]:
        want = set(ALWAYS[system])
        if value and (mise or switch != "miseActive"):
            want |= ADDS.get(switch, {}).get(system, set())
        got = scripts(tmp, tree, system, {switch: value} if switch else {}, mise)
        if got != want:
            wrong[switch, value] = (sorted(got - want), sorted(want - got))
    return wrong


@needs_chezmoi
@pytest.mark.parametrize("mise", [True, False], ids=["mise", "no-mise"])
@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_each_switch_runs_the_scripts_it_ran_before_the_move(tmp_path, tree, system, mise):
    assert wrong_scripts(tmp_path, tree, system, mise) == {}


@needs_chezmoi
def test_the_old_lines_would_switch_five_scripts_on(tmp_path, tree):
    """The control: with each script named as it was at the top, five switched-off scripts run."""
    ignore = tree / source_path(".chezmoiignore")
    ignore.write_text(ignore.read_text().replace(SCRIPTS_DIR + "/", ""))
    on = set()
    for system in ("linux", "darwin"):
        on |= set(wrong_scripts(tmp_path, tree, system, True)[None, None][0])
    assert on == {"setup-dev-tls.sh", "load-machine-snapshot-agent.sh", "load-nightly-audit-agent.sh",
                  "create-mise-state-dir.sh", "trust-mise-configs.sh"}


def test_every_switch_of_the_ignore_list_is_compared():
    text = (ROOT / source_path(".chezmoiignore")).read_text()
    read = set(re.findall(r'(?:get|hasKey) \. "(\w+)"', text)) - {"skipSkills"}
    assert read and read <= set(SWITCHES)


def test_each_script_says_when_it_runs():
    """A script with neither word runs among the files by its path, and this folder sorts first."""
    names = [p.name for p in (ROOT / source_path("run_x")).parent.iterdir() if p.name.startswith("run_")]
    assert names and all(re.search(r"_(?:before|after)_", n) for n in names), names


# Which scripts run once, and which again where their text changed. The rest run at each apply.
ONCE = {"deploy-layer-fragment.sh", "setup-dev-tls.sh", "setup-overlay.sh"}
ON_CHANGE = {"announce-sandbox-lock.sh", "generate-worktrunk-config.sh", "install-git-hooks.sh", "load-disk-audit-agent.sh",
             "load-machine-snapshot-agent.sh", "load-nightly-audit-agent.sh", "reload-launchagents.sh",
             "start-user-timers.sh", "trust-mise-configs.sh", "verify-skill-externals.sh"}


def test_each_script_runs_as_often_as_it_is_meant_to():
    """A step for one time, such as the one that writes certificates, must not run at each change of its text."""
    found = {"once_": set(), "onchange_": set(), None: set()}
    for path in (ROOT / source_path("run_x")).parent.glob("run_*"):
        words = re.fullmatch(r"run_(once_|onchange_)?(?:before_|after_)?(.+?)(?:\.tmpl)?", path.name)
        found[words[1]].add(words[2])
    assert found["once_"] == ONCE and found["onchange_"] == ON_CHANGE and found[None], found


# --- what lies in the folder and never lands -----------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("name", ["mise.toml", "mise.local.toml", "__pycache__/x.pyc",
                                  source_path("private_dot_local/bin/__pycache__/x.pyc").removeprefix(SOURCE_DIR + "/")])
def test_a_file_that_a_tool_leaves_in_the_folder_does_not_land(tmp_path, tree, name):
    """`mise use` writes the first two, and Python the others. The control has a name that no line holds."""
    for made in (name, name.replace("mise", "other").replace("__pycache__", "other")):
        path = tree / SOURCE_DIR / made
        path.parent.mkdir(exist_ok=True)
        path.write_text("x")
    listing = chezmoi(tmp_path, tree, {}, "managed")
    assert listing.returncode == 0, listing.stderr
    lines = listing.stdout.split("\n")
    assert [line for line in lines if re.search(r"(^|/)other", line)], "the control didn't land, so nothing was judged"
    assert not [line for line in lines if re.search(r"(^|/)(mise\.|__pycache__)", line)]


# --- the nightly run -----------------------------------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("system, target, line", [
    ("linux", ".config/systemd/user/dotfiles-nightly-audit.service", "Environment=DOTFILES_NIGHTLY_SOURCE={}\n"),
    ("darwin", "Library/LaunchAgents/local.dotfiles.nightly-audit.plist", "<string>{}</string>\n")])
def test_the_nightly_run_is_given_the_checkouts_top(tmp_path, tree, system, target, line):
    """It tests the commit in that folder, and `tests/` is not below home/."""
    git(tree, "init", "-q")
    out = tmp_path / "out"
    done = chezmoi(tmp_path, tree, {"nightlyAudit": True}, "cat", "--output", str(out), str(tmp_path / "home" / target),
                   system=system)
    assert done.returncode == 0, done.stderr
    assert line.format(tree) in out.read_text() and f"{tree}/{SOURCE_DIR}" not in out.read_text()


# --- the Brewfile ------------------------------------------------------------------------------

BREWFILE = source_path("dot_homebrew/Brewfile")


@needs_chezmoi
@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_the_brewfile_lands_on_macos_only_and_as_it_is_in_the_checkout(tmp_path, tree, system):
    """`brew bundle --global` reads ~/.homebrew/Brewfile. Elsewhere not even the folder lands."""
    listing = chezmoi(tmp_path, tree, {}, "managed", system=system)
    assert listing.returncode == 0, listing.stderr
    assert ".gitconfig" in listing.stdout.split("\n"), "nothing was listed, so nothing was judged"
    landed = [line for line in listing.stdout.split("\n") if "brew" in line.lower() and not line.startswith(".claude/")
              and not line.startswith(SCRIPTS_DIR)]
    assert landed == ([".homebrew", ".homebrew/Brewfile"] if system == "darwin" else [])
    if system == "darwin":
        out = tmp_path / "out"
        done = chezmoi(tmp_path, tree, {}, "cat", "--output", str(out), str(tmp_path / "home/.homebrew/Brewfile"),
                       system=system)
        assert done.returncode == 0, done.stderr
        assert out.read_bytes() == (ROOT / BREWFILE).read_bytes()


# --- the apply hooks -----------------------------------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("status", [0, 1])
def test_the_apply_hooks_are_found_at_the_top_and_a_failing_one_stops_the_apply(tmp_path, status):
    """A made-up checkout with one file to deploy and this source's own settings template."""
    top, home = tmp_path / "top", tmp_path / "home"
    (top / SOURCE_DIR).mkdir(parents=True)
    (top / "tests").mkdir()
    shutil.copy(ROOT / ".chezmoiroot", top)
    shutil.copy(ROOT / source_path(".chezmoi.toml.tmpl"), top / SOURCE_DIR)
    (top / source_path("dot_probe")).write_text("x\n")
    for name, code in (("pre", status), ("post", 0)):
        (top / "tests" / f"{name}-apply.sh").write_text(f'echo {name} >> "$HOME/ran"\nexit {code}\n')
    home.mkdir()
    config = home / ".config/chezmoi/chezmoi.toml"
    shared = [CHEZMOI, "--config", str(config), "--source", str(top), "--destination", str(home),
              "--persistent-state", str(tmp_path / "state.db"), "--cache", str(tmp_path / "cache")]
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    made = subprocess.run([*shared, "init", "--config-path", str(config), "--promptDefaults",
                           "--promptString", "Overlay repo git URL="],
                          env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert made.returncode == 0, made.stderr
    assert f'"{top}/tests/pre-apply.sh"' in config.read_text()
    assert f'"{top}/tests/post-apply.sh"' in config.read_text()
    done = subprocess.run([*shared, "apply", "--force"], env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    ran = (home / "ran").read_text().split()
    if status:
        assert done.returncode != 0 and ran == ["pre"] and not (home / ".probe").exists(), done.stderr
    else:
        assert done.returncode == 0 and ran == ["pre", "post"] and (home / ".probe").exists(), done.stderr


# --- the Git hooks -------------------------------------------------------------------------------

def install_hooks(tmp, checkout):
    """Render the installer from CHECKOUT and run it, as an apply would."""
    template = next((checkout / source_path("run_x")).parent.glob("run_*install-git-hooks.sh.tmpl"))
    made = chezmoi(tmp, checkout, {}, "execute-template", "--file", str(template))
    assert made.returncode == 0, made.stderr
    return subprocess.run(["sh", "-c", made.stdout], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env={"HOME": str(tmp / "home"), "PATH": os.environ["PATH"]})


def git(where, *args):
    subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True)


@needs_chezmoi
def test_both_git_hooks_are_installed(tmp_path, tree):
    git(tree, "init", "-q")
    done = install_hooks(tmp_path, tree)
    assert done.returncode == 0, done.stderr
    for name in ("pre-push", "pre-commit"):
        assert os.access(tree / ".git/hooks" / name, os.X_OK), done.stdout + done.stderr


@needs_chezmoi
def test_from_a_linked_worktree_the_hooks_go_to_the_checkout_that_git_reads(tmp_path, tree):
    main = tmp_path / "main"
    git(tmp_path, "init", "-q", str(main))
    git(main, "-c", "user.name=x", "-c", "user.email=x@host.invalid", "-c", "commit.gpgsign=false",
        "commit", "-q", "--allow-empty", "-m", "x")
    git(main, "worktree", "add", "-q", str(tmp_path / "linked"))
    shutil.copytree(tree, tmp_path / "linked", dirs_exist_ok=True, symlinks=True)
    done = install_hooks(tmp_path, tmp_path / "linked")
    assert done.returncode == 0, done.stderr
    for name in ("pre-push", "pre-commit"):
        assert os.access(main / ".git/hooks" / name, os.X_OK), done.stdout + done.stderr


@needs_chezmoi
def test_without_git_the_installer_ends_with_an_error(tmp_path, tree):
    done = install_hooks(tmp_path, tree)
    assert done.returncode != 0 and "no .git" in done.stderr, done.stdout


@needs_chezmoi
@pytest.mark.parametrize("there", [True, False], ids=["git", "no-git"])
def test_the_starter_kits_hook_script_ends_with_an_error_without_git(tmp_path, there):
    """A new layer copies this script. It hands the checkout's top to install-test-gate."""
    layer = tmp_path / "layer"
    (layer / "home").mkdir(parents=True)
    (layer / ".chezmoiroot").write_text("home\n")
    if there:
        git(layer, "init", "-q")
    kit = ROOT / "overlay-skeleton/opt-in/run_onchange_install-test-gate.sh.tmpl.example"
    made = chezmoi(tmp_path, layer, {}, "execute-template", "--file", str(kit))
    assert made.returncode == 0, made.stderr
    tool = tmp_path / "bin" / "install-test-gate"
    tool.write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{tmp_path}/given"\n')
    tool.chmod(0o755)
    done = subprocess.run([shutil.which("sh"), "-c", made.stdout], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, env={"HOME": str(tmp_path / "home"), "PATH": f"{tmp_path}/bin:/usr/bin:/bin"})
    if there:
        assert done.returncode == 0 and (tmp_path / "given").read_text() == str(layer), done.stderr
    else:
        assert done.returncode != 0 and f"{layer} has no .git" in done.stderr and not (tmp_path / "given").exists()


# --- what a script or a template takes from the checkout -----------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("found", ["runs", "missing", "not-executable"])
def test_an_apply_on_macos_stops_where_the_check_for_required_tools_is_missing(tmp_path, found):
    top = tmp_path / "top"
    (top / SOURCE_DIR).mkdir(parents=True)
    (top / ".chezmoiroot").write_text(SOURCE_DIR)
    checker = top / "setup" / "check-required-brew-tools"
    if found != "missing":
        checker.parent.mkdir()
        checker.write_text("#!/bin/sh\necho checked\n")
        checker.chmod(0o755 if found == "runs" else 0o644)
    script = ROOT / source_path("run_before_check-required-brew-tools.sh.tmpl")
    made = chezmoi(tmp_path, top, {}, "execute-template", "--file", str(script), system="darwin")
    assert made.returncode == 0, made.stderr
    done = subprocess.run([shutil.which("sh"), "-c", made.stdout], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if found == "runs":
        assert (done.returncode, done.stdout) == (0, "checked\n"), done.stderr
    else:
        assert done.returncode != 0 and str(checker) in done.stderr and "skipping" not in done.stderr, done.stderr


FAKE_BREW = """#!/bin/sh
# `brew bundle --file LIST`: put a program in place for each `brew "x"` line of LIST.
[ "$1 $2" = "bundle --file" ] && [ $# -eq 3 ] || exit 9
sed -n 's/^brew "\\([^"]*\\)".*/\\1/p' "$3" | while read -r tool; do
  printf '#!/bin/sh\\n' > "$HOME/.local/bin/$tool" && chmod +x "$HOME/.local/bin/$tool"
done
"""


@needs_chezmoi
def test_a_tool_that_only_the_new_brewfile_requires_stops_the_apply_before_a_file_is_written(tmp_path):
    """The whole way of a Mac after a pull: refused by the checkout's copy, not by the one in the home
    folder, then the printed command as it stands, then the apply."""
    top, home = tmp_path / "top", tmp_path / "home"
    old, new = 'brew "held-tool" # REQUIRED\n', 'brew "held-tool" # REQUIRED\nbrew "new-tool" # REQUIRED\n'
    script, checker = source_path("run_before_check-required-brew-tools.sh.tmpl"), "setup/check-required-brew-tools"
    for path in (".chezmoiroot", script, checker):
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, top / path)
    (top / BREWFILE).parent.mkdir()
    (top / BREWFILE).write_text(new)
    (top / source_path("dot_a-file")).write_text("x\n")
    landed = home / ".homebrew" / "Brewfile"
    landed.parent.mkdir(parents=True)
    landed.write_text(old)
    bins = home / ".local" / "bin"
    bins.mkdir(parents=True)
    for name, text in (("brew", FAKE_BREW), ("held-tool", "#!/bin/sh\n")):
        (bins / name).write_text(text)
        (bins / name).chmod(0o755)
    config = tmp_path / "chezmoi.toml"
    config.touch()
    env = {"HOME": str(home), "PATH": f"{bins}:/usr/bin:/bin", "BREW_PREFIXES": str(bins), "TMPDIR": str(tmp_path)}

    def apply():
        return subprocess.run(
            [CHEZMOI, "--config", str(config), "--source", str(top), "--destination", str(home), "--persistent-state",
             str(tmp_path / "state.db"), "--cache", str(tmp_path / "cache"), "--override-data",
             json.dumps({"chezmoi": {"os": "darwin"}}), "apply", "--force"],
            env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    refused = apply()
    assert refused.returncode != 0 and "not on PATH: new-tool\n" in refused.stderr, refused.stderr
    assert landed.read_text() == old and not (home / ".a-file").exists()
    command = f'brew bundle --file "{top / BREWFILE}"'
    assert f"fix: {command}," in refused.stderr
    fixed = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True)
    assert fixed.returncode == 0, fixed.stderr
    done = apply()
    assert done.returncode == 0, done.stderr
    assert landed.read_text() == new and (home / ".a-file").exists()


# Uses of the checkout's top, or of the source folder, with no path after them: {file: how many}.
BARE = {
    source_path("run_onchange_after_install-git-hooks.sh.tmpl"): 1,
    source_path("run_onchange_after_trust-mise-configs.sh.tmpl"): 1,
    source_path("dot_config/systemd/user/dotfiles-nightly-audit.service.tmpl"): 1,
    source_path("private_Library/LaunchAgents/local.dotfiles.nightly-audit.plist.tmpl"): 1,
    source_path("private_dot_local/bin/executable_install-test-gate"): 4,      # its help, and the text of a refusal
}
PLACE = r"\.chezmoi\.(workingTree|sourceDir)\b"
NAMED = (re.compile(r"\{\{-?\s*" + PLACE + r"\s*-?\}\}/([\w./-]+)"), re.compile(r"joinPath\s+" + PLACE + r'\s+"([^"]+)"'),
         re.compile(r'printf\s+"%s/([^"]+)"\s+' + PLACE))


def taken(top):
    """([each path that a file below the source folder of TOP takes from the checkout and that isn't there],
    {file: its uses of either place with no path that is known here})."""
    lost, bare = [], {}
    for rel in listed(top):
        path = top / rel
        if not rel.startswith(SOURCE_DIR + "/") or path.is_symlink() or not path.is_file():
            continue
        text = path.read_text(errors="replace")
        named = [m.groups() for form in NAMED for m in form.finditer(text)]
        for a, b in named:
            place, name = (a, b) if a in ("workingTree", "sourceDir") else (b, a)
            if not (top / ("" if place == "workingTree" else SOURCE_DIR) / name).exists():
                lost.append(f"{rel}: {name} below {place}")
        left = len(re.findall(PLACE, text)) - len(named)
        if left:
            bare[rel] = left
    return lost, bare


def test_what_a_script_takes_from_the_checkout_is_there():
    """Most of these stand behind a test for the file, so a wrong one says nothing: mise.toml's hash would
    read "none", and a check would never run."""
    lost, bare = taken(ROOT)
    assert not lost, f"a name that leads nowhere: {lost}. The checkout's top is workingTree; sourceDir is {SOURCE_DIR}/"
    assert bare == BARE, "give each use of the checkout's top, or of the source folder, its path, or count it in BARE"


@pytest.mark.parametrize("line, wrong", [
    ('sh "{{ .chezmoi.sourceDir }}/setup/x"', True), ('sh "{{ .chezmoi.workingTree }}/setup/x"', False),
    ('{{ if stat (joinPath .chezmoi.sourceDir "mise.toml") }}', True), ('{{ joinPath .chezmoi.workingTree "mise.toml" }}', False),
    ('{{ printf "%s/setup/x" .chezmoi.sourceDir }}', True), ('{{ joinPath .chezmoi.sourceDir "dot_x" }}', False)])
def test_a_name_that_leads_nowhere_is_found(tmp_path, line, wrong):
    git(tmp_path, "init", "-q")
    script = tmp_path / source_path("run_after_x.sh.tmpl")
    for path in (script, tmp_path / "setup/x", tmp_path / "mise.toml", tmp_path / source_path("dot_x")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(line)
    script.write_text(line)
    for path in ("setup/x", "mise.toml"):
        (tmp_path / path).write_text("")
    (tmp_path / source_path("dot_x")).write_text("")
    lost, bare = taken(tmp_path)
    assert bool(lost) == wrong and bare == {}, (lost, bare)


# Who types the place of a checkout of this source: {file: why}. A program of the repository finds its files
# from its own place, and an installed tool asks chezmoi, so that neither goes on in silence on a wrong path.
PLACED = {
    "setup/bootstrap-mac.sh": "asks if chezmoi's own default place holds a clone, and pulls it; it opens no file there",
    source_path("private_dot_local/bin/executable_hook-doctor"): "names the checkout's top alone, for git",
    source_path("private_dot_local/bin/executable_sandbox-route-scan"): "names the checkout's top alone, for a walk",
    "overlay-skeleton/opt-in/dot-githooks-pre-commit.example": "BASE_SRC names another; it opens setup/, at the top",
}


def placed(top):
    """The files of TOP that type the place of a checkout, tests and pages aside. Git lists them, so a dot
    folder such as .githooks/ is read like any other."""
    return {rel for rel in listed(top)
            if not rel.startswith("tests/") and not rel.endswith((".md", ".md.tmpl")) and (top / rel).is_file()
            and re.search(r"share/chezmoi(?![\w-])", (top / rel).read_text(errors="replace"))}


def test_no_other_program_types_the_place_of_a_checkout():
    assert placed(ROOT) == set(PLACED)


@pytest.mark.parametrize("name", ["setup/x", ".githooks/x", source_path("run_after_x.sh"), source_path("private_dot_local/bin/executable_x")])
def test_a_typed_checkout_is_found_in_any_folder(tmp_path, name):
    git(tmp_path, "init", "-q")
    (tmp_path / name).parent.mkdir(parents=True)
    (tmp_path / name).write_text('cat "$HOME/.local/share/chezmoi/setup/y" "$HOME/.local/share/chezmoi-overlay/z"\n')
    (tmp_path / "other").write_text("~/.local/share/chezmoi-overlay\n")
    assert placed(tmp_path) == {name}


def test_each_exclusion_of_the_spelling_check_names_a_tracked_file():
    lines = [x.split(":", 1)[1].strip() for x in (ROOT / ".us-spelling-lint").read_text().splitlines()
             if x.startswith("exclude:")]
    tracked = listed(ROOT)
    assert lines and not [x for x in lines if not any(p.startswith(x) for p in tracked)]


# Made-up files that Git ignored beside a file to deploy before the files moved, each by a line of its own.
MADE = {"__pycache__/": "private_dot_local/bin/__pycache__/x.pyc", "node_modules/": "dot_claude/skills/x/node_modules/y",
        ".nx/": "dot_config/x/.nx/y", ".pytest_cache/": ".pytest_cache/x", ".worktrees/": ".worktrees/x"}


@pytest.mark.parametrize("line", MADE)
def test_what_git_ignored_before_the_move_it_ignores_below_the_source_folder(tmp_path, line):
    git(tmp_path, "init", "-q")
    shutil.copy(ROOT / ".gitignore", tmp_path)
    asked = subprocess.run(["git", "-C", str(tmp_path), "check-ignore", "-v", source_path(MADE[line])],
                           capture_output=True, text=True)
    assert asked.stdout.split(":", 2)[-1].split("\t")[0] == line, asked.stdout or "not ignored"


def test_every_line_that_reaches_any_folder_is_asked():
    lines = [x for x in (ROOT / ".gitignore").read_text().splitlines() if x and not x.startswith("#")]
    assert lines and {x for x in lines if "/" not in x.rstrip("/")} == set(MADE)


def test_git_ignores_no_tracked_file():
    held = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-ci", "--exclude-standard"],
                          capture_output=True, text=True, check=True).stdout
    assert not held, f"a new file beside these would be left out of a commit: {held}"


def old_places(text):
    """The entries of the source folder that TEXT names without the folder before them."""
    names = "|".join(map(re.escape, ENTRIES))
    return re.findall(rf"(?<![\w.-])(?<!{SOURCE_DIR}/)(?:{names}|run_\w+)(?![\w.-])", re.sub(r"(?m)^#.*", "", text))


@pytest.mark.parametrize("name", [".gitignore", ".codespellrc", ".us-spelling-lint", ".githooks/pre-commit", ".githooks/pre-push"])
def test_no_list_at_the_top_names_an_old_place(name):
    assert (text := (ROOT / name).read_text()) and old_places(text) == []


@pytest.mark.parametrize("line, wrong", [("/dot_ssh/x", True), ("skip = dot_tmux.conf,x", True), ("sh private_dot_local/bin/x", True),
                                         (f"exclude: {SOURCE_DIR}/dot_tmux.conf", False), ("x/", False)])
def test_an_old_place_in_a_list_is_found(line, wrong):
    assert bool(old_places(line)) == wrong


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
