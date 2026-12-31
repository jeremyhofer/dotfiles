#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for what a first install needs: a config that renders on a machine with none, and the private
layer's settings in ~/.claude/settings.json when the apply ends.

Run: python3 tests/apply-suites.py run suite-first-install
 or: uv run --script tests/test-first-install.py [-k <pattern>]

Templates are rendered with `execute-template`, and each script runs by itself in a scratch HOME with a
stand-in for chezmoi. The cases for a layer that lost its clone or its config alone run a real `apply` and
`init`, of a layer in the fixture, into the scratch HOME. The hook after an apply runs from a fixture
repository, so that it can never start the suites of the checkout under test.

What is held:

* `.chezmoi.toml.tmpl` renders for a Linux machine with no config, and keeps an existing `dpi`.
* Where a layer is named, holds a settings fragment and has not deployed it, the script before the
  base's files deploys the layer's ~/.dotlocal and excludes its scripts; its failure does not fail the
  apply. It runs `init` only where the layer has no config yet.
* Settings that lack a sandbox key, a deny or an ensured rule of the fragment, or a fragment that
  fails, are said on stderr after the apply, and the hook does not exit 0.
* The script after the base's files installs a layer whole on a new machine, and goes on with an install that
  broke. Where the layer was installed before, it applies nothing. A record it can't read stops it with 1.
* Where an installed layer's clone or config is gone, the script names it, and the steps that it gives end in
  a `chezmoi-overlay apply` that works.
* Both scripts find the layer's config template at the top of its source and below its `.chezmoiroot`, which
  they read as chezmoi does. A path there that chezmoi refuses, or a folder that is not there, is said, and neither
  writes a config or applies anything.
* No layer, no fragment, complete settings, another fragment named by CLAUDE_SETTINGS_FRAGMENT, a dry
  run and a run by hand: no new message.

What real chezmoi has to show is in test-layer-repair.py.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")

DECLARED = {"sandbox": {"enabled": True, "filesystem": {"allowWrite": ["~/.local/state/example"]}},
            "permissions": {"deny": ["Edit(~/.local/state/example/keys/**)"]},
            "editorMode": "vim"}
ENSURED = ["Bash(example *)"]
COMPLETE = {"sandbox": {"enabled": True,
                        "filesystem": {"allowWrite": ["~/.cache", "~/.local/state/example"]}},
            "permissions": {"deny": ["Edit(~/.cache/yay)", "Edit(~/.local/state/example/keys/**)"],
                            "allow": ["Read", "Bash(example *)"]},
            "editorMode": "vim", "model": "kept"}


# --- the config template ----------------------------------------------------------------------------

def render(tmp: Path, config: str) -> dict:
    cfg = tmp / "chezmoi.toml"
    cfg.write_text(config)
    with open(ROOT / source_path(".chezmoi.toml.tmpl")) as template:
        done = subprocess.run(
            [CHEZMOI, "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)),
             "--persistent-state", str(tmp / "state.db"), "--cache", str(tmp / "cache"),
             "execute-template", "--init", "--no-tty", "--promptString",
             "Domain (personal|work)=personal,Overlay repo git URL=none,Display DPI=120"],
            stdin=template, capture_output=True, text=True, timeout=60,
            env={"HOME": str(tmp), "PATH": os.environ["PATH"]})
    assert done.returncode == 0, done.stderr
    return tomllib.loads(done.stdout)["data"]


needs_linux_chezmoi = pytest.mark.skipif(CHEZMOI is None or sys.platform != "linux",
                                         reason="needs chezmoi on Linux: the template asks dpi there only")


@needs_linux_chezmoi
def test_the_config_renders_on_a_machine_with_none(tmp_path):
    assert render(tmp_path, "")["dpi"] == "120"


@needs_linux_chezmoi
def test_the_config_keeps_an_existing_dpi(tmp_path):
    assert render(tmp_path, '[data]\n    dpi = "96"\n')["dpi"] == "96"


# --- the script before the base's files -------------------------------------------------------------

RECORD = "Devel/mani.yaml"

# Records each call; `source-path` fails where the layer manages no fragment.
LAYER_CHEZMOI = """#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
command = [a for a in sys.argv[1:] if a in ("init", "source-path", "apply")]
with open(home + "/calls.jsonl", "a") as log:
    log.write(json.dumps(sys.argv[sys.argv.index(command[0]):]) + "\\n")
fake = os.environ.get("FAKE", "")
if fake.startswith("record-"):
    fake = fake[len("record-"):] if sys.argv[-1].endswith("mani.yaml") else ""
if command[0] == "source-path" and fake in ("ignored", "broken"):
    print("chezmoi: x: not managed" if fake == "ignored" else "chezmoi: bad template",
          file=sys.stderr)
    sys.exit(1)
if command[0] == "apply" and fake == "fail":
    sys.exit(1)
"""


