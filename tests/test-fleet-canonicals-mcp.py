#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for `canonicalMcpConfig`, the server file a seat's launch passes to `claude --mcp-config`: what
fleet-decl refuses in the record, what `fleet-canonicals` refuses of the file, where the flag stands in the
launch, and that such a seat is never woken in place.

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-mcp
 or: uv run --script tests/test-fleet-canonicals-mcp.py [-k <pattern>]

No test can write under /usr/local/lib or own a file as root. A folder under the case's tmp_path stands
for `/`: the file checks take the expected owner and the `lstat` to use as arguments. The process cases run
the real tool through a wrapper that hands it those two, in the fixtures of tests/test-fleet-canonicals.py.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
import time
import types
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
BIN = HERE.parent / source_path("private_dot_local/bin")


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


T = _load("tests_fleet_canonicals_for_mcp", HERE / "test-fleet-canonicals.py")
world, fx, leak, rs, gate = T.world, T.fx, T.leak, T.rs, T.gate
REAL_TOOL = T.TOOL

SERVER = "/usr/local/lib/example-server/server.json"
FOLDER = "/usr/local/lib/example-server"
KEY = "    canonicalMcpConfig: %s\n"
FOREIGN = 65534         # what root's files show as inside a sandbox


def tree(base):
    """BASE as `/`, holding SERVER, every folder 0755 and the file 0644."""
    base.mkdir()
    base.chmod(0o755)
    folder = base
    for part in SERVER[1:].split("/")[:-1]:
        folder = folder / part
        folder.mkdir()
        folder.chmod(0o755)
    f = folder / "server.json"
    f.write_text('{"mcpServers": {}}\n')
    f.chmod(0o644)
    return base


def under(base, logical):
    return Path(str(base) + logical)


def lstat_in(base, foreign=()):
    """`os.lstat` with BASE as `/`; a path in FOREIGN shows another owner."""
    def lstat(at):
        st = os.lstat(str(base) + at)
        if at in foreign:
            return types.SimpleNamespace(st_mode=st.st_mode, st_uid=FOREIGN)
        return st
    return lstat


def read_in(base):
    """The reader of `mcp_file_problem` with BASE as `/`."""
    def read(at):
        with open(str(base) + at, "rb") as fh:
            return fh.read()
    return read


def holding(data):
    return lambda base: under(base, SERVER).write_bytes(data)


def relink(base, logical):
    """Put a link where LOGICAL is, pointing at what was there."""
    p = under(base, logical)
    moved = p.with_name(p.name + "-real")
    p.rename(moved)
    p.symlink_to(moved.name)


def replace_with_folder(base):
    under(base, SERVER).unlink()
    under(base, SERVER).mkdir(mode=0o755)


# Each fault of the file or a folder above it: what breaks it, and the words the refusal gives.
FAULTS = {
    "the file is missing": (lambda b: under(b, SERVER).unlink(), "it is missing"),
    "a folder is missing": (lambda b: shutil.rmtree(under(b, FOLDER)), "the folder %s above it is missing" % FOLDER),
    "not a regular file": (replace_with_folder, "it is not a regular file"),
    "the file writable by group": (lambda b: under(b, SERVER).chmod(0o664), "it can be written by group or others"),
    "the file writable by others": (lambda b: under(b, SERVER).chmod(0o646), "it can be written by group or others"),
    "a folder writable by group": (lambda b: under(b, FOLDER).chmod(0o775),
                                   "the folder %s above it can be written by group or others" % FOLDER),
    "a far folder writable by others": (lambda b: under(b, "/usr").chmod(0o757),
                                        "the folder /usr above it can be written by group or others"),
    "/ writable by others": (lambda b: b.chmod(0o757), "the folder / above it can be written by group or others"),
    "the file is a link": (lambda b: relink(b, SERVER), "it is a symbolic link"),
    "a folder is a link": (lambda b: relink(b, "/usr/local/lib"),
                           "the folder /usr/local/lib above it is a symbolic link"),
    "the file cannot be read": (lambda b: under(b, SERVER).chmod(0o000), "it cannot be read (Permission denied)"),
    "not JSON": (holding(b'{"mcpServers": {}'), "it is not valid JSON (line 1, column "),
    "not UTF-8": (holding(b'{"mcpServers": {"\xff": {}}}'), "it is not valid JSON (it is not UTF-8 text)"),
    # Deep enough that json raises RecursionError: at 100,000 it still reads to the end and says where.
    "nested too deeply": (holding(b"[" * 1000000), "(nested too deeply)"),
    "a number too long to read": (holding(b'{"mcpServers": {}, "n": ' + b"1" * 5000 + b"}"), "it is not valid JSON"),
    "no mcpServers": (holding(b'{"servers": {}}'), "it has no `mcpServers` that is an object"),
    "mcpServers a list": (holding(b'{"mcpServers": []}'), "it has no `mcpServers` that is an object"),
    "mcpServers null": (holding(b'{"mcpServers": null}'), "it has no `mcpServers` that is an object"),
    "not an object": (holding(b'["mcpServers"]'), "it has no `mcpServers` that is an object"),
}


@pytest.fixture(scope="module")
def fc():
    return _load("fc_mcp_unit", REAL_TOOL)


# ---- the file the launch looks at ----------------------------------------------------------------------

def test_a_file_that_passes_every_check_is_accepted(fc, tmp_path):
    base = tree(tmp_path / "root")
    assert fc.mcp_file_problem(SERVER, os.getuid(), lstat_in(base), read_in(base)) == ""


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_each_fault_of_the_file_is_refused_and_named(fc, tmp_path, fault):
    base = tree(tmp_path / "root")
    breaks, words = FAULTS[fault]
    breaks(base)
    why = fc.mcp_file_problem(SERVER, os.getuid(), lstat_in(base), read_in(base))
    assert why.startswith("the MCP server file %s cannot be used: " % SERVER) and words in why, why


@pytest.mark.parametrize("at", [SERVER, "/usr/local", "/"])
def test_another_owner_of_the_file_or_a_folder_is_refused(fc, tmp_path, at):
    base = tree(tmp_path / "root")
    why = fc.mcp_file_problem(SERVER, os.getuid(), lstat_in(base, foreign=(at,)))
    what = "it" if at == SERVER else "the folder %s above it" % at
    assert "%s is owned by uid %d, not by uid %d" % (what, FOREIGN, os.getuid()) in why, why


@pytest.mark.parametrize("data", [b'{"token": "planted-token"', b'{"token": "planted-token"}',
                                  b'"planted-token"', b'{"mcpServers": "planted-token"}',
                                  b'{"planted-token": \xff}'])
def test_a_refusal_prints_none_of_the_files_content(fc, tmp_path, data):
    base = tree(tmp_path / "root")
    holding(data)(base)
    why = fc.mcp_file_problem(SERVER, os.getuid(), lstat_in(base), read_in(base))
    assert why and "planted" not in why and "token" not in why and "0xff" not in why, why


def test_a_relative_path_is_refused_at_the_launch_too(fc):
    assert "not an absolute path" in fc.mcp_file_problem("server.json", os.getuid())


def test_an_unchecked_owner_leaves_every_other_check(fc, tmp_path):
    base = tree(tmp_path / "root")
    assert fc.mcp_file_problem(SERVER, None, lstat_in(base, foreign=(SERVER, "/")), read_in(base)) == ""
    under(base, SERVER).chmod(0o666)
    assert "written by group or others" in fc.mcp_file_problem(SERVER, None, lstat_in(base))


def _decl(answer):
    return lambda *args, **kw: answer


@pytest.mark.parametrize("sandbox,dry,owner,noted", [
    (False, 0, 0, False), (False, 1, 0, False), (True, 0, 0, False), (True, 1, None, True)])
def test_the_owner_asked_for_is_roots_except_in_a_sandboxed_dry_run(fc, monkeypatch, sandbox, dry, owner, noted):
    asked = []
    monkeypatch.setattr(fc, "DECL", _decl((0, SERVER + "\n")))
    monkeypatch.setattr(fc, "in_sandbox", lambda: sandbox)
    monkeypatch.setattr(fc, "mcp_file_problem", lambda path, who, *a: asked.append((path, who)) or "")
    path, note, why = fc.seat_mcp("one-canonical", dry)
    assert (path, why, asked) == (SERVER, None, [(SERVER, owner)]), (path, why, asked)
    assert ("can't check here who owns" in note) is noted and (SERVER in note) is noted, note


@pytest.mark.parametrize("status", [2, 127])
def test_a_record_that_cannot_be_read_refuses_the_start_and_the_wake(fc, monkeypatch, status):
    monkeypatch.setattr(fc, "DECL", _decl((status, "")))
    path, _note, why = fc.seat_mcp("one-canonical")
    assert path is None and "canonicalMcpConfig" in why and "exit %d" % status in why, (path, why)
    assert "canonicalMcpConfig" in (fc.never_woken("one-canonical") or ""), "the wake was not held"


def test_a_seat_without_the_key_gets_no_path_and_may_be_woken(fc, monkeypatch):
    monkeypatch.setattr(fc, "DECL", _decl((1, "")))
    assert fc.seat_mcp("one-canonical") == ("", "", None)
    assert fc.never_woken("one-canonical") is None


