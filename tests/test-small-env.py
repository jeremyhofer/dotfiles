#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for tests/small_env.py, the environment every suite runs in.

A FAILURE HERE PRINTS VARIABLE NAMES ONLY, never a value: a broken builder hands the probe the whole
environment of whoever runs this suite. So the probe writes names, and each assertion is on sets of
names or on a boolean worked out beforehand; no assertion holds an environment mapping, and pytest
runs with --tb=short, which prints no argument of a frame. Every caller environment is made up here.

Run: python3 tests/apply-suites.py run suite-small-env
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE / "small_env.py"
sys.path.insert(0, str(HERE))
import small_env  # noqa: E402

MADE_UP = "ZZ_SMALL_ENV_MADE_UP"
ASKED = "ZZ_SMALL_ENV_ASKED"
FROM_MISE = "ZZ_SMALL_ENV_FROM_MISE"

# For a child that imports from tests/: without it the child looks for bytecode in the checkout, where it may
# write it, and where it reads what an earlier run left.
BYTECODE = {k: os.environ[k] for k in ("PYTHONPYCACHEPREFIX",) if k in os.environ}

# Writes what the command it stands for was given: the names, its HOME, and a few values this file
# made up or the builder sets.
PROBE = """\
import json, os, sys
shown = ("TERM", "UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "MISE_NO_ENV", "MISE_CEILING_PATHS")
home = os.environ.get("HOME", "")
json.dump({"names": sorted(os.environ), "home": home, "empty": os.path.isdir(home) and not os.listdir(home),
           "set": {k: os.environ.get(k) for k in shown}}, open(sys.argv[1], "w"))
open(os.path.join(home, "left-behind"), "w").close()
os.mkdir(os.path.join(home, "shut"))
open(os.path.join(home, "shut", "f"), "w").close()
os.chmod(os.path.join(home, "shut"), 0o500)
sys.exit(int(sys.argv[2]))
"""


def caller(tmp_path, **extra):
    home = tmp_path / "real-home"
    home.mkdir(exist_ok=True)
    env = {"PATH": os.environ["PATH"], "TMPDIR": str(tmp_path), "HOME": str(home), "LANG": "C",
           "LC_ALL": "C", MADE_UP: "made-up-value", ASKED: "made-up-asked"}
    env.update(extra)
    return env


