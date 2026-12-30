#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests, with the real chezmoi, for a private layer whose Claude settings fragment is broken, repaired
or absent: the documented routes deploy the repair, and the early script leaves an installed machine
alone.

Run: python3 tests/apply-suites.py run suite-layer-repair
 or: uv run --script tests/test-layer-repair.py [-k <pattern>]

WHY REAL CHEZMOI, AND WHY IT IS SAFE HERE. The faults are in what chezmoi does with a hook's exit
status, with a second instance and with scripts, which a stand-in can't show. Each case builds a base
of its own in a scratch HOME from the checkout's real hooks, early script, overlay script and settings
merge, and nothing that reaches a service, a timer or a desktop. The layer is made up, with the
skeleton's merge trigger. The environment is built from nothing, and HOME is the scratch folder.

What is held:

* While the deployed fragment is broken an apply is not exit 0, and names the layer's apply and then
  the settings apply. Once it is repaired, one `chezmoi-safe-apply` deploys and merges it and exits 0,
  and so does the README's route. A base apply that fails for another reason still stops before the
  layer.
* The gate passes a fragment that is as it was after the layer's last apply, and refuses it with a byte
  changed, as a link, through a linked folder, or with no readable record. It does not look at modes.
* A first install merges a fragment that asks fleet-decl for a fact of the fleet record. An installed
  fleet-decl wins over the source's own. Without a record the install is not exit 0.
* An installed machine whose layer has no fragment keeps the overlay's config, byte for byte.
* The early script runs no `run_` script of the layer.
* The script that installs the layer: a new machine gets all of it, and an install that broke after its
  first script goes on. A machine that has its layer gets no apply of it when the script's text changes.
* A fragment with a wrong shape is repaired by the same two routes, and each run before the repair
  names its key.
* The gate and the backup list refuse where `status` or `managed` fails. The gate's one exception is
  the fragment, and only from a plain source file.
* The advice about a refused settings file, run as written, saves a copy that holds the hand-added
  entries which its apply removes. The three places that give it give the same commands.