def rendered(tmp_path: Path, name: str, overlay: str, home: Path) -> str:
    cfg = tmp_path / "chezmoi.toml"
    cfg.write_text(f'[data]\n    overlayRepo = "{overlay}"\n')
    with open(ROOT / name) as source:
        return subprocess.run(
            [CHEZMOI, "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)),
             "--persistent-state", str(tmp_path / "state.db"), "--cache", str(tmp_path / "cache"),
             "execute-template"], stdin=source, capture_output=True, text=True, timeout=60, check=True,
            env={"HOME": str(home), "PATH": os.environ["PATH"]}).stdout


def before_script(tmp_path: Path, overlay="https://host.invalid/layer.git", deployed=False,
                  template=True, fragment="dot_dotlocal/claude/executable_settings-declared",
                  config=False, root="", holds=None, record=None, **extra):
    home = tmp_path / "home"
    layer = home / ".local" / "share" / "chezmoi-overlay"
    (layer / ".git").mkdir(parents=True)
    if template:
        (layer / root).mkdir(exist_ok=True)
        (layer / root / ".chezmoi.toml.tmpl").write_text("")
    if root or holds is not None:
        (layer / ".chezmoiroot").write_text(root + "\n" if holds is None else holds)
    if fragment:
        (layer / root / fragment).parent.mkdir(parents=True)
        (layer / root / fragment).write_text("")
    if config:
        (home / ".config" / "chezmoi" / "overlay").mkdir(parents=True)
        (home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml").write_text("[data]\n")
    if record:
        (home / RECORD).parent.mkdir()
        (home / RECORD).symlink_to("nowhere") if record == "link" else (home / RECORD).write_text(record)
    if deployed:
        (home / ".dotlocal" / "claude").mkdir(parents=True)
        (home / ".dotlocal" / "claude" / "settings-declared").write_text("")
    script = rendered(tmp_path, source_path("run_once_before_deploy-layer-fragment.sh.tmpl"), overlay, home)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "chezmoi").write_text(LAYER_CHEZMOI)
    (bin_ / "chezmoi").chmod(0o755)
    done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=60,
                          env={"HOME": str(home), "PATH": f"{bin_}:{os.environ['PATH']}"} | extra)
    log = home / "calls.jsonl"
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return done, calls, home


needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi is not installed")


@needs_chezmoi
@pytest.mark.parametrize("template", [True, False])
def test_the_layers_dotlocal_is_deployed_before_the_bases_files(tmp_path, template):
    done, calls, home = before_script(tmp_path, template=template)
    assert done.returncode == 0, done.stderr
    fragment = str(home / ".dotlocal" / "claude" / "settings-declared")
    assert calls == ([["init"]] if template else []) + [
        ["source-path", fragment], ["apply", "--exclude=scripts", str(home / ".dotlocal")],
        ["source-path", str(home / RECORD)], ["apply", "--exclude=scripts", str(home / RECORD)]]
    assert "is expected" in done.stdout


@needs_chezmoi
@pytest.mark.parametrize("record", ["projects: {}\n", "link"])
def test_a_fleet_record_that_exists_is_never_written(tmp_path, record):
    done, calls, home = before_script(tmp_path, record=record)
    assert done.returncode == 0, done.stderr
    assert str(home / RECORD) not in json.dumps(calls)


@needs_chezmoi
@pytest.mark.parametrize("how", [{"overlay": ""}, {"deployed": True},
                                 {"CLAUDE_SETTINGS_FRAGMENT": "/elsewhere"}])
def test_the_script_does_nothing_and_says_nothing(tmp_path, how):
    done, calls, _ = before_script(tmp_path, **how)
    assert (done.returncode, done.stdout, done.stderr, calls) == (0, "", "", [])


@needs_chezmoi
def test_a_layer_with_no_fragment_is_left_to_its_own_apply(tmp_path):
    done, calls, home = before_script(tmp_path, fragment="")
    assert (done.returncode, done.stdout, done.stderr, calls) == (0, "", "", [])
    assert not (home / ".config" / "chezmoi").exists()


@needs_chezmoi
@pytest.mark.parametrize("how", [
    {"fragment": "dot_dotlocal/claude/settings-declared"},
    {"fragment": "private_dot_dotlocal/private_claude/private_executable_settings-declared.tmpl"},
    {"fragment": "exact_dot_dotlocal/claude/executable_settings-declared", "root": "home"},
])
def test_the_fragment_is_found_under_any_prefix_and_suffix(tmp_path, how):
    _, calls, _ = before_script(tmp_path, **how)
    assert [c[0] for c in calls] == ["init", "source-path", "apply", "source-path", "apply"]