def test_the_launch_itself_judges_the_file_again(fc, monkeypatch, tmp_path):
    """Every launch passes launch_canonical, whatever a caller checked before it."""
    launched = []
    monkeypatch.setattr(fc, "launch_refusal", lambda: None)
    monkeypatch.setattr(fc, "read_launch_env", lambda: ([], None))
    monkeypatch.setattr(fc, "DECL", _decl((0, "x\n")))
    monkeypatch.setattr(fc, "runner_override_parts", lambda: {})
    monkeypatch.setattr(fc, "runner_message_parts", lambda: ("", ""))
    monkeypatch.setattr(fc, "resolve_handoff", lambda name: ("/handoff.md", None))
    monkeypatch.setattr(fc, "prepare_context", lambda name: (types.SimpleNamespace(write=lambda: None, note="", args=[]), None))
    monkeypatch.setattr(fc, "start_blocks", lambda name: ("", []))
    monkeypatch.setattr(fc, "new_tmproot", lambda name: str(tmp_path / "scratch"))
    monkeypatch.setattr(fc, "compose_settings", lambda name, root: ("{}", None))
    monkeypatch.setattr(fc, "apply_override_settings", lambda settings, ov: settings)
    monkeypatch.setattr(fc, "make_request_folder", lambda name: None)
    monkeypatch.setattr(fc, "record_tmproot", lambda name, root: True)
    monkeypatch.setattr(fc, "update_checkout", lambda *a: None)
    monkeypatch.setattr(fc, "run_launch", lambda *a: launched.append(a) or 0)
    monkeypatch.setattr(fc, "seat_mcp", lambda name, dry=0: (None, "", "no server file"))
    assert fc.launch_canonical("one-canonical") == 1 and launched == []
    monkeypatch.setattr(fc, "seat_mcp", lambda name, dry=0: (SERVER, "", None))      # the control
    assert fc.launch_canonical("one-canonical") == 0 and launched[0][-1] == SERVER


# ---- where the flag stands -----------------------------------------------------------------------------

def _argv(fc, monkeypatch, resume_uuid=None, mcp=""):
    monkeypatch.setattr(fc, "remote_control_args", lambda name: ["--remote-control", name])
    monkeypatch.setattr(fc, "with_standing_stops", lambda name, rest: (rest, ""))
    return fc.launch_argv("n", "fable", ["--ctx", "f"], "{}", "the prompt", resume_uuid, mcp)[0]


def test_a_seat_without_the_key_starts_with_the_argv_of_before(fc, monkeypatch):
    assert _argv(fc, monkeypatch) == ["--bg", "-n", "n", "--remote-control", "n", "--model", "fable",
                                      "--ctx", "f", "--settings", "{}", "the prompt"]
    assert _argv(fc, monkeypatch, "u") == ["--bg", "-n", "n", "--remote-control", "n", "--model", "fable",
                                           "--resume", "u", "--ctx", "f", "--settings", "{}", "the prompt"]


def test_a_start_and_a_fork_pass_the_same_server_right_before_the_settings(fc, monkeypatch):
    for uuid in (None, "u"):
        argv, plain = _argv(fc, monkeypatch, uuid, SERVER), _argv(fc, monkeypatch, uuid)
        i = argv.index("--mcp-config")
        assert argv[i:i + 3] == ["--mcp-config", SERVER, "--settings"], argv
        assert argv[:i] + argv[i + 2:] == plain, argv
        # --mcp-config takes several values: an option right after the path ends its list.
        assert argv.count("--mcp-config") == 1 and argv[i + 2].startswith("--"), argv


# ---- what fleet-decl refuses in the record -------------------------------------------------------------

SEAT = """projects:
  a:
    scope: internal/a
    leakPolicy: private
    canonical: a-seat
    canonicalIdentity: x
    canonicalLaunchDir: internal/a
    canonicalLaunchModel: opus
    canonicalMachines: [one]
%s"""
BAD_VALUES = {
    "relative": ("usr/local/lib/x/server.json", "is a relative path"),
    "another folder": ("/etc/x/server.json", "is not under /usr/local/lib/"),
    "a folder with a longer name": ("/usr/local/libexec/server.json", "is not under /usr/local/lib/"),
    "climbs out": ("/usr/local/lib/../share/server.json", "has a .. part"),
    "a . part": ("/usr/local/lib/./server.json", "has an empty or . part"),
    "an empty part": ("/usr/local/lib//server.json", "has an empty or . part"),
    "a trailing slash": ("/usr/local/lib/x/", "has an empty or . part"),
    "a newline": ('"/usr/local/lib/x\\ny"', "has a character that does not print"),
    "null": ("null", "is not a string"),
    "a tilde": ("~", "is not a string"),
    "nothing": ('""', "is empty"),
    "a list": ("[/usr/local/lib/x/server.json]", "is not a string"),
    "a number": ("3", "is not a string"),
}


def decl(tmp_path, text):
    """(the fleet-decl module reading a record of TEXT, a function that runs it: (status, stdout, stderr))."""
    mod = _load("fd_mcp", BIN / "executable_fleet-decl")
    record = tmp_path / "mani.yaml"
    record.write_text(text)
    mod.RECORD = str(record)
    said = []
    mod.say_err = said.append

    def run(*args):
        del mod.OUT[:], said[:]
        try:
            mod.run(list(args))
            rc = 0
        except mod.Exit as e:
            rc = e.code
        return rc, "".join(mod.OUT), "".join(said)
    return mod, run


def test_a_good_value_reads_and_the_record_is_clean(tmp_path):
    _mod, run = decl(tmp_path, SEAT % (KEY % SERVER))
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[:2] == (0, SERVER + "\n")
    assert run("--check")[:2] == (0, "fleet-decl: record is clean.\n")


def test_a_seat_without_the_key_reads_as_not_declared(tmp_path):
    _mod, run = decl(tmp_path, SEAT % "")
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[:2] == (1, "")


@pytest.mark.parametrize("case", sorted(BAD_VALUES))
def test_a_bad_value_is_a_finding_and_is_refused_when_read(tmp_path, case):
    value, words = BAD_VALUES[case]
    _mod, run = decl(tmp_path, SEAT % (KEY % value))
    rc, out, _err = run("--check")
    assert rc == 1 and out.startswith("[canonicalMcpConfig-value] a: ") and words in out and out.count("\n") == 1, out
    rc, out, err = run("--canonical", "a-seat", "canonicalMcpConfig")
    assert (rc, out) == (2, "") and words in err, (rc, out, err)


@pytest.mark.parametrize("linked", [SERVER, FOLDER, "/usr/local"])
def test_a_link_in_the_path_as_written_is_refused(tmp_path, linked):
    base = tree(tmp_path / "root")
    mod, run = decl(tmp_path, SEAT % (KEY % SERVER))
    mod.LSTAT = lstat_in(base)
    assert run("--check")[0] == 0            # the control
    relink(base, linked)
    rc, out, _err = run("--check")
    assert rc == 1 and "goes through a link (%s)" % linked in out, out
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[0] == 2


def test_a_file_that_is_not_on_this_machine_passes_the_record(tmp_path):
    base = tree(tmp_path / "root")
    shutil.rmtree(under(base, "/usr/local"))
    mod, run = decl(tmp_path, SEAT % (KEY % SERVER))
    mod.LSTAT = lstat_in(base)
    assert run("--check")[0] == 0
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[0] == 0


def test_a_path_that_cannot_be_looked_at_is_refused(tmp_path):
    mod, run = decl(tmp_path, SEAT % (KEY % SERVER))

    def denied(at):
        raise PermissionError(13, "Permission denied")
    mod.LSTAT = denied
    rc, out, _err = run("--check")
    assert rc == 1 and "cannot be looked at" in out, out


def test_the_defaults_block_supplies_no_server(tmp_path):
    _mod, run = decl(tmp_path, "canonicalDefaults:\n  canonicalMcpConfig: %s\n%s" % (SERVER, SEAT % ""))
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[:2] == (1, "")
    rc, out, _err = run("--check")
    assert rc == 1 and "[canonicalDefaults-key] canonicalDefaults.canonicalMcpConfig " in out, out


# ---- the real tool, as a process -----------------------------------------------------------------------

WRAPPER = """#!%s
import importlib.machinery, importlib.util, os, sys, types

tool = os.environ["TEST_MCP_TOOL"]
loader = importlib.machinery.SourceFileLoader("fc_mcp_wrapped", tool)
fc = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc_mcp_wrapped", loader))
sys.argv[0] = tool
loader.exec_module(fc)
real, root = fc.mcp_file_problem, os.environ["TEST_MCP_ROOT"]
# "foreign": every path shows another owner. "sandbox": that, and the check runs inside a sandbox.
mode = os.environ.get("TEST_MCP_MODE", "")


def lstat(at):
    st = os.lstat(root + at)
    return types.SimpleNamespace(st_mode=st.st_mode, st_uid=65534) if mode else st




def read(at):
    with open(root + at, "rb") as fh:
        return fh.read()


fc.mcp_file_problem = lambda path, owner: real(path, None if owner is None else os.getuid(), lstat, read)
read_as_it_is = fc.mcp_read
fc.mcp_read = lambda path: read(path) if path.startswith("/usr/local/lib/") else read_as_it_is(path)
if mode == "sandbox":
    seat_mcp = fc.seat_mcp

    def in_a_sandbox(*args):
        was, fc.in_sandbox = fc.in_sandbox, lambda: True
        try:
            return seat_mcp(*args)
        finally:
            fc.in_sandbox = was

    fc.seat_mcp = in_a_sandbox
sys.exit(fc.main(sys.argv[1:]))
"""


