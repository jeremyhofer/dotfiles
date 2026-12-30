#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for `sandbox-route-scan` (home/private_dot_local/bin/executable_sandbox-route-scan): the read-only scan
for two routes out of a sandbox, a symlink in a folder the sandbox may write and a git config key that names
a command.

Run: python3 tests/apply-suites.py run test-sandbox-route-scan.py
 or: uv run --script tests/test-sandbox-route-scan.py [-k <pattern>]

The tool runs as a process, by its path, with HOME pointed at a fixture under $TMPDIR. Each test plants one
kind of finding, or one control (something the tool must count and not report), and reads the tool's lines.
SANDBOX_ROUTE_SCAN_TOOL points the suite at a modified copy of the tool.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local") / "bin"
TOOL = Path(os.environ.get("SANDBOX_ROUTE_SCAN_TOOL") or BIN / "executable_sandbox-route-scan")

STATE = ".local/state"
SINCE = "2026-12-18"
OLD = 1764547200    # 2025-12-01
NEW = 1797638400    # 2026-12-19 (UTC, well past local midnight of the 18th anywhere)


def chk(cond, label, detail=""):
    """One check: its label is the assertion message, with what the tool printed after it."""
    assert cond, "%s: %s" % (label, detail) if detail != "" else label


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def run(home, *args, env_extra=None):
    """The tool with these arguments, HOME at the fixture; (exit code, stdout lines, stderr)."""
    env = {k: v for k, v in os.environ.items() if k != "SANDBOX_ROUTE_SCAN_EXPECTED"}
    env["HOME"] = str(home)
    env["TMPDIR"] = str(home.parent / "tmpdir")
    Path(env["TMPDIR"]).mkdir(exist_ok=True)
    env.update(env_extra or {})
    p = subprocess.run([str(TOOL), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, env=env, timeout=120)
    return p.returncode, p.stdout.splitlines(), p.stderr


def findings(lines):
    """The finding lines: every line that is not a note or the summary."""
    return [l for l in lines if not l.startswith(("note:", "summary:", "no finding:"))]


def plant_cfg(home, rel, body):
    p = home / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)
    return p


def test_clean_fixture_exits_zero_with_counts(home):
    (home / STATE / "fleet-canonicals").mkdir(parents=True)
    plant_cfg(home, "Devel/a/.git/config", "[user]\n\tname = x\n")
    rc, out, err = run(home, "--since", SINCE)
    chk(rc == 0, "a clean fixture exits 0", "rc=%s out=%s err=%s" % (rc, out, err))
    chk(findings(out) == [], "no finding line", str(out))
    chk(sum(1 for l in out if l.startswith("no finding:")) == 1, "one no-finding line", str(out))
    last = [l for l in out if l.startswith("no finding:")][0]
    chk("1 folders read" in last and "1 configs read" in last, "the line counts folders and configs", last)
    chk("absent" in last, "the line counts the absent folders", last)


def test_link_in_state_folder(home):
    d = home / STATE / "fleet-exchange"
    d.mkdir(parents=True)
    (d / "sub").mkdir()
    (d / "sub" / "x").symlink_to("/etc/passwd")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1, "a link is a finding: exit 1", str(out))
    chk(findings(out) == ["link: ~/.local/state/fleet-exchange/sub/x -> /etc/passwd"], "the link line", str(out))


def test_link_under_nested_state_folder(home):
    d = home / STATE / "fleet-requests" / "director-canonical"
    d.mkdir(parents=True)
    (d / "l").symlink_to("target")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["link: ~/.local/state/fleet-requests/director-canonical/l -> target"],
        "the nested folder is scanned", str(out))


def test_link_under_tuicr(home):
    d = home / ".local/share/tuicr"
    d.mkdir(parents=True)
    (d / "l").symlink_to("/tmp")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["link: ~/.local/share/tuicr/l -> /tmp"], "tuicr link", str(out))


def test_symlinked_folder_is_one_link_and_not_followed(home):
    other = home / "elsewhere"
    other.mkdir()
    (other / "inner").symlink_to("/tmp")
    d = home / STATE / "loop-time"
    d.mkdir(parents=True)
    (d / "dirlink").symlink_to(other)
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and len(findings(out)) == 1, "only the link to the folder, none inside it", str(out))
    chk(findings(out)[0].startswith("link: ~/.local/state/loop-time/dirlink -> "), "the folder link", str(out))


def test_new_oh_my_zsh_file_only_when_newer(home):
    d = home / ".cache/oh-my-zsh"
    d.mkdir(parents=True)
    old, new = d / "old", d / "sub" / "new"
    old.write_text("x")
    new.parent.mkdir()
    new.write_text("x")
    os.utime(old, (OLD, OLD))
    os.utime(new, (NEW, NEW))
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["new-file: ~/.cache/oh-my-zsh/sub/new"], "only the newer file", str(out))