@needs_chezmoi
def test_a_config_that_exists_is_used_as_it_is(tmp_path):
    done, calls, home = before_script(tmp_path, config=True)
    assert done.returncode == 0, done.stderr
    assert [c[0] for c in calls] == ["source-path", "apply", "source-path", "apply"]
    assert (home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml").read_text() == "[data]\n"


@needs_chezmoi
def test_a_fragment_that_chezmoiignore_keeps_out_is_not_a_fault(tmp_path):
    done, calls, _ = before_script(tmp_path, FAKE="ignored")
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert [c[0] for c in calls] == ["init", "source-path"]


@needs_chezmoi
@pytest.mark.parametrize("fake", ["fail", "broken"])
def test_a_deploy_that_fails_is_said_and_does_not_fail_the_apply(tmp_path, fake):
    done, _, _ = before_script(tmp_path, FAKE=fake)
    assert done.returncode == 0
    assert "could not deploy" in done.stderr
    in_order(done.stderr, "`chezmoi-overlay apply`", "`chezmoi apply ~/.claude/settings.json`")


def in_order(text, *parts):
    at = [text.find(part) for part in parts]
    assert -1 not in at and at == sorted(at), (parts, text)


@needs_chezmoi
@pytest.mark.parametrize("fake,said", [("record-ignored", ""), ("record-broken", "bad template"), ("record-fail", "could not deploy")])
def test_a_layer_without_a_record_is_no_fault_and_one_that_cannot_be_read_is_said(tmp_path, fake, said):
    done, calls, home = before_script(tmp_path, FAKE=fake)
    assert done.returncode == 0
    assert ["apply", "--exclude=scripts", str(home / ".dotlocal")] in calls
    assert (["apply", "--exclude=scripts", str(home / RECORD)] in calls) == (fake == "record-fail")
    assert said in done.stderr and ("or the layer's fleet record" in done.stderr) == bool(said)
    assert ("deployed ~/.dotlocal first" in done.stdout) == (not said)


# --- the script after the base's files ---------------------------------------------------------------

# Records each call, and whether the mark of an unfinished install was there. `init` writes the config.
# The parse of the record goes to the real chezmoi.
AFTER_CHEZMOI = """#!/usr/bin/env python3
import json, os, sys
home, args = os.environ["HOME"], sys.argv[1:]
overlay = home + "/.config/chezmoi/overlay"
if "execute-template" in args:
    os.execv(os.environ["REAL_CHEZMOI"], ["chezmoi", *args])
[command] = [a for a in args if a in ("init", "state", "apply")]
four = ["--config", overlay + "/chezmoi.toml", "--source", home + "/.local/share/chezmoi-overlay",
        "--persistent-state", overlay + "/chezmoistate.boltdb", "--cache", home + "/.cache/chezmoi/overlay"]
assert args[:8] == four, args
with open(home + "/calls.jsonl", "a") as log:
    log.write(json.dumps([command, os.path.exists(overlay + "/setup-unfinished")]) + "\\n")
if command == "state":
    sys.stdout.write(open(home + "/record").read())
if command == "init":
    open(overlay + "/chezmoi.toml", "w").write("from init\\n")
sys.exit(1 if command == os.environ.get("FAILS") else 0)
"""

BY_HAND = "# by hand\n"


class After:
    """A scratch home with a cloned layer, and the script after the base's files."""
    def __init__(self, tmp_path: Path, record=None, mark=False, config=False, root="", holds=None, cloned=True, template=True):
        self.tmp, self.home = tmp_path, tmp_path / "home"
        self.overlay = self.home / ".config" / "chezmoi" / "overlay"
        self.config, self.mark = self.overlay / "chezmoi.toml", self.overlay / "setup-unfinished"
        layer = self.home / ".local" / "share" / "chezmoi-overlay"
        self.home.mkdir()
        if cloned:
            (layer / ".git").mkdir(parents=True)
            (layer / root).mkdir(exist_ok=True)
            if root or holds is not None:
                (layer / ".chezmoiroot").write_text(root + "\n" if holds is None else holds)
            if template:
                (layer / root / ".chezmoi.toml.tmpl").write_text("")
        if mark or config:
            self.overlay.mkdir(parents=True)
        if mark:
            self.mark.write_text("")
        if config:
            self.config.write_text(BY_HAND)
        said = record if isinstance(record, str) else json.dumps(self.named(record or {}))
        (self.home / "record").write_text(said)
        bin_ = tmp_path / "bin"
        bin_.mkdir()
        (bin_ / "chezmoi").write_text(AFTER_CHEZMOI)
        (bin_ / "chezmoi").chmod(0o755)
        self.path = f"{bin_}:{os.environ['PATH']}"

    def named(self, record: dict) -> dict:
        """A record of chezmoi's shape: `~` is the home, and a path is given with its type."""
        entries = {str(self.home) + path[1:]: {"type": kind} for path, kind in record.items() if path != "scripts"}
        return {"configState": {}, "entryState": entries, "scriptState": record.get("scripts", {})}

    def run(self, **extra):
        script = rendered(self.tmp, source_path("run_once_after_setup-overlay.sh.tmpl"), str(self.tmp / "no-such-origin"), self.home)
        done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=60,
                              env={"HOME": str(self.home), "PATH": self.path, "REAL_CHEZMOI": CHEZMOI} | extra)
        log = self.home / "calls.jsonl"
        return done, [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


# What deploy-layer-fragment leaves on a new machine whose layer has a settings fragment.
EARLY_RECORD = {"~/.dotlocal": "dir", "~/.dotlocal/claude": "dir", "~/.dotlocal/claude/settings-declared": "file",
                "~/Devel": "dir", "~/Devel/mani.yaml": "file"}


@needs_chezmoi
@pytest.mark.parametrize("record", [{}, "{}", EARLY_RECORD, {"~/.dotlocal": "symlink"}],
                         ids=["empty", "braces", "early", "early, a link"])
def test_a_new_machine_gets_the_whole_layer_under_a_mark(tmp_path, record):
    after = After(tmp_path, record=record)
    done, calls = after.run()
    assert done.returncode == 0, done.stderr
    assert calls == [["state", False], ["init", True], ["apply", True]]
    assert not after.mark.exists()


@needs_chezmoi
def test_a_config_that_the_early_script_wrote_is_kept(tmp_path):
    after = After(tmp_path, record=EARLY_RECORD, config=True)
    done, calls = after.run()
    assert done.returncode == 0, done.stderr
    assert calls == [["state", False], ["apply", True]] and after.config.read_text() == BY_HAND


@needs_chezmoi
@pytest.mark.parametrize("config", [True, False])
def test_an_install_that_broke_goes_on_and_keeps_its_config(tmp_path, config):
    """The record names a script already, and the mark counts before it."""
    after = After(tmp_path, record={"scripts": {"a": {}}, "~/first.sh": "script"}, mark=True, config=config)
    done, calls = after.run()
    assert done.returncode == 0, done.stderr
    assert calls == ([] if config else [["init", True]]) + [["apply", True]]
    assert after.config.read_text() == (BY_HAND if config else "from init\n")
    assert not after.mark.exists()


@needs_chezmoi
@pytest.mark.parametrize("fails", ["clone", "init", "apply"])
def test_an_install_that_breaks_leaves_its_mark(tmp_path, fails):
    after = After(tmp_path, cloned=fails != "clone")
    done, _ = after.run(FAILS=fails)
    assert done.returncode != 0 and after.mark.exists(), done.stderr


@needs_chezmoi
@pytest.mark.parametrize("record", [
    {"scripts": {"a": {"name": "x.sh"}}}, {"~/x.sh": "script"}, {"~/.dotlocal/x.sh": "script"},
    {"~/.layerfile": "file"}, {"~/.layerlink": "symlink"}, {"~/.dotlocal-other": "file"},
    {"~/Devel/mani.yaml.other": "file"}], ids=lambda record: next(iter(record)))
def test_where_the_layer_was_installed_nothing_is_applied(tmp_path, record):
    after = After(tmp_path, record=EARLY_RECORD | record, config=True, cloned=False)
    done, calls = after.run()
    assert (done.returncode, done.stderr, calls) == (0, "", [["state", False]])
    assert "installed before" in done.stdout and "`chezmoi-overlay apply`" in done.stdout
    assert after.config.read_text() == BY_HAND and not after.mark.exists()
    assert not (after.home / ".local/share/chezmoi-overlay").exists()


@needs_chezmoi
@pytest.mark.parametrize("record,fails", [("{}", "state"), ("", ""), ("not a record", ""), ("[]", ""), ("null", "")])
def test_a_record_that_cannot_be_read_stops_the_script_with_1(tmp_path, record, fails):
    after = After(tmp_path, record=record, config=True)
    done, calls = after.run(FAILS=fails)
    assert done.returncode == 1 and "can't read" in done.stderr, done.stderr
    assert calls == [["state", False]]
    assert after.config.read_text() == BY_HAND and not after.mark.exists()


@needs_chezmoi
def test_with_no_layer_named_the_script_asks_nothing(tmp_path):
    after = After(tmp_path)
    script = rendered(tmp_path, source_path("run_once_after_setup-overlay.sh.tmpl"), "", after.home)
    done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=60,
                          env={"HOME": str(after.home), "PATH": after.path, "REAL_CHEZMOI": CHEZMOI})
    assert done.returncode == 0 and "skipping" in done.stdout, done.stderr
    assert not (after.home / "calls.jsonl").exists() and not after.overlay.exists()


