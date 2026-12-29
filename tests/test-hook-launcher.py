#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for hook-launcher, which the global commit and push hooks run each basic Python tool through.

Git starts those hooks in the repository, often outside any sandbox, and mise's shim of a program
reads the repository's `mise.toml`, which a sandboxed session can write. So the launcher and the
base's tools may start no interpreter through the shim: what the file holds would run there.

Run: python3 tests/apply-suites.py run suite-hook-launcher
 or: uv run --script tests/test-hook-launcher.py [-k <pattern>]

What is held.

* For each event (pre-commit, commit-msg, pre-push): a `mise.toml` that was trusted while harmless
  and then changed to run a command leaves no marker when the hooks run, both for the base's tools,
  run by the launcher commands of this repository's `dot_gitconfig`, and for a tool of a private
  layer that takes `python3` from PATH. The control runs the shim's `python3` and sees the marker.
* Where mise refuses to start (an untrusted config, one that does not parse, a Python release that
  is not installed), a commit and a push still go through, with no word from mise or the launcher,
  and a British spelling still refuses the commit.
* A tool that takes `python3` from PATH runs on `/usr/bin/python3 -I`. A tool not given by a full
  path, or whose first line asks `env` for any other program, is refused and not run.
* Each tool that `dot_gitconfig` starts through the launcher names `/usr/bin/python3 -I` itself.
* A tool's own exit status passes through, its arguments, stdin and PATH reach it unchanged, and an
  interpreter not named by a full path is refused.
* `git-lockfile-lint` starts `node` through no mise shim, for lockfile-lint as a Node program and as a
  sh wrapper.
* The two spelling hooks of `dot_gitconfig` go through the launcher.

Everything runs in a scratch HOME with scratch mise config, data, state, cache and system
directories, a scratch git config, and a stub fleet-decl that reports every repository as a fleet
member (so the hooks act). mise's Python is the machine's own interpreter behind a wrapper, linked
into the scratch data directory with `mise link` under a release number no real Python has
(3.97.0), so nothing is downloaded. Needs mise, codespell and git 2.54+ (configured hooks). Each is
a visible skip when absent.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BIN = ROOT / source_path("private_dot_local") / "bin"
SHARE = ROOT / source_path("private_dot_local") / "share" / "git-secret-scan"
GITCONFIG = ROOT / source_path("dot_gitconfig")
FIXED = "#!/usr/bin/python3 -I"
EVENTS = ("pre-commit", "commit-msg", "pre-push")
MISE_PY = "3.97.0"      # the linked release: a number no real Python has
ABSENT_PY = "3.98.0"    # a release the global default names but nothing installs
PREFIX = "hook-launcher:"

# What each plant makes mise's shim say.
CASES = {
    "untrusted": "are not trusted",
    "unparsable": "Invalid TOML",
    "not-installed": "Tool not installed for shim: python3",
}


def need(tool):
    if shutil.which(tool) is None:
        pytest.skip(f"{tool} not installed")


def launcher_hooks() -> dict:
    """{hook name: (command, event)} of each configured hook of dot_gitconfig that goes through
    the launcher."""
    listed = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get-regexp",
                             r"^hook\..*\.command$"], capture_output=True, text=True, check=True).stdout
    hooks = {}
    for line in listed.splitlines():
        key, command = line.split(" ", 1)
        if "hook-launcher" not in command:
            continue
        name = key[len("hook."):-len(".command")]
        event = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get", f"hook.{name}.event"],
                               capture_output=True, text=True, check=True).stdout.strip()
        hooks[name] = (command, event)
    return hooks


def git_has_configured_hooks():
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return bool(m) and (int(m[1]), int(m[2])) >= (2, 54)


def clean_path():
    """The caller's PATH without a virtualenv's bin (uv puts one first for this suite) or any mise
    shim directory, so `python3` on it is the machine's own."""
    drop = {str(Path(sys.prefix) / "bin")}
    if os.environ.get("VIRTUAL_ENV"):
        drop.add(str(Path(os.environ["VIRTUAL_ENV"]) / "bin"))
    keep = [d for d in os.environ.get("PATH", "").split(":")
            if d and d.rstrip("/") not in drop and not d.rstrip("/").endswith("/mise/shims")]
    return ":".join(keep)


