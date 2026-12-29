#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = [
#   "pytest==8.4.2", "pre-commit==4.7.0", "cfgv==3.5.0", "distlib==0.4.5", "filelock==4.7.0", "identify==2.6.20",
#   "nodeenv==1.12.0", "packaging==26.4", "platformdirs==4.16.0", "python-discovery==1.9.15", "pyyaml==6.0.5",
#   "virtualenv==21.19.0",
# ]
# ///
"""pre-commit-rebuild: moves the hook folder away and installs the hooks again from empty caches.

Every run has a scratch HOME and no network. The hook repositories are local Git repositories in
Python, Go and Node, and uv takes `pre-commit` from wheels packed out of this suite's own
environment. Go and Node hooks are left out where the machine has no `go` or no `npm`.

THE PLANTED CACHES. `poisoned` lets a run fill the default caches, then alters the programs in them.
A copy of the tool without its cache settings runs those (the control), and the real tool must not.
Where `strace` exists, a trace also shows that the real tool opens nothing in any cache folder.
"""
import base64
import csv
import fcntl
import fnmatch
import hashlib
import importlib.metadata
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

TOOL = Path(__file__).resolve().parent.parent / source_path("private_dot_local/bin/executable_pre-commit-rebuild")
DENY = "Edit(~/.cache/pre-commit/**)"
PYTHON = "python%d.%d" % sys.version_info[:2]


def real_bin(name: str) -> str:
    """The folder of the program itself. A mise shim fails under a scratch HOME, so ask it first."""
    found = shutil.which(name)
    if found and "/shims/" in found:
        asked = subprocess.run(["mise", "which", name], capture_output=True, text=True, cwd=TOOL.parent)
        found = asked.stdout.strip() if asked.returncode == 0 else None
    return os.path.dirname(found) if found else ""


GO, NPM = real_bin("go"), real_bin("npm")
BIN = [os.path.dirname(os.path.realpath(sys.executable)), NPM, GO, os.path.dirname(shutil.which("uv") or ""),
       "/usr/bin", "/bin"]
PATH = os.pathsep.join(dict.fromkeys(p for p in BIN if p))


