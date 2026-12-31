#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""The four checks that `setup/overlay-doctor` makes on every private layer: leak-patterns, settings-merge,
login-files and sending-and-running. Each is seen green on the filled skeleton and red on a planted fault.

Run: python3 tests/apply-suites.py run test-overlay-checks.py

The layer is what setup/scaffold-overlay makes of overlay-skeleton/, with each FIXME(overlay-doctor) line
deleted, as its README says. The base is a copy of this checkout, with the real leak-guard, the real merge
and the real chezmoi. The home is a new folder, so no login place of the machine is looked at.
"""
import fnmatch
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import source_copy  # noqa: E402
from source_dir import source_path  # noqa: E402

MARK = "FIXME(overlay-doctor)"
FRAGMENT = "dot_dotlocal/claude/executable_settings-declared"
MARKERS = "dot_dotlocal/git-leak-markers"
SENSITIVE = "dot_dotlocal/git-leak-sensitive"
MERGE = source_path("dot_claude/modify_settings.json.tmpl")
CHECKS = ("leak-patterns", "settings-merge", "login-files", "sending-and-running")
KEYS = (("permissions", "deny"), ("sandbox", "filesystem", "denyRead"))


# What the doctor, the merge, leak-guard and the fragments of these tests start.
PROGRAMS = ("sh bash env python3 git jq yq chezmoi grep sed awk sort uniq head tail cut tr cat cp mv rm mkdir mktemp "
            "chmod date dirname basename readlink stat uname id wc tee").split()


def rows(path):
    """The lines of one of the base's two lists, or of a layer's file: (first field, the rest)."""
    lines = [x for x in path.read_text().splitlines() if x.strip() and not x.startswith("#")]
    return [tuple(x.split("\t", 1)) for x in lines]


@pytest.fixture(scope="session")
def base():
    return Path(source_copy.chezmoi_source(ROOT, __file__))


class Layer:
    def __init__(self, tmp_path, base):
        self.base, self.src, self.home = base, tmp_path / "layer", tmp_path / "home"
        self.tmp = tmp_path / "tmp"
        self.home.mkdir()
        self.tmp.mkdir()
        record = tmp_path / "mani.yaml"
        record.write_text("projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n")
        self.env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL")}
        self.env.update(HOME=str(self.home), TMPDIR=str(self.tmp), OVERLAY_SRC=str(self.src), BASE_SRC=str(base),
                        FLEET_RECORD=str(record), ASSESS_TOOLS="git", SHELL="/bin/sh",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        made = subprocess.run(["sh", str(base / "setup" / "scaffold-overlay"), str(self.src)], text=True,
                              env=dict(self.env, SKEL=str(base / "overlay-skeleton")), capture_output=True)
        assert made.returncode == 0, made.stderr

    def fill(self):
        for f in self.src.rglob("*"):
            if f.is_file() and f.name != "README.md" and MARK in f.read_text():
                f.write_text("".join(x for x in f.read_text().splitlines(keepends=True) if MARK not in x))
        self.edit("dot_dotlocal/gitconfig", "gpgsign = true", "gpgsign = false")
        return self

    def edit(self, rel, old, new, count=1):
        f = self.src / rel
        text = f.read_text()
        assert text.count(old) == count, (rel, old, text.count(old))
        f.write_text(text.replace(old, new))

    def declare(self, change):
        """Let CHANGE edit what the settings fragment prints."""
        done = subprocess.run(["bash", str(self.src / FRAGMENT)], capture_output=True, text=True, check=True)
        said = json.loads(done.stdout)
        change(said["declared"])
        (self.src / FRAGMENT).write_text("cat <<'EOF'\n%s\nEOF\n" % json.dumps(said))

    def tools(self, without=None, shims=(), needs='[ "$HOME" = "%s" ]'):
        """A PATH with PROGRAMS alone, less WITHOUT. Each of SHIMS is a stand-in for mise's shim: it
        starts its program only where the shell test NEEDS holds, by default under the real home alone."""
        plain, shim = self.home.parent / "plain", self.home.parent / "shims"
        for made in (plain, shim):
            made.mkdir()
        for name in PROGRAMS:
            found = shutil.which(name, path=self.env["PATH"])
            if found and name != without:
                (plain / name).symlink_to(found)
        for name in shims:
            (shim / name).write_text("#!/bin/sh\n%s || exit 1\nexec '%s' \"$@\"\n" % (
                needs.replace("%s", str(self.home)), sys.executable if name == "python3" else shutil.which(name, path=self.env["PATH"])))
            (shim / name).chmod(0o755)
        return "%s:%s" % (shim, plain)

    def leave_out(self, *names):
        with open(self.src / "CHECKS-LEFT-OUT", "a") as f:
            f.writelines("%s\tan invented reason\n" % name for name in names)

    def doctor(self, base=None, **env):
        """(exit status, its output, the lines that made it red)"""
        done = subprocess.run([sys.executable, str((base or self.base) / "setup" / "overlay-doctor")],
                              env=dict(self.env, **dict({"BASE_SRC": str(base or self.base)}, **env)), timeout=300,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        red = [x.strip() for x in done.stdout.splitlines() if re.match(r"  (MISSING|PLACEHOLDER|CONFLICT) ", x)]
        assert done.returncode == (1 if red else 0), done.stdout
        assert list(self.tmp.iterdir()) == [], "the doctor left its scratch folder behind"
        return done.returncode, done.stdout, red


@pytest.fixture
def layer(tmp_path, base):
    return Layer(tmp_path, base).fill()


# --- the skeleton ---------------------------------------------------------------------------------

def test_the_filled_skeleton_passes_and_each_check_ran(layer):
    rc, out, red = layer.doctor()
    assert rc == 0 and not red, out
    for line in ("OK          leak patterns: the guard judges each of the 5 made-up lines",
                 "OK          settings: each deny", "OK          login files: 0 listed", "OK          sending and running",
                 "NOT READ    settings: what managed settings set, "):
        assert line in out, line
    # The skeleton leaves allowUnsandboxedCommands to the layer, so just this one line stands.
    [said] = [x for x in out.splitlines() if x.startswith("  NOT CHECKED ")]
    assert said.startswith("  NOT CHECKED login-files for sandbox.allowUnsandboxedCommands: it is not set, ")
    assert out.splitlines()[-1].endswith(" NOT CHECKED: login-files for sandbox.allowUnsandboxedCommands.")
    assert "LEFT OUT" not in out


def test_the_line_of_what_is_not_read_names_each_source(layer):
    [said] = [x for x in layer.doctor()[1].splitlines() if x.startswith("  NOT READ ")]
    for source in ("managed settings", "~/.claude/settings.json", "a project's own settings", "a seat's launch settings"):
        assert source in said, source


def test_the_filled_skeleton_passes_with_every_listed_login_place_there(layer):
    places = rows(layer.base / "setup" / "login-places")
    for place, _ in places:
        path = layer.home / place[2:]
        if place.endswith("/"):
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
    rc, out, _ = layer.doctor()
    assert rc == 0, out
    assert "login files: %d listed place(s)" % len(places) in out


def test_a_skeleton_left_as_it_is_names_each_new_stub(tmp_path, base):
    red = Layer(tmp_path, base).doctor()[2]
    assert {"PLACEHOLDER " + rel for rel in (MARKERS, SENSITIVE, "LEAK-EXAMPLES")} <= set(red)


def test_the_layers_own_files_do_not_deploy(layer):
    ignored = (layer.src / ".chezmoiignore").read_text().splitlines()
    assert {"LEAK-EXAMPLES", "CHECKS-LEFT-OUT"} <= set(ignored)


# --- leak-patterns --------------------------------------------------------------------------------

def test_no_leak_pattern_is_red(layer):
    for rel in (MARKERS, SENSITIVE):
        (layer.src / rel).unlink()
    _, _, red = layer.doctor()
    assert len(red) == 1 and "leak patterns: neither" in red[0]


def test_two_files_of_comments_are_no_pattern(layer):
    for rel in (MARKERS, SENSITIVE):
        (layer.src / rel).write_text("# a comment\n\n  # another\n")
    _, _, red = layer.doctor()
    assert len(red) == 1 and "leak patterns: neither" in red[0]


@pytest.mark.parametrize("rel", [MARKERS, SENSITIVE])
def test_one_file_alone_is_red_because_the_guard_refuses_everything(layer, rel):
    (layer.src / rel).unlink()
    _, _, red = layer.doctor()
    assert len(red) == 1 and Path(rel).name + " holds none" in red[0]


def numbers(layer, text):
    lines = (layer.src / "LEAK-EXAMPLES").read_text().splitlines()
    return [n for n, x in enumerate(lines, 1) if text in x and not x.startswith("#")]


def test_a_pattern_that_misses_its_line_is_red_by_number_alone(layer):
    [n] = numbers(layer, "XMPL[+]-0012")
    layer.edit(MARKERS, "\\bXMPL-(ADR-)?[0-9]{4}\\b", "\\bXMPL-ADR-[0-9]{4}\\b")
    _, out, red = layer.doctor()
    assert red == ["MISSING     leak patterns: LEAK-EXAMPLES line %d is to be caught, and the guard lets it pass" % n]
    assert "XMPL-0012" not in out and "the plan is in" not in out


def test_a_pattern_that_catches_too_much_is_red_by_number_alone(layer):
    [n] = numbers(layer, "www.example.com")
    layer.edit(SENSITIVE, "\\bcorp\\.example\\.com\\b", "\\bexample\\.com\\b")
    _, out, red = layer.doctor()
    assert red == ["MISSING     leak patterns: LEAK-EXAMPLES line %d is to pass, and the guard refuses it" % n]
    assert "www.example.com" not in out


def test_a_broken_pattern_is_said_once_and_not_printed(layer):
    layer.edit(MARKERS, "\\bXMPL-(ADR-)?[0-9]{4}\\b", "ZQX(")
    _, out, red = layer.doctor()
    assert len(red) == 1 and "could not run them" in red[0] and "ZQX" not in out


def test_warn_mode_does_not_hide_a_line_that_goes_wrong(layer):
    (layer.src / "dot_dotlocal" / "git-leak-policy").write_text("mode=warn\n")
    assert layer.doctor()[0] == 0
    layer.edit(MARKERS, "\\bXMPL-", "\\bXMPM-")
    assert len([x for x in layer.doctor()[2] if "is to be caught" in x]) == 2


@pytest.mark.parametrize("rel,text", [(MARKERS, "XMPL"), (SENSITIVE, "corp[+]")])
def test_a_pattern_that_no_line_tries_is_red_though_the_other_one_works(layer, rel, text):
    file = layer.src / "LEAK-EXAMPLES"
    file.write_text("".join(x for x in file.read_text().splitlines(keepends=True)
                            if not (x.startswith("catch\t") and text in x)))
    _, _, [red] = layer.doctor()
    assert "leak patterns: %s catches none of the `catch` lines" % Path(rel).name in red


@pytest.mark.parametrize("rel", [MARKERS, SENSITIVE])
def test_a_second_pattern_line_is_red_because_the_guard_reads_only_the_first(layer, rel):
    with open(layer.src / rel, "a") as f:
        f.write("# a comment\n\nZQX-[0-9]+\n")
    _, out, [red] = layer.doctor()
    assert "%s holds 2 pattern lines, and leak-guard reads only the first" % Path(rel).name in red and "ZQX" not in out


@pytest.mark.parametrize("hidden", [(MARKERS,), (SENSITIVE,), (MARKERS, SENSITIVE)])
def test_an_encrypted_pattern_file_is_not_checked_and_not_red(layer, hidden):
    for rel in hidden:
        file = layer.src / rel
        file.rename(file.with_name("encrypted_private_%s.age" % file.name))
    rc, out, _ = layer.doctor()
    assert rc == 0 and "NOT CHECKED: leak-patterns, " in out.splitlines()[-1], out
    assert "NOT CHECKED leak-patterns: encrypted in the source: %s" % " ".join(Path(x).name for x in hidden) in out


def test_an_encrypted_file_that_is_no_pattern_file_hides_nothing(layer):
    (layer.src / "dot_dotlocal/encrypted_git-leak-policy.age").write_text("an invented cipher\n")
    assert "OK          leak patterns" in layer.doctor()[1]
    for rel in (MARKERS, SENSITIVE):
        (layer.src / rel).unlink()
    assert "leak patterns: neither" in layer.doctor()[2][0]


def test_the_layers_allowed_lines_are_used(layer):
    with open(layer.src / "LEAK-EXAMPLES", "a") as f:
        f.write("pass\tthe mirror is mirror.corp.example.com\n")
    assert "is to pass, and the guard refuses it" in layer.doctor()[2][0]
    (layer.src / "dot_dotlocal/git-leak-allow").write_text("[^:]*:the mirror is mirror\\.corp\\.example\\.com\n")
    assert layer.doctor()[0] == 0


def test_without_yq_the_patterns_are_not_checked(layer):
    _, out, [red] = layer.doctor(PATH=layer.tools(without="yq"))
    assert "manifest: " in red and "NOT CHECKED leak-patterns: needs yq" in out, out


def test_the_scratch_git_reads_no_configuration(layer):
    """A mise shim of git starts under the real home, so there only the two variables keep the real settings out."""
    path = layer.tools(shims=["git"], needs='[ "$GIT_CONFIG_GLOBAL $GIT_CONFIG_NOSYSTEM" = "/dev/null 1" ]')
    _, out, _ = layer.doctor(PATH=path)
    assert "OK          leak patterns" in out, out


@pytest.mark.parametrize("policy,wrong", [("strict", 1), ("internal", 0), ("private", 0)])
def test_a_layer_that_its_record_declares_strict_is_red(layer, tmp_path, policy, wrong):
    record = tmp_path / "declares-the-layer.yaml"
    record.write_text("projects:\n  own:\n    scope: layer\n    leakPolicy: %s\n" % policy)
    env = dict(FLEET_RECORD=str(record), FLEET_DEVEL_ROOT=str(tmp_path))
    red = layer.doctor(**env)[2]
    assert len(red) == wrong and all("declares this layer's own repository strict" in x for x in red)
    layer.leave_out("leak-patterns")
    assert layer.doctor(**env)[0] == 0


def test_the_examples_are_needed_and_go_both_ways(layer):
    file = layer.src / "LEAK-EXAMPLES"
    text = file.read_text()
    file.unlink()
    assert "MISSING     LEAK-EXAMPLES (" in layer.doctor()[2][0]
    for gone in ("catch", "pass"):
        file.write_text("".join(x for x in text.splitlines(keepends=True) if not x.startswith(gone + "\t")))
        [red] = layer.doctor()[2]
        assert "no `%s` line" % gone in red
    file.write_text(text + "caught\tan invented secret\n")
    _, out, [red] = layer.doctor()
    assert "line %d is neither" % (text.count("\n") + 1) in red and "invented secret" not in out
    file.write_text(text + "pass\ta\0b\n")
    assert "NUL byte" in layer.doctor()[2][0]


def test_a_strict_guard_lets_the_skeletons_new_files_be_committed(layer):
    """The two pattern files are never scanned, and a term in LEAK-EXAMPLES is split."""
    home = layer.home / ".dotlocal"
    home.mkdir()
    for rel in (MARKERS, SENSITIVE):
        shutil.copy(layer.src / rel, home)
    bindir = layer.home / "bin"
    bindir.mkdir()
    (bindir / "fleet-decl").symlink_to(layer.base / source_path("private_dot_local/bin/executable_fleet-decl"))
    env = dict(layer.env, PATH="%s:%s" % (bindir, layer.env["PATH"]))

    def guard():
        for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
            subprocess.run(argv, cwd=layer.src, env=env, check=True)
        return subprocess.run([sys.executable, str(layer.base / source_path("private_dot_local/bin/executable_leak-guard")), "pre-commit"],
                              cwd=layer.src, env=env, capture_output=True, text=True)

    done = guard()
    assert done.returncode == 0, done.stderr
    layer.edit("LEAK-EXAMPLES", "XMPL[+]-0012", "XMPL-0012")
    assert "LEAK-EXAMPLES" in guard().stderr


def test_a_template_of_the_patterns_is_rendered(layer):
    (layer.src / MARKERS).rename(layer.src / (MARKERS + ".tmpl"))
    layer.edit(MARKERS + ".tmpl", "\\bXMPL-", '\\b{{ "XMPL" }}-')
    rc, out, _ = layer.doctor()
    assert rc == 0 and "OK          leak patterns" in out, out


def test_a_template_of_the_patterns_gets_the_layers_own_data_and_its_error_is_printed(layer):
    (layer.src / MARKERS).rename(layer.src / (MARKERS + ".tmpl"))
    layer.edit(MARKERS + ".tmpl", "\\bXMPL-", "\\b{{ .shortname }}-")
    rc, out, _ = layer.doctor()
    [said] = [x for x in out.splitlines() if "NOT CHECKED leak-patterns: chezmoi could not render" in x]
    assert rc == 0 and "git-leak-markers" in said and 'no entry for key "shortname"' in said
    config = layer.home / ".config/chezmoi/overlay/chezmoi.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[data]\n  shortname = "XMPL"\n')
    assert "OK          leak patterns" in layer.doctor()[1]


# --- settings-merge -------------------------------------------------------------------------------

def another_base(layer, tmp_path, old, new):
    """The base with one edit of its merge: the plant for a merge that loses a deny."""
    made = tmp_path / "base"
    shutil.copytree(layer.base, made, symlinks=True)
    text = (made / MERGE).read_text()
    assert text.count(old) == 1, text.count(old)
    (made / MERGE).write_text(text.replace(old, new))
    return made


def test_a_merge_that_loses_the_layers_deny_is_red_and_names_it(layer, tmp_path):
    layer.declare(lambda d: d["permissions"]["deny"].append("Edit(~/example/**)"))
    assert layer.doctor()[0] == 0
    worse = another_base(layer, tmp_path, "| if ($deny | length) > 0 then .permissions.deny = $deny else . end",
                         '| .permissions.deny = ($deny - ["Edit(~/example/**)"])')
    _, _, red = layer.doctor(worse)
    assert red == ["MISSING     settings: the merge loses a deny of the layer's fragment: permissions.deny Edit(~/example/**)"]


def test_a_merge_that_loses_the_bases_deny_is_red_and_names_it(layer, tmp_path):
    worse = another_base(layer, tmp_path, "((try $base.permissions.deny catch null | arr)\n",
                         "((if ($domainDeny | type) == \"array\" then [] else $base.permissions.deny end)\n")
    _, _, red = layer.doctor(worse)
    assert red and all("a deny of the base: permissions.deny Edit(~/" in x for x in red)
    assert any(x.endswith("Edit(~/.claude/settings.json)") for x in red)


@pytest.mark.parametrize("key,path", [("permissions.deny", ("permissions",)),
                                      ("sandbox.filesystem.denyRead", ("sandbox", "filesystem")),
                                      ("sandbox.filesystem.denyWrite", ("sandbox", "filesystem"))])
def test_a_deny_list_that_the_merge_drops_is_red(layer, key, path):
    def blank(declared):
        for part in path:
            declared = declared[part]
        declared.setdefault(key.rpartition(".")[2], ["~/example"]).append("")
    layer.declare(blank)
    layer.leave_out("login-files", "sending-and-running")
    _, _, red = layer.doctor()
    assert any("the merge refuses the fragment's %s," % key in x for x in red), red
    assert any("loses a deny of the layer's fragment: %s " % key in x for x in red), red


@pytest.mark.parametrize("said", ["exit 3", "echo not JSON", "echo '{\"declared\": []}'"])
def test_a_fragment_that_gives_nothing_is_red_even_where_the_check_is_left_out(layer, said):
    (layer.src / FRAGMENT).write_text(said + "\n")
    for _ in range(2):
        _, _, red = layer.doctor()
        assert len(red) == 1 and "the layer's settings fragment" in red[0], red
        layer.leave_out("settings-merge")


def test_the_fragment_runs_in_a_scratch_home(layer):
    text = (layer.src / FRAGMENT).read_text()
    (layer.src / FRAGMENT).write_text('mkdir -p "$HOME/made-by-the-fragment"\n' + text)
    assert layer.doctor()[0] == 0
    assert not (layer.home / "made-by-the-fragment").exists()


@pytest.mark.parametrize("shims", [(), ("python3",)])
def test_a_program_of_the_fragment_has_the_scratch_home_too(layer, shims):
    text = (layer.src / FRAGMENT).read_text()
    (layer.src / FRAGMENT).write_text(
        "python3 -c 'import os; open(os.environ[\"HOME\"] + \"/made-by-python\", \"w\")' || exit 1\n" + text)
    rc, out, _ = layer.doctor(PATH=layer.tools(shims=shims))
    assert rc == 0, out
    assert not (layer.home / "made-by-python").exists()


def test_a_fragment_that_writes_out_the_home_means_the_real_one(layer):
    (layer.home / ".netrc").write_text("")
    layer.edit(FRAGMENT, '"~/.netrc"', '"$HOME/.netrc"')
    layer.edit(FRAGMENT, '"Read(~/.netrc)"', '"Read(/$HOME/.netrc)"')
    rc, out, _ = layer.doctor()
    assert rc == 0 and "login files: 1 listed" in out, out
    layer.edit(FRAGMENT, '"Read(/$HOME/.netrc)"', '"Read($HOME/.netrc)"')
    [red] = login_red(layer)
    assert red.endswith("lack permissions.deny Read(~/.netrc)"), "a rule with one slash is no absolute path"


def test_a_fragment_that_reads_the_home_is_told_which_home_it_had(layer):
    (layer.home / "a-file").write_text("")
    text = (layer.src / FRAGMENT).read_text()
    (layer.src / FRAGMENT).write_text('cat "$HOME/a-file" || exit 1\n' + text)
    _, _, [red] = layer.doctor()
    assert "the layer's settings fragment fails" in red and "It ran with an empty scratch folder as $HOME" in red


def test_a_fragment_that_asks_the_record_without_yq_is_told_so(layer):
    text = (layer.src / FRAGMENT).read_text()
    (layer.src / FRAGMENT).write_text('"${FLEET_DECL_CMD:-fleet-decl}" --check >/dev/null || exit 1\n' + text)
    assert layer.doctor()[0] == 0
    _, _, [manifest, red] = layer.doctor(PATH=layer.tools(without="yq"))
    assert "manifest: " in manifest and "the layer's settings fragment fails" in red and "yq is not on PATH, and fleet-decl needs it" in red


@pytest.mark.parametrize("when,said", [("exit 1", "the base's own settings merge failed"),
                                       ('[ ! -f "$CLAUDE_SETTINGS_FRAGMENT" ] || exit 1',
                                        "the base's settings merge failed with the layer's fragment")])
def test_a_merge_that_fails_is_red(layer, tmp_path, when, said):
    shebang = "#!/usr/bin/env bash\n"
    _, _, [red] = layer.doctor(another_base(layer, tmp_path, shebang, shebang + when + "\n"))
    assert said in red


def test_a_fragment_that_chezmoi_cannot_render_is_not_checked_and_its_error_is_printed(layer):
    (layer.src / FRAGMENT).rename(layer.src / (FRAGMENT + ".tmpl"))
    layer.edit(FRAGMENT + ".tmpl", "cat <<EOF", "# {{ .nokey }}\ncat <<EOF")
    trigger = layer.src / "run_onchange_after_merge-claude-settings.sh.tmpl"
    trigger.write_text(trigger.read_text().replace(FRAGMENT, FRAGMENT + ".tmpl"))
    rc, out, _ = layer.doctor()
    [said] = [x for x in out.splitlines() if "chezmoi could not render the layer's settings fragment" in x]
    assert rc == 0 and "NOT CHECKED" in said and 'no entry for key "nokey"' in said
    assert "settings-merge, login-files, sending-and-running" in out.splitlines()[-1]


def test_without_jq_the_settings_are_not_checked(layer):
    rc, out, _ = layer.doctor(PATH=layer.tools(without="jq"))
    assert rc == 0 and "settings-merge, login-files, sending-and-running): needs jq" in out, out


def test_a_machine_that_cannot_render_the_merge_says_what_was_not_checked(layer, tmp_path):
    stand_in = tmp_path / "bin"
    stand_in.mkdir()
    (stand_in / "chezmoi").write_text("#!/bin/sh\nexit 1\n")
    (stand_in / "chezmoi").chmod(0o755)
    rc, out, _ = layer.doctor(PATH="%s:%s" % (stand_in, layer.env["PATH"]))
    assert rc == 0
    assert "NOT CHECKED: " in out.splitlines()[-1] and "login-files" in out.splitlines()[-1]


# --- login-files ----------------------------------------------------------------------------------

def deny_nothing(declared):
    for key in KEYS:
        node = declared
        for part in key[:-1]:
            node = node[part]
        node[key[-1]] = []


def login_red(layer):
    return [x for x in layer.doctor()[2] if "login files:" in x]


def test_a_login_place_that_is_there_and_open_is_red_and_an_absent_one_is_not(layer):
    layer.declare(deny_nothing)
    layer.leave_out("sending-and-running")
    assert layer.doctor()[0] == 0
    (layer.home / ".netrc").write_text("an invented login\n")
    (layer.home / ".netrc").chmod(0)
    _, out, [red] = layer.doctor()
    assert "login files: ~/.netrc (" in red and "an invented login" not in out
    assert red.endswith("lack sandbox.filesystem.denyRead ~/.netrc, permissions.deny Read(~/.netrc)")


def test_a_link_to_nowhere_is_there(layer):
    layer.declare(deny_nothing)
    layer.leave_out("sending-and-running")
    (layer.home / ".netrc").symlink_to("gone")
    assert len(login_red(layer)) == 1


def test_a_place_that_cannot_be_asked_about_counts_as_there(layer):
    if os.geteuid() == 0:
        pytest.skip("root may ask about every path")
    layer.declare(deny_nothing)
    layer.leave_out("sending-and-running")
    folder = layer.home / ".docker"
    folder.mkdir()
    folder.chmod(0)
    try:
        [red] = login_red(layer)
    finally:
        folder.chmod(0o700)
    assert "~/.docker/config.json" in red


@pytest.mark.parametrize("read,rules,lacking", [
    (["~/.mozilla"], ["Read(~/.mozilla)", "Read(~/.mozilla/**)"], None),
    (["~/.mozilla/"], ["Read(~/.mozilla)", "Read(~/.mozilla/**)"], None),
    (["HOME/.mozilla"], ["Read(/HOME/.mozilla)", "Read(/HOME/.mozilla/**)"], None),
    (["~/.mozilla/**"], ["Read(~/.mozilla)", "Read(~/.mozilla/**)"], None),
    (["~"], ["Read(~/**)"], None),
    (["~/.mozilla"], ["Read"], None),
    (["~/.mozilla"], ["Read(~/.mozilla/**)"], "permissions.deny Read(~/.mozilla)"),
    (["~/.mozilla"], ["Read(~/.mozilla)"], "permissions.deny Read(~/.mozilla/**)"),
    (["~/.mozilla/firefox"], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
    (["~/.mozilla"], ["Read(HOME/.mozilla)", "Read(HOME/.mozilla/**)"],
     "permissions.deny Read(~/.mozilla), permissions.deny Read(~/.mozilla/**)"),
    (["~/.mozill"], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
    (["../.mozilla"], ["Read"], None),
    (["~/.claude/../.mozilla"], ["Read"], None),
    ([".mozilla"], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
    (["~/.moz*"], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
    ([""], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
    (["~/.mozilla"], ["Edit(~/.mozilla)", "Edit(~/.mozilla/**)"],
     "permissions.deny Read(~/.mozilla), permissions.deny Read(~/.mozilla/**)"),
])
def test_what_counts_as_denied(layer, read, rules, lacking):
    (layer.home / ".mozilla").mkdir()
    layer.leave_out("sending-and-running")

    def change(declared):
        declared["sandbox"]["filesystem"]["denyRead"] = [x.replace("HOME", str(layer.home)) for x in read]
        declared["permissions"]["deny"] = [x.replace("HOME", str(layer.home)) for x in rules]
    layer.declare(change)
    red = login_red(layer)
    assert red == [] if lacking is None else red[0].endswith("lack " + lacking), red


@pytest.mark.parametrize("end", ["/", "/**"])
@pytest.mark.parametrize("entry", ["sandbox.filesystem.denyRead", "permissions.deny"])
def test_an_ending_for_a_folder_is_no_deny_of_a_file(layer, entry, end):
    """For a folder `/**` is the folder itself to the sandbox. Nothing here shows the same for a file."""
    (layer.home / ".netrc").write_text("")
    if entry == "permissions.deny":
        layer.edit(FRAGMENT, '"Read(~/.netrc)"', '"Read(~/.netrc%s)"' % end)
    else:
        layer.edit(FRAGMENT, '"~/.netrc"', '"~/.netrc%s"' % end)
    [red] = login_red(layer)
    assert red.endswith("lack %s" % (entry + (" Read(~/.netrc)" if entry == "permissions.deny" else " ~/.netrc")))


def test_a_deny_is_followed_through_a_link(layer):
    """A deny of a link hides what it leads to. A deny of a folder hides no file that a link in it leads out to."""
    (layer.home / ".mozilla").mkdir()
    (layer.home / "lnk").symlink_to(".mozilla")
    (layer.home / "elsewhere").write_text("")
    (layer.home / ".fly").mkdir()
    (layer.home / ".fly/config.yml").symlink_to("../elsewhere")
    layer.edit(FRAGMENT, '"~/.mozilla"', '"~/lnk"')
    assert login_red(layer) == []
    layer.edit(FRAGMENT, '"~/.fly/config.yml"', '"~/.fly"')
    [red] = login_red(layer)
    assert red.endswith("lack sandbox.filesystem.denyRead ~/.fly/config.yml")


@pytest.mark.parametrize("deny,allow", [("~", "~/.mozilla"), ("~/.mozilla", "~/.mozilla/firefox/logins.json"),
                                        ("~/.mozilla", "~/.mozilla/**"), ("~/.mozilla", "~/.moz*"),
                                        ("~/.mozilla", "~"), ("~/.mozilla", "~/.moz*/firefox/logins.json"),
                                        ("~/.mozilla", "~/.mozill?"), ("~/.mozilla", "../.mozilla"),
                                        ("~/.mozilla", "~/.claude/../.mozilla"), ("~/.mozilla", "~/lnk")])
def test_a_place_that_the_settings_open_again_is_red(layer, deny, allow):
    (layer.home / ".mozilla").mkdir()
    (layer.home / ".claude").mkdir()
    (layer.home / "lnk").symlink_to(".mozilla")
    layer.declare(lambda d: d["sandbox"]["filesystem"].update(denyRead=[deny], allowRead=[allow]))
    [red] = login_red(layer)
    assert red.endswith("open it again, in whole or in part, by sandbox.filesystem.allowRead %s" % allow)


def test_an_open_folder_beside_a_denied_place_is_not_red(layer):
    (layer.home / ".mozilla").mkdir()
    layer.declare(lambda d: d["sandbox"]["filesystem"].update(
        allowRead=["~/.mozilla-of-another-name", "~/notes", "~/notes/*.txt", ".mozilla", "~/.mozilla?"]))
    assert layer.doctor()[0] == 0


# Is an `allowRead` entry red beside an exact deny of the place? One answer of sandbox-lock (`cancels()`), one of
# the doctor. The two are the same, except where the last field names a difference that is known:
RELATIVE = "relative"   # a fault of sandbox-lock: it skips the entry, which starts at ~/.claude (sandbox-grants.md)
PATTERN = "pattern"     # sandbox-lock takes the entry for a plain path; the doctor is red wherever it may reach
INSIDE = "inside"       # sandbox-lock: that path alone is open, which cancels nothing. A login place open in part is red
MOZILLA, LINKED = "~/.mozilla/", "~/linked/"      # the second one is a link to the folder ~/real
ENTRIES = [
    # place, entry, sandbox-lock, doctor, the known difference
    (MOZILLA, "~/.mozilla", True, True, None),
    (MOZILLA, "~/.mozilla/", True, True, None),
    (MOZILLA, "HOME/.mozilla", True, True, None),
    (MOZILLA, "/HOME/.mozilla", True, True, None),
    (MOZILLA, "~/.mozilla/*", True, True, None),
    (MOZILLA, "~/.mozilla/**", True, True, None),
    (MOZILLA, "~", True, True, None),
    (MOZILLA, "~/", True, True, None),
    (MOZILLA, "~/*", True, True, None),
    (MOZILLA, "/", True, True, None),
    (MOZILLA, "", True, True, None),
    (MOZILLA, "~/d/../.mozilla", True, True, None),
    (MOZILLA, "~/.mozilla/firefox/..", True, True, None),
    (MOZILLA, "~/lnk", True, True, None),
    (MOZILLA, "~/d/up", True, True, None),
    (MOZILLA, "~/d/up/.mozilla", True, True, None),
    (LINKED, "~/linked", True, True, None),
    (LINKED, "~/real", True, True, None),
    (MOZILLA, "~/other", False, False, None),
    (MOZILLA, "~/.mozilla-other", False, False, None),
    (MOZILLA, "~/.mozilla/../other", False, False, None),
    (MOZILLA, "~/other/*.txt", False, False, None),
    (MOZILLA, "~/.mozill[a]-other", False, False, None),
    (MOZILLA, ".mozilla", False, False, None),
    (MOZILLA, "../.mozilla", False, True, RELATIVE),
    (MOZILLA, "..", False, True, RELATIVE),
    (MOZILLA, "../lnk", False, True, RELATIVE),
    (MOZILLA, "~/.moz*", False, True, PATTERN),
    (MOZILLA, "~/.mozill?", False, True, PATTERN),
    (MOZILLA, "~/.mozill[a]", False, True, PATTERN),
    (MOZILLA, "~/.{mozilla,other}", False, True, PATTERN),
    (MOZILLA, "HOM?/.mozilla", False, True, PATTERN),
    (MOZILLA, "HOM?", False, True, PATTERN),
    (MOZILLA, "/**/logins.json", False, True, PATTERN),
    (MOZILLA, "~/.moz*/firefox/logins.json", False, True, PATTERN),
    (MOZILLA, "~/.mozill?/firefox", False, True, PATTERN),
    (MOZILLA, "~/.mozilla/fire*", False, True, PATTERN),
    (MOZILLA, "~/lnk/*.json", False, True, PATTERN),
    # Both follow the `..` through the name `o*` as written, and land on the place. A sandbox that matched the
    # pattern to the folder `other` would land there too.
    (MOZILLA, "~/o*/../.mozilla", True, True, None),
    (MOZILLA, "~/.mozill[[:alpha:]]", False, True, PATTERN),
    (MOZILLA, r"~/\.mozilla*", False, True, PATTERN),
    (MOZILLA, r"~/\.mozilla", False, True, PATTERN),
    (MOZILLA, "../.moz*", False, True, PATTERN),
    (LINKED, "~/link*", False, True, PATTERN),
    (LINKED, "~/rea?", False, True, PATTERN),
    (MOZILLA, "~/.mozilla/firefox", False, True, INSIDE),
    (MOZILLA, "~/lnk/firefox", False, True, INSIDE),
]


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture
def two_tools(tmp_path, base, monkeypatch):
    """(sandbox-lock's answer, the doctor's answer) for a place and an `allowRead` entry, from their own functions, in
    a made-up home with no managed settings."""
    home = tmp_path / "home"
    for folder in (".claude", ".mozilla/firefox", "d", "other", "real"):
        (home / folder).mkdir(parents=True)
    (home / "lnk").symlink_to(".mozilla")
    (home / "linked").symlink_to("real")
    (home / "d/up").symlink_to("..")
    (tmp_path / "managed").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_LOCK_MANAGED_DIR", str(tmp_path / "managed"))
    lock = load("sandbox_lock", base / source_path("private_dot_local/bin/executable_sandbox-lock"))
    doctor = load("overlay_doctor", base / "setup/overlay-doctor")
    files = {"settings": str(home / ".claude/settings.json"), "list": str(tmp_path / "list.json")}

    def ask(place, entry):
        where = str(home) + place[1:].rstrip("/")
        entry = entry.replace("HOME", str(home)).replace("HOM?", str(home)[:-1] + "?")
        settings = {"sandbox": {"enabled": True, "filesystem": {"denyRead": [where], "allowRead": [entry]}}}
        for name, said in (("settings", settings), ("list", {"entries": [where]})):
            Path(files[name]).write_text(json.dumps(said))
            os.chmod(files[name], 0o600)
        lacking, opened = doctor.open_ways(place, settings)
        assert not [x for x in lacking if "denyRead" in x], "the place isn't denied, so the table asks nothing"
        return bool(lock.cancels(files)), bool(opened)
    return ask


@pytest.mark.parametrize("place,entry,lock,doctor,differs", ENTRIES)
def test_the_doctor_and_sandbox_lock_read_an_entry_the_same_way(two_tools, place, entry, lock, doctor, differs):
    assert (lock != doctor) == (differs in (RELATIVE, PATTERN, INSIDE)), "a row that differs needs its reason, and no other"
    said_lock, said_doctor = two_tools(place, entry)
    assert said_doctor == doctor, "the doctor"
    assert said_lock == lock, ("sandbox-lock reads this entry otherwise now. Where it is mended, make the row's two "
                               "answers the same and take the mark %s out" % differs)


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_on_macos_an_open_path_in_another_case_is_red_and_a_deny_in_another_case_is_none(tmp_path, base, monkeypatch,
                                                                                       platform):
    monkeypatch.setenv("HOME", str(tmp_path))
    doctor = load("overlay_doctor", base / "setup/overlay-doctor")
    monkeypatch.setattr(doctor, "sys", types.SimpleNamespace(platform=platform))

    def ways(place, deny, allow, rules):
        return doctor.open_ways(place, {"permissions": {"deny": rules}, "sandbox": {"filesystem": {
            "denyRead": deny, "allowRead": allow}}})

    for place, entry in ((MOZILLA, "~/.MOZILLA"), (MOZILLA, "~/.Mozilla/Firefox"), (MOZILLA, "~/.MOZ*"),
                         (MOZILLA, "~/.Mozill?/firefox"), (MOZILLA, "../.Mozilla"), (MOZILLA, "~/.MOZ{ILLA,x}"),
                         ("~/.config/gh/hosts.yml", "~/.CONFIG"), ("~/Library/Caches/Firefox/", "~/library/c*")):
        lacking, opened = ways(place, [place.rstrip("/")], [entry], ["Read"])
        assert not lacking and bool(opened) == (platform == "darwin"), entry
    assert not ways(MOZILLA, ["~/.mozilla"], ["~/.MOZILLA-other", "~/Other/*.txt"], ["Read"])[1]
    assert ways(MOZILLA, ["~/.MOZILLA"], [], ["Read(~/.Mozilla)", "Read(~/.Mozilla/**)"])[0] == [
        "sandbox.filesystem.denyRead ~/.mozilla", "permissions.deny Read(~/.mozilla)", "permissions.deny Read(~/.mozilla/**)"]


def set_sandbox(**keys):
    def change(declared):
        for key, value in keys.items():
            node = declared["sandbox"]["filesystem"] if key == "disabled" else declared["sandbox"]
            node[key] = value
            if value is None:
                del node[key]
    return change


@pytest.mark.parametrize("keys,said", [
    (dict(enabled=False), "sandbox.enabled is false"), (dict(enabled=None), "sandbox.enabled is not set"),
    (dict(enabled="true"), 'sandbox.enabled is "true"'), (dict(disabled=True), "sandbox.filesystem.disabled is true"),
    (dict(disabled="true"), 'sandbox.filesystem.disabled is "true"'),
    (dict(excludedCommands=["*"]), "sandbox.excludedCommands holds *"),
    (dict(excludedCommands=["git *", " ** "]), "sandbox.excludedCommands holds **"),
])
@pytest.mark.parametrize("there", [True, False])
def test_a_sandbox_that_keeps_no_command_out_is_red(layer, keys, said, there):
    if there:
        (layer.home / ".netrc").write_text("")
    layer.declare(set_sandbox(**keys))
    _, out, [red] = layer.doctor()
    assert "login files: no denyRead keeps a command out of a login place: " + said in red
    assert "OK          login files" not in out


def test_a_command_outside_the_sandbox_is_named_and_the_run_does_not_end_as_a_plain_pass(layer):
    layer.declare(set_sandbox(excludedCommands=["cat *", "example-tool *"], allowUnsandboxedCommands=False))
    rc, out, _ = layer.doctor()
    [said] = [x for x in out.splitlines() if "example-tool" in x]
    assert rc == 0 and said.startswith("  NOT CHECKED login-files for sandbox.excludedCommands: ")
    assert "cat *; example-tool *" in said and "can print every login on this machine" in said
    assert "NOT CHECKED: login-files for sandbox.excludedCommands." in out.splitlines()[-1]


@pytest.mark.parametrize("value,said", [(None, "not set"), (True, "true"), ("false", '"false"'), (False, None)])
def test_a_session_that_may_ask_to_leave_the_sandbox_is_named(layer, value, said):
    layer.declare(lambda d: d["sandbox"].update({} if value is None else {"allowUnsandboxedCommands": value}))
    rc, out, _ = layer.doctor()
    lines = [x for x in out.splitlines() if x.startswith("  NOT CHECKED login-files for sandbox.allowUnsandboxedCommands: ")]
    assert rc == 0 and len(lines) == (said is not None), out
    if said:
        assert "it is %s, so a session may ask" % said in lines[0]
        assert out.splitlines()[-1].endswith(" login-files for sandbox.allowUnsandboxedCommands.")
    else:
        assert "NOT CHECKED" not in out


# --- sending-and-running --------------------------------------------------------------------------

def exact_too(rules):
    """The rules as the skeleton denies them: after each with a `*`, the exact name for the first account."""
    return [x for r in rules for x in ([r, r.replace("*", "")] if "*" in r else [r])]


def test_each_listed_deny_that_goes_is_named(layer):
    listed = [rule for rule, _ in rows(layer.base / "setup" / "outside-denies")]
    layer.declare(lambda d: d["permissions"].update(deny=[x for x in d["permissions"]["deny"] if x not in exact_too(listed)]))
    red = layer.doctor()[2]
    assert len(red) == len(listed)
    for rule in listed:
        assert any("lack permissions.deny %s (" % ", ".join(exact_too([rule])) in x for x in red), rule


def test_a_wider_rule_covers_a_listed_one_and_a_narrower_one_does_not(layer):
    listed = [rule for rule, _ in rows(layer.base / "setup" / "outside-denies")]
    mail = [r for r in listed if r.startswith("mcp__")]

    def only(*rules):
        return lambda d: d["permissions"].update(deny=[x for x in listed if x not in mail and "(" not in x] + list(rules))
    exact = [r.replace("*", "") for r in mail]
    layer.declare(only("mcp__*", "Agent", *exact))
    assert layer.doctor()[2] == []
    layer.declare(only("mcp__*", "Agent", "mcp__claude_ai_Gmail", "mcp__claude_ai_Google_Calendar"))
    assert layer.doctor()[2] == [], "an exact rule for a whole server covers each of its tools"
    layer.declare(only(*exact, "Agent(isolation:remote)"))
    assert len(layer.doctor()[2]) == len(mail)


@pytest.mark.parametrize("rule,wide", [("RemoteTrigger", "Remote*"), ("RemoteTrigger", "*"),
                                       ("Agent(isolation:remote)", "Agent*"), ("Agent(isolation:remote)", "Agent(*)")])
def test_a_pattern_alone_never_counts_for_a_plain_rule(layer, rule, wide):
    layer.declare(lambda d: d["permissions"].update(deny=[wide if x == rule else x for x in d["permissions"]["deny"]]))
    _, out, [red] = layer.doctor()
    assert "lack permissions.deny %s (" % rule in red
    assert ("a `*` pattern alone isn't counted" in out) == (wide != "Agent(*)")


def test_the_plain_server_is_asked_for_beside_a_second_account(layer):
    """With exact names for a second account only, the first account's server stays open."""
    mail = [r for r, _ in rows(layer.base / "setup" / "outside-denies") if "Gmail*" in r]
    layer.declare(lambda d: d["permissions"].update(deny=[
        x.replace("Gmail__", "Gmail_an_invented_account__") for x in d["permissions"]["deny"]]))
    red = layer.doctor()[2]
    assert len(red) == len(mail)
    assert all("lack permissions.deny %s (" % x.replace("*", "") in "\n".join(red) for x in mail)


