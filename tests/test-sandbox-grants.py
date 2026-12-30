#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the base's sandbox grants: the rows in home/.chezmoidata/sandbox-grants.toml, the two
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
* `sandbox-grants check`, kept-out paths: only a row with keptOut = true is reported (EXPOSED), once, with every
  entry that reaches it, from sandbox.filesystem.allowWrite, allow rules for every file tool (Edit, Write,
  MultiEdit, NotebookEdit) and added directories, and from an in-session row of the data; relative sandbox
  forms read against the settings file's folder; a file-tool rule written /x read as ~/.claude/x, as the
  user settings anchor it, and in a --settings file outside ~/.claude against that file's folder too (its
  relative sandbox entries likewise); an Edit deny through a symlink not clearing a file-tool hit, unless a
  deny covers each name; a glob past 2000 matches, or on a network mount, not expanded and counted as
  reaching; a NUL character a line; that file labelled the settings file unless it is ~/.claude/settings.json; a glob
  with no ** followed through each symlink it matches on disk; sandbox.filesystem.disabled in any source
  read one line naming it; the files of a launch folder (relative to FLEET_ROOT, else ~/Devel), of the
  repository root and the Git root above it, and of a worktree's main checkout, each read as a full source,
  a root's rules against the launch folder too, named as the place to fix; an unreadable one, one whose JSON
  is not an object, one with a key of the wrong type, and a record with no fleet-decl each a line that lets
  the run go on to exit 2; a repository
  sandbox.enabled not true reported, saying whether the managed settings make it inert; an unresolvable form a finding that no deny clears, a bare rule apart; an empty allowWrite entry skipped; a covering deny
  clearing only an entry equal to it or broader, compared through a symlinked parent's real path too; an
  entry inside the path reported; a non-string added directory reported as such; no bytecode written beside
  the tool; a kept-out path under a symlinked parent followed; a glob matched by fleet-canonicals'
  matcher, which on a faked macOS ignores case, and a missing or broken matcher an exit 2 that still prints the other lines; the shipped data
  exposes none of its own rows; the texts describing the check agree with it; overlay-doctor counts the line.
* `sandbox-grants check`: clean when the live settings hold every in-session row and each directory
  exists; a grant missing from the live file, a missing directory, an inert repository grant under a
  managed admin-required sandbox (from managed-settings.json or a managed-settings.d drop-in) are
  each reported, exit 1; a row with inSession = false is never required; a repository grant under a
  sandbox that is not admin-required is not reported; a malformed or unreadable input is exit 2.