"""
import json
import os
import pty
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHEZMOI = shutil.which("chezmoi")

# The files of this checkout that the scratch base is made of.
EARLY = source_path("run_once_before_deploy-layer-fragment.sh.tmpl")
SETUP = source_path("run_once_after_setup-overlay.sh.tmpl")
BASE_FILES = (EARLY, SETUP, source_path("dot_claude/modify_settings.json.tmpl"),
              source_path("private_dot_local/bin/executable_chezmoi-overlay"), source_path("private_dot_local/bin/executable_apply-status"),
              source_path("private_dot_local/bin/executable_repo-read"), "setup/chezmoi-safe-apply", "setup/adopt-audit",
              "tests/apply-suites.py", "tests/pre-apply.sh", "tests/post-apply.sh", "tests/small_env.py",
              "tests/seed-uv-cache.py", "tests/source_dir.py", source_path("private_dot_local/bin/executable_fleet-decl"))
TRIGGER = "overlay-skeleton/run_onchange_after_merge-claude-settings.sh.tmpl.example"

FRAGMENT = "dot_dotlocal/claude/executable_settings-declared"
GRANT = "~/.local/state/example"
BROKEN = "#!/bin/sh\nexit 3\n"
SETTINGS_APPLY = "`chezmoi apply ~/.claude/settings.json`"


def saying(declared) -> str:
    return "#!/bin/sh\ncat <<'EOF'\n" + json.dumps({"declared": declared}) + "\nEOF\n"


GOOD = saying({"sandbox": {"filesystem": {"allowWrite": [GRANT]}}})

pytestmark = pytest.mark.skipif(CHEZMOI is None or shutil.which("jq") is None, reason="needs chezmoi and jq")


LIMIT = 120    # seconds for one command; --maxfail (at the end) keeps repeated hangs inside the suite's own limit
ENDING = 10    # seconds for what follows a command that reached it


class Hung(AssertionError):
    """A command that reached its limit, with what it had said."""


def living(group: int) -> str:
    """The processes of a group: state and name only, never an argument or a variable."""
    try:
        done = subprocess.run(["ps", "-A", "-o", "pgid=,pid=,stat=,comm="], capture_output=True, text=True,
                              timeout=ENDING)
    except (OSError, subprocess.TimeoutExpired) as fault:
        return f"(no list: {type(fault).__name__})"
    rows = [line.split(None, 1) for line in done.stdout.splitlines() if line.strip()]
    return "\n".join(rest for found, rest in rows if found == str(group)) or "(none)"


class Machine:
    def __init__(self, tmp: Path, fragment=GOOD, trigger=True, early=True, extra=(), root=""):
        self.tmp = tmp
        self.home = tmp / "home"
        self.base = self.home / ".local" / "share" / "chezmoi"
        self.layer = self.home / ".local" / "share" / "chezmoi-overlay"
        self.settings = self.home / ".claude" / "settings.json"
        self.config = self.home / ".config" / "chezmoi" / "overlay" / "chezmoi.toml"
        self.deployed = self.home / ".dotlocal" / "claude" / "settings-declared"
        tools = tmp / "tools"
        tools.mkdir()
        (tools / "python3").symlink_to(sys.executable)
        # chezmoi writes each script it runs to TMPDIR, and /tmp is read-only in a sandbox.
        scripts = tmp / "tmp"
        scripts.mkdir()
        self.env = {"HOME": str(self.home), "TMPDIR": str(scripts), "PAGER": "cat", "DOTFILES_SKIP_POST_APPLY": "1",
                    "DOTFILES_SKIP_PRE_APPLY": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
                    "PATH": os.pathsep.join([str(self.home / ".local" / "bin"), str(tools),
                                             str(Path(CHEZMOI).parent), "/usr/bin", "/bin"])}
        for name in BASE_FILES:
            if early or name != EARLY:
                self.write(self.base / name, (ROOT / name).read_text())
                (self.base / name).chmod((ROOT / name).stat().st_mode & 0o777)
        for part in (source_path(".chezmoidata"), source_path(".chezmoitemplates")):
            shutil.copytree(ROOT / part, self.base / part)
        for data in ROOT.glob(source_path(".chezmoidata.*")):
            shutil.copy(data, self.base / source_path())
        shutil.copy(ROOT / ".chezmoiroot", self.base)
        self.write(self.base / source_path(".chezmoiignore"), "")
        subprocess.run(["git", "init", "-q", str(self.base)], check=True, env=self.env)

        origin = tmp / "layer-origin"
        top = origin / root    # what chezmoi reads as the layer's source
        if root:
            self.write(origin / ".chezmoiroot", root + "\n")
        self.write(top / ".chezmoi.toml.tmpl", '[data]\n    note = "from the template"\n')
        self.write(top / "dot_dotlocal" / "zshenv", "# a made-up layer\n")
        if fragment:
            self.write(top / FRAGMENT, fragment)
        if trigger and fragment:
            self.write(top / "run_onchange_after_merge-claude-settings.sh.tmpl", (ROOT / TRIGGER).read_text())
        for name, text in extra:
            self.write(top / name, text)
        for command in (["init", "-q"], ["add", "-A"], ["-c", "commit.gpgsign=false", "commit", "-qm", "layer"]):
            subprocess.run(["git", *command], cwd=origin, check=True, env=self.env)

        post = self.base / "tests" / "post-apply.sh"
        self.write(self.home / ".config" / "chezmoi" / "chezmoi.toml",
                   f'[data]\n    overlayRepo = "{origin}"\n[hooks.apply.post]\n    command = "sh"\n'
                   f'    args = ["{post}"]\n')

    def write(self, path: Path, text: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run(self, *argv, stdin=subprocess.DEVNULL, limit=LIMIT, heard=lambda: "", **env):
        """Run a command in a group of its own. Past its limit the whole group is killed, and every wait
        after that has a limit too, so a process that can't be killed stops one test and not the suite.
        Its output goes to files: a pipe stays open while any child of the command holds it."""
        out, err = self.tmp / "stdout", self.tmp / "stderr"
        with open(out, "w") as stdout, open(err, "w") as stderr:
            process = subprocess.Popen(argv, env=self.env | env, cwd=self.home, stdin=stdin, stdout=stdout,
                                       stderr=stderr, start_new_session=True)
        try:
            process.wait(limit)
        except subprocess.TimeoutExpired:
            before = living(process.pid)
            try:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(ENDING)
            except (OSError, subprocess.TimeoutExpired):
                pass    # the second list shows what is left
            raise Hung("\n".join([
                f"{Path(argv[0]).name} reached its limit of {limit} s.", "-- its processes then:", before,
                "-- its processes after the kill:", living(process.pid), "-- stdout:", out.read_text(errors="replace"),
                "-- stderr:", err.read_text(errors="replace"), "-- the terminal:", heard()])) from None
        return subprocess.CompletedProcess(argv, process.returncode, out.read_text(), err.read_text())

    def apply(self, *args, **env):
        return self.run(CHEZMOI, "apply", *args, **env)

    def safe_apply(self):
        """The guarded apply, answered at a terminal. A thread reads the terminal's other end all the time:
        on macOS a process can wait, past any signal, for output on a terminal to be read, and the echo
        of the answer is such output."""
        person, terminal = pty.openpty()
        said = bytearray()

        def listen():
            try:
                while chunk := os.read(person, 4096):
                    said.extend(chunk)
            except OSError:
                pass    # Linux's way to say that the terminal is closed

        listener = threading.Thread(target=listen, daemon=True)
        listener.start()
        try:
            os.write(person, b"y\n")
            return self.run("sh", str(self.base / "setup" / "chezmoi-safe-apply"), stdin=terminal,
                            heard=lambda: said.decode(errors="replace"))
        finally:
            os.close(terminal)
            listener.join(ENDING)
            if not listener.is_alive():    # else a process still holds the terminal, and a close could wait
                os.close(person)

    def granted(self) -> bool:
        live = json.loads(self.settings.read_text())
        return GRANT in live.get("sandbox", {}).get("filesystem", {}).get("allowWrite", [])


def in_order(text, *parts):
    at = [text.find(part) for part in parts]
    assert -1 not in at and at == sorted(at), (parts, text)


def broken_install(tmp_path, **how) -> Machine:
    machine = Machine(tmp_path, fragment=BROKEN, **how)
    done = machine.apply()
    assert done.returncode != 0 and "NOT MERGED" in done.stderr, done.stderr
    assert machine.deployed.read_text() == BROKEN
    return machine


def test_a_first_install_with_a_good_fragment_merges_it_and_the_next_apply_is_quiet(tmp_path):
    machine = Machine(tmp_path)
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert machine.granted()
    again = machine.apply()
    assert again.returncode == 0 and "NOT MERGED" not in again.stderr, again.stderr


# A fragment that takes its denies from the fleet record, and prints nothing where fleet-decl can't answer.
ASKS = """#!/bin/sh
live=$("${FLEET_DECL_CMD:-fleet-decl}" --live-data-paths); case $? in 0|1) ;; *) exit 1 ;; esac
printf '{"declared": {"sandbox": {"filesystem": {"denyWrite": ["%s"]}}}}' "$live"
"""
RECORD = "projects:\n  vault:\n    scope: internal/vault\n    leakPolicy: private\n    liveDataPaths: [\"/%s/data\"]\n"
SHIPPED = ("Devel/mani.yaml", RECORD % "shipped")
needs_yq = pytest.mark.skipif(shutil.which("yq", path="/usr/bin:/bin:/opt/homebrew/bin") is None,
                              reason="needs yq, which fleet-decl reads the record with")


def denied(machine) -> list:
    return json.loads(machine.settings.read_text()).get("sandbox", {}).get("filesystem", {}).get("denyWrite", [])


def with_yq(machine) -> Machine:
    (machine.tmp / "tools" / "yq").symlink_to(shutil.which("yq", path="/usr/bin:/bin:/opt/homebrew/bin"))
    return machine


@needs_yq
@pytest.mark.parametrize("there", ["neither", "the tool", "the record"])
def test_a_first_install_merges_a_fragment_that_asks_the_fleet_record(tmp_path, there):
    """The merge runs before ~/.local/bin and the record are written: 127 and 2 from fleet-decl."""
    machine = with_yq(Machine(tmp_path, fragment=ASKS, extra=(SHIPPED,)))
    if there == "the tool":
        tool = machine.home / ".local/bin/fleet-decl"
        machine.write(tool, (ROOT / source_path("private_dot_local/bin/executable_fleet-decl")).read_text())
        tool.chmod(0o755)
    if there == "the record":
        machine.write(machine.home / "Devel/mani.yaml", RECORD % "shipped")
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert "/shipped/data" in denied(machine)


def test_a_source_path_with_a_quote_and_a_blank_does_not_break_the_merge(tmp_path):
    """The merge script holds the source's path, for the source's own fleet-decl."""
    machine = Machine(tmp_path, fragment=ASKS)
    source = tmp_path / "o'neil $HOME `id`"
    shutil.copytree(machine.base, source)
    tool = source / source_path("private_dot_local/bin/executable_fleet-decl")
    tool.write_text("#!/bin/sh\necho /shipped/data\n")
    rendered = machine.run(CHEZMOI, "--source", str(source), "execute-template", "--file",
                           str(source / source_path("dot_claude/modify_settings.json.tmpl")))
    assert rendered.returncode == 0, rendered.stderr
    machine.write(machine.tmp / "merge", rendered.stdout)
    machine.write(machine.deployed, ASKS)
    done = machine.run("bash", str(machine.tmp / "merge"))
    assert done.returncode == 0 and "fragment" not in done.stderr, done.stderr
    assert "/shipped/data" in json.loads(done.stdout)["sandbox"]["filesystem"]["denyWrite"]


@pytest.mark.parametrize("on_path", [True, False])
def test_an_installed_fleet_decl_wins_over_the_sources_own(tmp_path, on_path):
    machine = Machine(tmp_path, fragment=ASKS, extra=(SHIPPED,))
    # The base of this rig would replace it with its own: here it is one of the machine's alone.
    machine.write(machine.base / source_path(".chezmoiignore"), ".local/bin/fleet-decl\n")
    tool = machine.home / ".local/bin/fleet-decl"
    machine.write(tool, "#!/bin/sh\necho /installed/data\n")
    tool.chmod(0o755)
    path = machine.env["PATH"] if on_path else machine.env["PATH"].split(os.pathsep, 1)[1]
    done = machine.apply(PATH=path)
    assert done.returncode == 0, done.stderr
    assert "/installed/data" in denied(machine) and "/shipped/data" not in denied(machine)


def test_a_fragment_that_still_gets_no_answer_fails_the_first_install_and_names_the_command(tmp_path):
    done = Machine(tmp_path, fragment=ASKS).apply()    # the layer ships no record
    assert done.returncode != 0
    assert "NOT MERGED" in done.stderr and SETTINGS_APPLY in done.stderr, done.stderr


def test_a_broken_fragment_names_each_command_of_the_repair_in_order(tmp_path):
    machine = broken_install(tmp_path)
    done = machine.apply()
    assert done.returncode != 0
    in_order(done.stderr, "Repair the fragment first", "`chezmoi-overlay apply`", SETTINGS_APPLY)


def test_chezmoi_hands_its_hook_the_variable_that_says_the_layer_follows(tmp_path):
    machine = broken_install(tmp_path)
    done = machine.apply(DOTFILES_LAYER_FOLLOWS="1")
    assert done.returncode == 0, done.stderr
    assert "NOT MERGED" in done.stderr and "checked again" in done.stderr, done.stderr


@pytest.mark.parametrize("trigger", [True, False])
def test_one_safe_apply_deploys_and_merges_the_repair(tmp_path, trigger):
    machine = broken_install(tmp_path, trigger=trigger)
    machine.write(machine.layer / FRAGMENT, GOOD)
    done = machine.safe_apply()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "adopt-audit: clean" in done.stdout
    assert machine.deployed.read_text() == GOOD
    assert machine.granted()
    assert "chezmoi-safe-apply: done." in done.stdout


def test_a_command_past_its_limit_is_ended_with_its_children_and_says_what_it_had_said(tmp_path):
    machine = Machine(tmp_path)
    with pytest.raises(Hung) as hung:
        machine.run("sh", "-c", "echo $$; echo to-stderr >&2; sleep 300 & sleep 300", limit=2,
                    heard=lambda: "from-the-terminal", UNSAID="value-of-a-variable")
    said = str(hung.value)
    in_order(said, "limit of 2 s", "processes then:", "sleep", "after the kill:", "stdout:", "to-stderr",
             "from-the-terminal")
    assert "value-of-a-variable" not in said, said
    group = said.split("-- stdout:\n")[1].split()[0]
    assert living(int(group)) == "(none)"


def test_a_safe_apply_that_leaves_the_settings_short_is_not_exit_0(tmp_path):
    machine = broken_install(tmp_path)
    done = machine.safe_apply()
    assert done.returncode != 0, done.stdout + done.stderr
    in_order(done.stderr, "Repair the fragment first", "`chezmoi-overlay apply`", SETTINGS_APPLY)
    assert "chezmoi-safe-apply: done." not in done.stdout


def test_a_base_apply_that_fails_for_another_reason_stops_before_the_layer(tmp_path):
    machine = broken_install(tmp_path)
    machine.write(machine.layer / FRAGMENT, GOOD)
    machine.write(machine.base / source_path("run_before_fail.sh"), "#!/bin/sh\nexit 1\n")
    done = machine.safe_apply()
    assert done.returncode != 0, done.stdout + done.stderr
    assert machine.deployed.read_text() == BROKEN


# --- the gate before a guarded apply ----------------------------------------------------------------

FLAGGED = "UNCAPTURED  .dotlocal/claude/settings-declared"


def repaired_after_a_broken_install(tmp_path) -> Machine:
    """The layer's source is repaired and the deployed fragment is the broken one that chezmoi wrote."""
    machine = broken_install(tmp_path)
    machine.write(machine.layer / FRAGMENT, GOOD)
    return machine