def test_a_pattern_alone_is_not_counted_and_the_doctor_says_so(layer):
    mail = [r for r, _ in rows(layer.base / "setup" / "outside-denies") if "*" in r]
    exact = [r.replace("*", "") for r in mail]
    layer.declare(lambda d: d["permissions"].update(deny=[x for x in d["permissions"]["deny"] if x not in exact]))
    _, out, red = layer.doctor()
    assert len(red) == len(mail) and all("lack permissions.deny %s (" % x in "\n".join(red) for x in exact)
    assert out.count("a `*` pattern alone isn't counted") == len(mail)


def test_each_account_that_a_rule_names_needs_every_listed_tool(layer):
    """One exact rule of a second account names its server; the rest of its tools are then asked for."""
    second = "mcp__claude_ai_Gmail_an_invented_account__"
    tools = [r.rpartition("__")[2] for r, _ in rows(layer.base / "setup" / "outside-denies") if "Gmail*" in r]
    _, out, _ = layer.doctor()
    assert "by exact name for 2 server(s): mcp__claude_ai_Gmail mcp__claude_ai_Google_Calendar." in out
    layer.declare(lambda d: d["permissions"]["deny"].append(second + tools[0]))
    red = layer.doctor()[2]
    assert len(red) == len(tools) - 1
    assert all("lack permissions.deny %s (" % (second + t) in "\n".join(red) for t in tools[1:])
    layer.declare(lambda d: d["permissions"]["deny"].extend(second + t for t in tools[1:]))
    rc, out, _ = layer.doctor()
    assert rc == 0 and "for 3 server(s)" in out


