#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for commit-msg-lint, the global commit-msg hook that holds a message to commitlint's
config-conventional rules where there is no Node.

Run: python3 tests/apply-suites.py run suite-commit-msg-lint
 or: uv run --script tests/test-commit-msg-lint.py [-k <pattern>]
 or: COMMIT_MSG_LINT_UNDER_TEST=<path> to run the cases against a changed copy of the tool.

What is held, and how the cases were chosen:

* EVERY rule of the configuration has a message it refuses and one it passes, so a rule removed or
  loosened turns a case red. The passing neighbor sits on the boundary (100 characters against 101),
  since an off-by-one is the likeliest slip.
* The warnings (blank line before body and footer) are printed and never fail.
* commitlint's default ignores pass with no check, and a near-miss beside each does not.
* git's comment lines and its scissors line are not part of the message, with `#` and with a
  configured comment character.
* The repository rules: a repository declaring a commitlint configuration is skipped (each file the
  loader searches, and the `package.json` key); a repository that is not a fleet member, or is tagged
  upstream, or a machine with no fleet, stays silent; an unreadable manifest refuses.
* The fixture sample (tests/fixtures/commit-msg-lint/sample.json): invented messages with the
  verdicts commitlint 21.2.4 itself gave them. The full parity run against commitlint is described
  in the tool's header; this is its small, fixed, committed part.
* The wiring: the hook block of dot_gitconfig, run by real git through the real hook-launcher.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = Path(os.environ.get("COMMIT_MSG_LINT_UNDER_TEST")
            or ROOT / source_path("private_dot_local/bin/executable_commit-msg-lint"))
LAUNCHER = ROOT / source_path("private_dot_local/bin/executable_hook-launcher")
FLEET_DECL = ROOT / source_path("private_dot_local/bin/executable_fleet-decl")
GITCONFIG = ROOT / source_path("dot_gitconfig")
SAMPLE = ROOT / "tests/fixtures/commit-msg-lint/sample.json"
HOOK = "commit-msg-lint"