@needs_chezmoi
@pytest.mark.parametrize("root", ["", "home"])
def test_the_script_after_finds_the_config_template_in_both_forms(tmp_path, root):
    after = After(tmp_path, root=root)
    done, _ = after.run()
    assert done.returncode == 0, done.stderr
    assert after.config.read_text() == "from init\n"


@needs_chezmoi
@pytest.mark.parametrize("root", ["", "home"])
def test_a_layer_with_no_config_template_gets_the_small_config(tmp_path, root):
    after = After(tmp_path, root=root, template=False)
    done, calls = after.run()
    assert done.returncode == 0, done.stderr
    assert "init" not in [name for name, _ in calls] and "[data]" in after.config.read_text()


@needs_chezmoi
@pytest.mark.parametrize("root", ["", "home"])
def test_the_script_before_finds_the_config_template_in_both_forms(tmp_path, root):
    _, calls, home = before_script(tmp_path, root=root)
    assert calls[0] == ["init"]
    assert not (home / ".config/chezmoi/overlay/chezmoi.toml").exists(), "written by hand, with no data"


# --- an installed layer that lost its clone or its config --------------------------------------------

class Installed:
    """A machine whose layer the script installed. chezmoi, git and chezmoi-overlay are real. The stand-ins are
    the home and the layer's repository, a folder of the fixture."""
    def __init__(self, tmp_path: Path, template: bool):
        self.tmp, self.home = tmp_path, tmp_path / "home"
        self.source = self.home / ".local" / "share" / "chezmoi-overlay"
        self.config = self.home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml"
        self.written = self.home / ".layerfile"
        self.template = template
        self.repository = tmp_path / "layer"
        bin_ = self.home / ".local" / "bin"
        bin_.mkdir(parents=True)
        shutil.copy(ROOT / source_path("private_dot_local/bin/executable_chezmoi-overlay"), bin_ / "chezmoi-overlay")
        (bin_ / "chezmoi-overlay").chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": os.pathsep.join(
            [str(bin_), str(Path(CHEZMOI).parent), os.environ["PATH"]])}
        self.repository.mkdir()
        if template:
            (self.repository / ".chezmoi.toml.tmpl").write_text('[data]\n    role = "from the layer"\n')
        self.git("init", "-q")
        self.add(self.repository, "dot_layerfile")
        done = self.script()
        assert done.returncode == 0 and self.written.read_text() == "from the layer\n", done.stderr

    def git(self, *command):
        subprocess.run(["git", "-C", str(self.repository), "-c", "user.name=fixture", "-c",
                        "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", *command],
                       check=True, env=self.env)

    def add(self, folder: Path, name: str):
        """A file of the layer. With a config template, its text comes from the config's data."""
        if self.template:
            (folder / f"{name}.tmpl").write_text("{{ .role }}\n")
        else:
            (folder / name).write_text("from the layer\n")
        if folder == self.repository:
            self.git("add", ".")
            self.git("commit", "-qm", "fixture")

    def script(self):
        script = rendered(self.tmp, source_path("run_once_after_setup-overlay.sh.tmpl"), str(self.repository), self.home)
        return self.shell(script)

    def shell(self, command: str):
        return subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True, timeout=60,
                              env=self.env, stdin=subprocess.DEVNULL)

    def lose(self, what: str):
        if what in ("clone", "both"):
            shutil.rmtree(self.source)
        if what in ("config", "both"):
            self.config.unlink()


