#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for wt-bootstrap's registry token setting (~/.dotlocal/wt-bootstrap/registry-env).

Run: python3 tests/apply-suites.py run suite-wt-bootstrap-registry-env
 or: uv run --script tests/test-wt-bootstrap-registry-env.py [-k <pattern>]

The package managers are stand-ins that record their name, arguments, MISE_ENV and WHETHER the token
variable is set. The token is made up. Every environment is built here from nothing, with HOME and
every MISE_*_DIR inside the case's own directory, so a failure can show only fixture values.

The `real_*` cases run the installed mise with real shims over fake tool installs, and skip where
mise is not installed. The others use a stand-in mise.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_wt-bootstrap")
MISE = shutil.which("mise")
SYSTEM_PATH = "/usr/bin:/bin"

TOKEN = "made-up-token-value-7f3a"
HOST = "registry.example.test"
VAR = "EXAMPLE_TOKEN"
ENTRY = f"example {HOST} {VAR}\n"

# A stand-in package manager: one record line per call. $MANAGER_EXIT sets its exit status.
MANAGER = """#!/bin/sh
tok=no; [ -n "$EXAMPLE_TOKEN" ] && tok=yes
other=no; [ -n "$OTHER_TOKEN" ] && other=yes
printf '%s %s|env=%s|tok=%s|other=%s|by=%s\\n' "${{0##*/}}" "$*" "$MISE_ENV" "$tok" "$other" "{by}" >> "{log}"
printf '%s\\n' "${{NX_SKIP_NATIVE_FILE_CACHE-unset}}" >> "{log}.nx"
exit ${{MANAGER_EXIT:-0}}
"""

# A stand-in `mise -C <dir> x -- <command>`: the environment "example" gives the variable, unless
# $FAKE_MISE says otherwise.
FAKE_MISE = """#!/bin/sh
printf '%s MISE_ENV=%s\\n' "$*" "$MISE_ENV" >> "{log}"
while [ $# -gt 0 ] && [ "$1" != -- ]; do shift; done
shift
case ",$MISE_ENV," in *,example,*) [ "$FAKE_MISE" = empty ] || export EXAMPLE_TOKEN="{token}" ;; esac
[ "$FAKE_MISE" != fail ] || {{ echo "mise ERROR near {token}" >&2; exit 1; }}
exec "$@"
"""