# --- a way to say no ------------------------------------------------------------------------------

def test_each_check_can_be_left_out_with_a_reason_that_is_printed(layer):
    (layer.home / ".netrc").write_text("")
    for rel in (MARKERS, SENSITIVE):
        (layer.src / rel).unlink()
    layer.declare(deny_nothing)
    for name in CHECKS:
        assert layer.doctor()[0] == 1, name
        layer.leave_out(name)
    rc, out, _ = layer.doctor()
    assert rc == 0, out
    for name in CHECKS:
        assert "LEFT OUT    %s: an invented reason" % name in out


@pytest.mark.parametrize("line,said", [("login-files\n", "without a reason"), ("login-files\t \n", "without a reason"),
                                       ("login-file\ta reason\n", "names no check"),
                                       ("login-files ~/.netrc\n", "without a reason"),
                                       ("login-files ~/.npmrc it holds settings only\n", "a space isn't one"),
                                       ("settings-merge an invented reason\n", "a space isn't one"),
                                       ("login-files ~/.netrcs\ta reason\n", "not in the base's setup/login-places"),
                                       ("login-files RemoteTrigger\ta reason\n", "not in the base's setup/login-places"),
                                       ("sending-and-running mcp__claude_ai_Gmail*\ta reason\n", "setup/outside-denies"),
                                       ("settings-merge ~/.netrc\ta reason\n", "has no list")])
