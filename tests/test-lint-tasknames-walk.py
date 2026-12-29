#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for what lint-tasknames walks and how it judges the check/verify/validate triad: fixture
directories are skipped and counted, and a triad word is faulted only on positive evidence that the
task reads the wrong subject. The tool runs as a subprocess against a temp repository.

Run: python3 tests/apply-suites.py run suite-lint-tasknames-walk
 or: uv run --script tests/test-lint-tasknames-walk.py [-k <pattern>]

LINT_TASKNAMES_TOOL points the suite at another copy of the tool, so a deliberately broken copy can be
run through the same tests to show each one fail.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
TOOL = Path(os.environ.get("LINT_TASKNAMES_TOOL") or HERE.parent / source_path("private_dot_local") / "bin" / "executable_lint-tasknames")
SKILL = "| `build` | produce artifacts |\n| `test` | run tests |\n| `check` · `verify` · `validate` | the triad |\n"


@pytest.fixture
def repo(tmp_path):
    home = tmp_path / "home"
    (home / ".claude/skills/naming-build-tasks").mkdir(parents=True)
    (home / ".claude/skills/naming-build-tasks/SKILL.md").write_text(SKILL)
    r = tmp_path / "repo"
    r.mkdir()
    return r


def scripts(d, *names):
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(json.dumps({"scripts": {n: "true" for n in names}}))


def lint(repo):
    e = {k: v for k, v in os.environ.items() if not k.startswith("LINT_TASKNAMES_")}
    e["HOME"] = str(repo.parent / "home")
    e["LINT_TASKNAMES_ALLOWANCES"] = ""
    e = {k: v for k, v in e.items() if v != ""}
    return subprocess.run([sys.executable, str(TOOL), str(repo)], capture_output=True, text=True,
                          env=e, stdin=subprocess.DEVNULL)


def out(r):
    return r.stdout + r.stderr


# ---- fixture directories -----------------------------------------------------------------------

@pytest.mark.parametrize("fixture_dir", ["fixtures/webapp", "effect/fixture-ok", "a/fixture_typo",
                                         "__fixtures__/app", "Fixtures/app", "x/fixture"])
def test_a_fixture_directory_is_not_linted_and_is_counted(repo, fixture_dir):
    scripts(repo / fixture_dir, "test:e2e")
    r = lint(repo)
    assert r.returncode == 0, out(r)
    assert "test:e2e" not in r.stdout, out(r)
    assert "skipped: 1 fixture directory" in r.stdout, out(r)


def test_the_same_build_file_outside_a_fixture_directory_is_linted(repo):
    # The control: the name is an ERROR wherever it is not test input.
    scripts(repo / "webapp", "test:e2e")
    r = lint(repo)
    assert r.returncode == 1, out(r)
    assert "ERROR [npm:webapp] test:e2e: separator" in r.stdout, out(r)
    assert "skipped:" not in r.stdout, out(r)


@pytest.mark.parametrize("name", ["fixtureish", "prefixtures", "my-fixtures"])
def test_a_directory_only_resembling_a_fixture_name_is_linted(repo, name):
    scripts(repo / name, "test:e2e")
    r = lint(repo)
    assert "ERROR [npm:" in r.stdout and "test:e2e" in r.stdout, out(r)


def test_several_skipped_fixture_directories_are_listed(repo):
    scripts(repo / "fixtures/a", "test:e2e")
    scripts(repo / "t/fixture-b", "test:e2e")
    r = lint(repo)
    assert "skipped: 2 fixture directories" in r.stdout, out(r)
    assert "fixtures" in r.stdout and "t/fixture-b" in r.stdout, out(r)


# ---- the triad: positive evidence only ---------------------------------------------------------

def just(repo, text):
    (repo / "justfile").write_text(text)


def test_a_validate_that_hands_off_to_another_tool_is_not_faulted(repo):
    just(repo, 'validate project:\n    /bin/zsh ./trigger.sh {{project}} validate\n')
    r = lint(repo)
    assert "triad" not in r.stdout, out(r)
    assert r.returncode == 0, out(r)


def test_a_validate_that_reaches_a_live_target_is_not_faulted(repo):
    just(repo, 'validate-site:\n    curl -fsS https://example.invalid/health\n')
    r = lint(repo)
    assert "triad" not in r.stdout, out(r)


def test_a_validate_that_only_inspects_the_machine_is_faulted_as_verify(repo):
    just(repo, 'validate-units:\n    systemctl --user is-active foo.service\n')
    r = lint(repo)
    assert r.returncode == 1, out(r)
    assert "ERROR [just] validate-units: triad" in r.stdout and "`verify`" in r.stdout, out(r)


def test_a_check_that_reaches_a_live_target_is_still_faulted(repo):
    # The other triad rules are unchanged by the validate fix.
    just(repo, 'check-site:\n    curl -fsS https://example.invalid/\n')
    r = lint(repo)
    assert r.returncode == 1, out(r)
    assert "ERROR [just] check-site: triad" in r.stdout, out(r)


# ---- the Nx reader -----------------------------------------------------------------------------
# A stand-in `npx` answers for the failures and odd outputs; the last tests run the real Nx that
# this checkout installs, since only it shows what Nx does with a project it cannot read.

def graph(**targets):
    """The document `nx graph --print` writes, for projects given as name=[target, ...]."""
    nodes = {n: {"name": n, "data": {"targets": {t: {} for t in ts}}} for n, ts in targets.items()}
    return json.dumps({"graph": {"nodes": nodes, "dependencies": {}}}, indent=2) + "\n"


