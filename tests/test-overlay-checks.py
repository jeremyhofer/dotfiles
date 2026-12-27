#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The four checks that `setup/overlay-doctor` makes on every private layer: leak-patterns, settings-merge,
login-files and sending-and-running. Each is seen green on the filled skeleton and red on a planted fault.

Run: python3 tests/apply-suites.py run test-overlay-checks.py

The layer is what setup/scaffold-overlay makes of overlay-skeleton/, with each FIXME(overlay-doctor) line
deleted, as its README says. The base is a copy of this checkout, with the real leak-guard, the real merge
and the real chezmoi. The home is a new folder, so no login place of the machine is looked at.
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import source_copy  # noqa: E402

MARK = "FIXME(overlay-doctor)"
FRAGMENT = "dot_dotlocal/claude/executable_settings-declared"
MARKERS = "dot_dotlocal/git-leak-markers"
SENSITIVE = "dot_dotlocal/git-leak-sensitive"
MERGE = "dot_claude/modify_settings.json.tmpl"
CHECKS = ("leak-patterns", "settings-merge", "login-files", "sending-and-running")
KEYS = (("permissions", "deny"), ("sandbox", "filesystem", "denyRead"))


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

    def leave_out(self, *names):
        with open(self.src / "CHECKS-LEFT-OUT", "a") as f:
            f.writelines("%s\tan invented reason\n" % name for name in names)

    def doctor(self, base=None, **env):
        """(exit status, its output, the lines that made it red)"""
        done = subprocess.run([sys.executable, str((base or self.base) / "setup" / "overlay-doctor")],
                              env=dict(self.env, **dict({"BASE_SRC": str(base or self.base)}, **env)), timeout=300,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        red = [x.strip() for x in done.stdout.splitlines() if re.match(r"  (MISSING|PLACEHOLDER) ", x)]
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
                 "OK          settings: each deny", "OK          login files: 0 listed", "OK          sending and running"):
        assert line in out, line
    assert "NOT CHECKED" not in out and "LEFT OUT" not in out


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
    assert len(layer.doctor()[2]) == 2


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
    (bindir / "fleet-decl").symlink_to(layer.base / "private_dot_local/bin/executable_fleet-decl")
    env = dict(layer.env, PATH="%s:%s" % (bindir, layer.env["PATH"]))

    def guard():
        for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
            subprocess.run(argv, cwd=layer.src, env=env, check=True)
        return subprocess.run([sys.executable, str(layer.base / "private_dot_local/bin/executable_leak-guard"), "pre-commit"],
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
    assert red and all("a deny of the base: permissions.deny Edit(~/." in x for x in red)
    assert any(x.endswith("Edit(~/.claude/settings.json)") for x in red)


@pytest.mark.parametrize("key,path", [("permissions.deny", ("permissions",)),
                                      ("sandbox.filesystem.denyRead", ("sandbox", "filesystem"))])
def test_a_deny_list_that_the_merge_drops_is_red(layer, key, path):
    def blank(declared):
        for part in path:
            declared = declared[part]
        declared[key.rpartition(".")[2]].append("")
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
    (["~/.mozill"], ["Read"], "sandbox.filesystem.denyRead ~/.mozilla"),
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


def test_a_place_that_the_settings_open_again_is_red(layer):
    (layer.home / ".mozilla").mkdir()
    layer.declare(lambda d: d["sandbox"]["filesystem"].update(denyRead=["~"], allowRead=["~/.mozilla"]))
    [red] = login_red(layer)
    assert red.endswith("lack sandbox.filesystem.denyRead ~/.mozilla")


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
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