def test_a_line_that_leaves_out_nothing_is_red(layer, line, said):
    (layer.src / "CHECKS-LEFT-OUT").write_text(line)
    _, out, [red] = layer.doctor()
    assert "line 1" in red and said in red and "OK          login files" in out


def test_one_place_and_one_deny_can_be_left_out_and_the_rest_is_still_checked(layer):
    for name in (".netrc", ".npmrc"):
        (layer.home / name).write_text("")
    folder = layer.home / "Library/Application Support/Firefox"
    folder.mkdir(parents=True)
    layer.declare(deny_nothing)
    assert len(login_red(layer)) == 3
    layer.leave_out("login-files ~/.netrc", "login-files ~/Library/Application Support/Firefox/")
    _, out, red = layer.doctor()
    [login] = [x for x in red if "login files:" in x]
    assert "~/.npmrc" in login
    for said in ("~/.netrc", "~/Library/Application Support/Firefox"):
        assert "LEFT OUT    login-files %s: an invented reason" % said in out
    rules = [r for r, _ in rows(layer.base / "setup" / "outside-denies")]
    assert len([x for x in red if "sending and running" in x]) == len(rules)
    layer.leave_out("sending-and-running " + rules[0], "sending-and-running Agent(isolation:remote)")
    _, out, red = layer.doctor()
    left = [x for x in red if "sending and running" in x]
    assert len(left) == len(rules) - 2 and not [x for x in left if rules[0] in x or "Agent(" in x]
    assert "LEFT OUT    sending-and-running %s: an invented reason" % rules[0] in out


