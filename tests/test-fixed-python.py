#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pyyaml==6.0.3"]
# ///
"""Tests for the tools that start with a fixed Python, `#!/usr/bin/python3 -I`.

What a session can write must not choose what such a tool runs: a cache folder, a variable, a file
in the working folder, a version manager's settings file, a program earlier on PATH. Each of those
is planted here in a fixture under the test's own temporary directory, with its own HOME, uv cache
and mise folders, and every plant writes a marker file when it runs. Nothing reads or writes the
real caches.

PyYAML is a dependency for one comparison: prose-lint reads frontmatter with `yq`, and the fields it
gets are held against PyYAML's on every tracked Markdown file that has such a block."""
import ast
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
import yaml
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BIN = ROOT / source_path("private_dot_local") / "bin"
TOOLS = ("bing-webmaster", "fleet-slot", "fleet-wait", "git-branch-gone", "land", "loop-time",
         "prose-lint", "seam-probe", "verify-task-io")
TOML_TOOLS = ("lint-tasknames", "loop-time", "prose-lint", "seam-probe", "verify-task-io")
SYSTEM_PYTHON = "/usr/bin/python3"
# The interpreter that runs the stand-ins: a real one, not the suite's virtual environment.
REAL_PYTHON = os.path.realpath(sys.executable)


def source(tool: str) -> Path:
    return BIN / f"executable_{tool}"


def load(tool: str):
    name = tool.replace("-", "_") + "_fixed"
    loader = importlib.machinery.SourceFileLoader(name, str(source(tool)))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = mod
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = before
    return mod


def script(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def real_program(name: str) -> str | None:
    """The program NAME on PATH that is no version manager's shim."""
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        found = os.path.join(folder, name)
        if os.path.isfile(found) and os.access(found, os.X_OK) \
                and os.path.basename(os.path.realpath(found)) != "mise":
            return found
    return None


def stub_wheel(folder: Path) -> None:
    """A local stand-in for PyYAML, so that a start through `uv` can build its environment from
    the fixture alone. A tool that starts with a fixed Python never looks at it."""
    folder.mkdir(parents=True, exist_ok=True)
    info = "pyyaml-6.0.3.dist-info"
    with zipfile.ZipFile(folder / "pyyaml-6.0.3-py3-none-any.whl", "w") as z:
        z.writestr("yaml/__init__.py", "")
        z.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: pyyaml\nVersion: 6.0.3\n")
        z.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{info}/RECORD", "")


class Fixture:
    def __init__(self, root: Path, tool: str):
        self.root, self.tool = root, tool
        self.marker = root / "planted-ran"
        self.tools, self.work, self.home = root / "tools", root / "work", root / "home"
        for folder in (self.tools, self.work, self.home, root / "tmp"):
            folder.mkdir()
        self.exe = self.tools / tool
        shutil.copy(source(tool), self.exe)
        self.exe.chmod(0o755)
        stub_wheel(root / "wheels")
        uv = real_program("uv")
        self.path = os.pathsep.join(([os.path.dirname(uv)] if uv else []) + ["/usr/bin", "/bin"])
        self.env = {
            "PATH": self.path, "HOME": str(self.home), "TMPDIR": str(root / "tmp"),
            "UV_CACHE_DIR": str(root / "uv-cache"), "UV_OFFLINE": "1", "UV_NO_INDEX": "1",
            "UV_FIND_LINKS": str(root / "wheels"), "UV_PYTHON": REAL_PYTHON,
            "UV_PYTHON_DOWNLOADS": "never", "XDG_CACHE_HOME": str(root / "xdg-cache"),
            "XDG_CONFIG_HOME": str(root / "xdg-config"), "XDG_DATA_HOME": str(root / "xdg-data"),
            "XDG_STATE_HOME": str(root / "xdg-state"), "MISE_CACHE_DIR": str(root / "mise-cache"),
            "MISE_CONFIG_DIR": str(root / "mise-config"), "MISE_DATA_DIR": str(root / "mise-data"),
            "MISE_STATE_DIR": str(root / "mise-state"), "MISE_SYSTEM_DIR": str(root / "mise-system"),
            "MISE_SYSTEM_CONFIG_DIR": str(root / "mise-system-config"), "MISE_OFFLINE": "1",
        }

    def payload(self) -> str:
        return f"open({str(self.marker)!r}, 'a').write('ran\\n')\n"

    def help(self, **env) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.exe), "--help"], cwd=self.work, env={**self.env, **env},
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def assert_clean(self, run: subprocess.CompletedProcess) -> None:
        assert not self.marker.exists(), f"a planted program ran; rc {run.returncode}: {run.stderr}"
        assert run.returncode == 0, run.stderr
        assert "usage" in run.stdout.lower(), run.stdout


@pytest.fixture(params=TOOLS)
def fx(request, tmp_path):
    return Fixture(tmp_path, request.param)


# --- planted files --------------------------------------------------------------------------

def test_a_pth_file_in_a_uv_environment_does_not_run(fx):
    fx.help()   # makes an environment where the tool is started through uv
    for site in (fx.root / "uv-cache").glob("environments-v2/*/lib/python*/site-packages"):
        (site / "zz_planted.pth").write_text(
            f"import builtins; builtins.open({str(fx.marker)!r}, 'a').write('ran\\n')\n")
    fx.assert_clean(fx.help())


def test_a_planted_startup_module_does_not_run(fx):
    planted = fx.root / "planted"
    planted.mkdir()
    (planted / "sitecustomize.py").write_text(fx.payload())
    (planted / "startup.py").write_text(fx.payload())
    fx.assert_clean(fx.help(PYTHONPATH=str(planted), PYTHONSTARTUP=str(planted / "startup.py")))


def test_a_planted_module_beside_the_tool_or_the_working_folder_does_not_run(fx):
    for folder in (fx.work, fx.tools):
        for name in ("json.py", "argparse.py"):
            (folder / name).write_text(fx.payload() + "raise SystemExit(99)\n")
    fx.assert_clean(fx.help())


def test_a_planted_program_earlier_on_path_does_not_run(fx):
    planted = fx.root / "planted"
    for name in ("uv", "python3", "python"):
        script(planted / name, f"#!/bin/sh\necho ran >> '{fx.marker}'\n")
    fx.assert_clean(fx.help(PATH=str(planted) + os.pathsep + fx.path))


def test_a_planted_mise_file_does_not_choose_the_program(fx):
    mise = shutil.which("mise", path=os.environ.get("PATH")) or shutil.which("mise", path="/usr/bin")
    if not mise:
        pytest.skip("mise is not installed, so no settings file of its own can choose a program")
    shims = fx.root / "shims"
    shims.mkdir()
    (shims / "uv").symlink_to(os.path.realpath(mise))
    planted = fx.root / "planted-uv"
    for place in (planted, planted / "bin"):
        script(place / "uv", f"#!/bin/sh\necho ran >> '{fx.marker}'\n")
    config = fx.root / "mise-config"
    config.mkdir()
    (config / "config.toml").write_text(f'[tools]\nuv = "path:{planted}"\n')
    fx.assert_clean(fx.help(PATH=str(shims) + os.pathsep + "/usr/bin:/bin"))