def audit(machine, **env):
    return machine.run("sh", str(machine.base / "setup" / "adopt-audit"), **env)


def refused(done):
    assert done.returncode != 0 and FLAGGED in done.stdout, done.stdout + done.stderr


def record(machine, verb):
    done = machine.run(str(machine.home / ".local" / "bin" / "chezmoi-overlay"), "state", verb,
                       "--bucket=entryState", f"--key={machine.deployed}")
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_the_gate_passes_a_fragment_as_the_layer_last_wrote_it(tmp_path):
    machine = repaired_after_a_broken_install(tmp_path)
    assert "contentsSHA256" in record(machine, "get")
    done = audit(machine)
    assert done.returncode == 0, done.stdout + done.stderr


def test_with_no_record_the_gate_refuses(tmp_path):
    machine = repaired_after_a_broken_install(tmp_path)
    record(machine, "delete")
    refused(audit(machine))


def test_with_a_record_that_cannot_be_read_the_gate_refuses(tmp_path):
    """The read fails after printing the right record: the failure counts, not what was printed."""
    machine = repaired_after_a_broken_install(tmp_path)
    failing = tmp_path / "failing" / "chezmoi"
    machine.write(failing, f'#!/bin/sh\nfor a; do [ "$a" != state ] || {{ "{CHEZMOI}" "$@"; exit 1; }}; done\n'
                           f'exec "{CHEZMOI}" "$@"\n')
    failing.chmod(0o755)
    refused(audit(machine, PATH=f"{failing.parent}{os.pathsep}{machine.env['PATH']}"))


