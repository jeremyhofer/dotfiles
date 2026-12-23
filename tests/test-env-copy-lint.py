#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for env-copy-lint, which refuses a test that takes the whole environment.

Every environment pattern below is TEXT in a fixture file, parsed and never run. The values planted
beside them are made up at run time; no output may hold one. The tool is run in a small environment
built here, and each repository is a fixture of its own.

Run: python3 tests/apply-suites.py run suite-env-copy-lint
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "private_dot_local" / "bin" / "executable_env-copy-lint"
LIST = ".env-copy-allow"
MARK = "zz" + "-planted-" + "value"
# A fixture's script starts with these, built here so that this file's strings hold no script.
BANG = "#" + "!"
IMP = "imp" + "ort"


class Repo:
    def __init__(self, top, home):
        self.top = top
        self.env = {"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        self.said = ""
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        done = subprocess.run(["git", *args], cwd=str(self.top), env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, "git {} failed: {}".format(args[0], done.stderr)
        return done.stdout

    def write(self, name, text, stage=True):
        file = self.top / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        if stage:
            self.git("add", "-f", "--", name)

    def commit(self, message="c"):
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)

    def lint(self, *args, rc=0):
        done = subprocess.run([sys.executable, str(TOOL), *args], cwd=str(self.top), env=self.env,
                              capture_output=True, text=True, timeout=60)
        self.said = done.stdout + done.stderr
        assert MARK not in self.said, "the output holds a planted value"
        assert "Traceback" not in self.said, self.said
        assert done.returncode == rc, self.said
        return self.said


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "repo").mkdir()
    return Repo(tmp_path / "repo", tmp_path / "home")


def py(body):
    head = "".join("%s %s\n" % (IMP, m) for m in ("os", "subprocess", "json", "pprint"))
    return head + "ZZ = '%s'\n%s\n" % (MARK, body)