def stub_nx(repo, stdout="", stderr="", code=0):
    (repo / "nx.json").write_text("{}")
    bin_ = repo.parent / "bin"
    bin_.mkdir(exist_ok=True)
    npx = bin_ / "npx"
    npx.write_text(f"#!{sys.executable}\nimport sys\n"
                   "if sys.argv[1:] != ['--no-install', 'nx', 'graph', '--print']:\n"
                   "    sys.exit('unexpected call: ' + ' '.join(sys.argv[1:]))\n"
                   f"sys.stdout.write({stdout!r})\nsys.stderr.write({stderr!r})\nsys.exit({code})\n")
    npx.chmod(0o755)


def lint_nx(repo, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LINT_TASKNAMES_", "NX_"))}
    env.update(HOME=str(repo.parent / "home"), PATH=f"{repo.parent / 'bin'}{os.pathsep}{env['PATH']}")
    env.update(extra)
    return subprocess.run([sys.executable, str(TOOL), str(repo)], capture_output=True, text=True, env=env)


def refused(r):
    assert r.returncode == 2 and "READER ERROR [nx]" in r.stderr, out(r)
    assert "clean." not in r.stdout and "Traceback" not in r.stderr, out(r)


def test_one_graph_call_gives_every_projects_targets(repo):
    stub_nx(repo, graph(app=["build:app", "test"], lib=["lint:lib"]))
    r = lint_nx(repo)
    assert r.returncode == 1 and "nx(3)" in r.stdout, out(r)
    assert "[nx:app] build:app" in r.stdout and "[nx:lib] lint:lib" in r.stdout, out(r)


def test_text_before_the_graph_is_read_past(repo):
    stub_nx(repo, "\n NX   Daemon is not running\n{ not json\n{\"note\": 1}\n" + graph(app=["build:app"]))
    r = lint_nx(repo)
    assert r.returncode == 1 and "[nx:app] build:app" in r.stdout, out(r)


GOOD = graph(app=["test"])
UNREADABLE = {
    "nothing": "",
    "not json": "Something went wrong\n",
    "a cut document": GOOD[:len(GOOD) // 2],
    "text after the document": GOOD + "and more\n",
    "a list": "[]\n",
    "no graph": "{}\n",
    "no nodes": '{"graph": {}}\n',
    "no project": graph(),
    "a node with no data": '{"graph": {"nodes": {"app": {}}}}\n',
    "targets that are not a table": '{"graph": {"nodes": {"app": {"data": {"targets": []}}}}}\n',
}


@pytest.mark.parametrize("label", sorted(UNREADABLE))
def test_an_unreadable_or_empty_graph_is_refused(repo, label):
    stub_nx(repo, UNREADABLE[label])
    refused(lint_nx(repo))


def test_a_failed_call_is_refused_even_with_a_graph_on_stdout(repo):
    stub_nx(repo, GOOD, "boom\n", 1)
    refused(lint_nx(repo))


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_a_partial_graph_notice_is_refused(repo, stream):
    notice = "\n \x1b[33mNX\x1b[0m   An error occurred while processing the project graph. Showing partial graph.\n\n"
    if stream == "stdout":
        stub_nx(repo, notice + GOOD)
    else:
        stub_nx(repo, GOOD, notice)
    r = lint_nx(repo)
    refused(r)
    assert "partial graph" in r.stderr, out(r)


def test_a_missing_npx_is_refused(repo):
    (repo / "nx.json").write_text("{}")
    refused(lint_nx(repo, PATH=str(repo.parent / "home")))


def real_nx(repo, **projects):
    """An Nx workspace using this checkout's Nx, with each project's `project.json` text nested."""
    modules = HERE.parent / "node_modules"
    assert (modules / ".bin/nx").exists(), "run a frozen install: this test runs the repository's Nx"
    (repo / "node_modules").symlink_to(modules)
    (repo / "nx.json").write_text("{}")
    (repo / "package.json").write_text('{"name": "fixture", "version": "0.0.0"}')
    for name, text in projects.items():
        (repo / "packages" / name).mkdir(parents=True)
        (repo / "packages" / name / "project.json").write_text(text)
    # Nx's own directories stay inside the workspace they serve, and no outer NX_ variable reaches it.
    return lint_nx(repo, NX_DAEMON="false", NX_ISOLATE_PLUGINS="false", NX_SKIP_NATIVE_FILE_CACHE="true",
                   NX_CACHE_DIRECTORY=str(repo / ".nx/cache"),
                   NX_WORKSPACE_DATA_DIRECTORY=str(repo / ".nx/workspace-data"))


def project(name, target):
    return json.dumps({"name": name, "targets": {target: {"command": "true"}}})


def test_real_nx_keeps_no_copy_of_its_compiled_file(repo, monkeypatch):
    seen = []  # the one value only: a failure prints what is held here
    monkeypatch.setattr(subprocess, "run",
                        lambda *_args, **kwargs: seen.append(kwargs["env"].get("NX_SKIP_NATIVE_FILE_CACHE")))
    real_nx(repo, a=project("a", "test"))
    assert seen == ["true"]


def test_real_nx_a_bad_name_in_a_nested_project_json_is_refused(repo):
    r = real_nx(repo, a=project("a", "test"), b=project("b", "build:planted"))
    assert r.returncode == 1 and "ERROR [nx:b] build:planted: separator" in r.stdout, out(r)


@pytest.mark.parametrize("label,second", [("does not parse", '{"name": "b",'),
                                          ("repeats a name", project("a", "build:planted"))])
def test_real_nx_a_project_it_cannot_take_is_refused(repo, label, second):
    refused(real_nx(repo, a=project("a", "test"), b=second))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