CLONE = "git clone REPOSITORY ~/.local/share/chezmoi-overlay"
CONFIG = ["touch ~/.config/chezmoi/overlay/chezmoi.toml", "chezmoi-overlay init"]
STEPS = {"clone": [CLONE], "config": CONFIG, "both": [CLONE] + CONFIG}


@needs_chezmoi
@pytest.mark.parametrize("template", [True, False], ids=["a config template", "no config template"])
@pytest.mark.parametrize("gone", list(STEPS))
def test_an_installed_layer_that_lost_a_part_is_given_steps_that_work(tmp_path, gone, template):
    machine = Installed(tmp_path, template)
    machine.lose(gone)
    # A file that no apply has written yet, so that the last step shows that it applies.
    machine.add(machine.repository, "dot_later")
    if machine.source.exists():
        machine.add(machine.source, "dot_later")
    later = machine.home / ".later"
    done = machine.script()
    assert (done.returncode, done.stderr) == (0, ""), done.stderr
    assert "installed before" in done.stdout and str(machine.repository) not in done.stdout, done.stdout
    assert (str(machine.source) in done.stdout) == (gone != "config"), done.stdout
    assert (str(machine.config) in done.stdout) == (gone != "clone"), done.stdout
    assert machine.source.exists() == (gone == "config") and machine.config.exists() == (gone == "clone")
    assert not later.exists() and not (machine.config.parent / "setup-unfinished").exists()
    steps = re.findall("`([^`]+)`", done.stdout)
    assert steps == STEPS[gone] + ["chezmoi-overlay apply"], done.stdout
    for step in steps:
        ran = machine.shell(step.replace("REPOSITORY", str(machine.repository)))
        assert ran.returncode == 0, (step, ran.stdout, ran.stderr)
    assert later.read_text() == machine.written.read_text() == "from the layer\n"


@needs_chezmoi
def test_an_installed_layer_with_both_parts_is_told_to_apply_it(tmp_path):
    after = After(tmp_path, record=EARLY_RECORD | {"~/.layerfile": "file"}, config=True)
    done, calls = after.run()
    assert (done.returncode, done.stderr, calls) == (0, "", [["state", False]])
    assert done.stdout == "overlay: installed before, so it isn't applied now. To apply it, run `chezmoi-overlay apply`.\n"


# --- .chezmoiroot -------------------------------------------------------------------------------------

# What the file holds, and the folder that chezmoi reads then: "" is the top, None a path that chezmoi refuses.
# UP_AND_BACK is such a path up to chezmoi 2.75.0. From 2.75.1 chezmoi refuses only a path that leaves the
# checkout, and reads this one as "home". The scripts refuse any ".." on every version.
UP_AND_BACK = "a/../home\n"
ROOTS = [("home\n", "home"), ("  home \t\n", "home"), ("\nhome\n", "home"), ("home\r\n", "home"),
         ("home/\n", "home"), ("./home\n", "home"), (".\n", ""), ("home\nother\n", "home\nother"),
         ("", None), ("/home\n", None), (UP_AND_BACK, None), ("a/../../home\n", None)]