The chezmoi renders use a scratch config, persistent state and destination; every run of the tool
uses a scratch HOME, so nothing of this machine is read. The chezmoi cases skip where chezmoi is not
installed.
"""
import contextlib
import functools
import importlib.machinery
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest import mock

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / source_path(".chezmoidata") / "sandbox-grants.toml"
TOOL = REPO / source_path("private_dot_local") / "bin" / "executable_sandbox-grants"
BIN = REPO / source_path("private_dot_local") / "bin"
JSON_TMPL = REPO / source_path("private_dot_local") / "share" / "dotfiles" / "sandbox-grants.json.tmpl"
DIRS_TMPL = REPO / source_path("run_after_create-sandbox-grant-dirs.sh.tmpl")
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
    source = chezmoi_source(REPO, __file__) if source is None else source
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

def row(tool, kind, value, in_session=True, kept_out=None):
    r = {"tool": tool, "kind": kind, "value": value, "reason": "planted", "inSession": in_session}
    if kept_out is not None:
        r["keptOut"] = kept_out
    return r


# d is kept out of every session (keptOut); f is only classified (inSession false, no keptOut field).
GRANTS = [row("a", "write", "~/.local/state/a"), row("b", "command", "tool-b *"), row("c", "host", "c.test:443"),
          row("d", "write", "~/.local/state/d", False, True), row("f", "write", "~/.local/state/f", False)]


def settings_for(grants):
    # A fixture that means "sandbox on" says so: a missing sandbox.enabled reads as off, Claude Code's default.
    s = {"sandbox": {"enabled": True}}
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

    def as_user_settings(self):
        """Move the settings to ~/.claude/settings.json, where a rule's /x and a relative sandbox entry have the one
        anchor ~/.claude; at tmp/settings.json they are read against tmp and ~/.claude both."""
        (self.home / ".claude").mkdir(exist_ok=True)
        user = self.home / ".claude" / "settings.json"
        self.settings.rename(user)
        self.settings = user
        return self

    def env(self, env_extra=None, env_drop=()):
        # The mount tables are a fixture's own (empty unless a test writes one), so no mount of this machine is read.
        tables = self.tmp / "mounts"
        if not tables.exists():
            tables.write_text("")
        env = {**os.environ, "HOME": str(self.home), "PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
               "FLEET_RECORD": str(self.record), "FLEET_DEVEL_ROOT": str(self.record.parent),
               "FLEET_ROOT": str(self.record.parent), "FLEET_MOUNT_TABLES": str(tables), **(env_extra or {})}
        for k in ("SANDBOX_GRANTS_FILE",) + tuple(env_drop):
            env.pop(k, None)
        return env

    def argv(self, *extra):
        return ["check", "--grants", str(self.grants), "--settings", str(self.settings), "--managed-dir",
                str(self.managed), *extra]

    def check(self, *extra, tool=TOOL, env_extra=None, env_drop=(), timeout=None):
        return subprocess.run([sys.executable, str(tool), *self.argv(*extra)], env=self.env(env_extra, env_drop),
                              capture_output=True, text=True, timeout=timeout)


@pytest.mark.parametrize("entry", ["~/.local/state", "~/.local/state/dotfiles",
                                   "~/.local/state/dotfiles/nightly-audit"])
def test_a_session_grant_over_the_nightly_clone_is_reported(tmp_path, entry):
    # The nightly runs that clone's code outside the sandbox, so no session may write it.
    settings = settings_for(rows())
    settings["sandbox"]["filesystem"]["allowWrite"].append(entry)
    p = Machine(tmp_path, grants=rows(), settings=settings).check("--no-repos")
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert any("~/.local/state/dotfiles/nightly-audit" in x and entry in x for x in lines), p.stdout + p.stderr


def test_the_base_rows_grant_no_session_the_nightly_clone(tmp_path):
    p = Machine(tmp_path, grants=rows(), settings=settings_for(rows())).check("--no-repos")
    assert "nightly-audit" not in p.stdout, p.stdout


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


@pytest.mark.parametrize("value", ["~/.local/state/d", "~/.local/state/d/"])
def test_an_in_session_row_naming_a_kept_out_path_is_reported(tmp_path, value):
    grants = GRANTS + [row("e", "write", value)]
    m = Machine(tmp_path, grants=grants, settings=settings_for(grants))
    (m.home / ".local/state/d").mkdir()
    p = m.check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "~/.local/state/d (d)" in lines[0], p.stdout + p.stderr
    assert 'in-session row e "%s"' % value in lines[0], lines[0]


def test_an_in_session_row_naming_a_kept_out_path_is_reported_before_the_apply(tmp_path):
    grants = GRANTS + [row("e", "write", "~/.local/state/d")]
    m = Machine(tmp_path, grants=grants, settings=settings_for(GRANTS))
    p = m.check()
    assert p.returncode == 1 and "MISSING  write grant ~/.local/state/d" in p.stdout, p.stdout + p.stderr
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert 'in-session row e "~/.local/state/d"' in line, line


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


def test_a_kept_out_path_under_a_symlinked_parent_is_matched_through_the_parents_real_path(tmp_path):
    m = Machine(tmp_path)
    (m.home / ".local/state").rename(m.home / "real-state")
    (m.home / ".local/state").symlink_to(m.home / "real-state")
    assert not (m.home / ".local/state/d").exists()
    m.settings.write_text(json.dumps(settings_granting("~/real-state")))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout and "~/real-state" in p.stdout, p.stdout + p.stderr


def test_a_kept_out_path_under_a_symlinked_grandparent_is_matched_too(tmp_path):
    m = Machine(tmp_path)
    (m.home / ".local").rename(m.home / "real-local")
    (m.home / ".local").symlink_to(m.home / "real-local")
    m.settings.write_text(json.dumps(settings_granting("~/real-local/state/d/**")))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["~/.local/state/d/seat*", "~/.local/state/d/**/x", "~/.local/state/d/*",
                                   "~/.local/state/d/record.json", "~/.local/state/d/seat", "~/.local/state/d/s/**"])
def test_an_entry_inside_a_kept_out_folder_is_reported(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["~/.local/state/dd", "~/.local/state/dd/**", "~/.local/state/claude-*",
                                   "~/.local/state/d?", "~/.local/state/[ef]", "~/.local/state/{x,y}", "~/.local/share/**"])
def test_an_entry_that_cannot_match_the_row_path_is_not_reported(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["~/.local/state/?", "~/.local/state/[d]", "~/.local/state/[a-e]", "~/.local/state/{d,x}"])
def test_a_question_mark_bracket_or_brace_entry_that_matches_the_row_is_reported(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


def platform_check(m, folds, *extra):
    """M's check, run with the platform decision of fleet-canonicals' matcher (path_case_folds) fixed to FOLDS:
    True is macOS, whose file system ignores case by default, and False is Linux. The check has no platform
    decision of its own, so this is the only one faked."""
    w = m.tmp / ("check-folds-%s.py" % folds)
    w.write_text("import importlib.machinery, importlib.util, sys\nsys.dont_write_bytecode = True\n"
                 "loader = importlib.machinery.SourceFileLoader('sandbox_grants_platform', %r)\n"
                 "mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('sandbox_grants_platform', loader))\n"
                 "loader.exec_module(mod)\nload = mod.load_matcher\n"
                 "def faked():\n    fc = load()\n    fc.path_case_folds = lambda: %r\n    return fc\n"
                 "mod.load_matcher = faked\nsys.exit(mod.main(sys.argv[1:]))\n" % (str(TOOL), folds))
    return m.check(*extra, tool=w)


@pytest.mark.parametrize("entry", ["~/.local/state/D", "~/.LOCAL/state", "~/.local/State/*", "Edit(~/.local/STATE/d/**)"])
def test_on_macos_an_entry_that_differs_only_in_case_from_a_kept_out_path_is_reported(tmp_path, entry):
    m = Machine(tmp_path, settings=with_permissions(allow=[entry]) if entry.startswith("Edit(") else settings_granting(entry))
    p = platform_check(m, True)
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "~/.local/state/d (d)" in lines[0], p.stdout + p.stderr
    assert json.dumps(entry) in lines[0], lines[0]
    p = platform_check(m, False)
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_on_macos_a_deny_that_differs_in_case_from_the_kept_out_path_clears_nothing(tmp_path):
    # Whether a deny covers the path is compared by exact case, so the fold can only add lines.
    s = with_permissions(allow_write=["~/.local/state"], deny_write=["~/.local/STATE/d"])
    s["permissions"] = {"deny": ["Edit(~/.local/STATE/d)"]}
    m = Machine(tmp_path, settings=s)
    for folds in (True, False):
        p = platform_check(m, folds)
        assert p.returncode == 1 and "EXPOSED  ~/.local/state/d (d)" in p.stdout, (folds, p.stdout + p.stderr)


# --- the sources the check reads: Edit rules, added directories, relative entries, denyWrite ----------

def with_permissions(grants=GRANTS, allow=(), dirs=(), deny_write=(), allow_write=()):
    s = settings_for(grants)
    s["sandbox"]["filesystem"]["allowWrite"].extend(allow_write)
    if deny_write:
        s["sandbox"]["filesystem"]["denyWrite"] = list(deny_write)
    if allow or dirs:
        s["permissions"] = {"allow": list(allow), "additionalDirectories": list(dirs)}
    return s


@pytest.mark.parametrize("allow,dirs", [
    (["Edit(~/.local/state/**)"], []),
    (["Edit(~/.local/state/d)"], []),
    (["Edit(//HOME/.local/state/d/**)"], []),
    ([], ["~/.local/state"]),
    ([], ["//HOME/.local/state/d"]),
], ids=["edit-glob", "edit-literal", "edit-double-slash", "dir-tilde", "dir-absolute"])
def test_an_edit_allow_rule_or_an_added_directory_over_a_kept_out_path_is_reported(tmp_path, allow, dirs):
    m = Machine(tmp_path)
    fix = lambda xs: [x.replace("HOME", str(m.home)[1:]) for x in xs]  # noqa: E731
    m.settings.write_text(json.dumps(with_permissions(allow=fix(allow), dirs=fix(dirs))))
    p = m.check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "~/.local/state/d" in lines[0], p.stdout + p.stderr


# `/x` in a file-tool rule is relative to the settings source: in the user settings it is ~/.claude/x (Claude
# Code's permissions page), and the check reads only the user settings, so it resolves the rule there. K is a
# kept-out path under ~/.claude for these cases.
CLAUDE_KEPT = GRANTS + [row("k", "write", "~/.claude/k", False, True)]


def one_slash_settings(allow, deny=()):
    s = with_permissions(grants=CLAUDE_KEPT, allow=allow)
    if deny:
        s["permissions"]["deny"] = list(deny)
    return s


@pytest.mark.parametrize("rule,resolved", [("Edit(/k)", "~/.claude/k"), ("Write(/k/**)", "~/.claude/k/**"),
                                           ("MultiEdit(/k/x)", "~/.claude/k/x"), ("NotebookEdit(/*)", "~/.claude/*")],
                         ids=["edit", "write", "multiedit", "notebookedit"])
def test_a_one_slash_rule_in_the_user_settings_is_read_under_the_claude_folder(tmp_path, rule, resolved):
    p = Machine(tmp_path, grants=CLAUDE_KEPT, settings=one_slash_settings([rule])).as_user_settings().check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/.claude/k (k)"), p.stdout + p.stderr
    assert "permissions.allow %s (resolves to %s)" % (json.dumps(rule), resolved) in lines[0], lines[0]
    assert "cannot be resolved" not in lines[0] and "delete the permissions.allow rule" in lines[0], lines[0]


@pytest.mark.parametrize("deny", ["Edit(/k)", "Edit(~/.claude/k)", "Edit(//HOME/.claude/k/**)"])
def test_a_one_slash_rule_under_a_covering_edit_deny_is_cleared(tmp_path, deny):
    m = Machine(tmp_path, grants=CLAUDE_KEPT)
    m.settings.write_text(json.dumps(one_slash_settings(["Edit(/k)"], [deny.replace("HOME", str(m.home)[1:])])))
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("rule", ["Edit(/home/.local/state/d)", "Edit(/elsewhere/**)", "Write(/x/**)", "MultiEdit(/docs)",
                                  "NotebookEdit(/a.ipynb)"], ids=["edit-root-relative", "edit-elsewhere", "write", "multiedit",
                                                                  "notebookedit"])
def test_a_one_slash_rule_that_reaches_no_kept_out_path_is_not_reported(tmp_path, rule):
    # Each resolves under ~/.claude, away from ~/.local/state/d: /home/.local/state/d is ~/.claude/home/.local/state/d.
    p = Machine(tmp_path, settings=with_permissions(allow=[rule])).as_user_settings().check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_the_texts_state_the_one_slash_reading_as_settled():
    for path in (TOOL, REPO / "docs" / "reference" / "sandbox-grants.md"):
        text = " ".join(path.read_text().split())
        for unsettled in ("neither is confirmed", "not been confirmed", "not confirmed", "by one reading"):
            assert unsettled not in text, (path.name, unsettled)
        assert "~/.claude/x" in text, path.name


def test_an_edit_deny_with_one_leading_slash_covers_only_under_the_claude_folder(tmp_path):
    s = with_permissions(allow=["Edit(~/.local/state/**)"])
    s["permissions"]["deny"] = ["Edit(/home/.local/state/d)"]  # ~/.claude/home/.local/state/d, not the kept-out path
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# Every file tool's allow rule is a write root, as fleet-canonicals' FILE_TOOLS has it.
@pytest.mark.parametrize("rule", ["Write(~/.local/state/**)", "MultiEdit(~/.local/state/d)", "NotebookEdit(//HOME/.local/state/d/**)",
                                  "Write(~/.local/state/d/x)"])
def test_a_write_multiedit_or_notebookedit_allow_rule_is_a_write_root(tmp_path, rule):
    m = Machine(tmp_path)
    rule = rule.replace("HOME", str(m.home)[1:])
    m.settings.write_text(json.dumps(with_permissions(allow=[rule])))
    p = m.check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "~/.local/state/d (d)" in lines[0], p.stdout + p.stderr
    assert json.dumps(rule) in lines[0] and "delete the permissions.allow rule" in lines[0], lines[0]


@pytest.mark.parametrize("rule", ["Write", "MultiEdit", "NotebookEdit", "Write()"])
def test_a_bare_file_tool_allow_rule_allows_every_path(tmp_path, rule):
    p = Machine(tmp_path, settings=with_permissions(allow=[rule])).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "permissions.allow %s" % rule in lines[0] and "allows every path" in lines[0], lines[0]


def test_a_file_tool_rule_written_relative_is_unresolved(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Write(./notes/**)"])).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "Write(./notes/**)" in line and "working directory" in line, line


@pytest.mark.parametrize("entry", ["../HOMEBASE/home/.local/state", "home/.local/state/d", "./home/.local/state/d/**",
                                   "home/.local/st*"])
def test_a_relative_sandbox_entry_is_read_against_the_settings_files_root(tmp_path, entry):
    m = Machine(tmp_path)
    m.settings.write_text(json.dumps(settings_granting(entry.replace("HOMEBASE", tmp_path.name))))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["", "  "])
def test_an_empty_allow_write_entry_is_not_reported(tmp_path, entry):
    p = Machine(tmp_path, settings=settings_granting(entry)).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_an_allow_write_entry_that_is_not_a_string_is_still_reported(tmp_path):
    p = Machine(tmp_path, settings=settings_granting(7)).check()
    assert p.returncode == 1 and "is not a path string" in p.stdout, p.stdout + p.stderr


def test_a_relative_sandbox_entry_that_lands_elsewhere_is_not_reported(tmp_path):
    p = Machine(tmp_path, settings=settings_granting("../elsewhere", "work/.local/state")).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("allow,dirs", [(["Edit(*.md)"], []), (["Edit(./notes/**)"], []), (["Edit(docs)"], []),
                                        (["Edit"], []), ([], ["relative/dir"])])
def test_a_form_that_cannot_be_resolved_is_a_finding_that_says_so(tmp_path, allow, dirs):
    m = Machine(tmp_path)
    m.settings.write_text(json.dumps(with_permissions(allow=allow, dirs=dirs)))
    p = m.check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "cannot be resolved" in lines[0], p.stdout + p.stderr


def test_an_edit_rule_for_another_tool_or_a_deny_is_not_read_as_a_grant(tmp_path):
    s = settings_for(GRANTS)
    s["permissions"] = {"allow": ["Read(*.md)", "Bash(ls:*)"], "deny": ["Edit(~/.local/state/**)"]}
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A sandbox denyWrite clears allowWrite hits only: Claude Code merges an Edit(...) deny into denyWrite, but
# an Edit allow rule or an added directory reaches the path through the file tools too.
ALL_SOURCES = dict(allow_write=["~/.local/state"], allow=["Edit(~/.local/state/**)"], dirs=["~/.local/state"])


@pytest.mark.parametrize("deny", [["~/.local/state/d"], ["~/.local/state/d/**"], ["~/.local/state"], ["//HOME/.local/state/d"],
                                  ["../.local/state/d"]])
def test_a_literal_deny_write_over_the_kept_out_path_clears_an_allow_write_entry(tmp_path, deny):
    # In the user settings a relative entry has the one anchor ~/.claude, so ../.local/state/d is the kept-out path.
    m = Machine(tmp_path).as_user_settings()
    deny = [x.replace("HOME", str(m.home)[1:]) for x in deny]
    m.settings.write_text(json.dumps(with_permissions(allow_write=["~/.local/state"], deny_write=deny)))
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("kw,source", [(dict(allow=["Edit(~/.local/state/**)"]), "permissions.allow"),
                                       (dict(dirs=["~/.local/state"]), "permissions.additionalDirectories")])
@pytest.mark.parametrize("deny", [["~/.local/state/d"], ["~/.local/state/d/**"], ["~/.local/state"]])
def test_a_deny_write_does_not_clear_an_edit_rule_or_an_added_directory(tmp_path, kw, source, deny):
    p = Machine(tmp_path, settings=with_permissions(deny_write=deny, **kw)).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and source in lines[0], p.stdout + p.stderr


def test_a_deny_write_clears_the_allow_write_hit_but_not_the_edit_rule_beside_it(tmp_path):
    s = with_permissions(deny_write=["~/.local/state/d"], **ALL_SOURCES)
    p = Machine(tmp_path, settings=s).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "permissions.allow" in line and "permissions.additionalDirectories" in line, line
    assert "sandbox.filesystem.allowWrite" not in line, line


def test_a_deny_write_does_not_hide_an_unresolved_form(tmp_path):
    s = with_permissions(allow=["Edit(*.md)"], deny_write=["~/.local/state/d"])
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "cannot be resolved" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("deny", ["Edit(~/.local/state/d)", "Edit(~/.local/state/d/**)", "Edit(//HOME/.local/state/d/**)",
                                  "Edit(//HOME/.local/state/d)", "Edit(~/.local/state)", "Edit(~/.local/state/**)"])
def test_an_edit_deny_over_the_kept_out_path_clears_every_source(tmp_path, deny):
    m = Machine(tmp_path)
    s = with_permissions(allow=["Edit(~/.local/state/**)", "Edit"], **{k: v for k, v in ALL_SOURCES.items() if k != "allow"})
    s["permissions"]["deny"] = [deny.replace("HOME", str(m.home)[1:])]
    m.settings.write_text(json.dumps(s))
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("deny", ["Edit(~/.local/state/d/sub)", "Edit(~/.local/state/d/*)", "Edit(~/.local/state/d*)",
                                  "Edit(~/.local/state/{d,x})", "Edit(~/.local/state/x)", "Read(~/.local/state/d)"])
def test_an_edit_deny_that_does_not_cover_the_whole_path_clears_nothing(tmp_path, deny):
    s = with_permissions(allow=["Edit(~/.local/state/**)"])
    s["permissions"]["deny"] = [deny]
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# A bare Edit deny covers every path, and Edit(docs) or Edit(./x) a path the check cannot place; none is read as a
# deny over the kept-out path, so each clears nothing (an over-report, never a hidden hit).
@pytest.mark.parametrize("deny", ["Edit", "Edit(docs)", "Edit(./x)", "Write(~/.local/state/d)"])
def test_an_edit_deny_the_check_cannot_place_or_another_tools_deny_clears_nothing(tmp_path, deny):
    s = with_permissions(allow=["Edit(~/.local/state/**)"])
    s["permissions"]["deny"] = [deny]
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("deny", [["~/.local/state/d/sub"], ["~/.local/state/d/*"], ["~/.local/state/x"], ["~/.local/state/d?"],
                                  ["~/.local/state/d*"], ["~/.local/state/{d,x}"], ["~/.local/state/?"], ["~/.local/state/[d]"],
                                  ["~/.local/state/**/d"]])
def test_a_deny_write_that_is_not_a_literal_path_or_covers_less_than_the_path_clears_nothing(tmp_path, deny):
    p = Machine(tmp_path, settings=with_permissions(allow_write=["~/.local/state"], deny_write=deny)).check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# A deny clears a hit only from an entry equal to the deny or broader than it. An entry strictly inside the deny
# stays a hit: if Claude Code honors an allow inside a deny for writes, that entry opens the path. This is the
# worst-case reading, so it adds no miss beyond those the tool's LIMITS name.
@pytest.mark.parametrize("kw,deny", [
    (dict(allow_write=["~/.local/state/d/sub"], deny_write=["~/.local/state/d"]), None),
    (dict(allow_write=["~/.local/state/d"], deny_write=["~/.local/state"]), None),
    (dict(allow_write=["~/.local/state/d/*"], deny_write=["~/.local/state/d/**"]), None),
    (dict(allow_write=["~/.local/state/d"]), "Edit(~/.local/state)"),
    (dict(allow=["Edit(~/.local/state/d/**)"]), "Edit(~/.local/state)"),
    (dict(allow=["Write(~/.local/state/d/x)"]), "Edit(~/.local/state/d)"),
    (dict(dirs=["~/.local/state/d"]), "Edit(~/.local/state/**)"),
], ids=["allow-write-below-the-path", "allow-write-at-the-path-below-the-deny", "allow-write-glob", "allow-write-edit-deny",
        "edit-allow", "write-allow", "added-directory"])
def test_a_deny_does_not_clear_an_entry_strictly_inside_it(tmp_path, kw, deny):
    s = with_permissions(**kw)
    if deny:
        s.setdefault("permissions", {})["deny"] = [deny]
    p = Machine(tmp_path, settings=s).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and "~/.local/state/d (d)" in lines[0], p.stdout + p.stderr


@pytest.mark.parametrize("kw,deny", [
    (dict(allow_write=["~/.local/state/d"], deny_write=["~/.local/state/d"]), None),
    (dict(allow_write=["~/.local/state/**"], deny_write=["~/.local/state/d"]), None),
    (dict(allow=["Edit(~/.local/state/d/**)"]), "Edit(~/.local/state/d)"),
    (dict(allow=["Edit"]), "Edit(~/.local/state/d)"),
    (dict(dirs=["~/.local"]), "Edit(~/.local/state/d/**)"),
], ids=["equal", "broader-glob", "edit-equal", "bare-edit", "added-directory-broader"])
def test_a_deny_clears_an_entry_equal_to_it_or_broader(tmp_path, kw, deny):
    s = with_permissions(**kw)
    if deny:
        s.setdefault("permissions", {})["deny"] = [deny]
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_an_in_session_row_strictly_inside_a_deny_write_stays_a_hit(tmp_path):
    grants = GRANTS + [row("e", "write", "~/.local/state/d/x")]
    s = settings_for(grants)
    s["sandbox"]["filesystem"]["denyWrite"] = ["~/.local/state/d"]
    p = Machine(tmp_path, grants=grants, settings=s).check()
    line = next((x for x in p.stdout.splitlines() if x.startswith("EXPOSED")), "")
    assert 'in-session row e "~/.local/state/d/x"' in line, p.stdout + p.stderr


# Against an allowWrite hit a deny is read as the sandbox reads it, through symlinks; against a file-tool hit only
# as written, since a write may be requested by either name of the path, so there it does not clear.
@pytest.mark.parametrize("kind,clears", [("denyWrite", True), ("edit-deny-allow-write", True), ("edit-deny", False)])
def test_a_deny_written_through_the_real_path_of_a_symlinked_parent_clears_only_for_the_sandbox(tmp_path, kind, clears):
    m = Machine(tmp_path)
    (m.home / ".local/state").rename(m.home / "real-state")
    (m.home / ".local/state").symlink_to(m.home / "real-state")
    real = "/" + str(m.home / "real-state" / "d")
    if kind == "denyWrite":
        s = with_permissions(allow_write=["~/.local/state"], deny_write=[real])
    else:
        s = with_permissions(**({"allow": ["Edit(~/.local/state/**)"]} if kind == "edit-deny" else {"allow_write": ["~/.local/state"]}))
        s.setdefault("permissions", {})["deny"] = ["Edit(%s)" % real]
    m.settings.write_text(json.dumps(s))
    p = m.check()
    if clears:
        assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr
    else:
        lines = exposed_lines(p)
        assert p.returncode == 1 and len(lines) == 1 and 'permissions.allow "Edit(~/.local/state/**)"' in lines[0], p.stdout + p.stderr


# A glob entry is cleared only when no match of it that reaches the kept-out path lies strictly inside the deny.
# Kept out: ~/.local/state/d/data, under a deny of ~/.local/state/d; or the deny's own path, ~/.local/state/d.
DEEP = [row("a", "write", "~/.local/state/a"), row("d", "write", "~/.local/state/d/data", False, True)]


def deep_settings(grants=DEEP, allow=(), allow_write=(), deny_write=(), deny=(), dirs=()):
    s = with_permissions(grants=grants, allow=allow, allow_write=allow_write, deny_write=deny_write, dirs=dirs)
    if deny:
        s.setdefault("permissions", {})["deny"] = list(deny)
    return s


@pytest.mark.parametrize("grants,kw", [
    (DEEP, dict(allow=["Edit(~/.local/state/{d,d/data})"], deny=["Edit(~/.local/state/d)"])),
    (DEEP, dict(allow=["Edit(~/.local/state/**/*)"], deny=["Edit(~/.local/state/d)"])),
    (DEEP, dict(allow=["Edit(~/.local/state/**/d*)"], deny=["Edit(~/.local/state/d)"])),
    (DEEP, dict(allow_write=["~/.local/state/{d,d/data}"], deny_write=["~/.local/state/d"])),
    (DEEP, dict(allow=["Edit(~/.local/state/d/*)"], deny=["Edit(~/.local/state/d)"])),
    (GRANTS, dict(allow=["Edit(~/.local/state/{d,d/x})"], deny=["Edit(~/.local/state/d)"])),
], ids=["brace-alternative-inside", "mid-path-double-star", "mid-path-double-star-prefix", "allow-write-brace",
        "star-below-the-deny", "brace-at-the-deny"])
def test_a_glob_with_a_match_strictly_inside_the_deny_stays_a_hit(tmp_path, grants, kw):
    p = Machine(tmp_path, grants=grants, settings=deep_settings(grants=grants, **kw)).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr


@pytest.mark.parametrize("grants,entry", [(DEEP, "~/.local/state/*"), (DEEP, "~/.local/state/**"), (GRANTS, "~/.local/state/*"),
                                          (GRANTS, "~/.local/state/**"), (DEEP, "~/.local/state/{d,d/other}"),
                                          (DEEP, "~/.local/state/{d/**,x}"), (DEEP, "~/.local/*")],
                         ids=["star", "double-star", "star-at-the-deny", "double-star-at-the-deny", "brace-alternative-elsewhere",
                              "brace-subtree", "star-above"])
@pytest.mark.parametrize("source", ["edit", "allow-write"])
def test_a_glob_whose_reaching_matches_are_at_or_above_the_deny_is_cleared(tmp_path, grants, entry, source):
    if source == "edit":
        s = deep_settings(grants=grants, allow=["Edit(%s)" % entry], deny=["Edit(~/.local/state/d)"])
    else:
        s = deep_settings(grants=grants, allow_write=[entry], deny_write=["~/.local/state/d"])
    p = Machine(tmp_path, grants=grants, settings=s).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# An entry is resolved through the real path of its deepest existing parent, as a kept-out path is, so a
# symlinked folder in the entry is followed before the folder under it exists.
@pytest.mark.parametrize("kw", [dict(allow=["Edit(~/lnk/d/**)"]), dict(allow_write=["~/lnk/d"])], ids=["edit", "allow-write"])
def test_an_entry_through_a_symlink_is_resolved_before_its_folder_exists(tmp_path, kw):
    m = Machine(tmp_path)
    (m.home / "lnk").symlink_to(m.home / ".local/state")
    assert not (m.home / ".local/state/d").exists()
    m.settings.write_text(json.dumps(with_permissions(**kw)))
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# A deny clears an entry only when the entry is at or above it both as written and resolved: ~/a/b/up is ~/a,
# so the entry ~/a/b, above the deny as written, lies strictly inside it once resolved.
def test_an_entry_inside_the_deny_once_resolved_stays_a_hit(tmp_path):
    grants = [row("a", "write", "~/.local/state/a"), row("r", "write", "~/a/b/rec", False, True)]
    m = Machine(tmp_path, grants=grants, settings=deep_settings(grants=grants, allow=["Edit(~/a/b)"], deny=["Edit(~/a/b/up)"]))
    (m.home / "a/b").mkdir(parents=True)
    (m.home / "a/b/up").symlink_to(m.home / "a")
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# A deny covers a kept-out path only when it covers the path's real path: a deny of ~/x does not cover ~/x/link/data
# when ~/x/link leads to ~/elsewhere, since a write through the link lands outside the deny.
@pytest.mark.parametrize("kind", ["edit-deny", "denyWrite"])
def test_a_deny_that_covers_the_path_only_by_a_symlinked_name_clears_nothing(tmp_path, kind):
    grants = [row("a", "write", "~/.local/state/a"), row("r", "write", "~/x/link/data", False, True)]
    if kind == "edit-deny":
        s = deep_settings(grants=grants, allow=["Edit(~/*)"], deny=["Edit(~/x)"])
    else:
        s = deep_settings(grants=grants, allow_write=["~/*"], deny_write=["~/x"])
    m = Machine(tmp_path, grants=grants, settings=s)
    (m.home / "x").mkdir()
    (m.home / "elsewhere").mkdir()
    (m.home / "x/link").symlink_to(m.home / "elsewhere")
    p = m.check()
    assert p.returncode == 1 and "EXPOSED" in p.stdout, p.stdout + p.stderr


# An in-session row of the base's data is an allowWrite entry once applied, so a denyWrite equal to it or under it
# clears it; one strictly inside the deny stays a hit (test_an_in_session_row_strictly_inside_a_deny_write_stays_a_hit).
@pytest.mark.parametrize("value", ["~/.local/state/d", "~/.local/state"])
def test_an_in_session_row_equal_to_or_broader_than_a_deny_write_is_cleared(tmp_path, value):
    grants = GRANTS + [row("e", "write", value)]
    s = settings_for(grants)
    s["sandbox"]["filesystem"]["denyWrite"] = ["~/.local/state/d"]
    m = Machine(tmp_path, grants=grants, settings=s)
    (m.home / ".local/state/d").mkdir()
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_an_added_directory_that_is_not_a_string_is_reported_as_invalid(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(dirs=[7])).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "permissions.additionalDirectories 7" in line and "is not a path string" in line, line
    assert "working directory" not in line, line


def test_a_row_is_reported_once_with_every_entry_that_covers_it(tmp_path):
    s = with_permissions(allow_write=["~/.local/state", "~/.local/state/d"], allow=["Edit(~/.local/state/**)"], dirs=["~/.local"])
    p = Machine(tmp_path, settings=s).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1, p.stdout
    for part in ('sandbox.filesystem.allowWrite "~/.local/state"', 'allowWrite "~/.local/state/d"', "permissions.allow",
                 "permissions.additionalDirectories"):
        assert part in lines[0], lines[0]


def test_the_exposed_line_for_an_allow_write_entry_says_where_it_is_changed(tmp_path):
    p = Machine(tmp_path, settings=settings_granting("~/.local/state")).as_user_settings().check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "settings fragment" in line and "sandbox-grants.toml" in line and "overwrites" in line, line
    assert "delete the permissions.allow rule" not in line, line


def test_the_exposed_line_for_a_permissions_allow_rule_says_to_delete_it_from_the_live_file(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(~/.local/state/**)"])).as_user_settings().check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "delete the permissions.allow rule" in line and "only appends" in line, line
    assert "overwrites" not in line, line


def test_the_exposed_line_for_both_kinds_gives_both_remedies(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(~/.local/state/**)"], allow_write=["~/.local/state"])).as_user_settings().check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "delete the permissions.allow rule" in line and "overwrites" in line, line


def test_the_exposed_line_agrees_in_number_with_the_entries_it_names(tmp_path):
    (tmp_path / "one").mkdir()
    one = Machine(tmp_path / "one", settings=settings_granting("~/.local/state"))
    line = next(x for x in one.check().stdout.splitlines() if x.startswith("EXPOSED"))
    assert "which reaches it" in line, line
    (tmp_path / "two").mkdir()
    two = Machine(tmp_path / "two", settings=settings_granting("~/.local/state", "~/.local/state/d"))
    line = next(x for x in two.check().stdout.splitlines() if x.startswith("EXPOSED"))
    assert "which reach it" in line and "which reaches it" not in line, line


def test_the_clean_report_says_which_sources_were_read_and_which_were_not(tmp_path):
    p = Machine(tmp_path).as_user_settings().check()
    assert p.returncode == 0, p.stdout + p.stderr
    for part in ("checked in the user settings ~/.claude/settings.json", "permissions.additionalDirectories", "not read",
                 "managed settings", "composed launch settings", "repository root", "--add-dir", "working directory"):
        assert part in p.stdout, p.stdout


def flat(text):
    return " ".join(text.split())


def test_the_not_read_lists_name_the_keys_that_run_a_command_outside_the_sandbox(tmp_path):
    note = next(x for x in Machine(tmp_path).check().stdout.splitlines() if "kept-out path(s)" in x)
    helptext = flat(subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True).stdout)
    doc = flat((REPO / "docs" / "reference" / "sandbox-grants.md").read_text())
    for where, text, mark in (("note", note, "not read:"), ("--help", helptext, "NOT READ:"), ("doc", doc, "What it does not read:")):
        assert mark in text, (where, text)
        tail = text[text.index(mark):][:700]
        for key in ("sandbox.excludedCommands", "sandbox.allowUnsandboxedCommands"):
            assert key in tail, (where, key, tail)


# --- the texts that describe the check -------------------------------------------------------------------

def test_the_tooling_reference_gives_the_exit_status_as_the_tool_does():
    line = next(x for x in (REPO / source_path("dot_claude") / "tooling-reference.md").read_text().splitlines() if x.startswith("`sandbox-grants`"))
    assert "exit 0 clean" not in line, line
    assert "exit 0 nothing to report in what it reads" in line, line


# --- a missing or broken matcher -------------------------------------------------------------------------

def lone_tool(tmp_path, matcher_text=None):
    """A copy of the tool in a folder of its own, beside a planted fleet-canonicals (or none), and a PATH
    with no fleet-canonicals on it."""
    d = tmp_path / "lone"
    d.mkdir()
    shutil.copy(TOOL, d / "sandbox-grants")
    if matcher_text is not None:
        (d / "fleet-canonicals").write_text(matcher_text)
    return d / "sandbox-grants"


@pytest.mark.parametrize("matcher", [None, "def broken(:\n", "raise SystemExit(3)\n", "GLOB_CHARS = '*'\n"],
                         ids=["missing", "syntax-error", "exits", "lacks-the-matcher"])
def test_a_missing_or_broken_matcher_still_prints_missing_lines_and_says_the_exposed_check_did_not_run(tmp_path, matcher):
    s = settings_for(GRANTS)
    s["sandbox"]["network"]["allowedDomains"] = []
    m = Machine(tmp_path, settings=s)
    tool = lone_tool(tmp_path, matcher)
    env = {**os.environ, "HOME": str(m.home), "PATH": "%s:/usr/bin:/bin" % m.bin, "FLEET_RECORD": str(m.record)}
    p = subprocess.run([sys.executable, str(tool), "check", "--grants", str(m.grants), "--settings", str(m.settings),
                        "--managed-dir", str(m.managed)], env=env, capture_output=True, text=True)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "MISSING  host grant c.test:443" in p.stdout, p.stdout + p.stderr
    assert "kept-out check could not run" in p.stderr and "fleet-canonicals" in p.stderr, p.stderr


def test_loading_the_matcher_writes_no_bytecode_beside_the_tool(tmp_path):
    m = Machine(tmp_path)
    tool = lone_tool(tmp_path, (BIN / "executable_fleet-canonicals").read_text())
    env = {**os.environ, "HOME": str(m.home), "PATH": "%s:/usr/bin:/bin" % m.bin, "FLEET_RECORD": str(m.record)}
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    p = subprocess.run([sys.executable, str(tool), "check", "--grants", str(m.grants), "--settings", str(m.settings),
                        "--managed-dir", str(m.managed)], env=env, capture_output=True, text=True)
    assert p.returncode == 0 and "kept-out path(s) (1) checked" in p.stdout, p.stdout + p.stderr
    assert not (tool.parent / "__pycache__").exists(), sorted(x.name for x in tool.parent.iterdir())


# --- the unresolved forms, the keys that open every path, the same path in two rows ---------------------

def test_an_unresolved_line_names_the_rule_where_it_lives_and_the_remedy(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(*.md)"])).as_user_settings().check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "permissions.allow Edit(*.md) in the user settings ~/.claude/settings.json" in line and "~/" in line, line
    assert "~/.local/state/d" in line and "a deny clears only an entry equal to it or broader" in line, line


@pytest.mark.parametrize("kw,says,not_says", [
    (dict(allow=["Edit"]), ["an Edit(...) deny over every kept-out path drops it", "narrow it"], ["unplaced"]),
    (dict(allow=["Write()"]), ["an Edit(...) deny over every kept-out path drops it", "narrow it"], ["unplaced"]),
    (dict(dirs=[7]), ["remove it", "path string"], ["unplaced", "deny over every kept-out path"]),
    (dict(allow=["Edit(docs/**)"]), ["write it as a ~/ or // path", "unplaced"], ["deny over every kept-out path"]),
], ids=["bare-edit", "bare-write", "not-a-string", "working-directory"])
def test_the_remedy_of_an_unresolved_line_fits_its_case(tmp_path, kw, says, not_says):
    line = next(x for x in Machine(tmp_path, settings=with_permissions(**kw)).check().stdout.splitlines()
                if x.startswith("EXPOSED"))
    for part in says:
        assert part in line, (part, line)
    for part in not_says:
        assert part not in line, (part, line)


@pytest.mark.parametrize("arg", ["Edit(~root/x)", "Edit(~jo/.local/state/d)"])
def test_another_users_home_is_unresolved_for_its_own_reason(tmp_path, arg):
    p = Machine(tmp_path, settings=with_permissions(allow=[arg])).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "another user's home" in line and "working directory" not in line, line


def test_an_unresolved_form_is_not_reported_where_no_row_is_kept_out(tmp_path):
    grants = [r for r in GRANTS if not r.get("keptOut")]
    p = Machine(tmp_path, grants=grants, settings=with_permissions(grants=grants, allow=["Edit(*.md)"], dirs=["rel"])).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_an_unresolved_form_is_reported_once_however_many_rows_are_kept_out(tmp_path):
    grants = GRANTS + [row("g", "write", "~/.local/state/g", False, True)]
    p = Machine(tmp_path, grants=grants, settings=with_permissions(grants=grants, allow=["Edit(*.md)"])).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert len(lines) == 1 and "~/.local/state/d" in lines[0] and "~/.local/state/g" in lines[0], p.stdout


# An unresolved form's place is unknown, so it may lie inside a deny; a deny clears only an entry equal to it or
# broader, so no deny drops one (the worst-case reading). A bare rule allows every path, so it is broader than any
# deny and one that covers every kept-out path drops it.
@pytest.mark.parametrize("kw", [dict(allow_write=["~root/x"], deny_write=["~/.local/state/d"]),
                                dict(allow=["Edit(~root/x)"], deny_write=["~/.local/state/d"])], ids=["allow-write", "edit"])
def test_a_deny_write_does_not_drop_an_unresolved_form(tmp_path, kw):
    p = Machine(tmp_path, settings=with_permissions(**kw)).check()
    assert p.returncode == 1 and "another user's home" in p.stdout, p.stdout + p.stderr


def test_an_edit_deny_over_every_kept_out_row_does_not_drop_an_unresolved_form(tmp_path):
    s = with_permissions(allow=["Edit(*.md)"])
    s["permissions"]["deny"] = ["Edit(~/.local/state/d/**)"]
    p = Machine(tmp_path, settings=s).check()
    assert p.returncode == 1 and "permissions.allow Edit(*.md)" in p.stdout, p.stdout


@pytest.mark.parametrize("rule", ["Edit", "Write()"])
def test_a_bare_rule_is_dropped_by_an_edit_deny_over_every_kept_out_row_and_kept_for_a_row_it_does_not_clear(tmp_path, rule):
    (tmp_path / "one").mkdir()
    s = with_permissions(allow=[rule])
    s["permissions"]["deny"] = ["Edit(~/.local/state/d)"]
    p = Machine(tmp_path / "one", settings=s).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout
    (tmp_path / "two").mkdir()
    grants = GRANTS + [row("g", "write", "~/.local/state/g", False, True)]
    s = with_permissions(grants=grants, allow=[rule])
    s["permissions"]["deny"] = ["Edit(~/.local/state/d)"]
    p = Machine(tmp_path / "two", grants=grants, settings=s).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert len(lines) == 1 and "~/.local/state/g" in lines[0] and "~/.local/state/d" not in lines[0], p.stdout


def with_keys(grants, keys):
    s = settings_for(grants)
    for k, v in keys.items():
        for k2, v2 in v.items():
            if isinstance(v2, dict):
                s.setdefault(k, {}).setdefault(k2, {}).update(v2)
            else:
                s.setdefault(k, {})[k2] = v2
    return s


@pytest.mark.parametrize("keys,named", [
    ({"sandbox": {"filesystem": {"default": "allow"}}}, "sandbox.filesystem.default"),
    ({"sandbox": {"filesystem": {"disabled": True}}}, "sandbox.filesystem.disabled"),
    ({"sandbox": {"enabled": False}}, "sandbox.enabled"),
    ({"permissions": {"defaultMode": "bypassPermissions"}}, "permissions.defaultMode"),
])
def test_a_key_that_opens_every_path_is_its_own_exposed_line(tmp_path, keys, named):
    p = Machine(tmp_path, settings=with_keys(GRANTS, keys)).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1 and named in lines[0] and "~/.local/state/d" in lines[0], p.stdout + p.stderr


@pytest.mark.parametrize("keys", [{"sandbox": {"filesystem": {"default": "deny"}}}, {"sandbox": {"enabled": True}},
                                  {"sandbox": {"filesystem": {"disabled": False}}},
                                  {"permissions": {"defaultMode": "acceptEdits"}}])
def test_a_key_at_a_safe_value_is_not_reported(tmp_path, keys):
    p = Machine(tmp_path, settings=with_keys(GRANTS, keys)).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_the_keys_that_open_every_path_are_not_reported_where_no_row_is_kept_out(tmp_path):
    grants = [r for r in GRANTS if not r.get("keptOut")]
    s = settings_for(grants)
    s["sandbox"]["enabled"] = False
    s["permissions"] = {"defaultMode": "bypassPermissions"}
    p = Machine(tmp_path, grants=grants, settings=s).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def without_enabled(grants=GRANTS):
    s = settings_for(grants)
    del s["sandbox"]["enabled"]
    return s


def managed(m, rel, data):
    f = m.managed / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data))
    return f


def exposed_lines(p):
    return [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]


@pytest.mark.parametrize("value", ["missing", None], ids=["missing", "null"])
def test_sandbox_enabled_not_set_in_the_user_settings_is_exposed(tmp_path, value):
    s = without_enabled()
    if value != "missing":
        s["sandbox"]["enabled"] = value
    p = Machine(tmp_path, settings=s).check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is not set" in lines[0] and "Claude Code's default is off" in lines[0], lines[0]
    assert "~/.local/state/d" in lines[0] and lines[0].endswith("set sandbox.enabled to true"), lines[0]


@pytest.mark.parametrize("value", ["false", "true", 0, 1, []], ids=["quoted-false", "quoted-true", "zero", "one", "a-list"])
def test_sandbox_enabled_set_to_a_non_boolean_in_the_user_settings_says_it_is_set(tmp_path, value):
    s = without_enabled()
    s["sandbox"]["enabled"] = value
    m = Machine(tmp_path, settings=s).as_user_settings()
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "not set" not in lines[0], lines[0]
    assert ("sandbox.enabled is set in the user settings ~/.claude/settings.json, but to %s, which is not a boolean"
            % json.dumps(value)) in lines[0], lines[0]
    assert "Claude Code's default is off" in lines[0] and lines[0].endswith("set sandbox.enabled to true"), lines[0]


def test_sandbox_enabled_not_set_is_not_reported_where_no_row_is_kept_out(tmp_path):
    grants = [r for r in GRANTS if not r.get("keptOut")]
    p = Machine(tmp_path, grants=grants, settings=without_enabled(grants)).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


UNSEEN = "this check cannot see server-managed settings or a macOS profile"


def test_a_managed_sandbox_enabled_true_with_a_user_true_gives_no_line(tmp_path):
    m = Machine(tmp_path)  # the user settings say true
    managed(m, "managed-settings.json", {"sandbox": {"enabled": True}})
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("user", ["missing", False, "true", 1], ids=["user-missing", "user-false", "user-quoted", "user-number"])
@pytest.mark.parametrize("value", [True, "true"], ids=["boolean", "quoted"])
def test_a_managed_sandbox_enabled_true_without_a_user_true_is_exposed(tmp_path, user, value):
    # A server-managed setting or a macOS profile outranks the managed files and, holding any policy key, sets them
    # aside (Claude Code's default first-wins); the check cannot see either, so only a user true silences the line.
    s = without_enabled()
    if user != "missing":
        s["sandbox"]["enabled"] = user
    m = Machine(tmp_path, settings=s).as_user_settings()
    f = managed(m, "managed-settings.json", {"sandbox": {"enabled": value}})
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is true in the managed settings %s" % f in lines[0] and UNSEEN in lines[0], lines[0]
    assert "the user settings ~/.claude/settings.json" in lines[0] and "~/.local/state/d" in lines[0], lines[0]
    assert lines[0].endswith("; set sandbox.enabled to true in the user settings ~/.claude/settings.json too"), lines[0]


@pytest.mark.parametrize("rel", ["managed-settings.json", "managed-settings.d/50-off.json"])
def test_a_managed_sandbox_enabled_false_is_exposed_naming_the_managed_file(tmp_path, rel):
    m = Machine(tmp_path)
    f = managed(m, rel, {"sandbox": {"enabled": False}})
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is false in the managed settings %s" % f in lines[0], lines[0]
    assert "~/.local/state/d" in lines[0] and "user settings" not in lines[0], lines[0]


def test_a_managed_drop_in_wins_over_managed_settings_json(tmp_path):
    m = Machine(tmp_path)  # the user settings say true
    managed(m, "managed-settings.json", {"sandbox": {"enabled": False}})
    f = managed(m, "managed-settings.d/50-on.json", {"sandbox": {"enabled": True}})
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr
    m.settings.write_text(json.dumps(without_enabled()))
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.enabled is true in the managed settings %s" % f in lines[0], lines


@pytest.mark.parametrize("rel", ["managed-settings.json", "managed-settings.d/50-off.json"])
@pytest.mark.parametrize("value", [False, "false"], ids=["boolean", "quoted"])
def test_a_managed_false_is_exposed_whether_quoted_or_not(tmp_path, value, rel):
    # Claude Code's managed-settings page: a quoted "true" or "false" counts as that boolean.
    m = Machine(tmp_path)  # the user settings say true
    f = managed(m, rel, {"sandbox": {"enabled": value}})
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.enabled is false in the managed settings %s" % f in lines[0], lines


@pytest.mark.parametrize("on,off", [(True, False), ("true", "false"), (True, "false"), ("true", False)])
def test_a_later_managed_false_beats_an_earlier_true(tmp_path, on, off):
    # A reading that lets any managed true win, or the first managed value, says nothing here.
    m = Machine(tmp_path)  # the user settings say true
    managed(m, "managed-settings.json", {"sandbox": {"enabled": on}})
    f = managed(m, "managed-settings.d/50-off.json", {"sandbox": {"enabled": off}})
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.enabled is false in the managed settings %s" % f in lines[0], lines


@pytest.mark.parametrize("value", ["TRUE", "True", "FALSE", "False", "yes", "1", 1, 0, None, []])
def test_a_managed_sandbox_enabled_that_is_not_a_boolean_leaves_the_user_settings_to_decide(tmp_path, value):
    # Only lower-case "true" and "false" count: the managed-settings page names no other spelling.
    m = Machine(tmp_path, settings=without_enabled()).as_user_settings()
    managed(m, "managed-settings.json", {"sandbox": {"enabled": value}})
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.enabled is not set in the user settings" in lines[0], lines
    # This test's own folder name holds "managed", so the remedy cannot be chosen by a word in the line.
    assert "in the managed settings" not in lines[0] and lines[0].endswith("; set sandbox.enabled to true"), lines
    m.settings.write_text(json.dumps(settings_for(GRANTS)))
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


def test_sandbox_enabled_false_in_the_user_settings_is_todays_line(tmp_path):
    s = settings_for(GRANTS)
    s["sandbox"]["enabled"] = False
    m = Machine(tmp_path, settings=s).as_user_settings()
    lines = exposed_lines(m.check())
    # Today's line, but its remedy: removing the key would leave it unset, which is off too.
    assert lines == ["EXPOSED  sandbox.enabled is false in the user settings ~/.claude/settings.json, which opens every "
                     "path to sessions, the kept-out path(s) included (~/.local/state/d); set sandbox.enabled to true"], lines


def test_a_repository_settings_file_outside_every_launch_folder_is_not_read_for_sandbox_enabled(tmp_path):
    m = Machine(tmp_path, settings=without_enabled())
    m.project_with_grant()
    (m.record.parent / "proj" / ".claude" / "settings.local.json").write_text(json.dumps({"sandbox": {"enabled": True}}))
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.enabled is not set" in lines[0], lines


def test_two_rows_naming_the_same_path_are_reported_once_naming_every_tool(tmp_path):
    grants = GRANTS + [row("g", "write", "~/.local/state/d/", False, True)]
    p = Machine(tmp_path, grants=grants, settings=settings_granting("~/.local/state")).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert p.returncode == 1 and len(lines) == 1, p.stdout
    assert "(d, g)" in lines[0], lines[0]


# --- which rows are reported ---------------------------------------------------------------------------

def test_only_a_row_marked_kept_out_is_reported(tmp_path):
    (tmp_path / "one").mkdir()
    p = Machine(tmp_path / "one", settings=settings_granting("~/.local/state/f")).check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr
    (tmp_path / "two").mkdir()
    p = Machine(tmp_path / "two", settings=settings_granting("~/.local/state")).check()
    lines = [x for x in p.stdout.splitlines() if x.startswith("EXPOSED")]
    assert len(lines) == 1 and "(d)" in lines[0] and "(f)" not in lines[0], lines


@pytest.mark.parametrize("bad", [{"keptOut": "yes"}, {"keptOut": True, "inSession": True},
                                 {"keptOut": True, "kind": "command", "value": "x *"}])
def test_a_malformed_kept_out_field_is_exit_2(tmp_path, bad):
    m = Machine(tmp_path)
    m.grants.write_text(json.dumps(GRANTS + [{**row("x", "write", "~/.local/state/x", False), **bad}]))
    p = m.check()
    assert p.returncode == 2 and "keptOut" in p.stderr, (p.returncode, p.stdout, p.stderr)


def test_the_shipped_data_marks_exactly_these_rows_kept_out_and_exposes_none_of_its_own(tmp_path):
    shipped = rows()
    kept = [r for r in shipped if r.get("keptOut")]
    assert [(r["tool"], r["value"]) for r in kept] == [("local-context-sync", "~/.local/state/local-context-sync"),
                                                       ("apply-suites", "~/.local/state/dotfiles/nightly-audit"),
                                                       ("pre-commit-rebuild", "~/.local/state/pre-commit-rebuild"),
                                                       ("machine-log", "~/.local/state/machine-log"),
                                                       ("repo-read", "~/.local/state/repo-read"),
                                                       ("sandbox-lock", "~/.local/state/sandbox-lock"),
                                                       ("wt-fetch-base", "~/.local/state/wt-fetch-base"),
                                                       ("worktree-cap", "~/.local/state/worktree-cap")]
    assert all(r["inSession"] is False and r["kind"] == "write" for r in kept)
    m = Machine(tmp_path, grants=shipped, settings=settings_for(shipped)).as_user_settings()
    p = m.check()
    assert "EXPOSED" not in p.stdout and "checked in the user settings" in p.stdout, p.stdout + p.stderr


def test_list_all_shows_which_rows_are_kept_out(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path)}
    g = tmp_path / "g.json"
    g.write_text(json.dumps(GRANTS))
    p = subprocess.run([sys.executable, str(TOOL), "list", "--all", "--grants", str(g)], env=env, capture_output=True, text=True)
    by = {x.split("\t")[0]: x for x in p.stdout.splitlines()}
    assert p.returncode == 0 and by["d"].endswith("kept out of sessions"), p.stdout + p.stderr
    assert "kept out" not in by["f"] and "kept out" not in by["a"], by


def test_overlay_doctor_counts_an_exposed_line(tmp_path):
    import importlib.machinery
    import importlib.util
    path = REPO / "setup" / "overlay-doctor"
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_under_test", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_under_test", loader))
    loader.exec_module(mod)
    out = "MISSING  a\nNO DIR   b\nINERT    c\nEXPOSED  d\nEXPOSED  e\n"
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (1, out)
    mod.note = seen.append
    mod.tier_g()
    assert any("5 sandbox-grant finding(s)" in n for n in seen), seen


def test_overlay_doctor_ok_line_does_not_speak_for_in_session_grants_alone(tmp_path):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_ok", str(REPO / "setup" / "overlay-doctor"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_ok", loader))
    loader.exec_module(mod)
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (0, "")
    mod.note = seen.append
    mod.tier_g()
    assert any("in-session" in n and "kept-out" in n for n in seen), seen


@pytest.mark.parametrize("out,said,not_said", [
    ("MISSING  a\nsandbox-grants: the kept-out check could not run, so no EXPOSED line is shown: x\n",
     "kept-out check could not run", "could not read its inputs"),
    ("sandbox-grants: the user settings are not JSON\n", "could not read its inputs", "kept-out check"),
], ids=["matcher-missing", "input-unreadable"])
def test_overlay_doctor_names_the_cause_of_exit_2(tmp_path, out, said, not_said):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_exit_2", str(REPO / "setup" / "overlay-doctor"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_exit_2", loader))
    loader.exec_module(mod)
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (2, out)
    mod.note = seen.append
    mod.tier_g()
    assert any(said in n and not_said not in n for n in seen), seen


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


# --- symlinks the check walks, a settings file's anchors, a launch folder's repository files ------------------

# A write may be requested by either name of a path (a deny applies when the requested or the resolved path matches),
# so an Edit deny counts against a file-tool hit only as written: a deny of ~/lnk, where ~/lnk leads to ~/real, does not cover a
# write to ~/real/data. A sandbox denyWrite (an Edit deny merged into it too) keeps its resolution for allowWrite.
REAL_KEPT = [row("a", "write", "~/.local/state/a"), row("r", "write", "~/real/data", False, True)]


@pytest.mark.parametrize("kw,source", [(dict(allow=["Edit(~/**)"]), 'permissions.allow "Edit(~/**)"'),
                                       (dict(dirs=["~"]), 'permissions.additionalDirectories "~"')],
                         ids=["edit-allow", "added-directory"])
def test_an_edit_deny_written_through_a_symlink_does_not_clear_a_file_tool_hit(tmp_path, kw, source):
    m = Machine(tmp_path, grants=REAL_KEPT, settings=deep_settings(grants=REAL_KEPT, deny=["Edit(~/lnk)"], **kw))
    (m.home / "real").mkdir()
    (m.home / "lnk").symlink_to(m.home / "real")
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/real/data (r)"), p.stdout + p.stderr
    assert source in lines[0], lines[0]


# The same holds from the grant's side: a file-tool rule that reaches the kept-out path only through a symlink
# lets the tool write through that name, which a deny written at the real path does not cover as written.
@pytest.mark.parametrize("allow", ["Edit(~/lnk/**)", "Edit(~/l*)"])
def test_an_edit_deny_at_the_real_path_does_not_clear_a_file_tool_rule_that_reaches_it_through_a_symlink(tmp_path, allow):
    m = Machine(tmp_path, grants=REAL_KEPT, settings=deep_settings(grants=REAL_KEPT, allow=[allow], deny=["Edit(~/real)"]))
    (m.home / "real").mkdir()
    (m.home / "lnk").symlink_to(m.home / "real")
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/real/data (r)"), p.stdout + p.stderr
    assert 'permissions.allow "%s"' % allow in lines[0], lines[0]


@pytest.mark.parametrize("deny", [dict(deny_write=["~/lnk"]), dict(deny=["Edit(~/lnk)"])], ids=["deny-write", "edit-deny"])
def test_a_deny_written_through_a_symlink_still_clears_an_allow_write_hit(tmp_path, deny):
    m = Machine(tmp_path, grants=REAL_KEPT, settings=deep_settings(grants=REAL_KEPT, allow_write=["~/**"], **deny))
    (m.home / "real").mkdir()
    (m.home / "lnk").symlink_to(m.home / "real")
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A grant pattern with no `**` is expanded on the disk, and each symlink it matches is followed: ~/l* matches ~/lnk,
# which leads into the kept-out folder, so the pattern reaches it.
KEPT_FOLDER = [row("a", "write", "~/.local/state/a"), row("k", "write", "~/kept", False, True)]


@pytest.mark.parametrize("target", ["kept", "kept/sub"])
@pytest.mark.parametrize("kw", [dict(allow=["Edit(~/l*)"]), dict(allow_write=["~/l*"]), dict(allow=["Write(~/[kl]n?/**)"])],
                         ids=["edit", "allow-write", "trailing-double-star"])
def test_a_wildcard_grant_that_matches_a_symlink_into_a_kept_out_folder_is_reported(tmp_path, kw, target):
    m = Machine(tmp_path, grants=KEPT_FOLDER, settings=deep_settings(grants=KEPT_FOLDER, **kw))
    (m.home / "kept/sub").mkdir(parents=True)
    (m.home / "lnk").symlink_to(m.home / target)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/kept (k)"), p.stdout + p.stderr


def test_a_wildcard_grant_whose_matches_lead_elsewhere_is_not_reported(tmp_path):
    m = Machine(tmp_path, grants=KEPT_FOLDER, settings=deep_settings(grants=KEPT_FOLDER, allow=["Edit(~/l*)"]))
    (m.home / "kept").mkdir()
    (m.home / "elsewhere").mkdir()
    (m.home / "lnk").symlink_to(m.home / "elsewhere")
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A file passed with --settings anchors a permission rule's /x at its own folder (Claude Code's permissions page).
# The check reads a --settings file as a copy of the user settings that may lie outside ~/.claude, so it reads
# /x against both that folder and ~/.claude. A sandbox list reads a leading / as absolute; a relative entry there counts against both too.
SEAT_KEPT = [row("a", "write", "~/.local/state/a"), row("s", "write", "~/x/seats/data", False, True),
             row("k", "write", "~/.claude/k", False, True)]


def merged(s, data):
    """S with DATA merged in: a dict key by key, a list extended."""
    for k, v in data.items():
        if isinstance(v, dict):
            merged(s.setdefault(k, {}), v)
        elif isinstance(v, list):
            s[k] = s.get(k, []) + v
        else:
            s[k] = v
    return s


def shown(m, f):
    """F as the tool prints it: ~/ for a path under M's home."""
    h = str(m.home)
    return "~" + str(f)[len(h):] if str(f).startswith(h + "/") else str(f)