# Each body holds exactly one finding, on a line that also holds the planted value.
PYTHON_BAD = {
    "env-arg": "subprocess.run([ZZ], env=os.environ)",
    "dict-copy": "e = dict(os.environ); ZZ",
    "dict-copy-more": "e = dict(os.environ, A=ZZ)",
    "method-copy": "e = os.environ.copy(); ZZ",
    "splat": "e = {**os.environ, 'A': ZZ}",
    "union": "e = os.environ | {'A': ZZ}",
    "union-reversed": "e = {'A': ZZ} | os.environ",
    "update": "e = {'A': ZZ}; e.update(os.environ)",
    "comprehension": "e = {k: v for k, v in os.environ.items() if k != ZZ}",
    "comprehension-not-in": "e = {k: os.environ[k] for k in os.environ if k not in (ZZ,)}",
    "bytes": "e = dict(os.environb); ZZ",
    "bare-print": "print(os.environ, ZZ)",
    "f-string": "print(f'{os.environ} {ZZ}')",
    "pformat": "s = pprint.pformat(os.environ) + ZZ",
    "json": "s = json.dumps(dict(os.environ)) + ZZ",
    "bare-assert": "assert not os.environ, ZZ",
    "assert-membership": "assert ZZ in os.environ",
    "assert-get": "assert os.environ.get(ZZ) == '1'",
    "assert-pop": "assert os.environ.pop(ZZ, None)",
    "assert-setdefault": "assert os.environ.setdefault('A', ZZ) is None",
    "assert-not-in": "assert ZZ not in os.environ",
    "assert-in-message": "assert ZZ, os.environ.get(ZZ)",
    "unittest-in": "self.assertIn(ZZ, os.environ)",
    "unittest-names": "self.assertEqual({}, os.environ, ZZ)",
    "read-under-an-f-string": "e = [os.environ[f'{k}'] for k in os.environ]; ZZ",
    "getenv-loop": "e = [os.getenv(k) for k in os.environ]; ZZ",
    "splat-call": "dict(**os.environ); ZZ",
    "splat-second": "dict({}, **os.environ); ZZ",
    "update-splat": "e = {}; e.update(**os.environ); ZZ",
    "union-assign": "e = {}; e |= os.environ; ZZ",
    "list-items": "print(list(os.environ.items()), ZZ)",
    "for-items": "for k, v in os.environ.items():\n    pass  # " + "x",
    "attribute": "self.env = os.environ; ZZ",
    "returned": "def f():\n    return os.environ  # " + "x",
    "keys-view": "k = os.environ.keys(); ZZ",
    "names-then-values": "e = {k: os.environ[k] for k in sorted(os.environ)}; ZZ",
    "loop-then-values": "for k in list(os.environ):\n    e[k] = os.environ.get(k)  # " + "x",
    "assert-names": "assert ZZ in sorted(os.environ)",
    "bound-method": "g = os.environ.get; ZZ",
    "getattr": "e = getattr(os, 'environ'); ZZ",
    "star-import": "from os " + IMP + " *\ne = dict(environ); ZZ",
    "patch-as": "with mock.patch.dict(os.environ, {'A': ZZ}) as e:\n    pass",
    "sh-c-env": "subprocess.run(['sh', '-c', 'env'], input=ZZ)",
    "bash-lc-env": "subprocess.run(['bash', '-lc', 'env'], input=ZZ)",
    "run-string": "subprocess.run('env', input=ZZ)",
    "os-system": "os.system('env'); ZZ",
    "os-popen": "os.popen('printenv | cat'); ZZ",
    "shell-true": "subprocess.check_output('set; true', shell=True, input=ZZ)",
    "python-c": "subprocess.run([sys.executable, '-c', 'import os; print(os.environ)'], input=ZZ)",
    "python-c-name": "subprocess.run(['python3', '-Ic', 'from os import environ; print(dict(environ))'], input=ZZ)",
    "sh-c-f-string": "subprocess.run(['sh', '-c', f'env > {ZZ}'])",
    "subprocess-as": IMP + " subprocess as sp\nsp.run('env', input=ZZ)",
    "nohup-env": "subprocess.run(['nohup', 'env'], input=ZZ)",
    "timeout-env": "subprocess.run(['timeout', '5', 'env'], input=ZZ)",
    "exec-env": "os.execvp('env', ['env']); ZZ",
    "alias-env": "e = os.environ\nsubprocess.run([ZZ], env=e)",
    "alias-print": "def f():\n    e = os.environ\n    print(e, ZZ)",
    "module-alias": "E = os.environ\ndef f():\n    subprocess.run([ZZ], env=E)",
    "from-import": "from os " + IMP + " environ as E\nsubprocess.run([ZZ], env=E)",
    "os-alias": IMP + " os as o\ne = dict(o.environ); ZZ",
    "kwargs-dict": "kw = {'env': os.environ, 'a': ZZ}",
    "kwargs-item": "kw = {}\nkw['env'] = os.environ  # " + "x",
    "exec": "os.execve(ZZ, [ZZ], os.environ)",
    "argv-env": "subprocess.run(['env'], capture_output=True, input=ZZ)",
    "argv-printenv": "subprocess.run(['/usr/bin/printenv'], input=ZZ)",
    "script-in-string": "STUB = '" + BANG + "/bin/sh\\n/usr/bin/env > \"{out}\" # ' + ''\nZZ",
    "python-in-string": "STUB = '" + IMP + " os\\ne = dict(os.environ)\\n'; ZZ",
    "python-in-f-string": "STUB = f'" + IMP + " os\\nlog({{\"env\": dict(os.environ), \"a\": {ZZ!r}}})\\n'",
    "placeholder-interpreter": "STUB = f'" + BANG + "{ZZ}\\n" + IMP + " os\\ne = dict(os.environ)\\n'",
    "shebang-in-f-string": "STUB = f'" + BANG + "/bin/sh\\nenv > {ZZ}\\n'",
}
PYTHON_GOOD = [
    "x = os.environ['A']; y = os.environ.get('A', ZZ); 'A' in os.environ; 'A' not in os.environ",
    "os.environ['A'] = ZZ; os.environ.pop('A', None); del os.environ['A']; os.environ.setdefault('A', ZZ)",
    "e = {'PATH': os.environ['PATH'], 'A': ZZ}\nsubprocess.run([ZZ], env=e)\nprint(e)",
    "with mock.patch.dict(os.environ, {'A': ZZ}):\n    pass",
    "@mock.patch.dict(os.environ, {'A': ZZ}, clear=True)\ndef f():\n    pass",
    "assert os.environ['A'] == ZZ",
    "def f():\n    e = dict(PATH=ZZ)\n    print(e)",
    "S = 'e = dict(os.environ) is only text here ' + ZZ",
    "subprocess.run(['env', '-i', 'A=1', 'true'], input=ZZ)",
    "subprocess.run(['sh', '-c', 'echo env'], input=ZZ); os.system('printenv A')",
    "subprocess.run(['python3', '-c', 'import os; os.environ.get(1)'], input=ZZ)",
    "cli(['set']); NAMES = ['env', ZZ]",
    "names = sorted(os.environ); print(list(os.environ.keys()), set(os.environ), ZZ)",
    "for k in [k for k in os.environ if k.startswith('A_')]:\n    del os.environ[k]",
    "for k in os.environ:\n    print(k, ZZ)",
    "os.environ.update({'A': ZZ})",
    "self.assertEqual(os.environ.get('A'), ZZ); self.assertTrue('A' in os.environ)",
]
NODE_BAD = {
    "spread": "run({ env: { ...process.env, A: '%s' } });",
    "whole": "spawn('x', { env: process.env }); // %s",
    "assign": "const e = Object.assign({}, process.env, { A: '%s' });",
    "print": "console.log(process.env, '%s');",
    "rest": "const { A, ...rest } = process.env; const z = '%s';",
    "destructure": "const { A } = process.env; const z = '%s';",
    "second-line": "const z = '%s'; const e = {\n  ...process.env,\n};",
    "keys": "const k = Object.keys(process.env); // %s",
    "for-in": "for (const k in process.env) {} // %s",
    "typeof": "const t = typeof process.env; // %s",
    "between-globs": "glob('src/*.ts'); f(process.env, '%s'); glob('**/x.ts');",
    "after-regex": "const r = /a\\/*/; f(process.env, '%s'); // */",
    "in-template": "const s = `a ${JSON.stringify(process.env)} b %s`;",
    "after-url": "const u = 'http://x'; f(process.env, '%s');",
    "from-process": "const { env } = process; const z = '%s';",
    "from-require": "const { env } = require('node:process'); const z = '%s';",
    "import-env": "import {env} from 'node:process'; const z = '%s';",
    "import-env-as": "import { argv, env as e } from 'process'; const z = '%s';",
    "bracket": "f(process['env'], '%s');",
    "namespace": "import * as p from 'node:process'; f(p.env, '%s');",
    "default-import": "import p from 'node:process'; f(p.env, '%s');",
    "destructure-default": "const { argv, env = {} } = process; const z = '%s';",
    "destructure-nested": "const { stdout: { x }, env } = process; const z = '%s';",
    "after-increment": "i++ / 2; f(process.env, '%s'); y / 1;",
    "after-condition": "if (x) /\"/.test(y); f(process.env, '%s'); if (x) /\"/.test(z);",
    "after-keyword-property": "a.in / 2; f(process.env, '%s'); y / 1;",
    "alias": "const p = process; f(p.env, '%s');",
    "exec-sync": "execSync('env'); const z = '%s';",
    "exec-file": "execFileSync('sh', ['-c', 'env']); const z = '%s';",
    "spawn-printenv": "spawnSync('printenv'); const z = '%s';",
}
NODE_GOOD = [
    "const a = process.env.A ?? '%s'; process.env['B'] = a; delete process.env.C;",
    "const a = process.env?.A; const b = process.env[name]; const z = '%s';",
    "if ('A' in process.env) { Object.hasOwn(process.env, 'A'); } // %s",
    "if (k in process.env) {} // %s",
    "// {...process.env} %s\n/* env: process.env */",
    "const e = { PATH: process.env.PATH, A: '%s' };",
    "const t = 'f(process.env) %s'; const u = `env: process.env`; const r = /process.env/;",
    "const x = a / 2; const y = \"it's\"; const z = b / c; // %s",
    "regex.exec('a'); execSync('ls env'); spawnSync('env', ['A=1', 'true']); // %s",
]
SHELL_BAD = {
    "env": "env # %s",
    "env-redirect": "x='%s'; env > \"$out\"",
    "env-path": "/usr/bin/env > '%s'",
    "env-pipe": "env | grep '%s'",
    "env-subst": "x=\"$(env) %s\"",
    "env-flags": "env -0 >'%s'",
    "printenv": "printenv > '%s'",
    "export-p": "export -p > '%s'",
    "set": "set > '%s'",
    "set-semicolon": "x='%s'; set; true",
    "declare-x": "declare -x > '%s'",
    "typeset-x": "typeset -x > '%s'",
    "continued": "x='%s' \\\n  env",
    "heredoc-script": "cat > stub <<'EOF'\n" + BANG + "/bin/sh\nenv > '%s'\nEOF",
    "after-ansi-quote": "x=$'don\\'t'; env > '%s'",
    "after-array": "y=(a \"b)\" c); env > '%s'",
    "in-default": "x='%s'; : \"${y:-$(env)}\"",
    "in-array": "a=($(env)); x='%s'",
    "bash-lc": "bash -lc 'env' '%s'",
    "sh-ec": "sh -ec 'printenv' '%s'",
    "eval": "eval 'env > x' # %s",
    "trap": "trap 'env >&2' EXIT # %s",
    "timeout": "timeout 5 env > '%s'",
    "timeout-flags": "timeout -k 2 -s KILL 5s sh -c env > '%s'",
    "timeout-gnu-name": "gtimeout 5 env > '%s'",
    "nice": "nice -n 5 env > '%s'",
    "sudo-flags": "sudo -E -u root env > '%s'",
    "time-p": "time -p env > '%s'",
    "exec-a": "exec -a x env > '%s'",
    "xargs": "xargs -0 env > '%s'",
    "ksh-c": "ksh -c env > '%s'",
    "env-split": "env -S 'sh -c env' > '%s'",
    "function-word": "function f { env > '%s'; }",
    "env-runs-shell": "env A=1 sh -c 'env' > '%s'",
    "fed-to-bash": "bash <<'EOF'\nenv\nEOF\n# %s",
    "piped-heredoc": "cat <<'EOF' | bash\nenv\nEOF\n# %s",
    "subst-in-heredoc": "cat <<EOF\n$(env)\nEOF\n# %s",
    "python-c": "python3 -c 'import os; print(os.environ)' '%s'",
    "uv-python-c": "uv run python -c 'import os; print(dict(os.environ))' '%s'",
    "after-case": "case x in a) env > '%s' ;; esac",
}
SHELL_GOOD = [
    "env A=1 true '%s'",
    "env -i PATH=/bin sh -c 'true' '%s'",
    "env -u A true '%s'",
    BANG + "/usr/bin/env bash\nset -eu\nset -- '%s'\nexport A=1\ndeclare -x B=2",
    "printenv A # %s",
    "# env\necho 'env' \"printenv %s\"",
    "cat <<EOF\nenv\nset\n%s\nEOF",
    "case \"$x\" in env|set) echo '%s' ;; printenv) : ;; esac",
    "x=$'don\\'t env'; y=(env \"b)\" printenv); echo \"${y:-env}\" '%s'",
    "echo \"$((1 + (2)))\" \"${x//\\'/}\" '%s'; [[ $x =~ ^(a|b)$ ]]",
    "eval \"$cmd\"; trap - EXIT; trap 'rm -f x' EXIT; timeout 5 ls env '%s'",
    "python3 -c 'import os; os.environ.get(1)' '%s'",
    "nice -n 5 ls env; sudo -u env true; command -v env; exec 3>&1; xargs rm env '%s'",
    "cat <<EOF && bash x\nenv don't\nEOF\n# %s",
    "git config set a.b '%s'; command -v env; x=$((1 + 2)); echo ${#x}",
]


