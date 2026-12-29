#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-project-settings' warning about a grant that is inert on this machine.

Run: python3 tests/apply-suites.py run suite-claude-project-settings-inert
 or: uv run --script tests/test-claude-project-settings-inert.py [-k <pattern>]

WHY. Under an ADMIN-REQUIRED sandbox (a managed settings source setting
sandbox.allowUnsandboxedCommands to false, or sandbox.network.allowManagedDomainsOnly to true), Claude
Code ignores the sandbox grants in a repository's .claude/settings.json and .claude/settings.local.json.
claude-project-settings writes exactly those files, so on such a machine a declared allowWrite or
excludedCommands entry is written and does nothing. `apply` says so, naming each grant and where it
belongs instead; the write itself and the exit status are unchanged, because the file still carries
the deny rules and the grants are correct on every other machine that applies the same record.

What is held:

* No managed settings, or managed settings that leave the sandbox optional: no warning.
* managed-settings.json or a managed-settings.d drop-in making the sandbox admin-required: `apply`
  still writes the file and exits 0, and stderr names the project, each grant, the managed file and
  the setting, and the user settings and launch file as the places that do grant.
* A declared directory's file (claudeDirSettings) is warned about under its own label; one holding
  only permission rules and a denyWrite, and a root file declaring empty lists, hold no grant and get
  no warning. A denyWrite beside grants is not named among them: Claude Code still applies a
  repository file's deny entries under an admin-required sandbox.
* The warning repeats when the file is already current: the grant is no less inert.
* `check` writes nothing and does not warn (sandbox-grants check reports the same grants as INERT).
* An unreadable managed file is said to leave the question open; the write still happens, exit 0.
* PARITY with sandbox-grants: over the same managed fixtures, sandbox-grants check calls the sandbox
  admin-required exactly when claude-project-settings warns, so the two readers cannot drift apart.

Every run uses a scratch fleet record, settings root, project tree and managed directory
(CLAUDE_PROJECT_SETTINGS_MANAGED_DIR), and the SOURCE fleet-decl, so nothing of this machine is read.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / source_path("private_dot_local") / "bin"
TOOL = Path(os.environ.get("CPS_TOOL") or BIN / "executable_claude-project-settings")  # CPS_TOOL: a planted copy
SANDBOX_GRANTS = BIN / "executable_sandbox-grants"

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="claude-project-settings needs jq")

ROOT_DECL = {"sandbox": {"filesystem": {"allowWrite": ["~/one", "~/two"], "denyWrite": ["~/one/.git/hooks"]},
                        "excludedCommands": ["ssh *"]}}
SEAT_DECL = {"sandbox": {"filesystem": {"allowWrite": ["~/seat-only"]}}}
RULES_ONLY = {"permissions": {"deny": ["Bash(rm:*)"]}, "sandbox": {"filesystem": {"denyWrite": ["~/x/.git/hooks"]}}}
EMPTY_LISTS = {"sandbox": {"filesystem": {"allowWrite": []}, "excludedCommands": []}}

ADMIN_MAIN = ("managed-settings.json", {"sandbox": {"allowUnsandboxedCommands": False}})
ADMIN_DROPIN = ("managed-settings.d/50-network.json", {"sandbox": {"network": {"allowManagedDomainsOnly": True}}})
OPTIONAL = ("managed-settings.json", {"sandbox": {"allowUnsandboxedCommands": True,
                                                  "network": {"allowManagedDomainsOnly": False}}})


class Fleet:
    def __init__(self, tmp: Path, managed=()):
        self.tmp = tmp
        self.devel = tmp / "Devel"
        self.sroot = tmp / "dotlocal"
        self.managed = tmp / "managed"
        self.home = tmp / "home"
        for d in (self.devel / "work" / "a" / "seats" / "review", self.devel / "work" / "a" / "seats" / "rules",
                  self.devel / "work" / "quiet", self.sroot / "claude" / "projects", self.managed, self.home):
            d.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(self.devel / "work" / "a")], check=True)
        (self.devel / "work" / "a" / ".gitignore").write_text(".claude/\n")
        bindir = tmp / "bin"
        bindir.mkdir()
        (bindir / "fleet-decl").symlink_to(BIN / "executable_fleet-decl")
        self.path = "%s:%s" % (bindir, os.environ["PATH"])
        p = self.sroot / "claude" / "projects"
        (p / "a.json").write_text(json.dumps(ROOT_DECL))
        (p / "a-review.json").write_text(json.dumps(SEAT_DECL))
        (p / "a-rules.json").write_text(json.dumps(RULES_ONLY))
        (p / "quiet.json").write_text(json.dumps(EMPTY_LISTS))
        (self.devel / "mani.yaml").write_text(
            "projects:\n"
            "  a:\n"
            "    path: work/a\n"
            "    claudeLocalSettings: claude/projects/a.json\n"
            "    claudeDirSettings:\n"
            "      seats/review: claude/projects/a-review.json\n"
            "      seats/rules: claude/projects/a-rules.json\n"
            "  quiet:\n"
            "    path: work/quiet\n"
            "    claudeLocalSettings: claude/projects/quiet.json\n")
        for rel, data in managed:
            f = self.managed / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(data if isinstance(data, str) else json.dumps(data))

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FLEET_", "CLAUDE_PROJECT_SETTINGS"))}
        env.update(PATH=self.path, HOME=str(self.home), FLEET_RECORD=str(self.devel / "mani.yaml"),
                   FLEET_DEVEL_ROOT=str(self.devel), CLAUDE_PROJECT_SETTINGS_ROOT=str(self.sroot),
                   CLAUDE_PROJECT_SETTINGS_MANAGED_DIR=str(self.managed))
        return env

    def run(self, *args):
        return subprocess.run(["python3", str(TOOL), *args], env=self.env(), capture_output=True, text=True)

    def live(self, rel):
        return json.loads((self.devel / "work" / rel).read_text())


