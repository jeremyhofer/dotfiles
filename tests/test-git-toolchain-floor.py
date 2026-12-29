#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-toolchain-floor, the global pre-commit hook that refuses a commit declaring a
Python or Node release below the floor in `~/.config/fleet/toolchain.toml`.

Run: python3 tests/apply-suites.py run suite-git-toolchain-floor
 or: uv run --script tests/test-git-toolchain-floor.py [-k <pattern>]

Most cases make real commits in a scratch HOME whose only git config is the hook entry read from
this repository's `dot_gitconfig`, run through the real hook-launcher and the real fleet-decl, with
a fleet manifest naming the scratch repository and tagging it `active`, and a floor file of
Python 3.15 and Node 26. What is held:

* each planted declaration below the floor is refused naming its file and line: a pyproject
  `requires-python = ">=3.14"`, a `.python-version` of `3.14`, a PEP 723 header of `>=3.12`, a
  `package.json` `engines.node` of `>=24`, a mise `[tools]` list holding an older release, a
  pre-commit `default_language_version` of `python3.12`; and each, at the floor, commits;
* only ADDED lines are judged: an existing below-floor line commits beside an unrelated edit;
* `.toolchain-floor`'s `exclude:` lets a fixture path hold an older release; `node_modules` is
  never judged; an unknown `.toolchain-floor` key is an error;
* a repository the manifest does not list, one not tagged `active`, one tagged `upstream`, a machine
  with no manifest, and a machine with no floor file commit untouched; an unreadable manifest and a
  floor file with an unknown key refuse with exit 2;