def chezmoi_reads(tmp: Path, content: str):
    """chezmoi's own answer for a checkout whose .chezmoiroot holds `content`."""
    top = tmp / "asked"
    top.mkdir()
    (top / ".chezmoiroot").write_text(content)
    done = subprocess.run(
        [CHEZMOI, "--config", os.devnull, "--config-format", "toml", "--source", str(top),
         "--persistent-state", str(tmp / "asked.db"), "--cache", str(tmp / "asked-cache"),
         "execute-template", "{{ .chezmoi.sourceDir }}"], capture_output=True, text=True, timeout=60,
        env={"HOME": str(tmp), "PATH": os.environ["PATH"]})
    if done.returncode:
        assert "invalid path" in done.stderr, done.stderr
        return None
    return "" if done.stdout == str(top) else done.stdout.removeprefix(f"{top}/")


@needs_chezmoi
@pytest.mark.parametrize("content,folder", ROOTS, ids=[repr(content) for content, _ in ROOTS])
def test_both_scripts_read_chezmoiroot_as_chezmoi_does(tmp_path, content, folder):
    """The config template and the fragment are in that folder alone, so a script finds both only if it names it.
    Where chezmoi refuses the path, both find them at any reading of it, and must use neither."""
    assert chezmoi_reads(tmp_path, content) in ((None, "home") if content == UP_AND_BACK else (folder,))
    for name in ("before", "after"):
        (tmp_path / name).mkdir()
    at = folder if folder is not None else "home"
    early, calls, home = before_script(tmp_path / "before", root=at, holds=content)
    after = After(tmp_path / "after", root=at, holds=content)
    done, asked = after.run()
    if folder is None:
        assert calls == [] and not (home / ".config/chezmoi/overlay/chezmoi.toml").exists()
        assert early.returncode == 0 and "a path that chezmoi refuses" in early.stderr, early.stderr
        assert done.returncode == 1 and "a path that chezmoi refuses" in done.stderr, done.stderr
        assert asked == [["state", False]] and not after.config.exists() and after.mark.exists()
    else:
        assert [c[0] for c in calls] == ["init", "source-path", "apply", "source-path", "apply"]
        assert done.returncode == 0, done.stderr
        assert after.config.read_text() == "from init\n"


@needs_chezmoi
@pytest.mark.parametrize("content", ["nothing\n", ".chezmoiroot\n"], ids=["missing", "a file"])
def test_a_folder_that_is_not_there_is_said_by_both_scripts(tmp_path, content):
    """chezmoi takes such a path. A script that did would deploy no fragment, or write a config without its data."""
    for name in ("before", "after"):
        (tmp_path / name).mkdir()
    done, calls, home = before_script(tmp_path / "before", root="home", holds=content)
    said = "names '%s', which is not a folder there" % content.strip()
    assert (done.returncode, calls) == (0, []), done.stderr
    assert said in done.stderr and "could not deploy" in done.stderr, done.stderr
    assert not (home / ".config/chezmoi/overlay/chezmoi.toml").exists()
    after = After(tmp_path / "after", root="home", holds=content)
    done, calls = after.run()
    assert done.returncode == 1 and said in done.stderr, done.stderr
    assert calls == [["state", False]] and not after.config.exists() and after.mark.exists()


# --- the check after an apply -------------------------------------------------------------------------

def fixture_repository(root: Path) -> Path:
    """A repository of its own that holds the hook after an apply, so that a hook which starts the suites, or takes
    their lock, does so here and never in the checkout under test."""
    src = root / "src"
    for name in (source_path("dot_claude/modify_settings.json.tmpl"), "tests/apply-suites.py", "tests/post-apply.sh", "tests/small_env.py",
                 "tests/seed-uv-cache.py", "tests/source_dir.py",
                 source_path("private_dot_local/bin/executable_apply-status"),
                 source_path("private_dot_local/bin/executable_repo-read")):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, src / name)
    subprocess.run(["git", "init", "-q", str(src)], check=True, env={"HOME": str(root), "PATH": os.environ["PATH"]})
    return src