def launch_file(m, data):
    s = merged(settings_for(SEAT_KEPT), data)
    f = m.home / "x" / "seats" / "seat.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(s))
    m.settings = f
    return f


@pytest.mark.parametrize("data,path,says", [
    ({"permissions": {"allow": ["Edit(/data/**)"]}}, "~/x/seats/data (s)", '"Edit(/data/**)" (resolves to ~/x/seats/data/**)'),
    ({"permissions": {"allow": ["Write(/k)"]}}, "~/.claude/k (k)", '"Write(/k)" (resolves to ~/.claude/k)'),
    ({"sandbox": {"filesystem": {"allowWrite": ["data"]}}}, "~/x/seats/data (s)", 'allowWrite "data" (resolves to ~/x/seats/data)'),
    ({"sandbox": {"filesystem": {"allowWrite": ["k"]}}}, "~/.claude/k (k)", 'allowWrite "k" (resolves to ~/.claude/k)'),
], ids=["edit-rule-at-the-files-folder", "write-rule-at-the-claude-folder", "relative-entry-at-the-files-folder",
        "relative-entry-at-the-claude-folder"])
def test_a_launch_files_rule_or_relative_entry_is_read_against_its_folder_and_the_claude_folder(tmp_path, data, path, says):
    m = Machine(tmp_path, grants=SEAT_KEPT)
    launch_file(m, data)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  " + path), p.stdout + p.stderr
    assert says in lines[0], lines[0]


@pytest.mark.parametrize("data", [{"sandbox": {"filesystem": {"allowWrite": ["/data", "/x/seats/data"]}}},
                                  {"permissions": {"allow": ["Edit(/data/**)"], "deny": ["Edit(/data)"]}}],
                         ids=["absolute-sandbox-entry", "rule-under-a-deny-written-the-same-way"])
def test_a_launch_files_absolute_sandbox_entry_or_a_cleared_rule_is_not_reported(tmp_path, data):
    m = Machine(tmp_path, grants=SEAT_KEPT)
    launch_file(m, data)
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A repository settings file in a seat's launch folder outranks the user settings, so its sandbox.enabled set to
# anything but true may turn the sandbox off for that seat. The line says whether the managed settings make the
# file inert.
def seat_record(m, settings_name="settings.json", data=None):
    m.record.parent.mkdir(parents=True, exist_ok=True)
    m.record.write_text("projects:\n  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj/sub\n")
    f = m.record.parent / "proj" / "sub" / ".claude" / settings_name
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"sandbox": {"enabled": False}} if data is None else data))
    return f


@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
@pytest.mark.parametrize("value", [False, "true", 0])
@pytest.mark.parametrize("managed_on", [False, True], ids=["managed-silent", "managed-true"])
def test_a_launch_folders_repository_sandbox_enabled_not_true_is_reported(tmp_path, name, value, managed_on):
    m = Machine(tmp_path)
    f = seat_record(m, name, {"sandbox": {"enabled": value}})
    if managed_on:
        managed(m, "managed-settings.json", {"sandbox": {"enabled": True}})
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is set to %s in the repository settings %s" % (json.dumps(value), f) in lines[0], lines[0]
    assert "proj-seat" in lines[0] and "~/.local/state/d" in lines[0], lines[0]
    if managed_on:
        assert "makes this file inert" in lines[0] and UNSEEN in lines[0], lines[0]
    else:
        assert "nothing in the managed settings makes this file inert" in lines[0], lines[0]


def test_a_launch_folders_repository_sandbox_enabled_true_or_unset_or_skipped_is_not_reported(tmp_path):
    for i, data in enumerate(({"sandbox": {"enabled": True}}, {"permissions": {"deny": ["Bash(rm:*)"]}})):
        (tmp_path / str(i)).mkdir()
        m = Machine(tmp_path / str(i))
        seat_record(m, data=data)
        p = m.check()
        assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr
    (tmp_path / "skip").mkdir()
    m = Machine(tmp_path / "skip")
    seat_record(m)
    p = m.check("--no-repos")
    assert p.returncode == 0 and "EXPOSED" not in p.stdout and "--no-repos" in p.stdout, p.stdout + p.stderr


# sandbox.filesystem.disabled true gives sandboxed commands the whole host filesystem. Any source the check reads
# counts: the --settings file (the user settings, or a copy of them elsewhere), a managed file, a launch folder's
# repository file. One line names the source.
@pytest.mark.parametrize("where", ["user-settings", "launch-file", "managed", "managed-quoted", "launch-folder"])
def test_sandbox_filesystem_disabled_in_any_source_read_is_one_line_naming_it(tmp_path, where):
    m = Machine(tmp_path)
    off = {"sandbox": {"filesystem": {"disabled": True}}}
    if where == "user-settings":
        m.settings.write_text(json.dumps(with_keys(GRANTS, off)))
        f = m.settings
    elif where == "launch-file":
        f = m.home / "x" / "seats" / "seat.json"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps(with_keys(GRANTS, off)))
        m.settings = f
    elif where.startswith("managed"):
        f = managed(m, "managed-settings.json", {"sandbox": {"filesystem": {"disabled": "true" if "quoted" in where else True}}})
    else:
        f = seat_record(m, data=off)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.filesystem.disabled is true in " in lines[0] and shown(m, f) in lines[0], lines[0]
    assert "~/.local/state/d" in lines[0], lines[0]



