#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for git-lockfile-lint, the global pre-commit hook that runs lockfile-lint on a staged npm
lockfile.

Run: python3 tests/apply-suites.py run suite-git-lockfile-lint
 or: uv run --script tests/test-git-lockfile-lint.py [-k <pattern>]

Every case makes real commits in a scratch HOME whose only git config is the hook entry read from
this repository's `dot_gitconfig`, run through the real hook-launcher, so what is tested is the wiring
a machine gets. lockfile-lint itself is a FAKE `node_modules/.bin/lockfile-lint` that records its
argv, its working directory, its own path and the bytes of the file `--path` names, then exits as the
test says, so the suite needs no network and no node. `node` and `fleet-decl` are stubs too. The one
run of the real lockfile-lint is a manual check recorded with the change, not part of this suite.

What is held:

* a commit staging no lockfile never runs lockfile-lint, even where it is not installed, and a path
  that only resembles a lockfile name does not count; both lockfile names do;
* lockfile-lint missing refuses, naming the devDependency to add, and the commit does not happen;
* a nested package's own node_modules is preferred, the repository root's is the fallback;
* the STAGED content is passed, not the working tree's;
* registry hosts come from the root, package and user npmrc (scoped lines too); no token, no
  credential and no other npmrc line appears in the output or the argv;
* a package's own lockfile-lint configuration (a config file, or a `lockfile-lint` key in
  package.json) gets only `--path` and `--type npm`, and runs from the package directory;
* a finding refuses the commit, and a lockfile-lint that breaks refuses it too and reads as no
  finding; each lockfile left without a verdict is named;
* `node` comes from the release folders of mise and fnm, highest first, else from the machine's own
  folders, never from PATH, and lockfile-lint's PATH takes nothing from the caller's;
* an exit 0 without lockfile-lint's line for a lockfile that passed is no verdict;
* a repository not in the fleet, one tagged upstream, and a machine with no manifest are silent; an
  unreadable manifest refuses; no node at all refuses.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "private_dot_local/bin/executable_git-lockfile-lint"
LAUNCHER = ROOT / "private_dot_local/bin/executable_hook-launcher"
GITCONFIG = ROOT / "dot_gitconfig"
HOOK = "lockfile-lint-pre-commit"

FAKE = """#!{python}
import json, os, sys
argv = sys.argv[1:]
content = None
if "--path" in argv:
    with open(argv[argv.index("--path") + 1], "rb") as f:
        content = f.read().decode()
with open(os.environ["LOCKLINT_RECORD"], "a") as out:
    out.write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "tool": os.path.abspath(__file__),
                          "content": content}}) + "\\n")
rc = int(os.environ.get("LOCKLINT_RC", "0"))
if rc:  # lockfile-lint's line for a finding
    print("Error: security issues detected!", file=sys.stderr)
else:   # and its line for a lockfile that passed
    print("No issues detected")
sys.exit(rc)
"""

