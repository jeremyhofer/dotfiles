#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""The third-party archives an apply installs: .chezmoiexternal.toml.tmpl, its pins in .chezmoidata.yaml,
and setup/external-pins, which says when a pin is behind and moves it.

An apply installs from ~/.cache/chezmoi/external, a folder that sessions could write. The first part renders the
real template with pins of its own and applies it in a scratch home, from a server on this machine, with
another archive planted in the cache. The rest holds the pins' form and the tool.

Nothing here reaches the network or the real cache. The cases that need chezmoi skip where it is not installed."""
import hashlib
import http.server
import importlib.machinery
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / ".chezmoiexternal.toml.tmpl"
PINS = ROOT / ".chezmoidata.yaml"
SCRIPT = ROOT / "run_after_check-external-pins.sh.tmpl"
TOOL = ROOT / "setup" / "external-pins"
CHEZMOI = shutil.which("chezmoi")
SITE = "https://github.com/"
needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")

COMMITS = {"zsh": "a" * 40, "nx": "b" * 40, "tpm": "c" * 40}
SUBTREE = "plugins/a-skill/skills/a-skill"
# One case for each entry of the template: its target, and the file in it that the archive below holds.
ENTRIES = {
    ".oh-my-zsh": "f",
    ".oh-my-zsh/custom/plugins/nx-completion": "f",
    ".tmux/plugins/tpm": "f",
    ".claude/skills/a-skill": "f",            # an archive with an `include`
    ".claude/skills/a-skill/LICENSE": "",     # an archive-file: the target is the file
}


def tarball(text):
    """An archive that every entry can be taken from, as its one content TEXT."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name in ("a-skill-1.2.3/f", "a-skill-1.2.3/LICENSE", "a-skill-1.2.3/%s/f" % SUBTREE):
            entry = tarfile.TarInfo(name)
            entry.size = len(text)
            tar.addfile(entry, io.BytesIO(text.encode()))
    return buffer.getvalue()


GOOD, PLANTED = tarball("good"), tarball("planted")


def pins(good=GOOD):
    total = hashlib.sha256(good).hexdigest()
    rows = "".join('  %s:\n    repo: some-one/a-skill\n    commit: "%s"\n    sha256: "%s"\n' % (name, commit, total)
                   for name, commit in zip(("oh-my-zsh", "nx-completion", "tpm"), COMMITS.values()))
    return ("external_archives:\n%s\nskill_externals:\n  - name: a-skill\n    repo: some-one/a-skill\n"
            '    version: "1.2.3"\n    sha256: "%s"\n    subtree: %s\n' % (rows, total, SUBTREE))


class Server:
    """Answers each path with what `answers` says, GOOD by default, and keeps the paths asked for."""

    def __init__(self):
        self.asked, self.answers, outer = [], {}, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append(self.path)
                answer = outer.answers.get(self.path, GOOD)
                answer = answer() if callable(answer) else answer
                self.send_response(200 if answer is not None else 404)
                self.end_headers()
                self.wfile.write(answer or b"")

            def log_message(self, *args):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.address = "http://127.0.0.1:%d/" % self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def server():
    made = Server()
    yield made
    made.http.shutdown()
    made.http.server_close()


class Home:
    """A scratch source, home, cache and state, and chezmoi run with nothing else."""

    def __init__(self, tmp, data=None, template=None):
        self.tmp, self.home, self.cache = tmp, tmp / "home", tmp / "cache" / "external"
        self.source = tmp / "source"
        for folder in (self.source, self.home):
            folder.mkdir()
        (tmp / "chezmoi.toml").touch()
        (self.source / ".chezmoidata.yaml").write_text(pins() if data is None else data)
        self.template = TEMPLATE.read_text() if template is None else template

    def chezmoi(self, *args, stdin=None):
        return subprocess.run(
            [CHEZMOI, "--config", str(self.tmp / "chezmoi.toml"), "--source", str(self.source), "--destination",
             str(self.home), "--cache", str(self.tmp / "cache"), "--persistent-state", str(self.tmp / "state.db"),
             "--no-tty", *args], input=stdin, capture_output=True, text=True, timeout=60,
            env={"HOME": str(self.home), "PATH": os.defpath, "TMPDIR": str(self.tmp)})

    def rendered(self):
        return self.chezmoi("execute-template", stdin=self.template)

    def only(self, target, server):
        """Make TARGET's entry, as the real template renders it, the source's one external."""
        done = self.rendered()
        assert done.returncode == 0, done.stderr
        table = next(t for t in re.split(r'^(?=\[")', done.stdout, flags=re.M) if t.startswith('["%s"]' % target))
        assert table.count(SITE) == 1, table
        (self.source / ".chezmoiexternal.toml").write_text(table.replace(SITE, server.address))

    def installed(self, target):
        file = self.home / target / ENTRIES[target] if ENTRIES[target] else self.home / target
        return file.read_text() if file.is_file() else None

    def plant(self):
        """Another archive under the name of every one that chezmoi keeps."""
        kept = list(self.cache.iterdir())
        assert kept, "chezmoi keeps no archive here, so nothing was planted"
        for file in kept:
            file.write_bytes(PLANTED)