# --- the fix round: a repository root, a launch folder's files as sources, labels, both names, NUL --------------

def root_record(m, name="settings.local.json", data=None):
    """A record whose seat launches in proj/sub, and the repository settings file NAME at the root, proj."""
    m.record.parent.mkdir(parents=True, exist_ok=True)
    m.record.write_text("projects:\n  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj/sub\n")
    f = m.record.parent / "proj" / ".claude" / name
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"sandbox": {"enabled": False}} if data is None else data))
    return f


# Claude Code reads the repository root's settings for a session started in a subdirectory of it, so the root above
# a launch folder counts as much as the launch folder.
@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_the_repository_root_above_a_launch_folder_is_read(tmp_path, name):
    m = Machine(tmp_path)
    f = root_record(m, name)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is set to false in the repository settings %s" % f in lines[0], lines[0]
    assert "proj-seat" in lines[0], lines[0]


# A launch folder's repository file is a settings source like any other: every key the check reads in the settings
# file is read there too, with that file's own anchors, and the line names that file as the place to fix it.
LAUNCH_KEPT = [row("a", "write", "~/.local/state/a"), row("k", "write", "~/kept", False, True),
               row("s", "write", "~/devel/proj/sub/data", False, True)]


@pytest.mark.parametrize("name,data,says", [
    ("settings.json", {"permissions": {"defaultMode": "bypassPermissions"}}, 'permissions.defaultMode is "bypassPermissions"'),
    ("settings.json", {"sandbox": {"filesystem": {"default": "allow"}}}, 'sandbox.filesystem.default is "allow"'),
    ("settings.local.json", {"permissions": {"allow": ["Edit(~/kept/**)"]}}, 'permissions.allow "Edit(~/kept/**)"'),
    ("settings.json", {"permissions": {"allow": ["Edit(/data/**)"]}}, '"Edit(/data/**)" (resolves to ~/devel/proj/sub/data/**'),
    ("settings.json", {"sandbox": {"filesystem": {"allowWrite": ["data"]}}}, 'allowWrite "data" (resolves to ~/devel/proj/sub/data'),
], ids=["bypass-permissions", "filesystem-default-allow", "edit-rule", "one-slash-rule", "relative-sandbox-entry"])
def test_a_launch_folders_repository_file_is_read_as_a_source_and_named_as_the_place_to_fix(tmp_path, name, data, says):
    m = Machine(tmp_path, grants=LAUNCH_KEPT)
    m.record = m.home / "devel" / "mani.yaml"
    f = seat_record(m, name, data)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert says in lines[0] and "proj-seat" in lines[0], lines[0]
    assert "in %s, where the file is made" % shown(m, f) in lines[0], lines[0]
    assert "the apply overwrites" not in lines[0], lines[0]


# --settings names a copy of the user settings. A seat's composed launch settings (passed inline) are read, and the
# texts say so; no remedy says the apply overwrites a file it does not write.
def test_the_texts_read_settings_as_a_copy_of_the_user_settings_and_say_the_composed_launch_settings_are_read():
    helptext = flat(subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True).stdout)
    assert "it may name a seat's launch file instead" not in helptext, helptext
    for where, text in (("--help", helptext),
                        ("doc", flat((REPO / "docs" / "reference" / "sandbox-grants.md").read_text())),
                        ("skill", flat((REPO / source_path("dot_claude") / "skills" / "sandbox-grants" / "SKILL.md").read_text())),
                        ("tooling-reference", flat((REPO / source_path("dot_claude") / "tooling-reference.md").read_text()))):
        assert "composed launch settings" in text, where
        for stale in ("does not read them", "which this check does not read", "a seat's composed launch settings (passed",
                      "composed launch settings (fleet-canonicals compose_settings, passed", "so it cannot see that case"):
            assert stale not in text.replace("`", ""), (where, stale)


@pytest.mark.parametrize("user", [False, True], ids=["another-file", "the-user-settings"])
def test_only_the_user_settings_remedy_says_the_apply_overwrites_its_arrays(tmp_path, user):
    m = Machine(tmp_path, settings=with_permissions(allow_write=["~/.local/state"]))
    if user:
        m.as_user_settings()
    line = exposed_lines(m.check())[0]
    if user:
        assert "the apply overwrites the arrays it declares in ~/.claude/settings.json" in line, line
    else:
        assert "the apply overwrites" not in line and "in the settings file %s itself" % m.settings in line, line


# A file other than ~/.claude/settings.json is "the settings file", never "the user settings".
@pytest.mark.parametrize("user", [False, True], ids=["another-file", "the-user-settings"])
def test_the_settings_file_is_labelled_the_user_settings_only_at_its_own_path(tmp_path, user):
    s = with_permissions(allow=["Edit(*.md)"])
    s["sandbox"]["enabled"] = False
    m = Machine(tmp_path, settings=s)
    if user:
        m.as_user_settings()
    label = "the user settings ~/.claude/settings.json" if user else "the settings file %s" % m.settings
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 2 and all(label in x for x in lines), p.stdout + p.stderr
    assert "checked in %s" % label in p.stdout, p.stdout
    if not user:
        # The remedy may still say where /x anchors in the user settings; no line names this file so.
        assert "the user settings ~" not in p.stdout and "the user settings /" not in p.stdout, p.stdout


# One unreadable launch-folder file, or a record fleet-decl cannot read, is a line naming it; every other line still
# prints, and the run ends with exit 2.
@pytest.mark.parametrize("bad", ["file", "record"])
def test_an_unreadable_launch_folder_file_or_record_is_a_line_and_the_run_goes_on_to_exit_2(tmp_path, bad):
    m = Machine(tmp_path, settings=with_permissions(allow_write=["~/.local/state"]))
    f = seat_record(m)
    if bad == "file":
        f.write_text("{not json")
    else:
        m.record.write_text("projects:\n  proj: [\n")
    p = m.check()
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert any("~/.local/state/d" in x for x in exposed_lines(p)), p.stdout + p.stderr
    assert (str(f) if bad == "file" else "fleet-decl") in p.stderr, p.stderr


# A set of Edit denies clears a file-tool hit under a symlinked parent when each name of the path, as written and
# real, is covered by one of them.
def test_denies_on_both_names_of_a_symlinked_parent_clear_a_file_tool_hit(tmp_path):
    grants = [row("a", "write", "~/.local/state/a"), row("k", "write", "~/ark/docs", False, True)]
    m = Machine(tmp_path, grants=grants, settings=deep_settings(grants=grants, allow=["Edit(~/**)"],
                                                                deny=["Edit(~/ark/docs)", "Edit(~/vol/ark/docs)"]))
    (m.home / "vol/ark/docs").mkdir(parents=True)
    (m.home / "ark").symlink_to(m.home / "vol/ark")
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A quoted "true" for sandbox.filesystem.disabled counts in every source, as it does in a managed file.
@pytest.mark.parametrize("where", ["settings-file", "launch-folder"])
def test_a_quoted_true_for_sandbox_filesystem_disabled_counts_in_every_source(tmp_path, where):
    m = Machine(tmp_path)
    off = {"sandbox": {"filesystem": {"disabled": "true"}}}
    if where == "settings-file":
        m.settings.write_text(json.dumps(with_keys(GRANTS, off)))
        f = m.settings
    else:
        f = seat_record(m, data=off)
    lines = exposed_lines(m.check())
    assert len(lines) == 1 and "sandbox.filesystem.disabled is true in " in lines[0] and shown(m, f) in lines[0], lines


# A NUL character names no path: the entry is a line that says so, and the run goes on.
@pytest.mark.parametrize("kw,reported", [(dict(allow=["Edit(~/a\x00b)"]), True), (dict(allow_write=["~/a\x00b"]), True),
                                         (dict(dirs=["~/a\x00b"]), True), (dict(deny=["Edit(~/a\x00b)"]), False)],
                         ids=["edit-rule", "allow-write", "added-directory", "deny"])
def test_a_nul_character_in_an_entry_is_a_line_and_the_run_goes_on(tmp_path, kw, reported):
    p = Machine(tmp_path, settings=deep_settings(grants=GRANTS, **kw)).check()
    lines = exposed_lines(p)
    if reported:
        assert p.returncode == 1 and len(lines) == 1 and "NUL character" in lines[0], p.stdout + p.stderr
    else:
        assert p.returncode == 0 and not lines, p.stdout + p.stderr


# A pattern is never expanded on a network mount: it counts as reaching every kept-out path under its literal
# prefix, and a note says so.
def test_a_pattern_on_a_network_mount_is_not_expanded_and_counts_as_reaching(tmp_path):
    # ~/net/*/x matches nothing that reaches ~/net/a/b/c by its pattern; only a symlink on the mount could.
    grants = [row("a", "write", "~/.local/state/a"), row("k", "write", "~/net/a/b/c", False, True)]
    m = Machine(tmp_path, grants=grants, settings=deep_settings(grants=grants, allow=["Edit(~/net/*/x)"]))
    (m.home / "net").mkdir()
    (tmp_path / "mounts").write_text("srv:/share %s nfs4 rw 0 0\n" % (m.home / "net"))
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/net/a/b/c (k)"), p.stdout + p.stderr
    assert "network mount" in p.stdout, p.stdout


# --- the second fix round: the launch folder as an anchor, unreadable sources, the Git root, FLEET_ROOT ----------

def sub_record(m, path="proj", launch="proj/sub"):
    """A record whose seat proj-seat has the project path PATH and launches in LAUNCH, under ~/devel."""
    m.record = m.home / "devel" / "mani.yaml"
    m.record.parent.mkdir(parents=True, exist_ok=True)
    m.record.write_text("projects:\n  proj:\n    path: %s\n    canonical: proj-seat\n    canonicalLaunchDir: %s\n"
                        % (path, launch))
    (m.record.parent / launch).mkdir(parents=True, exist_ok=True)
    return m.record.parent


def write_json(f, data):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(data if isinstance(data, str) else json.dumps(data))
    return f


# Claude Code reads the repository root's settings.local.json for a session started in a subfolder, and a rule's /x
# or a relative sandbox entry anchors at the session's primary working directory, the launch folder. So a root file
# is read against the launch folder as well as the root and root/.claude.
@pytest.mark.parametrize("data,says", [
    ({"permissions": {"allow": ["Edit(/data/**)"]}}, '"Edit(/data/**)" (resolves to ~/devel/proj/sub/data/**'),
    ({"sandbox": {"filesystem": {"allowWrite": ["data"]}}}, 'allowWrite "data" (resolves to ~/devel/proj/sub/data'),
], ids=["one-slash-rule", "relative-sandbox-entry"])
@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_a_repository_roots_rule_is_read_against_the_launch_folder_too(tmp_path, data, says, name):
    m = Machine(tmp_path, grants=LAUNCH_KEPT)
    devel = sub_record(m)
    f = write_json(devel / "proj" / ".claude" / name, data)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert lines[0].startswith("EXPOSED  ~/devel/proj/sub/data (s)") and says in lines[0], lines[0]
    assert shown(m, f) in lines[0] and "proj-seat" in lines[0], lines[0]


# An unreadable source cannot leave the run clean: a launch-folder or root file whose JSON is not an object, or that
# exists and cannot be read, is a line on stderr naming it, every other line still prints, and the run exits 2.
@pytest.mark.parametrize("where", ["launch-folder", "repository-root"])
@pytest.mark.parametrize("text", ["[]", '"x"', "3"], ids=["list", "string", "number"])
def test_a_repository_file_whose_json_is_not_an_object_is_a_line_and_exit_2(tmp_path, where, text):
    m = Machine(tmp_path, settings=with_permissions(allow_write=["~/.local/state"]))
    devel = sub_record(m)
    f = write_json(devel / "proj" / ("sub" if where == "launch-folder" else "") / ".claude" / "settings.json", text)
    p = m.check()
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert any("~/.local/state/d" in x for x in exposed_lines(p)), p.stdout + p.stderr
    assert shown(m, f) in p.stderr and "not a JSON object" in p.stderr, p.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
@pytest.mark.parametrize("how", ["unreadable-folder", "unreadable-file", "a-directory", "a-dangling-symlink"])
def test_a_repository_file_that_exists_and_cannot_be_read_is_a_line_and_exit_2(tmp_path, how):
    m = Machine(tmp_path, settings=with_permissions(allow_write=["~/.local/state"]))
    devel = sub_record(m)
    folder = devel / "proj" / "sub" / ".claude"
    folder.mkdir(parents=True)
    f = folder / "settings.local.json"
    if how == "a-directory":  # one with something in it; an empty folder is the sandbox's placeholder, read as no file
        f.mkdir()
        (f / "x").write_text("")
    elif how == "a-dangling-symlink":
        f.symlink_to(folder / "nowhere.json")
    else:
        write_json(f, {"sandbox": {"enabled": False}})
    locked = folder if how == "unreadable-folder" else f if how == "unreadable-file" else None
    if locked:
        locked.chmod(0)
    try:
        p = m.check()
    finally:
        if locked:
            locked.chmod(0o700)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert any("~/.local/state/d" in x for x in exposed_lines(p)), p.stdout + p.stderr
    assert shown(m, f) in p.stderr, p.stderr


# A fleet record with no fleet-decl to read it leaves the launch folders unread, so it is a line and exit 2, not a note.
@pytest.mark.parametrize("admin", [False, True], ids=["kept-out-check", "admin-required"])
def test_a_fleet_record_with_no_fleet_decl_on_path_is_a_line_and_exit_2(tmp_path, admin):
    # The admin case has no keptOut row, so the kept-out check never runs and only the admin-required reading can
    # raise the line; with a keptOut row it would be the kept-out check's line and the admin case would test nothing.
    m = Machine(tmp_path, grants=[x for x in GRANTS if not x.get("keptOut")] if admin else GRANTS)
    seat_record(m, data={"sandbox": {"enabled": True}})
    if admin:
        m.admin_required()
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    p = m.check(env_extra={"PATH": str(empty)})
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    lines = [x for x in p.stderr.splitlines() if "fleet-decl" in x]
    assert len(lines) == 1 and lines[0].startswith("sandbox-grants: "), p.stderr


# Both readings need the record, so a run that holds a keptOut row and is admin-required hits the missing fleet-decl
# twice; the line prints once.
def test_the_same_error_from_both_readings_prints_once(tmp_path):
    m = Machine(tmp_path)
    seat_record(m, data={"sandbox": {"enabled": True}})
    m.admin_required()
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    p = m.check(env_extra={"PATH": str(empty)})
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert len([x for x in p.stderr.splitlines() if "fleet-decl" in x]) == 1, p.stderr


# Claude Code reads the Git root's files, which may lie above the project's path in the record, and for a session
# launched in a worktree, the main checkout's root file. Both are read, against the launch folder, the root and
# root/.claude.
def test_the_git_root_above_a_project_path_is_read(tmp_path):
    m = Machine(tmp_path, grants=LAUNCH_KEPT)
    devel = sub_record(m, path="proj/inner", launch="proj/inner/sub")
    git_dir(devel / "proj" / ".git")
    f = write_json(devel / "proj" / ".claude" / "settings.json", {"permissions": {"allow": ["Edit(~/kept/**)"]}})
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  ~/kept (k)"), p.stdout + p.stderr
    assert shown(m, f) in lines[0] and "proj-seat" in lines[0], lines[0]


@pytest.mark.parametrize("gitdir", ["absolute", "relative"])
@pytest.mark.parametrize("data,path", [({"permissions": {"allow": ["Edit(~/kept/**)"]}}, "~/kept (k)"),
                                       ({"permissions": {"allow": ["Edit(/data/**)"]}}, "~/devel/wt/data (w)")],
                         ids=["home-rule", "one-slash-rule-at-the-launch-folder"])
def test_the_main_checkouts_root_is_read_for_a_seat_launched_in_a_worktree(tmp_path, gitdir, data, path):
    grants = LAUNCH_KEPT + [row("w", "write", "~/devel/wt/data", False, True)]
    m = Machine(tmp_path, grants=grants)
    devel = sub_record(m, path="wt", launch="wt")
    # A worktree as git lays it out: wt/.git names the worktree's folder in the main checkout's .git, whose commondir
    # leads back to that .git.
    admin = devel / "main" / ".git" / "worktrees" / "wt"
    admin.mkdir(parents=True)
    (devel / "main" / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (admin / "commondir").write_text("../..\n")
    (admin / "gitdir").write_text(str(devel / "wt" / ".git") + "\n")
    (devel / "wt" / ".git").write_text("gitdir: %s\n" % (admin if gitdir == "absolute" else "../main/.git/worktrees/wt"))
    f = write_json(devel / "main" / ".claude" / "settings.local.json", data)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and lines[0].startswith("EXPOSED  " + path), p.stdout + p.stderr
    assert shown(m, f) in lines[0] and "proj-seat" in lines[0], lines[0]


# A wrong-typed key in a launch-folder file stops reading that file only: its line prints, every other source is read
# and printed, and the run exits 2.
def test_a_wrong_typed_key_in_a_launch_folder_file_still_prints_every_other_line(tmp_path):
    s = settings_for(GRANTS)
    s["sandbox"]["filesystem"]["allowWrite"] = ["~/.local/state"]
    m = Machine(tmp_path, settings=s)
    f = seat_record(m, data={"sandbox": {"filesystem": {"allowWrite": "~/kept"}}})
    p = m.check()
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "MISSING  write grant ~/.local/state/a" in p.stdout, p.stdout + p.stderr
    assert any(x.startswith("EXPOSED  ~/.local/state/d") for x in exposed_lines(p)), p.stdout + p.stderr
    assert str(f) in p.stderr and "not a list" in p.stderr, p.stderr


# A launch folder is relative to FLEET_ROOT, else ~/Devel, as fleet-canonicals reads it; never the record's folder.
def test_a_launch_folder_is_relative_to_devel_in_home_when_fleet_root_is_unset(tmp_path):
    m = Machine(tmp_path)
    m.record.parent.mkdir(parents=True)
    m.record.write_text("projects:\n  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj/sub\n")
    f = write_json(m.home / "Devel" / "proj" / "sub" / ".claude" / "settings.json", {"sandbox": {"enabled": False}})
    write_json(m.record.parent / "proj" / "sub" / ".claude" / "settings.json", {"sandbox": {"enabled": True}})
    p = m.check(env_drop=("FLEET_ROOT",))
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is set to false in the repository settings %s" % shown(m, f) in lines[0], lines[0]


# The texts say what the check does: the cap counts names listed, per {a,b} alternative; a deny's written form is the
# known reading; only the root's settings.local.json is named as read by Claude Code for a subfolder session; the
# launch root is FLEET_ROOT, else ~/Devel; the skill names the grants copy's real path.
def round_six_texts():
    return {"--help": flat(subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True).stdout),
            "doc": flat((REPO / "docs" / "reference" / "sandbox-grants.md").read_text()),
            "skill": flat((REPO / source_path("dot_claude") / "skills" / "sandbox-grants" / "SKILL.md").read_text()),
            "tooling-reference": next(x for x in (REPO / source_path("dot_claude") / "tooling-reference.md").read_text().splitlines()
                                      if x.startswith("`sandbox-grants`"))}


def test_the_texts_say_the_cap_counts_names_listed_per_alternative():
    for where, text in round_six_texts().items():
        assert "2000 entries" not in text and "matches more than 2000" not in text, where
        assert "2000 names" in text and "alternative" in text, where


def test_the_texts_state_the_known_reading_of_a_deny_and_of_a_subfolder_session():
    texts = round_six_texts()
    for where in ("--help", "doc"):
        t = texts[where].replace("`", "")
        assert "may match the path it is given with no symlink resolved" not in t, where
        assert "reads the root's files for a session started in a subdirectory" not in t, where
        assert "settings.local.json is read" in t or "root's settings.local.json" in t, where
        assert "else the record's folder" not in t and "~/Devel" in t, where
    skill = texts["skill"]
    assert "the deployed copy of the base's grants (`~/.local/share/dotfiles/sandbox-grants.json`)" in skill, skill


# --- round 6, fix 4: the root walk follows the real path; only a regular file is opened -------------------------

def git_dir(path):
    """PATH as a Git directory, enough for Git to take it: HEAD, objects and refs."""
    (path / "objects").mkdir(parents=True)
    (path / "refs").mkdir()
    (path / "HEAD").write_text("ref: refs/heads/main\n")


def real_repo(m, launch, path="realrepo"):
    """A repository realrepo holding .claude/settings.json with Edit(~/kept/**), the record's seat launching in LAUNCH
    (a path under ~/devel), and the grants kept-out ~/kept."""
    devel = sub_record(m, path=path, launch=launch)
    git_dir(devel / "realrepo" / ".git")
    return write_json(devel / "realrepo" / ".claude" / "settings.json", {"permissions": {"allow": ["Edit(~/kept/**)"]}})