def findings(said):
    return [line for line in said.splitlines() if line.startswith("tests/") and ": " in line
            and line.split(":")[1].isdigit()]


@pytest.mark.parametrize("case", sorted(PYTHON_BAD))
def test_a_python_pattern_is_found(repo, case):
    repo.write("tests/test_x.py", py(PYTHON_BAD[case]))
    found = findings(repo.lint("--all", rc=1))
    # an alias is a use where it is made and again where it is used
    assert len(found) == (2 if "alias" in case and case != "os-alias" else 1), repo.said
    assert "cure:" in found[0]


@pytest.mark.parametrize("body", PYTHON_GOOD)
def test_reading_one_name_or_building_a_small_mapping_passes(repo, body):
    repo.write("tests/test_x.py", py(body))
    assert findings(repo.lint("--all")) == []


@pytest.mark.parametrize("case", sorted(NODE_BAD))
def test_a_node_pattern_is_found(repo, case):
    repo.write("tests/x.test.ts", NODE_BAD[case] % MARK + "\n")
    assert len(findings(repo.lint("--all", rc=1))) == 1, repo.said


@pytest.mark.parametrize("body", NODE_GOOD)
def test_node_reads_of_one_name_pass(repo, body):
    repo.write("tests/x.test.ts", body % MARK + "\n")
    repo.lint("--all")