@pytest.fixture
def base(fx, monkeypatch):
    """The stand-in `/` the wrapped tool looks in; every run of the case's fixtures goes through the wrapper."""
    root = tree(fx.T / "mcproot")
    wrapper = fx.T / "mcp-wrapper"
    wrapper.write_text(WRAPPER % sys.executable)
    wrapper.chmod(0o755)
    fx.env.update({"TEST_MCP_TOOL": str(REAL_TOOL), "TEST_MCP_ROOT": str(root)})
    monkeypatch.setattr(T, "TOOL", wrapper)
    return root


def give(record, seat, value=SERVER):
    """Add the key to SEAT in the record file."""
    text = record.read_text()
    line = "    canonical: %s\n" % seat
    assert line in text
    record.write_text(text.replace(line, line + KEY % value))


def up(leak, *args, env=None):
    (leak.dir / "args.log").write_text("")
    return leak.up(*args, env=env)


def one_start(leak):
    """one-canonical's launch line, its scratch root blanked."""
    lines = [l for l in leak.args_log().split("\n") if "-n one-canonical " in l]
    assert len(lines) == 1, leak.args_log()
    return re.sub(r'("CLAUDE_CODE_TMPDIR":)"[^"]*"', r'\1"ROOT"', lines[0])


def test_up_passes_the_file_and_nothing_else_changes(fx, leak, base):
    r = up(leak, "up", "one-canonical")
    assert r.rc == 0, r
    before = one_start(leak)
    assert "--mcp-config" not in before
    give(leak.rec, "one-canonical")
    r = up(leak, "up", "one-canonical")
    assert r.rc == 0, r
    after = one_start(leak)
    assert "--mcp-config %s --settings {" % SERVER in after, after
    assert after.replace("--mcp-config %s " % SERVER, "") == before


def test_no_other_seat_gets_the_server(fx, leak, base):
    give(leak.rec, "one-canonical")
    r = up(leak, "up")
    assert r.rc == 0, r
    lines = [l for l in leak.args_log().split("\n") if l]
    assert len(lines) == 3 and [("--mcp-config" in l) for l in lines].count(True) == 1, lines


@pytest.mark.parametrize("args", [("up", "one-canonical"), ("up", "--dry-run", "one-canonical")])
@pytest.mark.parametrize("fault", ["the file is missing", "a folder writable by group", "a folder is a link",
                                   "the file cannot be read", "not JSON", "no mcpServers"])
def test_up_refuses_a_file_it_cannot_use(fx, leak, base, args, fault):
    give(leak.rec, "one-canonical")
    breaks, words = FAULTS[fault]
    breaks(base)
    r = up(leak, *args)
    assert r.rc != 0 and leak.args_log() == "" and "would start" not in r.out, r
    assert "one-canonical" in r.out and SERVER in r.out and words in r.out, r


def test_the_unwrapped_tool_refuses_a_file_that_is_not_there(fx, leak):
    missing = "/usr/local/lib/example-server-that-is-not-installed/server.json"
    give(leak.rec, "one-canonical", missing)
    r = up(leak, "up", "one-canonical")
    # The real `/` is looked at here. In a sandbox root's folders show another owner, and that refuses first.
    # A Mac may have no /usr/local/lib.
    other = any(os.lstat(at).st_uid != 0 for at in ("/", "/usr", "/usr/local", "/usr/local/lib") if os.path.lexists(at))
    words = "not by root" if other else "is missing"
    assert r.rc != 0 and leak.args_log() == "" and missing in r.out and words in r.out, r


@pytest.mark.parametrize("value", ["server.json", "null", '""'])
def test_up_refuses_a_bad_value_of_the_key(fx, leak, base, value):
    give(leak.rec, "one-canonical", value)
    r = up(leak, "up", "one-canonical")
    assert r.rc != 0 and leak.args_log() == "" and "canonicalMcpConfig" in r.out, r


