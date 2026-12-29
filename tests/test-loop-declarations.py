#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the loop declarations this repository ships in loops/: each loads through loop-time, its
root is this checkout whatever the machine's path to it, and every suite its command names is a suite
of this repository, so a renamed or deleted suite fails at commit time and not in the middle of a
measurement."""
import importlib.machinery
import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
TOOL = REPO / source_path("private_dot_local") / "bin" / "executable_loop-time"
CPU = REPO / "loops" / "suites-cpu.toml"


def _load():
    loader = importlib.machinery.SourceFileLoader("loop_time", str(TOOL))
    spec = importlib.util.spec_from_loader("loop_time", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["loop_time"] = mod
    loader.exec_module(mod)
    return mod


lt = _load()


def suite_projects():
    """The Nx projects tools/nx/suites.js makes: one `suite-<name>` per tests/test-<name>.sh or .py."""
    return {"suite-" + re.sub(r"\.(sh|py)$", "", p.name.removeprefix("test-"))
            for p in (REPO / "tests").glob("test-*") if p.suffix in (".sh", ".py")}


def named_projects(command):
    m = re.search(r"--projects=(\S+)", command)
    assert m, "the command names no --projects"
    return m.group(1).split(",")


def check_declaration(path):
    """The problems with one shipped declaration, empty when it is sound."""
    problems = []
    raw = tomllib.loads(path.read_text())
    if Path(raw.get("root", "")).is_absolute():
        problems.append(f"{path.name}: root '{raw['root']}' is absolute; it must be relative to the file, "
                        "so the declaration runs from any checkout")
    d = lt.load_decl(path)
    if d.root.resolve() != REPO.resolve():
        problems.append(f"{path.name}: root resolves to {d.root.resolve()}, not this checkout")
    known = suite_projects()
    for loop in d.loops:
        if not isinstance(loop.command, str) or "--projects=" not in loop.command:
            continue
        names = named_projects(loop.command)
        for dup in sorted({n for n in names if names.count(n) > 1}):
            problems.append(f"{path.name}: loop '{loop.id}' names {dup} twice")
        for n in names:
            if n not in known:
                problems.append(f"{path.name}: loop '{loop.id}' names {n}, which is no suite of this repository")
    return problems


def test_there_is_a_cpu_declaration_with_one_loop_named_cpu():
    d = lt.load_decl(CPU)
    assert [l.id for l in d.loops] == ["cpu"] and d.loops[0].runner == "nx"


def test_the_shipped_cpu_declaration_is_sound():
    assert check_declaration(CPU) == []


def test_every_declaration_in_loops_is_sound():
    files = sorted((REPO / "loops").glob("*.toml"))
    assert files
    assert [p for f in files for p in check_declaration(f)] == []


def test_the_cpu_declaration_runs_the_suites_in_a_cache_inside_the_workspace():
    loop = lt.load_decl(CPU).loops[0]
    assert loop.env["NX_CACHE_DIRECTORY"].startswith(".nx/")          # ignored by .gitignore's `.nx/`
    assert loop.cold_prep == [f"rm -rf {loop.env['NX_CACHE_DIRECTORY']}"]
    assert loop.env["NX_DAEMON"] == "false" and loop.env["UV_OFFLINE"] == "1"
    given = loop.env.get("NX_SKIP_NATIVE_FILE_CACHE")
    assert given == "true"


def test_the_cpu_declaration_names_no_serial_suite_and_no_suite_of_its_own_kind():
    """A serial suite waits for the whole machine, which a curve over NX_PARALLEL cannot measure."""
    names = named_projects(lt.load_decl(CPU).loops[0].command)
    for n in names:
        head = next(p for p in (REPO / "tests").glob(f"test-{n.removeprefix('suite-')}.*")).read_text().splitlines()[:10]
        assert "# run-all: serial" not in head, f"{n} is a serial suite"
    assert "suite-loop-time" not in names and "suite-loop-declarations" not in names


# -- the checker itself: each defect is planted in a copy of the real declaration, and must be seen --

def planted(tmp_path, find, replace):
    text = CPU.read_text()
    assert find in text
    p = tmp_path / "loops" / "planted.toml"
    p.parent.mkdir()
    p.write_text(text.replace(find, replace, 1))
    return p


def test_a_root_made_absolute_is_refused(tmp_path):
    p = planted(tmp_path, 'root = ".."', f'root = "{REPO}"')
    assert any("absolute" in x for x in check_declaration(p))


def test_a_root_that_is_another_directory_is_refused(tmp_path):
    p = planted(tmp_path, 'root = ".."', 'root = "."')
    assert any("not this checkout" in x for x in check_declaration(p))


def test_a_misspelled_suite_name_is_refused_naming_it(tmp_path):
    p = planted(tmp_path, "suite-adr-lint,", "suite-adr-lnit,")
    problems = check_declaration(p)
    assert any("suite-adr-lnit" in x and "no suite" in x for x in problems)


def test_a_suite_named_twice_is_refused(tmp_path):
    p = planted(tmp_path, "suite-adr-lint,", "suite-adr-lint,suite-adr-lint,")
    assert any("twice" in x for x in check_declaration(p))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