@pytest.mark.parametrize("case", sorted(SHELL_BAD))
def test_a_shell_pattern_is_found(repo, case):
    repo.write("tests/test-x.sh", BANG + "/bin/sh\n" + SHELL_BAD[case] % MARK + "\n")
    assert len(findings(repo.lint("--all", rc=1))) == 1, repo.said


@pytest.mark.parametrize("body", SHELL_GOOD)
def test_shell_that_lists_no_environment_passes(repo, body):
    repo.write("tests/test-x.sh", body % MARK + "\n")
    repo.lint("--all")


def test_a_finding_names_the_file_and_the_line(repo):
    repo.write("tests/test_x.py", (IMP + " os\n\n\ne = dict(os.environ)  # %s\n") % MARK)
    assert findings(repo.lint("--all", rc=1))[0].startswith("tests/test_x.py:4: ")


def test_only_test_paths_are_read_and_an_include_line_adds_more(repo):
    repo.write("scripts/smoke.sh", BANG + "/bin/sh\nenv\n")
    repo.lint("--all")
    repo.write(LIST, "include: scripts/*.sh\n")
    repo.lint("--all", rc=1)
    assert "scripts/smoke.sh:2:" in repo.said


def test_a_shebang_tells_the_language_of_a_file_with_no_suffix(repo):
    repo.write("tests/stub", BANG + "/usr/bin/env python3\n" + IMP + " os\ne = dict(os.environ)\n")
    repo.lint("--all", rc=1)