NPM_LOCK = '{{\n  "resolved": "https://{}/api/pkg/-/pkg-1.0.0.tgz"\n}}\n'


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class Case:
    def __init__(self, tmp):
        self.tmp = tmp.resolve()
        self.home = self.tmp / "home"
        self.work = self.tmp / "work"
        self.stubs = self.tmp / "stubs"
        self.log = self.tmp / "calls"
        self.miselog = self.tmp / "mise-calls"
        self.data = self.home / ".local/share/mise"
        self.shims = self.data / "shims"
        for d in (self.home, self.work, self.stubs, self.tmp / "tmp"):
            d.mkdir(parents=True)
        self.setting = self.home / ".dotlocal/wt-bootstrap/registry-env"
        self.env = {
            "HOME": str(self.home), "TMPDIR": str(self.tmp / "tmp"),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        }

    def configure(self, text=ENTRY):
        self.setting.parent.mkdir(parents=True, exist_ok=True)
        self.setting.write_text(text)

    def lock(self, name="package-lock.json", host=HOST, text=None, sub=""):
        d = self.work / sub
        d.mkdir(exist_ok=True)
        (d / name).write_text(NPM_LOCK.format(host) if text is None else text)
        return d

    def stand_ins(self, *names, shim=True):
        """Plain managers on PATH, a stand-in mise, and (with shim=True) managers in the shim dir."""
        for n in names:
            script(self.stubs / n, MANAGER.format(by="path", log=self.log))
            if shim:
                script(self.shims / n, MANAGER.format(by="shim", log=self.log))
        script(self.stubs / "mise", FAKE_MISE.format(log=self.miselog, token=TOKEN))

    def run(self, *args, extra=None, sh=("sh",), path=None):
        env = dict(self.env, PATH=path or f"{self.stubs}:{SYSTEM_PATH}", **(extra or {}))
        p = subprocess.run([*sh, str(TOOL), *(args or ("-C", str(self.work)))],
                           env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        leaked = TOKEN in p.stdout + p.stderr  # no introspection of the output on failure
        assert not leaked, "the token value reached the output"
        return p.returncode, p.stderr

    def calls(self):
        text = self.log.read_text() if self.log.exists() else ""
        leaked = TOKEN in text
        assert not leaked, "the token value reached the call record"
        return text.splitlines()

    def asked(self):
        return self.miselog.read_text() if self.miselog.exists() else ""


@pytest.fixture
def case(tmp_path):
    return Case(tmp_path)


def line(cmd="npm ci --no-audit", env="", tok="no", other="no", by="path"):
    return f"{cmd}|env={env}|tok={tok}|other={other}|by={by}"


ASKED = line(env="example", tok="no", by="shim")  # a stand-in shim gets MISE_ENV, not a token
PLAIN = line()


# --- as before: no setting, no entry, or no match -------------------------------------------
@pytest.mark.parametrize("setting", [None, "", "\n# only a comment\n   \n"])
def test_without_an_entry_nothing_changes(case, setting):
    if setting is not None:
        case.configure(setting)
    case.stand_ins("npm")
    case.lock()
    assert case.run() == (0, "wt-bootstrap: npm ci --no-audit\n")
    assert case.calls() == [PLAIN]
    assert case.asked() == ""


@pytest.mark.parametrize("url", [
    f"https://{HOST}.invalid/x", f"https://not-{HOST}/x", f"https://sub.{HOST}/x",
    f"https://{HOST.replace('.', 'x')}/x", f"https://{HOST}:8080x/x", f"https://other.test/{HOST}/x",
    f"https://{HOST}",
])
def test_another_host_is_not_the_registry(case, url):
    case.configure()
    case.stand_ins("npm")
    case.lock(text=f'"resolved": "{url}"\n')
    assert case.run() == (0, "wt-bootstrap: npm ci --no-audit\n")
    assert case.calls() == [PLAIN]


# --- npm sends no audit request, on either route -------------------------------------------------
# An audit sends the names of the installed packages to the registry.
def test_npm_is_told_not_to_audit_on_the_plain_route(case):
    case.stand_ins("npm")
    case.lock()
    case.run()
    assert case.calls() == [line("npm ci --no-audit")]


def test_npm_is_told_not_to_audit_on_the_token_route(case):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    case.run()
    assert case.calls() == [line("npm ci --no-audit", env="example", by="shim")]


# --- each install is judged by its own lockfile ----------------------------------------------
MANAGERS = [
    ("package-lock.json", "npm ci --no-audit"),
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
    ("yarn.lock", "yarn install --immutable"),
    ("bun.lock", "bun install --frozen-lockfile"),
    ("uv.lock", "uv sync --frozen"),
]


@pytest.mark.parametrize("lockfile,cmd", MANAGERS)
@pytest.mark.parametrize("url", [f"https://{HOST}/x", f"https://{HOST}:8443/x"])
def test_a_match_installs_through_the_shim_with_the_environment(case, lockfile, cmd, url):
    case.configure(f"# comment\n\n  example   {HOST}\t{VAR}  # trailing\n")
    case.stand_ins(cmd.split()[0])
    case.lock(lockfile, text=f'one "https://other.test/a" two "{url}"\n')
    rc, err = case.run()
    assert (rc, err) == (0, f"wt-bootstrap: {cmd} with mise environment example\n")
    assert case.calls() == [line(cmd, env="example", by="shim")]


# Without the variable, Nx's post-install script leaves a copy of its compiled file in /tmp.
@pytest.mark.parametrize("lockfile,cmd", MANAGERS)
def test_an_install_through_the_shim_is_told_to_keep_no_copy_of_nx(case, lockfile, cmd):
    case.configure()
    case.stand_ins(cmd.split()[0])
    case.lock(lockfile, text=f'"https://{HOST}/x"\n')
    case.run(extra={"NX_SKIP_NATIVE_FILE_CACHE": "false"})
    assert case.calls() == [line(cmd, env="example", by="shim")]
    assert Path(f"{case.log}.nx").read_text().splitlines() == ["true"]


def test_only_the_matching_install_gets_the_environment(case):
    case.configure()
    case.stand_ins("npm", "uv", "pnpm")
    case.lock()
    case.lock("uv.lock", host="other.test")
    case.lock("pnpm-lock.yaml", host="other.test", sub="nested")
    rc, _ = case.run("-C", str(case.work), "-C", str(case.work / "nested"))
    assert rc == 0
    assert case.calls() == [ASKED, line("uv sync --frozen"), line("pnpm install --frozen-lockfile")]


def test_the_shrinkwrap_file_is_the_one_npm_uses(case):
    case.configure()
    case.stand_ins("npm")
    case.lock(host="other.test")
    case.lock("npm-shrinkwrap.json")
    assert case.run()[0] == 0
    assert case.calls() == [ASKED]


def test_a_binary_bun_lockfile_is_said_and_installs_as_before(case):
    case.configure()
    case.stand_ins("bun")
    case.lock("bun.lockb")
    rc, err = case.run()
    assert rc == 0 and "bun.lockb is binary" in err and "no mise environment is asked" in err, err
    assert case.calls() == [line("bun install --frozen-lockfile")]


@pytest.mark.parametrize("before,after", [
    ("second", "second,example"), ("example", "example"), ("a,example,b", "a,example,b"),
])
def test_the_callers_environments_are_kept(case, before, after):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    assert case.run(extra={"MISE_ENV": before})[0] == 0
    assert case.calls() == [line(env=after, by="shim")]
    assert f"MISE_ENV={after}" in case.asked()


def test_dotfiles_mise_shims_is_preferred_when_it_is_a_directory(case):
    case.configure()
    case.stand_ins("npm", shim=False)
    case.lock()
    script(case.tmp / "other-shims/npm", MANAGER.format(by="named", log=case.log))
    assert case.run(extra={"DOTFILES_MISE_SHIMS": str(case.tmp / "other-shims")})[0] == 0
    assert case.calls() == [line(env="example", by="named")]


def test_mise_data_dir_names_the_shims(case):
    case.configure()
    case.stand_ins("npm", shim=False)
    case.lock()
    script(case.tmp / "data/shims/npm", MANAGER.format(by="data", log=case.log))
    extra = {"MISE_DATA_DIR": str(case.tmp / "data"), "DOTFILES_MISE_SHIMS": str(case.tmp / "none")}
    assert case.run(extra=extra)[0] == 0
    assert case.calls() == [line(env="example", by="data")]


def test_the_setting_can_be_named_by_the_environment(case):
    case.stand_ins("npm")
    case.lock()
    other = case.tmp / "entries"
    other.write_text(ENTRY)
    assert case.run(extra={"WT_BOOTSTRAP_REGISTRY_ENV": str(other)})[0] == 0
    assert case.calls() == [ASKED]


# --- refusals: nothing installs ----------------------------------------------------------------
def test_no_shim_is_refused(case):
    case.configure()
    case.stand_ins("npm", shim=False)
    case.lock()
    rc, err = case.run()
    assert rc != 0 and "shim" in err and str(case.shims / "npm") in err, err
    assert case.calls() == []


def test_no_mise_on_path_is_refused(case):
    case.configure()
    case.stand_ins("npm")
    (case.stubs / "mise").unlink()
    (case.tmp / "bin").mkdir()
    for n in ("sh", "grep"):
        (case.tmp / "bin" / n).symlink_to(shutil.which(n, path=SYSTEM_PATH))
    case.lock()
    rc, err = case.run(path=f"{case.stubs}:{case.tmp / 'bin'}")
    assert rc != 0 and "mise not found" in err, err
    assert case.calls() == []


@pytest.mark.parametrize("answer", ["empty", "fail"])
def test_a_request_that_gives_no_value_is_refused(case, answer):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    rc, err = case.run(extra={"FAKE_MISE": answer})
    assert rc != 0, err
    for word in ("example", VAR, "config.example.toml", "npm ci --no-audit was not run"):
        assert word in err, err
    assert case.calls() == []


def test_a_callers_own_token_counts_as_granted(case):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    rc, err = case.run(extra={"FAKE_MISE": "empty", VAR: TOKEN})
    assert rc == 0, err
    assert case.calls() == [line(env="example", tok="yes", by="shim")]
    assert case.asked() == ""


def test_an_empty_token_variable_of_the_caller_does_not_count(case):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    assert case.run(extra={"FAKE_MISE": "empty", VAR: ""})[0] != 0
    assert case.calls() == []


def test_a_trace_of_the_script_does_not_hold_the_value(case):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    rc, err = case.run(extra={VAR: TOKEN}, sh=("sh", "-x"))  # run() refuses the value anywhere
    assert rc == 0 and "npm ci --no-audit" in err, "the traced run failed"


def test_a_failing_install_keeps_its_own_status(case):
    case.configure()
    case.stand_ins("npm")
    case.lock()
    assert case.run(extra={"MANAGER_EXIT": "7"})[0] == 7
    assert case.calls() == [ASKED]


@pytest.mark.parametrize("bad", [
    f"example {HOST}", f"example {HOST} {VAR} more", f"ex/ample {HOST} {VAR}",
    f"a,b {HOST} {VAR}", f"-x {HOST} {VAR}", f"example reg*.test {VAR}",
    f"example https://{HOST} {VAR}", f"example {HOST} 1TOKEN", f"example {HOST} A;B",
    f"example {HOST} $(id)",
])
def test_a_malformed_line_is_refused(case, bad):
    case.configure(f"{ENTRY}{bad}\n")
    case.stand_ins("npm")
    case.lock(host="other.test")
    rc, err = case.run()
    assert rc != 0 and "line 2" in err and str(case.setting) in err, err
    assert case.calls() == []


def test_a_last_line_without_a_newline_is_read(case):
    case.configure(ENTRY.rstrip("\n"))
    case.stand_ins("npm")
    case.lock()
    assert case.run()[0] == 0
    assert case.calls() == [ASKED]


def test_a_setting_that_cannot_be_read_as_a_file_is_refused(case):
    case.setting.mkdir(parents=True)
    case.stand_ins("npm")
    case.lock()
    rc, err = case.run()
    assert rc != 0 and str(case.setting) in err, err
    assert case.calls() == []


def test_two_environments_for_one_lockfile_are_refused(case):
    case.configure(f"{ENTRY}second other.test OTHER_TOKEN\n")
    case.stand_ins("npm")
    case.lock(text=f'"https://{HOST}/a" "https://other.test/b"\n')
    rc, err = case.run()
    assert rc != 0 and "example" in err and "second" in err, err
    assert case.calls() == []


def test_two_entries_of_one_environment_both_need_their_value(case):
    case.configure(f"{ENTRY}example other.test OTHER_TOKEN\n")
    case.stand_ins("npm")
    case.lock(text=f'"https://{HOST}/a" "https://other.test/b"\n')
    rc, err = case.run()
    assert rc != 0 and "OTHER_TOKEN" in err, err
    assert case.calls() == []


# --- the installed mise, real shims --------------------------------------------------------------
needs_mise = pytest.mark.skipif(MISE is None, reason="mise not installed: real shims not tested")


class Real(Case):
    def __init__(self, tmp):
        super().__init__(tmp)
        self.config = self.home / ".config/mise"
        self.state = self.home / ".local/state/mise"
        # On a Mac, mise is in no system folder. Give the run mise alone, not the folder that holds it.
        # A link, not a script: a shim leads here, and mise reads the name it was called by.
        (self.tmp / "mise-bin").mkdir()
        (self.tmp / "mise-bin/mise").symlink_to(MISE)
        self.env.update(
            PATH=f"{self.shims}:{self.tmp / 'mise-bin'}:{SYSTEM_PATH}",
            MISE_CONFIG_DIR=str(self.config), MISE_DATA_DIR=str(self.data),
            MISE_STATE_DIR=str(self.state), MISE_CACHE_DIR=str(self.home / ".cache/mise"),
            MISE_TMP_DIR=str(self.tmp / "tmp"), MISE_SYSTEM_CONFIG_DIR=str(self.tmp / "etc"),
            MISE_SYSTEM_DATA_DIR=str(self.tmp / "system"), MISE_OFFLINE="1",
        )
        for tool in ("node", "npm"):
            body = MANAGER.format(by="tool", log=self.log)
            if tool == "node":  # a program mise starts, which starts another
                body = '#!/bin/sh\nexec "$@"\n'
            script(self.data / "installs/node/1.0.0/bin" / tool, body)
        self.config.mkdir(parents=True)
        (self.config / "config.toml").write_text('[tools]\nnode = "1.0.0"\n')
        self.token_file = self.home / "token.env"
        self.token_file.write_text(f"{VAR}={TOKEN}\n")
        (self.config / "config.example.toml").write_text(f'[env]\n_.file = "{self.token_file}"\n')
        (self.config / "config.second.toml").write_text('[env]\nOTHER_TOKEN = "made-up-other"\n')
        (self.work / "mise.toml").write_text('[tools]\nnode = "1.0.0"\n')
        subprocess.run(["git", "init", "-q", str(self.work)], env=self.env, check=True)
        self.command([MISE, "reshim"])
        self.configure()
        self.lock()

    def command(self, argv, extra=None):
        p = subprocess.run(argv, env=dict(self.env, **(extra or {})), cwd=self.work,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        leaked = TOKEN in p.stdout + p.stderr  # no introspection of the output on failure
        assert not leaked, "the token value reached the output"
        return p.returncode, p.stderr

    def start(self, how, extra=None):
        run = ["sh", str(TOOL), "-C", str(self.work)]
        if how == "shim":
            run = [str(self.shims / "node"), *run]
        elif how == "mise-started":
            run = [MISE, "x", "--", *run]
        return self.command(run, extra)


@pytest.fixture
def real(tmp_path):
    return Real(tmp_path)


HOWS = ["shell", "shim", "mise-started"]
GRANTED = line(env="example", tok="yes", by="tool")


@needs_mise
@pytest.mark.parametrize("how", HOWS)
def test_real_install_gets_the_token(real, how):
    rc, err = real.start(how)
    assert rc == 0 and "npm ci --no-audit with mise environment example" in err, err
    assert real.calls() == [GRANTED]


@needs_mise
@pytest.mark.parametrize("starter", [["{shims}/node"], [MISE, "x", "--"]], ids=["shim", "exec"])
def test_real_control_a_plain_prefix_gets_no_token_inside_mise(real, starter):
    starter = [s.format(shims=real.shims) for s in starter]
    rc, err = real.command([*starter, "sh", "-c", "MISE_ENV=example npm ci"])
    assert rc == 0, err
    assert real.calls() == [line("npm ci", env="example", tok="no", by="tool")]


@needs_mise
@pytest.mark.parametrize("how", HOWS)
def test_real_callers_environment_is_kept(real, how):
    rc, err = real.start(how, {"MISE_ENV": "second"})
    assert rc == 0, err
    assert real.calls() == [line(env="second,example", tok="yes", other="yes", by="tool")]


@needs_mise
@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("content", [None, f"{VAR}=\n"], ids=["absent", "empty"])
def test_real_no_value_is_refused(real, how, content):
    real.token_file.unlink() if content is None else real.token_file.write_text(content)
    rc, err = real.start(how)
    assert rc != 0 and VAR in err and "npm ci --no-audit was not run" in err, err
    assert real.calls() == []


@needs_mise
def test_real_a_broken_token_file_is_not_quoted(real):
    """mise's own parse error quotes the line, the value with it. Only from a shell: a program that
    mise would start does not start with such a file."""
    real.token_file.write_text(f'{VAR}="{TOKEN}\n')
    rc, err = real.start("shell")
    assert rc != 0 and VAR in err and "npm ci --no-audit was not run" in err, err
    assert real.calls() == []


@needs_mise
def test_real_sandbox_like_state_and_untrusted_clone(real):
    """mise's state read-only apart from tracked-configs, and a clone nobody trusted."""
    (real.state / "tracked-configs").mkdir(parents=True, exist_ok=True)
    shutil.rmtree(real.state / "trusted-configs", ignore_errors=True)
    shutil.rmtree(real.state / "incomplete-installs", ignore_errors=True)
    real.state.chmod(0o500)
    try:
        rc, err = real.start("shell")
        assert rc == 0, err
        assert real.calls() == [GRANTED]
        assert not (real.state / "trusted-configs").exists()
    finally:
        real.state.chmod(0o700)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "--tb=short", "-p", "no:cacheprovider", *sys.argv[1:]]))