def test_a_layer_from_before_these_files_is_told_what_it_lacks(layer):
    for rel in (MARKERS, SENSITIVE, "LEAK-EXAMPLES", "CHECKS-LEFT-OUT", FRAGMENT):
        (layer.src / rel).unlink()
    (layer.home / ".netrc").write_text("")
    red = "\n".join(layer.doctor()[2])
    assert "leak patterns: neither" in red and "login files: ~/.netrc" in red and "RemoteTrigger" in red


# --- the two lists --------------------------------------------------------------------------------

# --- both forms of a repository -------------------------------------------------------------------
# The files that chezmoi reads lie at the checkout's top (the old form), or in the folder that
# .chezmoiroot names, with the scripts in its .chezmoiscripts/ (the moved form).

STAYS = {".git", "README.md", "CLAUDE.md", "AGENTS.md", "PRIVATE-REASONS", "LEAK-EXAMPLES", "CHECKS-LEFT-OUT",
         "docs", "tests", "setup", "tools", "overlay-skeleton", ".skill-page-limits", ".chezmoiroot"}
LONG_PAGE = "dot_claude/skills/long/SKILL.md"
GATE = "run_onchange_install-test-gate.sh.tmpl"


def move(tree):
    """Give TREE the moved form, in place."""
    home = tree / "home"
    (home / ".chezmoiscripts").mkdir(parents=True)
    for entry in list(tree.iterdir()):
        if entry.name not in STAYS and entry != home:
            entry.rename((home / ".chezmoiscripts" if entry.name.startswith("run_") else home) / entry.name)
    (tree / ".chezmoiroot").write_text("home\n")
    # The base's apply-suites.py, which the doctor loads, reads the settings merge at the top. It learns the
    # source folder in the move itself.
    suites = tree / "tests" / "apply-suites.py"
    if suites.exists():
        suites.write_text(suites.read_text().replace('.parent.parent / "dot_claude"', '.parent.parent / "home/dot_claude"'))
    ignore = home / ".chezmoiignore"
    if ignore.exists():
        # A script in .chezmoiscripts/ is ignored by its name with that folder, and by no other.
        ignore.write_text(ignore.read_text().replace("\noff.sh\n", "\n.chezmoiscripts/off.sh\n"))
    listed = tree / ".skill-page-limits"
    if listed.exists():
        (tree / "setup" / listed.name).write_text(listed.read_text().replace("dot_claude/", "home/dot_claude/"))
        listed.unlink()


