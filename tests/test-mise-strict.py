#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""mise's strict setup, checked on this machine: the suite a domain runs once it turns strict on.

Run: python3 tests/apply-suites.py run suite-mise-strict
 or: uv run --script tests/test-mise-strict.py [-k <pattern>]

WHY IT EXISTS. The base recommends a strict mise setup and turns it on nowhere; a domain turns it on
with the chezmoi data value `miseStrict` (docs/reference/private-layer.md, "mise's strict setup"),
which deploys the base's drop-in `<mise config dir>/conf.d/30-strict.toml`. A later drop-in of the
domain's can set any of its values again, and a new mise can change what a value does, so this
suite checks, at every apply, that the machine still runs strict and that each setting behaves:
  * the settings resolve strict under every drop-in the machine deploys: `auto_install` and
    `not_found_system_fallback` false, and `paranoid` holding `plugins`, `provenance` and
    `env_files` (`true`, all four, counts);
  * a missing version fails: a pinned Node that is not installed fails the command, names the
    version, and does not run the next `node` on PATH;
  * `env_files` refuses: a file `_.file` loads is refused until it is approved (`mise trust
    <file>`), and refused again once its contents change after the approval;
  * `plugins` refuses: installing a community plugin (`mise install asdf:<name>@<version>`) fails
    with paranoid mode's own refusal, offline, before anything is cloned.
`provenance` is checked as a value only. It acts at install time, re-running a backend's provenance
checks against the network, so no offline probe can watch it refuse (mise's documentation,
paranoid.html, read 2026-12-08: it "re-verifies provenance on every install"). A failing check fails
the suite, and so the apply.

ACTIVE, OR INERT. The suite runs only where the strict drop-in is deployed, its presence being the
switch as deployed, read from the file for the reasons tests/test-mise-installed.py gives for its own
drop-in. Without it every machine test SKIPs, naming the path; the plant tests below run everywhere
mise is installed, so the checks are seen to fail on every machine that runs the suite. With the
drop-in and no mise on PATH, the suite fails.

WHAT IT ASKS OF THE RUNNER (`env` line in tests/coverage.map): the caller's HOME, XDG_CONFIG_HOME
and MISE_CONFIG_DIR, which say where this machine's strict drop-in is; under a new HOME every machine
test would skip. A failure prints no environment, as that suite says for its own.

THE SCRATCH WORLD IS test-mise-installed.py's. Every probe runs through that suite's Rig: mise's data,
state and cache directories in a temporary directory, the machine's config dir read and never
written, the caller's MISE_*, __MISE_*, SOPS_* and CI variables dropped, installing switched off for
every probe but the missing-version one. Its docstring has the reasons. The plugin probe also runs
with MISE_OFFLINE=1, so a mise that did not refuse fails at the network rather than cloning.

EACH CHECK IS SEEN TO FAIL, EVERY RUN. Beside each machine test, a plant test runs the same check in
a scratch world whose config dir carries this repository's own 30-strict.toml: unchanged it must
pass (the control, which also checks the file the base deploys), and with one defect planted it must
report it: a later drop-in setting each of the five values back (one plant per value and per
category), the system fallback forced on, `env_files` left out of `paranoid`, `plugins` left out of
it.