def test_a_refused_up_with_a_stub_leaves_the_handoff(fx, leak, base):
    give(leak.rec, "one-canonical")
    FAULTS["the file is missing"][0](base)
    before = {p.name: p.read_bytes() for p in leak.st.iterdir() if p.is_file()}
    r = up(leak, "up", "--stub", "nothing to hand over", "one-canonical")
    assert r.rc != 0 and SERVER in r.out, r
    assert {p.name: p.read_bytes() for p in leak.st.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_another_owner_refuses_a_start_and_a_dry_run_outside_a_sandbox(fx, leak, base, dry):
    give(leak.rec, "one-canonical")
    r = up(leak, "up", *dry, "one-canonical", env={"TEST_MCP_MODE": "foreign"})
    assert r.rc != 0 and leak.args_log() == "" and "owned by uid %d" % FOREIGN in r.out, r


def test_a_sandboxed_dry_run_says_it_cannot_check_the_owner(fx, leak, base):
    give(leak.rec, "one-canonical")
    r = up(leak, "up", "--dry-run", "one-canonical", env={"TEST_MCP_MODE": "sandbox"})
    assert r.rc == 0 and "can't check here who owns" in r.out and "would start" in r.out, r
    assert "owned by uid" not in r.out and leak.args_log() == "", r


def test_resume_at_refuses_the_seat_with_a_bad_file_and_starts_the_others(fx, leak, base):
    give(leak.rec, "one-canonical")
    FAULTS["the file is missing"][0](base)
    r = up(leak, "resume-at", "--at", T.at_wall_clock(fx.now - 3600))
    lines = [l for l in leak.args_log().split("\n") if l]
    assert r.rc != 0 and len(lines) == 2 and not any("-n one-canonical " in l for l in lines), (r, lines)
    assert SERVER in r.out, r


def test_resume_at_passes_the_file(fx, leak, base):
    give(leak.rec, "one-canonical")
    r = up(leak, "resume-at", "--at", T.at_wall_clock(fx.now - 3600))
    assert r.rc == 0 and "--mcp-config %s --settings " % SERVER in one_start(leak), r


def add_new_seat(leak):
    (leak.dir / "four").mkdir()
    leak.rec.write_text(leak.rec.read_text() + T.seat_yaml("four", "four", "four-canonical", "four", "fable",
                                                           "    leakPolicy: private\n" + KEY % SERVER))


def test_init_up_writes_nothing_for_a_file_it_cannot_use(fx, leak, base):
    add_new_seat(leak)
    FAULTS["the file is missing"][0](base)
    r = up(leak, "init", "--up", "four-canonical")
    assert r.rc != 0 and leak.args_log() == "" and SERVER in r.out and "No handoff was written" in r.out, r
    assert not list(leak.st.glob("four-canonical*"))


def test_init_up_passes_the_file(fx, leak, base):
    add_new_seat(leak)
    r = up(leak, "init", "--up", "four-canonical")
    assert r.rc == 0 and "--mcp-config %s --settings " % SERVER in leak.args_log(), r


def test_a_sandboxed_dry_run_of_init_up_says_the_same(fx, leak, base):
    add_new_seat(leak)
    r = up(leak, "init", "--up", "--dry-run", "four-canonical", env={"TEST_MCP_MODE": "sandbox"})
    assert r.rc == 0 and "can't check here who owns" in r.out and "would start" in r.out, r


@pytest.mark.parametrize("fault,words", [("the file is missing", "it is missing"),
                                         ("a bad value", "canonicalMcpConfig")])
def test_refresh_refuses_before_it_stops_the_seat(fx, gate, base, fault, words):
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", "server.json" if fault == "a bad value" else SERVER)
    if fault != "a bad value":
        FAULTS[fault][0](base)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why")
    assert r.rc != 0 and "Refusing to stop" in r.out and words in r.out, r
    assert "stopping" not in r.out and fx.launches() == "", r


@pytest.mark.parametrize("env,noted", [({}, False), ({"TEST_MCP_MODE": "sandbox"}, True)])
def test_a_refresh_dry_run_with_the_file(fx, gate, base, env, noted):
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical")
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run", env=env)
    assert r.rc == 0 and "would start" in r.out and ("can't check here who owns" in r.out) is noted, r


def forks(rs):
    return [c for c in rs.calls() if c.startswith("fork:")]


def test_a_fork_passes_the_file_right_before_the_settings(fx, rs, base):
    give(rs.leak.rec, "one-canonical")
    rs.arm(rs.after_fork())
    r = rs.run("--fork")
    assert r.rc == 0 and len(forks(rs)) == 1, (r, rs.calls())
    assert "--mcp-config %s --settings {" % SERVER in forks(rs)[0], forks(rs)


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
@pytest.mark.parametrize("fault", ["the file is missing", "not JSON"])
def test_a_fork_with_a_bad_file_starts_and_closes_nothing(fx, rs, base, dry, fault):
    give(rs.leak.rec, "one-canonical")
    FAULTS[fault][0](base)
    rs.arm(rs.after_fork())
    r = rs.run("--fork", *dry)
    assert r.rc != 0 and rs.calls() == [] and SERVER in r.out, (r, rs.calls())


def test_a_sandboxed_fork_dry_run_says_it_cannot_check_the_owner(fx, rs, base):
    give(rs.leak.rec, "one-canonical")
    r = rs.run("--fork", "--dry-run", env={"TEST_MCP_MODE": "sandbox"})
    assert r.rc == 0 and "can't check here who owns" in r.out and "would resume" in r.out, r


# ---- never woken in place ------------------------------------------------------------------------------

@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_listed_seat_with_a_server_is_not_woken_and_refresh_is_named(fx, rs, dry):
    give(rs.leak.rec, "one-canonical")
    r = rs.run(*dry)
    assert r.rc == 1 and rs.calls() == [] and "would wake" not in r.out, (r, rs.calls())
    assert "never woken in place" in r.out and "Start it with: fleet-canonicals refresh one-canonical." in r.out, r
    assert "resume one-canonical --fork" in r.out, r


def test_an_unlisted_seat_with_a_server_is_told_up(fx, rs):
    give(rs.leak.rec, "one-canonical")
    rs.listing([], [rs.row("a1a1a1a1", None, 2000)])
    r = rs.run()
    assert r.rc == 1 and rs.calls() == [], (r, rs.calls())
    assert "Start it with: fleet-canonicals up one-canonical." in r.out, r


def test_the_request_runners_resume_names_the_request(fx, rs):
    give(rs.leak.rec, "one-canonical")
    r = rs.run(env={"FLEET_VERB_FROM_RUNNER": "1"})
    assert r.rc == 1 and rs.calls() == [], (r, rs.calls())
    assert "fleet-canonicals request refresh one-canonical --reason" in r.out, r


def test_a_bad_value_holds_the_wake(fx, rs):
    give(rs.leak.rec, "one-canonical", "server.json")
    r = rs.run()
    assert r.rc == 1 and rs.calls() == [] and "canonicalMcpConfig" in r.out, (r, rs.calls())


def test_a_seat_without_a_server_is_still_woken(fx, rs):
    give(rs.leak.rec, "two-canonical")       # another seat's key holds nothing here
    rs.arm(rs.after_wake())
    r = rs.run()
    assert r.rc == 0 and len(rs.calls()) == 1 and rs.calls()[0].startswith("wake: --bg --resume "), (r, rs.calls())


@pytest.mark.parametrize("answer,want", [((1, ""), "fleet-canonicals resume one-canonical"),
                                         ((0, SERVER + "\n"), "fleet-canonicals resume one-canonical --fork")])
def test_a_stopped_seats_advice_never_names_a_wake_it_would_refuse(fc, monkeypatch, answer, want):
    monkeypatch.setattr(fc, "DECL", _decl(answer))
    monkeypatch.setattr(fc, "in_sandbox", lambda: False)
    monkeypatch.setattr(fc, "advice_rows", lambda: [])
    monkeypatch.setattr(fc, "live_holder_ids", lambda name: "1 a1")
    monkeypatch.setattr(fc, "newest_id", lambda rows, name, exclude=None: "a1")
    monkeypatch.setattr(fc, "transcript_uuid_for", lambda prefix: "u")
    monkeypatch.setattr(fc, "capture_both", lambda *a: ("", 1))          # the refresh gate refuses
    assert fc.stopped_next("one-canonical", []) == "resume it: " + want


def test_a_refresh_with_no_handoff_names_the_fork(fx, gate, base):
    give(fx.T / "rec.yaml", "zeta-canonical")
    r = gate.zfc("refresh", "zeta-canonical", "--dry-run")
    assert r.rc != 0 and "fleet-canonicals resume zeta-canonical --fork" in r.out, r


# ---- the second form: claude/seats/<name>.json under the seat-settings root -----------------------------
# The private layer's own file. It is the user's, so these cases need no stand-in for `/` or for root:
# FLEET_SEAT_SETTINGS_ROOT names a folder of the case's own.

SEAT_REL = "claude/seats/example-mcp.json"


def seat_tree(root):
    """ROOT as the seat-settings root, holding SEAT_REL."""
    (root / "claude/seats").mkdir(parents=True)
    (root / SEAT_REL).write_text('{"mcpServers": {}}\n')
    return root


def linked(root, logical):
    """Put a link where ROOT/LOGICAL is, pointing at what was there."""
    p = root / logical
    moved = p.with_name(p.name + "-real")
    p.rename(moved)
    p.symlink_to(moved.name)


def seat_holding(data):
    return lambda root: (root / SEAT_REL).write_bytes(data)


def seat_folder_instead(root):
    (root / SEAT_REL).unlink()
    (root / SEAT_REL).mkdir()


def seat_dangling(root):
    (root / SEAT_REL).unlink()
    (root / SEAT_REL).symlink_to("nowhere.json")


SEAT_FAULTS = {
    "the file is missing": (lambda r: (r / SEAT_REL).unlink(), "is missing or unreadable"),
    "a folder is missing": (lambda r: shutil.rmtree(r / "claude"), "is missing or unreadable"),
    "not a regular file": (seat_folder_instead, "is missing or unreadable"),
    "the file cannot be read": (lambda r: (r / SEAT_REL).chmod(0o000), "is missing or unreadable"),
    "the file is a link": (lambda r: linked(r, SEAT_REL), ": it is a symbolic link"),
    "a dangling link": (seat_dangling, ": it is a symbolic link"),
    "seats is a link": (lambda r: linked(r, "claude/seats"), "claude/seats above it is a symbolic link"),
    "claude is a link": (lambda r: linked(r, "claude"), "/claude above it is a symbolic link"),
    "not JSON": (seat_holding(b'{"mcpServers": {}'), "it is not valid JSON (line 1, column "),
    "two documents": (seat_holding(b'{"mcpServers": {}} {}'), "it is not valid JSON (line 1, column "),
    "not UTF-8": (seat_holding(b'{"mcpServers": {"\xff": {}}}'), "it is not valid JSON (it is not UTF-8 text)"),
    "no mcpServers": (seat_holding(b'{"servers": {}}'), "it has no `mcpServers` that is an object"),
    "mcpServers a list": (seat_holding(b'{"mcpServers": []}'), "it has no `mcpServers` that is an object"),
    "not an object": (seat_holding(b'["mcpServers"]'), "it has no `mcpServers` that is an object"),
    "half a surrogate pair": (seat_holding(b'{"mcpServers": {"\\ud800": {}}}'), "half a surrogate pair"),
}


@pytest.fixture
def droot(tmp_path, monkeypatch):
    root = seat_tree(tmp_path / "dotlocal")
    monkeypatch.setenv("FLEET_SEAT_SETTINGS_ROOT", str(root))
    return root


@pytest.mark.parametrize("sandbox,dry", [(False, 0), (False, 1), (True, 1)])
def test_a_seat_file_is_accepted_and_passed_by_its_whole_path(fc, monkeypatch, droot, sandbox, dry):
    monkeypatch.setattr(fc, "DECL", _decl((0, SEAT_REL + "\n")))
    monkeypatch.setattr(fc, "in_sandbox", lambda: sandbox)
    assert fc.seat_mcp("one-canonical", dry) == ("%s/%s" % (droot, SEAT_REL), "", None)


def test_a_seat_files_owner_and_mode_are_not_looked_at(fc, droot):
    (droot / SEAT_REL).chmod(0o666)
    assert fc.mcp_seat_file(SEAT_REL) == ("%s/%s" % (droot, SEAT_REL), "")


def test_the_seat_settings_root_is_dotlocal_unless_named(fc, monkeypatch, tmp_path):
    seat_tree(tmp_path / ".dotlocal")
    monkeypatch.delenv("FLEET_SEAT_SETTINGS_ROOT", raising=False)
    monkeypatch.setattr(fc, "HOME", str(tmp_path))
    assert fc.mcp_seat_file(SEAT_REL) == ("%s/.dotlocal/%s" % (tmp_path, SEAT_REL), "")


def test_the_root_itself_may_be_a_link(fc, monkeypatch, tmp_path, droot):
    link = tmp_path / "link-to-root"
    link.symlink_to(droot)
    monkeypatch.setenv("FLEET_SEAT_SETTINGS_ROOT", str(link))
    assert fc.mcp_seat_file(SEAT_REL) == ("%s/%s" % (link, SEAT_REL), "")


@pytest.mark.parametrize("fault", sorted(SEAT_FAULTS))
def test_each_fault_of_a_seat_file_is_refused_and_named(fc, droot, fault):
    breaks, words = SEAT_FAULTS[fault]
    breaks(droot)
    path, why = fc.mcp_seat_file(SEAT_REL)
    assert path is None and "%s/%s" % (droot, SEAT_REL) in why and words in why, (path, why)


def test_a_seat_folder_that_cannot_be_searched_is_refused(fc, droot):
    (droot / "claude/seats").chmod(0o000)
    try:
        path, why = fc.mcp_seat_file(SEAT_REL)
    finally:
        (droot / "claude/seats").chmod(0o755)
    assert path is None and "cannot be looked at" in why, (path, why)


def test_a_seat_file_whose_read_fails_is_refused(fc, monkeypatch, droot):
    def fails(path):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(fc, "mcp_read", fails)
    path, why = fc.mcp_seat_file(SEAT_REL)
    assert path is None and "it cannot be read (Input/output error)" in why, (path, why)


@pytest.mark.parametrize("data", [b'{"token": "planted-token"', b'{"token": "planted-token"}',
                                  b'{"planted-token": \xff}', b'{"mcpServers": {"planted-token\\ud800": {}}}'])
def test_a_refusal_of_a_seat_file_prints_none_of_its_content(fc, droot, data):
    seat_holding(data)(droot)
    why = fc.mcp_seat_file(SEAT_REL)[1]
    assert why and "planted" not in why and "0xff" not in why, why


SHAPE = "must be claude/seats/<name>.json"
INSIDE = "no leading / or ~ or .."


@pytest.mark.parametrize("rel,words", [
    ("claude/seats/../seats/example-mcp.json", INSIDE), ("../dotlocal/claude/seats/example-mcp.json", INSIDE),
    ("~/.dotlocal/claude/seats/example-mcp.json", INSIDE), ("example-mcp.json", SHAPE),
    ("claude/example-mcp.json", SHAPE), ("claude/seats/sub/example-mcp.json", SHAPE),
    ("claude/seats/sub.json/example-mcp.json", SHAPE), ("claude/seats", SHAPE),
    ("other/seats/example-mcp.json", SHAPE), ("claude/seats/.json", SHAPE), ("claude/seats/example-mcp.yaml", SHAPE),
    ("claude/seats/example\tmcp.json", SHAPE)])
def test_every_other_place_under_the_root_is_refused(fc, droot, rel, words):
    target = droot / rel.replace("~/.dotlocal/", "")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text('{"mcpServers": {}}\n')       # a good file, so only the place refuses it
    path, why = fc.mcp_seat_file(rel)
    assert path is None and words in why, (path, why)


def test_a_root_that_is_not_absolute_is_refused(fc, monkeypatch, tmp_path, droot):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FLEET_SEAT_SETTINGS_ROOT", "dotlocal")
    path, why = fc.mcp_seat_file(SEAT_REL)
    assert path is None and "is not an absolute path" in why, (path, why)


def test_the_launch_settings_key_still_follows_a_link(fc, monkeypatch, droot):
    """What the MCP key adds to the checks it shares with canonicalLaunchSettings."""
    linked(droot, SEAT_REL)
    monkeypatch.setattr(fc, "DECL", _decl((0, SEAT_REL + "\n")))
    assert fc.seat_file_settings("one-canonical") == ({"mcpServers": {}}, None)


def test_a_seat_with_a_seat_file_is_never_woken(fc, monkeypatch):
    monkeypatch.setattr(fc, "DECL", _decl((0, SEAT_REL + "\n")))
    why = fc.never_woken("one-canonical")
    assert SEAT_REL in why and "never woken in place" in why, why


def _launchable(fc, monkeypatch, tmp_path, during_update):
    """launch_canonical with everything around the server file stood in; returns the launches it made."""
    launched = []
    for name, stand_in in (
            ("launch_refusal", lambda: None), ("read_launch_env", lambda: ([], None)),
            ("runner_override_parts", lambda: {}), ("runner_message_parts", lambda: ("", "")),
            ("resolve_handoff", lambda name: ("/handoff.md", None)),
            ("prepare_context", lambda name: (types.SimpleNamespace(write=lambda: None, note="", args=[]), None)),
            ("start_blocks", lambda name: ("", [])), ("new_tmproot", lambda name: str(tmp_path / "scratch")),
            ("compose_settings", lambda name, root: ("{}", None)),
            ("apply_override_settings", lambda settings, ov: settings),
            ("make_request_folder", lambda name: None), ("record_tmproot", lambda name, root: True),
            ("update_checkout", lambda *a: during_update()),
            ("run_launch", lambda *a: launched.append(a) or 0)):
        monkeypatch.setattr(fc, name, stand_in)
    monkeypatch.setattr(fc, "CHECKOUT_SECS", {})
    return launched


@pytest.mark.parametrize("change,words", [(lambda r: linked(r, SEAT_REL), "symbolic link"),
                                          (lambda r: (r / SEAT_REL).unlink(), "is missing")])
def test_the_file_is_looked_at_again_right_before_the_start(fc, monkeypatch, capsys, tmp_path, droot, change, words):
    launched = _launchable(fc, monkeypatch, tmp_path, lambda: change(droot))
    monkeypatch.setattr(fc, "DECL", _decl((0, SEAT_REL + "\n")))
    assert fc.launch_canonical("one-canonical") == 1 and launched == []
    assert words in capsys.readouterr().err


def test_a_record_that_changes_during_the_update_stops_the_start(fc, monkeypatch, capsys, tmp_path, droot):
    value = [SEAT_REL]
    (droot / "claude/seats/other.json").write_text('{"mcpServers": {}}\n')
    launched = _launchable(fc, monkeypatch, tmp_path, lambda: value.__setitem__(0, "claude/seats/other.json"))
    monkeypatch.setattr(fc, "DECL", lambda *a, **kw: (0, value[0] + "\n"))
    assert fc.launch_canonical("one-canonical") == 1 and launched == []
    assert "changed while this launch was made" in capsys.readouterr().err


def test_an_unchanged_seat_file_is_started_with(fc, monkeypatch, tmp_path, droot):
    launched = _launchable(fc, monkeypatch, tmp_path, lambda: None)
    monkeypatch.setattr(fc, "DECL", _decl((0, SEAT_REL + "\n")))
    assert fc.launch_canonical("one-canonical") == 0 and launched[0][-1] == "%s/%s" % (droot, SEAT_REL)


# ---- the second form in the record ----------------------------------------------------------------------

BAD_SEAT_VALUES = {
    "climbs out": ("claude/seats/../x.json", "has a .. part"),
    "another folder": ("claude/other/x.json", "is a relative path"),
    "a tilde": ('"~/.dotlocal/claude/seats/x.json"', "is a relative path"),
    "deeper": ("claude/seats/sub/x.json", "is not claude/seats/<name>.json"),
    "no name": ("claude/seats/.json", "is not claude/seats/<name>.json"),
    "another ending": ("claude/seats/x.yaml", "does not end in .json"),
    "a glob": ('"claude/seats/x*.json"', "has a glob character"),
    "a . part": ("claude/seats/./x.json", "has an empty, . or .. component"),
    "an empty part": ("claude/seats//x.json", "has an empty, . or .. component"),
    "an absolute path to it": ("/home/x/.dotlocal/claude/seats/x.json", "is not under /usr/local/lib/"),
}


def test_a_good_seat_value_reads_and_the_record_is_clean(tmp_path, droot):
    _mod, run = decl(tmp_path, SEAT % (KEY % SEAT_REL))
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[:2] == (0, SEAT_REL + "\n")
    assert run("--check")[:2] == (0, "fleet-decl: record is clean.\n")
    (droot / SEAT_REL).unlink()                 # not on this machine: the launch refuses it, the record does not
    assert run("--check")[0] == 0


@pytest.mark.parametrize("case", sorted(BAD_SEAT_VALUES))
def test_a_bad_seat_value_is_a_finding_and_is_refused_when_read(tmp_path, droot, case):
    value, words = BAD_SEAT_VALUES[case]
    _mod, run = decl(tmp_path, SEAT % (KEY % value))
    rc, out, _err = run("--check")
    assert rc == 1 and out.startswith("[canonicalMcpConfig-value] a: ") and words in out and out.count("\n") == 1, out
    rc, out, err = run("--canonical", "a-seat", "canonicalMcpConfig")
    assert (rc, out) == (2, "") and words in err, (rc, out, err)


@pytest.mark.parametrize("at", [SEAT_REL, "claude/seats", "claude"])
def test_a_link_below_the_seat_settings_root_is_refused_in_the_record(tmp_path, droot, at):
    linked(droot, at)
    _mod, run = decl(tmp_path, SEAT % (KEY % SEAT_REL))
    rc, out, _err = run("--check")
    assert rc == 1 and "goes through a link (%s/%s)" % (droot, at) in out, out
    assert run("--canonical", "a-seat", "canonicalMcpConfig")[0] == 2


def test_the_record_looks_under_dotlocal_unless_told(tmp_path, monkeypatch):
    linked(seat_tree(tmp_path / ".dotlocal"), "claude")
    monkeypatch.delenv("FLEET_SEAT_SETTINGS_ROOT", raising=False)
    mod, run = decl(tmp_path, SEAT % (KEY % SEAT_REL))
    mod.HOME = str(tmp_path)
    rc, out, _err = run("--check")
    assert rc == 1 and "goes through a link (%s/.dotlocal/claude)" % tmp_path in out, out


# ---- the second form, through the real tool ---------------------------------------------------------------

@pytest.fixture
def seatroot(fx):
    root = seat_tree(fx.T / "dotlocal")
    fx.env["FLEET_SEAT_SETTINGS_ROOT"] = str(root)
    return root


def test_up_passes_a_seat_file_and_nothing_else_changes(fx, leak, seatroot):
    r = up(leak, "up", "one-canonical")
    assert r.rc == 0, r
    before = one_start(leak)
    give(leak.rec, "one-canonical", SEAT_REL)
    r = up(leak, "up", "one-canonical")
    assert r.rc == 0, r
    after = one_start(leak)
    flag = "--mcp-config %s/%s " % (seatroot, SEAT_REL)
    assert flag + "--settings {" in after and after.replace(flag, "") == before, after


@pytest.mark.parametrize("args", [("up", "one-canonical"), ("up", "--dry-run", "one-canonical")])
@pytest.mark.parametrize("fault", ["the file is missing", "the file is a link", "claude is a link",
                                   "no mcpServers"])
def test_up_refuses_a_seat_file_it_cannot_use(fx, leak, seatroot, args, fault):
    give(leak.rec, "one-canonical", SEAT_REL)
    breaks, words = SEAT_FAULTS[fault]
    breaks(seatroot)
    if "link" in words:
        words = "goes through a link"           # the record's read refuses these first
    r = up(leak, *args)
    assert r.rc != 0 and leak.args_log() == "" and "would start" not in r.out, r
    assert "one-canonical" in r.out and SEAT_REL in r.out and words in r.out, r


def test_up_refuses_an_absolute_path_outside_usr_local_lib(fx, leak, seatroot):
    give(leak.rec, "one-canonical", "%s/%s" % (seatroot, SEAT_REL))
    r = up(leak, "up", "one-canonical")
    assert r.rc != 0 and leak.args_log() == "" and "is not under /usr/local/lib/" in r.out, r


def test_refresh_refuses_a_linked_seat_file_before_it_stops_the_seat(fx, gate, seatroot):
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", SEAT_REL)
    linked(seatroot, SEAT_REL)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why")
    assert r.rc != 0 and "Refusing to stop" in r.out and "goes through a link" in r.out, r
    assert "stopping" not in r.out and fx.launches() == "", r


def test_a_fork_passes_a_seat_file(fx, rs, seatroot):
    give(rs.leak.rec, "one-canonical", SEAT_REL)
    rs.arm(rs.after_fork())
    r = rs.run("--fork")
    assert r.rc == 0 and len(forks(rs)) == 1, (r, rs.calls())
    assert "--mcp-config %s/%s --settings {" % (seatroot, SEAT_REL) in forks(rs)[0], forks(rs)


LINKS_DURING_UPDATE = """#!%s
import importlib.machinery, importlib.util, os, sys

tool = os.environ["TEST_MCP_TOOL"]
loader = importlib.machinery.SourceFileLoader("fc_mcp_moved", tool)
fc = importlib.util.module_from_spec(importlib.util.spec_from_loader("fc_mcp_moved", loader))
sys.argv[0] = tool
loader.exec_module(fc)


def update_checkout(*args):
    path = os.environ["TEST_MCP_SEAT_FILE"]
    os.rename(path, path + "-real")
    os.symlink(path + "-real", path)


fc.update_checkout = update_checkout
sys.exit(fc.main(sys.argv[1:]))
"""


def test_a_fork_looks_at_the_file_again_right_before_the_start(fx, rs, seatroot, monkeypatch):
    wrapper = fx.T / "mcp-moved-wrapper"
    wrapper.write_text(LINKS_DURING_UPDATE % sys.executable)
    wrapper.chmod(0o755)
    fx.env.update({"TEST_MCP_TOOL": str(REAL_TOOL), "TEST_MCP_SEAT_FILE": str(seatroot / SEAT_REL)})
    monkeypatch.setattr(T, "TOOL", wrapper)
    give(rs.leak.rec, "one-canonical", SEAT_REL)
    rs.arm(rs.after_fork())
    r = rs.run("--fork")
    assert r.rc != 0 and forks(rs) == [] and "goes through a link" in r.out, (r, rs.calls())


def test_a_seat_with_a_seat_file_is_refused_a_wake(fx, rs, seatroot):
    give(rs.leak.rec, "one-canonical", SEAT_REL)
    r = rs.run()
    assert r.rc == 1 and rs.calls() == [] and "never woken in place" in r.out, (r, rs.calls())


# ---- a server with no program behind it ------------------------------------------------------------------
# `refresh` refuses before it stops a running session; every start says it in one line and goes on.

def program(folder, fault=None):
    """A `command` under FOLDER: a program that can run, or one with FAULT."""
    p = folder / "example-program"
    if fault == "a folder":
        p.mkdir()
    elif fault != "a missing file":
        p.write_text("#!/bin/sh\n")
        p.chmod(0o644 if fault == "no execute bit" else 0o755)
    return str(p)


NO_PROGRAM = ["a folder", "no execute bit", "a missing file"]


@pytest.fixture
def running(fx, gate):
    """(the listing, the process) of a zeta session that runs: a real `sleep`, listed as started after it."""
    with fx.sleeper() as (proc,):
        row = {"pid": proc.pid, "id": "ddd4", "name": "zeta-canonical", "sessionId": "sz",
               "startedAt": (int(time.time()) + 5) * 1000}
        yield fx.agents("running.json", [row]), proc


def server_doc(command, **more):
    """A server file of one server, `example`, with things no message may print."""
    server = {"command": command, "args": ["planted-argument"], "env": {"TOKEN": "planted-value"}}
    return json.dumps({"mcpServers": {"example": server, **more}, "note": "planted-note"}).encode()


def no_program_lines(r, command, name="example"):
    return [l for l in r.out.split("\n") if name in l and command in l and "names no file that can run" in l]


@pytest.fixture(params=["root's file", "the private layer's file"])
def form(request, fx):
    """(the record's value, a function that writes the server file, the base fixture's stand-in `/`)."""
    if request.param == "root's file":
        root = request.getfixturevalue("base")
        return SERVER, lambda data: under(root, SERVER).write_bytes(data)
    root = request.getfixturevalue("seatroot")
    request.getfixturevalue("base")         # the wrapper, so both forms run the same tool
    return SEAT_REL, lambda data: (root / SEAT_REL).write_bytes(data)


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
@pytest.mark.parametrize("fault", NO_PROGRAM)
def test_refresh_refuses_a_server_with_no_program_before_it_stops_the_seat(fx, gate, running, form, fault, dry):
    listing, proc = running
    value, write = form
    command = program(fx.T, fault)
    write(server_doc(command))
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", *dry, listing=listing)
    assert r.rc != 0 and "Refusing to stop" in r.out and len(no_program_lines(r, command)) == 1, r
    assert proc.poll() is None, "the running session was stopped"
    assert "stopping" not in r.out and "would start" not in r.out and fx.launches() == "", r
    assert "planted" not in r.out, r


def test_refresh_names_every_server_with_no_program(fx, gate, running, form):
    value, write = form
    command = program(fx.T, "a missing file")
    write(server_doc(command, second={"command": command + "-2"}))
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run", listing=running[0])
    assert r.rc != 0 and no_program_lines(r, command) and no_program_lines(r, command + "-2", "second"), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_refusal_names_the_servers_that_were_not_checked(fx, gate, running, form, dry):
    """The same `note` line a start prints for each, so the reader of a refusal sees every server in doubt."""
    missing, unknown = program(fx.T, "a missing file"), "/no/such/${EXAMPLE_HOME}/program"
    r = refresh_zeta(fx, gate, form, None, *dry, listing=running[0],
                     servers={"example": {"command": missing}, "other": {"command": unknown}})
    refused_running(r, running[1])
    assert len(no_program_lines(r, missing)) == 1, r
    notes = [l.split() for l in r.out.split("\n") if unknown in l]
    assert len(notes) == 1 and notes[0][:2] == ["note", "zeta-canonical"] and "checked" in notes[0], r


def script(folder, first_line, mode=0o755):
    """A `command` under FOLDER that can run, whose first line is FIRST_LINE."""
    p = folder / "example-program"
    p.write_bytes(first_line.encode() + b"\n")
    p.chmod(mode)
    return str(p)


def interpreter(folder, fault=None):
    at = folder / "interpreters"
    at.mkdir(exist_ok=True)
    return program(at, fault)


def refresh_zeta(fx, gate, form, command, *args, listing=None, env=None, servers=None):
    """A forced `refresh` of zeta whose server file holds one server of COMMAND, or SERVERS."""
    value, write = form
    write(json.dumps({"mcpServers": servers}).encode() if servers else server_doc(command))
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    return gate.zfc("refresh", "zeta-canonical", "--force", "why", *args, listing=listing, env=env)


def refused_running(r, proc):
    assert r.rc != 0 and "Refusing to stop" in r.out, r
    assert proc.poll() is None, "the running session was stopped"
    assert "stopping" not in r.out and "would start" not in r.out, r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
@pytest.mark.parametrize("fault", NO_PROGRAM)
def test_refresh_refuses_a_script_whose_interpreter_cannot_run(fx, gate, running, form, fault, dry):
    gone = interpreter(fx.T, fault)
    command = script(fx.T, "#!%s" % gone)
    r = refresh_zeta(fx, gate, form, command, *dry, listing=running[0])
    refused_running(r, running[1])
    lines = no_program_lines(r, command)
    assert len(lines) == 1 and "#!%s" % gone in lines[0] and "planted" not in r.out and fx.launches() == "", r


@pytest.mark.parametrize("first_line", ["#! %s", "#!\t%s -u"])
def test_the_interpreter_is_the_first_word_after_the_mark(fx, gate, running, form, first_line):
    command = script(fx.T, first_line % interpreter(fx.T, "a missing file"))
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1 and "\r" not in r.out, r


def test_a_carriage_return_is_part_of_the_interpreters_path(fx, gate, running, form):
    """The interpreter before it can run. The system looks for the path with the return, and finds none."""
    good = interpreter(fx.T)
    command = script(fx.T, "#!%s\r" % good)
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    refused_running(r, running[1])
    lines = no_program_lines(r, command)
    assert len(lines) == 1 and good + "\\r" in lines[0] and "\r" not in r.out, r


@pytest.mark.parametrize("which", ["the command", "the interpreter"])
def test_a_path_below_a_plain_file_names_no_program(fx, gate, running, form, which):
    """The look fails with "not a directory", which is proof, as "no such file" is."""
    below = program(fx.T) + "/program"
    folder = fx.T / "scripts"
    folder.mkdir()
    command = script(folder, "#!%s" % below) if which == "the interpreter" else below
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1 and "not checked" not in r.out, r


@pytest.mark.parametrize("fault", ["a link that points at itself", "a name too long"])
@pytest.mark.parametrize("which", ["the command", "the interpreter"])
def test_a_path_that_can_never_be_followed_names_no_program(fx, gate, running, form, which, fault):
    """The look fails, and no repair of rights could make it succeed."""
    if fault == "a name too long":
        never = str(fx.T / ("n" * 300))
    else:
        never = str(fx.T / "example-loop")
        os.symlink("example-loop", never)
    folder = fx.T / "scripts"
    folder.mkdir()
    command = script(folder, "#!%s" % never) if which == "the interpreter" else never
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1 and "not checked" not in r.out, r


@pytest.mark.parametrize("first_line", ["#!{good}", "#!{good} -u /no/such", "#!/usr/bin/env example-not-installed",
                                        "#!example-not-installed", "#!", "# {gone}", ""])
def test_a_script_whose_interpreter_can_run_or_is_no_full_path_passes(fx, gate, running, form, first_line):
    command = script(fx.T, first_line.format(good=interpreter(fx.T), gone="/no/such/python"))
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    assert r.rc == 0 and "would start" in r.out and "can run" not in r.out and "not checked" not in r.out, r


def commands_shown(r):
    """The arguments of each `fleet-canonicals` command a refusal puts on a line of its own."""
    lines = [l.strip() for l in r.out.split("\n")]
    return [shlex.split(l)[1:] for l in lines if l.startswith("fleet-canonicals ")]


def test_the_refusal_names_both_ways_on(fx, gate, running, form):
    r = refresh_zeta(fx, gate, form, program(fx.T, "a missing file"), "--dry-run", listing=running[0])
    refused_running(r, running[1])
    said = " ".join(r.out.split())
    wait = "Wait until `fleet-canonicals status` no longer shows the seat running"
    assert "Repair the install" in said and wait in said and "`MISSING` or `off (on demand)`" in said, r
    assert [c[:2] for c in commands_shown(r)] == [["down", "zeta-canonical"], ["up", "zeta-canonical"]], r


@pytest.mark.parametrize("flags", [("--force", "why it's $HOME `here`"), ("--stub", "nothing to inherit; really"),
                                   ("--stub",), ()], ids=["force", "stub with a reason", "bare stub", "no flag"])
def test_the_commands_shown_stop_the_seat_and_start_it_once_the_snapshot_is_new(fx, gate, running, form, flags):
    """`up` right after `down` reads the old snapshot, which still says "live": hence the wait."""
    listing, proc = running
    value, write = form
    write(server_doc(program(fx.T, "a missing file")))
    gate.set_ptr(gate.now + 10)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    # The seat's transcript under its launch folder, which the gate reads once the row is gone.
    past = fx.ftd / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(fx.T / "zeta"))
    past.mkdir()
    (past / "sz.jsonl").write_text('{"type":"user","timestamp":"%s","agentName":"zeta-canonical"}\n'
                                   % T.iso(gate.start))
    r = gate.zfc("refresh", "zeta-canonical", *flags, listing=listing)
    refused_running(r, proc)
    shown = commands_shown(r)
    assert shown == [["down", "zeta-canonical", *flags], ["up", "zeta-canonical", *flags]], r
    down, up_ = shown

    def snapshot(seats):
        (fx.T / "sessions.json").write_text(json.dumps({"version": 1, "takenAt": int(time.time()),
                                                        "seats": seats}) + "\n")

    def status():
        out = gate.zfc("status", listing=gate.empty).out
        return [l for l in out.split("\n") if l.startswith("zeta-canonical ")][0]

    snapshot({"zeta-canonical": {"state": "live", "why": "running"}})
    r = gate.zfc(*down, listing=listing)
    proc.wait(timeout=30)
    assert r.rc == 0 and "rm ddd4" in fx.launches(), r
    r = gate.zfc(*up_, listing=gate.empty)
    assert r.rc != 0 and "snapshot shows it running" in r.out and "-n zeta-canonical" not in fx.launches(), r
    assert "LIVE-UNLISTED" in status()
    snapshot({})
    assert "MISSING" in status()
    r = gate.zfc(*up_, listing=gate.empty)
    assert r.rc == 0 and "-n zeta-canonical" in fx.launches(), r