def test_one_changed_byte_stops_the_gate_and_the_safe_apply(tmp_path):
    machine = repaired_after_a_broken_install(tmp_path)
    edited = BROKEN.replace("exit 3", "exit 4")
    machine.deployed.write_text(edited)
    refused(audit(machine))
    done = machine.safe_apply()
    assert done.returncode != 0 and FLAGGED in done.stdout, done.stdout + done.stderr
    assert machine.deployed.read_text() == edited


def test_a_link_in_place_of_the_fragment_is_refused(tmp_path):
    machine = repaired_after_a_broken_install(tmp_path)
    copy = tmp_path / "elsewhere"
    copy.write_bytes(machine.deployed.read_bytes())
    machine.deployed.unlink()
    machine.deployed.symlink_to(copy)
    refused(audit(machine))


@pytest.mark.parametrize("folder", [".dotlocal", ".dotlocal/claude"])
def test_a_fragment_reached_through_a_linked_folder_is_refused(tmp_path, folder):
    machine = repaired_after_a_broken_install(tmp_path)
    moved = tmp_path / "moved"
    (machine.home / folder).rename(moved)
    (machine.home / folder).symlink_to(moved)
    refused(audit(machine))


def test_the_gate_still_refuses_an_earlier_version_of_a_file_outside_dotlocal(tmp_path):
    machine = Machine(tmp_path, extra=[("dot_layerfile", "first\n")])
    assert machine.apply().returncode == 0
    machine.write(machine.layer / "dot_layerfile", "second\n")
    done = audit(machine)
    assert done.returncode != 0 and "UNCAPTURED  .layerfile" in done.stdout, done.stdout + done.stderr