class Home:
    def __init__(self, root: Path, live=None, fragment=True):
        self.home = root / "home"
        self.src = fixture_repository(root)
        (self.home / ".claude").mkdir(parents=True)
        self.fragment = self.home / ".dotlocal" / "claude" / "settings-declared"
        if fragment:
            self.fragment.parent.mkdir(parents=True)
            said = json.dumps({"declared": DECLARED, "ensureAllow": ENSURED})
            self.fragment.write_text("cat <<'EOF'\n" + said + "\nEOF\n")
        if live is not None:
            (self.home / ".claude" / "settings.json").write_text(json.dumps(live))

    def hook(self, args="chezmoi apply", command="apply", **extra):
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "CHEZMOI": "1",
               "CHEZMOI_ARGS": args, "DOTFILES_SKIP_POST_APPLY": "1"} | extra
        if command:
            env["CHEZMOI_COMMAND"] = command
        return subprocess.run(["/bin/sh", str(self.src / "tests" / "post-apply.sh")], env=env,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


def settings_lines(done):
    return [line for line in done.stderr.splitlines() if "settings" in line]


@pytest.mark.parametrize("live", [None, {"model": "kept"},
                                  {**COMPLETE, "permissions": {"deny": [], "allow": ["Bash(example *)"]}},
                                  {**COMPLETE, "permissions": {"deny": COMPLETE["permissions"]["deny"]}},
                                  {**COMPLETE, "sandbox": {"enabled": False}}])
def test_settings_that_lack_a_declaration_are_loud_and_not_exit_0(tmp_path, live):
    done = Home(tmp_path, live=live).hook()
    assert done.returncode != 0
    assert "NOT MERGED" in done.stderr and "chezmoi apply ~/.claude/settings.json" in done.stderr
    assert "example/keys" not in done.stderr, "a declared value can be private"


MEND = "Run `chezmoi apply ~/.claude/settings.json`"


def declare(rig, declared):
    rig.fragment.write_text("cat <<'EOF'\n" + json.dumps({"declared": declared}) + "\nEOF\n")


def test_an_apply_of_one_other_file_is_not_exit_0_either(tmp_path):
    done = Home(tmp_path, live={"model": "kept"}).hook(args="chezmoi apply /home/someone/.zshrc")
    assert done.returncode != 0 and "NOT MERGED" in done.stderr


def test_what_the_one_command_mends_is_said_with_nothing_to_repair_first(tmp_path):
    done = Home(tmp_path, live={"model": "kept"}).hook()
    assert "it lacks entries of " in done.stderr and MEND in done.stderr, done.stderr
    assert "first" not in done.stderr, done.stderr


@pytest.mark.parametrize("where", ["the source", "installed"])
def test_the_check_finds_fleet_decl_as_the_merge_does(tmp_path, where):
    """With none on PATH: the one in ~/.local/bin, else the source's own. An answer makes the fragment readable."""
    rig = Home(tmp_path, live={"model": "kept"})
    rig.fragment.write_text("""said=$("${FLEET_DECL_CMD:-fleet-decl}") || exit 1
[ "$said" = "$(cat "$HOME/wanted")" ] || exit 1
printf '{"declared": {"sandbox": {"filesystem": {"denyWrite": ["%s"]}}}}' "$said"
""")
    (rig.home / "wanted").write_text(where)
    tools = {"the source": rig.src / source_path("private_dot_local/bin/executable_fleet-decl")}
    if where == "installed":
        tools["installed"] = rig.home / ".local/bin/fleet-decl"
    for name, tool in tools.items():
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text("#!/bin/sh\necho '%s'\n" % name)
        tool.chmod(0o755)
    path = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if not (Path(p) / "fleet-decl").exists())
    done = rig.hook(PATH=path)
    assert "it lacks entries of " in done.stderr and MEND in done.stderr, done.stderr


def test_a_fragment_that_fails_is_loud_and_says_to_repair_it_first(tmp_path):
    rig = Home(tmp_path, live=COMPLETE)
    rig.fragment.write_text("exit 3\n")
    done = rig.hook()
    assert done.returncode != 0 and "NOT MERGED" in done.stderr
    assert "in a new terminal" in done.stderr and "mend that instead" in done.stderr
    in_order(done.stderr, "Repair the fragment first", "`chezmoi-overlay apply`",
             "`chezmoi apply ~/.claude/settings.json`")


@pytest.mark.parametrize("declared,named", [
    ({"permissions": {"deny": ["Edit(~/x/**)", ""]}}, "permissions.deny"),
    ({"permissions": {"deny": None}}, "permissions.deny"),
    ({"sandbox": None}, "sandbox"),
    ({"sandbox": {"filesystem": {"denyRead": "~/x"}}}, "sandbox.filesystem.denyRead"),
    ({"sandbox": {"network": "example.invalid"}}, "sandbox.network"),
])
def test_a_value_the_merge_refuses_is_named_to_be_corrected_first(tmp_path, declared, named):
    rig = Home(tmp_path, live={"permissions": {"deny": ["Edit(~/.cache/yay)"]}, "sandbox": {"enabled": True,
                               "filesystem": {"denyRead": ["/a"]}, "network": {}}})
    declare(rig, declared)
    done = rig.hook()
    assert done.returncode != 0 and "NOT MERGED" in done.stderr, done.stderr
    assert "The merge refuses the fragment's " + named + ": correct that first" in done.stderr, done.stderr
    assert "Edit(~/x" not in done.stderr, "a declared value can be private"


@pytest.mark.parametrize("key", ["permissions.allow", "sandbox.excludedCommands",
                                 "sandbox.filesystem.allowWrite", "sandbox.network.allowedDomains"])
@pytest.mark.parametrize("value", [None, "~/x"])
def test_no_list_where_the_merge_writes_one_is_named_as_the_thing_to_repair(tmp_path, key, value):
    declared = value
    for part in reversed(key.split(".")):
        declared = {part: declared}
    merged = ["from the base"]
    for part in reversed(key.split(".")):
        merged = {part: merged}
    rig = Home(tmp_path, live=merged)
    declare(rig, declared)
    done = rig.hook()
    assert done.returncode != 0 and "NOT MERGED" in done.stderr, done.stderr
    assert "holds the wrong type at " + key in done.stderr, done.stderr
    in_order(done.stderr, "first, in the private layer", "`chezmoi-overlay apply`",
             "`chezmoi apply ~/.claude/settings.json`")
    assert "~/x" not in done.stderr, "a declared value can be private"


