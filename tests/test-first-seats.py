#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The first seats a private layer can copy (overlay-skeleton/): as scaffolded they declare no seat,
and once filled in, the fleet record passes `fleet-decl --check` and `fleet-canonicals` composes a
launch for each of the four. The page that walks a reader through it is
docs/reference/starting-an-organization.md.

Run: python3 tests/apply-suites.py run suite-first-seats
 or: uv run --script tests/test-first-seats.py [-k <pattern>]

Each case scaffolds its own layer with setup/scaffold-overlay, puts its files where an apply would
(no chezmoi runs: the record holds no template expression, which a case asserts), and runs the tools
of this source tree as processes. The environment is built here from nothing but PATH: HOME, every
state and configuration variable, the session listing and the `claude` launcher are fixtures under
the case's own directory, so no real session, record or state is read or written.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / source_path("private_dot_local") / "bin"
SKELETON = ROOT / "overlay-skeleton"
PAGE = ROOT / "docs" / "reference" / "starting-an-organization.md"
DOCTOR = ROOT / "setup" / "overlay-doctor"
CHEZMOI = shutil.which("chezmoi")       # the real one: a World puts a stand-in that fails first on its PATH
SEAT_LINES = ROOT / source_path("private_dot_local") / "share" / "fleet-canonicals" / "seat-lines.md"
SEATS = {  # seat: (its launch directory under ~/Devel, a line only its own role lines hold)
    "director-canonical": ("internal/coordination", "`director-canonical`, the director."),
    "widget-canonical": ("internal/widget", "the project seat for `widget`"),
    "platform-manager": ("internal/platform", "the program manager for `atlas-builder`"),
    "atlas-builder": ("team/atlas", "the builder seat for `atlas`"),
}
# What each seat may do, exactly: (the repositories it may write, who gives it orders, whom it reports to,
# the folders its launch lets it write beside its launch directory). `requests/<seat>` is its own queue folder.
ACCESS = {
    "director-canonical": (None, None, None, ["requests/director-canonical"]),
    "widget-canonical": (["widget"], "Jeremy and the director give you orders", "the director",
                         ["requests/widget-canonical"]),
    "platform-manager": (["platform"], "Jeremy and the director give you orders", "the director",
                         ["requests/platform-manager"]),
    "atlas-builder": (["atlas"], "Jeremy, the director and `platform-manager` give you orders",
                      "`platform-manager`", ["requests/atlas-builder"]),
}
# The keys each example seat's entry declares, exactly: one more can widen what the seat reaches, and the
# launcher leaves out a folder that does not exist, so `access` alone would not show it.
ENTRY_KEYS = {"path", "url", "tags", "scope", "leakPolicy", "canonical", "canonicalIdentity", "canonicalRole",
              "canonicalLaunchDir", "canonicalDuties"}
SEAT_KEYS = {
    "director-canonical": ENTRY_KEYS | {"canonicalOwnFiles"},
    "widget-canonical": ENTRY_KEYS | {"canonicalWrites"},
    "platform-manager": ENTRY_KEYS | {"canonicalWrites"},
    "atlas-builder": ENTRY_KEYS | {"canonicalWrites", "canonicalManager", "canonicalRegister", "canonicalDecisions"},
}
DEFAULT_KEYS = {"canonicalLaunchModel", "canonicalMachines"}
OPEN, CLOSE = "# >>> seats", "# <<< seats"
DUTIES_MARK = "FIXME(seat-duties)"
CONFIG_KEYS = ("handoffs", "handoffs-search", "handoffs-repo", "hub")
HOST = subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip()

# Copies the seat's lines file at the moment of the launch, and logs the arguments.
CLAUDE_STUB = """#!/bin/sh
[ "$1" = --help ] && { echo "  --append-system-prompt-file <file>"; exit 0; }
name=""; file=""; prev=""
for a in "$@"; do
  [ "$prev" = "-n" ] && name=$a
  [ "$prev" = "--append-system-prompt-file" ] && file=$a
  prev=$a
done
printf '%s\\n' "$*" >> "$FIXTURE/launches.log"
[ -n "$file" ] && cp "$file" "$FIXTURE/$name.lines"
exit 0
"""


def uncomment(record):
    """RECORD with the leading `#` taken off each line between the two markers: what the reader does."""
    out, inside, blocks = [], False, 0
    for line in record.splitlines(keepends=True):
        if line.startswith(CLOSE):
            inside = False
        if inside:
            assert line.startswith("#"), "a line of the seats block is not commented out: %r" % line
            line = line[1:]
        out.append(line)
        if line.startswith(OPEN):
            inside, blocks = True, blocks + 1
    assert blocks == 1 and not inside, "the record needs one seats block, opened and closed"
    return "".join(out)