def inert_lines(stderr):
    return [ln for ln in stderr.splitlines() if "inert" in ln]


def test_no_managed_settings_no_warning(tmp_path):
    f = Fleet(tmp_path)
    r = f.run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert inert_lines(r.stderr) == [], r.stderr
    assert f.live("a/.claude/settings.local.json")["sandbox"]["filesystem"]["allowWrite"] == ["~/one", "~/two"]


def test_managed_settings_leaving_the_sandbox_optional_no_warning(tmp_path):
    r = Fleet(tmp_path, [OPTIONAL]).run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert inert_lines(r.stderr) == [], r.stderr


@pytest.mark.parametrize("managed,setting", [
    (ADMIN_MAIN, "sandbox.allowUnsandboxedCommands to false"),
    (ADMIN_DROPIN, "sandbox.network.allowManagedDomainsOnly to true"),
], ids=["managed-settings.json", "managed-settings.d"])
def test_admin_required_warns_and_still_writes(tmp_path, managed, setting):
    f = Fleet(tmp_path, [managed])
    r = f.run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "a: written" in r.stdout and "a:seats/review: written" in r.stdout, r.stdout
    assert f.live("a/.claude/settings.local.json")["sandbox"]["excludedCommands"] == ["ssh *"]
    lines = inert_lines(r.stderr)
    root = [ln for ln in lines if ln.startswith("claude-project-settings: a: ")]
    assert len(root) == 1, r.stderr
    for entry in ('"~/one"', '"~/two"', '"ssh *"', "settings.local.json"):
        assert entry in root[0], (entry, root[0])
    assert "denyWrite" not in root[0] and ".git/hooks" not in root[0], root[0]
    assert f.live("a/.claude/settings.local.json")["sandbox"]["filesystem"]["denyWrite"] == ["~/one/.git/hooks"]
    assert str(f.managed / managed[0]) in r.stderr and setting in r.stderr, r.stderr
    assert "user settings" in r.stderr and "launch file" in r.stderr, r.stderr


def test_a_directory_file_is_warned_under_its_own_label(tmp_path):
    r = Fleet(tmp_path, [ADMIN_MAIN]).run("apply")
    seat = [ln for ln in inert_lines(r.stderr) if ln.startswith("claude-project-settings: a:seats/review: ")]
    assert len(seat) == 1 and '"~/seat-only"' in seat[0] and "settings.json" in seat[0], r.stderr


def test_no_grant_no_warning(tmp_path):
    r = Fleet(tmp_path, [ADMIN_MAIN]).run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    labels = [ln.split(": ")[1] for ln in inert_lines(r.stderr) if ln.startswith("claude-project-settings: ")]
    assert "a:seats/rules" not in labels and "quiet" not in labels, r.stderr
    assert "a:seats/rules: written" in r.stdout and "quiet: written" in r.stdout, r.stdout


def test_a_current_file_is_still_warned(tmp_path):
    f = Fleet(tmp_path, [ADMIN_MAIN])
    f.run("apply")
    r = f.run("apply", "a")
    assert "a: current" in r.stdout, r.stdout
    assert any(ln.startswith("claude-project-settings: a: ") for ln in inert_lines(r.stderr)), r.stderr


def test_check_does_not_warn(tmp_path):
    f = Fleet(tmp_path, [ADMIN_MAIN])
    f.run("apply")
    r = f.run("check")
    assert inert_lines(r.stderr) == [], r.stderr


def test_an_unreadable_managed_file_leaves_the_question_open(tmp_path):
    f = Fleet(tmp_path, [("managed-settings.json", "{ not json")])
    r = f.run("apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "a: written" in r.stdout, r.stdout
    assert inert_lines(r.stderr) == [], r.stderr
    assert "managed-settings.json" in r.stderr and "not known" in r.stderr, r.stderr


@pytest.mark.parametrize("managed", [(), (OPTIONAL,), (ADMIN_MAIN,), (ADMIN_DROPIN,)],
                         ids=["none", "optional", "main-false", "dropin-true"])
def test_parity_with_sandbox_grants(tmp_path, managed):
    f = Fleet(tmp_path, list(managed))
    warned = bool(inert_lines(f.run("apply").stderr))
    grants, settings = tmp_path / "grants.json", tmp_path / "settings.json"
    grants.write_text("[]")
    settings.write_text("{}")
    s = subprocess.run(["python3", str(SANDBOX_GRANTS), "check", "--grants", str(grants), "--settings", str(settings),
                        "--managed-dir", str(f.managed), "--no-repos"], env=f.env(), capture_output=True, text=True)
    assert s.returncode == 0, s.stdout + s.stderr
    assert ("the sandbox is admin-required" in s.stdout) == warned, (warned, s.stdout)


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
