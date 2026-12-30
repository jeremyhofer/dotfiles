#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for python39-lint, which refuses the constructs Python 3.9 cannot load in a Python tool.

Run: python3 tests/apply-suites.py run suite-python39-lint
 or: uv run --script tests/test-python39-lint.py [-k <pattern>]

Each check is held by a planted defect that must exit 1 naming the file and line, and a clean twin
that must exit 0: a `match` statement; an `X | Y` annotation with and without
`from __future__ import annotations`; a top-level `import tomllib` and one inside a function; each way
to name a module that 3.9 lacks, each place that runs at load, and each guard; which files
tests/test-python39-syntax.sh hands over, and how far its named exceptions reach;
`--tracked` in a scratch git repository (a `python3` shebang is checked, `uv run --script` and a
non-Python file are skipped, `--exclude` is honored); the exit-2 cases; and the f-string form that
only 3.12 reads (a backslash or the enclosing quote inside a replacement field).
"""
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_python39-lint")


def lint(*args, cwd=None):
    return subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], cwd=cwd,
                          capture_output=True, text=True)


def py(tmp_path, text, name="t.py"):
    p = tmp_path / name
    p.write_text(text)
    return p


def test_match_statement_refused(tmp_path):
    p = py(tmp_path, "x = 1\nmatch x:\n    case 1:\n        pass\n")
    r = lint(p)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{p}:2: " in r.stdout and "match" in r.stdout
    assert "1 problem" in r.stdout.splitlines()[-1]


def test_union_annotation_refused_without_future_import(tmp_path):
    p = py(tmp_path, "import os\n\n\ndef f(a: int | None) -> str | None:\n    return None\n")
    r = lint(p)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{p}:4: " in r.stdout and "from __future__ import annotations" in r.stdout
    assert "2 problem" in r.stdout.splitlines()[-1]


def test_variable_annotation_union_refused(tmp_path):
    p = py(tmp_path, "x: int | None = None\n")
    r = lint(p)
    assert r.returncode == 1 and f"{p}:1: " in r.stdout


def test_union_annotation_clean_with_future_import(tmp_path):
    p = py(tmp_path, "from __future__ import annotations\n\n\ndef f(a: int | None) -> str | None:\n"
                     "    return None\n")
    r = lint(p)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 file(s) checked, 0 problem(s)" in r.stdout


def test_top_level_tomllib_refused(tmp_path):
    for src in ("import tomllib\n", "import os, tomllib\n", "from tomllib import loads\n"):
        p = py(tmp_path, "import os\n" + src)
        r = lint(p)
        assert r.returncode == 1, (src, r.stdout + r.stderr)
        assert f"{p}:2: " in r.stdout and "tomllib" in r.stdout


def test_tomllib_inside_function_clean(tmp_path):
    p = py(tmp_path, "def read():\n    import tomllib\n    return tomllib\n")
    r = lint(p)
    assert r.returncode == 0, r.stdout + r.stderr


# Modules that 3.9 lacks, one for each way a module can be named.
NEWER_MODULES = {
    "a whole module": ("import annotationlib\n", "annotationlib", "3.14"),
    "a module of a newer package": ("import compression.zstd as z\n", "compression", "3.14"),
    "a name from a newer package": ("from compression import zstd\n", "compression", "3.14"),
    "a newer submodule": ("import wsgiref.types\n", "wsgiref.types", "3.11"),
    "a newer submodule, from its package": ("from importlib.resources import abc\n", "importlib.resources.abc", "3.11"),
    "a name from a newer submodule": ("from string.templatelib import Template\n", "string.templatelib", "3.14"),
}
# Places outside a function that run as the module loads.
AT_LOAD = {
    "if": "if len(sys.argv) > 5:\n    pass\nelse:\n    import tomllib\n",
    "try with another handler": "try:\n    import tomllib\nexcept OSError:\n    tomllib = None\n",
    "a handler of a guard": "try:\n    import nothing_such\nexcept ImportError:\n    import tomllib\n",
    "finally": "try:\n    pass\nfinally:\n    import tomllib\n",
    "class body": "class A:\n    import tomllib\n",
    "with": "with open('x') as f:\n    import tomllib\n",
    "for": "for a in ():\n    import tomllib\n",
    "the branch 3.9 takes": "if sys.version_info >= (3, 11):\n    pass\nelse:\n    import tomllib\n",
    "a version 3.9 also has": "if sys.version_info >= (3, 9):\n    import tomllib\n",
}
GUARDED = {
    "ImportError": "try:\n    import tomllib\nexcept ImportError:\n    tomllib = None\n",
    "ModuleNotFoundError in a tuple": "try:\n    import tomllib\nexcept (OSError, ModuleNotFoundError):\n    tomllib = None\n",
    "Exception": "try:\n    import tomllib\nexcept Exception:\n    tomllib = None\n",
    "a bare except": "try:\n    import tomllib\nexcept:\n    tomllib = None\n",
    "the else of a guard": "try:\n    import tomllib\nexcept ImportError:\n    pass\nelse:\n    from tomllib import loads\n",
    "suppress": "import contextlib\nwith contextlib.suppress(ImportError):\n    import tomllib\n",
    "a version test": "if sys.version_info >= (3, 11):\n    import tomllib\nelse:\n    tomllib = None\n",
    "the else of a version test": "if sys.version_info < (3, 11):\n    tomllib = None\nelse:\n    import tomllib\n",
    "type checking": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import tomllib\n",
    "a method": "class A:\n    def f(self):\n        import tomllib\n",
}


@pytest.mark.parametrize("name", sorted(NEWER_MODULES))
def test_a_module_newer_than_39_is_refused_with_its_version(tmp_path, name):
    src, module, version = NEWER_MODULES[name]
    p = py(tmp_path, "import os\n" + src)
    r = lint(p)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{p}:2: " in r.stdout and f"`{module}`" in r.stdout and version in r.stdout, r.stdout
    assert "1 problem" in r.stdout.splitlines()[-1]


def test_modules_that_39_has_are_clean(tmp_path):
    p = py(tmp_path, "import importlib.resources, wsgiref.util, concurrent.futures\nfrom string import Template\n"
                     "from importlib import resources\nfrom . import tomllib\n")
    r = lint(p)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name", sorted(AT_LOAD))
def test_an_import_that_runs_as_the_module_loads_is_refused(tmp_path, name):
    p = py(tmp_path, "import sys\n" + AT_LOAD[name])
    line = 2 + AT_LOAD[name].splitlines().index(next(l for l in AT_LOAD[name].splitlines() if "import tomllib" in l))
    r = lint(p)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{p}:{line}: " in r.stdout and "1 problem" in r.stdout.splitlines()[-1], r.stdout


@pytest.mark.parametrize("name", sorted(GUARDED))
def test_a_guarded_import_is_clean(tmp_path, name):
    p = py(tmp_path, "import sys\n" + GUARDED[name])
    r = lint(p)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_module_of_the_same_name_beside_the_file_is_not_the_newer_one(tmp_path):
    p = py(tmp_path, "import compression\n")
    assert lint(p).returncode == 1
    (tmp_path / "compression.py").write_text("")
    r = lint(p)
    assert r.returncode == 0, r.stdout + r.stderr


def test_clean_file_and_two_files_counted(tmp_path):
    a = py(tmp_path, "x = 1\n", "a.py")
    b = py(tmp_path, "y: int | None = None\n", "b.py")
    r = lint(a, b)
    assert r.returncode == 1
    assert f"{b}:1: " in r.stdout and str(a) not in r.stdout.replace("2 file", "")
    assert "2 file(s) checked, 1 problem(s)" in r.stdout


def test_no_args_is_usage_error():
    r = lint()
    assert r.returncode == 2 and "usage" in r.stderr.lower()


def test_unreadable_file_is_exit_2(tmp_path):
    r = lint(tmp_path / "missing.py")
    assert r.returncode == 2 and "missing.py" in r.stderr


def test_unparseable_file_is_exit_2_naming_running_python(tmp_path):
    p = py(tmp_path, "def (:\n")
    r = lint(p)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "t.py" in r.stderr and "does not parse" in r.stderr
    assert "%d.%d" % sys.version_info[:2] in r.stderr


def test_help_documents_modes_and_exit_codes():
    r = lint("--help")
    assert r.returncode == 0
    for needle in ("--tracked", "--exclude", "match", "tomllib", "exit", "cannot"):
        assert needle in r.stdout.lower(), needle


# --- --tracked -----------------------------------------------------------------------------------

def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    w = tmp_path / "repo"
    w.mkdir()
    git(w, "init", "-q")
    bad = "#!/usr/bin/env python3\nx: int | None = None\n"
    (w / "bin").mkdir()
    (w / "bin/envtool").write_text(bad)
    (w / "bin/usrtool").write_text("#!/usr/bin/python3\nmatch 1:\n    case 1:\n        pass\n")
    (w / "bin/uvtool").write_text("#!/usr/bin/env -S uv run --script\nx: int | None = None\n")
    (w / "notes.txt").write_text("plain text, not (python\n")
    (w / "shell.sh").write_text("#!/bin/sh\necho hi\n")
    (w / "fixtures").mkdir()
    (w / "fixtures/bad_on_purpose").write_text(bad)
    (w / "untracked").write_text(bad)
    git(w, "add", "bin", "notes.txt", "shell.sh", "fixtures")
    git(w, "commit", "-q", "-m", "x")
    return w


def test_tracked_checks_python3_shebangs_only(repo):
    r = lint("--tracked", cwd=repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "bin/envtool:2: " in r.stdout and "bin/usrtool:2: " in r.stdout
    assert "fixtures/bad_on_purpose:2: " in r.stdout
    assert "uvtool" not in r.stdout and "untracked" not in r.stdout and "shell.sh" not in r.stdout
    assert "3 problem(s)" in r.stdout.splitlines()[-1]




def test_tracked_exclude_is_repeatable_and_a_glob(repo):
    r = lint("--tracked", "--exclude", "fixtures/*", "--exclude", "bin/usr*", cwd=repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "bin/envtool:2: " in r.stdout
    assert "fixtures" not in r.stdout and "usrtool" not in r.stdout
    assert "1 problem(s)" in r.stdout.splitlines()[-1]


def test_tracked_clean_repository_is_exit_0(repo):
    r = lint("--tracked", "--exclude", "fixtures/*", "--exclude", "bin/*", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr


def test_tracked_zero_matching_files_is_clean(tmp_path):
    w = tmp_path / "empty"
    w.mkdir()
    git(w, "init", "-q")
    (w / "a.sh").write_text("#!/bin/sh\n")
    git(w, "add", "a.sh")
    git(w, "commit", "-q", "-m", "x")
    r = lint("--tracked", cwd=w)
    assert r.returncode == 0 and "0 file(s) checked" in r.stdout


def test_tracked_outside_a_repository_is_exit_2(tmp_path):
    r = lint("--tracked", cwd=tmp_path)
    assert r.returncode == 2 and "git repository" in r.stderr


# --- the f-string form only 3.12 reads -----------------------------------------------------------

FSTRING_BAD = {
    "backslash": 'x = f"{\'\\n\'.join(y)}"\n',
    "same quote": 'x = f"{d["k"]}"\n',
    "same single quote": "x = f'{d['k']}'\n",
    "nested backslash": 'x = f"{f\'{y}\\n\'}"\n',
    "nested fstring same quote": 'x = f"{f"{y}"}"\n',
    "triple same": 'x = f"""{d["""k"""]}"""\n',
}
FSTRING_OK = {
    "backslash in literal part": 'x = f"a\\n{y}"\n',
    "other quote": "x = f\"{d['k']}\"\n",
    "triple outer": 'x = f"""{d["k"]}"""\n',
    "escaped braces": 'x = f"{{\\n}}{y}"\n',
    "dict in field": 'x = f"{ {1: 2}[1] }"\n',
    "plain string with backslash": 'x = "\\n".join(y)\n',
}


@pytest.mark.skipif(sys.version_info < (3, 12), reason="needs the tokenizer's f-string tokens")
@pytest.mark.parametrize("name", sorted(FSTRING_BAD))
def test_fstring_312_only_form_refused(tmp_path, name):
    p = py(tmp_path, "import os\n" + FSTRING_BAD[name])
    r = lint(p)
    assert r.returncode == 1, (name, r.stdout + r.stderr)
    assert f"{p}:2: " in r.stdout and "f-string" in r.stdout


@pytest.mark.skipif(sys.version_info < (3, 12), reason="needs the tokenizer's f-string tokens")
@pytest.mark.parametrize("name", sorted(FSTRING_OK))
def test_fstring_legal_forms_clean(tmp_path, name):
    p = py(tmp_path, FSTRING_OK[name])
    r = lint(p)
    assert r.returncode == 0, (name, r.stdout + r.stderr)


def test_every_tool_the_repository_deploys_is_clean():
    files = [str(f) for f in sorted((ROOT / source_path("private_dot_local/bin")).glob("executable_*"))
             if f.read_bytes()[:40].startswith((b"#!/usr/bin/env python3", b"#!/usr/bin/python3"))]
    files += [str(ROOT / "tests/apply-suites.py"), str(ROOT / "tests/seed-uv-cache.py"),
              str(ROOT / "setup/overlay-doctor"), str(ROOT / "setup/skill-page-check"),
              str(ROOT / "setup/external-pins"), str(ROOT / "setup/go-back")]
    r = lint(*files)
    assert r.returncode == 0, r.stdout + r.stderr


# --- test-python39-syntax.sh: which files it hands over ------------------------------------------

HELPERS = source_path("private_dot_local/share/seam-probe/suites/shared-repo-seats/")


@pytest.fixture
def tree(tmp_path):
    """A small checkout with that suite, the tool, the files it names and one deployed helper."""
    t = tmp_path / "tree"
    named = ("tests/apply-suites.py", "tests/seed-uv-cache.py", "tests/small_env.py", "setup/overlay-doctor",
             "setup/skill-page-check", "setup/external-pins", "setup/go-back")
    for rel, text in [(n, "x = 1\n") for n in named] + [
            (source_path("private_dot_local/bin/executable_python39-lint"), TOOL.read_text()),
            ("tests/test-python39-syntax.sh", (ROOT / "tests/test-python39-syntax.sh").read_text()),
            (HELPERS + "overlap.py", "import tomllib\n"), (HELPERS + "denymissing.py", "import tomllib\n"),
            (source_path("private_dot_local/share/other/helper.py"), "x = 1\n"),
            ("tests/source_dir.py", (ROOT / "tests/source_dir.py").read_text())]:
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / rel).write_text(text)
    return t


def syntax(tree):
    return subprocess.run(["sh", str(tree / "tests/test-python39-syntax.sh")], capture_output=True, text=True)


def test_the_suite_passes_a_tree_whose_one_fault_is_the_named_exceptions(tree):
    r = syntax(tree)
    assert r.returncode == 0 and "PASS" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("rel,text", [
    (source_path("private_dot_local/share/other/helper.py"), "import tomllib\n"),
    (source_path("private_dot_local/libexec/executable_tool"), "#!/usr/bin/python3 -I\nimport tomllib\n"),
    (source_path("dot_claude/hooks/executable_hook"), "#!/usr/bin/env python3\nimport tomllib\n"),
    (source_path("private_Library/x/run.py"), "import tomllib\n"),
])
def test_the_suite_hands_over_every_deployed_python_file(tree, rel, text):
    (tree / rel).parent.mkdir(parents=True, exist_ok=True)
    (tree / rel).write_text(text)
    r = syntax(tree)
    assert r.returncode != 0 and rel + ":" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("rel,text", [
    (source_path("private_dot_local/share/other/run"), "#!/usr/bin/env -S uv run --script\nimport tomllib\n"),
    (source_path("private_dot_local/share/other/run.py"), "#!/usr/bin/env -S uv run --script\nimport tomllib\n"),
    (source_path("private_dot_local/share/other/run.sh"), "#!/bin/sh\n# import tomllib\n"),
    ("overlay-skeleton/x.py", "import tomllib\n"),
])
def test_the_suite_leaves_out_what_brings_its_own_python_or_is_not_deployed(tree, rel, text):
    (tree / rel).parent.mkdir(parents=True, exist_ok=True)
    (tree / rel).write_text(text)
    r = syntax(tree)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name", ["overlap.py", "denymissing.py"])
@pytest.mark.parametrize("text", ["x = 1\n", "import tomllib\nx: int | None = None\n", "import wsgiref.types\n", None])
def test_an_exception_covers_the_toml_import_and_nothing_else(tree, name, text):
    if text is None:
        (tree / HELPERS / name).unlink()
    else:
        (tree / HELPERS / name).write_text(text)
    r = syntax(tree)
    assert r.returncode != 0 and name in r.stdout + r.stderr, r.stdout + r.stderr


def test_the_tool_passes_its_own_check():
    r = lint(TOOL)
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, *sys.argv[1:]]))