Needs, where active: mise. The plugin probe names a plugin from mise's built-in registry that is a
community plugin (COMMUNITY_PLUGIN); if a future mise drops it or vets it, the probe reports that its
plugin is no longer a community one, and the name is changed here.
"""
import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("mise_installed", HERE / "test-mise-installed.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

STRICT_DROPIN = Path("conf.d") / "30-strict.toml"
SOURCE_STRICT_DROPIN = HERE.parent / source_path("dot_config") / "mise" / STRICT_DROPIN
CATEGORIES = ("plugins", "provenance", "env_files")
COMMUNITY_PLUGIN = "zigmod"
ENV_VAR = "DOTFILES_MISE_STRICT_PROBE"

STRICT = (M.mise_config_dir(os.environ) / STRICT_DROPIN).is_file()
machine = pytest.mark.skipif(
    not STRICT, reason=f"strict is not on here: {M.mise_config_dir(os.environ) / STRICT_DROPIN} is not "
                       "deployed (miseStrict; looked for under MISE_CONFIG_DIR, XDG_CONFIG_HOME or HOME)")


# --- the checks: setup builds a fixture, probe returns the problems --------------------------------------

def paranoid_categories(value: str) -> set:
    """`mise settings get paranoid` prints `true` (all four), `false` (none, an empty list included)
    or a JSON-style list such as ["env_files", "plugins"]."""
    v = value.strip()
    if v == "true":
        return {"config", *CATEGORIES}
    if v in ("false", ""):
        return set()
    return {c.strip().strip('"') for c in v.strip("[]").split(",") if c.strip()}


def probe_settings(rig) -> list:
    problems = []
    for name in ("auto_install", "not_found_system_fallback"):
        got = rig.setting(name)
        if got != "false":
            problems.append(f"{name} is {got}, not false: a later drop-in set it again")
    got = rig.setting("paranoid")
    have = paranoid_categories(got)
    for c in CATEGORIES:
        if c not in have:
            problems.append(f"paranoid lacks {c} (it is {got}): a later drop-in replaced the list")
    return problems


def setup_env_file(rig) -> Path:
    proj = rig.project("envfile", {"mise.toml": '[env]\n_.file = "strict.env"\n',
                                   "strict.env": f"{ENV_VAR}=loaded\n"})
    rig.trust(proj / "mise.toml")  # the config is trusted; the file it loads is not
    return proj


def _read_env(rig, proj: Path):
    return rig.run([rig.mise, "x", "--", "sh", "-c", f'printf "%s" "${ENV_VAR}"'], proj)


def _refused(r, what: str) -> list:
    problems = []
    if r.returncode == 0:
        problems.append(f"{what} was not refused: exit 0, value {r.stdout!r}")
    if "loaded" in r.stdout or "edited" in r.stdout:
        problems.append(f"{what} reached a process")
    if "not trusted" not in r.stderr:
        problems.append(f"the refusal of {what} does not say it is not trusted: {r.stderr.strip()[-300:]!r}")
    return problems


def probe_env_file(rig, proj: Path) -> list:
    """Refused unapproved; loads once approved; refused again after an edit. The file is restored
    to its first contents and left unapproved, so the probe can run again on the same fixture."""
    env_file = proj / "strict.env"
    problems = _refused(_read_env(rig, proj), "an unapproved env file")
    rig.trust(env_file)
    r = _read_env(rig, proj)
    if r.returncode != 0 or r.stdout != "loaded":
        problems.append(f"an approved env file did not load: exit {r.returncode}, value {r.stdout!r}, "
                        f"stderr {r.stderr.strip()[-300:]!r}")
    env_file.write_text(f"{ENV_VAR}=edited\n")
    problems += _refused(_read_env(rig, proj), "an env file edited after its approval")
    env_file.write_text(f"{ENV_VAR}=loaded\n")
    rig.mise_ok("trust", "--untrust", str(env_file))
    return problems


def probe_plugins(rig) -> list:
    r = rig.run([rig.mise, "install", f"asdf:{COMMUNITY_PLUGIN}@1"], rig.root / "neutral",
                {"MISE_OFFLINE": "1", "MISE_YES": "false"})
    out = r.stdout + r.stderr
    if "community-developed plugin" not in out:
        return [f"the probe's plugin {COMMUNITY_PLUGIN!r} is no longer a community plugin in this mise's "
                f"registry, so the probe cannot see the refusal; name another in COMMUNITY_PLUGIN "
                f"(exit {r.returncode}, output {out.strip()[-300:]!r})"]
    if r.returncode != 0 and "refusing to install community-developed plugin" in out:
        return []
    return [f"installing the community plugin {COMMUNITY_PLUGIN!r} was not refused by "
            f"paranoid mode: exit {r.returncode}, output {out.strip()[-300:]!r}"]


# --- this machine ----------------------------------------------------------------------------------

@pytest.fixture
def rig(tmp_path):
    if shutil.which("mise") is None:
        pytest.fail(f"strict is on here ({M.mise_config_dir(os.environ) / STRICT_DROPIN} is deployed) but "
                    "mise is not on PATH: install it from the package manager")
    return M.Rig(tmp_path / "rig", M.mise_config_dir(os.environ), Path.home(), dict(os.environ))


@machine
def test_the_settings_are_strict(rig):
    assert probe_settings(rig) == []


@machine
def test_a_missing_version_fails(rig):
    assert M.probe_missing(rig, M.setup_missing(rig)) == []


@machine
def test_env_files_refuses_an_unapproved_or_edited_file(rig):
    assert probe_env_file(rig, setup_env_file(rig)) == []


@machine
def test_plugins_refuses_a_community_plugin(rig):
    assert probe_plugins(rig) == []


# --- each check against a planted defect, in a scratch world --------------------------------------------

@pytest.fixture
def scratch(tmp_path):
    """A rig whose config dir carries this repository's strict drop-in and nothing else."""
    if shutil.which("mise") is None:
        pytest.skip("mise is not installed")
    cfg = tmp_path / "cfg"
    (cfg / "conf.d").mkdir(parents=True)
    (cfg / STRICT_DROPIN).write_text(SOURCE_STRICT_DROPIN.read_text())
    home = tmp_path / "home"
    home.mkdir()
    return M.Rig(tmp_path / "rig", cfg, home, dict(os.environ, XDG_CONFIG_HOME=str(home / ".config")))