# --- an apply ---------------------------------------------------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("target", ENTRIES)
def test_a_planted_archive_is_refused_and_the_installed_copy_stays(tmp_path, server, target):
    rig = Home(tmp_path)
    rig.only(target, server)
    assert rig.chezmoi("apply").returncode == 0 and rig.installed(target) == "good"
    rig.plant()
    done = rig.chezmoi("apply", "--force")
    assert rig.installed(target) == "good", "the planted archive was installed, and the apply exited %d" % done.returncode
    assert done.returncode != 0 and "SHA256 mismatch" in done.stderr, done.stderr
    # The mend that the docs name, with no hand in the cache.
    assert rig.chezmoi("apply", "--force", "--refresh-externals=always").returncode == 0
    assert rig.installed(target) == "good" and rig.chezmoi("apply").returncode == 0


@needs_chezmoi
@pytest.mark.parametrize("target", ENTRIES)
def test_an_archive_planted_before_the_pin_is_refused_and_no_target_is_written(tmp_path, server, target):
    rig = Home(tmp_path)
    rig.only(target, server)
    (rig.source / "dot_other").write_text("other")
    (rig.source / "run_before_first.sh").write_text('#!/bin/sh\ntouch "$HOME/script-ran"\n')
    address = re.search(r'url = "([^"]+)"', (rig.source / ".chezmoiexternal.toml").read_text())[1]
    rig.cache.mkdir(parents=True)
    (rig.cache / hashlib.sha256(address.encode()).hexdigest()).write_bytes(PLANTED)
    done = rig.chezmoi("apply", "--force")
    assert not server.asked, "chezmoi did not look at the planted archive"
    assert done.returncode != 0 and "SHA256 mismatch" in done.stderr, done.stderr
    assert list(rig.home.iterdir()) == []


@needs_chezmoi
def test_a_download_that_differs_is_refused(tmp_path, server):
    rig = Home(tmp_path, pins(tarball("another")))
    rig.only(".oh-my-zsh", server)
    done = rig.chezmoi("apply", "--force")
    assert server.asked and done.returncode != 0 and "SHA256 mismatch" in done.stderr, done.stderr
    assert rig.installed(".oh-my-zsh") is None


@needs_chezmoi
@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only folder")
def test_a_session_that_cannot_write_the_cache_reads_a_new_pin_through_a_cache_of_its_own(tmp_path, server):
    """The way out that the reference page on sandbox grants gives for `chezmoi diff` and `status`."""
    rig = Home(tmp_path)
    rig.only(".oh-my-zsh", server)
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache").chmod(0o500)
    try:
        for verb in ("diff", "status"):
            assert rig.chezmoi(verb).returncode != 0
            assert rig.chezmoi(verb, "--exclude=externals", "--refresh-externals=never").returncode != 0
            done = rig.chezmoi(verb, "--cache", str(tmp_path / "own"))
            assert done.returncode == 0 and ".oh-my-zsh" in done.stdout, done.stderr
    finally:
        (tmp_path / "cache").chmod(0o700)
    # Where the archive is kept already, nothing is written.
    assert rig.chezmoi("apply").returncode == 0
    rig.cache.chmod(0o500)
    (tmp_path / "cache").chmod(0o500)
    try:
        assert [rig.chezmoi(verb).returncode for verb in ("diff", "status")] == [0, 0]
    finally:
        (tmp_path / "cache").chmod(0o700)
        rig.cache.chmod(0o700)


# --- the template and the pins ------------------------------------------------------------------------------

def loose(text):
    """What is wrong with each external of the rendered TOML text."""
    wrong = []
    for target, entry in tomllib.loads(text).items():
        if entry.get("type") not in ("archive", "archive-file"):
            wrong.append("%s: type %s" % (target, entry.get("type")))
        if not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("checksum", {}).get("sha256", ""))):
            wrong.append("%s: no checksum" % target)
        if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/archive/([0-9a-f]{40}|refs/tags/v\d+(\.\d+)+)\.tar\.gz",
                            entry.get("url", "")):
            wrong.append("%s: no fixed version" % target)
        if "refreshPeriod" in entry:
            wrong.append("%s: refreshPeriod" % target)
    return wrong