class World:
    def __init__(self, top):
        self.top = top
        self.layer = top / "layer"
        self.home = top / "home"
        self.devel = self.home / "Devel"
        for d in (self.home, top / "bin", top / "tmp", top / "run", top / "pids", top / "proc", top / "tmproots",
                  top / "requests"):
            d.mkdir(parents=True)
        os.symlink(BIN / "executable_fleet-decl", top / "bin" / "fleet-decl")
        os.symlink(os.path.realpath(sys.executable), top / "bin" / "python3")
        for name, text in (("claude", CLAUDE_STUB), ("fleet-repo", "#!/bin/sh\nexit 0\n"),
                           ("chezmoi", "#!/bin/sh\nexit 1\n")):
            (top / "bin" / name).write_text(text)
            (top / "bin" / name).chmod(0o755)
        (top / "agents.json").write_text("[]\n")
        (top / "sessions.json").write_text('{"version": 1, "takenAt": %d, "seats": {}}\n' % time.time())
        own = os.path.realpath(os.path.dirname(sys.executable))
        path = [d for d in os.environ["PATH"].split(os.pathsep) if d and os.path.realpath(d) != own]
        state = self.home / ".local" / "state"
        self.env = {
            "PATH": os.pathsep.join([str(top / "bin")] + path), "FIXTURE": str(top), "HOME": str(self.home),
            "TMPDIR": str(top / "tmp"), "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_STATE_HOME": str(state), "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_CACHE_HOME": str(self.home / ".cache"), "XDG_RUNTIME_DIR": str(top / "run"),
            "GIT_CONFIG_GLOBAL": str(ROOT / "tests" / "git-isolated.gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": str(top),
            "FLEET_RECORD": str(self.devel / "mani.yaml"), "FLEET_ROOT": str(self.devel),
            "FLEET_STATE": str(state / "fleet-canonicals"), "FLEET_REQUESTS": str(top / "requests"),
            "FLEET_CANONICALS_CONFIG": str(self.home / ".config" / "fleet-canonicals" / "config"),
            "FLEET_SEAT_SETTINGS_ROOT": str(self.home / ".dotlocal"),
            "FLEET_SEAT_LINES": str(self.home / ".local" / "share" / "fleet-canonicals" / "seat-lines.md"),
            "FLEET_HELP_TEXT": str(SEAT_LINES.parent / "help.txt"),
            "FLEET_LAUNCH_ENV": str(top / "no-launch-env"), "FLEET_MANAGERNAME_CMD": "",
            "FLEET_PID_RECORD_DIR": str(top / "pids"), "FLEET_PROC_ROOT": str(top / "proc"),
            "FLEET_TRANSCRIPT_DIR": str(self.home / ".claude" / "projects"),
            "FLEET_SNAPSHOT_FILE": str(top / "sessions.json"), "FLEET_SNAPSHOT_MAX_AGE": "86400",
            "FLEET_TMPROOT_PREFIX": str(top / "tmproots"),
            "FLEET_CLAUDE_CMD": str(top / "bin" / "claude"), "FLEET_REPO_CMD": str(top / "bin" / "fleet-repo"),
            "FLEET_AGENTS_JSON_CMD": "cat %s" % (top / "agents.json"),
            "FLEET_AGENTS_JSON_ALL_CMD": "cat %s" % (top / "agents.json"),
            "FLEET_DAEMON_ROSTER": str(top / "no-roster"), "FLEET_DEVEL_ROOT": str(self.devel),
            "SANDBOX_LOCK_CMD": str(top / "no-sandbox-lock"),
        }
        # What the page's commands call `fleet-canonicals`.
        (top / "bin" / "fleet-canonicals").write_text('#!/bin/sh\nexec "%s" "$@"\n' % (BIN / "executable_fleet-canonicals"))
        (top / "bin" / "fleet-canonicals").chmod(0o755)
        made = subprocess.run(["sh", str(ROOT / "setup" / "scaffold-overlay"), str(self.layer)],
                              env=dict(self.env, SKEL=str(SKELETON)), capture_output=True, text=True)
        assert made.returncode == 0, made.stderr

    def fill(self):
        """Fill the stubs as the page tells a reader to."""
        record = self.layer / "Devel" / "mani.yaml.tmpl"
        text = uncomment(record.read_text()).replace("[workstation]", "[%s]" % HOST)
        record.write_text("".join(l for l in text.splitlines(keepends=True) if "FIXME(overlay-doctor)" not in l))
        for seat in SEATS:
            duties = self.layer / "dot_dotlocal" / "claude" / "seats" / "duties" / (seat + ".md")
            lines = duties.read_text().splitlines(keepends=True)
            assert lines[0].startswith(DUTIES_MARK), "%s does not open with its mark" % duties.name
            duties.write_text("".join(lines[1:]))
        config = self.layer / "dot_config" / "fleet-canonicals" / "config"
        text = config.read_text()
        for key in CONFIG_KEYS:
            assert "\n# %s = " % key in text, "the config stub has no line for %s" % key
            text = text.replace("\n# %s = " % key, "\n%s = " % key)
        config.write_text(text)

    def apply(self):
        """Put the layer's files where an apply puts them, and the base's one file a launch reads."""
        record = (self.layer / "Devel" / "mani.yaml.tmpl").read_text()
        assert "{{" not in record, "the record holds a template expression, which this copy does not render"
        self.devel.mkdir(parents=True, exist_ok=True)
        (self.devel / "mani.yaml").write_text(record)
        shutil.copytree(self.layer / "dot_dotlocal", self.home / ".dotlocal", dirs_exist_ok=True)
        shutil.copytree(self.layer / "dot_config", self.home / ".config", dirs_exist_ok=True)
        lines = Path(self.env["FLEET_SEAT_LINES"])
        lines.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SEAT_LINES, lines)

    def prepare_seats(self):
        """Each seat's repository folder, and its first handoff: a kickoff that `init --handoff` records, the
        one a seat that never ran passes the handoff check on."""
        # `handoffs-repo` names this folder, and `mani sync` makes it a checkout before a handoff goes in.
        coordination = self.devel / "internal" / "coordination"
        coordination.mkdir(parents=True, exist_ok=True)
        assert self.run("git", "init", "-q", str(coordination)).returncode == 0
        handoffs = self.devel / "internal" / "coordination" / "handoffs"
        handoffs.mkdir(parents=True)
        for seat, (where, _) in SEATS.items():
            (self.devel / where).mkdir(parents=True, exist_ok=True)
            (handoffs / (seat + "-kickoff.md")).write_text("The invented starting handoff of %s.\n" % seat)
        self.commit_handoffs("kickoffs")
        for seat in SEATS:
            r = self.canonicals("init", "--handoff", str(handoffs / (seat + "-kickoff.md")), seat)
            assert r.returncode == 0, r.stdout

    def commit_handoffs(self, message):
        top = str(self.devel / "internal" / "coordination")
        for args in (("add", "handoffs"), ("-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-qm", message)):
            r = self.run("git", "-C", top, *args)
            assert r.returncode == 0, r.stdout

    def doctor(self):
        """`setup/overlay-doctor` on the layer's source, beside a scratch base that holds only what the
        doctor reads of it by name, so that no other file of the checkout can change the result."""
        base = self.top / "base"
        for rel in (source_path("private_dot_local/bin/executable_fleet-decl"), "overlay-skeleton/dot_gitignore_global.example"):
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, base / rel)
        return self.run(sys.executable, str(DOCTOR), env={
            "OVERLAY_SRC": str(self.layer), "BASE_SRC": str(base), "ASSESS_TOOLS": "git", "SHELL": "/bin/sh"})

    def fill_required(self):
        """Delete each `FIXME(overlay-doctor)` line, as `fill` does for the record."""
        for f in self.layer.rglob("*"):
            if f.is_file() and f.name != "README.md":
                text = f.read_text()
                if "FIXME(overlay-doctor)" in text:
                    f.write_text("".join(l for l in text.splitlines(keepends=True) if "FIXME(overlay-doctor)" not in l))

    def render(self, template, data=""):
        """What the real chezmoi makes of TEMPLATE, a file of the layer: rendered only, nothing is applied."""
        config = self.top / "chezmoi.toml"
        config.write_text("[data]\n" + data)
        init = ["--init"] if template.name == ".chezmoi.toml.tmpl" else []
        return self.run(CHEZMOI, "--config", str(config), "--source", str(self.layer), "--destination", str(self.home),
                        "--cache", str(self.top / "cache"), "--persistent-state", str(self.top / "state.boltdb"),
                        "execute-template", *init, "--file", str(template))

    def run(self, program, *args, env=None):
        return subprocess.run([str(program), *args], env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)

    def canonicals(self, *args, **kw):
        return self.run(BIN / "executable_fleet-canonicals", *args, **kw)

    def decl(self, *args):
        return self.run(BIN / "executable_fleet-decl", *args)