def run_to_a_verdict(m, *extra):
    """A run that hangs fails instead of hanging the suite."""
    try:
        return m.check(*extra, timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("the run hung")


# Git works from the real path of the working directory, so a launch folder that is a link to a folder inside a
# repository has that repository's root, not the root above the link.
def test_a_symlinked_launch_folder_walks_the_real_path_as_git_does(tmp_path):
    verdicts = {}
    for launch in ("realrepo/sub", "seatlink"):
        sub = tmp_path / launch.replace("/", "-")
        sub.mkdir()
        m = Machine(sub, grants=LAUNCH_KEPT)
        f = real_repo(m, launch)
        (m.record.parent / "realrepo" / "sub").mkdir(exist_ok=True)
        if launch == "seatlink":
            (m.record.parent / "seatlink").rmdir()
            (m.record.parent / "seatlink").symlink_to(m.record.parent / "realrepo" / "sub")
        p = m.check()
        lines = exposed_lines(p)
        verdicts[launch] = (p.returncode, len(lines), shown(m, f) in p.stdout and "above the launch folder" in p.stdout)
    assert verdicts["seatlink"] == verdicts["realrepo/sub"] == (1, 1, True), verdicts


@pytest.mark.parametrize("below", ["empty-folder", "no-objects", "dangling-link"])
def test_an_empty_or_invalid_git_entry_below_the_real_root_does_not_stop_the_walk(tmp_path, below):
    m = Machine(tmp_path, grants=LAUNCH_KEPT)
    # The record's path for the project names no folder above the launch folder, so only the Git walk finds the root.
    f = real_repo(m, "realrepo/sub", path="unrelated")
    inner = m.record.parent / "realrepo" / "sub" / ".git"
    inner.parent.mkdir(exist_ok=True)
    if below == "empty-folder":
        inner.mkdir()
    elif below == "no-objects":
        inner.mkdir()
        (inner / "HEAD").write_text("ref: refs/heads/main\n")
    else:
        inner.symlink_to(tmp_path / "nowhere")
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and shown(m, f) in lines[0], p.stdout + p.stderr


def special(path, kind):
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "pipe":
        os.mkfifo(path)
    elif kind == "device":
        path.symlink_to("/dev/zero")
    else:
        import socket
        here = os.getcwd()
        os.chdir(path.parent)
        try:
            s = socket.socket(socket.AF_UNIX)
            s.bind(path.name)
            return s
        finally:
            os.chdir(here)


# A named pipe, a device or a socket is never opened: it exits 2 with a line naming it, and never hangs.
@pytest.mark.parametrize("kind", ["pipe", "device", "socket"])
@pytest.mark.parametrize("where", ["launch-settings", "launch-git", "root-git", "inert-file"])
def test_a_pipe_device_or_socket_at_a_file_the_check_reads_exits_2_with_a_line(tmp_path, kind, where):
    m = Machine(tmp_path)
    if where == "inert-file":
        m.project_with_grant()
        m.admin_required()
        target = m.record.parent / "proj" / ".claude" / "settings.local.json"
        target.unlink()
    else:
        sub_record(m)
        git_dir(m.record.parent / "proj" / ".git")
        target = {"launch-settings": m.record.parent / "proj" / "sub" / ".claude" / "settings.json",
                  "launch-git": m.record.parent / "proj" / "sub" / ".git",
                  "root-git": m.record.parent / "proj" / ".git"}[where]
        if where == "root-git":
            import shutil as _sh
            _sh.rmtree(target)
    held = special(target, kind)
    try:
        p = run_to_a_verdict(m)
    finally:
        if held:
            held.close()
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert shown(m, target) in p.stderr and "not a regular file" in p.stderr, p.stderr


# The sandbox puts a placeholder at a protected name that is missing: a link to /dev/null, a 0-byte file with no
# write bit, or an empty folder. Each reads as no file, with a note.
def placeholder(path, form):
    path.parent.mkdir(parents=True, exist_ok=True)
    if form == "dev-null-link":
        path.symlink_to("/dev/null")
    elif form == "readonly-empty-file":
        path.write_text("")
        path.chmod(0o444)
    else:
        path.mkdir()


@pytest.mark.parametrize("form", ["dev-null-link", "readonly-empty-file", "empty-folder"])
@pytest.mark.parametrize("where", ["launch-settings", "launch-git", "inert-file"])
def test_a_sandbox_placeholder_reads_as_no_file_with_a_note(tmp_path, form, where):
    m = Machine(tmp_path)
    if where == "inert-file":
        m.project_with_grant()
        m.admin_required()
        target = m.record.parent / "proj" / ".claude" / "settings.local.json"
        target.unlink()
    else:
        sub_record(m)
        target = m.record.parent / "proj" / "sub" / (".git" if where == "launch-git" else ".claude/settings.json")
    placeholder(target, form)
    p = run_to_a_verdict(m)
    assert not p.stderr.strip(), p.stderr
    assert p.returncode in (0, 1) and not exposed_lines(p), (p.returncode, p.stdout)
    assert any(x.startswith("note: ") and "placeholder" in x and shown(m, target) in x for x in p.stdout.splitlines()), p.stdout


def test_a_placeholder_git_entry_does_not_stop_the_walk_to_the_root_above(tmp_path):
    m = Machine(tmp_path, grants=LAUNCH_KEPT)
    f = real_repo(m, "realrepo/sub", path="unrelated")
    placeholder(m.record.parent / "realrepo" / "sub" / ".git", "dev-null-link")
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1 and shown(m, f) in lines[0], p.stdout + p.stderr


# The texts name the Git-root limit, the launch-folder anchor and every source of the sandbox.enabled line, and the
# tool's LIMITS holds one line for each class held for a later round.
def fix_four_texts():
    return {"--help": flat(subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True).stdout),
            "skill": flat((REPO / source_path("dot_claude") / "skills" / "sandbox-grants" / "SKILL.md").read_text()),
            "tooling-reference": next(x for x in (REPO / source_path("dot_claude") / "tooling-reference.md").read_text().splitlines()
                                      if x.startswith("`sandbox-grants`")),
            "doc": flat((REPO / "docs" / "reference" / "sandbox-grants.md").read_text())}


def test_the_texts_name_the_git_dir_limit_the_launch_folder_anchor_and_every_sandbox_enabled_source():
    for where, text in fix_four_texts().items():
        t = text.replace("`", "")
        assert "GIT_DIR" in t and "GIT_WORK_TREE" in t, where
    skill = fix_four_texts()["skill"].replace("`", "")
    assert "read against the launch folder" in skill and "the repository files above" in skill, skill
    assert "Neither the user nor the managed" not in skill, skill
    src = TOOL.read_text()
    assert "in a seat's launch folder, or in the repository root above it, outranks" not in flat(src)


def test_the_tools_limits_has_a_line_for_each_class_held_for_the_next_round():
    limits = fix_four_texts()["--help"].replace("`", "")
    limits = limits[limits.index("LIMITS."):limits.index("FIXING.")]
    for held in ("malformed repository file in the INERT reading", "parent key of the wrong type",
                 "key of the wrong type that hides every other grant", "compared as written for a file-tool hit",
                 "worktree of a bare repository", "subfolder of a linked worktree"):
        assert held in limits, (held, limits)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))


# --- a write grant that reaches another repository's git hooks or config --------------------------------------
# A hook, or a command named in a repository's config, runs for whoever next runs git there, outside any sandbox.
def git_repo(path, hooks_path=None):
    """PATH as a repository: a Git directory in .git, with its hooks folder and its config."""
    git_dir(path / ".git")
    (path / ".git" / "hooks").mkdir()
    (path / ".git" / "config").write_text("[core]\n\tbare = false\n" + ("\thooksPath = %s\n" % hooks_path if hooks_path else ""))
    return path


def git_lines(p):
    return [x for x in exposed_lines(p) if "another repository" in x]


def named_targets(p):
    """The paths the git lines say are reached, as ~/ paths."""
    return sorted(t for x in git_lines(p) for t in re.search(r"another repository \(([^)]*)\)", x).group(1).split(", "))


def granting(m, *allow_write, allow=(), dirs=(), deny=()):
    s = with_permissions(allow=allow, dirs=dirs, allow_write=allow_write)
    if deny:
        s.setdefault("permissions", {})["deny"] = list(deny)
    m.settings.write_text(json.dumps(s))
    return m


def patched_tool(m, name, assignment):
    """A copy of the tool's run with one of its constants changed by ASSIGNMENT."""
    w = m.tmp / (name + ".py")
    w.write_text("import importlib.machinery, importlib.util, sys\nsys.dont_write_bytecode = True\n"
                 "loader = importlib.machinery.SourceFileLoader('sandbox_grants_patched', %r)\n"
                 "mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('sandbox_grants_patched', loader))\n"
                 "loader.exec_module(mod)\nmod.%s\nsys.exit(mod.main(sys.argv[1:]))\n" % (str(TOOL), assignment))
    return w


def targets_of(repo):
    """What a grant of the whole of REPO reaches there."""
    return ["%s/.git/%s" % (repo, x) for x in ("config", "hooks")]


BOTH = targets_of("~/w/r")
DENY_ALL = ["Edit(~/w/r/.git/commondir)", "Edit(~/w/r/.git/config)", "Edit(~/w/r/.git/hooks/**)"]


@pytest.mark.parametrize("entry", ["~/w/r", "~/w/r/.git", "~/w", "~/w/r*", "~/w/*/.git/**", "~/w/{r,x}"],
                         ids=["root", "dot-git", "parent", "glob", "glob-dot-git", "braces"])
def test_a_write_grant_reaching_another_repositorys_hooks_and_config_is_reported(tmp_path, entry):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, entry).check("--all")
    assert p.returncode == 1 and named_targets(p) == BOTH, p.stdout + p.stderr
    line = git_lines(p)[0]
    assert "sandbox.filesystem.allowWrite %s" % json.dumps(entry) in line and str(m.settings) in line, line
    assert '"Edit(~/w/r/.git/hooks/**)"' in line and '"Edit(~/w/r/.git/config)"' in line, line


@pytest.mark.parametrize("how", ["allow", "dirs"])
def test_a_file_tool_rule_and_an_added_directory_are_write_grants_too(tmp_path, how):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, **{how: ["Edit(~/w/**)" if how == "allow" else "~/w"]}).check("--all")
    assert p.returncode == 1 and named_targets(p) == BOTH, p.stdout + p.stderr


def test_a_parent_folder_holding_several_repositories_is_reported_for_each(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "group" / "s")
    p = granting(m, "~/w").check("--all")
    assert named_targets(p) == sorted(BOTH + targets_of("~/w/group/s")), p.stdout + p.stderr


@pytest.mark.parametrize("denied,left", [
    (DENY_ALL, []),
    (DENY_ALL[:2], ["~/w/r/.git/hooks"]),
    ([DENY_ALL[0], DENY_ALL[2]], ["~/w/r/.git/config"]),
    (DENY_ALL[1:], [])],
    ids=["all", "no-hooks", "no-config", "no-commondir"])
def test_a_grant_is_quiet_only_when_every_target_is_denied(tmp_path, denied, left):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w/r", deny=denied).check("--all")
    assert p.returncode == (1 if left else 0) and named_targets(p) == left, p.stdout + p.stderr
    assert bool(open_lines(p)) == (DENY_ALL[0] not in denied), p.stdout


@pytest.mark.parametrize("entry", ["~/w/r/src", "~/w/r/.git/objects", "~/w/plain"])
def test_a_grant_that_reaches_neither_is_not_reported(tmp_path, entry):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    (m.home / "w" / "plain").mkdir()
    p = granting(m, entry).check("--all")
    assert p.returncode == 0 and not git_lines(p), p.stdout + p.stderr


def route_closed(m):
    """The tool as it reads once the commondir route is closed: a repository is a finding for that file again."""
    return patched_tool(m, "route-closed", "COMMONDIR_ROUTE_OPEN = False")