@pytest.mark.parametrize("said", [{"declared": []}, {"declared": ["x"]}, {"declared": "x"},
                                  {"declared": ""}, {"declared": 3}, {"declared": 0}, [], ["x"], "x", 3])
def test_a_fragment_that_is_not_an_object_fails_the_check(tmp_path, said):
    rig = Home(tmp_path, live=COMPLETE)
    rig.fragment.write_text("cat <<'EOF'\n" + json.dumps(said) + "\nEOF\n")
    done = rig.hook()
    assert done.returncode != 0 and "Repair the fragment first" in done.stderr, done.stderr


@pytest.mark.parametrize("said", [{}, {"declared": None}, {"declared": False}, {"declared": {}}])
def test_a_fragment_that_declares_nothing_passes(tmp_path, said):
    rig = Home(tmp_path, live={})
    rig.fragment.write_text("cat <<'EOF'\n" + json.dumps(said) + "\nEOF\n")
    done = rig.hook()
    assert done.returncode == 0 and settings_lines(done) == [], done.stderr


def test_where_the_layers_apply_follows_the_hook_says_what_it_found_and_passes(tmp_path):
    done = Home(tmp_path, live={"model": "kept"}).hook(DOTFILES_LAYER_FOLLOWS="1")
    assert done.returncode == 0, done.stderr
    assert "NOT MERGED" in done.stderr and "checked again" in done.stderr, done.stderr


@pytest.mark.parametrize("args", ["chezmoi apply --dry-run=false", "chezmoi apply -n=false",
                                  "chezmoi apply --dry-run --dry-run=false"])
def test_a_dry_run_that_is_switched_off_is_checked(tmp_path, args):
    done = Home(tmp_path, live={"model": "kept"}).hook(args=args)
    assert done.returncode != 0 and "NOT MERGED" in done.stderr, done.stderr


def test_with_no_jq_the_message_says_to_install_it_first(tmp_path):
    rig = Home(tmp_path, live={"model": "kept"})
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("sh", "bash", "python3", "git", "cat", "dirname", "env"):
        (tools / name).symlink_to(sys.executable if name == "python3" else shutil.which(name))
    done = rig.hook(PATH=str(tools))
    assert done.returncode != 0 and "Install jq first" in done.stderr, done.stderr


def without_python(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("sh", "bash", "cat", "dirname"):
        (tools / name).symlink_to(shutil.which(name))
    return str(tools)


def test_with_no_python3_one_line_says_the_settings_were_not_checked(tmp_path):
    done = Home(tmp_path, live={"model": "kept"}).hook(PATH=without_python(tmp_path))
    assert done.returncode == 0, done.stderr
    [line] = settings_lines(done)
    assert "NOT CHECKED" in line and "python3 is missing" in line
    assert "chezmoi apply ~/.claude/settings.json" in line


@pytest.mark.parametrize("case", ["no layer", "another fragment", "by hand"])
def test_with_no_python3_nothing_is_said_where_nothing_would_be_checked(tmp_path, case):
    rig = Home(tmp_path, fragment=case != "no layer", live={})
    how = {"another fragment": {"CLAUDE_SETTINGS_FRAGMENT": str(rig.fragment)}, "by hand": {"command": ""}}.get(case, {})
    done = rig.hook(PATH=without_python(tmp_path), **how)
    assert done.returncode == 0 and "SKIPPED" in done.stderr, done.stderr
    assert settings_lines(done) == []


def test_the_line_before_a_first_installs_failure_quotes_the_line_that_fails():
    trigger = (ROOT / "overlay-skeleton" / "run_onchange_after_merge-claude-settings.sh.tmpl.example").read_text()
    [failed] = [w for w in trigger.split('"') if w.startswith("merge-claude-settings: re-applying")]
    quoted = failed.split(";")[0]
    script = (ROOT / source_path("run_once_before_deploy-layer-fragment.sh.tmpl")).read_text()
    assert "A later line, '" + quoted + "', is expected." in script
    for page in ("CHANGELOG.md", "docs/reference/private-layer.md"):
        assert quoted in " ".join((ROOT / page).read_text().split()), page


@pytest.mark.parametrize("case", ["no layer", "complete", "another fragment", "dry run", "-n",
                                  "--dry-run=true", "-n=true", "by hand"])
def test_no_new_message(tmp_path, case):
    rig = Home(tmp_path, fragment=case != "no layer", live=COMPLETE if case == "complete" else {})
    how = {"another fragment": {"CLAUDE_SETTINGS_FRAGMENT": str(rig.fragment)},
           "dry run": {"args": "chezmoi apply --dry-run"}, "-n": {"args": "chezmoi apply -nv"},
           "--dry-run=true": {"args": "chezmoi apply --dry-run=true"}, "-n=true": {"args": "chezmoi apply -n=true"},
           "by hand": {"command": ""}}.get(case, {})
    done = rig.hook(**how)
    assert done.returncode == 0, done.stderr
    assert settings_lines(done) == []


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