@pytest.fixture
def scaffolded(tmp_path):
    return World(tmp_path)


@pytest.fixture
def filled(scaffolded):
    scaffolded.fill()
    scaffolded.apply()
    scaffolded.prepare_seats()
    return scaffolded


def test_a_skeleton_left_as_it_is_declares_no_seat(scaffolded):
    w = scaffolded
    w.apply()
    r = w.decl("--canonicals")
    assert (r.returncode in (0, 1)) and not r.stdout.strip(), r.stdout
    r = w.canonicals("up", "--dry-run")
    assert "would start" not in r.stdout, r.stdout
    for seat in SEATS:
        assert seat not in r.stdout, r.stdout
    assert not (w.top / "launches.log").exists()


def test_a_kickoff_recorded_with_handoff_set_alone_is_refused(filled):
    note = filled.devel / "internal" / "coordination" / "handoffs" / "widget-canonical-kickoff.md"
    r = filled.canonicals("handoff", "widget-canonical", "--set", str(note))
    assert r.returncode == 0, r.stdout
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert "REFUSED" in r.stdout and "handoff freshness gate" in r.stdout, r.stdout


def test_the_filled_record_passes_the_check(filled):
    r = filled.decl("--check")
    assert r.returncode == 0, r.stdout
    assert sorted(filled.decl("--canonicals").stdout.split()) == sorted(SEATS)


def test_the_check_refuses_a_planted_fault(filled):
    record = filled.devel / "mani.yaml"
    text = record.read_text()
    assert "canonicalRole: builder" in text
    record.write_text(text.replace("canonicalRole: builder", "canonicalRole: helper"))
    r = filled.decl("--check")
    assert r.returncode != 0 and "[canonicalRole-value]" in r.stdout, r.stdout