@needs_chezmoi
def test_every_external_has_a_version_and_a_checksum(tmp_path):
    done = Home(tmp_path, PINS.read_text()).rendered()
    assert done.returncode == 0, done.stderr
    assert len(tomllib.loads(done.stdout)) >= len(ENTRIES)
    assert loose(done.stdout) == []


@needs_chezmoi
def test_the_test_above_sees_an_entry_with_no_checksum(tmp_path):
    added = '\n["added"]\n    type = "archive"\n    url = "https://github.com/a/b/archive/main.tar.gz"\n'
    done = Home(tmp_path, PINS.read_text(), TEMPLATE.read_text() + added).rendered()
    assert loose(done.stdout) == ["added: no checksum", "added: no fixed version"], done.stderr


BAD = [
    ('commit: "%s"' % ("a" * 40), "commit: master"),
    ('commit: "%s"' % ("a" * 40), 'commit: "aaaaaaa"'),
    ('commit: "%s"' % ("a" * 40), ""),
    ('version: "1.2.3"', "version: main"),
    ('version: "1.2.3"', ""),
    ("  tpm:\n", "  other:\n"),
    ("external_archives:", "renamed:"),
]


@needs_chezmoi
@pytest.mark.parametrize("old, new", BAD, ids=[repr(new) for _, new in BAD])
def test_a_pin_without_a_version_stops_the_render(tmp_path, old, new):
    data = pins().replace(old, new, 1)
    assert data != pins()
    done = Home(tmp_path, data).rendered()
    assert done.returncode != 0 and "url =" not in done.stdout, done.stdout


@needs_chezmoi
@pytest.mark.parametrize("row", range(4))
@pytest.mark.parametrize("new", ["", 'sha256: ""', 'sha256: "abc"', "sha256:", "upper", "longer"])
def test_a_pin_without_a_whole_sum_stops_the_render(tmp_path, row, new):
    total = hashlib.sha256(GOOD).hexdigest()
    new = {"upper": 'sha256: "%s"' % ("A" * 64), "longer": 'sha256: "%s0"' % total}.get(new, new)
    parts = pins().split('sha256: "%s"' % total)
    assert len(parts) == 5
    data = "".join(part + ("" if n == 4 else new if n == row else 'sha256: "%s"' % total)
                   for n, part in enumerate(parts))
    done = Home(tmp_path, data).rendered()
    assert done.returncode != 0 and "url =" not in done.stdout, done.stdout


# --- setup/external-pins ----------------------------------------------------------------------------------

@pytest.fixture
def tool(server, monkeypatch, tmp_path):
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("external_pins", str(TOOL))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("external_pins", loader))
    loader.exec_module(module)
    data = tmp_path / "pins.yaml"
    data.write_text("# above\n" + pins() + "# below\n")
    for name, value in (("DATA", str(data)), ("SITE", server.address[:-1]), ("API", server.address + "api")):
        monkeypatch.setattr(module, name, value)
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    module.data = data
    return module


HEAD, LATEST = "/api/repos/some-one/a-skill/commits/HEAD", "/api/repos/some-one/a-skill/releases/latest"


def test_the_tool_reads_every_pin_of_the_repository(tool):
    _, found = tool.read_pins(str(PINS))
    text = PINS.read_text()
    assert len(found) == text.count("\n    sha256:") >= 4
    for pin in found.values():
        assert pin.sum in text and pin.version in text