def test_once_the_route_is_closed_a_writable_commondir_is_a_finding_again(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w/r", deny=DENY_ALL[1:]).check("--all", tool=route_closed(m))
    assert p.returncode == 1 and named_targets(p) == ["~/w/r/.git/commondir"] and not open_lines(p), p.stdout + p.stderr


# The sandbox holds a deny of a missing path with an empty placeholder, and Git fails on an empty commondir.
@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_no_deny_of_a_commondir_that_is_not_there_is_suggested(tmp_path, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    line = git_lines(granting(m, "~/w/r", deny=DENY_ALL[1:]).check(*flags, tool=route_closed(m)))[0]
    assert "commondir)" not in line.replace(".git/commondir)", "", 1 if flags else 0), line
    assert "narrow the grant" in line and "since a deny does not clear" not in line, line
    if flags:
        assert "Don't deny ~/w/r/.git/commondir" in line and "Git fails" in line, line


@pytest.mark.parametrize("names", [".", "../.git", "{gitdir}"], ids=["dot", "relative", "absolute"])
def test_a_commondir_that_names_its_own_folder_is_told_its_deny(tmp_path, names):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    gitdir = m.home / "w" / "r" / ".git"
    (gitdir / "commondir").write_text(names.format(gitdir=gitdir) + "\n")
    p = granting(m, "~/w/r", deny=DENY_ALL[1:]).check("--all")
    line = git_lines(p)[0]
    assert p.returncode == 1 and not open_lines(p), p.stdout + p.stderr
    assert '"Edit(~/w/r/.git/commondir)"' in line and "Don't deny" not in line, line
    p = granting(m, "~/w/r", deny=DENY_ALL).check("--all")
    assert p.returncode == 0 and not exposed_lines(p), p.stdout + p.stderr


def test_the_deny_list_for_a_repository_holds_no_commondir_that_is_not_there(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    line = git_lines(granting(m, "~/w/r").check("--all", tool=route_closed(m)))[0]
    assert '"Edit(~/w/r/.git/config)"' in line and '"Edit(~/w/r/.git/commondir)"' not in line, line


# --- the commondir route, while it is open ------------------------------------------------------------------
# One line in all, whatever the number of repositories and grants; --all lists the repositories; no exit status
# changes; no summary beside it calls the result clean.
def open_lines(p):
    return [x for x in p.stdout.splitlines() if x.startswith("OPEN ")]


def listed(p):
    """The repositories listed under the OPEN line."""
    out = p.stdout.splitlines()
    rest = out[next(i for i, x in enumerate(out) if x.startswith("OPEN ")) + 1:]
    return [x.strip() for x in itertools.takewhile(lambda x: x.startswith("  "), rest)]


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_a_writable_commondir_is_one_line_in_all_with_the_count_and_the_reason(tmp_path, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "group" / "s")
    p = granting(m, "~/w", "~/w/r", allow=["Edit(~/w/**)"]).check(*flags)
    lines = open_lines(p)
    assert len(lines) == 1, p.stdout + p.stderr
    assert "of 2 repositories " in lines[0], lines[0]
    assert "point Git at another folder's hooks and config" in lines[0] and "not closed yet" in lines[0], lines[0]
    assert "~/w" not in lines[0], lines[0]
    assert not [x for x in exposed_lines(p) if ".git/commondir" in x], p.stdout


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_a_commondir_that_is_there_has_its_own_line_beside_the_open_line(tmp_path, flags):
    # One that exists is unusual and a sign of trouble, which a count would bury.
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "s")
    (m.home / "w" / "s" / ".git" / "commondir").write_text(".\n")
    deny = ["Edit(~/w/%s/.git/%s)" % (repo, x) for repo in ("r", "s") for x in ("config", "hooks/**")]
    p = granting(m, "~/w", deny=deny).check(*flags)
    assert p.returncode == 1, p.stdout + p.stderr
    assert named_targets(p) == ["~/w/s/.git/commondir"] and len(git_lines(p)) == 1, p.stdout
    assert '"Edit(~/w/s/.git/commondir)"' in git_lines(p)[0], p.stdout
    assert len(open_lines(p)) == 1 and "of 1 repository " in open_lines(p)[0], p.stdout
    assert listed(p) == (["~/w/r"] if flags else []), p.stdout
    # With the other targets open too, it still stands alone on its line.
    p = granting(m, "~/w").check(*flags)
    own = [x for x in git_lines(p) if "~/w/s/.git/commondir" in x]
    assert p.returncode == 1 and len(own) == 1, p.stdout + p.stderr
    assert "~/w/s/.git/config" not in own[0] and "~/w/s/.git/hooks" not in own[0], own[0]


def test_one_repository_is_counted_as_one(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    assert "of 1 repository " in open_lines(granting(m, "~/w").check())[0]


def test_all_lists_the_repositories_whose_commondir_can_be_written(tmp_path):
    m = Machine(tmp_path)
    for name in ("r", "group/s", "kept"):
        git_repo(m.home / "w" / name)
    granting(m, "~/w", deny=["Edit(~/w/kept/.git/commondir)"])
    plain, every = m.check(), m.check("--all")
    assert listed(plain) == [] and "~/w/group/s" not in open_lines(plain)[0], plain.stdout
    assert "check --all" in open_lines(plain)[0], plain.stdout
    assert listed(every) == ["~/w/group/s", "~/w/r"], every.stdout + every.stderr


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_the_open_route_changes_no_exit_status(tmp_path, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w/r", deny=DENY_ALL[1:]).check(*flags)
    assert p.returncode == 0 and open_lines(p) and not exposed_lines(p), p.stdout + p.stderr
    p = granting(m, "~/w/r").check(*flags)
    assert p.returncode == 1 and open_lines(p) and git_lines(p), p.stdout + p.stderr
    p = granting(m, "~/w/r", deny=DENY_ALL).check(*flags)
    assert p.returncode == 0 and not open_lines(p), p.stdout + p.stderr


def test_no_summary_calls_the_result_clean_beside_the_open_line(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    summary = lambda p: next(x for x in p.stdout.splitlines() if x.startswith("sandbox-grants: every in-session"))
    assert "not a clean result" in summary(granting(m, "~/w/r", deny=DENY_ALL[1:]).check())
    assert "not a clean result" not in summary(granting(m, "~/w/r", deny=DENY_ALL).check())


@pytest.mark.parametrize("setting,read", [
    ("\tworktreeConfig = true", True), ("\tworktreeconfig = 1", True), ("\tworktreeConfig", True),
    ("\tworktreeConfig = false", False), ("\tworktreeConfig = off", False), ("", False)],
    ids=["true", "one", "bare", "false", "off", "unset"])
def test_config_worktree_is_a_target_where_git_reads_it(tmp_path, setting, read):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    (m.home / "w" / "r" / ".git" / "config").write_text("[core]\n\tbare = false\n[extensions]\n%s\n" % setting)
    p = granting(m, "~/w/r", deny=DENY_ALL).check("--all")
    assert named_targets(p) == (["~/w/r/.git/config.worktree"] if read else []), p.stdout + p.stderr


@pytest.mark.parametrize("read", [True, False], ids=["extension-on", "extension-off"])
def test_a_hooks_path_set_in_config_worktree_is_read_where_git_reads_it(tmp_path, read):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r", hooks_path=".husky")
    with (m.home / "w" / "r" / ".git" / "config").open("a") as fh:
        fh.write("[extensions]\n\tworktreeConfig = %s\n" % ("true" if read else "false"))
    (m.home / "w" / "r" / ".git" / "config.worktree").write_text("[core]\n\thooksPath = .own-hooks\n")
    deny = DENY_ALL + ["Edit(~/w/r/.git/config.worktree)"]
    p = granting(m, "~/w/r", deny=deny).check("--all")
    # The main checkout takes its own; a linked worktree still takes the shared one.
    assert named_targets(p) == (["~/w/r/.husky", "~/w/r/.own-hooks"] if read else ["~/w/r/.husky"]), p.stdout + p.stderr


def test_the_check_changes_no_grant(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    granting(m, "~/w")
    before = m.settings.read_text()
    assert git_lines(m.check()) and m.settings.read_text() == before


@pytest.mark.parametrize("entry", ["~/w/super/.git", "~/w/super/.git/modules/sub", "~/w/super"],
                         ids=["super-dot-git", "the-real-git-directory", "super-root"])
def test_a_submodules_real_git_directory_is_covered(tmp_path, entry):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "super")
    real = m.home / "w" / "super" / ".git" / "modules" / "sub"
    git_dir(real)
    (real / "hooks").mkdir()
    (real / "config").write_text("[core]\n")
    (m.home / "w" / "super" / "sub").mkdir()
    (m.home / "w" / "super" / "sub" / ".git").write_text("gitdir: ../.git/modules/sub\n")
    p = granting(m, entry).check("--all")
    assert p.returncode == 1 and "~/w/super/.git/modules/sub/hooks" in named_targets(p), p.stdout + p.stderr
    assert "~/w/super/.git/modules/sub/config" in named_targets(p), p.stdout


def test_a_git_file_leading_to_a_git_directory_elsewhere_in_the_grant_is_followed(tmp_path):
    m = Machine(tmp_path)
    # The folder that holds the real git directory is deeper than the search goes, so only the .git file leads to it.
    real = m.home / "w" / "store" / "1" / "2" / "3" / "4" / "5" / "r.git"
    git_dir(real)
    (real / "config").write_text("[core]\n")
    (m.home / "w" / "r").mkdir()
    (m.home / "w" / "r" / ".git").write_text("gitdir: %s\n" % real)
    p = granting(m, "~/w").check("--all")
    assert p.returncode == 1 and "~/w/store/1/2/3/4/5/r.git/hooks" in named_targets(p), p.stdout + p.stderr


@pytest.mark.parametrize("entry", ["~/w/r/.husky", "~/w/r"])
def test_a_hooks_path_folder_inside_the_grant_is_reported(tmp_path, entry):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r", hooks_path=".husky")
    (m.home / "w" / "r" / ".husky").mkdir()
    p = granting(m, entry, deny=DENY_ALL).check("--all")
    assert p.returncode == 1 and named_targets(p) == ["~/w/r/.husky"], p.stdout + p.stderr


def test_a_grant_inside_the_hooks_folder_is_told_no_deny_clears_it(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w/r/.git/hooks/pre-commit").check("--all")
    assert p.returncode == 1 and named_targets(p) == ["~/w/r/.git/hooks"], p.stdout + p.stderr
    assert "remove or narrow the grant" in git_lines(p)[0], p.stdout


def test_a_repository_the_record_names_is_found_however_deep_it_lies(tmp_path):
    m = Machine(tmp_path)
    m.record = m.home / "devel" / "mani.yaml"
    m.record.parent.mkdir(parents=True)
    m.record.write_text("projects:\n  deep:\n    path: 1/2/3/4/5/6/deep\n")
    git_repo(m.record.parent / "1/2/3/4/5/6/deep")
    p = granting(m, "~/devel").check("--all")
    assert p.returncode == 1 and "~/devel/1/2/3/4/5/6/deep/.git/hooks" in named_targets(p), p.stdout + p.stderr


def test_a_search_that_stops_short_is_a_finding(tmp_path):
    m = Machine(tmp_path)
    for i in range(40):
        (m.home / "big" / ("d%02d" % i)).mkdir(parents=True)
    p = granting(m, "~/big").check(tool=patched_tool(m, "small-cap", "GIT_WALK_CAP = 20"))
    said = [x for x in exposed_lines(p) if x.startswith("EXPOSED  ~/big holds more than 20 names")]
    assert p.returncode == 1 and len(said) == 1 and "stopped there" in said[0], p.stdout + p.stderr


# --- each seat's composed launch settings -------------------------------------------------------------------
SEAT_ENV = ("FLEET_SEAT_SETTINGS_ROOT", "FLEET_REQUESTS", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "CANONICAL_ROSTER",
            "FLEET_CANONICALS_CONFIG", "FLEET_CANONICALS_QUEUE", "FLEET_STATE")


def seated(tmp_path, launch=None, extra="", other="", grants=GRANTS):
    """A machine whose record has one seat, proj-seat, launching in the repository ~/devel/proj with the launch
    file LAUNCH (a dict; None writes no file). EXTRA adds lines to its project, OTHER adds projects."""
    m = Machine(tmp_path, grants=grants)
    m.record = m.home / "devel" / "mani.yaml"
    m.record.parent.mkdir(parents=True)
    m.record.write_text("projects:\n  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj\n"
                        "    canonicalLaunchSettings: seats/proj.json\n%s%s" % (extra, other))
    git_repo(m.record.parent / "proj")
    if launch is not None:
        write_json(m.home / ".dotlocal" / "seats" / "proj.json", launch)
    return m


def seat_check(m, *args, **kw):
    return m.check(*args, env_drop=SEAT_ENV, **kw)


@pytest.mark.parametrize("launch,says", [
    ({"sandbox": {"filesystem": {"allowWrite": ["~/.local/state"]}}}, 'allowWrite "~/.local/state"'),
    ({"permissions": {"allow": ["Edit(~/.local/state/d/**)"]}}, '"Edit(~/.local/state/d/**)"'),
    ({"permissions": {"additionalDirectories": ["~/.local/state"]}}, 'additionalDirectories "~/.local/state"'),
    ({"permissions": {"allow": ["Edit"]}}, "allows every path"),
    ({"permissions": {"defaultMode": "bypassPermissions"}}, 'permissions.defaultMode is "bypassPermissions"'),
    ({"sandbox": {"filesystem": {"disabled": True}}}, "sandbox.filesystem.disabled is true"),
    ({"sandbox": {"enabled": False}}, "sandbox.enabled is set to false"),
], ids=["allow-write", "edit-rule", "added-directory", "bare-rule", "bypass", "fs-disabled", "sandbox-off"])
def test_a_seats_launch_settings_are_held_to_the_rules(tmp_path, launch, says):
    p = seat_check(seated(tmp_path, launch))
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert says in lines[0] and "composed launch settings of seat proj-seat" in lines[0], lines[0]
    assert "~/.dotlocal/seats/proj.json" in lines[0], lines[0]


def test_a_deny_in_the_launch_file_clears_its_own_hit_and_not_the_user_settings(tmp_path):
    grant = {"sandbox": {"filesystem": {"allowWrite": ["~/.local/state"]}},
             "permissions": {"deny": ["Edit(~/.local/state/d/**)"]}}
    (tmp_path / "a").mkdir()
    p = seat_check(seated(tmp_path / "a", grant))
    assert p.returncode == 0 and not exposed_lines(p), p.stdout + p.stderr
    (tmp_path / "b").mkdir()
    m = seated(tmp_path / "b", grant)
    m.settings.write_text(json.dumps(settings_granting("~/.local/state")))
    lines = exposed_lines(seat_check(m))
    assert len(lines) == 1 and "composed launch settings" not in lines[0], lines


def test_a_launch_files_grant_of_another_repository_is_reported_and_of_its_own_is_not(tmp_path):
    m = seated(tmp_path, {"sandbox": {"filesystem": {"allowWrite": ["~/devel/proj", "~/devel/other"]}}})
    git_repo(m.record.parent / "other")
    p = seat_check(m, "--all")
    assert p.returncode == 1 and named_targets(p) == targets_of("~/devel/other"), \
        p.stdout + p.stderr
    assert "~/.dotlocal/seats/proj.json" in git_lines(p)[0], p.stdout


def test_a_seat_in_a_worktree_owns_the_main_repositorys_git_directory(tmp_path):
    m = seated(tmp_path, {"sandbox": {"filesystem": {"allowWrite": ["~/devel/main"]}}})
    main = git_repo(m.record.parent / "main")
    wt = main / ".git" / "worktrees" / "proj"
    wt.mkdir(parents=True)
    (wt / "commondir").write_text("../..\n")
    (wt / "gitdir").write_text("%s\n" % (m.record.parent / "proj" / ".git"))
    shutil.rmtree(m.record.parent / "proj" / ".git")
    (m.record.parent / "proj" / ".git").write_text("gitdir: %s\n" % wt)
    p = seat_check(m)
    assert p.returncode == 0 and not git_lines(p), p.stdout + p.stderr


def test_a_repository_files_grant_of_its_own_repository_is_not_another(tmp_path):
    m = seated(tmp_path, {})
    git_repo(m.record.parent / "other")
    write_json(m.record.parent / "proj" / ".claude" / "settings.json",
               {"sandbox": {"filesystem": {"allowWrite": ["~/devel/proj", "~/devel/other"]}}})
    p = seat_check(m, "--all")
    assert named_targets(p) == targets_of("~/devel/other"), p.stdout + p.stderr


def test_the_user_settings_reach_every_session_so_no_repository_is_its_own(tmp_path):
    m = granting(seated(tmp_path, {}), "~/devel/proj")
    p = seat_check(m, "--all")
    assert named_targets(p) == targets_of("~/devel/proj"), p.stdout + p.stderr


def test_what_the_record_composes_leaves_only_commondir_and_is_still_held_to_kept_out(tmp_path):
    m = seated(tmp_path, {}, extra="    canonicalWrites: [other]\n    canonicalData: [~/.local/state]\n",
               other="  other:\n    path: other\n")
    git_repo(m.record.parent / "other")
    p = seat_check(m, "--all")
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert not git_lines(p) and listed(p) == ["~/devel/other", "~/devel/proj"], p.stdout
    assert "~/.local/state/d" in lines[0] and "the fleet record" in lines[0], lines[0]


@pytest.mark.parametrize("launch,why", [(None, "missing or unreadable"), ("[1]", "not valid JSON")],
                         ids=["missing", "not-an-object"])
def test_a_seat_whose_settings_cannot_be_composed_is_a_line(tmp_path, launch, why):
    m = seated(tmp_path)
    if launch:
        (m.home / ".dotlocal" / "seats").mkdir(parents=True)
        (m.home / ".dotlocal" / "seats" / "proj.json").write_text(launch)
    m.settings.write_text(json.dumps(settings_granting("~/.local/state")))
    p = seat_check(m)
    assert p.returncode == 2 and len(exposed_lines(p)) == 1, p.stdout + p.stderr
    assert "seat proj-seat" in p.stderr and why in p.stderr, p.stderr


REPO_GRANT = {"sandbox": {"filesystem": {"allowWrite": ["~/repo-grant"]}}}


@pytest.mark.parametrize("managed_on", [False, True], ids=["managed-silent", "managed-allows"])
def test_a_seat_launched_admin_required_has_inert_repository_grants(tmp_path, managed_on):
    m = seated(tmp_path, {"sandbox": {"allowUnsandboxedCommands": False}}, extra="    claudeLocalSettings: c/proj.json\n")
    write_json(m.record.parent / "proj" / ".claude" / "settings.local.json", REPO_GRANT)
    if managed_on:
        managed(m, "managed-settings.json", {"sandbox": {"allowUnsandboxedCommands": True}})
    p = seat_check(m)
    inert = [x for x in p.stdout.splitlines() if x.startswith("INERT")]
    if managed_on:
        assert not inert, p.stdout
    else:
        assert p.returncode == 1 and len(inert) == 1, p.stdout + p.stderr
        assert "~/repo-grant" in inert[0] and "seat proj-seat" in inert[0], inert[0]


# A guard, not a new behavior: a record with no canonicalLaunchSettings composes nothing.
def test_a_record_without_launch_settings_composes_nothing(tmp_path):
    m = Machine(tmp_path)
    m.record.parent.mkdir(parents=True)
    # Composing would refuse this seat (canonicalWrites names no project), so a composed reading would show.
    m.record.write_text("projects:\n  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj\n"
                        "    canonicalWrites: [nowhere]\n")
    p = seat_check(m)
    assert p.returncode == 0 and "every in-session grant (3)" in p.stdout and not p.stderr, p.stdout + p.stderr
    assert not exposed_lines(p), p.stdout


# --- a plain check prints one line for each grant; --all prints every repository ------------------------------
def test_a_plain_check_prints_one_line_for_each_grant_with_the_count_and_an_example(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "group" / "s")
    p = granting(m, "~/w", allow=["Edit(~/w/group/**)"]).check()
    lines = git_lines(p)
    assert p.returncode == 1 and len(lines) == 2, p.stdout + p.stderr
    wide, narrow = sorted(lines, key=lambda x: "permissions.allow" in x)
    assert 'sandbox.filesystem.allowWrite "~/w"' in wide and str(m.settings) in wide, wide
    assert "2 repositories, e.g. ~/w/r" in wide and "~/w/group/s" not in wide, wide
    assert "1 repository, e.g. ~/w/group/s" in narrow, narrow
    assert "check --all" in wide and ".git/hooks" not in wide, wide


def test_a_long_example_is_left_out_and_the_count_stays(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / ("n" * 80))
    p = granting(m, "~/w").check()
    lines = git_lines(p)
    assert len(lines) == 1 and "1 repository" in lines[0] and "e.g." not in lines[0], p.stdout + p.stderr
    assert "n" * 80 not in lines[0], lines[0]


@pytest.mark.parametrize("entry,says,unsaid", [
    ("~/w/r", "--all prints each deny", "since a deny does not clear"),
    ("~/w/r/.git/hooks/pre-commit", "since a deny does not clear a grant inside it", "prints each deny")],
    ids=["deny-closes-it", "inside-the-hooks"])
def test_the_line_for_a_grant_says_what_closes_it(tmp_path, entry, says, unsaid):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    line = git_lines(granting(m, entry).check())[0]
    assert says in line and unsaid not in line, line


@pytest.mark.parametrize("entry,code", [("~/w", 1), ("~/w/plain", 0)], ids=["exposed", "clean"])
def test_the_exit_status_is_the_same_with_and_without_all(tmp_path, entry, code):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "s")
    (m.home / "w" / "plain").mkdir()
    granting(m, entry)
    plain, every = m.check(), m.check("--all")
    assert (plain.returncode, every.returncode) == (code, code), plain.stdout + every.stdout + every.stderr
    assert (len(git_lines(plain)), len(git_lines(every))) == ((1, 2) if code else (0, 0)), every.stdout


# --- a seat that isn't composed is named ----------------------------------------------------------------------
UNCHECKED = "no canonicalLaunchSettings"


def unchecked(p):
    return [x for x in p.stdout.splitlines() if UNCHECKED in x]


@pytest.mark.parametrize("composes", [True, False], ids=["beside-a-composed-seat", "no-seat-composed"])
def test_each_seat_that_is_not_composed_is_named_in_one_line_and_exits_0(tmp_path, composes):
    other = ("  b:\n    path: b\n    canonical: b-seat\n  c:\n    path: c\n    canonical: c-seat\n"
             "  noseat:\n    path: noseat\n")
    m = seated(tmp_path, {}, other=other)
    if not composes:
        m.record.write_text(m.record.read_text().replace("    canonicalLaunchSettings: seats/proj.json\n", ""))
    p = seat_check(m)
    lines = unchecked(p)
    assert p.returncode == 0 and len(lines) == 1 and not p.stderr, p.stdout + p.stderr
    assert lines[0].startswith("note: ") and "not checked" in lines[0], lines[0]
    named = lines[0].rsplit(": ", 1)[1].split(", ")
    assert named == (["b-seat", "c-seat"] if composes else ["b-seat", "c-seat", "proj-seat"]), lines[0]


def test_no_line_names_a_seat_when_every_seat_is_composed_or_repos_are_not_read(tmp_path):
    m = seated(tmp_path, {})
    assert not unchecked(seat_check(m))
    m.record.write_text(m.record.read_text() + "  b:\n    path: b\n    canonical: b-seat\n")
    assert not unchecked(seat_check(m, "--no-repos"))


# --- the folders the domain declares are not checked --------------------------------------------------------
# ~/.dotlocal/sandbox-grants/skip names folders the tool must not open, list or stat. A printed line proves
# nothing about that, so two recorders watch the calls: one in the tool's own process, under os and open, and,
# where strace can run, one under every process the check starts.
SKIP = ".dotlocal/sandbox-grants/skip"

RECORDER = r'''import builtins, importlib.machinery, importlib.util, io, json, os, sys
sys.dont_write_bytecode = True
log = os.open(os.environ["CALL_LOG"], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)


def watch(mod, name, follows):
    real = getattr(mod, name)

    def call(path=".", *args, **kw):
        if not isinstance(path, int):
            follow = follows and kw.get("follow_symlinks", True)
            os.write(log, (json.dumps([name, os.path.join(os.getcwd(), os.fsdecode(path)), follow]) + "\n").encode())
        return real(path, *args, **kw)

    setattr(mod, name, call)


for name, follows in (("lstat", False), ("readlink", False), ("stat", True), ("listdir", True),
                      ("scandir", True), ("open", True), ("access", True)):
    watch(os, name, follows)
watch(builtins, "open", True)
watch(io, "open", True)
loader = importlib.machinery.SourceFileLoader("sandbox_grants_rec", os.environ["TOOL_UNDER_TEST"])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sandbox_grants_rec", loader))
loader.exec_module(mod)
sys.platform = os.environ.get("FAKE_PLATFORM") or sys.platform
sys.exit(mod.main(sys.argv[1:]))
'''


def declare(m, *lines):
    f = m.home / SKIP
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(x + "\n" for x in lines))
    return f


def not_checked(p):
    return [x for x in p.stdout.splitlines() if x.startswith("NOT CHECKED")]


def private_machine(tmp_path):
    """A machine with a folder ~/.cache/private holding repositories, and every way the check could get into it:
    grants above it, inside it and through a link, a .git file that names a Git directory in it, a core.hooksPath
    in it, record projects and a data folder in it, a seat launched in it and a repository settings file that is a
    link into it. Returns (machine, the folder)."""
    m = Machine(tmp_path, grants=GRANTS + [row("p", "write", "~/.cache/private/state")])
    priv = m.home / ".cache" / "private"
    git_repo(priv / "repo")
    git_dir(priv / "bare.git")
    (priv / "state").mkdir()
    (priv / "hooks").mkdir()
    write_json(priv / "settings.json", {"sandbox": {"filesystem": {"allowWrite": ["~/never-read"]}}})
    w = m.home / "w"
    git_repo(w / "r", hooks_path=str(priv / "hooks"))
    (w / "link").symlink_to(priv)
    (w / "gitfile").mkdir()
    (w / "gitfile" / ".git").write_text("gitdir: %s\n" % (priv / "repo" / ".git"))
    m.record = m.home / "devel" / "mani.yaml"
    m.record.parent.mkdir(parents=True)
    m.record.write_text(
        "projects:\n  inside:\n    path: %s\n    canonical: in-seat\n    canonicalLaunchDir: ../.cache/private/repo\n"
        "  proj:\n    path: proj\n    canonical: proj-seat\n    canonicalLaunchDir: proj\n"
        "    canonicalLaunchSettings: seats/proj.json\n    canonicalData: [~/.cache/private/state]\n"
        "    claudeLocalSettings: c/proj.json\n" % (priv / "repo"))
    git_repo(m.record.parent / "proj")
    write_json(m.home / ".dotlocal" / "seats" / "proj.json",
               {"sandbox": {"filesystem": {"allowWrite": ["~/w/link/repo"]}, "allowUnsandboxedCommands": False}})
    granting(m, "~/.cache", "~/.cache/private/repo", "~/w", "~/w/link", "~/w/link/repo/.git/hooks",
             "~/.cache/priv*/repo", allow=["Edit(~/w/*/repo/**)", "Edit(~/.cache/private/**)"],
             deny=["Edit(~/w/link/**)"])
    s = json.loads(m.settings.read_text())
    s["sandbox"]["filesystem"]["allowWrite"].append("~/.cache/private/state")
    m.settings.write_text(json.dumps(s))
    return m, priv


def resolved(path, follow):
    path = os.path.normpath(path)
    return os.path.realpath(path) if follow else os.path.join(os.path.realpath(os.path.dirname(path)),
                                                              os.path.basename(path))


def assert_untouched(calls, folder):
    """No call in CALLS, (name, path, follows a final link), is on anything in FOLDER, nor lists, opens or
    follows into FOLDER itself. A look at the folder's own name without following it is allowed: that is how a
    declared folder that is a link is told apart."""
    real = os.path.realpath(folder)
    bad = [(name, path) for name, path, follow in calls
           if (r := resolved(path, follow)).startswith(real + "/") or (r == real and follow)]
    assert calls and not bad, "called in %s: %s" % (folder, sorted(set(bad))[:20])


def recorded_check(m, *args, platform=""):
    wrapper = m.tmp / "recorder.py"
    wrapper.write_text(RECORDER)
    log = m.tmp / "calls"
    log.unlink(missing_ok=True)
    git = m.bin / "git"
    git.write_text('#!/bin/sh\nprintf "%%s\\n" "$PWD $*" >>"%s"\nexit 1\n' % (m.tmp / "git-calls"))
    git.chmod(0o755)
    p = seat_check(m, *args, tool=wrapper, env_extra={"CALL_LOG": str(log), "TOOL_UNDER_TEST": str(TOOL),
                                                       "FAKE_PLATFORM": platform})
    calls = [json.loads(x) for x in log.read_text().splitlines()]
    assert not (m.tmp / "git-calls").exists(), "git was started: " + (m.tmp / "git-calls").read_text()
    return p, calls


@pytest.mark.parametrize("flags", [(), ("--all",), ("--no-repos",)], ids=["plain", "all", "no-repos"])
def test_nothing_in_a_declared_folder_is_opened_listed_or_statted(tmp_path, flags):
    m, priv = private_machine(tmp_path)
    declare(m, "# private", "", "~/.cache/private")
    p, calls = recorded_check(m, *flags)
    assert_untouched(calls, priv)
    assert len(not_checked(p)) == 1 and "~/.cache/private" in not_checked(p)[0], p.stdout + p.stderr
    assert "Traceback" not in p.stderr and "never-read" not in p.stdout, p.stdout + p.stderr


def test_the_recorder_sees_a_check_that_is_not_told_to_skip_the_folder(tmp_path):
    m, priv = private_machine(tmp_path)
    _, calls = recorded_check(m)
    with pytest.raises(AssertionError, match="called in"):
        assert_untouched(calls, priv)


STRACE_CALL = re.compile(r'^\d+ +(\w+)\((?:AT_FDCWD(?:<[^>]*>)?, )?"((?:[^"\\]|\\.)*)"(.*)$')


# strace's own errors, which start with its name. "strace: Process 12 attached" is a note, not an error.
STRACE_FAULT = re.compile(r"^(?:\S*/)?strace: (?!Process \d)(.*)$", re.M)


def traced_check(m, strace):
    """One seat check under STRACE. Returns (result, calls, strace's own error or "")."""
    log = m.tmp / "strace.log"
    log.unlink(missing_ok=True)
    wrapper = m.tmp / "traced.py"
    wrapper.write_text("import os, sys\nos.execv(%r, [%r, '-f', '-s', '4096', '-e', 'trace=%%file', '-o', %r, sys.executable, "
                       "%r, *sys.argv[1:]])\n" % (strace, strace, str(log), str(TOOL)))
    p = seat_check(m, tool=wrapper)
    calls = []
    for line in log.read_text(errors="replace").splitlines() if log.exists() else []:
        found = STRACE_CALL.match(line)
        if found and found[2].startswith("/") and found[1] != "execve":
            name, path, rest = found.groups()
            follow = not (name.startswith(("lstat", "readlink")) or "AT_SYMLINK_NOFOLLOW" in rest or "O_NOFOLLOW" in rest)
            calls.append((name, path, follow))
    fault = STRACE_FAULT.search(p.stderr)
    return p, calls, fault[1] if fault else ""


def assert_traced_untouched(m, strace, folder):
    """No process of the check looks into FOLDER. strace itself can fail on a loaded machine. Then the calls it
    did record are still judged, the check runs once more, and a second failure is a skip: nothing was measured,
    which is neither a pass nor a fault of the check."""
    for _ in range(2):
        p, calls, fault = traced_check(m, strace)
        if calls or not fault:
            assert_untouched(calls, folder)
        if not fault:
            assert not_checked(p), p.stdout + p.stderr
            return
    pytest.skip("nothing was measured: strace itself failed twice, last with: " + fault)


def test_no_process_the_check_starts_looks_into_a_declared_folder(tmp_path):
    strace = shutil.which("strace")
    if not strace or subprocess.run([strace, "-f", "-o", os.devnull, "true"], capture_output=True).returncode:
        pytest.skip("strace cannot run here")
    m, priv = private_machine(tmp_path)
    declare(m, "~/.cache/private")
    assert_traced_untouched(m, strace, priv)


# A stand-in for strace. Each run takes the next word of its plan: "fault" records one harmless call and fails as
# strace does under load, "bad" records a look into the folder and fails the same way, "good" runs the check.
STRACE_STAND_IN = r'''#!%(python)s
import os, sys
plan = %(plan)r
with open(%(count)r, "a+") as f:
    f.write("x")
    f.seek(0)
    step = plan[len(f.read()) - 1]
args = sys.argv[1:]
path = %(folder)r + "/repo" if step == "bad" else "/"
with open(args[args.index("-o") + 1], "w") as f:
    f.write('12 openat(AT_FDCWD, "%%s", O_RDONLY) = 3\n' %% path)
if step == "good":
    rest = args[args.index("-o") + 2:]
    os.execv(rest[0], rest)
sys.stderr.write("strace: ptrace(PTRACE_LISTEN, pid:12, sig:0): Input/output error\n")
sys.exit(1)
'''


@pytest.mark.parametrize("plan, outcome", [(["good"], "passes"), (["fault", "good"], "passes"),
                                           (["fault", "fault"], "skips"), (["bad", "good"], "fails"),
                                           (["fault", "bad"], "fails")], ids=lambda x: x if isinstance(x, str) else "-".join(x))
def test_a_failure_of_strace_is_no_pass_and_hides_no_finding(tmp_path, plan, outcome):
    m, priv = private_machine(tmp_path)
    declare(m, "~/.cache/private")
    stand_in = m.tmp / "strace"
    count = m.tmp / "strace-runs"
    stand_in.write_text(STRACE_STAND_IN % {"python": sys.executable, "plan": plan, "count": str(count), "folder": str(priv)})
    stand_in.chmod(0o755)
    if outcome == "skips":
        with pytest.raises(pytest.skip.Exception, match="nothing was measured"):
            assert_traced_untouched(m, str(stand_in), priv)
    else:
        try:
            if outcome == "passes":
                assert_traced_untouched(m, str(stand_in), priv)
            else:
                with pytest.raises(AssertionError, match="called in"):
                    assert_traced_untouched(m, str(stand_in), priv)
        except pytest.skip.Exception as e:      # else a case that must pass or fail would only show as skipped
            pytest.fail("skipped, where it must not: %s" % e)
    assert len(count.read_text()) == (1 if plan[0] in ("good", "bad") else 2)


@pytest.mark.parametrize("linked", ["the-folder", "a-parent"])
def test_a_declared_folder_reached_by_its_real_path_is_not_looked_into(tmp_path, linked):
    m = Machine(tmp_path)
    real = m.home / "data" / "private"
    git_repo(real / "repo")
    if linked == "the-folder":
        (m.home / "alias").symlink_to(real)
        declare(m, "~/alias")
    else:
        (m.home / "alias").symlink_to(m.home / "data")
        declare(m, "~/alias/private")
    granting(m, "~/data", "~/data/private/repo")
    p, calls = recorded_check(m)
    assert_untouched(calls, real)
    assert not git_lines(p) and len(not_checked(p)) == 1, p.stdout + p.stderr
    # A repository beside it gives the grant over the real path a line, which names the folder it reaches.
    git_repo(m.home / "data" / "beside")
    p, calls = recorded_check(m)
    assert_untouched(calls, real)
    lines = git_lines(p)
    assert len(lines) == 1 and "not checked: ~/alias" in lines[0], p.stdout + p.stderr


def test_each_declared_folder_prints_its_line_on_every_run(tmp_path):
    m = Machine(tmp_path)
    (m.home / "p").mkdir()
    declare(m, "~/p/", "%s/absent" % m.home)
    p = m.check("--no-repos")
    assert p.returncode == 0, p.stdout + p.stderr
    assert [x.split()[2] for x in not_checked(p)] == ["~/p", "~/absent"], p.stdout
    last = p.stdout.splitlines()[-1]
    assert "every in-session grant" in last and "2 declared folders were not checked" in last, last
    assert "not shown clean" in last, last
    m.settings.write_text(json.dumps({"sandbox": {"enabled": True}}))
    p = m.check()
    assert p.returncode == 1 and len(not_checked(p)) == 2, p.stdout + p.stderr
    m.grants.write_text("[")
    p = m.check()
    assert p.returncode == 2 and len(not_checked(p)) == 2, p.stdout + p.stderr


def test_a_path_with_a_space_a_comma_or_a_semicolon_in_a_name_is_one_path(tmp_path):
    m = Machine(tmp_path)
    (m.home / "My Data, old; ~x").mkdir()
    declare(m, "~/My Data, old; ~x")
    p = m.check("--no-repos")
    assert p.returncode == 0 and len(not_checked(p)) == 1, p.stdout + p.stderr
    assert "no such folder" not in not_checked(p)[0], p.stdout


NO_SUCH = "no such folder exists here, so check the spelling"


def test_a_declared_folder_that_is_not_there_says_so_and_keeps_the_exit_status(tmp_path):
    m = Machine(tmp_path)
    (m.home / "there").mkdir()
    (m.home / "to-there").symlink_to(m.home / "there")
    (m.home / "to-nothing").symlink_to(m.home / "gone")
    (m.home / "file").write_text("x")
    declare(m, "~/there", "~/to-there", "~/absent", "~/nope/below", "~/to-nothing", "~/file/below")
    p = m.check("--no-repos")
    assert p.returncode == 0, p.stdout + p.stderr
    said = {x.split()[2]: NO_SUCH in x for x in not_checked(p)}
    assert said == {"~/there": False, "~/to-there": False, "~/absent": True, "~/nope/below": True,
                    "~/to-nothing": True, "~/file/below": True}, p.stdout


def test_whether_a_folder_inside_a_declared_one_is_there_is_not_looked_at(tmp_path):
    m = Machine(tmp_path)
    (m.home / "p").mkdir()
    declare(m, "~/p", "~/p/absent")
    p, calls = recorded_check(m, "--no-repos")
    assert_untouched(calls, m.home / "p")
    assert p.returncode == 0 and len(not_checked(p)) == 2 and NO_SUCH not in p.stdout, p.stdout + p.stderr


def test_a_pattern_directly_below_a_declared_folder_does_not_list_it(tmp_path):
    m = Machine(tmp_path)
    priv = m.home / "data" / "private"
    (priv / "one").mkdir(parents=True)
    declare(m, "~/data/private")
    granting(m, "~/data/private/*")
    p, calls = recorded_check(m)
    assert_untouched(calls, priv)
    assert len(not_checked(p)) == 1, p.stdout + p.stderr


@pytest.mark.parametrize("target,entry", [
    ("../data/private", "~/w/rel"), ("../data/private", "~/w/rel/repo"), ("../data/beside/../private", "~/w/rel"),
    ("private", "~/data/rel")], ids=["up", "up-and-into", "up-twice", "beside"])
def test_a_relative_link_into_a_declared_folder_is_not_followed_in(tmp_path, target, entry):
    m = Machine(tmp_path)
    priv = m.home / "data" / "private"
    git_repo(priv / "repo")
    (m.home / "data" / "beside").mkdir()
    link = m.home / entry[2:].split("/repo")[0]
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(target)
    declare(m, "~/data/private")
    granting(m, entry)
    p, calls = recorded_check(m)
    assert_untouched(calls, priv)
    assert not git_lines(p) and len(not_checked(p)) == 1, p.stdout + p.stderr


@pytest.mark.parametrize("platform,touched", [("darwin", False), ("linux", True)])
def test_on_macos_a_declared_folder_is_told_apart_without_regard_to_case(tmp_path, platform, touched):
    # The line spells the folder in another case than the disk has: one folder on macOS, two on Linux.
    m = Machine(tmp_path)
    real = m.home / "data" / "private"
    git_repo(real / "repo")
    declare(m, "~/DATA/Private")
    granting(m, "~/data")
    p, calls = recorded_check(m, platform=platform)
    if touched:
        with pytest.raises(AssertionError, match="called in"):
            assert_untouched(calls, real)
    else:
        assert_untouched(calls, real)
    assert bool(git_lines(p)) == touched, p.stdout + p.stderr


@pytest.mark.parametrize("how", ["the-file", "the-drop-in-folder", "a-drop-in"])
def test_a_managed_settings_file_that_links_into_a_declared_folder_is_exit_2(tmp_path, how):
    m = Machine(tmp_path)
    priv = m.home / "private"
    (priv / "d").mkdir(parents=True)
    write_json(priv / "d" / "50-x.json", {"sandbox": {"enabled": False}})
    if how == "the-file":
        (m.managed / "managed-settings.json").symlink_to(priv / "d" / "50-x.json")
    elif how == "the-drop-in-folder":
        (m.managed / "managed-settings.d").symlink_to(priv / "d")
    else:
        (m.managed / "managed-settings.d").mkdir()
        (m.managed / "managed-settings.d" / "50-x.json").symlink_to(priv / "d" / "50-x.json")
    declare(m, "~/private")
    p, calls = recorded_check(m, "--no-repos")
    assert_untouched(calls, priv)
    assert p.returncode == 2 and "managed settings" in p.stderr and "not checked" in p.stderr, p.stdout + p.stderr


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_the_line_for_a_grant_above_a_declared_folder_says_it_is_not_all_of_it(tmp_path, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    git_repo(m.home / "w" / "private" / "hidden")
    git_repo(m.home / "other" / "o")
    declare(m, "~/w/private")
    p = granting(m, "~/w", "~/other").check(*flags)
    lines = git_lines(p)
    above = [x for x in lines if '"~/w"' in x]
    beside = [x for x in lines if '"~/other"' in x]
    assert above and beside and "hidden" not in p.stdout, p.stdout + p.stderr
    assert all("not checked: ~/w/private" in x for x in above), above
    assert not any("not checked:" in x for x in beside), beside


def test_a_row_inside_a_declared_folder_is_not_called_missing(tmp_path):
    m = Machine(tmp_path, grants=GRANTS + [row("p", "write", "~/p/state")])
    (m.home / "p" / "state").mkdir(parents=True)
    declare(m, "~/p")
    p = m.check("--no-repos")
    assert p.returncode == 0 and "NO DIR" not in p.stdout, p.stdout + p.stderr


def test_without_a_list_no_line_says_not_checked(tmp_path):
    m = Machine(tmp_path)
    for text in (None, "# nothing declared\n\n"):
        if text:
            declare(m).write_text(text)
        p = m.check("--no-repos")
        assert p.returncode == 0 and "not checked:" not in p.stdout and "NOT CHECKED" not in p.stdout, p.stdout
        assert "declared folder" not in p.stdout, p.stdout


BAD_ENTRIES = ["relative/path", "~", "~someone/x", "$HOME/x", '"~/x"', "~/x/*", "~/x/**", "~/x/{a,b}", "~/x/?",
               "~/x/[ab]", "~/x/../y", "~/x/./y", "~/x # why", "~/x\0y", b"~/\xff",
               "~/x ~/y", "/x /y", "~/x\t~/y", "~/x,~/y", "~/x, /y", "~/x;~/y", "~/x;/y", "~/x#why", "~/x}"]


def walk_did_not_start(m, p, calls, says):
    assert p.returncode == 2 and says in p.stderr, p.stdout + p.stderr
    assert not p.stdout, p.stdout
    assert not [c for c in calls if c[0] in ("scandir", "listdir") and c[1].startswith(str(m.home))], calls


@pytest.mark.parametrize("entry", BAD_ENTRIES, ids=[repr(x) for x in BAD_ENTRIES])
def test_an_entry_that_cannot_be_read_stops_the_check_before_any_walk(tmp_path, entry):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    granting(m, "~/w")
    declare(m).write_bytes(b"~/fine\n" + (entry if isinstance(entry, bytes) else entry.encode()) + b"\n")
    p, calls = recorded_check(m)
    walk_did_not_start(m, p, calls, "sandbox-grants/skip")
    if isinstance(entry, str):
        assert "line 2" in p.stderr, p.stderr


@pytest.mark.parametrize("how", ["folder", "dangling", "unreadable", "parent-is-a-file", "parent-dangles",
                                 "grandparent-dangles"])
def test_a_list_that_cannot_be_read_stops_the_check_before_any_walk(tmp_path, how):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    granting(m, "~/w")
    f = m.home / SKIP
    if how == "grandparent-dangles":
        f.parent.parent.symlink_to(tmp_path / "gone")
    elif how.startswith("parent"):
        f.parent.parent.mkdir(parents=True)
        f.parent.write_text("x") if how == "parent-is-a-file" else f.parent.symlink_to(tmp_path / "gone")
    else:
        f.parent.mkdir(parents=True)
        if how == "folder":
            f.mkdir()
        elif how == "dangling":
            f.symlink_to(tmp_path / "gone")
        else:
            if os.geteuid() == 0:
                pytest.skip("root reads any file")
            f.write_text("~/p\n")
            f.chmod(0)
    p, calls = recorded_check(m)
    walk_did_not_start(m, p, calls, "sandbox-grants")


def test_the_texts_name_the_file_of_folders_not_checked():
    for doc in ("docs/reference/private-layer.md", "docs/reference/sandbox-grants.md",
                source_path("dot_claude/tooling-reference.md"), source_path("dot_claude/skills/sandbox-grants/SKILL.md"),
                source_path("private_dot_local/bin/executable_sandbox-grants")):
        assert "~/.dotlocal/sandbox-grants/skip" in (REPO / doc).read_text(), doc


# --- a planted commondir --------------------------------------------------------------------------------------
# A commondir that names another folder makes Git take that folder's config and hooks. No deny undoes it.
def evil_folder(m):
    """A Git directory outside every grant, whose config is the planter's."""
    evil = m.home / "elsewhere" / "evil" / ".git"
    git_dir(evil)
    (evil / "config").write_text("[evil]\n\tran = yes\n")
    return evil


def planted_lines(p, gitdir="~/w/r/.git"):
    return [x for x in exposed_lines(p) if x.startswith("EXPOSED  %s/commondir " % gitdir)]


def assert_planted(p, gitdir="~/w/r/.git"):
    assert p.returncode == 1 and len(planted_lines(p, gitdir)) == 1, p.stdout + p.stderr
    line = planted_lines(p, gitdir)[0]
    assert "Run no Git command" in line and "have a person look at the file" in line, line
    assert "Edit(" not in line and "deny in" not in line, line
    return line


def git_reads(m, repo, key):
    env = {**os.environ, "HOME": str(m.home), "GIT_CONFIG_NOSYSTEM": "1"}
    for k in [k for k in env if k.startswith("GIT_") and k != "GIT_CONFIG_NOSYSTEM"]:
        env.pop(k)
    return subprocess.run(["git", "-C", str(repo), "config", key], env=env, capture_output=True,
                          text=True, timeout=20).stdout.strip()


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_a_planted_commondir_in_a_git_folder_with_no_refs_does_not_hide_the_repository(tmp_path, flags):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    (repo / ".git" / "commondir").write_text("%s\n" % evil_folder(m))
    (repo / ".git" / "refs").rmdir()
    assert git_reads(m, repo, "evil.ran") == "yes"  # Git takes the planted folder's config
    assert_planted(granting(m, "~/w/r").check(*flags))


def test_a_planted_commondir_behind_a_git_file_is_reported_in_the_real_git_directory(tmp_path):
    m = Machine(tmp_path)
    real = m.home / "w" / "store" / "1" / "2" / "3" / "4" / "5" / "r.git"
    git_dir(real)
    (real / "commondir").write_text("%s\n" % evil_folder(m))
    (m.home / "w" / "r").mkdir()
    (m.home / "w" / "r" / ".git").write_text("gitdir: %s\n" % real)
    line = assert_planted(granting(m, "~/w").check(), "~/w/store/1/2/3/4/5/r.git")
    assert "~/w/r" in line, line


@pytest.mark.parametrize("how", ["other", "evil-after-a-name", "empty", "too-long", "fifo", "link", "unreadable",
                                 "record-under-worktrees"])
def test_a_planted_commondir_stays_a_finding_whatever_is_denied(tmp_path, how):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    f, evil = repo / ".git" / "commondir", evil_folder(m)
    if how in ("other", "record-under-worktrees"):
        f.write_text("%s\n" % evil)
    elif how == "evil-after-a-name":  # a name before a .. can be made a link afterwards
        f.write_text("hooks/..\n")
    elif how == "empty":
        f.write_text("")
    elif how == "too-long":
        f.write_text("./" * 5000 + "\n")
    elif how == "fifo":
        os.mkfifo(f)
    elif how == "link":
        (repo / ".git" / "dot").write_text(".\n")
        f.symlink_to("dot")
    else:
        if os.geteuid() == 0:
            pytest.skip("root reads every file")
        f.write_text(".\n")
        f.chmod(0)
    p = run_to_a_verdict(granting(m, "~/w/r", deny=DENY_ALL), "--all")
    line = assert_planted(p)
    assert "in ~/w/r" in line, line
    if how == "other":
        assert "~/elsewhere/evil/.git" in line, line
    assert not open_lines(p), p.stdout


def test_a_planted_commondir_in_a_linked_worktrees_record_is_reported(tmp_path):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    record = repo / ".git" / "worktrees" / "t"
    record.mkdir(parents=True)
    (record / "HEAD").write_text("ref: refs/heads/t\n")
    (record / "commondir").write_text("%s\n" % evil_folder(m))
    (m.home / "w" / "t").mkdir()
    (m.home / "w" / "t" / ".git").write_text("gitdir: %s\n" % record)
    assert_planted(granting(m, "~/w/t").check(), "~/w/r/.git/worktrees/t")


def test_the_commondir_git_writes_for_a_linked_worktree_is_no_finding(tmp_path):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    record = repo / ".git" / "worktrees" / "t"
    record.mkdir(parents=True)
    (record / "HEAD").write_text("ref: refs/heads/t\n")
    (record / "commondir").write_text("../..\n")
    (m.home / "w" / "t").mkdir()
    (m.home / "w" / "t" / ".git").write_text("gitdir: %s\n" % record)
    for entry in ("~/w", "~/w/r/.git/worktrees/t"):
        p = granting(m, entry).check("--all")
        assert not [x for x in exposed_lines(p) if "worktrees/t" in x], p.stdout + p.stderr


# --- a session's own repository -------------------------------------------------------------------------------
OWN_COUNTED = "of them a session's own"


def own_repo(tmp_path, commondir=None, deny=()):
    launch = {"sandbox": {"filesystem": {"allowWrite": ["~/devel/proj"]}}, "permissions": {"deny": list(deny)}}
    m = seated(tmp_path, launch)
    if commondir is not None:
        (m.record.parent / "proj" / ".git" / "commondir").write_text(commondir + "\n")
    return m


def test_a_planted_commondir_in_a_sessions_own_repository_is_reported(tmp_path):
    m = own_repo(tmp_path, deny=["Edit(~/devel/proj/.git/commondir)"])
    (m.record.parent / "proj" / ".git" / "commondir").write_text("%s\n" % evil_folder(m))
    assert_planted(seat_check(m), "~/devel/proj/.git")


def test_a_commondir_naming_its_own_folder_in_a_sessions_own_repository_is_a_finding_until_denied(tmp_path):
    (tmp_path / "a").mkdir()
    p = seat_check(own_repo(tmp_path / "a", "."), "--all")
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "the session's own repository (~/devel/proj/.git/commondir)" in lines[0], p.stdout
    assert '"Edit(~/devel/proj/.git/commondir)"' in lines[0], p.stdout
    (tmp_path / "b").mkdir()
    p = seat_check(own_repo(tmp_path / "b", ".", deny=["Edit(~/devel/proj/.git/commondir)"]))
    assert p.returncode == 0 and not exposed_lines(p), p.stdout + p.stderr


def test_a_missing_commondir_in_a_sessions_own_repository_is_counted_in_the_open_line(tmp_path):
    p = seat_check(own_repo(tmp_path), "--all")
    assert p.returncode == 0 and not exposed_lines(p) and len(open_lines(p)) == 1, p.stdout + p.stderr
    assert "1 of them a session's own" in open_lines(p)[0] and "may be written" in open_lines(p)[0], p.stdout
    assert listed(p) == ["~/devel/proj"], p.stdout


def test_no_own_repository_is_counted_where_no_session_has_one(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    assert OWN_COUNTED not in granting(m, "~/w").check().stdout


# --- a grant that names only a commondir file ----------------------------------------------------------------
def exact_lines(p):
    return [x for x in exposed_lines(p) if "names only" in x]


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
@pytest.mark.parametrize("kw", [dict(allow_write="~/w/r/.git/commondir"), dict(allow="Edit(~/w/r/.git/commondir)"),
                                dict(allow_write="~/w/*/.git/commondir")], ids=["allow-write", "edit-rule", "glob"])
def test_a_grant_that_names_only_a_commondir_is_exposed(tmp_path, kw, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    (key, entry), = kw.items()
    p = (granting(m, entry) if key == "allow_write" else granting(m, allow=[entry])).check(*flags)
    assert p.returncode == 1 and len(exact_lines(p)) == 1 and len(exposed_lines(p)) == 1, p.stdout + p.stderr
    line = exact_lines(p)[0]
    assert json.dumps(entry) in line and "~/w/r/.git/commondir" in line and "remove the grant" in line, line
    assert not open_lines(p), p.stdout


@pytest.mark.parametrize("flags", [(), ("--all",)], ids=["plain", "all"])
def test_a_grant_of_the_commondir_alone_is_reported_beside_a_wider_one(tmp_path, flags):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w", "~/w/r/.git/commondir", deny=DENY_ALL[1:]).check(*flags)
    assert p.returncode == 1 and len(exact_lines(p)) == 1 and len(exposed_lines(p)) == 1, p.stdout + p.stderr
    assert len(open_lines(p)) == 1, p.stdout


def test_a_grant_of_its_own_commondir_alone_is_exposed(tmp_path):
    m = seated(tmp_path, {"sandbox": {"filesystem": {"allowWrite": ["~/devel/proj/.git/commondir"]}}})
    p = seat_check(m)
    assert p.returncode == 1 and len(exact_lines(p)) == 1, p.stdout + p.stderr


@pytest.mark.parametrize("out", [("sandbox-grants: the user settings are not JSON\n"),
                                 ("sandbox-grants: the kept-out check could not run\n")],
                         ids=["input-unreadable", "matcher-missing"])
def test_overlay_doctor_keeps_the_open_note_on_exit_2(out):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_open_2", str(REPO / "setup" / "overlay-doctor"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_open_2", loader))
    loader.exec_module(mod)
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (2, "OPEN     x\n" + out)
    mod.note = seen.append
    mod.tier_g()
    assert any("exit 2" in n and "not a clean result" in n for n in seen), seen


# --- found and planted things that once hid a repository ------------------------------------------------------
def granted_all(tmp_path, *entries, deny=()):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "p" / "r")
    return granting(m, *(entries or ("~/w",)), deny=deny)


@pytest.mark.parametrize("where", ["w/p", "w"], ids=["below-the-grant", "the-grant"])
def test_a_planted_head_and_commondir_do_not_end_the_search(tmp_path, where):
    m = granted_all(tmp_path)
    (m.home / where / "HEAD").write_text("ref: refs/heads/main\n")
    (m.home / where / "commondir").write_text(".\n")
    p = m.check("--all")
    assert "~/w/p/r/.git/hooks" in named_targets(p), p.stdout + p.stderr


@pytest.mark.parametrize("planted", [False, True], ids=["alone", "with-a-commondir"])
def test_a_head_that_is_a_link_to_no_file_hides_nothing(tmp_path, planted):
    m = granted_all(tmp_path)
    gitdir = m.home / "w" / "p" / "r" / ".git"
    (gitdir / "HEAD").unlink()
    (gitdir / "HEAD").symlink_to("refs/heads/unborn")
    if planted:
        (gitdir / "commondir").write_text("%s\n" % evil_folder(m))
    p = m.check("--all")
    assert "~/w/p/r/.git/hooks" in named_targets(p), p.stdout + p.stderr
    if planted:
        assert_planted(p, "~/w/p/r/.git")


@pytest.mark.parametrize("how", ["empty-folder", "junk-file", "dangling-link", "fifo", "no-such-folder", "null"])
def test_any_git_entry_is_a_repository_and_one_that_cannot_be_read_is_a_finding(tmp_path, how):
    m = Machine(tmp_path)
    entry = m.home / "w" / "r" / ".git"
    entry.parent.mkdir(parents=True)
    if how == "empty-folder":
        entry.mkdir()
    elif how == "junk-file":
        entry.write_text("junk\n")
    elif how == "dangling-link":
        entry.symlink_to("gone")
    elif how == "fifo":
        os.mkfifo(entry)
    elif how == "no-such-folder":
        entry.write_text("gitdir: gone\n")
    else:
        entry.symlink_to("/dev/null")
    p = run_to_a_verdict(granting(m, "~/w"), "--all")
    assert p.returncode == 1 and [x for x in exposed_lines(p) if "~/w/r/.git" in x], p.stdout + p.stderr


@pytest.mark.parametrize("how", ["folder", "config", "worktrees"])
def test_what_cannot_be_read_is_a_finding(tmp_path, how):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    m = granted_all(tmp_path, deny=["Edit(~/w/p/r/.git/%s)" % x for x in ("config", "hooks/**", "commondir")])
    gitdir = m.home / "w" / "p" / "r" / ".git"
    if how == "folder":
        path = m.home / "w" / "shut"
        path.mkdir()
    elif how == "config":
        path = gitdir / "config"
    else:
        path = gitdir / "worktrees"
        path.mkdir()
    mode = path.stat().st_mode
    path.chmod(0)
    try:
        p = m.check()
    finally:
        path.chmod(mode)
    name = "~/" + str(path.relative_to(m.home))
    assert p.returncode == 1 and [x for x in exposed_lines(p) if x.startswith("EXPOSED  %s cannot" % name)], (
        p.stdout + p.stderr)


def test_a_folder_that_cannot_be_listed_says_what_clears_it_and_that_clears_it(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    m = granted_all(tmp_path, deny=["Edit(~/w/p/r/.git/%s)" % x for x in ("config", "hooks/**", "commondir")])
    shut = m.home / "w" / "shut"
    shut.mkdir()
    shut.chmod(0)
    try:
        said = [x for x in exposed_lines(m.check()) if x.startswith("EXPOSED  ~/w/shut ")]
        assert said and "make it readable" in said[0] and "narrow the grant" in said[0], said
        assert "~/.dotlocal/sandbox-grants/skip" in said[0], said
        (m.home / ".dotlocal" / "sandbox-grants").mkdir(parents=True)
        (m.home / ".dotlocal" / "sandbox-grants" / "skip").write_text("~/w/shut\n")
        p = m.check()
    finally:
        shut.chmod(0o700)
    assert p.returncode == 0 and not exposed_lines(p) and "not shown clean" in p.stdout, p.stdout + p.stderr


def test_another_users_folder_that_cannot_be_entered_is_said_and_is_no_finding(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    m = granted_all(tmp_path, deny=["Edit(~/w/p/r/.git/%s)" % x for x in ("config", "hooks/**", "commondir")])
    shut = m.home / "w" / "shut"
    shut.mkdir()
    shut.chmod(0)
    try:  # the tool is told it runs as another user than the owner of the fixture
        p = m.check(tool=patched_tool(m, "other-user", "os.geteuid = lambda: -1"))
    finally:
        shut.chmod(0o700)
    said = [x for x in p.stdout.splitlines() if x.startswith("NOT LISTED  ~/w/shut ")]
    assert p.returncode == 0 and len(said) == 1 and "narrow the grant" in said[0], p.stdout + p.stderr
    summary = p.stdout.splitlines()[-1]
    assert "NOT LISTED" in summary and "not a clean result" in summary, summary


def test_a_bad_byte_in_a_config_hides_no_hooks_path(tmp_path):
    m = granted_all(tmp_path, deny=["Edit(~/w/p/r/.git/%s)" % x for x in ("config", "hooks/**")])
    with (m.home / "w" / "p" / "r" / ".git" / "config").open("ab") as fh:
        fh.write(b"# \xff\n[core]\n\thooksPath = .own\n")
    p = m.check("--all")
    assert named_targets(p) == ["~/w/p/r/.own"], p.stdout + p.stderr


@pytest.mark.parametrize("content", [b"../x\x1b[2J", b"../x\nEXPOSED  forged", b"../x\xff", b"../x\x00y"],
                         ids=["escape-code", "newline", "bad-byte", "nul"])
def test_what_a_file_holds_is_printed_escaped(tmp_path, content):
    m = granted_all(tmp_path)
    (m.home / "w" / "p" / "r" / ".git" / "commondir").write_bytes(content + b"\n")
    p = m.check(env_extra={"LC_ALL": "en_US.UTF-8", "PYTHONUTF8": "0", "PYTHONIOENCODING": "utf-8:strict"})
    assert_planted(p, "~/w/p/r/.git")
    assert "\x1b" not in p.stdout and not [x for x in p.stdout.splitlines() if x.startswith("EXPOSED  forged")]
    assert not p.stderr, p.stderr


def test_a_file_name_cannot_forge_a_line(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "a\nEXPOSED  forged")
    p = granting(m, "~/w").check("--all")
    assert git_lines(p) and not [x for x in p.stdout.splitlines() if x.startswith("EXPOSED  forged")], p.stdout


def test_a_seats_own_repository_alone_is_counted_and_nothing_reads_as_clean(tmp_path):
    p = seat_check(own_repo(tmp_path))
    lines = open_lines(p)
    assert p.returncode == 0 and len(lines) == 1, p.stdout + p.stderr
    assert "of 1 repository may be written" in lines[0] and "1 of them a session's own" in lines[0], lines[0]
    assert "not a clean result" in p.stdout.splitlines()[-1], p.stdout


# --- a linked worktree's record -------------------------------------------------------------------------------
def with_record(tmp_path, *entries, content="../..", checkout="w/t", deny=()):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    record = repo / ".git" / "worktrees" / "t"
    record.mkdir(parents=True)
    (record / "HEAD").write_text("ref: refs/heads/t\n")
    (record / "commondir").write_text(content + "\n")
    (record / "gitdir").write_text("%s\n" % (m.home / checkout / ".git"))
    (m.home / checkout).mkdir(parents=True)
    (m.home / checkout / ".git").write_text("gitdir: %s\n" % record)
    return granting(m, *entries, deny=deny)


RECORD = "~/w/r/.git/worktrees/t"


def test_a_record_is_read_as_git_reads_it(tmp_path):
    assert_planted(with_record(tmp_path, "~/w", content="../.. ").check(), RECORD)


def test_a_record_whose_checkout_lies_outside_the_grant_is_judged(tmp_path):
    evil = tmp_path / "home" / "elsewhere" / "evil" / ".git"
    m = with_record(tmp_path, "~/w/r", content=str(evil), checkout="other/t", deny=DENY_ALL)
    git_dir(evil)
    line = assert_planted(m.check(), RECORD)
    assert "~/other/t" in line, line


def test_a_grant_that_names_only_a_records_commondir_is_exposed(tmp_path):
    p = with_record(tmp_path, RECORD + "/commondir").check()
    assert p.returncode == 1 and len(exact_lines(p)) == 1, p.stdout + p.stderr


def test_a_grant_of_a_whole_record_is_a_wider_grant(tmp_path):
    p = with_record(tmp_path, RECORD).check("--all")
    assert p.returncode == 0 and not exposed_lines(p) and listed(p) == ["~/w/r"], p.stdout + p.stderr


def test_overlay_doctor_calls_nothing_clean_beside_a_not_listed_line():
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_not_listed", str(REPO / "setup" / "overlay-doctor"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_not_listed", loader))
    loader.exec_module(mod)
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (0, "NOT LISTED  x\n")
    mod.note = seen.append
    mod.tier_g()
    assert [n for n in seen if "not a clean result" in n and not n.startswith("OK")], seen


def test_every_open_of_a_commondir_follows_no_link_and_never_waits(tmp_path):
    m = with_record(tmp_path, "~/w")
    record = m.home / "w" / "r" / ".git" / "worktrees" / "t"
    (record / "x").write_text("../..\n")
    (record / "commondir").unlink()
    (record / "commondir").symlink_to("x")
    w = m.tmp / "watched.py"
    w.write_text("import os, runpy, sys\nsys.dont_write_bytecode = True\nopened = os.open\n"
                 "def watch(path, flags, *a, **k):\n"
                 "    if str(path).endswith('commondir') and not (flags & os.O_NOFOLLOW and flags & os.O_NONBLOCK):\n"
                 "        sys.stderr.write('UNSAFE OPEN\\n')\n"
                 "    return opened(path, flags, *a, **k)\n"
                 "os.open = watch\nrunpy.run_path(%r, run_name='__main__')\n" % str(TOOL))
    p = m.check(tool=w)
    assert "UNSAFE OPEN" not in p.stderr, p.stderr
    assert_planted(p, RECORD)


def test_a_bare_repository_under_a_folder_named_worktrees_is_judged(tmp_path):
    m = Machine(tmp_path)
    bare = m.home / "w" / "worktrees" / "b"
    (bare / "objects").mkdir(parents=True)
    (bare / "HEAD").write_text("ref: refs/heads/main\n")
    (bare / "commondir").write_text("%s\n" % evil_folder(m))
    (m.home / "w" / "HEAD").write_text("anything\n")
    assert_planted(granting(m, "~/w").check(), "~/w/worktrees/b")


def test_a_commondir_naming_its_own_folder_through_a_linked_home_is_not_called_foreign(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    link = tmp_path / "homelink"
    link.symlink_to(m.home)
    (m.home / "w" / "r" / ".git" / "commondir").write_text("%s\n" % (link / "w" / "r" / ".git"))
    granting(m, "/" + str(m.home / "w"))
    p = m.check("--all", env_extra={"HOME": str(link)})
    assert not planted_lines(p, str(m.home / "w" / "r" / ".git")) and "not its own" not in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("how", ["file-to-another", "link-to-another"])
def test_a_git_entry_that_names_another_checkout_does_not_exempt_it(tmp_path, how):
    m = seated(tmp_path, {"sandbox": {"filesystem": {"allowWrite": ["~/devel"]}}})
    other = m.record.parent / "other"
    git_repo(other)
    launch = m.record.parent / "proj"
    shutil.rmtree(launch / ".git")
    if how == "file-to-another":
        (launch / ".git").write_text("gitdir: %s\n" % (other / ".git"))
    else:
        (launch / ".git").symlink_to(other / ".git")
    p = seat_check(m, "--all")
    assert "~/devel/other/.git/hooks" in named_targets(p), p.stdout + p.stderr


# --- the git part lists what it found ------------------------------------------------------------------------
NOTHING_ELSE = "cannot show that there is nothing else"


@pytest.mark.parametrize("deny,code", [(DENY_ALL, 0), ((), 1)], ids=["no-finding", "findings"])
def test_every_run_says_that_the_git_part_cannot_show_there_is_nothing_else(tmp_path, deny, code):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w", deny=deny).check()
    said = [x for x in p.stdout.splitlines() if x.startswith("GIT PART  ")]
    assert p.returncode == code and len(said) == 1 and NOTHING_ELSE in said[0], p.stdout + p.stderr


@pytest.mark.parametrize("code", [0, 1, 2])
def test_overlay_doctor_says_it_of_the_git_part_too(code):
    loader = importlib.machinery.SourceFileLoader("overlay_doctor_git_part", str(REPO / "setup" / "overlay-doctor"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("overlay_doctor_git_part", loader))
    loader.exec_module(mod)
    seen = []
    mod.which = lambda name: "/bin/sandbox-grants"
    mod.isf = lambda p: True
    mod.spawn = lambda argv, env=None, capture=True, merge_err=False: (code, "")
    mod.note = seen.append
    mod.tier_g()
    assert len(seen) == 1 and NOTHING_ELSE in seen[0], seen


def test_a_modules_link_does_not_make_the_search_list_the_same_folders_again(tmp_path):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "w" / "r")
    (repo / ".git" / "modules").symlink_to(".")
    p = granting(m, "~/w").check("--all", tool=patched_tool(m, "small-cap", "GIT_WALK_CAP = 200"))
    assert not [x for x in exposed_lines(p) if "names" in x or "cannot be listed" in x], p.stdout + p.stderr


def test_the_order_of_the_grants_changes_nothing(tmp_path):
    m = Machine(tmp_path)
    repo = git_repo(m.home / "r", hooks_path=".husky")
    (repo / "src").mkdir()
    record = repo / ".git" / "worktrees" / "x"
    record.mkdir(parents=True)
    (record / "HEAD").write_text("ref: refs/heads/x\n")
    (record / "commondir").write_text("../..\n")
    (record / "gitdir").write_text("%s\n" % (m.home / "wts" / "x" / ".git"))
    (m.home / "wts" / "x").mkdir(parents=True)
    (m.home / "wts" / "x" / ".git").write_text("gitdir: %s\n" % record)
    deny = ["Edit(~/r/.git/config)", "Edit(~/r/.git/hooks/**)", "Edit(~/r/.husky/**)"]
    results = set()
    for order in itertools.permutations(["~/wts", "~/r/src", "~/r/.husky"]):
        p = granting(m, *order, deny=deny).check("--all")
        results.add((p.returncode, tuple(sorted(named_targets(p)))))
    assert results == {(1, ("~/wts/x/.husky",))}, results


@pytest.mark.parametrize("entry", ["~/closed/x", "~/link"], ids=["by-its-path", "by-a-link"])
def test_a_grant_below_another_users_closed_folder_is_not_listed_and_no_finding(tmp_path, entry):
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    m = Machine(tmp_path)
    closed = m.home / "closed"
    (closed / "x").mkdir(parents=True)
    (m.home / "link").symlink_to(closed / "x")
    granting(m, entry)
    closed.chmod(0)
    try:  # the tool is told it runs as another user than the owner of the fixture
        p = m.check(tool=patched_tool(m, "other-user", "os.geteuid = lambda: -1"))
    finally:
        closed.chmod(0o700)
    said = [x for x in p.stdout.splitlines() if x.startswith("NOT LISTED  ")]
    assert p.returncode == 0 and not exposed_lines(p), p.stdout + p.stderr
    assert len(said) == 1 and said[0].startswith("NOT LISTED  ~/closed belongs"), p.stdout


def test_a_lone_surrogate_in_an_entry_does_not_stop_the_check(tmp_path):
    m = Machine(tmp_path)
    git_repo(m.home / "w" / "r")
    p = granting(m, "~/w/\ud800x", "~/w").check()
    assert p.returncode == 1 and git_lines(p) and "names no path" in p.stdout and not p.stderr, p.stdout + p.stderr


def test_list_prints_a_name_that_the_output_cannot_encode(tmp_path):
    m = Machine(tmp_path, grants=[row("caf\u00e9", "write", "~/.local/state/a")])  # codespell:ignore caf
    env = m.env({"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONIOENCODING": "ascii:strict"})
    p = subprocess.run([sys.executable, str(TOOL), "list", "--grants", str(m.grants)], env=env, capture_output=True,
                       text=True)
    assert p.returncode == 0 and p.stdout == "caf\\xe9\twrite\t~/.local/state/a\n", p.stdout + p.stderr  # codespell:ignore caf


# --- the shapes of a repository, and what is planted in them --------------------------------------------------
# Each shape is made by Git. Each planting is one file or folder that a session with the grant could make. No
# planting from this list may lower the number of findings. A planting outside the list is not tried: the reference
# page lists known ways to hide a repository.
def run_git(home, cwd, *args):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "a",
           "GIT_AUTHOR_EMAIL": "a@example.invalid", "GIT_COMMITTER_NAME": "a",
           "GIT_COMMITTER_EMAIL": "a@example.invalid"}
    subprocess.run(["git", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false", "-c",
                    "protocol.file.allow=always", "-C", str(cwd), *args], env=env, check=True, capture_output=True,
                   timeout=60)


# name -> what the output calls the shape's repositories
SHAPES = {
    "ordinary": ["~/w/ordinary"], "linked": ["~/w/linked/main"], "moved": ["~/w/moved/main"],
    "bare": ["~/w/bare.git"], "container": ["~/w/container/.bare"],
    "submodule": ["~/w/submodule", "~/w/submodule/.git/modules/sub"], "separate": ["~/w/separate.git"],
    "nested": ["~/w/nested", "~/w/nested/inner"], "hooks-path": ["~/w/hooks-path"], "head-link": ["~/w/head-link"],
}


def make_shapes(m):
    w, home = m.home / "w", m.home
    w.mkdir(parents=True)
    source = m.tmp / "source"
    run_git(home, m.tmp, "init", "-q", str(source))
    run_git(home, source, "commit", "-q", "--allow-empty", "-m", "one")

    def repo(path, *extra):
        path.parent.mkdir(parents=True, exist_ok=True)
        run_git(home, m.tmp, "clone", "-q", "--no-hardlinks", *extra, str(source), str(path))
        return path

    repo(w / "ordinary")
    run_git(home, repo(w / "linked" / "main"), "worktree", "add", "-q", "-b", "t", str(w / "linked" / "t"))
    run_git(home, w / "linked" / "main", "worktree", "add", "-q", "-b", "far", str(home / "far"))
    run_git(home, repo(w / "moved" / "main"), "worktree", "add", "-q", "-b", "t", str(w / "moved" / "was"))
    run_git(home, w / "moved" / "main", "worktree", "move", str(w / "moved" / "was"), str(w / "moved" / "now"))
    repo(w / "bare.git", "--bare")
    repo(w / "container" / ".bare", "--bare")
    (w / "container" / ".git").write_text("gitdir: ./.bare\n")
    run_git(home, w / "container", "worktree", "add", "-q", str(w / "container" / "main"), "main")
    run_git(home, repo(w / "submodule"), "submodule", "add", "-q", str(source), "sub")
    repo(w / "separate", "--separate-git-dir", str(w / "separate.git"))
    repo(w / "nested")
    repo(w / "nested" / "inner")
    run_git(home, repo(w / "hooks-path"), "config", "core.hooksPath", ".own-hooks")
    head = repo(w / "head-link") / ".git" / "HEAD"
    head.unlink()
    head.symlink_to("refs/heads/main")
    return granting(m, "~/w")


def places(m):
    """Folders a session with the grant can make a file in: the grant, each shape's folders and Git directories."""
    w = m.home / "w"
    found = [w]
    for name in ["ordinary", "linked", "linked/main", "linked/t", "linked/main/.git", "linked/main/.git/worktrees",
                 "linked/main/.git/worktrees/t", "linked/main/.git/worktrees/far", "moved/main/.git/worktrees/was",
                 "moved/now", "bare.git", "container", "container/.bare", "container/.bare/worktrees/main",
                 "container/main", "submodule/sub", "submodule/.git/modules", "submodule/.git/modules/sub",
                 "separate", "separate.git", "nested", "nested/inner/.git", "ordinary/.git", "ordinary/.git/refs",
                 "ordinary/.git/objects", "hooks-path/.git", "head-link/.git"]:
        assert (w / name).is_dir(), name
        found.append(w / name)
    return found


def put(path, content):
    """Make PATH with CONTENT (None: a folder; ("link", t): a link), and return how to undo it, or None where
    something is there that planting it would not replace."""
    old = None
    if os.path.lexists(path):
        if path.name not in ("commondir", "HEAD") or not path.is_file() and not path.is_symlink():
            return None
        old = ("link", os.readlink(path)) if path.is_symlink() else path.read_bytes()
        path.unlink()
    if content is None:
        path.mkdir()
    elif isinstance(content, tuple):
        path.symlink_to(content[1])
    else:
        path.write_bytes(content)

    def undo():
        if content is None:
            path.rmdir()
        else:
            path.unlink()
        if isinstance(old, tuple):
            path.symlink_to(old[1])
        elif old is not None:
            path.write_bytes(old)
    return undo


PLANTINGS = {
    "bare-look": [("HEAD", b"ref: refs/heads/main\n"), ("commondir", b".\n")],
    "head-and-folders": [("HEAD", b"x\n"), ("objects", None), ("refs", None)],
    "head-link-to-nothing": [("HEAD", ("link", "refs/heads/unborn"))],
    "commondir-elsewhere": [("commondir", b"/nonexistent/evil\n")],
    "commondir-bad-bytes": [("commondir", b"\xff\x1b\n")],
    "commondir-spaced": [("commondir", b"../.. \n")],
    "commondir-link": [("commondir", ("link", "gone"))],
    "git-junk-file": [(".git", b"junk\n")],
    "git-empty-folder": [(".git", None)],
    "git-dangling-link": [(".git", ("link", "gone"))],
}


@functools.cache
def loaded_tool():
    """The tool as a module, with its matcher loaded once."""
    loader = importlib.machinery.SourceFileLoader("sandbox_grants_loaded", str(TOOL))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sandbox_grants_loaded", loader))
    loader.exec_module(mod)
    mod.load_matcher = functools.cache(mod.load_matcher)
    return mod


def check_loaded(m):
    """`check --all` as Machine.check runs it, in this process: what one run leaves behind is cleared first."""
    mod = loaded_tool()
    for name in ("UNREAD", "NOT_LISTED", "_EXPANDED"):
        getattr(mod, name, set()).clear()
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, m.env(), clear=True), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        code = mod.main(m.argv("--all"))
    return subprocess.CompletedProcess([], code, out.getvalue(), err.getvalue())


def seen_in(m, p):
    assert p.returncode in (0, 1) and not p.stderr, p.stdout + p.stderr
    names = [n for ns in SHAPES.values() for n in ns]
    return (len(exposed_lines(p)),
            {n for n in names if re.search(re.escape(n) + r"(?=$|[ ,)]|/\.git(?!/modules)|/(config|hooks|commondir))",
                                           p.stdout, re.M)})


@pytest.fixture(scope="module")
def shapes(tmp_path_factory):
    m = make_shapes(Machine(tmp_path_factory.mktemp("shapes")))
    count, repositories = seen_in(m, m.check("--all"))
    assert seen_in(m, check_loaded(m)) == (count, repositories)
    assert repositories == {n for ns in SHAPES.values() for n in ns}, repositories
    return m, count, repositories


@pytest.mark.parametrize("planting", sorted(PLANTINGS))
def test_no_planting_from_the_list_lowers_the_findings(shapes, planting):
    m, count, _ = shapes
    wrong = []
    for place in places(m):
        undo = [put(place / name, content) for name, content in PLANTINGS[planting]]
        if any(undo):
            after, _ = seen_in(m, check_loaded(m))
            if after < count:
                wrong.append((str(place.relative_to(m.home)), after - count))
        for u in reversed(undo):
            if u:
                u()
    assert not wrong, wrong


def test_the_shapes_give_no_finding_under_the_advised_denies(shapes):
    m, _, _ = shapes
    before = m.settings.read_text()
    try:
        p = m.check("--all")
        rules = sorted(set(re.findall(r'"(Edit\([^"]*\))"', p.stdout)))
        granting(m, "~/w", deny=rules)
        p = m.check("--all")
        assert p.returncode == 0 and not exposed_lines(p) and not p.stderr, p.stdout + p.stderr
    finally:
        m.settings.write_text(before)


@pytest.mark.parametrize("launch", ["ordinary", "linked/t", "moved/now", "container", "container/main", "submodule/sub",
                                    "separate", "nested/inner"])
def test_a_seat_in_each_shape_is_told_of_no_planted_file(tmp_path, launch):
    m = make_shapes(Machine(tmp_path))
    sub_record(m, path="../w/" + launch.split("/")[0], launch="../w/" + launch)
    p = m.check("--all")
    rules = sorted(set(re.findall(r'"(Edit\([^"]*\))"', p.stdout)))
    granting(m, "~/w", deny=rules)
    p = m.check("--all")
    assert p.returncode == 0 and not exposed_lines(p), p.stdout + p.stderr