* `--all` reports an existing below-floor declaration;
* the range and pin rules, case by case, on the tool's own functions.
"""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / source_path("private_dot_local/bin")
TOOL = BIN / "executable_git-toolchain-floor"
HOOK = "toolchain-floor-pre-commit"
FLOOR = 'python_floor = "3.15"\nnode_floor = "26"\n'


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    for src, name in ((TOOL, "git-toolchain-floor"),
                      (BIN / "executable_hook-launcher", "hook-launcher"),
                      (BIN / "executable_fleet-decl", "fleet-decl")):
        shutil.copy(src, bindir / name)
        (bindir / name).chmod(0o755)
    floor = home / ".config/fleet/toolchain.toml"
    floor.parent.mkdir(parents=True)
    floor.write_text(FLOOR)
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n")
    for key in ("command", "event"):
        val = subprocess.run(["git", "config", "--file", str(ROOT / source_path("dot_gitconfig")), "--get",
                              f"hook.{HOOK}.{key}"], capture_output=True, text=True)
        assert val.returncode == 0, f"dot_gitconfig declares no hook.{HOOK}.{key}"
        subprocess.run(["git", "config", "--file", str(cfg), f"hook.{HOOK}.{key}",
                        val.stdout.strip()], check=True)
    work = tmp_path / "work"
    record = tmp_path / "mani.yaml"
    manifest(record, work, "[internal, active]")
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for k in ("DOTFILES_MISE_SHIMS", "FLEET_TOOLCHAIN"):
        e.pop(k, None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1",
             XDG_CONFIG_HOME=str(home / ".config"), FLEET_RECORD=str(record),
             PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    run(e, tmp_path, "init", "-q", str(work))
    return work, record, e


def manifest(record, work, tags):
    record.write_text(f"projects:\n  work:\n    scope: {work}\n    tags: {tags}\n")


def run(e, cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=cwd, env=e, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stderr}")
    return p


def put(w, name, text):
    path = w / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def commit(e, w, *paths):
    run(e, w, "add", "--", *paths)
    return run(e, w, "commit", "-qm", "m", check=False)


def refused(p, *words):
    assert p.returncode != 0, "the commit was not refused"
    for word in words:
        assert word in p.stdout + p.stderr, f"{word!r} missing from:\n{p.stdout}{p.stderr}"


def committed(p):
    assert p.returncode == 0, f"the commit was refused:\n{p.stdout}{p.stderr}"


PYPROJECT = '[project]\nname = "x"\nversion = "1"\nrequires-python = "{}"\n'
SCRIPT = '#!/usr/bin/env -S uv run --script\n# /// script\n# requires-python = "{}"\n# ///\nprint(1)\n'
PACKAGE = '{{\n  "name": "x",\n  "engines": {{\n    "node": "{}"\n  }}\n}}\n'

PLANTS = [
    ("pyproject.toml", PYPROJECT, ">=3.14", ">=3.15", 4, "requires-python"),
    (".python-version", "{}\n", "3.14", "3.15.2", 1, ".python-version"),
    ("bin/tool", SCRIPT, ">=3.12", ">=3.15", 3, "PEP 723 requires-python"),
    ("package.json", PACKAGE, ">=24", ">=26.13.0 <27.0.0", 4, "engines.node"),
    ("mise.toml", '[tools]\npython = ["{}"]\n', "3.15.2\", \"3.12.13", "3.15.2", 2, "mise python"),
    (".pre-commit-config.yaml", "default_language_version:\n  python: {}\n", "python3.12",
     "python3.15", 2, "pre-commit python"),
    (".tool-versions", "nodejs {}\n", "24.11.0", "26.13.0", 1, ".tool-versions nodejs"),
]


@pytest.mark.parametrize("name,template,low,ok,line,label", PLANTS,
                         ids=[p[0] for p in PLANTS])
def test_a_planted_declaration_below_the_floor_is_refused_and_at_the_floor_commits(
        env, name, template, low, ok, line, label):
    w, _, e = env
    put(w, name, template.format(low))
    refused(commit(e, w, name), f"{name}:{line}: {label}", "floor", "hint:")
    put(w, name, template.format(ok))
    committed(commit(e, w, name))


def test_only_added_lines_are_judged(env):
    w, _, e = env
    put(w, "pyproject.toml", PYPROJECT.format(">=3.12"))
    with_floor_off(e, lambda: committed(commit(e, w, "pyproject.toml")))
    put(w, "pyproject.toml", PYPROJECT.format(">=3.12").replace('version = "1"', 'version = "2"'))
    committed(commit(e, w, "pyproject.toml"))


def with_floor_off(e, fn):
    floor = Path(e["XDG_CONFIG_HOME"]) / "fleet/toolchain.toml"
    floor.rename(floor.with_suffix(".off"))
    try:
        fn()
    finally:
        floor.with_suffix(".off").rename(floor)


def test_an_excluded_fixture_path_may_hold_an_older_release(env):
    w, _, e = env
    put(w, ".toolchain-floor", "# fixtures test an older release on purpose\nexclude: fixtures/old\n")
    put(w, "fixtures/old/.python-version", "3.12\n")
    committed(commit(e, w, ".toolchain-floor", "fixtures/old/.python-version"))
    put(w, "fixtures/other/.python-version", "3.12\n")
    refused(commit(e, w, "fixtures/other/.python-version"), "fixtures/other/.python-version:1:")


def test_node_modules_is_never_judged(env):
    w, _, e = env
    put(w, "node_modules/dep/package.json", PACKAGE.format(">=12"))
    committed(commit(e, w, "node_modules/dep/package.json"))


def test_an_unknown_toolchain_floor_key_is_an_error(env):
    w, _, e = env
    put(w, ".toolchain-floor", "exlude: fixtures\n")  # codespell:ignore exlude
    put(w, ".python-version", "3.15.2\n")
    p = commit(e, w, ".toolchain-floor", ".python-version")
    refused(p, "expected `exclude: <path prefix>`")


@pytest.mark.parametrize("tags", ["[internal]", "[internal, active, upstream]"])
def test_a_repository_not_active_or_upstream_is_untouched(env, tags):
    w, record, e = env
    manifest(record, w, tags)
    put(w, ".python-version", "3.12\n")
    committed(commit(e, w, ".python-version"))


def test_a_repository_the_manifest_does_not_list_is_untouched(env, tmp_path):
    w, record, e = env
    manifest(record, tmp_path / "elsewhere", "[internal, active]")
    put(w, ".python-version", "3.12\n")
    committed(commit(e, w, ".python-version"))


def test_a_machine_with_no_manifest_is_untouched(env):
    w, record, e = env
    record.unlink()
    put(w, ".python-version", "3.12\n")
    committed(commit(e, w, ".python-version"))


def test_a_machine_with_no_floor_file_is_untouched(env):
    w, _, e = env
    put(w, ".python-version", "3.12\n")
    with_floor_off(e, lambda: committed(commit(e, w, ".python-version")))


def test_an_unreadable_manifest_refuses(env):
    w, record, e = env
    record.write_text("projects: [unclosed\n")
    put(w, ".python-version", "3.15.2\n")
    refused(commit(e, w, ".python-version"), "fleet manifest could not be read")


def test_a_floor_file_with_an_unknown_key_refuses(env):
    w, _, e = env
    (Path(e["XDG_CONFIG_HOME"]) / "fleet/toolchain.toml").write_text('pyhton_floor = "3.15"\n')
    put(w, ".python-version", "3.15.2\n")
    refused(commit(e, w, ".python-version"), "expected one of python_floor")


def test_all_reports_an_existing_declaration_below_the_floor(env):
    w, _, e = env
    put(w, "pyproject.toml", PYPROJECT.format(">=3.12"))
    put(w, "bin/tool", SCRIPT.format(">=3.11"))
    with_floor_off(e, lambda: committed(commit(e, w, "pyproject.toml", "bin/tool")))
    p = subprocess.run(["git-toolchain-floor", "--all"], cwd=w, env=e, capture_output=True,
                       text=True)
    assert p.returncode == 1, p.stdout + p.stderr
    assert "pyproject.toml:4: requires-python '>=3.12'" in p.stdout
    assert "bin/tool:3: PEP 723 requires-python '>=3.11'" in p.stdout


def load_tool():
    loader = importlib.machinery.SourceFileLoader("git_toolchain_floor", str(TOOL))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


T = load_tool()
PY, NODE = (3, 15), (26,)


@pytest.mark.parametrize("spec,ok", [
    (">=3.15", True), ("~=3.15", True), ("==3.15.*", True), ("^3.15", True),
    (">=3.15,<4", True), (">= 3.15.2", True), (">3.15", True),
    (">3.14", False), ("<4", False), ("*", False), ("", False), ("^3.8", False),
    (">=3.14", False), (">=3.15 || >=3.9", False), ("!=3.14", False),
])
def test_python_ranges(spec, ok):
    assert (T.judge_range(spec, PY) is None) is ok, T.judge_range(spec, PY)


@pytest.mark.parametrize("spec,ok", [
    (">=26.13.0 <27.0.0", True), ("^26", True), ("26.x", True), ("26 - 27", True),
    (">=24", False), ("24 - 26", False), ("^24 || ^26", False), ("x", False),
])
def test_node_ranges(spec, ok):
    assert (T.judge_range(spec, NODE) is None) is ok, T.judge_range(spec, NODE)


@pytest.mark.parametrize("pin,floor,ok", [
    ("3", PY, True), ("3.15", PY, True), ("3.15.2", PY, True), ("latest", PY, True),
    ("3.14", PY, False), ("3.14.9", PY, False), ("system", PY, False), ("pypy3.10", PY, False),
    ("26", NODE, True), ("v26.13.0", NODE, True), ("lts/*", NODE, True),
    ("24.11.0", NODE, False), ("lts/iron", NODE, False),
])
def test_pins(pin, floor, ok):
    assert (T.judge_pin(pin, floor) is None) is ok, T.judge_pin(pin, floor)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, *__import__("sys").argv[1:]]))