def test_without_since_the_check_is_said_not_to_have_run(home):
    d = home / ".cache/oh-my-zsh"
    d.mkdir(parents=True)
    (d / "new").write_text("x")
    os.utime(d / "new", (NEW, NEW))
    rc, out, _ = run(home)
    chk(rc == 0 and findings(out) == [], "no --since: no finding, exit 0", str(out))
    chk(any(l.startswith("note:") and "--since" in l and "not run" in l for l in out), "a note says it did not run", str(out))


def test_bad_since_is_a_usage_error(home):
    rc, out, err = run(home, "--since", "18-12-2026")
    chk(rc == 2 and out == [] and err != "", "a malformed date exits 2", "%s %s" % (rc, err))


def test_unknown_option_is_a_usage_error(home):
    rc, _, err = run(home, "--bogus")
    chk(rc == 2, "an unknown option exits 2", err)


@pytest.mark.parametrize("section, key, value", [
    ("core", "fsmonitor", "/bin/x"),
    ("core", "sshCommand", "ssh -o X"),
    ("core", "pager", "less"),
    ("core", "editor", "vi"),
    ("core", "askPass", "/bin/ask"),
    ("gpg", "program", "gpg2"),
    ('diff "x"', "textconv", "cat"),
    ('filter "f"', "clean", "c"),
    ('filter "f"', "smudge", "s"),
    ('filter "f"', "process", "p"),
    ("credential", "helper", "store"),
    ('alias', "cmd", "z"),
    ('difftool "d"', "cmd", "z"),
    ('mergetool "d"', "cmd", "z"),
    ("sendemail", "COMMAND", "z"),
])
def test_command_key_is_a_finding(home, section, key, value):
    cfg = plant_cfg(home, "Devel/p/.git/config", "[%s]\n\t%s = %s\n" % (section, key, value))
    rc, out, _ = run(home, "--since", SINCE)
    f = findings(out)
    chk(rc == 1 and len(f) == 1, "one finding for %s.%s" % (section, key), str(out))
    chk(f[0].startswith("git-key: ~/Devel/p/.git/config: ") and f[0].endswith(" = " + value), "the git-key line", f[0])
    chk(key.lower() in f[0].lower(), "the key is named", f[0])


def test_hookspath_is_a_finding(home):
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\thooksPath = /h\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["git-key: ~/Devel/p/.git/config: core.hookspath = /h"], "hooksPath line", str(out))


