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
test says. `node` and `fleet-decl` are stubs too. The cases on a repository's own configuration, at
the end, run the real lockfile-lint of this checkout's `node_modules` on a real `node` instead: what
they hold is what lockfile-lint itself loads and starts. No case needs the network.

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
* a configuration that is untracked, differs from the index, is not loaded or starts no rule
  refuses with exit 2, as does a loaded one where none stands; lockfile-lint's debug lines are not
  printed and the caller's `DEBUG` does not reach it;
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
import urllib.parse
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / source_path("private_dot_local/bin/executable_git-lockfile-lint")
LAUNCHER = ROOT / source_path("private_dot_local/bin/executable_hook-launcher")
GITCONFIG = ROOT / source_path("dot_gitconfig")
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
names = [n for n in os.listdir(".") if n.startswith((".lockfile-lintrc", "lockfile-lint.config."))]
if os.path.isfile("package.json"):
    with open("package.json") as f:
        if "lockfile-lint" in json.load(f):
            names.insert(0, "package.json")
if names:
    mark = "  \\x1b[32;1mlockfile-lint \\x1b[0m".encode().decode("unicode_escape")
    print(mark + "loaded the following config from " + os.path.abspath(names[0]) + ": {{}}",
          file=sys.stderr)
    print(mark + "invoking validator for: validateHttps", file=sys.stderr)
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
    stage(e, w, f"web/{config}")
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
    stage(e, w, "keyed/package.json", json.dumps({"name": "k", "lockfile-lint": {"type": "npm"}}))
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


# --- a repository's own configuration, judged with the real lockfile-lint ------------------------

REAL_ENGINE = ROOT / "node_modules/lockfile-lint/bin/lockfile-lint.js"
REAL_NODE = subprocess.run(["node", "-p", "process.execPath"], capture_output=True,
                           text=True).stdout.strip()


def lockfile(url):
    return json.dumps({"name": "x", "lockfileVersion": 3, "requires": True, "packages": {
        "": {"name": "x"},
        "node_modules/a": {"version": "1.0.0", "resolved": url,
                           "integrity": "sha512-" + "A" * 86 + "=="}}}) + "\n"


# Under the rule `validateHttps`, MIRROR passes and PLAIN_HTTP is a finding. Without a
# configuration the hook's own rules pass NPM alone.
NPM = lockfile("https://registry.npmjs.org/a/-/a-1.0.0.tgz")
MIRROR = lockfile("https://mirror.example/a/-/a-1.0.0.tgz")
PLAIN_HTTP = lockfile("http://wrong.example/a/-/a-1.0.0.tgz")

CONFIG_NAMES = ("package.json", ".lockfile-lintrc", ".lockfile-lintrc.json",
                ".lockfile-lintrc.yaml", ".lockfile-lintrc.yml", ".lockfile-lintrc.js",
                ".lockfile-lintrc.cjs", ".lockfile-lintrc.mjs", "lockfile-lint.config.js",
                "lockfile-lint.config.cjs", "lockfile-lint.config.mjs")


def config_text(name, rules):
    """NAME's contents for the rules RULES."""
    body = json.dumps(rules)
    if name == "package.json":
        return json.dumps({"name": "x", "lockfile-lint": rules}) + "\n"
    if name.endswith(".mjs"):
        return f"export default {body}\n"
    if name.endswith("js"):
        return f"module.exports = {body}\n"
    return body + "\n"   # JSON is YAML too


def broken_text(name):
    if name.endswith("js"):
        return "throw new Error('no configuration today')\n"
    return "{ \"lockfile-lint\": [\n"


HTTPS = {"validateHttps": True}
OTHER = {"validateIntegrity": True}   # loads and starts a rule, and lets PLAIN_HTTP through