def load_tool():
    spec = importlib.util.spec_from_loader("commit_msg_lint",
                                           importlib.machinery.SourceFileLoader("commit_msg_lint", str(TOOL)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = load_tool()


def lint(message):
    """(error rules, warning rules) for a file's text, as commitlint --edit would hand it to lint."""
    errors, warnings = T.lint_text(message + "\n")
    return sorted(r for r, _ in errors), sorted(r for r, _ in warnings)


def refuses(message, rule):
    errors, _ = lint(message)
    return rule in errors


# --- every rule: one message it refuses, one it passes --------------------------------------------

def header(n):
    """A `docs(x): ` header of exactly N characters."""
    return "docs(x): " + "a" * (n - len("docs(x): "))


RULE_CASES = [
    # (rule, refused, passed)
    ("header-max-length", header(101), header(100)),
    ("header-max-length", "feat: " + "\U0001f600" * 48, "feat: " + "\U0001f600" * 47),  # UTF-16 units
    ("header-trim", "feat: add a thing ", "feat: add a thing"),
    ("header-trim", " feat: add a thing", "feat: add a thing"),
    ("type-empty", "add a thing", "feat: add a thing"),
    ("type-empty", ": add a thing", "feat: add a thing"),
    ("type-case", "Feat: add a thing", "feat: add a thing"),
    ("type-case", "FEAT: add a thing", "fix: add a thing"),
    ("type-enum", "wip: add a thing", "feat: add a thing"),
    ("type-enum", "features: add a thing", "feat: add a thing"),
    ("subject-empty", "feat: ", "feat: a"),
    ("subject-empty", "docs(x):", "docs(x): a"),
    ("subject-case", "feat: Add a thing", "feat: add a thing"),
    ("subject-case", "feat: ADD A THING", "feat: add a THING"),
    ("subject-case", "feat: WH7 increment landed", "feat: land WH7 increment"),
    ("subject-case", "feat: Start Case Words", "feat: lower case words"),
    ("subject-case", "feat: PascalCase", "feat: camelCase"),
    ("subject-case", "feat: Édition", "feat: édition"),
    ("subject-full-stop", "feat: add a thing.", "feat: add a thing"),
    ("subject-full-stop", "feat: add a thing.", "feat: add a thing..."),
    ("body-max-line-length", "feat: x\n\n" + "b" * 101, "feat: x\n\n" + "b" * 100),
    ("body-max-line-length", "feat: x\n\nshort\n" + "b" * 101, "feat: x\n\nsee https://example.invalid/" + "p" * 120),
    ("footer-max-line-length", "feat: x\n\nRefs: " + "f" * 95, "feat: x\n\nRefs: " + "f" * 94),
    ("footer-max-line-length", "feat: x\n\nRefs: #1\n" + "f" * 101,
     "feat: x\n\nRefs: #1\nsee https://example.invalid/" + "p" * 120),
]


@pytest.mark.parametrize("rule,bad,good", RULE_CASES)
def test_each_rule_refuses_and_passes(rule, bad, good):
    assert refuses(bad, rule), f"{rule} did not refuse {bad!r}: {lint(bad)}"
    assert not refuses(good, rule), f"{rule} refused {good!r}: {lint(good)}"
    assert lint(good)[0] == [], f"the passing message {good!r} broke another rule: {lint(good)}"


def test_every_rule_of_the_configuration_has_a_case():
    covered = {r for r, _, _ in RULE_CASES} | {"body-leading-blank", "footer-leading-blank"}
    assert covered == set(T.RULES), set(T.RULES) ^ covered


@pytest.mark.parametrize("kind", ["build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor",
                                  "revert", "style", "test"])
def test_every_type_of_the_enum_passes(kind):
    assert lint(f"{kind}(scope): a thing") == ([], [])


def test_the_enum_is_exactly_commitlints():
    assert T.TYPES == ["build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert",
                       "style", "test"]


def test_scope_has_no_rule_and_a_breaking_mark_is_allowed():
    for m in ("docs(ABC-0001,ABC-0002): note", "chore(Agenda items): note", "feat(a)(b): note",
              "feat!: drop it", "feat(api)!: drop it", "feat(): note"):
        assert lint(m) == ([], []), m


def test_subject_case_leaves_quoted_and_non_letter_starts_alone():
    for m in ("feat: 3 files", "feat: `Code` first", "feat: _x", "feat: \"Quoted\" thing",
              "feat: add `Code` Words"):
        assert lint(m)[0] == [], m


# --- the warnings print and never fail --------------------------------------------------------------

def test_warnings_are_reported_and_do_not_fail(tmp_path):
    assert lint("feat: x\nbody with no blank line") == ([], ["body-leading-blank"])
    assert lint("feat: x\n\nbody\nRefs: #1") == ([], ["footer-leading-blank"])
    assert lint("feat: x\n\nbody\n\nRefs: #1") == ([], [])
    f = tmp_path / "m"
    f.write_text("feat: x\nbody with no blank line\n")
    p = subprocess.run([sys.executable, str(TOOL), str(f)], capture_output=True, text=True)
    assert p.returncode == 0 and "body-leading-blank" in p.stderr, (p.returncode, p.stderr)


# --- default ignores --------------------------------------------------------------------------------

IGNORED = ["Merge branch 'topic' into main", "Merge pull request #1 from a/b", "Merge tag 'v1.0'",
           "Merge remote-tracking branch 'origin/main'", "Merged PR 12: a thing", "Automatic merge failed",
           "Auto-merged a into b", "Revert \"feat: a thing\"", "revert: a thing", "Reapply \"a thing\"",
           "fixup! feat: a thing", "squash! feat: a thing", "amend! feat: a thing", "1.2.3",
           "v1.2.3-rc.1", "chore(release): 1.2.3 [skip ci]", "chore: 1.2.3"]
NOT_IGNORED = ["Merging things", "Reverting a thing", "fixup feat: a thing", "1.2.3.4", "1.2",
               "Revertx a thing", "Merge branches"]


@pytest.mark.parametrize("m", IGNORED)
def test_default_ignores_pass(m):
    assert lint(m) == ([], []), m


@pytest.mark.parametrize("m", NOT_IGNORED)
def test_near_misses_of_the_ignores_are_checked(m):
    assert lint(m)[0], f"{m!r} was ignored"


def test_an_empty_message_passes():
    assert lint("") == ([], [])
    assert T.lint_text("   \n") == ([], [])


# --- git's own text is not the message ---------------------------------------------------------------

def test_comment_and_scissors_lines_are_stripped():
    assert lint("feat: x\n\n# " + "c" * 150 + "\n# another") == ([], [])
    assert lint("# Please enter a message\nfeat: x") == ([], [])
    msg = "feat: x\n\n# ------------------------ >8 ------------------------\ndiff --git a/f b/f\n+" + "z" * 150
    assert lint(msg) == ([], [])
    # the near-miss: a line that only LOOKS like the scissors line is a comment, not a cut
    assert lint("feat: x\n\nbody\n\n" + "z" * 150 + "\n# ------------------------ >8 ------------------------")[0] \
        == ["body-max-line-length"]


def test_a_configured_comment_character_and_its_scissors_line():
    msg = "feat: x\n\n; " + "c" * 150 + "\n; ------------------------ >8 ------------------------\n" + "z" * 150
    assert T.lint_text(msg + "\n", ";") == ([], [])
    # with `#` as the comment character, the same text is a long body
    assert [r for r, _ in T.lint_text(msg + "\n", "#")[0]] == ["body-max-line-length"]


def test_gpg_lines_are_not_the_message():
    assert lint("feat: x\n\ngpg: " + "s" * 150) == ([], [])


# --- the command line and the repository rules ------------------------------------------------------

def run_tool(args, cwd, env=None, stdin=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=cwd, env=e, capture_output=True,
                          text=True, input=stdin)


def test_direct_mode_exit_codes_and_output(tmp_path):
    f = tmp_path / "m"
    f.write_text("Add things.\n")
    p = run_tool([str(f)], tmp_path)
    assert p.returncode == 1
    for rule in ("type-empty", "subject-empty"):
        assert rule in p.stderr, p.stderr
    assert "hint:" in p.stderr
    f.write_text("feat: add things\n")
    assert run_tool([str(f)], tmp_path).returncode == 0
    assert run_tool(["-"], tmp_path, stdin="Add things\n").returncode == 1
    assert run_tool([str(tmp_path / "missing")], tmp_path).returncode == 2
    assert run_tool([], tmp_path).returncode == 2
    assert run_tool(["--hook", "pre-commit", str(f)], tmp_path).returncode == 2


def test_a_refused_merge_message_is_told_the_form_that_passes(tmp_path):
    f = tmp_path / "m"
    f.write_text("Merge the two lots\n")
    p = run_tool([str(f)], tmp_path)
    assert p.returncode == 1 and '"Merge ... into ..."' in p.stderr, p.stderr
    f.write_text("Merge the two lots into main\n")
    assert run_tool([str(f)], tmp_path).returncode == 0, "the form the hint names must pass"
    f.write_text("Add things.\n")
    assert "Merge" not in run_tool([str(f)], tmp_path).stderr, "only a merge is told about merges"


@pytest.fixture
def fleet(tmp_path):
    """A repository, a stub fleet-decl that answers from STUB_* variables, and a manifest file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "fleet-decl").write_text(
        "#!/bin/sh\n"
        'if [ "$1" = --project ]; then exit "${STUB_PROJECT_RC:-0}"; fi\n'
        'if [ "$1" = --decls ]; then\n'
        '  [ -n "${STUB_TAGS:-}${STUB_CONVENTION:-}" ] || exit 1\n'
        '  [ -z "${STUB_TAGS:-}" ] || printf "tags\\t%s\\n" "$STUB_TAGS"\n'
        '  [ -z "${STUB_CONVENTION:-}" ] || printf "commitConvention\\t%s\\n" "$STUB_CONVENTION"\n'
        '  exit 0\n'
        'fi\n'
        "exit 1\n")
    (stub / "fleet-decl").chmod(0o755)
    record = tmp_path / "mani.yaml"
    record.write_text("projects: {}\n")
    msg = tmp_path / "msg"
    msg.write_text("Add things.\n")      # refused wherever the hook applies

    def hook(env=None, path=None):
        e = {"PATH": f"{stub}:{os.environ['PATH']}", "FLEET_RECORD": str(record)}
        e.update(env or {})
        return run_tool(["--hook", "commit-msg", str(msg)], repo, e)
    return types_ns(repo=repo, hook=hook, stub=stub, record=record, msg=msg, tmp=tmp_path)


def types_ns(**kw):
    import types
    return types.SimpleNamespace(**kw)


def test_hook_applies_to_a_fleet_member(fleet):
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal, web]"})
    assert p.returncode == 1 and "type-empty" in p.stderr, (p.returncode, p.stderr)


def test_hook_is_silent_outside_the_fleet(fleet):
    p = fleet.hook({"STUB_PROJECT_RC": "1"})
    assert (p.returncode, p.stdout, p.stderr) == (0, "", ""), "a repository the manifest lacks was linted"
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal, upstream]"})
    assert (p.returncode, p.stderr) == (0, ""), "an upstream clone was linted"
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_TAGS": "[upstreamish]"})
    assert p.returncode == 1, "tags must match whole words only"


def test_a_repository_keeping_its_own_convention_is_skipped(fleet):
    """A repository whose owners keep a commit convention of their own declares `commitConvention:
    own` on its manifest entry, which turns the hook off there, with or without tags beside it."""
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal, games]", "STUB_CONVENTION": "own"})
    assert (p.returncode, p.stdout, p.stderr) == (0, "", ""), "commitConvention: own was linted"
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_CONVENTION": "own"})
    assert (p.returncode, p.stderr) == (0, ""), "commitConvention: own with no tags was linted"
    p = fleet.hook({"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal]", "STUB_CONVENTION": "owner"})
    assert p.returncode == 1, "only the value own may skip"


def test_hook_refuses_when_the_manifest_cannot_be_read(fleet):
    p = fleet.hook({"STUB_PROJECT_RC": "2"})
    assert p.returncode == 2 and "manifest could not be read" in p.stderr, (p.returncode, p.stderr)


def test_a_machine_with_no_fleet_is_silent(fleet, tmp_path):
    bare = tmp_path / "bin-nofleet"
    bare.mkdir()
    p = run_tool(["--hook", "commit-msg", str(fleet.msg)], fleet.repo,
                 {"PATH": str(bare), "FLEET_RECORD": str(fleet.record)})
    assert (p.returncode, p.stderr) == (0, ""), "no fleet-decl on PATH must pass silently"
    fleet.record.unlink()
    p = fleet.hook({"STUB_PROJECT_RC": "2"})
    assert (p.returncode, p.stderr) == (0, ""), "no manifest file must pass silently"


COMMITLINT_FILES = ["commitlint.config.js", "commitlint.config.cjs", "commitlint.config.mjs",
                    "commitlint.config.ts", "commitlint.config.cts", "commitlint.config.mts",
                    ".commitlintrc", ".commitlintrc.json", ".commitlintrc.yaml", ".commitlintrc.yml",
                    ".commitlintrc.js", ".commitlintrc.cjs", ".commitlintrc.mjs", ".commitlintrc.ts",
                    ".commitlintrc.cts", ".commitlintrc.mts"]


@pytest.mark.parametrize("name", COMMITLINT_FILES)
def test_a_repository_with_its_own_commitlint_configuration_is_skipped(fleet, name):
    env = {"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal]"}
    assert fleet.hook(env).returncode == 1
    (fleet.repo / name).write_text("{}\n")
    p = fleet.hook(env)
    assert (p.returncode, p.stdout, p.stderr) == (0, "", ""), f"{name} did not skip"


def test_a_commitlint_key_in_package_json_or_yaml_skips(fleet):
    env = {"STUB_PROJECT_RC": "0", "STUB_TAGS": "[internal]"}
    (fleet.repo / "package.json").write_text(json.dumps({"name": "x", "devDependencies": {}}))
    assert fleet.hook(env).returncode == 1, "a package.json without the key must not skip"
    (fleet.repo / "package.json").write_text(json.dumps({"name": "x", "commitlint": {"extends": ["a"]}}))
    assert fleet.hook(env).returncode == 0
    (fleet.repo / "package.json").write_text("{ not json")
    assert fleet.hook(env).returncode == 1, "an unreadable package.json is no declaration"
    (fleet.repo / "package.yaml").write_text("name: x\ncommitlint:\n  extends: [a]\n")
    assert fleet.hook(env).returncode == 0


def test_the_skip_needs_no_manifest(fleet):
    (fleet.repo / "commitlint.config.mjs").write_text("export default {};\n")
    p = fleet.hook({"STUB_PROJECT_RC": "2"})
    assert (p.returncode, p.stderr) == (0, ""), "a repository running commitlint needs no manifest answer"


def test_the_python_fleet_decl_runs_in_process(fleet, tmp_path):
    """The real fleet-decl, against a record naming the repository: a member is linted, another is not."""
    real = tmp_path / "realbin"
    real.mkdir()
    shutil.copy(FLEET_DECL, real / "fleet-decl")
    (real / "fleet-decl").chmod(0o755)
    fleet.record.write_text(f"projects:\n  repo:\n    scope: {fleet.repo}\n    tags: [internal]\n")
    env = {"PATH": f"{real}:{os.environ['PATH']}"}
    assert fleet.hook(env).returncode == 1
    fleet.record.write_text(f"projects:\n  other:\n    scope: {fleet.tmp}/elsewhere\n")
    assert fleet.hook(env).returncode == 0
    fleet.record.write_text(f"projects:\n  repo:\n    scope: {fleet.repo}\n    tags: [internal]\n"
                            "    commitConvention: own\n")
    assert fleet.hook(env).returncode == 0, "the real fleet-decl's commitConvention: own did not skip"
    fleet.record.write_text(f"projects:\n  repo:\n    scope: {fleet.repo}\n    tags: [internal, upstream]\n")
    assert fleet.hook(env).returncode == 0, "the real fleet-decl's upstream tag did not skip"


# --- the fixture sample: verdicts commitlint itself gave ------------------------------------------------

SAMPLES = json.loads(SAMPLE.read_text())["messages"]


@pytest.mark.parametrize("case", SAMPLES, ids=[c["name"] for c in SAMPLES])
def test_sample_verdicts_match_commitlints(case):
    errors, warnings = lint(case["message"])
    assert (not errors, errors, warnings) == (case["valid"], case["errors"], case["warnings"])


def test_the_sample_is_not_trivial():
    valid = [c for c in SAMPLES if c["valid"]]
    assert 20 <= len(SAMPLES) <= 60 and 5 <= len(SAMPLES) - len(valid) and len(valid) >= 5
    refused = {r for c in SAMPLES for r in c["errors"]}
    assert {"subject-case", "header-max-length", "body-max-line-length", "footer-max-line-length",
            "subject-full-stop", "type-empty", "type-enum", "type-case", "subject-empty"} <= refused


def test_sample_through_the_command_line(tmp_path):
    f = tmp_path / "m"
    for case in SAMPLES:
        f.write_text(case["message"])
        p = run_tool([str(f)], tmp_path)
        assert p.returncode == (0 if case["valid"] else 1), (case["name"], p.stderr)


# --- the wiring: the hook block of dot_gitconfig, run by git ------------------------------------------

@pytest.fixture
def wired(tmp_path):
    home = tmp_path / "home"
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True)
    shutil.copy(TOOL, bindir / HOOK)
    shutil.copy(LAUNCHER, bindir / "hook-launcher")
    for f in bindir.iterdir():
        f.chmod(0o755)
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "fleet-decl").write_text("#!/bin/sh\n[ \"$1\" = --project ] && exit 0\n"
                                     "[ \"$2\" = tags ] && echo '[internal]' && exit 0\nexit 1\n")
    (stub / "fleet-decl").chmod(0o755)
    record = tmp_path / "mani.yaml"
    record.write_text("projects: {}\n")
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n")
    for key in ("command", "event"):
        val = subprocess.run(["git", "config", "--file", str(GITCONFIG), "--get", f"hook.{HOOK}.{key}"],
                             capture_output=True, text=True)
        assert val.returncode == 0, f"dot_gitconfig declares no hook.{HOOK}.{key}"
        subprocess.run(["git", "config", "--file", str(cfg), f"hook.{HOOK}.{key}", val.stdout.strip()],
                       check=True)
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.pop("DOTFILES_MISE_SHIMS", None)
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(cfg), GIT_CONFIG_NOSYSTEM="1", GIT_EDITOR="true",
             XDG_CONFIG_HOME=str(home / ".config"), FLEET_RECORD=str(record),
             PATH=f"{stub}:{os.environ['PATH']}")
    repo = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(repo)], env=e, check=True)
    return repo, e


def commit(e, repo, *args):
    return subprocess.run(["git", "commit", "-q", "--allow-empty", *args], cwd=repo, env=e,
                          capture_output=True, text=True)


def test_git_refuses_a_bad_subject_and_takes_a_good_one(wired):
    repo, e = wired
    p = commit(e, repo, "-m", "Add things.")
    assert p.returncode != 0 and "type-empty" in p.stderr, (p.returncode, p.stderr)
    p = commit(e, repo, "-m", "feat: Add things")
    assert p.returncode != 0 and "subject-case" in p.stderr, p.stderr
    assert commit(e, repo, "-m", "feat(widget): add things").returncode == 0
    assert commit(e, repo, "-m", "Merge branch 'x' into main").returncode == 0, "a default ignore"


def test_git_applies_its_comment_character(wired):
    repo, e = wired
    subprocess.run(["git", "config", "core.commentChar", ";"], cwd=repo, env=e, check=True)
    comment = "; " + "c" * 150
    assert commit(e, repo, "-m", "feat: add things", "-m", comment, "--cleanup=verbatim").returncode == 0
    subprocess.run(["git", "config", "--unset", "core.commentChar"], cwd=repo, env=e, check=True)
    p = commit(e, repo, "-m", "feat: add things", "-m", comment, "--cleanup=verbatim")
    assert p.returncode != 0 and "body-max-line-length" in p.stderr, "with `#`, `;` text is body"


def test_git_runs_it_in_a_repository_with_commitlint(wired):
    repo, e = wired
    (repo / "commitlint.config.mjs").write_text("export default {};\n")
    assert commit(e, repo, "-m", "Add things.").returncode == 0


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