@pytest.mark.parametrize("seat", SEATS)
def test_up_dry_run_composes_the_seats_launch(filled, seat):
    r = filled.canonicals("up", "--dry-run", seat)
    assert r.returncode == 0, r.stdout
    assert "would start" in r.stdout and seat in r.stdout and "REFUSED" not in r.stdout, r.stdout
    assert "claude-opus-" in r.stdout, r.stdout
    assert r.stdout.splitlines()[-1] == "would start 1" and "started" not in r.stdout, r.stdout
    assert "background isolation" not in r.stdout, r.stdout         # the record sets none


def test_up_dry_run_names_the_background_isolation_the_record_sets(filled):
    record = filled.devel / "mani.yaml"
    line = "    canonical: widget-canonical\n"
    text = record.read_text()
    assert line in text
    record.write_text(text.replace(line, line + "    canonicalBgIsolation: none\n"))
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert r.returncode == 0 and "\n  background isolation none " in r.stdout, r.stdout
    r = filled.canonicals("up", "--dry-run", "director-canonical")
    assert r.returncode == 0 and "background isolation" not in r.stdout, r.stdout


def test_a_dry_run_that_would_start_nothing_does_not_say_would_start(filled):
    (filled.home / ".local" / "state" / "fleet-canonicals" / "widget-canonical.handoff").unlink()
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert r.returncode != 0 and "would start" not in r.stdout and r.stdout.splitlines()[-1] == "started 0", r.stdout


def test_up_names_init_handoff_for_a_seat_with_no_handoff_that_never_ran(filled):
    (filled.home / ".local" / "state" / "fleet-canonicals" / "widget-canonical.handoff").unlink()
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert "fleet-canonicals init --handoff <kickoff> widget-canonical" in r.stdout, r.stdout
    note = filled.devel / "internal" / "coordination" / "handoffs" / "widget-canonical-kickoff.md"
    r = filled.canonicals("init", "--handoff", str(note), "widget-canonical")
    assert r.returncode == 0, r.stdout
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert r.returncode == 0, r.stdout


def test_a_missing_or_stale_snapshot_names_the_command_that_takes_one(filled):
    snapshot = filled.top / "sessions.json"
    for prepare in (lambda: snapshot.write_text('{"version": 1, "takenAt": 1, "seats": {}}\n'), snapshot.unlink):
        prepare()
        for verb in (("status",), ("up", "--dry-run", "widget-canonical")):
            r = filled.canonicals(*verb)
            assert r.returncode == 2 and "`fleet-canonicals snapshot`" in r.stdout, r.stdout
            assert "fleet-canonicals-snapshot.timer" in r.stdout, r.stdout


def test_with_no_hostname_program_the_launcher_asks_uname(tmp_path, monkeypatch):
    """A minimal install has no `hostname`. A stand-in `uname` alone is on PATH here."""
    stand_in = tmp_path / "bin" / "uname"
    stand_in.parent.mkdir()
    stand_in.write_text('#!/bin/sh\n[ "$*" = -n ] && echo box.example.invalid\n')
    stand_in.chmod(0o755)
    loader = importlib.machinery.SourceFileLoader("launcher", str(BIN / "executable_fleet-canonicals"))
    launcher = importlib.util.module_from_spec(importlib.util.spec_from_loader("launcher", loader))
    loader.exec_module(launcher)
    monkeypatch.setenv("PATH", str(stand_in.parent))
    assert launcher.host_name() == "box.example.invalid"


def test_a_machine_with_no_snapshot_is_not_sent_to_a_seat(filled):
    (filled.top / "sessions.json").unlink(missing_ok=True)
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert r.returncode == 2 and "seat that holds" not in r.stdout, r.stdout


def test_the_pages_kickoff_step_records_a_handoff_that_up_takes(filled):
    (filled.home / ".local" / "state" / "fleet-canonicals" / "widget-canonical.handoff").unlink()
    filled.env.update({"GIT_%s_%s" % (who, what): "seat@example.com" for who in ("AUTHOR", "COMMITTER")
                       for what in ("NAME", "EMAIL")})
    coordination = filled.devel / "internal" / "coordination"
    assert filled.run("git", "init", "-q", str(coordination)).returncode == 0
    r = filled.run("/bin/sh", "-ec", page_block("Kickoff: widget-canonical"))
    assert r.returncode == 0, r.stdout
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert r.returncode == 0 and r.stdout.splitlines()[-1] == "would start 1", r.stdout


ENSURE_KEYS = "private_dot_local/bin/executable_ensure-keys"