# Answers per case from STUB_PROJECT_RC (the --project exit code) and STUB_TAGS (the tags value).
FLEET_DECL = """#!/bin/sh
[ "$1" = --project ] && exit "${STUB_PROJECT_RC:-0}"
[ "$2" = tags ] && { echo "${STUB_TAGS:-[internal]}"; exit 0; }
exit 1
"""


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    # The machine's own node folders are fixed paths, so the copy names folders of the fixture's.
    machine = tuple(str(tmp_path / name) for name in ("brew", "machine", "usr"))
    text = TOOL.read_text()
    fixed = 'MACHINE_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")'
    assert fixed in text or "MACHINE_FOLDERS" not in text, "the tool no longer names the machine's folders as this suite replaces them"
    (bindir / "git-lockfile-lint").write_text(text.replace(fixed, f"MACHINE_FOLDERS = {machine!r}"))
    stand_in_node(tmp_path / "machine/node", "machine")
    shutil.copy(LAUNCHER, bindir / "hook-launcher")
    for f in bindir.iterdir():
        f.chmod(0o755)
    # What the hook finds on PATH ahead of the machine's: this interpreter as python3 (so no mise
    # shim is involved) and the fleet-decl stub.
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "python3").symlink_to(sys.executable)
    (stubs / "fleet-decl").write_text(FLEET_DECL)
    (stubs / "fleet-decl").chmod(0o755)
    manifest = tmp_path / "mani.yaml"
    manifest.write_text("projects: {}\n")
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n")
    for key in ("command", "event"):
        val = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get",
                              f"hook.{HOOK}.{key}"], capture_output=True, text=True)
        assert val.returncode == 0, f"dot_gitconfig declares no hook.{HOOK}.{key}"
        subprocess.run(["git", "config", "--file", str(cfg), f"hook.{HOOK}.{key}",
                        val.stdout.strip()], check=True)
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("GIT_", "NPM_CONFIG", "STUB_", "LOCKLINT_", "MISE_", "XDG_DATA_"))}
    e.pop("DOTFILES_MISE_SHIMS", None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1",
             GIT_EDITOR="true", XDG_CONFIG_HOME=str(home / ".config"),
             PATH=f"{stubs}{os.pathsep}{e['PATH']}", FLEET_RECORD=str(manifest),
             NPM_CONFIG_USERCONFIG=str(tmp_path / "no-user-npmrc"),
             LOCKLINT_RECORD=str(tmp_path / "record.jsonl"))
    return tmp_path, e