class World:
    """The scratch machine every case shares: HOME, mise directories, the linked Python, and the
    base's tools installed where the hooks look, with a stub fleet-decl among them."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.home = tmp / "home"
        self.bin = self.home / ".local" / "bin"
        self.data = self.home / ".local" / "share" / "mise"   # mise's default, made explicit
        self.shims = self.data / "shims"
        self.state = tmp / "mise-state"
        self.cache = tmp / "mise-cache"
        self.xdg_config = tmp / "xdg-config"
        for d in (self.bin, self.data, self.state, self.cache, self.xdg_config):
            d.mkdir(parents=True, exist_ok=True)
        self.base_path = clean_path()
        self.machine_python = shutil.which("python3", path=self.base_path)
        assert self.machine_python, "no python3 on PATH outside mise"

        for src, dest in ((BIN, self.bin), (SHARE, self.home / ".local" / "share" / "git-secret-scan")):
            dest.mkdir(parents=True, exist_ok=True)
            for f in src.glob("executable_*"):
                shutil.copy(f, dest / f.name[len("executable_"):])
                (dest / f.name[len("executable_"):]).chmod(0o755)
        # A stub fleet-decl: every repository is a member, tagged internal.
        self.install("fleet-decl", "#!/bin/sh\n"
                     '[ "$1" = --project ] && exit 0\n'
                     '[ "$2" = tags ] && { echo "[internal]"; exit 0; }\n'
                     "exit 1\n")
        self.record = tmp / "mani.yaml"
        self.record.write_text("projects: {}\n")

        # mise: the machine's Python linked as release 3.97.0, a shim for it, home's two settings.
        self.fakepy = tmp / "fakepy"
        (self.fakepy / "bin").mkdir(parents=True)
        (self.fakepy / "bin" / "python3").write_text(
            f'#!/bin/sh\nexec "{os.path.realpath(self.machine_python)}" "$@"\n')
        (self.fakepy / "bin" / "python3").chmod(0o755)
        self.config_root = tmp / "mise-config"
        self.mise_config(self.config_root, MISE_PY)
        self.mise(self.config_root, "link", f"python@{MISE_PY}", str(self.fakepy))
        self.mise(self.config_root, "reshim")
        assert (self.shims / "python3").exists(), "mise made no python3 shim"

        # A tool of a private layer, which takes `python3` from PATH: it records how it was run
        # and exits with its first argument where that is a number.
        self.ran = tmp / "probe-ran"
        self.probe = tmp / "probe-tool"
        self.probe.write_text(
            "#!/usr/bin/env python3\nimport os, sys\n"
            f"with open({str(self.ran)!r}, 'a') as f:\n"
            "    f.write(f'{os.path.realpath(sys.executable)} {sys.flags.isolated}\\n')\n"
            "sys.exit(int(sys.argv[1]) if len(sys.argv) == 2 and sys.argv[1].isdigit() else 0)\n")
        self.probe.chmod(0o755)

    def install(self, name, text):
        p = self.bin / name
        p.write_text(text)
        p.chmod(0o755)

    @staticmethod
    def mise_config(cfg: Path, default: str):
        (cfg / "conf.d").mkdir(parents=True, exist_ok=True)
        (cfg / "config.toml").write_text(f'[tools]\npython = "{default}"\n')
        (cfg / "conf.d" / "20-settings.toml").write_text(
            "[settings]\nauto_install = false\nnot_found_system_fallback = false\n"
            "use_versions_host = false\n")

    def env(self, cfg: Path, gitconfig: Path | None = None, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("MISE_", "__MISE_", "SOPS_", "GIT_", "XDG_", "VIRTUAL_ENV", "DOTFILES_"))}
        env.update({
            "HOME": str(self.home),
            "PATH": f"{self.shims}:{self.bin}:{self.base_path}",
            "MISE_CONFIG_DIR": str(cfg),
            "MISE_DATA_DIR": str(self.data),
            "MISE_STATE_DIR": str(self.state),
            "MISE_CACHE_DIR": str(self.cache),
            "MISE_SYSTEM_DIR": str(self.tmp / "mise-system"),
            "MISE_SYSTEM_CONFIG_DIR": str(self.tmp / "mise-system-config"),
            "MISE_OFFLINE": "1",
            "XDG_CONFIG_HOME": str(self.xdg_config),
            "GIT_CONFIG_GLOBAL": str(gitconfig or os.devnull),
            "GIT_CONFIG_NOSYSTEM": "1",
            "FLEET_RECORD": str(self.record),
            # The base's seam: set only where miseActive is on, naming the shim directory.
            "DOTFILES_MISE_SHIMS": str(self.shims),
        })
        env.update(extra)
        return env

    def mise(self, cfg, *args):
        env = self.env(cfg)
        env["PATH"] = self.base_path
        # Run from the scratch home, never the checkout: mise looks for project configs in every
        # directory above the working directory, and with HOME pointed elsewhere a checkout under
        # the real home finds the real ~/.config/mise/conf.d/ as an untrusted project config, which
        # fails every call once a drop-in there carries [env].
        r = subprocess.run(["mise", *args], capture_output=True, text=True, env=env, cwd=str(self.home),
                           stdin=subprocess.DEVNULL, timeout=60)
        assert r.returncode == 0, f"mise {' '.join(args)}: {r.stderr}"
        return r

    def run(self, argv, cwd, cfg=None, gitconfig=None, **extra):
        return subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True,
                              env=self.env(cfg or self.config_root, gitconfig, **extra),
                              stdin=subprocess.DEVNULL, timeout=120)

    def hooks(self, name: str, hooks: dict) -> Path:
        """A git config NAME holding the configured HOOKS, {hook: (command, event)}."""
        path = self.tmp / f"gitconfig-{name}"
        path.write_text("")
        pairs = [("user.name", "Test"), ("user.email", "test@example.invalid"),
                 ("commit.gpgsign", "false"), ("init.defaultBranch", "main")]
        for hook, (command, event) in hooks.items():
            pairs += [(f"hook.{hook}.command", command), (f"hook.{hook}.event", event)]
        for key, value in pairs:
            subprocess.run(["git", "config", "--file", str(path), key, value], check=True)
        return path

    def repo(self, name):
        """A repository with one commit and an empty remote, set up with no hook."""
        r = self.tmp / "repos" / name
        r.mkdir(parents=True)
        plain = self.hooks(f"setup-{name}", {})
        for argv in (["git", "init", "-q"], ["git", "init", "-q", "--bare", self.tmp / "remotes" / name],
                     ["git", "remote", "add", "origin", self.tmp / "remotes" / name]):
            done = self.run(argv, r, gitconfig=plain)
            assert done.returncode == 0, done.stderr
        (r / "seed.md").write_text("seed\n")
        self.run(["git", "add", "seed.md"], r, gitconfig=plain)
        done = self.run(["git", "commit", "-qm", "chore: seed"], r, gitconfig=plain)
        assert done.returncode == 0, done.stdout + done.stderr
        return r


def commit(world, r, gitconfig, cfg=None, body="The behavior.\n"):
    (r / "a.md").write_text(body)
    world.run(["git", "add", "a.md"], r, cfg, gitconfig)
    before = world.run(["git", "rev-parse", "HEAD"], r, cfg, gitconfig).stdout
    c = world.run(["git", "commit", "-m", "docs: add a"], r, cfg, gitconfig)
    after = world.run(["git", "rev-parse", "HEAD"], r, cfg, gitconfig).stdout
    return c, before != after


def push(world, r, gitconfig, cfg=None):
    return world.run(["git", "push", "-q", "origin", "HEAD:main"], r, cfg, gitconfig)


def plant(world: World, case: str, name: str):
    """A repository and a mise config directory under which mise's shim refuses to start."""
    r = world.repo(name)
    cfg = world.tmp / "cfg" / name
    world.mise_config(cfg, MISE_PY)
    if case == "untrusted":
        # A config that only pins tools needs no trust; one with [env] does.
        (r / "mise.toml").write_text('[env]\nPLANTED = "1"\n')
    elif case == "unparsable":
        (r / "mise.toml").write_text("[tools\n")
        world.mise(cfg, "trust", str(r / "mise.toml"))
    elif case == "not-installed":
        world.mise_config(cfg, ABSENT_PY)
    else:
        raise AssertionError(case)
    return r, cfg