@pytest.mark.parametrize("error", [PermissionError(13, "Permission denied"), PermissionError(1, "not permitted")])
@pytest.mark.parametrize("which", ["the command", "the interpreter"])
def test_a_look_that_is_not_allowed_is_no_proof(fc, monkeypatch, tmp_path, which, error):
    """The same for any user: the look itself is made to fail."""
    hidden = interpreter(tmp_path) if which == "the interpreter" else str(tmp_path / "hidden-program")
    command = script(tmp_path, "#!%s" % hidden) if which == "the interpreter" else hidden
    real = os.stat

    def stat(at, *args, **kw):
        if str(at) == hidden:
            raise error
        return real(at, *args, **kw)
    monkeypatch.setattr(fc, "mcp_read", lambda path: server_doc(command))
    monkeypatch.setattr(os, "stat", stat)
    said = fc.mcp_programs("any")
    assert len(said) == 1 and said[0][0] is False, said
    assert "example" in said[0][1] and command in said[0][1] and "so it is not checked" in said[0][1], said
    assert "planted" not in said[0][1], said


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_program_in_a_folder_that_may_not_be_searched_stops_no_refresh(fx, gate, running, form, dry):
    locked = fx.T / "locked"
    locked.mkdir()
    command = program(locked)
    locked.chmod(0)
    try:
        try:
            os.stat(command)
        except PermissionError:
            pass
        else:
            pytest.skip("this user may look into a folder of mode 0")
        r = refresh_zeta(fx, gate, form, command, *dry, env=while_it_runs(fx, *running))
    finally:
        locked.chmod(0o755)
    assert r.rc == 0 and len(unchecked_lines(r, command)) == 1 and "can run" not in r.out, r