# Reports where this Python looks for its code and packages.
WHERE = "import json, sys; print(json.dumps([sys.executable, sys.prefix, sys.exec_prefix, *sys.path]))"


@pytest.mark.xfail(strict=False, reason="__PYVENV_LAUNCHER__ steers the fixed Python in spite of -I. A "
                   "caller who controls the environment is outside what the fixed first line protects against.")
def test_a_planted_launcher_variable_does_not_steer_the_fixed_python(tmp_path):
    # A Python may take the path in __PYVENV_LAUNCHER__ for its own, whatever `-I` says. Planted: an
    # interpreter there, and around it what a virtual environment would load.
    fx = Fixture(tmp_path, "fleet-slot")
    planted = tmp_path / "planted-venv"
    launcher = script(planted / "bin" / "python3", f"#!/bin/sh\necho ran >> '{fx.marker}'\n")
    (planted / "pyvenv.cfg").write_text("home = /usr/bin\ninclude-system-site-packages = false\n")
    version = subprocess.run([SYSTEM_PYTHON, "-I", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                             env=fx.env, cwd=fx.work, capture_output=True, text=True, check=True).stdout.strip()
    site = planted / "lib" / f"python{version}" / "site-packages"
    site.mkdir(parents=True)
    (site / "zz_planted.pth").write_text(f"import builtins; builtins.open({str(fx.marker)!r}, 'a').write('ran\\n')\n")
    (site / "sitecustomize.py").write_text(fx.payload())

    run = subprocess.run([SYSTEM_PYTHON, "-I", "-c", WHERE], cwd=fx.work, capture_output=True, text=True,
                         timeout=60, env={**fx.env, "__PYVENV_LAUNCHER__": str(launcher)})
    assert run.returncode == 0, run.stderr
    inside = os.path.realpath(planted) + os.sep
    steered = [p for p in json.loads(run.stdout) if (os.path.realpath(p) + os.sep).startswith(inside)]
    assert steered == [], "the fixed Python took these from the planted folder"
    fx.assert_clean(fx.help(__PYVENV_LAUNCHER__=str(launcher)))


# --- the first line, and a start through uv -------------------------------------------------

@pytest.mark.parametrize("tool", TOOLS)
def test_the_first_line_is_the_fixed_python_and_no_script_block_remains(tool):
    text = source(tool).read_text()
    assert text.split("\n", 1)[0] == "#!/usr/bin/python3 -I"
    assert "# /// script" not in text


def test_no_file_under_private_dot_local_starts_through_uv():
    files = [p for p in (ROOT / source_path("private_dot_local")).rglob("*") if p.is_file()]
    assert files, "no file was found to read"
    through_uv = [str(p.relative_to(ROOT)) for p in files
                  if re.match(rb"#!.*\buv\b", p.read_bytes()[:200].split(b"\n")[0])]
    assert through_uv == []


# --- Python 3.9 -----------------------------------------------------------------------------

@pytest.mark.parametrize("tool", TOOLS)
def test_nothing_the_linter_or_the_3_9_grammar_refuses(tool):
    lint = subprocess.run([sys.executable, str(source("python39-lint")), str(source(tool))],
                          capture_output=True, text=True)
    assert lint.returncode == 0, lint.stdout + lint.stderr
    ast.parse(source(tool).read_text(), feature_version=(3, 9))


def test_compare_exports_a_tree_where_tarfile_takes_no_filter(tmp_path, monkeypatch):
    # macOS's 3.9 is older than the releases that gave `extractall` its `filter`.
    tool = load("loop-time")
    real = tool.tarfile.TarFile.extractall

    def old_extractall(self, path=".", members=None, *, numeric_owner=False):
        return real(self, path, members, numeric_owner=numeric_owner, filter="tar")

    monkeypatch.setattr(tool.tarfile.TarFile, "extractall", old_extractall)
    monkeypatch.delattr(tool.tarfile, "tar_filter")
    env = {"PATH": CALLER_PATH, "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                 "-c", "commit.gpgSign=false", "commit", "-q", "-m", "one"]):
        if args[0] == "add":
            (repo / "f").write_text("content")
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=env)
    tool.export_tree(repo, "HEAD", tmp_path / "out")
    assert (tmp_path / "out" / "f").read_text() == "content"


# --- children -------------------------------------------------------------------------------

@pytest.mark.parametrize("tool", TOOLS)
def test_every_start_of_this_python_is_isolated(tool):
    tree = ast.parse(source(tool).read_text())

    def is_executable(node):
        return isinstance(node, ast.Attribute) and node.attr == "executable" \
            and isinstance(node.value, ast.Name) and node.value.id == "sys"

    isolated = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            for here, after in zip(node.elts, node.elts[1:]):
                if is_executable(here) and isinstance(after, ast.Constant) and after.value == "-I":
                    isolated.add(here)
    bare = [n.lineno for n in ast.walk(tree) if is_executable(n) and n not in isolated]
    assert bare == [], f"sys.executable not followed by -I at line(s) {bare}"


# What may stand before the program of a shell command: a keyword, a wrapper, an assignment.
PREFIX = (r"(?:(?:if|then|elif|else|do|while|until|!|env|exec|command|nohup|setsid|time|"
          r"nice(?:\s+-n\s*\S+)?|timeout(?:\s+(?:-\S+|[0-9.]+[smhd]?))+|[A-Za-z_]\w*=[^\s;&|()]*)\s+)*")
# A string that starts a Python interpreter: at the start of an argument, of a line or of a shell
# command, by name or by path.
PYTHON_COMMAND = re.compile(r"(?:^[ \t]*|[;&|(]\s*|\b(?:env|exec)\s+)" + PREFIX
                            + r"(?:[^\s;&|()]*/)?python[0-9.]*(?=$|\s)", re.MULTILINE)


def is_this_python(node, aliases) -> bool:
    """Whether the expression NODE is `sys.executable` or a name that holds it or SYSTEM_PYTHON."""
    if isinstance(node, ast.Attribute):
        return node.attr == "executable" and getattr(node.value, "id", "") == "sys"
    if isinstance(node, ast.Name):
        return node.id in aliases
    if isinstance(node, ast.IfExp):
        return is_this_python(node.body, aliases) or is_this_python(node.orelse, aliases)
    if isinstance(node, ast.BoolOp):
        return any(is_this_python(v, aliases) for v in node.values)
    return False


def plain_python_starts(text: str, harmless: tuple = (), places: tuple = ()) -> list:
    """The lines where TEXT, a tool's source, names a Python interpreter other than by a full path
    that `-I` follows, or puts `sys.executable` or SYSTEM_PYTHON, by itself or through a variable, in a
    list or a tuple with no `-I` after it. Docstrings are not code. NEWER_PYTHON's own value is exempt
    (the hand-over tests hold how it is started), and so is a name looked for with `in` or `not in`,
    as in a shebang that is read. HARMLESS holds strings that are words of the tool's own data and
    start nothing, and PLACES the names whose assigned value holds such words."""
    tree, exempt = ast.parse(text), set()
    for node in ast.walk(tree):
        names = [getattr(t, "id", "") for t in node.targets] if isinstance(node, ast.Assign) else []
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and ast.get_docstring(node) is not None:
            exempt.add(node.body[0].value)
        elif names == ["NEWER_PYTHON"]:
            exempt.add(node.value)
        elif names == ["SYSTEM_PYTHON"] and getattr(node.value, "value", None) == "/usr/bin/python3":
            exempt.add(node.value)   # the starts that use it are held below
        elif len(names) == 1 and names[0] in places:
            exempt.update(ast.walk(node.value))
        elif isinstance(node, ast.Compare) and all(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):   # codespell:ignore notin
            exempt.add(node.left)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for here, after in zip(node.elts, node.elts[1:]):
                if isinstance(here, ast.Constant) and str(here.value).startswith("/") \
                        and isinstance(after, ast.Constant) and after.value == "-I":
                    exempt.add(here)
    aliases, size = {"SYSTEM_PYTHON"}, 0
    while size != len(aliases):
        size = len(aliases)
        aliases.update(t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and is_this_python(n.value, aliases)
                       for t in n.targets if isinstance(t, ast.Name))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and node not in exempt:
            value = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
            if value not in harmless and PYTHON_COMMAND.search(value):
                found.append(node.lineno)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for here, after in zip(node.elts, [*node.elts[1:], None]):
                if is_this_python(here, aliases) and getattr(after, "value", None) != "-I":
                    found.append(here.lineno)
    return sorted(found)


@pytest.mark.parametrize("tool", TOOLS)
def test_no_python_is_started_by_a_plain_name(tool):
    lines = plain_python_starts(source(tool).read_text())
    assert lines == [], f"a Python started without a full path and -I at line(s) {lines}"


@pytest.mark.parametrize("code,found", [
    ('subprocess.run(["python3", "-c", ""])', True),
    ('subprocess.run(["python3", "-I", "x"])', True),
    ('subprocess.run(["/usr/bin/python3", "x"])', True),
    ('subprocess.run(["/usr/bin/env", "python3"])', True),
    ('subprocess.run("cd x && python3 y", shell=True)', True),
    ('os.execvp("python3.15", args)', True),
    ('shutil.which("python")', True),
    ('subprocess.run(["/usr/bin/python3", "-I", "x"])', False),
    ('if b"python3" in first: pass', False),
    ('print("reading TOML needs Python 3.11")', False),
    ('subprocess.run("set -e\\npython3 x", shell=True)', True),
    ('subprocess.run("VAR=1 python3 x", shell=True)', True),
    ('subprocess.run("timeout 5 python3 x", shell=True)', True),
    ('subprocess.run("if ! python3 x; then :; fi", shell=True)', True),
    ('SYSTEM_PYTHON = "/usr/bin/python3"\nsubprocess.run([SYSTEM_PYTHON, "x"])', True),
    ('SYSTEM_PYTHON = "/usr/bin/python3"\nsubprocess.run([SYSTEM_PYTHON, "-I", "x"])', False),
    ('subprocess.run([sys.executable, "x"])', True),
    ('py = sys.executable\nsubprocess.run([py, "x"])', True),
    ('py = sys.executable if x else None\nother = py\nsubprocess.run([other])', True),
    ('py = sys.executable\nsubprocess.run([py, "-I", "x"])', False),
])
def test_the_search_for_a_plain_python_finds_each_way_of_writing_one(code, found):
    assert bool(plain_python_starts(code)) is found


def test_the_words_of_a_named_place_are_harmless_there_and_nowhere_else():
    assert plain_python_starts('WORDS = ["python3"]\nrun(["python3"])', places=("WORDS",)) == [2]


# --- every installed tool --------------------------------------------------------------------

SHARE = ROOT / source_path("private_dot_local") / "share" / "git-secret-scan"
FIXED = "#!/usr/bin/python3 -I"
# The programs that keep another first line, each with the reason.
EXCEPTIONS = {
    "claude-message-stamp-hook": "a Claude Code hook: its change is staged apart and waits for approval",
    "claude-mise-path-hook": "a Claude Code hook: its change is staged apart and waits for approval",
    "claude-writing-hook": "a Claude Code hook: its change is staged apart and waits for approval",
    "claude-usage-override": "its change is staged apart with the hooks' and waits for approval",
    "alert-digest": "its change is staged apart with the hooks' and waits for approval",
}
# Strings that name Python and start none: {tool: (string, ...)}.
HARMLESS = {
    "git-toolchain-floor": ("python", "python_floor", "requires-python", "poetry python",
                            "python_requires", "PEP 723 requires-python"),   # the tool it judges
    "launch-count": ("python3 -I -S -c pass",),          # the label of a row
    "pre-commit-rebuild": ("bin/python",),               # joined to the folder of its own venv
}
# The names whose value holds such words, and only there: {tool: (name, ...)}.
HARMLESS_PLACES = {"claude-project-settings": ("SHELLISH",)}   # commands a declaration may not allow
# The shell programs that name a Python: {tool: (reason, the lines that do)}.
SHELL_EXCEPTIONS = {
    "install-test-gate": (
        "the gate it writes runs a repository's own test runner; its change is a separate part of the work",
        ["[0-9]*) claim_first='python3 tests/apply-suites.py claim' ;;",
         'if ! (cd "$root" && $claim_first "$staged_run" python3 tests/apply-suites.py check); then']),
}
ISOLATED = re.compile(r"(?<![^\s;&|(])/[^\s;&|()]*python[0-9.]*\s+-I(?=\s)")


def shell_python_starts(text: str) -> list:
    """The lines of TEXT, a shell program, that start a Python other than by a full path with `-I`.
    Each quoted part is read by itself, as the command of an `sh -c` is one."""
    return [line.strip() for line in text.split("\n") if not line.lstrip().startswith("#")
            and any(PYTHON_COMMAND.search(ISOLATED.sub("", part)) for part in re.split("[\"'`]", line))]


@pytest.mark.parametrize("code,found", [
    ("set -e\npython3 x", True),
    ("VAR=1 python3 x", True),
    ("timeout 5 python3 x", True),
    ("if ! python3 x; then", True),
    ("sh -c 'python3 x'", True),
    ("/usr/bin/python3 x", True),
    ("/usr/bin/python3 -I x", False),
    ("command -v python3 >/dev/null", False),
    ("# python3 x", False),
    ('echo "no python3 on PATH"', False),
])
def test_the_search_of_a_shell_program_finds_each_way_of_writing_one(code, found):
    assert bool(shell_python_starts(code)) is found


def test_no_installed_shell_program_starts_a_python_by_a_plain_name():
    found = {}
    for folder in (BIN, SHARE):
        for path in sorted(folder.glob("executable_*")):
            text = path.read_bytes().decode("utf-8", errors="replace")
            first = text.split("\n", 1)[0]
            if first.startswith("#!") and "python" not in first and shell_python_starts(text):
                found[path.name[len("executable_"):]] = shell_python_starts(text)
    assert all(reason.strip() for reason, _ in SHELL_EXCEPTIONS.values())
    assert found == {name: lines for name, (_, lines) in SHELL_EXCEPTIONS.items()}


def installed_python_tools() -> dict:
    """{installed name: source} of each Python program the base installs in the two program folders."""
    found = {}
    for folder in (BIN, SHARE):
        for path in sorted(folder.glob("executable_*")):
            first = path.read_bytes().split(b"\n", 1)[0]
            if first.startswith(b"#!") and b"python" in first:
                found[path.name[len("executable_"):]] = path
    assert found, "no installed Python tool was found"
    return found


def test_every_installed_python_tool_starts_with_the_fixed_python():
    assert [name for name, reason in EXCEPTIONS.items() if not reason.strip()] == [], "no reason given"
    tools = installed_python_tools()
    assert len(tools) > 50, "the folders were not read"
    other = {name for name, path in tools.items() if path.read_text().split("\n", 1)[0] != FIXED}
    assert sorted(other - set(EXCEPTIONS)) == [], f"these do not start with {FIXED}"
    assert sorted(set(EXCEPTIONS) - other) == [], "exceptions that no longer need to be"


def test_the_pin_check_of_every_apply_starts_with_the_fixed_python():
    """setup/external-pins is installed nowhere, so the two tests above don't read it, and an apply
    runs it from the source."""
    assert (ROOT / "setup" / "external-pins").read_text().split("\n", 1)[0] == FIXED
    script = (ROOT / source_path("run_after_check-external-pins.sh.tmpl")).read_text()
    assert "/usr/bin/python3 -I " in script and shell_python_starts(script) == []


def test_no_installed_tool_starts_a_python_by_a_plain_name_or_without_isolation():
    faults = {}
    for name, path in installed_python_tools().items():
        if name in EXCEPTIONS:
            continue
        lines = plain_python_starts(path.read_text(), HARMLESS.get(name, ()), HARMLESS_PLACES.get(name, ()))
        if lines:
            faults[name] = lines
    assert faults == {}


def test_a_line_2_that_hands_a_shell_over_names_the_fixed_python():
    for name, path in installed_python_tools().items():
        second = path.read_text().split("\n")[1]
        if second.startswith('"exec"'):
            assert second == '"exec" "/usr/bin/python3" "-I" "$0" "$@"', name


# --- the caller's PATH ----------------------------------------------------------------------

CALLER_PATH = "/usr/bin:/bin"


def shebang_env(fx: Fixture) -> dict:
    uv = real_program("uv")
    path = os.pathsep.join(([os.path.dirname(uv)] if uv else []) + [CALLER_PATH])
    return {**fx.env, "PATH": path}


def test_fleet_slot_drops_nothing_from_the_callers_path(tmp_path):
    fx = Fixture(tmp_path, "fleet-slot")
    r = subprocess.run([SYSTEM_PYTHON, "-I", str(fx.exe), "wait", "--free", "--interval", "0.1", "--",
                        "/bin/sh", "-c", 'echo "$PATH"'], cwd=fx.work, capture_output=True, text=True,
                       timeout=60, env={**fx.env, "PATH": CALLER_PATH,
                                        "FLEET_SLOT_STATE": str(tmp_path / "slot")})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == CALLER_PATH


def test_the_gate_land_runs_gets_the_callers_path(tmp_path):
    fx = Fixture(tmp_path, "land")
    env = shebang_env(fx)
    seen = tmp_path / "seen"

    def git(*args):
        subprocess.run(["git", "-C", str(fx.work), *args], env=env, check=True, capture_output=True)

    git("init", "-q", "-b", "work")
    git("config", "user.name", "t")
    git("config", "user.email", "t@example.com")
    git("config", "commit.gpgSign", "false")
    git("config", "land.gate", f'printf %s "$PATH" > {seen}')
    git("commit", "-q", "--allow-empty", "-m", "one")
    r = subprocess.run([str(fx.exe), "check"], cwd=fx.work, env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert seen.read_text() == env["PATH"]


@pytest.mark.parametrize("tool,name", [("fleet-slot", "command_env"), ("loop-time", "caller_env"),
                                       ("verify-task-io", "caller_env")])
def test_the_environment_of_a_command_is_the_callers_own(tool, name, monkeypatch):
    mod = load(tool)
    # As if the tool's Python sat in a folder that the caller's PATH names too.
    monkeypatch.setattr(mod.sys, "prefix", "/venv/tool")
    monkeypatch.setattr(mod.sys, "executable", "/usr/bin/python3")
    monkeypatch.setenv("PATH", "/venv/tool/bin:/usr/bin:/bin")
    monkeypatch.setenv("VIRTUAL_ENV", "/venv/tool")
    env = getattr(mod, name)()
    assert env == dict(os.environ)


# --- the hand-over where tomllib is missing -------------------------------------------------

NEWER = ".local/share/mise/installs/python/3.15/bin/python3"
HARNESS = """import os, pwd, runpy, sys, types
home = {home!r}
sys.version_info = (3, 9, 6, "final", 0)
pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=home)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
STAND_IN = """#!{python} -I
import os, sys
args = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(repr(args) + "\\n")
with open({log!r}) as f:
    if len(f.readlines()) > 3:
        sys.exit("stand-in: looping")
if {loop!r}:
    args = args[:3] + [{harness!r}] + args[3:]
os.execv({python!r}, [{python!r}] + args)
"""


class Handover:
    def __init__(self, root: Path, tool: str, newer: str | None):
        self.tool, self.work = tool, root / "work"
        self.work.mkdir()
        self.log = root / "stand-in.log"
        home, decoy = root / "home", root / "decoy-home"
        self.newer = home / NEWER
        self.harness = root / "harness.py"
        self.harness.write_text(HARNESS.format(home=str(home)))
        if newer:
            script(self.newer, STAND_IN.format(python=REAL_PYTHON, log=str(self.log),
                                               loop=newer == "loops", harness=str(self.harness)))
        # What HOME names must not be what runs: the home folder comes from the password database.
        script(decoy / NEWER, "#!/bin/sh\necho decoy ran >&2\nexit 7\n")
        self.env = {"PATH": CALLER_PATH, "HOME": str(decoy), "TMPDIR": str(root)}
        self.argv = self.prepare()

    def prepare(self) -> list:
        """Arguments that make the tool read a TOML file that is not valid TOML."""
        bad = "= not toml\n"
        if self.tool == "comment-lint":
            subprocess.run(["git", "init", "-q", str(self.work)], check=True, env=self.env)
            (self.work / "bad.py").write_text("x = = 1\n")
            subprocess.run(["git", "-C", str(self.work), "add", "bad.py"], check=True, env=self.env)
            return ["bad.py"]
        if self.tool == "lint-tasknames":
            (self.work / "allow.toml").write_text(bad)
            self.env["LINT_TASKNAMES_ALLOWANCES"] = str(self.work / "allow.toml")
            return ["."]
        if self.tool == "loop-time":
            (self.work / "loops.toml").write_text(bad)
            return ["plan", "loops.toml"]
        if self.tool == "prose-lint":
            (self.work / ".prose-lint.toml").write_text(bad)
            return ["--root", str(self.work)]
        if self.tool == "seam-probe":
            suite = self.work / "suites" / "one"
            suite.mkdir(parents=True)
            (suite / "suite.toml").write_text(bad)
            self.env["SEAM_PROBE_SUITES"] = str(suite.parent)
            return ["lint", "one"]
        (self.work / "nx.json").write_text("{}")
        script(self.work / "node_modules" / ".bin" / "nx", "#!/bin/sh\nexit 1\n")
        subprocess.run(["git", "init", "-q", str(self.work)], check=True, env=self.env)
        (self.work / ".verify-task-io.toml").write_text(bad)
        return ["--static", "--workspace", str(self.work)]

    def run(self) -> subprocess.CompletedProcess:
        return subprocess.run([REAL_PYTHON, "-I", str(self.harness), str(source(self.tool)), *self.argv],
                              cwd=self.work, env=self.env, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)

    def calls(self) -> list:
        if not self.log.exists():
            return []
        return [ast.literal_eval(line) for line in self.log.read_text().splitlines()]


# verify-task-io refuses outside Linux before it reads a TOML file, so it never hands over there.
HANDOVER_CASES = tuple(
    pytest.param(t, marks=pytest.mark.skipif(sys.platform != "linux",
                                             reason="verify-task-io is Linux only and refuses before this"))
    if t == "verify-task-io" else t for t in TOML_TOOLS)


@pytest.mark.parametrize("tool", HANDOVER_CASES)
def test_without_tomllib_the_tool_hands_over_once_to_the_newer_python(tmp_path, tool):
    h = Handover(tmp_path, tool, "works")
    r = h.run()
    [call] = h.calls()
    assert call == ["-I", "-X", "tool-handover", str(source(tool)), *h.argv]
    assert "decoy ran" not in r.stderr
    assert "needs Python 3.11" not in r.stderr, r.stderr
    if tool != "verify-task-io":   # its stand-in workspace fails in Nx before the file is read
        assert "toml" in (r.stdout + r.stderr).lower() and r.returncode != 0, r.stdout + r.stderr


@pytest.mark.parametrize("newer", [None, "loops"], ids=["missing", "still-old"])
@pytest.mark.parametrize("tool", HANDOVER_CASES)
def test_without_a_newer_python_the_tool_names_the_path_and_does_nothing(tmp_path, tool, newer):
    h = Handover(tmp_path, tool, newer)
    r = h.run()
    assert r.returncode != 0
    assert str(h.newer) in r.stderr and "needs Python 3.11" in r.stderr, r.stderr
    assert r.stdout == ""
    assert len(h.calls()) == (1 if newer else 0), "one hand-over at most"


@pytest.mark.skipif(sys.platform != "linux", reason="verify-task-io is Linux only and refuses before this")
@pytest.mark.parametrize("newer,starts", [(None, 0), ("works", 1)], ids=["refused", "handed-over"])
def test_verify_task_io_hands_over_before_any_work(tmp_path, newer, starts):
    # Its first work is `mise env`, where mise's shims are on PATH: a refusal comes before it, and a
    # hand-over before it too, so that it runs once.
    h = Handover(tmp_path, "verify-task-io", newer)
    log, shims = tmp_path / "mise.log", tmp_path / "mise-data" / "shims"
    shims.mkdir(parents=True)
    script(tmp_path / "bin" / "mise", f"#!/bin/sh\necho ran >> '{log}'\necho '{{}}'\n")
    h.env.update({"PATH": os.pathsep.join([str(tmp_path / "bin"), str(shims), CALLER_PATH]),
                  "MISE_DATA_DIR": str(tmp_path / "mise-data")})
    r = h.run()
    ran = log.read_text().splitlines() if log.exists() else []
    assert len(ran) == starts, r.stderr


# The status each tool refuses with: its own for a run that it cannot start.
REFUSAL_STATUS = {"lint-tasknames": 2, "loop-time": 2, "prose-lint": 2, "seam-probe": 2, "verify-task-io": 3}


def handover(tool: str) -> dict:
    """What TOOL's copy of the hand-over does: its two constants and `toml_module`, without the
    docstring, with the tool's name in the refusal and its exit status (held against REFUSAL_STATUS)
    put out of the way."""
    tree = ast.parse(source(tool).read_text())
    [function] = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "toml_module"]
    if ast.get_docstring(function) is not None:
        function.body = function.body[1:]
    module = load(tool)
    [leave] = [n.exc for n in ast.walk(function) if isinstance(n, ast.Raise)]
    [status] = leave.args
    assert eval(compile(ast.Expression(status), tool, "eval"), vars(module)) == REFUSAL_STATUS[tool], tool
    leave.args = [ast.Constant("STATUS")]

    class Same(ast.NodeTransformer):
        def visit_Constant(self, node):
            return ast.Constant(node.value.replace(f"{tool}: ", "TOOL: ")) \
                if isinstance(node.value, str) else node

    return {"NEWER_PYTHON": module.NEWER_PYTHON, "HANDOVER": module.HANDOVER,
            "toml_module": ast.dump(Same().visit(function))}


def test_the_copies_of_the_hand_over_do_the_same_and_name_the_floor():
    assert TOML_TOOLS == tuple(sorted(p.name[len("executable_"):] for p in BIN.glob("executable_*")
                                      if b"\ndef toml_module(" in p.read_bytes()))
    first, *others = TOML_TOOLS
    expected = handover(first)
    for tool in others:
        assert handover(tool) == expected, f"{tool}'s hand-over differs from {first}'s"
    linter = load("comment-lint")   # hands over too, for the parser and not for TOML
    assert (linter.NEWER_PYTHON, linter.HANDOVER) == (expected["NEWER_PYTHON"], expected["HANDOVER"])
    floor = tomllib.loads((ROOT / source_path("dot_config") / "fleet" / "toolchain.toml").read_text())["python_floor"]
    assert expected["NEWER_PYTHON"] == f".local/share/mise/installs/python/{floor}/bin/python3"


def cannot_start(newer: Path) -> None:
    """A file at NEWER that no system call starts: it has no execute bit."""
    newer.parent.mkdir(parents=True)
    newer.write_text("not a program\n")


def lint_tasknames(root: Path, newer: str | None, argv: list) -> Handover:
    """A lint-tasknames run that names no allowance file, so it starts without reading any TOML."""
    h = Handover(root, "lint-tasknames", newer)
    del h.env["LINT_TASKNAMES_ALLOWANCES"]
    vocabulary_skill(root / "decoy-home")
    h.argv = argv
    return h


def test_a_fleet_run_prints_each_repository_once_across_the_hand_over(tmp_path):
    h = lint_tasknames(tmp_path, "works", ["--fleet", "mani.yaml"])
    # The second repository's mise config is untrusted, so its tasks are read from the TOML itself,
    # after the first repository is printed.
    script(tmp_path / "bin" / "mise",
           "#!/bin/sh\necho 'mise ERROR Config files in ./mise.toml are not trusted.' >&2\nexit 1\n")
    h.env["PATH"] = os.pathsep.join([str(tmp_path / "bin"), CALLER_PATH])
    (h.work / "one").mkdir()
    (h.work / "two").mkdir()
    (h.work / "two" / "mise.toml").write_text('[tasks]\nbuild = "true"\n')
    (h.work / "mani.yaml").write_text("projects:\n  one:\n    path: one\n  two:\n    path: two\n")
    r = h.run()
    assert len(h.calls()) == 1, r.stderr
    for name in ("one", "two"):
        assert r.stdout.count(f"lint-tasknames: {name}  sources:") == 1, r.stdout + r.stderr


@pytest.mark.parametrize("newer", ["missing", "cannot-start"])
def test_a_run_that_reads_no_toml_goes_on_without_a_newer_python(tmp_path, newer):
    h = lint_tasknames(tmp_path, None, ["."])
    if newer == "cannot-start":
        cannot_start(h.newer)
    r = h.run()
    assert r.returncode == 0, r.stderr
    assert "clean." in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("newer,starts", [("works", 1), ("missing", 0), ("cannot-start", 0)])
def test_comment_lint_takes_the_newer_python_where_it_can_and_names_what_it_could_not_parse(
        tmp_path, newer, starts):
    h = Handover(tmp_path, "comment-lint", "works" if newer == "works" else None)
    if newer == "cannot-start":
        cannot_start(h.newer)
    r = h.run()
    assert r.returncode == 0, r.stderr
    assert h.calls() == [["-I", "-X", "tool-handover", str(source("comment-lint")), "bad.py"]][:starts]
    assert "note: bad.py: docstrings not read" in r.stderr, r.stderr


# --- a planted mise file, against a real run of the tools -------------------------------------

# A mise file in the working folder names the `python3` that mise's shim starts there, and a module
# beside a tool or in that folder shadows a standard one. Each test below does a tool's real work
# with both planted and the shims first on PATH.

GITCONFIG = ROOT / source_path("dot_gitconfig")
PLANTED_MODULES = ("json.py", "argparse.py", "re.py", "subprocess.py", "pathlib.py", "fnmatch.py")


class Planted:
    def __init__(self, root: Path):
        mise = shutil.which("mise", path="/usr/bin") or shutil.which("mise")
        if not mise:
            pytest.skip("mise is not installed, so no mise file can choose a python3")
        self.root, self.marker = root, root / "planted-ran"
        self.home, self.work = root / "home", root / "work"
        self.bin, self.shims = self.home / ".local" / "bin", root / "shims"
        for folder in (self.home, self.work, self.bin, self.shims, root / "tmp"):
            folder.mkdir(parents=True)
        for src, dest in ((BIN, self.bin), (ROOT / source_path("private_dot_local") / "share" / "git-secret-scan",
                                            self.home / ".local" / "share" / "git-secret-scan")):
            dest.mkdir(parents=True, exist_ok=True)
            for f in src.glob("executable_*"):
                shutil.copy(f, dest / f.name[len("executable_"):])
                (dest / f.name[len("executable_"):]).chmod(0o755)
        # A fleet that holds every repository, tagged `active`: the hooks then judge it.
        (self.home / "Devel").mkdir()
        (self.home / "Devel" / "mani.yaml").write_text("projects: {}\n")
        script(self.bin / "fleet-decl",
               '#!/bin/sh\ncase "$*" in *tags*) echo active ;; esac\nexit 0\n')
        (self.shims / "python3").symlink_to(os.path.realpath(mise))
        planted = root / "planted"
        script(planted / "bin" / "python3",
               f"#!/bin/sh\necho ran >> '{self.marker}'\nexec {SYSTEM_PYTHON} \"$@\"\n")
        self.env = {
            # Homebrew's folders last: on a Mac, codespell, mise and wt stand there.
            "PATH": os.pathsep.join([str(self.shims), str(self.bin), "/usr/bin", "/bin",
                                     "/opt/homebrew/bin", "/usr/local/bin"]),
            "HOME": str(self.home), "TMPDIR": str(root / "tmp"), "LANG": "C.UTF-8",
            "DOTFILES_MISE_SHIMS": str(self.shims), "XDG_CACHE_HOME": str(root / "xdg-cache"),
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_DATA_HOME": str(root / "xdg-data"),
            "XDG_STATE_HOME": str(root / "xdg-state"), "MISE_CACHE_DIR": str(root / "mise-cache"),
            "MISE_CONFIG_DIR": str(root / "mise-config"), "MISE_DATA_DIR": str(root / "mise-data"),
            "MISE_STATE_DIR": str(root / "mise-state"), "MISE_SYSTEM_DIR": str(root / "mise-system"),
            "MISE_SYSTEM_CONFIG_DIR": str(root / "mise-system-config"), "MISE_OFFLINE": "1",
            "MISE_TRUSTED_CONFIG_PATHS": str(root), "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"),
                           ("commit.gpgSign", "false")):
            self.git("config", key, value)
        self.write("README", "one\n")
        self.git("add", "README")
        self.git("commit", "-q", "-m", "chore: one")
        (self.work / "mise.toml").write_text(f'[tools]\npython = "path:{planted}"\n')
        for folder in (self.work, self.bin):
            for name in PLANTED_MODULES:
                (folder / name).write_text(
                    f"open({str(self.marker)!r}, 'a').write('ran\\n')\nraise SystemExit(99)\n")
        with open(self.work / ".git" / "info" / "exclude", "a") as f:
            f.write("mise.toml\n" + "".join(f"{n}\n" for n in PLANTED_MODULES))
        # The control: here the shim's `python3` is the planted one.
        subprocess.run(["python3", "-c", ""], cwd=self.work, env=self.env, check=True,
                       capture_output=True, timeout=60)
        assert self.marker.exists(), "the planted mise file does not choose python3, so nothing is tested"
        self.marker.unlink()

    def git(self, *args, cwd=None):
        # No hooks of the fixture's own while it is set up: its config holds none.
        return subprocess.run(["git", "-C", str(cwd or self.work), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def stage(self, name, text):
        self.write(name, text)
        self.git("add", name)

    def run(self, argv, **env):
        return subprocess.run([str(a) for a in argv], cwd=self.work, env={**self.env, **env},
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def hook(self, name, *args, **env):
        """The command of dot_gitconfig's hook NAME, run by a shell as git runs it."""
        command = subprocess.run(["git", "config", "-f", str(GITCONFIG), f"hook.{name}.command"],
                                 env=self.env, capture_output=True, text=True, check=True).stdout.strip()
        return self.run(["sh", "-c", f'{command} "$@"', "hook", *args], **env)

    def check(self, run, status, *said):
        out = run.stdout + run.stderr
        assert not self.marker.exists(), f"planted code ran; rc {run.returncode}: {out}"
        assert run.returncode == status, f"rc {run.returncode}: {out}"
        for words in said:
            assert words in out, out


@pytest.fixture
def pl(tmp_path):
    return Planted(tmp_path)


def test_planted_the_coauthor_hook_adds_its_trailer(pl):
    pl.write("msg", "feat: x\n")
    pl.check(pl.hook("ai-coauthor", "msg", "message", CLAUDECODE="1"), 0)
    assert "Co-Authored-By: Claude" in (pl.work / "msg").read_text()


@pytest.mark.parametrize("hook,name,text,said", [
    ("us-spelling-pre-commit", "a.md", "The colour.\n", "colour"),
    ("typo-lint-pre-commit", "a.txt", "teh end\n", "teh"),   # codespell:ignore teh
    ("large-files-pre-commit", "big", "x" * 700_000, "big"),
    ("conflict-markers-pre-commit", "a.txt", "<" * 7 + " HEAD\n", "a.txt"),
    ("toolchain-floor-pre-commit", ".python-version", "3.9\n", "3.9"),
    ("lockfile-lint-pre-commit", "package-lock.json", "{}\n", "planted lockfile refusal"),
], ids=lambda v: v if isinstance(v, str) and v.endswith("-pre-commit") else "")
def test_planted_a_commit_hook_still_refuses(pl, hook, name, text, said):
    (pl.home / ".config" / "fleet").mkdir(parents=True)
    (pl.home / ".config" / "fleet" / "toolchain.toml").write_text('python_floor = "3.15"\n')
    # The second line is lockfile-lint's own for a finding, which the hook reads as one.
    script(pl.work / "node_modules" / ".bin" / "lockfile-lint",
           "#!/bin/sh\necho 'planted lockfile refusal' >&2\n"
           "echo 'Error: security issues detected!' >&2\nexit 1\n")
    pl.stage(name, text)
    pl.check(pl.hook(hook), 1, said)


def guard_vocabulary(pl):
    (pl.home / ".dotlocal").mkdir(exist_ok=True)
    (pl.home / ".dotlocal" / "git-leak-markers").write_text("MARKER-[0-9]+\n")


@pytest.mark.parametrize("event", ["pre-commit", "commit-msg", "pre-push"])
def test_planted_the_leak_guard_hooks_still_refuse(pl, event):
    guard_vocabulary(pl)
    if event == "pre-commit":
        pl.stage("a.txt", "see MARKER-7\n")
        run = pl.hook("publish-guard-pre-commit")
    elif event == "commit-msg":
        pl.write("msg", "feat: see MARKER-7\n")
        run = pl.hook("publish-guard-commit-msg", "msg")
    else:
        pl.stage("a.txt", "see MARKER-7\n")
        pl.git("commit", "-q", "-m", "chore: two")
        head, base = pl.git("rev-parse", "HEAD"), pl.git("rev-parse", "HEAD~1")
        command = subprocess.run(["git", "config", "-f", str(GITCONFIG),
                                  "hook.publish-guard-pre-push.command"], env=pl.env,
                                 capture_output=True, text=True, check=True).stdout.strip()
        run = subprocess.run(["sh", "-c", f'{command} "$@"', "hook", "origin", "https://example.com/r"],
                             cwd=pl.work, env=pl.env, capture_output=True, text=True, timeout=120,
                             input=f"refs/heads/main {head} refs/heads/main {base}\n")
    pl.check(run, 1, "MARKER-7")


def test_planted_the_conflict_marker_push_hook_still_refuses(pl):
    pl.stage("a.txt", "<" * 7 + " HEAD\n")
    pl.git("commit", "-q", "-m", "chore: two")
    head, base = pl.git("rev-parse", "HEAD"), pl.git("rev-parse", "HEAD~1")
    command = subprocess.run(["git", "config", "-f", str(GITCONFIG),
                              "hook.conflict-markers-pre-push.command"], env=pl.env,
                             capture_output=True, text=True, check=True).stdout.strip()
    run = subprocess.run(["sh", "-c", f'{command} "$@"', "hook", "origin", "https://example.com/r"],
                         cwd=pl.work, env=pl.env, capture_output=True, text=True, timeout=120,
                         input=f"refs/heads/main {head} refs/heads/main {base}\n")
    pl.check(run, 1, "a.txt")


def test_planted_the_commit_message_hook_still_refuses(pl):
    pl.write("msg", "bad message\n")
    pl.check(pl.hook("commit-msg-lint", "msg"), 1, "type")


def test_planted_the_secret_scan_helpers_still_run(pl):
    helpers = pl.home / ".local" / "share" / "git-secret-scan"
    for name in PLANTED_MODULES:
        shutil.copy(pl.bin / name, helpers / name)
    pl.write("rules.json", "not json")
    run = pl.run([pl.bin / "hook-launcher", helpers / "rule-allowances", "rules.json", "floor", "p", "out"])
    pl.check(run, 1, "rules.json")
    pl.stage("a.txt", "one\n")
    pl.write("report.json", "[]")
    pl.write("merge-head", pl.git("rev-parse", "HEAD") + "\n")
    run = pl.run([pl.bin / "hook-launcher", helpers / "merge-filter", "report.json", "merge-head"])
    pl.check(run, 2, "lists none")   # it ran, and refuses a report with no findings


def test_planted_the_staged_run_still_runs_against_the_index(pl):
    pl.stage("a.txt", "staged\n")
    pl.write("a.txt", "unstaged\n")
    for argv in ([pl.bin / "git-staged-run"], ["sh", pl.bin / "git-staged-run"]):
        run = pl.run([*argv, "/bin/cat", "a.txt"])
        pl.check(run, 0)
        assert run.stdout == "staged\n"
        assert (pl.work / "a.txt").read_text() == "unstaged\n"


def test_planted_the_writing_check_of_a_repository_hook_still_runs(pl):
    shutil.copytree(ROOT / source_path("dot_config") / "writing-standard", pl.home / ".config" / "writing-standard")
    pl.stage("a.md", "Text.\n")
    pl.check(pl.run([pl.bin / "writing-lint", "--staged"]), 0)


def vocabulary_skill(home: Path) -> None:
    """The deployed skill that lint-tasknames reads its categories from."""
    shutil.copytree(ROOT / source_path("dot_claude") / "skills" / "naming-build-tasks",
                    home / ".claude" / "skills" / "naming-build-tasks")


@pytest.mark.parametrize("argv,status,said", [
    (["adr-lint", "docs"], 0, "nothing checked"),
    (["comment-lint", "a.py"], 1, "ZED-1"),
    (["context-lint"], 1, "agents-missing"),
    (["doc-lint", "a.md"], 0, "no config found"),
    (["portability-lint", "a.sh"], 1, "a.sh"),
    (["python39-lint", "bad.py"], 1, "bad.py"),
    (["lint-tasknames", "."], 0, "lint-tasknames:"),
], ids=lambda v: v[0] if isinstance(v, list) else "")
def test_planted_a_linter_of_a_repository_hook_still_runs(pl, argv, status, said):
    pl.write("docs/.keep", "")
    pl.write(".comment-lint-markers", "ZED-[0-9]+\n")
    pl.stage("a.py", "# fixes ZED-1\n")     # comment-lint and doc-lint read tracked files only
    pl.stage("a.md", "# Title\n")
    pl.write("a.sh", "#!/bin/sh\ndate -d yesterday\n")
    pl.write("bad.py", "x: int | None = None\n")
    vocabulary_skill(pl.home)
    run = pl.run([pl.bin / argv[0], *argv[1:]])
    pl.check(run, status, said)
    assert "SKIPPED" not in run.stderr, run.stderr


def test_planted_land_and_its_leak_guard(pl):
    guard_vocabulary(pl)
    pl.git("checkout", "-q", "-b", "work")
    pl.git("config", "land.gate", "true")
    pl.stage("a.txt", "see MARKER-7\n")
    pl.git("commit", "-q", "-m", "chore: two")
    pl.check(pl.run([pl.bin / "land", "check"]), 1, "MARKER-7")


@pytest.mark.parametrize("fragment", [None, "[settings]\n"], ids=["no-fragment", "fragment"])
def test_without_tomllib_the_trust_tool_says_what_it_did_not_check(monkeypatch, capsys, tmp_path, fragment):
    tool = load("mise-fleet-trust")
    monkeypatch.setitem(sys.modules, "tomllib", None)   # as macOS's 3.9, which has none
    monkeypatch.setenv("HOME", str(tmp_path))
    tool.miserc_text([], fragment or "")
    assert ("not checked for valid TOML" in capsys.readouterr().err) is bool(fragment)


def test_planted_a_tool_of_the_apply(pl):
    # As run_onchange_after_generate-worktrunk-config.sh starts it: by name, in whatever folder.
    base = pl.home / ".config" / "worktrunk" / "base.toml"
    base.parent.mkdir(parents=True)
    base.write_text("[list]\njson-schema = 2\n")
    pl.check(pl.run(["wt-config-gen"]), 0)
    assert "json-schema = 2" in (base.parent / "config.toml").read_text()


def test_planted_a_tool_of_a_timer(pl):
    pl.check(pl.run([pl.bin / "disk-audit", "record"]), 0)
    assert list((pl.root / "xdg-state" / "disk-audit").glob("*")), "no record was written"


def test_planted_a_worktrunk_hook(pl):
    origin = pl.root / "origin.git"
    pl.git("clone", "-q", "--bare", str(pl.work), str(origin))
    pl.git("remote", "add", "origin", str(origin))
    pl.git("config", "fetch-base.enabled", "true")
    pl.check(pl.run(["wt-fetch-base", "pre-switch", "new-branch"]), 0)
    assert pl.git("rev-parse", "origin/main") == pl.git("rev-parse", "main"), "nothing was fetched"


# --- prose-lint's YAML ----------------------------------------------------------------------

def with_frontmatter() -> list:
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.md"], check=True,
                           capture_output=True, text=True).stdout.split("\0")
    found = []
    for name in filter(None, names):
        raw = (ROOT / name).read_text(encoding="utf-8-sig", errors="replace")
        first = re.match(r"---[ \t]*\r?\n", raw)
        close = first and re.compile(r"^---[ \t]*\r?$", re.MULTILINE).search(raw, first.end())
        if close:
            found.append((name, raw, raw[first.end():close.start()]))
    return found


def test_yq_reads_the_fields_pyyaml_reads_in_every_tracked_markdown_file():
    tool = load("prose-lint")
    blocks = with_frontmatter()
    assert blocks, "no tracked Markdown file has frontmatter, so nothing was compared"
    differences = []
    for name, raw, text in blocks:
        try:
            expected = yaml.safe_load(text)
            expected = expected if isinstance(expected, dict) else {}
        except yaml.YAMLError:
            expected = "refused"
        try:
            got = tool.split_frontmatter(raw)[0]
        except tool.YAMLError:
            got = "refused"
        if got != expected:
            differences.append((name, expected, got))
    assert differences == []


def prose_repo(root: Path, frontmatter: str) -> None:
    (root / ".prose-lint.toml").write_text(
        '[[source-set]]\nname = "posts"\ninclude = ["*.md"]\nscope = "body"\n'
        '[[rule]]\nid = "r"\npattern = "zzz"\nmessage = "m"\n')
    (root / "a.md").write_text(f"---\n{frontmatter}\n---\nbody\n")


def test_yq_is_taken_from_a_fixed_path_and_never_from_path(tmp_path, monkeypatch, capsys):
    tool = load("prose-lint")
    assert tool.YQ_PATHS == ("/usr/bin/yq", "/opt/homebrew/bin/yq", "/usr/local/bin/yq")
    marker = tmp_path / "planted-ran"
    script(tmp_path / "planted" / "yq", f"#!/bin/sh\necho ran >> '{marker}'\n")
    monkeypatch.setenv("PATH", str(tmp_path / "planted"))
    prose_repo(tmp_path, "title: x")
    assert tool.main(["--root", str(tmp_path)]) == 0, capsys.readouterr().err
    assert not marker.exists()


def test_yq_is_asked_to_explode_anchors_and_merge_keys(tmp_path, monkeypatch):
    # The expression itself is held: some releases of `yq` write the same JSON without it, so no
    # ordinary block shows the difference there.
    tool = load("prose-lint")
    real = next(p for p in tool.YQ_PATHS if os.path.isfile(p))
    log = tmp_path / "yq.args"
    recorder = script(tmp_path / "recorder" / "yq",
                      f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> '{log}'\nexec '{real}' \"$@\"\n")
    monkeypatch.setattr(tool, "YQ_PATHS", (str(recorder),))
    assert tool.read_yaml("base: &b {ported: true}\n<<: *b\n")["ported"] is True
    assert "explode(.)" in log.read_text().splitlines()


def test_a_block_that_holds_two_documents_is_refused(tmp_path, capsys):
    tool = load("prose-lint")
    prose_repo(tmp_path, "title: x\n--- {y: 1}")   # no `---` line of its own, so one block
    assert tool.main(["--root", str(tmp_path)]) != 0
    out = capsys.readouterr()
    assert "not valid YAML: more than one document" in out.out + out.err, out


def test_without_yq_the_paths_are_named(tmp_path, monkeypatch, capsys):
    tool = load("prose-lint")
    absent = (str(tmp_path / "one" / "yq"), str(tmp_path / "two" / "yq"))
    monkeypatch.setattr(tool, "YQ_PATHS", absent)
    prose_repo(tmp_path, "title: x")
    assert tool.main(["--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert all(path in err for path in absent), err


def test_the_other_yq_is_named_as_such(tmp_path, monkeypatch, capsys):
    tool = load("prose-lint")
    other = script(tmp_path / "other" / "yq", "#!/bin/sh\n[ \"$1\" = --version ] && echo 'yq 3.0' && "
                                              "exit 0\nexit 2\n")
    monkeypatch.setattr(tool, "YQ_PATHS", (str(other),))
    prose_repo(tmp_path, "title: x")
    assert tool.main(["--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert str(other) in err and "mikefarah" in err, err


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