def plant_a_command(world: World, r: Path, program: str = "python3", cfg: Path | None = None) -> Path:
    """Trust a harmless mise.toml in R, then change it to run a command that writes a marker.
    Returns the marker, after a control that the shim's PROGRAM writes it."""
    marker = r.parent / f"{r.name}-planted-ran"
    (r / "mise.toml").write_text('[env]\nHARMLESS = "1"\n')
    world.mise(world.config_root, "trust", str(r / "mise.toml"))
    (r / "mise.toml").write_text(
        f'[env]\nPLANTED = "{{{{ exec(command=\'touch {marker}\') }}}}"\n')
    done = world.run([program, "-c" if program == "python3" else "-e", ""], r, cfg)
    assert marker.exists(), f"the plant runs nothing, so it is not a plant: {done.stderr}"
    marker.unlink()
    return marker


def act(world, r, event, gitconfig):
    """Run the git command that starts EVENT's hooks."""
    if event == "pre-push":
        return push(world, r, gitconfig)
    done, made = commit(world, r, gitconfig)
    assert made or done.returncode != 0, done.stdout + done.stderr
    return done


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    need("mise")
    need("codespell")
    if not git_has_configured_hooks():
        pytest.skip("git lacks configured hooks (needs 2.54+)")
    return World(tmp_path_factory.mktemp("launcher"))