def real(env):
    """A repository whose lockfile-lint is this checkout's, run by a real node."""
    tmp, e = env
    assert REAL_ENGINE.is_file(), f"{REAL_ENGINE} is missing: run npm ci"
    assert REAL_NODE, "no node to run the real lockfile-lint"
    # Links, as npm and a machine's node are: a shell in between would reorder the environment.
    (tmp / "machine/node").unlink()
    (tmp / "machine/node").symlink_to(REAL_NODE)
    w = repo(tmp, e)
    (w / "node_modules/.bin").mkdir(parents=True)
    (w / "node_modules/.bin/lockfile-lint").symlink_to(REAL_ENGINE)
    return tmp, e, w


def verdict(tmp, e, w, lock=PLAIN_HTTP):
    stage(e, w, "web/package-lock.json", lock)
    p = direct(tmp, e, w, e["PATH"])
    # lockfile-lint's debug lines never reach the person.
    assert "loaded the following config" not in p.stdout + p.stderr, p.stderr
    assert "invoking validator" not in p.stdout + p.stderr, p.stderr
    return p


def refused_as(p, *words):
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    for word in words:
        assert word in p.stderr, p.stderr


@pytest.mark.parametrize("name", CONFIG_NAMES)
@pytest.mark.parametrize("lock,rc", [(MIRROR, 0), (PLAIN_HTTP, 1)], ids=["pass", "finding"])
def test_control_a_good_configuration_governs(env, name, lock, rc):
    tmp, e, w = real(env)
    stage(e, w, f"web/{name}", config_text(name, HTTPS))
    p = verdict(tmp, e, w, lock)
    assert p.returncode == rc, (p.returncode, p.stdout, p.stderr)


@pytest.mark.parametrize("name", CONFIG_NAMES)
@pytest.mark.parametrize("kind", ["broken", "empty"])
def test_a_configuration_that_is_not_loaded_refuses(env, name, kind):
    tmp, e, w = real(env)
    stage(e, w, f"web/{name}", broken_text(name) if kind == "broken" else "")
    p = verdict(tmp, e, w)
    refused_as(p, f"did not load web/{name}", "was not judged")