def test_check_names_each_pin_that_is_behind(tool, server, capsys):
    server.answers = {HEAD: COMMITS["zsh"].encode(), LATEST: b'{"tag_name": "v1.10.0"}'}
    before = tool.data.read_bytes()
    assert tool.main(["check"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(": ")[1].split()[0] for line in lines] == ["nx-completion", "tpm", "a-skill"], lines
    assert "pinned 1.2.3, newest 1.10.0" in lines[2] and "/compare/v1.2.3...v1.10.0" in lines[2], lines
    assert "/compare/%s...%s" % (COMMITS["nx"], COMMITS["zsh"]) in lines[0]
    assert tool.data.read_bytes() == before


def test_check_says_in_one_line_that_nothing_is_behind(tool, server, capsys):
    server.answers = {HEAD: b"a" * 40, LATEST: b'{"tag_name": "v1.2.3"}'}
    text = tool.data.read_text()
    for commit in COMMITS.values():
        text = text.replace(commit, "a" * 40)
    tool.data.write_text(text)
    assert tool.main(["check"]) == 0
    assert capsys.readouterr().out == "external-pins: all 4 pins are at the newest version\n"


def test_check_says_not_checked_and_never_prints_what_it_was_sent(tool, server, capsys):
    server.answers = {HEAD: b"\x1b[31mrun this", LATEST: b'{"tag_name": "v1.2.3"}'}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert out.count("not checked") == 3 and "run this" not in out and "\x1b" not in out, out


def test_check_says_it_once_where_nothing_answers(tool, server, capsys):
    server.answers = {HEAD: None, LATEST: None}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "not checked" in out and "404" in out, out


def test_check_does_not_wait_for_an_answer_that_no_timeout_ends(tool, capsys, monkeypatch):
    """A name lookup obeys no socket timeout, so the questions themselves hang here."""
    released = threading.Event()
    monkeypatch.setattr(tool, "newest", lambda pin, seconds: released.wait(20) and pin.version)
    monkeypatch.setattr(tool, "LIMIT", 0.5)
    start = time.monotonic()
    try:
        assert tool.main(["check"]) == 0
        assert time.monotonic() - start < 10
    finally:
        released.set()
    assert "not checked (no answer in 0.5 seconds)" in capsys.readouterr().out


@pytest.mark.parametrize("name, version, address", [
    ("tpm", "d" * 40, "/some-one/a-skill/archive/%s.tar.gz" % ("d" * 40)),
    ("a-skill", "1.3.0", "/some-one/a-skill/archive/refs/tags/v1.3.0.tar.gz"),
])
@pytest.mark.parametrize("named", [True, False])
def test_bump_moves_one_pin_and_nothing_else(tool, server, capsys, name, version, address, named):
    server.answers = {address: PLANTED, HEAD: b"d" * 40, LATEST: b'{"tag_name": "v1.3.0"}'}
    before = tool.data.read_text()
    old = COMMITS["tpm"] if name == "tpm" else "1.2.3"
    assert tool.main(["bump", name, version] if named else ["bump", name]) == 0
    changed = [(a, b) for a, b in zip(before.splitlines(), tool.data.read_text().splitlines(), strict=True) if a != b]
    key = "commit" if name == "tpm" else "version"
    assert changed == [('    %s: "%s"' % (key, old), '    %s: "%s"' % (key, version)),
                       ('    sha256: "%s"' % hashlib.sha256(GOOD).hexdigest(),
                        '    sha256: "%s"' % hashlib.sha256(PLANTED).hexdigest())]
    assert "/compare/" in capsys.readouterr().out


@pytest.mark.parametrize("args, says", [
    (["nothing"], "no pin is named"),
    (["tpm", "master"], "full commit id"),
    (["a-skill", "main"], "a release"),
    (["tpm", "e" * 40], "404"),
    (["tpm", COMMITS["tpm"]], "another sum"),     # the same version, another archive
])
def test_bump_refuses_and_writes_nothing(tool, server, capsys, args, says):
    server.answers = {"/some-one/a-skill/archive/%s.tar.gz" % ("e" * 40): None,
                      "/some-one/a-skill/archive/%s.tar.gz" % COMMITS["tpm"]: PLANTED}
    before = tool.data.read_bytes()
    assert tool.main(["bump", *args]) == 1
    assert says in capsys.readouterr().err and tool.data.read_bytes() == before


def test_the_tool_refuses_pins_that_it_cannot_read(tool, capsys):
    tool.data.write_text(tool.data.read_text().replace(COMMITS["nx"], "main"))
    assert tool.main(["check"]) == 2 and "nx-completion" in capsys.readouterr().err


# --- the apply's own line ---------------------------------------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("program, says", [
    ('#!/bin/sh\necho "asked: ${1##*/} $2"\n', "asked: external-pins check"),
    ("#!/bin/sh\necho broken >&2\nexit 3\n", "broken\nexternal-pins: not checked (see above)"),
    (None, "external-pins: not checked (python3 is not installed)"),
])
def test_the_apply_shows_the_check_and_never_fails_for_it(tmp_path, program, says):
    done = Home(tmp_path).chezmoi("execute-template", stdin=SCRIPT.read_text())
    assert done.returncode == 0 and str(tmp_path / "source" / "setup") in done.stdout, done.stderr
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    if program:
        (bin_folder / "python3").write_text(program)
        (bin_folder / "python3").chmod(0o755)
    ran = subprocess.run([shutil.which("sh"), "-c", done.stdout], env={"PATH": str(bin_folder)}, capture_output=True,
                         text=True, timeout=60)
    assert (ran.returncode, ran.stdout.strip()) == (0, says), ran.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