def test_the_gate_does_not_look_at_modes(tmp_path):
    machine = repaired_after_a_broken_install(tmp_path)
    machine.deployed.chmod(0o600)
    done = audit(machine)
    assert done.returncode == 0, done.stdout + done.stderr


def commands_under(page: str, heading: str) -> str:
    block = re.search(re.escape(heading) + r"\n+```sh\n(.*?)```", (ROOT / page).read_text(), re.S).group(1)
    # The pulls need a remote, which the scratch machine has none of.
    return "\n".join(line for line in block.splitlines() if " git -- " not in line)


def test_the_readmes_route_deploys_the_repair_and_ends_at_exit_0(tmp_path):
    machine = broken_install(tmp_path)
    machine.write(machine.layer / FRAGMENT, GOOD)
    done = machine.run("sh", "-c", commands_under("README.md", "## Keeping a machine current"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert machine.granted()


def test_the_readmes_route_ends_in_a_check_that_can_fail(tmp_path):
    machine = broken_install(tmp_path)
    done = machine.run("sh", "-c", commands_under("README.md", "## Keeping a machine current"))
    assert done.returncode != 0 and "NOT MERGED" in done.stderr, done.stderr


@pytest.mark.parametrize("page,route", [
    ("README.md", r"## Keeping a machine current"),
    ("docs/reference/private-layer.md", r"On a base that is already applied"),
    ("docs/reference/private-layer.md", r"After a `MISSING` or `PLACEHOLDER` line"),
    ("docs/reference/starting-an-organization.md", r"Fix each `MISSING` and `PLACEHOLDER` line"),
    ("overlay-skeleton/README.md", r"Name the remote in `overlayRepo` and apply"),
    (source_path("dot_claude/skills/dotfiles-update/SKILL.md"), r"# 6\. Apply"),
    (source_path("dot_claude/skills/dotfiles-update/SKILL.md"), r"chezmoi diff        # read it"),
    ("docs/reference/architecture.md", r"pull --> apply\["),
])
def test_each_page_that_goes_from_base_to_layer_ends_with_the_settings_apply(page, route):
    text = (ROOT / page).read_text()
    after = text[re.search(route, text).end():][:700]
    in_order(after, "chezmoi-overlay apply", "chezmoi apply ~/.claude/settings.json")
    assert not re.search(r"chezmoi apply *&& *chezmoi-overlay", text)


# --- an installed machine -------------------------------------------------------------------------

HAND = '\n[diff]\n    exclude = ["scripts"]\n'


def installed_without_the_early_script(tmp_path) -> Machine:
    """A machine whose base predates the early script, with a key added by hand to the overlay's config."""
    machine = Machine(tmp_path, fragment=None, early=False)
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    machine.config.write_text(machine.config.read_text() + HAND)
    machine.write(machine.base / EARLY, (ROOT / EARLY).read_text())
    return machine


def test_an_installed_machine_whose_layer_has_no_fragment_is_left_alone(tmp_path):
    machine = installed_without_the_early_script(tmp_path)
    before = machine.config.read_bytes()
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert machine.config.read_bytes() == before
    assert "overlay:" not in done.stdout + done.stderr, done.stdout + done.stderr


def test_a_fragment_not_deployed_yet_arrives_and_the_config_keeps_its_hand_added_keys(tmp_path):
    machine = installed_without_the_early_script(tmp_path)
    machine.write(machine.layer / FRAGMENT, GOOD)
    before = machine.config.read_bytes()
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert machine.config.read_bytes() == before
    assert machine.deployed.read_text() == GOOD
    assert machine.granted()


def test_the_early_step_runs_no_script_of_the_layer(tmp_path):
    mark = '#!/bin/sh\necho ran >> "$HOME/marks"\n'
    machine = Machine(tmp_path, extra=[("dot_dotlocal/run_mark.sh", mark)])
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert "deployed ~/.dotlocal first" in done.stdout, done.stdout
    assert (machine.home / "marks").read_text().splitlines() == ["ran"], "once, in the layer's full apply"


# --- the script that installs the layer -----------------------------------------------------------

# Says, at each run, whether the mark of an unfinished install is there.
SCRIPT = """#!/bin/sh
if [ -e "$HOME/.config/chezmoi/overlay/setup-unfinished" ]; then echo marked; else echo bare; fi >> "$HOME/marks"
"""
LAYER_FILE = ("dot_layerfile", "first\n")


def marks(machine) -> list:
    path = machine.home / "marks"
    return path.read_text().split() if path.exists() else []


def unfinished(machine) -> bool:
    return (machine.config.parent / "setup-unfinished").exists()


def new_text(machine):
    """The installing script's text changes, as an update of the base can do. chezmoi then runs it again."""
    with open(machine.base / SETUP, "a") as script:
        script.write("\n# a later version\n")


def recorded(machine) -> dict:
    done = machine.run(str(machine.home / ".local/bin/chezmoi-overlay"), "state", "dump")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("root", ["", "home"])
@pytest.mark.parametrize("fragment", [GOOD, None], ids=["fragment", "none"])
def test_a_new_machine_gets_the_whole_layer_in_both_forms(tmp_path, fragment, root):
    machine = Machine(tmp_path, fragment=fragment, root=root, extra=[LAYER_FILE, SHIPPED, ("run_mark.sh", SCRIPT)])
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert (machine.home / ".layerfile").read_text() == "first\n" and (machine.home / "Devel/mani.yaml").exists()
    assert "from the template" in machine.config.read_text()
    assert marks(machine) == ["marked"] and not unfinished(machine)


def test_an_install_that_breaks_after_its_first_script_goes_on_at_the_next_apply(tmp_path):
    stops = '#!/bin/sh\n[ -e "$HOME/mended" ]\n'
    machine = Machine(tmp_path, extra=[LAYER_FILE, ("run_before_1-mark.sh", SCRIPT), ("run_before_2-stops.sh", stops)])
    done = machine.apply()
    assert done.returncode != 0 and not (machine.home / ".layerfile").exists(), done.stderr
    assert "script" in [entry["type"] for entry in recorded(machine)["entryState"].values()]
    assert marks(machine) == ["marked"] and unfinished(machine)
    machine.config.write_text(machine.config.read_text() + HAND)
    before = machine.config.read_bytes()
    machine.write(machine.home / "mended", "")
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert (machine.home / ".layerfile").read_text() == "first\n" and machine.granted()
    assert machine.config.read_bytes() == before
    assert marks(machine) == ["marked", "marked"] and not unfinished(machine)


@pytest.mark.parametrize("scripts", [True, False], ids=["scripts", "files alone"])
def test_a_machine_that_has_its_layer_gets_no_apply_of_it_when_the_text_changes(tmp_path, scripts):
    machine = Machine(tmp_path, trigger=scripts, extra=[LAYER_FILE] + ([("run_mark.sh", SCRIPT)] if scripts else []))
    assert machine.apply().returncode == 0
    held = recorded(machine)
    assert bool(held["scriptState"]) or "script" in [e["type"] for e in held["entryState"].values()] or not scripts
    assert scripts or not held["scriptState"] and "script" not in [e["type"] for e in held["entryState"].values()]
    machine.config.write_text(machine.config.read_text() + HAND)
    before, ran = machine.config.read_bytes(), marks(machine)
    machine.write(machine.layer / "dot_layerfile", "second\n")
    new_text(machine)
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    assert "installed before" in done.stdout and "`chezmoi-overlay apply`" in done.stdout, done.stdout
    assert (machine.home / ".layerfile").read_text() == "first\n"
    assert (machine.config.read_bytes(), marks(machine)) == (before, ran) and not unfinished(machine)
    assert "installed before" not in machine.apply().stdout, "once for each text"


def test_a_record_that_cannot_be_read_stops_the_apply_and_changes_nothing(tmp_path):
    machine = Machine(tmp_path, extra=[LAYER_FILE])
    assert machine.apply().returncode == 0
    machine.config.write_text(machine.config.read_text() + HAND)
    before = machine.config.read_bytes()
    machine.write(machine.config.parent / "chezmoistate.boltdb", "not a record\n")
    new_text(machine)
    done = machine.apply()
    assert done.returncode != 0 and "can't read" in done.stderr, done.stderr
    assert machine.config.read_bytes() == before and not unfinished(machine)


# --- a fragment that runs, with a shape that the merge cannot use ----------------------------------

def shaped(**said) -> str:
    return "#!/bin/sh\ncat <<'EOF'\n" + json.dumps(said) + "\nEOF\n"


SHAPED = [pytest.param(shaped(declared=json.loads(GOOD.split("\n")[2])["declared"], ensureAllow="Bash(ls)"),
                       "ensureAllow", id="ensureAllow"),
          pytest.param(shaped(declared={"hooks": "x"}), "hooks", id="hooks"),
          pytest.param(shaped(declared={"hooks": {"Stop": {"hooks": []}}}), "hooks.Stop", id="event")]


def names_it(done, named):
    assert done.returncode != 0, done.stdout + done.stderr
    assert "NOT MERGED" in done.stderr and "wrong type at " + named in done.stderr, done.stderr
    assert "jq: error" not in done.stderr, done.stderr


@pytest.mark.parametrize("fragment,named", SHAPED)
def test_a_wrong_shape_is_repaired_by_one_safe_apply(tmp_path, fragment, named):
    machine = Machine(tmp_path, fragment=fragment)
    names_it(machine.apply(), named)
    names_it(machine.safe_apply(), named)
    machine.write(machine.layer / FRAGMENT, GOOD)
    done = machine.safe_apply()
    assert done.returncode == 0, done.stdout + done.stderr
    assert machine.deployed.read_text() == GOOD and machine.granted()


@pytest.mark.parametrize("fragment,named", SHAPED)
def test_a_wrong_shape_is_repaired_by_the_readmes_route_on_a_first_install(tmp_path, fragment, named):
    machine = Machine(tmp_path, fragment=fragment)
    names_it(machine.apply(), named)
    route = commands_under("README.md", "## Keeping a machine current")
    names_it(machine.run("sh", "-c", route), named)
    machine.write(machine.layer / FRAGMENT, GOOD)
    done = machine.run("sh", "-c", route)
    assert done.returncode == 0, done.stdout + done.stderr
    assert machine.granted()


# --- the gate when it cannot look ------------------------------------------------------------------

def test_with_a_wrong_shape_deployed_the_gate_flags_an_uncaptured_file(tmp_path):
    machine = Machine(tmp_path, fragment=shaped(declared={"hooks": "x"}))
    machine.apply()
    assert machine.deployed.exists()
    machine.write(machine.base / source_path("dot_aaa"), "from the base\n")
    machine.write(machine.home / ".aaa", "by hand\n")
    done = machine.safe_apply()
    assert done.returncode != 0 and "UNCAPTURED  .aaa" in done.stdout, done.stdout + done.stderr
    assert (machine.home / ".aaa").read_text() == "by hand\n"


FAILS = '{{ fail "a template that fails" }}\n'


def installed(tmp_path) -> Machine:
    machine = Machine(tmp_path, extra=[("dot_aaa", "from the layer\n")])
    done = machine.apply()
    assert done.returncode == 0, done.stderr
    machine.write(machine.home / ".aaa", "by hand\n")
    return machine


@pytest.mark.parametrize("where,file,said", [
    ("base", source_path("dot_broken.tmpl"), "`chezmoi status` failed"),
    ("layer", "dot_broken.tmpl", "`chezmoi-overlay status` failed"),
    ("layer", ".chezmoiignore", "`chezmoi-overlay managed` failed"),
])
def test_the_gate_refuses_when_it_cannot_look(tmp_path, where, file, said):
    machine = installed(tmp_path)
    machine.write(getattr(machine, where) / file, FAILS)
    done = audit(machine)
    assert done.returncode != 0 and said in done.stderr, done.stdout + done.stderr
    assert "clean" not in done.stdout


@pytest.mark.parametrize("where,file,said", [
    ("base", source_path("dot_broken.tmpl"), "`chezmoi status` failed"),
    ("layer", "dot_broken.tmpl", "`chezmoi-overlay status` failed"),
    ("layer", ".chezmoiignore", "`chezmoi-overlay managed` failed"),
])
def test_the_safe_apply_refuses_when_its_backup_list_cannot_be_made(tmp_path, where, file, said):
    machine = installed(tmp_path)
    machine.write(getattr(machine, where) / file, FAILS)
    machine.write(machine.base / "setup" / "adopt-audit", "exit 0\n")
    done = machine.safe_apply()
    assert done.returncode != 0 and said in done.stderr, done.stdout + done.stderr
    assert "Apply the above" not in done.stdout
    assert (machine.home / ".aaa").read_text() == "by hand\n"


# --- the one file that the gate's exception covers -------------------------------------------------

def test_an_earlier_version_of_another_file_under_dotlocal_is_refused(tmp_path):
    machine = Machine(tmp_path)
    assert machine.apply().returncode == 0
    machine.write(machine.layer / "dot_dotlocal" / "zshenv", "# a newer one\n")
    done = audit(machine)
    assert done.returncode != 0 and "UNCAPTURED  .dotlocal/zshenv" in done.stdout, done.stdout + done.stderr


def hand_edited(tmp_path, prefix, source) -> tuple:
    """A fragment with that source attribute, edited by hand, and an apply that records what it holds."""
    name = f"dot_dotlocal/claude/{prefix}executable_settings-declared"
    machine = Machine(tmp_path, fragment=None, extra=[(name, source)])
    assert machine.apply().returncode == 0
    machine.deployed.write_text(GOOD + "# by hand\n")
    done = machine.run(str(machine.home / ".local" / "bin" / "chezmoi-overlay"), "apply", "--force")
    assert done.returncode == 0, done.stderr
    assert machine.deployed.read_text().endswith("# by hand\n")
    return machine, name


def test_a_hand_edit_under_a_modify_file_is_refused(tmp_path):
    machine, name = hand_edited(tmp_path, "modify_", "#!/bin/sh\ncat\n")
    # A source that would now write something else.
    machine.write(machine.layer / name, "#!/bin/sh\necho other\n")
    refused(audit(machine))


def test_a_hand_edit_under_a_create_file_is_not_overwritten(tmp_path):
    """chezmoi's `cat` of a create_ file is what the file holds, so no apply takes a byte of it."""
    machine, name = hand_edited(tmp_path, "create_", GOOD)
    machine.write(machine.layer / name, BROKEN)
    done = machine.safe_apply()
    assert machine.deployed.read_text().endswith("# by hand\n"), done.stdout + done.stderr


# --- a refused settings file on a machine in use ---------------------------------------------------

REFUSED_SETTINGS = ("chezmoi apply ~/.claude/settings.json", "exit 1", "chezmoi-safe-apply")


def test_the_gate_says_what_to_do_about_a_refused_settings_file(tmp_path):
    machine = installed(tmp_path)
    machine.write(machine.settings, '{"model": "picked in a session"}\n')
    done = audit(machine)
    assert "UNCAPTURED  .claude/settings.json" in done.stdout, done.stdout + done.stderr
    in_order(done.stderr[done.stderr.index("adopt-audit: for ~/.claude/settings.json"):], *REFUSED_SETTINGS)


@pytest.mark.parametrize("page", ["docs/reference/private-layer.md", "setup/README.md"])
def test_each_page_about_the_gate_says_it_too(page):
    text = (ROOT / page).read_text()
    in_order(text[text.index("On a machine in use"):], *REFUSED_SETTINGS)


# The three places that give the advice, and where the advice starts and ends in each.
ADVICE = {
    "setup/adopt-audit": ("adopt-audit: for ~/.claude/settings.json", "adopt-audit: an apply would DESTROY"),
    "docs/reference/private-layer.md": ("**On a machine in use**", "### The second instance"),
    "setup/README.md": ("**On a machine in use**", "## Notes for a Claude"),
}


def advised(text: str, place: str) -> list:
    """The commands of the advice, in order: a fenced block's lines, a line indented by seven or more, and a
    backticked span, each where it starts as a command does."""
    start, end = ADVICE[place]
    part = text[text.index(start):text.index(end, text.index(start))]
    found = []
    for block, span, line in re.findall(r"```sh\n(.*?)```|`([^`\n]+)`|^ {7,}([^\n]+)$", part, re.S | re.M):
        found += [one.strip() for one in (block or span or line).splitlines()]
    return [one for one in found if re.match(r"(chezmoi|copy=|cp|mktemp) ?", one)]


def said_by_the_gate(tmp_path) -> str:
    machine = installed(tmp_path)
    machine.write(machine.settings, '{"model": "picked in a session"}\n')
    return audit(machine).stderr


def advice_in(tmp_path, place) -> list:
    text = said_by_the_gate(tmp_path) if place == "setup/adopt-audit" else (ROOT / place).read_text()
    return advised(text, place)


def test_the_three_places_give_the_same_commands(tmp_path):
    given = {place: advice_in(tmp_path / str(n), place) for n, place in enumerate(ADVICE)
             if (tmp_path / str(n)).mkdir() is None}
    first = given["setup/adopt-audit"]
    assert first and all(commands == first for commands in given.values()), given


HAND_HOOK = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/opt/example/guard"}]}
HAND_GRANT = "~/.local/state/by-hand"
HAND_DENY = "Read(~/by-hand/**)"


def entries(path: Path) -> list:
    """Which of the three hand-added entries the settings file holds."""
    live = json.loads(path.read_text())
    return [name for name, held in (
        ("hook", HAND_HOOK in live.get("hooks", {}).get("PreToolUse", [])),
        ("grant", HAND_GRANT in live.get("sandbox", {}).get("filesystem", {}).get("allowWrite", [])),
        ("deny", HAND_DENY in live.get("permissions", {}).get("deny", [])),
    ) if held]


@pytest.mark.parametrize("place", ADVICE)
def test_the_advice_as_written_saves_what_the_apply_removes(tmp_path, place):
    declared = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "/opt/example/layer"}]}]},
                "sandbox": {"filesystem": {"allowWrite": [GRANT]}},
                "permissions": {"deny": ["Read(~/declared/**)"]}}
    machine = Machine(tmp_path, fragment=saying(declared))
    assert machine.apply().returncode == 0
    live = json.loads(machine.settings.read_text())
    live["hooks"]["PreToolUse"].append(HAND_HOOK)
    live["sandbox"]["filesystem"]["allowWrite"].append(HAND_GRANT)
    live["permissions"]["deny"].append(HAND_DENY)
    machine.settings.write_text(json.dumps(live))
    machine.settings.chmod(0o640)

    refusal = audit(machine)
    assert "UNCAPTURED  .claude/settings.json" in refusal.stdout, refusal.stdout + refusal.stderr
    text = refusal.stderr if place == "setup/adopt-audit" else (ROOT / place).read_text()
    commands = advised(text, place)

    def follow():
        done = machine.run("sh", "-e", "-c", "\n".join(commands))
        assert done.returncode == 0, (commands, done.stdout, done.stderr)

    def copies():
        return {path: path.read_bytes() for path in machine.settings.parent.glob("settings.json?*")}

    before = machine.settings.read_bytes()
    follow()
    assert entries(machine.settings) == [], "the apply removes all three, or this shows nothing"
    saved = copies()
    assert [entries(path) for path in saved] == [["hook", "grant", "deny"]], (commands, list(saved))
    [copy] = saved
    assert copy.read_bytes() == before and copy.stat().st_mode & 0o777 == 0o640
    follow()
    again = copies()
    assert len(again) == 2 and again[copy] == before, "a second run keeps the first copy"


def test_the_page_says_that_the_layers_apply_hooks_run_early():
    text = " ".join((ROOT / "docs/reference/private-layer.md").read_text().split())
    assert "apply hooks run in that early step, before the base's tools exist" in text


# --- the messages and the preview -----------------------------------------------------------------

@pytest.mark.parametrize("flag,preview", [("--dry-run=true", True), ("--dry-run=false", False)])
def test_a_dry_run_with_a_value(tmp_path, flag, preview):
    machine = broken_install(tmp_path)
    done = machine.apply(flag)
    assert (done.returncode == 0) is preview, done.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "--maxfail=3", "-p", "no:cacheprovider", *sys.argv[1:]]))