def to_top(tree):
    """Give TREE, a copy of this base, the old form: a layer meets a base of either form."""
    home = tree / source_path()
    # The copy holds only what this suite declares, which can be no script.
    for folder in filter(Path.is_dir, (home / ".chezmoiscripts", home)):
        for entry in list(folder.iterdir()):
            if entry != home / ".chezmoiscripts":
                entry.rename(tree / entry.name)
        folder.rmdir()
    (tree / ".chezmoiroot").unlink()
    ignore = tree / ".chezmoiignore"
    # At the top the checkout's own files need their lines.
    ignore.write_text("".join(f"{name}\n" for name in sorted(STAYS) if not name.startswith("."))
                      + (ignore.read_text().replace(".chezmoiscripts/", "") if ignore.exists() else ""))
    suites = tree / "tests" / "apply-suites.py"
    suites.write_text(suites.read_text().replace('.parent.parent / "home" / "dot_claude"', '.parent.parent / "dot_claude"')
                      .replace('.parent.parent / "home/private_dot_local/', '.parent.parent / "private_dot_local/'))
    listed = tree / ".skill-page-limits"
    if listed.exists():
        listed.write_text(listed.read_text().replace("home/dot_claude/", "dot_claude/"))


def add(tree, files):
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        with open(tree / rel, "a") as f:
            f.write(text)