@pytest.mark.parametrize("name", ["tests/test_x.py", "tests/x.test.js", "tests/x.sh"])
def test_a_file_that_is_not_text_does_not_crash(repo, name):
    (repo.top / "tests").mkdir()
    (repo.top / name).write_bytes(b"\xff\xfe\x00 environ env\n")
    repo.git("add", "-f", "--", name)
    done = subprocess.run([sys.executable, str(TOOL), "--all"], cwd=str(repo.top), env=repo.env,
                          capture_output=True, text=True, timeout=60)
    assert "Traceback" not in done.stdout + done.stderr


@pytest.mark.parametrize("body", ["def f(:\n    os.environ %s\n", "x = '\x00' # environ %s\n",
                                  "x = " + "(" * 500 + " environ %s\n"])
def test_a_file_that_cannot_be_parsed_is_refused(repo, body):
    repo.write("tests/test_x.py", body % MARK)
    repo.write(LIST, "tests/test_x.py use 9\n")
    assert "cannot be parsed" in repo.lint("--staged", rc=1)


@pytest.mark.parametrize("body", [
    "x='%s\n", 'x="%s\n', "x=$'%s\n", "y=(a %s\n", "x=$(echo %s\n", "x=${y:-%s\n", "cat <<EOF\n%s\n", "echo %s )\n",
    "case a in a) : ; # %s\n", "x=`echo %s\n",
])
def test_shell_the_reader_cannot_follow_is_refused_by_name(repo, body):
    repo.write("tests/test-x.sh", body % MARK)
    said = repo.lint("--all", rc=1)
    assert "tests/test-x.sh" in said and "cannot be followed" in said
    repo.write(LIST, "tests/test-x.sh unread 9\n")
    assert "cannot be followed" in repo.lint("--staged", rc=1)


@pytest.mark.parametrize("body", ["const s = '%s\n", "const s = `%s\n", "/* %s\n"])
def test_javascript_that_cannot_be_followed_is_refused(repo, body):
    repo.write("tests/x.test.js", body % MARK)
    assert "cannot be followed" in repo.lint("--all", rc=1)


def test_a_slash_after_a_brace_that_could_hide_a_use_is_refused(repo):
    repo.write("tests/x.test.js", "x = {} / 2; f(process.env, '%s'); y / 1;\n" % MARK)
    assert "cannot be followed" in repo.lint("--all", rc=1)


def test_an_apostrophe_in_jsx_text_hides_nothing(repo):
    repo.write("tests/x.test.tsx", "const a = <p>don't</p>;\nf(process.env);\nconst b = <p>can't</p>; // %s\n" % MARK)
    assert findings(repo.lint("--all", rc=1))[0].startswith("tests/x.test.tsx:2: ")


@pytest.mark.parametrize("name,text", [
    ("tests/x.bats", "@test a { env; }\n"), ("tests/x.ksh", "env\n"), ("tests/x.fish", "env\n"),
    ("tests/stub", BANG + "/usr/bin/env bats\n"), ("tests/stub", BANG + "/bin/ksh\n"),
    ("tests/stub", BANG + "/usr/bin/fish\n"),
])
def test_a_language_it_cannot_read_is_refused_unless_listed(repo, name, text):
    repo.write(name, text)
    said = repo.lint("--all", rc=1)
    assert name in said and "cannot read" in said
    repo.lint("--init")
    assert rows((repo.top / LIST).read_text()) == [name + " unread 1"]
    repo.git("add", "--", LIST)
    repo.lint("--staged")


def test_a_count_above_todays_findings_is_refused_with_the_right_line(repo):
    adopted(repo)
    repo.write("tests/test_x.py", ONE)
    assert "`tests/test_x.py use 1`" in repo.lint("--staged", rc=1)
    repo.write(LIST, "tests/test_x.py use 1\n")
    repo.lint("--staged")
    repo.lint("--all")


@pytest.mark.parametrize("flag", ["--staged", "--all"])
def test_a_line_for_a_file_that_is_gone_is_refused(repo, flag):
    adopted(repo)
    repo.git("rm", "-q", "--", "tests/test_x.py")
    assert "remove the line `tests/test_x.py use 2`" in repo.lint(flag, rc=1)


def test_room_left_by_a_commit_that_skipped_the_hook_is_refused_at_the_next(repo):
    adopted(repo)
    repo.write("tests/test_x.py", ONE)
    repo.commit()
    repo.write("other", "y\n")
    assert "`tests/test_x.py use 1`" in repo.lint("--staged", rc=1)