def through(tmp_path, env, *options, rc=0):
    out = tmp_path / "probe.json"
    done = subprocess.run([sys.executable, str(TOOL), *options, "--", sys.executable, "-c", PROBE,
                           str(out), str(rc)], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == rc, done.stderr
    return json.loads(out.read_text())


def test_only_named_variables_reach_the_command(tmp_path):
    env = caller(tmp_path, FORCE_COLOR="0", ZZ_OTHER="made-up", XDG_CONFIG_HOME=str(tmp_path / "x"),
                 USER="u", SANDBOX_RUNTIME="1", DOTFILES_SUITE_WORKERS="2", SUITE_CPU_DIR=str(tmp_path))
    names = set(through(tmp_path, env)["names"])
    # Python itself sets LC_CTYPE under a C locale.
    names.discard("LC_CTYPE")
    names.discard("__CF_USER_TEXT_ENCODING")  # macOS adds it to every process
    want = {"PATH", "TMPDIR", "HOME", "LANG", "LC_ALL", "USER", "SANDBOX_RUNTIME",
            "DOTFILES_SUITE_WORKERS", "SUITE_CPU_DIR", "FORCE_COLOR", "TERM", "UV_CACHE_DIR",
            "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE", "MISE_NO_ENV", "MISE_CEILING_PATHS", "MISE_OFFLINE",
            "MISE_AUTO_INSTALL", "MISE_EXEC_AUTO_INSTALL", "MISE_NOT_FOUND_AUTO_INSTALL", "TMPPREFIX",
            "NX_SKIP_NATIVE_FILE_CACHE"}
    assert sorted(names - want) == []
    assert sorted(want - names) == []


def test_an_asked_name_reaches_the_command_and_no_other(tmp_path):
    names = through(tmp_path, caller(tmp_path), "--ask", ASKED, "--ask", "ZZ_SMALL_ENV_UNSET")["names"]
    assert (ASKED in names, MADE_UP in names, "ZZ_SMALL_ENV_UNSET" in names) == (True, False, False)


def test_the_set_values(tmp_path):
    env = caller(tmp_path)
    got = through(tmp_path, env)["set"]
    real = env["HOME"]
    assert got["TERM"] == "dumb"
    assert got["MISE_NO_ENV"] == "1"
    assert got["UV_OFFLINE"] == "1"
    assert got["UV_CACHE_DIR"] == os.path.join(real, ".cache", "uv")
    assert got["UV_PYTHON_INSTALL_DIR"] == os.path.join(real, ".local", "share", "uv", "python")
    assert got["MISE_CEILING_PATHS"].split(os.pathsep) == [real, str(HERE.parent.parent)]
    got = through(tmp_path, caller(tmp_path, UV_OFFLINE="0", UV_CACHE_DIR=str(tmp_path / "uvc"),
                                   XDG_DATA_HOME=str(tmp_path / "data")))["set"]
    assert got["UV_OFFLINE"] == "0"
    assert got["UV_CACHE_DIR"] == str(tmp_path / "uvc")
    assert got["UV_PYTHON_INSTALL_DIR"] == str(tmp_path / "data" / "uv" / "python")


@pytest.mark.parametrize("rc", [0, 3])
def test_the_home_is_new_and_removed_however_the_command_ends(tmp_path, rc):
    env = caller(tmp_path)
    got = through(tmp_path, env, rc=rc)
    assert got["home"] != env["HOME"]
    assert Path(got["home"]).parent == tmp_path
    assert got["empty"]
    assert not os.path.exists(got["home"])


def test_the_home_is_removed_when_the_step_is_signalled(tmp_path):
    ready = tmp_path / "ready"
    code = "import os,sys,time; open(sys.argv[1],'w').write(os.environ['HOME']); os.rename(sys.argv[1], sys.argv[1]+'.ok'); time.sleep(60)"
    p = subprocess.Popen([sys.executable, str(TOOL), "--", sys.executable, "-c", code, str(ready)],
                         env=caller(tmp_path))
    try:
        end = time.monotonic() + 30
        while not Path(str(ready) + ".ok").exists() and time.monotonic() < end:
            time.sleep(0.02)
        home = Path(str(ready) + ".ok").read_text()
        p.send_signal(signal.SIGTERM)
        assert p.wait(30) == 128 + signal.SIGTERM
        assert not os.path.exists(home)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


@pytest.mark.parametrize("name", ["SOPS_AGE_KEY_FILE", "ZZ_API_TOKEN", "ZZ_CLIENT_SECRET", "ZZ_PASSWORD",
                                  "SSH_AUTH_SOCK", "HTTPS_PROXY", "MISE_NO_ENV", "TMPPREFIX", "UV_INDEX_URL",
                                  "UV_CONFIG_FILE", "not-a-name", "SSHPASS", "PGPASS", "PGPASSFILE",
                                  "SMTP_PASS", "DB_PASS", "REDIS_URL", "MONGODB_URI", "DB_URL", "JWT", "BEARER",
                                  "MASTERKEY", "OP_SESSION_madeup",
                                  "MYSQL_PWD", "DATABASE_URL", "BW_SESSION", "PRIVATEKEY"])
def test_a_name_that_cannot_be_asked_for_is_refused(tmp_path, name):
    ran = tmp_path / "ran"
    done = subprocess.run([sys.executable, str(TOOL), "--ask", name, "--", sys.executable, "-c",
                           "import sys; open(sys.argv[1],'w')", str(ran)],
                          env=caller(tmp_path, **{name: "made-up-value"}), capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 2
    assert name in done.stderr
    assert "made-up-value" not in done.stderr
    assert not ran.exists()
    with pytest.raises(small_env.Refused):
        small_env.build({name: "made-up-value"}, tmp_path, [name])


def test_the_sops_key_file_never_reaches_a_command(tmp_path):
    names = through(tmp_path, caller(tmp_path, SOPS_AGE_KEY_FILE=str(tmp_path / "no-key")))["names"]
    assert "SOPS_AGE_KEY_FILE" not in names


@pytest.mark.skipif(shutil.which("mise") is None, reason="mise is not installed")
def test_a_variable_mise_would_add_does_not_reach_a_program_started_through_it(tmp_path):
    """A fixture's mise config sets a variable. The control, mise run without the step's settings,
    hands it on; through the step, a program mise starts does not have it."""
    world = tmp_path / "mise-world"
    dirs = {f"MISE_{d}_DIR": str(world / d.lower()) for d in
            ("CONFIG", "DATA", "STATE", "CACHE", "SYSTEM_CONFIG", "SYSTEM_DATA", "TMP")}
    for d in dirs.values():
        os.makedirs(d)
    Path(dirs["MISE_CONFIG_DIR"], "config.toml").write_text(f'[env]\n{FROM_MISE} = "made-up-from-mise"\n')
    env = caller(tmp_path, MISE_OFFLINE="1", **dirs)
    say = f"import os; print(int({FROM_MISE!r} in os.environ))"
    command = [shutil.which("mise"), "exec", "--", sys.executable, "-c", say]
    control = subprocess.run(command, env=env, cwd=str(world), capture_output=True, text=True, timeout=60)
    assert control.returncode == 0, control.stderr
    assert control.stdout.strip() == "1", "the fixture's mise config sets nothing, so this test proves nothing"
    # The fixture's mise folders are asked for, as they would not otherwise reach the command.
    options = [x for name in dirs for x in ("--ask", name)]
    done = subprocess.run([sys.executable, str(TOOL), *options, "--", *command], env=env, cwd=str(world),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "0"


def test_zsh_writes_its_here_documents_under_tmpdir(tmp_path):
    env = caller(tmp_path, TMPPREFIX=str(tmp_path / "elsewhere" / "zsh"))
    got = small_env.build(env, tmp_path)
    assert got["TMPPREFIX"] == os.path.join(str(tmp_path), "zsh")
    del env["TMPDIR"]
    assert "TMPPREFIX" not in small_env.build(env, tmp_path)


def test_every_suite_keeps_no_copy_of_nx_s_compiled_file(tmp_path):
    for env in (caller(tmp_path), caller(tmp_path, NX_SKIP_NATIVE_FILE_CACHE="false")):
        given = small_env.build(env, tmp_path).get("NX_SKIP_NATIVE_FILE_CACHE")
        assert given == "true"


def test_only_the_known_locale_names_pass(tmp_path):
    locale = ["LC_" + n for n in ("ALL", "ADDRESS", "COLLATE", "CTYPE", "IDENTIFICATION", "MEASUREMENT",
                                  "MESSAGES", "MONETARY", "NAME", "NUMERIC", "PAPER", "TELEPHONE", "TIME")]
    env = caller(tmp_path, LC_API_TOKEN="made-up", LC_ZZ_OTHER="made-up", **{n: "C" for n in locale})
    names = small_env.build(env, tmp_path).keys()
    assert sorted(n for n in names if n.startswith("LC_")) == sorted(locale)


# --- what the map asks for -----------------------------------------------------------------------

def asked_in_the_map():
    """{suite file: names} from the `env` lines of tests/coverage.map."""
    out = {}
    for line in (HERE / "coverage.map").read_text().splitlines():
        words = line.split("#")[0].split()
        if words[:1] == ["env"]:
            out.setdefault(words[1], set()).update(words[2:])
    return out


def test_only_the_suites_that_judge_the_home_folder_get_it():
    asks = asked_in_the_map()
    assert sorted(s for s, names in asks.items() if "HOME" in names) == [
        "test-mise-installed.py", "test-mise-strict.py", "test-wt-fetch-base.sh"]
    assert asks["test-worktrees-subvolume.py"] == {"WORKTREES_SUBVOLUME_TEST_ROOT"}
    assert asks["test-fleet-canonicals.py"] == {"FLEET_SUITE_LIVE_STATE"}
    assert asks["test-zshrc-omz-cache.py"] == {"ZSHRC_SUITE_OMZ_FILE"}


PATH_NAMES = [("WORKTREES_SUBVOLUME_TEST_ROOT", "XDG_CACHE_HOME", ".cache", ""),
              ("FLEET_SUITE_LIVE_STATE", "XDG_STATE_HOME", ".local/state", "fleet-canonicals"),
              ("ZSHRC_SUITE_OMZ_FILE", "", "", ".oh-my-zsh/oh-my-zsh.sh")]


@pytest.mark.parametrize("name,xdg,under_home,leaf", PATH_NAMES)
def test_an_asked_path_is_worked_out_where_the_caller_holds_none(tmp_path, name, xdg, under_home, leaf):
    env = caller(tmp_path)
    home = Path(env["HOME"])
    assert name not in small_env.build(env, tmp_path)
    assert small_env.build(env, tmp_path, [name])[name] == str(home / under_home / leaf)
    if xdg:
        env[xdg] = str(tmp_path / "xdg")
        assert small_env.build(env, tmp_path, [name])[name] == str(tmp_path / "xdg" / leaf)
    env[name] = str(tmp_path / "named")
    assert small_env.build(env, tmp_path, [name])[name] == str(tmp_path / "named")


@pytest.mark.parametrize("suite,case,name,needs", [
    ("test-zshrc-omz-cache.py", "installed", "ZSHRC_SUITE_OMZ_FILE", ("chezmoi", "zsh")),
    ("test-worktrees-subvolume.py", "absent_is_created", "WORKTREES_SUBVOLUME_TEST_ROOT", ("btrfs",))])
def test_a_suite_that_skips_for_an_asked_path_names_it(suite, case, name, needs):
    if any(shutil.which(t) is None for t in needs) or (needs == ("btrfs",) and sys.platform != "linux"):
        pytest.skip("this machine lacks what the case needs, and it skips for that first")
    env = {k: os.environ[k] for k in ("PATH", "TMPDIR", "HOME", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                                      "UV_OFFLINE") if k in os.environ} | BYTECODE
    env[name] = "/nonexistent/for-this-case"
    done = subprocess.run(["uv", "run", "--script", str(HERE / suite), "-k", case], env=env,
                          capture_output=True, text=True, timeout=120)
    said = done.stdout + done.stderr
    assert (done.returncode, "skipped" in said, name in said) == (0, True, True), said[-600:]


@pytest.mark.parametrize("command,needs", [
    (["uv", "run", "--script", "test-mise-installed.py"], ()),
    (["uv", "run", "--script", "test-mise-strict.py", "-k", "settings_are_strict"], ()),
    (["sh", "test-wt-fetch-base.sh", "--only-if-plugin"], ("wt", "chezmoi"))])
def test_a_suite_that_skips_for_want_of_the_home_names_it(tmp_path, command, needs):
    if any(shutil.which(t) is None for t in needs):
        pytest.skip("this machine lacks what the suite needs, and it skips for that first")
    env = {k: os.environ[k] for k in ("PATH", "TMPDIR", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
                                      "UV_OFFLINE") if k in os.environ} | BYTECODE
    env["HOME"] = str(tmp_path)
    done = subprocess.run(command, cwd=HERE, env=env, capture_output=True, text=True, timeout=300)
    said = [line for line in done.stdout.splitlines() if "SKIP" in line]
    assert (done.returncode, any("HOME" in line for line in said)) == (0, True), (
        done.stdout + done.stderr)[-600:]


# --- a package mirror -------------------------------------------------------------------------
# A mirror here is a local folder, so nothing reaches a network. Its address is a made-up path (or
# host) that no output may hold, so each assertion on it is a boolean worked out beforehand.

PACKAGE = "zzmirroronly"


def mirror(tmp_path):
    """A local package index holding one made-up package, and the folder of its files."""
    files = tmp_path / "zz-secret-mirror" / "files"
    simple = tmp_path / "zz-secret-mirror" / "simple" / PACKAGE
    files.mkdir(parents=True)
    simple.mkdir(parents=True)
    wheel = PACKAGE + "-1.0-py3-none-any.whl"
    info = PACKAGE + "-1.0.dist-info/"
    with zipfile.ZipFile(files / wheel, "w") as z:
        z.writestr(PACKAGE + "/__init__.py", "")
        z.writestr(info + "METADATA", "Metadata-Version: 2.1\nName: %s\nVersion: 1.0\n" % PACKAGE)
        z.writestr(info + "WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(info + "RECORD", "")
    (simple / "index.html").write_text('<a href="../../files/%s">%s</a>\n' % (wheel, wheel))
    return (tmp_path / "zz-secret-mirror" / "simple").as_uri(), str(files)


def fixture_tree(tmp_path, package=PACKAGE):
    """A source tree with one `uv run --script` file, which needs PACKAGE."""
    tests = tmp_path / "tree" / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    script = tests / "needs-the-mirror.py"
    script.write_text("#!/usr/bin/env -S uv run --script\n# /// script\n# requires-python = \">=3.9\"\n"
                      "# dependencies = [\"%s==1.0\"]\n# ///\nimport %s\nprint('imported')\n"
                      % (package, package))
    return script


def mirror_caller(tmp_path, **extra):
    return caller(tmp_path, UV_CACHE_DIR=str(tmp_path / "uv-cache"), UV_PYTHON_DOWNLOADS="never", **extra)


def seed(tmp_path, env):
    return subprocess.run([sys.executable, str(HERE / "seed-uv-cache.py"), "--root", str(tmp_path / "tree")],
                          env=env | BYTECODE, capture_output=True, text=True, timeout=120)


def run_offline(script, env):
    return subprocess.run([sys.executable, str(TOOL), "--", "uv", "run", "--script", str(script)],
                          env=env, capture_output=True, text=True, timeout=120)


def toml(path, url):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[[index]]\nurl = "%s"\ndefault = true\n' % url)


@pytest.mark.parametrize("how", ["home", "xdg", "UV_CONFIG_FILE", "UV_DEFAULT_INDEX", "UV_INDEX",
                                 "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"])
def test_a_mirror_seeded_for_the_caller_is_found_offline(tmp_path, how):
    url, files = mirror(tmp_path)
    env = mirror_caller(tmp_path)
    if how == "home":
        toml(Path(env["HOME"]) / ".config" / "uv" / "uv.toml", url)
    elif how == "xdg":
        env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg")
        toml(tmp_path / "xdg" / "uv" / "uv.toml", url)
    elif how == "UV_CONFIG_FILE":
        env[how] = str(tmp_path / "named.toml")
        toml(tmp_path / "named.toml", url)
    else:
        env[how] = files if how == "UV_FIND_LINKS" else url
    script = fixture_tree(tmp_path)
    seeded = seed(tmp_path, env)
    assert seeded.returncode == 0, "the fixture's mirror could not be seeded"
    # Run from another path, as a suite that copies a tool into its fixture does. uv reuses the
    # environment it made for the seeded path without looking at any index.
    elsewhere = tmp_path / "elsewhere" / script.name
    elsewhere.parent.mkdir()
    shutil.copy(script, elsewhere)
    done = run_offline(elsewhere, env)
    named = "zz-secret-mirror" in done.stdout + done.stderr
    assert (done.returncode, done.stdout.strip(), named) == (0, "imported", False)


def test_a_package_the_mirror_lacks_fails_without_naming_the_mirror(tmp_path):
    url, _files = mirror(tmp_path)
    done = run_offline(fixture_tree(tmp_path, "zznotthere"), mirror_caller(tmp_path, UV_DEFAULT_INDEX=url))
    named = "zz-secret-mirror" in done.stdout + done.stderr
    assert (done.returncode != 0, named) == (True, False)


@pytest.mark.parametrize("name", ["UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL",
                                  "UV_FIND_LINKS", "UV_PROXY_INDEX"])
def test_an_address_with_a_login_is_not_passed_and_only_its_name_is_said(tmp_path, name):
    address = "https://" + "made-up-user" + ":" + "made-up-login" + "@zz-secret-mirror.invalid/simple"
    env = caller(tmp_path, **{name: "https://plain.invalid/simple " + address})
    out = tmp_path / "probe.json"
    done = subprocess.run([sys.executable, str(TOOL), "--", sys.executable, "-c", PROBE, str(out), "0"],
                          env=env, capture_output=True, text=True, timeout=60)
    names = json.loads(out.read_text())["names"]
    said = done.stdout + done.stderr
    assert (done.returncode, name in names, name in said) == (0, False, True)
    assert ("zz-secret-mirror" in said, "made-up-login" in said, "plain.invalid" in said) == (False,) * 3


def test_a_config_file_with_a_login_is_not_passed_and_only_the_setting_is_said(tmp_path):
    address = "https://" + "made-up-user" + ":" + "made-up-login" + "@zz-secret-mirror.invalid/simple"
    env = caller(tmp_path)
    toml(Path(env["HOME"]) / ".config" / "uv" / "uv.toml", address)
    out = tmp_path / "probe.json"
    done = subprocess.run([sys.executable, str(TOOL), "--", sys.executable, "-c", PROBE, str(out), "0"],
                          env=env, capture_output=True, text=True, timeout=60)
    names = json.loads(out.read_text())["names"]
    said = done.stdout + done.stderr
    assert (done.returncode, "UV_CONFIG_FILE" in names, "UV_CONFIG_FILE" in said) == (0, False, True)
    assert ("zz-secret-mirror" in said, "made-up-login" in said, "uv.toml" in said) == (False,) * 3


@pytest.mark.parametrize("mark", ["?", "#"])
@pytest.mark.parametrize("name", ["UV_INDEX", "UV_DEFAULT_INDEX", "UV_FIND_LINKS"])
def test_an_address_with_a_query_string_or_a_fragment_is_not_passed(tmp_path, name, mark):
    address = "https://zz-secret-mirror.invalid/simple" + mark + "made-up=made-up-login"
    env = caller(tmp_path, **{name: address})
    passed, withheld = small_env.index_settings(env)
    assert (name in passed, withheld) == (False, [name])


@pytest.mark.parametrize("mark", ["?", "#"])
def test_a_config_file_with_a_query_string_or_a_fragment_is_not_passed(tmp_path, mark):
    env = caller(tmp_path)
    toml(Path(env["HOME"]) / ".config" / "uv" / "uv.toml", "https://zz.invalid/simple" + mark + "made-up=made-up-login")
    passed, withheld = small_env.index_settings(env)
    assert ("UV_CONFIG_FILE" in passed, withheld) == (False, ["UV_CONFIG_FILE"])


def test_a_cache_dir_in_the_config_file_is_the_suites_and_the_seeds(tmp_path):
    url, _files = mirror(tmp_path)
    env = mirror_caller(tmp_path)
    del env["UV_CACHE_DIR"]
    config = Path(env["HOME"]) / ".config" / "uv" / "uv.toml"
    toml(config, url)
    named = tmp_path / "named-cache"
    config.write_text('cache-dir = "%s"\n%s' % (named, config.read_text()))
    assert small_env.build(env, tmp_path)["UV_CACHE_DIR"] == str(named)
    script = fixture_tree(tmp_path)
    assert seed(tmp_path, env).returncode == 0, "the fixture's mirror could not be seeded"
    assert named.is_dir()
    elsewhere = tmp_path / "elsewhere" / script.name
    elsewhere.parent.mkdir()
    shutil.copy(script, elsewhere)
    done = run_offline(elsewhere, env)
    assert (done.returncode, done.stdout.strip()) == (0, "imported")


def test_a_failed_seed_never_prints_a_mirrors_address(tmp_path):
    """A stand-in for uv fails and names the addresses, as uv's own errors can."""
    fake = tmp_path / "bin" / "uv"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\necho \"error: Failed to fetch: $UV_DEFAULT_INDEX/x/ and "
                    "https://zz-from-a-file.invalid/simple/x/; dns error for zz-secret-mirror.invalid\" >&2\n"
                    "exit 1\n")
    fake.chmod(0o755)
    env = caller(tmp_path, UV_DEFAULT_INDEX="https://zz-secret-mirror.invalid/simple")
    env["PATH"] = str(fake.parent) + os.pathsep + env["PATH"]
    fixture_tree(tmp_path)
    done = seed(tmp_path, env)
    said = done.stdout + done.stderr
    assert (done.returncode, "UV_DEFAULT_INDEX" in said, "Failed to fetch" in said) == (1, True, True)
    assert ("zz-secret-mirror" in said, "zz-from-a-file" in said) == (False, False)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "--tb=short", "-q", *sys.argv[1:]]))