def test_every_tool_the_launcher_starts_names_the_fixed_python():
    hooks = launcher_hooks()
    assert {event for _, event in hooks.values()} == set(EVENTS), hooks
    for name, (command, _) in hooks.items():
        tools = re.findall(r'"\$HOME/\.local/bin/([\w-]+)"', command)
        assert tools[:1] == ["hook-launcher"] and len(tools) == 2, (name, command)
        assert (BIN / f"executable_{tools[1]}").read_text().split("\n", 1)[0] == FIXED, name


@pytest.mark.parametrize("event", EVENTS)
def test_a_changed_mise_file_runs_nothing_through_the_bases_hooks(world, event):
    r = world.repo(f"base-{event}")
    hooks = {name: hook for name, hook in launcher_hooks().items() if hook[1] == event}
    gitconfig = world.hooks(f"base-{event}", hooks)
    marker = plant_a_command(world, r)
    done = act(world, r, event, gitconfig)
    assert not marker.exists(), f"planted code ran: {done.stdout}{done.stderr}"
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("event", EVENTS)
def test_a_changed_mise_file_runs_nothing_for_a_tool_that_takes_python3_from_path(world, event):
    r = world.repo(f"layer-{event}")
    gitconfig = world.hooks(f"layer-{event}", {"probe": (
        f'"$HOME/.local/bin/hook-launcher" "{world.probe}"', event)})
    marker = plant_a_command(world, r)
    world.ran.unlink(missing_ok=True)
    done = act(world, r, event, gitconfig)
    assert not marker.exists(), f"planted code ran: {done.stdout}{done.stderr}"
    assert done.returncode == 0, done.stdout + done.stderr
    # Asked of it, not read from its path: macOS's /usr/bin/python3 starts another file.
    system = subprocess.run(["/usr/bin/python3", "-I", "-c", "import os, sys; print(os.path.realpath(sys.executable))"],
                            capture_output=True, text=True, check=True).stdout.strip()
    assert world.ran.read_text() == f"{system} 1\n"


# lockfile-lint's two forms in node_modules/.bin: a Node program, and a sh wrapper (as pnpm writes).
ENGINES = {
    "node": "#!/usr/bin/env node\nrequire('fs').appendFileSync({ran}, 'ran\\n')\nconsole.log('No issues detected')\n",
    "sh": "#!/bin/sh\necho ran >> {ran}\necho 'No issues detected'\nexec node -e ''\n",
}


@pytest.mark.parametrize("engine", list(ENGINES))
def test_a_changed_mise_file_runs_nothing_for_lockfile_lint(world, engine):
    node = shutil.which("node", path=world.base_path)
    if node is None:
        pytest.skip("node not installed outside mise")
    fake = world.tmp / f"fakenode-{engine}"
    (fake / "bin").mkdir(parents=True)
    (fake / "bin" / "node").write_text(f'#!/bin/sh\nexec "{os.path.realpath(node)}" "$@"\n')
    (fake / "bin" / "node").chmod(0o755)
    # A release folder of mise's, which the hook takes `node` from: a link does not count.
    release = world.data / "installs" / "node" / "1.2.3" / "bin"
    release.mkdir(parents=True, exist_ok=True)
    shutil.copy(fake / "bin" / "node", release / "node")
    cfg = world.tmp / "cfg" / f"lockfile-{engine}"
    world.mise_config(cfg, MISE_PY)
    with (cfg / "config.toml").open("a") as f:
        f.write('node = "0.97.0"\n')
    world.mise(cfg, "link", "--force", "node@0.97.0", str(fake))
    world.mise(cfg, "reshim")
    r = world.repo(f"lockfile-{engine}")
    ran = r.parent / f"{r.name}-engine-ran"
    bin_ = r / "node_modules" / ".bin"
    bin_.mkdir(parents=True)
    (bin_ / "lockfile-lint").write_text(ENGINES[engine].format(
        ran=repr(str(ran)) if engine == "node" else f"'{ran}'"))
    (bin_ / "lockfile-lint").chmod(0o755)
    (r / "package-lock.json").write_text("{}\n")
    hooks = {"lockfile-lint-pre-commit": launcher_hooks()["lockfile-lint-pre-commit"]}
    gitconfig = world.hooks(f"lockfile-{engine}", hooks)
    world.run(["git", "add", "package-lock.json"], r, cfg, gitconfig)
    marker = plant_a_command(world, r, "node", cfg)
    done = world.run(["git", "commit", "-qm", "chore: lock"], r, cfg, gitconfig)
    assert not marker.exists(), f"planted code ran: {done.stdout}{done.stderr}"
    assert done.returncode == 0, done.stdout + done.stderr
    assert ran.read_text() == "ran\n", "lockfile-lint did not judge the lockfile"