def test_one_kind_cannot_be_swapped_for_another(repo):
    adopted(repo)
    repo.write("tests/test_x.py", ONE + "assert 'A' in os.environ\n")
    said = repo.lint("--staged", rc=1)
    assert "tests/test_x.py:3:" in said and "assert" in said


@pytest.mark.parametrize("bad", ["tests/test_x.py\\t2\n", "nonsense\n"])
def test_a_committed_list_that_cannot_be_read_can_be_repaired(repo, bad):
    repo.write("tests/test_x.py", TWO)
    repo.write(LIST, bad)
    repo.commit()
    repo.write(LIST, "tests/test_x.py use 2\n")
    repo.lint("--staged")
    repo.lint("--all")


def test_init_says_when_the_hook_it_wrote_is_not_active(repo):
    repo.write("tests/test_x.py", ONE)
    said = repo.lint("--init")
    assert "not active" in said and "git config core.hooksPath .githooks" in said


def test_init_says_nothing_of_it_where_the_hook_is_active(repo):
    repo.git("config", "core.hooksPath", ".githooks")
    repo.write("tests/test_x.py", ONE)
    assert "not active" not in repo.lint("--init")


def test_init_does_not_offer_to_override_another_hooks_folder(repo):
    repo.git("config", "core.hooksPath", "elsewhere")
    repo.write("tests/test_x.py", ONE)
    said = repo.lint("--init")
    assert "not active" in said and "elsewhere" in said and "git config core.hooksPath" not in said


@pytest.mark.parametrize("limit", ["outside the test paths", "without being handed", "no commit hook",
                                   "put together from parts", "through a pipe",
                                   "newer version", "not every rare form", "readonly -p", "compgen -v",
                                   "failUnless", "matcher libraries"])
def test_the_help_states_the_limit(repo, limit):
    assert limit in " ".join(repo.lint("--help").split())


# --- the list ---------------------------------------------------------------------------------

ONE = (IMP + " os\ne = dict(os.environ)  # %s\n") % MARK
TWO = ONE + "f = os.environ.copy()\n"
CLEAN = "x = 1\n"


def adopted(repo, files=None):
    for name, text in (files or {"tests/test_x.py": TWO}).items():
        repo.write(name, text)
    repo.lint("--init")
    repo.git("add", "--", LIST)
    repo.commit()
    return (repo.top / LIST).read_text()


def rows(text):
    return [line for line in text.splitlines() if line and not line.startswith(("#", "include:"))]


def test_an_absent_list_is_off_at_commit(repo):
    repo.write("tests/test_x.py", TWO)
    assert repo.lint("--staged") == ""


def test_init_lists_todays_findings_and_they_pass(repo):
    assert rows(adopted(repo, {"tests/test_x.py": TWO, "tests/test_y.py": ONE, "tests/test_z.py": CLEAN})) == [
        "tests/test_x.py use 2", "tests/test_y.py use 1"]
    assert repo.lint("--staged") == ""
    repo.lint("--all")
    repo.lint("--init", rc=2)


def test_init_keeps_the_include_lines_asked_for(repo):
    repo.write("scripts/smoke.sh", BANG + "/bin/sh\nenv\n")
    repo.lint("--init", "--include", "scripts/*.sh")
    text = (repo.top / LIST).read_text()
    assert "include: scripts/*.sh\n" in text
    assert rows(text) == ["scripts/smoke.sh command 1"]


def test_init_adds_the_gate_only_where_there_is_none(repo):
    repo.write("tests/test_x.py", ONE)
    repo.lint("--init")
    gate = repo.top / ".githooks" / "pre-commit"
    assert os.access(str(gate), os.X_OK)
    # The gate, run as Git would run it, with the tool deployed in the fixture's HOME.
    tool = Path(repo.env["HOME"]) / ".local" / "bin" / "env-copy-lint"
    tool.parent.mkdir(parents=True)
    tool.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, TOOL))
    tool.chmod(0o755)
    repo.git("add", "--", LIST)
    assert subprocess.run([str(gate)], cwd=str(repo.top), env=repo.env, capture_output=True, timeout=60).returncode == 0
    repo.write("tests/test_new.py", ONE)
    assert subprocess.run([str(gate)], cwd=str(repo.top), env=repo.env, capture_output=True, timeout=60).returncode == 1
    repo.git("rm", "-q", "-f", "--", LIST, "tests/test_new.py")
    gate.write_text("#!/bin/sh\nexit 0\n")
    assert "env-copy-lint --staged" in repo.lint("--init")
    assert gate.read_text() == "#!/bin/sh\nexit 0\n"


