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
import datetime
import hashlib
import http.client
import http.server
import importlib.machinery
import importlib.util
import io
import json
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
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / source_path(".chezmoiexternal.toml.tmpl")
PINS = ROOT / source_path(".chezmoidata.yaml")
SCRIPT = ROOT / source_path("run_after_check-external-pins.sh.tmpl")
TOOL = ROOT / "setup" / "external-pins"
CHEZMOI = shutil.which("chezmoi")
SITE = "https://github.com/"
# What the texts tell a person to run after a refusal, before the same apply. It moves chezmoi's whole cache aside.
WAY_OUT = "mv ~/.cache/chezmoi ~/.cache/chezmoi-refused-$(date +%s)"
# chezmoi's own options for a fresh download. They fail for most of the plants below, so no text names them.
OPTIONS = ("--refresh-externals=always", "--http-cache=false")
SIGNS = ("SHA256 mismatch", "file exists", "permission denied")
COMPARE = 'chezmoi status --cache "$(mktemp -d)"'
TEXTS = ("CHANGELOG.md", "docs/reference/private-layer.md", source_path("dot_claude/skills/dotfiles-update/SKILL.md"))
needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")

COMMITS = {"zsh": "a" * 40, "nx": "b" * 40, "tpm": "c" * 40}
PINNED_ON = datetime.date(2026, 1, 31)       # the date of each commit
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
    rows = "".join('  %s:\n    repo: some-one/a-skill\n    commit: "%s"\n    date: "%s"\n    sha256: "%s"\n'
                   % (name, commit, PINNED_ON, total)
                   for name, commit in zip(("oh-my-zsh", "nx-completion", "tpm"), COMMITS.values()))
    return ("external_archives:\n%s\nskill_externals:\n  - name: a-skill\n    repo: some-one/a-skill\n"
            '    version: "1.2.3"\n    sha256: "%s"\n    subtree: %s\n' % (rows, total, SUBTREE))


class Server:
    """Answers each path with what `answers` says, GOOD by default, and keeps the paths asked for. An answer is
    the bytes, None for a 404, or a function that is given the handler and writes the whole answer itself.
    The headers let a client keep the answer for a year, as chezmoi's httpcache does."""

    def __init__(self):
        self.asked, self.answers, outer = [], {}, self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append(self.path)
                answer = outer.answers.get(self.path, GOOD)
                if callable(answer):
                    return answer(self)
                self.send_response(200 if answer is not None else 404)
                self.send_header("Cache-Control", "max-age=31536000")
                self.send_header("Content-Length", str(len(answer or b"")))
                self.end_headers()
                self.wfile.write(answer or b"")

            def log_message(self, *args):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.address = "http://127.0.0.1:%d/" % self.http.server_port
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()     # a quick shutdown


@pytest.fixture
def server():
    made = Server()
    yield made
    made.http.shutdown()
    made.http.server_close()