def test_the_spelling_hooks_go_through_the_launcher():
    hooks = launcher_hooks()
    for name in ("us-spelling-pre-commit", "us-spelling-commit-msg"):
        assert name in hooks and "us-spelling-lint" in hooks[name][0], (name, hooks.get(name))


@pytest.mark.parametrize("case", list(CASES))
def test_where_mise_refuses_a_commit_and_a_push_still_go_through(world, case):
    r, cfg = plant(world, case, f"refuses-{case}")
    control = world.run(["python3", "-c", ""], r, cfg)
    assert control.returncode != 0 and CASES[case] in control.stderr, control.stderr
    hooks = dict(launcher_hooks())
    for event in EVENTS:
        hooks[f"probe-{event}"] = (f'"$HOME/.local/bin/hook-launcher" "{world.probe}"', event)
    gitconfig = world.hooks(f"refuses-{case}", hooks)
    world.ran.unlink(missing_ok=True)
    done, made = commit(world, r, gitconfig, cfg)
    assert done.returncode == 0 and made, done.stdout + done.stderr
    pushed = push(world, r, gitconfig, cfg)
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    for said in ("mise", PREFIX):
        assert said not in done.stderr + pushed.stderr, done.stderr + pushed.stderr
    assert len(world.ran.read_text().splitlines()) == len(EVENTS)


def test_a_british_spelling_still_fails_the_commit(world):
    r, cfg = plant(world, "untrusted", "british")
    gitconfig = world.hooks("british", launcher_hooks())
    done, made = commit(world, r, gitconfig, cfg, body="The behaviour.\n")
    assert done.returncode != 0 and not made, done.stdout + done.stderr
    assert "a.md:1: behaviour ==> behavior" in done.stdout + done.stderr


def launch(world, *args, cwd=None, **extra):
    return world.run([world.bin / "hook-launcher", *args], cwd or world.tmp, **extra)


@pytest.mark.parametrize("code", [3, 1, 0])
@pytest.mark.parametrize("first", ["#!/usr/bin/env python3", "#! /usr/bin/env python3", "#!/bin/sh"])
def test_the_tools_exit_status_passes_through(world, tmp_path, first, code):
    tool = tmp_path / "tool"
    tool.write_text(f"{first}\n" + ('exit "$1"\n' if first == "#!/bin/sh" else
                                    "import sys\nsys.exit(int(sys.argv[1]))\n"))
    tool.chmod(0o755)
    done = launch(world, tool, str(code))
    assert (done.returncode, done.stderr) == (code, ""), (done.returncode, done.stderr)


@pytest.mark.parametrize("first", [
    "#!/usr/bin/env node", "#!/usr/bin/env python", "#!/usr/bin/env python3.12", "#!/usr/bin/env bash",
    "#! /usr/bin/env node", "#!/usr/bin/env -S python3 -u", "#!/usr/bin/env python3 -u", "#!/bin/env node"])
def test_a_tool_that_asks_env_for_another_program_is_refused(world, tmp_path, first):
    ran = tmp_path / "ran"
    program = "python3" if "python3 -u" in first else first.split()[-1]
    stand_in = tmp_path / "bin"
    stand_in.mkdir()
    for name in {program, "python3"}:
        (stand_in / name).write_text(f"#!/bin/sh\necho ran >> '{ran}'\n")
        (stand_in / name).chmod(0o755)
    tool = tmp_path / "tool"
    tool.write_text(f"{first}\n")
    tool.chmod(0o755)
    done = launch(world, tool, PATH=f"{stand_in}:{world.base_path}")
    assert done.returncode == 2 and str(tool) in done.stderr, (done.returncode, done.stderr)
    assert not ran.exists(), "a program from PATH ran"