def test_a_new_file_with_a_finding_is_refused(repo):
    adopted(repo)
    repo.write("tests/test_new.py", ONE)
    assert "tests/test_new.py" in repo.lint("--staged", rc=1)


def test_a_file_above_its_count_is_refused(repo):
    adopted(repo, {"tests/test_x.py": ONE})
    repo.write("tests/test_x.py", TWO)
    repo.lint("--staged", rc=1)
    assert "tests/test_x.py:3:" in repo.said


@pytest.mark.parametrize("listed", ["tests/test_x.py use 3\n", "tests/test_x.py use 2\ntests/test_new.py use 1\n"])
def test_a_grown_list_is_refused_with_the_test_in_the_same_commit(repo, listed):
    adopted(repo)
    repo.write("tests/test_x.py", TWO + "g = dict(os.environ)\n")
    repo.write("tests/test_new.py", ONE)
    repo.write(LIST, listed)
    assert "grow" in repo.lint("--staged", rc=1)


def test_a_grown_list_is_refused_with_no_other_change(repo):
    text = adopted(repo)
    repo.write(LIST, text + "tests/test_later.py use 1\n")
    assert "grow" in repo.lint("--staged", rc=1)
    assert "grow" in repo.lint("--all", rc=1)


def test_a_file_that_got_better_is_told_the_line_to_write(repo):
    adopted(repo)
    repo.write("tests/test_x.py", ONE)
    assert "write `tests/test_x.py use 1`" in repo.lint("--staged", rc=1)
    repo.write("tests/test_x.py", CLEAN)
    assert "remove the line" in repo.lint("--staged", rc=1)


def test_a_count_lowered_under_an_unchanged_file_is_refused(repo):
    adopted(repo)
    repo.write(LIST, "tests/test_x.py use 1\n")
    repo.lint("--staged", rc=1)


def test_a_commit_reads_only_what_it_can_have_changed(repo):
    adopted(repo, {"tests/test_x.py": ONE})
    repo.write("tests/test_slipped.py", ONE)
    repo.commit()  # past the check
    repo.write("other", "y\n")
    repo.lint("--staged")
    assert "tests/test_slipped.py" in repo.lint("--all", rc=1)
    repo.write("tests/test_slipped.py", TWO)
    repo.lint("--staged", rc=1)


def test_a_new_include_line_reads_every_file_it_adds(repo):
    repo.write("scripts/smoke.sh", BANG + "/bin/sh\nenv\n")
    adopted(repo, {"tests/test_x.py": ONE})
    repo.write(LIST, "include: scripts/*.sh\ntests/test_x.py use 1\n")
    repo.lint("--staged", rc=1)
    assert "scripts/smoke.sh:2:" in repo.said


def test_the_list_is_read_from_what_is_staged(repo):
    adopted(repo, {"tests/test_x.py": ONE})
    repo.write("tests/test_new.py", ONE)
    repo.write(LIST, "tests/test_x.py use 1\ntests/test_new.py use 1\n", stage=False)
    repo.lint("--staged", rc=1)


def test_the_tests_are_read_from_what_is_staged(repo):
    adopted(repo, {"tests/test_x.py": ONE})
    repo.write("tests/test_new.py", ONE)
    repo.write("tests/test_new.py", CLEAN, stage=False)
    repo.lint("--staged", rc=1)
    repo.lint("--all")


@pytest.mark.parametrize("how", ["deleted", "renamed", "untracked", "a-link"])
def test_a_list_that_is_gone_is_refused(repo, how):
    text = adopted(repo)
    if how == "deleted":
        repo.git("rm", "-q", "--", LIST)
    elif how == "renamed":
        repo.git("mv", LIST, "elsewhere")
    elif how == "untracked":
        repo.git("rm", "-q", "--cached", "--", LIST)
    else:
        repo.git("rm", "-q", "--", LIST)
        repo.write("other-list", text)
        os.symlink("other-list", str(repo.top / LIST))
        repo.git("add", "--", LIST)
    repo.lint("--staged", rc=1)


def test_an_include_line_cannot_be_taken_away(repo):
    repo.write("scripts/smoke.sh", BANG + "/bin/sh\nenv\n")
    repo.lint("--init", "--include", "scripts/*.sh")
    repo.git("add", "--", LIST)
    repo.commit()
    repo.write(LIST, "# nothing\n")
    assert "include" in repo.lint("--staged", rc=1)


@pytest.mark.parametrize("line", ["tests/test_x.py", "tests/test_x.py use -1", "tests/test_x.py many " + MARK,
                                  "tests/test_x.py use 0",
                                  "tests/test_x.py use 2\ntests/test_x.py use 2"])
def test_a_line_of_the_list_that_cannot_be_read_is_refused_and_not_printed(repo, line):
    adopted(repo)
    repo.write(LIST, line + "\n")
    assert LIST in repo.lint("--staged", rc=1)


