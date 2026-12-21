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
* `sandbox-grants check`, kept-out paths: only a row with keptOut = true is reported (EXPOSED), once, with every
  entry that reaches it, from sandbox.filesystem.allowWrite, allow rules for every file tool (Edit, Write,
  MultiEdit, NotebookEdit) and added directories, and from an in-session row of the data; relative sandbox
  forms read against the settings file's folder; a file-tool rule written /x read as ~/.claude/x, as the
  user settings anchor it; an unresolvable form a finding that no deny clears, a bare rule apart; an empty allowWrite entry skipped; a covering deny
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

    def check(self, *extra, tool=TOOL):
        env = {**os.environ, "HOME": str(self.home), "PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
               "FLEET_RECORD": str(self.record), "FLEET_DEVEL_ROOT": str(self.record.parent)}
        env.pop("SANDBOX_GRANTS_FILE", None)
        return subprocess.run([sys.executable, str(tool), "check", "--grants", str(self.grants), "--settings",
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
    p = Machine(tmp_path, grants=CLAUDE_KEPT, settings=one_slash_settings([rule])).check()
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
    p = Machine(tmp_path, settings=with_permissions(allow=[rule])).check()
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
                                  ["home/.local/state/d"]])
def test_a_literal_deny_write_over_the_kept_out_path_clears_an_allow_write_entry(tmp_path, deny):
    m = Machine(tmp_path)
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
# worst-case reading, so it can only over-report.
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


@pytest.mark.parametrize("kind", ["denyWrite", "edit-deny"])
def test_a_deny_written_through_the_real_path_of_a_symlinked_parent_clears(tmp_path, kind):
    m = Machine(tmp_path)
    (m.home / ".local/state").rename(m.home / "real-state")
    (m.home / ".local/state").symlink_to(m.home / "real-state")
    real = "/" + str(m.home / "real-state" / "d")
    if kind == "denyWrite":
        s = with_permissions(allow_write=["~/.local/state"], deny_write=[real])
    else:
        s = with_permissions(allow=["Edit(~/.local/state/**)"])
        s["permissions"]["deny"] = ["Edit(%s)" % real]
    m.settings.write_text(json.dumps(s))
    p = m.check()
    assert p.returncode == 0 and "EXPOSED" not in p.stdout, p.stdout + p.stderr


# A glob entry is cleared only when no match of it that reaches the kept-out path lies strictly inside the deny.
# Kept out: ~/.local/state/d/data, under a deny of ~/.local/state/d; or the deny's own path, ~/.local/state/d.
DEEP = [row("a", "write", "~/.local/state/a"), row("d", "write", "~/.local/state/d/data", False, True)]


def deep_settings(grants=DEEP, allow=(), allow_write=(), deny_write=(), deny=()):
    s = with_permissions(grants=grants, allow=allow, allow_write=allow_write, deny_write=deny_write)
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
    p = Machine(tmp_path, settings=settings_granting("~/.local/state")).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "settings fragment" in line and "sandbox-grants.toml" in line and "overwrites" in line, line
    assert "delete the permissions.allow rule" not in line, line


def test_the_exposed_line_for_a_permissions_allow_rule_says_to_delete_it_from_the_live_file(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(~/.local/state/**)"])).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "delete the permissions.allow rule" in line and "only appends" in line, line
    assert "overwrites" not in line, line


def test_the_exposed_line_for_both_kinds_gives_both_remedies(tmp_path):
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(~/.local/state/**)"], allow_write=["~/.local/state"])).check()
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
    p = Machine(tmp_path).check()
    assert p.returncode == 0, p.stdout + p.stderr
    for part in ("checked in the user settings", "permissions.additionalDirectories", "not read", "managed settings",
                 "launch file", "--add-dir", "working directory"):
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

def changelog_entry(marker):
    text = (REPO / "CHANGELOG.md").read_text()
    for part in text.split("\n## ")[1:]:
        head, _, body = part.partition("\n")
        if marker in head:
            return head, body.split("\n---")[0]
    raise AssertionError("no CHANGELOG entry whose heading names " + marker)


def test_the_changelog_entry_for_the_exposed_check_says_action_if_in_its_heading_and_its_text():
    head, body = changelog_entry("EXPOSED")
    assert "ACTION if" in head, head
    assert "**ACTION if" in body and "No private-layer change" not in body, body


def test_the_tooling_reference_gives_the_exit_status_as_the_tool_does():
    line = next(x for x in (REPO / "dot_claude" / "tooling-reference.md").read_text().splitlines() if x.startswith("`sandbox-grants`"))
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
    p = Machine(tmp_path, settings=with_permissions(allow=["Edit(*.md)"])).check()
    line = next(x for x in p.stdout.splitlines() if x.startswith("EXPOSED"))
    assert "permissions.allow Edit(*.md)" in line and "user settings" in line and "~/" in line, line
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
    m = Machine(tmp_path, settings=s)
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "not set" not in lines[0], lines[0]
    assert ("sandbox.enabled is set in the user settings %s, but to %s, which is not a boolean"
            % (m.settings, json.dumps(value))) in lines[0], lines[0]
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
    m = Machine(tmp_path, settings=s)
    f = managed(m, "managed-settings.json", {"sandbox": {"enabled": value}})
    p = m.check()
    lines = exposed_lines(p)
    assert p.returncode == 1 and len(lines) == 1, p.stdout + p.stderr
    assert "sandbox.enabled is true in the managed settings %s" % f in lines[0] and UNSEEN in lines[0], lines[0]
    assert "the user settings %s" % m.settings in lines[0] and "~/.local/state/d" in lines[0], lines[0]
    assert lines[0].endswith("; set sandbox.enabled to true in the user settings too"), lines[0]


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
    m = Machine(tmp_path, settings=without_enabled())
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
    m = Machine(tmp_path, settings=s)
    lines = exposed_lines(m.check())
    # Today's line, but its remedy: removing the key would leave it unset, which is off too.
    assert lines == ["EXPOSED  sandbox.enabled is false in the user settings %s, which opens every path to sessions, "
                     "the kept-out path(s) included (~/.local/state/d); set sandbox.enabled to true" % m.settings], lines


def test_a_repository_settings_file_is_not_read_for_sandbox_enabled(tmp_path):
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


def test_the_shipped_data_marks_exactly_the_local_context_sync_and_machine_log_rows_and_exposes_none_of_its_own(tmp_path):
    shipped = rows()
    kept = [r for r in shipped if r.get("keptOut")]
    assert [(r["tool"], r["value"]) for r in kept] == [("local-context-sync", "~/.local/state/local-context-sync"),
                                                       ("machine-log", "~/.local/state/machine-log")]
    assert all(r["inSession"] is False and r["kind"] == "write" for r in kept)
    m = Machine(tmp_path, grants=shipped, settings=settings_for(shipped))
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


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