class Home:
    """A scratch source, home, cache and state, and chezmoi run with nothing else."""

    def __init__(self, tmp, data=None, template=None):
        self.tmp, self.home, self.cache = tmp, tmp / "home", tmp / ".cache" / "chezmoi" / "external"
        self.source = tmp / "source"
        for folder in (self.source, self.home):
            folder.mkdir()
        (tmp / "chezmoi.toml").touch()
        (self.source / ".chezmoidata.yaml").write_text(pins() if data is None else data)
        self.template = TEMPLATE.read_text() if template is None else template

    def chezmoi(self, *args, stdin=None):
        return subprocess.run(
            [CHEZMOI, "--config", str(self.tmp / "chezmoi.toml"), "--source", str(self.source), "--destination",
             str(self.home), "--cache", str(self.cache.parent), "--persistent-state", str(self.tmp / "state.db"),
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

    def way_out(self):
        """The command of the texts, where ~ is the folder above this rig's own .cache/chezmoi."""
        done = subprocess.run(["sh", "-c", WAY_OUT], env={"HOME": str(self.tmp), "PATH": os.defpath}, capture_output=True,
                              text=True, timeout=60)
        assert done.returncode == 0 and not os.path.lexists(self.cache.parent), done.stderr

    def plant(self):
        """Another archive in place of the one that chezmoi keeps, in both of its caches. In httpcache it stands in
        the server's answer, whose headers keep it fresh. chezmoi's own lines there stay as they are: with a
        broken one it asks the server again, and the plant would do nothing."""
        for folder in (self.cache, self.cache.parent / "httpcache"):
            kept = [file for file in folder.iterdir() if GOOD in file.read_bytes()]
            assert len(kept) == 1, "chezmoi keeps %d copies in %s, so nothing was planted" % (len(kept), folder.name)
            length = b"Content-Length: %d\r\n"
            kept[0].write_bytes(kept[0].read_bytes().replace(GOOD, PLANTED).replace(length % len(GOOD), length % len(PLANTED)))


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
    rig.way_out()
    server.asked.clear()
    assert rig.chezmoi("apply").returncode == 0 and server.asked and rig.installed(target) == "good"


def kept_archive(rig):
    file, = rig.cache.iterdir()
    return file


def a_folder(rig):
    file = kept_archive(rig)
    file.unlink()
    (file / "in it").mkdir(parents=True)


def a_file_at_external(rig):
    kept_archive(rig).unlink()
    rig.cache.rmdir()
    rig.cache.write_text("x")


def unwritable(rig):
    kept_archive(rig).write_bytes(PLANTED)
    rig.cache.chmod(0o500)


def empty_and_unwritable(rig):
    kept_archive(rig).unlink()
    rig.cache.chmod(0o500)


def all_unwritable(rig):
    unwritable(rig)
    rig.cache.parent.chmod(0o500)


# Each plant, what a plain apply says of it, and whether chezmoi's own options get past it.
PLANTS = [(Home.plant, "SHA256 mismatch", True), (a_folder, "file exists", False), (a_file_at_external, "file exists", False),
          (unwritable, "SHA256 mismatch", False), (empty_and_unwritable, "permission denied", False),
          (all_unwritable, "SHA256 mismatch", False)]


@needs_chezmoi
@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only folder")
@pytest.mark.parametrize("plant, says, options_work", PLANTS, ids=[plant.__name__ for plant, *_ in PLANTS])
def test_the_way_out_works_for_every_plant(tmp_path, server, plant, says, options_work):
    """Where the third value fails, chezmoi has changed, and the texts may name its options after all."""
    rig = Home(tmp_path)
    rig.only(".oh-my-zsh", server)
    assert rig.chezmoi("apply").returncode == 0
    plant(rig)
    try:
        done = rig.chezmoi("apply")
        assert done.returncode != 0 and says in done.stderr and rig.installed(".oh-my-zsh") == "good", done.stderr
        assert (rig.chezmoi("diff", *OPTIONS).returncode == 0) == options_work
        if not options_work:
            done = rig.chezmoi("apply", *OPTIONS)
            assert done.returncode != 0 and ("file exists" in done.stderr or "permission denied" in done.stderr), done.stderr
        before = sorted(str(path.relative_to(rig.cache.parent)) for path in rig.cache.parent.rglob("*"))
        rig.way_out()
        server.asked.clear()
        done = rig.chezmoi("apply")
        assert done.returncode == 0 and server.asked and rig.installed(".oh-my-zsh") == "good", done.stderr
        aside, = rig.cache.parent.parent.glob("chezmoi-refused-*")
        assert sorted(str(path.relative_to(aside)) for path in aside.rglob("*")) == before, "the evidence is not whole"
    finally:
        for folder in rig.cache.parent.parent.iterdir():
            folder.chmod(0o700)
            if (folder / "external").is_dir():
                (folder / "external").chmod(0o700)


@needs_chezmoi
def test_a_refusal_after_the_way_out_comes_from_no_cache(tmp_path, server):
    """The sum in the source is not the one of the server's archive."""
    rig = Home(tmp_path, pins(tarball("another")))
    rig.only(".oh-my-zsh", server)
    assert rig.chezmoi("apply").returncode != 0
    rig.way_out()
    server.asked.clear()
    done = rig.chezmoi("apply", "--force")
    assert server.asked and done.returncode != 0 and "SHA256 mismatch" in done.stderr, done.stderr
    assert rig.installed(".oh-my-zsh") is None


@pytest.mark.parametrize("text", TEXTS)
def test_every_text_names_the_way_out_and_the_signs(text):
    """The target is in the same folder: a move to another filesystem copies, and fails for an unwritable folder."""
    words = " ".join((ROOT / text).read_text().split())
    moves = re.findall(r"mv ~/\.cache/chezmoi (\S+)", words)
    assert WAY_OUT in words and moves and all(re.fullmatch(r"~/\.cache/chezmoi-refused-\S+", to) for to in moves), moves
    assert not [option for option in OPTIONS if option in words]
    assert [sign for sign in SIGNS if sign not in words] == []


@needs_chezmoi
def test_the_comparison_shows_a_copy_that_differs_and_changes_nothing(tmp_path, server):
    """What the changelog says of a copy that chezmoi installed from a changed archive, and of a file that
    something changed later."""
    assert COMPARE in " ".join((ROOT / "CHANGELOG.md").read_text().split())
    rig = Home(tmp_path)
    rig.only(".oh-my-zsh", server)
    pinned = (rig.source / ".chezmoiexternal.toml").read_text()
    (rig.source / ".chezmoiexternal.toml").write_text(re.sub(r"checksum\.sha256.*", "", pinned))
    assert rig.chezmoi("apply").returncode == 0
    rig.plant()
    assert rig.chezmoi("apply").returncode == 0 and rig.installed(".oh-my-zsh") == "planted"
    (rig.source / ".chezmoiexternal.toml").write_text(pinned)

    def compared(name):
        done = rig.chezmoi("status", "--cache", str(tmp_path / name), str(rig.home / ".oh-my-zsh"))
        assert done.returncode == 0, done.stderr
        return done.stdout

    lines = compared("first").splitlines()
    assert " M .oh-my-zsh/f" in lines and all(line.startswith(" M ") for line in lines), lines
    assert rig.installed(".oh-my-zsh") == "planted"
    rig.way_out()
    done = rig.chezmoi("apply")
    assert (done.returncode, done.stdout, done.stderr, rig.installed(".oh-my-zsh")) == (0, "", "", "good")
    assert compared("second") == ""
    (rig.home / ".oh-my-zsh" / "f").write_text("changed")
    assert compared("third") == "MM .oh-my-zsh/f\n"
    done = rig.chezmoi("apply")
    assert done.returncode != 0 and "has changed since chezmoi last wrote it" in done.stdout + done.stderr
    assert rig.installed(".oh-my-zsh") == "changed"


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
    rig.cache.parent.mkdir(parents=True)
    rig.cache.parent.chmod(0o500)
    try:
        for verb in ("diff", "status"):
            assert rig.chezmoi(verb).returncode != 0
            assert rig.chezmoi(verb, "--exclude=externals", "--refresh-externals=never").returncode != 0
            done = rig.chezmoi(verb, "--cache", str(tmp_path / "own"))
            assert done.returncode == 0 and ".oh-my-zsh" in done.stdout, done.stderr
    finally:
        rig.cache.parent.chmod(0o700)
    # Where the archive is kept already, nothing is written.
    assert rig.chezmoi("apply").returncode == 0
    rig.cache.chmod(0o500)
    rig.cache.parent.chmod(0o500)
    try:
        assert [rig.chezmoi(verb).returncode for verb in ("diff", "status")] == [0, 0]
    finally:
        rig.cache.parent.chmod(0o700)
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
        if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/archive/([0-9a-f]{40}|refs/tags/v\d{1,9}(\.\d{1,9}){1,3})\.tar\.gz",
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
    ('commit: "%s"' % ("a" * 40), 'commit: "%s"' % ("a" * 41)),
    ('commit: "%s"' % ("a" * 40), 'commit: "x%s"' % ("a" * 40)),
    ('version: "1.2.3"', 'version: "1.2.3-rc"'),
    ('version: "1.2.3"', 'version: "1.2.%s"' % ("3" * 40)),
    ('version: "1.2.3"', 'version: "1.2%s"' % (".3" * 40)),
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


REPOS = ["", "a-skill", "some-one/a-skill/more", "some-one/a skill", "x y/some-one/a-skill", "some-one/a-skill?x"]


@needs_chezmoi
@pytest.mark.parametrize("repo", REPOS)
@pytest.mark.parametrize("row", range(4))
def test_a_pin_without_a_whole_repo_stops_the_render(tmp_path, row, repo):
    parts = pins().split("repo: some-one/a-skill\n")
    assert len(parts) == 5
    data = "".join(part + ("" if n == 4 else 'repo: "%s"\n' % (repo if n == row else "some-one/a-skill"))
                   for n, part in enumerate(parts))
    done = Home(tmp_path, data).rendered()
    assert done.returncode != 0 and "repo is not" in done.stderr and "url =" not in done.stdout, done.stdout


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

def loaded():
    """setup/external-pins as it ships."""
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("external_pins", str(TOOL))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("external_pins", loader))
    loader.exec_module(module)
    return module


@pytest.fixture
def tool(server, monkeypatch, tmp_path):
    module = loaded()
    data = tmp_path / "pins.yaml"
    data.write_text("# above\n" + pins() + "# below\n")
    for name, value in (("DATA", str(data)), ("SITE", server.address[:-1]), ("API", server.address + "api")):
        monkeypatch.setattr(module, name, value)
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    module.data = data
    return module


LATEST = "/api/repos/some-one/a-skill/releases/latest"
HEAD = "/api/repos/some-one/a-skill/commits?per_page=1"
CURRENT = b'{"tag_name": "v1.2.3"}'


def commit(sha, days=0):
    """GitHub's list of one commit, committed DAYS after the pinned one."""
    date = "%sT12:00:00Z" % (PINNED_ON + datetime.timedelta(days=days))
    return json.dumps([{"sha": sha, "commit": {"author": {"date": "2001-01-01T00:00:00Z"}, "committer": {"date": date}}}]).encode()


def one_commit(tool):
    """Every commit pin at the same commit, since the test's pins share one repository."""
    text = tool.data.read_text()
    for sha in COMMITS.values():
        text = text.replace(sha, "a" * 40)
    tool.data.write_text(text)


def test_the_tool_reads_every_pin_of_the_repository(tool):
    _, found = tool.read_pins(str(PINS))
    text = PINS.read_text()
    assert len(found) == text.count("\n    sha256:") >= 4
    for pin in found.values():
        assert pin.sum in text and pin.version in text
        assert (pin.date is not None) == (pin.kind == "commit")


def test_the_tool_asks_github_over_https_and_within_its_limits(tmp_path, monkeypatch):
    """The addresses and the limits as they ship, at every request that the tool makes."""
    tool, asked = loaded(), []

    def fetch(url, accept, seconds, most):
        asked.append((url, seconds, most))
        if "/releases/" in url:
            return CURRENT
        return commit("d" * 40) if "/commits" in url else GOOD

    monkeypatch.setattr(tool, "fetch", fetch)
    data = tmp_path / "pins.yaml"
    data.write_text(pins())
    tool.check(tool.read_pins(str(data))[1])
    api = "https://api.github.com/repos/some-one/a-skill/"
    assert sorted(asked) == [(api + "commits?per_page=1", 6, 1 << 20)] * 3 + [(api + "releases/latest", 6, 1 << 20)]
    asked.clear()
    tool.bump(str(data), "tpm", None)
    tool.bump(str(data), "a-skill", "1.3.0")
    archives = "https://github.com/some-one/a-skill/archive/"
    assert asked == [(api + "commits?per_page=1", 30, 1 << 20), (archives + "d" * 40 + ".tar.gz", 60, 200 << 20),
                     (archives + "refs/tags/v1.3.0.tar.gz", 60, 200 << 20)]


def test_check_names_each_pin_that_is_behind(tool, server, capsys):
    server.answers = {HEAD: commit(COMMITS["zsh"], 40), LATEST: b'{"tag_name": "v1.10.0"}'}
    before = tool.data.read_bytes()
    assert tool.main(["check"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(": ")[1].split()[0] for line in lines] == ["nx-completion", "tpm", "a-skill"], lines
    assert "pinned 1.2.3, newest 1.10.0" in lines[2] and "/compare/v1.2.3...v1.10.0" in lines[2], lines
    assert "/compare/%s...%s" % (COMMITS["nx"], COMMITS["zsh"]) in lines[0]
    assert "2026-01-31" in lines[0] and "2026-03-12" in lines[0], lines
    assert tool.data.read_bytes() == before


@pytest.mark.parametrize("days, behind", [(-400, 0), (0, 0), (29, 0), (30, 3), (400, 3)])
def test_a_commit_shows_only_when_it_is_30_days_newer_than_the_pin(tool, server, capsys, days, behind):
    server.answers = {HEAD: commit("d" * 40, days), LATEST: CURRENT}
    assert tool.main(["check"]) == 0
    assert capsys.readouterr().out.count("is behind: pinned") == behind


@pytest.mark.parametrize("release, behind", [
    ("1.2.4", 1), ("1.10.0", 1), ("2.0", 1), ("1.2.3.1", 1), ("1.2.3", 0), ("1.2.3.0", 0), ("1.2", 0), ("1.1.9", 0), ("0.99.0", 0)])
def test_a_release_shows_at_once_and_only_when_it_is_newer(tool, server, capsys, release, behind):
    one_commit(tool)
    server.answers = {HEAD: commit("a" * 40), LATEST: json.dumps({"tag_name": "v" + release}).encode()}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert (out.count("is behind: pinned"), out.count("no pin is behind")) == (behind, 1 - behind), out


def test_check_says_in_one_line_that_nothing_is_behind(tool, server, capsys):
    one_commit(tool)
    server.answers = {HEAD: commit("a" * 40, 400), LATEST: CURRENT}
    assert tool.main(["check"]) == 0
    assert capsys.readouterr().out.count("\n") == 1


BAD_COMMITS = [b"\x1b[31mrun this", commit("a" * 40 + "\x1b[31mrun this"), commit("run this" + "a" * 40),
               commit("a" * 40).replace(b"2026", b"\\u001b[31mrun this"), b"[]", b"{}", b"[[]]", b"null", b'[{"sha": 1}]']


@pytest.mark.parametrize("said", BAD_COMMITS)
def test_check_says_not_checked_and_never_prints_what_it_was_sent(tool, server, capsys, said):
    server.answers = {HEAD: said, LATEST: CURRENT}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert out.count("not checked") == 3 and "\x1b" not in out and "no answer in" not in out, out


@pytest.mark.parametrize("tag", ["v1.3.0\x1b[31mrun this", "run this v1.3.0", "v1.3.0/../run this", "v1.3.0\nrun this",
                                 "v1." + "9" * 10, "v1" + ".9" * 40, "main", "", None, ["v1.3.0"]])
def test_a_release_that_is_no_short_version_is_not_shown(tool, server, capsys, tag):
    server.answers = {HEAD: commit("a" * 40), LATEST: json.dumps({"tag_name": tag}).encode()}
    assert tool.main(["check"]) == 0
    line = capsys.readouterr().out.splitlines()[-1]
    assert line == "external-pins: a-skill: not checked (GitHub's answer names no version)"


def refuses(line):
    def answer(handler):
        handler.wfile.write(line)
    return answer


@pytest.mark.parametrize("line, says", [
    (b"HTTP/1.0 404 \x1b[31mrun\x07this" + b"!" * 5000 + b"\r\n\r\n", "HTTPError: HTTP Error 404:  [31mrun this"),
    (b"\x1b[31mrun this\r\n\r\n", "BadStatusLine: "),       # no OSError and no ValueError
    (b"", "RemoteDisconnected: "),
])
def test_an_error_is_shown_as_one_short_printable_line(tool, server, capsys, line, says):
    server.answers = {HEAD: refuses(line), LATEST: refuses(line)}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out[:-1].isprintable() and len(out) < 300 and says in out, repr(out)


@pytest.mark.parametrize("error", [RuntimeError, KeyError, TypeError, RecursionError, MemoryError, http.client.IncompleteRead])
def test_a_failure_of_any_kind_is_not_checked_and_the_apply_goes_on(tool, capsys, monkeypatch, error):
    def fails(pin, seconds):
        raise error(b"x")
    monkeypatch.setattr(tool, "newest", fails)
    assert tool.main(["check"]) == 0
    assert "not checked (%s: " % error.__name__ in capsys.readouterr().out


def test_check_says_it_once_where_nothing_answers(tool, server, capsys):
    server.answers = {HEAD: None, LATEST: None}
    assert tool.main(["check"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "not checked" in out and "404" in out, out


def test_an_answer_that_is_too_large_is_refused_and_not_read_to_its_end(tool, server, capsys):
    sent, offered = [], 64 << 20

    def endless(handler):
        handler.send_response(200)
        handler.end_headers()
        try:
            for _ in range(offered >> 16):
                handler.wfile.write(b" " * (1 << 16))
                sent.append(1 << 16)
        except OSError:
            pass

    server.answers = {HEAD: commit("a" * 40), LATEST: endless}
    assert tool.main(["check"]) == 0
    assert "a-skill: not checked (the answer is larger than 1048576 bytes)" in capsys.readouterr().out
    assert sum(sent) < offered / 2


def test_a_request_that_gets_no_answer_ends_by_its_own_timeout(tool, server):
    released = threading.Event()
    server.answers = {"/slow": lambda handler: released.wait(20)}
    start = time.monotonic()
    try:
        with pytest.raises(OSError):
            tool.fetch(server.address + "slow", "*/*", 0.5, 10)
        assert time.monotonic() - start < 10
    finally:
        released.set()


# Runs the tool's file as an apply does, but every name lookup hangs: that obeys no timeout of a request.
HANGS = """
import runpy, socket, sys, time
socket.getaddrinfo = lambda *args, **kw: time.sleep(60)
sys.argv = [sys.argv[1], "check"]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_check_as_it_ships_ends_after_6_seconds_whatever_still_hangs():
    """The whole process ends, with a thread for each pin that never does."""
    start = time.monotonic()
    done = subprocess.run([sys.executable, "-I", "-B", "-c", HANGS, str(TOOL)], capture_output=True, text=True, timeout=50,
                          env={"PATH": os.defpath})
    took = time.monotonic() - start
    assert (done.returncode, done.stdout) == (0, "external-pins: not checked (no answer in 6 seconds)\n"), done.stderr
    assert 5 < took < 15, took


@pytest.mark.parametrize("name, version, address", [
    ("tpm", "d" * 40, "/some-one/a-skill/archive/%s.tar.gz" % ("d" * 40)),
    ("a-skill", "1.3.0", "/some-one/a-skill/archive/refs/tags/v1.3.0.tar.gz"),
])
@pytest.mark.parametrize("named", [True, False])
def test_bump_moves_one_pin_and_nothing_else(tool, server, capsys, name, version, address, named):
    server.answers = {address: PLANTED, HEAD: commit("d" * 40, 3), LATEST: b'{"tag_name": "v1.3.0"}',
                      HEAD + "&sha=" + "d" * 40: commit("d" * 40, 3)}
    before = tool.data.read_text()
    old = COMMITS["tpm"] if name == "tpm" else "1.2.3"
    assert tool.main(["bump", name, version] if named else ["bump", name]) == 0
    changed = [(a, b) for a, b in zip(before.splitlines(), tool.data.read_text().splitlines(), strict=True) if a != b]
    key = "commit" if name == "tpm" else "version"
    dates = [('    date: "2026-01-31"', '    date: "2026-02-03"')] if name == "tpm" else []
    assert changed == [('    %s: "%s"' % (key, old), '    %s: "%s"' % (key, version)), *dates,
                       ('    sha256: "%s"' % hashlib.sha256(GOOD).hexdigest(),
                        '    sha256: "%s"' % hashlib.sha256(PLANTED).hexdigest())]
    ref = "" if name == "tpm" else "v"
    assert capsys.readouterr().out.splitlines()[-1] == "Read what changed before you commit: %s/some-one/a-skill/compare/%s...%s" % (
        server.address[:-1], ref + old, ref + version)


@pytest.mark.parametrize("args, says", [
    (["nothing"], "no pin is named"),
    (["tpm", "master"], "full commit id"),
    (["tpm", "d" * 41], "full commit id"),
    (["a-skill", "main"], "a release"),
    (["a-skill", "1.3.0/../x"], "a release"),
    (["a-skill"], "older than the pin"),          # GitHub's latest release is 1.1.0
    (["tpm", "e" * 40], "404"),
    (["tpm", "f" * 40], "names no version"),      # GitHub answers with another commit
    (["nx-completion"], "larger than"),
    (["tpm", COMMITS["tpm"]], "another sum"),     # the same version, another archive
])
def test_bump_refuses_and_writes_nothing(tool, server, capsys, monkeypatch, args, says):
    monkeypatch.setattr(tool, "ARCHIVE", len(GOOD) + 1000)
    server.answers = {"/some-one/a-skill/archive/%s.tar.gz" % ("e" * 40): None,
                      HEAD + "&sha=" + "e" * 40: commit("e" * 40), HEAD + "&sha=" + "f" * 40: commit("e" * 40),
                      HEAD + "&sha=" + COMMITS["tpm"]: commit(COMMITS["tpm"]),
                      HEAD: commit("d" * 40), "/some-one/a-skill/archive/%s.tar.gz" % ("d" * 40): GOOD + b"0" * 1001,
                      LATEST: b'{"tag_name": "v1.1.0"}',
                      "/some-one/a-skill/archive/%s.tar.gz" % COMMITS["tpm"]: PLANTED}
    before = tool.data.read_bytes()
    assert tool.main(["bump", *args]) == 1
    assert says in capsys.readouterr().err and tool.data.read_bytes() == before


@pytest.mark.parametrize("line", [
    *("repo: %s" % (repo or '""') for repo in REPOS), "repo: s\u00f6me-one/a-skill", 'commit: main', 'commit: "%s"' % ("b" * 41),
    "commit:", "date:", "date: 2026-02-30", 'date: "2026-01-31 or so"', "", 'sha256: "abc"', 'sha256: "%s"' % ("a" * 65)])
def test_the_tool_refuses_pins_that_it_cannot_read(tool, server, capsys, line):
    text = tool.data.read_text()
    start = text.index("  nx-completion:\n")
    key = line.split(":")[0] or "date"
    tool.data.write_text(text[:start] + re.sub(r"    %s: .*\n" % key, lambda _: "    %s\n" % line, text[start:], count=1))
    assert tool.main(["check"]) == 2 and "nx-completion" in capsys.readouterr().err
    assert not server.asked


@pytest.mark.parametrize("version", ["1.2.3-rc", "x1.2.3", "1.2.%s" % ("3" * 40), "1.2.3/../x"])
def test_the_tool_refuses_a_release_that_is_no_short_version(tool, server, capsys, version):
    tool.data.write_text(tool.data.read_text().replace('"1.2.3"', '"%s"' % version))
    assert tool.main(["check"]) == 2 and "a-skill" in capsys.readouterr().err
    assert not server.asked


# --- the apply's own line ---------------------------------------------------------------------------------

@needs_chezmoi
@pytest.mark.parametrize("program, says", [
    ('#!/bin/sh\necho "asked: $1 ${2##*/} $3"\n', "asked: -I external-pins check"),
    ("#!/bin/sh\necho broken >&2\nexit 3\n", "broken\nexternal-pins: not checked (see above)"),
    (None, "external-pins: not checked, /usr/bin/python3 is not installed"),
])
def test_the_apply_shows_the_check_and_never_fails_for_what_it_says(tmp_path, program, says):
    done = Home(tmp_path).chezmoi("execute-template", stdin=SCRIPT.read_text())
    assert done.returncode == 0 and str(tmp_path / "source" / "setup") in done.stdout, done.stderr
    checker = tmp_path / "source" / "setup" / "external-pins"
    checker.parent.mkdir(exist_ok=True)
    checker.touch()
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    if program:
        (bin_folder / "python3").write_text(program)
        (bin_folder / "python3").chmod(0o755)
    # The script names the system's Python, so the stand-in takes its place in the text.
    assert "/usr/bin/python3 -I " in done.stdout, done.stdout
    system = str(bin_folder / "python3")
    ran = subprocess.run([shutil.which("sh"), "-c", done.stdout.replace("/usr/bin/python3", system)],
                         env={"PATH": str(bin_folder)}, capture_output=True, text=True, timeout=60)
    assert (ran.returncode, ran.stdout.strip()) == (0, says.replace("/usr/bin/python3", system)), ran.stderr


@needs_chezmoi
def test_an_apply_whose_checkout_lacks_the_program_ends_with_an_error(tmp_path):
    """The script names a file at the checkout's top. Where that name is wrong, no pin is ever checked."""
    done = Home(tmp_path).chezmoi("execute-template", stdin=SCRIPT.read_text())
    ran = subprocess.run([shutil.which("sh"), "-c", done.stdout], env={"PATH": "/usr/bin:/bin"},
                         capture_output=True, text=True, timeout=60)
    missing = tmp_path / "source" / "setup" / "external-pins"
    assert ran.returncode == 1 and f"no program at {missing}" in ran.stderr, ran.stdout


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