@pytest.mark.parametrize("loaded,adds,rc", [(True, None, 0), (False, 0, 0), (False, 1, 1)])
def test_the_ensure_keys_stub_loads_the_key_only_when_it_is_not_loaded(scaffolded, loaded, adds, rc):
    # Stand-ins only: no key and no agent is touched.
    w = scaffolded
    for name, text in (("ssh-keygen", "echo '256 SHA256:abc me (ED25519)'\n"),
                       ("ssh-add", '[ "$1" = -l ] && { echo "256 SHA256:%s me (ED25519)"; exit 0; }\n'
                                   'echo "$1" >> "$FIXTURE/added"; echo asked; exit %s\n' % ("abc" if loaded else "abcd", adds))):
        (w.top / "bin" / name).write_text("#!/bin/sh\n" + text)
        (w.top / "bin" / name).chmod(0o755)
    r = subprocess.run(["sh", str(w.layer / ENSURE_KEYS)], env=w.env, capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (rc, ""), r
    assert (w.top / "added").exists() == (not loaded)


def test_the_ensure_keys_stub_fails_without_the_key(scaffolded):
    w = scaffolded
    (w.top / "bin" / "ssh-keygen").write_text("#!/bin/sh\nexit 255\n")
    (w.top / "bin" / "ssh-keygen").chmod(0o755)
    r = subprocess.run(["sh", str(w.layer / ENSURE_KEYS)], env=w.env, capture_output=True, text=True)
    assert r.returncode != 0 and r.stdout == "", r


def test_the_stubs_the_readme_calls_optional_can_go(scaffolded):
    w = scaffolded
    w.fill_required()
    gitconfig = w.layer / "dot_dotlocal" / "gitconfig"
    gitconfig.write_text(gitconfig.read_text().replace("gpgsign = true", "gpgsign = false"))
    listed = (w.layer / "README.md").read_text().split("These stubs are optional.")[1].split("\n\n")[1]
    paths = [p for item in listed.split("\n- ") for p in re.findall(r"`([^` ]+)`", item.split(":")[0])]
    assert len(paths) == 8 and ENSURE_KEYS in paths, paths
    for p in paths:
        target = w.layer / p
        assert target.exists(), p
        shutil.rmtree(target) if target.is_dir() else target.unlink()
    r = w.doctor()
    assert r.returncode == 0, r.stdout


MACHINE_PAGE = ROOT / "docs" / "reference" / "fleet-sessions.md"
# The commands that refuse to run without a session snapshot, as a page writes them.
NEEDS_SNAPSHOT = re.compile(
    r"fleet-canonicals (?:up|start|status|down|stop|refresh|resume|resume-at|clean|init(?: +(?!--up\b)\S+)* +--up)\b"
    r"|`(?:up|status|down|refresh|resume|clean)`|First `(?:up|status)`")


def machine_steps():
    """"Setting up a new machine": each numbered step's text, in the page's order, by its number."""
    part = MACHINE_PAGE.read_text().split("\n## Setting up a new machine\n")[1].split("\n### ")[0]
    marks = list(re.finditer(r"(?m)^(\d+)\. ", part))
    assert [int(m.group(1)) for m in marks] == list(range(1, len(marks) + 1)), "the steps are not numbered in order"
    return [part[m.end():n.start() if n else len(part)]
            for m, n in zip(marks, marks[1:] + [None])]


def test_the_snapshot_pattern_has_each_command_that_refuses_without_one():
    source = (BIN / "executable_fleet-canonicals").read_text()
    gated = set(re.findall(r'snapshot_gate\("([a-z-]+)"\)', source))
    assert gated >= {"status", "up", "down", "refresh", "resume", "clean"}, gated
    # Beside them, the commands that reach the gate of `up` or of `down` by another name.
    for command in sorted(gated) + ["start", "stop", "resume-at", "init --up", "init --handoff note --up"]:
        line = "run `fleet-canonicals %s widget-canonical`" % command
        assert NEEDS_SNAPSHOT.search(line), command
    assert not NEEDS_SNAPSHOT.search("fleet-canonicals init --handoff note widget-canonical; fleet-canonicals list")


def test_no_command_needs_a_snapshot_before_the_step_that_makes_one():
    steps = machine_steps()
    [makes] = [i for i, step in enumerate(steps) if step.startswith("**Enable the session-state snapshot**")]
    early = {i + 1: NEEDS_SNAPSHOT.findall(step) for i, step in enumerate(steps[:makes]) if NEEDS_SNAPSHOT.search(step)}
    assert not early, "before step %d, which makes the snapshot: %s" % (makes + 1, early)
    assert "Do them in order" in MACHINE_PAGE.read_text()
    # The first-seat page sends the reader through those steps, in their order, before its own commands.
    text = PAGE.read_text()
    sent = text.index("(fleet-sessions.md#setting-up-a-new-machine)")
    assert "Do them in order" in text[sent:sent + 200]
    early = NEEDS_SNAPSHOT.findall(text[:sent])
    assert not early, "before the steps that make the snapshot: %s" % early
    first = re.search(r"(?m)^ *fleet-canonicals (?:up|status)\b", text)
    assert first and sent < first.start()


def test_no_scaffolded_file_says_to_drop_its_suffix(scaffolded):
    told = [str(f.relative_to(scaffolded.layer)) for f in scaffolded.layer.rglob("*")
            if f.is_file() and f.name != "README.md" and re.search(r"Drop the `\.example` suffix", f.read_text())]
    assert not told, told


@pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")
def test_a_layer_with_each_mark_filled_and_nothing_deleted_renders(scaffolded):
    w = scaffolded
    w.fill()
    w.fill_required()
    templates = sorted(w.layer.rglob("*.tmpl"))
    assert len(templates) >= 6, templates
    for t in templates:
        r = w.render(t)
        assert r.returncode == 0, "%s: %s" % (t.name, r.stdout)
    trigger = w.layer / "run_onchange_after_generate-worktrunk-config.sh.tmpl"
    before = w.render(trigger).stdout
    (w.layer / "dot_dotlocal" / "worktrunk.toml").write_text("# a fragment\n")
    after = w.render(trigger)
    assert after.returncode == 0 and after.stdout != before, "the trigger does not follow the fragment"


@pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")
def test_each_opt_in_trigger_renders_without_its_optional_files(scaffolded):
    w = scaffolded
    w.fill()
    w.fill_required()
    assert not (w.layer / "dot_dotlocal" / "mise" / "miserc.extra.toml").exists()
    templates = sorted((SKELETON / "opt-in").glob("*.tmpl.example"))
    assert len(templates) >= 4, templates
    for source in templates:
        copy = w.layer / source.name[:-len(".example")]
        shutil.copy(source, copy)
        # `miseActive`, or the mise trust trigger renders empty and reads none of its includes.
        r = w.render(copy, data="miseActive = true\n")
        assert r.returncode == 0 and r.stdout.strip(), "%s: %s" % (copy.name, r.stdout)


def isolate(world):
    record = world.devel / "mani.yaml"
    line = "    canonical: widget-canonical\n"
    text = record.read_text()
    assert line in text
    record.write_text(text.replace(line, line + "    canonicalBgIsolation: none\n"))


def test_init_up_dry_run_names_the_background_isolation(filled):
    isolate(filled)
    (filled.home / ".local" / "state" / "fleet-canonicals" / "widget-canonical.handoff").unlink()
    note = filled.devel / "internal" / "coordination" / "handoffs" / "widget-canonical-kickoff.md"
    r = filled.canonicals("init", "--up", "--dry-run", "--handoff", str(note), "widget-canonical")
    assert r.returncode == 0 and "would start widget-canonical" in r.stdout, r.stdout
    assert "\n  background isolation none " in r.stdout.split("would start widget-canonical")[1], r.stdout


@pytest.mark.parametrize("running", [False, True], ids=["not running", "running"])
def test_refresh_dry_run_names_the_background_isolation(filled, running):
    isolate(filled)
    if running:
        (filled.top / "agents.json").write_text(json.dumps([{
            "pid": 999999999, "id": "ddd1", "name": "widget-canonical", "sessionId": "an-invented-session",
            "startedAt": int(time.time()) - 3600, "kind": "background", "cwd": "/x", "status": "idle",
            "state": "done"}]))
    # A running seat's gate would want its transcript, so the case keeps the recorded handoff by name.
    force = ("--force", "an invented reason") if running else ()
    r = filled.canonicals("refresh", "--dry-run", *force, "widget-canonical")
    end = "nothing stopped, nothing started" if running else "nothing to stop, nothing started"
    assert r.returncode == 0 and r.stdout.splitlines()[-1] == "refresh: dry run -- " + end, r.stdout
    assert "\n  background isolation none " in r.stdout.split("would start widget-canonical")[1], r.stdout


@pytest.mark.parametrize("seat", SEATS)
def test_up_dry_run_refuses_a_seat_without_its_duties(filled, seat):
    (filled.home / ".dotlocal" / "claude" / "seats" / "duties" / (seat + ".md")).unlink()
    r = filled.canonicals("up", "--dry-run", seat)
    assert "REFUSED" in r.stdout and "canonicalDuties" in r.stdout, r.stdout


@pytest.mark.parametrize("seat", SEATS)
def test_up_gives_the_seat_its_role_lines_and_duties(filled, seat):
    r = filled.canonicals("up", seat)
    assert r.returncode == 0, r.stdout
    got = (filled.top / (seat + ".lines")).read_text()
    assert SEATS[seat][1] in got, got
    duties = (filled.home / ".dotlocal" / "claude" / "seats" / "duties" / (seat + ".md")).read_text().strip()
    assert duties and got.rstrip().endswith(duties), got
    assert len(duties.splitlines()) <= 10


def without(record, *projects):
    """RECORD (the text of a filled record) with the entries of PROJECTS taken out."""
    out, skip = [], False
    for line in record.splitlines(keepends=True):
        if not line.startswith("   "):
            skip = line.split(":")[0].strip() in projects and line.startswith("  ")
        if not skip:
            out.append(line)
    return "".join(out)


def edit_record(world, *projects):
    record = world.devel / "mani.yaml"
    record.write_text(without(record.read_text(), *projects))


def test_a_project_seat_is_refused_while_the_record_has_no_director(filled):
    edit_record(filled, "coordination")
    r = filled.canonicals("up", "--dry-run", "widget-canonical")
    assert "REFUSED" in r.stdout and "director" in r.stdout, r.stdout


def test_the_director_and_the_project_seat_stand_alone(filled):
    edit_record(filled, "platform", "atlas")
    r = filled.decl("--check")
    assert r.returncode == 0, r.stdout
    r = filled.canonicals("up", "--dry-run")
    assert r.returncode == 0 and r.stdout.count("would start ") == 3, r.stdout
    assert r.stdout.splitlines()[-1] == "would start 2", r.stdout


def test_the_program_manager_is_refused_without_a_builder(filled):
    edit_record(filled, "atlas")
    r = filled.canonicals("up", "--dry-run", "platform-manager")
    assert "REFUSED" in r.stdout and "builder" in r.stdout, r.stdout


def saved_access(world, name):
    path = world.top / name
    r = world.canonicals("access", "--all", "--save", str(path))
    assert r.returncode == 0, r.stdout
    return str(path)


def test_access_compare_shows_what_a_wider_seat_gains(filled):
    before = saved_access(filled, "before")
    r = filled.canonicals("access", "--compare", before, saved_access(filled, "same"))
    assert r.returncode == 0, r.stdout
    record = filled.devel / "mani.yaml"
    text = record.read_text()
    assert "canonicalWrites: [widget]" in text
    record.write_text(text.replace("canonicalWrites: [widget]", "canonicalWrites: [widget, atlas-docs]").replace(
        "\ncanonicalDefaults:",
        "\n  atlas-docs:\n    path: team/atlas-docs\n    scope: team/atlas-docs\n\ncanonicalDefaults:"))
    (filled.devel / "team" / "atlas-docs").mkdir(parents=True)
    r = filled.canonicals("access", "--compare", before, saved_access(filled, "after"))
    assert r.returncode == 1 and "widget-canonical" in r.stdout, r.stdout


def test_retiring_the_builder_and_its_manager(filled):
    before = saved_access(filled, "before")
    r = filled.canonicals("down", "--dry-run", "atlas-builder")
    assert r.returncode == 0, r.stdout
    edit_record(filled, "platform", "atlas")
    r = filled.canonicals("access", "--compare", before, saved_access(filled, "after"))
    assert r.returncode == 0 and r.stdout.count("SEAT GONE") == 2, r.stdout


def test_access_compare_shows_a_seat_split_off(filled):
    before = saved_access(filled, "before")
    record = filled.devel / "mani.yaml"
    text = record.read_text()
    assert "canonicalWrites: [platform]" in text
    new = ("\n  tools:\n    path: internal/tools\n    scope: internal/tools\n    canonical: tools-canonical\n"
           "    canonicalIdentity: \"the project seat for tools\"\n    canonicalRole: project\n"
           "    canonicalLaunchDir: internal/tools\n    canonicalWrites: [tools]\n\ncanonicalDefaults:")
    record.write_text(text.replace("\ncanonicalDefaults:", new))
    (filled.devel / "internal" / "tools").mkdir(parents=True)
    r = filled.canonicals("access", "--compare", before, saved_access(filled, "after"))
    assert r.returncode == 1 and "tools-canonical" in r.stdout, r.stdout


def test_status_lists_each_declared_seat_as_missing(filled):
    r = filled.canonicals("status")
    assert r.returncode == 1 and r.stdout.count("MISSING") == len(SEATS), r.stdout
    r = filled.canonicals("handoff", "widget-canonical")
    assert "stub-handoffs" in r.stdout, r.stdout


def test_the_builder_is_refused_without_its_manager(filled):
    edit_record(filled, "platform")
    r = filled.canonicals("up", "--dry-run", "atlas-builder")
    assert "REFUSED" in r.stdout and "platform-manager" in r.stdout, r.stdout


def page_block(marker):
    """The one `sh` block of the page that holds MARKER: the commands the reader copies."""
    blocks = [b for b in re.findall(r"(?ms)^ *```sh\n(.*?)^ *```", PAGE.read_text()) if marker in b]
    assert len(blocks) == 1, "the page needs one sh block that holds %s, and has %d" % (marker, len(blocks))
    return "".join(l.lstrip() for l in blocks[0].splitlines(keepends=True))


def first_prompt(world, seat):
    r = world.canonicals("up", seat)
    assert r.returncode == 0, r.stdout
    return (world.top / "launches.log").read_text()


def test_the_first_prompt_without_standing_stops_says_they_could_not_be_read(filled):
    got = first_prompt(filled, "widget-canonical")
    assert "Standing stops: COULD NOT BE READ" in got and "Ask the director" in got, got


def test_the_pages_stops_step_gives_a_first_prompt_that_holds_no_stop(filled):
    # The page's commands name the default request root, so this case uses it.
    filled.env["FLEET_REQUESTS"] = str(filled.home / ".local" / "state" / "fleet-requests")
    r = filled.run("/bin/sh", "-ec", page_block("standing-stops.md"))
    assert r.returncode == 0, r.stdout
    got = first_prompt(filled, "widget-canonical")
    assert "COULD NOT BE READ" not in got, got
    assert "=== BEGIN standing stops" in got and "No stop holds." in got, got


def declared_keys(record):
    """(seat: the keys of its project's entry, the keys of `canonicalDefaults`), read from the record's lines."""
    entries, defaults, top, entry = {}, set(), None, None
    for line in record.splitlines():
        code = line.split(" #")[0].rstrip()
        if not code or code.lstrip().startswith("#"):
            continue
        indent, key = len(code) - len(code.lstrip()), code.strip().split(":")[0]
        if indent == 0:
            top = key
        elif indent == 2 and top == "canonicalDefaults":
            defaults.add(key)
        elif indent == 2:
            entry = entries.setdefault(key, {})
        elif indent == 4 and top == "projects":
            entry[key] = code.split(":", 1)[1].strip()
    return {e["canonical"]: set(e) for e in entries.values() if "canonical" in e}, defaults


@pytest.mark.parametrize("seat", SEATS)
def test_each_seat_gets_exactly_its_access_orders_and_model(filled, seat):
    writes, orders, reports, folders = ACCESS[seat]
    r = filled.canonicals("access", seat, "--json")
    assert r.returncode == 0, r.stdout
    grants = json.loads(r.stdout)["grants"]
    got = sorted(os.path.relpath(g["value"], filled.top) for g in grants["write"])
    assert got == sorted(folders), got
    assert grants["directories"] == [] and grants["allow"] == [] and grants["commands"] == [], grants
    assert grants["hosts"] == [], grants
    seats, defaults = declared_keys((filled.devel / "mani.yaml").read_text())
    assert sorted(seats) == sorted(SEATS) and seats[seat] == SEAT_KEYS[seat], seats.get(seat)
    assert defaults == DEFAULT_KEYS, defaults
    declared = filled.decl("--canonical-list", seat, "canonicalWrites").stdout.split()
    assert declared == (writes or []), declared
    prompt = first_prompt(filled, seat)
    assert re.findall(r"--model (\S+)", prompt) == ["claude-opus-5-6"], prompt
    lines = " ".join((filled.top / (seat + ".lines")).read_text().split())
    if writes is None:
        assert "He gives you orders, and you report to him." in lines, lines
        assert "5. You may write the handoffs and your own lists in the `coordination` repository, and nothing else." in lines, lines
        return
    assert "You may write `%s` and no others." % writes[0] in lines, lines
    assert "5. %s. You report to %s, whoever gave the order." % (orders, reports) in lines, lines


def skeleton_marked_files(layer):
    return sorted(str(f.relative_to(layer)) for f in layer.rglob("*")
                  if f.is_file() and f.name != "README.md" and "FIXME(" in f.read_text())


def test_the_doctor_reports_every_mark_of_a_skeleton_that_takes_the_seats(scaffolded):
    w = scaffolded
    record = w.layer / "Devel" / "mani.yaml.tmpl"
    record.write_text(uncomment(record.read_text()))
    r = w.doctor()
    assert r.returncode == 1, r.stdout
    marked = skeleton_marked_files(w.layer)
    assert len(marked) >= 11, marked
    for rel in marked:
        name = rel[:-len(".tmpl")] if rel.endswith(".tmpl") else rel
        assert re.search(r"PLACEHOLDER .*%s" % re.escape(name), r.stdout), (name, r.stdout)


def test_the_doctor_refuses_one_duties_mark_left_in_and_passes_without_it(scaffolded):
    w = scaffolded
    duties = w.layer / "dot_dotlocal" / "claude" / "seats" / "duties" / "widget-canonical.md"
    marked = duties.read_text()
    w.fill()
    w.fill_required()
    r = w.doctor()
    assert r.returncode == 0, r.stdout
    duties.write_text(marked)
    r = w.doctor()
    assert r.returncode == 1 and "PLACEHOLDER dot_dotlocal/claude/seats/duties/widget-canonical.md" in r.stdout, r.stdout


def test_the_doctor_passes_a_layer_that_takes_no_seats(scaffolded):
    w = scaffolded
    w.fill_required()
    r = w.doctor()
    assert r.returncode == 0, r.stdout
    assert "no seat declares" in r.stdout, r.stdout


@pytest.mark.parametrize("first,seats", [("widget-canonical", ["widget-canonical"]),
                                         ("director-canonical", ["director-canonical", "platform-manager",
                                                                 "atlas-builder"])])
def test_the_pages_start_commands_start_those_seats(filled, first, seats):
    if first == "director-canonical":
        # The reader has no handoff recorded for these three yet, and writes and commits their kickoffs.
        coordination = filled.devel / "internal" / "coordination"
        filled.env.update({"GIT_%s_%s" % (who, what): "seat@example.com" for who in ("AUTHOR", "COMMITTER")
                           for what in ("NAME", "EMAIL")})
        assert filled.run("git", "init", "-q", str(coordination)).returncode == 0
        for seat in seats:
            (filled.home / ".local" / "state" / "fleet-canonicals" / (seat + ".handoff")).unlink()
            (coordination / "handoffs" / (seat + "-kickoff.md")).write_text("# Kickoff: %s\n" % seat)
        assert filled.run("git", "-C", str(coordination), "add", "handoffs").returncode == 0
        assert filled.run("git", "-C", str(coordination), "commit", "-qm", "kickoffs").returncode == 0
    r = filled.run("/bin/sh", "-ec", page_block("fleet-canonicals up " + first + "\n"))
    assert r.returncode == 0, r.stdout
    assert "would start" in r.stdout or first == "director-canonical", r.stdout
    assert re.findall(r"(?m)^starting (\S+)", r.stdout) == seats, r.stdout
    assert [s for s in SEATS if (filled.top / (s + ".lines")).exists()] == [s for s in SEATS if s in seats]


def test_up_in_a_sandbox_names_the_request_queue(filled):
    r = filled.canonicals("up", "widget-canonical", env={"SANDBOX_RUNTIME": "1"})
    assert r.returncode != 0 and "fleet-canonicals request" in r.stdout, r.stdout
    assert not (filled.top / "launches.log").exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