def test_other_keys_are_not_findings(home):
    plant_cfg(home, "Devel/p/.git/config", "[user]\n\tname = x\n[remote \"origin\"]\n\turl = u\n[core]\n\tbare = false\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 0 and findings(out) == [], "ordinary keys are not findings", str(out))


def test_config_deeper_than_seven_levels(home):
    rel = "Devel/a/b/c/d/e/f/g/h/i/.git/config"
    plant_cfg(home, rel, "[core]\n\tpager = p\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["git-key: ~/%s: core.pager = p" % rel], "a deep config is read", str(out))


def test_module_config_at_any_depth(home):
    rel = "Devel/p/.git/modules/a/b/config"
    plant_cfg(home, rel, "[core]\n\teditor = e\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and findings(out) == ["git-key: ~/%s: core.editor = e" % rel], "a module config is read", str(out))


def test_config_worktree(home):
    rel = ".local/share/chezmoi/.git/worktrees/w/config.worktree"
    plant_cfg(home, rel, "[core]\n\tfsmonitor = f\n")
    rel2 = "Devel/q/config.worktree"
    plant_cfg(home, rel2, "[core]\n\tpager = p\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and sorted(findings(out)) == sorted(["git-key: ~/%s: core.fsmonitor = f" % rel, "git-key: ~/%s: core.pager = p" % rel2]),
        "config.worktree files are read, under any root", str(out))


def test_the_other_roots_are_read(home):
    plant_cfg(home, ".local/share/chezmoi-overlay/.git/config", "[core]\n\tpager = p\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and len(findings(out)) == 1, "the second root is read", str(out))


def test_configs_outside_the_roots_and_plain_files_named_config_are_not_read(home):
    plant_cfg(home, "other/.git/config", "[core]\n\tpager = p\n")
    plant_cfg(home, "Devel/p/config", "[core]\n\tpager = p\n")
    plant_cfg(home, "Devel/p/.git/objects/x/config", "[core]\n\tpager = p\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 0 and findings(out) == [], "none of these is a git config", str(out))


def test_symlinked_folder_under_a_root_is_not_followed(home):
    plant_cfg(home, "elsewhere/.git/config", "[core]\n\tpager = p\n")
    (home / "Devel").mkdir()
    (home / "Devel" / "lnk").symlink_to(home / "elsewhere")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 0 and findings(out) == [], "a symlinked folder is not descended", str(out))


def test_unparsable_config_is_a_finding(home):
    plant_cfg(home, "Devel/p/.git/config", "[core\n\tbroken\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and len(findings(out)) == 1 and findings(out)[0].startswith("git-config-error: ~/Devel/p/.git/config"),
        "an unreadable config is a finding", str(out))


def test_includes_are_not_followed(home):
    plant_cfg(home, "Devel/p/.git/inc", "[core]\n\tpager = p\n")
    plant_cfg(home, "Devel/p/.git/config", "[include]\n\tpath = inc\n")
    rc, out, _ = run(home, "--since", SINCE)
    # The include.path key itself is not on the list; the tool reads the file as written.
    chk(findings(out) == [] and rc == 0, "an include is not expanded", str(out))


def test_tracked_configs_links_are_counted_not_reported(home):
    d = home / STATE / "mise" / "tracked-configs"
    d.mkdir(parents=True)
    for i in range(3):
        (d / ("l%d" % i)).symlink_to("/x")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 0 and findings(out) == [], "tracked-configs links are no finding", str(out))
    chk("note: tracked-configs: 3 links" in out, "the count is printed", str(out))


def test_expected_line_suppresses_and_is_counted(home):
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\tpager = p\n")
    exp = home / "exp"
    exp.write_text("# a comment\n\ngit-key: ~/Devel/p/.git/config: core.pager = p\n")
    rc, out, _ = run(home, "--since", SINCE, "--expected", str(exp))
    chk(rc == 0 and findings(out) == [], "an expected line suppresses its finding", str(out))
    chk(any("1 expected" in l for l in out if l.startswith("no finding:")), "the summary counts it", str(out))


def test_changed_value_is_a_finding_again(home):
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\tpager = other\n")
    exp = home / "exp"
    exp.write_text("git-key: ~/Devel/p/.git/config: core.pager = p\n")
    rc, out, _ = run(home, "--since", SINCE, "--expected", str(exp))
    chk(rc == 1 and findings(out) == ["git-key: ~/Devel/p/.git/config: core.pager = other"], "a changed value is reported", str(out))


def test_expected_by_variable_and_by_default_path(home):
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\tpager = p\n")
    line = "git-key: ~/Devel/p/.git/config: core.pager = p\n"
    exp = home / "exp"
    exp.write_text(line)
    rc, out, _ = run(home, "--since", SINCE, env_extra={"SANDBOX_ROUTE_SCAN_EXPECTED": str(exp)})
    chk(rc == 0, "the variable names the list", str(out))
    d = home / ".dotlocal" / "sandbox-route-scan"
    d.mkdir(parents=True)
    (d / "expected").write_text(line)
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 0, "the default path is read", str(out))
    rc, out, _ = run(home, "--since", SINCE, "--expected", str(home / "none"))
    chk(rc == 2, "a named list that is missing is a usage error", str(out))


def test_no_expected_file_means_every_hit_is_a_finding(home):
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\tpager = p\n")
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1 and len(findings(out)) == 1, "no list: a finding", str(out))


def test_link_finding_can_be_expected(home):
    d = home / STATE / "seam-probe"
    d.mkdir(parents=True)
    (d / "l").symlink_to("t")
    exp = home / "exp"
    exp.write_text("link: ~/.local/state/seam-probe/l -> t\n")
    rc, out, _ = run(home, "--since", SINCE, "--expected", str(exp))
    chk(rc == 0 and findings(out) == [], "a link line can be expected", str(out))


def _snapshot(root):
    return sorted((str(p), p.lstat().st_mtime_ns) for p in [root, *root.rglob("*")])


def test_it_writes_nothing(home):
    (home / STATE / "git-snapshot").mkdir(parents=True)
    (home / STATE / "git-snapshot" / "l").symlink_to("t")
    plant_cfg(home, "Devel/p/.git/config", "[core]\n\tpager = p\n")
    before = _snapshot(home)
    rc, out, _ = run(home, "--since", SINCE)
    chk(rc == 1, "findings exist", str(out))
    chk(_snapshot(home) == before, "the fixture is unchanged")
    chk(list((home.parent / "tmpdir").iterdir()) == [], "nothing is written to TMPDIR")


def test_help_says_what_it_scans_and_asks(home):
    rc, out, err = run(home, "--help")
    text = "\n".join(out)
    chk(rc == 0 and err == "", "--help prints on stdout, exit 0", err)
    for needle in ("symlink", "oh-my-zsh", "--since", "hooksPath", "tracked-configs", "Exit", "expected", "--expected",
                   "SANDBOX_ROUTE_SCAN_EXPECTED", "stop", "director"):
        chk(needle in text, "help mentions %s" % needle)


if __name__ == "__main__":
    base = tempfile.mkdtemp(prefix="srs-basetemp-")
    try:
        sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base, *sys.argv[1:]]))
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