def run(e, cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=cwd, env=e, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({p.returncode}):\n{p.stderr}")
    return p


def repo(tmp, e):
    w = tmp / "work"
    run(e, tmp, "init", "-q", str(w))
    (w / "README.md").write_text("hello\n")
    run(e, w, "add", "README.md")
    run(e, w, "commit", "-qm", "base")
    return w


def install_fake(w, where="."):
    """A fake lockfile-lint under WHERE/node_modules/.bin (relative to the repository root)."""
    b = w / where / "node_modules/.bin/lockfile-lint"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text(FAKE.format(python=sys.executable))
    b.chmod(0o755)
    return b


def stage(e, w, rel, text="{}\n"):
    p = w / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    run(e, w, "add", rel)


def records(tmp):
    f = tmp / "record.jsonl"
    return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


def head(e, w):
    return run(e, w, "rev-parse", "HEAD").stdout.strip()


def commit(e, w):
    return run(e, w, "commit", "-qm", "m", check=False)


def test_no_lockfile_staged_never_runs_it(env):
    tmp, e = env
    w = repo(tmp, e)  # no lockfile-lint installed anywhere: running it would refuse
    stage(e, w, "README.md", "changed\n")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    assert records(tmp) == []


@pytest.mark.parametrize("name", ["package-lock.json.txt", "my-package-lock.json", "package.json",
                                  "docs/package-lock.json.md"])
def test_lookalike_names_do_not_count(env, name):
    tmp, e = env
    w = repo(tmp, e)
    stage(e, w, name)
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    assert records(tmp) == []


@pytest.mark.parametrize("name", ["package-lock.json", "npm-shrinkwrap.json", "sub/pkg/package-lock.json"])
def test_each_lockfile_name_runs_it(env, name):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    stage(e, w, name)
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    assert len(records(tmp)) == 1


def test_missing_lockfile_lint_refuses_and_names_the_fix(env):
    tmp, e = env
    w = repo(tmp, e)
    before = head(e, w)
    stage(e, w, "web/package-lock.json")
    p = commit(e, w)
    assert p.returncode != 0, "a lockfile was committed with lockfile-lint missing"
    assert "npm install --save-dev lockfile-lint" in p.stderr, p.stderr
    assert "web" in p.stderr, p.stderr
    assert "the lockfile was not judged" in p.stderr, p.stderr
    assert head(e, w) == before
    assert records(tmp) == []


def test_nested_package_install_is_preferred(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    nested = install_fake(w, "web")
    stage(e, w, "web/package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    (rec,) = records(tmp)
    assert Path(rec["tool"]) == nested.resolve()


def test_root_install_is_the_fallback(env):
    tmp, e = env
    w = repo(tmp, e)
    root = install_fake(w)
    stage(e, w, "web/package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    (rec,) = records(tmp)
    assert Path(rec["tool"]) == root.resolve()


def test_the_staged_content_is_checked_not_the_working_tree(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    stage(e, w, "package-lock.json", "STAGED-BYTES\n")
    (w / "package-lock.json").write_text("WORKING-TREE-BYTES\n")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    (rec,) = records(tmp)
    assert rec["content"] == "STAGED-BYTES\n"
    argv = rec["argv"]
    assert argv[0] == "--path" and not argv[1].startswith(str(w)), "the working-tree file was passed"


def test_default_flags_and_npmrc_hosts_without_leaking(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    (w / ".npmrc").write_text(
        "registry=https://reg.root.example/\n"
        "//reg.root.example/:_authToken=ROOT-SECRET-TOKEN\n"
        "; registry=https://commented.example/\n"
        "@scope:registry=https://scoped.example:8443/path/\n"
        "@viaenv:registry=${PRIVATE_REGISTRY}\n"
        "always-auth=true\n")
    (w / "web").mkdir()
    (w / "web/.npmrc").write_text("registry=\"https://user:PKG-PASSWORD@pkg.example/\"\n"
                                  "_auth=PKG-SECRET-AUTH\n")
    user = tmp / "user-npmrc"
    user.write_text("//user.example/:_authToken=USER-SECRET-TOKEN\n"
                    "registry = https://user.example/npm\n"
                    "@other:registry=https://reg.root.example/other\n")
    e["NPM_CONFIG_USERCONFIG"] = str(user)
    e["LOCKLINT_RC"] = "1"  # a refusal, so the tool prints its own lines too
    stage(e, w, "web/package-lock.json")
    p = commit(e, w)
    assert p.returncode != 0
    (rec,) = records(tmp)
    argv = rec["argv"]
    assert argv[0] == "--path" and argv[2:] == [
        "--type", "npm", "--validate-https", "--validate-integrity", "--validate-package-names",
        "--allowed-hosts", "npm", "reg.root.example", "scoped.example:8443", "pkg.example",
        "user.example"], argv
    seen = p.stdout + p.stderr + " ".join(argv)
    for secret in ("ROOT-SECRET-TOKEN", "PKG-PASSWORD", "PKG-SECRET-AUTH", "USER-SECRET-TOKEN",
                   "commented.example", "PRIVATE_REGISTRY"):
        assert secret not in seen, f"{secret} reached the output or the argv"
    assert rec["cwd"] == str((w / "web").resolve())


@pytest.mark.parametrize("config", [".lockfile-lintrc.json", ".lockfile-lintrc", "lockfile-lint.config.js"])
def test_a_package_config_file_governs(env, config):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    (w / "web").mkdir()
    (w / "web" / config).write_text("{}\n")
    stage(e, w, "web/package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    (rec,) = records(tmp)
    assert rec["argv"][0] == "--path" and rec["argv"][2:] == ["--type", "npm"], rec["argv"]
    assert rec["cwd"] == str((w / "web").resolve()), "lockfile-lint must run where its config lives"


def test_a_package_json_key_governs_and_its_absence_does_not(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    (w / "keyed").mkdir()
    (w / "keyed/package.json").write_text(json.dumps({"name": "k", "lockfile-lint": {"type": "npm"}}))
    (w / "plain").mkdir()
    (w / "plain/package.json").write_text(json.dumps({"name": "p"}))
    stage(e, w, "keyed/package-lock.json")
    stage(e, w, "plain/package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    by_cwd = {Path(r["cwd"]).name: r["argv"] for r in records(tmp)}
    assert by_cwd["keyed"][2:] == ["--type", "npm"], by_cwd
    assert "--validate-https" in by_cwd["plain"], by_cwd


def test_a_failing_lockfile_lint_fails_the_commit(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    before = head(e, w)
    e["LOCKLINT_RC"] = "1"
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert p.returncode != 0, "a lockfile lockfile-lint refused was committed"
    assert "refused the staged lockfile" in p.stderr and "package-lock.json" in p.stderr, p.stderr
    assert head(e, w) == before


def test_each_staged_lockfile_is_judged_and_one_failure_refuses(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    stage(e, w, "a/package-lock.json", "A\n")
    stage(e, w, "b/package-lock.json", "B\n")
    e["LOCKLINT_RC"] = "1"
    p = commit(e, w)
    assert p.returncode != 0
    assert sorted(r["content"] for r in records(tmp)) == ["A\n", "B\n"]


@pytest.mark.parametrize("case", ["not-a-member", "tagged-upstream", "no-manifest"])
def test_a_repository_the_rule_does_not_apply_to_is_silent(env, case):
    tmp, e = env
    w = repo(tmp, e)  # nothing installed: where the rule applied, this would refuse
    if case == "not-a-member":
        e["STUB_PROJECT_RC"] = "1"
    elif case == "tagged-upstream":
        e["STUB_TAGS"] = "[upstream, external]"
    else:
        e["FLEET_RECORD"] = str(tmp / "absent-mani.yaml")
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0, p.stderr
    assert "lockfile" not in p.stderr and records(tmp) == []


def test_an_unreadable_manifest_refuses(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    e["STUB_PROJECT_RC"] = "2"
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert p.returncode != 0
    assert "manifest could not be read" in p.stderr, p.stderr
    assert "not judged: package-lock.json" in p.stderr, p.stderr
    assert records(tmp) == []


def installed(e):
    return str(Path(e["HOME"]) / ".local/bin/git-lockfile-lint")


def direct(tmp, e, w, path, *extra):
    return subprocess.run([sys.executable, installed(e), "--hook", "pre-commit", *extra], cwd=w,
                          env={**e, "PATH": path}, capture_output=True, text=True)


def test_node_missing_is_an_error_and_no_fleet_tool_is_silent(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    stage(e, w, "package-lock.json")
    bare = tmp / "bare"          # git and nothing else: no node, no fleet-decl
    bare.mkdir()
    (bare / "git").symlink_to(shutil.which("git"))
    p = direct(tmp, e, w, str(bare))
    assert p.returncode == 0 and p.stderr == "", "a machine with no fleet-decl must be silent"
    shutil.copy(tmp / "stubs/fleet-decl", bare / "fleet-decl")
    (tmp / "machine/node").unlink()
    p = direct(tmp, e, w, str(bare))
    assert p.returncode == 2 and "node is not installed" in p.stderr, (p.returncode, p.stderr)
    assert "not judged: package-lock.json" in p.stderr, p.stderr
    assert records(tmp) == []


# lockfile-lint as npm installs it: a program that `node` runs. The stand-in `node` runs it with sh.
NODE_ENGINE = """#!/usr/bin/env node
echo "engine ran on the $STAND_IN_NODE node" >&2
if [ "${LOCKLINT_RC:-0}" = 0 ]; then echo 'No issues detected'
else echo 'Error: security issues detected!' >&2; fi
exit "${LOCKLINT_RC:-0}"
"""


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def stand_in_node(path, name):
    return script(path, f'#!/bin/sh\nSTAND_IN_NODE={name} exec /bin/sh "$@"\n')


def engine_in(w, text=NODE_ENGINE):
    return script(w / "node_modules/.bin/lockfile-lint", text)


def planted(tmp, path):
    return script(path, f"#!/bin/sh\necho ran >> '{tmp / 'planted-ran'}'\n")


@pytest.mark.parametrize("rc,passes", [("0", True), ("1", False)], ids=["clean", "finding"])
def test_the_machines_node_judges(env, rc, passes):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w)
    stage(e, w, "package-lock.json")
    e["LOCKLINT_RC"] = rc
    p = commit(e, w)
    assert (p.returncode == 0) is passes, p.stderr
    assert "engine ran on the machine node" in p.stderr, p.stderr
    assert ("refused the staged lockfile" in p.stderr) is not passes, p.stderr


@pytest.mark.parametrize("case", ["main-checkout", "second-repository", "link-into-one",
                                  "unknown-shim-folder"])
def test_nothing_on_path_chooses_what_lockfile_lint_starts(env, case):
    tmp, e = env
    w = repo(tmp, e)
    other = tmp / "other"
    run(e, tmp, "init", "-q", str(other))
    if case == "main-checkout":
        folder = w / "node_modules/.bin"
        planted(tmp, folder / "node")
        run(e, w, "worktree", "add", "-q", str(tmp / "linked"))
        w = tmp / "linked"
    elif case == "second-repository":
        folder = other / "bin"
        planted(tmp, folder / "node")
    elif case == "link-into-one":
        folder = tmp / "links"
        folder.mkdir()
        (folder / "node").symlink_to(planted(tmp, other / "bin/node"))
    else:   # a manager's shim folder that holds no node: its other programs
        folder = tmp / "shims-of-another-manager"
        planted(tmp, folder / "dirname")
    engine_in(w, "#!/bin/sh\ndirname /a/b >/dev/null\nexec node \"$0.js\"\n")
    script(w / "node_modules/.bin/lockfile-lint.js", NODE_ENGINE)
    stage(e, w, "package-lock.json")
    e["PATH"] = os.pathsep.join([str(folder), e["PATH"]])
    p = commit(e, w)
    assert not (tmp / "planted-ran").exists(), p.stderr
    assert p.returncode == 0 and "engine ran on the machine node" in p.stderr, p.stderr


def test_the_engines_path_takes_nothing_from_the_callers(env):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w, '#!/bin/sh\necho "PATH=$PATH" >&2\necho "No issues detected"\n')
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0 and f"PATH={tmp / 'machine'}:/usr/bin:/bin\n" in p.stderr, p.stderr


RELEASES = {
    "mise": ".local/share/mise/installs/node/{}/bin",
    "fnm": ".local/share/fnm/node-versions/v{}/installation/bin",
    "fnm-macos": "Library/Application Support/fnm/node-versions/v{}/installation/bin",
    "fnm-old": ".fnm/node-versions/v{}/installation/bin",
}


@pytest.mark.parametrize("low,high", [("mise", "fnm"), ("fnm", "mise"), ("mise", "fnm-macos"),
                                      ("mise", "fnm-old")])
def test_the_highest_release_of_mise_and_fnm_judges(env, low, high):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w)
    home = tmp / "home"
    stand_in_node(home / RELEASES[low].format("9.1.0") / "node", "lower")
    stand_in_node(home / RELEASES[high].format("22.3.0") / "node", "highest")
    # Neither a link (an alias, a `mise link`) nor a node that cannot be run is a release.
    link = home / ".local/share/mise/installs/node/99.0.0"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(stand_in_node(tmp / "linked/bin/node", "linked").parent.parent)
    stand_in_node(home / RELEASES["mise"].format("98.0.0") / "node", "unrunnable").chmod(0o644)
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert p.returncode == 0 and "engine ran on the highest node" in p.stderr, p.stderr


@pytest.mark.parametrize("first,ran", [("a-node", "first"), ("mise", "machine"),
                                       ("volta-shim", "machine")])
def test_the_machines_folders_go_in_order_and_a_link_to_a_shim_does_not_count(env, first, ran):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w)
    if first == "a-node":
        stand_in_node(tmp / "brew/node", "first")
    else:
        (tmp / "brew").mkdir()
        (tmp / "brew/node").symlink_to(planted(tmp, tmp / "managers" / first))
    stage(e, w, "package-lock.json")
    p = commit(e, w)
    assert not (tmp / "planted-ran").exists(), p.stderr
    assert p.returncode == 0 and f"engine ran on the {ran} node" in p.stderr, p.stderr


def test_the_home_folder_as_the_repository_still_has_a_node(env):
    tmp, e = env
    home = tmp / "home"
    run(e, tmp, "init", "-q", str(home))
    (tmp / "machine/node").unlink()
    stand_in_node(home / RELEASES["mise"].format("22.3.0") / "node", "release")
    engine_in(home)
    stage(e, home, "package-lock.json")
    p = commit(e, home)
    assert p.returncode == 0 and "engine ran on the release node" in p.stderr, p.stderr


@pytest.mark.parametrize("body,said", [
    ("exit 0\n", "lockfile-lint did not finish"),                  # a path that matched no file
    ("echo 'SyntaxError: x' >&2\nexit 1\n", "lockfile-lint did not finish"),
    ("exit 127\n", "lockfile-lint did not finish"),
    (None, "cannot run"),
], ids=["silent-exit-0", "exit-1", "exit-127", "cannot-start"])
def test_an_engine_that_judges_nothing_is_no_finding_and_each_lockfile_is_named(env, body, said):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w, "#!/nonexistent/interpreter\n" if body is None else f"#!/bin/sh\n{body}")
    before = head(e, w)
    stage(e, w, "a/package-lock.json")
    stage(e, w, "b/package-lock.json")
    p = commit(e, w)
    assert p.returncode != 0 and head(e, w) == before, p.stderr
    for rel in ("a/package-lock.json", "b/package-lock.json"):
        assert f"{rel}: {said}" in p.stderr, p.stderr
    assert "refused the staged lockfile" not in p.stderr, p.stderr
    assert direct(tmp, e, w, e["PATH"]).returncode == 2


@pytest.mark.parametrize("said", ["echo 'No issues detected'",
                                  "echo 'Error: security issues detected!' >&2; exit 1"],
                         ids=["clean", "finding"])
def test_a_lockfile_with_a_verdict_is_not_named_as_unjudged(env, said):
    tmp, e = env
    w = repo(tmp, e)
    # Judging the first takes the second out of the index, so reading it ends the run.
    engine_in(w, f"#!/bin/sh\ngit -C .. rm -q --cached b/package-lock.json\n{said}\n")
    stage(e, w, "a/package-lock.json")
    stage(e, w, "b/package-lock.json")
    p = direct(tmp, e, w, e["PATH"])
    assert p.returncode == 2 and "not judged: b/package-lock.json" in p.stderr, p.stderr


def test_the_engine_writes_to_files_so_that_its_last_line_is_not_lost(env):
    """A Node program that calls process.exit can lose what a pipe has not taken yet."""
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w, f"#!{sys.executable}\nimport os, stat\n"
                 "if all(stat.S_ISREG(os.fstat(fd).st_mode) for fd in (1, 2)):\n"
                 "    print('No issues detected')\n")
    stage(e, w, "package-lock.json")
    p = direct(tmp, e, w, e["PATH"])
    assert p.returncode == 0 and "No issues detected" in p.stdout, p.stderr


def test_a_home_that_is_no_full_path_names_no_release(env):
    tmp, e = env
    w = repo(tmp, e)
    engine_in(w)
    stand_in_node(w / "rel" / RELEASES["mise"].format("22.3.0") / "node", "repository")
    stage(e, w, "package-lock.json")
    p = subprocess.run([sys.executable, installed(e)], cwd=w, env={**e, "HOME": "rel"},
                       capture_output=True, text=True)
    assert p.returncode == 0 and "engine ran on the machine node" in p.stderr, p.stderr


def test_without_the_hook_flag_it_runs_anywhere(env):
    tmp, e = env
    w = repo(tmp, e)
    install_fake(w)
    e["STUB_PROJECT_RC"] = "1"  # not a fleet member
    stage(e, w, "package-lock.json")
    p = subprocess.run([sys.executable, installed(e)], cwd=w, env=e, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert len(records(tmp)) == 1


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