@pytest.fixture
def own_base(tmp_path, base):
    """A copy of the base that a test may change, with a skill page that its list allows to be long."""
    made = tmp_path / "base"
    shutil.copytree(base, made, symlinks=True)
    to_top(made)
    add(made, {LONG_PAGE: "x" * 15000, ".skill-page-limits": LONG_PAGE + " 15000\n",
               "dot_claude/skills/asks/SKILL.md": "Read ~/.dotlocal/skills/asks.md and ~/.dotlocal/skills/gone.md.\n",
               "dot_config/demo/shared.conf": "base\n", "private_dot_demo/a": "base\n",
               "private_dot_ext/a": "base\n",
               "dot_kept/below/b": "base\n", ".chezmoiremove": ".old-base\n"})
    return made


def with_faults(layer):
    """A layer with something for each part of the doctor to say."""
    add(layer.src, {
        "dot_config/demo/shared.conf": "layer\n",                             # both layers have it
        "dot_demo/b": "layer\n",                                              # the base's is private_
        "exact_dot_kept/c": "layer\n", "exact_dot_mine/d": "layer\n",         # the first deletes the base's
        ".chezmoiexternal.toml": '[".ext/thing"]\n    type = "git-repo"\n',
        "dot_dotlocal/skills/asks.md": "private\n",
        "dot_dotlocal/worktrunk.toml": "", "dot_dotlocal/mise/miserc.extra.toml": "",
        "run_onchange_after_own.sh.tmpl": '# {{ include "dot_dotlocal/gone.yaml" | sha256sum }}\n',
        "run_onchange_after_off.sh.tmpl": '# {{ include "dot_dotlocal/gone.yaml" | sha256sum }}\n',
        "tests/run-all.sh": "", "tests/test_exact_words": "",
        # A script has no exact_ or remove_ attribute, whatever its name holds.
        "run_once_after_remove_old.sh": "#!/bin/sh\n",
        "PRIVATE-REASONS": "run_onchange_after_own*\tinfra\tan invented reason\n.demo/*\tno-such-reason\t-\n",
        "LEAK-EXAMPLES": "pass\tsee XMPL[+]-0099\n",
        "CHECKS-LEFT-OUT": "login-files ~/.npmrc\tan invented reason\nno-such-check\tan invented reason\n",
        "Devel/mani.yaml.tmpl": "projects:\n  a:\n    canonicalDuties: claude/seats/duties/a.md\n",
        "dot_dotlocal/claude/seats/duties/a.md": "FIXME(seat-duties)\n",
    })
    (layer.src / ".chezmoiremove").write_text(".old-layer\n")
    (layer.src / "run_onchange_after_generate-worktrunk-config.sh.tmpl").write_text("#!/bin/sh\n")
    add(layer.src, {".chezmoiignore": "off.sh\n"})
    layer.edit("dot_gitignore_global", "\n.worktrees/\n", "\n")
    (layer.src / FRAGMENT).rename(layer.src / (FRAGMENT + ".tmpl"))
    (layer.src / MARKERS).rename(layer.src / (MARKERS + ".tmpl"))
    layer.edit(MARKERS + ".tmpl", "\\bXMPL-", '\\b{{ include "dot_dotlocal/name" | trim }}-')
    add(layer.src, {"dot_dotlocal/name": "XMPL\n"})


def said(layer, base):
    """The doctor's lines, sorted, since it meets the files in the folder's own order. Left out are the
    line that names the source folder, and that folder's part in the path of the audited one. A script's
    path loses .chezmoiscripts/."""
    _, out, _ = layer.doctor(base)
    lines = [x for x in out.splitlines() if ".chezmoiroot moves the source root to home" not in x]
    return sorted(x.replace("auditing %s/home" % layer.src, "auditing %s" % layer.src).replace(".chezmoiscripts/", "")
                  .replace("%s/home/" % base, "BASE/").replace("%s/" % base, "BASE/") for x in lines)