def test_a_renamed_file_takes_its_count_along(repo):
    adopted(repo)
    repo.git("mv", "tests/test_x.py", "tests/test_moved.py")
    assert "tests/test_moved.py" in repo.lint("--staged", rc=1)
    repo.write(LIST, "tests/test_moved.py use 2\n")
    repo.lint("--staged")
    repo.lint("--all")


def test_a_rename_gives_no_room_for_more(repo):
    adopted(repo)
    repo.git("mv", "tests/test_x.py", "tests/test_moved.py")
    repo.write("tests/test_moved.py", TWO + "g = dict(os.environ)\n")
    repo.write(LIST, "tests/test_moved.py use 3\n")
    repo.lint("--staged", rc=1)


def test_a_copy_does_not_take_the_count_along(repo):
    adopted(repo)
    repo.write("tests/test_copy.py", TWO)
    repo.write(LIST, "tests/test_x.py use 2\ntests/test_copy.py use 2\n")
    repo.lint("--staged", rc=1)


@pytest.mark.parametrize("listed", [("tests/test_x.py use 2\ntests/test_more.py use 1\n"), "tests/test_x.py use 3\n"])
def test_the_first_list_holds_no_more_than_todays_findings(repo, listed):
    repo.write("tests/test_x.py", TWO)
    repo.write("tests/test_more.py", CLEAN)
    repo.write(LIST, listed)
    repo.lint("--staged", rc=1)


def test_the_first_commit_of_a_repository_can_bring_the_list(repo):
    repo.write("tests/test_x.py", TWO)
    repo.write(LIST, "tests/test_x.py use 2\n")
    repo.lint("--staged")


def test_a_file_name_with_a_space(repo):
    assert rows(adopted(repo, {"tests/test one two.py": TWO})) == ["tests/test one two.py use 2"]
    repo.lint("--staged")
    repo.write("tests/test one two.py", TWO + "g = dict(os.environ)\n")
    repo.lint("--staged", rc=1)
    assert "tests/test one two.py:4:" in repo.said


def test_it_works_from_a_folder_below_the_root(repo):
    adopted(repo)
    repo.write("tests/test_new.py", ONE)
    done = subprocess.run([sys.executable, str(TOOL), "--staged"], cwd=str(repo.top / "tests"), env=repo.env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1


def merging(repo, ours, theirs):
    """Two branches that each change their own files, left in a merge that is not yet committed."""
    repo.git("checkout", "-q", "-b", "other")
    theirs()
    repo.commit("theirs")
    repo.git("checkout", "-q", "main")
    ours()
    repo.commit("ours")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "other")


def test_a_merge_takes_the_other_sides_first_list(repo):
    repo.write("README", "x\n")
    repo.commit()

    def theirs():
        repo.write("tests/test_x.py", TWO)
        repo.write(LIST, "tests/test_x.py use 2\n")

    merging(repo, lambda: repo.write("other-file", "y\n"), theirs)
    repo.lint("--staged")


def test_a_merge_cannot_bring_back_what_one_side_took_off_the_list(repo):
    adopted(repo, {"tests/test_x.py": TWO, "tests/test_y.py": ONE})

    def ours():
        repo.write("tests/test_x.py", ONE)
        repo.write(LIST, "tests/test_x.py use 1\ntests/test_y.py use 1\n")

    merging(repo, ours, lambda: repo.write("other-file", "y\n"))
    repo.lint("--staged")
    repo.write("tests/test_x.py", TWO)
    repo.write(LIST, "tests/test_x.py use 2\ntests/test_y.py use 1\n")
    assert "grow" in repo.lint("--staged", rc=1)


def test_a_merge_cannot_add_a_line_neither_side_has(repo):
    text = adopted(repo)
    merging(repo, lambda: repo.write("a", "1\n"), lambda: repo.write("b", "1\n"))
    repo.write("tests/test_new.py", ONE)
    repo.write(LIST, text + "tests/test_new.py use 1\n")
    repo.lint("--staged", rc=1)


def test_a_merge_cannot_delete_the_list(repo):
    adopted(repo)
    merging(repo, lambda: repo.write("a", "1\n"), lambda: repo.write("b", "1\n"))
    repo.git("rm", "-q", "-f", "--", LIST)
    repo.lint("--staged", rc=1)


def test_outside_a_repository_is_an_error(tmp_path):
    done = subprocess.run([sys.executable, str(TOOL), "--staged"], cwd=str(tmp_path),
                          env={"PATH": os.environ["PATH"], "HOME": str(tmp_path),
                               "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 2


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "--tb=short", "-q", *sys.argv[1:]]))
