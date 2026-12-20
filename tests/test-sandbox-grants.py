#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the base's sandbox grants: the rows in .chezmoidata/sandbox-grants.toml, the two
templates that deploy them beside the settings merge (a JSON copy and the directory-creating apply
step), and `sandbox-grants`, which checks a machine against them.

Run: python3 tests/apply-suites.py run suite-sandbox-grants
 or: uv run --script tests/test-sandbox-grants.py [-k <pattern>]

What is held:

* Every base tool that names a state or cache directory (~/.local/state, $XDG_STATE_HOME, ~/.cache,
  $XDG_CACHE_HOME) has a row, and each
  such directory a row whose value is it: a stateful tool with no row is one nobody has classified,
  in a session or not. Two patterns, a narrow one for the directory and a loose one for the tool,
  so a tool spelling its path in a way the narrow one misses is still caught.
* Every row is well formed, by the same rules the settings merge applies.
* The JSON copy renders the data file's rows exactly; the apply step creates every in-session write
  directory and no other.
* `sandbox-grants check`: clean when the live settings hold every in-session row and each directory
  exists; a grant missing from the live file, a missing directory, an inert repository grant under a
  managed admin-required sandbox (from managed-settings.json or a managed-settings.d drop-in) are
  each reported, exit 1; a row with inSession = false is never required; a repository grant under a
  sandbox that is not admin-required is not reported; a malformed or unreadable input is exit 2.

The chezmoi renders use a scratch config, persistent state and destination; every run of the tool
uses a scratch HOME, so nothing of this machine is read. The chezmoi cases skip where chezmoi is not
installed.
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

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / ".chezmoidata" / "sandbox-grants.toml"
TOOL = REPO / "private_dot_local" / "bin" / "executable_sandbox-grants"
BIN = REPO / "private_dot_local" / "bin"
JSON_TMPL = REPO / "private_dot_local" / "share" / "dotfiles" / "sandbox-grants.json.tmpl"
DIRS_TMPL = REPO / "run_after_create-sandbox-grant-dirs.sh.tmpl"
ARRAYS = {"write": ("filesystem", "allowWrite"), "command": ("excludedCommands",),
          "host": ("network", "allowedDomains")}
needs_chezmoi = pytest.mark.skipif(shutil.which("chezmoi") is None, reason="chezmoi not installed")


def rows():
    return tomllib.loads(DATA.read_text())["sandboxGrants"]


# --- the data file ---------------------------------------------------------------------------------

STATE_DIR = re.compile(r"(?:\.local/state|XDG_STATE_HOME(?::-[^}\s]*)?\}?)/([A-Za-z0-9_][A-Za-z0-9_.-]*)")
STATE_ANY = re.compile(r"\.local/state|XDG_STATE_HOME|\.cache/|XDG_CACHE_HOME")


def base_tools():
    for f in sorted(BIN.glob("executable_*")):
        yield f.name[len("executable_"):], f.read_text(errors="replace")


def test_every_tool_naming_a_state_directory_has_a_row():
    tools = {r["tool"] for r in rows()}
    missing = [name for name, text in base_tools() if STATE_ANY.search(text) and name not in tools]
    assert not missing, "base tools naming a state directory with no row in %s: %s" % (DATA.name, missing)


def test_every_state_directory_a_tool_names_has_a_row():
    values = {r["value"] for r in rows() if r["kind"] == "write"}
    missing = sorted({"%s: ~/.local/state/%s" % (name, d) for name, text in base_tools()
                      for d in STATE_DIR.findall(text) if "~/.local/state/" + d not in values})
    assert not missing, "state directories with no row: %s" % missing