def undo(rig, body: str) -> None:
    """A later drop-in, as a domain's would be, setting something back."""
    (Path(rig.env["MISE_CONFIG_DIR"]) / "conf.d" / "90-undo.toml").write_text("[settings]\n" + body + "\n")


@pytest.mark.parametrize("plant,expect", [
    ("auto_install = true", "auto_install is true"),
    ("not_found_system_fallback = true", "not_found_system_fallback is true"),
    ('paranoid = ["provenance", "env_files"]', "paranoid lacks plugins"),
    ('paranoid = ["plugins", "env_files"]', "paranoid lacks provenance"),
    ('paranoid = ["plugins", "provenance"]', "paranoid lacks env_files"),
    ("paranoid = false", "paranoid lacks plugins"),
])
def test_plant_a_setting_set_back(scratch, plant, expect):
    assert probe_settings(scratch) == []
    undo(scratch, plant)
    assert any(p.startswith(expect) for p in probe_settings(scratch))


def test_plant_paranoid_true_counts_as_all():
    assert paranoid_categories("true") >= set(CATEGORIES)
    assert paranoid_categories('["env_files", "plugins"]') == {"env_files", "plugins"}
    assert paranoid_categories("false") == set()


def test_plant_missing_version_falls_back(scratch):
    proj = M.setup_missing(scratch)
    assert M.probe_missing(scratch, proj) == []
    problems = M.probe_missing(scratch, proj, {"MISE_NOT_FOUND_SYSTEM_FALLBACK": "true"})
    assert any("fell back to the system" in p for p in problems)


def test_plant_env_files_left_out(scratch):
    proj = setup_env_file(scratch)
    assert probe_env_file(scratch, proj) == []
    undo(scratch, 'paranoid = ["plugins", "provenance"]')
    problems = probe_env_file(scratch, proj)
    assert any(p.startswith("an unapproved env file was not refused") for p in problems)
    assert any(p.startswith("an env file edited after its approval was not refused") for p in problems)


def test_plant_plugins_left_out(scratch):
    assert probe_plugins(scratch) == []
    undo(scratch, 'paranoid = ["provenance", "env_files"]')
    assert any("was not refused by paranoid mode" in p for p in probe_plugins(scratch))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-rs", "--tb=short", *sys.argv[1:]]))