def test_a_broken_package_json_beside_a_good_configuration_refuses(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc", config_text(".lockfile-lintrc", HTTPS))
    stage(e, w, "web/package.json", broken_text("package.json"))
    refused_as(verdict(tmp, e, w), "did not load web/package.json")


@pytest.mark.parametrize("name", [".lockfile-lintrc.json", "package.json"])
def test_an_untracked_configuration_refuses(env, name):
    tmp, e, w = real(env)
    (w / "web").mkdir()
    (w / "web" / name).write_text(config_text(name, OTHER))
    refused_as(verdict(tmp, e, w), f"web/{name}", "Git does not track it")


@pytest.mark.parametrize("name", [".lockfile-lintrc.json", "package.json"])
def test_a_configuration_changed_after_git_add_refuses(env, name):
    tmp, e, w = real(env)
    stage(e, w, f"web/{name}", config_text(name, HTTPS))
    (w / "web" / name).write_text(config_text(name, OTHER))
    refused_as(verdict(tmp, e, w), f"web/{name}", "stage it or restore it")


@pytest.mark.parametrize("name", [".lockfile-lintrc.json", "package.json"])
def test_a_configuration_staged_and_then_deleted_refuses(env, name):
    tmp, e, w = real(env)
    stage(e, w, f"web/{name}", config_text(name, HTTPS))
    (w / "web" / name).unlink()
    refused_as(verdict(tmp, e, w, NPM), f"web/{name}",
               "missing from the working tree: restore it, or stage its removal")


def test_an_untracked_configuration_at_the_repository_root_refuses(env):
    tmp, e, w = real(env)
    (w / ".lockfile-lintrc.json").write_text(config_text(".lockfile-lintrc.json", OTHER))
    stage(e, w, "package-lock.json", PLAIN_HTTP)
    refused_as(direct(tmp, e, w, e["PATH"]), ".lockfile-lintrc.json", "Git does not track it")


def test_control_package_json_counts_by_its_key_alone(env):
    tmp, e, w = real(env)
    stage(e, w, "web/package.json", config_text("package.json", HTTPS))
    (w / "web/package.json").write_text(json.dumps(
        {"name": "renamed", "version": "2.0.0", "lockfile-lint": HTTPS}))
    p = verdict(tmp, e, w, MIRROR)
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("name,rules", [(".lockfile-lintrc.json", {"validateHtps": True}),
                                        ("package.json", {"validateHtps": True}),
                                        (".lockfile-lintrc.yaml", {}),
                                        (".lockfile-lintrc.cjs", {}),
                                        ("package.json", {}),
                                        (".lockfile-lintrc", {"validateHttps": False})],
                         ids=["misspelled", "misspelled-key", "empty-yaml", "empty-js",
                              "empty-key", "rule-off"])
def test_a_configuration_that_starts_no_rule_refuses(env, name, rules):
    tmp, e, w = real(env)
    stage(e, w, f"web/{name}", config_text(name, rules))
    refused_as(verdict(tmp, e, w), f"web/{name}", "started no rule", '"validateHttps": true')


def test_a_configuration_loaded_where_none_stands_refuses(env):
    tmp, e, w = real(env)
    # cosmiconfig reads a file of its own settings first, and takes a `lockfile-lint` key from it.
    stage(e, w, "web/.config/config.json", json.dumps({"lockfile-lint": OTHER}))
    refused_as(verdict(tmp, e, w), "web/.config/config.json", "was not judged")


@pytest.mark.parametrize("value", ["*", "lockfile-lint", "-lockfile-lint"])
def test_the_callers_debug_does_not_reach_it(env, value):
    tmp, e, w = real(env)
    e.update(DEBUG=value, DEBUG_HIDE_DATE="1", DEBUG_COLORS="0")
    stage(e, w, "web/.lockfile-lintrc", config_text(".lockfile-lintrc", HTTPS))
    p = verdict(tmp, e, w, MIRROR)
    assert p.returncode == 0, p.stderr
    assert "parsed the following options" not in p.stderr, p.stderr


def test_a_debug_line_is_not_read_as_a_finding(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc",
          json.dumps({**HTTPS, "note": "security issues detected!"}))
    p = verdict(tmp, e, w, "not a lockfile {")
    refused_as(p, "did not finish")


def test_control_a_tracked_link_to_a_tracked_configuration_governs(env):
    tmp, e, w = real(env)
    stage(e, w, "shared.json", json.dumps(HTTPS))
    (w / "web").mkdir()
    (w / "web/.lockfile-lintrc.json").symlink_to("../shared.json")
    run(e, w, "add", "web/.lockfile-lintrc.json")
    p = verdict(tmp, e, w, MIRROR)
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("case,said", [("untracked", "Git does not track it"),
                                       ("changed", "stage it or restore it")])
def test_a_link_to_a_configuration_the_commit_does_not_hold_refuses(env, case, said):
    tmp, e, w = real(env)
    (w / "shared.json").write_text(json.dumps(OTHER))
    if case == "changed":
        stage(e, w, "shared.json", json.dumps(HTTPS))
        (w / "shared.json").write_text(json.dumps(OTHER))
    (w / "web").mkdir()
    (w / "web/.lockfile-lintrc.json").symlink_to("../shared.json")
    run(e, w, "add", "web/.lockfile-lintrc.json")
    refused_as(verdict(tmp, e, w), "web/.lockfile-lintrc.json", said)


def test_control_a_broken_configuration_leaves_other_commits_alone(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc.json", broken_text(".lockfile-lintrc.json"))
    p = commit(e, w)
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("lock,rc", [(NPM, 0), (PLAIN_HTTP, 1)], ids=["pass", "finding"])
def test_control_no_configuration_gets_the_hooks_own_rules(env, lock, rc):
    tmp, e, w = real(env)
    stage(e, w, "web/package.json", json.dumps({"name": "x"}))
    p = verdict(tmp, e, w, lock)
    assert p.returncode == rc, (p.returncode, p.stdout, p.stderr)


# A YAML tag is percent-decoded into the error message, line breaks and all.
def forged(folder):
    path = os.path.realpath(folder) + "/.lockfile-lintrc"
    lines = ("x", f"loaded the following config from {path}: ",
             "invoking validator for: validateHttps")
    return f"validateHttps: true\nnote: !<{urllib.parse.quote(chr(10).join(lines))}> a\n"


def test_debug_lines_forged_by_a_yaml_error_are_not_trusted(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc", forged(w / "web"))
    p = direct_on(tmp, e, w)
    refused_as(p, "did not load web/.lockfile-lintrc", "was not judged")
    assert "No issues detected" not in p.stdout, p.stdout


def direct_on(tmp, e, w, lock=PLAIN_HTTP):
    """As verdict, for a case whose YAML holds what a debug line would say."""
    stage(e, w, "web/package-lock.json", lock)
    return direct(tmp, e, w, e["PATH"])


META_FILES = ("package.yaml", ".config/config.json", ".config/config.yaml", ".config/config.yml",
              ".config/config.js", ".config/config.ts", ".config/config.cjs", ".config/config.mjs")


# The settings that make lockfile-lint read the key `other` of package.json. In cosmiconfig 9.0.2 a
# `cosmiconfig` key of package.json is looked up twice, so it takes effect nested alone.
@pytest.mark.parametrize("meta,settings", [
    ("package.json", {"cosmiconfig": {"packageProp": "other"}}),
    (".config/config.json", {"packageProp": "other"}),
], ids=["package.json", "config.json"])
def test_cosmiconfigs_own_key_cannot_change_which_rules_are_read(env, meta, settings):
    tmp, e, w = real(env)
    package = {"lockfile-lint": HTTPS, "other": OTHER, "cosmiconfig": settings}
    if meta != "package.json":
        stage(e, w, f"web/{meta}", json.dumps({"cosmiconfig": package.pop("cosmiconfig")}))
    stage(e, w, "web/package.json", json.dumps(package))
    refused_as(verdict(tmp, e, w), f"web/{meta}", "cosmiconfig")


@pytest.mark.parametrize("meta", META_FILES)
@pytest.mark.parametrize("where", ["untracked", "index-only"])
def test_cosmiconfigs_own_settings_beside_a_configuration_refuse(env, meta, where):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc.json", json.dumps(HTTPS))
    if where == "untracked":
        (w / "web" / meta).parent.mkdir(exist_ok=True)
        (w / "web" / meta).write_text("{}\n")
    else:
        stage(e, w, f"web/{meta}", "{}\n")
        (w / "web" / meta).unlink()
    p = verdict(tmp, e, w)
    refused_as(p, f"web/{meta}", "cosmiconfig can read its own settings", "was not judged")
    assert "Remove" not in p.stderr and "holds settings" not in p.stderr, p.stderr


@pytest.mark.parametrize("meta", [".config/config.json", "package.json"])
@pytest.mark.parametrize("lock,rc", [(NPM, 0), (PLAIN_HTTP, 1)], ids=["pass", "finding"])
def test_control_cosmiconfigs_settings_alone_leave_the_hooks_rules(env, meta, lock, rc):
    tmp, e, w = real(env)
    stage(e, w, f"web/{meta}", json.dumps({"cosmiconfig": {}}))
    p = verdict(tmp, e, w, lock)
    assert p.returncode == rc, (p.returncode, p.stdout, p.stderr)


def link(e, w, name, target):
    path = w / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.symlink_to(target)
    run(e, w, "add", name)


def test_a_second_link_re_pointed_on_disk_refuses(env):
    tmp, e, w = real(env)
    stage(e, w, "strict.json", json.dumps(HTTPS))
    stage(e, w, "weak.json", json.dumps(OTHER))
    link(e, w, "mid.json", "strict.json")
    link(e, w, "web/.lockfile-lintrc.json", "../mid.json")
    (w / "mid.json").unlink()
    (w / "mid.json").symlink_to("weak.json")
    refused_as(verdict(tmp, e, w), "web/.lockfile-lintrc.json", "another link")


@pytest.mark.parametrize("case,said", [("chain", "another link"), ("folder-link", "another link"),
                                       ("outside", "out of the repository"),
                                       ("folder", "no regular file")])
def test_a_link_that_does_not_lead_straight_to_a_file_refuses(env, case, said):
    tmp, e, w = real(env)
    stage(e, w, "shared/config.json", json.dumps(HTTPS))
    if case == "chain":
        link(e, w, "mid.json", "shared/config.json")
        target = "../mid.json"
    elif case == "folder-link":
        link(e, w, "linked", "shared")
        target = "../linked/config.json"
    elif case == "outside":
        (tmp / "outside.json").write_text(json.dumps(HTTPS))
        target = "../../outside.json"
    else:
        target = "../shared"
    link(e, w, "web/.lockfile-lintrc.json", target)
    refused_as(verdict(tmp, e, w, MIRROR), "web/.lockfile-lintrc.json", said)


def test_a_link_re_pointed_on_disk_refuses(env):
    tmp, e, w = real(env)
    stage(e, w, "strict.json", json.dumps(HTTPS))
    stage(e, w, "weak.json", json.dumps(OTHER))
    link(e, w, "web/.lockfile-lintrc.json", "../strict.json")
    (w / "web/.lockfile-lintrc.json").unlink()
    (w / "web/.lockfile-lintrc.json").symlink_to("../weak.json")
    refused_as(verdict(tmp, e, w), "web/.lockfile-lintrc.json", "stage it or restore it")


@pytest.mark.parametrize("lock,rc", [(NPM, 0), (PLAIN_HTTP, 1)], ids=["pass", "finding"])
def test_a_byte_order_mark_is_no_configuration(env, lock, rc):
    tmp, e, w = real(env)
    stage(e, w, "web/package.json", "\ufeff" + json.dumps({"name": "x"}))
    p = verdict(tmp, e, w, lock)
    assert p.returncode == rc, (p.returncode, p.stdout, p.stderr)


def test_the_load_error_is_named_without_control_characters(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc.cjs", "throw new Error('no\\x07 luck\\x1b')\n")
    p = verdict(tmp, e, w)
    refused_as(p, "did not load web/.lockfile-lintrc.cjs")
    (ours,) = [line for line in p.stderr.split("\n") if line.startswith("git-lockfile-lint:")]
    assert "(Error: no luck)" in ours and ours.isprintable(), repr(ours)


@pytest.mark.parametrize("text", ["", "{}\n"], ids=["not-loaded", "no-rule"])
def test_a_lockfile_that_was_not_judged_is_not_reported_clean(env, text):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc", text)
    p = verdict(tmp, e, w)
    assert p.returncode == 2 and "No issues detected" not in p.stdout + p.stderr, p.stdout


def test_control_a_package_folder_that_git_reads_as_pathspec_magic(env):
    tmp, e, w = real(env)
    for name, text in ((".lockfile-lintrc.json", json.dumps(HTTPS)), ("package-lock.json", MIRROR)):
        (w / ":web").mkdir(exist_ok=True)
        (w / ":web" / name).write_text(text)
        run(e, w, "--literal-pathspecs", "add", f":web/{name}")
    p = direct(tmp, e, w, e["PATH"])
    assert p.returncode == 0, (p.stdout, p.stderr)


def test_control_package_json_keys_in_another_order_are_the_same_value(env):
    tmp, e, w = real(env)
    rules = {"validateHttps": True, "validateIntegrity": True}
    stage(e, w, "web/package.json", json.dumps({"lockfile-lint": rules}))
    (w / "web/package.json").write_text(json.dumps(
        {"lockfile-lint": dict(reversed(list(rules.items())))}))
    p = verdict(tmp, e, w, MIRROR)
    assert p.returncode == 0, p.stderr


# --- a lockfile that is a link, or was one ------------------------------------------------------


def test_a_link_that_becomes_a_lockfile_is_judged(env):
    tmp, e, w = real(env)
    stage(e, w, "web/other.json", NPM)
    link(e, w, "web/package-lock.json", "other.json")
    subprocess.run(["git", "-c", f"hook.{HOOK}.enabled=false", "commit", "-qm", "link"], cwd=w,
                   env=e, check=True, capture_output=True)
    (w / "web/package-lock.json").unlink()
    stage(e, w, "web/package-lock.json", PLAIN_HTTP)
    p = direct(tmp, e, w, e["PATH"])
    assert p.returncode == 1 and "refused the staged lockfile" in p.stderr, (p.returncode, p.stderr)


@pytest.mark.parametrize("before", ["a-regular-file", "nothing"])
def test_a_staged_lockfile_that_is_a_link_refuses(env, before):
    tmp, e, w = real(env)
    stage(e, w, "web/other.json", NPM)
    if before == "a-regular-file":
        stage(e, w, "web/package-lock.json", NPM)
        subprocess.run(["git", "-c", f"hook.{HOOK}.enabled=false", "commit", "-qm", "file"], cwd=w,
                       env=e, check=True, capture_output=True)
    link(e, w, "web/package-lock.json", "other.json")
    p = direct(tmp, e, w, e["PATH"])
    refused_as(p, "web/package-lock.json: the staged lockfile is a link", "Stage a regular file",
               "was not judged")


def test_control_an_edit_of_a_good_lockfile_passes(env):
    tmp, e, w = real(env)
    stage(e, w, "web/package-lock.json", NPM)
    run(e, w, "commit", "-qm", "file")
    stage(e, w, "web/package-lock.json", lockfile("https://registry.npmjs.org/a/-/a-1.0.1.tgz"))
    p = commit(e, w)
    assert p.returncode == 0, p.stderr


# A package.json that configures nothing, behind each kind of link: judged by the hook's own rules.
PLAIN_PACKAGE = json.dumps({"name": "x"})


def unconfigured_link(tmp, e, w, kind):
    stage(e, w, "plain.json", PLAIN_PACKAGE)
    if kind == "submodule":
        run(e, w, "update-index", "--add", "--cacheinfo", f"160000,{head(e, w)},web/package.json")
        (w / "web/package.json").mkdir(parents=True)
        return
    if kind == "through-another-link":
        link(e, w, "mid.json", "plain.json")
        target = "../mid.json"
    elif kind == "out-of-the-repository":
        (tmp / "outside.json").write_text(PLAIN_PACKAGE)
        target = "../../outside.json"
    elif kind == "dangling":
        target = "../nothing.json"
    else:
        target = "../plain.json"
    link(e, w, "web/package.json", target)
    path = w / "web/package.json"
    if kind == "re-pointed":
        stage(e, w, "other.json", PLAIN_PACKAGE)
        path.unlink()
        path.symlink_to("../other.json")
    elif kind == "link-in-the-index-file-on-disk":
        path.unlink()
        path.write_text(PLAIN_PACKAGE)


@pytest.mark.parametrize("kind", ["through-another-link", "out-of-the-repository", "re-pointed",
                                  "link-in-the-index-file-on-disk", "dangling", "submodule"])
@pytest.mark.parametrize("lock,rc", [(NPM, 0), (PLAIN_HTTP, 1)], ids=["pass", "finding"])
def test_a_linked_package_json_that_configures_nothing_is_no_configuration(env, kind, lock, rc):
    tmp, e, w = real(env)
    unconfigured_link(tmp, e, w, kind)
    p = verdict(tmp, e, w, lock)
    assert p.returncode == rc, (p.returncode, p.stdout, p.stderr)


@pytest.mark.parametrize("name", ["package.json", ".lockfile-lintrc.json"])
def test_control_a_link_in_the_index_over_a_file_with_the_same_text_refuses(env, name):
    tmp, e, w = real(env)
    stage(e, w, "shared.json", config_text(name, HTTPS))
    link(e, w, f"web/{name}", "../shared.json")
    (w / "web" / name).unlink()
    (w / "web" / name).write_text(config_text(name, HTTPS))
    refused_as(verdict(tmp, e, w, MIRROR), f"web/{name}", "stage it or restore it")


@pytest.mark.parametrize("names", [("DEBUG_COLORS", "DEBUG_colors"), ("DEBUG_COLORS", "debug_colors")],
                         ids=["DEBUG_colors", "debug_colors"])
def test_no_spelling_of_the_callers_debug_variables_hides_the_loaded_line(env, names):
    tmp, e, w = real(env)
    e.update({name: "0" for name in names})
    # A weak hash, which the hook's own rules refuse, and a configuration that excuses it.
    stage(e, w, "web/.config/config.json",
          json.dumps({"lockfile-lint": {"integrity-exclude": ["a"]}}))
    weak = NPM.replace("sha512-" + "A" * 86 + "==", "sha1-" + "A" * 27 + "=")
    refused_as(verdict(tmp, e, w, weak), "web/.config/config.json", "was not judged")


@pytest.mark.parametrize("name", ["GIT_GLOB_PATHSPECS", "GIT_ICASE_PATHSPECS",
                                  "GIT_NOGLOB_PATHSPECS", "GIT_LITERAL_PATHSPECS"])
def test_the_callers_pathspec_variables_do_not_reach_the_hooks_git(env, name):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc", json.dumps(HTTPS))
    stage(e, w, "web/package-lock.json", MIRROR)
    e[name] = "1"
    p = direct(tmp, e, w, e["PATH"])
    assert p.returncode == 0, (p.stdout, p.stderr)


def test_a_submodule_in_place_of_a_lockfile_leaves_the_others_judged(env):
    tmp, e, w = real(env)
    run(e, w, "update-index", "--add", "--cacheinfo", f"160000,{head(e, w)},a/package-lock.json")
    p = verdict(tmp, e, w)
    assert p.returncode == 1, (p.returncode, p.stderr)
    assert "a/package-lock.json: the staged lockfile is a link or a submodule" in p.stderr, p.stderr
    assert "web/package-lock.json: lockfile-lint refused" in p.stderr, p.stderr


def test_a_load_error_is_named_with_its_cause(env):
    tmp, e, w = real(env)
    stage(e, w, "web/.lockfile-lintrc.json", '{"validateHttps": nope}\n')
    p = verdict(tmp, e, w)
    (ours,) = [line for line in p.stderr.split("\n") if line.startswith("git-lockfile-lint:")]
    assert "JSON Error in" in ours and "nope" in ours.split(".lockfile-lintrc.json:", 2)[-1], ours
    assert "parsed the following" not in ours, ours


# The index's link alone says where the key is, once the working tree no longer leads there.
STRICT_KEY = json.dumps({"name": "x", "lockfile-lint": {"validateHttps": True,
                                                        "allowedHosts": ["mirror.example"]}})


@pytest.mark.parametrize("case", ["plain-file-on-disk", "target-deleted"])
def test_a_committed_key_behind_a_link_counts_where_the_disk_has_none(env, case):
    tmp, e, w = real(env)
    stage(e, w, "strict.json", STRICT_KEY)
    link(e, w, "web/package.json", "../strict.json")
    if case == "plain-file-on-disk":
        (w / "web/package.json").unlink()
        (w / "web/package.json").write_text(PLAIN_PACKAGE)
    else:
        (w / "strict.json").unlink()
    # NPM passes the hook's own rules, and the committed key refuses its host.
    refused_as(verdict(tmp, e, w, NPM), "web/package.json", "was not judged")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