def test_every_row_is_well_formed():
    sys.path.insert(0, str(BIN))
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("sandbox_grants", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sandbox_grants", loader))
    loader.exec_module(mod)
    bad = [(r, mod.row_problem(r)) for r in rows() if mod.row_problem(r)]
    assert not bad, bad
    assert any(r["inSession"] for r in rows()) and any(not r["inSession"] for r in rows())


# --- the two templates -----------------------------------------------------------------------------

def render(tmp, template, source=None):
    source = chezmoi_source(REPO) if source is None else source
    (tmp / "chezmoi.toml").touch()
    p = subprocess.run(["chezmoi", "--config", str(tmp / "chezmoi.toml"), "--persistent-state",
                        str(tmp / "state.boltdb"), "--source", str(source), "--destination", str(tmp / "dest"),
                        "execute-template"], stdin=template.open(), capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


@needs_chezmoi
def test_the_json_copy_is_the_data_files_rows(tmp_path):
    assert json.loads(render(tmp_path, JSON_TMPL)) == rows()


@needs_chezmoi
def test_the_apply_step_creates_each_in_session_write_directory_and_no_other(tmp_path):
    script = tmp_path / "dirs.sh"
    script.write_text(render(tmp_path, DIRS_TMPL))
    home = tmp_path / "home"
    home.mkdir()
    p = subprocess.run(["sh", str(script)], env={**os.environ, "HOME": str(home)}, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    made = {"~/" + str(d.relative_to(home)) for d in home.rglob("*") if d.is_dir()}
    want = {r["value"] for r in rows() if r["kind"] == "write" and r["inSession"]}
    # A parent of an in-session directory is made with it, so a not-in-session row naming one is exempt.
    parents = {str(p) for w in want for p in Path(w).parents}
    for r in rows():
        if r["kind"] == "write" and not r["inSession"] and r["value"] not in want | parents:
            assert r["value"] not in made, "a not-in-session directory was created: " + r["value"]
    assert want <= made, "not created: %s" % sorted(want - made)


@needs_chezmoi
def test_the_apply_step_refuses_a_path_outside_the_character_set(tmp_path):
    src = tmp_path / "src"
    (src / ".chezmoidata").mkdir(parents=True)
    (src / ".chezmoidata" / "sandbox-grants.toml").write_text(
        '[[sandboxGrants]]\ntool = "t"\nkind = "write"\nvalue = "~/a\\"; touch x; \\""\nreason = "r"\ninSession = true\n')
    (tmp_path / "chezmoi.toml").touch()
    p = subprocess.run(["chezmoi", "--config", str(tmp_path / "chezmoi.toml"), "--persistent-state",
                        str(tmp_path / "state.boltdb"), "--source", str(src), "--destination", str(tmp_path / "dest"),
                        "execute-template"], stdin=DIRS_TMPL.open(), capture_output=True, text=True)
    assert p.returncode != 0 and "sandbox-grants.toml" in p.stderr, (p.returncode, p.stdout, p.stderr)


# --- sandbox-grants check --------------------------------------------------------------------------

def row(tool, kind, value, in_session=True):
    return {"tool": tool, "kind": kind, "value": value, "reason": "planted", "inSession": in_session}


GRANTS = [row("a", "write", "~/.local/state/a"), row("b", "command", "tool-b *"), row("c", "host", "c.test:443"),
          row("d", "write", "~/.local/state/d", False)]


def settings_for(grants):
    s = {"sandbox": {}}
    for r in grants:
        if r["inSession"]:
            node = s["sandbox"]
            *path, last = ARRAYS[r["kind"]]
            for k in path:
                node = node.setdefault(k, {})
            node.setdefault(last, []).append(r["value"])
    return s


class Machine:
    """A scratch HOME with a grants copy, user settings, a managed directory and an optional record."""

    def __init__(self, tmp, grants=GRANTS, settings=None):
        self.tmp, self.home = tmp, tmp / "home"
        (self.home / ".local/state/a").mkdir(parents=True)
        self.grants = tmp / "grants.json"
        self.grants.write_text(json.dumps(grants))
        self.settings = tmp / "settings.json"
        self.settings.write_text(json.dumps(settings_for(grants) if settings is None else settings))
        self.managed = tmp / "managed"
        self.managed.mkdir()
        self.bin = tmp / "bin"
        self.bin.mkdir()
        (self.bin / "fleet-decl").symlink_to(BIN / "executable_fleet-decl")
        self.record = tmp / "devel" / "mani.yaml"

    def admin_required(self, dropin=False):
        if dropin:
            (self.managed / "managed-settings.d").mkdir()
            (self.managed / "managed-settings.d" / "50-net.json").write_text(
                json.dumps({"sandbox": {"network": {"allowManagedDomainsOnly": True}}}))
        else:
            (self.managed / "managed-settings.json").write_text(
                json.dumps({"sandbox": {"allowUnsandboxedCommands": False}}))

    def project_with_grant(self):
        self.record.parent.mkdir(parents=True, exist_ok=True)
        self.record.write_text("projects:\n  proj:\n    path: proj\n    claudeLocalSettings: claude/projects/proj.json\n"
                               "    claudeDirSettings:\n      seats/one: claude/projects/one.json\n")
        root = self.record.parent / "proj"
        (root / ".claude").mkdir(parents=True)
        (root / ".claude" / "settings.local.json").write_text(
            json.dumps({"sandbox": {"filesystem": {"allowWrite": ["~/repo-grant"]}}, "permissions": {"deny": ["Bash(rm:*)"]}}))
        (root / "seats/one/.claude").mkdir(parents=True)
        (root / "seats/one/.claude/settings.json").write_text(json.dumps({"sandbox": {"excludedCommands": ["seat-cmd *"]}}))

    def check(self, *extra):
        env = {**os.environ, "HOME": str(self.home), "PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
               "FLEET_RECORD": str(self.record), "FLEET_DEVEL_ROOT": str(self.record.parent)}
        env.pop("SANDBOX_GRANTS_FILE", None)
        return subprocess.run([sys.executable, str(TOOL), "check", "--grants", str(self.grants), "--settings",
                               str(self.settings), "--managed-dir", str(self.managed), *extra],
                              env=env, capture_output=True, text=True)


def test_clean_when_every_in_session_grant_is_live(tmp_path):
    p = Machine(tmp_path).check()
    assert p.returncode == 0, p.stdout + p.stderr
    assert "every in-session grant (3)" in p.stdout


@pytest.mark.parametrize("kind", ["write", "command", "host"])
def test_a_grant_missing_from_the_live_file_is_reported(tmp_path, kind):
    s = settings_for(GRANTS)
    node = s["sandbox"]
    *path, last = ARRAYS[kind]
    for k in path:
        node = node[k]
    node[last] = []
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "MISSING  %s grant" % kind in p.stdout, p.stdout + p.stderr


def test_a_row_not_in_a_session_is_never_required(tmp_path):
    p = Machine(tmp_path).check()
    assert "~/.local/state/d" not in p.stdout


@pytest.mark.skipif(sys.platform != "linux", reason="the missing-directory rule is Linux's")
def test_a_missing_write_directory_is_reported(tmp_path):
    m = Machine(tmp_path)
    (m.home / ".local/state/a").rmdir()
    p = m.check()
    assert p.returncode == 1 and "NO DIR   ~/.local/state/a" in p.stdout, p.stdout


def settings_granting(*extra):
    s = settings_for(GRANTS)
    s["sandbox"]["filesystem"]["allowWrite"].extend(extra)
    return s


@pytest.mark.parametrize("entry", ["~/.local/state", "~/.local/state/d", "~/.local/state/d/"])
def test_a_session_grant_at_or_above_a_row_kept_out_of_sessions_is_reported(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "~/.local/state/d" in lines[0] and "(d)" in lines[0] and entry in lines[0], lines[0]


def test_an_absolute_session_grant_above_a_row_kept_out_of_sessions_is_reported(tmp_path):
    m = Machine(tmp_path)
    m.settings.write_text(json.dumps(settings_granting(str(m.home / ".local/state"))))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def test_a_row_kept_out_of_sessions_is_not_reported_where_another_row_grants_the_same_path_in_sessions(tmp_path):
    grants = GRANTS + [row("e", "write", "~/.local/state/d")]
    m = Machine(tmp_path, grants=grants, settings=settings_for(grants))
    (m.home / ".local/state/d").mkdir()
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["~/.local/state/**", "~/.local/**", "~/.local/state/*", "~/.local/st*/d",
                                   "~/.local/{state,share}/d"])
def test_a_glob_entry_covers_everything_under_its_prefix(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def test_a_double_slash_entry_is_an_absolute_path(tmp_path):
    m = Machine(tmp_path)
    m.settings.write_text(json.dumps(settings_granting("/" + str(m.home / ".local/state"))))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def test_a_symlink_to_a_covering_folder_covers_the_row(tmp_path):
    m = Machine(tmp_path)
    (m.home / "st").symlink_to(m.home / ".local" / "state")
    m.settings.write_text(json.dumps(settings_granting("~/st")))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def test_a_symlinked_row_path_is_compared_by_its_real_path(tmp_path):
    m = Machine(tmp_path)
    (m.home / "elsewhere").mkdir()
    (m.home / ".local/state/d").symlink_to(m.home / "elsewhere")
    m.settings.write_text(json.dumps(settings_granting("~/elsewhere")))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def test_a_glob_below_the_row_path_is_not_reported(tmp_path):
    p = Machine(tmp_path, settings=settings_granting("~/.local/state/d/seat*", "~/.local/state/d/**/x")).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_a_session_grant_below_a_row_kept_out_of_sessions_is_not_reported(tmp_path):
    p = Machine(tmp_path, settings=settings_granting("~/.local/state/d/seat", "~/.local/state/dd")).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("dropin", [False, True], ids=["managed-settings.json", "managed-settings.d"])
def test_a_repository_grant_is_inert_under_an_admin_required_sandbox(tmp_path, dropin):
    m = Machine(tmp_path)
    m.project_with_grant()
    m.admin_required(dropin)
    p = m.check()
    assert p.returncode == 1, p.stdout + p.stderr
    assert "the sandbox is admin-required" in p.stdout
    inert = [line for line in p.stdout.splitlines() if line.startswith("INERT")]
    assert len(inert) == 2 and "~/repo-grant" in inert[0] and "seat-cmd *" in inert[1], inert


def test_a_repository_grant_is_not_reported_where_the_sandbox_is_not_admin_required(tmp_path):
    m = Machine(tmp_path)
    m.project_with_grant()
    (m.managed / "managed-settings.json").write_text(json.dumps({"sandbox": {"allowUnsandboxedCommands": True}}))
    p = m.check()
    assert p.returncode == 0 and "INERT" not in p.stdout, p.stdout + p.stderr


def test_no_fleet_record_is_a_note_not_a_failure(tmp_path):
    m = Machine(tmp_path)
    m.admin_required()
    p = m.check()
    assert p.returncode == 0 and "no fleet record" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("what", ["grants-malformed-row", "grants-not-json", "settings-absent", "managed-not-json"])
def test_an_unreadable_or_malformed_input_is_exit_2(tmp_path, what):
    m = Machine(tmp_path)
    if what == "grants-malformed-row":
        m.grants.write_text(json.dumps(GRANTS + [row("x", "write", "/abs")]))
    elif what == "grants-not-json":
        m.grants.write_text("{")
    elif what == "settings-absent":
        m.settings.unlink()
    else:
        (m.managed / "managed-settings.json").write_text("{")
    p = m.check()
    assert p.returncode == 2 and p.stderr.startswith("sandbox-grants: "), (p.returncode, p.stdout, p.stderr)


def test_bad_usage_is_exit_2(tmp_path):
    p = subprocess.run([sys.executable, str(TOOL), "check", "--bogus"], capture_output=True, text=True)
    assert p.returncode == 2 and "usage:" in p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