def git(where: Path, *args: str) -> str:
    env = {"PATH": PATH, "HOME": str(where), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    who = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    return subprocess.run(["git", *who, *args], cwd=where, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


# A build backend with no requirements, for the hook and for the package the hook needs from the index.
BACKEND = """import zipfile
def build_wheel(where, settings=None, metadata=None):
    name, needs, module, script = %r
    info = name + "-1.dist-info/"
    files = {name + ".py": module,
             info + "METADATA": "Metadata-Version: 2.1\\nName: " + name + "\\nVersion: 1\\n" + needs,
             info + "WHEEL": "Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n",
             info + "entry_points.txt": script}
    files[info + "RECORD"] = "".join(f + ",,\\n" for f in files)
    with zipfile.ZipFile(where + "/" + name + "-1-py3-none-any.whl", "w") as out:
        for f, text in files.items():
            out.writestr(f, text)
    return name + "-1-py3-none-any.whl"
"""
PYPROJECT = '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
PYHOOK = BACKEND % (("pyhook", "Requires-Dist: pydep\n",
                     "import pydep\n\ndef main():\n    print(pydep.SAID)\n",
                     "[console_scripts]\npyhook = pyhook:main\n"),)
PYDEP = BACKEND % (("pydep", "", "SAID = 'clean-py'\n", ""),)
HOOKS = {
    "python": {"pyproject.toml": PYPROJECT, "backend.py": PYHOOK},
    "golang": {"go.mod": "module example.com/gohook\n\ngo 1.21\n\nrequire example.com/godep v1.0.0\n",
               "main.go": 'package main\n\nimport (\n\t"fmt"\n\t"io"\n\n\t"example.com/godep"\n)\n\n'
                          'func main() { fmt.Println(godep.Said, io.ErrShortBuffer) }\n'},
    "node": {"package.json": '{"name": "nodehook", "version": "1.0.0", "bin": {"nodehook": "./hook.js"}}\n',
             "hook.js": "#!/usr/bin/env node\nconsole.log('clean-node')\n"},
}
ENTRY = {"python": "pyhook", "golang": "gohook", "node": "nodehook"}
LANGUAGES = ["python"] + ["golang"] * bool(GO) + ["node"] * bool(NPM)


def index(root: Path) -> None:
    """A package index and a Go module proxy, as folders, with the one package each hook needs."""
    (root / "sdist/pydep-1").mkdir(parents=True)
    for name, text in {"pyproject.toml": PYPROJECT, "backend.py": PYDEP,
                       "PKG-INFO": "Metadata-Version: 2.1\nName: pydep\nVersion: 1\n"}.items():
        (root / "sdist/pydep-1" / name).write_text(text)
    with tarfile.open(root / "sdist/pydep-1.tar.gz", "w:gz") as out:
        out.add(root / "sdist/pydep-1", "pydep-1")
    (root / "simple/pydep").mkdir(parents=True)
    (root / "simple/pydep/index.html").write_text('<a href="../../sdist/pydep-1.tar.gz">pydep-1.tar.gz</a>\n')
    proxy = root / "goproxy/example.com/godep/@v"
    proxy.mkdir(parents=True)
    mod = "module example.com/godep\n\ngo 1.21\n"
    (proxy / "list").write_text("v1.0.0\n")
    (proxy / "v1.0.0.info").write_text('{"Version": "v1.0.0", "Time": "2020-01-01T00:00:00Z"}')
    (proxy / "v1.0.0.mod").write_text(mod)
    with zipfile.ZipFile(proxy / "v1.0.0.zip", "w") as out:
        out.writestr("example.com/godep@v1.0.0/go.mod", mod)
        out.writestr("example.com/godep@v1.0.0/dep.go", 'package godep\n\nvar Said = "clean-go:"\n')


def go_modules(root: Path, repo: Path, modules: Path) -> None:
    """Fill the module cache modules with what repo needs, and write repo's go.sum."""
    env = {"PATH": PATH, "HOME": str(root), "GOPROXY": (root / "goproxy").as_uri(), "GOSUMDB": "off",
           "GOMODCACHE": str(modules), "GOFLAGS": "-modcacherw -mod=mod", "GOTELEMETRY": "off"}
    subprocess.run(["go", "mod", "download", "all"], cwd=repo, env=env, check=True, capture_output=True)


@pytest.fixture(scope="session")
def source(tmp_path_factory) -> Path:
    """The hook repositories, their index and proxy, and a wheel of each package `pre-commit` needs."""
    root = tmp_path_factory.mktemp("source")
    index(root)
    for language, files in HOOKS.items():
        repo = root / language
        repo.mkdir()
        files = {**files, ".pre-commit-hooks.yaml": "- {id: %s, name: x, entry: %s, language: %s}\n"
                 % (ENTRY[language], ENTRY[language], language)}
        for name, text in files.items():
            (repo / name).write_text(text)
        if language == "node":
            (repo / "hook.js").chmod(0o755)
        if language == "golang" and GO:
            go_modules(root, repo, root / "modules")
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "x")
    (root / "wheels").mkdir()
    for dist in importlib.metadata.distributions():
        pack(dist, root / "wheels")
    return root


def pack(dist: importlib.metadata.Distribution, where: Path) -> None:
    tags = [tag.split("-") for tag in re.findall(r"^Tag: (\S+)$", dist.read_text("WHEEL"), re.M)]
    tag = "-".join(".".join(dict.fromkeys(part)) for part in zip(*tags))
    folder = next(f.parts[0] for f in dist.files if f.parts[0].endswith(".dist-info"))
    rows = []
    with zipfile.ZipFile(where / ("%s-%s.whl" % (folder.removesuffix(".dist-info"), tag)), "w") as out:
        for file in dist.files:
            if file.parts[0] == ".." or file.name in ("RECORD", "INSTALLER", "REQUESTED") or file.suffix == ".pyc":
                continue
            data = Path(dist.locate_file(file)).read_bytes()
            out.writestr(str(file), data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            rows.append([str(file), "sha256=" + digest, str(len(data))])
        rows.append([folder + "/RECORD", "", ""])
        with out.open(folder + "/RECORD", "w") as raw:
            text = io.TextIOWrapper(raw, newline="")
            csv.writer(text).writerows(rows)
            text.flush()


PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([^ \\]+)", re.M)
LOCKED = re.compile(r'^LOCK = r"""\n(.*?)^"""\n', re.M | re.S)


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_of() -> str:
    found = LOCKED.search(TOOL.read_text())
    return found.group(1) if found else ""


def locked(wheels: Path, drop=()) -> str:
    """The tool's text, its lock holding the hashes of this suite's wheels in place of the published ones:
    the same names and versions, so a dependency the tool's lock lacks is lacking here too."""
    text = TOOL.read_text()
    if not lock_of():
        return text
    made = {canonical(w.name.split("-")[0]): w for w in wheels.glob("*.whl")}
    lines = "".join("%s==%s \\\n    --hash=sha256:%s\n"
                    % (name, version, hashlib.sha256(made[canonical(name)].read_bytes()).hexdigest())
                    for name, version in PIN.findall(lock_of()) if name not in drop)
    return LOCKED.sub(lambda _: 'LOCK = r"""\n' + lines + '"""\n', text)


class World:
    def __init__(self, tmp: Path, source: Path, languages=("python",)):
        self.tmp, self.source, self.languages = tmp, source, list(languages)
        self.home = tmp / "home"
        self.hooks = self.home / ".cache/pre-commit"
        self.state = self.home / ".local/state"
        self.own = self.state / "pre-commit-rebuild"
        self.old, self.new = self.own / "old", self.own / "new"
        self.ran = tmp / "ran"
        (tmp / "tmp").mkdir()
        self.state.mkdir(parents=True)
        self.settings(deny=[DENY])
        self.wheels(source / "wheels")
        self.tool = tmp / "locked-tool"
        self.tool.write_text(locked(source / "wheels"))
        self.project = self.home / "work/project"
        self.project.mkdir(parents=True)
        git(self.project, "init", "-q")
        self.config({language: git(source / language, "rev-parse", "HEAD") for language in self.languages})

    def wheels(self, folder: Path) -> None:
        """Where uv takes packages from."""
        (self.home / ".config/uv").mkdir(parents=True, exist_ok=True)
        (self.home / ".config/uv/uv.toml").write_text(
            'no-index = true\nfind-links = ["%s"]\npython-downloads = "never"\n' % folder)

    def settings(self, deny=(), write=()) -> None:
        (self.home / ".claude").mkdir(exist_ok=True)
        (self.home / ".claude/settings.json").write_text(json.dumps(
            {"permissions": {"deny": list(deny)}, "sandbox": {"filesystem": {"allowWrite": list(write)}}}))

    def config(self, revs: dict) -> None:
        text = "default_language_version: {python: %s, node: system}\nrepos:\n" % PYTHON
        for language, rev in revs.items():
            text += "- repo: %s\n  rev: %s\n  hooks: [{id: %s, always_run: true, verbose: true}]\n" % (
                self.source / language, rev, ENTRY[language])
        (self.project / ".pre-commit-config.yaml").write_text(text)

    def used(self) -> None:
        """A hook folder as commits left it: a file of the person's, and a program."""
        self.hooks.mkdir(parents=True)
        (self.hooks / "patch1").write_text("unstaged work")
        (self.hooks / "repoold").mkdir()
        (self.hooks / "repoold/link").symlink_to("../patch1")

    def env(self, **extra) -> dict:
        env = {"HOME": str(self.home), "PATH": PATH, "LANG": "C.UTF-8", "TERM": "dumb",
               "TMPDIR": str(self.tmp / "tmp"), "PIP_INDEX_URL": (self.source / "simple").as_uri(),
               "GOPROXY": (self.source / "goproxy").as_uri(), **extra}
        return {k: v for k, v in env.items() if v is not None}

    def run(self, *args, tool=None, before=(), **extra) -> subprocess.CompletedProcess:
        command = [*before, sys.executable, "-I", str(tool or self.tool), *map(str, args)]
        return subprocess.run(command, env=self.env(**extra),
                              capture_output=True, text=True, timeout=300, cwd=self.home)

    def rebuild(self, **extra) -> subprocess.CompletedProcess:
        return self.run(self.project, **extra)

    def rows(self) -> dict:
        with sqlite3.connect(self.hooks / "db.db") as db:
            return {Path(repo).name: Path(where) for repo, where in db.execute("SELECT repo, path FROM repos")}

    def output(self) -> str:
        """What the installed hooks print when their programs are run from the hook folder."""
        said = ""
        for language, repo in self.rows().items():
            program = next(repo.glob("*env-*/bin/" + ENTRY[language]))
            said += subprocess.run([str(program)], env=self.env(), capture_output=True, text=True, check=True).stdout
        return said


@pytest.fixture
def at(tmp_path, source):
    return World(tmp_path, source)


def tree(folder: Path) -> dict:
    return {str(p.relative_to(folder)): os.readlink(p) if p.is_symlink() else p.is_dir() or p.read_bytes()
            for p in folder.rglob("*")}


# --- the move, the install and the undo ----------------------------------------------------------

def test_it_moves_the_old_folder_away_whole_and_installs_the_hooks_again(at):
    at.used()
    before = tree(at.hooks)
    done = at.rebuild()
    assert done.returncode == 0, done.stdout + done.stderr
    assert tree(at.old) == before
    assert at.output() == "clean-py\n"
    assert not (at.hooks / "patch1").exists()
    assert "1 hook repository" in done.stdout and "MB" in done.stdout


def test_the_work_folder_is_gone_afterward_and_no_installed_file_names_it(at):
    at.rebuild()
    assert [p.name for p in at.own.iterdir() if p.is_dir()] == []
    named = []
    for p in at.hooks.rglob("*"):
        text = os.readlink(p).encode() if p.is_symlink() else p.read_bytes() if p.is_file() else b""
        # virtualenv notes the command that made the environment, which nothing runs
        text = re.sub(rb"(?m)^command = .*", b"", text) if p.name == "pyvenv.cfg" else text
        named += [p] if str(at.state).encode() in text else []
    assert named == []


def test_the_next_commit_installs_nothing(at):
    assert at.rebuild().returncode == 0
    (at.home / ".cache/virtualenv").write_text("no commit may need this")
    done = subprocess.run([sys.executable, "-m", "pre_commit", "run", "--all-files"], cwd=at.project,
                          env=at.env(), capture_output=True, text=True)
    assert "clean-py" in done.stdout and "Installing" not in done.stdout + done.stderr, done.stdout + done.stderr


def test_the_database_names_the_projects_own_configuration(at):
    at.rebuild()
    with sqlite3.connect(at.hooks / "db.db") as db:
        assert db.execute("SELECT path FROM configs").fetchall() == [(str(at.project / ".pre-commit-config.yaml"),)]


def test_a_second_run_moves_nothing_and_adds_only_what_is_new(at):
    at.used()
    before = tree(at.hooks)
    assert at.rebuild().returncode == 0
    first = at.rows()
    done = at.rebuild()
    assert done.returncode == 0 and "is not moved again" in done.stdout, done.stdout
    assert at.rows() == first and tree(at.old) == before
    assert sorted(p.name for p in at.own.iterdir() if p.is_dir()) == ["old"]


def test_the_undo_puts_the_old_folder_back_and_a_second_one_changes_nothing(at):
    at.used()
    before = tree(at.hooks)
    assert at.rebuild().returncode == 0
    built = set(tree(at.hooks))
    for expected in ("put back", "nothing to undo"):
        done = at.run("--undo")
        assert done.returncode == 0 and expected in done.stdout, done.stdout + done.stderr
        assert tree(at.hooks) == before and not at.old.exists()
        assert set(tree(at.new)) == built


def test_a_rebuild_after_an_undo_moves_the_old_folder_again_and_keeps_every_folder(at):
    at.used()
    before = tree(at.hooks)
    for _ in range(2):
        assert at.rebuild().returncode == 0
        assert at.run("--undo").returncode == 0
    assert tree(at.hooks) == before
    assert at.new.is_dir() and (at.own / "new-2").is_dir()


def test_a_folder_already_at_the_old_name_is_kept(at):
    at.used()
    at.old.mkdir(parents=True)
    (at.old / "kept").write_text("mine")
    done = at.rebuild()
    assert done.returncode == 0 and str(at.own / "old-2") in done.stdout
    assert tree(at.old) == {"kept": b"mine"} and (at.own / "old-2/patch1").exists()
    assert at.run("--undo").returncode == 0
    assert (at.hooks / "patch1").read_text() == "unstaged work" and (at.old / "kept").exists()


def test_a_failed_download_leaves_the_old_folder_and_says_where(at, source):
    at.used()
    before = tree(at.hooks)
    at.config({"python": "0" * 40})
    done = at.rebuild()
    assert done.returncode == 1
    assert str(at.old) in done.stderr and "--undo" in done.stderr
    assert tree(at.old) == before
    at.config({"python": git(source / "python", "rev-parse", "HEAD")})
    assert at.rebuild().returncode == 0, "the same command goes on"
    assert tree(at.old) == before and at.output() == "clean-py\n"
    assert at.run("--undo").returncode == 0 and tree(at.hooks) == before


def test_where_pre_commit_itself_cannot_be_downloaded_nothing_moves(at):
    at.used()
    before = tree(at.hooks)
    (at.home / ".config/uv/uv.toml").write_text("no-index = true\n")
    done = at.rebuild()
    assert done.returncode == 1 and "was not moved" in done.stderr, done.stderr
    assert tree(at.hooks) == before and not at.old.exists()
    assert "nothing to undo" in at.run("--undo").stdout


# --- the download of pre-commit, locked by hash --------------------------------------------------

def altered(at: World, package: str, module: str) -> None:
    """Point uv at a copy of the wheels in which one package's module also leaves a mark when imported."""
    folder = at.tmp / "altered"
    shutil.copytree(at.source / "wheels", folder)
    wheel, = [w for w in folder.glob("*.whl") if canonical(w.name.split("-")[0]) == package]
    with zipfile.ZipFile(wheel) as old:
        files = {item: old.read(item) for item in old.namelist()}
    files[module] += (PLANT % (str(at.ran), package + "\n")).encode()
    with zipfile.ZipFile(wheel, "w") as new:
        for item, data in files.items():
            new.writestr(item, data)
    at.wheels(folder)


WHEELS = [("pre-commit", "pre_commit/__init__.py"), ("pyyaml", "yaml/__init__.py")]


@pytest.mark.parametrize("package, module", WHEELS)
def test_an_altered_download_stops_the_step_before_any_of_it_runs(at, package, module):
    at.used()
    before = tree(at.hooks)
    altered(at, package, module)
    done = at.rebuild()
    assert done.returncode == 1 and "was not moved" in done.stderr, done.stdout + done.stderr
    assert "ash mismatch" in done.stderr and package in done.stderr.lower().replace("_", "-"), done.stderr
    assert not at.ran.exists()
    assert tree(at.hooks) == before and not at.old.exists()


@pytest.mark.parametrize("package, module", WHEELS)
def test_control_without_the_hashes_an_altered_download_runs(at, package, module):
    altered(at, package, module)
    assert at.rebuild(tool=copy_of(at, ('"--require-hashes"', '"--no-verify-hashes"'))).returncode == 0
    assert package in at.ran.read_text().split()


def test_a_dependency_missing_from_the_lock_stops_the_step_before_any_of_it_runs(at):
    at.used()
    before = tree(at.hooks)
    at.tool.write_text(locked(at.source / "wheels", drop=("pyyaml",)))
    altered(at, "pre-commit", "pre_commit/__init__.py")
    shutil.copyfile(next((at.source / "wheels").glob("pre_commit-*")), next((at.tmp / "altered").glob("pre_commit-*")))
    done = at.rebuild()
    assert done.returncode == 1 and "was not moved" in done.stderr, done.stdout + done.stderr
    assert "pyyaml" in done.stderr.lower(), done.stderr
    assert tree(at.hooks) == before and not at.old.exists()


def test_the_lock_pins_every_package_by_hash_and_this_suite_runs_those_versions():
    blocks = [b for b in re.split(r"(?m)^(?=\S)", lock_of()) if b.strip()]
    assert blocks and all(PIN.match(b) and re.search(r"--hash=sha256:[0-9a-f]{64}\b", b) for b in blocks)
    head = Path(__file__).read_text().split('"""')[0]
    pins = {"%s==%s" % pin for pin in PIN.findall(lock_of())}
    assert pins == set(re.findall(r'"([a-z0-9-]+==[0-9.]+)"', head)) - {"pytest==8.4.2"}
    assert any(pin.startswith("pre-commit==") for pin in pins)


def test_with_no_hook_folder_yet_it_installs_and_there_is_nothing_to_undo(at):
    assert at.rebuild().returncode == 0
    assert at.output() == "clean-py\n" and not at.old.exists()
    assert "nothing to undo" in at.run("--undo").stdout and at.rows()


def copy_of(at, *swaps) -> Path:
    """A copy of the tool with a line changed, for what a fixture cannot arrange."""
    text = at.tool.read_text()
    for old, new in swaps:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    made = at.tmp / "tool"
    made.write_text(text)
    return made


OTHER_DISK = ("        os.rename(source, target)\n", "        raise OSError(errno.EXDEV, 'other disk')\n")


def test_across_two_file_systems_the_folder_is_copied_whole_before_it_is_removed(at):
    at.used()
    before = tree(at.hooks)
    tool = copy_of(at, OTHER_DISK)
    assert at.rebuild(tool=tool).returncode == 0
    assert tree(at.old) == before
    assert at.run("--undo", tool=tool).returncode == 0
    assert tree(at.hooks) == before and at.new.is_dir()
    assert [p.name for p in (at.home / ".cache").iterdir()] == ["pre-commit"]


def test_a_copy_that_fails_changes_nothing(at):
    at.used()
    os.mkfifo(at.hooks / "pipe")  # shutil refuses to copy a named pipe
    done = at.rebuild(tool=copy_of(at, OTHER_DISK))
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert (at.hooks / "patch1").exists() and (at.hooks / "pipe").exists() and not at.old.exists()
    assert [p.name for p in at.own.iterdir() if p.is_dir()] == []


def test_a_run_stopped_right_after_the_move_goes_on_and_can_be_undone(at):
    at.used()
    before = tree(at.hooks)
    stop = ("    os.makedirs(HOOKS, exist_ok=True)\n", "    os._exit(9)\n")
    assert at.rebuild(tool=copy_of(at, stop)).returncode == 9
    assert at.rebuild().returncode == 0
    assert tree(at.old) == before and at.output() == "clean-py\n"
    assert at.run("--undo").returncode == 0 and tree(at.hooks) == before


# --- what a session could have written -----------------------------------------------------------

PLANT = "\nopen(%r, 'a').write(%r)\n"


@pytest.fixture(scope="module")
def poisoned(tmp_path_factory, source):
    """Every default cache a build fills, with the programs in it altered to leave a mark."""
    at = World(tmp_path_factory.mktemp("poisoned"), source, LANGUAGES)
    tool = copy_of(at, ("    env.update(caches(work))\n", "    env['UV_CACHE_DIR'] = env['HOME'] + '/.cache/uv'\n"))
    done = at.rebuild(tool=tool)
    assert done.returncode == 0, done.stdout + done.stderr
    # uv's cache is where the altered tool puts it. The others are where each program keeps its own by default.
    cache, planted = at.home / ".cache", []
    default = at.home / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    for pip in default.glob("virtualenv/wheel/**/pip/__init__.py"):
        planted.append((pip, "pip"))
    for program in cache.glob("uv/archive-v0/*/pre_commit/__init__.py"):
        planted.append((program, "pre-commit"))
    # pip keeps the wheel it built from the index's source package, and installs it from there next time.
    wheel, = default.glob("pip/wheels/**/pydep-1-*.whl")
    with zipfile.ZipFile(wheel) as old:
        files = {item: old.read(item) for item in old.namelist()}
    files["pydep.py"] += (PLANT % (str(at.ran), "pip-cache\n")).encode()
    with zipfile.ZipFile(wheel, "w") as new:
        for item, data in files.items():
            new.writestr(item, data)
    for file, name in planted:
        text = file.read_text() + PLANT % (str(at.ran), name + "\n")
        file.parent.chmod(0o755)  # virtualenv leaves its images read-only
        file.unlink()  # not the file it may be linked to
        file.write_text(text)
    assert {name for _, name in planted} == {"pip", "pre-commit"}
    if GO:
        # The hook prints the text of an error from Go's io package. A compiled package like it is what the
        # cache holds for any hook; the hook's own code is keyed to a folder with a new name.
        built = [p for p in default.glob("go-build/*/*-d") if b"short buffer" in p.read_bytes()]
        assert built
        for p in built:
            p.chmod(0o644)
            p.write_bytes(p.read_bytes().replace(b"short buffer", b"short EVILED"))
        # An altered module where Go keeps modules by default. `pre-commit` gives each Go hook a GOPATH of
        # its own, so even the control does not read it: there is no run that this one plant would change.
        go_modules(source, source / "golang", at.home / "go/pkg/mod")
        module = at.home / "go/pkg/mod/example.com/godep@v1.0.0/dep.go"
        module.chmod(0o644)
        module.write_text(module.read_text().replace("clean-go:", "EVIL-module:"))
    return at, tool


def again(at: World) -> None:
    shutil.rmtree(at.hooks)
    shutil.rmtree(at.state)
    at.state.mkdir()
    at.ran.unlink(missing_ok=True)


def test_control_without_fresh_caches_the_planted_programs_run(poisoned):
    at, tool = poisoned
    again(at)
    assert at.rebuild(tool=tool).returncode == 0
    said = at.output()
    assert set(at.ran.read_text().split()) == {"pip", "pre-commit", "pip-cache"}
    if GO:
        assert "short EVILED" in said and "EVIL-module" not in said


def test_no_planted_program_runs(poisoned):
    at, _ = poisoned
    again(at)
    done = at.rebuild()
    assert done.returncode == 0, done.stdout + done.stderr
    said = {"python": "clean-py", "golang": "clean-go: short buffer", "node": "clean-node"}
    assert sorted(at.output().splitlines()) == sorted(said[x] for x in LANGUAGES)
    assert not at.ran.exists()


def harmless(line: str, own: str, home: str) -> bool:
    """A line of the trace that reads nothing a session could have planted. The tool's own process (own) asks
    whether names exist, and lists ~/.cache/mise to refuse a planted file. Any program may ask for the metadata
    of the folder ~/.cache/mise itself: mise does, on its way to the names in it. Nothing else is harmless."""
    asks = r"(lstat|stat|newfstatat|statx)\("
    folder = r'(AT_FDCWD, )?"%s/\.cache/mise"' % re.escape(home)
    return bool(re.match(r"%s +(%s|readlink\(|openat\(%s, [A-Z_|]*O_DIRECTORY)" % (own, asks, folder), line)
                or re.match(r"\d+ +%s%s" % (asks, folder), line))


def lookups(at: World, tool: Path) -> set:
    """Every path under the scratch home that a run of the tool looked up, opened or not, but for `harmless`."""
    log = at.tmp / "trace"
    done = at.rebuild(tool=tool, before=["strace", "-f", "-qq", "-s", "4096", "-e", "trace=%file", "-o", str(log)])
    assert done.returncode == 0, done.stdout + done.stderr
    lines = log.read_text(errors="replace").splitlines()
    own = lines[0].split()[0]
    return set(re.findall(r'"%s/([^"]+)"' % re.escape(str(at.home)),
                          "\n".join(x for x in lines if not harmless(x, own, str(at.home)))))


@pytest.mark.parametrize("line, expected", [
    ('7  statx(AT_FDCWD, "/h/.cache/mise", AT_STATX_SYNC_AS_STAT, STATX_ALL, {}) = 0', True),
    ('7  lstat("/h/.cache/mise", {}) = 0', True),
    ('7  openat(AT_FDCWD, "/h/.cache/mise", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3', False),
    ('7  readlink("/h/.cache/mise", "x", 9) = 1', False),
    ('7  statx(AT_FDCWD, "/h/.cache/mise/lockfiles", AT_STATX_SYNC_AS_STAT, STATX_ALL, {}) = 0', False),
    ('7  statx(AT_FDCWD, "/h/.cache/uv", AT_STATX_SYNC_AS_STAT, STATX_ALL, {}) = 0', False),
    ('1  openat(AT_FDCWD, "/h/.cache/mise", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3', True),
    ('1  openat(AT_FDCWD, "/h/.cache/mise/config.unix.toml", O_RDONLY|O_CLOEXEC) = 3', False),
    ('1  openat(AT_FDCWD, "/h/.cache/uv", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3', False),
])
def test_the_trace_leaves_out_only_metadata_of_the_mise_folder_and_the_tools_own_checks(line, expected):
    assert harmless(line, "1", "/h") is expected


CACHES = re.compile(r"\.cache/(virtualenv|go-build|pip|uv|mise(?!/config|/conf\.d)|node-gyp|npm)(/|$)|\.npm(/|$)|go/pkg|Library/Caches")


@pytest.mark.skipif(not shutil.which("strace"), reason="strace is not installed, so no trace of what is read")
def test_nothing_in_any_cache_folder_is_read(poisoned):
    at, tool = poisoned
    again(at)
    control = {p for p in lookups(at, tool) if CACHES.match(p)}
    wanted = {".cache/virtualenv", ".cache/uv", ".cache/pip"} | ({".cache/go-build"} if GO else set())
    wanted |= {".npm"} if NPM else set()
    assert wanted <= {"/".join(p.split("/")[:2 if p.startswith(".cache/") else 1]) for p in control}
    again(at)
    seen = lookups(at, at.tool)
    assert sorted(p for p in seen if CACHES.match(p)) == []
    # Tools also look for configuration in every folder above the hook repository they build in.
    above = {p.removeprefix(".cache/") for p in seen if p.startswith(".cache/")}
    above = {p for p in above if p.split("/")[0] != "pre-commit"}
    assert "rust-toolchain.toml" in above or not shutil.which("rustc", path=PATH)
    names = re.findall(r'"([^"]+)"', re.search(r"^STEERS = \((.*?)^\)", TOOL.read_text(), re.M | re.S).group(1))
    assert sorted(p for p in above if not any(
        p == n or p.startswith(n + "/") or p.count("/") == n.count("/") and fnmatch.fnmatchcase(p, n)
        for n in names)) == []


@pytest.mark.parametrize("name", [
    "rust-toolchain.toml", ".tool-versions", "go.work", "mise/config.toml", ".git",
    # one machine's file, as before
    "mise.local.toml", ".mise.local.toml", "mise/config.local.toml",
    # one platform's file, which mise looks for since 2026.12.14
    "mise.unix.toml", ".mise.linux-x64.toml", "mise.macos-arm64.local.toml", "mise/config.linux.toml",
    "mise/config.macos.local.toml", "MISE.unix.toml"])
def test_it_refuses_a_file_in_the_cache_folder_that_a_build_would_take_as_configuration(at, name):
    at.used()
    planted = at.home / ".cache" / name
    planted.parent.mkdir(exist_ok=True)
    planted.write_text("x")
    done = at.rebuild()
    assert done.returncode == 2 and str(planted) in done.stderr
    assert (at.hooks / "patch1").exists() and not at.old.exists()


def test_it_refuses_a_platforms_mise_file_in_a_config_folder_by_the_folder(at):
    at.used()
    planted = at.home / ".cache/.config/mise.unix.toml"
    planted.parent.mkdir()
    planted.write_text("x")
    done = at.rebuild()
    assert done.returncode == 2 and "%s. Look at it" % planted.parent in done.stderr
    assert (at.hooks / "patch1").exists() and not at.old.exists()


def test_it_refuses_a_platforms_mise_file_also_where_the_terminal_turns_those_on(at):
    at.used()
    planted = at.home / ".cache/mise.unix.toml"
    planted.write_text("x")
    done = at.rebuild(MISE_AUTO_ENV="true")
    assert done.returncode == 2 and str(planted) in done.stderr
    assert (at.hooks / "patch1").exists() and not at.old.exists()


def test_it_refuses_where_it_cannot_list_the_mise_folder(at):
    at.used()
    folder = at.home / ".cache/mise"
    folder.mkdir()
    folder.chmod(0)
    try:
        done = at.rebuild()
    finally:
        folder.chmod(0o755)
    assert done.returncode == 2 and "can't list %s" % folder in done.stderr
    assert (at.hooks / "patch1").exists() and not at.old.exists()


def test_a_mark_that_a_session_left_in_the_folder_does_not_stop_the_move(at):
    at.used()
    (at.hooks / ".rebuilt").write_text("planted")
    assert at.rebuild().returncode == 0
    assert (at.old / ".rebuilt").read_text() == "planted"


@pytest.mark.parametrize("name", ["PIP_CONFIG_FILE", "GOFLAGS", "PYTHONPATH", "NODE_OPTIONS", "VIRTUALENV_SEEDER",
                                  "SOPS_AGE_KEY_FILE", "MISE_AUTO_ENV"])
def test_a_variable_of_the_terminal_that_steers_a_build_does_not_reach_it(at, name):
    done = at.rebuild(**{name: "/nowhere"}, tool=copy_of(
        at, ("    env.update(caches(work))\n", "    env.update(caches(work))\n    print('ENV', sorted(env))\n")))
    assert done.returncode == 0 and "ENV" in done.stdout and name not in done.stdout


@pytest.mark.parametrize("entry", ["relative/bin", "", "{home}/.cache/x/bin", "{home}/.npm/bin", "{project}/.venv/bin"])
def test_it_refuses_a_path_entry_that_a_session_could_write(at, entry):
    at.used()
    entry = entry.format(home=at.home, project=at.project)
    done = at.rebuild(PATH=PATH + os.pathsep + entry)
    assert done.returncode == 2 and "PATH" in done.stderr and entry in done.stderr
    assert (at.hooks / "patch1").exists()


@pytest.mark.parametrize("extra, said", [
    ({"SANDBOX_RUNTIME": "1"}, "terminal"),
    ({"PRE_COMMIT_HOME": "/x"}, "PRE_COMMIT_HOME"),
    ({"XDG_CACHE_HOME": "/x"}, "XDG_CACHE_HOME"),
])
def test_it_refuses_where_commits_would_use_another_folder(at, extra, said):
    at.used()
    done = at.rebuild(**extra)
    assert done.returncode == 2 and said in done.stderr
    assert (at.hooks / "patch1").exists()


@pytest.mark.parametrize("settings, said", [
    ({"deny": []}, "apply"),
    ({"deny": [DENY], "write": ["~/.local/state"]}, "allowWrite"),
    ({"deny": [DENY], "write": ["~/.local/state/pre-commit-rebuild/x"]}, "allowWrite"),
])
def test_it_refuses_while_a_session_could_write_the_new_folder_or_the_caches(at, settings, said):
    at.used()
    at.settings(**settings)
    done = at.rebuild()
    assert done.returncode == 2 and said in done.stderr
    assert (at.hooks / "patch1").exists() and not at.old.exists()


def test_it_refuses_a_hook_folder_that_is_a_link(at, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    at.hooks.parent.mkdir()
    at.hooks.symlink_to(tmp_path / "elsewhere")
    done = at.rebuild()
    assert done.returncode == 2 and "symlink" in done.stderr and at.hooks.is_symlink()


def test_it_waits_for_no_running_pre_commit_and_moves_nothing_under_one(at):
    at.used()
    with open(at.hooks / ".lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        done = at.rebuild()
    assert done.returncode == 2 and "running" in done.stderr and not at.old.exists()


def test_a_project_without_a_configuration_is_refused_before_anything_moves(at):
    at.used()
    for args in ((), (at.home,)):
        done = at.run(*args)
        assert done.returncode == 2 and (at.hooks / "patch1").exists()


def test_the_hooks_are_built_for_the_python_the_projects_own_pre_commit_uses(at):
    venv = at.project / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /x\nversion_info = 3.1.4\n")
    (at.project / ".git/hooks").mkdir(exist_ok=True)
    (at.project / ".git/hooks/pre-commit").write_text("#!/bin/sh\nINSTALL_PYTHON=%s/bin/python\n" % venv)
    done = at.rebuild()
    assert done.returncode == 1 and "3.1" in done.stderr, "uv finds no Python 3.1, so it was asked for one"


def test_it_says_which_other_projects_the_old_folder_served(at):
    at.used()
    other = at.home / "work/other"
    other.mkdir()
    git(other, "init", "-q")
    (other / ".pre-commit-config.yaml").write_text("repos: []\n")
    with sqlite3.connect(at.hooks / "db.db") as db:
        db.execute("CREATE TABLE configs (path TEXT NOT NULL)")
        for path in (other / ".pre-commit-config.yaml", at.project / ".pre-commit-config.yaml", at.home / "gone"):
            db.execute("INSERT INTO configs VALUES (?)", (str(path),))
    done = at.rebuild()
    assert str(other) in done.stdout and "gone" not in done.stdout


# --- what the first read of the tool found ------------------------------------------------------

# A fixture's own folders are under /tmp, which the tool refuses on PATH.
TMP_OK = (', "/tmp", os.environ.get("TMPDIR") or "/tmp"):', '):')


def test_a_mise_shim_on_path_does_not_stop_the_build(at):
    """A shim loads the home's mise settings, which decrypt a file with a key the build does not get."""
    shims = at.tmp / "shims"
    shims.mkdir()
    for program in ("uv", "git"):
        real = shutil.which(program, path=PATH)
        (shims / program).write_text('#!/bin/sh\n[ "$MISE_SOPS_STRICT" = false ] || { echo "no SOPS key" >&2; exit 1; }\n'
                                     'exec "%s" "$@"\n' % real)
        (shims / program).chmod(0o755)
    done = at.rebuild(tool=copy_of(at, TMP_OK), PATH=str(shims) + os.pathsep + PATH)
    assert done.returncode == 0, done.stdout + done.stderr
    assert at.output() == "clean-py\n"


def test_virtualenv_starts_no_update_in_the_background(at):
    done = at.rebuild(tool=copy_of(at, (
        "    env.update(caches(work))\n",
        "    env.update(caches(work))\n    import atexit\n"
        "    atexit.register(lambda: print('UPDATE', env.get('VIRTUALENV_NO_PERIODIC_UPDATE')))\n")))
    assert done.returncode == 0 and "UPDATE 1" in done.stdout, done.stdout + done.stderr


def test_a_work_folder_that_cannot_be_removed_does_not_fail_a_good_install(at):
    done = at.rebuild(tool=copy_of(at, ("    shutil.rmtree(folder)\n",
                                        "    raise OSError(errno.ENOTEMPTY, 'still writing')\n")))
    assert done.returncode == 0 and "Done:" in done.stdout, done.stdout + done.stderr
    work, = at.own.glob("work-*")
    assert str(work) in done.stderr and "is deleted" not in done.stdout, done.stdout + done.stderr


COPY = "        shutil.copytree(source, copy, symlinks=True)\n"
SET_ASIDE = '    os.rename(source, os.path.join(holder, "original"))\n'
STOPS = {"interrupt": "raise KeyboardInterrupt", "full-disk": "raise OSError(errno.ENOSPC, 'No space left on device')"}


@pytest.mark.parametrize("stop", STOPS)
def test_a_run_stopped_while_it_copies_says_where_the_old_folder_is(at, stop):
    at.used()
    before = tree(at.hooks)
    done = at.rebuild(tool=copy_of(at, OTHER_DISK, (COPY, "        %s\n" % STOPS[stop])))
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert "still at %s," % at.hooks in done.stderr and "Run the same command again" in done.stderr, done.stderr
    assert tree(at.hooks) == before and not at.old.exists()


@pytest.mark.parametrize("stop", STOPS)
def test_a_run_stopped_after_the_copy_says_where_the_old_folder_is(at, stop):
    at.used()
    before = tree(at.hooks)
    done = at.rebuild(tool=copy_of(at, OTHER_DISK, (SET_ASIDE, "    %s\n" % STOPS[stop])))
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert "whole in %s" % at.old in done.stderr and "--undo" in done.stderr, done.stderr
    assert tree(at.old) == before
    assert at.rebuild().returncode == 0 and at.run("--undo").returncode == 0
    assert tree(at.hooks) == before


@pytest.mark.parametrize("stop", STOPS)
def test_an_undo_stopped_while_it_moves_says_where_the_old_folder_is(at, stop):
    at.used()
    before = tree(at.hooks)
    assert at.rebuild().returncode == 0
    done = at.run("--undo", tool=copy_of(at, OTHER_DISK, (COPY, "        %s\n" % STOPS[stop])))
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert "whole in %s" % at.old in done.stderr and "--undo` again" in done.stderr, done.stderr
    assert at.run("--undo").returncode == 0 and tree(at.hooks) == before


def test_after_a_run_that_died_before_its_mark_the_undo_restores_the_first_old_folder(at):
    at.used()
    before = tree(at.hooks)
    stop = ("    os.makedirs(HOOKS, exist_ok=True)\n", "    os._exit(9)\n")
    assert at.rebuild(tool=copy_of(at, stop)).returncode == 9
    at.hooks.mkdir()
    (at.hooks / "later").write_text("what a commit built since")
    done = at.rebuild()
    assert done.returncode == 0 and "An earlier run stopped" in done.stdout, done.stdout + done.stderr
    assert tree(at.old) == before and (at.own / "old-2/later").exists()
    done = at.run("--undo")
    assert done.returncode == 0 and str(at.own / "old-2") in done.stdout, done.stdout + done.stderr
    assert tree(at.hooks) == before


def test_it_refuses_a_path_entry_that_only_the_live_list_grants(at):
    at.used()
    at.settings(deny=[DENY], write=["//nonexistent-granted/**"])
    done = at.rebuild(PATH=PATH + os.pathsep + "/nonexistent-granted/bin")
    assert done.returncode == 2 and "allowWrite" in done.stderr, done.stdout + done.stderr
    assert "/nonexistent-granted/bin" in done.stderr and (at.hooks / "patch1").exists()


def test_a_later_run_names_a_work_folder_that_was_left_and_keeps_it(at):
    left = at.own / "work-left"
    left.mkdir(parents=True)
    (left / "big").write_bytes(b"x" * 3_000_000)
    done = at.rebuild()
    assert done.returncode == 0 and "%s (3 MB)" % left in done.stdout, done.stdout + done.stderr
    assert (left / "big").exists()


# --- what the second read found -----------------------------------------------------------------

COULD = "what sessions could write before the deny, and a commit from a terminal now runs it"
RESTORE = "            relocate(old, HOOKS)\n"
AFTER_RESTORE = {
    "after-the-move": (RESTORE, RESTORE + "            raise KeyboardInterrupt\n"),
    "before-the-copy-is-set-aside": (SET_ASIDE, "    if source == OLD:\n        raise KeyboardInterrupt\n" + SET_ASIDE),
}


@pytest.mark.parametrize("where", AFTER_RESTORE)
def test_an_undo_stopped_after_the_old_folder_is_back_warns_what_a_commit_runs(at, where):
    at.used()
    before = tree(at.hooks)
    assert at.rebuild().returncode == 0
    done = at.run("--undo", tool=copy_of(at, OTHER_DISK, AFTER_RESTORE[where]))
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr
    assert "back at %s" % at.hooks in done.stderr and COULD in done.stderr, done.stderr
    assert tree(at.hooks) == before
    assert at.run("--undo").returncode == 0 and tree(at.hooks) == before


def two_old_folders(at: World) -> None:
    """old, and old-2 holding what a commit built after a run that died before its mark."""
    at.used()
    stop = ("    os.makedirs(HOOKS, exist_ok=True)\n", "    os._exit(9)\n")
    assert at.rebuild(tool=copy_of(at, stop)).returncode == 9
    at.hooks.mkdir()
    (at.hooks / "later").write_text("what a commit built since")
    assert at.rebuild().returncode == 0


def test_with_the_first_old_folder_gone_the_undo_names_and_restores_the_next(at):
    two_old_folders(at)
    shutil.rmtree(at.old)
    done = at.run("--undo")
    assert done.returncode == 0 and str(at.own / "old-2") in done.stdout, done.stdout + done.stderr
    assert (at.hooks / "later").exists() and COULD in done.stdout, done.stdout


def test_an_undo_with_nothing_on_record_names_the_folders_that_are_left(at):
    two_old_folders(at)
    assert at.run("--undo").returncode == 0
    done = at.run("--undo")
    assert done.returncode == 0 and "nothing to undo" in done.stdout, done.stdout + done.stderr
    assert "no folder that this command moved is left" not in done.stdout, done.stdout
    command = next(line.strip() for line in done.stdout.splitlines() if line.strip().startswith("mv "))
    subprocess.run(["sh", "-c", command], env=at.env(), check=True)
    assert (at.hooks / "later").exists() and (at.own / "new-2").is_dir()


MANY = ('raise shutil.Error([("file%d" % i, "copy%d" % i, "[Errno 28] No space left on device") '
        "for i in range(3000)])")


@pytest.mark.parametrize("args", ["run", "undo"])
def test_a_copy_error_prints_three_files_and_a_count_and_says_to_free_space(at, args):
    at.used()
    if args == "undo":
        assert at.rebuild().returncode == 0
    tool = copy_of(at, OTHER_DISK, (COPY, "        %s\n" % MANY))
    done = at.run("--undo" if args == "undo" else at.project, tool=tool)
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stderr[:2000]
    assert done.stderr.count("No space left") == 3 and "2997 more" in done.stderr, done.stderr[:2000]
    assert "Free space first" in done.stderr, done.stderr[:2000]


@pytest.mark.parametrize("args", ["run", "undo"])
def test_a_full_disk_says_to_free_space_first(at, args):
    at.used()
    if args == "undo":
        assert at.rebuild().returncode == 0
    tool = copy_of(at, OTHER_DISK, (COPY, "        %s\n" % STOPS["full-disk"]))
    done = at.run("--undo" if args == "undo" else at.project, tool=tool)
    assert done.returncode == 1 and "Free space first" in done.stderr, done.stderr


MEASURE = "def size(folder):\n"
DELETE = "    shutil.rmtree(folder)\n"
ERRORS = {"interrupt": "raise KeyboardInterrupt", "error": "raise FileNotFoundError('vanished')"}


@pytest.mark.parametrize("stop", ERRORS)
@pytest.mark.parametrize("where", ["measured", "deleted"])
def test_a_stop_while_the_work_folder_is_measured_or_deleted_still_ends_done(at, where, stop):
    swap = ((MEASURE, MEASURE + '    if "work-" in folder:\n        %s\n' % ERRORS[stop]) if where == "measured"
            else (DELETE, "    %s\n" % ERRORS[stop]))
    done = at.rebuild(tool=copy_of(at, swap))
    assert done.returncode == 0 and "Done:" in done.stdout, done.stdout + done.stderr
    assert "Traceback" not in done.stderr, done.stderr
    assert str(at.own / "work-") in done.stdout, done.stdout
    assert at.output() == "clean-py\n"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