def test_a_program_that_may_not_be_read_is_said_to_be_unchecked(fx, gate, running, form):
    command = script(fx.T, "#!/no/such/python", mode=0o111)
    try:
        with open(command, "rb"):
            pytest.skip("this user may read a file of mode 0111")
    except PermissionError:
        pass
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    assert r.rc == 0 and len(unchecked_lines(r, command)) == 1 and "can run" not in r.out, r


@pytest.mark.parametrize("state,refused", [("stopped", False), ("live", True)])
def test_a_sandboxed_dry_run_takes_the_snapshots_word_for_a_stopped_seat(fx, gate, form, state, refused):
    (fx.T / "sessions.json").write_text(json.dumps(
        {"version": 1, "takenAt": fx.now, "seats": {"zeta-canonical": {"state": state, "why": "x"}}}))
    command = program(fx.T, "a missing file")
    r = refresh_zeta(fx, gate, form, command, "--dry-run", env={"SANDBOX_RUNTIME": "1"})
    assert len(no_program_lines(r, command)) == 1, r
    assert (r.rc != 0 and "Refusing to stop" in r.out) if refused else (r.rc == 0 and "would start" in r.out), r


GONE_PID = 4999955      # above any system's largest pid


def zeta_row(pid, ident="ddd4", session="sz"):
    return {"pid": pid, "id": ident, "name": "zeta-canonical", "sessionId": session,
            "startedAt": (int(time.time()) + 5) * 1000}


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_another_live_process_of_the_session_is_a_running_session(fx, gate, form, dry):
    """The row's own process is gone, and the stop would signal the other one too."""
    with fx.sleeper() as (proc,):
        fx.live_holder(proc.pid, "zeta-canonical", "sz")
        listing = fx.agents("other.json", [zeta_row(GONE_PID)])
        r = refresh_zeta(fx, gate, form, program(fx.T, "a missing file"), *dry, listing=listing)
        refused_running(r, proc)


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_live_process_of_a_later_row_refuses_too(fx, gate, form, dry):
    with fx.sleeper() as (proc,):
        listing = fx.agents("two.json", [zeta_row(GONE_PID, "aaa1", "sa"), zeta_row(proc.pid)])
        r = refresh_zeta(fx, gate, form, program(fx.T, "a missing file"), *dry, listing=listing)
        refused_running(r, proc)