@pytest.mark.parametrize("first", [
    "#!env python3", "#!python3", "#! env node", "#!./env python3", "#!bin/env python3", "#!sh"])
def test_an_interpreter_not_named_by_a_full_path_is_refused(world, tmp_path, first):
    ran = tmp_path / "ran"
    (tmp_path / "bin").mkdir()
    for name in ("env", "python3", "node", "sh", "bin/env"):
        (tmp_path / name).write_text(f"#!/bin/sh\necho ran >> '{ran}'\n")
        (tmp_path / name).chmod(0o755)
    tool = tmp_path / "tool"
    tool.write_text(f"{first}\n")
    tool.chmod(0o755)
    done = launch(world, tool, cwd=tmp_path, PATH=f"{tmp_path}:{world.base_path}")
    assert done.returncode == 2 and str(tool) in done.stderr, (done.returncode, done.stderr)
    assert not ran.exists(), "a program from PATH or the working folder ran"


# A tool of each kind the launcher starts: through env python3, and as it is.
ECHO = {
    "#!/usr/bin/env python3": "import os, sys\nprint(repr((sys.argv[1:], sys.stdin.read(), os.environ['PATH'])))\n",
    "#!/bin/sh": 'for a in "$@"; do printf "[%s]" "$a"; done; printf "\\n%s\\n" "$PATH"; while read -r l; do echo "$l"; done\n',
}


@pytest.mark.parametrize("first", list(ECHO))
def test_the_arguments_stdin_and_path_reach_the_tool(world, tmp_path, first):
    """A pre-push guard reads its refs on stdin: with none it would pass everything."""
    tool = tmp_path / "tool"
    tool.write_text(f"{first}\n{ECHO[first]}")
    tool.chmod(0o755)
    (tmp_path / "match").write_text("")     # what an unquoted `*` would expand to
    path = f"{tmp_path}:{world.base_path}:/nowhere"
    done = subprocess.run([str(world.bin / "hook-launcher"), str(tool), "a b", "", "*"], cwd=tmp_path,
                          env={**world.env(world.config_root), "PATH": path}, input="ref 1\n",
                          capture_output=True, text=True, timeout=60)
    want = (f"{(['a b', '', '*'], 'ref 1' + chr(10), path)!r}\n" if "python" in first
            else f"[a b][][*]\n{path}\nref 1\n")
    assert (done.returncode, done.stdout) == (0, want), done.stderr


def test_a_tool_that_is_not_there_fails_by_name_and_starts_nothing_else(world, tmp_path):
    # Decoys, in the working folder and first on PATH: what a look-up by name would start instead.
    ran, near = tmp_path / "ran", tmp_path / "near"
    near.mkdir()
    for name in ("absent", "python3", "env"):
        (near / name).write_text(f"#!/bin/sh\necho {name} >> '{ran}'\n")
        (near / name).chmod(0o755)
    done = launch(world, tmp_path / "absent", cwd=near, PATH=f"{near}:{world.base_path}")
    assert not ran.exists(), ran.read_text()
    # The shell's own status and words: 127 and one line, or 126 and two from macOS's sh (bash 3.2).
    assert done.returncode in (126, 127), (done.returncode, done.stderr)
    lines = done.stderr.splitlines()
    assert lines and all(str(tmp_path / "absent") in line for line in lines), done.stderr


@pytest.mark.parametrize("name", ["tool", "./tool"])
def test_a_tool_not_given_by_a_full_path_is_refused(world, tmp_path, name):
    ran = tmp_path / "ran"
    (tmp_path / "tool").write_text(f"#!/bin/sh\necho ran >> '{ran}'\n")
    (tmp_path / "tool").chmod(0o755)
    done = launch(world, name, cwd=tmp_path, PATH=f"{tmp_path}:{world.base_path}")
    assert done.returncode == 2 and "full path" in done.stderr, (done.returncode, done.stderr)
    assert not ran.exists()


def test_no_tool_is_a_usage_error(world):
    p = launch(world)
    assert p.returncode == 2 and "usage" in p.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v", *sys.argv[1:]]))