@pytest.mark.parametrize("moves", ["the layer", "the base", "both"])
@pytest.mark.parametrize("faults", [False, True], ids=["filled", "with-faults"])
def test_a_layer_gets_the_same_lines_in_both_forms(layer, own_base, faults, moves):
    if faults:
        with_faults(layer)
    before = said(layer, own_base)
    if faults:      # each part has something to say, so that equal does not mean empty
        text = "\n".join(before)
        for part in ("co-owned file '.config/demo/shared.conf'", "'~/.demo' is managed by both layers",
                     "exact_ on ~/.kept, where the base manages", "exact_ on ~/.mine, which only this layer",
                     "removes (overlay)  .old-layer", "'~/.ext' is managed by both layers",
                     "'asks' -> fragment asks.md supplied", "'asks' defers to gone.md",
                     "'long' page is 15000 bytes, 1000 over the 14000-byte limit; a known long page",
                     "own.sh.tmpl includes dot_dotlocal/gone.yaml", "generate-worktrunk-config.sh.tmpl does not hash Devel/mani.yaml",
                     "trust-mise-configs.sh.tmpl (", "tests/run-all.sh has no commit gate",
                     "UNREASONED  run_onchange_after_off.sh", "BADREASON   .demo/b", "LEAK-EXAMPLES line",
                     "LEFT OUT    login-files ~/.npmrc", "names no check", "PLACEHOLDER dot_dotlocal/claude/seats/duties/a.md",
                     "lacks the base default", "OK          settings: each deny"):
            assert part in text, (part, text)
        assert "run_onchange_after_own.sh\n" not in text and "off.sh.tmpl includes" not in text
        assert "remove_ on" not in text, text
    if moves != "the layer":
        move(own_base)
    if moves != "the base":
        move(layer.src)
    assert said(layer, own_base) == before


def test_a_file_that_two_moved_layers_share_is_reported(layer, own_base):
    add(layer.src, {"dot_config/demo/shared.conf": "layer\n"})
    move(own_base)
    move(layer.src)
    rc, out, _ = layer.doctor(own_base)
    assert rc == 1 and "CONFLICT    co-owned file '.config/demo/shared.conf' is managed by BOTH layers" in out, out


def test_in_a_moved_layer_a_folder_named_like_one_of_the_checkouts_own_deploys(layer, own_base):
    """At the top, tests/ and setup/ are the repository's own. Below the source folder chezmoi deploys them."""
    move(own_base)
    move(layer.src)
    for tree in (own_base, layer.src):
        add(tree, {"home/setup/shared": "x\n", "setup/not-shared": "x\n"})
    _, out, _ = layer.doctor(own_base)
    assert "co-owned file 'setup/shared'" in out and "not-shared" not in out, out


@pytest.mark.parametrize("name", [GATE, GATE.replace("onchange_", "onchange_after_")])
@pytest.mark.parametrize("moved", [False, True], ids=["old", "moved"])
def test_a_layer_with_a_gate_script_is_not_told_to_add_one(layer, own_base, name, moved):
    add(layer.src, {"tests/run-all.sh": ""})
    if moved:
        move(layer.src)
    assert "has no commit gate" in layer.doctor(own_base)[1]
    add(layer.src, {("home/.chezmoiscripts/" if moved else "") + name: ""})
    assert "has no commit gate" not in layer.doctor(own_base)[1]


@pytest.mark.parametrize("which", ["base", "layer"])
def test_a_chezmoiroot_that_names_no_folder_stops_the_doctor(layer, own_base, which):
    tree = own_base if which == "base" else layer.src
    (tree / ".chezmoiroot").write_text("nowhere\n")
    run = lambda *args: subprocess.run([sys.executable, str(own_base / "setup" / "overlay-doctor"), *args],
                                       env=dict(layer.env, BASE_SRC=str(own_base)), capture_output=True, text=True)
    done = run()
    assert done.returncode == 2 and "%s/.chezmoiroot names 'nowhere'" % tree in done.stderr, done.stderr
    # --triggers reads the layer alone, so what is wrong with the base does not stop a layer's commit.
    assert run("--triggers").returncode == (0 if which == "base" else 2)


# What a .chezmoiroot holds. chezmoi trims the whole file, cleans the path, and refuses an empty one, an
# absolute one and one with "..".
# chezmoi refuses this path up to 2.75.0, and reads it as "home" from 2.75.1, which refuses only a path that
# leaves the checkout. The doctor and the gate refuse any ".." on every version.
UP_AND_BACK = "a/../home\n"
ROOT_FILES = ["home\n", "  home  \n", "\nhome\n", "home/\n", "home\nother\n", "", "  \n\n", "\thome\r\n",
              "./home\n", "a//b/\n", ".\n", "/home\n", UP_AND_BACK, "a/../../home\n"]


def chezmoi_reads(layer, top):
    """The folder of TOP that chezmoi reads, relative to it, or None where it refuses the .chezmoiroot."""
    away = top.parent
    done = subprocess.run(["chezmoi", "--source", str(top), "--config", os.devnull, "--config-format", "toml",
                           "--persistent-state", str(away / "state.boltdb"), "--cache", str(away / "cache"),
                           "source-path"], env=layer.env, capture_output=True, text=True)
    if done.returncode:
        assert "invalid path" in done.stderr, done.stderr
        return None
    return os.path.relpath(done.stdout[:-1], top)


def doctor_reads(layer, top):
    """The same answer from the doctor's source_folder."""
    loader = importlib.machinery.SourceFileLoader("doctor", str(layer.base / "setup" / "overlay-doctor"))
    doctor = importlib.util.module_from_spec(importlib.util.spec_from_loader("doctor", loader))
    loader.exec_module(doctor)
    try:
        return os.path.relpath(doctor.source_folder(str(top)), top)
    except doctor.Exit:
        return None


def hook_reads(layer, top):
    """The same answer from the hook that install-test-gate writes. Its pattern matches nothing, so it names
    the folder in the line that refuses the commit, and lets the commit pass where the folder is the top."""
    git = ["git", "-C", str(top), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false"]
    run = lambda argv: subprocess.run(argv, env=layer.env, capture_output=True, text=True)
    assert run(git + ["add", "-A"]).returncode == 0
    made = run(["sh", str(layer.base / source_path("private_dot_local") / "bin" / "executable_install-test-gate"), str(top),
                "--label", "t", "--skip-var", "SKIP_T", "--paths", "^never$"])
    assert made.returncode == 0, made.stderr
    done = run(git + ["commit", "-qm", "change"])
    if not done.returncode:
        return "."
    if "a path that chezmoi refuses" in done.stderr:
        return None
    named = re.search(r"no tracked file below (.*)/, where", done.stderr, re.S)
    assert named, done.stderr
    return named.group(1)


@pytest.mark.parametrize("held", ROOT_FILES, ids=[repr(x) for x in ROOT_FILES])
def test_the_doctor_and_the_gate_name_the_folder_that_chezmoi_reads(layer, tmp_path, held):
    top = tmp_path / "checkout"
    for folder in ("home", "home\nother", "a/b"):
        add(top, {folder + "/dot_file": "x\n"})
    (top / ".chezmoiroot").write_bytes(held.encode())
    subprocess.run(["git", "init", "-q", str(top)], env=layer.env, check=True)
    read = chezmoi_reads(layer, top)
    if held == UP_AND_BACK and read == "home":
        read = None
    assert (doctor_reads(layer, top), hook_reads(layer, top)) == (read, read)


def test_the_lists_are_well_formed_and_the_skeleton_denies_just_what_they_name(layer):
    places = rows(layer.base / "setup" / "login-places")
    outside = [rule for rule, _ in rows(layer.base / "setup" / "outside-denies")]
    names = [p for p, _ in places]
    assert len(names) == len(set(names)) and len(outside) == len(set(outside))
    for place, program in places:
        assert re.fullmatch(r"~/[A-Za-z0-9._ /-]+", place) and program.strip(), place
    done = subprocess.run(["bash", str(layer.src / FRAGMENT)], capture_output=True, text=True, check=True)
    declared = json.loads(done.stdout)["declared"]
    assert declared["sandbox"]["filesystem"]["denyRead"] == [p.rstrip("/") for p in names]
    reads = [r for p in names for r in (["Read(%s)" % p.rstrip("/")] + (["Read(%s**)" % p] if p.endswith("/") else []))]
    assert declared["permissions"]["deny"] == reads + exact_too(outside)
    assert not [r for r in outside if fnmatch.fnmatchcase("mcp__claude_ai_Gmail__create_draft", r)]


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    # A folder of its own, deleted at the end: pytest keeps three, and /tmp can run out of inodes.
    made = tempfile.mkdtemp(prefix="overlay-checks-")
    try:
        done = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", made, "-n", workers, *sys.argv[1:]])
    finally:
        shutil.rmtree(made, ignore_errors=True)
    sys.exit(done)