@pytest.mark.parametrize("more", [{"type": "http"}, {"type": "sse"},
                                  {"type": "http", "url": "https://example.invalid/mcp"}])
def test_a_server_of_another_type_is_not_checked(fx, gate, running, form, more):
    servers = {"example": {"command": program(fx.T, "a missing file"), **more},
               "other": {"command": "/no/such/${EXAMPLE_HOME}/program", **more}}
    r = refresh_zeta(fx, gate, form, None, "--dry-run", listing=running[0], servers=servers)
    assert r.rc == 0 and "would start" in r.out and "can run" not in r.out and "not checked" not in r.out, r


def test_a_server_of_type_stdio_is_checked(fx, gate, running, form):
    command = program(fx.T, "a missing file")
    r = refresh_zeta(fx, gate, form, None, "--dry-run", listing=running[0],
                     servers={"example": {"type": "stdio", "command": command}})
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1, r


def test_a_url_does_not_hide_the_command_of_a_server_with_no_type(fx, gate, running, form):
    """`type` alone says what a server is. One with a `url` and no `command` has nothing to look at."""
    command = program(fx.T, "a missing file")
    r = refresh_zeta(fx, gate, form, None, "--dry-run", listing=running[0],
                     servers={"example": {"command": command, "url": "https://example.invalid/mcp"},
                              "remote": {"url": "https://example.invalid/mcp"}})
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1 and "remote" not in r.out, r


def test_a_dollar_sign_without_a_brace_is_part_of_the_path(fx, gate, running, form):
    command = "/no/such/$EXAMPLE_HOME/program"
    r = refresh_zeta(fx, gate, form, command, "--dry-run", listing=running[0])
    refused_running(r, running[1])
    assert len(no_program_lines(r, command)) == 1, r


@pytest.mark.parametrize("data", [b"{", b"[" * 1000000, b"\xff", b"{}", b"[]", b'{"mcpServers": []}', None],
                         ids=["not JSON", "too deep", "not UTF-8", "no mcpServers", "a list",
                              "mcpServers a list", "gone"])
def test_a_file_that_cannot_be_read_now_gives_no_line(fc, monkeypatch, data):
    def read(path):
        if data is None:
            raise FileNotFoundError(2, "gone")
        return data
    monkeypatch.setattr(fc, "mcp_read", read)
    assert fc.mcp_programs("any") == []


def test_a_start_names_every_server_with_no_program(fx, leak, form):
    value, write = form
    command = program(fx.T, "a missing file")
    write(server_doc(command, second={"command": command + "-2"}))
    give(leak.rec, "one-canonical", value)
    r = up(leak, "up", "--dry-run", "one-canonical")
    assert r.rc == 0 and len(no_program_lines(r, command)) >= 1, r
    assert len(no_program_lines(r, command + "-2", "second")) == 1, r


@pytest.mark.parametrize("variable_first", [True, False])
def test_a_variable_in_one_server_does_not_hide_another_that_is_missing(fx, gate, running, form, variable_first):
    missing = program(fx.T, "a missing file")
    variable = "/no/such/${EXAMPLE_HOME}/program"
    pair = [("held", {"command": variable}), ("example", {"command": missing})]
    servers = dict(pair if variable_first else pair[::-1])
    r = refresh_zeta(fx, gate, form, None, "--dry-run", listing=running[0], servers=servers)
    refused_running(r, running[1])
    refusal = r.out[r.out.index("refresh:"):]
    assert len(no_program_lines(r, missing)) == 1 and missing in refusal and variable not in refusal, r


@pytest.mark.parametrize("env,refused", [({}, False), ({"SANDBOX_RUNTIME": "1"}, True)])
def test_a_listed_row_with_no_process_refuses_only_where_a_sandbox_may_hide_it(fx, gate, form, env, refused):
    value, write = form
    command = program(fx.T, "a missing file")
    write(server_doc(command))
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run", env=env)     # its pid is no process
    assert len(no_program_lines(r, command)) == 1, r
    assert (r.rc != 0 and "Refusing to stop" in r.out) if refused else (r.rc == 0 and "would start" in r.out), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_refresh_of_a_seat_that_is_not_running_says_it_and_starts(fx, gate, form, dry):
    value, write = form
    command = program(fx.T, "a missing file")
    write(server_doc(command))
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", *dry, listing=gate.empty)
    assert r.rc == 0 and len(no_program_lines(r, command)) == 1, r
    assert ("would start" in r.out) if dry else ("--mcp-config" in fx.launches()), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
@pytest.mark.parametrize("fault", NO_PROGRAM)
def test_up_starts_the_seat_all_the_same_and_says_it(fx, leak, form, fault, dry):
    value, write = form
    command = program(fx.T, fault)
    write(server_doc(command))
    give(leak.rec, "one-canonical", value)
    r = up(leak, "up", *dry, "one-canonical")
    assert r.rc == 0 and len(no_program_lines(r, command)) == 1 and "planted" not in r.out, r
    if dry:
        assert "would start" in r.out and leak.args_log() == "", r
    else:
        assert "--mcp-config" in one_start(leak), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_init_up_says_it_and_starts(fx, leak, base, dry):
    add_new_seat(leak)
    command = program(fx.T, "a missing file")
    under(base, SERVER).write_bytes(server_doc(command))
    r = up(leak, "init", "--up", *dry, "four-canonical")
    assert r.rc == 0 and len(no_program_lines(r, command)) == 1, r
    assert ("would start" in r.out) if dry else ("--mcp-config" in leak.args_log()), r


def test_resume_at_says_it_and_starts(fx, leak, base):
    give(leak.rec, "one-canonical")
    command = program(fx.T, "a missing file")
    under(base, SERVER).write_bytes(server_doc(command))
    r = up(leak, "resume-at", "--at", T.at_wall_clock(fx.now - 3600))
    assert r.rc == 0 and len(no_program_lines(r, command)) == 1 and "--mcp-config" in one_start(leak), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_fork_says_it_and_starts(fx, rs, base, dry):
    give(rs.leak.rec, "one-canonical")
    command = program(fx.T, "a missing file")
    under(base, SERVER).write_bytes(server_doc(command))
    rs.arm(rs.after_fork())
    r = rs.run("--fork", *dry)
    assert r.rc == 0 and len(no_program_lines(r, command)) == 1, (r, rs.calls())
    assert ("would resume" in r.out) if dry else (len(forks(rs)) == 1), (r, rs.calls())


@pytest.mark.parametrize("kind", ["a good program", "a link to a good program", "a bare name", "a relative path",
                                  "a home path", "a url", "a command that is no string", "a server that is no object"])
def test_nothing_is_said_of_a_command_that_can_run_or_is_no_full_path(fx, gate, running, form, kind):
    value, write = form
    good = program(fx.T)
    link = fx.T / "example-link"
    link.symlink_to(good)
    servers = {"a good program": {"command": good}, "a link to a good program": {"command": str(link)},
               "a bare name": {"command": "example-not-installed"},
               "a relative path": {"command": "./example-not-installed"},
               "a home path": {"command": "~/example-not-installed"}, "a url": {"url": "https://example.invalid/mcp"},
               "a command that is no string": {"command": ["/example-not-installed"]},
               "a server that is no object": "/example-not-installed"}
    write(json.dumps({"mcpServers": {"example": servers[kind]}}).encode())
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)
    r = gate.zfc("refresh", "zeta-canonical", "--force", "why", "--dry-run", listing=running[0])
    assert r.rc == 0 and "would start" in r.out and "can run" not in r.out, r


@pytest.mark.parametrize("args", [("up", "--dry-run", "one-canonical"), ("up", "one-canonical")])
def test_control_characters_do_not_reach_the_terminal(fx, leak, seatroot, args):
    write = json.dumps({"mcpServers": {"ex\x1b[31m\nample\x9b\x7f": {"command": "/no/such\r\x1b]0;x\x07\x00"}}})
    (seatroot / SEAT_REL).write_text(write)
    give(leak.rec, "one-canonical", SEAT_REL)
    r = up(leak, *args)
    said = [l for l in r.out.split("\n") if "names no file that can run" in l]
    assert r.rc == 0 and len(said) == 1 and "/no/such" in said[0] and "[31m" in said[0], r
    assert not [c for c in r.out if not (c.isprintable() or c == "\n")], ascii(r.out)


def while_it_runs(fx, listing, proc):
    """A sessions list command that shows LISTING's rows for as long as PROC runs."""
    cmd = fx.T / "while-it-runs.sh"
    cmd.write_text("#!/bin/sh\nif kill -0 %d 2>/dev/null; then %s; else echo '[]'; fi\n" % (proc.pid, fx.cat(listing)))
    cmd.chmod(0o755)
    return {"FLEET_AGENTS_JSON_CMD": str(cmd)}


def unchecked_lines(r, command):
    return [l for l in r.out.split("\n") if "example" in l and command in l and "so it is not checked" in l]


@pytest.mark.parametrize("command", ["/no/such/${EXAMPLE_HOME}/program", "${EXAMPLE_HOME}/program"])
@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_a_command_with_a_variable_stops_no_refresh_and_a_plain_missing_one_does(fx, gate, running, form, dry,
                                                                                 command):
    value, write = form
    listing, proc = running
    gate.set_ptr(gate.now)
    give(fx.T / "rec.yaml", "zeta-canonical", value)

    def refresh():
        return gate.zfc("refresh", "zeta-canonical", "--force", "why", *dry, env=while_it_runs(fx, listing, proc))
    missing = program(fx.T, "a missing file")
    write(server_doc(missing))
    r = refresh()
    assert r.rc != 0 and "Refusing to stop" in r.out and no_program_lines(r, missing) and proc.poll() is None, r
    write(server_doc(command))
    r = refresh()
    assert r.rc == 0 and len(unchecked_lines(r, command)) == 1 and "can run" not in r.out, r
    assert "planted" not in r.out, r
    if dry:
        assert "would start" in r.out and proc.poll() is None, r
    else:
        proc.wait(timeout=10)
        assert "--mcp-config" in fx.launches(), r


@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_up_says_that_a_command_with_a_variable_is_not_checked(fx, leak, form, dry):
    value, write = form
    command = "/no/such/${EXAMPLE_HOME}/program"
    write(server_doc(command))
    give(leak.rec, "one-canonical", value)
    r = up(leak, "up", *dry, "one-canonical")
    assert r.rc == 0 and len(unchecked_lines(r, command)) == 1 and "can run" not in r.out, r


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
